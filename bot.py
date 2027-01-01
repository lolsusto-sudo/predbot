import asyncio, functools, io, json, logging, math, os, random, re, signal, sqlite3, time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

import cards

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID", "").strip()
TZ = ZoneInfo("Europe/Warsaw")   # fixed on purpose: ignores any TIMEZONE setting in .env / the host, so kickoff times are always Polish time
DB_PATH = os.getenv("DB_PATH", "data/bot.db")
LEAGUE_NAME = os.getenv("LEAGUE_NAME", "APL")
DEADLINE_MIN = int(os.getenv("DEADLINE_MINUTES", "60"))
CURRENCY = os.getenv("CURRENCY", f"{LEAGUE_NAME} $")
CASH_PER_POINT = int(os.getenv("CASH_PER_POINT", "10000"))   # paid to a club for every point it scores in a matchday

PTS_OUTCOME, PTS_DRAW, PTS_SPOT_ON = 2, 3, 5

COMPS = {
    "league": {"label": "League", "title": f"{LEAGUE_NAME} DIVISION 1", "emoji": "⚽", "color": 0x2ECC71, "cmd": "/lockin"},
    "ucl": {"label": "Champions League", "title": f"{LEAGUE_NAME} CHAMPIONS LEAGUE", "emoji": "🌟", "color": 0x3498DB, "cmd": "/lockin-ucl"},
    "nl": {"label": "Nations League", "title": f"{LEAGUE_NAME} NATIONS LEAGUE", "emoji": "🌍", "color": 0xE67E22, "cmd": "/lockin-nl"},
}
COMP_CHOICES = [app_commands.Choice(name=v["label"], value=k) for k, v in COMPS.items()]

PREDICTIONS_CHANNEL = os.getenv("PREDICTIONS_CHANNEL", "club predictions")
# Matchday results and the table are two separate messages in two separate channels.
# Channel names are matched ignoring emojis/brackets/dashes, so "「📊」matchday-results" matches "matchday-results".
_LEAGUE_RESULTS = os.getenv("LEAGUE_RESULTS_CHANNEL", "matchday-results")
_LEAGUE_TABLE = os.getenv("LEAGUE_TABLE_CHANNEL", "league-table")
RESULT_CHANNELS = {"league": _LEAGUE_RESULTS,
                   "ucl": os.getenv("UCL_RESULTS_CHANNEL", "ucl-matchday-results"),
                   "nl": os.getenv("NL_RESULTS_CHANNEL", _LEAGUE_RESULTS)}
TABLE_CHANNELS = {"league": _LEAGUE_TABLE,
                  "ucl": os.getenv("UCL_TABLE_CHANNEL", "ucl-bracket"),
                  "nl": os.getenv("NL_TABLE_CHANNEL", _LEAGUE_TABLE)}
MOTM_CHANNEL = os.getenv("MOTM_CHANNEL", "motm")
BALLON_CHANNEL = os.getenv("BALLON_CHANNEL", "ballon-dor")
RATINGS_CHANNEL = os.getenv("RATINGS_CHANNEL", "player-ratings")
HISTORY_CHANNEL = os.getenv("HISTORY_CHANNEL", "history")
TROPHY_CHANNEL = os.getenv("TROPHY_CHANNEL", "trophy-cabinet")
BACKUP_CHANNEL = os.getenv("BACKUP_CHANNEL", "bot-backups")   # private channel where the bot stores its database backups
BACKUP_KEEP = 10

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("predbot")

# ───────────── DATABASE ─────────────
os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
con = sqlite3.connect(DB_PATH)
con.row_factory = sqlite3.Row
def init_db():
    con.executescript("""
CREATE TABLE IF NOT EXISTS clubs(
  role_id INTEGER PRIMARY KEY, guild_id INTEGER NOT NULL, code TEXT NOT NULL, president_id INTEGER);
CREATE TABLE IF NOT EXISTS settings(
  guild_id INTEGER, key TEXT, value TEXT, PRIMARY KEY(guild_id, key));
CREATE TABLE IF NOT EXISTS matchdays(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, competition TEXT NOT NULL,
  number INTEGER NOT NULL, season INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open');
CREATE TABLE IF NOT EXISTS matches(
  id INTEGER PRIMARY KEY AUTOINCREMENT, matchday_id INTEGER NOT NULL, idx INTEGER NOT NULL,
  home TEXT NOT NULL, away TEXT NOT NULL, kickoff INTEGER NOT NULL,
  revealed INTEGER NOT NULL DEFAULT 0, home_goals INTEGER, away_goals INTEGER);
CREATE TABLE IF NOT EXISTS predictions(
  match_id INTEGER NOT NULL, role_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  p1h INTEGER, p1a INTEGER, p2h INTEGER, p2a INTEGER, updated_at INTEGER,
  PRIMARY KEY(match_id, role_id));
CREATE TABLE IF NOT EXISTS matchday_scores(
  matchday_id INTEGER NOT NULL, role_id INTEGER NOT NULL, points INTEGER NOT NULL, so INTEGER NOT NULL,
  PRIMARY KEY(matchday_id, role_id));
CREATE TABLE IF NOT EXISTS adjustments(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, role_id INTEGER NOT NULL, user_id INTEGER,
  competition TEXT NOT NULL, season INTEGER NOT NULL, points INTEGER NOT NULL, reason TEXT, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trophies(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
  season INTEGER NOT NULL, name TEXT NOT NULL, points INTEGER NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ratings(
  guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, base REAL NOT NULL, PRIMARY KEY(guild_id, user_id));
CREATE TABLE IF NOT EXISTS motm(
  matchday_id INTEGER PRIMARY KEY, user_id INTEGER, role_id INTEGER NOT NULL, points INTEGER NOT NULL, so INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS season_history(
  guild_id INTEGER NOT NULL, season INTEGER NOT NULL, ended_at INTEGER NOT NULL, summary TEXT NOT NULL,
  PRIMARY KEY(guild_id, season));
CREATE TABLE IF NOT EXISTS transactions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, role_id INTEGER NOT NULL,
  amount INTEGER NOT NULL, kind TEXT NOT NULL, other_role_id INTEGER, matchday_id INTEGER,
  note TEXT, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ix_tx_role ON transactions(role_id);
CREATE TABLE IF NOT EXISTS club_ratings(
  guild_id INTEGER NOT NULL, role_id INTEGER NOT NULL, base REAL NOT NULL, PRIMARY KEY(guild_id, role_id));
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS form_drops(
  id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, role_id INTEGER NOT NULL,
  matchday_id INTEGER NOT NULL, amount INTEGER NOT NULL, created_at INTEGER NOT NULL);
""")
    try:
        con.execute("ALTER TABLE clubs ADD COLUMN president_id INTEGER")
    except sqlite3.OperationalError:
        pass
    try:
        con.execute("ALTER TABLE matchday_scores ADD COLUMN user_id INTEGER")
    except sqlite3.OperationalError:
        pass
    try:
        con.execute("ALTER TABLE trophies ADD COLUMN role_id INTEGER")
    except sqlite3.OperationalError:
        pass
    # Old rows: credit them to whoever is president of that club now.
    con.execute("""UPDATE matchday_scores SET user_id =
                   (SELECT president_id FROM clubs WHERE clubs.role_id = matchday_scores.role_id)
                   WHERE user_id IS NULL""")
    con.commit()


init_db()


def q(sql, args=()):
    return con.execute(sql, args).fetchall()

def q1(sql, args=()):
    return con.execute(sql, args).fetchone()

def ex(sql, args=()):
    cur = con.execute(sql, args)
    con.commit()
    return cur


# ───────────── HELPERS ─────────────
SCORE_RE = re.compile(r"(\d{1,2})\s*[-–—:]\s*(\d{1,2})")

def outcome(h, a):
    return "H" if h > a else "A" if h < a else "D"

def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())

def find_channel(guild, name):
    for ch in guild.text_channels:
        if norm(ch.name) == norm(name):
            return ch
    return None

def get_season(guild_id):
    r = q1("SELECT value FROM settings WHERE guild_id=? AND key='season'", (guild_id,))
    return int(r["value"]) if r else 1

def member_club(member):
    ids = {r.id for r in member.roles}
    for c in q("SELECT * FROM clubs WHERE guild_id=?", (member.guild.id,)):
        if c["role_id"] in ids:
            return c
    return None

def open_matchday(guild_id, comp):
    return q1("SELECT * FROM matchdays WHERE guild_id=? AND competition=? AND status='open' ORDER BY id DESC LIMIT 1",
              (guild_id, comp))

def pl_time(ts):
    """A timestamp as plain Polish clock time (Discord's own <t:> times show in each viewer's device timezone)."""
    return datetime.fromtimestamp(ts, TZ).strftime("%a %d %b, %H:%M")

def deadline_of(m):
    return m["kickoff"] - DEADLINE_MIN * 60

def is_admin(i):
    return bool(i.guild) and i.user.guild_permissions.manage_guild

async def deny(i):
    await i.response.send_message("⛔ Admins only.", ephemeral=True)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

def next_weekday(word, start):
    """'fri' or 'friday' -> the first such date on or after `start`, else None."""
    word = word.strip().lower()
    for n, name in enumerate(WEEKDAYS):
        if word in (name, name[:3]):
            return start + timedelta(days=(n - start.weekday()) % 7)
    return None

def parse_day(text):
    """today, tomorrow, Saturday, 09/01, 09/01/2027 or 2027-01-09 -> date, else None."""
    s = text.strip().lower()
    today = datetime.now(TZ).date()
    if s == "today":
        return today
    if s == "tomorrow":
        return today + timedelta(days=1)
    d = next_weekday(s, today)
    if d:
        return d
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})", s)
    if m:   # no year given: the next time that date comes round
        for year in (today.year, today.year + 1):
            try:
                d = today.replace(year=year, month=int(m[2]), day=int(m[1]))
            except ValueError:
                continue
            if d >= today:
                return d
    return None

def parse_kickoff(text, day=None):
    s = re.sub(r"\s+", " ", text.strip().upper())
    now = datetime.now(TZ)
    for fmt in ("%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
        try:
            return int(datetime.strptime(s, fmt).replace(tzinfo=TZ).timestamp())
        except ValueError:
            pass
    # optional weekday in front of the time, e.g. "SUN 18:00"
    weekday = None
    first, _, rest = s.partition(" ")
    found = next_weekday(first, day or now.date())
    if found:
        weekday, s = found, rest
    for fmt in ("%H:%M", "%I:%M%p", "%I:%M %p", "%I%p", "%I %p"):
        try:
            t = datetime.strptime(s, fmt)
        except ValueError:
            continue
        base = weekday or day or now.date()
        dt = datetime(base.year, base.month, base.day, t.hour, t.minute, tzinfo=TZ)
        if dt < now and not day:
            dt += timedelta(days=7 if weekday else 1)
        return int(dt.timestamp())
    return None

def score_match(p1, p2, actual):
    if actual in (p1, p2):
        return PTS_SPOT_ON, 1
    if outcome(*p1) == outcome(*actual):
        return (PTS_DRAW if outcome(*actual) == "D" else PTS_OUTCOME), 0
    return 0, 0

def standings(guild_id, comp, season):
    scored = """SELECT {agg} FROM matchday_scores ms JOIN matchdays d ON d.id = ms.matchday_id
                WHERE ms.role_id = c.role_id AND d.guild_id=? AND d.competition=? AND d.season=?"""
    return q(f"""
        SELECT c.role_id, c.code,
          COALESCE(({scored.format(agg='SUM(ms.points)')}), 0)
          + COALESCE((SELECT SUM(a.points) FROM adjustments a WHERE a.role_id = c.role_id
                      AND a.guild_id=? AND a.competition=? AND a.season=?), 0) AS pts,
          COALESCE(({scored.format(agg='SUM(ms.so)')}), 0) AS so
        FROM clubs c
        WHERE c.guild_id=?
        ORDER BY pts DESC, so DESC, c.code
    """, (guild_id, comp, season, guild_id, comp, season, guild_id, comp, season, guild_id))

def fmt_pred(r):
    return f"`{r['p1h']}-{r['p1a']}` • `{r['p2h']}-{r['p2a']}`"


def set_setting(guild_id, key, value):
    ex("INSERT OR REPLACE INTO settings VALUES(?,?,?)", (guild_id, key, str(value)))

def season_ended(guild_id):
    r = q1("SELECT value FROM settings WHERE guild_id=? AND key='season_status'", (guild_id,))
    return bool(r) and r["value"] == "ended"

def club_code_of(guild_id, uid):
    r = q1("SELECT code FROM clubs WHERE guild_id=? AND president_id=? ORDER BY code LIMIT 1", (guild_id, uid))
    return r["code"] if r else "—"


# ───────────── LEAGUE TABLE (plain text, GLP style) ─────────────
def rank_icon(n):
    if n <= 3:
        return ["🥇", "🥈", "🥉"][n - 1]
    if n == 10:
        return "🔟"
    return "".join(f"{c}\ufe0f\u20e3" for c in str(n))

def table_text(comp, season, table, matchday=None, final=False):
    """League table as a plain-text message (club roles are shown as @mentions)."""
    info = COMPS[comp]
    sep = "─" * 20
    rows = [f"{rank_icon(n)} <@&{r['role_id']}> — {r['pts']} pts | {r['so']} SO" for n, r in enumerate(table, 1)]
    if final:
        head = f"🏁 **{info['title']} FINAL TABLE**"
        sub = f"*{LEAGUE_NAME} SEASON {season} FINAL STANDINGS*"
        foot = f"⚽ *{LEAGUE_NAME} ENGINE • SEASON {season} COMPLETE*"
    else:
        head = f"🏆 **{info['title']} LEAGUE TABLE**"
        parts = [f"{LEAGUE_NAME} SEASON {season}"]
        if comp != "league":
            parts.append(info["label"].upper())
        if matchday:
            parts.append(f"MATCHDAY {matchday}")
        parts.append(f"{datetime.now(TZ):%Y/%m/%d}")
        sub = f"*{' '.join(parts)} · Season {season}*"
        foot = f"⚽ *{LEAGUE_NAME} ENGINE • OFFICIAL STANDINGS*"
    return "\n".join([head, sub, sep, *(rows or ["No clubs yet."]), sep, foot])


# ───────────── ECONOMY (club balances) ─────────────
# Balances are never stored directly: a club's balance is the sum of its ledger rows in `transactions`.
def money(n):
    return f"{n:,} {CURRENCY}"

def balance_of(role_id):
    return q1("SELECT COALESCE(SUM(amount), 0) b FROM transactions WHERE role_id=?", (role_id,))["b"]

def add_tx(guild_id, role_id, amount, kind, other=None, matchday_id=None, note=None):
    ex("""INSERT INTO transactions(guild_id,role_id,amount,kind,other_role_id,matchday_id,note,created_at)
          VALUES(?,?,?,?,?,?,?,?)""", (guild_id, role_id, amount, kind, other, matchday_id, note, int(time.time())))

def transfer(guild_id, src, dst, amount, note=None):
    """Move money between two clubs; both ledger rows are saved together or not at all."""
    now = int(time.time())
    sql = """INSERT INTO transactions(guild_id,role_id,amount,kind,other_role_id,note,created_at)
             VALUES(?,?,?,?,?,?,?)"""
    con.execute(sql, (guild_id, src, -amount, "pay_out", dst, note, now))
    con.execute(sql, (guild_id, dst, amount, "pay_in", src, note, now))
    con.commit()

def pay_matchday_income(guild_id, md, label, scores):
    """Pay every club CASH_PER_POINT for each point it scored. Safe to run twice for the same matchday."""
    ex("DELETE FROM transactions WHERE kind='matchday' AND matchday_id=?", (md["id"],))
    total = 0
    for role_id, (pts, _so) in scores.items():
        if pts > 0:
            amt = pts * CASH_PER_POINT
            add_tx(guild_id, role_id, amt, "matchday", matchday_id=md["id"], note=f"{label} MD{md['number']} · {pts} pts")
            total += amt
    return total

def registered_club(guild_id, role_id):
    return q1("SELECT * FROM clubs WHERE role_id=? AND guild_id=?", (role_id, guild_id))

def tx_line(t):
    sign = f"{t['amount']:+,}"
    note = f" — {t['note']}" if t["note"] else ""
    if t["kind"] == "matchday":
        body = f"📈 **{sign}** · {t['note'] or 'matchday income'}"
    elif t["kind"] == "pay_out":
        body = f"💸 **{sign}** · paid <@&{t['other_role_id']}>{note}"
    elif t["kind"] == "pay_in":
        body = f"💰 **{sign}** · from <@&{t['other_role_id']}>{note}"
    else:
        body = f"🛠️ **{sign}** · {t['note'] or 'admin adjustment'}"
    return f"{body} · <t:{t['created_at']}:R>"


# ───────────── PLAYER STATS, RATINGS, BALLON D'OR ─────────────
# A "player" is a club president. Their numbers come from their club's results while they were president.
RATING_MIN, RATING_MAX = 75, 98
RATING_SCALE = float(os.getenv("RATING_SCALE", "1000"))   # bigger = ratings climb more slowly
W_LEAGUE, W_TOURN, W_SPOT_ON, W_TROPHY = 1.0, 1.25, 2.0, 3.0

TROPHY_PRESETS = {"league": ("League Title", 20), "ucl": ("Champions League", 25),
                  "nl": ("Nations League", 15), "other": ("Trophy", 10)}
TROPHY_CHOICES = [app_commands.Choice(name=f"{n} ({p} pts)", value=k) for k, (n, p) in TROPHY_PRESETS.items()]


def player_stats(guild_id, season=None):
    """Totals per user id: league/tournament points, spot-ons, trophy points. season=None -> whole career."""
    stats = {}

    def row(uid):
        return stats.setdefault(uid, {"league": 0, "tourn": 0, "so": 0, "trophy": 0, "trophies": 0})

    args = (guild_id,) + ((season,) if season is not None else ())
    sf = " AND d.season=?" if season is not None else ""
    for r in q("""SELECT ms.user_id uid, d.competition comp, SUM(ms.points) pts, SUM(ms.so) so
                  FROM matchday_scores ms JOIN matchdays d ON d.id = ms.matchday_id
                  WHERE d.guild_id=? AND ms.user_id IS NOT NULL""" + sf + " GROUP BY ms.user_id, d.competition", args):
        s = row(r["uid"])
        s["league" if r["comp"] == "league" else "tourn"] += r["pts"]
        s["so"] += r["so"]
    sf = " AND season=?" if season is not None else ""
    for r in q("""SELECT user_id uid, competition comp, SUM(points) pts FROM adjustments
                  WHERE guild_id=? AND user_id IS NOT NULL""" + sf + " GROUP BY user_id, competition", args):
        row(r["uid"])["league" if r["comp"] == "league" else "tourn"] += r["pts"]
    for r in q("SELECT user_id uid, SUM(points) pts, COUNT(*) n FROM trophies WHERE guild_id=?" + sf + " GROUP BY user_id", args):
        s = row(r["uid"])
        s["trophy"] += r["pts"]
        s["trophies"] += r["n"]
    return stats


def rating_gain(s):
    """How far above the 75 floor a player's results have carried them (diminishing returns, never past 98)."""
    if not s:
        return 0.0
    score = W_LEAGUE * s["league"] + W_TOURN * s["tourn"] + W_SPOT_ON * s["so"] + W_TROPHY * s["trophy"]
    return (RATING_MAX - RATING_MIN) * (1 - math.exp(-max(score, 0) / RATING_SCALE))

def rating_value(base, s):
    return int(max(RATING_MIN, min(RATING_MAX, round(base + rating_gain(s)))))

def club_stats_all(guild_id, season=None):
    """Totals per CLUB (role id): league/tournament points, spot-ons, trophy points. season=None -> all time."""
    stats = {}

    def row(rid):
        return stats.setdefault(rid, {"league": 0, "tourn": 0, "so": 0, "trophy": 0, "trophies": 0})

    args = (guild_id,) + ((season,) if season is not None else ())
    for r in q("""SELECT ms.role_id rid, d.competition comp, SUM(ms.points) pts, SUM(ms.so) so
                  FROM matchday_scores ms JOIN matchdays d ON d.id = ms.matchday_id
                  WHERE d.guild_id=?""" + (" AND d.season=?" if season is not None else "")
               + " GROUP BY ms.role_id, d.competition", args):
        s_ = row(r["rid"])
        s_["league" if r["comp"] == "league" else "tourn"] += r["pts"]
        s_["so"] += r["so"]
    for r in q("""SELECT role_id rid, competition comp, SUM(points) pts FROM adjustments WHERE guild_id=?"""
               + (" AND season=?" if season is not None else "") + " GROUP BY role_id, competition", args):
        row(r["rid"])["league" if r["comp"] == "league" else "tourn"] += r["pts"]
    # a trophy counts for the club the player was in; old trophies fall back to the club they are president of
    for r in q("""SELECT COALESCE(t.role_id, (SELECT c.role_id FROM clubs c
                                              WHERE c.guild_id=t.guild_id AND c.president_id=t.user_id LIMIT 1)) rid,
                         SUM(t.points) pts, COUNT(*) n
                  FROM trophies t WHERE t.guild_id=?""" + (" AND t.season=?" if season is not None else "")
               + " GROUP BY rid", args):
        if r["rid"] is not None:
            s_ = row(r["rid"])
            s_["trophy"] += r["pts"]
            s_["trophies"] += r["n"]
    return stats


def club_base(guild_id, role_id):
    r = q1("SELECT base FROM club_ratings WHERE guild_id=? AND role_id=?", (guild_id, role_id))
    if r:
        return r["base"]
    c = q1("SELECT president_id FROM clubs WHERE role_id=?", (role_id,))
    if c and c["president_id"]:   # old per-player rating of the president becomes the club's starting point
        b = q1("SELECT base FROM ratings WHERE guild_id=? AND user_id=?", (guild_id, c["president_id"]))
        if b:
            return b["base"]
    return RATING_MIN

def club_rating(guild_id, role_id, stats=None):
    stats = stats if stats is not None else club_stats_all(guild_id)
    return rating_value(club_base(guild_id, role_id), stats.get(role_id))

def all_club_ratings(guild_id):
    """{role_id: (ovr, club_code)}. Everyone in a club shares that club's overall."""
    stats = club_stats_all(guild_id)
    return {c["role_id"]: (rating_value(club_base(guild_id, c["role_id"]), stats.get(c["role_id"])), c["code"])
            for c in q("SELECT * FROM clubs WHERE guild_id=?", (guild_id,))}


# ───────────── FORM DROPS ─────────────
FORM_WINDOW = 3                                                 # matchdays that count as "recent form"
FORM_DROP_CHANCE = float(os.getenv("FORM_DROP_CHANCE", "0.5"))  # chance a slumping club is actually downgraded (0 = off)
FORM_MILD, FORM_DEEP = 0.60, 0.35                               # recent average below 60% -> -1, below 35% -> -2

def apply_form_drops(guild_id, comp, season, clubs):
    """After a matchday: a club scoring far below its own season average MIGHT lose 1 or 2 overall.
    Needs 6+ finished matchdays in that competition; a club can't be hit again within 3 matchdays."""
    ids = [r["id"] for r in q("""SELECT id FROM matchdays WHERE guild_id=? AND competition=? AND season=?
                                 AND status='done' ORDER BY id DESC""", (guild_id, comp, season))]
    if FORM_DROP_CHANCE <= 0 or len(ids) < 2 * FORM_WINDOW:
        return []
    recent_ids = ids[:FORM_WINDOW]
    stats = club_stats_all(guild_id)
    out = []
    for c in clubs:
        rid = c["role_id"]
        pts = {r["matchday_id"]: r["points"] for r in q(
            "SELECT matchday_id, points FROM matchday_scores WHERE role_id=? AND matchday_id IN (%s)" % ",".join("?" * len(ids)),
            [rid] + ids)}
        recent = [pts.get(m, 0) for m in recent_ids]
        earlier = [pts.get(m, 0) for m in ids[FORM_WINDOW:]]
        recent_avg, base_avg = sum(recent) / len(recent), sum(earlier) / len(earlier)
        if base_avg < 4 or recent_avg >= base_avg * FORM_MILD:
            continue
        if q1("SELECT 1 FROM form_drops WHERE role_id=? AND matchday_id IN (%s)" % ",".join("?" * len(recent_ids)),
              [rid] + recent_ids):
            continue
        if random.random() >= FORM_DROP_CHANCE:
            continue
        amount = 2 if recent_avg < base_avg * FORM_DEEP else 1
        old = club_rating(guild_id, rid, stats)
        new = max(RATING_MIN, old - amount)
        if new == old:
            continue
        ex("INSERT OR REPLACE INTO club_ratings VALUES(?,?,?)", (guild_id, rid, new - rating_gain(stats.get(rid))))
        ex("INSERT INTO form_drops(guild_id,role_id,matchday_id,amount,created_at) VALUES(?,?,?,?,?)",
           (guild_id, rid, recent_ids[0], old - new, int(time.time())))
        out.append((rid, old, new, c["code"], f"{recent_avg:.1f} pts/matchday lately vs {base_avg:.1f} earlier"))
    return out


def ballon_rows(guild_id, season):
    """Ballon d'Or table: trophy points + 1 point per spot-on in completed matchdays."""
    rows = [{"uid": uid, "pts": s["trophy"] + s["so"], "trophy": s["trophy"], "so": s["so"]}
            for uid, s in player_stats(guild_id, season).items() if s["trophy"] + s["so"] > 0]
    return sorted(rows, key=lambda r: (-r["pts"], -r["trophy"], -r["so"], r["uid"]))

def ballon_embed(guild_id, season, final=False):
    lines = [f"**{n}.** <@{r['uid']}> — **{r['pts']} pts** · 🏆 {r['trophy']} trophy pts · 🎯 {r['so']} spot-on pts"
             for n, r in enumerate(ballon_rows(guild_id, season)[:10], 1)]
    emb = discord.Embed(
        title=f"🏆 {LEAGUE_NAME} Season {season} — Ballon d'Or {'FINAL ' if final else ''}Top 10",
        description="Season points from trophies and spot-ons earned in fully completed matchdays.\n\n"
                    + ("\n".join(lines) or "*No points yet.*"),
        color=0xF1C40F)
    emb.set_footer(text="Trophies are recorded by admins; spot-on points are awarded once per completed matchday.")
    return emb


def pick_motm(players, clubs_by_role, table):
    """One winner per matchday: the single person whose lock-ins scored the most points.
    Ties: more spot-ons, then their club's season points, then club code, then user id."""
    season_pts = {r["role_id"]: r["pts"] for r in table}
    best = None
    for uid, p in players.items():
        if p["pts"] <= 0:
            continue
        club = clubs_by_role[p["role_id"]]
        key = (-p["pts"], -p["so"], -season_pts.get(p["role_id"], 0), club["code"], uid)
        if best is None or key < best[0]:
            best = (key, uid, p["pts"], p["so"], club)
    return best[1:] if best else None


# ───────────── POSTING HELPERS ─────────────
async def resolve_member(guild, uid):
    m = guild.get_member(uid)
    if m is None:
        try:
            m = await guild.fetch_member(uid)
        except discord.HTTPException:
            return None, None
    return m.display_name, m

async def make_card_file(guild, uid, club_code, ovr, **card_kw):
    name, member = await resolve_member(guild, uid)
    avatar = None
    if member:
        try:
            avatar = await member.display_avatar.replace(size=256, static_format="png").read()
        except discord.HTTPException:
            pass
    render = functools.partial(cards.render_card, name or "Player", club_code, ovr, avatar,
                               league=LEAGUE_NAME, **card_kw)
    buf = await asyncio.get_running_loop().run_in_executor(None, render)
    return discord.File(buf, filename="card.png"), name

async def post_to(i, name, label, **kwargs):
    """Send to the named channel (falls back to where the command was used). Returns a status line."""
    ch = find_channel(i.guild, name)
    target = ch or i.channel
    try:
        await target.send(**kwargs)
    except discord.HTTPException as e:
        log.warning("Could not post %s to %s: %s", label, target, e)
        return f"❌ {label}: couldn't post in {target.mention} (Discord error {e.status})"
    return f"✅ {label} → {ch.mention}" if ch else f"⚠️ {label}: channel `{name}` not found, posted here instead"

async def post_motm(i, comp, md, club, uid, pts, so, ovr):
    info = COMPS[comp]
    file, name = await make_card_file(i.guild, uid, club["code"], ovr, motm=True)
    who = name or f"<@{uid}>"
    tag = "" if comp == "league" else f"{info['label'].upper()} "
    emb = discord.Embed(title=f"🏆 {LEAGUE_NAME} MAN OF THE MATCH",
                        description=f"**{who}** · {club['code']}\n\n**{pts} MOTM points** (scored prediction points)\n**{so} Spot Ons**",
                        color=info["color"])
    emb.set_image(url="attachment://card.png")
    emb.set_footer(text=f"{LEAGUE_NAME} SEASON {md['season']} {tag}MATCHDAY {md['number']} "
                        f"{datetime.now(TZ):%Y/%m/%d} · One winner for the whole matchday")
    return await post_to(i, MOTM_CHANNEL, "Man of the Match", embed=emb, file=file)


# ───────────── BOT ─────────────
class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def close(self):
        try:   # last-second backup so a restart/redeploy never loses the latest changes
            if not db_is_empty() and con.total_changes != _last_backup_changes:
                g = backup_guild()
                if g:
                    await asyncio.wait_for(push_backup(g, "shutdown"), timeout=8)
        except Exception:
            log.exception("Shutdown backup failed")
        await super().close()

    async def setup_hook(self):
        try:   # hosts stop bots with SIGTERM: turn that into a clean close() so the shutdown backup runs
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, lambda: asyncio.ensure_future(self.close()))
        except Exception:
            pass   # not supported on Windows
        if GUILD_ID:
            g = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=g)
            await self.tree.sync(guild=g)
        else:
            await self.tree.sync()
        reveal_loop.start()

    async def on_ready(self):
        log.info("Logged in as %s", self.user)
        if getattr(self, "_started", False):   # on_ready also fires after reconnects
            return
        self._started = True
        await auto_restore()
        if not backup_guild():
            await alert_owner(f"⚠️ **{LEAGUE_NAME} bot:** I can't find a `{BACKUP_CHANNEL}` channel, so my data is NOT being backed up. "
                              f"Create a private channel with that name and give me View Channel, Send Messages, Attach Files "
                              f"and Read Message History.")
        backup_loop.start()

bot = Bot()
tree = bot.tree


@tree.error
async def on_app_error(i: discord.Interaction, error):
    log.exception("Command error", exc_info=error)
    msg = "❌ Something went wrong. Tell the admin."
    if i.response.is_done():
        await i.followup.send(msg, ephemeral=True)
    else:
        await i.response.send_message(msg, ephemeral=True)


# ───────────── BIG MATCHDAYS (Discord allows only 5 boxes per pop-up) ─────────────
MAX_MATCHES, PAGE = 100, 5
RESULT_DRAFTS = {}   # matchday id -> {match id: (home, away)} until every score is in

def chunks(blocks, limit=3500, sep="\n"):
    """Join text blocks into pieces that fit inside one Discord embed."""
    out, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(sep) + len(b) > limit:
            out.append(cur)
            cur = ""
        cur = cur + sep + b if cur else b
    return out + [cur] if cur else out


class PageButtons(discord.ui.View):
    """One button per group of 5 matches. `done` holds the match ids already filled in."""
    def __init__(self, matches, done, make_modal):
        super().__init__(timeout=900)
        for start in range(0, len(matches), PAGE):
            group = matches[start:start + PAGE]
            full = all(m["id"] in done for m in group)
            button = discord.ui.Button(label=f"{start + 1}-{start + len(group)}" + (" ✓" if full else ""),
                                       style=discord.ButtonStyle.success if full else discord.ButtonStyle.primary)
            button.callback = self.opener(group, make_modal)
            self.add_item(button)

    @staticmethod
    def opener(group, make_modal):
        async def callback(i: discord.Interaction):
            await i.response.send_modal(make_modal(group))
        return callback


def lockin_pages(comp, club, md, matches):
    done = {r["match_id"] for r in q("SELECT match_id FROM predictions WHERE role_id=?", (club["role_id"],))}
    def make_modal(group):
        existing = {p["match_id"]: p for p in q(
            "SELECT * FROM predictions WHERE role_id=? AND match_id IN (%s)" % ",".join("?" * len(group)),
            [club["role_id"]] + [m["id"] for m in group])}
        return LockinModal(comp, club, md, group, existing, matches)
    return PageButtons(matches, done, make_modal)


def result_pages(comp, md, matches):
    return PageButtons(matches, RESULT_DRAFTS.get(md["id"], {}),
                       lambda group: ResultsModal(comp, md, group, matches))


# ───────────── LOCK IN (any club member) ─────────────
class LockinModal(discord.ui.Modal):
    def __init__(self, comp, club, md, matches, existing, all_matches=None):
        super().__init__(title=f"Lock in • {COMPS[comp]['label']} MD{md['number']}"[:45])
        self.club, self.fields = club, []
        self.comp, self.md, self.all_matches = comp, md, all_matches or matches
        for m in matches:
            e = existing.get(m["id"])
            ti = discord.ui.TextInput(
                label=f"{m['home']} vs {m['away']}"[:45],
                placeholder="Two scores, same outcome: 1-0, 2-1",
                default=f"{e['p1h']}-{e['p1a']}, {e['p2h']}-{e['p2a']}" if e else None,
                required=False, max_length=20)
            self.add_item(ti)
            self.fields.append((m, ti))

    async def on_submit(self, i: discord.Interaction):
        now = time.time()
        ok, bad = [], []
        for m, ti in self.fields:
            txt, label = ti.value.strip(), f"{m['home']} vs {m['away']}"
            if not txt:
                continue
            if deadline_of(m) <= now:
                bad.append(f"⏰ **{label}** — deadline passed")
                continue
            found = SCORE_RE.findall(txt)
            if len(found) != 2:
                bad.append(f"❓ **{label}** — need exactly two scores like `1-0, 2-1`")
                continue
            (a, b), (c, d) = [(int(x), int(y)) for x, y in found]
            if outcome(a, b) != outcome(c, d):
                bad.append(f"🚫 **{label}** — both predictions must have the same outcome (win/draw/loss)")
                continue
            ex("""INSERT INTO predictions(match_id,role_id,user_id,p1h,p1a,p2h,p2a,updated_at)
                  VALUES(?,?,?,?,?,?,?,?)
                  ON CONFLICT(match_id,role_id) DO UPDATE SET user_id=excluded.user_id,
                  p1h=excluded.p1h,p1a=excluded.p1a,p2h=excluded.p2h,p2a=excluded.p2a,updated_at=excluded.updated_at""",
               (m["id"], self.club["role_id"], i.user.id, a, b, c, d, int(now)))
            ok.append(f"✅ **{label}** — `{a}-{b}` • `{c}-{d}`")
        await i.response.send_message(
            embed=discord.Embed(title="🔒 Lock-in", description="\n".join(ok + bad) or "Nothing entered.",
                                color=0x2ECC71 if not bad else 0xE67E22),
            ephemeral=True,
            **({"view": lockin_pages(self.comp, self.club, self.md, self.all_matches)}
               if len(self.all_matches) > PAGE else {}))


async def lockin_flow(i: discord.Interaction, comp: str):
    if not i.guild:
        return await i.response.send_message("Use this in the server.", ephemeral=True)
    club = member_club(i.user)
    if not club:
        return await i.response.send_message("You don't have a club role. Ask an admin.", ephemeral=True)
    md = open_matchday(i.guild.id, comp)
    if not md:
        return await i.response.send_message(f"No open {COMPS[comp]['label']} matchday right now.", ephemeral=True)
    now = time.time()
    matches = [m for m in q("SELECT * FROM matches WHERE matchday_id=? ORDER BY idx", (md["id"],)) if deadline_of(m) > now]
    if not matches:
        return await i.response.send_message("⏰ Predictions are closed for this matchday.", ephemeral=True)
    if len(matches) > PAGE:
        return await i.response.send_message("Pick which matches to predict:",
                                             view=lockin_pages(comp, club, md, matches), ephemeral=True)
    existing = {p["match_id"]: p for p in q(
        "SELECT * FROM predictions WHERE role_id=? AND match_id IN (%s)" % ",".join("?" * len(matches)),
        [club["role_id"]] + [m["id"] for m in matches])}
    await i.response.send_modal(LockinModal(comp, club, md, matches, existing))

@tree.command(name="lockin", description="Lock in your league predictions (any club member)")
async def lockin(i: discord.Interaction):
    await lockin_flow(i, "league")

@tree.command(name="lockin-ucl", description="Lock in your Champions League predictions (any club member)")
async def lockin_ucl(i: discord.Interaction):
    await lockin_flow(i, "ucl")

@tree.command(name="lockin-nl", description="Lock in your Nations League predictions (any club member)")
async def lockin_nl(i: discord.Interaction):
    await lockin_flow(i, "nl")


@tree.command(name="viewlockin", description="See what your club has locked in")
async def viewlockin(i: discord.Interaction):
    if not i.guild:
        return await i.response.send_message("Use this in the server.", ephemeral=True)
    club = member_club(i.user)
    if not club:
        return await i.response.send_message("You don't have a club role.", ephemeral=True)
    emb = discord.Embed(title=f"🔎 Lock-ins • {club['code']}", color=0x9B59B6)
    shown, pages = False, []
    for comp, info in COMPS.items():
        md = open_matchday(i.guild.id, comp)
        if not md:
            continue
        matches = q("SELECT * FROM matches WHERE matchday_id=? ORDER BY idx", (md["id"],))
        preds = {p["match_id"]: p for p in q(
            "SELECT * FROM predictions WHERE role_id=? AND match_id IN (%s)" % ",".join("?" * len(matches)),
            [club["role_id"]] + [m["id"] for m in matches])}
        if comp != "league" and not preds:
            continue
        lines = []
        for m in matches:
            p = preds.get(m["id"])
            tag = "🔒" if deadline_of(m) <= time.time() else "⏳"
            what = f"{fmt_pred(p)} · by <@{p['user_id']}>" if p else "*not locked in*"
            lines.append(f"{tag} **{m['home']} vs {m['away']}**\n└ {what} · closes <t:{deadline_of(m)}:R>")
        for text in chunks(lines):
            pages.append(discord.Embed(title=f"{info['emoji']} {info['label']} • Matchday {md['number']} • {club['code']}",
                                       description=text, color=0x9B59B6))
        shown = True
    if not shown:
        emb.description = "No open matchdays right now."
        pages = [emb]
    await i.response.send_message(embed=pages[0], ephemeral=True)
    for page in pages[1:]:
        await i.followup.send(embed=page, ephemeral=True)


# ───────────── SEND MATCHDAY ─────────────
class SendMatchdayModal(discord.ui.Modal):
    number = discord.ui.TextInput(label="Matchday number (blank = next)", required=False, max_length=4)
    matches = discord.ui.TextInput(
        label="Matches (one per line:  Home vs Away | time)",
        style=discord.TextStyle.paragraph,
        placeholder="Arsenal vs Chelsea | 20:00\nLiverpool vs Man City | 8:30pm",
        max_length=4000)
    more1 = discord.ui.TextInput(label="More matches (optional)", style=discord.TextStyle.paragraph,
                                 required=False, max_length=4000)
    more2 = discord.ui.TextInput(label="Even more matches (optional)", style=discord.TextStyle.paragraph,
                                 required=False, max_length=4000)
    more3 = discord.ui.TextInput(label="Last box (optional)", style=discord.TextStyle.paragraph,
                                 required=False, max_length=4000)

    def __init__(self, comp, day=None):
        super().__init__(title=f"Send {COMPS[comp]['label']} matchday")
        self.comp, self.day = comp, day

    async def on_submit(self, i: discord.Interaction):
        comp, now = self.comp, time.time()
        if open_matchday(i.guild.id, comp):
            return await i.response.send_message(
                "⚠️ There's still an open matchday. Use `/matchdaygameresults` or `/cancelmatchday` first.", ephemeral=True)
        parsed, errors = [], []
        for n, line in enumerate([l for box in (self.matches, self.more1, self.more2, self.more3)
                                 for l in box.value.splitlines() if l.strip()], 1):
            if "|" not in line:
                errors.append(f"Line {n}: missing `| time`")
                continue
            teams, _, t = line.rpartition("|")
            sides = re.split(r"\s+(?:vs\.?|v)\s+", teams.strip(), flags=re.I)
            ko = parse_kickoff(t, self.day)
            if len(sides) != 2 or not all(sides):
                errors.append(f"Line {n}: write it as `Home vs Away | 20:00`")
            elif ko is None:
                errors.append(f"Line {n}: couldn't read the time `{t.strip()}`")
            elif ko - DEADLINE_MIN * 60 <= now:
                errors.append(f"Line {n}: the prediction deadline would already have passed")
            else:
                parsed.append((sides[0].strip(), sides[1].strip(), ko))
        if not parsed:
            errors.append("No matches found.")
        if len(parsed) > MAX_MATCHES:
            errors.append(f"Max {MAX_MATCHES} matches per matchday.")
        if errors:
            return await i.response.send_message(("❌ " + "\n❌ ".join(errors))[:1900], ephemeral=True)

        season = get_season(i.guild.id)
        if self.number.value.strip().isdigit():
            num = int(self.number.value)
        else:
            last = q1("SELECT MAX(number) n FROM matchdays WHERE guild_id=? AND competition=? AND season=? AND status!='cancelled'",
                      (i.guild.id, comp, season))
            num = (last["n"] or 0) + 1
        mid = ex("INSERT INTO matchdays(guild_id,competition,number,season) VALUES(?,?,?,?)",
                 (i.guild.id, comp, num, season)).lastrowid
        for idx, (h, a, ko) in enumerate(parsed):
            ex("INSERT INTO matches(matchday_id,idx,home,away,kickoff) VALUES(?,?,?,?,?)", (mid, idx, h, a, ko))

        info = COMPS[comp]
        lines = [f"**{h}** vs **{a}**\n🕒 <t:{ko}:F> · 🇵🇱 {pl_time(ko)} (Poland)\n"
                 f"🔒 locks <t:{ko - DEADLINE_MIN * 60}:R> · 🇵🇱 {pl_time(ko - DEADLINE_MIN * 60)}" for h, a, ko in parsed]
        pages = [discord.Embed(title=f"{info['emoji']} {info['title']} • MATCHDAY {num}",
                               description=text, color=info["color"]) for text in chunks(lines, sep="\n\n")]
        pages[-1].add_field(name="How to play",
                            value=f"Anyone in a club can use {info['cmd']} to lock in **two** scorelines per match for their club (same outcome).\n"
                                  f"Predictions close **{DEADLINE_MIN} min before kickoff**. Check yours with `/viewlockin`.",
                            inline=False)
        pages[-1].set_footer(text=f"{LEAGUE_NAME} ENGINE • Season {season}")
        await i.response.send_message(embed=pages[0])
        for page in pages[1:]:
            await i.followup.send(embed=page)

@tree.command(name="sendmatchday", description="(Admin) Post a new matchday")
@app_commands.describe(competition="League, UCL or NL (default League)",
                       day="First match day: today, tomorrow, Saturday or 09/01")
@app_commands.choices(competition=COMP_CHOICES)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def sendmatchday(i: discord.Interaction, competition: str = "league", day: str = None):
    if not is_admin(i):
        return await deny(i)
    if season_ended(i.guild.id):
        return await i.response.send_message(
            f"Season {get_season(i.guild.id)} is closed. Use `/startseason` first.", ephemeral=True)
    start = None
    if day:
        start = parse_day(day)
        if not start or start < datetime.now(TZ).date():
            return await i.response.send_message(
                "❌ Use a day that isn't in the past: `today`, `tomorrow`, `Saturday` or `09/01`.", ephemeral=True)
    await i.response.send_modal(SendMatchdayModal(competition, start))


# ───────────── RESULTS ─────────────
class ResultsModal(discord.ui.Modal):
    def __init__(self, comp, md, matches, all_matches=None):
        super().__init__(title=f"Results • {COMPS[comp]['label']} MD{md['number']}"[:45])
        self.comp, self.md, self.fields = comp, md, []
        self.all_matches = all_matches or matches
        draft = RESULT_DRAFTS.get(md["id"], {})
        for m in matches:
            old = draft.get(m["id"])
            ti = discord.ui.TextInput(label=f"{m['home']} vs {m['away']}"[:45], placeholder="Final score, e.g. 2-1",
                                      default=f"{old[0]}-{old[1]}" if old else None, max_length=7)
            self.add_item(ti)
            self.fields.append((m, ti))

    async def on_submit(self, i: discord.Interaction):
        entered, errors = {}, []
        for m, ti in self.fields:
            f = SCORE_RE.fullmatch(ti.value.strip())
            if not f:
                errors.append(f"❌ {m['home']} vs {m['away']}: `{ti.value}` isn't a score like `2-1`")
            else:
                entered[m["id"]] = (int(f.group(1)), int(f.group(2)))
        if q1("SELECT status FROM matchdays WHERE id=?", (self.md["id"],))["status"] != "open":
            self.comp = None   # stops add-ons from posting this matchday's results a second time
            return await i.response.send_message("That matchday is already closed.", ephemeral=True)
        draft = RESULT_DRAFTS.setdefault(self.md["id"], {})
        draft.update(entered)
        left = sum(m["id"] not in draft for m in self.all_matches)
        if errors or left:
            note = "\n".join(errors + [f"**{left}** match(es) still need a score."])
            more = {"view": result_pages(self.comp, self.md, self.all_matches)} if len(self.all_matches) > PAGE else {}
            return await i.response.send_message(note, ephemeral=True, **more)
        results = [(m, draft[m["id"]]) for m in self.all_matches]
        RESULT_DRAFTS.pop(self.md["id"])
        await i.response.defer(ephemeral=True)

        guild, md, comp = i.guild, self.md, self.comp
        info, season = COMPS[comp], self.md["season"]
        ratings_before = all_club_ratings(guild.id)
        for m, (h, a) in results:
            ex("UPDATE matches SET home_goals=?, away_goals=? WHERE id=?", (h, a, m["id"]))

        clubs = q("SELECT * FROM clubs WHERE guild_id=?", (guild.id,))
        scores, players = {}, {}
        for c in clubs:
            pts = so = 0
            for m, actual in results:
                p = q1("SELECT * FROM predictions WHERE match_id=? AND role_id=?", (m["id"], c["role_id"]))
                if p:
                    sp, s_ = score_match((p["p1h"], p["p1a"]), (p["p2h"], p["p2a"]), actual)
                    pts, so = pts + sp, so + s_
                    me = players.setdefault(p["user_id"], {"pts": 0, "so": 0, "role_id": c["role_id"]})
                    me["pts"] += sp
                    me["so"] += s_
            scores[c["role_id"]] = (pts, so)
            ex("INSERT OR REPLACE INTO matchday_scores(matchday_id,role_id,points,so,user_id) VALUES(?,?,?,?,?)",
               (md["id"], c["role_id"], pts, so, c["president_id"]))
        ex("UPDATE matchdays SET status='done' WHERE id=?", (md["id"],))
        paid = pay_matchday_income(guild.id, md, info["label"], scores)
        ratings_after = all_club_ratings(guild.id)
        table = standings(guild.id, comp, season)

        # 1) matchday results (its own message, results channel)
        title = f"{info['emoji']} {info['title']} • MATCHDAY {md['number']} RESULTS"
        score_pages = chunks(["**FINAL SCORES**"] + [f"▫️ {m['home']} **{h} – {a}** {m['away']}" for m, (h, a) in results])
        pages = [discord.Embed(title=title, description=text, color=info["color"]) for text in score_pages]
        tiers = {}
        for c in clubs:
            pts, so = scores[c["role_id"]]
            tiers.setdefault(pts, []).append((so, c))
        icons = ["🔥", "⚡", "✨", "🌙", "💤"]
        for n, pts in enumerate(sorted(tiers, reverse=True)):
            rows = sorted(tiers[pts], key=lambda t: (-t[0], t[1]["code"]))
            val = "  ".join(f"<@&{c['role_id']}>" + (f" {'⭐' * min(so, 5)}" if so else "")
                            for so, c in rows)
            if n % 5 == 0:
                pages.append(discord.Embed(color=info["color"]))
            pages[-1].add_field(name=f"{icons[min(n, len(icons) - 1)]} {pts} POINTS", value=val[:1024], inline=False)
        pages[-1].set_footer(text=f"⭐ = Spot On (+{PTS_SPOT_ON}) • {LEAGUE_NAME} ENGINE")
        pages[-1].timestamp = datetime.now(timezone.utc)
        notes = []
        for page in pages:
            notes.append(await post_to(i, RESULT_CHANNELS[comp], "Matchday results", embed=page))
        notes = list(dict.fromkeys(notes))

        # 2) league table (separate message, table channel)
        notes.append(await post_to(i, TABLE_CHANNELS[comp], "League table",
                                   content=table_text(comp, season, table, md["number"]),
                                   allowed_mentions=discord.AllowedMentions.none()))
        notes.append(f"💰 Matchday income paid: {money(CASH_PER_POINT)} per point ({money(paid)} in total)")

        # 3) man of the match
        motm = pick_motm(players, {c["role_id"]: c for c in clubs}, table)
        if motm:
            uid, pts, so, club = motm
            ex("INSERT OR REPLACE INTO motm VALUES(?,?,?,?,?)", (md["id"], uid, club["role_id"], pts, so))
            ovr = ratings_after.get(club["role_id"], (RATING_MIN, club["code"]))[0]
            try:
                notes.append(await post_motm(i, comp, md, club, uid, pts, so, ovr))
            except Exception:
                log.exception("MOTM card failed")
                notes.append("❌ Man of the Match: card failed (see bot log)")

        # 4) rating changes
        ups = [(new[0], rid, ratings_before.get(rid, (RATING_MIN, new[1]))[0], new[1])
               for rid, new in ratings_after.items() if new[0] > ratings_before.get(rid, (RATING_MIN, new[1]))[0]]
        if ups:
            lines = [f"📈 <@&{rid}> **{old} → {new}** · {code}" for new, rid, old, code in sorted(ups, reverse=True)]
            up_emb = discord.Embed(title=f"{LEAGUE_NAME} ENGINE • RATING UPDATES • {info['label']} MD{md['number']}",
                                   description="\n".join(lines)[:4096], color=0x2ECC71)
            notes.append(await post_to(i, RATINGS_CHANNEL, "Rating updates", embed=up_emb))

        # 5) form drops
        drops = apply_form_drops(guild.id, comp, season, clubs)
        if drops:
            lines = [f"📉 <@&{rid}> **{old} → {new}** · {code} · {why}" for rid, old, new, code, why in drops]
            drop_emb = discord.Embed(title=f"{LEAGUE_NAME} ENGINE • FORM DROP • {info['label']} MD{md['number']}",
                                     description="\n".join(lines)[:4096], color=0xE74C3C)
            drop_emb.set_footer(text="Scoring far below their own average can cost a club 1-2 overall. Good results bring it back.")
            notes.append(await post_to(i, RATINGS_CHANNEL, "Form drops", embed=drop_emb))
        await i.followup.send("\n".join(notes), ephemeral=True)


@tree.command(name="matchdaygameresults", description="(Admin) Enter final scores and award points")
@app_commands.describe(competition="League, UCL or NL (default League)")
@app_commands.choices(competition=COMP_CHOICES)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def matchdaygameresults(i: discord.Interaction, competition: str = "league"):
    if not is_admin(i):
        return await deny(i)
    md = open_matchday(i.guild.id, competition)
    if not md:
        return await i.response.send_message("No open matchday for that competition.", ephemeral=True)
    matches = q("SELECT * FROM matches WHERE matchday_id=? ORDER BY idx", (md["id"],))
    if len(matches) > PAGE:
        return await i.response.send_message("Enter the scores in groups. Points are awarded once all are in.",
                                             view=result_pages(competition, md, matches), ephemeral=True)
    await i.response.send_modal(ResultsModal(competition, md, matches))


@tree.command(name="cancelmatchday", description="(Admin) Cancel the open matchday (no points)")
@app_commands.choices(competition=COMP_CHOICES)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def cancelmatchday(i: discord.Interaction, competition: str = "league"):
    if not is_admin(i):
        return await deny(i)
    md = open_matchday(i.guild.id, competition)
    if not md:
        return await i.response.send_message("Nothing open to cancel.", ephemeral=True)
    ex("UPDATE matchdays SET status='cancelled' WHERE id=?", (md["id"],))
    await i.response.send_message(f"🗑️ Cancelled matchday {md['number']}.", ephemeral=True)


# ───────────── CLUBS / STANDINGS / SEASON ─────────────
@tree.command(name="addclub", description="(Admin) Register a club: its role, short code and president")
@app_commands.describe(role="The club's role", code="Short code, e.g. RZN", president="The club owner/president")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def addclub(i: discord.Interaction, role: discord.Role, code: str, president: discord.Member):
    if not is_admin(i):
        return await deny(i)
    ex("INSERT OR REPLACE INTO clubs(role_id,guild_id,code,president_id) VALUES(?,?,?,?)",
       (role.id, i.guild.id, code.upper()[:10], president.id))
    await i.response.send_message(f"✅ {role.mention} = **{code.upper()}**, president {president.mention}.", ephemeral=True)


@tree.command(name="setpresident", description="(Admin) Change a club's president")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def setpresident(i: discord.Interaction, role: discord.Role, president: discord.Member):
    if not is_admin(i):
        return await deny(i)
    if not q1("SELECT 1 FROM clubs WHERE role_id=?", (role.id,)):
        return await i.response.send_message("That role isn't a registered club. Use /addclub.", ephemeral=True)
    ex("UPDATE clubs SET president_id=? WHERE role_id=?", (president.id, role.id))
    await i.response.send_message(f"✅ {president.mention} is now president of {role.mention}.", ephemeral=True)


@tree.command(name="removeclub", description="(Admin) Unregister a club")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def removeclub(i: discord.Interaction, role: discord.Role):
    if not is_admin(i):
        return await deny(i)
    ex("DELETE FROM clubs WHERE role_id=?", (role.id,))
    await i.response.send_message("🗑️ Removed.", ephemeral=True)


@tree.command(name="clubs", description="List registered clubs and presidents")
@app_commands.guild_only()
async def clubs_cmd(i: discord.Interaction):
    rows = q("SELECT * FROM clubs WHERE guild_id=? ORDER BY code", (i.guild.id,))
    text = "\n".join(f"`{c['code']}` — <@&{c['role_id']}> • 👑 " + (f"<@{c['president_id']}>" if c["president_id"] else "none")
                     for c in rows)
    await i.response.send_message(text or "No clubs yet.", ephemeral=True)


@tree.command(name="standings", description="Show the current table")
@app_commands.choices(competition=COMP_CHOICES)
@app_commands.guild_only()
async def standings_cmd(i: discord.Interaction, competition: str = "league"):
    season = get_season(i.guild.id)
    last = q1("SELECT MAX(number) n FROM matchdays WHERE guild_id=? AND competition=? AND season=? AND status='done'",
              (i.guild.id, competition, season))
    await i.response.send_message(
        table_text(competition, season, standings(i.guild.id, competition, season), last["n"]),
        allowed_mentions=discord.AllowedMentions.none())


@tree.command(name="setseason", description="(Admin) Jump to a season number (use /endseason + /startseason normally)")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def setseason(i: discord.Interaction, number: int):
    if not is_admin(i):
        return await deny(i)
    set_setting(i.guild.id, "season", number)
    set_setting(i.guild.id, "season_status", "active")
    await i.response.send_message(f"✅ Season is now **{number}**.", ephemeral=True)


# ───────────── SEASONS ─────────────
class ConfirmView(discord.ui.View):
    def __init__(self, user_id, on_confirm):
        super().__init__(timeout=90)
        self.user_id, self.on_confirm = user_id, on_confirm

    async def interaction_check(self, i: discord.Interaction):
        if i.user.id != self.user_id:
            await i.response.send_message("This isn't your prompt.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def yes(self, i: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await self.on_confirm(i)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def no(self, i: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await i.response.edit_message(content="Cancelled.", view=None)


async def finish_season(i: discord.Interaction, season: int):
    guild, notes = i.guild, []
    summary = {"champions": {}, "ballon": []}
    champ_lines = []
    for comp, info in COMPS.items():
        if not q1("SELECT 1 FROM matchdays WHERE guild_id=? AND competition=? AND season=? AND status='done'",
                  (guild.id, comp, season)):
            continue
        table = standings(guild.id, comp, season)
        if not table:
            continue
        top = table[0]
        summary["champions"][comp] = {"role_id": top["role_id"], "code": top["code"], "pts": top["pts"]}
        champ_lines.append(f"{info['emoji']} **{info['label']}:** <@&{top['role_id']}> — {top['pts']} pts")
        notes.append(await post_to(i, TABLE_CHANNELS[comp], f"{info['label']} final table",
                                   content=table_text(comp, season, table, final=True),
                                   allowed_mentions=discord.AllowedMentions.none()))

    ballon = ballon_rows(guild.id, season)
    summary["ballon"] = [{"uid": r["uid"], "pts": r["pts"]} for r in ballon[:10]]
    notes.append(await post_to(i, BALLON_CHANNEL, "Ballon d'Or", embed=ballon_embed(guild.id, season, final=True)))

    recap = list(champ_lines)
    if ballon:
        recap.append(f"👑 **Ballon d'Or:** <@{ballon[0]['uid']}> — {ballon[0]['pts']} pts")
    hist = discord.Embed(title=f"📜 {LEAGUE_NAME} SEASON {season} — FINAL RECAP",
                         description="\n".join(recap) or "*No completed matchdays this season.*", color=0x9B59B6)
    hist.set_footer(text=f"{LEAGUE_NAME} ENGINE")
    notes.append(await post_to(i, HISTORY_CHANNEL, "Season recap", embed=hist))

    ex("INSERT OR REPLACE INTO season_history VALUES(?,?,?,?)", (guild.id, season, int(time.time()), json.dumps(summary)))
    set_setting(guild.id, "season_status", "ended")
    if not q1("SELECT 1 FROM trophies WHERE guild_id=? AND season=?", (guild.id, season)):
        notes.append(f"ℹ️ No trophies recorded for Season {season}. Add them with `/addtrophy` (the Ballon d'Or updates by itself).")
    notes.append(f"Season {season} is closed. Use `/startseason` when you're ready for the next one.")
    return notes


@tree.command(name="endseason", description="(Admin) Close the season: post final tables, Ballon d'Or and recap")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def endseason(i: discord.Interaction):
    if not is_admin(i):
        return await deny(i)
    season = get_season(i.guild.id)
    if season_ended(i.guild.id):
        return await i.response.send_message(f"Season {season} is already closed. Use `/startseason`.", ephemeral=True)
    open_ = q("SELECT competition, number FROM matchdays WHERE guild_id=? AND season=? AND status='open'", (i.guild.id, season))
    if open_:
        names = ", ".join(f"{COMPS[o['competition']]['label']} MD{o['number']}" for o in open_)
        return await i.response.send_message(
            f"⚠️ Finish or cancel these open matchdays first: {names}", ephemeral=True)

    async def go(ci: discord.Interaction):
        await ci.response.edit_message(content="⏳ Closing the season…", view=None)
        try:
            notes = await finish_season(ci, season)
        except Exception:
            log.exception("endseason failed")
            return await ci.edit_original_response(content="❌ Something went wrong closing the season. Check the bot log.")
        await ci.edit_original_response(content="\n".join(notes))

    await i.response.send_message(
        f"End **Season {season}**? This posts the final tables, the Ballon d'Or and the recap, and closes the season "
        f"(no new matchdays until `/startseason`).\n"
        f"Record trophies with `/addtrophy` first if you haven't.",
        view=ConfirmView(i.user.id, go), ephemeral=True)


@tree.command(name="startseason", description="(Admin) Start the next season (tables reset, ratings carry over)")
@app_commands.describe(number="Season number (default: next one)")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def startseason(i: discord.Interaction, number: app_commands.Range[int, 1, 999] = None):
    if not is_admin(i):
        return await deny(i)
    cur = get_season(i.guild.id)
    if not season_ended(i.guild.id):
        return await i.response.send_message(f"Season {cur} is still running. Use `/endseason` first.", ephemeral=True)
    new = number or cur + 1
    if new <= cur:
        return await i.response.send_message(f"The new season must be higher than {cur}.", ephemeral=True)
    set_setting(i.guild.id, "season", new)
    set_setting(i.guild.id, "season_status", "active")
    emb = discord.Embed(
        title=f"🎬 {LEAGUE_NAME} SEASON {new} HAS STARTED",
        description="Tables and Ballon d'Or points are back to zero.\nPlayer ratings carry over and keep growing with every result.",
        color=0x2ECC71)
    emb.set_footer(text=f"{LEAGUE_NAME} ENGINE")
    await i.response.send_message(embed=emb)


# ───────────── POINT ADJUSTMENTS ─────────────
async def adjust_points(i, club, points, competition, reason, sign):
    if not is_admin(i):
        return await deny(i)
    c = q1("SELECT * FROM clubs WHERE role_id=? AND guild_id=?", (club.id, i.guild.id))
    if not c:
        return await i.response.send_message("That role isn't a registered club. Use /addclub.", ephemeral=True)
    season = get_season(i.guild.id)
    before = club_rating(i.guild.id, c["role_id"])
    ex("""INSERT INTO adjustments(guild_id,role_id,user_id,competition,season,points,reason,created_at)
          VALUES(?,?,?,?,?,?,?,?)""",
       (i.guild.id, c["role_id"], c["president_id"], competition, season, sign * points, reason, int(time.time())))
    total = next((r["pts"] for r in standings(i.guild.id, competition, season) if r["role_id"] == c["role_id"]), 0)
    verb, prep = ("➖ Removed", "from") if sign < 0 else ("➕ Added", "to")
    msg = f"{verb} **{points}** pts {prep} {club.mention} in **{COMPS[competition]['label']}** (Season {season}). New total: **{total}**."
    if reason:
        msg += f"\nReason: {reason}"
    after = club_rating(i.guild.id, c["role_id"])
    if before != after:
        msg += f"\nClub rating: {club.mention} {before} → {after}"
    await i.response.send_message(msg, ephemeral=True)


@tree.command(name="removepoints", description="(Admin) Remove points from a club (penalty / correction)")
@app_commands.describe(club="The club's role", points="How many points to remove", competition="League, UCL or NL (default League)",
                       reason="Optional reason")
@app_commands.choices(competition=COMP_CHOICES)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def removepoints(i: discord.Interaction, club: discord.Role, points: app_commands.Range[int, 1, 1000],
                       competition: str = "league", reason: str = None):
    await adjust_points(i, club, points, competition, reason, -1)


@tree.command(name="addpoints", description="(Admin) Give points back to a club (undo /removepoints)")
@app_commands.describe(club="The club's role", points="How many points to add", competition="League, UCL or NL (default League)",
                       reason="Optional reason")
@app_commands.choices(competition=COMP_CHOICES)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def addpoints(i: discord.Interaction, club: discord.Role, points: app_commands.Range[int, 1, 1000],
                    competition: str = "league", reason: str = None):
    await adjust_points(i, club, points, competition, reason, 1)


# ───────────── ECONOMY COMMANDS ─────────────
@tree.command(name="payclub", description="Pay another club from your club's balance (club president only)")
@app_commands.describe(club="The club you want to pay", amount="How much to send", note="Optional message")
@app_commands.guild_only()
async def payclub(i: discord.Interaction, club: discord.Role, amount: app_commands.Range[int, 1, 1_000_000_000],
                  note: app_commands.Range[str, 1, 100] = None):
    mine = member_club(i.user)
    if not mine:
        return await i.response.send_message("You don't have a club role. Ask an admin.", ephemeral=True)
    if mine["president_id"] != i.user.id:
        return await i.response.send_message("🚫 Only your club president can send payments.", ephemeral=True)
    target = registered_club(i.guild.id, club.id)
    if not target:
        return await i.response.send_message("That role isn't a registered club.", ephemeral=True)
    if target["role_id"] == mine["role_id"]:
        return await i.response.send_message("You can't pay your own club.", ephemeral=True)
    have = balance_of(mine["role_id"])
    if amount > have:
        return await i.response.send_message(f"❌ Not enough funds. Your club has **{money(have)}**.", ephemeral=True)
    transfer(i.guild.id, mine["role_id"], target["role_id"], amount, note)
    msg = f"💸 <@&{mine['role_id']}> paid <@&{target['role_id']}> **{money(amount)}**"
    if note:
        msg += f"\n📝 {note}"
    pres = target["president_id"]
    if pres:
        msg += f"\ncc <@{pres}>"
    mentions = discord.AllowedMentions(roles=False, users=[discord.Object(id=pres)] if pres else False)
    await i.response.send_message(msg, allowed_mentions=mentions)
    await i.followup.send(f"Your club's new balance: **{money(balance_of(mine['role_id']))}**", ephemeral=True)


@tree.command(name="checkbalance", description="Check a club's balance (default: your own club)")
@app_commands.describe(club="Which club (default: your own)")
@app_commands.guild_only()
async def checkbalance(i: discord.Interaction, club: discord.Role = None):
    c = registered_club(i.guild.id, club.id) if club else member_club(i.user)
    if not c:
        return await i.response.send_message(
            "That role isn't a registered club." if club else "You don't have a club role. Pick a club with the `club` option.",
            ephemeral=True)
    recent = q("SELECT * FROM transactions WHERE role_id=? ORDER BY id DESC LIMIT 5", (c["role_id"],))
    emb = discord.Embed(title=f"💰 {c['code']} • Club balance", description=f"**{money(balance_of(c['role_id']))}**",
                        color=0xF1C40F)
    emb.add_field(name="Recent activity", value="\n".join(tx_line(t) for t in recent) or "*No activity yet.*", inline=False)
    emb.set_footer(text=f"{money(CASH_PER_POINT)} earned per point, every matchday • {LEAGUE_NAME} ENGINE")
    await i.response.send_message(embed=emb, ephemeral=True)


@tree.command(name="balances", description="Show every club's balance, richest first")
@app_commands.guild_only()
async def balances_cmd(i: discord.Interaction):
    rows = q("""SELECT c.role_id, COALESCE(SUM(t.amount), 0) bal FROM clubs c
                LEFT JOIN transactions t ON t.role_id = c.role_id
                WHERE c.guild_id=? GROUP BY c.role_id ORDER BY bal DESC, c.code""", (i.guild.id,))
    lines = [f"{rank_icon(n)} <@&{r['role_id']}> — {money(r['bal'])}" for n, r in enumerate(rows, 1)]
    sep = "─" * 20
    text = "\n".join([f"💰 **{LEAGUE_NAME} CLUB BALANCES**", sep, *(lines or ["No clubs yet."]), sep,
                      f"⚽ *{LEAGUE_NAME} ENGINE • {money(CASH_PER_POINT)} per point*"])
    await i.response.send_message(text, allowed_mentions=discord.AllowedMentions.none())


async def adjust_money(i, club, amount, reason, sign):
    if not is_admin(i):
        return await deny(i)
    c = registered_club(i.guild.id, club.id)
    if not c:
        return await i.response.send_message("That role isn't a registered club. Use /addclub.", ephemeral=True)
    add_tx(i.guild.id, c["role_id"], sign * amount, "admin", note=reason)
    verb, prep = ("➖ Removed", "from") if sign < 0 else ("➕ Added", "to")
    msg = f"{verb} **{money(amount)}** {prep} {club.mention}. New balance: **{money(balance_of(c['role_id']))}**."
    if reason:
        msg += f"\nReason: {reason}"
    await i.response.send_message(msg, ephemeral=True)


@tree.command(name="addmoney", description="(Admin) Give a club money")
@app_commands.describe(club="The club's role", amount="How much to add", reason="Optional reason")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def addmoney(i: discord.Interaction, club: discord.Role, amount: app_commands.Range[int, 1, 1_000_000_000],
                   reason: str = None):
    await adjust_money(i, club, amount, reason, 1)


@tree.command(name="removemoney", description="(Admin) Take money from a club (fine / correction)")
@app_commands.describe(club="The club's role", amount="How much to remove", reason="Optional reason")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def removemoney(i: discord.Interaction, club: discord.Role, amount: app_commands.Range[int, 1, 1_000_000_000],
                      reason: str = None):
    await adjust_money(i, club, amount, reason, -1)


# ───────────── TROPHIES ─────────────
@tree.command(name="addtrophy", description="(Admin) Record a trophy for a player (counts for Ballon d'Or and rating)")
@app_commands.describe(player="Who won it", kind="Trophy type (sets default points)", name="Custom trophy name",
                       points="Override Ballon d'Or points", season="Season it was won (default: current)")
@app_commands.choices(kind=TROPHY_CHOICES)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def addtrophy(i: discord.Interaction, player: discord.Member, kind: str = "league", name: str = None,
                    points: app_commands.Range[int, 1, 200] = None, season: app_commands.Range[int, 1, 999] = None):
    if not is_admin(i):
        return await deny(i)
    await i.response.defer(ephemeral=True)
    label, default_pts = TROPHY_PRESETS[kind]
    label, points, season = name or label, points or default_pts, season or get_season(i.guild.id)
    pc = member_club(player)
    rid = pc["role_id"] if pc else None
    before = club_rating(i.guild.id, rid) if rid else None
    tid = ex("INSERT INTO trophies(guild_id,user_id,season,name,points,created_at,role_id) VALUES(?,?,?,?,?,?,?)",
             (i.guild.id, player.id, season, label, points, int(time.time()), rid)).lastrowid
    after = club_rating(i.guild.id, rid) if rid else None
    emb = discord.Embed(title=f"🏆 {label} • Season {season}",
                        description=f"{player.mention} · {pc['code'] if pc else club_code_of(i.guild.id, player.id)}\n**+{points}** Ballon d'Or pts",
                        color=0xF1C40F)
    emb.set_footer(text=f"{LEAGUE_NAME} ENGINE")
    line = await post_to(i, TROPHY_CHANNEL, "Trophy", embed=emb)
    rating_note = f"Club rating: {before} → {after}" if rid else "That player has no club role, so no club rating changed."
    await i.followup.send(f"{line}\nTrophy id `{tid}` (remove it with `/removetrophy`). {rating_note}", ephemeral=True)


@tree.command(name="trophies", description="List recorded trophies (with ids)")
@app_commands.describe(player="Only this player", season="Only this season")
@app_commands.guild_only()
async def trophies_cmd(i: discord.Interaction, player: discord.Member = None, season: app_commands.Range[int, 1, 999] = None):
    sql, args = "SELECT * FROM trophies WHERE guild_id=?", [i.guild.id]
    if player:
        sql, args = sql + " AND user_id=?", args + [player.id]
    if season:
        sql, args = sql + " AND season=?", args + [season]
    rows = q(sql + " ORDER BY season DESC, id DESC LIMIT 25", args)
    text = "\n".join(f"`{r['id']}` S{r['season']} • **{r['name']}** • <@{r['user_id']}> • +{r['points']}" for r in rows)
    await i.response.send_message(text or "No trophies recorded.", ephemeral=True)


@tree.command(name="removetrophy", description="(Admin) Delete a recorded trophy by id (see /trophies)")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def removetrophy(i: discord.Interaction, trophy_id: int):
    if not is_admin(i):
        return await deny(i)
    t = q1("SELECT * FROM trophies WHERE id=? AND guild_id=?", (trophy_id, i.guild.id))
    if not t:
        return await i.response.send_message("No trophy with that id.", ephemeral=True)
    ex("DELETE FROM trophies WHERE id=?", (trophy_id,))
    await i.response.send_message(f"🗑️ Removed **{t['name']}** (S{t['season']}) from <@{t['user_id']}>.", ephemeral=True)


def _cap(lines, limit=1000):
    out, used = [], 0
    for n, ln in enumerate(lines):
        if used + len(ln) + 1 > limit:
            out.append(f"*…and {len(lines) - n} more*")
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


@tree.command(name="trophycabinet", description="View a club's trophy cabinet: season titles and trophies won")
@app_commands.describe(club="Which club's cabinet to view (default: your own)")
@app_commands.guild_only()
async def trophycabinet(i: discord.Interaction, club: discord.Role = None):
    c = registered_club(i.guild.id, club.id) if club else member_club(i.user)
    if not c:
        return await i.response.send_message(
            "That role isn't a registered club." if club else "You don't have a club role. Pick a club with the `club` option.",
            ephemeral=True)
    rid = c["role_id"]
    titles = []
    for h in q("SELECT season, summary FROM season_history WHERE guild_id=? ORDER BY season DESC", (i.guild.id,)):
        try:
            champs = json.loads(h["summary"]).get("champions", {})
        except ValueError:
            continue
        for comp, ch in champs.items():
            if comp in COMPS and ch.get("role_id") == rid:
                titles.append(f"{COMPS[comp]['emoji']} **Season {h['season']}** · {COMPS[comp]['label']} champions · {ch['pts']} pts")
    won = q("""SELECT t.* FROM trophies t WHERE t.guild_id=? AND
               COALESCE(t.role_id, (SELECT c.role_id FROM clubs c WHERE c.guild_id=t.guild_id AND c.president_id=t.user_id LIMIT 1)) = ?
               ORDER BY t.season DESC, t.id DESC""", (i.guild.id, rid))
    emb = discord.Embed(title=f"🏆 {c['code']} • Trophy Cabinet", color=0xF1C40F,
                        description=f"<@&{rid}>\n**{len(titles)}** season titles · **{len(won)}** trophies recorded")
    emb.add_field(name="🏁 Season titles", value=_cap(titles) or "*None yet.*", inline=False)
    emb.add_field(name="🏆 Trophies", value=_cap([f"S{t['season']} · **{t['name']}** · <@{t['user_id']}>" for t in won]) or "*None yet.*",
                  inline=False)
    emb.set_footer(text=f"{LEAGUE_NAME} ENGINE")
    await i.response.send_message(embed=emb)


# ───────────── RATINGS / BALLON D'OR / PLAYER CARD ─────────────
@tree.command(name="ballondor", description="Show the Ballon d'Or top 10")
@app_commands.describe(season="Season (default: current)")
@app_commands.guild_only()
async def ballondor(i: discord.Interaction, season: app_commands.Range[int, 1, 999] = None):
    await i.response.send_message(embed=ballon_embed(i.guild.id, season or get_season(i.guild.id)))


@tree.command(name="ratings", description="Show every club's overall rating (everyone in a club shares it)")
@app_commands.guild_only()
async def ratings_cmd(i: discord.Interaction):
    data = all_club_ratings(i.guild.id)
    if not data:
        return await i.response.send_message("No clubs yet. Register clubs with /addclub.", ephemeral=True)
    rows = sorted(data.items(), key=lambda kv: (kv[1][0], kv[1][1]))
    chunks, cur = [], ""
    for rid, (ovr, code) in rows:
        line = f"<@&{rid}> · **{ovr} OVR** · {code}\n"
        if len(cur) + len(line) > 3900:
            chunks.append(cur)
            cur = ""
        cur += line
    chunks.append(cur)
    embeds = [discord.Embed(description=c, color=0x3498DB) for c in chunks[:10]]
    embeds[0].title = f"{LEAGUE_NAME} ENGINE CLUB RATINGS"
    embeds[0].set_author(name=f"{len(rows)} clubs · Lowest to highest")
    await i.response.send_message(embeds=embeds)


@tree.command(name="setrating", description="(Admin) Set a club's overall rating (to import current ratings)")
@app_commands.describe(ovr="Rating from 75 to 98", club="The club's role", player="Or pick any member of the club")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def setrating(i: discord.Interaction, ovr: app_commands.Range[int, 75, 98],
                    club: discord.Role = None, player: discord.Member = None):
    if not is_admin(i):
        return await deny(i)
    if club:
        c = registered_club(i.guild.id, club.id)
    elif player:
        c = member_club(player)
    else:
        return await i.response.send_message("Pick a `club` (or a `player` who is in one).", ephemeral=True)
    if not c:
        return await i.response.send_message("That isn't a registered club (or that player has no club role).", ephemeral=True)
    base = ovr - rating_gain(club_stats_all(i.guild.id).get(c["role_id"]))
    ex("INSERT OR REPLACE INTO club_ratings VALUES(?,?,?)", (i.guild.id, c["role_id"], base))
    await i.response.send_message(
        f"✅ <@&{c['role_id']}> is now **{club_rating(i.guild.id, c['role_id'])} OVR** (everyone in the club shares it).",
        ephemeral=True)


async def adjust_overall(i, amount, club, player, sign):
    if not is_admin(i):
        return await deny(i)
    if club:
        c = registered_club(i.guild.id, club.id)
    elif player:
        c = member_club(player)
    else:
        return await i.response.send_message("Pick a `club` (or a `player` who is in one).", ephemeral=True)
    if not c:
        return await i.response.send_message("That isn't a registered club (or that player has no club role).", ephemeral=True)
    gid, rid = i.guild.id, c["role_id"]
    old = club_rating(gid, rid)
    new = max(RATING_MIN, min(RATING_MAX, old + sign * amount))
    if new == old:
        return await i.response.send_message(
            f"<@&{rid}> is already at **{old} OVR**, the {'maximum' if sign > 0 else 'minimum'} ({RATING_MAX if sign > 0 else RATING_MIN}).",
            ephemeral=True)
    base = new - rating_gain(club_stats_all(gid).get(rid))
    ex("INSERT OR REPLACE INTO club_ratings VALUES(?,?,?)", (gid, rid, base))
    now = club_rating(gid, rid)
    verb = "➕ Added" if sign > 0 else "➖ Removed"
    clamp = f" (capped at {RATING_MAX if sign > 0 else RATING_MIN})" if new != old + sign * amount else ""
    await i.response.send_message(
        f"{verb} **{amount}** overall {'to' if sign > 0 else 'from'} <@&{rid}>: **{old} → {now} OVR**{clamp}. "
        f"Everyone in the club shares it, and it keeps growing with results from here.", ephemeral=True)


@tree.command(name="addoverall", description="(Admin) Add overall to a club's cards (everyone in the club shares it)")
@app_commands.describe(amount="How many overall points to add", club="The club's role", player="Or pick any member of the club")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def addoverall(i: discord.Interaction, amount: app_commands.Range[int, 1, 23],
                     club: discord.Role = None, player: discord.Member = None):
    await adjust_overall(i, amount, club, player, 1)


@tree.command(name="unaddoverall", description="(Admin) Remove overall from a club's cards (undo /addoverall)")
@app_commands.describe(amount="How many overall points to remove", club="The club's role", player="Or pick any member of the club")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def unaddoverall(i: discord.Interaction, amount: app_commands.Range[int, 1, 23],
                       club: discord.Role = None, player: discord.Member = None):
    await adjust_overall(i, amount, club, player, -1)


@tree.command(name="playercard", description="Show a player's card (everyone in a club shares the club's overall)")
@app_commands.describe(player="Whose card (default: you)")
@app_commands.guild_only()
async def playercard(i: discord.Interaction, player: discord.Member = None):
    player = player or i.user
    await i.response.defer()
    gid, season = i.guild.id, get_season(i.guild.id)
    club = member_club(player)
    if club:
        ovr, code = club_rating(gid, club["role_id"]), club["code"]
        mine = club_stats_all(gid, season).get(club["role_id"], {})
        career = club_stats_all(gid).get(club["role_id"], {})
    else:
        ovr, code, mine, career = RATING_MIN, club_code_of(gid, player.id), {}, {}
    rank = next((n for n, r in enumerate(ballon_rows(gid, season), 1) if r["uid"] == player.id), None)
    file, _ = await make_card_file(
        i.guild, player.id, code, ovr,
        subtitle=f"Ballon d'Or #{rank}" if rank else f"{LEAGUE_NAME} Season {season}",
        stats=[("Points", mine.get("league", 0) + mine.get("tourn", 0)), ("Spot-ons", mine.get("so", 0)),
               ("Trophies", career.get("trophies", 0))])
    emb = discord.Embed(color=0x3498DB)
    emb.set_image(url="attachment://card.png")
    await i.followup.send(embed=emb, file=file)


# ───────────── BACKUPS (so nothing is ever lost on a restart) ─────────────
# Many hosts wipe local files whenever the bot restarts or is redeployed. So the bot keeps copies of its
# database in a private Discord channel (within ~20 seconds of any change, and once more on shutdown) and
# restores the latest copy by itself if it wakes up empty - or with data older than the newest backup.
STALE_AFTER = 120   # seconds the newest backup may be ahead of the local database before the local copy counts as outdated
_last_backup_changes = None
_warned_no_channel = False
_backup_failures = 0

def db_is_empty():
    r = q1("SELECT (SELECT COUNT(*) FROM clubs) + (SELECT COUNT(*) FROM matchdays) + (SELECT COUNT(*) FROM settings) n")
    return r["n"] == 0

def touch_saved(ts=None):
    ex("INSERT OR REPLACE INTO meta VALUES('saved_at', ?)", (str(ts if ts is not None else time.time()),))

def local_saved_at():
    r = q1("SELECT value FROM meta WHERE key='saved_at'")
    try:
        return float(r["value"]) if r else 0.0
    except ValueError:
        return 0.0

def snapshot_bytes():
    tmp = DB_PATH + ".snapshot"
    dest = sqlite3.connect(tmp)
    try:
        con.backup(dest)
    finally:
        dest.close()
    try:
        with open(tmp, "rb") as f:
            return f.read()
    finally:
        os.remove(tmp)

def restore_from_bytes(data, when=None):
    tmp = DB_PATH + ".restore"
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        src = sqlite3.connect(tmp)
        try:
            if not src.execute("SELECT 1 FROM sqlite_master WHERE name='clubs'").fetchone():
                raise ValueError("that file isn't a bot backup")
            src.backup(con)
        finally:
            src.close()
    finally:
        os.remove(tmp)
    init_db()   # bring an older backup up to the current layout
    if when is not None:
        touch_saved(when.timestamp())

async def alert_owner(text):
    """DM the bot's owner - used when backups stop working, so it never fails silently."""
    try:
        app = await bot.application_info()
        await app.owner.send(text)
    except Exception as e:
        log.warning("Could not DM the bot owner (%s): %s", e, text)

async def push_backup(guild, reason="auto"):
    """Upload a copy of the database. Returns (file_name, error)."""
    global _last_backup_changes
    ch = find_channel(guild, BACKUP_CHANNEL)
    if not ch:
        return None, (f"I can't find a channel called `{BACKUP_CHANNEL}`. Create a private one and give me View Channel, "
                      f"Send Messages, Attach Files and Read Message History.")
    touch_saved()
    mark = con.total_changes
    data = snapshot_bytes()
    name = f"bot-backup-{datetime.now(TZ):%Y%m%d-%H%M%S}.db"
    n = q1("SELECT COUNT(*) n FROM clubs")["n"]
    try:
        await ch.send(content=f"💾 {LEAGUE_NAME} ENGINE backup · {reason} · {n} clubs · {len(data) // 1024 + 1} KB",
                      file=discord.File(io.BytesIO(data), filename=name))
    except discord.HTTPException as e:
        return None, f"Discord refused the upload (error {e.status}). Check my permissions in {ch.mention}."
    _last_backup_changes = mark
    try:   # keep only the newest few
        mine = [m async for m in ch.history(limit=100)
                if m.author.id == bot.user.id and any(a.filename.startswith("bot-backup-") for a in m.attachments)]
        for m in mine[BACKUP_KEEP:]:
            await m.delete()
    except discord.HTTPException:
        pass
    return name, None

async def fetch_latest_backup(guild):
    """(bytes, when) of the newest backup in the backup channel, or None."""
    ch = find_channel(guild, BACKUP_CHANNEL)
    if not ch:
        return None
    async for m in ch.history(limit=100):
        if m.author.id == bot.user.id:
            for a in m.attachments:
                if a.filename.startswith("bot-backup-") and a.filename.endswith(".db"):
                    return await a.read(), m.created_at
    return None

def backup_guild():
    guilds = sorted(bot.guilds, key=lambda g: str(g.id) != GUILD_ID)   # the configured server first
    return next((g for g in guilds if find_channel(g, BACKUP_CHANNEL)), None)

async def auto_restore():
    """On startup: restore the newest backup if the database is empty OR older than that backup."""
    empty = db_is_empty()
    for g in sorted(bot.guilds, key=lambda g: str(g.id) != GUILD_ID):
        try:
            found = await fetch_latest_backup(g)
        except discord.HTTPException as e:
            log.warning("Could not read backups in %s: %s", g, e)
            continue
        if not found:
            continue
        data, when = found
        if not empty and when.timestamp() - local_saved_at() <= STALE_AFTER:
            return   # local data is at least as new as the backup: keep it
        why = "empty" if empty else "older than my latest backup"
        try:
            restore_from_bytes(data, when)
        except Exception:
            log.exception("Backup restore failed")
            continue
        log.warning("Database was %s - restored the backup from %s", why, when)
        try:
            await find_channel(g, BACKUP_CHANNEL).send(
                f"♻️ My database was {why} after a restart, so I restored the latest backup (from <t:{int(when.timestamp())}:F>).")
        except discord.HTTPException:
            pass
        return
    if empty:
        log.warning("Database is empty and no backup was found (create a `%s` channel so I can keep backups).", BACKUP_CHANNEL)

@tasks.loop(seconds=20)
async def backup_loop():
    """Back up within ~20 seconds of any change. Never backs up an empty database over a good one."""
    global _warned_no_channel, _backup_failures
    if con.total_changes == _last_backup_changes or db_is_empty():
        return
    g = backup_guild()
    if not g:
        if not _warned_no_channel:
            _warned_no_channel = True
            log.warning("No `%s` channel found - backups are OFF until you create it.", BACKUP_CHANNEL)
            await alert_owner(f"⚠️ **{LEAGUE_NAME} bot:** backups are OFF - I can't find a `{BACKUP_CHANNEL}` channel.")
        return
    try:
        name, err = await push_backup(g)
    except Exception as e:
        name, err = None, repr(e)
    if name:
        _backup_failures = 0
    else:
        _backup_failures += 1
        log.warning("Backup failed: %s", err)
        if _backup_failures == 3:
            await alert_owner(f"⚠️ **{LEAGUE_NAME} bot:** my last 3 backups failed - {err}")

@backup_loop.before_loop
async def _wait_backup():
    await bot.wait_until_ready()


@tree.command(name="backupnow", description="(Admin) Save a database backup to the backup channel right now")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def backupnow(i: discord.Interaction):
    if not is_admin(i):
        return await deny(i)
    await i.response.defer(ephemeral=True)
    name, err = await push_backup(i.guild, "manual")
    await i.followup.send(f"✅ Backup saved as `{name}` in #{BACKUP_CHANNEL}." if name else f"❌ {err}", ephemeral=True)


@tree.command(name="restorebackup", description="(Admin) Replace ALL data with the latest backup from the backup channel")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def restorebackup(i: discord.Interaction):
    if not is_admin(i):
        return await deny(i)

    async def go(ci: discord.Interaction):
        await ci.response.edit_message(content="⏳ Restoring…", view=None)
        try:
            found = await fetch_latest_backup(ci.guild)
            if not found:
                return await ci.edit_original_response(content=f"❌ No backup found in #{BACKUP_CHANNEL}.")
            data, when = found
            restore_from_bytes(data, when)
        except Exception:
            log.exception("restorebackup failed")
            return await ci.edit_original_response(content="❌ Restore failed. Check the bot log.")
        await ci.edit_original_response(content=f"♻️ Restored the backup from <t:{int(when.timestamp())}:F>.")

    await i.response.send_message(
        f"Replace **everything** (clubs, points, balances, ratings) with the latest backup from #{BACKUP_CHANNEL}? "
        f"Anything newer than that backup will be lost.", view=ConfirmView(i.user.id, go), ephemeral=True)


# ───────────── AUTO-POST PREDICTIONS AT DEADLINE ─────────────
@tasks.loop(seconds=30)
async def reveal_loop():
    rows = q("""SELECT m.*, d.guild_id, d.competition, d.number FROM matches m
                JOIN matchdays d ON d.id=m.matchday_id
                WHERE m.revealed=0 AND d.status!='cancelled' AND m.kickoff - ? <= ?""",
             (DEADLINE_MIN * 60, int(time.time())))
    for m in rows:
        ex("UPDATE matches SET revealed=1 WHERE id=?", (m["id"],))
        guild = bot.get_guild(m["guild_id"])
        ch = find_channel(guild, PREDICTIONS_CHANNEL) if guild else None
        if not ch:
            log.warning("Predictions channel not found")
            continue
        preds = {p["role_id"]: p for p in q("SELECT * FROM predictions WHERE match_id=?", (m["id"],))}
        clubs = q("SELECT * FROM clubs WHERE guild_id=? ORDER BY code", (m["guild_id"],))
        info = COMPS[m["competition"]]
        lines = [f"<@&{c['role_id']}> — {fmt_pred(preds[c['role_id']])}" for c in clubs if c["role_id"] in preds]
        missing = [f"<@&{c['role_id']}>" for c in clubs if c["role_id"] not in preds]
        desc = "\n".join(lines) or "*Nobody locked in.*"
        if missing:
            desc += "\n\n🚫 **No prediction:** " + " ".join(missing)
        emb = discord.Embed(title=f"🔒 {m['home']} vs {m['away']}", description=desc[:4096], color=info["color"])
        emb.set_author(name=f"{info['label']} • Matchday {m['number']} • predictions locked")
        emb.add_field(name="Kickoff", value=f"<t:{m['kickoff']}:F>\n🇵🇱 {pl_time(m['kickoff'])} (Poland)")
        await ch.send(embed=emb)

@reveal_loop.before_loop
async def _wait():
    await bot.wait_until_ready()

# ───────────── NEW FEATURES (paste above the __main__ block) ─────────────
"""Add-on features for bot.py: trophies in the Ballon d'Or, stats, leaders, Team of the Week, brackets."""
import io, json, logging, random, time
from collections import Counter
from datetime import datetime

import discord
from discord import app_commands
from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger("predbot")
B = None  # the running bot.py module


# ───────────── STATS ─────────────
def pct(a, b):
    return round(100 * a / b) if b else None

def show(v, suffix="%"):
    return "--" if v is None else f"{v}{suffix}"

def finished_picks(guild_id, season=None):
    """One dict per locked-in prediction on a finished match."""
    sql = """SELECT p.*, m.home_goals hg, m.away_goals ag, m.kickoff, m.id mid, d.id md
             FROM predictions p JOIN matches m ON m.id=p.match_id JOIN matchdays d ON d.id=m.matchday_id
             WHERE d.guild_id=? AND d.status='done' AND m.home_goals IS NOT NULL"""
    args = [guild_id]
    if season is not None:
        sql, args = sql + " AND d.season=?", args + [season]
    rows = [dict(r) for r in B.q(sql, args)]
    picks = {}   # what each club backed, per match
    for r in rows:
        r["pick"] = B.outcome(r["p1h"], r["p1a"])
        picks.setdefault(r["mid"], Counter())[r["pick"]] += 1
    last = {}    # latest kickoff of each matchday (used for Clutch)
    for r in B.q("SELECT matchday_id md, MAX(kickoff) k FROM matches GROUP BY matchday_id"):
        last[r["md"]] = r["k"]
    for r in rows:
        actual = (r["hg"], r["ag"])
        r["points"], r["so"] = B.score_match((r["p1h"], r["p1a"]), (r["p2h"], r["p2a"]), actual)
        r["correct"] = r["pick"] == B.outcome(*actual)
        others = picks[r["mid"]]
        # bold = fewer than half of the clubs backed this outcome (needs 3+ clubs)
        r["bold"] = others[r["pick"]] * 2 < sum(others.values()) if sum(others.values()) >= 3 else None
        r["clutch"] = r["kickoff"] == last[r["md"]]
    return rows

def matchday_history(guild_id, role_id, season=None):
    """[(points, matches_in_matchday, label)] oldest first."""
    sql = """SELECT ms.points, d.number, d.competition,
                    (SELECT COUNT(*) FROM matches m WHERE m.matchday_id=d.id) n
             FROM matchday_scores ms JOIN matchdays d ON d.id=ms.matchday_id
             WHERE d.guild_id=? AND ms.role_id=? AND d.status='done'"""
    args = [guild_id, role_id]
    if season is not None:
        sql, args = sql + " AND d.season=?", args + [season]
    return [(r["points"], r["n"], f"{B.COMPS[r['competition']]['label']} MD{r['number']}")
            for r in B.q(sql + " ORDER BY d.id", args)]

def form_change(hist):
    """Average of the last 3 matchdays minus the average before them (None if not enough data)."""
    if len(hist) < 4:
        return None
    recent, earlier = [h[0] for h in hist[-3:]], [h[0] for h in hist[:-3]]
    return sum(recent) / len(recent) - sum(earlier) / len(earlier)

def club_card_stats(guild_id, role_id, season=None, rows=None):
    rows = finished_picks(guild_id, season) if rows is None else rows
    mine = [r for r in rows if r["role_id"] == role_id]
    hist = matchday_history(guild_id, role_id, season)
    bold = [r for r in mine if r["bold"] is not None]
    clutch = [r for r in mine if r["clutch"]]
    recent = hist[-3:]
    return {
        "ACC": pct(sum(r["correct"] for r in mine), len(mine)),
        "BLD": pct(sum(r["bold"] for r in bold), len(bold)),
        "CON": pct(sum(h[0] > 0 for h in hist), len(hist)),
        "SPT": pct(sum(r["so"] for r in mine), len(mine)),
        "CLT": pct(sum(r["correct"] for r in clutch), len(clutch)),
        "FRM": pct(sum(h[0] for h in recent), B.PTS_SPOT_ON * sum(h[1] for h in recent)),
    }


# ───────────── BALLON D'OR (trophies count) ─────────────
def ballon_rows(guild_id, season):
    """Points = trophy points + spot-ons. Ties go to whoever has MORE trophies."""
    rows = [{"uid": uid, "pts": s["trophy"] + s["so"], "trophy": s["trophy"], "so": s["so"], "n": s["trophies"]}
            for uid, s in B.player_stats(guild_id, season).items() if s["trophy"] + s["so"] > 0]
    return sorted(rows, key=lambda r: (-r["pts"], -r["n"], -r["so"], r["uid"]))

def ballon_embed(guild_id, season, final=False):
    names = {}
    for t in B.q("SELECT user_id, name FROM trophies WHERE guild_id=? AND season=?", (guild_id, season)):
        names.setdefault(t["user_id"], Counter())[t["name"]] += 1
    lines = []
    for n, r in enumerate(ballon_rows(guild_id, season)[:10], 1):
        won = ", ".join(f"{k} x{v}" if v > 1 else k for k, v in names.get(r["uid"], {}).items())
        lines.append(f"**{n}.** <@{r['uid']}> — **{r['pts']} pts** · 🏆 {r['n']} won · 🎯 {r['so']} spot-ons"
                     + (f"\n└ {won}" if won else ""))
    return discord.Embed(
        title=f"🏆 {B.LEAGUE_NAME} Season {season} — Ballon d'Or {'FINAL ' if final else ''}Top 10",
        description=("Trophy points + 1 per spot-on. Level on points: more trophies wins.\n\n"
                     + ("\n".join(lines) or "*No points yet.*"))[:4096],
        color=0xF1C40F)

def award_trophy(guild_id, role_id, season, name, points):
    """Give a trophy to a club's president, once. Returns True if it was added."""
    club = B.registered_club(guild_id, role_id)
    if not club or not club["president_id"]:
        return False
    if B.q1("SELECT 1 FROM trophies WHERE guild_id=? AND season=? AND name=? AND role_id=?",
            (guild_id, season, name, role_id)):
        return False
    B.ex("INSERT INTO trophies(guild_id,user_id,season,name,points,created_at,role_id) VALUES(?,?,?,?,?,?,?)",
         (guild_id, club["president_id"], season, name, points, int(time.time()), role_id))
    return True


# ───────────── TEAM OF THE WEEK ─────────────
async def post_totw(i, comp, md):
    players = {}
    for r in finished_picks(i.guild.id):
        if r["md"] != md["id"]:
            continue
        p = players.setdefault(r["user_id"], {"pts": 0, "so": 0, "role_id": r["role_id"]})
        p["pts"] += r["points"]
        p["so"] += r["so"]
    top = sorted((x for x in players.items() if x[1]["pts"] > 0),
                 key=lambda x: (-x[1]["pts"], -x[1]["so"], x[0]))[:5]
    if not top:
        return None
    ratings = B.all_club_ratings(i.guild.id)
    images, lines = [], []
    for n, (uid, p) in enumerate(top, 1):
        ovr, code = ratings.get(p["role_id"], (B.RATING_MIN, "—"))
        file, _ = await B.make_card_file(i.guild, uid, code, ovr)
        images.append(Image.open(file.fp).convert("RGBA"))
        lines.append(f"**{n}.** <@{uid}> · {code} · **{p['pts']} pts** · {p['so']} SO")
    h = 500
    images = [im.resize((round(im.width * h / im.height), h)) for im in images]
    sheet = Image.new("RGBA", (sum(im.width for im in images) + 20 * (len(images) + 1), h + 40), (24, 26, 32, 255))
    x = 20
    for im in images:
        sheet.alpha_composite(im, (x, 20))
        x += im.width + 20
    buf = io.BytesIO()
    sheet.save(buf, "PNG")
    buf.seek(0)
    emb = discord.Embed(title=f"⭐ TEAM OF THE WEEK • {B.COMPS[comp]['label']} MD{md['number']}",
                        description="\n".join(lines), color=B.COMPS[comp]["color"])
    emb.set_image(url="attachment://totw.png")
    return await B.post_to(i, B.MOTM_CHANNEL, "Team of the Week", embed=emb,
                           file=discord.File(buf, filename="totw.png"))


# ───────────── BRACKETS ─────────────
def build_rounds(teams):
    """rounds[r][m] = [team_a, team_b, winner]. Byes go to some round 1 matches."""
    size = 2
    while size < len(teams):
        size *= 2
    teams = teams[:]
    random.shuffle(teams)
    byes = size - len(teams)
    first = []
    for m in range(size // 2):
        a = teams.pop()
        b = None if m < byes else teams.pop()
        first.append([a, b, a if b is None else None])
    rounds = [first]
    while len(rounds[-1]) > 1:
        rounds.append([[None, None, None] for _ in range(len(rounds[-1]) // 2)])
    for m in range(byes):
        advance(rounds, 0, m, first[m][0])
    return rounds

def advance(rounds, r, m, team):
    rounds[r][m][2] = team
    if r + 1 < len(rounds):
        rounds[r + 1][m // 2][m % 2] = team

def font(size):
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default(size)

def clean(text):
    """Drop emojis and symbols the font can't draw."""
    return "".join(c for c in text if ord(c) < 0x2000).strip()[:18] or "Team"

def draw_bracket(title, rounds, names):
    bw, bh, gap, slot = 230, 36, 60, 92
    width = 40 + (len(rounds) + 1) * (bw + gap)
    height = max(100 + len(rounds[0]) * slot * 1, 260)
    img = Image.new("RGB", (width, height), (16, 20, 34))
    d = ImageDraw.Draw(img)
    d.text((30, 22), clean(title).upper(), font=font(30), fill=(245, 208, 90))
    span = height - 90
    centre = lambda r, m: 80 + span * (m + 0.5) / len(rounds[r])

    def box(x, y, team, won):
        d.rounded_rectangle([x, y, x + bw, y + bh], 8, fill=(245, 208, 90) if won else (36, 44, 68))
        label = names.get(str(team), "Team") if team else ("BYE" if team == 0 else "TBD")
        d.text((x + 12, y + bh / 2), clean(label), font=font(17), anchor="lm",
               fill=(20, 20, 20) if won else (235, 238, 245))

    for r, matches in enumerate(rounds):
        x = 30 + r * (bw + gap)
        for m, (a, b, w) in enumerate(matches):
            y = centre(r, m)
            box(x, y - bh - 3, a, w is not None and w == a)
            box(x, y + 3, 0 if (r == 0 and b is None) else b, w is not None and w == b)
            nx = x + bw + gap
            ny = centre(r + 1, m // 2) + (-bh / 2 - 3 if m % 2 == 0 else bh / 2 + 3) if r + 1 < len(rounds) else y
            d.line([(x + bw, y), (x + bw + gap / 2, y), (x + bw + gap / 2, ny), (nx, ny)], fill=(110, 122, 160), width=2)
    champ = rounds[-1][0][2]
    x = 30 + len(rounds) * (bw + gap)
    y = centre(len(rounds) - 1, 0)
    d.text((x + bw / 2, y - 38), "CHAMPION", font=font(18), anchor="mm", fill=(245, 208, 90))
    box(x, y - bh / 2, champ, champ is not None)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf

def get_bracket(guild_id, name):
    return B.q1("SELECT * FROM brackets WHERE guild_id=? AND name=? COLLATE NOCASE", (guild_id, name))

def bracket_message(guild, name, rounds, points):
    ids = {t for rnd in rounds for m in rnd for t in m[:2] if t}
    names = {str(t): (guild.get_role(t).name if guild.get_role(t) else "Unknown") for t in ids}
    emb = discord.Embed(title=f"🏆 {name}", color=0xF1C40F)
    emb.set_image(url="attachment://bracket.png")
    emb.set_footer(text=f"Winner gets {points} Ballon d'Or pts")
    return emb, discord.File(draw_bracket(name, rounds, names), filename="bracket.png")


class TeamPicker(discord.ui.View):
    def __init__(self, user_id, name, points):
        super().__init__(timeout=180)
        self.user_id, self.name, self.points = user_id, name, points

    async def interaction_check(self, i):
        return i.user.id == self.user_id

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="Pick the team roles", min_values=2, max_values=25)
    async def pick(self, i: discord.Interaction, select: discord.ui.RoleSelect):
        bad = [r.mention for r in select.values if not B.registered_club(i.guild.id, r.id)]
        if bad:
            return await i.response.send_message("Not registered clubs: " + " ".join(bad), ephemeral=True)
        if get_bracket(i.guild.id, self.name):
            return await i.response.send_message("A bracket with that name already exists.", ephemeral=True)
        self.stop()
        rounds = build_rounds([r.id for r in select.values])
        B.ex("INSERT INTO brackets(guild_id,name,points,rounds) VALUES(?,?,?,?)",
             (i.guild.id, self.name, self.points, json.dumps(rounds)))
        await i.response.edit_message(content="✅ Teams drawn.", view=None)
        emb, file = bracket_message(i.guild, self.name, rounds, self.points)
        await i.channel.send(embed=emb, file=file)


async def bracket_names(i: discord.Interaction, current: str):
    rows = B.q("SELECT name FROM brackets WHERE guild_id=?", (i.guild.id,))
    return [app_commands.Choice(name=r["name"], value=r["name"])
            for r in rows if current.lower() in r["name"].lower()][:25]


def register(tree):
    admin = app_commands.default_permissions(manage_guild=True)

    @tree.command(name="createbracket", description="(Admin) Create a randomised knockout bracket")
    @app_commands.describe(name="Tournament name", points="Ballon d'Or points for the winner")
    @app_commands.guild_only()
    @admin
    async def createbracket(i: discord.Interaction, name: app_commands.Range[str, 1, 40],
                            points: app_commands.Range[int, 1, 200] = 10):
        if not B.is_admin(i):
            return await B.deny(i)
        if get_bracket(i.guild.id, name):
            return await i.response.send_message("A bracket with that name already exists.", ephemeral=True)
        await i.response.send_message("Choose the teams:", view=TeamPicker(i.user.id, name, points), ephemeral=True)

    @tree.command(name="bracketwinner", description="(Admin) Set who won a bracket match")
    @app_commands.autocomplete(name=bracket_names)
    @app_commands.guild_only()
    @admin
    async def bracketwinner(i: discord.Interaction, name: str, winner: discord.Role):
        if not B.is_admin(i):
            return await B.deny(i)
        b = get_bracket(i.guild.id, name)
        if not b:
            return await i.response.send_message("No bracket with that name.", ephemeral=True)
        rounds = json.loads(b["rounds"])
        spot = next(((r, m) for r, rnd in enumerate(rounds) for m, x in enumerate(rnd)
                     if x[2] is None and x[0] and x[1] and winner.id in x[:2]), None)
        if not spot:
            return await i.response.send_message("That team has no match waiting for a result.", ephemeral=True)
        advance(rounds, *spot, winner.id)
        B.ex("UPDATE brackets SET rounds=? WHERE id=?", (json.dumps(rounds), b["id"]))
        note = None
        if rounds[-1][0][2]:
            added = award_trophy(i.guild.id, winner.id, B.get_season(i.guild.id), b["name"], b["points"])
            note = f"🏆 {winner.mention} wins **{b['name']}**!" + (" Trophy recorded." if added else "")
        emb, file = bracket_message(i.guild, b["name"], rounds, b["points"])
        await i.response.send_message(content=note, embed=emb, file=file)

    @tree.command(name="bracket", description="Show a bracket")
    @app_commands.autocomplete(name=bracket_names)
    @app_commands.guild_only()
    async def bracket(i: discord.Interaction, name: str):
        b = get_bracket(i.guild.id, name)
        if not b:
            return await i.response.send_message("No bracket with that name.", ephemeral=True)
        emb, file = bracket_message(i.guild, b["name"], json.loads(b["rounds"]), b["points"])
        await i.response.send_message(embed=emb, file=file)

    @tree.command(name="deletebracket", description="(Admin) Delete a bracket")
    @app_commands.autocomplete(name=bracket_names)
    @app_commands.guild_only()
    @admin
    async def deletebracket(i: discord.Interaction, name: str):
        if not B.is_admin(i):
            return await B.deny(i)
        cur = B.ex("DELETE FROM brackets WHERE guild_id=? AND name=? COLLATE NOCASE", (i.guild.id, name))
        await i.response.send_message("🗑️ Deleted." if cur.rowcount else "No bracket with that name.", ephemeral=True)

    @tree.command(name="stats", description="A club's prediction stats (default: your own)")
    @app_commands.guild_only()
    async def stats(i: discord.Interaction, club: discord.Role = None):
        c = B.registered_club(i.guild.id, club.id) if club else B.member_club(i.user)
        if not c:
            return await i.response.send_message("Pick a registered club.", ephemeral=True)
        gid, rid = i.guild.id, c["role_id"]
        s = club_card_stats(gid, rid)
        hist = matchday_history(gid, rid)
        run = best_run = 0
        for h in hist:
            run = run + 1 if h[0] > 0 else 0
            best_run = max(best_run, run)
        change = form_change(hist)
        arrow = "" if change is None else (" ▲" if change > 0 else " ▼" if change < 0 else "")
        emb = discord.Embed(title=f"📊 {c['code']} stats{arrow}", description=f"<@&{rid}>", color=0x3498DB)
        for label, key in (("Accuracy", "ACC"), ("Spot-on rate", "SPT"), ("Boldness", "BLD"),
                           ("Consistency", "CON"), ("Clutch", "CLT"), ("Form", "FRM")):
            v = s[key]
            bar = "▱" * 10 if v is None else "▰" * round(v / 10) + "▱" * (10 - round(v / 10))
            emb.add_field(name=label, value=f"{bar} {show(v)}")
        if hist:
            best = max(hist, key=lambda h: h[0])
            emb.add_field(name="Best matchday", value=f"{best[0]} pts · {best[2]}")
            emb.add_field(name="Longest scoring run", value=f"{best_run} matchdays")
        if len(hist) > 1:
            prev, cur = max(zip(hist, hist[1:]), key=lambda p: abs(p[1][0] - p[0][0]))
            emb.add_field(name="Biggest swing", value=f"{cur[0] - prev[0]:+} pts · {cur[2]}")
        await i.response.send_message(embed=emb)

    @tree.command(name="leaders", description="Top predictors, most accurate, boldest and most improved")
    @app_commands.guild_only()
    async def leaders(i: discord.Interaction):
        gid = i.guild.id
        rows = finished_picks(gid, B.get_season(gid))
        start = datetime.now(B.TZ).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        month = [r for r in rows if r["kickoff"] >= start]
        points, correct, total, bold, seen = Counter(), Counter(), Counter(), Counter(), Counter()
        for r in month:
            points[r["user_id"]] += r["points"]
        for r in rows:
            total[r["role_id"]] += 1
            correct[r["role_id"]] += r["correct"]
            if r["bold"] is not None:
                seen[r["role_id"]] += 1
                bold[r["role_id"]] += r["bold"]
        acc = {k: pct(correct[k], n) for k, n in total.items() if n >= 3}
        bld = {k: pct(bold[k], n) for k, n in seen.items() if n >= 3}
        imp = {c["role_id"]: form_change(matchday_history(gid, c["role_id"], B.get_season(gid)))
               for c in B.q("SELECT role_id FROM clubs WHERE guild_id=?", (gid,))}
        imp = {k: round(v, 1) for k, v in imp.items() if v is not None and v > 0}

        def top(data, mention, fmt):
            best = sorted(data.items(), key=lambda kv: -kv[1])[:3]
            return "\n".join(f"**{n}.** <{mention}{k}> — {fmt.format(v)}" for n, (k, v) in enumerate(best, 1)) or "*Not enough data yet.*"

        emb = discord.Embed(title=f"📈 {B.LEAGUE_NAME} LEADERS", color=0x2ECC71)
        emb.add_field(name="Top predictors this month", value=top(points, "@", "{} pts"), inline=False)
        emb.add_field(name="Most accurate (season)", value=top(acc, "@&", "{}%"), inline=False)
        emb.add_field(name="Boldest (season)", value=top(bld, "@&", "{}%"), inline=False)
        emb.add_field(name="Most improved", value=top(imp, "@&", "+{} pts per matchday"), inline=False)
        await i.response.send_message(embed=emb)


def setup(bot_module):
    global B
    B = bot_module

    old_init = B.init_db
    def init_db():
        old_init()
        B.con.execute("""CREATE TABLE IF NOT EXISTS brackets(
            id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, name TEXT NOT NULL,
            points INTEGER NOT NULL, rounds TEXT NOT NULL)""")
        B.con.commit()
    B.init_db = init_db
    init_db()

    B.ballon_rows, B.ballon_embed = ballon_rows, ballon_embed

    old_finish = B.finish_season
    async def finish_season(i, season):
        # league / UCL / NL champions get their trophy automatically, before the Ballon d'Or is posted
        for comp in B.COMPS:
            if B.q1("SELECT 1 FROM matchdays WHERE guild_id=? AND competition=? AND season=? AND status='done'",
                    (i.guild.id, comp, season)):
                table = B.standings(i.guild.id, comp, season)
                if table:
                    name, points = B.TROPHY_PRESETS[comp]
                    award_trophy(i.guild.id, table[0]["role_id"], season, name, points)
        return await old_finish(i, season)
    B.finish_season = finish_season

    old_motm = B.post_motm
    async def post_motm(i, comp, md, *args):
        note = await old_motm(i, comp, md, *args)
        try:
            extra = await post_totw(i, comp, md)
        except Exception:
            log.exception("Team of the Week failed")
            extra = "❌ Team of the Week failed (see bot log)"
        return "\n".join(x for x in (note, extra) if x)
    B.post_motm = post_motm

    register(B.tree)


import sys
setup(sys.modules[__name__])
import club_extras
club_extras.setup(sys.modules[__name__])
import h2h_league
h2h_league.setup(sys.modules[__name__])
import website
website.setup(sys.modules[__name__])
import apl_extras
apl_extras.setup(sys.modules[__name__])
if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Set DISCORD_TOKEN in your .env file first.")
    bot.run(TOKEN)
