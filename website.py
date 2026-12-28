"""APL website. In bot.py, under h2h_league.setup(...):  import website / website.setup(sys.modules[__name__])
Optional files next to this one: logo.png, stadium.jpg. Optional .env values: PORT, DISCORD_INVITE."""
import html, io, json, os, time
from datetime import datetime, timedelta
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import tasks
from PIL import Image
from aiohttp import web, ClientSession, ClientTimeout

import h2h_league as H

B = None
HERE = Path(__file__).parent
CARDS = {}    # uid -> (made_at, png)
PEOPLE = {}   # uid -> (fetched_at, name, avatar url)
e = html.escape

CURSOR = ("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='26' height='26'%3E"
          "%3Cpath d='M3 2l19 9-8 3-3 8z' fill='%23f5c542' stroke='%23000' stroke-width='1.5'/%3E%3C/svg%3E\") 3 2")

PITCH = 'url("data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 1200 500\' preserveAspectRatio=\'xMidYMax slice\'%3E%3Cpath d=\'M240 0h45L-800 500H-1000z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M285 0h45L-600 500H-800z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M330 0h45L-400 500H-600z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M375 0h45L-200 500H-400z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M420 0h45L0 500H-200z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M465 0h45L200 500H0z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M510 0h45L400 500H200z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M555 0h45L600 500H400z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M600 0h45L800 500H600z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M645 0h45L1000 500H800z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M690 0h45L1200 500H1000z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M735 0h45L1400 500H1200z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M780 0h45L1600 500H1400z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M825 0h45L1800 500H1600z\' fill=\'%23155a2c\'/%3E%3Cpath d=\'M870 0h45L2000 500H1800z\' fill=\'%230f4a23\'/%3E%3Cpath d=\'M915 0h45L2200 500H2000z\' fill=\'%23155a2c\'/%3E%3Cg fill=\'none\' stroke=\'%23ffffff\' stroke-opacity=\'.35\' stroke-width=\'3\'%3E%3Cpath d=\'M300 30H900L1150 480H50zM172 260H1028\'/%3E%3Cellipse cx=\'600\' cy=\'260\' rx=\'150\' ry=\'60\'/%3E%3Cpath d=\'M500 30L470 110H730L700 30M360 480L400 390H800L840 480\'/%3E%3C/g%3E%3C/svg%3E")'

INTRO = """<div id="intro" aria-hidden="true"><b>APL</b></div>
<script>(function(){var d=document.getElementById('intro'),seen=false,h=document.documentElement;
try{seen=sessionStorage.getItem('intro');sessionStorage.setItem('intro','1')}catch(x){}
h.classList.add(seen?'next':'first');
function done(){d.remove();h.classList.remove('first','next')}d.onclick=done;
d.addEventListener('animationend',function(v){if(v.target===d)done()})})()</script>"""

CSS = """
:root{--gold:#f5c542;--line:#6b5518;--panel:#10130f;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:#050805;color:#fff;font:16px/1.5 Barlow,sans-serif}
body::before{content:"";position:fixed;inset:0;z-index:-1;background:linear-gradient(#0003,#0003),url(/stadium.jpg) center bottom/cover,#070807}
a{color:inherit;text-decoration:none}a:focus-visible,summary:focus-visible{outline:2px solid var(--gold)}
.top{position:sticky;top:0;z-index:5;background:#050605;border-bottom:2px solid var(--line);display:flex;gap:28px;justify-content:safe center;overflow-x:auto;white-space:nowrap;padding:0 16px}
.top a{padding:16px 2px;border-bottom:3px solid transparent}.top a:hover{color:var(--gold)}.top a[aria-current]{color:var(--gold);border-color:var(--gold)}
.hero{display:flex;flex-wrap:wrap;gap:24px;align-items:center;justify-content:center;padding:36px 16px 56px;border-bottom:2px solid var(--gold);
background:linear-gradient(115deg,#f5c54255 0 4%,transparent 4% 96%,#f5c54255 96%),linear-gradient(#0001,#0004),url(/stadium.jpg) center 25%/cover,radial-gradient(ellipse at top,#14502e,#050805 70%)}
.hero img{width:min(240px,60vw)}
h1,h2,h3,.big{font-family:'Barlow Condensed',sans-serif;line-height:1.05;margin:0}
h1{font-size:clamp(2.6rem,7vw,5rem);font-style:italic;text-align:center;text-transform:uppercase}
h1 span{display:block;background:linear-gradient(#fff3b0,#f5c542 50%,#a97c12);-webkit-background-clip:text;background-clip:text;color:transparent;padding-right:.1em}
.motto{text-align:center;letter-spacing:.35em;font-size:.9rem}
.tabs{position:relative;z-index:2;display:flex;width:max-content;max-width:95%;margin:-26px auto 0;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:6px}
.tabs a{padding:8px 20px;border-radius:9px}.tabs a[aria-current]{background:var(--gold);color:#000;font-weight:600}
main{max-width:1100px;margin:auto;padding:24px 16px 60px}main>h2{font-size:2.2rem;border-bottom:1px solid var(--line);margin-bottom:20px}
.grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(180px,1fr))}
.card{text-align:center;padding:14px 12px 34px;background:linear-gradient(135deg,#1c1d16,#0a0b08 60%,#2a2208);border:2px solid var(--gold);clip-path:polygon(9% 0,91% 0,100% 8%,100% 86%,50% 100%,0 86%,0 8%);transition:transform .2s}
.card:hover{transform:translateY(-6px)}.who{display:flex;justify-content:space-between;align-items:center}
.who img{width:96px;height:96px;border-radius:50%;border:2px solid var(--gold);object-fit:cover}.big{font-size:2.4rem}
.card h3{font-size:1.3rem;border-block:1px solid var(--line);margin:10px 0;padding:5px;overflow-wrap:anywhere}
.stats{display:flex;justify-content:space-around;font-size:.75rem}.stats b{display:block;font-size:1.1rem}.foot{color:var(--gold);font-weight:600;margin-top:8px}
.news{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
article{background:var(--panel);border:1px solid var(--line);border-top:4px solid var(--gold);border-radius:10px;padding:18px;overflow-wrap:anywhere}
article:first-child{grid-column:1/-1;background:linear-gradient(120deg,#2b2308,var(--panel) 65%)}article:first-child h3{font-size:2.4rem}article h3{font-size:1.6rem;margin:8px 0}
.tag{color:var(--gold);font-weight:600}small{opacity:.65}
.days{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));align-items:start}.sub{color:var(--gold);margin-top:-12px}
.colhead{background:#1b1b17;border:1px solid #ffffff1c;border-radius:7px;padding:5px 14px;font-size:.8rem;text-transform:uppercase;margin-bottom:8px}
.md summary{list-style:none;align-items:center;gap:10px;text-transform:uppercase}.md summary::-webkit-details-marker{display:none}
.md summary::before{content:"▶";color:var(--gold)}.md summary span{flex:1}.md summary::after{content:"⌄";color:var(--gold)}.md[open] summary::after{content:"⌃"}
.md em{font:600 .68rem Barlow,sans-serif;border:1px solid #ffffff40;border-radius:20px;padding:1px 10px}.md em.Live::before{content:"● "}
.md.now{border-color:var(--gold);background:linear-gradient(90deg,#3a2f0c,var(--panel))}
details{break-inside:avoid;background:var(--panel);border:1px solid var(--line);border-radius:8px;margin-bottom:8px}
summary{display:flex;justify-content:space-between;padding:10px 14px;font-weight:600}
.match{display:grid;grid-template-columns:1fr 60px 1fr;text-align:center;padding:8px;border-top:1px solid #ffffff14}.match b{color:var(--gold)}
.pick{display:flex;justify-content:space-between;gap:12px;padding:8px 14px;border-top:1px solid #ffffff14}.pick b{color:var(--gold)}
.grid+.table{margin-top:24px}
.Live{color:#ff5b5b;background:#4a1212}.table{overflow-x:auto}table{width:100%;border-collapse:collapse}td,th{padding:10px;border-bottom:1px solid var(--line);text-align:center}td:nth-child(2),th:nth-child(2){text-align:left}
.hero,main>*,.card,article{animation:in .5s ease both}.card:nth-child(2n),article:nth-child(2n){animation-delay:.1s}.card:nth-child(3n){animation-delay:.18s}
.load{position:fixed;top:0;left:0;height:3px;width:100%;z-index:9;background:var(--gold);transform-origin:left;animation:load .7s ease forwards}
.dc{position:fixed;top:11px;right:14px;z-index:6;width:36px;height:36px;display:grid;place-items:center;border:1px solid var(--line);border-radius:50%;background:#050605;transition:box-shadow .2s,scale .2s}
.dc img{width:21px}.dc:hover{box-shadow:0 0 16px var(--gold);scale:1.1}
.top{padding-right:60px;padding-left:60px}
.card{position:relative;overflow:hidden}.card::after{content:"";position:absolute;inset:0;background:linear-gradient(115deg,transparent 40%,#ffe58a55 50%,transparent 60%);translate:-110% 0;pointer-events:none}
.card:hover::after{translate:110% 0;transition:translate .7s}
.dust{position:fixed;bottom:-8px;width:3px;height:3px;border-radius:50%;background:var(--gold);box-shadow:0 0 8px var(--gold);pointer-events:none;animation:rise linear infinite}
@keyframes rise{from{opacity:0}20%{opacity:.7}to{transform:translateY(-105vh);opacity:0}}
.podium{grid-template-columns:repeat(3,minmax(0,230px));justify-content:center;align-items:end}
.podium>a:nth-child(1){order:2;margin-bottom:44px}.podium>a:nth-child(2){order:1;margin-bottom:20px}.podium>a:nth-child(3){order:3}
.podium>a:nth-child(2) .card{border-color:#cfd6dd}.podium>a:nth-child(3) .card{border-color:#c98245}
@media(max-width:600px){.podium{grid-template-columns:minmax(0,230px)}.podium>a{order:0!important;margin:0!important}}
.spot{max-width:260px;margin:0 auto 24px}.h{margin:24px 0 12px}.boxes article:first-child{grid-column:auto}
.count{text-align:center;border:1px solid var(--gold);border-radius:12px;background:var(--panel);padding:16px}.count b{display:block;color:var(--gold);font-size:2rem}
select,button{font:inherit;background:var(--panel);color:#fff;border:1px solid var(--gold);border-radius:8px;padding:8px 12px;margin:0 4px 12px}
.days-nav{display:flex;gap:8px;overflow-x:auto}.days-nav a{border:1px solid var(--line);border-radius:20px;padding:6px 16px;white-space:nowrap}.days-nav a.on{background:var(--gold);color:#000}
.games article,.games article:first-child{margin-bottom:14px;padding:12px;background:var(--panel)}.games h3,.games article:first-child h3{font-size:1.4rem;margin:0 0 6px}
.game{display:grid;grid-template-columns:1fr 76px 1fr;align-items:center;gap:8px;padding:10px 0;border-top:1px solid #ffffff14}.game span:first-child{text-align:right}
.game img{width:24px;height:24px;object-fit:contain;vertical-align:middle}.game b{text-align:center;color:var(--gold)}.game b small{display:block;font-size:.7rem}
.form{display:inline-flex;gap:8px;vertical-align:middle}.form i{width:26px;height:26px;border-radius:5px;display:grid;place-items:center;font:700 .85rem Barlow,sans-serif}
.form .W{background:#00985f}.form .L{background:#dd3636}.form .D{background:#8b9198}.form i:last-child{box-shadow:0 5px 0 -2px #fff}
.shelf{display:flex;flex-wrap:wrap;justify-content:center;row-gap:24px}.shelf figure{width:150px;margin:0;text-align:center;border-bottom:12px solid #8a6412;box-shadow:0 10px 14px -8px #000}
.shelf span{font-size:4.5rem;filter:drop-shadow(0 0 14px #f5c54299)}.shelf figcaption{padding:4px 6px 10px;font-size:.85rem}.shelf b{display:block;color:var(--gold)}
@keyframes in{from{opacity:0;translate:0 14px}}@keyframes load{from{transform:scaleX(0)}80%{opacity:1}to{opacity:0}}
#intro{position:fixed;inset:0;z-index:20;display:grid;place-items:center;background:linear-gradient(105deg,#7a5608,#f5c542 35%,#fff3b0 50%,#f5c542 65%,#7a5608);animation:wipe .9s 2.3s cubic-bezier(.7,0,.3,1) forwards}
#intro b{font:italic 700 clamp(6rem,24vw,15rem) 'Barlow Condensed',sans-serif;color:#0a0b08;padding:0 .1em;animation:appear 1s .3s both}
@keyframes appear{from{opacity:0;scale:.7;translate:-60px}}
@keyframes wipe{from{clip-path:polygon(0 0,130% 0,100% 100%,0 100%)}to{clip-path:polygon(130% 0,130% 0,100% 100%,100% 100%)}}
.next #intro{animation-duration:.6s;animation-delay:0s}.next #intro b{display:none}
html.first .hero,html.first main>*,html.first .card,html.first article{animation-delay:2.6s}
@media(prefers-reduced-motion:reduce){#intro{display:none}*{animation:none!important;transition:none!important}.load{display:none}}
@media(pointer:fine){body,summary{cursor:CUR,auto}a,a *,summary,summary *{cursor:CUR,pointer}}
""".replace("CUR", CURSOR).replace("PITCH", PITCH)

NAV = (("/", "Home"), ("/news", "News"), ("/matches", "Matches"), ("/cards", "Player Cards"), ("/fixtures", "H2H Fixtures"), ("/leaderboard", "Leaderboard"),
       ("/totw", "TOTW"), ("/ballon", "Ballon d'Or"), ("/reveal", "Reveal"),
       ("/compare", "Compare"), ("/fame", "Hall of Fame"), ("/rules", "Rules"))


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
    invite = os.getenv("DISCORD_INVITE", "https://discord.gg/officialapl")
    join = (f'<a class="dc" href="{e(invite)}" target="_blank" rel="noopener" title="Join our Discord">'
            f'<img src="https://cdn.simpleicons.org/discord/f5c542" alt="Join our Discord"></a>')
    logo = '<img src="/logo.png" alt="APL logo">' if (HERE / "logo.png").exists() else ""
    return web.Response(content_type="text/html", text=f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · APL</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:ital,wght@0,700;1,700&display=swap" rel="stylesheet">
<style>{CSS}</style>{INTRO}<div class="load"></div><nav class="top">{links(NAV)}</nav>{join}
<header class="hero">{logo}<div><h1>Astrals <span>Prediction League</span></h1><div class="motto">PREDICT • COMPETE • WIN</div></div></header>
<nav class="tabs">{links([x for x in NAV if x[0] in ("/news", "/cards", "/fixtures")])}</nav><main><h2>{title}</h2>{body}</main>{JS}</html>""")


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
    return page(request.path, "Latest news" if home else "News", (await highlights(g) if home and g else "") + feed(items[:5 if home else 30]))


async def cards_page(request):
    g, out = guild(), ""
    if g:
        season = B.get_season(g.id)
        table = {r["role_id"]: r for r in B.standings(g.id, "league", season)}
        picks = B.finished_picks(g.id, season)
        for c in B.q("SELECT * FROM clubs WHERE guild_id=? AND president_id IS NOT NULL ORDER BY code", (g.id,)):
            name, avatar = await person(g, c["president_id"])
            row = table.get(c["role_id"])
            out += mcard(g, c["president_id"], name, avatar, (
                ("Predictions", sum(p["role_id"] == c["role_id"] for p in picks)),
                ("Wins", row["w"] if row and "w" in row.keys() else 0), ("Points", row["pts"] if row else 0)))
    return page("/cards", "Player Cards", f'<div class="grid">{out}</div>' if out else "<p>No players yet.</p>")


async def fixtures(request):
    g = guild()
    season = B.get_season(g.id) if g else 1
    schedule = H.schedule_for(g.id, season) if g else None
    if not schedule:
        return page("/fixtures", "H2H Fixtures", "<p>No schedule yet. An admin can use /makeschedule.</p>")
    posted = {m["number"]: m for m in B.q("""SELECT * FROM matchdays WHERE guild_id=? AND competition='league'
                                             AND season=? AND status!='cancelled' ORDER BY id""", (g.id, season))}
    bars = []
    current = next((n for n in range(1, len(schedule) + 1) if n not in posted or posted[n]["status"] != "done"), None)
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
        bars.append(f'<details class="md{" now" if n == current else ""}"><summary><span>Matchday {n}</span>'
                    f'<em class="{status}">{status}</em></summary>{rows}</details>')
    size, cols = -(-len(bars) // 3), ""
    for k in range(0, len(bars), size):
        cols += f'<div><div class="colhead">Matchdays {k + 1} to {min(k + size, len(bars))}</div>{"".join(bars[k:k + size])}</div>'
    return page("/fixtures", "H2H Fixtures", f'<p class="sub">Head-to-head schedule, matchdays 1 to {len(bars)}</p><div class="days">{cols}</div>')


async def leaderboard(request):
    g, rows = guild(), ""
    if g:
        for n, r in enumerate(B.standings(g.id, "league", B.get_season(g.id)), 1):
            rows += f"<tr><td>{n}</td><td>{e(H.name_of(g.id, r['role_id']))}</td><td>{form_dots(g, r['role_id'])}</td><td><b>{r['pts']}</b></td></tr>"
    return page("/leaderboard", "Leaderboard", f'<div class="table"><table><tr><th>#</th><th>Club</th><th>Form</th><th>Points</th></tr>{rows}</table></div>')


def mcard(g, uid, name, avatar, stats):
    club = B.q1("SELECT * FROM clubs WHERE guild_id=? AND president_id=? ORDER BY code", (g.id, uid))
    ovr, code = (B.club_rating(g.id, club["role_id"]), club["code"]) if club else (B.RATING_MIN, "APL")
    link = f'<a href="/club/{club["role_id"]}">' if club else "<a>"
    return (link + f'<div class="card"><div class="who"><div><div class="big">{ovr}</div>{e(code)}</div>'
            f'<img src="{e(avatar)}" alt=""></div><h3>{e(name)}</h3><div class="stats">'
            + "".join(f"<span><b>{v}</b>{k}</span>" for k, v in stats) + '</div><div class="foot">APL</div></div></a>')


def weekly_top(g):
    """Top 3 players by League points from matches kicked off in the past 7 days."""
    league = {r["id"] for r in B.q("SELECT id FROM matchdays WHERE guild_id=? AND competition='league'", (g.id,))}
    players, since = {}, time.time() - 7 * 86400
    for p in B.finished_picks(g.id):
        if p["md"] in league and p["kickoff"] >= since:
            x = players.setdefault(p["user_id"], {"pts": 0, "so": 0, "role_id": p["role_id"]})
            x["pts"] += p["points"]
            x["so"] += p["so"]
    top = sorted(players.items(), key=lambda x: (-x[1]["pts"], -x[1]["so"], x[0]))[:3]
    return [t for t in top if t[1]["pts"] > 0]


async def totw(request):
    g, out = guild(), ""
    for n, (uid, p) in enumerate(weekly_top(g) if g else [], 1):
        name, avatar = await person(g, uid)
        out += mcard(g, uid, name, avatar, (("Rank", n), ("Points", p["pts"]), ("Spot-ons", p["so"])))
    return page("/totw", "Team of the Week • past 7 days",
                f'<div class="grid">{out}</div>' if out else "<p>No points in the past 7 days.</p>")


async def send_weekly_totw(g):
    """Sundays from 20:00 Polish time, once a week. Each winning club gets +1 overall."""
    now = datetime.now(B.TZ)
    key = "totw_week:%d-%d" % now.isocalendar()[:2]
    channel = B.find_channel(g, B.MOTM_CHANNEL)
    if now.weekday() != 6 or now.hour < 20 or not channel or B.q1(
            "SELECT 1 FROM settings WHERE guild_id=? AND key=?", (g.id, key)):
        return
    top = weekly_top(g)
    if not top:
        return
    B.set_setting(g.id, key, 1)
    for rid in {p["role_id"] for _, p in top}:
        if B.club_rating(g.id, rid) < B.RATING_MAX:
            B.ex("INSERT OR REPLACE INTO club_ratings VALUES(?,?,?)", (g.id, rid, B.club_base(g.id, rid) + 1))
    images, lines = [], []
    for n, (uid, p) in enumerate(top, 1):
        ovr = B.club_rating(g.id, p["role_id"])
        club = B.registered_club(g.id, p["role_id"])
        code = club["code"] if club else "APL"
        file, _ = await B.make_card_file(g, uid, code, ovr)
        im = Image.open(file.fp).convert("RGBA")
        images.append(im.resize((round(im.width * 500 / im.height), 500)))
        lines.append(f"{B.rank_icon(n)} <@{uid}> · {code} · **{p['pts']} pts** · {ovr} OVR")
    sheet = Image.new("RGBA", (sum(i.width + 20 for i in images) + 20, 540), (24, 26, 32, 255))
    x = 20
    for im in images:
        sheet.alpha_composite(im, (x, 20))
        x += im.width + 20
    buf = io.BytesIO()
    sheet.save(buf, "PNG")
    buf.seek(0)
    emb = discord.Embed(title="⭐ TEAM OF THE WEEK • past 7 days", description="\n".join(lines), color=0xF5C542)
    emb.set_image(url="attachment://totw.png")
    await channel.send(embed=emb, file=discord.File(buf, filename="totw.png"))


@tasks.loop(minutes=5)
async def weekly_loop():
    try:
        g = guild()
        if g:
            await send_weekly_totw(g)
    except Exception:
        B.log.exception("Weekly TOTW failed")


@weekly_loop.before_loop
async def wait_ready():
    await B.bot.wait_until_ready()


async def ballon(request):
    g, podium, rest = guild(), "", ""
    for n, r in enumerate(B.ballon_rows(g.id, B.get_season(g.id))[:10] if g else [], 1):
        name, avatar = await person(g, r["uid"])
        if n <= 3:
            podium += mcard(g, r["uid"], name, avatar, (("Rank", n), ("Points", r["pts"]), ("Trophies", r["n"])))
        else:
            rest += f"<tr><td>{n}</td><td>{e(name)}</td><td>{r['n']}</td><td><b>{r['pts']}</b></td></tr>"
    body = f'<div class="grid podium">{podium}</div>' if podium else "<p>No Ballon d'Or points yet.</p>"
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


def clubs(g):
    return B.q("SELECT * FROM clubs WHERE guild_id=? ORDER BY code", (g.id,))


def table(head, rows):
    cells = lambda r, t: "".join(f"<{t}>{c}</{t}>" for c in r)
    return f'<div class="table"><table><tr>{cells(head, "th")}</tr>' + "".join(f"<tr>{cells(r, 'td')}</tr>" for r in rows) + "</table></div>"


def club_numbers(g, rid):
    season = B.get_season(g.id)
    st = B.club_card_stats(g.id, rid, season)
    pts = next((r["pts"] for r in B.standings(g.id, "league", season) if r["role_id"] == rid), 0)
    return [("Overall", B.club_rating(g.id, rid)), ("League points", pts)] + [
        (label, B.show(st[k])) for label, k in (("Accuracy", "ACC"), ("Spot-on rate", "SPT"), ("Boldness", "BLD"),
                                                ("Consistency", "CON"), ("Clutch", "CLT"), ("Form", "FRM"))]


def form_dots(g, rid):
    """Last 5 head-to-head results, oldest first."""
    season = B.get_season(g.id)
    schedule = H.schedule_for(g.id, season) or []
    out = []
    for md in B.q("""SELECT id, number FROM matchdays WHERE guild_id=? AND competition='league' AND season=?
                     AND status='done' ORDER BY number""", (g.id, season)):
        if not 1 <= md["number"] <= len(schedule):
            continue
        scores = H.scores_of(md["id"])
        for a, b in schedule[md["number"] - 1]:
            if rid in (a, b):
                mine, theirs = scores.get(rid, 0), scores.get(b if rid == a else a, 0)
                out.append("W" if mine > theirs else "L" if mine < theirs else "D")
    return '<span class="form">' + "".join(f'<i class="{r}">{r}</i>' for r in out[-5:]) + "</span>" if out else "-"


async def highlights(g):
    out, now = "", int(time.time())
    k = B.q1("""SELECT MIN(m.kickoff) k FROM matches m JOIN matchdays d ON d.id=m.matchday_id
                WHERE d.guild_id=? AND d.status='open' AND m.kickoff>?""", (g.id, now + B.DEADLINE_MIN * 60))["k"]
    if k:
        out += f'<div class="count">Predictions lock in <b data-until="{k - B.DEADLINE_MIN * 60}"></b></div>'
    top = weekly_top(g)
    if top:
        uid, p = top[0]
        name, avatar = await person(g, uid)
        out += ('<h2 class="h">Player of the week</h2><div class="spot">'
                + mcard(g, uid, name, avatar, (("Points", p["pts"]), ("Spot-ons", p["so"]))) + "</div>")
    return out


def shelf(won):
    cups = "".join(f'<figure><span>🏆</span><figcaption><b>{e(t["name"])}</b>Season {t["season"]}</figcaption></figure>' for t in won)
    return f'<div class="shelf">{cups}</div>' if cups else "<p>The shelf is empty for now.</p>"


async def profile(request):
    g, rid = guild(), int(request.match_info["rid"])
    club = g and B.registered_club(g.id, rid)
    if not club:
        raise web.HTTPNotFound()
    boxes = "".join(f"<article><h3>{v}</h3>{k}</article>" for k, v in club_numbers(g, rid))
    form = B.matchday_history(g.id, rid, B.get_season(g.id))[-6:]
    won = B.q("SELECT * FROM trophies WHERE guild_id=? AND role_id=? ORDER BY id DESC", (g.id, rid))
    body = (f'<div class="news boxes">{boxes}</div><h2 class="h">Recent form</h2><p>{form_dots(g, rid)}</p>'
            + table(("Matchday", "Points"), [(e(h[2]), h[0]) for h in reversed(form)])
            + '<h2 class="h">Trophy cabinet</h2>' + shelf(won))
    return page("/club", e(H.name_of(g.id, rid)), body)


async def compare(request):
    g = guild()
    if not g:
        return page("/compare", "Compare", "<p>Starting up. Refresh soon.</p>")
    ids = [c["role_id"] for c in clubs(g)]
    pick = [next((i for i in ids if str(i) == request.query.get(k)), None) for k in ("a", "b")]
    def select(key, chosen):
        opts = "".join(f'<option value="{i}"{" selected" if i == chosen else ""}>{e(H.name_of(g.id, i))}</option>' for i in ids)
        return f'<select name="{key}">{opts}</select>'
    body = f'<form>{select("a", pick[0])} vs {select("b", pick[1])} <button>Compare</button></form>'
    if all(pick):
        left, right = club_numbers(g, pick[0]), club_numbers(g, pick[1])
        body += table((e(H.name_of(g.id, pick[0])), "", e(H.name_of(g.id, pick[1]))),
                      [(a[1], a[0], b[1]) for a, b in zip(left, right)])
    return page("/compare", "Compare clubs", body)


async def fame(request):
    g, out = guild(), ""
    for h in B.q("SELECT * FROM season_history WHERE guild_id=? ORDER BY season DESC", (g.id,)) if g else []:
        data = json.loads(h["summary"])
        lines = [f"{B.COMPS[c]['label']}: <b>{e(H.name_of(g.id, w['role_id']))}</b>"
                 for c, w in data.get("champions", {}).items()]
        if data.get("ballon"):
            name, _ = await person(g, data["ballon"][0]["uid"])
            lines.append(f"Ballon d'Or: <b>{e(name)}</b>")
        out += f'<article><h3>Season {h["season"]}</h3>{"<br>".join(lines)}</article>'
    return page("/fame", "Hall of Fame", f'<div class="news">{out}</div>' if out else "<p>The first champions are yet to be crowned.</p>")


async def rules(request):
    steps = (("Join", "Join our Discord and get a club role."),
             ("Predict", f"Use /lockin and give two scorelines per match with the same outcome. Picks lock {B.DEADLINE_MIN} minutes before kickoff."),
             ("Score", f"Spot-on score: {B.PTS_SPOT_ON} points. Correct draw: {B.PTS_DRAW}. Correct winner: {B.PTS_OUTCOME}."),
             ("Head-to-head", "Beat your opponent's matchday score for 3 table points. A draw gives 1."))
    return page("/rules", "Rules", '<div class="news">' + "".join(f"<article><h3>{a}</h3><p>{e(b)}</p></article>" for a, b in steps) + "</div>")


JS = """<script>(function(){
function tick(){document.querySelectorAll('[data-until]').forEach(function(x){var t=Math.max(0,x.dataset.until-Date.now()/1000|0);
x.textContent=(t/86400|0)+'d '+(t/3600%24|0)+'h '+(t/60%60|0)+'m '+(t%60)+'s'})}tick();setInterval(tick,1000);
if(matchMedia('(prefers-reduced-motion: reduce)').matches)return;
for(var i=0;i<28;i++){var d=document.createElement('i');d.className='dust';d.style.left=Math.random()*100+'%';
d.style.animationDuration=9+Math.random()*12+'s';d.style.animationDelay=-Math.random()*20+'s';document.body.appendChild(d)}
document.querySelectorAll('.big,.stats b,.boxes h3').forEach(function(x){var m=x.textContent.match(/^(\\d+)(%?)$/);if(!m)return;var s;
requestAnimationFrame(function f(now){s=s||now;var p=Math.min(1,(now-s)/900);x.textContent=Math.round(m[1]*p)+m[2];if(p<1)requestAnimationFrame(f)})});
if(matchMedia('(pointer: fine)').matches)document.querySelectorAll('.card').forEach(function(c){
c.onmousemove=function(v){var r=c.getBoundingClientRect();c.style.transform='perspective(600px) rotateY('+((v.clientX-r.left)/r.width-.5)*18+'deg) rotateX('+(.5-(v.clientY-r.top)/r.height)*18+'deg)'};
c.onmouseleave=function(){c.style.transform=''}})})()</script>"""


FEED = {"at": 0, "matches": None}


async def load_matches():
    """One request every 5 minutes at most, shared by all visitors."""
    key = os.getenv("FOOTBALL_DATA_KEY")
    if key and time.time() - FEED["at"] > 300:
        FEED["at"] = time.time()
        today = datetime.now(B.TZ).date()
        params = {"dateFrom": str(today - timedelta(days=2)), "dateTo": str(today + timedelta(days=5))}
        try:
            async with ClientSession(timeout=ClientTimeout(total=10)) as session:
                async with session.get("https://api.football-data.org/v4/matches", params=params,
                                       headers={"X-Auth-Token": key}) as res:
                    res.raise_for_status()
                    FEED["matches"] = (await res.json())["matches"]
        except Exception:
            B.log.exception("Could not load matches")
    return FEED["matches"]


async def matches_page(request):
    data = await load_matches()
    today = datetime.now(B.TZ).date()
    try:
        offset = max(-1, min(3, int(request.query.get("d", 0))))
    except ValueError:
        offset = 0
    day = today + timedelta(days=offset)
    tabs = "".join(f'<a href="/matches?d={n}"{" class=on" if n == offset else ""}>'
                   f'{ {-1: "Yesterday", 0: "Today", 1: "Tomorrow"}.get(n, f"{today + timedelta(days=n):%a %d}") }</a>'
                   for n in range(-1, 4))
    groups = {}
    for m in data or []:
        when = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00")).astimezone(B.TZ)
        if when.date() != day:
            continue
        state, full = m["status"], m["score"]["fullTime"]
        live = state in ("IN_PLAY", "PAUSED")
        middle = f"{full['home']} - {full['away']}" if full["home"] is not None else f"{when:%H:%M}"
        note = "Live" if live else {"FINISHED": "Full time", "TIMED": "", "SCHEDULED": ""}.get(state, state.title())
        side = lambda t: (f'<img src="{e(t.get("crest") or "")}" alt=""> {e(t.get("shortName") or t.get("name") or "TBD")}')
        groups.setdefault(m["competition"]["name"], []).append(
            f'<div class="game"><span>{side(m["homeTeam"])}</span><b>{middle}<small class="{"Live" if live else ""}">{note}</small></b>'
            f'<span>{side(m["awayTeam"])}</span></div>')
    body = "".join(f"<article><h3>{e(n)}</h3>{''.join(rows)}</article>" for n, rows in groups.items())
    if data is None:
        body = "<p>Matches are not set up yet, or the feed is unavailable.</p>"
    return page("/matches", "Matches", f'<p class="days-nav">{tabs}</p><div class="games">{body or "<p>No matches this day.</p>"}</div>'
                '<p><small>Times are Polish time. Scores may be delayed. Data: football-data.org</small></p>')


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

    async def no_matchday_totw(i, comp, md):   # TOTW is weekly now; MOTM still posts per matchday
        return None
    B.post_totw = no_matchday_totw

    old_hook = B.bot.setup_hook
    async def setup_hook():
        await old_hook()
        weekly_loop.start()
        app = web.Application()
        app.add_routes([web.get("/", news), web.get("/news", news), web.get("/cards", cards_page),
                        web.get("/fixtures", fixtures), web.get("/leaderboard", leaderboard),
                        web.get("/totw", totw), web.get("/ballon", ballon), web.get("/reveal", reveal),
                        web.get("/compare", compare), web.get("/fame", fame), web.get("/rules", rules), web.get("/matches", matches_page),
                        web.get(r"/club/{rid:\d+}", profile),
                        web.get("/logo.png", image), web.get("/pitch.jpg", image),
                         web.get("/stadium.jpg", image)])
        runner = web.AppRunner(app)
        await runner.setup()
        port = int(os.getenv("PORT", "8080"))
        await web.TCPSite(runner, "0.0.0.0", port).start()
        B.log.info("Website running on port %s", port)
    B.bot.setup_hook = setup_hook
          # ---- Walkout intro: paste at the very bottom of website.py ----
INTRO = """<div id="walk" aria-hidden="true">
<div class="tun">""" + "".join(f'<i style="animation-delay:{n * -.2:.1f}s"></i>' for n in range(8)) + """</div>
<div class="end"></div><u>PREDICT</u><u>COMPETE</u><u>WIN</u><div class="flash"></div>
<div class="rays"></div><div class="fc"><b>APL</b><span>Astrals Prediction League</span></div><small>Tap to skip</small></div>
<script>(function(){var d=document.getElementById('walk'),h=document.documentElement,seen;
try{seen=sessionStorage.getItem('intro');sessionStorage.setItem('intro','1')}
catch(x){seen=document.referrer.indexOf(location.origin)===0}
if(seen){d.remove();return}
h.classList.add('first');
function done(){d.remove();h.classList.remove('first')}d.onclick=done;
d.addEventListener('animationend',function(v){if(v.target===d)done()})})()</script>"""

CSS += """
#walk{position:fixed;inset:0;z-index:20;overflow:hidden;background:#000;animation:out .5s 4.5s forwards}
#walk>*,.tun i{position:absolute}
#walk>:not(small){left:50%;top:50%;translate:-50% -50%}
.tun{width:0;height:0;animation:gone .1s 2.3s forwards}
.tun i{left:-30vmax;top:-30vmax;width:60vmax;height:60vmax;border:1.4vmax solid #f5c542;border-bottom:0;border-radius:50% 50% 0 0;box-shadow:0 0 4vmax #f5c542,inset 0 0 4vmax #f5c542;opacity:0;animation:rush 1.6s cubic-bezier(.6,0,1,.6) infinite}
#walk>.end{width:60vmax;height:60vmax;border-radius:50%;background:radial-gradient(#fff,#fff3b0 12%,#f5c54266 30%,transparent 65%);animation:near 2.3s ease-in both}
#walk u{font:italic 700 clamp(3.5rem,15vw,9rem) 'Barlow Condensed',sans-serif;text-decoration:none;text-shadow:0 0 30px #000,0 0 12px #000;opacity:0;animation:word .65s forwards}
#walk u:nth-of-type(1){animation-delay:.2s}#walk u:nth-of-type(2){animation-delay:.85s}#walk u:nth-of-type(3){animation-delay:1.5s}
#walk>.flash{width:100%;height:100%;background:#fff;opacity:0;animation:flash .8s 2.05s forwards}
#walk>.rays{width:200vmax;height:200vmax;border-radius:50%;background:repeating-conic-gradient(#f5c54255 0 6deg,transparent 6deg 18deg);-webkit-mask:radial-gradient(#000,transparent 65%);mask:radial-gradient(#000,transparent 65%);opacity:0;animation:gone .6s 2.3s reverse forwards,spin 8s linear infinite}
#walk>.fc{width:min(260px,65vw);aspect-ratio:5/7;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;color:#171100;background:linear-gradient(135deg,#a97c12,#fff3b0 45%,#f5c542 60%,#8a6412);clip-path:polygon(9% 0,91% 0,100% 8%,100% 86%,50% 100%,0 86%,0 8%);opacity:0;animation:walk 1.1s 2.35s cubic-bezier(.2,.9,.3,1.15) forwards}
.fc b{font:italic 700 6.5rem/1 'Barlow Condensed',sans-serif;padding-right:.1em}.fc span{font-weight:600;padding:0 24px}
#walk>small{bottom:calc(20px + env(safe-area-inset-bottom,0px));width:100%;text-align:center}
@keyframes rush{from{transform:scale(.04);opacity:0}30%{opacity:.9}to{transform:scale(4);opacity:.2}}
@keyframes near{from{scale:.1}to{scale:2}}
@keyframes word{from{opacity:0;scale:.4}25%,75%{opacity:1;scale:1}to{opacity:0;scale:1.8}}
@keyframes flash{35%{opacity:1}to{opacity:0}}
@keyframes gone{to{opacity:0;visibility:hidden}}
@keyframes spin{to{rotate:360deg}}
@keyframes walk{from{opacity:0;transform:perspective(900px) translateY(25vh) rotateY(540deg) scale(.2)}to{opacity:1;transform:none}}
@keyframes out{to{opacity:0;visibility:hidden}}
html.first .hero,html.first main>*,html.first .card,html.first article{animation-delay:4.5s}
@media(prefers-reduced-motion:reduce){#walk{display:none}}
"""
# ---- /delete news ----
_old_setup = setup

def setup(bot_module):
    _old_setup(bot_module)
    group = app_commands.Group(name="delete", description="(Admin) Delete things", guild_only=True,
                               default_permissions=discord.Permissions(manage_guild=True))

    def all_news(guild_id):   # oldest first, so the oldest is number 1
        return B.q("SELECT id, title FROM news WHERE guild_id=? ORDER BY id", (guild_id,))

    @group.command(name="news", description="(Admin) Delete a news post by number (1 = oldest)")
    async def delete_news(i: discord.Interaction, number: int):
        if not B.is_admin(i):
            return await B.deny(i)
        rows = all_news(i.guild.id)
        if not 1 <= number <= len(rows):
            return await i.response.send_message(f"No news with number {number}. There are {len(rows)} posts.",
                                                 ephemeral=True)
        B.ex("DELETE FROM news WHERE id=?", (rows[number - 1]["id"],))
        await i.response.send_message(f"🗑️ Deleted news {number}: **{rows[number - 1]['title']}**", ephemeral=True)

    @delete_news.autocomplete("number")
    async def pick(i: discord.Interaction, current: str):
        rows = list(enumerate(all_news(i.guild.id), 1))[::-1]
        return [app_commands.Choice(name=f"{n}. {r['title']}"[:100], value=n)
                for n, r in rows if str(current) in str(n)][:25]

    B.tree.add_command(group)
# ---- cinematic tunnel intro (no flash) ----
INTRO = """<div id="tn" aria-hidden="true">
<div class="arches">""" + "".join(f'<i style="animation-delay:{n * .22 - 1.1:.2f}s"></i>' for n in range(10)) + """</div>
<div class="words"><u>Predict</u><u>Compete</u><u>Win</u></div>
<div class="beam l"></div><div class="beam r"></div><div class="floor"></div>
<div class="pc"><img src="/logo.png" alt="" onerror="this.remove()"><b>APL</b><span>Astrals Prediction League</span></div></div>
<script>(function(){var d=document.getElementById('tn'),h=document.documentElement,seen;
try{seen=sessionStorage.getItem('intro');sessionStorage.setItem('intro','1')}catch(x){}
if(seen){d.remove();return}
h.classList.add('first');function done(){d.remove();h.classList.remove('first')}d.onclick=done;
d.addEventListener('animationend',function(v){if(v.target===d)done()})})()</script>"""

CSS += """
#tn{position:fixed;inset:0;z-index:20;overflow:hidden;background:#030303;animation:tnout .9s 4.8s ease forwards}
#tn>div,#tn i{position:absolute}
.arches{left:50%;top:50%;animation:tnout .7s 2.2s forwards}
.arches i{left:-35vmax;top:-30vmax;width:70vmax;height:60vmax;border:2px solid #d9ab3c;border-bottom:0;border-radius:45% 45% 0 0;box-shadow:0 -6px 40px #f5c54255,inset 0 8px 50px #f5c54226;opacity:0;animation:push 2.2s cubic-bezier(.5,0,.9,.5) infinite}
@keyframes push{from{transform:scale(.06);opacity:0}45%{opacity:.8}to{transform:scale(2.6);opacity:0}}
.words{left:0;right:0;bottom:16%;display:flex;justify-content:center;gap:clamp(14px,4vw,48px)}
.words
