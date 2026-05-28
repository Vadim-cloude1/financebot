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
                username    TEXT DEFAULT '',
                first_name  TEXT DEFAULT '',
                budget      REAL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS transactions (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                amount     REAL NOT NULL,
                type       TEXT NOT NULL,
                category   TEXT NOT NULL,
                note       TEXT DEFAULT '',
                wallet     TEXT DEFAULT 'general',
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );
        """)
    try:
        with _conn() as conn:
            conn.execute("ALTER TABLE transactions ADD COLUMN wallet TEXT DEFAULT 'general'")
    except Exception:
        pass


def _ms(y, m):
    return f"{y:04d}-{m:02d}"


# ── Users ─────────────────────────────────────────────────────────────────────

def get_user(telegram_id: int):
    with _conn() as conn:
        return conn.execute("SELECT * FROM users WHERE telegram_id=?", (telegram_id,)).fetchone()


def get_all_users():
    with _conn() as conn:
        return conn.execute("SELECT * FROM users").fetchall()


def get_or_create_user(telegram_id: int, username: str, first_name: str):
    user = get_user(telegram_id)
    if user:
        return user
    with _conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        if cnt >= 2:
            return None
        conn.execute(
            "INSERT OR IGNORE INTO users (telegram_id, username, first_name) VALUES (?,?,?)",
            (telegram_id, username, first_name),
        )
    return get_user(telegram_id)


def set_user_budget(telegram_id: int, amount: float):
    with _conn() as conn:
        conn.execute("UPDATE users SET budget=? WHERE telegram_id=?", (amount, telegram_id))


# ── Settings ──────────────────────────────────────────────────────────────────

def get_setting(key: str, default: float = 0.0) -> float:
    with _conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return float(row["value"]) if row else default


def set_setting(key: str, value: float):
    with _conn() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (key, str(value)))


def get_general_budget() -> float:
    return get_setting("general_budget")


def set_general_budget(amount: float):
    set_setting("general_budget", amount)


# ── Transactions ──────────────────────────────────────────────────────────────

def add_transaction(telegram_id: int, amount: float, type_: str,
                    category: str, note: str, wallet: str = "general") -> bool:
    user = get_user(telegram_id)
    if not user:
        return False
    with _conn() as conn:
        conn.execute(
            "INSERT INTO transactions (user_id,amount,type,category,note,wallet) VALUES (?,?,?,?,?,?)",
            (user["id"], amount, type_, category, note or "", wallet),
        )
    return True


def delete_transaction_by_id(trans_id: int) -> bool:
    with _conn() as conn:
        r = conn.execute("DELETE FROM transactions WHERE id=?", (trans_id,))
        return r.rowcount > 0


def get_stats(wallet: str = None, year: int = None, month: int = None) -> dict:
    """wallet=None → all wallets combined."""
    conds, params = [], []
    if wallet is not None:
        conds.append("wallet=?")
        params.append(wallet)
    if year and month:
        conds.append("strftime('%Y-%m', created_at)=?")
        params.append(_ms(year, month))
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    with _conn() as conn:
        row = conn.execute(f"""
            SELECT
                COALESCE(SUM(CASE WHEN type='expense' THEN amount ELSE 0 END),0) AS expenses,
                COALESCE(SUM(CASE WHEN type='income'  THEN amount ELSE 0 END),0) AS income
            FROM transactions {where}
        """, params).fetchone()
    e, i = row["expenses"], row["income"]
    return {"expenses": e, "income": i, "balance": i - e}


def get_category_stats(wallet: str = None, year: int = None, month: int = None):
    conds, params = [], []
    if wallet is not None:
        conds.append("wallet=?")
        params.append(wallet)
    if year and month:
        conds.append("strftime('%Y-%m', created_at)=?")
        params.append(_ms(year, month))
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    with _conn() as conn:
        return conn.execute(f"""
            SELECT category, type, COALESCE(SUM(amount),0) AS total
            FROM transactions {where}
            GROUP BY category, type ORDER BY type, total DESC
        """, params).fetchall()


PAGE_SIZE = 8


def get_transactions_paged(limit: int = PAGE_SIZE, offset: int = 0):
    with _conn() as conn:
        return conn.execute("""
            SELECT t.id, t.amount, t.type, t.category, t.note, t.created_at, t.wallet
            FROM transactions t
            ORDER BY t.created_at DESC LIMIT ? OFFSET ?
        """, (limit, offset)).fetchall()


def count_transactions() -> int:
    with _conn() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM transactions").fetchone()["n"]
