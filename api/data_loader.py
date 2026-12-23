"""Defensive data loader and normalizer for the FT-04 Interbank Forensic API.

Loads live pipeline outputs from ../data/out_rings.json and ../data/out_scores.json
when both files are present, and transparently falls back to bundled mock fixtures
(api/mock_rings.json and api/mock_scores.json) otherwise.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

API_DIR = Path(__file__).resolve().parent
ROOT_DIR = API_DIR.parent
DATA_DIR = ROOT_DIR / "data"

LIVE_RINGS_PATH = DATA_DIR / "out_rings.json"
LIVE_SCORES_PATH = DATA_DIR / "out_scores.json"
MOCK_RINGS_PATH = API_DIR / "mock_rings.json"
MOCK_SCORES_PATH = API_DIR / "mock_scores.json"

ACTION_BAND_ALIASES: Dict[str, str] = {
    "FREEZE_RECOMMENDED": "FREEZE_RECOMMENDED",
    "FREEZE_FULL": "FREEZE_RECOMMENDED",
    "FREEZE": "FREEZE_RECOMMENDED",
    "TARGETED_LIEN": "TARGETED_LIEN",
    "PARTIAL_LIEN": "TARGETED_LIEN",
    "LIEN": "TARGETED_LIEN",
    "CONTEXTUAL_MFA": "CONTEXTUAL_MFA",
    "MFA": "CONTEXTUAL_MFA",
    "ENHANCED_MONITORING": "ENHANCED_MONITORING",
    "EDD_REVIEW": "ENHANCED_MONITORING",
    "MONITOR": "MONITOR",
    "NONE": "CLEAR",
    "CLEAR": "CLEAR",
    "ALLOW": "CLEAR",
}

_CYCLE_STRING_RE = re.compile(r"^(?P<label>[A-Z0-9_]+)\s*:\s*(?P<path>.+)$")

# Thread-safe atomic cache keyed by (data_source, rings_mtime_ns, rings_size, scores_mtime_ns, scores_size)
_CACHE_LOCK = threading.Lock()
_BUNDLE_CACHE: Dict[
    Tuple[str, int, int, int, int],
    Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]],
] = {}


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _file_sig(path: Path) -> Tuple[int, int]:
    st = path.stat()
    return (st.st_mtime_ns, st.st_size)


def _select_dataset_paths() -> Tuple[Path, Path, str]:
    if (
        LIVE_RINGS_PATH.is_file()
        and LIVE_SCORES_PATH.is_file()
        and LIVE_RINGS_PATH.stat().st_size > 0
        and LIVE_SCORES_PATH.stat().st_size > 0
    ):
        return LIVE_RINGS_PATH, LIVE_SCORES_PATH, "live"
    return MOCK_RINGS_PATH, MOCK_SCORES_PATH, "mock"


def _parse_iso_to_epoch(timestamp_iso: str) -> Optional[float]:
    if not timestamp_iso:
        return None
    text = str(timestamp_iso).strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.timestamp()


def load_raw_datasets() -> Tuple[
    List[Dict[str, Any]],
    Dict[str, Dict[str, Any]],
    Dict[str, Dict[str, Any]],
    str,
]:
    """Load ring and score documents from live data/ or fallback mock fixtures.

    Returns:
        (rings_list, ring_scores_map, account_scores_map, data_source)
        where data_source is "live" or "mock".
    """
    rings_path, scores_path, data_source = _select_dataset_paths()
    rings_doc = _read_json(rings_path)
    scores_doc = _read_json(scores_path)

    rings_list = _extract_rings_list(rings_doc)
    ring_scores_map = _extract_scores_map(scores_doc)
    account_scores_map = _extract_account_scores_map(scores_doc)
    return rings_list, ring_scores_map, account_scores_map, data_source


def _extract_rings_list(rings_doc: Any) -> List[Dict[str, Any]]:
    if isinstance(rings_doc, list):
        return [r for r in rings_doc if isinstance(r, dict)]
    if isinstance(rings_doc, dict):
        if isinstance(rings_doc.get("rings"), list):
            return [r for r in rings_doc["rings"] if isinstance(r, dict)]
        # Support dict keyed by ring_id
        collected: List[Dict[str, Any]] = []
        for k, v in rings_doc.items():
            if isinstance(v, dict) and ("edges" in v or "accounts" in v):
                item = dict(v)
                item.setdefault("ring_id", str(k))
                collected.append(item)
        return collected
    return []


def _extract_scores_map(scores_doc: Any) -> Dict[str, Dict[str, Any]]:
    if isinstance(scores_doc, list):
        return {
            str(entry["ring_id"]): entry
            for entry in scores_doc
            if isinstance(entry, dict) and entry.get("ring_id")
        }
    if isinstance(scores_doc, dict):
        if isinstance(scores_doc.get("ring_scores"), dict):
            return {
                str(k): v
                for k, v in scores_doc["ring_scores"].items()
                if isinstance(v, dict)
            }
        if isinstance(scores_doc.get("rings"), dict):
            return {
                str(k): v
                for k, v in scores_doc["rings"].items()
                if isinstance(v, dict)
            }
        return {
            str(k): v
            for k, v in scores_doc.items()
            if isinstance(v, dict) and k != "account_scores"
        }
    return {}


def _extract_account_scores_map(scores_doc: Any) -> Dict[str, Dict[str, Any]]:
    """Extract top-level account_scores map (produced by engine/scorer.py)."""
    if isinstance(scores_doc, dict) and isinstance(scores_doc.get("account_scores"), dict):
        return {
            str(k): v
            for k, v in scores_doc["account_scores"].items()
            if isinstance(v, dict)
        }
    return {}


def sort_edges_chronologically(edges: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        edges,
        key=lambda e: (str(e.get("timestamp_iso", "")), str(e.get("tx_id", ""))),
    )


def normalize_cycle_flags(
    raw_flags: Any,
    bank_map: Optional[Dict[str, str]] = None,
    edges: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Defensively normalize cycle_flags whether empty, list[str], or list[dict]."""
    if not raw_flags or not isinstance(raw_flags, list):
        return []
    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_flags):
        if isinstance(item, dict):
            path = item.get("path") or item.get("nodes") or []
            if not isinstance(path, list):
                path = [str(path)]
            banks = item.get("banks_traversed") or item.get("banks") or []
            if not isinstance(banks, list):
                banks = [str(banks)]
            ratio = item.get("value_conservation_ratio")
            elapsed = item.get("total_elapsed_sec")
            summary = item.get("summary") or (
                f"Round-trip cycle across {' -> '.join(str(p) for p in path)}"
                if path
                else f"Cycle flag {idx + 1}"
            )
            normalized.append(
                {
                    "cycle_id": str(item.get("cycle_id") or f"CYC_{idx + 1:02d}"),
                    "path": [str(p) for p in path],
                    "banks_traversed": [str(b) for b in banks],
                    "value_conservation_ratio": float(ratio) if ratio is not None else None,
                    "total_elapsed_sec": float(elapsed) if elapsed is not None else None,
                    "summary": str(summary),
                }
            )
        elif isinstance(item, str) and item.strip():
            text = item.strip()
            path: List[str] = []
            banks: List[str] = []
            label = text
            m = _CYCLE_STRING_RE.match(text)
            if m:
                label = m.group("label").replace("_", " ").title()
                raw_path = m.group("path").strip()
                path = [seg.strip() for seg in raw_path.split("->") if seg.strip()]
                if bank_map:
                    seen_b: List[str] = []
                    for acc in path:
                        b = bank_map.get(acc)
                        if b and b not in seen_b:
                            seen_b.append(b)
                    banks = seen_b
            ratio_val: Optional[float] = None
            elapsed_val: Optional[float] = None
            if edges and len(edges) >= 2:
                first_amt = float(edges[0].get("amount_inr", 0.0))
                last_amt = float(edges[-1].get("amount_inr", 0.0))
                if first_amt > 0:
                    ratio_val = round(last_amt / first_amt, 4)
                t0 = _parse_iso_to_epoch(str(edges[0].get("timestamp_iso", "")))
                t1 = _parse_iso_to_epoch(str(edges[-1].get("timestamp_iso", "")))
                if t0 is not None and t1 is not None and t1 >= t0:
                    elapsed_val = round(t1 - t0, 1)
            summary = (
                f"{label}: {len(path) - 1}-hop round-trip cycle across {', '.join(banks)}"
                if len(path) >= 2 and banks
                else (
                    f"{label}: {len(path) - 1}-hop round-trip cycle"
                    if len(path) >= 2
                    else text
                )
            )
            normalized.append(
                {
                    "cycle_id": f"CYC_{idx + 1:02d}",
                    "path": path,
                    "banks_traversed": banks,
                    "value_conservation_ratio": ratio_val,
                    "total_elapsed_sec": elapsed_val,
                    "summary": summary,
                }
            )
    return normalized


def normalize_shap_reasons(raw_reasons: Any) -> List[Dict[str, Any]]:
    if not raw_reasons or not isinstance(raw_reasons, list):
        return []
    result: List[Dict[str, Any]] = []
    for item in raw_reasons:
        if not isinstance(item, dict):
            continue
        feature = str(item.get("feature") or item.get("name") or "unknown_feature")
        contrib_raw = item.get("contribution")
        if contrib_raw is None:
            contrib_raw = item.get("impact", 0.0)
        display_raw = item.get("display_value")
        if display_raw is None:
            display_raw = item.get("value", "")
        result.append(
            {
                "feature": feature,
                "contribution": round(float(contrib_raw), 4),
                "display_value": str(display_raw),
            }
        )
    return result


def normalize_action_band(
    raw_band: Optional[str],
    risk_score: float,
    taint_share: float = 0.0,
) -> str:
    if raw_band:
        mapped = ACTION_BAND_ALIASES.get(str(raw_band).strip().upper())
        if mapped:
            return mapped
    if risk_score >= 0.85 or taint_share >= 0.88:
        return "TARGETED_LIEN"
    if risk_score >= 0.65:
        return "CONTEXTUAL_MFA"
    if risk_score >= 0.40:
        return "MONITOR"
    return "CLEAR"


def _compute_hop_deltas_for_edges(sorted_edges: List[Dict[str, Any]]) -> List[float]:
    """Return effective hop_delta_sec per edge, falling back to timestamp_iso deltas."""
    epochs = [_parse_iso_to_epoch(str(e.get("timestamp_iso", ""))) for e in sorted_edges]
    deltas: List[float] = []
    for idx, edge in enumerate(sorted_edges):
        raw_delta_val = edge.get("hop_delta_sec")
        raw_delta = float(raw_delta_val) if raw_delta_val is not None else 0.0
        if raw_delta > 0:
            deltas.append(round(raw_delta, 1))
        elif idx > 0 and epochs[idx] is not None and epochs[idx - 1] is not None:
            diff = epochs[idx] - epochs[idx - 1]
            deltas.append(round(diff, 1) if diff > 0 else 0.0)
        else:
            deltas.append(0.0)
    return deltas


def compute_median_dwell_sec(edges: List[Dict[str, Any]]) -> float:
    """Compute median positive dwell time across edges, ignoring 0-second hops.

    If hop_delta_sec is missing or zero on non-origin hops, derives the delta
    between consecutive chronologically sorted edges from timestamp_iso.
    """
    if not edges:
        return 0.0
    sorted_edges = sort_edges_chronologically(edges)
    effective_deltas = _compute_hop_deltas_for_edges(sorted_edges)
    positive = [d for d in effective_deltas if d > 0]
    if positive:
        return round(float(median(positive)), 1)
    # Fallback: span between consecutive timestamps even if duplicates exist
    epochs = [
        t for t in (_parse_iso_to_epoch(str(e.get("timestamp_iso", ""))) for e in sorted_edges)
        if t is not None
    ]
    ts_positive = [
        epochs[i] - epochs[i - 1]
        for i in range(1, len(epochs))
        if epochs[i] - epochs[i - 1] > 0
    ]
    if ts_positive:
        return round(float(median(ts_positive)), 1)
    return 0.0


def compute_disputed_flow_inr(edges: List[Dict[str, Any]]) -> float:
    return round(sum(float(e.get("amount_inr", 0.0)) for e in edges), 2)


def infer_role_hint(
    account_id: str,
    edges: List[Dict[str, Any]],
    chronological_rank: int,
    total_accounts: int,
) -> str:
    in_edges = [e for e in edges if e.get("receiver_id") == account_id]
    out_edges = [e for e in edges if e.get("sender_id") == account_id]
    if not in_edges and out_edges:
        return "VICTIM"
    if in_edges and not out_edges:
        return "CASHOUT"
    if len(in_edges) >= 2:
        return "CONSOLIDATOR"
    if chronological_rank <= max(1, total_accounts // 3):
        return "MULE_L1"
    return "MULE_L2"


def compute_first_seen_and_banks(
    accounts: List[str],
    edges: List[Dict[str, Any]],
    account_scores: Dict[str, Any],
) -> Tuple[Dict[str, str], Dict[str, str]]:
    first_seen: Dict[str, str] = {}
    bank_map: Dict[str, str] = {}

    for edge in edges:
        ts = str(edge.get("timestamp_iso", ""))
        s_id = str(edge.get("sender_id", ""))
        r_id = str(edge.get("receiver_id", ""))
        s_bank = str(edge.get("sender_bank", ""))
        r_bank = str(edge.get("receiver_bank", ""))

        if s_id:
            first_seen.setdefault(s_id, ts)
            if s_bank:
                bank_map.setdefault(s_id, s_bank)
        if r_id:
            first_seen.setdefault(r_id, ts)
            if r_bank:
                bank_map.setdefault(r_id, r_bank)

    for acc_id in accounts:
        score_obj = account_scores.get(acc_id, {})
        if isinstance(score_obj, dict) and score_obj.get("bank_id"):
            bank_map.setdefault(acc_id, str(score_obj["bank_id"]))
        first_seen.setdefault(acc_id, "9999-12-31T23:59:59Z")
        bank_map.setdefault(acc_id, "BANK_A")

    return first_seen, bank_map


def synthesize_ring_shap(
    score_entry: Dict[str, Any],
    account_scores: Dict[str, Any],
) -> List[Dict[str, Any]]:
    explicit = normalize_shap_reasons(score_entry.get("top_shap_reasons"))
    if explicit:
        return explicit

    # Fall back to aggregating strongest account-level SHAP features across ring members
    by_feature: Dict[str, Dict[str, Any]] = {}
    for acc_data in account_scores.values():
        if not isinstance(acc_data, dict):
            continue
        for reason in normalize_shap_reasons(acc_data.get("top_shap_reasons")):
            feat = reason["feature"]
            existing = by_feature.get(feat)
            if existing is None or abs(reason["contribution"]) > abs(existing["contribution"]):
                by_feature[feat] = reason

    ranked = sorted(by_feature.values(), key=lambda r: abs(r["contribution"]), reverse=True)
    return ranked[:5]


_ORIGIN_ROLES = frozenset({"ORIGIN", "SOURCE", "VICTIM", "CYCLE_ORIGIN"})
_SINK_ROLES = frozenset({"SINK", "CASHOUT"})


def _flow_role_tier(
    account_id: str,
    role_hint: str,
    in_deg: int,
    out_deg: int,
    cycle_origins: set[str],
) -> int:
    """Return flow tier: 0 = Origin/Source, 1 = Relay/Hub, 2 = Sink/Cash-out."""
    role_upper = role_hint.strip().upper()
    if role_upper in _ORIGIN_ROLES or account_id in cycle_origins:
        return 0
    if role_upper in _SINK_ROLES:
        return 2
    if in_deg == 0 and out_deg > 0:
        return 0
    if out_deg == 0 and in_deg > 0:
        return 2
    return 1


def _order_accounts_chronologically(
    accounts: List[str],
    sorted_edges: List[Dict[str, Any]],
    first_seen_map: Dict[str, str],
    account_scores: Dict[str, Dict[str, Any]],
    raw_cycle_flags: Any,
) -> List[str]:
    """Order accounts left-to-right by first timestamp, breaking ties by role/flow order."""
    in_deg: Dict[str, int] = {a: 0 for a in accounts}
    out_deg: Dict[str, int] = {a: 0 for a in accounts}
    first_send_ts: Dict[str, str] = {}
    first_recv_ts: Dict[str, str] = {}

    for edge in sorted_edges:
        ts = str(edge.get("timestamp_iso", ""))
        s_id = str(edge.get("sender_id", ""))
        r_id = str(edge.get("receiver_id", ""))
        if s_id:
            out_deg[s_id] = out_deg.get(s_id, 0) + 1
            first_send_ts.setdefault(s_id, ts)
        if r_id:
            in_deg[r_id] = in_deg.get(r_id, 0) + 1
            first_recv_ts.setdefault(r_id, ts)

    # Identify cycle origin(s): first sender of earliest edge in a pure cycle or first node in cycle_flags
    cycle_origins: set[str] = set()
    if isinstance(raw_cycle_flags, list):
        for item in raw_cycle_flags:
            if isinstance(item, dict):
                path = item.get("path") or item.get("nodes") or []
                if isinstance(path, list) and path:
                    cycle_origins.add(str(path[0]))
            elif isinstance(item, str):
                m = _CYCLE_STRING_RE.match(item.strip())
                if m:
                    segs = [seg.strip() for seg in m.group("path").split("->") if seg.strip()]
                    if segs:
                        cycle_origins.add(segs[0])
    if not cycle_origins and sorted_edges:
        has_pure_source = any(in_deg.get(a, 0) == 0 and out_deg.get(a, 0) > 0 for a in accounts)
        if not has_pure_source:
            first_sender = str(sorted_edges[0].get("sender_id", ""))
            if first_sender:
                cycle_origins.add(first_sender)

    def _sort_key(acc_id: str) -> Tuple[str, int, int, str, str]:
        first_ts = first_seen_map.get(acc_id, "9999-12-31T23:59:59Z")
        sc = account_scores.get(acc_id) or {}
        raw_role = str(sc.get("role_hint") or sc.get("role") or sc.get("ring_role") or "")
        tier = _flow_role_tier(
            acc_id,
            raw_role,
            in_deg.get(acc_id, 0),
            out_deg.get(acc_id, 0),
            cycle_origins,
        )
        # If two accounts share the exact same first timestamp (e.g., sender & receiver of T0 edge),
        # place the sender before the receiver so the edge flows left-to-right.
        sends_at_first = first_send_ts.get(acc_id) == first_ts
        recvs_at_first = first_recv_ts.get(acc_id) == first_ts
        sender_tie = 0 if (sends_at_first and not recvs_at_first) else (1 if sends_at_first else 2)
        send_ts = first_send_ts.get(acc_id, "9999-12-31T23:59:59Z")
        return (first_ts, tier, sender_tie, send_ts, acc_id)

    return sorted(accounts, key=_sort_key)


def build_normalized_ring_bundle(
    ring: Dict[str, Any],
    score_entry: Dict[str, Any],
    global_account_scores: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Merge a single raw ring, ring score entry, and account scores into a canonical bundle."""
    ring_id = str(ring.get("ring_id", "UNKNOWN"))
    typology = str(ring.get("typology", "UNKNOWN")).upper()
    community_id = int(ring.get("community_id", -1))

    raw_edges = [dict(e) for e in ring.get("edges", []) if isinstance(e, dict)]
    sorted_edges = sort_edges_chronologically(raw_edges)
    effective_deltas = _compute_hop_deltas_for_edges(sorted_edges)

    # Ensure all accounts referenced by edges are included
    seen_acc_order: List[str] = []
    for a in ring.get("accounts", []):
        a_str = str(a)
        if a_str not in seen_acc_order:
            seen_acc_order.append(a_str)
    for edge in sorted_edges:
        for key in ("sender_id", "receiver_id"):
            val = str(edge.get(key, ""))
            if val and val not in seen_acc_order:
                seen_acc_order.append(val)

    # Merge top-level account_scores (live engine schema) with any nested per-ring map (mock schema)
    nested_account_scores = score_entry.get("account_scores") or {}
    if not isinstance(nested_account_scores, dict):
        nested_account_scores = {}

    merged_account_scores: Dict[str, Dict[str, Any]] = {}
    for acc_id in seen_acc_order:
        if global_account_scores and isinstance(global_account_scores.get(acc_id), dict):
            merged_account_scores[acc_id] = global_account_scores[acc_id]
        if isinstance(nested_account_scores.get(acc_id), dict):
            combined = dict(merged_account_scores.get(acc_id, {}))
            combined.update(nested_account_scores[acc_id])
            merged_account_scores[acc_id] = combined

    first_seen_map, bank_map = compute_first_seen_and_banks(
        seen_acc_order, sorted_edges, merged_account_scores
    )

    ordered_account_ids = _order_accounts_chronologically(
        seen_acc_order,
        sorted_edges,
        first_seen_map,
        merged_account_scores,
        ring.get("cycle_flags"),
    )

    banks_set = set(str(b) for b in ring.get("banks", []) if b)
    for edge in sorted_edges:
        if edge.get("sender_bank"):
            banks_set.add(str(edge["sender_bank"]))
        if edge.get("receiver_bank"):
            banks_set.add(str(edge["receiver_bank"]))
    all_banks = sorted(banks_set)

    canonical_edges: List[Dict[str, Any]] = []
    for edge, hop_delta in zip(sorted_edges, effective_deltas):
        sb = str(edge.get("sender_bank", ""))
        rb = str(edge.get("receiver_bank", ""))
        canonical_edges.append(
            {
                "tx_id": str(edge.get("tx_id", "")),
                "timestamp_iso": str(edge.get("timestamp_iso", "")),
                "sender_id": str(edge.get("sender_id", "")),
                "sender_bank": sb,
                "receiver_id": str(edge.get("receiver_id", "")),
                "receiver_bank": rb,
                "amount_inr": round(float(edge.get("amount_inr", 0.0)), 2),
                "rail": str(edge.get("rail", "UNKNOWN")),
                "hop_delta_sec": hop_delta,
                "is_cross_bank": sb != rb,
                "is_external_stub_edge": False,
                "stub_side": None,
            }
        )

    cycle_flags = normalize_cycle_flags(ring.get("cycle_flags"), bank_map, canonical_edges)

    disputed_flow_raw = score_entry.get("disputed_flow_inr")
    if disputed_flow_raw is not None and float(disputed_flow_raw) > 0:
        disputed_flow_inr = round(float(disputed_flow_raw), 2)
    else:
        disputed_flow_inr = compute_disputed_flow_inr(canonical_edges)

    # Prefer engine median_dwell_sec ONLY when positive; otherwise compute from positive hop deltas / timestamps
    dwell_raw = score_entry.get("median_dwell_time_sec")
    if dwell_raw is None:
        dwell_raw = score_entry.get("median_dwell_sec")
    if dwell_raw is not None and float(dwell_raw) > 0:
        median_dwell_time_sec = round(float(dwell_raw), 1)
    else:
        median_dwell_time_sec = compute_median_dwell_sec(canonical_edges)

    enriched_accounts: List[Dict[str, Any]] = []
    computed_max_taint = 0.0

    for rank, acc_id in enumerate(ordered_account_ids):
        sc = merged_account_scores.get(acc_id) or {}
        bank_id = str(sc.get("bank_id") or bank_map.get(acc_id, "BANK_A"))
        acc_risk = round(float(sc.get("risk_score", 0.0)), 4)
        haircut_inr = round(float(sc.get("haircut_tainted_inr", 0.0)), 2)
        fifo_inr = round(float(sc.get("fifo_tainted_inr", 0.0)), 2)
        balance_inr = round(float(sc.get("account_balance_inr", 0.0)), 2)

        raw_taint_share = sc.get("taint_share_30d")
        if raw_taint_share is None:
            raw_taint_share = sc.get("taint_share")
        if raw_taint_share is not None:
            taint_share = min(1.0, max(0.0, round(float(raw_taint_share), 4)))
        elif balance_inr > 0:
            taint_share = min(1.0, round(haircut_inr / balance_inr, 4))
        else:
            taint_share = 0.0
        computed_max_taint = max(computed_max_taint, taint_share)

        role_hint = str(
            sc.get("role_hint")
            or sc.get("role")
            or sc.get("ring_role")
            or infer_role_hint(acc_id, canonical_edges, rank, len(ordered_account_ids))
        )
        action_band = normalize_action_band(sc.get("action_band"), acc_risk, taint_share)

        acc_payload: Dict[str, Any] = {
            "account_id": acc_id,
            "bank_id": bank_id,
            "first_seen_iso": first_seen_map.get(acc_id, ""),
            "chronological_rank": rank,
            "is_external_stub": False,
            "role_hint": role_hint,
            "risk_score": acc_risk,
            "haircut_tainted_inr": haircut_inr,
            "fifo_tainted_inr": fifo_inr,
            "account_balance_inr": balance_inr,
            "taint_share": taint_share,
            "action_band": action_band,
            "top_shap_reasons": normalize_shap_reasons(sc.get("top_shap_reasons")),
        }
        # Pass through optional rich engine fields safely when present
        for opt_key in (
            "ppr_exposure",
            "dwell_time_median_sec",
            "pass_through_ratio",
            "lien_recommended_inr",
            "reasons",
            "exonerating",
            "scorer",
        ):
            if opt_key in sc and sc[opt_key] is not None:
                acc_payload[opt_key] = sc[opt_key]

        enriched_accounts.append(acc_payload)

    ring_risk_raw = score_entry.get("risk_score")
    if ring_risk_raw is not None:
        ring_risk = round(float(ring_risk_raw), 4)
    elif enriched_accounts:
        ring_risk = round(max(a["risk_score"] for a in enriched_accounts), 4)
    else:
        ring_risk = 0.0

    max_taint_raw = score_entry.get("max_taint_share")
    max_taint_share = (
        round(float(max_taint_raw), 4)
        if max_taint_raw is not None
        else round(computed_max_taint, 4)
    )

    ring_action_band = normalize_action_band(
        score_entry.get("action_band"), ring_risk, max_taint_share
    )
    priority_score = round(ring_risk * disputed_flow_inr, 2)

    top_shap = synthesize_ring_shap(score_entry, merged_account_scores)

    ring_metrics: Dict[str, Any] = {
        "risk_score": ring_risk,
        "disputed_flow_inr": disputed_flow_inr,
        "median_dwell_time_sec": median_dwell_time_sec,
        "max_taint_share": max_taint_share,
        "priority_score": priority_score,
        "action_band": ring_action_band,
        "account_count": len(enriched_accounts),
        "bank_count": len(all_banks),
        "edge_count": len(canonical_edges),
        "cycle_count": len(cycle_flags),
    }
    if score_entry.get("disputed_flow_fifo_inr") is not None:
        ring_metrics["disputed_flow_fifo_inr"] = round(
            float(score_entry["disputed_flow_fifo_inr"]), 2
        )

    return {
        "ring_id": ring_id,
        "typology": typology,
        "community_id": community_id,
        "cycle_flags": cycle_flags,
        "banks": all_banks,
        "accounts": enriched_accounts,
        "edges": canonical_edges,
        "ring_metrics": ring_metrics,
        "top_shap_reasons": top_shap,
    }


def get_dataset_last_modified_iso() -> str:
    """Return UTC ISO-8601 timestamp of the latest mtime across active dataset files."""
    rings_path, scores_path, _data_source = _select_dataset_paths()
    latest_mtime_ns = max(rings_path.stat().st_mtime_ns, scores_path.stat().st_mtime_ns)
    return datetime.fromtimestamp(latest_mtime_ns / 1_000_000_000, tz=timezone.utc).isoformat()


def get_cached_bundles() -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]], str]:
    """Load and cache all normalized ring bundles atomically, invalidating on file changes."""
    rings_path, scores_path, data_source = _select_dataset_paths()
    r_mtime, r_size = _file_sig(rings_path)
    s_mtime, s_size = _file_sig(scores_path)
    cache_key = (data_source, r_mtime, r_size, s_mtime, s_size)

    with _CACHE_LOCK:
        cached = _BUNDLE_CACHE.get(cache_key)
        if cached is not None:
            bundles, index = cached
            return bundles, index, data_source

    rings_list = _extract_rings_list(_read_json(rings_path))
    scores_doc = _read_json(scores_path)
    ring_scores_map = _extract_scores_map(scores_doc)
    global_account_scores = _extract_account_scores_map(scores_doc)

    bundles: List[Dict[str, Any]] = []
    index: Dict[str, Dict[str, Any]] = {}
    for ring in rings_list:
        rid = str(ring.get("ring_id", ""))
        score_entry = ring_scores_map.get(rid, {})
        bundle = build_normalized_ring_bundle(ring, score_entry, global_account_scores)
        bundles.append(bundle)
        index[rid] = bundle

    with _CACHE_LOCK:
        _BUNDLE_CACHE.clear()
        _BUNDLE_CACHE[cache_key] = (bundles, index)
    return bundles, index, data_source
