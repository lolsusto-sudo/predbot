import logging, os, re, sqlite3, time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID", "").strip()
TZ = ZoneInfo(os.getenv("TIMEZONE", "UTC"))
DB_PATH = os.getenv("DB_PATH", "data/bot.db")
LEAGUE_NAME = os.getenv("LEAGUE_NAME", "APL")
DEADLINE_MIN = int(os.getenv("DEADLINE_MINUTES", "60"))

PTS_OUTCOME, PTS_DRAW, PTS_SPOT_ON = 2, 3, 5

COMPS = {
    "league": {"label": "League", "title": f"{LEAGUE_NAME} DIVISION 1", "emoji": "⚽", "color": 0x2ECC71, "cmd": "/lockin"},
    "ucl": {"label": "Champions League", "title": f"{LEAGUE_NAME} CHAMPIONS LEAGUE", "emoji": "🌟", "color": 0x3498DB, "cmd": "/lockin-ucl"},
    "nl": {"label": "Nations League", "title": f"{LEAGUE_NAME} NATIONS LEAGUE", "emoji": "🌍", "color": 0xE67E22, "cmd": "/lockin-nl"},
}
COMP_CHOICES = [app_commands.Choice(name=v["label"], value=k) for k, v in COMPS.items()]

PREDICTIONS_CHANNEL = os.getenv("PREDICTIONS_CHANNEL", "club predictions")
LEAGUE_CHANNEL = os.getenv("LEAGUE_CHANNEL", "APL league")
RESULT_CHANNELS = {"league": LEAGUE_CHANNEL, "ucl": LEAGUE_CHANNEL, "nl": LEAGUE_CHANNEL}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("predbot")

# ───────────── DATABASE ─────────────
os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
con = sqlite3.connect(DB_PATH)
con.row_factory = sqlite3.Row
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
""")
try:
    con.execute("ALTER TABLE clubs ADD COLUMN president_id INTEGER")
except sqlite3.OperationalError:
    pass
con.commit()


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

def deadline_of(m):
    return m["kickoff"] - DEADLINE_MIN * 60

def is_admin(i):
    return bool(i.guild) and i.user.guild_permissions.manage_guild

async def deny(i):
    await i.response.send_message("⛔ Admins only.", ephemeral=True)

def parse_kickoff(text):
    s = re.sub(r"\s+", " ", text.strip().upper())
    now = datetime.now(TZ)
    for fmt in ("%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
        try:
            return int(datetime.strptime(s, fmt).replace(tzinfo=TZ).timestamp())
        except ValueError:
            pass
    for fmt in ("%H:%M", "%I:%M%p", "%I:%M %p", "%I%p", "%I %p"):
        try:
            t = datetime.strptime(s, fmt)
        except ValueError:
            continue
        dt = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        if dt < now:
            dt += timedelta(days=1)
        return int(dt.timestamp())
    return None

def score_match(p1, p2, actual):
    if actual in (p1, p2):
        return PTS_SPOT_ON, 1
    if outcome(*p1) == outcome(*actual):
        return (PTS_DRAW if outcome(*actual) == "D" else PTS_OUTCOME), 0
    return 0, 0

def standings(guild_id, comp, season):
    return q("""
        SELECT c.role_id, c.code, COALESCE(SUM(s.points),0) AS pts, COALESCE(SUM(s.so),0) AS so
        FROM clubs c
        LEFT JOIN (SELECT ms.role_id, ms.points, ms.so FROM matchday_scores ms
                   JOIN matchdays d ON d.id = ms.matchday_id
                   WHERE d.guild_id=? AND d.competition=? AND d.season=?) s ON s.role_id = c.role_id
        WHERE c.guild_id=?
        GROUP BY c.role_id ORDER BY pts DESC, so DESC, c.code
    """, (guild_id, comp, season, guild_id))

def fmt_pred(r):
    return f"`{r['p1h']}-{r['p1a']}` • `{r['p2h']}-{r['p2a']}`"


# ───────────── BOT ─────────────
class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        if GUILD_ID:
            g = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=g)
            await self.tree.sync(guild=g)
        else:
            await self.tree.sync()
        reveal_loop.start()

    async def on_ready(self):
        log.info("Logged in as %s", self.user)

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


# ───────────── LOCK IN (president only) ─────────────
class LockinModal(discord.ui.Modal):
    def __init__(self, comp, club, md, matches, existing):
        super().__init__(title=f"Lock in • {COMPS[comp]['label']} MD{md['number']}"[:45])
        self.club, self.fields = club, []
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
            ephemeral=True)


async def lockin_flow(i: discord.Interaction, comp: str):
    if not i.guild:
        return await i.response.send_message("Use this in the server.", ephemeral=True)
    club = member_club(i.user)
    if not club:
        return await i.response.send_message("You don't have a club role. Ask an admin.", ephemeral=True)
    if club["president_id"] != i.user.id:
        who = f"<@{club['president_id']}>" if club["president_id"] else "nobody (ask an admin to set one)"
        return await i.response.send_message(f"🚫 Only your club president can lock in. President: {who}", ephemeral=True)
    md = open_matchday(i.guild.id, comp)
    if not md:
        return await i.response.send_message(f"No open {COMPS[comp]['label']} matchday right now.", ephemeral=True)
    now = time.time()
    matches = [m for m in q("SELECT * FROM matches WHERE matchday_id=? ORDER BY idx", (md["id"],)) if deadline_of(m) > now]
    if not matches:
        return await i.response.send_message("⏰ Predictions are closed for this matchday.", ephemeral=True)
    existing = {p["match_id"]: p for p in q(
        "SELECT * FROM predictions WHERE role_id=? AND match_id IN (%s)" % ",".join("?" * len(matches)),
        [club["role_id"]] + [m["id"] for m in matches])}
    await i.response.send_modal(LockinModal(comp, club, md, matches, existing))


@tree.command(name="lockin", description="Lock in your league predictions (club president only)")
async def lockin(i: discord.Interaction):
    await lockin_flow(i, "league")

@tree.command(name="lockin-ucl", description="Lock in your Champions League predictions (club president only)")
async def lockin_ucl(i: discord.Interaction):
    await lockin_flow(i, "ucl")

@tree.command(name="lockin-nl", description="Lock in your Nations League predictions (club president only)")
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
    shown = False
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
            lines.append(f"{tag} **{m['home']} vs {m['away']}**\n└ {fmt_pred(p) if p else '*not locked in*'} · closes <t:{deadline_of(m)}:R>")
        emb.add_field(name=f"{info['emoji']} {info['label']} • Matchday {md['number']}", value="\n".join(lines), inline=False)
        shown = True
    if not shown:
        emb.description = "No open matchdays right now."
    await i.response.send_message(embed=emb, ephemeral=True)


# ───────────── SEND MATCHDAY ─────────────
class SendMatchdayModal(discord.ui.Modal):
    number = discord.ui.TextInput(label="Matchday number (blank = next)", required=False, max_length=4)
    matches = discord.ui.TextInput(
        label="Matches (one per line:  Home vs Away | time)",
        style=discord.TextStyle.paragraph,
        placeholder="Arsenal vs Chelsea | 20:00\nLiverpool vs Man City | 8:30pm",
        max_length=1000)

    def __init__(self, comp):
        super().__init__(title=f"Send {COMPS[comp]['label']} matchday")
        self.comp = comp

    async def on_submit(self, i: discord.Interaction):
        comp, now = self.comp, time.time()
        if open_matchday(i.guild.id, comp):
            return await i.response.send_message(
                "⚠️ There's still an open matchday. Use `/matchdaygameresults` or `/cancelmatchday` first.", ephemeral=True)
        parsed, errors = [], []
        for n, line in enumerate([l for l in self.matches.value.splitlines() if l.strip()], 1):
            if "|" not in line:
                errors.append(f"Line {n}: missing `| time`")
                continue
            teams, _, t = line.rpartition("|")
            sides = re.split(r"\s+(?:vs\.?|v)\s+", teams.strip(), flags=re.I)
            ko = parse_kickoff(t)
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
        if len(parsed) > 5:
            errors.append("Max 5 matches per matchday (Discord pop-up limit).")
        if errors:
            return await i.response.send_message("❌ " + "\n❌ ".join(errors), ephemeral=True)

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
        lines = [f"**{h}** vs **{a}**\n🕒 <t:{ko}:F> · 🔒 locks <t:{ko - DEADLINE_MIN * 60}:R>" for h, a, ko in parsed]
        emb = discord.Embed(title=f"{info['emoji']} {info['title']} • MATCHDAY {num}",
                            description="\n\n".join(lines), color=info["color"])
        emb.add_field(name="How to play",
                      value=f"Club **presidents** use {info['cmd']} to lock in **two** scorelines per match (same outcome).\n"
                            f"Predictions close **{DEADLINE_MIN} min before kickoff**. Check yours with `/viewlockin`.",
                      inline=False)
        emb.set_footer(text=f"{LEAGUE_NAME} ENGINE • Season {season}")
        await i.response.send_message(embed=emb)


@tree.command(name="sendmatchday", description="(Admin) Post a new matchday")
@app_commands.describe(competition="League, UCL or NL (default League)")
@app_commands.choices(competition=COMP_CHOICES)
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def sendmatchday(i: discord.Interaction, competition: str = "league"):
    if not is_admin(i):
        return await deny(i)
    await i.response.send_modal(SendMatchdayModal(competition))


# ───────────── RESULTS ─────────────
class ResultsModal(discord.ui.Modal):
    def __init__(self, comp, md, matches):
        super().__init__(title=f"Results • {COMPS[comp]['label']} MD{md['number']}"[:45])
        self.comp, self.md, self.fields = comp, md, []
        for m in matches:
            ti = discord.ui.TextInput(label=f"{m['home']} vs {m['away']}"[:45], placeholder="Final score, e.g. 2-1", max_length=7)
            self.add_item(ti)
            self.fields.append((m, ti))

    async def on_submit(self, i: discord.Interaction):
        results, errors = [], []
        for m, ti in self.fields:
            f = SCORE_RE.fullmatch(ti.value.strip())
            if not f:
                errors.append(f"❌ {m['home']} vs {m['away']}: `{ti.value}` isn't a score like `2-1`")
            else:
                results.append((m, (int(f.group(1)), int(f.group(2)))))
        if errors:
            return await i.response.send_message("\n".join(errors), ephemeral=True)
        await i.response.defer(ephemeral=True)

        guild, md, comp = i.guild, self.md, self.comp
        for m, (h, a) in results:
            ex("UPDATE matches SET home_goals=?, away_goals=? WHERE id=?", (h, a, m["id"]))

        clubs = q("SELECT * FROM clubs WHERE guild_id=?", (guild.id,))
        scores = {}
        for c in clubs:
            pts = so = 0
            for m, actual in results:
                p = q1("SELECT * FROM predictions WHERE match_id=? AND role_id=?", (m["id"], c["role_id"]))
                if p:
                    sp, s = score_match((p["p1h"], p["p1a"]), (p["p2h"], p["p2a"]), actual)
                    pts, so = pts + sp, so + s
            scores[c["role_id"]] = (pts, so)
            ex("INSERT OR REPLACE INTO matchday_scores VALUES(?,?,?,?)", (md["id"], c["role_id"], pts, so))
        ex("UPDATE matchdays SET status='done' WHERE id=?", (md["id"],))

        info = COMPS[comp]
        emb = discord.Embed(
            title=f"{info['emoji']} {info['title']} • MATCHDAY {md['number']} RESULTS",
            description="**FINAL SCORES**\n" + "\n".join(f"▫️ {m['home']} **{h} – {a}** {m['away']}" for m, (h, a) in results),
            color=info["color"], timestamp=datetime.now(timezone.utc))
        tiers = {}
        for c in clubs:
            pts, so = scores[c["role_id"]]
            tiers.setdefault(pts, []).append((so, c))
        icons = ["🔥", "⚡", "✨", "🌙", "💤"]
        for n, pts in enumerate(sorted(tiers, reverse=True)):
            rows = sorted(tiers[pts], key=lambda t: (-t[0], t[1]["code"]))
            val = "  ".join(f"<@&{c['role_id']}>" + (f" {'⭐' * so}" if so else "") for so, c in rows)
            emb.add_field(name=f"{icons[min(n, len(icons) - 1)]} {pts} POINTS", value=val[:1024], inline=False)
        emb.set_footer(text=f"⭐ = Spot On (+{PTS_SPOT_ON}) • {LEAGUE_NAME} ENGINE")

        season = md["season"]
        medals = ["🥇", "🥈", "🥉"]
        rows = []
        for r, row in enumerate(standings(guild.id, comp, season), 1):
            gain = scores.get(row["role_id"], (0, 0))[0]
            icon = medals[r - 1] if r <= 3 else f"`{r:>2}`"
            rows.append(f"{icon} <@&{row['role_id']}> — **{row['pts']}** pts • {row['so']} ⭐ *(+{gain})*")
        tbl = discord.Embed(title=f"🏆 {info['title']} • LEAGUE TABLE",
                            description=f"*Season {season} • after Matchday {md['number']}*\n\n" + "\n".join(rows),
                            color=0xF1C40F)
        tbl.set_footer(text=f"{LEAGUE_NAME} ENGINE • OFFICIAL STANDINGS")

        ch = find_channel(guild, RESULT_CHANNELS[comp])
        target = ch or i.channel
        await target.send(embeds=[emb, tbl])
        await i.followup.send(f"✅ Posted in {target.mention}." if ch else "⚠️ Results channel not found, posted here.", ephemeral=True)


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
    season, info = get_season(i.guild.id), COMPS[competition]
    medals = ["🥇", "🥈", "🥉"]
    rows = [f"{medals[r - 1] if r <= 3 else f'`{r:>2}`'} <@&{x['role_id']}> — **{x['pts']}** pts • {x['so']} ⭐"
            for r, x in enumerate(standings(i.guild.id, competition, season), 1)]
    await i.response.send_message(embed=discord.Embed(
        title=f"🏆 {info['title']} • LEAGUE TABLE",
        description=f"*Season {season}*\n\n" + ("\n".join(rows) or "No clubs yet."), color=0xF1C40F))


@tree.command(name="setseason", description="(Admin) Set the season number")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def setseason(i: discord.Interaction, number: int):
    if not is_admin(i):
        return await deny(i)
    ex("INSERT OR REPLACE INTO settings VALUES(?,?,?)", (i.guild.id, "season", str(number)))
    await i.response.send_message(f"✅ Season is now **{number}**.", ephemeral=True)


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
        emb.add_field(name="Kickoff", value=f"<t:{m['kickoff']}:F>")
        await ch.send(embed=emb)

@reveal_loop.before_loop
async def _wait():
    await bot.wait_until_ready()


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Set DISCORD_TOKEN in your .env file first.")
    bot.run(TOKEN)
