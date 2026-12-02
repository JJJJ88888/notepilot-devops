import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import note_engine
import storage

app = FastAPI(title="NotePilot - Full Learning & Telemetry App")
templates = Jinja2Templates(directory="templates")
FLAGS_PATH = Path("flags.json")

DEFAULT_FLAGS = {
    "ai_quiz_generator": {"enabled": True, "rollout": 100},
    "ai_structured_summary_v2": {"enabled": True, "rollout": 100},
}


class ParseFileRequest(BaseModel):
    filename: str
    content_base64: str


class NoteTextRequest(BaseModel):
    note_text: str = ""
    round: int = 1


class HighlightAskRequest(BaseModel):
    selected_text: str
    full_note: str = ""
    question: str = ""


class FolderCreateRequest(BaseModel):
    name: str


class SaveNoteRequest(BaseModel):
    title: str
    raw_text: str
    source_type: str = "text"
    summary_rows: list[dict[str, str]] = []
    folder_name: str = "預設資料夾"


class AddQuizBankRequest(BaseModel):
    note_title: str
    questions: list[dict[str, Any]]


def load_flags() -> dict:
    if not FLAGS_PATH.exists():
        return json.loads(json.dumps(DEFAULT_FLAGS))
    return json.loads(FLAGS_PATH.read_text(encoding="utf-8"))


def save_flags(data: dict) -> None:
    FLAGS_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def is_on(flag: str, user_id: str) -> bool:
    flags = load_flags()
    cfg = flags.get(flag, {})
    if not cfg.get("enabled", False):
        return False
    h = hashlib.sha256(f"{flag}:{user_id}".encode("utf-8")).hexdigest()
    bucket = int(h, 16) % 100
    return bucket < cfg.get("rollout", 100)


def verify_user(
    x_user_id: Optional[str],
    x_user_role: Optional[str],
) -> str:
    if not x_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing user identity (X-User-Id). 請先切換為已登入身分。",
        )
    if x_user_role not in {"student", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: role '{x_user_role or 'none'}' does not have permission.",
        )
    return x_user_id


def verify_access_and_flag(
    flag_name: str,
    x_user_id: Optional[str],
    x_user_role: Optional[str],
) -> str:
    user_id = verify_user(x_user_id, x_user_role)
    if not is_on(flag_name, user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Blocked by server: '{flag_name}' is currently OFF.",
        )
    return user_id


@app.on_event("startup")
def on_startup() -> None:
    storage.init_db()


@app.get("/", response_class=HTMLResponse)
def view_note(
    request: Request,
    user_id: str = "student-01",
    role: str = "student",
):
    flags = load_flags()
    effective_uid = user_id if user_id != "anonymous" else "student-01"
    quiz_on = is_on("ai_quiz_generator", effective_uid)
    summary_v2_on = is_on("ai_structured_summary_v2", effective_uid)
    return templates.TemplateResponse(
        request=request,
        name="note.html",
        context={
            "user_id": user_id,
            "role": role,
            "quiz_on": quiz_on,
            "summary_v2_on": summary_v2_on,
            "flags": flags,
        },
    )


@app.post("/toggle/{flag_name}")
def quick_toggle(
    flag_name: str,
    user_id: str = "student-01",
    role: str = "student",
):
    flags = load_flags()
    if flag_name not in flags:
        raise HTTPException(status_code=404, detail="Flag not found")
    flags[flag_name]["enabled"] = not flags[flag_name].get("enabled", False)
    save_flags(flags)
    return RedirectResponse(url=f"/?user_id={user_id}&role={role}", status_code=303)


@app.post("/api/notes/parse-file")
def parse_file_endpoint(
    payload: ParseFileRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    t0 = time.perf_counter()
    uid = verify_user(x_user_id, x_user_role)
    try:
        raw_bytes = base64.b64decode(payload.content_base64)
        result = note_engine.parse_uploaded_file(payload.filename, raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=400, detail="檔案編碼格式錯誤，請確認後重新上傳。")

    latency = (time.perf_counter() - t0) * 1000
    storage.log_telemetry(
        uid,
        "file_parse",
        is_on("ai_quiz_generator", uid),
        is_on("ai_structured_summary_v2", uid),
        latency,
        200,
        result["source_type"],
    )
    return result


@app.get("/api/notes/summary-v2")
def get_structured_summary_legacy(
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    verified_user = verify_access_and_flag("ai_structured_summary_v2", x_user_id, x_user_role)
    return {
        "status": "ok",
        "user_id": verified_user,
        "flag": "ai_structured_summary_v2",
        "format": "core_concepts_and_comparison_table",
        "rows": [
            {"concept": "Feature Toggle", "point": "控制功能 ON / OFF 與 rollout 比例，必要時可作 Kill Switch。"},
            {"concept": "Server-side Check", "point": "前端隱藏僅為 UI 體驗，後端 API 仍須驗證身分（401）與權限（403）。"},
        ],
    }


@app.post("/api/notes/summary-v2")
def generate_structured_summary_api(
    payload: Optional[NoteTextRequest] = Body(default=None),
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    t0 = time.perf_counter()
    uid_for_log = x_user_id or "anonymous"
    quiz_flag = is_on("ai_quiz_generator", uid_for_log)
    summary_flag = is_on("ai_structured_summary_v2", uid_for_log)
    try:
        verified_user = verify_access_and_flag("ai_structured_summary_v2", x_user_id, x_user_role)
        note_text = (payload.note_text if payload else "").strip()
        if not note_text:
            raise HTTPException(status_code=400, detail="請先輸入或上傳筆記內容再整理摘要。")
        result = note_engine.generate_structured_summary(note_text)
        latency = (time.perf_counter() - t0) * 1000
        storage.log_telemetry(verified_user, "summary_generate", quiz_flag, summary_flag, latency, 200, result["mode"])
        return {
            "status": "ok",
            "user_id": verified_user,
            "flag": "ai_structured_summary_v2",
            "format": "core_concepts_and_comparison_table",
            "latency_ms": round(latency, 1),
            **result,
        }
    except HTTPException as exc:
        latency = (time.perf_counter() - t0) * 1000
        storage.log_telemetry(uid_for_log, "summary_generate", quiz_flag, summary_flag, latency, exc.status_code, str(exc.detail))
        raise


@app.post("/api/notes/quiz")
def generate_quiz(
    payload: Optional[NoteTextRequest] = Body(default=None),
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    t0 = time.perf_counter()
    uid_for_log = x_user_id or "anonymous"
    quiz_flag = is_on("ai_quiz_generator", uid_for_log)
    summary_flag = is_on("ai_structured_summary_v2", uid_for_log)
    try:
        verified_user = verify_access_and_flag("ai_quiz_generator", x_user_id, x_user_role)
        note_text = (payload.note_text if payload else "").strip() or (
            "Feature Toggle：控制功能開關與灰度比例。\n"
            "Server-side Check：後端必須驗證 401 與 403 權限。\n"
            "HDD：透過成功指標與護欄指標驗證假設。"
        )
        variant_round = payload.round if payload else 1
        result = note_engine.generate_quiz_questions(note_text, variant_round=variant_round)
        latency = (time.perf_counter() - t0) * 1000
        storage.log_telemetry(verified_user, "quiz_generate", quiz_flag, summary_flag, latency, 200, f"round={variant_round}")
        return {
            "status": "ok",
            "user_id": verified_user,
            "flag": "ai_quiz_generator",
            "round": variant_round,
            "latency_ms": round(latency, 1),
            **result,
        }
    except HTTPException as exc:
        latency = (time.perf_counter() - t0) * 1000
        storage.log_telemetry(uid_for_log, "quiz_generate", quiz_flag, summary_flag, latency, exc.status_code, str(exc.detail))
        raise


@app.post("/api/ai/ask-selection")
def ask_ai_on_selection(
    payload: HighlightAskRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    t0 = time.perf_counter()
    uid = verify_user(x_user_id, x_user_role)
    try:
        result = note_engine.answer_highlighted_text(payload.selected_text, payload.full_note, payload.question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    latency = (time.perf_counter() - t0) * 1000
    storage.log_telemetry(
        uid,
        "ask_selection",
        is_on("ai_quiz_generator", uid),
        is_on("ai_structured_summary_v2", uid),
        latency,
        200,
        result["mode"],
    )
    return {"status": "ok", "latency_ms": round(latency, 1), **result}


@app.get("/api/folders")
def api_list_folders(
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    return {"folders": storage.list_folders(uid)}


@app.post("/api/folders")
def api_create_folder(
    payload: FolderCreateRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="資料夾名稱不可為空。")
    folder = storage.create_folder(uid, payload.name)
    return {"status": "ok", "folder": folder}


@app.get("/api/notes")
def api_list_notes(
    folder_name: Optional[str] = None,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    return {"notes": storage.list_notes(uid, folder_name)}


@app.post("/api/notes")
def api_save_note(
    payload: SaveNoteRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    if not payload.raw_text.strip():
        raise HTTPException(status_code=400, detail="筆記內容不可為空。")
    note = storage.save_note(
        user_id=uid,
        title=payload.title,
        raw_text=payload.raw_text,
        source_type=payload.source_type,
        summary_rows=payload.summary_rows,
        folder_name=payload.folder_name,
    )
    return {"status": "ok", "note": note}


@app.delete("/api/notes/{note_id}")
def api_delete_note(
    note_id: int,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    deleted = storage.delete_note(uid, note_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到該筆記或無權刪除。")
    return {"status": "ok"}


@app.get("/api/quiz-bank")
def api_list_quiz_bank(
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    return {"items": storage.list_quiz_bank(uid)}


@app.post("/api/quiz-bank")
def api_add_quiz_bank(
    payload: AddQuizBankRequest,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    if not payload.questions:
        raise HTTPException(status_code=400, detail="沒有可加入題庫的題目。")
    added = storage.add_quiz_items(uid, payload.note_title, payload.questions)
    return {"status": "ok", "added_count": len(added), "items": added}


@app.delete("/api/quiz-bank/{item_id}")
def api_delete_quiz_item(
    item_id: int,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    uid = verify_user(x_user_id, x_user_role)
    deleted = storage.delete_quiz_item(uid, item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到該題目。")
    return {"status": "ok"}


@app.get("/api/telemetry/summary")
def api_telemetry_summary():
    return storage.get_telemetry_summary()
