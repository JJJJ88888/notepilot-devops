##此檔案負責：
##1. 身分／角色驗證（AuthN / AuthZ）：透過 Header（例如 X-User-Role 與 X-User-Id）判斷使用者身分與角色；若缺少角色或角色不是允許的身分（例如 student / admin），回傳 401 或 403。
##2. 功能開關檢查（is_on）：讀取 flags.json，若 enabled 為 false 或 rollout 未命中，回傳 403。

import hashlib
import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, status

BASE_DIR = Path(__file__).resolve().parent
FLAGS_PATH = BASE_DIR / "flags.json"

app = FastAPI(title="NotePilot Guard API")


def load_flags() -> dict:
    if not FLAGS_PATH.exists():
        return {}
    return json.loads(FLAGS_PATH.read_text(encoding="utf-8"))


def is_on(flag: str, user_id: str) -> bool:
    flags = load_flags()
    cfg = flags.get(flag, {})
    if not cfg.get("enabled", False):
        return False
    digest = hashlib.sha256(f"{flag}:{user_id}".encode("utf-8")).hexdigest()
    bucket = int(digest, 16) % 100
    return bucket < cfg.get("rollout", 100)


def verify_access_and_flag(
    flag_name: str,
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
) -> str:
    # 1. AuthN：未提供使用者身分時回傳 401
    if not x_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing user identity (X-User-Id).",
        )

    # 2. AuthZ：角色不在允許清單時回傳 403
    allowed_roles = {"student", "admin"}
    if x_user_role not in allowed_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: insufficient role permissions.",
        )

    # 3. Feature Toggle：開關關閉或未命中 rollout 時回傳 403
    if not is_on(flag_name, x_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Blocked by server: '{flag_name}' is currently OFF.",
        )

    return x_user_id


@app.post("/api/notes/quiz")
def generate_quiz(
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    user_id = verify_access_and_flag("ai_quiz_generator", x_user_id, x_user_role)
    return {
        "status": "ok",
        "user_id": user_id,
        "flag": "ai_quiz_generator",
        "questions": [
            "Q1: 為什麼後端需要驗證角色與功能開關？",
            "Q2: 前端隱藏按鈕為何不能取代伺服器端檢查？",
            "Q3: 開關關閉時 API 應回傳什麼狀態碼？",
        ],
    }


@app.get("/api/notes/summary-v2")
def get_summary_v2(
    x_user_id: Optional[str] = Header(default=None),
    x_user_role: Optional[str] = Header(default=None),
):
    user_id = verify_access_and_flag("ai_structured_summary_v2", x_user_id, x_user_role)
    return {
        "status": "ok",
        "user_id": user_id,
        "flag": "ai_structured_summary_v2",
        "format": "core_concepts_and_comparison_table",
    }