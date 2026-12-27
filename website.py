"""APL official website: news feed, player cards and H2H fixtures, served by the bot itself.

In bot.py, under h2h_league.setup(...):

    import website
    website.setup(sys.modules[__name__])
"""
import html
import os
import time
from datetime import datetime

import discord
from discord import app_commands
from aiohttp import web

import h2h_league as H

B = None
CARDS = {}   # uid -> (made_at, png bytes)
NAMES = {}

CSS = """
:root{--bg:#f3f6f4;--ink:#0d2b1f;--line:#c9d8cf;--row:#fff;--gold:#8a6400;color-scheme:light}
@media(prefers-color-scheme:dark){:root{--bg:#08261a;--ink:#eef7f1;--line:#1f4a36;--row:#0e3324;--gold:#f2c94c;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.5 Barlow,sans-serif}
header,main{max-width:960px;margin:auto;padding:16px}
h1,h2{font-family:'Barlow Condensed',sans-serif;line-height:1;margin:.6em 0 .4em}h1{font-size:clamp(2.6rem,9vw,5rem)}
nav{display:flex;gap:20px;border-bottom:3px solid var(--ink)}nav a{color:inherit;text-decoration:none;padding:8px 0;font-weight:600}
nav a[aria-current]{color:var(--gold);box-shadow:0 3px var(--gold)}
article,.match,summary{border-bottom:1px solid var(--line);padding:12px 0}small{opacity:.7}summary{cursor:pointer;font-weight:600}
.match{display:grid;grid-template-columns:1fr 80px 1fr;gap:8px;background:var(--row);padding:12px}
.match span:first-child{text-align:right}.match b{text-align:center;color:var(--gold)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:16px}.cards img{width:100%}
"""

e = html.escape


def guild():
    gid = int(B.GUILD_ID) if B.GUILD_ID else 0
    return B.bot.get_guild(gid) or (B.bot.guilds[0] if B.bot.guilds else None)


async def name_of_user(g, uid):
    if uid not in NAMES:
        NAMES[uid] = (await B.resolve_member(g, uid))[0] or "Player"
    return NAMES[uid]


def page(path, title, body):
    links = "".join(f'<a href="{u}"{" aria-current=page" if u == path else ""}>{t}</a>'
                    for u, t in (("/", "News"), ("/cards", "Player cards"), ("/fixtures", "H2H fixtures")))
    return web.Response(content_type="text/html", text=f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · {e(B.LEAGUE_NAME)}</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@700&display=swap" rel="stylesheet">
<style>{CSS}</style><header><h1>{e(B.LEAGUE_NAME)} official website</h1><nav>{links}</nav></header>
<main><h2>{title}</h2>{body}</main></html>""")


async def news(request):
    g = guild()
    if not g:
        return page("/", "News", "<p>The bot is starting. Refresh in a moment.</p>")
    items = []   # (time, headline, text)
    for n in B.q("SELECT * FROM news WHERE guild_id=? ORDER BY id DESC LIMIT 30", (g.id,)):
        items.append((n["created_at"], n["title"], n["body"]))
    for t in B.q("SELECT * FROM trophies WHERE guild_id=? ORDER BY id DESC LIMIT 15", (g.id,)):
        who = await name_of_user(g, t["user_id"])
        items.append((t["created_at"], f"{who} wins {t['name']}", f"Season {t['season']}"))
    for md in B.q("""SELECT d.*, MAX(m.kickoff) t FROM matchdays d JOIN matches m ON m.matchday_id=d.id
                     WHERE d.guild_id=? AND d.status='done' GROUP BY d.id ORDER BY t DESC LIMIT 15""", (g.id,)):
        scores = ", ".join(f"{m['home']} {m['home_goals']}-{m['away_goals']} {m['away']}"
                           for m in B.q("SELECT * FROM matches WHERE matchday_id=? ORDER BY idx", (md["id"],)))
        star = B.q1("SELECT * FROM motm WHERE matchday_id=?", (md["id"],))
        if star:
            scores += f". Man of the Match: {await name_of_user(g, star['user_id'])} ({star['points']} pts)"
        items.append((md["t"], f"{B.COMPS[md['competition']]['label']} matchday {md['number']} results", scores))
    body = "".join(f"<article><h2>{e(h)}</h2><div>{e(x).replace(chr(10), '<br>')}</div>"
                   f"<small>{datetime.fromtimestamp(t, B.TZ):%d %b %Y}</small></article>"
                   for t, h, x in sorted(items, key=lambda i: -i[0])[:30])
    return page("/", "News", body or "<p>No news yet. An admin can post some with /news.</p>")


def presidents(gid):
    return B.q("SELECT * FROM clubs WHERE guild_id=? AND president_id IS NOT NULL ORDER BY code", (gid,))


async def cards_page(request):
    g = guild()
    body = ""
    if g:
        for c in presidents(g.id):
            who = e(await name_of_user(g, c["president_id"]))
            body += f'<img loading="lazy" src="/card/{c["president_id"]}.png" alt="{who}, {e(c["code"])}">'
    return page("/cards", "Player cards", f'<div class="cards">{body}</div>' if body else "<p>No players yet.</p>")


async def card_image(request):
    g, uid = guild(), int(request.match_info["uid"])
    club = next((c for c in presidents(g.id) if c["president_id"] == uid), None) if g else None
    if not club:
        raise web.HTTPNotFound()
    made, data = CARDS.get(uid, (0, None))
    if time.time() - made > 600:   # redraw every 10 minutes at most
        file, _ = await B.make_card_file(g, uid, club["code"], B.club_rating(g.id, club["role_id"]))
        data = file.fp.read()
        CARDS[uid] = (time.time(), data)
    return web.Response(body=data, content_type="image/png")


async def fixtures(request):
    g = guild()
    schedule = H.schedule_for(g.id, B.get_season(g.id)) if g else None
    if not schedule:
        return page("/fixtures", "H2H fixtures", "<p>No schedule yet. An admin can make one with /makeschedule.</p>")
    done = {m["number"]: m["id"] for m in B.q(
        "SELECT * FROM matchdays WHERE guild_id=? AND competition='league' AND season=? AND status='done'",
        (g.id, B.get_season(g.id)))}
    current = next((n for n in range(1, len(schedule) + 1) if n not in done), None)
    body = ""
    for n, pairs in enumerate(schedule, 1):
        scores = H.scores_of(done[n]) if n in done else None
        rows = "".join(
            f'<div class="match"><span>{e(H.name_of(g.id, a))}</span>'
            f'<b>{f"{scores.get(a, 0)} - {scores.get(b, 0)}" if scores is not None else "vs"}</b>'
            f'<span>{e(H.name_of(g.id, b))}</span></div>' for a, b in pairs)
        body += f"<details{' open' if n == current else ''}><summary>Matchday {n}</summary>{rows}</details>"
    return page("/fixtures", "H2H fixtures", body)


def setup(bot_module):
    global B
    B = bot_module

    old_init = B.init_db
    def init_db():
        old_init()
        B.con.execute("""CREATE TABLE IF NOT EXISTS news(id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, created_at INTEGER NOT NULL)""")
        B.con.commit()
    B.init_db = init_db
    init_db()

    @B.tree.command(name="news", description="(Admin) Post a story to the website news feed")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def post_news(i: discord.Interaction, title: app_commands.Range[str, 1, 100],
                        text: app_commands.Range[str, 1, 1500]):
        if not B.is_admin(i):
            return await B.deny(i)
        B.ex("INSERT INTO news(guild_id,title,body,created_at) VALUES(?,?,?,?)",
             (i.guild.id, title, text, int(time.time())))
        await i.response.send_message("✅ Posted to the website.", ephemeral=True)

    old_hook = B.bot.setup_hook
    async def setup_hook():
        await old_hook()
        app = web.Application()
        app.add_routes([web.get("/", news), web.get("/cards", cards_page),
                        web.get(r"/card/{uid:\d+}.png", card_image), web.get("/fixtures", fixtures)])
        runner = web.AppRunner(app)
        await runner.setup()
        port = int(os.getenv("PORT", "8080"))
        await web.TCPSite(runner, "0.0.0.0", port).start()
        B.log.info("Website running on port %s", port)
    B.bot.setup_hook = setup_hook
