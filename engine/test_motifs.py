"""Standalone in-memory test suite for engine/graph.py and engine/motifs.py.

Run directly without engine/__init__.py:
    python3 engine/test_motifs.py
"""

from __future__ import annotations

import ast
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.graph import TemporalMultigraph, build_rings_from_transactions
from engine.motifs import (
    detect_all_motifs,
    detect_causal_cycles,
    detect_passthrough_chains,
    detect_scatter_gather,
    detect_sleeper_wakeups,
    extract_nontrivial_sccs,
)

EXPECTED_RING_KEYS = {
    "ring_id",
    "typology",
    "accounts",
    "banks",
    "edges",
    "cycle_flags",
    "community_id",
}
EXPECTED_EDGE_KEYS = {
    "tx_id",
    "timestamp_iso",
    "sender_id",
    "sender_bank",
    "receiver_id",
    "receiver_bank",
    "amount_inr",
    "rail",
    "hop_delta_sec",
}
BANNED_IMPORT_SUBSTRINGS = (
    "louvain",
    "torch_geometric",
    "dgl",
    "spektral",
)
BANNED_IDENTIFIER_SUBSTRINGS = (
    "simple_cycles",
    "louvain",
    "torch_geometric",
)
BANNED_EXACT_IDENTIFIERS = {
    "GCNConv",
    "GATConv",
    "SAGEConv",
    "GINConv",
    "MessagePassing",
}
BANNED_STRING_SUBSTRINGS = (
    "simple_cycles",
    "louvain",
    "ground_truth.csv",
    "torch_geometric",
)


def _iso(base: datetime, offset_sec: int) -> str:
    return (base + timedelta(seconds=offset_sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_tx(
    tx_id: str,
    timestamp_iso: str,
    sender_id: str,
    sender_bank: str,
    receiver_id: str,
    receiver_bank: str,
    amount_inr: float,
    rail: str = "UPI_P2P",
    status: str = "COMPLETED",
) -> dict[str, Any]:
    return {
        "tx_id": tx_id,
        "timestamp_iso": timestamp_iso,
        "sender_id": sender_id,
        "sender_bank": sender_bank,
        "receiver_id": receiver_id,
        "receiver_bank": receiver_bank,
        "amount_inr": amount_inr,
        "rail": rail,
        "status": status,
    }


def _build_synthetic_transactions() -> list[dict[str, Any]]:
    """Build combined in-memory dataset covering all 4 core scenarios."""
    base = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    txs: list[dict[str, Any]] = []

    # 1. Scatter-gather ring: SG_SRC -> {SG_M1, SG_M2} -> SG_DST
    txs.extend(
        [
            _make_tx("TX_SG_01", _iso(base, 120), "SG_SRC", "HDFC", "SG_M1", "ICICI", 48500.0, "UPI_P2P"),
            _make_tx("TX_SG_02", _iso(base, 240), "SG_SRC", "HDFC", "SG_M2", "SBI", 50000.0, "UPI_P2P"),
            _make_tx("TX_SG_03", _iso(base, 900), "SG_M1", "ICICI", "SG_DST", "AXIS", 45000.0, "IMPS"),
            _make_tx("TX_SG_04", _iso(base, 1440), "SG_M2", "SBI", "SG_DST", "AXIS", 47000.0, "NEFT"),
        ]
    )

    # 2. Valid causal 3-hop cycle: CYC_A -> CYC_B -> CYC_C -> CYC_A (t1 < t2 < t3, 70%-105% conserved)
    cyc_base = base + timedelta(hours=1)
    txs.extend(
        [
            _make_tx("TX_CYC_01", _iso(cyc_base, 0), "CYC_A", "HDFC", "CYC_B", "KOTAK", 80000.0, "IMPS"),
            _make_tx("TX_CYC_02", _iso(cyc_base, 600), "CYC_B", "KOTAK", "CYC_C", "SBI", 76000.0, "UPI_P2P"),
            _make_tx("TX_CYC_03", _iso(cyc_base, 1500), "CYC_C", "SBI", "CYC_A", "HDFC", 72000.0, "NEFT"),
        ]
    )

    # 3. Non-causal 3-node loop (backward timestamps, spaced >1h apart so it is also not a rapid pass-through chain)
    #    NC_A -> NC_B at +10000s, NC_B -> NC_C at +5000s, NC_C -> NC_A at +0s (all inside 72h window)
    nc_base = base + timedelta(hours=2)
    txs.extend(
        [
            _make_tx("TX_NC_01", _iso(nc_base, 10000), "NC_A", "PNB", "NC_B", "BOB", 30000.0, "IMPS"),
            _make_tx("TX_NC_02", _iso(nc_base, 5000), "NC_B", "BOB", "NC_C", "CANARA", 29000.0, "IMPS"),
            _make_tx("TX_NC_03", _iso(nc_base, 0), "NC_C", "CANARA", "NC_A", "PNB", 28000.0, "IMPS"),
        ]
    )

    # 4. Payroll star: PAYROLL_CORP -> EMP_01 .. EMP_15 (1-to-15 fan-out, no return/forwarding)
    pay_base = base + timedelta(hours=3)
    emp_banks = ["SBI", "HDFC", "ICICI", "AXIS", "KOTAK"]
    for i in range(1, 16):
        txs.append(
            _make_tx(
                f"TX_PAY_{i:02d}",
                _iso(pay_base, i * 15),
                "PAYROLL_CORP",
                "SBI",
                f"EMP_{i:02d}",
                emp_banks[(i - 1) % len(emp_banks)],
                45000.0 + (i * 500.0),
                "NEFT",
            )
        )

    return txs


def validate_output_schema(output: dict[str, Any]) -> None:
    assert isinstance(output, dict), f"Top-level output must be dict, got {type(output)}"
    assert "rings" in output, "Top-level output missing 'rings' key"
    rings = output["rings"]
    assert isinstance(rings, list), f"'rings' must be list, got {type(rings)}"

    for idx, ring in enumerate(rings):
        assert isinstance(ring, dict), f"Ring[{idx}] must be dict"
        assert set(ring.keys()) == EXPECTED_RING_KEYS, (
            f"Ring[{idx}] keys mismatch: got {set(ring.keys())}, expected {EXPECTED_RING_KEYS}"
        )
        assert isinstance(ring["ring_id"], str) and ring["ring_id"], f"Ring[{idx}].ring_id invalid"
        assert isinstance(ring["typology"], str) and ring["typology"], f"Ring[{idx}].typology invalid"
        assert isinstance(ring["accounts"], list) and all(isinstance(a, str) for a in ring["accounts"]), (
            f"Ring[{idx}].accounts must be list[str]"
        )
        assert isinstance(ring["banks"], list) and all(isinstance(b, str) for b in ring["banks"]), (
            f"Ring[{idx}].banks must be list[str]"
        )
        assert isinstance(ring["cycle_flags"], list) and all(isinstance(f, str) for f in ring["cycle_flags"]), (
            f"Ring[{idx}].cycle_flags must be list[str]"
        )
        assert isinstance(ring["community_id"], int) and not isinstance(ring["community_id"], bool), (
            f"Ring[{idx}].community_id must be int"
        )
        assert isinstance(ring["edges"], list) and len(ring["edges"]) > 0, (
            f"Ring[{idx}].edges must be non-empty list[dict]"
        )

        for e_idx, edge in enumerate(ring["edges"]):
            assert isinstance(edge, dict), f"Ring[{idx}].edges[{e_idx}] must be dict"
            assert set(edge.keys()) == EXPECTED_EDGE_KEYS, (
                f"Ring[{idx}].edges[{e_idx}] keys mismatch: got {set(edge.keys())}, expected {EXPECTED_EDGE_KEYS}"
            )
            for str_key in (
                "tx_id",
                "timestamp_iso",
                "sender_id",
                "sender_bank",
                "receiver_id",
                "receiver_bank",
                "rail",
            ):
                assert isinstance(edge[str_key], str), (
                    f"Ring[{idx}].edges[{e_idx}].{str_key} must be str, got {type(edge[str_key])}"
                )
            assert isinstance(edge["amount_inr"], float), (
                f"Ring[{idx}].edges[{e_idx}].amount_inr must be float, got {type(edge['amount_inr'])}"
            )
            assert isinstance(edge["hop_delta_sec"], int) and not isinstance(edge["hop_delta_sec"], bool), (
                f"Ring[{idx}].edges[{e_idx}].hop_delta_sec must be int, got {type(edge['hop_delta_sec'])}"
            )


def test_sliding_window_and_parallel_edges() -> None:
    base = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    g = TemporalMultigraph(window_hours=72.0)

    # Non-COMPLETED statuses must be skipped
    assert g.add_transaction(_make_tx("TX_FAIL", _iso(base, 0), "A", "SBI", "B", "HDFC", 1000.0, status="FAILED")) is False
    assert g.add_transaction(_make_tx("TX_BLK", _iso(base, 1), "A", "SBI", "B", "HDFC", 1000.0, status="BLOCKED")) is False
    assert len(g.get_active_edges()) == 0

    # Parallel multi-edges between same (sender_id, receiver_id) must both be retained
    assert g.add_transaction(_make_tx("TX_PAR_1", _iso(base, 0), "P_SRC", "HDFC", "P_DST", "ICICI", 12000.0, "UPI_P2P")) is True
    assert g.add_transaction(_make_tx("TX_PAR_2", _iso(base, 60), "P_SRC", "HDFC", "P_DST", "ICICI", 15000.0, "IMPS")) is True
    active = g.get_active_edges()
    assert len(active) == 2, f"Expected 2 parallel edges, got {len(active)}"
    assert {e["tx_id"] for e in active} == {"TX_PAR_1", "TX_PAR_2"}
    assert len(g.out_adj["P_SRC"]) == 2
    assert len(g.in_adj["P_DST"]) == 2

    # Edge >72h older than latest edge must be evicted; edge within 72h must be retained
    assert g.add_transaction(_make_tx("TX_MID", _iso(base, 2 * 3600), "M_SRC", "SBI", "M_DST", "AXIS", 9000.0)) is True
    assert g.add_transaction(_make_tx("TX_NEW", _iso(base, 73 * 3600), "N_SRC", "AXIS", "N_DST", "KOTAK", 8000.0)) is True
    active_after = g.get_active_edges()
    active_ids = {e["tx_id"] for e in active_after}
    assert "TX_PAR_1" not in active_ids, "Edge >72h old (TX_PAR_1) should be evicted"
    assert "TX_PAR_2" not in active_ids, "Edge >72h old (TX_PAR_2) should be evicted"
    assert "TX_MID" in active_ids, "Edge 71h old (TX_MID) should remain active"
    assert "TX_NEW" in active_ids, "Latest edge (TX_NEW) should remain active"
    assert len(g.out_adj.get("P_SRC", [])) == 0, "Evicted sender should have empty out_adj"
    assert len(g.in_adj.get("P_DST", [])) == 0, "Evicted receiver should have empty in_adj"


def test_direct_motifs_interfaces() -> None:
    base = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)

    # Tight non-causal loop check (1000s / 500s / 200s) directly against detect_causal_cycles
    g_nc = TemporalMultigraph(window_hours=72.0)
    g_nc.add_transactions(
        [
            _make_tx("TX_TNC_1", _iso(base, 1000), "NC_A", "PNB", "NC_B", "BOB", 50000.0),
            _make_tx("TX_TNC_2", _iso(base, 500), "NC_B", "BOB", "NC_C", "CANARA", 49000.0),
            _make_tx("TX_TNC_3", _iso(base, 200), "NC_C", "CANARA", "NC_A", "PNB", 48000.0),
        ]
    )
    nc_cycles = detect_causal_cycles(g_nc.out_adj)
    assert nc_cycles == [], f"Tight backward loop must produce no causal cycles, got {nc_cycles}"

    # Direct detect_passthrough_chains & detect_all_motifs check
    g_pt = TemporalMultigraph(window_hours=72.0)
    g_pt.add_transactions(
        [
            _make_tx("TX_PT_1", _iso(base, 0), "PT_A", "HDFC", "PT_B", "SBI", 40000.0),
            _make_tx("TX_PT_2", _iso(base, 120), "PT_B", "SBI", "PT_C", "AXIS", 38000.0),
            _make_tx("TX_PT_3", _iso(base, 240), "PT_C", "AXIS", "PT_D", "ICICI", 36000.0),
        ]
    )
    pt_chains = detect_passthrough_chains(g_pt.out_adj, g_pt.in_adj)
    assert len(pt_chains) >= 1, "Expected pass-through chain to be detected"
    assert any(set(["PT_A", "PT_B", "PT_C"]).issubset(set(c["accounts"])) for c in pt_chains)

    # Direct detect_sleeper_wakeups check (dormancy + micro-test + high-value drain)
    sl_txs = [
        _make_tx("TX_SL_MICRO", _iso(base, 0), "SL_ACC", "SBI", "SL_DST", "AXIS", 100.0, "UPI_P2P"),
        _make_tx("TX_SL_DRAIN", _iso(base, 300), "SL_ACC", "SBI", "SL_DST", "AXIS", 50000.0, "IMPS"),
    ]
    g_sl = TemporalMultigraph(window_hours=72.0)
    g_sl.add_transactions(sl_txs)
    sl_accounts = {"SL_ACC": {"account_id": "SL_ACC", "open_date": "2026-09-01"}}
    sleepers = detect_sleeper_wakeups(g_sl.get_active_edges(), accounts=sl_accounts)
    assert len(sleepers) == 1, f"Expected 1 sleeper wakeup, got {sleepers}"
    assert sleepers[0]["typology"] == "SLEEPER_DRAIN"
    assert "SL_ACC" in sleepers[0]["accounts"]
    assert sleepers[0]["edges"][0]["hop_delta_sec"] == 0
    assert sleepers[0]["edges"][1]["hop_delta_sec"] == 300

    all_m = detect_all_motifs(g_sl.out_adj, g_sl.in_adj, g_sl.get_active_edges(), accounts=sl_accounts)
    assert set(all_m.keys()) == {"cycles", "scatter_gather", "passthrough_chains", "sleeper_wakeups"}


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    ids.add(id(val))
    return ids


def test_static_anti_slop_bans() -> None:
    targets = [REPO_ROOT / "engine" / "graph.py", REPO_ROOT / "engine" / "motifs.py"]
    violations: list[str] = []

    for path in targets:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        doc_ids = _docstring_node_ids(tree)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    low = alias.name.lower()
                    for banned in BANNED_IMPORT_SUBSTRINGS:
                        if banned in low:
                            violations.append(f"{path.name}:{node.lineno}: banned import '{alias.name}'")
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                for banned in BANNED_IMPORT_SUBSTRINGS:
                    if banned in mod:
                        violations.append(f"{path.name}:{node.lineno}: banned import-from '{node.module}'")
                for alias in node.names:
                    low = alias.name.lower()
                    for banned in BANNED_IDENTIFIER_SUBSTRINGS:
                        if banned in low:
                            violations.append(f"{path.name}:{node.lineno}: banned imported name '{alias.name}'")
            elif isinstance(node, ast.Attribute):
                low = node.attr.lower()
                for banned in BANNED_IDENTIFIER_SUBSTRINGS:
                    if banned in low:
                        violations.append(f"{path.name}:{node.lineno}: banned attribute '{node.attr}'")
                if node.attr in BANNED_EXACT_IDENTIFIERS:
                    violations.append(f"{path.name}:{node.lineno}: banned GNN symbol '{node.attr}'")
            elif isinstance(node, ast.Name):
                low = node.id.lower()
                for banned in BANNED_IDENTIFIER_SUBSTRINGS:
                    if banned in low:
                        violations.append(f"{path.name}:{node.lineno}: banned identifier '{node.id}'")
                if node.id in BANNED_EXACT_IDENTIFIERS:
                    violations.append(f"{path.name}:{node.lineno}: banned GNN symbol '{node.id}'")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
                low = node.value.lower()
                for banned in BANNED_STRING_SUBSTRINGS:
                    if banned in low:
                        violations.append(f"{path.name}:{node.lineno}: banned string literal {node.value!r}")

    assert not violations, "Anti-slop ban violations found:\n" + "\n".join(violations)


def test_combined_scenarios_and_schema() -> dict[str, Any]:
    txs = _build_synthetic_transactions()

    # Check graph + Tarjan SCC pruning directly
    g = TemporalMultigraph(window_hours=72.0)
    added = g.add_transactions(txs)
    assert added == len(txs), f"Expected all {len(txs)} transactions added, got {added}"

    sccs = extract_nontrivial_sccs(g.nodes, g.out_adj)
    scc_union = set().union(*sccs) if sccs else set()

    payroll_accounts = {"PAYROLL_CORP"} | {f"EMP_{i:02d}" for i in range(1, 16)}
    assert scc_union.isdisjoint(payroll_accounts), (
        f"Payroll accounts leaked into non-trivial SCCs: {scc_union & payroll_accounts}"
    )
    assert {"CYC_A", "CYC_B", "CYC_C"}.issubset(scc_union), "Causal cycle nodes missing from non-trivial SCCs"

    # Check scatter-gather detector directly
    sg_motifs = detect_scatter_gather(g.out_adj, g.in_adj)
    assert any(
        m["typology"] == "SCATTER_GATHER" and {"SG_SRC", "SG_M1", "SG_M2", "SG_DST"}.issubset(set(m["accounts"]))
        for m in sg_motifs
    ), f"Expected scatter-gather motif not found in {sg_motifs}"
    assert all(
        payroll_accounts.isdisjoint(set(m["accounts"])) for m in sg_motifs
    ), "Payroll star falsely flagged by detect_scatter_gather"

    # Check causal cycle detector directly
    cyc_motifs = detect_causal_cycles(g.out_adj)
    assert any(
        {"CYC_A", "CYC_B", "CYC_C"} == set(m["accounts"]) for m in cyc_motifs
    ), f"Expected causal 3-hop cycle not found in {cyc_motifs}"
    nc_accounts = {"NC_A", "NC_B", "NC_C"}
    assert all(
        nc_accounts.isdisjoint(set(m["accounts"])) for m in cyc_motifs
    ), f"Non-causal loop leaked into detect_causal_cycles: {cyc_motifs}"

    # Run full in-memory pipeline
    output = build_rings_from_transactions(txs, window_hours=72.0)
    validate_output_schema(output)

    rings = output["rings"]
    all_ring_accounts = {acc for ring in rings for acc in ring["accounts"]}

    # Scenario 1: scatter-gather ring
    sg_rings = [
        r for r in rings
        if r["typology"] == "SCATTER_GATHER" and {"SG_SRC", "SG_M1", "SG_M2", "SG_DST"}.issubset(set(r["accounts"]))
    ]
    assert len(sg_rings) == 1, f"Expected exactly 1 SCATTER_GATHER ring, got {sg_rings}"
    sg_edges_by_id = {e["tx_id"]: e for e in sg_rings[0]["edges"]}
    assert sg_edges_by_id["TX_SG_03"]["hop_delta_sec"] == 780, (
        f"Expected TX_SG_03 hop_delta_sec == 780, got {sg_edges_by_id['TX_SG_03']['hop_delta_sec']}"
    )
    assert sg_edges_by_id["TX_SG_04"]["hop_delta_sec"] == 1200, (
        f"Expected TX_SG_04 hop_delta_sec == 1200, got {sg_edges_by_id['TX_SG_04']['hop_delta_sec']}"
    )

    # Scenario 2: valid causal 3-hop cycle
    cyc_rings = [
        r for r in rings
        if r["typology"] == "CYCLE" and {"CYC_A", "CYC_B", "CYC_C"}.issubset(set(r["accounts"]))
    ]
    assert len(cyc_rings) == 1, f"Expected exactly 1 CYCLE ring, got {cyc_rings}"
    assert len(cyc_rings[0]["cycle_flags"]) >= 1, "CYCLE ring must have non-empty cycle_flags"
    cyc_edges_by_id = {e["tx_id"]: e for e in cyc_rings[0]["edges"]}
    assert cyc_edges_by_id["TX_CYC_01"]["hop_delta_sec"] == 0, "Cycle hop 1 hop_delta_sec should be 0"
    assert cyc_edges_by_id["TX_CYC_02"]["hop_delta_sec"] == 600, "Cycle hop 2 hop_delta_sec should be 600"
    assert cyc_edges_by_id["TX_CYC_03"]["hop_delta_sec"] == 900, "Cycle hop 3 hop_delta_sec should be 900"

    # Scenario 3: non-causal 3-node loop ignored
    assert all_ring_accounts.isdisjoint(nc_accounts), (
        f"Non-causal accounts leaked into rings: {all_ring_accounts & nc_accounts}"
    )

    # Scenario 4: payroll star ignored
    assert all_ring_accounts.isdisjoint(payroll_accounts), (
        f"Payroll star accounts leaked into rings: {all_ring_accounts & payroll_accounts}"
    )

    # Expect exactly the 2 true suspicious rings
    assert len(rings) == 2, f"Expected exactly 2 output rings (SG + CYCLE), got {len(rings)}: {rings}"

    return output


def test_negative_precision_guardrails() -> None:
    base = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Benign 2-in / 2-out daily account must NOT produce a GATHER_SCATTER motif or ring
    benign_gs_txs = [
        _make_tx("TX_BGS_IN1", _iso(base, 0), "BGS_S1", "HDFC", "BGS_MID", "SBI", 12000.0, "UPI_P2P"),
        _make_tx("TX_BGS_IN2", _iso(base, 600), "BGS_S2", "ICICI", "BGS_MID", "SBI", 15000.0, "UPI_P2P"),
        _make_tx("TX_BGS_OUT1", _iso(base, 4200), "BGS_MID", "SBI", "BGS_T1", "AXIS", 13000.0, "IMPS"),
        _make_tx("TX_BGS_OUT2", _iso(base, 4800), "BGS_MID", "SBI", "BGS_T2", "KOTAK", 13500.0, "IMPS"),
    ]
    g_bgs = TemporalMultigraph(window_hours=72.0)
    g_bgs.add_transactions(benign_gs_txs)
    gs_motifs = [
        m
        for m in detect_scatter_gather(g_bgs.out_adj, g_bgs.in_adj)
        if m["typology"] == "GATHER_SCATTER"
    ]
    assert gs_motifs == [], f"Benign 2-in/2-out account falsely triggered GATHER_SCATTER: {gs_motifs}"
    bgs_out = build_rings_from_transactions(benign_gs_txs, window_hours=72.0)
    validate_output_schema(bgs_out)
    assert not any(
        r["typology"] == "GATHER_SCATTER" for r in bgs_out["rings"]
    ), f"Benign 2-in/2-out account leaked into GATHER_SCATTER ring: {bgs_out['rings']}"

    # 2. Non-dormant account (active within 14d) with telemetry-only risk must NOT produce SLEEPER_DRAIN
    active_sl_txs = [
        _make_tx("TX_ACT_PREV", _iso(base, -2 * 86400), "ACT_PEER", "HDFC", "ACT_ACC", "SBI", 5000.0, "UPI_P2P"),
        _make_tx("TX_ACT_MICRO", _iso(base, 0), "ACT_ACC", "SBI", "ACT_DST", "AXIS", 100.0, "UPI_P2P"),
        _make_tx("TX_ACT_DRAIN", _iso(base, 300), "ACT_ACC", "SBI", "ACT_DST", "AXIS", 50000.0, "IMPS"),
    ]
    active_accounts = {"ACT_ACC": {"account_id": "ACT_ACC", "open_date": "2026-09-01"}}
    active_telemetry = {
        "TX_ACT_MICRO": {"tx_id": "TX_ACT_MICRO", "is_new_beneficiary": True, "session_rat_flag": False},
        "TX_ACT_DRAIN": {"tx_id": "TX_ACT_DRAIN", "is_new_beneficiary": True, "session_rat_flag": False},
    }
    g_act = TemporalMultigraph(window_hours=72.0)
    g_act.add_transactions(active_sl_txs)
    act_sleepers = detect_sleeper_wakeups(
        g_act.get_active_edges(),
        accounts=active_accounts,
        telemetry=active_telemetry,
    )
    assert act_sleepers == [], f"Non-dormant account with telemetry-only risk falsely triggered SLEEPER_DRAIN: {act_sleepers}"
    act_out = build_rings_from_transactions(
        active_sl_txs,
        accounts=active_accounts,
        telemetry=active_telemetry,
        window_hours=72.0,
    )
    validate_output_schema(act_out)
    assert not any(
        r["typology"] == "SLEEPER_DRAIN" for r in act_out["rings"]
    ), f"Non-dormant account leaked into SLEEPER_DRAIN ring: {act_out['rings']}"


def test_non_finite_and_non_positive_amounts_skipped() -> None:
    """NaN, inf, -inf, 0.0, and -10.0 amounts must be skipped cleanly across all motif detectors."""
    base = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    bad_amounts = [float("nan"), float("inf"), float("-inf"), 0.0, -10.0]

    for idx, bad_amt in enumerate(bad_amounts):
        # 3-hop cycle with a bad amount must never produce a causal cycle
        cyc_txs = [
            _make_tx(f"TX_BAD_C1_{idx}", _iso(base, 0), "BC_A", "HDFC", "BC_B", "SBI", bad_amt),
            _make_tx(f"TX_BAD_C2_{idx}", _iso(base, 600), "BC_B", "SBI", "BC_C", "AXIS", bad_amt),
            _make_tx(f"TX_BAD_C3_{idx}", _iso(base, 1200), "BC_C", "AXIS", "BC_A", "HDFC", bad_amt),
        ]
        g = TemporalMultigraph(window_hours=72.0)
        g.add_transactions(cyc_txs)
        assert detect_causal_cycles(g.out_adj) == [], f"Bad amount {bad_amt!r} leaked into detect_causal_cycles"
        assert detect_scatter_gather(g.out_adj, g.in_adj) == [], f"Bad amount {bad_amt!r} leaked into detect_scatter_gather"
        assert detect_passthrough_chains(g.out_adj, g.in_adj) == [], f"Bad amount {bad_amt!r} leaked into detect_passthrough_chains"
        assert detect_sleeper_wakeups(
            g.get_active_edges(),
            accounts={"BC_A": {"account_id": "BC_A", "open_date": "2026-09-01"}},
        ) == [], f"Bad amount {bad_amt!r} leaked into detect_sleeper_wakeups"


def test_empty_and_self_loop_graphs() -> None:
    """Empty transaction streams and single-node self-loops must not crash or emit false rings."""
    assert build_rings_from_transactions([]) == {"rings": []}
    empty_motifs = detect_all_motifs({}, {}, [])
    assert all(len(v) == 0 for v in empty_motifs.values())

    base = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    self_txs = [
        _make_tx("TX_SELF_1", _iso(base, 0), "SELF_A", "SBI", "SELF_A", "SBI", 50.0, "UPI_P2P"),
        _make_tx("TX_SELF_2", _iso(base, 600), "SELF_A", "SBI", "SELF_A", "SBI", 50000.0, "IMPS"),
        _make_tx("TX_SELF_3", _iso(base, 1200), "SELF_A", "SBI", "SELF_A", "SBI", 49000.0, "IMPS"),
    ]
    g_self = TemporalMultigraph(window_hours=72.0)
    g_self.add_transactions(self_txs)
    assert detect_causal_cycles(g_self.out_adj) == []
    assert detect_scatter_gather(g_self.out_adj, g_self.in_adj) == []
    assert detect_passthrough_chains(g_self.out_adj, g_self.in_adj) == []
    assert detect_sleeper_wakeups(
        g_self.get_active_edges(),
        accounts={"SELF_A": {"account_id": "SELF_A", "open_date": "2026-09-01"}},
    ) == []
    assert build_rings_from_transactions(
        self_txs,
        accounts={"SELF_A": {"account_id": "SELF_A", "open_date": "2026-09-01"}},
    ) == {"rings": []}


def main() -> None:
    test_sliding_window_and_parallel_edges()
    print("[PASS] Sliding-window eviction, status filtering, and parallel multi-edge preservation")

    test_direct_motifs_interfaces()
    print("[PASS] Direct motif interfaces (tight non-causal loop, pass-through chain, sleeper wakeup, detect_all_motifs)")

    test_negative_precision_guardrails()
    print("[PASS] Negative precision guardrails (benign 2-in/2-out GS & non-dormant telemetry-only sleeper)")

    test_non_finite_and_non_positive_amounts_skipped()
    print("[PASS] Non-finite and non-positive amounts (NaN, inf, -inf, 0.0, -10.0) skipped cleanly")

    test_empty_and_self_loop_graphs()
    print("[PASS] Empty graphs and single-node self-loops handled without false cycles or rings")

    test_static_anti_slop_bans()
    print("[PASS] Static anti-slop ban scan (engine/graph.py & engine/motifs.py)")

    output = test_combined_scenarios_and_schema()
    print("[PASS] All 4 scenarios (SG, causal cycle, non-causal loop, payroll star) + strict CONTRACT_AAYUSH schema")

    print("\n--- SAMPLE out_rings.json ---")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
