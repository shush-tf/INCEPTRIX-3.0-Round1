"""FT-04 Multi-Bank Money-Mule Forensic Workstation API (FastAPI).

Endpoints:
  - GET /health
  - GET /alerts
  - GET /ring/{ring_id}?silo_bank=BANK_A
  - GET /export/{ring_id}
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

try:
    from api.data_loader import get_cached_bundles, get_dataset_last_modified_iso
except ImportError:
    from data_loader import get_cached_bundles, get_dataset_last_modified_iso

API_DIR = Path(__file__).resolve().parent
ROOT_DIR = API_DIR.parent
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"

_SIMULATE_LOCK = asyncio.Lock()
_SIMULATE_STATE: Dict[str, Any] = {
    "seed": 42,
    "running": False,
    "stage": "idle",
    "last_run_iso": None,
    "last_error": None,
}

app = FastAPI(
    title="FT-04 Interbank Forensic Ledger API",
    description="Explainable multi-bank money-mule and layered transaction network workstation API.",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _format_inr(amount: float) -> str:
    """Format INR value using Indian comma grouping (e.g., INR 4,85,000.00)."""
    sign = "-" if amount < 0 else ""
    value = abs(float(amount))
    int_part, dec_part = f"{value:.2f}".split(".")
    if len(int_part) > 3:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups: List[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        int_part = ",".join(reversed(groups)) + "," + last3
    return f"{sign}INR {int_part}.{dec_part}"


def _format_duration(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec} seconds"
    mins, rem_sec = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {rem_sec}s"
    hours, rem_min = divmod(mins, 60)
    return f"{hours}h {rem_min}m {rem_sec}s"


def _load_bundles() -> tuple[List[Dict[str, Any]], str]:
    bundles, _index, data_source = get_cached_bundles()
    return bundles, data_source


def _find_bundle(ring_id: str) -> tuple[Dict[str, Any], str]:
    _bundles, index, data_source = get_cached_bundles()
    bundle = index.get(ring_id)
    if bundle is not None:
        return bundle, data_source
    raise HTTPException(status_code=404, detail=f"Ring '{ring_id}' not found.")


@app.get("/health")
def health() -> Dict[str, Any]:
    bundles, data_source = _load_bundles()
    return {
        "status": "ok",
        "service": "ft04-forensic-ledger-api",
        "data_source": data_source,
        "ring_count": len(bundles),
        "timestamp_iso": datetime.now(timezone.utc).isoformat(),
    }


def _normalize_typology(value: str) -> str:
    return re.sub(r"[\s\-]+", "_", value.strip().upper())


@app.get("/alerts")
def get_alerts(
    limit: Annotated[Optional[int], Query(ge=1)] = None,
    min_score: Annotated[Optional[float], Query(ge=0.0, le=1.0)] = None,
    typology: Annotated[Optional[str], Query()] = None,
) -> Dict[str, Any]:
    """Return ranked alert triage queue filtered and sorted descending by risk_score."""
    bundles, data_source = _load_bundles()
    normalized_typology = (
        _normalize_typology(typology)
        if typology is not None and typology.strip()
        else None
    )
    alerts: List[Dict[str, Any]] = []

    for bundle in bundles:
        m = bundle["ring_metrics"]
        if min_score is not None and float(m["risk_score"]) < min_score:
            continue
        if (
            normalized_typology is not None
            and _normalize_typology(str(bundle["typology"])) != normalized_typology
        ):
            continue
        alerts.append(
            {
                "ring_id": bundle["ring_id"],
                "typology": bundle["typology"],
                "account_count": m["account_count"],
                "banks": bundle["banks"],
                "disputed_flow_inr": m["disputed_flow_inr"],
                "median_dwell_time_sec": m["median_dwell_time_sec"],
                "max_taint_share": m["max_taint_share"],
                "risk_score": m["risk_score"],
                "priority_score": m["priority_score"],
                "community_id": bundle["community_id"],
                "cycle_count": m["cycle_count"],
                "action_band": m["action_band"],
            }
        )

    alerts.sort(key=lambda item: (-float(item["risk_score"]), str(item["ring_id"])))
    total_matched = len(alerts)
    if limit is not None:
        alerts = alerts[:limit]

    return {
        "data_source": data_source,
        "generated_at_iso": get_dataset_last_modified_iso(),
        "total_rings": total_matched,
        "alerts": alerts,
    }


@app.get("/ring/{ring_id}")
def get_ring(
    ring_id: str,
    silo_bank: Annotated[
        Optional[str],
        Query(
            description="Single-Bank Silo Mode: filter strictly to transfers where sender_bank == silo_bank OR receiver_bank == silo_bank.",
        ),
    ] = None,
) -> Dict[str, Any]:
    """Return full merged ring object, optionally projected into Single-Bank Silo Mode."""
    bundle, data_source = _find_bundle(ring_id)

    all_banks: List[str] = list(bundle["banks"])
    all_edges: List[Dict[str, Any]] = list(bundle["edges"])
    all_accounts: List[Dict[str, Any]] = list(bundle["accounts"])
    total_flow_inr = round(sum(float(e["amount_inr"]) for e in all_edges), 2)

    if silo_bank and silo_bank.strip():
        target_bank = silo_bank.strip().upper()
        if target_bank not in all_banks:
            raise HTTPException(
                status_code=400,
                detail=f"Bank '{target_bank}' does not participate in ring '{ring_id}'. Participating banks: {all_banks}",
            )

        filtered_edges: List[Dict[str, Any]] = []
        touching_account_ids = set()
        visible_banks_set = {target_bank}

        for edge in all_edges:
            sb = edge["sender_bank"]
            rb = edge["receiver_bank"]
            if sb != target_bank and rb != target_bank:
                continue

            is_internal = sb == target_bank and rb == target_bank
            stub_side = None if is_internal else ("sender" if sb != target_bank else "receiver")
            edge_copy = dict(edge)
            edge_copy["is_external_stub_edge"] = not is_internal
            edge_copy["stub_side"] = stub_side
            filtered_edges.append(edge_copy)

            touching_account_ids.add(edge["sender_id"])
            touching_account_ids.add(edge["receiver_id"])
            visible_banks_set.add(sb)
            visible_banks_set.add(rb)

        filtered_accounts: List[Dict[str, Any]] = []
        for acc in all_accounts:
            if acc["account_id"] not in touching_account_ids:
                continue
            acc_copy = dict(acc)
            acc_copy["is_external_stub"] = acc["bank_id"] != target_bank
            filtered_accounts.append(acc_copy)

        visible_flow_inr = round(sum(float(e["amount_inr"]) for e in filtered_edges), 2)
        visibility_loss_pct = (
            round(max(0.0, (1.0 - (visible_flow_inr / total_flow_inr)) * 100.0), 1)
            if total_flow_inr > 0
            else 0.0
        )

        silo_context = {
            "active": True,
            "silo_bank": target_bank,
            "total_edges": len(all_edges),
            "visible_edges": len(filtered_edges),
            "total_accounts": len(all_accounts),
            "visible_accounts": len(filtered_accounts),
            "total_flow_inr": total_flow_inr,
            "visible_flow_inr": visible_flow_inr,
            "visibility_loss_pct": visibility_loss_pct,
        }

        return {
            "data_source": data_source,
            "ring_id": bundle["ring_id"],
            "typology": bundle["typology"],
            "community_id": bundle["community_id"],
            "cycle_flags": [],
            "banks": sorted(visible_banks_set),
            "all_banks": all_banks,
            "accounts": filtered_accounts,
            "edges": filtered_edges,
            "ring_metrics": bundle["ring_metrics"],
            "top_shap_reasons": bundle["top_shap_reasons"],
            "silo_context": silo_context,
        }

    silo_context = {
        "active": False,
        "silo_bank": None,
        "total_edges": len(all_edges),
        "visible_edges": len(all_edges),
        "total_accounts": len(all_accounts),
        "visible_accounts": len(all_accounts),
        "total_flow_inr": total_flow_inr,
        "visible_flow_inr": total_flow_inr,
        "visibility_loss_pct": 0.0,
    }

    return {
        "data_source": data_source,
        "ring_id": bundle["ring_id"],
        "typology": bundle["typology"],
        "community_id": bundle["community_id"],
        "cycle_flags": bundle["cycle_flags"],
        "banks": all_banks,
        "all_banks": all_banks,
        "accounts": all_accounts,
        "edges": all_edges,
        "ring_metrics": bundle["ring_metrics"],
        "top_shap_reasons": bundle["top_shap_reasons"],
        "silo_context": silo_context,
    }


def _build_sar_narrative(bundle: Dict[str, Any]) -> str:
    """Build a plain-text 5 W's + H SAR prose narrative with ZERO tables or pipe characters."""
    ring_id = bundle["ring_id"]
    typology = bundle["typology"]
    community_id = bundle["community_id"]
    banks = bundle["banks"]
    accounts = bundle["accounts"]
    edges = bundle["edges"]
    metrics = bundle["ring_metrics"]
    cycle_flags = bundle["cycle_flags"]
    top_shap = bundle["top_shap_reasons"]

    victims = [
        a["account_id"]
        for a in accounts
        if a["role_hint"] in ("VICTIM", "SOURCE")
    ]
    mules = [
        a["account_id"]
        for a in accounts
        if a["role_hint"] in ("MULE_L1", "MULE_L2", "SLEEPER_HUB", "CYCLE_ORIGIN", "RELAY", "MIXED")
    ]
    consolidators = [a["account_id"] for a in accounts if a["role_hint"] == "CONSOLIDATOR"]
    cashouts = [
        a["account_id"]
        for a in accounts
        if a["role_hint"] in ("CASHOUT", "SINK")
    ]
    rails = sorted({e["rail"] for e in edges})

    first_ts = edges[0]["timestamp_iso"] if edges else "undetermined timestamp"
    last_ts = edges[-1]["timestamp_iso"] if edges else "undetermined timestamp"

    highest_risk_acc = max(accounts, key=lambda a: a["risk_score"], default=None)
    top_driver_phrase = "rapid cross-bank pass-through velocity"
    if top_shap:
        d = top_shap[0]
        sign = "+" if d["contribution"] >= 0 else ""
        top_driver_phrase = (
            f"{d['feature']} observed at {d['display_value']} "
            f"(SHAP attribution {sign}{d['contribution']:.2f})"
        )

    cycle_clause = ""
    if cycle_flags:
        c = cycle_flags[0]
        if c.get("path"):
            path_phrase = " to ".join(c["path"])
            ratio_str = (
                f"{c['value_conservation_ratio'] * 100:.1f}%"
                if c.get("value_conservation_ratio") is not None
                else "high"
            )
            elapsed_str = (
                _format_duration(c["total_elapsed_sec"])
                if c.get("total_elapsed_sec") is not None
                else "a short interval"
            )
            cycle_clause = (
                f" Bounded temporal depth-first search additionally verified a causal round-trip "
                f"cycle ({c['cycle_id']}) moving across {path_phrase} with {ratio_str} principal "
                f"conservation completed within {elapsed_str}."
            )
        else:
            cycle_clause = f" Temporal cycle telemetry flagged {c['summary']}."

    total_haircut_inr = sum(a["haircut_tainted_inr"] for a in accounts)
    total_fifo_inr = sum(a["fifo_tainted_inr"] for a in accounts)
    total_balance_inr = sum(a["account_balance_inr"] for a in accounts)
    protected_clean_inr = max(0.0, total_balance_inr - total_haircut_inr)

    lines = [
        f"SUSPICIOUS ACTIVITY REPORT DOSSIER FOR CASE {ring_id}",
        (
            f"Typology Classification: {typology}. "
            f"Composite Risk Score: {metrics['risk_score']:.3f}. "
            f"Recommended Control Action: {metrics['action_band']}."
        ),
        "",
        "WHO",
        (
            f"This interbank money-mule network encompasses {len(accounts)} distinct accounts "
            f"operating across {len(banks)} participating banking institutions ({', '.join(banks)}). "
            f"Originating source or victim accounts identified in chronological sequence are "
            f"{', '.join(victims) if victims else 'unclassified inflow origins'}. "
            f"Intermediate relay and layering mule accounts include "
            f"{', '.join(mules) if mules else 'no separately tagged intermediary nodes'}. "
            f"Aggregation and consolidation accounts include "
            f"{', '.join(consolidators) if consolidators else 'none isolated'}, "
            f"terminating at cash-out endpoints "
            f"{', '.join(cashouts) if cashouts else 'pending terminal verification'}."
        ),
        "",
        "WHAT",
        (
            f"Temporal multigraph forensics isolated {len(edges)} chronologically chained "
            f"transfers representing {_format_inr(metrics['disputed_flow_inr'])} in aggregate "
            f"disputed fund movement assigned to typology {typology} within community cluster "
            f"{community_id}. Maximum account-level proportional Haircut taint reached "
            f"{metrics['max_taint_share'] * 100:.1f}%. Across all accounts in the network, "
            f"proportional Haircut taint totals {_format_inr(total_haircut_inr)} and chronological "
            f"FIFO taint totals {_format_inr(total_fifo_inr)} against aggregate balances of "
            f"{_format_inr(total_balance_inr)}, allowing targeted lien placement that protects "
            f"approximately {_format_inr(protected_clean_inr)} in co-mingled legitimate funds."
        ),
        "",
        "WHEN",
        (
            f"The chronologically ordered transaction sequence commenced at {first_ts} and "
            f"concluded at {last_ts}. Across sequential interbank hops, the median pass-through "
            f"dwell time was {_format_duration(metrics['median_dwell_time_sec'])}, reflecting "
            f"tightly choreographed relay execution inconsistent with normal retail banking behavior."
        ),
        "",
        "WHERE",
        (
            f"Fund dispersion and re-consolidation traversed domestic Indian clearing corridors "
            f"linking {', '.join(banks)} over payment rails {', '.join(rails)}. Single-bank silo "
            f"projection confirms that any individual bank inspecting its ledger in isolation loses "
            f"visibility into external multi-hop legs, demonstrating the operational necessity of "
            f"unified interbank telemetry."
        ),
        "",
        "WHY",
        (
            f"Case {ring_id} was prioritized for investigative review based on combined temporal "
            f"graph topology, rapid cross-institutional hop velocity, and TreeSHAP model attribution. "
            f"The primary ring-level risk driver was {top_driver_phrase}. The highest individual "
            f"account risk score was recorded on "
            f"{highest_risk_acc['account_id'] if highest_risk_acc else 'the terminal consolidator'} "
            f"at {highest_risk_acc['risk_score']:.2f} under bank "
            f"{highest_risk_acc['bank_id'] if highest_risk_acc else 'undetermined'}.{cycle_clause}"
        ),
        "",
        "HOW",
        (
            f"Illicit proceeds entered through initial source debits and were systematically routed "
            f"across {', '.join(rails)} with strictly monotonic timestamps, deliberate payment-rail "
            f"switching, and narrow value conservation margins before rapid aggregation and withdrawal. "
            f"Investigating officers are advised to execute {metrics['action_band']} measures calibrated "
            f"to each account's Haircut or FIFO taint ceiling as preserved in the cryptographic audit "
            f"trail snapshot attached to this regulatory export."
        ),
    ]

    narrative = "\n".join(lines)
    # Guarantee zero pipe characters in plain-text SAR narrative
    return narrative.replace("|", "-")


@app.get("/export/{ring_id}")
def export_ring(ring_id: str) -> Dict[str, Any]:
    """Generate a plain-text 5 W's + H SAR narrative (no tables) and SHA-256 audit trail."""
    bundle, data_source = _find_bundle(ring_id)
    generated_at_iso = datetime.now(timezone.utc).isoformat()
    narrative_text = _build_sar_narrative(bundle)

    audit_trail_snapshot = {
        "schema_version": "ft04-sar-audit-2.0",
        "generated_at_iso": generated_at_iso,
        "data_source": data_source,
        "ring_id": bundle["ring_id"],
        "typology": bundle["typology"],
        "community_id": bundle["community_id"],
        "banks": bundle["banks"],
        "ring_metrics": bundle["ring_metrics"],
        "cycle_flags": bundle["cycle_flags"],
        "top_shap_reasons": bundle["top_shap_reasons"],
        "accounts": bundle["accounts"],
        "edges": bundle["edges"],
    }

    canonical_payload = json.dumps(
        {
            "narrative_text": narrative_text,
            "audit_trail_snapshot": audit_trail_snapshot,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    sha256_checksum = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

    return {
        "ring_id": ring_id,
        "generated_at_iso": generated_at_iso,
        "sha256_checksum": sha256_checksum,
        "narrative_text": narrative_text,
        "audit_trail_snapshot": audit_trail_snapshot,
    }


async def _run_pipeline_step(stage: str, cmd: List[str]) -> None:
    """Execute one pipeline step asynchronously without blocking the event loop."""
    _SIMULATE_STATE["stage"] = stage
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(ROOT_DIR),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_bytes, stderr_bytes = await proc.communicate()
    if proc.returncode != 0:
        err_tail = (stderr_bytes or stdout_bytes).decode("utf-8", errors="replace").strip()[-600:]
        raise RuntimeError(f"Step '{stage}' failed (exit {proc.returncode}): {err_tail}")


@app.get("/simulate/status")
def simulate_status() -> Dict[str, Any]:
    """Return current seed and simulation progress state."""
    return {
        "seed": _SIMULATE_STATE["seed"],
        "running": _SIMULATE_STATE["running"],
        "stage": _SIMULATE_STATE["stage"],
        "last_run_iso": _SIMULATE_STATE["last_run_iso"] or get_dataset_last_modified_iso(),
        "last_error": _SIMULATE_STATE["last_error"],
    }


@app.post("/simulate")
async def simulate_dataset(
    seed: Annotated[
        int,
        Query(
            ge=0,
            le=2_147_483_647,
            description="Deterministic random seed passed to data/generate_data.py.",
        ),
    ] = 42,
) -> Dict[str, Any]:
    """Regenerate synthetic dataset with --seed and re-run PulseGraph + ClearScore."""
    if _SIMULATE_LOCK.locked():
        raise HTTPException(
            status_code=409,
            detail="A data regeneration run is already in progress. Please wait for it to finish.",
        )

    async with _SIMULATE_LOCK:
        started = time.monotonic()
        _SIMULATE_STATE["running"] = True
        _SIMULATE_STATE["last_error"] = None
        venv_python = ROOT_DIR / ".venv" / "bin" / "python"
        python_bin = str(venv_python) if venv_python.is_file() else sys.executable

        steps = [
            (
                "generating_data",
                [python_bin, str(ROOT_DIR / "data" / "generate_data.py"), "--seed", str(seed)],
            ),
            (
                "running_pulsegraph",
                [python_bin, str(ROOT_DIR / "engine" / "graph.py")],
            ),
            (
                "scoring",
                [python_bin, str(ROOT_DIR / "engine" / "scorer.py")],
            ),
        ]

        try:
            for stage, cmd in steps:
                await _run_pipeline_step(stage, cmd)

            bundles, _index, data_source = get_cached_bundles()
            generated_at_iso = get_dataset_last_modified_iso()
            high_risk_count = sum(
                1 for b in bundles if float(b["ring_metrics"]["risk_score"]) >= 0.85
            )
            cycle_ring_count = sum(
                1 for b in bundles if int(b["ring_metrics"]["cycle_count"]) > 0
            )
            elapsed_sec = round(time.monotonic() - started, 2)

            _SIMULATE_STATE["seed"] = seed
            _SIMULATE_STATE["stage"] = "idle"
            _SIMULATE_STATE["last_run_iso"] = generated_at_iso

            return {
                "status": "ok",
                "seed": seed,
                "data_source": data_source,
                "generated_at_iso": generated_at_iso,
                "ring_count": len(bundles),
                "high_risk_count": high_risk_count,
                "cycle_ring_count": cycle_ring_count,
                "elapsed_sec": elapsed_sec,
            }
        except Exception as exc:
            _SIMULATE_STATE["last_error"] = str(exc)
            _SIMULATE_STATE["stage"] = "error"
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        finally:
            _SIMULATE_STATE["running"] = False


# Serve built frontend bundle when available (enables single-port LAN deployment)
if FRONTEND_DIST.is_dir():
    _FRONTEND_DIST_RESOLVED = FRONTEND_DIST.resolve()
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path:
            try:
                candidate = (FRONTEND_DIST / full_path).resolve()
            except (OSError, ValueError):
                candidate = None
            if (
                candidate is not None
                and candidate.is_relative_to(_FRONTEND_DIST_RESOLVED)
                and candidate.is_file()
            ):
                return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
