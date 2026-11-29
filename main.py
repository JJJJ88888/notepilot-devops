import hashlib
import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

app = FastAPI(title="NotePilot - Designer UI & Toggle Demo")
templates = Jinja2Templates(directory="templates")
FLAGS_PATH = Path("flags.json")

DEFAULT_FLAGS = {
    "ai_quiz_generator": {"enabled": True, "rollout": 100},
    "ai_structured_summary_v2": {"enabled": True, "rollout": 100},
}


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


def verify_access_and_flag(
    flag_name: str,
    x_user_id: Optional[str],
    x_user_role: Optional[str],
) -> str:
    if not x_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing user identity (X-User-Id). 請先切換為已登入身分。",
        )
    allowed_roles = {"student", "admin"}
    if x_user_role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Forbidden: role '{x_user_role or 'none'}' does not have permission.",
        )
    if not is_on(flag_name, x_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Blocked by server: '{flag_name}' is currently OFF.",
        )
    return x_user_id


@app.get("/", response_class=HTMLResponse)
def view_note(
    request: Request,
    user_id: str = "student-01",
    role: str = "student",
):
    flags = load_flags()
    effective_uid = user_id if user_id != "anonymous" else ""
    quiz_on = is_on("ai_quiz_generator", effective_uid) if effective_uid else is_on("ai_quiz_generator", "student-01")
    summary_v2_on = is_on("ai_structured_summary_v2", effective_uid) if effective_uid else is_on("ai_structured_summary_v2", "student-01")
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
    return RedirectResponse(
        url=f"/?user_id={user_id}&role={role}",
        status_code=303,
    )


@app.post("/api/notes/quiz")
def generate_quiz(
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    verified_user = verify_access_and_flag("ai_quiz_generator", x_user_id, x_user_role)
    return {
        "status": "ok",
        "user_id": verified_user,
        "flag": "ai_quiz_generator",
        "questions": [
            "Q1: Feature Toggle 的主要用途與 Kill Switch 機制為何？",
            "Q2: 為什麼前端隱藏按鈕不等於後端的存取控制（Access Control）？",
            "Q3: 在假設驅動開發（HDD）中，護欄指標（Guardrail Metric）扮演什麼角色？",
        ],
    }


@app.get("/api/notes/summary-v2")
def get_structured_summary(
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
            {
                "concept": "Feature Toggle",
                "point": "控制功能 ON / OFF 與 rollout 比例，必要時可作 Kill Switch。",
            },
            {
                "concept": "Server-side Check",
                "point": "前端隱藏僅為 UI 體驗，後端 API 仍須驗證身分（401）與權限/開關（403）。",
            },
            {
                "concept": "HDD Metrics",
                "point": "同時追蹤成功指標（點擊/儲存率）與護欄指標（延遲與錯誤率）。",
            },
        ],
    }
