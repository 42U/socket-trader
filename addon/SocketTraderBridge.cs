// SocketTraderBridge — NinjaScript AddOn for live account/position/P&L streaming
//
// Optional companion to Socket Trader's Python client. The TCP AT Interface
// only pushes state transitions (open/close/fill), so mid-trade unrealized
// P&L and live prices aren't visible to an external monitor. This AddOn runs
// inside NinjaTrader and publishes JSON lines with live data on every tick
// and account/position event.
//
// INSTALL
//   1. Drop this file into  Documents\NinjaTrader 8\bin\Custom\AddOns\
//   2. In NinjaTrader 8 →  Control Center  →  New  →  NinjaScript Editor
//   3. Press F5 to compile.
//   4. Restart NinjaTrader. The AddOn auto-loads and starts listening.
//
// WIRE FORMAT
//   Each line is a standalone JSON object (newline-delimited); each account
//   carries "status" (its connection's status) and a line that could not
//   read every account carries "partial":true. Example:
//     {"t":1713885600.123,"acct":"Sim101","cash":27462.14,"realized":-2.18,
//      "unrealized":-125.50,"positions":[
//        {"inst":"NQ JUN26","qty":-1,"avg":27068.25,"last":27074.50,"pl":-125.50}
//      ]}
//
// PROTOCOL
//   - Pure push: clients connect, receive a full snapshot immediately,
//     then receive updates whenever account / position / price changes.
//   - Multiple clients supported (list of TcpClient; one sender thread
//     writes to all of them — NinjaTrader's own threads never block on a
//     socket).
//   - Binds 127.0.0.1 unless SocketTraderBridge.bind (next to the token)
//     says "any": SocketTrader writes "any" when it runs under WSL or
//     reaches NinjaTrader over the LAN, "loopback" otherwise.
//   - Default port 36984 to sit alongside NT's built-in ATI on 36973
//     (SocketTraderBridge.port next to the token overrides it)
//     without colliding with VSCode's auto-port-forwarder (which claims
//     36974 on loopback if your terminal session is using it).

// CHANGES 2026-11-03 (review of a live install; each site tagged [FIX-x])
//   A  Account.All / acct.Positions are copied under NinjaTrader's lock; a
//      read that still fails ABORTS the broadcast (or marks the line
//      "partial") instead of publishing an empty — i.e. flat — book.
//   B  A new client is registered BEFORE its first snapshot is built, and
//      that snapshot comes from the sender thread like every other one, so
//      no fill can land between "snapshot built" and "client registered".
//   C  Market data is released only when NO account still holds the
//      instrument (one account closing NQ no longer zeroes everyone's NQ P&L).
//   D  close_position also accepts NinjaTrader's "NQ DEC26" spelling and
//      acks false when nothing matched.
//   E  Accounts that appear after start-up (a connection that comes up
//      later) are hooked; hooks are tracked so none is attached twice.
//   F  Each account carries its connection "status".
//   H  The accept loop survives transient socket errors; a listener that
//      failed to bind is retried on every heartbeat.
//   I  Acks and broadcasts to one client are serialised by a per-client lock.
//   J  Last price seeded from NT's last known trade when subscribing.
//   K  qty serialised culture-invariant.
//   L  A terminated flag is checked by every callback; subscribe/unsubscribe
//      decisions run on the sender thread, never inside NT's callbacks.
//   M  \uXXXX escapes decoded in incoming commands.
//   O  A failing command only fails that command; a client whose reader
//      loop ends is evicted at once.
//   P  A position event counts as a close on Operation.Remove too.
//   Q  Cash / realized read in the account's own denomination.
//
// CHANGES 2026-12-07 [FIX-W] Feed watchdog and auto-reconnect
//   NinjaTrader 8.1.9.1's Tradovate adapter (Self-FUNded, Tradeify) can go
//   deaf while Control Center stays green. If Tradovate drops a websocket
//   again within seconds of an automatic reconnect, the adapter logs
//   TriggerTradeReconnect, never reconnects and never changes status.
//   Seen in this machine's trace files 2026-12-03 01:38 (Tradeify, order
//   channel, 10h46m) and 2026-12-07 05:50 (Self-FUNded, prices and orders,
//   6h51m). Sim stops and targets cannot fire without prices, and OIF
//   entries were filled at the frozen quote. A manual disconnect/reconnect
//   was the only fix.
//   The watchdog thread (STB-Watchdog) runs two independent checks:
//     1. Trace: tails NinjaTrader's own trace file. A Tradovate websocket
//        error that NinjaTrader has not handled (no disconnect/restart line
//        for that connection) within TraceDeadAfter means a dead channel.
//        Replayed against every trace file from 2026-11-06 to 2026-12-07,
//        it flags exactly the two incidents above and nothing else.
//     2. Canary: no NQ quote or trade for CanaryStaleAfter while CME Globex
//        should be open and a Tradovate connection says Connected. Only a
//        canary that has been seen trading since it was subscribed can be
//        judged silent (first install subscribed the bare "NQ", which
//        Tradovate rejects, and the watchdog reconnected three times for
//        nothing, 2026-12-07 16:46-16:50). The canary is now the real
//        front-month contract ("NQ 12-26").
//   The remedy is the manual one, automated: disconnect and reconnect the
//   affected connection(s). At most MaxReconnectsPerEpisode tries, at least
//   ReconnectGrace apart. After that it only alarms until prices are seen
//   again. The trace check has its own budget (MaxReconnectsPerEpisode per
//   30 minutes), so a misbehaving price check can never switch it off. It
//   never connects a connection that was not already connected.
//   Each step goes to the Output tab and the Alerts window with a sound,
//   and to SocketTrader as "feed" in every snapshot:
//     "feed":{"state":"ok|waiting|reconnecting|stale|closed|disconnected|
//             unknown|starting","ok":true,"canary":"NQ 12-26","age":0.4,
//             "reconnects":0,"detail":"..."}
//   A client should not open positions unless feed.ok is true.

#region Using declarations
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using NinjaTrader.Cbi;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript.AddOns;
#endregion

namespace NinjaTrader.NinjaScript.AddOns
{
    public class SocketTraderBridge : AddOnBase
    {
        // ---------- User-tunable ----------
        // 36984 sits adjacent to NT's ATI on 36973 (easy to remember as a
        // pair) and deliberately avoids 36974, which VSCode's built-in
        // port auto-forwarder is prone to claiming on loopback when it
        // runs in the same session — that creates a silent loopback-only
        // listener that wins over our 0.0.0.0 binding and starves clients
        // on the same box of data.
        private const int DefaultListenPort = 36984;
        // SocketTrader writes the port it expects into this file next to
        // the token (Setup > 9 > 4 / every start); without one, or with a
        // bad value, the default above applies. So a machine whose NT ATI
        // already sits on 36984 moves the bridge without editing this file.
        private const string PortFileName = "SocketTraderBridge.port";
        private int listenPort = DefaultListenPort;
        // Loopback unless SocketTraderBridge.bind says "any". This socket
        // streams balances and accepts a FLATTEN, so it is not offered to
        // the LAN by default; SocketTrader under WSL (classic NAT reaches
        // the host over the vEthernet subnet) or on another machine writes
        // "any" and the Windows Firewall rule for NinjaTrader is then the
        // boundary, as before.
        private const string BindFileName = "SocketTraderBridge.bind";
        private IPAddress bindAddress = IPAddress.Loopback;

        // Heartbeat snapshot while idle so stale-detection on the client side
        // has something to see. NT may go minutes without events when flat.
        private static readonly TimeSpan HeartbeatInterval = TimeSpan.FromSeconds(5);

        // Per-write deadline. Windows default TCP keepalive on a half-open
        // connection is ~2h — without this, one dead peer can wedge the
        // whole broadcast thread and starve every live client.
        private const int WriteTimeoutMs = 750;

        // ---------- Feed watchdog [FIX-W] ----------
        // See CHANGES 2026-12-07 at the top of the file.
        // Master switch. false = no watchdog; the add-on behaves as before.
        private static readonly bool WatchdogEnabled = true;
        // false = detect and alarm only, never disconnect anything.
        private static readonly bool AutoReconnect = true;
        // Instruments whose quotes prove the feed is alive: roots of CME
        // quarterly equity-index futures (NQ, ES, YM, RTY and their micros),
        // turned into the front contract ("NQ" -> "NQ 12-26", rolling 8 days
        // before the third-Friday expiry and re-checked every 30 minutes),
        // or explicit contracts such as "NQ 03-27". A bare "NQ" is not a
        // contract: Tradovate rejects it ("Symbol is inaccessible").
        // NQ quotes change several times a second on Globex, so a minute of
        // silence is never the market being quiet.
        private const string CanaryRoots = "NQ";
        private static readonly TimeSpan CanaryStaleAfter = TimeSpan.FromSeconds(60);
        // A Tradovate websocket error in the trace with no disconnect or
        // restart logged for that connection after this long = dead channel.
        // NinjaTrader normally logs its handling in the same millisecond.
        private static readonly TimeSpan TraceDeadAfter = TimeSpan.FromSeconds(20);
        // After a reconnect, how long to wait for prices before trying again.
        private static readonly TimeSpan ReconnectGrace = TimeSpan.FromSeconds(90);
        // Reconnects per episode. Once used up, the watchdog keeps alarming
        // but stops reconnecting until it sees prices again (for example a
        // CME holiday halt that the weekday schedule does not know about).
        private const int MaxReconnectsPerEpisode = 3;
        private static readonly TimeSpan WatchdogPoll = TimeSpan.FromSeconds(2);
        // Connections the watchdog may reconnect. Empty = every connection
        // that uses NinjaTrader's Tradovate adapter (Self-FUNded, Tradeify,
        // MyFundedFU). Example: new[] { "Self-FUNded" }.
        private static readonly string[] ReconnectOnly = new string[0];
        // Alarm sounds, from NinjaTrader's sounds folder.
        private const string AlarmSound = "ConnectionLost.wav";
        private const string RecoveredSound = "Connected.wav";

        // ---------- Authentication ----------
        // This socket streams account balances and accepts a FLATTEN
        // command, so an unauthenticated peer could both read the book and
        // close every position. It must bind beyond loopback (SocketTrader
        // commonly runs under WSL and reaches the host over its NAT
        // subnet), so a network boundary alone cannot be the control.
        //
        // SocketTrader writes a random secret next to NT's user data and
        // sends it as the first line of every connection. No valid token,
        // no snapshot and no commands.
        private const string TokenFileName = "SocketTraderBridge.token";
        // Every legitimate client writes its auth line immediately on
        // connect, so this only needs to cover network latency.
        private const int AuthTimeoutMs = 1000;
        // Re-read the token at most this often when one does not match, so
        // a rotated secret recovers without restarting NinjaTrader.
        private const int TokenRefreshMs = 5000;
        private volatile string sharedToken;
        private DateTime lastTokenRead = DateTime.MinValue;
        private readonly object tokenLock = new object();

        private string TokenPath()
        {
            try
            {
                return Path.Combine(NinjaTrader.Core.Globals.UserDataDir, TokenFileName);
            }
            catch { return null; }
        }

        private IPAddress ResolveBindAddress()
        {
            try
            {
                var path = Path.Combine(NinjaTrader.Core.Globals.UserDataDir, BindFileName);
                if (!File.Exists(path))
                    return IPAddress.Loopback;
                var text = File.ReadAllText(path).Trim().ToLowerInvariant();
                if (text == "any" || text == "all" || text == "0.0.0.0")
                    return IPAddress.Any;
                if (text == "loopback" || text == "local" || text == "127.0.0.1")
                    return IPAddress.Loopback;
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: ignoring {path} ('{text}' is not 'any' or 'loopback') — binding 127.0.0.1",
                    PrintTo.OutputTab1);
            }
            catch (Exception ex)
            {
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: could not read bind file: {ex.Message} — binding 127.0.0.1",
                    PrintTo.OutputTab1);
            }
            return IPAddress.Loopback;
        }

        private int ResolveListenPort()
        {
            try
            {
                var path = Path.Combine(NinjaTrader.Core.Globals.UserDataDir, PortFileName);
                if (!File.Exists(path))
                    return DefaultListenPort;
                int p;
                var text = File.ReadAllText(path).Trim();
                if (int.TryParse(text, out p) && p >= 1 && p <= 65535)
                    return p;
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: ignoring {path} ('{text}' is not a port) — using {DefaultListenPort}",
                    PrintTo.OutputTab1);
            }
            catch (Exception ex)
            {
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: could not read port file: {ex.Message} — using {DefaultListenPort}",
                    PrintTo.OutputTab1);
            }
            return DefaultListenPort;
        }

        private void LoadToken()
        {
            string loaded = null;
            try
            {
                var path = TokenPath();
                if (path != null && File.Exists(path))
                    loaded = File.ReadAllText(path).Trim();
            }
            catch (Exception ex)
            {
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: could not read token: {ex.Message}",
                    PrintTo.OutputTab1);
            }
            sharedToken = string.IsNullOrEmpty(loaded) ? null : loaded;
            lastTokenRead = DateTime.UtcNow;
        }

        /// <summary>
        /// Re-read the token file when the offered secret does not match the
        /// one held in memory. Without this the token is fixed for the whole
        /// NinjaTrader session, so writing the file — which is exactly what
        /// SocketTrader does on every start — would not take effect until NT
        /// restarted, and the client would loop on rejected connections.
        /// Rate-limited so a bad peer cannot drive constant disk reads.
        /// </summary>
        private void RefreshTokenIfStale()
        {
            lock (tokenLock)
            {
                if ((DateTime.UtcNow - lastTokenRead).TotalMilliseconds < TokenRefreshMs)
                    return;
                LoadToken();
            }
        }

        /// <summary>Length-constant compare so a wrong token leaks no timing.</summary>
        private static bool TokensMatch(string a, string b)
        {
            if (string.IsNullOrEmpty(a) || string.IsNullOrEmpty(b)) return false;
            if (a.Length != b.Length) return false;
            int diff = 0;
            for (int i = 0; i < a.Length; i++) diff |= a[i] ^ b[i];
            return diff == 0;
        }

        // ---------- Failed-auth backoff ----------
        // A peer that keeps offering wrong tokens is refused on sight for a
        // while, and written to the Output tab once a minute instead of once
        // per attempt: the 256-bit token is not guessable, but a scanner or
        // a misconfigured client (2026-10-29: NinjaTrader's own ATI polling
        // this port) could otherwise fill the tab and cost a thread per try.
        private const int AuthFailuresBeforeBackoff = 3;
        private static readonly TimeSpan AuthFailureWindow = TimeSpan.FromSeconds(60);
        private static readonly TimeSpan AuthBackoff = TimeSpan.FromSeconds(30);
        private static readonly TimeSpan AuthLogEvery = TimeSpan.FromSeconds(60);
        private sealed class AuthFailures { public int Count; public DateTime First; public DateTime Until; public DateTime LastLogged; }
        private readonly Dictionary<string, AuthFailures> authFailures = new Dictionary<string, AuthFailures>();
        private readonly object authLock = new object();

        private static string PeerAddress(TcpClient client)
        {
            try
            {
                var ep = client.Client.RemoteEndPoint as IPEndPoint;
                return ep != null ? ep.Address.ToString() : "?";
            }
            catch { return "?"; }
        }

        /// <summary>True when this peer is inside its backoff window.</summary>
        private bool AuthBackedOff(string peer)
        {
            lock (authLock)
            {
                AuthFailures f;
                if (!authFailures.TryGetValue(peer, out f)) return false;
                if (DateTime.UtcNow < f.Until) return true;
                if (DateTime.UtcNow - f.First > AuthFailureWindow) authFailures.Remove(peer);
                return false;
            }
        }

        /// <summary>Record a failed auth; returns true when it should be logged.</summary>
        private bool NoteAuthFailure(string peer)
        {
            lock (authLock)
            {
                AuthFailures f;
                var now = DateTime.UtcNow;
                if (!authFailures.TryGetValue(peer, out f) || now - f.First > AuthFailureWindow)
                {
                    f = new AuthFailures { Count = 0, First = now, Until = DateTime.MinValue, LastLogged = DateTime.MinValue };
                    authFailures[peer] = f;
                }
                f.Count++;
                if (f.Count >= AuthFailuresBeforeBackoff)
                    f.Until = now + AuthBackoff;
                if (authFailures.Count > 256)      // bound the table under a scan
                    authFailures.Clear();
                if (now - f.LastLogged < AuthLogEvery) return false;
                f.LastLogged = now;
                return true;
            }
        }

        // A command line longer than this is not a command. The reader stops
        // feeding a StringBuilder past it and drops the connection, so a peer
        // cannot grow memory by never sending a newline.
        private const int MaxCommandLineBytes = 4096;

        /// <summary>
        /// Read one newline-terminated command line, byte by byte (nothing
        /// buffered past the newline, nothing kept past MaxCommandLineBytes).
        /// Returns null when the peer closed, timed out, or overran the cap.
        /// </summary>
        private static string ReadCommandLine(NetworkStream stream)
        {
            var buf = new List<byte>(128);
            var one = new byte[1];
            while (true)
            {
                int n;
                try { n = stream.Read(one, 0, 1); }
                catch { return null; }
                if (n <= 0) return null;
                if (one[0] == (byte)'\n')
                    return Encoding.UTF8.GetString(buf.ToArray()).Trim();
                if (buf.Count >= MaxCommandLineBytes) return null;
                buf.Add(one[0]);
            }
        }

        /// <summary>
        /// Read one newline-terminated line with a hard deadline, without
        /// consuming anything past it (a StreamReader would buffer ahead
        /// and swallow the first command).
        /// </summary>
        private static string ReadLineWithTimeout(TcpClient client, int timeoutMs)
        {
            var sb = new StringBuilder();
            var stream = client.GetStream();
            client.ReceiveTimeout = timeoutMs;
            var deadline = DateTime.UtcNow.AddMilliseconds(timeoutMs);
            var one = new byte[1];
            while (DateTime.UtcNow < deadline && sb.Length < 512)
            {
                int n;
                try { n = stream.Read(one, 0, 1); }
                catch { return null; }
                if (n <= 0) return null;
                if (one[0] == (byte)'\n') return sb.ToString().Trim();
                sb.Append((char)one[0]);
            }
            return null;
        }

        // ---------- State ----------
        // [FIX-I] A connection plus the lock that serialises every write to
        // it: broadcasts come from the sender thread, acks from the client's
        // own reader thread, and NetworkStream allows one writer at a time.
        private sealed class ClientConn
        {
            public readonly TcpClient Tcp;
            public readonly object WriteLock = new object();
            public ClientConn(TcpClient tcp) { Tcp = tcp; }
        }

        private TcpListener listener;
        private Thread acceptThread;
        private Timer heartbeatTimer;
        private readonly List<ClientConn> clients = new List<ClientConn>();
        private readonly object clientsLock = new object();
        // [FIX-L] Set first on Terminated; every callback bails on it.
        private volatile bool terminated;
        // Work handed from NinjaTrader's callbacks to the sender thread, so
        // no callback ever takes Account.All / Positions locks while NT may
        // be holding its own: instruments whose subscription may now be
        // unused ([FIX-C]) and a request to look for new accounts ([FIX-E]).
        private readonly HashSet<Instrument> pendingRelease = new HashSet<Instrument>();
        // [FIX-R] Instruments a position just opened on. The subscription
        // itself (inst.MarketData.Update +=) is made on the sender thread,
        // never inside OnPositionUpdate: that call re-enters NinjaTrader's
        // connection and market-data locks from an account/adapter thread
        // that may already hold them. 2026-11-03 23:35:01 — an NQ fill on
        // the live account and a sim partial fill one millisecond apart,
        // during a 200-point spike — left NT's order and market-data
        // pipeline dead (bracket never acknowledged, sim fills stopped,
        // every close timed out, File > Exit hung) until it was killed.
        private readonly HashSet<Instrument> pendingSubscribe = new HashSet<Instrument>();
        private readonly object pendingLock = new object();
        private int rehookRequested;
        // [FIX-E] Accounts whose events we are attached to. += is not
        // idempotent, so hooking is tracked rather than repeated.
        private readonly HashSet<Account> hooked = new HashSet<Account>();
        private readonly object hookedLock = new object();
        private bool statusHooked;
        // Broadcasts happen on this thread, never on the NinjaTrader thread
        // that raised the account, position or tick event: a socket write
        // can block for WriteTimeoutMs per client, and before 1.0.4 that
        // happened on NT's own event threads under clientsLock. Events only
        // set the signal; a burst of ticks collapses into one snapshot.
        private Thread senderThread;
        private readonly AutoResetEvent broadcastSignal = new AutoResetEvent(false);
        private volatile bool senderRunning;

        // Instruments we've subscribed to market data for (with open positions)
        private readonly Dictionary<Instrument, double> lastPrice =
            new Dictionary<Instrument, double>();
        // [FIX-S] Root -> NinjaTrader's PointValue, for every root a
        // position has been seen on; sent with each snapshot as "pv".
        private readonly Dictionary<string, double> pointValues = new Dictionary<string, double>();
        private readonly object subsLock = new object();
        // [FIX-L] Serialises subscribe/unsubscribe. Never taken by
        // OnMarketDataUpdate, so it cannot invert with NT's dispatch lock.
        private readonly object subOpLock = new object();

        // ---------- Lifecycle ----------
        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Name = "SocketTraderBridge";
                Description = "Streams live account/position/P&L JSON over TCP for Socket Trader.";
            }
            else if (State == State.Active)
            {
                terminated = false;
                bool listening = StartListener();
                StartSender();              // [FIX-H] even when the bind failed: it retries
                HookAccounts();
                SubscribeExistingPositions();
                heartbeatTimer = new Timer(_ => SafeBroadcast(), null,
                    HeartbeatInterval, HeartbeatInterval);
                StartWatchdog();            // [FIX-W]
                // Say "listening" only when the bind succeeded: after a
                // failed start this line used to follow the failure and
                // read as if the port were open (2026-10-29, port held by
                // NinjaTrader's own ATI).
                NinjaTrader.Code.Output.Process(listening
                    ? $"SocketTraderBridge listening on {bindAddress}:{listenPort}" +
                      (bindAddress.Equals(IPAddress.Loopback)
                          ? " (this machine only; SocketTraderBridge.bind = any opens it to the network)"
                          : " (all interfaces, per SocketTraderBridge.bind)")
                    : $"SocketTraderBridge NOT listening — port {listenPort} is in use " +
                      "(NinjaTrader's AT Interface on the same port?). Change the Live Monitor " +
                      "port in SocketTrader (Setup > 9 > 4) and press F5. Retrying every " +
                      $"{HeartbeatInterval.TotalSeconds:0}s.",
                    PrintTo.OutputTab1);
            }
            else if (State == State.Terminated)
            {
                terminated = true;          // [FIX-L] first: callbacks in flight bail out
                heartbeatTimer?.Dispose();
                StopSender();
                StopWatchdog();             // [FIX-W] lets a reconnect in progress finish
                UnhookAccounts();
                UnsubscribeAllMarketData();
                StopListener();
            }
        }

        // ---------- TCP ----------
        /// <summary>True when the listener is bound and accepting.</summary>
        private bool StartListener()
        {
            try
            {
                LoadToken();
                if (string.IsNullOrEmpty(sharedToken))
                    NinjaTrader.Code.Output.Process(
                        "SocketTraderBridge: no token file yet — connections will be " +
                        "refused until SocketTrader writes one (Setup > 9). " +
                        $"Expected at {TokenPath()}",
                        PrintTo.OutputTab1);
                listenPort = ResolveListenPort();
                bindAddress = ResolveBindAddress();
                var l = new TcpListener(bindAddress, listenPort);
                l.Start();
                listener = l;
                acceptThread = new Thread(AcceptLoop) { IsBackground = true, Name = "STB-Accept" };
                acceptThread.Start();
                return true;
            }
            catch (Exception ex)
            {
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: failed to start listener: {ex.Message}",
                    PrintTo.OutputTab1);
                listener = null;            // [FIX-H] nothing half-started to confuse the retry
                return false;
            }
        }

        private void StartSender()
        {
            if (senderRunning) return;
            senderRunning = true;
            senderThread = new Thread(SenderLoop) { IsBackground = true, Name = "STB-Send" };
            senderThread.Start();
        }

        private void StopSender()
        {
            senderRunning = false;
            try { broadcastSignal.Set(); } catch { }
            try
            {
                if (senderThread != null && senderThread.IsAlive && senderThread != Thread.CurrentThread)
                    senderThread.Join(2000);
            }
            catch { }
        }

        private void SenderLoop()
        {
            while (senderRunning)
            {
                try { broadcastSignal.WaitOne(); } catch { return; }
                if (!senderRunning || terminated) return;
                try { BroadcastNow(); }
                catch (Exception ex)
                {
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge: broadcast error: {ex.Message}", PrintTo.OutputTab1);
                }
            }
        }

        private void StopListener()
        {
            var l = listener;
            listener = null;
            try { l?.Stop(); } catch { }
            lock (clientsLock)
            {
                foreach (var c in clients)
                {
                    try { c.Tcp.Close(); } catch { }
                }
                clients.Clear();
            }
        }

        private void AcceptLoop()
        {
            while (!terminated)
            {
                var l = listener;
                if (l == null) return;
                TcpClient client;
                try { client = l.AcceptTcpClient(); }
                catch (ObjectDisposedException) { return; }
                catch (Exception ex)
                {
                    // [FIX-H] A reset during the handshake (a port scan does
                    // this on Windows) used to end the accept loop for good
                    // while the port stayed bound — every later client then
                    // hung in the backlog. Log it and keep accepting.
                    if (terminated || listener == null) return;
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge: accept error (continuing): {ex.Message}",
                        PrintTo.OutputTab1);
                    Thread.Sleep(200);
                    continue;
                }

                // Hand the client off immediately. Authentication, the
                // initial snapshot build and its write all take real time
                // (up to AuthTimeoutMs + WriteTimeoutMs each), and doing
                // them inline made this single thread the bottleneck: one
                // peer that connects and stays silent would stall every
                // other connection, including the trading client's, until
                // it timed out. A worker per client keeps accept free.
                var c = client;
                try
                {
                    ThreadPool.QueueUserWorkItem(_ => HandleNewClient(c));
                }
                catch (Exception ex)
                {
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge: could not start client worker: {ex.Message}",
                        PrintTo.OutputTab1);
                    try { c.Close(); } catch { }
                }
            }
        }

        /// <summary>
        /// Authenticate one client, send it the first snapshot, register it
        /// for broadcasts and then serve its commands. Runs on a pool
        /// thread — never on the accept thread. Wrapped so an unexpected
        /// throw kills only this connection, not the listener.
        /// </summary>
        private void HandleNewClient(TcpClient client)
        {
            try
            {

                // Configure the socket: disable Nagle so the first-snapshot
                // reaches the client immediately, and cap write time so a
                // half-open peer can't wedge the accept thread on the next
                // broadcast.
                try { client.NoDelay = true; } catch { }
                try { client.SendTimeout = WriteTimeoutMs; } catch { }
                try { client.ReceiveTimeout = WriteTimeoutMs; } catch { }

                // AUTHENTICATE BEFORE ANYTHING IS SENT. The snapshot carries
                // account balances and open positions, so it must not go out
                // to an unverified peer — the client speaks first here.
                //
                // Started before the token file existed (fresh machine: the
                // AddOn is compiled first, SocketTrader writes the token when
                // the live monitor is enabled)? Look again now, rate-limited
                // like a mismatch — otherwise every connection is refused
                // until the next compile or NinjaTrader restart.
                if (string.IsNullOrEmpty(sharedToken))
                    RefreshTokenIfStale();
                if (string.IsNullOrEmpty(sharedToken))
                {
                    NinjaTrader.Code.Output.Process(
                        "SocketTraderBridge: refusing connection — no token file. " +
                        "Enable the live monitor in SocketTrader (Setup > 9) to create it.",
                        PrintTo.OutputTab1);
                    try { client.Close(); } catch { }
                    return;
                }
                string peer = PeerAddress(client);
                if (AuthBackedOff(peer))
                {
                    try { client.Close(); } catch { }   // refused on sight, nothing logged
                    return;
                }
                var hello = ReadLineWithTimeout(client, AuthTimeoutMs);
                var offered = ExtractJsonString(hello ?? "", "auth");
                if (!TokensMatch(offered, sharedToken))
                {
                    RefreshTokenIfStale();   // secret may have been rotated
                }
                if (!TokensMatch(offered, sharedToken))
                {
                    if (NoteAuthFailure(peer))
                        NinjaTrader.Code.Output.Process(
                            $"SocketTraderBridge: rejected unauthenticated client {peer} " +
                            $"(further attempts from it are refused quietly for {AuthBackoff.TotalSeconds:0}s " +
                            $"after {AuthFailuresBeforeBackoff} failures)",
                            PrintTo.OutputTab1);
                    try { client.Close(); } catch { }
                    return;
                }

                if (terminated) { try { client.Close(); } catch { } return; }

                // [FIX-B] Register first, then ask the sender for a snapshot:
                // the new client's first line is built AFTER it is in the
                // list, on the one thread that writes snapshots, so a fill
                // that lands now is in that line or in a later one — never
                // in a gap between "snapshot built" and "client registered".
                var conn = new ClientConn(client);
                lock (clientsLock) { clients.Add(conn); }
                SafeBroadcast();

                // Per-client reader thread: listens for newline-delimited
                // JSON commands from the client and dispatches them.
                // Commands let SocketTrader flatten positions via NT's
                // own account.Flatten(...) API, bypassing the file-based
                // ATI and its contract-name-format fragility.
                var readerThread = new Thread(() => ClientReadLoop(conn))
                {
                    IsBackground = true,
                    Name = "STB-ClientRead"
                };
                readerThread.Start();
            }
            catch (Exception ex)
            {
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: client handler error: {ex.Message}",
                    PrintTo.OutputTab1);
                try { client.Close(); } catch { }
            }
        }

        private void ClientReadLoop(ClientConn conn)
        {
            var client = conn.Tcp;
            try
            {
                // Commands are expected to be infrequent; a larger read
                // timeout here lets the client connection stay open while
                // SafeBroadcast continues pushing data from the writer side.
                client.ReceiveTimeout = 0;  // block indefinitely on read
                var stream = client.GetStream();
                string line;
                while ((line = ReadCommandLine(stream)) != null)
                {
                    if (terminated) break;
                    if (line.Length == 0) continue;
                    // [FIX-O] A failing command must never end the reader
                    // loop — that left the client registered but deaf.
                    try { HandleCommand(line, conn); }
                    catch (Exception ex)
                    {
                        SendAck(conn, false, ex.Message);
                        NinjaTrader.Code.Output.Process(
                            $"SocketTraderBridge: command error: {ex.Message}",
                            PrintTo.OutputTab1);
                    }
                }
                // null: the peer closed, or sent more than MaxCommandLineBytes
                // without a newline — either way this connection is done.
            }
            catch (Exception)
            {
                // connection dropped
            }
            RemoveClient(conn);   // [FIX-O] evict now, not at the next failed write
        }

        private void RemoveClient(ClientConn conn)
        {
            lock (clientsLock) { clients.Remove(conn); }
            try { conn.Tcp.Close(); } catch { }
        }

        private void HandleCommand(string jsonLine, ClientConn conn)
        {
            // Tiny JSON parser — we only accept three shapes today:
            //   {"cmd":"flatten","account":"<name>"}
            //   {"cmd":"close_position","account":"<name>","instrument":"<inst>"}
            //   {"cmd":"front_months","roots":"ES,NQ,SIL,..."}
            // Using a string-contains approach keeps this dependency-free
            // and safe when the rest of NT is running on .NET Framework 4.x
            // without Newtonsoft or System.Text.Json guaranteed available.
            string cmd = ExtractJsonString(jsonLine, "cmd");
            if (cmd == "front_months")
            {
                // Account-independent: resolve each requested root against
                // NT's instrument DB and reply with the contract NT itself
                // considers current under its rollover schedule.
                SendFrontMonths(conn, ExtractJsonString(jsonLine, "roots"));
                return;
            }
            string accountName = ExtractJsonString(jsonLine, "account");
            if (string.IsNullOrEmpty(cmd) || string.IsNullOrEmpty(accountName))
            {
                SendAck(conn, false, "missing cmd or account");
                return;
            }
            Account target = null;
            lock (Account.All)
            {
                foreach (var a in Account.All)
                {
                    if (a.Name == accountName) { target = a; break; }
                }
            }
            if (target == null)
            {
                SendAck(conn, false, "account not found: " + accountName);
                return;
            }
            try
            {
                if (cmd == "flatten")
                {
                    // Both acks mean "flatten submitted", not "flat":
                    // Account.Flatten is asynchronous; the client confirms
                    // against the position book.
                    int n = FlattenAccount(target);
                    SendAck(conn, true, n > 0 ? $"flatten submitted for {n} position(s) on {accountName}"
                                              : $"nothing to flatten on {accountName}");
                }
                else if (cmd == "close_position")
                {
                    string inst = (ExtractJsonString(jsonLine, "instrument") ?? "").Trim();
                    if (string.IsNullOrEmpty(inst))
                    {
                        SendAck(conn, false, "close_position missing instrument");
                        return;
                    }
                    string closed;
                    ClosePositionOnInstrument(target, inst, out closed);
                    // [FIX-D] An honest ack: "closed X" or "nothing matched".
                    if (closed != null)
                        SendAck(conn, true, "close submitted for " + closed + " on " + accountName);
                    else
                        SendAck(conn, false, "no open position matching " + inst + " on " + accountName);
                }
                else
                {
                    SendAck(conn, false, "unknown cmd: " + cmd);
                }
            }
            catch (Exception ex)
            {
                SendAck(conn, false, ex.Message);
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: command '{cmd}' error: {ex.Message}",
                    PrintTo.OutputTab1);
            }
        }

        /// <summary>Submits a flatten for every open position; returns how many.</summary>
        private int FlattenAccount(Account acct)
        {
            // Build the set of open-position instruments, then let NT flatten
            // each one via its own account.Flatten() API — handles ATM stop
            // cancellation and market-order exit in one call, no contract-name
            // format fragility, no file-based race.
            var toFlatten = new List<Instrument>();
            lock (acct.Positions)   // [FIX-A]
            {
                foreach (var pos in acct.Positions)
                {
                    if (pos == null || pos.Instrument == null) continue;
                    if (pos.MarketPosition == MarketPosition.Flat) continue;
                    toFlatten.Add(pos.Instrument);
                }
            }
            if (toFlatten.Count == 0) return 0;
            acct.Flatten(toFlatten.ToArray());
            NinjaTrader.Code.Output.Process(
                $"SocketTraderBridge: flattened {toFlatten.Count} position(s) on {acct.Name}",
                PrintTo.OutputTab1);
            return toFlatten.Count;
        }

        /// <summary>
        /// Closes the one open position whose contract IS the requested one:
        /// exact match on the contract ("NQ 12-26", NT's FullName — or the
        /// same contract in NinjaTrader's other spelling, "NQ DEC26", which
        /// the ATI dump uses [FIX-D]) or the product ("NQ",
        /// MasterInstrument.Name), case-insensitive. Nothing is matched by
        /// substring: "MES 12-26" is not "ES 12-26". `closed` is the FullName
        /// closed, or null when nothing matched.
        /// </summary>
        private void ClosePositionOnInstrument(Account acct, string instName, out string closed)
        {
            closed = null;
            Position hit = null;
            lock (acct.Positions)   // [FIX-A]
            {
                foreach (var pos in acct.Positions)
                {
                    if (pos == null || pos.Instrument == null) continue;
                    if (pos.MarketPosition == MarketPosition.Flat) continue;
                    var full = (pos.Instrument.FullName ?? "").Trim();
                    var master = pos.Instrument.MasterInstrument != null
                        ? (pos.Instrument.MasterInstrument.Name ?? "").Trim()
                        : "";
                    if ((full.Length > 0 && (full.Equals(instName, StringComparison.OrdinalIgnoreCase)
                                             || SameContract(full, instName)))
                        || (master.Length > 0 && master.Equals(instName, StringComparison.OrdinalIgnoreCase)))
                    {
                        hit = pos;
                        break;
                    }
                }
            }
            if (hit == null) return;
            acct.Flatten(new[] { hit.Instrument });
            NinjaTrader.Code.Output.Process(
                $"SocketTraderBridge: closed {hit.Instrument.FullName} on {acct.Name}",
                PrintTo.OutputTab1);
            closed = hit.Instrument.FullName;
        }

        private void SendFrontMonths(ClientConn conn, string rootsCsv)
        {
            // Reply: {"ack":true,"msg":"front_months","months":{"SI":"12-26",...}}
            // Instrument.GetInstrument on a bare root ("SI") resolves the
            // contract NT's rollover schedule makes current, and FullName
            // already carries it in the OIF "ROOT MM-YY" form the client
            // wants — no date math on this side. Unknown roots are simply
            // omitted so the client's calendar fallback covers them.
            var sb = new StringBuilder();
            sb.Append("{\"ack\":true,\"msg\":\"front_months\",\"months\":{");
            bool first = true;
            if (!string.IsNullOrEmpty(rootsCsv))
            {
                var seen = new HashSet<string>();
                foreach (var raw in rootsCsv.Split(','))
                {
                    if (seen.Count >= 64) break;   // bound a hostile request
                    var root = raw.Trim().ToUpperInvariant();
                    if (root.Length == 0 || root.Length > 6 || !seen.Add(root))
                        continue;
                    string tail = null;
                    try
                    {
                        var inst = Instrument.GetInstrument(root);
                        var full = inst != null ? inst.FullName : null;   // "SI 12-26"
                        if (full != null
                            && full.StartsWith(root + " ", StringComparison.OrdinalIgnoreCase))
                            tail = full.Substring(root.Length + 1).Trim();
                    }
                    catch { /* not in the instrument DB — skip */ }
                    if (string.IsNullOrEmpty(tail)) continue;
                    if (!first) sb.Append(",");
                    first = false;
                    sb.Append(JsonString(root)).Append(":").Append(JsonString(tail));
                }
            }
            sb.Append("}}\n");
            WriteToClient(conn, sb.ToString());
        }

        private void SendAck(ClientConn conn, bool ok, string message)
        {
            var sb = new StringBuilder();
            sb.Append("{\"ack\":");
            sb.Append(ok ? "true" : "false");
            sb.Append(",\"msg\":").Append(JsonString(message));
            sb.Append("}\n");
            WriteToClient(conn, sb.ToString());
        }

        /// <summary>[FIX-I] The only place bytes go to a client socket.</summary>
        private static bool WriteToClient(ClientConn conn, string text)
        {
            try
            {
                var bytes = Encoding.UTF8.GetBytes(text);
                lock (conn.WriteLock)
                {
                    var stream = conn.Tcp.GetStream();
                    stream.WriteTimeout = WriteTimeoutMs;
                    stream.Write(bytes, 0, bytes.Length);
                }
                return true;
            }
            catch { return false; }   // the caller evicts on false
        }

        private static readonly string[] MonthCodes =
            { "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC" };

        /// <summary>[FIX-D] Same contract in either of NinjaTrader's spellings?</summary>
        private static bool SameContract(string a, string b)
        {
            var na = NormalizeContract(a);
            return na.Length > 0 && na == NormalizeContract(b);
        }

        /// <summary>
        /// "NQ 12-26", "NQ DEC26", "nq dec-26", "NQ 12-2026" → "NQ 12-26".
        /// Anything it cannot parse comes back trimmed and upper-cased, so
        /// an exotic name still compares exactly against itself.
        /// </summary>
        internal static string NormalizeContract(string s)
        {
            if (s == null) return "";
            s = s.Trim().ToUpperInvariant();
            int sp = s.IndexOf(' ');
            if (sp <= 0) return s;
            string root = s.Substring(0, sp).Trim();
            string tail = s.Substring(sp + 1).Trim().Replace("-", "").Replace(" ", "");
            int month = 0;
            string yy = null;
            if (tail.Length >= 5 && tail.Length <= 7)
            {
                int idx = Array.IndexOf(MonthCodes, tail.Substring(0, 3));   // MMMYY / MMMYYYY
                if (idx >= 0) { month = idx + 1; yy = tail.Substring(3); }
            }
            if (month == 0 && tail.Length >= 4 && tail.Length <= 6)
            {
                int m;                                                        // MMYY / MMYYYY
                if (int.TryParse(tail.Substring(0, 2), NumberStyles.None, CultureInfo.InvariantCulture, out m)
                    && m >= 1 && m <= 12) { month = m; yy = tail.Substring(2); }
            }
            if (month == 0 || yy == null) return s;
            if (yy.Length == 4) yy = yy.Substring(2);
            int y;
            if (yy.Length != 2 || !int.TryParse(yy, NumberStyles.None, CultureInfo.InvariantCulture, out y))
                return s;
            return root + " " + month.ToString("00", CultureInfo.InvariantCulture) + "-" + yy;
        }

        private static string ExtractJsonString(string json, string key)
        {
            // Locate "<key>":"<value>" and unescape \\ and \" inside the value.
            // Deliberately primitive — avoids a JSON dep and is sufficient for
            // the fixed-shape command messages this AddOn accepts.
            var needle = "\"" + key + "\"";
            int k = json.IndexOf(needle, StringComparison.Ordinal);
            if (k < 0) return null;
            int colon = json.IndexOf(':', k + needle.Length);
            if (colon < 0) return null;
            int i = colon + 1;
            while (i < json.Length && char.IsWhiteSpace(json[i])) i++;
            if (i >= json.Length || json[i] != '"') return null;
            i++;
            var val = new StringBuilder();
            while (i < json.Length)
            {
                char c = json[i];
                if (c == '\\' && i + 1 < json.Length)
                {
                    char n = json[i + 1];
                    if (n == '"' || n == '\\' || n == '/') { val.Append(n); i += 2; continue; }
                    if (n == 'n') { val.Append('\n'); i += 2; continue; }
                    if (n == 't') { val.Append('\t'); i += 2; continue; }
                    if (n == 'r') { val.Append('\r'); i += 2; continue; }
                    if (n == 'b') { val.Append('\b'); i += 2; continue; }
                    if (n == 'f') { val.Append('\f'); i += 2; continue; }
                    // [FIX-M] \uXXXX — Python's json.dumps escapes every
                    // non-ASCII character this way by default, so an account
                    // name with an accent never matched before.
                    if (n == 'u' && i + 5 < json.Length)
                    {
                        int code;
                        if (int.TryParse(json.Substring(i + 2, 4), NumberStyles.HexNumber,
                                         CultureInfo.InvariantCulture, out code))
                        {
                            val.Append((char)code); i += 6; continue;
                        }
                    }
                }
                if (c == '"') return val.ToString();
                val.Append(c);
                i++;
            }
            return null;
        }

        /// <summary>Ask the sender thread for a broadcast. Cheap; safe on any thread.</summary>
        private void SafeBroadcast()
        {
            if (!senderRunning || terminated) return;
            try { broadcastSignal.Set(); } catch { }
        }

        /// <summary>Build one snapshot and write it to every client (sender thread only).</summary>
        private void BroadcastNow()
        {
            RunDeferredWork();
            if (listener == null && !terminated)
            {
                // [FIX-H] The bind failed at start-up (port held by NT's own
                // ATI, say): try again on every heartbeat until it takes.
                if (StartListener())
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge listening on {bindAddress}:{listenPort} (retry succeeded)",
                        PrintTo.OutputTab1);
            }
            ClientConn[] targets;
            lock (clientsLock) { targets = clients.ToArray(); }
            if (targets.Length == 0) return;          // nobody listening: no build
            string json;
            try { json = BuildSnapshotJson(); }
            catch (Exception ex)
            {
                // [FIX-A] A snapshot that could not be read is NOT sent. The
                // next event or heartbeat (≤5 s) produces a complete one; a
                // client that wants to act on the book waits for a line it
                // can trust.
                NinjaTrader.Code.Output.Process(
                    $"SocketTraderBridge: snapshot skipped: {ex.Message}", PrintTo.OutputTab1);
                return;
            }
            var line = json + "\n";
            foreach (var c in targets)
            {
                if (!WriteToClient(c, line)) RemoveClient(c);
            }
        }

        /// <summary>Deferred housekeeping, run on the sender thread only.</summary>
        private void RunDeferredWork()
        {
            if (Interlocked.Exchange(ref rehookRequested, 0) == 1)
            {
                try { HookAccounts(); }
                catch (Exception ex)
                {
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge: hook error: {ex.Message}", PrintTo.OutputTab1);
                }
            }
            Instrument[] wanted = null;
            Instrument[] maybeFree = null;
            lock (pendingLock)
            {
                if (pendingSubscribe.Count > 0)
                {
                    wanted = new Instrument[pendingSubscribe.Count];
                    pendingSubscribe.CopyTo(wanted);
                    pendingSubscribe.Clear();
                }
                if (pendingRelease.Count > 0)
                {
                    maybeFree = new Instrument[pendingRelease.Count];
                    pendingRelease.CopyTo(maybeFree);
                    pendingRelease.Clear();
                }
            }
            // [FIX-R] Subscribes first, then releases: an instrument that
            // opened and closed between two broadcasts ends up in both sets,
            // and the release decides on the live book (AnyOpenPositionOn).
            if (wanted != null)
            {
                foreach (var inst in wanted)
                {
                    try { EnsureMarketDataSubscription(inst); }
                    catch (Exception ex)
                    {
                        NinjaTrader.Code.Output.Process(
                            $"SocketTraderBridge: subscribe error: {ex.Message}", PrintTo.OutputTab1);
                    }
                }
            }
            if (maybeFree == null) return;
            foreach (var inst in maybeFree)
            {
                try { ReleaseMarketDataIfUnused(inst); }
                catch (Exception ex)
                {
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge: release error: {ex.Message}", PrintTo.OutputTab1);
                }
            }
        }

        // ---------- Account / position hooks ----------
        // [FIX-E] Attach to every account not yet hooked. Runs at start-up
        // and (via the sender thread) on every AccountStatusUpdate, so
        // accounts created by a connection that came up later are picked up.
        private void HookAccounts()
        {
            var fresh = new List<Account>();
            lock (Account.All)
            {
                foreach (var acct in Account.All)
                {
                    if (acct == null) continue;
                    lock (hookedLock)
                    {
                        if (!hooked.Add(acct)) continue;
                    }
                    acct.AccountItemUpdate += OnAccountItemUpdate;
                    acct.PositionUpdate += OnPositionUpdate;
                    fresh.Add(acct);
                }
            }
            foreach (var acct in fresh)
            {
                try { SubscribeAccountPositions(acct); } catch { }
            }
            // Watch for accounts added/removed after startup (attached once).
            lock (hookedLock)
            {
                if (!statusHooked)
                {
                    Account.AccountStatusUpdate += OnAccountStatusUpdate;
                    statusHooked = true;
                }
            }
        }

        private void UnhookAccounts()
        {
            lock (hookedLock)
            {
                if (statusHooked)
                {
                    try { Account.AccountStatusUpdate -= OnAccountStatusUpdate; } catch { }
                    statusHooked = false;
                }
                foreach (var acct in hooked)
                {
                    try
                    {
                        acct.AccountItemUpdate -= OnAccountItemUpdate;
                        acct.PositionUpdate -= OnPositionUpdate;
                    }
                    catch { }
                }
                hooked.Clear();
            }
        }

        private void OnAccountItemUpdate(object sender, AccountItemEventArgs e)
        {
            if (terminated) return;
            // Fires on CashValue / RealizedPnL / BuyingPower changes.
            SafeBroadcast();
        }

        private void OnPositionUpdate(object sender, PositionEventArgs e)
        {
            if (terminated) return;
            // Fires on any position change — open, size change, close.
            // [FIX-P] A removal is a close even if the Position object still
            // reads non-flat at this instant. [FIX-C] Whether anyone else
            // still holds the instrument is decided on the sender thread —
            // never take account locks inside NT's callback.
            // [FIX-R] Neither branch calls into NinjaTrader: the callback
            // only records the instrument and wakes the sender thread,
            // which subscribes or releases outside NT's locks.
            bool closed = e.Operation == Operation.Remove
                || (e.Position != null && e.Position.MarketPosition == MarketPosition.Flat);
            var inst = e.Position != null ? e.Position.Instrument : null;
            if (inst != null)
            {
                lock (pendingLock)
                {
                    if (closed) pendingRelease.Add(inst);
                    else pendingSubscribe.Add(inst);
                }
            }
            SafeBroadcast();
        }

        private void OnAccountStatusUpdate(object sender, AccountStatusEventArgs e)
        {
            if (terminated) return;
            // [FIX-E] A connection coming up creates accounts after start-up:
            // have the sender hook whatever is new, then rebroadcast (the
            // status itself changed too).
            Interlocked.Exchange(ref rehookRequested, 1);
            SafeBroadcast();
        }

        // ---------- Market data ----------
        private void SubscribeExistingPositions()
        {
            Account[] all;
            lock (Account.All)
            {
                all = new Account[Account.All.Count];
                Account.All.CopyTo(all, 0);
            }
            foreach (var acct in all)
            {
                try { SubscribeAccountPositions(acct); } catch { }
            }
        }

        private void SubscribeAccountPositions(Account acct)
        {
            if (acct == null) return;
            Position[] snapshot;
            lock (acct.Positions)   // [FIX-A]
            {
                snapshot = new Position[acct.Positions.Count];
                acct.Positions.CopyTo(snapshot, 0);
            }
            foreach (var pos in snapshot)
            {
                if (pos != null && pos.MarketPosition != MarketPosition.Flat)
                    EnsureMarketDataSubscription(pos);
            }
        }

        private void EnsureMarketDataSubscription(Position pos)
        {
            if (pos == null || pos.Instrument == null || terminated) return;
            var inst = pos.Instrument;

            if (pos.MarketPosition == MarketPosition.Flat)
            {
                lock (pendingLock) { pendingRelease.Add(inst); }
                SafeBroadcast();
                return;
            }
            EnsureMarketDataSubscription(inst);
        }

        /// <summary>
        /// Subscribe to the instrument's ticks. [FIX-R] Sender thread (and
        /// the start-up scan) only — never a NinjaTrader callback: the +=
        /// re-enters NT's connection and market-data locks.
        /// </summary>
        private void EnsureMarketDataSubscription(Instrument inst)
        {
            if (inst == null || terminated) return;

            lock (subOpLock)   // [FIX-L]
            {
                lock (subsLock)
                {
                    if (lastPrice.ContainsKey(inst)) return;
                    lastPrice[inst] = 0;
                }
                try
                {
                    inst.MarketData.Update += OnMarketDataUpdate;
                }
                catch (Exception ex)
                {
                    lock (subsLock) { lastPrice.Remove(inst); }
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge: market data subscribe failed for " +
                        $"{inst.FullName}: {ex.Message}", PrintTo.OutputTab1);
                    return;
                }
                // [FIX-J] Seed from the last trade NT already knows, so the
                // position does not read as zero exposure until the next
                // tick (minutes, overnight in a micro).
                try
                {
                    var last = inst.MarketData != null ? inst.MarketData.Last : null;
                    if (last != null && last.Price > 0)
                        lock (subsLock) { if (lastPrice.ContainsKey(inst)) lastPrice[inst] = last.Price; }
                }
                catch { }
            }
        }

        /// <summary>
        /// [FIX-C] Drop the subscription only when no account — not just the
        /// one that closed — still holds the instrument. Sender thread only.
        /// </summary>
        private void ReleaseMarketDataIfUnused(Instrument inst)
        {
            if (inst == null) return;
            if (AnyOpenPositionOn(inst)) return;
            UnsubscribeMarketData(inst);
        }

        private static bool AnyOpenPositionOn(Instrument inst)
        {
            Account[] all;
            lock (Account.All)
            {
                all = new Account[Account.All.Count];
                Account.All.CopyTo(all, 0);
            }
            foreach (var a in all)
            {
                if (a == null) continue;
                lock (a.Positions)   // [FIX-A]
                {
                    foreach (var p in a.Positions)
                    {
                        if (p != null && p.Instrument == inst && p.MarketPosition != MarketPosition.Flat)
                            return true;
                    }
                }
            }
            return false;
        }

        private void UnsubscribeMarketData(Instrument inst)
        {
            if (inst == null) return;
            lock (subOpLock)   // [FIX-L]
            {
                lock (subsLock)
                {
                    if (!lastPrice.ContainsKey(inst)) return;
                    lastPrice.Remove(inst);
                }
                try { inst.MarketData.Update -= OnMarketDataUpdate; } catch { }
            }
        }

        private void UnsubscribeAllMarketData()
        {
            lock (subOpLock)
            {
                Instrument[] all;
                lock (subsLock)
                {
                    all = new Instrument[lastPrice.Count];
                    lastPrice.Keys.CopyTo(all, 0);
                    lastPrice.Clear();
                }
                foreach (var inst in all)
                {
                    try { inst.MarketData.Update -= OnMarketDataUpdate; } catch { }
                }
            }
        }

        private void OnMarketDataUpdate(object sender, MarketDataEventArgs e)
        {
            if (terminated) return;
            if (e.MarketDataType != MarketDataType.Last) return;
            var inst = e.Instrument;
            if (inst == null) return;

            lock (subsLock)
            {
                if (!lastPrice.ContainsKey(inst)) return;
                lastPrice[inst] = e.Price;
            }
            SafeBroadcast();
        }

        // ---------- Feed watchdog [FIX-W] ----------
        private Thread watchdogThread;
        private volatile bool watchdogRunning;
        private readonly AutoResetEvent watchdogWake = new AutoResetEvent(false);
        // Canary instruments: changed only under subOpLock [FIX-L], read by
        // the watchdog thread.
        private readonly List<Instrument> canaries = new List<Instrument>();
        private volatile int canaryCount;
        private volatile Instrument alarmInstrument;
        // DateTime.UtcNow.Ticks of the last canary quote or trade. Written on
        // NinjaTrader's market-data thread by one Interlocked store, which is
        // all OnCanaryUpdate does.
        private long canaryLastTickUtc;
        // DateTime.UtcNow.Ticks when the current canary set was subscribed. A
        // canary counts as proven (able to trade at all) only once a tick
        // arrives after this.
        private long canarySubscribedUtc;
        // Published in every snapshot as "feed" (read on the sender thread).
        private volatile string feedState = "starting";
        private volatile string feedDetail = "";
        private volatile string canaryName = "";
        private volatile int feedReconnects;

        private void StartWatchdog()
        {
            if (!WatchdogEnabled || watchdogRunning) return;
            watchdogRunning = true;
            watchdogThread = new Thread(WatchdogLoop) { IsBackground = true, Name = "STB-Watchdog" };
            watchdogThread.Start();
        }

        private void StopWatchdog()
        {
            watchdogRunning = false;
            try { watchdogWake.Set(); } catch { }
            try
            {
                // A reconnect in progress is left to finish: stopping between
                // its Disconnect and Connect would leave the connection down.
                if (watchdogThread != null && watchdogThread.IsAlive && watchdogThread != Thread.CurrentThread)
                    watchdogThread.Join(3000);
            }
            catch { }
            UnsubscribeCanaries();
        }

        private static void WdLog(string msg)
        {
            NinjaTrader.Code.Output.Process("SocketTraderBridge watchdog: " + msg, PrintTo.OutputTab1);
        }

        // Errors that could repeat every poll are printed once per 10 minutes.
        private readonly Dictionary<string, DateTime> wdLogMuted = new Dictionary<string, DateTime>();   // watchdog thread only
        private void WdLogLimited(string key, string msg)
        {
            DateTime last;
            var now = DateTime.UtcNow;
            if (wdLogMuted.TryGetValue(key, out last) && now - last < TimeSpan.FromMinutes(10)) return;
            wdLogMuted[key] = now;
            WdLog(msg + " (repeats muted for 10 min)");
        }

        private void WatchdogLoop()
        {
            TraceTail tail = null;
            try { tail = new TraceTail(Path.Combine(NinjaTrader.Core.Globals.UserDataDir, "trace")); }
            catch (Exception ex) { WdLog("trace folder unavailable (" + ex.Message + "), price check only"); }
            var detector = new TraceDeadChannelDetector(TraceDeadAfter);
            var brain = new FeedWatchdogBrain(DateTime.UtcNow, CanaryStaleAfter, ReconnectGrace,
                                              MaxReconnectsPerEpisode, AutoReconnect);
            DateTime lastResolve = DateTime.MinValue;
            bool wasConnected = false, announced = false;

            while (watchdogRunning && !terminated)
            {
                try
                {
                    var nowUtc = DateTime.UtcNow;

                    // Canary front month: every 30 s until it resolves, then
                    // every 30 min so a rollover is followed.
                    if (nowUtc - lastResolve > (canaryCount == 0 ? TimeSpan.FromSeconds(30) : TimeSpan.FromMinutes(30)))
                    {
                        lastResolve = nowUtc;
                        ResolveCanaries();
                    }

                    // The whole unread part of the trace is consumed before the
                    // clock is advanced, so an error whose handling sits later
                    // in the same read can never be judged dead.
                    if (tail != null)
                    {
                        try { tail.Pump(detector.Observe); }
                        catch (Exception ex) { WdLogLimited("trace", "trace read error (continuing): " + ex.Message); }
                    }
                    var newlyDead = detector.Advance(DateTime.Now);   // the trace is stamped in local time
                    if (newlyDead != null)
                        foreach (var n in newlyDead)
                            WdLog("trace: '" + n + "' logged a Tradovate websocket error at " +
                                  detector.Dead[n].ToString("HH:mm:ss", CultureInfo.InvariantCulture) +
                                  " and has not reconnected since");

                    var conns = CandidateConnections();
                    var infos = new List<FeedWatchdogBrain.ConnInfo>(conns.Count);
                    bool anyConnected = false;
                    foreach (var c in conns)
                    {
                        bool up = false;
                        string name = "";
                        try { up = c.Status == ConnectionStatus.Connected; name = c.Options.Name ?? ""; } catch { }
                        if (up) anyConnected = true;
                        infos.Add(new FeedWatchdogBrain.ConnInfo(name, up));
                    }
                    // A connection just came up: make sure the canary is
                    // subscribed through it (start-up order is not guaranteed).
                    if (anyConnected && !wasConnected) ResubscribeCanaries();
                    wasConnected = anyConnected;

                    if (!announced)
                    {
                        announced = true;
                        var names = new List<string>();
                        foreach (var i in infos) names.Add(i.Name + (i.Connected ? "" : " (not connected)"));
                        WdLog("on. Canary " + (canaryName.Length > 0 ? canaryName : CanaryRoots) +
                              " (stale after " + (int)CanaryStaleAfter.TotalSeconds + "s), trace check " +
                              (tail != null ? "on" : "off") + ", auto-reconnect " +
                              (AutoReconnect ? "ON (max " + MaxReconnectsPerEpisode + " per episode)" : "OFF") +
                              " for: " + (names.Count > 0 ? string.Join(", ", names.ToArray()) : "no Tradovate connection yet"));
                    }

                    var dead = new Dictionary<string, string>();
                    foreach (var kv in detector.Dead)
                        dead[kv.Key] = "'" + kv.Key + "' logged a Tradovate websocket error at " +
                                       kv.Value.ToString("HH:mm:ss", CultureInfo.InvariantCulture) +
                                       " and never reconnected, but NinjaTrader still shows it Connected";

                    long lt = Interlocked.Read(ref canaryLastTickUtc);
                    var lastTick = lt > 0 ? new DateTime(lt, DateTimeKind.Utc) : DateTime.MinValue;
                    bool canaryProven = lt > 0 && lt > Interlocked.Read(ref canarySubscribedUtc);
                    var decision = brain.Step(nowUtc, GlobexLikelyOpen(nowUtc), infos, lastTick, canaryCount,
                                              canaryProven, canaryName, dead);

                    // A dead channel on a connection that is no longer
                    // Connected is NinjaTrader's own reconnect to handle now.
                    foreach (var name in dead.Keys)
                    {
                        var ci = FeedWatchdogBrain.Find(infos, name);
                        if (ci == null || !ci.Connected) detector.Forget(name);
                    }

                    SetFeed(decision.State, decision.Detail, brain.Attempts);
                    foreach (var a in decision.Alarms) Alarm(a.Key, a.Value);

                    if (decision.Reconnect.Count > 0)
                    {
                        ReconnectByName(decision.Reconnect, conns);
                        foreach (var name in decision.Reconnect) detector.Forget(name);
                        ResubscribeCanaries();
                        brain.NoteReconnectFinished(DateTime.UtcNow);
                    }
                }
                catch (Exception ex)
                {
                    WdLogLimited("loop", "error (continuing): " + ex.Message);
                }
                try { watchdogWake.WaitOne(WatchdogPoll); } catch { return; }
            }
        }

        /// <summary>Connections the watchdog watches and may reconnect.</summary>
        private static List<Connection> CandidateConnections()
        {
            var list = new List<Connection>();
            lock (NinjaTrader.Cbi.Connection.Connections)
            {
                foreach (Connection c in NinjaTrader.Cbi.Connection.Connections)
                {
                    if (c == null) continue;
                    ConnectOptions o = null;
                    try { o = c.Options; } catch { }
                    if (o == null) continue;
                    string name = o.Name ?? "";
                    if (ReconnectOnly.Length > 0)
                    {
                        if (Array.IndexOf(ReconnectOnly, name) < 0) continue;
                    }
                    else if (o.GetType().Name.IndexOf("Tradovate", StringComparison.OrdinalIgnoreCase) < 0)
                    {
                        continue;
                    }
                    list.Add(c);
                }
            }
            return list;
        }

        private static bool IsStillUp(string name)
        {
            lock (NinjaTrader.Cbi.Connection.Connections)
            {
                foreach (Connection c in NinjaTrader.Cbi.Connection.Connections)
                {
                    try
                    {
                        if (c != null && c.Options != null && c.Options.Name == name
                            && c.Status != ConnectionStatus.Disconnected)
                            return true;
                    }
                    catch { }
                }
            }
            return false;
        }

        /// <summary>The configured options by name, looked up as NinjaTrader's own Connect() example does.</summary>
        private static ConnectOptions FindConnectOptions(string name)
        {
            try
            {
                lock (NinjaTrader.Core.Globals.ConnectOptions)
                {
                    foreach (ConnectOptions o in NinjaTrader.Core.Globals.ConnectOptions)
                        if (o != null && o.Name == name) return o;
                }
            }
            catch { }
            return null;
        }

        /// <summary>
        /// Disconnect, wait until it is down, connect again: the manual fix.
        /// Runs on the watchdog thread with none of this add-on's locks held.
        /// </summary>
        private void ReconnectByName(List<string> names, List<Connection> conns)
        {
            foreach (var name in names)
            {
                Connection target = null;
                foreach (var c in conns)
                {
                    try { if (c.Options != null && c.Options.Name == name) { target = c; break; } } catch { }
                }
                ConnectOptions options = null;
                try { options = target != null ? target.Options : null; } catch { }
                if (target == null || options == null) continue;

                WdLog("disconnecting '" + name + "'");
                try { target.Disconnect(); }
                catch (Exception ex) { WdLog("disconnect of '" + name + "' threw: " + ex.Message); }

                var until = DateTime.UtcNow.AddSeconds(20);
                while (DateTime.UtcNow < until && IsStillUp(name)) Thread.Sleep(250);
                Thread.Sleep(1000);

                var configured = FindConnectOptions(name) ?? options;
                try
                {
                    var fresh = NinjaTrader.Cbi.Connection.Connect(configured);
                    string st = "unknown";
                    try { st = fresh != null ? fresh.Status.ToString() : "no connection returned"; } catch { }
                    WdLog("reconnect of '" + name + "' requested, status now " + st);
                }
                catch (Exception ex)
                {
                    Alarm("reconnect-failed", "could not reconnect '" + name + "': " + ex.Message +
                                              ". Connect it manually in Control Center.");
                }
            }
        }

        // ----- canary subscription (sender rules apply: our thread, never an NT callback [FIX-R]) -----
        private void ResolveCanaries()
        {
            var want = new List<Instrument>();
            var etToday = EasternNow(DateTime.UtcNow).Date;
            foreach (var raw in CanaryRoots.Split(','))
            {
                var entry = raw.Trim().ToUpperInvariant();
                if (entry.Length == 0) continue;
                // "NQ" -> "NQ 12-26". A bare root is never subscribed: in
                // NinjaTrader it is not a tradable contract.
                string contract = entry.IndexOf(' ') > 0 ? entry : FrontQuarterly(entry, etToday);
                Instrument inst = null;
                if (contract != null)
                {
                    try { inst = Instrument.GetInstrument(contract); } catch { }
                }
                if (inst == null || inst.FullName == null || inst.FullName.IndexOf(' ') <= 0)
                {
                    WdLogLimited("canary-" + entry, "canary '" + entry + "' resolved to no contract" +
                                 (contract != null ? " ('" + contract + "' not found)" : "") + "; price check waits");
                    continue;
                }
                if (!want.Contains(inst)) want.Add(inst);
            }
            if (want.Count == 0) return;
            string now = null;
            lock (subOpLock)   // [FIX-L]
            {
                if (terminated) return;
                bool same = want.Count == canaries.Count;
                if (same)
                    foreach (var i in want)
                        if (!canaries.Contains(i)) { same = false; break; }
                if (same) return;
                foreach (var old in canaries)
                {
                    try { old.MarketData.Update -= OnCanaryUpdate; } catch { }
                }
                canaries.Clear();
                var names = new List<string>();
                foreach (var inst in want)
                {
                    try
                    {
                        inst.MarketData.Update += OnCanaryUpdate;
                        canaries.Add(inst);
                        names.Add(inst.FullName);
                    }
                    catch (Exception ex)
                    {
                        WdLog("canary subscribe failed for " + inst.FullName + ": " + ex.Message);
                    }
                }
                canaryCount = canaries.Count;
                Interlocked.Exchange(ref canarySubscribedUtc, DateTime.UtcNow.Ticks);
                alarmInstrument = canaries.Count > 0 ? canaries[0] : null;
                canaryName = string.Join(",", names.ToArray());
                now = canaryName;
            }
            if (now != null) WdLog("canary is " + (now.Length > 0 ? now : "(none)"));
        }

        private void ResubscribeCanaries()
        {
            lock (subOpLock)   // [FIX-L]
            {
                if (terminated) return;
                foreach (var inst in canaries)
                {
                    try { inst.MarketData.Update -= OnCanaryUpdate; } catch { }
                    try { inst.MarketData.Update += OnCanaryUpdate; }
                    catch (Exception ex) { WdLog("canary resubscribe failed for " + inst.FullName + ": " + ex.Message); }
                }
            }
        }

        private void UnsubscribeCanaries()
        {
            lock (subOpLock)
            {
                foreach (var inst in canaries)
                {
                    try { inst.MarketData.Update -= OnCanaryUpdate; } catch { }
                }
                canaries.Clear();
                canaryCount = 0;
                alarmInstrument = null;
            }
        }

        /// <summary>Hot path, NinjaTrader's market-data thread: one store, no locks.</summary>
        private void OnCanaryUpdate(object sender, MarketDataEventArgs e)
        {
            if (terminated) return;
            var t = e.MarketDataType;
            if (t != MarketDataType.Last && t != MarketDataType.Bid && t != MarketDataType.Ask) return;
            Interlocked.Exchange(ref canaryLastTickUtc, DateTime.UtcNow.Ticks);
        }

        // ----- publishing and alarms -----
        private void SetFeed(string state, string detail, int reconnects)
        {
            detail = detail ?? "";
            bool changed = state != feedState || detail != feedDetail || reconnects != feedReconnects;
            feedState = state;
            feedDetail = detail;
            feedReconnects = reconnects;
            if (changed) SafeBroadcast();
        }

        private void AppendFeedJson(StringBuilder sb)
        {
            if (!WatchdogEnabled) return;
            long lt = Interlocked.Read(ref canaryLastTickUtc);
            double age = lt > 0 ? (DateTime.UtcNow - new DateTime(lt, DateTimeKind.Utc)).TotalSeconds : -1;
            string state = feedState ?? "";
            sb.Append(",\"feed\":{\"state\":").Append(JsonString(state));
            sb.Append(",\"ok\":").Append(state == "ok" ? "true" : "false");
            sb.Append(",\"canary\":").Append(JsonString(canaryName ?? ""));
            sb.Append(",\"age\":").Append(D(Math.Round(age, 1)));
            sb.Append(",\"reconnects\":").Append(feedReconnects.ToString(CultureInfo.InvariantCulture));
            sb.Append(",\"detail\":").Append(JsonString(feedDetail ?? ""));
            sb.Append('}');
        }

        /// <summary>Output tab, Alerts window and sound. Watchdog thread only.</summary>
        private void Alarm(string id, string message)
        {
            WdLog(message);
            string sound = null;
            try
            {
                var p = Path.Combine(Path.Combine(NinjaTrader.Core.Globals.InstallDir, "sounds"),
                                     id == "recovered" ? RecoveredSound : AlarmSound);
                if (File.Exists(p)) sound = p;
            }
            catch { }
            if (TryRaiseNtAlert(alarmInstrument, "STB-watchdog-" + id, "SocketTraderBridge: " + message, sound))
                return;
            if (sound != null)
            {
                try { new System.Media.SoundPlayer(sound).Play(); } catch { }
            }
        }

        // NinjaTrader.NinjaScript.Alert.AlertCallback is bound by reflection
        // and matched on parameter names: if a NinjaTrader update changes it,
        // the alarm falls back to playing the sound instead of breaking the
        // compile of every custom script.
        private static System.Reflection.MethodInfo alertCallback;
        private static bool alertLookupDone;

        private bool TryRaiseNtAlert(Instrument inst, string id, string message, string sound)
        {
            try
            {
                if (!alertLookupDone)
                {
                    alertLookupDone = true;
                    foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                    {
                        Type t = null;
                        try { t = asm.GetType("NinjaTrader.NinjaScript.Alert", false); } catch { }
                        if (t == null) continue;
                        foreach (var m in t.GetMethods(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static))
                            if (m.Name == "AlertCallback") { alertCallback = m; break; }
                        if (alertCallback != null) break;
                    }
                }
                if (alertCallback == null) return false;
                var ps = alertCallback.GetParameters();
                var args = new object[ps.Length];
                for (int i = 0; i < ps.Length; i++)
                {
                    var pt = ps[i].ParameterType;
                    var n = (ps[i].Name ?? "").ToLowerInvariant();
                    if (pt.IsEnum) args[i] = Enum.Parse(pt, "High");
                    else if (pt == typeof(DateTime)) args[i] = DateTime.Now;
                    else if (pt == typeof(int)) args[i] = 0;
                    else if (n.Contains("instrument")) args[i] = inst;
                    else if (n.Contains("source")) args[i] = this;
                    else if (n == "id") args[i] = id;
                    else if (n.Contains("message")) args[i] = message;
                    else if (n.Contains("sound")) args[i] = sound ?? "";
                    else if (n.Contains("back")) args[i] = WpfBrush("Red");
                    else if (n.Contains("fore")) args[i] = WpfBrush("White");
                    else return false;
                }
                alertCallback.Invoke(null, args);
                return true;
            }
            catch { return false; }
        }

        private static object WpfBrush(string name)
        {
            try
            {
                var t = Type.GetType("System.Windows.Media.Brushes, PresentationCore, Version=4.0.0.0, " +
                                     "Culture=neutral, PublicKeyToken=31bf3856ad364e35", false);
                var p = t != null ? t.GetProperty(name) : null;
                return p != null ? p.GetValue(null, null) : null;
            }
            catch { return null; }
        }

        /// <summary>
        /// CME Globex in New York time: Sunday 18:00 to Friday 17:00, with
        /// the 17:00-18:00 halt Monday to Thursday, plus a few minutes'
        /// margin either side. Holidays are not known here; the
        /// per-episode reconnect limit covers them.
        /// </summary>
        internal static bool GlobexLikelyOpen(DateTime utcNow)
        {
            if (Eastern() == null) return true;
            var et = EasternNow(utcNow);
            var t = et.TimeOfDay;
            var halt = new TimeSpan(16, 58, 0);
            var reopen = new TimeSpan(18, 5, 0);
            switch (et.DayOfWeek)
            {
                case DayOfWeek.Saturday: return false;
                case DayOfWeek.Sunday: return t >= reopen;
                case DayOfWeek.Friday: return t < halt;
                default: return t < halt || t >= reopen;
            }
        }

        internal static DateTime EasternNow(DateTime utcNow)
        {
            var tz = Eastern();
            var utc = DateTime.SpecifyKind(utcNow, DateTimeKind.Utc);
            return tz != null ? TimeZoneInfo.ConvertTimeFromUtc(utc, tz) : utc.ToLocalTime();
        }

        /// <summary>
        /// Front contract of a CME quarterly equity-index future: Mar/Jun/Sep/
        /// Dec, expiring on the third Friday, rolled 8 days before expiry as
        /// NinjaTrader does ("NQ", 2026-12-07 -> "NQ 12-26"; 2026-12-10 ->
        /// "NQ 03-27").
        /// </summary>
        internal static string FrontQuarterly(string root, DateTime etToday)
        {
            var first = new DateTime(etToday.Year, etToday.Month, 1);
            for (int k = 0; k < 6; k++)
            {
                var m = first.AddMonths(k);
                if (m.Month % 3 != 0) continue;
                var expiry = m;
                while (expiry.DayOfWeek != DayOfWeek.Friday) expiry = expiry.AddDays(1);
                expiry = expiry.AddDays(14);
                if (etToday.Date < expiry.AddDays(-8))
                    return root + " " + m.ToString("MM-yy", CultureInfo.InvariantCulture);
            }
            return null;
        }

        private static TimeZoneInfo eastern;
        private static TimeZoneInfo Eastern()
        {
            if (eastern != null) return eastern;
            foreach (var id in new[] { "Eastern Standard Time", "America/New_York" })
            {
                try { eastern = TimeZoneInfo.FindSystemTimeZoneById(id); return eastern; } catch { }
            }
            return null;
        }

        /// <summary>
        /// Reads NinjaTrader's current trace file from where it left off, a
        /// few MB at a time, complete lines only. Follows the switch to a new
        /// file (new day or NinjaTrader restart).
        /// </summary>
        internal sealed class TraceTail
        {
            private const int ChunkBytes = 4 * 1024 * 1024;
            private readonly string dir;
            private string file;
            private long offset;

            public TraceTail(string dir) { this.dir = dir; }

            /// <summary>Feeds every complete unread line to onLine; returns how many.</summary>
            public int Pump(Action<string> onLine)
            {
                string newest = Newest();
                if (newest == null) return 0;
                if (!string.Equals(newest, file, StringComparison.OrdinalIgnoreCase))
                {
                    file = newest;
                    offset = 0;
                }
                int count = 0;
                using (var fs = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                {
                    if (fs.Length < offset) offset = 0;           // replaced or truncated
                    var buf = new byte[ChunkBytes];
                    while (offset < fs.Length)
                    {
                        fs.Seek(offset, SeekOrigin.Begin);
                        int want = (int)Math.Min(buf.Length, fs.Length - offset);
                        int got = 0;
                        while (got < want)
                        {
                            int n = fs.Read(buf, got, want - got);
                            if (n <= 0) break;
                            got += n;
                        }
                        int lastNl = -1;
                        for (int i = got - 1; i >= 0; i--)
                            if (buf[i] == (byte)'\n') { lastNl = i; break; }
                        if (lastNl < 0)
                        {
                            if (got == buf.Length) offset += got;   // a 4 MB "line": skip it
                            break;                                  // otherwise wait for the rest
                        }
                        offset += lastNl + 1;
                        var text = Encoding.UTF8.GetString(buf, 0, lastNl + 1);
                        foreach (var raw in text.Split('\n'))
                        {
                            var line = raw.TrimEnd('\r');
                            if (line.Length == 0) continue;
                            onLine(line);
                            count++;
                        }
                    }
                }
                return count;
            }

            private string Newest()
            {
                if (!Directory.Exists(dir)) return null;
                string best = null;
                foreach (var f in Directory.GetFiles(dir, "trace.*.txt"))
                    if (best == null || string.CompareOrdinal(Path.GetFileName(f), Path.GetFileName(best)) > 0)
                        best = f;
                return best;
            }
        }

        /// <summary>
        /// The 2026-12-03 / 2026-12-07 signature: a Tradovate websocket
        /// receive error for connection X with nothing after it that shows
        /// NinjaTrader handling it (OnDisconnect*, Start*, Connect*,
        /// Dispose* from the adapter, or any connection status change for X).
        /// TriggerTradeReconnect is deliberately NOT handling: it is the
        /// line the adapter writes when it gives up.
        /// </summary>
        internal sealed class TraceDeadChannelDetector
        {
            private static readonly string[] ErrorPrefixes =
            {
                "Tradovate.Adapter.ReceiveWebSocketMarketDataMessage exception=",
                "Tradovate.Adapter.ReceiveWebSocketTradeMessage exception=",
            };
            private static readonly string[] HandledPrefixes =
            {
                "Tradovate.Adapter.OnDisconnect",
                "Tradovate.Adapter.Start",
                "Tradovate.Adapter.Connect",
                "Tradovate.Adapter.Dispose",
                "Cbi.Connection.ConnectionStatusCallback",
            };
            private readonly TimeSpan window;
            private readonly Dictionary<string, DateTime> suspect = new Dictionary<string, DateTime>();
            private readonly Dictionary<string, DateTime> dead = new Dictionary<string, DateTime>();

            public TraceDeadChannelDetector(TimeSpan window) { this.window = window; }

            /// <summary>Connection name to the time of its unhandled error.</summary>
            public IDictionary<string, DateTime> Dead { get { return dead; } }

            // "2026-12-07 05:50:24:480 (Self-FUNded) Tradovate.Adapter...."
            public void Observe(string line)
            {
                if (line == null || line.Length < 28 || line[23] != ' ' || line[24] != '(') return;
                int close = line.IndexOf(") ", 25, StringComparison.Ordinal);
                if (close < 0) return;
                int restAt = close + 2;
                bool error = StartsWithAny(line, restAt, ErrorPrefixes);
                bool handled = !error && StartsWithAny(line, restAt, HandledPrefixes);
                if (!error && !handled) return;
                string name = line.Substring(25, close - 25);
                if (handled)
                {
                    suspect.Remove(name);
                    dead.Remove(name);
                    return;
                }
                DateTime t;
                if (!DateTime.TryParseExact(line.Substring(0, 23), "yyyy-MM-dd HH:mm:ss:fff",
                                            CultureInfo.InvariantCulture, DateTimeStyles.None, out t))
                    return;
                if (!suspect.ContainsKey(name) && !dead.ContainsKey(name)) suspect[name] = t;
            }

            /// <summary>Moves suspects older than the window to Dead; returns the ones that moved, or null.</summary>
            public List<string> Advance(DateTime now)
            {
                List<string> due = null;
                foreach (var kv in suspect)
                    if (now - kv.Value > window)
                    {
                        if (due == null) due = new List<string>();
                        due.Add(kv.Key);
                    }
                if (due == null) return null;
                foreach (var k in due)
                {
                    dead[k] = suspect[k];
                    suspect.Remove(k);
                }
                return due;
            }

            public void Forget(string name)
            {
                suspect.Remove(name);
                dead.Remove(name);
            }

            private static bool StartsWithAny(string line, int at, string[] prefixes)
            {
                foreach (var p in prefixes)
                    if (string.CompareOrdinal(line, at, p, 0, p.Length) == 0) return true;
                return false;
            }
        }

        /// <summary>
        /// The watchdog's decisions, free of NinjaTrader calls so they can be
        /// tested: what state to publish, what to alarm, whom to reconnect.
        /// Two paths with separate budgets:
        ///   trace  - a dead Tradovate channel seen in NinjaTrader's trace
        ///            (precise): up to maxAttempts reconnects per 30 minutes.
        ///   canary - a proven canary gone silent (broad): up to maxAttempts
        ///            per episode, then stand down until prices are seen.
        /// </summary>
        internal sealed class FeedWatchdogBrain
        {
            internal sealed class ConnInfo
            {
                public readonly string Name;
                public readonly bool Connected;
                public ConnInfo(string name, bool connected) { Name = name ?? ""; Connected = connected; }
            }

            internal sealed class Decision
            {
                public readonly List<string> Reconnect = new List<string>();
                public readonly List<KeyValuePair<string, string>> Alarms = new List<KeyValuePair<string, string>>();
                public string State = "ok";
                public string Detail = "";
            }

            private static readonly TimeSpan FirstNag = TimeSpan.FromMinutes(5);
            private static readonly TimeSpan MaxNag = TimeSpan.FromMinutes(60);
            private static readonly TimeSpan TraceBudgetWindow = TimeSpan.FromMinutes(30);
            private static readonly TimeSpan UnprovenWarnAfter = TimeSpan.FromMinutes(3);
            private readonly TimeSpan staleAfter;
            private readonly TimeSpan grace;
            private readonly int maxAttempts;
            private readonly bool autoReconnect;
            private DateTime baseline;
            private DateTime lastReconnect = DateTime.MinValue;
            private DateTime nextNag = DateTime.MinValue;
            private TimeSpan nagEvery = FirstNag;
            private bool wasOpen, wasConnected, suspended, inProblem;
            private int attempts;                                      // canary path, this episode
            private readonly List<DateTime> traceAttempts = new List<DateTime>();
            private readonly List<string> traceRecovering = new List<string>();
            private DateTime unprovenSince = DateTime.MinValue;
            private bool unprovenWarned;

            public FeedWatchdogBrain(DateTime startUtc, TimeSpan staleAfter, TimeSpan grace, int maxAttempts, bool autoReconnect)
            {
                baseline = startUtc;
                this.staleAfter = staleAfter;
                this.grace = grace;
                this.maxAttempts = maxAttempts;
                this.autoReconnect = autoReconnect;
            }

            public int Attempts { get { return attempts; } }
            public bool Suspended { get { return suspended; } }

            public static ConnInfo Find(IList<ConnInfo> conns, string name)
            {
                foreach (var c in conns)
                    if (c.Name == name) return c;
                return null;
            }

            /// <summary>Grace is counted from when the reconnect finished, not when it was decided.</summary>
            public void NoteReconnectFinished(DateTime nowUtc)
            {
                lastReconnect = nowUtc;
                if (nowUtc > baseline) baseline = nowUtc;
            }

            public Decision Step(DateTime nowUtc, bool marketOpen, IList<ConnInfo> conns, DateTime lastTickUtc,
                                 int canaryCount, bool canaryProven, string canaryName, IDictionary<string, string> dead)
            {
                var d = new Decision();
                bool anyConnected = false;
                foreach (var c in conns)
                    if (c.Connected) { anyConnected = true; break; }
                // Silence is only measured from when it could have been heard:
                // start-up, a connection coming up, the market opening.
                if (anyConnected && !wasConnected && nowUtc > baseline) baseline = nowUtc;
                if (marketOpen && !wasOpen && nowUtc > baseline) baseline = nowUtc;
                wasConnected = anyConnected;
                wasOpen = marketOpen;
                bool inGrace = lastReconnect != DateTime.MinValue && nowUtc - lastReconnect < grace;

                // 1. Channels the trace says died, on connections NinjaTrader still calls Connected.
                var traceTargets = new List<string>();
                var traceReasons = new List<string>();
                foreach (var kv in dead)
                {
                    var c = Find(conns, kv.Key);
                    if (c != null && c.Connected && !traceTargets.Contains(c.Name))
                    {
                        traceTargets.Add(c.Name);
                        traceReasons.Add(kv.Value);
                    }
                }

                // 2. The canary: watched only while it should be busy, and
                //    judged only once it has been seen trading at all.
                bool canaryWatch = marketOpen && anyConnected && canaryCount > 0;
                bool canaryStale = false;
                string canaryReason = null;
                if (canaryWatch && canaryProven)
                {
                    DateTime since = Max(Max(lastTickUtc, baseline), lastReconnect);
                    if (nowUtc - since > staleAfter)
                    {
                        var up = new List<string>();
                        foreach (var c in conns) if (c.Connected) up.Add(c.Name);
                        canaryStale = true;
                        canaryReason = "no " + canaryName + " prices for over " + (int)staleAfter.TotalSeconds +
                                       "s while NinjaTrader shows " + string.Join(", ", up.ToArray()) + " as Connected";
                    }
                }
                if (canaryWatch && !canaryProven)
                {
                    if (unprovenSince == DateTime.MinValue) unprovenSince = nowUtc;
                    else if (!unprovenWarned && nowUtc - unprovenSince > UnprovenWarnAfter)
                    {
                        unprovenWarned = true;
                        d.Alarms.Add(new KeyValuePair<string, string>("canary-silent",
                            "canary " + (canaryName.Length > 0 ? canaryName : "(none)") + " has not traded since it was " +
                            "subscribed, so the price check is off until it does (the trace check is still on). " +
                            "Check CanaryRoots and the Log tab for a market-data subscription error."));
                    }
                }
                else
                {
                    unprovenSince = DateTime.MinValue;
                    if (canaryProven) unprovenWarned = false;
                }

                // Recovery after an intervention.
                if (!canaryStale && traceTargets.Count == 0)
                {
                    if (attempts > 0 || suspended)
                    {
                        bool fresh = canaryProven && lastTickUtc > lastReconnect && nowUtc - lastTickUtc <= staleAfter;
                        if (fresh)
                        {
                            d.Alarms.Add(new KeyValuePair<string, string>("recovered",
                                "feed healthy again" + (attempts > 0 ? " after " + attempts + " automatic reconnect(s)" : "") +
                                "; auto-reconnect re-armed"));
                            attempts = 0;
                            suspended = false;
                        }
                    }
                    if (traceRecovering.Count > 0 && !inGrace)
                    {
                        bool allUp = true;
                        foreach (var n in traceRecovering)
                        {
                            var c = Find(conns, n);
                            if (c == null || !c.Connected) allUp = false;
                        }
                        if (allUp)
                            d.Alarms.Add(new KeyValuePair<string, string>("recovered",
                                string.Join(", ", traceRecovering.ToArray()) + " reconnected with no new websocket errors"));
                        traceRecovering.Clear();
                    }
                }

                // A stood-down price check never blocks the trace check.
                if (canaryStale && !(suspended && traceTargets.Count > 0))
                {
                    var targets = new List<string>(traceTargets);
                    foreach (var c in conns)
                        if (c.Connected && !targets.Contains(c.Name)) targets.Add(c.Name);
                    var reasons = new List<string>(traceReasons);
                    reasons.Add(canaryReason);
                    string why = string.Join("; ", reasons.ToArray());
                    EnterProblem();
                    if (!autoReconnect)
                    {
                        Nag(d, nowUtc, "FEED PROBLEM: " + why + ". Auto-reconnect is off: disconnect and reconnect manually.");
                        d.State = "stale";
                    }
                    else if (suspended)
                    {
                        Nag(d, nowUtc, "FEED STILL DEAD after " + maxAttempts + " automatic reconnects: " + why +
                                       ". Reconnect manually; auto-reconnect resumes once prices flow.");
                        d.State = "stale";
                    }
                    else if (inGrace)
                    {
                        d.State = "reconnecting";      // give the last attempt time to take
                    }
                    else if (attempts >= maxAttempts)
                    {
                        suspended = true;
                        d.Alarms.Add(new KeyValuePair<string, string>("suspended",
                            "FEED STILL DEAD after " + attempts + " automatic reconnects: " + why +
                            ". Auto-reconnect stopped: reconnect manually."));
                        nextNag = nowUtc + nagEvery;
                        d.State = "stale";
                    }
                    else
                    {
                        attempts++;
                        Reconnect(d, nowUtc, targets);
                        d.Alarms.Add(new KeyValuePair<string, string>("reconnect",
                            "FEED PROBLEM: " + why + ". Reconnecting " + string.Join(", ", targets.ToArray()) +
                            " (attempt " + attempts + " of " + maxAttempts + ")."));
                        foreach (var t in traceTargets) if (!traceRecovering.Contains(t)) traceRecovering.Add(t);
                    }
                    d.Detail = why;
                    return d;
                }

                if (traceTargets.Count > 0)
                {
                    string why = string.Join("; ", traceReasons.ToArray());
                    EnterProblem();
                    traceAttempts.RemoveAll(t => nowUtc - t > TraceBudgetWindow);
                    if (!autoReconnect)
                    {
                        Nag(d, nowUtc, "DEAD CONNECTION: " + why + ". Auto-reconnect is off: disconnect and reconnect manually.");
                        d.State = "stale";
                    }
                    else if (inGrace)
                    {
                        d.State = "reconnecting";
                    }
                    else if (traceAttempts.Count >= maxAttempts)
                    {
                        Nag(d, nowUtc, "DEAD CONNECTION again: " + why + ". " + traceAttempts.Count +
                                       " automatic reconnects in the last 30 minutes did not hold: reconnect manually.");
                        d.State = "stale";
                    }
                    else
                    {
                        traceAttempts.Add(nowUtc);
                        Reconnect(d, nowUtc, traceTargets);
                        d.Alarms.Add(new KeyValuePair<string, string>("reconnect",
                            "DEAD CONNECTION: " + why + ". Reconnecting " + string.Join(", ", traceTargets.ToArray()) +
                            " (" + traceAttempts.Count + " of " + maxAttempts + " allowed per 30 minutes)."));
                        foreach (var t in traceTargets) if (!traceRecovering.Contains(t)) traceRecovering.Add(t);
                    }
                    d.Detail = why;
                    return d;
                }

                inProblem = false;
                string paused = suspended ? " (auto-reconnect paused until prices are seen)" : "";
                if (!anyConnected)
                {
                    d.State = "disconnected";
                    d.Detail = "no Tradovate connection is connected" + paused;
                }
                else if (!marketOpen)
                {
                    d.State = "closed";
                    d.Detail = "CME Globex closed (weekend or daily halt)" + paused;
                }
                else if (canaryCount == 0)
                {
                    d.State = "unknown";
                    d.Detail = "canary contract not resolved yet; price check off";
                }
                else if (!canaryProven)
                {
                    d.State = "unknown";
                    d.Detail = "canary " + canaryName + " has not traded yet; price check off until it does";
                }
                else if (nowUtc - lastTickUtc > staleAfter)
                {
                    d.State = "waiting";
                    d.Detail = "waiting for " + canaryName + " prices" + paused;
                }
                else
                {
                    d.State = "ok";
                    d.Detail = "";
                }
                return d;
            }

            private void EnterProblem()
            {
                if (inProblem) return;
                inProblem = true;
                nextNag = DateTime.MinValue;
                nagEvery = FirstNag;
            }

            private void Reconnect(Decision d, DateTime nowUtc, List<string> targets)
            {
                lastReconnect = nowUtc;
                if (nowUtc > baseline) baseline = nowUtc;
                d.Reconnect.AddRange(targets);
                d.State = "reconnecting";
            }

            // Repeats at 5, 10, 20, 40, then every 60 minutes while the problem lasts.
            private void Nag(Decision d, DateTime nowUtc, string message)
            {
                if (nowUtc < nextNag) return;
                d.Alarms.Add(new KeyValuePair<string, string>("stale", message));
                nextNag = nowUtc + nagEvery;
                nagEvery = TimeSpan.FromTicks(Math.Min(nagEvery.Ticks * 2, MaxNag.Ticks));
            }

            private static DateTime Max(DateTime a, DateTime b) { return a > b ? a : b; }
        }

        // ---------- JSON ----------
        private string BuildSnapshotJson()
        {
            var sb = new StringBuilder(512);
            double ts = (DateTime.UtcNow - new DateTime(1970, 1, 1,
                0, 0, 0, DateTimeKind.Utc)).TotalSeconds;
            sb.Append("{\"t\":").Append(ts.ToString("F3", CultureInfo.InvariantCulture));

            // [FIX-A] Copy the collection under NT's own lock. If that still
            // throws, the exception propagates and the broadcast is skipped —
            // an empty list here used to be published as "every account flat".
            Account[] accountsSnapshot;
            lock (Account.All)
            {
                accountsSnapshot = new Account[Account.All.Count];
                Account.All.CopyTo(accountsSnapshot, 0);
            }

            bool firstAcct = true, partial = false;
            var body = new StringBuilder(256 * Math.Max(1, accountsSnapshot.Length));
            foreach (var acct in accountsSnapshot)
            {
                string accountFragment;
                try { accountFragment = BuildAccountFragment(acct); }
                catch (Exception ex)
                {
                    // One rogue account must not kill the whole response —
                    // but the line must say that it is incomplete.
                    partial = true;
                    NinjaTrader.Code.Output.Process(
                        $"SocketTraderBridge: skipping account " +
                        $"'{(acct == null ? "<null>" : acct.Name)}': {ex.Message}",
                        PrintTo.OutputTab1);
                    continue;
                }
                if (accountFragment == null) continue;
                if (!firstAcct) body.Append(',');
                firstAcct = false;
                body.Append(accountFragment);
            }
            if (partial) sb.Append(",\"partial\":true");
            sb.Append(",\"accounts\":[").Append(body).Append(']');
            // [FIX-S] Point values of every root seen with a position.
            KeyValuePair<string, double>[] pvs;
            lock (pointValues)
            {
                pvs = new KeyValuePair<string, double>[pointValues.Count];
                int i = 0;
                foreach (var kv in pointValues) pvs[i++] = kv;
            }
            if (pvs.Length > 0)
            {
                sb.Append(",\"pv\":{");
                bool firstPv = true;
                foreach (var kv in pvs)
                {
                    if (!firstPv) sb.Append(',');
                    firstPv = false;
                    sb.Append(JsonString(kv.Key)).Append(':').Append(D(kv.Value));
                }
                sb.Append('}');
            }
            AppendFeedJson(sb);             // [FIX-W] "feed": watchdog verdict
            sb.Append('}');
            return sb.ToString();
        }

        private string BuildAccountFragment(Account acct)
        {
            if (acct == null) return null;
            var sb = new StringBuilder(256);

            // [FIX-Q] The account's own currency, not a USD assumption.
            Currency denom = Currency.UsDollar;
            try { denom = acct.Denomination; } catch { }
            double cash = 0, realized = 0;
            try { cash = acct.Get(AccountItem.CashValue, denom); } catch { }
            try { realized = acct.Get(AccountItem.RealizedProfitLoss, denom); } catch { }

            // [FIX-F] Connection status, so a frozen book from a dropped
            // connection is recognisable as such (SocketTrader folds away
            // accounts that are not Connected).
            string status = "";
            try
            {
                var connection = acct.Connection;
                status = connection != null ? connection.Status.ToString() : "Disconnected";
            }
            catch { status = ""; }

            sb.Append("{\"name\":").Append(JsonString(acct.Name ?? ""));
            sb.Append(",\"status\":").Append(JsonString(status));
            sb.Append(",\"cash\":").Append(D(cash));
            sb.Append(",\"realized\":").Append(D(realized));

            double unrealizedSum = 0;
            sb.Append(",\"positions\":[");

            // [FIX-A] Under NT's lock; a failure here propagates (the account
            // is then reported missing and the line marked partial) instead
            // of being written out as "no positions".
            Position[] posSnapshot;
            lock (acct.Positions)
            {
                posSnapshot = new Position[acct.Positions.Count];
                acct.Positions.CopyTo(posSnapshot, 0);
            }

            bool firstPos = true;
            foreach (var pos in posSnapshot)
            {
                if (pos == null || pos.Instrument == null) continue;
                if (pos.MarketPosition == MarketPosition.Flat) continue;
                double last;
                lock (subsLock)
                {
                    lastPrice.TryGetValue(pos.Instrument, out last);
                }
                int qty = pos.Quantity;
                if (pos.MarketPosition == MarketPosition.Short) qty = -qty;
                double avg = pos.AveragePrice;
                double pl = 0;
                if (last > 0)
                {
                    try { pl = pos.GetUnrealizedProfitLoss(PerformanceUnit.Currency, last); }
                    catch { pl = 0; }
                }
                unrealizedSum += pl;

                if (!firstPos) sb.Append(',');
                firstPos = false;
                // [FIX-S] NinjaTrader's own dollars-per-point for the root,
                // so SocketTrader's fills engine never guesses a multiplier.
                try
                {
                    var mi = pos.Instrument.MasterInstrument;
                    if (mi != null && !string.IsNullOrEmpty(mi.Name) && mi.PointValue > 0)
                        lock (pointValues) { pointValues[mi.Name] = mi.PointValue; }
                }
                catch { }
                sb.Append("{\"inst\":").Append(JsonString(pos.Instrument.FullName ?? ""));
                sb.Append(",\"qty\":").Append(qty.ToString(CultureInfo.InvariantCulture));   // [FIX-K]
                sb.Append(",\"avg\":").Append(D(avg));
                sb.Append(",\"last\":").Append(D(last));
                sb.Append(",\"pl\":").Append(D(pl));
                sb.Append('}');
            }
            sb.Append(']');
            sb.Append(",\"unrealized\":").Append(D(unrealizedSum));
            sb.Append(",\"equity\":").Append(D(cash + unrealizedSum));
            sb.Append('}');
            return sb.ToString();
        }

        private static string D(double v) =>
            double.IsNaN(v) || double.IsInfinity(v) ? "0"
                : v.ToString("R", CultureInfo.InvariantCulture);

        private static string JsonString(string s)
        {
            if (s == null) return "null";
            var sb = new StringBuilder(s.Length + 2);
            sb.Append('"');
            foreach (var c in s)
            {
                switch (c)
                {
                    case '"':  sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.AppendFormat(CultureInfo.InvariantCulture, "\\u{0:x4}", (int)c);
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
            return sb.ToString();
        }
    }
}
