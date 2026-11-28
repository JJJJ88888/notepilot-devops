import json
from fastapi.testclient import TestClient
import app_guard

client = TestClient(app_guard.app)


def setup_temp_flags(tmp_path, monkeypatch, quiz_on: bool, summary_on: bool):
    temp_flags = tmp_path / "flags.json"
    data = {
        "ai_quiz_generator": {"enabled": quiz_on, "rollout": 100},
        "ai_structured_summary_v2": {"enabled": summary_on, "rollout": 100},
    }
    temp_flags.write_text(json.dumps(data, indent=2), encoding="utf-8")
    monkeypatch.setattr(app_guard, "FLAGS_PATH", temp_flags)


def test_missing_auth_returns_401(tmp_path, monkeypatch):
    setup_temp_flags(tmp_path, monkeypatch, quiz_on=True, summary_on=True)
    res = client.post("/api/notes/quiz")
    assert res.status_code == 401


def test_wrong_role_returns_403(tmp_path, monkeypatch):
    setup_temp_flags(tmp_path, monkeypatch, quiz_on=True, summary_on=True)
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "guest-01", "X-User-Role": "guest"},
    )
    assert res.status_code == 403


def test_flag_off_returns_403(tmp_path, monkeypatch):
    setup_temp_flags(tmp_path, monkeypatch, quiz_on=False, summary_on=True)
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "stu-01", "X-User-Role": "student"},
    )
    assert res.status_code == 403


def test_valid_role_and_flag_on_returns_200(tmp_path, monkeypatch):
    setup_temp_flags(tmp_path, monkeypatch, quiz_on=True, summary_on=True)
    res_quiz = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "stu-01", "X-User-Role": "student"},
    )
    res_sum = client.get(
        "/api/notes/summary-v2",
        headers={"X-User-Id": "stu-01", "X-User-Role": "student"},
    )
    assert res_quiz.status_code == 200
    assert res_sum.status_code == 200