"""Deterministic temporal graph motif extractors for FT-04 mule detection.

Pure Python standard-library implementation operating on canonical directed
multigraph edge dictionaries without third-party graph dependencies.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable

_DEFAULT_WINDOW_SEC = 72 * 3600


def parse_iso_timestamp(timestamp_iso: str) -> float:
    """Parse an ISO-8601 timestamp string into UTC POSIX epoch seconds."""
    text = str(timestamp_iso).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.timestamp()


def _edge_ts(edge: dict[str, Any]) -> float:
    ts = edge.get("timestamp_sec")
    if ts is not None:
        return float(ts)
    return parse_iso_timestamp(edge["timestamp_iso"])


def _edge_amount(edge: dict[str, Any]) -> float:
    return float(edge["amount_inr"])


def _copy_edge_with_delta(edge: dict[str, Any], hop_delta_sec: int) -> dict[str, Any]:
    copied = dict(edge)
    copied["hop_delta_sec"] = int(hop_delta_sec)
    return copied


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "t"}
    return bool(value)


def _min_rotate(seq: tuple[str, ...]) -> tuple[str, ...]:
    n = len(seq)
    if n <= 1:
        return seq
    min_val = min(seq)
    candidates = [
        seq[i:] + seq[:i] for i in range(n) if seq[i] == min_val
    ]
    return min(candidates)


def _compute_total_degrees_from_out(
    out_adj: dict[str, list[dict[str, Any]]],
) -> dict[str, int]:
    total_deg: dict[str, int] = defaultdict(int)
    for u, edges in out_adj.items():
        total_deg[u] += len(edges)
        for edge in edges:
            total_deg[edge["receiver_id"]] += 1
    return total_deg


def _compute_total_degrees(
    out_adj: dict[str, list[dict[str, Any]]],
    in_adj: dict[str, list[dict[str, Any]]],
) -> dict[str, int]:
    nodes = set(out_adj.keys()) | set(in_adj.keys())
    for u, edges in out_adj.items():
        for edge in edges:
            nodes.add(edge["receiver_id"])
    for v, edges in in_adj.items():
        for edge in edges:
            nodes.add(edge["sender_id"])
    return {
        node: len(out_adj.get(node, ())) + len(in_adj.get(node, ()))
        for node in nodes
    }


def _has_risky_telemetry(
    tx_id: str,
    telemetry: dict[str, dict[str, Any]] | None,
) -> bool:
    if not telemetry:
        return False
    rec = telemetry.get(tx_id)
    if not rec:
        return False
    return _is_truthy(rec.get("is_new_beneficiary")) or _is_truthy(
        rec.get("session_rat_flag")
    )


def tarjan_scc(
    nodes: Iterable[str],
    out_adj: dict[str, list[dict[str, Any]]],
) -> list[set[str]]:
    """Iterative O(V + E) Tarjan's strongly connected components algorithm.

    Includes all nodes from `nodes` as well as all endpoint nodes appearing in
    `out_adj`.
    """
    seen: set[str] = set()
    all_nodes: list[str] = []

    def _add_node(node: str) -> None:
        if node not in seen:
            seen.add(node)
            all_nodes.append(node)

    for node in nodes:
        _add_node(node)
    for u, edges in out_adj.items():
        _add_node(u)
        for edge in edges:
            _add_node(edge["receiver_id"])

    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    tarjan_stack: list[str] = []
    sccs: list[set[str]] = []

    for start in all_nodes:
        if start in indices:
            continue

        indices[start] = lowlink[start] = index_counter
        index_counter += 1
        tarjan_stack.append(start)
        on_stack.add(start)

        call_stack: list[list[Any]] = [[start, out_adj.get(start, ()), 0]]

        while call_stack:
            frame = call_stack[-1]
            u = frame[0]
            edges_u = frame[1]
            edge_idx = frame[2]

            if edge_idx < len(edges_u):
                frame[2] = edge_idx + 1
                v = edges_u[edge_idx]["receiver_id"]
                if v not in indices:
                    indices[v] = lowlink[v] = index_counter
                    index_counter += 1
                    tarjan_stack.append(v)
                    on_stack.add(v)
                    call_stack.append([v, out_adj.get(v, ()), 0])
                elif v in on_stack and indices[v] < lowlink[u]:
                    lowlink[u] = indices[v]
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    if lowlink[u] < lowlink[parent]:
                        lowlink[parent] = lowlink[u]
                if lowlink[u] == indices[u]:
                    scc: set[str] = set()
                    while True:
                        w = tarjan_stack.pop()
                        on_stack.remove(w)
                        scc.add(w)
                        if w == u:
                            break
                    sccs.append(scc)

    return sccs


def extract_nontrivial_sccs(
    nodes: Iterable[str],
    out_adj: dict[str, list[dict[str, Any]]],
) -> list[set[str]]:
    """Return only SCCs with at least 2 nodes or a self-loop."""
    nontrivial: list[set[str]] = []
    for scc in tarjan_scc(nodes, out_adj):
        if len(scc) >= 2:
            nontrivial.append(scc)
        elif len(scc) == 1:
            node = next(iter(scc))
            if any(edge["receiver_id"] == node for edge in out_adj.get(node, ())):
                nontrivial.append(scc)
    return nontrivial


def detect_causal_cycles(
    out_adj: dict[str, list[dict[str, Any]]],
    *,
    min_hops: int = 3,
    max_hops: int = 5,
    min_ratio: float = 0.70,
    max_ratio: float = 1.05,
    hub_degree_cap: int = 100,
    max_cycles_per_seed: int = 20,
    window_sec: float = _DEFAULT_WINDOW_SEC,
) -> list[dict[str, Any]]:
    """Detect time-respecting, value-conserving simple cycles via SCC pruning."""
    min_hops = max(2, int(min_hops))
    if max_hops < min_hops or max_cycles_per_seed <= 0 or window_sec <= 0:
        return []

    total_deg = _compute_total_degrees_from_out(out_adj)
    filtered_out: dict[str, list[dict[str, Any]]] = {}
    filtered_nodes: set[str] = set()

    for u, edges in out_adj.items():
        if total_deg.get(u, 0) > hub_degree_cap:
            continue
        kept: list[dict[str, Any]] = []
        for edge in edges:
            v = edge["receiver_id"]
            if v == u or total_deg.get(v, 0) > hub_degree_cap:
                continue
            amt = _edge_amount(edge)
            if not math.isfinite(amt) or amt <= 0:
                continue
            kept.append(edge)
            filtered_nodes.add(u)
            filtered_nodes.add(v)
        if kept:
            filtered_out[u] = kept

    if not filtered_out:
        return []

    nontrivial_sccs = extract_nontrivial_sccs(filtered_nodes, filtered_out)
    seen_cycles: set[tuple[str, ...]] = set()
    results: list[dict[str, Any]] = []

    for scc in nontrivial_sccs:
        if len(scc) < 2:
            continue

        # Prepare sorted internal edge lists and timestamp arrays per SCC node.
        scc_edges: dict[str, list[tuple[float, float, str, dict[str, Any]]]] = {}
        scc_times: dict[str, list[float]] = {}
        for u in scc:
            prepared = [
                (_edge_ts(e), _edge_amount(e), e["receiver_id"], e)
                for e in filtered_out.get(u, ())
                if e["receiver_id"] in scc and e["receiver_id"] != u
            ]
            if prepared:
                prepared.sort(key=lambda item: (item[0], item[3]["tx_id"]))
                scc_edges[u] = prepared
                scc_times[u] = [item[0] for item in prepared]

        for seed in sorted(scc):
            seed_out = scc_edges.get(seed)
            if not seed_out:
                continue

            seed_cycles = 0
            for first_ts, first_amt, first_next, first_raw in seed_out:
                if seed_cycles >= max_cycles_per_seed:
                    break

                max_ts = first_ts + window_sec
                next_list = scc_edges.get(first_next)
                if not next_list:
                    continue

                start_idx = bisect_right(scc_times[first_next], first_ts)
                # Frame: [curr_node, next_edge_idx]
                path_nodes: list[str] = [seed, first_next]
                path_tuples: list[tuple[float, float, str, dict[str, Any]]] = [
                    (first_ts, first_amt, first_next, first_raw)
                ]
                visited: set[str] = {seed, first_next}
                stack: list[list[Any]] = [[first_next, start_idx]]

                while stack and seed_cycles < max_cycles_per_seed:
                    frame = stack[-1]
                    curr = frame[0]
                    idx = frame[1]
                    curr_list = scc_edges.get(curr, ())

                    if idx >= len(curr_list):
                        stack.pop()
                        if len(path_nodes) > 2:
                            popped = path_nodes.pop()
                            visited.remove(popped)
                            path_tuples.pop()
                        continue

                    ts, amt, nxt, raw = curr_list[idx]
                    frame[1] = idx + 1

                    if ts > max_ts:
                        # Remaining edges from curr are strictly later than max_ts.
                        stack.pop()
                        if len(path_nodes) > 2:
                            popped = path_nodes.pop()
                            visited.remove(popped)
                            path_tuples.pop()
                        continue

                    prev_amt = path_tuples[-1][1]
                    if amt < min_ratio * prev_amt or amt > max_ratio * prev_amt:
                        continue

                    hop_count = len(path_tuples) + 1
                    if nxt == seed:
                        if hop_count < min_hops or hop_count > max_hops:
                            continue
                        cycle_tuples = path_tuples + [(ts, amt, nxt, raw)]
                        tx_key = _min_rotate(
                            tuple(item[3]["tx_id"] for item in cycle_tuples)
                        )
                        if tx_key in seen_cycles:
                            continue
                        seen_cycles.add(tx_key)
                        seed_cycles += 1

                        cycle_edges: list[dict[str, Any]] = []
                        ratios: list[float] = []
                        for i, (e_ts, e_amt, _dst, e_raw) in enumerate(cycle_tuples):
                            delta = (
                                0
                                if i == 0
                                else int(round(e_ts - cycle_tuples[i - 1][0]))
                            )
                            cycle_edges.append(_copy_edge_with_delta(e_raw, delta))
                            if i > 0:
                                ratios.append(e_amt / cycle_tuples[i - 1][1])

                        conservation_score = sum(
                            max(0.0, 1.0 - min(abs(r - 1.0), 0.35) / 0.35)
                            for r in ratios
                        ) / len(ratios)
                        span_sec = ts - first_ts
                        speed_score = max(0.0, 1.0 - (span_sec / max(window_sec, 1.0)))
                        hop_bonus = min(1.0, (hop_count - 1) / 4.0)
                        score = round(
                            min(
                                1.0,
                                max(
                                    0.1,
                                    0.55
                                    + 0.20 * conservation_score
                                    + 0.15 * speed_score
                                    + 0.10 * hop_bonus,
                                ),
                            ),
                            4,
                        )

                        cycle_accounts = list(path_nodes)
                        flag_path = "->".join(cycle_accounts + [seed])
                        results.append(
                            {
                                "typology": "CYCLE",
                                "accounts": cycle_accounts,
                                "edges": cycle_edges,
                                "hop_count": hop_count,
                                "flag": f"CAUSAL_CYCLE_{hop_count}HOP:{flag_path}",
                                "score": score,
                            }
                        )
                    elif hop_count < max_hops and nxt not in visited:
                        nxt_list = scc_edges.get(nxt)
                        if not nxt_list:
                            continue
                        nxt_idx = bisect_right(scc_times[nxt], ts)
                        if nxt_idx >= len(nxt_list) or nxt_list[nxt_idx][0] > max_ts:
                            continue
                        path_nodes.append(nxt)
                        path_tuples.append((ts, amt, nxt, raw))
                        visited.add(nxt)
                        stack.append([nxt, nxt_idx])

    results.sort(key=lambda item: (-item["score"], item["hop_count"], item["flag"]))
    return results


def detect_scatter_gather(
    out_adj: dict[str, list[dict[str, Any]]],
    in_adj: dict[str, list[dict[str, Any]]],
    *,
    min_branches: int = 2,
    max_hop_delta_sec: float = _DEFAULT_WINDOW_SEC,
    min_conservation_ratio: float = 0.70,
    max_conservation_ratio: float = 1.05,
    hub_degree_cap: int = 100,
    gs_window_sec: float = 6 * 3600,
    gs_min_branches: int = 3,
    gs_min_amount_inr: float = 5000.0,
) -> list[dict[str, Any]]:
    """Detect 2-hop SCATTER_GATHER and GATHER_SCATTER causal motifs."""
    if min_branches < 1 or max_hop_delta_sec <= 0:
        return []

    gs_enabled = gs_window_sec > 0 and gs_min_branches >= 1
    gs_eff_window = min(max_hop_delta_sec, gs_window_sec) if gs_enabled else 0.0

    total_deg = _compute_total_degrees(out_adj, in_adj)
    all_nodes = sorted(
        node for node, deg in total_deg.items() if deg <= hub_degree_cap
    )
    allowed_nodes = set(all_nodes)

    results: list[dict[str, Any]] = []

    # 1. SCATTER_GATHER: S -> M_1..M_k -> T (distinct intermediaries M_i).
    # Map (source, target) -> {intermediary: (quality_key, t_in, t_out, e_in, e_out)}
    sg_candidates: dict[
        tuple[str, str],
        dict[str, tuple[tuple[float, float, str, str], float, float, dict[str, Any], dict[str, Any]]],
    ] = defaultdict(dict)

    # 2. GATHER_SCATTER: S_1..S_k -> M -> T_1..T_m.
    seen_gs: set[tuple[str, tuple[str, ...]]] = set()

    for mid in all_nodes:
        raw_in = in_adj.get(mid, ())
        raw_out = out_adj.get(mid, ())
        if not raw_in or not raw_out:
            continue

        in_edges = [
            (_edge_ts(e), _edge_amount(e), e["sender_id"], e)
            for e in raw_in
            if e["sender_id"] in allowed_nodes
            and e["sender_id"] != mid
            and math.isfinite(_edge_amount(e))
            and _edge_amount(e) > 0
        ]
        out_edges = [
            (_edge_ts(e), _edge_amount(e), e["receiver_id"], e)
            for e in raw_out
            if e["receiver_id"] in allowed_nodes
            and e["receiver_id"] != mid
            and math.isfinite(_edge_amount(e))
            and _edge_amount(e) > 0
        ]
        if not in_edges or not out_edges:
            continue

        in_edges.sort(key=lambda item: (item[0], item[3]["tx_id"]))
        out_edges.sort(key=lambda item: (item[0], item[3]["tx_id"]))
        out_times = [item[0] for item in out_edges]

        # Collect 2-hop SCATTER_GATHER branches passing through `mid`.
        for t_in, w_in, src, e_in in in_edges:
            start_idx = bisect_right(out_times, t_in)
            max_t_out = t_in + max_hop_delta_sec
            min_w_out = min_conservation_ratio * w_in
            max_w_out = max_conservation_ratio * w_in

            for j in range(start_idx, len(out_edges)):
                t_out, w_out, dst, e_out = out_edges[j]
                if t_out > max_t_out:
                    break
                if dst == src or dst == mid:
                    continue
                if w_out < min_w_out or w_out > max_w_out:
                    continue

                ratio_err = abs((w_out / w_in) - 1.0)
                quality = (ratio_err, t_out - t_in, e_in["tx_id"], e_out["tx_id"])
                pair_map = sg_candidates[(src, dst)]
                existing = pair_map.get(mid)
                if existing is None or quality < existing[0]:
                    pair_map[mid] = (quality, t_in, t_out, e_in, e_out)

        # Collect GATHER_SCATTER bursts centered at `mid`.
        if not gs_enabled:
            continue

        gs_in_edges = [
            item for item in in_edges if item[1] >= gs_min_amount_inr
        ]
        gs_out_edges = [
            item for item in out_edges if item[1] >= gs_min_amount_inr
        ]
        if not gs_in_edges or not gs_out_edges:
            continue

        combined: list[tuple[float, str, float, str, dict[str, Any]]] = []
        for t_in, w_in, src, e_in in gs_in_edges:
            combined.append((t_in, "IN", w_in, src, e_in))
        for t_out, w_out, dst, e_out in gs_out_edges:
            combined.append((t_out, "OUT", w_out, dst, e_out))
        combined.sort(key=lambda item: (item[0], 0 if item[1] == "IN" else 1, item[4]["tx_id"]))

        bursts: list[list[tuple[float, str, float, str, dict[str, Any]]]] = []
        current_burst: list[tuple[float, str, float, str, dict[str, Any]]] = []
        for event in combined:
            if current_burst and (event[0] - current_burst[-1][0]) > gs_eff_window:
                bursts.append(current_burst)
                current_burst = [event]
            else:
                current_burst.append(event)
        if current_burst:
            bursts.append(current_burst)

        for burst in bursts:
            b_in = [ev for ev in burst if ev[1] == "IN"]
            b_out = [ev for ev in burst if ev[1] == "OUT"]
            if not b_in or not b_out:
                continue

            b_in_times = [ev[0] for ev in b_in]
            valid_out_pairs: list[tuple[tuple[float, str, float, str, dict[str, Any]], float]] = []
            for out_ev in b_out:
                t_out = out_ev[0]
                pos = bisect_right(b_in_times, t_out) - 1
                # Ensure strictly less: t_in < t_out <= t_in + gs_eff_window.
                while pos >= 0 and b_in_times[pos] >= t_out:
                    pos -= 1
                if pos >= 0 and (t_out - b_in_times[pos]) <= gs_eff_window:
                    valid_out_pairs.append((out_ev, b_in_times[pos]))

            if not valid_out_pairs:
                continue

            valid_out = [pair[0] for pair in valid_out_pairs]
            v_out_times = [ev[0] for ev in valid_out]
            valid_in: list[tuple[float, str, float, str, dict[str, Any]]] = []
            for in_ev in b_in:
                t_in = in_ev[0]
                pos = bisect_right(v_out_times, t_in)
                if pos < len(v_out_times) and (v_out_times[pos] - t_in) <= gs_eff_window:
                    valid_in.append(in_ev)

            if not valid_in:
                continue

            sources = sorted({ev[3] for ev in valid_in})
            targets = sorted({ev[3] for ev in valid_out})
            if len(sources) < gs_min_branches or len(targets) < gs_min_branches:
                continue

            total_in = sum(ev[2] for ev in valid_in)
            total_out = sum(ev[2] for ev in valid_out)
            if not math.isfinite(total_in) or total_in <= 0:
                continue
            ratio = total_out / total_in
            if ratio < min_conservation_ratio or ratio > max_conservation_ratio:
                continue

            all_tx_ids = tuple(
                sorted(ev[4]["tx_id"] for ev in valid_in)
                + sorted(ev[4]["tx_id"] for ev in valid_out)
            )
            gs_key = (mid, all_tx_ids)
            if gs_key in seen_gs:
                continue
            seen_gs.add(gs_key)

            motif_edges: list[dict[str, Any]] = []
            deltas: list[float] = []
            for in_ev in valid_in:
                motif_edges.append(_copy_edge_with_delta(in_ev[4], 0))
            for out_ev, ref_t_in in valid_out_pairs:
                delta = out_ev[0] - ref_t_in
                deltas.append(delta)
                motif_edges.append(_copy_edge_with_delta(out_ev[4], int(round(delta))))
            motif_edges.sort(key=lambda e: (_edge_ts(e), e["tx_id"]))

            ordered_accounts: list[str] = []
            for acc in sources + [mid] + targets:
                if acc not in ordered_accounts:
                    ordered_accounts.append(acc)

            cons_score = max(0.0, 1.0 - min(abs(ratio - 1.0), 0.35) / 0.35)
            avg_delta = sum(deltas) / len(deltas)
            speed_score = max(0.0, 1.0 - (avg_delta / max(gs_eff_window, 1.0)))
            branch_bonus = min(1.0, (len(sources) + len(targets) - 2) / 6.0)
            score = round(
                min(
                    1.0,
                    max(0.1, 0.50 + 0.20 * cons_score + 0.15 * speed_score + 0.15 * branch_bonus),
                ),
                4,
            )

            results.append(
                {
                    "typology": "GATHER_SCATTER",
                    "accounts": ordered_accounts,
                    "edges": motif_edges,
                    "source_accounts": sources,
                    "intermediary_accounts": [mid],
                    "target_accounts": targets,
                    "score": score,
                }
            )

    # Finalize SCATTER_GATHER motifs.
    for (src, dst), branch_map in sorted(sg_candidates.items()):
        if len(branch_map) < min_branches:
            continue
        intermediaries = sorted(branch_map.keys())
        motif_edges = []
        ratio_scores: list[float] = []
        speed_scores: list[float] = []
        for mid in intermediaries:
            _qual, t_in, t_out, e_in, e_out = branch_map[mid]
            delta = t_out - t_in
            motif_edges.append(_copy_edge_with_delta(e_in, 0))
            motif_edges.append(_copy_edge_with_delta(e_out, int(round(delta))))
            r = _edge_amount(e_out) / _edge_amount(e_in)
            ratio_scores.append(max(0.0, 1.0 - min(abs(r - 1.0), 0.35) / 0.35))
            speed_scores.append(max(0.0, 1.0 - (delta / max(max_hop_delta_sec, 1.0))))

        motif_edges.sort(key=lambda e: (_edge_ts(e), e["tx_id"]))
        cons_score = sum(ratio_scores) / len(ratio_scores)
        speed_score = sum(speed_scores) / len(speed_scores)
        branch_bonus = min(1.0, (len(intermediaries) - 1) / 4.0)
        score = round(
            min(
                1.0,
                max(0.1, 0.50 + 0.20 * cons_score + 0.15 * speed_score + 0.15 * branch_bonus),
            ),
            4,
        )

        results.append(
            {
                "typology": "SCATTER_GATHER",
                "accounts": [src] + intermediaries + [dst],
                "edges": motif_edges,
                "source_accounts": [src],
                "intermediary_accounts": intermediaries,
                "target_accounts": [dst],
                "score": score,
            }
        )

    results.sort(
        key=lambda item: (-item["score"], item["typology"], tuple(item["accounts"]))
    )
    return results


def detect_passthrough_chains(
    out_adj: dict[str, list[dict[str, Any]]],
    in_adj: dict[str, list[dict[str, Any]]],
    *,
    min_hops: int = 2,
    max_hops: int = 5,
    max_hop_delta_sec: float = 6 * 3600.0,
    min_ratio: float = 0.70,
    max_ratio: float = 1.05,
    hub_degree_cap: int = 100,
    min_amount_inr: float = 10000.0,
) -> list[dict[str, Any]]:
    """Detect rapid causal pass-through chains with value conservation."""
    if min_hops < 1 or max_hops < min_hops or max_hop_delta_sec <= 0:
        return []

    total_deg = _compute_total_degrees(out_adj, in_adj)
    allowed = {
        node for node, deg in total_deg.items() if deg <= hub_degree_cap
    }

    sorted_out: dict[str, list[tuple[float, float, str, dict[str, Any]]]] = {}
    out_times: dict[str, list[float]] = {}
    for u in allowed:
        prepared = [
            (_edge_ts(e), _edge_amount(e), e["receiver_id"], e)
            for e in out_adj.get(u, ())
            if e["receiver_id"] in allowed
            and e["receiver_id"] != u
            and math.isfinite(_edge_amount(e))
            and _edge_amount(e) >= min_amount_inr
            and _edge_amount(e) > 0
        ]
        if prepared:
            prepared.sort(key=lambda item: (item[0], item[3]["tx_id"]))
            sorted_out[u] = prepared
            out_times[u] = [item[0] for item in prepared]

    sorted_in: dict[str, list[tuple[float, float, str, dict[str, Any]]]] = {}
    in_times: dict[str, list[float]] = {}
    for v in allowed:
        prepared = [
            (_edge_ts(e), _edge_amount(e), e["sender_id"], e)
            for e in in_adj.get(v, ())
            if e["sender_id"] in allowed
            and e["sender_id"] != v
            and math.isfinite(_edge_amount(e))
            and _edge_amount(e) >= min_amount_inr
            and _edge_amount(e) > 0
        ]
        if prepared:
            prepared.sort(key=lambda item: (item[0], item[3]["tx_id"]))
            sorted_in[v] = prepared
            in_times[v] = [item[0] for item in prepared]

    def _has_causal_predecessor(
        u: str, first_ts: float, first_amt: float, first_dst: str
    ) -> bool:
        preds = sorted_in.get(u)
        if not preds:
            return False
        ptimes = in_times[u]
        pos = bisect_right(ptimes, first_ts) - 1
        while pos >= 0 and ptimes[pos] >= first_ts:
            pos -= 1
        min_pred_ts = first_ts - max_hop_delta_sec
        while pos >= 0:
            p_ts, p_amt, p_src, _p_raw = preds[pos]
            if p_ts < min_pred_ts:
                break
            if (
                p_src != first_dst
                and min_ratio * p_amt <= first_amt <= max_ratio * p_amt
            ):
                return True
            pos -= 1
        return False

    seen_chains: set[tuple[str, ...]] = set()
    results: list[dict[str, Any]] = []
    max_chains_per_start = 50

    for start in sorted(sorted_out.keys()):
        for e0_ts, e0_amt, e0_dst, e0_raw in sorted_out[start]:
            if _has_causal_predecessor(start, e0_ts, e0_amt, e0_dst):
                continue

            emitted_for_start = 0

            def _dfs(
                path_nodes: list[str],
                path_tuples: list[tuple[float, float, str, dict[str, Any]]],
                visited: set[str],
            ) -> None:
                nonlocal emitted_for_start
                if emitted_for_start >= max_chains_per_start:
                    return

                hop_count = len(path_tuples)
                curr = path_nodes[-1]
                prev_ts, prev_amt, _prev_dst, _prev_raw = path_tuples[-1]

                extended = False
                if hop_count < max_hops and curr in sorted_out:
                    curr_list = sorted_out[curr]
                    idx = bisect_right(out_times[curr], prev_ts)
                    max_next_ts = prev_ts + max_hop_delta_sec
                    min_next_amt = min_ratio * prev_amt
                    max_next_amt = max_ratio * prev_amt
                    while idx < len(curr_list):
                        n_ts, n_amt, n_dst, n_raw = curr_list[idx]
                        idx += 1
                        if n_ts > max_next_ts:
                            break
                        if n_dst in visited:
                            continue
                        if n_amt < min_next_amt or n_amt > max_next_amt:
                            continue
                        extended = True
                        path_nodes.append(n_dst)
                        path_tuples.append((n_ts, n_amt, n_dst, n_raw))
                        visited.add(n_dst)
                        _dfs(path_nodes, path_tuples, visited)
                        visited.remove(n_dst)
                        path_tuples.pop()
                        path_nodes.pop()
                        if emitted_for_start >= max_chains_per_start:
                            return

                if not extended and hop_count >= min_hops:
                    tx_key = tuple(item[3]["tx_id"] for item in path_tuples)
                    if tx_key in seen_chains:
                        return
                    seen_chains.add(tx_key)
                    emitted_for_start += 1

                    chain_edges: list[dict[str, Any]] = []
                    ratios: list[float] = []
                    deltas: list[float] = []
                    for i, (e_ts, e_amt, _dst, e_raw) in enumerate(path_tuples):
                        delta = (
                            0
                            if i == 0
                            else e_ts - path_tuples[i - 1][0]
                        )
                        if i > 0:
                            deltas.append(delta)
                            ratios.append(e_amt / path_tuples[i - 1][1])
                        chain_edges.append(_copy_edge_with_delta(e_raw, int(round(delta))))

                    cons_score = (
                        sum(
                            max(0.0, 1.0 - min(abs(r - 1.0), 0.35) / 0.35)
                            for r in ratios
                        )
                        / len(ratios)
                        if ratios
                        else 1.0
                    )
                    avg_delta = sum(deltas) / len(deltas) if deltas else 0.0
                    speed_score = max(
                        0.0, 1.0 - (avg_delta / max(max_hop_delta_sec, 1.0))
                    )
                    hop_bonus = min(1.0, (hop_count - 1) / 4.0)
                    score = round(
                        min(
                            1.0,
                            max(
                                0.1,
                                0.45
                                + 0.25 * cons_score
                                + 0.15 * speed_score
                                + 0.15 * hop_bonus,
                            ),
                        ),
                        4,
                    )

                    results.append(
                        {
                            "typology": "PASS_THROUGH_CHAIN",
                            "accounts": list(path_nodes),
                            "edges": chain_edges,
                            "hop_count": hop_count,
                            "score": score,
                        }
                    )

            _dfs(
                [start, e0_dst],
                [(e0_ts, e0_amt, e0_dst, e0_raw)],
                {start, e0_dst},
            )

    results.sort(
        key=lambda item: (-item["score"], -item["hop_count"], tuple(item["accounts"]))
    )
    return results


def detect_sleeper_wakeups(
    edges: list[dict[str, Any]],
    accounts: dict[str, dict[str, Any]] | None = None,
    telemetry: dict[str, dict[str, Any]] | None = None,
    *,
    dormancy_sec: float = 14 * 86400,
    micro_test_max_inr: float = 100.0,
    drain_min_inr: float = 10000.0,
    drain_window_sec: float = 24 * 3600,
    min_drain_inflow_ratio: float = 0.50,
) -> list[dict[str, Any]]:
    """Detect dormant/sleeper account wakeups with micro-test followed by drain."""
    if not edges or drain_window_sec <= 0:
        return []

    all_times_by_acc: dict[str, list[float]] = defaultdict(list)
    out_by_acc: dict[str, list[tuple[float, float, dict[str, Any]]]] = defaultdict(list)
    in_by_acc: dict[str, list[tuple[float, float, dict[str, Any]]]] = defaultdict(list)

    for edge in edges:
        sender = edge["sender_id"]
        receiver = edge["receiver_id"]
        if sender == receiver:
            continue
        ts = _edge_ts(edge)
        amt = _edge_amount(edge)
        all_times_by_acc[sender].append(ts)
        all_times_by_acc[receiver].append(ts)
        if math.isfinite(amt) and amt > 0:
            out_by_acc[sender].append((ts, amt, edge))
            in_by_acc[receiver].append((ts, amt, edge))

    for acc in all_times_by_acc:
        all_times_by_acc[acc].sort()

    in_times_by_acc: dict[str, list[float]] = {}
    in_prefix_by_acc: dict[str, list[float]] = {}
    for acc, inflows in in_by_acc.items():
        inflows.sort(key=lambda item: (item[0], item[2]["tx_id"]))
        times: list[float] = []
        prefix: list[float] = [0.0]
        running = 0.0
        for ts, amt, _raw in inflows:
            times.append(ts)
            running += amt
            prefix.append(running)
        in_times_by_acc[acc] = times
        in_prefix_by_acc[acc] = prefix

    seen_pairs: set[tuple[str, str]] = set()
    results: list[dict[str, Any]] = []

    def _is_dormant_at(
        ref_ts: float,
        act_times: list[float],
        out_times: list[float],
        open_ts: float | None,
        allow_inbound_wakeup_burst: bool,
    ) -> bool:
        prev_pos = bisect_left(act_times, ref_ts) - 1
        if prev_pos >= 0:
            if (ref_ts - act_times[prev_pos]) >= dormancy_sec:
                return True
        elif open_ts is not None and (ref_ts - open_ts) >= dormancy_sec:
            return True

        if not allow_inbound_wakeup_burst:
            return False

        # Allow an inbound funding burst within 24h before the micro-test,
        # provided there was no outbound tx for >= dormancy_sec and no activity
        # at all for >= dormancy_sec prior to the wakeup burst start.
        prev_out_pos = bisect_left(out_times, ref_ts) - 1
        if prev_out_pos >= 0 and (ref_ts - out_times[prev_out_pos]) < dormancy_sec:
            return False
        burst_lo = bisect_left(act_times, ref_ts - drain_window_sec)
        burst_start = act_times[burst_lo] if burst_lo < len(act_times) else ref_ts
        prev_before_burst = burst_lo - 1
        if prev_before_burst >= 0:
            return (burst_start - act_times[prev_before_burst]) >= dormancy_sec
        return open_ts is not None and (burst_start - open_ts) >= dormancy_sec

    for acc in sorted(out_by_acc.keys()):
        out_list = out_by_acc[acc]
        out_list.sort(key=lambda item: (item[0], item[2]["tx_id"]))
        out_times = [item[0] for item in out_list]
        act_times = all_times_by_acc[acc]
        acc_in_list = in_by_acc.get(acc, ())
        acc_in_times = in_times_by_acc.get(acc, ())
        acc_in_prefix = in_prefix_by_acc.get(acc, (0.0,))

        open_ts: float | None = None
        if accounts and acc in accounts:
            open_date = accounts[acc].get("open_date")
            if open_date:
                try:
                    open_ts = parse_iso_timestamp(str(open_date))
                except (ValueError, TypeError):
                    open_ts = None

        # Candidate micro-tests: outbound micro-tests AND inbound micro-tests
        # that precede a high-value outbound drain after >= dormancy_sec.
        micro_candidates: list[tuple[float, float, dict[str, Any], bool]] = []
        for mts, mamt, mraw in out_list:
            if mamt <= micro_test_max_inr:
                micro_candidates.append((mts, mamt, mraw, False))
        for mts, mamt, mraw in acc_in_list:
            if mamt <= micro_test_max_inr:
                micro_candidates.append((mts, mamt, mraw, True))
        micro_candidates.sort(key=lambda item: (item[0], item[2]["tx_id"]))

        for micro_ts, micro_amt, micro_raw, is_inbound_micro in micro_candidates:
            is_dormant = _is_dormant_at(
                micro_ts,
                act_times,
                out_times,
                open_ts,
                allow_inbound_wakeup_burst=not is_inbound_micro,
            )
            if not is_dormant:
                continue

            micro_tx_id = micro_raw["tx_id"]
            micro_risky = _has_risky_telemetry(micro_tx_id, telemetry)

            # Find best matching drain within (micro_ts, micro_ts + drain_window_sec].
            start_idx = bisect_right(out_times, micro_ts)
            max_drain_ts = micro_ts + drain_window_sec
            min_drain_amt = max(drain_min_inr, 10.0 * micro_amt)

            best_drain: tuple[float, float, float, dict[str, Any], bool] | None = None
            for j in range(start_idx, len(out_list)):
                d_ts, d_amt, d_raw = out_list[j]
                if d_ts > max_drain_ts:
                    break
                if d_amt < min_drain_amt:
                    continue
                same_beneficiary = (
                    (not is_inbound_micro)
                    and micro_raw["receiver_id"] == d_raw["receiver_id"]
                )
                drain_risky = micro_risky or _has_risky_telemetry(
                    d_raw["tx_id"], telemetry
                )
                if not (is_dormant and (drain_risky or same_beneficiary)):
                    continue
                if acc_in_times:
                    lo = bisect_left(acc_in_times, d_ts - 86400.0)
                    hi = bisect_right(acc_in_times, d_ts)
                    prior_24h_inflow = acc_in_prefix[hi] - acc_in_prefix[lo]
                    if (
                        prior_24h_inflow > 0.0
                        and d_amt < min_drain_inflow_ratio * prior_24h_inflow
                    ):
                        continue
                # Prefer highest drain amount, then earliest timestamp.
                key_amt = d_amt
                if (
                    best_drain is None
                    or key_amt > best_drain[0]
                    or (key_amt == best_drain[0] and d_ts < best_drain[1])
                ):
                    best_drain = (key_amt, d_ts, d_amt, d_raw, drain_risky)

            if best_drain is None:
                continue

            _key, drain_ts, _drain_amt, drain_raw, risky_tel = best_drain
            pair_key = (micro_tx_id, drain_raw["tx_id"])
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)

            delta_sec = drain_ts - micro_ts
            micro_copy = _copy_edge_with_delta(micro_raw, 0)
            drain_copy = _copy_edge_with_delta(drain_raw, int(round(delta_sec)))
            motif_edges = [micro_copy, drain_copy]

            involved: list[str] = [acc]
            for endpoint in (
                micro_raw["sender_id"],
                micro_raw["receiver_id"],
                drain_raw["receiver_id"],
            ):
                if endpoint not in involved:
                    involved.append(endpoint)

            same_beneficiary = (
                (not is_inbound_micro)
                and micro_raw["receiver_id"] == drain_raw["receiver_id"]
            )
            speed_score = max(0.0, 1.0 - (delta_sec / max(drain_window_sec, 1.0)))
            score = 0.55
            if is_dormant:
                score += 0.15
            if risky_tel:
                score += 0.15
            if same_beneficiary:
                score += 0.10
            score += 0.05 * speed_score
            score = round(min(1.0, max(0.1, score)), 4)

            results.append(
                {
                    "typology": "SLEEPER_DRAIN",
                    "accounts": involved,
                    "edges": motif_edges,
                    "score": score,
                }
            )

    results.sort(key=lambda item: (-item["score"], item["edges"][0]["tx_id"]))
    return results


def detect_all_motifs(
    out_adj: dict[str, list[dict[str, Any]]],
    in_adj: dict[str, list[dict[str, Any]]],
    edges: list[dict[str, Any]],
    *,
    accounts: dict[str, dict[str, Any]] | None = None,
    telemetry: dict[str, dict[str, Any]] | None = None,
    window_sec: float = _DEFAULT_WINDOW_SEC,
) -> dict[str, list[dict[str, Any]]]:
    """Run all deterministic temporal motif detectors and return grouped results."""
    return {
        "cycles": detect_causal_cycles(out_adj, window_sec=window_sec),
        "scatter_gather": detect_scatter_gather(
            out_adj,
            in_adj,
            max_hop_delta_sec=window_sec,
        ),
        "passthrough_chains": detect_passthrough_chains(
            out_adj,
            in_adj,
            max_hop_delta_sec=min(6 * 3600.0, window_sec),
        ),
        "sleeper_wakeups": detect_sleeper_wakeups(
            edges,
            accounts=accounts,
            telemetry=telemetry,
        ),
    }
