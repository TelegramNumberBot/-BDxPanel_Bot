# Galaxy BOT — Telegram Mini App

Conversion of `bot.py` (long-polling bot, ~2,270 lines) into a Mini App with a FastAPI backend.

## 1. Original bot summary
A virtual-number / OTP-reward bot. Users pick an app and country, get a number from the 2oo9 provider API, and are credited per OTP that arrives on that number. Also: live traffic, referrals, wallet + withdrawals, daily leaderboard, force-join, OTP forwarding to a group, and an owner panel. Storage: SQLite (`users`), optional Firebase, and `bot_data.json`.

## 2. Button inventory → Mini App screen
| Original | Mini App screen | Status |
|---|---|---|
| GET NUMBER → app → country → number (Change Number, OTP Group, Back) | `services` → `countries` → `number` | Done. OTPs also show live on the number screen (new, needed because there is no chat to read them in); the DM with the copy button is still sent |
| LIVE TRAFFIC / REFRESH | `traffic` | Done |
| INVITE FRIEND / COPY LINK | `invite` (+ Share) | Done |
| WALLET → method → amount → account | `wallet` → `withdraw` | Done; balance is deducted atomically |
| LEADERBOARD / REFRESH | `leaderboard` | Done (today's top 5) |
| OWNER PANEL | `admin` (overview stats) | Done |
| VOLTX SETTINGS (auto on/off, add/delete key) | `a_voltx` | Done |
| BROADCAST | `a_bc` | Text only (see §6) |
| FORCE JOIN (toggle, add/delete channel, Verify gate) | `a_fj` + `gate` | Done; channel added by @username / link / ID |
| OTP GROUP (set/delete group, OTP link, main channel) | `a_otpg` | Done; group added by @username / chat ID |
| USER CONTROL → USER PROFILE → BALANCE | `a_users` | Done |
| DXA CONTROL (min withdraw, refer reward, cooldown, num/req, W. group) | `a_dxa` | Done |
| OTP CONTROL (default rate, per-service rate) | `a_otpc` | Done |
| W. METHODS (add/delete) | `a_wm` | Done |
| Withdraw APPROVE / REJECT buttons in the group | `a_wd` (Owner Panel → Withdrawals) | Moved into the app; reject refunds |
| DB status button | row on `admin` | Info only |
| UPLOAD FIREBASE | — | **Not migrated** (§6) |
| Deep link `start=alloc_<range>_<service>` and referral `start=<id>` | Bot `/start` handler opens the app | Done |

## 3. Architecture
- `backend/app.py` — FastAPI. Serves `frontend/` and `/api/*`. Every request carries `Authorization: tma <initData>`, verified with HMAC-SHA256 against the bot token (plus 24h `auth_date` check). The user id always comes from the verified data, never from the client. `/api/admin/*` re-checks `ADMIN_ID` on the server.
- Background threads (same logic as the old bot): provider `console` poller (live traffic + service/range cache), `success-otp` poller (credits users, DMs them, forwards to the OTP group), and a small `/start` polling loop.
- Storage: the **same SQLite file and `users` table** (balances and invites carry over). New tables: `sessions`, `seen`, `numbers`, `otps`, `withdrawals`, `kv` (settings JSON). Settings are imported once from `bot_data.json` if present.
- `backend/data.py` — country codes, SMS keywords and service icons extracted unchanged from `bot.py`.

## 4. Install & run
```bash
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ../config/.env.example ../config/.env     # fill in the values
# optional: copy your old bot_database.db and bot_data.json into backend/
uvicorn app:app --host 0.0.0.0 --port 8000   # keep ONE worker (it owns the poller threads)
```
Telegram requires **HTTPS**. Put it behind Caddy/Nginx, or for testing run `cloudflared tunnel --url http://localhost:8000` and use the printed URL as `WEBAPP_URL`. Stop the old `bot.py` first: two processes cannot poll the same bot.

## 5. Connect to the bot
On start the backend sets the bot's menu button and `/start` reply to open `WEBAPP_URL`. Optionally, in @BotFather: `/newapp` (or Bot Settings → Menu Button) with the same URL, so `t.me/<bot>/<app>` also works.

## 6. Not migrated / limitations
- **UPLOAD FIREBASE:** uploading a service-account key through a web UI is a credential-exposure risk, so Firebase storage is not carried over. Existing data is read from SQLite. If your live data is only in Firestore, export it into the `users` table first.
- **Broadcast:** text only (the old bot copied any message type).
- Group/channel pickers (`request_chat`) don't exist in Mini Apps, so you enter @username / ID instead.
- Referral credit applies only if the person's first contact with the bot is the invite link `/start` (as before).
- Live traffic and service lists rebuild in memory within ~10s of a restart (as before).
- The `/start` loop uses long-polling; with several instances use a webhook instead.
- Tested here: initData verification, atomic balance debit, parsing helpers. The HTTP endpoints, provider calls and UI were **not run** (no network or FastAPI available in my sandbox); please smoke-test before going live.

## 7. Security — act now
`bot.py` contains a **live bot token, the provider API key and the provider URL path in plain text.** None are in this project. **Revoke the bot token in @BotFather (/revoke) and request a new provider key**, then put the new values in `config/.env`. Don't paste `bot.py` anywhere public again.
