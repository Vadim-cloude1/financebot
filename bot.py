import logging
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import database as db
from config import BOT_TOKEN, USER_NICKNAMES

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ── Conversation states ───────────────────────────────────────────────────────
T_CATEGORY, T_WALLET, T_AMOUNT, T_NOTE = range(4)
B_TYPE, B_AMOUNT = range(2)

# ── Categories ────────────────────────────────────────────────────────────────
EXPENSE_CATS = [
    ("🍔 Їжа",       "food"),
    ("🚗 Транспорт", "transport"),
    ("🏠 Житло",     "housing"),
    ("🎮 Розваги",   "entertainment"),
    ("💊 Здоров'я",  "health"),
    ("🛍️ Покупки",   "shopping"),
    ("📝 Інше",      "other"),
]

INCOME_CATS = [
    ("💼 Зарплата",   "salary"),
    ("💻 Фріланс",    "freelance"),
    ("🎁 Подарунок",  "gift"),
    ("📈 Інвестиції", "investment"),
    ("📝 Інше",       "other"),
]

CAT_NAMES = {
    "food":          "🍔 Їжа",
    "transport":     "🚗 Транспорт",
    "housing":       "🏠 Житло",
    "entertainment": "🎮 Розваги",
    "health":        "💊 Здоров'я",
    "shopping":      "🛍️ Покупки",
    "salary":        "💼 Зарплата",
    "freelance":     "💻 Фріланс",
    "gift":          "🎁 Подарунок",
    "investment":    "📈 Інвестиції",
    "other":         "📝 Інше",
}

MONTHS_UK = {
    1: "Січень",  2: "Лютий",   3: "Березень", 4: "Квітень",
    5: "Травень", 6: "Червень", 7: "Липень",   8: "Серпень",
    9: "Вересень",10: "Жовтень",11: "Листопад",12: "Грудень",
}


# ── Helpers ───────────────────────────────────────────────────────────────────
def user_name(telegram_id: int) -> str:
    if telegram_id in USER_NICKNAMES:
        return USER_NICKNAMES[telegram_id]
    u = db.get_user(telegram_id)
    return (u["first_name"] or u["username"] or "?") if u else "?"


def wallet_display(wallet: str) -> str:
    if not wallet or wallet == "general":
        return "🏦 Загальний"
    try:
        return f"👤 {user_name(int(wallet))}"
    except (ValueError, TypeError):
        return "❓"


def prev_ym(y, m):
    return (y - 1, 12) if m == 1 else (y, m - 1)


def next_ym(y, m):
    return (y + 1, 1) if m == 12 else (y, m + 1)


def parse_ym(data: str, prefix: str):
    """Parse year/month from callback data like 'bal_2026_05'."""
    if data == prefix:
        now = datetime.now()
        return now.year, now.month
    parts = data.split("_")
    return int(parts[1]), int(parts[2])


# ── Keyboards ─────────────────────────────────────────────────────────────────
def main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("➖ Витрата",        callback_data="add_expense"),
            InlineKeyboardButton("➕ Дохід",           callback_data="add_income"),
        ],
        [
            InlineKeyboardButton("💰 Баланс",          callback_data="balance"),
            InlineKeyboardButton("📊 Статистика",      callback_data="stats"),
        ],
        [
            InlineKeyboardButton("📋 Останні записи",  callback_data="recent"),
            InlineKeyboardButton("⚙️ Бюджет",          callback_data="budget"),
        ],
        [
            InlineKeyboardButton("🗑 Скасувати останній запис", callback_data="undo"),
        ],
    ])


def cat_kb(t_type: str) -> InlineKeyboardMarkup:
    cats = EXPENSE_CATS if t_type == "expense" else INCOME_CATS
    rows, row = [], []
    for i, (label, code) in enumerate(cats):
        row.append(InlineKeyboardButton(label, callback_data=f"cat_{code}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="cancel_to_menu")])
    return InlineKeyboardMarkup(rows)


def wallet_kb() -> InlineKeyboardMarkup:
    users = db.get_all_users()
    rows = [[InlineKeyboardButton("🏦 Загальний", callback_data="wallet_general")]]
    for u in users:
        tg_id = u["telegram_id"]
        name = USER_NICKNAMES.get(tg_id) or u["first_name"] or u["username"] or "?"
        rows.append([InlineKeyboardButton(f"👤 {name}", callback_data=f"wallet_{tg_id}")])
    rows.append([
        InlineKeyboardButton("🔙 Назад",     callback_data="back_to_cats"),
        InlineKeyboardButton("❌ Скасувати", callback_data="cancel_to_menu"),
    ])
    return InlineKeyboardMarkup(rows)


def month_nav_kb(prefix: str, year: int, month: int, extra_row=None) -> InlineKeyboardMarkup:
    now = datetime.now()
    py, pm = prev_ym(year, month)
    ny, nm = next_ym(year, month)
    is_current = (year == now.year and month == now.month)
    rows = [[
        InlineKeyboardButton("◀️", callback_data=f"{prefix}_{py}_{pm:02d}"),
        InlineKeyboardButton(f"{MONTHS_UK[month]} {year}", callback_data="noop"),
        InlineKeyboardButton("·" if is_current else "▶️",
                             callback_data="noop" if is_current else f"{prefix}_{ny}_{nm:02d}"),
    ]]
    if extra_row:
        rows.append(extra_row)
    rows.append([InlineKeyboardButton("🔙 Назад", callback_data="main_menu")])
    return InlineKeyboardMarkup(rows)


# ── /start ────────────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db_user = db.get_or_create_user(user.id, user.username or "", user.first_name or "")
    if db_user is None:
        await update.message.reply_text(
            "❌ Бот вже має двох зареєстрованих користувачів."
        )
        return
    name = USER_NICKNAMES.get(user.id) or user.first_name
    await update.message.reply_text(
        f"Привіт, {name}! 👋\n\nОберіть дію:",
        reply_markup=main_kb(),
    )


# ── Common ────────────────────────────────────────────────────────────────────
async def cancel_to_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.clear()
    await query.edit_message_text("Оберіть дію:", reply_markup=main_kb())
    return ConversationHandler.END


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Скасовано.", reply_markup=main_kb())
    return ConversationHandler.END


async def main_menu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Оберіть дію:", reply_markup=main_kb())


async def noop_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()


# ── Transaction flow ──────────────────────────────────────────────────────────
async def _start_transaction(update: Update, context: ContextTypes.DEFAULT_TYPE, t_type: str):
    query = update.callback_query
    await query.answer()
    if not db.get_user(update.effective_user.id):
        await query.edit_message_text("❌ Спочатку зареєструйтесь: /start")
        return ConversationHandler.END
    context.user_data["t_type"] = t_type
    emoji = "➖" if t_type == "expense" else "➕"
    label = "Нова витрата" if t_type == "expense" else "Новий дохід"
    await query.edit_message_text(
        f"{emoji} *{label}*\n\nОберіть категорію:",
        parse_mode="Markdown",
        reply_markup=cat_kb(t_type),
    )
    return T_CATEGORY


async def add_expense_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await _start_transaction(update, context, "expense")


async def add_income_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await _start_transaction(update, context, "income")


async def category_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    cat = query.data.replace("cat_", "")
    context.user_data["category"] = cat
    t_type = context.user_data.get("t_type", "expense")
    word = "витрату" if t_type == "expense" else "дохід"
    await query.edit_message_text(
        f"Категорія: *{CAT_NAMES.get(cat, cat)}*\n\nОберіть рахунок для {word}:",
        parse_mode="Markdown",
        reply_markup=wallet_kb(),
    )
    return T_WALLET


async def back_to_cats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    t_type = context.user_data.get("t_type", "expense")
    emoji = "➖" if t_type == "expense" else "➕"
    label = "Нова витрата" if t_type == "expense" else "Новий дохід"
    await query.edit_message_text(
        f"{emoji} *{label}*\n\nОберіть категорію:",
        parse_mode="Markdown",
        reply_markup=cat_kb(t_type),
    )
    return T_CATEGORY


async def wallet_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    wallet = query.data.replace("wallet_", "")
    context.user_data["wallet"] = wallet
    cat_name = CAT_NAMES.get(context.user_data.get("category", ""), "")
    t_type = context.user_data.get("t_type", "expense")
    word = "витрату" if t_type == "expense" else "дохід"
    await query.edit_message_text(
        f"Категорія: *{cat_name}*\n"
        f"Рахунок: *{wallet_display(wallet)}*\n\n"
        f"Введіть суму {word} (грн):",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔙 Назад",     callback_data="back_to_wallet"),
            InlineKeyboardButton("❌ Скасувати", callback_data="cancel_to_menu"),
        ]]),
    )
    return T_AMOUNT


async def back_to_wallet_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    cat_name = CAT_NAMES.get(context.user_data.get("category", ""), "")
    t_type = context.user_data.get("t_type", "expense")
    word = "витрату" if t_type == "expense" else "дохід"
    await query.edit_message_text(
        f"Категорія: *{cat_name}*\n\nОберіть рахунок для {word}:",
        parse_mode="Markdown",
        reply_markup=wallet_kb(),
    )
    return T_WALLET


async def amount_entered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip().replace(",", ".")
    try:
        amount = float(raw)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "❌ Некоректна сума. Введіть позитивне число (наприклад: 150 або 75.50):"
        )
        return T_AMOUNT
    context.user_data["amount"] = amount
    cat_name = CAT_NAMES.get(context.user_data.get("category", ""), "")
    wallet = context.user_data.get("wallet", "general")
    await update.message.reply_text(
        f"Сума: *{amount:.2f} грн*\n"
        f"Категорія: {cat_name}\n"
        f"Рахунок: {wallet_display(wallet)}\n\n"
        "Додайте примітку або натисніть «Пропустити»:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("⏭ Пропустити", callback_data="skip_note"),
            InlineKeyboardButton("❌ Скасувати",  callback_data="cancel_to_menu"),
        ]]),
    )
    return T_NOTE


async def note_entered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_transaction(update.effective_chat.id, update.effective_user.id, context, update.message.text.strip())
    return ConversationHandler.END


async def skip_note_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer("Примітку пропущено")
    await _save_transaction(update.effective_chat.id, update.effective_user.id, context, "")
    return ConversationHandler.END


async def _save_transaction(chat_id: int, tg_id: int, context: ContextTypes.DEFAULT_TYPE, note: str):
    t_type   = context.user_data.get("t_type", "expense")
    amount   = context.user_data.get("amount", 0.0)
    category = context.user_data.get("category", "other")
    wallet   = context.user_data.get("wallet", "general")

    db.add_transaction(tg_id, amount, t_type, category, note, wallet)

    emoji     = "➖" if t_type == "expense" else "➕"
    type_text = "Витрата" if t_type == "expense" else "Дохід"
    note_line = f"\nПримітка: _{note}_" if note else ""
    stats     = db.get_user_stats(tg_id)
    bal_emoji = "📈" if stats["balance"] >= 0 else "📉"

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"{emoji} *{type_text} збережено!*\n\n"
            f"Сума: *{amount:.2f} грн*\n"
            f"Категорія: {CAT_NAMES.get(category, category)}\n"
            f"Рахунок: {wallet_display(wallet)}{note_line}\n\n"
            f"{bal_emoji} Ваш баланс: *{stats['balance']:.2f} грн*"
        ),
        parse_mode="Markdown",
        reply_markup=main_kb(),
    )
    context.user_data.clear()


# ── Undo ──────────────────────────────────────────────────────────────────────
async def undo_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if db.delete_last_transaction(update.effective_user.id):
        stats = db.get_user_stats(update.effective_user.id)
        text = f"🗑 Останній запис видалено.\n\nВаш баланс: *{stats['balance']:.2f} грн*"
    else:
        text = "❌ Немає записів для видалення."
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=main_kb())


# ── Balance ───────────────────────────────────────────────────────────────────
async def balance_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    year, month = parse_ym(query.data, "balance")
    tg_id   = update.effective_user.id
    db_user = db.get_user(tg_id)
    if not db_user:
        await query.edit_message_text("❌ Спочатку зареєструйтесь: /start")
        return

    my          = db.get_user_stats(tg_id, year, month)
    total       = db.get_total_stats(year, month)
    wallet_data = db.get_wallet_stats(year, month)
    personal_bud = db_user["budget"]
    gen_budget  = db.get_general_budget()
    my_name     = USER_NICKNAMES.get(tg_id) or db_user["first_name"] or "Ви"

    def sign(b): return "📈" if b >= 0 else "📉"

    text = f"💰 *Баланс — {MONTHS_UK[month]} {year}*\n\n"
    text += f"*{my_name}:*\n"
    text += f"Доходи:  `{my['income']:>10.2f} грн`\n"
    text += f"Витрати: `{my['expenses']:>10.2f} грн`\n"
    text += f"Баланс:  `{my['balance']:>10.2f} грн` {sign(my['balance'])}\n"
    if personal_bud > 0:
        left = personal_bud - my["expenses"]
        text += f"Бюджет:  `{personal_bud:.2f}` → залишок `{left:.2f} грн`\n"

    text += f"\n━━━━━━━━━━━━━━━━━━\n👥 *Загальний (обидва):*\n"
    text += f"Доходи:  `{total['income']:>10.2f} грн`\n"
    text += f"Витрати: `{total['expenses']:>10.2f} грн`\n"
    text += f"Баланс:  `{total['balance']:>10.2f} грн` {sign(total['balance'])}\n"
    if gen_budget > 0:
        left = gen_budget - total["expenses"]
        text += f"Бюджет:  `{gen_budget:.2f}` → залишок `{left:.2f} грн`\n"

    if wallet_data:
        text += "\n💼 *По рахунках:*\n"
        for w in wallet_data:
            text += f"  {wallet_display(w['wallet'])}: витр. `{w['expenses']:.2f}` / дох. `{w['income']:.2f}`\n"

    await query.edit_message_text(
        text, parse_mode="Markdown",
        reply_markup=month_nav_kb("bal", year, month),
    )


# ── Statistics ────────────────────────────────────────────────────────────────
async def stats_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    year, month = parse_ym(query.data, "stats")
    tg_id     = update.effective_user.id
    cat_stats = db.get_category_stats(tg_id, year, month)
    my        = db.get_user_stats(tg_id, year, month)
    my_name   = USER_NICKNAMES.get(tg_id) or "Ви"

    expenses = [(r["category"], r["total"]) for r in cat_stats if r["type"] == "expense"]
    incomes  = [(r["category"], r["total"]) for r in cat_stats if r["type"] == "income"]

    text = f"📊 *Статистика — {MONTHS_UK[month]} {year}*\n*{my_name}*\n\n"

    if expenses:
        text += f"➖ *Витрати:* `{my['expenses']:.2f} грн`\n"
        for cat, total in expenses:
            pct = (total / my["expenses"] * 100) if my["expenses"] else 0
            text += f"  {CAT_NAMES.get(cat, cat)}: `{total:.2f}` _({pct:.0f}%)_\n"

    if incomes:
        text += f"\n➕ *Доходи:* `{my['income']:.2f} грн`\n"
        for cat, total in incomes:
            pct = (total / my["income"] * 100) if my["income"] else 0
            text += f"  {CAT_NAMES.get(cat, cat)}: `{total:.2f}` _({pct:.0f}%)_\n"

    if not expenses and not incomes:
        text += "Записів за цей місяць немає."

    await query.edit_message_text(
        text, parse_mode="Markdown",
        reply_markup=month_nav_kb("stat", year, month),
    )


# ── Recent ────────────────────────────────────────────────────────────────────
async def recent_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    year, month = parse_ym(query.data, "recent")
    rows = db.get_all_recent_transactions(year, month, limit=15)
    text = f"📋 *Записи — {MONTHS_UK[month]} {year}*\n\n"

    if not rows:
        text += "Записів за цей місяць немає."
    else:
        for r in rows:
            emoji = "➖" if r["type"] == "expense" else "➕"
            cat   = CAT_NAMES.get(r["category"], r["category"])
            tg_id = None
            u = db.get_user(0)
            wname = wallet_display(r["wallet"])
            note  = f" _{r['note']}_" if r["note"] else ""
            date  = r["created_at"][5:10] if r["created_at"] else ""
            text += f"{emoji} *{r['amount']:.2f}* {cat} {wname}{note} `{date}`\n"

    await query.edit_message_text(
        text, parse_mode="Markdown",
        reply_markup=month_nav_kb("rec", year, month),
    )


# ── Budget flow ───────────────────────────────────────────────────────────────
async def _render_budget_menu(query, context):
    tg_id    = query.from_user.id
    db_user  = db.get_user(tg_id)
    gen      = db.get_general_budget()
    personal = db_user["budget"] if db_user else 0.0
    await query.edit_message_text(
        f"⚙️ *Налаштування бюджету*\n\n"
        f"Загальний бюджет:     `{gen:.2f} грн`\n"
        f"Ваш особистий бюджет: `{personal:.2f} грн`\n\n"
        "Що змінити?",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🌐 Загальний бюджет",     callback_data="set_budget_general")],
            [InlineKeyboardButton("👤 Мій особистий бюджет", callback_data="set_budget_personal")],
            [InlineKeyboardButton("🔙 Назад",                callback_data="cancel_to_menu")],
        ]),
    )
    return B_TYPE


async def budget_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    return await _render_budget_menu(query, context)


async def budget_general_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["budget_type"] = "general"
    current = db.get_general_budget()
    await query.edit_message_text(
        f"🌐 *Загальний бюджет*\nПоточне: `{current:.2f} грн`\n\nВведіть нову суму:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔙 Назад", callback_data="back_to_budget"),
        ]]),
    )
    return B_AMOUNT


async def budget_personal_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["budget_type"] = "personal"
    db_user = db.get_user(query.from_user.id)
    current = db_user["budget"] if db_user else 0.0
    await query.edit_message_text(
        f"👤 *Мій особистий бюджет*\nПоточне: `{current:.2f} грн`\n\nВведіть нову суму:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔙 Назад", callback_data="back_to_budget"),
        ]]),
    )
    return B_AMOUNT


async def back_to_budget_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    return await _render_budget_menu(query, context)


async def budget_amount_entered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip().replace(",", ".")
    try:
        amount = float(raw)
        if amount < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Введіть невід'ємне число:")
        return B_AMOUNT
    btype = context.user_data.get("budget_type", "general")
    if btype == "general":
        db.set_general_budget(amount)
        msg = f"✅ Загальний бюджет: *{amount:.2f} грн*"
    else:
        db.set_user_budget(update.effective_user.id, amount)
        msg = f"✅ Ваш особистий бюджет: *{amount:.2f} грн*"
    context.user_data.clear()
    await update.message.reply_text(msg, parse_mode="Markdown", reply_markup=main_kb())
    return ConversationHandler.END


# ── App setup ─────────────────────────────────────────────────────────────────
def main():
    db.init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    transaction_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(add_expense_start, pattern="^add_expense$"),
            CallbackQueryHandler(add_income_start,  pattern="^add_income$"),
        ],
        states={
            T_CATEGORY: [
                CallbackQueryHandler(category_chosen,  pattern="^cat_"),
                CallbackQueryHandler(cancel_to_menu,   pattern="^cancel_to_menu$"),
            ],
            T_WALLET: [
                CallbackQueryHandler(wallet_chosen,    pattern="^wallet_"),
                CallbackQueryHandler(back_to_cats,     pattern="^back_to_cats$"),
                CallbackQueryHandler(cancel_to_menu,   pattern="^cancel_to_menu$"),
            ],
            T_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, amount_entered),
                CallbackQueryHandler(back_to_wallet_cb, pattern="^back_to_wallet$"),
                CallbackQueryHandler(cancel_to_menu,    pattern="^cancel_to_menu$"),
            ],
            T_NOTE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, note_entered),
                CallbackQueryHandler(skip_note_cb,     pattern="^skip_note$"),
                CallbackQueryHandler(cancel_to_menu,   pattern="^cancel_to_menu$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CommandHandler("start",  start),
        ],
    )

    budget_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(budget_start, pattern="^budget$"),
        ],
        states={
            B_TYPE: [
                CallbackQueryHandler(budget_general_cb,  pattern="^set_budget_general$"),
                CallbackQueryHandler(budget_personal_cb, pattern="^set_budget_personal$"),
                CallbackQueryHandler(cancel_to_menu,     pattern="^cancel_to_menu$"),
            ],
            B_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, budget_amount_entered),
                CallbackQueryHandler(back_to_budget_cb,  pattern="^back_to_budget$"),
                CallbackQueryHandler(cancel_to_menu,     pattern="^cancel_to_menu$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CommandHandler("start",  start),
        ],
    )

    app.add_handler(CommandHandler("start",  start))
    app.add_handler(CommandHandler("menu",   start))
    app.add_handler(CommandHandler("cancel", cancel_command))
    app.add_handler(transaction_conv)
    app.add_handler(budget_conv)
    app.add_handler(CallbackQueryHandler(balance_cb,   pattern="^balance$"))
    app.add_handler(CallbackQueryHandler(balance_cb,   pattern=r"^bal_\d+_\d+$"))
    app.add_handler(CallbackQueryHandler(stats_cb,     pattern="^stats$"))
    app.add_handler(CallbackQueryHandler(stats_cb,     pattern=r"^stat_\d+_\d+$"))
    app.add_handler(CallbackQueryHandler(recent_cb,    pattern="^recent$"))
    app.add_handler(CallbackQueryHandler(recent_cb,    pattern=r"^rec_\d+_\d+$"))
    app.add_handler(CallbackQueryHandler(undo_cb,      pattern="^undo$"))
    app.add_handler(CallbackQueryHandler(noop_cb,      pattern="^noop$"))
    app.add_handler(CallbackQueryHandler(main_menu_cb, pattern="^main_menu$"))

    logger.info("Bot started.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
