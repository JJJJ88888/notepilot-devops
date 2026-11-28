##此檔案用於自動化測試

import json
from fastapi.testclient import TestClient
import app_guard

client = TestClient(app_guard.app)


def write_flags(quiz_enabled: bool, summary_enabled: bool):
    data = {
        "ai_quiz_generator": {"enabled": quiz_enabled, "rollout": 100},
        "ai_structured_summary_v2": {"enabled": summary_enabled, "rollout": 100},
    }
    app_guard.FLAGS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def test_missing_user_returns_401():
    write_flags(True, True)
    res = client.post("/api/notes/quiz", headers={"X-User-Role": "student"})
    assert res.status_code == 401


def test_invalid_role_returns_403():
    write_flags(True, True)
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "u1", "X-User-Role": "guest"},
    )
    assert res.status_code == 403


def test_flag_off_returns_403():
    write_flags(False, True)
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "u1", "X-User-Role": "student"},
    )
    assert res.status_code == 403


def test_authorized_and_flag_on_returns_200():
    write_flags(True, True)
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "u1", "X-User-Role": "student"},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "ok"