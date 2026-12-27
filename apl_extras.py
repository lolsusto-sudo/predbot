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
    top, rest = "", []
    for n, r in enumerate(rows[:10], 1):
        name, avatar = await W.person(g, r["uid"])
        if n <= 3:
            card = W.mcard(g, r["uid"], name, avatar, (("Points", r["pts"]), (extra, r[key])))
            top += f'<div class="s{n}">{card}<div class="step">{n}</div></div>'
        else:
            rest.append((n, W.e(name), r[key], f"<b>{r['pts']}</b>"))
    if not top:
        return "<p>No points yet.</p>"
    return f'<div class="stage">{top}</div>' + (W.table(("#", "Player", extra, "Points"), rest) if rest else "")


async def ballon(request):
    g = W.guild()
    rows = B.ballon_rows(g.id, B.get_season(g.id)) if g else []
    return W.page("/ballon", "Ballon d'Or Top 10", await top_ten(g, rows, "Trophies", "n"))


async def goldenboot(request):
    g = W.guild()
    rows = boot_rows(g.id, B.get_season(g.id)) if g else []
    return W.page("/goldenboot", "Golden Boot Top 10", await top_ten(g, rows, "Spot-ons", "so"))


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
.stage{display:flex;justify-content:center;align-items:flex-end;gap:12px;margin-bottom:28px}
.stage>div{flex:1;max-width:230px;min-width:0}.stage .s1{order:2}.stage .s2{order:1}.stage .s3{order:3}
.step{display:grid;place-items:center;height:50px;margin-top:8px;border-radius:8px 8px 0 0;font:italic 700 2.6rem 'Barlow Condensed',sans-serif;color:#171100;background:linear-gradient(#e0a066,#8a5325)}
.s1 .step{height:110px;background:linear-gradient(#fff3b0,#a97c12)}.s2 .step{height:75px;background:linear-gradient(#f2f5f8,#8b96a1)}
.s2 .card{border-color:#cfd6dd}.s3 .card{border-color:#c98245}
@media(max-width:600px){.stage{flex-direction:column;align-items:center}.stage>div{order:0!important;flex:none;width:230px}}
"""


def setup(bot_module):
    global B
    B = bot_module
    W.CSS += CSS
    W.NAV = W.NAV[:8] + (("/goldenboot", "Golden Boot"),) + W.NAV[8:]
    W.ballon, W.cards_page = ballon, cards_page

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
