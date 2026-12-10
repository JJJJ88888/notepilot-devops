import base64
import io
import json
import zipfile

from fastapi.testclient import TestClient

import main
import storage

client = TestClient(main.app)
AUTH_HEADERS = {"X-User-Id": "student-01", "X-User-Role": "student"}


def _setup_isolated_env(monkeypatch, tmp_path, quiz_on=True, summary_on=True):
    db_file = tmp_path / "test_notepilot.db"
    flags_file = tmp_path / "flags.json"
    flags_file.write_text(
        json.dumps(
            {
                "ai_quiz_generator": {"enabled": quiz_on, "rollout": 100},
                "ai_structured_summary_v2": {"enabled": summary_on, "rollout": 100},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(storage, "DB_PATH", db_file)
    monkeypatch.setattr(main, "FLAGS_PATH", flags_file)


def _build_minimal_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("latin-1"))
    return bytes(out)


def test_parse_pptx_docx_and_jpg(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path)

    pptx_buf = io.BytesIO()
    with zipfile.ZipFile(pptx_buf, "w") as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>DevSecOps Slide 1</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
        )
    res_ppt = client.post(
        "/api/notes/parse-file",
        headers=AUTH_HEADERS,
        json={"filename": "lecture.pptx", "content_base64": base64.b64encode(pptx_buf.getvalue()).decode()},
    )
    assert res_ppt.status_code == 200
    assert "DevSecOps Slide 1" in res_ppt.json()["extracted_text"]

    docx_buf = io.BytesIO()
    with zipfile.ZipFile(docx_buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Feature Toggle Word Note</w:t></w:r></w:p></w:body></w:document>",
        )
    res_doc = client.post(
        "/api/notes/parse-file",
        headers=AUTH_HEADERS,
        json={"filename": "notes.docx", "content_base64": base64.b64encode(docx_buf.getvalue()).decode()},
    )
    assert res_doc.status_code == 200
    assert "Feature Toggle Word Note" in res_doc.json()["extracted_text"]

    fake_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF"
    res_jpg = client.post(
        "/api/notes/parse-file",
        headers=AUTH_HEADERS,
        json={"filename": "whiteboard.jpg", "content_base64": base64.b64encode(fake_jpg).decode()},
    )
    assert res_jpg.status_code == 200
    assert res_jpg.json()["source_type"] == "jpg"


def test_parse_pdf(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path)
    pdf_bytes = _build_minimal_pdf("NotePilot PDF Test")
    res = client.post(
        "/api/notes/parse-file",
        headers=AUTH_HEADERS,
        json={"filename": "slides.pdf", "content_base64": base64.b64encode(pdf_bytes).decode()},
    )
    assert res.status_code == 200
    assert res.json()["source_type"] == "pdf"
    assert "NotePilot PDF Test" in res.json()["extracted_text"]


def test_dynamic_summary_and_quiz_regeneration(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path, quiz_on=True, summary_on=True)
    sample_note = (
        "CI 持續整合：每次 PR 自動驗證語法與測試。\n"
        "最小權限：伺服器端強制檢查 401 與 403。\n"
        "HDD 假設驅動：以成功指標與護欄指標評估。"
    )

    sum_res = client.post("/api/notes/summary-v2", headers=AUTH_HEADERS, json={"note_text": sample_note})
    assert sum_res.status_code == 200
    assert len(sum_res.json()["rows"]) >= 3

    q1 = client.post("/api/notes/quiz", headers=AUTH_HEADERS, json={"note_text": sample_note, "round": 1})
    q2 = client.post("/api/notes/quiz", headers=AUTH_HEADERS, json={"note_text": sample_note, "round": 2})
    assert q1.status_code == 200 and q2.status_code == 200
    assert len(q1.json()["questions"]) == 3
    assert q1.json()["questions"][0]["question"] != q2.json()["questions"][0]["question"]


def test_folders_notes_quiz_bank_and_highlight_ai(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path)

    f_res = client.post("/api/folders", headers=AUTH_HEADERS, json={"name": "期末衝刺"})
    assert f_res.status_code == 200
    folder_names = [f["name"] for f in client.get("/api/folders", headers=AUTH_HEADERS).json()["folders"]]
    assert "DevSecOps 期中複習" not in folder_names

    n_res = client.post(
        "/api/notes",
        headers=AUTH_HEADERS,
        json={
            "title": "Week 12 筆記",
            "raw_text": "SQLite 輕量儲存與反白問 AI 測試",
            "source_type": "text",
            "summary_rows": [{"concept": "SQLite", "point": "單檔儲存"}],
            "folder_name": "預設資料夾",
        },
    )
    assert n_res.status_code == 200
    note_id = n_res.json()["note"]["id"]

    move_res = client.patch(f"/api/notes/{note_id}/move", headers=AUTH_HEADERS, json={"folder_name": "期末衝刺"})
    assert move_res.status_code == 200
    assert move_res.json()["note"]["folder_name"] == "期末衝刺"
    notes = client.get("/api/notes?folder_name=期末衝刺", headers=AUTH_HEADERS).json()["notes"]
    assert len(notes) == 1

    ask_res = client.post(
        "/api/ai/ask-selection",
        headers=AUTH_HEADERS,
        json={"selected_text": "SQLite 輕量儲存", "full_note": "SQLite 輕量儲存與反白問 AI 測試"},
    )
    assert ask_res.status_code == 200
    assert "SQLite" in ask_res.json()["answer"]

    qb_res = client.post(
        "/api/quiz-bank",
        headers=AUTH_HEADERS,
        json={
            "note_title": "Week 12 筆記",
            "questions": [{"question": "Q1", "options": ["A", "B", "C", "D"], "answer_index": 0, "explanation": "ok"}],
        },
    )
    assert qb_res.status_code == 200
    assert qb_res.json()["added_count"] == 1
    assert len(client.get("/api/quiz-bank", headers=AUTH_HEADERS).json()["items"]) == 1


def test_flag_off_blocks_and_logs_telemetry(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path, quiz_on=False, summary_on=False)
    blocked = client.post("/api/notes/quiz", headers=AUTH_HEADERS, json={"note_text": "test", "round": 1})
    assert blocked.status_code == 403

    tel = client.get("/api/telemetry/summary", headers=AUTH_HEADERS).json()
    assert tel["quiz_clicks"] == 1
    assert tel["variants"]["OFF"]["blocked_403_count"] == 1


def test_cram_mode_and_wrong_count_tracking(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path)

    qb_res = client.post(
        "/api/quiz-bank",
        headers=AUTH_HEADERS,
        json={
            "note_title": "考前筆記",
            "questions": [
                {"question": "簡單題", "options": ["A", "B", "C", "D"], "answer_index": 0, "explanation": "ok"},
                {"question": "高頻易錯題", "options": ["A", "B", "C", "D"], "answer_index": 1, "explanation": "重點"},
            ],
        },
    )
    assert qb_res.status_code == 200
    items = qb_res.json()["items"]
    hard_id = items[1]["id"]

    for _ in range(2):
        att = client.post(f"/api/quiz-bank/{hard_id}/attempt", headers=AUTH_HEADERS, json={"is_correct": False})
        assert att.status_code == 200
        assert att.json()["item"]["wrong_count"] >= 1

    unauth = client.post("/api/cram-mode", json={"note_text": "測試"})
    assert unauth.status_code == 401

    cram = client.post(
        "/api/cram-mode",
        headers=AUTH_HEADERS,
        json={"note_text": "RBAC 權限：後端必須驗證 401 與 403。"},
    )
    assert cram.status_code == 200
    data = cram.json()
    assert len(data["summary_points"]) >= 1
    assert data["high_freq_mistakes"][0]["question"] == "高頻易錯題"
    assert data["high_freq_mistakes"][0]["wrong_count"] == 2


def test_login_and_admin_only_role_switcher(monkeypatch, tmp_path):
    _setup_isolated_env(monkeypatch, tmp_path)
    local_client = TestClient(main.app)

    landing = local_client.get("/")
    assert landing.status_code == 200
    assert "登入 NotePilot" in landing.text

    bad_login = local_client.post("/api/auth/login", json={"username": "student-01", "password": "wrong"})
    assert bad_login.status_code == 401

    stu_login = local_client.post("/api/auth/login", json={"username": "student-01", "password": "note1234"})
    assert stu_login.status_code == 200
    stu_home = local_client.get("/")
    assert stu_home.status_code == 200
    assert "admin-role-switcher" not in stu_home.text
    assert "admin-telemetry-panel" not in stu_home.text

    adm_login = local_client.post("/api/auth/login", json={"username": "admin-01", "password": "admin1234"})
    assert adm_login.status_code == 200
    adm_home = local_client.get("/")
    assert adm_home.status_code == 200
    assert "admin-role-switcher" in adm_home.text
    assert "admin-telemetry-panel" in adm_home.text
