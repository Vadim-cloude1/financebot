import sqlite3
from contextlib import contextmanager

DB_PATH = "finance.db"


@contextmanager
def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with _conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER UNIQUE NOT NULL,
                username    TEXT    DEFAULT '',
                first_name  TEXT    DEFAULT '',
                budget      REAL    DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS transactions (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                amount     REAL    NOT NULL,
                type       TEXT    NOT NULL,
                category   TEXT    NOT NULL,
                note       TEXT    DEFAULT '',
                created_at TEXT    DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            );
        """)


# ── Users ─────────────────────────────────────────────────────────────────────

def _count_users() -> int:
    with _conn() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]


def get_user(telegram_id: int):
    with _conn() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()


def get_all_users():
    with _conn() as conn:
        return conn.execute("SELECT * FROM users").fetchall()


def get_or_create_user(telegram_id: int, username: str, first_name: str):
    user = get_user(telegram_id)
    if user:
        return user
    if _count_users() >= 2:
        return None
    with _conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (telegram_id, username, first_name) VALUES (?, ?, ?)",
            (telegram_id, username, first_name),
        )
    return get_user(telegram_id)


def set_user_budget(telegram_id: int, amount: float):
    with _conn() as conn:
        conn.execute(
            "UPDATE users SET budget = ? WHERE telegram_id = ?", (amount, telegram_id)
        )


# ── Settings ──────────────────────────────────────────────────────────────────

def get_general_budget() -> float:
    with _conn() as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = 'general_budget'"
        ).fetchone()
        return float(row["value"]) if row else 0.0


def set_general_budget(amount: float):
    with _conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES ('general_budget', ?)",
            (str(amount),),
        )


# ── Transactions ──────────────────────────────────────────────────────────────

def add_transaction(telegram_id: int, amount: float, type_: str, category: str, note: str) -> bool:
    user = get_user(telegram_id)
    if not user:
        return False
    with _conn() as conn:
        conn.execute(
            "INSERT INTO transactions (user_id, amount, type, category, note) VALUES (?, ?, ?, ?, ?)",
            (user["id"], amount, type_, category, note or ""),
        )
    return True


def delete_last_transaction(telegram_id: int) -> bool:
    user = get_user(telegram_id)
    if not user:
        return False
    with _conn() as conn:
        row = conn.execute(
            "SELECT id FROM transactions WHERE user_id = ? ORDER BY created_at DESC LIMIT 1",
            (user["id"],),
        ).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM transactions WHERE id = ?", (row["id"],))
    return True


def get_user_stats(telegram_id: int) -> dict:
    user = get_user(telegram_id)
    if not user:
        return {"expenses": 0.0, "income": 0.0, "balance": 0.0}
    with _conn() as conn:
        row = conn.execute("""
            SELECT
                COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS expenses,
                COALESCE(SUM(CASE WHEN type = 'income'  THEN amount ELSE 0 END), 0) AS income
            FROM transactions WHERE user_id = ?
        """, (user["id"],)).fetchone()
    exp, inc = row["expenses"], row["income"]
    return {"expenses": exp, "income": inc, "balance": inc - exp}


def get_total_stats() -> dict:
    with _conn() as conn:
        row = conn.execute("""
            SELECT
                COALESCE(SUM(CASE WHEN type = 'expense' THEN amount ELSE 0 END), 0) AS expenses,
                COALESCE(SUM(CASE WHEN type = 'income'  THEN amount ELSE 0 END), 0) AS income
            FROM transactions
        """).fetchone()
    exp, inc = row["expenses"], row["income"]
    return {"expenses": exp, "income": inc, "balance": inc - exp}


def get_category_stats(telegram_id: int):
    user = get_user(telegram_id)
    if not user:
        return []
    with _conn() as conn:
        return conn.execute("""
            SELECT category, type, COALESCE(SUM(amount), 0) AS total
            FROM transactions WHERE user_id = ?
            GROUP BY category, type
            ORDER BY type, total DESC
        """, (user["id"],)).fetchall()


def get_all_recent_transactions(limit: int = 15):
    with _conn() as conn:
        return conn.execute("""
            SELECT t.amount, t.type, t.category, t.note, t.created_at,
                   u.first_name, u.username
            FROM transactions t JOIN users u ON t.user_id = u.id
            ORDER BY t.created_at DESC LIMIT ?
        """, (limit,)).fetchall()
