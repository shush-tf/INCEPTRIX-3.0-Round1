"""Standalone unit tests for engine/scorer.py (Phase 2: B1, B2, B3 + strict causality)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine import scorer


BASE_EPOCH = int(datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp())


def _make_tx_df(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    defaults = {
        "tx_id": None,
        "t": BASE_EPOCH,
        "sender_id": "ACC_S",
        "receiver_id": "ACC_R",
        "amount_inr": 1000.0,
        "rail": "UPI_P2P",
        "status": "COMPLETED",
    }
    for col, val in defaults.items():
        if col not in df.columns:
            df[col] = val
    df["tx_id"] = [f"TX_{k:04d}" if pd.isna(v) or v is None else str(v) for k, v in enumerate(df["tx_id"])]
    return df.sort_values(["t", "tx_id"], kind="stable").reset_index(drop=True)


def _make_tel_df(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for col, default in (("device_hash", "DEV_1"), ("is_new_beneficiary", 0), ("session_rat_flag", 0)):
        if col not in df.columns:
            df[col] = default
    return df


def _base_features(**overrides) -> dict:
    f = {
        "inflow_24h_inr": 40_000.0,
        "outflow_24h_inr": 38_000.0,
        "pass_through_ratio": 0.95,
        "rapid_new_ben_forward_share": 0.0,
        "asymmetry": 0.02,
        "in_degree_24h": 4,
        "out_degree_24h": 2,
        "dwell_time_median_sec": 7200,
        "n_dwell_valid": 2,
        "interarrival_burstiness": -0.1,
        "dormancy_days": 1.0,
        "night_share": 0.0,
        "new_counterparty_share": 0.10,
        "repeat_counterparty_ratio_30d": 0.75,
        "velocity_ratio": 2.0,
        "p2m_in_share": 0.0,
        "micro_test_flag": 0,
        "device_share_count": 1,
        "rat_session_share": 0.0,
        "new_beneficiary_share": 0.15,
        "is_merchant": 0,
        "is_salary": 0,
        "account_age_days": 365.0,
        "segment_floor_inr": 2000.0,
        "cycle_count": 0,
        "scatter_gather_count": 0,
        "taint_share_30d": 0.25,
        "ppr_exposure": 0.20,
    }
    f.update(overrides)
    return f


# ---------------------------------------------------------------------------
# B1: Sleeper dormancy (>= 14d), micro-test (<= Rs 100 + drain), cycle flag parsing
# ---------------------------------------------------------------------------
def test_b1_sleeper_14d_inbound_micro_test_and_drain():
    """14-day dormant account receiving Rs 50/100 micro-test + Rs 15k drain triggers sleeper & micro_test."""
    cut = BASE_EPOCH
    tx = _make_tx_df([
        # Prior activity 15 days ago (dormant >= 14d)
        {"tx_id": "T0", "t": cut - 15 * 86400 - 3600, "sender_id": "ACC_OLD", "receiver_id": "ACC_MULE", "amount_inr": 500.0},
        # Wakeup inbound micro-test <= Rs 100
        {"tx_id": "T1", "t": cut - 300, "sender_id": "ACC_OP", "receiver_id": "ACC_MULE", "amount_inr": 50.0},
        # Drain >= max(10000, 10*amt) within 24h
        {"tx_id": "T2", "t": cut, "sender_id": "ACC_MULE", "receiver_id": "ACC_EXIT", "amount_inr": 15_000.0},
    ])
    tel = _make_tel_df([
        {"tx_id": "T0", "is_new_beneficiary": 0},
        {"tx_id": "T1", "is_new_beneficiary": 1},
        {"tx_id": "T2", "is_new_beneficiary": 1},
    ])
    ix = scorer.Index(tx, tel, {"ACC_MULE"})
    meta = {"type": "SAVINGS", "open_epoch": cut - 120 * 86400}

    f = scorer.compute_features("ACC_MULE", cut, ix, meta)
    f.update(cycle_count=0, scatter_gather_count=0, taint_share_30d=0.6, ppr_exposure=0.3)

    assert f["dormancy_days"] >= 14.0
    assert f["micro_test_flag"] == 1

    sig = scorer.signal_probs(f)
    assert sig["sleeper_wakeup"] == pytest.approx(0.7)
    assert sig["micro_test"] == pytest.approx(0.99)


def test_b1_outbound_micro_test_same_beneficiary_vs_different_beneficiary():
    """Outbound <= Rs 100 micro-test triggers only when drain goes to the SAME beneficiary."""
    cut = BASE_EPOCH
    tx_same = _make_tx_df([
        {"tx_id": "T1", "t": cut - 600, "sender_id": "ACC_M", "receiver_id": "ACC_BEN", "amount_inr": 100.0},
        {"tx_id": "T2", "t": cut, "sender_id": "ACC_M", "receiver_id": "ACC_BEN", "amount_inr": 12_000.0},
    ])
    ix_same = scorer.Index(tx_same, None, {"ACC_M"})
    f_same = scorer.compute_features("ACC_M", cut, ix_same, {"type": "SAVINGS", "open_epoch": cut - 60 * 86400})
    assert f_same["micro_test_flag"] == 1

    # Different beneficiary outbound micro-test (e.g., coffee + NEFT) must NOT fire micro_test_flag
    tx_diff = _make_tx_df([
        {"tx_id": "T0", "t": cut - 3 * 86400, "sender_id": "ACC_M", "receiver_id": "ACC_X", "amount_inr": 400.0},
        {"tx_id": "T1", "t": cut - 600, "sender_id": "ACC_M", "receiver_id": "ACC_SHOP", "amount_inr": 80.0},
        {"tx_id": "T2", "t": cut, "sender_id": "ACC_M", "receiver_id": "ACC_RENT", "amount_inr": 12_000.0},
    ])
    ix_diff = scorer.Index(tx_diff, None, {"ACC_M"})
    f_diff = scorer.compute_features("ACC_M", cut, ix_diff, {"type": "SAVINGS", "open_epoch": cut - 60 * 86400})
    assert f_diff["micro_test_flag"] == 0


def test_b1_micro_test_strictly_causal():
    """Drain occurring strictly after cut (t > cut) must NOT trigger micro_test_flag at cut."""
    cut = BASE_EPOCH
    tx = _make_tx_df([
        {"tx_id": "T1", "t": cut - 100, "sender_id": "ACC_OP", "receiver_id": "ACC_M", "amount_inr": 1.0},
        {"tx_id": "T2", "t": cut + 60, "sender_id": "ACC_M", "receiver_id": "ACC_EXIT", "amount_inr": 50_000.0},
    ])
    ix = scorer.Index(tx, None, {"ACC_M"})
    f = scorer.compute_features("ACC_M", cut, ix, {"type": "SAVINGS", "open_epoch": cut - 60 * 86400})
    assert f["micro_test_flag"] == 0


def test_b1_cycle_flag_string_parsing():
    """ring_context parses account IDs directly from CAUSAL_CYCLE_kHOP:A->B->C->A strings."""
    rings = [
        {
            "ring_id": "RING_CYC",
            "typology": "CYCLE",
            "accounts": ["ACC_1", "ACC_2", "ACC_3", "ACC_OUTSIDE"],
            "banks": ["BANK_A", "BANK_B"],
            "edges": [
                # Even if an extra edge makes ACC_1 appear non-RELAY or mixed, flag parsing credits it directly
                {"tx_id": "E1", "timestamp_iso": "2026-12-01T10:00:00Z", "sender_id": "ACC_1", "receiver_id": "ACC_2", "amount_inr": 50000},
                {"tx_id": "E2", "timestamp_iso": "2026-12-01T10:10:00Z", "sender_id": "ACC_2", "receiver_id": "ACC_3", "amount_inr": 48000},
                {"tx_id": "E3", "timestamp_iso": "2026-12-01T10:20:00Z", "sender_id": "ACC_3", "receiver_id": "ACC_1", "amount_inr": 47000},
                {"tx_id": "E4", "timestamp_iso": "2026-12-01T10:25:00Z", "sender_id": "ACC_3", "receiver_id": "ACC_OUTSIDE", "amount_inr": 1000},
            ],
            "cycle_flags": ["CAUSAL_CYCLE_3HOP:ACC_1->ACC_2->ACC_3->ACC_1"],
        }
    ]
    ctx = scorer.ring_context(rings)
    assert ctx["ACC_1"]["cycle_count"] == 1
    assert ctx["ACC_2"]["cycle_count"] == 1
    assert ctx["ACC_3"]["cycle_count"] == 1
    assert ctx["ACC_OUTSIDE"]["cycle_count"] == 0


# ---------------------------------------------------------------------------
# B2: Strictly causal short-horizon relay feature (rapid_new_ben_forward_share)
# ---------------------------------------------------------------------------
def test_b2_camouflaged_mule_triggers_rapid_new_ben_forward_share():
    """Camouflaged mule mixing benign everyday spending + 1h forwarding to new beneficiary triggers B2."""
    cut = BASE_EPOCH
    tx = _make_tx_df([
        # Established benign counterparty history (> 24h before cut)
        {"tx_id": "B0", "t": cut - 10 * 86400, "sender_id": "ACC_CAMO", "receiver_id": "ACC_GROCERY", "amount_inr": 600.0},
        {"tx_id": "B1", "t": cut - 5 * 86400, "sender_id": "ACC_FRIEND", "receiver_id": "ACC_CAMO", "amount_inr": 500.0},
        # Recent small benign credits & spending inside 72h (camouflage)
        {"tx_id": "B2", "t": cut - 40 * 3600, "sender_id": "ACC_FRIEND", "receiver_id": "ACC_CAMO", "amount_inr": 400.0},
        {"tx_id": "B3", "t": cut - 30 * 3600, "sender_id": "ACC_CAMO", "receiver_id": "ACC_GROCERY", "amount_inr": 350.0},
        {"tx_id": "B4", "t": cut - 12 * 3600, "sender_id": "ACC_FRIEND", "receiver_id": "ACC_CAMO", "amount_inr": 600.0},
        {"tx_id": "B5", "t": cut - 6 * 3600, "sender_id": "ACC_CAMO", "receiver_id": "ACC_GROCERY", "amount_inr": 450.0},
        # Mule credit rapidly forwarded within 25 minutes to a NEW beneficiary (conserving 95%)
        {"tx_id": "M1", "t": cut - 1500, "sender_id": "ACC_VICTIM", "receiver_id": "ACC_CAMO", "amount_inr": 50_000.0},
        {"tx_id": "M2", "t": cut, "sender_id": "ACC_CAMO", "receiver_id": "ACC_NEW_MULE", "amount_inr": 47_500.0},
    ])
    tel = _make_tel_df([
        {"tx_id": "B0", "is_new_beneficiary": 0},
        {"tx_id": "B1", "is_new_beneficiary": 0},
        {"tx_id": "B2", "is_new_beneficiary": 0},
        {"tx_id": "B3", "is_new_beneficiary": 0},
        {"tx_id": "B4", "is_new_beneficiary": 0},
        {"tx_id": "B5", "is_new_beneficiary": 0},
        {"tx_id": "M1", "is_new_beneficiary": 1},
        {"tx_id": "M2", "is_new_beneficiary": 1},
    ])
    ix = scorer.Index(tx, tel, {"ACC_CAMO"})
    f = scorer.compute_features("ACC_CAMO", cut, ix, {"type": "SAVINGS", "open_epoch": cut - 180 * 86400})
    f.update(cycle_count=0, scatter_gather_count=0, taint_share_30d=0.5, ppr_exposure=0.3)

    # 50,000 / (50,000 + 400 + 600) = 0.9804
    assert f["rapid_new_ben_forward_share"] > 0.90
    sig = scorer.signal_probs(f)
    assert sig["rapid_new_ben_forward"] > 0.85


def test_b2_normal_spender_does_not_trigger_rapid_new_ben_forward():
    """Normal spender paying repeat counterparties or spending slowly (>1h) gets 0.0 rapid forward share."""
    cut = BASE_EPOCH
    tx = _make_tx_df([
        {"tx_id": "H0", "t": cut - 10 * 86400, "sender_id": "ACC_NORM", "receiver_id": "ACC_LANDLORD", "amount_inr": 20_000.0},
        {"tx_id": "N1", "t": cut - 10 * 3600, "sender_id": "ACC_EMPLOYER", "receiver_id": "ACC_NORM", "amount_inr": 50_000.0},
        # Pays repeat landlord 30 min later (not new beneficiary!)
        {"tx_id": "N2", "t": cut - 10 * 3600 + 1800, "sender_id": "ACC_NORM", "receiver_id": "ACC_LANDLORD", "amount_inr": 45_000.0},
        # Pays a new merchant 5 hours later (> 1h horizon)
        {"tx_id": "N3", "t": cut - 5 * 3600, "sender_id": "ACC_NORM", "receiver_id": "ACC_NEW_SHOP", "amount_inr": 2_000.0},
    ])
    tel = _make_tel_df([
        {"tx_id": "H0", "is_new_beneficiary": 0},
        {"tx_id": "N1", "is_new_beneficiary": 0},
        {"tx_id": "N2", "is_new_beneficiary": 0},
        {"tx_id": "N3", "is_new_beneficiary": 1},
    ])
    ix = scorer.Index(tx, tel, {"ACC_NORM"})
    f = scorer.compute_features("ACC_NORM", cut, ix, {"type": "SALARY", "open_epoch": cut - 300 * 86400})
    f.update(cycle_count=0, scatter_gather_count=0, taint_share_30d=0.0, ppr_exposure=0.0)

    assert f["rapid_new_ben_forward_share"] == 0.0
    sig = scorer.signal_probs(f)
    assert sig["rapid_new_ben_forward"] == 0.0


def test_b2_rapid_new_ben_forward_strictly_causal():
    """Outbound transfer after cut (t > cut) must NOT leak into rapid_new_ben_forward_share at cut."""
    cut = BASE_EPOCH
    tx = _make_tx_df([
        {"tx_id": "M1", "t": cut - 600, "sender_id": "ACC_VICTIM", "receiver_id": "ACC_M", "amount_inr": 50_000.0},
        # Happens 10 minutes AFTER cut -> must be invisible at cut
        {"tx_id": "M2", "t": cut + 600, "sender_id": "ACC_M", "receiver_id": "ACC_EXIT", "amount_inr": 48_000.0},
    ])
    tel = _make_tel_df([
        {"tx_id": "M1", "is_new_beneficiary": 1},
        {"tx_id": "M2", "is_new_beneficiary": 1},
    ])
    ix = scorer.Index(tx, tel, {"ACC_M"})
    f_before = scorer.compute_features("ACC_M", cut, ix, {"type": "SAVINGS", "open_epoch": cut - 90 * 86400})
    assert f_before["rapid_new_ben_forward_share"] == 0.0

    # Once cut advances to M2's timestamp, the signal fires cleanly
    f_after = scorer.compute_features("ACC_M", cut + 600, ix, {"type": "SAVINGS", "open_epoch": cut - 90 * 86400})
    assert f_after["rapid_new_ben_forward_share"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# B3: FAMILY_POOLER attenuation guardrail & mule non-suppression
# ---------------------------------------------------------------------------
def test_b3_family_pooler_is_attenuated():
    """Family pooler decoy (repeat counterparties, recurring modest inflows, no hard flags/cycles) is attenuated."""
    f = _base_features(
        repeat_counterparty_ratio_30d=0.80,
        new_counterparty_share=0.10,
        new_beneficiary_share=0.15,
        in_degree_24h=4,
        inflow_24h_inr=24_000.0,
        cycle_count=0,
        device_share_count=1,
        micro_test_flag=0,
        rat_session_share=0.0,
    )
    P = scorer.signal_probs(f)
    ctx = {"roles": ["RELAY"], "typologies": ["GATHER_SCATTER"]}
    raw_score = 0.80
    adj_score, notes = scorer.guardrails(f, raw_score, P, ctx)

    assert adj_score == pytest.approx(raw_score * 0.45)
    assert any("family-pooler" in n.lower() for n in notes)


def test_b3_genuine_mule_not_suppressed_by_family_pooler_guardrail():
    """Genuine mule (high new counterparties / new beneficiaries, or cycle, or hard flags) is NOT attenuated."""
    ctx = {"roles": ["RELAY"], "typologies": ["SCATTER_GATHER"]}

    # Case 1: High new_counterparty_share / new_beneficiary_share
    f_new = _base_features(
        repeat_counterparty_ratio_30d=0.60,
        new_counterparty_share=0.90,
        new_beneficiary_share=1.0,
        in_degree_24h=4,
        inflow_24h_inr=80_000.0,
    )
    score_new, notes_new = scorer.guardrails(f_new, 0.92, scorer.signal_probs(f_new), ctx)
    assert not any("family-pooler" in n.lower() for n in notes_new)

    # Case 2: Cycle membership blocks family-pooler attenuation
    f_cyc = _base_features(
        repeat_counterparty_ratio_30d=0.80,
        new_counterparty_share=0.10,
        new_beneficiary_share=0.10,
        in_degree_24h=3,
        inflow_24h_inr=30_000.0,
        cycle_count=1,
    )
    score_cyc, notes_cyc = scorer.guardrails(f_cyc, 0.92, scorer.signal_probs(f_cyc), ctx)
    assert not any("family-pooler" in n.lower() for n in notes_cyc)

    # Case 3: Hard red flag (device sharing) blocks family-pooler attenuation
    f_hard = _base_features(
        repeat_counterparty_ratio_30d=0.80,
        new_counterparty_share=0.10,
        new_beneficiary_share=0.10,
        in_degree_24h=3,
        inflow_24h_inr=30_000.0,
        device_share_count=5,
    )
    score_hard, notes_hard = scorer.guardrails(f_hard, 0.92, scorer.signal_probs(f_hard), ctx)
    assert not any("family-pooler" in n.lower() for n in notes_hard)
    assert score_hard == pytest.approx(0.92)


def test_payroll_guardrail_only_triggers_on_high_fanout_not_retail_salary():
    """Retail SALARY account in a cycle must not be attenuated as corporate payroll, while true payroll hubs are."""
    ctx = {"roles": ["RELAY"], "typologies": ["CYCLE"]}
    f_retail_salary = _base_features(
        is_salary=1,
        out_degree_24h=2,
        repeat_counterparty_ratio_30d=0.0,
        new_counterparty_share=1.0,
        new_beneficiary_share=1.0,
        cycle_count=1,
        taint_share_30d=0.80,
    )
    adj, notes = scorer.guardrails(f_retail_salary, 0.95, scorer.signal_probs(f_retail_salary), ctx)
    assert not any("payroll-like" in n.lower() for n in notes)
    assert adj == pytest.approx(0.95)

    # True corporate payroll hub
    f_corp_payroll = _base_features(
        is_salary=0,
        out_degree_24h=45,
        repeat_counterparty_ratio_30d=0.85,
        interarrival_burstiness=-0.2,
        cycle_count=0,
        new_counterparty_share=0.0,
        new_beneficiary_share=0.0,
    )
    adj_p, notes_p = scorer.guardrails(f_corp_payroll, 0.80, scorer.signal_probs(f_corp_payroll), {"roles": ["SOURCE"], "typologies": ["SCATTER_GATHER"]})
    assert any("payroll-like" in n.lower() for n in notes_p)
    assert adj_p == pytest.approx(0.80 * 0.3)


def test_propagation_skips_non_finite_and_non_positive_amounts():
    """NaN, inf, -inf, 0.0, and -10.0 amounts must be skipped cleanly in trace_taint and PPR."""
    import math
    from engine import propagation as prop

    tx = pd.DataFrame(
        [
            {"tx_id": "TX_NAN", "sender_id": "S1", "receiver_id": "R1", "amount_inr": float("nan"), "status": "COMPLETED", "t": 1000},
            {"tx_id": "TX_INF", "sender_id": "S1", "receiver_id": "R1", "amount_inr": float("inf"), "status": "COMPLETED", "t": 1001},
            {"tx_id": "TX_NINF", "sender_id": "S1", "receiver_id": "R1", "amount_inr": float("-inf"), "status": "COMPLETED", "t": 1002},
            {"tx_id": "TX_ZERO", "sender_id": "S1", "receiver_id": "R1", "amount_inr": 0.0, "status": "COMPLETED", "t": 1003},
            {"tx_id": "TX_NEG", "sender_id": "S1", "receiver_id": "R1", "amount_inr": -10.0, "status": "COMPLETED", "t": 1004},
            {"tx_id": "TX_OK", "sender_id": "S1", "receiver_id": "R2", "amount_inr": 50000.0, "status": "COMPLETED", "t": 1005},
        ]
    )

    taint = prop.trace_taint(
        tx,
        seed_tx_ids={"TX_NAN", "TX_INF", "TX_NINF", "TX_ZERO", "TX_NEG", "TX_OK"},
        opening={"S1": 20000.0, "R1": 20000.0, "R2": 20000.0},
    )
    for bad_id in ("TX_NAN", "TX_INF", "TX_NINF", "TX_ZERO", "TX_NEG"):
        assert bad_id not in taint["edge_taint"], f"{bad_id} should have been skipped"
    assert "R1" not in taint["accounts"]
    assert "R2" in taint["accounts"]
    assert math.isfinite(taint["accounts"]["R2"]["peak_haircut_inr"])
    assert taint["accounts"]["R2"]["peak_haircut_inr"] == pytest.approx(50000.0)

    ppr = prop.personalized_pagerank(tx, seed_accounts={"S1"})
    assert "R1" not in ppr
    assert "R2" in ppr and math.isfinite(ppr["R2"]) and ppr["R2"] > 0.0


def test_empty_and_single_node_propagation_and_scoring():
    """Empty transaction DataFrames and self-loop single-node graphs must not crash propagation or scorer."""
    from engine import propagation as prop

    empty_tx = pd.DataFrame(
        columns=[
            "tx_id",
            "timestamp_iso",
            "sender_id",
            "sender_bank",
            "receiver_id",
            "receiver_bank",
            "amount_inr",
            "rail",
            "status",
            "t",
        ]
    )
    empty_acc = pd.DataFrame(columns=["account_id"])

    assert prop.trace_taint(empty_tx, set(), {})["accounts"] == {}
    assert prop.personalized_pagerank(empty_tx, {"ACC_1"}) == {}
    assert prop.run_propagation([], empty_tx, empty_acc)["ppr"] == {}
    assert scorer.score_all([], empty_tx, empty_acc, None) == {
        "account_scores": {},
        "ring_scores": {},
    }

    self_tx = pd.DataFrame(
        [
            {
                "tx_id": "SL1",
                "timestamp_iso": "2026-12-01T10:00:00Z",
                "sender_id": "SELF_A",
                "sender_bank": "BANK_A",
                "receiver_id": "SELF_A",
                "receiver_bank": "BANK_A",
                "amount_inr": 50000.0,
                "rail": "IMPS",
                "status": "COMPLETED",
                "t": BASE_EPOCH,
            }
        ]
    )
    assert prop.trace_taint(self_tx, {"SL1"}, {})["accounts"] == {}
    assert prop.personalized_pagerank(self_tx, {"SELF_A"}) == {}
    assert scorer.score_all([], self_tx, empty_acc, None) == {
        "account_scores": {},
        "ring_scores": {},
    }
