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
                wallet     TEXT    DEFAULT 'general',
                created_at TEXT    DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            );
        """)
    # migration: add wallet column to existing databases
    try:
        with _conn() as conn:
            conn.execute("ALTER TABLE transactions ADD COLUMN wallet TEXT DEFAULT 'general'")
    except Exception:
        pass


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


# ── Helpers ───────────────────────────────────────────────────────────────────

def _ms(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


# ── Transactions ──────────────────────────────────────────────────────────────

def add_transaction(
    telegram_id: int, amount: float, type_: str,
    category: str, note: str, wallet: str = "general"
) -> bool:
    user = get_user(telegram_id)
    if not user:
        return False
    with _conn() as conn:
        conn.execute(
            "INSERT INTO transactions (user_id, amount, type, category, note, wallet) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user["id"], amount, type_, category, note or "", wallet),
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


def get_user_stats(telegram_id: int, year: int = None, month: int = None) -> dict:
    user = get_user(telegram_id)
    if not user:
        return {"expenses": 0.0, "income": 0.0, "balance": 0.0}
    where = "WHERE user_id = ?"
    params = [user["id"]]
    if year and month:
        where += " AND strftime('%Y-%m', created_at) = ?"
        params.append(_ms(year, month))
    with _conn() as conn:
        row = conn.execute(f"""
            SELECT
                COALESCE(SUM(CASE WHEN type='expense' THEN amount ELSE 0 END),0) AS expenses,
                COALESCE(SUM(CASE WHEN type='income'  THEN amount ELSE 0 END),0) AS income
            FROM transactions {where}
        """, params).fetchone()
    e, i = row["expenses"], row["income"]
    return {"expenses": e, "income": i, "balance": i - e}


def get_total_stats(year: int = None, month: int = None) -> dict:
    where, params = "", []
    if year and month:
        where = "WHERE strftime('%Y-%m', created_at) = ?"
        params.append(_ms(year, month))
    with _conn() as conn:
        row = conn.execute(f"""
            SELECT
                COALESCE(SUM(CASE WHEN type='expense' THEN amount ELSE 0 END),0) AS expenses,
                COALESCE(SUM(CASE WHEN type='income'  THEN amount ELSE 0 END),0) AS income
            FROM transactions {where}
        """, params).fetchone()
    e, i = row["expenses"], row["income"]
    return {"expenses": e, "income": i, "balance": i - e}


def get_wallet_stats(year: int, month: int) -> list:
    with _conn() as conn:
        return conn.execute("""
            SELECT wallet,
                COALESCE(SUM(CASE WHEN type='expense' THEN amount ELSE 0 END),0) AS expenses,
                COALESCE(SUM(CASE WHEN type='income'  THEN amount ELSE 0 END),0) AS income
            FROM transactions
            WHERE strftime('%Y-%m', created_at) = ?
            GROUP BY wallet
        """, (_ms(year, month),)).fetchall()


def get_category_stats(telegram_id: int, year: int = None, month: int = None):
    user = get_user(telegram_id)
    if not user:
        return []
    where = "WHERE user_id = ?"
    params = [user["id"]]
    if year and month:
        where += " AND strftime('%Y-%m', created_at) = ?"
        params.append(_ms(year, month))
    with _conn() as conn:
        return conn.execute(f"""
            SELECT category, type, COALESCE(SUM(amount),0) AS total
            FROM transactions {where}
            GROUP BY category, type
            ORDER BY type, total DESC
        """, params).fetchall()


def get_all_recent_transactions(year: int = None, month: int = None, limit: int = 15):
    where, params = "", []
    if year and month:
        where = "WHERE strftime('%Y-%m', t.created_at) = ?"
        params.append(_ms(year, month))
    with _conn() as conn:
        return conn.execute(f"""
            SELECT t.amount, t.type, t.category, t.note, t.created_at, t.wallet,
                   u.first_name, u.username
            FROM transactions t JOIN users u ON t.user_id = u.id
            {where}
            ORDER BY t.created_at DESC LIMIT ?
        """, params + [limit]).fetchall()
