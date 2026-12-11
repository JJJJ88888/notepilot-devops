import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path(__file__).resolve().parent / "notepilot.db"

DEFAULT_FOLDERS = ["預設資料夾", "重要考點收藏"]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = db_path or DB_PATH
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(user_id, name)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                title TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'text',
                summary_json TEXT NOT NULL,
                folder_name TEXT NOT NULL DEFAULT '預設資料夾',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS quiz_bank (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                note_title TEXT NOT NULL,
                question TEXT NOT NULL,
                options_json TEXT NOT NULL,
                answer_index INTEGER NOT NULL,
                explanation TEXT NOT NULL,
                wrong_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(quiz_bank)").fetchall()}
        if "wrong_count" not in cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN wrong_count INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS telemetry_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                event_name TEXT NOT NULL,
                quiz_flag_on INTEGER NOT NULL,
                summary_flag_on INTEGER NOT NULL,
                latency_ms REAL NOT NULL,
                status_code INTEGER NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def ensure_default_folders(user_id: str, db_path: Optional[Path] = None) -> None:
    init_db(db_path)
    now = _utc_now()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            DELETE FROM folders
            WHERE user_id = ? AND name = 'DevSecOps 期中複習'
              AND NOT EXISTS (
                  SELECT 1 FROM notes WHERE notes.user_id = folders.user_id AND notes.folder_name = 'DevSecOps 期中複習'
              )
            """,
            (user_id,),
        )
        for folder in DEFAULT_FOLDERS:
            conn.execute(
                "INSERT OR IGNORE INTO folders (user_id, name, created_at) VALUES (?, ?, ?)",
                (user_id, folder, now),
            )
        conn.commit()


def list_folders(user_id: str, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    ensure_default_folders(user_id, db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT f.id, f.name, f.created_at,
                   COUNT(n.id) AS note_count
            FROM folders f
            LEFT JOIN notes n
              ON n.user_id = f.user_id AND n.folder_name = f.name
            WHERE f.user_id = ?
            GROUP BY f.id, f.name, f.created_at
            ORDER BY f.id ASC
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def create_folder(user_id: str, name: str, db_path: Optional[Path] = None) -> dict[str, Any]:
    ensure_default_folders(user_id, db_path)
    clean_name = name.strip()
    now = _utc_now()
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO folders (user_id, name, created_at) VALUES (?, ?, ?)",
            (user_id, clean_name, now),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, user_id, name, created_at FROM folders WHERE user_id = ? AND name = ?",
            (user_id, clean_name),
        ).fetchone()
    return dict(row)


def delete_folder(user_id: str, folder_name: str, db_path: Optional[Path] = None) -> bool:
    clean_name = folder_name.strip()
    if not clean_name or clean_name == "預設資料夾":
        return False
    ensure_default_folders(user_id, db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE notes SET folder_name = '預設資料夾' WHERE user_id = ? AND folder_name = ?",
            (user_id, clean_name),
        )
        cur = conn.execute(
            "DELETE FROM folders WHERE user_id = ? AND name = ?",
            (user_id, clean_name),
        )
        conn.commit()
        return cur.rowcount > 0


def save_note(
    user_id: str,
    title: str,
    raw_text: str,
    source_type: str,
    summary_rows: list[dict[str, str]],
    folder_name: str,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    ensure_default_folders(user_id, db_path)
    target_folder = folder_name.strip() or "預設資料夾"
    create_folder(user_id, target_folder, db_path)
    now = _utc_now()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO notes (user_id, title, raw_text, source_type, summary_json, folder_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                title.strip() or "未命名筆記",
                raw_text,
                source_type or "text",
                json.dumps(summary_rows, ensure_ascii=False),
                target_folder,
                now,
            ),
        )
        conn.commit()
        note_id = cur.lastrowid
    return {
        "id": note_id,
        "user_id": user_id,
        "title": title.strip() or "未命名筆記",
        "raw_text": raw_text,
        "source_type": source_type or "text",
        "summary_rows": summary_rows,
        "folder_name": target_folder,
        "created_at": now,
    }


def move_note_to_folder(
    user_id: str,
    note_id: int,
    target_folder: str,
    db_path: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    clean_folder = target_folder.strip() or "預設資料夾"
    create_folder(user_id, clean_folder, db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE notes SET folder_name = ? WHERE id = ? AND user_id = ?",
            (clean_folder, note_id, user_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM notes WHERE id = ? AND user_id = ?",
            (note_id, user_id),
        ).fetchone()
    item = dict(row)
    item["summary_rows"] = json.loads(item.pop("summary_json", "[]"))
    return item


def list_notes(
    user_id: str,
    folder_name: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        if folder_name and folder_name != "ALL":
            rows = conn.execute(
                """
                SELECT * FROM notes
                WHERE user_id = ? AND folder_name = ?
                ORDER BY id DESC
                """,
                (user_id, folder_name),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? ORDER BY id DESC",
                (user_id,),
            ).fetchall()
    result = []
    for r in rows:
        item = dict(r)
        item["summary_rows"] = json.loads(item.pop("summary_json", "[]"))
        result.append(item)
    return result


def delete_note(user_id: str, note_id: int, db_path: Optional[Path] = None) -> bool:
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM notes WHERE id = ? AND user_id = ?",
            (note_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0


def add_quiz_items(
    user_id: str,
    note_title: str,
    questions: list[dict[str, Any]],
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    init_db(db_path)
    now = _utc_now()
    inserted: list[dict[str, Any]] = []
    with get_connection(db_path) as conn:
        for q in questions:
            cur = conn.execute(
                """
                INSERT INTO quiz_bank (user_id, note_title, question, options_json, answer_index, explanation, wrong_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    user_id,
                    note_title.strip() or "未命名筆記",
                    q["question"],
                    json.dumps(q["options"], ensure_ascii=False),
                    int(q.get("answer_index", 0)),
                    q.get("explanation", ""),
                    now,
                ),
            )
            inserted.append(
                {
                    "id": cur.lastrowid,
                    "user_id": user_id,
                    "note_title": note_title.strip() or "未命名筆記",
                    "question": q["question"],
                    "options": q["options"],
                    "answer_index": int(q.get("answer_index", 0)),
                    "explanation": q.get("explanation", ""),
                    "wrong_count": 0,
                    "created_at": now,
                }
            )
        conn.commit()
    return inserted


def list_quiz_bank(user_id: str, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM quiz_bank WHERE user_id = ? ORDER BY wrong_count DESC, id DESC",
            (user_id,),
        ).fetchall()
    result = []
    for r in rows:
        item = dict(r)
        item["options"] = json.loads(item.pop("options_json", "[]"))
        result.append(item)
    return result


def record_quiz_attempt(
    user_id: str,
    item_id: int,
    is_correct: bool,
    db_path: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        if not is_correct:
            conn.execute(
                "UPDATE quiz_bank SET wrong_count = wrong_count + 1 WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            )
            conn.commit()
        row = conn.execute(
            "SELECT * FROM quiz_bank WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["options"] = json.loads(item.pop("options_json", "[]"))
    return item


def delete_quiz_item(user_id: str, item_id: int, db_path: Optional[Path] = None) -> bool:
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM quiz_bank WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0


def log_telemetry(
    user_id: str,
    event_name: str,
    quiz_flag_on: bool,
    summary_flag_on: bool,
    latency_ms: float,
    status_code: int,
    detail: str = "",
    db_path: Optional[Path] = None,
) -> None:
    init_db(db_path)
    now = _utc_now()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO telemetry_events
              (user_id, event_name, quiz_flag_on, summary_flag_on, latency_ms, status_code, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                event_name,
                1 if quiz_flag_on else 0,
                1 if summary_flag_on else 0,
                round(float(latency_ms), 2),
                int(status_code),
                detail,
                now,
            ),
        )
        conn.commit()


def get_telemetry_summary(db_path: Optional[Path] = None) -> dict[str, Any]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM telemetry_events ORDER BY id DESC LIMIT 100"
        ).fetchall()

    events = [dict(r) for r in rows]
    quiz_events = [e for e in events if e["event_name"] == "quiz_generate"]
    on_quiz = [e for e in quiz_events if e["quiz_flag_on"] == 1]
    off_quiz = [e for e in quiz_events if e["quiz_flag_on"] == 0]

    def _avg_latency(items: list[dict[str, Any]]) -> float:
        if not items:
            return 0.0
        return round(sum(float(i["latency_ms"]) for i in items) / len(items), 1)

    return {
        "total_events": len(events),
        "quiz_clicks": len(quiz_events),
        "avg_latency_ms": _avg_latency(events),
        "variants": {
            "ON": {
                "count": len(on_quiz),
                "avg_latency_ms": _avg_latency(on_quiz),
                "success_count": sum(1 for e in on_quiz if e["status_code"] == 200),
            },
            "OFF": {
                "count": len(off_quiz),
                "avg_latency_ms": _avg_latency(off_quiz),
                "blocked_403_count": sum(1 for e in off_quiz if e["status_code"] == 403),
            },
        },
        "recent_events": events[:8],
    }
