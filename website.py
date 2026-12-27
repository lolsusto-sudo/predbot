"""APL website. In bot.py, under h2h_league.setup(...):  import website / website.setup(sys.modules[__name__])
Optional files next to this one: logo.png, stadium.jpg. Optional .env values: PORT, DISCORD_INVITE."""
import html, os, time
from datetime import datetime
from pathlib import Path

import discord
from discord import app_commands
from aiohttp import web

import h2h_league as H

B = None
HERE = Path(__file__).parent
CARDS = {}    # uid -> (made_at, png)
PEOPLE = {}   # uid -> (fetched_at, name, avatar url)
e = html.escape

CURSOR = ("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='26' height='26'%3E"
          "%3Cpath d='M3 2l19 9-8 3-3 8z' fill='%23f5c542' stroke='%23000' stroke-width='1.5'/%3E%3C/svg%3E\") 3 2")

PITCH = 'url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 1200 500\' preserveAspectRatio=\'xMidYMax slice\'%3E%3Cpath d=\'M240 0h45L-800 500H-1000z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M285 0h45L-600 500H-800z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M330 0h45L-400 500H-600z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M375 0h45L-200 500H-400z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M420 0h45L0 500H-200z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M465 0h45L200 500H0z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M510 0h45L400 500H200z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M555 0h45L600 500H400z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M600 0h45L800 500H600z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M645 0h45L1000 500H800z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M690 0h45L1200 500H1000z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M735 0h45L1400 500H1200z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M780 0h45L1600 500H1400z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M825 0h45L1800 500H1600z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M870 0h45L2000 500H1800z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M915 0h45L2200 500H2000z\' fill=\'%23155a2c\'/%3E%3Cg fill=\'none\' stroke=\'%23ffffff\' stroke-opacity=\'.35\' stroke-width=\'3\'%3E%3Cpath d=\'M300 30H900L1150 480H50zM172 260H1028\'/%3E%3Cellipse cx=\'600\' cy=\'260\' rx=\'150\' ry=\'60\'/%3E%3Cpath d=\'M500 30L470 110H730L700 30M360 480L400 390H800L840 480\'/%3E%3C/g%3E%3C/svg%3E")'

CSS = """
:root{--gold:#f5c542;--line:#6b5518;--panel:#10130f;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:#050805;color:#fff;font:16px/1.5 Barlow,sans-serif}
body::before{content:"";position:fixed;inset:0;z-index:-1;background:linear-gradient(45deg,#f5c542 0 2%,transparent 2% 3%,#1d7a3e 3% 5%,transparent 5%),linear-gradient(-45deg,#f5c542 0 2%,transparent 2% 3%,#1d7a3e 3% 5%,transparent 5%),linear-gradient(#050805 25%,#05080599 65%,#05080555),url(/pitch.jpg) center/cover,PITCH bottom/100% 75% no-repeat,#050805}
a{color:inherit;text-decoration:none}a:focus-visible,summary:focus-visible{outline:2px solid var(--gold)}
.top{position:sticky;top:0;z-index:5;background:#050605;border-bottom:2px solid var(--line);display:flex;gap:28px;justify-content:safe center;overflow-x:auto;white-space:nowrap;padding:0 16px}
.top a{padding:16px 2px;border-bottom:3px solid transparent}.top a:hover{color:var(--gold)}.top a[aria-current]{color:var(--gold);border-color:var(--gold)}
.hero{display:flex;flex-wrap:wrap;gap:24px;align-items:center;justify-content:center;padding:36px 16px 56px;border-bottom:2px solid var(--gold);
background:linear-gradient(115deg,#f5c54255 0 4%,transparent 4% 96%,#f5c54255 96%),linear-gradient(#000a,#000c),url(/stadium.jpg) center/cover,radial-gradient(ellipse at top,#14502e,#050805 70%)}
.hero img{width:min(240px,60vw)}
h1,h2,h3,.big{font-family:'Barlow Condensed',sans-serif;line-height:1.05;margin:0}
h1{font-size:clamp(2.6rem,7vw,5rem);font-style:italic;text-align:center;text-transform:uppercase}
h1 span{display:block;background:linear-gradient(#fff3b0,#f5c542 50%,#a97c12);-webkit-background-clip:text;background-clip:text;color:transparent;padding-right:.1em}
.motto{text-align:center;letter-spacing:.35em;font-size:.9rem}
.tabs{display:flex;width:max-content;max-width:95%;margin:-26px auto 0;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:6px}
.tabs a{padding:8px 20px;border-radius:9px}.tabs a[aria-current]{background:var(--gold);color:#000;font-weight:600}
main{max-width:1100px;margin:auto;padding:24px 16px 60px}main>h2{font-size:2.2rem;border-bottom:1px solid var(--line);margin-bottom:20px}
.grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(180px,1fr))}
.card{text-align:center;transition:transform .2s}.card:hover{transform:translateY(-6px)}.card img{width:100%;display:block}
.big{font-size:2.4rem}.stats{display:flex;justify-content:space-around;font-size:.75rem}.stats b{display:block;font-size:1.1rem}
.news{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
article{background:var(--panel);border:1px solid var(--line);border-top:4px solid var(--gold);border-radius:10px;padding:18px;overflow-wrap:anywhere}
article:first-child{grid-column:1/-1;background:linear-gradient(120deg,#2b2308,var(--panel) 65%)}article:first-child h3{font-size:2.4rem}article h3{font-size:1.6rem;margin:8px 0}
.tag{color:var(--gold);font-weight:600}small{opacity:.65}
.days{columns:3 290px}details{break-inside:avoid;background:var(--panel);border:1px solid var(--line);border-radius:8px;margin-bottom:8px}
summary{display:flex;justify-content:space-between;padding:10px 14px;font-weight:600}
.match{display:grid;grid-template-columns:1fr 60px 1fr;text-align:center;padding:8px;border-top:1px solid #ffffff14}.match b{color:var(--gold)}
.pick{display:flex;justify-content:space-between;gap:12px;padding:8px 14px;border-top:1px solid #ffffff14}.pick b{color:var(--gold)}
.grid+.table{margin-top:24px}
.Live{color:#ff5b5b}.table{overflow-x:auto}table{width:100%;border-collapse:collapse}td,th{padding:10px;border-bottom:1px solid var(--line);text-align:center}td:nth-child(2),th:nth-child(2){text-align:left}
.hero,main>*,.card,article{animation:in .5s ease both}.card:nth-child(2n),article:nth-child(2n){animation-delay:.1s}.card:nth-child(3n){animation-delay:.18s}
.load{position:fixed;top:0;left:0;height:3px;width:100%;z-index:9;background:var(--gold);transform-origin:left;animation:load .7s ease forwards}
@keyframes in{from{opacity:0;translate:0 14px}}@keyframes load{from{transform:scaleX(0)}80%{opacity:1}to{opacity:0}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}.load{display:none}}
@media(pointer:fine){body,summary{cursor:CUR,auto}a,a *,summary,summary *{cursor:CUR,pointer}}
""".replace("CUR", CURSOR).replace("PITCH", PITCH)

NAV = (("/", "Home"), ("/news", "News"), ("/cards", "Player Cards"), ("/fixtures", "H2H Fixtures"), ("/leaderboard", "Leaderboard"),
       ("/totw", "TOTW"), ("/ballon", "Ballon d'Or"), ("/reveal", "Reveal"))


def guild():
    gid = int(B.GUILD_ID) if B.GUILD_ID else 0
    return B.bot.get_guild(gid) or (B.bot.guilds[0] if B.bot.guilds else None)


async def person(g, uid):
    hit = PEOPLE.get(uid)
    if not hit or time.time() - hit[0] > 600:
        name, member = await B.resolve_member(g, uid)
        url = str(member.display_avatar.with_size(256).url) if member else "https://cdn.discordapp.com/embed/avatars/0.png"
        hit = PEOPLE[uid] = (time.time(), name or "Player", url)
    return hit[1], hit[2]


def page(path, title, body):
    def links(items):
        return "".join(f'<a href="{u}"{" aria-current=page" if u == path else ""}>{t}</a>' for u, t in items)
    invite = os.getenv("DISCORD_INVITE", "")
    join = f'<a href="{e(invite)}">Join Discord</a>' if invite else ""
    logo = '<img src="/logo.png" alt="APL logo">' if (HERE / "logo.png").exists() else ""
    return web.Response(content_type="text/html", text=f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · APL</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:ital,wght@0,700;1,700&display=swap" rel="stylesheet">
<style>{CSS}</style><div class="load"></div><nav class="top">{links(NAV)}{join}</nav>
<header class="hero">{logo}<div><h1>Astrals <span>Prediction League</span></h1><div class="motto">PREDICT • COMPETE • WIN</div></div></header>
<nav class="tabs">{links(NAV[1:4])}</nav><main><h2>{title}</h2>{body}</main></html>""")


async def stories(g):
    items = [(n["created_at"], "Announcement", n["title"], n["body"])
             for n in B.q("SELECT * FROM news WHERE guild_id=? ORDER BY id DESC LIMIT 20", (g.id,))]
    for t in B.q("SELECT * FROM trophies WHERE guild_id=? ORDER BY id DESC LIMIT 10", (g.id,)):
        who, _ = await person(g, t["user_id"])
        items.append((t["created_at"], "Trophy", f"{who} wins {t['name']}", f"Season {t['season']}"))
    for md in B.q("""SELECT d.*, MAX(m.kickoff) t FROM matchdays d JOIN matches m ON m.matchday_id=d.id
                     WHERE d.guild_id=? AND d.status='done' GROUP BY d.id ORDER BY t DESC LIMIT 10""", (g.id,)):
        text = "\n".join(f"{m['home']} {m['home_goals']}-{m['away_goals']} {m['away']}"
                         for m in B.q("SELECT * FROM matches WHERE matchday_id=? ORDER BY idx", (md["id"],)))
        star = B.q1("SELECT * FROM motm WHERE matchday_id=?", (md["id"],))
        if star:
            who, _ = await person(g, star["user_id"])
            text += f"\nMan of the Match: {who}, {star['points']} pts"
        items.append((md["t"], "Results", f"{B.COMPS[md['competition']]['label']} matchday {md['number']}", text))
    return sorted(items, key=lambda x: -x[0])


def feed(items):
    cards = "".join(f'<article><span class="tag">{tag}</span><h3>{e(head)}</h3><p>{e(text).replace(chr(10), "<br>")}</p>'
                    f'<small>{datetime.fromtimestamp(t, B.TZ):%d %b %Y}</small></article>' for t, tag, head, text in items)
    return f'<div class="news">{cards}</div>' if cards else "<p>No news yet. Admins can post with /news.</p>"


async def news(request):
    g = guild()
    items = await stories(g) if g else []
    home = request.path == "/"
    return page(request.path, "Latest news" if home else "News", feed(items[:5 if home else 30]))


async def cards_page(request):
    g, out = guild(), ""
    if g:
        for c in B.q("SELECT * FROM clubs WHERE guild_id=? AND president_id IS NOT NULL ORDER BY code", (g.id,)):
            name, _ = await person(g, c["president_id"])
            out += mcard(g, c["president_id"], name)
    return page("/cards", "Player Cards", f'<div class="grid">{out}</div>' if out else "<p>No players yet.</p>")


async def fixtures(request):
    g = guild()
    season = B.get_season(g.id) if g else 1
    schedule = H.schedule_for(g.id, season) if g else None
    if not schedule:
        return page("/fixtures", "H2H Fixtures", "<p>No schedule yet. An admin can use /makeschedule.</p>")
    posted = {m["number"]: m for m in B.q("""SELECT * FROM matchdays WHERE guild_id=? AND competition='league'
                                             AND season=? AND status!='cancelled' ORDER BY id""", (g.id, season))}
    out = ""
    for n, pairs in enumerate(schedule, 1):
        md, scores, status = posted.get(n), None, "Upcoming"
        if md and md["status"] == "done":
            scores, status = H.scores_of(md["id"]), "Completed"
        elif md:
            first = B.q1("SELECT MIN(kickoff) k FROM matches WHERE matchday_id=?", (md["id"],))["k"]
            status = "Live" if first <= time.time() else "Open"
        rows = "".join(
            f'<div class="match"><span>{e(H.name_of(g.id, a))}</span>'
            f'<b>{f"{scores.get(a, 0)} - {scores.get(b, 0)}" if scores is not None else "vs"}</b>'
            f'<span>{e(H.name_of(g.id, b))}</span></div>' for a, b in pairs)
        out += f'<details><summary>Matchday {n}<small class="{status}">{status}</small></summary>{rows}</details>'
    return page("/fixtures", "H2H Fixtures", f'<div class="days">{out}</div>')


async def leaderboard(request):
    g, rows = guild(), ""
    if g:
        for n, r in enumerate(B.standings(g.id, "league", B.get_season(g.id)), 1):
            rows += f"<tr><td>{n}</td><td>{e(H.name_of(g.id, r['role_id']))}</td><td><b>{r['pts']}</b></td></tr>"
    return page("/leaderboard", "Leaderboard", f'<div class="table"><table><tr><th>#</th><th>Club</th><th>Points</th></tr>{rows}</table></div>')


def mcard(g, uid, name, stats=()):
    extra = "".join(f"<span><b>{v}</b>{k}</span>" for k, v in stats)
    return (f'<div class="card"><img loading="lazy" src="/card/{uid}.png" alt="Card of {e(name)}">'
            f'<div class="stats">{extra}</div></div>')


async def card_image(request):
    g, uid = guild(), int(request.match_info["uid"])
    made, data = CARDS.get(uid, (0, None))
    if time.time() - made > 600:
        member = (await B.resolve_member(g, uid))[1] if g else None
        if not member:
            raise web.HTTPNotFound()
        season = B.get_season(g.id)
        club = B.member_club(member)
        rid = club["role_id"] if club else None
        mine = B.club_stats_all(g.id, season).get(rid, {})
        rank = next((n for n, r in enumerate(B.ballon_rows(g.id, season), 1) if r["uid"] == uid), None)
        file, _ = await B.make_card_file(
            g, uid, club["code"] if club else "APL", B.club_rating(g.id, rid) if rid else B.RATING_MIN,
            subtitle=f"Ballon d'Or #{rank}" if rank else f"{B.LEAGUE_NAME} Season {season}",
            stats=[("Points", mine.get("league", 0) + mine.get("tourn", 0)), ("Spot-ons", mine.get("so", 0)),
                   ("Trophies", B.club_stats_all(g.id).get(rid, {}).get("trophies", 0))])
        data = file.fp.read()
        CARDS[uid] = (time.time(), data)
    return web.Response(body=data, content_type="image/png")


async def totw(request):
    g, out, title = guild(), "", "Team of the Week"
    md = g and B.q1("""SELECT * FROM matchdays WHERE guild_id=? AND competition='league' AND season=?
                       AND status='done' ORDER BY id DESC LIMIT 1""", (g.id, B.get_season(g.id)))
    if md:
        title += f" • Matchday {md['number']}"
        players = {}
        for p in B.finished_picks(g.id):
            if p["md"] == md["id"]:
                x = players.setdefault(p["user_id"], [0, 0])
                x[0] += p["points"]
                x[1] += p["so"]
        top = sorted(players.items(), key=lambda x: (-x[1][0], -x[1][1], x[0]))[:3]
        for n, (uid, (pts, so)) in enumerate([t for t in top if t[1][0] > 0], 1):
            name, _ = await person(g, uid)
            out += mcard(g, uid, name, (("Rank", n), ("Points", pts), ("Spot-ons", so)))
    return page("/totw", title, f'<div class="grid">{out}</div>' if out else "<p>No Team of the Week yet.</p>")


async def ballon(request):
    g, podium, rest = guild(), "", ""
    for n, r in enumerate(B.ballon_rows(g.id, B.get_season(g.id))[:10] if g else [], 1):
        name, _ = await person(g, r["uid"])
        if n <= 3:
            podium += mcard(g, r["uid"], name, (("Rank", n), ("Points", r["pts"]), ("Trophies", r["n"])))
        else:
            rest += f"<tr><td>{n}</td><td>{e(name)}</td><td>{r['n']}</td><td><b>{r['pts']}</b></td></tr>"
    body = f'<div class="grid">{podium}</div>' if podium else "<p>No Ballon d'Or points yet.</p>"
    if rest:
        body += f'<div class="table"><table><tr><th>#</th><th>Player</th><th>Trophies</th><th>Points</th></tr>{rest}</table></div>'
    return page("/ballon", "Ballon d'Or Top 10", body)


async def reveal(request):
    g, out = guild(), ""
    if g:
        # only matches whose prediction deadline has passed, so nobody can copy
        matches = B.q("""SELECT m.*, d.number, d.competition FROM matches m JOIN matchdays d ON d.id=m.matchday_id
                         WHERE d.guild_id=? AND d.status!='cancelled' AND m.kickoff<=?
                         ORDER BY m.kickoff DESC LIMIT 15""", (g.id, int(time.time()) + B.DEADLINE_MIN * 60))
        for n, m in enumerate(matches):
            rows = "".join(
                f'<div class="pick"><span>{e(H.name_of(g.id, p["role_id"]))}</span><b>{B.fmt_pred(p).replace("`", "")}</b></div>'
                for p in B.q("SELECT * FROM predictions WHERE match_id=?", (m["id"],)))
            score = f" {m['home_goals']}-{m['away_goals']} " if m["home_goals"] is not None else " vs "
            out += (f'<details{" open" if n == 0 else ""}><summary>{e(m["home"] + score + m["away"])}'
                    f'<small>{B.COMPS[m["competition"]]["label"]} MD{m["number"]}</small></summary>'
                    f'{rows or "<div class=pick>Nobody locked in.</div>"}</details>')
    return page("/reveal", "Prediction Reveal", out or "<p>Picks appear here once predictions lock.</p>")


async def image(request):
    path = HERE / request.path.lstrip("/")
    if not path.exists():
        raise web.HTTPNotFound()
    return web.FileResponse(path)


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
        B.ex("INSERT INTO news(guild_id,title,body,created_at) VALUES(?,?,?,?)", (i.guild.id, title, text, int(time.time())))
        await i.response.send_message("✅ Posted to the website.", ephemeral=True)

    old_hook = B.bot.setup_hook
    async def setup_hook():
        await old_hook()
        app = web.Application()
        app.add_routes([web.get("/", news), web.get("/news", news), web.get("/cards", cards_page),
                        web.get("/fixtures", fixtures), web.get("/leaderboard", leaderboard),
                        web.get("/totw", totw), web.get("/ballon", ballon), web.get("/reveal", reveal),
                        web.get("/logo.png", image), web.get("/pitch.jpg", image),
                        web.get(r"/card/{uid:\d+}.png", card_image), web.get("/stadium.jpg", image)])
        runner = web.AppRunner(app)
        await runner.setup()
        port = int(os.getenv("PORT", "8080"))
        await web.TCPSite(runner, "0.0.0.0", port).start()
        B.log.info("Website running on port %s", port)
    B.bot.setup_hook = setup_hook
