import base64
import io
import json
import os
import random
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from typing import Any


def _extract_image_dimensions(raw_bytes: bytes, ext: str) -> str:
    try:
        if ext == ".png" and len(raw_bytes) >= 24 and raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", raw_bytes[16:24])
            return f"{w}x{h}px"
        if ext in {".jpg", ".jpeg"} and raw_bytes[:2] == b"\xff\xd8":
            idx = 2
            while idx + 9 < len(raw_bytes):
                if raw_bytes[idx] != 0xFF:
                    break
                marker = raw_bytes[idx + 1]
                if marker in {0xC0, 0xC1, 0xC2}:
                    h, w = struct.unpack(">HH", raw_bytes[idx + 5 : idx + 9])
                    return f"{w}x{h}px"
                seg_len = struct.unpack(">H", raw_bytes[idx + 2 : idx + 4])[0]
                idx += 2 + seg_len
    except Exception:
        pass
    return "未知尺寸"


def _vision_extract_image(raw_bytes: bytes, ext: str) -> tuple[str, bool, str]:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return "", True, "尚未設定 OPENAI_API_KEY，圖片已切換至本地降級預覽模式（可直接於筆記框補充圖片重點）。"
    try:
        from openai import OpenAI

        mime = "image/png" if ext == ".png" else "image/jpeg"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "請擷取這張課堂投影片或筆記圖片中的繁體中文重點文字，條列整理。"},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            ],
            max_tokens=600,
        )
        content = (resp.choices[0].message.content or "").strip()
        if content:
            return content, False, "已透過 AI Vision 成功辨識圖片筆記。"
    except Exception as exc:
        return "", True, f"AI Vision 連線失敗（{type(exc).__name__}），已自動切換為本地降級模式。"
    return "", True, "AI Vision 未回傳文字，已切換為本地降級模式。"


def parse_uploaded_file(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    lower = filename.lower().strip()
    ext = "." + lower.rsplit(".", 1)[-1] if "." in lower else ""

    if ext in {".txt", ".md", ".csv"}:
        text = ""
        for enc in ("utf-8", "utf-8-sig", "cp950", "latin-1"):
            try:
                text = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        return {
            "source_type": "text",
            "filename": filename,
            "extracted_text": text.strip(),
            "degraded": False,
            "notice": f"已成功讀取純文字檔案 {filename}。",
        }

    if ext == ".pptx":
        try:
            slides_text: list[str] = []
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                slide_names = sorted(
                    [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)],
                    key=lambda s: int(re.findall(r"\d+", s)[-1]),
                )
                for idx, sname in enumerate(slide_names, start=1):
                    root = ET.fromstring(zf.read(sname))
                    texts = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text and el.text.strip()]
                    if texts:
                        slides_text.append(f"[投影片 {idx}] " + " ".join(texts))
            combined = "\n".join(slides_text).strip()
            if not combined:
                combined = f"已讀取 {filename}，但投影片中未偵測到可擷取的文字內容。"
            return {
                "source_type": "pptx",
                "filename": filename,
                "extracted_text": combined,
                "degraded": False,
                "notice": f"已成功解析 PPTX 投影片共 {len(slides_text)} 頁。",
            }
        except Exception as exc:
            raise ValueError(f"無法解析 PPTX 檔案（{exc}）")

    if ext == ".docx":
        try:
            paragraphs: list[str] = []
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise ValueError("缺少 word/document.xml")
                root = ET.fromstring(zf.read("word/document.xml"))
                for p in root.iter():
                    if p.tag.endswith("}p"):
                        runs = [el.text for el in p.iter() if el.tag.endswith("}t") and el.text]
                        line = "".join(runs).strip()
                        if line:
                            paragraphs.append(line)
            combined = "\n".join(paragraphs).strip()
            if not combined:
                combined = f"已讀取 {filename}，但文件中未偵測到文字段落。"
            return {
                "source_type": "docx",
                "filename": filename,
                "extracted_text": combined,
                "degraded": False,
                "notice": f"已成功解析 DOCX 文件共 {len(paragraphs)} 段文字。",
            }
        except Exception as exc:
            raise ValueError(f"無法解析 DOCX 檔案（{exc}）")

    if ext == ".pdf":
        pages_text: list[str] = []
        used_fallback = False
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes))
            for idx, page in enumerate(reader.pages, start=1):
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages_text.append(f"[PDF 第 {idx} 頁] {txt}")
        except ImportError:
            used_fallback = True
            raw_text = raw_bytes.decode("latin-1", errors="ignore")
            chunks = re.findall(r"\(([^()]{2,200})\)\s*Tj", raw_text)
            if chunks:
                pages_text.append("[PDF 第 1 頁] " + " ".join(chunks))
        except Exception as exc:
            raise ValueError(f"無法解析 PDF 檔案（{exc}）")

        combined = "\n".join(pages_text).strip()
        if not combined:
            return {
                "source_type": "pdf",
                "filename": filename,
                "extracted_text": (
                    f"【PDF 檔案：{filename}】\n"
                    "提示：未偵測到可直接擷取的內嵌文字（可能是純掃描圖片型 PDF），"
                    "請直接於下方補上重點文字。"
                ),
                "degraded": True,
                "notice": f"已讀取 {filename}，但未偵測到內嵌文字（已切換降級提示模式）。",
            }
        return {
            "source_type": "pdf",
            "filename": filename,
            "extracted_text": combined,
            "degraded": used_fallback,
            "notice": f"已成功解析 PDF 共 {len(pages_text)} 頁文字內容。",
        }

    if ext in {".jpg", ".jpeg", ".png"}:
        dims = _extract_image_dimensions(raw_bytes, ext)
        size_kb = max(1, round(len(raw_bytes) / 1024))
        ai_text, degraded, notice = _vision_extract_image(raw_bytes, ext)
        if not ai_text:
            ai_text = (
                f"【圖片筆記輸入：{filename}（{dims}, {size_kb} KB）】\n"
                "提示：目前處於無外部 Vision API Key 的離線降級模式，請直接於下方補上或確認圖片中的筆記關鍵重點：\n"
                "1. 核心主題：\n2. 重要名詞與定義："
            )
        return {
            "source_type": "jpg",
            "filename": filename,
            "extracted_text": ai_text,
            "degraded": degraded,
            "notice": notice,
        }

    raise ValueError("不支援的檔案格式，請上傳 .txt、.md、.pdf、.pptx、.docx 或 .jpg / .png 檔案。")


def _split_note_facts(note_text: str) -> list[tuple[str, str]]:
    lines = [ln.strip() for ln in re.split(r"[\n。！？!?]+", note_text) if ln.strip()]
    facts: list[tuple[str, str]] = []
    for idx, raw in enumerate(lines):
        cleaned = re.sub(r"^[\d\.\-\*\[\]•\s]+", "", raw).strip()
        if len(cleaned) < 4:
            continue
        sep_match = re.split(r"[：:—–]", cleaned, maxsplit=1)
        if len(sep_match) == 2 and 2 <= len(sep_match[0].strip()) <= 28 and sep_match[1].strip():
            concept = sep_match[0].strip()
            point = sep_match[1].strip()
        else:
            words = re.findall(r"[A-Za-z0-9_\-]+|[\u4e00-\u9fff]{2,8}", cleaned)
            concept = words[0] if words else f"重點 {idx + 1}"
            point = cleaned
        facts.append((concept, point))
    if not facts:
        facts.append(("課程筆記重點", note_text.strip() or "尚未輸入筆記內容"))
    return facts


def generate_structured_summary(note_text: str) -> dict[str, Any]:
    clean_note = note_text.strip()
    if not clean_note:
        raise ValueError("請先輸入或上傳筆記內容。")

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=api_key)
            prompt = (
                "請將以下課堂筆記整理為 3 至 5 條「核心概念 + 考點與實驗重點」JSON 陣列，"
                "格式為 {\"rows\": [{\"concept\": \"...\", \"point\": \"...\"}]}，使用繁體中文。\n\n"
                f"筆記內容：\n{clean_note[:3000]}"
            )
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                max_tokens=700,
            )
            parsed = json.loads(resp.choices[0].message.content or "{}")
            rows = parsed.get("rows", [])
            if isinstance(rows, list) and rows:
                return {
                    "rows": [{"concept": str(r.get("concept", "重點")), "point": str(r.get("point", ""))} for r in rows[:6]],
                    "mode": "openai",
                    "degraded": False,
                    "notice": "已透過 OpenAI 動態生成結構化摘要。",
                }
        except Exception:
            pass

    facts = _split_note_facts(clean_note)
    rows = [{"concept": c, "point": p} for c, p in facts[:6]]
    return {
        "rows": rows,
        "mode": "local_smart_parser",
        "degraded": True,
        "notice": "已使用本地智慧語意解析引擎動態萃取筆記重點（離線降級模式）。",
    }


def generate_quiz_questions(note_text: str, variant_round: int = 1) -> dict[str, Any]:
    clean_note = note_text.strip()
    if not clean_note:
        raise ValueError("請先輸入或上傳筆記內容再生成測驗。")

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=api_key)
            prompt = (
                f"這是第 {variant_round} 輪出題，請從不同切角依據以下筆記產生 3 題不重複的繁體中文單選題，"
                "每題 4 個選項，回傳 JSON：{\"questions\": [{\"question\": \"...\", \"options\": [\"A\", \"B\", \"C\", \"D\"], \"answer_index\": 0, \"explanation\": \"...\"}]}。\n\n"
                f"筆記內容：\n{clean_note[:3000]}"
            )
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.8,
                max_tokens=900,
            )
            parsed = json.loads(resp.choices[0].message.content or "{}")
            qs = parsed.get("questions", [])
            if isinstance(qs, list) and len(qs) >= 1:
                return {
                    "questions": qs[:3],
                    "mode": "openai",
                    "degraded": False,
                    "notice": f"已透過 OpenAI 生成第 {variant_round} 輪測驗題目。",
                }
        except Exception:
            pass

    facts = _split_note_facts(clean_note)
    rng = random.Random(f"{clean_note[:80]}::{variant_round}")
    pool = list(facts)
    while len(pool) < 3:
        pool.extend(facts)

    offset = (max(1, variant_round) - 1) % len(pool)
    rotated = pool[offset:] + pool[:offset]
    selected = rotated[:3]

    distractors_bank = [
        "僅依賴前端介面隱藏元素，不需要任何伺服器端驗證",
        "將所有使用者密碼與 API 金鑰直接明碼寫入前端原始碼",
        "跳過測試與審查流程，直接將未驗證程式碼強制覆寫進主分支",
        "完全忽略使用者的實際操作延遲與錯誤率指標變化",
        "僅適用於單機靜態文件，無法支援動態資料儲存與權限控制",
    ]

    templates_by_round = [
        lambda c, p: f"根據筆記內容，關於「{c}」的敘述何者最正確？",
        lambda c, p: f"在實作與複習「{c}」時，下列哪一項說明符合筆記重點？",
        lambda c, p: f"若考題聚焦於筆記提到的「{c}」，下列何者為正確核心概念？",
        lambda c, p: f"（進階變體 #{variant_round}）針對筆記中的「{c}」，下列理解何者無誤？",
    ]

    questions: list[dict[str, Any]] = []
    for i, (concept, point) in enumerate(selected):
        tmpl = templates_by_round[(variant_round + i) % len(templates_by_round)]
        q_text = tmpl(concept, point)
        correct_opt = point if len(point) <= 68 else point[:65] + "..."

        other_points = [pt for c2, pt in facts if c2 != concept and pt != point]
        rng.shuffle(other_points)
        rng.shuffle(distractors_bank)

        wrong_opts: list[str] = []
        for cand in other_points + distractors_bank:
            short_cand = cand if len(cand) <= 68 else cand[:65] + "..."
            if short_cand != correct_opt and short_cand not in wrong_opts:
                wrong_opts.append(short_cand)
            if len(wrong_opts) == 3:
                break

        options = [correct_opt] + wrong_opts
        rng.shuffle(options)
        answer_index = options.index(correct_opt)

        questions.append(
            {
                "question": f"Q{i + 1} (Round #{variant_round}): {q_text}",
                "options": options,
                "answer_index": answer_index,
                "explanation": f"對應筆記「{concept}」原意：{point}",
            }
        )

    return {
        "questions": questions,
        "mode": "local_smart_parser",
        "degraded": True,
        "notice": f"已依你的筆記內容動態生成第 {variant_round} 輪測驗（本地智慧解析模式）。",
    }


def answer_highlighted_text(selected_text: str, full_note: str, user_question: str = "") -> dict[str, Any]:
    snippet = selected_text.strip()
    if not snippet:
        raise ValueError("請先反白選取一段文字。")

    question = user_question.strip() or "請白話解釋這段反白重點與考點意義"
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=api_key)
            prompt = (
                f"使用者在筆記中反白了以下文字：「{snippet}」\n"
                f"使用者的問題是：「{question}」\n"
                f"完整筆記背景參考：{full_note[:1200]}\n"
                "請用簡潔清晰的繁體中文（3~4 句內）解答並指出複習重點。"
            )
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=350,
            )
            ans = (resp.choices[0].message.content or "").strip()
            if ans:
                return {"answer": ans, "mode": "openai", "degraded": False}
        except Exception:
            pass

    keywords = re.findall(r"[A-Za-z0-9_\-]+|[\u4e00-\u9fff]{2,6}", snippet)
    top_kw = "、".join(dict.fromkeys(keywords[:4])) or "核心觀念"
    related = [ln.strip() for ln in re.split(r"[\n。]+", full_note) if ln.strip() and any(k in ln for k in keywords[:2])]
    context_hint = related[0][:90] if related else "建議搭配前後段落一起對照記憶。"
    answer = (
        f"針對你反白的「{snippet[:45]}{'...' if len(snippet) > 45 else ''}」（關鍵詞：{top_kw}）：\n"
        f"這段文字主要在說明該機制或概念的實務運作與核心要求（你的提問：{question}）。\n"
        f"複習連結：{context_hint}"
    )
    return {"answer": answer, "mode": "local_smart_parser", "degraded": True}
