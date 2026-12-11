import base64
import io
import json
import os
import random
import re
import struct
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from typing import Any


# 內建離散數學與 DevSecOps 助教知識庫（確保離線 Demo 時回答生動、有舉例、直擊考點）
BUILTIN_TUTOR_KB: list[tuple[tuple[str, ...], str, str]] = [
    (
        ("implication", "牽連運算元", "implies", "p→q", "p → q", "充分", "必要"),
        "「若 p 則 q（p → q）」只有在「前提 p 為真（T）、結論 q 為假（F）」時結果才為假；只要前提 p 是假的，整個命題永遠為真。",
        "例如：「若明天下雨（p），我就不出門（q）」。只有明天真的下雨（T）但我卻出門了（F），才算說話不算話（F）；如果明天根本沒下雨（F），不管出不出門都不算違約（T）！考題常考「p 是 q 的充分條件、q 是 p 的必要條件」。",
    ),
    (
        ("contrapositive", "換質", "converse", "inverse", "等價"),
        "針對原命題 p → q：「逆（Converse）」是 q → p、「反（Inverse）」是 ¬p → ¬q、「換質（Contrapositive）」是 ¬q → ¬p。",
        "只有「換質命題（¬q → ¬p）」與原命題（p → q）擁有完全相同的真值表（互為等價，例如「若下雨就不出門」等價於「若出門就代表沒下雨」），逆與反彼此等價但不等於原命題，這是最常考的選擇題陷阱！",
    ),
    (
        ("biconditional", "條件運算元", "iff", "若且為若", "充要", "↔"),
        "「雙條件（p ↔ q，IFF）」代表「若且為若」，只有當 p 和 q 的真假值「完全相同」（同為 T 或同為 F）時結果才為真。",
        "它等價於 (p → q) ∧ (q → p)，也就是 p 是 q 的「充分且必要條件（充要條件）」。例如：「三角形為正三角形 ↔ 三個內角皆為 60 度」。",
    ),
    (
        ("exclusive-or", "xor", "唯一運算元", "互斥", "⊕"),
        "「互斥或（p ⊕ q，XOR）」代表二選一的互斥關係：只有當 p 和 q 一真一假（真假值不同）時，結果才為真；兩個相同則為假。",
        "例如點餐「附餐選薯條或沙拉（二選一）」：只選一個為 True，兩個都選或都不選都為 False，在程式位元運算與密碼學加密中非常常見。",
    ),
    (
        ("conjunction", "連接運算元", "and", "p^q"),
        "「且（p ∧ q，AND）」要求條件全部成立：必須 p 與 q「同時為真」，整體結果才為真，只要有一個為假就是假。",
        "例如系統登入驗證「帳號正確 AND 密碼正確」，必須兩者同時為 True 才能成功登入，在 C/Java 中寫作 &&。",
    ),
    (
        ("disjunction", "分離運算元", "or", "p∨q", "pνq"),
        "「或（p ∨ q，OR）」採寬鬆條件：只要 p 和 q 之中「至少有一個為真」，整體結果就是真；只有兩者皆假時才為假。",
        "注意日常口語常把 OR 當成互斥（XOR），但在命題邏輯裡 p ∨ q 是包含「兩個都發生」的情況（inclusive OR），在 C/Java 中寫作 ||。",
    ),
    (
        ("negation", "否定", "相反運算元", "not", "﹁"),
        "「否定（¬p，NOT）」是單運算元，直接將原本命題的真假值反轉：原本為 True 變成 False，原本為 False 變成 True。",
        "特別注意運算優先順序：在多數運算元混用時，NOT（¬）的優先順序最高，會先於 AND、OR 與 Implication 執行。",
    ),
    (
        ("命題", "propositional"),
        "「命題（Proposition）」必須是一個能明確判斷「對（True）」或「錯（False）」的陳述句。",
        "例如「It is raining.」或「1 + 2 = 3」都能判斷真假，所以是命題；但祈使句「Just do it!」、疑問句或單純算式「1 + 2」無法判斷對錯，因此「不是」命題！",
    ),
    (
        ("最小權限", "401", "403", "rbac", "server-side", "隱藏按鈕"),
        "「前端隱藏按鈕只是 UI 體驗，絕非安全控管！」所有受保護的 API 都必須在伺服器端強制執行 AuthN（身分驗證）與 AuthZ（權限檢查）。",
        "HTTP 狀態碼必考區分：未登入或缺少身分（X-User-Id）應回傳「401 Unauthorized」；已經登入但角色權限不足（例如 Guest）或功能開關為 OFF，則回傳「403 Forbidden」。",
    ),
    (
        ("feature toggle", "功能開關", "kill switch", "rollout", "flags.json"),
        "Feature Toggle 讓開發團隊能透過設定檔（如 flags.json）動態切換功能 ON/OFF，並搭配 user_id 雜湊進行灰度發布（Rollout）。",
        "它能達成「部署（Deploy）與發布（Release）分離」：上線後若發現 AI 延遲過高或錯誤率飆升，只要將 enabled 設為 false 就能當作 Kill Switch 瞬間關閉，不用重新部署程式碼！",
    ),
    (
        ("hdd", "假設驅動", "成功指標", "護欄指標"),
        "假設驅動開發（HDD）強調「用數據驗證想法，而不是靠感覺猜測」，每個新功能上線前都要先訂出成功指標與護欄指標。",
        "例如 NotePilot 的測驗功能：成功指標是「測驗按鈕點擊率提升」，而護欄指標則是「API 錯誤率不超過 1%、回應延遲不惡化」，兩者都達標才全面開放。",
    ),
    (
        ("ci", "持續整合", "py_compile", "pytest"),
        "持續整合（CI）會在每次發起 Pull Request 時自動觸發語法檢查與自動化測試（如 GitHub Actions），搭配 Ruleset 保護 main 主分支。",
        "這樣能確保只有通過 1 位以上組員 Code Review 核准且 CI 亮綠燈的程式碼才能合併，防止單一錯誤弄壞整個團隊的專案。",
    ),
    (
        ("sqlite", "資料庫", "儲存"),
        "SQLite 是一款免額外架設伺服器、單一檔案即可運作的輕量關聯式資料庫（Python 內建支援）。",
        "在 NotePilot 中我們用它儲存筆記、收藏資料夾、題庫錯題次數（wrong_count）與 Telemetry 事件，並在 pytest 中搭配 tmp_path 隔離測試資料庫避免污染正式資料。",
    ),
    (
        ("secrets", "機密", "jwt", "push protection", "api key"),
        "機密管理（Secret Management）的核心原則是「敏感金鑰絕不進入 Git 版本庫」，本地使用 .env（搭配 .gitignore 排除），正式環境則由 GitHub Secrets 注入。",
        "同時我們啟用了 GitHub Push Protection 主動攔截誤推金鑰，並採用 HttpOnly Cookie 儲存 JWT 憑證防止前端 XSS 竊取。",
    ),
]


def _clean_slide_line(line: str) -> str:
    text = re.sub(r"[\uf0d0-\uf0ff]", " ⇨ ", line)
    for _ in range(3):
        text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _remove_repeated_headers_footers(pages_lines: list[list[str]]) -> list[list[str]]:
    if len(pages_lines) < 3:
        return pages_lines

    line_page_freq: Counter[str] = Counter()
    for lines in pages_lines:
        for ul in {ln.strip() for ln in lines if ln.strip()}:
            line_page_freq[ul] += 1

    threshold = max(3, len(pages_lines) // 3)
    repeated = {ln for ln, cnt in line_page_freq.items() if cnt >= threshold}
    return [[ln for ln in lines if ln.strip() not in repeated] for lines in pages_lines]


def _call_gemini_text(prompt: str, json_mode: bool = False, temperature: float = 0.6) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return ""
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    gen_cfg: dict[str, Any] = {"temperature": temperature}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": gen_cfg,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _call_llm(prompt: str, json_mode: bool = False, temperature: float = 0.6) -> tuple[str, str]:
    if os.getenv("GEMINI_API_KEY", "").strip():
        try:
            text = _call_gemini_text(prompt, json_mode=json_mode, temperature=temperature)
            if text:
                return text, "gemini"
        except Exception:
            pass

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=openai_key)
            kwargs: dict[str, Any] = {
                "model": "gpt-4o-mini",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temperature,
                "max_tokens": 900,
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            resp = client.chat.completions.create(**kwargs)
            text = (resp.choices[0].message.content or "").strip()
            if text:
                return text, "openai"
        except Exception:
            pass

    return "", ""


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
    mime = "image/png" if ext == ".png" else "image/jpeg"
    b64 = base64.b64encode(raw_bytes).decode("ascii")

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
            body = json.dumps({
                "contents": [{
                    "parts": [
                        {"text": "請擷取這張課堂投影片或筆記圖片中的繁體中文重點文字，整理成「概念：說明」條列。"},
                        {"inline_data": {"mime_type": mime, "data": b64}},
                    ]
                }]
            }).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            content = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            if content:
                return content, False, "已透過 Gemini Vision 成功辨識圖片筆記。"
        except Exception:
            pass

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=openai_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "請擷取這張課堂投影片或筆記圖片中的繁體中文重點文字，條列整理。"},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }],
                max_tokens=600,
            )
            content = (resp.choices[0].message.content or "").strip()
            if content:
                return content, False, "已透過 OpenAI Vision 成功辨識圖片筆記。"
        except Exception:
            pass

    return "", True, "尚未設定外部 Vision API Key，圖片已切換至本地降級預覽模式。"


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
        pages_lines = []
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
                    "提示：未偵測到可直接擷取的內嵌文字（可能是純掃描圖片型 PDF），請直接於下方補上重點文字。"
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
                "提示：目前處於離線降級模式，請直接於下方補上或確認圖片中的筆記關鍵重點：\n"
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
    if re.search(r"(步驟|第\s*[一二三四五六七八九十\d]+)", line, re.IGNORECASE) and re.search(r"\d+\s*/\s*\d+", line):
        return True
    if re.search(r"\b\d+\s*/\s*\d+\b", line):
        return True
    if re.search(r"(投影片|投影頁|PDF 第)\s*\d+", line):
        return True
    # 僅在該句本身就是頁首頁尾或真值表標頭時才過濾，絕不誤殺含「真值表」的正常解釋句
    header_footers = ("資訊管理系", "Information Management Dept", "國立台灣科技大學")
    if len(line) < 60 and any(k in line for k in header_footers):
        return True
    if re.match(r"^(Truth table|真值表)[\s\(（]", line, re.IGNORECASE) and len(line) < 40:
        return True
    if re.fullmatch(r"[-–•➢\s]*([TFpq\d\s\^\νv⊕→↔﹁\(\)=+]+|Ex|定義|順序|先|後|名稱)[-–\s]*", line, re.IGNORECASE):
        return True
    if re.fullmatch(r"[TF\s]{2,15}", line):
        return True
    return False


def _split_note_facts(note_text: str) -> list[tuple[str, str]]:
    normalized = re.sub(r"\[(PDF 第 \d+ 頁|投影片 \d+)\]", "", note_text)

    # 先依換行切分，若單行過長且含句號/驚嘆號/問號（例如一整段貼在一起），先按句號拆開
    raw_lines: list[str] = []
    for ln in normalized.splitlines():
        cleaned_ln = _clean_slide_line(ln)
        if not cleaned_ln:
            continue
        if len(cleaned_ln) > 60 and re.search(r"[。！？!?]", cleaned_ln):
            for seg in re.split(r"[。！？!?]+", cleaned_ln):
                seg = seg.strip()
                if seg:
                    raw_lines.append(seg)
        else:
            raw_lines.append(cleaned_ln)

    meaningful_lines: list[str] = []
    pending_heading = ""
    for ln in raw_lines:
        ln = re.sub(r"^[➢•\-\*\s]+", "", ln).strip()
        if not ln or _is_noise_line(ln):
            continue

        has_explainer = bool(re.search(r"[：:=⇨→]|為對錯|只有|結果|充要|充分|必要|等價|確保|透過|控制|必須|使用|代表|是指", ln))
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

    stop_concepts = {"pdf", "discrete", "ppt", "pptx", "docx", "txt", "ex", "根據", "如果", "當", "這"}
    scored_facts: list[tuple[int, str, str]] = []
    seen_concepts: set[str] = set()

    for idx, line in enumerate(meaningful_lines):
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
                words = [w for w in re.findall(r"[A-Za-z0-9_\-\(\)→↔⊕\^]+|[\u4e00-\u9fff]{2,10}", cleaned) if w.lower() not in stop_concepts]
                concept = words[0] if words else f"重點 {idx + 1}"
                point = cleaned
                score = 5

            if concept.lower() in stop_concepts or (concept.lower() == point.lower() and len(point) < 15):
                continue
            if re.search(r"只有|結果|充分|必要|等價|充要|定義|相反|不同|為真|為假|必須|確保|控制|透過", point):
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


def _clean_summary_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        concept = str(row.get("concept", "")).strip()
        point = str(row.get("point", "")).strip()
        key = concept.lower()
        if (
            not concept
            or len(concept) < 2
            or key in {"http", "https", "www", "網址", "連結"}
            or re.search(r"(步驟|投影片|投影頁|pdf 第).*(\d+\s*/\s*\d+|\d+)", concept)
            or re.search(r"\b\d+\s*/\s*\d+\b", concept)
            or re.search(r"https?://|^www\.", concept, re.IGNORECASE)
            or re.fullmatch(r"[\d\s./：:]+", concept)
            or key in seen
        ):
            continue
        seen.add(key)
        cleaned.append({"concept": concept[:40], "point": point[:300]})
    return cleaned


def generate_structured_summary(note_text: str) -> dict[str, Any]:
    clean_note = note_text.strip()
    if not clean_note:
        raise ValueError("請先輸入或上傳筆記內容。")

    char_count = len(clean_note)
    desired_max = 3 if char_count < 180 else 6 if char_count < 900 else 10
    prompt = (
        "你是一位專業的資管與理工科助教，請依筆記的資訊密度自行決定最精華的核心概念數量，不要湊滿固定數量。\n"
        f"只保留真正獨立且有考點價值的項目；內容較短時可以只輸出 1 至 3 項，較長時最多輸出 {desired_max} 項。\n"
        "若只有一個核心概念，就只輸出一項。若多個項目重複，請合併，不要列出頁碼、步驟編號、網址或操作進度。\n"
        "請忽略頁首頁尾與無意義符號，輸出嚴格 JSON 格式：{\"rows\": [{\"concept\": \"簡短概念名稱\", \"point\": \"精準一句話重點\"}]}，使用繁體中文。\n\n"
        f"筆記內容：\n{clean_note[:4500]}"
    )
    raw_llm, provider = _call_llm(prompt, json_mode=True, temperature=0.3)
    if raw_llm:
        try:
            parsed = json.loads(raw_llm)
            rows = parsed.get("rows", [])
            if isinstance(rows, list) and rows:
                label = "Gemini AI" if provider == "gemini" else "OpenAI"
                clean_rows = _clean_summary_rows([
                    {"concept": str(r.get("concept", "重點")), "point": str(r.get("point", ""))}
                    for r in rows[:desired_max]
                ])
                return {
                    "rows": clean_rows,
                    "mode": provider,
                    "degraded": False,
                    "notice": f"已透過 {label} 動態萃取高品質結構化考點。",
                }
        except Exception:
            pass

    facts = _split_note_facts(clean_note)
    facts_limit = 3 if char_count < 180 else 6 if char_count < 900 else 10
    rows = [{"concept": c, "point": p} for c, p in facts[:facts_limit]]
    rows = _clean_summary_rows(rows)
    return {
        "rows": rows,
        "mode": "local_smart_parser",
        "degraded": True,
        "notice": "已使用 NotePilot 內建智慧解析引擎動態整理考點（離線安全模式）。",
    }


def generate_concept_tags(text: str, summary_rows: list[dict[str, str]] | None = None, limit: int = 6) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    stop_tags = {
        "q1", "q2", "q3", "round", "在筆記中", "核心內涵為", "核心重點即為",
        "符號為", "根據筆記", "筆記中", "對應筆記", "課程筆記重點",
        "下列", "何者", "敘述", "選項", "說明", "內容", "之一",
        "一般摘要", "重點", "概念名稱", "考點與重點整理",
        "http", "https", "www", "網址", "連結",
    }
    def is_meaningless_tag(clean: str) -> bool:
        key = clean.lower()
        return (
            re.fullmatch(r"\d+", key) is not None
            or re.search(r"(步驟|投影片|投影頁|pdf 第).*\d+", key) is not None
            or re.search(r"\b\d+\s*/\s*\d+\b", key) is not None
            or re.fullmatch(r"第?\s*\d+\s*(頁|步驟)?", key) is not None
        )

    for row in summary_rows or []:
        concept = str(row.get("concept", "")).strip()
        candidates = [concept]
        candidates.extend(re.findall(r"[A-Za-z][A-Za-z0-9_\-]{1,19}|[\u4e00-\u9fff]{2,12}", concept))
        for candidate in candidates:
            clean = candidate.strip(" ，、。；;:.")
            key = clean.lower()
            if (
                clean
                and not is_meaningless_tag(clean)
                and not re.search(r"https?://|^www\.", clean, re.IGNORECASE)
                and not re.search(r"\b\d+\s*/\s*\d+\b", clean)
                and key not in stop_tags
                and key not in seen
                and len(clean) <= 20
            ):
                seen.add(key)
                tags.append(clean)
                if len(tags) >= limit:
                    return tags

    for concept, _point in _split_note_facts(text)[:limit]:
        key = concept.lower()
        if concept and not is_meaningless_tag(concept) and key not in stop_tags and key not in seen and len(concept) <= 20:
            seen.add(key)
            tags.append(concept)
            if len(tags) >= limit:
                break
    return tags


def generate_quiz_questions(note_text: str, variant_round: int = 1) -> dict[str, Any]:
    clean_note = note_text.strip()
    if not clean_note:
        raise ValueError("請先輸入或上傳筆記內容再生成測驗。")

    prompt = (
        f"你是一位大學教授，這是第 {variant_round} 輪出題。請依據以下筆記內容產生 3 題不重複、有鑑別度的繁體中文單選題"
        "（建議混合定義題、何者錯誤題、與應用判斷題），每題 4 個選項。\n"
        "請輸出嚴格 JSON：{\"questions\": [{\"question\": \"...\", \"options\": [\"選項1\", \"選項2\", \"選項3\", \"選項4\"], \"answer_index\": 0, \"explanation\": \"...\"}]}\n\n"
        f"筆記內容：\n{clean_note[:4500]}"
    )
    raw_llm, provider = _call_llm(prompt, json_mode=True, temperature=0.8)
    if raw_llm:
        try:
            parsed = json.loads(raw_llm)
            qs = parsed.get("questions", [])
            if isinstance(qs, list) and len(qs) >= 1:
                label = "Gemini AI" if provider == "gemini" else "OpenAI"
                return {
                    "questions": qs[:3],
                    "mode": provider,
                    "degraded": False,
                    "notice": f"已透過 {label} 生成第 {variant_round} 輪測驗題目。",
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

    false_statements = [
        "只要在前端隱藏介面按鈕即可確保系統安全，完全不需要伺服器端驗證。",
        "無論輸入條件如何改變，邏輯運算與系統判斷結果永遠固定不變。",
        "機密金鑰與密碼可以直接寫死在公開的程式碼或前端 HTML 裡方便讀取。",
        "不同概念與規則之間完全獨立，不需要定義任何測試案例或驗證指標。",
    ]

    questions: list[dict[str, Any]] = []
    for i, (concept, point) in enumerate(selected):
        short_point = point if len(point) <= 68 else point[:65] + "..."
        q_style = (i + variant_round) % 3

        if q_style == 1 and len(facts) >= 3:
            true_facts = [f"{c2}：{p2 if len(p2) <= 50 else p2[:47] + '...'}" for c2, p2 in facts if c2 != concept][:3]
            while len(true_facts) < 3:
                true_facts.append(f"{concept}：{short_point}")
            wrong_stmt = rng.choice(false_statements)
            options = true_facts[:3] + [wrong_stmt]
            rng.shuffle(options)
            ans_idx = options.index(wrong_stmt)
            questions.append({
                "question": f"Q{i + 1} (Round #{variant_round}): 根據筆記內容，下列敘述何者「錯誤」？",
                "options": options,
                "answer_index": ans_idx,
                "explanation": f"選項「{wrong_stmt}」與課程原則相違背，其餘三項皆符合筆記重點。",
            })
            continue

        if q_style == 2 and len(facts) >= 4:
            other_concepts = [c2 for c2, _ in facts if c2 != concept]
            rng.shuffle(other_concepts)
            options = [concept] + other_concepts[:3]
            rng.shuffle(options)
            ans_idx = options.index(concept)
            questions.append({
                "question": f"Q{i + 1} (Round #{variant_round}): 在筆記中，核心內涵為「{short_point}」的是哪一項概念？",
                "options": options,
                "answer_index": ans_idx,
                "explanation": f"筆記中明確指出「{concept}」的核心重點即為：{point}",
            })
            continue

        other_points = [pt for c2, pt in facts if c2 != concept and pt != point]
        rng.shuffle(other_points)
        rng.shuffle(false_statements)
        wrong_opts: list[str] = []
        for cand in other_points + false_statements:
            sc = cand if len(cand) <= 68 else cand[:65] + "..."
            if sc != short_point and sc not in wrong_opts:
                wrong_opts.append(sc)
            if len(wrong_opts) == 3:
                break
        options = [short_point] + wrong_opts
        rng.shuffle(options)
        ans_idx = options.index(short_point)
        questions.append({
            "question": f"Q{i + 1} (Round #{variant_round}): 關於筆記中「{concept}」的說明，下列何者最正確？",
            "options": options,
            "answer_index": ans_idx,
            "explanation": f"對應筆記「{concept}」重點：{point}",
        })

    return {
        "questions": questions,
        "mode": "local_smart_parser",
        "degraded": True,
        "notice": f"已依筆記生成第 {variant_round} 輪多題型測驗（離線安全模式）。",
    }


def answer_highlighted_text(selected_text: str, full_note: str, user_question: str = "") -> dict[str, Any]:
    snippet = _clean_slide_line(selected_text)
    if not snippet:
        raise ValueError("請先反白選取一段文字。")

    question = user_question.strip() or "請白話解釋這段反白重點與考點意義，並舉一個簡單例子"
    prompt = (
        f"你是一位親切的大學助教。學生在複習筆記時反白了以下片段：「{snippet}」\n"
        f"學生的提問是：「{question}」\n"
        f"整份筆記上下文參考：\n{full_note[:2000]}\n\n"
        "請用自然、直覺的繁體中文（約 3～5 句）直接回答學生的問題，包含：\n"
        "1. 白話概念解釋\n2. 考試或實務上最容易考的重點/具體例子"
    )
    raw_llm, provider = _call_llm(prompt, json_mode=False, temperature=0.5)
    if raw_llm:
        return {"answer": raw_llm, "mode": provider, "degraded": False}

    lower_snip = snippet.lower()
    for triggers, core_desc, example_desc in BUILTIN_TUTOR_KB:
        if any(t in lower_snip for t in triggers):
            return {
                "answer": f"📖 白話解析：\n{core_desc}\n\n💡 具體舉例與考點提醒：\n{example_desc}",
                "mode": "local_smart_tutor",
                "degraded": True,
            }

    facts = _split_note_facts(full_note)
    keywords = [k for k in re.findall(r"[A-Za-z0-9_\-→↔⊕\^]+|[\u4e00-\u9fff]{2,6}", snippet) if len(k) >= 2]
    matched = [(c, p) for c, p in facts if any(k.lower() in c.lower() or k.lower() in p.lower() for k in keywords[:3])]

    if matched:
        main_c, main_p = matched[0]
        core_explain = f"「{main_c}」的核心重點在於：{main_p}"
        extra = f"\n🔗 關聯考點參考：「{matched[1][0]}」— {matched[1][1]}" if len(matched) > 1 else ""
    else:
        core_explain = f"「{snippet[:50]}」是這份筆記中的重要觀念描述。"
        extra = f"\n🔗 建議搭配本節重點一起複習：「{facts[0][0]}」— {facts[0][1]}" if facts else ""

    if re.search(r"例|舉例|怎麼|如何|實作", question):
        tip = "💡 實務與作答技巧：先確認題目或系統的前置條件是否滿足，再判斷輸出結果或權限狀態，最容易避開誘答陷阱。"
    elif re.search(r"為什麼|原因|重要|差", question):
        tip = "💡 考點解析：這裡常考「表面現象」與「核心限制」的差異，理解背後的強制檢查條件就能秒殺題目。"
    else:
        tip = "💡 複習小建議：可以把這個重點直接加入題庫刷題，並對照知識圖譜確認前後觀念的關聯。"

    answer = f"📖 重點解析：\n{core_explain}\n\n{tip}{extra}"
    return {"answer": answer, "mode": "local_smart_parser", "degraded": True}
