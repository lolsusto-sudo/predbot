"""Golden Boot, season announcement, average points and podiums for APL.
In bot.py, under website.setup(...):  import apl_extras / apl_extras.setup(sys.modules[__name__])"""
import json, os

import discord
from discord import app_commands
from aiohttp import web

import website as W

B = None
ANNOUNCE = os.getenv("ANNOUNCEMENTS_CHANNEL", "announcements")


def boot_rows(gid, season):
    """Prediction points from all competitions (not league table points)."""
    return B.q("""SELECT ms.user_id uid, SUM(ms.points) pts, SUM(ms.so) so
                  FROM matchday_scores ms JOIN matchdays d ON d.id=ms.matchday_id
                  WHERE d.guild_id=? AND d.season=? AND d.status='done' AND ms.user_id IS NOT NULL
                  GROUP BY ms.user_id HAVING SUM(ms.points)>0
                  ORDER BY pts DESC, so DESC, uid""", (gid, season))


async def top_ten(g, rows, extra, key):
    """Big 2-1-3 podium boxes, then places 4 to 10 as a list."""
    boxes, lines = "", ""
    for n, r in enumerate(rows[:10], 1):
        name, avatar = await W.person(g, r["uid"])
        club = B.q1("SELECT role_id FROM clubs WHERE guild_id=? AND president_id=? ORDER BY code", (g.id, r["uid"]))
        link = f' href="/club/{club["role_id"]}"' if club else ""
        if n <= 3:
            boxes += (f'<a class="p{n}"{link}><strong>{n}</strong><img src="{W.e(avatar)}" alt=""><span>{W.e(name)}</span>'
                      f'<b>{r["pts"]} pts</b><small>{extra}: {r[key]}</small></a>')
        else:
            lines += f'<a class="row"{link}><strong>{n}</strong><span>{W.e(name)}</span><small>{extra}: {r[key]}</small><b>{r["pts"]} pts</b></a>'
    return f'<div class="pod">{boxes}</div>{lines}' if boxes else "<p>No points yet.</p>"


async def ballon(request):
    g = W.guild()
    rows = B.ballon_rows(g.id, B.get_season(g.id)) if g else []
    return W.page("/ballon", "Ballon d'Or Top 10", await top_ten(g, rows, "Trophies", "n"))


async def goldenboot(request):
    g = W.guild()
    rows = boot_rows(g.id, B.get_season(g.id)) if g else []
    return W.page("/goldenboot", "Golden Boot Top 10", await top_ten(g, rows, "Spot-ons", "so"))


async def leaderboard(request):
    g, boxes, lines = W.guild(), "", ""
    if g:
        for n, r in enumerate(B.standings(g.id, "league", B.get_season(g.id)), 1):
            rid = r["role_id"]
            name, form = W.e(W.H.name_of(g.id, rid)), W.form_dots(g, rid)
            if n <= 3:
                club = B.registered_club(g.id, rid)
                img = ""
                if club and club["president_id"]:
                    _, avatar = await W.person(g, club["president_id"])
                    img = f'<img src="{W.e(avatar)}" alt="">'
                boxes += f'<a class="p{n}" href="/club/{rid}"><strong>{n}</strong>{img}<span>{name}</span><b>{r["pts"]} pts</b>{form}</a>'
            else:
                lines += f'<a class="row" href="/club/{rid}"><strong>{n}</strong><span>{name}</span>{form}<b>{r["pts"]} pts</b></a>'
    body = f'<div class="pod">{boxes}</div>{lines}' if boxes else "<p>No clubs yet.</p>"
    return W.page("/leaderboard", "Leaderboard", body)


async def cards_page(request):
    g, out = W.guild(), ""
    if g:
        season = B.get_season(g.id)
        standing = {r["role_id"]: r for r in B.standings(g.id, "league", season)}
        picks = B.finished_picks(g.id, season)
        for c in B.q("SELECT * FROM clubs WHERE guild_id=? AND president_id IS NOT NULL ORDER BY code", (g.id,)):
            name, avatar = await W.person(g, c["president_id"])
            row = standing.get(c["role_id"])
            avg = B.q1("""SELECT AVG(ms.points) a FROM matchday_scores ms JOIN matchdays d ON d.id=ms.matchday_id
                          WHERE ms.role_id=? AND d.season=? AND d.status='done'""", (c["role_id"], season))["a"]
            out += W.mcard(g, c["president_id"], name, avatar, (
                ("Avg pts", f"{avg or 0:.1f}"),
                ("Predictions", sum(p["role_id"] == c["role_id"] for p in picks)),
                ("Wins", row["w"] if row and "w" in row.keys() else 0),
                ("Points", row["pts"] if row else 0)))
    return W.page("/cards", "Player Cards", f'<div class="grid">{out}</div>' if out else "<p>No players yet.</p>")


CSS = """
.pod{display:flex;justify-content:center;align-items:flex-end;gap:8px;margin-bottom:24px}
.pod a{flex:1;min-width:0;max-width:250px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;padding:12px 6px;text-align:center;overflow-wrap:anywhere;background:linear-gradient(#2a2208,#0a0b08);border:3px solid var(--gold);border-radius:10px 10px 0 0}
.pod .p1{order:2;min-height:370px}.pod .p2{order:1;min-height:300px;border-color:#cfd6dd}.pod .p3{order:3;min-height:250px;border-color:#c98245}
.pod strong{font:italic 700 3rem/1 'Barlow Condensed',sans-serif}.pod img{width:min(96px,80%);aspect-ratio:1;border-radius:50%;object-fit:cover}
.pod b,.row b{color:var(--gold)}
.row{display:flex;gap:12px;align-items:center;padding:12px 16px;margin-bottom:8px;background:var(--panel);border:1px solid var(--line);border-radius:8px}
.row span{flex:1;min-width:0;overflow-wrap:anywhere}
.row .form{flex:none;gap:4px}.pod .form{gap:3px}.pod .form i,.row .form i{width:18px;height:18px;font-size:.7rem}
"""


def average(gid, rid):
    """Average prediction points per matchday this season, all competitions."""
    a = B.q1("""SELECT AVG(ms.points) a FROM matchday_scores ms JOIN matchdays d ON d.id=ms.matchday_id
                WHERE d.guild_id=? AND ms.role_id=? AND d.season=? AND d.status='done'""",
             (gid, rid, B.get_season(gid)))["a"]
    return f"{a or 0:.1f}"


def setup(bot_module):
    global B
    B = bot_module
    W.CSS += CSS
    W.NAV = W.NAV[:8] + (("/goldenboot", "Golden Boot"),) + W.NAV[8:]
    W.ballon, W.cards_page, W.leaderboard = ballon, cards_page, leaderboard

    numbers = W.club_numbers
    def club_numbers(g, rid):   # player page and compare page
        rows = numbers(g, rid)
        return rows[:1] + [("Avg points per matchday", average(g.id, rid))] + rows[1:]
    W.club_numbers = club_numbers

    runner = web.AppRunner
    def app_runner(app, **kwargs):   # adds the new page just before the website starts
        app.router.add_get("/goldenboot", goldenboot)
        return runner(app, **kwargs)
    web.AppRunner = app_runner

    old_finish = B.finish_season
    async def finish_season(i, season):
        notes = await old_finish(i, season)
        try:
            row = B.q1("SELECT summary FROM season_history WHERE guild_id=? AND season=?", (i.guild.id, season))
            data = json.loads(row["summary"])
            lines = [f"🏁 **{B.LEAGUE_NAME} SEASON {season} IS OVER**", ""]
            lines += [f"{B.COMPS[c]['emoji']} **{B.COMPS[c]['label']} champions:** <@&{w['role_id']}>"
                      for c, w in data["champions"].items()]
            if data["ballon"]:
                lines.append(f"👑 **Ballon d'Or:** <@{data['ballon'][0]['uid']}>")
            boot = boot_rows(i.guild.id, season)
            if boot:
                lines.append(f"👟 **Golden Boot:** <@{boot[0]['uid']}> with {boot[0]['pts']} pts")
            notes.append(await B.post_to(i, ANNOUNCE, "Announcement", content="\n".join(lines),
                                         allowed_mentions=discord.AllowedMentions.none()))
        except Exception:
            B.log.exception("Season announcement failed")
            notes.append("❌ Announcement failed (see bot log)")
        return notes
    B.finish_season = finish_season

    @B.tree.command(name="goldenboot", description="Show the Golden Boot top 10")
    @app_commands.guild_only()
    async def golden(i: discord.Interaction):
        rows = boot_rows(i.guild.id, B.get_season(i.guild.id))[:10]
        text = "\n".join(f"{B.rank_icon(n)} <@{r['uid']}> — **{r['pts']} pts**" for n, r in enumerate(rows, 1))
        await i.response.send_message(embed=discord.Embed(
            title="👟 Golden Boot", description=text or "No points yet.", color=0xF5C542))
