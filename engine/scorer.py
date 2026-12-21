#!/usr/bin/env python3
"""
engine/scorer.py  --  Feature engineering + guilt scoring (Karthik Maurya)

    python engine/scorer.py                     # reads data/*, writes data/out_scores.json
    python -m engine.scorer --out data/out_scores.json

Pipeline
  1. strictly causal per-account features, evaluated as-of the account's last ring
     edge (t_cut): every feature only sees events with t <= t_cut  (t_past < t_scored)
  2. propagation signals from engine/propagation.py (PPR exposure, Haircut/FIFO taint)
  3. scorer
        - labels supplied by the caller  -> calibrated LightGBM + native TreeSHAP
          (LightGBM pred_contrib is exact TreeSHAP) with a chronological split
        - no labels (default)            -> Bayesian Noisy-OR  1 - prod(1 - r_i * P_i)
  4. post-scoring business guardrails (victim cap, merchant / payroll attenuation,
     multi-signal gate for TARGETED_LIEN). Output is a RECOMMENDATION, never an auto-freeze.

This file never reads data/ground_truth.csv (the --labels loader refuses that name).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import warnings
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

try:
    from engine import propagation as prop
except ImportError:                                  # python engine/scorer.py
    import propagation as prop

warnings.filterwarnings("ignore", category=FutureWarning)

SHORT_S = 24 * 3600
LONG_S = 30 * 24 * 3600
DWELL_WINDOW_S = 72 * 3600
DWELL_NONE_SEC = DWELL_WINDOW_S           # "no onward debit within 72h"
DWELL_FRAC = 0.70                         # onward flow must cover 70% of the credit
RAPID_FORWARD_S = 3600                    # 1h horizon for rapid forwarding to new beneficiaries
SLEEPER_DORMANCY_DAYS = 14.0              # aligned with engine/motifs.py (14 * 86400)
MICRO_TEST_MAX_INR = 100.0                # aligned with engine/motifs.py
MICRO_DRAIN_MIN_INR = 10000.0             # aligned with engine/motifs.py
VEL_FLOOR_INR = 1000.0
SEGMENT_FLOOR_INR = {"MERCHANT": 10_000, "CURRENT": 5_000, "SALARY": 3_000, "SAVINGS": 2_000}
DEFAULT_FLOOR_INR = 2_000
VICTIM_SOURCE_TYPOLOGIES = {"FUNNEL", "GATHER_SCATTER"}     # ring sources there are victims

BANDS = (("TARGETED_LIEN", 0.85), ("CONTEXTUAL_MFA", 0.65), ("MONITOR", 0.40))


def action_band(score: float) -> str:
    for name, lo in BANDS:
        if score >= lo:
            return name
    return "NONE"


# ---------------------------------------------------------------------------
# formatting
# ---------------------------------------------------------------------------
def fmt_dur(sec: float) -> str:
    sec = int(round(sec))
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}m {sec % 60:02d}s"
    if sec < 86400:
        return f"{sec // 3600}h {(sec % 3600) // 60:02d}m"
    return f"{sec // 86400}d {(sec % 86400) // 3600}h"


def inr(x: float) -> str:
    return f"Rs {x:,.0f}"


VALUE_FMT = {
    "pass_through_ratio": lambda v: f"{v:.0%}",
    "rapid_new_ben_forward_share": lambda v: f"{v:.0%}",
    "dwell_time_median_sec": fmt_dur,
    "ppr_exposure": lambda v: f"{v:.0%}",
    "taint_share_30d": lambda v: f"{v:.1%}",
    "new_counterparty_share": lambda v: f"{v:.0%}",
    "rat_session_share": lambda v: f"{v:.0%}",
    "interarrival_burstiness": lambda v: f"{v:+.2f}",
    "velocity_ratio": lambda v: f"{v:.1f}x",
    "dormancy_days": lambda v: f"{v:.0f} days",
    "micro_test_flag": lambda v: "yes" if v else "no",
    "cycle_count": lambda v: f"{int(v)}",
    "scatter_gather_count": lambda v: f"{int(v)}",
    "device_share_count": lambda v: f"{int(v)}",
}


def fmt_value(feature: str, v) -> str:
    try:
        return VALUE_FMT.get(feature, lambda x: f"{x:.3g}")(v)
    except Exception:
        return str(v)


# ---------------------------------------------------------------------------
# per-account transaction index (ring accounts only)
# ---------------------------------------------------------------------------
_COLS = ("t", "amt", "cp", "ok", "rail", "dev", "nb", "rat")
EMPTY = {"t": np.array([], dtype=np.int64), "amt": np.array([], dtype=float),
         "cp": np.array([], dtype=object), "ok": np.array([], dtype=bool),
         "rail": np.array([], dtype=object), "dev": np.array([], dtype=object),
         "nb": np.array([], dtype=float), "rat": np.array([], dtype=float)}


def _side(df: pd.DataFrame, key: str, cp: str) -> Dict[str, dict]:
    out = {}
    for a, g in df.groupby(key, sort=False):
        out[a] = {"t": g["t"].to_numpy(), "amt": g["amount_inr"].to_numpy(float),
                  "cp": g[cp].to_numpy(object), "ok": (g["status"] == "COMPLETED").to_numpy(),
                  "rail": g["rail"].to_numpy(object), "dev": g["device_hash"].to_numpy(object),
                  "nb": g["is_new_beneficiary"].to_numpy(float),
                  "rat": g["session_rat_flag"].to_numpy(float)}
    return out


class Index:
    def __init__(self, tx: pd.DataFrame, tel: Optional[pd.DataFrame], ring_accts: set):
        tx = tx.copy()
        if tel is not None and not tel.empty:
            keep = [c for c in ("tx_id", "device_hash", "is_new_beneficiary", "session_rat_flag")
                    if c in tel.columns]
            tx = tx.merge(tel[keep].drop_duplicates("tx_id"), on="tx_id", how="left")
        for c, default in (("device_hash", ""), ("is_new_beneficiary", 0), ("session_rat_flag", 0)):
            if c not in tx.columns:
                tx[c] = default
        tx["device_hash"] = tx["device_hash"].fillna("").astype(str)
        for c in ("is_new_beneficiary", "session_rat_flag"):
            tx[c] = pd.to_numeric(tx[c], errors="coerce").fillna(0)
        # device -> sorted first-use times of distinct sender accounts (for as-of sharing counts)
        dv = tx[tx["device_hash"] != ""].groupby(["device_hash", "sender_id"])["t"].min().reset_index()
        self.dev_users = {d: np.sort(g["t"].to_numpy()) for d, g in dv.groupby("device_hash")}
        mine_out = tx[tx["sender_id"].isin(ring_accts)]
        mine_in = tx[tx["receiver_id"].isin(ring_accts)]
        self.out = _side(mine_out, "sender_id", "receiver_id")
        self.inn = _side(mine_in, "receiver_id", "sender_id")


def _upto(side: dict, cut: int) -> dict:
    n = int(np.searchsorted(side["t"], cut, side="right"))
    return {k: v[:n] for k, v in side.items()}


# ---------------------------------------------------------------------------
# features (strictly causal)
# ---------------------------------------------------------------------------
def compute_features(acct: str, cut: int, ix: Index, meta: dict) -> dict:
    i = _upto(ix.inn.get(acct, EMPTY), cut)
    o = _upto(ix.out.get(acct, EMPTY), cut)
    s0, l0 = cut - SHORT_S, cut - LONG_S
    f: dict = {}

    iw = (i["t"] > s0) & i["ok"]
    ow = o["t"] > s0                                   # attempts incl. BLOCKED / FAILED
    in24 = float(i["amt"][iw].sum())
    out24 = float(o["amt"][ow].sum())
    f["inflow_24h_inr"], f["outflow_24h_inr"] = in24, out24
    f["pass_through_ratio"] = float(min(out24 / in24, 1.0)) if in24 > 0 else 0.0
    f["asymmetry"] = (in24 - out24) / (in24 + out24) if (in24 + out24) > 0 else 0.0
    f["in_degree_24h"] = int(np.unique(i["cp"][iw].astype(str)).size)
    f["out_degree_24h"] = int(np.unique(o["cp"][ow].astype(str)).size)

    # dwell: time from a credit until onward completed debits cover 70% of it
    ok_o = o["ok"]
    o_t, o_cs = o["t"][ok_o], np.cumsum(o["amt"][ok_o])
    cm = (i["t"] > cut - DWELL_WINDOW_S) & i["ok"]
    dwell, n_valid = DWELL_NONE_SEC, 0
    if cm.any() and o_t.size:
        ct, ca = i["t"][cm], i["amt"][cm]
        i0 = np.searchsorted(o_t, ct, side="left")
        base = np.where(i0 > 0, o_cs[np.maximum(i0 - 1, 0)], 0.0)
        j = np.searchsorted(o_cs, base + DWELL_FRAC * ca, side="left")
        valid = j < o_cs.size
        if valid.any():
            d = o_t[j[valid]] - ct[valid]
            dwell, n_valid = float(np.median(d)), int(d.size)
    f["dwell_time_median_sec"], f["n_dwell_valid"] = int(round(dwell)), n_valid

    # events / burstiness / dormancy
    ev = np.sort(np.concatenate([i["t"][i["ok"] & (i["t"] > l0)], o["t"][o["ok"] & (o["t"] > l0)]]))
    if ev.size >= 4:
        gaps = np.diff(ev).astype(float)
        mu, sd = gaps.mean(), gaps.std()
        f["interarrival_burstiness"] = float((sd - mu) / (sd + mu)) if (sd + mu) > 0 else 0.0
    else:
        f["interarrival_burstiness"] = 0.0
    win_ev = ev[ev >= s0]
    prior = np.concatenate([i["t"][i["ok"] & (i["t"] < s0)], o["t"][o["ok"] & (o["t"] < s0)]])
    gap = 0.0
    if win_ev.size:
        if prior.size:
            gap = float(win_ev.min() - prior.max())
        elif meta.get("open_epoch") is not None and meta["open_epoch"] < win_ev.min():
            gap = float(win_ev.min() - meta["open_epoch"])
    f["dormancy_days"] = min(max(gap, 0.0) / 86400.0, 365.0)
    f["night_share"] = float((((ev + 19800) // 3600) % 24 < 6).mean()) if ev.size else 0.0

    # counterparties
    win_senders = set(i["cp"][iw].tolist())
    seen = set(i["cp"][i["t"] <= s0].tolist()) | set(o["cp"][o["t"] <= s0].tolist())
    f["new_counterparty_share"] = len(win_senders - seen) / len(win_senders) if win_senders else 0.0
    cps = np.concatenate([i["cp"][i["ok"] & (i["t"] > l0)], o["cp"][o["ok"] & (o["t"] > l0)]]).astype(str)
    if cps.size:
        _, c = np.unique(cps, return_counts=True)
        f["repeat_counterparty_ratio_30d"] = float((c >= 2).sum() / c.size)
    else:
        f["repeat_counterparty_ratio_30d"] = 0.0

    # rapid (<= 1h) value-conserving forwarding of recent (72h) credits to new beneficiaries
    # isolates mule bursts even when camouflaged with benign everyday spending (strictly causal: t <= cut)
    rapid_fwd_share = 0.0
    cm_r = (i["t"] > cut - DWELL_WINDOW_S) & i["ok"] & (i["amt"] > 0)
    if cm_r.any() and ok_o.any():
        o_ok_t = o["t"][ok_o]
        o_ok_amt = o["amt"][ok_o]
        o_ok_cp = o["cp"][ok_o]
        o_ok_nb = o["nb"][ok_o]
        is_new_out = (o_ok_nb >= 0.5) | np.array(
            [cp not in seen for cp in o_ok_cp.tolist()], dtype=bool
        )
        if is_new_out.any():
            nt = o_ok_t[is_new_out]
            namt = o_ok_amt[is_new_out]
            ct_r, ca_r = i["t"][cm_r], i["amt"][cm_r]
            matched_amt = 0.0
            total_amt = float(ca_r.sum())
            for t_c, a_c in zip(ct_r, ca_r):
                lo = int(np.searchsorted(nt, t_c, side="right"))
                hi = int(np.searchsorted(nt, t_c + RAPID_FORWARD_S, side="right"))
                if lo < hi:
                    seg = namt[lo:hi]
                    if ((seg >= 0.70 * a_c) & (seg <= 1.05 * a_c)).any() or (
                        0.70 * a_c <= float(seg.sum()) <= 1.05 * a_c
                    ):
                        matched_amt += float(a_c)
            if total_amt > 0:
                rapid_fwd_share = float(min(matched_amt / total_amt, 1.0))
    f["rapid_new_ben_forward_share"] = rapid_fwd_share

    # velocity vs own baseline
    base_in = float(i["amt"][i["ok"] & (i["t"] > l0) & (i["t"] <= s0)].sum()) / 29.0
    f["velocity_ratio"] = float(min(in24 / max(base_in, VEL_FLOOR_INR), 50.0))

    # rails
    m30 = i["ok"] & (i["t"] > l0)
    tot30 = float(i["amt"][m30].sum())
    f["p2m_in_share"] = float(i["amt"][m30 & (i["rail"] == "UPI_P2M")].sum() / tot30) if tot30 > 0 else 0.0

    # Micro-test (<= Rs 100) followed within 24h by a drain >= max(Rs 10,000, 10x amt),
    # aligned with engine/motifs.py (outbound same-beneficiary OR inbound micro-test -> outbound drain)
    micro = 0
    for k in np.nonzero(o["ok"] & (o["amt"] > 0) & (o["amt"] <= MICRO_TEST_MAX_INR) & (o["t"] > l0))[0]:
        thr = max(MICRO_DRAIN_MIN_INR, 10.0 * o["amt"][k])
        big = (o["ok"] & (o["cp"] == o["cp"][k]) & (o["t"] > o["t"][k])
               & (o["t"] <= o["t"][k] + 86400) & (o["amt"] >= thr))
        if big.any():
            micro = 1
            break
    if not micro:
        for k in np.nonzero(i["ok"] & (i["amt"] > 0) & (i["amt"] <= MICRO_TEST_MAX_INR) & (i["t"] > l0))[0]:
            # Inbound micro-tests (> Rs 10) require sleeper dormancy to avoid benign small P2P/P2M transfers
            if i["amt"][k] > 10.0 and f["dormancy_days"] < SLEEPER_DORMANCY_DAYS:
                continue
            thr = max(MICRO_DRAIN_MIN_INR, 10.0 * i["amt"][k])
            big = (o["ok"] & (o["t"] > i["t"][k]) & (o["t"] <= i["t"][k] + 86400)
                   & (o["amt"] >= thr))
            if big.any():
                micro = 1
                break
    f["micro_test_flag"] = micro

    # telemetry (optional enrichment)
    devs = {d for d in o["dev"][o["t"] > l0].tolist() if d}
    share = 1
    for d in devs:
        users = ix.dev_users.get(d)
        if users is not None:
            share = max(share, int(np.searchsorted(users, cut, side="right")))
    f["device_share_count"] = share
    f["rat_session_share"] = float(o["rat"][ow].mean()) if ow.any() else 0.0
    f["new_beneficiary_share"] = float(o["nb"][ow].mean()) if ow.any() else 0.0

    # profile
    f["is_merchant"] = int(meta.get("type") == "MERCHANT" or f["p2m_in_share"] >= 0.6)
    f["is_salary"] = int(meta.get("type") == "SALARY")
    f["account_age_days"] = ((cut - meta["open_epoch"]) / 86400.0) if meta.get("open_epoch") is not None else np.nan
    f["segment_floor_inr"] = float(SEGMENT_FLOOR_INR.get(meta.get("type"), DEFAULT_FLOOR_INR))
    return f


_ID_SPLIT = re.compile(r"[:,\s]+|->")


def _collect_ids(obj, valid: set, found: set):
    if isinstance(obj, str):
        if obj in valid:
            found.add(obj)
        else:
            for tok in _ID_SPLIT.split(obj):
                if tok in valid:
                    found.add(tok)
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_ids(v, valid, found)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            _collect_ids(v, valid, found)


def ring_context(rings: List[dict]) -> dict:
    """Per-account ring structure features: roles, cycle and scatter-gather counts."""
    ctx: Dict[str, dict] = defaultdict(lambda: {
        "ring_ids": [], "roles": [], "typologies": [], "ring_size": 0, "ring_banks": 0,
        "ring_in_deg": 0, "ring_out_deg": 0, "cycle_count": 0, "scatter_gather_count": 0})
    for ring in rings:
        st = prop.ring_structure(ring)
        rid, accts = ring["ring_id"], set(st["roles"])
        # scatter-gather: (origin u, destination w) pairs joined by >= 2 intermediaries
        pairs: Dict[tuple, set] = defaultdict(set)
        for u, mids in st["out_n"].items():
            for m in mids:
                for w in st["out_n"].get(m, ()):
                    if w != u:
                        pairs[(u, w)].add(m)
        sg = defaultdict(int)
        for (_, _), mids in pairs.items():
            if len(mids) >= 2:
                for m in mids:
                    sg[m] += 1
        # cycles reported by engine/graph.py (details are free-form: collect account ids)
        flags = ring.get("cycle_flags") or []
        if isinstance(flags, dict):
            flags = next((v for v in flags.values() if isinstance(v, list)), [flags])
        cyc = defaultdict(int)
        for fl in flags:
            found: set = set()
            _collect_ids(fl, accts, found)
            for a in (found or {a for a, r in st["roles"].items() if r == "RELAY"}):
                cyc[a] += 1
        for a in accts:
            c = ctx[a]
            c["ring_ids"].append(rid)
            c["roles"].append(st["roles"][a])
            c["typologies"].append(ring.get("typology", ""))
            c["ring_size"] = max(c["ring_size"], len(accts))
            c["ring_banks"] = max(c["ring_banks"], len(ring.get("banks", [])))
            c["ring_in_deg"] = max(c["ring_in_deg"], len(st["in_n"].get(a, ())))
            c["ring_out_deg"] = max(c["ring_out_deg"], len(st["out_n"].get(a, ())))
            c["cycle_count"] += cyc.get(a, 0)
            c["scatter_gather_count"] += sg.get(a, 0)
    return ctx


# ---------------------------------------------------------------------------
# Noisy-OR scorer  (P = 1 - prod(1 - r_i * P_i);  r_i = reliability of mechanism i)
# ---------------------------------------------------------------------------
SIGNALS = [  # name, reliability, display feature
    ("pass_through", 0.85, "pass_through_ratio"),
    ("dwell", 0.85, "dwell_time_median_sec"),
    ("cycle", 0.80, "cycle_count"),
    ("micro_test", 0.70, "micro_test_flag"),
    ("rapid_new_ben_forward", 0.65, "rapid_new_ben_forward_share"),
    ("scatter_gather", 0.60, "scatter_gather_count"),
    ("device_sharing", 0.60, "device_share_count"),
    ("taint", 0.60, "taint_share_30d"),
    ("sleeper_wakeup", 0.50, "dormancy_days"),
    ("ppr", 0.50, "ppr_exposure"),
    ("rat_session", 0.50, "rat_session_share"),
    ("new_counterparties", 0.35, "new_counterparty_share"),
    ("velocity_spike", 0.25, "velocity_ratio"),
    ("burstiness", 0.20, "interarrival_burstiness"),
]
BEHAVIOURAL = ("pass_through", "dwell", "cycle", "micro_test", "rapid_new_ben_forward",
               "scatter_gather", "device_sharing", "sleeper_wakeup")
RELIABILITY = {n: r for n, r, _ in SIGNALS}
DISPLAY = {n: d for n, _, d in SIGNALS}
clip = lambda x, lo=0.0, hi=1.0: max(lo, min(hi, x))


def signal_probs(f: dict) -> Dict[str, float]:
    ff = clip(f["inflow_24h_inr"] / f["segment_floor_inr"])          # segment inflow floor
    P = {}
    P["pass_through"] = clip((f["pass_through_ratio"] - 0.5) / 0.45) * ff
    d = f["dwell_time_median_sec"]
    if f["n_dwell_valid"] == 0:
        P["dwell"] = 0.0
    elif d <= 300:
        P["dwell"] = 1.0 * ff
    else:
        P["dwell"] = clip(1 - math.log(d / 300.0) / math.log(14400.0 / 300.0)) * ff
    P["cycle"] = min(1.0, 0.55 + 0.15 * f["cycle_count"]) if f["cycle_count"] > 0 else 0.0
    P["scatter_gather"] = min(1.0, 0.5 + 0.1 * f["scatter_gather_count"]) if f["scatter_gather_count"] > 0 else 0.0
    P["micro_test"] = 1.0 if f["micro_test_flag"] else 0.0
    P["rapid_new_ben_forward"] = clip((f.get("rapid_new_ben_forward_share", 0.0) - 0.35) / 0.55) * ff
    P["device_sharing"] = clip((f["device_share_count"] - 2) / 3.0)
    P["sleeper_wakeup"] = (
        0.7 if (f["dormancy_days"] >= SLEEPER_DORMANCY_DAYS
                and (f["inflow_24h_inr"] > 0 or f["micro_test_flag"]))
        else 0.0
    )
    P["rat_session"] = clip(f["rat_session_share"])
    P["new_counterparties"] = clip((f["new_counterparty_share"] - 0.6) / 0.35) if f["in_degree_24h"] >= 3 else 0.0
    P["velocity_spike"] = clip(math.log(max(f["velocity_ratio"], 1.0)) / math.log(30.0))
    P["burstiness"] = clip(f["interarrival_burstiness"])
    # propagation-derived signals only count fully when behaviour corroborates them:
    # being downstream of a ring is not, by itself, guilt (victims, merchants, payees).
    corr = max(P[n] for n in BEHAVIOURAL)
    gate = 0.4 + 0.6 * min(1.0, corr / 0.5)
    P["taint"] = clip(f["taint_share_30d"] / 0.5) * gate
    P["ppr"] = clip(f["ppr_exposure"] / 0.6) * gate
    return {k: min(v, 0.99) for k, v in P.items()}


def noisy_or(P: Dict[str, float]):
    mass = {n: -math.log(max(1.0 - RELIABILITY[n] * p, 1e-12)) for n, p in P.items()}
    total = sum(mass.values())
    return 1.0 - math.exp(-total), mass, total


REASON = {
    "pass_through_ratio": lambda f: f"{f['pass_through_ratio']:.0%} of money received in the last 24h left the account "
                                    f"({inr(f['inflow_24h_inr'])} in, {inr(f['outflow_24h_inr'])} out)",
    "rapid_new_ben_forward_share": lambda f: f"{f['rapid_new_ben_forward_share']:.0%} of recent inbound volume was forwarded within 1h to new beneficiaries",
    "dwell_time_median_sec": lambda f: f"Funds sat only {fmt_dur(f['dwell_time_median_sec'])} (median) between credit and onward debit",
    "cycle_count": lambda f: f"Member of {int(f['cycle_count'])} time-respecting round-trip cycle(s)",
    "scatter_gather_count": lambda f: f"Intermediary in {int(f['scatter_gather_count'])} scatter-gather / gather-scatter pattern(s)",
    "ppr_exposure": lambda f: f"Network exposure {f['ppr_exposure']:.0%}: closely downstream of ring origins (volume-normalised PageRank)",
    "taint_share_30d": lambda f: f"{f['taint_share_30d']:.1%} of inflow traces to tainted funds ({inr(f['haircut_tainted_inr'])} haircut-tainted)",
    "device_share_count": lambda f: f"Device shared with {int(f['device_share_count']) - 1} other account(s)",
    "micro_test_flag": lambda f: "Micro-test transfer (<= Rs 100) followed within 24h by a high-value drain",
    "rat_session_share": lambda f: f"{f['rat_session_share']:.0%} of recent outgoing sessions flagged remote-access",
    "new_counterparty_share": lambda f: f"{f['new_counterparty_share']:.0%} of senders in the last 24h were first-time counterparties",
    "dormancy_days": lambda f: f"Dormant for {f['dormancy_days']:.0f} days before sudden activity",
    "velocity_ratio": lambda f: f"24h inflow is {f['velocity_ratio']:.0f}x this account's normal daily inflow",
    "interarrival_burstiness": lambda f: f"Abrupt, bursty timing (burstiness {f['interarrival_burstiness']:+.2f})",
}


def reason_text(feature: str, f: dict) -> str:
    fn = REASON.get(feature)
    return fn(f) if fn else f"{feature} = {fmt_value(feature, f.get(feature))}"


def exonerating(f: dict) -> List[str]:
    out = []
    if f["n_dwell_valid"] and f["dwell_time_median_sec"] >= 3 * 3600:
        out.append(f"Funds dwell {fmt_dur(f['dwell_time_median_sec'])} before leaving (not a rapid pass-through)")
    elif f["n_dwell_valid"] == 0 and f["inflow_24h_inr"] > 0:
        out.append("No onward debit covering the credits within 72h")
    if f["pass_through_ratio"] < 0.5 and f["inflow_24h_inr"] > 0:
        out.append(f"Only {f['pass_through_ratio']:.0%} of recent inflow left the account")
    if f["repeat_counterparty_ratio_30d"] >= 0.5:
        out.append(f"{f['repeat_counterparty_ratio_30d']:.0%} of counterparties are repeat (established relationships)")
    if f["is_merchant"]:
        out.append("Merchant profile (P2M inflows / merchant account)")
    if not np.isnan(f["account_age_days"]) and f["account_age_days"] >= 180:
        out.append(f"Established account ({f['account_age_days']:.0f} days old)")
    if f["taint_received_inr"] > 0 and f["taint_share_30d"] < 0.10:
        out.append(f"Only {f['taint_share_30d']:.1%} of inflow is tainted ({inr(f['taint_received_inr'])} of "
                   f"{inr(f['turnover_in_inr'])}) - hold the tainted amount, not the account")
    if f["device_share_count"] <= 1 and f["rat_session_share"] == 0 and f["micro_test_flag"] == 0:
        out.append("Single device, no remote-access sessions, no micro-test payments")
    return out


def guardrails(f: dict, score: float, P: Dict[str, float], ctx: dict):
    """Post-scoring business rules. Returns (score, notes)."""
    notes = []
    hard = f["device_share_count"] >= 3 or f["micro_test_flag"] or f["rat_session_share"] > 0.3
    # victims at the origin of funnel / gather-scatter rings are not mules
    if ctx["roles"] and all(r == "SOURCE" and t in VICTIM_SOURCE_TYPOLOGIES
                            for r, t in zip(ctx["roles"], ctx["typologies"])):
        if score > 0.39:
            score = 0.39
            notes.append("Origin/victim account of a funnel-type ring: capped below MONITOR")
    # verified-looking merchant with hours of dwell (EOD settlement) and no hard red flag / cycle
    if f["is_merchant"] and not hard and f["cycle_count"] == 0 and f["dwell_time_median_sec"] >= 3600:
        score *= 0.4
        notes.append("Merchant profile with batch-settlement dwell: score attenuated x0.4")
    # payroll / treasury fan-out: regular, repeat beneficiaries, no hard red flag
    elif (f["out_degree_24h"] >= 30 and f["repeat_counterparty_ratio_30d"] >= 0.5
          and f["interarrival_burstiness"] <= 0 and not hard):
        score *= 0.3
        notes.append("Regular fan-out to recurring beneficiaries (payroll-like): score attenuated x0.3")
    # family / group pooler: mostly repeat counterparties, low new-beneficiary share, no cycles or hard red flags
    elif (f["repeat_counterparty_ratio_30d"] >= 0.5
          and f["cycle_count"] == 0
          and f["new_counterparty_share"] < 0.35
          and f["new_beneficiary_share"] < 0.5
          and f["in_degree_24h"] >= 2
          and (f["inflow_24h_inr"] / max(f["in_degree_24h"], 1)) <= 50_000.0
          and not hard):
        score *= 0.45
        notes.append("Recurring pooled inflows from repeat counterparties (family-pooler-like): score attenuated x0.45")
    # TARGETED_LIEN needs convergence of at least two independent mechanisms
    strong = sum(1 for n, p in P.items() if RELIABILITY[n] * p >= 0.4)
    if score >= 0.85 and strong < 2:
        score = 0.84
        notes.append("Single-mechanism evidence: capped below TARGETED_LIEN (needs multi-signal convergence)")
    return score, notes


# ---------------------------------------------------------------------------
# optional supervised path (LightGBM + TreeSHAP)
# ---------------------------------------------------------------------------
FEATURE_COLUMNS = [
    "pass_through_ratio", "rapid_new_ben_forward_share", "dwell_time_median_sec", "n_dwell_valid", "asymmetry", "interarrival_burstiness",
    "new_counterparty_share", "repeat_counterparty_ratio_30d", "velocity_ratio", "dormancy_days", "night_share",
    "in_degree_24h", "out_degree_24h", "p2m_in_share", "micro_test_flag", "device_share_count",
    "rat_session_share", "new_beneficiary_share", "is_merchant", "is_salary", "account_age_days",
    "inflow_24h_inr", "ppr_exposure", "taint_share_30d", "cycle_count", "scatter_gather_count",
    "ring_size", "ring_in_deg", "ring_out_deg",
]


def fit_gbdt(X: pd.DataFrame, y: np.ndarray, t_order: np.ndarray, min_pos: int = 20):
    """Chronological 60/20/20 split; Platt calibration on the validation slice."""
    try:
        import lightgbm as lgb
        from sklearn.linear_model import LogisticRegression
    except ImportError:
        return None
    if y.sum() < min_pos or (len(y) - y.sum()) < min_pos:
        return None
    order = np.argsort(t_order, kind="stable")
    n = len(order)
    tr, va = order[: int(0.6 * n)], order[int(0.6 * n): int(0.8 * n)]
    if len(set(y[tr])) < 2:
        return None
    pos = max(y[tr].sum(), 1)
    model = lgb.LGBMClassifier(n_estimators=250, learning_rate=0.05, num_leaves=15, min_child_samples=5,
                               subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                               scale_pos_weight=(len(tr) - pos) / pos, random_state=7, verbose=-1)
    model.fit(X.iloc[tr], y[tr])
    cal_idx = va if len(set(y[va])) == 2 else tr
    margin = model.predict(X.iloc[cal_idx], raw_score=True).reshape(-1, 1)
    platt = LogisticRegression(C=1e6).fit(margin, y[cal_idx])
    return model, platt


def gbdt_score(model_pack, X: pd.DataFrame):
    model, platt = model_pack
    margin = model.predict(X, raw_score=True).reshape(-1, 1)
    probs = platt.predict_proba(margin)[:, 1]
    contrib = model.booster_.predict(X, pred_contrib=True)[:, :-1]      # exact TreeSHAP (log-odds)
    return probs, contrib


# ---------------------------------------------------------------------------
# main entry
# ---------------------------------------------------------------------------
def _meta_table(accounts: pd.DataFrame) -> Dict[str, dict]:
    meta: Dict[str, dict] = {}
    if accounts is None or accounts.empty:
        return meta
    od = pd.to_datetime(accounts.get("open_date"), utc=True, errors="coerce") if "open_date" in accounts.columns \
        else pd.Series(pd.NaT, index=accounts.index)
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    for k, a in enumerate(accounts["account_id"]):
        d = od.iloc[k]
        meta[a] = {"type": accounts["account_type"].iloc[k] if "account_type" in accounts.columns else None,
                   "open_epoch": int((d - epoch).total_seconds()) if pd.notna(d) else None}
    return meta


def build_feature_table(rings, tx, accounts, tel, P):
    ctx = ring_context(rings)
    ring_accts = set(ctx)
    ix = Index(tx, tel, ring_accts)
    meta = _meta_table(accounts)
    epochs = defaultdict(int)
    for ring in rings:
        for e in ring.get("edges", []):
            t = int(prop.to_epoch(pd.Series([e["timestamp_iso"]])).iloc[0])
            for a in (e["sender_id"], e["receiver_id"]):
                epochs[a] = max(epochs[a], t)
    fallback = int(tx["t"].max()) if len(tx) else 0
    tax = P["taint"]["accounts"]
    rows = {}
    for a in sorted(ring_accts):
        cut = epochs.get(a, fallback)
        f = compute_features(a, cut, ix, meta.get(a, {}))
        c = ctx[a]
        f.update(ring_size=c["ring_size"], ring_in_deg=c["ring_in_deg"], ring_out_deg=c["ring_out_deg"],
                 cycle_count=c["cycle_count"], scatter_gather_count=c["scatter_gather_count"])
        f["ppr_exposure"] = float(P["ppr"].get(a, 0.0))
        tt = tax.get(a)
        zero = {"peak_haircut_inr": 0.0, "peak_fifo_inr": 0.0, "balance_at_peak_inr": 0.0,
                "current_haircut_inr": 0.0, "current_fifo_inr": 0.0, "received_haircut_inr": 0.0,
                "turnover_in_inr": 0.0, "taint_share": 0.0}
        tt = tt or zero
        f["taint_share_30d"] = float(tt["taint_share"])
        f["haircut_tainted_inr"] = float(tt["peak_haircut_inr"])
        f["fifo_tainted_inr"] = float(tt["peak_fifo_inr"])
        f["taint_received_inr"] = float(tt["received_haircut_inr"])
        f["turnover_in_inr"] = float(tt["turnover_in_inr"])
        f["current_haircut_inr"] = float(tt["current_haircut_inr"])
        f["current_fifo_inr"] = float(tt["current_fifo_inr"])
        f["balance_inr"] = float(tt["balance_at_peak_inr"] if tt["peak_haircut_inr"] > 0
                                 else P["taint"]["balances"].get(a, P["opening"].get(a, prop.DEFAULT_OPENING_BALANCE_INR)))
        f["_cut"] = cut
        rows[a] = f
    return rows, ctx


def score_all(rings, tx, accounts, tel, labels: Optional[Dict[str, int]] = None, mode: str = "auto") -> dict:
    P = prop.run_propagation(rings, tx, accounts)
    rows, ctx = build_feature_table(rings, tx, accounts, tel, P)
    accts = list(rows)
    X = pd.DataFrame([{c: rows[a].get(c, np.nan) for c in FEATURE_COLUMNS} for a in accts], index=accts)

    # ---- choose scorer
    pack, scorer_name = None, "noisy_or"
    if labels and mode in ("auto", "gbdt"):
        lab = [a for a in accts if a in labels]
        if lab:
            y = np.array([labels[a] for a in lab])
            pack = fit_gbdt(X.loc[lab], y, np.array([rows[a]["_cut"] for a in lab]))
            if pack is None and mode == "gbdt":
                print("[scorer] not enough labelled data for GBDT; using Noisy-OR", file=sys.stderr)
    if pack is not None:
        scorer_name = "lightgbm"
        probs, contrib = gbdt_score(pack, X)

    account_scores: Dict[str, dict] = {}
    for k, a in enumerate(accts):
        f, c = rows[a], ctx[a]
        sig = signal_probs(f)
        if pack is None:
            score, mass, total = noisy_or(sig)
            ranked = sorted(mass.items(), key=lambda kv: -kv[1])[:4]
            top = [{"feature": DISPLAY[n], "impact": round(score * m / total, 3) if total else 0.0,
                    "value": fmt_value(DISPLAY[n], f[DISPLAY[n]])} for n, m in ranked if m > 0.02]
        else:
            score = float(probs[k])
            order = np.argsort(-contrib[k])
            top = [{"feature": FEATURE_COLUMNS[j], "impact": round(float(contrib[k][j]), 3),
                    "value": fmt_value(FEATURE_COLUMNS[j], f.get(FEATURE_COLUMNS[j]))}
                   for j in order[:4] if contrib[k][j] > 0.01]
        score, notes = guardrails(f, score, sig, c)
        score = round(float(score), 4)
        band = action_band(score)
        positive = [reason_text(t["feature"], f) for t in top]
        lien = min(f["haircut_tainted_inr"], f["balance_inr"]) if band == "TARGETED_LIEN" else 0.0
        account_scores[a] = {
            "risk_score": score, "action_band": band,
            "ppr_exposure": round(f["ppr_exposure"], 4),
            "haircut_tainted_inr": round(f["haircut_tainted_inr"], 2),
            "fifo_tainted_inr": round(f["fifo_tainted_inr"], 2),
            "account_balance_inr": round(f["balance_inr"], 2),
            "dwell_time_median_sec": int(f["dwell_time_median_sec"]),
            "pass_through_ratio": round(f["pass_through_ratio"], 4),
            "top_shap_reasons": top,
            # ---- additive fields (safe for consumers that ignore them) ----
            "reasons": positive,
            "exonerating": exonerating(f) + notes,
            "lien_recommended_inr": round(float(lien), 2),
            "taint_share_30d": round(f["taint_share_30d"], 4),
            "current_haircut_tainted_inr": round(f["current_haircut_inr"], 2),
            "current_fifo_tainted_inr": round(f["current_fifo_inr"], 2),
            "ring_ids": c["ring_ids"],
            "ring_role": c["roles"][0] if len(set(c["roles"])) == 1 else "MIXED",
            "scorer": scorer_name,
        }

    # ---- ring scores
    ring_scores: Dict[str, dict] = {}
    for ring in rings:
        rid = ring["ring_id"]
        members = [a for a in prop.ring_structure(ring)["roles"] if a in account_scores]
        scs = sorted((account_scores[a]["risk_score"] for a in members), reverse=True)
        risk = (0.6 * scs[0] + 0.4 * float(np.mean(scs[:3]))) if scs else 0.0
        valid = [rows[a]["dwell_time_median_sec"] for a in members if rows[a]["n_dwell_valid"] > 0]
        hop = [e.get("hop_delta_sec", 0) for e in ring.get("edges", []) if e.get("hop_delta_sec", 0) > 0]
        dwell = int(np.median(valid)) if valid else (int(np.median(hop)) if hop else 0)
        rt = P["ring_taint"][rid]
        ring_scores[rid] = {
            "risk_score": round(float(risk), 4),
            "disputed_flow_inr": round(rt["haircut_inr"], 2),
            "median_dwell_sec": dwell,
            "max_taint_share": round(max((account_scores[a]["taint_share_30d"] for a in members), default=0.0), 4),
            "typology": ring.get("typology", ""),
            # ---- additive ----
            "action_band": action_band(risk),
            "disputed_flow_fifo_inr": round(rt["fifo_inr"], 2),
            "account_count": len(members),
            "top_accounts": sorted(members, key=lambda a: -account_scores[a]["risk_score"])[:5],
        }
    return {"account_scores": account_scores, "ring_scores": ring_scores}


def _py(o):
    if isinstance(o, dict):
        return {k: _py(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_py(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    return o


def load_labels(path: str) -> Dict[str, int]:
    if "ground_truth" in Path(path).name.lower():
        raise SystemExit("Refusing to read ground_truth.csv inside engine/ (eval/ only).")
    df = pd.read_csv(path, dtype={"account_id": str})
    return dict(zip(df["account_id"], df["label"].astype(int)))


def main(argv=None):
    ap = argparse.ArgumentParser()
    D = prop.DATA_DIR
    ap.add_argument("--rings", default=str(D / "out_rings.json"))
    ap.add_argument("--tx", default=str(D / "transactions.csv"))
    ap.add_argument("--accounts", default=str(D / "accounts.csv"))
    ap.add_argument("--telemetry", default=str(D / "telemetry.csv"))
    ap.add_argument("--out", default=str(D / "out_scores.json"))
    ap.add_argument("--labels", default=None, help="optional CSV account_id,label (NOT ground_truth.csv)")
    ap.add_argument("--mode", choices=["auto", "noisy_or", "gbdt"], default="auto")
    a = ap.parse_args(argv)

    rings = prop.load_rings(a.rings)
    tx = prop.load_transactions(a.tx)
    accounts = prop.load_accounts(a.accounts)
    tel = pd.read_csv(a.telemetry, dtype={"tx_id": str}) if Path(a.telemetry).exists() else None
    labels = load_labels(a.labels) if a.labels else None
    res = score_all(rings, tx, accounts, tel, labels, a.mode)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(_py(res), fh, indent=2, ensure_ascii=False)
    bands = pd.Series([v["action_band"] for v in res["account_scores"].values()]).value_counts().to_dict()
    print(f"[scorer] {len(res['account_scores'])} accounts, {len(res['ring_scores'])} rings -> {a.out}  bands={bands}")
    return res


if __name__ == "__main__":
    main()
