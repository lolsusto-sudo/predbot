"""Head-to-head league: win 3, draw 1, loss 0, ranked by points then point difference.

In bot.py, under the two club_extras lines:

    import h2h_league
    h2h_league.setup(sys.modules[__name__])
"""
import io
import json
import random
import re
from datetime import datetime

import discord
from discord import app_commands
from PIL import Image

import club_extras

B = None

# Ballon d'Or weights
PER_TROPHY = 0        # extra points for each trophy won, on top of the trophy's own points
ACC_PER_POINT = 10    # 10% accuracy = 1 point
RATING_SCALE = 250    # smaller = overalls climb faster (bot.py's own value is 1000)
PREDICTIONS_CHANNEL = "predictions-general"   # locked predictions are posted here
TOTW_CHANNEL = "team-of-the-week"

TEAMS = {"D": "DUBAI", "A": "AURA", "J": "JEET FC", "F": "FORAMEN MAGNIUM", "V": "VFC",
         "R": "RSA", "E": "VELVYNE", "P": "PUTA BARCA FC"}

# one line per matchday, four fixtures per line (first letter = home)
SCHEDULE = [line.split() for line in """
DA JF VR EP
ED RP VF AJ
FD AR JE VP
RD EF PA VJ
JD VA FP ER
VD PJ AE FR
PD VE RJ AF
RD FE PA VJ
VD JP AE FR
DP EV RJ AF
ED RP FV AJ
FD AR EJ VP
AD JF VR PE
DJ AV PF ER
DA JF VR EP
RD FE AP JV
DE PR VF JA
DV JP EA FR
PD VE JR AF
FD RA JE VP
DJ VA PF ER
JD AV PF ER
AD FJ RV PE
DR FE PA VJ
DP EV RJ AF
ED PR FV AJ
DF RA EJ VP
DV PJ AE FR
""".strip().splitlines()]


def team_roles(guild_id):
    """{letter: role_id} for every team linked to a registered club (by /setteam or matching role name)."""
    guild = B.bot.get_guild(guild_id)
    found = {}
    for club in B.q("SELECT role_id FROM clubs WHERE guild_id=?", (guild_id,)):
        role = guild.get_role(club["role_id"]) if guild else None
        for letter, name in TEAMS.items():
            if role and B.norm(role.name) == B.norm(name):
                found[letter] = role.id
    for letter, name in TEAMS.items():
        r = B.q1("SELECT value FROM settings WHERE guild_id=? AND key=?", (guild_id, f"h2hteam:{name}"))
        if r and B.registered_club(guild_id, int(r["value"])):
            found[letter] = int(r["value"])
    return found

def schedule_for(guild_id, season):
    """[[(home_role_id, away_role_id), ...] per matchday], or None if the season has no head-to-head.
    A /makeschedule schedule wins; otherwise the typed 8-team list is used once all 8 are linked."""
    r = B.q1("SELECT value FROM settings WHERE guild_id=? AND key=?", (guild_id, f"schedule:{season}"))
    if r:
        return json.loads(r["value"])
    roles = team_roles(guild_id)
    if len(set(roles.values())) != len(TEAMS):
        return None
    return [[(roles[h], roles[a]) for h, a in day] for day in SCHEDULE]

def pairs_of(guild_id, season, number):
    schedule = schedule_for(guild_id, season)
    return schedule[number - 1] if schedule and 1 <= number <= len(schedule) else []

def name_of(guild_id, role_id):
    guild = B.bot.get_guild(guild_id)
    role = guild.get_role(role_id) if guild else None
    club = B.registered_club(guild_id, role_id)
    return role.name if role else club["code"] if club else "Unknown"

def make_schedule(teams, times):
    """Round robin: every pair meets `times` times. An odd number of clubs means one rests each matchday."""
    ring = list(teams)
    random.shuffle(ring)
    if len(ring) % 2:
        ring.append(None)
    cycle = []
    for _ in range(len(ring) - 1):
        cycle.append([(ring[k], ring[-1 - k]) for k in range(len(ring) // 2)])
        ring.insert(1, ring.pop())
    days = []
    for t in range(times):
        for day in cycle:   # home and away swap every other time round
            days.append([(b, a) if t % 2 else (a, b) for a, b in day if a is not None and b is not None])
    return days

def scores_of(matchday_id):
    return {r["role_id"]: r["points"] for r in
            B.q("SELECT role_id, points FROM matchday_scores WHERE matchday_id=?", (matchday_id,))}

def h2h_table(guild_id, season):
    schedule = schedule_for(guild_id, season)
    table = {}
    for rid in {r for day in schedule for pair in day for r in pair}:
        club = B.registered_club(guild_id, rid)
        if not club:   # removed with /removeclub
            continue
        adj = B.q1("""SELECT COALESCE(SUM(points), 0) n FROM adjustments
                      WHERE guild_id=? AND role_id=? AND competition='league' AND season=?""",
                   (guild_id, rid, season))["n"]   # /addpoints and /removepoints change table points
        table[rid] = dict(role_id=rid, code=club["code"], pts=adj, so=0, p=0, w=0, d=0, l=0, pf=0, pa=0, pd=0)
    for md in B.q("""SELECT id, number FROM matchdays WHERE guild_id=? AND competition='league'
                     AND season=? AND status='done'""", (guild_id, season)):
        if not 1 <= md["number"] <= len(schedule):
            continue
        scores = scores_of(md["id"])
        for a, b in schedule[md["number"] - 1]:
            for me, them in ((a, b), (b, a)):
                if me not in table:
                    continue
                row, mine, theirs = table[me], scores.get(me, 0), scores.get(them, 0)
                row["p"] += 1
                row["pf"] += mine
                row["pa"] += theirs
                row["pd"] += mine - theirs
                result = "w" if mine > theirs else "l" if mine < theirs else "d"
                row[result] += 1
                row["pts"] += {"w": 3, "d": 1, "l": 0}[result]
    return sorted(table.values(), key=lambda r: (-r["pts"], -r["pd"], -r["pf"], r["code"]))

def fixtures_embed(guild_id, season, number, scores=None):
    lines = []
    for a, b in pairs_of(guild_id, season, number):
        if scores is None:
            lines.append(f"<@&{a}> **vs** <@&{b}>")
        else:
            lines.append(f"<@&{a}> **{scores.get(a, 0)} – {scores.get(b, 0)}** <@&{b}>")
    title = "RESULTS" if scores is not None else "FIXTURES"
    return discord.Embed(title=f"⚔️ {B.LEAGUE_NAME} HEAD-TO-HEAD {title} • MATCHDAY {number}",
                         description="\n\n".join(lines) or "*No fixtures for this matchday.*", color=0x2ECC71)


async def post_totw(i, comp, md):
    """Top 3 players of a League matchday, posted at most once a week (Monday-Sunday, Polish time).
    Each one's club gets +1 overall, which is also posted in the ratings channel."""
    if comp != "league":
        return None
    players = {}
    for r in B.finished_picks(i.guild.id):
        if r["md"] == md["id"]:
            p = players.setdefault(r["user_id"], {"pts": 0, "so": 0, "role_id": r["role_id"]})
            p["pts"] += r["points"]
            p["so"] += r["so"]
    top = sorted((x for x in players.items() if x[1]["pts"] > 0),
                 key=lambda x: (-x[1]["pts"], -x[1]["so"], x[0]))[:3]
    year, week, _ = datetime.now(B.TZ).isocalendar()
    gid, done_key = i.guild.id, f"totw:{year}-W{week:02d}"
    if not top or B.q1("SELECT 1 FROM settings WHERE guild_id=? AND key=?", (gid, done_key)):
        return None
    B.set_setting(gid, done_key, 1)
    boosts = {}
    for _uid, p in top:
        rid = p["role_id"]
        if rid in boosts:
            continue
        old = B.club_rating(gid, rid)
        if old < B.RATING_MAX:
            B.ex("INSERT OR REPLACE INTO club_ratings VALUES(?,?,?)", (gid, rid, B.club_base(gid, rid) + 1))
        boosts[rid] = (old, B.club_rating(gid, rid))

    ratings = B.all_club_ratings(gid)
    images, lines = [], []
    for n, (uid, p) in enumerate(top, 1):
        ovr, code = ratings.get(p["role_id"], (B.RATING_MIN, "—"))
        file, _ = await B.make_card_file(i.guild, uid, code, ovr)
        images.append(Image.open(file.fp).convert("RGBA"))
        old, new = boosts[p["role_id"]]
        boost = f"📈 {old} → {new} OVR" if new > old else f"{new} OVR (max)"
        lines.append(f"{B.rank_icon(n)} <@{uid}> · {code} · **{p['pts']} pts** · {boost}")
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
    emb = discord.Embed(title=f"⭐ TEAM OF THE WEEK • League MD{md['number']}",
                        description="\n".join(lines), color=B.COMPS[comp]["color"])
    emb.set_image(url="attachment://totw.png")
    notes = [await B.post_to(i, TOTW_CHANNEL, "Team of the Week", embed=emb,
                             file=discord.File(buf, filename="totw.png"))]
    ups = [f"📈 <@&{rid}> **{old} → {new}** · {ratings[rid][1]}" for rid, (old, new) in boosts.items() if new > old]
    if ups:
        up_emb = discord.Embed(title=f"{B.LEAGUE_NAME} ENGINE • RATING UPDATES • Team of the Week",
                               description="\n".join(ups), color=0x2ECC71)
        notes.append(await B.post_to(i, B.RATINGS_CHANNEL, "Team of the Week ratings", embed=up_emb))
    return "\n".join(notes)


def setup(bot_module):
    global B
    B = bot_module
    B.RATING_SCALE = RATING_SCALE
    B.PREDICTIONS_CHANNEL = PREDICTIONS_CHANNEL
    B.post_totw = post_totw

    # ── table
    old_standings, old_table_text = B.standings, B.table_text

    def standings(guild_id, comp, season):
        if comp == "league" and schedule_for(guild_id, season):
            return h2h_table(guild_id, season)
        return old_standings(guild_id, comp, season)
    B.standings = standings

    def table_text(comp, season, table, matchday=None, final=False):
        text = old_table_text(comp, season, table, matchday, final)
        if not (table and "w" in table[0].keys()):
            return re.sub(r" \| \d+ SO", "", text)
        lines = text.split("\n")
        rows = []
        for n, r in enumerate(table, 1):
            pd = f"{r['pd']:+}" if r["pd"] else "0"
            rows.append(f"{B.rank_icon(n)} <@&{r['role_id']}> — **{r['pts']} PTS**\n"
                        f"-# {pd} PD  •  {r['w']} Wins  •  {r['d']} Draws  •  {r['l']} Losses")
        return "\n".join(lines[:3] + rows + lines[-2:])
    B.table_text = table_text

    # ── Ballon d'Or: trophies, number of trophies, league points and accuracy
    def ballon_rows(guild_id, season):
        stats = B.player_stats(guild_id, season)
        table = {r["role_id"]: r["pts"] for r in B.standings(guild_id, "league", season)}
        picks = B.finished_picks(guild_id, season)
        clubs = {}   # president -> club (league points and accuracy are the club's)
        for c in B.q("SELECT role_id, president_id FROM clubs WHERE guild_id=? ORDER BY code", (guild_id,)):
            if c["president_id"]:
                clubs.setdefault(c["president_id"], c["role_id"])
        rows = []
        for uid in set(stats) | set(clubs):
            s = stats.get(uid, {})
            trophy, n = s.get("trophy", 0), s.get("trophies", 0)
            league, acc = 0, 0
            if uid in clubs:
                league = table.get(clubs[uid], 0)
                acc = B.club_card_stats(guild_id, clubs[uid], season, picks)["ACC"] or 0
            total = trophy + n * PER_TROPHY + league + round(acc / ACC_PER_POINT)
            if total > 0:
                rows.append(dict(uid=uid, pts=total, trophy=trophy, n=n, league=league, acc=acc))
        return sorted(rows, key=lambda r: (-r["pts"], -r["n"], -r["league"], -r["acc"], r["uid"]))

    def ballon_embed(guild_id, season, final=False):
        lines = [f"**{n}.** <@{r['uid']}> — **{r['pts']} pts**\n└ 🏆 {r['n']} trophies ({r['trophy']} pts) · "
                 f"⚽ {r['league']} league pts · 🎯 {r['acc']}% accuracy"
                 for n, r in enumerate(ballon_rows(guild_id, season)[:10], 1)]
        return discord.Embed(title=f"🏆 {B.LEAGUE_NAME} Season {season} — Ballon d'Or {'FINAL ' if final else ''}Top 10",
                             description="\n".join(lines) or "*No points yet.*", color=0xF1C40F)
    B.ballon_rows, B.ballon_embed = ballon_rows, ballon_embed

    # ── remove spot-on sections from posts
    old_post = B.post_to

    async def post_to(i, name, label, **kw):
        emb = kw.get("embed")
        if emb:
            if emb.description:
                emb.description = re.sub(r"\n\*\*\d+ Spot Ons\*\*| · \d+ SO\b", "", emb.description)
            if label == "Matchday results":
                for n, f in enumerate(emb.fields):
                    emb.set_field_at(n, name=f.name, value=f.value.replace(" ⭐", "").replace("⭐", ""), inline=f.inline)
                emb.set_footer(text=f"{B.LEAGUE_NAME} ENGINE")
        if (label == "League table" or label.endswith("final table")) and " PTS " in kw.get("content", ""):
            kw["allowed_mentions"] = discord.AllowedMentions(roles=True, users=False, everyone=False)
        return await old_post(i, name, label, **kw)
    B.post_to = post_to

    # ── club chats: no spot-on total, add the head-to-head score
    old_text = club_extras.results_text

    def results_text(md, club, matches):
        text = re.sub(r" · Spot Ons: \d+", "", old_text(md, club, matches))
        gid = md["guild_id"]
        if md["competition"] != "league":
            return text
        scores = scores_of(md["id"])
        for pair in pairs_of(gid, md["season"], md["number"]):
            if club["role_id"] in pair:
                other = pair[1] if pair[0] == club["role_id"] else pair[0]
                mine, theirs = scores.get(club["role_id"], 0), scores.get(other, 0)
                result = "WIN (+3)" if mine > theirs else "LOSS (+0)" if mine < theirs else "DRAW (+1)"
                return text + f"\n**vs {name_of(gid, other)}: {mine} – {theirs} · {result}**"
        return text
    club_extras.results_text = results_text

    # ── post fixtures with a new matchday, and results with the scores
    old_send = B.SendMatchdayModal.on_submit

    async def on_send(self, i: discord.Interaction):
        newest = "SELECT MAX(id) n FROM matchdays WHERE guild_id=? AND competition='league'"
        before = B.q1(newest, (i.guild.id,))["n"]
        await old_send(self, i)
        after = B.q1(newest, (i.guild.id,))["n"]
        if self.comp == "league" and after != before:
            md = B.q1("SELECT number, season FROM matchdays WHERE id=?", (after,))
            if pairs_of(i.guild.id, md["season"], md["number"]):
                await i.followup.send(embed=fixtures_embed(i.guild.id, md["season"], md["number"]))
    B.SendMatchdayModal.on_submit = on_send

    old_results = B.ResultsModal.on_submit

    async def on_results(self, i: discord.Interaction):
        await old_results(self, i)
        md = B.q1("SELECT * FROM matchdays WHERE id=? AND status='done'", (self.md["id"],))
        if not md or self.comp != "league":
            return
        gid, season, number = i.guild.id, md["season"], md["number"]
        if not schedule_for(gid, season):
            return await i.followup.send("⚠️ No head-to-head schedule for this season. Use `/makeschedule`.",
                                         ephemeral=True)
        if pairs_of(gid, season, number):
            embed = fixtures_embed(gid, season, number, scores_of(md["id"]))
            await i.followup.send(await B.post_to(i, B.RESULT_CHANNELS["league"], "Head-to-head", embed=embed),
                                  ephemeral=True)
    B.ResultsModal.on_submit = on_results

    # ── trophy points: League 20, UCL 15, NL 10, Other = whatever you type
    B.TROPHY_PRESETS.update(league=("League Title", 20), ucl=("Champions League", 15),
                            nl=("Nations League", 10), other=("Trophy", 0))
    old_addtrophy = B.tree.get_command("addtrophy").callback
    B.tree.remove_command("addtrophy")

    @B.tree.command(name="addtrophy", description="(Admin) Record a trophy for a player")
    @app_commands.describe(player="Who won it", kind="Trophy type", name="Custom trophy name",
                           points="Needed for Other (also overrides the default)", season="Default: current season")
    @app_commands.choices(kind=[app_commands.Choice(name=n, value=k) for n, k in
                                (("League (20 pts)", "league"), ("UCL (15 pts)", "ucl"),
                                 ("NL (10 pts)", "nl"), ("Other (custom points)", "other"))])
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def addtrophy(i: discord.Interaction, player: discord.Member, kind: str = "league", name: str = None,
                        points: app_commands.Range[int, 1, 200] = None,
                        season: app_commands.Range[int, 1, 999] = None):
        if not B.is_admin(i):
            return await B.deny(i)
        if kind == "other" and not points:
            return await i.response.send_message("Type the amount in the `points` option.", ephemeral=True)
        await old_addtrophy(i, player, kind, name, points, season)

    # ── commands
    @B.tree.command(name="setteam", description="(Admin) Link a fixture-list team to its club role")
    @app_commands.choices(team=[app_commands.Choice(name=n, value=n) for n in TEAMS.values()])
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def setteam(i: discord.Interaction, team: str, club: discord.Role):
        if not B.is_admin(i):
            return await B.deny(i)
        if not B.registered_club(i.guild.id, club.id):
            return await i.response.send_message("Register that club with /addclub first.", ephemeral=True)
        B.set_setting(i.guild.id, f"h2hteam:{team}", club.id)
        roles = team_roles(i.guild.id)
        missing = ", ".join(n for k, n in TEAMS.items() if k not in roles)
        await i.response.send_message(f"✅ {team} = {club.mention}. " + (f"Still missing: {missing}" if missing else
                                      "All 8 teams are linked."), ephemeral=True)

    @B.tree.command(name="makeschedule", description="(Admin) Make the head-to-head schedule from your clubs")
    @app_commands.describe(season="Season number, e.g. 1", times="How many times each pair meets, e.g. 3")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def makeschedule(i: discord.Interaction, season: app_commands.Range[int, 1, 999],
                           times: app_commands.Range[int, 1, 6]):
        if not B.is_admin(i):
            return await B.deny(i)
        gid = i.guild.id
        teams = [c["role_id"] for c in B.q("SELECT role_id FROM clubs WHERE guild_id=?", (gid,))]
        if len(teams) < 2:
            return await i.response.send_message("Register at least 2 clubs with /addclub first.", ephemeral=True)
        if B.q1("""SELECT 1 FROM matchdays WHERE guild_id=? AND competition='league' AND season=?
                   AND status='done'""", (gid, season)):
            return await i.response.send_message(
                f"Season {season} already has League results, so its schedule can't be changed.", ephemeral=True)
        days = make_schedule(teams, times)
        B.set_setting(gid, f"schedule:{season}", json.dumps(days))
        await i.response.send_message(
            f"✅ Season {season}: **{len(teams)} clubs**, each pair meets **{times}** times, "
            f"**{len(days)} matchdays**. See them with `/fixtures`.", ephemeral=True)

    @B.tree.command(name="fixtures", description="Show the head-to-head fixtures for a matchday")
    @app_commands.guild_only()
    async def fixtures(i: discord.Interaction, matchday: app_commands.Range[int, 1, 999]):
        gid = i.guild.id
        await i.response.send_message(embed=fixtures_embed(gid, B.get_season(gid), matchday),
                                      allowed_mentions=discord.AllowedMentions.none())

    @B.tree.command(name="myfixtures", description="See who your club plays and when")
    @app_commands.describe(club="Another club (default: your own)")
    @app_commands.guild_only()
    async def myfixtures(i: discord.Interaction, club: discord.Role = None):
        gid = i.guild.id
        season = B.get_season(gid)
        mine = B.registered_club(gid, club.id) if club else B.member_club(i.user)
        schedule = schedule_for(gid, season) or []
        rid = mine["role_id"] if mine else None
        if not any(rid in pair for day in schedule for pair in day):
            return await i.response.send_message("That club isn't in this season's head-to-head schedule.",
                                                 ephemeral=True)
        posted = {m["number"]: m for m in B.q(
            """SELECT * FROM matchdays WHERE guild_id=? AND competition='league' AND season=?
               AND status!='cancelled' ORDER BY id""", (gid, season))}
        played, upcoming, next_up = [], [], None
        for number, pairs in enumerate(schedule, 1):
            pair = next((p for p in pairs if rid in p), None)
            if not pair:   # rest day (odd number of clubs)
                continue
            other = pair[1] if pair[0] == rid else pair[0]
            md = posted.get(number)
            if md and md["status"] == "done":
                scores = scores_of(md["id"])
                a, b = scores.get(rid, 0), scores.get(other, 0)
                result = "W" if a > b else "L" if a < b else "D"
                played.append(f"MD{number} · {name_of(gid, other)} · {a}-{b} {result}")
                continue
            when = "date not set yet"
            if md:
                first = B.q1("SELECT MIN(kickoff) k FROM matches WHERE matchday_id=?", (md["id"],))["k"]
                when = f"<t:{first}:F> · locks <t:{first - B.DEADLINE_MIN * 60}:R>"
            if next_up is None:
                next_up = f"**Matchday {number} vs <@&{other}>**\n{when}"
            else:
                upcoming.append(f"MD{number} · {name_of(gid, other)}")
        emb = discord.Embed(title=f"📅 {name_of(gid, rid)} • Fixtures", color=0x2ECC71,
                            description=next_up or "Season complete.")
        if upcoming:
            emb.add_field(name="Coming up", value=B._cap(upcoming), inline=False)
        if played:
            emb.add_field(name="Last results", value="\n".join(played[-5:]), inline=False)
        await i.response.send_message(embed=emb, ephemeral=True)

    # /standings: pings the clubs when an admin runs it
    B.tree.remove_command("standings")

    @B.tree.command(name="standings", description="Show the current table")
    @app_commands.choices(competition=B.COMP_CHOICES)
    @app_commands.guild_only()
    async def standings_cmd(i: discord.Interaction, competition: str = "league"):
        gid, season = i.guild.id, B.get_season(i.guild.id)
        last = B.q1("""SELECT MAX(number) n FROM matchdays WHERE guild_id=? AND competition=? AND season=?
                       AND status='done'""", (gid, competition, season))["n"]
        text = B.table_text(competition, season, B.standings(gid, competition, season), last)
        ping = competition == "league" and bool(schedule_for(gid, season)) and B.is_admin(i)
        await i.response.send_message(text, allowed_mentions=discord.AllowedMentions(
            roles=ping, users=False, everyone=False))
