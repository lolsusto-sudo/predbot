# predbot (APL ENGINE)

Discord prediction-league bot. Club presidents lock in two scorelines per match; admins enter results.

## Setup
```
pip install -r requirements.txt
```
`.env`: `DISCORD_TOKEN`, `GUILD_ID`, `TIMEZONE`, `LEAGUE_NAME` (default `APL`), `DB_PATH`.

### Channels (matched ignoring emojis/brackets/dashes; override in `.env` if yours differ)
| Setting | Default | What goes there |
|---|---|---|
| `LEAGUE_RESULTS_CHANNEL` / `UCL_RESULTS_CHANNEL` | `matchday-results` / `ucl-matchday-results` | Matchday results (own message) |
| `LEAGUE_TABLE_CHANNEL` / `UCL_TABLE_CHANNEL` | `league-table` / `ucl-bracket` | League table (own message) |
| `MOTM_CHANNEL` | `motm` | Man of the Match card |
| `BALLON_CHANNEL` | `ballon-dor` | Final Ballon d'Or |
| `RATINGS_CHANNEL` | `player-ratings` | Rating changes after each matchday |
| `HISTORY_CHANNEL` | `history` | Season recap |
| `TROPHY_CHANNEL` | `trophy-cabinet` | Trophies as they're recorded |

`NL_RESULTS_CHANNEL` / `NL_TABLE_CHANNEL` default to the league channels.

## Commands
Players: `/lockin`, `/lockin-ucl`, `/lockin-nl`, `/viewlockin`, `/standings`, `/clubs`, `/ballondor [season]`, `/ratings`, `/playercard [player]`, `/trophies`

Admins: `/addclub`, `/setpresident`, `/removeclub`, `/sendmatchday`, `/matchdaygameresults`, `/cancelmatchday`,
`/removepoints`, `/addpoints`, `/addtrophy`, `/removetrophy`, `/setrating`, `/endseason`, `/startseason`, `/setseason`

## How ratings and the Ballon d'Or work
A player is a club president. Ratings run 75 to 98 and are worked out from career results:
league points, tournament (UCL/NL) points, spot-ons and trophies, with diminishing returns so they climb slowly.
`RATING_SCALE` (default 1000) controls the speed; bigger = slower. Use `/setrating` to import existing ratings.

Ballon d'Or points per season = trophy points (recorded with `/addtrophy`) + 1 point per spot-on in completed matchdays.

## Season flow
`/endseason` (posts final tables, Ballon d'Or, recap; closes the season) then `/startseason` (tables and Ballon d'Or reset; ratings carry over).
