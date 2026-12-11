import base64
import hashlib
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import jwt
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

import note_engine
import storage


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    storage.init_db()
    yield


app = FastAPI(title="NotePilot - Full Learning & Telemetry App", lifespan=lifespan)
templates = Jinja2Templates(directory="templates")
FLAGS_PATH = Path("flags.json")

ALLOWED_ROLES = {"student", "admin"}
ADMIN_ONLY_ROLES = {"admin"}
JWT_SECRET = os.getenv("JWT_SECRET", "notepilot-dev-session-secret-key")
JWT_ALGORITHM = "HS256"
SESSION_COOKIE_NAME = "notepilot_token"

DEMO_USERS = {
    "student-01": {"password": "note1234", "role": "student"},
    "admin-01": {"password": "admin1234", "role": "admin"},
    "guest-01": {"password": "guest1234", "role": "guest"},
}

DEFAULT_FLAGS = {
    "ai_quiz_generator": {"enabled": True, "rollout": 100},
    "ai_structured_summary_v2": {"enabled": True, "rollout": 100},
}


class LoginRequest(BaseModel):
    username: str
    password: str


class ParseFileRequest(BaseModel):
    filename: str
    content_base64: str


class NoteTextRequest(BaseModel):
    note_text: str = ""
    round: int = 1
    folder_name: str = "ALL"


class HighlightAskRequest(BaseModel):
    selected_text: str
    full_note: str = ""
    question: str = ""


class FolderCreateRequest(BaseModel):
    name: str


class MoveNoteRequest(BaseModel):
    folder_name: str


class SaveNoteRequest(BaseModel):
    title: str
    raw_text: str
    source_type: str = "text"
    summary_rows: list[dict[str, str]] = []
    folder_name: str = "預設資料夾"
    tags: list[str] = []
    knowledge_graph: dict[str, Any] = {}


class AddQuizBankRequest(BaseModel):
    note_title: str
    questions: list[dict[str, Any]]
    folder_name: str = "預設資料夾"


class QuizAttemptRequest(BaseModel):
    is_correct: bool


def _create_session_token(user_id: str, role: str) -> str:
    payload = {
        "sub": user_id,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=12),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _read_session_from_cookie(request: Request) -> Optional[dict[str, str]]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    try:
        decoded = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        uid = str(decoded.get("sub", "")).strip()
        role = str(decoded.get("role", "")).strip().lower()
        if uid and role:
            return {"user_id": uid, "role": role}
    except Exception:
        return None
    return None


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


def get_current_user(
    x_user_id: Optional[str] = Header(default=None),
) -> str:
    """AuthN：未提供有效使用者身分時回傳 401。"""
    if not x_user_id or not x_user_id.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing user identity (X-User-Id). 請先登入或提供身分標頭。",
        )
    return x_user_id.strip()


def require_roles(allowed_roles: set[str]) -> Callable[..., tuple[str, str]]:
    """AuthZ (RBAC)：驗證角色權限，不足時回傳 403。"""

    def _dependency(
        user_id: str = Depends(get_current_user),
        x_user_role: Optional[str] = Header(default=None),
    ) -> tuple[str, str]:
        role = (x_user_role or "").strip().lower()
        if role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: role '{x_user_role or 'none'}' does not have permission.",
            )
        return user_id, role

    return _dependency


def require_flag(flag_name: str) -> Callable[..., str]:
    """Feature Toggle 守衛：檢查 is_on(flag, user_id)，關閉時回傳 403。"""

    def _dependency(
        auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
    ) -> str:
        user_id, _ = auth_ctx
        if not is_on(flag_name, user_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Blocked by server: '{flag_name}' is currently OFF.",
            )
        return user_id

    return _dependency


def verify_user(
    x_user_id: Optional[str],
    x_user_role: Optional[str],
) -> str:
    """保留相容函式，供既有呼叫端或測試直接調用。"""
    uid = get_current_user(x_user_id)
    role = (x_user_role or "").strip().lower()
    if role not in ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: role '{x_user_role or 'none'}' does not have permission.",
        )
    return uid


def verify_access_and_flag(
    flag_name: str,
    x_user_id: Optional[str],
    x_user_role: Optional[str],
) -> str:
    """保留相容函式：先驗證身分與角色，再檢查 is_on(flag_name, user_id)。"""
    user_id = verify_user(x_user_id, x_user_role)
    if not is_on(flag_name, user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Blocked by server: '{flag_name}' is currently OFF.",
        )
    return user_id


@app.post("/api/auth/login")
def api_login(payload: LoginRequest):
    username = payload.username.strip()
    user_rec = DEMO_USERS.get(username)
    if not user_rec or user_rec["password"] != payload.password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="帳號或密碼錯誤，請檢查後重試。",
        )
    token = _create_session_token(username, user_rec["role"])
    resp = JSONResponse({"status": "ok", "user_id": username, "role": user_rec["role"]})
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=43200,
    )
    return resp


@app.post("/api/auth/logout")
def api_logout():
    resp = JSONResponse({"status": "ok"})
    resp.delete_cookie(key=SESSION_COOKIE_NAME)
    return resp


@app.get("/", response_class=HTMLResponse)
def view_note(
    request: Request,
    user_id: Optional[str] = None,
    role: Optional[str] = None,
):
    session_user = _read_session_from_cookie(request)
    is_admin_session = bool(session_user and session_user.get("role") == "admin")

    if session_user is None and user_id is None:
        return templates.TemplateResponse(request=request, name="login.html", context={})

    if session_user and not is_admin_session:
        active_uid = session_user["user_id"]
        active_role = session_user["role"]
    else:
        active_uid = user_id if user_id is not None else (session_user["user_id"] if session_user else "student-01")
        active_role = role if role is not None else (session_user["role"] if session_user else "student")

    flags = load_flags()
    effective_uid = active_uid if active_uid != "anonymous" else "student-01"
    quiz_on = is_on("ai_quiz_generator", effective_uid)
    summary_v2_on = is_on("ai_structured_summary_v2", effective_uid)
    return templates.TemplateResponse(
        request=request,
        name="note.html",
        context={
            "user_id": active_uid,
            "role": active_role,
            "is_admin_session": is_admin_session,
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
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    _ = auth_ctx
    flags = load_flags()
    if flag_name not in flags:
        raise HTTPException(status_code=404, detail="Flag not found")
    flags[flag_name]["enabled"] = not flags[flag_name].get("enabled", False)
    save_flags(flags)
    return {"status": "ok", "flag": flag_name, "enabled": flags[flag_name]["enabled"]}


@app.post("/api/notes/parse-file")
def parse_file_endpoint(
    payload: ParseFileRequest,
    uid: str = Depends(require_roles(ALLOWED_ROLES)),
):
    actual_uid = uid[0] if isinstance(uid, tuple) else uid
    t0 = time.perf_counter()
    try:
        raw_bytes = base64.b64decode(payload.content_base64)
        result = note_engine.parse_uploaded_file(payload.filename, raw_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=400, detail="檔案編碼格式錯誤，請確認後重新上傳。")

    latency = (time.perf_counter() - t0) * 1000
    storage.log_telemetry(
        actual_uid,
        "file_parse",
        is_on("ai_quiz_generator", actual_uid),
        is_on("ai_structured_summary_v2", actual_uid),
        latency,
        200,
        result["source_type"],
    )
    return result


@app.get("/api/notes/summary-v2")
def get_structured_summary_legacy(
    verified_user: str = Depends(require_flag("ai_structured_summary_v2")),
):
    return {
        "status": "ok",
        "user_id": verified_user,
        "flag": "ai_structured_summary_v2",
        "format": "core_concepts_and_comparison_table",
        "tags": ["Feature Toggle", "401", "403", "Server-side Check"],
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
            "tags": note_engine.generate_concept_tags(note_text, result.get("rows", [])),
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
        quiz_tags = note_engine.generate_concept_tags(note_text, limit=4)
        for question in result.get("questions", []):
            question["tags"] = quiz_tags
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
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    t0 = time.perf_counter()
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
def api_list_folders(auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES))):
    uid, _ = auth_ctx
    return {"folders": storage.list_folders(uid)}


@app.post("/api/folders")
def api_create_folder(
    payload: FolderCreateRequest,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="資料夾名稱不可為空。")
    folder = storage.create_folder(uid, payload.name)
    return {"status": "ok", "folder": folder}


@app.delete("/api/folders/{folder_name}")
def api_delete_folder(
    folder_name: str,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    if folder_name.strip() == "預設資料夾":
        raise HTTPException(status_code=400, detail="預設資料夾不可刪除。")
    deleted = storage.delete_folder(uid, folder_name)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到該資料夾。")
    return {"status": "ok"}


@app.get("/api/notes")
def api_list_notes(
    folder_name: Optional[str] = None,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    return {"notes": storage.list_notes(uid, folder_name)}


@app.post("/api/notes")
def api_save_note(
    payload: SaveNoteRequest,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    if not payload.raw_text.strip():
        raise HTTPException(status_code=400, detail="筆記內容不可為空。")
    note = storage.save_note(
        user_id=uid,
        title=payload.title,
        raw_text=payload.raw_text,
        source_type=payload.source_type,
        summary_rows=payload.summary_rows,
        folder_name=payload.folder_name,
        tags=payload.tags,
        knowledge_graph=payload.knowledge_graph,
    )
    return {"status": "ok", "note": note}


@app.patch("/api/notes/{note_id}/move")
def api_move_note(
    note_id: int,
    payload: MoveNoteRequest,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    moved = storage.move_note_to_folder(uid, note_id, payload.folder_name)
    if not moved:
        raise HTTPException(status_code=404, detail="找不到該筆記或無權移動。")
    return {"status": "ok", "note": moved}


@app.post("/api/notes/{note_id}/refresh")
def api_refresh_note(
    note_id: int,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    notes = [note for note in storage.list_notes(uid) if note["id"] == note_id]
    if not notes:
        raise HTTPException(status_code=404, detail="找不到該筆記或無權重新整理。")

    note = notes[0]
    raw_text = str(note.get("raw_text", "")).strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="此筆記沒有可重新整理的內容。")

    summary = note_engine.generate_structured_summary(raw_text)
    summary_rows = summary.get("rows", [])
    tags = note_engine.generate_concept_tags(raw_text, summary_rows, limit=6)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []
    seen: set[str] = set()
    for idx, row in enumerate(summary_rows[:8]):
        concept = str(row.get("concept", "")).strip()
        if not concept or concept in seen:
            continue
        seen.add(concept)
        nodes.append({
            "id": f"node-{len(nodes) + 1}",
            "label": concept[:20],
            "detail": str(row.get("point", ""))[:90] or "核心觀念節點",
            "mastery": storage.get_quiz_mastery(uid, concept, note.get("folder_name", "ALL")),
            "category": "當前筆記",
        })
    for i in range(len(nodes) - 1):
        edges.append({
            "source": nodes[i]["id"],
            "target": nodes[i + 1]["id"],
            "relation": "延伸應用" if i % 2 == 0 else "前置依賴",
        })
    review_schedule = [
        {
            "concept": node["label"],
            "mastery": node["mastery"],
            "when": ["今天（優先複習）", "1 天後（間隔強化）", "3 天後（定期回顧）", "7 天後（長期記憶）"][idx % 4],
            "action": f"複習「{node['label']}」並完成 1 題關聯測驗",
        }
        for idx, node in enumerate(sorted(nodes, key=lambda item: item["mastery"])[:4])
    ]
    knowledge_graph = {"nodes": nodes, "edges": edges, "review_schedule": review_schedule}

    refreshed = storage.update_note_analysis(uid, note_id, summary_rows, tags, knowledge_graph)
    if not refreshed:
        raise HTTPException(status_code=404, detail="重新整理筆記失敗。")
    return {"status": "ok", "note": refreshed}


@app.delete("/api/notes/{note_id}")
def api_delete_note(
    note_id: int,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    deleted = storage.delete_note(uid, note_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到該筆記或無權刪除。")
    return {"status": "ok"}


@app.get("/api/quiz-bank")
def api_list_quiz_bank(folder_name: str = "ALL", auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES))):
    uid, _ = auth_ctx
    return {"items": storage.list_quiz_bank(uid, folder_name)}


@app.post("/api/quiz-bank")
def api_add_quiz_bank(
    payload: AddQuizBankRequest,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    if not payload.questions:
        raise HTTPException(status_code=400, detail="沒有可加入題庫的題目。")
    added = storage.add_quiz_items(uid, payload.note_title, payload.questions, payload.folder_name)
    return {"status": "ok", "added_count": len(added), "items": added}


@app.post("/api/quiz-bank/{item_id}/attempt")
def api_record_quiz_attempt(
    item_id: int,
    payload: QuizAttemptRequest,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    updated = storage.record_quiz_attempt(uid, item_id, payload.is_correct)
    if not updated:
        raise HTTPException(status_code=404, detail="找不到該題目。")
    storage.log_telemetry(
        uid,
        "quiz_attempt",
        is_on("ai_quiz_generator", uid),
        is_on("ai_structured_summary_v2", uid),
        1.0,
        200,
        f"correct={payload.is_correct}",
    )
    return {"status": "ok", "item": updated}


@app.delete("/api/quiz-bank/{item_id}")
def api_delete_quiz_item(
    item_id: int,
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    deleted = storage.delete_quiz_item(uid, item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到該題目。")
    return {"status": "ok"}


@app.get("/api/telemetry/summary")
def api_telemetry_summary(auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES))):
    _ = auth_ctx
    return storage.get_telemetry_summary()


@app.post("/api/knowledge-graph")
def generate_knowledge_graph_api(
    payload: Optional[NoteTextRequest] = Body(default=None),
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    t0 = time.perf_counter()
    note_text = (payload.note_text if payload else "").strip()
    folder_name = payload.folder_name if payload else "ALL"
    saved_notes = storage.list_notes(uid, folder_name if folder_name != "ALL" else None)

    nodes = []
    edges = []
    seen_concepts = set()

    if note_text:
        for idx, (concept, desc) in enumerate(note_engine._split_note_facts(note_text)[:8]):
            label = concept.strip()[:20]
            if not label or label in seen_concepts:
                continue
            seen_concepts.add(label)
            nodes.append({
                "id": f"node-{len(nodes) + 1}",
                "label": label,
                "detail": desc.strip()[:90] or "核心觀念節點",
                "mastery": storage.get_quiz_mastery(uid, label, folder_name),
                "category": "當前筆記",
            })

    for sn in saved_notes[:8]:
        if len(nodes) >= 8:
            break
        for row in sn.get("summary_rows", [])[:8]:
            if len(nodes) >= 8:
                break
            label = str(row.get("concept", "")).strip()[:20]
            if not label or label in seen_concepts:
                continue
            seen_concepts.add(label)
            nodes.append({
                "id": f"node-{len(nodes) + 1}",
                "label": label,
                "detail": str(row.get("point", "")).strip()[:90] or "收藏筆記核心考點",
                "mastery": storage.get_quiz_mastery(uid, label, folder_name),
                "category": "收藏摘要",
            })
        if len(nodes) >= 8:
            break
        label = (sn.get("title") or "").strip()[:20]
        if not label or label in seen_concepts:
            continue
        seen_concepts.add(label)
        nodes.append({
            "id": f"node-{len(nodes) + 1}",
            "label": label,
            "detail": (sn.get("raw_text") or "")[:80] or "歷史收藏重點",
            "mastery": storage.get_quiz_mastery(uid, label, folder_name),
            "category": "歷史收藏",
        })

    if not nodes:
        return {
            "status": "ok",
            "user_id": uid,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "nodes": [],
            "edges": [],
            "review_schedule": [],
            "folder_name": folder_name,
            "empty": True,
            "message": "此資料夾尚未收藏筆記摘要，請先在收藏中心加入筆記。",
        }

    for i in range(len(nodes) - 1):
        edges.append({
            "source": nodes[i]["id"],
            "target": nodes[i + 1]["id"],
            "relation": "延伸應用" if i % 2 == 0 else "前置依賴",
        })
    if len(nodes) >= 3:
        edges.append({
            "source": nodes[0]["id"],
            "target": nodes[-1]["id"],
            "relation": "架構閉環",
        })

    sorted_for_review = sorted(nodes, key=lambda x: x["mastery"])
    review_intervals = ["今天（優先複習）", "1 天後（間隔強化）", "3 天後（定期回顧）", "7 天後（長期記憶）"]
    review_schedule = []
    for idx, item in enumerate(sorted_for_review[:4]):
        review_schedule.append({
            "concept": item["label"],
            "mastery": item["mastery"],
            "when": review_intervals[idx % len(review_intervals)],
            "action": f"複習「{item['label']}」並完成 1 題關聯測驗",
        })

    latency = (time.perf_counter() - t0) * 1000
    storage.log_telemetry(
        uid,
        "knowledge_graph_generate",
        is_on("ai_quiz_generator", uid),
        is_on("ai_structured_summary_v2", uid),
        latency,
        200,
        f"nodes={len(nodes)}",
    )
    return {
        "status": "ok",
        "user_id": uid,
        "latency_ms": round(latency, 1),
        "nodes": nodes,
        "edges": edges,
        "review_schedule": review_schedule,
    }


@app.post("/api/cram-mode")
def api_quick_cram_mode(
    payload: Optional[NoteTextRequest] = Body(default=None),
    auth_ctx: tuple[str, str] = Depends(require_roles(ALLOWED_ROLES)),
):
    uid, _ = auth_ctx
    t0 = time.perf_counter()
    note_text = (payload.note_text if payload else "").strip()
    folder_name = payload.folder_name if payload else "ALL"

    summary_points: list[dict[str, str]] = []
    seen_concepts: set[str] = set()

    if note_text:
        parsed = note_engine.generate_structured_summary(note_text)
        for row in parsed.get("rows", []):
            concept = str(row.get("concept", "")).strip()
            if concept and concept not in seen_concepts:
                seen_concepts.add(concept)
                summary_points.append({"concept": concept, "point": str(row.get("point", "")), "source": "當前筆記"})

    for saved in storage.list_notes(uid, folder_name if folder_name != "ALL" else None)[:6]:
        for row in saved.get("summary_rows", []):
            concept = str(row.get("concept", "")).strip()
            if concept and concept not in seen_concepts:
                seen_concepts.add(concept)
                summary_points.append({
                    "concept": concept,
                    "point": str(row.get("point", "")),
                    "source": saved.get("title", "收藏筆記"),
                })

    bank_items = storage.list_quiz_bank(uid, folder_name)
    high_freq_mistakes = sorted(
        bank_items,
        key=lambda x: (int(x.get("wrong_count", 0)), int(x.get("id", 0))),
        reverse=True,
    )

    latency = (time.perf_counter() - t0) * 1000
    storage.log_telemetry(
        uid,
        "cram_mode_open",
        is_on("ai_quiz_generator", uid),
        is_on("ai_structured_summary_v2", uid),
        latency,
        200,
        f"points={len(summary_points)},mistakes={len(high_freq_mistakes)}",
    )
    return {
        "status": "ok",
        "user_id": uid,
        "latency_ms": round(latency, 1),
        "summary_points": summary_points[:10],
        "high_freq_mistakes": high_freq_mistakes[:8],
    }
