"""APL add-on: matchday results in every club chat + the six-stat player card.

Hook it up in bot.py, just above `if __name__ == "__main__":`

    import club_extras
    club_extras.setup(sys.modules[__name__])
"""
import io
import logging
import random
from datetime import datetime

import discord
from discord import app_commands
from PIL import Image, ImageDraw, ImageFilter, ImageOps

import cards

log = logging.getLogger("predbot")
B = None  # the running bot.py module

STAT_KEYS = ("ACC", "BLD", "CON", "SPT", "CLT", "FRM")   # first 3 = left column, last 3 = right


# ───────────── PLAYER CARD ─────────────
def render_card(name, club, ovr, avatar_bytes=None, subtitle="", stats=None, motm=False,
                league="APL", trend=None):
    """Return a PNG BytesIO. stats = six (label, value) pairs. trend > 0 green arrow, < 0 red arrow."""
    C, S = cards, cards.S
    W, H = C.W, C.H
    key = C.theme_key(ovr)
    th = C.THEMES[key]
    w, h = W * S, H * S
    hz = int(th["horizon"] * S)
    text, accent, shadow = th["text"], th["accent"], th["shadow"]

    pts = [(x * S, y * S) for x, y in C._shield(th["shape"])]
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    img = C._BACKGROUNDS[key](w, h, hz, random.Random(7))

    for d0, d1, colour in th["bands"]:
        band = C._stroke(pts, 2 * d1 * S, (w, h))
        if d0:
            band = C.ImageChops.subtract(band, C._stroke(pts, 2 * d0 * S, (w, h)))
        img.paste(colour, (0, 0), C.ImageChops.multiply(band, mask))

    # avatar
    cx, cy, r = 268, 196, 98
    D = int(2 * r * S)
    box = (int((cx - r) * S), int((cy - r) * S))
    sh = Image.new("L", (w, h), 0)
    ImageDraw.Draw(sh).ellipse((box[0], box[1] + 10 * S, box[0] + D, box[1] + D + 10 * S), fill=150)
    img.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(10 * S)))
    av = None
    if avatar_bytes:
        try:
            av = ImageOps.fit(Image.open(io.BytesIO(avatar_bytes)).convert("RGB"), (D, D), Image.LANCZOS)
        except Exception:
            av = None
    if av is None:
        av = Image.new("RGB", (D, D), accent)
        ImageDraw.Draw(av).text((D // 2, D // 2), C.clean_name(name)[:1].upper(), font=C._font(90 * S),
                                fill=th["ring_in"], anchor="mm")
    circle = Image.new("L", (D, D), 0)
    ImageDraw.Draw(circle).ellipse((0, 0, D - 1, D - 1), fill=255)
    img.paste(av, box, circle)

    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse((box[0], box[1], box[0] + D, box[1] + D), outline=th["ring"], width=5 * S)
    d.ellipse((box[0] + 5 * S, box[1] + 5 * S, box[0] + D - 5 * S, box[1] + D - 5 * S),
              outline=th["ring_in"], width=2 * S)

    # left column: rating, OVR + form arrow, club code
    lx = 104
    C._text(d, lx, 124, str(ovr), 66, text, shadow)
    C._text(d, lx - 8 if trend else lx, 164, "OVR", 15, accent)
    if trend:
        ax, ay = lx + 18, 164
        if trend > 0:
            tri, colour = [(ax - 7, ay + 5), (ax + 7, ay + 5), (ax, ay - 7)], (30, 190, 90, 255)
        else:
            tri, colour = [(ax - 7, ay - 5), (ax + 7, ay - 5), (ax, ay + 7)], (222, 62, 52, 255)
        d.polygon([(x * S, y * S) for x, y in tri], fill=colour)
    C._hline(d, lx - 38, lx + 38, 181, text)
    code = C.clean_name(club, "").upper()[:6]
    C._text(d, lx, 207, code, C._fit(code, 78, 27), text, shadow)
    C._hline(d, lx - 38, lx + 38, 233, text)

    # name
    nm = C.clean_name(name).upper()
    C._text(d, W / 2, 347, nm, C._fit(nm, 330, 42), text, shadow)
    C._hline(d, 70, W - 70, 372, text)

    # subtitle / MOTM pill
    label = "MAN OF THE MATCH" if motm else subtitle
    if label:
        f = C._font(15 * S)
        tw = d.textlength(label, font=f)
        if motm:
            pad = 16 * S
            d.rounded_rectangle((W / 2 * S - tw / 2 - pad, 382 * S, W / 2 * S + tw / 2 + pad, 408 * S),
                                radius=13 * S, fill=accent + (255,))
            d.text((W / 2 * S, 395 * S), label, font=f, fill=th["pill_text"] + (255,), anchor="mm")
        else:
            C._text(d, W / 2, 395, label, 15, accent)

    # two columns of three stats
    stats = (stats or [])[:6]
    if stats:
        top = 438 if label else 428
        for n, (lab, val) in enumerate(stats):
            value_right = 143 if n < 3 else 295
            y = top + 32 * (n % 3)
            C._text(d, value_right, y, "--" if val is None else str(val), 30, text, shadow, anchor="rm")
            C._text(d, value_right + 7, y + 1, lab.upper(), 14, accent, anchor="lm")
        d.line((W / 2 * S, (top - 14) * S, W / 2 * S, (top + 78) * S), fill=tuple(text) + (110,), width=S)

    # league name
    C._hline(d, W / 2 - 34, W / 2 + 34, 530, text, 170, 1.4)
    lg = C.clean_name(league, "").upper()
    C._text(d, W / 2, 556, lg, C._fit(lg, 150, 22), text, shadow)

    out = img.convert("RGBA")
    out.putalpha(mask)
    out = out.resize((int(W * C.OUT), int(H * C.OUT)), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    buf.seek(0)
    return buf


# ───────────── CLUB CHAT RESULTS ─────────────
def chat_of(guild, role_id):
    r = B.q1("SELECT value FROM settings WHERE guild_id=? AND key=?", (guild.id, f"clubchat:{role_id}"))
    return guild.get_channel(int(r["value"])) if r else None

def results_text(md, club, matches):
    preds = {p["match_id"]: p for p in B.q("SELECT * FROM predictions WHERE role_id=?", (club["role_id"],))}
    rows = [f"{'Fixture':<24} | {'FT':<5} | {'P1':<5} | {'P2':<5} | Pts",
            "-" * 25 + "|-------|-------|-------|----"]
    total = spot_ons = 0
    for m in matches:
        actual = (m["home_goals"], m["away_goals"])
        p = preds.get(m["id"])
        p1 = p2 = "-"
        pts = 0
        if p:
            first, second = (p["p1h"], p["p1a"]), (p["p2h"], p["p2a"])
            pts, so = B.score_match(first, second, actual)
            p1, p2 = "%d-%d" % first, "%d-%d" % second
            total += pts
            spot_ons += so
        fixture = f"{m['home']} vs {m['away']}".replace("`", "'")[:24]
        rows.append(f"{fixture:<24} | {'%d-%d' % actual:<5} | {p1:<5} | {p2:<5} | {pts:>3}")
    comp = "" if md["competition"] == "league" else f"{B.COMPS[md['competition']]['label'].upper()} "
    head = (f"⚽ **{B.LEAGUE_NAME} Results — {club['code']}**\n"
            f"**{B.LEAGUE_NAME} SEASON {md['season']} {comp}MATCHDAY {md['number']} {datetime.now(B.TZ):%Y/%m/%d}**\n"
            f"**Total: {total} points · Spot Ons: {spot_ons}**\n")
    return head + "```\n" + "\n".join(rows) + "\n```"

async def send_club_results(guild, md):
    """Post each club's own results in its own chat. Returns a status text for the admin."""
    matches = B.q("SELECT * FROM matches WHERE matchday_id=? AND home_goals IS NOT NULL ORDER BY idx", (md["id"],))
    sent, unset, failed = 0, [], []
    for club in B.q("SELECT * FROM clubs WHERE guild_id=? ORDER BY code", (guild.id,)):
        ch = chat_of(guild, club["role_id"])
        if not ch:
            unset.append(club["code"])
            continue
        try:
            await ch.send(results_text(md, club, matches), allowed_mentions=discord.AllowedMentions.none())
            sent += 1
        except discord.HTTPException as e:
            log.warning("Club results for %s failed: %s", club["code"], e)
            failed.append(club["code"])
    lines = [f"📬 Results sent to {sent} club chats"]
    if unset:
        lines.append(f"⚠️ No chat set (use `/setclubchat`): {', '.join(unset)}"[:600])
    if failed:
        lines.append(f"❌ Couldn't post (check my permissions): {', '.join(failed)}"[:600])
    return "\n".join(lines)


# ───────────── HOOK INTO bot.py ─────────────
def setup(bot_module):
    global B
    B = bot_module
    cards.render_card = render_card

    old_card_file = B.make_card_file
    async def make_card_file(guild, uid, club_code, ovr, **kw):
        club = B.q1("SELECT role_id FROM clubs WHERE guild_id=? AND code=?", (guild.id, club_code))
        values, trend = {}, None
        if club:
            values = B.club_card_stats(guild.id, club["role_id"])
            trend = B.form_change(B.matchday_history(guild.id, club["role_id"]))
        kw["stats"] = [(k, values.get(k)) for k in STAT_KEYS]
        return await old_card_file(guild, uid, club_code, ovr, trend=trend, **kw)
    B.make_card_file = make_card_file

    old_submit = B.ResultsModal.on_submit
    async def on_submit(self, i: discord.Interaction):
        await old_submit(self, i)
        if not B.q1("SELECT 1 FROM matchdays WHERE id=? AND status='done'", (self.md["id"],)):
            return   # the scores were rejected, so the matchday is still open
        await i.followup.send(await send_club_results(i.guild, self.md), ephemeral=True)
    B.ResultsModal.on_submit = on_submit

    @B.tree.command(name="setclubchat", description="(Admin) Choose a club's private chat for its matchday results")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def setclubchat(i: discord.Interaction, club: discord.Role, channel: discord.TextChannel):
        if not B.is_admin(i):
            return await B.deny(i)
        if not B.registered_club(i.guild.id, club.id):
            return await i.response.send_message("That role isn't a registered club. Use /addclub.", ephemeral=True)
        perms = channel.permissions_for(i.guild.me)
        if not (perms.view_channel and perms.send_messages):
            return await i.response.send_message(
                f"I need View Channel and Send Messages in {channel.mention} first.", ephemeral=True)
        B.set_setting(i.guild.id, f"clubchat:{club.id}", channel.id)
        await i.response.send_message(f"✅ {club.mention} results will go to {channel.mention}.", ephemeral=True)

    @B.tree.command(name="sendclubresults", description="(Admin) Send the last finished matchday to the club chats")
    @app_commands.choices(competition=B.COMP_CHOICES)
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def sendclubresults(i: discord.Interaction, competition: str = "league"):
        if not B.is_admin(i):
            return await B.deny(i)
        md = B.q1("SELECT * FROM matchdays WHERE guild_id=? AND competition=? AND status='done' ORDER BY id DESC LIMIT 1",
                  (i.guild.id, competition))
        if not md:
            return await i.response.send_message("No finished matchday yet.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        await i.followup.send(await send_club_results(i.guild, md), ephemeral=True)
