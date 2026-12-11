import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

DB_PATH = Path(__file__).resolve().parent / "notepilot.db"

DEFAULT_FOLDERS = ["預設資料夾"]

QUIZ_TAG_STOP_WORDS = {
    "q1", "q2", "q3", "round", "在筆記中", "核心內涵為", "核心重點即為",
    "符號為", "根據筆記", "筆記中", "對應筆記", "下列", "何者",
    "敘述", "選項", "說明", "內容", "正確", "錯誤", "驗證",
    "根據", "只有", "一項", "概念", "重點", "考點", "筆記",
    "是什麼", "關於", "哪一項", "以下", "下列敘述",
    "http", "https", "www", "網址", "連結",
}


def clean_quiz_tags(item: dict[str, Any], limit: int = 4) -> list[str]:
    raw_tags = item.get("tags", [])
    candidates: list[str] = []
    for tag in raw_tags:
        clean = str(tag).strip(" #，、。；;:.")
        if clean:
            candidates.append(clean)

    title = str(item.get("note_title", "")).strip()
    if title and title not in {"未命名筆記", "考前筆記", "權限筆記"}:
        candidates.insert(0, title)

    explanation = str(item.get("explanation", "")).strip()
    if ":" in explanation or "：" in explanation:
        prefix = re.split(r"[：:]", explanation, maxsplit=1)[0].strip()
        if prefix:
            candidates.insert(0, prefix)

    options = item.get("options", [])
    answer_index = int(item.get("answer_index", 0) or 0)
    if 0 <= answer_index < len(options):
        candidates.append(str(options[answer_index]).strip())

    candidates.extend(re.findall(
        r"[A-Za-z][A-Za-z0-9_\-]{1,19}|[\u4e00-\u9fff]{2,12}",
        f"{item.get('question', '')} {explanation}",
    ))

    result: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        clean = re.sub(r"\s+", "", candidate).strip("[](){} ")
        key = clean.lower()
        if not clean or len(clean) > 20 or key in QUIZ_TAG_STOP_WORDS or key in seen:
            continue
        if re.fullmatch(r"q\d+|round\s*#?\d*|\d+", key):
            continue
        if re.search(r"(步驟|投影片|投影頁|pdf第).*\d+", key) or re.search(r"\b\d+\s*/\s*\d+\b", key):
            continue
        seen.add(key)
        result.append(clean)
        if len(result) >= limit:
            break
    return result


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
                tags_json TEXT NOT NULL DEFAULT '[]',
                knowledge_graph_json TEXT NOT NULL DEFAULT '{}',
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
                correct_streak INTEGER NOT NULL DEFAULT 0,
                correct_count INTEGER NOT NULL DEFAULT 0,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                mastered INTEGER NOT NULL DEFAULT 0,
                tags_json TEXT NOT NULL DEFAULT '[]',
                folder_name TEXT NOT NULL DEFAULT '預設資料夾',
                created_at TEXT NOT NULL
            )
            """
        )
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(quiz_bank)").fetchall()}
        if "wrong_count" not in cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN wrong_count INTEGER NOT NULL DEFAULT 0")
        quiz_cols = {row["name"] for row in conn.execute("PRAGMA table_info(quiz_bank)").fetchall()}
        if "correct_streak" not in quiz_cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN correct_streak INTEGER NOT NULL DEFAULT 0")
        if "correct_count" not in quiz_cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN correct_count INTEGER NOT NULL DEFAULT 0")
        if "attempt_count" not in quiz_cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0")
        if "mastered" not in quiz_cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN mastered INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            "UPDATE quiz_bank SET attempt_count = CASE WHEN attempt_count <= 0 THEN correct_count + wrong_count ELSE attempt_count END"
        )
        if "tags_json" not in quiz_cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
        if "folder_name" not in quiz_cols:
            conn.execute("ALTER TABLE quiz_bank ADD COLUMN folder_name TEXT NOT NULL DEFAULT '預設資料夾'")
        conn.execute(
            """
            UPDATE quiz_bank
            SET folder_name = COALESCE(
                (SELECT n.folder_name FROM notes n
                 WHERE n.user_id = quiz_bank.user_id AND n.title = quiz_bank.note_title
                 ORDER BY n.id DESC LIMIT 1),
                '預設資料夾'
            )
            WHERE folder_name = '預設資料夾'
            """
        )
        note_cols = {row["name"] for row in conn.execute("PRAGMA table_info(notes)").fetchall()}
        if "tags_json" not in note_cols:
            conn.execute("ALTER TABLE notes ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
        if "knowledge_graph_json" not in note_cols:
            conn.execute("ALTER TABLE notes ADD COLUMN knowledge_graph_json TEXT NOT NULL DEFAULT '{}'")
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
        conn.execute(
            """
            UPDATE notes
            SET folder_name = '預設資料夾'
            WHERE user_id = ? AND folder_name = '重要考點收藏'
            """,
            (user_id,),
        )
        conn.execute(
            """
            UPDATE quiz_bank
            SET folder_name = '預設資料夾'
            WHERE user_id = ? AND folder_name = '重要考點收藏'
            """,
            (user_id,),
        )
        conn.execute(
            "DELETE FROM folders WHERE user_id = ? AND name = '重要考點收藏'",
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
    tags: Optional[list[str]] = None,
    knowledge_graph: Optional[dict[str, Any]] = None,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    ensure_default_folders(user_id, db_path)
    target_folder = folder_name.strip() or "預設資料夾"
    create_folder(user_id, target_folder, db_path)
    now = _utc_now()
    clean_tags = [str(tag).strip() for tag in (tags or []) if str(tag).strip()]
    clean_graph = knowledge_graph if isinstance(knowledge_graph, dict) else {}
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO notes (user_id, title, raw_text, source_type, summary_json, folder_name, tags_json, knowledge_graph_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                title.strip() or "未命名筆記",
                raw_text,
                source_type or "text",
                json.dumps(summary_rows, ensure_ascii=False),
                target_folder,
                json.dumps(clean_tags[:8], ensure_ascii=False),
                json.dumps(clean_graph, ensure_ascii=False),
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
        "tags": clean_tags[:8],
        "knowledge_graph": clean_graph,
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
    item["tags"] = json.loads(item.pop("tags_json", "[]"))
    item["knowledge_graph"] = json.loads(item.pop("knowledge_graph_json", "{}"))
    return item


def update_note_analysis(
    user_id: str,
    note_id: int,
    summary_rows: list[dict[str, str]],
    tags: list[str],
    knowledge_graph: dict[str, Any],
    db_path: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            UPDATE notes
            SET summary_json = ?, tags_json = ?, knowledge_graph_json = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                json.dumps(summary_rows, ensure_ascii=False),
                json.dumps(tags[:8], ensure_ascii=False),
                json.dumps(knowledge_graph, ensure_ascii=False),
                note_id,
                user_id,
            ),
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
    item["tags"] = json.loads(item.pop("tags_json", "[]"))
    item["knowledge_graph"] = json.loads(item.pop("knowledge_graph_json", "{}"))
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
        item["tags"] = json.loads(item.pop("tags_json", "[]"))
        item["knowledge_graph"] = json.loads(item.pop("knowledge_graph_json", "{}"))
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
    folder_name: str = "預設資料夾",
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    init_db(db_path)
    now = _utc_now()
    inserted: list[dict[str, Any]] = []
    with get_connection(db_path) as conn:
        for q in questions:
            tags = [str(tag).strip() for tag in q.get("tags", []) if str(tag).strip()]
            stop_tags = {
                "q1", "q2", "q3", "round", "在筆記中", "核心內涵為", "核心重點即為",
                "符號為", "根據筆記", "筆記中", "對應筆記", "下列", "何者",
                "敘述", "選項", "說明", "內容", "正確", "錯誤", "驗證",
            }
            tags = [tag for tag in tags if tag.lower() not in stop_tags]
            if not tags:
                combined = f"{q['question']} {q.get('explanation', '')}"
                tags = []
                stop_tags = {
                    "q1", "q2", "q3", "round", "在筆記中", "核心內涵為", "核心重點即為",
                    "符號為", "根據筆記", "筆記中", "對應筆記", "下列", "何者",
                    "敘述", "選項", "說明", "內容", "正確", "錯誤", "驗證",
                }
                for word in re.findall(r"[A-Za-z][A-Za-z0-9_\-]{1,19}|[\u4e00-\u9fff]{2,12}", combined):
                    if word.lower() not in stop_tags and word not in tags:
                        tags.append(word)
                    if len(tags) >= 5:
                        break
            cur = conn.execute(
                """
                INSERT INTO quiz_bank (user_id, note_title, question, options_json, answer_index, explanation, wrong_count, correct_streak, correct_count, attempt_count, mastered, tags_json, folder_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, 0, ?, ?, ?)
                """,
                (
                    user_id,
                    note_title.strip() or "未命名筆記",
                    q["question"],
                    json.dumps(q["options"], ensure_ascii=False),
                    int(q.get("answer_index", 0)),
                    q.get("explanation", ""),
                    json.dumps(tags[:5], ensure_ascii=False),
                    folder_name.strip() or "預設資料夾",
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
                    "correct_streak": 0,
                    "correct_count": 0,
                    "attempt_count": 0,
                    "mastered": 0,
                    "tags": tags[:5],
                    "folder_name": folder_name.strip() or "預設資料夾",
                    "created_at": now,
                }
            )
        conn.commit()
    return inserted


def get_quiz_mastery(
    user_id: str,
    concept: str,
    folder_name: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> int:
    init_db(db_path)
    normalized = re.sub(r"\s+", "", concept).lower()
    if not normalized:
        return 0
    with get_connection(db_path) as conn:
        if folder_name and folder_name != "ALL":
            rows = conn.execute(
                "SELECT * FROM quiz_bank WHERE user_id = ? AND folder_name = ?",
                (user_id, folder_name),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM quiz_bank WHERE user_id = ?",
                (user_id,),
            ).fetchall()

    correct_total = 0
    attempt_total = 0
    matched = False
    mastered = False
    for row in rows:
        item = dict(row)
        text_parts = [
            item.get("note_title", ""),
            item.get("question", ""),
            item.get("explanation", ""),
        ]
        try:
            text_parts.extend(json.loads(item.get("tags_json", "[]")))
        except Exception:
            pass
        searchable = re.sub(r"\s+", "", " ".join(str(part) for part in text_parts)).lower()
        if normalized not in searchable and not any(
            re.sub(r"\s+", "", str(tag)).lower() in normalized
            for tag in json.loads(item.get("tags_json", "[]"))
        ):
            continue
        matched = True
        correct = int(item.get("correct_count", 0) or 0)
        wrong = int(item.get("wrong_count", 0) or 0)
        attempts = int(item.get("attempt_count", 0) or 0)
        if attempts <= 0:
            attempts = correct + wrong
        correct_total += correct
        attempt_total += attempts
        mastered = mastered or int(item.get("mastered", 0) or 0) == 1

    if not matched or attempt_total <= 0:
        return 100 if mastered else 0
    if mastered:
        return 100
    return max(0, min(100, round(correct_total * 100 / attempt_total)))


def list_quiz_bank(user_id: str, folder_name: Optional[str] = None, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        if folder_name and folder_name != "ALL":
            rows = conn.execute(
                "SELECT * FROM quiz_bank WHERE user_id = ? AND folder_name = ? ORDER BY wrong_count DESC, id DESC",
                (user_id, folder_name),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM quiz_bank WHERE user_id = ? ORDER BY wrong_count DESC, id DESC",
                (user_id,),
            ).fetchall()
    result = []
    with get_connection(db_path) as conn:
        for r in rows:
            item = dict(r)
            item["options"] = json.loads(item.pop("options_json", "[]"))
            item["tags"] = json.loads(item.pop("tags_json", "[]"))
            item.setdefault("correct_count", 0)
            item.setdefault("attempt_count", 0)
            item.setdefault("correct_streak", 0)
            item.setdefault("correct_count", 0)
            item.setdefault("attempt_count", 0)
            item.setdefault("mastered", 0)
            cleaned_tags = clean_quiz_tags(item)
            conn.execute(
                "UPDATE quiz_bank SET tags_json = ? WHERE id = ? AND user_id = ?",
                (json.dumps(cleaned_tags, ensure_ascii=False), item["id"], user_id),
            )
            item["tags"] = cleaned_tags
            result.append(item)
        conn.commit()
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
                "UPDATE quiz_bank SET wrong_count = wrong_count + 1, correct_streak = 0, attempt_count = attempt_count + 1, mastered = 0 WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            )
        else:
            conn.execute(
                "UPDATE quiz_bank SET correct_count = correct_count + 1, correct_streak = correct_streak + 1, attempt_count = attempt_count + 1 WHERE id = ? AND user_id = ?",
                (item_id, user_id),
            )
        row = conn.execute(
            "SELECT * FROM quiz_bank WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        ).fetchone()
        if not row:
            conn.commit()
            return None
        item = dict(row)
        streak = int(item.get("correct_streak", 0))
        item["options"] = json.loads(item.pop("options_json", "[]"))
        item["tags"] = json.loads(item.pop("tags_json", "[]"))
        if is_correct and streak >= 2:
            conn.execute("UPDATE quiz_bank SET mastered = 1 WHERE id = ? AND user_id = ?", (item_id, user_id))
            conn.commit()
            item["mastered"] = True
            return item
        conn.commit()
        item["mastered"] = False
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
