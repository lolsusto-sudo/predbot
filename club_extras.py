"""APL add-on: matchday results in every club chat + Points / Spot-ons / Trophies on every card.

Hook it up in bot.py, just above `if __name__ == "__main__":`

    import club_extras
    club_extras.setup(sys.modules[__name__])
"""
import logging
from datetime import datetime

import discord
from discord import app_commands

log = logging.getLogger("predbot")
B = None  # the running bot.py module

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
    # every card (player card, Man of the Match, Team of the Week) shows the same three stats
    old_card_file = B.make_card_file
    async def make_card_file(guild, uid, club_code, ovr, **kw):
        if "stats" not in kw:
            club = B.q1("SELECT role_id FROM clubs WHERE guild_id=? AND code=?", (guild.id, club_code))
            now, career = {}, {}
            if club:
                now = B.club_stats_all(guild.id, B.get_season(guild.id)).get(club["role_id"], {})
                career = B.club_stats_all(guild.id).get(club["role_id"], {})
            kw["stats"] = [("Points", now.get("league", 0) + now.get("tourn", 0)), ("Spot-ons", now.get("so", 0)),
                           ("Trophies", career.get("trophies", 0))]
        return await old_card_file(guild, uid, club_code, ovr, **kw)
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
