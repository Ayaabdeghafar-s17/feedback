"""
Database layer for Reviews Analyzer
SQLite database for approved students, admins, services, reviews and problems.

Install: no extra packages required (uses Python's sqlite3).
Passwords must be hashed by the authentication layer (e.g. Argon2/bcrypt)
before passing password_hash to this module. Never store plain-text passwords.
"""

from pathlib import Path
from contextlib import contextmanager
import sqlite3
from typing import Iterable, Optional, Sequence

DB_PATH = Path(__file__).resolve().with_name("database.db")


def connect_db():
    """Open the project database and enable foreign-key enforcement."""
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_connection():
    """Connection context that commits/rolls back and always closes SQLite."""
    conn = connect_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _columns(conn, table_name):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})")}


def create_tables():
    """Create all tables and apply safe, repeatable small migrations."""
    with db_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('student', 'admin')),
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT,
                ssn TEXT UNIQUE,
                CHECK (
                    (role = 'student' AND ssn IS NOT NULL)
                    OR
                    (role = 'admin' AND ssn IS NULL AND password_hash IS NOT NULL)
                )
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS services (
                service_id INTEGER PRIMARY KEY AUTOINCREMENT,
                service_name TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS reviews (
                review_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                service_id INTEGER NOT NULL,
                feedback TEXT,
                rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
                sentiment TEXT CHECK (
                    sentiment IS NULL OR
                    sentiment IN ('positive', 'negative', 'neutral')
                ),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id),
                FOREIGN KEY (service_id) REFERENCES services(service_id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS problems (
                problem_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                service_id INTEGER NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'in progress', 'solved')),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id),
                FOREIGN KEY (service_id) REFERENCES services(service_id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS problem_reviews (
                problem_id INTEGER NOT NULL,
                review_id INTEGER NOT NULL,
                PRIMARY KEY (problem_id, review_id),
                FOREIGN KEY (problem_id) REFERENCES problems(problem_id)
                    ON DELETE CASCADE,
                FOREIGN KEY (review_id) REFERENCES reviews(review_id)
                    ON DELETE CASCADE
            )
        """)

        # Migration for databases created by the older version.
        if "sentiment" not in _columns(conn, "reviews"):
            conn.execute("""
                ALTER TABLE reviews ADD COLUMN sentiment TEXT
                CHECK (sentiment IS NULL OR
                       sentiment IN ('positive', 'negative', 'neutral'))
            """)

        conn.execute("""
            UPDATE reviews
            SET created_at = CURRENT_TIMESTAMP
            WHERE created_at IS NULL OR created_at = ''
        """)


def analyze_sentiment(rating):
    """Simple rating-based sentiment classification."""
    rating = int(rating)
    if not 1 <= rating <= 5:
        raise ValueError("Rating must be between 1 and 5.")
    if rating <= 2:
        return "negative"
    if rating == 3:
        return "neutral"
    return "positive"


# -------------------- Student/admin account operations --------------------

def insert_students(students: Iterable[Sequence[str]]):
    """
    Add students approved by Student Affairs.

    Each record must be (ssn, name, email).
    Students are added without a password; they set one after verification.
    """
    records = []
    for student in students:
        if len(student) != 3:
            raise ValueError("Each student must be (ssn, name, email).")
        ssn, name, email = (str(value).strip() for value in student)
        if not ssn or not name or not email:
            raise ValueError("Student SSN, name and email are required.")
        if not ssn.isdigit() or len(ssn) != 14:
            raise ValueError("Each student SSN must contain exactly 14 digits.")
        records.append((name, "student", email, None, ssn))

    with db_connection() as conn:
        conn.executemany("""
            INSERT INTO users (name, role, email, password_hash, ssn)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(ssn) DO UPDATE SET
                name = excluded.name,
                email = excluded.email
            WHERE users.role = 'student'
        """, records)


def check_student(ssn):
    """Return an approved student record by national ID, or None."""
    ssn = str(ssn).strip()
    with db_connection() as conn:
        return conn.execute("""
            SELECT user_id, name, email, role, ssn, password_hash
            FROM users
            WHERE ssn = ? AND role = 'student'
        """, (ssn,)).fetchone()


def create_student_password(ssn, email, password_hash):
    """
    Set a student's password only if SSN and registered email match.
    password_hash must already be securely hashed by the caller.
    Returns True if the password was set, otherwise False.
    """
    if not password_hash:
        raise ValueError("A password hash is required.")
    with db_connection() as conn:
        cursor = conn.execute("""
            UPDATE users
            SET password_hash = ?
            WHERE ssn = ?
              AND email = ? COLLATE NOCASE
              AND role = 'student'
              AND password_hash IS NULL
        """, (password_hash, str(ssn).strip(), str(email).strip()))
        return cursor.rowcount == 1


def insert_admin(name, email, password_hash):
    """Create an admin account. The supplied password must already be hashed."""
    if not all((name, email, password_hash)):
        raise ValueError("Admin name, email and password hash are required.")
    with db_connection() as conn:
        cursor = conn.execute("""
            INSERT INTO users (name, role, email, password_hash, ssn)
            VALUES (?, 'admin', ?, ?, NULL)
        """, (name.strip(), email.strip(), password_hash))
        return cursor.lastrowid


def select_user(ssn):
    """Return (user_id, name) for an approved student."""
    with db_connection() as conn:
        return conn.execute("""
            SELECT user_id, name
            FROM users
            WHERE ssn = ? AND role = 'student'
        """, (str(ssn).strip(),)).fetchone()


def get_user_by_email(email, role=None):
    with db_connection() as conn:
        if role:
            return conn.execute("""
                SELECT * FROM users
                WHERE email = ? COLLATE NOCASE AND role = ?
            """, (email.strip(), role)).fetchone()
        return conn.execute("""
            SELECT * FROM users WHERE email = ? COLLATE NOCASE
        """, (email.strip(),)).fetchone()


# -------------------- Service operations --------------------

def insert_services(services=None):
    """Insert default services once, or insert the supplied iterable.

    Each supplied record is (service_name, description, is_active).
    """
    if services is None:
        services = [
            ("Library", "Library facilities and available resources.", 1),
            ("Wi-Fi", "Internet connectivity and network services.", 1),
            ("Student affairs", "Student records, enrollment and administrative assistance.", 1),
            ("Classrooms", "Classroom facilities, seating and learning environment.", 1),
            ("Labs", "Laboratory facilities and available equipment.", 1),
            ("Course Books & Materials", "Availability and accessibility of learning materials.", 1),
            ("Assignments", "Assignment submission and related academic services.", 0),
            ("Quizzes", "Online quizzes and assessment services.", 0),
            ("Midterm Exams", "Midterm examination arrangements and services.", 0),
        ]
    with db_connection() as conn:
        conn.executemany("""
            INSERT OR IGNORE INTO services
                (service_name, description, is_active)
            VALUES (?, ?, ?)
        """, services)


def select_service(active_only=False):
    with db_connection() as conn:
        if active_only:
            return conn.execute("""
                SELECT * FROM services WHERE is_active = 1 ORDER BY service_id
            """).fetchall()
        return conn.execute("SELECT * FROM services ORDER BY service_id").fetchall()


def update_service_status(service_id, is_active):
    if is_active not in (0, 1, False, True):
        raise ValueError("is_active must be 0 or 1.")
    with db_connection() as conn:
        cursor = conn.execute("""
            UPDATE services SET is_active = ? WHERE service_id = ?
        """, (int(is_active), service_id))
        return cursor.rowcount == 1


# -------------------- Review operations --------------------

def insert_review(user_id, service_id, rating, feedback=None):
    sentiment = analyze_sentiment(rating)
    with db_connection() as conn:
        cursor = conn.execute("""
            INSERT INTO reviews
                (user_id, service_id, rating, feedback, sentiment)
            VALUES (?, ?, ?, ?, ?)
        """, (user_id, service_id, int(rating), feedback, sentiment))
        return cursor.lastrowid


def update_review(review_id, new_rating, new_feedback=None):
    sentiment = analyze_sentiment(new_rating)
    with db_connection() as conn:
        cursor = conn.execute("""
            UPDATE reviews
            SET rating = ?, feedback = ?, sentiment = ?
            WHERE review_id = ?
        """, (int(new_rating), new_feedback, sentiment, review_id))
        return cursor.rowcount == 1


def submit_review(user_id, service_id, rating, feedback=None):
    """One review per student per service: update it if it already exists."""
    sentiment = analyze_sentiment(rating)
    with db_connection() as conn:
        existing = conn.execute("""
            SELECT review_id FROM reviews
            WHERE user_id = ? AND service_id = ?
        """, (user_id, service_id)).fetchone()

        if existing:
            conn.execute("""
                UPDATE reviews
                SET rating = ?, feedback = ?, sentiment = ?
                WHERE review_id = ?
            """, (int(rating), feedback, sentiment, existing["review_id"]))
            return existing["review_id"], "updated"

        cursor = conn.execute("""
            INSERT INTO reviews
                (user_id, service_id, rating, feedback, sentiment)
            VALUES (?, ?, ?, ?, ?)
        """, (user_id, service_id, int(rating), feedback, sentiment))
        return cursor.lastrowid, "inserted"


def select_reviews():
    with db_connection() as conn:
        return conn.execute("""
            SELECT * FROM reviews ORDER BY created_at DESC, review_id DESC
        """).fetchall()


def delete_review(review_id, user_id):
    """A student can delete only their own review."""
    with db_connection() as conn:
        cursor = conn.execute("""
            DELETE FROM reviews
            WHERE review_id = ? AND user_id = ?
        """, (review_id, user_id))
        return cursor.rowcount == 1


# -------------------- Problem operations --------------------

def insert_problem(user_id, service_id, description):
    description = str(description).strip()
    if not description:
        raise ValueError("Problem description cannot be empty.")
    with db_connection() as conn:
        cursor = conn.execute("""
            INSERT INTO problems (user_id, service_id, description)
            VALUES (?, ?, ?)
        """, (user_id, service_id, description))
        return cursor.lastrowid


def select_problem():
    with db_connection() as conn:
        return conn.execute("""
            SELECT * FROM problems ORDER BY created_at DESC, problem_id DESC
        """).fetchall()


def update_problem_status(problem_id, new_status):
    allowed = {"pending", "in progress", "solved"}
    if new_status not in allowed:
        raise ValueError(f"Status must be one of: {', '.join(sorted(allowed))}")
    with db_connection() as conn:
        cursor = conn.execute("""
            UPDATE problems SET status = ? WHERE problem_id = ?
        """, (new_status, problem_id))
        return cursor.rowcount == 1


# Backwards-compatible spelling used in the submitted file.
def updeate_problem_status(problem_id, new_status):
    return update_problem_status(problem_id, new_status)


def insert_problem_review(problem_id, review_id):
    with db_connection() as conn:
        conn.execute("""
            INSERT OR IGNORE INTO problem_reviews (problem_id, review_id)
            VALUES (?, ?)
        """, (problem_id, review_id))


def select_problem_reviews():
    with db_connection() as conn:
        return conn.execute("""
            SELECT * FROM problem_reviews ORDER BY problem_id, review_id
        """).fetchall()


# -------------------- Utility --------------------

def update_old_reviews():
    with db_connection() as conn:
        conn.execute("""
            UPDATE reviews SET created_at = CURRENT_TIMESTAMP
            WHERE created_at IS NULL OR created_at = ''
        """)


def list_tables():
    with db_connection() as conn:
        return [
            row["name"] for row in conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name
            """)
        ]

if __name__ == "__main__":
    import importlib.util
    from pathlib import Path

    _spec = importlib.util.spec_from_file_location("logic", Path(__file__).with_name("(b)logic.py"))
    logic = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(logic)

    create_tables()
    insert_services()

    test_ssn = "30000000000000"
    test_email = "student.test2@example.com"
    test_password = "TestPass123!"

    insert_students([
        (test_ssn, "Test Student", test_email)
    ])

    password_hash = logic.hash_password(test_password)

    with db_connection() as conn:
        conn.execute("""
            UPDATE users
            SET password_hash = ?
            WHERE ssn = ? AND role = 'student'
        """, (password_hash, test_ssn))

    print("Database initialized successfully.")
    print("Test student account is ready.")