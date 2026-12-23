#!/usr/bin/env python3
"""
engine/propagation.py  --  Risk propagation (Karthik Maurya)

Two transparent engines, both strictly time-respecting / hub-safe:

1. Chronological value-conserving taint tracing (Haircut + FIFO)
   - one pass over COMPLETED transfers sorted by time
   - seeds: transfers leaving a ring's origin/victim account(s)
   - NO poison tainting: taint carried out of an account is always bounded by
     the taint it actually holds, so total system taint can never exceed the
     seeded principal.

2. Time-decayed, volume-normalized Personalized PageRank (PPR)
   - edge weight = amount * exp(-lambda * age_hours)
   - risk delivered to v is divided by v's total weighted volume, so a merchant
     doing Rs 10 lakh/day that gets one Rs 10k mule payment absorbs ~1% exposure.

ASSUMPTIONS (documented because the ledger has no balance column)
   * Opening balance of an account = declared_monthly_income * 1.0 (clean),
     or Rs 20,000 when unknown. Running balance = opening + in - out, floored at 0
     (if an account sends more than it holds we assume an untracked clean top-up).
   * "Peak held taint" is the largest tainted amount sitting in the account at
     any instant (right after a tainted credit). That is the amount a lien could
     have been placed on; it is what we report as haircut/fifo_tainted_inr.
   * Seed accounts = ring accounts with no incoming edge INSIDE the ring (or the
     first sender of a pure cycle). Their outgoing ring transfers are 100% tainted.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict, deque
from pathlib import Path
from typing import Dict, List, Optional, Set

import numpy as np
import pandas as pd
from scipy import sparse

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

# ---- tunables -------------------------------------------------------------
PPR_ALPHA = 0.60                 # damping in [0.50, 0.75]
PPR_LAMBDA_PER_HOUR = 0.004      # medium-term decay (~1 week)
PPR_MAX_ITER = 60
PPR_TOL = 1e-9
DEFAULT_OPENING_BALANCE_INR = 20_000.0
OPENING_BALANCE_MONTHS_OF_INCOME = 1.0


# ---- IO helpers -----------------------------------------------------------
def to_epoch(series: pd.Series) -> pd.Series:
    """ISO-8601 strings -> integer epoch seconds (UTC)."""
    try:
        dt = pd.to_datetime(series, utc=True, format="ISO8601")
    except (ValueError, TypeError):
        dt = pd.to_datetime(series, utc=True)
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    return ((dt - epoch).dt.total_seconds()).astype("int64")


def load_rings(path=None) -> List[dict]:
    p = Path(path) if path else DATA_DIR / "out_rings.json"
    with open(p, encoding="utf-8") as fh:
        obj = json.load(fh)
    return obj["rings"] if isinstance(obj, dict) else obj


def load_transactions(path=None) -> pd.DataFrame:
    p = Path(path) if path else DATA_DIR / "transactions.csv"
    tx = pd.read_csv(p, dtype={"tx_id": str, "sender_id": str, "receiver_id": str,
                               "sender_bank": str, "receiver_bank": str})
    if "status" not in tx.columns:
        tx["status"] = "COMPLETED"
    if "rail" not in tx.columns:
        tx["rail"] = "UPI_P2P"
    tx["status"] = tx["status"].fillna("COMPLETED")
    tx["amount_inr"] = pd.to_numeric(tx["amount_inr"], errors="coerce").fillna(0.0)
    tx["t"] = to_epoch(tx["timestamp_iso"])
    return tx.sort_values(["t", "tx_id"], kind="stable").reset_index(drop=True)


def load_accounts(path=None) -> pd.DataFrame:
    p = Path(path) if path else DATA_DIR / "accounts.csv"
    if not p.exists():
        return pd.DataFrame(columns=["account_id"])
    return pd.read_csv(p, dtype={"account_id": str})


def opening_balances(accounts: Optional[pd.DataFrame]) -> Dict[str, float]:
    ob: Dict[str, float] = {}
    if accounts is None or accounts.empty or "account_id" not in accounts.columns:
        return ob
    if "declared_monthly_income" in accounts.columns:
        inc = pd.to_numeric(accounts["declared_monthly_income"], errors="coerce")
    else:
        inc = pd.Series(np.nan, index=accounts.index)
    for acct, v in zip(accounts["account_id"], inc):
        ob[acct] = (float(v) * OPENING_BALANCE_MONTHS_OF_INCOME
                    if pd.notna(v) and math.isfinite(float(v)) and v > 0
                    else DEFAULT_OPENING_BALANCE_INR)
    return ob


# ---- ring structure ---------------------------------------------------------
def ring_structure(ring: dict) -> dict:
    """In-ring neighbourhoods and SOURCE / RELAY / SINK roles."""
    out_n: Dict[str, Set[str]] = defaultdict(set)
    in_n: Dict[str, Set[str]] = defaultdict(set)
    for e in ring.get("edges", []):
        out_n[e["sender_id"]].add(e["receiver_id"])
        in_n[e["receiver_id"]].add(e["sender_id"])
    accts = set(ring.get("accounts", [])) | set(out_n) | set(in_n)
    roles = {}
    for a in accts:
        i, o = len(in_n.get(a, ())), len(out_n.get(a, ()))
        if i == 0 and o > 0:
            roles[a] = "SOURCE"
        elif o == 0 and i > 0:
            roles[a] = "SINK"
        elif i > 0 and o > 0:
            roles[a] = "RELAY"
        else:
            roles[a] = "ISOLATED"
    return {"out_n": out_n, "in_n": in_n, "roles": roles}


HUB_ORIGIN_FANOUT = 25     # an "origin" paying >= this many ring accounts looks like payroll/treasury


def derive_seeds(rings: List[dict]):
    """-> ({ring_id: [seed accounts]}, {tx_id of seeded ring edges}).
    A source fanning out to >= HUB_ORIGIN_FANOUT in-ring accounts is payroll/treasury-like,
    not a scam victim, so it is NOT seeded (otherwise every salary recipient would look tainted)."""
    seeds: Dict[str, List[str]] = {}
    seed_tx: Set[str] = set()
    for ring in rings:
        st = ring_structure(ring)
        src = sorted(a for a, r in st["roles"].items() if r == "SOURCE")
        edges = sorted(ring.get("edges", []), key=lambda e: e.get("timestamp_iso", ""))
        if not src and edges:                      # pure cycle: origin = first sender
            src = [edges[0]["sender_id"]]
        src = [a for a in src if len(st["out_n"].get(a, ())) < HUB_ORIGIN_FANOUT]
        seeds[ring["ring_id"]] = src
        for e in edges:
            if e["sender_id"] in src:
                seed_tx.add(e["tx_id"])
    return seeds, seed_tx


# ---- 1. Haircut + FIFO taint tracing -----------------------------------------
def trace_taint(tx: pd.DataFrame, seed_tx_ids: Set[str], opening: Dict[str, float],
                as_of: Optional[int] = None) -> dict:
    d = tx[tx["status"] == "COMPLETED"]
    if as_of is not None:
        d = d[d["t"] <= as_of]

    bal: Dict[str, float] = {}
    T: Dict[str, float] = {}                 # haircut tainted amount held
    fq: Dict[str, deque] = {}                # FIFO tranches [amount, tainted]
    fsum: Dict[str, float] = {}              # FIFO tainted amount held
    peak_h: Dict[str, float] = defaultdict(float)
    peak_f: Dict[str, float] = defaultdict(float)
    peak_b: Dict[str, float] = defaultdict(float)
    recv_h: Dict[str, float] = defaultdict(float)
    recv_f: Dict[str, float] = defaultdict(float)
    fwd_h: Dict[str, float] = defaultdict(float)
    turn_in: Dict[str, float] = defaultdict(float)
    edge_taint: Dict[str, tuple] = {}

    def init(x: str):
        b = opening.get(x, DEFAULT_OPENING_BALANCE_INR)
        bal[x] = b
        T[x] = 0.0
        fq[x] = deque([[b, 0.0]]) if b > 0 else deque()
        fsum[x] = 0.0

    for txid, s, r, a in zip(d["tx_id"].tolist(), d["sender_id"].tolist(),
                             d["receiver_id"].tolist(), d["amount_inr"].tolist()):
        if not math.isfinite(a) or a <= 0 or s == r:
            continue
        if s not in bal:
            init(s)
        if r not in bal:
            init(r)
        seed = txid in seed_tx_ids

        # --- Haircut (proportional) ---
        bs = bal[s]
        beff = bs if bs >= a else a                      # untracked clean top-up
        ch = a if seed else (a * min(T[s] / beff, 1.0) if beff > 0 else 0.0)
        if not seed:
            T[s] = max(T[s] - ch, 0.0)
            fwd_h[s] += ch
        bal[s] = beff - a

        # --- FIFO: oldest tranches leave first ---
        dq, need, ft = fq[s], a, 0.0
        while need > 1e-9 and dq:
            head = dq[0]
            if head[0] <= need + 1e-9:
                ft += head[1]
                need -= head[0]
                dq.popleft()
            else:
                part = need / head[0]
                take = head[1] * part
                ft += take
                head[0] -= need
                head[1] -= take
                need = 0.0
        fsum[s] = max(fsum[s] - ft, 0.0)
        cf = a if seed else ft
        fq[r].append([a, cf])
        fsum[r] += cf

        # --- receiver side ---
        bal[r] += a
        T[r] += ch
        turn_in[r] += a
        recv_h[r] += ch
        recv_f[r] += cf
        edge_taint[txid] = (ch, cf)
        if T[r] > peak_h[r]:
            peak_h[r], peak_f[r], peak_b[r] = T[r], fsum[r], bal[r]

    accounts = {}
    for x in recv_h:
        if recv_h[x] <= 0 and recv_f[x] <= 0:
            continue
        accounts[x] = {
            "peak_haircut_inr": peak_h[x], "peak_fifo_inr": peak_f[x],
            "balance_at_peak_inr": peak_b[x],
            "current_haircut_inr": T[x], "current_fifo_inr": fsum[x],
            "current_balance_inr": bal[x],
            "received_haircut_inr": recv_h[x], "received_fifo_inr": recv_f[x],
            "forwarded_taint_inr": fwd_h[x], "turnover_in_inr": turn_in[x],
            "taint_share": min(recv_h[x] / turn_in[x], 1.0) if turn_in[x] > 0 else 0.0,
        }
    return {"accounts": accounts, "balances": bal, "edge_taint": edge_taint}


# ---- 2. Time-decayed, volume-normalized Personalized PageRank ----------------
def personalized_pagerank(tx: pd.DataFrame, seed_accounts: Set[str], t_now: Optional[int] = None,
                          alpha: float = PPR_ALPHA, lam_per_hour: float = PPR_LAMBDA_PER_HOUR,
                          exclude_receivers: Optional[Set[str]] = None) -> Dict[str, float]:
    """
    r = (1-a) v + a M r,  M[v,u] = w_uv / V_v,  V_v = max(in_weight, out_weight)
    v puts unit mass on every seed. We return the PROPAGATED part only,
    exposure_v = sum_k a^k (M^k v)_v  (1-hop dedicated mule ~ alpha, then decays).
    M is row-substochastic, so power iteration converges even with cycles.
    """
    if tx.empty or not seed_accounts:
        return {}
    amt = pd.to_numeric(tx["amount_inr"], errors="coerce").to_numpy(dtype=float)
    d = tx[(tx["status"] == "COMPLETED") & (tx["sender_id"] != tx["receiver_id"])
           & np.isfinite(amt) & (amt > 0)]
    if exclude_receivers:
        d = d[~d["receiver_id"].isin(exclude_receivers)]
    if d.empty:
        return {}
    t_now = int(d["t"].max()) if t_now is None else t_now
    ids = pd.Index(pd.unique(np.concatenate([d["sender_id"].to_numpy(), d["receiver_id"].to_numpy()])))
    src = ids.get_indexer(d["sender_id"])
    dst = ids.get_indexer(d["receiver_id"])
    n = len(ids)
    age_h = np.clip((t_now - d["t"].to_numpy()) / 3600.0, 0, None)
    w = d["amount_inr"].to_numpy(float) * np.exp(-lam_per_hour * age_h)
    in_w = np.bincount(dst, weights=w, minlength=n)
    out_w = np.bincount(src, weights=w, minlength=n)
    vol = np.maximum(in_w, out_w)
    vol[vol <= 0] = 1.0
    M = sparse.csr_matrix((w / vol[dst], (dst, src)), shape=(n, n))   # duplicates are summed

    v = np.zeros(n)
    for s in seed_accounts:
        j = ids.get_loc(s) if s in ids else -1
        if j >= 0:
            v[j] += 1.0
    if v.sum() == 0:
        return {}
    r = v.copy()
    for _ in range(PPR_MAX_ITER):
        r_new = (1 - alpha) * v + alpha * (M @ r)
        done = np.abs(r_new - r).sum() < PPR_TOL
        r = r_new
        if done:
            break
    expo = np.clip((r - (1 - alpha) * v) / (1 - alpha), 0.0, 1.0)
    nz = np.nonzero(expo > 1e-6)[0]
    return {ids[i]: float(expo[i]) for i in nz}


# ---- orchestration -----------------------------------------------------------
def run_propagation(rings: List[dict], tx: pd.DataFrame, accounts: Optional[pd.DataFrame] = None,
                    exclude_verified_merchant_edges: bool = False) -> dict:
    seeds, seed_tx = derive_seeds(rings)
    opening = opening_balances(accounts)
    taint = trace_taint(tx, seed_tx, opening)

    excl = None
    if exclude_verified_merchant_edges and accounts is not None and "account_type" in accounts.columns:
        excl = set(accounts.loc[accounts["account_type"] == "MERCHANT", "account_id"])
    seed_set = {a for v in seeds.values() for a in v}
    ppr = personalized_pagerank(tx, seed_set, exclude_receivers=excl)

    ring_taint = {}
    for ring in rings:
        h = f = 0.0
        for txid in {e["tx_id"] for e in ring.get("edges", [])}:
            ch, cf = taint["edge_taint"].get(txid, (0.0, 0.0))
            h += ch
            f += cf
        ring_taint[ring["ring_id"]] = {"haircut_inr": h, "fifo_inr": f}
    return {"seeds": seeds, "seed_tx_ids": seed_tx, "taint": taint, "ppr": ppr,
            "ring_taint": ring_taint, "opening": opening}
