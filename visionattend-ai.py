import logging
import os
import sqlite3
import threading
from datetime import datetime
from typing import Any, Dict, List

logger = logging.getLogger("vision_attend.db")

DB_PATH = "attendance_analytics.db"
KNOWN_FACES_DIR = "known_faces"
_db_lock = threading.Lock()


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _db_lock:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS attendance_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT NOT NULL,
                    full_name TEXT NOT NULL,
                    session_date TEXT NOT NULL,
                    check_in_time TEXT NOT NULL,
                    observed_emotion TEXT DEFAULT 'Neutral',
                    status TEXT DEFAULT 'Present',
                    UNIQUE(student_id, session_date)
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS emotion_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_date TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    emotion_label TEXT NOT NULL
                )
            """)

            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_attendance_date
                ON attendance_logs(session_date)
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_emotion_date
                ON emotion_metrics(session_date)
            """)

            conn.commit()
            logger.info("Database initialized successfully.")
        finally:
            conn.close()


def mark_attendance(student_id: str, full_name: str, emotion: str) -> bool:
    """Marks a student present once per day. Returns True if newly inserted."""
    today = datetime.now().strftime("%Y-%m-%d")
    now_time = datetime.now().strftime("%I:%M:%S %p")

    with _db_lock:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR IGNORE INTO attendance_logs
                (student_id, full_name, session_date, check_in_time, observed_emotion, status)
                VALUES (?, ?, ?, ?, ?, 'Present')
                """,
                (student_id, full_name, today, now_time, emotion.capitalize()),
            )
            conn.commit()
            inserted = cursor.rowcount > 0
            if inserted:
                logger.info("Marked attendance: %s (%s)", full_name, student_id)
            return inserted
        except sqlite3.Error as exc:
            logger.error("Failed to mark attendance for %s: %s", student_id, exc)
            return False
        finally:
            conn.close()


def log_emotion(emotion: str) -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    now_ts = datetime.now().strftime("%H:%M:%S")

    with _db_lock:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO emotion_metrics (session_date, recorded_at, emotion_label)
                VALUES (?, ?, ?)
                """,
                (today, now_ts, emotion.lower()),
            )
            conn.commit()
        except sqlite3.Error as exc:
            logger.error("Failed to log emotion '%s': %s", emotion, exc)
        finally:
            conn.close()


def get_dashboard_summary() -> Dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d")

    with _db_lock:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT student_id AS id, full_name AS name, check_in_time AS time,
                       observed_emotion AS emotion, status
                FROM attendance_logs
                WHERE session_date = ?
                ORDER BY id ASC
                """,
                (today,),
            )
            attendance: List[Dict[str, Any]] = [dict(row) for row in cursor.fetchall()]

            cursor.execute(
                """
                SELECT emotion_label, COUNT(*) AS cnt
                FROM emotion_metrics
                WHERE session_date = ?
                GROUP BY emotion_label
                """,
                (today,),
            )
            raw_emotions = {row["emotion_label"]: row["cnt"] for row in cursor.fetchall()}
        finally:
            conn.close()

    registered_count = 0
    if os.path.exists(KNOWN_FACES_DIR):
        registered_count = sum(
            1
            for f in os.listdir(KNOWN_FACES_DIR)
            if f.lower().endswith((".jpg", ".jpeg", ".png"))
        )

    grouped_emotions = [
        {"label": "Neutral / Focused", "count": raw_emotions.get("neutral", 0), "color": "#3b82f6"},
        {"label": "Happy / Engaged", "count": raw_emotions.get("happy", 0), "color": "#10b981"},
        {"label": "Surprised / Curious", "count": raw_emotions.get("surprise", 0), "color": "#f59e0b"},
        {
            "label": "Confused / Sad",
            "count": (
                raw_emotions.get("sad", 0)
                + raw_emotions.get("fear", 0)
                + raw_emotions.get("angry", 0)
            ),
            "color": "#e11d48",
        },
    ]

    return {
        "attendance": attendance,
        "emotions": grouped_emotions,
        "registered_count": registered_count,
    }
