import base64
import io
import json
import os
import random
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from typing import Any


def _clean_slide_line(line: str) -> str:
    # 將舊版 PPT Wingdings 箭頭私用字元轉為標準箭頭
    text = re.sub(r"[\uf0d0-\uf0ff]", " ⇨ ", line)
    # 合併中文之間多餘的單一空格（例如「命 題 邏 輯」->「命題邏輯」）
    for _ in range(3):
        text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _remove_repeated_headers_footers(pages_lines: list[list[str]]) -> list[list[str]]:
    if len(pages_lines) < 3:
        return pages_lines

    line_page_freq: Counter[str] = Counter()
    for lines in pages_lines:
        unique_lines = {ln.strip() for ln in lines if ln.strip()}
        for ul in unique_lines:
            line_page_freq[ul] += 1

    threshold = max(3, len(pages_lines) // 3)
    repeated = {ln for ln, cnt in line_page_freq.items() if cnt >= threshold}

    cleaned_pages: list[list[str]] = []
    for lines in pages_lines:
        kept = [ln for ln in lines if ln.strip() not in repeated]
        cleaned_pages.append(kept)
    return cleaned_pages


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
            pages_lines: list[list[str]] = []
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                slide_names = sorted(
                    [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)],
                    key=lambda s: int(re.findall(r"\d+", s)[-1]),
                )
                for sname in slide_names:
                    root = ET.fromstring(zf.read(sname))
                    lines = []
                    for p in root.iter():
                        if p.tag.endswith("}p"):
                            t = "".join(el.text for el in p.iter() if el.tag.endswith("}t") and el.text)
                            cleaned = _clean_slide_line(t)
                            if cleaned:
                                lines.append(cleaned)
                    pages_lines.append(lines)

            filtered_pages = _remove_repeated_headers_footers(pages_lines)
            slides_text = [
                f"[投影片 {idx}] " + "\n".join(lines)
                for idx, lines in enumerate(filtered_pages, start=1)
                if lines
            ]
            combined = "\n\n".join(slides_text).strip() or f"已讀取 {filename}，但投影片中未偵測到可擷取的文字內容。"
            return {
                "source_type": "pptx",
                "filename": filename,
                "extracted_text": combined,
                "degraded": False,
                "notice": f"已成功解析 PPTX 投影片共 {len(pages_lines)} 頁。",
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
                        line = _clean_slide_line("".join(runs))
                        if line:
                            paragraphs.append(line)
            combined = "\n".join(paragraphs).strip() or f"已讀取 {filename}，但文件中未偵測到文字段落。"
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
        pages_lines: list[list[str]] = []
        used_fallback = False
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes))
            for page in reader.pages:
                raw_txt = page.extract_text() or ""
                lines = [_clean_slide_line(ln) for ln in raw_txt.splitlines()]
                pages_lines.append([ln for ln in lines if ln])
        except ImportError:
            used_fallback = True
            raw_text = raw_bytes.decode("latin-1", errors="ignore")
            chunks = re.findall(r"\(([^()]{2,200})\)\s*Tj", raw_text)
            if chunks:
                pages_lines.append([_clean_slide_line(" ".join(chunks))])
        except Exception as exc:
            raise ValueError(f"無法解析 PDF 檔案（{exc}）")

        filtered_pages = _remove_repeated_headers_footers(pages_lines)
        pages_text = [
            f"[PDF 第 {idx} 頁]\n" + "\n".join(lines)
            for idx, lines in enumerate(filtered_pages, start=1)
            if lines
        ]
        combined = "\n\n".join(pages_text).strip()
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
            "notice": f"已成功解析 PDF 共 {len(pages_lines)} 頁（已自動過濾重複頁首頁尾）。",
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


def _is_noise_line(line: str) -> bool:
    if len(line) < 4:
        return True
    # 排除學校系所頁尾或純標題雜訊
    noise_keywords = ("資訊管理系", "Information Management Dept", "國立台灣科技大學", "Truth table", "真值表")
    if any(k in line for k in noise_keywords):
        return True
    # 排除純真值表 F/T 組合與短標籤
    if re.fullmatch(r"[-–•➢\s]*([TFpq\d\s\^\νv⊕→↔﹁\(\)=+]+|Ex|定義|順序|先|後|名稱)[-–\s]*", line, re.IGNORECASE):
        return True
    if re.fullmatch(r"[TF\s]{2,15}", line):
        return True
    return False


def _split_note_facts(note_text: str) -> list[tuple[str, str]]:
    # 先移除 [PDF 第 X 頁] / [投影片 X] 標記，避免被當成核心概念
    normalized = re.sub(r"\[(PDF 第 \d+ 頁|投影片 \d+)\]", "", note_text)
    raw_lines = [_clean_slide_line(ln) for ln in normalized.splitlines()]

    # 第一輪：將標題與定義行合併、保留有實質解釋的句子
    meaningful_lines: list[str] = []
    pending_heading = ""
    for ln in raw_lines:
        ln = re.sub(r"^[➢•\-\*\s]+", "", ln).strip()
        if not ln or _is_noise_line(ln):
            continue

        # 判斷是否比較像「單純段落標題」（無冒號且不含明顯動詞/定義字眼且較短）
        has_explainer = bool(re.search(r"[：:=⇨→]|為對錯|只有|結果|充要|充分|必要|等價|確保|透過|控制|必須|使用", ln))
        if not has_explainer and len(ln) <= 32 and not re.search(r"[。！？]", ln):
            pending_heading = ln
            continue

        if pending_heading and "：" not in ln and ":" not in ln and len(ln) <= 45:
            meaningful_lines.append(f"{pending_heading}：{ln}")
            pending_heading = ""
        else:
            pending_heading = ""
            meaningful_lines.append(ln)

    if not meaningful_lines and pending_heading:
        meaningful_lines.append(pending_heading)

    scored_facts: list[tuple[int, str, str]] = []
    seen_concepts: set[str] = set()

    for idx, line in enumerate(meaningful_lines):
        # 依句號拆開過長行
        parts = [p.strip() for p in re.split(r"[。！？!?]+", line) if len(p.strip()) >= 6]
        for part in parts or [line]:
            cleaned = re.sub(r"^[\d\.\-\*\[\]•\s]+", "", part).strip()
            if _is_noise_line(cleaned):
                continue

            sep_match = re.split(r"[：:—–]", cleaned, maxsplit=1)
            if len(sep_match) == 2 and 2 <= len(sep_match[0].strip()) <= 34 and len(sep_match[1].strip()) >= 3:
                concept = sep_match[0].strip()
                point = sep_match[1].strip()
                score = 10
            else:
                words = re.findall(r"[A-Za-z0-9_\-\(\)→↔⊕\^]+|[\u4e00-\u9fff]{2,10}", cleaned)
                concept = words[0] if words else f"重點 {idx + 1}"
                point = cleaned
                score = 5

            # 若概念與內容完全一樣且太短就跳過（避免「離散數學 | 離散數學」）
            if concept.lower() == point.lower() and len(point) < 15:
                continue

            if re.search(r"只有|結果|充分|必要|等價|充要|定義|相反|不同|為真|為假|必須|確保|控制", point):
                score += 4

            norm_key = concept.lower()
            if norm_key in seen_concepts:
                continue
            seen_concepts.add(norm_key)
            scored_facts.append((score, concept, point))

    scored_facts.sort(key=lambda x: x[0], reverse=True)
    facts = [(c, p) for _, c, p in scored_facts]
    if not facts:
        facts.append(("課程筆記重點", note_text.strip()[:120] or "尚未輸入筆記內容"))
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
                "請將以下課堂筆記整理為 4 至 7 條「核心概念 + 考點與重點整理」JSON 陣列，"
                "格式為 {\"rows\": [{\"concept\": \"...\", \"point\": \"...\"}]}，使用繁體中文。\n\n"
                f"筆記內容：\n{clean_note[:4000]}"
            )
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                max_tokens=800,
            )
            parsed = json.loads(resp.choices[0].message.content or "{}")
            rows = parsed.get("rows", [])
            if isinstance(rows, list) and rows:
                return {
                    "rows": [{"concept": str(r.get("concept", "重點")), "point": str(r.get("point", ""))} for r in rows[:8]],
                    "mode": "openai",
                    "degraded": False,
                    "notice": "已透過 OpenAI 動態生成結構化摘要。",
                }
        except Exception:
            pass

    facts = _split_note_facts(clean_note)
    rows = [{"concept": c, "point": p} for c, p in facts[:8]]
    return {
        "rows": rows,
        "mode": "local_smart_parser",
        "degraded": True,
        "notice": "已使用本地智慧語意解析引擎動態萃取核心考點（已自動濾除頁首頁尾雜訊）。",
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
                f"筆記內容：\n{clean_note[:4000]}"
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
    rng = random.Random(f"{clean_note[:100]}::{variant_round}")
    pool = list(facts)
    while len(pool) < 3:
        pool.extend(facts)

    offset = ((max(1, variant_round) - 1) * 2) % len(pool)
    rotated = pool[offset:] + pool[:offset]
    selected = rotated[:3]

    distractors_bank = [
        "無論輸入條件為何，結果永遠固定為 False（假）",
        "僅需前端隱藏顯示，完全不需要對應規則或驗證條件",
        "兩個陳述必須同時為假，整體結果才會成立",
        "該條件與前項完全獨立，彼此之間沒有任何邏輯關聯",
        "此概念僅適用於單一數值運算，無法套用於命題判斷",
    ]

    templates_by_round = [
        lambda c, p: f"根據筆記內容，關於「{c}」的說明何者最正確？",
        lambda c, p: f"複習「{c}」的定義與規則時，下列哪一項符合課程重點？",
        lambda c, p: f"在判別「{c}」相關題型時，下列何者為正確敘述？",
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
    snippet = _clean_slide_line(selected_text)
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

    facts = _split_note_facts(full_note)
    keywords = re.findall(r"[A-Za-z0-9_\-→↔⊕\^]+|[\u4e00-\u9fff]{2,6}", snippet)
    top_kw = "、".join(dict.fromkeys(keywords[:4])) or "核心觀念"
    matched = [f"{c}：{p}" for c, p in facts if any(k in c or k in p for k in keywords[:2])]
    context_hint = matched[0] if matched else "建議對照該頁投影片的定義與例子一起複習。"
    answer = (
        f"針對你反白的「{snippet[:45]}{'...' if len(snippet) > 45 else ''}」（關鍵詞：{top_kw}）：\n"
        f"這段重點主要說明「{top_kw}」的定義與判斷條件（你的提問：{question}）。\n"
        f"相關考點連結：{context_hint}"
    )
    return {"answer": answer, "mode": "local_smart_parser", "degraded": True}
