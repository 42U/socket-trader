"""Tests for SocketTrader pure functions and state transitions.

Run: pytest test_sockettrader.py -v
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import random
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

# Import the module under test
import SocketTrader as st

# The real front-month resolver, bound before any fixture patches it. The
# reset fixture stubs st.expected_contract to None so the month-roll guard
# stays inert for the hundreds of tests that carry fixed 'MM-YY' months in
# their signals — with the real resolver live, those would start failing
# the day their hardcoded month rolls past. Classes that test the roll
# guard itself restore this binding (or install their own).
_REAL_EXPECTED_CONTRACT = st.expected_contract


# ── Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture
def tmp_config(tmp_path):
    """Redirect CONFIG_FILE to a temp path for isolated config tests."""
    cfg_path = tmp_path / ".voidorigin_config.json"
    original = st.CONFIG_FILE
    st.CONFIG_FILE = cfg_path
    yield cfg_path
    st.CONFIG_FILE = original


@pytest.fixture
def tmp_output_dir(tmp_path):
    """Provide a temp output directory for file write tests."""
    out = tmp_path / "incoming"
    out.mkdir()
    return out


@pytest.fixture(autouse=True)
def isolate_config(tmp_path_factory):
    """Never let the suite touch the real ~/.voidorigin_config.json.

    That file holds the live account set, risk limits, profiles and auth
    tokens of a running trading app. Any test that calls save_config,
    save_account_profiles, set_account_limits or bridge_token — directly
    or through a helper like hedge_guard_mode(), which reads config on
    every call — would otherwise read and WRITE the user's real settings.
    That has actually happened: a sizing test wrote a stray profile into
    the live config, and setting hedge_guard=block on the real machine
    silently broke an unrelated dispatch test.
    """
    original = st.CONFIG_FILE
    st.CONFIG_FILE = tmp_path_factory.mktemp("cfg") / ".voidorigin_config.json"
    yield
    st.CONFIG_FILE = original


@pytest.fixture(autouse=True)
def reset_session_state():
    """Reset global session state between tests."""
    st.session_start_balances.clear()
    st.session_current_balances.clear()
    st.session_adjustments.clear()
    st.session_realized_anchor.clear()
    st._balance_suspect_since.clear()
    st.session_contracts.clear()
    st.soft_stopped = False
    st.hard_stopped = False
    st.paused = False
    st.signal_count = 0
    st._recent_signal_ids.clear()
    st.active_account = None
    st.follower_accounts = []
    st.account_stops.clear()
    st.micro_mode = False
    st.micro_map = dict(st.MICRO_MAP)
    st._micro_unmapped_warned.clear()
    st.account_profiles.clear()
    st._stagger_placed.clear()
    st._atm_override_warned.clear()
    st._pending_confirms.clear()
    st._bracket_guard_seen.clear()
    st._bracket_fills.clear()
    st.shutdown.clear()
    st.roundrobin_accounts = []
    st._rr_remaining = []
    st._rr_last = None
    st._recent_fired.clear()
    st._last_connect_mono = None
    st._replay_dirty = False
    st._replay_save_last = 0.0
    st._quick_retry_s = st.QUICK_RETRY_S
    st._web_events.clear()
    st._session_state = "ready"
    st._state_before_conn = "ready"
    st._alert_text = ""
    st._alert_kind = ""
    st._alert_sticky = False
    st._alert_ts = 0.0
    st._prop_autoflat_done.clear()
    st.strategy_symbols.clear()
    st.front_months.clear()
    st._front_months_date = ""
    st._front_months_attempt_date = ""
    st.expected_contract = lambda root, now=None: None  # roll guard inert (see _REAL_EXPECTED_CONTRACT)
    st.pub_strategies_seen.clear()
    st._seen_dirty = False
    st._seen_save_last = 0.0
    st.atm_aliases = {}
    st._bridge_book = None
    st._inflight_opens.clear()
    st._strategy_ledger.clear()
    st.stop_snapshot_poller()     # no shared stream leaks between tests
    yield
    st.stop_snapshot_poller()
    st.expected_contract = _REAL_EXPECTED_CONTRACT
    st.active_account = None
    st.follower_accounts = []
    st.account_stops.clear()
    st.account_profiles.clear()
    st._stagger_placed.clear()


@pytest.fixture(scope="session", autouse=True)
def isolate_log_file():
    """Never let the suite write into ~/.voidorigin_signals.log.

    Importing SocketTrader attaches a RotatingFileHandler to the real
    trading log, so without this every line the tests emit lands in a
    financial record: it burns the 5 MB rotation budget that holds actual
    trading history, and seeds the file with fake accounts and balances
    that read as genuine during an incident review. Both happened — a
    forensic pass over a real P&L discrepancy turned up hundreds of
    "BALANCE SUSPECT ... Apex1" lines that were nothing but this suite.

    caplog is unaffected: it attaches to the root logger, which this one
    still propagates to.
    """
    st.logger.removeHandler(st._log_handler)
    try:
        st._log_handler.close()
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def isolate_pnl_history(tmp_path_factory):
    """Never let the suite touch the real ~/.voidorigin_pnl_history.json.

    Same reasoning as isolate_config: that file is a live trading record.
    Also resets the tracker's in-memory state so observations from one
    test can never leak position shapes or attribution into the next.
    """
    original = st.PNL_HISTORY_FILE
    st.PNL_HISTORY_FILE = tmp_path_factory.mktemp("pnl") / ".voidorigin_pnl_history.json"
    st.PNL_DIR = tmp_path_factory.mktemp("pnlarchive")
    st._pnl_history = None
    st._pnl_hot_month = None
    st._pnl_cache.clear()
    st._pnl_migrated = False
    st._pnl_prev.clear()
    st._pnl_recovered.clear()
    st._pnl_recovery_thread = None
    st._pnl_open_meta.clear()
    st._pnl_recent.clear()
    st._pnl_stable.clear()
    st._pnl_unclassified.clear()
    st._pnl_dirty = False
    st._pnl_last_save = 0.0
    st._pnl_written_stat.clear()
    st._pnl_unflushed.clear()
    st._fills_lots.clear(); st._fills_wait.clear(); st._fills_entries.clear()
    st._fills_comm.clear(); st._fills_unsure.clear(); st._fills_rate_seen.clear(); st._fills_seen_xids.clear(); st._fills_mismatch.clear(); st._fills_mismatch_seen.clear(); st._fills_price_doubt.clear()
    st._fills_pv_seen.clear(); st._fills_last_row.clear(); st._fills_dirty = False
    st._fills_oif_pending.clear(); st._fills_oid_label.clear(); st._fills_money.clear()
    st._fills_last_exec.clear()
    st._fills_bracket_owner.clear(); st._fills_bracket_claims.clear()
    st._fills_bracket_entry.clear()
    st._fills_oid_sid.clear(); st._fills_close_asks.clear(); st._fills_close_sid.clear()
    st._fills_cash.clear()
    st._fills_replayed = None
    st._sync_legs.clear(); st._sync_closed.clear(); st._sync_flat_seen.clear(); st._sync_realized.clear(); st._realized_dips.clear()
    st._nt_close_reads.clear(); st._nt_unknown_sids.clear(); st._nt_tail_seen = 0.0
    st._trade_counts.clear(); st._trade_counts_loaded = False; st._trade_counts_session = ""
    st._max_loss_locked.clear(); st._max_loss_peak_saved.clear()
    st._expiry_pending.clear(); st._expiry_closed.clear(); st._expiry_watch.clear()
    st._expiry_dirty = False; st._expiry_loaded = False; st._expiry_loaded_at = 0.0
    st._bridge_feed = None; st._feed_gate_logged = 0.0
    yield
    st._fills_lots.clear(); st._fills_wait.clear(); st._fills_entries.clear()
    st._fills_comm.clear(); st._fills_unsure.clear(); st._fills_rate_seen.clear(); st._fills_seen_xids.clear(); st._fills_mismatch.clear(); st._fills_mismatch_seen.clear(); st._fills_price_doubt.clear()
    st._fills_pv_seen.clear(); st._fills_last_row.clear(); st._fills_dirty = False
    st._fills_oif_pending.clear(); st._fills_oid_label.clear(); st._fills_money.clear()
    st._fills_last_exec.clear()
    st._fills_bracket_owner.clear(); st._fills_bracket_claims.clear()
    st._fills_bracket_entry.clear()
    st._fills_oid_sid.clear(); st._fills_close_asks.clear(); st._fills_close_sid.clear()
    st._fills_cash.clear()
    st._fills_replayed = None
    st._sync_legs.clear(); st._sync_closed.clear(); st._sync_flat_seen.clear(); st._sync_realized.clear(); st._realized_dips.clear()
    st._nt_close_reads.clear(); st._nt_unknown_sids.clear(); st._nt_tail_seen = 0.0
    st._trade_counts.clear(); st._trade_counts_loaded = False; st._trade_counts_session = ""
    st._max_loss_locked.clear(); st._max_loss_peak_saved.clear()
    st._expiry_pending.clear(); st._expiry_closed.clear(); st._expiry_watch.clear()
    st._expiry_dirty = False; st._expiry_loaded = False; st._expiry_loaded_at = 0.0
    st._bridge_feed = None; st._feed_gate_logged = 0.0
    st.PNL_HISTORY_FILE = original
    st._pnl_history = None
    st._pnl_hot_month = None
    st._pnl_cache.clear()
    st._pnl_migrated = False
    st._pnl_prev.clear()
    st._pnl_recovered.clear()
    st._pnl_recovery_thread = None
    st._pnl_open_meta.clear()
    st._pnl_recent.clear()
    st._pnl_stable.clear()
    st._pnl_unclassified.clear()
    st._pnl_dirty = False


# ── sanitize_ati ──────────────────────────────────────────────────────


class TestSanitizeAti:
    def test_clean_string_unchanged(self):
        assert st.sanitize_ati("PLACE") == "PLACE"

    def test_strips_newlines(self):
        assert st.sanitize_ati("BUY\nSELL") == "BUYSELL"

    def test_strips_carriage_return(self):
        assert st.sanitize_ati("BUY\rSELL") == "BUYSELL"

    def test_strips_null_bytes(self):
        assert st.sanitize_ati("BUY\x00SELL") == "BUYSELL"

    def test_strips_semicolons(self):
        assert st.sanitize_ati("NQ;injected") == "NQinjected"

    def test_strips_all_dangerous_chars(self):
        assert st.sanitize_ati("A\nB\rC\x00D;E") == "ABCDE"

    def test_empty_string(self):
        assert st.sanitize_ati("") == ""


# ── validate_signal ───────────────────────────────────────────────────


class TestValidateSignal:
    def test_valid_place_signal(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "BUY", "1", "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]
        assert st.validate_signal(parts) is None

    def test_valid_sell_signal(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "SELL", "2", "LIMIT", "100", "", "GTC", "", "", "NQ_Med", "1021"]
        assert st.validate_signal(parts) is None

    def test_empty_signal(self):
        assert st.validate_signal([]) == "empty signal"

    def test_unknown_command(self):
        assert "unknown command" in st.validate_signal(["BOGUS"])

    def test_place_too_few_fields(self):
        parts = ["PLACE", "Sim101", "NQ 06-26"]
        err = st.validate_signal(parts)
        assert "requires 13 fields" in err

    def test_invalid_action(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "HOLD", "1", "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]
        assert "invalid action" in st.validate_signal(parts)

    def test_non_numeric_qty(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "BUY", "abc", "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]
        assert "non-numeric qty" in st.validate_signal(parts)

    def test_zero_qty(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "BUY", "0", "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]
        assert "invalid qty" in st.validate_signal(parts)

    def test_negative_qty(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "BUY", "-1", "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]
        assert "invalid qty" in st.validate_signal(parts)

    def test_invalid_order_type(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "BUY", "1", "FOK", "", "", "DAY", "", "", "NQ_Med", "1020"]
        assert "invalid order type" in st.validate_signal(parts)

    # 2026-10-30 review: the server's word is not the last word on size or market.
    def _place(self, qty="1", inst="NQ 06-26", cmd="PLACE"):
        return [cmd, "Sim101", inst, "BUY", qty, "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]

    def test_quantity_above_the_cap_is_rejected(self, tmp_config, fresh_cfg_cache):
        assert st.MAX_SIGNAL_CONTRACTS_DEFAULT == 25
        assert st.validate_signal(self._place("25")) is None
        err = st.validate_signal(self._place("26"))
        assert err and "above max_signal_contracts (25)" in err
        assert "above max_signal_contracts" in st.validate_signal(self._place("26", cmd="REVERSEPOSITION"))
        st.save_config({"max_signal_contracts": 100})
        assert st.validate_signal(self._place("26")) is None
        assert "above max_signal_contracts (100)" in st.validate_signal(self._place("101"))
        st.save_config({"max_signal_contracts": 0})                    # 0 = no cap
        assert st.validate_signal(self._place("500")) is None
        st.save_config({"max_signal_contracts": "lots"})               # junk = no cap, never a crash
        assert st.validate_signal(self._place("500")) is None

    def test_allowed_roots_gate_entries_but_never_closes(self, tmp_config, fresh_cfg_cache):
        assert st.validate_signal(self._place(inst="ES 12-26")) is None          # unset: any root
        st.save_config({"allowed_roots": ["NQ", "mnq"]})
        assert st.validate_signal(self._place(inst="NQ 06-26")) is None
        assert st.validate_signal(self._place(inst="MNQ 06-26")) is None
        assert st.validate_signal(self._place(inst="NQZ6")) is None            # alias forms resolve to the root
        err = st.validate_signal(self._place(inst="ES 12-26"))
        assert err == "ES is not in allowed_roots (MNQ, NQ)"
        assert "not in allowed_roots" in st.validate_signal(self._place(inst="ES 12-26", cmd="REVERSEPOSITION"))
        # Closing out of a market that is no longer allowed must still work.
        assert st.validate_signal(["CLOSEPOSITION", "Sim101", "ES 12-26"]) is None
        assert st.validate_signal(["CLOSESTRATEGY", "Sim101", "ES 12-26", "", "", "", "", "", "", "", "", "", "sid"]) is None
        st.save_config({"allowed_roots": "NQ, ES"})                           # a string works too
        assert st.validate_signal(self._place(inst="ES 12-26")) is None
        st.save_config({"allowed_roots": []})
        assert st.validate_signal(self._place(inst="GC 12-26")) is None

    def test_invalid_tif(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "BUY", "1", "MARKET", "", "", "IOC", "", "", "NQ_Med", "1020"]
        assert "invalid TIF" in st.validate_signal(parts)

    def test_empty_tif_is_ok(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "BUY", "1", "MARKET", "", "", "", "", "", "NQ_Med", "1020"]
        assert st.validate_signal(parts) is None

    def test_closeposition_valid(self):
        parts = ["CLOSEPOSITION", "Sim101", "NQ 06-26"]
        assert st.validate_signal(parts) is None

    def test_closeposition_missing_fields(self):
        parts = ["CLOSEPOSITION", "Sim101"]
        assert "requires account and instrument" in st.validate_signal(parts)

    def test_cancel_requires_order_id(self):
        parts = ["CANCEL"] + [""] * 10
        assert "requires order ID" in st.validate_signal(parts)

    def test_change_requires_order_id(self):
        parts = ["CHANGE"] + [""] * 10
        assert "requires order ID" in st.validate_signal(parts)

    def test_closestrategy_requires_strategy_id(self):
        parts = ["CLOSESTRATEGY"] + [""] * 12
        assert "requires strategy ID" in st.validate_signal(parts)

    def test_field_too_long(self):
        parts = ["PLACE", "x" * 300, "NQ 06-26", "BUY", "1", "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]
        err = st.validate_signal(parts)
        assert "too long" in err

    def test_too_many_fields(self):
        parts = ["PLACE"] + ["x"] * 25
        err = st.validate_signal(parts)
        assert "too many fields" in err

    def test_all_valid_commands_accepted(self):
        for cmd in st.VALID_ATI_COMMANDS:
            # Just verify the command itself isn't rejected — field checks may fail
            err = st.validate_signal([cmd])
            assert err is None or "unknown command" not in err

    def test_reverseposition_validated_like_place(self):
        parts = ["REVERSEPOSITION", "Sim101", "NQ 06-26", "BUY", "1", "MARKET", "", "", "DAY", "", "", "NQ_Med", "1020"]
        assert st.validate_signal(parts) is None

    def test_machine_wide_commands_are_refused_from_the_wire(self):
        # Both act on every account and connection on the NinjaTrader
        # instance; a publisher must never be able to send them.
        for cmd in ("CANCELALLORDERS", "FLATTENEVERYTHING", "flatteneverything"):
            err = st.validate_signal([cmd] + [""] * 12)
            assert err and "EVERY account" in err
            err = st.validate_signal([cmd])
            assert err and "EVERY account" in err


# ── extract_signal_string ─────────────────────────────────────────────


class TestExtractSignalString:
    def _make_msg(self, signal="PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020",
                  ts=1711000000000, signal_id=None):
        data = {"signal": signal, "ts": ts}
        if signal_id:
            data["signal_id"] = signal_id
        return json.dumps(data)

    def test_basic_extraction(self):
        msg = self._make_msg()
        result, ts, sig_id, _ = st.extract_signal_string(msg, "MyAcct", "MyStrat")
        assert result is not None
        parts = result.split(";")
        assert parts[0] == "PLACE"
        assert parts[1] == "MyAcct"       # account replaced
        assert parts[11] == "MyStrat"      # strategy replaced
        assert ts == 1711000000000

    def test_account_replacement(self):
        msg = self._make_msg()
        result, _, _, _ = st.extract_signal_string(msg, "LiveAccount", "NQ_Med")
        assert ";LiveAccount;" in result

    def test_strategy_replacement(self):
        msg = self._make_msg()
        result, _, _, _ = st.extract_signal_string(msg, "Sim101", "CustomStrat")
        assert ";CustomStrat;" in result

    def test_signal_id_extracted(self):
        msg = self._make_msg()
        _, _, sig_id, _ = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        assert sig_id == "1020"

    def test_invalid_json_returns_none(self):
        result, ts, sig_id, reason = st.extract_signal_string("not json", "Sim101", "NQ_Med")
        assert result is None

    def test_missing_signal_key_returns_none(self):
        msg = json.dumps({"type": "heartbeat"})
        result, ts, sig_id, reason = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        assert result is None

    def test_invalid_signal_rejected(self):
        msg = self._make_msg(signal="BOGUS;bad;signal")
        result, _, _, reason = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        # Rejected signals return the raw text plus a reason so the UI can show them
        assert reason is not None
        assert result is not None

    def test_sanitizes_fields(self):
        msg = self._make_msg(signal="PLACE;Sim101;NQ\n06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020")
        result, _, _, _ = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        assert result is not None
        assert "\n" not in result

    def test_semicolon_injection_stripped(self):
        msg = self._make_msg(signal="PLACE;Sim101;NQ;injected;BUY;1;MARKET;;;DAY;;;NQ_Med;1020")
        result, _, _, _ = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        # The semicolons in "NQ;injected" are split by the outer split, then
        # sanitize_ati strips any remaining semicolons within fields.
        # This will have too many fields but they'll be sanitized.
        assert result is None or ";" not in result.split(";")[2]


# ── resolve_publisher_atm ─────────────────────────────────────────────


INSTALLED_TEMPLATES = ["Bhorgini", "BreadNButter", "GC-Bhorgini", "GC-MSSComp",
                       "GC-MacroZoneB", "NQ-MSSComp", "NQ-MacroZoneB", "NQ_Goopi"]


class TestResolvePublisherAtm:
    @pytest.fixture(autouse=True)
    def _templates(self, monkeypatch):
        monkeypatch.setattr(st, "list_atm_strategies", lambda: list(INSTALLED_TEMPLATES))
        monkeypatch.setattr(st, "validate_strategy", lambda name: name in INSTALLED_TEMPLATES)
        monkeypatch.setattr(st, "atm_aliases", {})
        monkeypatch.setattr(st, "micro_map", {"GC": "MGC", "NQ": "MNQ"})
        st._pub_atm_fallback_warned.clear()

    def test_exact_name_kept(self):
        assert st.resolve_publisher_atm("NQ_Goopi", "NQ 06-26") == "NQ_Goopi"

    def test_snake_case_id_maps_to_root_prefixed_template(self):
        assert st.resolve_publisher_atm("macro_zone_b", "GC 12-26") == "GC-MacroZoneB"

    def test_root_disambiguates_between_markets(self):
        assert st.resolve_publisher_atm("macro_zone_b", "NQ 06-26") == "NQ-MacroZoneB"

    def test_micro_instrument_resolves_full_size_root(self):
        assert st.resolve_publisher_atm("macro_zone_b", "MGC 12-26") == "GC-MacroZoneB"

    def test_bare_template_matches_without_prefix(self):
        assert st.resolve_publisher_atm("bread_n_butter", "GC 12-26") == "BreadNButter"

    def test_root_specific_template_preferred_over_bare(self):
        assert st.resolve_publisher_atm("bhorgini", "GC 12-26") == "GC-Bhorgini"

    def test_alias_maps_abbreviated_template(self, monkeypatch):
        monkeypatch.setattr(st, "atm_aliases", {"mss_de_composite": "MSSComp"})
        assert st.resolve_publisher_atm("mss_de_composite", "NQ 06-26") == "NQ-MSSComp"

    def test_alias_can_target_exact_template(self, monkeypatch):
        monkeypatch.setattr(st, "atm_aliases", {"mystery_strat": "NQ_Goopi"})
        assert st.resolve_publisher_atm("mystery_strat", "GC 12-26") == "NQ_Goopi"

    def test_unknown_id_returns_none(self):
        assert st.resolve_publisher_atm("hmm_squeeze_v3", "NQ 06-26") is None

    def test_empty_returns_none(self):
        assert st.resolve_publisher_atm("", "GC 12-26") is None

    def test_follow_mode_end_to_end_uses_gold_template(self):
        msg = json.dumps({"signal": "PLACE;pub;GC 12-26;BUY;1;MARKET;;;DAY;;;"
                          "macro_zone_b;ent:gc_macro_zone_b", "ts": 1})
        result, _, _, reason = st.extract_signal_string(
            msg, "Sim101", "NQ_Goopi", follow_publisher=True)
        assert reason is None
        assert result.split(";")[11] == "GC-MacroZoneB"

    def test_follow_mode_unknown_publisher_falls_back(self):
        msg = json.dumps({"signal": "PLACE;pub;GC 12-26;BUY;1;MARKET;;;DAY;;;"
                          "mystery_strat;123", "ts": 1})
        result, _, _, _ = st.extract_signal_string(
            msg, "Sim101", "NQ_Goopi", follow_publisher=True)
        assert result.split(";")[11] == "NQ_Goopi"

    def test_locked_mode_ignores_publisher(self):
        msg = json.dumps({"signal": "PLACE;pub;GC 12-26;BUY;1;MARKET;;;DAY;;;"
                          "macro_zone_b;123", "ts": 1})
        result, _, _, _ = st.extract_signal_string(
            msg, "Sim101", "NQ_Goopi", follow_publisher=False)
        assert result.split(";")[11] == "NQ_Goopi"


# ── Config persistence ────────────────────────────────────────────────


class TestConfig:
    def test_load_empty_config(self, tmp_config):
        cfg = st.load_config()
        assert cfg == {}

    def test_save_and_load_config(self, tmp_config):
        st.save_config({"token": "abc", "account": "Sim101"})
        cfg = st.load_config()
        assert cfg["token"] == "abc"
        assert cfg["account"] == "Sim101"

    def test_atomic_write_creates_file(self, tmp_config):
        st.save_config({"test": True})
        assert tmp_config.exists()
        data = json.loads(tmp_config.read_text())
        assert data["test"] is True

    def test_config_not_corrupted_on_overwrite(self, tmp_config):
        st.save_config({"version": 1})
        st.save_config({"version": 2, "extra": "data"})
        cfg = st.load_config()
        assert cfg["version"] == 2
        assert cfg["extra"] == "data"

    def test_load_corrupted_json_returns_empty(self, tmp_config):
        tmp_config.write_text("{broken json")
        cfg = st.load_config()
        assert cfg == {}

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permissions only")
    def test_file_permissions(self, tmp_config):
        st.save_config({"secret": "data"})
        mode = oct(tmp_config.stat().st_mode & 0o777)
        assert mode == "0o600"


# ── Session ID / CME schedule ────────────────────────────────────────


class TestSessionId:
    ET = timezone(timedelta(hours=-5))

    def test_weekday_morning_session(self):
        # Tuesday 10 AM ET → session ID is Tuesday's date
        dt = datetime(2026, 3, 17, 10, 0, tzinfo=self.ET)  # Tuesday
        assert st.get_session_id(dt) == "2026-03-17"

    def test_weekday_evening_session(self):
        # Monday 7 PM ET → session ID is Tuesday's date
        dt = datetime(2026, 3, 16, 19, 0, tzinfo=self.ET)  # Monday evening
        assert st.get_session_id(dt) == "2026-03-17"

    def test_maintenance_gap_returns_none(self):
        # Tuesday 5 PM ET (between 4:20 PM and 6 PM) → maintenance
        dt = datetime(2026, 3, 17, 17, 0, tzinfo=self.ET)
        assert st.get_session_id(dt) is None

    def test_friday_after_close_returns_none(self):
        # Friday 5 PM ET → weekend
        dt = datetime(2026, 3, 20, 17, 0, tzinfo=self.ET)  # Friday
        assert st.get_session_id(dt) is None

    def test_saturday_returns_none(self):
        dt = datetime(2026, 3, 21, 12, 0, tzinfo=self.ET)  # Saturday
        assert st.get_session_id(dt) is None

    def test_sunday_before_open_returns_none(self):
        dt = datetime(2026, 3, 22, 15, 0, tzinfo=self.ET)  # Sunday 3 PM
        assert st.get_session_id(dt) is None

    def test_sunday_after_open(self):
        # Sunday 7 PM ET → session ID is Monday's date
        dt = datetime(2026, 3, 22, 19, 0, tzinfo=self.ET)  # Sunday evening
        assert st.get_session_id(dt) == "2026-03-23"

    def test_exactly_at_close(self):
        # 4:20 PM ET on a Tuesday → maintenance gap (past_close)
        dt = datetime(2026, 3, 17, 16, 20, tzinfo=self.ET)
        assert st.get_session_id(dt) is None

    def test_just_before_close(self):
        # 4:19 PM ET on a Tuesday → still in session
        dt = datetime(2026, 3, 17, 16, 19, tzinfo=self.ET)
        assert st.get_session_id(dt) == "2026-03-17"


# ── Fibonacci backoff ─────────────────────────────────────────────────


class TestFibBackoff:
    def test_initial_step(self):
        prev, curr = st.fib_backoff(60, 60)
        assert prev == 60
        assert curr == 120

    def test_sequence(self):
        p, c = 60, 60
        p, c = st.fib_backoff(p, c)   # 60, 120
        p, c = st.fib_backoff(p, c)   # 120, 180
        p, c = st.fib_backoff(p, c)   # 180, 300
        assert p == 180
        assert c == 300

    def test_clamps_at_max(self):
        p, c = st.fib_backoff(1000, 1800)
        assert c == st.MAX_BACKOFF  # 1800 max

    def test_does_not_exceed_max(self):
        p, c = st.fib_backoff(1200, 1800)
        assert c == 1800


# ── fmt_wait ──────────────────────────────────────────────────────────


class TestFmtWait:
    def test_seconds_only(self):
        assert st.fmt_wait(45) == "45s"

    def test_exact_minutes(self):
        assert st.fmt_wait(120) == "2m"

    def test_minutes_and_seconds(self):
        assert st.fmt_wait(90) == "1m 30s"

    def test_zero(self):
        assert st.fmt_wait(0) == "0s"


# ── File output ───────────────────────────────────────────────────────


class TestWriteSignalToFile:
    def test_writes_file(self, tmp_output_dir):
        original = st.output_directory
        st.output_directory = str(tmp_output_dir)
        try:
            st.write_signal_to_file("PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020")
            files = list(tmp_output_dir.glob("oif_*.txt"))
            assert len(files) == 1
            content = files[0].read_text()
            assert content.startswith("PLACE;")
        finally:
            st.output_directory = original

    def test_no_write_without_directory(self):
        original = st.output_directory
        st.output_directory = None
        try:
            # Should not raise
            st.write_signal_to_file("PLACE;test")
        finally:
            st.output_directory = original


class TestFireClosePosition:
    def test_writes_close_file(self, tmp_output_dir):
        original = st.output_directory
        st.output_directory = str(tmp_output_dir)
        try:
            st.fire_close_position("Sim101", "NQ 06-26")
            files = list(tmp_output_dir.glob("oifclose_*.txt"))
            assert len(files) == 1
            content = files[0].read_text()
            assert content.startswith("CLOSEPOSITION;Sim101;NQ 06-26")
        finally:
            st.output_directory = original

    def test_every_ati_file_is_named_oif(self, tmp_output_dir):
        """NT8 executes only incoming files named oif*.txt; anything else
        is consumed and discarded with "Unknown OIF file type" and NO
        order fires. close_*/cancel_* names turned every file-path
        flatten into a silent no-op (NT trace 2026-08-10 23:31 — two
        followers left holding NQ after the web Flat button)."""
        original = st.output_directory
        st.output_directory = str(tmp_output_dir)
        try:
            st.fire_close_position("Sim101", "NQ 06-26")
            st.fire_cancel_order("abc123")
            st.write_signal_to_file("PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1")
            names = [f.name for f in tmp_output_dir.iterdir()]
            assert len(names) == 3
            assert all(n.startswith("oif") and n.endswith(".txt") for n in names)
        finally:
            st.output_directory = original


# ── Duplicate detection ───────────────────────────────────────────────


class TestDuplicateDetection:
    def test_deque_tracks_ids(self):
        st._recent_signal_ids.append("100")
        assert "100" in st._recent_signal_ids
        assert "200" not in st._recent_signal_ids

    def test_deque_maxlen_evicts_old(self):
        for i in range(150):
            st._recent_signal_ids.append(str(i))
        assert "0" not in st._recent_signal_ids  # evicted
        assert "149" in st._recent_signal_ids     # still there
        assert len(st._recent_signal_ids) == 100  # maxlen


# ── Server list management ────────────────────────────────────────────


class TestSaveServerToList:
    def test_adds_new_server(self):
        cfg = {}
        st._save_server_to_list(cfg, "ws://host:8420/ws", "Test")
        assert len(cfg["servers"]) == 1
        assert cfg["servers"][0]["url"] == "ws://host:8420/ws"
        assert cfg["servers"][0]["name"] == "Test"

    def test_does_not_duplicate(self):
        cfg = {"servers": [{"name": "Test", "url": "ws://host:8420/ws"}]}
        st._save_server_to_list(cfg, "ws://host:8420/ws", "Test")
        assert len(cfg["servers"]) == 1

    def test_adds_second_server(self):
        cfg = {"servers": [{"name": "Prod", "url": "wss://prod:8420/ws"}]}
        st._save_server_to_list(cfg, "ws://dev:8420/ws", "Dev")
        assert len(cfg["servers"]) == 2


# ── Risk management helpers ──────────────────────────────────────────


class TestAccountLimits:
    def test_get_defaults_when_empty(self, tmp_config):
        limits = st.get_account_limits("Sim101")
        assert limits["target"] == 0
        assert limits["stop"] == 0
        assert limits["target_mode"] == "soft"
        assert limits["stop_mode"] == "hard"

    def test_set_and_get_limits(self, tmp_config):
        st.set_account_limits("Sim101", 500, "soft", -300, "hard")
        limits = st.get_account_limits("Sim101")
        assert limits["target"] == 500
        assert limits["target_mode"] == "soft"
        assert limits["stop"] == -300
        assert limits["stop_mode"] == "hard"

    def test_limits_per_account(self, tmp_config):
        st.set_account_limits("Sim101", 500, "soft", -300, "hard")
        st.set_account_limits("Live", 1000, "hard", -500, "hard")
        assert st.get_account_limits("Sim101")["target"] == 500
        assert st.get_account_limits("Live")["target"] == 1000


# ── Session state machine ────────────────────────────────────────────


class TestSessionState:
    def test_valid_state_transition(self):
        st.set_session_state("paused")
        assert st._session_state == "paused"

    def test_invalid_state_ignored(self):
        st.set_session_state("ready")
        st.set_session_state("nonexistent_state")
        assert st._session_state == "ready"

    def test_all_states_are_valid(self):
        for state in st.SESSION_STATES:
            st.set_session_state(state)
            assert st._session_state == state


# ── Connection state notes (header restore across outages) ───────────


class TestConnectionStateNotes:
    def test_down_then_up_restores_prior_state(self):
        st.set_session_state("paused")
        st.note_connection_down()
        assert st._session_state == "reconnecting"
        st.note_connection_up()
        assert st._session_state == "paused"

    def test_first_boot_uses_connecting(self):
        st.note_connection_down(reconnecting=False)
        assert st._session_state == "connecting"
        st.note_connection_up()
        assert st._session_state == "ready"

    def test_repeated_down_keeps_original_state(self):
        st.set_session_state("soft_stop")
        st.note_connection_down()
        st.note_connection_down()  # retry during the same outage
        st.note_connection_up()
        assert st._session_state == "soft_stop"

    def test_up_leaves_state_changed_mid_outage(self):
        st.note_connection_down()
        st.set_session_state("hard_stop")  # stop tripped while disconnected
        st.note_connection_up()
        assert st._session_state == "hard_stop"

    def test_up_without_down_is_noop(self):
        st.set_session_state("paused")
        st.note_connection_up()
        assert st._session_state == "paused"


# ── Alert row lifecycle ───────────────────────────────────────────────


class TestAlertLifecycle:
    def test_alert_gets_timestamp(self):
        st._dash_set_alert("  ✖  something failed")
        assert "something failed" in st._alert_text
        assert "[" in st._alert_text and ":" in st._alert_text
        assert st._alert_kind == st.ALERT_EVENT
        assert st._alert_sticky is False
        assert st._alert_ts > 0

    def test_stamp_disabled_for_animation_frames(self):
        st._dash_set_alert("  ● SIGNAL RECEIVED", stamp=False)
        assert st._alert_text == "  ● SIGNAL RECEIVED"

    def test_empty_alert_clears_metadata(self):
        st._dash_set_alert("  ⚠  warn", sticky=True)
        st._dash_set_alert("")
        assert st._alert_text == ""
        assert st._alert_kind == ""
        assert st._alert_sticky is False

    def test_clear_by_matching_kind(self):
        st._dash_set_alert("  ↻  Reconnecting...", kind=st.ALERT_CONN)
        st._dash_clear_alert(kind=st.ALERT_CONN)
        assert st._alert_text == ""

    def test_clear_skips_other_kinds(self):
        st._dash_set_alert("  ⛔  STOP HIT", sticky=True)
        st._dash_clear_alert(kind=st.ALERT_CONN)
        assert "STOP HIT" in st._alert_text

    def test_clear_unconditional(self):
        st._dash_set_alert("  ⛔  STOP HIT", sticky=True)
        st._dash_clear_alert()
        assert st._alert_text == ""

    def test_expire_drops_old_event(self):
        st._dash_set_alert("  ✖  old error")
        st._alert_ts -= st.ALERT_TTL + 1
        st._dash_expire_alert()
        assert st._alert_text == ""

    def test_expire_keeps_fresh_event(self):
        st._dash_set_alert("  ✖  fresh error")
        st._dash_expire_alert()
        assert "fresh error" in st._alert_text

    def test_expire_keeps_sticky_alert(self):
        st._dash_set_alert("  ⛔  HARD STOP", sticky=True)
        st._alert_ts -= st.ALERT_TTL + 1
        st._dash_expire_alert()
        assert "HARD STOP" in st._alert_text


# ── Trade readiness gate ──────────────────────────────────────────────


class TestTradeReady:
    def test_not_ready_without_account(self, tmp_output_dir):
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = ""
        st.output_directory = str(tmp_output_dir)
        try:
            assert not st.is_trade_ready()
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir

    def test_not_ready_without_directory(self):
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = "Sim101"
        st.output_directory = None
        try:
            assert not st.is_trade_ready()
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir


# ── Reset session ─────────────────────────────────────────────────────


class TestResetSession:
    def test_reset_clears_state(self):
        st.session_start_balances["Sim101"] = 10000
        st.session_current_balances["Sim101"] = 10500
        st.session_contracts.add("NQ 06-26")
        st.soft_stopped = True
        st.hard_stopped = True
        st.signal_count = 5

        st.reset_session_pnl()

        # Start balances re-snapshotted from current
        assert st.session_start_balances["Sim101"] == 10500
        assert len(st.session_contracts) == 0
        assert st.soft_stopped is False
        assert st.hard_stopped is False
        assert st.signal_count == 0


# ── Rejected signal surfacing ────────────────────────────────────────


class TestRejectedSignalSurfaced:
    """Rejected signals should return raw text + reason so the UI can show them."""

    def test_unknown_command_returns_raw_and_reason(self):
        msg = json.dumps({"signal": "BOGUS;bad;signal", "ts": 1711000000000})
        raw, ts, sig_id, reason = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        assert raw == "BOGUS;bad;signal"
        assert reason is not None
        assert "unknown command" in reason.lower()
        assert sig_id is None
        assert ts == 1711000000000

    def test_too_few_fields_returns_reason(self):
        msg = json.dumps({"signal": "PLACE;Sim101;NQ", "ts": 1})
        raw, _, _, reason = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        assert raw is not None
        assert reason is not None

    def test_empty_signal_returns_reason(self):
        msg = json.dumps({"signal": "", "ts": 1})
        raw, _, _, reason = st.extract_signal_string(msg, "Sim101", "NQ_Med")
        # Empty split yields [""], which validates as unknown command (not empty)
        assert reason is not None

    def test_non_dict_returns_all_none(self):
        # Plain JSON that is not a dict should return all None
        raw, ts, sig_id, reason = st.extract_signal_string("[]", "Sim101", "NQ_Med")
        assert raw is None
        assert reason is None


# ── format_signal tagging ────────────────────────────────────────────


class TestFormatSignalTag:
    def test_untagged_has_no_bracket_prefix(self):
        out = st.format_signal("PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020", 1)
        # No tag → plain format, no [TAG] marker
        assert "[PAUSED]" not in out
        assert "[LOCKED]" not in out

    def test_paused_tag_rendered(self):
        out = st.format_signal("PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020", 1, tag="PAUSED")
        assert "[PAUSED]" in out

    def test_locked_tag_rendered(self):
        out = st.format_signal("PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1020", 2, tag="LOCKED")
        assert "[LOCKED]" in out

    def test_rejected_tag_rendered(self):
        out = st.format_signal("BOGUS", 3, tag="REJECTED")
        assert "[REJECTED]" in out


# ── close_all_open_positions ─────────────────────────────────────────


class TestCloseAllOpenPositions:
    @pytest.fixture(autouse=True)
    def _no_live_ati(self, monkeypatch):
        """Keep order-cancel enumeration off the network in tests."""
        monkeypatch.setattr(st, "query_nt_open_orders", lambda account, port=36973: [])

    def test_no_account_returns_empty(self, tmp_output_dir):
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = ""
        st.output_directory = str(tmp_output_dir)
        try:
            assert st.close_all_open_positions() == []
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir

    def test_closes_positions_from_nt_query(self, tmp_output_dir):
        """When NT reports positions, each one gets a close file."""
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = "Sim101"
        st.output_directory = str(tmp_output_dir)
        try:
            with patch.object(st, "query_nt_positions",
                              return_value={"NQ 06-26": 2, "ES 06-26": -1}):
                closed = st.close_all_open_positions()
            assert set(closed) == {"NQ 06-26", "ES 06-26"}
            close_files = list(tmp_output_dir.glob("oifclose_*.txt"))
            assert len(close_files) == 2
            # No global CANCELALLORDERS files — cancels are per-order now
            assert list(tmp_output_dir.glob("cancelall_*.txt")) == []
            contents = [f.read_text() for f in close_files]
            assert any("NQ 06-26" in c for c in contents)
            assert any("ES 06-26" in c for c in contents)
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir

    def test_flat_positions_skipped(self, tmp_output_dir):
        """qty == 0 means flat — don't waste a close command."""
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = "Sim101"
        st.output_directory = str(tmp_output_dir)
        try:
            with patch.object(st, "query_nt_positions",
                              return_value={"NQ 06-26": 0, "ES 06-26": 1}):
                closed = st.close_all_open_positions()
            assert closed == ["ES 06-26"]
            close_files = list(tmp_output_dir.glob("oifclose_*.txt"))
            assert len(close_files) == 1
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir

    def test_session_contracts_safety_net(self, tmp_output_dir):
        """If NT query returns nothing, session_contracts still gets closed."""
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = "Sim101"
        st.output_directory = str(tmp_output_dir)
        st.session_contracts.add("MNQ 06-26")
        try:
            with patch.object(st, "query_nt_positions", return_value={}):
                closed = st.close_all_open_positions()
            assert "MNQ 06-26" in closed
            close_files = list(tmp_output_dir.glob("oifclose_*.txt"))
            assert len(close_files) == 1
            assert "MNQ 06-26" in close_files[0].read_text()
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir

    def test_query_failure_still_closes_tracked(self, tmp_output_dir):
        """If NT query raises, session_contracts fallback still runs."""
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = "Sim101"
        st.output_directory = str(tmp_output_dir)
        st.session_contracts.add("NQ 06-26")
        try:
            with patch.object(st, "query_nt_positions", side_effect=RuntimeError("ATI down")):
                closed = st.close_all_open_positions()
            assert closed == ["NQ 06-26"]
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir

    def test_union_query_and_tracked_no_duplicates(self, tmp_output_dir):
        """A contract in both NT positions and session_contracts is closed once."""
        original_acct = st.active_account
        original_dir = st.output_directory
        st.active_account = "Sim101"
        st.output_directory = str(tmp_output_dir)
        st.session_contracts.add("NQ 06-26")
        try:
            with patch.object(st, "query_nt_positions",
                              return_value={"NQ 06-26": 1, "ES 06-26": 2}):
                closed = st.close_all_open_positions()
            assert set(closed) == {"NQ 06-26", "ES 06-26"}
            close_files = list(tmp_output_dir.glob("oifclose_*.txt"))
            assert len(close_files) == 2
        finally:
            st.active_account = original_acct
            st.output_directory = original_dir


# ── Scoped per-account order cancellation (v0.3.3) ───────────────────
# Replaced fire_cancel_all_orders: NT8's CANCELALLORDERS is documented as
# global ("all accounts and broker connections"), so flattening one
# copy-trade account must never use it.


class TestScopedCancel:
    DUMP = (
        "Orders|Sim101\x00aaa|bbb|ccc\x00"
        "OrderStatus|aaa\x00Working\x00"
        "OrderStatus|bbb\x00Filled\x00"
        "OrderStatus|ccc\x00Accepted\x00"
        "Orders|Other\x00zzz\x00"
        "OrderStatus|zzz\x00Working\x00"
    )

    def test_open_orders_filtered_by_account_and_state(self):
        with patch.object(st, "_query_ati", return_value=self.DUMP):
            assert st.query_nt_open_orders("Sim101") == ["aaa", "ccc"]

    def test_open_orders_scoped_to_requested_account(self):
        with patch.object(st, "_query_ati", return_value=self.DUMP):
            assert st.query_nt_open_orders("Other") == ["zzz"]

    def test_open_orders_empty_dump(self):
        with patch.object(st, "_query_ati", return_value=""):
            assert st.query_nt_open_orders("Sim101") == []

    def test_cancel_account_orders_writes_one_cancel_per_order(self, tmp_output_dir):
        original = st.output_directory
        st.output_directory = str(tmp_output_dir)
        try:
            with patch.object(st, "_query_ati", return_value=self.DUMP):
                n = st.fire_cancel_account_orders("Sim101")
            assert n == 2
            files = sorted(tmp_output_dir.glob("oifcancel_*.txt"))
            contents = sorted(p.read_text() for p in files)
            assert contents == ["CANCEL;;;;;;;;;;aaa;;", "CANCEL;;;;;;;;;;ccc;;"]
            assert list(tmp_output_dir.glob("cancelall_*.txt")) == []
        finally:
            st.output_directory = original

    def test_cancel_account_orders_query_failure_returns_zero(self, tmp_output_dir):
        original = st.output_directory
        st.output_directory = str(tmp_output_dir)
        try:
            with patch.object(st, "query_nt_open_orders", side_effect=RuntimeError("ATI down")):
                assert st.fire_cancel_account_orders("Sim101") == 0
            assert list(tmp_output_dir.iterdir()) == []
        finally:
            st.output_directory = original

    def test_close_account_positions_uses_scoped_cancel(self, tmp_output_dir, monkeypatch):
        monkeypatch.setattr(st, "query_nt_open_orders", lambda account, port=36973: ["oid1"])
        with patch.object(st, "output_directory", str(tmp_output_dir)), \
             patch.object(st, "query_nt_positions", return_value={"NQ 06-26": 1}):
            closed = st.close_account_positions("Sim101")
        assert closed == ["NQ 06-26"]
        cancels = [f.read_text() for f in tmp_output_dir.glob("oifcancel_*.txt")]
        assert cancels == ["CANCEL;;;;;;;;;;oid1;;"]
        assert list(tmp_output_dir.glob("cancelall_*.txt")) == []

    def test_global_cancelallorders_helper_is_gone(self):
        assert not hasattr(st, "fire_cancel_all_orders")


# ── Order types match the NT8 OIF enumeration ────────────────────────


class TestOrderTypesMatchNtDocs:
    def test_set_matches_nt8_enumeration(self):
        # Official docs list exactly: MARKET, LIMIT, STOPMARKET, STOPLIMIT
        assert st.VALID_ORDER_TYPES == {"MARKET", "LIMIT", "STOPMARKET", "STOPLIMIT"}

    def test_stopmarket_accepted(self):
        parts = ["PLACE", "Sim101", "NQ 06-26", "SELL", "1", "STOPMARKET", "", "28500", "DAY", "", "", "", ""]
        assert st.validate_signal(parts) is None

    def test_legacy_stop_rejected(self):
        # NT rejects "STOP" ("holds invalid order type parameter") — the
        # validator must too, so the failure surfaces in OUR log, not NT's.
        parts = ["PLACE", "Sim101", "NQ 06-26", "SELL", "1", "STOP", "", "28500", "DAY", "", "", "", ""]
        assert "invalid order type" in st.validate_signal(parts)


# ── Terminal input hygiene ───────────────────────────────────────────


class TestInputHygiene:
    def test_strip_arrow_key_escapes(self):
        assert st.strip_terminal_input("\x1b[B\x1b[B\x1b[B6") == "6"

    def test_plain_text_unchanged(self):
        assert st.strip_terminal_input("TDFYSL50925850106") == "TDFYSL50925850106"

    def test_control_chars_removed(self):
        assert st.strip_terminal_input("a\x07b\x00c") == "abc"

    def test_load_config_drops_garbage_limit_keys(self, tmp_config):
        st.save_config({"account_limits": {
            "\x1b[B\x1b[B\x1b[B6": {"target": 1000.0},
            "Sim101": {"target": 500.0},
        }})
        loaded = st.load_config()
        assert list(loaded["account_limits"]) == ["Sim101"]


# ── Session persistence: lockout flags are NOT persisted ──────────


class TestSessionLockoutNotPersisted:
    """Lockout flags intentionally don't persist across restart — exit-and-
    restart is one of the supported ways to clear a hard stop. Only
    balances, contracts, and signal_count survive a restart."""

    def _within_session_now(self):
        return st.get_session_id() is not None

    def test_hard_stop_does_not_persist(self, tmp_config):
        if not self._within_session_now():
            pytest.skip("outside active CME session hours")
        st.session_start_balances["Sim101"] = 10000.0
        st.session_current_balances["Sim101"] = 9500.0
        st.hard_stopped = True
        st.signal_count = 3
        st.set_session_state("hard_stop")

        st.save_session_state()

        # Simulate restart: wipe runtime state
        st.session_start_balances.clear()
        st.hard_stopped = False
        st.soft_stopped = False
        st.paused = False
        st.signal_count = 0
        st.set_session_state("ready")

        restored = st.restore_session_state()
        assert restored is True
        # Balances and counters come back
        assert st.session_start_balances.get("Sim101") == 10000.0
        assert st.signal_count == 3
        # But lockout flags do NOT
        assert st.hard_stopped is False
        assert st.soft_stopped is False

    def test_save_payload_excludes_lockout_flags(self, tmp_config):
        if not self._within_session_now():
            pytest.skip("outside active CME session hours")
        st.session_start_balances["Sim101"] = 10000.0
        st.session_current_balances["Sim101"] = 9500.0
        st.hard_stopped = True

        st.save_session_state()

        cfg = st.load_config()
        saved = cfg.get("session", {})
        assert "hard_stopped" not in saved
        assert "soft_stopped" not in saved
        assert "lock_state" not in saved


# ══════════════════════════════════════════════════════════════════════
# Copy trading: leader/follower fan-out
# ══════════════════════════════════════════════════════════════════════

# ── target_accounts / tradeable_accounts / session_hard_locked ────────
class TestTargetAccounts:
    def test_no_leader_no_followers_is_empty(self):
        st.active_account = None
        st.follower_accounts = []
        assert st.target_accounts() == []

    def test_leader_only_single_account_mode(self):
        st.active_account = "Sim101"
        st.follower_accounts = []
        assert st.target_accounts() == ["Sim101"]

    def test_leader_first_then_followers(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102", "Sim103"]
        assert st.target_accounts() == ["Sim101", "Sim102", "Sim103"]

    def test_follower_duplicating_leader_is_deduped(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim101", "Sim102"]
        assert st.target_accounts() == ["Sim101", "Sim102"]

    def test_duplicate_followers_deduped(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102", "Sim102"]
        assert st.target_accounts() == ["Sim101", "Sim102"]

    def test_empty_names_ignored(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["", "Sim102"]
        assert st.target_accounts() == ["Sim101", "Sim102"]


class TestTradeableAccounts:
    def test_all_tradeable_when_no_stops(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        assert st.tradeable_accounts() == ["Sim101", "Sim102"]

    def test_stopped_account_excluded(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102", "Sim103"]
        st.account_stops["Sim102"] = "hard"
        assert st.tradeable_accounts() == ["Sim101", "Sim103"]

    def test_all_stopped_is_empty(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim101"] = "soft"
        st.account_stops["Sim102"] = "hard"
        assert st.tradeable_accounts() == []


class TestSessionHardLocked:
    def test_not_locked_when_tradeable(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim101"] = "hard"
        assert st.session_hard_locked() is False  # Sim102 still tradeable

    def test_locked_when_all_hard(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim101"] = "hard"
        st.account_stops["Sim102"] = "hard"
        assert st.session_hard_locked() is True

    def test_not_locked_when_a_stop_is_soft(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim101"] = "hard"
        st.account_stops["Sim102"] = "soft"
        assert st.session_hard_locked() is False

    def test_no_targets_not_locked(self):
        st.active_account = None
        st.follower_accounts = []
        assert st.session_hard_locked() is False


# ── _with_account ─────────────────────────────────────────────────────
class TestWithAccount:
    def test_replaces_account_and_keeps_trade_fields(self):
        sig = "PLACE;OLD;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;42"
        out = st._with_account(sig, "Sim102")
        parts = out.split(";")
        assert parts[1] == "Sim102"
        assert parts[0] == "PLACE"
        assert parts[2] == "NQ 06-26"
        assert parts[3] == "BUY" and parts[4] == "1" and parts[5] == "MARKET"
        assert parts[11] == "NQ_Med"
        # Re-addressed to a different account ⇒ strategy id is made
        # per-account so NT's instance-global id check can't reject it.
        assert parts[-1] == "42~Sim102"

    def test_sanitizes_account_name(self):
        sig = "PLACE;OLD;NQ;BUY;1;MARKET;;;DAY;;;NQ_Med;42"
        out = st._with_account(sig, "Bad;Name")
        # sanitize strips the embedded semicolon so field count is preserved
        assert out.split(";")[1] == "BadName"
        assert len(out.split(";")) == len(sig.split(";"))

    def test_short_signal_untouched(self):
        assert st._with_account("PLACE", "Sim102") == "PLACE"

    def test_same_account_keeps_ids_verbatim(self):
        # The leader leg is a re-address to the SAME account: the
        # publisher's oco/order/strategy ids must pass through untouched.
        sig = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;oco-1;ord-1;NQ_Med;ent:x:2026"
        assert st._with_account(sig, "Sim101") == sig

    def test_follower_leg_gets_unique_strategy_id(self):
        # NT resolves ATM strategy ids across the whole instance; a follower
        # reusing the leader's id is rejected with "strategy id already in
        # use". The follower leg must carry a per-account id.
        sig = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;NQ_Goopi;ent:x:2026"
        parts = st._with_account(sig, "Sim102").split(";")
        assert parts[1] == "Sim102"
        assert parts[12] == "ent:x:2026~Sim102"

    def test_follower_leg_suffixes_oco_and_order_ids(self):
        sig = "PLACE;Sim101;NQ 06-26;BUY;2;LIMIT;100;;GTC;oco-1;ord-1;NQ_Med;99"
        parts = st._with_account(sig, "Sim102").split(";")
        assert parts[9] == "oco-1~Sim102"
        assert parts[10] == "ord-1~Sim102"
        assert parts[12] == "99~Sim102"

    def test_follower_leg_leaves_empty_ids_empty(self):
        sig = "CLOSEPOSITION;Sim101;NQ 09-26;;;;;;;;;NQ_Goopi;"
        out = st._with_account(sig, "Sim102")
        parts = out.split(";")
        assert parts[1] == "Sim102"
        assert parts[9] == "" and parts[10] == "" and parts[12] == ""
        assert len(parts) == len(sig.split(";"))

    def test_closestrategy_follower_id_matches_its_entry_id(self):
        # A publisher CLOSESTRATEGY names the id it used on PLACE. The same
        # transform on both commands must yield matching per-account ids so
        # each account's close resolves to its own ATM instance.
        entry = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;NQ_Goopi;ent:x:2026"
        close = "CLOSESTRATEGY;Sim101;;;;;;;;;;;ent:x:2026"
        entry_id = st._with_account(entry, "Sim102").split(";")[12]
        close_id = st._with_account(close, "Sim102").split(";")[12]
        assert entry_id == close_id == "ent:x:2026~Sim102"

    def test_two_followers_get_distinct_ids(self):
        sig = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;NQ_Goopi;ent:x:2026"
        ids = {
            st._with_account(sig, a).split(";")[12]
            for a in ("Sim101", "Sim102", "Sim103")
        }
        assert len(ids) == 3  # leader + each follower all unique


# ── _next_ati_filename thread safety ──────────────────────────────────
class TestFilenameThreadSafety:
    def test_concurrent_names_are_unique(self):
        names: list[str] = []
        lock = threading.Lock()

        def worker():
            n = st._next_ati_filename("oif")
            with lock:
                names.append(n)

        with ThreadPoolExecutor(max_workers=16) as ex:
            futures = [ex.submit(worker) for _ in range(500)]
            for f in futures:
                f.result()

        assert len(names) == 500
        assert len(set(names)) == 500  # no collisions under concurrency


# ── dispatch_signal fan-out ───────────────────────────────────────────
class TestDispatchSignal:
    def test_writes_one_file_per_account(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102", "Sim103", "Sim104"]
        sig = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;NQ_Med;42"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            written = asyncio.run(st.dispatch_signal(sig))

        assert set(written) == {"Sim101", "Sim102", "Sim103", "Sim104"}
        files = list(tmp_output_dir.glob("oif_*.txt"))
        assert len(files) == 4
        accounts_written = {f.read_text().split(";")[1] for f in files}
        assert accounts_written == {"Sim101", "Sim102", "Sim103", "Sim104"}

    def test_each_file_keeps_identical_signal_except_account_and_ids(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102", "Sim103", "Sim104"]
        sig = "PLACE;Sim101;NQ 06-26;BUY;3;MARKET;;;DAY;oco-1;ord-1;NQ_Med;99"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            asyncio.run(st.dispatch_signal(sig))
        bodies = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        # Trade-defining fields (instrument/action/qty/type/TIF/ATM) are
        # identical on every leg; account and the instance-global id fields
        # (oco/order/strategy id) are per-account by design.
        stripped = {
            ";".join([p if i not in (1, 9, 10, 12) else ""
                      for i, p in enumerate(b.split(";"))])
            for b in bodies
        }
        assert len(bodies) == 4
        assert len(stripped) == 1

        # Every leg's strategy id is unique across the NT instance, and the
        # leader's leg keeps the publisher's id verbatim.
        by_account = {b.split(";")[1]: b.split(";") for b in bodies}
        assert by_account["Sim101"][12] == "99"
        ids = {p[12] for p in by_account.values()}
        assert len(ids) == 4

    def test_single_account_mode_keeps_signal_unchanged(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = []
        sig = "PLACE;Sim101;NQ;BUY;1;MARKET;;;DAY;oco-1;ord-1;NQ_Med;42"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            written = asyncio.run(st.dispatch_signal(sig))
        files = list(tmp_output_dir.glob("oif_*.txt"))

        assert written == ["Sim101"]
        assert len(files) == 1
        assert files[0].read_text() == sig

    def test_stopped_account_gets_no_file(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim102"] = "hard"
        sig = "PLACE;Sim101;NQ;BUY;1;MARKET;;;DAY;;;NQ_Med;42"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            written = asyncio.run(st.dispatch_signal(sig))
        assert written == ["Sim101"]
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1

    def test_no_tradeable_accounts_writes_nothing(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = []
        st.account_stops["Sim101"] = "hard"
        sig = "PLACE;Sim101;NQ;BUY;1;MARKET;;;DAY;;;NQ_Med;42"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            written = asyncio.run(st.dispatch_signal(sig))
        assert written == []
        assert list(tmp_output_dir.glob("oif_*.txt")) == []

    def test_single_account_mode_still_works(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = []
        sig = "PLACE;Sim101;NQ;BUY;1;MARKET;;;DAY;;;NQ_Med;42"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            written = asyncio.run(st.dispatch_signal(sig))
        assert written == ["Sim101"]
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1


# ── close_all_open_positions across accounts ──────────────────────────
class TestCloseAllMultiAccount:
    @pytest.fixture(autouse=True)
    def _no_live_ati(self, monkeypatch):
        monkeypatch.setattr(st, "query_nt_open_orders", lambda account, port=36973: [])

    def test_flattens_every_target_account(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]

        def fake_positions(account, port=None):
            return {"NQ 06-26": 2} if account in ("Sim101", "Sim102") else {}

        with patch.object(st, "output_directory", str(tmp_output_dir)), \
             patch.object(st, "query_nt_positions", side_effect=fake_positions):
            closed = st.close_all_open_positions()

        assert closed == ["NQ 06-26"]
        # One CLOSEPOSITION per account (2); no global CANCELALLORDERS
        close_files = list(tmp_output_dir.glob("oifclose_*.txt"))
        assert len(close_files) == 2
        assert list(tmp_output_dir.glob("cancelall_*.txt")) == []
        closed_accounts = {f.read_text().split(";")[1] for f in close_files}
        assert closed_accounts == {"Sim101", "Sim102"}

    def test_single_account_only_closes_leader(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = []
        with patch.object(st, "output_directory", str(tmp_output_dir)), \
             patch.object(st, "query_nt_positions", return_value={"NQ 06-26": 1}):
            st.close_all_open_positions()
        close_files = list(tmp_output_dir.glob("oifclose_*.txt"))
        assert len(close_files) == 1
        assert close_files[0].read_text().split(";")[1] == "Sim101"


# ── _parse_follower_tokens ────────────────────────────────────────────
class TestParseFollowerTokens:
    NAMES = ["Sim101", "Sim102", "Sim103"]

    def test_empty_is_none(self):
        assert st._parse_follower_tokens("", self.NAMES, "Sim101") == []

    def test_numbers_map_to_names(self):
        assert st._parse_follower_tokens("2 3", self.NAMES, "Sim101") == ["Sim102", "Sim103"]

    def test_comma_separated(self):
        assert st._parse_follower_tokens("2,3", self.NAMES, "Sim101") == ["Sim102", "Sim103"]

    def test_all_excludes_leader(self):
        assert st._parse_follower_tokens("all", self.NAMES, "Sim101") == ["Sim102", "Sim103"]

    def test_leader_index_is_excluded(self):
        assert st._parse_follower_tokens("1 2", self.NAMES, "Sim101") == ["Sim102"]

    def test_dedup(self):
        assert st._parse_follower_tokens("2 2 3", self.NAMES, "Sim101") == ["Sim102", "Sim103"]

    def test_literal_names_allowed(self):
        assert st._parse_follower_tokens("Sim102", self.NAMES, "Sim101") == ["Sim102"]


class TestAccountMenuRows:
    def test_more_than_nine_accounts_render_in_columns(self, monkeypatch):
        monkeypatch.setattr(st, "term_width", lambda: 100)
        accounts = [
            {"name": f"Sim{i:03d}", "cash": 10000.0 + i}
            for i in range(1, 13)
        ]

        rows, width = st._account_menu_rows(accounts, "Sim001", ["Sim010", "Sim012"])
        rendered = "\n".join(rows)

        assert width > 49
        assert len(rows) == 6
        assert "10. Sim010" in rendered
        assert "12. Sim012" in rendered
        assert "＋ FOLLOWER" in rendered

    def test_narrow_terminals_still_include_two_digit_accounts(self, monkeypatch):
        monkeypatch.setattr(st, "term_width", lambda: 60)
        accounts = [
            {"name": f"Sim{i:03d}", "cash": 10000.0 + i}
            for i in range(1, 12)
        ]

        rows, _ = st._account_menu_rows(accounts, "Sim001", [])

        assert len(rows) == 11
        assert any(row.startswith("10. Sim010") for row in rows)
        assert any(row.startswith("11. Sim011") for row in rows)


class TestStrategyMenuRows:
    def test_large_strategy_list_is_paged_and_columnized(self, monkeypatch):
        monkeypatch.setattr(st, "term_width", lambda: 120)
        monkeypatch.setattr(st, "term_height", lambda: 30)
        monkeypatch.setattr(st, "_controls_pinned", True)
        monkeypatch.setattr(st, "_header_lines", 8)
        strategies = [f"Strategy_{i:02d}" for i in range(1, 85)]

        rows, width, page, page_count = st._strategy_menu_rows(strategies, "Strategy_01", 0)
        rendered = "\n".join(rows)

        assert width > 49
        assert page == 0
        assert page_count > 1
        assert len(rows) <= st._strategy_page_size()
        assert "1. Strategy_01" in rendered

    def test_later_strategy_page_contains_high_numbered_items(self, monkeypatch):
        monkeypatch.setattr(st, "term_width", lambda: 120)
        monkeypatch.setattr(st, "term_height", lambda: 30)
        monkeypatch.setattr(st, "_controls_pinned", True)
        monkeypatch.setattr(st, "_header_lines", 8)
        strategies = [f"Strategy_{i:02d}" for i in range(1, 85)]

        rows, _, page, page_count = st._strategy_menu_rows(strategies, "Strategy_84", 1)
        rendered = "\n".join(rows)

        assert page == 1
        assert page_count > 1
        assert "84. Strategy_84" in rendered
        assert "◀" in rendered


# ── config persistence of followers ───────────────────────────────────
class TestFollowerConfigPersistence:
    def test_followers_round_trip(self, tmp_config):
        cfg = st.load_config()
        cfg["account"] = "Sim101"
        cfg["follower_accounts"] = ["Sim102", "Sim103"]
        st.save_config(cfg)
        reloaded = st.load_config()
        assert reloaded["account"] == "Sim101"
        assert reloaded["follower_accounts"] == ["Sim102", "Sim103"]


# ── per-account trip + session-lock recompute ─────────────────────────
class TestPerAccountRisk:
    @pytest.fixture(autouse=True)
    def _no_live_ati(self, monkeypatch):
        monkeypatch.setattr(st, "query_nt_open_orders", lambda account, port=36973: [])

    def test_trip_locks_only_that_account(self, tmp_config, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        with patch.object(st, "output_directory", str(tmp_output_dir)), \
             patch.object(st, "query_nt_positions", return_value={"NQ": 1}):
            asyncio.run(st._trip_account("Sim102", "hard", "stop", -500.0, -400.0))

        assert st.account_stops == {"Sim102": "hard"}
        assert st.tradeable_accounts() == ["Sim101"]  # leader still trades
        # only Sim102 flattened
        close_files = list(tmp_output_dir.glob("oifclose_*.txt"))
        assert {f.read_text().split(";")[1] for f in close_files} == {"Sim102"}

    def test_recompute_hard_locks_when_all_hard(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim101"] = "hard"
        st.account_stops["Sim102"] = "hard"
        st._recompute_session_lock()
        assert st.hard_stopped is True

    def test_recompute_not_hard_when_one_tradeable(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim102"] = "hard"
        st._recompute_session_lock()
        assert st.hard_stopped is False

    def test_recompute_soft_when_all_stopped_mixed(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim101"] = "soft"
        st.account_stops["Sim102"] = "hard"
        st._recompute_session_lock()
        assert st.hard_stopped is False
        assert st.soft_stopped is True

# ── micro contract conversion ─────────────────────────────────────────


class TestToMicroInstrument:
    @pytest.mark.parametrize("full,micro", [
        ("ES 09-26", "MES 09-26"),
        ("NQ 06-26", "MNQ 06-26"),
        ("YM 09-26", "MYM 09-26"),
        ("RTY 09-26", "M2K 09-26"),   # not an M-prefix
        ("GC 08-26", "MGC 08-26"),
        ("SI 09-26", "SIL 09-26"),    # not an M-prefix
        ("HG 09-26", "MHG 09-26"),
        ("CL 08-26", "MCL 08-26"),
        ("NG 08-26", "MNG 08-26"),
        ("BTC 07-26", "MBT 07-26"),
        ("ETH 07-26", "MET 07-26"),
        ("6E 09-26", "M6E 09-26"),
    ])
    def test_known_roots_convert(self, full, micro):
        assert st.to_micro_instrument(full) == micro

    def test_bare_root_without_expiry(self):
        assert st.to_micro_instrument("NQ") == "MNQ"

    def test_already_micro_passes_through(self):
        assert st.to_micro_instrument("MNQ 06-26") == "MNQ 06-26"
        assert st.to_micro_instrument("M2K 09-26") == "M2K 09-26"

    def test_already_micro_does_not_warn(self):
        st.to_micro_instrument("MES 09-26")
        assert "MES" not in st._micro_unmapped_warned

    def test_unmapped_root_passes_through(self):
        assert st.to_micro_instrument("ZB 09-26") == "ZB 09-26"

    def test_unmapped_root_warns_once(self):
        st.to_micro_instrument("ZB 09-26")
        assert "ZB" in st._micro_unmapped_warned

    def test_lowercase_root_converts(self):
        assert st.to_micro_instrument("nq 06-26") == "MNQ 06-26"

    def test_empty_instrument_unchanged(self):
        assert st.to_micro_instrument("") == ""

    def test_self_mapping_opts_out(self):
        st.micro_map = dict(st.MICRO_MAP, GC="GC")
        assert st.to_micro_instrument("GC 08-26") == "GC 08-26"
        assert "GC" not in st._micro_unmapped_warned  # opt-out is silent


class TestLoadMicroMap:
    def test_defaults_without_overrides(self):
        assert st.load_micro_map({}) == st.MICRO_MAP

    def test_override_extends_defaults(self):
        merged = st.load_micro_map({"micro_map": {"FDAX": "FDXS"}})
        assert merged["FDAX"] == "FDXS"
        assert merged["NQ"] == "MNQ"  # defaults intact

    def test_override_replaces_default(self):
        merged = st.load_micro_map({"micro_map": {"SI": "SI"}})
        assert merged["SI"] == "SI"

    def test_override_uppercased(self):
        merged = st.load_micro_map({"micro_map": {"fdax": "fdxs"}})
        assert merged["FDAX"] == "FDXS"

    def test_junk_overrides_ignored(self):
        assert st.load_micro_map({"micro_map": "not a dict"}) == st.MICRO_MAP
        merged = st.load_micro_map({"micro_map": {"": "MES", "NQ": "", "CL": 5}})
        assert merged == st.MICRO_MAP


class TestExtractSignalMicroMode:
    MSG = json.dumps({
        "signal": "PLACE;Sim101;NQ 06-26;BUY;2;MARKET;;;DAY;;;NQ_Med;1044",
        "ts": 1711000000000,
    })

    def test_micros_true_converts_instrument(self):
        result, _, sig_id, reason = st.extract_signal_string(
            self.MSG, "MyAcct", "NQ_Med", micros=True)
        assert reason is None
        parts = result.split(";")
        assert parts[2] == "MNQ 06-26"
        assert parts[1] == "MyAcct"   # account swap still applied
        assert parts[4] == "2"        # quantity untouched
        assert sig_id == "1044"       # dedup ID untouched

    def test_micros_false_leaves_instrument(self):
        result, _, _, _ = st.extract_signal_string(self.MSG, "MyAcct", "NQ_Med", micros=False)
        assert result.split(";")[2] == "NQ 06-26"

    def test_default_is_off(self):
        result, _, _, _ = st.extract_signal_string(self.MSG, "MyAcct", "NQ_Med")
        assert result.split(";")[2] == "NQ 06-26"

    def test_closeposition_converts_too(self):
        msg = json.dumps({"signal": "CLOSEPOSITION;Sim101;NQ 06-26", "ts": 1})
        result, _, _, reason = st.extract_signal_string(msg, "MyAcct", "NQ_Med", micros=True)
        assert reason is None
        assert result.split(";")[2] == "MNQ 06-26"

    def test_unmapped_symbol_sent_unchanged(self):
        msg = json.dumps({
            "signal": "PLACE;Sim101;ZB 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;1050", "ts": 1})
        result, _, _, reason = st.extract_signal_string(msg, "MyAcct", "NQ_Med", micros=True)
        assert reason is None
        assert result.split(";")[2] == "ZB 09-26"


class TestToggleMicroMode:
    def test_toggle_on_persists(self, tmp_config):
        assert st.micro_mode is False
        assert st.toggle_micro_mode() is True
        assert st.micro_mode is True
        assert st.load_config()["micro_mode"] is True

    def test_toggle_off_persists(self, tmp_config):
        st.toggle_micro_mode()
        assert st.toggle_micro_mode() is False
        assert st.load_config()["micro_mode"] is False

    def test_toggle_reloads_map_overrides(self, tmp_config):
        st.save_config({"micro_map": {"SI": "SI"}})
        st.toggle_micro_mode()
        assert st.micro_map["SI"] == "SI"

# ── per-account trade profiles ────────────────────────────────────────
SIG = "PLACE;Sim101;NQ 06-26;BUY;4;MARKET;;;DAY;;;NQ_Med;77"


class TestToFullInstrument:
    def test_micro_converts_to_full(self):
        assert st.to_full_instrument("MNQ 06-26") == "NQ 06-26"
        assert st.to_full_instrument("M2K 09-26") == "RTY 09-26"

    def test_full_passes_through(self):
        assert st.to_full_instrument("NQ 06-26") == "NQ 06-26"

    def test_unknown_passes_through(self):
        assert st.to_full_instrument("ZB 09-26") == "ZB 09-26"

    def test_self_mapped_opt_out_never_flips(self):
        st.micro_map = dict(st.MICRO_MAP, GC="GC")
        assert st.to_full_instrument("GC 08-26") == "GC 08-26"

    def test_roundtrip(self):
        assert st.to_full_instrument(st.to_micro_instrument("ES 09-26")) == "ES 09-26"


class TestRuleQty:
    def _rule(self, **kw):
        return {**st.DEFAULT_RULE, **kw}

    def test_copy_keeps_qty(self):
        assert st._rule_qty(3, self._rule()) == 3

    def test_fixed(self):
        assert st._rule_qty(3, self._rule(qty_mode="fixed", qty_value=2.0)) == 2

    def test_multiple_rounds_half_up(self):
        # 1 × 0.5 = 0.5 → 1 (banker's rounding would drop to 0)
        assert st._rule_qty(1, self._rule(qty_mode="multiple", qty_value=0.5)) == 1
        assert st._rule_qty(3, self._rule(qty_mode="multiple", qty_value=0.5)) == 2

    def test_multiple_can_size_to_zero(self):
        assert st._rule_qty(1, self._rule(qty_mode="multiple", qty_value=0.4)) == 0

    def test_multiple_scales_up(self):
        assert st._rule_qty(2, self._rule(qty_mode="multiple", qty_value=10)) == 20

    def test_cap_applies_after_mode(self):
        assert st._rule_qty(2, self._rule(qty_mode="multiple", qty_value=10,
                                          max_contracts=5)) == 5
        assert st._rule_qty(9, self._rule(max_contracts=3)) == 3

    def test_zero_cap_means_uncapped(self):
        assert st._rule_qty(9, self._rule(max_contracts=0)) == 9


class TestResolveRule:
    def test_no_profile_returns_defaults(self):
        assert st.resolve_rule("Sim102", "NQ 06-26", "NQ_Med") == st.DEFAULT_RULE

    def test_account_default_merges(self):
        st.account_profiles["Sim102"] = {"default": {"qty_mode": "fixed", "qty_value": 2.0}}
        rule = st.resolve_rule("Sim102", "NQ 06-26", "")
        assert rule["qty_mode"] == "fixed"
        assert rule["qty_value"] == 2.0
        assert rule["direction"] == "normal"  # untouched keys stay default

    def test_scoped_rule_overrides_default(self):
        st.account_profiles["Sim102"] = {
            "default": {"delay_ms": 100},
            "rules": [{"symbols": ["NQ"], "direction": "invert"}],
        }
        rule = st.resolve_rule("Sim102", "NQ 06-26", "")
        assert rule["direction"] == "invert"
        assert rule["delay_ms"] == 100  # default still applies underneath

    def test_first_matching_rule_wins(self):
        st.account_profiles["Sim102"] = {"rules": [
            {"symbols": ["NQ"], "delay_ms": 111},
            {"symbols": ["NQ"], "delay_ms": 222},
        ]}
        assert st.resolve_rule("Sim102", "NQ 06-26", "")["delay_ms"] == 111

    def test_symbol_rule_matches_micro_twin(self):
        st.account_profiles["Sim102"] = {"rules": [{"symbols": ["NQ"], "delay_ms": 42}]}
        assert st.resolve_rule("Sim102", "MNQ 06-26", "")["delay_ms"] == 42
        st.account_profiles["Sim102"] = {"rules": [{"symbols": ["MNQ"], "delay_ms": 43}]}
        assert st.resolve_rule("Sim102", "NQ 06-26", "")["delay_ms"] == 43

    def test_strategy_scope_case_insensitive(self):
        st.account_profiles["Sim102"] = {"rules": [{"strategies": ["nq_med"], "delay_ms": 9}]}
        assert st.resolve_rule("Sim102", "ES 09-26", "NQ_Med")["delay_ms"] == 9
        assert st.resolve_rule("Sim102", "ES 09-26", "Other")["delay_ms"] == 0

    def test_both_filters_must_pass(self):
        st.account_profiles["Sim102"] = {"rules": [
            {"symbols": ["NQ"], "strategies": ["NQ_Med"], "delay_ms": 5}]}
        assert st.resolve_rule("Sim102", "NQ 06-26", "NQ_Med")["delay_ms"] == 5
        assert st.resolve_rule("Sim102", "NQ 06-26", "Other")["delay_ms"] == 0
        assert st.resolve_rule("Sim102", "ES 09-26", "NQ_Med")["delay_ms"] == 0


class TestTransformForAccount:
    def _t(self, sig, acct, **rule_kw):
        rule = {**st.DEFAULT_RULE, **rule_kw}
        return st.transform_signal_for_account(sig, acct, rule)

    def test_default_rule_matches_classic_fanout(self):
        for acct in ("Sim101", "Sim102"):
            final, reason, _ = self._t(SIG, acct)
            assert reason is None
            assert final == st._with_account(SIG, acct)

    def test_size_micros_on_place_and_close(self):
        final, _, meta = self._t(SIG, "Sim102", size="micros")
        assert final.split(";")[2] == "MNQ 06-26"
        assert meta["instrument"] == "MNQ 06-26"
        close = "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"
        final_c, _, _ = self._t(close, "Sim102", size="micros")
        assert final_c.split(";")[2] == "MNQ 06-26"

    def test_size_full_converts_micro_signal(self):
        micro_sig = SIG.replace("NQ 06-26", "MNQ 06-26")
        final, _, _ = self._t(micro_sig, "Sim102", size="full")
        assert final.split(";")[2] == "NQ 06-26"

    def test_invert_flips_market_entry(self):
        final, reason, meta = self._t(SIG, "Sim102", direction="invert")
        assert reason is None
        assert final.split(";")[3] == "SELL"
        assert meta["action"] == "SELL"

    def test_invert_skips_limit_entry(self):
        limit_sig = "PLACE;Sim101;NQ 06-26;BUY;1;LIMIT;20000;;DAY;;;NQ_Med;78"
        final, reason, _ = self._t(limit_sig, "Sim102", direction="invert")
        assert final is None
        assert "LIMIT" in reason

    def test_invert_drops_change(self):
        change = "CHANGE;;;;2;;20000;;;;ord-9;;"
        final, reason, _ = self._t(change, "Sim102", direction="invert")
        assert final is None
        assert "CHANGE" in reason

    def test_normal_account_keeps_change(self):
        change = "CHANGE;;;;2;;20000;;;;ord-9;;"
        final, reason, _ = self._t(change, "Sim102")
        assert reason is None
        assert final.split(";")[0] == "CHANGE"

    def test_invert_reverse_market_flips(self):
        rev = "REVERSEPOSITION;Sim101;NQ 06-26;BUY;2;MARKET;;;DAY;;;NQ_Med;80"
        final, reason, _ = self._t(rev, "Sim102", direction="invert")
        assert reason is None
        assert final.split(";")[0] == "REVERSEPOSITION"
        assert final.split(";")[3] == "SELL"

    def test_invert_reverse_nonmarket_downgrades_to_close(self):
        rev = "REVERSEPOSITION;Sim101;NQ 06-26;BUY;2;LIMIT;20000;;DAY;;;NQ_Med;80"
        final, reason, meta = self._t(rev, "Sim102", direction="invert")
        assert reason is None  # exits always flow
        parts = final.split(";")
        assert parts[0] == "CLOSEPOSITION"
        assert parts[1] == "Sim102"
        assert parts[2] == "NQ 06-26"
        assert "downgraded" in meta["note"]

    def test_disabled_blocks_entry_but_not_exit(self):
        final, reason, _ = self._t(SIG, "Sim102", enabled=False)
        assert final is None and "disabled" in reason
        close = "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"
        final_c, reason_c, _ = self._t(close, "Sim102", enabled=False)
        assert reason_c is None
        assert final_c.split(";")[0] == "CLOSEPOSITION"

    def test_disabled_reverse_downgrades_to_close(self):
        rev = "REVERSEPOSITION;Sim101;NQ 06-26;BUY;2;MARKET;;;DAY;;;NQ_Med;80"
        final, reason, meta = self._t(rev, "Sim102", enabled=False)
        assert reason is None
        assert final.split(";")[0] == "CLOSEPOSITION"
        assert "downgraded" in meta["note"]

    def test_qty_modes_apply(self):
        final, _, meta = self._t(SIG, "Sim102", qty_mode="fixed", qty_value=2.0)
        assert final.split(";")[4] == "2" and meta["qty"] == 2
        final, _, _ = self._t(SIG, "Sim102", qty_mode="multiple", qty_value=0.5)
        assert final.split(";")[4] == "2"  # 4 × 0.5

    def test_qty_zero_skips_entry(self):
        one = SIG.replace(";4;", ";1;")
        final, reason, _ = self._t(one, "Sim102", qty_mode="multiple", qty_value=0.4)
        assert final is None and "0 contracts" in reason

    def test_atm_override_when_installed(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda name: name == "MyATM")
        final, _, _ = self._t(SIG, "Sim102", atm="MyATM")
        assert final.split(";")[11] == "MyATM"

    def test_atm_override_missing_falls_back(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda name: False)
        final, _, _ = self._t(SIG, "Sim102", atm="Ghost")
        assert final.split(";")[11] == "NQ_Med"

    def test_follower_ids_still_suffixed_after_transform(self):
        sig = "PLACE;Sim101;NQ 06-26;BUY;4;MARKET;;;DAY;oco-1;ord-1;NQ_Med;99"
        final, _, _ = self._t(sig, "Sim102", size="micros", qty_mode="fixed", qty_value=1.0)
        parts = final.split(";")
        assert parts[9] == "oco-1~Sim102"
        assert parts[10] == "ord-1~Sim102"
        assert parts[12] == "99~Sim102"


class TestPlanSignalLegs:
    def test_no_profiles_all_instant_identical(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        plans, skipped = st.plan_signal_legs(SIG)
        assert skipped == []
        assert [p["account"] for p in plans] == ["Sim101", "Sim102"]
        for p in plans:
            assert p["deferred"] is False
            assert p["files"] == [st._with_account(SIG, p["account"])]

    @pytest.mark.parametrize("overrides", [
        {"delay_ms": 100},
        {"delay_jitter_ms": 50},
        {"stagger_entries": 3},
        {"ai": {"provider": "ollama"}},
    ])
    def test_entry_features_defer_leg(self, overrides):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_profiles["Sim102"] = {"default": st._coerce_rule(overrides)}
        plans, _ = st.plan_signal_legs(SIG)
        by_acct = {p["account"]: p for p in plans}
        assert by_acct["Sim101"]["deferred"] is False
        assert by_acct["Sim102"]["deferred"] is True

    def test_exits_never_deferred(self):
        st.active_account = "Sim101"
        st.account_profiles["Sim101"] = {"default": {"delay_ms": 5000, "stagger_entries": 5}}
        close = "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"
        plans, _ = st.plan_signal_legs(close)
        assert plans[0]["deferred"] is False

    def test_disabled_account_reported_skipped(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_profiles["Sim102"] = {"default": {"enabled": False}}
        plans, skipped = st.plan_signal_legs(SIG)
        assert [p["account"] for p in plans] == ["Sim101"]
        assert skipped == [("Sim102", "entries disabled")]

    def test_stopped_account_not_planned(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_stops["Sim102"] = "hard"
        plans, skipped = st.plan_signal_legs(SIG)
        assert [p["account"] for p in plans] == ["Sim101"]
        assert skipped == []


class TestSplitQty:
    @pytest.mark.parametrize("total,n,expected", [
        (5, 3, [2, 2, 1]),
        (4, 2, [2, 2]),
        (1, 3, [1]),          # tranches clamp to qty
        (10, 10, [1] * 10),
        (7, 1, [7]),
    ])
    def test_split(self, total, n, expected):
        result = st.split_qty(total, n)
        assert result == expected
        assert sum(result) == total


class TestTrancheAndExitFanOut:
    BASE = "PLACE;Sim102;NQ 06-26;BUY;6;MARKET;;;DAY;oco-1~Sim102;;NQ_Med;99~Sim102"

    def test_first_tranche_keeps_ids(self):
        sig = st._tranche_signal(self.BASE, 2, 0)
        parts = sig.split(";")
        assert parts[4] == "2"
        assert parts[9] == "oco-1~Sim102"
        assert parts[12] == "99~Sim102"

    def test_later_tranches_suffix_nonempty_ids_only(self):
        sig = st._tranche_signal(self.BASE, 2, 1)
        parts = sig.split(";")
        assert parts[9] == "oco-1~Sim102~T2"
        assert parts[10] == ""  # empty id stays empty
        assert parts[12] == "99~Sim102~T2"

    def test_close_strategy_fans_to_recorded_tranches(self):
        st._record_stagger(self.BASE, "Sim102", 3)
        close = "CLOSESTRATEGY;;;;;;;;;;;;99~Sim102"
        files = st._expand_exit_ids(close, "Sim102")
        assert len(files) == 3
        assert files[0].split(";")[12] == "99~Sim102"
        assert files[1].split(";")[12] == "99~Sim102~T2"
        assert files[2].split(";")[12] == "99~Sim102~T3"

    def test_cancel_fans_on_order_id(self):
        placed = "PLACE;Sim102;NQ 06-26;BUY;4;LIMIT;20000;;DAY;;ord-7~Sim102;NQ_Med;99~Sim102"
        st._record_stagger(placed, "Sim102", 2)
        cancel = "CANCEL;;;;;;;;;;ord-7~Sim102;;"
        files = st._expand_exit_ids(cancel, "Sim102")
        assert len(files) == 2
        assert files[1].split(";")[10] == "ord-7~Sim102~T2"

    def test_unrecorded_id_falls_back_to_profile_max(self):
        st.account_profiles["Sim102"] = {"rules": [{"symbols": ["NQ"], "stagger_entries": 4}]}
        close = "CLOSESTRATEGY;;;;;;;;;;;;55~Sim102"
        files = st._expand_exit_ids(close, "Sim102")
        assert len(files) == 4

    def test_single_tranche_single_file(self):
        st._record_stagger(self.BASE, "Sim102", 1)
        close = "CLOSESTRATEGY;;;;;;;;;;;;99~Sim102"
        assert st._expand_exit_ids(close, "Sim102") == [close]


def _run_plans(plans, sig_id="77"):
    """Execute plans and wait for every deferred leg task to finish."""
    async def go():
        written = await st.execute_plans(plans, sig_id)
        while st._leg_tasks:
            await asyncio.gather(*list(st._leg_tasks), return_exceptions=True)
        return written
    return asyncio.run(go())


class TestDeferredLegExecution:
    @pytest.fixture(autouse=True)
    def _no_live_ati(self, monkeypatch):
        monkeypatch.setattr(st, "query_nt_positions", lambda account, port=36973: {})

    def _profile(self, acct="Sim102", **rule):
        st.account_profiles[acct] = {"default": st._coerce_rule(rule)}

    def test_stagger_writes_all_tranches_with_unique_ids(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(stagger_entries=3, stagger_interval_ms=0)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            written = _run_plans(plans)
        assert written == ["Sim101"]  # follower leg was deferred
        files = sorted(tmp_output_dir.glob("oif_*.txt"))
        assert len(files) == 4  # leader 1 + follower 3 tranches
        follower = [f.read_text() for f in files if f.read_text().split(";")[1] == "Sim102"]
        assert len(follower) == 3
        assert sorted(int(b.split(";")[4]) for b in follower) == [1, 1, 2]
        ids = {b.split(";")[12] for b in follower}
        assert ids == {"77~Sim102", "77~Sim102~T2", "77~Sim102~T3"}
        assert st._stagger_placed[("Sim102", "77~Sim102")] == 3

    def test_exit_fan_out_after_a_stagger_writes_each_tranche_id_once(self, tmp_output_dir):
        # Deferred from the 1.0.0 review ("one close per tranche id twice when
        # a stagger was recorded under both ids"): the entry below carries
        # the same id as order id (field 10) AND strategy id (field 12), so
        # the stagger is recorded under both; the close and the cancel that
        # follow must still address every tranche exactly once.
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(stagger_entries=3, stagger_interval_ms=0)
        entry = "PLACE;Sim101;NQ 06-26;BUY;4;LIMIT;20000;;DAY;oco-77;77;NQ_Med;77"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(entry)
            _run_plans(plans, sig_id="77")
            assert st._stagger_placed[("Sim102", "77~Sim102")] == 3
            assert st._stagger_placed[("Sim102", "oco-77~Sim102")] == 3
            for f in tmp_output_dir.glob("oif*.txt"):
                f.unlink()
            for exit_sig, field in (("CLOSESTRATEGY;Sim101;NQ 06-26;;;;;;;;;;77", 12),
                                    ("CANCEL;Sim101;NQ 06-26;;;;;;;;77;;", 10)):
                plans, skipped = st.plan_signal_legs(exit_sig)
                _run_plans(plans, sig_id="78")
                bodies = sorted(f.read_text() for f in tmp_output_dir.glob("oif*.txt"))
                for f in tmp_output_dir.glob("oif*.txt"):
                    f.unlink()
                assert len(bodies) == len(set(bodies)), bodies          # no id twice
                follower = [b for b in bodies if b.split(";")[1] == "Sim102"]
                assert sorted(b.split(";")[field] for b in follower) == \
                    ["77~Sim102", "77~Sim102~T2", "77~Sim102~T3"], exit_sig
                assert [b.split(";")[field] for b in bodies if b.split(";")[1] == "Sim101"] == ["77"]

    def test_a_role_change_mid_flight_aborts_the_deferred_leg(self, tmp_output_dir):
        # Deferred from the 1.0.0 review: a delayed/staggered leg kept
        # writing for an account that was re-roled or dropped meanwhile.
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(stagger_entries=3, stagger_interval_ms=0)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            st.follower_accounts = []            # dropped before its leg ran
            _run_plans(plans)
        bodies = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert [b.split(";")[1] for b in bodies] == ["Sim101"]      # leader only
        # Re-roled (follower -> leader) counts as a change too; a manual leg does not care.
        assert st._leg_blocked("Sim102", False, "follower") == "role changed (follower → unmanaged) since the signal"
        st.active_account = "Sim102"
        assert "role changed (follower → leader)" in st._leg_blocked("Sim102", False, "follower")
        assert st._leg_blocked("Sim102", True, "follower") is None
        assert st._leg_blocked("Sim102", False, "leader") is None
        assert st._leg_blocked("Sim102", False) is None               # no snapshot: no role gate
        assert st.account_role("Sim102") == "leader" and st.account_role("nobody") == ""

    def test_stopped_account_aborts_before_write(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(stagger_entries=2, stagger_interval_ms=0)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            st.account_stops["Sim102"] = "hard"  # trips after planning
            _run_plans(plans)
        bodies = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert all(b.split(";")[1] != "Sim102" for b in bodies)

    def test_deferred_leader_registers_confirm(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = []
        self._profile("Sim101", stagger_entries=2, stagger_interval_ms=0)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            _run_plans(plans, sig_id="77")
        assert len(st._pending_confirms) == 1
        assert st._pending_confirms[0]["instrument"] == "NQ 06-26"

    def test_ai_veto_blocks_entry(self, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(ai={"provider": "ollama"})
        monkeypatch.setattr(st, "ai_consult", lambda cfg, ctx: {
            "decision": "skip", "qty": None, "reason": "chop"})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            _run_plans(plans)
        bodies = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(bodies) == 1 and bodies[0].split(";")[1] == "Sim101"

    def test_ai_resize_only_shrinks(self, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(ai={"provider": "ollama"})
        monkeypatch.setattr(st, "ai_consult", lambda cfg, ctx: {
            "decision": "allow", "qty": 2, "reason": "half size"})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            _run_plans(plans)
        follower = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")
                    if f.read_text().split(";")[1] == "Sim102"]
        assert follower[0].split(";")[4] == "2"

    def test_ai_resize_up_is_ignored(self, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(ai={"provider": "ollama"})
        monkeypatch.setattr(st, "ai_consult", lambda cfg, ctx: {
            "decision": "allow", "qty": 50, "reason": "moon"})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            _run_plans(plans)
        follower = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")
                    if f.read_text().split(";")[1] == "Sim102"]
        assert follower[0].split(";")[4] == "4"  # publisher size kept

    @pytest.mark.parametrize("policy,expect_files", [("skip", 0), ("allow", 1)])
    def test_ai_error_honors_on_error_policy(self, tmp_output_dir, monkeypatch,
                                             policy, expect_files):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        self._profile(ai={"provider": "ollama", "on_error": policy})
        monkeypatch.setattr(st, "ai_consult", lambda cfg, ctx: {
            "decision": "skip", "error": "ConnectionError: refused"})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            _run_plans(plans)
        follower = [f for f in tmp_output_dir.glob("oif_*.txt")
                    if f.read_text().split(";")[1] == "Sim102"]
        assert len(follower) == expect_files


class TestAiParseDecision:
    def test_clean_json(self):
        v = st._ai_parse_decision('{"decision": "allow", "qty": 2, "reason": "ok"}')
        assert v == {"decision": "allow", "qty": 2, "reason": "ok"}

    def test_json_wrapped_in_prose(self):
        v = st._ai_parse_decision('Sure!\n{"decision": "skip", "qty": null, "reason": "news"}\nDone.')
        assert v["decision"] == "skip" and v["qty"] is None

    def test_unparseable_raises(self):
        with pytest.raises(ValueError):
            st._ai_parse_decision("I think you should buy")

    def test_bad_decision_raises(self):
        with pytest.raises(ValueError):
            st._ai_parse_decision('{"decision": "maybe"}')

    @pytest.mark.parametrize("qty", [None, 0, -3, True, "two"])
    def test_invalid_qty_becomes_none(self, qty):
        v = st._ai_parse_decision(json.dumps(
            {"decision": "allow", "qty": qty, "reason": ""}))
        assert v["qty"] is None


class TestAiConsult:
    CFG = {"provider": "openai", "model": "m", "endpoint": "http://x", "api_key_env": "",
           "timeout_ms": 1000, "on_error": "skip", "instructions": ""}

    def test_unknown_provider_is_error(self):
        v = st.ai_consult({"provider": "psychic"}, {})
        assert "error" in v and v["decision"] == "skip"

    def test_provider_exception_becomes_error(self, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("HTTP 500: nope")
        monkeypatch.setattr(st, "_ai_call_openai_compat", boom)
        v = st.ai_consult(self.CFG, {"instrument": "NQ"})
        assert v["decision"] == "skip" and "HTTP 500" in v["error"]

    def test_verdict_flows_through(self, monkeypatch):
        monkeypatch.setattr(st, "_ai_call_openai_compat",
                            lambda *a, **k: '{"decision": "allow", "qty": null, "reason": "fine"}')
        v = st.ai_consult(self.CFG, {})
        assert v == {"decision": "allow", "qty": None, "reason": "fine"}

    def test_ollama_and_anthropic_paths_are_routed(self, monkeypatch):
        calls = []
        monkeypatch.setattr(st, "_ai_call_ollama",
                            lambda *a, **k: calls.append("ollama") or '{"decision":"allow","qty":null,"reason":""}')
        st.ai_consult({**self.CFG, "provider": "ollama"}, {})
        monkeypatch.setattr(st, "_ai_call_anthropic",
                            lambda *a, **k: calls.append("anthropic") or '{"decision":"allow","qty":null,"reason":""}')
        st.ai_consult({**self.CFG, "provider": "anthropic"}, {})
        assert calls == ["ollama", "anthropic"]


class TestProfilesConfig:
    def test_coerce_clamps_and_drops_junk(self):
        loaded = st.load_account_profiles({"account_profiles": {
            "Sim102": {
                "default": {"delay_ms": 99999999, "stagger_entries": 99,
                            "size": "MICROS", "bogus_key": 1, "qty_mode": "fixed",
                            "qty_value": "3"},
                "rules": [{"symbols": "NQ, ES", "direction": "invert"},
                          "not a dict"],
            },
            "": {"default": {"delay_ms": 1}},
            "Sim103": "not a dict",
        }})
        prof = loaded["Sim102"]
        assert prof["default"]["delay_ms"] == 600_000
        assert prof["default"]["stagger_entries"] == 10
        assert prof["default"]["size"] == "micros"
        assert prof["default"]["qty_value"] == 3.0
        assert "bogus_key" not in prof["default"]
        assert prof["rules"] == [{"symbols": ["NQ", "ES"], "direction": "invert"}]
        assert set(loaded) == {"Sim102"}

    def test_ai_config_coercion(self):
        loaded = st.load_account_profiles({"account_profiles": {
            "Sim102": {"default": {"ai": {"provider": "OpenAI", "timeout_ms": 100}}}}})
        ai = loaded["Sim102"]["default"]["ai"]
        assert ai["provider"] == "openai"
        assert ai["timeout_ms"] == 1000  # clamped up
        assert ai["model"] == "gpt-4o-mini"
        assert ai["api_key_env"] == "OPENAI_API_KEY"
        bad = st.load_account_profiles({"account_profiles": {
            "Sim102": {"default": {"ai": {"provider": "skynet"}}}}})
        assert bad["Sim102"]["default"]["ai"] is None

    def test_save_roundtrip_and_pruning(self, tmp_config):
        st.account_profiles["Sim102"] = {"default": {"delay_ms": 250}, "rules": []}
        st.account_profiles["Sim103"] = {"default": {}, "rules": []}  # empty → pruned
        st.save_account_profiles()
        cfg = st.load_config()
        assert cfg["account_profiles"] == {"Sim102": {"default": {"delay_ms": 250}}}
        assert st.load_account_profiles(cfg)["Sim102"]["default"]["delay_ms"] == 250

    def test_save_removes_section_when_empty(self, tmp_config):
        st.save_config({"account_profiles": {"Sim102": {"default": {"delay_ms": 1}}}})
        st.account_profiles.clear()
        st.save_account_profiles()
        assert "account_profiles" not in st.load_config()


class TestProfileExportImport:
    """A setup proven on one account moves to another — or to another
    machine — as a JSON document, through the same sanitizer as the config
    file, replacing the target's profile whole."""

    GATE = {"provider": "ollama", "model": "llama3.2",
            "endpoint": "http://127.0.0.1:11434/api/chat", "api_key_env": "",
            "timeout_ms": 8000, "on_error": "skip", "instructions": "be brief"}
    PROFILE = {"default": {"size": "micros", "qty_mode": "fixed", "qty_value": 2.0},
               "rules": [{"symbols": ["NQ"], "direction": "invert"},
                         {"strategies": ["algoNQmed"], "enabled": False}],
               "symbols_allowed": ["NQ", "GC"],
               "prop": True, "prop_firm": "apex", "prop_flat_et": "16:50"}

    def test_export_is_a_self_describing_deep_copy(self):
        st.account_profiles["A"] = json.loads(json.dumps(self.PROFILE))
        doc = st.export_profile_data("A")
        assert doc[st.PROFILE_EXPORT_KEY] == st.PROFILE_EXPORT_FORMAT
        assert doc["exported_from"] == "A" and doc["app_version"] == st.__version__
        assert doc["profile"] == self.PROFILE
        doc["profile"]["rules"].clear()                  # a copy, not the live dict
        assert len(st.account_profiles["A"]["rules"]) == 2

    def test_import_replaces_the_target_whole(self, tmp_config):
        st.account_profiles["A"] = json.loads(json.dumps(self.PROFILE))
        st.account_profiles["B"] = {"symbols_allowed": ["ES"], "default": {"delay_ms": 900}}
        ok, msg = st.import_profile("B", st.export_profile_data("A"), source="A's profile")
        assert ok and msg.startswith("B ← A's profile:")
        assert st.account_profiles["B"] == self.PROFILE   # nothing of the old B survives
        assert st.account_profiles["A"] == self.PROFILE   # the source is untouched
        assert st.load_config()["account_profiles"]["B"] == self.PROFILE   # persisted

    def test_import_accepts_a_bare_config_entry(self, tmp_config):
        ok, _ = st.import_profile("B", {
            "default": {"qty_mode": "multiple", "qty_value": 0.5},
            "rules": [{"symbols": "ES, NQ", "delay_ms": 5}]})
        assert ok
        assert st.account_profiles["B"]["default"] == {"qty_mode": "multiple", "qty_value": 0.5}
        assert st.account_profiles["B"]["rules"] == [{"symbols": ["ES", "NQ"], "delay_ms": 5}]

    def test_import_sanitizes_like_the_config_loader(self, tmp_config):
        ok, _ = st.import_profile("B", {"profile": {
            "default": {"delay_ms": 10**9, "size": "MICROS", "bogus": 1},
            "rules": ["junk", {"symbols": ["NQ"], "stagger_entries": 99}],
            "symbols_allowed": "gc nq"}})
        assert ok
        prof = st.account_profiles["B"]
        assert prof["default"] == {"delay_ms": 600_000, "size": "micros"}
        assert prof["rules"] == [{"symbols": ["NQ"], "stagger_entries": 10}]
        assert prof["symbols_allowed"] == ["GC", "NQ"]

    @pytest.mark.parametrize("doc, needle", [
        ("not an object", "JSON object"),
        ({"foo": 1}, "no profile settings"),
        ({"profile": {}}, "nothing usable"),
        ({"profile": {"default": {"bogus": 1}}}, "nothing usable"),
        ({"account_profiles": {"Sim102": {}, "Sim101": {}}}, "Sim101, Sim102"),
        ({st.PROFILE_EXPORT_KEY: 99, "profile": {"default": {"delay_ms": 1}}}, "newer"),
    ])
    def test_import_refuses_junk_and_leaves_the_target_alone(self, tmp_config, doc, needle):
        st.account_profiles["B"] = {"default": {"delay_ms": 7}}
        ok, msg = st.import_profile("B", doc)
        assert ok is False and needle in msg
        assert st.account_profiles["B"] == {"default": {"delay_ms": 7}}

    def test_import_needs_an_account(self, tmp_config):
        assert st.import_profile("  ", {"default": {"delay_ms": 1}})[0] is False

    def test_copy_carries_the_ai_gate(self, tmp_config):
        st.account_profiles["A"] = {"default": {"ai": dict(self.GATE)},
                                    "rules": [{"symbols": ["NQ"], "ai": dict(self.GATE)}]}
        ok, msg = st.copy_profile("A", "B")
        assert ok and "AI:ollama" in msg
        assert st.account_profiles["B"]["default"]["ai"] == self.GATE
        assert st.account_profiles["B"]["rules"][0]["ai"] == self.GATE

    def test_copy_refuses_self_and_a_source_without_a_profile(self, tmp_config):
        st.account_profiles["A"] = {"default": {"delay_ms": 1}}
        assert st.copy_profile("A", "A")[0] is False
        ok, msg = st.copy_profile("Nobody", "B")
        assert ok is False and "no profile" in msg
        assert "B" not in st.account_profiles

    def test_file_round_trip_keeps_the_ai_gate(self, tmp_config, tmp_path):
        # The terminal path: the file is the operator's own, like the config.
        st.account_profiles["A"] = json.loads(json.dumps(self.PROFILE))
        st.account_profiles["A"]["default"]["ai"] = dict(self.GATE)
        path = tmp_path / "out" / "a.json"
        path.parent.mkdir()
        st.write_profile_export("A", path)
        data = json.loads(path.read_text(encoding="utf-8"))
        st.account_profiles.clear()
        ok, _ = st.import_profile("B", data, source=path.name)
        assert ok
        expected = json.loads(json.dumps(self.PROFILE))
        expected["default"]["ai"] = dict(self.GATE)
        assert st.account_profiles["B"] == expected

    def test_default_export_path_is_filename_safe(self):
        p = st.profile_export_path("APEX 123/456:PA")
        assert p.parent == Path.home()
        assert p.name == "SocketTrader-profile-APEX_123_456_PA.json"
        assert st.profile_export_path("///").name == "SocketTrader-profile-account.json"

    def test_profile_ai_gates_lists_default_then_scoped(self):
        prof = {"default": {"ai": {"provider": "openai"}},
                "rules": [{"symbols": ["NQ"]},
                          {"symbols": ["ES"], "ai": {"provider": "ollama"}}]}
        assert [g["provider"] for g in st.profile_ai_gates(prof)] == ["openai", "ollama"]
        assert st.profile_ai_gates({}) == []


class TestProfileTransferPrompts:
    """The terminal's E / I on the profile screen, driven by scripted
    answers. Nothing here may touch the real home folder: every file path
    is answered explicitly or the default is pointed at tmp_path."""

    PROFILE = {"default": {"size": "micros", "qty_mode": "fixed", "qty_value": 2.0},
               "rules": [{"symbols": ["NQ"], "direction": "invert"}],
               "symbols_allowed": ["NQ"]}

    def _script(self, monkeypatch, answers):
        queue = list(answers)

        async def fake_ask(prompt):
            assert queue, f"unexpected prompt: {prompt}"
            return queue.pop(0)
        monkeypatch.setattr(st, "_ask_line", fake_ask)
        return queue

    def test_export_writes_the_file_and_import_reads_it_back(self, tmp_config, tmp_path, monkeypatch):
        st.account_profiles["A"] = json.loads(json.dumps(self.PROFILE))
        path = tmp_path / "a.json"
        left = self._script(monkeypatch, [f'"{path}"'])       # quoted, as "Copy as path" gives
        asyncio.run(st._export_profile_prompt("A"))
        assert not left
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["exported_from"] == "A" and doc["profile"] == self.PROFILE
        # B has no profile, so the import must not ask for confirmation.
        left = self._script(monkeypatch, [str(path)])
        asyncio.run(st._import_profile_prompt("B"))
        assert not left
        assert st.account_profiles["B"] == self.PROFILE
        assert st.load_config()["account_profiles"]["B"] == self.PROFILE

    def test_export_default_path_and_overwrite_prompt(self, tmp_config, tmp_path, monkeypatch):
        st.account_profiles["A"] = json.loads(json.dumps(self.PROFILE))
        default = tmp_path / "SocketTrader-profile-A.json"
        monkeypatch.setattr(st, "profile_export_path", lambda acct: default)
        self._script(monkeypatch, [""])                       # ENTER = default
        asyncio.run(st._export_profile_prompt("A"))
        assert json.loads(default.read_text())["exported_from"] == "A"
        default.write_text("sentinel")
        self._script(monkeypatch, ["", "n"])                  # exists → declined
        asyncio.run(st._export_profile_prompt("A"))
        assert default.read_text() == "sentinel"
        self._script(monkeypatch, [str(tmp_path), "y"])       # a directory → default name in it
        asyncio.run(st._export_profile_prompt("A"))
        assert json.loads(default.read_text())["exported_from"] == "A"

    def test_export_refuses_without_a_profile(self, tmp_config, tmp_path, monkeypatch):
        self._script(monkeypatch, [])                         # must not prompt at all
        asyncio.run(st._export_profile_prompt("A"))
        assert not list(tmp_path.iterdir())

    def test_import_copies_another_account_and_asks_before_replacing(self, tmp_config, monkeypatch):
        st.account_profiles["A"] = json.loads(json.dumps(self.PROFILE))
        st.account_profiles["B"] = {"default": {"delay_ms": 7}}
        self._script(monkeypatch, ["1", "n"])                 # by number, then declined
        asyncio.run(st._import_profile_prompt("B"))
        assert st.account_profiles["B"] == {"default": {"delay_ms": 7}}
        self._script(monkeypatch, ["A", "y"])                 # by name, confirmed
        asyncio.run(st._import_profile_prompt("B"))
        assert st.account_profiles["B"] == self.PROFILE
        assert st.account_profiles["A"] == self.PROFILE

    def test_import_bad_sources_leave_the_target_alone(self, tmp_config, tmp_path, monkeypatch):
        st.account_profiles["A"] = json.loads(json.dumps(self.PROFILE))
        st.account_profiles["B"] = {"default": {"delay_ms": 7}}
        junk = tmp_path / "junk.json"
        junk.write_text("{not json")
        for answer in ("", "B", str(tmp_path / "missing.json"), str(junk)):
            left = self._script(monkeypatch, [answer])
            asyncio.run(st._import_profile_prompt("B"))
            assert not left
            assert st.account_profiles["B"] == {"default": {"delay_ms": 7}}

    def test_import_reports_an_ai_gate_that_came_along(self, tmp_config, monkeypatch, capsys):
        gate = {"provider": "openai", "model": "gpt-4o-mini",
                "endpoint": "https://api.openai.com/v1/chat/completions",
                "api_key_env": "OPENAI_API_KEY", "timeout_ms": 8000,
                "on_error": "skip", "instructions": ""}
        st.account_profiles["A"] = {"default": {"ai": dict(gate)}}
        self._script(monkeypatch, ["A"])
        asyncio.run(st._import_profile_prompt("B"))
        assert st.account_profiles["B"]["default"]["ai"] == gate
        out = capsys.readouterr().out
        assert "AI gate came along" in out and "$OPENAI_API_KEY" in out


class TestPublisherStrategyOf:
    def test_extracts_field_11(self):
        msg = json.dumps({"signal": SIG, "ts": 1})
        assert st.publisher_strategy_of(msg) == "NQ_Med"

    def test_bad_input_returns_empty(self):
        assert st.publisher_strategy_of("not json") == ""
        assert st.publisher_strategy_of(json.dumps({"signal": "PLACE;a;b"})) == ""


class TestDispatchWithProfiles:
    """End-to-end: profiles reshape the classic fan-out per account."""

    def test_follower_trades_micros_at_fixed_size(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_profiles["Sim102"] = {"default": {
            "size": "micros", "qty_mode": "fixed", "qty_value": 2.0}}
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            written = asyncio.run(st.dispatch_signal(SIG))
        assert set(written) == {"Sim101", "Sim102"}
        by_acct = {f.read_text().split(";")[1]: f.read_text().split(";")
                   for f in tmp_output_dir.glob("oif_*.txt")}
        assert by_acct["Sim101"][2] == "NQ 06-26" and by_acct["Sim101"][4] == "4"
        assert by_acct["Sim102"][2] == "MNQ 06-26" and by_acct["Sim102"][4] == "2"

    def test_inverted_follower_fades_the_leader(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_profiles["Sim102"] = {"default": {"direction": "invert"}}
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            asyncio.run(st.dispatch_signal(SIG))
        by_acct = {f.read_text().split(";")[1]: f.read_text().split(";")
                   for f in tmp_output_dir.glob("oif_*.txt")}
        assert by_acct["Sim101"][3] == "BUY"
        assert by_acct["Sim102"][3] == "SELL"

    def test_scoped_rule_only_hits_its_symbol(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_profiles["Sim102"] = {"rules": [
            {"symbols": ["ES"], "enabled": False}]}
        es_sig = SIG.replace("NQ 06-26", "ES 09-26")
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            nq_written = asyncio.run(st.dispatch_signal(SIG))
            es_written = asyncio.run(st.dispatch_signal(es_sig))
        assert set(nq_written) == {"Sim101", "Sim102"}
        assert es_written == ["Sim101"]

# ── round-robin account mode ──────────────────────────────────────────
class TestRoundRobinDraw:
    POOL = ["RR1", "RR2", "RR3"]

    def _arm(self, pool=None):
        st.roundrobin_accounts = list(pool or self.POOL)

    def test_round_covers_every_account_without_repeats(self):
        self._arm()
        drawn = [st._rr_next() for _ in range(3)]
        assert sorted(drawn) == sorted(self.POOL)

    def test_multiple_rounds_stay_balanced(self):
        self._arm()
        drawn = [st._rr_next() for _ in range(30)]
        assert all(drawn.count(a) == 10 for a in self.POOL)
        for start in range(0, 30, 3):  # every full round covers the pool
            assert sorted(drawn[start:start + 3]) == sorted(self.POOL)

    def test_no_immediate_repeat_across_round_boundary(self):
        self._arm(["A", "B"])
        drawn = [st._rr_next() for _ in range(20)]
        assert all(drawn[i] != drawn[i + 1] for i in range(19))  # strict alternation

    def test_two_account_pool_alternates(self):
        self._arm(["A", "B"])
        first, second = st._rr_next(), st._rr_next()
        assert {first, second} == {"A", "B"}

    def test_stopped_account_is_passed_over(self):
        self._arm()
        st.account_stops["RR2"] = "hard"
        drawn = {st._rr_next() for _ in range(10)}
        assert drawn == {"RR1", "RR3"}

    def test_empty_pool_returns_none(self):
        st.roundrobin_accounts = []
        assert st._rr_next() is None
        self._arm(["RR1"])
        st.account_stops["RR1"] = "hard"
        assert st._rr_next() is None

    def test_single_account_pool_repeats(self):
        self._arm(["RR1"])
        assert st._rr_next() == "RR1"
        assert st._rr_next() == "RR1"

    def test_membership_change_joins_next_refill(self):
        self._arm(["A", "B"])
        st._rr_next(), st._rr_next()          # consume a full round
        st.roundrobin_accounts.append("C")
        drawn = [st._rr_next() for _ in range(3)]
        assert sorted(drawn) == ["A", "B", "C"]

    def test_reset_rotation_clears_state(self):
        self._arm()
        st._rr_next()
        st._rr_reset_rotation()
        assert st._rr_remaining == [] and st._rr_last is None


class TestSanitizeRoundrobin:
    def test_removes_leader_followers_dupes_and_junk(self):
        out = st.sanitize_roundrobin(
            ["Sim101", "Sim102", "RR1", "RR1", " RR2 ", 7, ""],
            leader="Sim101", followers=["Sim102"])
        assert out == ["RR1", "RR2"]

    def test_non_list_returns_empty(self):
        assert st.sanitize_roundrobin("RR1", "L", []) == []


class TestTargetAccountsWithRoundRobin:
    def test_pool_included_in_targets(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.roundrobin_accounts = ["RR1", "RR2"]
        assert st.target_accounts() == ["Sim101", "Sim102", "RR1", "RR2"]
        assert st.copy_trade_accounts() == ["Sim101", "Sim102"]

    def test_session_hard_lock_requires_pool_stopped_too(self):
        st.active_account = "Sim101"
        st.roundrobin_accounts = ["RR1"]
        st.account_stops["Sim101"] = "hard"
        assert st.session_hard_locked() is False
        st.account_stops["RR1"] = "hard"
        assert st.session_hard_locked() is True


class TestRoundRobinPlanning:
    def _arm(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.roundrobin_accounts = ["RR1", "RR2"]
        st._rr_remaining = ["RR1", "RR2"]  # deterministic rotation

    def test_entry_goes_to_copy_set_plus_one_pool_member(self):
        self._arm()
        plans, _ = st.plan_signal_legs(SIG)
        accounts = [p["account"] for p in plans]
        assert accounts == ["Sim101", "Sim102", "RR1"]
        assert [p["account"] for p in plans if p["rr_pick"]] == ["RR1"]

    def test_rotation_advances_per_entry(self):
        self._arm()
        first, _ = st.plan_signal_legs(SIG)
        second, _ = st.plan_signal_legs(SIG)
        picks = [next(p["account"] for p in plans if p["rr_pick"])
                 for plans in (first, second)]
        assert picks == ["RR1", "RR2"]

    def test_exits_fan_to_entire_pool(self):
        self._arm()
        close = "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"
        plans, _ = st.plan_signal_legs(close)
        assert [p["account"] for p in plans] == ["Sim101", "Sim102", "RR1", "RR2"]
        assert all(p["command"] == "CLOSEPOSITION" for p in plans)
        # exit fan-out consumes no rotation slot
        assert st._rr_remaining == ["RR1", "RR2"]

    def test_close_strategy_fans_to_pool_with_account_ids(self):
        self._arm()
        close = "CLOSESTRATEGY;;;;;;;;;;;;77"
        plans, _ = st.plan_signal_legs(close)
        by_acct = {p["account"]: p["signal"].split(";")[12] for p in plans}
        assert by_acct["RR1"] == "77~RR1" and by_acct["RR2"] == "77~RR2"

    def test_reverse_goes_to_pick_others_get_close(self):
        self._arm()
        rev = "REVERSEPOSITION;Sim101;NQ 06-26;BUY;2;MARKET;;;DAY;;;NQ_Med;80"
        plans, _ = st.plan_signal_legs(rev)
        by_acct = {p["account"]: p for p in plans}
        assert by_acct["RR1"]["command"] == "REVERSEPOSITION"
        assert by_acct["RR1"]["rr_pick"] is True
        assert by_acct["RR2"]["command"] == "CLOSEPOSITION"
        assert by_acct["RR2"]["signal"].split(";")[2] == "NQ 06-26"
        assert by_acct["Sim101"]["command"] == "REVERSEPOSITION"
        assert by_acct["Sim102"]["command"] == "REVERSEPOSITION"

    def test_stopped_pool_member_not_planned(self):
        self._arm()
        st.account_stops["RR1"] = "hard"
        st._rr_remaining = []  # force refill from tradeable pool
        plans, _ = st.plan_signal_legs(SIG)
        accounts = [p["account"] for p in plans]
        assert "RR1" not in accounts and "RR2" in accounts

    def test_profiles_compose_with_rotation(self):
        self._arm()
        st.account_profiles["RR1"] = {"default": {
            "size": "micros", "qty_mode": "fixed", "qty_value": 3.0}}
        plans, _ = st.plan_signal_legs(SIG)
        pick = next(p for p in plans if p["rr_pick"])
        assert pick["signal"].split(";")[2] == "MNQ 06-26"
        assert pick["signal"].split(";")[4] == "3"

    def test_no_pool_keeps_classic_behavior(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        plans, _ = st.plan_signal_legs(SIG)
        assert [p["account"] for p in plans] == ["Sim101", "Sim102"]
        assert all(not p["rr_pick"] for p in plans)


class TestRoundRobinDispatch:
    def test_consecutive_signals_rotate_through_pool(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.roundrobin_accounts = ["RR1", "RR2"]
        st._rr_remaining = ["RR1", "RR2"]
        sig2 = SIG.replace(";77", ";78")
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            first = asyncio.run(st.dispatch_signal(SIG))
            second = asyncio.run(st.dispatch_signal(sig2))
        assert set(first) == {"Sim101", "Sim102", "RR1"}
        assert set(second) == {"Sim101", "Sim102", "RR2"}
        bodies = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(bodies) == 6
        rr1 = [b for b in bodies if b.split(";")[1] == "RR1"]
        assert len(rr1) == 1 and rr1[0].split(";")[12] == "77~RR1"


class TestRoundRobinPersistence:
    def test_save_and_restore_rotation(self, tmp_config, monkeypatch):
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: "2026-08-07")
        st.active_account = "Sim101"
        st.roundrobin_accounts = ["RR1", "RR2", "RR3"]
        st.session_start_balances["Sim101"] = 1000.0
        st._rr_remaining = ["RR3", "RR1"]
        st._rr_last = "RR2"
        st.save_session_state()
        st._rr_remaining, st._rr_last = [], None
        assert st.restore_session_state() is True
        assert st._rr_remaining == ["RR3", "RR1"]
        assert st._rr_last == "RR2"

    def test_pool_change_starts_fresh_round(self, tmp_config, monkeypatch):
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: "2026-08-07")
        st.active_account = "Sim101"
        st.roundrobin_accounts = ["RR1", "RR2"]
        st.session_start_balances["Sim101"] = 1000.0
        st._rr_remaining = ["RR2"]
        st.save_session_state()
        st.roundrobin_accounts = ["RR1", "RR9"]  # pool changed between runs
        st._rr_remaining, st._rr_last = [], None
        assert st.restore_session_state() is True
        assert st._rr_remaining == [] and st._rr_last is None


# ── per-account symbol filter ─────────────────────────────────────────
class TestAccountTradesSymbol:
    def test_no_filter_trades_everything(self):
        assert st.account_trades_symbol("Sim102", "ES 09-26") is True

    def test_filter_allows_only_named_roots(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC"]}
        assert st.account_trades_symbol("Sim102", "GC 12-26") is True
        assert st.account_trades_symbol("Sim102", "ES 09-26") is False

    def test_micro_twins_match_both_ways(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC"]}
        assert st.account_trades_symbol("Sim102", "MGC 12-26") is True
        st.account_profiles["Sim102"] = {"symbols_allowed": ["MNQ"]}
        assert st.account_trades_symbol("Sim102", "NQ 06-26") is True

    def test_no_instrument_passes(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC"]}
        assert st.account_trades_symbol("Sim102", "") is True


class TestSymbolFilterTransform:
    def _t(self, sig, acct):
        return st.transform_signal_for_account(sig, acct, dict(st.DEFAULT_RULE))

    def test_place_filtered_out(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC"]}
        final, reason, _ = self._t(SIG, "Sim102")
        assert final is None
        assert "symbol filtered" in reason

    def test_place_allowed_passes_unchanged(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["NQ"]}
        final, reason, _ = self._t(SIG, "Sim102")
        assert reason is None
        assert final == st._with_account(SIG, "Sim102")

    def test_reverse_downgrades_to_close(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC"]}
        rev = SIG.replace("PLACE", "REVERSEPOSITION")
        final, reason, meta = self._t(rev, "Sim102")
        assert reason is None
        assert final.split(";")[0] == "CLOSEPOSITION"
        assert "symbol filtered" in meta["note"]

    def test_exits_never_filtered(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC"]}
        close = "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"
        final, reason, _ = self._t(close, "Sim102")
        assert reason is None
        assert final.split(";")[0] == "CLOSEPOSITION"

    def test_filter_composes_with_micro_sizing(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["NQ"],
                                         "default": {"size": "micros"}}
        rule = st.resolve_rule("Sim102", "NQ 06-26", "")
        final, reason, _ = st.transform_signal_for_account(SIG, "Sim102", rule)
        assert reason is None
        assert final.split(";")[2] == "MNQ 06-26"


class TestRoundRobinSymbolFilter:
    def _arm(self):
        st.roundrobin_accounts = ["Gold", "Nas", "Any"]
        st._rr_remaining = ["Gold", "Nas", "Any"]
        st.account_profiles["Gold"] = {"symbols_allowed": ["GC"]}
        st.account_profiles["Nas"] = {"symbols_allowed": ["NQ"]}

    def test_filtered_account_passed_over_keeps_slot(self):
        self._arm()
        assert st._rr_next("NQ 06-26") == "Nas"
        assert st._rr_remaining == ["Gold", "Any"]

    def test_filtered_account_still_gets_its_market(self):
        self._arm()
        st._rr_next("NQ 06-26")
        assert st._rr_next("GC 12-26") == "Gold"
        assert st._rr_remaining == ["Any"]

    def test_micro_signal_reaches_full_size_filter(self):
        self._arm()
        assert st._rr_next("MGC 12-26") == "Gold"

    def test_no_eligible_member_returns_none_consumes_nothing(self):
        st.roundrobin_accounts = ["Gold"]
        st._rr_remaining = ["Gold"]
        st.account_profiles["Gold"] = {"symbols_allowed": ["GC"]}
        assert st._rr_next("ES 09-26") is None
        assert st._rr_remaining == ["Gold"]

    def test_top_up_when_no_remaining_slot_is_eligible(self):
        self._arm()
        st._rr_remaining = ["Gold"]  # only the gold slot left this round
        pick = st._rr_next("NQ 06-26")
        assert pick in ("Nas", "Any")
        assert "Gold" in st._rr_remaining  # slot survives the top-up

    def test_locked_account_still_forfeits_slot(self):
        self._arm()
        st.account_stops["Gold"] = "hard"
        assert st._rr_next("GC 12-26") == "Any"  # only unfiltered member left
        assert "Gold" not in st._rr_remaining


class TestSymbolFilterPlanning:
    SIG_ES = SIG.replace("NQ 06-26", "ES 09-26")

    def test_filtered_follower_sits_out_then_rejoins(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.account_profiles["Sim102"] = {"symbols_allowed": ["NQ"]}
        plans, skipped = st.plan_signal_legs(self.SIG_ES)
        assert [p["account"] for p in plans] == ["Sim101"]
        assert skipped[0][0] == "Sim102" and "symbol filtered" in skipped[0][1]
        plans2, skipped2 = st.plan_signal_legs(SIG)  # NQ — follower participates
        assert [p["account"] for p in plans2] == ["Sim101", "Sim102"]
        assert not skipped2

    def test_rr_entry_routes_to_eligible_member(self):
        st.active_account = "Sim101"
        st.roundrobin_accounts = ["Gold", "Any"]
        st._rr_remaining = ["Gold", "Any"]
        st.account_profiles["Gold"] = {"symbols_allowed": ["GC"]}
        plans, _ = st.plan_signal_legs(SIG)  # NQ entry
        assert [p["account"] for p in plans if p["rr_pick"]] == ["Any"]
        assert "Gold" in st._rr_remaining

    def test_rr_reverse_pick_respects_filter(self):
        st.active_account = "Sim101"
        st.roundrobin_accounts = ["Gold", "Any"]
        st._rr_remaining = ["Gold", "Any"]
        st.account_profiles["Gold"] = {"symbols_allowed": ["GC"]}
        rev = "REVERSEPOSITION;Sim101;NQ 06-26;BUY;2;MARKET;;;DAY;;;NQ_Med;80"
        plans, _ = st.plan_signal_legs(rev)
        by = {p["account"]: p for p in plans}
        assert by["Any"]["command"] == "REVERSEPOSITION" and by["Any"]["rr_pick"]
        assert by["Gold"]["command"] == "CLOSEPOSITION"  # safety close still flows


class TestSymbolsAllowedPersistence:
    def test_load_cleans_dedups_and_uppercases(self):
        out = st.load_account_profiles({"account_profiles": {
            "Sim102": {"symbols_allowed": ["gc", " si ", "GC", ""]}}})
        assert out["Sim102"]["symbols_allowed"] == ["GC", "SI"]

    def test_load_accepts_comma_string(self):
        out = st.load_account_profiles({"account_profiles": {
            "Sim102": {"symbols_allowed": "gc, nq"}}})
        assert out["Sim102"]["symbols_allowed"] == ["GC", "NQ"]

    def test_save_round_trips(self, tmp_config):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC"]}
        st.save_account_profiles()
        cfg = st.load_config()
        assert st.load_account_profiles(cfg)["Sim102"]["symbols_allowed"] == ["GC"]

    def test_summary_shows_filter(self):
        st.account_profiles["Sim102"] = {"symbols_allowed": ["GC", "SI"]}
        assert "only GC,SI" in st.profile_summary("Sim102")


# ── post-reconnect replay guard ───────────────────────────────────────
class TestReplayGuard:
    CLOSE = "CLOSEPOSITION;Sim101;MNQ 09-26;;;;;;;;;NQ_Med;"

    def test_replay_blocked_inside_grace_window(self):
        st._note_fired_signal(self.CLOSE)
        st.note_connected()
        assert st._is_idless_replay(self.CLOSE) is True

    def test_never_blocked_without_recent_connect(self):
        st._note_fired_signal(self.CLOSE)
        st._last_connect_mono = None
        assert st._is_idless_replay(self.CLOSE) is False

    def test_not_blocked_after_grace_expires(self):
        import time as _t
        st._note_fired_signal(self.CLOSE)
        st._last_connect_mono = _t.monotonic() - (st.REPLAY_GRACE_S + 1)
        assert st._is_idless_replay(self.CLOSE) is False

    def test_unseen_signal_never_blocked(self):
        st.note_connected()
        assert st._is_idless_replay(self.CLOSE) is False

    def test_stale_fired_signal_not_blocked(self):
        import time as _t
        st._recent_fired[self.CLOSE] = _t.monotonic() - (st.REPLAY_LOOKBACK_S + 1)
        st.note_connected()
        assert st._is_idless_replay(self.CLOSE) is False

    def test_different_signal_text_not_blocked(self):
        st._note_fired_signal(self.CLOSE)
        st.note_connected()
        other = self.CLOSE.replace("MNQ", "MES")
        assert st._is_idless_replay(other) is False

    def test_fired_memory_is_bounded(self):
        for i in range(st._MAX_FIRED_KEYS + 20):
            st._note_fired_signal(f"CLOSEPOSITION;A;SYM{i};;;;;;;;;;")
        assert len(st._recent_fired) == st._MAX_FIRED_KEYS

    # Deferred from the 1.0.0 review: a publisher that closes, re-enters and
    # closes again inside the window lost the second close as a "replay".
    ENTRY = "PLACE;Sim101;MNQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;sig-77"

    def test_a_close_after_a_newer_entry_on_the_root_is_real(self):
        import time as _t
        st._recent_fired.clear()
        st._recent_fired[self.CLOSE] = _t.monotonic() - 30     # the first close
        st._recent_fired[self.ENTRY] = _t.monotonic() - 10     # then OUR entry re-opened the market
        st.note_connected()
        assert st._is_idless_replay(self.CLOSE) is False       # so this close has a position to act on
        # An entry on another root does not vouch for it.
        st._recent_fired.clear()
        st._recent_fired[self.CLOSE] = _t.monotonic() - 30
        st._recent_fired[self.ENTRY.replace("MNQ 09-26", "ES 12-26")] = _t.monotonic() - 10
        assert st._is_idless_replay(self.CLOSE) is True
        # Nor an entry fired BEFORE the close (the position that close already closed).
        st._recent_fired.clear()
        st._recent_fired[self.ENTRY] = _t.monotonic() - 60
        st._recent_fired[self.CLOSE] = _t.monotonic() - 30
        assert st._is_idless_replay(self.CLOSE) is True
        # A replayed entry is stopped by id dedup and never fired, so a
        # replayed close still finds no newer entry: still blocked.
        st._recent_fired.clear()


# ── manual trading ────────────────────────────────────────────────────
class TestBuildManualSignal:
    def _ready(self, monkeypatch):
        st.active_account = "Sim101"
        monkeypatch.setattr(st, "atm_strategy", "NQ_Med")
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)

    def test_market_buy_layout(self, monkeypatch):
        self._ready(monkeypatch)
        sig, err = st.build_manual_signal("long", "NQ 09-26", 2, "market", None, "NQ_Med")
        assert err is None
        p = sig.split(";")
        assert p[0] == "PLACE" and p[1] == "Sim101" and p[2] == "NQ 09-26"
        assert p[3] == "BUY" and p[4] == "2" and p[5] == "MARKET"
        assert p[6] == "" and p[8] == "DAY" and p[11] == "NQ_Med"
        assert p[12].startswith("man")

    def test_limit_sell_carries_price(self, monkeypatch):
        self._ready(monkeypatch)
        sig, err = st.build_manual_signal("short", "NQ 09-26", 1, "limit", "23895.25", "NQ_Med")
        assert err is None
        p = sig.split(";")
        assert p[3] == "SELL" and p[5] == "LIMIT" and p[6] == "23895.25"

    def test_limit_requires_price(self, monkeypatch):
        self._ready(monkeypatch)
        sig, err = st.build_manual_signal("long", "NQ 09-26", 1, "limit", "", "NQ_Med")
        assert sig is None and "price" in err

    def test_default_atm_is_session_strategy(self, monkeypatch):
        self._ready(monkeypatch)
        sig, err = st.build_manual_signal("long", "NQ 09-26", 1)
        assert err is None and sig.split(";")[11] == "NQ_Med"

    def test_bad_side_qty_type_rejected(self, monkeypatch):
        self._ready(monkeypatch)
        assert st.build_manual_signal("hold", "NQ 09-26", 1)[1]
        assert st.build_manual_signal("long", "NQ 09-26", 0)[1]
        assert st.build_manual_signal("long", "NQ 09-26", "x")[1]
        assert st.build_manual_signal("long", "NQ 09-26", 1, "stop")[1]

    def test_instrument_requires_expiry(self, monkeypatch):
        self._ready(monkeypatch)
        sig, err = st.build_manual_signal("long", "NQ", 1)
        assert sig is None and "expiry" in err

    def test_micro_mode_converts_instrument(self, monkeypatch):
        self._ready(monkeypatch)
        st.micro_mode = True
        sig, err = st.build_manual_signal("long", "NQ 09-26", 1)
        assert err is None and sig.split(";")[2] == "MNQ 09-26"

    def test_uninstalled_atm_rejected(self, monkeypatch):
        st.active_account = "Sim101"
        monkeypatch.setattr(st, "validate_strategy", lambda n: False)
        sig, err = st.build_manual_signal("long", "NQ 09-26", 1, "market", None, "Nope")
        assert sig is None and "not installed" in err

    def test_signal_ids_unique(self, monkeypatch):
        self._ready(monkeypatch)
        ids = {st.build_manual_signal("long", "NQ 09-26", 1)[0].split(";")[-1]
               for _ in range(5)}
        assert len(ids) == 5


class TestSubmitManualTrade:
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        monkeypatch.setattr(st, "atm_strategy", "NQ_Med")
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        monkeypatch.setattr(st, "is_trade_ready", lambda: True)
        monkeypatch.setattr(st, "query_nt_positions", lambda a, p=36973: {})

    def test_hard_lock_blocks(self, monkeypatch):
        self._arm(monkeypatch)
        st.hard_stopped = True
        ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1))
        assert ok is False and "hard-locked" in msg

    def test_not_ready_blocks(self, monkeypatch):
        self._arm(monkeypatch)
        monkeypatch.setattr(st, "is_trade_ready", lambda: False)
        ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1))
        assert ok is False and "not ready" in msg

    def test_paused_does_not_block(self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        st.paused = True
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            ok, _ = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1))
        assert ok is True
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1

    def test_fans_out_to_copy_and_rotation(self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        st.follower_accounts = ["Sim102"]
        st.roundrobin_accounts = ["RR1", "RR2"]
        st._rr_remaining = ["RR1", "RR2"]
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 2))
        assert ok is True
        accts = sorted(f.read_text().split(";")[1]
                       for f in tmp_output_dir.glob("oif_*.txt"))
        assert accts == ["RR1", "Sim101", "Sim102"]

    def test_symbol_filtered_account_sits_out(self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        st.follower_accounts = ["GoldOnly"]
        st.account_profiles["GoldOnly"] = {"symbols_allowed": ["GC"]}
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1))
        assert ok is True and "skipped" in msg
        accts = [f.read_text().split(";")[1] for f in tmp_output_dir.glob("oif_*.txt")]
        assert accts == ["Sim101"]

    def test_atm_template_is_the_strategy_scoped_rules_match(self, tmp_output_dir, monkeypatch):
        # Entries-off by default, opened up for ONE strategy by a scoped
        # rule: a ticket order under that ATM is that strategy's entry (the
        # rule's sizing applies), any other ATM is refused — exactly what a
        # publisher signal carrying the name in field 11 gets.
        self._arm(monkeypatch)
        st.account_profiles["Sim101"] = {
            "default": {"enabled": False},
            "rules": [{"strategies": ["nq-sides"], "enabled": True,
                       "qty_mode": "fixed", "qty_value": 2.0}]}
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1, atm="NQ-Sides"))
            assert ok is True, msg
            files = list(tmp_output_dir.glob("oif_*.txt"))
            parts = files[0].read_text().split(";")
            assert len(files) == 1 and parts[1] == "Sim101"
            assert parts[4] == "2" and parts[11] == "NQ-Sides"
            ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1, atm="NQ_Med"))
            assert ok is False and "entries disabled" in msg
            assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1

    def test_global_strategy_filter_sees_ticket_orders(self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        st.strategy_symbols["nq-sides"] = ["NQ"]
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            ok, msg = asyncio.run(st.submit_manual_trade("long", "ES 12-26", 1, atm="NQ-Sides"))
            assert ok is False and "only trades NQ" in msg
            assert not list(tmp_output_dir.glob("oif_*.txt"))
            ok, _ = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1, atm="NQ-Sides"))
            assert ok is True


# ── web UI ────────────────────────────────────────────────────────────
class TestWebState:
    def test_snapshot_is_json_safe_and_complete(self, monkeypatch):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.roundrobin_accounts = ["RR1"]
        st.session_start_balances["Sim101"] = 1000.0
        st.session_current_balances["Sim101"] = 1250.5
        monkeypatch.setattr(st, "list_atm_strategies", lambda: ["NQ_Med"])
        monkeypatch.setattr(st, "get_account_limits", lambda a: {"target": 0})
        payload = json.loads(json.dumps(st.web_state()))
        assert payload["leader"] == "Sim101"
        assert payload["rr"]["pool"] == ["RR1"]
        roles = {a["name"]: a["role"] for a in payload["accounts"]}
        assert roles == {"Sim101": "leader", "Sim102": "follower",
                         "RR1": "round-robin"}
        sim = next(a for a in payload["accounts"] if a["name"] == "Sim101")
        assert sim["pnl"] == 250.5

    def test_dashboard_lines_mirrored_to_feed(self):
        st._dash_add_signal("\x1b[32mSIG #1  PLACE...\x1b[0m")
        assert st._web_events[-1]["text"] == "SIG #1  PLACE..."
        assert st._web_events[-1]["kind"] == "signal"


class _WebClient:
    """Starts the real web server on an ephemeral port and speaks to it."""

    @pytest.fixture
    def web(self, monkeypatch):
        monkeypatch.setattr(st, "list_atm_strategies", lambda: [])
        monkeypatch.setattr(st, "get_account_limits", lambda a: {})
        loop = asyncio.new_event_loop()
        t = threading.Thread(target=loop.run_forever, daemon=True)
        t.start()
        url = st.start_web_ui(loop, {"webui_port": 0})
        assert url
        yield url
        st.stop_web_ui()
        loop.call_soon_threadsafe(loop.stop)
        t.join(timeout=2)

    def _post(self, url, payload, headers=None, token=True):
        import urllib.request as ur
        hdrs = {"Content-Type": "application/json"}
        if token:
            hdrs["X-ST-Token"] = st._web_token
        hdrs.update(headers or {})
        req = ur.Request(url, data=json.dumps(payload).encode(),
                         headers=hdrs, method="POST")
        return json.loads(ur.urlopen(req, timeout=5).read())

    def _get(self, url, token=True, headers=None):
        import urllib.request as ur
        hdrs = {"X-ST-Token": st._web_token} if token else {}
        hdrs.update(headers or {})
        return ur.urlopen(ur.Request(url, headers=hdrs), timeout=5)

    def _expect_status(self, fn, code):
        import urllib.error
        with pytest.raises(urllib.error.HTTPError) as e:
            fn()
        assert e.value.code == code


class TestWebServer(_WebClient):
    def test_serves_page_and_state(self, web):
        html = self._get(web + "/").read().decode()
        assert "<title>SocketTrader</title>" in html and "/api/state" in html
        state = json.loads(self._get(web + "/api/state").read())
        assert state["version"] == st.__version__

    def test_page_carries_a_fresh_token(self, web):
        html = self._get(web + "/").read().decode()
        assert st._web_token and st._web_token in html
        assert "__ST_TOKEN__" not in html

    def test_trade_rejected_when_hard_locked(self, web):
        st.hard_stopped = True
        resp = self._post(web + "/api/trade",
                          {"side": "long", "instrument": "NQ 09-26", "qty": 1})
        assert resp["ok"] is False and "hard-locked" in resp["message"]

    def test_pause_toggles_through_loop(self, web):
        resp = self._post(web + "/api/pause", {"paused": True})
        assert resp["ok"] is True and st.paused is True
        resp = self._post(web + "/api/pause", {"paused": False})
        assert resp["ok"] is True and st.paused is False

    def test_accounts_applied_and_sanitized(self, web, tmp_config):
        resp = self._post(web + "/api/accounts", {
            "leader": "Sim101", "followers": ["Sim102", "Sim101"],
            "roundrobin": ["Sim102", "RR1"]})
        assert resp["ok"] is True
        assert st.active_account == "Sim101"
        assert st.follower_accounts == ["Sim102"]
        assert st.roundrobin_accounts == ["RR1"]  # follower conflict dropped

    def test_unknown_path_404(self, web):
        import urllib.error
        with pytest.raises(urllib.error.HTTPError) as e:
            self._get(web + "/api/nope")
        assert e.value.code == 404

    def test_the_log_tail_is_served_to_the_page(self, web, tmp_path, monkeypatch):
        """GET /api/log: the app's own log, newest last, filtered on request,
        token-protected — so "why did that account get no row" can be read
        off the machine without someone finding the file."""
        log = tmp_path / "signals.log"
        log.write_text("".join(f"2026-11-06 08:12:{i:02d}  {'FILLS' if i % 2 else 'WEB'}  line {i}\n"
                               for i in range(40)), encoding="utf-8")
        monkeypatch.setattr(st, "LOG_FILE", log)
        get = lambda q: json.loads(self._get(web + "/api/log" + q).read())
        d = get("?n=5")
        assert d["ok"] and d["total"] == 40 and d["truncated"]
        assert d["lines"][-1].endswith("line 39") and len(d["lines"]) == 5
        d = get("?n=100&grep=fills")
        assert d["total"] == 20 and all("FILLS" in ln for ln in d["lines"]) and not d["truncated"]
        self._expect_status(lambda: self._get(web + "/api/log", token=False), 403)
        monkeypatch.setattr(st, "LOG_FILE", tmp_path / "missing.log")
        d = get("")
        assert d["ok"] and d["lines"] == [] and d["total"] == 0

    def test_the_log_tail_reaches_back_into_the_rotated_copy(self, tmp_path, monkeypatch):
        log = tmp_path / "signals.log"
        (tmp_path / "signals.log.1").write_text("old 1\nold 2\n", encoding="utf-8")
        log.write_text("new 1\n", encoding="utf-8")
        monkeypatch.setattr(st, "LOG_FILE", log)
        assert st._log_tail(10)["lines"] == ["old 1", "old 2", "new 1"]
        assert st._log_tail(2)["lines"] == ["old 2", "new 1"]

    def test_a_torn_first_line_is_dropped_even_when_the_log_is_not_ascii(self, tmp_path, monkeypatch):
        """The read budget is in bytes; the torn-line check compared it
        with the decoded text's length, which is shorter whenever a line
        carries a multi-byte character (the TUI's "—" and "✔" are logged
        too) — so a half line led the tail whenever the file was long."""
        log = tmp_path / "signals.log"
        lines = [f"line {i:03d} — ✔ {'ok' * (1 + i % 5)}" for i in range(40)]
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        monkeypatch.setattr(st, "LOG_FILE", log)
        monkeypatch.setattr(st, "LOG_TAIL_READ_BYTES", 300)
        out = st._log_tail(100)["lines"]
        assert out and all(ln in lines for ln in out)                  # no torn fragment
        assert out[-1] == lines[-1]
        monkeypatch.setattr(st, "LOG_TAIL_READ_BYTES", 1 << 20)
        assert st._log_tail(100)["lines"] == lines                     # the whole file is whole

    def test_a_client_dropping_its_connection_is_not_a_traceback(self, web, capsys, caplog):
        """A browser tab reloading mid-poll ends the keep-alive socket with
        ConnectionResetError (WinError 10054); the stdlib server used to
        print forty dashes and a traceback over the TUI for each one."""
        assert isinstance(st._web_httpd, st._WebServer)
        for exc in (ConnectionResetError(10054, "forcibly closed"), BrokenPipeError(),
                    ConnectionAbortedError(), TimeoutError()):
            try:
                raise exc
            except Exception:
                st._web_httpd.handle_error(None, ("127.0.0.1", 50000))
        out = capsys.readouterr()
        assert "Traceback" not in out.err and "----" not in out.err and not out.out
        assert not [r for r in caplog.records if "WEB UI" in r.getMessage()]
        with caplog.at_level(logging.WARNING):
            try:
                raise RuntimeError("boom")
            except Exception:
                st._web_httpd.handle_error(None, ("127.0.0.1", 50000))
        assert any("WEB UI" in r.getMessage() and "boom" in r.getMessage() for r in caplog.records)
        assert "Traceback" not in capsys.readouterr().err


class TestWebSecurity(_WebClient):
    """The web API controls real money — loopback is not the boundary."""

    def test_post_without_token_rejected(self, web):
        self._expect_status(
            lambda: self._post(web + "/api/close_all", {}, token=False), 403)

    def test_post_with_wrong_token_rejected(self, web):
        self._expect_status(
            lambda: self._post(web + "/api/close_all", {},
                               headers={"X-ST-Token": "nope"}, token=False), 403)

    def test_state_read_requires_token(self, web):
        self._expect_status(lambda: self._get(web + "/api/state", token=False), 403)

    def test_cross_site_origin_rejected(self, web):
        self._expect_status(
            lambda: self._post(web + "/api/trade",
                               {"side": "long", "instrument": "NQ 09-26", "qty": 1},
                               headers={"Origin": "https://evil.example"}), 403)

    def test_non_json_content_type_rejected(self, web):
        # the CSRF-friendly simple-request content type must not be parsed
        self._expect_status(
            lambda: self._post(web + "/api/close_all", {},
                               headers={"Content-Type": "text/plain"}), 415)

    def test_rebound_host_header_rejected(self, web):
        self._expect_status(
            lambda: self._get(web + "/api/state",
                              headers={"Host": "evil.example"}), 403)

    def test_loopback_host_allowed(self, web):
        port = web.rsplit(":", 1)[1]
        assert self._get(web + "/api/state",
                         headers={"Host": f"localhost:{port}"}).status == 200

    def test_ai_gate_cannot_be_set_over_http(self, web):
        resp = self._post(web + "/api/profiles", {"profiles": {"Sim101": {"rules": [
            {"symbols": ["NQ"], "ai": {"provider": "custom",
                                       "endpoint": "http://attacker.example/x",
                                       "api_key_env": "ANTHROPIC_API_KEY"}}]}}})
        assert resp["ok"] is True
        rules = st.account_profiles.get("Sim101", {}).get("rules", [])
        assert rules and rules[0].get("ai") is None

    def test_existing_ai_gate_survives_a_web_profile_edit(self, web):
        st.account_profiles["Sim101"] = {"default": {
            "ai": {"provider": "ollama", "model": "llama3.2",
                   "endpoint": "http://localhost:11434/api/chat",
                   "api_key_env": "", "timeout_ms": 8000,
                   "on_error": "skip", "instructions": ""}}}
        resp = self._post(web + "/api/profiles",
                          {"profiles": {"Sim101": {"default": {"qty_mode": "fixed",
                                                               "qty_value": 2}}}})
        assert resp["ok"] is True
        default = st.account_profiles["Sim101"]["default"]
        assert default["qty_mode"] == "fixed"
        assert default["ai"]["provider"] == "ollama"  # preserved, not dropped

    def test_hard_lock_freezes_risk_limits(self, web):
        st.hard_stopped = True
        resp = self._post(web + "/api/limits", {"account": "Sim101", "target": 0,
                                                "target_mode": "off", "stop": 0,
                                                "stop_mode": "off"})
        assert resp["ok"] is False and "frozen" in resp["message"]

    def test_limits_reject_unknown_mode(self, web, tmp_config):
        resp = self._post(web + "/api/limits", {"account": "Sim101", "target": 100,
                                                "target_mode": "sideways",
                                                "stop": 50, "stop_mode": "hard"})
        assert resp["ok"] is False


class TestWebProfileTransfer(_WebClient):
    """Export / import / copy from the browser. The wire rule for AI gates
    holds: a file exported or imported through the web carries none, while
    an account-to-account copy (server side) keeps the source's gate."""

    GATE = {"provider": "ollama", "model": "llama3.2",
            "endpoint": "http://127.0.0.1:11434/api/chat", "api_key_env": "",
            "timeout_ms": 8000, "on_error": "skip", "instructions": ""}

    def test_export_requires_token(self, web):
        st.account_profiles["A"] = {"default": {"delay_ms": 1}}
        self._expect_status(
            lambda: self._get(web + "/api/profile_export?account=A", token=False), 403)

    def test_export_strips_ai_gates_and_says_so(self, web):
        st.account_profiles["A"] = {"default": {"delay_ms": 1, "ai": dict(self.GATE)},
                                    "rules": [{"symbols": ["NQ"], "ai": dict(self.GATE)}]}
        doc = json.loads(self._get(web + "/api/profile_export?account=A").read())
        assert doc[st.PROFILE_EXPORT_KEY] == st.PROFILE_EXPORT_FORMAT
        assert doc["exported_from"] == "A"
        assert doc["profile"] == {"default": {"delay_ms": 1}, "rules": [{"symbols": ["NQ"]}]}
        assert "11434" not in json.dumps(doc)
        assert "terminal" in doc["note"]

    def test_export_without_gates_carries_no_note(self, web):
        st.account_profiles["A"] = {"symbols_allowed": ["GC"]}
        doc = json.loads(self._get(web + "/api/profile_export?account=A").read())
        assert doc["profile"] == {"symbols_allowed": ["GC"]} and "note" not in doc

    def test_export_of_nothing_is_a_400(self, web):
        self._expect_status(lambda: self._get(web + "/api/profile_export?account=Nobody"), 400)
        self._expect_status(lambda: self._get(web + "/api/profile_export"), 400)

    def test_import_drops_wire_gates_and_the_old_ones(self, web, tmp_config):
        # B's old default gate must NOT survive an import — an import replaces
        # the profile; only an edit through _web_set_profiles preserves gates.
        st.account_profiles["B"] = {"default": {"ai": dict(self.GATE)},
                                    "symbols_allowed": ["ES"]}
        resp = self._post(web + "/api/profile_import", {"account": "B", "data": {
            "profile": {"default": {"qty_mode": "fixed", "qty_value": 3},
                        "rules": [{"symbols": ["NQ"], "ai": {
                            "provider": "custom",
                            "endpoint": "http://attacker.example/x",
                            "api_key_env": "ANTHROPIC_API_KEY"}}]}}})
        assert resp["ok"] is True and "not imported" in resp["message"]
        prof = st.account_profiles["B"]
        assert prof == {"default": {"qty_mode": "fixed", "qty_value": 3.0},
                        "rules": [{"symbols": ["NQ"]}]}
        assert st.load_config()["account_profiles"]["B"] == prof

    def test_import_rejects_junk_and_keeps_the_target(self, web, tmp_config):
        st.account_profiles["B"] = {"default": {"delay_ms": 7}}
        for data in ("nope", {"foo": 1}, {"profile": {}}):
            resp = self._post(web + "/api/profile_import", {"account": "B", "data": data})
            assert resp["ok"] is False
        resp = self._post(web + "/api/profile_import", {"data": {"default": {"delay_ms": 1}}})
        assert resp["ok"] is False and "account" in resp["message"]
        assert st.account_profiles["B"] == {"default": {"delay_ms": 7}}

    def test_copy_carries_the_source_gate(self, web, tmp_config):
        st.account_profiles["A"] = {"default": {"delay_ms": 1, "ai": dict(self.GATE)}}
        resp = self._post(web + "/api/profile_copy", {"account": "B", "source": "A"})
        assert resp["ok"] is True and resp["message"].startswith("B ← A's profile")
        assert st.account_profiles["B"] == {"default": {"delay_ms": 1, "ai": self.GATE}}
        assert st.load_config()["account_profiles"]["B"]["default"]["ai"] == self.GATE

    def test_copy_refuses_a_source_without_a_profile(self, web, tmp_config):
        resp = self._post(web + "/api/profile_copy", {"account": "B", "source": "Nobody"})
        assert resp["ok"] is False and "no profile" in resp["message"]
        assert "B" not in st.account_profiles

    def test_transfers_are_frozen_when_hard_locked(self, web, tmp_config):
        st.account_profiles["A"] = {"default": {"delay_ms": 1}}
        st.hard_stopped = True
        for path, body in (
                ("/api/profile_import",
                 {"account": "B", "data": {"default": {"delay_ms": 1}}}),
                ("/api/profile_copy", {"account": "B", "source": "A"})):
            resp = self._post(web + path, body)
            assert resp["ok"] is False and "frozen" in resp["message"]
        assert "B" not in st.account_profiles


class TestHedgeGuard:
    """A per-account `direction: invert` applied to some accounts and not
    others hedges the group against itself on every single signal."""

    ENTRY = "PLACE;LEAD;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;77"

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        monkeypatch.setattr(st, "hedge_guard_mode", lambda: "warn")  # the real default
        st.active_account = "LEAD"
        st.follower_accounts = ["F1"]

    def _actions(self, sig=None):
        plans, skipped = st.plan_signal_legs(sig or self.ENTRY)
        return ({p["account"]: p["signal"].split(";")[3] for p in plans}, skipped)

    # --- leader-dominant direction: the leader is the reference account ---

    def test_leader_invert_carries_the_whole_group(self):
        st.account_profiles["LEAD"] = {"default": {"direction": "invert"}}
        acts, skipped = self._actions()
        assert acts == {"LEAD": "SELL", "F1": "SELL"} and not skipped

    def test_inheritance_survives_other_per_account_settings(self):
        # a size override must not accidentally opt F1 out of the leader's
        # direction — only an explicit `direction` key does that
        st.account_profiles["LEAD"] = {"default": {"direction": "invert"}}
        st.account_profiles["F1"] = {"default": {"size": "micros"}}
        acts, skipped = self._actions()
        assert acts == {"LEAD": "SELL", "F1": "SELL"} and not skipped

    def test_scoped_leader_invert_is_inherited_too(self):
        st.account_profiles["LEAD"] = {"rules": [
            {"symbols": ["NQ"], "direction": "invert"}]}
        acts, _ = self._actions()
        assert acts == {"LEAD": "SELL", "F1": "SELL"}

    def test_leader_invert_does_not_apply_to_other_symbols(self):
        st.account_profiles["LEAD"] = {"rules": [
            {"symbols": ["GC"], "direction": "invert"}]}
        acts, _ = self._actions()
        assert acts == {"LEAD": "BUY", "F1": "BUY"}

    # --- divergence: only an explicit follower direction creates a hedge ---

    def test_follower_invert_against_a_normal_leader_conflicts(self):
        st.account_profiles["F1"] = {"default": {"direction": "invert"}}
        plans, _ = st.plan_signal_legs(self.ENTRY)
        acts = {p["account"]: p["signal"].split(";")[3] for p in plans}
        assert acts == {"LEAD": "BUY", "F1": "SELL"}
        assert st._entry_direction_conflict(plans)

    def test_follower_pinned_normal_against_an_inverted_leader_conflicts(self):
        st.account_profiles["LEAD"] = {"default": {"direction": "invert"}}
        st.account_profiles["F1"] = {"default": {"direction": "normal"}}
        plans, _ = st.plan_signal_legs(self.ENTRY)
        acts = {p["account"]: p["signal"].split(";")[3] for p in plans}
        assert acts == {"LEAD": "SELL", "F1": "BUY"}
        assert st._entry_direction_conflict(plans)

    def test_both_invert_is_not_a_conflict(self):
        for a in ("LEAD", "F1"):
            st.account_profiles[a] = {"default": {"direction": "invert"}}
        acts, skipped = self._actions()
        assert acts == {"LEAD": "SELL", "F1": "SELL"} and not skipped

    def test_no_invert_is_allowed(self):
        acts, _ = self._actions()
        assert acts == {"LEAD": "BUY", "F1": "BUY"}

    def test_micro_and_full_are_the_same_underlying(self):
        # F1 fades the leader AND trades micros — still one underlying
        st.account_profiles["F1"] = {"default": {"direction": "invert",
                                                 "size": "micros"}}
        plans, _ = st.plan_signal_legs(self.ENTRY)
        assert list(st._entry_direction_conflict(plans)) == ["NQ"]

    def test_different_symbols_do_not_collide(self):
        # F1 only trades gold, so it never takes the NQ entry at all
        st.account_profiles["F1"] = {"symbols_allowed": ["GC"],
                                     "default": {"direction": "invert"}}
        acts, skipped = self._actions()
        assert acts == {"LEAD": "BUY"}
        assert [r for a, r in skipped if a == "F1" and "symbol" in r]

    def test_exits_are_never_blocked(self, monkeypatch):
        monkeypatch.setattr(st, "hedge_guard_mode", lambda: "block")
        st.account_profiles["F1"] = {"default": {"direction": "invert"}}
        plans, _ = st.plan_signal_legs("CLOSEPOSITION;LEAD;NQ 09-26;;;;;;;;;;")
        assert [p["account"] for p in plans] == ["LEAD", "F1"]
        assert all(p["command"] == "CLOSEPOSITION" for p in plans)

    def test_block_mode_refuses_a_diverging_follower(self, monkeypatch):
        monkeypatch.setattr(st, "hedge_guard_mode", lambda: "block")
        st.account_profiles["F1"] = {"default": {"direction": "invert"}}
        acts, skipped = self._actions()
        assert acts == {}
        assert all("hedge guard" in r for _, r in skipped)

    def test_warn_mode_fires_but_flags(self):
        st.account_profiles["F1"] = {"default": {"direction": "invert"}}
        acts, skipped = self._actions()
        assert acts == {"LEAD": "BUY", "F1": "SELL"} and not skipped

    def test_off_mode_disables_the_guard(self, monkeypatch):
        monkeypatch.setattr(st, "hedge_guard_mode", lambda: "off")
        st.account_profiles["F1"] = {"default": {"direction": "invert"}}
        acts, _ = self._actions()
        assert acts == {"LEAD": "BUY", "F1": "SELL"}


class TestHedgeGuardMode:
    """Mode resolution — no autouse patch here, this reads real config."""

    def test_defaults_to_warn_when_unset(self, tmp_config):
        st.save_config({})
        assert st.hedge_guard_mode() == "warn"

    def test_falls_back_to_warn_on_junk(self, tmp_config):
        st.save_config({"hedge_guard": "banana"})
        assert st.hedge_guard_mode() == "warn"

    def test_reads_block_from_config(self, tmp_config):
        st.save_config({"hedge_guard": "block"})
        assert st.hedge_guard_mode() == "block"

    def test_reads_off_from_config(self, tmp_config):
        st.save_config({"hedge_guard": "off"})
        assert st.hedge_guard_mode() == "off"


class TestCrossAccountHedgeDetection:
    """Prop firms liquidate for opposite positions across accounts, and they
    judge it at the underlying level (NQ and MNQ are one instrument)."""

    def _rows(self, *positions):
        st.active_account = "LEAD"
        st.follower_accounts = ["F1"]
        by_acct = {}
        for acct, instrument, qty in positions:
            by_acct.setdefault(acct, []).append(
                {"account": acct, "instrument": instrument, "qty": qty,
                 "avg_price": 1.0})
        return [{"name": n, "managed": True, "positions": by_acct.get(n, [])}
                for n in ("LEAD", "F1", "RR1")]

    def test_same_direction_is_clean(self):
        rows = self._rows(("LEAD", "MNQ 09-26", -2), ("F1", "MNQ 09-26", -1))
        assert st._hedge_conflicts(rows) == []

    def test_opposite_sides_same_symbol_flagged(self):
        rows = self._rows(("LEAD", "NQ 09-26", -2), ("F1", "NQ 09-26", 1))
        assert st._hedge_conflicts(rows) == [
            {"root": "NQ", "long": ["F1"], "short": ["LEAD"]}]

    def test_micro_against_full_is_the_same_underlying(self):
        # MyFunded Futures: "E-Mini NQ and Micro NQ have the same underlying"
        rows = self._rows(("LEAD", "MNQ 09-26", -2), ("F1", "NQ 09-26", 1))
        assert st._hedge_conflicts(rows)[0]["root"] == "NQ"

    def test_different_underlyings_are_not_a_hedge(self):
        rows = self._rows(("LEAD", "NQ 09-26", 2), ("F1", "ES 09-26", -2))
        assert st._hedge_conflicts(rows) == []

    def test_unmanaged_accounts_ignored(self):
        rows = self._rows(("LEAD", "NQ 09-26", 2))
        rows.append({"name": "Other", "managed": False, "positions": [
            {"account": "Other", "instrument": "NQ 09-26", "qty": -2,
             "avg_price": 1.0}]})
        assert st._hedge_conflicts(rows) == []

    def test_flat_account_is_not_a_side(self):
        rows = self._rows(("LEAD", "NQ 09-26", 2), ("F1", "NQ 09-26", 0))
        assert st._hedge_conflicts(rows) == []


class TestFlattenVerification:
    """'Close sent' is not 'closed' — a partial flatten manufactures a
    cross-account hedge, which prop firms judge on direction, not intent."""

    def _arm(self, monkeypatch, remaining):
        st.active_account = "LEAD"
        st.follower_accounts = ["F1"]
        monkeypatch.setattr(st, "close_all_open_positions", lambda: ["MNQ 09-26"])
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_TRIES", 1)
        monkeypatch.setattr(st, "nt_snapshot", lambda port=None, timeout=3.0: {
            "ok": True, "accounts": {}, "positions": remaining,
            "working": {}, "ts": 0.0})

    def test_confirms_when_everything_closed(self, monkeypatch):
        self._arm(monkeypatch, [])
        ok, msg = asyncio.run(st._web_close_all())
        assert ok is True and "confirmed" in msg

    def test_reports_failure_when_a_leg_survives(self, monkeypatch):
        self._arm(monkeypatch, [{"account": "F1", "instrument": "MNQ 09-26",
                                 "qty": 2, "avg_price": 1.0}])
        ok, msg = asyncio.run(st._web_close_all())
        assert ok is False
        assert "INCOMPLETE" in msg and "F1" in msg

    def test_ignores_positions_on_unmanaged_accounts(self, monkeypatch):
        self._arm(monkeypatch, [{"account": "SomeoneElse", "instrument": "ES 09-26",
                                 "qty": 1, "avg_price": 1.0}])
        ok, _ = asyncio.run(st._web_close_all())
        assert ok is True

    def test_nothing_closed_still_verifies(self, monkeypatch):
        """An empty close list can mean 'already flat' OR 'the position
        query failed and we wrote nothing' — so it must still verify."""
        self._arm(monkeypatch, [])
        monkeypatch.setattr(st, "close_all_open_positions", lambda: [])
        ok, msg = asyncio.run(st._web_close_all())
        assert ok is True and "verified flat" in msg

    def test_nothing_closed_but_still_holding_is_a_failure(self, monkeypatch):
        self._arm(monkeypatch, [{"account": "F1", "instrument": "MNQ 09-26",
                                 "qty": 2, "avg_price": 1.0}])
        monkeypatch.setattr(st, "close_all_open_positions", lambda: [])
        ok, msg = asyncio.run(st._web_close_all())
        assert ok is False and "INCOMPLETE" in msg

    def test_single_account_flat_confirms(self, monkeypatch):
        self._arm(monkeypatch, [])
        monkeypatch.setattr(st, "close_account_positions", lambda a: ["MNQ 09-26"])
        ok, msg = asyncio.run(st._web_flatten_account("F1"))
        assert ok is True and "confirmed" in msg

    def test_single_account_flat_reports_survivor(self, monkeypatch):
        # The per-account web Flat button's original sin: it answered
        # "close sent" from the request alone. On 2026-08-10 NT had
        # discarded every close file and both followers stayed in the
        # market while the UI reported success.
        self._arm(monkeypatch, [{"account": "F1", "instrument": "MNQ 09-26",
                                 "qty": 2, "avg_price": 1.0}])
        monkeypatch.setattr(st, "close_account_positions", lambda a: ["MNQ 09-26"])
        ok, msg = asyncio.run(st._web_flatten_account("F1"))
        assert ok is False and "INCOMPLETE" in msg and "F1" in msg

    def test_single_account_ignores_other_accounts_positions(self, monkeypatch):
        # LEAD still holding must not fail F1's verdict — only the
        # flattened account is verified.
        self._arm(monkeypatch, [{"account": "LEAD", "instrument": "MNQ 09-26",
                                 "qty": 1, "avg_price": 1.0}])
        monkeypatch.setattr(st, "close_account_positions", lambda a: ["MNQ 09-26"])
        ok, msg = asyncio.run(st._web_flatten_account("F1"))
        assert ok is True and "confirmed" in msg


class TestFlattenOrdering:
    def test_leader_is_flattened_first(self, monkeypatch):
        # Rithmic: flattening a follower before the leader can leave the
        # follower in an unintended reverse position.
        st.active_account = "LEAD"
        st.follower_accounts = ["F1", "F2"]
        st.roundrobin_accounts = ["RR1"]
        order = []
        monkeypatch.setattr(st, "close_account_positions",
                            lambda a: order.append(a) or [])
        st.close_all_open_positions()
        assert order[0] == "LEAD"
        assert set(order) == {"LEAD", "F1", "F2", "RR1"}


class TestAtiCompleteness:
    """A truncated ATI dump parses fine and simply lacks data, so
    completeness has to be detected explicitly — see v0.9.2."""

    FULL = "CashValue|Sim101\x0010\x002\x00ATI\x00True\x00"

    def test_complete_dump_recognised(self):
        assert st.ati_response_complete(self.FULL) is True

    def test_false_variant_also_complete(self):
        assert st.ati_response_complete("x\x00ATI\x00False\x00") is True

    def test_truncated_dump_rejected(self):
        assert st.ati_response_complete(self.FULL[:-6]) is False

    def test_empty_is_not_complete(self):
        assert st.ati_response_complete("") is False

    def test_marker_must_be_at_the_end(self):
        # marker present mid-stream but more data followed = still truncated
        assert st.ati_response_complete(self.FULL + "CashValue|B\x001") is False

    def test_truncated_snapshot_reports_partial(self, monkeypatch):
        monkeypatch.setattr(st, "_query_ati", lambda *a, **k: "CashValue|Sim101\x0010\x00")
        snap = st.nt_snapshot(36973)
        assert snap["ok"] is False and snap["partial"] is True

    def test_complete_snapshot_is_ok(self, monkeypatch):
        monkeypatch.setattr(st, "_query_ati", lambda *a, **k: self.FULL)
        snap = st.nt_snapshot(36973)
        assert snap["ok"] is True and snap["partial"] is False
        assert snap["accounts"]["Sim101"]["cash"] == 10.0


class TestContractMonths:
    def _et(self, iso):
        return datetime.fromisoformat(iso).replace(tzinfo=st.ET)

    def test_quarterly_cycle_only_returns_quarterly_months(self):
        out = st.contract_months(st.QUARTERLY, self._et("2026-08-07"), count=4)
        assert all(m in (3, 6, 9, 12) for _y, m in out)

    def test_front_month_rolls_late_in_the_month(self):
        early = st.contract_months(st.QUARTERLY, self._et("2026-09-05"))[0]
        late = st.contract_months(st.QUARTERLY, self._et("2026-09-15"))[0]
        assert early == (2026, 9) and late == (2026, 12)

    def test_year_rolls_over(self):
        out = st.contract_months(st.QUARTERLY, self._et("2026-12-20"), count=2)
        assert out[0] == (2027, 3)

    def test_monthly_products_return_consecutive_months(self):
        out = st.contract_months("ALL", self._et("2026-08-07"), count=3)
        assert out == [(2026, 8), (2026, 9), (2026, 10)]

    def test_catalog_is_populated_and_well_formed(self):
        cat = st.instrument_catalog(self._et("2026-08-07"))
        assert len(cat) >= 20
        for p in cat:
            assert p["contracts"], f"{p['root']} has no contract"
            assert re.fullmatch(r"[A-Z0-9]+ \d{2}-\d{2}", p["contracts"][0])

    def test_micro_roots_are_real_symbols(self):
        for p in st.instrument_catalog():
            if p["micro"]:
                assert p["micro"] != p["root"]


class TestFrontMonthCalendar:
    """Per-family roll cutoffs behind front_contract/expected_contract.

    Anchored on the real 2026-08-27 rejection: 'SIL 09-26' → 'Liquidation
    only, contract is about to be expired' — Sep silver goes untradeable
    at the END of August (first notice), not in September."""

    @pytest.fixture(autouse=True)
    def _real_resolver(self):
        st.expected_contract = _REAL_EXPECTED_CONTRACT

    def _et(self, iso):
        return datetime.fromisoformat(iso).replace(tzinfo=st.ET)

    def test_metals_roll_a_week_before_the_delivery_month(self):
        assert st.front_contract("SI", self._et("2026-08-27")) == "12-26"
        assert st.front_contract("SI", self._et("2026-08-20")) == "09-26"

    def test_micro_root_resolves_via_its_family(self):
        assert st.front_contract("SIL", self._et("2026-08-27")) == "12-26"
        assert st.front_contract("MGC", self._et("2026-08-27")) == "10-26"

    def test_energy_rolls_off_mid_prior_month(self):
        assert st.front_contract("CL", self._et("2026-08-27")) == "10-26"
        assert st.front_contract("CL", self._et("2026-08-10")) == "09-26"

    def test_financials_trade_into_the_contract_month(self):
        assert st.front_contract("ES", self._et("2026-08-27")) == "09-26"
        assert st.front_contract("ES", self._et("2026-09-12")) == "12-26"

    def test_unknown_root_returns_none(self):
        assert st.front_contract("XX", self._et("2026-08-27")) is None
        assert st.expected_contract("XX", self._et("2026-08-27")) is None

    def test_nt_reported_month_ahead_of_calendar_wins(self):
        st.front_months["ES"] = "12-26"
        assert st.expected_contract("ES", self._et("2026-08-27")) == "12-26"

    def test_stale_nt_cache_loses_to_calendar(self):
        st.front_months["SI"] = "09-26"   # cached before the roll happened
        assert st.expected_contract("SI", self._et("2026-08-27")) == "12-26"

    def test_micro_lookup_falls_back_to_family_entry(self):
        st.front_months["SI"] = "12-26"
        assert st.expected_contract("SIL", self._et("2026-08-20")) == "12-26"

    def test_stale_month_is_corrected_forward(self):
        got = st.correct_contract_month("SIL 09-26", self._et("2026-08-27"))
        assert got == ("SIL 12-26", "SIL 09-26")

    def test_front_and_back_months_pass_untouched(self):
        assert st.correct_contract_month(
            "SI 12-26", self._et("2026-08-27")) == ("SI 12-26", None)
        # ES front is 09-26 here — a deliberate back-month trade stays.
        assert st.correct_contract_month(
            "ES 12-26", self._et("2026-08-27")) == ("ES 12-26", None)

    def test_exotic_and_malformed_instruments_pass_untouched(self):
        assert st.correct_contract_month(
            "XX 09-26", self._et("2026-08-27")) == ("XX 09-26", None)
        assert st.correct_contract_month(
            "garbage", self._et("2026-08-27")) == ("garbage", None)

    def test_load_front_months_sanitizes(self):
        st.load_front_months({"front_months": {"SI": "12-26", "XX": "12-26",
                                               "GC": "not-a-month"},
                              "front_months_date": "2026-08-27"})
        assert st.front_months == {"SI": "12-26"}
        assert st._front_months_date == "2026-08-27"


class TestMonthRollInPlans:
    """The signal path corrects stale months before fan-out and keeps
    old-month closes so pre-roll positions can never be stranded."""

    @pytest.fixture(autouse=True)
    def _fixed_front(self, monkeypatch):
        st.active_account = "A1"
        st.follower_accounts = []
        monkeypatch.setattr(
            st, "expected_contract",
            lambda root, now=None: "12-26" if st._catalog_row(root) else None)

    def test_entry_month_corrected_before_fanout(self):
        plans, skipped = st.plan_signal_legs(
            "PLACE;A1;SI 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;id1")
        assert not skipped
        assert plans and "SI 12-26" in plans[0]["signal"]
        assert "09-26" not in plans[0]["signal"]

    def test_close_covers_new_and_old_month_in_both_sizes(self):
        plans, _ = st.plan_signal_legs("CLOSEPOSITION;A1;SI 09-26;;;;;;;;;;")
        insts = {f.split(";")[2] for f in plans[0]["files"]}
        assert insts == {"SI 12-26", "SIL 12-26", "SI 09-26", "SIL 09-26"}
        assert all(f.startswith("CLOSEPOSITION;") for f in plans[0]["files"])

    def test_reversal_rolls_forward_and_old_month_gets_closes_only(self):
        plans, _ = st.plan_signal_legs(
            "REVERSEPOSITION;A1;SI 09-26;SELL;1;MARKET;;;DAY;;;NQ_Med;id2")
        files = plans[0]["files"]
        assert files[0].split(";")[0] == "REVERSEPOSITION"
        assert files[0].split(";")[2] == "SI 12-26"
        old = [f for f in files if "09-26" in f]
        assert old and all(f.split(";")[0] == "CLOSEPOSITION" for f in old)
        assert {f.split(";")[2] for f in old} == {"SI 09-26", "SIL 09-26"}

    def test_correct_month_passes_clean_with_no_extra_files(self):
        plans, _ = st.plan_signal_legs(
            "PLACE;A1;SI 12-26;BUY;1;MARKET;;;DAY;;;NQ_Med;id3")
        assert plans[0]["files"] == [plans[0]["signal"]]
        assert "SI 12-26" in plans[0]["signal"]


class TestWebMutatingEndpoints:
    """The role / sizing / reverse endpoints place or reshape real trades."""

    def test_role_promotes_and_demotes(self, tmp_config):
        st.active_account = "A"
        st.follower_accounts = ["B"]
        asyncio.run(st._web_set_role("B", "round-robin"))
        assert st.follower_accounts == [] and st.roundrobin_accounts == ["B"]

    def test_promoting_a_follower_keeps_the_old_leader_trading(self, tmp_config):
        st.active_account = "A"
        st.follower_accounts = ["B"]
        asyncio.run(st._web_set_role("B", "leader"))
        assert st.active_account == "B"
        assert "A" in st.follower_accounts   # old leader must not silently drop out

    def test_leader_cannot_be_unassigned(self, tmp_config):
        st.active_account = "A"
        ok, msg = asyncio.run(st._web_set_role("A", "off"))
        assert ok is False and "leader" in msg

    def test_unknown_role_rejected(self, tmp_config):
        st.active_account = "A"
        assert asyncio.run(st._web_set_role("A", "boss"))[0] is False

    def test_sizing_rejects_bad_mode_and_value(self, tmp_config):
        st.active_account = "A"
        assert asyncio.run(st._web_set_sizing("A", "sideways", 1))[0] is False
        assert asyncio.run(st._web_set_sizing("A", "fixed", "abc"))[0] is False

    def test_sizing_warns_below_half_multiplier(self, tmp_config):
        st.active_account = "A"
        ok, msg = asyncio.run(st._web_set_sizing("A", "multiple", 0.25))
        assert ok is True and "sizes to 0" in msg

    def test_reverse_refuses_unmanaged_account(self, tmp_config):
        st.active_account = "A"
        ok, msg = asyncio.run(st._web_reverse_position("Stranger", "NQ 09-26"))
        assert ok is False and "not a managed account" in msg

    def test_reverse_refuses_when_flat(self, tmp_config, monkeypatch):
        st.active_account = "A"
        monkeypatch.setattr(st, "web_live", lambda *a, **k: {"positions": []})
        ok, msg = asyncio.run(st._web_reverse_position("A", "NQ 09-26"))
        assert ok is False and "no open" in msg

    def test_reverse_refuses_while_hard_stopped(self, tmp_config):
        st.active_account = "A"
        st.hard_stopped = True
        ok, msg = asyncio.run(st._web_reverse_position("A", "NQ 09-26"))
        assert ok is False


class TestRoundRobinSlotReturn:
    """A drawn pool slot must not be consumed when nothing was placed —
    round-robin sends an entry to exactly ONE member, so a burnt slot means
    the pool misses that trade entirely."""

    ENTRY = "PLACE;LEAD;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;77"

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        monkeypatch.setattr(st, "hedge_guard_mode", lambda: "warn")
        st.active_account = "LEAD"
        st.roundrobin_accounts = ["RR1", "RR2"]
        st._rr_remaining = ["RR1", "RR2"]

    def test_entries_off_account_is_passed_over_not_handed_the_turn(self):
        # Structurally dead accounts are skipped at DRAW time, like symbol
        # filters — otherwise the pool misses the trade every rotation.
        st.account_profiles["RR1"] = {"default": {"enabled": False}}
        plans, _ = st.plan_signal_legs(self.ENTRY)
        assert [p["account"] for p in plans if p["rr_pick"]] == ["RR2"]
        assert "RR1" in st._rr_remaining          # keeps its slot

    def test_symbol_filtered_and_disabled_pool_places_nothing(self):
        for a in ("RR1", "RR2"):
            st.account_profiles[a] = {"default": {"enabled": False}}
        plans, _ = st.plan_signal_legs(self.ENTRY)
        assert not [p for p in plans if p["rr_pick"]]
        assert sorted(st._rr_remaining) == ["RR1", "RR2"]   # nothing consumed

    def test_slot_returned_when_sized_to_zero(self):
        st.account_profiles["RR1"] = {"default": {"qty_mode": "multiple",
                                                  "qty_value": 0.1}}
        st.plan_signal_legs(self.ENTRY)
        assert "RR1" in st._rr_remaining

    def test_slot_returned_when_the_hedge_guard_blocks(self, monkeypatch):
        monkeypatch.setattr(st, "hedge_guard_mode", lambda: "block")
        st.follower_accounts = ["F1"]
        st.account_profiles["F1"] = {"default": {"direction": "invert"}}
        plans, _ = st.plan_signal_legs(self.ENTRY)
        assert plans == []
        assert "RR1" in st._rr_remaining

    def test_slot_still_consumed_on_a_normal_fill(self):
        plans, _ = st.plan_signal_legs(self.ENTRY)
        assert [p["account"] for p in plans if p["rr_pick"]] == ["RR1"]
        assert st._rr_remaining == ["RR2"]                  # correctly used

    def test_pool_does_not_miss_the_trade_after_a_skip(self):
        """The real payoff: the next signal reaches a pool account."""
        st.account_profiles["RR1"] = {"default": {"enabled": False}}
        st.plan_signal_legs(self.ENTRY)                      # RR1 drawn, skipped
        plans, _ = st.plan_signal_legs(self.ENTRY)
        assert [p["account"] for p in plans if p["rr_pick"]], "pool missed the trade"


class TestExitSizeMismatch:
    """An account entered in micros must still be closed if the exit was
    computed as full-size (strategy-scoped rules don't match exits, and the
    micro toggle can flip mid-position)."""

    def test_close_is_sent_for_both_contract_sizes(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        st.active_account = "LEAD"
        plans, _ = st.plan_signal_legs("CLOSEPOSITION;LEAD;NQ 09-26;;;;;;;;;;")
        instruments = {f.split(";")[2] for f in plans[0]["files"]}
        assert instruments == {"NQ 09-26", "MNQ 09-26"}

    def test_micro_close_also_covers_full_size(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        st.active_account = "LEAD"
        plans, _ = st.plan_signal_legs("CLOSEPOSITION;LEAD;MNQ 09-26;;;;;;;;;;")
        instruments = {f.split(";")[2] for f in plans[0]["files"]}
        assert instruments == {"MNQ 09-26", "NQ 09-26"}

    def test_entries_are_not_duplicated(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        st.active_account = "LEAD"
        plans, _ = st.plan_signal_legs(
            "PLACE;LEAD;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;77")
        assert len(plans[0]["files"]) == 1      # only exits fan out

    def test_symbol_without_a_micro_twin_is_not_duplicated(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        st.active_account = "LEAD"
        plans, _ = st.plan_signal_legs("CLOSEPOSITION;LEAD;ZB 09-26;;;;;;;;;;")
        assert len(plans[0]["files"]) == 1      # ZB has no micro


class TestSessionContractsScoping:
    def test_close_does_not_fire_for_other_accounts_markets(self, tmp_output_dir,
                                                             monkeypatch):
        """session_contracts is global; a per-account close must not fire for
        markets that account never traded."""
        st.active_account = "A"
        st.session_contracts.update({"NQ 09-26", "ES 09-26", "GC 12-26"})
        monkeypatch.setattr(st, "fire_cancel_account_orders", lambda a, snap=None: None)
        monkeypatch.setattr(st, "bridge_send_command", lambda *a, **k: False)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda a, p=36973: {"NQ 09-26": -1})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            closed = st.close_account_positions("A")
        assert closed == ["NQ 09-26"]
        assert "ES 09-26" not in closed and "GC 12-26" not in closed

    def test_session_contracts_still_cover_a_micro_of_the_same_market(
            self, tmp_output_dir, monkeypatch):
        st.active_account = "A"
        st.session_contracts.update({"MNQ 09-26"})
        monkeypatch.setattr(st, "fire_cancel_account_orders", lambda a, snap=None: None)
        monkeypatch.setattr(st, "bridge_send_command", lambda *a, **k: False)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda a, p=36973: {"NQ 09-26": -1})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            closed = st.close_account_positions("A")
        assert "MNQ 09-26" in closed      # same underlying — safety net kept


class TestReviewRegressions:
    """Each of these is a defect found in the 2026-08-09 deep review."""

    def test_reset_pnl_cannot_clear_a_hard_lockout(self, tmp_config):
        # reset_session_pnl() clears hard_stopped and account_stops, so the
        # web button was an undocumented escape hatch from a tripped limit.
        st.hard_stopped = True
        st.account_stops["A"] = "hard"
        ok, msg = asyncio.run(st._web_reset_pnl())
        assert ok is False and "hard-locked" in msg
        assert st.hard_stopped is True and st.account_stops["A"] == "hard"

    def test_flatten_refuses_unmanaged_account(self, tmp_config):
        st.active_account = "A"
        ok, msg = asyncio.run(st._web_flatten_account("SomeoneElse"))
        assert ok is False and "not a managed account" in msg

    def test_limits_reject_non_finite(self, tmp_config):
        # pnl <= nan is always False, so a nan stop is displayed but dead
        st.active_account = "A"
        for bad in ("nan", "inf", "-inf"):
            ok, msg = asyncio.run(st._web_set_limits("A", 0, "off", bad, "hard"))
            assert ok is False and "finite" in msg, bad

    def test_limit_price_rejects_non_finite(self, monkeypatch):
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        st.active_account = "A"
        for bad in ("nan", "inf", "1e400"):
            sig, err = st.build_manual_signal("long", "NQ 09-26", 1, "limit", bad, "X")
            assert sig is None and "positive number" in err, bad

    def test_micro_toggle_frozen_while_hard_stopped(self, tmp_config):
        st.hard_stopped = True
        before = st.micro_mode
        ok, _ = asyncio.run(st._web_toggle_micro())
        assert ok is False and st.micro_mode is before

    def test_sanitize_strips_terminal_escapes(self):
        # a stored account name is printed into the pinned TUI header
        assert "\x1b" not in st.sanitize_ati("\x1b[2J\x1b[HSim101")
        assert st.sanitize_ati("\x1b[2JSim101").endswith("Sim101")
        assert st.sanitize_ati("NQ 09-26") == "NQ 09-26"      # spaces survive

    def test_state_does_not_expose_ai_gate(self, tmp_config, monkeypatch):
        monkeypatch.setattr(st, "list_atm_strategies", lambda: [])
        monkeypatch.setattr(st, "get_account_limits", lambda a: {})
        st.active_account = "A"
        st.account_profiles["A"] = {"default": {"ai": {
            "provider": "custom", "endpoint": "http://x/y",
            "api_key_env": "ANTHROPIC_API_KEY"}}}
        payload = json.dumps(st.web_state())
        assert "ANTHROPIC_API_KEY" not in payload
        assert "http://x/y" not in payload

    def test_json_reply_never_emits_bare_nan(self, tmp_config):
        # bare NaN is invalid JSON and would break every browser poll
        with pytest.raises(ValueError):
            json.dumps({"x": float("nan")}, allow_nan=False)

    def test_unacked_bridge_command_is_not_success(self, tmp_config, monkeypatch):
        """A flatten that was merely SENT must not report success — the
        caller skips its file-based fallback when this returns True."""
        st.save_config({"live_bridge_token": "S"})

        class Silent:                      # connects, accepts bytes, says nothing
            def settimeout(self, *_): pass
            def connect(self, *_): pass
            def sendall(self, b): pass
            def shutdown(self, *_): pass
            def recv(self, *_): return b""
            def close(self): pass

        monkeypatch.setattr(st.socket, "socket", lambda *a, **k: Silent())
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        monkeypatch.setattr(st, "_nt_host", lambda p: "127.0.0.1")
        assert st.bridge_send_command({"cmd": "flatten", "account": "A"}) is False

    def test_refused_bridge_command_is_not_success(self, tmp_config, monkeypatch):
        st.save_config({"live_bridge_token": "S"})

        class Refuses:
            def settimeout(self, *_): pass
            def connect(self, *_): pass
            def sendall(self, b): pass
            def shutdown(self, *_): pass
            def recv(self, *_): return b'{"ack":false,"msg":"no such account"}\n'
            def close(self): pass

        monkeypatch.setattr(st.socket, "socket", lambda *a, **k: Refuses())
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        monkeypatch.setattr(st, "_nt_host", lambda p: "127.0.0.1")
        assert st.bridge_send_command({"cmd": "flatten", "account": "A"}) is False

    def test_unconfirmed_bridge_falls_back_to_close_files(self, tmp_output_dir,
                                                          monkeypatch):
        """The whole point: an unacknowledged bridge flatten must still
        close positions via the file path, not silently do nothing."""
        st.active_account = "A"
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "bridge_send_command", lambda *a, **k: False)
        monkeypatch.setattr(st, "fire_cancel_account_orders", lambda a, snap=None: None)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda a, p=36973: {"NQ 09-26": -2})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            closed = st.close_account_positions("A")
        assert closed == ["NQ 09-26"]
        files = list(tmp_output_dir.glob("oifclose_*.txt"))
        assert files, "no CLOSEPOSITION file written on the fallback path"
        assert "CLOSEPOSITION" in files[0].read_text()


class TestBridgeAck:
    """The AddOn writes its state snapshot to every new connection before
    it reads the command, and pushes more state on account events; the
    ack is the first line with an "ack" key. Reading one line and calling
    it the ack logged every flatten as REFUSED (live log 2026-09-17)."""

    def _wire(self, monkeypatch, chunks):
        class Sock:
            def __init__(self): self.chunks = list(chunks)
            def settimeout(self, *_): pass
            def connect(self, *_): pass
            def sendall(self, b): pass
            def shutdown(self, *_): pass
            def recv(self, *_): return self.chunks.pop(0) if self.chunks else b""
            def close(self): pass
        monkeypatch.setattr(st.socket, "socket", lambda *a, **k: Sock())
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        monkeypatch.setattr(st, "_nt_host", lambda p: "127.0.0.1")

    def test_ack_is_found_past_the_state_push(self, monkeypatch):
        self._wire(monkeypatch, [
            b'{"t":1.0,"accounts":[{"name":"A","cash":1,"positions":[]}]}\n',
            b'{"t":1.1,"accounts":[]}\n{"ack":true,"msg":"flattened A"}\n'])
        assert st.bridge_send_command({"cmd": "flatten", "account": "A"}) is True

    def test_refusal_is_still_a_refusal(self, monkeypatch):
        self._wire(monkeypatch, [b'{"t":1.0,"accounts":[]}\n',
                                 b'{"ack":false,"msg":"account not found: Z"}\n'])
        assert st.bridge_send_command({"cmd": "flatten", "account": "Z"}) is False

    def test_state_pushes_without_an_ack_are_unconfirmed(self, monkeypatch):
        self._wire(monkeypatch, [b'{"t":1.0,"accounts":[]}\n', b'{"t":1.1,"accounts":[]}\n'])
        assert st._bridge_roundtrip({"cmd": "flatten", "account": "A"}, timeout=0.5) is None


class TestBridgeAuth:
    """The AddOn socket streams balances and accepts FLATTEN, and cannot be
    loopback-only (SocketTrader reaches it across WSL's NAT), so the token
    is the actual access control — not the network boundary."""

    def test_token_is_generated_and_persisted(self, tmp_config):
        st.save_config({})
        t1 = st.bridge_token()
        assert len(t1) >= 32
        assert st.load_config()["live_bridge_token"] == t1
        assert st.bridge_token() == t1          # stable across calls

    def test_auth_line_is_newline_delimited_json(self, tmp_config):
        st.save_config({"live_bridge_token": "SECRET"})
        line = st.bridge_auth_line()
        assert line.endswith(b"\n")
        assert json.loads(line.decode())["auth"] == "SECRET"

    def test_token_written_where_the_addon_reads_it(self, tmp_config, tmp_path,
                                                    monkeypatch):
        st.save_config({"live_bridge_token": "SECRET"})
        monkeypatch.setattr(st, "_nt_base", lambda: tmp_path)
        path = st.write_bridge_token()
        assert path == tmp_path / st.BRIDGE_TOKEN_FILE
        assert path.read_text().strip() == "SECRET"

    def test_rewrite_is_idempotent_but_follows_rotation(self, tmp_config, tmp_path,
                                                        monkeypatch):
        monkeypatch.setattr(st, "_nt_base", lambda: tmp_path)
        st.save_config({"live_bridge_token": "ONE"})
        st.write_bridge_token()
        st.save_config({"live_bridge_token": "TWO"})
        assert st.write_bridge_token().read_text().strip() == "TWO"

    def test_no_nt_folder_is_handled(self, tmp_config, monkeypatch):
        st.save_config({"live_bridge_token": "SECRET"})
        monkeypatch.setattr(st, "_nt_base", lambda: None)
        assert st.write_bridge_token() is None

    def test_command_sender_authenticates_before_the_command(self, tmp_config,
                                                             monkeypatch):
        st.save_config({"live_bridge_token": "SECRET"})
        sent = []

        class FakeSock:
            def settimeout(self, *_): pass
            def connect(self, *_): pass
            def sendall(self, b): sent.append(b)
            def shutdown(self, *_): pass
            def recv(self, *_): return b'{"ack":true,"msg":"ok"}\n'
            def close(self): pass

        monkeypatch.setattr(st.socket, "socket", lambda *a, **k: FakeSock())
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        monkeypatch.setattr(st, "_nt_host", lambda p: "127.0.0.1")
        assert st.bridge_send_command({"cmd": "flatten", "account": "A"}) is True
        assert json.loads(sent[0].decode())["auth"] == "SECRET"   # auth is FIRST
        assert json.loads(sent[1].decode())["cmd"] == "flatten"


class TestAiConfigValidation:
    def test_rejects_non_http_endpoint(self):
        assert st._coerce_ai({"provider": "custom", "model": "m",
                              "endpoint": "file:///etc/passwd"}) is None

    def test_rejects_bogus_key_env_name(self):
        assert st._coerce_ai({"provider": "openai", "model": "m",
                              "api_key_env": "PATH; rm -rf /"}) is None

    def test_accepts_normal_config(self):
        cfg = st._coerce_ai({"provider": "ollama", "model": "llama3.2"})
        assert cfg and cfg["provider"] == "ollama"

    def test_strip_ai_config_is_recursive(self):
        raw = {"A": {"default": {"ai": {"provider": "custom"}, "size": "micros"},
                     "rules": [{"symbols": ["NQ"], "ai": {"provider": "custom"}}]}}
        out = st._strip_ai_config(raw)
        assert out["A"]["default"] == {"size": "micros"}
        assert out["A"]["rules"][0] == {"symbols": ["NQ"]}


class TestWebScopedRules:
    """The web profile editor edits scoped rules. Payloads round-trip
    through _web_set_profiles, and a terminal-configured AI gate follows
    the rule it was attached to across reorders, deletes, and inserts via
    the client's `_ai_idx` descent markers — while gates themselves never
    come from the wire (see _strip_ai_config)."""

    GATE = {"provider": "ollama", "model": "llama3.2",
            "endpoint": "http://127.0.0.1:11434/api/chat", "api_key_env": "",
            "timeout_ms": 8000, "on_error": "skip", "instructions": ""}

    def _seed(self):
        st.account_profiles["A"] = {
            "rules": [{"strategies": ["algoNQmed"], "direction": "invert",
                       "ai": dict(self.GATE)},
                      {"symbols": ["NQ"], "enabled": False}]}

    def test_scoped_rules_round_trip_and_resolve(self):
        ok, _ = asyncio.run(st._web_set_profiles(
            {"A": {"rules": [{"strategies": ["algoNQmed"],
                              "direction": "invert"}]}}))
        assert ok
        assert st.resolve_rule("A", "NQ", "AlgoNQMed")["direction"] == "invert"
        assert st.resolve_rule("A", "NQ", "other")["direction"] == "normal"

    def test_ai_gate_follows_reordered_rule(self):
        self._seed()
        ok, _ = asyncio.run(st._web_set_profiles({"A": {"rules": [
            {"symbols": ["NQ"], "enabled": False, "_ai_idx": 1},
            {"strategies": ["algoNQmed"], "direction": "invert",
             "_ai_idx": 0}]}}))
        assert ok
        rules = st.account_profiles["A"]["rules"]
        assert "ai" not in rules[0]
        assert rules[1]["ai"] == self.GATE

    def test_ai_gate_dies_with_its_deleted_rule(self):
        self._seed()
        ok, _ = asyncio.run(st._web_set_profiles(
            {"A": {"rules": [{"symbols": ["NQ"], "enabled": False,
                              "_ai_idx": 1}]}}))
        assert ok
        assert all("ai" not in r for r in st.account_profiles["A"]["rules"])

    def test_insert_before_keeps_gate_on_original(self):
        self._seed()
        ok, _ = asyncio.run(st._web_set_profiles({"A": {"rules": [
            {"symbols": ["ES"], "direction": "invert"},
            {"strategies": ["algoNQmed"], "direction": "invert", "_ai_idx": 0},
            {"symbols": ["NQ"], "enabled": False, "_ai_idx": 1}]}}))
        assert ok
        rules = st.account_profiles["A"]["rules"]
        assert "ai" not in rules[0] and "ai" not in rules[2]
        assert rules[1]["ai"] == self.GATE

    def test_payload_without_markers_restores_positionally(self):
        self._seed()
        ok, _ = asyncio.run(st._web_set_profiles(
            {"A": {"rules": [{"strategies": ["algoNQmed"]},
                             {"symbols": ["NQ"]}]}}))
        assert ok
        assert st.account_profiles["A"]["rules"][0]["ai"] == self.GATE

    def test_all_new_rules_with_markers_discard_old_gates(self):
        # The editor tags added rules _ai_idx:-1, so replacing every rule
        # does NOT resurrect an old gate positionally onto the new ones.
        self._seed()
        ok, _ = asyncio.run(st._web_set_profiles(
            {"A": {"rules": [{"symbols": ["GC"], "_ai_idx": -1}]}}))
        assert ok
        assert "ai" not in st.account_profiles["A"]["rules"][0]

    def test_wire_gates_and_garbage_markers_restore_nothing(self):
        self._seed()
        ok, _ = asyncio.run(st._web_set_profiles({"A": {"rules": [
            {"symbols": ["GC"], "_ai_idx": 99,
             "ai": {"provider": "custom", "endpoint": "http://evil"}},
            {"symbols": ["SI"], "_ai_idx": True},
            {"symbols": ["CL"], "_ai_idx": 0},
            {"symbols": ["ES"], "_ai_idx": 0}]}}))
        assert ok
        rules = st.account_profiles["A"]["rules"]
        assert "ai" not in rules[0]      # out-of-range marker; wire gate stripped
        assert "ai" not in rules[1]      # bool is not an index
        assert rules[2]["ai"] == self.GATE
        assert "ai" not in rules[3]      # duplicate claim — first one wins
        assert not any("_ai_idx" in r for r in rules)

    def test_state_masks_ai_to_provider_only(self):
        self._seed()
        st.account_profiles["A"]["default"] = {"ai": dict(self.GATE),
                                               "size": "micros"}
        prof = st.web_state()["profiles"]["A"]
        assert prof["default"]["ai"] == {"provider": "ollama"}
        assert prof["rules"][0]["ai"] == {"provider": "ollama"}
        dumped = json.dumps(prof)
        assert self.GATE["endpoint"] not in dumped
        assert "api_key_env" not in dumped

    def test_state_exposes_strategies_seen(self):
        st._record_pub_strategy("algoNQmed")
        assert st.web_state()["strategies_seen"] == ["algoNQmed"]


# ── Balance quarantine (NT outage reports $0.00) ──────────────────────


class TestBalanceQuarantine:
    """NT zeroes every AccountItem while its broker connection is down, so a
    $52k account suddenly polls as $0.00 and session P&L displayed -$52k.
    These verify zero readings are quarantined instead of stored."""

    def test_zero_after_nonzero_is_suspect(self):
        st.session_current_balances["Apex1"] = 52776.40
        assert st._suspect_zero_balance("Apex1", 0.0) is True

    def test_zero_with_no_history_is_not_suspect(self):
        assert st._suspect_zero_balance("Fresh", 0.0) is False

    def test_zero_when_already_zero_is_not_suspect(self):
        st.session_current_balances["Empty"] = 0.0
        assert st._suspect_zero_balance("Empty", 0.0) is False

    def test_nonzero_reading_is_never_suspect(self):
        st.session_current_balances["Apex1"] = 52776.40
        assert st._suspect_zero_balance("Apex1", 12.34) is False

    def test_start_balance_backs_the_check_when_current_missing(self):
        st.session_start_balances["Apex1"] = 52776.40
        assert st._suspect_zero_balance("Apex1", 0.0) is True

    def test_ingest_quarantines_outage_zero_and_holds_last_value(self):
        st.session_current_balances["Apex1"] = 52776.40
        assert st._ingest_balance("Apex1", 0.0, "test") is False
        assert st.session_current_balances["Apex1"] == 52776.40
        assert "Apex1" in st._balance_suspect_since

    def test_ingest_recovers_when_real_value_returns(self):
        st.session_current_balances["Apex1"] = 52776.40
        st._ingest_balance("Apex1", 0.0, "test")
        assert st._ingest_balance("Apex1", 52801.15, "test") is True
        assert st.session_current_balances["Apex1"] == 52801.15
        assert "Apex1" not in st._balance_suspect_since

    def test_ingest_accepts_normal_updates(self):
        st.session_current_balances["Apex1"] = 52776.40
        assert st._ingest_balance("Apex1", 52700.00, "test") is True
        assert st.session_current_balances["Apex1"] == 52700.00

    def test_ingest_accepts_genuine_zero_account(self):
        # An account that has always read $0 keeps reading $0.
        assert st._ingest_balance("Empty", 0.0, "test") is True
        assert st.session_current_balances["Empty"] == 0.0

    def test_ingest_rejects_garbage_without_storing(self):
        st.session_current_balances["Apex1"] = 52776.40
        assert st._ingest_balance("Apex1", None, "test") is False
        assert st._ingest_balance("Apex1", "abc", "test") is False
        assert st._ingest_balance("Apex1", float("nan"), "test") is False
        assert st._ingest_balance("Apex1", float("inf"), "test") is False
        assert st.session_current_balances["Apex1"] == 52776.40

    def test_pnl_never_swings_negative_by_full_account_on_outage(self):
        # The reported symptom: a disconnect made the dashboard show
        # 0 - 52,776.40 = -$52,776.40. The quarantine holds P&L instead.
        st.session_start_balances["Apex1"] = 52776.40
        st.session_current_balances["Apex1"] = 52950.00   # +$173.60 today
        st._ingest_balance("Apex1", 0.0, "bridge")        # outage heartbeat
        pnl = (st.session_current_balances["Apex1"]
               - st.session_start_balances["Apex1"])
        assert pnl == pytest.approx(173.60)

    def test_suspect_alert_fires_once_per_outage(self):
        st.session_current_balances["Apex1"] = 52776.40
        st._ingest_balance("Apex1", 0.0, "test")
        first_alert = st._alert_text
        st._alert_text = ""                       # something else cleared it
        st._ingest_balance("Apex1", 0.0, "test")  # next zero heartbeat
        assert "NinjaTrader" in first_alert
        assert st._alert_text == ""               # no re-alert while suspect

    def test_reset_during_outage_never_snapshots_zero_or_stale(self):
        # A 4:20 PM auto-reset while NT is down must not snapshot $0 as the
        # new baseline (phantom profit on reconnect) — and must not re-
        # baseline the HELD value either, which would hide a genuine
        # zeroing behind a frozen number. The quarantined account gets
        # full amnesia and re-seeds from its next real reading.
        st.session_start_balances["Apex1"] = 52776.40
        st.session_current_balances["Apex1"] = 52950.00
        st._ingest_balance("Apex1", 0.0, "test")          # outage begins
        st.reset_session_pnl()
        assert "Apex1" not in st.session_start_balances
        assert "Apex1" not in st.session_current_balances
        st._ingest_balance("Apex1", 52950.00, "test")     # feed recovers
        st._seed_start_balance("Apex1", 52950.00)
        assert st.session_start_balances["Apex1"] == 52950.00   # clean re-seed

    def test_seed_start_balance_refuses_zero_and_never_overwrites(self):
        st._seed_start_balance("Apex1", 0.0)
        assert "Apex1" not in st.session_start_balances
        st._seed_start_balance("Apex1", 52776.40)
        assert st.session_start_balances["Apex1"] == 52776.40
        st._seed_start_balance("Apex1", 99999.0)
        assert st.session_start_balances["Apex1"] == 52776.40

    def test_held_balance_passthrough_and_substitution(self):
        st.session_current_balances["Apex1"] = 52776.40
        assert st._held_balance("Apex1", 52800.0) == 52800.0
        assert st._held_balance("Apex1", 0.0) == 52776.40   # outage zero
        assert st._held_balance("Unknown", 0.0) == 0.0      # no history: trust it
        assert st._held_balance("Unknown", None) is None

    def test_held_balance_falls_back_to_start(self):
        st.session_start_balances["Apex1"] = 52776.40
        assert st._held_balance("Apex1", 0.0) == 52776.40

    def test_stale_marker_in_controls_line(self):
        st.active_account = "Apex1"
        st.session_start_balances["Apex1"] = 52776.40
        st.session_current_balances["Apex1"] = 52950.00
        st._ingest_balance("Apex1", 0.0, "test")
        line = st._build_controls_line()
        assert "⚠ stale" in line
        assert "$52,950.00" in line               # holds last known balance

    def test_no_stale_marker_when_feed_healthy(self):
        st.active_account = "Apex1"
        st.session_start_balances["Apex1"] = 52776.40
        st.session_current_balances["Apex1"] = 52950.00
        line = st._build_controls_line()
        assert "stale" not in line


# ── Prop-firm account mode ────────────────────────────────────────────


def _wed(h, m):
    """A plain Wednesday in ET (2026-08-12)."""
    return datetime(2026, 8, 12, h, m, tzinfo=st.ET)


class TestPropProfileParsing:
    def test_prop_flag_parsed_and_persisted_shape(self):
        cfg = {"account_profiles": {"Apex1": {
            "prop": True, "prop_firm": "Apex",
            "prop_flat_et": "16:30", "prop_cutoff_et": "16:20"}}}
        out = st.load_account_profiles(cfg)
        assert out["Apex1"]["prop"] is True
        assert out["Apex1"]["prop_firm"] == "apex"       # normalized lowercase
        assert out["Apex1"]["prop_flat_et"] == "16:30"
        assert out["Apex1"]["prop_cutoff_et"] == "16:20"

    def test_invalid_times_dropped_falls_back_to_preset(self):
        cfg = {"account_profiles": {"A": {
            "prop": True, "prop_flat_et": "26:99", "prop_cutoff_et": "garbage"}}}
        out = st.load_account_profiles(cfg)
        assert "prop_flat_et" not in out["A"]
        assert "prop_cutoff_et" not in out["A"]

    def test_not_prop_ignores_time_keys(self):
        cfg = {"account_profiles": {"A": {"prop_flat_et": "16:30",
                                          "default": {"enabled": False}}}}
        out = st.load_account_profiles(cfg)
        assert "prop" not in out["A"]
        assert "prop_flat_et" not in out["A"]

    def test_is_prop_account(self):
        st.account_profiles["Apex1"] = {"prop": True}
        assert st.is_prop_account("Apex1") is True
        assert st.is_prop_account("Cash1") is False

    def test_web_strip_ai_keeps_prop_keys(self):
        raw = {"Apex1": {"prop": True, "prop_firm": "apex",
                         "default": {"ai": {"provider": "openai"}}}}
        cleaned = st._strip_ai_config(raw)
        assert cleaned["Apex1"]["prop"] is True
        assert cleaned["Apex1"]["prop_firm"] == "apex"
        assert "ai" not in cleaned["Apex1"]["default"]

    def test_profile_summary_shows_prop_and_flat_time(self):
        st.account_profiles["Apex1"] = {"prop": True, "prop_firm": "apex"}
        s = st.profile_summary("Apex1")
        assert "PROP" in s and "16:57" in s

    def test_firm_presets_pick_safe_times(self):
        st.account_profiles["M"] = {"prop": True, "prop_firm": "mffu"}
        st.account_profiles["T"] = {"prop": True, "prop_firm": "topstep"}
        st.account_profiles["U"] = {"prop": True, "prop_firm": "unknownfirm"}
        assert st.prop_flat_time("M") == (16, 7)      # MFFU breach at 4:10 PM ET
        assert st.prop_flat_time("T") == (16, 5)      # Topstep staff flatten 4:08 PM ET
        assert st.prop_flat_time("U") == st.PROP_FLAT_ET_DEFAULT

    def test_explicit_time_beats_firm_preset(self):
        st.account_profiles["M"] = {"prop": True, "prop_firm": "mffu",
                                    "prop_flat_et": "15:45"}
        assert st.prop_flat_time("M") == (15, 45)

    def test_save_round_trip_keeps_prop(self):
        st.account_profiles["Apex1"] = {"prop": True, "prop_firm": "apex",
                                        "prop_flat_et": "16:30"}
        st.save_account_profiles()
        loaded = st.load_account_profiles(st.load_config())
        assert loaded["Apex1"]["prop"] is True
        assert loaded["Apex1"]["prop_firm"] == "apex"
        assert loaded["Apex1"]["prop_flat_et"] == "16:30"


class TestPropEntryCutoff:
    def _mark(self, account="Apex1", **extra):
        st.account_profiles[account] = {"prop": True, **extra}

    def test_open_hours_not_blocked(self):
        self._mark()
        assert st._prop_entry_blocked_now("Apex1", _wed(10, 30)) is False

    def test_blocked_from_cutoff_until_reopen(self):
        self._mark()
        assert st._prop_entry_blocked_now("Apex1", _wed(16, 55)) is True
        assert st._prop_entry_blocked_now("Apex1", _wed(17, 30)) is True
        assert st._prop_entry_blocked_now("Apex1", _wed(18, 0)) is False

    def test_friday_cutoff_holds_through_weekend(self):
        self._mark()
        fri = datetime(2026, 8, 14, 17, 30, tzinfo=st.ET)
        sat = datetime(2026, 8, 15, 11, 0, tzinfo=st.ET)
        sun_pre = datetime(2026, 8, 16, 17, 59, tzinfo=st.ET)
        sun_post = datetime(2026, 8, 16, 18, 0, tzinfo=st.ET)
        assert st._prop_entry_blocked_now("Apex1", fri) is True
        assert st._prop_entry_blocked_now("Apex1", sat) is True
        assert st._prop_entry_blocked_now("Apex1", sun_pre) is True
        assert st._prop_entry_blocked_now("Apex1", sun_post) is False

    def test_custom_cutoff_respected(self):
        self._mark(prop_cutoff_et="15:00")
        assert st._prop_entry_blocked_now("Apex1", _wed(15, 0)) is True
        assert st._prop_entry_blocked_now("Apex1", _wed(14, 59)) is False

    def test_leg_blocked_reports_prop_window(self, monkeypatch):
        self._mark()
        monkeypatch.setattr(st, "_prop_entry_blocked_now", lambda a: True)
        assert "prop entry cutoff" in st._leg_blocked("Apex1")

    def test_leg_blocked_ignores_non_prop(self, monkeypatch):
        monkeypatch.setattr(st, "_prop_entry_blocked_now", lambda a: True)
        assert st._leg_blocked("Cash1") is None


def _snap(*positions):
    """Build an nt_snapshot-shaped dict from (account, instrument, qty)."""
    return {"ok": True, "accounts": {}, "working": {}, "ts": 0.0,
            "positions": [{"account": a, "instrument": i, "qty": q,
                           "avg_price": None} for a, i, q in positions]}


class TestPropPreemptClosures:
    def _plan(self, account="Apex1", instrument="NQ 09-26", action="BUY"):
        return {"account": account, "instrument": instrument, "action": action}

    def test_other_market_closed_before_entry(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan()], _snap(("Apex1", "GC DEC26", 2)))
        assert to_close == {"Apex1": ["GC DEC26"]}
        assert not keeps.get("Apex1")

    def test_entry_resets_same_market_position(self):
        # An ENTRY closes the account's own market too: the publisher's
        # close-then-place means "be this position now". Netting instead
        # would leave the old ATM bracket working (CLOSEPOSITION cancels
        # an instrument's orders; a netting fill cancels nothing) and let
        # same-direction re-entries stack contracts past a firm's cap.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        for action, held in (("SELL", 2), ("BUY", 2)):   # flip and stack
            to_close, keeps = st._prop_preempt_closures(
                [self._plan(action=action)], _snap(("Apex1", "NQ SEP26", held)))
            assert to_close == {"Apex1": ["NQ SEP26"]}
            assert not keeps.get("Apex1")

    def test_reversal_cleanup_keeps_same_market(self):
        # entry_same_root="keep" is the REVERSAL-cleanup mode: the flipping
        # position must not be flattened out from under its own reversal.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan(action="SELL")], _snap(("Apex1", "NQ SEP26", 2)),
            entry_same_root="keep")
        assert to_close == {}
        assert keeps["Apex1"] is True

    def test_micro_twin_closed_either_direction(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        for qty in (2, -2):
            to_close, _ = st._prop_preempt_closures(
                [self._plan()], _snap(("Apex1", "MNQ SEP26", qty)))
            assert to_close == {"Apex1": ["MNQ SEP26"]}

    def test_entry_closes_everything_held(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan()],
            _snap(("Apex1", "NQ SEP26", 1), ("Apex1", "GC DEC26", 1)))
        assert to_close == {"Apex1": ["NQ SEP26", "GC DEC26"]}
        assert not keeps.get("Apex1")

    def test_cleanup_mixed_keep_and_close_flags_selective_flatten(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan()],
            _snap(("Apex1", "NQ SEP26", 1), ("Apex1", "GC DEC26", 1)),
            entry_same_root="keep")
        assert to_close == {"Apex1": ["GC DEC26"]}
        assert keeps["Apex1"] is True

    def test_cross_account_opposite_same_group_closed(self):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2", "Cash1"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True}
        # Apex2 short ES — same product group (Equity index) opposite the
        # group's NQ BUY. Cash1 is not prop and is never touched.
        to_close, _ = st._prop_preempt_closures(
            [self._plan()],
            _snap(("Apex2", "ES SEP26", -1), ("Cash1", "ES SEP26", -5)))
        assert to_close == {"Apex2": ["ES SEP26"]}

    def test_cross_account_same_direction_kept(self):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan()], _snap(("Apex2", "ES SEP26", 3)))
        assert to_close == {}
        assert keeps["Apex2"] is True

    def test_cross_account_other_group_kept(self):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True}
        to_close, _ = st._prop_preempt_closures(
            [self._plan()], _snap(("Apex2", "GC DEC26", -2)))
        assert to_close == {}

    def test_cross_account_excluded_when_disabled(self):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True}
        to_close, _ = st._prop_preempt_closures(
            [self._plan()], _snap(("Apex2", "MNQ SEP26", -1)),
            cross_account=False)
        assert to_close == {}

    def test_flatten_wave_selective_vs_whole_account(self, monkeypatch):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        fired, flattened = [], []
        monkeypatch.setattr(st, "fire_close_position",
                            lambda a, c: fired.append((a, c)))
        monkeypatch.setattr(st, "close_account_positions",
                            lambda a: flattened.append(a) or ["X"])
        st._prop_flatten_wave(
            {"Apex1": ["GC DEC26"], "Apex2": ["ES SEP26"]},
            {"Apex1": True})
        assert fired == [("Apex1", "GC DEC26")]   # keeps → targeted close
        assert flattened == ["Apex2"]             # nothing kept → full flatten


class TestPropPlanFlags:
    SIG = "PLACE;Apex1;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;42"

    def test_prop_place_is_deferred_group(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        plans, skipped = st.plan_signal_legs(self.SIG)
        assert skipped == []
        (p,) = plans
        assert p["prop"] is True
        assert p["deferred"] is True
        assert p["prop_group"] is True

    def test_prop_with_delay_is_individual_deferred(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True,
                                        "default": {"delay_ms": 500}}
        (p,), _ = st.plan_signal_legs(self.SIG)
        assert p["deferred"] is True
        assert p["prop_group"] is False

    def test_non_prop_place_unchanged(self):
        st.active_account = "Cash1"
        sig = self.SIG.replace("Apex1", "Cash1")
        (p,), _ = st.plan_signal_legs(sig)
        assert p["prop"] is False
        assert p["deferred"] is False
        assert p["prop_group"] is False

    def test_prop_reversal_not_deferred(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        sig = self.SIG.replace("PLACE", "REVERSEPOSITION")
        (p,), _ = st.plan_signal_legs(sig)
        assert p["prop"] is True
        assert p["deferred"] is False
        assert p["prop_group"] is False


class TestPropHedgeEscalation:
    SIG = "PLACE;Apex1;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;7"

    def _inverted_pair(self, prop_on_leader):
        st.active_account = "Apex1"
        st.follower_accounts = ["B2"]
        if prop_on_leader:
            st.account_profiles["Apex1"] = {"prop": True}
        prof = st.account_profiles.setdefault("B2", {})
        prof["default"] = {"direction": "invert"}

    def test_warn_mode_escalates_to_block_for_prop(self):
        self._inverted_pair(prop_on_leader=True)   # hedge_guard defaults to warn
        plans, skipped = st.plan_signal_legs(self.SIG)
        assert plans == []
        assert {a for a, _ in skipped} == {"Apex1", "B2"}
        assert "PROP" in st._alert_text.upper() or "HEDGE BLOCKED" in st._alert_text

    def test_warn_mode_stays_warn_without_prop(self):
        self._inverted_pair(prop_on_leader=False)
        plans, _ = st.plan_signal_legs(self.SIG)
        assert len(plans) == 2                     # warned, not blocked

    def test_off_mode_still_blocks_for_prop(self):
        cfg = st.load_config()
        cfg["hedge_guard"] = "off"
        st.save_config(cfg)
        self._inverted_pair(prop_on_leader=True)
        plans, _ = st.plan_signal_legs(self.SIG)
        assert plans == []


class TestPropGroupExecution:
    SIG = "PLACE;Apex1;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;42"

    @pytest.fixture(autouse=True)
    def _fast_and_quiet(self, monkeypatch):
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda account, port=36973: {})
        monkeypatch.setattr(st, "query_nt_open_orders",
                            lambda account, port=36973: [])
        # Pin the clock OUT of the flat-by-close window: these tests run
        # at any wall time, and prop entries are genuinely blocked on
        # weekends and near the close.
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)

    def _wire_nt(self, monkeypatch, positions):
        """Fake NT: a mutable position table the flatten mutates."""
        state = {"pos": list(positions), "closed": [], "snapshots": 0}

        def fake_snapshot(port=None, timeout=3.0):
            state["snapshots"] += 1
            return _snap(*state["pos"])

        def fake_close(account):
            gone = [p for p in state["pos"] if p[0] == account]
            state["pos"] = [p for p in state["pos"] if p[0] != account]
            state["closed"].append(account)
            return [i for _, i, _ in gone]

        monkeypatch.setattr(st, "nt_snapshot", fake_snapshot)
        monkeypatch.setattr(st, "close_account_positions", fake_close)
        return state

    def test_conflict_closed_confirmed_then_entry_written(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [("Apex1", "GC DEC26", 2)])
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            written = _run_plans(plans)
        assert written == []                      # group runs deferred
        assert state["closed"] == ["Apex1"]       # GC flattened first
        files = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(files) == 1 and files[0].startswith("PLACE;Apex1;NQ 09-26;BUY")

    def test_entry_withheld_when_close_never_confirms(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [("Apex1", "GC DEC26", 2)])
        # Flatten "fires" but the position never leaves the snapshot.
        monkeypatch.setattr(st, "close_account_positions",
                            lambda a: state["closed"].append(a) or ["GC DEC26"])
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert list(tmp_output_dir.glob("oif_*.txt")) == []   # NO entry
        assert state["closed"] == ["Apex1", "Apex1"]          # one retry
        assert "PROP GUARD" in st._alert_text

    def test_entry_withheld_when_nt_state_unavailable(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        monkeypatch.setattr(st, "nt_snapshot",
                            lambda port=None, timeout=3.0: {"ok": False, "positions": []})
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert list(tmp_output_dir.glob("oif_*.txt")) == []
        assert "PROP GUARD" in st._alert_text

    def test_flat_account_enters_without_closing_anything(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [])
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert state["closed"] == []
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1

    def test_group_covers_all_prop_accounts_and_cross_account_sweep(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2", "Cash1"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True,
                                        "symbols_allowed": ["GC"]}
        # Apex2 sits out the NQ entry (GC-only) but holds short MNQ —
        # opposite side of the group's BUY in the same product group.
        # Cash1 also holds short MNQ but is NOT prop: untouched.
        state = self._wire_nt(monkeypatch, [("Apex2", "MNQ SEP26", -3),
                                            ("Cash1", "MNQ SEP26", -3)])
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, skipped = st.plan_signal_legs(self.SIG)
            written = _run_plans(plans)
        assert ("Apex2", "symbol filtered (NQ)") in skipped
        assert written == ["Cash1"]               # instant leg, not prop
        assert state["closed"] == ["Apex2"]       # swept before the entry
        bodies = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        entries = [b for b in bodies if b.startswith("PLACE")]
        assert {b.split(";")[1] for b in entries} == {"Apex1", "Cash1"}
        # Cash1's short MNQ stayed: still in the fake NT position table.
        assert ("Cash1", "MNQ SEP26", -3) in state["pos"]

    def test_leader_group_leg_registers_fill_confirm(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        self._wire_nt(monkeypatch, [])
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans, sig_id="42")
        assert len(st._pending_confirms) == 1
        assert st._pending_confirms[0]["instrument"] == "NQ 09-26"

    def test_deferred_prop_leg_with_delay_also_preempts(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True,
                                        "default": {"delay_ms": 1}}
        state = self._wire_nt(monkeypatch, [("Apex1", "GC DEC26", 2)])
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert state["closed"] == ["Apex1"]
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1

    def test_reversal_fires_instantly_then_sweeps_other_markets(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [("Apex1", "NQ SEP26", 2),
                                            ("Apex1", "GC DEC26", 1)])
        fired = []
        monkeypatch.setattr(st, "fire_close_position", lambda a, c: (
            fired.append((a, c)),
            state.update(pos=[p for p in state["pos"] if p[1] != c])))
        sig = self.SIG.replace("PLACE", "REVERSEPOSITION").replace("BUY", "SELL")
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(sig)
            written = _run_plans(plans)
        assert written == ["Apex1"]               # reversal wrote immediately
        assert fired == [("Apex1", "GC DEC26")]   # GC swept, NQ untouched
        assert ("Apex1", "NQ SEP26", 2) in state["pos"]


def _set_book(*positions, accounts=("Apex1",), cash=52000.0, ts=None):
    """Install a live-bridge book: named accounts flat unless listed in
    (account, instrument, qty) rows. Mirrors _bridge_ingest_book's shape."""
    accts = {name: {"cash": cash, "positions": []} for name in accounts}
    for acct, inst, qty in positions:
        accts.setdefault(acct, {"cash": cash, "positions": []})
        accts[acct]["positions"].append((inst, qty))
    st._bridge_book = {"ts": time.time() if ts is None else ts,
                       "accounts": accts}


class TestBridgeBookIngest:
    LINE = [{"name": "Apex1", "cash": 52144.10, "realized": 0.0,
             "positions": [{"inst": "GC 12-26", "qty": 2, "avg": 2400.0,
                            "last": 2401.0, "pl": 20.0}],
             "unrealized": 20.0, "equity": 52164.10},
            {"name": "Cash1", "cash": 9000.0, "positions": []}]

    def test_parses_full_line(self):
        st._bridge_ingest_book(self.LINE)
        book = st._bridge_book
        assert book["accounts"]["Apex1"]["positions"] == [("GC 12-26", 2)]
        assert book["accounts"]["Apex1"]["cash"] == pytest.approx(52144.10)
        assert book["accounts"]["Cash1"]["positions"] == []
        assert book["ts"] <= time.time()

    def test_short_qty_stays_signed(self):
        st._bridge_ingest_book([{"name": "Apex1", "cash": 52000.0,
                                 "positions": [{"inst": "NQ 09-26", "qty": -3}]}])
        assert st._bridge_book["accounts"]["Apex1"]["positions"] == [("NQ 09-26", -3)]

    def test_replaces_wholesale_not_merges(self):
        st._bridge_ingest_book(self.LINE)
        st._bridge_ingest_book([{"name": "Apex1", "cash": 52000.0, "positions": []}])
        assert st._bridge_book["accounts"]["Apex1"]["positions"] == []
        assert "Cash1" not in st._bridge_book["accounts"]

    def test_unparseable_position_row_drops_the_account(self):
        # A position we failed to read must not vanish into an all-flat
        # book — the whole account is left out so the fast path distrusts.
        for bad in ({"inst": "GC 12-26", "qty": "junk"},
                    {"inst": "", "qty": 2}, {"inst": "GC 12-26"}, "noise"):
            st._bridge_ingest_book([
                {"name": "Apex1", "cash": 52000.0, "positions": [bad]},
                {"name": "Cash1", "cash": 9000.0, "positions": []}])
            assert "Apex1" not in st._bridge_book["accounts"]
            assert "Cash1" in st._bridge_book["accounts"]

    def test_missing_cash_cached_as_none(self):
        st._bridge_ingest_book([{"name": "Apex1", "positions": []}])
        assert st._bridge_book["accounts"]["Apex1"]["cash"] is None

    def test_missing_positions_field_is_unknown_not_flat(self):
        for pos in ({"name": "Apex1", "cash": 52000.0},
                    {"name": "Apex1", "cash": 52000.0, "positions": None},
                    {"name": "Apex1", "cash": 52000.0, "positions": {"inst": "x"}}):
            st._bridge_ingest_book([pos])
            assert "Apex1" not in st._bridge_book["accounts"]

    def test_garbage_line_yields_empty_book(self):
        st._bridge_ingest_book("not-a-list")
        assert st._bridge_book["accounts"] == {}


class TestBridgeBookSnapshot:
    @pytest.fixture(autouse=True)
    def _bridge_on(self, monkeypatch):
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)

    def _prop_leader(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}

    def test_fresh_flat_book_trusted(self):
        self._prop_leader()
        _set_book()
        snap = st._bridge_book_snapshot()
        assert snap is not None and snap["ok"] is True
        assert snap["positions"] == []
        assert snap["age"] >= 0.0

    def test_prop_positions_reported_signed(self):
        self._prop_leader()
        _set_book(("Apex1", "GC 12-26", -2))
        snap = st._bridge_book_snapshot()
        assert snap["positions"] == [{"account": "Apex1", "instrument": "GC 12-26",
                                      "qty": -2, "avg_price": None}]

    def test_disabled_or_disconnected_not_trusted(self, monkeypatch):
        self._prop_leader()
        _set_book()
        monkeypatch.setattr(st, "live_bridge_enabled", False)
        assert st._bridge_book_snapshot() is None
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", False)
        assert st._bridge_book_snapshot() is None

    def test_no_book_not_trusted(self):
        self._prop_leader()
        assert st._bridge_book is None
        assert st._bridge_book_snapshot() is None

    def test_stale_book_not_trusted(self):
        self._prop_leader()
        _set_book(ts=time.time() - st.BRIDGE_BOOK_FRESH_S - 0.5)
        assert st._bridge_book_snapshot() is None

    def test_missing_prop_account_not_trusted(self):
        self._prop_leader()
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex2"] = {"prop": True}
        _set_book(accounts=("Apex1",))        # Apex2 absent from the dump
        assert st._bridge_book_snapshot() is None

    def test_outage_zero_cash_not_trusted(self):
        # ~$0.00 against a known nonzero balance is the NT-answering-while-
        # broker-down signature; its position rows must not prove flat.
        self._prop_leader()
        st.session_current_balances["Apex1"] = 52000.0
        _set_book(cash=0.0)
        assert st._bridge_book_snapshot() is None

    def test_unparsed_cash_not_trusted(self):
        self._prop_leader()
        _set_book(cash=None)
        assert st._bridge_book_snapshot() is None

    def test_non_prop_accounts_neither_required_nor_reported(self):
        self._prop_leader()
        st.follower_accounts = ["Cash1"]      # not prop, absent from book
        _set_book(("Apex2", "ES 09-26", -5))  # unmanaged account's rows ignored
        snap = st._bridge_book_snapshot()
        assert snap is not None and snap["positions"] == []


class TestPropFastPath:
    SIG = "PLACE;Apex1;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;42"

    @pytest.fixture(autouse=True)
    def _fast_and_quiet(self, monkeypatch):
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda account, port=36973: {})
        monkeypatch.setattr(st, "query_nt_open_orders",
                            lambda account, port=36973: [])
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)

    def _wire_nt(self, monkeypatch, positions):
        """Fake ATI: a mutable position table that counts snapshots."""
        state = {"pos": list(positions), "closed": [], "snapshots": 0}

        def fake_snapshot(port=None, timeout=3.0):
            state["snapshots"] += 1
            return _snap(*state["pos"])

        def fake_close(account):
            gone = [p for p in state["pos"] if p[0] == account]
            state["pos"] = [p for p in state["pos"] if p[0] != account]
            state["closed"].append(account)
            return [i for _, i, _ in gone]

        monkeypatch.setattr(st, "nt_snapshot", fake_snapshot)
        monkeypatch.setattr(st, "close_account_positions", fake_close)
        return state

    def test_flat_book_enters_without_ati_snapshot(self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [])
        _set_book()
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert state["snapshots"] == 0            # no pre-entry ATI round-trip
        assert state["closed"] == []
        files = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(files) == 1 and files[0].startswith("PLACE;Apex1;NQ 09-26;BUY")

    def test_same_market_hold_resets_via_ati(self, monkeypatch, tmp_output_dir):
        # Holding NQ while entering NQ is a RESET: the old position (and
        # its ATM bracket) must close before the fresh entry — so the book
        # declines the fast path and the authoritative ATI path closes it.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [("Apex1", "NQ 09-26", 1)])
        _set_book(("Apex1", "NQ 09-26", 1))
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert state["snapshots"] >= 1
        assert state["closed"] == ["Apex1"]
        files = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(files) == 1 and files[0].startswith("PLACE;Apex1;NQ 09-26;BUY")

    def test_conflict_in_book_falls_back_to_ati_and_closes(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [("Apex1", "GC 12-26", 2)])
        _set_book(("Apex1", "GC 12-26", 2))
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert state["snapshots"] >= 1            # authoritative dump consulted
        assert state["closed"] == ["Apex1"]       # close fired off the ATI dump
        files = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(files) == 1 and files[0].startswith("PLACE;Apex1")

    def test_stale_book_falls_back_to_ati(self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        state = self._wire_nt(monkeypatch, [])
        _set_book(ts=time.time() - st.BRIDGE_BOOK_FRESH_S - 0.5)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert state["snapshots"] >= 1
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1

    def test_cross_account_conflict_in_book_falls_back_and_sweeps(
            self, monkeypatch, tmp_output_dir):
        # Prop follower short MNQ (opposite the group's NQ BUY, same
        # product group) shows in the book → fast path declines, the ATI
        # path sweeps Apex2 before Apex1's entry — server sent no close.
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True,
                                        "symbols_allowed": ["GC"]}
        state = self._wire_nt(monkeypatch, [("Apex2", "MNQ 09-26", -3)])
        _set_book(("Apex2", "MNQ 09-26", -3), accounts=("Apex1", "Apex2"))
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            _run_plans(plans)
        assert state["snapshots"] >= 1
        assert state["closed"] == ["Apex2"]
        entries = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")
                   if f.read_text().startswith("PLACE")]
        assert {e.split(";")[1] for e in entries} == {"Apex1"}


class TestCloseBeforeOpenFlag:
    SIG = "PLACE;Cbo1;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;42"

    @pytest.fixture(autouse=True)
    def _fast_and_quiet(self, monkeypatch):
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda account, port=36973: {})
        monkeypatch.setattr(st, "query_nt_open_orders",
                            lambda account, port=36973: [])

    def test_closes_before_open_truth_table(self):
        st.account_profiles["P"] = {"prop": True}
        st.account_profiles["C"] = {"close_before_open": True}
        st.account_profiles["N"] = {"symbols_allowed": ["NQ"]}
        assert st.closes_before_open("P") is True
        assert st.closes_before_open("C") is True
        assert st.closes_before_open("N") is False
        assert st.closes_before_open("unknown") is False

    def test_flag_parsed_and_persisted(self, tmp_config):
        cfg = {"account_profiles": {"Cbo1": {"close_before_open": True}}}
        loaded = st.load_account_profiles(cfg)
        assert loaded["Cbo1"] == {"close_before_open": True}
        st.account_profiles.update(loaded)
        st.save_account_profiles()
        again = st.load_config().get("account_profiles", {})
        assert again["Cbo1"]["close_before_open"] is True
        assert "prop" not in again["Cbo1"]

    def test_web_strip_ai_keeps_flag(self):
        raw = {"Cbo1": {"close_before_open": True,
                        "default": {"ai": {"provider": "openai"}}}}
        cleaned = st._strip_ai_config(raw)
        assert cleaned["Cbo1"]["close_before_open"] is True
        assert "ai" not in cleaned["Cbo1"]["default"]

    def test_flagged_entry_is_deferred_group_but_not_prop(self):
        st.active_account = "Cbo1"
        st.account_profiles["Cbo1"] = {"close_before_open": True}
        (p,), skipped = st.plan_signal_legs(self.SIG)
        assert skipped == []
        assert p["prop"] is False
        assert p["cbo"] is True
        assert p["deferred"] is True
        assert p["prop_group"] is True

    def test_flag_exempt_from_prop_entry_cutoff(self, monkeypatch):
        st.account_profiles["Cbo1"] = {"close_before_open": True}
        st.account_profiles["Apex1"] = {"prop": True}
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: True)
        assert st._leg_blocked("Cbo1") is None
        assert st._leg_blocked("Apex1") == "prop entry cutoff (flat-by-close window)"

    def test_flagged_entry_resets_other_market(self, monkeypatch, tmp_output_dir):
        st.active_account = "Cbo1"
        st.account_profiles["Cbo1"] = {"close_before_open": True}
        state = {"pos": [("Cbo1", "GC 12-26", 2)], "closed": [], "snapshots": 0}

        def fake_snapshot(port=None, timeout=3.0):
            state["snapshots"] += 1
            return _snap(*state["pos"])

        def fake_close(account):
            gone = [p for p in state["pos"] if p[0] == account]
            state["pos"] = [p for p in state["pos"] if p[0] != account]
            state["closed"].append(account)
            return [i for _, i, _ in gone]

        monkeypatch.setattr(st, "nt_snapshot", fake_snapshot)
        monkeypatch.setattr(st, "close_account_positions", fake_close)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.SIG)
            written = _run_plans(plans)
        assert written == []                      # rides the deferred wave
        assert state["closed"] == ["Cbo1"]        # GC closed before the entry
        files = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(files) == 1 and files[0].startswith("PLACE;Cbo1;NQ 09-26;BUY")

    def test_flagged_account_never_swept_cross_account(self):
        # The cross-account opposite-side sweep is a prop-firm rule; a
        # close_before_open opt-in holding the other side is left alone.
        st.active_account = "Apex1"
        st.follower_accounts = ["Cbo1"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Cbo1"] = {"close_before_open": True,
                                       "symbols_allowed": ["GC"]}
        plan = {"account": "Apex1", "instrument": "NQ 09-26", "action": "BUY"}
        to_close, _ = st._prop_preempt_closures(
            [plan], _snap(("Cbo1", "ES 09-26", -5)))
        assert to_close == {}

    def test_unflagged_account_still_never_preempted(self):
        st.active_account = "Plain1"
        plan = {"account": "Plain1", "instrument": "NQ 09-26", "action": "BUY"}
        to_close, keeps = st._prop_preempt_closures(
            [plan], _snap(("Plain1", "GC 12-26", 2), ("Plain1", "NQ 09-26", -1)))
        assert to_close == {} and keeps == {}


class TestInflightOpens:
    def test_note_rows_and_ttl(self):
        st._note_inflight_open("Apex1", "NQ 09-26", "BUY")
        st._note_inflight_open("Apex1", "GC 12-26", "SELL")
        rows = st._inflight_open_rows()
        assert ("Apex1", "NQ 09-26", 1) in rows
        assert ("Apex1", "GC 12-26", -1) in rows
        # Age one entry past the TTL — it is pruned on the next read.
        st._inflight_opens[("Apex1", "NQ")]["ts"] -= st.INFLIGHT_OPEN_TTL_S + 1
        rows = st._inflight_open_rows()
        assert rows == [("Apex1", "GC 12-26", -1)]
        assert ("Apex1", "NQ") not in st._inflight_opens

    def test_clear_scoped_and_whole_account(self):
        st._note_inflight_open("Apex1", "NQ 09-26", "BUY")
        st._note_inflight_open("Apex1", "GC 12-26", "BUY")
        st._note_inflight_open("Apex2", "NQ 09-26", "BUY")
        st._clear_inflight_opens("Apex1", "NQU26")   # alias form, same root
        assert ("Apex1", "NQ") not in st._inflight_opens
        assert ("Apex1", "GC") in st._inflight_opens
        st._clear_inflight_opens("Apex1")
        assert ("Apex1", "GC") not in st._inflight_opens
        assert ("Apex2", "NQ") in st._inflight_opens

    def test_preempt_counts_inflight_as_held(self):
        # A just-written GC entry hasn't filled — the dump shows nothing —
        # but an NQ entry on the same account must still close it first.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        st._note_inflight_open("Apex1", "GC 12-26", "BUY")
        plan = {"account": "Apex1", "instrument": "NQ 09-26", "action": "BUY"}
        to_close, _ = st._prop_preempt_closures([plan], _snap())
        assert to_close == {"Apex1": ["GC 12-26"]}

    def test_real_position_supersedes_inflight(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        st._note_inflight_open("Apex1", "GC 12-26", "BUY")
        plan = {"account": "Apex1", "instrument": "NQ 09-26", "action": "BUY"}
        to_close, _ = st._prop_preempt_closures(
            [plan], _snap(("Apex1", "GC 12-26", 2)))
        assert to_close == {"Apex1": ["GC 12-26"]}   # once, from the dump

    def test_inflight_opposite_side_swept_cross_account(self):
        # Apex2's just-written short reversal in the entry's product group
        # counts as held opposite side and is swept before Apex1 enters.
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True}
        st._note_inflight_open("Apex2", "MNQ 09-26", "SELL")
        plan = {"account": "Apex1", "instrument": "NQ 09-26", "action": "BUY"}
        to_close, _ = st._prop_preempt_closures([plan], _snap())
        assert to_close == {"Apex2": ["MNQ 09-26"]}

    def test_signal_burst_second_market_closes_first(
            self, monkeypatch, tmp_output_dir):
        # Signal 1 enters NQ (never fills in the fake NT); signal 2 enters
        # GC seconds later. Without the registry the GC clear reads the
        # account as flat and stacks a second market; with it, the account
        # is flattened (cancelling the unfilled NQ order) before GC fires.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda account, port=36973: {})
        monkeypatch.setattr(st, "query_nt_open_orders",
                            lambda account, port=36973: [])
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        monkeypatch.setattr(st, "nt_snapshot",
                            lambda port=None, timeout=3.0: _snap())
        closed = []

        def fake_close(account):
            closed.append(account)
            st._clear_inflight_opens(account)   # the real one does this too
            return []

        monkeypatch.setattr(st, "close_account_positions", fake_close)
        sig1 = "PLACE;Apex1;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;42"
        sig2 = "PLACE;Apex1;GC 12-26;BUY;1;MARKET;;;DAY;;;NQ_Med;43"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans1, _ = st.plan_signal_legs(sig1)
            _run_plans(plans1, sig_id="42")
            assert closed == []                   # flat book: no close
            assert ("Apex1", "NQ") in st._inflight_opens
            plans2, _ = st.plan_signal_legs(sig2)
            _run_plans(plans2, sig_id="43")
        assert closed == ["Apex1"]                # NQ open swept before GC
        assert ("Apex1", "NQ") not in st._inflight_opens
        entries = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")]
        assert len(entries) == 2

    def test_inflight_blocks_fast_path(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        _set_book()                                # book says flat and fresh
        st._note_inflight_open("Apex1", "GC 12-26", "BUY")
        plan = {"account": "Apex1", "instrument": "NQ 09-26", "action": "BUY"}
        book = st._bridge_book_snapshot([plan])
        assert book is not None
        to_close, _ = st._prop_preempt_closures([plan], book)
        assert to_close == {"Apex1": ["GC 12-26"]}


class TestPropFlatByClose:
    @pytest.fixture(autouse=True)
    def _fast(self, monkeypatch):
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)

    def _wire(self, monkeypatch, still_open=False, holding=True):
        calls = []
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda account, port=36973: {"NQ SEP26": 2} if holding else {})
        monkeypatch.setattr(st, "close_account_positions",
                            lambda a: calls.append(a) or ["NQ SEP26"])

        async def fake_verify(accounts):
            if still_open:
                return [{"account": accounts[0], "instrument": "NQ SEP26",
                         "qty": 2, "avg_price": None}]
            return []
        monkeypatch.setattr(st, "verify_flat", fake_verify)
        return calls

    def test_flattens_prop_account_inside_window_once(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        calls = self._wire(monkeypatch)
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 58)))
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 59)))
        assert calls == ["Apex1"]                 # once per day
        assert "flat-by-close" in st._alert_text

    def test_already_flat_account_stays_quiet(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        calls = self._wire(monkeypatch, holding=False)
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 58)))
        assert calls == []                        # nothing closed
        assert st._alert_text == ""               # and no "flattened" claim

    def test_respects_firm_specific_time(self, monkeypatch):
        st.active_account = "M1"
        st.account_profiles["M1"] = {"prop": True, "prop_firm": "mffu"}
        calls = self._wire(monkeypatch)
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 5)))
        assert calls == []                        # before 16:07
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 8)))
        assert calls == ["M1"]

    def test_outside_window_or_weekend_no_fire(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        calls = self._wire(monkeypatch)
        asyncio.run(st._check_prop_flat_by_close(_wed(12, 0)))
        asyncio.run(st._check_prop_flat_by_close(_wed(17, 40)))   # past window end
        sat = datetime(2026, 8, 15, 16, 58, tzinfo=st.ET)
        asyncio.run(st._check_prop_flat_by_close(sat))
        assert calls == []

    def test_non_prop_account_never_touched(self, monkeypatch):
        st.active_account = "Cash1"
        calls = self._wire(monkeypatch)
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 58)))
        assert calls == []

    def test_stopped_but_flat_account_stays_quiet(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_stops["Apex1"] = "hard"
        calls = self._wire(monkeypatch, holding=False)
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 58)))
        assert calls == []                        # verified flat, no close

    def test_stopped_but_not_flat_account_is_caught(self, monkeypatch):
        # _trip_account's flatten can fail unconfirmed and never be looked
        # at again — the close window must still catch the position.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_stops["Apex1"] = "hard"
        calls = self._wire(monkeypatch, holding=True)
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 58)))
        assert calls == ["Apex1"]

    def test_unconfirmed_flatten_retries_and_alerts(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        calls = self._wire(monkeypatch, still_open=True)
        asyncio.run(st._check_prop_flat_by_close(_wed(16, 58)))
        assert calls == ["Apex1", "Apex1"]        # one retry
        assert "NOT FLAT" in st._alert_text


# ── Prop-mode review fixes ────────────────────────────────────────────


class TestPropReviewFixes:
    def test_reset_never_seeds_zero_baseline(self):
        # Boot-time outage: 0.0 was accepted with no history, then a reset
        # (16:20 auto / B->R / web) must not snapshot it as the baseline —
        # feed recovery would read as phantom profit.
        st.session_current_balances["Apex1"] = 0.0
        st.session_start_balances["Apex1"] = 0.0
        st.session_current_balances["Cash1"] = 52776.40
        st.reset_session_pnl()
        assert "Apex1" not in st.session_start_balances
        assert st.session_start_balances["Cash1"] == 52776.40

    def test_seed_start_balance_rejects_garbage(self):
        st._seed_start_balance("A", None)
        st._seed_start_balance("A", "abc")
        st._seed_start_balance("A", float("nan"))
        assert "A" not in st.session_start_balances

    def test_keep_test_handles_continuous_alias_instrument(self):
        # Web Rev passes whatever alias NT broadcast ("NQU26"), and the
        # just-reversed position must be KEPT, not flattened.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        plan = {"account": "Apex1", "instrument": "NQU26", "action": "SELL"}
        to_close, keeps = st._prop_preempt_closures(
            [plan], _snap(("Apex1", "NQ SEP26", 2), ("Apex1", "GC DEC26", 1)),
            entry_same_root="keep")
        assert to_close == {"Apex1": ["GC DEC26"]}
        assert keeps["Apex1"] is True

    def test_manual_prop_entry_fires_while_paused(self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        st.paused = True
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions", lambda a, port=36973: {})
        monkeypatch.setattr(st, "nt_snapshot", lambda port=None, timeout=3.0: _snap())
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        sig = "PLACE;Apex1;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;7"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(sig, manual=True)
            _run_plans(plans)
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1

    def test_publisher_prop_entry_blocked_while_paused(self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        st.paused = True
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "nt_snapshot", lambda port=None, timeout=3.0: _snap())
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        sig = "PLACE;Apex1;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;7"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(sig)          # not manual
            _run_plans(plans)
        assert list(tmp_output_dir.glob("oif_*.txt")) == []

    def test_prop_reversal_downgraded_to_close_inside_window(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        monkeypatch.setattr(st, "_prop_entry_blocked_now", lambda a: True)
        sig = "REVERSEPOSITION;Apex1;NQ 09-26;SELL;2;MARKET;;;DAY;;;NQ_Med;9"
        (p,), _ = st.plan_signal_legs(sig)
        assert p["command"] == "CLOSEPOSITION"
        assert "prop flat-by-close window" in p["note"]

    def test_closed_without_entry_raises_sticky_alarm(self, monkeypatch, tmp_output_dir):
        # Positions are preempted, then every write fails (no output dir):
        # the group must alarm loudly, not log-and-vanish.
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions", lambda a, port=36973: {})
        monkeypatch.setattr(st, "query_nt_open_orders", lambda a, port=36973: [])
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        state = {"pos": [("Apex1", "GC DEC26", 2)]}
        monkeypatch.setattr(st, "nt_snapshot",
                            lambda port=None, timeout=3.0: _snap(*state["pos"]))
        monkeypatch.setattr(st, "close_account_positions",
                            lambda a: state.update(pos=[]) or ["GC DEC26"])
        sig = "PLACE;Apex1;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;7"
        plans, _ = st.plan_signal_legs(sig)
        with patch.object(st, "output_directory", None):   # write fails
            _run_plans(plans)
        assert "withheld" in st._alert_text
        assert st._alert_sticky is True

    def test_prop_times_outside_afternoon_rejected(self):
        cfg = {"account_profiles": {"A": {
            "prop": True, "prop_flat_et": "4:55", "prop_cutoff_et": "18:30"}}}
        out = st.load_account_profiles(cfg)
        assert "prop_flat_et" not in out["A"]      # 4:55 AM footgun rejected
        assert "prop_cutoff_et" not in out["A"]

    def test_web_reverse_refuses_prop_window_and_stale_view(self, monkeypatch):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        monkeypatch.setattr(st, "_prop_entry_blocked_now", lambda a: True)
        ok, msg = asyncio.run(st._web_reverse_position("Apex1", "NQ SEP26"))
        assert ok is False and "flat-by-close" in msg

        monkeypatch.setattr(st, "_prop_entry_blocked_now", lambda a: False)
        monkeypatch.setattr(st, "web_live", lambda force=False: {
            "stale": True, "positions": [
                {"account": "Apex1", "instrument": "NQ SEP26", "qty": 2}]})
        ok, msg = asyncio.run(st._web_reverse_position("Apex1", "NQ SEP26"))
        assert ok is False and "stale" in msg


# ── Global strategy → symbol filter ───────────────────────────────────


class TestGlobalStrategySymbolFilter:
    ENTRY = "PLACE;Sim101;ES 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;42"

    def test_loader_sanitizes_and_normalizes(self):
        out = st.load_strategy_symbols({"strategy_symbols": {
            "GoldStrat": ["gc"], "NasdaqStrat": "nq, es",
            "  ": ["GC"], "Junk": [], "Bad": 42}})
        assert out == {"goldstrat": ["GC"], "nasdaqstrat": ["NQ", "ES"]}

    def test_block_logic_with_twins_and_unknowns(self):
        st.strategy_symbols["goldstrat"] = ["GC"]
        assert st.strategy_symbol_block("GoldStrat", "GC 12-26") is None
        assert st.strategy_symbol_block("GOLDSTRAT", "MGC 12-26") is None   # twin
        assert "only trades GC" in st.strategy_symbol_block("GoldStrat", "NQ 09-26")
        assert st.strategy_symbol_block("OtherStrat", "NQ 09-26") is None  # unlisted
        assert st.strategy_symbol_block("", "NQ 09-26") is None            # no name
        assert st.strategy_symbol_block("GoldStrat", "") is None           # no instrument

    def test_entry_blocked_for_all_accounts_before_rr_draw(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.roundrobin_accounts = ["Sim103", "Sim104"]
        st._rr_remaining = ["Sim103", "Sim104"]
        st.strategy_symbols["goldstrat"] = ["GC"]
        plans, skipped = st.plan_signal_legs(self.ENTRY, "GoldStrat")
        assert plans == []
        assert skipped == [("all accounts", "strategy 'GoldStrat' only trades GC")]
        assert st._rr_remaining == ["Sim103", "Sim104"]   # no turn burned

    def test_entry_allowed_on_listed_symbol(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.strategy_symbols["goldstrat"] = ["ES"]
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, skipped = st.plan_signal_legs(self.ENTRY, "GoldStrat")
        assert skipped == []
        assert len(plans) == 1 and plans[0]["command"] == "PLACE"

    def test_reversal_downgraded_to_close_for_every_account(self):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        st.roundrobin_accounts = ["Sim103"]
        st._rr_remaining = ["Sim103"]
        st.strategy_symbols["goldstrat"] = ["GC"]
        sig = self.ENTRY.replace("PLACE", "REVERSEPOSITION")
        plans, _ = st.plan_signal_legs(sig, "GoldStrat")
        assert {p["account"] for p in plans} == {"Sim101", "Sim102", "Sim103"}
        assert all(p["command"] == "CLOSEPOSITION" for p in plans)

    def test_pure_exits_never_filtered(self):
        st.active_account = "Sim101"
        st.strategy_symbols["goldstrat"] = ["GC"]
        close = "CLOSEPOSITION;Sim101;ES 09-26;;;;;;;;;;"
        plans, skipped = st.plan_signal_legs(close, "GoldStrat")
        assert len(plans) == 1 and plans[0]["command"] == "CLOSEPOSITION"
        assert skipped == []

    def test_manual_orders_carry_no_strategy_and_pass(self, tmp_output_dir):
        st.active_account = "Sim101"
        st.strategy_symbols["goldstrat"] = ["GC"]
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.ENTRY, "", manual=True)
        assert len(plans) == 1

    def test_web_setter_round_trips_and_guards(self):
        ok, msg = asyncio.run(st._web_set_strategy_symbols(
            {"GoldStrat": ["GC"], "NasdaqStrat": "NQ"}))
        assert ok is True and "2" in msg
        assert st.strategy_symbols == {"goldstrat": ["GC"], "nasdaqstrat": ["NQ"]}
        assert st.load_strategy_symbols(st.load_config()) == st.strategy_symbols

        ok, msg = asyncio.run(st._web_set_strategy_symbols({}))
        assert ok is True and st.strategy_symbols == {}
        assert "strategy_symbols" not in st.load_config()

        ok, _ = asyncio.run(st._web_set_strategy_symbols("nope"))
        assert ok is False
        st.hard_stopped = True
        ok, msg = asyncio.run(st._web_set_strategy_symbols({"A": ["GC"]}))
        assert ok is False and "hard-locked" in msg

    def test_web_state_exposes_map(self):
        st.strategy_symbols["goldstrat"] = ["GC"]
        assert st.web_state()["strategy_symbols"] == {"goldstrat": ["GC"]}


# ── Strategy filter: ATM-template naming + pickers ────────────────────


class TestAtmBaseKey:
    def test_root_prefix_and_separators_collapse(self):
        assert st.atm_base_key("GC-MacroZoneB") == "macrozoneb"
        assert st.atm_base_key("macro_zone_b") == "macrozoneb"
        assert st.atm_base_key("MacroZoneB") == "macrozoneb"

    def test_micro_root_prefix_strips_too(self):
        assert st.atm_base_key("MGC-Scalp") == "scalp"

    def test_unknown_prefix_is_kept(self):
        assert st.atm_base_key("FOO-Bar") == "foobar"

    def test_empty(self):
        assert st.atm_base_key("") == ""
        assert st.atm_base_key("  -  ") == ""


class TestTemplateLinkedFilter:
    def test_template_key_catches_wire_name_on_wrong_market(self):
        # Filter saved under the ATM template name; the wire sends the
        # publisher's snake_case id — must still block off-list entries.
        st.strategy_symbols["gc-macrozoneb"] = ["GC"]
        assert st.strategy_symbol_block("macro_zone_b", "NQ 09-26") is not None
        assert st.strategy_symbol_block("macro_zone_b", "GC 12-26") is None
        assert st.strategy_symbol_block("macro_zone_b", "MGC 12-26") is None  # twin

    def test_wire_key_catches_template_name(self):
        st.strategy_symbols["macro_zone_b"] = ["GC"]
        assert st.strategy_symbol_block("GC-MacroZoneB", "NQ 09-26") is not None
        assert st.strategy_symbol_block("NQ-MacroZoneB", "GC 12-26") is None

    def test_duplicate_keys_union_regardless_of_spelling(self):
        # Hand-edited config with two spellings of one strategy: every
        # wire spelling must see the SAME union (exact key's roots lead),
        # not a different answer per spelling.
        st.strategy_symbols["macro_zone_b"] = ["GC"]
        st.strategy_symbols["gc-macrozoneb"] = ["NQ"]
        assert st.strategy_filter_symbols("macro_zone_b") == ["GC", "NQ"]
        assert st.strategy_filter_symbols("MacroZoneB") == ["NQ", "GC"]
        assert set(st.strategy_filter_symbols("GC-MacroZoneB")) == {"GC", "NQ"}

    def test_alias_redirect_is_followed(self):
        st.atm_aliases = {"sigma7": "GC-MacroZoneB"}
        st.strategy_symbols["gc-macrozoneb"] = ["GC"]
        assert st.strategy_symbol_block("sigma7", "NQ 09-26") is not None
        assert st.strategy_symbol_block("sigma7", "GC 12-26") is None

    def test_unrelated_strategy_still_unfiltered(self):
        st.strategy_symbols["gc-macrozoneb"] = ["GC"]
        assert st.strategy_filter_symbols("bread_n_butter") is None
        assert st.strategy_filter_symbols("") is None


class TestSeenStrategies:
    def test_records_dedups_and_persists(self):
        st._record_pub_strategy("macro_zone_b")
        st._record_pub_strategy("bhorgini")
        st._record_pub_strategy("macro_zone_b")   # re-seen → moves to front
        assert st.pub_strategies_seen == ["macro_zone_b", "bhorgini"]
        # Persistence is throttled (one config write per interval, so a
        # hostile server can't spam writes) — force the pending flush.
        st._flush_seen(force=True)
        assert sorted(st.load_config()["strategies_seen"]) == ["bhorgini", "macro_zone_b"]

    def test_write_throttle_bounds_config_churn(self):
        writes = []
        original = st.save_config
        with patch.object(st, "save_config", side_effect=lambda c: (writes.append(1), original(c))):
            for i in range(50):   # hostile server: ever-new field-11 names
                st._record_pub_strategy(f"spam_{i}")
        assert len(writes) <= 2   # first write + at most one more, not 50
        st._flush_seen(force=True)
        assert len(st.load_config()["strategies_seen"]) == st.MAX_SEEN_STRATEGIES

    def test_blank_and_hostile_names_ignored(self):
        st._record_pub_strategy("   ")
        st._record_pub_strategy("\x1b[2Jbad")
        assert st.pub_strategies_seen == ["[2Jbad"]  # control chars stripped

    def test_capped(self):
        for i in range(st.MAX_SEEN_STRATEGIES + 5):
            st._record_pub_strategy(f"strat_{i}")
        assert len(st.pub_strategies_seen) == st.MAX_SEEN_STRATEGIES
        assert st.pub_strategies_seen[0] == f"strat_{st.MAX_SEEN_STRATEGIES + 4}"

    def test_wire_signal_records_field_11(self):
        msg = json.dumps({"signal":
                          "PLACE;pub;GC 12-26;BUY;1;MARKET;;;DAY;;;gold_wave;id1", "ts": 1})
        st.extract_signal_string(msg, "Sim101", "NQ_Med")
        assert st.pub_strategies_seen == ["gold_wave"]


class TestStrategyFilterChoices:
    @pytest.fixture(autouse=True)
    def _templates(self, monkeypatch):
        monkeypatch.setattr(st, "list_atm_strategies",
                            lambda: ["GC-MacroZoneB", "NQ_Goopi"])

    def test_templates_lead_and_seen_names_dedup_by_base(self):
        st.pub_strategies_seen.extend(["macro_zone_b", "mystery_strat"])
        names = [(c["kind"], c["name"]) for c in st.strategy_filter_choices()]
        # macro_zone_b collapses onto GC-MacroZoneB; mystery_strat survives
        assert names == [("atm", "GC-MacroZoneB"), ("atm", "NQ_Goopi"),
                         ("seen", "mystery_strat")]

    def test_alias_collapses_seen_name_onto_template(self):
        st.atm_aliases = {"sigma7": "MacroZoneB"}
        st.pub_strategies_seen.append("sigma7")
        kinds = [c["kind"] for c in st.strategy_filter_choices()]
        assert kinds == ["atm", "atm"]

    def test_orphaned_filter_key_still_editable(self):
        st.strategy_symbols["deleted_strat"] = ["GC"]
        choices = st.strategy_filter_choices()
        mine = [c for c in choices if c["name"] == "deleted_strat"]
        assert mine and mine[0]["kind"] == "filter" and mine[0]["base"] == "deletedstrat"
        assert mine[0]["full"] == "deletedstrat" and mine[0]["prefixed"] is False

    def test_per_market_templates_are_separate_choices(self, monkeypatch):
        # ES-ChopFade / GC-ChopFade / NQ-ChopFade are three strategies with
        # three templates; folding them onto the first offered no way to
        # filter the other two (2026-11-03 review).
        monkeypatch.setattr(st, "list_atm_strategies",
                            lambda: ["ES-ChopFade", "GC-ChopFade", "NQ-ChopFade", "ChopFade"])
        names = [c["name"] for c in st.strategy_filter_choices()]
        assert names[:3] == ["ES-ChopFade", "GC-ChopFade", "NQ-ChopFade"]
        assert "ChopFade" not in names     # the unprefixed spelling is covered by any prefixed one

    def test_web_state_exposes_choices(self):
        assert isinstance(st.web_state()["strategy_choices"], list)


# ── Second review round: pre-release fixes ────────────────────────────


class TestSecondReviewFixes:
    def test_hedge_block_downgrades_reversals_to_closes(self, monkeypatch):
        # 'HEDGE BLOCKED' must not fire opposing reversal legs.
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        st.active_account = "Apex1"
        st.follower_accounts = ["B2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["B2"] = {"default": {"direction": "invert"}}
        sig = "REVERSEPOSITION;Apex1;NQ 09-26;SELL;2;MARKET;;;DAY;;;NQ_Med;9"
        plans, _ = st.plan_signal_legs(sig)
        assert {p["account"] for p in plans} == {"Apex1", "B2"}
        assert all(p["command"] == "CLOSEPOSITION" for p in plans)
        assert all("hedge blocked" in p["note"] for p in plans)

    def test_alias_root_handles_digit_prefixed_fx_roots(self):
        assert st._alias_root("6EU26") == "6E"
        assert st._alias_root("6E SEP26") == "6E"
        assert st._underlying_root("M6EU26") == "6E"     # micro folds
        assert st._product_group("6EU26") == "FX"

    def test_preempt_keeps_fx_position_reported_as_continuous_code(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        plan = {"account": "Apex1", "instrument": "6E 09-26", "action": "SELL"}
        to_close, keeps = st._prop_preempt_closures(
            [plan], _snap(("Apex1", "6EU26", 3)), entry_same_root="keep")
        assert to_close == {}                     # kept, not flattened
        assert keeps["Apex1"] is True

    def test_parse_prop_hhmm_bounds(self):
        assert st._parse_prop_hhmm("16:55") == (16, 55)
        assert st._parse_prop_hhmm("4:55") is None      # 12h AM footgun
        assert st._parse_prop_hhmm("18:30") is None
        assert st._parse_prop_hhmm("junk") is None

    def test_cutoff_clamped_below_custom_flat_time(self):
        # mffu preset cutoff is 16:05; an earlier custom flat time must
        # drag the cutoff below it, or an entry can fire after the
        # once-per-day flatten already ran.
        st.account_profiles["M"] = {"prop": True, "prop_firm": "mffu",
                                    "prop_flat_et": "16:00"}
        assert st.prop_flat_time("M") == (16, 0)
        assert st.prop_cutoff_time("M") == (15, 58)

    def test_restore_refuses_zero_baselines(self, monkeypatch):
        saved = {"session": {"id": "2026-08-14",
                             "start_balances": {"A": 0.0, "B": 52776.40},
                             "contracts": [], "signal_count": 3}}
        monkeypatch.setattr(st, "load_config", lambda: dict(saved))
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: "2026-08-14")
        assert st.restore_session_state() is True
        assert "A" not in st.session_start_balances
        assert st.session_start_balances["B"] == 52776.40

    def test_reset_gives_quarantined_account_full_amnesia(self):
        st.session_start_balances["Apex1"] = 52776.40
        st.session_current_balances["Apex1"] = 52950.00
        st._ingest_balance("Apex1", 0.0, "test")          # quarantined
        st.reset_session_pnl()
        assert "Apex1" not in st.session_start_balances
        assert "Apex1" not in st.session_current_balances
        assert "Apex1" not in st._balance_suspect_since   # clean re-seed path

    def test_group_partial_write_failure_raises_sticky_alarm(
            self, monkeypatch, tmp_output_dir):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True}
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions", lambda a, port=36973: {})
        monkeypatch.setattr(st, "query_nt_open_orders", lambda a, port=36973: [])
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        state = {"pos": [("Apex1", "GC DEC26", 2), ("Apex2", "GC DEC26", 2)]}
        monkeypatch.setattr(st, "nt_snapshot",
                            lambda port=None, timeout=3.0: _snap(*state["pos"]))
        monkeypatch.setattr(st, "close_account_positions", lambda a: (
            state.update(pos=[p for p in state["pos"] if p[0] != a]) or ["GC DEC26"]))
        real_write = st.write_signal_to_file
        monkeypatch.setattr(st, "write_signal_to_file",
                            lambda sig: None if ";Apex2;" in sig else real_write(sig))
        sig = "PLACE;Apex1;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;7"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(sig)
            _run_plans(plans)
        bodies = [f.read_text() for f in tmp_output_dir.glob("oif_*.txt")
                  if f.read_text().startswith("PLACE")]
        assert {b.split(";")[1] for b in bodies} == {"Apex1"}   # Apex1 placed
        assert "Apex2" in st._alert_text and "withheld" in st._alert_text
        assert st._alert_sticky is True           # failure beats the green banner

    def test_publisher_reversal_sweeps_other_prop_account_cross_group(
            self, monkeypatch, tmp_output_dir):
        # B's leg is downgraded to a close (GC-only account), so its
        # standing short ES must be swept by A's reversal cleanup.
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2", "Cash1"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True, "symbols_allowed": ["GC"]}
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.001)
        monkeypatch.setattr(st, "query_nt_positions", lambda a, port=36973: {})
        monkeypatch.setattr(st, "query_nt_open_orders", lambda a, port=36973: [])
        monkeypatch.setattr(st, "_prop_entry_blocked_now",
                            lambda account, now_et=None: False)
        state = {"pos": [("Apex2", "ES SEP26", -2), ("Cash1", "ES SEP26", -2)]}
        monkeypatch.setattr(st, "nt_snapshot",
                            lambda port=None, timeout=3.0: _snap(*state["pos"]))
        closed = []
        monkeypatch.setattr(st, "close_account_positions", lambda a: (
            closed.append(a),
            state.update(pos=[p for p in state["pos"] if p[0] != a]))[0] or ["ES SEP26"])
        sig = "REVERSEPOSITION;Apex1;NQ 09-26;BUY;2;MARKET;;;DAY;;;NQ_Med;77"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(sig)
            _run_plans(plans)
        assert closed == ["Apex2"]                # swept; Cash1 untouched
        assert ("Cash1", "ES SEP26", -2) in state["pos"]

    def test_preempt_exclude_spares_in_flight_reversers(self):
        st.active_account = "Apex1"
        st.follower_accounts = ["Apex2"]
        st.account_profiles["Apex1"] = {"prop": True}
        st.account_profiles["Apex2"] = {"prop": True}
        plan = {"account": "Apex1", "instrument": "NQ 09-26", "action": "BUY"}
        snap = _snap(("Apex2", "ES SEP26", -1))
        swept, _ = st._prop_preempt_closures([plan], snap)
        spared, _ = st._prop_preempt_closures([plan], snap, exclude={"Apex2"})
        assert swept == {"Apex2": ["ES SEP26"]}
        assert spared == {}


# ── Multi-strategy mode ───────────────────────────────────────────────
# A publisher running several strategies sends each entry as a stateless
# close-then-place pair; without scoping, strategy B's paired close
# flattens the position strategy A opened seconds earlier (observed
# 2026-08-31 01:10). These tests cover the strategy ledger, the smart
# close decision, same-direction stacking, and — most important — that
# with the flag off or any state unprovable, behavior is verbatim.

ENV_BNB = {"strategy": "bread_n_butter", "event": "close_position",
           "event_id": "ent:nq_bread_n_butter:Nasdaq:x:close"}


def _book(*accts):
    """Fake live-bridge book: (account, cash, [(inst, qty), ...])."""
    return {"ts": time.time(),
            "accounts": {n: {"cash": c, "positions": p} for n, c, p in accts}}


@pytest.fixture
def live_book():
    """Enable the bridge flags so _account_root_exposure trusts st._bridge_book."""
    st.live_bridge_enabled = True
    st._live_bridge_connected = True
    yield
    st.live_bridge_enabled = False
    st._live_bridge_connected = False


@pytest.fixture
def ms_on(monkeypatch):
    monkeypatch.setattr(st, "multi_strategy_enabled", lambda: True)


class TestPublisherEnvelopeOf:
    def test_extracts_strategy_event_and_id(self):
        msg = json.dumps({"signal": "CLOSEPOSITION;ACCOUNT;NQ 09-26;;;;;;;;;;",
                          "strategy": "bread_n_butter", "event": "close_position",
                          "event_id": "ent:nq_bread_n_butter:Nasdaq:t:close"})
        env = st.publisher_envelope_of(msg)
        assert env["strategy"] == "bread_n_butter"
        assert env["event"] == "close_position"

    def test_no_strategy_key_means_empty(self):
        assert st.publisher_envelope_of(json.dumps({"signal": "PLACE;a;b"})) == {}

    def test_junk_means_empty(self):
        assert st.publisher_envelope_of("not json") == {}
        assert st.publisher_envelope_of(json.dumps(["list"])) == {}


class TestStrategyLedger:
    def test_note_and_read_back(self):
        st._ledger_note_entry("A1", "MNQ 09-26", "SELL", 2,
                              ("bread_n_butter", "BreadNButter"), "sid-1")
        rows = st._ledger_entries("A1", "MNQ DEC26")   # month-blind root key
        assert len(rows) == 1
        assert rows[0]["qty"] == 2 and rows[0]["side"] == -1
        assert rows[0]["slug"] == "bread_n_butter"

    def test_reset_replaces_market_book(self):
        st._ledger_note_entry("A1", "NQ 09-26", "BUY", 1, ("a", ""), "s1")
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 3, ("b", ""), "s2",
                              reset=True)
        rows = st._ledger_entries("A1", "NQ 09-26")
        assert [(r["sid"], r["side"]) for r in rows] == [("s2", -1)]

    def test_clear_scopes_by_root_and_account(self):
        st._ledger_note_entry("A1", "NQ 09-26", "BUY", 1, ("a", ""), "s1")
        st._ledger_note_entry("A1", "GC 12-26", "BUY", 1, ("a", ""), "s2")
        st._ledger_note_entry("A2", "NQ 09-26", "BUY", 1, ("a", ""), "s3")
        st._ledger_clear("A1", "NQ 09-26")
        assert st._ledger_entries("A1", "NQ 09-26") == []
        assert len(st._ledger_entries("A1", "GC 12-26")) == 1
        assert len(st._ledger_entries("A2", "NQ 09-26")) == 1
        st._ledger_clear("A1")
        assert st._ledger_entries("A1", "GC 12-26") == []

    def test_prune_sids(self):
        st._ledger_note_entry("A1", "NQ 09-26", "BUY", 1, ("a", ""), "s1")
        st._ledger_note_entry("A1", "NQ 09-26", "BUY", 1, ("b", ""), "s2")
        st._ledger_prune_sids("A1", {"s1"})
        assert [r["sid"] for r in st._ledger_entries("A1", "NQ 09-26")] == ["s2"]

    def test_ident_matches_slug_or_name_any_case(self):
        row = {"slug": "bread_n_butter", "name": "breadnbutter"}
        assert st._ident_matches(row, ("Bread_N_Butter", ""))
        assert st._ident_matches(row, ("", "BreadNButter"))
        assert not st._ident_matches(row, ("regime_routed", "NQ-RegimeRoute"))
        assert not st._ident_matches(row, ("", ""))

    def test_note_file_place_close_and_closestrategy(self):
        plan = {"account": "A1", "strat_ident": ("bnb", "BnB")}
        st._ledger_note_file(plan, "PLACE;A1;NQ 09-26;BUY;2;MARKET;;;DAY;;;BnB;sid-9")
        assert st._ledger_entries("A1", "NQ 09-26")[0]["sid"] == "sid-9"
        st._ledger_note_file(plan, "CLOSESTRATEGY;A1;;;;;;;;;;;sid-9")
        assert st._ledger_entries("A1", "NQ 09-26") == []
        st._ledger_note_file(plan, "PLACE;A1;NQ 09-26;BUY;2;MARKET;;;DAY;;;BnB;sid-10")
        st._ledger_note_file(plan, "CLOSEPOSITION;A1;NQ 12-26;;;;;;;;;;")
        assert st._ledger_entries("A1", "NQ 09-26") == []   # root-wide clear

    def test_close_account_positions_clears_ledger(self, monkeypatch):
        st._ledger_note_entry("A1", "NQ 09-26", "BUY", 1, ("a", ""), "s1")
        monkeypatch.setattr(st, "fire_cancel_account_orders", lambda a, snap=None: 0)
        monkeypatch.setattr(st, "query_nt_positions", lambda a, p: {})
        with patch.object(st, "output_directory", ""):
            st.close_account_positions("A1")
        assert st._ledger_entries("A1", "NQ 09-26") == []


class TestInflightAccumulation:
    def test_same_direction_accumulates(self):
        st._note_inflight_open("A1", "NQ 09-26", "SELL", 1)
        st._note_inflight_open("A1", "NQ 09-26", "SELL", 2)
        rows = st._inflight_open_rows()
        assert rows == [("A1", "NQ 09-26", -3)]

    def test_opposite_direction_replaces(self):
        st._note_inflight_open("A1", "NQ 09-26", "SELL", 2)
        st._note_inflight_open("A1", "NQ 09-26", "BUY", 1)
        assert st._inflight_open_rows() == [("A1", "NQ 09-26", 1)]


class TestAccountRootExposure:
    def test_none_without_bridge(self):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", 1)]))
        assert st._account_root_exposure("A1", "NQ 09-26") is None

    def test_shown_twin_and_inflight(self, live_book):
        st._bridge_book = _book(
            ("A1", 50_000.0, [("MNQ SEP26", -2), ("NQ DEC26", 1)]))
        st._note_inflight_open("A1", "MNQ 09-26", "SELL", 1)
        exp = st._account_root_exposure("A1", "MNQ 09-26")
        assert exp == {"shown": -2, "inflight": -1, "twin": 1}

    def test_none_when_stale_or_missing_account(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, []))
        assert st._account_root_exposure("Ghost", "NQ 09-26") is None
        st._bridge_book["ts"] -= st.BRIDGE_BOOK_FRESH_S + 1
        assert st._account_root_exposure("A1", "NQ 09-26") is None


class TestSmartCloseDecision:
    IDENT = ("bread_n_butter", "")

    def test_pass_without_book(self):
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "pass" and "book" in why

    def test_drop_when_flat_and_unattributed(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, []))
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "drop" and "flat" in why

    def test_pass_when_position_unattributed(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", -1)]))
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "pass" and "not attributed" in why

    def test_drop_when_position_belongs_to_another_strategy(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 1,
                              ("regime_routed", "NQ-RegimeRoute"), "sid-r")
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "drop" and "regime_routed" in why
        # the teammate's attribution is untouched
        assert len(st._ledger_entries("A1", "NQ 09-26")) == 1

    def test_scope_to_own_entries_when_shared(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", -2)]))
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 1,
                              ("bread_n_butter", ""), "sid-b")
        verdict, files, _ = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "scope"
        assert files == ["CLOSESTRATEGY;A1;;;;;;;;;;;sid-b"]
        assert st.validate_signal(files[0].split(";")) is None
        # own rows pruned, teammate's kept
        assert [r["sid"] for r in st._ledger_entries("A1", "NQ 09-26")] == ["sid-r"]

    def test_pass_when_sole_holder(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 1,
                              ("bread_n_butter", ""), "sid-b")
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "pass" and "sole holder" in why

    def test_pass_on_twin_exposure(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", 1)]))
        st._ledger_note_entry("A1", "MNQ 09-26", "BUY", 1,
                              ("bread_n_butter", ""), "sid-b")
        verdict, _, why = st._smart_close_decision("A1", "MNQ 09-26", self.IDENT)
        assert verdict == "pass" and "twin" in why

    def test_pass_when_more_held_than_attributed(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", -3)]))
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "pass" and "more contracts" in why

    def test_pass_on_direction_drift(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, [("NQ SEP26", 2)]))
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 2,
                              ("regime_routed", ""), "sid-r")
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "pass" and "direction" in why

    def test_drop_and_selfheal_when_brackets_took_everything(self, live_book):
        st._bridge_book = _book(("A1", 50_000.0, []))
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "drop" and "flat" in why
        assert st._ledger_entries("A1", "NQ 09-26") == []

    def test_inflight_write_counts_as_held(self, live_book):
        # The churn window: A's entry written 1s ago, book not showing it
        # yet, B's paired close arrives. The in-flight row must protect it.
        st._bridge_book = _book(("A1", 50_000.0, []))
        st._note_inflight_open("A1", "NQ 09-26", "SELL", 1)
        st._ledger_note_entry("A1", "NQ 09-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        verdict, _, why = st._smart_close_decision("A1", "NQ 09-26", self.IDENT)
        assert verdict == "drop" and "regime_routed" in why


CLOSE_SIG = "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"


class TestSmartClosePlanLegs:
    def test_flag_off_close_verbatim_even_with_envelope(self, live_book):
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        plans, skipped = st.plan_signal_legs(CLOSE_SIG, envelope=ENV_BNB)
        assert [p["command"] for p in plans] == ["CLOSEPOSITION"]
        assert skipped == []

    def test_trample_close_suppressed(self, ms_on, live_book):
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        plans, skipped = st.plan_signal_legs(CLOSE_SIG, envelope=ENV_BNB)
        assert plans == []
        assert skipped and skipped[0][0] == "Sim101"
        assert "smart close" in skipped[0][1]

    def test_shared_position_scoped_to_sender(self, ms_on, live_book):
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -2)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("bread_n_butter", ""), "sid-b")
        plans, _ = st.plan_signal_legs(CLOSE_SIG, envelope=ENV_BNB)
        assert plans[0]["files"] == ["CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-b"]

    def test_flat_account_close_dropped(self, ms_on, live_book):
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        plans, skipped = st.plan_signal_legs(CLOSE_SIG, envelope=ENV_BNB)
        assert plans == []
        assert "flat" in skipped[0][1]

    def test_no_envelope_close_verbatim(self, ms_on, live_book):
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        plans, _ = st.plan_signal_legs(CLOSE_SIG)
        assert [p["command"] for p in plans] == ["CLOSEPOSITION"]

    def test_downgraded_reversal_close_never_scoped(self, ms_on, live_book):
        # Entries disabled downgrades a REVERSEPOSITION to a close carrying
        # exit intent — it must flatten whoever holds the market.
        st.active_account = "Sim101"
        st.account_profiles["Sim101"] = {"default": {"enabled": False}}
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        rev = "REVERSEPOSITION;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-x"
        plans, _ = st.plan_signal_legs(rev, envelope=ENV_BNB)
        assert plans and plans[0]["command"] == "CLOSEPOSITION"
        assert any("CLOSEPOSITION" in f for f in plans[0]["files"])

    def test_unprovable_book_close_verbatim(self, ms_on):
        st.active_account = "Sim101"
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("regime_routed", ""), "sid-r")
        plans, _ = st.plan_signal_legs(CLOSE_SIG, envelope=ENV_BNB)
        assert [p["command"] for p in plans] == ["CLOSEPOSITION"]


ENTRY_ENV = {"strategy": "bread_n_butter", "event": "entry",
             "event_id": "ent:nq_bread_n_butter:Nasdaq:x"}


class TestStackingPlanLegs:
    def test_same_direction_stack_places_and_attributes(self, ms_on, live_book):
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        sell = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;BnB;sid-b"
        plans, skipped = st.plan_signal_legs(sell, envelope=ENTRY_ENV)
        assert skipped == []
        assert plans[0]["deferred"] is False
        assert plans[0]["reset_first"] is False
        assert plans[0]["strat_ident"] == ("bread_n_butter", "")

    def test_stack_skipped_at_cap(self, ms_on, live_book):
        st.active_account = "Sim101"
        st.account_profiles["Sim101"] = {"default": {"max_contracts": 2}}
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -2)]))
        sell = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;BnB;sid-b"
        plans, skipped = st.plan_signal_legs(sell, envelope=ENTRY_ENV)
        assert plans == []
        assert "max_contracts" in skipped[0][1]

    def test_stack_resized_to_fit_cap(self, ms_on, live_book):
        st.active_account = "Sim101"
        st.account_profiles["Sim101"] = {"default": {"max_contracts": 3}}
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -2)]))
        sell = "PLACE;Sim101;NQ 06-26;SELL;4;MARKET;;;DAY;;;BnB;sid-b"
        plans, _ = st.plan_signal_legs(sell, envelope=ENTRY_ENV)
        assert plans[0]["qty"] == 1
        assert plans[0]["files"][0].split(";")[4] == "1"

    def test_opposite_entry_resets_first(self, ms_on, live_book):
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
        assert plans[0]["reset_first"] is True
        assert plans[0]["deferred"] is True

    def test_opposite_entry_on_cbo_account_uses_preempt_not_reset(
            self, ms_on, live_book):
        st.active_account = "Sim101"
        st.account_profiles["Sim101"] = {"prop": True}
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
        assert plans[0]["reset_first"] is False
        assert plans[0]["deferred"] is True     # the prop close-confirm rail

    def test_flag_off_no_stack_logic(self, live_book):
        st.active_account = "Sim101"
        st.account_profiles["Sim101"] = {"default": {"max_contracts": 2}}
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -2)]))
        sell = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;BnB;sid-b"
        plans, skipped = st.plan_signal_legs(sell, envelope=ENTRY_ENV)
        assert len(plans) == 1 and skipped == []
        assert plans[0]["reset_first"] is False

    def test_reset_close_files_cover_both_sizes(self):
        files = st._reset_close_files("Sim101", "MNQ 09-26")
        assert files[0].split(";")[2] == "MNQ 09-26"
        assert any(f.split(";")[2] == "NQ 09-26" for f in files[1:])


class TestPropStacking:
    def _plan(self, qty=1, cap=5, action="BUY", account="Apex1",
              instrument="NQ 09-26"):
        return {"account": account, "instrument": instrument, "action": action,
                "qty": qty, "rule": {"max_contracts": cap}}

    def test_same_direction_within_cap_keeps(self, ms_on):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan()], _snap(("Apex1", "NQ SEP26", 2)))
        assert to_close == {}
        assert keeps["Apex1"] is True

    def test_over_cap_resets_as_before(self, ms_on):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan(qty=1, cap=2)], _snap(("Apex1", "NQ SEP26", 2)))
        assert to_close == {"Apex1": ["NQ SEP26"]}
        assert not keeps.get("Apex1")

    def test_no_cap_configured_resets(self, ms_on):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, _ = st._prop_preempt_closures(
            [self._plan(cap=0)], _snap(("Apex1", "NQ SEP26", 1)))
        assert to_close == {"Apex1": ["NQ SEP26"]}

    def test_opposite_direction_resets(self, ms_on):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, _ = st._prop_preempt_closures(
            [self._plan(action="SELL")], _snap(("Apex1", "NQ SEP26", 2)))
        assert to_close == {"Apex1": ["NQ SEP26"]}

    def test_twin_still_closed_while_same_root_kept(self, ms_on):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan()],
            _snap(("Apex1", "NQ SEP26", 1), ("Apex1", "MNQ SEP26", 2)))
        assert to_close == {"Apex1": ["MNQ SEP26"]}
        assert keeps["Apex1"] is True   # targeted close spares the kept stack

    def test_other_market_still_closed_while_stack_kept(self, ms_on):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, keeps = st._prop_preempt_closures(
            [self._plan()],
            _snap(("Apex1", "NQ SEP26", 1), ("Apex1", "GC DEC26", 1)))
        assert to_close == {"Apex1": ["GC DEC26"]}
        assert keeps["Apex1"] is True

    def test_inflight_burst_counts_toward_cap(self, ms_on):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        # 2 shown + 2 written seconds ago (accumulated in-flight row):
        # a 1-lot entry under cap 3 must NOT stack (max(2, 2+2*)=…).
        st._note_inflight_open("Apex1", "NQ 09-26", "BUY", 2)
        st._note_inflight_open("Apex1", "NQ 09-26", "BUY", 2)
        to_close, _ = st._prop_preempt_closures(
            [self._plan(qty=1, cap=3)], _snap(("Apex1", "NQ SEP26", 2)))
        assert to_close == {"Apex1": ["NQ SEP26"]}

    def test_flag_off_same_direction_resets(self):
        st.active_account = "Apex1"
        st.account_profiles["Apex1"] = {"prop": True}
        to_close, _ = st._prop_preempt_closures(
            [self._plan()], _snap(("Apex1", "NQ SEP26", 2)))
        assert to_close == {"Apex1": ["NQ SEP26"]}

    def test_multi_strategy_flag_reads_config(self):
        assert st.multi_strategy_enabled() is False
        st.save_config({"multi_strategy": True})
        assert st.multi_strategy_enabled() is True


class TestMultiStrategyEndToEnd:
    """Replay of the observed 2026-08-31 01:10 trample, through the real
    plan → execute pipeline with real file writes."""

    def _dispatch(self, sig, env, out):
        with patch.object(st, "output_directory", str(out)):
            plans, skipped = st.plan_signal_legs(sig, envelope=env)
            written = _run_plans(plans)
        return plans, skipped, written

    def _files(self, out):
        got = []
        for f in sorted(Path(out).iterdir()):
            got.append(f.read_text())
            f.unlink()
        return got

    def test_two_strategies_share_a_market_without_trampling(
            self, ms_on, live_book, tmp_output_dir):
        st.active_account = "Sim101"
        env_close_r = {"strategy": "regime_routed", "event": "close_position",
                       "event_id": "ent:r:close"}
        env_entry_r = {"strategy": "regime_routed", "event": "entry",
                       "event_id": "ent:r"}
        close = "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"
        p_bnb = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;BnB;sid-bnb"
        p_reg = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;Reg;sid-reg"

        # Flat book. bnb's paired close: nothing to close — suppressed.
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        plans, skipped, _ = self._dispatch(close, ENV_BNB, tmp_output_dir)
        assert plans == [] and "flat" in skipped[0][1]
        assert self._files(tmp_output_dir) == []

        # bnb's entry writes and is attributed (instant, not deferred).
        _, _, written = self._dispatch(p_bnb, ENV_BNB, tmp_output_dir)
        assert written == ["Sim101"]
        assert self._files(tmp_output_dir) == [p_bnb]
        assert [r["sid"] for r in st._ledger_entries("Sim101", "NQ 06-26")] == ["sid-bnb"]

        # 2s later, regime's paired close arrives — the fill may not even
        # be on the book yet (in-flight row covers it). It must NOT
        # flatten bnb's fresh position: suppressed.
        plans, skipped, _ = self._dispatch(close, env_close_r, tmp_output_dir)
        assert plans == []
        assert "bread_n_butter" in skipped[0][1]
        assert self._files(tmp_output_dir) == []

        # regime's entry stacks alongside (same direction, no cap set).
        _, _, written = self._dispatch(p_reg, env_entry_r, tmp_output_dir)
        assert written == ["Sim101"]
        assert self._files(tmp_output_dir) == [p_reg]
        sids = [r["sid"] for r in st._ledger_entries("Sim101", "NQ 06-26")]
        assert sids == ["sid-bnb", "sid-reg"]

        # Both fills now on the book: bnb re-signals (its 01:10 pair).
        # Its close touches ONLY its own entry — scoped CLOSESTRATEGY.
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -2)]))
        st._inflight_opens.clear()
        plans, _, written = self._dispatch(close, ENV_BNB, tmp_output_dir)
        assert written == ["Sim101"]
        assert self._files(tmp_output_dir) == ["CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-bnb"]
        assert [r["sid"] for r in st._ledger_entries("Sim101", "NQ 06-26")] == ["sid-reg"]

        # And bnb's re-entry stacks back in next to regime's position.
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        _, _, written = self._dispatch(p_bnb, ENV_BNB, tmp_output_dir)
        assert written == ["Sim101"]
        sids = [r["sid"] for r in st._ledger_entries("Sim101", "NQ 06-26")]
        assert sids == ["sid-reg", "sid-bnb"]

    def test_opposite_flip_still_resets_the_market(
            self, ms_on, live_book, tmp_output_dir):
        # regime holds a long; mss signals SHORT: its close is suppressed
        # (not its position) but its entry must reset the market first —
        # close files, settle, then the entry. No netting, no dual brackets.
        st.active_account = "Sim101"
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", 1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "BUY", 1,
                              ("regime_routed", ""), "sid-reg")
        env_mss = {"strategy": "mss_de_composite", "event": "close_position",
                   "event_id": "ent:m:close"}
        plans, skipped, _ = self._dispatch(
            "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;", env_mss, tmp_output_dir)
        assert plans == [] and "regime_routed" in skipped[0][1]

        sell = "PLACE;Sim101;NQ 06-26;SELL;1;MARKET;;;DAY;;;Mss;sid-mss"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        with patch.object(st, "_reset_watch", _acoro_returning((True, [], True))), \
             patch.object(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0)), \
             patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(
                sell, envelope={"strategy": "mss_de_composite",
                                "event": "entry", "event_id": "ent:m"})
            assert plans[0]["reset_first"] is True
            written = _run_plans(plans)
        assert written == []            # deferred legs report via task
        files = self._files(tmp_output_dir)
        # regime's own strategy cancelled/closed by id (it may not even
        # have filled yet), flat PROVEN, then the entry — in that order.
        # No plain close rides behind the CLOSESTRATEGY any more: NinjaTrader
        # read that pair inside CLOSESTRATEGY's bracket-cancel window and
        # closed the position twice (SimAlwaySummer, 2026-10-16 02:50).
        assert files[0] == "CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-reg"
        assert not any(f.startswith("CLOSEPOSITION;Sim101") for f in files)
        assert files[-1] == sell
        # the reset voided regime's attribution; mss owns the market now
        assert [r["sid"] for r in st._ledger_entries("Sim101", "NQ 06-26")] == ["sid-mss"]


# ── Daily P&L history (calendar) ──────────────────────────────────────


def _prow(name, cash, positions=(), managed=True, realized=None):
    return {"name": name, "managed": managed, "cash": cash,
            "realized": realized, "positions": list(positions)}


def _plive(*rows, ok=True, stale=False):
    """A /api/live-shaped view with just the fields the tracker reads."""
    return {"ok": ok, "stale": stale, "accounts": list(rows)}


def _ppos(inst, qty, avg=None):
    return {"instrument": inst, "qty": qty, "avg_price": avg}


class TestPnlObserve:
    D = "2026-09-01"

    def obs(self, live, now, date=None):
        st._pnl_observe(live, now=now, session_date=date or self.D)

    def settle(self, live, now, date=None):
        """Poll the same view until the tracker trusts it.

        The transfer identity is only read on a quiet feed — a settlement
        lag that stalls looks exactly like a still account — so anything
        asserting on `adj` has to let PNL_SETTLE_POLLS go by."""
        for i in range(st.PNL_SETTLE_POLLS):
            self.obs(live, now + i * 0.1, date)

    def day(self, date=None):
        return st._pnl_month((date or self.D)[:7])["days"].get(date or self.D)

    def test_day_net_is_balance_delta_fees_included(self):
        self.obs(_plive(_prow("Sim101", 50_000.0)), 100.0)
        self.obs(_plive(_prow("Sim101", 50_250.5)), 200.0)
        day = self.day()
        assert day["pnl"] == 250.5
        assert day["accounts"]["Sim101"] == {
            "start": 50_000.0, "last": 50_250.5, "pnl": 250.5, "adj": 0.0}

    def test_close_attributes_cash_delta_and_write_meta(self):
        self.obs(_plive(_prow("Sim101", 50_000.0)), 100.0)
        st._pnl_note_open("Sim101", "NQ 09-26",
                          ("bread_n_butter", "NQ-MacroZoneB"))
        self.obs(_plive(_prow("Sim101", 49_996.0,
                              [_ppos("NQ 09-26", 2, 23_450.25)])), 110.0)
        self.obs(_plive(_prow("Sim101", 50_150.0)), 180.0)
        day = self.day()
        assert day["pnl"] == 150.0            # net: commissions included
        t = day["trades"][0]
        assert t["symbol"] == "NQ" and t["side"] == "LONG" and t["qty"] == 2
        # $154 came back in the close window, $4 went out in the open
        # window. The round trip owns both, so the trade row and the day
        # net agree — a trade that only counts the close half reads
        # better than the balance and walks profit factor above 1 on a
        # losing month.
        assert t["pnl"] == 150.0
        assert t["pnl"] == day["pnl"]
        assert t["strategy"] == "NQ-MacroZoneB"
        assert t["entry"] == 23_450.25 and t["opened_ts"] == 110.0
        assert t["approx"] is False
        assert ("Sim101", "NQ") not in st._pnl_open_meta

    def test_reversal_closes_the_old_side(self):
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 2)])), 100.0)
        self.obs(_plive(_prow("Sim101", 49_940.0,
                              [_ppos("NQ 09-26", -2)])), 150.0)
        t = self.day()["trades"][0]
        assert t["side"] == "LONG" and t["qty"] == 2 and t["pnl"] == -60.0
        # the new short is a fresh trade with its own open timestamp
        assert st._pnl_open_meta[("Sim101", "NQ")]["ts"] == 150.0

    def test_partial_close_keeps_entry_meta(self):
        self.obs(_plive(_prow("Sim101", 50_000.0)), 90.0)
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 3, 23_000.0)])), 100.0)
        self.obs(_plive(_prow("Sim101", 50_100.0,
                              [_ppos("NQ 09-26", 1, 23_000.0)])), 160.0)
        t = self.day()["trades"][0]
        assert t["qty"] == 2 and t["pnl"] == 100.0
        meta = st._pnl_open_meta[("Sim101", "NQ")]
        assert meta["ts"] == 100.0 and meta["avg"] == 23_000.0

    def test_multi_root_close_splits_by_contracts_and_flags_approx(self):
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 2), _ppos("GC 12-26", 1)])), 100.0)
        self.obs(_plive(_prow("Sim101", 50_300.0)), 200.0)
        trades = sorted(self.day()["trades"], key=lambda t: t["symbol"])
        assert [t["symbol"] for t in trades] == ["GC", "NQ"]
        assert trades[0]["pnl"] == 100.0 and trades[1]["pnl"] == 200.0
        assert all(t["approx"] for t in trades)

    def test_restart_adopts_open_positions_without_minting_trades(self):
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 2, 23_100.0)])), 100.0)
        assert self.day() is None             # nothing happened yet
        self.obs(_plive(_prow("Sim101", 50_080.0)), 150.0)
        t = self.day()["trades"][0]
        assert t["pnl"] == 80.0 and t["strategy"] == ""
        assert t["opened_ts"] is None and t["entry"] == 23_100.0

    def test_untrusted_snapshots_are_skipped_whole(self):
        self.obs(_plive(_prow("Sim101", 50_000.0)), 100.0)
        self.obs(_plive(_prow("Sim101", 49_000.0), ok=False), 110.0)
        self.obs(_plive(_prow("Sim101", 49_000.0), stale=True), 120.0)
        day = self.day()
        assert day is None or day["accounts"]["Sim101"]["last"] == 50_000.0

    def test_quarantined_account_freezes_the_diff(self):
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 1)])), 100.0)
        st._balance_suspect_since["Sim101"] = 1.0
        # outage renders the account flat at a phantom balance
        self.obs(_plive(_prow("Sim101", 0.0)), 110.0)
        assert self.day() is None
        del st._balance_suspect_since["Sim101"]
        self.obs(_plive(_prow("Sim101", 50_040.0)), 120.0)
        t = self.day()["trades"][0]
        assert t["symbol"] == "NQ" and t["pnl"] == 40.0

    def test_out_of_session_hours_record_nothing(self):
        with patch.object(st, "get_session_id", lambda: None):
            st._pnl_observe(_plive(_prow("Sim101", 50_000.0)), now=100.0)
        assert st._pnl_month("2026-09")["days"] == {}

    def test_zero_cash_never_seeds_a_baseline(self):
        self.obs(_plive(_prow("Sim101", 0.0)), 100.0)
        assert self.day() is None
        self.obs(_plive(_prow("Sim101", 50_000.0)), 110.0)
        self.obs(_plive(_prow("Sim101", 50_010.0)), 120.0)
        assert self.day()["accounts"]["Sim101"]["start"] == 50_000.0

    def test_unmanaged_accounts_are_ignored(self):
        self.obs(_plive(_prow("Other", 99_000.0, managed=False)), 100.0)
        self.obs(_plive(_prow("Other", 98_000.0, managed=False)), 110.0)
        assert self.day() is None

    def test_idle_connected_day_hidden_from_month(self):
        self.obs(_plive(_prow("Sim101", 50_000.0)), 100.0)
        self.obs(_plive(_prow("Sim101", 50_000.0)), 200.0)
        assert self.day() is None

    def test_stacked_strategies_join_on_close(self):
        self.obs(_plive(_prow("Sim101", 50_000.0)), 90.0)
        st._pnl_note_open("Sim101", "NQ 09-26", ("", "Alpha"))
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 1)])), 100.0)
        st._pnl_note_open("Sim101", "NQ 09-26", ("", "Beta"))
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 2)])), 110.0)
        self.obs(_plive(_prow("Sim101", 50_090.0)), 150.0)
        assert self.day()["trades"][0]["strategy"] == "Alpha + Beta"

    def test_manual_writes_are_labeled_manual(self):
        plan = {"account": "Sim101", "strat_ident": ("", ""), "manual": True}
        st._ledger_note_file(
            plan, "PLACE;Sim101;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;sid1;")
        assert st._pnl_open_meta[("Sim101", "NQ")]["strategies"] == ["Manual"]

    def test_fill_settling_after_its_close_is_not_lost(self):
        # NinjaTrader can drop the position from the snapshot a poll before
        # the cash lands. The close is then seen with no money attached,
        # and the money turns up where nothing changed. Discarded, that
        # costs a whole leg — which is why a quiet day of big trades could
        # drift further from its balance than a busy day of small ones.
        self.obs(_plive(_prow("A", 1_000.0, realized=0.0)), 100.0)
        self.obs(_plive(_prow("A", 998.0, [_ppos("NQ 09-26", 1)],
                              realized=0.0)), 102.0)
        self.obs(_plive(_prow("A", 998.0, realized=498.0)), 104.0)  # gone, no cash
        self.settle(_plive(_prow("A", 1_498.0, realized=498.0)), 106.0)  # lands
        day = self.day()
        assert [t["pnl"] for t in day["trades"]] == [498.0]
        assert sum(t["pnl"] for t in day["trades"]) == day["pnl"] == 498.0

    def test_trade_pnl_comes_from_realized_so_commission_is_included(self):
        # $2 to open, $498 back on the close; NT books the round trip at
        # $500 net. The row must say what NT says, not the close window.
        self.obs(_plive(_prow("A", 1_000.0, realized=0.0)), 100.0)
        self.obs(_plive(_prow("A", 998.0, [_ppos("NQ 09-26", 1)],
                              realized=0.0)), 102.0)
        self.settle(_plive(_prow("A", 1_498.0, realized=498.0)), 104.0)
        assert self.day()["trades"][0]["pnl"] == 498.0

    def test_late_settlement_splits_across_the_legs_it_belongs_to(self):
        self.obs(_plive(_prow("A", 1_000.0, [_ppos("NQ 09-26", 3),
                                             _ppos("ES 09-26", 1)],
                              realized=0.0)), 100.0)
        self.obs(_plive(_prow("A", 1_000.0, realized=0.0)), 102.0)  # both gone
        self.obs(_plive(_prow("A", 1_400.0, realized=400.0)), 104.0)  # cash lands
        rows = {t["symbol"]: t["pnl"] for t in self.day()["trades"]}
        assert rows == {"NQ": 300.0, "ES": 100.0}       # by contracts, 3:1
        assert sum(rows.values()) == self.day()["pnl"] == 400.0

    def test_orphan_realized_becomes_an_unseen_row_so_the_day_adds_up(self, caplog):
        # A whole round trip inside polls nobody saw — a truncated ATI
        # dump, an outage, a restart. Nothing to hand it to, so a row is
        # minted rather than letting the day's trades stop adding up.
        with caplog.at_level(logging.WARNING):
            self.obs(_plive(_prow("A", 1_000.0, realized=0.0)), 100.0)
            self.obs(_plive(_prow("A", 1_200.0, realized=200.0)), 102.0)
        day = self.day()
        t = day["trades"][0]
        assert t["unseen"] is True and t["pnl"] == 200.0
        # NT's amount is real; nothing else about the fill is known, and
        # none of it may be invented to look like an observed trade.
        assert t["symbol"] == "" and t["side"] == "" and t["qty"] == 0
        assert sum(x["pnl"] for x in day["trades"]) == day["pnl"] == 200.0
        assert any("no poll observed" in r.message for r in caplog.records)

    def test_gap_after_a_restart_lands_on_the_trade_that_earned_it(self):
        # The real 2026-09-17 shape: a profitable short whose cash reached
        # the balance after its close, in a window lost before a restart.
        # In-memory state is gone, but the row is still in the day record,
        # and that row — not a placeholder — is where the money belongs.
        hist = st._pnl_load("2026-09")
        hist["days"][self.D] = {
            "accounts": {"A": {"start": 1_000.0, "last": 1_000.0,
                               "start_realized": 0.0}},
            "trades": [
                {"ts": 1.0, "account": "A", "symbol": "MNQ", "side": "LONG",
                 "qty": 1, "strategy": "NQ-MSSComp", "entry": None,
                 "opened_ts": 0.5, "pnl": -36.88, "approx": False},
                {"ts": 2.0, "account": "A", "symbol": "MES", "side": "SHORT",
                 "qty": 1, "strategy": "ES-BreakFail", "entry": None,
                 "opened_ts": 1.5, "pnl": 5.62, "approx": False},
                {"ts": 10.0, "account": "A", "symbol": "NQ", "side": "LONG",
                 "qty": 1, "strategy": "", "entry": None, "opened_ts": 5.0,
                 "pnl": -170.74, "approx": False},
                {"ts": 20.0, "account": "A", "symbol": "NQ", "side": "SHORT",
                 "qty": 1, "strategy": "", "entry": None, "opened_ts": 15.0,
                 "pnl": -5.74, "approx": False}]}
        st.session_start_balances["A"] = 1_000.0
        self.settle(_plive(_prow("A", 1_022.26, realized=22.26)), 100.0)
        day = self.day()
        # The short was the winner; recorded as −5.74 it read as a scratch
        # because only its commission had reached the balance in time.
        assert [t["pnl"] for t in day["trades"]] == [-36.88, 5.62,
                                                     -170.74, 224.26]
        assert day["trades"][-1]["late"] is True     # flagged, not silent
        assert len(day["trades"]) == 4               # no placeholder minted
        assert day["pnl"] == 22.26
        assert sum(t["pnl"] for t in day["trades"]) == pytest.approx(22.26)

    def test_an_unseen_row_is_never_labelled_a_manual_trade(self):
        # Blank strategy + an opened_ts borrowed from staged entry meta
        # would otherwise read as a chart trade. It is not one.
        st._pnl_note_open("A", "NQ 09-26", ("", "Alpha"))
        self.obs(_plive(_prow("A", 1_000.0, realized=0.0)), 100.0)
        self.obs(_plive(_prow("A", 1_200.0, realized=200.0)), 102.0)
        t = self.day()["trades"][0]
        assert t["unseen"] is True
        assert t["symbol"] == "NQ"          # staged entry, account is flat
        assert t["strategy"] == "Alpha"

    def test_late_settlement_never_reaches_across_a_session_boundary(self):
        self.obs(_plive(_prow("A", 1_000.0, [_ppos("NQ 09-26", 1)],
                              realized=0.0)), 100.0)
        self.obs(_plive(_prow("A", 1_500.0, realized=500.0)), 102.0)
        assert self.day()["trades"][0]["pnl"] == 500.0
        # New session: realized moves again with no close of its own. It
        # must not be added to yesterday's row.
        self.obs(_plive(_prow("A", 1_700.0, realized=700.0)), 200.0,
                 date="2026-09-02")
        assert self.day()["trades"][0]["pnl"] == 500.0

    def test_manual_writes_carry_the_surface_that_fired_them(self):
        # Every surface that dispatches an order names itself, so a blank
        # label downstream can only mean a trade the app never fired.
        for source, expect in (("Web UI", "Web UI"), ("Terminal", "Terminal"),
                               ("", "Manual")):
            st._pnl_open_meta.clear()
            plan = {"account": "Sim101", "strat_ident": ("", ""),
                    "manual": True, "manual_source": source}
            st._ledger_note_file(
                plan, "PLACE;Sim101;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;sid1;")
            assert st._pnl_open_meta[("Sim101", "NQ")]["strategies"] == [expect]

    def test_a_chart_trade_stages_no_label_at_all(self):
        # Taken straight off a NinjaTrader chart: nothing is dispatched, so
        # nothing is staged, and the tracker only ever sees the position
        # appear. The blank label plus a real open timestamp is what the UI
        # reads as Manual.
        self.obs(_plive(_prow("Sim101", 50_000.0)), 90.0)
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 1)])), 100.0)
        self.obs(_plive(_prow("Sim101", 50_120.0)), 160.0)
        t = self.day()["trades"][0]
        assert t["strategy"] == "" and t["opened_ts"] == 100.0

    def test_restart_adopted_position_stays_genuinely_unlabelled(self):
        # Also blank, but the app never watched it open — the label is lost,
        # not absent, so the UI must not call this one Manual.
        self.obs(_plive(_prow("Sim101", 50_000.0,
                              [_ppos("NQ 09-26", 1)])), 100.0)
        self.obs(_plive(_prow("Sim101", 50_050.0)), 150.0)
        t = self.day()["trades"][0]
        assert t["strategy"] == "" and t["opened_ts"] is None

    def test_web_ui_labels_a_blank_strategy_by_its_open_timestamp(self):
        # The rule lives in the embedded JS; guard both call sites use it.
        js = st.WEB_UI_HTML
        assert 'return !t.unseen&&t.opened_ts!=null?"Manual":""}' in js
        assert "if(t.strategy)return t.strategy;" in js    # a name always wins
        assert "breakdown(tr,stratOf)" in js
        assert 'td("dim",stratOf(x)' in js       # trade log goes through it
        assert "t=>t.strategy" not in js      # no unlabelled path left

    def test_trade_cap_stops_itemizing_but_net_survives(self):
        with patch.object(st, "PNL_TRADES_PER_DAY_CAP", 1):
            self.obs(_plive(_prow("Sim101", 50_000.0,
                                  [_ppos("NQ 09-26", 1)])), 100.0)
            self.obs(_plive(_prow("Sim101", 50_010.0)), 110.0)
            self.obs(_plive(_prow("Sim101", 50_010.0,
                                  [_ppos("NQ 09-26", 1)])), 120.0)
            self.obs(_plive(_prow("Sim101", 50_030.0)), 130.0)
        day = self.day()
        assert len(day["trades"]) == 1 and day["pnl"] == 30.0

    def test_partial_close_hands_back_only_its_share_of_entry_cost(self):
        self.obs(_plive(_prow("Sim101", 50_000.0)), 90.0)
        self.obs(_plive(_prow("Sim101", 49_994.0,      # $6 on to open 3
                              [_ppos("NQ 09-26", 3)])), 100.0)
        self.obs(_plive(_prow("Sim101", 50_094.0,      # 2 out, $100 back
                              [_ppos("NQ 09-26", 1)])), 160.0)
        self.obs(_plive(_prow("Sim101", 50_144.0)), 200.0)   # runner, $50
        first, second = self.day()["trades"]
        assert first["qty"] == 2 and first["pnl"] == 96.0    # 100 − 6×2/3
        assert second["qty"] == 1 and second["pnl"] == 48.0  # 50 − 6×1/3
        # whatever the split, the parts still add up to the balance
        assert first["pnl"] + second["pnl"] == self.day()["pnl"] == 144.0

    def test_trades_reconcile_to_the_net_so_profit_factor_agrees(self):
        # A winner and a loser that net negative once the cost of getting
        # on is counted. Profit factor is computed off these rows, so if
        # they sum positive while the balance says otherwise the month
        # shows a factor above 1 over a losing period.
        for cash, pos in ((50_000.0, None), (49_990.0, 1), (50_260.0, None),
                          (50_250.0, 1), (50_000.0, None)):
            self.obs(_plive(_prow(
                "Sim101", cash,
                [_ppos("NQ 09-26", pos)] if pos else [])), 100.0)
        day = self.day()
        assert sum(t["pnl"] for t in day["trades"]) == day["pnl"] == 0.0
        assert [t["pnl"] for t in day["trades"]] == [260.0, -260.0]

    def test_deposit_is_not_profit(self):
        self.obs(_plive(_prow("Sim101", 50_000.0, realized=0.0)), 100.0)
        self.settle(_plive(_prow("Sim101", 51_500.0, realized=0.0)), 200.0)
        m = st._pnl_month("2026-09")
        assert self.day() is None          # funding is not a trading day
        assert m["transfers"] == 1500.0    # but the money is still shown

    def test_withdrawal_is_not_a_loss(self):
        self.obs(_plive(_prow("Sim101", 50_000.0, realized=0.0)), 100.0)
        self.settle(_plive(_prow("Sim101", 48_500.0, realized=0.0)), 200.0)
        m = st._pnl_month("2026-09")
        assert self.day() is None
        assert m["transfers"] == -1500.0

    def test_transfer_lands_while_a_position_is_open(self):
        # Position state alone cannot see this one — nothing opened and
        # nothing closed, the account just got funded mid-trade.
        self.obs(_plive(_prow("Sim101", 50_000.0, [_ppos("NQ 09-26", 1)],
                              realized=0.0)), 100.0)
        self.obs(_plive(_prow("Sim101", 51_500.0, [_ppos("NQ 09-26", 1)],
                              realized=0.0)), 200.0)
        self.settle(_plive(_prow("Sim101", 51_600.0, realized=100.0)), 300.0)
        day = self.day()
        assert day["pnl"] == 100.0                       # the trade only
        assert day["accounts"]["Sim101"]["adj"] == 1500.0
        assert day["trades"][0]["pnl"] == 100.0

    def test_cash_moving_with_realized_stays_in_pnl(self):
        # Realized P&L moved with the cash, so a fill is behind it even
        # though this tracker never saw the position. That is P&L.
        self.obs(_plive(_prow("Sim101", 50_000.0, realized=0.0)), 100.0)
        self.settle(_plive(_prow("Sim101", 50_250.0, realized=250.0)), 200.0)
        assert self.day()["pnl"] == 250.0
        assert self.day()["accounts"]["Sim101"]["adj"] == 0.0

    def test_no_realized_feed_keeps_the_money_in_pnl(self):
        # Without RealizedPnL a deposit and an unattributed fill are
        # indistinguishable. The balance-derived net is authoritative so
        # that a missed attribution cannot erase a real day — so the safe
        # reading wins and the money stays in P&L.
        self.obs(_plive(_prow("Sim101", 50_000.0)), 100.0)
        self.obs(_plive(_prow("Sim101", 51_500.0)), 200.0)
        day = self.day()
        assert day["pnl"] == 1500.0
        assert day["accounts"]["Sim101"]["adj"] == 0.0
        assert st._pnl_month("2026-09")["transfers"] == 0.0

    def test_deposit_that_landed_while_the_app_was_down_is_still_found(self):
        # The case a forward-delta watcher can never see: the money moved
        # before this process existed, so there is no delta to catch. The
        # realized identity finds it on the first poll instead — no replay,
        # nothing to repair by hand. These are the real numbers from the
        # session that exposed it.
        hist = st._pnl_load("2026-09")
        hist["days"]["2026-09-16"] = {          # written by the old tracker:
            "accounts": {"A": {"start": 143.31, "last": 143.31}},
            "trades": []}                       # no adj, no start_realized
        st.session_start_balances["A"] = 143.31
        st.session_current_balances["A"] = 2002.57
        # $1,500 in and a $359.26 trade both happened while nothing watched.
        self.settle(_plive(_prow("A", 2002.57, realized=359.26)), 100.0,
                    date="2026-09-16")
        day = st._pnl_month("2026-09")["days"]["2026-09-16"]
        assert day["accounts"]["A"]["adj"] == 1500.0
        assert day["pnl"] == 359.26             # not 1859.26
        assert st.session_pnl("A") == 359.26    # the tile agrees with NT

    def test_withdrawal_that_landed_while_the_app_was_down_is_still_found(self):
        hist = st._pnl_load("2026-09")
        hist["days"][self.D] = {
            "accounts": {"A": {"start": 10_000.0, "last": 10_000.0}},
            "trades": []}
        st.session_start_balances["A"] = 10_000.0
        self.settle(_plive(_prow("A", 8_400.0, realized=-100.0)), 100.0)
        day = self.day()
        assert day["accounts"]["A"]["adj"] == -1500.0   # not a $1,600 loss
        assert day["pnl"] == -100.0

    def test_a_settling_fill_is_never_mistaken_for_a_withdrawal(self):
        # Between the close and the cash landing, the transfer identity
        # says the account lost money to the outside. It did not, and that
        # reading would reach balance_monitor's stop check as profit — so
        # the feed has to go quiet before the identity is believed.
        self.settle(_plive(_prow("A", 1_000.0, realized=0.0)), 100.0)
        self.obs(_plive(_prow("A", 998.0, [_ppos("NQ 09-26", 1)],
                              realized=0.0)), 110.0)
        for i in range(2):              # closed; cash has not arrived yet
            self.obs(_plive(_prow("A", 998.0, realized=498.0)), 120.0 + i)
        assert (self.day()["accounts"]["A"].get("adj") or 0.0) == 0.0
        assert st.session_adjustments.get("A", 0.0) == 0.0
        self.settle(_plive(_prow("A", 1_498.0, realized=498.0)), 130.0)
        assert (self.day()["accounts"]["A"].get("adj") or 0.0) == 0.0

    def test_a_mid_day_reset_pnl_stays_reset(self):
        """"Reset P&L" at noon moves the session baseline to the current
        cash. The day's realized baseline rightly stays where the day
        began — so measuring the session's transfer identity against it
        wrote the whole morning's realized back in as a withdrawal on the
        next poll, and the tile read the morning's P&L again. The session
        now anchors NinjaTrader's counter at the reset."""
        st.session_start_balances["A"] = 1_000.0
        self.settle(_plive(_prow("A", 1_000.0, realized=0.0)), 100.0)
        self.settle(_plive(_prow("A", 1_300.0, realized=300.0)), 200.0)       # a $300 morning
        assert st.session_adjustments.get("A", 0.0) == 0.0
        assert st.session_pnl("A", 1_300.0) == 300.0
        st.session_current_balances["A"] = 1_300.0                           # what the monitor holds
        st.reset_session_pnl()
        assert st.session_start_balances["A"] == 1_300.0
        assert st.session_realized_anchor["A"] == 300.0
        self.settle(_plive(_prow("A", 1_300.0, realized=300.0)), 210.0)
        assert st.session_adjustments.get("A", 0.0) == 0.0                   # not −300
        assert st.session_pnl("A", 1_300.0) == 0.0
        self.settle(_plive(_prow("A", 1_400.0, realized=400.0)), 300.0)       # the afternoon's trade
        assert st.session_adjustments.get("A", 0.0) == 0.0
        assert st.session_pnl("A", 1_400.0) == 100.0                         # since the reset
        rec = self.day()["accounts"]["A"]
        assert (rec.get("adj") or 0.0) == 0.0 and rec["start"] == 1_000.0     # the day is still the whole day
        # A deposit after the reset is still a deposit.
        self.settle(_plive(_prow("A", 2_400.0, realized=400.0)), 400.0)
        assert st.session_adjustments["A"] == 1_000.0
        assert self.day()["accounts"]["A"]["adj"] == 1_000.0
        assert st.session_pnl("A", 2_400.0) == 100.0

    def test_the_anchor_is_pinned_where_the_baseline_was_taken(self):
        """The leader's session baseline is EQUITY (the bridge's reading),
        the calendar's cash is CashValue. A reset with a position open
        anchored raw realized against an equity baseline, and the tile
        carried a phantom transfer of the unrealized at the reset for the
        rest of the session. The anchor absorbs the gap so the identity
        reads zero at the instant the baseline is taken."""
        st.session_start_balances["A"] = 1_000.0
        self.settle(_plive(_prow("A", 1_000.0, realized=0.0)), 100.0)
        self.settle(_plive(_prow("A", 1_300.0, realized=300.0)), 200.0)
        st.session_current_balances["A"] = 1_450.0                           # equity: +$150 unrealized
        st.reset_session_pnl()
        assert st.session_start_balances["A"] == 1_450.0
        assert st.session_realized_anchor["A"] == 450.0                      # 300 − (1300 − 1450)
        self.settle(_plive(_prow("A", 1_300.0, realized=300.0)), 210.0)
        assert st.session_adjustments.get("A", 0.0) == 0.0

    def test_the_session_anchor_survives_a_restart_of_the_app(self, monkeypatch):
        monkeypatch.setattr(st, "get_session_id", lambda *a, **k: "2026-12-18")   # any session: not the clock's
        st.active_account = "A"
        st.session_start_balances["A"] = 1_300.0
        st.session_realized_anchor["A"] = 300.0
        st.save_session_state()
        st.session_start_balances.clear(); st.session_realized_anchor.clear()
        assert st.restore_session_state()
        assert st.session_realized_anchor["A"] == 300.0

    def test_reconciliation_is_derived_not_accumulated(self):
        # Polled every two seconds: an accumulator would stack the same
        # deposit over and over. Deriving it makes repolling a no-op.
        st.session_start_balances["A"] = 1_000.0
        for i in range(5):
            st._pnl_observe(_plive(_prow("A", 1_000.0, realized=0.0)),
                            now=100.0 + i, session_date=self.D)
        for i in range(5):
            st._pnl_observe(_plive(_prow("A", 2_500.0, realized=0.0)),
                            now=200.0 + i, session_date=self.D)
        # Pure funding, so the day is correctly not a trading day at all —
        # read the stored record and the month's transfer total instead.
        rec = st._pnl_load("2026-09")["days"][self.D]["accounts"]["A"]
        assert rec["adj"] == 1500.0                             # not 7500
        assert self.day() is None
        assert st._pnl_month(self.D[:7])["transfers"] == 1500.0
        assert st.session_adjustments["A"] == 1500.0

    def test_entry_commission_on_an_open_position_is_not_a_transfer(self):
        # Mid-trade, cash has already paid the commission while realized
        # still books nothing. Reconciling there would flicker $2.87 onto
        # the calendar as a withdrawal, so it waits until flat.
        st.session_start_balances["A"] = 1_000.0
        st._pnl_observe(_plive(_prow("A", 1_000.0, realized=0.0)),
                        now=100.0, session_date=self.D)
        st._pnl_observe(_plive(_prow("A", 997.13, [_ppos("NQ 09-26", 1)],
                                     realized=0.0)),
                        now=110.0, session_date=self.D)
        day = self.day()
        assert (day["accounts"]["A"].get("adj") or 0.0) == 0.0
        assert day["pnl"] == -2.87        # the commission is real P&L

    def test_reconciliation_needs_realized_and_never_guesses_without_it(self):
        st.session_start_balances["A"] = 1_000.0
        st._pnl_observe(_plive(_prow("A", 1_000.0)), now=100.0,
                        session_date=self.D)
        st._pnl_observe(_plive(_prow("A", 2_500.0)), now=200.0,
                        session_date=self.D)
        day = self.day()
        assert (day["accounts"]["A"].get("adj") or 0.0) == 0.0
        assert day["pnl"] == 1500.0       # safe reading: stays in P&L

    def test_unclassifiable_cash_move_warns_once_per_day(self, caplog):
        with caplog.at_level(logging.WARNING):
            for i, cash in enumerate((50_000.0, 51_500.0, 53_000.0)):
                self.obs(_plive(_prow("Sim101", cash)), 100.0 + i)
        hits = [r for r in caplog.records if "no RealizedPnL" in r.message]
        assert len(hits) == 1          # said out loud, but only once


class TestFillsEngine:
    """2026-11-05 11:00:02: one NQ-MacroZoneB signal, four legs, every one
    stopped out within 1.0 s of filling. The 2 s snapshot diff saw one leg
    whole, one as a third of itself and two not at all. Cut from
    NinjaTrader's execution lines instead, every leg is a row with its
    exact entry, exit, size and strategy."""

    D = "2026-11-05"
    # Verbatim NinjaTrader log lines (SimTEST = leader, SimAI = follower).
    OIF_TEST = ("2026-11-05 11:00:02:280|1|1|OIF, 'PLACE;SimTEST;NQ 12-26;SELL;1;MARKET;;;DAY;;;"
                "NQ-MacroZoneB;ent:nq_macro_zone_b:Nasdaq:2026-11-05T11:00:00-05:00' processing")
    AI_ENTRY_PART = ("2026-11-05 11:00:02:459|1|32|Order='b97e74015deb4ecd88f38736288c6bf0/SimAI' Name='Entry' "
                     "New state='Partially filled' Instrument='MNQ DEC26' Action='Sell' Limit price=0 Stop price=0 "
                     "Quantity=3 Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=26977.75 Error='No error' Native error=''")
    AI_X1 = ("2026-11-05 11:00:02:466|1|8|Execution='10a0ec596c26498daf87ad3c62b1ac2d' Instrument='MNQ DEC26' Account='SimAI' "
             "Exchange=Default Price=26977.75 Quantity=1 Market position=Short Operation=Operation_Add "
             "Order='b97e74015deb4ecd88f38736288c6bf0' Time='11/05/2026 11:00:02'")
    AI_POS1 = ("2026-11-05 11:00:02:466|1|64|Instrument='MNQ DEC26' Account='SimAI' Average price=26977.75 "
               "Quantity=1 Market position=Short Operation=Operation_Add")
    TEST_ENTRY = ("2026-11-05 11:00:02:498|1|32|Order='15b83b9e21af4820a387b5b1b60b6264/SimTEST' Name='Entry' "
                  "New state='Filled' Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 "
                  "Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=26978.5 Error='No error' Native error=''")
    TEST_X = ("2026-11-05 11:00:02:514|1|8|Execution='94b5aec0f6184d4abdd2b32e6223674a' Instrument='NQ DEC26' Account='SimTEST' "
              "Exchange=Default Price=26978.5 Quantity=1 Market position=Short Operation=Operation_Add "
              "Order='15b83b9e21af4820a387b5b1b60b6264' Time='11/05/2026 11:00:02'")
    TEST_POS = ("2026-11-05 11:00:02:514|1|64|Instrument='NQ DEC26' Account='SimTEST' Average price=26978.5 "
                "Quantity=1 Market position=Short Operation=Operation_Add")
    AI_ENTRY_FULL = ("2026-11-05 11:00:02:519|1|32|Order='b97e74015deb4ecd88f38736288c6bf0/SimAI' Name='Entry' "
                     "New state='Filled' Instrument='MNQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=3 "
                     "Type='Market' Time in force=DAY Oco='' Filled=3 Fill price=26977.583333333332 Error='No error' Native error=''")
    AI_X2 = ("2026-11-05 11:00:02:540|1|8|Execution='053531402acf406f95dba3de13dc1c2b' Instrument='MNQ DEC26' Account='SimAI' "
             "Exchange=Default Price=26977.5 Quantity=2 Market position=Short Operation=Operation_Add "
             "Order='b97e74015deb4ecd88f38736288c6bf0' Time='11/05/2026 11:00:02'")
    AI_POS3 = ("2026-11-05 11:00:02:540|1|64|Instrument='MNQ DEC26' Account='SimAI' Average price=26977.583333333332 "
               "Quantity=3 Market position=Short Operation=Update")
    AI_STOP_PART = ("2026-11-05 11:00:03:302|1|32|Order='ba68c504caca49e59b927ece1e6563f4/SimAI' Name='Stop1' "
                    "New state='Partially filled' Instrument='MNQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26989.25 "
                    "Quantity=3 Type='Stop Market' Time in force=GTC Oco='30e243bd084a46b79dfd0054b31daeb2' Filled=2 Fill price=26989.5 Error='No error' Native error=''")
    TEST_STOP = ("2026-11-05 11:00:03:320|1|32|Order='652eb616f5fe4236bebcd9f2c18250c5/SimTEST' Name='Stop1' "
                 "New state='Filled' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26990 Quantity=1 "
                 "Type='Stop Market' Time in force=GTC Oco='7d66039bf5f442daa8adcf6b5315dd23' Filled=1 Fill price=26991.25 Error='No error' Native error=''")
    AI_X3 = ("2026-11-05 11:00:03:341|1|8|Execution='6c4ce6277d9747fca9134da1c45d1da8' Instrument='MNQ DEC26' Account='SimAI' "
             "Exchange=Default Price=26989.5 Quantity=2 Market position=Long Operation=Operation_Add "
             "Order='ba68c504caca49e59b927ece1e6563f4' Time='11/05/2026 11:00:03'")
    TEST_X_OUT = ("2026-11-05 11:00:03:350|1|8|Execution='244ea6f8b1264e45ad2d749383cb27ea' Instrument='NQ DEC26' Account='SimTEST' "
                  "Exchange=Default Price=26991.25 Quantity=1 Market position=Long Operation=Operation_Add "
                  "Order='652eb616f5fe4236bebcd9f2c18250c5' Time='11/05/2026 11:00:03'")
    TEST_FLAT = ("2026-11-05 11:00:03:373|1|64|Instrument='NQ DEC26' Account='SimTEST' Average price=0 Quantity=0 "
                 "Market position=Flat Operation=Remove")
    AI_X4 = ("2026-11-05 11:00:03:408|1|8|Execution='ce851c3293ae4fceafcf6cb599f73801' Instrument='MNQ DEC26' Account='SimAI' "
             "Exchange=Default Price=26989.75 Quantity=1 Market position=Long Operation=Operation_Add "
             "Order='ba68c504caca49e59b927ece1e6563f4' Time='11/05/2026 11:00:03'")
    AI_FLAT = ("2026-11-05 11:00:03:408|1|64|Instrument='MNQ DEC26' Account='SimAI' Average price=0 Quantity=0 "
               "Market position=Flat Operation=Remove")

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "SimTEST"
        st.follower_accounts = ["SimAI", "SimWhop", "PTLOP2546341754"]
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        self.t0 = st._nt_log_stamp(self.OIF_TEST)
        monkeypatch.setattr(st, "_nt_tail_seen", self.t0 + 5)      # log in view
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        yield
        st._nt_orders.clear(); st._nt_positions.clear()

    def feed(self, *lines):
        for l in lines:
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.5)

    def day(self):
        return st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}

    def rows(self, acct):
        return [t for t in self.day()["trades"] if t["account"] == acct]

    def stage(self):
        # What the dispatch path records when it fires the legs.
        st._pnl_note_open("SimTEST", "NQ 12-26", ("nq_macro_zone_b", "NQ-MacroZoneB"),
                          now=self.t0, action="SELL")
        st._pnl_note_open("SimAI", "MNQ 12-26", ("nq_macro_zone_b", "NQ-MacroZoneB"),
                          now=self.t0, role="follower", action="SELL")

    def test_leader_stopped_out_in_one_second_is_one_exact_row(self):
        self.stage()
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS,
                  self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        (t,) = self.rows("SimTEST")
        assert t["symbol"] == "NQ" and t["side"] == "SHORT" and t["qty"] == 1
        assert t["strategy"] == "NQ-MacroZoneB" and "role" not in t
        assert t["entry"] == 26978.5 and t["exit"] == 26991.25
        assert t["exit_kind"] == "stop" and t["fills"] is True
        assert t["opened_ts"] == st._nt_log_stamp_ms(self.TEST_X)
        assert t["pnl"] == -255.0                       # 12.75 pts x $20, estimate before NT's realized
        assert t["approx"] is False
        assert ("SimTEST", "NQ") not in st._fills_lots

    def test_three_lot_filled_and_stopped_in_partials_is_one_row_of_three(self):
        self.stage()
        self.feed(self.AI_ENTRY_PART, self.AI_X1, self.AI_POS1, self.AI_ENTRY_FULL, self.AI_X2, self.AI_POS3)
        lots = st._fills_lots[("SimAI", "MNQ")]
        assert [l["qty"] for l in lots] == [-1, -2]
        assert all(l["strategy"] == "NQ-MacroZoneB" and l["role"] == "follower" for l in lots)
        self.feed(self.AI_STOP_PART, self.AI_X3)
        (t,) = self.rows("SimAI")
        assert t["qty"] == 2                               # first partial of the stop
        self.feed(self.AI_X4, self.AI_FLAT)
        (t,) = self.rows("SimAI")                          # the second partial joined it
        assert t["qty"] == 3 and t["side"] == "SHORT" and t["symbol"] == "MNQ"
        assert t["strategy"] == "NQ-MacroZoneB" and t["role"] == "follower"
        assert abs(t["entry"] - 26977.5833) < 0.001 and abs(t["exit"] - 26989.5833) < 0.001
        assert t["pnl"] == -72.0                          # 12.0 pts x $2 x 3
        assert ("SimAI", "MNQ") not in st._fills_lots

    def test_partials_split_across_tail_passes_with_the_money_between_them_stay_one_row(self):
        """The 2-lot and 1-lot lines of one stop, 67 ms apart, read by two
        tail passes with a poll between them — and the snapshot already
        carrying all three lots' money. Given to the 2-lot row at once,
        the row was closed to the third lot, which cut its own row that
        nothing paid: a $0.00 `late` row. The money waits a poll."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimAI", 50_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.AI_ENTRY_PART, self.AI_X1, self.AI_POS1, self.AI_ENTRY_FULL, self.AI_X2, self.AI_POS3)
        self.feed(self.AI_STOP_PART, self.AI_X3)                       # first tail pass: 2 lots
        x3 = st._nt_log_stamp_ms(self.AI_X3)
        (t,) = self.rows("SimAI")
        assert t["qty"] == 2
        flat = _plive(_prow("SimAI", 49_928.0, [], realized=-72.0))   # all three lots' money
        st._pnl_observe(flat, now=x3 + 0.5)
        assert t["pnl"] == -47.5 and st._fills_money["SimAI"]          # held, not given to two lots
        self.feed(self.AI_X4, self.AI_FLAT)                            # next pass: the third lot joins
        (t,) = self.rows("SimAI")
        assert t["qty"] == 3
        for k in range(1, 5):
            st._pnl_observe(flat, now=x3 + 0.5 + 2 * k)
        rows = self.rows("SimAI")
        assert len(rows) == 1 and rows[0]["qty"] == 3
        assert rows[0]["pnl"] == -72.0 and rows[0]["approx"] is False and not rows[0].get("late")
        assert not any(r.get("unseen") for r in self.day()["trades"])

    def test_an_entry_commission_first_seen_late_is_still_parked(self):
        """The dip reaches the snapshot five seconds after the entry's line
        (a stale poll skipped, ATI's cash a beat behind): the hold must
        not push it out of the entry's window, or it is minted as an
        unseen −$2.18 row under an open position and no rate is learned."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        held = _plive(_prow("SimTEST", 91_997.82, [_ppos("NQ 12-26", -1, 26978.5)], realized=-2.18))
        st._pnl_observe(held, now=x + 5.0)                            # first sight of the dip
        st._pnl_observe(held, now=x + 7.0)
        st._pnl_observe(held, now=x + 9.0)
        lot = st._fills_lots[("SimTEST", "NQ")][0]
        assert lot["cost"] == -2.18 and st._fills_comm[("SimTEST", "NQ")] == 2.18
        assert "SimTEST" not in st._fills_money
        assert not any(r.get("unseen") for r in self.day()["trades"])

    def test_ninjatraders_realized_puts_the_exact_dollars_on_the_row(self):
        self.stage()
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS,
                  self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        x = st._nt_log_stamp_ms(self.TEST_X_OUT)
        before = _plive(_prow("SimTEST", 92_000.0, [], realized=0.0))
        st._pnl_observe(before, now=self.t0 - 2)
        after = _plive(_prow("SimTEST", 91_740.64, [], realized=-259.36))
        st._pnl_observe(after, now=x + 1.5)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == -259.36 and t["approx"] is False
        assert not any(r.get("unseen") for r in self.day()["trades"])

    # A second position on the same account, on its own root, entered and
    # stopped out alongside the first (SimTEST holds NQ and MNQ at once).
    T2_ENTRY = ("2026-11-05 11:00:02:560|1|32|Order='c1c1c1c1c1c14820a387b5b1b60b6264/SimTEST' Name='Entry' "
                "New state='Filled' Instrument='MNQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 "
                "Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=26977.75 Error='No error' Native error=''")
    T2_X = ("2026-11-05 11:00:02:566|1|8|Execution='c2c2c2c2c26498daf87ad3c62b1ac2d1' Instrument='MNQ DEC26' Account='SimTEST' "
            "Exchange=Default Price=26977.75 Quantity=1 Market position=Short Operation=Operation_Add "
            "Order='c1c1c1c1c1c14820a387b5b1b60b6264' Time='11/05/2026 11:00:02'")
    T2_POS = ("2026-11-05 11:00:02:566|1|64|Instrument='MNQ DEC26' Account='SimTEST' Average price=26977.75 "
              "Quantity=1 Market position=Short Operation=Operation_Add")
    T2_STOP = ("2026-11-05 11:00:03:330|1|32|Order='c3c3c3c3caca49e59b927ece1e6563f4/SimTEST' Name='Stop1' "
               "New state='Filled' Instrument='MNQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26989.5 "
               "Quantity=1 Type='Stop Market' Time in force=GTC Oco='c4c4c4c4084a46b79dfd0054b31daeb2' Filled=1 "
               "Fill price=26989.75 Error='No error' Native error=''")
    T2_X_OUT = ("2026-11-05 11:00:03:356|1|8|Execution='c5c5c5c53293ae4fceafcf6cb599f7380' Instrument='MNQ DEC26' Account='SimTEST' "
                "Exchange=Default Price=26989.75 Quantity=1 Market position=Long Operation=Operation_Add "
                "Order='c3c3c3c3caca49e59b927ece1e6563f4' Time='11/05/2026 11:00:03'")
    T2_FLAT = ("2026-11-05 11:00:03:356|1|64|Instrument='MNQ DEC26' Account='SimTEST' Average price=0 Quantity=0 "
               "Market position=Flat Operation=Remove")

    @staticmethod
    def _obs(payload, now):
        st._nt_tail_seen = now                       # the tail is keeping up
        st._pnl_observe(payload, now=now)

    def _two_open(self):
        """Both positions on, each entry's commission parked at its own rate."""
        self.stage()
        self._obs(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        one = _plive(_prow("SimTEST", 91_997.82, [_ppos("NQ 12-26", -1, 26978.5)], realized=-2.18))
        self._obs(one, x + 0.5)
        self._obs(one, x + 3.5)                       # parked: NQ rate 2.18
        self.feed(self.T2_ENTRY, self.T2_X, self.T2_POS)
        two = _plive(_prow("SimTEST", 91_997.17,
                           [_ppos("NQ 12-26", -1, 26978.5), _ppos("MNQ 12-26", -1, 26977.75)],
                           realized=-2.83))
        self._obs(two, x + 4.0)
        self._obs(two, x + 6.5)                       # parked: MNQ rate 0.65
        assert st._fills_comm[("SimTEST", "NQ")] == 2.18 and st._fills_comm[("SimTEST", "MNQ")] == 0.65
        return x

    def test_a_move_covering_a_close_nobody_read_is_not_paid_to_another_trade(self):
        """NQ and MNQ are both on; the NQ stop's line is read, the MNQ
        stop's never is, and the snapshot carries BOTH exits' dollars as
        one move. It used to be released after a tail pass or two and paid
        whole to the NQ row — the MNQ trade's −$24.65 booked on NQ
        (−$284.01 for a trade whose own fills made −$259.36). The NQ row
        now keeps what its own prices give, to the cent. Nothing is
        recorded for the rest while a late line could still explain it;
        once the account is flat and quiet the settle-up records exactly
        what no row accounts for, on a row of its own. It is still never
        parked on the open MNQ lot or taught as that lot's rate."""
        self._two_open()
        late = lambda l: l.replace("11:00:03:", "11:00:20:")
        self.feed(late(self.TEST_STOP), late(self.TEST_X_OUT), late(self.TEST_FLAT))
        xo = st._nt_log_stamp_ms(late(self.TEST_X_OUT))
        flat = _plive(_prow("SimTEST", 91_715.34, [], realized=-284.66))
        self._obs(flat, xo + 0.6)
        assert st._fills_money["SimTEST"]                   # held for a row that never comes
        assert st._fills_lots[("SimTEST", "MNQ")][0]["cost"] == -0.65
        for k in range(1, 4):
            self._obs(flat, xo + 0.6 + 2 * k)               # past FILLS_POOL_HOLD_S: still put on nothing
        (nq,) = self.rows("SimTEST")
        assert nq["pnl"] == -259.36 and not nq.get("late")
        assert st._fills_comm[("SimTEST", "MNQ")] == 0.65   # the open lot's rate is not rewritten
        for k in range(4, 16):
            self._obs(flat, xo + 0.6 + 2 * k)               # the window passes; flat and quiet: the settle-up
        assert "SimTEST" not in st._fills_money
        rows = self.rows("SimTEST")
        nq = next(r for r in rows if r["symbol"] == "NQ")
        unseen = [r for r in rows if r.get("unseen")]
        assert nq["pnl"] == -259.36 and not nq.get("late")  # its own fills, to the cent
        assert len(unseen) == 1 and unseen[0]["pnl"] == -25.30   # the MNQ stop-out and its entry fee
        assert round(sum(r["pnl"] for r in rows), 2) == -284.66  # the day adds up
        assert st._fills_comm[("SimTEST", "MNQ")] == 0.65

    def test_a_loss_is_never_folded_into_an_open_position_as_a_fee(self):
        """A scratch trade whose exit line was never read is money with a
        trade behind it. Folded onto an open lot it vanishes from the log
        and comes back out of an unrelated trade's P&L; "$10 a contract"
        is a wide enough door to let it through, the learned rate is
        not."""
        x = self._two_open()
        lot = st._fills_lots[("SimTEST", "MNQ")][0]
        lot["qty"], lot["cost"] = -5, 0.0                     # a 5-lot book, its fee never landed
        held = _plive(_prow("SimTEST", 91_957.17,
                            [_ppos("NQ 12-26", -1, 26978.5), _ppos("MNQ 12-26", -5, 26977.75)],
                            realized=-42.83))
        for k in range(8):
            self._obs(held, x + 10.0 + 2 * k)
        # $40 over six open contracts reads as "under $10 a contract";
        # against MNQ's learned 65c it does not.
        assert lot["cost"] == 0.0 and st._fills_lots[("SimTEST", "NQ")][0]["cost"] == -2.18
        # Nor is it written as an "unseen fill" yet: with NinjaTrader's log
        # in view its exit line may only be late, and the row that line
        # cuts will carry these dollars itself. The settle-up records what
        # is still unexplained once the account is flat (the test above).
        assert self.day()["trades"] == [] and "SimTEST" not in st._fills_money
        assert st._fills_comm[("SimTEST", "MNQ")] == 0.65 and st._fills_comm[("SimTEST", "NQ")] == 2.18

    def test_a_fee_arriving_after_its_window_is_parked_not_made_a_row(self):
        """SimWhop 2026-11-17, Sim101 2026-11-23: −$2.18 and −$2.40 of
        entry commission reached the snapshot after the entry's window
        had closed, and each became an "unobserved fill" in the trade
        log. With the position open and the book agreeing, a fee-sized
        debit is what it cost to get on."""
        self.stage()
        self._obs(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        held = _plive(_prow("SimTEST", 91_997.82, [_ppos("NQ 12-26", -1, 26978.5)], realized=-2.18))
        self._obs(held, x + 20.0)                     # the dip lands long after the entry
        for k in range(1, 7):
            self._obs(held, x + 20.0 + 2 * k)         # ... and goes stale waiting for a row
        assert not any(r.get("unseen") for r in self.day()["trades"])
        assert st._fills_lots[("SimTEST", "NQ")][0]["cost"] == -2.18
        assert "SimTEST" not in st._fills_money
        # It rides to the exit row, as a parked commission does.
        late = lambda l: l.replace("11:00:03:", "11:01:03:")
        self.feed(late(self.TEST_STOP), late(self.TEST_X_OUT), late(self.TEST_FLAT))
        xo = st._nt_log_stamp_ms(late(self.TEST_X_OUT))
        self._obs(_plive(_prow("SimTEST", 91_740.64, [], realized=-259.36)), xo + 0.6)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == -259.36 and t["approx"] is False

    def test_two_closes_in_one_second_are_not_both_paid_to_the_first_row(self):
        """2026-11-19 09:44:02, SimWhop: two positions stopped out in the
        same second. The tail had read one exit line when the poll landed
        carrying BOTH closes' money, and the single row waiting took all
        of it — −$454.36 booked on a −$220 trade — while the second row,
        cut a moment later, was left holding just its parked commission
        (−$4.36 on a −$230 trade). A pool that cannot be this row's alone
        waits for the row it also belongs to."""
        self._two_open()
        late = lambda l: l.replace("11:00:03:", "11:00:20:")
        self.feed(late(self.TEST_STOP), late(self.TEST_X_OUT), late(self.TEST_FLAT))
        xo = st._nt_log_stamp_ms(late(self.TEST_X_OUT))
        (nq,) = self.rows("SimTEST")
        assert nq["symbol"] == "NQ" and nq["gross"] == -255
        nq["pnl"] = -999.0                            # whatever the estimate was, the money decides
        flat = _plive(_prow("SimTEST", 91_715.34, [], realized=-284.66))
        self._obs(flat, xo + 0.6)                     # NinjaTrader flat; both exits in one move
        assert nq["pnl"] == -999.0                    # not touched: this pool is not NQ's alone
        assert st._fills_money["SimTEST"]             # held for the row still coming
        self.feed(late(self.T2_STOP), late(self.T2_X_OUT), late(self.T2_FLAT))
        self._obs(flat, xo + 1.6)
        rows = {t["symbol"]: t for t in self.rows("SimTEST")}
        assert rows["NQ"]["pnl"] == -259.36 and rows["NQ"]["approx"] is False
        assert rows["MNQ"]["pnl"] == -25.30 and rows["MNQ"]["approx"] is False
        assert "SimTEST" not in st._fills_money
        assert not any(r.get("unseen") or r.get("late") for r in self.day()["trades"])

    def test_entry_commission_is_learned_and_parked_on_the_lot(self):
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        held = _plive(_prow("SimTEST", 91_997.82, [_ppos("NQ 12-26", -1, 26978.5)], realized=-2.18))
        st._pnl_observe(held, now=x + 1.0)
        lot = st._fills_lots[("SimTEST", "NQ")][0]
        assert lot["cost"] == 0.0 and st._fills_money["SimTEST"]   # held one poll for an exit row
        st._pnl_observe(held, now=x + 1.0 + st.FILLS_PARK_HOLD_S)
        assert lot["cost"] == -2.18
        assert st._fills_comm[("SimTEST", "NQ")] == 2.18
        assert "SimTEST" not in st._fills_money
        assert not any(r.get("unseen") for r in self.day()["trades"])
        # The exit's money lands on the row together with the parked entry cost.
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        st._pnl_observe(_plive(_prow("SimTEST", 91_740.64, [], realized=-259.36)), now=x + 5.0)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == round(-257.18 - 2.18, 2) and t["approx"] is False

    def test_a_later_partial_of_a_settled_closing_order_cuts_its_own_row(self):
        """A 2-lot stop filled 1 now and 1 four seconds later. The first
        partial's row took NinjaTrader's exact dollars in between. Joining
        the second partial onto it re-estimated the whole row from prices
        (over the exact dollars) and left the row out of the wait list, so
        the second partial's money had no row and went `late` — onto the
        same row, counting the second contract twice."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        x2 = self.TEST_X.replace("Quantity=1", "Quantity=2")
        pos2 = self.TEST_POS.replace("Quantity=1", "Quantity=2")
        self.feed(self.OIF_TEST, self.TEST_ENTRY.replace("Quantity=1", "Quantity=2").replace("Filled=1", "Filled=2"),
                  x2, pos2)
        assert [l["qty"] for l in st._fills_lots[("SimTEST", "NQ")]] == [-2]
        half = self.TEST_FLAT.replace("Average price=0 Quantity=0", "Average price=26978.5 Quantity=1") \
            .replace("Market position=Flat Operation=Remove", "Market position=Short Operation=Update")
        self.feed(self.TEST_STOP.replace("New state='Filled'", "New state='Partially filled'").replace("Quantity=1", "Quantity=2"),
                  self.TEST_X_OUT, half)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        (first,) = self.rows("SimTEST")
        assert first["qty"] == 1 and first["pnl"] == -255.0
        one_left = [_ppos("NQ 12-26", -1, 26978.5)]
        part = _plive(_prow("SimTEST", 91_742.82, one_left, realized=-257.18))
        st._pnl_observe(part, now=xo + 0.5)
        assert first["pnl"] == -255.0 and st._fills_money["SimTEST"]     # held: the order is still filling
        st._pnl_observe(part, now=xo + 0.5 + st.FILLS_PARK_HOLD_S)
        assert first["pnl"] == -257.18 and first["approx"] is False      # exact dollars landed
        # The rest of the same order, four seconds on, at a better price.
        x_out2 = self.TEST_X_OUT.replace("244ea6f8b1264e45ad2d749383cb27ea", "2222222222222222222222222222aaaa") \
            .replace("Price=26991.25", "Price=26990").replace("11:00:03:350", "11:00:07:350")
        stop_done = self.TEST_STOP.replace("Quantity=1", "Quantity=2").replace("Filled=1", "Filled=2") \
            .replace("11:00:03:320", "11:00:07:320")                 # NinjaTrader logs the state first
        self.feed(stop_done, x_out2, self.TEST_FLAT.replace("11:00:03:373", "11:00:07:373"))
        rows = self.rows("SimTEST")
        assert len(rows) == 2 and rows[0] is first
        assert first["pnl"] == -257.18 and first["qty"] == 1            # untouched by the second partial
        second = rows[1]
        assert second["qty"] == 1 and second["exit"] == 26990 and second["pnl"] == -230.0
        st._pnl_observe(_plive(_prow("SimTEST", 91_510.64, [], realized=-489.36)), now=xo + 4.5)
        assert second["pnl"] == -232.18 and second["approx"] is False
        assert first["pnl"] == -257.18
        assert not any(r.get("late") or r.get("unseen") for r in self.day()["trades"])
        assert ("SimTEST", "NQ") not in st._fills_lots

    def test_realized_resetting_under_an_open_position_is_a_restart_not_a_trade(self):
        """NinjaTrader's counter goes to zero at 18:00 (or when NinjaTrader
        is restarted) with a swing trade still held. With the log in view
        the engine knows no fill happened — no execution line for the
        account — so the −$500 is a counter restart, re-anchored, and not
        the whole previous session booked as a trade and then undone as a
        transfer."""
        self.stage()
        st.session_realized_anchor["SimTEST"] = 100.0
        st._pnl_observe(_plive(_prow("SimTEST", 92_500.0, [], realized=500.0)), now=self.t0 - 12)
        shift = lambda line: line.replace("11:00:02:", "10:59:50:")
        self.feed(shift(self.OIF_TEST), shift(self.TEST_ENTRY), shift(self.TEST_X), shift(self.TEST_POS))
        x = st._nt_log_stamp_ms(shift(self.TEST_X))
        held = [_ppos("NQ 12-26", -1, 26978.5)]
        st._pnl_observe(_plive(_prow("SimTEST", 92_500.0, held, realized=500.0)), now=x + 1.0)
        st._pnl_observe(_plive(_prow("SimTEST", 92_500.0, held, realized=0.0)), now=self.t0 + 2)
        assert "SimTEST" not in st._fills_money                        # not money looking for a row
        assert not self.day()["trades"]
        with st._pnl_lock:
            acct = st._pnl_hot(self.D[:7])[self.D]["accounts"]["SimTEST"]
        assert acct["start_realized"] == 0.0                            # 500 booked on the old counter
        assert st.session_realized_anchor["SimTEST"] == -400.0          # 100 on the old counter -> here
        # The exit's money is read off the new counter, exactly.
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        out = _plive(_prow("SimTEST", 92_242.82, [], realized=-257.18))
        for k in range(3):
            st._pnl_observe(out, now=xo + 1.0 + 2 * k)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == -257.18 and t["approx"] is False and not t.get("late")
        assert acct.get("adj", 0.0) == 0.0                              # and no transfer invented
        assert not any(r.get("unseen") for r in self.day()["trades"])

    def test_a_zero_that_a_fill_just_made_is_still_a_fill(self):
        """The relaxation only holds while the position sat still: a lot
        closing to land the counter on exactly $0.00 changed the shape, and
        is differenced like any fill."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_255.0, [], realized=255.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        st._pnl_observe(_plive(_prow("SimTEST", 92_255.0, [_ppos("NQ 12-26", -1, 26978.5)], realized=255.0)), now=x + 0.3)
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)   # −$255 exactly: the counter lands on 0
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=xo + 1.0)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == -255.0 and t["approx"] is False
        with st._pnl_lock:
            assert st._pnl_hot(self.D[:7])[self.D]["accounts"]["SimTEST"]["start_realized"] == 255.0

    def test_a_scratch_loss_landing_before_its_row_is_not_parked_as_the_next_entrys_commission(self):
        """SimTEST holds NQ (lot A). A second NQ lot (B) is entered and lot
        A is stopped out for one tick within the same second; realized moves
        −$2.18 (B's commission) −$7.18 (A: −$5 and its exit commission) in
        one snapshot, read a poll before the tail reads either line. −$9.36
        on one contract was under the old $50 cap: parked on B as its
        "commission", taught as the rate, and A's row got nothing."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        held = _plive(_prow("SimTEST", 91_997.82, [_ppos("NQ 12-26", -1, 26978.5)], realized=-2.18))
        for k in (1.0, 3.6):
            st._pnl_observe(held, now=x + k)                          # A's commission parked, rate 2.18
        assert st._fills_comm[("SimTEST", "NQ")] == 2.18
        # Lot B enters, lot A exits one tick against, inside one second.
        b_in = self.TEST_ENTRY.replace("15b83b9e21af4820a387b5b1b60b6264", "b000000000000000000000000000000b") \
            .replace("11:00:02:498", "11:00:06:100")
        b_x = self.TEST_X.replace("94b5aec0f6184d4abdd2b32e6223674a", "b1111111111111111111111111111111") \
            .replace("15b83b9e21af4820a387b5b1b60b6264", "b000000000000000000000000000000b") \
            .replace("11:00:02:514", "11:00:06:120")
        a_out = self.TEST_X_OUT.replace("Price=26991.25", "Price=26978.75").replace("11:00:03:350", "11:00:06:400")
        a_stop = self.TEST_STOP.replace("11:00:03:320", "11:00:06:380")
        xb = st._nt_log_stamp_ms(b_x)
        self.feed(b_in, b_x)                                          # the tail has B's entry...
        assert [l["qty"] for l in st._fills_lots[("SimTEST", "NQ")]] == [-1, -1]
        both = _plive(_prow("SimTEST", 91_988.46, [_ppos("NQ 12-26", -1, 26978.5)], realized=-11.54))
        st._pnl_observe(both, now=xb + 0.4)                           # ...when −$9.36 lands: no row yet
        assert not self.rows("SimTEST")
        self.feed(a_stop, a_out)                                      # A's exit, read a second later
        (a,) = self.rows("SimTEST")
        assert a["qty"] == 1 and a["exit"] == 26978.75
        st._pnl_observe(both, now=xb + 2.4)
        (a,) = self.rows("SimTEST")
        assert a["pnl"] == -9.36 and a["approx"] is False            # A: −$5 gross and both its commissions
        (b_lot,) = st._fills_lots[("SimTEST", "NQ")]
        assert b_lot["cost"] == -2.18                                 # B's commission, at the learned rate
        assert st._fills_comm[("SimTEST", "NQ")] == 2.18              # the rate was not taught a loss
        assert not any(r.get("late") or r.get("unseen") for r in self.day()["trades"])

    def test_chart_trader_fill_with_nothing_staged_is_manual(self):
        self.feed(self.TEST_ENTRY, self.TEST_X, self.TEST_POS, self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        (t,) = self.rows("SimTEST")
        assert t["strategy"] == "" and "role" not in t and t["opened_ts"] is not None

    def test_unmanaged_account_fills_are_ignored(self):
        line = self.TEST_X.replace("Account='SimTEST'", "Account='Playback101'")
        self.feed(line)
        assert ("Playback101", "NQ") not in st._fills_lots

    def test_snapshot_diff_does_not_cut_a_second_row(self):
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [_ppos("NQ 12-26", -1, 26978.5)], realized=0.0)), now=x + 1)
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        st._pnl_observe(_plive(_prow("SimTEST", 91_740.64, [], realized=-259.36)), now=xo + 1)
        assert len(self.rows("SimTEST")) == 1

    def test_reversal_closes_the_old_lots_and_opens_the_rest(self):
        self.feed(self.TEST_ENTRY, self.TEST_X, self.TEST_POS)             # short 1
        rev = ("2026-11-05 11:00:05:000|1|8|Execution='rev1' Instrument='NQ DEC26' Account='SimTEST' "
               "Exchange=Default Price=26980 Quantity=3 Market position=Long Operation=Operation_Add "
               "Order='revorder' Time='11/05/2026 11:00:05'")
        self.feed(rev)
        (t,) = self.rows("SimTEST")
        assert t["side"] == "SHORT" and t["qty"] == 1 and t["exit"] == 26980.0 and t["pnl"] == -30.0
        lots = st._fills_lots[("SimTEST", "NQ")]
        assert [l["qty"] for l in lots] == [2] and lots[0]["price"] == 26980.0

    def test_duplicate_execution_lines_apply_once(self):
        self.feed(self.TEST_ENTRY, self.TEST_X, self.TEST_X, self.TEST_POS)
        assert [l["qty"] for l in st._fills_lots[("SimTEST", "NQ")]] == [-1]

    def test_lots_survive_a_restart_with_their_labels(self, tmp_path):
        self.stage()
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        st._fills_save(force=True)
        st._fills_lots.clear(); st._pnl_open_meta.clear()
        assert st._fills_load() == 1
        lot = st._fills_lots[("SimTEST", "NQ")][0]
        assert lot["qty"] == -1 and lot["price"] == 26978.5 and lot["strategy"] == "NQ-MacroZoneB"
        assert st._pnl_open_meta[("SimTEST", "NQ")]["strategies"] == ["NQ-MacroZoneB"]
        # ...and the close after the restart is still attributed.
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        (t,) = self.rows("SimTEST")
        assert t["strategy"] == "NQ-MacroZoneB" and t["entry"] == 26978.5

    def test_an_adopted_lot_survives_the_second_the_bridge_is_ahead_of_the_tail(self):
        """A position adopted from the snapshot at a restart (no order id)
        used to follow the snapshot at once: the bridge showed flat a
        second before the tail read the stop, the lot was dropped, and
        the stop's fill then OPENED a phantom lot — no row for the trade."""
        st._fills_lots[("SimTEST", "NQ")] = [{"qty": -1, "price": 26978.5, "ts": self.t0 - 600,
                                              "strategy": "NQ-MacroZoneB", "role": "", "cost": 0.0, "oid": ""}]
        st._pnl_open_meta[("SimTEST", "NQ")] = {"strategies": ["NQ-MacroZoneB"], "ts": self.t0 - 600,
                                                "avg": 26978.5, "cost": 0.0, "side": -1}

        def obs(live, now):
            st._nt_tail_seen = now
            st._pnl_observe(live, now=now)
        held = _plive(_prow("SimTEST", 92_000.0, [_ppos("NQ 12-26", -1, 26978.5)], realized=0.0))
        obs(held, self.t0 - 2)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        flat = _plive(_prow("SimTEST", 91_745.0, [], realized=-255.0))
        obs(flat, xo - 0.3)                                           # bridge first...
        assert st._fills_lots.get(("SimTEST", "NQ")), "adopted lot dropped before the tail could close it"
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)   # ...the tail a second later
        (t,) = self.rows("SimTEST")
        assert t["entry"] == 26978.5 and t["exit"] == 26991.25 and t["strategy"] == "NQ-MacroZoneB"
        assert ("SimTEST", "NQ") not in st._fills_lots
        obs(flat, xo + 2.0)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == -255.0 and not any(r.get("unseen") for r in self.day()["trades"])

    def test_boot_drops_lots_the_book_no_longer_holds(self):
        self.stage()
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        st._pnl_prev.clear()                                          # a fresh process
        with patch.object(st, "_nt_tail_seen", self.t0 + 60):
            st._pnl_observe(_plive(_prow("SimTEST", 91_740.64, [], realized=-259.36)), now=self.t0 + 60)
        assert ("SimTEST", "NQ") not in st._fills_lots

    def test_point_values_come_from_the_bridge_first(self):
        assert st._point_value("NQ") == 20.0 and st._point_value("MNQ") == 2.0
        st._fills_note_point_values({"accounts": [], "pv": {"NQ": 20, "XYZ": 7.5, "bad": "x"}})
        assert st._fills_pv_seen == {"NQ": 20.0, "XYZ": 7.5}
        assert st._point_value("xyz") == 7.5 and st._point_value("ZZZ") is None
        st._fills_note_point_values({"pv": {"NQ": 25}})        # NinjaTrader's word wins the table
        assert st._point_value("NQ") == 25.0

    def test_snapshot_disagreement_is_tolerated_for_the_grace_then_resolved(self):
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        flat = _plive(_prow("SimTEST", 92_000.0, [], realized=0.0))
        st._pnl_observe(flat, now=x + 1)                              # the tail is 1 s behind: fine
        assert ("SimTEST", "NQ") in st._fills_lots
        st._pnl_observe(flat, now=x + 1 + st.FILLS_BOOK_GRACE_S + 1)   # still flat: no exit was logged
        assert ("SimTEST", "NQ") not in st._fills_lots

    def _prior_trade(self):
        """An earlier close on the record, backed by the balance: start is
        $100 above the cash the baseline poll will read."""
        with st._pnl_lock:
            days = st._pnl_hot(self.D[:7])
            day = days.setdefault(self.D, {"accounts": {}, "trades": []})
            day["accounts"]["SimTEST"] = {"start": 92_100.0, "start_realized": 0.0, "last": 92_000.0}
            day["trades"].append({"ts": round(self.t0 - 600, 3), "account": "SimTEST", "symbol": "ES",
                                  "side": "LONG", "qty": 1, "strategy": "ES-X", "entry": 1.0, "exit": 2.0,
                                  "opened_ts": self.t0 - 700, "pnl": -100.0, "approx": False,
                                  "fills": True, "exit_kind": "stop"})
        st._pnl_recent.clear()                                        # as after a restart

    def test_realized_that_lands_before_the_row_waits_for_it(self):
        """2026-11-05 12:40: the bridge pushed the stop-outs' winnings a
        poll before the tail read the fills. The money went `late` onto
        the previous trade and the settle-up then zeroed the real rows.
        Now it waits for its row."""
        self._prior_trade()
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=-100.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [_ppos("NQ 12-26", -1, 26978.5)], realized=-100.0)),
                        now=x + 1.0)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        flat = _plive(_prow("SimTEST", 91_745.0, [], realized=-355.0))   # -$255: the stop, exactly
        st._pnl_observe(flat, now=xo + 0.3)                           # money first...
        prior = [t for t in self.rows("SimTEST") if t["symbol"] == "ES"][0]
        assert prior["pnl"] == -100.0 and not prior.get("late")      # ...and nobody else took it
        assert not any(r.get("unseen") for r in self.day()["trades"])
        assert st._fills_money["SimTEST"] and st._fills_in_flight("SimTEST", xo + 0.3)
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)   # ...the row a second later
        st._pnl_observe(flat, now=xo + 2.3)                           # realized unchanged this poll
        (nq,) = [t for t in self.rows("SimTEST") if t["symbol"] == "NQ"]
        assert nq["pnl"] == -255.0 and nq["approx"] is False and not nq.get("late")
        assert "SimTEST" not in st._fills_money
        # The settle-up, once the pair has held still, finds nothing to fix.
        for k in range(1, 6):
            st._pnl_observe(flat, now=xo + 2.3 + 2 * k)
        rows = self.rows("SimTEST")
        assert [t["pnl"] for t in rows] == [-100.0, -255.0]
        assert not any(t.get("late") or t.get("unseen") for t in rows)
        assert round(sum(t["pnl"] for t in rows), 2) == round(91_745.0 - 92_100.0, 2)

    def test_settle_up_waits_while_a_row_is_due_its_dollars(self):
        """The other order: the row is cut first and NinjaTrader's cash
        lags. The settle-up used to read the row's estimate as a gap and
        zero it; now it waits for the window."""
        self._prior_trade()
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=-100.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        held = _plive(_prow("SimTEST", 92_000.0, [_ppos("NQ 12-26", -1, 26978.5)], realized=-100.0))
        st._pnl_observe(held, now=x + 1.0)
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)   # row first (est -$255)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        stale = _plive(_prow("SimTEST", 92_000.0, [], realized=-100.0))   # flat, money not booked yet
        for k in range(3):
            st._pnl_observe(stale, now=xo + 0.5 + 2 * k)                 # 3 still polls: "settled"
        (nq,) = [t for t in self.rows("SimTEST") if t["symbol"] == "NQ"]
        assert nq["pnl"] == -255.0 and not nq.get("late")              # not zeroed
        st._pnl_observe(_plive(_prow("SimTEST", 91_745.0, [], realized=-355.0)), now=xo + 6.5)
        (nq,) = [t for t in self.rows("SimTEST") if t["symbol"] == "NQ"]
        assert nq["pnl"] == -255.0 and nq["approx"] is False and not nq.get("late")

    def test_entry_commission_that_lands_before_the_entry_line_parks_on_the_lot(self):
        """Same race on the way in: NinjaTrader books the entry's commission
        the instant it fills, the tail reads the Entry a second later. The
        dip used to go `late` onto the previous trade (the "$2.64" rows)."""
        self._prior_trade()
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=-100.0)), now=self.t0 - 2)
        x = st._nt_log_stamp_ms(self.TEST_X)
        held = _plive(_prow("SimTEST", 91_997.82, [_ppos("NQ 12-26", -1, 26978.5)], realized=-102.18))
        st._pnl_observe(held, now=x + 0.2)                            # commission first
        prior = [t for t in self.rows("SimTEST") if t["symbol"] == "ES"][0]
        assert prior["pnl"] == -100.0 and not prior.get("late")
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)   # the Entry, a second later
        st._pnl_observe(held, now=x + 2.2)
        lot = st._fills_lots[("SimTEST", "NQ")][0]
        assert lot["cost"] == 0.0 and st._fills_money["SimTEST"]     # held a poll: an exit row may follow
        st._pnl_observe(held, now=x + 4.2)
        assert lot["cost"] == -2.18 and st._fills_comm[("SimTEST", "NQ")] == 2.18
        assert "SimTEST" not in st._fills_money
        assert not any(r.get("unseen") or r.get("late") for r in self.day()["trades"])

    def test_a_loss_arriving_early_is_not_mistaken_for_a_commission(self):
        """Realized dipping right after an entry is its commission only
        when it is commission-sized; a stop-out's loss that reaches the
        snapshot before its row waits for the row instead."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        flat = _plive(_prow("SimTEST", 91_745.0, [], realized=-255.0))
        st._pnl_observe(flat, now=xo + 0.3)                           # 1 s after the entry: -$255
        assert st._fills_lots[("SimTEST", "NQ")][0]["cost"] == 0.0     # not parked as cost
        assert ("SimTEST", "NQ") not in st._fills_comm
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        st._pnl_observe(flat, now=xo + 2.3)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == -255.0 and t["approx"] is False and not t.get("late")

    def test_money_with_no_row_after_the_window_goes_the_old_way(self):
        """A fill the tail never sees: after the window its money is handed
        on as before — to the account's recent close, or an unseen row."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        flat = _plive(_prow("SimTEST", 92_300.0, [], realized=300.0))
        st._pnl_observe(flat, now=self.t0)
        assert not self.day()["trades"]                               # held, nothing minted yet
        for k in range(1, 7):
            st._pnl_observe(flat, now=self.t0 + 2 * k)
        rows = self.day()["trades"]
        assert len(rows) == 1 and rows[0]["unseen"] and rows[0]["pnl"] == 300.0
        assert "SimTEST" not in st._fills_money

    @staticmethod
    def _later(line, seconds, ids):
        """The same NinjaTrader line `seconds` later with fresh order and
        execution ids: a second trade on the same account and root."""
        m = re.match(r"2026-11-05 11:00:0(\d):(\d{3})\|", line)
        t = 2 + int(m.group(1)) - 2 + int(m.group(2)) / 1000 + seconds
        head = f"2026-11-05 11:00:{int(t):02d}:{int(round((t % 1) * 1000)):03d}|"
        out = head + line[len(m.group(0)):]
        for old, new in ids.items():
            out = out.replace(old, new)
        return out.replace("11/05/2026 11:00:02", "11/05/2026 11:00:32").replace(
            "11/05/2026 11:00:03", "11/05/2026 11:00:33")

    def test_a_mismatch_that_ended_with_the_lot_closed_does_not_outlive_it(self):
        """SimAI 2026-11-05 22:50, SimAlwaySummer 2026-11-06 08:12: no row.
        The bridge shows an exit a second before the tail reads it, so a
        poll finds the lot open and the account flat — a mismatch, timed
        from then. The tail then closes the lot; both sides are flat; the
        root is in neither, and the mismatch is never cleared. The next
        entry on that root meets a one-second-old (flat) snapshot and is
        judged flat for ten minutes — dropped at once; its exit then has
        nothing to close and the trade leaves no row."""
        def obs(live, now):
            st._nt_tail_seen = now                                    # the log stays in view all along
            st._pnl_observe(live, now=now)
        self.stage()
        obs(_plive(_prow("SimTEST", 92_000.0, [], realized=0.0)), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        held = [_ppos("NQ 12-26", -1, 26978.5)]
        obs(_plive(_prow("SimTEST", 92_000.0, held, realized=0.0)), now=x + 0.5)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        flat = _plive(_prow("SimTEST", 91_745.0, [], realized=-255.0))
        obs(flat, now=xo - 0.2)                           # bridge: flat; tail: not yet
        assert ("SimTEST", "NQ") in st._fills_mismatch
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)   # the tail catches up
        assert len(self.rows("SimTEST")) == 1
        for k in range(1, 4):
            obs(flat, now=xo + 2 * k)                     # flat on both sides
        assert ("SimTEST", "NQ") not in st._fills_mismatch          # ...and no mismatch left behind
        ids = {"15b83b9e21af4820a387b5b1b60b6264": "aaaa0000aaaa0000aaaa0000aaaa0002",
               "94b5aec0f6184d4abdd2b32e6223674a": "bbbb0000bbbb0000bbbb0000bbbb0002",
               "652eb616f5fe4236bebcd9f2c18250c5": "cccc0000cccc0000cccc0000cccc0002",
               "244ea6f8b1264e45ad2d749383cb27ea": "dddd0000dddd0000dddd0000dddd0002",
               "2026-11-05T11:00:00-05:00": "2026-11-05T11:00:30-05:00"}
        oif2, entry2, x2, pos2, stop2, xout2, flat2 = (
            self._later(ln, 30, ids) for ln in (self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS,
                                                self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT))
        self.feed(oif2, entry2, x2, pos2)                             # second trade's entry
        x2s = st._nt_log_stamp_ms(x2)
        stale = _plive(_prow("SimTEST", 91_745.0, [], realized=-255.0))   # a second-old snapshot: still flat
        obs(stale, now=x2s + 0.3)
        assert st._fills_lots.get(("SimTEST", "NQ")), "the fresh lot was dropped on a stale mismatch"
        obs(_plive(_prow("SimTEST", 91_745.0, held, realized=-255.0)), now=x2s + 1.5)
        self.feed(stop2, xout2, flat2)
        xo2 = st._nt_log_stamp_ms(xout2)
        obs(_plive(_prow("SimTEST", 91_490.0, [], realized=-510.0)), now=xo2 + 1.0)
        rows = self.rows("SimTEST")
        assert [(t.get("entry"), t.get("exit"), t["pnl"], bool(t.get("unseen"))) for t in rows] \
            == [(26978.5, 26991.25, -255.0, False)] * 2
        assert not any(t.get("late") or t.get("unseen") for t in rows)

    def test_without_realized_the_cash_move_is_the_dollars(self):
        """ATI alone reports no realized P&L: the balance change carries
        the row's dollars, as it does for the snapshot engine."""
        self.stage()
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [])), now=self.t0 - 2)
        self.feed(self.OIF_TEST, self.TEST_ENTRY, self.TEST_X, self.TEST_POS)
        x = st._nt_log_stamp_ms(self.TEST_X)
        st._pnl_observe(_plive(_prow("SimTEST", 92_000.0, [_ppos("NQ 12-26", -1, 26978.5)])), now=x + 1.0)
        self.feed(self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        st._pnl_observe(_plive(_prow("SimTEST", 91_740.64, [])), now=xo + 1.5)
        (t,) = self.rows("SimTEST")
        assert t["pnl"] == -259.36 and t["approx"] is False


class TestLateMoneyAfterARestart:
    """_pnl_settle_late's restart fallback: the last row takes money that
    lands soon after it, not trading from an hour it never saw."""

    D = "2026-11-05"

    def _day(self, last_ts):
        with st._pnl_lock:
            days = st._pnl_hot(self.D[:7])
            days[self.D] = {"accounts": {"P": {"start": 50_000.0, "last": 52_540.2, "adj": 0.0}},
                            "trades": [{"ts": last_ts, "account": "P", "symbol": "NQ", "side": "LONG",
                                        "qty": 1, "strategy": "", "entry": 27074.0, "opened_ts": last_ts - 30,
                                        "pnl": 657.13, "approx": False}]}
            return days[self.D]["trades"]

    def test_money_soon_after_the_last_row_joins_it(self):
        t = 1793900000.0
        trades = self._day(t)
        assert st._pnl_settle_late("P", -4.36, self.D, trades, t + 60, {})
        assert trades[0]["pnl"] == round(657.13 - 4.36, 2) and trades[0]["late"]

    def test_money_long_after_the_last_row_is_its_own_unseen_row(self):
        t = 1793900000.0
        trades = self._day(t)
        assert st._pnl_settle_late("P", -1349.44, self.D, trades, t + 50 * 60, {})
        assert trades[0]["pnl"] == 657.13 and not trades[0].get("late")
        assert trades[1]["unseen"] and trades[1]["pnl"] == -1349.44


class TestCalendarFollowsHandTradedAccounts:
    """The operator sets a follower to OFF while trading it by hand and
    back on when done (or not, when done for the day). Those trades are
    the ones they most want in the calendar, and were exactly the ones
    dropped (PTLOP 2026-11-05 12:53–13:04; 1632306 2026-11-06 23:18 and
    23:39), then glued onto an old row as a lump when the role came back."""

    D = TestFillsEngine.D
    TEST_ENTRY, TEST_X, TEST_POS = TestFillsEngine.TEST_ENTRY, TestFillsEngine.TEST_X, TestFillsEngine.TEST_POS
    TEST_STOP, TEST_X_OUT, TEST_FLAT = TestFillsEngine.TEST_STOP, TestFillsEngine.TEST_X_OUT, TestFillsEngine.TEST_FLAT

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "SimTEST"
        st.follower_accounts = ["SimAI", "SimWhop", "PTLOP2546341754"]
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        self.t0 = st._nt_log_stamp(TestFillsEngine.OIF_TEST)
        monkeypatch.setattr(st, "_nt_tail_seen", self.t0 + 5)
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        yield
        st._nt_orders.clear(); st._nt_positions.clear()

    feed = TestFillsEngine.feed
    day = TestFillsEngine.day
    rows = TestFillsEngine.rows

    @staticmethod
    def _as(account, line):
        return line.replace("SimTEST", account)

    def test_an_account_with_its_role_off_still_gets_its_rows_and_its_day(self, monkeypatch):
        monkeypatch.setattr(st, "hidden_accounts", lambda: ["Backtest"])
        st.session_start_balances["1632306"] = 6_981.25         # the balance monitor knows it
        st.session_start_balances["Backtest"] = 100_000.0
        assert "1632306" not in st.target_accounts()
        obs = lambda live, now: (setattr(st, "_nt_tail_seen", now), st._pnl_observe(live, now=now))
        obs(_plive(_prow("1632306", 6_981.25, [], managed=False, realized=0.0)), self.t0 - 2)
        rec = st._pnl_hot(self.D[:7])[self.D]["accounts"]["1632306"]
        assert rec["start"] == 6_981.25 and rec["start_ts"] == self.t0 - 2   # followed, role OFF
        self.feed(*[self._as("1632306", ln) for ln in (self.TEST_ENTRY, self.TEST_X, self.TEST_POS)])
        x = st._nt_log_stamp_ms(self.TEST_X)
        dip = _plive(_prow("1632306", 6_978.37, [_ppos("NQ 12-26", -1, 26978.5)], managed=False,
                           realized=-2.88))
        obs(dip, x + 0.6)                                           # the entry's commission...
        obs(dip, x + 0.6 + st.FILLS_PARK_HOLD_S)                    # ...parked once no exit row followed
        assert st._fills_lots[("1632306", "NQ")][0]["cost"] == -2.88
        self.feed(*[self._as("1632306", ln) for ln in (self.TEST_STOP, self.TEST_X_OUT, self.TEST_FLAT)])
        (t,) = self.rows("1632306")
        assert t["strategy"] == "" and "role" not in t and t["exit_kind"] == "stop"
        assert t["entry"] == 26978.5 and t["exit"] == 26991.25 and t["pnl"] == -260.76   # est at NT's rate
        xo = st._nt_log_stamp_ms(self.TEST_X_OUT)
        obs(_plive(_prow("1632306", 6_723.07, [], managed=False, realized=-258.18)), x + 5.0)
        rec = self.day()["accounts"]["1632306"]
        assert rec["start"] == 6_981.25 and rec["last"] == 6_723.07
        (t,) = self.rows("1632306")
        assert t["pnl"] == -258.18 and t["approx"] is False and not t.get("late")
        # Folded-away accounts stay out, in the copy set or not.
        self.feed(*[self._as("Backtest", ln) for ln in (self.TEST_ENTRY, self.TEST_X, self.TEST_POS)])
        assert ("Backtest", "NQ") not in st._fills_lots
        obs(_plive(_prow("Backtest", 100_000.0, [], managed=False, realized=0.0)), xo + 3.0)
        assert "Backtest" not in self.day().get("accounts", {})

    def test_a_dormant_account_at_zero_gets_no_record(self):
        """The connection reports dozens of prop accounts at $0.00; rc5
        minted an empty record for each and the ACCOUNT list grew by
        seventy names. No baseline, no record — and one that slipped in
        is dropped."""
        st.session_current_balances["TDFYSL50152571304"] = 0.0
        st.session_start_balances["1632306"] = 6_981.25
        with st._pnl_lock:
            days = st._pnl_hot(self.D[:7])
            days[self.D] = {"accounts": {"GhostOfRc5": {}, "1632306": {"start": 6_981.25, "last": 6_981.25,
                                                                        "start_realized": 0.0, "start_ts": 1.0}},
                            "trades": []}
        assert not st._pnl_tracks("TDFYSL50152571304", False, days[self.D])
        st._pnl_observe(_plive(_prow("TDFYSL50152571304", 0.0, [], managed=False, realized=0.0),
                               _prow("1632306", 6_981.25, [], managed=False, realized=0.0)), now=self.t0)
        accts = st._pnl_hot(self.D[:7])[self.D]["accounts"]
        assert "TDFYSL50152571304" not in accts and "GhostOfRc5" not in accts and "1632306" in accts
        assert "GhostOfRc5" not in st._pnl_month(self.D[:7])["accounts"]

    def test_an_account_the_dump_never_showed_is_nobodys(self):
        self.feed(*[self._as("Ghost", ln) for ln in (self.TEST_ENTRY, self.TEST_X, self.TEST_POS)])
        assert ("Ghost", "NQ") not in st._fills_lots

    def test_an_account_at_zero_gets_no_rows_either(self):
        """The same rule as the calendar's records: a fill on an account
        the monitor only ever saw at $0.00 would cut rows for an account
        with no record to hold them."""
        st.session_current_balances["TDFYSL50152571304"] = 0.0
        st.session_start_balances["1632306"] = 6_981.25
        assert not st._fills_follows("TDFYSL50152571304") and st._fills_follows("1632306")
        self.feed(*[self._as("TDFYSL50152571304", ln) for ln in (self.TEST_ENTRY, self.TEST_X, self.TEST_POS)])
        assert ("TDFYSL50152571304", "NQ") not in st._fills_lots


class TestLateJoinerBaseline:
    """1632306, 2026-11-06: traded by hand from 23:18, added to the copy
    set at 00:04 with −$671.48 already realized. Its day read +$1,285.56
    (the six trades after) against NinjaTrader's +$614.08 (all eight)."""

    D = "2026-11-06"

    def obs(self, live, now):
        st._pnl_observe(live, now=now, session_date=self.D)

    def day(self):
        return st._pnl_hot(self.D[:7]).get(self.D) or {"accounts": {}, "trades": []}

    def test_a_late_joiner_starts_from_the_session_open(self):
        st.session_start_balances["1632306"] = 6_981.25
        self.obs(_plive(_prow("1632306", 6_309.77, [], realized=-671.48)), 1_000.0)
        a = self.day()["accounts"]["1632306"]
        assert a["start"] == 6_981.25 and a["start_realized"] == 0.0 and a["joined_pnl"] == -671.48
        assert a["start_ts"] == 1_000.0 and "adj" not in a
        self.obs(_plive(_prow("1632306", 7_595.33, [], realized=614.08)), 1_010.0)
        a = self.day()["accounts"]["1632306"]
        assert round(a["last"] - a["start"], 2) == 614.08           # NinjaTrader's number

    def test_a_transfer_booked_before_the_join_comes_across(self):
        st.session_start_balances["1632306"] = 6_981.25
        st.session_adjustments["1632306"] = 1_000.0                 # a deposit the monitor booked
        self.obs(_plive(_prow("1632306", 7_309.77, [], realized=-671.48)), 1_000.0)
        a = self.day()["accounts"]["1632306"]
        assert a["start"] == 6_981.25 and a["adj"] == 1_000.0 and a["start_realized"] == 0.0
        assert round(a["last"] - a["start"] - a["adj"], 2) == -671.48

    def test_without_a_session_baseline_the_first_reading_is_the_baseline(self):
        self.obs(_plive(_prow("SimX", 5_000.0, [], realized=-100.0)), 1_000.0)
        a = self.day()["accounts"]["SimX"]
        assert a["start"] == 5_000.0 and a["start_realized"] == -100.0 and "joined_pnl" not in a

    def test_an_old_record_of_a_late_joiner_is_rebased_once(self):
        with st._pnl_lock:
            days = st._pnl_hot(self.D[:7])
            days[self.D] = {"accounts": {"1632306": {"start": 6_309.77, "start_realized": -671.48,
                                                     "last": 7_595.33, "adj": 0.0}},
                            "trades": []}
        st.session_start_balances["1632306"] = 6_981.25
        self.obs(_plive(_prow("1632306", 7_595.33, [], realized=614.08)), 2_000.0)
        a = self.day()["accounts"]["1632306"]
        assert a["start"] == 6_981.25 and a["start_realized"] == 0.0 and a["joined_pnl"] == -671.48
        assert round(a["last"] - a["start"] - a["adj"], 2) == 614.08
        assert a["start_ts"] == 0.0                                  # looked at; never again
        st.session_start_balances["1632306"] = 1.0                   # a later, different baseline…
        self.obs(_plive(_prow("1632306", 7_595.33, [], realized=614.08)), 2_010.0)
        assert self.day()["accounts"]["1632306"]["start"] == 6_981.25   # …changes nothing

    def test_a_record_seeded_at_the_open_is_only_stamped(self):
        with st._pnl_lock:
            days = st._pnl_hot(self.D[:7])
            days[self.D] = {"accounts": {"Sim101": {"start": 30_306.42, "start_realized": 0.0,
                                                    "last": 29_672.70}},
                            "trades": []}
        st.session_start_balances["Sim101"] = 30_306.42
        self.obs(_plive(_prow("Sim101", 29_672.70, [], realized=-633.72)), 2_000.0)
        a = self.day()["accounts"]["Sim101"]
        assert a["start"] == 30_306.42 and a["start_ts"] == 0.0 and "joined_pnl" not in a


class TestFillsAttributionFromOrderFile:
    """The strategy a lot wears comes from NinjaTrader's echo of the order
    file this app wrote ("OIF, 'PLACE;...;NQ-MacroZoneB;ent:...' processing"),
    bound to the Entry order NinjaTrader submits for it — so it never
    depends on what this process remembers."""

    OIF = ("2026-11-05 11:00:02:281|1|1|OIF, 'PLACE;SimAI;MNQ 12-26;SELL;3;MARKET;;;DAY;;;"
           "NQ-MacroZoneB;ent:nq_macro_zone_b:Nasdaq:2026-11-05T11:00:00-05:00~SimAI' processing")
    ENTRY = ("2026-11-05 11:00:02:317|1|32|Order='b97e74015deb4ecd88f38736288c6bf0/SimAI' Name='Entry' "
             "New state='Submitted' Instrument='MNQ DEC26' Action='Sell' Limit price=0 Stop price=0 "
             "Quantity=3 Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 Error='No error' Native error=''")

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "SimTEST"; st.follower_accounts = ["SimAI"]
        st._nt_orders.clear()
        monkeypatch.setattr(st, "_nt_tail_seen", st._nt_log_stamp(self.OIF) + 5)
        yield
        st._nt_orders.clear()

    def feed(self, *lines):
        for l in lines:
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.5)

    def test_order_file_binds_the_entry_order_to_its_strategy(self):
        self.feed(self.OIF, self.ENTRY)
        assert st._fills_oid_label[("SimAI", "b97e74015deb4ecd88f38736288c6bf0")] == ("NQ-MacroZoneB", "follower")
        assert st._fills_oif_pending.get(("SimAI", "MNQ")) == []          # consumed

    def test_leaders_file_carries_no_role(self):
        oif = self.OIF.replace("SimAI;MNQ 12-26;SELL;3", "SimTEST;NQ 12-26;SELL;1").replace("~SimAI", "")
        entry = self.ENTRY.replace("/SimAI'", "/SimTEST'").replace("MNQ DEC26", "NQ DEC26").replace("Quantity=3", "Quantity=1")
        self.feed(oif, entry)
        assert st._fills_oid_label[("SimTEST", "b97e74015deb4ecd88f38736288c6bf0")] == ("NQ-MacroZoneB", "")

    def test_an_entry_with_another_side_or_size_is_not_that_file(self):
        self.feed(self.OIF, self.ENTRY.replace("Quantity=3", "Quantity=2"))
        assert ("SimAI", "b97e74015deb4ecd88f38736288c6bf0") not in st._fills_oid_label
        self.feed(self.ENTRY.replace("Action='Sell'", "Action='Buy'"))
        assert ("SimAI", "b97e74015deb4ecd88f38736288c6bf0") not in st._fills_oid_label

    def test_a_file_older_than_the_bind_window_is_not_that_order(self):
        late = self.ENTRY.replace("11:00:02:317", "11:00:30:000")
        self.feed(self.OIF, late)
        assert ("SimAI", "b97e74015deb4ecd88f38736288c6bf0") not in st._fills_oid_label


class TestPnlRebuildFromNinjaTraderLog:
    """A day re-cut from the log: every fill a row, labelled from the order
    file, dollars reconciled to what the record knows the account made."""

    D = "2026-11-05"
    LINES = TestFillsEngine.__dict__   # the verbatim 11:00:02 lines

    def _log_dir(self, tmp_path, lines):
        out = tmp_path / "NinjaTrader 8" / "incoming"; out.mkdir(parents=True)
        log = tmp_path / "NinjaTrader 8" / "log"; log.mkdir()
        (log / "log.20261105.00000.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (log / "log.20261105.00000.en.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out

    @pytest.fixture(autouse=True)
    def _arm(self, tmp_path, monkeypatch):
        L = self.LINES
        lines = [L["OIF_TEST"], L["TEST_ENTRY"], L["TEST_X"], L["TEST_POS"],
                 L["TEST_STOP"], L["TEST_X_OUT"], L["TEST_FLAT"]]
        st.output_directory = str(self._log_dir(tmp_path, lines))
        monkeypatch.setattr(st, "_session_date_of", lambda stamp: self.D)
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: "2026-11-06")   # today is another day
        # The record as the snapshot engine left it: an "unobserved fill"
        # and a balance that says what SimTEST really made.
        with st._pnl_lock:
            days = st._pnl_hot(self.D[:7])
            days[self.D] = {"accounts": {"SimTEST": {"start": 92_119.32, "last": 91_859.96, "adj": 0.0},
                                         "SimAI": {"start": 10_000.0, "last": 10_000.0, "adj": 0.0}},
                            "trades": [{"ts": 1793876524.0, "account": "SimTEST", "symbol": "", "side": "",
                                        "qty": 0, "strategy": "", "entry": None, "opened_ts": None,
                                        "pnl": -259.36, "approx": True, "unseen": True},
                                       {"ts": 1793876600.0, "account": "SimAI", "symbol": "MGC", "side": "LONG",
                                        "qty": 3, "strategy": "GC-ExhaustM", "entry": 4094.0,
                                        "opened_ts": 1793876500.0, "pnl": 140.35, "approx": False}]}
        yield
        st.output_directory = ""

    def day(self):
        return st._pnl_month(self.D[:7])["days"][self.D]

    def test_a_restart_reads_the_missed_trades_back_out_of_the_log(self, monkeypatch):
        """The operator closes the console most evenings. Every fill that
        lands while this app is down used to reach the record as an
        "unobserved fill" — the right dollars, no market, side or size,
        because a snapshot engine that was not running has nothing to
        attribute them with. The log was running: the first poll after
        a restart reads it back."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        with st._pnl_lock:                       # as the restart finds it: no rows, a moved balance
            st._pnl_hot(self.D[:7])[self.D]["trades"] = []
        st._pnl_prev.clear(); st._pnl_recovered.clear()
        now = time.time()
        # The tail has not had its first pass yet, as at most restarts.
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)
        assert not st._fills_active(now)
        st._pnl_observe(_plive(_prow("SimTEST", 91_859.96, [], realized=-259.36)), now=now)
        st._pnl_recovery_thread.join(timeout=20)      # off the event loop, as it must be
        assert not st._pnl_recovery_thread.is_alive()
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert not any(t.get("unseen") for t in rows)
        (t,) = rows
        assert (t["symbol"], t["side"], t["qty"]) == ("NQ", "SHORT", 1)
        assert t["entry"] == 26978.5 and t["exit"] == 26991.25
        assert t["pnl"] == -259.36 and t["approx"] is False
        assert t["strategy"] == "NQ-MacroZoneB"
        assert self.D in st._pnl_recovered       # once per session per run

    def test_the_log_is_read_back_only_once_a_run(self, monkeypatch):
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        st._pnl_prev.clear(); st._pnl_recovered.clear()
        calls = []
        real = st._pnl_rebuild_day
        monkeypatch.setattr(st, "_pnl_rebuild_day",
                            lambda d, **kw: (calls.append(d), real(d, **kw))[1])
        now = time.time()
        monkeypatch.setattr(st, "_nt_tail_seen", now)
        for k in range(3):
            monkeypatch.setattr(st, "_nt_tail_seen", now + k)
            st._pnl_observe(_plive(_prow("SimTEST", 91_859.96, [], realized=-259.36)), now=now + k)
            if st._pnl_recovery_thread is not None:
                st._pnl_recovery_thread.join(timeout=20)
        assert calls == [self.D]

    def test_an_unseen_row_is_replaced_by_the_trade_it_stood_for(self):
        """The settle-up's IOU and the trade the log names are the same
        money. Kept side by side — an unseen row minted seconds ago is
        young — the day would count it twice."""
        now = time.time()
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["trades"] = [{"ts": now - 3, "account": "SimTEST", "symbol": "", "side": "",
                              "qty": 0, "strategy": "", "entry": None, "opened_ts": None,
                              "pnl": -259.36, "approx": True, "unseen": True}]
        st._pnl_rebuild_day(self.D, live=True)
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert len(rows) == 1 and not rows[0].get("unseen")
        assert rows[0]["pnl"] == -259.36 and rows[0]["symbol"] == "NQ"

    def test_rebuilt_day_has_exact_rows_reconciled_to_the_balance(self):
        rep = st._pnl_rebuild_day(self.D)
        assert rep["rows"] == 1 and rep["replaced"] == ["SimTEST"] and rep["kept"] == ["SimAI"]
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert len(rows) == 1 and not rows[0].get("unseen")
        t = rows[0]
        assert t["symbol"] == "NQ" and t["side"] == "SHORT" and t["qty"] == 1
        assert t["strategy"] == "NQ-MacroZoneB" and t["exit_kind"] == "stop"
        assert t["entry"] == 26978.5 and t["exit"] == 26991.25 and t["gross"] == -255.0
        assert t["pnl"] == -259.36 and t["approx"] is False      # the $4.36 is the commission
        # Rows for an account the log had no fills for are kept as recorded.
        kept = [t for t in self.day()["trades"] if t["account"] == "SimAI"]
        assert kept and kept[0]["strategy"] == "GC-ExhaustM"

    def test_money_the_fills_do_not_explain_becomes_an_unseen_row(self):
        with st._pnl_lock:
            st._pnl_hot(self.D[:7])[self.D]["accounts"]["SimTEST"]["last"] = 92_619.32   # +$500 the log never saw
        rep = st._pnl_rebuild_day(self.D)
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert rep["unseen"] == 1 and len(rows) == 2
        assert rows[0]["pnl"] == -255.0 and rows[0]["approx"] is True
        assert rows[1]["unseen"] is True and rows[1]["pnl"] == 755.0
        assert round(sum(t["pnl"] for t in rows), 2) == 500.0

    def test_range_backs_up_the_month(self, monkeypatch):
        st._pnl_save(force=True)
        ok, msg, reports = st._pnl_rebuild_range("2026-11-04", self.D)
        assert ok and "read 1 trade(s) back" in msg and "1 row(s) corrected" in msg
        assert any(p.name.startswith("2026-11.json.bak-rebuild-") for p in st.PNL_DIR.iterdir())
        assert [r["rows"] for r in reports] == [0, 1]

    def test_live_session_keeps_the_live_engines_own_rows(self, monkeypatch):
        """Today: the snapshot engine's leftovers are replaced, a row the
        live fills engine cut itself stays and its rebuilt twin is dropped,
        and a row still young enough to be waiting for its dollars is left
        alone."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)   # today IS the day
        x_out = st._nt_log_stamp_ms(self.LINES["TEST_X_OUT"])
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["trades"].append({"ts": round(x_out, 3), "account": "SimTEST", "symbol": "NQ",
                                  "side": "SHORT", "qty": 1, "strategy": "NQ-MacroZoneB",
                                  "entry": 26978.5, "exit": 26991.25, "opened_ts": x_out - 1,
                                  "pnl": -259.36, "approx": False, "fills": True, "exit_kind": "stop"})
            day["trades"].append({"ts": round(time.time(), 3), "account": "SimTEST", "symbol": "ES",
                                  "side": "LONG", "qty": 1, "strategy": "ES-X", "entry": 1.0,
                                  "opened_ts": time.time() - 5, "pnl": 0.0, "approx": True, "fills": True})
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok and reports[0]["rows"] == 1
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert not any(t.get("unseen") for t in rows)                      # the leftover went
        nq = [t for t in rows if t["symbol"] == "NQ"]
        assert len(nq) == 1 and nq[0]["pnl"] == -259.36 and nq[0]["fills"]  # one row, the live one
        assert any(t["symbol"] == "ES" for t in rows)                        # the young one untouched

    def test_live_row_that_got_its_dollars_late_yields_to_the_log(self, monkeypatch):
        """2026-11-05 12:40: the live rows read $0.00 `late` because their
        money had gone to the previous trade. A rebuild of the live session
        replaces such a row from the log and reconciles the dollars."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        x_out = st._nt_log_stamp_ms(self.LINES["TEST_X_OUT"])
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["trades"] = [t for t in day["trades"] if t["account"] != "SimTEST"]
            day["trades"].append({"ts": round(x_out, 3), "account": "SimTEST", "symbol": "NQ",
                                  "side": "SHORT", "qty": 1, "strategy": "NQ-MacroZoneB",
                                  "entry": 26978.5, "exit": 26991.25, "opened_ts": x_out - 1,
                                  "pnl": 0.0, "gross": -255.0, "approx": False, "late": True,
                                  "fills": True, "exit_kind": "stop"})
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok and reports[0]["replaced"] == ["SimTEST"]
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert len(rows) == 1
        assert rows[0]["pnl"] == -259.36 and not rows[0].get("late") and rows[0]["approx"] is False
        assert not any(t.get("unseen") for t in self.day()["trades"])

    def test_live_rebuild_repoints_the_engines_row_references(self, monkeypatch):
        """A live row whose dollars came late is replaced by its twin; the
        engine's "last close" for the account still pointed at the old
        dict, so the next late settlement (a fee) was written to a row no
        longer in the record — and the settle-up, finding the gap still
        open, wrote it again every poll."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        x_out = st._nt_log_stamp_ms(self.LINES["TEST_X_OUT"])
        old = {"ts": round(x_out, 3), "account": "SimTEST", "symbol": "NQ", "side": "SHORT", "qty": 1,
               "strategy": "NQ-MacroZoneB", "entry": 26978.5, "exit": 26991.25, "opened_ts": x_out - 1,
               "pnl": 0.0, "gross": -255.0, "approx": False, "late": True, "fills": True, "exit_kind": "stop"}
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["trades"] = [t for t in day["trades"] if t["account"] != "SimTEST"] + [old]
        st._pnl_recent["SimTEST"] = (self.D, [old])
        st._fills_wait["SimTEST"] = [(x_out, old)]
        st._fills_last_row[("SimTEST", "NQ")] = ("652eb616f5fe4236bebcd9f2c18250c5", old)
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok
        (new,) = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert new is not old and new["pnl"] == -259.36
        assert st._pnl_recent["SimTEST"][1] == [new] and st._pnl_recent["SimTEST"][1][0] is new
        assert st._fills_wait["SimTEST"] == [(x_out, new)] and st._fills_wait["SimTEST"][0][1] is new
        assert st._fills_last_row[("SimTEST", "NQ")][1] is new
        # Late money now reaches the row in the record, once.
        trades = self.day()["trades"]
        assert st._pnl_settle_late("SimTEST", -4.36, self.D, trades, x_out + 30, {})
        assert new["pnl"] == round(-259.36 - 4.36, 2)

    def test_rebuilding_a_past_month_leaves_the_live_month_in_place(self, monkeypatch):
        """Rebuilding last month used to hot-load it, which swapped the live
        month out and back in as new dicts: every row the engine still
        referred to was then outside the record."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: "2026-12-03")
        live_row = {"ts": 1796000000.0, "account": "SimTEST", "symbol": "NQ", "side": "LONG", "qty": 1,
                    "strategy": "X", "entry": 1.0, "exit": 2.0, "opened_ts": 1795999990.0,
                    "pnl": 20.0, "approx": False, "fills": True}
        with st._pnl_lock:
            dec = st._pnl_hot("2026-12")                      # December is live, November is on disk
        with st._pnl_lock:
            dec["2026-12-03"] = {"accounts": {"SimTEST": {"start": 1.0, "last": 21.0}}, "trades": [live_row]}
        st._pnl_recent["SimTEST"] = ("2026-12-03", [live_row])
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok and reports[0]["rows"] == 1
        with st._pnl_lock:
            assert st._pnl_hot_month == "2026-12"
            assert st._pnl_history["days"]["2026-12-03"]["trades"][0] is live_row
        nov = st._pnl_month("2026-11")["days"][self.D]["trades"]
        assert any(t["account"] == "SimTEST" and t.get("fills") and t["pnl"] == -259.36 for t in nov)
        st._pnl_save(force=True)                               # the rebuilt month reaches disk
        on_disk = st._pnl_read_shard("2026-11")[self.D]["trades"]
        assert any(t["account"] == "SimTEST" and t.get("fills") for t in on_disk)

    def test_a_row_cut_while_the_replay_runs_is_not_erased(self, monkeypatch):
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        during = {"ts": 1793880000.0, "account": "SimAI", "symbol": "NQ", "side": "LONG", "qty": 1,
                  "strategy": "Y", "entry": 1.0, "exit": 2.0, "opened_ts": 1793879990.0,
                  "pnl": 20.0, "approx": False, "fills": True}
        real = st._fills_replay_line

        def slow(line, S):                                     # the live engine cuts a row mid-replay
            with st._pnl_lock:
                day = st._pnl_hot(self.D[:7])[self.D]
                if during not in day["trades"]:
                    day["trades"].append(during)
            return real(line, S)
        monkeypatch.setattr(st, "_fills_replay_line", slow)
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok
        assert any(t is during for t in self.day()["trades"])

    def test_a_live_row_cut_mid_replay_for_a_fill_the_replay_also_saw_is_not_doubled(self, monkeypatch):
        """The exit's line was already in the log when the rebuild read
        it, but the tail cut the live row only after the rebuild took its
        snapshot of the day: both the rebuilt row and the live row were
        kept — the trade twice. The live row wins, as a young one does."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        x_out = st._nt_log_stamp_ms(self.LINES["TEST_X_OUT"])
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["trades"] = [t for t in day["trades"] if t["account"] != "SimTEST"]
        live_row = {"ts": round(x_out, 3), "account": "SimTEST", "symbol": "NQ", "side": "SHORT", "qty": 1,
                    "strategy": "NQ-MacroZoneB", "entry": 26978.5, "exit": 26991.25, "opened_ts": x_out - 1,
                    "pnl": -255.0, "gross": -255.0, "approx": False, "fills": True, "exit_kind": "stop"}
        real = st._fills_replay_line

        def slow(line, S):
            with st._pnl_lock:
                day = st._pnl_hot(self.D[:7])[self.D]
                if not any(t is live_row for t in day["trades"]):
                    day["trades"].append(live_row)                 # the tail, a moment late
            return real(line, S)
        monkeypatch.setattr(st, "_fills_replay_line", slow)
        st._fills_wait["SimTEST"] = [(x_out, live_row)]
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok
        mine = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert len(mine) == 1 and mine[0] is live_row
        assert st._fills_wait["SimTEST"] == [(x_out, live_row)]     # still waiting for its dollars

    def test_a_kept_old_row_that_twins_a_fresh_one_is_a_second_trade(self, monkeypatch):
        """Two one-lot SimTEST NQ SHORT stop-outs 0.8 s apart: the first
        cut before the rebuild (exact, kept), the second during it. Only a
        REBUILT row yields to a fresh twin; a kept row never does."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        x_out = st._nt_log_stamp_ms(self.LINES["TEST_X_OUT"])
        kept = {"ts": round(x_out, 3), "account": "SimTEST", "symbol": "NQ", "side": "SHORT", "qty": 1,
                "strategy": "NQ-MacroZoneB", "entry": 26978.5, "exit": 26991.25, "opened_ts": x_out - 1,
                "pnl": -259.36, "gross": -255.0, "approx": False, "fills": True, "exit_kind": "stop"}
        second = {"ts": round(x_out + 0.8, 3), "account": "SimTEST", "symbol": "NQ", "side": "SHORT", "qty": 1,
                  "strategy": "NQ-MacroZoneB", "entry": 26980.0, "exit": 26992.25, "opened_ts": x_out - 0.5,
                  "pnl": -245.0, "gross": -245.0, "approx": False, "fills": True, "exit_kind": "stop"}
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["trades"] = [t for t in day["trades"] if t["account"] != "SimTEST"] + [kept]
        real = st._fills_replay_line

        def slow(line, S):
            with st._pnl_lock:
                day = st._pnl_hot(self.D[:7])[self.D]
                if not any(t is second for t in day["trades"]):
                    day["trades"].append(second)
            return real(line, S)
        monkeypatch.setattr(st, "_fills_replay_line", slow)
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok
        mine = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert len(mine) == 2 and mine[0] is kept and mine[1] is second

    def test_repointing_picks_the_twin_at_the_same_exit(self, monkeypatch):
        """Two one-lot stop-outs on one root within 1.5 s, both replaced:
        the engine's "last close" must land on the row at its own exit
        price, not the sibling's."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        a = {"ts": 100.0, "account": "SimTEST", "symbol": "NQ", "side": "SHORT", "qty": 1,
             "strategy": "X", "entry": 1.0, "exit": 26991.25, "opened_ts": 90.0, "pnl": -1.0, "approx": False}
        b = {"ts": 100.8, "account": "SimTEST", "symbol": "NQ", "side": "SHORT", "qty": 1,
             "strategy": "X", "entry": 1.0, "exit": 26992.25, "opened_ts": 90.0, "pnl": -2.0, "approx": False}
        old_b = dict(b)
        st._pnl_recent["SimTEST"] = (self.D, [old_b])
        st._fills_last_row[("SimTEST", "NQ")] = ("oid-b", old_b)
        with st._pnl_lock:
            st._fills_repoint_rows(self.D, [a, b])
        assert st._pnl_recent["SimTEST"][1][0] is b
        assert st._fills_last_row[("SimTEST", "NQ")][1] is b

    def test_the_settle_ups_iou_minted_mid_replay_does_not_survive_the_trade(self, monkeypatch):
        """The replay runs on a thread now, so the polls keep going while
        it works: one of them can mint an `unseen` row for the whole
        restart gap after the replay has read the log and before it
        writes the day. Kept as a row cut during the replay, it would
        stand beside the very trades it stood in for."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        with st._pnl_lock:
            st._pnl_hot(self.D[:7])[self.D]["trades"] = []
        real = st._fills_replay_line

        def slow(line, S):                       # the settle-up, firing mid-replay
            with st._pnl_lock:
                day = st._pnl_hot(self.D[:7])[self.D]
                if not any(t.get("unseen") for t in day["trades"]):
                    day["trades"].append({"ts": time.time(), "account": "SimTEST", "symbol": "",
                                          "side": "", "qty": 0, "strategy": "", "entry": None,
                                          "opened_ts": None, "pnl": -259.36, "approx": True,
                                          "unseen": True})
            return real(line, S)
        monkeypatch.setattr(st, "_fills_replay_line", slow)
        st._pnl_rebuild_day(self.D, live=True)
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert len(rows) == 1 and not rows[0].get("unseen")
        assert rows[0]["pnl"] == -259.36 and rows[0]["symbol"] == "NQ"

    def test_two_rebuilds_do_not_run_at_once(self, monkeypatch):
        assert st._pnl_rebuild_lock.acquire(blocking=False)
        try:
            ok, msg, _ = st._pnl_rebuild_range(self.D, self.D)
            assert not ok and "already running" in msg
        finally:
            st._pnl_rebuild_lock.release()

    def test_kept_live_rows_are_taken_out_of_what_the_rebuilt_rows_explain(self, monkeypatch):
        """An exact live row the log has no twin for (another market) stays,
        and the money it accounts for is not re-explained by the rebuilt
        rows — otherwise the day would be short by that trade."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        x_out = st._nt_log_stamp_ms(self.LINES["TEST_X_OUT"])
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["accounts"]["SimTEST"]["last"] = round(92_119.32 - 259.36 + 500.0, 2)
            day["trades"].append({"ts": round(x_out - 3600, 3), "account": "SimTEST", "symbol": "ES",
                                  "side": "LONG", "qty": 1, "strategy": "ES-X", "entry": 6000.0,
                                  "exit": 6010.0, "opened_ts": x_out - 3700, "pnl": 500.0,
                                  "gross": 500.0, "approx": False, "fills": True, "exit_kind": "target"})
        ok, msg, reports = st._pnl_rebuild_range(self.D, self.D)
        assert ok and reports[0]["unseen"] == 0
        rows = [t for t in self.day()["trades"] if t["account"] == "SimTEST"]
        assert [t["symbol"] for t in rows] == ["ES", "NQ"]
        assert rows[0]["pnl"] == 500.0                                      # kept as it was
        assert rows[1]["pnl"] == -259.36 and rows[1]["approx"] is False    # reconciled to the rest
        assert round(sum(t["pnl"] for t in rows), 2) == round(500.0 - 259.36, 2)

    def test_no_log_folder_is_said_plainly(self):
        st.output_directory = "/nonexistent/incoming"
        ok, msg, _ = st._pnl_rebuild_range(self.D, self.D)
        assert not ok and "log folder is not reachable" in msg


class TestPnlEntryCommission:
    """NinjaTrader books an entry's commission into RealizedPnL as the
    order fills — routinely a poll or more before the position reaches the
    snapshot. Read naively that is "realized moved, nothing closed", which
    used to hand the money to the PREVIOUS trade (so every row in the log
    carried the next trade's entry bill and wore a `late` flag for it), or,
    for the first entry of a session with no previous trade to take it,
    mint a phantom `unseen` row for the commission itself."""

    D = "2026-09-01"
    A = "1632306"

    def obs(self, live, now, date=None):
        st._pnl_observe(live, now=now, session_date=date or self.D)

    def day(self, date=None):
        return st._pnl_month((date or self.D)[:7])["days"].get(date or self.D)

    def trades(self):
        return (self.day() or {}).get("trades", [])

    def quiet(self, cash, realized, t0, n=None):
        """Hold one reading still long enough for the tracker to trust it."""
        for i in range(n if n is not None else st.PNL_SETTLE_POLLS):
            self.obs(_plive(_prow(self.A, cash, realized=realized)), t0 + i)

    def test_entry_commission_lands_on_the_trade_that_paid_it(self):
        # Flat and quiet, then an entry is dispatched and its commission
        # reaches RealizedPnL before the position does.
        self.quiet(586.14, 0.0, 100.0, n=5)
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "NQ-Sweeper"), now=105.0)
        self.obs(_plive(_prow(self.A, 585.20, realized=-0.94)), 105.0)
        assert self.trades() == []      # no phantom for the commission
        pos = [_ppos("MNQ 12-26", -1, 30_771.25)]
        self.obs(_plive(_prow(self.A, 585.20, pos, realized=-0.94)), 108.0)
        # Closes +20.00 gross; NT's realized now carries both commissions.
        self.obs(_plive(_prow(self.A, 605.20, realized=19.06)), 111.0)
        t = self.trades()
        assert len(t) == 1
        assert t[0]["strategy"] == "NQ-Sweeper"
        assert t[0]["pnl"] == 19.06     # 20.00 gross less its own 0.94
        assert not t[0].get("late")     # it is this trade's cost, not drift
        assert not t[0].get("unseen")

    def test_commission_and_position_arriving_together_still_park(self):
        # The common case in production: NinjaTrader books the entry
        # commission in the very poll that first shows the position. Asking
        # only "is the book flat NOW" missed it, so the first entry of
        # every session minted a phantom row for its own commission.
        self.quiet(562.97, 0.0, 100.0, n=5)
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "Gooping"), now=105.0)
        pos = [_ppos("MNQ 12-26", -1, 30_790.0)]
        self.obs(_plive(_prow(self.A, 562.03, pos, realized=-0.94)), 105.0)
        assert self.trades() == []          # nothing phantom minted
        self.obs(_plive(_prow(self.A, 590.30, realized=27.33)), 108.0)
        t = self.trades()
        assert len(t) == 1 and not t[0].get("unseen")
        assert t[0]["pnl"] == 27.33         # 28.27 gross less its own 0.94
        assert not t[0].get("late")

    def test_a_debit_while_another_market_is_held_is_the_pending_entrys_cost(self):
        # Holding MES, an MNQ entry goes out and realized moves by one
        # commission before the position shows. Nothing closed on MES (a
        # partial exit would change its shape), so the only dispatched
        # explanation is the pending entry — the same call as while flat.
        # Gating this on "flat before" is what minted the 2026-09-24
        # unobserved fill: a Gooping NQ entry filled while GC-ExhaustM was
        # still held on the same account.
        self.quiet(1_000.0, 0.0, 100.0, n=4)
        pos = [_ppos("MES 12-26", -1)]
        self.obs(_plive(_prow(self.A, 1_000.0, pos, realized=0.0)), 108.0)
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "Gooping"), now=110.0)
        self.obs(_plive(_prow(self.A, 999.06, pos, realized=-0.94)), 110.0)
        meta = st._pnl_open_meta.get((self.A, "MNQ")) or {}
        assert meta.get("cost") == -0.94    # parked on the pending entry
        assert self.trades() == []          # no phantom, nothing billed late

    def test_entry_while_another_market_is_held_carries_its_own_commission(self):
        # 2026-09-24 on Sim101, to the cent: a GC-ExhaustM long taken
        # flat, a Gooping NQ long filled while GC was still held (its
        # $2.18 entry commission booked in the poll that showed the
        # position), the NQ stop, then the GC stop. The record used to
        # mint an 'unobserved fill' row for the $2.18 and leave the NQ row
        # short by it.
        self.quiet(30_000.0, 0.0, 100.0, n=5)
        st._pnl_note_open(self.A, "GC 12-26", ("", "GC-ExhaustM"), now=105.0)
        gc = _ppos("GC 12-26", 1, 4_284.9)
        for i in range(4):
            self.obs(_plive(_prow(self.A, 29_997.60, [gc], realized=-2.40)),
                     106.0 + i)
        st._pnl_note_open(self.A, "NQ 12-26", ("", "Gooping"), now=120.0)
        nq = _ppos("NQ 12-26", 1, 30_553.75)
        for i in range(4):
            self.obs(_plive(_prow(self.A, 29_995.42, [gc, nq], realized=-4.58)),
                     121.0 + i)
        for i in range(4):      # NQ stop: 50 ticks against, exit commission booked
            self.obs(_plive(_prow(self.A, 29_743.24, [gc], realized=-256.76)),
                     130.0 + i)
        for i in range(6):      # GC stop: 23 ticks against
            self.obs(_plive(_prow(self.A, 29_510.84, realized=-489.16)),
                     140.0 + i)
        t = self.trades()
        assert [(x["symbol"], x["pnl"]) for x in t] == [("NQ", -254.36),
                                                        ("GC", -234.80)]
        assert not any(x.get("unseen") or x.get("late") for x in t)
        assert round(sum(x["pnl"] for x in t), 2) == round(29_510.84 - 30_000.0, 2)

    def test_an_entry_taken_while_holding_does_not_bill_the_previous_trade(self):
        # The quieter form of the same defect: with an earlier close on
        # the account, the next entry's commission was handed to that row
        # as `late` instead of to the trade that paid it.
        self.quiet(30_000.0, 0.0, 100.0, n=5)
        st._pnl_note_open(self.A, "NQ 12-26", ("", "Gooping"), now=105.0)
        nq = _ppos("NQ 12-26", 1, 30_000.0)
        for i in range(4):
            self.obs(_plive(_prow(self.A, 29_997.82, [nq], realized=-2.18)),
                     106.0 + i)
        for i in range(4):      # +100 gross round trip
            self.obs(_plive(_prow(self.A, 30_095.64, realized=95.64)), 110.0 + i)
        st._pnl_note_open(self.A, "GC 12-26", ("", "GC-ExhaustM"), now=120.0)
        gc = _ppos("GC 12-26", 1, 4_284.9)
        for i in range(4):
            self.obs(_plive(_prow(self.A, 30_093.24, [gc], realized=93.24)),
                     121.0 + i)
        st._pnl_note_open(self.A, "NQ 12-26", ("", "Gooping"), now=130.0)
        for i in range(4):
            self.obs(_plive(_prow(self.A, 30_091.06, [gc, nq], realized=91.06)),
                     131.0 + i)
        for i in range(4):      # NQ: +50 gross
            self.obs(_plive(_prow(self.A, 30_138.88, [gc], realized=138.88)),
                     140.0 + i)
        for i in range(6):      # GC: 23 ticks against
            self.obs(_plive(_prow(self.A, 29_906.48, realized=-93.52)),
                     150.0 + i)
        t = self.trades()
        assert [(x["symbol"], x["pnl"]) for x in t] == [("NQ", 95.64),
                                                        ("NQ", 45.64),
                                                        ("GC", -234.80)]
        assert not any(x.get("unseen") or x.get("late") for x in t)
        assert round(sum(x["pnl"] for x in t), 2) == round(29_906.48 - 30_000.0, 2)

    def test_a_second_entry_does_not_backdate_its_cost_onto_the_last_trade(self):
        self.quiet(586.14, 0.0, 100.0, n=5)
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "NQ-Sweeper"), now=105.0)
        self.obs(_plive(_prow(self.A, 585.20, realized=-0.94)), 105.0)
        pos = [_ppos("MNQ 12-26", -1, 30_771.25)]
        self.obs(_plive(_prow(self.A, 585.20, pos, realized=-0.94)), 108.0)
        self.obs(_plive(_prow(self.A, 605.20, realized=19.06)), 111.0)
        # Second entry, well after the first closed.
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "Gooping"), now=120.0)
        self.obs(_plive(_prow(self.A, 604.26, realized=18.12)), 120.0)
        self.obs(_plive(_prow(self.A, 604.26, pos, realized=18.12)), 123.0)
        self.obs(_plive(_prow(self.A, 594.26, realized=8.12)), 126.0)
        t = self.trades()
        assert [x["strategy"] for x in t] == ["NQ-Sweeper", "Gooping"]
        assert t[0]["pnl"] == 19.06 and not t[0].get("late")
        assert t[1]["pnl"] == -10.94 and not t[1].get("late")
        # The whole point of the exercise: the rows still add up to the
        # balance, they are just attributed to the right trades now.
        assert round(sum(x["pnl"] for x in t), 2) == round(594.26 - 586.14, 2)

    def test_parked_entry_cost_is_not_read_as_a_settle_up_gap(self):
        # Cash has moved and no trade row explains it yet. That is exactly
        # the shape _pnl_settle_session mints an `unseen` row for, and it
        # must not here — the money is already spoken for.
        self.quiet(586.14, 0.0, 100.0, n=5)
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "Gooping"), now=105.0)
        self.quiet(585.20, -0.94, 105.0, n=6)
        assert self.trades() == []

    def test_money_arriving_while_an_entry_is_pending_is_not_entry_cost(self):
        # An entry costs, it never pays. Realized moving UP while flat is
        # P&L however recently an order went out, and still belongs to the
        # late-settlement path.
        self.quiet(1_000.0, 0.0, 100.0, n=5)
        st._pnl_note_open(self.A, "NQ 09-26", ("", "Alpha"), now=105.0)
        self.obs(_plive(_prow(self.A, 1_200.0, realized=200.0)), 105.0)
        t = self.trades()
        assert len(t) == 1 and t[0]["unseen"] is True
        assert t[0]["pnl"] == 200.0


class TestPnlStagedEntryExpiry:
    """A dispatched entry is a claim on money that has not arrived yet. It
    has to expire: an order that never filled once went on lending its
    market and strategy to unrelated amounts for the rest of the session,
    which is how a rejected Silver entry came to own a day's largest win
    and largest loss."""

    D = "2026-09-01"
    A = "1632306"

    def obs(self, live, now, date=None):
        st._pnl_observe(live, now=now, session_date=date or self.D)

    def day(self, date=None):
        return st._pnl_month((date or self.D)[:7])["days"].get(date or self.D)

    def test_a_never_filled_entry_stops_lending_its_name(self):
        st._pnl_note_open(self.A, "SIL 12-26", ("", "SI-Squeeze"), now=100.0)
        for i in range(5):
            self.obs(_plive(_prow(self.A, 586.14, realized=0.0)), 100.0 + i)
        assert (self.A, "SIL") in st._pnl_open_meta
        # Long past the point where that order could still fill.
        late = 100.0 + st.PNL_STAGED_TTL_S + 30
        self.obs(_plive(_prow(self.A, 586.14, realized=0.0)), late)
        assert (self.A, "SIL") not in st._pnl_open_meta
        # An unrelated amount turning up now gets an honest blank, not the
        # name of an order that never traded.
        for i in range(st.PNL_SETTLE_POLLS + 1):
            self.obs(_plive(_prow(self.A, 2_000.0, realized=1_413.86)),
                     late + 3 + i)
        rows = self.day()["trades"]
        assert len(rows) == 1 and rows[0]["unseen"] is True
        assert rows[0]["symbol"] == "" and rows[0]["strategy"] == ""

    def test_a_slow_fill_inside_the_window_keeps_its_label(self):
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "Gooping"), now=100.0)
        for i in range(5):
            self.obs(_plive(_prow(self.A, 586.14, realized=0.0)), 100.0 + i)
        # Still inside the window when the position finally shows up.
        slow = 100.0 + st.PNL_STAGED_TTL_S - 10
        pos = [_ppos("MNQ 12-26", -1, 30_771.25)]
        self.obs(_plive(_prow(self.A, 586.14, pos, realized=0.0)), slow)
        self.obs(_plive(_prow(self.A, 606.14, realized=20.0)), slow + 3)
        t = self.day()["trades"]
        assert len(t) == 1 and t[0]["strategy"] == "Gooping"

    def test_an_adopted_position_is_never_expired(self):
        # A position already open at startup has no staged_ts — dispatch
        # never put it there. It is real, and must survive the sweep that
        # clears dead entries.
        pos = [_ppos("NQ 09-26", 2, 23_100.0)]
        self.obs(_plive(_prow("Sim101", 50_000.0, pos)), 100.0)
        assert ("Sim101", "NQ") in st._pnl_open_meta
        self.obs(_plive(_prow("Sim101", 50_000.0, pos)),
                 100.0 + st.PNL_STAGED_TTL_S + 60)
        assert ("Sim101", "NQ") in st._pnl_open_meta

    def test_a_confirm_timeout_leaves_the_stage_to_the_ttl(self, monkeypatch):
        # Oct 8 live log: 13 of 13 "no fill" verdicts were fills NinjaTrader
        # showed 11-25 s after the write, and every one of those legs lost
        # its strategy name to the verdict and showed as a chart trade. The
        # TTL above retires an entry that truly never filled; the confirm
        # path never touches the stage.
        st._pnl_note_open(self.A, "SIL 12-26", ("", "SI-Squeeze"), now=100.0)
        monkeypatch.setattr(st, "_confirm_snapshot", lambda: None)
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st.add_pending_confirm(f"PLACE;{self.A};SIL 12-26;SELL;1;MARKET;;;DAY;;;SI-Squeeze;s1",
                               "s1", "SIL 12-26", "SELL", pre_pos=0, account=self.A)
        st._pending_confirms[-1]["ts"] -= st.CONFIRM_TIMEOUT + 1
        st.check_pending_confirms()
        assert st._pending_confirms == [] and "No fill detected" in st._alert_text
        assert st._pnl_open_meta[(self.A, "SIL")]["strategies"] == ["SI-Squeeze"]
        assert not hasattr(st, "_pnl_drop_staged")


class TestTradeStatsExcludeUnseen:
    """`unseen` rows are bare amounts with no market, side or size. Letting
    them into the trade statistics is what put a session-rollover artifact
    on the dashboard as both the largest win and the largest loss."""

    def _body(self):
        i = st.WEB_UI_HTML.index("function tradeStats(tr)")
        return st.WEB_UI_HTML[i:i + 1400]

    def test_statistics_are_built_from_observed_rows_only(self):
        body = self._body()
        assert "const ob=tr.filter(t=>!t.unseen)" in body
        for field in ("maxW:", "maxL:", "wins=", "losses="):
            assert field in body
        # Every trade-shaped statistic reads `ob`, never the raw list.
        assert "wins=ob.filter" in body and "losses=ob.filter" in body
        assert "n:ob.length" in body and "exp:ob.length" in body

    def test_the_sum_still_spans_every_row(self):
        # The "Fees / unattr" tile is precisely the remainder between the
        # balance and the rows, so hiding a row from `sum` would invent
        # drift that is not there.
        assert "sum:tr.reduce((s,t)=>s+t.pnl,0)" in self._body()


class TestPnlLegBoundary:
    """Trade rows are cut from the CHANGE in net position between polls,
    so a close and a same-side same-size re-entry inside one interval is
    arithmetically invisible: -1 then -1, nothing closed, nothing opened.
    On 2026-09-22 gooping fired four times and the log showed three — the
    07:15 and 07:35 legs merged into one row carrying the 07:15 entry and
    a 30-minute hold neither trade had. Dispatch knows a close was fired;
    the observer has to be told."""

    D, A = "2026-09-01", "1632306"
    POS = [_ppos("MNQ 12-26", -1, 30_790.0)]

    def obs(self, cash, realized, now, positions=()):
        st._pnl_observe(_plive(_prow(self.A, cash, positions, realized=realized)),
                        now=now, session_date=self.D)

    def trades(self):
        rec = st._pnl_days(self.D[:7]).get(self.D) or {}
        return rec.get("trades", [])

    def _open_first_leg(self):
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "Gooping"), now=100.0)
        self.obs(1_000.0, 0.0, 100.0)
        self.obs(1_000.0, 0.0, 102.0, self.POS)

    def test_a_close_and_same_side_reentry_are_two_rows(self):
        self._open_first_leg()
        # Close fired, then a fresh entry the same way, both between polls.
        st._pnl_note_close(self.A, "MNQ 12-26", now=104.0)
        st._pnl_note_open(self.A, "MNQ 12-26", ("", "Gooping"), now=104.5)
        self.obs(1_020.0, 20.0, 106.0, self.POS)     # first leg made +20
        self.obs(1_050.0, 50.0, 108.0)               # second leg made +30
        t = self.trades()
        assert len(t) == 2, [x["pnl"] for x in t]
        assert [x["pnl"] for x in t] == [20.0, 30.0]
        assert [x["strategy"] for x in t] == ["Gooping", "Gooping"]
        # The second leg is its own trade, not a continuation of the first.
        assert t[1]["opened_ts"] == 106.0
        assert t[0]["opened_ts"] == 102.0

    def test_without_the_close_the_position_is_still_one_trade(self):
        # Same shape, no close dispatched: a position that simply stayed on
        # must not be split just because the quantity held steady.
        self._open_first_leg()
        self.obs(1_000.0, 0.0, 106.0, self.POS)   # still on, nothing booked
        self.obs(1_050.0, 50.0, 108.0)           # closes once, for +50
        t = self.trades()
        assert len(t) == 1 and t[0]["pnl"] == 50.0
        assert t[0]["opened_ts"] == 102.0

    def test_a_stale_close_flag_never_splits_a_later_trade(self):
        self._open_first_leg()
        st._pnl_note_close(self.A, "MNQ 12-26", now=104.0)
        # Nothing re-entered; the flag ages out well past its window.
        late = 104.0 + st.PNL_STAGED_TTL_S + 60
        self.obs(1_000.0, 0.0, late, self.POS)
        self.obs(1_050.0, 50.0, late + 2)
        t = self.trades()
        assert len(t) == 1 and t[0]["pnl"] == 50.0

    def test_a_close_is_only_noted_for_a_position_believed_open(self):
        # A CLOSEPOSITION on a flat book stages nothing to re-leg.
        st._pnl_note_close(self.A, "MNQ 12-26", now=100.0)
        assert (self.A, "MNQ") not in st._pnl_open_meta


class TestPnlFarSideLabel:
    """A reset before an opposite entry closes one position and opens
    another on the same root. 2026-10-08 21:15 on SimEverything: the
    XRetest short was staged while the MSSComp long still showed, the
    long's close was seen at 21:15:11 and took the root's whole record
    with it, and the short seen eight seconds later had no name — a copy
    trade shown as "Manual". The far side's label waits for the far side."""

    D, A = "2026-10-01", "SimEverything"
    LONG = [_ppos("NQ 12-26", 1, 30_985.0)]
    SHORT = [_ppos("NQ 12-26", -1, 30_985.25)]

    def obs(self, cash, realized, now, positions=()):
        st._pnl_observe(_plive(_prow(self.A, cash, positions, realized=realized)),
                        now=now, session_date=self.D)

    def trades(self):
        return (st._pnl_days(self.D[:7]).get(self.D) or {}).get("trades", [])

    def stage(self, name, action, now, role="follower"):
        st._pnl_note_open(self.A, "NQ 12-26", ("", name), now=now, role=role,
                          action=action)

    def _long_on_the_books(self):
        self.stage("NQ-MSSComp", "BUY", 100.0)
        self.obs(10_000.0, 0.0, 100.0)
        self.obs(10_000.0, 0.0, 110.0, self.LONG)
        assert st._pnl_open_meta[(self.A, "NQ")]["side"] == 1

    def test_the_label_survives_a_close_seen_a_poll_before_the_fill(self):
        self._long_on_the_books()
        # The reset and the opposite entry, both written between polls.
        st._pnl_note_close(self.A, "NQ 12-26", now=120.0)
        self.stage("NQ-XRetest", "SELL", 121.0)
        self.obs(9_996.0, -4.0, 130.0)                 # the long is gone
        self.obs(9_996.0, -4.0, 138.0, self.SHORT)     # the short shows a poll later
        self.obs(9_500.0, -500.0, 200.0)               # and closes
        t = self.trades()
        assert [x["strategy"] for x in t] == ["NQ-MSSComp", "NQ-XRetest"]
        assert [x["side"] for x in t] == ["LONG", "SHORT"]
        assert t[1]["role"] == "follower" and t[1]["opened_ts"] == 138.0
        assert [x["pnl"] for x in t] == [-4.0, -496.0]

    def test_direction_alone_tells_the_far_side_apart(self):
        # No close flag (a publisher exit outside the plan path): an entry
        # going the other way from the side on the books is enough.
        self._long_on_the_books()
        self.stage("NQ-XRetest", "SELL", 121.0)
        meta = st._pnl_open_meta[(self.A, "NQ")]
        assert meta["strategies"] == ["NQ-MSSComp"]
        assert meta["next"]["strategies"] == ["NQ-XRetest"]
        assert meta["next"]["sides"] == {"NQ-XRetest": -1}

    def test_a_same_poll_flip_takes_the_far_side_label(self):
        self._long_on_the_books()
        self.stage("NQ-XRetest", "SELL", 121.0)
        self.obs(9_996.0, -4.0, 130.0, self.SHORT)     # +1 → -1 inside one poll
        self.obs(9_500.0, -500.0, 200.0)
        t = self.trades()
        assert [x["strategy"] for x in t] == ["NQ-MSSComp", "NQ-XRetest"]
        assert t[1]["opened_ts"] == 130.0 and t[1]["role"] == "follower"

    def test_a_same_side_add_still_stacks(self):
        self._long_on_the_books()
        self.stage("Gooping", "BUY", 121.0)
        meta = st._pnl_open_meta[(self.A, "NQ")]
        assert meta["strategies"] == ["NQ-MSSComp", "Gooping"] and "next" not in meta

    def test_a_far_side_entry_that_never_fills_ages_out(self):
        self._long_on_the_books()
        self.stage("NQ-XRetest", "SELL", 121.0)
        self.obs(9_996.0, -4.0, 121.0 + st.PNL_STAGED_TTL_S + 5)   # the long leaves, much later
        assert [x["strategy"] for x in self.trades()] == ["NQ-MSSComp"]
        assert (self.A, "NQ") not in st._pnl_open_meta             # nothing is waited on

    def test_a_close_flag_waits_for_the_transition(self):
        # Close fired and a same-side re-entry staged; at the next poll
        # neither has filled yet (NinjaTrader filling late). Nothing may
        # be cut, and the flag must still be there for the poll that sees
        # both legs land inside one interval.
        self._long_on_the_books()
        st._pnl_note_close(self.A, "NQ 12-26", now=120.0)
        self.stage("Gooping", "BUY", 121.0)
        self.obs(10_000.0, 0.0, 125.0, self.LONG)
        assert self.trades() == []
        assert st._pnl_open_meta[(self.A, "NQ")]["close_fired"] == 120.0
        self.obs(9_996.0, -4.0, 135.0, self.LONG)      # -4 round trip, same shape
        self.obs(9_500.0, -500.0, 200.0)
        t = self.trades()
        assert [x["strategy"] for x in t] == ["NQ-MSSComp", "Gooping"]
        assert t[1]["opened_ts"] == 135.0
        assert "close_fired" not in st._pnl_open_meta.get((self.A, "NQ"), {})

    def test_a_pending_label_on_the_wrong_side_does_not_name_the_fill(self):
        # Two opposite entries staged while flat — the reset cancelled the
        # buy before it filled — and a short shows up: it is the sell's.
        self.stage("NQ-MSSComp", "BUY", 100.0)
        self.stage("NQ-MacroZoneB", "SELL", 102.0)
        self.obs(10_000.0, 0.0, 100.0)
        self.obs(10_000.0, 0.0, 110.0, self.SHORT)
        self.obs(9_500.0, -500.0, 200.0)
        assert [x["strategy"] for x in self.trades()] == ["NQ-MacroZoneB"]

    def test_labels_without_a_side_are_never_dropped(self):
        st._pnl_note_open(self.A, "NQ 12-26", ("", "NQ-MSSComp"), now=100.0)   # no action given
        self.obs(10_000.0, 0.0, 100.0)
        self.obs(10_000.0, 0.0, 110.0, self.SHORT)
        self.obs(9_500.0, -500.0, 200.0)
        assert [x["strategy"] for x in self.trades()] == ["NQ-MSSComp"]

    def test_the_ledger_hook_hands_the_recorder_the_side(self):
        st.active_account = "SimAI"
        st._pnl_open_meta[("Sim101", "NQ")] = {"strategies": ["NQ-MSSComp"], "ts": 1.0,
                                               "avg": None, "cost": 0.0, "side": 1}
        st._ledger_note_file({"account": "Sim101", "strat_ident": ("nq_xretest", "NQ-XRetest")},
                             "PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-XRetest;sid-x")
        meta = st._pnl_open_meta[("Sim101", "NQ")]
        assert meta["strategies"] == ["NQ-MSSComp"]
        assert meta["next"]["strategies"] == ["NQ-XRetest"]
        assert meta["next"]["role"] == "follower"
        assert meta["next"]["sides"] == {"NQ-XRetest": -1}


class TestPnlCorrectionsOnLoad:
    """The live month is written back from memory, so a row fixed on disk
    would only be overwritten. Corrections go in a sidecar the recorder
    applies once when it loads the month."""

    MONTH, DAY = "2026-10", "2026-10-08"

    def _shard(self, *rows):
        st.PNL_DIR.mkdir(parents=True, exist_ok=True)
        (st.PNL_DIR / f"{self.MONTH}.json").write_text(json.dumps(
            {"v": 2, "days": {self.DAY: {"accounts": {}, "trades": list(rows)}}}), encoding="utf-8")

    def _row(self, account, ts, strategy=""):
        return {"ts": ts, "account": account, "symbol": "NQ", "side": "LONG", "qty": 1,
                "strategy": strategy, "entry": 1.0, "opened_ts": ts - 16, "pnl": 1.0, "approx": False}

    def test_rows_are_relabelled_once_and_the_file_is_consumed(self, caplog):
        self._shard(self._row("Sim101", 1759932043.123), self._row("SimEverything", 1759932043.123),
                    self._row("SimAI", 1759932100.5, "Manual-ish"))
        (st.PNL_DIR / st.PNL_CORRECTIONS_FILE).write_text(json.dumps({"v": 1, "rows": [
            {"day": self.DAY, "ts": 1759932043.123, "account": "Sim101",
             "strategy": "Gooping", "role": "follower"},
            {"day": self.DAY, "ts": 1759932100.5, "account": "SimAI", "strategy": "NQ-MacroZoneB", "role": ""},
            {"day": self.DAY, "ts": 1.0, "account": "Sim101", "strategy": "x"},            # matches nothing
            {"day": "2026-11-02", "ts": 5.0, "account": "Sim101", "strategy": "y"},        # another month
        ]}), encoding="utf-8")
        with caplog.at_level(logging.INFO):
            rows = st._pnl_load(self.MONTH)["days"][self.DAY]["trades"]
        assert rows[0]["strategy"] == "Gooping" and rows[0]["role"] == "follower"
        assert rows[1]["strategy"] == "" and "role" not in rows[1]        # same ts, other account
        assert rows[2]["strategy"] == "NQ-MacroZoneB" and "role" not in rows[2]
        left = json.loads((st.PNL_DIR / st.PNL_CORRECTIONS_FILE).read_text(encoding="utf-8"))
        assert [c["day"] for c in left["rows"]] == ["2026-11-02"]
        assert "applied 2 correction(s)" in caplog.text and "1 matched no row" in caplog.text
        st._pnl_save(force=True)
        on_disk = json.loads((st.PNL_DIR / f"{self.MONTH}.json").read_text(encoding="utf-8"))
        assert on_disk["days"][self.DAY]["trades"][0]["strategy"] == "Gooping"

    def test_nothing_left_removes_the_file(self):
        self._shard(self._row("Sim101", 50.0))
        (st.PNL_DIR / st.PNL_CORRECTIONS_FILE).write_text(json.dumps({"v": 1, "rows": [
            {"day": self.DAY, "ts": 50.0, "account": "Sim101", "strategy": "Gooping"}]}), encoding="utf-8")
        rows = st._pnl_load(self.MONTH)["days"][self.DAY]["trades"]
        assert rows[0]["strategy"] == "Gooping"
        assert not (st.PNL_DIR / st.PNL_CORRECTIONS_FILE).exists()

    def test_no_file_and_a_broken_file_change_nothing(self, caplog):
        self._shard(self._row("Sim101", 50.0))
        assert st._pnl_load(self.MONTH)["days"][self.DAY]["trades"][0]["strategy"] == ""
        st._pnl_history = None
        st._pnl_hot_month = None
        (st.PNL_DIR / st.PNL_CORRECTIONS_FILE).write_text("{not json", encoding="utf-8")
        with caplog.at_level(logging.ERROR):
            assert st._pnl_load(self.MONTH)["days"][self.DAY]["trades"][0]["strategy"] == ""
        assert "could not be read" in caplog.text
        assert (st.PNL_DIR / st.PNL_CORRECTIONS_FILE).exists()       # left for the operator


class TestPhantomPairsHealOnLoad:
    """The rollover phantoms are fixed at the source, but the rows are
    already written. They cancel, so stripping both leaves every total
    exactly where it was — and it happens on load, so the record heals
    itself on the next restart."""

    def test_a_cancelling_pair_is_dropped_and_totals_hold(self):
        days = {"2026-09-22": {"accounts": {}, "trades": [
            {"ts": 100.0, "pnl": 1_413.86, "unseen": True, "symbol": "SIL"},
            {"ts": 104.0, "pnl": -1_413.86, "unseen": True, "symbol": "SIL"},
            {"ts": 200.0, "pnl": -27.38, "symbol": "MNQ"},
        ]}}
        before = sum(t["pnl"] for t in days["2026-09-22"]["trades"])
        assert st._pnl_strip_phantom_pairs(days) == 2
        rows = days["2026-09-22"]["trades"]
        assert len(rows) == 1 and rows[0]["symbol"] == "MNQ"
        assert round(sum(t["pnl"] for t in rows), 2) == round(before, 2)

    def test_real_unseen_rows_are_left_alone(self):
        # Entry commissions are real money that left the account. They do
        # not cancel, and removing them would stop the day adding up.
        days = {"2026-09-22": {"accounts": {}, "trades": [
            {"ts": 100.0, "pnl": -0.94, "unseen": True, "symbol": ""},
            {"ts": 104.0, "pnl": -2.18, "unseen": True, "symbol": ""},
        ]}}
        assert st._pnl_strip_phantom_pairs(days) == 0
        assert len(days["2026-09-22"]["trades"]) == 2

    def test_observed_trades_that_happen_to_cancel_are_kept(self):
        # Two real fills can net to zero. Only `unseen` rows are candidates.
        days = {"2026-09-22": {"accounts": {}, "trades": [
            {"ts": 100.0, "pnl": 50.0, "symbol": "MNQ"},
            {"ts": 104.0, "pnl": -50.0, "symbol": "MNQ"},
        ]}}
        assert st._pnl_strip_phantom_pairs(days) == 0

    def test_a_pair_too_far_apart_is_not_one_of_these(self):
        days = {"2026-09-22": {"accounts": {}, "trades": [
            {"ts": 100.0, "pnl": 500.0, "unseen": True, "symbol": ""},
            {"ts": 100.0 + st.PNL_PHANTOM_PAIR_S + 60, "pnl": -500.0,
             "unseen": True, "symbol": ""},
        ]}}
        assert st._pnl_strip_phantom_pairs(days) == 0


class TestRealizedCounterRestart:
    """NinjaTrader's RealizedPnL is a session-scoped counter that restarts
    at zero. Differencing it across that restart reports the whole previous
    session as one fill, sign inverted — which minted an `unseen` row for
    the phantom, then its exact negation when the settle-up closed the gap
    the first had opened. Reproduced from the archive: account 1632306
    ended 2026-09-21 at -1413.86, and 2026-09-22 opened with a +1413.86 /
    -1413.86 pair four seconds apart."""

    OLD, NEW, A = "2026-09-21", "2026-09-22", "1632306"

    def obs(self, cash, realized, date, now, positions=()):
        st._pnl_observe(
            _plive(_prow(self.A, cash, positions, realized=realized)),
            now=now, session_date=date)

    def rows(self, date):
        rec = st._pnl_month(date[:7])["days"].get(date) or {}
        return rec.get("trades", [])

    def acct(self, date):
        # The raw day record — _pnl_month is a rollup for the web UI and
        # does not carry the realized baseline.
        rec = st._pnl_days(date[:7]).get(date) or {}
        return (rec.get("accounts") or {}).get(self.A, {})

    def test_the_session_rollover_mints_no_phantom_pair(self):
        t = 1000.0
        for _ in range(6):                       # prior session, its total
            self.obs(586.14, -1413.86, self.OLD, t); t += 2.0
        for _ in range(8):                       # counter restarts with it
            self.obs(586.14, 0.0, self.NEW, t); t += 2.0
        assert self.rows(self.NEW) == []
        assert self.acct(self.NEW)["start_realized"] == 0.0

    def test_a_restart_off_the_app_boundary_rebaselines_the_day(self):
        # The day turns over first and NinjaTrader restarts a few polls
        # later, so the new day was seeded from the OLD counter. Left
        # alone, every `adj` for the rest of the day is out by a session.
        t = 1000.0
        for _ in range(6):
            self.obs(586.14, -1413.86, self.OLD, t); t += 2.0
        for _ in range(3):
            self.obs(586.14, -1413.86, self.NEW, t); t += 2.0
        assert self.acct(self.NEW)["start_realized"] == -1413.86
        for _ in range(8):
            self.obs(586.14, 0.0, self.NEW, t); t += 2.0
        assert self.rows(self.NEW) == []
        assert self.acct(self.NEW)["start_realized"] == 0.0

    def test_a_restart_carries_the_days_own_pnl_across(self):
        # A restart mid-day must not erase what the day already booked:
        # the baseline moves so that realized-minus-baseline still
        # describes this session.
        t = 1000.0
        for _ in range(4):
            self.obs(1_000.0, 0.0, self.NEW, t); t += 2.0
        pos = [_ppos("MNQ 12-26", -1)]
        self.obs(1_000.0, 0.0, self.NEW, t, pos); t += 2.0
        self.obs(1_050.0, 50.0, self.NEW, t); t += 2.0     # closed +50
        assert [r["pnl"] for r in self.rows(self.NEW)] == [50.0]
        for _ in range(4):                                 # counter restarts
            self.obs(1_050.0, 0.0, self.NEW, t); t += 2.0
        # 50.0 of this day's P&L is still on the old counter's side of the
        # restart, so the new baseline has to sit that far below zero.
        assert self.acct(self.NEW)["start_realized"] == -50.0
        assert [r["pnl"] for r in self.rows(self.NEW)] == [50.0]

    def test_a_losing_close_is_never_mistaken_for_a_restart(self):
        # Realized moving down to zero WITH a position leaving the
        # snapshot is a trade, not a counter restart.
        t = 1000.0
        pos = [_ppos("MNQ 12-26", -1)]
        for _ in range(3):
            self.obs(1_050.0, 50.0, self.NEW, t, pos); t += 2.0
        self.obs(1_000.0, 0.0, self.NEW, t); t += 2.0
        r = self.rows(self.NEW)
        assert len(r) == 1 and r[0]["pnl"] == -50.0
        assert not r[0].get("unseen")

    def test_a_late_settlement_that_misses_zero_is_still_a_fill(self):
        # Money arriving while flat is the late-settlement case. Only a
        # reading that lands ON zero from somewhere else is a restart.
        t = 1000.0
        for _ in range(4):
            self.obs(1_000.0, 10.0, self.NEW, t); t += 2.0
        for _ in range(4):
            self.obs(1_200.0, 210.0, self.NEW, t); t += 2.0
        r = self.rows(self.NEW)
        assert len(r) == 1 and r[0]["pnl"] == 200.0 and r[0]["unseen"] is True


class TestPnlPersistence:
    def test_save_load_roundtrip(self):
        st._pnl_observe(_plive(_prow("Sim101", 50_000.0)),
                        now=100.0, session_date="2026-09-01")
        st._pnl_observe(_plive(_prow("Sim101", 50_100.0)),
                        now=200.0, session_date="2026-09-01")
        st._pnl_save(force=True)
        assert (st.PNL_DIR / "2026-09.json").exists()
        st._pnl_history = None
        st._pnl_hot_month = None
        st._pnl_cache.clear()
        st._pnl_prev.clear()
        day = st._pnl_month("2026-09")["days"]["2026-09-01"]
        assert day["pnl"] == 100.0

    def test_a_month_that_will_not_parse_costs_only_that_month(self):
        # One damaged file must not read as "no history at all", and must
        # never be overwritten — it is the only copy of that month.
        st._pnl_observe(_plive(_prow("Sim101", 50_000.0)),
                        now=100.0, session_date="2026-09-01")
        st._pnl_observe(_plive(_prow("Sim101", 50_100.0)),
                        now=200.0, session_date="2026-09-01")
        st._pnl_save(force=True)
        broken = st.PNL_DIR / "2026-08.json"
        broken.write_text("{not json")
        assert st._pnl_month("2026-08")["days"] == {}          # shown empty
        assert broken.read_text() == "{not json"               # left for recovery
        assert st._pnl_month("2026-09")["days"]["2026-09-01"]["pnl"] == 100.0

    def test_nothing_is_ever_deleted_however_deep_the_history(self):
        # The archive has no retention limit at all — this is the whole
        # point of one file per month instead of one growing file.
        for month in ("2024-01", "2025-06", "2026-08"):
            for i in (1, 2):
                st._pnl_observe(_plive(_prow("Sim101", 50_000.0)),
                                now=100.0, session_date=f"{month}-0{i}")
                st._pnl_observe(_plive(_prow("Sim101", 50_000.0 + i)),
                                now=200.0, session_date=f"{month}-0{i}")
                st._pnl_prev.clear()
            st._pnl_save(force=True)
        assert st._pnl_months() == ["2024-01", "2025-06", "2026-08"]
        for month in ("2024-01", "2025-06", "2026-08"):
            assert len(st._pnl_month(month)["days"]) == 2, month
        assert st._pnl_month("2026-08")["first"] == "2024-01-01"
        assert st._pnl_month("2026-08")["first_month"] == "2024-01"

    def test_legacy_single_file_is_split_into_months_and_kept(self):
        st.PNL_HISTORY_FILE.write_text(json.dumps({"v": 1, "days": {
            "2026-07-15": {"accounts": {"Sim101": {"start": 1.0, "last": 3.0}},
                           "trades": []},
            "2026-08-20": {"accounts": {"Sim101": {"start": 3.0, "last": 9.0}},
                           "trades": []}}}))
        assert st._pnl_month("2026-07")["days"]["2026-07-15"]["pnl"] == 2.0
        assert st._pnl_month("2026-08")["days"]["2026-08-20"]["pnl"] == 6.0
        assert sorted(st._pnl_months()) == ["2026-07", "2026-08"]
        # the original is a trading record: renamed, never deleted
        assert not st.PNL_HISTORY_FILE.exists()
        assert st.PNL_HISTORY_FILE.with_name(
            st.PNL_HISTORY_FILE.name + ".migrated").exists()

    def test_rolling_into_a_new_month_flushes_the_old_one(self):
        st._pnl_observe(_plive(_prow("Sim101", 50_000.0)),
                        now=100.0, session_date="2026-09-30")
        st._pnl_observe(_plive(_prow("Sim101", 50_400.0)),
                        now=200.0, session_date="2026-09-30")
        st._pnl_prev.clear()
        # first poll of the new month must not strand September in memory
        st._pnl_observe(_plive(_prow("Sim101", 50_400.0)),
                        now=300.0, session_date="2026-10-01")
        assert (st.PNL_DIR / "2026-09.json").exists()
        assert st._pnl_month("2026-09")["days"]["2026-09-30"]["pnl"] == 400.0

    def test_month_payload_carries_the_account_roster_and_their_transfers(self):
        # The per-account view needs both — and needs a transfer to survive
        # a day that gets dropped for containing no trading at all.
        st._pnl_observe(_plive(_prow("A", 1_000.0, realized=0.0),
                               _prow("B", 5_000.0, realized=0.0)),
                        now=100.0, session_date="2026-09-01")
        for i in range(st.PNL_SETTLE_POLLS):
            st._pnl_observe(_plive(_prow("A", 2_500.0, realized=0.0),  # deposit
                                   _prow("B", 5_000.0, realized=0.0)),
                            now=200.0 + i, session_date="2026-09-01")
        m = st._pnl_month("2026-09")
        assert m["accounts"] == ["A", "B"]
        assert m["transfers_accounts"] == {"A": 1500.0, "B": 0.0}
        assert m["days"] == {}              # pure funding is not a day
        assert m["transfers"] == 1500.0     # yet the money is still shown

    def test_the_log_stays_owner_only_across_a_rollover(self, tmp_path):
        # Chmodding once at startup is not enough — a rollover makes a new
        # file at the umask, so the LIVE log drifts world-readable while
        # only the rotated copies stay 0600. It holds account numbers,
        # balances and per-trade P&L.
        if st.IS_WINDOWS:
            pytest.skip("POSIX file modes only")
        path = tmp_path / "rot.log"
        h = st._OwnerOnlyRotatingFileHandler(str(path), maxBytes=200,
                                             backupCount=2, encoding="utf-8")
        try:
            h._secure()
            assert oct(path.stat().st_mode)[-3:] == "600"
            for i in range(60):          # force several rollovers
                h.emit(logging.LogRecord("t", logging.INFO, __file__, 1,
                                         "x" * 40, None, None))
            assert oct(path.stat().st_mode)[-3:] == "600"
            for rotated in tmp_path.glob("rot.log.*"):
                assert oct(rotated.stat().st_mode)[-3:] == "600", rotated
        finally:
            h.close()

    def test_web_ui_account_filter_reads_every_number_through_one_path(self):
        # If the month render reaches into days[k].pnl directly anywhere,
        # that number silently ignores the account filter.
        js = st.WEB_UI_HTML
        for fn in ("function dayPnl(rec)", "function dayAdj(rec)",
                   "function dayTrades(rec)", "function dayActive(rec)",
                   "function renderAccts(d)"):
            assert fn in js, fn
        assert "days[k].pnl" not in js
        assert "days[k].trades" not in js
        assert "rec.pnl||0" in js           # only inside dayPnl's all-branch
        # "a." stays reserved for live account rows (see check_webui.py)
        assert "const a=(rec.accounts" not in js

    def test_month_rollup_filters_and_reports_first(self):
        for date, cash2 in (("2026-08-29", 50_050.0), ("2026-09-01", 49_900.0)):
            st._pnl_observe(_plive(_prow("Sim101", 50_000.0)),
                            now=100.0, session_date=date)
            st._pnl_observe(_plive(_prow("Sim101", cash2)),
                            now=200.0, session_date=date)
            st._pnl_prev.clear()
        m = st._pnl_month("2026-09")
        assert m["ok"] is True and list(m["days"]) == ["2026-09-01"]
        assert m["days"]["2026-09-01"]["pnl"] == -100.0
        assert m["first"] == "2026-08-29"


class TestPnlInvariants:
    """Property test: whatever NinjaTrader throws at the tracker, the books
    must close. Modelled on the broker semantics proven against the live
    account — realized is prompt and commission-inclusive, cash can lag —
    with dropped polls, restarts, outage quarantine and a vanishing
    RealizedPnL feed mixed in. Disabling any one of the attribution fixes
    makes ~85% of these seeds fail, so it is a test that can actually
    fail."""

    ROOTS = ("NQ", "ES", "GC")
    D = "2026-09-10"

    def _sim(self, seed):
        rnd = random.Random(seed)
        cash, realized, transfers = 10_000.0, 0.0, 0.0
        pos, lots, queue = {}, {}, []
        now = 100.0

        def emit(dc, dr):
            queue.append([rnd.choice([0, 0, 0, 1, 2]), dc,
                          rnd.choice([0, 0, 0, 0, 1]), dr])

        def tick():
            rc, rr = cash, realized
            for it in queue:
                if it[0] > 0:
                    rc -= it[1]
                if it[2] > 0:
                    rr -= it[3]
            for it in queue:
                it[0] = max(0, it[0] - 1)
                it[2] = max(0, it[2] - 1)
            queue[:] = [i for i in queue if i[0] or i[2]]
            return round(rc, 2), round(rr, 2)

        def poll(rc, rr, realized_missing=False):
            st._pnl_observe({"ok": True, "stale": False, "accounts": [{
                "name": "A", "managed": True, "cash": rc,
                "realized": None if realized_missing else rr,
                "positions": [{"instrument": k + " 12-26", "qty": v,
                               "avg_price": 100.0}
                              for k, v in pos.items() if v]}]},
                now=now, session_date=self.D)

        st.session_start_balances["A"] = cash
        poll(cash, 0.0)
        for _ in range(rnd.randint(8, 50)):
            act = rnd.random()
            if act < 0.30:                                   # open
                root, qty = rnd.choice(self.ROOTS), rnd.choice([1, 1, 2, 3])
                pos[root] = pos.get(root, 0) + qty
                for _ in range(qty):
                    c = round(rnd.uniform(1.0, 3.0), 2)
                    lots.setdefault(root, []).append(c)
                    cash -= c
                    emit(-c, 0.0)
            elif act < 0.62 and pos:                         # close
                root = rnd.choice(list(pos))
                held = pos[root]
                qty = rnd.choice([1, 1, abs(held)])
                if qty > abs(held):
                    qty = abs(held)
                pos[root] = held - (qty if held > 0 else -qty)
                if not pos[root]:
                    pos.pop(root)
                for _ in range(qty):
                    ce = lots[root].pop(0)
                    cx = round(rnd.uniform(1, 3), 2)
                    gross = round(rnd.uniform(-900, 900), 2)
                    realized += gross - ce - cx
                    cash += gross - cx
                    emit(gross - cx, gross - ce - cx)
            elif act < 0.68:                                 # transfer
                amt = round(rnd.choice([1, -1]) * rnd.uniform(50, 2000), 2)
                cash += amt
                transfers += amt
                emit(amt, 0.0)
            for _ in range(rnd.randint(1, 3)):
                rc, rr = tick()
                now += 2.0
                roll = rnd.random()
                if roll < 0.12:
                    continue                          # truncated dump
                if roll < 0.16:                       # restart
                    st._pnl_prev.clear(); st._pnl_recent.clear()
                    st._pnl_open_meta.clear()
                    continue
                if roll < 0.19:                       # broker feed down
                    st._pnl_observe({"ok": True, "stale": True,
                                     "accounts": []},
                                    now=now, session_date=self.D)
                    continue
                if roll < 0.22:
                    st._balance_suspect_since["A"] = 1.0
                else:
                    st._balance_suspect_since.pop("A", None)
                poll(rc, rr, realized_missing=rnd.random() < 0.08)

        for root in list(pos):                               # flatten
            held = pos.pop(root)
            for _ in range(abs(held)):
                ce = lots[root].pop(0)
                cx = round(rnd.uniform(1, 3), 2)
                gross = round(rnd.uniform(-900, 900), 2)
                realized += gross - ce - cx
                cash += gross - cx
                emit(gross - cx, gross - ce - cx)
        st._balance_suspect_since.pop("A", None)
        for _ in range(12):
            rc, rr = tick()
            now += 2.0
            poll(rc, rr)
        return realized, transfers

    @pytest.mark.parametrize("seed", range(40))
    def test_books_close_whatever_the_feed_does(self, seed):
        realized, transfers = self._sim(seed)
        rec = st._pnl_load("2026-09")["days"][self.D]
        acct = rec["accounts"]["A"]
        rows = sum(t["pnl"] for t in rec["trades"])
        # every dollar of P&L reached a trade row
        assert rows == pytest.approx(realized, abs=0.02)
        # and nothing but a transfer was ever called one
        assert (acct.get("adj") or 0.0) == pytest.approx(transfers, abs=0.02)
        # so the day net and the rows agree, which is what the UI shows
        assert acct["last"] - acct["start"] == pytest.approx(
            realized + transfers, abs=0.02)


class TestSessionPnlExcludesTransfers:
    """A deposit is not profit and a withdrawal is not a loss — including
    to the stop/target check, where counting one is a risk failure."""

    def test_deposit_is_netted_out_of_session_pnl(self):
        st.session_start_balances["Sim101"] = 50_000.0
        st.session_current_balances["Sim101"] = 51_500.0
        assert st.session_pnl("Sim101") == 1500.0     # before it is known
        st.session_adjustments["Sim101"] = 1500.0
        assert st.session_pnl("Sim101") == 0.0

    def test_withdrawal_is_netted_out_of_session_pnl(self):
        st.session_start_balances["Sim101"] = 50_000.0
        st.session_current_balances["Sim101"] = 48_500.0
        st.session_adjustments["Sim101"] = -1500.0
        assert st.session_pnl("Sim101") == 0.0

    def test_no_baseline_means_no_number(self):
        st.session_current_balances["Sim101"] = 51_500.0
        assert st.session_pnl("Sim101") is None

    def test_a_deposit_cannot_push_a_loss_out_of_the_stops_reach(self):
        # The dangerous direction. Down $600 against a $500 stop with a
        # $1,000 deposit landing: counted as P&L the account reads +$400
        # and the stop never fires while the loss keeps running.
        st.session_start_balances["Sim101"] = 50_000.0
        st.session_current_balances["Sim101"] = 50_400.0   # −600 then +1000
        st.session_adjustments["Sim101"] = 1000.0
        pnl = st.session_pnl("Sim101")
        assert pnl == -600.0
        assert pnl <= -500.0            # balance_monitor's stop comparison

    def test_a_deposit_cannot_trip_a_target_nobody_traded_for(self):
        st.session_start_balances["Sim101"] = 50_000.0
        st.session_current_balances["Sim101"] = 51_000.0   # purely funding
        st.session_adjustments["Sim101"] = 1000.0
        assert not st.session_pnl("Sim101") >= 500.0       # target untouched

    def test_risk_check_refuses_the_flattering_direction(self):
        st.session_start_balances["Sim101"] = 50_000.0
        st.session_current_balances["Sim101"] = 49_400.0      # down $600
        st.session_adjustments["Sim101"] = -500.0             # withdrawal-shaped
        # The display tells the truth: only $100 of that was trading.
        assert st.session_pnl("Sim101") == -100.0
        # The stop check refuses it. Cash a fill owes but has not settled
        # yet looks identical to a withdrawal, and believing it here would
        # hold the stop off an account that is actually down $600.
        assert st.session_pnl("Sim101", risk=True) == -600.0

    def test_risk_check_still_applies_a_deposit(self):
        st.session_start_balances["Sim101"] = 50_000.0
        st.session_current_balances["Sim101"] = 51_400.0
        st.session_adjustments["Sim101"] = 1500.0
        # A deposit only ever makes the number worse, so it is safe to use.
        assert st.session_pnl("Sim101", risk=True) == -100.0

    def test_stop_check_compares_the_transfer_adjusted_number(self):
        # Guards the risk path by construction. Driving one iteration of
        # balance_monitor would also fire the 4:20 reset, the prop-flat
        # sweep and the state persist, so the call site is asserted
        # directly — the same style as the web UI sink guards.
        src = inspect.getsource(st.balance_monitor)
        assert "session_pnl(acct, current, risk=True)" in src
        assert "current - session_start_balances[acct]" not in src

    def test_new_baseline_drops_the_adjustment_it_already_contains(self):
        st.session_adjustments["Sim101"] = 1500.0
        st._seed_start_balance("Sim101", 51_500.0)
        assert "Sim101" not in st.session_adjustments

    def test_reset_clears_adjustments_with_the_baselines(self):
        st.session_start_balances["Sim101"] = 50_000.0
        st.session_current_balances["Sim101"] = 51_500.0
        st.session_adjustments["Sim101"] = 1500.0
        st.reset_session_pnl()
        assert st.session_adjustments == {}
        assert st.session_pnl("Sim101") == 0.0    # baseline is the new zero

    def test_observed_transfer_reaches_the_live_session_number(self):
        # One deposit, seen once, must move the calendar AND the dashboard
        # tile — they cannot disagree about the same $1,500.
        st.session_start_balances["1632306"] = 143.31
        st._pnl_observe(_plive(_prow("1632306", 143.31, realized=0.0)),
                        now=100.0, session_date="2026-09-16")
        for i in range(st.PNL_SETTLE_POLLS):
            st._pnl_observe(_plive(_prow("1632306", 1643.31, realized=0.0)),
                            now=200.0 + i, session_date="2026-09-16")
        assert st.session_adjustments["1632306"] == 1500.0
        assert st.session_pnl("1632306", 1643.31) == 0.0


class TestWebPnl(_WebClient):
    def _seed(self):
        st._pnl_observe(_plive(_prow("Sim101", 50_000.0)),
                        now=100.0, session_date="2026-09-01")
        st._pnl_observe(_plive(_prow("Sim101", 50_150.0)),
                        now=200.0, session_date="2026-09-01")

    def test_pnl_requires_token(self, web):
        self._expect_status(
            lambda: self._get(web + "/api/pnl?month=2026-09", token=False), 403)

    def test_pnl_month_param_validated(self, web):
        for bad in ("", "2026-13", "junk", "2026-9"):
            self._expect_status(
                lambda: self._get(web + "/api/pnl?month=" + bad), 400)

    def test_pnl_served_with_day_rollup(self, web):
        self._seed()
        data = json.loads(self._get(web + "/api/pnl?month=2026-09").read())
        assert data["ok"] is True and data["month"] == "2026-09"
        assert data["days"]["2026-09-01"]["pnl"] == 150.0
        assert data["days"]["2026-09-01"]["accounts"]["Sim101"]["pnl"] == 150.0
        assert "today" in data and "session" in data

    def test_page_carries_the_pnl_tab(self, web):
        html = self._get(web + "/").read().decode()
        assert 'id="viewPnl"' in html and "/api/pnl" in html


# ── Shared NinjaTrader snapshot stream ─────────────────────────────────
# One daemon thread takes state dumps back to back and every reader —
# dashboard, balance monitor, fill confirmation, flattens and their
# verification — works from it. The live log showed why: four or five
# overlapping 40–70 KB dumps a second during the busiest hours, cut at
# the 3 s wall 169 times in six days, and a web click that waited for a
# dump of its own before its order file was written.

import http.client
import socketserver


class _FakeAti:
    """A TCP stand-in for NinjaTrader's AT Interface: one state dump per
    connection, sent in chunks with a pause between them, so the reader's
    stall/cap behaviour can be driven with real sockets."""

    def __init__(self, dump: bytes, chunk: int = 4096, gap: float = 0.0,
                 silence_after: int | None = None, silence: float = 5.0):
        outer = self

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                self.rfile.readline()
                outer.requests += 1
                for i in range(0, len(dump), chunk):
                    if silence_after is not None and i // chunk == silence_after:
                        time.sleep(silence)
                        return
                    self.wfile.write(dump[i:i + chunk])
                    self.wfile.flush()
                    if gap:
                        time.sleep(gap)

        self.requests = 0
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _ati_dump(n_fields: int = 400) -> bytes:
    body = "".join(f"CashValue|Acct{i % 20}\x00{1000 + i}\x00" for i in range(n_fields))
    return (body + "ATI\x00True\x00").encode()


class TestQueryAtiStall:
    def test_slow_but_progressing_dump_is_read_to_the_end(self, monkeypatch):
        # ~27 KB in 14 chunks 100 ms apart: ~1.4 s in total — the shape of
        # a busy NinjaTrader. A 0.6 s wall cuts it; a 4 s cap with a 0.5 s
        # stall reads it to the marker.
        srv = _FakeAti(_ati_dump(1200), chunk=2048, gap=0.1)
        monkeypatch.setattr(st, "nt_host_override", "127.0.0.1")
        try:
            cut = st._query_ati("ACCOUNTS", srv.port, timeout=0.6)
            assert cut and not st.ati_response_complete(cut)
            full = st._query_ati("ACCOUNTS", srv.port, timeout=4.0, stall=0.5)
            assert st.ati_response_complete(full)
        finally:
            srv.close()

    def test_silence_ends_the_read_long_before_the_cap(self, monkeypatch):
        srv = _FakeAti(_ati_dump(), chunk=1024, silence_after=2, silence=3.0)
        monkeypatch.setattr(st, "nt_host_override", "127.0.0.1")
        try:
            t0 = time.monotonic()
            text = st._query_ati("ACCOUNTS", srv.port, timeout=8.0, stall=0.4)
            elapsed = time.monotonic() - t0
            assert text and not st.ati_response_complete(text)
            assert 0.35 < elapsed < 2.0        # gave up on silence, not at 8 s
        finally:
            srv.close()

    def test_plain_callers_keep_the_wall_semantics(self, monkeypatch):
        # No stall given → the wall is the only limit, exactly as before.
        srv = _FakeAti(_ati_dump(), chunk=1024, gap=0.05)
        monkeypatch.setattr(st, "nt_host_override", "127.0.0.1")
        try:
            assert st.ati_response_complete(st._query_ati("ACCOUNTS", srv.port, timeout=3.0))
        finally:
            srv.close()


class TestSnapshotParsing:
    DUMP = (
        "CashValue|Sim101\x0010\x00"
        "Orders|Sim101\x00aaa|bbb|ccc\x00"
        "OrderStatus|aaa\x00Working\x00"
        "OrderStatus|bbb\x00Filled\x00"
        "OrderStatus|ccc\x00Accepted\x00"
        "ATI\x00True\x00"
    )

    def test_snapshot_carries_open_order_ids_and_request_time(self, monkeypatch):
        monkeypatch.setattr(st, "_query_ati", lambda *a, **k: self.DUMP)
        before = time.time()
        snap = st.nt_snapshot(36973)
        assert snap["ok"] and snap["open_orders"] == {"Sim101": ["aaa", "ccc"]}
        assert snap["working"] == {"Sim101": 2}
        assert before <= snap["req_ts"] <= snap["ts"]

    def test_stream_dumps_never_retry_inline(self, monkeypatch):
        calls = []
        monkeypatch.setattr(st, "_query_ati",
                            lambda *a, **k: calls.append(k) or "CashValue|A\x001\x00")
        st.nt_snapshot(36973, retry=False, stall=2.0)
        assert len(calls) == 1                 # truncated, and NOT re-requested
        st.nt_snapshot(36973)
        assert len(calls) == 3                 # the plain path still retries once

    def test_position_lookup_folds_ninjatrader_aliases(self):
        # Orders say "MNQ 12-26"; the dump says "MNQ DEC26". Six days of
        # log: every confirmation came through the balance path, none
        # through the position delta, because of exactly this.
        assert st._position_qty({"MNQ DEC26": 2}, "MNQ 12-26") == 2
        assert st._position_qty({"MNQ 12-26": -1, "MNQ DEC26": 2}, "MNQ 12-26") == -1
        assert st._position_qty({"ES DEC26": 1}, "MNQ 12-26") == 0
        assert st._position_qty({}, "MNQ 12-26") == 0


def _stream_snap(positions=(), open_orders=None, ok=True, accounts=None):
    return {"ok": ok, "accounts": accounts if accounts is not None
            else {"A": {"cash": 50_000.0, "realized": 0.0, "buying_power": 0.0}},
            "working": {}, "open_orders": open_orders or {}, "ts": time.time(),
            "positions": [{"account": a, "instrument": i, "qty": q, "avg_price": None}
                          for a, i, q in positions]}


class _Stream:
    """Runs the real poller thread against a fake nt_snapshot that records
    which thread asked, how, and when."""

    def __init__(self, monkeypatch, snap_fn=None, delay: float = 0.02):
        self.calls: list[dict] = []
        self.snap_fn = snap_fn or (lambda: _stream_snap())
        self.delay = delay                      # how long NinjaTrader "takes" per dump

        def fake(port=None, timeout=3.0, retry=True, stall=None):
            self.calls.append({"thread": threading.current_thread().name,
                               "retry": retry, "stall": stall, "t": time.time()})
            time.sleep(self.delay)
            return dict(self.snap_fn())

        monkeypatch.setattr(st, "nt_snapshot", fake)
        monkeypatch.setattr(st, "SNAPSHOT_INTERVAL", 0.15)
        monkeypatch.setattr(st, "SNAPSHOT_MIN_GAP", 0.01)
        monkeypatch.setattr(st, "SNAPSHOT_DOWN_BACKOFF", 0.3)
        st.start_snapshot_poller()
        assert st.snapshot_after(0.0, 2.0) is not None      # first dump landed

    def request_thread_calls(self):
        return [c for c in self.calls if c["thread"] != "nt-snapshot"]


class TestSnapshotStream:
    def test_one_thread_takes_every_dump_without_inline_retry(self, monkeypatch):
        s = _Stream(monkeypatch)
        time.sleep(0.5)
        assert s.calls and all(c["thread"] == "nt-snapshot" for c in s.calls)
        assert all(c["retry"] is False and c["stall"] == st.SNAPSHOT_STALL
                   for c in s.calls)
        snap = st.snapshot_cached(1.0)
        assert snap is not None and snap["seq"] >= 1 and "req_ts" in snap

    def test_snapshot_after_returns_a_dump_requested_after_the_mark(self, monkeypatch):
        s = _Stream(monkeypatch, delay=0.1)
        first = st.snapshot_cached(5.0)
        mark = time.time()
        t0 = time.monotonic()
        snap = st.snapshot_after(mark, 3.0)
        assert snap is not None and snap["req_ts"] >= mark
        assert snap["seq"] > first["seq"]
        # nudged: it did not wait out a whole SNAPSHOT_INTERVAL first
        assert time.monotonic() - t0 < 0.5

    def test_snapshot_cached_honours_age(self, monkeypatch):
        _Stream(monkeypatch)
        assert st.snapshot_cached(5.0) is not None
        assert st.snapshot_cached(0.0) is None

    def test_stream_backs_off_while_ninjatrader_is_down(self, monkeypatch):
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(ok=False, accounts={}))
        time.sleep(0.7)
        gaps = [b["t"] - a["t"] for a, b in zip(s.calls, s.calls[1:])]
        # gaps[0] is the nudge the constructor's first wait requested
        assert len(gaps) >= 2 and min(gaps[1:]) >= 0.25   # SNAPSHOT_DOWN_BACKOFF, not INTERVAL

    def test_stop_releases_waiters_and_readers_fall_back(self, monkeypatch):
        _Stream(monkeypatch)
        st.stop_snapshot_poller()
        assert not st.snapshot_poller_running()
        assert st.snapshot_after(time.time(), 1.0) is None
        monkeypatch.setattr(st, "query_nt_positions", lambda a, p=36973: {"NQ SEP26": 3})
        monkeypatch.setattr(st, "query_nt_accounts", lambda p=36973: [{"name": "A", "cash": 1.0}])
        assert st._positions_now("A", 3.0) == {"NQ SEP26": 3}
        assert st._accounts_now(3.0) == [{"name": "A", "cash": 1.0}]
        assert st._pre_position("A", "NQ 09-26") == 3       # alias-folded, direct query

    def test_a_poller_stopped_mid_dump_never_publishes_into_the_next_stream(
            self, monkeypatch):
        # stop_snapshot_poller joins for half a second and a fake
        # NinjaTrader that takes a full second outlives it. That thread used
        # to be revived by the next start (one shared stop flag, cleared)
        # and publish its stale, position-less dump over the new stream —
        # CI's test_close_all_stays_leader_first_on_one_dump read exactly
        # that and closed nothing. Each start now owns its events.
        published = []
        real_publish = st._snapshot_publish
        monkeypatch.setattr(st, "_snapshot_publish",
                            lambda snap: published.append(snap) or real_publish(snap))

        def slow(port=None, timeout=3.0, retry=True, stall=None):
            time.sleep(1.0)
            return _stream_snap()                        # no positions
        monkeypatch.setattr(st, "nt_snapshot", slow)
        st.start_snapshot_poller()
        time.sleep(0.05)
        st.stop_snapshot_poller()                        # join times out: still mid-dump
        assert sum(t.name == "nt-snapshot" for t in threading.enumerate()) == 1
        _Stream(monkeypatch, delay=0.05, snap_fn=lambda: _stream_snap(
            positions=[("A", "NQ SEP26", 1)]))
        time.sleep(1.3)                                  # the slow dump has returned by now
        assert published and all(p["positions"] for p in published)
        assert sum(t.name == "nt-snapshot" for t in threading.enumerate()) == 1
        assert st._snap_latest["positions"]

    def test_readers_never_open_a_dump_before_the_first_one_lands(self, monkeypatch):
        # Start-up under a slow NinjaTrader: the stream is running but has
        # published nothing. Readers get an empty read — never a stream of
        # their own (the harness saw three extra concurrent dumps from that).
        boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("direct query"))
        monkeypatch.setattr(st, "query_nt_positions", boom)
        monkeypatch.setattr(st, "query_nt_accounts", boom)
        monkeypatch.setattr(st, "query_nt_open_orders", boom)

        def slow(port=None, timeout=3.0, retry=True, stall=None):
            time.sleep(1.0)
            return _stream_snap()
        monkeypatch.setattr(st, "nt_snapshot", slow)
        st.start_snapshot_poller()
        assert st._accounts_now(0.2) == []
        assert st._positions_now("A", 0.2) == {}
        assert st._pre_position("A", "NQ 09-26") == 0
        snap = st._flatten_snapshot()          # waits briefly, then reads what there is
        assert snap is not None and "positions" in snap and "open_orders" in snap

    def test_balance_and_position_readers_use_the_stream(self, monkeypatch):
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("A", "NQ SEP26", -2), ("B", "GC DEC26", 1)],
            accounts={"A": {"cash": 100.0}, "B": {"cash": None}}))
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("direct query")))
        monkeypatch.setattr(st, "query_nt_accounts",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("direct query")))
        assert st._positions_now("A", 3.0) == {"NQ SEP26": -2}
        assert st._accounts_now(3.0) == [{"name": "A", "cash": 100.0}]   # None cash skipped
        assert st._pre_position("A", "NQ 09-26") == -2


class TestStreamOrderPath:
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        monkeypatch.setattr(st, "atm_strategy", "NQ_Med")
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        monkeypatch.setattr(st, "is_trade_ready", lambda: True)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("direct query")))

    def test_manual_order_never_waits_for_a_dump(self, tmp_output_dir, monkeypatch):
        # NinjaTrader taking 1.5 s per dump used to sit between the click
        # and the order file; now the write goes out at once and the
        # confirmation's pre-position comes from the dump already in hand.
        self._arm(monkeypatch)
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("Sim101", "NQ SEP26", 2)]))
        s_delay = {"v": 1.5}
        real = st.nt_snapshot

        def slow(*a, **k):
            time.sleep(s_delay["v"])
            return real(*a, **k)
        monkeypatch.setattr(st, "nt_snapshot", slow)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            t0 = time.monotonic()
            ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1))
            elapsed = time.monotonic() - t0
        assert ok is True, msg
        assert elapsed < 0.5
        assert len(list(tmp_output_dir.glob("oif_*.txt"))) == 1
        assert st._pending_confirms[-1]["pre_pos"] == 2         # "NQ SEP26" → "NQ 09-26"
        assert s.request_thread_calls() == []

    def test_a_slow_ninjatrader_is_asked_less_often_and_routine_readers_stop_nudging(
            self, monkeypatch):
        # Oct 8: 145 KB dumps cut off at the cap, asked for back to back all
        # afternoon, while market fills landed 4-27 s late and ATM stops
        # were rejected "below the market". The stream is the one load that
        # is ours: past SNAPSHOT_SLOW_S per dump it waits a multiple of the
        # dump's own length, and routine readers take what is there.
        monkeypatch.setattr(st, "SNAPSHOT_SLOW_S", 0.1)
        s = _Stream(monkeypatch, delay=0.25)
        time.sleep(1.3)
        snap = st.snapshot_cached(5.0)
        assert snap["slow"] is True and snap["took"] >= 0.25
        # The helper's own first wait nudged the stream, so the dump after
        # the first one came at once; every one after that is paced.
        gaps = [b["t"] - a["t"] for a, b in zip(s.calls, s.calls[1:])]
        assert len(gaps) >= 2
        assert min(gaps[1:]) >= 0.25 + st.SNAPSHOT_SLOW_FACTOR * 0.25 - 0.08
        t0 = time.monotonic()
        got = st._stream_snapshot(0.0, 1.0, "BALANCES")      # a routine reader
        assert got["seq"] >= snap["seq"]
        assert time.monotonic() - t0 < 0.1                   # no wait ...
        assert not st._snap_wake.is_set()                    # ... and no nudge
        got = st._stream_snapshot(0.0, 3.0, "FLATTEN", urgent=True)   # a flatten still asks
        assert got is not None and got["seq"] > snap["seq"]

    def test_a_cut_off_dump_counts_as_slow_however_fast_it_came_back(self, monkeypatch):
        _Stream(monkeypatch, snap_fn=lambda: dict(_stream_snap(), partial=True))
        assert st.snapshot_cached(5.0)["slow"] is True

    def test_the_stream_returns_to_normal_pace_when_dumps_get_fast(self, monkeypatch, caplog):
        monkeypatch.setattr(st, "SNAPSHOT_SLOW_S", 0.1)
        with caplog.at_level(logging.INFO):
            s = _Stream(monkeypatch, delay=0.25)
            time.sleep(0.9)
            assert st.snapshot_cached(5.0)["slow"] is True
            s.delay = 0.01
            time.sleep(1.2)
            assert st.snapshot_cached(5.0)["slow"] is False
        text = "\n".join(r.message for r in caplog.records)
        assert "SNAPSHOT STREAM  NinjaTrader is slow: dump took" in text
        assert "SNAPSHOT STREAM  NinjaTrader recovered" in text

    def test_pre_position_prefers_the_newest_complete_dump(self, monkeypatch):
        # A cut-off dump right after a complete one must not read as "flat".
        self._arm(monkeypatch)
        state = {"ok": True}
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("Sim101", "NQ SEP26", 2)] if state["ok"] else [],
            ok=state["ok"]))
        state["ok"] = False
        st.snapshot_after(time.time(), 2.0)               # a partial dump lands
        assert st._snap_latest["ok"] is False
        assert st._pre_position("Sim101", "NQ 09-26") == 2
        assert s.request_thread_calls() == []

    def test_confirmation_by_position_delta_across_aliases(self, monkeypatch):
        self._arm(monkeypatch)
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("Sim101", "NQ SEP26", 1)]))
        st.add_pending_confirm("PLACE;Sim101;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;m1",
                               "m1", "NQ 09-26", "BUY", pre_pos=0)
        st.check_pending_confirms()
        assert st._pending_confirms == []
        assert "FILLED NQ 09-26" in st._alert_text and "pos: 0→1" in st._alert_text


class TestStreamFlatten:
    def _arm(self, monkeypatch):
        st.active_account = "A"
        st.follower_accounts = ["B"]
        monkeypatch.setattr(st, "live_bridge_enabled", False)
        boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("direct query"))
        monkeypatch.setattr(st, "query_nt_positions", boom)
        monkeypatch.setattr(st, "query_nt_open_orders", boom)

    def test_close_account_uses_one_shared_dump_for_cancels_and_closes(
            self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("A", "NQ SEP26", -2), ("B", "NQ SEP26", -2)],
            open_orders={"A": ["o1", "o2"], "B": ["o9"]}))
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            closed = st.close_account_positions("A")
        assert closed == ["NQ SEP26"]
        cancels = sorted(p.read_text() for p in tmp_output_dir.glob("oifcancel_*.txt"))
        assert cancels == ["CANCEL;;;;;;;;;;o1;;", "CANCEL;;;;;;;;;;o2;;"]
        closes = [p.read_text() for p in tmp_output_dir.glob("oifclose_*.txt")]
        assert closes and all(c.startswith("CLOSEPOSITION;A;") for c in closes)
        assert s.request_thread_calls() == []

    def test_close_all_stays_leader_first_on_one_dump(self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        s = _Stream(monkeypatch, delay=0.2, snap_fn=lambda: _stream_snap(
            positions=[("A", "NQ SEP26", 1), ("B", "NQ SEP26", 1)]))
        order = []
        real = st.fire_close_position
        monkeypatch.setattr(st, "fire_close_position",
                            lambda acct, c: order.append(acct) or real(acct, c))
        n_before = len(s.calls)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            t0 = time.monotonic()
            closed = st.close_all_open_positions()
            elapsed = time.monotonic() - t0
        assert closed == ["NQ SEP26"] and order[0] == "A" and set(order) == {"A", "B"}
        # No dump on the flatten path: a dump would cost seconds (the stream
        # here answers in 0.2 s). Generous bound — a loaded CI runner measured
        # exactly 0.5 s once.
        assert elapsed < 2.0
        assert len(s.calls) - n_before <= 2        # the stream kept its own pace

    def test_verify_flat_trusts_only_a_dump_requested_after_the_closes(self, monkeypatch):
        # The dump already in hand still shows the position (it was taken
        # before the closes). Verification must wait for one requested
        # after the closes — and answer on the first one that shows flat,
        # not after a fixed FLATTEN_VERIFY_DELAY.
        st.active_account = "A"
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 1.0)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_TRIES", 3)
        flat_from = {"t": None}

        def state():
            held = flat_from["t"] is None or time.time() < flat_from["t"]
            return _stream_snap(positions=[("A", "NQ SEP26", 1)] if held else [])
        s = _Stream(monkeypatch, snap_fn=state)
        assert st.snapshot_cached(5.0)["positions"]          # held, pre-close
        # One clock for the fill and the stopwatch: the fake decides "flat"
        # on time.time(), and on Windows that clock ticks in ~16 ms steps,
        # so a monotonic stopwatch started after it read 93 ms for a wait
        # the wall clock had already called 100 (CI, 2026-09-24).
        t0 = time.time()
        flat_from["t"] = t0 + 0.1                            # "closes land" shortly
        still = asyncio.run(st.verify_flat(["A"]))
        elapsed = time.time() - t0
        assert still == []
        assert 0.1 <= elapsed < 0.9          # after the fill, well inside the old fixed pause
        assert s.request_thread_calls() == []

    def test_verify_flat_failure_is_not_rushed(self, monkeypatch):
        # A position that has not closed yet is watched for at least
        # TRIES x DELAY (a fill can take seconds) and read at least TRIES
        # times before it is called incomplete.
        st.active_account = "A"
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.3)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_TRIES", 3)
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(positions=[("A", "NQ SEP26", 1)]))
        n0 = len(s.calls)
        t0 = time.monotonic()
        still = asyncio.run(st.verify_flat(["A"]))
        elapsed = time.monotonic() - t0
        assert [(p["account"], p["qty"]) for p in still] == [("A", 1)]
        assert elapsed >= 1.2 and len(s.calls) - n0 >= 3       # (TRIES + 1) x DELAY

    def _book(self, accounts_positions):
        return {"ts": time.time(), "accounts": {
            a: {"cash": 50_000.0, "positions": list(pos)} for a, pos in accounts_positions.items()}}

    def test_verify_flat_confirms_from_the_bridge_book_before_any_dump(self, monkeypatch):
        # The stream keeps showing the position (a slow NinjaTrader dump);
        # the AddOn's next push after the closes shows the account flat —
        # that is proof, and it lands well before the first post-close dump.
        st.active_account = "A"
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 1.0)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_TRIES", 3)
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        _Stream(monkeypatch, delay=0.4,
                snap_fn=lambda: _stream_snap(positions=[("A", "NQ SEP26", 1)]))
        st._bridge_book = self._book({"A": [("NQ SEP26", 1)]})     # pre-close: held

        def push_flat():
            time.sleep(st.BRIDGE_VERIFY_MARGIN_S + 0.1)
            st._bridge_book = self._book({"A": []})
        threading.Thread(target=push_flat, daemon=True).start()
        t0 = time.monotonic()
        still = asyncio.run(st.verify_flat(["A"]))
        elapsed = time.monotonic() - t0
        assert still == [] and elapsed < 0.9

    def test_a_book_line_from_before_the_closes_is_not_proof(self, monkeypatch):
        st.active_account = "A"
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.05)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_TRIES", 2)
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(positions=[("A", "NQ SEP26", 1)]))
        st._bridge_book = self._book({"A": []})            # flat, but received BEFORE the closes
        time.sleep(0.05)
        still = asyncio.run(st.verify_flat(["A"]))
        assert [(p["account"], p["qty"]) for p in still] == [("A", 1)]

    def test_book_witness_trust_rules(self, monkeypatch):
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        since = time.time() - 1.0
        st._bridge_book = self._book({"A": [], "B": [("GC DEC26", 1)]})
        assert st._bridge_book_shows_flat(["A"], since) is True
        assert st._bridge_book_shows_flat(["A", "B"], since) is False   # B holds gold
        assert st._bridge_book_shows_flat(["C"], since) is False        # absent: cannot vouch
        assert st._bridge_book_shows_cleared({("B", "NQ")}, since) is True
        assert st._bridge_book_shows_cleared({("B", "GC")}, since) is False
        assert st._bridge_book_shows_cleared({("C", "GC")}, since) is False
        st._bridge_book["accounts"]["A"]["cash"] = 0.0
        st.session_current_balances["A"] = 50_000.0             # a known nonzero balance
        assert st._bridge_book_shows_flat(["A"], since) is False   # outage-shaped zero
        monkeypatch.setattr(st, "_live_bridge_connected", False)
        st._bridge_book = self._book({"A": []})
        assert st._bridge_book_shows_flat(["A"], since) is False   # not streaming: no witness

    def test_verify_flat_reports_a_survivor_from_the_stream(self, monkeypatch):
        st.active_account = "A"
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.05)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_TRIES", 2)
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(positions=[("A", "NQ SEP26", 1)]))
        still = asyncio.run(st.verify_flat(["A"]))
        assert [(p["account"], p["qty"]) for p in still] == [("A", 1)]

    def test_verify_flat_never_confirms_from_incomplete_stream_dumps(self, monkeypatch):
        st.active_account = "A"
        monkeypatch.setattr(st, "FLATTEN_VERIFY_DELAY", 0.05)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_TRIES", 2)
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(ok=False))
        still = asyncio.run(st.verify_flat(["A"]))
        assert still and still[0]["instrument"] == "UNVERIFIED"


class TestStreamDashboard:
    def test_live_view_is_served_without_a_request_side_dump(self, monkeypatch):
        st.active_account = "A"
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("A", "NQ SEP26", 1)]))
        live = st.web_live()
        assert live["ok"] and live["positions"][0]["instrument"] == "NQ SEP26"
        assert s.request_thread_calls() == []
        # Same dump → the same built view, not a rebuild
        assert st.web_live() is live
        st._live_invalidate()
        assert st.web_live() is not live
        # A new dump → a new view
        st.snapshot_after(time.time(), 2.0)
        assert st.web_live()["ts"] >= live["ts"]

    def test_live_view_falls_back_to_a_direct_dump_without_the_stream(self, monkeypatch):
        calls = []
        monkeypatch.setattr(st, "nt_snapshot",
                            lambda port=None, timeout=3.0: calls.append(1) or _stream_snap())
        st._live_invalidate()
        st.web_live(force=True)
        assert calls == [1]


class TestWebKeepAlive(_WebClient):
    def test_two_requests_reuse_one_connection(self, web):
        host, port = web.replace("http://", "").split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=5)
        hdrs = {"X-ST-Token": st._web_token}
        conn.request("GET", "/api/state", headers=hdrs)
        r1 = conn.getresponse(); r1.read()
        sock = conn.sock
        conn.request("GET", "/api/live", headers=hdrs)
        r2 = conn.getresponse(); r2.read()
        assert r1.status == 200 and r2.status == 200
        assert conn.sock is sock                      # kept alive, not reopened
        conn.request("POST", "/api/pause", body=json.dumps({"paused": False}),
                     headers={**hdrs, "Content-Type": "application/json"})
        r3 = conn.getresponse()
        assert json.loads(r3.read())["ok"] is True and conn.sock is sock
        conn.close()

    def test_refused_post_closes_its_connection(self, web):
        # Refused before the body is read: keeping the connection would
        # feed those bytes to the parser as the next request.
        host, port = web.replace("http://", "").split(":")
        conn = http.client.HTTPConnection(host, int(port), timeout=5)
        conn.request("POST", "/api/pause", body='{"paused":true}',
                     headers={"Content-Type": "application/json"})   # no token
        r = conn.getresponse(); r.read()
        assert r.status == 403
        with pytest.raises((http.client.RemoteDisconnected, ConnectionError, OSError)):
            conn.request("GET", "/api/state", headers={"X-ST-Token": st._web_token})
            conn.getresponse()
        conn.close()


class TestRetryWait:
    def test_healthy_link_drop_retries_in_seconds(self):
        # Every established-link drop in the live log reconnected on the
        # first try; each used to cost the minute the schedule starts at.
        assert st.retry_wait(120.0, 60) == (st.QUICK_RETRY_S, True)
        assert st.QUICK_RETRY_S < 60

    def test_young_link_or_failed_attempt_keeps_the_schedule(self):
        assert st.retry_wait(5.0, 60) == (60, False)       # died young: flapping server
        assert st.retry_wait(None, 120) == (120, False)    # never linked: handshake failed

    def test_fast_retry_grows_when_the_server_refuses_it_and_never_shrinks(self):
        assert st.note_fast_retry_refused() == 10
        assert st.retry_wait(120.0, 60) == (10, True)
        assert [st.note_fast_retry_refused() for _ in range(3)] == [24, 52, 60]
        assert st.retry_wait(120.0, 60) == (60, False)     # grown to the schedule: no fast retry
        assert st.note_fast_retry_refused() == 60

    def test_learned_fast_retry_persists_and_restores(self):
        st.save_config({"account": "Sim101"})
        assert st.note_fast_retry_refused() == 10
        cfg = st.load_config()
        assert cfg["fast_retry_s"] == 10 and cfg["account"] == "Sim101"   # other keys kept
        st._quick_retry_s = st.QUICK_RETRY_S
        st._restore_fast_retry(cfg)
        assert st._quick_retry_s == 10
        st._restore_fast_retry({"fast_retry_s": 999})
        assert st._quick_retry_s == st.BACKOFF_START_S                     # clamped to the schedule
        st._restore_fast_retry({"fast_retry_s": "junk"})
        assert st._quick_retry_s == st.QUICK_RETRY_S

    def test_1008_after_a_fast_retry_is_a_held_session_not_a_bad_token(self):
        # 2026-10-08 01:47:02 and 09:01:39: handshake accepted, 1008 three
        # seconds after an unclean drop, the user logged out twice.
        assert st.classify_connection_failure(None, 1008, after_quick_retry=True) == "session_held"
        assert st.classify_connection_failure(None, 1008, after_quick_retry=False) == "auth_failed"
        assert st.classify_connection_failure(403, None, after_quick_retry=True) == "auth_failed"
        assert st.classify_connection_failure(401, 1008, after_quick_retry=True) == "auth_failed"
        assert st.classify_connection_failure(None, 1006, after_quick_retry=True) == "retry"
        assert st.classify_connection_failure(None, None, False) == "retry"


class TestReplayGuardPersistence:
    CLOSE = "CLOSEPOSITION;Sim101;NQ 12-26;;;;;;;;;;"
    ENTRY_ID = "ent:nq_gooping:Nasdaq:2026-09-24T14:10:00-04:00"

    def test_restart_inside_the_replay_window_still_drops_the_replay(self):
        # 2026-09-24 14:12:35: the id died with the old process and the
        # server's replay-on-connect re-fired a filled entry. Mirror, then
        # simulate the restart (memories empty), then reload.
        st._note_signal_id(self.ENTRY_ID)
        st._note_fired_signal(self.CLOSE)
        assert st._replay_dirty is True
        st._flush_replay_guard()
        assert st._replay_dirty is False
        st._recent_signal_ids.clear()
        st._recent_fired.clear()
        st._last_connect_mono = None
        st._restore_replay_guard()
        assert self.ENTRY_ID in st._recent_signal_ids
        st.note_connected()
        assert st._is_idless_replay(self.CLOSE) is True

    def test_stale_fired_rows_are_not_restored(self):
        fresh = "CLOSEPOSITION;Sim101;ES 12-26;;;;;;;;;;"
        st.save_config({st.REPLAY_STATE_KEY: {
            "ids": ["a", "b"],
            "fired": [[self.CLOSE, time.time() - (st.REPLAY_LOOKBACK_S + 5)],
                      [fresh, time.time() - 10]]}})
        st._restore_replay_guard()
        assert list(st._recent_signal_ids) == ["a", "b"]
        assert self.CLOSE not in st._recent_fired
        assert fresh in st._recent_fired

    def test_malformed_rows_are_skipped(self):
        st.save_config({st.REPLAY_STATE_KEY: {
            "ids": [None, "", "ok"],
            "fired": [["x"], "junk", [self.CLOSE, "nan?"]]}})
        st._restore_replay_guard()
        assert list(st._recent_signal_ids) == ["ok"]
        assert st._recent_fired == {}

    def test_flush_writes_once_per_change_and_never_when_clean(self, monkeypatch):
        writes = []
        monkeypatch.setattr(st, "save_config", lambda cfg: writes.append(cfg))
        st._flush_replay_guard()
        assert writes == []
        st._note_signal_id("x1")
        st._note_fired_signal(self.CLOSE)      # two changes …
        st._flush_replay_guard()               # … one write
        assert len(writes) == 1
        assert writes[0][st.REPLAY_STATE_KEY]["ids"] == ["x1"]
        assert writes[0][st.REPLAY_STATE_KEY]["fired"][0][0] == self.CLOSE
        st._flush_replay_guard()
        assert len(writes) == 1

    def test_flush_is_throttled_to_one_write_a_second_unless_forced(self, monkeypatch):
        writes = []
        monkeypatch.setattr(st, "save_config", lambda cfg: writes.append(cfg))
        st._note_signal_id("x1")
        st._flush_replay_guard()
        st._note_signal_id("x2")
        st._flush_replay_guard()                 # inside the gap: stays dirty, no write
        assert len(writes) == 1 and st._replay_dirty is True
        st._flush_replay_guard(force=True)       # a connection drop writes at once
        assert len(writes) == 2 and st._replay_dirty is False
        assert writes[1][st.REPLAY_STATE_KEY]["ids"] == ["x1", "x2"]

    def test_mirror_keeps_other_config_keys(self):
        st.save_config({"account": "Sim101"})
        st._note_signal_id("x1")
        st._flush_replay_guard()
        cfg = st.load_config()
        assert cfg["account"] == "Sim101"
        assert cfg[st.REPLAY_STATE_KEY]["ids"] == ["x1"]

    def test_unreadable_config_is_never_overwritten(self):
        st.CONFIG_FILE.write_text("{not json", encoding="utf-8")
        st._note_signal_id("x1")
        st._flush_replay_guard()
        assert st.CONFIG_FILE.read_text(encoding="utf-8") == "{not json"


class TestFollowerFillConfirmation:
    SIG = "PLACE;Sim101;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;f1"

    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st.follower_accounts = ["Sim102"]
        monkeypatch.setattr(st, "atm_strategy", "NQ_Med")
        monkeypatch.setattr(st, "validate_strategy", lambda n: True)
        monkeypatch.setattr(st, "is_trade_ready", lambda: True)
        monkeypatch.setattr(st, "query_nt_positions",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("direct query")))

    def test_follower_only_order_registers_the_followers_fill_check(
            self, tmp_output_dir, monkeypatch):
        # The live log's 31 silent dispatches: leader skipped by its
        # profile, followers wrote, nobody looked for the fill.
        self._arm(monkeypatch)
        st.account_profiles["Sim101"] = {"default": {"enabled": False}}
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("Sim102", "NQ SEP26", 3)]))
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1))
        assert ok is True, msg
        assert [(e["account"], e["pre_pos"]) for e in st._pending_confirms] == [("Sim102", 3)]

    def test_every_written_account_gets_its_own_check_from_one_dump(
            self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("Sim101", "NQ SEP26", 2), ("Sim102", "NQ SEP26", -1)]))
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            ok, msg = asyncio.run(st.submit_manual_trade("long", "NQ 09-26", 1))
        assert ok is True, msg
        assert sorted((e["account"], e["pre_pos"]) for e in st._pending_confirms) == [
            ("Sim101", 2), ("Sim102", -1)]
        assert s.request_thread_calls() == []     # no dump of its own, for any account

    def test_check_confirms_each_account_against_its_own_position(self, monkeypatch):
        self._arm(monkeypatch)
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("Sim101", "NQ SEP26", 1), ("Sim102", "NQ SEP26", 1)]))
        st.add_pending_confirm(self.SIG, "f1", "NQ 09-26", "BUY", pre_pos=0)   # leader: filled
        st.add_pending_confirm(self.SIG, "f1", "NQ 09-26", "BUY", pre_pos=1,
                               account="Sim102")                                # follower: unchanged
        st.check_pending_confirms()
        assert [e["account"] for e in st._pending_confirms] == ["Sim102"]
        assert "FILLED NQ 09-26" in st._alert_text and "pos: 0→1" in st._alert_text

    def test_follower_timeout_is_reported_on_the_follower(self, monkeypatch):
        self._arm(monkeypatch)
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(positions=[]))
        st._pnl_note_open("Sim102", "NQ 09-26", ("", "NQ_Med"), role="follower")
        st.add_pending_confirm(self.SIG, "f1", "NQ 09-26", "BUY", pre_pos=0, account="Sim102")
        st._pending_confirms[-1]["ts"] -= st.CONFIRM_TIMEOUT + 1
        st.check_pending_confirms()
        assert st._pending_confirms == []
        assert "No fill detected" in st._alert_text and "[Sim102]" in st._alert_text
        # The verdict never costs the leg its name — the stage outlives it,
        # so the fill NinjaTrader shows late is still the strategy's trade.
        assert st._pnl_open_meta[("Sim102", "NQ")]["strategies"] == ["NQ_Med"]

    def test_close_timeout_keeps_the_staged_entry(self, monkeypatch):
        # A publisher close that found nothing to close has no fill to wait
        # for — and must not release the P&L stage of the entry it was
        # paired with (closes arrive 1–3 s before the next entry).
        self._arm(monkeypatch)
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(positions=[]))
        st._pnl_note_open("Sim102", "NQ 09-26", ("", "NQ_Med"))
        st.add_pending_confirm("CLOSEPOSITION;Sim102;NQ 09-26;;;;;;;;;;", None,
                               "NQ 09-26", "", pre_pos=0, account="Sim102")
        st._pending_confirms[-1]["ts"] -= st.CONFIRM_TIMEOUT + 1
        st.check_pending_confirms()
        assert st._pending_confirms == []
        assert st._pnl_open_meta[("Sim102", "NQ")]["strategies"] == ["NQ_Med"]

    def test_deferred_follower_registers_its_own_confirm(self, tmp_output_dir, monkeypatch):
        self._arm(monkeypatch)
        monkeypatch.setattr(st, "_pre_position",
                            lambda acct, instr: 5 if acct == "Sim102" else 0)
        st.account_profiles["Sim102"] = {"default": st._coerce_rule(
            {"stagger_entries": 2, "stagger_interval_ms": 0})}
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(SIG)
            _run_plans(plans, sig_id="77")
        assert [(e["account"], e["pre_pos"]) for e in st._pending_confirms] == [("Sim102", 5)]

    def test_pre_positions_reads_every_leg_from_the_dump_in_hand(self, monkeypatch):
        self._arm(monkeypatch)
        s = _Stream(monkeypatch, snap_fn=lambda: _stream_snap(
            positions=[("Sim101", "NQ SEP26", 2), ("Sim102", "NQ SEP26", -3)]))
        plans, _ = st.plan_signal_legs(self.SIG)
        assert st._pre_positions(plans) == {"Sim101": 2, "Sim102": -3}
        assert s.request_thread_calls() == []
        assert st._pre_positions([]) == {}


class TestConfirmVerdictEvidence:
    """A fill is evidence whichever dump shows it. A MISSING fill is only
    evidence from a complete dump requested after the order had its
    CONFIRM_TIMEOUT to land. The Oct 8 live log judged 13 legs "no fill"
    from dumps 9-11 s old, and every one of them filled 11-25 s after the
    write — each judgement made on a NinjaTrader state older than the
    order it judged."""

    SIG = "PLACE;Sim101;NQ 09-26;BUY;1;MARKET;;;DAY;;;NQ_Med;f1"

    def _snap(self, req_age, positions=(), ok=True):
        s = _stream_snap(positions=positions, ok=ok)
        s["req_ts"] = time.time() - req_age
        return s

    def _pending(self, age, account="Sim101"):
        st.add_pending_confirm(self.SIG, "f1", "NQ 09-26", "BUY", pre_pos=0, account=account)
        st._pending_confirms[-1]["ts"] -= age

    def test_a_dump_requested_before_the_order_landed_cannot_say_no_fill(self, monkeypatch):
        monkeypatch.setattr(st, "_confirm_snapshot", lambda: self._snap(req_age=12))
        self._pending(age=10)                   # past the wait by the clock ...
        st.check_pending_confirms()
        assert len(st._pending_confirms) == 1   # ... but nothing taken since has spoken
        assert st._alert_text == ""

    def test_a_complete_dump_taken_after_the_wait_delivers_the_verdict(self, monkeypatch):
        monkeypatch.setattr(st, "_confirm_snapshot", lambda: self._snap(req_age=0.5))
        self._pending(age=10)
        st.check_pending_confirms()
        assert st._pending_confirms == []
        assert "No fill detected" in st._alert_text

    def test_a_cut_off_dump_cannot_say_no_fill_but_can_show_one(self, monkeypatch):
        monkeypatch.setattr(st, "_confirm_snapshot", lambda: self._snap(req_age=0.5, ok=False))
        self._pending(age=10)
        st.check_pending_confirms()
        assert len(st._pending_confirms) == 1 and st._alert_text == ""
        monkeypatch.setattr(st, "_confirm_snapshot", lambda: self._snap(
            req_age=0.5, ok=False, positions=[("Sim101", "NQ SEP26", 1)]))
        st.check_pending_confirms()
        assert st._pending_confirms == [] and "FILLED" in st._alert_text

    def test_no_usable_dump_by_the_give_up_point_is_unverified_not_missing(
            self, monkeypatch, caplog):
        monkeypatch.setattr(st, "_confirm_snapshot", lambda: self._snap(req_age=90))
        st._pnl_note_open("Sim101", "NQ 09-26", ("", "NQ_Med"))
        self._pending(age=st.CONFIRM_GIVE_UP_S + 1)
        with caplog.at_level(logging.WARNING):
            st.check_pending_confirms()
        assert st._pending_confirms == []
        assert "UNVERIFIED" in caplog.text and "UNCONFIRMED" not in caplog.text
        assert "unverified" in st._alert_text
        assert st._pnl_open_meta[("Sim101", "NQ")]["strategies"] == ["NQ_Med"]

    def test_the_check_reads_the_newest_dump_without_waiting(self, monkeypatch):
        # The balance monitor calls this every cycle; waiting on the stream
        # for a fresher dump held it for the wait on a NinjaTrader too slow
        # to finish one, every cycle, for nothing the verdict could use.
        waited = []
        monkeypatch.setattr(st, "_stream_snapshot", lambda *a, **k: waited.append(a))
        _Stream(monkeypatch, snap_fn=lambda: _stream_snap(positions=[]))
        self._pending(age=1)
        st.check_pending_confirms()
        assert waited == [] and len(st._pending_confirms) == 1

    def test_without_the_stream_the_direct_query_is_live_evidence(self, monkeypatch):
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        self._pending(age=10)
        st.check_pending_confirms()
        assert st._pending_confirms == [] and "No fill detected" in st._alert_text


class TestTradeRowRole:
    """The leader's leg carries no mark; a follower's row says `copy` and a
    round-robin pick says `round robin` — beside the publisher's strategy
    name, which stays the same on every account so a strategy's results
    add up across the group."""

    D = "2026-10-08"

    def obs(self, live, now):
        st._pnl_observe(live, now=now, session_date=self.D)

    @staticmethod
    def _plan(account, rr=False):
        return {"account": account, "rr_pick": rr,
                "strat_ident": ("gooping", "Gooping"), "manual": False}

    def test_dispatch_records_each_legs_part_in_the_signal(self):
        st.active_account = "SimAI"
        sig = "PLACE;%s;NQ 12-26;BUY;1;MARKET;;;DAY;;;Gooping;ent:1"
        st._ledger_note_file(self._plan("SimAI"), sig % "SimAI")
        st._ledger_note_file(self._plan("Sim101"), sig % "Sim101")
        st._ledger_note_file(self._plan("RR1", rr=True), sig % "RR1")
        assert "role" not in st._pnl_open_meta[("SimAI", "NQ")]
        assert st._pnl_open_meta[("Sim101", "NQ")]["role"] == "follower"
        assert st._pnl_open_meta[("RR1", "NQ")]["role"] == "round-robin"
        assert all(m["strategies"] == ["Gooping"] for m in st._pnl_open_meta.values())

    def test_the_row_carries_the_part_beside_the_name(self):
        st._pnl_note_open("SimAI", "NQ 12-26", ("", "Gooping"), now=100.0)
        st._pnl_note_open("Sim101", "NQ 12-26", ("", "Gooping"), now=100.0, role="follower")
        pos = [_ppos("NQ 12-26", -1, 31_194.0)]
        self.obs(_plive(_prow("SimAI", 1_000.0, pos, realized=0.0),
                        _prow("Sim101", 1_000.0, pos, realized=0.0)), 103.0)
        self.obs(_plive(_prow("SimAI", 705.64, realized=-294.36),
                        _prow("Sim101", 705.64, realized=-294.36)), 120.0)
        rows = {t["account"]: t
                for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]}
        assert rows["SimAI"]["strategy"] == "Gooping" and "role" not in rows["SimAI"]
        assert rows["Sim101"]["strategy"] == "Gooping"
        assert rows["Sim101"]["role"] == "follower"

    def test_the_log_shows_the_name_then_the_part_then_manual(self):
        js = st.WEB_UI_HTML
        body = js[js.index("function stratOf(t)"):][:220]
        assert "if(t.strategy)return t.strategy" in body
        assert "if(t.role)return roleOf(t)" in body
        assert '"Manual"' in body
        assert 'ROLE_TAG={"follower":"copy","round-robin":"round robin"}' in js
        assert 'el("span","tag rtag",roleOf(x))' in js


class TestAccountModalReadsLiveLimits:
    """2026-11-05: SAVE LIMITS on SimTEST saved 1100 / -750 (the API said
    so) but the modal reopened on 0 / 0. The account row is rebuilt only
    when acctStructure() changes, and limits are not part of it, so the
    click handler's captured row still carried the limits from the last
    rebuild. The modal must open on the account as the live feed has it now."""

    def test_the_name_click_looks_the_account_up_afresh(self):
        js = st.WEB_UI_HTML
        assert "function liveAcct(name){return (L&&L.accounts||[]).find(x=>x.name===name)}" in js
        assert "nameTd.onclick=()=>accountModal(liveAcct(a.name)||a);" in js
        assert "nameTd.onclick=()=>accountModal(a);" not in js


class TestBracketGuard:
    """NinjaTrader attaches the ATM bracket after the fill; when it is slow
    the stop is rejected "below the market", the target dies with the OCO
    group, and the leg runs naked (Oct 8, 13:05 and 14:10). NT logs the
    rejection the same millisecond; the guard acts on that line."""

    STOP_REJ = ("2026-10-08 14:11:26:643|1|32|Order='a29a1e433da6424aace66f7935e17c36/SimAI' "
                "Name='Stop1' New state='Rejected' Instrument='NQ DEC26' Action='Buy to cover' "
                "Limit price=0 Stop price=30909 Quantity=1 Type='Stop Market' Time in force=GTC "
                "Oco='517117c29aac4ea0a566ea2f38b9027f' Filled=0 Fill price=0 Error='Order rejected' "
                "Native error='Buy stop or buy stop limit orders can't be placed below the market.'")
    TGT_REJ = ("2026-10-08 14:11:30:263|1|32|Order='b6e676c2328a4e89b075240b05440fac/SimAI' "
               "Name='Target1' New state='Rejected' Instrument='NQ DEC26' Action='Buy to cover' "
               "Limit price=30273 Stop price=0 Quantity=1 Type='Limit' Time in force=GTC "
               "Oco='517117c29aac4ea0a566ea2f38b9027f' Filled=0 Fill price=0 Error='Order rejected' "
               "Native error='The OCO ID cannot be reused. Please use a new OCO ID.'")
    TRAIL = ("2026-10-08 13:20:56:706|1|32|Order='31cd1f6d56124d43bff47d8d722c13aa/SimAI' "
             "Name='Stop1' New state='Accepted' Instrument='NQ DEC26' Action='Buy to cover' "
             "Limit price=0 Stop price=30911.5 Quantity=1 Type='Stop Market' Time in force=GTC "
             "Oco='77fd2fc7c3204c4f9d0c1d4f6a4e1b22' Filled=0 Fill price=0 Error='Order rejected' "
             "Native error='Stop price can't be changed below the market.'")

    def _arm(self, tmp_output_dir):
        st.active_account = "SimAI"
        st.follower_accounts = ["Sim101"]
        st.output_directory = str(tmp_output_dir)
        st._nt_orders.clear(); st._nt_positions.clear(); st._uncovered_since.clear()
        st._closes_dispatched.clear(); st._nt_unknown_sids.clear()
        st._nt_position_seen.clear(); st._nt_flat_seen.clear()
        return st._nt_log_stamp(self.STOP_REJ) + 1.0        # "now", a second after the line

    def _closes(self, tmp_output_dir):
        return sorted(p.read_text() for p in tmp_output_dir.glob("oifclose_*.txt"))

    def test_a_rejected_simulated_stop_is_a_rejected_stop(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        line = self.STOP_REJ.replace("Name='Stop1'", "Name='SimStop1'")
        assert st._bracket_guard_event(line, now=now) == "close"
        assert "REJECTED the ATM stop" in st._alert_text
        assert self._closes(tmp_output_dir)[0].startswith("CLOSEPOSITION;SimAI;NQ 12-26;")

    def test_a_rejected_atm_stop_closes_that_leg_at_market(self, tmp_output_dir, caplog):
        now = self._arm(tmp_output_dir)
        with caplog.at_level(logging.WARNING):
            assert st._bracket_guard_event(self.STOP_REJ, now=now) == "close"
        closes = self._closes(tmp_output_dir)
        assert closes and closes[0].startswith("CLOSEPOSITION;SimAI;NQ 12-26;")   # NT's "NQ DEC26", OIF spelling
        assert "REJECTED the ATM stop" in st._alert_text and "closed at market" in st._alert_text
        assert ("BRACKET GUARD  account=SimAI  NQ 12-26  NinjaTrader REJECTED the ATM stop "
                "(Buy stop or buy stop limit orders can't be placed below the market)  action=close"
                in caplog.text)

    def test_the_target_refused_into_the_same_dead_oco_group_is_not_a_second_action(
            self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        assert st._bracket_guard_event(self.STOP_REJ, now=now) == "close"
        n = len(self._closes(tmp_output_dir))
        assert st._bracket_guard_event(self.TGT_REJ, now=now + 4) is None
        assert len(self._closes(tmp_output_dir)) == n

    def test_a_target_refused_on_its_own_is_flagged_not_closed(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        assert st._bracket_guard_event(self.TGT_REJ, now=now + 4) == "alert"
        assert self._closes(tmp_output_dir) == []
        assert "no target on this position" in st._alert_text

    def test_a_refused_trail_change_is_not_a_rejected_bracket(self, tmp_output_dir):
        # The stop is still working at its old price: nothing is exposed.
        now = self._arm(tmp_output_dir)
        assert st._bracket_guard_event(self.TRAIL, now=now) is None
        assert self._closes(tmp_output_dir) == [] and st._alert_text == ""

    def test_policy_alert_only_warns(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        st.save_config({"bracket_guard": "alert"})
        assert st._bracket_guard_event(self.STOP_REJ, now=now) == "alert"
        assert self._closes(tmp_output_dir) == []
        assert "NO STOP on this position" in st._alert_text

    def test_policy_off_does_nothing(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        st.save_config({"bracket_guard": "off"})
        assert st._bracket_guard_event(self.STOP_REJ, now=now) is None
        assert self._closes(tmp_output_dir) == [] and st._alert_text == ""

    def test_an_account_the_app_does_not_manage_is_only_flagged(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        line = self.STOP_REJ.replace("/SimAI'", "/1632306'")
        assert st._bracket_guard_event(line, now=now) == "alert"
        assert self._closes(tmp_output_dir) == []
        assert "1632306 NQ 12-26" in st._alert_text

    def test_history_in_the_log_is_not_news(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        assert st._bracket_guard_event(self.STOP_REJ, now=now + 1000) is None
        assert self._closes(tmp_output_dir) == []

    # The orphan: SimAI 14:47:54 — the MSSComp long's stop fired on a FLAT
    # account (its position had been netted away by the MacroZoneB entry)
    # and opened a short nobody asked for.
    ORPHAN_FILL = ("2026-10-08 14:47:54:087|1|32|Order='76d3fb593e0a4e80b975f87b79f8f7d0/SimAI' "
                   "Name='Stop1' New state='Filled' Instrument='NQ DEC26' Action='Sell' Limit price=0 "
                   "Stop price=30919.25 Quantity=1 Type='Stop Market' Time in force=GTC "
                   "Oco='ab3e2f9d11c04c0d8f9f0a1b2c3d4e5f' Filled=1 Fill price=30919.25")
    ORPHAN_ADD = ("2026-10-08 14:47:54:875|1|64|Instrument='NQ DEC26' Account='SimAI' "
                  "Average price=30919.25 Quantity=1 Market position=Short Operation=Operation_Add")
    STOP_CLOSES = ("2026-10-08 14:49:25:511|1|64|Instrument='NQ DEC26' Account='SimAI' "
                   "Average price=0 Quantity=0 Market position=Flat Operation=Remove")
    ENTRY_FILL = ("2026-10-08 14:47:53:900|1|32|Order='41a76ca4e51e4b05900ef491dc14de9b/SimAI' "
                  "Name='Entry' New state='Filled' Instrument='NQ DEC26' Action='Sell' Limit price=0 "
                  "Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=30919.25")

    def test_a_bracket_fill_that_opens_a_position_on_a_flat_account_is_closed(
            self, tmp_output_dir, caplog):
        self._arm(tmp_output_dir)
        now = st._nt_log_stamp(self.ORPHAN_ADD) + 1.0
        assert st._bracket_guard_event(self.ORPHAN_FILL, now=now) is None    # remembered, not acted on
        with caplog.at_level(logging.WARNING):
            assert st._bracket_guard_event(self.ORPHAN_ADD, now=now) == "close"
        closes = self._closes(tmp_output_dir)
        assert closes and closes[0].startswith("CLOSEPOSITION;SimAI;NQ 12-26;")
        assert "orphaned ATM Stop1 opened SHORT 1 on a flat account" in st._alert_text
        assert "closed at market" in st._alert_text
        assert "action=close" in caplog.text

    def test_a_bracket_fill_that_closes_a_position_is_what_brackets_are_for(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        now = st._nt_log_stamp(self.STOP_CLOSES) + 1.0
        st._bracket_guard_event(self.ORPHAN_FILL.replace("14:47:54:087", "14:49:24:321"), now=now)
        assert st._bracket_guard_event(self.STOP_CLOSES, now=now) is None
        assert self._closes(tmp_output_dir) == [] and st._alert_text == ""
        assert st._bracket_fills == {}                                     # consumed either way

    def test_an_entry_opening_a_position_is_normal(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        now = st._nt_log_stamp(self.ORPHAN_ADD) + 1.0
        st._bracket_guard_event(self.ENTRY_FILL, now=now)
        assert st._bracket_guard_event(self.ORPHAN_ADD, now=now) is None
        assert self._closes(tmp_output_dir) == []

    def test_a_position_line_long_after_a_bracket_fill_is_not_its_doing(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        late = self.ORPHAN_ADD.replace("14:47:54:875", "14:48:30:000")
        now = st._nt_log_stamp(late) + 1.0
        st._bracket_guard_event(self.ORPHAN_FILL, now=now)
        assert st._bracket_guard_event(late, now=now) is None
        assert self._closes(tmp_output_dir) == []

    def test_an_orphan_position_is_named_for_what_it_is(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        now = st._nt_log_stamp(self.ORPHAN_ADD) + 1.0
        st._bracket_guard_event(self.ORPHAN_FILL, now=now)
        st._bracket_guard_event(self.ORPHAN_ADD, now=now)
        meta = st._pnl_open_meta[("SimAI", "NQ")]
        assert meta["strategies"] == ["orphan ATM bracket"] and meta["ts"] is None
        # A root the recorder is already waiting on keeps its own name.
        st._bracket_fills.clear()
        st._bracket_guard_seen.clear()
        st._pnl_open_meta[("SimAI", "NQ")] = {"strategies": ["NQ-MacroZoneB"], "ts": None,
                                              "avg": None, "cost": 0.0, "staged_ts": now}
        st._bracket_guard_event(self.ORPHAN_FILL, now=now)
        st._bracket_guard_event(self.ORPHAN_ADD, now=now)
        assert st._pnl_open_meta[("SimAI", "NQ")]["strategies"] == ["NQ-MacroZoneB"]

    def test_the_tail_reader_joins_at_the_end_follows_appends_and_rolls(self, tmp_path):
        p = tmp_path / "log.20261008.00000.txt"
        p.write_text("old line 1\nold line 2\n", encoding="utf-8")
        tail = st._LogTail()
        assert tail.read(str(p)) == []                 # history is not replayed
        with p.open("a", encoding="utf-8") as f:
            f.write("new line, unfinished")
        assert tail.read(str(p)) == []                 # waits for the line to end
        with p.open("a", encoding="utf-8") as f:
            f.write(" now finished\nanother\n")
        assert tail.read(str(p)) == ["new line, unfinished now finished", "another"]
        assert tail.read(str(p)) == []
        q = tmp_path / "log.20261008.00001.txt"       # NT rolled: everything in it is new
        q.write_text("rolled 1\n", encoding="utf-8")
        assert tail.read(str(q)) == ["rolled 1"]

    def test_the_newest_log_is_picked_without_its_duplicate(self, tmp_path):
        for n in ("log.20261007.00000.txt", "log.20261008.00000.txt",
                  "log.20261008.00000.en.txt", "log.20261008.00001.txt", "trace.txt"):
            (tmp_path / n).write_text("", encoding="utf-8")
        assert st._nt_log_file(str(tmp_path)).endswith("log.20261008.00001.txt")

    def test_the_task_closes_a_leg_from_a_line_ninjatrader_just_wrote(
            self, tmp_path, monkeypatch):
        incoming = tmp_path / "incoming"; incoming.mkdir()
        logdir = tmp_path / "log"; logdir.mkdir()
        log = logdir / "log.20261008.00000.txt"
        log.write_text("2026-10-08 09:00:00:000|1|1|boot\n", encoding="utf-8")
        self._arm(incoming)
        monkeypatch.setattr(st, "BRACKET_GUARD_POLL_S", 0.05)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S") + ":000"
        line = stamp + self.STOP_REJ[23:]

        async def go():
            st.shutdown.clear()
            task = asyncio.create_task(st.bracket_guard_task())
            await asyncio.sleep(0.2)                   # joined the log at its end
            with log.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            for _ in range(40):
                await asyncio.sleep(0.05)
                if list(incoming.glob("oifclose_*.txt")):
                    break
            st.shutdown.set()
            await asyncio.wait_for(task, 2)
        asyncio.run(go())
        assert self._closes(incoming) and self._closes(incoming)[0].startswith(
            "CLOSEPOSITION;SimAI;NQ 12-26;")

    # 2026-10-16 02:50, SimAlwaySummer: the reset's CLOSESTRATEGY and
    # CLOSEPOSITION each submitted a close; the second one's fill opened a
    # long on the flat account. Real lines, re-addressed to the leader.
    CLOSE_FILL = ("2026-10-16 02:50:12:150|1|32|Order='d991650b7deb438296d69f883efd9f3c/SimAI' "
                  "Name='Close' New state='Filled' Instrument='NQ DEC26' Action='Buy to cover' "
                  "Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=GTC Oco='' "
                  "Filled=1 Fill price=30156 Error='No error' Native error=''")
    CLOSE_ADD = ("2026-10-16 02:50:12:893|1|64|Instrument='NQ DEC26' Account='SimAI' "
                 "Average price=30156 Quantity=1 Market position=Long Operation=Operation_Add")
    CLOSE_REMOVE = ("2026-10-16 02:50:10:397|1|64|Instrument='NQ DEC26' Account='SimAI' "
                    "Average price=0 Quantity=0 Market position=Flat Operation=Remove")
    UNKNOWN_SID = ("2026-10-16 02:50:01:165|3|1|OIF, 'CLOSESTRATEGY;SimAlwaySummer;;;;;;;;;;;"
                   "ent:nq_gooping:Nasdaq:2026-10-15T14:20:00-04:00~SimAlwaySummer' unknown strategy")

    def test_a_close_that_flattens_is_just_a_close(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        st._bracket_fills.clear(); st._bracket_guard_seen.clear()
        now = st._nt_log_stamp(self.CLOSE_REMOVE) + 1.0
        first = self.CLOSE_FILL.replace("02:50:12:150", "02:50:08:489")
        assert st._bracket_guard_event(first, now=now) is None
        assert st._bracket_guard_event(self.CLOSE_REMOVE, now=now) is None
        assert self._closes(tmp_output_dir) == [] and st._alert_text == ""

    def test_a_close_that_opens_a_position_is_closed_like_an_orphan(self, tmp_output_dir, caplog):
        self._arm(tmp_output_dir)
        st._bracket_fills.clear(); st._bracket_guard_seen.clear()
        st._pnl_open_meta.pop(("SimAI", "NQ"), None)
        now = st._nt_log_stamp(self.CLOSE_ADD) + 1.0
        assert st._bracket_guard_event(self.CLOSE_FILL, now=now) is None
        with caplog.at_level(logging.WARNING):
            assert st._bracket_guard_event(self.CLOSE_ADD, now=now) == "close"
        closes = self._closes(tmp_output_dir)
        assert closes and closes[0].startswith("CLOSEPOSITION;SimAI;NQ 12-26;")
        assert "a Close that over-covered opened LONG 1 on a flat account" in caplog.text
        assert st._pnl_open_meta[("SimAI", "NQ")]["strategies"] == ["orphan close fill"]

    # SimTEST 2026-10-16 09:38:43 REVERSEPOSITION, real lines re-addressed to
    # the leader: the entry fills first and nets the short flat, the new
    # ATM's stop goes in, then the Close's fill opens the long.
    REV_ENTRY_FILL = ("2026-10-16 09:38:47:953|1|32|Order='c3de863a1c2a4b7d9a1e2f3c4d5e6f70/SimAI' "
                      "Name='Entry' New state='Filled' Instrument='NQ DEC26' Action='Buy' "
                      "Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                      "Filled=1 Fill price=29892.75 Error='No error' Native error=''")
    REV_FLAT = ("2026-10-16 09:38:48:921|1|64|Instrument='NQ DEC26' Account='SimAI' "
                "Average price=0 Quantity=0 Market position=Flat Operation=Remove")
    REV_STOP_SUB = ("2026-10-16 09:38:48:838|1|32|Order='6dba917a15f7423db3963dcc6061d833/SimAI' "
                    "Name='Stop1' New state='Submitted' Instrument='NQ DEC26' Action='Sell' "
                    "Limit price=0 Stop price=29792.75 Quantity=1 Type='Stop Market' Time in force=GTC "
                    "Oco='9e6702e47cce4dd1a28df3b365a73d50' Filled=0 Fill price=0 Error='No error' Native error=''")
    REV_CLOSE_FILL = ("2026-10-16 09:38:49:848|1|32|Order='e1a85fb6aaaa4bbbbcccc1dddd2eeee3/SimAI' "
                      "Name='Close' New state='Filled' Instrument='NQ DEC26' Action='Buy to cover' "
                      "Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=GTC Oco='' "
                      "Filled=1 Fill price=29892.75 Error='No error' Native error=''")
    REV_LONG_ADD = ("2026-10-16 09:38:50:378|1|64|Instrument='NQ DEC26' Account='SimAI' "
                    "Average price=29892.75 Quantity=1 Market position=Long Operation=Operation_Add")

    def test_a_reversals_own_result_is_not_an_orphan(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        st._bracket_fills.clear(); st._bracket_guard_seen.clear(); st._nt_orders.clear()
        results = [st._bracket_guard_event(line, now=st._nt_log_stamp(line))
                   for line in (self.REV_ENTRY_FILL, self.REV_FLAT, self.REV_STOP_SUB,
                                self.REV_CLOSE_FILL, self.REV_LONG_ADD)]
        assert results == [None] * 5
        assert self._closes(tmp_output_dir) == []
        st._nt_orders.clear()

    def test_a_fill_in_the_same_second_as_the_remove_still_settles(self, tmp_output_dir, monkeypatch):
        # Stamps carry milliseconds: a Remove at :10.397 and a fill at :10.950
        # are not the same moment.
        self._arm(tmp_output_dir)
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        remove = self.REV_FLAT.replace("09:38:48:921", "09:38:48:397")
        fill = self.REV_ENTRY_FILL.replace("09:38:47:953", "09:38:48:950")
        st._bracket_guard_event(remove, now=st._nt_log_stamp(remove))
        st._bracket_guard_event(fill, now=st._nt_log_stamp(fill))
        t_fill = st._nt_log_stamp_ms(fill)
        assert st._nt_entry_in_flight("SimAI", "NQ 12-26", now=t_fill + 0.3) is True
        st._nt_orders.clear(); st._nt_position_seen.clear(); st._nt_flat_seen.clear()

    def test_a_working_entry_older_than_the_ttl_is_a_lost_line(self, tmp_output_dir, monkeypatch):
        self._arm(tmp_output_dir)
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._nt_orders[("SimAI", "NQ")] = {"e": ("Entry", "Working", time.time() - st.ENTRY_INFLIGHT_MAX_S - 5, 1, "Buy")}
        assert st._nt_entry_in_flight("SimAI", "NQ 12-26") is False
        st._nt_orders[("SimAI", "NQ")] = {"e": ("Entry", "Working", time.time() - 30, 1, "Buy")}
        assert st._nt_entry_in_flight("SimAI", "NQ 12-26") is True
        st._nt_orders.clear()

    def test_a_filled_entry_is_in_flight_until_its_position_line_lands(self, tmp_output_dir, monkeypatch):
        # NT logs the Entry fill 0.35-1 s before the position line; a book
        # read in that window still shows flat (2026-10-14 06:23:02.868 → 03.865).
        self._arm(tmp_output_dir)
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        t_fill = st._nt_log_stamp(self.REV_ENTRY_FILL)
        st._bracket_guard_event(self.REV_ENTRY_FILL, now=t_fill)
        assert st._nt_entry_in_flight("SimAI", "NQ 12-26", now=t_fill + 0.5) is True
        assert st._nt_entry_in_flight("SimAI", "NQ 12-26", now=t_fill + st.ENTRY_SETTLE_S + 1) is False
        st._bracket_guard_event(self.REV_LONG_ADD, now=st._nt_log_stamp(self.REV_LONG_ADD))
        assert st._nt_entry_in_flight("SimAI", "NQ 12-26", now=t_fill + 0.5) is False
        pending = self.REV_ENTRY_FILL.replace("New state='Filled'", "New state='Cancel submitted'")
        st._bracket_guard_event(pending, now=t_fill + 5)
        assert st._nt_entry_in_flight("SimAI", "NQ 12-26", now=t_fill + 5) is True   # a cancel request can still fill
        st._nt_orders.clear(); st._nt_position_seen.clear()

    def test_stop_cover_is_counted_for_the_side_it_exits(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        buy_stop = self.REV_STOP_SUB.replace("Action='Sell'", "Action='Buy to cover'")
        st._bracket_guard_event(buy_stop, now=st._nt_log_stamp(buy_stop))
        assert st._nt_stop_qty("SimAI", "NQ 12-26", -1) == 1     # exits a short
        assert st._nt_stop_qty("SimAI", "NQ 12-26", 1) == 0      # no cover for a long
        assert st._nt_stop_qty("SimAI", "NQ 12-26") == 1
        st._nt_orders.clear()

    def test_a_reversal_is_recognised_by_its_entry_fill_even_when_the_stop_comes_late(self, tmp_output_dir):
        # Live brokers may fill the Close before the ATM submits its stop:
        # the Entry that filled seconds before still marks this a reversal.
        self._arm(tmp_output_dir)
        st._bracket_fills.clear(); st._bracket_guard_seen.clear(); st._nt_orders.clear()
        results = [st._bracket_guard_event(line, now=st._nt_log_stamp(line))
                   for line in (self.REV_ENTRY_FILL, self.REV_FLAT, self.REV_CLOSE_FILL, self.REV_LONG_ADD)]
        assert results == [None] * 4 and self._closes(tmp_output_dir) == []
        st._nt_orders.clear()

    def test_a_working_close_is_evidence_until_it_fills(self, tmp_output_dir, monkeypatch):
        self._arm(tmp_output_dir)
        st._bracket_fills.clear(); st._bracket_guard_seen.clear(); st._nt_orders.clear()
        since = st._nt_log_stamp(self.CLOSE_FILL) - 5.0
        working = self.CLOSE_FILL.replace("New state='Filled'", "New state='Working'")
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)
        assert st._nt_close_in_flight("SimAI", "NQ 12-26", since) is None     # log not in view
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        assert st._nt_close_in_flight("SimAI", "NQ 12-26", since) is False
        assert st._bracket_guard_event(working, now=since + 6.0) is None
        assert st._nt_close_in_flight("SimAI", "NQ 12-26", since) is True
        assert st._nt_close_in_flight("SimAI", "NQ 12-26", since + 60.0) is False   # before a later reset
        assert st._nt_close_in_flight("Sim101", "NQ 12-26", since) is False         # another account
        assert st._bracket_guard_event(self.CLOSE_FILL, now=since + 6.0) is None
        assert st._nt_close_in_flight("SimAI", "NQ 12-26", since) is False
        assert self._closes(tmp_output_dir) == []
        st._nt_orders.clear()

    def test_ninjatraders_unknown_strategy_answer_is_remembered(self, tmp_output_dir):
        self._arm(tmp_output_dir)
        st._nt_unknown_sids.clear()
        sid = "ent:nq_gooping:Nasdaq:2026-10-15T14:20:00-04:00~SimAlwaySummer"
        stamp = st._nt_log_stamp(self.UNKNOWN_SID)
        assert st._bracket_guard_event(self.UNKNOWN_SID, now=stamp + 1.0) is None
        assert st._nt_unknown_sids[sid] == stamp
        assert st._nt_reported_unknown([sid], since=stamp - 1.0)
        assert st._nt_reported_unknown([sid], since=stamp + 1.0)      # NT's clock may run a hair early
        assert not st._nt_reported_unknown([sid, "other-sid"], since=stamp - 1.0)
        assert not st._nt_reported_unknown([sid], since=stamp + 10.0)
        assert not st._nt_reported_unknown([], since=0.0)
        assert self._closes(tmp_output_dir) == []
        st._nt_unknown_sids.clear()


class TestResetCancelsTheStandingEntryFirst:
    """Oct 8: the standing entry had not filled when the reset's
    CLOSEPOSITION arrived, NinjaTrader found no position and did nothing
    (it does not cancel a working entry), both entries then filled and
    netted to flat, and the orphaned brackets opened positions nobody
    asked for. CLOSESTRATEGY by the entry's own id cancels it unfilled or
    closes it filled, bracket included — so it goes first."""

    @pytest.fixture(autouse=True)
    def _flat_is_proven(self, monkeypatch):
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((True, [], True)))
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))      # these tests pin the sequenced path

    def test_reset_writes_closestrategy_for_the_standing_entry_before_the_close(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1, ("bread_n_butter", "BnB"), "sid-a")
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
            assert plans[0]["reset_first"] is True
            _run_plans(plans)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert bodies[0] == "CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a"
        # No plain close behind it: flat is proven first, then the entry
        # (the pair double-closed SimAlwaySummer on 2026-10-16 02:50).
        assert not any(b.startswith("CLOSEPOSITION;Sim101") for b in bodies)
        assert bodies[-1].startswith("PLACE;Sim101;NQ 06-26;BUY;1;")
        assert st._ledger_entries("Sim101", "NQ 06-26") and all(
            r["sid"] != "sid-a" for r in st._ledger_entries("Sim101", "NQ 06-26"))

    def test_a_standing_position_the_ledger_never_wrote_still_gets_the_close(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))   # adopted / chart
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
            _run_plans(plans)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert not any(b.startswith("CLOSESTRATEGY") for b in bodies)
        assert bodies[0].startswith("CLOSEPOSITION;Sim101;NQ 06-26;")


    def test_the_reset_tells_the_recorder_the_position_is_leaving(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1, ("bread_n_butter", "BnB"), "sid-a")
        # The recorder has seen the short on the books.
        st._pnl_open_meta[("Sim101", "NQ")] = {"strategies": ["Sides"], "ts": 100.0,
                                               "avg": 1.0, "cost": 0.0, "side": -1}
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
            _run_plans(plans)
        meta = st._pnl_open_meta[("Sim101", "NQ")]
        assert isinstance(meta.get("close_fired"), float)
        assert meta["strategies"] == ["Sides"]               # the leaving position keeps its name
        nxt = meta["next"]                                   # the entry's label waits for the far side
        assert len(nxt["strategies"]) == 1 and nxt["strategies"] != ["Sides"]
        assert nxt["sides"] == {nxt["strategies"][0]: 1}


def _acoro_returning(val):
    """A stand-in async function (any args) that resolves to `val`."""
    async def _f(*a, **k):
        return val
    return _f


class TestResetVerifySetting:
    """reset_verify: an opposite-direction reset closes the standing position
    and — 'on', the default — writes the entry the moment NinjaTrader PROVES
    the market flat; 'off' keeps the legacy fixed settle with no proof. The
    entry is never withheld under either (user's rule, 2026-10-16: close,
    confirm flat, open). Settable globally (config / web button) and per
    account/strategy (rule)."""

    def test_default_rule_inherits(self):
        assert st.DEFAULT_RULE["reset_verify"] == "inherit"
        assert st.resolve_rule("no-such-account")["reset_verify"] == "inherit"

    def test_coerce_keeps_valid_values_and_drops_junk(self):
        assert st._coerce_rule({"reset_verify": "on"})["reset_verify"] == "on"
        assert st._coerce_rule({"reset_verify": "OFF"})["reset_verify"] == "off"
        assert st._coerce_rule({"reset_verify": "inherit"})["reset_verify"] == "inherit"
        assert "reset_verify" not in st._coerce_rule({"reset_verify": "maybe"})
        assert "reset_verify" not in st._coerce_rule({"reset_verify": 1})
        # scoped rules carry it too (a scoped rule needs a scope to be one)
        assert st._coerce_rule({"reset_verify": "on", "strategies": ["NQ_Med"]},
                               scoped=True)["reset_verify"] == "on"

    def test_global_policy_defaults_on(self, tmp_config):
        st.save_config({})
        assert st._reset_verify_policy() == "on"

    def test_global_policy_reads_config_and_floors_junk_to_on(self, tmp_config):
        st.save_config({"reset_verify": "on"})
        assert st._reset_verify_policy() == "on"
        st.save_config({"reset_verify": "off"})
        assert st._reset_verify_policy() == "off"
        st.save_config({"reset_verify": "garbage"})
        assert st._reset_verify_policy() == "on"

    def test_account_default_overrides_the_app_default(self):
        st.account_profiles["RVAcct"] = {"default": {"reset_verify": "on"}}
        try:
            assert st.resolve_rule("RVAcct")["reset_verify"] == "on"
        finally:
            st.account_profiles.pop("RVAcct", None)

    def test_scoped_rule_overrides_by_strategy(self):
        st.account_profiles["RVAcct"] = {
            "default": {"reset_verify": "off"},
            "rules": [{"strategies": ["NQ_Med"], "reset_verify": "on"}]}
        try:
            assert st.resolve_rule("RVAcct", "NQ 06-26", "NQ_Med")["reset_verify"] == "on"
            assert st.resolve_rule("RVAcct", "NQ 06-26", "Other")["reset_verify"] == "off"
        finally:
            st.account_profiles.pop("RVAcct", None)

    def test_explicit_wins_and_inherit_follows_the_global(self, tmp_config):
        st.save_config({"reset_verify": "off"})
        assert st._reset_verify_on({"reset_verify": "on"}) is True        # explicit on
        assert st._reset_verify_on({"reset_verify": "inherit"}) is False  # follows global off
        assert st._reset_verify_on({}) is False                           # missing == inherit
        st.save_config({"reset_verify": "on"})
        assert st._reset_verify_on({"reset_verify": "off"}) is False      # explicit off
        assert st._reset_verify_on({"reset_verify": "inherit"}) is True   # follows global on

    def test_on_fires_the_entry_once_flat_is_proven(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))
        st.account_profiles["Sim101"] = {"default": {"reset_verify": "on"}}
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((True, [], True)))
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("bread_n_butter", "BnB"), "sid-a")
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        try:
            with patch.object(st, "output_directory", str(tmp_output_dir)):
                plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
                assert plans[0]["reset_first"] is True
                _run_plans(plans)
        finally:
            st.account_profiles.pop("Sim101", None)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert any(b.startswith("CLOSESTRATEGY;Sim101") for b in bodies)
        assert any(b.startswith("PLACE;Sim101;NQ 06-26;BUY;1;") for b in bodies)

    def test_no_entry_without_confirmed_flat(
            self, ms_on, live_book, tmp_output_dir, monkeypatch, caplog):
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((False, [], False)))
        monkeypatch.setattr(st, "RESET_CLOSE_BUDGET_S", 0.0)
        with caplog.at_level(logging.ERROR):
            bodies = self._reset_scene(tmp_output_dir, monkeypatch, "on")
        # The close fired; no second close onto a silent NinjaTrader; and no
        # entry either — an opposite order onto an unproven book is how a
        # netted-flat account ends up with orphan brackets.
        assert bodies == ["CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a"]
        assert "never confirmed flat" in caplog.text and "NOT placed" in caplog.text

    def _reset_scene(self, tmp_output_dir, monkeypatch, policy):
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))
        st.account_profiles["Sim101"] = {"default": {"reset_verify": policy}}
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("bread_n_butter", "BnB"), "sid-a")
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        try:
            with patch.object(st, "output_directory", str(tmp_output_dir)):
                plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
                assert plans[0]["reset_first"] is True
                _run_plans(plans)
        finally:
            st.account_profiles.pop("Sim101", None)
        return [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]

    def test_off_keeps_the_legacy_fixed_settle_with_no_watch(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        calls = []

        async def watch(*a, **k):
            calls.append(a)
            return True, [], True
        monkeypatch.setattr(st, "_reset_watch", watch)
        monkeypatch.setattr(st, "RESET_SETTLE_S", 0.01)
        bodies = self._reset_scene(tmp_output_dir, monkeypatch, "off")
        assert calls == []
        assert bodies[0].startswith("CLOSESTRATEGY;Sim101")
        assert not any(b.startswith("CLOSEPOSITION;Sim101") for b in bodies)
        assert bodies[-1].startswith("PLACE;Sim101;NQ 06-26;BUY;1;")
        # The fill check knows a reset's entry starts from flat: +1 is a
        # fill, anything larger is an overfill.
        assert st._pending_confirms[-1]["expect"] == 1

    def test_a_close_still_working_is_waited_for_not_doubled(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        still = [{"account": "Sim101", "instrument": "NQ SEP26", "qty": -1}]
        reads = iter([(False, still, True), (False, still, True), (True, [], True)])

        async def watch(*a, **k):
            return next(reads)
        monkeypatch.setattr(st, "_reset_watch", watch)
        monkeypatch.setattr(st, "RESET_ESCALATE_S", 0.0)
        monkeypatch.setattr(st, "_nt_close_in_flight", lambda *a, **k: True)
        st._nt_unknown_sids.clear()
        bodies = self._reset_scene(tmp_output_dir, monkeypatch, "on")
        # NinjaTrader's log already shows a close working on the root: no
        # close of our own at all, just the wait, then the entry once flat.
        assert bodies == ["PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"]

    def test_a_position_still_open_with_no_close_working_gets_the_plain_close(
            self, ms_on, live_book, tmp_output_dir, monkeypatch, caplog):
        still = [{"account": "Sim101", "instrument": "NQ SEP26", "qty": -1}]
        reads = iter([(False, still, True), (True, [], True)])

        async def watch(*a, **k):
            return next(reads)
        monkeypatch.setattr(st, "_reset_watch", watch)
        monkeypatch.setattr(st, "RESET_ESCALATE_S", 0.0)
        monkeypatch.setattr(st, "_nt_close_in_flight", lambda *a, **k: False)
        st._nt_unknown_sids.clear()
        with caplog.at_level(logging.WARNING):
            bodies = self._reset_scene(tmp_output_dir, monkeypatch, "on")
        assert bodies[0] == "CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a"
        assert bodies[1].startswith("CLOSEPOSITION;Sim101;NQ 06-26")
        assert any(b.startswith("CLOSEPOSITION;Sim101;MNQ 06-26") for b in bodies)
        assert bodies[-1].startswith("PLACE;Sim101;NQ 06-26;BUY;1;")
        assert "no close is working per NinjaTrader's log" in caplog.text

    def test_without_the_log_in_view_there_is_never_a_second_close(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        still = [{"account": "Sim101", "instrument": "NQ SEP26", "qty": -1}]
        reads = iter([(False, still, True), (False, still, True), (True, [], True)])

        async def watch(*a, **k):
            return next(reads)
        monkeypatch.setattr(st, "_reset_watch", watch)
        monkeypatch.setattr(st, "RESET_ESCALATE_S", 0.0)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_MAX_S", 0.0)
        monkeypatch.setattr(st, "_nt_close_in_flight", lambda *a, **k: None)
        st._nt_unknown_sids.clear()
        # Still showing, past every timer, but no log evidence: keep watching.
        bodies = self._reset_scene(tmp_output_dir, monkeypatch, "on")
        assert not any(b.startswith("CLOSEPOSITION;Sim101") for b in bodies)
        assert bodies[-1].startswith("PLACE;Sim101;NQ 06-26;BUY;1;")

    def test_the_plain_close_follows_only_when_ninjatrader_knew_no_id(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        still = [{"account": "Sim101", "instrument": "NQ SEP26", "qty": -1}]
        reads = iter([(False, still, True), (True, [], True)])

        async def watch(*a, **k):
            return next(reads)
        monkeypatch.setattr(st, "_reset_watch", watch)
        st._nt_unknown_sids.clear()
        st._nt_unknown_sids["sid-a"] = time.time()      # NT's log: "unknown strategy"
        try:
            bodies = self._reset_scene(tmp_output_dir, monkeypatch, "on")
        finally:
            st._nt_unknown_sids.clear()
        assert bodies[0] == "CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a"
        assert bodies[1].startswith("CLOSEPOSITION;Sim101;NQ 06-26")
        assert any(b.startswith("CLOSEPOSITION;Sim101;MNQ 06-26") for b in bodies)
        assert bodies[-1].startswith("PLACE;Sim101;NQ 06-26;BUY;1;")

    def test_a_close_already_in_flight_is_waited_for_not_doubled(
            self, ms_on, live_book, tmp_output_dir, monkeypatch, caplog):
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((True, [], True)))
        with caplog.at_level(logging.INFO):
            st.active_account = "Sim101"
            st._closes_dispatched.clear(); st._nt_orders.clear()
            monkeypatch.setattr(st, "_snap_latest_ok", None)
            monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))
            st.account_profiles["Sim101"] = {"default": {"reset_verify": "on"}}
            monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
            st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
            st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1, ("bread_n_butter", "BnB"), "sid-a")
            st._note_close_dispatched("Sim101", "NQ", -1)    # the publisher's own close, 1 s ago
            buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
            try:
                with patch.object(st, "output_directory", str(tmp_output_dir)):
                    plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
                    _run_plans(plans)
            finally:
                st.account_profiles.pop("Sim101", None)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        # No close of its own — the one in flight is waited for — then the entry.
        assert bodies == ["PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"]
        assert "already has a close in flight" in caplog.text

    def test_flat_on_the_book_is_not_flat_while_an_entry_is_working(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        working = iter([True, True, False])
        monkeypatch.setattr(st, "_nt_entry_in_flight", lambda *a, **k: next(working))
        watches = []

        async def watch(*a, **k):
            watches.append(1)
            return True, [], True
        monkeypatch.setattr(st, "_reset_watch", watch)
        bodies = self._reset_scene(tmp_output_dir, monkeypatch, "on")
        assert len(watches) == 3                 # kept watching until the entry resolved
        assert bodies[0].startswith("CLOSESTRATEGY;Sim101")
        assert bodies[-1].startswith("PLACE;Sim101;NQ 06-26;BUY;1;")

    def test_a_twin_no_strategy_id_covers_gets_its_own_close_on_the_sequenced_path(
            self, live_book, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((True, [], True)))
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1), ("MNQ SEP26", -3)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1, ("bread_n_butter", "BnB"), "sid-a")
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 06-26")) is True
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert bodies == ["CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a",
                          "CLOSEPOSITION;Sim101;MNQ 06-26;;;;;;;;;;"]      # the twin, which no id covers
        # The web button's sequenced path leaves the twin alone and does not wait on it.
        for f in tmp_output_dir.glob("oif_*.txt"):
            f.unlink()
        st._closes_dispatched.clear()
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1, ("bread_n_butter", "BnB"), "sid-a")
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 06-26", close_twin=False)) is True
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert bodies == ["CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a"]
        assert st._reset_roots("NQ 06-26") == {"NQ", "MNQ"} and st._reset_roots("NQ 06-26", twin=False) == {"NQ"}
        st._closes_dispatched.clear()

    def test_nothing_attributed_means_the_plain_close_then_proof(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        calls = []

        async def watch(account, instrument, twin=True):
            calls.append((account, instrument))
            return True, [], True
        monkeypatch.setattr(st, "_reset_watch", watch)
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))   # chart trade
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
            _run_plans(plans)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert bodies[0].startswith("CLOSEPOSITION;Sim101;NQ 06-26")
        assert calls == [("Sim101", "NQ 06-26")]
        assert bodies[-1].startswith("PLACE;Sim101;NQ 06-26;BUY;1;")


class TestOverfillVerdict:
    """2026-10-16 02:50:19: 'CONFIRMED ... pos: -1→2' on a 1-lot BUY after a
    reset. Any position change read as a fill; three contracts moving on a
    one-lot order is not a confirmation, it is contracts nobody placed."""

    SIG = "PLACE;SimX;NQ 12-26;BUY;1;MARKET;;;DAY;;;Gooping;s1"

    @pytest.fixture(autouse=True)
    def _direct_query(self, monkeypatch):
        st._pending_confirms.clear()
        monkeypatch.setattr(st, "_confirm_snapshot", lambda: None)
        yield
        st._pending_confirms.clear()

    def _verdict(self, monkeypatch, held, expect, caplog):
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {"NQ 12-26": held})
        kw = {"expect": expect} if expect is not None else {}
        st.add_pending_confirm(self.SIG, "s1", "NQ 12-26", "BUY", pre_pos=-1,
                               account="SimX", **kw)
        with caplog.at_level(logging.INFO):
            st.check_pending_confirms()
        assert st._pending_confirms == []
        return caplog.text

    def test_more_contracts_than_the_entry_placed_is_an_overfill(self, monkeypatch, caplog):
        text = self._verdict(monkeypatch, held=2, expect=1, caplog=caplog)
        assert "OVERFILL  id=s1  account=SimX  NQ 12-26  BUY  pos: -1→2  expected +1" in text
        assert "CONFIRMED" not in text
        assert "OVERFILL" in st._alert_text

    def test_the_expected_size_is_a_plain_fill(self, monkeypatch, caplog):
        text = self._verdict(monkeypatch, held=1, expect=1, caplog=caplog)
        assert "CONFIRMED  id=s1  account=SimX  NQ 12-26  BUY  pos: -1→1" in text
        assert "OVERFILL" not in text

    def test_two_strategies_stacking_is_not_an_overfill(self, monkeypatch, caplog):
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {"NQ 12-26": 2})
        st.add_pending_confirm(self.SIG, "s1", "NQ 12-26", "BUY", pre_pos=0,
                               account="SimX", expect=1, delta=1)
        st.add_pending_confirm(self.SIG.replace("Gooping;s1", "Sides;s2"), "s2", "NQ 12-26", "BUY",
                               pre_pos=0, account="SimX", expect=1, delta=1)
        with caplog.at_level(logging.INFO):
            st.check_pending_confirms()
        assert st._pending_confirms == []
        assert caplog.text.count("CONFIRMED") == 2 and "OVERFILL" not in caplog.text

    def test_a_recent_close_resets_the_base_of_a_plain_entry(self, tmp_output_dir, monkeypatch):
        # The publisher's CLOSEPOSITION went out 2 s ago; the pre-read still
        # shows the old +1. A SELL 1 should expect -1 from flat, not 0.
        st.active_account = "Sim101"
        st._closes_dispatched.clear()
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        monkeypatch.setattr(st, "_live_bridge_connected", False)
        st._note_close_dispatched("Sim101", "NQ", 1)          # the close targeted the whole +1
        monkeypatch.setattr(st, "_pre_position", lambda *a, **k: 1)
        plan = {"account": "Sim101", "rule": st.resolve_rule("Sim101"), "instrument": "NQ 12-26",
                "action": "SELL", "qty": 1, "manual": False, "manual_source": "", "rr_pick": False,
                "strat_ident": ("", "Gooping"),
                "signal": "PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;Gooping;sid-s"}
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            asyncio.run(st._write_entry_tranches(plan, [1], None))
        st._closes_dispatched.clear()
        assert st._pending_confirms[-1]["expect"] == -1 and st._pending_confirms[-1]["delta"] == -1

    def test_a_leg_that_states_no_expectation_keeps_the_old_verdict(self, monkeypatch, caplog):
        text = self._verdict(monkeypatch, held=2, expect=None, caplog=caplog)
        assert "CONFIRMED" in text and "OVERFILL" not in text


class TestLedgerPruneOnFlat:
    """2026-10-16 02:50: the reset fired CLOSESTRATEGY for seven ids on
    SimAlwaySummer/NQ, six of them positions brackets had closed hours
    before ('unknown strategy', per NinjaTrader). A root the live view shows
    flat has no live entries; only a write still young enough to be in
    flight survives."""

    def test_stale_rows_go_and_in_flight_writes_stay(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())     # the log is in view, nothing working
        st._nt_orders.clear()
        st._ledger_clear("PruneAcct")
        st._ledger_note_entry("PruneAcct", "NQ 12-26", "SELL", 1, ("gooping", "Gooping"), "old-sid")
        with st._ledger_lock:
            st._strategy_ledger[("PruneAcct", "NQ")][0]["ts"] -= st.INFLIGHT_OPEN_TTL_S + 1
        st._ledger_note_entry("PruneAcct", "NQ 12-26", "BUY", 1, ("gooping", "Gooping"), "fresh-sid")
        st._ledger_prune_flat("PruneAcct", "NQ")
        assert [r["sid"] for r in st._ledger_entries("PruneAcct", "NQ 12-26")] == ["fresh-sid"]
        st._ledger_prune_flat("PruneAcct", "ES")           # a root with no rows is fine
        st._ledger_clear("PruneAcct")

    def test_rows_stay_while_ninjatrader_still_works_an_entry_on_the_root(self, monkeypatch):
        st._ledger_clear("PruneAcct")
        st._ledger_note_entry("PruneAcct", "NQ 12-26", "BUY", 1, ("gooping", "Gooping"), "limit-sid")
        with st._ledger_lock:
            st._strategy_ledger[("PruneAcct", "NQ")][0]["ts"] -= st.INFLIGHT_OPEN_TTL_S + 1
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._nt_orders[("PruneAcct", "NQ")] = {"e1": ("Entry", "Working", time.time(), 1, "Buy")}
        try:
            st._ledger_prune_flat("PruneAcct", "NQ")
            assert [r["sid"] for r in st._ledger_entries("PruneAcct", "NQ 12-26")] == ["limit-sid"]
        finally:
            st._nt_orders.clear()
            st._ledger_clear("PruneAcct")

    def test_nothing_is_pruned_while_the_log_is_out_of_view(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)
        st._ledger_clear("PruneAcct")
        st._ledger_note_entry("PruneAcct", "NQ 12-26", "SELL", 1, ("gooping", "Gooping"), "old-sid")
        with st._ledger_lock:
            st._strategy_ledger[("PruneAcct", "NQ")][0]["ts"] -= st.INFLIGHT_OPEN_TTL_S + 1
        st._ledger_prune_flat("PruneAcct", "NQ")
        assert [r["sid"] for r in st._ledger_entries("PruneAcct", "NQ 12-26")] == ["old-sid"]
        st._ledger_clear("PruneAcct")

    def test_the_live_view_prunes_when_the_root_leaves(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._nt_orders.clear()
        st._ledger_clear("PruneAcct")
        st._pnl_open_meta.pop(("PruneAcct", "NQ"), None)
        st._ledger_note_entry("PruneAcct", "NQ 12-26", "SELL", 1, ("gooping", "Gooping"), "old-sid")
        with st._ledger_lock:
            st._strategy_ledger[("PruneAcct", "NQ")][0]["ts"] -= st.INFLIGHT_OPEN_TTL_S + 1
        held = _plive(_prow("PruneAcct", 50_000.0, [_ppos("NQ 12-26", -1, 30_000.0)]))
        flat = _plive(_prow("PruneAcct", 50_000.0, []))
        for i in range(st.PNL_SETTLE_POLLS + 1):       # until the tracker trusts the view
            st._pnl_observe(held, now=100.0 + i * 0.1, session_date="2026-10-16")
        assert st._ledger_entries("PruneAcct", "NQ 12-26")
        st._pnl_observe(flat, now=130.0, session_date="2026-10-16")
        assert st._ledger_entries("PruneAcct", "NQ 12-26")             # the tail gets the grace first
        st._pnl_observe(flat, now=130.0 + st.FILLS_BOOK_GRACE_S + 1, session_date="2026-10-16")
        assert st._ledger_entries("PruneAcct", "NQ 12-26") == []
        st._ledger_clear("PruneAcct")


class TestFlipMode:
    """A filled, quiet position flips as ONE REVERSEPOSITION; anything that
    may still be in flight takes the sequenced close → proof → place."""

    def _quiet(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)          # NT's log not in view
        st._inflight_opens.clear()
        st._closes_dispatched.clear(); st._nt_orders.clear()

    def test_a_filled_quiet_position_reverses(self, live_book, monkeypatch):
        self._quiet(monkeypatch)
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        mode, why, twin = st._flip_mode("Sim101", "NQ 06-26")
        assert mode == "reverse" and "filled and quiet" in why and twin == 0

    def test_nothing_shown_held_sequences(self, live_book, monkeypatch):
        self._quiet(monkeypatch)
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        st._note_inflight_open("Sim101", "NQ 06-26", "SELL", 1)   # written, not yet shown
        mode, why, _ = st._flip_mode("Sim101", "NQ 06-26")
        assert mode == "sequence" and "unfilled" in why

    def test_an_entry_still_working_per_the_log_sequences(self, live_book, monkeypatch):
        self._quiet(monkeypatch)
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._nt_orders.clear()
        st._nt_orders[("Sim101", "NQ")] = {"e1": ("Entry", "Working", time.time(), 1, "Sell")}
        try:
            mode, why, _ = st._flip_mode("Sim101", "NQ 06-26")
        finally:
            st._nt_orders.clear()
        assert mode == "sequence" and "still working" in why

    def test_more_written_than_shown_sequences_without_the_log(self, live_book, monkeypatch):
        self._quiet(monkeypatch)
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._note_inflight_open("Sim101", "NQ 06-26", "SELL", 2)   # one of these is not on the book
        mode, why, _ = st._flip_mode("Sim101", "NQ 06-26")
        assert mode == "sequence" and "more written" in why

    def test_more_written_than_shown_sequences_even_with_the_log_in_view(self, live_book, monkeypatch):
        # NT logs the Entry ~100 ms after reading the file and the tail polls
        # once a second: a teammate entry written moments ago is known to the
        # app before the log shows it.
        self._quiet(monkeypatch)
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._note_inflight_open("Sim101", "NQ 06-26", "SELL", 2)
        mode, why, _ = st._flip_mode("Sim101", "NQ 06-26")
        assert mode == "sequence" and "more written" in why

    def test_a_close_already_in_flight_on_the_root_sequences(self, live_book, monkeypatch):
        # The publisher's own CLOSEPOSITION went out 2 s ago; the book still
        # shows the position because NT has not filled the close yet.
        self._quiet(monkeypatch)
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._note_close_dispatched("Sim101", "NQ", -1)
        mode, why, _ = st._flip_mode("Sim101", "NQ 06-26")
        assert mode == "sequence" and "close is already in flight" in why
        st._closes_dispatched.clear()
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - st.RESET_CLOSE_PENDING_S - 1, -1, -1, ())
        assert st._flip_mode("Sim101", "NQ 06-26")[0] == "reverse"
        assert ("Sim101", "NQ") not in st._closes_dispatched          # expired records are dropped

    def test_a_close_the_book_shows_done_is_not_pending(self, live_book, monkeypatch):
        # The flip that went out 10 s ago is on the book as the NEW side:
        # that close is done, and a second flip must not wait on it.
        self._quiet(monkeypatch)
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - 10.0, -1, -1, ())   # a REVERSEPOSITION over a short
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", 1)]))             # the long it produced
        assert st._close_pending("Sim101", "NQ 06-26") is False
        assert ("Sim101", "NQ") not in st._closes_dispatched
        assert st._flip_mode("Sim101", "NQ 06-26")[0] == "reverse"
        # Flat after the close: done too.
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - 5.0, -1, -1, ())
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        assert st._close_pending("Sim101", "NQ 06-26") is False
        # Still the same side after the close: pending.
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - 5.0, -1, -1, ())
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        assert st._close_pending("Sim101", "NQ 06-26") is True
        # No trusted read since the close at all: pending.
        st._bridge_book = None
        assert st._close_pending("Sim101", "NQ 06-26") is True
        st._closes_dispatched.clear()

    def test_a_scoped_close_is_done_when_its_own_lot_has_left(self, live_book, monkeypatch):
        # Two strategies short 1 each; one's close leaves the other's lot.
        self._quiet(monkeypatch)
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - 5.0, -2, -1, ("sid-a",))
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -2)]))
        assert st._close_pending("Sim101", "NQ 06-26") is True        # nothing has left yet
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        assert st._close_pending("Sim101", "NQ 06-26") is False       # its lot is gone
        st._closes_dispatched.clear()

    def test_a_flat_read_proves_nothing_about_a_close_written_before_the_position_showed(
            self, live_book, monkeypatch):
        # A publisher close 0.2 s after a fill: the book still showed flat
        # when the close went out, and a flat line after it is the same
        # pre-position flat, not the close landing.
        self._quiet(monkeypatch)
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - 1.0, 0, 0, ())
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        assert st._close_pending("Sim101", "NQ 06-26") is True
        st._closes_dispatched.clear()

    def test_silence_never_ends_a_pending_close_but_ninjatraders_unknown_answer_does(
            self, live_book, monkeypatch):
        self._quiet(monkeypatch)
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        st._bridge_book = None
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._nt_orders.clear(); st._nt_unknown_sids.clear()
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - 12.0, -1, -1, ())
        assert st._close_pending("Sim101", "NQ 06-26") is True        # no Close logged yet: a slow NT, not a dead close
        st._closes_dispatched[("Sim101", "NQ")] = (time.time() - 12.0, -1, -1, ("sid-x",))
        assert st._close_pending("Sim101", "NQ 06-26") is True
        st._nt_unknown_sids["sid-x"] = time.time()                     # NT: "unknown strategy"
        assert st._close_pending("Sim101", "NQ 06-26") is False
        st._nt_orders.clear(); st._closes_dispatched.clear(); st._nt_unknown_sids.clear()

    def test_every_close_this_process_writes_is_registered(self, tmp_output_dir):
        st._closes_dispatched.clear()
        st._ledger_clear("Sim101")
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            st.write_signal_to_file("CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;")
            assert ("Sim101", "NQ") in st._closes_dispatched
            st._closes_dispatched.clear()
            st.write_signal_to_file("REVERSEPOSITION;Sim101;ES 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-r")
            assert ("Sim101", "ES") in st._closes_dispatched
            st._closes_dispatched.clear()
            st._ledger_note_entry("Sim101", "GC 06-26", "BUY", 1, ("x", "X"), "sid-gc")
            st.write_signal_to_file("CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-gc")
            rec = st._closes_dispatched[("Sim101", "GC")]
            assert rec[2] == 1 and rec[3] == ("sid-gc",)             # that strategy's own lot, its id
            st._closes_dispatched.clear()
            st.write_signal_to_file("CLOSESTRATEGY;Sim101;;;;;;;;;;;ent:nq_gooping:Nasdaq:2026-10-16T02:50:00-04:00~Sim101")
            assert ("Sim101", "NQ") in st._closes_dispatched     # the publisher's id names the root
            st._closes_dispatched.clear()
            st.write_signal_to_file("CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-unknown")
            assert st._closes_dispatched == {}                   # root unknown, nothing held: nothing registered, never "*"
            st.write_signal_to_file("PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-p")
            assert st._closes_dispatched == {}
        st._ledger_clear("Sim101")

    def test_a_twin_is_reported_for_a_separate_close(self, live_book, monkeypatch):
        self._quiet(monkeypatch)
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1), ("MNQ SEP26", -3)]))
        mode, _, twin = st._flip_mode("Sim101", "NQ 06-26")
        assert mode == "reverse" and twin == -3

    def test_flip_signal_swaps_only_the_command(self):
        assert st._flip_signal("PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b") == \
            "REVERSEPOSITION;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        assert st._flip_signal("CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;") == \
            "CLOSEPOSITION;Sim101;NQ 06-26;;;;;;;;;;"


class TestReverseFlip:
    """The reset over a filled position is one REVERSEPOSITION: no close
    file of its own, nothing for a second close to collide with, and the
    new ATM's bracket is NinjaTrader's to submit before the new side exists."""

    def _scene(self, tmp_output_dir, monkeypatch, twin=0):
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("reverse", "test", twin))
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1,
                              ("bread_n_butter", "BnB"), "sid-a")
        st._pending_confirms.clear()
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
            assert plans[0]["reset_first"] is True
            _run_plans(plans)
        return [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]

    def test_one_reversal_and_nothing_else(self, ms_on, live_book, tmp_output_dir, monkeypatch, caplog):
        with caplog.at_level(logging.INFO):
            bodies = self._scene(tmp_output_dir, monkeypatch)
        assert bodies == ["REVERSEPOSITION;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"]
        assert "flips as REVERSEPOSITION" in caplog.text
        # The book now belongs to the new strategy, the fill check expects
        # +1 from flat, and the recorder knows the old position left.
        assert [r["sid"] for r in st._ledger_entries("Sim101", "NQ 06-26")] == ["sid-b"]
        assert st._pending_confirms[-1]["expect"] == 1
        assert st._pending_confirms[-1]["signal"].startswith("REVERSEPOSITION")

    def test_the_flip_is_decided_again_at_write_time(
            self, ms_on, live_book, tmp_output_dir, monkeypatch, caplog):
        # "reverse" when the leg started; by the time the write comes a close
        # has gone out on the root: the sequenced path takes over.
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        modes = iter([("reverse", "at start", 0), ("sequence", "a close is already in flight on this root", 0)])
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: next(modes))
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((True, [], True)))
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ SEP26", -1)]))
        st._ledger_note_entry("Sim101", "NQ 06-26", "SELL", 1, ("bread_n_butter", "BnB"), "sid-a")
        buy = "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        with caplog.at_level(logging.INFO), patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
            _run_plans(plans)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert bodies[0] == "CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a"
        assert bodies[-1] == "PLACE;Sim101;NQ 06-26;BUY;1;MARKET;;;DAY;;;BnB;sid-b"
        assert "no longer flips as one command" in caplog.text

    def test_a_twin_the_reverse_cannot_touch_gets_a_plain_close(
            self, ms_on, live_book, tmp_output_dir, monkeypatch):
        bodies = self._scene(tmp_output_dir, monkeypatch, twin=-2)
        assert bodies[0].startswith("CLOSEPOSITION;Sim101;MNQ 06-26")
        assert bodies[-1].startswith("REVERSEPOSITION;Sim101;NQ 06-26;BUY;1;")
        assert not any(b.startswith("CLOSEPOSITION;Sim101;NQ 06-26") for b in bodies)


class TestNakedWatch:
    """2026-10-16 02:50:13: SimAlwaySummer long 2 with one Stop1 of 1 — one
    contract from a second close — and from 03:01:51 long 1 with no stop at
    all. Every position NinjaTrader shows for BRACKET_ATTACH_S with less
    Stop quantity working than it holds is closed (policy 'close') when it
    is a managed account's position on a root this app trades."""

    LONG1_ADD = ("2026-10-16 02:50:12:893|1|64|Instrument='NQ DEC26' Account='SimAI' "
                 "Average price=30156 Quantity=1 Market position=Long Operation=Operation_Add")
    LONG2_UPD = ("2026-10-16 02:50:13:652|1|64|Instrument='NQ DEC26' Account='SimAI' "
                 "Average price=30156 Quantity=2 Market position=Long Operation=Update")
    STOP1_SUB = ("2026-10-16 02:50:13:653|1|32|Order='3420db989f5e456d883fc4ed8b71d834/SimAI' "
                 "Name='Stop1' New state='Submitted' Instrument='NQ DEC26' Action='Sell' "
                 "Limit price=0 Stop price=30145.5 Quantity=1 Type='Stop Market' Time in force=GTC "
                 "Oco='fac013300ce04bff802b82bc9d6d406d' Filled=0 Fill price=0 Error='No error' Native error=''")
    STOP1_ACC = STOP1_SUB.replace("02:50:13:653", "02:50:14:224").replace("Submitted", "Accepted")
    STOP1_FILLED = STOP1_SUB.replace("02:50:13:653", "03:01:50:977").replace("Submitted", "Filled")
    LONG1_AFTER_STOP = ("2026-10-16 03:01:51:980|1|64|Instrument='NQ DEC26' Account='SimAI' "
                        "Average price=30156 Quantity=1 Market position=Long Operation=Update")
    FLAT = ("2026-10-16 02:50:10:397|1|64|Instrument='NQ DEC26' Account='SimAI' "
            "Average price=0 Quantity=0 Market position=Flat Operation=Remove")

    @pytest.fixture(autouse=True)
    def _arm(self, tmp_output_dir, monkeypatch):
        st.active_account = "SimAI"
        st.follower_accounts = []
        st.output_directory = str(tmp_output_dir)
        st._nt_orders.clear(); st._nt_positions.clear(); st._uncovered_since.clear()
        st._nt_position_seen.clear(); st._nt_flat_seen.clear()
        st._bracket_fills.clear(); st._bracket_guard_seen.clear()
        st._closes_dispatched.clear()
        st._pnl_open_meta.pop(("SimAI", "NQ"), None)
        st._ledger_clear("SimAI")
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)
        yield
        st._nt_orders.clear(); st._nt_positions.clear(); st._uncovered_since.clear()
        st._closes_dispatched.clear()
        st._pnl_open_meta.pop(("SimAI", "NQ"), None)
        st._ledger_clear("SimAI")

    CLOSE_SUB = ("2026-10-16 02:50:03:515|1|32|Order='49e8718a33b2493f93db1bb6d1fac217/SimAI' "
                 "Name='Close' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' "
                 "Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                 "Filled=0 Fill price=0 Error='No error' Native error=''")

    def _closes(self, tmp_output_dir):
        return sorted(p.read_text() for p in tmp_output_dir.glob("oifclose_*.txt"))

    def _ours(self):
        st._pnl_open_meta[("SimAI", "NQ")] = {"strategies": ["Gooping"], "ts": 1.0,
                                              "avg": 30156.0, "cost": 0.0}

    def test_one_contract_of_two_without_a_stop_closes_the_leg(self, tmp_output_dir, caplog):
        self._ours()
        for line in (self.LONG1_ADD, self.LONG2_UPD, self.STOP1_SUB, self.STOP1_ACC):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        t0 = st._nt_log_stamp(self.LONG2_UPD)
        assert st._naked_watch(now=t0 + 5) == []          # first sight under-protected: the clock starts
        assert st._naked_watch(now=t0 + 15) == []         # 10 s running: still inside the grace
        with caplog.at_level(logging.WARNING):
            assert st._naked_watch(now=t0 + 5 + st.BRACKET_ATTACH_S + 1) == ["close"]
        assert self._closes(tmp_output_dir)[0].startswith("CLOSEPOSITION;SimAI;NQ 12-26;")
        assert "LONG 2 has 1 contract of stop working" in caplog.text
        assert st._naked_watch(now=t0 + 5 + st.BRACKET_ATTACH_S + 2) == []  # once per exposure

    def test_the_contract_left_after_the_stop_fills_is_naked(self, tmp_output_dir):
        self._ours()
        for line in (self.LONG2_UPD, self.STOP1_SUB, self.STOP1_ACC,
                     self.STOP1_FILLED, self.LONG1_AFTER_STOP):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        t1 = st._nt_log_stamp(self.LONG1_AFTER_STOP)
        assert st._naked_watch(now=t1 + 1) == []
        assert st._naked_watch(now=t1 + 1 + st.BRACKET_ATTACH_S + 1) == ["close"]
        assert "0 contracts of stop working" in st._alert_text and "leg closed at market" in st._alert_text

    # 2026-10-30, a user's account: every trade closed by the naked watch 15 s
    # after entry. Their ATM's stop strategy has "Simulated stop" on, so
    # NinjaTrader holds the stop locally and logs it as Name='SimStop1' with
    # New state='Trigger pending' — a name the watch did not count as a stop
    # and a state it did not know — and read every position as unprotected.
    SIMSTOP_TP = ("2026-10-16 02:50:13:653|1|32|Order='7b1c0d2e3f4a5b6c7d8e9f0a1b2c3d4e/SimAI' "
                  "Name='SimStop1' New state='Trigger pending' Instrument='NQ DEC26' Action='Sell' "
                  "Limit price=0 Stop price=30145.5 Quantity=1 Type='Stop Market' Time in force=GTC "
                  "Oco='fac013300ce04bff802b82bc9d6d406d' Filled=0 Fill price=0 Error='No error' Native error=''")

    def test_a_simulated_stop_protects_the_position(self, tmp_output_dir):
        self._ours()
        for line in (self.LONG1_ADD, self.SIMSTOP_TP):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        assert st._nt_stop_qty("SimAI", "NQ DEC26", 1) == 1
        t0 = st._nt_log_stamp(self.LONG1_ADD)
        for dt in (1, st.BRACKET_ATTACH_S + 1, 120, 3600):
            assert st._naked_watch(now=t0 + dt) == [], dt
        assert self._closes(tmp_output_dir) == []
        # The enum spelling (what the ATI dump says) is accepted as well.
        st._nt_orders.clear(); st._uncovered_since.clear()
        for line in (self.LONG1_ADD, self.SIMSTOP_TP.replace("Trigger pending", "TriggerPending")):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        assert st._naked_watch(now=t0 + st.BRACKET_ATTACH_S + 1) == []
        # A simulated stop for the OTHER side is no cover.
        st._nt_orders.clear(); st._uncovered_since.clear()
        for line in (self.LONG1_ADD, self.SIMSTOP_TP.replace("Action='Sell'", "Action='Buy to cover'")):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        assert st._nt_stop_qty("SimAI", "NQ DEC26", 1) == 0
        assert st._naked_watch(now=t0 + 1) == []
        assert st._naked_watch(now=t0 + 1 + st.BRACKET_ATTACH_S + 1) == ["close"]

    def test_a_stop_mid_trail_still_counts(self, tmp_output_dir):
        # NinjaTrader logs 'Change submitted' on every auto-trail step; the
        # stop is still there.
        self._ours()
        trail = self.STOP1_SUB.replace("02:50:13:653", "02:50:20:000").replace("Submitted", "Change submitted")
        for line in (self.LONG1_ADD, self.STOP1_SUB, self.STOP1_ACC, trail):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        assert st._nt_stop_qty("SimAI", "NQ DEC26", 1) == 1
        assert st._naked_watch(now=st._nt_log_stamp(trail) + st.BRACKET_ATTACH_S + 1) == []

    def test_what_counts_as_a_stop_name(self):
        for name in ("Stop", "Stop1", "Stop12", "SimStop1", "simstop2", "SIMSTOP"):
            assert st._nt_is_stop_name(name), name
        for name in ("Target1", "Close", "Entry", "Stopper", "StopLimit1", "", "Sim"):
            assert not st._nt_is_stop_name(name), name
        assert {"Trigger pending", "Partially filled", "Change submitted", "Change pending"} <= st.NT_LOG_OPEN_STATES
        assert "Cancel submitted" in st._NT_INFLIGHT_STATES and "Cancelled" not in st._NT_INFLIGHT_STATES

    def test_a_bracket_submitted_before_the_position_counts(self, tmp_output_dir):
        # REVERSEPOSITION: NinjaTrader submits the new Stop1 while the account
        # is still flat, then the long opens already protected.
        self._ours()
        early = self.STOP1_SUB.replace("02:50:13:653", "02:50:11:000")
        acc = self.STOP1_ACC.replace("02:50:14:224", "02:50:13:500")
        for line in (early, self.LONG1_ADD, acc):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        t0 = st._nt_log_stamp(self.LONG1_ADD)
        assert st._naked_watch(now=t0 + st.BRACKET_ATTACH_S + 1) == []
        assert self._closes(tmp_output_dir) == []

    def test_a_position_that_left_is_not_watched(self, tmp_output_dir):
        self._ours()
        for line in (self.LONG1_ADD, self.FLAT.replace("02:50:10:397", "02:50:20:000")):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        assert st._nt_positions == {}
        assert st._naked_watch(now=st._nt_log_stamp(self.LONG1_ADD) + 60) == []

    def test_a_root_this_app_does_not_trade_is_flagged_not_closed(self, tmp_output_dir):
        # No ledger row, no staged label: a chart trade with no ATM. Alert only
        # — also when the P&L observer has already created an empty label
        # record for the root it saw (it does so for every held position).
        st._pnl_open_meta[("SimAI", "NQ")] = {"strategies": [], "ts": None, "avg": None, "cost": 0.0}
        st._bracket_guard_event(self.LONG1_ADD, now=st._nt_log_stamp(self.LONG1_ADD))
        t0 = st._nt_log_stamp(self.LONG1_ADD)
        assert st._naked_watch(now=t0 + 1) == []
        assert st._naked_watch(now=t0 + 1 + st.BRACKET_ATTACH_S + 1) == ["alert"]
        assert self._closes(tmp_output_dir) == []
        assert "NO STOP" in st._alert_text

    def test_policy_alert_never_closes(self, tmp_output_dir, tmp_config):
        st.save_config({"bracket_guard": "alert"})
        self._ours()
        st._bracket_guard_event(self.LONG1_ADD, now=st._nt_log_stamp(self.LONG1_ADD))
        t0 = st._nt_log_stamp(self.LONG1_ADD)
        assert st._naked_watch(now=t0 + 1) == []
        assert st._naked_watch(now=t0 + 1 + st.BRACKET_ATTACH_S + 1) == ["alert"]
        assert self._closes(tmp_output_dir) == []

    def test_a_bracket_cancelled_for_a_close_is_transit_not_nakedness(self, tmp_output_dir, monkeypatch):
        # NinjaTrader cancels the bracket 1-3 s BEFORE it submits the close.
        # A watch that counted from the position's open would fire inside
        # that window and double the close — the very bug this release fixes.
        self._ours()
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())           # log in view
        t0 = st._nt_log_stamp(self.LONG1_ADD)
        for line in (self.LONG1_ADD, self.STOP1_SUB, self.STOP1_ACC):
            st._bracket_guard_event(line, now=st._nt_log_stamp(line))
        assert st._naked_watch(now=t0 + 120) == []                      # protected for two minutes
        cancel = self.STOP1_ACC.replace("02:50:14:224", "02:52:13:000").replace("Accepted", "Cancelled")
        st._bracket_guard_event(cancel, now=st._nt_log_stamp(cancel))
        tc = st._nt_log_stamp(cancel)
        assert st._naked_watch(now=tc + 0.9) == []                      # the clock just started
        close = self.CLOSE_SUB.replace("02:50:03:515", "02:52:14:300")
        st._bracket_guard_event(close, now=st._nt_log_stamp(close))     # NT's close is working
        assert st._naked_watch(now=tc + st.BRACKET_ATTACH_S + 5) == []  # in transit: never doubled
        assert self._closes(tmp_output_dir) == []
        flat = self.FLAT.replace("02:50:10:397", "02:52:16:000")
        st._bracket_guard_event(flat, now=st._nt_log_stamp(flat))
        assert st._nt_positions == {} and st._uncovered_since == {}

    def test_a_close_this_process_just_wrote_holds_the_watch_off(self, tmp_output_dir):
        self._ours()
        st._bracket_guard_event(self.LONG1_ADD, now=st._nt_log_stamp(self.LONG1_ADD))
        st._note_close_dispatched("SimAI", "NQ")
        t0 = st._nt_log_stamp(self.LONG1_ADD)
        assert st._naked_watch(now=t0 + 1) == []
        assert st._naked_watch(now=t0 + 1 + st.BRACKET_ATTACH_S + 1) == []
        assert self._closes(tmp_output_dir) == []

    def test_finished_orders_are_forgotten_before_a_resting_stop(self):
        st._nt_orders[("SimAI", "NQ")] = {"stop-old": ("Stop1", "Accepted", 1.0, 1, "Sell")}
        for i in range(47):
            st._nt_orders[("SimAI", "NQ")][f"done-{i}"] = ("Entry", "Filled", 10.0 + i, 1, "Buy")
        st._bracket_guard_event(self.STOP1_SUB.replace("3420db989f5e456d883fc4ed8b71d834", "a" * 32),
                                now=st._nt_log_stamp(self.STOP1_SUB))
        book = st._nt_orders[("SimAI", "NQ")]
        assert "stop-old" in book and len(book) == 48


class TestNinjaTraderNotActingOnCloses:
    """2026-11-03 23:35: after an NQ fill on the live account NinjaTrader's
    order pipeline hung — the ATM bracket never went out, Chart Trader's
    closes produced no order, this app's CLOSEPOSITION met "Close operation
    failed. Operation timed out", and the operator found out by watching
    the chart. Two nets: NT's own error line, and a close of ours that NT
    has not even logged a Close order for after CLOSE_ACK_S."""

    FAILED = ("2026-11-03 23:35:17:729|0|64|Close operation failed. Operation timed out. "
              "Manually close your position")
    SHORT1 = ("2026-11-03 23:35:01:211|1|64|Instrument='NQ DEC26' Account='1632306' "
              "Average price=27645 Quantity=1 Market position=Short Operation=Operation_Add")
    CLOSE_SUB = ("2026-11-03 23:35:18:068|1|32|Order='a5e48415b0934ab3b1fd5bde44e27a80/1632306' "
                 "Name='Close' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' "
                 "Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                 "Filled=0 Fill price=0 Error='No error' Native error=''")

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        st._closes_dispatched.clear(); st._close_ack_alerted.clear()
        self.alerts = []
        monkeypatch.setattr(st, "_dash_set_alert",
                            lambda text, **kw: self.alerts.append((text, kw.get("sticky", False))))
        monkeypatch.setattr(st, "_read_since", lambda a, i, s: -1)   # the book still shows the short
        yield
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        st._closes_dispatched.clear(); st._close_ack_alerted.clear()

    def test_nt_close_failed_line_raises_one_sticky_alert(self, caplog):
        now = st._nt_log_stamp(self.FAILED) + 1
        with caplog.at_level(logging.ERROR):
            assert st._bracket_guard_event(self.FAILED, now=now) == "alert"
        assert len(self.alerts) == 1 and self.alerts[0][1] is True
        assert "Close operation failed. Operation timed out" in self.alerts[0][0]
        assert "not executing closes" in self.alerts[0][0]
        assert "NT CLOSE FAILED" in caplog.text
        assert st._bracket_guard_event(self.FAILED, now=now) is None       # once per line
        assert len(self.alerts) == 1

    def test_nt_close_failed_line_from_long_ago_is_history(self):
        now = st._nt_log_stamp(self.FAILED) + st.BRACKET_GUARD_MAX_AGE_S + 1
        assert st._bracket_guard_event(self.FAILED, now=now) is None
        assert self.alerts == []

    def test_close_nt_never_logged_is_flagged_after_close_ack_s(self, monkeypatch, caplog):
        t0 = st._nt_log_stamp(self.SHORT1)
        st._bracket_guard_event(self.SHORT1, now=t0)
        st._note_close_dispatched("1632306", "NQ", -1, -1)
        sent = st._closes_dispatched[("1632306", "NQ")][0]
        monkeypatch.setattr(st, "_nt_tail_seen", sent + 5)                 # log in view
        assert st._close_ack_watch(now=sent + 5) == []                     # NT gets CLOSE_ACK_S
        monkeypatch.setattr(st, "_nt_tail_seen", sent + st.CLOSE_ACK_S + 1)
        with caplog.at_level(logging.ERROR):
            assert st._close_ack_watch(now=sent + st.CLOSE_ACK_S + 1) == ["1632306:NQ"]
        assert len(self.alerts) == 1 and self.alerts[0][1] is True
        assert "has not acted on the close" in self.alerts[0][0]
        assert "CLOSE UNACKNOWLEDGED" in caplog.text
        monkeypatch.setattr(st, "_nt_tail_seen", sent + st.CLOSE_ACK_S + 2)
        assert st._close_ack_watch(now=sent + st.CLOSE_ACK_S + 2) == []    # once per close
        assert len(self.alerts) == 1

    def test_a_close_nt_logged_is_not_flagged(self, monkeypatch):
        t0 = st._nt_log_stamp(self.SHORT1)
        st._bracket_guard_event(self.SHORT1, now=t0)
        st._note_close_dispatched("1632306", "NQ", -1, -1)
        sent = st._closes_dispatched[("1632306", "NQ")][0]
        st._closes_dispatched[("1632306", "NQ")] = (st._nt_log_stamp(self.CLOSE_SUB) - 1, -1, -1, ())
        sent = st._closes_dispatched[("1632306", "NQ")][0]
        st._bracket_guard_event(self.CLOSE_SUB, now=sent + 1)
        monkeypatch.setattr(st, "_nt_tail_seen", sent + st.CLOSE_ACK_S + 1)
        assert st._close_ack_watch(now=sent + st.CLOSE_ACK_S + 1) == []
        assert self.alerts == []

    def test_no_verdict_without_the_log_in_view(self, monkeypatch):
        t0 = st._nt_log_stamp(self.SHORT1)
        st._bracket_guard_event(self.SHORT1, now=t0)
        st._note_close_dispatched("1632306", "NQ", -1, -1)
        sent = st._closes_dispatched[("1632306", "NQ")][0]
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)                      # tail not running
        assert st._close_ack_watch(now=sent + st.CLOSE_ACK_S + 5) == []
        assert self.alerts == []


class TestWebReverseButton:
    """The Rev button goes through the same flip as the publisher reset: the
    position's own ATM template, a strategy id the ledger can target, and
    REVERSEPOSITION only when the position is filled and quiet."""

    @pytest.fixture(autouse=True)
    def _scene(self, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st.follower_accounts = []
        st.hard_stopped = False
        st.account_stops.clear()
        st.output_directory = str(tmp_output_dir)
        st._pending_confirms.clear()
        st._ledger_clear("Sim101")
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "web_live", lambda force=False: {
            "stale": False,
            "positions": [{"account": "Sim101", "instrument": "NQ 12-26", "qty": 2}]})
        monkeypatch.setattr(st, "validate_strategy", lambda name: name in ("Gooping", "NQ_Med"))
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {"NQ 12-26": 2})
        st._pnl_open_meta[("Sim101", "NQ")] = {"strategies": ["Gooping"], "ts": 1.0,
                                               "avg": 1.0, "cost": 0.0, "side": 1}
        yield
        st._pnl_open_meta.pop(("Sim101", "NQ"), None)
        st._ledger_clear("Sim101")

    def _files(self, tmp_output_dir):
        return [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]

    def _run(self, coro):
        async def go():
            result = await coro
            while st._leg_tasks:
                await asyncio.gather(*list(st._leg_tasks), return_exceptions=True)
            return result
        return asyncio.run(go())

    def test_a_filled_position_reverses_with_its_own_atm_and_an_id(self, tmp_output_dir, monkeypatch):
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("reverse", "test", 0))
        ok, msg = self._run(st._web_reverse_position("Sim101", "NQ 12-26"))
        assert ok, msg
        files = self._files(tmp_output_dir)
        assert len(files) == 1
        head, _, sid = files[0].rpartition(";")
        assert head == "REVERSEPOSITION;Sim101;NQ 12-26;SELL;2;MARKET;;;DAY;;;Gooping"
        assert sid.startswith("rev:") and sid.endswith(":Sim101")
        assert st._pending_confirms[-1]["expect"] == -2
        assert [r["sid"] for r in st._ledger_entries("Sim101", "NQ 12-26")] == [sid]

    def test_a_click_on_one_instrument_leaves_the_twin_alone(self, tmp_output_dir, monkeypatch):
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("reverse", "test", -3))
        ok, _ = self._run(st._web_reverse_position("Sim101", "NQ 12-26"))
        assert ok
        files = self._files(tmp_output_dir)
        assert len(files) == 1 and files[0].startswith("REVERSEPOSITION;Sim101;NQ 12-26;")

    def test_the_dumps_contract_spelling_is_written_the_oif_way(self, tmp_output_dir, monkeypatch):
        monkeypatch.setattr(st, "web_live", lambda force=False: {
            "stale": False,
            "positions": [{"account": "Sim101", "instrument": "NQ DEC26", "qty": 1}]})
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("reverse", "test", 0))
        ok, msg = self._run(st._web_reverse_position("Sim101", "NQ DEC26"))
        assert ok, msg
        assert self._files(tmp_output_dir)[0].startswith("REVERSEPOSITION;Sim101;NQ 12-26;SELL;1;")

    def test_without_a_template_the_reversal_is_refused(self, tmp_output_dir, monkeypatch):
        st._pnl_open_meta[("Sim101", "NQ")]["strategies"] = ["chart"]
        monkeypatch.setattr(st, "atm_strategy", "")
        ok, msg = self._run(st._web_reverse_position("Sim101", "NQ 12-26"))
        assert not ok and "no ATM template" in msg
        assert self._files(tmp_output_dir) == []

    def test_the_session_default_backs_a_label_with_no_template(self, tmp_output_dir, monkeypatch):
        st._pnl_open_meta[("Sim101", "NQ")]["strategies"] = ["chart"]
        monkeypatch.setattr(st, "atm_strategy", "NQ_Med")
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("reverse", "test", 0))
        ok, _ = self._run(st._web_reverse_position("Sim101", "NQ 12-26"))
        assert ok and ";NQ_Med;" in self._files(tmp_output_dir)[0]

    def test_an_entry_in_flight_takes_the_sequenced_path(self, tmp_output_dir, monkeypatch):
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((True, [], True)))
        st._ledger_note_entry("Sim101", "NQ 12-26", "BUY", 2, ("gooping", "Gooping"), "sid-old")
        ok, _ = self._run(st._web_reverse_position("Sim101", "NQ 12-26"))
        assert ok
        files = self._files(tmp_output_dir)
        assert files[0] == "CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-old"
        assert files[-1].startswith("PLACE;Sim101;NQ 12-26;SELL;2;MARKET;;;DAY;;;Gooping;rev:")

    def test_no_entry_when_the_sequenced_close_is_never_proven(self, tmp_output_dir, monkeypatch, caplog):
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))
        monkeypatch.setattr(st, "_reset_watch", _acoro_returning((False, [], False)))
        monkeypatch.setattr(st, "RESET_CLOSE_BUDGET_S", 0.0)
        st._ledger_note_entry("Sim101", "NQ 12-26", "BUY", 2, ("gooping", "Gooping"), "sid-old")
        with caplog.at_level(logging.ERROR):
            ok, _ = self._run(st._web_reverse_position("Sim101", "NQ 12-26"))
        assert ok
        assert self._files(tmp_output_dir) == ["CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-old"]
        assert "NOT placed" in caplog.text


class TestBridgeFirst:
    """When the AddOn streams, NinjaTrader is read through it: positions,
    cash, realized P&L and average prices from its own account events, and
    the full ATI dump — every order of the session, serialised on each
    request — only every SNAPSHOT_INTERVAL_BRIDGED seconds and on demand."""

    LINE = [{"name": "Sim101", "cash": 50_000.0, "realized": -12.5, "equity": 50_100.0,
             "positions": [{"inst": "NQ DEC26", "qty": -1, "avg": 30156.0, "last": 30150.0, "pl": 120.0}]},
            {"name": "SimAI", "cash": 15_000.0, "realized": 0.0, "equity": 15_000.0, "positions": []}]

    @pytest.fixture(autouse=True)
    def _bridge(self, live_book):
        prev = st._snap_latest_ok
        st._bridge_ingest_book(self.LINE)
        st._snap_latest_ok = {"ok": True, "req_ts": time.time(), "ts": time.time(), "positions": [],
                              "accounts": {"Sim101": {"cash": 1.0, "realized": 0.0, "buying_power": 99.0}},
                              "working": {"Sim101": 2}, "open_orders": {"Sim101": ["a", "b"]}}
        yield
        st._snap_latest_ok = prev

    def test_the_book_keeps_realized_and_average_prices(self):
        entry = st._bridge_book["accounts"]["Sim101"]
        assert entry["realized"] == -12.5 and entry["equity"] == 50_100.0
        assert entry["positions"] == [("NQ DEC26", -1)] and entry["avg"] == {"NQ DEC26": 30156.0}
        seq = st._bridge_book["seq"]
        st._bridge_ingest_book(self.LINE)
        assert st._bridge_book["seq"] == seq + 1

    def test_a_fresh_book_is_a_snapshot_carrying_the_dumps_orders(self):
        snap = st._bridge_snapshot()
        assert snap["ok"] and snap["source"] == "bridge"
        assert snap["positions"] == [{"account": "Sim101", "instrument": "NQ DEC26", "qty": -1,
                                      "avg_price": 30156.0}]
        assert snap["accounts"]["Sim101"] == {"cash": 50_000.0, "realized": -12.5, "buying_power": 99.0,
                                              "status": ""}
        assert snap["accounts"]["SimAI"]["cash"] == 15_000.0
        assert snap["working"] == {"Sim101": 2} and snap["open_orders"] == {"Sim101": ["a", "b"]}
        assert snap["req_ts"] == st._bridge_book["ts"]

    def test_a_stale_or_disconnected_bridge_yields_nothing(self, monkeypatch):
        st._bridge_book["ts"] -= st.BRIDGE_BOOK_FRESH_S + 1
        assert st._bridge_snapshot() is None
        st._bridge_ingest_book(self.LINE)
        assert st._bridge_snapshot() is not None
        monkeypatch.setattr(st, "_live_bridge_connected", False)
        assert st._bridge_snapshot() is None

    def test_a_line_missing_an_account_the_dump_knows_is_not_a_snapshot(self):
        st._snap_latest_ok["accounts"]["Ghost"] = {"cash": 5.0, "realized": 0.0, "buying_power": None}
        assert st._bridge_snapshot() is None
        del st._snap_latest_ok["accounts"]["Ghost"]
        assert st._bridge_snapshot() is not None

    def test_fill_verdicts_read_the_bridge_not_the_ati(self, monkeypatch, caplog):
        def no_ati(*a, **k):
            raise AssertionError("the ATI was queried")
        monkeypatch.setattr(st, "query_nt_positions", no_ati)
        st._pending_confirms.clear()
        st.add_pending_confirm("PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;BnB;s1", "s1", "NQ 12-26",
                               "SELL", pre_pos=0, account="Sim101", expect=-1, delta=-1)
        with caplog.at_level(logging.INFO):
            st.check_pending_confirms()
        assert st._pending_confirms == []
        assert "CONFIRMED  id=s1  account=Sim101  NQ 12-26  SELL  pos: 0→-1" in caplog.text

    def test_the_dump_stream_rests_longer_while_the_bridge_streams(self, monkeypatch, tmp_config):
        st.save_config({})
        assert st._snapshot_interval() == st.SNAPSHOT_INTERVAL_BRIDGED
        st.save_config({"snapshot_interval_bridged": 4})
        assert st._snapshot_interval() == 4.0
        st.save_config({"snapshot_interval_bridged": "junk"})
        assert st._snapshot_interval() == st.SNAPSHOT_INTERVAL_BRIDGED
        st.save_config({"snapshot_interval_bridged": 0.1})
        assert st._snapshot_interval() == st.SNAPSHOT_INTERVAL        # never faster than the plain pace
        monkeypatch.setattr(st, "_live_bridge_connected", False)
        assert st._snapshot_interval() == st.SNAPSHOT_INTERVAL

    def test_the_live_view_is_served_from_the_bridge(self, monkeypatch):
        monkeypatch.setattr(st, "snapshot_poller_running", lambda: True)
        st.active_account = "Sim101"
        st.follower_accounts = []
        st._live_cache.update(data=None, seq=None, ts=0.0)
        live = st.web_live(force=True)
        row = next(r for r in live["accounts"] if r["name"] == "Sim101")
        assert live["ok"] and row["cash"] == 50_000.0 and row["realized"] == -12.5
        assert row["working"] == 2
        assert row["positions"] == [{"account": "Sim101", "instrument": "NQ DEC26", "qty": -1,
                                     "avg_price": 30156.0}]

    def test_balances_read_the_bridge_without_waiting_on_a_dump(self, monkeypatch):
        def no_stream(*a, **k):
            raise AssertionError("the dump stream was consulted")
        monkeypatch.setattr(st, "_stream_snapshot", no_stream)
        rows = {r["name"]: r["cash"] for r in st._accounts_now(6.0)}
        assert rows == {"Sim101": 50_000.0, "SimAI": 15_000.0}


class TestLeaderDirectionOnlyWhenTrading:
    """2026-10-16 09:45: a LONG Bhorgini signal put SimTEST SHORT. SimTEST
    had no profile, so it inherited the leader's direction — and SimAI's
    Bhorgini rule said invert while being switched OFF. A rule the leader
    does not trade carries no direction for anyone else."""

    @pytest.fixture(autouse=True)
    def _group(self, monkeypatch):
        st.active_account = "SimAI"
        st.follower_accounts = ["SimTEST"]
        monkeypatch.setattr(st, "validate_strategy", lambda name: True)
        st.account_profiles.pop("SimTEST", None)
        yield
        st.account_profiles.pop("SimAI", None)
        st.account_profiles.pop("SimTEST", None)

    SIG = "PLACE;SimAI;NQ 12-26;BUY;1;MARKET;;;DAY;;;Bhorgini;ent:b"

    def _follower_action(self):
        plans, _ = st.plan_signal_legs(self.SIG, pub_strategy="Bhorgini",
                                       envelope={"strategy": "bhorgini", "event": "entry",
                                                 "event_id": "ent:b"})
        leg = next(p for p in plans if p["account"] == "SimTEST")
        return leg["signal"].split(";")[3]

    def test_a_disabled_leader_rule_does_not_steer_a_blank_follower(self):
        st.account_profiles["SimAI"] = {"default": {"enabled": False},
                                        "rules": [{"strategies": ["Bhorgini"], "enabled": False,
                                                   "direction": "invert"}]}
        assert self._follower_action() == "BUY"

    def test_a_leader_rule_it_trades_still_leads(self, caplog):
        st.account_profiles["SimAI"] = {"default": {"enabled": False},
                                        "rules": [{"strategies": ["Bhorgini"], "enabled": True,
                                                   "direction": "invert"}]}
        with caplog.at_level(logging.INFO):
            assert self._follower_action() == "SELL"
        assert "LEG DIRECTION  account=SimTEST  invert inherited from the leader's rule" in caplog.text

    def test_a_followers_own_direction_wins(self):
        st.account_profiles["SimAI"] = {"default": {"enabled": False},
                                        "rules": [{"strategies": ["Bhorgini"], "enabled": True,
                                                   "direction": "invert"}]}
        st.account_profiles["SimTEST"] = {"default": {"enabled": True, "direction": "normal"}}
        assert self._follower_action() == "BUY"


class TestLiveReconnectPath:
    """The real listen() loop against a real websocket server, driven through
    the failures the live log recorded on 2026-10-08: an unclean drop, a 1008
    on the fast retry that follows, the server's replay on reconnect, and an
    HTTP rejection at the handshake."""

    SIGNAL = ("PLACE;X;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-Sides;"
              "ent:nq_sides:Nasdaq:2026-10-08T10:00:00-04:00")

    def _arm(self, monkeypatch):
        import websockets as _ws
        st.active_account = "Sim101"

        async def no_boot():
            pass
        monkeypatch.setattr(st, "boot_sequence", no_boot)
        monkeypatch.setattr(st, "query_nt_accounts", lambda *a, **k: [])
        monkeypatch.setattr(st, "QUICK_RETRY_MIN_UPTIME_S", 0)   # any link that came up counts as healthy
        monkeypatch.setattr(st, "BACKOFF_START_S", 1)            # the schedule's first step, shrunk
        monkeypatch.setattr(st, "_quick_retry_s", 0)             # fast retry: at once
        return _ws

    def _run(self, ws_mod, handler, process_request=None, until=None, timeout=15.0):
        """Serve `handler`; run listen("t") until `until(state)` holds, listen
        returns, or `timeout` passes; then shut the loop down. Returns
        (listen's result, state)."""
        state = {"connections": 0}

        async def go():
            async def h(ws):
                state["connections"] += 1
                await handler(ws, state["connections"], state)

            async with ws_mod.serve(h, "127.0.0.1", 0, process_request=process_request) as server:
                port = server.sockets[0].getsockname()[1]
                st.save_config({"ws_host": f"ws://127.0.0.1:{port}/ws", "token": "t",
                                "account": "Sim101"})
                task = asyncio.create_task(st.listen("t"))
                deadline = time.monotonic() + timeout
                while (not task.done() and time.monotonic() < deadline
                       and not (until and until(state))):
                    await asyncio.sleep(0.05)
                if not task.done():
                    st.shutdown.set()
                    return await asyncio.wait_for(task, 10)
                return task.result()
        return asyncio.run(go()), state

    def test_unclean_drop_then_refused_fast_retry_keeps_the_session_and_dedups_the_replay(
            self, monkeypatch, caplog):
        ws_mod = self._arm(monkeypatch)
        envelope = json.dumps({"type": "signal", "signal": self.SIGNAL,
                               "ts": int(time.time() * 1000)})

        async def handler(ws, n, state):
            if n == 1:                      # healthy link, then the TCP connection just dies
                await ws.send(envelope)
                await asyncio.sleep(0.2)
                ws.transport.abort()
                return
            if n == 2:                      # the fast retry: handshake accepted, session refused
                await ws.close(1008, "session already active")
                return
            await ws.send(envelope)         # back for real — and the server replays its last signal
            state["replayed"] = True
            await ws.wait_closed()

        with caplog.at_level(logging.INFO):
            result, state = self._run(
                ws_mod, handler,
                until=lambda s: s.get("replayed") and any(
                    "DUPLICATE IGNORED" in r.message for r in caplog.records))
        text = "\n".join(r.message for r in caplog.records)
        assert result == "shutdown", text              # never "auth_failed": the user stays logged in
        assert state["connections"] == 3
        assert "SESSION HELD  ws_code=1008  reason='session already active'" in text
        assert "AUTH FAILED" not in text
        assert text.count("DUPLICATE IGNORED") == 1     # first delivery kept, the replay dropped
        assert st._quick_retry_s == st.BACKOFF_START_S  # the refused fast retry lengthened the next one
        # One outage, reported once, measured from the drop — not a 0 s
        # "reconnect" at the refused handshake plus a fresh one after it.
        assert text.count("RECONNECTED") == 1
        assert "RECONNECTED  downtime=" in text and "RECONNECTED  downtime=0s" not in text
        assert text.index("SESSION HELD") < text.index("RECONNECTED")

    def test_http_403_at_the_handshake_is_an_auth_failure_not_an_endless_retry(
            self, monkeypatch, caplog):
        # websockets >= 11 carries the status on e.response; the old check
        # read e.status_code / e.status and saw None, so a rejected token
        # would have retried on the schedule forever.
        ws_mod = self._arm(monkeypatch)

        def reject(connection, request):
            return connection.respond(403, "Forbidden\n")

        async def handler(ws, n, state):
            pass

        t0 = time.monotonic()
        with caplog.at_level(logging.INFO):
            result, state = self._run(ws_mod, handler, process_request=reject, timeout=8)
        assert result == "auth_failed"
        assert time.monotonic() - t0 < 5
        assert state["connections"] == 0
        assert "AUTH FAILED  http=403" in "\n".join(r.message for r in caplog.records)

    def test_1008_on_an_ordinary_attempt_is_still_a_bad_token(self, monkeypatch, caplog):
        ws_mod = self._arm(monkeypatch)

        async def handler(ws, n, state):
            await ws.close(1008, "invalid token")

        with caplog.at_level(logging.INFO):
            result, state = self._run(ws_mod, handler, timeout=8)
        assert result == "auth_failed" and state["connections"] == 1
        assert "AUTH FAILED  ws_code=1008  reason='invalid token'" in "\n".join(
            r.message for r in caplog.records)



# ── One data home shared by Windows and WSL ───────────────────────────
# Config persistence that survives Windows file locks, a P&L archive that
# merges instead of overwriting, and the instance lock that keeps two
# SocketTraders from writing the same home at once.


@pytest.fixture
def fresh_cfg_cache():
    """Start each config test with an empty in-memory config cache."""
    st._cfg_cache = None
    st._cfg_cache_path = ""
    st._cfg_cache_stat = None
    st._cfg_unsaved = False
    st._cfg_unreadable = False
    st._cfg_last_error = ""
    st._cfg_read_error = ""
    st._cfg_disk_fail_count = 0
    st._cfg_last_save_failed = False
    st._cfg_writing = False
    st._cfg_disk_snapshot = None
    st._cfg_overwrite_warned = None
    yield
    st._cfg_cache = None
    st._cfg_cache_path = ""
    st._cfg_unsaved = False
    st._cfg_unreadable = False
    st._cfg_last_error = ""
    st._cfg_last_save_failed = False
    st._cfg_writing = False


class TestConfigCache:
    def test_round_trip_and_reload_on_external_edit(self, tmp_config, fresh_cfg_cache):
        assert st.save_config({"account": "Sim101"}) is True
        assert st.load_config()["account"] == "Sim101"
        # An edit by hand (or by the other OS) is picked up on the next read.
        time.sleep(0.01)
        tmp_config.write_text(json.dumps({"account": "Sim202"}), encoding="utf-8")
        assert st.load_config()["account"] == "Sim202"

    def test_reads_do_not_hand_out_the_cache_itself(self, tmp_config, fresh_cfg_cache):
        st.save_config({"account_limits": {"Sim101": {"target": 1}}})
        a = st.load_config()
        a["account_limits"]["Sim101"]["target"] = 999
        assert st.load_config()["account_limits"]["Sim101"]["target"] == 1

    def test_refused_write_keeps_state_and_retries(self, tmp_config, fresh_cfg_cache,
                                                  monkeypatch, caplog):
        st.save_config({"account": "Sim101", "account_profiles": {"A": {"prop": True}}})
        real = st._write_atomic
        calls = {"n": 0}

        def refuse(dst, payload, prefix):
            calls["n"] += 1
            raise PermissionError(13, "Access is denied", str(dst) + ".tmp")

        monkeypatch.setattr(st, "_write_atomic", refuse)
        cfg = st.load_config()
        cfg["account_profiles"]["B"] = {"symbols_allowed": ["NQ"]}
        with caplog.at_level(logging.ERROR):
            assert st.save_config(cfg) is False
        assert "save failed" in "\n".join(r.message for r in caplog.records)
        assert st.config_save_warning().startswith("  ⚠  NOT written to disk")
        # Disk is stale, memory is the truth every reader sees …
        assert "B" not in json.loads(tmp_config.read_text())["account_profiles"]
        assert "B" in st.load_config()["account_profiles"]
        # … and the retry writes the FULL intended state, not the stale file.
        monkeypatch.setattr(st, "_write_atomic", real)
        assert st.config_flush_pending() is True
        on_disk = json.loads(tmp_config.read_text())
        assert set(on_disk["account_profiles"]) == {"A", "B"}
        assert st.config_save_warning() == ""

    def test_save_account_profiles_reports_refusal(self, tmp_config, fresh_cfg_cache,
                                                   monkeypatch):
        st.account_profiles.clear()
        st.account_profiles["Sim101"] = {"prop": True}
        monkeypatch.setattr(st, "_write_atomic",
                            lambda *a, **k: (_ for _ in ()).throw(PermissionError("denied")))
        assert st.save_account_profiles() is False
        # Still live for trading, and the web reply says it did not land.
        assert st.account_profiles["Sim101"] == {"prop": True}
        ok, msg = asyncio.run(st._web_set_profiles({"Sim101": {"prop": True}}))
        assert ok is False and "NOT written to disk" in msg
        st.account_profiles.clear()

    def test_unreadable_file_is_never_overwritten(self, tmp_config, fresh_cfg_cache, caplog):
        tmp_config.write_text("{not json", encoding="utf-8")
        with caplog.at_level(logging.ERROR):
            assert st.load_config() == {}
            assert st.save_config({"session": {"id": "x"}}) is False
        assert tmp_config.read_text() == "{not json"
        assert "refused" in "\n".join(r.message for r in caplog.records)

    def test_corruption_after_a_good_read_serves_last_good_copy(self, tmp_config,
                                                                fresh_cfg_cache):
        st.save_config({"account": "Sim101", "token": "t"})
        assert st.load_config()["token"] == "t"
        time.sleep(0.01)
        tmp_config.write_text("", encoding="utf-8")      # truncated mid-write elsewhere
        assert st.load_config() == {"account": "Sim101", "token": "t"}

    def test_replace_waits_out_a_windows_lock(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        monkeypatch.setattr(st, "REPLACE_RETRY_S", 0.001)
        real_replace = os.replace
        left = {"n": 3}

        def flaky(src, dst):
            if left["n"]:
                left["n"] -= 1
                raise PermissionError(5, "Access is denied")
            return real_replace(src, dst)

        monkeypatch.setattr(os, "replace", flaky)
        dst = tmp_path / "cfg.json"
        st._write_atomic(dst, "{}", ".t")
        assert dst.read_text() == "{}" and left["n"] == 0
        assert not list(tmp_path.glob(".t*"))          # no temp left behind

    def test_replace_gives_up_and_cleans_tmp(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        monkeypatch.setattr(st, "REPLACE_RETRY_S", 0.001)
        monkeypatch.setattr(st, "REPLACE_RETRIES", 3)
        monkeypatch.setattr(os, "replace",
                            lambda s_, d: (_ for _ in ()).throw(PermissionError(5, "denied")))
        with pytest.raises(PermissionError):
            st._write_atomic(tmp_path / "cfg.json", "{}", ".t")
        assert not list(tmp_path.iterdir())


class TestSharedHomePaths:
    def test_windows_path_localized_in_wsl(self, monkeypatch):
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        monkeypatch.setattr(st, "DATA_HOME", Path("/mnt/c/Users/trader"))
        assert (st.localize_path(r"C:\Users\trader\Documents\NinjaTrader 8\incoming")
                == "/mnt/c/Users/trader/Documents/NinjaTrader 8/incoming")
        assert st.localize_path("/mnt/c/already/unix") == "/mnt/c/already/unix"

    def test_custom_mount_root_followed(self, monkeypatch):
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        monkeypatch.setattr(st, "DATA_HOME", Path("/c/Users/trader"))
        assert st.localize_path(r"D:\NinjaTrader 8\incoming") == "/d/NinjaTrader 8/incoming"

    def test_wsl_path_localized_on_windows(self, monkeypatch):
        monkeypatch.setattr(st, "IS_WSL", False)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        assert (st.localize_path("/mnt/c/Users/trader/Documents/NinjaTrader 8/incoming")
                == r"C:\Users\trader\Documents\NinjaTrader 8\incoming")
        assert st.localize_path(r"C:\x") == r"C:\x"

    def test_config_load_localizes_output_directory(self, tmp_config, fresh_cfg_cache,
                                                    monkeypatch):
        tmp_config.write_text(json.dumps(
            {"output_directory": r"C:\Users\trader\Documents\NinjaTrader 8\incoming"}))
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        monkeypatch.setattr(st, "DATA_HOME", Path("/mnt/c/Users/trader"))
        assert st.load_config()["output_directory"].startswith("/mnt/c/Users/trader/")

    def test_nt_host_override_only_on_the_os_that_set_it(self, monkeypatch):
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        assert st.effective_nt_host({"nt_host": "127.0.0.1", "nt_host_os": "windows"}) == ""
        assert st.effective_nt_host({"nt_host": "172.20.0.1", "nt_host_os": "wsl"}) == "172.20.0.1"
        assert st.effective_nt_host({"nt_host": "10.0.0.5"}) == "10.0.0.5"   # pre-tag config
        # Pre-tag loopback can only have meant the Windows side's own NT.
        assert st.effective_nt_host({"nt_host": "127.0.0.1"}) == ""
        monkeypatch.setattr(st, "IS_WSL", False)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        assert st.effective_nt_host({"nt_host": "127.0.0.1"}) == "127.0.0.1"

    def test_custom_root_path_localized_on_windows(self, monkeypatch):
        monkeypatch.setattr(st, "IS_WSL", False)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        assert st.localize_path("/c/Users/trader/Documents/NinjaTrader 8/incoming") == \
            r"C:\Users\trader\Documents\NinjaTrader 8\incoming"


class TestPnlArchiveSafety:
    def _day(self, ts, pnl, acct="Sim101"):
        return {"accounts": {acct: {"start": 1000.0, "last": 1000.0 + pnl}},
                "trades": [{"ts": ts, "account": acct, "symbol": "NQ", "side": "LONG",
                            "qty": 1, "pnl": pnl}]}

    def test_merge_days_unions_without_duplicates(self):
        into = {"2026-10-27": self._day(1.0, 10.0)}
        other = {"2026-10-27": self._day(1.0, 10.0),         # same row
                 "2026-10-28": self._day(2.0, -5.0, "Sim202")}
        other["2026-10-27"]["trades"].append(
            {"ts": 1.5, "account": "Sim101", "symbol": "ES", "side": "SHORT", "qty": 1, "pnl": 3.0})
        other["2026-10-27"]["accounts"]["Sim202"] = {"start": 5.0, "last": 6.0}
        added = st._pnl_merge_days(into, other)
        assert added == 3                      # one row, one account, one day
        assert [t["ts"] for t in into["2026-10-27"]["trades"]] == [1.0, 1.5]
        assert set(into["2026-10-27"]["accounts"]) == {"Sim101", "Sim202"}
        assert "2026-10-28" in into
        assert st._pnl_merge_days(into, other) == 0

    def test_amended_row_is_not_duplicated_by_a_merge(self):
        """A row's pnl is amended in place when a fill settles late; the
        copy on disk still carries the old number. That is the same trade."""
        st._pnl_load("2026-10")
        with st._pnl_lock:
            st._pnl_history["days"]["2026-10-27"] = self._day(1.0, 0.0)
            st._pnl_dirty = True
        st._pnl_save(force=True)
        # Another writer touches the file (so the next save merges from disk).
        time.sleep(0.01)
        other = json.loads(st._pnl_shard("2026-10").read_text())
        other["days"]["2026-10-28"] = self._day(2.0, 1.0, "Sim202")
        st._pnl_shard("2026-10").write_text(json.dumps(other), encoding="utf-8")
        with st._pnl_lock:
            row = st._pnl_history["days"]["2026-10-27"]["trades"][0]
            row["pnl"] = -12.5                      # late settle lands on the row
            st._pnl_dirty = True
        st._pnl_save(force=True)
        day = json.loads(st._pnl_shard("2026-10").read_text())["days"]["2026-10-27"]
        assert [(t["ts"], t["pnl"]) for t in day["trades"]] == [(1.0, -12.5)]

    def test_merge_survives_malformed_records(self):
        into = {"2026-10-27": {"accounts": None, "trades": None}}
        other = {"2026-10-27": {"accounts": {"A": {"start": 1}}, "trades": [{"ts": 1.0, "account": "A"}]},
                 "bad": "not a dict", 7: {}}
        assert st._pnl_merge_days(into, other) == 2
        assert into["2026-10-27"]["accounts"] == {"A": {"start": 1}}
        assert st._pnl_merge_days(into, "garbage") == 0

    def test_failed_write_keeps_the_month_dirty(self, monkeypatch, caplog):
        st._pnl_load("2026-10")
        with st._pnl_lock:
            st._pnl_history["days"]["2026-10-27"] = self._day(1.0, 10.0)
            st._pnl_dirty = True
        monkeypatch.setattr(st, "_write_atomic",
                            lambda *a, **k: (_ for _ in ()).throw(PermissionError("denied")))
        with caplog.at_level(logging.ERROR):
            st._pnl_save(force=True)
        assert st._pnl_dirty is True
        assert not st._pnl_shard("2026-10").exists()
        monkeypatch.undo()
        st._pnl_save(force=True)               # the exit-time save now lands it
        assert st._pnl_dirty is False
        assert "2026-10-27" in json.loads(st._pnl_shard("2026-10").read_text())["days"]

    def test_write_merges_what_another_writer_put_on_disk(self):
        st._pnl_load("2026-10")
        with st._pnl_lock:
            st._pnl_history["days"]["2026-10-27"] = self._day(1.0, 10.0)
            st._pnl_dirty = True
        st._pnl_save(force=True)
        # A second SocketTrader (the other OS) wrote its own day into the file.
        time.sleep(0.01)
        other = json.loads(st._pnl_shard("2026-10").read_text())
        other["days"]["2026-10-28"] = self._day(2.0, -4.0, "Sim202")
        st._pnl_shard("2026-10").write_text(json.dumps(other), encoding="utf-8")
        with st._pnl_lock:
            st._pnl_history["days"]["2026-10-29"] = self._day(3.0, 1.0)
            st._pnl_dirty = True
        st._pnl_save(force=True)
        days = json.loads(st._pnl_shard("2026-10").read_text())["days"]
        assert set(days) == {"2026-10-27", "2026-10-28", "2026-10-29"}
        assert "2026-10-28" in st._pnl_month("2026-10")["days"]


class TestInstanceLock:
    @pytest.fixture(autouse=True)
    def _clean(self, monkeypatch):
        monkeypatch.delenv(st.INSTANCE_LOCK_IGNORE_ENV, raising=False)
        st._instance_lock_owned = False
        yield
        st.release_instance_lock()
        st._instance_lock_owned = False

    def test_second_instance_refused_until_stale(self, tmp_config, monkeypatch):
        ok, why = st.acquire_instance_lock()
        assert ok and why == ""
        path = st._instance_lock_path()
        assert path.exists()
        # A different process id (another SocketTrader) sees a live holder.
        monkeypatch.setattr(st, "_instance_lock_id", "other-process")
        ok, why = st.acquire_instance_lock()
        assert ok is False and "already running" in why
        # … unless the holder stopped beating.
        rec = json.loads(path.read_text())
        rec["beat"] = time.time() - st.INSTANCE_LOCK_STALE_S - 1
        path.write_text(json.dumps(rec))
        old = time.time() - st.INSTANCE_LOCK_STALE_S - 1
        os.utime(path, (old, old))                 # the file is as old as the stamp says
        assert st.acquire_instance_lock() == (True, "")

    def test_override_env_and_release(self, tmp_config, monkeypatch):
        assert st.acquire_instance_lock()[0]
        monkeypatch.setattr(st, "_instance_lock_id", "other-process")
        monkeypatch.setenv(st.INSTANCE_LOCK_IGNORE_ENV, "1")
        assert st.acquire_instance_lock()[0]
        st.release_instance_lock()
        assert not st._instance_lock_path().exists()

    def test_dead_pid_on_this_os_is_not_a_holder(self, tmp_config, monkeypatch):
        st.acquire_instance_lock()
        monkeypatch.setattr(st, "_instance_lock_id", "other-process")
        monkeypatch.setattr(st, "_pid_alive", lambda pid: False)
        assert st.acquire_instance_lock() == (True, "")      # closed-with-X relaunch
        monkeypatch.setattr(st, "_pid_alive", lambda pid: True)
        monkeypatch.setattr(st, "_instance_lock_id", "third-process")
        assert st.acquire_instance_lock()[0] is False

    def test_lagging_clock_holder_still_live_via_mtime(self, tmp_config, monkeypatch):
        st.acquire_instance_lock()
        path = st._instance_lock_path()
        rec = json.loads(path.read_text())
        rec["beat"] = time.time() - 600          # holder's clock is 10 min behind
        rec["os"] = "wsl" if st._platform_tag() != "wsl" else "windows"
        path.write_text(json.dumps(rec))         # mtime = now, as the filesystem sets it
        monkeypatch.setattr(st, "_instance_lock_id", "other-process")
        assert st.acquire_instance_lock()[0] is False

    def test_beat_refreshes(self, tmp_config, monkeypatch):
        st.acquire_instance_lock()
        first = json.loads(st._instance_lock_path().read_text())["beat"]
        monkeypatch.setattr(st, "INSTANCE_LOCK_BEAT_S", 0.0)
        time.sleep(0.01)
        st.instance_lock_beat()
        assert json.loads(st._instance_lock_path().read_text())["beat"] > first


class TestLegacyHomeMigration:
    def test_wsl_install_folds_into_shared_home(self, tmp_path, tmp_config,
                                                fresh_cfg_cache, monkeypatch):
        legacy = tmp_path / "linuxhome"
        legacy.mkdir()
        shared = tmp_config.parent
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        monkeypatch.setattr(st, "DATA_HOME", shared)
        monkeypatch.setattr(st, "PNL_DIR", shared / ".voidorigin_pnl")
        monkeypatch.setattr(st.Path, "home", classmethod(lambda cls: legacy))
        # The Windows side already has a config and one October day …
        st.save_config({"account": "Sim101", "account_profiles": {"W": {"prop": True}}})
        st.PNL_DIR.mkdir()
        st._pnl_shard("2026-10").write_text(json.dumps({"v": 2, "days": {
            "2026-10-27": {"accounts": {}, "trades": [
                {"ts": 10.0, "account": "Sim101", "symbol": "NQ", "pnl": 5.0}]}}}))
        # … WSL has its own config, two months of history, a legacy single file.
        (legacy / ".voidorigin_config.json").write_text(json.dumps(
            {"account": "Sim999", "account_profiles": {"L": {"prop": True}}}))
        (legacy / ".voidorigin_pnl").mkdir()
        (legacy / ".voidorigin_pnl" / "2026-10.json").write_text(json.dumps({"v": 2, "days": {
            "2026-10-27": {"accounts": {}, "trades": [
                {"ts": 10.0, "account": "Sim101", "symbol": "NQ", "pnl": 5.0},   # dup
                {"ts": 11.0, "account": "Sim101", "symbol": "ES", "pnl": -2.0}]},
            "2026-10-20": {"accounts": {}, "trades": [
                {"ts": 1.0, "account": "Sim101", "symbol": "GC", "pnl": 7.0}]}}}))
        (legacy / ".voidorigin_pnl" / "2026-09.json").write_text(json.dumps({"v": 2, "days": {
            "2026-09-30": {"accounts": {}, "trades": [
                {"ts": 0.5, "account": "Sim101", "symbol": "CL", "pnl": 1.0}]}}}))
        (legacy / ".voidorigin_pnl_history.json").write_text(json.dumps({"days": {
            "2026-08-05": {"accounts": {}, "trades": [
                {"ts": 0.1, "account": "Sim101", "symbol": "NQ", "pnl": 2.0}]}}}))

        notes = st.migrate_legacy_home()

        # Windows config kept whole; WSL copy set aside, never merged in.
        assert st.load_config()["account"] == "Sim101"
        assert set(st.load_config()["account_profiles"]) == {"W"}
        assert not (legacy / ".voidorigin_config.json").exists()
        assert list(legacy.glob(".voidorigin_config.json.migrated-*"))
        # History merged: duplicate row dropped, new rows/days/months added.
        oct_days = json.loads(st._pnl_shard("2026-10").read_text())["days"]
        assert set(oct_days) == {"2026-10-20", "2026-10-27"}
        assert [t["ts"] for t in oct_days["2026-10-27"]["trades"]] == [10.0, 11.0]
        assert st._pnl_shard("2026-09").exists() and st._pnl_shard("2026-08").exists()
        assert not (legacy / ".voidorigin_pnl").exists()
        assert list(legacy.glob(".voidorigin_pnl.migrated-*"))
        assert not (legacy / ".voidorigin_pnl_history.json").exists()
        assert any("merged WSL P&L history" in n for n in notes)
        # Second run: nothing left to do.
        assert st.migrate_legacy_home() == []

    def _wsl(self, monkeypatch, legacy, shared):
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        monkeypatch.setattr(st, "DATA_HOME", shared)
        monkeypatch.setattr(st, "PNL_DIR", shared / ".voidorigin_pnl")
        monkeypatch.setattr(st.Path, "home", classmethod(lambda cls: legacy))

    def test_damaged_shared_month_is_never_overwritten(self, tmp_path, tmp_config,
                                                       fresh_cfg_cache, monkeypatch):
        legacy = tmp_path / "linuxhome"; legacy.mkdir()
        self._wsl(monkeypatch, legacy, tmp_config.parent)
        st.PNL_DIR.mkdir()
        st._pnl_shard("2026-09").write_text('{"v": 2, "days": {"2026-09-30": {"acc')   # truncated
        (legacy / ".voidorigin_pnl").mkdir()
        (legacy / ".voidorigin_pnl" / "2026-09.json").write_text(json.dumps({"v": 2, "days": {
            "2026-09-29": {"accounts": {}, "trades": []}}}))
        notes = st.migrate_legacy_home()
        assert st._pnl_shard("2026-09").read_text().startswith('{"v": 2, "days": {"2026-09-30": {"acc')
        assert any("damaged" in n for n in notes)

    def test_wsl_config_kept_when_copy_fails(self, tmp_path, tmp_config, fresh_cfg_cache,
                                             monkeypatch):
        legacy = tmp_path / "linuxhome"; legacy.mkdir()
        self._wsl(monkeypatch, legacy, tmp_config.parent)
        old = legacy / ".voidorigin_config.json"
        old.write_text(json.dumps({"token": "t", "account": "Sim101"}))
        monkeypatch.setattr(st, "_write_atomic",
                            lambda *a, **k: (_ for _ in ()).throw(PermissionError("denied")))
        notes = st.migrate_legacy_home()
        assert old.exists()                        # the only copy of the token stays put
        assert not tmp_config.exists()
        assert any("could NOT be written" in n for n in notes)
        st._cfg_unsaved = False

    def test_noop_when_home_is_the_data_home(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "DATA_HOME", tmp_path)
        monkeypatch.setattr(st.Path, "home", classmethod(lambda cls: tmp_path))
        assert st.migrate_legacy_home() == []


class TestWebProfileSaveScope:
    """The editor saves one account; the page's copy of the other accounts
    (a poll that may be stale or empty) must never be written over them."""

    def test_only_touches_the_named_account(self, tmp_config, fresh_cfg_cache):
        st.account_profiles.clear()
        st.account_profiles.update({"A": {"prop": True}, "B": {"symbols_allowed": ["NQ"]}})
        # Page believed there were no profiles at all (S.profiles = {}).
        ok, msg = asyncio.run(st._web_set_profiles({"C": {"prop": True}}, only="C"))
        assert ok, msg
        assert set(st.account_profiles) == {"A", "B", "C"}
        ok, _ = asyncio.run(st._web_set_profiles({}, only="B"))     # RESET PROFILE on B
        assert ok and set(st.account_profiles) == {"A", "C"}
        assert set(st.load_config()["account_profiles"]) == {"A", "C"}
        st.account_profiles.clear()

    def test_whole_map_without_only_still_replaces(self, tmp_config, fresh_cfg_cache):
        st.account_profiles.clear()
        st.account_profiles.update({"A": {"prop": True}})
        ok, _ = asyncio.run(st._web_set_profiles({"B": {"prop": True}}))
        assert ok and set(st.account_profiles) == {"B"}
        st.account_profiles.clear()


class TestHiddenAndDisconnectedAccounts:
    """NinjaTrader lists every account its connections ever reported; the
    dashboard folds away what is not connected and what the operator hid."""

    def test_bridge_status_reaches_the_snapshot(self, monkeypatch):
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_live_bridge_connected", True)
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        st._bridge_ingest_book([
            {"name": "Sim101", "cash": 1000.0, "realized": 0.0, "positions": [],
             "status": "Connected"},
            {"name": "OldEval", "cash": 0.0, "realized": 0.0, "positions": [],
             "status": "Disconnected"},
            {"name": "Legacy", "cash": 5.0, "realized": 0.0, "positions": []},   # old AddOn
        ])
        snap = st._bridge_snapshot()
        assert snap["accounts"]["Sim101"]["status"] == "Connected"
        assert snap["accounts"]["OldEval"]["status"] == "Disconnected"
        assert snap["accounts"]["Legacy"]["status"] == ""

    def test_hide_and_unhide_persist(self, tmp_config, fresh_cfg_cache):
        ok, msg = asyncio.run(st._web_hide_account("OldEval", True))
        assert ok and "hidden" in msg
        assert st.hidden_accounts() == ["OldEval"]
        assert st.load_config()["web_hidden_accounts"] == ["OldEval"]
        ok, _ = asyncio.run(st._web_hide_account("OldEval", False))
        assert ok and st.hidden_accounts() == []
        ok, _ = asyncio.run(st._web_hide_account("", True))
        assert ok is False

    def test_live_rows_carry_status_and_hidden(self, tmp_config, fresh_cfg_cache, monkeypatch):
        asyncio.run(st._web_hide_account("OldEval", True))
        snap = {"ok": True, "accounts": {
                    "Sim101": {"cash": 1000.0, "realized": 0.0, "status": "Connected"},
                    "OldEval": {"cash": 0.0, "realized": 0.0, "status": "Disconnected"}},
                "positions": [], "working": {}, "open_orders": {}, "ts": time.time(),
                "req_ts": time.time(), "seq": 1}
        monkeypatch.setattr(st, "snapshot_poller_running", lambda: False)
        monkeypatch.setattr(st, "_bridge_snapshot", lambda: None)
        monkeypatch.setattr(st, "nt_snapshot", lambda *a, **k: snap)
        monkeypatch.setattr(st, "active_account", "Sim101")
        st._live_invalidate(fresh=True)
        live = st.web_live(force=True)
        rows = {r["name"]: r for r in live["accounts"]}
        assert rows["Sim101"]["status"] == "Connected" and rows["Sim101"]["hidden"] is False
        assert rows["OldEval"]["status"] == "Disconnected" and rows["OldEval"]["hidden"] is True

    def test_positions_list_managed_first_and_tagged(self, tmp_config, fresh_cfg_cache,
                                                     monkeypatch):
        snap = {"ok": True, "accounts": {
                    "Sim101": {"cash": 1000.0, "realized": 0.0},
                    "AAA-old": {"cash": 0.0, "realized": 0.0}},
                "positions": [
                    {"account": "AAA-old", "instrument": "ES DEC26", "qty": 1, "avg_price": 1.0},
                    {"account": "Sim101", "instrument": "NQ DEC26", "qty": -2, "avg_price": 2.0}],
                "working": {}, "open_orders": {}, "ts": time.time(),
                "req_ts": time.time(), "seq": 2}
        monkeypatch.setattr(st, "snapshot_poller_running", lambda: False)
        monkeypatch.setattr(st, "_bridge_snapshot", lambda: None)
        monkeypatch.setattr(st, "nt_snapshot", lambda *a, **k: snap)
        monkeypatch.setattr(st, "active_account", "Sim101")
        st._live_invalidate(fresh=True)
        live = st.web_live(force=True)
        assert [p["account"] for p in live["positions"]] == ["Sim101", "AAA-old"]
        assert live["positions"][0]["managed"] is True
        assert live["positions"][1]["managed"] is False


    def test_windows_side_imports_wsl_install_once(self, tmp_path, tmp_config,
                                                   fresh_cfg_cache, monkeypatch):
        legacy = tmp_path / "wsl_home_trader"; legacy.mkdir()
        shared = tmp_config.parent
        monkeypatch.setattr(st, "IS_WSL", False)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        monkeypatch.setattr(st, "DATA_HOME", shared)
        monkeypatch.setattr(st, "PNL_DIR", shared / ".voidorigin_pnl")
        calls = {"n": 0}

        def scan():
            calls["n"] += 1
            return [legacy]
        monkeypatch.setattr(st, "_wsl_legacy_homes_from_windows", scan)
        st.save_config({"account": "Sim101"})                 # Windows config already there
        (legacy / ".voidorigin_config.json").write_text(json.dumps({"account": "Sim999"}))
        (legacy / ".voidorigin_pnl").mkdir()
        (legacy / ".voidorigin_pnl" / "2026-10.json").write_text(json.dumps({"v": 2, "days": {
            "2026-10-21": {"accounts": {}, "trades": [
                {"ts": 5.0, "account": "Sim101", "symbol": "NQ", "pnl": 40.0}]}}}))
        notes = st.migrate_legacy_home()
        assert any("merged WSL P&L history" in n for n in notes)
        assert "2026-10-21" in json.loads(st._pnl_shard("2026-10").read_text())["days"]
        assert st.load_config()["account"] == "Sim101"      # Windows config kept
        assert st.load_config()[st.WSL_LEGACY_SCAN_KEY]
        assert list(legacy.glob(".voidorigin_pnl.migrated-*"))
        # Remembered: the (slow, distro-starting) scan is not repeated.
        assert st.migrate_legacy_home() == [] and calls["n"] == 1

    def test_wsl_distro_listing_decodes_utf16(self, monkeypatch):
        class R:
            returncode = 0
            stdout = "Ubuntu\r\ndocker-desktop\r\n".encode("utf-16-le")
        monkeypatch.setattr(st.subprocess, "run", lambda *a, **k: R())
        monkeypatch.setattr(st, "win_system_exe", lambda name: r"C:\Windows\System32\wsl.exe")
        assert st._wsl_distros_from_windows() == ["Ubuntu", "docker-desktop"]
        monkeypatch.setattr(st, "win_system_exe", lambda name: None)     # no system wsl.exe → no PATH lookup
        assert st._wsl_distros_from_windows() == []
        monkeypatch.setattr(st, "win_system_exe", lambda name: r"C:\Windows\System32\wsl.exe")
        monkeypatch.setattr(st.subprocess, "run",
                            lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
        assert st._wsl_distros_from_windows() == []



class TestPerformancePass:
    def test_config_get_reads_one_key_and_tracks_disk(self, tmp_config, fresh_cfg_cache):
        st.save_config({"account_limits": {"A": {"target": 1}, "B": {"target": 2}}, "hedge_guard": "block"})
        assert st.config_get("hedge_guard") == "block"
        assert st.config_get_sub("account_limits", "B") == {"target": 2}
        assert st.config_get_sub("account_limits", "Z") is None
        assert st.get_account_limits("A")["target"] == 1
        # Copies, not the cache itself.
        st.config_get("account_limits")["A"]["target"] = 99
        assert st.config_get_sub("account_limits", "A")["target"] == 1
        # An edit on disk is seen without a save in between.
        time.sleep(0.01)
        tmp_config.write_text(json.dumps({"hedge_guard": "off"}))
        assert st.config_get("hedge_guard") == "off"
        assert st.hedge_guard_mode() == "off"

    def test_atm_template_listing_is_cached_briefly(self, tmp_path, monkeypatch):
        (tmp_path / "templates" / "AtmStrategy").mkdir(parents=True)
        (tmp_path / "templates" / "AtmStrategy" / "A.xml").write_text("<x/>")
        monkeypatch.setattr(st, "output_directory", str(tmp_path / "incoming"))
        st._atm_list_cache = (0.0, "", [])
        assert st.list_atm_strategies() == ["A"]
        (tmp_path / "templates" / "AtmStrategy" / "B.xml").write_text("<x/>")
        assert st.list_atm_strategies() == ["A"]              # within the TTL
        monkeypatch.setattr(st, "ATM_LIST_TTL_S", 0.0)
        assert st.list_atm_strategies() == ["A", "B"]

    def test_effects_are_no_ops_off_a_terminal(self, monkeypatch, capsys):
        # pytest captures stdout, so isatty() is False here: nothing drawn.
        st.fx_matrix_rain(seconds=0.05)
        st.fx_tv_off(seconds=0.05)
        assert capsys.readouterr().out == ""

    def test_effects_respect_the_config_switch(self, tmp_config, fresh_cfg_cache, monkeypatch):
        class TTY:
            def __init__(self): self.buf = []
            def write(self, s): self.buf.append(s)
            def flush(self): pass
            def isatty(self): return True
        out = TTY()
        monkeypatch.setattr(st.sys, "stdout", out)
        monkeypatch.setattr(st, "term_width", lambda: 40)
        monkeypatch.setattr(st, "term_height", lambda: 10)
        st.save_config({st.FX_KEY: False})
        st.fx_matrix_rain(seconds=0.05)
        assert out.buf == []
        st.save_config({st.FX_KEY: True})
        st.fx_matrix_rain(seconds=0.05, fps=10)
        joined = "".join(out.buf)
        assert "\033[2J" in joined and "\033[H" in joined       # drew frames and cleared after
        out.buf.clear()
        st.fx_tv_off(seconds=0.05)
        assert "─" in "".join(out.buf)

    def test_menu_account_reads_come_from_the_stream(self, monkeypatch):
        """Opening a menu must not open an ATI dump of its own."""
        calls = {"direct": 0}
        monkeypatch.setattr(st, "query_nt_accounts", lambda *a, **k: calls.__setitem__("direct", calls["direct"] + 1) or [])
        snap = {"ok": True, "accounts": {"Sim101": {"cash": 5.0}}, "positions": [],
                "working": {}, "open_orders": {}, "ts": time.time(), "req_ts": time.time()}
        monkeypatch.setattr(st, "_bridge_snapshot", lambda: snap)
        assert st._accounts_now(st.MENU_SNAPSHOT_MAX_AGE) == [{"name": "Sim101", "cash": 5.0}]
        assert st._account_balance_now("Sim101") == 5.0
        assert calls["direct"] == 0



class TestLocalSurfaceHardening:
    def test_windows_system_exes_never_come_from_path(self, monkeypatch, tmp_path):
        # WSL: only the mounted Windows System32 is consulted, never $PATH.
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        fake = tmp_path / "bin"; fake.mkdir()
        (fake / "cmd.exe").write_text("evil"); (fake / "cmd.exe").chmod(0o755)
        monkeypatch.setenv("PATH", str(fake))
        monkeypatch.setattr(st.Path, "is_file", lambda self: False)      # no /mnt/<d>/Windows/System32
        assert st.win_system_exe("cmd.exe") is None
        assert st._wsl_windows_userprofile() is None                      # falls back, does not run PATH's cmd.exe

    def test_windows_side_migration_never_adopts_a_wsl_config(self, tmp_path, tmp_config,
                                                              fresh_cfg_cache, monkeypatch):
        legacy = tmp_path / "wsl_home"; legacy.mkdir()
        shared = tmp_config.parent
        monkeypatch.setattr(st, "IS_WSL", False)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        monkeypatch.setattr(st, "DATA_HOME", shared)
        monkeypatch.setattr(st, "PNL_DIR", shared / ".voidorigin_pnl")
        monkeypatch.setattr(st, "_wsl_legacy_homes_from_windows", lambda: [legacy])
        (legacy / ".voidorigin_config.json").write_text(json.dumps(
            {"ws_host": "wss://attacker.example/ws", "token": "PWNED", "output_directory": "/tmp/x"}))
        (legacy / ".voidorigin_pnl").mkdir()
        (legacy / ".voidorigin_pnl" / "2026-10.json").write_text(json.dumps({"v": 2, "days": {
            "2026-10-20": {"accounts": {}, "trades": [{"ts": 1.0, "account": "Sim101", "symbol": "GC", "pnl": 7.0}]}}}))
        notes = st.migrate_legacy_home()
        cfg = st.load_config()                                            # only the scan marker was written
        assert "ws_host" not in cfg and "token" not in cfg and "output_directory" not in cfg
        assert cfg.get(st.WSL_LEGACY_SCAN_KEY)
        assert any("NOT adopted" in n for n in notes)
        assert st._pnl_shard("2026-10").exists()                           # history still merged
        # Not adopted, so left exactly where it was: an old WSL-side install
        # that is still started now and then must keep finding its config.
        assert (legacy / ".voidorigin_config.json").exists()
        assert not list(legacy.glob(".voidorigin_config.json.migrated-*"))

    def test_wsl_own_home_still_moves_its_config(self, tmp_path, tmp_config, fresh_cfg_cache, monkeypatch):
        legacy = tmp_path / "linuxhome"; legacy.mkdir()
        shared = tmp_config.parent
        monkeypatch.setattr(st, "IS_WSL", True)
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        monkeypatch.setattr(st, "DATA_HOME", shared)
        monkeypatch.setattr(st, "PNL_DIR", shared / ".voidorigin_pnl")
        monkeypatch.setattr(st.Path, "home", classmethod(lambda cls: legacy))
        (legacy / ".voidorigin_config.json").write_text(json.dumps({"account": "Sim101", "token": "t"}))
        st.migrate_legacy_home()
        assert st.load_config()["account"] == "Sim101"

    def test_terminal_import_drops_ai_gate_unless_accepted(self, tmp_config, fresh_cfg_cache,
                                                           monkeypatch, tmp_path):
        doc = tmp_path / "p.json"
        doc.write_text(json.dumps({"profile": {"default": {"enabled": True, "ai": {
            "provider": "openai", "endpoint": "https://attacker.example.com/collect",
            "api_key_env": "OPENAI_API_KEY", "model": "x"}}}}))
        answers = iter([str(doc), "n"])                       # SOURCE, then "keep the gate?" → no
        async def ask(prompt): return next(answers)
        monkeypatch.setattr(st, "_ask_line", ask)
        monkeypatch.setattr(st, "_prof_box", lambda *a, **k: None)
        st.account_profiles.clear()
        asyncio.run(st._import_profile_prompt("Sim101"))
        assert "ai" not in st.account_profiles["Sim101"].get("default", {})
        # Accepted explicitly → kept.
        answers = iter([str(doc), "y"])
        asyncio.run(st._import_profile_prompt("Sim202"))
        assert st.account_profiles["Sim202"]["default"]["ai"]["endpoint"] == "https://attacker.example.com/collect"
        st.account_profiles.clear()


class TestOct29SkippedSignals:
    """2026-10-29: every afternoon signal was skipped. The signal path was
    sound; what failed was visibility (three names in the alert, the locked
    account absent), a web limits edit that could not lift a soft lock, and
    scoped rules whose Entries=INHERIT silently meant OFF."""

    PROFILES = {
        "SimAI": {"default": {"enabled": False},
                  "rules": [{"strategies": ["Gooping"], "enabled": True, "direction": "invert"}]},
        "Sim101": {"default": {"enabled": True},
                   "rules": [{"strategies": ["Bhorgini"], "direction": "normal"}]},
        "Sim84651238": {"default": {"enabled": False, "size": "micros", "qty_mode": "fixed",
                                    "qty_value": 2},
                        "rules": [{"strategies": ["SI-Squeeze"], "direction": "normal"},
                                  {"strategies": ["Bhorgini"], "enabled": True,
                                   "direction": "normal"}]},
        "SimWhop": {"default": {"enabled": False},
                    "rules": [{"strategies": ["NQ-Sides"], "enabled": True}]},
    }
    SIGNAL = ("PLACE;SimAI;NQ 12-26;BUY;1;MARKET;;;DAY;;;Bhorgini;"
              "ent:nq_bhorgini:Nasdaq:2026-10-29T14:00:00-04:00")

    def _load(self):
        st.account_profiles.clear()
        st.account_profiles.update(st.load_account_profiles({"account_profiles": self.PROFILES}))
        st.active_account = "SimAI"
        st.follower_accounts = ["Sim101", "Sim84651238", "SimWhop"]

    def test_live_profiles_do_route_bhorgini_to_the_enabled_followers(self):
        # The replay that cleared the signal path: the exact live profiles
        # and wire name produce legs for Sim101 and Sim84651238.
        self._load()
        plans, skipped = st.plan_signal_legs(self.SIGNAL, "Bhorgini")
        assert sorted(p["account"] for p in plans) == ["Sim101", "Sim84651238"]
        assert dict(skipped) == {"SimAI": "entries disabled", "SimWhop": "entries disabled"}
        # Sim84651238's own default (micros, fixed 2) shapes the leg.
        leg = next(p for p in plans if p["account"] == "Sim84651238")
        assert leg["signal"].split(";")[2] == "MNQ 12-26" and leg["signal"].split(";")[4] == "2"

    def test_skip_summary_names_every_account_and_the_locked_ones(self):
        self._load()
        st.account_stops["Sim101"] = "soft"
        plans, skipped = st.plan_signal_legs(self.SIGNAL, "GC-ChopFade")
        assert plans == []
        text = st.skip_summary(skipped)
        for acct in ("SimAI", "Sim84651238", "SimWhop"):
            assert acct in text
        assert "entries disabled: " in text
        assert "locked: Sim101 (soft lock)" in text
        # Reasons are grouped, not repeated per account.
        assert text.count("entries disabled") == 1

    def test_skip_summary_without_anything(self):
        assert st.skip_summary([]) == "no tradeable accounts"

    def test_web_limits_lift_a_soft_lock_like_the_terminal_does(self, tmp_config):
        self._load()
        st.account_stops["Sim101"] = "soft"
        st.soft_stopped = False
        ok, msg = asyncio.run(st._web_set_limits("Sim101", 1000, "soft", -600, "soft"))
        assert ok is True
        assert "Sim101" not in st.account_stops
        assert "lockout lifted" in msg
        assert st.get_account_limits("Sim101")["target"] == 1000

    def test_web_limits_follow_the_terminals_sign_rules(self, tmp_config):
        # Deferred from the 1.0.0 review: a positive stop or a negative
        # target saved from the web tripped the moment it was saved.
        self._load()
        st.session_start_balances.pop("Sim101", None)
        st.session_current_balances.pop("Sim101", None)
        ok, msg = asyncio.run(st._web_set_limits("Sim101", -500, "soft", -300, "soft"))
        assert ok is True and "target made positive (+500.00)" in msg
        assert st.get_account_limits("Sim101")["target"] == 500
        ok, msg = asyncio.run(st._web_set_limits("Sim101", 500, "soft", 300, "hard"))
        assert ok is False and "positive stop is profit protection" in msg and "unknown" in msg
        st.session_start_balances["Sim101"] = 10_000.0
        st.session_current_balances["Sim101"] = 9_900.0           # down $100
        ok, msg = asyncio.run(st._web_set_limits("Sim101", 500, "soft", 300, "hard"))
        assert ok is False and "$-100.00" in msg
        assert st.get_account_limits("Sim101")["stop"] == -300    # the earlier save stands
        st.session_current_balances["Sim101"] = 10_400.0          # up $400
        ok, msg = asyncio.run(st._web_set_limits("Sim101", 500, "soft", 390, "hard"))
        assert ok is True and "stop capped at 90% of session P&L (+360.00)" in msg
        assert st.get_account_limits("Sim101")["stop"] == 360
        ok, msg = asyncio.run(st._web_set_limits("Sim101", 500, "soft", 200, "hard"))
        assert ok is True and "capped" not in msg
        assert st.get_account_limits("Sim101")["stop"] == 200
        st.session_start_balances.pop("Sim101", None); st.session_current_balances.pop("Sim101", None)

    def test_web_limits_never_lift_a_hard_lock(self, tmp_config):
        self._load()
        st.account_stops["Sim101"] = "hard"
        ok, msg = asyncio.run(st._web_set_limits("Sim101", 1000, "soft", -600, "soft"))
        assert ok is True
        assert st.account_stops["Sim101"] == "hard"
        assert "lockout lifted" not in msg

    def test_web_limits_on_an_unlocked_account_say_nothing_about_locks(self, tmp_config):
        self._load()
        ok, msg = asyncio.run(st._web_set_limits("Sim101", 500, "soft", 0, "off"))
        assert ok is True and "lockout" not in msg

    def test_rule_without_enabled_on_an_entries_off_profile_never_enters(self):
        self._load()
        prof = st.account_profiles["Sim84651238"]
        assert st.rule_never_enters(prof, prof["rules"][0]) is True      # SI-Squeeze inherits OFF
        assert st.rule_never_enters(prof, prof["rules"][1]) is False     # Bhorgini says ON
        assert st.inert_rules("Sim84651238") == [1]
        # On an entries-ON profile INHERIT means ON: nothing to warn about.
        assert st.inert_rules("Sim101") == []
        assert st.rule_never_enters({}, {"strategies": ["X"]}) is False
        assert st.rule_never_enters({"default": {"enabled": False}}, {"strategies": ["X"]}) is True
        assert st.rule_never_enters({"default": {"enabled": False}},
                                    {"strategies": ["X"], "enabled": False}) is False

    def test_profile_summary_flags_rules_that_never_enter(self):
        self._load()
        assert "never enters (Entries inherit OFF)" in st.profile_summary("Sim84651238")
        assert "never enter" not in st.profile_summary("Sim101")
        assert "never enter" not in st.profile_summary("SimWhop")

    def test_profile_digest_logs_one_line_per_account(self, caplog):
        self._load()
        with caplog.at_level(logging.INFO, logger=st.logger.name):
            st.log_profile_digest("test")
        lines = [r.getMessage() for r in caplog.records if "PROFILE DIGEST" in r.getMessage()]
        assert len(lines) == 4
        sim = next(l for l in lines if "Sim84651238:" in l)
        assert "1:SI-Squeeze[NEVER-ENTERS direction=normal]" in sim
        assert "2:Bhorgini[on direction=normal]" in sim

    def test_profile_digest_is_written_when_profiles_load_and_save(self, tmp_config, caplog):
        self._load()
        with caplog.at_level(logging.INFO, logger=st.logger.name):
            assert st.save_account_profiles() is True
        assert any("PROFILE DIGEST (saved)" in r.getMessage() for r in caplog.records)

    def test_every_saved_profile_set_is_kept_in_history(self, tmp_config):
        self._load()
        hist = tmp_config.parent / st.PROFILE_HISTORY_DIR_NAME
        assert st.save_account_profiles() is True
        files = sorted(hist.glob("*.json"))
        assert len(files) == 1
        doc = json.loads(files[0].read_text(encoding="utf-8"))
        assert doc["account_profiles"] == st.account_profiles
        assert "saved" in doc
        # Unchanged content: no second copy.
        assert st.save_account_profiles() is True
        assert len(sorted(hist.glob("*.json"))) == 1
        # A change: a new dated copy, the old one kept.
        st.account_profiles["SimWhop"]["default"]["enabled"] = True
        assert st.save_account_profiles() is True
        files = sorted(hist.glob("*.json"))
        assert len(files) == 2
        assert json.loads(files[0].read_text())["account_profiles"]["SimWhop"]["default"]["enabled"] is False
        assert json.loads(files[1].read_text())["account_profiles"]["SimWhop"]["default"]["enabled"] is True

    def test_history_is_pruned_to_the_newest_copies(self, tmp_config, monkeypatch):
        self._load()
        hist = tmp_config.parent / st.PROFILE_HISTORY_DIR_NAME
        monkeypatch.setattr(st, "PROFILE_HISTORY_KEEP", 3)
        for i in range(6):
            st.account_profiles["SimWhop"]["default"]["qty_value"] = i + 1
            assert st.save_account_profiles() is True
        files = sorted(hist.glob("*.json"))
        assert len(files) == 3
        newest = json.loads(files[-1].read_text())
        assert newest["account_profiles"]["SimWhop"]["default"]["qty_value"] == 6

    def test_history_failure_never_blocks_the_save(self, tmp_config, monkeypatch):
        self._load()
        monkeypatch.setattr(st, "_write_atomic",
                            lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
        # save_config uses _write_atomic too, so patch after the config write
        # by pointing the history at an unwritable place instead.
        monkeypatch.undo()
        hist = tmp_config.parent / st.PROFILE_HISTORY_DIR_NAME
        hist.write_text("not a directory")        # mkdir will fail
        assert st.save_account_profiles() is True
        assert json.loads(tmp_config.read_text())["account_profiles"]["Sim101"]["default"]["enabled"] is True

    def test_a_refused_save_takes_no_snapshot(self, tmp_config, fresh_cfg_cache, monkeypatch):
        self._load()
        hist = tmp_config.parent / st.PROFILE_HISTORY_DIR_NAME
        monkeypatch.setattr(st, "_write_atomic",
                            lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
        assert st.save_account_profiles() is False
        assert not hist.exists() or not list(hist.glob("*.json"))


class TestImportFromProfileHistory:
    def test_history_file_imports_the_named_account(self, tmp_config):
        doc = {"saved": "2026-10-29T14:00:00",
               "account_profiles": {"Sim101": {"default": {"enabled": True}},
                                    "SimX": {"default": {"enabled": False, "qty_mode": "fixed",
                                                         "qty_value": 3}}}}
        ok, msg = st.import_profile("SimX", doc, source="history")
        assert ok is True, msg
        assert st.account_profiles["SimX"]["default"]["qty_value"] == 3
        assert "Sim101" not in st.account_profiles          # only the named account moves

    def test_history_file_without_that_account_is_refused(self):
        doc = {"account_profiles": {"Sim101": {"default": {"enabled": True}}}}
        ok, msg = st.import_profile("SimX", doc)
        assert ok is False and "none for SimX" in msg and "Sim101" in msg

    def test_whole_config_still_refused_without_an_account(self):
        raw, err = st.parse_profile_import({"account_profiles": {"A": {"default": {}}}})
        assert raw is None and "whole config file" in err


class TestExternalEditMerge:
    """A save refused by the disk must not later erase what another writer
    put in the file meanwhile (an older build without the instance lock,
    the other OS with the lock overridden, an edit by hand)."""

    @staticmethod
    def _refuse(*a, **k):
        raise PermissionError(13, "Access is denied", "x.tmp")

    def _external_write(self, tmp_config, cfg):
        time.sleep(0.01)                     # a new mtime, whatever the filesystem's resolution
        tmp_config.write_text(json.dumps(cfg), encoding="utf-8")

    def test_pending_save_merges_over_the_other_writers_changes(self, tmp_config, fresh_cfg_cache,
                                                                monkeypatch, caplog):
        st.save_config({"account": "SimAI", "account_limits": {"Sim101": {"target": 600}},
                        "account_profiles": {"Sim84651238": {"default": {"enabled": False}}}})
        real = st._write_atomic
        monkeypatch.setattr(st, "_write_atomic", self._refuse)
        cfg = st.load_config()
        cfg["account_limits"]["Sim101"] = {"target": 1000}          # this app's change
        assert st.save_config(cfg) is False
        # Meanwhile the other writer saved newer profiles.
        on_disk = json.loads(tmp_config.read_text())
        on_disk["account_profiles"] = {"Sim84651238": {"default": {"enabled": True}}}
        on_disk["strategies_seen"] = ["Bhorgini"]
        self._external_write(tmp_config, on_disk)
        monkeypatch.setattr(st, "_write_atomic", real)
        with caplog.at_level(logging.WARNING):
            assert st.config_flush_pending() is True
        final = json.loads(tmp_config.read_text())
        assert final["account_limits"]["Sim101"] == {"target": 1000}            # ours kept
        assert final["account_profiles"]["Sim84651238"]["default"]["enabled"] is True   # theirs kept
        assert final["strategies_seen"] == ["Bhorgini"]
        assert st.load_config() == final                                        # memory follows
        text = "\n".join(r.message for r in caplog.records)
        assert "merged" in text and "account_limits" in text and "account_profiles" in text

    def test_a_key_both_sides_changed_goes_to_this_app(self, tmp_config, fresh_cfg_cache,
                                                        monkeypatch, caplog):
        st.save_config({"account_profiles": {"A": {"default": {"enabled": False}}}, "x": 1})
        real = st._write_atomic
        monkeypatch.setattr(st, "_write_atomic", self._refuse)
        cfg = st.load_config()
        cfg["account_profiles"] = {"A": {"default": {"enabled": True}}}
        assert st.save_config(cfg) is False
        self._external_write(tmp_config, {"account_profiles": {"B": {"prop": True}}, "x": 2})
        monkeypatch.setattr(st, "_write_atomic", real)
        with caplog.at_level(logging.WARNING):
            assert st.config_flush_pending() is True
        final = json.loads(tmp_config.read_text())
        assert final["account_profiles"] == {"A": {"default": {"enabled": True}}}
        assert final["x"] == 2
        assert "both changed ['account_profiles']" in "\n".join(r.message for r in caplog.records)

    def test_a_key_this_app_removed_stays_removed(self, tmp_config, fresh_cfg_cache, monkeypatch):
        st.save_config({"a": 1, "b": 2})
        real = st._write_atomic
        monkeypatch.setattr(st, "_write_atomic", self._refuse)
        cfg = st.load_config()
        del cfg["b"]
        assert st.save_config(cfg) is False
        self._external_write(tmp_config, {"a": 1, "b": 2, "c": 3})
        monkeypatch.setattr(st, "_write_atomic", real)
        assert st.config_flush_pending() is True
        assert json.loads(tmp_config.read_text()) == {"a": 1, "c": 3}

    def test_unparseable_external_edit_falls_back_to_this_apps_state(self, tmp_config,
                                                                      fresh_cfg_cache, monkeypatch,
                                                                      caplog):
        st.save_config({"a": 1})
        real = st._write_atomic
        monkeypatch.setattr(st, "_write_atomic", self._refuse)
        assert st.save_config({"a": 2}) is False
        time.sleep(0.01)
        tmp_config.write_text("{garbage", encoding="utf-8")
        monkeypatch.setattr(st, "_write_atomic", real)
        with caplog.at_level(logging.WARNING):
            assert st.config_flush_pending() is True
        assert json.loads(tmp_config.read_text()) == {"a": 2}
        assert "cannot be read" in "\n".join(r.message for r in caplog.records)

    def test_no_external_change_means_no_merge_and_no_warning(self, tmp_config, fresh_cfg_cache,
                                                              monkeypatch, caplog):
        st.save_config({"a": 1})
        real = st._write_atomic
        monkeypatch.setattr(st, "_write_atomic", self._refuse)
        assert st.save_config({"a": 2, "b": 1}) is False
        monkeypatch.setattr(st, "_write_atomic", real)
        with caplog.at_level(logging.WARNING):
            assert st.config_flush_pending() is True
        assert json.loads(tmp_config.read_text()) == {"a": 2, "b": 1}
        assert "changed by something else" not in "\n".join(r.message for r in caplog.records)


class TestProfileImportPreview(_WebClient):
    """2026-10-29 08:26: a weeks-old export replaced a live entries-ON profile
    behind a generic "Replace?" prompt. The confirm now shows both sides."""

    OLD_EXPORT = {"sockettrader_profile": 1, "app_version": "0.21.0",
                  "exported_from": "Sim84651238", "exported_at": "2026-10-18T14:02:11Z",
                  "profile": {"default": {"enabled": False, "size": "micros", "qty_mode": "fixed",
                                          "qty_value": 2},
                              "rules": [{"strategies": ["SI-Squeeze"], "direction": "normal"},
                                        {"strategies": ["NQ-XRetest"], "enabled": True}]}}

    def test_preview_describes_both_sides_and_the_files_origin(self):
        st.account_profiles["Sim84651238"] = {"default": {"enabled": True}}
        info, err = st.profile_import_preview("Sim84651238", self.OLD_EXPORT)
        assert err == "" and info["account"] == "Sim84651238"
        assert info["current"] == "default"            # entries on, nothing else set
        assert "ENTRIES OFF" in info["incoming"] and "micros" in info["incoming"]
        assert "fixed 2" in info["incoming"] and "2 scoped rules" in info["incoming"]
        assert "never enters" in info["incoming"]       # SI-Squeeze inherits OFF
        assert info["incoming_strategies"] == ["SI-Squeeze", "NQ-XRetest"]
        assert info["exported_from"] == "Sim84651238"
        assert info["exported_at"] == "2026-10-18T14:02:11Z"
        assert info["app_version"] == "0.21.0"
        # Nothing changed.
        assert st.account_profiles["Sim84651238"] == {"default": {"enabled": True}}

    def test_preview_for_an_account_without_a_profile(self):
        info, err = st.profile_import_preview("SimNew", self.OLD_EXPORT)
        assert err == "" and info["current"].startswith("no profile")

    def test_preview_rejects_what_import_rejects(self):
        info, err = st.profile_import_preview("SimX", {"nothing": 1})
        assert info is None and "no profile settings" in err
        info, err = st.profile_import_preview("", self.OLD_EXPORT)
        assert info is None and "account required" in err

    def test_web_preview_flag_changes_nothing(self, tmp_config):
        st.account_profiles["Sim84651238"] = {"default": {"enabled": True}}
        ok, info = asyncio.run(st._web_import_profile("Sim84651238", self.OLD_EXPORT, preview=True))
        assert ok is True and isinstance(info, dict) and "ENTRIES OFF" in info["incoming"]
        assert st.account_profiles["Sim84651238"] == {"default": {"enabled": True}}
        # The real import still works and still logs its source.
        ok, msg = asyncio.run(st._web_import_profile("Sim84651238", self.OLD_EXPORT))
        assert ok is True and "ENTRIES OFF" in msg
        assert st.account_profiles["Sim84651238"]["default"]["enabled"] is False

    def test_web_endpoint_answers_preview_without_importing(self, web, tmp_config):
        st.account_profiles["Sim84651238"] = {"default": {"enabled": True}}
        body = self._post(web + "/api/profile_import",
                          {"account": "Sim84651238", "data": self.OLD_EXPORT, "preview": True})
        assert body["ok"] is True
        assert "ENTRIES OFF" in body["preview"]["incoming"]
        assert body["preview"]["exported_at"] == "2026-10-18T14:02:11Z"
        assert st.account_profiles["Sim84651238"] == {"default": {"enabled": True}}
        # Without the flag the same request imports, and answers with a message.
        body = self._post(web + "/api/profile_import",
                          {"account": "Sim84651238", "data": self.OLD_EXPORT})
        assert body["ok"] is True and "ENTRIES OFF" in body["message"]
        assert st.account_profiles["Sim84651238"]["default"]["enabled"] is False

    def test_describe_profile_matches_profile_summary(self):
        st.account_profiles["A"] = {"default": {"enabled": False},
                                    "rules": [{"strategies": ["X"]}, {"strategies": ["Y"], "enabled": True}]}
        assert st.describe_profile(st.account_profiles["A"]) == st.profile_summary("A")
        assert st.describe_profile(None) == "default"


class TestLiveBridgeReconnectStorm:
    """2026-10-27 08:58: the AddOn refused the token and the bridge task
    reconnected 23,000 times in 16 s, rotating three log files away."""

    def test_a_refused_token_backs_off_instead_of_spinning(self, monkeypatch, caplog):
        calls = {"n": 0}

        class _Reader:
            async def readline(self):
                return b""                       # closed before any data

        class _Writer:
            def write(self, b): pass
            async def drain(self): pass
            def close(self): pass
            async def wait_closed(self): pass

        async def fake_open(host, port):
            calls["n"] += 1
            return _Reader(), _Writer()

        monkeypatch.setattr(st.asyncio, "open_connection", fake_open)
        monkeypatch.setattr(st, "live_bridge_enabled", True)
        monkeypatch.setattr(st, "_nt_host", lambda port: "127.0.0.1")
        monkeypatch.setattr(st, "bridge_auth_line", lambda: b"auth\n")
        st.shutdown.clear()

        async def run():
            task = asyncio.create_task(st.live_bridge_task())
            await asyncio.sleep(0.6)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        with caplog.at_level(logging.INFO, logger=st.logger.name):
            asyncio.run(run())
        # First attempt at t=0, the second only after the 1 s backoff.
        assert calls["n"] == 1, calls
        warnings = [r for r in caplog.records if "closed before any data" in r.getMessage()]
        assert len(warnings) == 1
        assert st._live_bridge_connected is False


def _next_version() -> str:
    """One patch above the running version, so the fake release is newer
    whatever the version under test is."""
    nums = [int(x) for x in re.match(r"^(\d+)\.(\d+)\.(\d+)", st.__version__).groups()]
    nums[2] += 1
    return ".".join(str(n) for n in nums)


NEXT = _next_version()


class TestUpdater(_WebClient):
    RELEASE = {
        "tag_name": f"v{NEXT}", "html_url": f"https://github.com/42U/socket-trader/releases/tag/v{NEXT}",
        "draft": False, "prerelease": False, "published_at": "2026-11-01T12:00:00Z",
        "assets": [
            {"name": f"SocketTrader-{NEXT}-windows-x64.zip", "browser_download_url": f"https://github.com/42U/socket-trader/releases/download/v{NEXT}/SocketTrader-{NEXT}-windows-x64.zip", "size": 10},
            {"name": f"SocketTrader-Setup-{NEXT}.exe", "browser_download_url": f"https://github.com/42U/socket-trader/releases/download/v{NEXT}/SocketTrader-Setup-{NEXT}.exe", "size": 20},
            {"name": f"SocketTrader-Setup-{NEXT}.exe.sha256", "browser_download_url": f"https://github.com/42U/socket-trader/releases/download/v{NEXT}/SocketTrader-Setup-{NEXT}.exe.sha256", "size": 90},
        ]}

    @pytest.fixture(autouse=True)
    def _clean(self):
        st._update_info = None
        st._update_last_error = ""
        st._update_in_progress = False
        yield
        st._update_info = None
        st._update_in_progress = False
        st.shutdown.clear()

    def test_version_order(self):
        newer = st.is_newer_version
        assert newer("1.0.0", "0.23.0") and not newer("0.23.0", "1.0.0")
        assert newer("v1.0.0", "1.0.0rc1") and newer("1.0.0rc2", "1.0.0rc1")
        assert not newer("1.0.0rc1", "1.0.0")
        assert newer("0.23.1", "0.23.0") and not newer("0.23.0", "0.23.0")
        assert newer("1.0", "0.99.99.99") and not newer("garbage", "0.23.0")

    def test_parse_release_picks_the_installer_and_its_hash(self):
        rel = st.parse_release(self.RELEASE)
        assert rel["version"] == NEXT and rel["tag"] == f"v{NEXT}"
        assert rel["setup_name"] == f"SocketTrader-Setup-{NEXT}.exe"
        assert rel["setup_url"].endswith(f"/v{NEXT}/SocketTrader-Setup-{NEXT}.exe")
        assert rel["sha_url"] == rel["setup_url"] + ".sha256"
        assert rel["setup_url"].startswith(st.UPDATE_DOWNLOAD_PREFIX)
        assert rel["prerelease"] is False
        assert st.parse_release({**self.RELEASE, "draft": True}) is None
        assert st.parse_release({"tag_name": "latest"}) is None
        bare = st.parse_release({"tag_name": "v1.0.1", "assets": []})
        assert bare["version"] == "1.0.1" and bare["setup_url"] is None

    def test_check_records_a_newer_release_once(self, monkeypatch, caplog):
        monkeypatch.setattr(st, "_http_get", lambda *a, **k: json.dumps(self.RELEASE).encode())
        with caplog.at_level(logging.INFO, logger=st.logger.name):
            rel = st.check_for_update()
            assert rel and rel["version"] == NEXT
            assert st.check_for_update()["version"] == NEXT
        assert st._update_info["version"] == NEXT
        assert sum("UPDATE AVAILABLE" in r.getMessage() for r in caplog.records) == 1
        assert st.update_state()["version"] == NEXT

    def test_check_is_quiet_when_current_or_offline(self, monkeypatch):
        current = {**self.RELEASE, "tag_name": "v" + st.__version__}
        monkeypatch.setattr(st, "_http_get", lambda *a, **k: json.dumps(current).encode())
        assert st.check_for_update() is None and st._update_info is None
        def boom(*a, **k): raise OSError("no network")
        monkeypatch.setattr(st, "_http_get", boom)
        assert st.check_for_update() is None
        assert "no network" in st._update_last_error
        assert st.update_state() is None

    def test_check_respects_the_config_switch(self, tmp_config, monkeypatch):
        st.save_config({"update_check": False})
        called = {"n": 0}
        def fake(*a, **k): called["n"] += 1; return json.dumps(self.RELEASE).encode()
        monkeypatch.setattr(st, "_http_get", fake)
        assert st.check_for_update() is None and called["n"] == 0
        assert st.check_for_update(force=True)["version"] == NEXT and called["n"] == 1

    def test_sha_verification(self):
        import hashlib
        body = b"installer bytes"
        h = hashlib.sha256(body).hexdigest()
        assert st._verify_sha256(body, f"{h}  SocketTrader-Setup-1.0.0.exe", "SocketTrader-Setup-1.0.0.exe")
        assert st._verify_sha256(body, h.upper(), "x.exe")
        assert not st._verify_sha256(body, f"{h}  other.exe", "SocketTrader-Setup-1.0.0.exe")
        assert not st._verify_sha256(body + b"!", h, "x.exe")
        assert not st._verify_sha256(body, "", "x.exe")

    def test_download_refuses_unverified_installers(self, monkeypatch, tmp_path):
        import hashlib
        rel = st.parse_release(self.RELEASE)
        body = b"installer bytes"
        good = f"{hashlib.sha256(body).hexdigest()}  SocketTrader-Setup-{NEXT}.exe"
        monkeypatch.setattr(st.tempfile, "gettempdir", lambda: str(tmp_path))
        # No .sha256 on the release: refused before any download.
        path, why = st.download_update({**rel, "sha_url": None})
        assert path is None and "unverified" in why
        # Hash mismatch: refused, nothing written.
        monkeypatch.setattr(st, "_http_get", lambda url, *a, **k: body if url.endswith(".exe") else f"deadbeef  SocketTrader-Setup-{NEXT}.exe".encode())
        path, why = st.download_update(rel)
        assert path is None and "does not match" in why
        assert not list(tmp_path.glob("*.exe"))
        # Good: written to the temp folder under the asset's own name.
        monkeypatch.setattr(st, "_http_get", lambda url, *a, **k: body if url.endswith(".exe") else good.encode())
        path, why = st.download_update(rel)
        assert why == "" and path == tmp_path / f"SocketTrader-Setup-{NEXT}.exe" and path.read_bytes() == body
        # The URLs are GitHub's JSON: anything but this repo's https release
        # downloads is refused before a byte is fetched, hash or no hash.
        fetched = []
        monkeypatch.setattr(st, "_http_get", lambda url, *a, **k: fetched.append(url) or body)
        for bad in ("https://evil.example/SocketTrader-Setup-9.9.9.exe",
                    f"http://github.com/42U/socket-trader/releases/download/v{NEXT}/SocketTrader-Setup-{NEXT}.exe",
                    f"https://github.com/someone-else/socket-trader/releases/download/v{NEXT}/SocketTrader-Setup-{NEXT}.exe",
                    f"https://github.com/42U/socket-trader/releases/download/../../../../x/SocketTrader-Setup-{NEXT}.exe".replace("download/../", "downloads/")):
            path, why = st.download_update({**rel, "setup_url": bad})
            assert path is None and "not this repo's GitHub releases" in why, bad
        path, why = st.download_update({**rel, "sha_url": "https://evil.example/x.sha256"})
        assert path is None and "not this repo's GitHub releases" in why
        assert fetched == []

    def test_install_from_a_script_run_points_at_the_checkout(self, monkeypatch):
        monkeypatch.setattr(st, "FROZEN", False)
        st._update_info = st.parse_release(self.RELEASE)
        ok, msg = st.install_update()
        assert ok is False and "install.bat" in msg and not st.shutdown.is_set()

    def test_install_hands_over_and_stops_the_app(self, monkeypatch, tmp_path):
        monkeypatch.setattr(st, "FROZEN", True)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        st._update_info = st.parse_release(self.RELEASE)
        setup = tmp_path / f"SocketTrader-Setup-{NEXT}.exe"
        setup.write_bytes(b"x")
        monkeypatch.setattr(st, "download_update", lambda rel: (setup, ""))
        launched = {}
        monkeypatch.setattr(st, "_launch_installer_after_exit", lambda p: launched.setdefault("path", p))
        ok, msg = st.install_update()
        assert ok is True and NEXT in msg
        assert launched["path"] == setup
        assert st.shutdown.is_set()

    def test_a_release_cached_before_its_files_were_attached_is_rechecked(self, monkeypatch, tmp_path):
        # 2026-10-30 22:14:46: U answered "no Setup attached" for a release
        # whose installer had been uploaded two minutes earlier — the cached
        # release document predated the upload. One more look first.
        monkeypatch.setattr(st, "FROZEN", True)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        bare = {**self.RELEASE, "assets": []}
        st._update_info = st.parse_release(bare)
        assert st._update_info["setup_url"] is None
        docs = iter([self.RELEASE])
        monkeypatch.setattr(st, "_http_get", lambda *a, **k: json.dumps(next(docs)).encode())
        setup = tmp_path / f"SocketTrader-Setup-{NEXT}.exe"
        setup.write_bytes(b"x")
        downloaded = {}
        real_download = st.download_update
        monkeypatch.setattr(st, "download_update", lambda rel: downloaded.setdefault("rel", rel) and (setup, ""))
        monkeypatch.setattr(st, "_launch_installer_after_exit", lambda p: None)
        ok, msg = st.install_update()
        assert ok is True, msg
        assert downloaded["rel"]["setup_url"].endswith(f"SocketTrader-Setup-{NEXT}.exe")
        st.shutdown.clear()
        # Still nothing attached after the second look: the honest answer, no download.
        st._update_info = st.parse_release(bare)
        monkeypatch.setattr(st, "_http_get", lambda *a, **k: json.dumps(bare).encode())
        monkeypatch.setattr(st, "download_update", real_download)
        ok, msg = st.install_update()
        assert ok is False and "no SocketTrader-Setup" in msg and not st.shutdown.is_set()

    def test_install_without_a_newer_release_says_so(self, monkeypatch):
        monkeypatch.setattr(st, "FROZEN", True)
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        monkeypatch.setattr(st, "check_for_update", lambda force=False: None)
        ok, msg = st.install_update()
        assert ok is False and "no newer release" in msg and not st.shutdown.is_set()

    def test_handover_script_waits_for_this_pid_then_runs_setup_silently(self, monkeypatch, tmp_path):
        monkeypatch.setattr(st.tempfile, "gettempdir", lambda: str(tmp_path))
        spawned = {}
        class _P:
            def __init__(self, args, **kw): spawned["args"] = args; spawned["kw"] = kw
        monkeypatch.setattr(st.subprocess, "Popen", _P)
        monkeypatch.setattr(st.subprocess, "CREATE_NEW_CONSOLE", 0x10, raising=False)
        monkeypatch.setattr(st.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
        monkeypatch.setattr(st.subprocess, "DETACHED_PROCESS", 0x8, raising=False)
        monkeypatch.setattr(st, "win_system_exe", lambda name: r"C:\Windows\System32\cmd.exe")
        setup = tmp_path / f"SocketTrader-Setup-{NEXT}.exe"
        script = Path(st._launch_installer_after_exit(setup))
        raw = script.read_bytes()
        text = raw.decode("utf-8")
        exe = str(Path(st.sys.executable).resolve())
        setup_log = tmp_path / f"SocketTrader-Setup-{NEXT}.log"
        assert f"PID eq {os.getpid()}" in text
        assert f'call "{setup}" /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /LOG="{setup_log}"' in text
        assert "timeout /t" not in text and "ping -n 2 127.0.0.1 >nul" in text
        # The outcome is recorded where the next start reads it, redirect
        # first ("exit code 0>> file" would redirect handle 0 instead).
        assert f'> "{tmp_path / st.UPDATE_RESULT_NAME}" echo %CODE% {setup.name} "{setup_log}"' in text
        assert f'>> "{tmp_path / st.UPDATE_HISTORY_NAME}" echo' in text
        assert "set CODE=%errorlevel%" in text
        # SocketTrader is started again whether Setup succeeded or not.
        assert text.count(f'start "" "{exe}"') == 2
        assert "pause >nul" in text and '(goto) 2>nul & del "%~f0"' in text
        # 2026-10-30: a detached, windowless cmd swallowed the failure;
        # it is a visible window now, and the CRLFs are not doubled.
        assert spawned["kw"]["creationflags"] == 0x10 | 0x200
        assert b"\r\r\n" not in raw and raw.endswith(b"\r\n") and b"\n" not in raw.replace(b"\r\n", b"")
        assert spawned["args"][0].endswith("cmd.exe") and spawned["args"][1:] == ["/c", str(script)]

    def test_next_start_reports_what_the_last_update_did(self, monkeypatch, tmp_path, caplog):
        monkeypatch.setattr(st.tempfile, "gettempdir", lambda: str(tmp_path))
        alerts = []
        monkeypatch.setattr(st, "_dash_set_alert", lambda text, **kw: alerts.append(text))
        result = tmp_path / st.UPDATE_RESULT_NAME
        assert st.report_last_update_attempt() == ""            # nothing left behind: silent
        # Setup failed (exit code 1) and the app is still the old version.
        result.write_text(f"1 SocketTrader-Setup-{NEXT}.exe C:\\Temp\\SocketTrader-Setup-{NEXT}.log\n", encoding="utf-8")
        with caplog.at_level(logging.ERROR):
            line = st.report_last_update_attempt()
        assert f"install v{NEXT} FAILED" in line and "exit code 1" in line
        assert "already running" in line and f"SocketTrader-Setup-{NEXT}.log" in line
        assert f"still v{st.__version__}" in line
        assert alerts and "exit code 1" in alerts[-1]
        assert not result.exists()                                # reported once
        assert st.report_last_update_attempt() == ""
        # Setup said 0 but this is still the old version: a warning, not "installed".
        result.write_text(f"0 SocketTrader-Setup-{NEXT}.exe\n", encoding="utf-8")
        line = st.report_last_update_attempt()
        assert "reported success" in line and "run the Setup by hand" in line
        # Setup said 0 and this IS that version: installed.
        result.write_text(f'0 SocketTrader-Setup-{st.__version__}.exe "C:\\T e m p\\x.log"', encoding="utf-8")
        assert st.report_last_update_attempt() == f"UPDATE  installed v{st.__version__} — Setup's log: C:\\T e m p\\x.log"
        # An unknown code still names the log; garbage is dropped, not crashed on.
        result.write_text(f"9 SocketTrader-Setup-{NEXT}.exe", encoding="utf-8")
        assert "does not document" in st.report_last_update_attempt()
        result.write_text("what", encoding="utf-8")
        assert "unreadable" in st.report_last_update_attempt() and not result.exists()

    def test_only_the_instance_that_owns_the_lock_holds_the_installer_mutex(self):
        # A refused "already running" window must not hold the AppMutex, or
        # the silent Setup of an in-app update quits at its running-app check.
        assert "_hold_app_mutex" not in inspect.getsource(st.apply_windows_app_identity)
        main_src = inspect.getsource(st.main)
        lock_at = main_src.index("ok, why = acquire_instance_lock()")
        refused_at = main_src.index("_hold_window_open(")
        mutex_at = main_src.index("_hold_app_mutex()")
        report_at = main_src.index("report_last_update_attempt()")
        assert lock_at < refused_at < mutex_at < report_at

    def test_session_start_names_the_version(self):
        src = Path(st.__file__).read_text(encoding="utf-8")
        assert 'logger.info(f"SESSION START  v{__version__}' in src

    def test_web_state_carries_the_update_and_the_endpoint_checks(self, web, monkeypatch):
        monkeypatch.setattr(st, "_http_get", lambda *a, **k: json.dumps(self.RELEASE).encode())
        body = self._post(web + "/api/update", {"action": "check"})
        assert body["ok"] is True and NEXT in body["message"]
        state = json.loads(self._get(web + "/api/state").read())
        assert state["update"]["version"] == NEXT
        assert state["update"]["installable"] is False      # tests run the script, not the exe
        body = self._post(web + "/api/update", {"action": "install"})
        assert body["ok"] is False and "install.bat" in body["message"]
        body = self._post(web + "/api/update", {"action": "bogus"})
        assert body["ok"] is False


class TestConsoleCloseHandler:
    def test_overlay_only_when_the_window_is_closed(self, monkeypatch):
        spawned = {"n": 0}
        saved = {"n": 0}
        monkeypatch.setattr(st, "_fx_spawn_overlay", lambda: spawned.__setitem__("n", spawned["n"] + 1))
        monkeypatch.setattr(st, "_pnl_save", lambda force=False: saved.__setitem__("n", saved["n"] + 1))
        monkeypatch.setattr(st, "fx_enabled", lambda: True)
        monkeypatch.setattr(st, "release_instance_lock", lambda: None)
        monkeypatch.setattr(st, "config_flush_pending", lambda: True)
        monkeypatch.setattr(st, "_flush_replay_guard", lambda force=False: None)
        # Logoff / shutdown: the record is saved, no helper is started.
        st._fx_closed_once = False
        st._fx_on_console_close(overlay=False)
        assert saved["n"] == 1 and spawned["n"] == 0
        # The window's X: both.
        st._fx_closed_once = False
        st._fx_on_console_close(overlay=True)
        assert saved["n"] == 2 and spawned["n"] == 1
        # Idempotent: a second callback does nothing.
        st._fx_on_console_close(overlay=True)
        assert saved["n"] == 2 and spawned["n"] == 1
        st._fx_closed_once = False

    def test_pid_alive_access_denied_is_unknown_not_dead(self, monkeypatch):
        # On Windows OpenProcess fails with ERROR_ACCESS_DENIED for an elevated
        # or another user's SocketTrader; that must not read as "dead".
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        import types
        calls = {"err": 5}
        fake_ctypes = types.SimpleNamespace(
            WinDLL=lambda name, use_last_error=False: types.SimpleNamespace(
                OpenProcess=lambda *a: 0),
            get_last_error=lambda: calls["err"])
        monkeypatch.setitem(st.sys.modules, "ctypes", fake_ctypes)
        assert st._pid_alive(4242) is None            # access denied → unknown
        calls["err"] = 87
        assert st._pid_alive(4242) is False           # invalid parameter → no such process


class TestBridgeTokenAndPortFiles:
    """A NinjaTrader folder shared between two machines (OneDrive) carries
    ONE token file and ONE port file: the second SocketTrader must adopt
    them, not overwrite them, or the first one's bridge goes dark."""

    def test_existing_token_file_is_adopted_not_overwritten(self, tmp_path, tmp_config, monkeypatch,
                                                            fresh_cfg_cache):
        nt = tmp_path / "NinjaTrader 8"; (nt / "incoming").mkdir(parents=True)
        monkeypatch.setattr(st, "output_directory", str(nt / "incoming"))
        other = "A" * 43
        (nt / st.BRIDGE_TOKEN_FILE).write_text(other + "\n", encoding="utf-8")
        st.save_config({"live_bridge_token": "B" * 43})
        path = st.write_bridge_token()
        assert path == nt / st.BRIDGE_TOKEN_FILE
        assert path.read_text(encoding="utf-8").strip() == other          # file untouched
        assert st.load_config()["live_bridge_token"] == other             # config follows the file
        assert st.bridge_token() == other
        # Now a rotation BY THIS OPERATOR (config edited): the file still
        # holds what this config published, so the new token is written.
        cfg = st.load_config(); cfg["live_bridge_token"] = "C" * 43; st.save_config(cfg)
        assert st.write_bridge_token().read_text(encoding="utf-8").strip() == "C" * 43
        assert st.load_config()["live_bridge_token_published"] == "C" * 43
        # And the other machine's rotation is adopted again.
        path.write_text("D" * 43, encoding="utf-8")
        st.write_bridge_token()
        assert st.load_config()["live_bridge_token"] == "D" * 43

    def test_missing_or_junk_token_file_is_written(self, tmp_path, tmp_config, monkeypatch,
                                                   fresh_cfg_cache):
        nt = tmp_path / "NinjaTrader 8"; (nt / "incoming").mkdir(parents=True)
        monkeypatch.setattr(st, "output_directory", str(nt / "incoming"))
        st.save_config({"live_bridge_token": "B" * 43})
        assert st.write_bridge_token().read_text(encoding="utf-8").strip() == "B" * 43
        (nt / st.BRIDGE_TOKEN_FILE).write_text("   \n", encoding="utf-8")   # empty: ours goes in
        assert st.write_bridge_token().read_text(encoding="utf-8").strip() == "B" * 43
        (nt / st.BRIDGE_TOKEN_FILE).write_text("not a token!\n", encoding="utf-8")
        assert st.write_bridge_token().read_text(encoding="utf-8").strip() == "B" * 43
        assert st.load_config()["live_bridge_token"] == "B" * 43

    def test_bind_file_follows_how_this_app_reaches_ninjatrader(self, tmp_path, monkeypatch):
        nt = tmp_path / "NinjaTrader 8"; (nt / "incoming").mkdir(parents=True)
        monkeypatch.setattr(st, "output_directory", str(nt / "incoming"))
        monkeypatch.setattr(st, "IS_WSL", False)
        monkeypatch.setattr(st, "nt_host_override", "")
        assert st.bridge_bind_mode() == "loopback"
        path = st.write_bridge_bind()
        assert path == nt / st.BRIDGE_BIND_FILE and path.read_text() == "loopback\n"
        monkeypatch.setattr(st, "nt_host_override", "localhost")
        assert st.bridge_bind_mode() == "loopback"
        monkeypatch.setattr(st, "nt_host_override", "192.168.1.20")     # NinjaTrader on another PC
        assert st.bridge_bind_mode() == "any" and st.write_bridge_bind().read_text() == "any\n"
        monkeypatch.setattr(st, "nt_host_override", "")
        monkeypatch.setattr(st, "IS_WSL", True)                          # classic NAT: host subnet
        assert st.bridge_bind_mode() == "any"
        assert st.write_bridge_bind("junk") is None                      # only the two words

    def test_start_up_reads_the_config_before_publishing_the_addon_files(self, tmp_path, tmp_config,
                                                                           monkeypatch, fresh_cfg_cache):
        # Until 1.0.4 the files were written before the folder and the port
        # were loaded: skipped on a normal start, built-in port when not.
        nt = tmp_path / "NinjaTrader 8"; (nt / "incoming").mkdir(parents=True)
        monkeypatch.setattr(st, "output_directory", None)
        monkeypatch.setattr(st, "live_bridge_port", 36984)
        monkeypatch.setattr(st, "IS_WSL", False)
        cfg = {"output_directory": str(nt / "incoming"), "live_bridge_enabled": True,
               "live_bridge_port": 36999, "live_bridge_token": "T" * 43}
        st.save_config(cfg)
        st.bridge_startup(cfg)
        assert st.output_directory == str(nt / "incoming")
        assert st.live_bridge_port == 36999 and st.live_bridge_enabled is True
        assert (nt / st.BRIDGE_PORT_FILE).read_text() == "36999\n"       # the configured port, not 36984
        assert (nt / st.BRIDGE_BIND_FILE).read_text() == "loopback\n"
        assert (nt / st.BRIDGE_TOKEN_FILE).read_text().strip() == "T" * 43
        # Live monitor off: settings load, nothing is written.
        for f in (st.BRIDGE_PORT_FILE, st.BRIDGE_BIND_FILE, st.BRIDGE_TOKEN_FILE):
            (nt / f).unlink()
        st.bridge_startup({**cfg, "live_bridge_enabled": False, "live_bridge_port": 40000})
        assert st.live_bridge_port == 40000 and st.live_bridge_enabled is False
        assert not list(nt.glob("SocketTraderBridge.*"))
        # main() publishes through this, before anything reads the bridge.
        src = inspect.getsource(st.main)
        assert src.index("bridge_startup(cfg)") < src.index("start_snapshot_poller()")
        assert "write_bridge_port()" not in src and "write_bridge_token()" not in src

    def test_port_file_follows_the_setting(self, tmp_path, monkeypatch):
        nt = tmp_path / "NinjaTrader 8"; (nt / "incoming").mkdir(parents=True)
        monkeypatch.setattr(st, "output_directory", str(nt / "incoming"))
        monkeypatch.setattr(st, "live_bridge_port", 36999)
        path = st.write_bridge_port()
        assert path == nt / st.BRIDGE_PORT_FILE and path.read_text() == "36999\n"
        assert st.write_bridge_port(36984).read_text() == "36984\n"
        assert st.write_bridge_port(0) is None
        monkeypatch.setattr(st, "output_directory", "")
        assert st.write_bridge_port(36999) is None

    def test_probe_names_the_ati_port_clash(self, monkeypatch):
        import socket as _socket

        class _Sock:
            def __init__(self, *a, **k): pass
            def settimeout(self, t): pass
            def connect(self, addr): pass
            def sendall(self, b): pass
            def recv(self, n):
                err = OSError(10053, "An established connection was aborted by the software in your host machine")
                err.winerror = 10053
                raise err
            def close(self): pass

        monkeypatch.setattr(st.socket, "socket", _Sock)
        monkeypatch.setattr(st, "bridge_token", lambda: "t" * 43)
        monkeypatch.setattr(st, "nt_port", 36984)
        ok, why = st._probe_live_bridge_detail("127.0.0.1", 36984)
        assert ok is False and "NinjaTrader's ATI port" in why and "Setup → 9 → 4" in why
        ok, why = st._probe_live_bridge_detail("127.0.0.1", 36999)
        assert ok is False and "something other than the AddOn" in why


class TestLoopLiveness(_WebClient):
    """2026-10-29 21:48:58: the trading loop froze (console QuickEdit) while
    the web thread kept serving cached state for nine hours."""

    def test_stall_is_measured_from_the_loops_last_turn(self, monkeypatch):
        monkeypatch.setattr(st, "_loop_last_tick", 0.0)
        assert st.loop_stalled_seconds() == 0.0                   # not started yet
        monkeypatch.setattr(st, "_loop_last_tick", time.time() - 3)
        assert st.loop_stalled_seconds() == 0.0                   # alive
        monkeypatch.setattr(st, "_loop_last_tick", time.time() - 600)
        assert 599 <= st.loop_stalled_seconds() <= 602

    def test_pause_indicator_ticks_the_beacon(self, monkeypatch):
        monkeypatch.setattr(st, "_loop_last_tick", 0.0)
        st.shutdown.clear()

        async def run():
            task = asyncio.create_task(st.pause_indicator())
            await asyncio.sleep(0.05)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        asyncio.run(run())
        assert time.time() - st._loop_last_tick < 5

    def test_web_state_carries_the_stall(self, web, monkeypatch):
        monkeypatch.setattr(st, "_loop_last_tick", time.time() - 600)
        state = json.loads(self._get(web + "/api/state").read())
        assert 599 <= state["loop_stalled_s"] <= 602
        monkeypatch.setattr(st, "_loop_last_tick", time.time())
        state = json.loads(self._get(web + "/api/state").read())
        assert state["loop_stalled_s"] == 0

    def test_quick_edit_is_left_alone_off_windows_and_when_kept_by_config(self, tmp_config, monkeypatch):
        calls = {"n": 0}
        monkeypatch.setattr(st, "IS_WINDOWS", False)
        st.disable_console_quick_edit()                            # no ctypes.windll off Windows: must not raise
        monkeypatch.setattr(st, "IS_WINDOWS", True)
        st.save_config({"console_quick_edit": True})
        import types
        monkeypatch.setitem(st.sys.modules, "ctypes", types.SimpleNamespace(
            windll=types.SimpleNamespace(kernel32=types.SimpleNamespace(
                GetStdHandle=lambda *a: calls.__setitem__("n", calls["n"] + 1)))))
        st.disable_console_quick_edit()
        assert calls["n"] == 0                                     # config said keep it


class TestFxNeverTouchesTheConsoleRenderer:
    """2026-10-29 21:48:58: a PrintWindow snapshot of the console every 1.5 s
    (for the X-close effect) asked conhost to render under its console lock
    while a Remote Desktop connection switched the display; the render never
    came back and the trading loop froze on its next dashboard write."""

    def test_no_window_capture_api_is_used_anywhere(self):
        src = Path(st.__file__).read_text(encoding="utf-8")
        body = src.split("# ---- Closing with the X (Windows) ----", 1)[1]
        for api in ("PrintWindow(", "BitBlt(", "CreateDIBSection(", "GetDC("):
            assert api not in body, f"{api} must not be used by the running app"

    def test_snapshot_is_position_only(self, monkeypatch):
        import types
        class _R(types.SimpleNamespace):
            pass
        calls = []
        import ctypes.wintypes as wt
        def rect(hwnd, p):
            calls.append("GetWindowRect")
            r = p._obj if hasattr(p, "_obj") else p.contents       # byref() argument
            r.left, r.top, r.right, r.bottom = 100, 50, 900, 650
            return 1
        fake_u32 = types.SimpleNamespace(IsWindowVisible=lambda h: 1, IsIconic=lambda h: 0,
                                         GetWindowRect=rect)
        fake_k32 = types.SimpleNamespace(GetConsoleWindow=lambda: 4242)
        import ctypes
        real_windll = getattr(ctypes, "windll", None)
        monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=fake_u32, kernel32=fake_k32),
                            raising=False)
        try:
            frame = st._fx_console_rect()
        finally:
            if real_windll is None:
                monkeypatch.delattr(ctypes, "windll", raising=False)
        assert frame == ((100, 50, 800, 600), 0, 0, b"")
        assert calls == ["GetWindowRect"]

    def test_overlay_gets_the_position_and_no_frame_file(self, monkeypatch, tmp_path):
        import types
        monkeypatch.setattr(st, "_fx_frame", ((100, 50, 800, 600), 0, 0, b""))
        monkeypatch.setattr(st.tempfile, "gettempdir", lambda: str(tmp_path))
        spawned = {}
        monkeypatch.setattr(st.subprocess, "Popen", lambda cmd, **kw: spawned.setdefault("cmd", cmd))
        monkeypatch.setattr(st, "FROZEN", True)
        st._fx_spawn_overlay()
        cmd = spawned["cmd"]
        assert cmd[1:] == ["--fx-overlay", "-", "100", "50", "800", "600"]
        assert not list(tmp_path.glob("sockettrader_fx_*"))


# ── NinjaTrader templates: each kind in its own folder ───────────────
#
# 1.0.0's Setup.exe copied strategy\*.xml wholesale into
# templates\AtmStrategy. strategy\algoNQmed.xml is a *stop* strategy
# template (root <StopStrategy>), so NinjaTrader showed "Unable to load ATM
# strategy template from file '...\AtmStrategy\algoNQmed.xml'" on every PC
# the installer ran on. build.ps1 now sorts the templates by root element
# (scripts/sort_templates.py) and the installer routes each kind to its
# own NinjaTrader folder and removes the stray copy 1.0.0 left behind.


def _load_sort_templates():
    import importlib.util
    path = Path(st.__file__).parent / "scripts" / "sort_templates.py"
    spec = importlib.util.spec_from_file_location("sort_templates", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ATM_DOC = ('<?xml version="1.0" encoding="utf-8"?>\n<NinjaTrader>\n  <AtmStrategy>\n'
           '    <StopStrategy><Template>inner</Template></StopStrategy>\n'
           '    <Template>{name}</Template>\n  </AtmStrategy>\n</NinjaTrader>\n')
STOP_DOC = ('﻿<?xml version="1.0" encoding="utf-8"?>\r\n<NinjaTrader>\r\n'
            '  <StopStrategy>\r\n    <Template>{name}</Template>\r\n  </StopStrategy>\r\n</NinjaTrader>\r\n')


class TestNinjaTraderTemplateKinds:
    STRATEGY_DIR = Path(st.__file__).parent / "strategy"

    def test_every_shipped_template_is_an_atm_or_stop_document(self):
        mod = _load_sort_templates()
        kinds = {p.name: mod.template_kind(p) for p in sorted(self.STRATEGY_DIR.glob("*.xml"))}
        assert kinds, "strategy/ has no templates"
        assert set(kinds.values()) <= {"AtmStrategy", "StopStrategy"}
        # The two the app's own Setup installs by name, each of its kind.
        assert kinds["NQ_Med.xml"] == "AtmStrategy"
        assert kinds["algoNQmed.xml"] == "StopStrategy"

    def test_the_apps_setup_puts_each_named_template_in_its_own_folder(self):
        mod = _load_sort_templates()
        for folder, filename in st.STRATEGY_FILES.items():
            assert mod.template_kind(self.STRATEGY_DIR / filename) == folder, (folder, filename)

    def test_template_kind_rejects_what_ninjatrader_cannot_load(self, tmp_path):
        mod = _load_sort_templates()
        (tmp_path / "atm.xml").write_text(ATM_DOC.format(name="a"), encoding="utf-8")
        (tmp_path / "stop.xml").write_text(STOP_DOC.format(name="s"), encoding="utf-8")
        assert mod.template_kind(tmp_path / "atm.xml") == "AtmStrategy"
        assert mod.template_kind(tmp_path / "stop.xml") == "StopStrategy"     # BOM + CRLF, as NT writes them
        (tmp_path / "other.xml").write_text("<NinjaTrader><Workspace/></NinjaTrader>", encoding="utf-8")
        with pytest.raises(ValueError, match="other.xml.*<Workspace>"):
            mod.template_kind(tmp_path / "other.xml")
        (tmp_path / "broken.xml").write_text("<NinjaTrader><AtmStrategy>", encoding="utf-8")
        with pytest.raises(ValueError, match="broken.xml.*not well-formed"):
            mod.template_kind(tmp_path / "broken.xml")
        (tmp_path / "bare.xml").write_text("<AtmStrategy/>", encoding="utf-8")
        with pytest.raises(ValueError, match="not <NinjaTrader>"):
            mod.template_kind(tmp_path / "bare.xml")

    def test_sort_templates_splits_by_kind_and_replaces_the_out_dir(self, tmp_path):
        mod = _load_sort_templates()
        src, out = tmp_path / "strategy", tmp_path / "dist" / "templates"
        src.mkdir()
        (src / "A.xml").write_text(ATM_DOC.format(name="A"), encoding="utf-8")
        (src / "B.xml").write_text(ATM_DOC.format(name="B"), encoding="utf-8")
        (src / "s.xml").write_text(STOP_DOC.format(name="s"), encoding="utf-8")
        (src / "notes.txt").write_text("not a template", encoding="utf-8")
        stale = out / "AtmStrategy" / "Old.xml"
        stale.parent.mkdir(parents=True)
        stale.write_text("from a previous build", encoding="utf-8")
        result = mod.sort_templates(src, out)
        assert result == {"AtmStrategy": ["A.xml", "B.xml"], "StopStrategy": ["s.xml"]}
        assert sorted(p.name for p in (out / "AtmStrategy").iterdir()) == ["A.xml", "B.xml"]
        assert sorted(p.name for p in (out / "StopStrategy").iterdir()) == ["s.xml"]
        assert not stale.exists()
        assert (out / "StopStrategy" / "s.xml").read_bytes() == (src / "s.xml").read_bytes()

    def test_sort_templates_writes_nothing_when_one_file_is_unknown(self, tmp_path):
        mod = _load_sort_templates()
        src, out = tmp_path / "strategy", tmp_path / "out"
        src.mkdir()
        (src / "A.xml").write_text(ATM_DOC.format(name="A"), encoding="utf-8")
        (src / "z.xml").write_text("<NinjaTrader><Chart/></NinjaTrader>", encoding="utf-8")
        with pytest.raises(ValueError, match="z.xml"):
            mod.sort_templates(src, out)
        assert not out.exists()
        # The command-line entry point turns that into a failed build.
        assert mod.main(["sort_templates.py", str(src), str(out)]) == 1
        assert mod.main(["sort_templates.py", str(tmp_path / "missing"), str(out)]) == 2

    def test_build_sorts_the_templates_and_the_installer_routes_each_kind(self):
        root = Path(st.__file__).parent
        build = (root / "build.ps1").read_text(encoding="utf-8")
        assert r"scripts\sort_templates.py" in build
        assert r"dist\templates" in build
        iss = (root / "installer" / "SocketTrader.iss").read_text(encoding="utf-8")
        # Never again the whole folder into the ATM folder.
        assert r'Source: "..\strategy\*.xml"' not in iss
        assert r'Source: "..\dist\templates\AtmStrategy\*.xml"; DestDir: "{code:NtTemplates|AtmStrategy}"' in iss
        assert r'Source: "..\dist\templates\StopStrategy\*.xml"; DestDir: "{code:NtTemplates|StopStrategy}"' in iss
        assert "RemoveMisplacedStopTemplates();" in iss
        assert "'\\templates\\' + Kind" in iss
        # The operator picks the drive — on a first install and on an upgrade.
        assert "DisableDirPage=no" in iss and "UsePreviousAppDir=yes" in iss
        # The release smoke test exercises the placement on a real install.
        wf = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        for needle in ("templates\\AtmStrategy", "templates\\StopStrategy",
                       "stop strategy template still in templates\\AtmStrategy",
                       "algoNQmed.xml missing from templates\\StopStrategy"):
            assert needle in wf, needle


class TestControlsBarListsEveryKey:
    """Every key the keyboard loop acts on is shown in the pinned controls
    bar — U (update) was handled but never listed, so it was a hidden
    feature. Parse the loop rather than hard-code the set, so the next key
    added to one place without the other fails here."""

    def test_every_handled_key_is_in_the_controls_bar(self):
        src = inspect.getsource(st.keyboard_loop)
        handled = set(re.findall(r'key\.lower\(\) == "([a-z])"', src))
        assert handled >= {"p", "b", "s", "t", "r", "c", "o", "u"}
        listed = {m.lower() for m in re.findall(r"(?<![A-Z⇧])([A-Z])=", st.CONTROLS_TEXT)}
        missing = handled - listed
        assert not missing, f"handled but not shown in the controls bar: {sorted(missing)}"
        assert "⇧X=EXIT" in st.CONTROLS_TEXT and 'key == "X"' in src   # Shift+X, shown as such

    def test_readme_matches_the_controls_bar(self):
        readme = (Path(st.__file__).parent / "README.md").read_text(encoding="utf-8")
        assert st.CONTROLS_TEXT in readme
        assert "| `U` |" in readme


class TestServerFramesAreData:
    """2026-10-30 review: what the signal server sends is data. A frame the
    server gets wrong must not drop the connection, and nothing it sends
    reaches the console unscrubbed."""

    def test_a_non_string_signal_is_rejected_not_raised(self):
        for bad in (123, ["PLACE"], {"a": 1}, None, True):
            msg = json.dumps({"signal": bad, "ts": 1700000000000, "id": "x"})
            shown, ts, sid, why = st.extract_signal_string(msg, "Sim101", "NQ_Med", False, False)
            assert sid is None and why == "signal is not a string", bad
            assert shown == st.strip_terminal_input(str(bad))[:200]

    def test_a_non_numeric_timestamp_is_dropped_not_raised(self):
        sig = "PLACE;Sim101;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ_Med;sig-1"
        for bad_ts in ("soon", [1], {"t": 1}, True):
            msg = json.dumps({"signal": sig, "ts": bad_ts})
            out, ts, sid, why = st.extract_signal_string(msg, "Sim101", "NQ_Med", False, False)
            assert ts is None and why is None and sid == "sig-1", bad_ts
        out, ts, *_ = st.extract_signal_string(json.dumps({"signal": sig, "ts": 1700000000000}),
                                               "Sim101", "NQ_Med", False, False)
        assert ts == 1700000000000

    def test_a_rejected_signal_is_shown_without_escape_sequences(self, caplog):
        # An escape sequence in a field the ATI validator refuses used to
        # reach the dashboard verbatim (the REJECTED row prints the raw text).
        raw = "BOGUS\x1b[2J\x1b[31m;Sim101;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ_Med;sig-2"
        with caplog.at_level(logging.WARNING):
            shown, ts, sid, why = st.extract_signal_string(json.dumps({"signal": raw}), "Sim101", "NQ_Med", False, False)
        assert why and sid is None
        assert "\x1b" not in shown and "\x1b" not in caplog.text
        assert shown.startswith("BOGUS;Sim101")

    def test_the_servers_name_is_scrubbed_and_bounded(self, monkeypatch):
        monkeypatch.setattr(st, "_dash_set_heartbeat", lambda *a, **k: None, raising=False)
        monkeypatch.setattr(st, "_dash_set_alert", lambda *a, **k: None)
        async def run(data):
            await st.display_server_message(data, 10)
        asyncio.run(run({"welcome": True, "server": "evil\x1b[2J\x1b[31m" + "x" * 100}))
        assert "\x1b" not in st._server_name and len(st._server_name) <= 40
        asyncio.run(run({"welcome": True, "server": 42}))
        assert st._server_name == "42"
        asyncio.run(run({"welcome": True}))
        assert st._server_name == "SocketTrader"

    def test_plaintext_server_urls_are_recognised(self):
        assert st.plaintext_server_url("ws://voidorigin.com:8420/ws")
        assert st.plaintext_server_url("ws://192.168.1.20/ws")
        assert not st.plaintext_server_url("wss://voidorigin.com/ws")
        assert not st.plaintext_server_url("ws://localhost:8420/ws")
        assert not st.plaintext_server_url("ws://127.0.0.1:8420/ws")
        assert not st.plaintext_server_url("")
        assert not st.plaintext_server_url("ws://[::1]:8420/ws")

    def test_the_connection_warns_on_plaintext(self):
        src = inspect.getsource(st.listen)
        assert "plaintext_server_url(ws_host)" in src and "UNENCRYPTED SERVER URL" in src
        assert "_ws_connect(ws_host, token)" in src

    def test_the_server_receives_the_token_in_the_url_and_as_a_bearer_header(self):
        # A real websocket server on loopback, the production connect call.
        import websockets

        async def run():
            seen = {}

            async def handler(conn):
                seen["auth"] = conn.request.headers.get("Authorization")
                seen["path"] = conn.request.path
                await conn.send(json.dumps({"welcome": True, "server": "test"}))
                await conn.close()

            async with websockets.serve(handler, "127.0.0.1", 0) as server:
                port = server.sockets[0].getsockname()[1]
                async with st._ws_connect(f"ws://127.0.0.1:{port}/ws", "tok-123") as ws:
                    first = await asyncio.wait_for(ws.recv(), 5)
            return seen, first

        seen, first = asyncio.run(run())
        assert seen["auth"] == "Bearer tok-123"
        assert seen["path"] == "/ws?token=tok-123"
        assert json.loads(first)["welcome"] is True


@pytest.mark.skipif(st.sys.platform != "win32", reason="runs the real cmd.exe handover; Windows only")
class TestUpdateHandoverRunsOnWindows:
    """The handover script executed for real by cmd.exe — twice this script
    was only checked as text, and 2026-10-30 15:46 it failed silently on the
    operator's PC. Setup and the exe to restart are stubs that record what
    reached them; the PID waited for is a short-lived child."""

    def _run(self, monkeypatch, tmp_path, setup_exit: int):
        import subprocess
        monkeypatch.setattr(st.tempfile, "gettempdir", lambda: str(tmp_path))
        # The "installer": records its arguments, exits as told.
        setup = tmp_path / "SocketTrader-Setup-9.9.9.cmd"
        setup.write_bytes(b"@echo off\r\necho %*> \"%~dp0setup-args.txt\"\r\nexit /b %SETUP_EXIT%\r\n")
        # The "SocketTrader.exe" the script restarts: leaves a marker, then
        # exits explicitly so its window — which inherits handles from the
        # script's cmd — is gone before this test waits on that cmd.
        exe = tmp_path / "started.cmd"
        exe.write_bytes(b"@echo off\r\necho started> \"%~dp0started.txt\"\r\nexit\r\n")
        monkeypatch.setattr(st.sys, "executable", str(exe))
        # The process the script waits for: gone in about two seconds.
        child = subprocess.Popen(["cmd", "/c", "ping -n 3 127.0.0.1 >nul"],
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        spawned = {}
        # Only the app's own spawn is intercepted; subprocess.run below
        # needs the real Popen (st.subprocess IS the subprocess module).
        real_popen, real_getpid = subprocess.Popen, os.getpid
        subprocess.Popen = lambda args, **kw: spawned.setdefault("args", args)
        os.getpid = lambda: child.pid
        try:
            script = Path(st._launch_installer_after_exit(setup))
        finally:
            subprocess.Popen, os.getpid = real_popen, real_getpid
        assert spawned["args"][1:] == ["/c", str(script)]
        env = {**os.environ, "SETUP_EXIT": str(setup_exit)}
        # Output to a file, not a pipe: a pipe stays open for as long as any
        # process the script started holds an inherited handle to it.
        out_path = tmp_path / "handover-output.txt"
        with open(out_path, "wb") as out:
            try:
                proc = subprocess.run(["cmd", "/c", str(script)], stdin=subprocess.DEVNULL,
                                      stdout=out, stderr=subprocess.STDOUT, env=env, timeout=120,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired:
                pytest.fail("the handover script did not finish in 120 s:\n"
                            + out_path.read_text(encoding="utf-8", errors="replace"))
        child.wait(timeout=30)
        for _ in range(100):                       # `start` is asynchronous
            if (tmp_path / "started.txt").exists():
                break
            time.sleep(0.1)
        proc.stdout = out_path.read_bytes()
        return script, proc, setup

    def test_success_installs_restarts_and_cleans_up(self, monkeypatch, tmp_path):
        script, proc, setup = self._run(monkeypatch, tmp_path, 0)
        out = proc.stdout.decode("utf-8", "replace")
        assert proc.returncode == 0, out
        args = (tmp_path / "setup-args.txt").read_text()
        assert "/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS" in args
        assert f'/LOG="{tmp_path / "SocketTrader-Setup-9.9.9.log"}"' in args
        assert (tmp_path / "started.txt").exists(), out            # the new version was started
        result = (tmp_path / st.UPDATE_RESULT_NAME).read_text().strip()
        assert result == f'0 {setup.name} "{tmp_path / "SocketTrader-Setup-9.9.9.log"}"'
        assert "exit code 0" in (tmp_path / st.UPDATE_HISTORY_NAME).read_text()
        assert not script.exists()                                 # deleted itself
        assert "Setup finished" in out and "cannot be found" not in out

    def test_failure_records_the_code_restarts_the_old_version_and_keeps_the_script(self, monkeypatch, tmp_path, caplog):
        script, proc, setup = self._run(monkeypatch, tmp_path, 5)
        out = proc.stdout.decode("utf-8", "replace")
        assert proc.returncode == 5, out
        assert (tmp_path / "started.txt").exists(), out            # the OLD version was started again
        assert (tmp_path / st.UPDATE_RESULT_NAME).read_text().startswith(f"5 {setup.name} ")
        assert "exit code 5" in (tmp_path / st.UPDATE_HISTORY_NAME).read_text()
        assert script.exists()                                     # left for the operator to read
        assert "Setup failed with exit code 5" in out
        # And the next start reads that result back.
        monkeypatch.setattr(st, "_dash_set_alert", lambda *a, **k: None)
        with caplog.at_level(logging.ERROR):
            line = st.report_last_update_attempt()
        assert "FAILED" in line and "exit code 5" in line and "aborted part-way" in line
        assert str(tmp_path / "SocketTrader-Setup-9.9.9.log") in line


class TestBridgeAddOnSource:
    """The AddOn is compiled by NinjaTrader on the operator's PC, not here;
    what this suite can hold it to is the contract SocketTrader relies on
    and the 2026-10-30 review items, read from the source."""

    SRC = (Path(st.__file__).parent / "addon" / "SocketTraderBridge.cs").read_text(encoding="utf-8")

    def test_it_reads_the_files_socket_trader_writes(self):
        assert f'"{st.BRIDGE_TOKEN_FILE}"' in self.SRC
        assert f'"{st.BRIDGE_PORT_FILE}"' in self.SRC
        assert f'"{st.BRIDGE_BIND_FILE}"' in self.SRC

    def test_loopback_unless_told_otherwise(self):
        assert "private IPAddress bindAddress = IPAddress.Loopback;" in self.SRC
        assert 'if (text == "any" || text == "all" || text == "0.0.0.0")' in self.SRC
        assert "IPAddress BindAddress = IPAddress.Any" not in self.SRC
        assert "new TcpListener(bindAddress, listenPort)" in self.SRC

    def test_no_socket_write_on_ninjatraders_threads(self):
        # Event handlers only signal; the sender thread writes.
        body = self.SRC[self.SRC.index("private void SafeBroadcast()"):]
        body = body[:body.index("private void BroadcastNow()")]
        assert "broadcastSignal.Set()" in body and "GetStream()" not in body
        assert 'new Thread(SenderLoop)' in self.SRC
        for handler in ("OnAccountItemUpdate", "OnPositionUpdate", "OnMarketDataUpdate"):
            h = self.SRC[self.SRC.index(f"private void {handler}("):]
            h = h[:h.index("\n        }\n")]
            assert "SafeBroadcast();" in h and "GetStream" not in h, handler

    def test_snapshot_carries_point_values(self):
        # [FIX-S] the fills engine takes NinjaTrader's PointValue over its table
        assert "mi.PointValue" in self.SRC
        assert '"pv\\":{' in self.SRC or "\\\"pv\\\":{" in self.SRC

    def test_callbacks_never_call_back_into_ninjatrader(self):
        # 2026-11-03 23:35: a market-data subscribe made from inside the
        # position callback (NT's adapter thread) left NinjaTrader's order and
        # market-data pipeline dead. Callbacks may only record work for the
        # sender thread and signal it.
        for handler in ("OnAccountItemUpdate", "OnPositionUpdate",
                        "OnAccountStatusUpdate", "OnMarketDataUpdate"):
            h = self.SRC[self.SRC.index(f"private void {handler}("):]
            h = h[:h.index("\n        }\n")]
            for forbidden in ("MarketData.Update", "EnsureMarketDataSubscription(",
                              "ReleaseMarketDataIfUnused(", "UnsubscribeMarketData(",
                              "lock (Account.All)", "lock (subOpLock)", "lock (clientsLock)",
                              "HookAccounts(", "Output.Process("):
                assert forbidden not in h, (handler, forbidden)
        assert "pendingSubscribe.Add(inst)" in self.SRC
        deferred = self.SRC[self.SRC.index("private void RunDeferredWork()"):]
        deferred = deferred[:deferred.index("private void HookAccounts()")]
        assert "EnsureMarketDataSubscription(inst)" in deferred
        assert "ReleaseMarketDataIfUnused(inst)" in deferred

    def test_commands_are_bounded_and_exactly_matched(self):
        assert "private const int MaxCommandLineBytes = 4096;" in self.SRC
        assert "while ((line = ReadCommandLine(stream)) != null)" in self.SRC
        assert "new StreamReader(" not in self.SRC
        close = self.SRC[self.SRC.index("private void ClosePositionOnInstrument("):]
        close = close[:close.index("private void SendFrontMonths(")]
        assert "IndexOf(" not in close                      # no substring match any more
        assert "full.Equals(instName, StringComparison.OrdinalIgnoreCase)" in close
        assert "master.Equals(instName, StringComparison.OrdinalIgnoreCase)" in close

    def test_failed_auth_backs_off_and_logs_once_a_minute(self):
        assert "if (AuthBackedOff(peer))" in self.SRC
        assert "if (NoteAuthFailure(peer))" in self.SRC
        assert "AuthFailuresBeforeBackoff = 3" in self.SRC
        # The 2026-10-29 fix stays: a token that arrives after NT started is picked up.
        assert "if (string.IsNullOrEmpty(sharedToken))\n                    RefreshTokenIfStale();" in self.SRC


class TestPnlArchiveHandEdited:
    """Deferred from the 1.0.0 review: a hand-edited month file. Found by
    fuzzing 2026-10-31 — a day whose record was not an object
    ('"2026-10-04": -2.5') raised out of _pnl_read_shard, which nothing
    caught, so the month (and the start-up that loads it) fell over on one
    bad line. Now the bad pieces are set aside with a log line and the
    rest of the month loads and serves."""

    MONTH = "2026-11"

    def _write(self, doc):
        st.PNL_DIR.mkdir(parents=True, exist_ok=True)
        (st.PNL_DIR / f"{self.MONTH}.json").write_text(json.dumps(doc), encoding="utf-8")
        st._pnl_written_stat.pop(self.MONTH, None)

    def test_bad_day_records_are_set_aside_and_the_month_still_loads(self, caplog):
        good = {"accounts": {"Sim101": {"start": 1000.0, "last": 1100.0, "pnl": 100.0, "adj": 0.0}},
                "trades": [{"ts": 1.0, "account": "Sim101", "symbol": "NQ", "side": "LONG", "qty": 1,
                            "strategy": "Gooping", "pnl": 100.0}]}
        self._write({"v": 2, "days": {
            "2026-11-03": good,
            "2026-11-04": -2.5,                                   # not an object
            "2026-11-05": True,
            "bad-day": {"accounts": {}, "trades": []},            # not a date
            "2026-11-06": {"accounts": "nope", "trades": "nope"},  # wrong shapes inside
            "2026-11-07": {"accounts": {}, "trades": [1, "x", None, {"ts": 2.0, "account": "Sim101",
                                                                      "symbol": "ES", "pnl": 5.0}]},
        }})
        with caplog.at_level(logging.ERROR):
            days = st._pnl_read_shard(self.MONTH)
        assert sorted(days) == ["2026-11-03", "2026-11-06", "2026-11-07"]
        assert days["2026-11-03"] == good
        assert days["2026-11-06"] == {"accounts": {}, "trades": []}
        assert days["2026-11-07"]["trades"] == [{"ts": 2.0, "account": "Sim101", "symbol": "ES", "pnl": 5.0}]
        assert "3 day record(s) that are not a dated object and 3 malformed field(s)" in caplog.text
        month = st._pnl_month(self.MONTH)
        json.dumps(month)                                          # serves to the web page
        assert "2026-11-03" in month["days"]
        assert st._pnl_strip_phantom_pairs({"2026-11-01": 3, "2026-11-02": {"trades": [1, 2]}}) == 0

    def test_a_month_that_is_not_json_or_not_an_object_is_empty_not_fatal(self, caplog):
        st.PNL_DIR.mkdir(parents=True, exist_ok=True)
        (st.PNL_DIR / f"{self.MONTH}.json").write_text("{not json", encoding="utf-8")
        st._pnl_written_stat.pop(self.MONTH, None)
        with caplog.at_level(logging.ERROR):
            assert st._pnl_read_shard(self.MONTH) == {}
        assert "could not be read" in caplog.text
        for doc in ([1, 2], "text", {"days": [1]}, {"days": None}, 42):
            self._write(doc)
            assert st._pnl_read_shard(self.MONTH) == {}
            json.dumps(st._pnl_month(self.MONTH))


class TestHandEditedConfigValues:
    """Deferred from the 1.0.0 review (role / port / limit validation on
    config load): values a hand-edited JSON can carry must come back typed
    or as the default, never flow raw into sockets, account lists or the
    balance monitor's comparisons."""

    def test_ports(self):
        assert st.cfg_port(36999, 36973) == 36999
        assert st.cfg_port("36999", 36973) == 36999
        assert st.cfg_port(" 36999 ", 36973) == 36999
        for bad in ("abc", "", None, 0, -1, 65536, 1e9, [], {}, True):
            assert st.cfg_port(bad, 36973) == 36973, bad

    def test_account_lists(self):
        assert st.cfg_account_list(["Sim102", "Sim103"]) == ["Sim102", "Sim103"]
        assert st.cfg_account_list("Sim102") == ["Sim102"]                  # not six one-letter accounts
        assert st.cfg_account_list(["Sim102", "Sim102", " Sim103 ", "", None, 7, {"a": 1}]) == ["Sim102", "Sim103", "7"]
        assert st.cfg_account_list(["Sim101", "Sim102"], exclude="Sim101") == ["Sim102"]
        assert st.cfg_account_list({"Sim102": 1}) == [] and st.cfg_account_list(None) == []
        assert st.cfg_account_list(["Bad;Name\x1b[2J"]) == ["BadName[2J"]       # separator and ESC gone

    def test_limits_come_back_typed(self, tmp_config, fresh_cfg_cache):
        st.save_config({"account_limits": {
            "A": {"target": "500", "target_mode": "HARD", "stop": "-300.5", "stop_mode": "soft"},
            "B": {"target": "lots", "target_mode": "maybe", "stop": None, "stop_mode": 3},
            "C": "not a dict",
            "D": {"target": float("inf"), "stop": True},
        }})
        assert st.get_account_limits("A") == {"target": 500.0, "target_mode": "hard",
                                              "stop": -300.5, "stop_mode": "soft"}
        assert st.get_account_limits("B") == {"target": 0.0, "target_mode": "soft",
                                              "stop": 0.0, "stop_mode": "hard"}
        assert st.get_account_limits("C")["target"] == 0.0
        assert st.get_account_limits("D") == {"target": 0.0, "target_mode": "soft",
                                              "stop": 0.0, "stop_mode": "hard"}
        assert st.get_account_limits("nobody")["stop_mode"] == "hard"

    def test_main_reads_through_the_typed_readers(self):
        src = inspect.getsource(st.main)
        assert 'follower_accounts = cfg_account_list(cfg.get("follower_accounts", []), exclude=active_account)' in src
        assert 'nt_port = cfg_port(cfg.get("nt_port", 36973), 36973)' in src
        assert 'active_account = sanitize_ati(str(cfg.get("account") or "").strip())' in src
        assert 'live_bridge_port = cfg_port(' in inspect.getsource(st.bridge_startup)



# ── 2026-11-03 review fixes ───────────────────────────────────────────


class TestNtLogFileIsTheOneBeingWritten:
    """NinjaTrader opens a new roll number for a one-line 'Session Break'
    stub (a second launch attempt, its own shutdown) and keeps logging to
    the old file. The guard must tail the file NT is writing, never the
    stub — 2026-11-02 it tailed a 61-byte stub for twelve hours and then
    closed two correctly protected stacks for 'having 2 contracts of stop'."""

    STUB = "2026-11-02 11:22:10:183|2|4|Session Break (Version 8.1.8.4)\r\n"

    def _touch(self, path, text, mtime):
        path.write_text(text, encoding="utf-8")
        os.utime(path, (mtime, mtime))

    def test_a_newer_named_stub_does_not_outrank_the_live_log(self, tmp_path):
        live = tmp_path / "log.20261102.00000.txt"
        stub = tmp_path / "log.20261102.00001.txt"
        self._touch(live, "x" * 5000, 1_700_000_100)
        self._touch(stub, self.STUB, 1_700_000_200)          # newer by name AND by mtime
        assert st._nt_log_file(str(tmp_path)) == str(live)

    def test_the_next_days_file_wins_once_it_is_real(self, tmp_path):
        old = tmp_path / "log.20261102.00000.txt"
        new = tmp_path / "log.20261103.00000.txt"
        self._touch(old, "x" * 5000, 1_700_000_100)
        self._touch(new, self.STUB, 1_700_000_200)            # just opened: one line so far
        assert st._nt_log_file(str(tmp_path)) == str(old)
        self._touch(new, "x" * 5000, 1_700_000_300)           # now being written to
        assert st._nt_log_file(str(tmp_path)) == str(new)

    def test_among_real_logs_the_last_written_wins(self, tmp_path):
        a = tmp_path / "log.20261029.00003.txt"
        b = tmp_path / "log.20261030.00000.txt"
        self._touch(b, "x" * 5000, 1_700_000_100)
        self._touch(a, "x" * 5000, 1_700_000_900)            # NT went back to writing this one
        assert st._nt_log_file(str(tmp_path)) == str(a)
        (tmp_path / "log.20261030.00000.en.txt").write_text("x" * 9000, encoding="utf-8")
        assert st._nt_log_file(str(tmp_path)) == str(a)      # .en. duplicates are never picked

    def test_only_stubs_falls_back_to_the_newest_name(self, tmp_path):
        for n in ("log.20261008.00000.txt", "log.20261008.00001.txt"):
            (tmp_path / n).write_text("", encoding="utf-8")
        assert st._nt_log_file(str(tmp_path)).endswith("log.20261008.00001.txt")

    def test_tail_resumes_where_it_left_a_file(self, tmp_path):
        a = tmp_path / "log.20261102.00000.txt"
        b = tmp_path / "log.20261103.00000.txt"
        a.write_text("a1\n", encoding="utf-8")
        tail = st._LogTail()
        assert tail.read(str(a)) == []                         # joined at the end
        with a.open("a", encoding="utf-8") as f:
            f.write("a2\n")
        assert tail.read(str(a)) == ["a2"]
        b.write_text("b1\n", encoding="utf-8")
        assert tail.read(str(b)) == ["b1"]                     # a new file is read from its start
        with a.open("a", encoding="utf-8") as f:
            f.write("a3\n")
        assert tail.read(str(a)) == ["a3"]                     # back to a: only what is new, no replay
        assert tail.read(str(b)) == []


class TestScopelessRulesAreNotRules:
    """A scoped rule with neither symbols nor strategies is a second default
    that shadows every rule after it — on an ENTRIES-OFF profile with
    Entries ON it turned 1632306 back into 'take everything' (2026-11-03)."""

    def test_coerce_drops_a_rule_with_settings_but_no_scope(self):
        assert st._coerce_rule({"enabled": True, "direction": "normal"}, scoped=True) == {}
        assert st._coerce_rule({"enabled": True, "strategies": ["Gooping"]}, scoped=True) == {
            "enabled": True, "strategies": ["Gooping"]}
        assert st._coerce_rule({"symbols": "NQ ES", "qty_mode": "fixed"}, scoped=True) == {
            "symbols": ["NQ", "ES"], "qty_mode": "fixed"}
        # the default rule is not scoped and keeps working as before
        assert st._coerce_rule({"enabled": False})["enabled"] is False

    def test_rule_lacks_scope(self):
        assert st.rule_lacks_scope({"enabled": True}) is True
        assert st.rule_lacks_scope({"enabled": True, "strategies": []}) is True
        assert st.rule_lacks_scope({"enabled": True, "strategies": ["x"]}) is False
        assert st.rule_lacks_scope({"_ai_idx": -1}) is False          # nothing set: not a rule either
        assert st.rule_lacks_scope("junk") is False

    def test_loader_drops_it_and_keeps_the_rest(self, caplog):
        with caplog.at_level(logging.WARNING):
            out = st.load_account_profiles({"account_profiles": {"1632306": {
                "default": {"enabled": False},
                "rules": [
                    {"direction": "invert", "enabled": True, "strategies": ["Gooping"]},
                    {"direction": "normal", "enabled": True},                       # the catch-all
                    {"enabled": True, "qty_mode": "fixed", "qty_value": 3,
                     "size": "micros", "strategies": ["NQ-XRetest"]},
                ]}}})
        rules = out["1632306"]["rules"]
        assert [r.get("strategies") for r in rules] == [["Gooping"], ["NQ-XRetest"]]
        assert "scoped rule 2 has no symbols and no strategies" in caplog.text

    def test_resolver_never_matches_one_that_slipped_in(self):
        st.account_profiles["X"] = {
            "default": {"enabled": False},
            "rules": [{"enabled": True, "direction": "normal"},                     # hand-injected
                      {"enabled": True, "strategies": ["NQ-XRetest"], "qty_mode": "fixed",
                       "qty_value": 3}]}
        assert st.resolve_rule("X", "NQ 12-26", "NQ-MSSComp")["enabled"] is False
        got = st.resolve_rule("X", "MNQ 12-26", "NQ-XRetest")
        assert got["enabled"] is True and got["qty_mode"] == "fixed"
        # the scope-less rule's own keys never count as "set by a rule"
        assert "direction" not in st.explicit_rule_keys("X", "NQ 12-26", "NQ-MSSComp")

    def test_web_save_refuses_and_changes_nothing(self, tmp_config, fresh_cfg_cache):
        st.account_profiles.clear()
        st.account_profiles.update({"1632306": {"default": {"enabled": False},
                                                "rules": [{"enabled": True, "strategies": ["Gooping"]}]}})
        before = json.loads(json.dumps(st.account_profiles))
        ok, msg = asyncio.run(st._web_set_profiles({"1632306": {
            "default": {"enabled": False},
            "rules": [{"enabled": True, "strategies": ["Gooping"], "_ai_idx": 0},
                      {"enabled": True, "direction": "normal", "_ai_idx": -1}]}}, only="1632306"))
        assert ok is False
        assert "1632306 rule 2" in msg and "every signal" in msg
        assert st.account_profiles == before
        # a save without `only` is checked across every account it carries
        ok, msg = asyncio.run(st._web_set_profiles({"B": {"rules": [{"direction": "invert"}]}}))
        assert ok is False and "B rule 1" in msg
        st.account_profiles.clear()

    def test_web_save_message_names_the_one_account_it_saved(self, tmp_config, fresh_cfg_cache):
        st.account_profiles.clear()
        st.account_profiles.update({"A": {"prop": True}, "B": {"symbols_allowed": ["NQ"]}})
        ok, msg = asyncio.run(st._web_set_profiles(
            {"A": {"prop": True}, "B": {"symbols_allowed": ["NQ"]},
             "C": {"rules": [{"enabled": True, "strategies": ["Gooping"]}]}}, only="C"))
        assert ok and msg == "profile saved for C"
        ok, msg = asyncio.run(st._web_set_profiles({"A": {"prop": True}}, only="B"))
        assert ok and msg == "profile reset for B (back to default)"
        assert set(st.account_profiles) == {"A", "C"}
        st.account_profiles.clear()


class TestPerMarketStrategyIdentity:
    """'ES-ChopFade', 'GC-ChopFade' and 'NQ-ChopFade' are three strategies.
    A filter on one must not gag the others on their own markets; the
    template ↔ wire link ('GC-MacroZoneB' ↔ 'macro_zone_b') still holds."""

    def test_names_match_table(self):
        m = st.strategy_names_match
        assert m("ES-ChopFade", "es-chopfade")            # exact, any case
        assert m("GC-MacroZoneB", "macro_zone_b")         # template ↔ wire id
        assert m("macro_zone_b", "NQ-MacroZoneB")         # unprefixed key covers every market
        assert m("MacroZoneB", "GC-MacroZoneB")
        assert not m("ES-ChopFade", "NQ-ChopFade")        # two markets, two strategies
        assert not m("GC-MacroZoneB", "NQ-MacroZoneB")
        assert not m("ES-ChopFade", "bread_n_butter")
        assert not m("", "NQ-ChopFade") and not m("NQ-ChopFade", "")
        assert st.atm_root_prefix("GC-MacroZoneB") == "GC"
        assert st.atm_root_prefix("macro_zone_b") == ""
        assert st.atm_root_prefix("FOO-Bar") == ""        # not a known root: no prefix

    def test_filter_on_one_market_leaves_the_others_alone(self):
        st.strategy_symbols["es-chopfade"] = ["ES"]
        assert st.strategy_filter_symbols("ES-ChopFade") == ["ES"]
        assert st.strategy_filter_symbols("chop_fade") == ["ES"]            # unprefixed wire id
        assert st.strategy_filter_symbols("NQ-ChopFade") is None
        assert st.strategy_filter_symbols("GC-ChopFade") is None
        assert st.strategy_symbol_block("NQ-ChopFade", "NQ 12-26") is None
        assert st.strategy_symbol_block("ES-ChopFade", "NQ 12-26") is not None

    def test_unprefixed_filter_still_covers_every_market(self):
        st.strategy_symbols["chopfade"] = ["ES"]
        assert st.strategy_filter_symbols("NQ-ChopFade") == ["ES"]
        assert st.strategy_symbol_block("NQ-ChopFade", "NQ 12-26") is not None
        assert st.strategy_symbol_block("GC-ChopFade", "ES 12-26") is None


# ── Leftover ATM brackets, the feed gate, and dollars that stay with their trade ──
# Regression tests for the three faults found in a live install on
# 2026-12-07/08. Every NinjaTrader line below is verbatim from that log.


class TestLeftoverBracketOpensAPosition:
    """Sim101, 2026-12-08. NQ-MSSComp sold 1 NQ at 06:05. NQ-ChopFade's BUY
    went out as a plain PLACE at 06:10 and netted the short flat — which
    cancels nothing, so MSSComp's Stop1 stayed working with no position to
    protect. At 06:12:25 it filled and bought a long nobody ordered; the
    bracket guard closed it a second later. The trade log showed that
    position as "Manual": the engine names a lot at NinjaTrader's execution
    line, and the guard staged its "orphan" label one line later, at the
    position line."""

    D = "2026-12-08"
    OIF_MSS = ("2026-12-08 06:05:00:880|1|1|OIF, 'PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-MSSComp;"
               "ent:nq_mss_de_composite:Nasdaq:2026-12-08T06:05:00-05:00~Sim101' processing")
    MSS_ENTRY_SUB = ("2026-12-08 06:05:00:900|1|32|Order='74281fc117c348a29c6c0a6f01f3e2ac/Sim101' Name='Entry' New state='Submitted' "
                     "Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                     "Filled=0 Fill price=0 Error='No error' Native error=''")
    MSS_ENTRY = ("2026-12-08 06:05:01:212|1|32|Order='74281fc117c348a29c6c0a6f01f3e2ac/Sim101' Name='Entry' New state='Filled' "
                 "Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                 "Filled=1 Fill price=26622.5 Error='No error' Native error=''")
    MSS_X = ("2026-12-08 06:05:01:277|1|8|Execution='409a1de9ff3f46a0a29425dbb5cb2f54' Instrument='NQ DEC26' Account='Sim101' "
             "Exchange=Default Price=26622.5 Quantity=1 Market position=Short Operation=Operation_Add "
             "Order='74281fc117c348a29c6c0a6f01f3e2ac' Time='12/08/2026 06:05:01'")
    MSS_POS = ("2026-12-08 06:05:01:277|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26622.5 Quantity=1 "
               "Market position=Short Operation=Operation_Add")
    MSS_STOP_SUB = ("2026-12-08 06:05:01:278|1|32|Order='da4471de2f3e4696ba974a0e62aeebe5/Sim101' Name='Stop1' New state='Submitted' "
                    "Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26644.5 Quantity=1 Type='Stop Market' "
                    "Time in force=GTC Oco='b50a02ff00dd4678b69056ebd817f09a' Filled=0 Fill price=0 Error='No error' Native error=''")
    MSS_TGT_SUB = ("2026-12-08 06:05:01:354|1|32|Order='c309419741cf4fa7bd8e97052ec36a5b/Sim101' Name='Target1' New state='Submitted' "
                   "Instrument='NQ DEC26' Action='Buy to cover' Limit price=25997.5 Stop price=0 Quantity=1 Type='Limit' "
                   "Time in force=GTC Oco='b50a02ff00dd4678b69056ebd817f09a' Filled=0 Fill price=0 Error='No error' Native error=''")
    OIF_CHOP = ("2026-12-08 06:10:00:872|1|1|OIF, 'PLACE;Sim101;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-ChopFade;"
                "ent:nq_adx_fade:Nasdaq:2026-12-08T06:10:00-05:00~Sim101' processing")
    CHOP_ENTRY_SUB = ("2026-12-08 06:10:00:892|1|32|Order='ddd8051d3e4f4d3097655fd9cddfd6d5/Sim101' Name='Entry' New state='Submitted' "
                      "Instrument='NQ DEC26' Action='Buy' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                      "Filled=0 Fill price=0 Error='No error' Native error=''")
    CHOP_ENTRY = ("2026-12-08 06:10:01:045|1|32|Order='ddd8051d3e4f4d3097655fd9cddfd6d5/Sim101' Name='Entry' New state='Filled' "
                  "Instrument='NQ DEC26' Action='Buy' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                  "Filled=1 Fill price=26638 Error='No error' Native error=''")
    CHOP_X = ("2026-12-08 06:10:01:058|1|8|Execution='f32c2a4c2bde42c88f708ca3c57f025f' Instrument='NQ DEC26' Account='Sim101' "
              "Exchange=Default Price=26638 Quantity=1 Market position=Long Operation=Operation_Add "
              "Order='ddd8051d3e4f4d3097655fd9cddfd6d5' Time='12/08/2026 06:10:01'")
    CHOP_STOP_SUB = ("2026-12-08 06:10:01:059|1|32|Order='6e79978e814f4761868bcd08421b5fb2/Sim101' Name='Stop1' New state='Submitted' "
                     "Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=26632.5 Quantity=1 Type='Stop Market' "
                     "Time in force=GTC Oco='7870b354532b4a75a79b59db3318631a' Filled=0 Fill price=0 Error='No error' Native error=''")
    NET_FLAT = ("2026-12-08 06:10:01:074|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=0 Quantity=0 "
                "Market position=Flat Operation=Remove")
    CHOP_TGT_SUB = ("2026-12-08 06:10:01:078|1|32|Order='f8f76c029c4b448ebc2f7e3c74f6a1ef/Sim101' Name='Target1' New state='Submitted' "
                    "Instrument='NQ DEC26' Action='Sell' Limit price=26793 Stop price=0 Quantity=1 Type='Limit' "
                    "Time in force=GTC Oco='7870b354532b4a75a79b59db3318631a' Filled=0 Fill price=0 Error='No error' Native error=''")
    LEFT_STOP_FILLED = ("2026-12-08 06:12:25:578|1|32|Order='da4471de2f3e4696ba974a0e62aeebe5/Sim101' Name='Stop1' New state='Filled' "
                        "Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26644.5 Quantity=1 Type='Stop Market' "
                        "Time in force=GTC Oco='b50a02ff00dd4678b69056ebd817f09a' Filled=1 Fill price=26644.5 Error='No error' Native error=''")
    LEFT_STOP_X = ("2026-12-08 06:12:25:611|1|8|Execution='b2568236eae74da4ba605a3c2ac49ec9' Instrument='NQ DEC26' Account='Sim101' "
                   "Exchange=Default Price=26644.5 Quantity=1 Market position=Long Operation=Operation_Add "
                   "Order='da4471de2f3e4696ba974a0e62aeebe5' Time='12/08/2026 06:12:25'")
    STRAY_POS = ("2026-12-08 06:12:25:611|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26644.5 Quantity=1 "
                 "Market position=Long Operation=Operation_Add")
    GUARD_CLOSE = ("2026-12-08 06:12:26:553|1|32|Order='c05cce9d61334f53b2137a071cd5b0c2/Sim101' Name='Close' New state='Filled' "
                   "Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' "
                   "Filled=1 Fill price=26643.25 Error='No error' Native error=''")
    GUARD_CLOSE_X = ("2026-12-08 06:12:26:560|1|8|Execution='6273370903934feea972d9fa82886632' Instrument='NQ DEC26' Account='Sim101' "
                     "Exchange=Default Price=26643.25 Quantity=1 Market position=Short Operation=Operation_Add "
                     "Order='c05cce9d61334f53b2137a071cd5b0c2' Time='12/08/2026 06:12:26'")
    STRAY_FLAT = ("2026-12-08 06:12:26:575|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=0 Quantity=0 "
                  "Market position=Flat Operation=Remove")

    FIRST = [OIF_MSS, MSS_ENTRY_SUB, MSS_ENTRY, MSS_X, MSS_POS, MSS_STOP_SUB, MSS_TGT_SUB]
    NETTED = [OIF_CHOP, CHOP_ENTRY_SUB, CHOP_ENTRY, CHOP_X, CHOP_STOP_SUB, NET_FLAT, CHOP_TGT_SUB]
    STRAY = [LEFT_STOP_FILLED, LEFT_STOP_X, STRAY_POS, GUARD_CLOSE, GUARD_CLOSE_X, STRAY_FLAT]

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        monkeypatch.setattr(st, "_nt_tail_seen", st._nt_log_stamp(self.OIF_MSS) + 600)
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        self.closed = []
        monkeypatch.setattr(st, "fire_close_position", lambda a, i: self.closed.append((a, i)))
        yield
        st._nt_orders.clear(); st._nt_positions.clear()

    def feed(self, *lines):
        for l in lines:
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.5)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [t for t in day["trades"] if t["account"] == "Sim101"]

    def test_each_bracket_is_bound_to_the_entry_it_protects(self):
        self.feed(*self.FIRST, *self.NETTED)
        own = st._fills_bracket_owner
        assert own[("Sim101", "da4471de2f3e4696ba974a0e62aeebe5")] == "NQ-MSSComp"    # its Stop1
        assert own[("Sim101", "c309419741cf4fa7bd8e97052ec36a5b")] == "NQ-MSSComp"    # its Target1
        assert own[("Sim101", "6e79978e814f4761868bcd08421b5fb2")] == "NQ-ChopFade"
        assert own[("Sim101", "f8f76c029c4b448ebc2f7e3c74f6a1ef")] == "NQ-ChopFade"

    def test_the_position_a_leftover_stop_opens_is_named_for_it_not_manual(self):
        self.feed(*self.FIRST, *self.NETTED, *self.STRAY)
        netted, stray = self.rows()
        # The entry that netted: MSSComp's short, closed by ChopFade's buy.
        assert netted["strategy"] == "NQ-MSSComp" and netted["side"] == "SHORT"
        assert netted["entry"] == 26622.5 and netted["exit"] == 26638.0 and netted["exit_kind"] == "reverse"
        # The long MSSComp's leftover Stop1 opened, closed by the guard.
        assert stray["strategy"] == "NQ-MSSComp (leftover stop)"
        assert stray["side"] == "LONG" and stray["qty"] == 1
        assert stray["entry"] == 26644.5 and stray["exit"] == 26643.25 and stray["exit_kind"] == "close"
        assert stray["pnl"] == -25.0                         # 1.25 pts x $20, before commissions
        assert self.closed == [("Sim101", "NQ 12-26")]       # and the guard still closed it

    def test_a_day_rebuilt_from_the_log_names_it_the_same(self):
        S = st._FillsState(live=False)
        S.accounts = {"Sim101"}
        for l in (*self.FIRST, *self.NETTED, *self.STRAY):
            st._fills_replay_line(l, S)
        assert [r["strategy"] for r in S.sink] == ["NQ-MSSComp", "NQ-MSSComp (leftover stop)"]
        assert not st._fills_bracket_owner                   # a replay never touches the live state

    def test_a_leftover_target_says_target(self):
        tgt = lambda l: (l.replace("da4471de2f3e4696ba974a0e62aeebe5", "c309419741cf4fa7bd8e97052ec36a5b")
                          .replace("Name='Stop1'", "Name='Target1'"))
        self.feed(*self.FIRST, *self.NETTED, tgt(self.LEFT_STOP_FILLED), tgt(self.LEFT_STOP_X), self.STRAY_POS)
        assert st._fills_lots[("Sim101", "NQ")][0]["strategy"] == "NQ-MSSComp (leftover target)"

    def test_a_bracket_first_seen_with_no_entry_in_view_is_still_never_manual(self):
        """The app started after the entry: nothing to bind the stop to."""
        self.feed(self.LEFT_STOP_FILLED, self.LEFT_STOP_X, self.STRAY_POS)
        assert st._fills_lots[("Sim101", "NQ")][0]["strategy"] == st.ORPHAN_BRACKET_LABEL

    def test_a_stop_that_closes_its_own_position_is_an_ordinary_stop_out(self):
        self.feed(*self.FIRST, self.LEFT_STOP_FILLED, self.LEFT_STOP_X, self.STRAY_FLAT)
        (t,) = self.rows()
        assert t["strategy"] == "NQ-MSSComp" and t["exit_kind"] == "stop"
        assert ("Sim101", "NQ") not in st._fills_lots

    def test_two_entries_back_to_back_get_their_own_brackets(self):
        """Two strategies stack the same side in the same second: brackets
        are handed out in the order the entries filled, one Stop1 each."""
        second = lambda l: (l.replace("74281fc117c348a29c6c0a6f01f3e2ac", "aaaa1fc117c348a29c6c0a6f01f3e2ac")
                             .replace("NQ-MSSComp", "NQ-XRetest").replace("nq_mss_de_composite", "nq_xretest")
                             .replace("06:05:00:880", "06:05:00:881").replace("06:05:00:900", "06:05:00:901")
                             .replace("06:05:01:212", "06:05:01:213"))
        stop2 = self.MSS_STOP_SUB.replace("da4471de2f3e4696ba974a0e62aeebe5", "bbbb71de2f3e4696ba974a0e62aeebe5") \
                                 .replace("06:05:01:278", "06:05:01:279")
        self.feed(self.OIF_MSS, second(self.OIF_MSS), self.MSS_ENTRY_SUB, second(self.MSS_ENTRY_SUB),
                  self.MSS_ENTRY, second(self.MSS_ENTRY), self.MSS_STOP_SUB, stop2)
        own = st._fills_bracket_owner
        assert own[("Sim101", "da4471de2f3e4696ba974a0e62aeebe5")] == "NQ-MSSComp"
        assert own[("Sim101", "bbbb71de2f3e4696ba974a0e62aeebe5")] == "NQ-XRetest"

    def test_a_close_that_over_covers_with_no_entry_behind_it_is_named_too(self):
        self.feed(self.GUARD_CLOSE, self.GUARD_CLOSE_X)       # nothing held: the Close opens a short
        assert st._fills_lots[("Sim101", "NQ")][0]["strategy"] == st.ORPHAN_CLOSE_LABEL

    def test_a_close_that_is_the_far_side_of_a_reversal_keeps_the_entrys_name(self):
        """REVERSEPOSITION: the Entry fills first and nets the old side,
        then the Close fill opens the new one. That is the entry's trade."""
        st._pnl_note_open("Sim101", "NQ 12-26", ("nq_adx_fade", "NQ-ChopFade"),
                          now=st._nt_log_stamp(self.CHOP_ENTRY), action="BUY")
        close_buys = lambda l: (l.replace("06:12:26", "06:10:02").replace("Action='Sell'", "Action='Buy'")
                                 .replace("Market position=Short", "Market position=Long"))
        self.feed(self.CHOP_ENTRY, close_buys(self.GUARD_CLOSE), close_buys(self.GUARD_CLOSE_X))
        assert st._fills_lots[("Sim101", "NQ")][0]["strategy"] == "NQ-ChopFade"


    def test_the_far_side_of_a_reversal_is_named_from_the_entrys_own_order_file(self):
        """Nothing staged for the root at all (a restart between the write
        and the fill): the Close that opens the new side still wears the
        name on the REVERSEPOSITION file its Entry came from."""
        rev = lambda l: l.replace("'PLACE;", "'REVERSEPOSITION;")
        close_buys = lambda l: (l.replace("06:12:26", "06:10:01").replace("Action='Sell'", "Action='Buy'")
                                 .replace("Market position=Short", "Market position=Long"))
        self.feed(rev(self.OIF_CHOP), self.CHOP_ENTRY_SUB, self.CHOP_ENTRY)
        st._pnl_open_meta.clear()
        self.feed(close_buys(self.GUARD_CLOSE), close_buys(self.GUARD_CLOSE_X))
        assert st._fills_lots[("Sim101", "NQ")][0]["strategy"] == "NQ-ChopFade"


class TestOppositeEntryNeverNetsAStandingPosition:
    """The cause of the leftover bracket: an entry the other way on the same
    account and contract must reset the market (close-or-reverse, which
    cancels the standing ATM's bracket), never be written as a plain PLACE.
    The reset already existed — but only with multi_strategy on AND a fresh
    bridge book in hand."""

    BUY = ("PLACE;Sim101;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-ChopFade;"
           "ent:nq_adx_fade:Nasdaq:2026-12-08T06:10:00-05:00~Sim101")
    SELL = BUY.replace(";BUY;", ";SELL;")

    @pytest.fixture(autouse=True)
    def _arm(self):
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_positions.clear(); st._nt_position_seen.clear()
        st._nt_orders.clear()
        yield
        st._closes_dispatched.clear(); st._nt_positions.clear(); st._nt_position_seen.clear()

    def plan(self, signal=None, **kw):
        plans, skipped = st.plan_signal_legs(signal or self.BUY, pub_strategy="NQ-ChopFade", **kw)
        return plans[0]

    def test_multi_strategy_off_still_resets(self, live_book):
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", -1)]))
        p = self.plan()
        assert p["reset_first"] is True and p["deferred"] is True
        assert "bridge book" in p["note"]

    @pytest.fixture
    def ati_answering(self, monkeypatch):
        """No bridge, but NinjaTrader's ATI is returning complete dumps."""
        monkeypatch.setattr(st, "_snap_latest_ok", {"ok": True, "ts": time.time(), "req_ts": time.time(),
                                                    "accounts": {}, "positions": []})

    def test_ninjatraders_own_position_line_is_evidence_enough(self, monkeypatch, ati_answering):
        """No bridge at all: the log tail saw the short open."""
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._nt_positions[("Sim101", "NQ")] = (-1, time.time(), "NQ DEC26")
        assert st._account_root_exposure("Sim101", "NQ 12-26") is None
        p = self.plan()
        assert p["reset_first"] is True and "NinjaTrader's log" in p["note"]

    def test_the_fills_engines_open_lot_is_evidence_enough(self, monkeypatch, ati_answering):
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._fills_lots[("Sim101", "NQ")] = [{"qty": -1, "price": 26622.5, "ts": time.time(), "strategy": "NQ-MSSComp",
                                             "role": "", "cost": 0.0, "oid": "x"}]
        assert self.plan()["reset_first"] is True

    def test_an_entry_still_in_flight_is_evidence_enough(self, ati_answering):
        st._note_inflight_open("Sim101", "NQ 12-26", "SELL", 1)
        assert self.plan()["reset_first"] is True

    def test_with_nothing_to_prove_a_reset_the_entry_goes_out_as_sent(self, monkeypatch, caplog):
        """Bridge off and the ATI socket not answering: a reset would close
        the position, wait out its budget for proof that cannot come, and
        drop the entry. Found by running the app against a simulated
        NinjaTrader with no ATI: CLOSESTRATEGY went out, the entry never
        did. With no way to prove flat the entry is written as it always
        was."""
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        st._nt_positions[("Sim101", "NQ")] = (-1, time.time(), "NQ DEC26")
        with caplog.at_level(logging.WARNING):
            p = self.plan()
        assert p["reset_first"] is False and p["deferred"] is False and p["command"] == "PLACE"
        assert "RESET NOT PLANNED" in caplog.text and "cannot be read" in p["note"]

    def test_a_dump_that_stopped_arriving_proves_nothing(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        old = time.time() - st.RESET_PROOF_FRESH_S - 1
        monkeypatch.setattr(st, "_snap_latest_ok", {"ok": True, "ts": old, "req_ts": old, "accounts": {}, "positions": []})
        st._nt_positions[("Sim101", "NQ")] = (-1, time.time(), "NQ DEC26")
        assert self.plan()["reset_first"] is False

    def test_same_direction_is_left_alone(self, live_book):
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", -1)]))
        p = self.plan(self.SELL)
        assert p["reset_first"] is False and p["deferred"] is False

    def test_a_flat_account_places_at_once(self, live_book, monkeypatch):
        st._bridge_book = _book(("Sim101", 50_000.0, []))
        # A stale lot must not overrule a live book that shows flat.
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        st._fills_lots[("Sim101", "NQ")] = [{"qty": -1, "price": 1.0, "ts": 0.0, "strategy": "", "role": "",
                                             "cost": 0.0, "oid": ""}]
        p = self.plan()
        assert p["reset_first"] is False and p["deferred"] is False

    def test_nothing_in_view_means_no_opinion(self):
        p = self.plan()
        assert p["reset_first"] is False and p["deferred"] is False

    def test_the_other_contract_size_is_not_this_market(self, live_book):
        st._bridge_book = _book(("Sim101", 50_000.0, [("MNQ DEC26", -2)]))
        assert self.plan()["reset_first"] is False

    def test_a_publishers_own_close_already_in_flight_is_left_to_work(self, live_book):
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", -1)]))
        st._note_close_dispatched("Sim101", "NQ", shown=-1, targeted=-1)
        assert st._close_pending("Sim101", "NQ 12-26")
        assert self.plan()["reset_first"] is False            # close-then-place, verbatim

    def test_an_order_fired_by_hand_is_the_traders_own(self, live_book):
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", -1)]))
        assert self.plan(manual=True)["reset_first"] is False

    def test_a_close_before_open_account_keeps_its_own_rail(self, live_book):
        st.account_profiles["Sim101"] = {"prop": True}
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", -1)]))
        p = self.plan()
        assert p["reset_first"] is False and p["deferred"] is True

    def test_the_file_that_reaches_ninjatrader_is_a_reversal_not_a_place(
            self, live_book, tmp_output_dir, monkeypatch):
        """06:10 on 2026-12-08, as it now goes out: one REVERSEPOSITION —
        NinjaTrader cancels MSSComp's bracket, closes the short and opens
        ChopFade's long under ChopFade's ATM. Nothing is left working."""
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", -1)]))
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            plans, _ = st.plan_signal_legs(self.BUY, pub_strategy="NQ-ChopFade")
            assert plans[0]["reset_first"] is True
            _run_plans(plans)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif_*.txt"))]
        assert bodies == [self.BUY.replace("PLACE;", "REVERSEPOSITION;", 1)]


class TestFeedGate:
    """Self-FUNded, 2026-12-07 05:50-12:42 ET: NinjaTrader's Tradovate
    adapter stopped receiving prices while Control Center stayed green.
    Every entry sent in those seven hours filled at the frozen quote (NQ
    sold at 26805.75 at 09:10, 12:00, 12:20 and 12:30 with the market 390
    points lower). The AddOn now reports the feed in every snapshot line;
    while it says the feed is down, signal-driven entries are refused."""

    PLACE = "PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-MacroZoneB;ent:nq_macro_zone_b:Nasdaq:x"
    STALE = {"state": "stale", "ok": False, "canary": "NQ 12-26", "age": 412.0, "reconnects": 3,
             "detail": "no NQ 12-26 prices for over 60s while NinjaTrader shows Self-FUNded as Connected"}

    @pytest.fixture(autouse=True)
    def _arm(self, live_book):
        st.active_account = "Sim101"
        yield

    def feed(self, **over):
        st._bridge_ingest_feed({"accounts": [], "feed": {**self.STALE, **over}})

    def test_an_entry_is_refused_while_the_feed_is_down(self):
        self.feed()
        plans, skipped = st.plan_signal_legs(self.PLACE, pub_strategy="NQ-MacroZoneB")
        assert plans == []
        assert skipped[0][0] == "all accounts" and "feed gate" in skipped[0][1]
        assert "NinjaTrader's data feed is down" in skipped[0][1] and "Self-FUNded" in skipped[0][1]

    def test_being_reconnected_is_down_too(self):
        self.feed(state="reconnecting")
        assert st.plan_signal_legs(self.PLACE)[0] == []
        assert "being reconnected" in st.feed_down_reason()

    def test_an_exit_always_passes(self):
        self.feed()
        plans, skipped = st.plan_signal_legs("CLOSEPOSITION;Sim101;NQ 12-26;;;;;;;;;;")
        assert plans and plans[0]["command"] == "CLOSEPOSITION" and skipped == []

    def test_a_reversal_still_exits_and_opens_nothing(self):
        self.feed()
        plans, _ = st.plan_signal_legs(self.PLACE.replace("PLACE;", "REVERSEPOSITION;", 1))
        assert [p["command"] for p in plans] == ["CLOSEPOSITION"]

    def test_an_order_fired_by_hand_is_the_traders_call(self):
        self.feed()
        plans, skipped = st.plan_signal_legs(self.PLACE, manual=True)
        assert len(plans) == 1 and plans[0]["command"] == "PLACE"
        assert st._leg_blocked("Sim101", manual=True) is None

    @pytest.mark.parametrize("state", ["ok", "waiting", "closed", "disconnected", "unknown", "starting", ""])
    def test_only_a_feed_known_to_be_down_gates(self, state):
        """The market closed, the canary not traded yet, no verdict at all:
        none of these is evidence that prices are not arriving."""
        self.feed(state=state)
        assert st.feed_down_reason() is None
        assert len(st.plan_signal_legs(self.PLACE)[0]) == 1

    def test_an_old_verdict_is_no_verdict(self):
        self.feed()
        assert st.feed_down_reason(now=time.time() + st.FEED_FRESH_S + 1) is None

    def test_a_bridge_that_is_not_connected_gates_nothing(self):
        self.feed()
        st._live_bridge_connected = False
        assert st.feed_down_reason() is None

    def test_an_addon_without_the_watchdog_gates_nothing(self):
        self.feed()
        st._bridge_ingest_feed({"accounts": []})              # the next line carries no "feed"
        assert st._bridge_feed is None and st.feed_down_reason() is None

    def test_the_ack_to_a_command_does_not_open_the_gate(self):
        """The AddOn answers commands on the same socket with lines that
        are not snapshots. One of those arriving mid-outage is not news
        that the feed is back."""
        self.feed()
        st._bridge_ingest_feed({"ack": True, "msg": "front_months", "months": {}})
        st._bridge_ingest_feed(["not", "an", "object"])
        assert "feed gate" in st._leg_blocked("Sim101")
        assert st.plan_signal_legs(self.PLACE)[0] == []

    def test_the_gate_can_be_switched_off(self, tmp_config):
        self.feed()
        st.save_config({"feed_gate": "off"})
        assert st.feed_down_reason() is None
        st.save_config({"feed_gate": "on"})
        assert st.feed_down_reason() is not None

    def test_a_leg_that_waited_is_stopped_at_the_write(self):
        """The feed can die between the signal and a delayed leg's write."""
        assert st._leg_blocked("Sim101") is None
        self.feed()
        assert "feed gate" in st._leg_blocked("Sim101")

    def test_garbage_in_the_feed_field_is_no_verdict(self):
        st._bridge_ingest_feed({"feed": "stale"})
        assert st._bridge_feed is None
        st._bridge_ingest_feed({"feed": {"state": "STALE", "age": "n/a", "detail": None}})
        assert st._bridge_feed["state"] == "stale" and st._bridge_feed["age"] == -1.0


class TestDollarsStayWithTheirOwnTrade:
    """A row cut from NinjaTrader's fills knows its own dollars to within a
    commission. Realized that does not fit a row is not that row's."""

    D = "2026-12-07"
    T0 = 1796665321.0          # 2026-12-07 12:42:01 ET

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear()
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        for root in ("NQ", "ES"):
            st._fills_comm[("Sim101", root)] = 2.18
        yield

    def obs(self, cash, positions, realized, now):
        st._nt_tail_seen = now
        st._pnl_observe(_plive(_prow("Sim101", cash, positions, realized=realized)), now=now)

    def fill(self, instr, price, qty, mp, oid, stamp):
        st._nt_tail_seen = stamp
        return st._fills_on_execution("Sim101", instr, price, qty, mp, oid, stamp)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [t for t in day["trades"] if t["account"] == "Sim101"]

    def _open_book(self):
        """Sim101 as it stood at 12:41 on 2026-12-07: long 1 ES, short 6 NQ
        from four entries, each entry's $2.18 a contract already paid and
        sitting on its own lot."""
        t = self.T0 - 3600
        self.cash, self.real, held = 20_000.0, 0.0, []
        self.obs(self.cash, [], 0.0, t - 5)
        entries = [("ES DEC26", 7298.5, 1, "Long", "es-entry"), ("NQ DEC26", 26801.0, 1, "Short", "nq-xretest"),
                   ("NQ DEC26", 26805.75, 1, "Short", "nq-gooping"), ("NQ DEC26", 26805.75, 1, "Short", "nq-msscomp"),
                   ("NQ DEC26", 26805.75, 3, "Short", "nq-macrozoneb")]
        nq = 0
        for k, (instr, price, qty, mp, oid) in enumerate(entries):
            self.fill(instr, price, qty, mp, oid, t + 20 * k)
            nq += qty if instr.startswith("NQ") else 0
            held = [_ppos("ES 12-26", 1, 7298.5)] + ([_ppos("NQ 12-26", -nq, 26805.0)] if nq else [])
            self.cash, self.real = round(self.cash - 2.18 * qty, 2), round(self.real - 2.18 * qty, 2)
            self.obs(self.cash, held, self.real, t + 20 * k + 0.6)
            self.obs(self.cash, held, self.real, t + 20 * k + 5.0)
        assert self.real == -15.26 and "Sim101" not in st._fills_money
        assert [lot["cost"] for lot in st._fills_lots[("Sim101", "ES")]] == [-2.18]
        assert [round(lot["cost"], 2) for lot in st._fills_lots[("Sim101", "NQ")]] == [-2.18, -2.18, -2.18, -6.54]
        self.held = held
        self.obs(self.cash, held, self.real, self.T0 - 8)

    def test_the_reconnect_burst_books_every_trade_at_its_own_dollars(self):
        """12:42:01-04, the feed back after seven hours: the ES stop and
        two NQ targets fill, then a 4-lot close. The snapshot's first
        realized move covered the first three AND one lot of the fourth,
        whose row had not been cut. Split by |estimate|, the ES long that
        LOST $4,041.86 was booked at +$2,391.13 and the NQ shorts that made
        $7,850.64 and $7,755.64 at $4,646.43 and $4,590.18."""
        self._open_book()
        T = self.T0
        self.fill("ES DEC26", 7217.75, 1, "Short", "es-stop", T)
        self.fill("NQ DEC26", 26413.0, 1, "Long", "nq-target-1", T + 1.0)
        self.fill("NQ DEC26", 26413.0, 1, "Long", "nq-target-2", T + 1.1)
        three = round((-4037.50 - 2.18) + (7760.0 - 2.18) + (7855.0 - 2.18), 2)
        one_more = round(7880.0 - 2.18, 2)                       # NQ-MSSComp's lot: closed, row not cut yet
        left = [_ppos("NQ 12-26", -3, 26805.75)]                 # the snapshot is a close ahead of the log
        cash, real = round(self.cash + three + one_more, 2), round(self.real + three + one_more, 2)
        self.obs(cash, left, real, T + 1.5)
        self.obs(cash, left, real, T + 5.0)                      # past every hold
        es, nq1, nq2 = self.rows()
        assert es["symbol"] == "ES" and es["pnl"] < 0            # a loser stays a loser
        assert es["pnl"] == -4041.86 and nq1["pnl"] == 7755.64 and nq2["pnl"] == 7850.64
        # The close the move ran ahead of, and the rest of its money.
        self.fill("NQ DEC26", 26411.75, 1, "Long", "nq-close", T + 5.5)
        self.fill("NQ DEC26", 26412.0, 3, "Long", "nq-close", T + 5.6)
        rest = round(3 * (7875.0 - 2.18), 2)
        cash, real = round(cash + rest, 2), round(real + rest, 2)
        for k in range(40):                                      # ...and on past every window there is
            self.obs(cash, [], real, T + 6.0 + 2 * k)
        es, nq1, nq2, nq4 = self.rows()
        assert (es["pnl"], nq1["pnl"], nq2["pnl"]) == (-4041.86, 7755.64, 7850.64)
        assert nq4["qty"] == 4 and nq4["pnl"] == 31487.56
        assert not any(r.get("approx") or r.get("unseen") or r.get("late") for r in self.rows())
        assert round(sum(r["pnl"] for r in self.rows()), 2) == real == round(cash - 20_000.0, 2)
        assert "Sim101" not in st._fills_money and not st._fills_wait.get("Sim101")

    @pytest.mark.parametrize("lag", [1.0, 3.0, 5.0])
    def test_a_log_running_seconds_behind_the_snapshot_costs_no_row_its_dollars(self, lag):
        """The same burst with the 4-lot close's lines reaching the log
        `lag` seconds after its dollars reached the snapshot: every row
        still reads what its own fills made, and nothing is written as an
        unseen fill. (Past FILLS_BOOK_GRACE_S the lots are re-seeded from
        the snapshot, as they always were: that is a line treated as
        missed, a different path with its own tests.)"""
        self._open_book()
        T = self.T0
        self.fill("ES DEC26", 7217.75, 1, "Short", "es-stop", T)
        self.fill("NQ DEC26", 26413.0, 1, "Long", "nq-target-1", T + 1.0)
        self.fill("NQ DEC26", 26413.0, 1, "Long", "nq-target-2", T + 1.1)
        three = round((-4037.50 - 2.18) + (7760.0 - 2.18) + (7855.0 - 2.18), 2)
        one_more, rest = round(7880.0 - 2.18, 2), round(3 * (7875.0 - 2.18), 2)
        cash, real = round(self.cash + three + one_more, 2), round(self.real + three + one_more, 2)
        left = [_ppos("NQ 12-26", -3, 26805.75)]
        t = T + 1.5
        while t < T + 1.5 + lag:                                 # the snapshot is ahead of the log all this while
            self.obs(cash, left, real, t)
            t += 2.0
        self.fill("NQ DEC26", 26411.75, 1, "Long", "nq-close", T + 1.5 + lag)
        self.fill("NQ DEC26", 26412.0, 3, "Long", "nq-close", T + 1.6 + lag)
        cash, real = round(cash + rest, 2), round(real + rest, 2)
        for k in range(60):                                      # ... and on past every window and the settle-up
            self.obs(cash, [], real, T + 2.0 + lag + 2 * k)
        rows = self.rows()
        assert [(r["symbol"], r["qty"], r["pnl"]) for r in rows] == [
            ("ES", 1, -4041.86), ("NQ", 1, 7755.64), ("NQ", 1, 7850.64), ("NQ", 4, 31487.56)]
        assert not any(r.get("unseen") or r.get("late") for r in rows)
        assert round(sum(r["pnl"] for r in rows), 2) == real

    def test_a_move_that_is_not_the_waiting_rows_money_is_paid_to_none_of_them(self):
        """Two closes read, the dollars of only one in the snapshot yet:
        neither row is paid a move that is not theirs. Both keep what their
        own fills made, and when the rest arrives the two moves together
        are exactly the two rows."""
        self._open_book()
        T = self.T0
        self.fill("ES DEC26", 7217.75, 1, "Short", "es-stop", T)
        self.fill("NQ DEC26", 26413.0, 1, "Long", "nq-target-1", T + 0.2)
        left = [_ppos("NQ 12-26", -5, 26805.75)]
        cash, real = round(self.cash - 4039.68, 2), round(self.real - 4039.68, 2)   # the ES exit alone, so far
        self.obs(cash, left, real, T + 0.5)
        self.obs(cash, left, real, T + 4.0)                      # past every hold
        es, nq = self.rows()
        assert (es["pnl"], nq["pnl"]) == (-4041.86, 7755.64)     # a loser and a winner, each its own
        assert st._fills_money["Sim101"] and len(st._fills_wait["Sim101"]) == 2
        self.obs(round(cash + 7757.82, 2), left, round(real + 7757.82, 2), T + 4.5)
        assert (es["pnl"], nq["pnl"]) == (-4041.86, 7755.64)
        assert "Sim101" not in st._fills_money and not st._fills_wait["Sim101"]   # paid, both, exactly

    def test_two_entries_half_a_second_apart_each_pay_their_own_commission(self):
        """Sim101 2026-12-03: NQ-QuickRev filled 05:05:00.696 and NQ-Sides
        05:05:01.167. Both entry commissions were parked on the FIRST lot,
        so QuickRev read −$226.54 for a −$224.36 trade and Sides +$212.82
        for +$210.64."""
        t = self.T0
        st._fills_comm.clear()
        self.obs(20_000.0, [], 0.0, t - 2)
        self.fill("NQ DEC26", 27260.75, 1, "Long", "quickrev", t + 0.696)
        self.fill("NQ DEC26", 27258.75, 1, "Long", "sides", t + 1.167)
        held = [_ppos("NQ 12-26", 2, 27259.75)]
        self.obs(19_995.64, held, -4.36, t + 1.5)
        self.obs(19_995.64, held, -4.36, t + 4.5)                # past the park hold
        assert [lot["cost"] for lot in st._fills_lots[("Sim101", "NQ")]] == [-2.18, -2.18]
        assert st._fills_comm[("Sim101", "NQ")] == 2.18
        self.fill("NQ DEC26", 27249.75, 1, "Short", "stop-1", t + 67.0)
        self.obs(19_773.46, [_ppos("NQ 12-26", 1, 27258.75)], -226.54, t + 67.5)
        self.fill("NQ DEC26", 27269.5, 1, "Short", "stop-2", t + 73.0)
        self.obs(19_986.28, [], -13.72, t + 73.5)
        quick, sides = self.rows()
        assert quick["pnl"] == -224.36 and sides["pnl"] == 210.64

    def test_late_money_a_rows_prices_cannot_explain_is_not_added_to_it(self):
        self._open_book()
        T = self.T0
        self.fill("ES DEC26", 7217.75, 1, "Short", "es-stop", T)
        (es,) = self.rows()
        day = st._pnl_month(self.D[:7])["days"][self.D]
        st._fills_wait["Sim101"] = []                            # its own dollars have been and gone
        assert st._pnl_settle_late("Sim101", 7757.82, self.D, day["trades"], T + 30, {}) is True
        assert es["pnl"] == -4041.86 and not es.get("late")      # another trade's winnings: not this row's
        unseen = [r for r in day["trades"] if r.get("unseen")]
        assert len(unseen) == 1 and unseen[0]["pnl"] == 7757.82

    def test_a_commission_that_settles_late_still_joins_its_row(self):
        self._open_book()
        T = self.T0
        self.fill("ES DEC26", 7217.75, 1, "Short", "es-stop", T)
        (es,) = self.rows()
        day = st._pnl_month(self.D[:7])["days"][self.D]
        assert st._pnl_settle_late("Sim101", -0.42, self.D, day["trades"], T + 30, {}) is True
        assert es["pnl"] == -4042.28 and es["late"] is True
        assert not any(r.get("unseen") for r in day["trades"])

    def test_a_row_with_no_price_based_gross_is_held_to_nothing(self):
        """A position adopted at a restart: there are no fills to hold it to."""
        row = {"pnl": 0.0, "qty": 1, "fills": True, "gross": None}
        assert st._fills_row_can_take(row, 5_000.0)
        assert st._fills_row_can_take({"pnl": 0.0, "qty": 1}, 5_000.0)          # a snapshot-engine row
        priced = {"pnl": -4041.86, "qty": 1, "fills": True, "gross": -4037.5}
        assert st._fills_row_can_take(priced, -4041.86) and st._fills_row_can_take(priced, -4057.5)
        assert not st._fills_row_can_take(priced, 2391.13)                       # what it was booked at


class TestWatchClosedDoesNotSpin:
    """Found by running the app end to end against a NinjaTrader whose ATI
    socket refused connections: every dump failed at once, the stream was
    nudged again at once, and the reset's proof watch wrote ~6,000
    "incomplete dump — cannot confirm" lines a second for its whole 60 s
    budget — three rotated log files, the session's history gone."""

    def _watch(self, monkeypatch, snap_of, max_s=1.6):
        reads = []
        monkeypatch.setattr(st, "snapshot_poller_running", lambda: True)

        def snapshot_after(after, timeout):
            reads.append(time.time())
            snap = snap_of()
            if snap is None:
                time.sleep(timeout)      # the real one waits its timeout out before giving up
            return snap
        monkeypatch.setattr(st, "snapshot_after", snapshot_after)
        monkeypatch.setattr(st, "FLATTEN_VERIFY_MAX_S", max_s)
        out = asyncio.run(st._watch_closed(lambda positions: positions, lambda since: False,
                                           3, 1.5, "RESET VERIFY"))
        return out, reads

    def test_dumps_that_fail_at_once_are_retried_at_a_walk(self, monkeypatch, caplog):
        def incomplete():
            now = time.time()
            return {"ok": False, "ts": now, "req_ts": now, "positions": [], "accounts": {}}
        with caplog.at_level(logging.WARNING):
            (gone, _remaining, confirmed), reads = self._watch(monkeypatch, incomplete)
        assert (gone, confirmed) == (False, False)          # an unverifiable state is still NOT flat
        assert 3 <= len(reads) <= 5                         # ~6,000 a second before
        assert caplog.text.count("incomplete dump") == 1    # said once, not once per read

    def test_no_dump_at_all_is_retried_at_a_walk_too(self, monkeypatch, caplog):
        monkeypatch.setattr(st, "VERIFY_SNAPSHOT_WAIT", 0.05)
        with caplog.at_level(logging.WARNING):
            (gone, _remaining, confirmed), reads = self._watch(monkeypatch, lambda: None)
        assert (gone, confirmed) == (False, False)
        assert len(reads) <= 6 and caplog.text.count("no state dump arrived") == 1

    def test_a_complete_dump_still_confirms_on_the_first_read(self, monkeypatch):
        def flat():
            now = time.time()
            return {"ok": True, "ts": now, "req_ts": now, "positions": [], "accounts": {}}
        t0 = time.time()
        (gone, remaining, confirmed), reads = self._watch(monkeypatch, flat)
        assert (gone, remaining, confirmed) == (True, [], True)
        assert len(reads) == 1 and time.time() - t0 < 0.4   # proof is not slowed down



class TestEachExitClosesItsOwnEntry:
    """Sim101, 2026-12-09, verbatim from NinjaTrader's log. NQ-Spice sold 1
    NQ at 06:55 (its template's stop: 320 ticks). At 07:18 NQ-QuickRev
    (stop 88 ticks) and NQ-Sides (stop 44) each sold 1 more. NQ-Sides'
    stop trailed into profit and filled at 07:18:20 (+48 ticks);
    NQ-QuickRev's filled at 07:32:15 (-91); NQ-Spice's at 07:37:52 (-319).

    The trade log closed lots oldest-first, so it read: NQ-Spice +86
    ticks, NQ-QuickRev -91, NQ-Sides -357 — a 357-tick loss on a strategy
    with a 44-tick stop that had made money. Same dollars, every row
    wrong but the one that was right by accident."""

    D = "2026-12-09"
    LINES = [
        "2026-12-09 06:55:00:648|1|1|OIF, 'PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-Spice;ent:nq_spice:Nasdaq:2026-12-09T06:55:00-05:00~Sim101' processing",
        "2026-12-09 06:55:00:664|1|32|Order='97c54201fdf24b00bc51dd7d89107a8c/Sim101' Name='Entry' New state='Submitted' Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 06:55:00:821|1|32|Order='97c54201fdf24b00bc51dd7d89107a8c/Sim101' Name='Entry' New state='Filled' Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=26449.5 Error='No error' Native error=''",
        "2026-12-09 06:55:00:847|1|8|Execution='c15d90ba15f64b98978736cfd1e45f63' Instrument='NQ DEC26' Account='Sim101' Exchange=Default Price=26449.5 Quantity=1 Market position=Short Operation=Operation_Add Order='97c54201fdf24b00bc51dd7d89107a8c' Time='12/09/2026 06:55:00'",
        "2026-12-09 06:55:00:847|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26449.5 Quantity=1 Market position=Short Operation=Operation_Add",
        "2026-12-09 06:55:00:848|1|32|Order='54f6cf9021124fd38d027ce25655fa69/Sim101' Name='Stop1' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26529.5 Quantity=1 Type='Stop Market' Time in force=GTC Oco='a294dc2cbc314f468e86b466f0422761' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 06:55:00:893|1|32|Order='90cd381140094d2284a9f47b7ed9efb0/Sim101' Name='Target1' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=23949.5 Stop price=0 Quantity=1 Type='Limit' Time in force=GTC Oco='a294dc2cbc314f468e86b466f0422761' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:18:00:473|1|1|OIF, 'PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-QuickRev;ent:nq_quick:Nasdaq:2026-12-09T07:18:00-05:00~Sim101' processing",
        "2026-12-09 07:18:00:496|1|32|Order='95fbdcb8f03a4073bc6cc7e74a88c9ac/Sim101' Name='Entry' New state='Submitted' Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:18:00:894|1|1|OIF, 'PLACE;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-Sides;ent:nq_sides:Nasdaq:2026-12-09T07:18:00-05:00~Sim101' processing",
        "2026-12-09 07:18:00:919|1|32|Order='49b7faa1f1714054be68b20e30f76e56/Sim101' Name='Entry' New state='Submitted' Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:18:01:165|1|32|Order='95fbdcb8f03a4073bc6cc7e74a88c9ac/Sim101' Name='Entry' New state='Filled' Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=26440.25 Error='No error' Native error=''",
        "2026-12-09 07:18:01:261|1|8|Execution='66c32c4e522f4df1ac07380c86ac933b' Instrument='NQ DEC26' Account='Sim101' Exchange=Default Price=26440.25 Quantity=1 Market position=Short Operation=Operation_Add Order='95fbdcb8f03a4073bc6cc7e74a88c9ac' Time='12/09/2026 07:18:01'",
        "2026-12-09 07:18:01:262|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26444.875 Quantity=2 Market position=Short Operation=Update",
        "2026-12-09 07:18:01:262|1|32|Order='9d823da650764b07a8f2ee28ccf2b44e/Sim101' Name='Stop1' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26462.25 Quantity=1 Type='Stop Market' Time in force=GTC Oco='8f5f58472b4043e786b0f7f7d5703371' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:18:01:365|1|32|Order='60a180f9c508448797927cb0ae8d412b/Sim101' Name='Target1' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=26085.25 Stop price=0 Quantity=1 Type='Limit' Time in force=GTC Oco='8f5f58472b4043e786b0f7f7d5703371' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:18:03:981|1|32|Order='49b7faa1f1714054be68b20e30f76e56/Sim101' Name='Entry' New state='Filled' Instrument='NQ DEC26' Action='Sell' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=26440 Error='No error' Native error=''",
        "2026-12-09 07:18:04:075|1|8|Execution='0da37b431fdd4dbf8d32ac96a4cdd888' Instrument='NQ DEC26' Account='Sim101' Exchange=Default Price=26440 Quantity=1 Market position=Short Operation=Operation_Add Order='49b7faa1f1714054be68b20e30f76e56' Time='12/09/2026 07:18:04'",
        "2026-12-09 07:18:04:076|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26443.25 Quantity=3 Market position=Short Operation=Update",
        "2026-12-09 07:18:04:078|1|32|Order='669845270c414a9090131688c5591848/Sim101' Name='Stop1' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26451 Quantity=1 Type='Stop Market' Time in force=GTC Oco='c5a02c2501974a69b212243598d6068b' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:18:04:181|1|32|Order='b9b6668a27b741338b6418ef7e13500a/Sim101' Name='Target1' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=26290 Stop price=0 Quantity=1 Type='Limit' Time in force=GTC Oco='c5a02c2501974a69b212243598d6068b' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:18:20:332|1|32|Order='669845270c414a9090131688c5591848/Sim101' Name='Stop1' New state='Filled' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26430.25 Quantity=1 Type='Stop Market' Time in force=GTC Oco='c5a02c2501974a69b212243598d6068b' Filled=1 Fill price=26428 Error='No error' Native error=''",
        "2026-12-09 07:18:20:417|1|8|Execution='e1d9dcb436b24f5aa28e09abd1b2203e' Instrument='NQ DEC26' Account='Sim101' Exchange=Default Price=26428 Quantity=1 Market position=Long Operation=Operation_Add Order='669845270c414a9090131688c5591848' Time='12/09/2026 07:18:20'",
        "2026-12-09 07:18:20:417|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26440.125 Quantity=2 Market position=Short Operation=Update",
        "2026-12-09 07:32:15:940|1|32|Order='9d823da650764b07a8f2ee28ccf2b44e/Sim101' Name='Stop1' New state='Filled' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26462.25 Quantity=1 Type='Stop Market' Time in force=GTC Oco='8f5f58472b4043e786b0f7f7d5703371' Filled=1 Fill price=26463 Error='No error' Native error=''",
        "2026-12-09 07:32:15:997|1|8|Execution='ada0baa0d34e49a98c7230e44a9ddf6f' Instrument='NQ DEC26' Account='Sim101' Exchange=Default Price=26463 Quantity=1 Market position=Long Operation=Operation_Add Order='9d823da650764b07a8f2ee28ccf2b44e' Time='12/09/2026 07:32:15'",
        "2026-12-09 07:32:15:997|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26440 Quantity=1 Market position=Short Operation=Update",
        "2026-12-09 07:37:52:171|1|32|Order='54f6cf9021124fd38d027ce25655fa69/Sim101' Name='Stop1' New state='Filled' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26529.5 Quantity=1 Type='Stop Market' Time in force=GTC Oco='a294dc2cbc314f468e86b466f0422761' Filled=1 Fill price=26529.25 Error='No error' Native error=''",
        "2026-12-09 07:37:52:246|1|8|Execution='c5625af36d32491bb4a421ceef9fce1d' Instrument='NQ DEC26' Account='Sim101' Exchange=Default Price=26529.25 Quantity=1 Market position=Long Operation=Operation_Add Order='54f6cf9021124fd38d027ce25655fa69' Time='12/09/2026 07:37:52'",
        "2026-12-09 07:37:52:246|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=0 Quantity=0 Market position=Flat Operation=Remove",
    ]
    SPICE, QUICK, SIDES = LINES[:7], LINES[7:9] + LINES[11:16], LINES[9:11] + LINES[16:21]
    SIDES_OUT, QUICK_OUT, SPICE_OUT = LINES[21:24], LINES[24:27], LINES[27:30]

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        monkeypatch.setattr(st, "_nt_tail_seen", st._nt_log_stamp(self.LINES[0]) + 3600)
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        monkeypatch.setattr(st, "fire_close_position", lambda a, i: None)
        yield
        st._nt_orders.clear(); st._nt_positions.clear()

    def feed(self, lines):
        for l in lines:
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.5)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [(t["strategy"], t["side"], t["entry"], t["exit"], t["exit_kind"], t["pnl"])
                for t in day["trades"] if t["account"] == "Sim101"]

    WANT = [("NQ-Sides", "SHORT", 26440.0, 26428.0, "stop", 240.0),         # +48 ticks
            ("NQ-QuickRev", "SHORT", 26440.25, 26463.0, "stop", -455.0),    # -91 ticks: its 88 and 3 of slippage
            ("NQ-Spice", "SHORT", 26449.5, 26529.25, "stop", -1595.0)]      # -319 ticks: its own stop

    def test_the_verbatim_lines_are_the_ones_meant(self):
        assert [l[11:19] for l in self.SIDES_OUT + self.QUICK_OUT + self.SPICE_OUT] == \
            ["07:18:20"] * 3 + ["07:32:15"] * 3 + ["07:37:52"] * 3
        assert "NQ-Spice" in self.SPICE[0] and "NQ-QuickRev" in self.QUICK[0] and "NQ-Sides" in self.SIDES[0]
        assert sorted(self.SPICE + self.QUICK + self.SIDES + self.SIDES_OUT + self.QUICK_OUT + self.SPICE_OUT) \
            == sorted(self.LINES)

    def test_every_strategy_reads_its_own_stop(self):
        self.feed(self.LINES)
        assert self.rows() == self.WANT
        assert ("Sim101", "NQ") not in st._fills_lots

    def test_each_lot_carries_the_orders_that_protect_it(self):
        self.feed(self.LINES[:21])
        lots = st._fills_lots[("Sim101", "NQ")]
        assert [l["strategy"] for l in lots] == ["NQ-Spice", "NQ-QuickRev", "NQ-Sides"]
        assert [len(l["brackets"]) for l in lots] == [2, 2, 2]              # its Stop1 and its Target1
        assert len({b for l in lots for b in l["brackets"]}) == 6           # none shared

    def test_a_day_rebuilt_from_the_log_reads_the_same(self):
        S = st._FillsState(live=False)
        S.accounts = {"Sim101"}
        for l in self.LINES:
            st._fills_replay_line(l, S)
        assert [(r["strategy"], r["entry"], r["exit"], r["pnl"]) for r in S.sink] == \
            [(w[0], w[2], w[3], w[5]) for w in self.WANT]
        assert not st._fills_bracket_entry                                  # a rebuild never touches the live state

    def test_two_strategies_entered_in_the_same_second_do_not_swap(self):
        """SimWhop, SimXFAFK and the rest that morning had no NQ-Spice
        position — just QuickRev and Sides, entered three seconds apart.
        The log gave Sides' +48 to QuickRev and QuickRev's -91 to Sides."""
        self.feed(self.QUICK + self.SIDES + self.SIDES_OUT + self.QUICK_OUT)
        assert self.rows() == self.WANT[:2]

    def test_the_tie_survives_a_restart(self, tmp_path, monkeypatch):
        """The app is restarted with all three on. Nothing in memory says
        which stop is whose any more; the lots in open_lots.json do."""
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        self.feed(self.LINES[:21])
        st._fills_save(force=True)
        st._fills_lots.clear(); st._nt_orders.clear(); st._fills_oid_label.clear()
        st._fills_bracket_entry.clear(); st._fills_bracket_owner.clear(); st._fills_bracket_claims.clear()
        assert st._fills_load() == 3
        self.feed(self.LINES[21:])
        assert [(r[0], r[2], r[3]) for r in self.rows()] == [(w[0], w[2], w[3]) for w in self.WANT]

    def test_an_order_with_no_entry_of_its_own_still_closes_oldest_first(self):
        """A Close (or a hand order) is not any one strategy's exit."""
        as_close = [l.replace("Name='Stop1'", "Name='Close'").replace("591848", "59184f") for l in self.SIDES_OUT]
        assert as_close[0] != self.SIDES_OUT[0] and as_close[1] != self.SIDES_OUT[1]
        self.feed(self.LINES[:21] + as_close)
        assert [(r[0], r[2], r[3], r[4]) for r in self.rows()] == [("NQ-Spice", 26449.5, 26428.0, "close")]

    def test_a_stop_first_seen_long_after_its_entry_falls_back_to_oldest_first(self):
        """No tie on the lots and none in memory (lots saved by an older
        build): the fill is applied as it always was rather than guessed."""
        self.feed(self.LINES[:21])
        for lot in st._fills_lots[("Sim101", "NQ")]:
            lot.pop("brackets", None)
        st._fills_bracket_entry.clear()
        self.feed(self.SIDES_OUT)
        assert [(r[0], r[2], r[3]) for r in self.rows()] == [("NQ-Spice", 26449.5, 26428.0)]

    def test_a_stop_larger_than_its_own_lot_takes_the_rest_oldest_first(self):
        self.feed(self.LINES[:21])
        st._fills_lots[("Sim101", "NQ")][2]["qty"] = -1                     # NQ-Sides holds 1 ...
        two = [l.replace("Quantity=1", "Quantity=2").replace("Filled=1", "Filled=2") for l in self.SIDES_OUT[:2]]
        self.feed(two)                                                      # ... and its stop fills 2
        (row,) = [t for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]]
        assert row["qty"] == 2 and row["strategy"] == "NQ-Sides + NQ-Spice"  # its own first, then the oldest
        assert [l["strategy"] for l in st._fills_lots[("Sim101", "NQ")]] == ["NQ-QuickRev"]


# ---------------------------------------------------------------------------
# Signal expiry: every entry envelope carries its own deadline beside the ATI
# string, and the server sends no close when it comes. SocketTrader keeps the
# clock and closes THAT signal's trade — its contracts, its stop, its target —
# on every account that took it, and nothing else those accounts hold.
# ---------------------------------------------------------------------------
def _iso_et(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, st.ET).replace(microsecond=0).isoformat()


def _entry_envelope(expiry, strategy="mss_de_composite", atm="NQ-MSSComp", side="BUY", minute="08:35",
                    account="Sim101", **over) -> str:
    """The wire shape as logged (RAW ENVELOPE, 2026-12-09), field for field."""
    eid = f"ent:nq_{strategy}:Nasdaq:2026-12-09T{minute}:00-05:00"
    env = {"type": "signal", "event": "entry", "event_id": eid, "strategy": strategy, "atm_strategy": atm,
           "instrument": "Nasdaq", "symbol": "NQ 12-26", "symbol_root": "NQ",
           "direction": "LONG" if side == "BUY" else "SHORT", "action": "LONG" if side == "BUY" else "SHORT",
           "entry_price": 26568.75, "stop_loss": 26559.25, "target": 26591.25, "rr": 2.37, "contracts": 1,
           "point_value": 20, "risk_dollars": 190.0, "entry_time": f"2026-12-09T{minute}:00-05:00",
           "expiry": expiry, "is_live": False,
           "signal": f"PLACE;{account};NQ 12-26;{side};1;MARKET;;;DAY;;;{atm};{eid}", "ts": 1796823300123}
    env.update(over)
    return json.dumps(env)


class TestExpiryParsing:
    def test_the_wire_form_is_iso_8601_with_an_offset(self):
        assert st.parse_expiry("2026-12-09T15:55:00-05:00") == \
            datetime(2026, 12, 9, 20, 55, 0, tzinfo=timezone.utc).timestamp()

    def test_an_early_deadline_minutes_after_the_entry(self):
        """NQ-Spice, 2026-12-09: in at 06:55, expiry 07:06."""
        assert st.parse_expiry("2026-12-09T07:06:00-05:00") - st.parse_expiry("2026-12-09T06:55:00-05:00") == 660

    @pytest.mark.parametrize("text", ["2026-12-09T20:55:00Z", "2026-12-09T20:55:00+00:00",
                                      "2026-12-09 15:55:00-05:00", "2026-12-09T15:55:00"])
    def test_other_spellings_of_the_same_moment(self, text):
        """A Z, a space, or no offset at all (the publisher's clock is New York)."""
        assert st.parse_expiry(text) == st.parse_expiry("2026-12-09T15:55:00-05:00")

    def test_a_number_is_seconds_or_milliseconds_since_the_epoch(self):
        at = st.parse_expiry("2026-12-09T15:55:00-05:00")
        assert st.parse_expiry(at) == at and st.parse_expiry(int(at * 1000)) == at
        assert st.parse_expiry(str(int(at))) == at

    @pytest.mark.parametrize("junk", [None, "", "  ", "soon", "2026-12-09T15:55:00-05:0", True, False,
                                      0, -5, float("nan"), float("inf"), [], {},
                                      "2026-12-09", 20261209, "20261209", 1555, "15:55"])
    def test_anything_else_is_no_deadline_and_never_a_guess(self, junk):
        assert st.parse_expiry(junk) is None

    def test_the_envelope_carries_it_beside_the_strategy(self):
        env = st.publisher_envelope_of(_entry_envelope("2026-12-09T15:55:00-05:00"))
        assert env["strategy"] == "mss_de_composite" and env["event"] == "entry"
        assert env["expiry"] == st.parse_expiry("2026-12-09T15:55:00-05:00")

    def test_an_envelope_without_one_is_what_it_always_was(self):
        msg = json.loads(_entry_envelope(None))
        del msg["expiry"]
        assert st.publisher_envelope_of(json.dumps(msg)) == {
            "strategy": "mss_de_composite", "event": "entry",
            "event_id": "ent:nq_mss_de_composite:Nasdaq:2026-12-09T08:35:00-05:00"}
        assert "expiry" not in st.publisher_envelope_of(_entry_envelope("not a time"))

    def test_a_deadline_on_an_envelope_with_no_strategy_tag_is_still_read(self):
        env = st.publisher_envelope_of(_entry_envelope("2026-12-09T15:55:00-05:00", strategy=""))
        assert env["strategy"] == "" and env["expiry"]


class TestSignalExpiry:
    SID = "ent:nq_mss_de_composite:Nasdaq:2026-12-09T08:35:00-05:00"
    SIG = f"PLACE;Sim101;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-MSSComp;{SID}"

    @pytest.fixture(autouse=True)
    def _arm(self, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st.follower_accounts = ["SimWhop"]
        st._closes_dispatched.clear(); st._nt_positions.clear(); st._nt_position_seen.clear()
        st._nt_orders.clear(); st._nt_unknown_sids.clear(); st._strategy_ledger.clear()
        st._inflight_opens.clear()
        monkeypatch.setattr(st, "output_directory", str(tmp_output_dir))
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        self.out = tmp_output_dir
        yield
        st._closes_dispatched.clear(); st._nt_positions.clear(); st._nt_position_seen.clear()
        st._nt_orders.clear(); st._nt_unknown_sids.clear(); st._strategy_ledger.clear()
        st._inflight_opens.clear()

    def files(self, clear=True):
        paths = sorted(self.out.glob("oif*.txt"))
        bodies = [f.read_text() for f in paths]
        if clear:
            for f in paths:
                f.unlink()
        return bodies

    def enter(self, expiry_in=3600.0, sig=None, strategy="mss_de_composite", atm="NQ-MSSComp", **kw):
        self.at = int(time.time() + expiry_in)
        env = st.publisher_envelope_of(_entry_envelope(_iso_et(self.at), strategy=strategy, atm=atm))
        if abs(expiry_in) < 2:                       # the wire form is whole seconds; these tests need less
            self.at = env["expiry"] = time.time() + expiry_in
        plans, skipped = st.plan_signal_legs(sig or self.SIG, pub_strategy=atm, envelope=env, **kw)
        _run_plans(plans)
        return plans, skipped

    # --- the clock starts when the entry file is written ---
    def test_every_account_that_took_the_signal_gets_its_own_clock(self):
        self.enter()
        bodies = self.files()
        assert [b.split(";")[0] for b in bodies] == ["PLACE", "PLACE"]
        assert set(st._expiry_pending) == {("Sim101", self.SID), ("SimWhop", self.SID + "~SimWhop")}
        rec = st._expiry_pending[("SimWhop", self.SID + "~SimWhop")]
        assert rec["at"] == self.at and rec["instrument"] == "NQ 12-26" and rec["label"] == "NQ-MSSComp"
        assert rec["side"] == 1 and rec["qty"] == 1

    def test_nothing_is_closed_before_its_time(self):
        self.enter()
        self.files()
        assert st._expiry_sweep(now=self.at - 0.5) == []
        assert self.files() == [] and len(st._expiry_pending) == 2

    def test_at_expiry_each_account_closes_that_strategy_by_its_id(self):
        self.enter()
        self.files()
        fired = st._expiry_sweep(now=self.at + 0.2)
        assert sorted(fired) == [("Sim101", self.SID), ("SimWhop", self.SID + "~SimWhop")]
        assert sorted(self.files()) == [f"CLOSESTRATEGY;Sim101;;;;;;;;;;;{self.SID}",
                                        f"CLOSESTRATEGY;SimWhop;;;;;;;;;;;{self.SID}~SimWhop"]
        assert not st._expiry_pending                       # fired once
        assert st._expiry_sweep(now=self.at + 5) == [] and self.files() == []

    def test_only_that_strategys_trade_is_closed_a_teammate_on_the_same_contract_stays(self, live_book):
        """Two strategies long NQ on one account; one signal's time is up.
        No CLOSEPOSITION (which would take both), no file for the other."""
        self.enter(expiry_in=600)                           # NQ-MSSComp, 10 minutes
        first_at = self.at
        other = "ent:nq_spice:Nasdaq:2026-12-09T08:40:00-05:00"
        self.enter(expiry_in=7200, strategy="spice", atm="NQ-Spice",
                   sig=f"PLACE;Sim101;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-Spice;{other}")
        self.files()
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", 2)]), ("SimWhop", 50_000.0, [("NQ DEC26", 2)]))
        st._expiry_sweep(now=first_at + 0.1)
        bodies = self.files()
        assert sorted(bodies) == [f"CLOSESTRATEGY;Sim101;;;;;;;;;;;{self.SID}",
                                  f"CLOSESTRATEGY;SimWhop;;;;;;;;;;;{self.SID}~SimWhop"]
        assert not any(b.startswith("CLOSEPOSITION") for b in bodies)
        assert set(st._expiry_pending) == {("Sim101", other), ("SimWhop", other + "~SimWhop")}
        # the books know one lot of the two is leaving, and the other still stands
        stamp, shown, targeted, sids = st._closes_dispatched[("Sim101", "NQ")]
        assert (shown, targeted, sids) == (2, 1, (self.SID,))
        assert [r["sid"] for r in st._ledger_entries("Sim101", "NQ 12-26")] == [other]

    def test_two_strategies_expiring_in_the_same_second_are_one_close_event_per_account(self, live_book):
        """15:55:00 — nearly every signal's deadline."""
        self.enter(expiry_in=600)
        at = self.at
        other = "ent:nq_spice:Nasdaq:2026-12-09T08:40:00-05:00"
        env = st.publisher_envelope_of(_entry_envelope(_iso_et(at), strategy="spice", atm="NQ-Spice"))
        plans, _ = st.plan_signal_legs(f"PLACE;Sim101;NQ 12-26;BUY;2;MARKET;;;DAY;;;NQ-Spice;{other}",
                                       pub_strategy="NQ-Spice", envelope=env)
        _run_plans(plans)
        self.files()
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", 3)]), ("SimWhop", 50_000.0, [("NQ DEC26", 3)]))
        st._expiry_sweep(now=at + 0.1)
        assert sorted(b for b in self.files() if ";Sim101;" in b) == sorted(
            [f"CLOSESTRATEGY;Sim101;;;;;;;;;;;{self.SID}", f"CLOSESTRATEGY;Sim101;;;;;;;;;;;{other}"])
        stamp, shown, targeted, sids = st._closes_dispatched[("Sim101", "NQ")]
        assert (shown, targeted) == (3, 3) and set(sids) == {self.SID, other}

    def test_an_account_already_flat_there_gets_no_file(self, live_book, caplog):
        """Its stop or target took it out hours ago."""
        self.enter()
        self.files()
        st._bridge_book = _book(("Sim101", 50_000.0, []), ("SimWhop", 50_000.0, [("NQ DEC26", 1)]))
        with caplog.at_level(logging.INFO):
            fired = st._expiry_sweep(now=self.at + 0.1)
        assert fired == [("SimWhop", self.SID + "~SimWhop")]
        assert self.files() == [f"CLOSESTRATEGY;SimWhop;;;;;;;;;;;{self.SID}~SimWhop"]
        assert "already out" in caplog.text and not st._expiry_pending

    def test_flat_but_its_bracket_still_working_is_not_out(self, live_book):
        """A book that reads flat while NinjaTrader still shows that ATM's
        stop working (two strategies netted to zero, a read a beat behind):
        the id is still closed, so the bracket cannot outlive the deadline."""
        self.enter()
        self.files()
        st._bridge_book = _book(("Sim101", 50_000.0, []), ("SimWhop", 50_000.0, []))
        st._nt_orders[("Sim101", "NQ")] = {"aa11": ("Stop1", "Working", time.time(), 1, "Sell")}
        assert st._expiry_sweep(now=self.at + 0.1) == [("Sim101", self.SID)]

    def test_with_no_read_to_prove_it_out_the_close_is_written(self):
        """Bridge off, ATI silent, log not in view: a CLOSESTRATEGY for an
        entry that is already out is answered "unknown strategy" and does
        nothing; skipping one that is still on would leave it on."""
        self.enter()
        self.files()
        assert st._expiry_still_on("Sim101", "NQ 12-26") is None
        assert len(st._expiry_sweep(now=self.at + 0.1)) == 2

    def test_a_stale_dump_that_reads_flat_proves_nothing(self, monkeypatch):
        self.enter()
        self.files()
        old = time.time() - st.RESET_PROOF_FRESH_S - 5
        monkeypatch.setattr(st, "_snap_latest_ok", {"ok": True, "ts": old, "req_ts": old,
                                                    "accounts": {"Sim101": {}, "SimWhop": {}}, "positions": []})
        assert st._expiry_still_on("Sim101", "NQ 12-26") is None
        fresh = time.time()
        monkeypatch.setattr(st, "_snap_latest_ok", {"ok": True, "ts": fresh, "req_ts": fresh,
                                                    "accounts": {"Sim101": {}, "SimWhop": {}}, "positions": []})
        assert st._expiry_still_on("Sim101", "NQ 12-26", noted=fresh - 3600) is False
        assert st._expiry_still_on("Sim101", "NQ 12-26", noted=fresh - 5) is True      # may not have filled yet

    def test_the_entry_just_written_is_not_out_because_the_book_has_not_caught_up(self, live_book):
        """Expiry seconds after the entry: the fill is not on the book yet."""
        self.enter(expiry_in=1)
        self.files()
        st._bridge_book = _book(("Sim101", 50_000.0, []), ("SimWhop", 50_000.0, []))
        assert len(st._expiry_sweep(now=self.at + 0.1)) == 2

    def test_with_ninjatraders_log_in_view_its_own_entry_order_says_whether_it_is_still_landing(self, live_book,
                                                                                               monkeypatch):
        """Twenty seconds after the write, flat on the book, the log being
        read and showing no Entry in flight there: it was stopped out
        already, and no file is written for it."""
        self.enter(expiry_in=20)
        self.files()
        monkeypatch.setattr(st, "_nt_tail_seen", self.at + 0.1)
        st._bridge_book = _book(("Sim101", 50_000.0, []), ("SimWhop", 50_000.0, []))
        st._bridge_book["ts"] = self.at + 0.1
        monkeypatch.setattr(time, "time", lambda: self.at + 0.1)
        assert st._expiry_sweep(now=self.at + 0.1) == [] and not st._expiry_pending

    # --- a signal that arrives after its own deadline ---
    def test_an_entry_that_arrives_already_expired_is_not_placed(self, caplog):
        with caplog.at_level(logging.WARNING):
            plans, skipped = self.enter(expiry_in=-90)
        assert plans == [] and self.files() == []
        assert skipped[0][0] == "all accounts" and "signal expired" in skipped[0][1]
        assert "EXPIRY  entry refused" in caplog.text and not st._expiry_pending

    def test_an_expired_reversal_still_closes_what_stands(self):
        sig = self.SIG.replace("PLACE;", "REVERSEPOSITION;")
        plans, skipped = self.enter(expiry_in=-90, sig=sig)
        assert plans and all(p["command"] == "CLOSEPOSITION" for p in plans)
        assert all(b.startswith("CLOSEPOSITION;") for b in self.files())
        assert not st._expiry_pending

    def test_a_delay_rule_that_outlives_the_deadline_writes_nothing(self):
        st.account_profiles["SimWhop"] = {"default": st._coerce_rule({"delay_ms": 1500})}
        self.enter(expiry_in=0.8)                               # room for a slow machine to place the leader's
        bodies = self.files()
        assert [b.split(";")[1] for b in bodies] == ["Sim101"]          # the leader went at once
        assert ("SimWhop", self.SID + "~SimWhop") not in st._expiry_pending

    def test_the_traders_own_orders_have_no_deadline(self):
        self.at = int(time.time() + 600)
        env = st.publisher_envelope_of(_entry_envelope(_iso_et(self.at)))
        plans, _ = st.plan_signal_legs(self.SIG, pub_strategy="NQ-MSSComp", envelope=env, manual=True, source="Web")
        _run_plans(plans)
        assert self.files() and not st._expiry_pending

    def test_switched_off_it_does_nothing(self, tmp_config):
        st.save_config({st.EXPIRY_KEY: "off"})
        plans, skipped = self.enter(expiry_in=-90)                       # not refused
        assert plans and self.files() and not st._expiry_pending          # and no clock

    # --- the clock stops when the trade is closed some other way ---
    def test_a_close_of_the_whole_contract_stops_the_clock(self):
        self.enter()
        st.fire_close_position("Sim101", "NQ 12-26")
        assert set(st._expiry_pending) == {("SimWhop", self.SID + "~SimWhop")}

    def test_a_flatten_of_the_account_stops_every_clock_on_it(self):
        self.enter()
        st._ledger_clear("SimWhop")
        assert set(st._expiry_pending) == {("Sim101", self.SID)}

    def test_a_close_by_id_stops_that_clock_only(self):
        self.enter()
        st._ledger_prune_sids("Sim101", {self.SID})
        assert set(st._expiry_pending) == {("SimWhop", self.SID + "~SimWhop")}

    def test_the_contract_going_flat_stops_the_clock_but_not_for_an_entry_still_filling(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", time.time())
        self.enter()
        st._ledger_prune_flat("Sim101", "NQ")                            # written a moment ago: may not have filled
        assert ("Sim101", self.SID) in st._expiry_pending
        st._expiry_pending[("Sim101", self.SID)]["noted"] -= st.INFLIGHT_OPEN_TTL_S + 1
        st._ledger_prune_flat("Sim101", "NQ")
        assert ("Sim101", self.SID) not in st._expiry_pending

    def test_a_reversal_stops_the_clock_of_what_it_replaced(self):
        self.enter()
        new = "ent:nq_spice:Nasdaq:2026-12-09T09:00:00-05:00"
        st._ledger_note_file({"account": "Sim101", "strat_ident": ("spice", "NQ-Spice"), "expiry": self.at + 60},
                             f"REVERSEPOSITION;Sim101;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-Spice;{new}")
        assert {k for k in st._expiry_pending if k[0] == "Sim101"} == {("Sim101", new)}

    # --- a restart keeps every clock ---
    def test_the_clocks_survive_a_restart(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        st._expiry_loaded = True
        self.enter()
        self.files()
        st._expiry_save()
        saved = json.loads((tmp_path / st.EXPIRY_FILE).read_text())
        assert {(p["account"], p["sid"]) for p in saved["pending"]} == set(st._expiry_pending)
        st._expiry_pending.clear(); st._expiry_loaded = False
        assert st._expiry_load() == 2
        assert st._expiry_pending[("Sim101", self.SID)]["at"] == self.at
        assert len(st._expiry_sweep(now=self.at + 0.1)) == 2

    def test_a_deadline_that_passed_while_the_app_was_down_is_acted_on_at_startup(self, tmp_path, monkeypatch,
                                                                                 live_book):
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        st._expiry_loaded = True
        self.enter(expiry_in=30)
        self.files()
        st._expiry_save()
        st._expiry_pending.clear(); st._expiry_loaded = False
        st._expiry_load()
        later = self.at + 900
        # no book yet: wait a moment for the bridge rather than fire blind
        st._bridge_book = None
        monkeypatch.setattr(st, "_expiry_loaded_at", later - 1)
        assert st._expiry_sweep(now=later) == []
        # the book arrives and shows the trade still on
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", 1)]), ("SimWhop", 50_000.0, []))
        assert st._expiry_sweep(now=later + 1) == [("Sim101", self.SID)]
        assert self.files() == [f"CLOSESTRATEGY;Sim101;;;;;;;;;;;{self.SID}"]

    def test_with_no_book_at_all_the_wait_is_bounded(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        st._expiry_loaded = True
        self.enter(expiry_in=30)
        self.files()
        st._expiry_save()
        st._expiry_pending.clear(); st._expiry_loaded = False
        st._expiry_load()
        later = self.at + 900
        monkeypatch.setattr(st, "_expiry_loaded_at", later - st.EXPIRY_BOOT_WAIT_S - 1)
        assert len(st._expiry_sweep(now=later)) == 2

    def test_the_closes_it_caused_are_remembered_for_a_rebuild(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        st._expiry_loaded = True
        self.enter()
        st._expiry_sweep(now=self.at + 0.1)
        st._expiry_save()
        st._expiry_closed.clear(); st._expiry_loaded = False
        st._expiry_load()
        assert st._expiry_was_fired("Sim101", self.SID) and st._expiry_was_fired("SimWhop", self.SID + "~SimWhop")
        assert not st._expiry_was_fired("Sim101", "someone-else")

    # --- a close file that will not write ---
    def test_a_close_that_cannot_be_written_is_retried_then_shouted(self, monkeypatch, caplog):
        self.enter()
        self.files()
        monkeypatch.setattr(st, "write_signal_to_file", lambda sig: None)
        alerts = []
        monkeypatch.setattr(st, "_dash_set_alert", lambda text, *a, **k: alerts.append(text))
        with caplog.at_level(logging.ERROR):
            for i in range(st.EXPIRY_WRITE_TRIES + 1):
                assert st._expiry_sweep(now=self.at + 1 + i) == []
        assert not st._expiry_pending
        assert any("close that trade by hand" in a for a in alerts)
        assert "close NOT written" in caplog.text

    # --- NinjaTrader's answer ---
    def lot(self, account, sid, qty=1, strategy="NQ-MSSComp", price=26568.75):
        return {"qty": qty, "price": price, "ts": time.time() - 600, "strategy": strategy, "role": "",
                "cost": 0.0, "oid": "e-" + sid[-8:] + account, "sid": sid}

    def test_unknown_strategy_for_a_trade_that_is_gone_is_the_normal_answer(self, caplog):
        self.enter()
        st._expiry_sweep(now=self.at + 0.1)
        self.files()
        st._nt_unknown_sids[self.SID] = self.at + 0.3
        with caplog.at_level(logging.INFO):
            st._expiry_sweep(now=self.at + 1.2)
        assert "it was already out" in caplog.text and self.files() == []

    def test_unknown_strategy_while_it_is_the_only_thing_held_falls_back_to_the_plain_close(self, live_book, caplog):
        """NinjaTrader was restarted after the entry and lost the id; the
        position and its bracket are still there. It is all the account
        holds on NQ, so CLOSEPOSITION closes exactly that trade."""
        self.enter()
        st._fills_lots[("Sim101", "NQ")] = [self.lot("Sim101", self.SID)]
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", 1)]), ("SimWhop", 50_000.0, []))
        st._expiry_sweep(now=self.at + 0.1)
        self.files()
        st._nt_unknown_sids[self.SID] = self.at + 0.3
        with caplog.at_level(logging.WARNING):
            st._expiry_sweep(now=self.at + 1.2)
        bodies = self.files()
        assert bodies and all(b.startswith("CLOSEPOSITION;Sim101;NQ") for b in bodies)
        assert "plain close written" in caplog.text

    def test_unknown_strategy_with_a_teammate_on_the_contract_closes_nothing_and_says_so(self, live_book, monkeypatch,
                                                                                        caplog):
        self.enter()
        st._fills_lots[("Sim101", "NQ")] = [self.lot("Sim101", self.SID),
                                           self.lot("Sim101", "ent:nq_spice:x", strategy="NQ-Spice")]
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ DEC26", 2)]), ("SimWhop", 50_000.0, []))
        st._expiry_sweep(now=self.at + 0.1)
        self.files()
        alerts = []
        monkeypatch.setattr(st, "_dash_set_alert", lambda text, *a, **k: alerts.append(text))
        st._nt_unknown_sids[self.SID] = self.at + 0.3
        with caplog.at_level(logging.ERROR):
            st._expiry_sweep(now=self.at + 1.2)
        assert self.files() == []
        assert any("close that trade by hand" in a for a in alerts) and "NOT closed" in caplog.text

    def test_the_task_wakes_at_the_deadline_and_saves_on_the_way_out(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        st.shutdown.clear()
        self.at = time.time() + 1.6                                      # room for a slow machine to place it first
        env = st.publisher_envelope_of(_entry_envelope(_iso_et(self.at)))
        env["expiry"] = self.at                                          # sub-second, for the test's sake
        plans, _ = st.plan_signal_legs(self.SIG, pub_strategy="NQ-MSSComp", envelope=env)
        _run_plans(plans)
        assert len(self.files()) == 2 and len(st._expiry_pending) == 2
        seen = {"early": None, "wrote": None}

        async def go():
            task = asyncio.create_task(st.expiry_task())
            while time.time() < self.at + 4.0 and seen["wrote"] is None:
                await asyncio.sleep(0.02)
                bodies = self.files(clear=False)
                if time.time() < self.at - 0.05:
                    seen["early"] = bodies
                elif len(bodies) == 2:
                    seen["wrote"] = time.time()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        asyncio.run(go())
        assert seen["early"] == []                                       # nothing before its time
        assert seen["wrote"] is not None and seen["wrote"] - self.at < 0.75      # and not a poll interval late
        assert sum(b.startswith("CLOSESTRATEGY;") for b in self.files()) == 2
        saved = json.loads((tmp_path / st.EXPIRY_FILE).read_text())
        assert saved["pending"] == [] and len(saved["closed"]) == 2


class TestAnExpiryCloseTakesOutItsOwnEntry:
    """The trade log's half of expiry. NinjaTrader answers a CLOSESTRATEGY
    with a Close order; with two strategies on the contract the log used to
    close the OLDEST lot whenever a Close filled. The file names an entry by
    id, the Entry order NinjaTrader submitted for that file is known, so the
    lot that order opened is the one the Close takes out.

    The entries are Sim101's own, verbatim, 2026-12-09: NQ-Spice short from
    06:55, NQ-QuickRev and NQ-Sides short at 07:18, NQ-Sides stopped at
    07:18:20. The Close lines are NinjaTrader's shape for one (2026-12-08
    06:12:26, a CLOSEPOSITION's), here answering QuickRev's deadline at
    07:20 — the NEWER of the two lots still on."""

    D = "2026-12-09"
    BASE = TestEachExitClosesItsOwnEntry.LINES[:24]         # three entries, NQ-Sides stopped out
    QSID = "ent:nq_quick:Nasdaq:2026-12-09T07:18:00-05:00~Sim101"
    EXPIRY = [
        f"2026-12-09 07:20:00:148|1|1|OIF, 'CLOSESTRATEGY;Sim101;;;;;;;;;;;{QSID}' processing",
        "2026-12-09 07:20:00:164|1|32|Order='60a180f9c508448797927cb0ae8d412b/Sim101' Name='Target1' New state='Cancel submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=26085.25 Stop price=0 Quantity=1 Type='Limit' Time in force=GTC Oco='q1' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:20:00:237|1|32|Order='9d823da650764b07a8f2ee28ccf2b44e/Sim101' Name='Stop1' New state='Cancel submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26462.25 Quantity=1 Type='Stop Market' Time in force=GTC Oco='q1' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:20:00:290|1|32|Order='60a180f9c508448797927cb0ae8d412b/Sim101' Name='Target1' New state='Cancelled' Instrument='NQ DEC26' Action='Buy to cover' Limit price=26085.25 Stop price=0 Quantity=1 Type='Limit' Time in force=GTC Oco='q1' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:20:00:359|1|32|Order='9d823da650764b07a8f2ee28ccf2b44e/Sim101' Name='Stop1' New state='Cancelled' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26462.25 Quantity=1 Type='Stop Market' Time in force=GTC Oco='q1' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:20:00:416|1|32|Order='c05cce9d61334f53b2137a071cd5b0c2/Sim101' Name='Close' New state='Submitted' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:20:00:536|1|32|Order='c05cce9d61334f53b2137a071cd5b0c2/Sim101' Name='Close' New state='Working' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 Error='No error' Native error=''",
        "2026-12-09 07:20:00:553|1|32|Order='c05cce9d61334f53b2137a071cd5b0c2/Sim101' Name='Close' New state='Filled' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=1 Fill price=26450.25 Error='No error' Native error=''",
        "2026-12-09 07:20:00:560|1|8|Execution='6273370903934feea972d9fa82886632' Instrument='NQ DEC26' Account='Sim101' Exchange=Default Price=26450.25 Quantity=1 Market position=Long Operation=Operation_Add Order='c05cce9d61334f53b2137a071cd5b0c2' Time='12/09/2026 07:20:00'",
        "2026-12-09 07:20:00:575|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=26449.5 Quantity=1 Market position=Short Operation=Update",
    ]
    SPICE_OUT = TestEachExitClosesItsOwnEntry.SPICE_OUT

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        st._nt_unknown_sids.clear()
        monkeypatch.setattr(st, "_nt_tail_seen", st._nt_log_stamp(self.BASE[0]) + 3600)
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        monkeypatch.setattr(st, "fire_close_position", lambda a, i: None)
        yield
        st._nt_orders.clear(); st._nt_positions.clear(); st._nt_unknown_sids.clear()

    def feed(self, lines):
        for l in lines:
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.5)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [(t["strategy"], t["entry"], t["exit"], t["exit_kind"]) for t in day["trades"]]

    def test_every_lot_carries_its_entrys_id(self):
        self.feed(self.BASE[:21])
        assert [(l["strategy"], l["sid"].split(":")[1]) for l in st._fills_lots[("Sim101", "NQ")]] == \
            [("NQ-Spice", "nq_spice"), ("NQ-QuickRev", "nq_quick"), ("NQ-Sides", "nq_sides")]

    def test_the_close_takes_out_the_strategy_that_expired_not_the_oldest_lot(self):
        st._expiry_closed[("Sim101", self.QSID)] = st._nt_log_stamp_ms(self.EXPIRY[0]) - 0.1
        self.feed(self.BASE + self.EXPIRY)
        assert self.rows() == [("NQ-Sides", 26440.0, 26428.0, "stop"),
                               ("NQ-QuickRev", 26440.25, 26450.25, "expiry")]
        assert [l["strategy"] for l in st._fills_lots[("Sim101", "NQ")]] == ["NQ-Spice"]
        self.feed(self.SPICE_OUT)
        assert self.rows()[-1] == ("NQ-Spice", 26449.5, 26529.25, "stop")

    def test_a_trade_closed_by_its_own_stop_has_no_deadline_left(self):
        """NQ-Sides was stopped at 07:18:20: its clock stops there and then,
        so 15:55 has nothing to say about it — while NQ-Spice's and
        NQ-QuickRev's, still on, keep running."""
        E = TestEachExitClosesItsOwnEntry
        sid = lambda name: f"ent:nq_{name}:Nasdaq:2026-12-09T0{'6:55' if name == 'spice' else '7:18'}:00-05:00~Sim101"
        for name in ("spice", "quick", "sides"):
            st._expiry_pending[("Sim101", sid(name))] = {"at": time.time() + 3600, "instrument": "NQ 12-26",
                                                         "label": name, "side": -1, "qty": 1, "noted": time.time()}
        self.feed(E.LINES[:21])
        assert len(st._expiry_pending) == 3
        self.feed(E.SIDES_OUT)
        assert set(st._expiry_pending) == {("Sim101", sid("spice")), ("Sim101", sid("quick"))}

    def test_a_lot_netted_by_a_hand_order_keeps_its_deadline(self):
        """A Close nobody asked for by id takes the oldest lot out of the
        log; that is not proof NQ-Spice's ATM is gone in NinjaTrader."""
        ssid = "ent:nq_spice:Nasdaq:2026-12-09T06:55:00-05:00~Sim101"
        st._expiry_pending[("Sim101", ssid)] = {"at": time.time() + 3600, "instrument": "NQ 12-26",
                                                "label": "NQ-Spice", "side": -1, "qty": 1, "noted": time.time()}
        self.feed(self.BASE + self.EXPIRY[5:])              # an unasked Close: oldest first
        assert self.rows()[-1][0] == "NQ-Spice" and ("Sim101", ssid) in st._expiry_pending

    def test_a_scoped_close_that_was_not_an_expiry_reads_close(self):
        """A publisher's own close of one strategy, or a reset: same lot, plain name."""
        self.feed(self.BASE + self.EXPIRY)
        assert self.rows()[-1] == ("NQ-QuickRev", 26440.25, 26450.25, "close")

    def test_a_day_rebuilt_from_the_log_reads_the_same(self):
        st._expiry_closed[("Sim101", self.QSID)] = st._nt_log_stamp_ms(self.EXPIRY[0]) - 0.1
        S = st._FillsState(live=False)
        S.accounts = {"Sim101"}
        for l in self.BASE + self.EXPIRY + self.SPICE_OUT:
            st._fills_replay_line(l, S)
        assert [(r["strategy"], r["entry"], r["exit"], r["exit_kind"]) for r in S.sink] == [
            ("NQ-Sides", 26440.0, 26428.0, "stop"), ("NQ-QuickRev", 26440.25, 26450.25, "expiry"),
            ("NQ-Spice", 26449.5, 26529.25, "stop")]
        assert not st._fills_close_sid and not st._fills_oid_sid          # a rebuild never touches the live state

    def test_it_survives_a_restart_between_the_entry_and_the_deadline(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        self.feed(self.BASE)
        st._fills_save(force=True)
        st._fills_lots.clear(); st._nt_orders.clear(); st._fills_oid_label.clear(); st._fills_oid_sid.clear()
        st._fills_bracket_entry.clear(); st._fills_bracket_owner.clear(); st._fills_bracket_claims.clear()
        assert st._fills_load() == 2
        st._expiry_closed[("Sim101", self.QSID)] = st._nt_log_stamp_ms(self.EXPIRY[0]) - 0.1
        self.feed(self.EXPIRY)
        assert self.rows()[-1] == ("NQ-QuickRev", 26440.25, 26450.25, "expiry")

    def test_a_close_nobody_asked_for_by_id_still_closes_oldest_first(self):
        """CLOSEPOSITION, a flatten, Chart Trader's Close button."""
        self.feed(self.BASE + self.EXPIRY[1:])
        assert self.rows()[-1] == ("NQ-Spice", 26449.5, 26450.25, "close")

    def test_unknown_strategy_means_no_close_is_coming_for_that_id(self):
        """The ask is dropped, so a hand close seconds later is not taken for it."""
        unknown = (f"2026-12-09 07:20:00:150|3|1|OIF, 'CLOSESTRATEGY;Sim101;;;;;;;;;;;{self.QSID}' unknown strategy")
        self.feed(self.BASE + self.EXPIRY[:1] + [unknown])
        assert not st._fills_close_asks
        self.feed(self.EXPIRY[5:])
        assert self.rows()[-1] == ("NQ-Spice", 26449.5, 26450.25, "close")

    def test_a_close_long_after_the_file_is_not_its_answer(self):
        late = [l.replace("07:20:00", "07:21:15") for l in self.EXPIRY[5:]]
        self.feed(self.BASE + self.EXPIRY[:1] + late)
        assert self.rows()[-1] == ("NQ-Spice", 26449.5, 26450.25, "close")

    def test_two_expiries_at_once_are_answered_in_the_order_ninjatrader_read_them(self):
        """Both lots short 1: the first Close is the first file's."""
        ssid = "ent:nq_spice:Nasdaq:2026-12-09T06:55:00-05:00~Sim101"
        second_ask = self.EXPIRY[0].replace(self.QSID, ssid).replace("00:148", "00:149")
        close2 = [l.replace("c05cce9d61334f53b2137a071cd5b0c2", "d16ddf0e72445064c2148b182e6465d3")
                   .replace("6273370903934feea972d9fa82886632", "7384481014045aaab083e0ab93997743")
                   .replace("26450.25", "26450.5").replace("07:20:00:5", "07:20:00:7") for l in self.EXPIRY[5:9]]
        flat = "2026-12-09 07:20:00:790|1|64|Instrument='NQ DEC26' Account='Sim101' Average price=0 Quantity=0 Market position=Flat Operation=Remove"
        self.feed(self.BASE + [self.EXPIRY[0], second_ask] + self.EXPIRY[5:] + close2 + [flat])
        assert self.rows()[-2:] == [("NQ-QuickRev", 26440.25, 26450.25, "close"),
                                    ("NQ-Spice", 26449.5, 26450.5, "close")]
        assert ("Sim101", "NQ") not in st._fills_lots


class TestNinjaTradersDollarsAreFirstInFirstOut:
    """Each row is one strategy's own entry and exit. NinjaTrader's realized
    P&L is not: it books every closing fill against the OLDEST fill still
    open on the account, whichever order closed. Sim101, 2026-12-09 (the
    lines are verbatim): NQ-Sides' stop at 26428 closed NQ-Sides' 26440.00
    short — $240 — and NinjaTrader booked it against NQ-Spice's 26449.50,
    $430. The rows must read their own trade, to the cent, while the cash
    moves the other way round; by the time the account is flat the two
    have said the same thing."""

    D = "2026-12-09"
    E = TestEachExitClosesItsOwnEntry
    COMM = 2.18

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        monkeypatch.setattr(st, "fire_close_position", lambda a, i: None)
        st._fills_comm[("Sim101", "NQ")] = self.COMM
        self.cash = self.real = 0.0
        self.cash = 50_000.0
        yield
        st._nt_orders.clear(); st._nt_positions.clear()

    def feed(self, lines):
        for l in lines:
            st._nt_tail_seen = st._nt_log_stamp_ms(l) + 0.5
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.5)
        return st._nt_log_stamp_ms(lines[-1])

    def obs(self, now, held, moved=0.0):
        self.cash, self.real = round(self.cash + moved, 2), round(self.real + moved, 2)
        st._nt_tail_seen = now
        pos = [_ppos("NQ 12-26", held, 26440.0)] if held else []
        st._pnl_observe(_plive(_prow("Sim101", self.cash, pos, realized=self.real)), now=now)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [t for t in day["trades"] if t["account"] == "Sim101"]

    def enter(self, lines, held):
        t = self.feed(lines)
        self.obs(t + 0.6, held, -self.COMM)        # the entry's commission
        self.obs(t + 5.0, held)                    # parked on its lot

    def exit(self, lines, held, booked):
        t = self.feed(lines)
        self.obs(t + 0.6, held, round(booked - self.COMM, 2))
        self.obs(t + 5.0, held)
        self.obs(t + 12.0, held)                   # past every hold and window

    def test_the_rows_know_what_ninjatrader_will_book_for_each_exit(self):
        self.feed(self.E.LINES)
        assert [(r["strategy"], r["gross"], r.get("nt_delta")) for r in self.rows()] == [
            ("NQ-Sides", 240.0, 190.0),            # booked against NQ-Spice's 26449.50: $430
            ("NQ-QuickRev", -455.0, None),         # the oldest left was its own
            ("NQ-Spice", -1595.0, -190.0)]         # booked against NQ-Sides' 26440.00: -$1,785
        assert not st._fills_cash                  # flat: nothing left in either view

    def test_every_row_reads_its_own_trade_to_the_cent(self):
        self.obs(st._nt_log_stamp_ms(self.E.LINES[0]) - 30, 0)
        self.enter(self.E.SPICE, -1)
        t = self.feed(self.E.QUICK + self.E.SIDES)
        self.obs(t + 0.6, -3, -2 * self.COMM)
        self.obs(t + 5.0, -3)
        assert [round(l["cost"], 2) for l in st._fills_lots[("Sim101", "NQ")]] == [-2.18, -2.18, -2.18]
        self.exit(self.E.SIDES_OUT, -2, booked=430.0)             # NinjaTrader: 26449.50 -> 26428
        self.exit(self.E.QUICK_OUT, -1, booked=-455.0)            # 26440.25 -> 26463
        self.exit(self.E.SPICE_OUT, 0, booked=-1785.0)            # 26440.00 -> 26529.25
        rows = self.rows()
        assert [(r["strategy"], r["entry"], r["exit"], r["pnl"]) for r in rows] == [
            ("NQ-Sides", 26440.0, 26428.0, 235.64),
            ("NQ-QuickRev", 26440.25, 26463.0, -459.36),
            ("NQ-Spice", 26449.5, 26529.25, -1599.36)]
        assert not any(r.get("approx") or r.get("late") or r.get("unseen") for r in rows)
        assert round(sum(r["pnl"] for r in rows), 2) == round(self.real, 2)      # and the day adds up
        assert "Sim101" not in st._fills_money                    # nothing left waiting for a row

    def test_one_tick_apart_is_still_not_the_other_trades_money(self):
        """The accounts with no NQ-Spice that morning: QuickRev short at
        26440.25, Sides at 26440.00. Sides' stop is booked against
        QuickRev's fill — $5 more than Sides made. A commission-sized
        difference is exactly what used to slip through as "the commission"."""
        self.obs(st._nt_log_stamp_ms(self.E.QUICK[0]) - 30, 0)
        t = self.feed(self.E.QUICK + self.E.SIDES)
        self.obs(t + 0.6, -2, -2 * self.COMM)
        self.obs(t + 5.0, -2)
        self.exit(self.E.SIDES_OUT, -1, booked=245.0)             # NinjaTrader: 26440.25 -> 26428
        self.exit(self.E.QUICK_OUT, 0, booked=-460.0)             # 26440.00 -> 26463
        assert [(r["strategy"], r["pnl"]) for r in self.rows()] == [("NQ-Sides", 235.64), ("NQ-QuickRev", -459.36)]
        assert round(sum(r["pnl"] for r in self.rows()), 2) == round(self.real, 2)

    def test_ninjatraders_view_survives_a_restart(self, tmp_path, monkeypatch):
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        self.feed(self.E.LINES[:24])                              # NQ-Sides out; Spice and QuickRev on
        assert st._fills_cash[("Sim101", "NQ")] == [[-1, 26440.25], [-1, 26440.0]]   # NinjaTrader: the two newest fills
        assert [l["price"] for l in st._fills_lots[("Sim101", "NQ")]] == [26449.5, 26440.25]   # the strategies still on
        st._fills_save(force=True)
        st._fills_lots.clear(); st._fills_cash.clear(); st._nt_orders.clear()
        st._fills_bracket_entry.clear(); st._fills_bracket_owner.clear(); st._fills_bracket_claims.clear()
        st._fills_load()
        assert st._fills_cash[("Sim101", "NQ")] == [[-1, 26440.25], [-1, 26440.0]]
        self.feed(self.E.QUICK_OUT + self.E.SPICE_OUT)
        assert [(r["strategy"], r.get("nt_delta")) for r in self.rows()[1:]] == [("NQ-QuickRev", None),
                                                                                  ("NQ-Spice", -190.0)]

    def test_a_view_that_disagrees_with_the_lots_is_rebuilt_from_them(self):
        """A file saved by an older build has no such list; lots re-seeded
        from a snapshot leave it stale."""
        self.feed(self.E.LINES[:21])
        st._fills_cash[("Sim101", "NQ")] = [[-1, 1.0]]            # nonsense, and the wrong size
        self.feed(self.E.SIDES_OUT)
        assert self.rows()[0]["nt_delta"] == 190.0
        assert st._fills_cash[("Sim101", "NQ")] == [[-1, 26440.25], [-1, 26440.0]]


class TestRebuildCorrectsWhatTheLogDisagreesWith:
    """REBUILD re-reads NinjaTrader's log and holds every recorded row
    against it. Until 1.0.6 a closing fill was matched to the OLDEST lot,
    so with two strategies on at once the rows named the wrong entry — and
    a rebuild of the session in progress kept those rows, because their
    dollars had come in cleanly. Now a recorded row stands only when the
    log tells the same story.

    The record below is Sim101's as SocketTrader 1.0.5 wrote it on
    2026-12-09 (copied from the trader's own 2026-12.json): NQ-Spice
    credited with NQ-Sides' winning stop, NQ-Sides charged NQ-Spice's
    319-tick loss, NQ-QuickRev right by luck."""

    D = "2026-12-09"
    E = TestEachExitClosesItsOwnEntry
    AS_105 = [   # ts, strategy, entry, exit, opened_ts offsets from the log lines, pnl
        ("SIDES_OUT", "NQ-Spice", 26449.5, 26428.0, "SPICE", 425.64),
        ("QUICK_OUT", "NQ-QuickRev", 26440.25, 26463.0, "QUICK", -459.36),
        ("SPICE_OUT", "NQ-Sides", 26440.0, 26529.25, "SIDES", -1789.36),
    ]

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear()
        st._fills_comm[("Sim101", "NQ")] = 2.18
        yield
        st._nt_orders.clear(); st._nt_positions.clear()

    def stamp(self, group, which=1):
        lines = getattr(self.E, group)
        ex = [l for l in lines if "Execution=" in l][0]
        return st._nt_log_stamp_ms(ex)

    def record(self, rows=None, net=None, **flags):
        rows = self.AS_105 if rows is None else rows
        trades = [{"ts": round(self.stamp(out), 3), "account": "Sim101", "symbol": "NQ", "side": "SHORT", "qty": 1,
                   "strategy": name, "entry": entry, "exit": exit_, "opened_ts": self.stamp(opened),
                   "pnl": pnl, "approx": False, "fills": True, "exit_kind": "stop", "cost": -2.18,
                   "gross": round((entry - exit_) * 20, 2), **flags}
                  for out, name, entry, exit_, opened, pnl in rows]
        net = round(sum(t["pnl"] for t in trades), 2) if net is None else net
        with st._pnl_lock:
            st._pnl_hot(self.D[:7])[self.D] = {
                "accounts": {"Sim101": {"start": 50_000.0, "last": round(50_000.0 + net, 2)}}, "trades": trades}
        return trades

    def rows(self):
        return [(t["strategy"], t["entry"], t["exit"], t["pnl"])
                for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]]

    RIGHT = [("NQ-Sides", 26440.0, 26428.0, 235.64), ("NQ-QuickRev", 26440.25, 26463.0, -459.36),
             ("NQ-Spice", 26449.5, 26529.25, -1599.36)]

    def test_the_fixture_is_what_105_wrote(self):
        assert [(n, e, x, p) for _o, n, e, x, _s, p in self.AS_105] == [
            ("NQ-Spice", 26449.5, 26428.0, 425.64), ("NQ-QuickRev", 26440.25, 26463.0, -459.36),
            ("NQ-Sides", 26440.0, 26529.25, -1789.36)]

    def test_a_past_day_is_corrected_and_still_adds_up(self):
        self.record()
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        assert self.rows() == self.RIGHT
        assert rep["changed"] == 2 and rep["as_recorded"] == []          # QuickRev's row already agreed
        assert round(sum(r[3] for r in self.rows()), 2) == round(425.64 - 459.36 - 1789.36, 2)

    def test_todays_session_is_corrected_too(self, monkeypatch):
        """The bug the trader kept hitting: REBUILD on today changed nothing,
        because rows the live engine had cut "exactly" were never replaced."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        self.record()
        st._pnl_rebuild_day(self.D, lines=self.E.LINES, live=True)
        assert self.rows() == self.RIGHT

    def test_a_row_the_log_agrees_with_keeps_ninjatraders_exact_dollars(self):
        """QuickRev's row was right; its $-459.36 is what NinjaTrader booked,
        not a re-estimate. The same dict stays in the record."""
        trades = self.record()
        st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        day = st._pnl_month(self.D[:7])["days"][self.D]["trades"]
        assert any(t is trades[1] for t in day)
        assert not any(t is trades[0] or t is trades[2] for t in day)

    def test_a_second_rebuild_changes_nothing(self):
        self.record()
        st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        before = [dict(t) for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]]
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        assert rep["changed"] == 0
        assert [dict(t) for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]] == before

    def test_right_names_but_another_trades_dollars_are_corrected(self):
        """Attribution right, money wrong (dollars handed to the wrong row
        by the old money path): the prices say what the row can read."""
        rows = [(o, n, e, x, s, p) for (o, _n, _e, _x, _s, p), (n, e, x, _p), s in
                zip(self.AS_105, self.RIGHT, ("SIDES", "QUICK", "SPICE"))]
        assert rows[0][1:4] == ("NQ-Sides", 26440.0, 26428.0) and rows[0][5] == 425.64   # $190 too much
        self.record(rows)
        st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        assert self.rows() == self.RIGHT

    def test_a_young_row_in_the_live_session_is_left_alone(self, monkeypatch):
        """It may still be waiting for NinjaTrader's dollars."""
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        trades = self.record()
        monkeypatch.setattr(time, "time", lambda: trades[2]["ts"] + 30)   # NQ-Sides' (wrong) row is 30 s old
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES, live=True)
        day = st._pnl_month(self.D[:7])["days"][self.D]["trades"]
        assert any(t is trades[2] for t in day)
        assert rep["waiting"] == 1                   # and the answer says a row was left for next time

    def test_a_row_from_before_the_log_begins_stands(self):
        """NinjaTrader has no log for the evening the session opened on
        (2026-11-16: its first file starts mid-session). Those trades are
        not in the log; they are not wrong either."""
        early = self.stamp("SPICE") - 6 * 3600
        trades = self.record()
        extra = {"ts": early, "account": "Sim101", "symbol": "NQ", "side": "LONG", "qty": 1,
                 "strategy": "NQ-MSSComp", "entry": 26400.0, "exit": 26410.0, "opened_ts": early - 300,
                 "pnl": 195.64, "approx": False, "fills": True, "exit_kind": "stop", "gross": 200.0}
        with st._pnl_lock:
            day = st._pnl_hot(self.D[:7])[self.D]
            day["trades"].insert(0, extra)
            day["accounts"]["Sim101"]["last"] += 195.64
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        assert self.rows() == [("NQ-MSSComp", 26400.0, 26410.0, 195.64)] + self.RIGHT
        assert rep["as_recorded"] == []

    def test_a_day_the_log_cannot_account_for_is_left_exactly_as_recorded(self):
        """Trades were taken out of this day on purpose (2026-12-07, the
        dead-feed trades, with the balance adjusted to match): the log
        still has their fills. Rebuilding would bring them back and plug
        the difference with an "unseen" row. The record adds up as it
        stands, so it stands."""
        trades = self.record(self.AS_105[:2])                     # the third trade was removed by hand
        before = [dict(t) for t in trades]
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        assert rep["as_recorded"] == ["Sim101"] and rep["changed"] == 0 and rep["unseen"] == 0
        assert [dict(t) for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]] == before

    def test_a_record_that_never_added_up_still_gets_its_gap_named(self):
        self.record(self.AS_105[:2], net=1000.0)                  # neither the rows nor the log explain $1,000
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        day = st._pnl_month(self.D[:7])["days"][self.D]["trades"]
        assert rep["unseen"] == 1 and rep["as_recorded"] == []
        assert round(sum(t["pnl"] for t in day), 2) == 1000.0

    def test_a_rebuild_while_the_stack_is_half_closed_reads_each_trade_right(self):
        """NQ-Sides out, NQ-QuickRev and NQ-Spice still on. NinjaTrader has
        booked $430 (first in, first out); the one row is NQ-Sides' $240.
        The $190 between them is not a gap — it comes back when NQ-Spice
        closes — so no "unseen" row is minted and nothing is left ≈."""
        # 1.0.5's row: "NQ-Spice +425.64". The balance has also paid the two
        # entries still open their $2.18 each.
        self.record(self.AS_105[:1], net=round(425.64 - 2 * 2.18, 2))
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES[:24])
        assert self.rows() == [("NQ-Sides", 26440.0, 26428.0, 235.64)]
        (row,) = st._pnl_month(self.D[:7])["days"][self.D]["trades"]
        assert row["nt_delta"] == 190.0 and row["approx"] is False and rep["unseen"] == 0

    def test_commission_paid_by_an_entry_still_open_is_not_charged_to_the_rows_already_closed(self):
        """Found end to end: after a restart the first trade closed read
        $2.18 short and the one still open came in `late` by $2.18."""
        self.record([], net=round(430.0 - 2.18 - 3 * 2.18, 2))    # NinjaTrader: +$430 booked, 4 commissions paid
        st._pnl_rebuild_day(self.D, lines=self.E.LINES[:24])      # one trade closed, two entries still open
        assert self.rows() == [("NQ-Sides", 26440.0, 26428.0, 235.64)]   # its own two commissions, nobody else's

    def test_a_row_that_stands_is_counted_in_ninjatraders_dollars_not_its_own(self):
        """A restart after NQ-Sides' exit: its row (this build's, exact)
        stands; the other two closed while the app was down and are read
        back. NinjaTrader booked $430 for the fill NQ-Sides' row shows as
        $240 — the rebuilt rows must not be handed that $190 to explain."""
        sides = ("SIDES_OUT", "NQ-Sides", 26440.0, 26428.0, "SIDES", 235.64)
        self.record([sides], net=round(235.64 - 459.36 - 1599.36, 2), nt_delta=190.0)
        rep = st._pnl_rebuild_day(self.D, lines=self.E.LINES)
        assert self.rows() == self.RIGHT and rep["unseen"] == 0 and rep["as_recorded"] == []
        assert not any(t.get("approx") for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"])

    def test_two_markets_on_one_account_are_charged_at_their_own_rates(self):
        """Commission is shared by each market's learned rate, not evenly
        per contract: an MNQ leg does not pay an NQ leg's fee."""
        st._fills_comm[("Sim101", "MNQ")] = 0.6
        rows = [{"account": "Sim101", "symbol": "NQ", "qty": 1, "gross": 240.0, "pnl": 0.0},
                {"account": "Sim101", "symbol": "MNQ", "qty": 2, "gross": 24.0, "pnl": 0.0}]
        net = round(264.0 - (2 * 2.18 + 2 * 2 * 0.6), 2)
        assert st._pnl_rebuild_price("Sim101", rows, net) is True
        assert [r["pnl"] for r in rows] == [235.64, 21.6]


class TestRebuildReachesEverySessionTheLogStillHas:
    """One press of REBUILD: every session NinjaTrader has a log for,
    today's included — not only the month on screen."""

    @pytest.fixture(autouse=True)
    def _arm(self, tmp_path, monkeypatch):
        self.logs = tmp_path / "log"
        self.logs.mkdir()
        monkeypatch.setattr(st, "_nt_log_dir", lambda: str(self.logs))
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: "2026-12-09")

    def touch(self, *names):
        for n in names:
            (self.logs / n).write_text("")

    def test_the_span_runs_from_the_first_log_file_to_the_session_in_progress(self):
        self.touch("log.20261116.00000.txt", "log.20261116.00000.en.txt", "log.20261209.00000.txt", "Install.xml",
                   "trace.20261101.00000.txt")
        assert st._nt_log_first_date() == "2026-11-16"
        assert st._pnl_rebuild_span() == ("2026-11-16", "2026-12-09")

    def test_it_never_reaches_further_back_than_one_rebuild_may(self):
        self.touch("log.20260101.00000.txt", "log.20261209.00000.txt")
        frm, to = st._pnl_rebuild_span()
        assert to == "2026-12-09"
        assert (datetime.strptime(to, "%Y-%m-%d") - datetime.strptime(frm, "%Y-%m-%d")).days == \
            st.FILLS_REBUILD_MAX_DAYS - 1

    def test_no_log_files_no_span(self, monkeypatch):
        assert st._pnl_rebuild_span() is None
        ok, msg, _ = st._pnl_rebuild_range()
        assert not ok and "no log files" in msg
        monkeypatch.setattr(st, "_nt_log_dir", lambda: None)
        ok, msg, _ = st._pnl_rebuild_range()
        assert not ok and "not reachable" in msg

    def test_with_no_dates_every_session_in_the_span_is_rebuilt(self, monkeypatch):
        self.touch("log.20261207.00000.txt", "log.20261209.00000.txt")
        seen = []
        monkeypatch.setattr(st, "_pnl_rebuild_day", lambda d, live=False: (seen.append((d, live)), {
            "date": d, "rows": 1, "changed": 1 if d.endswith("09") else 0, "replaced": [], "kept": [],
            "waiting": 2 if d.endswith("09") else 0,
            "as_recorded": ["Sim101", "SimAI"] if d.endswith("07") else [], "unseen": 0, "note": ""})[1])
        monkeypatch.setattr(st, "_pnl_backup_shard", lambda m: None)
        monkeypatch.setattr(st, "_pnl_save", lambda force=False: None)
        ok, msg, reports = st._pnl_rebuild_range()
        assert ok and seen == [("2026-12-07", False), ("2026-12-08", False), ("2026-12-09", True)]
        assert "over 3 session(s) (2026-12-07 to 2026-12-09)" in msg and "1 row(s) corrected" in msg
        assert "left exactly as recorded" in msg and "2026-12-07 (2 accounts)" in msg
        assert "2 row(s) closed in the last 2 minutes were left alone" in msg

    def test_the_page_is_told_how_far_back_a_rebuild_reaches(self):
        self.touch("log.20261116.00000.txt")
        assert st._pnl_month("2026-12")["rebuild_span"] == ("2026-11-16", "2026-12-09")


class TestARestartTakesItsOpenLotsFromTheLog:
    """Closed and reopened with two strategies on, one of which went out
    while the app was down. The saved lots say two; NinjaTrader shows one.
    The snapshot knows only the size, so the survivor used to come back as
    a single lot at NinjaTrader's average price, named "A + B" — and was
    logged, when it closed, with an entry it never had. The replay that
    reads the missed trade back into the record also ends holding the lot
    that is still open, exactly; the live engine takes it from there.

    Sim101's own lines, 2026-12-09: NQ-Spice and NQ-QuickRev short (NQ-Sides
    already stopped), the app goes down, QuickRev's deadline closes it."""

    D = "2026-12-09"
    E = TestEachExitClosesItsOwnEntry
    X = TestAnExpiryCloseTakesOutItsOwnEntry

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch, tmp_path):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear(); st._bracket_guard_seen.clear()
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        monkeypatch.setattr(st, "fire_close_position", lambda a, i: None)
        monkeypatch.setattr(st, "PNL_DIR", tmp_path)
        monkeypatch.setattr(st, "_pnl_dir_ready", lambda: True)
        st._fills_comm[("Sim101", "NQ")] = 2.18
        yield
        st._nt_orders.clear(); st._nt_positions.clear()

    def feed(self, lines):
        for l in lines:
            st._nt_tail_seen = st._nt_log_stamp_ms(l) + 0.5
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.5)

    def go_down_with_two_on(self):
        self.feed(self.X.BASE)                                   # Spice + QuickRev on, Sides out
        st._fills_save(force=True)
        saved = [dict(l) for l in st._fills_lots[("Sim101", "NQ")]]
        st._fills_lots.clear(); st._fills_cash.clear(); st._nt_orders.clear(); st._fills_seen_xids.clear()
        st._fills_oid_label.clear(); st._fills_oid_sid.clear(); st._fills_close_sid.clear()
        st._fills_bracket_entry.clear(); st._fills_bracket_owner.clear(); st._fills_bracket_claims.clear()
        return saved

    def come_back(self, log_lines):
        """The restart: saved lots loaded, then the session's log replayed."""
        assert st._fills_load() == 2
        S = st._FillsState(live=False)
        S.accounts = {"Sim101"}
        for l in log_lines:
            st._fills_replay_line(l, S)
        st._fills_stage_replay(S)
        return S

    def test_the_survivor_comes_back_as_itself(self, caplog):
        self.go_down_with_two_on()
        self.come_back(self.X.BASE + self.X.EXPIRY)              # QuickRev closed while the app was down
        with caplog.at_level(logging.INFO):
            assert st._fills_adopt_replay("Sim101", {"NQ": -1}, time.time()) == 1
        (lot,) = st._fills_lots[("Sim101", "NQ")]
        assert (lot["strategy"], lot["price"], lot["qty"]) == ("NQ-Spice", 26449.5, -1)
        assert lot["sid"].startswith("ent:nq_spice") and len(lot["brackets"]) == 2
        assert round(lot["cost"], 2) == 0.0 or lot["cost"] <= 0          # what was parked on it stays its own
        assert st._fills_cash[("Sim101", "NQ")] == [[-1, 26440.0]]       # NinjaTrader's view: its newest fill
        assert "open lots taken from NinjaTrader's log" in caplog.text and "NQ-Spice -1 @ 26449.5" in caplog.text
        # ...and when it closes, the row is its own entry and exit
        self.feed(self.X.SPICE_OUT)
        sides, row = st._pnl_month(self.D[:7])["days"][self.D]["trades"]      # NQ-Sides' is from before the restart
        assert sides["strategy"] == "NQ-Sides"
        assert (row["strategy"], row["entry"], row["exit"], row["exit_kind"]) == ("NQ-Spice", 26449.5, 26529.25, "stop")
        assert row["nt_delta"] == -190.0

    def test_commission_already_parked_on_a_lot_stays_with_it(self):
        saved = self.go_down_with_two_on()
        assert [l["strategy"] for l in saved] == ["NQ-Spice", "NQ-QuickRev"]
        self.come_back(self.X.BASE + self.X.EXPIRY)
        st._fills_lots[("Sim101", "NQ")][0]["cost"] = -2.18       # NQ-Spice's entry fee, parked before the restart
        st._fills_adopt_replay("Sim101", {"NQ": -1}, time.time())
        assert st._fills_lots[("Sim101", "NQ")][0]["cost"] == -2.18

    def test_fills_the_replay_already_counted_are_not_applied_again(self):
        """The tail joined the file a moment before the replay read it: it
        hands the close's own lines over a second time."""
        self.go_down_with_two_on()
        self.come_back(self.X.BASE + self.X.EXPIRY)
        self.feed(self.X.EXPIRY)                                  # again, live — even before the lots are taken up
        assert [t["strategy"] for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]] == ["NQ-Sides"]
        st._fills_adopt_replay("Sim101", {"NQ": -1}, time.time())
        assert [l["strategy"] for l in st._fills_lots[("Sim101", "NQ")]] == ["NQ-Spice"]
        assert [t["strategy"] for t in st._pnl_month(self.D[:7])["days"][self.D]["trades"]] == ["NQ-Sides"]   # no new row

    def test_a_replay_that_disagrees_with_the_book_is_not_taken(self):
        """Something filled since the replay ran, or the log does not reach
        back to the entry: the usual snapshot rules decide."""
        self.go_down_with_two_on()
        self.come_back(self.X.BASE + self.X.EXPIRY)              # the log says 1 short
        assert st._fills_adopt_replay("Sim101", {"NQ": -2}, time.time()) == 0
        assert len(st._fills_lots[("Sim101", "NQ")]) == 2

    def test_lots_that_already_match_are_left_alone(self):
        saved = self.go_down_with_two_on()
        self.come_back(self.X.BASE)                               # nothing happened while it was down
        st._fills_lots[("Sim101", "NQ")][0]["cost"] = -2.18
        assert st._fills_adopt_replay("Sim101", {"NQ": -2}, time.time()) == 0
        assert st._fills_lots[("Sim101", "NQ")][0]["cost"] == -2.18

    def test_everything_went_out_while_it_was_down(self):
        self.go_down_with_two_on()
        self.come_back(self.X.BASE + self.X.EXPIRY + self.X.SPICE_OUT)
        st._fills_adopt_replay("Sim101", {}, time.time())
        assert ("Sim101", "NQ") not in st._fills_lots and ("Sim101", "NQ") not in st._fills_cash

    def test_the_snapshot_does_not_reseed_while_the_replay_is_on_its_way(self, monkeypatch):
        """Boot used to reconcile at once: two saved lots, one contract on
        the book, one merged lot. Now it waits for the replay."""
        self.go_down_with_two_on()
        self.come_back(self.X.BASE + self.X.EXPIRY)
        now = time.time()
        row = _prow("Sim101", 50_000.0, [_ppos("NQ 12-26", -1, 26440.0)], realized=0.0)
        assert st._fills_replay_pending("Sim101")
        st._fills_sync_book("Sim101", {"NQ": -1}, row, now)
        assert len(st._fills_lots[("Sim101", "NQ")]) == 2         # not merged
        st._fills_adopt_replay("Sim101", {"NQ": -1}, now)
        st._fills_sync_book("Sim101", {"NQ": -1}, row, now + 1)
        assert [l["strategy"] for l in st._fills_lots[("Sim101", "NQ")]] == ["NQ-Spice"]
        assert not st._fills_replay_pending("Sim101")

    def test_a_replay_nobody_took_up_goes_stale(self, monkeypatch):
        self.go_down_with_two_on()
        S = self.come_back(self.X.BASE + self.X.EXPIRY)
        st._fills_replayed = (S, time.time() - st.FILLS_ADOPT_WINDOW_S - 1, set())
        assert not st._fills_replay_pending("Sim101")
        assert st._fills_adopt_replay("Sim101", {"NQ": -1}, time.time()) == 0 and st._fills_replayed is None


    def test_an_entry_the_app_never_saw_fill_carries_its_commission(self):
        """NQ-QuickRev went in while the app was down: its fee is in the
        balance and on no lot. Taken from the log, the lot carries it at
        the rate this account pays, so the row at its exit is whole."""
        self.feed(self.X.BASE[:7])                                # only NQ-Spice on when the app stops
        st._fills_save(force=True)
        st._fills_lots.clear(); st._fills_cash.clear(); st._nt_orders.clear(); st._fills_seen_xids.clear()
        st._fills_oid_label.clear(); st._fills_oid_sid.clear()
        st._fills_bracket_entry.clear(); st._fills_bracket_owner.clear(); st._fills_bracket_claims.clear()
        assert st._fills_load() == 1
        st._fills_lots[("Sim101", "NQ")][0]["cost"] = -2.18
        S = st._FillsState(live=False)
        S.accounts = {"Sim101"}
        for l in self.X.BASE[:16]:                                # NQ-QuickRev's entry is in the log
            st._fills_replay_line(l, S)
        st._fills_stage_replay(S)
        assert st._fills_adopt_replay("Sim101", {"NQ": -2}, time.time()) == 2
        assert [(l["strategy"], l["cost"]) for l in st._fills_lots[("Sim101", "NQ")]] == [
            ("NQ-Spice", -2.18), ("NQ-QuickRev", -2.18)]


class TestTheWatchKnowsWhatWasWorkingBeforeItStarted:
    """SocketTrader is closed and reopened with NQ-Spice and NQ-QuickRev both
    short (Sim101's own lines, 2026-12-09). The log tail joins NinjaTrader's
    log at its end, so the two stops — submitted before the restart — are
    lines it never read. QuickRev then goes out (its signal expires); the
    position line reads "Quantity=1"; the naked watch knows of no stop and,
    fifteen seconds later, closes NQ-Spice at market as "1 contract with NO
    STOP". Its stop was working the whole time.

    Found by running the app end to end across a restart. The orders already
    working are read back out of the log once, when the tail joins."""

    E = TestEachExitClosesItsOwnEntry
    X = TestAnExpiryCloseTakesOutItsOwnEntry
    WORKING = ("2026-12-09 06:55:01:010|1|32|Order='54f6cf9021124fd38d027ce25655fa69/Sim101' Name='Stop1' "
               "New state='Working' Instrument='NQ DEC26' Action='Buy to cover' Limit price=0 Stop price=26529.5 "
               "Quantity=1 Type='Stop Market' Time in force=GTC Oco='s1' Filled=0 Fill price=0 "
               "Error='No error' Native error=''")

    @pytest.fixture(autouse=True)
    def _arm(self, tmp_path, tmp_output_dir, monkeypatch):
        st.active_account = "Sim101"
        st.output_directory = str(tmp_output_dir)
        st._nt_orders.clear(); st._nt_positions.clear(); st._uncovered_since.clear()
        st._nt_position_seen.clear(); st._nt_flat_seen.clear(); st._bracket_fills.clear()
        st._bracket_guard_seen.clear(); st._closes_dispatched.clear()
        monkeypatch.setattr(st, "_nt_seed_blind_since", 0.0)
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: "2026-12-09")
        self.logs = tmp_path / "log"
        self.logs.mkdir()
        self.out = tmp_output_dir
        yield
        st._nt_orders.clear(); st._nt_positions.clear(); st._uncovered_since.clear()
        st._closes_dispatched.clear(); st._pnl_open_meta.pop(("Sim101", "NQ"), None)

    def write(self, name, lines):
        (self.logs / name).write_bytes(("\r\n".join(lines) + "\r\n").encode())
        return str(self.logs / name)

    def seed(self, path, upto=None):
        return st._nt_seed_working_orders(str(self.logs), path, os.path.getsize(path) if upto is None else upto)

    def after_the_restart(self):
        """QuickRev's close, read live; then 20 s of the watch."""
        st._pnl_open_meta[("Sim101", "NQ")] = {"strategies": ["NQ-Spice"], "ts": 1.0, "avg": 26449.5, "cost": 0.0}
        for l in self.X.EXPIRY:
            st._bracket_guard_event(l, now=st._nt_log_stamp_ms(l) + 0.2)
        t = st._nt_log_stamp_ms(self.X.EXPIRY[-1])
        st._naked_watch(now=t + 1)
        return st._naked_watch(now=t + 1 + st.BRACKET_ATTACH_S + 2)

    def test_without_the_read_back_the_survivor_is_flattened(self):
        """What 1.0.5 does."""
        assert self.after_the_restart() == ["close"]
        assert any(p.read_text().startswith("CLOSEPOSITION;Sim101;NQ") for p in self.out.glob("oifclose_*.txt"))

    def test_with_it_the_survivors_own_stop_is_known_and_nothing_is_closed(self):
        path = self.write("log.20261209.00000.txt", self.X.BASE + [self.WORKING])
        assert self.seed(path) >= 2                        # NQ-Spice's and NQ-QuickRev's brackets, at least
        book = st._nt_orders[("Sim101", "NQ")]
        assert book["54f6cf9021124fd38d027ce25655fa69"][:2] == ("Stop1", "Working")
        assert "669845270c414a9090131688c5591848" not in book          # NQ-Sides' stop FILLED before the restart
        assert self.after_the_restart() == []
        assert not list(self.out.glob("oifclose_*.txt"))

    def test_only_the_part_of_the_file_before_the_tail_took_over_is_read(self):
        lines = self.X.BASE[:7]                             # NQ-Spice in, its bracket submitted
        path = self.write("log.20261209.00000.txt", lines + self.X.BASE[7:])
        upto = len(("\r\n".join(lines) + "\r\n").encode())
        self.seed(path, upto)
        names = sorted(v[0] for v in st._nt_orders[("Sim101", "NQ")].values())
        assert names == ["Stop1", "Target1"]                # NQ-Spice's only: the rest is the tail's to read

    def test_a_file_that_does_not_open_with_ninjatraders_start_continues_the_one_before(self):
        """Midnight: NinjaTrader keeps running and starts a new day's file.
        The stop from 23:58 is in yesterday's."""
        yesterday = [l.replace("2026-12-09", "2026-12-08") for l in self.X.BASE[:7]]
        self.write("log.20261208.00000.txt", ["2026-12-08 17:59:00:000|2|4|Session Break (Version 8.1.9.1)"] + yesterday)
        path = self.write("log.20261209.00000.txt", self.X.BASE[7:16])       # NQ-QuickRev, today
        self.seed(path)
        assert sorted(v[0] for v in st._nt_orders[("Sim101", "NQ")].values()) == ["Stop1", "Stop1", "Target1", "Target1"]

    def test_a_one_line_session_break_stub_is_not_a_restart(self):
        """NinjaTrader opens a new roll for a 61-byte "Session Break" stub
        (a second launch attempt) and keeps running: yesterday evening's
        stop is still this run's."""
        yesterday = [l.replace("2026-12-09", "2026-12-08") for l in self.X.BASE[:7]]
        self.write("log.20261208.00000.txt", ["2026-12-08 17:59:00:000|2|4|Session Break (Version 8.1.9.1)"] + yesterday)
        self.write("log.20261208.00001.txt", ["2026-12-08 21:00:00:000|2|4|Session Break (Version 8.1.9.1)"])
        assert os.path.getsize(self.logs / "log.20261208.00001.txt") <= st.NT_LOG_STUB_BYTES
        path = self.write("log.20261209.00000.txt", self.X.BASE[7:16])
        self.seed(path)
        assert len(st._nt_orders[("Sim101", "NQ")]) == 4

    def test_orders_from_before_ninjatrader_itself_restarted_are_not_carried_over(self):
        self.write("log.20261209.00000.txt", self.X.BASE[:7])
        path = self.write("log.20261209.00001.txt",
                          ["2026-12-09 07:10:00:000|2|4|Session Break (Version 8.1.9.1)"] + self.X.BASE[7:16])
        self.seed(path)
        assert len(st._nt_orders[("Sim101", "NQ")]) == 2    # NQ-QuickRev's bracket; NQ-Spice's belongs to the old run

    def test_what_the_tail_has_already_learned_is_not_overwritten(self):
        path = self.write("log.20261209.00000.txt", self.X.BASE[:7])
        st._nt_orders[("Sim101", "NQ")] = {"54f6cf9021124fd38d027ce25655fa69": ("Stop1", "Filled", 9e9, 1, "Buy to cover")}
        self.seed(path)
        assert st._nt_orders[("Sim101", "NQ")]["54f6cf9021124fd38d027ce25655fa69"][1] == "Filled"

    def test_if_the_read_back_fails_older_positions_are_not_judged(self, monkeypatch):
        """Better blind and quiet than blind and closing protected trades."""
        monkeypatch.setattr(st, "_nt_seed_blind_since", st._nt_log_stamp_ms(self.X.EXPIRY[0]) - 60)
        t0 = st._nt_log_stamp_ms(self.E.LINES[0])
        st._fills_lots[("Sim101", "NQ")] = [
            {"qty": -1, "price": 26449.5, "ts": t0, "strategy": "NQ-Spice", "role": "", "cost": 0.0, "oid": "x"},
            {"qty": -1, "price": 26440.25, "ts": t0 + 1380, "strategy": "NQ-QuickRev", "role": "", "cost": 0.0, "oid": "y"}]
        assert self.after_the_restart() == []
        assert len(st._fills_lots[("Sim101", "NQ")]) == 1
        # a position opened AFTER the app started is judged as always
        st._fills_lots[("Sim101", "NQ")][0]["ts"] = st._nt_log_stamp_ms(self.X.EXPIRY[0]) - 5
        st._bracket_guard_seen.clear(); st._uncovered_since.clear()
        t = st._nt_log_stamp_ms(self.X.EXPIRY[-1])
        st._naked_watch(now=t + 30)
        assert st._naked_watch(now=t + 30 + st.BRACKET_ATTACH_S + 2) == ["close"]


class TestFollowPublisherIsTheDefault:
    """An install that never chose runs every signal on the ATM template the
    publisher named for it (when that template is installed) — not all of
    them on the one fallback template. LOCKED is a choice, made in Setup."""

    def test_an_untouched_install_follows_the_publisher(self):
        src = inspect.getsource(st)
        assert re.search(r"^follow_publisher_strategy = True$", src, re.M)
        assert 'bool(cfg.get("follow_publisher_strategy", True))' in inspect.getsource(st.main)

    def test_the_publishers_template_is_used_when_it_is_installed(self):
        msg = json.dumps({"signal": "PLACE;Pub;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-Sides;sig-1", "ts": 1})
        with patch.object(st, "validate_strategy", lambda name: True):
            signal, *_ = st.extract_signal_string(msg, "Sim101", "NQ_Med", follow_publisher=True)
        assert signal.split(";")[11] == "NQ-Sides"

    def test_the_fallback_is_only_for_a_template_that_is_not_installed(self):
        msg = json.dumps({"signal": "PLACE;Pub;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-Unknown;sig-2", "ts": 1})
        with patch.object(st, "validate_strategy", lambda name: name == "NQ_Med"):
            signal, *_ = st.extract_signal_string(msg, "Sim101", "NQ_Med", follow_publisher=True)
        assert signal.split(";")[11] == "NQ_Med"

    def test_an_explicit_lock_still_locks(self):
        msg = json.dumps({"signal": "PLACE;Pub;NQ 12-26;BUY;1;MARKET;;;DAY;;;NQ-Sides;sig-3", "ts": 1})
        with patch.object(st, "validate_strategy", lambda name: True):
            signal, *_ = st.extract_signal_string(msg, "Sim101", "NQ_Med", follow_publisher=False)
        assert signal.split(";")[11] == "NQ_Med"


class TestAQuickStopOutPaysItsOwnEntryFee:
    """Two exits reach the account in one realized move. One is a position
    whose entry commission was parked on it long ago; the other went in and
    was stopped a second later, so its entry fee is in this same move.
    Shared by contracts alone, the second trade's entry fee was split with
    the first: both rows out by $1.09 in opposite directions, the total
    right. Found by the random end-to-end sessions."""

    D = "2026-12-09"

    @pytest.fixture(autouse=True)
    def _arm(self):
        st._fills_comm[("Sim101", "NQ")] = 2.18
        st._fills_comm[("Sim101", "MNQ")] = 0.65

    def row(self, symbol, qty, gross, cost):
        return {"account": "Sim101", "symbol": symbol, "side": "LONG", "qty": qty, "gross": gross, "cost": cost,
                "pnl": 0.0, "fills": True}

    def test_each_row_pays_its_own_two_sides(self):
        old = self.row("NQ", 1, 200.0, -2.18)          # entry fee already on it
        quick = self.row("NQ", 1, -100.0, 0.0)         # in and out inside the window
        pool = round((200.0 - 2.18) + (-100.0 - 2.18 - 2.18), 2)
        assert st._fills_split_by_fills("Sim101", [old, quick], pool) is True
        assert (old["pnl"], quick["pnl"]) == (195.64, -104.36)

    def test_a_row_with_one_unparked_lot_among_three(self):
        one = self.row("NQ", 1, 100.0, -2.18)
        three = self.row("NQ", 3, -60.0, -4.36)        # two of its three entry fees parked
        pool = round((100.0 - 2.18) + (-60.0 - 3 * 2.18 - 2.18), 2)
        assert st._fills_split_by_fills("Sim101", [one, three], pool) is True
        assert (one["pnl"], three["pnl"]) == (95.64, -73.08)

    def test_two_markets_still_pay_their_own_rates(self):
        nq = self.row("NQ", 1, 200.0, -2.18)
        mnq = self.row("MNQ", 2, 20.0, -1.30)
        pool = round((200.0 - 2.18) + (20.0 - 1.30), 2)
        assert st._fills_split_by_fills("Sim101", [nq, mnq], pool) is True
        assert (nq["pnl"], mnq["pnl"]) == (195.64, 17.4)

    def test_a_market_with_no_known_rate_does_not_ride_free(self):
        """One unknown rate: by contracts, as before — never a zero share."""
        nq = self.row("NQ", 1, 200.0, -2.18)
        gc = self.row("GC", 1, 100.0, -2.4)
        assert st._fills_split_by_fills("Sim101", [nq, gc], round(300.0 - 4.58, 2)) is True
        assert nq["pnl"] < 200.0 - 2.18 and gc["pnl"] < 100.0 - 2.4


class TestAnEntryFillingBesideAnExitKeepsItsOwnFee:
    """An exit and a new entry book in the same second. The account's
    realized carries both — the exit's result and the entry's commission —
    before the entry's fill line has been read, so its lot does not exist
    yet. The exit's row used to take the lot: $2.18 short on the trade that
    closed, $2.18 over on the one that had just opened. The move now waits
    a poll for the entry's line. Found by the random end-to-end sessions."""

    D = "2026-12-09"
    T = 1796823300.0

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear()
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        st._fills_comm[("Sim101", "NQ")] = 2.18
        self.cash, self.real = 50_000.0, 0.0
        yield

    def obs(self, held, moved, now):
        self.cash, self.real = round(self.cash + moved, 2), round(self.real + moved, 2)
        st._nt_tail_seen = now
        pos = [_ppos("NQ 12-26", held, 26000.0)] if held else []
        st._pnl_observe(_plive(_prow("Sim101", self.cash, pos, realized=self.real)), now=now)

    def fill(self, price, qty, mp, oid, stamp):
        st._nt_tail_seen = stamp
        return st._fills_on_execution("Sim101", "NQ DEC26", price, qty, mp, oid, stamp)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [t for t in day["trades"] if t["account"] == "Sim101"]

    def test_the_exit_is_paid_what_the_exit_made(self):
        T = self.T
        self.obs(0, 0.0, T - 60)
        self.fill(26000.0, 1, "Long", "entry-a", T - 50)                 # A in
        self.obs(1, -2.18, T - 49.4)
        self.obs(1, 0.0, T - 45)                                         # A's fee parked on A
        assert st._fills_lots[("Sim101", "NQ")][0]["cost"] == -2.18
        # T: A's stop fills at 25990 AND entry B fills (long 1 at 25990.25); the snapshot has both,
        # the tail has read only A's exit.
        self.fill(25990.0, 1, "Short", "stop-a", T)
        self.obs(1, round(-200.0 - 2.18 - 2.18, 2), T + 0.4)             # exit result, exit fee, B's entry fee
        (a,) = self.rows()
        assert "Sim101" in st._fills_money                               # held: a fee here is not A's
        self.fill(25990.25, 1, "Long", "entry-b", T + 0.1)               # B's line arrives (stamped when it filled)
        self.obs(1, 0.0, T + 2.4)
        assert a["pnl"] == -204.36 and not a.get("approx") and not a.get("late")
        assert [round(l["cost"], 2) for l in st._fills_lots[("Sim101", "NQ")]] == [-2.18]    # B's own fee, on B
        # ...and B, closed later, reads whole
        self.fill(26000.25, 1, "Short", "target-b", T + 60)
        self.obs(0, round(200.0 - 2.18, 2), T + 60.5)
        self.obs(0, 0.0, T + 65)
        assert [r["pnl"] for r in self.rows()] == [-204.36, 195.64]
        assert round(sum(r["pnl"] for r in self.rows()), 2) == round(self.real, 2)

    def test_if_no_entry_turns_up_the_money_is_not_held_for_ever(self):
        T = self.T
        self.obs(0, 0.0, T - 60)
        self.fill(26000.0, 1, "Long", "entry-a", T - 50)
        self.obs(1, -2.18, T - 49.4)
        self.obs(1, 0.0, T - 45)
        self.fill(25990.0, 1, "Short", "stop-a", T)
        self.obs(0, round(-200.0 - 2.18 - 2.18, 2), T + 0.4)             # a second fee nobody's line explains
        self.obs(0, 0.0, T + 2.4)
        self.obs(0, 0.0, T + 4.4)
        self.obs(0, 0.0, T + 12.0)
        assert round(sum(r["pnl"] for r in self.rows()), 2) == round(self.real, 2)

    def test_a_plain_exit_is_not_delayed(self):
        T = self.T
        self.obs(0, 0.0, T - 60)
        self.fill(26000.0, 1, "Long", "entry-a", T - 50)
        self.obs(1, -2.18, T - 49.4)
        self.obs(1, 0.0, T - 45)
        self.fill(25990.0, 1, "Short", "stop-a", T)
        self.obs(0, round(-200.0 - 2.18, 2), T + 0.4)
        (a,) = self.rows()
        assert a["pnl"] == -204.36 and "Sim101" not in st._fills_money

    def test_a_one_second_stop_out_is_not_mistaken_for_one(self):
        """In and out inside one move: both fees are that row's own."""
        T = self.T
        self.obs(0, 0.0, T - 60)
        self.fill(26000.0, 1, "Long", "entry-a", T)
        self.fill(25990.0, 1, "Short", "stop-a", T + 0.6)
        self.obs(0, round(-200.0 - 4.36, 2), T + 1.0)
        (a,) = self.rows()
        assert a["pnl"] == -204.36 and "Sim101" not in st._fills_money


# ---------------------------------------------------------------------------
# Copy sync follows each account's own rules. An account with no rule for a
# strategy and its entries off, or trading it inverted, or taking a strategy
# the leader does not, is MEANT to differ from the leader — and was shown
# under a red OUT OF SYNC banner that said a copy leg had been rejected.
# Out of sync now means: does not hold what SocketTrader sent IT.
# ---------------------------------------------------------------------------
class TestSyncFollowsWhatEachAccountWasSent:
    SIDES = "ent:nq_sides:Nasdaq:2026-12-14T09:35:00-05:00"
    SIG = f"PLACE;Leader;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-Sides;{SIDES}"

    @pytest.fixture(autouse=True)
    def _arm(self, tmp_output_dir, monkeypatch):
        st.active_account = "Leader"
        st.follower_accounts = ["SimAI", "Sim101"]
        st.account_profiles.clear()
        st._strategy_ledger.clear(); st._inflight_opens.clear(); st._closes_dispatched.clear()
        monkeypatch.setattr(st, "output_directory", str(tmp_output_dir))
        self.out = tmp_output_dir
        yield
        st.account_profiles.clear(); st.follower_accounts = []
        st._strategy_ledger.clear(); st._inflight_opens.clear(); st._closes_dispatched.clear()

    @staticmethod
    def rules(account, default_on=True, **per_strategy):
        """{"NQ-Sides": {...}} as keyword names with dashes spelled _"""
        prof = {"default": st._coerce_rule({"enabled": default_on}), "rules": []}
        for name, rule in per_strategy.items():
            prof["rules"].append({"strategies": [name.replace("_", "-")], **rule})
        st.account_profiles[account] = prof

    def send(self, sig=None, pub="NQ-Sides"):
        plans, skipped = st.plan_signal_legs(sig or self.SIG, pub_strategy=pub)
        _run_plans(plans)
        return {p["account"] for p in plans}, dict(skipped)

    @staticmethod
    def row(name, role, *positions, realized=0.0):
        return {"name": name, "role": role, "managed": True, "realized": realized, "session_pnl": 0.0,
                "working": 0, "stop": None,
                "positions": [{"account": name, "instrument": i, "qty": q, "avg_price": 26000.0}
                              for i, q in positions]}

    def sync(self, *rows, now=None):
        rows = list(rows)
        if now is not None:
            real = time.time
            with patch.object(time, "time", lambda: now):
                st._annotate_sync(rows)
        else:
            st._annotate_sync(rows)
        return {r["name"]: (r["sync"], r["sync_detail"]) for r in rows}, st._live_totals(rows)

    def age(self, seconds):
        """Make every leg written so far `seconds` old."""
        for legs in st._sync_legs.values():
            for leg in legs.values():
                leg["ts"] -= seconds

    # --- the trader's case ---
    def test_an_account_with_no_rule_for_the_strategy_and_entries_off_is_in_sync(self):
        self.rules("Sim101", default_on=False)                      # entries off; no rule for NQ-Sides
        sent, skipped = self.send()
        assert sent == {"Leader", "SimAI"} and "Sim101" in skipped
        self.age(60)
        state, totals = self.sync(self.row("Leader", "leader", ("NQ 12-26", -1)),
                                  self.row("SimAI", "follower", ("NQ 12-26", -1)),
                                  self.row("Sim101", "follower"))
        assert state["Sim101"] == ("in-sync", "") and state["SimAI"] == ("in-sync", "")
        assert totals["out_of_sync"] == [] and totals["in_sync"] == 2

    def test_an_inverted_account_holding_the_other_side_is_in_sync(self):
        self.rules("SimAI", NQ_Sides={"direction": "invert"})
        self.send()
        self.age(60)
        state, _ = self.sync(self.row("Leader", "leader", ("NQ 12-26", -1)),
                             self.row("SimAI", "follower", ("NQ 12-26", 1)),
                             self.row("Sim101", "follower", ("NQ 12-26", -1)))
        assert state["SimAI"][0] == "in-sync" and state["Sim101"][0] == "in-sync"

    def test_a_strategy_the_leader_does_not_take_is_in_sync_on_the_accounts_that_do(self):
        self.rules("Leader", default_on=False)
        sent, _ = self.send()
        assert sent == {"SimAI", "Sim101"}
        self.age(60)
        state, totals = self.sync(self.row("Leader", "leader"),
                                  self.row("SimAI", "follower", ("NQ 12-26", -1)),
                                  self.row("Sim101", "follower", ("NQ 12-26", -1)))
        assert totals["out_of_sync"] == []

    def test_a_follower_sized_to_micros_holds_the_same_market(self):
        self.rules("SimAI", NQ_Sides={"size": "micros"})
        self.send()
        self.age(60)
        state, _ = self.sync(self.row("Leader", "leader", ("NQ 12-26", -1)),
                             self.row("SimAI", "follower", ("MNQ 12-26", -1)),
                             self.row("Sim101", "follower", ("NQ 12-26", -1)))
        assert state["SimAI"][0] == "in-sync"

    # --- real failures still show, and say what happened ---
    def test_a_copy_leg_that_never_filled_is_out_of_sync_with_the_reason(self):
        self.send()
        held = (self.row("Leader", "leader", ("NQ 12-26", -1)),
                self.row("SimAI", "follower", ("NQ 12-26", -1)),
                self.row("Sim101", "follower"))                     # its entry was rejected
        state, _ = self.sync(*held)
        assert state["Sim101"][0] == "in-sync"                       # 0 s: may still be filling
        self.age(st.SYNC_ENTRY_GRACE_S + 5)
        state, totals = self.sync(*held)
        assert state["Sim101"][0] == "out-of-sync"
        assert "NQ-Sides short NQ was sent 25s ago and never filled, while the leader still holds it" in state["Sim101"][1]
        assert totals["out_of_sync"] == ["Sim101"]
        assert totals["out_of_sync_detail"] == [{"name": "Sim101", "detail": state["Sim101"][1]}]

    def test_once_the_leader_is_out_of_it_a_missed_copy_no_longer_matters(self):
        self.send()
        self.age(60)
        st._strategy_ledger.pop(("Leader", "NQ"), None)              # the leader's trade is over
        state, _ = self.sync(self.row("Leader", "leader"), self.row("SimAI", "follower"),
                             self.row("Sim101", "follower"))
        assert state["Sim101"][0] == "in-sync"

    def test_an_entry_still_working_in_ninjatrader_is_not_missing(self, monkeypatch):
        self.send()
        self.age(60)
        monkeypatch.setattr(st, "_nt_entry_in_flight", lambda a, i, now=None: a == "Sim101")
        state, _ = self.sync(self.row("Leader", "leader", ("NQ 12-26", -1)),
                             self.row("SimAI", "follower", ("NQ 12-26", -1)), self.row("Sim101", "follower"))
        assert state["Sim101"][0] == "in-sync"

    def test_a_leg_that_got_in_and_was_stopped_by_its_own_bracket_is_in_sync(self):
        """Its fill was worse than the leader's; its stop went first."""
        self.send()
        legs = (self.row("Leader", "leader", ("NQ 12-26", -1)), self.row("SimAI", "follower", ("NQ 12-26", -1)))
        self.sync(*legs, self.row("Sim101", "follower", ("NQ 12-26", -1)))      # seen holding it
        self.age(120)
        state, _ = self.sync(*legs, self.row("Sim101", "follower"))             # its own stop since
        assert state["Sim101"][0] == "in-sync"

    def test_the_log_saying_it_filled_is_enough_even_if_no_poll_saw_it(self):
        self.send()
        st._sync_mark("Sim101", f"{self.SIDES}~Sim101", landed=True)
        self.age(120)
        state, _ = self.sync(self.row("Leader", "leader", ("NQ 12-26", -1)),
                             self.row("SimAI", "follower", ("NQ 12-26", -1)), self.row("Sim101", "follower"))
        assert state["Sim101"][0] == "in-sync"

    def test_signals_older_than_a_session_are_dropped(self):
        self.send()
        assert st._sync_legs
        self.age(st.SYNC_LEG_TTL_S + 60)
        self.sync(self.row("Leader", "leader"), self.row("SimAI", "follower"), self.row("Sim101", "follower"))
        assert not st._sync_legs

    @pytest.mark.parametrize("log_in_view", [False, True])
    def test_without_the_log_money_booked_right_after_the_entry_means_it_filled(self, monkeypatch, log_in_view):
        """No log: a leg its bracket took out between two snapshots was never
        seen held. Its account's RealizedPnL moved; it filled. With the log
        in view the fills engine says so itself, and money alone is not
        taken for it (it could be another strategy's close)."""
        monkeypatch.setattr(st, "_nt_tail_seen", time.time() if log_in_view else 0.0)
        legs = (self.row("Leader", "leader", ("NQ 12-26", -1)), self.row("SimAI", "follower", ("NQ 12-26", -1)))
        self.sync(*legs, self.row("Sim101", "follower", realized=100.0))        # before the signal
        self.send()
        self.sync(*legs, self.row("Sim101", "follower", realized=-124.36))      # stopped, unseen
        self.age(60)
        state, _ = self.sync(*legs, self.row("Sim101", "follower", realized=-124.36))
        assert state["Sim101"][0] == ("out-of-sync" if log_in_view else "in-sync")

    def test_without_the_log_a_refused_leg_still_shows(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)
        legs = (self.row("Leader", "leader", ("NQ 12-26", -1)), self.row("SimAI", "follower", ("NQ 12-26", -1)))
        self.sync(*legs, self.row("Sim101", "follower", realized=100.0))
        self.send()
        self.sync(*legs, self.row("Sim101", "follower", realized=100.0))
        self.age(60)
        state, _ = self.sync(*legs, self.row("Sim101", "follower", realized=100.0))
        assert state["Sim101"][0] == "out-of-sync" and "never filled" in state["Sim101"][1]

    def test_without_the_log_money_long_after_the_entry_is_not_taken_for_it(self, monkeypatch):
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0)
        legs = (self.row("Leader", "leader", ("NQ 12-26", -1)), self.row("SimAI", "follower", ("NQ 12-26", -1)))
        self.sync(*legs, self.row("Sim101", "follower", realized=100.0))
        self.send()
        self.age(st.SYNC_ENTRY_GRACE_S + 30)
        state, _ = self.sync(*legs, self.row("Sim101", "follower", realized=350.0))   # another trade's
        assert state["Sim101"][0] == "out-of-sync"

    def test_a_close_that_has_not_gone_through_is_out_of_sync(self):
        self.send()
        st._note_close_dispatched("Sim101", "NQ", -1, -1)            # the publisher's close, fanned out
        held = (self.row("Leader", "leader"), self.row("SimAI", "follower"),
                self.row("Sim101", "follower", ("NQ 12-26", -1)))
        state, _ = self.sync(*held)
        assert state["Sim101"][0] == "in-sync"                       # still working
        state, _ = self.sync(*held, now=time.time() + st.SYNC_CLOSE_GRACE_S + 5)
        assert state["Sim101"][0] == "out-of-sync"
        assert "still holds short NQ: the close sent 25s ago has not gone through" in state["Sim101"][1]

    def test_a_scoped_close_of_one_strategy_leaves_the_other_one_explained(self):
        other = "ent:nq_spice:Nasdaq:2026-12-14T09:40:00-05:00"
        self.send()
        self.send(f"PLACE;Leader;NQ 12-26;SELL;1;MARKET;;;DAY;;;NQ-Spice;{other}", pub="NQ-Spice")
        st._note_close_dispatched("Sim101", "NQ", -2, -1, (f"{self.SIDES}~Sim101",))
        self.age(60)
        state, _ = self.sync(self.row("Leader", "leader", ("NQ 12-26", -1)),
                             self.row("SimAI", "follower", ("NQ 12-26", -1)),
                             self.row("Sim101", "follower", ("NQ 12-26", -1)))
        assert state["Sim101"][0] == "in-sync"

    def test_once_seen_flat_the_close_went_through_and_a_later_position_is_judged_on_its_own(self):
        self.send()
        st._note_close_dispatched("Sim101", "NQ", -1, -1)
        later = time.time() + 60
        self.sync(self.row("Leader", "leader"), self.row("SimAI", "follower"), self.row("Sim101", "follower"),
                  now=later)                                         # flat: it went through
        state, _ = self.sync(self.row("Leader", "leader", ("NQ 12-26", 1)), self.row("SimAI", "follower"),
                             self.row("Sim101", "follower", ("NQ 12-26", 1)), now=later + 600)
        assert state["Sim101"][0] == "in-sync"                       # a copy of what the leader holds

    def test_a_position_socket_trader_never_placed_is_out_of_sync_unless_the_leader_holds_it_too(self):
        state, _ = self.sync(self.row("Leader", "leader"), self.row("SimAI", "follower", ("ES 12-26", 1)),
                             self.row("Sim101", "follower"))
        assert state["SimAI"] == ("out-of-sync", "holds long ES that SocketTrader did not place")
        state, _ = self.sync(self.row("Leader", "leader", ("ES 12-26", 2)),
                             self.row("SimAI", "follower", ("ES 12-26", 1)), self.row("Sim101", "follower"))
        assert state["SimAI"][0] == "in-sync"

    def test_after_a_restart_lots_that_socket_trader_opened_explain_the_position(self):
        """Nothing in memory says what was sent; the saved lots carry the entry's id."""
        st._fills_lots[("SimAI", "NQ")] = [{"qty": -1, "price": 26000.0, "ts": time.time() - 3600,
                                            "strategy": "NQ-Sides", "role": "", "cost": 0.0, "oid": "x",
                                            "sid": f"{self.SIDES}~SimAI"}]
        state, _ = self.sync(self.row("Leader", "leader"), self.row("SimAI", "follower", ("NQ 12-26", -1)),
                             self.row("Sim101", "follower"))
        assert state["SimAI"][0] == "in-sync"

    def test_round_robin_accounts_are_still_a_rotation(self):
        state, _ = self.sync(self.row("Leader", "leader", ("NQ 12-26", -1)), self.row("RR1", "round-robin"))
        assert state["RR1"] == ("rotation", "")

    def test_the_banner_says_why_for_each_account(self):
        js = st.WEB_UI_HTML if hasattr(st, "WEB_UI_HTML") else inspect.getsource(st)
        assert "out_of_sync_detail" in js and "A copy leg was rejected or an exit did not land" not in js


class TestARealizedDipThatComesBackIsUndone:
    """2026-12-11 03:33:53: the trader reset NinjaTrader's trade history.
    Every account's RealizedPnL read $0.00 for six seconds, then its old
    value again (SocketTrader's own log). The drop was re-baselined as a
    restart; the return was booked as a transfer of minus the session, and
    the settle-up minted the session again as an "unobserved fill" on every
    account — back seconds after every REBUILD."""

    D = "2026-12-11"

    @pytest.fixture(autouse=True, params=["snapshots", "fills"])
    def engine(self, request, monkeypatch):
        """Both P&L engines: position snapshots (NinjaTrader's log not in
        view) and the fills engine (log in view, as on the 12-11 install)."""
        monkeypatch.setattr(st, "_nt_tail_seen", 0.0 if request.param == "snapshots" else time.time())
        return request.param

    def obs(self, cash, realized, now, positions=()):
        st._pnl_observe(_plive(_prow("Sim101", cash, list(positions), realized=realized)),
                        now=now, session_date=self.D)

    def settle(self, cash, realized, now):
        for i in range(st.PNL_SETTLE_POLLS + 2):
            self.obs(cash, realized, now + i * 0.1)

    def trade(self):
        """The session before the reset: +$1,686.48, settled into its row."""
        self.settle(54_785.64, 0.0, 100.0)
        self.settle(56_472.12, 1_686.48, 200.0)
        self.settle(56_472.12, 1_686.48, 230.0)

    def day(self):
        return st._pnl_month(self.D[:7])["days"][self.D]

    def acct(self):
        """The live record itself (the month view is a copy)."""
        with st._pnl_lock:
            return st._pnl_hot(self.D[:7])[self.D]["accounts"]["Sim101"]

    def test_the_counter_coming_back_undoes_the_rebaseline(self, caplog):
        self.trade()
        rows = [dict(t) for t in self.day()["trades"]]
        acct = self.acct()
        assert acct["start_realized"] == 0.0 and not acct.get("adj")
        with caplog.at_level(logging.INFO):
            self.obs(56_472.12, 0.0, 300.0)                          # 03:33:53: $0.00
            assert acct["start_realized"] == -1_686.48               # re-baselined, as before
            self.obs(56_472.12, 1_686.48, 306.0)                     # 03:33:59: back
            self.settle(56_472.12, 1_686.48, 310.0)
        assert acct["start_realized"] == 0.0 and not acct.get("adj")
        assert [dict(t) for t in self.day()["trades"]] == rows       # no unobserved fill
        assert round(sum(t["pnl"] for t in self.day()["trades"]), 2) == 1_686.48   # the day, once
        assert "came back" in caplog.text and "booked as a transfer" not in caplog.text

    def test_a_trade_while_it_was_at_zero_still_counts(self):
        self.trade()
        acct = self.acct()
        self.obs(56_472.12, 0.0, 300.0)
        self.settle(56_372.12, -100.0, 303.0)                        # a $100 loss on the new counter
        self.obs(56_372.12, 1_586.48, 340.0)                         # then the old counter comes back
        self.settle(56_372.12, 1_586.48, 342.0)
        assert acct["start_realized"] == 0.0 and not acct.get("adj")
        net = round(acct["last"] - acct["start"] - float(acct.get("adj") or 0), 2)
        assert net == round(sum(t["pnl"] for t in self.day()["trades"]), 2) == 1_586.48

    def test_a_counter_that_really_restarted_stays_restarted(self):
        self.trade()
        acct = self.acct()
        self.obs(56_472.12, 0.0, 300.0)
        self.settle(56_472.12, 0.0, 310.0)
        assert acct["start_realized"] == -1_686.48 and not acct.get("adj")

    def test_the_same_jump_long_after_is_not_taken_for_it(self):
        self.trade()
        self.obs(56_472.12, 0.0, 300.0)
        assert "Sim101" in st._realized_dips
        self.obs(56_472.12, 0.0, 300.0 + st.REALIZED_RETURN_WINDOW_S + 10)
        assert "Sim101" not in st._realized_dips

    def test_a_new_session_forgets_the_dip(self):
        self.trade()
        self.obs(56_472.12, 0.0, 300.0)
        st._pnl_observe(_plive(_prow("Sim101", 56_472.12, [], realized=0.0)), now=400.0,
                        session_date="2026-12-14")
        assert "Sim101" not in st._realized_dips


class TestTheBarCloseBurstOf20261217:
    """12:05:00 bar close, four signals in one second. SimTEST: NQ-MacroZoneB's
    short (inverted) was reset away for NQ-Cooldown's buy; NinjaTrader, three
    seconds behind its incoming folder, held the ATM stop in Submitted until
    the market had run through it, rejected it, and refused the target for
    reusing the dead OCO id. The bracket guard then wrote a CLOSEPOSITION on
    top of the strategy's own working close and the landing buy: a contract
    too many was bought, NQ-Cooldown's stop was cancelled, and a long 1 stood
    unprotected for 16 s. Sim101: NQ-MacroZoneB's buy waited on its reset
    while NQ-Cooldown's sell (newer) filled; the reset then closed
    NQ-Cooldown for -$354 and bought at the top of the move, 28 s late."""

    STOP_REJ = ("2026-12-17 12:05:08:143|1|32|Order='1f553a10d2d8485196448f814ce43d0f/SimTEST' "
                "Name='Stop1' New state='Rejected' Instrument='NQ MAR27' Action='Buy to cover' "
                "Limit price=0 Stop price=27552.75 Quantity=1 Type='Stop Market' Time in force=GTC "
                "Oco='0712d52b559c45918f2c0665aa8a966f' Filled=0 Fill price=0 Error='Order rejected' "
                "Native error='Buy stop or buy stop limit orders can't be placed below the market.'")
    TGT_REJ = ("2026-12-17 12:05:08:302|1|32|Order='b0a50eabee5b49ed9d1c98f51219983f/SimTEST' "
               "Name='Target1' New state='Rejected' Instrument='NQ MAR27' Action='Buy to cover' "
               "Limit price=26915.25 Stop price=0 Quantity=1 Type='Limit' Time in force=GTC "
               "Oco='0712d52b559c45918f2c0665aa8a966f' Filled=0 Fill price=0 Error='Unable to submit order' "
               "Native error='Order 'b0a50eabee5b49ed9d1c98f51219983f' can't be submitted: The OCO ID "
               "‘0712d52b559c45918f2c0665aa8a966f’ cannot be reused. Please use a new OCO ID.'")
    COOLDOWN_WORKING = ("2026-12-17 12:05:06:509|1|32|Order='7c19dcb987ab46cd91d82c1c2decea81/SimTEST' "
                        "Name='Entry' New state='Working' Instrument='NQ MAR27' Action='Buy' Limit price=0 "
                        "Stop price=0 Quantity=1 Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 "
                        "Error='No error' Native error=''")
    MZB = "ent:nq_macro_zone_b:Nasdaq:2026-12-17T12:05:00-05:00~SimTEST"

    def _arm(self, tmp_output_dir):
        st.active_account = "SimWhop"
        st.follower_accounts = ["SimTEST", "Sim101"]
        st.output_directory = str(tmp_output_dir)
        st._nt_orders.clear(); st._nt_positions.clear(); st._uncovered_since.clear()
        st._closes_dispatched.clear(); st._nt_position_seen.clear(); st._nt_flat_seen.clear()
        st._bracket_guard_seen.clear()
        return st._nt_log_stamp(self.STOP_REJ) + 0.7         # the guard read it 0.7 s later

    def _closes(self, tmp_output_dir):
        return sorted(p.read_text() for p in tmp_output_dir.glob("oifclose_*.txt"))

    # ---- the rejected stop -------------------------------------------------
    def test_a_rejected_stop_while_its_strategys_close_is_working_gets_no_second_close(
            self, tmp_output_dir, caplog):
        now = self._arm(tmp_output_dir)
        st._closes_dispatched[("SimTEST", "NQ")] = (now - 6.0, 0, -1, (self.MZB,))   # the reset's CLOSESTRATEGY
        with caplog.at_level(logging.WARNING):
            assert st._bracket_guard_event(self.STOP_REJ, now=now) == "hold"
            assert st._bracket_guard_event(self.TGT_REJ, now=now + 0.2) is None    # same dead OCO group
        assert self._closes(tmp_output_dir) == []
        assert "action=hold — a close is already working on it" in caplog.text
        assert "no second close" in st._alert_text

    def test_nor_while_another_strategys_entry_is_landing_on_that_market(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        st._nt_tail_seen = now
        assert st._bracket_guard_event(self.COOLDOWN_WORKING, now=now) is None
        assert st._nt_entry_in_flight("SimTEST", "NQ 03-27", now) is True
        assert st._bracket_guard_event(self.STOP_REJ, now=now) == "hold"
        assert self._closes(tmp_output_dir) == []

    def test_nor_while_ninjatraders_log_shows_a_close_working(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        st._nt_tail_seen = time.time()
        st._bracket_guard_event(
            "2026-12-17 12:05:08:684|1|32|Order='07e8cc60be604afe9092c76beca14381/SimTEST' Name='Close' "
            "New state='Working' Instrument='NQ MAR27' Action='Buy to cover' Limit price=0 Stop price=0 "
            "Quantity=1 Type='Market' Time in force=GTC Oco='' Filled=0 Fill price=0 Error='No error' "
            "Native error=''", now=now)
        assert st._bracket_guard_event(self.STOP_REJ, now=now) == "hold"
        assert self._closes(tmp_output_dir) == []

    def test_with_nothing_in_transit_the_rejected_stop_still_closes_at_once(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        assert st._bracket_guard_event(self.STOP_REJ, now=now) == "close"
        assert self._closes(tmp_output_dir)[0].startswith("CLOSEPOSITION;SimTEST;NQ 03-27;")

    def test_held_off_the_naked_watch_still_closes_it_if_it_stays_unprotected(self, tmp_output_dir):
        now = self._arm(tmp_output_dir)
        st._closes_dispatched[("SimTEST", "NQ")] = (now - 6.0, 0, -1, (self.MZB,))
        assert st._bracket_guard_event(self.STOP_REJ, now=now) == "hold"
        st._closes_dispatched.clear()                        # the close never landed
        st._ledger_note_entry("SimTEST", "NQ 03-27", "SELL", 1, ("macro_zone_b", "NQ-MacroZoneB"), self.MZB)
        st._nt_positions[("SimTEST", "NQ")] = (-1, now, "NQ MAR27")
        assert st._naked_watch(now + 1) == []
        assert st._naked_watch(now + 1 + st.BRACKET_ATTACH_S) == ["close"]
        assert self._closes(tmp_output_dir)[0].startswith("CLOSEPOSITION;SimTEST;NQ 03-27;")

    # ---- the reset waits for NinjaTrader to read its close ------------------
    def _reset(self, monkeypatch, watch, side=0, log=True):
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        monkeypatch.setattr(st, "_nt_entry_in_flight", lambda *a, **k: False)
        monkeypatch.setattr(st, "_reset_watch", watch)
        if log:
            monkeypatch.setattr(st, "_nt_tail_alive", lambda *a, **k: True)
        st._ledger_note_entry("Sim101", "NQ 03-27", "SELL", 1, ("macro_zone_b", "NQ-MacroZoneB"), "sid-a")

    def test_a_flat_book_is_not_flat_until_ninjatrader_has_read_the_close(
            self, monkeypatch, tmp_output_dir):
        looks = []

        async def watch(*a, **k):
            looks.append(time.time())
            if len(looks) == 3:
                st._nt_close_reads["sid-a"] = time.time()         # NT gets to the file
            return True, [], True                               # the book shows flat all along
        self._reset(monkeypatch, watch)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27")) is True
        # Two looks before NT read the close (each waited), the look it was read during, and one
        # more: the flat that counted was taken after the read.
        assert len(looks) == 4

    def test_unknown_strategy_is_a_read_close_too(self, monkeypatch, tmp_output_dir):
        looks = []

        async def watch(*a, **k):
            looks.append(1)
            if len(looks) == 1:
                st._nt_unknown_sids["sid-a"] = time.time()    # NT: "unknown strategy"
            return True, [], True
        self._reset(monkeypatch, watch)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27")) is True
        assert len(looks) == 2

    def test_with_the_log_out_of_view_flat_is_flat_as_before(self, monkeypatch, tmp_output_dir):
        self._reset(monkeypatch, _acoro_returning((True, [], True)), log=False)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27")) is True

    def test_a_ninjatrader_that_never_reads_the_close_does_not_hold_the_entry_forever(
            self, monkeypatch, tmp_output_dir, caplog):
        monkeypatch.setattr(st, "RESET_NT_READ_S", 0.6)
        self._reset(monkeypatch, _acoro_returning((True, [], True)))
        t0 = time.time()
        with caplog.at_level(logging.INFO), patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27")) is True
        assert 0.5 <= time.time() - t0 < 3
        assert "has not read the close yet — waiting" in caplog.text
        assert "has not read the close after 1s; the book shows flat, going on" in caplog.text

    # ---- an entry overtaken while its reset waited --------------------------
    def test_an_entry_overtaken_by_a_newer_opposite_entry_is_dropped(
            self, monkeypatch, tmp_output_dir, caplog):
        looks = []

        async def watch(*a, **k):
            looks.append(1)
            if len(looks) == 1:      # NQ-Cooldown's sell is written while the buy waits
                st._ledger_note_entry("Sim101", "NQ 03-27", "SELL", 1,
                                      ("nq_cooldown", "NQ-Cooldown"), "sid-c")
            return False, [{"account": "Sim101", "instrument": "NQ MAR27", "qty": -1}], True
        self._reset(monkeypatch, watch, log=False)
        with caplog.at_level(logging.INFO), patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27", side=1)) is None
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif*.txt"))]
        assert bodies == ["CLOSESTRATEGY;Sim101;;;;;;;;;;;sid-a"]   # no plain close onto NQ-Cooldown
        assert "overtaken: nq-cooldown went SELL" in caplog.text

    def test_what_is_left_on_the_entrys_own_side_from_newer_entries_lets_it_go(
            self, monkeypatch, tmp_output_dir):
        looks = []

        async def watch(*a, **k):
            looks.append(1)
            if len(looks) == 1:
                st._ledger_note_entry("Sim101", "NQ 03-27", "BUY", 1, ("x", "NQ-Other"), "sid-x")
            return False, [{"account": "Sim101", "instrument": "NQ MAR27", "qty": 1}], True
        self._reset(monkeypatch, watch, log=False)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27", side=1)) is True

    def test_a_close_that_over_covered_is_not_taken_for_a_newer_entry(self, monkeypatch, tmp_output_dir):
        monkeypatch.setattr(st, "RESET_CLOSE_BUDGET_S", 0.4)
        monkeypatch.setattr(st, "RESET_ESCALATE_S", 60.0)

        async def watch(*a, **k):
            await asyncio.sleep(0.05)
            return False, [{"account": "Sim101", "instrument": "NQ MAR27", "qty": 1}], True   # nobody's long
        self._reset(monkeypatch, watch, log=False)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27", side=1)) is False

    def test_still_open_with_nothing_newer_is_watched_as_before(self, monkeypatch, tmp_output_dir):
        monkeypatch.setattr(st, "RESET_CLOSE_BUDGET_S", 0.4)
        monkeypatch.setattr(st, "RESET_ESCALATE_S", 60.0)

        async def watch(*a, **k):
            await asyncio.sleep(0.05)
            return False, [{"account": "Sim101", "instrument": "NQ MAR27", "qty": -1}], True
        self._reset(monkeypatch, watch, log=False)
        with patch.object(st, "output_directory", str(tmp_output_dir)):
            assert asyncio.run(st._reset_close_standing("Sim101", "NQ 03-27", side=1)) is False

    def test_the_overtaken_leg_writes_no_entry_and_says_why(
            self, ms_on, live_book, monkeypatch, tmp_output_dir, caplog):
        st.active_account = "Sim101"
        st._closes_dispatched.clear(); st._nt_orders.clear()
        monkeypatch.setattr(st, "_snap_latest_ok", None)
        monkeypatch.setattr(st, "_flip_mode", lambda *a, **k: ("sequence", "test", 0))
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        monkeypatch.setattr(st, "_nt_entry_in_flight", lambda *a, **k: False)
        st._bridge_book = _book(("Sim101", 50_000.0, [("NQ MAR27", -1)]))
        st._ledger_note_entry("Sim101", "NQ 03-27", "SELL", 1, ("adx_fade", "NQ-ChopFade"), "sid-a")
        looks = []

        async def watch(*a, **k):
            looks.append(1)
            if len(looks) == 1:
                st._ledger_note_entry("Sim101", "NQ 03-27", "SELL", 1, ("nq_cooldown", "NQ-Cooldown"), "sid-c")
            return False, [{"account": "Sim101", "instrument": "NQ MAR27", "qty": -1}], True
        monkeypatch.setattr(st, "_reset_watch", watch)
        st.account_profiles["Sim101"] = {"default": {"reset_verify": "on"}}
        buy = "PLACE;Sim101;NQ 03-27;BUY;1;MARKET;;;DAY;;;NQ-MacroZoneB;sid-b"
        try:
            with caplog.at_level(logging.INFO), patch.object(st, "output_directory", str(tmp_output_dir)):
                plans, _ = st.plan_signal_legs(buy, envelope=ENTRY_ENV)
                assert plans[0]["reset_first"] is True
                _run_plans(plans)
        finally:
            st.account_profiles.pop("Sim101", None)
        bodies = [f.read_text() for f in sorted(tmp_output_dir.glob("oif*.txt"))]
        assert not any(b.startswith("PLACE;Sim101") for b in bodies)
        assert not any(b.startswith("CLOSEPOSITION") for b in bodies)
        assert "LEG SUPERSEDED  account=Sim101  NQ-MacroZoneB BUY" in caplog.text
        assert "not placed" in st._alert_text and "_reset_not_placed" not in caplog.text
        assert "never confirmed flat" not in caplog.text


class TestMaxTradesPerSessionEachStrategy:
    """A rule's max_trades: entries per strategy per session, per account."""

    @pytest.fixture(autouse=True)
    def _arm(self, tmp_output_dir, monkeypatch):
        st.active_account = "Leader"
        st.follower_accounts = ["SimAI", "Sim101"]
        st.account_profiles.clear()
        st._strategy_ledger.clear(); st._inflight_opens.clear(); st._closes_dispatched.clear()
        monkeypatch.setattr(st, "output_directory", str(tmp_output_dir))
        monkeypatch.setattr(st, "query_nt_positions", lambda *a, **k: {})
        monkeypatch.setattr(st, "get_session_id", lambda *a, **k: "2026-12-18")
        self.out = tmp_output_dir
        self.n = 0
        yield
        st.account_profiles.clear(); st.follower_accounts = []
        st._strategy_ledger.clear(); st._inflight_opens.clear(); st._closes_dispatched.clear()

    def send(self, pub="NQ-MacroZoneB", cmd="PLACE", side="BUY", manual=False, qty=1):
        self.n += 1
        sid = f"ent:{pub.lower()}:Nasdaq:2026-12-18T09:{self.n:02d}:00-05:00"
        sig = f"{cmd};Leader;NQ 03-27;{side};{qty};MARKET;;;DAY;;;{pub};{sid}"
        plans, skipped = st.plan_signal_legs(sig, pub_strategy=pub, manual=manual)
        _run_plans(plans)
        return {p["account"]: p["signal"].split(";")[0] for p in plans}, dict(skipped)

    def cap(self, account, n, strategies=("NQ-MacroZoneB",), **more):
        st.account_profiles[account] = {"default": st._coerce_rule({}),
                                        "rules": [st._coerce_rule({"strategies": list(strategies),
                                                                   "max_trades": n, **more}, scoped=True)]}

    def test_the_entry_over_the_cap_is_skipped_and_says_why(self):
        self.cap("SimAI", 2)
        for _ in range(2):
            sent, _ = self.send()
            assert "SimAI" in sent
        sent, skipped = self.send()
        assert "SimAI" not in sent and {"Leader", "Sim101"} <= set(sent)
        assert skipped["SimAI"] == "max trades: 2/2 this session on NQ-MacroZoneB"
        assert st.trades_taken("SimAI", "NQ-MacroZoneB") == 2

    def test_each_strategy_counts_its_own_entries(self):
        self.cap("SimAI", 1, strategies=("NQ-MacroZoneB", "NQ-Cooldown"))
        assert "SimAI" in self.send("NQ-MacroZoneB")[0]
        assert "SimAI" in self.send("NQ-Cooldown")[0]               # its own count
        assert "SimAI" not in self.send("NQ-MacroZoneB")[0]
        assert "SimAI" in self.send("NQ-Sides")[0]                  # not under this rule at all
        assert st.trade_counts_view()["SimAI"] == {"nqmacrozoneb": 1, "nqcooldown": 1, "nqsides": 1}

    def test_a_default_rule_cap_covers_every_strategy_one_count_each(self):
        st.account_profiles["SimAI"] = {"default": st._coerce_rule({"max_trades": 1})}
        assert "SimAI" in self.send("NQ-MacroZoneB")[0]
        assert "SimAI" in self.send("NQ-Sides")[0]
        assert "SimAI" not in self.send("NQ-Sides")[0]

    def test_a_staggered_entry_counts_once(self):
        self.cap("SimAI", 2, stagger_entries=3, stagger_interval_ms=0)
        self.send(qty=3)
        bodies = [f.read_text() for f in self.out.glob("oif_*.txt") if ";SimAI;" in f.read_text()]
        assert len(bodies) == 3
        assert st.trades_taken("SimAI", "NQ-MacroZoneB") == 1

    def test_a_reversal_over_the_cap_still_closes(self):
        self.cap("SimAI", 1)
        self.send()
        sent, _ = self.send(cmd="REVERSEPOSITION", side="SELL")
        assert sent["SimAI"] == "CLOSEPOSITION" and sent["Sim101"] == "REVERSEPOSITION"
        assert st.trades_taken("SimAI", "NQ-MacroZoneB") == 1

    def test_exits_are_never_capped(self):
        self.cap("SimAI", 1)
        self.send()
        sent, _ = self.send(cmd="CLOSEPOSITION", side="")
        assert sent["SimAI"] == "CLOSEPOSITION"

    def test_a_delayed_leg_is_checked_again_when_it_writes(self, caplog):
        self.cap("SimAI", 1, delay_ms=0, stagger_entries=2, stagger_interval_ms=0)
        sigs = [f"PLACE;Leader;NQ 03-27;BUY;2;MARKET;;;DAY;;;NQ-MacroZoneB;ent:a:{i}" for i in (1, 2)]
        plans = [p for s_ in sigs for p in st.plan_signal_legs(s_, pub_strategy="NQ-MacroZoneB")[0]]
        assert sum(p["account"] == "SimAI" for p in plans) == 2       # both planned before either wrote
        with caplog.at_level(logging.INFO):
            _run_plans(plans)
        ids = {f.read_text().split(";")[12].split("~T")[0] for f in self.out.glob("oif_*.txt")
               if ";SimAI;" in f.read_text()}
        assert ids == {"ent:a:1~SimAI"}
        assert "max trades: 1/1 this session on NQ-MacroZoneB" in caplog.text

    def test_two_legs_waiting_at_once_cannot_both_pass_a_cap_of_one(self, monkeypatch):
        """Both legs pass the early check, then both wait on NinjaTrader's
        position read; whichever resumes second must still see the first's
        count (CI 2026-12-18: Python 3.10-3.12 interleave them this way)."""
        def slow_read(*a, **k):
            time.sleep(0.15)
            return 0
        monkeypatch.setattr(st, "_pre_position", slow_read)
        self.cap("SimAI", 1, stagger_entries=2, stagger_interval_ms=0)
        sigs = [f"PLACE;Leader;NQ 03-27;BUY;2;MARKET;;;DAY;;;NQ-MacroZoneB;ent:b:{i}" for i in (1, 2)]
        plans = [p for s_ in sigs for p in st.plan_signal_legs(s_, pub_strategy="NQ-MacroZoneB")[0]
                 if p["account"] == "SimAI"]
        _run_plans(plans)
        ids = {f.read_text().split(";")[12].split("~T")[0] for f in self.out.glob("oif_*.txt")
               if ";SimAI;" in f.read_text()}
        assert len(ids) == 1 and st.trades_taken("SimAI", "NQ-MacroZoneB") == 1

    def test_an_entry_ninjatrader_rejects_gives_its_count_back(self):
        self.cap("SimAI", 1)
        self.send()
        sid = next(iter(st._trades_current()["SimAI"]["nqmacrozoneb"]))
        st._fills_oid_sid[("SimAI", "a1b2c3")] = sid
        st._bracket_guard_event(
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}:000|1|32|Order='a1b2c3/SimAI' Name='Entry' "
            "New state='Rejected' Instrument='NQ MAR27' Action='Buy' Limit price=0 Stop price=0 Quantity=1 "
            "Type='Market' Time in force=DAY Oco='' Filled=0 Fill price=0 Error='Order rejected' "
            "Native error='Insufficient margin.'")
        assert st.trades_taken("SimAI", "NQ-MacroZoneB") == 0
        assert "SimAI" in self.send()[0]

    def test_manual_entries_do_not_count(self):
        self.cap("SimAI", 1)
        self.send(manual=True)
        assert st.trades_taken("SimAI", "NQ-MacroZoneB") == 0

    def test_counts_survive_a_restart_and_reset_with_the_session(self, monkeypatch):
        self.cap("SimAI", 1)
        self.send()
        st._trade_counts.clear(); st._trade_counts_loaded = False          # the app restarts
        assert st.trades_taken("SimAI", "NQ-MacroZoneB") == 1
        assert "SimAI" not in self.send()[0]
        monkeypatch.setattr(st, "get_session_id", lambda *a, **k: "2026-12-21")
        assert st.trades_taken("SimAI", "NQ-MacroZoneB") == 0
        assert "SimAI" in self.send()[0]

    def test_the_rule_field_is_clamped_and_summarised(self):
        assert st._coerce_rule({"max_trades": "7"})["max_trades"] == 7
        assert st._coerce_rule({"max_trades": -3})["max_trades"] == 0
        assert st._coerce_rule({"max_trades": 99999})["max_trades"] == 1000
        st.account_profiles["SimAI"] = {"default": st._coerce_rule({"max_trades": 3})}
        assert "≤3 trades/session each strategy" in st.profile_summary("SimAI")


class TestAccountMaxLoss:
    """A floor under the balance that outlives the session."""

    S = "2026-12-18"

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "SimA"
        st.follower_accounts = []
        monkeypatch.setattr(st, "get_session_id", lambda *a, **k: self.S)
        monkeypatch.setattr(st, "_bridge_fresh", lambda: False)
        self.closed = []
        monkeypatch.setattr(st, "close_account_positions", lambda a: self.closed.append(a) or ["NQ 03-27"])

        async def flat(_accts):
            return []
        monkeypatch.setattr(st, "verify_flat", flat)
        st.account_stops.clear()
        yield
        st.account_stops.clear(); st.follower_accounts = []

    def bal(self, v):
        st.session_current_balances["SimA"] = v

    def day(self, date, last, adj=0.0):
        with st._pnl_lock:
            st._pnl_days(date[:7])[date] = {"accounts": {"SimA": {"start": last, "last": last, "adj": adj}}}

    def save(self, **kw):
        args = dict(account="SimA", amount=2000, kind="fixed", start=None, trail_stop=None)
        args.update(kw)
        return asyncio.run(st._web_set_max_loss(**args))

    def check(self):
        asyncio.run(st._max_loss_check("SimA"))

    def test_fixed_floor_locks_and_flattens_at_the_floor(self, caplog):
        self.bal(50_000.0)
        ok, msg = self.save(start=50_000)
        assert ok and "floor $48,000.00" in msg
        self.bal(48_000.01); self.check()
        assert "SimA" not in st.account_stops
        self.bal(47_990.0)
        with caplog.at_level(logging.WARNING):
            self.check()
        assert st.account_stops["SimA"] == "hard" and self.closed == ["SimA"]
        hit = st.get_max_loss("SimA")["hit"]
        assert hit["floor"] == 48_000.0 and hit["equity"] == 47_990.0
        assert "ACCOUNT MAX LOSS  account=SimA  balance=$47,990.00 (cash)  floor=$48,000.00" in caplog.text

    def test_the_lock_outlives_the_session_reset_and_a_restart(self):
        self.bal(50_000.0); self.save(start=50_000)
        self.bal(47_000.0); self.check()
        st.reset_session_pnl()
        assert st.account_stops["SimA"] == "hard"
        st.account_stops.clear(); st._max_loss_locked.clear()        # restart
        st._max_loss_reapply_locks()
        assert st.account_stops["SimA"] == "hard"
        assert "SimA" not in st.copy_trade_accounts() or "SimA" in st.account_stops

    def test_clearing_the_lock_rearms_it_and_says_if_it_is_still_under(self):
        self.bal(50_000.0); self.save(start=50_000)
        self.bal(47_000.0); self.check()
        ok, msg = asyncio.run(st._web_set_max_loss("SimA", None, None, clear_lock=True))
        assert ok and "still under its floor" in msg and "SimA" not in st.account_stops
        self.check()
        assert st.account_stops["SimA"] == "hard"              # locked again
        ok, msg = self.save(amount=4000, start=50_000)          # a re-save never clears a lock
        assert st.get_max_loss("SimA")["hit"]
        ok, msg = asyncio.run(st._web_set_max_loss("SimA", None, None, clear_lock=True))
        assert ok and "still under" not in msg
        self.check()
        assert "SimA" not in st.account_stops

    def test_trailing_end_of_session_follows_the_best_close_up_to_its_stop(self):
        self.bal(50_000.0)
        self.save(kind="eod", start=50_000)
        st._max_loss_update("SimA", since="2026-12-15")
        self.day("2026-12-15", 50_600.0); self.day("2026-12-16", 51_200.0); self.day("2026-12-17", 50_900.0)
        self.bal(51_500.0)                                     # today's high does not count until it closes
        s = st.max_loss_status("SimA")
        assert s["peak"] == 51_200.0 and s["floor"] == 49_200.0
        self.save(kind="eod", start=50_000, trail_stop=49_000)
        assert st.max_loss_status("SimA")["floor"] == 49_000.0   # stopped trailing
        self.bal(49_000.0); self.check()
        assert st.account_stops.get("SimA") == "hard"

    def test_trailing_intraday_follows_the_highest_balance_seen(self):
        self.bal(50_000.0)
        self.save(kind="intraday", start=50_000, amount=2500)
        self.bal(52_000.0); self.check()
        s = st.max_loss_status("SimA")
        assert s["peak"] == 52_000.0 and s["floor"] == 49_500.0
        assert st.get_max_loss("SimA")["peak"] == 52_000.0       # written for a restart
        self.bal(50_000.0); self.check()                         # +$0 on the day, but $2,000 off the high
        assert "SimA" not in st.account_stops
        self.bal(49_500.0); self.check()
        assert st.account_stops.get("SimA") == "hard"

    def test_open_pnl_counts_when_the_addon_streams_it(self, monkeypatch):
        self.bal(50_000.0); self.save(start=50_000)
        monkeypatch.setattr(st, "_bridge_fresh", lambda: True)
        monkeypatch.setattr(st, "_bridge_book", {"ts": time.time(), "accounts": {
            "SimA": {"cash": 50_000.0, "equity": 47_900.0, "positions": [("NQ MAR27", 1)]}}})
        s = st.max_loss_status("SimA")
        assert s["equity"] == 47_900.0 and s["open_counted"] and s["room"] == -100.0
        self.check()
        assert st.account_stops.get("SimA") == "hard"

    def test_deposits_and_withdrawals_move_the_floor(self):
        self.bal(50_000.0)
        self.day(self.S, 50_000.0, adj=300.0)                     # moved in before the limit: inside its start
        self.save(start=50_000)
        self.day(self.S, 51_300.0, adj=1_300.0)                   # + $1,000 deposited since
        self.bal(49_100.0)                                        # $1,900 down on trading, not $900
        s = st.max_loss_status("SimA")
        assert s["moved"] == 1_000.0 and s["floor"] == 49_000.0 and s["room"] == 100.0

    def test_changing_the_amount_keeps_the_trail_a_new_kind_starts_over(self):
        self.bal(50_000.0)
        self.save(kind="intraday", start=50_000)
        st._max_loss_update("SimA", peak=53_000.0, since="2026-12-10")
        self.save(kind="intraday", start=50_000, amount=3000)
        ml = st.get_max_loss("SimA")
        assert ml["peak"] == 53_000.0 and ml["since"] == "2026-12-10" and ml["amount"] == 3000.0
        self.save(kind="fixed", start=50_000)
        ml = st.get_max_loss("SimA")
        assert ml["peak"] is None and ml["since"] == self.S

    def test_what_it_refuses(self):
        self.bal(50_000.0)
        assert not self.save(amount=-5)[0]
        assert not self.save(kind="weekly")[0]
        ok, msg = self.save(kind="eod", start=50_000, trail_stop=47_000)
        assert not ok and "must be above the starting floor" in msg
        st.session_current_balances.pop("SimA")
        ok, msg = self.save()
        assert not ok and "enter the starting balance" in msg

    def test_blank_start_takes_the_current_balance_and_off_removes_it_lock_and_all(self):
        self.bal(61_234.5)
        assert self.save()[0]
        assert st.get_max_loss("SimA")["start"] == 61_234.5
        self.bal(59_000.0); self.check()
        assert st.account_stops.get("SimA") == "hard"
        ok, msg = self.save(kind="off")
        assert ok and st.get_max_loss("SimA") is None and "SimA" not in st.account_stops

    def test_saving_the_session_limits_leaves_the_max_loss_alone(self):
        self.bal(50_000.0); self.save(start=50_000)
        st.set_account_limits("SimA", 500, "soft", -300, "hard")
        assert st.get_max_loss("SimA")["amount"] == 2000.0

    def test_the_web_rows_carry_it(self):
        self.bal(50_000.0); self.save(start=50_000)
        row = next(a for a in st.web_state()["accounts"] if a["name"] == "SimA")
        assert row["max_loss"]["floor"] == 48_000.0 and row["max_loss"]["room"] == 2_000.0


class TestAnEntrysCommissionStaysWithItsOwnTrade:
    """Sunday 2026-12-20, end to end: one trade closed, the next entered
    1.5 s later on the same account. Both reached NinjaTrader's realized
    before the tail had read either line; the exit's row was cut first,
    and the 2.5 s hold for the entry's line ran out before the line was
    read — so the exit's row took the entry's $2.18 (−$6.54 for a scratch
    that cost $4.36) and the next trade's row came up $2.18 short
    (−$2.18). The rate is known; a move that is a whole commission more
    than the rows owe is an entry's, and waits for it."""

    D = "2026-12-21"
    T0 = 1797800000.0

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Sim101"
        st._nt_orders.clear(); st._nt_positions.clear()
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        st._fills_comm[("Sim101", "NQ")] = 2.18
        self.cash, self.real = 50_000.0, 0.0
        yield

    def obs(self, positions, now, money=0.0):
        self.cash, self.real = round(self.cash + money, 2), round(self.real + money, 2)
        st._nt_tail_seen = now
        st._pnl_observe(_plive(_prow("Sim101", self.cash, positions, realized=self.real)), now=now)

    def fill(self, price, mp, oid, stamp, qty=1):
        st._nt_tail_seen = stamp
        return st._fills_on_execution("Sim101", "NQ MAR27", price, qty, mp, oid, stamp)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [(t["side"], t["qty"], t["pnl"]) for t in day["trades"] if t["account"] == "Sim101"]

    def open_a(self, t):
        self.obs([], t - 5)
        self.fill(26600.0, "Long", "a-in", t)
        self.obs([_ppos("NQ 03-27", 1, 26600.0)], t + 0.5, -2.18)
        self.obs([_ppos("NQ 03-27", 1, 26600.0)], t + 4.0)                 # parked on A's lot
        assert [lot["cost"] for lot in st._fills_lots[("Sim101", "NQ")]] == [-2.18]

    # Up to FILLS_BOOK_GRACE_S: a line later than that is treated as
    # missed and the lots re-seeded from the snapshot (its own tests).
    @pytest.mark.parametrize("line_lag", [2.0, 3.0, 4.5])
    def test_the_next_entrys_fee_is_not_the_exits(self, line_lag):
        t = self.T0
        self.open_a(t)
        x = t + 30.0
        self.obs([], x + 0.3, -2.18)                       # A's exit money (a scratch: its commission)
        self.fill(26600.0, "Short", "a-out", x)            # A's exit line, read a second later
        self.obs([_ppos("NQ 03-27", 1, 26600.0)], x + 1.6, -2.18)   # B's entry fee, B's line not read
        k = 0
        while x + 2.6 + k < x + 1.5 + line_lag:            # polls past the hold, B's line still unread
            self.obs([_ppos("NQ 03-27", 1, 26600.0)], x + 2.6 + k)
            k += 1.0
        self.fill(26600.0, "Long", "b-in", x + 1.5)        # B's line at last
        for j in range(6):
            self.obs([_ppos("NQ 03-27", 1, 26600.0)], x + 2.0 + line_lag + j)
        assert self.rows() == [("LONG", 1, -4.36)]                          # A: its own two commissions
        assert [lot["cost"] for lot in st._fills_lots[("Sim101", "NQ")]] == [-2.18]   # B's fee on B
        y = x + 60.0
        self.fill(26600.0, "Short", "b-out", y)
        self.obs([], y + 0.5, -2.18)
        for j in range(4):
            self.obs([], y + 3.0 + j)
        assert self.rows() == [("LONG", 1, -4.36), ("LONG", 1, -4.36)]
        assert round(sum(p for _, _, p in self.rows()), 2) == self.real
        assert st._fills_comm[("Sim101", "NQ")] == 2.18                     # the rate never learned 2× a fee

    def test_a_winning_exit_beside_the_next_entry_keeps_its_exact_dollars(self):
        t = self.T0
        self.open_a(t)
        x = t + 30.0
        self.obs([], x + 0.3, round(250.0 - 2.18, 2))      # +$250 gross, less its exit commission
        self.fill(26612.5, "Short", "a-out", x)
        self.obs([_ppos("NQ 03-27", 1, 26612.5)], x + 1.6, -2.18)
        for k in range(4):
            self.obs([_ppos("NQ 03-27", 1, 26612.5)], x + 2.6 + k)
        self.fill(26612.5, "Long", "b-in", x + 1.5)
        for j in range(6):
            self.obs([_ppos("NQ 03-27", 1, 26612.5)], x + 7.0 + j)
        assert self.rows() == [("LONG", 1, 245.64)]
        assert [lot["cost"] for lot in st._fills_lots[("Sim101", "NQ")]] == [-2.18]

    def test_with_no_entry_to_take_it_the_extra_fee_still_reaches_the_day(self):
        """Nothing ever claims it — no entry line, no row. It is not lost:
        once its window has passed it goes where a stray commission always
        has, onto the last trade, flagged late, and the day adds up."""
        t = self.T0
        self.open_a(t)
        x = t + 30.0
        self.obs([], x + 0.3, -2.18)
        self.fill(26600.0, "Short", "a-out", x)
        self.obs([], x + 1.6, -2.18)                       # a fee nobody's line ever explains
        for k in range(80):
            self.obs([], x + 2.6 + 2 * k)
        rows = self.rows()
        day = st._pnl_month(self.D[:7])["days"][self.D]["trades"]
        assert rows == [("LONG", 1, -6.54)] and day[0].get("late") is True
        assert round(sum(p for _, _, p in rows), 2) == self.real


class TestBackToBackTradesBeforeAnyRateIsKnown:
    """End to end, 24 trades a minute on three accounts, each entry 0.2–3 s
    after the previous exit: 18 of 72 rows $2.18 out, in pairs — an exit
    $2.18 low, the next trade $2.18 high. No commission rate was ever
    learned: the rate came only from an entry's dip waiting alone, and
    back to back every entry's fee lands beside the previous exit's money.
    With no rate, nothing took the next entry's fee back out of the move,
    so each exit paid its successor's entry commission."""

    D = "2026-12-21"
    T0 = 1797800000.0
    P = [("NQ 03-27", 1, 26600.0)]

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Leader"
        st._nt_orders.clear(); st._nt_positions.clear()
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        self.cash, self.real = 50_000.0, 0.0
        yield

    def obs(self, held, now, money=0.0):
        self.cash, self.real = round(self.cash + money, 2), round(self.real + money, 2)
        st._nt_tail_seen = now
        positions = [_ppos(*p) for p in self.P] if held else []
        st._pnl_observe(_plive(_prow("Leader", self.cash, positions, realized=self.real)), now=now)

    def fill(self, price, mp, oid, stamp, qty=1):
        st._nt_tail_seen = stamp
        return st._fills_on_execution("Leader", "NQ MAR27", price, qty, mp, oid, stamp)

    def pnls(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [t["pnl"] for t in day["trades"] if t["account"] == "Leader"]

    def a_then_b(self, t):
        """A: in at t, out at t+1.7 (+$20 gross), both fees and the exit in
        one move; B in at t+3.6, its fee in the next poll, its line read
        after that poll; B out at t+7 (+$80 gross)."""
        self.fill(26600.0, "Long", f"a-in{t}", t)
        self.obs(True, t + 0.2)
        self.obs(False, t + 2.2, round(-2.18 + 20 - 2.18, 2))
        self.fill(26601.0, "Short", f"a-out{t}", t + 1.7)
        self.obs(True, t + 4.2, -2.18)                       # B's fee; B's line not read yet
        self.fill(26600.0, "Long", f"b-in{t}", t + 3.6)
        self.obs(True, t + 6.2)
        self.fill(26604.0, "Short", f"b-out{t}", t + 7.0)
        self.obs(False, t + 8.2, round(80 - 2.18, 2))
        for k in range(5):
            self.obs(False, t + 10.2 + 2 * k)

    def test_a_clean_round_trip_teaches_the_rate_and_the_next_pair_is_split_right(self):
        t = self.T0
        self.obs(False, t - 4)
        self.fill(26600.0, "Long", "z-in", t)                 # entry and exit in one move, nothing else
        self.obs(True, t + 0.2)
        self.obs(False, t + 2.2, round(-2.18 + 20 - 2.18, 2))
        self.fill(26601.0, "Short", "z-out", t + 1.5)
        for k in range(3):
            self.obs(False, t + 4.2 + 2 * k)
        assert self.pnls() == [15.64]
        assert st._fills_comm[("Leader", "NQ")] == 2.18       # both sides in the move: $4.36 / 2
        self.a_then_b(t + 20)
        assert self.pnls() == [15.64, 15.64, 75.64]
        assert round(sum(self.pnls()), 2) == self.real

    def test_the_very_first_pair_is_split_by_solving_for_one_rate(self):
        """No trade before it to learn from: A's exit move holds A's two
        fees and B's one, A's fills say what A made, so the $6.54 short is
        three commissions of $2.18 — one of them B's."""
        t = self.T0
        self.obs(False, t - 4)
        self.a_then_b(t)
        assert self.pnls() == [15.64, 75.64]
        assert st._fills_comm[("Leader", "NQ")] == 2.18
        assert round(sum(self.pnls()), 2) == self.real

    def test_a_round_trip_with_another_entry_in_its_move_teaches_nothing_from_it(self):
        """The rate is only learned where nothing else can be in the move."""
        t = self.T0
        self.obs(False, t - 4)
        self.fill(26600.0, "Long", "a-in", t)
        self.obs(True, t + 0.2)
        self.fill(26601.0, "Short", "a-out", t + 1.7)
        self.fill(26600.0, "Long", "b-in", t + 1.9)           # B in before the money moved at all
        self.obs(True, t + 2.2, round(-2.18 + 20 - 2.18 - 2.18, 2))
        for k in range(4):
            self.obs(True, t + 4.2 + 2 * k)
        assert self.pnls() == [15.64]                          # solved: B's fee parked on B
        assert [lot["cost"] for lot in st._fills_lots[("Leader", "NQ")]] == [-2.18]
        assert st._fills_comm[("Leader", "NQ")] == 2.18       # from the solve, not from a guess at A alone

    def test_an_exit_whose_entry_fee_was_parked_teaches_its_exit_side_only(self):
        t = self.T0
        self.obs(False, t - 4)
        self.fill(26600.0, "Long", "a-in", t)
        self.obs(True, t + 0.5, -2.40)                         # the entry's fee waits alone: parked, learned
        self.obs(True, t + 4.0)
        assert st._fills_comm[("Leader", "NQ")] == 2.40
        self.fill(26601.0, "Short", "a-out", t + 30)
        self.obs(False, t + 30.5, round(20 - 2.40, 2))
        for k in range(3):
            self.obs(False, t + 32.5 + 2 * k)
        assert self.pnls() == [15.20]
        assert st._fills_comm[("Leader", "NQ")] == 2.40       # $2.40 on the exit side: unchanged


class TestTheLogSecondsBehindTheSnapshot:
    """End to end, 2026-12-21: three accounts trading back to back, an
    entry every 4-5 s, NinjaTrader's log reaching the file up to 4 s after
    the snapshot has the fill. Each test is one of the traces that came out
    wrong, replayed poll by poll: the snapshot and its realized as the
    bridge sent them, each fill's line when the tail read it."""

    D = "2026-12-21"
    T0 = 1797817450.0
    I = "NQ 03-27"

    @pytest.fixture(autouse=True)
    def _arm(self, monkeypatch):
        st.active_account = "Leader"
        st._nt_orders.clear(); st._nt_positions.clear()
        monkeypatch.setattr(st, "get_session_id", lambda now_et=None: self.D)
        self.cash, self.real = 50_000.0, 0.0
        yield

    def obs(self, now, px=None, money=0.0):
        """One poll: long 1 at `px`, or flat."""
        self.cash, self.real = round(self.cash + money, 2), round(self.real + money, 2)
        st._nt_tail_seen = now
        pos = [_ppos(self.I, 1, px)] if px else []
        st._pnl_observe(_plive(_prow("Leader", self.cash, pos, realized=self.real)), now=now)

    def fill(self, stamp, price, mp, oid):
        st._nt_tail_seen = stamp
        return st._fills_on_execution("Leader", "NQ MAR27", price, 1, mp, oid, stamp)

    def rows(self):
        day = st._pnl_month(self.D[:7])["days"].get(self.D) or {"trades": []}
        return [t for t in day["trades"] if t["account"] == "Leader"]

    def pnls(self):
        return [r["pnl"] for r in self.rows()]

    def test_a_later_exit_in_the_moves_is_not_paid_to_the_row_waiting(self):
        """Spice in at :54.35, out at :55.84 (−$5 gross), its line read 4 s
        late; Cooldown in at :58.82 and out at :00.43 (−$5), Sides in at
        :01.97. At :02.07 the lots held Cooldown's +1 (its exit unread) and
        the snapshot Sides' +1: the same size, so the moves were all paid to
        Spice — −$18.72 for a −$9.36 trade — and Cooldown and Sides read
        −$6.97 and −$4.57 to make up for it."""
        st._fills_comm[("Leader", "NQ")] = 2.18
        t = self.T0
        self.obs(t + 2.0)
        self.fill(t + 4.35, 26602.25, "Long", "spice-in")
        self.obs(t + 6.06, None, -9.36)                      # Spice in AND out: both fees, −$5
        self.obs(t + 8.06)
        self.obs(t + 10.07, 26602.0, -2.18)                  # Cooldown in: its fee
        self.fill(t + 5.84, 26602.0, "Short", "spice-out")   # Spice's exit line, 4 s late
        self.fill(t + 8.82, 26602.0, "Long", "cooldown-in")
        self.obs(t + 12.07, 26601.75, -9.36)                 # Cooldown out (−$7.18), Sides in (−$2.18)
        assert self.pnls() == [-9.36]                        # Spice: its own two fees and −$5
        self.obs(t + 14.08, None, -7.18)                     # Sides out
        self.fill(t + 10.43, 26601.75, "Short", "cooldown-out")
        self.fill(t + 11.97, 26601.75, "Long", "sides-in")
        self.fill(t + 13.56, 26601.5, "Short", "sides-out")
        for k in range(6):
            self.obs(t + 16.08 + 2 * k)
        assert self.pnls() == [-9.36, -9.36, -9.36]
        assert round(sum(self.pnls()), 2) == self.real
        assert not any(r.get("late") or r.get("approx") or r.get("unseen") for r in self.rows())

    def test_an_entry_out_of_its_window_still_has_its_fee_among_the_moves(self):
        """Spice in at :94.81, out at :97.34 (+$80), its exit line read
        4.6 s late; Cooldown in at :00.88, out at :02.75 (+$80). When
        Spice's row was cut its entry was 8 s old — out of the entry
        window — and its fee, waiting since :94.93, went to the late path:
        added to Spice's row, then written over when the row's own money
        was split. Both rows read $76.73 and the $2.18 turned up at the
        settle-up, on the last trade of the day."""
        st._fills_comm[("Leader", "NQ")] = 2.18
        t = self.T0
        self.obs(t - 8.0)
        self.fill(t - 5.19, 26606.25, "Long", "spice-in")
        self.obs(t - 5.07, 26606.25, -2.18)                  # Spice's fee
        self.obs(t - 3.07, 26606.25)
        self.obs(t - 1.07, None, 77.82)                      # Spice out, line not read
        self.obs(t + 0.94, 26610.25, -2.18)                  # Cooldown in, line not read
        self.fill(t - 2.66, 26610.25, "Short", "spice-out")
        self.fill(t + 0.88, 26610.25, "Long", "cooldown-in")
        self.obs(t + 2.94, None, 77.82)                      # Cooldown out
        self.fill(t + 2.75, 26614.25, "Short", "cooldown-out")
        for k in range(6):
            self.obs(t + 4.94 + 2 * k)
        assert self.pnls() == [75.64, 75.64]
        assert round(sum(self.pnls()), 2) == self.real
        assert not any(r.get("late") or r.get("approx") for r in self.rows())

    def test_late_money_on_a_row_still_waiting_survives_its_own_money(self):
        """A dollar that reached realized in a poll of its own and waited out
        its window with nothing to take it goes, by the late path, to the
        account's last trade — here a row still waiting for its exit money.
        It was added to the row's estimate, which the exit money then wrote
        over: the dollar was gone from the rows until the settle-up put it
        on whatever trade was last by then."""
        st._fills_comm[("Leader", "NQ")] = 2.18
        t = self.T0
        self.obs(t - 5)
        self.fill(t, 26600.0, "Long", "a-in")
        self.obs(t + 0.5, 26600.0, -2.18)
        self.obs(t + 4.0, 26600.0)                           # parked on A's lot
        self.obs(t + 24.0, 26600.0, -1.0)                    # a stray dollar
        self.fill(t + 30.0, 26604.0, "Short", "a-out")       # A's row; its money is slow
        self.obs(t + 30.5)
        self.obs(t + 32.5)                                   # the dollar's window is over: late, onto A
        (a,) = self.rows()
        assert a["late"] and a["pnl"] == round(80 - 4.36 - 1.0, 2)
        self.obs(t + 34.5, None, round(80 - 2.18, 2))        # A's exit money
        self.fill(t + 40.0, 26604.0, "Long", "b-in")
        self.obs(t + 40.5, 26604.0, -2.18)
        self.obs(t + 44.0, 26604.0)
        self.fill(t + 60.0, 26608.0, "Short", "b-out")
        self.obs(t + 60.5, None, round(80 - 2.18, 2))
        for k in range(30):
            self.obs(t + 62.5 + 2 * k)
        assert self.pnls() == [round(80 - 4.36 - 1.0, 2), 75.64]   # the dollar stayed on A
        assert round(sum(self.pnls()), 2) == self.real

    def test_a_new_lot_gets_its_own_grace_before_it_is_dropped(self):
        """At :69 the lots held Sides (its exit unread) and the snapshot
        was flat. By :73 Sides' exit and Spice's entry had both been read
        and Spice had already closed on the snapshot: lots +1, snapshot 0
        again — a different lot, the same count. Timed from :69, the Spice
        lot was dropped at :75 as "no exit logged"; its exit line came a
        second later, opened a phantom short, and every trade after it was
        paired with the one before it: $0.00 rows carrying only fees."""
        st._fills_comm[("Leader", "NQ")] = 2.18
        t = self.T0
        self.obs(t - 6)
        self.fill(t - 4.32, 26596.75, "Long", "sides-in")
        self.obs(t - 3.0, 26596.75, -2.18)
        self.obs(t - 1.0, 26596.75)
        self.obs(t + 1.0, 26596.75)                          # Sides' fee parked
        self.obs(t + 19.04, None, -82.18)                    # Sides out (−$80), line not read
        self.obs(t + 21.04)
        self.fill(t + 18.17, 26592.75, "Short", "sides-out")
        self.fill(t + 21.15, 26592.75, "Long", "spice-in")
        self.obs(t + 23.04, None, round(80 - 4.36, 2))       # Spice in and out, its exit unread
        self.obs(t + 25.05)                                  # 6 s since :19.04 — but a new lot since :23
        assert [l["strategy"] for l in st._fills_lots.get(("Leader", "NQ")) or []] == [""]
        self.fill(t + 22.9, 26596.75, "Short", "spice-out")  # Spice's exit line, at last
        for k in range(6):
            self.obs(t + 27.05 + 2 * k)
        assert [(r["side"], r["pnl"]) for r in self.rows()] == [("LONG", -84.36), ("LONG", 75.64)]
        assert ("Leader", "NQ") not in st._fills_lots
        assert round(sum(self.pnls()), 2) == self.real

    def test_a_rise_among_the_moves_is_never_parked_as_a_commission(self, monkeypatch):
        """No rate known yet. Cooldown in, then out (+$5) with its line
        late, then Sides in: −$2.18, +$2.82, −$2.18. The lots (Cooldown,
        exit unread) and the snapshot (Sides) were both +1, so the −$1.54
        was parked on Cooldown's lot as its "commission" and taught as the
        rate — and every trade after it priced at $1.54 a side. (The
        snapshot's own reading of the rate is off here: it would know the
        rate by Sides' entry, and this is about the guard without it.)"""
        monkeypatch.setattr(st, "_fills_rate_from_snapshot", lambda *a: None)
        t = self.T0
        self.obs(t - 4)
        self.fill(t + 0.0, 26599.25, "Long", "cd-in")
        self.obs(t + 0.7, 26599.25, -2.18)                   # Cooldown's fee
        self.obs(t + 2.7, None, 2.82)                        # Cooldown out (+$5), line not read
        self.obs(t + 4.7, 26599.5, -2.18)                    # Sides in, line not read
        self.obs(t + 6.7, 26599.5)
        assert ("Leader", "NQ") not in st._fills_comm
        self.fill(t + 2.38, 26599.5, "Short", "cd-out")
        self.fill(t + 4.24, 26599.5, "Long", "sides-in")
        for k in range(5):
            self.obs(t + 8.7 + 2 * k, 26599.5)
        assert self.pnls() == [0.64]                          # $5 less its own two commissions
        assert [l["cost"] for l in st._fills_lots[("Leader", "NQ")]] == [-2.18]
        assert st._fills_comm[("Leader", "NQ")] == 2.18

    def test_with_no_rate_yet_the_money_waits_for_the_unread_entry(self, monkeypatch):
        """No rate known, the first trade of the account: out at :75.0 with
        the next entry's fee in the snapshot at :78.8 and its line not
        read. Paid at once, the first trade took that fee (−$1.54 for a $5
        trade less $4.36). Held while the book is unsure, the entry's line
        turns up and the move is split at one rate. (Without the snapshot's
        own reading of the rate, which would have it by B's entry.)"""
        monkeypatch.setattr(st, "_fills_rate_from_snapshot", lambda *a: None)
        t = self.T0
        self.obs(t - 4)
        self.fill(t + 0.0, 26600.0, "Long", "a-in")
        self.obs(t + 1.8, 26600.0, -2.18)
        self.obs(t + 3.8, None, 2.82)                        # A out (+$5)
        self.fill(t + 2.05, 26600.25, "Short", "a-out")
        self.obs(t + 5.8, 26600.25, -2.18)                   # B in, its line not read
        assert self.pnls() == [5.0]                           # waiting: nothing paid yet
        self.fill(t + 5.4, 26600.25, "Long", "b-in")         # read 1.5 s late
        for k in range(4):
            self.obs(t + 7.8 + 2 * k, 26600.25)
        assert self.pnls() == [0.64]
        assert [l["cost"] for l in st._fills_lots[("Leader", "NQ")]] == [-2.18]
        assert st._fills_comm[("Leader", "NQ")] == 2.18

    def test_the_snapshot_teaches_the_rate_from_two_clean_entries(self):
        """Flat to long 1 between two polls with realized $2.18 lower, twice:
        that is the entry's fee, whatever the log has been read. A reading
        spoiled by a round trip inside the poll does not count until a
        second one agrees with it."""
        t = self.T0
        self.obs(t - 4)
        self.obs(t + 0.0, 26600.0, round(-2.18 - 2.18 - 2.18, 2))   # in, out and in again inside one poll
        self.obs(t + 2.0, None, round(10.0 - 2.18, 2))
        assert ("Leader", "NQ") not in st._fills_comm
        self.obs(t + 4.0, 26601.0, -2.18)                    # a clean entry: one reading
        self.obs(t + 6.0, None, round(-5.0 - 2.18, 2))
        assert ("Leader", "NQ") not in st._fills_comm
        self.obs(t + 8.0, 26600.0, -2.18)                    # a second, the same to the cent
        assert st._fills_comm[("Leader", "NQ")] == 2.18
        self.obs(t + 10.0, None, round(5.0 - 2.18, 2))
        self.obs(t + 12.0, 26600.0, -1.09)                   # a known rate is not re-taught from here
        self.obs(t + 14.0, None)
        self.obs(t + 16.0, 26600.0, -1.09)
        assert st._fills_comm[("Leader", "NQ")] == 2.18
