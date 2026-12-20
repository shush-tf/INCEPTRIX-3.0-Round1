# FT-04 Project Context (`CONTEXT.md`)

Read this file first before writing any code. This project solves hackathon problem statement **FT-04: AI-Based Detection of Money-Mule & Layered Transaction Networks**.

## Core Architecture (Do Not Deviate)
We are building a defensible, analyst-first 4-layer pipeline instead of a generic hackathon demo:
1. **Temporal Directed Multigraph** (keeps parallel edges and exact timestamps; sliding window 24–72h).
2. **Deterministic Temporal Pattern Extractors** (Tarjan's SCC pre-pruning -> time-respecting bounded DFS `max_hops=5` with strictly increasing timestamps and 70%–105% value conservation + 2-hop scatter-gather detection + Leiden-CPM or risk-pruned Weakly Connected Components).
3. **Explainable Risk Propagation & Hybrid Scoring** (time-decayed, volume-normalized Personalized PageRank + chronological Haircut/FIFO taint tracing + engineered behavioral features fed into LightGBM/XGBoost with TreeSHAP, or Noisy-OR fallback if unlabeled).
4. **Analyst-First Investigation UI** (ranked Alert Triage Queue -> Multi-Bank Tabular Sequential Graph with horizontal bank swimlanes ordered left-to-right chronologically -> fund-flow waterfall -> TreeSHAP attribution bars -> Targeted Lien Calculator -> Single-Bank Silo Mode toggle).

## Strict Anti-Slop Bans (For All AI Agents)
- DO NOT use `nx.simple_cycles()` (explodes computationally and outputs impossible backward-in-time loops).
- DO NOT use Louvain community detection (absorbs small mule rings into giant clusters and creates disconnected communities).
- DO NOT use Poison tainting (marking 100% of a merchant's funds dirty after one tainted credit).
- DO NOT use GNNs (Message-Passing GNNs underperform engineered graph features + GBDTs on synthetic directed multigraphs).
- DO NOT build an animated force-directed "hairball" graph dashboard (unreadable past 15 accounts).
- DO NOT import, read, or leak `data/ground_truth.csv` anywhere inside `engine/`, `api/`, or `frontend/`.
- DO NOT report raw accuracy as an evaluation metric (severe class imbalance makes it meaningless).

## Team Ownership & Data Flow
`Arnav (data/)` -> `Aayush (engine/graph.py, motifs.py)` -> `Karthik (engine/propagation.py, scorer.py)` -> `Vincent (api/, frontend/)` | `Devansh (docs/)` | `Arnav (eval/)`

- **Arnav Verma**: `data/generate_data.py`, `eval/scorecard.py`
- **Aayush Jha**: `engine/graph.py`, `engine/motifs.py`
- **Karthik Maurya**: `engine/propagation.py`, `engine/scorer.py`
- **Vincent D'Souza**: `api/`, `frontend/`
- **Devansh**: `docs/`, presentation slides, demo script

## Shared File Formats
- `data/transactions.csv`: `tx_id,timestamp_iso,sender_id,sender_bank,receiver_id,receiver_bank,amount_inr,rail,status`
  - `rail`: `UPI_P2P | UPI_P2M | IMPS | NEFT | ATM_CASH`
  - `status`: `COMPLETED | BLOCKED | FAILED`
- `data/accounts.csv`: `account_id,bank_id,account_type,open_date,declared_monthly_income,kyc_segment,mcc_code,pin_code`
  - `account_type`: `SAVINGS | CURRENT | SALARY | MERCHANT`
- `data/telemetry.csv`: `tx_id,device_hash,ip_hash,ip_country,is_new_beneficiary,session_rat_flag`
- `data/ground_truth.csv` (**ISOLATED — `eval/` ONLY**): `entity_id,tx_id,is_laundering,ring_id,role,typology,decoy_archetype,difficulty_tier`
  - `role`: `VICTIM | LAYER1_MULE | LAYER2_SMURF | CONSOLIDATOR | CASHOUT | BENIGN | DECOY`
- `data/out_rings.json`: Produced by Aayush, read by Karthik & Vincent.
- `data/out_scores.json`: Produced by Karthik, read by Vincent & Arnav's `eval/scorecard.py`.
