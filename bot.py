import discord
from discord.ext import commands
import json
import random
import asyncio
from datetime import datetime, date
import os

# ─── CONFIG ────────────────────────────────────────────────────────────────────
TOKEN = "YOUR_BOT_TOKEN_HERE"       # <- токен бота
PREFIX = "!"
STARTING_BALANCE = 1000
DAILY_REWARD = 500
DB_FILE = "casino_data.json"

# ── Логи (вывод / донат) ────────────────────────────────────────────────────────
LOG_CHANNEL_ID = 1506868100945940540   # канал для логов выводов/донатов
ADMIN_DISCORD_ID = 000000000000000000  # <- твой Discord ID (для ЛС-уведомлений)

# ── Реквизиты владельца (бот шлёт это игроку в ЛС при доните) ─────────────────
OWNER_PHONE   = "+7XXXXXXXXXX"         # <- твой номер телефона
OWNER_BANK    = "Тинькофф"             # <- название банка

# ── Курс: сколько монет = 1 рубль ─────────────────────────────────────────────
COINS_PER_RUBLE = 500                  # 500 монет = 1 руб → 10 000 монет = 20 руб
WITHDRAW_MIN    = 100_000              # минимальный вывод (монет)
# ───────────────────────────────────────────────────────────────────────────────

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix=PREFIX, intents=intents, help_command=None)


# ══════════════════════════════════════════════════════════
#  DATABASE
# ══════════════════════════════════════════════════════════

def load_db() -> dict:
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_db(db: dict):
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)

def get_user(db: dict, user_id: int) -> dict:
    uid = str(user_id)
    if uid not in db:
        db[uid] = {
            "balance": STARTING_BALANCE,
            "total_won": 0,
            "total_lost": 0,
            "games_played": 0,
            "last_daily": None,
            "daily_streak": 0,
            "tasks": {},
            "tasks_date": None,
        }
    return db[uid]


# ══════════════════════════════════════════════════════════
#  ЕЖЕДНЕВНЫЕ ЗАДАНИЯ
# ══════════════════════════════════════════════════════════

TASK_POOL = [
    {"id": "play_slots_3",    "desc": "Сыграй в слоты 3 раза",        "goal": 3,  "reward": 200, "type": "slots"},
    {"id": "play_slots_5",    "desc": "Сыграй в слоты 5 раз",         "goal": 5,  "reward": 350, "type": "slots"},
    {"id": "play_roulette_2", "desc": "Сыграй в рулетку 2 раза",      "goal": 2,  "reward": 200, "type": "roulette"},
    {"id": "play_roulette_4", "desc": "Сыграй в рулетку 4 раза",      "goal": 4,  "reward": 400, "type": "roulette"},
    {"id": "play_bj_2",       "desc": "Сыграй в блэкджек 2 раза",     "goal": 2,  "reward": 200, "type": "blackjack"},
    {"id": "play_bj_4",       "desc": "Сыграй в блэкджек 4 раза",     "goal": 4,  "reward": 400, "type": "blackjack"},
    {"id": "play_coin_5",     "desc": "Подбрось монетку 5 раз",       "goal": 5,  "reward": 150, "type": "coin"},
    {"id": "win_any_2",       "desc": "Выиграй в любой игре 2 раза",  "goal": 2,  "reward": 300, "type": "win"},
    {"id": "win_any_5",       "desc": "Выиграй в любой игре 5 раз",   "goal": 5,  "reward": 600, "type": "win"},
    {"id": "big_bet_500",     "desc": "Сделай ставку 500+ монет",     "goal": 1,  "reward": 250, "type": "bigbet"},
]

def refresh_tasks(user: dict):
    today = str(date.today())
    if user["tasks_date"] != today:
        chosen = random.sample(TASK_POOL, 3)
        user["tasks"] = {t["id"]: {"progress": 0, "done": False} for t in chosen}
        user["tasks_data"] = chosen
        user["tasks_date"] = today

def update_task(user: dict, event: str, amount: int = 0):
    if "tasks_data" not in user:
        return
    for t in user["tasks_data"]:
        tid = t["id"]
        if user["tasks"][tid]["done"]:
            continue
        match = False
        if t["type"] == event:
            match = True
        if t["type"] == "win" and event == "win":
            match = True
        if t["type"] == "bigbet" and event == "bigbet" and amount >= 500:
            match = True
        if match:
            user["tasks"][tid]["progress"] = min(user["tasks"][tid]["progress"] + 1, t["goal"])
            if user["tasks"][tid]["progress"] >= t["goal"]:
                user["tasks"][tid]["done"] = True

def check_completed_tasks(user: dict) -> list:
    result = []
    if "tasks_data" not in user:
        return result
    for t in user.get("tasks_data", []):
        tid = t["id"]
        if user["tasks"][tid]["done"] and not user["tasks"][tid].get("rewarded"):
            user["tasks"][tid]["rewarded"] = True
            result.append(t)
    return result


# ══════════════════════════════════════════════════════════
#  УТИЛИТЫ
# ══════════════════════════════════════════════════════════

def coin_fmt(n: int) -> str:
    return f"**{n:,}** 🪙"

def rub_fmt(coins: int) -> str:
    rub = coins / COINS_PER_RUBLE
    return f"**{rub:.2f} ₽**"

def make_bar(progress: int, goal: int, length: int = 8) -> str:
    filled = int(length * progress / goal) if goal else 0
    return "█" * filled + "░" * (length - filled)

def parse_bet(arg: str, balance: int) -> int | None:
    arg = arg.lower()
    if arg in ("all", "всё", "всe", "все"):
        return balance
    if arg in ("half", "пол", "половина"):
        return balance // 2
    try:
        val = int(arg)
        return val if val > 0 else None
    except ValueError:
        return None

async def send_log(guild: discord.Guild, embed: discord.Embed):
    ch = guild.get_channel(LOG_CHANNEL_ID)
    if ch:
        await ch.send(embed=embed)


# ══════════════════════════════════════════════════════════
#  СОБЫТИЯ
# ══════════════════════════════════════════════════════════

@bot.event
async def on_ready():
    print(f"✅  {bot.user} запущен!")
    await bot.change_presence(activity=discord.Game(name="🎰 Казино | !help"))


# ══════════════════════════════════════════════════════════
#  !help
# ══════════════════════════════════════════════════════════

@bot.command(name="help", aliases=["помощь"])
async def help_cmd(ctx):
    e = discord.Embed(title="🎰 КАЗИНО — Список команд", color=0xFFD700)
    e.add_field(name="💰 Экономика", value=(
        "`!баланс` — посмотреть баланс\n"
        "`!daily` — ежедневная награда\n"
        "`!топ` — топ игроков\n"
        "`!задания` — ежедневные задания"
    ), inline=False)
    e.add_field(name="🎮 Игры", value=(
        "`!слоты <ставка>` — 🎰 Слоты\n"
        "`!рулетка <ставка> <красное/чёрное/число>` — 🎡 Рулетка\n"
        "`!бж <ставка>` — 🃏 Блэкджек\n"
        "`!монетка <ставка> <орёл/решка>` — 🪙 Монетка\n"
        "`!битва <@игрок> <ставка>` — ⚔️ Битва"
    ), inline=False)
    e.add_field(name="💸 Финансы", value=(
        "`!вывод <монеты> <номер_телефона> <банк>` — вывод реальных денег\n"
        "`!донат <монеты>` — пополнить баланс за реальные деньги\n"
        f"Курс: **{COINS_PER_RUBLE:,}** монет = **1 ₽**\n"
        f"Минимальный вывод: **{WITHDRAW_MIN:,}** 🪙 = {rub_fmt(WITHDRAW_MIN)}"
    ), inline=False)
    e.add_field(name="💡 Подсказка", value="Вместо суммы: `all` (всё) или `half` (половину)", inline=False)
    e.set_footer(text="Удачи! 🍀")
    await ctx.send(embed=e)


# ══════════════════════════════════════════════════════════
#  !баланс
# ══════════════════════════════════════════════════════════

@bot.command(name="баланс", aliases=["balance", "bal", "бал"])
async def balance_cmd(ctx, member: discord.Member = None):
    target = member or ctx.author
    db = load_db()
    user = get_user(db, target.id)
    save_db(db)

    e = discord.Embed(title=f"💼 Баланс — {target.display_name}", color=0x2ECC71)
    e.add_field(name="Монеты", value=coin_fmt(user["balance"]), inline=True)
    e.add_field(name="В рублях", value=rub_fmt(user["balance"]), inline=True)
    e.add_field(name="Выиграно", value=coin_fmt(user["total_won"]), inline=True)
    e.add_field(name="Проиграно", value=coin_fmt(user["total_lost"]), inline=True)
    e.add_field(name="Игр сыграно", value=str(user["games_played"]), inline=True)
    e.set_thumbnail(url=target.display_avatar.url)
    await ctx.send(embed=e)


# ══════════════════════════════════════════════════════════
#  !daily
# ══════════════════════════════════════════════════════════

@bot.command(name="daily", aliases=["ежедневка", "деили"])
async def daily_cmd(ctx):
    db = load_db()
    user = get_user(db, ctx.author.id)
    today = str(date.today())

    if user["last_daily"] == today:
        await ctx.send(embed=discord.Embed(
            title="⏳ Уже получено!",
            description="Возвращайся завтра за новой наградой.",
            color=0xE74C3C
        ))
        return

    yesterday = str(date.fromordinal(date.today().toordinal() - 1))
    user["daily_streak"] = (user["daily_streak"] + 1) if user["last_daily"] == yesterday else 1
    bonus = min(user["daily_streak"] * 50, 500)
    user["balance"] += DAILY_REWARD + bonus
    user["last_daily"] = today
    save_db(db)

    e = discord.Embed(title="🎁 Ежедневная награда!", color=0xFFD700)
    e.add_field(name="Награда", value=coin_fmt(DAILY_REWARD), inline=True)
    e.add_field(name="Бонус стрика", value=coin_fmt(bonus), inline=True)
    e.add_field(name="Стрик", value=f"{user['daily_streak']} 🔥 дней", inline=True)
    e.add_field(name="Новый баланс", value=coin_fmt(user["balance"]), inline=False)
    await ctx.send(embed=e)


# ══════════════════════════════════════════════════════════
#  !задания
# ══════════════════════════════════════════════════════════

@bot.command(name="задания", aliases=["tasks", "квесты"])
async def tasks_cmd(ctx):
    db = load_db()
    user = get_user(db, ctx.author.id)
    refresh_tasks(user)
    save_db(db)

    e = discord.Embed(title="📋 Ежедневные задания", color=0x9B59B6)
    e.set_footer(text="Задания обновляются каждый день в полночь")
    for t in user.get("tasks_data", []):
        tid = t["id"]
        prog = user["tasks"][tid]["progress"]
        done = user["tasks"][tid]["done"]
        bar = make_bar(prog, t["goal"])
        status = "✅ Выполнено!" if done else f"{bar} {prog}/{t['goal']}"
        name = f"~~{t['desc']}~~" if done else t["desc"]
        e.add_field(name=name, value=f"Награда: {coin_fmt(t['reward'])}\n{status}", inline=False)
    await ctx.send(embed=e)


# ══════════════════════════════════════════════════════════
#  !топ
# ══════════════════════════════════════════════════════════

@bot.command(name="топ", aliases=["top", "leaderboard"])
async def top_cmd(ctx):
    db = load_db()
    sorted_users = sorted(db.items(), key=lambda x: x[1].get("balance", 0), reverse=True)[:10]
    medals = ["🥇","🥈","🥉","4️⃣","5️⃣","6️⃣","7️⃣","8️⃣","9️⃣","🔟"]
    lines = []
    for i, (uid, data) in enumerate(sorted_users):
        member = ctx.guild.get_member(int(uid))
        name = member.display_name if member else f"ID:{uid}"
        lines.append(f"{medals[i]} **{name}** — {coin_fmt(data.get('balance', 0))}")
    e = discord.Embed(title="🏆 Топ-10 игроков", color=0xFFD700)
    e.description = "\n".join(lines) if lines else "Пока никого нет"
    await ctx.send(embed=e)


# ══════════════════════════════════════════════════════════
#  ИГРА: БИТВА  (!битва)
# ══════════════════════════════════════════════════════════

pending_battles: dict = {}   # challenger_id -> {target_id, bet, msg}

@bot.command(name="битва", aliases=["battle", "дуэль", "дуэл"])
async def battle_cmd(ctx, opponent: discord.Member = None, bet_arg: str = None):
    if not opponent or not bet_arg:
        await ctx.send("❌ Использование: `!битва @игрок <ставка>`"); return
    if opponent.bot:
        await ctx.send("❌ Нельзя играть с ботом!"); return
    if opponent.id == ctx.author.id:
        await ctx.send("❌ Нельзя вызвать самого себя!"); return

    db = load_db()
    challenger = get_user(db, ctx.author.id)
    target     = get_user(db, opponent.id)

    bet = parse_bet(bet_arg, challenger["balance"])
    if bet is None:
        await ctx.send("❌ Неверная ставка."); return
    if bet > challenger["balance"]:
        await ctx.send(f"❌ Недостаточно монет! У тебя {coin_fmt(challenger['balance'])}"); return
    if bet > target["balance"]:
        await ctx.send(f"❌ У {opponent.display_name} недостаточно монет для такой ставки!"); return
    if bet < 1:
        await ctx.send("❌ Минимальная ставка — 1 монета."); return

    save_db(db)

    e = discord.Embed(
        title="⚔️ ВЫЗОВ НА БИТВУ!",
        description=(
            f"{ctx.author.mention} вызывает {opponent.mention} на дуэль!\n"
            f"Ставка: {coin_fmt(bet)} ({rub_fmt(bet)})\n\n"
            f"{opponent.mention}, ты принимаешь вызов?\n"
            f"Нажми ✅ чтобы принять или ❌ чтобы отказаться.\n"
            f"*(Вызов действует 60 секунд)*"
        ),
        color=0xE67E22
    )
    msg = await ctx.send(embed=e)
    await msg.add_reaction("✅")
    await msg.add_reaction("❌")

    pending_battles[ctx.author.id] = {
        "target_id": opponent.id,
        "bet": bet,
        "msg_id": msg.id,
        "channel_id": ctx.channel.id,
    }

    def check(reaction, user):
        return (
            user.id == opponent.id
            and str(reaction.emoji) in ("✅", "❌")
            and reaction.message.id == msg.id
        )

    try:
        reaction, _ = await bot.wait_for("reaction_add", timeout=60.0, check=check)
    except asyncio.TimeoutError:
        pending_battles.pop(ctx.author.id, None)
        await msg.edit(embed=discord.Embed(
            title="⚔️ Вызов истёк",
            description=f"{opponent.display_name} не ответил вовремя.",
            color=0x95A5A6
        ))
        return

    pending_battles.pop(ctx.author.id, None)

    if str(reaction.emoji) == "❌":
        await msg.edit(embed=discord.Embed(
            title="⚔️ Вызов отклонён",
            description=f"{opponent.display_name} отказался от битвы.",
            color=0xE74C3C
        ))
        return

    # ── Принято — разыгрываем ──────────────────────────────
    await asyncio.sleep(0.5)
    fight_msg = await ctx.send("⚔️ Битва начинается...")
    await asyncio.sleep(1.5)

    # Анимация
    frames = [
        f"⚔️ {ctx.author.display_name} наносит удар...",
        f"🛡️ {opponent.display_name} защищается...",
        f"💥 Решающий момент!",
    ]
    for frame in frames:
        await fight_msg.edit(content=frame)
        await asyncio.sleep(1)

    winner = random.choice([ctx.author, opponent])
    loser  = opponent if winner == ctx.author else ctx.author

    db = load_db()
    w = get_user(db, winner.id)
    l = get_user(db, loser.id)
    w["balance"] += bet
    l["balance"] -= bet
    w["total_won"] += bet * 2
    l["total_lost"] += bet
    w["games_played"] = w.get("games_played", 0) + 1
    l["games_played"] = l.get("games_played", 0) + 1
    save_db(db)

    result_e = discord.Embed(
        title="⚔️ БИТВА ЗАВЕРШЕНА!",
        color=0xFFD700
    )
    result_e.add_field(name="🏆 Победитель", value=winner.mention, inline=True)
    result_e.add_field(name="💀 Проигравший", value=loser.mention, inline=True)
    result_e.add_field(name="Выигрыш", value=f"+{coin_fmt(bet)}", inline=False)
    result_e.add_field(name=f"Баланс {winner.display_name}", value=coin_fmt(w["balance"]), inline=True)
    result_e.add_field(name=f"Баланс {loser.display_name}",  value=coin_fmt(l["balance"]), inline=True)

    await fight_msg.edit(content=None, embed=result_e)


# ══════════════════════════════════════════════════════════
#  ВЫВОД  (!вывод)
# ══════════════════════════════════════════════════════════

@bot.command(name="вывод", aliases=["withdraw", "вывести"])
async def withdraw_cmd(ctx, amount_arg: str = None, phone: str = None, *, bank: str = None):
    if not amount_arg or not phone or not bank:
        await ctx.send(
            "❌ Использование: `!вывод <монеты> <номер_телефона> <банк>`\n"
            f"Например: `!вывод 100000 +79991234567 Тинькофф`\n"
            f"Минимум: **{WITHDRAW_MIN:,}** 🪙 = {rub_fmt(WITHDRAW_MIN)}"
        )
        return

    db = load_db()
    user = get_user(db, ctx.author.id)

    amount = parse_bet(amount_arg, user["balance"])
    if amount is None:
        await ctx.send("❌ Неверная сумма."); return
    if amount < WITHDRAW_MIN:
        await ctx.send(f"❌ Минимальный вывод — **{WITHDRAW_MIN:,}** 🪙 ({rub_fmt(WITHDRAW_MIN)})"); return
    if amount > user["balance"]:
        await ctx.send(f"❌ Недостаточно монет! У тебя {coin_fmt(user['balance'])}"); return

    rub = amount / COINS_PER_RUBLE
    user["balance"] -= amount
    save_db(db)

    ts = datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    # ── ЛС владельцу ──────────────────────────────────────
    try:
        owner = await bot.fetch_user(ADMIN_DISCORD_ID)
        dm_e = discord.Embed(title="💸 НОВЫЙ ЗАПРОС НА ВЫВОД", color=0xFF6B35)
        dm_e.add_field(name="Игрок", value=f"{ctx.author} (ID: {ctx.author.id})", inline=False)
        dm_e.add_field(name="Сумма монет", value=coin_fmt(amount), inline=True)
        dm_e.add_field(name="К выплате", value=f"**{rub:.2f} ₽**", inline=True)
        dm_e.add_field(name="Телефон", value=f"`{phone}`", inline=True)
        dm_e.add_field(name="Банк", value=bank, inline=True)
        dm_e.set_footer(text=f"Время: {ts}")
        await owner.send(embed=dm_e)
    except Exception:
        pass  # Если ЛС закрыты — молча пропускаем

    # ── Лог в канал ───────────────────────────────────────
    log_e = discord.Embed(title="💸 ЗАПРОС НА ВЫВОД", color=0xFF6B35,
                          timestamp=datetime.now())
    log_e.set_author(name=str(ctx.author), icon_url=ctx.author.display_avatar.url)
    log_e.add_field(name="Игрок", value=ctx.author.mention, inline=True)
    log_e.add_field(name="Монеты", value=coin_fmt(amount), inline=True)
    log_e.add_field(name="Рублей", value=f"**{rub:.2f} ₽**", inline=True)
    log_e.add_field(name="Телефон", value=f"||`{phone}`||", inline=True)   # скрыто спойлером
    log_e.add_field(name="Банк", value=bank, inline=True)
    log_e.add_field(name="Статус", value="⏳ Ожидает выплаты", inline=False)
    log_e.set_footer(text=f"ID пользователя: {ctx.author.id}")
    await send_log(ctx.guild, log_e)

    # ── Ответ игроку ──────────────────────────────────────
    conf_e = discord.Embed(title="✅ Заявка на вывод принята!", color=0x2ECC71)
    conf_e.add_field(name="Сумма", value=coin_fmt(amount), inline=True)
    conf_e.add_field(name="К выплате", value=f"**{rub:.2f} ₽**", inline=True)
    conf_e.add_field(name="Телефон", value=f"`{phone}`", inline=True)
    conf_e.add_field(name="Банк", value=bank, inline=True)
    conf_e.add_field(name="Новый баланс", value=coin_fmt(user["balance"]), inline=False)
    conf_e.set_footer(text="Выплата обрабатывается администрацией вручную.")
    await ctx.send(embed=conf_e)


# ══════════════════════════════════════════════════════════
#  ДОНАТ  (!донат)
# ══════════════════════════════════════════════════════════

DONATE_PACKAGES = [
    (5_000,   "10 ₽"),
    (10_000,  "20 ₽"),
    (25_000,  "50 ₽"),
    (50_000,  "100 ₽"),
    (100_000, "200 ₽"),
    (250_000, "500 ₽"),
]

@bot.command(name="донат", aliases=["donate", "пополнить", "пополнение"])
async def donate_cmd(ctx, amount_arg: str = None):
    if not amount_arg:
        # Показываем пакеты
        e = discord.Embed(title="💎 Пополнение баланса", color=0x9B59B6)
        lines = "\n".join(
            f"`{coins:>8,}` 🪙  →  **{rub}**"
            for coins, rub in DONATE_PACKAGES
        )
        e.description = lines
        e.add_field(
            name="Как пополнить?",
            value=(
                f"1. Напиши `!донат <монеты>`\n"
                f"2. Бот пришлёт тебе в ЛС реквизиты\n"
                f"3. Переведи нужную сумму\n"
                f"4. Администратор зачислит монеты вручную\n\n"
                f"Курс: **{COINS_PER_RUBLE:,}** монет = **1 ₽**"
            ),
            inline=False
        )
        await ctx.send(embed=e)
        return

    db = load_db()
    user = get_user(db, ctx.author.id)

    amount = parse_bet(amount_arg, 999_999_999)
    if amount is None or amount < 1:
        await ctx.send("❌ Неверная сумма."); return

    rub = amount / COINS_PER_RUBLE
    ts = datetime.now().strftime("%d.%m.%Y %H:%M:%S")

    # ── ЛС игроку с реквизитами ───────────────────────────
    try:
        dm_e = discord.Embed(title="💎 Реквизиты для пополнения", color=0x9B59B6)
        dm_e.add_field(name="Сумма к оплате", value=f"**{rub:.2f} ₽**", inline=True)
        dm_e.add_field(name="Монет получишь", value=coin_fmt(amount), inline=True)
        dm_e.add_field(name="📱 Номер телефона", value=f"`{OWNER_PHONE}`", inline=False)
        dm_e.add_field(name="🏦 Банк", value=OWNER_BANK, inline=False)
        dm_e.add_field(
            name="❗ Важно",
            value=(
                "После оплаты напиши администратору и сообщи:\n"
                "• Свой Discord тег\n"
                "• Сумму перевода\n"
                "• Скриншот чека\n\n"
                "Монеты будут зачислены в течение 24 часов."
            ),
            inline=False
        )
        dm_e.set_footer(text=f"Запрос от {ts}")
        await ctx.author.send(embed=dm_e)
        dm_sent = True
    except discord.Forbidden:
        dm_sent = False

    # ── ЛС владельцу ──────────────────────────────────────
    try:
        owner = await bot.fetch_user(ADMIN_DISCORD_ID)
        owner_e = discord.Embed(title="💎 НОВЫЙ ЗАПРОС НА ДОНАТ", color=0x9B59B6)
        owner_e.add_field(name="Игрок", value=f"{ctx.author} (ID: {ctx.author.id})", inline=False)
        owner_e.add_field(name="Монетов хочет", value=coin_fmt(amount), inline=True)
        owner_e.add_field(name="К получению", value=f"**{rub:.2f} ₽**", inline=True)
        owner_e.set_footer(text=f"Время: {ts}")
        await owner.send(embed=owner_e)
    except Exception:
        pass

    # ── Лог в канал ───────────────────────────────────────
    log_e = discord.Embed(title="💎 ЗАПРОС НА ДОНАТ", color=0x9B59B6,
                          timestamp=datetime.now())
    log_e.set_author(name=str(ctx.author), icon_url=ctx.author.display_avatar.url)
    log_e.add_field(name="Игрок", value=ctx.author.mention, inline=True)
    log_e.add_field(name="Монетов", value=coin_fmt(amount), inline=True)
    log_e.add_field(name="Рублей", value=f"**{rub:.2f} ₽**", inline=True)
    log_e.add_field(name="Статус", value="⏳ Ожидает оплаты", inline=False)
    log_e.set_footer(text=f"ID: {ctx.author.id}")
    await send_log(ctx.guild, log_e)

    # ── Ответ в чат ───────────────────────────────────────
    conf_e = discord.Embed(title="💎 Запрос на пополнение создан!", color=0x2ECC71)
    conf_e.add_field(name="Монетов", value=coin_fmt(amount), inline=True)
    conf_e.add_field(name="Сумма", value=f"**{rub:.2f} ₽**", inline=True)
    if dm_sent:
        conf_e.description = "✅ Реквизиты отправлены тебе в **личные сообщения**!"
    else:
        conf_e.description = (
            f"⚠️ Не смог отправить ЛС (закрыты). Реквизиты:\n"
            f"📱 `{OWNER_PHONE}` | 🏦 {OWNER_BANK}\n"
            f"Сумма к переводу: **{rub:.2f} ₽**"
        )
    await ctx.send(embed=conf_e)


# ══════════════════════════════════════════════════════════
#  ADMIN: !зачислить  (вручную добавить монеты после доната)
# ══════════════════════════════════════════════════════════

@bot.command(name="зачислить", aliases=["addcoins", "выдать"])
@commands.has_permissions(administrator=True)
async def addcoins_cmd(ctx, member: discord.Member = None, amount: int = None):
    if not member or not amount:
        await ctx.send("❌ Использование: `!зачислить @игрок <монеты>`"); return
    if amount < 1:
        await ctx.send("❌ Укажи положительное число."); return

    db = load_db()
    user = get_user(db, member.id)
    user["balance"] += amount
    save_db(db)

    e = discord.Embed(title="✅ Монеты зачислены", color=0x2ECC71)
    e.add_field(name="Игрок", value=member.mention, inline=True)
    e.add_field(name="Зачислено", value=coin_fmt(amount), inline=True)
    e.add_field(name="Новый баланс", value=coin_fmt(user["balance"]), inline=True)
    await ctx.send(embed=e)

    # Уведомить игрока
    try:
        await member.send(embed=discord.Embed(
            title="💎 Баланс пополнен!",
            description=f"Тебе зачислено {coin_fmt(amount)} ({rub_fmt(amount)})!\nНовый баланс: {coin_fmt(user['balance'])}",
            color=0x2ECC71
        ))
    except Exception:
        pass

    # Лог
    log_e = discord.Embed(title="✅ ЗАЧИСЛЕНИЕ МОНЕТ", color=0x2ECC71, timestamp=datetime.now())
    log_e.add_field(name="Игрок", value=f"{member} ({member.id})", inline=True)
    log_e.add_field(name="Зачислено", value=coin_fmt(amount), inline=True)
    log_e.add_field(name="Администратор", value=str(ctx.author), inline=True)
    await send_log(ctx.guild, log_e)

@addcoins_cmd.error
async def addcoins_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ Нет прав администратора.")


# ══════════════════════════════════════════════════════════
#  ИГРА: СЛОТЫ
# ══════════════════════════════════════════════════════════

SLOT_SYMBOLS = ["🍒", "🍋", "🍇", "⭐", "💎", "7️⃣"]
SLOT_WEIGHTS = [35, 25, 20, 12, 5, 3]
SLOT_PAYOUTS = {
    ("💎","💎","💎"): 20, ("7️⃣","7️⃣","7️⃣"): 15, ("⭐","⭐","⭐"): 10,
    ("🍇","🍇","🍇"): 5, ("🍋","🍋","🍋"): 4,   ("🍒","🍒","🍒"): 3,
}

def spin_slots():
    return random.choices(SLOT_SYMBOLS, weights=SLOT_WEIGHTS, k=3)

def get_slot_multiplier(reels):
    combo = tuple(reels)
    if combo in SLOT_PAYOUTS:
        return SLOT_PAYOUTS[combo]
    if reels[0]==reels[1] or reels[1]==reels[2] or reels[0]==reels[2]:
        return 1.5
    return 0

@bot.command(name="слоты", aliases=["slots", "slot"])
async def slots_cmd(ctx, bet_arg: str = None):
    if not bet_arg:
        await ctx.send("❌ Укажи ставку: `!слоты <сумма>`"); return
    db = load_db()
    user = get_user(db, ctx.author.id)
    refresh_tasks(user)
    bet = parse_bet(bet_arg, user["balance"])
    if bet is None: await ctx.send("❌ Неверная ставка."); return
    if bet > user["balance"]: await ctx.send(f"❌ Недостаточно монет! У тебя {coin_fmt(user['balance'])}"); return
    if bet < 1: await ctx.send("❌ Минимум 1 монета."); return

    msg = await ctx.send("🎰 Крутим барабаны...")
    await asyncio.sleep(1)

    reels = spin_slots()
    mult = get_slot_multiplier(reels)
    display = " | ".join(reels)

    if mult > 0:
        win = int(bet * mult)
        user["balance"] += win - bet
        user["total_won"] += win
        result_text = f"🎉 Выигрыш! +{coin_fmt(win)} (x{mult})"
        color = 0x2ECC71
        update_task(user, "slots"); update_task(user, "win")
    else:
        user["balance"] -= bet
        user["total_lost"] += bet
        result_text = f"😔 Проигрыш. -{coin_fmt(bet)}"
        color = 0xE74C3C
        update_task(user, "slots")

    if bet >= 500: update_task(user, "bigbet", bet)
    user["games_played"] += 1
    completed = check_completed_tasks(user)
    for t in completed: user["balance"] += t["reward"]
    save_db(db)

    e = discord.Embed(title="🎰 СЛОТЫ", color=color)
    e.add_field(name="Барабаны", value=f"[ {display} ]", inline=False)
    e.add_field(name="Результат", value=result_text, inline=False)
    e.add_field(name="Баланс", value=coin_fmt(user["balance"]), inline=True)
    if completed:
        e.add_field(name="✅ Задания выполнены!", value="\n".join(f"+{coin_fmt(t['reward'])} — {t['desc']}" for t in completed), inline=False)
    await msg.edit(content=None, embed=e)


# ══════════════════════════════════════════════════════════
#  ИГРА: РУЛЕТКА
# ══════════════════════════════════════════════════════════

RED_NUMS   = {1,3,5,7,9,12,14,16,18,19,21,23,25,27,30,32,34,36}
BLACK_NUMS = {2,4,6,8,10,11,13,15,17,20,22,24,26,28,29,31,33,35}

@bot.command(name="рулетка", aliases=["roulette", "roul"])
async def roulette_cmd(ctx, bet_arg: str = None, choice: str = None):
    if not bet_arg or not choice:
        await ctx.send("❌ Использование: `!рулетка <ставка> <красное/чёрное/0-36>`"); return
    db = load_db()
    user = get_user(db, ctx.author.id)
    refresh_tasks(user)
    bet = parse_bet(bet_arg, user["balance"])
    if bet is None: await ctx.send("❌ Неверная ставка."); return
    if bet > user["balance"]: await ctx.send(f"❌ Недостаточно монет!"); return
    if bet < 1: await ctx.send("❌ Минимум 1 монета."); return

    choice = choice.lower()
    msg = await ctx.send("🎡 Колесо крутится...")
    await asyncio.sleep(1.5)

    result_num = random.randint(0, 36)
    result_color = "🟢" if result_num == 0 else ("🔴" if result_num in RED_NUMS else "⚫")

    won = False; mult = 0
    if choice in ("красное","red","красн"):
        if result_num in RED_NUMS: won=True; mult=2
    elif choice in ("чёрное","черное","black","черн"):
        if result_num in BLACK_NUMS: won=True; mult=2
    elif choice.isdigit():
        num=int(choice)
        if 0<=num<=36 and num==result_num: won=True; mult=36
    else:
        await ctx.send("❌ Ставить можно на: `красное`, `чёрное` или число `0-36`"); return

    if won:
        win=bet*mult; user["balance"]+=win-bet; user["total_won"]+=win
        result_text=f"🎉 Выигрыш! +{coin_fmt(win)} (x{mult})"; color=0x2ECC71; update_task(user,"win")
    else:
        user["balance"]-=bet; user["total_lost"]+=bet
        result_text=f"😔 Проигрыш. -{coin_fmt(bet)}"; color=0xE74C3C

    if bet>=500: update_task(user,"bigbet",bet)
    update_task(user,"roulette"); user["games_played"]+=1
    completed=check_completed_tasks(user)
    for t in completed: user["balance"]+=t["reward"]
    save_db(db)

    e=discord.Embed(title="🎡 РУЛЕТКА",color=color)
    e.add_field(name="Выпало",value=f"{result_color} **{result_num}**",inline=True)
    e.add_field(name="Твоя ставка",value=f"`{choice}` на {coin_fmt(bet)}",inline=True)
    e.add_field(name="Результат",value=result_text,inline=False)
    e.add_field(name="Баланс",value=coin_fmt(user["balance"]),inline=True)
    if completed:
        e.add_field(name="✅ Задания выполнены!",value="\n".join(f"+{coin_fmt(t['reward'])} — {t['desc']}" for t in completed),inline=False)
    await msg.edit(content=None,embed=e)


# ══════════════════════════════════════════════════════════
#  ИГРА: БЛЭКДЖЕК
# ══════════════════════════════════════════════════════════

CARD_RANKS=["2","3","4","5","6","7","8","9","10","J","Q","K","A"]
CARD_SUITS=["♠","♥","♦","♣"]

def new_deck():
    deck=[(r,s) for r in CARD_RANKS for s in CARD_SUITS]
    random.shuffle(deck); return deck

def card_value(rank):
    if rank in ("J","Q","K"): return 10
    if rank=="A": return 11
    return int(rank)

def hand_total(hand):
    total=sum(card_value(r) for r,s in hand)
    aces=sum(1 for r,s in hand if r=="A")
    while total>21 and aces: total-=10; aces-=1
    return total

def fmt_hand(hand):
    return " ".join(f"`{r}{s}`" for r,s in hand)

bj_games={}

@bot.command(name="бж",aliases=["blackjack","bj","блэкджек"])
async def bj_cmd(ctx, bet_arg: str = None):
    if not bet_arg: await ctx.send("❌ Использование: `!бж <ставка>`"); return
    if ctx.author.id in bj_games: await ctx.send("⚠️ У тебя уже идёт партия! Напиши `!взять` или `!стоп`"); return
    db=load_db(); user=get_user(db,ctx.author.id); refresh_tasks(user)
    bet=parse_bet(bet_arg,user["balance"])
    if bet is None: await ctx.send("❌ Неверная ставка."); return
    if bet>user["balance"]: await ctx.send(f"❌ Недостаточно монет!"); return
    if bet<1: await ctx.send("❌ Минимум 1 монета."); return

    deck=new_deck(); player=[deck.pop(),deck.pop()]; dealer=[deck.pop(),deck.pop()]
    bj_games[ctx.author.id]={"bet":bet,"deck":deck,"player":player,"dealer":dealer}
    user["balance"]-=bet; save_db(db)

    pt=hand_total(player)
    e=discord.Embed(title="🃏 БЛЭКДЖЕК",color=0x3498DB)
    e.add_field(name="Твои карты",value=f"{fmt_hand(player)} — **{pt}**",inline=False)
    e.add_field(name="Карты дилера",value=f"{fmt_hand([dealer[0]])} `??`",inline=False)
    e.add_field(name="Ставка",value=coin_fmt(bet),inline=True)

    if pt==21:
        win=int(bet*2.5); db=load_db(); u2=get_user(db,ctx.author.id)
        u2["balance"]+=win; u2["total_won"]+=win; u2["games_played"]+=1
        update_task(u2,"blackjack"); update_task(u2,"win")
        if bet>=500: update_task(u2,"bigbet",bet)
        completed=check_completed_tasks(u2)
        for t in completed: u2["balance"]+=t["reward"]
        save_db(db); del bj_games[ctx.author.id]; e.color=0xFFD700
        e.add_field(name="🎉 БЛЭКДЖЕК!",value=f"Автопобеда! +{coin_fmt(win)}",inline=False)
        if completed:
            e.add_field(name="✅ Задания!",value="\n".join(f"+{coin_fmt(t['reward'])} — {t['desc']}" for t in completed),inline=False)
    else:
        e.add_field(name="Действия",value="`!взять` — ещё карту\n`!стоп` — остановиться",inline=False)
    await ctx.send(embed=e)

@bot.command(name="взять",aliases=["hit","ещё"])
async def bj_hit(ctx):
    if ctx.author.id not in bj_games: await ctx.send("❌ Нет активной партии."); return
    game=bj_games[ctx.author.id]
    game["player"].append(game["deck"].pop())
    pt=hand_total(game["player"]); bet=game["bet"]
    e=discord.Embed(title="🃏 БЛЭКДЖЕК",color=0x3498DB)
    e.add_field(name="Твои карты",value=f"{fmt_hand(game['player'])} — **{pt}**",inline=False)
    e.add_field(name="Карты дилера",value=f"{fmt_hand([game['dealer'][0]])} `??`",inline=False)
    if pt>21:
        db=load_db(); u=get_user(db,ctx.author.id)
        u["total_lost"]+=bet; u["games_played"]+=1
        update_task(u,"blackjack")
        if bet>=500: update_task(u,"bigbet",bet)
        save_db(db); del bj_games[ctx.author.id]; e.color=0xE74C3C
        e.add_field(name="💥 Перебор!",value=f"Проигрыш. -{coin_fmt(bet)}",inline=False)
        e.add_field(name="Баланс",value=coin_fmt(u["balance"]),inline=True)
    elif pt==21:
        await bj_stand(ctx); return
    else:
        e.add_field(name="Действия",value="`!взять` — ещё карту\n`!стоп` — остановиться",inline=False)
    await ctx.send(embed=e)

@bot.command(name="стоп",aliases=["stand","stop","хватит"])
async def bj_stand(ctx):
    if ctx.author.id not in bj_games: await ctx.send("❌ Нет активной партии."); return
    game=bj_games.pop(ctx.author.id)
    player,dealer,deck,bet=game["player"],game["dealer"],game["deck"],game["bet"]
    while hand_total(dealer)<17: dealer.append(deck.pop())
    pt=hand_total(player); dt=hand_total(dealer)
    db=load_db(); u=get_user(db,ctx.author.id)
    if pt>dt or dt>21:
        win=bet*2; u["balance"]+=win; u["total_won"]+=win
        result=f"🎉 Победа! +{coin_fmt(win)}"; color=0x2ECC71; update_task(u,"win")
    elif pt==dt:
        u["balance"]+=bet; result="🤝 Ничья — ставка возвращена"; color=0xF39C12
    else:
        u["total_lost"]+=bet; result=f"😔 Проигрыш. -{coin_fmt(bet)}"; color=0xE74C3C
    u["games_played"]+=1; update_task(u,"blackjack")
    if bet>=500: update_task(u,"bigbet",bet)
    completed=check_completed_tasks(u)
    for t in completed: u["balance"]+=t["reward"]
    save_db(db)
    e=discord.Embed(title="🃏 БЛЭКДЖЕК — Итог",color=color)
    e.add_field(name="Твои карты",value=f"{fmt_hand(player)} — **{pt}**",inline=False)
    e.add_field(name="Карты дилера",value=f"{fmt_hand(dealer)} — **{dt}**",inline=False)
    e.add_field(name="Результат",value=result,inline=False)
    e.add_field(name="Баланс",value=coin_fmt(u["balance"]),inline=True)
    if completed:
        e.add_field(name="✅ Задания!",value="\n".join(f"+{coin_fmt(t['reward'])} — {t['desc']}" for t in completed),inline=False)
    await ctx.send(embed=e)


# ══════════════════════════════════════════════════════════
#  ИГРА: МОНЕТКА
# ══════════════════════════════════════════════════════════

@bot.command(name="монетка",aliases=["coin","coinflip","flip"])
async def coin_cmd(ctx, bet_arg: str = None, side: str = None):
    if not bet_arg or not side: await ctx.send("❌ Использование: `!монетка <ставка> <орёл/решка>`"); return
    db=load_db(); user=get_user(db,ctx.author.id); refresh_tasks(user)
    bet=parse_bet(bet_arg,user["balance"])
    if bet is None: await ctx.send("❌ Неверная ставка."); return
    if bet>user["balance"]: await ctx.send(f"❌ Недостаточно монет!"); return
    if bet<1: await ctx.send("❌ Минимум 1 монета."); return
    side=side.lower()
    if side not in ("орёл","орел","heads","решка","tails"): await ctx.send("❌ Выбери `орёл` или `решка`"); return

    msg=await ctx.send("🪙 Монетка в воздухе...")
    await asyncio.sleep(1)
    result=random.choice(["орёл","решка"])
    result_emoji="🦅" if result=="орёл" else "👑"
    won=(side in ("орёл","орел","heads"))==(result=="орёл")

    if won:
        user["balance"]+=bet; user["total_won"]+=bet*2
        result_text=f"🎉 Выигрыш! +{coin_fmt(bet)}"; color=0x2ECC71; update_task(user,"win")
    else:
        user["balance"]-=bet; user["total_lost"]+=bet
        result_text=f"😔 Проигрыш. -{coin_fmt(bet)}"; color=0xE74C3C

    if bet>=500: update_task(user,"bigbet",bet)
    update_task(user,"coin"); user["games_played"]+=1
    completed=check_completed_tasks(user)
    for t in completed: user["balance"]+=t["reward"]
    save_db(db)

    e=discord.Embed(title="🪙 МОНЕТКА",color=color)
    e.add_field(name="Выпало",value=f"{result_emoji} **{result.capitalize()}**",inline=True)
    e.add_field(name="Ты поставил",value=f"`{side}`",inline=True)
    e.add_field(name="Результат",value=result_text,inline=False)
    e.add_field(name="Баланс",value=coin_fmt(user["balance"]),inline=True)
    if completed:
        e.add_field(name="✅ Задания!",value="\n".join(f"+{coin_fmt(t['reward'])} — {t['desc']}" for t in completed),inline=False)
    await msg.edit(content=None,embed=e)


# ══════════════════════════════════════════════════════════
#  ЗАПУСК
# ══════════════════════════════════════════════════════════

bot.run(TOKEN)