# Changelog

## 1.0.6rc2 — 2026-12-18 (pre-release)

### New: max trades per session on a strategy
A scoped rule (or the account default) takes a **Max trades** value: the
most entries the account takes on each strategy the rule covers in one
session, counted from the 4:20 PM ET reset. An entry counts once it is
written to NinjaTrader; a staggered entry counts once; one NinjaTrader
rejects gives its count back; skipped or gated signals and manual trades
never count. Over the cap the entry is skipped with the reason in the
log, a reversal becomes a close, and exits always go through. A delayed
or staggered entry is checked again when it writes. Counts survive a
restart and show under the rule in the web editor; the terminal rule
editor has it as item 10 (a scoped rule's Scope moved to 11).

### New: account max loss
A floor under an account's balance that, unlike the session stop, does
not reset: **fixed** (starting balance − amount), **trailing end of
session** (follows the best finished-session close, like Topstep's
Maximum Loss Limit) or **trailing intraday** (follows the highest
balance, open profit included, like Apex's trailing threshold), with an
optional balance where the trailing stops. Judged on equity while the
bridge AddOn streams it, on cash otherwise; deposits and withdrawals
SocketTrader has identified move the floor with them. At the floor the
account is flattened and locked — through every later session and
through restarts — until the lock is cleared in its settings; the grid
shows MAX LOSS. Set in the account's settings on the web page (Account
max loss), saved apart from the session limits.

### OUT OF SYNC no longer flags accounts that are not meant to trade a strategy
- **Cause.** "In sync" compared each follower's positions with the
  leader's: same markets, same sides. With per-account rules an account
  is meant to differ — no rule for a strategy with its entries off, a
  strategy traded inverted, one the leader skips — and every such
  account put up the red banner saying a copy leg was rejected or an
  exit did not land, when nothing had gone wrong. In a simulated
  3-minute session — three followers, one taking only NQ-Sides, one
  trading two strategies inverted — 1.0.6rc1 read out of sync in 267 of
  615 follower checks (one a second); none was a fault.
- **Fix.** Each account is judged against what SocketTrader wrote to it.
  Out of sync only for: a copy entry written 20 s ago or more that never
  filled (no fill in NinjaTrader's log, never seen held, nothing still
  working) while the leader still holds that signal; a close written
  20 s ago or more that has not gone through; or a position SocketTrader
  never placed that the leader does not hold either. The banner names
  each account and the reason ("ES-Trend long ES was sent 28s ago and
  never filled, while the leader still holds it"). A signal the
  account's rules or gates skipped expects nothing of it. Without
  NinjaTrader's log in view, money booked within 20 s of an entry never
  seen held is taken as that entry filling and stopping out, not as a
  refusal.
- Same session, same seed, after the fix: 0 of 615, while the accounts
  held NQ on different sides for most of it (133 of 205 seconds). A
  refused copy leg still reads out of sync, with its reason, 20 s after
  it was sent.

### The 12:05 bar close: a rejected stop, an extra close, a newer strategy closed
2026-12-17 12:05:00, four signals in one second, NinjaTrader three
seconds behind its incoming folder. NinjaTrader's own error ("OCO ID
cannot be reused") is unchanged: under load it held SimTEST's ATM stop
in Submitted until NQ had run through it, rejected it, and then refused
the target for sharing the dead OCO id. What SocketTrader did around it
was wrong three ways:
- **The bracket guard closed on top of a close.** Its answer to the
  rejected stop was a CLOSEPOSITION, written while that strategy's own
  CLOSESTRATEGY was working and NQ-Cooldown's opposite entry was
  landing. NinjaTrader sized it from the position it still showed,
  bought a contract too many, cancelled NQ-Cooldown's stop, and a long
  1 stood unprotected for 16 s until the naked-position watch closed
  it. A rejected stop now gets the naked watch's own test: with a close
  pending or working, or an entry in flight on that market, no second
  close is written ("action=hold"). The naked watch stays on it and
  closes the position 15 s after things settle if it is still there
  with no stop. With nothing in transit the stop's rejection still
  closes the leg at once, as before.
- **A reset took a flat book for proof before NinjaTrader had read the
  close.** SimTEST's reset of NQ-MacroZoneB showed flat at :02 — the
  entry had not even reached NinjaTrader — and placed NQ-Cooldown's buy
  right behind the close; the short filled at :04 and the buy netted
  it. With NinjaTrader's log in view, a reset's flat now counts only
  after NinjaTrader's log shows it read the CLOSESTRATEGY (or answered
  "unknown strategy"); after 15 s without that, the book is trusted as
  before.
- **An older entry waiting on its reset closed a newer strategy.**
  Sim101's NQ-MacroZoneB buy waited for its shorts to close while
  NQ-Cooldown's sell (newer) filled; 26 s later the reset's fallback
  closed NQ-Cooldown for -$354 and bought at the top of the move. When
  a newer entry takes the market the other way while an entry waits on
  its reset, the waiting entry is dropped (LEG SUPERSEDED, a yellow
  line, not an error): the account follows the newer signal, as a reset
  always meant. A same-side newer entry is no obstacle; a position no
  newer entry explains is still watched and closed as before.
- Rebuilt end to end against a simulated NinjaTrader with the same lag
  (folder 3 s behind, slow fills, a stop stuck in Submitted, the market
  running 45 points through it). 1.0.6rc1: the guard's CLOSEPOSITION on
  SimTEST, Sim101's NQ-Cooldown closed at +24 s and NQ-MacroZoneB bought
  at the top. This build: the guard holds, NQ-MacroZoneB closes through
  its own close, NQ-Cooldown enters SimTEST once it is flat and keeps
  Sim101's short with its stop; no plain close is written.

### Each trade's commission stays on its own row
NinjaTrader moves an account's realized P&L the moment a fill books; the
fill's own log line reaches SocketTrader up to a few seconds later. When
one trade's exit and the next trade's entry filled close together on an
account, a commission — sometimes a whole trade's money — landed on the
row beside it. Totals were right; the rows were not:
- **The next entry's fee on the exit.** The exit's money and the entry's
  $2.18 reached the snapshot together and the entry's line came after
  the 2.5 s hold, so the exit paid it: −$6.54 and −$2.18 for two $4.36
  scratches. A move that is a whole number of commissions more than the
  rows owe is now held for that entry and parked on it when its line
  arrives.
- **No rate, ever, on an account trading back to back.** The rate was
  learned only from an entry's fee arriving with no exit row waiting —
  which never happens when every entry follows an exit within seconds —
  and with no rate the next entry's fee could not be taken back out of a
  move. It is now also read off the snapshot (flat to held with
  realized down by a fee, twice to the cent), off a round trip whose
  money nothing else can be in, and solved from a move at one rate per
  contract. A rate is followed when it changes by up to a quarter, never
  re-taught from a dip of two fees.
- **A later trade's money paid to the row that was waiting.** With the
  log behind, every move the snapshot had was paid to the row waiting,
  whenever the lots and the snapshot happened to show the same size (an
  exit not read yet, the next entry's position already up): −$18.72 on a
  −$9.36 trade, the trades after it short to match. With the rate known,
  the moves are now taken in the order they came, up to exactly what the
  waiting rows are owed; what comes after waits for its own row or entry.
- **Lots dropped while a line was only late.** The 6 s allowed for a
  line to reach the log ran from the first disagreement, however many
  fills came after it, so an account trading every few seconds was
  re-seeded from the snapshot mid-stream; the late line then opened a
  phantom position and every later row paired an entry with the exit
  before it — $0.00 trades carrying only fees, twelve in a row. The
  allowance now starts again whenever a fill moves either side.
- **A rise parked as a commission.** A dip with an exit's money inside
  it (−$2.18, +$2.82, −$2.18) was parked on an open lot as its fee, and
  taught as the rate. Only dips are parked, and where the rate is known
  only the size of those entries' fees.
- **Late money written over.** A fee that settled late onto a row still
  waiting for its own money vanished when that money came, and turned up
  at the settle-up on the day's last trade. It now stays with the row.
- **Tested** end to end against a simulated NinjaTrader: three accounts,
  24 trades each, every entry 0.2–3 s after the previous exit, on a
  fresh install (no rate known). Before: 18 of 72 rows $2.18 out with the
  log on time; 47–52 of 72 wrong and 16–19 flagged with the log up to
  4 s behind. This build: fill for fill in all 11 runs (seven seeds, log
  on time and 4 s behind, one-sided and both ways, four sessions at once
  on two CPUs), nothing flagged. The other end-to-end runs (stacked
  strategies, flips, expiry, the 12:05 burst, random sessions, max
  trades and max loss) still match fill for fill.

### Resetting NinjaTrader's trade history no longer adds "unobserved fill" rows
- **Cause.** 2026-12-11 03:33:53: the trade history was reset mid-session.
  Every account's RealizedPnL read $0.00 for six seconds, then its old
  value again. The drop was re-baselined as a restart; the return was
  booked as a transfer of minus the session, and the settle-up minted
  the session again as an "unobserved fill" on every account — six rows,
  back seconds after every REBUILD.
- **Fix.** A drop to zero is remembered for an hour. RealizedPnL coming
  back by exactly the amount it dropped, the same session, with no fill
  since and the book unchanged, undoes the re-baseline: nothing is
  booked, and the log says so. A trade taken while it read zero still
  counts; a counter that really restarted stays restarted. Both P&L
  engines (NinjaTrader's log in view, and snapshots only) are tested.

## 1.0.6rc1 — 2026-12-09 (pre-release)

Faults and gaps from one live install, 2026-12-07 to 12-09. Each has a
test built from that install's own NinjaTrader log lines or signal log,
and each was run end to end against a simulated NinjaTrader that books
cash the way the real one does.

### Signal expiry
- **New.** Every entry envelope carries its own deadline beside the ATI
  string (`"expiry": "2026-12-09T15:55:00-05:00"` — all 578 entries in
  that install's signal log, 2026-11-08 to 12-09; usually 15:55 New York,
  once eleven minutes after the entry). The server sends no close when it
  comes. SocketTrader now keeps the clock: at the deadline it writes a
  `CLOSESTRATEGY` for **that entry's id** on every account that took the
  signal — that ATM's contracts, stop and target — and nothing else the
  account holds on the contract. Rows closed this way read `expiry`.
- Already out and the account flat there: no file. Closed some other way
  first (its bracket, a publisher close, a reset, a flatten): the clock
  stops. Arrived after its own deadline: not placed. Clocks persist in
  `expiries.json`; one that passed while the app was closed is acted on
  at the next start. NinjaTrader restarted since the entry (the id is
  unknown to it): the plain close when that trade is all the account
  holds there, a red alert when a teammate strategy shares the contract.
  `expiry_close` (`on` by default) switches it off. See the README.

### REBUILD corrects today and everything NinjaTrader still has a log for
- **Cause.** REBUILD on the session in progress kept every row the live
  engine had cut "exactly" — including the rows matched to the wrong
  entry, whose dollars had arrived cleanly. So after "each exit closes
  its own entry" (below) a rebuild of today changed nothing. It also
  covered only the month on screen.
- **Fix.** One press re-reads every session NinjaTrader has a log for,
  today's included. A recorded row stands only when the log tells the
  same story — strategy, entry, exit, opening time, and dollars its own
  prices allow; then it keeps the exact amount NinjaTrader booked. Any
  other row is replaced and priced so the account's day still adds up
  to its balance. On that install's record (1,024 rows, 15 sessions): 57
  rows corrected, every day's total unchanged to the cent, rows closed
  by a stop or target on their own entry 796 → 839 of 847 (the rest:
  two same-second twins, four from opposite entries stacked before the
  reset below existed, two on a day left as recorded).
- **Do no harm.** An account-day the log cannot account for — the log
  starts after the session did, or trades were removed from the day on
  purpose with the balance adjusted — is left exactly as recorded when
  the record adds up on its own, and named in the answer. Rows from
  before the log's first line stand. The answer stays on the page.
- Commission on rebuilt rows is shared by each market's learned rate
  (an MNQ leg no longer pays an NQ leg's fee), and what entries still
  open have paid is theirs, not the closed rows'.

### NinjaTrader's dollars are first-in-first-out; the rows are not
- NinjaTrader's realized P&L books every closing fill against the OLDEST
  fill still open on the account, whichever order closed (its position
  line after NQ-Sides' stop on 2026-12-09 reads the average of the two
  NEWEST shorts). With each exit now closing its own entry, the cash for
  a fill and the row for it differ whenever the exit was not the oldest
  lot's — by $190 in that case, by one tick ($5) for two entries a tick
  apart, which slipped through as "the commission". The engine now keeps
  NinjaTrader's view beside the lots, knows what its dollars will say
  for each fill (`nt_delta` on the row), recognises the move as that
  fill's and reads the commission from it exactly. Rows are their own
  entry and exit to the cent; by the time the account is flat the two
  views have said the same thing.

### A restart with two strategies on one contract
Found by running the app end to end across a restart.
- **The naked watch closed a protected position.** The log tail joins
  NinjaTrader's log at its end, so stops submitted before a restart were
  lines it never read. When one of two stacked strategies then exited,
  the watch saw "Quantity=1" and no stop it knew of, and closed the
  survivor at market fifteen seconds later as "1 contract with NO STOP".
  The orders already working are now read back from the log when the
  tail joins (back to NinjaTrader's own "Session Break", across the
  midnight file change). If that read fails, positions older than this
  run are not judged at all.
- **The survivor lost its name.** A stack that lost one strategy while
  the app was down came back as one lot at NinjaTrader's average price
  named "A + B", and closed into a row with an entry it never had. The
  start-up replay of the log ends holding exactly the lots still open;
  the live engine now takes them (where they add up to what NinjaTrader
  shows), commission parked on them included.
- **A trade logged twice.** A fill the start-up replay had just written
  a row for was cut again by the live engine a beat later, with an
  "unseen" row cancelling one of them. Executions a replay has turned
  into rows are now done for the live engine too.

### A commission on the neighbouring trade
Listed as a known limit in the notes below; fixed here. Both forms were
found by random end-to-end sessions, where 2-4 rows a session were out
by a share of one $2.18 fee with the total right; six such sessions now
match NinjaTrader fill for fill, to the cent.
- A trade that went in and was stopped out inside one realized move has
  both its commissions in that move; the rows beside it only their
  exits'. The move was shared by contracts alone, so the quick
  stop-out's entry fee was spread over its neighbours. Each row is now
  charged its exit, plus its entry where that is not yet parked on it.
- An entry filling in the same second as an exit pays its commission
  out of the same move, before its fill line has been read — there was
  no lot to park the fee on, and the exit's row took it. A commission in
  a move beyond what the waiting rows owe (commissions come in whole
  contracts) now holds the move a poll for the entry's line.

### Smaller changes
- The trade log shows when each trade was **entered** as well as when it
  was exited.
- **Follow publisher is the default.** An install that never chose a
  mode ran every signal on the one fallback template (`NQ_Med`). It now
  uses the ATM template each signal names whenever that template is
  installed, falling back otherwise. `LOCKED` is still one keypress in
  Setup → Strategy; a choice already made is kept.

The three faults from 2026-12-07/08 that started this release:

### Each exit closes its own entry
- **Cause.** The trade log closed lots oldest-first on each account and
  contract, whichever order had filled. With two strategies holding the
  same contract, every exit landed on the wrong one. Sim101, 2026-12-09:
  NQ-Spice short from 06:55 (stop 320 ticks), NQ-QuickRev (88) and
  NQ-Sides (44) short from 07:18. NQ-Sides' trailed stop made +48 ticks
  and was booked to NQ-Spice; NQ-Spice's stop-out was booked to NQ-Sides
  as a 357-tick loss on a strategy with a 44-tick stop. Dollars right,
  rows wrong. In 21 days of that install's NinjaTrader logs, 54 of 867
  rows closed by a stop or target were on the wrong entry; NQ-Sides and
  NQ-QuickRev, which enter together, were swapped on about half of
  NQ-Sides' exits.
- **Fix.** A Stop/Target is tied to its Entry when NinjaTrader first
  shows it (already done for naming leftover brackets); the tie is now
  written onto the lots that Entry opened, and a fill by one of those
  orders closes those lots. A Close, a hand order or a bracket never seen
  going up closes oldest-first as before. The tie is saved with
  `open_lots.json`, so it survives a restart, and REBUILD applies it to
  any day NinjaTrader's log still covers.

### A position nobody ordered, logged as "Manual"
- **Cause.** Two strategies took opposite sides of NQ on one account.
  The second entry went out as a plain `PLACE` and netted the first
  flat, which cancels nothing: the first ATM's Stop1 stayed working and,
  two minutes later, filled — opening a long nobody ordered. The opposite
  -direction reset that prevents this only ran with `multi_strategy` on
  and a fresh bridge book.
- **Fix.** An opposite entry over a held position now always resets
  (reverse, or close / prove flat / enter), on evidence from the bridge
  book, NinjaTrader's position lines, the fills engine's open lots or an
  entry in flight. Hand-fired orders, close-before-open accounts and a
  publisher's own close-then-place are untouched. So is an install where
  nothing could prove the reset's close — bridge off or stale and no
  complete ATI dump arriving: there the entry is written as sent, as
  before, rather than closing the position and then withholding the
  entry for want of proof.
- **Naming.** Every Stop/Target is bound to the Entry it protects when
  NinjaTrader first shows it. A position opened by a bracket fill is
  named `<strategy> (leftover stop|target)` — at the execution line,
  where the lot is cut, not one line later where the guard's label used
  to arrive too late. Same on REBUILD. `Manual` now only ever means no
  SocketTrader entry was behind the order.

### Dollars on the wrong trade
- A realized move that does not match the rows waiting for it (the
  snapshot ran a close ahead of the log) was split between them by the
  size of each row's estimate, which loses the sign: an ES long that
  lost $4,041.86 was logged at +$2,391.13, and two NQ winners were short
  by the same total. Rows cut from fills are now paid only by a move
  their own prices account for to within a commission; otherwise they
  keep what their fills made and the move waits for the row it belongs
  to. Day totals were, and stay, NinjaTrader's.
- Late money is added to a row only if the row's prices can explain the
  result. Money that fits no row is no longer written as an "unseen
  fill" from the money path while NinjaTrader's log is being read; what
  is still unaccounted for is recorded by the settle-up, once, when the
  account is flat and quiet.
- Two entries filling within half a second each keep their own entry
  commission (both used to be parked on the first lot, putting the two
  trades $2.18 out in opposite directions).

### Found by running the app end to end
- The proof-of-flat watch retried at once when a state dump failed at
  once (ATI socket refusing connections): about 6,000 "cannot confirm"
  lines a second for the whole budget, which rotated the session's log
  away. Failed reads are now retried every half second and reported
  once per five.

### Known limits (not changed here)
- Rows already recorded with a commission share on the wrong trade (the
  fault fixed above under "A commission on the neighbouring trade") are
  left as they are by REBUILD: their prices allow the amount, and the
  day total is right.
- A fill whose log line arrives more than `FILLS_BOOK_GRACE_S` (6 s)
  after the snapshot shows it is treated as missed, as before.
- The trade log nets an account's position: where an opposite-direction
  entry was stacked on a standing one (possible before this release,
  prevented since by the reset above), the standing trade's row ends at
  that entry rather than at its own bracket. 20 of 1,023 rebuilt rows on
  that install.
- An expiry close is NinjaTrader's `CLOSESTRATEGY`. It was run here
  end to end against a simulated NinjaTrader that answers it the way
  this app's earlier notes record the real one doing; none of the
  NinjaTrader logs still on that install (2026-11-16 on) contains one,
  so the first deadline on the real one is its first live run.

### Entries into a dead data feed
- The bridge AddOn gains a feed watchdog: a front-month canary
  subscription plus a tail of NinjaTrader's trace for the Tradovate
  dead-channel signature, an automatic disconnect/reconnect (bounded),
  and a `feed` verdict in every snapshot. See `addon/README.md`.
- New **feed gate** (`feed_gate`, on by default): while the AddOn
  reports the feed `stale` or `reconnecting`, signal-driven entries are
  refused and a reversal is cut down to its exit. Exits and hand-fired
  orders always pass.

## 1.0.5 — 2026-12-02

The accuracy release: the trade log and the P&L calendar agree with
NinjaTrader to the cent. Everything below rc1–rc7, as one version.

The change underneath all of it is where a trade row comes from. It used
to be inferred from the difference between two position snapshots two
seconds apart, which cannot see a leg that opened and closed between
them, cannot tell three legs of one signal apart, and has to estimate
the dollars from prices. Rows are now cut from NinjaTrader's own
execution lines — every fill a row, with its real entry, exit, size,
strategy and exit kind — and the dollars on each row are NinjaTrader's
own realized figures, commissions included.

### What that fixed
- Trades that left no row at all: a leg stopped out inside one poll, a
  position adopted at a restart, an account traded by hand with its
  follow switched off.
- Rows showing `$0.00`, `≈`, or a commission where the trade's P&L
  belongs — money handed to the wrong row, or to no row.
- "Unobserved fill" rows: money with no trade behind it, from fills that
  landed while the app was down or inside a blind spot. The session's
  log is now read back after a restart, so those become the trades they
  were.
- Day and month totals that drifted from the account balance, and a
  mid-day "Reset P&L" that undid itself on the next poll.
- REBUILD: any session can be re-cut from NinjaTrader's log, and doing
  it no longer detaches the live engine from the record.

Alongside it: the account modal reads live limits, the TUI no longer
prints a traceback when a browser tab closes, `GET /api/log` serves the
log to the page, and the dashboard tile stops inventing transfers.

Per-change detail is in the rc entries below.

## 1.0.5rc7 — 2026-12-02 (pre-release)

Why a trade could show $0.00, or its commission and nothing else, and
why the log kept saying "unobserved fill".

### Fixed
- **Two closes in the same second: one row took both trades' dollars.**
  NinjaTrader reports the realized move for both the instant they book,
  but the tail may have read only the first exit line — so the single
  row waiting took the lot. 2026-11-19 SimWhop: −$454.36 booked on a
  −$220 trade, its sibling left holding just its −$4.36 commission.
  2026-11-09 Sim84651238: a +$1,270 winner recorded as −$2.18 while an
  MNQ row read +$1,065. That is where every "$0.00 and fees" row came
  from. Realized that covers more than the rows waiting for it — the
  lots still hold a position the snapshot has let go, or the money is
  further from those rows' own fills than any commission could be — now
  waits a tail pass or two for the row still coming, and pays out
  exactly as before if nothing else claims it.
- **One move shared between several rows is split by their fills**, each
  row's exact gross less its own market's learned commission rate,
  instead of by each row's estimate. Split by estimate, a winner and a
  loser closing together could come out as two losses (NQ +$500 with
  MNQ −$100 read +$327 / +$70).
- **"Unobserved fill" after a restart.** Every fill that landed while
  this app was down reached the record as money with no market, side or
  size — a snapshot engine that was not running has nothing to
  attribute it with. The log was running: the first poll after a
  restart now replays NinjaTrader's log for the session, off the event
  loop, and reads those trades back as the trades they were. A REBUILD
  no longer keeps an `unseen` row beside the trade that replaces it.
- **"Unobserved fill" for a few dollars of fees.** A fee-sized debit
  reaching the snapshot after its entry's window had closed became a
  row of its own (SimWhop 2026-11-17: −$2.18; Sim101 2026-11-23:
  −$2.40). It is parked on the position it paid for — but only onto a
  recently entered lot that carries no fee yet, and, where the rate is
  known, only up to what that lot's commission can be, so a scratch
  trade's loss stays a visible row instead of disappearing into an open
  position.

## 1.0.5rc6 — 2026-11-06 (pre-release)

One release for everything a cold review of rc4–rc5 turned up, instead of
one per fix.

### Fixed
- **Seventy empty names in the ACCOUNT list.** rc5's "follow every account
  the monitor knows" also minted an empty record for each dormant prop
  account the connection reports at $0.00. An account now needs money as
  well as a name to be followed (the fills engine applies the same rule,
  so no rows are cut for an account the calendar keeps no record of), no
  record exists until it has a baseline, and any empty record that
  slipped in is dropped.
- **A position adopted at a restart lost its exit.** Lots re-seeded from
  the snapshot (no order id) were dropped the instant the bridge showed
  flat — a second before the tail read the exit — so the exit's fill had
  nothing to close, opened a phantom lot, and the trade left no row.
  Every lot now waits out the same grace.
- **REBUILD of the live day cut the engine loose from the record.** The
  rows a rebuild replaced were still the ones the live engine's "last
  close" pointed at, so late money (a fee, a settle-up) was written to a
  dead dict and the settle-up wrote it again every poll. A rebuild now
  re-points the engine at the row that replaced each of its rows (same
  account, market, side, size within 1.5 s), late money only ever lands
  on a row that is in the record, a row cut while the replay ran is kept
  rather than erased, rebuilding a past month no longer swaps the live
  month out and back in as new dicts, and a second REBUILD while one is
  running is refused instead of racing it. A row the live engine cut
  mid-replay for a fill the replay also saw is kept once, not twice.
- **A small loss landing before its row became the next entry's
  "commission".** Realized dipping right after an entry was parked on
  the lot as its commission (and taught as the rate) whenever it was
  under $50 a contract — a one-tick stop-out with the fees (−$9.36 on
  NQ) qualified, its row then cut a second later with nothing to take
  its dollars. The cap is now $10 a contract a side, and a dip waits out
  a short hold (a poll or two) for an exit row, and for the lots to
  agree with the snapshot, before it is parked — the entry it is parked
  on is looked for over a window that covers the hold, so a dip that
  reaches the snapshot late is still parked.
- **A stop filled 2 then 1 across two tail passes left a $0.00 row.**
  With a poll between the two lines and the snapshot already carrying
  all three lots' money, the money went to the 2-lot row and the third
  lot cut a row of its own that nothing paid. While the row's closing
  order is still partially filled, its money waits a poll for the rest
  of the order to join.
- **A counter reset under an open position was booked as a trade.**
  NinjaTrader's RealizedPnL resetting to zero (18:00, or NinjaTrader
  restarted) while a swing trade was held was differenced like a fill:
  the whole previous session as a `late`/`unseen` row, then its negation
  as a transfer. With the log in view the engine knows no execution was
  read for the account, so a zero landing under a position that sat
  still is a restart and is re-anchored. A mid-day "Reset P&L" also no
  longer undoes itself: the session keeps its own realized anchor,
  pinned so the transfer identity reads zero at the instant the baseline
  is taken (the leader's baseline is equity), so the next poll no longer
  books the morning's realized — or the open position's unrealized — as
  a withdrawal.
- **A later partial of a settled closing order was counted twice.** A
  stop filled 1 now and 1 later joined the first partial's row after that
  row had taken NinjaTrader's exact dollars, re-estimating it from prices
  and leaving the second partial's money with no row — it went `late`
  onto the same row. A row holding its dollars is closed; the later
  partial cuts its own.
- `GET /api/log` no longer leads with a torn half-line when the log
  carries non-ASCII characters (the read budget is in bytes, the check
  compared decoded text).

## 1.0.5rc5 — 2026-11-06 (pre-release)

### Added
- **`GET /api/log`** — the last lines of SocketTrader's own log (`?n=`, up
  to 5000; `?grep=` for a case-insensitive filter), token-protected like
  the rest of the API, reaching back into the first rotated copy. "Why
  did that account get no row" is in the `FILLS` lines and "why was that
  leg skipped" in the `LEG SKIPPED` lines, and the file itself lives
  where a helper cannot be handed it.

### Fixed
- **A trade could leave no row at all.** A mismatch between the lots and
  the snapshot that began at an exit (the bridge shows flat a second
  before the tail reads the fill) ended with the lot closed, not with an
  equal poll, so its start time was never cleared. The next entry on
  that root met a one-second-old (still flat) snapshot and was judged
  "flat for ten minutes" — dropped at once; its exit then had nothing
  to close, the trade left no row, and its dollars went `late` onto the
  previous one (SimAI 2026-11-05 22:50 −$304 onto the 22:40 row; SAS
  2026-11-06 08:12 +$1,640 onto the 06:06 row). A root flat on both
  sides now clears its mismatch like an equal poll does.
- **Hand-traded accounts are in the calendar.** The operator sets a
  follower to OFF while trading it by hand so the copier does not
  interfere, and back on when done — or not, when done for the day.
  Those trades were exactly the ones dropped: the calendar and the
  fills engine followed only the copy set, so PTLOP's 12:53–13:04
  scalps (Nov 5) and 1632306's first two trades (Nov 6) were invisible
  until the role came back, then glued onto an old row as a lump. Both
  now follow every account the balance monitor knows this session (it
  reports every account on the connection) that is not folded away in
  the web UI; an account with a ~$0.00 balance never gets a record.
- **An account that joins mid-session carries its whole session.** Its
  baseline was the cash at first sight, so 1632306's day read +$1,285.56
  (the six trades after it joined at 00:04) against NinjaTrader's
  +$614.08 (all eight). The baseline is now the balance the session
  opened with, which the monitor holds for every account — the same
  number the dashboard tile already used — with transfers booked before
  the join carried across and the realized baseline set so the transfer
  identity holds from the first poll. A record seeded by the old rule is
  rebased once (recognised by its signature: the realized baseline
  equals the balance move since the open), on the next poll or on
  REBUILD of the live session, and REBUILD then re-cuts the pre-join
  trades from the log.
- **The account modal reopened on stale limits.** SAVE LIMITS saved (the
  API and the balance monitor had the new target and stop at once), but
  clicking the account again showed the old numbers — "0 / 0" when that
  is what the page had loaded with. The account row is rebuilt only when
  its structure changes and limits are not part of that, so the click
  handler's captured row still carried the limits from the last rebuild.
  The modal now opens on the account as the live feed has it now.

## 1.0.5rc4 — 2026-11-05 (pre-release)

### Fixed
- **A stop-out's dollars no longer land on the previous trade.** The
  bridge pushes NinjaTrader's realized P&L the instant a fill books; the
  fill's own log line is read by the tail up to a second later. When the
  money arrived first it found no row to take it and was handed to the
  account's previous close as `late` money — then the end-of-poll
  settle-up, seeing the account already explained, zeroed the real row.
  2026-11-05 12:40: three NQ-MacroZoneB stop-outs (+$133, +$420, +$440)
  read `+$0.00 ≈` while the 12:05 rows quietly grew by the same amounts.
  Realized that has nothing to take it now waits for its row (or its
  entry) for the 8 s window, matched on a later poll; only money that has
  waited the whole window goes to the late path as before. The same race
  on the way in — an entry's commission booked before its Entry line is
  read — was the source of the stray "$2.64" rows; it now parks on the lot
  as it should. A dip too big to be a commission (> $50/contract) is a
  loss whose row is on its way, never parked as cost. The settle-up holds
  off while a row is still due its dollars or dollars their row.
- **Money landing long after the last row is its own row.** After a
  restart, late-settling money fell back onto the account's last recorded
  close however old it was: 13:05, −$1,349 of manual trading during a
  blind spot was glued onto a 12:14 row. The fallback now takes money
  landing within 3 minutes of that row; anything later is recorded as an
  unseen row, which REBUILD then replaces from the log.
- **REBUILD of the live session reconciles what it keeps.** A row the live
  engine cut and settled exactly stays and its rebuilt twin is dropped
  (as in 1.0.5rc3+#4), but a live row whose dollars came `late` or split
  (≈) now yields to the log's version, and the dollars the kept rows
  already account for are taken out of what the rebuilt rows must
  explain — the previous logic reconciled the rebuilt rows to the whole
  day's net and then dropped some of them, leaving the account short.
- Without a realized figure (ATI alone) the fills engine takes the cash
  move as the row's dollars, as the snapshot engine always did.
- **No more tracebacks over the TUI when a browser tab drops.** A tab
  reloading or closing mid-poll ends the web UI's keep-alive socket with
  `ConnectionResetError: [WinError 10054]`, and the stdlib server printed
  forty dashes and a traceback to the terminal for every one. That is the
  client leaving; it is now ignored, and any other request failure goes to
  the log instead of the screen.

## 1.0.5rc3 — 2026-11-05 (pre-release)

### Changed
- **Trade rows are cut from NinjaTrader's fills, not from snapshot
  diffs.** The trade log used to be rebuilt by comparing position
  snapshots every 2 s and handing whatever RealizedPnL moved in that
  window to whatever position change was noticed in it. 2026-11-05
  11:00:02: one NQ-MacroZoneB signal, four legs, every one stopped out
  within 1.0 s of filling — the diff saw one leg whole, one as a third of
  itself (a 1-lot row plus an "unobserved fill" for the other two) and two
  not at all ("unobserved fill", no market, no side). The same lottery
  minted $0.00 / ±commission rows when the money landed a poll before the
  position left (the dollars went `late` onto the previous trade), and
  "Manual" rows after every restart (attribution lived in memory only).
  bracket_guard_task already tails NinjaTrader's log every second; each
  `Execution=` line now opens or closes lots FIFO per (account, root).
  A closing fill cuts a row with the exact entry and exit, the size, the
  strategy the dispatch path staged when it fired the entry, whether the
  stop, the target, a close or a reversal took it out, and a P&L from the
  prices and the contract's point value (NinjaTrader's own PointValue,
  sent by the bridge as "pv"; a built-in table otherwise). NinjaTrader's
  realized, when it lands within 8 s, replaces the estimate with the exact
  dollars; an entry's commission is learned from the dip it books and
  parked on the lot until the exit. Partial fills of one closing order
  join one row. Open lots and their labels persist in
  `.voidorigin_pnl/open_lots.json`, so a restart keeps them; at the first
  snapshot after boot the lots are checked against the book, and every
  poll after that (a root flat in the snapshot for 6 s with lots still
  open, or held with none, is re-seeded). A fill nobody here fired — a
  Chart Trader trade — has no staged label and stays "Manual". The
  snapshot diff remains the engine when NinjaTrader's log is not in view.
- **Attribution comes from NinjaTrader's echo of the order file.** The
  log line `OIF, 'PLACE;SimAI;MNQ 12-26;SELL;3;...;NQ-MacroZoneB;ent:...~SimAI'
  processing` names the strategy this app wrote the file for (a `~Account`
  id suffix marks a follower's copy); the Entry order NinjaTrader submits
  next for that account, side and size is that file's order, and every
  fill of it — including a partial that lands after a NinjaTrader restart
  — wears its strategy. What the dispatch path staged in memory is only
  the fallback now.
- **Rebuild past days from NinjaTrader's log** — the REBUILD button on
  the P&L page (`POST /api/pnl_rebuild {from, to}`): every session in the
  month is re-cut from the fills NinjaTrader logged, labelled from the
  order files, and reconciled to each account's recorded day result (the
  gap is the commissions; money the fills cannot explain — a position
  closed at the broker's own site, say — becomes an unseen row so the day
  still adds up). Accounts the log has no fills for keep their recorded
  rows; in the session in progress the rows the live engine cut itself
  are kept (a rebuilt twin is dropped in their favour) and only the
  snapshot engine's leftovers are replaced; the month file is backed up
  first (`YYYY-MM.json.bak-rebuild-…`). Dry run over 2026-11-02
  … 11-05 of a live record: 123 rows, every account's rows summing to its
  day net.
- **The engine says which way it is working.** `/api/pnl` carries
  `engine` ("fills" while NinjaTrader's log is in view, "snapshot" when it
  is not — an ATI-only setup, or NinjaTrader on another machine) and the
  trade log's heading says so; the switch is automatic, per poll, and the
  snapshot diff keeps working exactly as before when the log is not there.
- Web trade log: "Entry → Exit" shows both prices; a tag says what took
  the trade out (stop / target / close / reverse).
- Bridge AddOn: each snapshot carries `"pv": {root: PointValue}` for every
  root a position has been seen on ([FIX-S]).

## 1.0.5rc2 — 2026-11-04 (pre-release)

2026-11-03 23:35:01: an NQ-MacroZoneB entry filled on the funded account and
on two sims one millisecond apart, during a 200-point move. NinjaTrader's
ATM created the stop and target and handed them to the broker adapter — and
from that instant NinjaTrader's order and market-data pipeline on that
connection was dead: no acknowledgement for the bracket, the sim's 3-lot
market order stuck 1-of-3 filled for fourteen minutes, every Chart Trader
close produced no order, this app's CLOSEPOSITION (the 15-second naked-leg
guard, which fired correctly) answered "Close operation failed. Operation
timed out", File > Exit hung and NinjaTrader had to be killed; the position
was closed at the broker's web page. NinjaTrader's trace shows the bridge
AddOn running then was the previous build, which did heavy work inside
NinjaTrader's own callbacks (a full snapshot of every account and a
synchronous socket write under one lock on every tick, position and balance
event, and a market-data subscribe from inside the position callback) —
a lock-ordering deadlock between NinjaTrader's market-data and adapter
threads is the one explanation that fits every symptom.

### Fixed
- **AddOn: NinjaTrader's callbacks never call back into NinjaTrader.**
  1.0.5rc1 had already moved snapshots and socket writes to the bridge's
  sender thread, but the market-data subscribe was still made from inside
  `OnPositionUpdate`, on NinjaTrader's adapter thread. The callback now only
  records the instrument (`pendingSubscribe`) and wakes the sender, which
  subscribes — and releases — outside NinjaTrader's locks. Verified in the
  bridge harness: the subscribe runs on `STB-Send`, and the callback returns
  at once even when the subscribe itself takes 400 ms.

### Added
- **"NinjaTrader is not executing closes" alarms.** NinjaTrader's own
  error line (`|0|64|Close operation failed …`) in its log now raises a
  sticky red alert, and so does a close this app wrote that NinjaTrader has
  neither executed nor even logged a Close order for after `CLOSE_ACK_S`
  (12 s) while its log is in view. Both say the same thing: close the
  position at the broker (web/mobile) and restart NinjaTrader. Tonight the
  operator found out by watching the chart.

## 1.0.5rc1 — 2026-11-03 (pre-release)

Findings of the 2026-11-03 review of a live install (ten accounts, one
funded), each confirmed against NinjaTrader's own log before it was fixed.

### Fixed
- **The bracket guard tailed the wrong NinjaTrader log and closed two
  correctly protected positions.** `_nt_log_file` picked the lexically
  greatest `log.<date>.<roll>.txt`, but NinjaTrader also opens a new roll
  number for a one-line "Session Break" stub (a second launch attempt, its
  own shutdown) and keeps logging to the old file. On 2026-11-02 the guard
  tailed a 61-byte `.00001` stub from 11:22 until midnight, then read the
  new day's file from its start: at 00:20 it knew the stop placed after
  midnight but not the one from 23:58, reported "SHORT 4 has 2 contracts of
  stop working", and flattened both strategies' legs on two accounts. The
  guard now tails the file NinjaTrader is actually writing (newest write,
  stubs never chosen while a real log exists) and the tail resumes a file
  where it left it instead of replaying it.
- **A scoped rule with no symbols and no strategies applied to every
  signal.** On an ENTRIES-OFF profile, one such rule with Entries ON — an
  ADD RULE saved before a strategy chip was picked — turned an account back
  into "take everything" and shadowed every rule after it (1632306,
  2026-11-03: four strategies it was meant to ignore). Such a rule now
  coerces to nothing: dropped on load with a log line, never matched, and
  refused — with the rule number — by the web editor, the terminal editor
  and `/api/profiles`. The editors label it "NO SCOPE" while it is being
  built.
- **The global strategy → symbol filter treated `ES-ChopFade`,
  `GC-ChopFade` and `NQ-ChopFade` as one strategy.** Filter identity
  stripped any known-root prefix, so a filter on one would have gagged the
  other two on their own markets, and the picker offered only the first of
  each family (156 templates → 132 choices). Names now match when at most
  one side carries an instrument prefix: `GC-MacroZoneB` still catches
  `macro_zone_b`, but two prefixed names must agree on the prefix. The
  pickers list every per-market template.
- The web editor's save reply named every account in the map it carried
  along ("profiles saved for A, B, C…") when exactly one had been saved;
  it now names the one account (`profile saved for X` / `profile reset for X`).
- A signal that fanned out to exactly one account showed only "N skip" in
  the feed, which read as a total skip; it now shows the account it went to.
- README: a **soft** limit flattens the account too (both modes do; soft
  is the one you can resume) — the text said it only paused.

### AddOn (`addon/SocketTraderBridge.cs`)
- A snapshot whose account or position list could not be read was
  published as an empty — flat — book. It is now skipped (or marked
  `partial`); collections are read under NinjaTrader's lock.
- A new client is registered before its first snapshot is built, and that
  snapshot comes from the sender thread like every other one, so a fill
  can no longer land between "snapshot built" and "client registered".
- Closing an instrument on one account no longer drops market data for the
  same instrument on every other account (unrealized P&L went to 0 for the
  rest of their trade); the last price is seeded from NinjaTrader's last
  known trade on subscribe.
- `close_position` acked success when nothing matched; it acks false now,
  and also accepts NinjaTrader's "NQ DEC26" spelling of a contract.
- Accounts created by a connection that comes up after start-up are hooked
  on every status update (hooks tracked, never attached twice); each
  account carries its connection `status`; the accept loop survives
  transient socket errors and a failed bind is retried on every heartbeat;
  acks and broadcasts to one client are serialised; a failing command no
  longer ends the client's reader; `\uXXXX` in commands is decoded;
  `qty` is culture-invariant; cash is read in the account's denomination.

## 1.0.4 — 2026-10-31

The hardening pass after the first day with outside users: every finding of
the 2026-10-30 security review that is this app's to fix, the four items
deferred from the 1.0.0 review, and two defects found while verifying them.
Executed, not only read: the update handover now runs for real under cmd.exe
on the Windows CI runners, the websocket connection is proven against a live
server, the installer is built and smoke-installed on a clean runner, and the
P&L archive loader was fuzzed with 2,500 hand-edited month files.

### Fixed
- **The AddOn's token, port and bind files were not being written at
  start-up.** `main()` published them before it had read the NinjaTrader
  folder and the port from the config: on a normal start the writes were
  skipped without a word (the token file on the operator's PC was dated five
  days back), and when they did run they carried the built-in port 36984,
  not the configured one — the collision with NinjaTrader's AT Interface seen
  on the second PC. The settings are loaded first now (`bridge_startup`),
  then the files are written.
- **A hand-edited P&L month file could stop the app from starting.** A day
  whose record was not an object (`"2026-10-04": -2.5`) raised out of the
  loader, which nothing caught. Bad days, non-date keys and malformed
  `accounts` / `trades` fields are now set aside with a log line and the rest
  of the month loads and serves. Found by fuzzing; 2,500 generated files pass.
- Hand-edited config values come back typed: a bare string in
  `follower_accounts` is one account (it used to iterate as six one-letter
  accounts), ports are ints in range or the default, `account_limits` are
  finite numbers with valid modes (a `"500"` string used to raise on every
  balance poll, leaving the limit dead), the account name is sanitised.
- **Web limits follow the terminal's sign rules.** A negative target is made
  positive; a positive stop is profit protection only — needs a positive
  session P&L and is capped at 90% of it — otherwise refused with the reason.
  Before, a positive stop saved from the web page tripped the moment it was
  saved, a hard one flattening the account.
- **Replay guard:** a publisher that closed, re-entered and closed again
  inside the post-reconnect window no longer loses the second close — a
  close is only a replay when no entry of ours on that root was fired after
  the first one (a replayed entry is stopped by id dedup and never fired, so
  a real replay still is one).
- **Deferred legs stop on a role change.** A delayed or staggered entry
  checks, before every write, that its account still has the role it was
  planned for (leader / follower / round-robin); re-roled or dropped
  mid-flight, it aborts with the reason logged.
- The `CLOSESTRATEGY` / `CANCEL` fan-out after a staggered entry addresses
  every tranche id exactly once (verified; a regression test now proves it
  with the same id used as order id and strategy id).

### Security (2026-10-30 review)
- **Bridge AddOn** (`addon/SocketTraderBridge.cs`, recompile with F5):
  binds **127.0.0.1** unless `SocketTraderBridge.bind` says `any` —
  SocketTrader writes `any` when it runs under WSL or reaches NinjaTrader on
  another machine, `loopback` otherwise; repeated wrong tokens from one
  address are refused quietly for 30 s after three failures and logged once a
  minute; command lines are capped at 4 KB; `close_position` matches the
  contract or product name exactly (a blank instrument used to close the
  first open position found); and every broadcast is written from one sender
  thread — NinjaTrader's account, position and tick event threads only
  signal it, they never block on a socket.
- **Signal path:** `max_signal_contracts` (default **25**, `0` = off) caps
  the quantity any one signal may carry; `allowed_roots`, when set, is the
  only markets an entry may trade. Closes are never blocked. Both rejected
  signals show as `REJECTED` with the reason.
- The updater fetches the installer and its `.sha256` only from
  `https://github.com/42U/socket-trader/releases/download/…`.
- A `ws://` server URL to anything but this machine is logged as
  `UNENCRYPTED SERVER URL` on every connection and shown once in the alert
  line; the token is also sent as an `Authorization: Bearer` header so the
  server can stop reading it from the URL.
- What the server sends is data: a non-string `signal` or a non-numeric
  `ts` is a rejected frame, not an exception that dropped the connection
  into reconnect backoff; rejected raw text and the server's name are
  scrubbed of escape sequences before the dashboard prints them.

### Changed
- The installer always shows the destination page — on an upgrade too,
  pre-filled with the current folder — so the app can be put on another
  drive. A silent upgrade (the in-app update) keeps the existing folder.

### Verified
- The update handover script is executed by cmd.exe in the Windows test
  matrix with stub Setup/exe for both outcomes: result and history files,
  restart of the new or old version, self-delete on success only, and the
  next start's report of the result.
- The websocket connection is made against a real server in the suite: the
  token arrives in the URL and as the bearer header.

Not in this release, by decision: an account allow-list inside the AddOn
(a stale list would refuse a legitimate flatten — the wrong failure mode for
a risk control) and moving the bridge token out of the OneDrive-synced
NinjaTrader folder (both sides of the bridge would have to agree on the new
place; a NinjaTrader folder under OneDrive is better excluded from sync
altogether). Code signing of the releases waits on a signing identity.

## 1.0.3 — 2026-10-31

### Fixed
- **Every trade on an account whose ATM uses a simulated stop was closed
  15 s after entry.** NinjaTrader holds a simulated stop locally until its
  trigger trades and logs it as `Name='SimStop1' New state='Trigger
  pending'`. The bracket guard's naked watch counted only orders named
  `Stop…` in the states the ATI dump spells (`TriggerPending`), so it saw
  no stop at all, declared the position unprotected after
  `BRACKET_ATTACH_S` (15 s) and closed it — on every entry. Reported by a
  user on 2026-10-30. A stop now counts under any of NinjaTrader's names
  (`Stop`, `Stop1`, `SimStop1`) and in the log's own spellings (`Trigger
  pending`, `Partially filled`, `Change submitted`, `Change pending`); a
  stop mid-trail (`Change submitted`) counts too, and a rejected `SimStop1`
  is handled as a rejected stop. When the watch does act, the log now also
  lists every order NinjaTrader shows open on that root, so the next
  unfamiliar name is diagnosable from the log alone.

## 1.0.2 — 2026-10-30

### Fixed
- **The in-app update (U / UPDATE) could do nothing, silently.** 2026-10-30
  15:46 on the operator's PC: 1.0.1 was downloaded and SHA-256-verified, the
  app stopped cleanly, and then nothing — no install, no restart, the
  handover script still sitting in `%TEMP%`. The handover ran the Setup
  from a *detached* cmd with no window: Setup's failure exit code was
  echoed into a window that did not exist, `timeout`/`pause` cannot run
  without a console, `/SUPPRESSMSGBOXES` turned any question into Cancel,
  and the script quit without restarting the old version. What exactly
  made Setup quit on that PC was therefore not recorded. The handover is
  now a visible **SocketTrader update** window; Setup runs with
  `/LOG=%TEMP%\SocketTrader-Setup-<version>.log`; its exit code goes to
  `%TEMP%\SocketTrader-update.log` (one line per attempt) and to a result
  file the next start reads back and reports — `UPDATE  installed v…`, or
  `UPDATE  the last attempt … FAILED — Setup exit code N: <what that code
  means>` in the log and the alert line; SocketTrader is started again
  whether Setup succeeded (the new one) or not (the old one); the script
  waits two seconds after the app is gone; and it is written with plain
  CRLFs (text mode had doubled them).
- **A refused "already running" window held the installer's running-app
  mutex.** The AppMutex was taken before the instance-lock check, so a
  second SocketTrader left open on its "already running — this window can
  be closed" screen made any silent Setup (the in-app update) quit at its
  running-app check. Only the instance that owns the lock holds the mutex
  now.
- `SESSION START` logs the version and whether it is the installed app or
  a script run, so a log shows which build was running.

## 1.0.1 — 2026-10-30

### Fixed
- **Installing 1.0.0 made NinjaTrader show "Unable to load ATM strategy
  template from file '…\templates\AtmStrategy\algoNQmed.xml'".**
  `algoNQmed.xml` is a *stop* strategy template (the one `NQ_Med` uses);
  NinjaTrader keeps those in `templates\StopStrategy`, but the 1.0.0
  Setup.exe copied every file in `strategy\` into `templates\AtmStrategy`,
  so NinjaTrader found a stop template in its ATM folder and could not read
  it as one. Orders were never affected — the ATM templates themselves were
  in the right place — only the error dialog. The installer now sorts the
  templates by kind at build time (`scripts/sort_templates.py`; a file that
  is neither kind fails the build), installs each kind to its own
  NinjaTrader folder, and removes the misplaced copy 1.0.0 left behind
  (only a file with the name of a shipped stop template whose content is a
  stop strategy document; an operator's own ATM template of that name is
  left alone). Existing templates are still never overwritten. The release
  smoke test now installs against a fake `Documents\NinjaTrader 8` with the
  stray 1.0.0 file planted and checks the placement and the cleanup.
- **`U` (check for / install an update) was a hidden key.** It worked but was
  not listed in the controls bar. The bar now shows `U=UPDATE`, the README
  key table has the row, and a test parses the keyboard loop and fails if a
  handled key is missing from the bar.

Already on 1.0.0: the app offers this update in its alert line and web
header; `U` or the UPDATE chip installs it, and the installer cleans up the
stray template. The review findings listed under 1.0.0 as "Deferred to
1.0.1" remain open and move to the next release.

## 1.0.0 — 2026-10-30

The first release that installs and updates like a Windows application
(`SocketTrader-Setup-1.0.0.exe`, in-app updates) and keeps one record across
Windows and WSL. Everything below was verified on the operator's machine or by
the test suite (1,140 tests, Linux and Windows, Python 3.10–3.13) unless
marked otherwise. Reviewed live with the operator on 2026-10-29; the QA pass
and three adversarial security sweeps are in, their remaining lower-severity
findings are listed under "Deferred to 1.0.1".

### Fixed
- **The trading loop froze when Remote Desktop connected.** 2026-10-29
  21:48:58 to 08:54 the next morning: nine hours of missed signals while the
  web page still showed cached state. Cause, confirmed when a single Esc in the
  console window brought it back: the console was in Windows' QuickEdit
  *selection* mode — a click in the window (the one that lands on it when a
  Remote Desktop session takes over the screen) pauses every write to the
  console until Esc or Enter, and the dashboard is written from the trading
  loop. QuickEdit is now switched off for the app's window at start-up
  (`"console_quick_edit": true` keeps it). The 1.0.0 release was rebuilt with
  this on 2026-10-30; a first-day 1.0.0 install must run the Setup again by
  hand (same version number, so the in-app updater does not offer it).
- Hardening from the same incident: the X-close switch-off effect no longer
  asks the console host to render the window every 1.5 s (`PrintWindow`,
  which runs under the console lock the loop's writes need); it tracks the
  window's position only and the helper draws its panel there (see Known
  limits).
- **A frozen trading loop looked healthy.** The web header now turns red with
  `MAIN LOOP STALLED <n> min — restart SocketTrader` as soon as the loop misses
  15 s of turns (`loop_stalled_s` in `/api/state`), whatever the cause.
- Release workflow no longer appends generated notes to a hand-written release
  body (the duplicated *Full Changelog* line on 1.0.0).
- **Config saves silently dropped on Windows.** A rename over a file another
  thread had open failed with "Access is denied … .tmp" and the setting was
  lost while the app believed it had saved — the cause of profiles that
  "reset" after a restart. The config is now served from memory, written under
  a lock outside the read path with retries, refused saves are kept in memory
  and retried every 2 s, and a save that does not land is reported in the
  alert line and the web reply instead of being swallowed.
- **A transient unreadable config could be rewritten from `{}`**, wiping
  profiles, token and accounts. An existing file that cannot be parsed now
  blocks saves until it can be read.
- **P&L archive lost records on a failed write** (the month was marked clean
  before the write succeeded; the exit-time save then found nothing to do).
- **Profile editor could erase other accounts' profiles**: SAVE/RESET sent the
  page's whole map, which a stale or failed poll could leave empty. The editor
  now names the one account it edits.
- **Dead accounts buried the live ones.** NinjaTrader lists every account a
  connection has ever reported; unmanaged accounts with no cash, no position
  and no working order fold away (plus a Hide button), positions sort
  managed-first.
- Menus opened only after a fresh NinjaTrader state dump (seconds on a busy
  session); they now read the shared snapshot. Dashboard polls no longer copy
  the whole config per account (web_live 25 ms → <1 ms at 81 accounts); ATM
  template listing cached; console redraws batched.
- Closing the console with the X skipped the final P&L save and left the
  instance lock stale; a console-control handler now does the orderly stop.
- **Limits set from the web UI did not lift a soft lockout** (the terminal's
  limits prompt always did). An account tripped on a stale target stayed out
  for the rest of the session after the target was raised — Sim101,
  2026-10-29, 11:50 to the 4:20 PM reset. New limits now re-arm the account
  on both paths; hard locks still hold until reset/exit.
- The "signal skipped" alert named the first three skipped legs and left out
  accounts held by a stop/target lock. It now lists every account grouped by
  reason, plus `locked: …`, and the log line carries the lock map.
- **A refused save no longer erases another writer's changes.** While the
  disk refused this app's saves, a config edit made meanwhile by something
  the instance lock does not cover (an older build, the other OS with the
  lock overridden, an edit by hand) was replaced wholesale by this app's
  memory on the next successful write. The pending save now merges: the
  file is the base, this app's changed keys go over it, and the log names
  both sides (`CONFIG … merged: this app's [...] over the file's [...]`).
- A scoped rule whose Entries is INHERIT on an ENTRIES OFF profile never
  enters, yet a strategy listed in it looked enabled. It is now flagged in
  the profile summary ("⚠ 1 never enters"), in both rule editors (with a
  confirm on save in the web UI), and in the log digest.

- **Bridge reconnect storm.** When the AddOn refused the token (or closed
  the stream), the bridge task reconnected in a tight loop — 23,000 times
  in 16 s on 2026-10-27 — and the two lines it logged each time rotated
  three files of trading history out of the log. It now backs off like an
  unreachable port (1 → 30 s), says so once per step, and retries a dropped
  stream after a second.
- **Profile import shows what it is about to do.** A weeks-old export file
  replaced a live entries-ON profile behind a generic "Replace?" prompt
  (2026-10-29 08:26; the account then sat out every signal of the session).
  The web and terminal confirms now show the account's current setup, the
  file's setup, its scoped strategies, and where/when the file was exported.

- A second launch while SocketTrader runs printed its refusal and closed the
  window in the same instant (twice on 2026-10-29); it now waits for a key.
- Instance lock: a holder whose process cannot be inspected (another user's
  or an elevated SocketTrader — access denied) counts as live, not dead.
- The Windows side no longer renames a WSL config it did not adopt.
- Switch-off overlay only on the window's X, not at logoff/shutdown.
- `build.ps1` / CI: the plain `python` fallback (no `py` launcher) was
  broken by a PowerShell descending-range slice.

- **Second machine, same NinjaTrader folder.** The bridge token file is now
  adopted when another SocketTrader already put one there (OneDrive-shared
  NinjaTrader folders), instead of each start overwriting the other's and
  taking its bridge down; a rotation from the config still publishes. The
  AddOn's port is a file (`SocketTraderBridge.port`, written from the Live
  Monitor setting) rather than a constant to edit per machine, and the probe
  names an ATI-port clash for what it is (`read error: [WinError 10053]` on a
  port NinjaTrader's own AT Interface occupies).

### Added (operability, after the 2026-10-29 stale-profile restart)
- `PROFILE DIGEST` log lines whenever profiles are loaded or saved: per
  account, what it will do and every scoped rule with its scope — a restart
  that comes up on an older profile set is visible at the minute it happens.
- `.voidorigin_profile_history/` beside the config: a dated copy of every
  profile set that reached the disk (newest 60, unchanged sets not
  duplicated), so a lost or overwritten profile can be put back by hand.

### Added
- **One data home** for Windows and WSL runs (`C:\Users\<you>`, reached from
  WSL through `/mnt/c`), with one-time merge of the old WSL-side history from
  either side; machine-specific values (NinjaTrader folder, host override)
  translated or scoped per OS. `SOCKETTRADER_HOME` overrides.
- **Instance lock** with heartbeat so two SocketTraders cannot write the same
  home; merge-on-write for the P&L month as a second line of defence.
- **SocketTrader.exe** (`build.bat`): PyInstaller build with icon and version
  resource; `install.bat` installs the exe when present (no Python on the
  target), registers in Settings → Apps with an uninstaller, stamps an
  AppUserModelID on the shortcuts; the app sets its title, icon and App ID on
  its console window at start-up.
- **`SocketTrader-Setup-X.Y.Z.exe`** — a one-click per-user installer (Inno
  Setup; `installer/SocketTrader.iss`) built and smoke-installed by the
  release workflow on a `vX.Y.Z` tag and attached to the GitHub release next
  to the bare zip, each with a SHA-256. Upgrades in place; asks to close a
  running SocketTrader (the app now holds a named mutex for it).
- **In-app updates.** The installed app checks GitHub's latest release at
  start-up and every six hours; a newer one shows in the alert line and the
  web header. `U` / the UPDATE chip downloads the installer and its
  published SHA-256, refuses a mismatch, stops cleanly and lets the silent
  installer replace the files and restart the app. `"update_check": false`
  disables the check.
- Installer installs from the folder it runs in and refuses to downgrade an
  installed copy to an older GitHub release (`-FromGitHub` to force).
- Open/close effects: digital rain on open, CRT switch-off on close — in the
  terminal, in the web UI, and (via a detached helper over the window's last
  snapshot) when the console is closed with the X. `"fx": false` disables.
- Desktop icon (`images/sockettrader.ico`, regenerated by `scripts/make_icon.py`).
- `--version` flag; `web_hidden_accounts`, `nt_host_os`, `wsl_legacy_scanned`
  config keys; `/api/hide_account`; `only` on `/api/profiles`.

### Unchanged on purpose
- The NinjaScript AddOn (`addon/SocketTraderBridge.cs`) is the build that has
  been running since October 25. A connection-status field was prototyped and
  withdrawn: it compiled against NinjaTrader.Core.dll but stalled the first
  snapshot on a live NinjaTrader; the dashboard does not need it.

### Deferred to 1.0.1 (review findings, lower severity — none affect an order that is placed)
- Replay-guard false positive on an id-less close repeated legitimately within the window.
- `CLOSESTRATEGY` fan-out can send one close per tranche id twice when a stagger was recorded
  under both ids; NinjaTrader rejects the duplicate.
- Deferred (delayed/staggered) legs are cancelled on exit but not on a mid-flight role change.
- Per-entry quantity ceiling and coercion of odd limit values in the web limits form.
- Prop flat time cap, micro-map and role validation on config load; day-record hardening in
  the P&L archive against a hand-edited month file.
- ANSI scrubbing of server-sent strings before they reach the terminal; linear
  `_parse_ati_fields` with a buffer cap; envelope type validation; strategy-name path
  characters in file names; a missing `Host` header answered 403; `RecursionError` guard on
  nested JSON; a warning when the server URL is `ws://` rather than `wss://`.
- Installer: refuse a non-empty custom `InstallDir`; `Unblock-File` on extracted scripts;
  `uninstall.cmd` OEM encoding; bundle `anthropic` in the exe for the AI gate.

### Known limits
- The in-console effects cannot show on an X-close (Windows hides the window
  first); the detached helper covers that case.
- The X-close helper draws a dark panel at the window's last position rather
  than the window's own image: capturing that image went through the console
  host's renderer and could freeze the trading loop.
- The session clock treats 4:20–6:00 PM ET as closed; a fill in the 4:30–5:00
  PM reopening would be dated to the next session as an unattributed amount.
