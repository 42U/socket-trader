<div align="center">

# SocketTrader

![SocketTrader](images/socket-traderLOGO.png)

[![VoidOrigin](https://img.shields.io/badge/VOIDORIGIN-voidorigin.com-0a0a0a?style=for-the-badge&logo=data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0ibm9uZSI+PGNpcmNsZSBjeD0iMTIiIGN5PSIxMiIgcj0iMTAiIHN0cm9rZT0iI2ZmNmIzNSIgc3Ryb2tlLXdpZHRoPSIyIi8+PGNpcmNsZSBjeD0iMTIiIGN5PSIxMiIgcj0iNCIgZmlsbD0iI2ZmNmIzNSIvPjwvc3ZnPg==&logoColor=ff6b35&labelColor=0a0a0a)](https://voidorigin.com)

[![Version](https://img.shields.io/badge/v1.0.0-stable-22c55e?style=for-the-badge)](https://github.com/42U/socket-trader)
[![GitHub Stars](https://img.shields.io/github/stars/42U/socket-trader?style=for-the-badge&logo=github&color=gold)](https://github.com/42U/socket-trader)
[![License: MIT](https://img.shields.io/github/license/42U/socket-trader?style=for-the-badge&logo=opensourceinitiative&color=blue)](https://opensource.org/licenses/MIT)
[![CI](https://img.shields.io/github/actions/workflow/status/42U/socket-trader/ci.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white)](https://github.com/42U/socket-trader/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![NinjaTrader](https://img.shields.io/badge/NinjaTrader-8-ff6b00?style=for-the-badge)](https://ninjatrader.com)
[![Tests](https://img.shields.io/badge/Tests-865_passing-brightgreen?style=for-the-badge&logo=pytest&logoColor=white)](https://github.com/42U/socket-trader/actions/workflows/ci.yml)

**One WebSocket signal in — verified NinjaTrader orders out, across every account you run.**

[Install](#installation) | [NinjaTrader Setup](#ninjatrader-setup) | [Copy Trading](#copy-trading) | [Prop Firm Mode](#prop-firm-mode) | [Risk](#risk-management) | [Web UI](#manual-trading--web-ui) | [Config](#configuration)

</div>

---

## What it does

SocketTrader connects to a remote signal server over WebSocket, receives trading signals in real time, and writes them directly into NinjaTrader 8's `incoming/` folder for automated order execution.

```
┌────────────┐    WebSocket    ┌────────────────┐    File I/O    ┌────────────────┐
│   Signal   │ ─────────────▸  │  SocketTrader  │ ─────────────▸ │  NinjaTrader   │
│   Server   │  JSON signals   │      .py       │ raw order text │  8 incoming/   │
└────────────┘                 └────────────────┘                └────────────────┘
```

**Signal format:**
```
PLACE;<account>;<instrument>;<action>;<qty>;<order type>;<limit price>;<stop price>;<tif>;<oco id>;<order id>;<strategy>;<strategy id>
```

**Signal transformation:**
```
IN   {"signal": "PLACE;SimAccount;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020", "ts": 1711000000000}
OUT  PLACE;YourAccount;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020
```

The sim account is automatically swapped with your real NinjaTrader account name. Empty fields (`;;`) are optional parameters left at their defaults. Server timestamps are used to display signal latency.

---

## Features

> **Signal in. Order out. No GUI required.**
> SocketTrader runs entirely in the terminal with a keyboard-driven interface, real-time risk controls, and sub-second signal delivery.

| | |
|---|---|
| **Cross-platform** | Windows and Linux support |
| **Copy trading** | Fan one signal out to a leader account **plus multiple follower accounts** — one order file per account |
| **Round-robin** | Link accounts into a rotation pool: each **entry** goes to exactly **one** pool account, drawn randomly with no repeats until every pool account has traded a round — alongside copy trading |
| **Prop firm mode** | Mark an account `prop` and the router enforces the rules a funded account lives under: **one position at a time with confirmed close-before-open**, no opposite sides across accounts (product-group aware), and a **verified flat-by-close** with per-firm deadline presets — research on ten firms in [`PROP_RULES.md`](PROP_RULES.md) |
| **Global strategy filter** | One map — *"GoldStrat only trades GC, NasdaqStrat only NQ"* — applied to every account before any leg exists; exits are never filtered |
| **Multi-strategy mode** | Subscribe to **several publisher strategies sharing a market** without them trampling each other: each strategy's close-then-place pair is **scoped to its own position** — a close from a strategy that holds nothing here is skipped, a shared position closes only the sender's contracts, and **same-direction entries stack** (within `max_contracts`); opposite entries still reset the market first |
| **Signal expiry** | Every entry carries its own deadline (`expiry`) beside the order string. When it comes, SocketTrader closes **that signal's trade only** — its contracts, its stop and its target, by strategy id — on every account that took it; whatever else those accounts hold on the contract stays on. The clock survives a restart |
| **Front-month roll guard** | A signal naming an **expiring contract month** (broker says *"liquidation only"*) is rolled to the known front before fan-out — synced from NinjaTrader's own rollover schedule via the AddOn, calendar fallback without it; old-month positions still get their closes |
| **Per-account profiles** | Each account can filter which **symbols it trades**, trade micros or full-size, its own contract count, inverted direction, delayed or staggered entries, its own ATM template, whether opposite-direction resets **verify flat** before re-entering, and an optional **AI gate** — scoped per symbol / publisher strategy, and **exportable** to a file or straight onto another account |
| **Balance outage armor** | A NinjaTrader broker-feed outage that zeroes every account reading is quarantined: last known balances are **held and marked stale** instead of tripping phantom stops or poisoning session baselines |
| **Live trade monitor** | Optional NinjaTrader AddOn streams live equity (cash + unrealized) so stops and targets trip **mid-trade**, with native `account.Flatten()` for closes — and a live **position book** that lets prop entries skip the close-before-open snapshot when every account is provably flat |
| **Manual trading** | Press `O` (or use the web UI) to submit your own long/short market/limit order with an ATM template — it fans out through copy trading, round-robin, and profiles exactly like a publisher signal, with the ATM template you pick standing in as the strategy name your scoped rules match |
| **Web UI** | A localhost control panel starts with the app: live dashboard, manual orders, pause/flatten/reconnect, micro toggle, accounts, strategy, limits, and profiles from the browser |
| **P&L calendar** | A month-at-a-glance trading record in the web UI: green/red heat-mapped days, weekly totals, equity curve, and a per-day drill-down with win rate, profit factor, and **by-symbol / by-strategy / by-account** breakdowns — built entirely from data the app already tracks |
| **Micro mode** | One toggle converts every signal to its CME micro contract — NQ→MNQ, ES→MES, RTY→M2K, GC→MGC, … |
| **ATI integration** | Auto-detect accounts, live balances, and position closing via NinjaTrader ATI |
| **Auto-detect directory** | Finds NinjaTrader 8 `incoming/` folder on Windows automatically |
| **Multi-server support** | Save and switch between multiple signal servers |
| **Persistent config** | Server, token, account, limits, profiles and directory saved to `.voidorigin_config.json` in the [data home](#where-your-data-lives) — one folder shared by Windows and WSL runs |
| **Smart reconnect** | A healthy link that drops is retried fast — 3 s, lengthening toward 60 s if the server still holds the dropped session — and failed attempts back off 1 &rarr; 1 &rarr; 2 &rarr; 3 &rarr; 5 &rarr; 8 &rarr; ... &rarr; 30 min max |
| **Auth handling** | Invalid token triggers re-prompt instead of infinite retry; a 1008 that follows a fast retry means the server still holds the dropped session, so the app waits the schedule out instead of logging you out |
| **Latency monitoring** | Color-coded signal delivery time relative to baseline |
| **Risk management** | Per-account target and stop with independent soft/hard modes |
| **Live balances** | Press `B` for real-time account balances and session P&L |
| **Bracket guard** | Watches NinjaTrader's own log. An ATM stop or target rejected after a fill — price passed the stop level before the bracket was attached and the OCO group died — closes that leg at market, which is what the stop would have done, with a sticky alert — unless a close is already pending or working on that market, or another entry is landing on it: then no second close is written (a close NinjaTrader reads in that window is sized from a position that is about to change), and the 15 s watch below closes the position if it is still there without a stop once things settle. An orphan — a bracket that fires on a flat account after two opposite entries netted out, or a close order that over-covers — opens a position nobody asked for and is closed the same way. And every position NinjaTrader has shown for 15 s with **less stop quantity working than it holds** (a leg whose ATM never attached, the contract a second close left behind, the contract left after one of two stops filled) is closed when it belongs to a managed account on a root this app trades, flagged otherwise; `bracket_guard` in config can make it alert-only or turn it off |
| **Signal confirmation** | Verifies the fill on every account that traded — followers included — from the shared NinjaTrader state stream. A leg is only called *missing* by a complete snapshot taken after the order was written; while NinjaTrader lags it stays pending, and if no such snapshot arrives the verdict is *unverified*, never a false *no fill*. A book showing **more** contracts than the entry placed is flagged **OVERFILL** with a sticky alert, never counted as a confirmation |
| **Trade readiness gate** | Blocks signals when account, directory, or strategy is missing |
| **Duplicate detection** | Prevents the same signal from firing twice — the memory is mirrored to disk, so a restart inside the server's replay window cannot re-fire the last entry |
| **Replay protection** | Signals the server re-delivers after a reconnect are blocked — including id-less commands like `CLOSEPOSITION` that plain id-dedup can't catch — and the memory survives a restart |
| **Input validation** | Field length, count, and format checks on all incoming signals |
| **Atomic config writes** | Crash-safe config persistence via temp file + rename |
| **Log rotation** | 5 MB per log file, 3 backups kept automatically |
| **Terminal UI** | Animated boot, color-coded session states, pinned header and controls bar |

---

## Installation

### The app (Windows) — download, double-click, done

1. Download **`SocketTrader-Setup-<version>.exe`** from the [latest release](https://github.com/42U/socket-trader/releases/latest).
2. Double-click it.

No Python, no admin rights, no build. It installs per user into `%LOCALAPPDATA%\SocketTrader`, puts SocketTrader in the Start Menu and on the desktop with its own icon, registers it in Settings → Apps with an Uninstall button, copies the ATM strategy templates into NinjaTrader's templates folder (never over one you have edited), and offers to start it. Run a newer Setup over it to upgrade in place; your config, P&L archive and log live in your user folder and are never touched.

> Windows SmartScreen may show *"Windows protected your PC"* the first time (the installer is not code-signed) — click **More info → Run anyway**. Every release also carries a `.sha256` next to each file.

**Updates come to you.** The installed app asks GitHub once at start-up (and every six hours) whether a newer release exists, and says so in the alert line and in the web header (`⬆ v1.0.1 — UPDATE`). Press **U** in the terminal, or click that chip, when you are between trades: it downloads the installer **and its published SHA-256**, refuses the file unless they match, stops cleanly (P&L saved, lock released), and a small **SocketTrader update** window runs the installer silently and starts the new version. If Setup fails, that window stays open with the exit code, the old version is started again so nothing is left not running, and the next start logs what happened (`UPDATE  the last attempt … FAILED — Setup exit code N: …`); Setup's own log is `%TEMP%\SocketTrader-Setup-<version>.log` and every attempt is appended to `%TEMP%\SocketTrader-update.log`. A script install gets the notice and is pointed at its checkout instead. `"update_check": false` in the config turns the check off — it is the only outbound request the app makes besides the signal server and NinjaTrader.

### From source (Windows, one double-click)

The script route, for a checkout or the repo zip — Python, dependencies, the app, NinjaTrader's ATM templates, and shortcuts from one file:

1. [**Download the repo ZIP**](https://github.com/42U/socket-trader/archive/refs/heads/main.zip) and extract it anywhere.
2. Double-click **`install.bat`**.

That's it. The installer (no admin rights needed) checks for Python 3.10+ and installs it via winget if missing, downloads the latest SocketTrader into `%LOCALAPPDATA%\SocketTrader`, installs dependencies **and proves the app imports** before calling it done, files the ATM/stop templates into NinjaTrader's own template folders (OneDrive-redirected Documents included), creates Desktop and Start Menu shortcuts, and checks whether NinjaTrader's AT Interface is switched on — telling you exactly where to enable it if not. First launch asks for your server, token, and account; nothing else.

> Windows SmartScreen may show *"Windows protected your PC"* the first time — click **More info → Run anyway**. The `.bat` exists precisely so you never have to touch PowerShell execution policy yourself.

**Re-run the installer any time to update.** Run from an unpacked zip or a checkout it installs *those* files (and refuses to downgrade an installed copy to an older GitHub release — pass `-FromGitHub` to force a download). Your config (`.voidorigin_config.json` in the [data home](#where-your-data-lives)) and any templates you've edited are left untouched. CI runs this installer end to end on a clean Windows machine on every push.

### Manual (any OS)

```bash
git clone https://github.com/42U/socket-trader.git
cd socket-trader
pip install -r requirements.txt
python SocketTrader.py
```

**Requirements:** Python 3.10+ &nbsp;·&nbsp; NinjaTrader 8 (Windows) or any target directory (Linux/WSL2)

### Running the tests

```bash
pip install -r requirements-dev.txt
pytest test_sockettrader.py -q      # full suite
python scripts/check_webui.py       # embedded web UI guards (needs node for the JS check)
```

Both run in CI on every push and pull request, across Python 3.10–3.13 on Linux and Windows. The web UI guards catch what the Python suite structurally cannot: a JavaScript syntax error inside the embedded page, a field the dashboard reads that the backend stopped sending, a re-introduced `innerHTML` sink, or a removed request-gating control.

---

## NinjaTrader Setup

Before SocketTrader can send orders, you must enable the **Automated Trading Interface** in NinjaTrader 8:

1. Open **NinjaTrader 8**
2. Go to **Tools** → **Settings**
3. Select **Automated trading interface** from the left panel
4. Check the **AT Interface** checkbox to enable it
5. Note the **Server port** (default: `36973`) — if you change it, go to Setup (`S`) > ATI Port in SocketTrader
6. Click **OK**

<p align="center">
  <img src="images/ninjatrader_conf.PNG" alt="NinjaTrader AT Interface Settings" width="500">
</p>

> **Important:** After clicking OK/Apply, you must **restart NinjaTrader 8** for the AT Interface changes to take effect. NinjaTrader must be running with the AT Interface enabled for signals to be processed from the `incoming/` folder.

### Strategy Templates

SocketTrader requires ATM and Stop strategy templates to be installed in NinjaTrader. On first run, the client **automatically copies** these into the correct directories:

| File | Source | Destination |
|------|--------|-------------|
| `NQ_Med.xml` | `strategy/` | `NinjaTrader 8/templates/AtmStrategy/` |
| `algoNQmed.xml` | `strategy/` | `NinjaTrader 8/templates/StopStrategy/` |

This happens automatically — no manual copying needed. If the files already exist, they are not overwritten.

### ATM Strategy Selection

The signal sent to NinjaTrader includes an **ATM Strategy template name** that controls how stops, targets, and trailing behavior are managed for each order.

**By default SocketTrader follows the publisher** (`FOLLOW`): every signal names the ATM template its strategy was built for, and that template is used whenever it is installed in your NinjaTrader. A strategy run on another strategy's stop and target is not that strategy. If a signal's template is not installed, the **fallback** template is used instead (`NQ_Med` unless you pick another).

To force every signal onto one template of your own (`LOCKED`):

1. Create your ATM strategy template in NinjaTrader 8 (via the ATM Strategy selector on a chart or SuperDOM)
2. Press `S` in SocketTrader to open Setup, select **Strategy**, choose the template (it becomes the fallback), and press `T` to switch the mode to `LOCKED (override)` — or use **Strategy** in the web UI
3. The choice is saved to config and applied to all future signals

An install that never chose a mode follows the publisher (this was `LOCKED` before 1.0.6; an explicit choice made earlier is kept).

> The ATM strategy name in the signal **must match** an existing template in your NinjaTrader `templates/AtmStrategy/` folder, or the order will be rejected.

---

## Usage

```bash
python SocketTrader.py
```

On first run you'll be prompted in order:

| Prompt | Description |
|--------|-------------|
| **Server** | WebSocket server URL (`ws://` or `wss://`) and an optional name |
| **Token** | Server authentication token |
| **Account** | Auto-detected from NinjaTrader ATI, or manually entered |
| **Directory** | Auto-detected on Windows, manually entered on Linux |

Server and token are required to connect. Account and directory can also be configured later via the Setup menu (`S`).

All settings are saved and loaded automatically on subsequent runs. To change any setting mid-session, press `S` to open the Setup menu.

---

## Keyboard Controls

The controls bar is **pinned to the bottom** of the terminal at all times:

```
  O=ORDER  P=PAUSE  B=BAL  T=LIMITS  C=CLOSE  R=RECONN  S=SETUP  U=UPDATE  ⇧X=EXIT
```

| Key | Action |
|:---:|--------|
| `O` | Submit a manual order — side, instrument, contracts, market/limit, ATM (see [Manual Trading](#manual-trading--web-ui)) |
| `P` | Pause / resume signal output |
| `B` | Show live balances and session P&L (press `R` to reset P&L) |
| `T` | Set session target and stop limits |
| `C` | Close open positions (arrow keys to select, `Y` to confirm) |
| `R` | Force immediate reconnect (resets backoff) |
| `S` | Open Setup menu (see below) |
| `U` | Check GitHub for a newer release and, if there is one, download it (SHA-256 verified) and install it — stops cleanly first, so use it between trades |
| `Shift+X` | Exit SocketTrader |

### Setup Menu

Press `S` to open the Setup menu for all configuration options:

```
┌─ SETUP ──────────────────────────────────────────┐
│  1. Server    (wss://host:8420/ws)               │
│  2. Token     (****)                             │
│  3. Accounts  (Sim101 +2 copy)                   │
│  4. Strategy  (NQ_Med · FOLLOW)                  │
│  5. Directory (/path/to/incoming)                │
│  6. ATI Port  (36973)                            │
│  7. Micros    (OFF)                              │
│  8. Profiles  (none)                             │
│  9. Live Mon. (disabled)                         │
│  ESC to close                                    │
└──────────────────────────────────────────────────┘
```

Changing the **server** or **token** automatically triggers a reconnect. The server selector supports saving multiple servers:

---

## Copy Trading

SocketTrader can send **the same signal to multiple NinjaTrader accounts at once**. You pick a **leader** account and any number of **followers**; every incoming signal fires on the leader *and* mimics onto each follower.

Press `S` &rarr; `3` to open the account selector:

```
┌─ ACCOUNTS — LEADER · FOLLOWERS · ROUND-ROBIN ─────┐
│  1. Sim101  ($28,857.02) ◀ LEADER                │
│  2. Sim102  ($10,000.00) ＋ FOLLOWER              │
│  3. Sim103  ($10,000.00) ⟳ ROBIN                 │
│  Leader + followers copy every signal.           │
│  Round-robin: each entry rotates to ONE pool     │
│  account.                                        │
└───────────────────────────────────────────────────┘
  LEADER [Sim101] ▸ 1
  FOLLOWERS — copy trade (numbers/names, 'all', ENTER=none) ▸ 2
  ROUND-ROBIN pool (numbers/names, 'all', ENTER=none) ▸ 3 4
```

- **Leader** — the primary account; drives the status-bar P&L display. Always copy-traded.
- **Followers** — enter the account numbers (or names), the word `all` for every other account, or press `ENTER` for none (single-account mode, the classic behavior).
- **Round-robin pool** — accounts that *rotate* instead of copying — see [Round-Robin Mode](#round-robin-mode). An account can be a follower **or** in the pool, never both (conflicts stay followers).
- Each account receives its **own** order-instruction file with only the account field swapped — instrument, action, quantity, strategy, and signal ID are identical across all accounts.
- Fan-out writes one unique OIF file per account, with filenames guaranteed unique even when several land in the same millisecond.
- **Risk is enforced per account, independently.** Each account has its own [session target/stop](#risk-management); when one account trips its limit, only that account is flattened and locked out for the session — the leader and other followers keep trading. When *every* account has stopped, the session pauses.
- The status bar shows the leader with a copy-count badge, e.g. `Sim101+2: $28,857.02 (+$247.50)`.

Followers are saved to `.voidorigin_config.json` (`follower_accounts`) in the [data home](#where-your-data-lives) and restored on the next run — by a Windows run or a WSL run alike, since both read the same file.

---

### Cross-account hedging

Setting `direction: invert` on **some** accounts and not others makes the fan-out hedge itself: the publisher says BUY, the inverted account sells, the rest buy, and the group holds both sides of the same market the moment they fill. That is deliberate and useful when you're fading the leader on your own broker account — and an account-closure event on a funded one. Prop firms judge the resulting positions, not the intent: Apex bans opposing positions *"across multiple accounts"*, and Topstep treats a hedge as prohibited *"even if the overlap is brief or unintentional"* and *"cannot be appealed"*.

SocketTrader checks this **before** any order is written, comparing at the underlying level so a long MNQ against a short NQ counts as one hedge. Behaviour is set by `hedge_guard`:

| Mode | Behaviour |
|---|---|
| `warn` *(default)* | Orders fire; a sticky alert names the conflicting accounts and sides |
| `block` | The **entry** legs are refused entirely and logged as skipped |
| `off` | No check |

When any account in the conflict is marked as a [prop account](#prop-firm-mode), the guard **escalates to `block` automatically** — whatever `hedge_guard` is set to, including `off`. For those accounts an opposite position across accounts is an account-closure event, not a strategy.

Two things are never affected: **exits and reversals always flow** regardless of mode (stranding a live position is its own hazard), and a fan-out where *every* account inverts is not a conflict — the whole group simply fades the publisher together.

The web UI additionally shows a **hedge alarm** for positions that already exist, whatever their cause, since a rejected entry or an exit that failed on one account can produce the same shape without any invert setting.

---

## Round-Robin Mode

Copy trading gives every account every trade. **Round-robin** spreads trades across accounts instead: link accounts into a pool, and each **entry signal** fires on exactly **one** pool member — drawn randomly, with no account hit twice until every pool account has traded once. Then a fresh random round starts, never opening with the account that just traded, so two consecutive signals never land on the same account.

Both modes run side by side. With 4 accounts — 2 copy + 2 round-robin:

```
Signal 1  →  Sim101 ◀  Sim102 ＋           RR-A ⟳
Signal 2  →  Sim101 ◀  Sim102 ＋                    RR-B ⟳
Signal 3  →  Sim101 ◀  Sim102 ＋           RR-B ⟳   (new round, random)
Signal 4  →  Sim101 ◀  Sim102 ＋   RR-A ⟳
```

The dashboard notes each draw (`→ 3 accts · RR→RR-A`), and `⟳` marks pool accounts in the balances view.

How the pool handles each command:

| Signal | Round-robin behavior |
|--------|----------------------|
| `PLACE` (entry) | Goes to the **next account in rotation** only — this is what advances the round |
| `CLOSEPOSITION` / `CLOSESTRATEGY` / `CANCEL` / `CHANGE` (exits) | Fan to the **whole pool** — only the account actually holding the position/order matches; the rest are ignored by NinjaTrader. Exits never consume a rotation turn |
| `REVERSEPOSITION` | The rotation pick gets the reversal (its turn); every **other** pool account gets a `CLOSEPOSITION`, so whichever account holds the old position still exits |

Notes:

- **Copy or round-robin, never both** — the picker keeps a conflicted account as a follower and tells you. The leader is always copy-traded (it anchors the P&L display).
- **Per-account [profiles](#per-account-profiles) and [risk limits](#risk-management) still apply.** A pool account's turn goes through its own profile (size, qty, AI gate, …); if its profile skips the entry, that turn is consumed — the trade is not re-routed. An account locked by its session stop/target is passed over and forfeits its turn until the pool reshuffles.
- **Symbol filters re-route instead.** A pool account whose [symbol filter](#per-account-profiles) excludes the signal's market is never drawn for it — the entry goes to the next eligible pool account, and the filtered account **keeps its turn** for a market it does trade. If no pool account trades that market, the rotation simply sits the signal out (copy accounts are unaffected).
- **The rotation survives restarts** within the same futures session (saved with session state); changing the pool membership starts a fresh round.
- The pool is saved as `roundrobin_accounts` in config and restored on the next run.

---

## Micro Contract Mode

Flip one switch and every incoming signal trades the **CME micro contract** instead of the full size — same market, same direction, same contract month, ≈1/10 the size. Press `S` → `7` to toggle. The setting persists in config, and a `◆ MICROS` badge appears in the header status bar while active.

```
IN   PLACE;SimAccount;NQ 06-26;BUY;2;MARKET;;;DAY;;;NQ_Med;1044
OUT  PLACE;YourAccount;MNQ 06-26;BUY;2;MARKET;;;DAY;;;NQ_Med;1044
```

Quantity is **not** rescaled — 2 NQ becomes 2 MNQ (≈1/10 the notional exposure). Translation is a lookup table, not an "M" prefix, because micro symbols aren't uniform (Russell is `M2K`, silver is `SIL`):

| Full | Micro | | Full | Micro |
|------|-------|-|------|-------|
| ES  | MES — Micro E-mini S&P 500      | | CL  | MCL — Micro WTI Crude Oil     |
| NQ  | MNQ — Micro E-mini Nasdaq-100   | | NG  | MNG — Micro Henry Hub Nat Gas |
| YM  | MYM — Micro E-mini Dow          | | BTC | MBT — Micro Bitcoin           |
| RTY | M2K — Micro E-mini Russell 2000 | | ETH | MET — Micro Ether             |
| GC  | MGC — Micro Gold                | | 6E  | M6E — E-micro EUR/USD         |
| SI  | SIL — Micro Silver (1,000 oz)   | | 6A  | M6A — E-micro AUD/USD         |
| HG  | MHG — Micro Copper              | | 6B  | M6B — E-micro GBP/USD         |

Behavior notes:

- **Unmapped symbols are sent unchanged** (e.g. `ZB` has no true micro) with a one-time warning in the dashboard and log — the signal still fires, at full size.
- Signals already micro (`MNQ`, `MES`, …) pass through untouched.
- `CLOSEPOSITION` / `REVERSEPOSITION` signals convert too, so server-driven exits target the micro position you actually hold.
- **Toggle while flat.** A position opened before flipping the switch keeps its original symbol — an exit signal arriving after the flip targets the micro symbol instead of your old full-size position. Manual close (`C`) and hard-stop flatten always act on the real positions NinjaTrader reports, regardless of this setting.
- Extend or override the table with a `micro_map` dict in the config file; map a symbol to itself to opt it out (`"GC": "GC"`).

---

## Per-Account Profiles

Copy trading fans identical signals to every account. **Profiles** let each account — the leader included — trade the *same signal its own way*. Press `S` → `8`, pick an account, and shape it:

```
┌─ DEFAULT RULE — Sim102 ──────────────────────────────────┐
│  1.  Entries       on                                    │
│  2.* Size          micros                                │
│  3.* Contracts     fixed 2 · cap 5                       │
│  4.  Direction     normal                                │
│  5.* Entry delay   500ms + 0..250ms jitter               │
│  6.* Stagger       3 tranches × 2000ms                   │
│  7.  ATM override  inherit                               │
│  8.* AI gate       ollama · llama3.2                     │
│  9.  Reset verify  inherit (global)                      │
│  * = set here · number = edit · -number = reset field    │
│  Exits are never blocked, delayed, or AI-gated.          │
│  ENTER = done                                            │
└──────────────────────────────────────────────────────────┘
```

Each account has a **default rule** plus optional **scoped rules** keyed by symbol and/or the publisher's strategy name — built for multi-strategy, multi-symbol setups (e.g. *invert just `algoNQmed` on this account, trade everything else straight*). The first matching scoped rule overrides the default, so order matters; a rule written for `NQ` automatically covers `MNQ` too; strategies are matched by the exact name the wire sends, case-insensitively. A manual order (terminal `O` or the web ticket) carries its ATM template as that name, so an account that is entries-off by default but opened up for `NQ-Sides` takes a ticket order placed under the `NQ-Sides` template, with that rule's sizing. Scoped rules are edited here (`R` on the account's profile screen), in the web UI's account editor (*Scoped rules*, with pickers fed by the strategy names actually seen from your publisher), or in config. A `◆ PROFILES` badge shows in the header while any profile is active.

**Symbol filter (`S` on the profile screen).** Before any rules apply, an account can be restricted to the only markets it trades — e.g. `GC` for a gold-only account, `NQ ES` for an index account. Signals for anything else are simply ignored *for that account* (shown as a skipped leg), while every other account trades normally — and the filtered account still participates fully, copy-trade or round-robin, in the markets it does accept. Micro twins count as the same market (`GC` covers `MGC`, `NQ` covers `MNQ`). Some publisher strategies are symbol-specific and some trade several markets; the filter makes an account deaf to the markets you didn't give it, whichever strategy fires the signal. Exits are never filtered — if you tighten a filter while a position is open, its closes still flow.

| Rule field | What it does |
|------------|--------------|
| **Entries** | `off` blocks **new entries only** for that scope — exits always flow. In a scoped rule, `inherit` takes the account default: on an **ENTRIES OFF** profile a rule that leaves Entries at INHERIT **never enters**, even with strategies listed in it — set it **ON** for the strategies the account should trade. Such rules are flagged `⚠ never enters` in the summary, the editors and the log |
| **Size** | `inherit` the global micro toggle, or force `micros` / `full` for this account regardless of what the leader trades |
| **Contracts** | `copy` the publisher's quantity, a `fixed` count, or a `multiplier` (`x0.5`, `x10`), plus a hard per-entry `cap` |
| **Direction** | `invert` fades the signal — BUY↔SELL flipped. Non-market entries are skipped (their price levels are for the other side) and publisher `CHANGE` orders are dropped; the account's own ATM template manages its stops |
| **Entry delay** | Fixed ms + optional random jitter before entries fire |
| **Stagger** | Split each entry into up to 10 tranches at an interval (5 contracts in 3 tranches → 2/2/1). Tranche order ids get unique `~T2`, `~T3`… suffixes, and publisher exits (`CLOSESTRATEGY` / `CANCEL` / `CHANGE`) are fanned out to every tranche |
| **Max trades** | Most entries the account takes on **each** strategy the rule covers per session (`0` = no cap). The count starts at 0 at the 4:20 PM ET session reset and survives a restart. An entry counts once it is written to NinjaTrader: a staggered entry counts once, and one NinjaTrader rejects gives its count back. Skipped and gated signals never count, nor do your own manual trades. Over the cap the entry is skipped (`max trades: 3/3 this session on …` in the log); a reversal is downgraded to a close, so exits always go through. A delayed or staggered entry is checked again when it writes. On the default rule it caps every strategy, each with its own count |
| **ATM override** | A different ATM template for this account — e.g. a micro-sized stop template for a micro account |
| **Reset verify** | How an opposite-direction entry flips a standing position on the same market. A **filled, quiet** position flips as one NinjaTrader `REVERSEPOSITION`: NinjaTrader cancels the old bracket, submits the close and the new entry together, and submits the new ATM's bracket **before the new position exists**. A standing entry that may still be in flight takes the sequenced path instead — one close, **proof** NinjaTrader shows the market flat, then the entry, and **no entry without that proof**. `inherit` follows the global toggle (default **on**); `off` keeps the legacy fixed 1.5 s settle on the sequenced path (not recommended — the entry can net against a close NinjaTrader has not filled) |
| **AI gate** | Ask an AI to approve, veto, or shrink each entry (below) |

**Exit priority is absolute.** No profile setting can block, delay, or AI-gate an exit. A `REVERSEPOSITION` a rule won't take as a new entry (disabled scope, inverted limit order, sized to zero) is downgraded to `CLOSEPOSITION` so the old position still closes. Pausing, a session stop, or a hard lock aborts pending delayed/staggered entries before they fire.

### AI Signal Gate

Route an account's entries through an AI before they hit NinjaTrader. The model receives the proposed order plus session context (P&L, open positions, time of day, your custom guidance) and must answer:

```json
{"decision": "allow" | "skip", "qty": 2, "reason": "size down into FOMC"}
```

- **Providers:** `anthropic` (official SDK, default model `claude-opus-5` — set `claude-haiku-4-5` for the lowest latency), `openai` (`gpt-4o-mini` default), `ollama` (local, `llama3.2` default), or `custom` — any OpenAI-compatible endpoint (LM Studio, vLLM, llama.cpp server, …).
- **API keys** are read from environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or your own) — never stored in config.
- The AI can only **veto or shrink** an entry; it can never increase size, and exits never pass through it.
- **Fail-closed by default:** if the AI errors or times out (default 8s), the entry is skipped. Set `on error: allow` per rule to trade through outages instead. Every verdict is logged with its latency and reason.
- Entries gated by AI (or delay/stagger) run in the background — other accounts' legs fire immediately and are never held up.

### Config

Profiles persist in `.voidorigin_config.json` (in the [data home](#where-your-data-lives)) under `account_profiles` and are fully hand-editable:

```json
"account_profiles": {
  "Sim102": {
    "default": { "size": "micros", "qty_mode": "fixed", "qty_value": 2, "delay_ms": 500 },
    "rules": [
      { "symbols": ["NQ"], "strategies": ["NQ_Med"], "stagger_entries": 3, "stagger_interval_ms": 2000 },
      { "strategies": ["algoNQmed"], "enabled": false },
      { "symbols": ["ES"], "direction": "invert",
        "ai": { "provider": "ollama", "model": "llama3.2", "timeout_ms": 5000, "on_error": "skip",
                "instructions": "Skip entries in the first 2 minutes after CPI or FOMC releases." } }
    ]
  }
}
```

Accounts without a profile behave exactly as before — identical copy of the leader's signal.

**In sync means each account holds what SocketTrader sent it** — not what the leader holds. An account with no rule for a strategy and its entries off, one that trades a strategy inverted, sized to micros, or a strategy the leader skips, is in sync. A follower reads **OUT OF SYNC** only when something actually went wrong, and the red banner says what and where: a copy entry written to it more than 20 s ago that never filled while the leader still holds that signal (refused or lost), a close sent more than 20 s ago that has not gone through, or a position SocketTrader never placed that the leader does not hold either. Round-robin accounts are never compared.

**Reset verify (global).** An opposite-direction entry over a standing position is a flip, and the router picks the flip NinjaTrader can do safely. A **filled, quiet** position (shown on the book, no entry still working on that root per NinjaTrader's log) flips as one `REVERSEPOSITION`: NinjaTrader cancels the old ATM's bracket, submits the close and the new entry together, and submits the new ATM's bracket before the new side exists — measured on SimTEST 2026-10-16, about 7.5 s from the command to a protected position, with the reversed-away strategy gone afterwards so a late publisher close for it is a no-op. Anything that may still be in flight takes the sequenced path: one close (`CLOSESTRATEGY` on the standing entry's own id, or a plain `CLOSEPOSITION` when nothing is attributed), a watch until NinjaTrader shows the market flat, then the entry. With NinjaTrader's log in view, flat counts only once the log shows NinjaTrader has read that `CLOSESTRATEGY` (a NinjaTrader behind on its incoming folder has not even placed the entry the close is for); after 15 s without that, the book is trusted. If a newer signal takes the market the other way while the entry waits, the waiting entry is dropped (`LEG SUPERSEDED`) — the account follows the newer signal — instead of the reset closing the newer strategy's position. Nothing else is written in between — NinjaTrader's `CLOSESTRATEGY` cancels the bracket first and submits its close only after those cancels are acknowledged, and a `CLOSEPOSITION` read inside that window closes the position a second time (that pair turned a 1-lot short into a bracketless long on 2026-10-16). The plain close follows a `CLOSESTRATEGY` only when NinjaTrader's log answered *unknown strategy* for every id, or when the position is still showing after 20 s and the log shows no close working. **No entry goes out without proof of flat**: if NinjaTrader never confirms within the watch budget (about a minute), the entry is not placed and a sticky alert says so. The global default — a **RESET VERIFY** button in the web UI's Session card, or the `"reset_verify": "on" | "off"` key in `.voidorigin_config.json` — ships **on**; **off** keeps the legacy fixed 1.5 s settle on the sequenced path. Override per account or per scoped rule (`inherit` follows this global). The web UI's **Rev** button takes the same flip: the position's own ATM template (the session default as fallback, and a refusal rather than a bare reversal), a strategy id the ledger can target later, and the sequenced path when an entry is still working.

**Opposite entries always reset.** An entry the other way over a position the same account already holds on that contract is never written as a plain `PLACE`, whatever `multi_strategy` is set to: netting a position flat cancels nothing, so the first ATM's stop and target stay working with nothing to protect, and the first one to fill opens a position nobody ordered. Such an entry takes the reset above (reverse, or close, prove flat, enter). What counts as "holds": the bridge's book, or — when the bridge is off or stale — NinjaTrader's own position lines, the fills engine's open lots, or an entry still in flight. The reset needs a way to prove the market flat afterwards (the bridge's book, or complete ATI state dumps); an install with neither in view writes the entry as sent, as it always did. Orders fired by hand from the web UI are yours and are written as sent. If a leftover bracket ever does open a position, the trade log names it for the strategy whose bracket it was — `NQ-MSSComp (leftover stop)` — never `Manual`, which is reserved for orders with no SocketTrader entry behind them at all.

**Feed gate (global).** With the bridge AddOn's feed watchdog running (see `addon/README.md`), every snapshot says whether NinjaTrader is still receiving prices. While it says `stale` or `reconnecting`, signal-driven entries are refused with a sticky alert, and a `REVERSEPOSITION` is cut down to its exit: an order sent into a dead feed fills at a frozen quote and its bracket is never managed. Exits and orders fired by hand always go through. The verdict has to be fresh (15 s) and the bridge connected; no verdict means no gate. `"feed_gate": "on" | "off"` in `.voidorigin_config.json`, **on** by default.

**Signal expiry (global).** Each entry the publisher sends carries its own deadline in the envelope, beside the ATI string — `"expiry": "2026-12-09T15:55:00-05:00"` (ISO-8601 with an offset; usually 15:55 New York the same day, sometimes minutes after the entry). The server sends no close when that time comes: SocketTrader keeps the clock. When an entry file is written, its deadline is recorded against that entry's strategy id on that account (`EXPIRY SET` in the log); at the deadline a `CLOSESTRATEGY` for that id is written on every account that took the signal, so NinjaTrader cancels **that ATM's** stop and target and closes **its** contracts. Another strategy's position on the same contract is not touched, and no `CLOSEPOSITION` is sent. In the trade log the row reads `expiry` where a stop-out reads `stop`.

- A trade that is already out when its time comes gets no file when the account is flat on that contract. If a teammate strategy still holds the contract the id is closed anyway and NinjaTrader answers "unknown strategy" — nothing happens, and the log says the trade was already out.
- The clock stops when the trade is closed some other way first: its own stop or target (the contract goes flat), a publisher close, an opposite-direction reset, a flatten.
- An entry that **arrives after its own deadline** (a reconnect replaying the queue) is not placed; a reversal in that state still closes what stands. A delayed, AI-gated or staggered leg whose deadline passes before its write is not written.
- Clocks are saved to `.voidorigin_pnl/expiries.json` and survive a restart. A deadline that passed while the app was closed is acted on as soon as it is back and can see the account.
- If NinjaTrader itself was restarted after the entry it no longer knows the strategy id. When that trade is all the account holds on the contract, the plain close is written instead (the same result). When another strategy shares the contract nothing can be closed selectively from outside, so nothing is closed and a red, sticky alert says to close that trade by hand.
- Orders fired by hand have no deadline. `"expiry_close": "on" | "off"` in `.voidorigin_config.json`, **on** by default.

### Export & import

A setup you've proven on one account shouldn't have to be retyped on the next. A profile travels as a small JSON document:

- **Terminal:** `S` → `8` → account → `E` writes it to `~/SocketTrader-profile-<account>.json` (or a path you give). `I` on any account's profile screen replaces that account's profile with a copy of **another account's**, or with an exported **file** — from this machine or another.
- **Web UI:** open the account's editor → *Export / import*: **EXPORT FILE** downloads the document, **IMPORT FILE** loads one, and the chips copy another account's profile straight over.

An import **replaces the whole profile** (you're asked first when the target already has one); the source is untouched. Risk limits (session target / stop) are per-account money settings, not part of a profile, and never travel with it.

```json
{
  "socket_trader_profile": 1,
  "app_version": "0.22.0",
  "exported_from": "Sim102",
  "exported_at": "2026-09-29T14:03:00Z",
  "profile": {
    "default": { "size": "micros", "qty_mode": "fixed", "qty_value": 2 },
    "rules": [ { "strategies": ["algoNQmed"], "enabled": false } ]
  }
}
```

A bare `account_profiles` entry (just the `profile` part) imports too, and every import goes through the same sanitizer as the config file. **AI gates** follow the same rule as everywhere else: the terminal's export and import, and an account-to-account copy, carry them; a file exported or imported through the browser does not, because the web API never handles a gate's endpoint or key env var — the exported file says so, and an import tells you when it dropped one.

### Global Strategy → Symbol Filter

When a publisher strategy trades several markets but you only want some of them, a **global filter** restricts it in one place instead of per-account rule pairs: a listed strategy only *enters* trades on its listed symbols, **on every account** (micro twins included — `GC` covers `MGC`). Strategies not listed are unrestricted.

Set it from the terminal (`S` → `8` → `G`), the web UI (STRATEGY modal → *Strategy → symbol filters*), or config:

```json
"strategy_symbols": {
  "GoldStrat":   ["GC"],
  "NasdaqStrat": ["NQ"]
}
```

Nothing has to be typed from the log: both editors offer **clickable pickers** — strategies come from your installed ATM templates (★) and from names actually seen on the wire (remembered across restarts as `strategies_seen`), symbols from the futures catalog. In the web modal each filter is a **collapsible row**; expand it to toggle symbols on and off.

Filters key on **ATM-template identity**, not the literal wire spelling: a filter saved against the template `GC-MacroZoneB` also catches the publisher's `macro_zone_b` (and any `atm_aliases` redirect), because both collapse to the same name once a known instrument-root prefix, case, and separators are stripped. So picking the template restricts the *strategy* — on every market it signals — and you never need to know how the publisher spells it.

A blocked entry is dropped before any leg — including the round-robin draw — exists, so no rotation turn is burned. Exit priority holds everywhere: closes are never filtered, and a reversal for a filtered-out market is downgraded to a `CLOSEPOSITION` for every account so the old position still exits. Per-account scoped rules still apply on top for accounts that need to deviate from the global map.

### Multi-Strategy Mode

Publishers that run **several strategies** typically send each entry as a stateless pair — `CLOSEPOSITION` on the instrument, then the `PLACE` — meaning *"reset my position, then open."* Perfect for one strategy; with two strategies sharing a market the pairs interleave, and strategy B's close flattens the position strategy A opened seconds earlier: **open → closed 2s later → reopened**, with the account ending up holding one strategy's size instead of both.

```json
"multi_strategy": true
```

turns the router strategy-aware. Every entry written is remembered in a **strategy ledger** (which strategy id opened what, per account and market), the publisher's envelope attributes each close to its sender, and each close is then answered per account:

| The sender... | The close becomes |
|---|---|
| holds nothing on this market (or the account is flat) | **skipped** — nothing of theirs to close |
| shares the position with other strategies | **`CLOSESTRATEGY` on its own entry ids** — its contracts close, its ATM bracket dies, teammates' positions stand |
| is the sole holder | the original full close, unchanged |

Same-direction entries then simply **stack** — each strategy holds its own position side by side, and `max_contracts` (when set) becomes the **aggregate cap** on the market: a full stack skips the entry, a partial fit resizes it. An **opposite-direction** entry never nets into a teammate's position: the market is fully closed first (the publisher's reset, restored) — the standing entry's ATM strategy is cancelled or closed **by its own id** , the market is watched until NinjaTrader shows it flat, and only then is the entry written — and on `prop` / `close_before_open` accounts the close-confirm-enter engine handles it as always, now keeping a same-direction stack (cap required) instead of resetting it.

Fail-safe by construction: scoping and skipping require the [live trade monitor](#optional-live-trade-monitor)'s fresh position book **and** a ledger that fully accounts for the position. No AddOn, no envelope attribution (manual orders, other publishers), a restart, unattributed contracts, direction drift, or a micro/full twin on the book — any of these and the close passes through **verbatim**, exactly as with the flag off. The mode can suppress churn; it can never leave a close unfired in a state it cannot prove.

### Front-Month Roll Guard

A publisher still signalling an **expiring contract month** gets every entry rejected broker-side — deliverable metals go *"Liquidation only, contract is about to be expired"* near first notice, days before the month itself. SocketTrader corrects the month **before the fan-out**, from a front-month map it already holds when the signal lands (no lookup on the hot path):

- **With the bridge AddOn**: on every connect, and once per day, the app asks NinjaTrader for the contract *it* would trade per root (`Instrument.GetInstrument` under NT's own rollover schedule) and caches the answer in config (`front_months`). Recompile the AddOn once to enable this — an older build simply refuses the query and the calendar takes over.
- **Without it**: a built-in calendar per product family — deliverable metals/ags roll a week before the delivery month (first-notice window), energy rolls off mid-way through its prior month, financials trade into the contract month like NT does. Whichever source names the **later** month wins, so a stale cache can never drag a signal backward.

Corrections only ever move **forward** and only on cataloged roots: a deliberate back-month signal and any exotic typed contract pass through untouched. Exits follow the roll — a rolled entry lives in the new month, so its closes must too — and every rolled `CLOSEPOSITION`/`REVERSEPOSITION` *also* sends plain closes for the **original** month in both contract sizes, so a position opened before the roll can never be stranded (NT no-ops whichever variants aren't held). Each roll is logged (`MONTH ROLL`) and flashed in the dashboard (`↷ ROLLED SI 09-26 → SI 12-26`). The same calendar drives the web ticket's contract picker, so manual orders stop offering dead months too.

---

## Prop Firm Mode

Futures prop firms (Apex, Topstep, MyFundedFutures, Take Profit Trader, Tradeify, Bulenox, Elite, FundedNext, Alpha, Lucid, …) ban configurations an ordinary broker account is free to run — and they judge the **resulting positions, not intent**, with account closure and profit forfeiture on the line. Mark an account as a prop account (`S` → `8` → account → `P`, the web UI's profile modal, or config) and SocketTrader enforces the rules an order router *can* enforce:

1. **One position at a time — an entry RESETS the account, confirmed close-before-open.** When a signal is about to open a position on a prop account, **everything the account holds is closed first — the entry's own market included** — the close is **verified against NinjaTrader** (never assumed), and only then does the entry fire. If the close cannot be confirmed, the entry is **withheld** with a sticky alert — a missed trade is recoverable, a rule violation is not. Two strategies signalling two markets (your GC position, then an NQ entry) can never stack. Closing the same market too is deliberate: per the NT8 OIF docs `CLOSEPOSITION` cancels the instrument's working orders, but an opposite-direction fill merely **nets** the position — the old ATM's stop/target would stay live on a flat account and either could re-open it later — and a same-direction re-entry would stack contracts toward the firm's cap (the same cap-evasion pattern MFFU names a breach for micro/full twins). A `REVERSEPOSITION` is the one flow that keeps its own market — the reversal itself flips it — while every *other* market it holds is swept right behind it. **Just-written orders count as held**: an entry or reversal the router wrote that NinjaTrader hasn't shown as a position yet (a market order mid-fill, a resting limit entry) is tracked in-flight for 2 minutes, so a burst of signals seconds apart can't stack a second market; a limit entry older than that is invisible again until it fills.

   The whole decision is made **client-side, at signal time** — the publisher does not need to (and should not) send a precautionary close before an entry, and accounts *not* marked `prop` never have positions closed for them, so multi-market and multi-direction trading stays available on ordinary broker accounts. With the [live trade monitor](#optional-live-trade-monitor) streaming, the client already holds every account's position book when the signal lands: a **fresh book that shows nothing to close lets the entry fire immediately**, skipping the pre-entry NinjaTrader snapshot. Anything else — something to close, a stale or disconnected stream, an account missing from the dump, an outage-shaped `$0.00` balance — falls back to the confirmed snapshot path above; closes only ever fire off a fresh NinjaTrader dump, never off the cached book.
2. **No opposite sides across accounts.** The [hedge guard](#cross-account-hedging) escalates to `block` whenever a prop account is part of an opposite-entry fan-out, and before a prop entry fires, any *other* managed prop account still holding the opposite side of that **product group** is flattened first (Tradeify scopes the ban to whole groups — long ES against short NQ counts; Apex names ES-vs-NQ opposing illegal outright).
3. **Flat by the close.** Prop accounts are auto-flattened at their flat-by-close time — and the flatten is verified, retried, and alarmed if it fails — with new entries refused from the cutoff until the 18:00 ET reopen (Friday's cutoff holds through the weekend). Deadlines differ per firm, so naming the firm picks safe times:

| `prop_firm` | Firm's own deadline | Auto-flat | Entry cutoff |
|---|---|---|---|
| `apex` | auto-liquidates 4:59 PM ET | 4:57 PM | 4:55 PM |
| `topstep` | flat by 4:10 PM ET, staff flatten from 4:08 | 4:05 PM | 4:02 PM |
| `mffu` | held past 4:10 PM ET **breaches the account** | 4:07 PM | 4:05 PM |
| `tpt` | auto-closes 4:55 PM ET | 4:52 PM | 4:50 PM |
| `tradeify` | auto-closes 4:59 PM ET (not a breach) | 4:57 PM | 4:55 PM |
| `bulenox` | flat by 3:59 PM CT | 4:57 PM | 4:55 PM |
| `elite` | 1 min before each instrument's close | 4:57 PM | 4:55 PM |
| `fundednext` | flat by end of trading day | 4:57 PM | 4:55 PM |
| `alpha` | closed before **4:20 PM ET** | 4:17 PM | 4:15 PM |
| `lucid` | auto-liquidates 4:45 PM ET | 4:42 PM | 4:40 PM |
| *(none / unknown)* | — | 4:57 PM | 4:55 PM |

Override per account with `prop_flat_et` / `prop_cutoff_et` (`"HH:MM"` ET). Config shape:

```json
"account_profiles": {
  "APEX-123456": { "prop": true, "prop_firm": "apex" },
  "TST-789":     { "prop": true, "prop_firm": "topstep", "prop_flat_et": "16:00" }
}
```

**Close-before-open without prop mode.** An ordinary broker account can opt into the same one-position-at-a-time entry behavior — the close-everything-then-place the publisher's server used to send — with `"close_before_open": true` in its profile. It gets the full entry engine (reset semantics, confirmed closes, the live-book fast path, in-flight tracking) but **none of prop's time rules** (no entry cutoff, no flat-by-close) and it is never swept by other accounts' cross-account hedge preemption — that ban is a prop-firm rule. Accounts with *neither* flag are never preemptively closed at all: that's how you run multi-market / multi-direction. One publisher-contract note for those unflagged accounts: a strategy that **flips direction must send `REVERSEPOSITION`** (and exits `CLOSEPOSITION`/`CLOSESTRATEGY`) — a bare opposite `PLACE` into a held position only nets it, leaving the old ATM bracket working.

```json
"account_profiles": {
  "Cash-001": { "close_before_open": true }
}
```

Prop entries run as background legs (the confirmation can take a few seconds); the dashboard shows `⏳ PROP one-trade rule — closing …` and then `✔ PROP entry placed`. Simple entries across many prop accounts share **one** close-confirm-enter wave, so the group lands together. Exits, as everywhere else in SocketTrader, are never blocked or delayed — a `REVERSEPOSITION` fires immediately and the one-position sweep trails it.

**What marking an account prop does *not* cover** — rules no order router can enforce, which remain on you and your publisher: news-window blackouts (MFFU ±2 min, TPT ±1 min, Alpha ±2 min on funded accounts — consider the [AI gate](#ai-signal-gate) with event instructions, or `P` pause), minimum hold times (Elite: 10 s hard rule; FundedNext/Lucid flag scalps), no-DCA rules (Elite bans adding to losers), consistency percentages (payout gates, not order rules), and most importantly **each firm's automation policy** — Apex 4.0 prohibits automation outright, Take Profit Trader requires every trade be manually executed, Alpha bans bots, Elite/Bulenox require approved tools/written approval. A copier fanning out a human's manual trades is the sanctioned pattern at most firms; a fully automated publisher is not compliant everywhere. **Verify your setup against your firm's current rules — see [`PROP_RULES.md`](PROP_RULES.md)** for the per-firm research (official sources, quoted and linked) behind every number above.

---

## Manual Trading & Web UI

Press **`O`** in the terminal to submit your own order: side (long/short), instrument, contracts, market or limit (with price), and ATM template (ENTER = session strategy). A manual order is dispatched through the **same pipeline as a publisher signal** — it fans out to the leader, followers, and the round-robin rotation, and every per-account profile (symbol filter, micros/full sizing, contract count, ATM override, AI gate) applies. Manual orders always carry an ATM template so stops/targets are attached, and a unique `man…` signal id. Session hard/soft locks block manual trading; **pause does not** — pause mutes the publisher, not you.

A **web UI** starts automatically with the app and prints its address at launch (default `http://127.0.0.1:8720`; it binds to localhost only). It's built for clicking, not typing — everything below is a button, chip, or stepper:

It is a **trading companion**, not a replacement for the terminal: it does two jobs — place trades and manage accounts — and does them without making you type.

| Panel | What you can do |
|---|---|
| **Top bar** | Session state, READY, **NT LINKED/OFFLINE**, ATM template, micro mode, signal count — plus **PAUSE** and **FLATTEN ALL**, always visible wherever you are on the page |
| **Order ticket** | BUY/SELL toggle · a real **instrument picker** (25 CME products grouped by asset class, searchable, with micro twins and pinnable ★ favourites — populated before you've traded anything) · `−`/`+` contract stepper with 1/2/3/5/10 quick picks · MARKET/LIMIT · ATM dropdown · a submit button that reads back the exact order |
| **Accounts — live from NinjaTrader** | **Every account NT reports**, not just configured ones: cash, NT's realized P&L, session P&L, open positions with average entry, and working-order count. Role buttons (**L/F/R/–**) reassign leader, follower, round-robin or off in one click; **FLAT** flattens that account; click the name to edit it |
| **Open positions** | Every account's live positions with side, size, average entry, and a per-position **CLOSE** |
| **Account editor** | Risk limits (target/stop with OFF/SOFT/HARD buttons) and the trade profile — symbol filter chips, entries on/off, size, contracts mode + cap, direction, delay, stagger, ATM override — all clickable. A **Scoped rules** section adds, reorders and deletes per-symbol / per-strategy exception rules (invert one strategy, size another down, block a third), with strategy pickers fed by the names actually seen on the wire; fields left INHERIT fall back to the account default, and a terminal-configured AI gate survives web edits and follows its rule when reordered |
| **Session** | Reconnect, micro toggle, reset P&L, session ATM strategy, and the live round-robin rotation state |
| **Activity** | The same signal and alert feed shown in the terminal dashboard |
| **P&L tab** | The trading calendar — month stats, equity curve, heat-mapped days, and a full per-day breakdown (see below) |

**The account grid is real, live NinjaTrader data.** NinjaTrader answers `ACCOUNTS`, `POSITIONS` and `ORDERS` with the same full state dump, so the app keeps **one snapshot stream**: a single background reader takes that dump about once a second, never two at once, and everything that needs NinjaTrader's state — the dashboard, the balance monitor, fill confirmation, flattens and their verification — reads from it. A browser poll or a click never waits on a dump of its own: an order file is written the moment you submit, and a flatten cancels and closes from the snapshot already in hand. The *proof* that an account is flat is watched for, not slept through: the button answers on the first post-close witness — the AddOn's next position push when the live bridge is on (sub-second), or the first complete state dump requested after the closes — and a close that has not landed is watched for several seconds before it is called incomplete. On a busy morning that dump can run to 50–70 KB and take seconds to arrive, which is exactly when five overlapping readers used to make it slower still. When NinjaTrader itself is slow — seconds per dump, or dumps cut off at the cap — the stream backs off to a multiple of the dump's own length and routine readers take the newest dump they have, because a client that keeps asking is adding to the very load that delays fills and ATM brackets; a flatten still asks for a fresh one.

**The instrument picker never depends on history.** Contract months are computed per product family — quarterly (Mar/Jun/Sep/Dec) for equity index, rates and FX; every month for energy; Feb/Apr/Jun/Aug/Dec for gold; Mar/May/Jul/Sep/Dec for silver and copper — and rendered as `ROOT MM-YY` (e.g. `NQ 09-26`), the form the OIF signals use. Anything unusual can still be typed.

Config keys: `webui_enabled` (default `true`, set `false` to disable) and `webui_port` (default `8720`; if busy, an ephemeral port is used and logged). The connection bootstrap (server, token, incoming directory) still happens in the terminal on first run, and **AI gates are terminal-only** — see below.

### P&L calendar

The **P&L** tab in the web UI is a standalone day-by-day trading record — no broker statement, no extra account data, nothing new asked of NinjaTrader. It is built from two things the app already watches: the same live account snapshot the dashboard polls, and the strategy identity every entry write already carries.

- **Calendar** — the current month (navigable back through history) as a Mon–Fri grid with a weekly-totals column. Each day is washed green or red with intensity scaled to its P&L, and shows net, trade count and win rate. Days are keyed by **CME session close date**, so Sunday-evening trades land on Monday — the same convention as every session number in the app.
- **Month statistics** — net P&L, green/red days, day and trade win rates, profit factor, average day, best/worst day, current streak, plus a cumulative **equity curve**.
- **Day drill-down** — click any day for the full sheet: net P&L, trades, win rate, profit factor, average trade/win/loss, largest win/loss, gross profit/loss, long vs short split, average hold — then **by-symbol, by-strategy and by-account** breakdown tables, an intraday cumulative curve, and the complete trade log (**entered** and **exited** times, account, symbol, side, qty, strategy, entry → exit, hold time, P&L). Follower legs are tagged `copy` and rotation legs `round robin` beside the publisher's strategy name — the name itself is the same on every account, so a strategy's results add up across the group. A row with no strategy at all that was watched opening is `Manual`: a trade taken straight off a NinjaTrader chart.
- **REBUILD** — one press re-reads **every session NinjaTrader still has a log for, today's included** (not just the month on screen) and holds each recorded row against it. In the log every exit is matched to the entry it closed — a stop or target to its own ATM's entry, an expiry close to the entry it names — so a row carries that strategy's own entry, exit, times and P&L even when several strategies held the contract at once. A row the log agrees with is left alone, with the exact dollars NinjaTrader booked; a row matched to the wrong entry, an estimate or an "unobserved fill" is replaced, priced so the account's day still adds up to its recorded balance. A day the log cannot account for (the log starts after the session did, or trades were deliberately removed from that day) is left exactly as recorded and named in the answer, which stays on the page until dismissed. Month files are backed up first (`2026-12.json.bak-rebuild-…`). The same replay runs by itself at every start for the session in progress.
- **Corrections** — a row the recorder named wrong can be fixed without stopping the trader: put `{"v": 1, "rows": [{"day": "2026-10-08", "ts": <row ts>, "account": "Sim101", "strategy": "Gooping", "role": "follower"}]}` in `.voidorigin_pnl/corrections.json` (data home); it is applied once at the next start and removed.

**How the numbers are measured.** The per-day net is the change in each managed account's realized cash balance over the session — the same source and definition as the Session P&L tile, so commissions are included and the calendar always agrees with what you watched during the day. Trades are the drill-down layer: when a position closes, the account's cash move in that window is attributed to the market that closed, tagged with the strategy that opened it. When several markets close inside one poll window the move is split by contracts closed and the rows are marked `≈`; entry commissions and any other drift show up as their own **fees / unattributed** line instead of being hidden inside trade numbers. The balance-outage quarantine applies here too — a NinjaTrader feed drop can never mint phantom trades or a phantom red day.

History is recorded from the moment this version first runs (there is nothing to backfill from), persisted atomically one month per file under `.voidorigin_pnl/` in the [data home](#where-your-data-lives), kept indefinitely, and left untouched by **RESET P&L** — the calendar is a record, not a session counter. Windows and WSL runs write the same archive, so the calendar shows every day regardless of which one traded it; a write that lands while another writer changed the file is merged, never overwritten.

### Web UI security

The web UI can submit orders and flatten accounts, so the localhost bind is deliberately **not** treated as the security boundary — a browser on this machine can be pointed at it by any page you visit. Every request is checked three ways:

- **Token** — a random per-process secret is embedded in the page and echoed back in an `X-ST-Token` header. Requests without it are refused, so another site cannot drive your trading API, and it forces a CORS preflight that a cross-origin caller cannot satisfy.
- **Origin** — a request carrying a foreign `Origin` is rejected outright.
- **Host** — only loopback hostnames are accepted, which defeats DNS rebinding (a hostile domain re-resolved to `127.0.0.1`).

Requests must be `application/json`; the page is served with a strict CSP and `X-Frame-Options: DENY`. A hard-stopped session freezes settings changes, so risk limits can't be weakened while a lockout is in force. **AI gates cannot be configured over HTTP** — an AI gate names an outbound endpoint and an environment variable whose value is sent as a bearer token, so it's terminal-only; existing gates are preserved untouched when you edit a profile from the browser.
## Optional Live Trade Monitor

NinjaTrader's built-in TCP AT Interface only publishes state transitions (open / fill / cancel / close). It does **not** push live market prices or live unrealized P&L, so by default SocketTrader's session stop / target limits can only fire *after* a trade closes — NinjaTrader's own ATM template handles per-trade risk.

**NinjaTrader is read through the AddOn while it streams.** Positions, cash, realized P&L and average prices come from NinjaTrader's own account events — pushed on every change and every 5 s idle — and feed the dashboard, the P&L recorder, fill verdicts, an entry's pre-position read, the balance monitor and the proof-of-flat watches. The full ATI state dump (which NinjaTrader builds by serialising **every order of its session** on each request — 192 KB and hitting the 10 s cap on 2026-10-16 before a restart) is then requested only every 10 s (`"snapshot_interval_bridged"` in `.voidorigin_config.json`) and on demand — an entry write, a flatten, a cancel-by-id — instead of every second. Without the AddOn, or while its stream is stale, everything falls back to the 1 s dump stream as before. Working-order ids are the one thing the AddOn does not carry, so they always come from the newest complete dump.

If you want session limits to react **during** an open trade, install the optional `SocketTraderBridge` NinjaScript AddOn. It runs inside NinjaTrader and publishes live `cash`, `realized`, `unrealized`, `equity`, and per-position `last` price / P&L over a TCP socket on every tick.

With prop accounts under management the same stream doubles as the **live position book**: every line is a full dump of all accounts and open positions, so when a signal arrives the client already knows whether any prop account holds anything. A fresh book that shows nothing to close lets the prop entry skip its pre-entry ATI snapshot and fire immediately (see [Prop Firm Mode](#prop-firm-mode)). The same book is the fastest **proof of a flatten**: the AddOn pushes a line on every position event, so a flatten from the web UI or a session stop is confirmed the moment the post-close push shows the account holding nothing, instead of waiting on the next ATI state dump.

**Install:**

1. Copy `addon/SocketTraderBridge.cs` into:
   `Documents\NinjaTrader 8\bin\Custom\AddOns\`
2. In NinjaTrader: **Control Center → New → NinjaScript Editor**.
3. Press **F5** to compile. No restart needed — the AddOn hot-loads on successful compile.
4. The Output tab should print:
   `SocketTraderBridge listening on 127.0.0.1:36984 (this machine only; SocketTraderBridge.bind = any opens it to the network)`

**Port.** The AddOn listens on **36984** unless a `SocketTraderBridge.port` file next to its token says otherwise — and SocketTrader writes that file from its own *Live Monitor port* setting (`S → 9 → 4`) at every start, so moving the bridge is a setting, not a source edit. You must move it when NinjaTrader's own AT Interface is set to 36984 (the default is 36973): then a probe of 36984 reaches NinjaTrader's ATI, which hangs up on the bridge's JSON greeting — `read error: [WinError 10053] An established connection was aborted …` — and SocketTrader says so. Pick a free port (36999, say), then recompile the AddOn (F5) or restart NinjaTrader so it reads the new file.

**Bind.** The AddOn listens on **127.0.0.1 only** unless a `SocketTraderBridge.bind` file next to its token says `any`. SocketTrader writes that file at every start: `any` when it runs under WSL (classic NAT reaches Windows over the vEthernet subnet) or when `nt_host` points at another machine, `loopback` otherwise — so a native Windows install never offers the balance stream and the FLATTEN command to the LAN, and a WSL or two-machine setup keeps working after the AddOn is recompiled or NinjaTrader restarted. Repeated wrong tokens from one address are refused quietly for 30 s after three failures (one Output-tab line a minute, not one per attempt).

**Token.** SocketTrader writes the shared secret to `Documents\NinjaTrader 8\SocketTraderBridge.token`. That file is the truth the AddOn trusts: a second machine whose NinjaTrader folder is the same OneDrive folder **adopts** the token already there instead of overwriting it (otherwise each SocketTrader would knock the other's bridge offline at every start). Rotating is still yours: change `live_bridge_token` in the config of the machine that wrote the file, and the new one is published; delete the file to start over.

**Enable in SocketTrader:** `S → 9 → 1` to toggle. The menu shows three states:

- `disabled` — plain ATI only, session limits fire post-close.
- `enabled · active` — AddOn reachable, live P&L stream is flowing.
- `enabled · NOT REACHABLE` — user wants it on but the AddOn isn't responding. Usually means the `.cs` file wasn't copied, wasn't compiled, or NinjaTrader is down.

When the state is `enabled · NOT REACHABLE`, SocketTrader prints a yellow warning on startup and in the Setup menu so you don't miss it.

Full protocol, port customization, and security notes: see [`addon/README.md`](addon/README.md).

---

## Live Balances

Press `B` at any time to see all NinjaTrader accounts with real-time balances and session P&L:

```
  ╭─ BALANCES ─────────────────────────────────╮
  │  Sim101      $28,857.02  P&L: +$247.50 ◀  │
  │  SimXFAFK     $3,939.48  P&L: -$60.52      │
  ╰────────────────────────────────────────────╯
```

- Balances are queried live from NinjaTrader ATI
- Session P&L is calculated from the balance snapshot taken on connect
- `◀` marks the currently active account

---

## Risk Management

SocketTrader includes built-in risk controls that monitor your account balance in real time via the NinjaTrader ATI. Press `T` to configure.

> **There is no separate on/off toggle.** The dollar amount *is* the switch:
> - **Set a value** (e.g. `500` or `-300`) → that limit is **active**
> - **Set to `0`** → that limit is **disabled**
>
> By default both are `0` — SocketTrader will not interfere with your trading unless you explicitly set a limit. Target and stop are independent — you can use one, both, or neither.

### How It Works

1. On connect, SocketTrader snapshots your account balance from NinjaTrader ATI
2. Every 3 seconds, it polls your current balance and calculates session P&L
3. If P&L crosses your configured threshold, the appropriate action fires

### Session Stop

A **floor** for your session P&L. Triggers when P&L drops to or below this value. Set to `0` to disable.

- **Negative value** (e.g. `-300`): classic loss limit — stop out if you lose $300
- **Positive value** (e.g. `200`): profit protection — if you're up $500 and set stop to `200`, it triggers if P&L drops back to $200, locking in at least $200 of profit. Capped at 90% of current P&L to prevent accidental instant triggers

### Session Target

A **profit goal** for the session (positive dollar amount). Triggers when session P&L reaches or exceeds this value. Set to `0` to disable.

### Account Max Loss

The session stop resets at 4:20 PM. An **account max loss** does not: it is a floor under the account's balance, like a prop firm's maximum loss limit. When the account reaches it, SocketTrader flattens the account and **locks** it. The lock lasts through every session after and through restarts, until you clear it in the account's settings on the web page.

| Kind | Floor |
|------|-------|
| **Fixed** | starting balance − max loss; it never moves |
| **Trailing (end of session)** | follows the highest finished-session close up, max loss below it (Topstep's Maximum Loss Limit) |
| **Trailing (intraday)** | follows the highest balance seen, open profit included, max loss below it (Apex's trailing threshold) |

- The **starting balance** defaults to the balance when you save; enter the account size instead for a prop account.
- **Trailing stops at** caps how high a trailing floor can go: the starting balance for Topstep, the starting balance + $100 for Apex. Leave it blank to keep trailing.
- The floor is judged on **equity** (cash + open P&L) while the bridge AddOn streams it, on cash otherwise. The settings show which.
- Deposits and withdrawals SocketTrader has identified move the floor with them: money moved is not trading.
- Changing only the amount or the trailing stop keeps the floor's history. A new kind or starting balance starts it over.
- Clearing the lock re-arms the limit, so an account still at or under its floor locks again within seconds. Raise the limit first if you mean to trade it.
- Saved in `.voidorigin_config.json` under `account_max_loss`, apart from the session limits.

### Soft vs Hard Mode

Each limit (target and stop) can independently be set to **soft** or **hard** mode:

| Mode | Action | Recovery |
|------|--------|----------|
| **Soft** | Flattens that account's positions · its entries pause · press `P` to resume | Resume any time with `P` |
| **Hard** | Flattens that account's positions · its entries off for the session | Press `Shift+X` to exit — cannot resume |

Both modes flatten the tripped account (and confirm the flatten against NinjaTrader); the difference is whether it can trade again this session. The alert's `Closed:` list is every instrument the flatten was sent for — an account already flat at the moment it trips shows the same list.

When a limit fires, SocketTrader flattens the account through the bridge AddOn when it is connected (NinjaTrader's own `Account.Flatten`), otherwise by writing a `CLOSEPOSITION;{account};{contract};;;;;;;;;;` file to the `incoming/` folder for every instrument traded during the session.

**Defaults:** Target defaults to **soft**, stop defaults to **hard** — but you can set any combination:

| Example | Use case |
|---------|----------|
| Target: soft, Stop: hard | Lock in profits (resumable), auto-flatten on loss |
| Target: hard, Stop: hard | Walk away — both sides close everything |
| Target: soft, Stop: soft | Gentle nudge on both sides, always resumable |
| Target: off, Stop: hard | No profit cap, hard loss protection only |

### Configuring Limits

Press `T` during a session:

```
┌─ SESSION LIMITS (Sim101) ────────────────────────┐
│  Balance: $28,857.02  ·  Session P&L: +$0.00     │
│  Target: +500.00 (soft)  ·  Stop: -300.00 (hard) │
│  When a limit is hit, the lockout mode decides:  │
│  soft = pause signals · resumable with P         │
│  hard = flatten all positions · signals off      │
│  Enter 0 to disable. ENTER to keep current.      │
└──────────────────────────────────────────────────┘
  TARGET $ (current: +500.00) ▸ 500
  TARGET MODE (current: soft) [soft/hard] ▸ soft
  STOP $ (current: -300.00) ▸ -300
  STOP MODE (current: hard) [soft/hard] ▸ hard
```

- Enter a **positive number** for target (e.g. `500` = trigger at +$500 profit)
- Enter a **negative or positive number** for stop (e.g. `-300` = loss limit, `200` = protect profit). Positive values are capped at 90% of current session P&L
- Choose **soft** or **hard** mode for each limit
- Enter `0` to **disable** either side (mode prompt is skipped)
- Press **ENTER** to keep the current value

Limits and modes are saved **per account** in your config file and persist across sessions.

### Session Summary

On exit, SocketTrader displays your session results including final P&L:

```
  ┌─ SESSION SUMMARY ───────────────────────────────────────────┐
  │  Signals received: 12                                       │
  │  Session P&L: +$247.50                                      │
  │  Log: C:\Users\trader\.voidorigin_signals.log               │
  └─────────────────────────────────────────────────────────────┘
```

---

## Signal Latency

Each signal displays delivery time from server to client. The first signal on each connection sets the **baseline** latency, and subsequent signals are color-coded relative to it:

| Color | Meaning |
|:-----:|---------|
| Green | Faster than baseline |
| Yellow | Within 250ms of baseline |
| Red | More than 250ms slower than baseline |

```
[14:32:05] ▸  PLACE;<account>;<instrument>;BUY;1;MARKET;;;DAY;;;<strategy>;<strategy id>
   ├─ latency: 47ms
   └─ saved → C:\Users\...\NinjaTrader 8\incoming

[14:33:12] ▸  PLACE;<account>;<instrument>;SELL;1;MARKET;;;DAY;;;<strategy>;<strategy id>
   ├─ latency: 312ms (+265ms)     ← red: 265ms slower than baseline
   └─ saved → C:\Users\...\NinjaTrader 8\incoming
```

---

## Building the app yourself

`build.bat` turns the program into **`SocketTrader.exe`** — a self-contained Windows app with the icon and version embedded, its own Python runtime, time-zone data and the bundled templates inside (needs Python 3.10+ on the building machine only). `install.bat` from the same folder then installs that exe the script-installer way, or hand the `dist\SocketTrader` folder (zipped) to another machine.

The release pipeline does this on a clean Windows runner: tagging a commit `vX.Y.Z` runs the full test suite, builds the exe, wraps it in **`SocketTrader-Setup-X.Y.Z.exe`** with [Inno Setup](installer/SocketTrader.iss), installs that silently into a scratch folder and checks the installed exe reports the version, and attaches the Setup, the bare `SocketTrader-X.Y.Z-windows-x64.zip` and both SHA-256 files to a GitHub release (a tag with a suffix such as `v1.0.0rc1` becomes a pre-release). *Actions → Release → Run workflow* builds the same files as run artifacts without tagging anything.

## Where your data lives

Everything durable — the config (server, token, accounts, risk limits, profiles, session baseline), the P&L calendar archive (`.voidorigin_pnl/`), the signal log and the default profile-export location — lives in **one data home**, and it is the **same folder whether you start SocketTrader from Windows Python or from WSL**:

| Runtime | Data home |
|---|---|
| Windows | `C:\Users\<you>\` (your user profile folder) |
| WSL | the same folder, through the drive mount: `/mnt/c/Users/<you>/` |
| Linux / macOS | `~` |

So a profile edited on Windows is there the next morning in WSL, and the calendar is one record no matter which runtime traded the day. The startup banner prints the folder in use (`✔  Data: …`). To put it somewhere else, set `SOCKETTRADER_HOME=<folder>` in the environment before starting. If WSL cannot reach Windows (interop disabled), it falls back to the Linux home and says so in yellow — settings and history are then *not* shared.

**First start after upgrading, in WSL:** the old WSL-side install under `/home/<you>` is folded into the data home once. The Windows config is kept as is (the WSL copy is set aside as `.voidorigin_config.json.migrated-<stamp>`); the WSL P&L months are **merged** into the shared archive day by day and trade by trade, then the old folder is renamed `.voidorigin_pnl.migrated-<stamp>` — nothing is deleted. The banner lists what was merged.

Machine-specific values travel safely: the NinjaTrader `incoming` folder is stored in whichever form the saving OS uses and translated on load (`C:\Users\…` ⇄ `/mnt/c/Users/…`); an explicit `nt_host` override is remembered with the OS that set it and ignored by the other, which auto-detects as usual.

**The window must never pause the loop.** On Windows the app switches the console's QuickEdit mode off for its own window at start-up: with it on, a left-click in the window starts a text selection and pauses every write to the console — and the dashboard is written from the trading loop, so one stray click silently stopped trading for a night while the web page kept showing cached state. Copy text via the window menu (Edit → Mark) instead, or set `"console_quick_edit": true` to keep the old behaviour. Independently, the web header turns red with **MAIN LOOP STALLED** the moment the loop misses 15 seconds of turns, whatever the cause.

**One SocketTrader at a time.** Two instances writing the same home — say a WSL window left open while a Windows one starts — would overwrite each other's month, so the data home carries a heartbeat lock (`.voidorigin.lock`). A second instance refuses to start and names the holder; an instance that crashed stops counting as live 45 s later. `SOCKETTRADER_IGNORE_LOCK=1` overrides.

**Every saved profile set is kept.** Each successful profile save also drops a dated copy in `.voidorigin_profile_history/` beside the config (newest 60; unchanged sets are not duplicated), and the log prints a `PROFILE DIGEST` — per account, what it does and every scoped rule — whenever profiles are loaded or saved. If the app ever comes up on an older profile set than the one that was trading, the digest shows it at that minute, and the history holds every version that reached the disk; import a history file onto the account (`I` on the profile screen, or the web editor's import) — it takes that account's own entry out of the file — or copy the whole `account_profiles` block back into the config while the app is stopped.

**Saves that cannot land are not silent.** On Windows a rename over a file another handle has open fails with *Access is denied*; the config is now served from memory and written under a lock with retries, and if the disk still refuses, the alert line and the web reply say `NOT written to disk … retrying` — the setting stays live, and the next successful save (retried every few seconds) carries it. If the file was changed by something else in the meantime (an older build, an edit by hand), that retry **merges** — the file is the base, this app's changed settings go over it — instead of replacing the file with this app's memory. The P&L archive keeps the month dirty on a failed write for the same reason.

## Open and close effects

The trading window opens with a second of digital rain and closes with a CRT switch-off — in the terminal (drawn with plain ANSI, one write per frame, ASCII glyphs so no console shows boxes) and in the web UI (a canvas overlay on the first open of a browser session, and the page collapsing to a line when the app goes away). Closing the console with its **X** plays the switch-off too: Windows hides the window before the app hears about it, so a detached helper draws the collapse as a dark panel over the spot the window occupied (the app tracks its window's position, never its image — asking the console host to render the window could stall the trading loop) while the app itself finishes cleanly (final P&L save, lock released). They are overlays only, never delay a trade, and are skipped when stdout is not a terminal, when the browser asks for reduced motion, or when the config says `"fx": false`.

## Configuration

Settings persist in `.voidorigin_config.json` in the [data home](#where-your-data-lives):

```json
{
  "ws_host": "wss://your-server:8420/ws",
  "servers": [
    { "name": "Production", "url": "wss://your-server:8420/ws" },
    { "name": "Dev", "url": "ws://localhost:8420/ws" }
  ],
  "token": "your_connection_token",
  "account": "Sim101",
  "atm_strategy": "NQ_Med",
  "micro_mode": false,
  "output_directory": "C:\\Users\\you\\Documents\\NinjaTrader 8\\incoming",
  "nt_port": 36973,
  "account_limits": {
    "Sim101": { "target": 500, "target_mode": "soft", "stop": -300, "stop_mode": "hard" },
    "MyLiveAccount": { "target": 1000, "target_mode": "hard", "stop": -500, "stop_mode": "hard" }
  }
}
```

| Field | Description |
|-------|-------------|
| `ws_host` | Active WebSocket server URL |
| `servers` | Saved server list (up to 10) for quick switching |
| `token` | Authentication token (rotates frequently) |
| `account` | Active NinjaTrader account name |
| `atm_strategy` | ATM strategy template name |
| `micro_mode` | Convert every signal to its CME micro contract (toggle: `S` → `7`) |
| `micro_map` | Optional additions/overrides for the micro symbol table, e.g. `{ "GC": "GC" }` opts gold out |
| `output_directory` | Path to NinjaTrader 8 `incoming/` folder |
| `nt_port` | NinjaTrader AT Interface port |
| `max_signal_contracts` | Largest quantity one signal may carry (default **25**; `0` = no cap). A larger entry is rejected and shown as `REJECTED`, whatever the server sent; per-account sizing and a profile's `max_contracts` apply after it |
| `allowed_roots` | When set (e.g. `["NQ", "MNQ"]`), the only markets an entry may trade — anything else is rejected. Closes are never blocked. Unset = any market |
| `account_limits` | Per-account risk management settings |
| `account_max_loss` | Per-account max loss (see [Account Max Loss](#account-max-loss)): `amount`, `kind` (`fixed` / `eod` / `intraday`), `start`, optional `trail_stop`; SocketTrader keeps `since`, `peak` and, once it is hit, `hit` (the lock) |
| `trade_counts` | This session's entries per account and strategy, for the scoped rules' **Max trades** (auto-maintained) |
| `account_profiles` | Per-account trade profiles — allowed-symbols filter (`symbols_allowed`), size, contracts, direction, delay, stagger, ATM override, AI gate, the prop-firm flag (`prop`, `prop_firm`, `prop_flat_et`, `prop_cutoff_et` — see [Prop Firm Mode](#prop-firm-mode)), and `close_before_open` for one-position-at-a-time entries without prop's time rules |
| `strategy_symbols` | Global strategy → symbol filter, e.g. `{ "GoldStrat": ["GC"] }` — a listed publisher strategy only **enters** trades on its listed markets, on every account (see [Global Strategy → Symbol Filter](#global-strategy--symbol-filter)) |
| `strategies_seen` | Publisher strategy names seen on the wire (auto-maintained, capped at 20) — feeds the clickable strategy pickers so filters survive a restart without retyping |
| `hedge_guard` | What to do when an entry fan-out would open **opposite sides** of one underlying across accounts — `warn` (default), `block`, or `off`; **auto-escalates to `block` when a prop account is involved**. See [Cross-account hedging](#cross-account-hedging) |
| `multi_strategy` | Coexist with a publisher running **several strategies on one market**: closes are scoped to the strategy that sent them, same-direction entries stack within `max_contracts`, opposite entries still reset first (default `false`; see [Multi-Strategy Mode](#multi-strategy-mode)) |
| `webui_enabled` | Start the localhost web UI with the app (default `true`) |
| `webui_port` | Web UI port (default `8720`, localhost only) |
| `bracket_guard` | What to do when NinjaTrader rejects an ATM bracket order after a fill (see [Bracket guard](#features)): `close` (default) closes that leg at market and alerts, `alert` only warns, `off` disables the watch |
| `live_bridge_enabled` / `live_bridge_port` | The optional live trade monitor AddOn — streamed equity for mid-trade stop/target enforcement, plus the live position book that lets prop entries skip the close-before-open snapshot when every account is provably flat (see [Optional Live Trade Monitor](#optional-live-trade-monitor)) |
| `roundrobin_accounts` | Accounts in the rotation pool — each entry signal goes to one of them in random no-repeat rounds (see [Round-Robin Mode](#round-robin-mode)) |

> This file contains your authentication token and is excluded from version control via `.gitignore`. On non-Windows systems, file permissions are set to `0600` (owner-only).

---

## Security

SocketTrader communicates with NinjaTrader over a local TCP socket as designed by the ATI. Always run on a trusted machine.

The embedded web UI controls real orders, so it is not defended by its localhost bind alone — it requires a per-process token, rejects foreign origins, and validates the `Host` header against DNS rebinding. AI gates (which make outbound calls carrying an API key) can only be configured from the terminal. See [Web UI security](#web-ui-security).

Incoming signals are validated field-by-field before anything is written to NinjaTrader's `incoming/` folder, control characters and `;` separators are stripped from every field, and manual orders go through the same validation. Order files are written under generated names — no untrusted input reaches a filesystem path.

---

## License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.

---

<p align="center">
  <a href="https://github.com/42U"><img src="https://img.shields.io/badge/built%20by-42U-181717?logo=github" alt="Built by 42U"></a>
  <a href="https://voidorigin.com"><img src="https://img.shields.io/badge/powered%20by-VoidOrigin-blueviolet" alt="Powered by VoidOrigin"></a>
</p>
