import logging
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler,
    ContextTypes, ConversationHandler, MessageHandler, filters,
)

import database as db
from config import BOT_TOKEN, USER_NICKNAMES

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

# ── States ────────────────────────────────────────────────────────────────────
T_CATEGORY, T_AMOUNT, T_NOTE, T_WHO = range(4)
B_TYPE, B_AMOUNT = range(2)

# ── Data ──────────────────────────────────────────────────────────────────────
EXPENSE_CATS = [
    ("🍔 Їжа", "food"), ("🚗 Транспорт", "transport"), ("🏠 Житло", "housing"),
    ("🎮 Розваги", "entertainment"), ("💊 Здоров'я", "health"),
    ("🛍️ Покупки", "shopping"), ("📝 Інше", "other"),
]
INCOME_CATS = [
    ("💼 Зарплата", "salary"), ("💻 Фріланс", "freelance"),
    ("🎁 Подарунок", "gift"), ("📈 Інвестиції", "investment"), ("📝 Інше", "other"),
]
CAT_NAMES = {
    "food": "🍔 Їжа", "transport": "🚗 Транспорт", "housing": "🏠 Житло",
    "entertainment": "🎮 Розваги", "health": "💊 Здоров'я", "shopping": "🛍️ Покупки",
    "salary": "💼 Зарплата", "freelance": "💻 Фріланс", "gift": "🎁 Подарунок",
    "investment": "📈 Інвестиції", "other": "📝 Інше",
}
MONTHS_UK = {
    1: "Січень", 2: "Лютий", 3: "Березень", 4: "Квітень",
    5: "Травень", 6: "Червень", 7: "Липень", 8: "Серпень",
    9: "Вересень", 10: "Жовтень", 11: "Листопад", 12: "Грудень",
}


# ── Helpers ───────────────────────────────────────────────────────────────────
def uname(tg_id: int) -> str:
    if tg_id in USER_NICKNAMES:
        return USER_NICKNAMES[tg_id]
    u = db.get_user(tg_id)
    return (u["first_name"] or u["username"] or "?") if u else "?"


def wallet_label(wallet: str) -> str:
    if not wallet or wallet == "general":
        return "🏦 Загальний"
    try:
        return f"👤 {uname(int(wallet))}"
    except (ValueError, TypeError):
        return "❓"


def prev_ym(y, m):
    return (y - 1, 12) if m == 1 else (y, m - 1)


def next_ym(y, m):
    return (y + 1, 1) if m == 12 else (y, m + 1)


def now_ym():
    n = datetime.now()
    return n.year, n.month


def is_current_month(y, m):
    ny, nm = now_ym()
    return y == ny and m == nm


# ── Keyboards ─────────────────────────────────────────────────────────────────
def main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💰 Баланс", callback_data="balance")],
        [
            InlineKeyboardButton("➖ Витрата", callback_data="add_expense"),
            InlineKeyboardButton("➕ Дохід",   callback_data="add_income"),
        ],
        [InlineKeyboardButton("📊 Статистика", callback_data="stats_who")],
        [InlineKeyboardButton("⚙️ Налаштування", callback_data="settings")],
    ])


def cat_kb(t_type: str) -> InlineKeyboardMarkup:
    cats = EXPENSE_CATS if t_type == "expense" else INCOME_CATS
    rows, row = [], []
    for label, code in cats:
        row.append(InlineKeyboardButton(label, callback_data=f"cat_{code}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="cancel_to_menu")])
    return InlineKeyboardMarkup(rows)


def who_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton("🏦 Загальний", callback_data="who_general")]]
    for u in db.get_all_users():
        tg_id = u["telegram_id"]
        rows.append([InlineKeyboardButton(f"👤 {uname(tg_id)}", callback_data=f"who_{tg_id}")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="cancel_to_menu")])
    return InlineKeyboardMarkup(rows)


def stats_who_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton("🏦 Загальний (всі)", callback_data="sw|general")]]
    for u in db.get_all_users():
        tg_id = u["telegram_id"]
        rows.append([InlineKeyboardButton(f"👤 {uname(tg_id)}", callback_data=f"sw|{tg_id}")])
    rows.append([InlineKeyboardButton("🔙 Назад", callback_data="main_menu")])
    return InlineKeyboardMarkup(rows)


def stats_nav_kb(wallet: str, year: int, month: int) -> InlineKeyboardMarkup:
    py, pm = prev_ym(year, month)
    ny, nm = next_ym(year, month)
    fwd = is_current_month(year, month)
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("◀️", callback_data=f"sm|{wallet}|{py}|{pm:02d}"),
            InlineKeyboardButton(f"{MONTHS_UK[month]} {year}", callback_data="noop"),
            InlineKeyboardButton("·" if fwd else "▶️",
                                 callback_data="noop" if fwd else f"sm|{wallet}|{ny}|{nm:02d}"),
        ],
        [InlineKeyboardButton("🔙 Назад", callback_data="stats_who")],
    ])


# ── /start ────────────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    db_user = db.get_or_create_user(user.id, user.username or "", user.first_name or "")
    if db_user is None:
        await update.message.reply_text("❌ Бот вже має двох зареєстрованих користувачів.")
        return
    name = USER_NICKNAMES.get(user.id) or user.first_name
    await update.message.reply_text(f"Привіт, {name}! 👋\n\nОберіть дію:", reply_markup=main_kb())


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


# ── Balance ───────────────────────────────────────────────────────────────────
async def balance_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    year, month = now_ym()

    gen_budget  = db.get_general_budget()
    gen_stats   = db.get_stats(wallet="general", year=year, month=month)
    users       = db.get_all_users()

    text = f"💰 *Баланс — {MONTHS_UK[month]} {year}*\n\n"

    def budget_line(label, budget, expenses):
        remaining = budget - expenses
        if budget > 0:
            return f"{label}\n  залишок `{remaining:,.0f}` / `{budget:,.0f} грн`\n"
        return f"{label}\n  витрачено `{expenses:,.0f} грн`\n"

    text += budget_line("🏦 *Загальний:*", gen_budget, gen_stats["expenses"])

    for u in users:
        tg_id  = u["telegram_id"]
        stats  = db.get_stats(wallet=str(tg_id), year=year, month=month)
        budget = u["budget"]
        text  += budget_line(f"👤 *{uname(tg_id)}:*", budget, stats["expenses"])

    await query.edit_message_text(
        text, parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔙 Назад", callback_data="main_menu")
        ]])
    )


# ── Transaction flow ──────────────────────────────────────────────────────────
async def _start_tx(update: Update, context: ContextTypes.DEFAULT_TYPE, t_type: str):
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
        parse_mode="Markdown", reply_markup=cat_kb(t_type),
    )
    return T_CATEGORY


async def add_expense_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await _start_tx(update, context, "expense")


async def add_income_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await _start_tx(update, context, "income")


async def category_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    cat = query.data.replace("cat_", "")
    context.user_data["category"] = cat
    t_type = context.user_data.get("t_type", "expense")
    word = "витрату" if t_type == "expense" else "дохід"
    await query.edit_message_text(
        f"Категорія: *{CAT_NAMES.get(cat, cat)}*\n\nВведіть суму {word} (грн):",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔙 Назад",     callback_data="back_to_cats"),
            InlineKeyboardButton("❌ Скасувати", callback_data="cancel_to_menu"),
        ]]),
    )
    return T_AMOUNT


async def back_to_cats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    t_type = context.user_data.get("t_type", "expense")
    emoji = "➖" if t_type == "expense" else "➕"
    label = "Нова витрата" if t_type == "expense" else "Новий дохід"
    await query.edit_message_text(
        f"{emoji} *{label}*\n\nОберіть категорію:",
        parse_mode="Markdown", reply_markup=cat_kb(t_type),
    )
    return T_CATEGORY


async def amount_entered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip().replace(",", ".")
    try:
        amount = float(raw)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Введіть позитивне число (наприклад: 150 або 75.50):")
        return T_AMOUNT
    context.user_data["amount"] = amount
    await update.message.reply_text(
        f"Сума: *{amount:.2f} грн*\n\nДодайте примітку або натисніть «Пропустити»:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("⏭ Пропустити", callback_data="skip_note"),
            InlineKeyboardButton("❌ Скасувати",  callback_data="cancel_to_menu"),
        ]]),
    )
    return T_NOTE


async def note_entered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["note"] = update.message.text.strip()
    await update.message.reply_text(
        "Кому зарахувати?", reply_markup=who_kb()
    )
    return T_WHO


async def skip_note_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer("Примітку пропущено")
    context.user_data["note"] = ""
    await query.edit_message_text("Кому зарахувати?", reply_markup=who_kb())
    return T_WHO


async def who_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    wallet = query.data.replace("who_", "")
    context.user_data["wallet"] = wallet
    await _save_transaction(update.effective_chat.id, update.effective_user.id, context)
    return ConversationHandler.END


async def _save_transaction(chat_id: int, tg_id: int, context: ContextTypes.DEFAULT_TYPE):
    t_type   = context.user_data.get("t_type", "expense")
    amount   = context.user_data.get("amount", 0.0)
    category = context.user_data.get("category", "other")
    wallet   = context.user_data.get("wallet", "general")
    note     = context.user_data.get("note", "")

    db.add_transaction(tg_id, amount, t_type, category, note, wallet)

    emoji     = "➖" if t_type == "expense" else "➕"
    type_text = "Витрата" if t_type == "expense" else "Дохід"
    note_line = f"\nПримітка: _{note}_" if note else ""

    # Show remaining budget for chosen wallet
    year, month = now_ym()
    if wallet == "general":
        budget = db.get_general_budget()
    else:
        u = db.get_user(int(wallet))
        budget = u["budget"] if u else 0
    stats = db.get_stats(wallet=wallet, year=year, month=month)
    remaining = budget - stats["expenses"]
    budget_line = (f"\n💰 Залишок бюджету: *{remaining:,.0f} грн*" if budget > 0
                   else f"\n💰 Витрачено цього місяця: *{stats['expenses']:,.0f} грн*")

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"{emoji} *{type_text} збережено!*\n\n"
            f"Сума: *{amount:.2f} грн*\n"
            f"Категорія: {CAT_NAMES.get(category, category)}\n"
            f"Рахунок: {wallet_label(wallet)}{note_line}"
            f"{budget_line}"
        ),
        parse_mode="Markdown",
        reply_markup=main_kb(),
    )
    context.user_data.clear()


# ── Statistics ────────────────────────────────────────────────────────────────
async def stats_who_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "📊 *Статистика*\n\nОберіть чию статистику переглянути:",
        parse_mode="Markdown", reply_markup=stats_who_kb(),
    )


async def stats_show_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data.startswith("sw|"):
        wallet = data[3:]
        year, month = now_ym()
    else:
        # sm|wallet|year|month
        parts = data.split("|")
        wallet = parts[1]
        year   = int(parts[2])
        month  = int(parts[3])

    db_wallet  = None if wallet == "general" else wallet
    stats      = db.get_stats(wallet=db_wallet, year=year, month=month)
    cat_stats  = db.get_category_stats(wallet=db_wallet, year=year, month=month)
    display    = "🏦 Загальний (всі)" if wallet == "general" else f"👤 {uname(int(wallet))}"

    expenses = [(r["category"], r["total"]) for r in cat_stats if r["type"] == "expense"]
    incomes  = [(r["category"], r["total"]) for r in cat_stats if r["type"] == "income"]

    text = f"📊 *{display}*\n*{MONTHS_UK[month]} {year}*\n\n"

    if expenses:
        text += f"➖ *Витрати:* `{stats['expenses']:.2f} грн`\n"
        for cat, total in expenses:
            pct = (total / stats["expenses"] * 100) if stats["expenses"] else 0
            text += f"  {CAT_NAMES.get(cat, cat)}: `{total:.2f}` _({pct:.0f}%)_\n"

    if incomes:
        text += f"\n➕ *Доходи:* `{stats['income']:.2f} грн`\n"
        for cat, total in incomes:
            pct = (total / stats["income"] * 100) if stats["income"] else 0
            text += f"  {CAT_NAMES.get(cat, cat)}: `{total:.2f}` _({pct:.0f}%)_\n"

    if not expenses and not incomes:
        text += "Записів за цей місяць немає."

    await query.edit_message_text(
        text, parse_mode="Markdown",
        reply_markup=stats_nav_kb(wallet, year, month),
    )


# ── Settings ──────────────────────────────────────────────────────────────────
async def settings_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "⚙️ *Налаштування*\n\nОберіть дію:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🗑 Видалити запис",   callback_data="dl|0")],
            [InlineKeyboardButton("💰 Встановити бюджет", callback_data="settings_budget")],
            [InlineKeyboardButton("🔙 Назад",             callback_data="main_menu")],
        ]),
    )


# ── Delete list ───────────────────────────────────────────────────────────────
async def _show_del_list(query, page: int):
    offset = page * db.PAGE_SIZE
    rows   = db.get_transactions_paged(limit=db.PAGE_SIZE, offset=offset)
    total  = db.count_transactions()

    text = "🗑 *Оберіть запис для видалення:*\n"
    buttons = []
    for r in rows:
        emoji = "➖" if r["type"] == "expense" else "➕"
        cat   = CAT_NAMES.get(r["category"], r["category"])
        wlbl  = wallet_label(r["wallet"])
        date  = r["created_at"][5:10] if r["created_at"] else ""
        note  = f" {r['note']}" if r["note"] else ""
        label = f"{emoji} {r['amount']:.0f}грн {cat} {wlbl}{note} {date}"
        buttons.append([InlineKeyboardButton(label, callback_data=f"di|{r['id']}")])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ Новіші", callback_data=f"dl|{page - 1}"))
    if offset + db.PAGE_SIZE < total:
        nav.append(InlineKeyboardButton("Старіші ▶️", callback_data=f"dl|{page + 1}"))
    if nav:
        buttons.append(nav)

    if not rows:
        text += "\nЗаписів немає."

    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="settings")])
    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(buttons))


async def del_list_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    page = int(query.data.split("|")[1])
    await _show_del_list(query, page)


async def del_item_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    trans_id = int(query.data.split("|")[1])
    deleted  = db.delete_transaction_by_id(trans_id)
    await query.answer("✅ Видалено" if deleted else "❌ Не знайдено", show_alert=True)
    await _show_del_list(query, 0)


# ── Budget flow (ConversationHandler) ─────────────────────────────────────────
async def budget_menu_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    return await _render_budget_menu(query)


async def _render_budget_menu(query):
    gen   = db.get_general_budget()
    users = db.get_all_users()

    text = "💰 *Місячний бюджет витрат*\n\n"
    text += f"🏦 Загальний: `{gen:,.0f} грн`\n"
    for u in users:
        text += f"👤 {uname(u['telegram_id'])}: `{u['budget']:,.0f} грн`\n"
    text += "\nОберіть чий бюджет змінити:"

    rows = [[InlineKeyboardButton("🏦 Загальний", callback_data="bw_general")]]
    for u in db.get_all_users():
        tg_id = u["telegram_id"]
        rows.append([InlineKeyboardButton(f"👤 {uname(tg_id)}", callback_data=f"bw_{tg_id}")])
    rows.append([InlineKeyboardButton("🔙 Назад", callback_data="cancel_to_menu")])

    await query.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(rows))
    return B_TYPE


async def budget_who_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    who = query.data.replace("bw_", "")
    context.user_data["budget_who"] = who

    if who == "general":
        current = db.get_general_budget()
        name    = "Загальний"
    else:
        u       = db.get_user(int(who))
        current = u["budget"] if u else 0
        name    = uname(int(who))

    await query.edit_message_text(
        f"💰 *{name}*\nПоточний бюджет: `{current:,.0f} грн`\n\nВведіть новий місячний ліміт витрат (грн):",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔙 Назад", callback_data="settings_budget")
        ]]),
    )
    return B_AMOUNT


async def budget_amount_entered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip().replace(",", ".")
    try:
        amount = float(raw)
        if amount < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Введіть невід'ємне число:")
        return B_AMOUNT

    who = context.user_data.get("budget_who", "general")
    if who == "general":
        db.set_general_budget(amount)
        name = "Загальний"
    else:
        db.set_user_budget(int(who), amount)
        name = uname(int(who))

    context.user_data.clear()
    await update.message.reply_text(
        f"✅ Бюджет *{name}*: `{amount:,.0f} грн/місяць`",
        parse_mode="Markdown", reply_markup=main_kb(),
    )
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
                CallbackQueryHandler(category_chosen, pattern="^cat_"),
                CallbackQueryHandler(cancel_to_menu,  pattern="^cancel_to_menu$"),
            ],
            T_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, amount_entered),
                CallbackQueryHandler(back_to_cats,    pattern="^back_to_cats$"),
                CallbackQueryHandler(cancel_to_menu,  pattern="^cancel_to_menu$"),
            ],
            T_NOTE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, note_entered),
                CallbackQueryHandler(skip_note_cb,    pattern="^skip_note$"),
                CallbackQueryHandler(cancel_to_menu,  pattern="^cancel_to_menu$"),
            ],
            T_WHO: [
                CallbackQueryHandler(who_chosen,      pattern="^who_"),
                CallbackQueryHandler(cancel_to_menu,  pattern="^cancel_to_menu$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CommandHandler("start",  start),
        ],
    )

    budget_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(budget_menu_cb, pattern="^settings_budget$"),
        ],
        states={
            B_TYPE: [
                CallbackQueryHandler(budget_who_cb,  pattern="^bw_"),
                CallbackQueryHandler(cancel_to_menu, pattern="^cancel_to_menu$"),
            ],
            B_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, budget_amount_entered),
                CallbackQueryHandler(budget_menu_cb, pattern="^settings_budget$"),
                CallbackQueryHandler(cancel_to_menu, pattern="^cancel_to_menu$"),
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
    app.add_handler(CallbackQueryHandler(balance_cb,     pattern="^balance$"))
    app.add_handler(CallbackQueryHandler(stats_who_cb,   pattern="^stats_who$"))
    app.add_handler(CallbackQueryHandler(stats_show_cb,  pattern=r"^s[wm]\|"))
    app.add_handler(CallbackQueryHandler(settings_cb,    pattern="^settings$"))
    app.add_handler(CallbackQueryHandler(del_list_cb,    pattern=r"^dl\|"))
    app.add_handler(CallbackQueryHandler(del_item_cb,    pattern=r"^di\|"))
    app.add_handler(CallbackQueryHandler(noop_cb,        pattern="^noop$"))
    app.add_handler(CallbackQueryHandler(main_menu_cb,   pattern="^main_menu$"))
    app.add_handler(CallbackQueryHandler(cancel_to_menu, pattern="^cancel_to_menu$"))

    logger.info("Bot started.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
