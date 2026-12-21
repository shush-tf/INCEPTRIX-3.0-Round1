"""Sliding-window temporal directed multigraph and risk-pruned ring clustering."""

from __future__ import annotations

import argparse
import csv
import json
from collections import deque
from pathlib import Path
from typing import Any, Iterable

try:
    from engine.motifs import (
        detect_all_motifs,
        detect_causal_cycles,
        detect_passthrough_chains,
        detect_scatter_gather,
        detect_sleeper_wakeups,
        parse_iso_timestamp,
    )
except ImportError:
    from motifs import (
        detect_all_motifs,
        detect_causal_cycles,
        detect_passthrough_chains,
        detect_scatter_gather,
        detect_sleeper_wakeups,
        parse_iso_timestamp,
    )

try:
    import igraph as ig  # type: ignore[import-not-found]
    import leidenalg  # type: ignore[import-not-found]

    _HAS_LEIDEN = True
except ImportError:
    ig = None
    leidenalg = None
    _HAS_LEIDEN = False


_TYPOLOGY_PRIORITY: dict[str, int] = {
    "CYCLE": 5,
    "SCATTER_GATHER": 4,
    "GATHER_SCATTER": 3,
    "SLEEPER_DRAIN": 2,
    "PASS_THROUGH_CHAIN": 1,
}

_MOTIF_BUCKET_ORDER: tuple[str, ...] = (
    "cycles",
    "scatter_gather",
    "sleeper_wakeups",
    "passthrough_chains",
)

_TRUE_STRINGS: frozenset[str] = frozenset({"1", "true", "yes", "t", "y"})


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in _TRUE_STRINGS


def _normalize_status(value: Any) -> str:
    if value is None:
        return "COMPLETED"
    text = str(value).strip().upper()
    return text if text else "COMPLETED"


def _normalize_edge(tx: dict[str, Any]) -> dict[str, Any]:
    timestamp_iso = str(tx["timestamp_iso"]).strip()
    raw_ts = tx.get("timestamp_sec")
    timestamp_sec = (
        float(raw_ts) if raw_ts is not None else parse_iso_timestamp(timestamp_iso)
    )
    return {
        "tx_id": str(tx["tx_id"]).strip(),
        "timestamp_iso": timestamp_iso,
        "timestamp_sec": timestamp_sec,
        "sender_id": str(tx["sender_id"]).strip(),
        "sender_bank": str(tx.get("sender_bank", "")).strip(),
        "receiver_id": str(tx["receiver_id"]).strip(),
        "receiver_bank": str(tx.get("receiver_bank", "")).strip(),
        "amount_inr": float(tx["amount_inr"]),
        "rail": str(tx.get("rail", "")).strip(),
        "status": _normalize_status(tx.get("status")),
    }


def _insert_sorted_list(bucket: list[dict[str, Any]], edge: dict[str, Any]) -> None:
    """Insert edge into an adjacency list keeping ascending timestamp order."""
    ts = edge["timestamp_sec"]
    if not bucket or ts >= bucket[-1]["timestamp_sec"]:
        bucket.append(edge)
        return
    idx = len(bucket)
    while idx > 0 and bucket[idx - 1]["timestamp_sec"] > ts:
        idx -= 1
    bucket.insert(idx, edge)


def _remove_edge_from_adj(
    adj: dict[str, list[dict[str, Any]]],
    node_id: str,
    target: dict[str, Any],
) -> None:
    bucket = adj.get(node_id)
    if not bucket:
        return
    if bucket[0] is target:
        bucket.pop(0)
    else:
        for idx, edge in enumerate(bucket):
            if edge is target:
                bucket.pop(idx)
                break
    if not bucket:
        del adj[node_id]


class TemporalMultigraph:
    """Sliding-window directed multigraph retaining all parallel transactions."""

    def __init__(self, window_hours: float = 72.0) -> None:
        if window_hours <= 0:
            raise ValueError("window_hours must be positive")
        self.window_sec: float = float(window_hours) * 3600.0
        self.edge_deque: deque[dict[str, Any]] = deque()
        self.out_adj: dict[str, list[dict[str, Any]]] = {}
        self.in_adj: dict[str, list[dict[str, Any]]] = {}
        self.nodes: set[str] = set()
        self.account_banks: dict[str, str] = {}
        self._latest_ts: float | None = None

    def _insert_into_deque(self, edge: dict[str, Any]) -> None:
        ts = edge["timestamp_sec"]
        if not self.edge_deque or ts >= self.edge_deque[-1]["timestamp_sec"]:
            self.edge_deque.append(edge)
            return
        tail: list[dict[str, Any]] = []
        while self.edge_deque and self.edge_deque[-1]["timestamp_sec"] > ts:
            tail.append(self.edge_deque.pop())
        self.edge_deque.append(edge)
        while tail:
            self.edge_deque.append(tail.pop())

    def _drop_node_if_isolated(self, node_id: str) -> None:
        if node_id not in self.out_adj and node_id not in self.in_adj:
            self.nodes.discard(node_id)

    def add_transaction(self, tx: dict[str, Any], *, evict: bool = True) -> bool:
        """Add a single transaction if COMPLETED; evict expired edges if enabled."""
        status = _normalize_status(tx.get("status"))
        if status != "COMPLETED":
            return False

        edge = _normalize_edge(tx)
        edge["status"] = "COMPLETED"

        sender_id = edge["sender_id"]
        receiver_id = edge["receiver_id"]
        sender_bank = edge["sender_bank"]
        receiver_bank = edge["receiver_bank"]

        self._insert_into_deque(edge)

        out_bucket = self.out_adj.setdefault(sender_id, [])
        _insert_sorted_list(out_bucket, edge)

        in_bucket = self.in_adj.setdefault(receiver_id, [])
        _insert_sorted_list(in_bucket, edge)

        self.nodes.add(sender_id)
        self.nodes.add(receiver_id)
        if sender_bank:
            self.account_banks[sender_id] = sender_bank
        if receiver_bank:
            self.account_banks[receiver_id] = receiver_bank

        ts = edge["timestamp_sec"]
        if self._latest_ts is None or ts > self._latest_ts:
            self._latest_ts = ts

        if evict:
            self.evict_expired(reference_ts=self._latest_ts)
        return True

    def add_transactions(
        self,
        transactions: Iterable[dict[str, Any]],
        *,
        evict: bool = True,
    ) -> int:
        """Sort completed transactions chronologically and ingest into the window."""
        normalized: list[dict[str, Any]] = []
        for tx in transactions:
            if _normalize_status(tx.get("status")) != "COMPLETED":
                continue
            edge = _normalize_edge(tx)
            edge["status"] = "COMPLETED"
            normalized.append(edge)

        normalized.sort(key=lambda e: (e["timestamp_sec"], e["tx_id"]))

        added = 0
        for edge in normalized:
            if self.add_transaction(edge, evict=evict):
                added += 1
        return added

    def evict_expired(self, reference_ts: float | None = None) -> int:
        """Remove edges strictly older than reference_ts - window_sec."""
        if not self.edge_deque:
            return 0

        ref = (
            self.edge_deque[-1]["timestamp_sec"]
            if reference_ts is None
            else float(reference_ts)
        )
        cutoff = ref - self.window_sec

        evicted = 0
        while self.edge_deque and self.edge_deque[0]["timestamp_sec"] < cutoff:
            old_edge = self.edge_deque.popleft()
            sender_id = old_edge["sender_id"]
            receiver_id = old_edge["receiver_id"]
            _remove_edge_from_adj(self.out_adj, sender_id, old_edge)
            _remove_edge_from_adj(self.in_adj, receiver_id, old_edge)
            self._drop_node_if_isolated(sender_id)
            self._drop_node_if_isolated(receiver_id)
            evicted += 1

        self._latest_ts = (
            self.edge_deque[-1]["timestamp_sec"] if self.edge_deque else None
        )
        return evicted

    def get_active_edges(self) -> list[dict[str, Any]]:
        """Return active edges in ascending chronological order."""
        return list(self.edge_deque)


def load_transactions_csv(path: str | Path) -> list[dict[str, Any]]:
    """Load transactions from CSV into canonical transaction dicts."""
    csv_path = Path(path)
    transactions: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if not row:
                continue
            transactions.append(_normalize_edge(row))
    return transactions


def load_accounts_csv(path: str | Path) -> dict[str, dict[str, Any]]:
    """Load optional accounts CSV keyed by account_id; return {} if missing."""
    csv_path = Path(path)
    if not csv_path.exists():
        return {}
    accounts: dict[str, dict[str, Any]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if not row or not row.get("account_id"):
                continue
            account_id = str(row["account_id"]).strip()
            entry: dict[str, Any] = {
                k: (v.strip() if isinstance(v, str) else v) for k, v in row.items()
            }
            entry["account_id"] = account_id
            income_raw = entry.get("declared_monthly_income")
            if income_raw not in (None, ""):
                try:
                    entry["declared_monthly_income"] = float(income_raw)
                except ValueError:
                    pass
            accounts[account_id] = entry
    return accounts


def load_telemetry_csv(path: str | Path) -> dict[str, dict[str, Any]]:
    """Load optional telemetry CSV keyed by tx_id; return {} if missing."""
    csv_path = Path(path)
    if not csv_path.exists():
        return {}
    telemetry: dict[str, dict[str, Any]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if not row or not row.get("tx_id"):
                continue
            tx_id = str(row["tx_id"]).strip()
            entry: dict[str, Any] = {
                k: (v.strip() if isinstance(v, str) else v) for k, v in row.items()
            }
            entry["tx_id"] = tx_id
            entry["is_new_beneficiary"] = _parse_bool(entry.get("is_new_beneficiary"))
            entry["session_rat_flag"] = _parse_bool(entry.get("session_rat_flag"))
            telemetry[tx_id] = entry
    return telemetry


def _weakly_connected_components(
    nodes: set[str],
    undirected_adj: dict[str, set[str]],
) -> list[set[str]]:
    visited: set[str] = set()
    components: list[set[str]] = []
    for start in sorted(nodes):
        if start in visited:
            continue
        comp: set[str] = set()
        queue: deque[str] = deque([start])
        visited.add(start)
        while queue:
            curr = queue.popleft()
            comp.add(curr)
            for nxt in sorted(undirected_adj.get(curr, ())):
                if nxt in nodes and nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        components.append(comp)
    return components


def _split_with_cpm_stdlib(
    comp_nodes: set[str],
    pair_weights: dict[tuple[str, str], float],
    max_component_size: int,
    motif_records: list[dict[str, Any]],
) -> list[set[str]]:
    """Deterministic pure-stdlib Constant Potts Model splitting fallback."""
    sorted_nodes = sorted(comp_nodes)
    if len(sorted_nodes) <= max_component_size:
        return [comp_nodes]

    # Build weighted undirected neighbor maps restricted to comp_nodes.
    neighbors: dict[str, dict[str, float]] = {n: {} for n in sorted_nodes}
    for (u, v), weight in pair_weights.items():
        if u in comp_nodes and v in comp_nodes and u != v:
            neighbors[u][v] = neighbors[u].get(v, 0.0) + weight
            neighbors[v][u] = neighbors[v].get(u, 0.0) + weight

    def _run_cpm_pass(gamma: float) -> list[set[str]]:
        # Start each node in its own community; iterate deterministically.
        comm_of: dict[str, int] = {n: idx for idx, n in enumerate(sorted_nodes)}
        comm_sizes: dict[int, int] = {idx: 1 for idx in range(len(sorted_nodes))}

        for _ in range(20):
            moved = False
            for node in sorted_nodes:
                curr_comm = comm_of[node]
                curr_size = comm_sizes[curr_comm]

                w_by_comm: dict[int, float] = {}
                for nbr, w in neighbors[node].items():
                    c = comm_of[nbr]
                    w_by_comm[c] = w_by_comm.get(c, 0.0) + w

                curr_loss = w_by_comm.get(curr_comm, 0.0) - gamma * (curr_size - 1)
                best_comm = curr_comm
                best_gain = 1e-12

                for cand_comm in sorted(w_by_comm):
                    if cand_comm == curr_comm:
                        continue
                    gain = (
                        w_by_comm[cand_comm] - gamma * comm_sizes[cand_comm]
                    ) - curr_loss
                    if gain > best_gain:
                        best_gain = gain
                        best_comm = cand_comm

                if best_comm != curr_comm:
                    comm_of[node] = best_comm
                    comm_sizes[curr_comm] -= 1
                    comm_sizes[best_comm] += 1
                    if comm_sizes[curr_comm] == 0:
                        del comm_sizes[curr_comm]
                    moved = True
            if not moved:
                break

        grouped: dict[int, set[str]] = {}
        for node, cid in comm_of.items():
            grouped.setdefault(cid, set()).add(node)
        return list(grouped.values())

    # Sweep increasing CPM resolution gamma until communities respect size cap.
    communities: list[set[str]] = [comp_nodes]
    for gamma in (0.05, 0.15, 0.30, 0.50, 0.80, 1.20, 2.00):
        communities = _run_cpm_pass(gamma)
        if all(len(c) <= max_component_size for c in communities):
            return communities

    # If a dense core still exceeds max_component_size, partition deterministically
    # by high-priority motif seeds first, then weighted BFS order.
    final_comms: list[set[str]] = []
    for comm in communities:
        if len(comm) <= max_component_size:
            final_comms.append(comm)
            continue

        unassigned = set(comm)
        # Seed from highest-priority motif records fully inside this community.
        ordered_motifs = sorted(
            (
                m
                for m in motif_records
                if m["accounts"] and m["accounts"].issubset(comm)
            ),
            key=lambda m: (
                -_TYPOLOGY_PRIORITY.get(m["typology"], 0),
                -m["score"],
                sorted(m["accounts"]),
            ),
        )
        for motif in ordered_motifs:
            seed_nodes = sorted(n for n in motif["accounts"] if n in unassigned)
            if not seed_nodes:
                continue
            chunk: set[str] = set()
            for node in seed_nodes:
                if len(chunk) >= max_component_size:
                    break
                chunk.add(node)
                unassigned.discard(node)
            if chunk:
                final_comms.append(chunk)

        while unassigned:
            start = min(unassigned)
            chunk = set()
            queue: deque[str] = deque([start])
            unassigned.discard(start)
            while queue and len(chunk) < max_component_size:
                curr = queue.popleft()
                chunk.add(curr)
                ranked_nbrs = sorted(
                    (nbr for nbr in neighbors[curr] if nbr in unassigned),
                    key=lambda n: (-neighbors[curr][n], n),
                )
                for nbr in ranked_nbrs:
                    if len(chunk) + len(queue) >= max_component_size:
                        break
                    unassigned.discard(nbr)
                    queue.append(nbr)
            if chunk:
                final_comms.append(chunk)

    return final_comms


def _extract_intact_cycle_communities(
    comp_nodes: set[str],
    max_component_size: int,
    motif_records: list[dict[str, Any]],
) -> tuple[list[set[str]], set[str]]:
    """Extract intact CYCLE motif groups so CPM splitting never tears a cycle."""
    cycle_motifs = [
        m
        for m in motif_records
        if m["typology"] == "CYCLE"
        and m["accounts"]
        and m["accounts"].issubset(comp_nodes)
    ]
    if not cycle_motifs:
        return [], set(comp_nodes)

    cycle_nodes: set[str] = set()
    cycle_adj: dict[str, set[str]] = {}
    for m in cycle_motifs:
        accs = sorted(m["accounts"])
        for acc in accs:
            cycle_nodes.add(acc)
            cycle_adj.setdefault(acc, set())
        anchor = accs[0]
        for other in accs[1:]:
            cycle_adj[anchor].add(other)
            cycle_adj[other].add(anchor)

    extracted: list[set[str]] = []
    claimed: set[str] = set()
    for grp in _weakly_connected_components(cycle_nodes, cycle_adj):
        if len(grp) <= max_component_size:
            extracted.append(grp)
            claimed.update(grp)
        else:
            # Greedily keep highest-scoring individual cycles intact.
            grp_cycles = sorted(
                (m for m in cycle_motifs if m["accounts"].issubset(grp)),
                key=lambda m: (-m["score"], sorted(m["accounts"])),
            )
            for m in grp_cycles:
                if len(m["accounts"]) <= max_component_size and not (
                    m["accounts"] & claimed
                ):
                    extracted.append(set(m["accounts"]))
                    claimed.update(m["accounts"])

    remaining = comp_nodes - claimed
    return extracted, remaining


def _split_oversized_component(
    comp_nodes: set[str],
    pair_weights: dict[tuple[str, str], float],
    max_component_size: int,
    motif_records: list[dict[str, Any]],
) -> list[set[str]]:
    """Split oversized component with Leiden-CPM if available, else stdlib CPM."""
    if len(comp_nodes) <= max_component_size:
        return [comp_nodes]

    # Protect causal cycles from being severed across CPM sub-communities.
    preserved_comms, remaining_nodes = _extract_intact_cycle_communities(
        comp_nodes, max_component_size, motif_records
    )
    if preserved_comms:
        results: list[set[str]] = list(preserved_comms)
        if remaining_nodes:
            rem_adj: dict[str, set[str]] = {n: set() for n in remaining_nodes}
            for (u, v) in pair_weights:
                if u in remaining_nodes and v in remaining_nodes and u != v:
                    rem_adj[u].add(v)
                    rem_adj[v].add(u)
            for sub in _weakly_connected_components(remaining_nodes, rem_adj):
                if len(sub) <= max_component_size:
                    results.append(sub)
                else:
                    sub_motifs = [
                        m for m in motif_records if m["accounts"].issubset(sub)
                    ]
                    results.extend(
                        _split_oversized_component(
                            sub, pair_weights, max_component_size, sub_motifs
                        )
                    )
        return results

    if _HAS_LEIDEN and ig is not None and leidenalg is not None:
        sorted_nodes = sorted(comp_nodes)
        node_index = {n: idx for idx, n in enumerate(sorted_nodes)}
        edges: list[tuple[int, int]] = []
        weights: list[float] = []
        for (u, v), w in sorted(pair_weights.items()):
            if u in node_index and v in node_index and u != v:
                edges.append((node_index[u], node_index[v]))
                weights.append(float(w))

        graph = ig.Graph(n=len(sorted_nodes), edges=edges, directed=False)
        best_comms: list[set[str]] = [comp_nodes]
        for resolution in (0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 0.9):
            partition = leidenalg.find_partition(
                graph,
                leidenalg.CPMVertexPartition,
                weights=weights if weights else None,
                resolution_parameter=resolution,
                seed=42,
            )
            comms = [{sorted_nodes[i] for i in part} for part in partition if part]
            best_comms = comms
            if all(len(c) <= max_component_size for c in comms):
                return comms

        resolved: list[set[str]] = []
        for comm in best_comms:
            if len(comm) <= max_component_size:
                resolved.append(comm)
            else:
                resolved.extend(
                    _split_with_cpm_stdlib(
                        comm, pair_weights, max_component_size, motif_records
                    )
                )
        return resolved

    return _split_with_cpm_stdlib(
        comp_nodes, pair_weights, max_component_size, motif_records
    )


def _format_output_edge(edge: dict[str, Any]) -> dict[str, Any]:
    return {
        "tx_id": str(edge["tx_id"]),
        "timestamp_iso": str(edge["timestamp_iso"]),
        "sender_id": str(edge["sender_id"]),
        "sender_bank": str(edge["sender_bank"]),
        "receiver_id": str(edge["receiver_id"]),
        "receiver_bank": str(edge["receiver_bank"]),
        "amount_inr": float(edge["amount_inr"]),
        "rail": str(edge["rail"]),
        "hop_delta_sec": int(edge.get("hop_delta_sec", 0)),
    }


def _gs_intermediary_and_day(
    item: dict[str, Any],
    normalized_edges: list[dict[str, Any]],
    motif_accounts: set[str],
) -> tuple[str, int]:
    intermediaries = item.get("intermediary_accounts") or []
    intermediary = ""
    if intermediaries:
        intermediary = str(intermediaries[0]).strip()
    if not intermediary and normalized_edges:
        senders = {e["sender_id"] for e in normalized_edges}
        receivers = {e["receiver_id"] for e in normalized_edges}
        overlap = sorted(senders & receivers)
        if overlap:
            intermediary = overlap[0]
    if not intermediary:
        intermediary = min(motif_accounts)

    if normalized_edges:
        earliest_ts = min(e["timestamp_sec"] for e in normalized_edges)
        utc_day = int(earliest_ts // 86400.0)
    else:
        utc_day = 0
    return intermediary, utc_day


def cluster_suspicious_rings(
    motifs: dict[str, list[dict[str, Any]]],
    *,
    max_component_size: int = 25,
    min_ring_score: float = 0.6,
    max_gs_per_intermediary_per_day: int = 1,
) -> list[dict[str, Any]]:
    """Cluster risk-pruned suspicious motif edges into formatted ring dicts."""
    if max_component_size < 2:
        raise ValueError("max_component_size must be >= 2")

    raw_records: list[dict[str, Any]] = []
    seen_buckets: set[str] = set()
    ordered_keys = list(_MOTIF_BUCKET_ORDER) + [
        k for k in motifs.keys() if k not in _MOTIF_BUCKET_ORDER
    ]

    for bucket_name in ordered_keys:
        if bucket_name in seen_buckets:
            continue
        seen_buckets.add(bucket_name)
        items = motifs.get(bucket_name) or []
        for item in items:
            raw_edges = item.get("edges") or []
            raw_accounts = item.get("accounts") or []
            if not raw_edges and not raw_accounts:
                continue

            typology = str(item.get("typology", "PASS_THROUGH_CHAIN")).strip().upper()
            priority = _TYPOLOGY_PRIORITY.get(typology, 0)
            score = float(item.get("score", 0.0))
            flag = str(item.get("flag", "")).strip()

            normalized_edges: list[dict[str, Any]] = []
            edge_accounts: set[str] = set()
            for raw_edge in raw_edges:
                edge_dict = _normalize_edge(raw_edge)
                edge_dict["hop_delta_sec"] = int(raw_edge.get("hop_delta_sec", 0))
                normalized_edges.append(edge_dict)
                edge_accounts.add(edge_dict["sender_id"])
                edge_accounts.add(edge_dict["receiver_id"])

            motif_accounts = {str(a).strip() for a in raw_accounts if str(a).strip()}
            motif_accounts.update(edge_accounts)
            if not motif_accounts:
                continue

            record: dict[str, Any] = {
                "typology": typology,
                "priority": priority,
                "score": score,
                "flag": flag,
                "accounts": motif_accounts,
                "edges": normalized_edges,
            }
            if typology == "GATHER_SCATTER":
                record["_gs_cap_key"] = _gs_intermediary_and_day(
                    item, normalized_edges, motif_accounts
                )
            raw_records.append(record)

    if not raw_records:
        return []

    # Cap GATHER_SCATTER motifs per (intermediary, UTC day), keeping highest-scoring.
    if max_gs_per_intermediary_per_day >= 0:
        gs_by_key: dict[tuple[str, int], list[dict[str, Any]]] = {}
        non_gs_records: list[dict[str, Any]] = []
        for rec in raw_records:
            if rec["typology"] == "GATHER_SCATTER":
                gs_by_key.setdefault(rec["_gs_cap_key"], []).append(rec)
            else:
                non_gs_records.append(rec)

        kept_gs_records: list[dict[str, Any]] = []
        if max_gs_per_intermediary_per_day > 0:
            for cap_key in sorted(gs_by_key.keys()):
                candidates = gs_by_key[cap_key]
                candidates.sort(
                    key=lambda r: (
                        -r["score"],
                        min((e["timestamp_sec"] for e in r["edges"]), default=0.0),
                        tuple(sorted(e["tx_id"] for e in r["edges"])),
                    )
                )
                kept_gs_records.extend(
                    candidates[:max_gs_per_intermediary_per_day]
                )
        motif_records = non_gs_records + kept_gs_records
    else:
        motif_records = raw_records

    if not motif_records:
        return []

    all_nodes: set[str] = set()
    undirected_adj: dict[str, set[str]] = {}
    pair_weights: dict[tuple[str, str], float] = {}

    for rec in motif_records:
        motif_accounts = rec["accounts"]
        normalized_edges = rec["edges"]
        priority = rec["priority"]

        all_nodes.update(motif_accounts)
        for acc in motif_accounts:
            undirected_adj.setdefault(acc, set())

        weight_unit = 1.0 + 0.25 * float(priority)
        for edge_dict in normalized_edges:
            u = edge_dict["sender_id"]
            v = edge_dict["receiver_id"]
            if u != v:
                undirected_adj[u].add(v)
                undirected_adj[v].add(u)
                pair_key = (u, v) if u < v else (v, u)
                pair_weights[pair_key] = pair_weights.get(pair_key, 0.0) + weight_unit

        # Connect motif accounts lacking explicit pairwise edges (if any).
        if not normalized_edges and len(motif_accounts) > 1:
            ordered_acc = sorted(motif_accounts)
            anchor = ordered_acc[0]
            for other in ordered_acc[1:]:
                undirected_adj[anchor].add(other)
                undirected_adj[other].add(anchor)
                pair_key = (anchor, other) if anchor < other else (other, anchor)
                pair_weights[pair_key] = pair_weights.get(pair_key, 0.0) + weight_unit

    components = _weakly_connected_components(all_nodes, undirected_adj)
    final_communities: list[set[str]] = []
    for comp in components:
        if len(comp) <= max_component_size:
            final_communities.append(comp)
        else:
            comp_motifs = [m for m in motif_records if m["accounts"] & comp]
            final_communities.extend(
                _split_oversized_component(
                    comp, pair_weights, max_component_size, comp_motifs
                )
            )

    # Assemble candidate rings with deduplicated edges and priority-based typology.
    staged_rings: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for comm in final_communities:
        # Rank key: (has_nonzero_hop_delta, typology_priority, motif_score)
        best_edges: dict[str, tuple[tuple[bool, int, float], dict[str, Any]]] = {}
        present_typologies: set[str] = set()
        cycle_flags: set[str] = set()
        max_score = 0.0

        for motif in motif_records:
            if not (motif["accounts"] & comm):
                continue
            contributing = False
            for edge_dict in motif["edges"]:
                if (
                    edge_dict["sender_id"] in comm
                    and edge_dict["receiver_id"] in comm
                ):
                    contributing = True
                    tx_id = edge_dict["tx_id"]
                    rank_key = (
                        edge_dict["hop_delta_sec"] != 0,
                        motif["priority"],
                        motif["score"],
                    )
                    existing = best_edges.get(tx_id)
                    if existing is None or rank_key > existing[0]:
                        best_edges[tx_id] = (rank_key, edge_dict)

            if contributing:
                present_typologies.add(motif["typology"])
                if motif["score"] > max_score:
                    max_score = motif["score"]
                if (
                    motif["typology"] == "CYCLE"
                    and motif["flag"]
                    and motif["accounts"].issubset(comm)
                ):
                    cycle_flags.add(motif["flag"])

        if not best_edges:
            continue

        has_protected_motif = (
            bool(cycle_flags)
            or "CYCLE" in present_typologies
            or "SCATTER_GATHER" in present_typologies
        )
        if max_score < min_ring_score and not has_protected_motif:
            continue

        sorted_edges = sorted(
            (entry[1] for entry in best_edges.values()),
            key=lambda e: (e["timestamp_sec"], e["tx_id"]),
        )

        sorted_flags = sorted(cycle_flags)
        if sorted_flags:
            ring_typology = "CYCLE"
        elif "SCATTER_GATHER" in present_typologies:
            ring_typology = "SCATTER_GATHER"
        elif "GATHER_SCATTER" in present_typologies:
            ring_typology = "GATHER_SCATTER"
        elif "SLEEPER_DRAIN" in present_typologies:
            ring_typology = "SLEEPER_DRAIN"
        else:
            ring_typology = "PASS_THROUGH_CHAIN"

        ring_accounts_set: set[str] = set()
        banks_set: set[str] = set()
        formatted_edges: list[dict[str, Any]] = []
        for edge_dict in sorted_edges:
            ring_accounts_set.add(edge_dict["sender_id"])
            ring_accounts_set.add(edge_dict["receiver_id"])
            if edge_dict["sender_bank"]:
                banks_set.add(edge_dict["sender_bank"])
            if edge_dict["receiver_bank"]:
                banks_set.add(edge_dict["receiver_bank"])
            formatted_edges.append(_format_output_edge(edge_dict))

        ring_accounts = sorted(ring_accounts_set)
        ring_banks = sorted(banks_set)
        earliest_ts = sorted_edges[0]["timestamp_sec"]
        sort_key = (
            -_TYPOLOGY_PRIORITY.get(ring_typology, 0),
            -max_score,
            earliest_ts,
            ring_accounts,
        )
        staged_rings.append(
            (
                sort_key,
                {
                    "ring_id": "",
                    "typology": ring_typology,
                    "accounts": ring_accounts,
                    "banks": ring_banks,
                    "edges": formatted_edges,
                    "cycle_flags": sorted_flags,
                    "community_id": 0,
                },
            )
        )

    staged_rings.sort(key=lambda item: item[0])

    rings: list[dict[str, Any]] = []
    for idx, (_, ring) in enumerate(staged_rings, start=1):
        ring["ring_id"] = f"RING_{idx:03d}"
        ring["community_id"] = idx
        rings.append(ring)
    return rings


def build_rings_from_transactions(
    transactions: Iterable[dict[str, Any]],
    *,
    accounts: dict[str, dict[str, Any]] | None = None,
    telemetry: dict[str, dict[str, Any]] | None = None,
    window_hours: float = 72.0,
    max_component_size: int = 25,
    step_hours: float | None = None,
) -> dict[str, Any]:
    """Run the in-memory sliding-window temporal graph engine and return {'rings': [...]}."""
    completed: list[dict[str, Any]] = []
    for tx in transactions:
        if _normalize_status(tx.get("status")) != "COMPLETED":
            continue
        edge = _normalize_edge(tx)
        edge["status"] = "COMPLETED"
        completed.append(edge)

    if not completed:
        return {"rings": []}

    completed.sort(key=lambda e: (e["timestamp_sec"], e["tx_id"]))

    graph = TemporalMultigraph(window_hours=window_hours)
    window_sec = graph.window_sec
    min_ts = completed[0]["timestamp_sec"]
    max_ts = completed[-1]["timestamp_sec"]

    if (max_ts - min_ts) <= window_sec:
        for edge in completed:
            graph.add_transaction(edge, evict=True)
        motifs = detect_all_motifs(
            graph.out_adj,
            graph.in_adj,
            graph.get_active_edges(),
            accounts=accounts,
            telemetry=telemetry,
            window_sec=window_sec,
        )
    else:
        # Slide the window chronologically across the entire timeline so motifs
        # earlier than the final window are never evicted before detection.
        resolved_step_sec = (
            float(step_hours) * 3600.0
            if step_hours is not None
            else max(3600.0, window_sec / 3.0)
        )
        if resolved_step_sec <= 0:
            raise ValueError("step_hours must be positive")

        seen_cycles: dict[tuple[str, ...], dict[str, Any]] = {}
        seen_sg: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
        seen_pt: dict[tuple[str, ...], dict[str, Any]] = {}

        idx = 0
        total = len(completed)
        cur_end = min_ts + window_sec

        while True:
            while idx < total and completed[idx]["timestamp_sec"] <= cur_end:
                graph.add_transaction(completed[idx], evict=False)
                idx += 1
            graph.evict_expired(reference_ts=cur_end)

            for cyc in detect_causal_cycles(graph.out_adj, window_sec=window_sec):
                key = tuple(sorted(e["tx_id"] for e in cyc["edges"]))
                prev = seen_cycles.get(key)
                if prev is None or cyc["score"] > prev["score"]:
                    seen_cycles[key] = cyc

            for sg in detect_scatter_gather(
                graph.out_adj,
                graph.in_adj,
                max_hop_delta_sec=window_sec,
            ):
                key = (
                    sg["typology"],
                    tuple(sorted(e["tx_id"] for e in sg["edges"])),
                )
                prev = seen_sg.get(key)
                if prev is None or sg["score"] > prev["score"]:
                    seen_sg[key] = sg

            for pt in detect_passthrough_chains(
                graph.out_adj,
                graph.in_adj,
                max_hop_delta_sec=min(6 * 3600.0, window_sec),
            ):
                key = tuple(e["tx_id"] for e in pt["edges"])
                prev = seen_pt.get(key)
                if prev is None or pt["score"] > prev["score"]:
                    seen_pt[key] = pt

            if idx >= total:
                break
            cur_end = min(max_ts, cur_end + resolved_step_sec)

        sleeper_wakeups = detect_sleeper_wakeups(
            completed,
            accounts=accounts,
            telemetry=telemetry,
        )
        motifs = {
            "cycles": sorted(
                seen_cycles.values(),
                key=lambda item: (-item["score"], item["hop_count"], item["flag"]),
            ),
            "scatter_gather": sorted(
                seen_sg.values(),
                key=lambda item: (
                    -item["score"],
                    item["typology"],
                    tuple(item["accounts"]),
                ),
            ),
            "passthrough_chains": sorted(
                seen_pt.values(),
                key=lambda item: (
                    -item["score"],
                    -item["hop_count"],
                    tuple(item["accounts"]),
                ),
            ),
            "sleeper_wakeups": sleeper_wakeups,
        }

    rings = cluster_suspicious_rings(
        motifs,
        max_component_size=max_component_size,
    )
    return {"rings": rings}


def run_pipeline(
    transactions_path: str | Path = "data/transactions.csv",
    accounts_path: str | Path = "data/accounts.csv",
    telemetry_path: str | Path = "data/telemetry.csv",
    output_path: str | Path = "data/out_rings.json",
    *,
    window_hours: float = 72.0,
) -> dict[str, Any]:
    """Load CSV inputs, detect rings, write output JSON, and return the result."""
    transactions = load_transactions_csv(transactions_path)
    accounts = load_accounts_csv(accounts_path)
    telemetry = load_telemetry_csv(telemetry_path)

    result = build_rings_from_transactions(
        transactions,
        accounts=accounts or None,
        telemetry=telemetry or None,
        window_hours=window_hours,
    )

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
    return result


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the temporal directed multigraph ring detection pipeline."
    )
    parser.add_argument(
        "--transactions",
        default="data/transactions.csv",
        help="Path to transactions CSV.",
    )
    parser.add_argument(
        "--accounts",
        default="data/accounts.csv",
        help="Path to optional accounts CSV.",
    )
    parser.add_argument(
        "--telemetry",
        default="data/telemetry.csv",
        help="Path to optional telemetry CSV.",
    )
    parser.add_argument(
        "--output",
        default="data/out_rings.json",
        help="Path to output rings JSON.",
    )
    parser.add_argument(
        "--window-hours",
        type=float,
        default=72.0,
        help="Sliding window duration in hours (default: 72.0).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    run_pipeline(
        transactions_path=args.transactions,
        accounts_path=args.accounts,
        telemetry_path=args.telemetry,
        output_path=args.output,
        window_hours=args.window_hours,
    )
