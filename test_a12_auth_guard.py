from fastapi.testclient import TestClient
import main


client = TestClient(main.app)


def test_missing_user_returns_401():
    res = client.post("/api/notes/quiz", json={"note_text": "test", "round": 1})
    assert res.status_code == 401


def test_invalid_role_returns_403():
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "guest-01", "X-User-Role": "guest"},
        json={"note_text": "test", "round": 1},
    )
    assert res.status_code == 403


def test_flag_off_returns_403(monkeypatch):
    monkeypatch.setattr(main, "is_on", lambda flag, user_id: False)
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "student-01", "X-User-Role": "student"},
        json={"note_text": "test", "round": 1},
    )
    assert res.status_code == 403


def test_authorized_and_flag_on_returns_200(monkeypatch):
    monkeypatch.setattr(main, "is_on", lambda flag, user_id: True)
    res = client.post(
        "/api/notes/quiz",
        headers={"X-User-Id": "student-01", "X-User-Role": "student"},
        json={"note_text": "Feature Toggle 測試筆記", "round": 1},
    )
    assert res.status_code == 200