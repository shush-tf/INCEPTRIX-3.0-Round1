# MuleGuard — AI-Based Detection of Money-Mule & Layered Transaction Networks

Modern Indian fast-payment rails (UPI, IMPS, NEFT) allow organized fraud rings to fragment stolen proceeds across dozens of mule accounts and multiple banks within minutes. **Static single-edge graphs** collapse parallel smurfing transfers and produce impossible backward-in-time loops; **single-bank silos** only see one isolated hop of a cross-bank chain; and **naive account-wide freezes** ("Poison" tainting) lock up innocent college canteens, small merchants, corporate payroll hubs, and family poolers who merely receive a single tainted payment.

**MuleGuard** is a strictly causal, explainable, 4-stage pipeline — **PulseGraph → FlowTrace → ClearScore → RelayDesk** — built for **FT-04** to detect multi-hop temporal mule rings across banks, quantify the exact defensible tainted rupee ceiling via Haircut & FIFO accounting, explain every alert to human analysts with feature attributions and chronological bank swimlanes, and recommend **Targeted Liens** instead of blind freezes.

---

## Verified Headline Metrics

Evaluated blindly via `eval/scorecard.py` against the isolated `data/ground_truth.csv` on the 12,000-account, 36-day synthetic interbank dataset (`259,086` transactions, `414` true mules across `80` planted rings, `11,586` innocent & decoy accounts across `7` decoy archetypes):

| Metric | Result | Notes |
|---|---:|---|
| **Ring Detection Rate** | **100.0%** (`80 / 80`) | Every planted laundering ring hit |
| **Temporal Cycle Detection (`cycle_flags`)** | **22 / 22** (`100.0%` recall) | All 3–5 hop causal cycles preserved intact |
| **Precision@50** | **1.0000** (`50 / 50`) | Zero false alerts in the top 50 analyst queue |
| **PR-AUC (Average Precision)** | **0.8890** | Unlabeled Bayesian Noisy-OR mode (zero ground-truth training) |
| **Avg Cluster Purity** | **61.3%** | Up `22.7×` from `2.7%` baseline |
| **Candidate Rings Emitted** | **111** (`703` accounts) | Down `95.5%` from `2,484` rings (`10,485` accounts) |
| **`TARGETED_LIEN` (`>= 0.85`) Precision / Recall / F1** | **0.9732 / 0.6135 / 0.7526** | `254 TP`, `7 FP` across `12,000` accounts |
| **Decoy `TARGETED_LIEN` False-Positive Rate** | **0.00%** (`0 / 189`) | Zero false liens across all 7 decoy archetypes |

> **Operating Bands (`data/out_scores.json`):** `MONITOR (>= 0.40)` Precision `0.8929` / Recall `0.7850` / F1 `0.8355` · `CONTEXTUAL_MFA (>= 0.65)` Precision `0.9178` / Recall `0.6473` / F1 `0.7592` · `TARGETED_LIEN (>= 0.85)` Precision `0.9732` / Recall `0.6135` / F1 `0.7526`.

---

## System Architecture

```mermaid
flowchart TD
    subgraph Ingestion["Input Data Layer (data/)"]
        TX["transactions.csv<br/>259k multi-rail transfers"]
        ACC["accounts.csv<br/>12k KYC & income profiles"]
        TEL["telemetry.csv<br/>device, IP, RAT, new beneficiary"]
    end

    subgraph Stage1["Stage 1: PulseGraph (engine/graph.py + engine/motifs.py)"]
        MG["72h Sliding-Window Temporal Directed Multigraph<br/>deque eviction + parallel multi-edges"]
        SCC["Tarjan SCC Pre-Pruning O(V+E)<br/>+ Bounded Time-Respecting DFS (3-5 hops)"]
        MOT["Deterministic Motif Extractors<br/>Scatter-Gather · Gather-Scatter · Pass-Through · Sleeper"]
        WCC["Risk-Pruned WCC + Cycle Preservation<br/>(Leiden-CPM / stdlib CPM fallback)"]
        RINGS["data/out_rings.json<br/>111 candidate rings · 22/22 cycle_flags"]
        MG --> SCC --> WCC
        MG --> MOT --> WCC
        WCC --> RINGS
    end

    subgraph Stage2["Stage 2: FlowTrace (engine/propagation.py)"]
        PPR["Time-Decayed, Volume-Normalized PPR<br/>hub-safe merchant dilution"]
        TAINT["Chronological Haircut & FIFO Taint Tracing<br/>exact rupee ceiling (no Poison freezing)"]
    end

    subgraph Stage3["Stage 3: ClearScore (engine/scorer.py)"]
        FEAT["Strictly Causal Features (t_past <= t_cut)<br/>dwell · pass-through · 1h new-beneficiary relay"]
        SCORE["LightGBM + TreeSHAP (labeled)<br/>or Bayesian Noisy-OR Fallback (default)"]
        GUARD["Decoy Attenuation & Multi-Signal Guardrails<br/>MONITOR · CONTEXTUAL_MFA · TARGETED_LIEN"]
        OUTS["data/out_scores.json<br/>per-account & per-ring scores + reasons"]
        FEAT --> SCORE --> GUARD --> OUTS
    end

    subgraph Stage4["Stage 4: RelayDesk (api/ + frontend/)"]
        API["FastAPI Backend (api/main.py)<br/>/health · /alerts · /ring/{id} · /export/{id}"]
        UI["Analyst Dashboard (React 19 + Vite + Tailwind v4)<br/>Triage Queue · Horizontal Bank Swimlanes · Silo Mode · SAR Export"]
        API --> UI
    end

    subgraph Eval["Isolated Post-Hoc Evaluation (eval/ ONLY)"]
        GT["data/ground_truth.csv<br/>STRICTLY ISOLATED — never read by engine/api/frontend"]
        CARD["eval/scorecard.py<br/>PR-AUC · Precision@50 · Decoy FPR · Ring Purity"]
        GT --> CARD
    end

    TX --> MG
    ACC --> MOT
    TEL --> MOT

    RINGS --> PPR
    RINGS --> TAINT
    TX --> PPR
    TX --> TAINT
    ACC --> TAINT

    PPR --> FEAT
    TAINT --> FEAT
    TX --> FEAT
    ACC --> FEAT
    TEL --> FEAT
    RINGS --> FEAT

    RINGS --> API
    OUTS --> API

    RINGS --> CARD
    OUTS --> CARD
    ACC --> CARD
```

---

## How It Works & Exact Algorithms

### Stage 1 — PulseGraph (`engine/graph.py`, `engine/motifs.py`)
Pure Python 3 standard-library temporal graph engine (zero third-party runtime dependencies required).

1. **Sliding-Window Temporal Directed Multigraph (`W = 72h`):**
   - Preserves every parallel multi-edge `(tx_id, timestamp_iso, sender_id, sender_bank, receiver_id, receiver_bank, amount_inr, rail)` so smurfed split payments between the same pair are never collapsed.
   - Slides chronologically across multi-week ledgers in overlapping `24h` steps (`window_sec / 3`) using `collections.deque` eviction (`evict_expired()`), ensuring earlier motifs are never discarded before detection while keeping active-window degrees bounded.
2. **Tarjan's Strongly Connected Components (*Tarjan, 1972*):**
   - Iterative (non-recursive) $O(V + E)$ SCC extraction discards trees, leaves, DAGs, and 1-to-$N$ corporate payroll stars before any cycle search runs.
3. **Time-Respecting Bounded DFS:**
   - Inside non-trivial SCCs only, runs bounded iterative DFS (`min_hops=3`, `max_hops=5`) enforcing strictly increasing timestamps ($t_1 < t_2 < \dots < t_k$, total span $\le 72\text{h}$), hop-to-hop value conservation ($0.70\,w_i \le w_{i+1} \le 1.05\,w_i$), hub degree capping (`hub_degree_cap=100`), per-seed cycle cap (`max_cycles_per_seed=20`), and canonical min-rotation `tx_id` deduplication.
4. **Deterministic Non-Cycle Motif Extractors:**
   - **`SCATTER_GATHER`:** 2-hop fan-out/fan-in (`S -> M_1..M_k -> T`, $k \ge 2$ distinct intermediaries) with causal timestamps and `0.70–1.05` value conservation, computing exact `hop_delta_sec`.
   - **`GATHER_SCATTER`:** Tightened `6h` burst window, $\ge 3$ distinct sources and $\ge 3$ distinct targets, per-edge floor $\ge \text{₹}5,000$, and capped at $\le 1$ ring per intermediary per UTC day.
   - **`PASS_THROUGH_CHAIN`:** Rapid causal multi-hop relays (`2–5` hops, `hop_delta_sec <= 6h`, per-edge floor $\ge \text{₹}10,000$, `0.70–1.05` conservation).
   - **`SLEEPER_DRAIN`:** Full-history dormancy detection ($\ge 14\text{d}$ inactive) followed by micro-test ($\le \text{₹}100$) and high-value drain ($\ge \max(\text{₹}10,000,\; 10\times\text{micro})$ within `24h`), requiring `is_dormant AND (risky_telemetry OR same_beneficiary)` and drain $\ge 50\%$ of prior 24h inflow.
5. **Risk-Pruned Weakly Connected Components (WCC):**
   - Groups suspicious motif edges into discrete rings, drops low-confidence background rings (`max_score < 0.6`) unless they hold a `CYCLE` or `SCATTER_GATHER`, and extracts intact causal cycle communities before applying Leiden-CPM (or a deterministic pure-stdlib CPM fallback) to any component exceeding `25` accounts.

### Stage 2 — FlowTrace (`engine/propagation.py`)
1. **Time-Decayed, Volume-Normalized Personalized PageRank (*Haveliwala, 2002*, adapted):**
   - Edge weights decay exponentially with age ($w_{uv} = \text{amount} \cdot e^{-\lambda \cdot \text{age\_h}}$, $\lambda = 0.004/\text{h}$, $\alpha = 0.60$).
   - Transition matrix $M_{vu} = w_{uv} / \max(\text{in\_weight}_v, \text{out\_weight}_v)$ normalizes risk by each receiver's total volume, so a high-turnover merchant receiving one ₹10k mule transfer absorbs minimal exposure instead of triggering a false alarm.
   - High-fanout origin accounts ($\ge 25$ in-ring recipients) are excluded from seeding so corporate payrolls do not taint employees.
2. **Chronological Haircut (Proportional) & FIFO Taint Tracing (*arXiv:1906.05754* / *Clayton's Case*):**
   - Single chronological pass over `COMPLETED` transfers conserving tainted value strictly bounded by seeded principal.
   - Tracks both **Haircut** (proportional split of held taint) and **FIFO** (oldest-tranche-out queue) to compute peak and current tainted rupees — giving compliance teams a legally defensible lien ceiling rather than freezing an entire account balance.

### Stage 3 — ClearScore (`engine/scorer.py`)
1. **Strictly Causal Feature Engineering ($t_{\text{past}} \le t_{\text{cut}}$):**
   - Evaluates every account as-of its last ring edge `t_cut` (zero future leakage): `pass_through_ratio`, `dwell_time_median_sec` (70% onward-debit cover), `rapid_new_ben_forward_share` (amount-weighted share of recent inflows forwarded within `1h` to new beneficiaries, isolating camouflaged mules who mix in benign spending), `dormancy_days` ($\ge 14\text{d}$), `micro_test_flag` ($\le \text{₹}100$), `interarrival_burstiness`, `velocity_ratio`, `device_share_count`, `rat_session_share`, `ppr_exposure`, `taint_share_30d`, `cycle_count`, and `scatter_gather_count`.
2. **Explainable Hybrid Scoring:**
   - **Supervised mode (`--labels`):** Chronological 60/20/20 split with Platt-calibrated **LightGBM** + exact native **TreeSHAP** (*Lundberg et al., 2020*).
   - **Unlabeled default mode:** **Bayesian Noisy-OR** ($P = 1 - \prod_i (1 - r_i P_i)$) with per-signal attribution and plain-English positive & exonerating reasons.
3. **Business Guardrails & Action Bands:**
   - Attenuates verified merchant batch-settlement profiles, high-fanout recurring corporate payrolls, and `FAMILY_POOLER` patterns (repeat counterparties, recurring modest amounts, no cycles or hard telemetry flags), while capping funnel-origin victims below `MONITOR`.
   - Enforces a **multi-signal convergence gate** ($\ge 2$ independent strong mechanisms) before recommending `TARGETED_LIEN`.
   - Action bands: `MONITOR` (`0.40–0.65`), `CONTEXTUAL_MFA` (`0.65–0.85`), `TARGETED_LIEN` (`>= 0.85`, human-in-the-loop recommendation — never an automated freeze).

### Stage 4 — RelayDesk (`api/main.py`, `frontend/`)
- **FastAPI Backend (`api/main.py`, `api/data_loader.py`):** Loads live `data/out_rings.json` + `data/out_scores.json` with a thread-safe atomic mtime-aware bundle cache (falling back to bundled `api/mock_*.json` only if live outputs are missing), dataset `mtime` for `generated_at_iso`, true pre-limit `total_rings`, and SPA path-traversal protection (`is_relative_to`). Exposes filtered/sorted `/alerts`, full & siloed `/ring/{ring_id}`, `GET /simulate/status` & `POST /simulate?seed=<int>` (async lock with `409` overlap guard), and 5W+H SHA-256 evidence `/export/{ring_id}`.
- **Analyst Workstation (`frontend/`):** React 19 + TypeScript + Vite + Tailwind v4 workstation featuring the ranked **Alert Triage Queue**, **Horizontal Bank Swimlanes** (chronological left-to-right per bank with role/flow tie-breaking, opaque offset cycle-arc pills, plus interactive 3D axonometric view), **Fund-Flow Waterfall**, **SHAP Attribution Panel**, **Targeted Lien Calculator**, **Single-Bank Silo Mode** toggle (demonstrating what one bank misses vs. the consortium view), **Seed Regeneration** popover, and **STR/SAR Evidence Export**.

### Why We Rejected Naive Approaches

| Naive Approach | Why It Fails on FT-04 | What MuleGuard Uses Instead |
|---|---|---|
| **Static / Simple Directed Graph** | Collapses parallel smurfing transfers between the same pair and drops timestamps. | **72h Sliding-Window Temporal Directed Multigraph** preserving every parallel `tx_id` and exact timestamp. |
| **`nx.simple_cycles()`** | Exponential blowup on dense graphs and emits impossible backward-in-time loops. | **Tarjan's SCC ($O(V+E)$) + Bounded Time-Respecting DFS** (`3–5` hops, $t_1 < \dots < t_k$, `0.70–1.05` value conservation). |
| **Louvain Community Detection** | Resolution limit absorbs small 3–5 account mule rings into giant clusters and can yield disconnected communities. | **Risk-Pruned WCC** with intact cycle preservation and Leiden-CPM / stdlib CPM fallback for oversized components. |
| **Message-Passing GNNs** | Underperform engineered temporal/behavioral features + GBDTs/Noisy-OR on tabular directed multigraphs and lack transparent rupee-level auditability. | **Strictly Causal Tabular/Graph Features + LightGBM/TreeSHAP** (or calibrated **Bayesian Noisy-OR** fallback). |
| **Poison Tainting** | Marks 100% of a merchant's or canteen's balance dirty after one tainted credit, causing catastrophic false freezes. | **Chronological Haircut & FIFO Taint Tracing** + volume-normalized PPR to compute an exact tainted rupee ceiling. |
| **Force-Directed Hairball UI** | Unreadable beyond ~15 nodes and obscures temporal ordering and inter-bank handoffs. | **Horizontal Bank Swimlanes** ordered strictly left-to-right chronologically + tabular fund-flow waterfall. |
| **Raw Accuracy Metric** | On a 3.4% positive class (`414 / 12,000`), predicting all-benign scores `96.6%` accuracy while catching zero mules. | **PR-AUC, Precision@50, Band Precision/Recall/F1, Per-Archetype Decoy FPR, and Ring Cluster Purity.** |

---

## Before vs. After Optimization Summary

Results of the precision & alignment pass (`integrate/full-engine` baseline → `auto/plan-sweep` merged to `main`):

| Metric | Baseline (`integrate/full-engine`) | Final (`main`) | Improvement |
|---|---:|---:|---:|
| **Rings Emitted** | `2,484` (`10,485` accts) | **`111`** (`703` accts) | **-95.5% noise** |
| **Avg Cluster Purity** | `2.7%` | **`61.3%`** | **+58.6 pp (22.7×)** |
| **Ring Detection Rate** | `100.0%` (`80/80`) | **`100.0%`** (`80/80`) | Held at 100% |
| **PR-AUC (Avg Precision)** | `0.4922` | **`0.8890`** | **+0.3968 (+80.6% rel.)** |
| **Precision@50** | `1.0000` (`50/50`) | **`1.0000`** (`50/50`) | Held at 1.00 |
| **`TARGETED_LIEN` Precision** | `0.7066` (`71 FP`) | **`0.9732`** (`7 FP`) | **+26.7 pp (-90% FP)** |
| **`TARGETED_LIEN` Recall / F1** | `0.4130` / `0.5213` | **`0.6135`** / **`0.7526`** | **+20.1 pp / +0.231** |
| **Typology Recall (`TARGETED_LIEN`)** | Cycle `57.1%`, SG `63.5%`, Sleeper `2.1%`, Camo `0.0%`, Funnel `17.5%` | **Cycle `100.0%`**, **SG `73.5%`**, **Sleeper `33.3%`**, **Camo `40.6%`**, **Funnel `20.0%`** | Up across every typology |
| **Decoy LIEN FPR (`FAMILY_POOLER`)** | `12.00%` (`3/25`) | **`0.00%`** (`0/25`) | **0 FP across all 7 archetypes** |

---

## Repository Structure

```text
.
├── CONTEXT.md                        # Shared FT-04 architecture spec, bans, and file contracts
├── README.md                         # Project documentation, methodology, and quickstart
├── data/
│   └── generate_data.py              # Synthetic Indian interbank dataset + decoy & ring generator
├── engine/
│   ├── graph.py                      # PulseGraph: 72h sliding-window multigraph & WCC/CPM ring clustering
│   ├── motifs.py                     # PulseGraph: Tarjan SCC, bounded causal DFS, SG/GS, chains & sleepers
│   ├── propagation.py                # FlowTrace: time-decayed volume-normalized PPR + Haircut/FIFO taint
│   ├── scorer.py                     # ClearScore: strictly causal features, Noisy-OR / LightGBM+SHAP, guardrails
│   ├── requirements.txt              # Python dependencies for engine, API, and pytest suites
│   ├── test_motifs.py                # Standalone unit tests + AST anti-slop ban & JSON schema checks
│   └── test_scorer.py                # Pytest suite for sleeper alignment, 1h relay feature & decoy guardrails
├── eval/
│   └── scorecard.py                  # Isolated black-box evaluator (PR-AUC, P@50, Decoy FPR, Ring Purity)
├── api/
│   ├── main.py                       # RelayDesk FastAPI service (/health, /alerts, /ring/{id}, /export/{id})
│   ├── data_loader.py                # Live/mock JSON loader, normalizer, and mtime cache
│   ├── mock_rings.json               # Bundled sample fallback rings fixture
│   ├── mock_scores.json              # Bundled sample fallback scores fixture
│   ├── requirements.txt              # Minimal API-only dependencies
│   └── test_api.py                   # FastAPI TestClient integration & filter tests
├── frontend/
│   ├── index.html                    # Vite HTML shell
│   ├── package.json                  # React 19, Vite, Tailwind v4, Three.js dependencies & scripts
│   ├── vite.config.ts                # Dev server (:5173) with /api -> http://127.0.0.1:8000 proxy
│   └── src/
│       ├── App.tsx                   # Theme state, alert fetching, and Triage <-> Case navigation
│       ├── lib/api.ts                # Fetch client (uses /api in Vite dev, same-origin in prod)
│       ├── components/               # TelemetryHeader, TriageQueue, TriageAnalytics, CaseView, SwimlaneTSG,
│       │                             # FundFlowTable, ShapPanel, LienCalculator, ExportModal, ActionBandBadge
│       └── three/                    # Interactive 3D axonometric swimlane canvas + WebGL error boundary
└── scripts/
    └── run_all.sh                    # One-command pipeline runner (graph -> scorer -> scorecard)
```

---

## How to Run & Use (Quickstart)

### Prerequisites
- **Python 3.10+** (verified on Python `3.13.5`)
- **Node.js 20+** (verified on Node `v20.19.2`; note `camera-controls@3.1.2` declares `node >= 22`, so Node 22 via `nvm use 22` avoids the npm engine warning)

### 1. Set Up Python Environment & Generate Data
```bash
python3 -m venv .venv
.venv/bin/pip install -r engine/requirements.txt

# Generate synthetic dataset (writes data/transactions.csv, accounts.csv, telemetry.csv, ground_truth.csv)
python3 data/generate_data.py
```

### 2. One-Command Backend Pipeline + Scorecard
```bash
./scripts/run_all.sh --test
```
`scripts/run_all.sh` automatically selects `.venv/bin/python` (or `/tmp/mules-venv/bin/python` / `python3`) and runs `engine/test_motifs.py` (when `--test` is passed) → `engine/graph.py` → `engine/scorer.py` → `eval/scorecard.py`.

### 3. Step-by-Step Manual Commands
```bash
# 1. Generate synthetic banking ledger (optional flags: --accounts, --days, --target-tx, --seed, --out-dir)
python3 data/generate_data.py

# 2. Run PulseGraph -> data/out_rings.json (flags: --transactions, --accounts, --telemetry, --output, --window-hours)
python3 engine/graph.py

# 3. Run FlowTrace + ClearScore -> data/out_scores.json (flags: --rings, --tx, --accounts, --telemetry, --out, --labels, --mode)
.venv/bin/python engine/scorer.py

# 4. Run isolated evaluation scorecard (flags: --scores, --ground-truth, --accounts, --rings, --top-k)
python3 eval/scorecard.py \
  --scores data/out_scores.json \
  --rings data/out_rings.json \
  --accounts data/accounts.csv \
  --ground-truth data/ground_truth.csv
```

### 4. Start RelayDesk API & Frontend Dashboard

**Terminal 1 — FastAPI backend (port `8000`):**
```bash
.venv/bin/uvicorn api.main:app --reload --port 8000
```

**Terminal 2 — Vite frontend dev server (port `5173`, proxies `/api/*` → `127.0.0.1:8000`):**
```bash
cd frontend
npm install
npm run dev
```
Open **`http://localhost:5173`** in your browser.
*(If you build the frontend with `cd frontend && npm run build`, FastAPI also serves `frontend/dist/` directly on `http://127.0.0.1:8000`.)*

### Key API Endpoints
| Endpoint | Description |
|---|---|
| `GET /health` | Service status, active `data_source` (`live` or `mock`), and loaded `ring_count`. |
| `GET /alerts` | Ranked rings sorted descending by `risk_score`. Supports optional `?limit=`, `?min_score=`, and `?typology=` (e.g., `/alerts?min_score=0.85&typology=CYCLE&limit=20`). |
| `GET /ring/{ring_id}` | Full multi-bank ring investigation bundle (accounts, chronological edges, taint, SHAP/Noisy-OR reasons, cycle flags). |
| `GET /ring/{ring_id}?silo_bank=BANK_A` | **Single-Bank Silo Mode** — restricts view strictly to edges touching `BANK_A` to contrast consortium vs. single-bank visibility. |
| `GET /export/{ring_id}` | Structured 5W+H STR/SAR evidence payload with SHA-256 integrity hash. |

### Running All Test Suites
```bash
# PulseGraph unit tests + AST anti-slop ban scan + JSON schema validation
python3 engine/test_motifs.py

# ClearScore causal feature & decoy guardrail unit tests
.venv/bin/python -m pytest engine/test_scorer.py -v

# RelayDesk FastAPI endpoint & Silo Mode integration tests
.venv/bin/python -m pytest api/test_api.py -v

# Frontend TypeScript check & production bundle build
cd frontend && npm run typecheck && npm run build
```

---

## Evaluation Methodology & Honest Limitations

### Strict Isolation & Anti-Leakage Discipline
- `data/ground_truth.csv` is **never imported, read, or referenced** anywhere inside `engine/`, `api/`, or `frontend/`. `engine/scorer.py` explicitly aborts if `--labels` points to any filename containing `ground_truth`, and `engine/test_motifs.py` runs an AST static audit against `engine/graph.py` and `engine/motifs.py` on every test run.
- Because mules represent only `3.45%` of accounts (`414 / 12,000`), raw accuracy is never reported; evaluation focuses on **PR-AUC**, **Precision@50**, band-level **Precision/Recall/F1**, **per-archetype decoy FPR**, and **ring cluster purity**.

### Documented Limitations
1. **Off-Rail Blind Spots:** Transfers exiting into physical cash (`ATM_CASH`), OTC crypto, or informal hawala networks cannot be traced beyond the cash-out boundary without external intelligence feeds.
2. **Bona Fide Merchant / P2P Seller Dispute Boundary:** A legitimate seller (e.g., OLX/marketplace merchant) who unknowingly receives stolen funds may look structurally downstream of a fraud origin. MuleGuard therefore **never auto-freezes accounts** — `TARGETED_LIEN` outputs an explainable rupee ceiling (`min(haircut_tainted_inr, balance_inr)`) strictly for **human-in-the-loop compliance review**.
3. **Remaining Recall Trade-Offs at `TARGETED_LIEN (>= 0.85)`:** Keeping decoy `TARGETED_LIEN` FPR at `0.00%` (`0/189`) and precision at `97.3%` currently leaves conservative recall on `FUNNEL_GATHER_SCATTER` (`20.0%`, largely due to the victim-origin cap on funnel sources and the 2-signal convergence gate), `SLEEPER_WAKEUP` (`33.3%`), and `CAMOUFLAGED_MULE` (`40.6%`). Many remaining mules are still surfaced in `MONITOR` (`78.5%` recall) and `CONTEXTUAL_MFA` (`64.7%` recall) for analyst triage.

---

## References & Theoretical Basis

### Graph Architecture, Temporal Motifs & Community Detection
* **IBM Research — Graph Feature Preprocessor (GFP)** (Blanuša et al., ICAIF 2024): Sliding-window temporal directed multigraph, Scatter-Gather streaming intersection, and proof that GFP + XGBoost beats GNN baselines on AMLWorld — https://arxiv.org/html/2402.08593v2
* **GARG-AML Against Smurfing** (Deprez et al., 2025/2026): Interpretable 2-hop directed block-density scoring outperforming FlowScope and AutoAudit — https://arxiv.org/abs/2506.04292
* **Motifs in Temporal Networks** (Paranjape, Benson & Leskovec, WSDM 2017): Exact $\delta$-temporal motif counting framework — https://cs.stanford.edu/people/jure/pubs/motifs-wsdm17.pdf
* **From Louvain to Leiden** (Traag et al., 2019): Why Louvain's modularity resolution limit fails on small mule rings — https://www.alphaxiv.org/abs/1810.08473
* **AntiBenford Subgraphs** (Chen & Tsourakakis, KDD 2022): Unsupervised first-digit deviation signal for structured smurfing — https://arxiv.org/pdf/2205.13426

### Risk Propagation, Taint Tracing & Scoring
* **APATE: Network-Based Fraud Detection** (Van Vlasselaer et al., DSS 2015): Time-decayed, volume-normalized Personalized PageRank (PPR) paradigm — http://www.eliassi.org/papers/vanvlasselaer_dss2015.pdf
* **Anti-Money Laundering Alert Optimization Using Machine Learning** (Feedzai, Eddin et al., 2021): Graph + multi-window tabular triage reducing false positives by 80% — https://arxiv.org/abs/2112.07508
* **Probing the Mystery of Cryptocurrency Theft** (Möser / Anderson et al. synthesis, arXiv:1906.05754): Haircut (proportional) and FIFO taint-tracing rules vs. Poison tainting — https://arxiv.org/html/1906.05754v3
* **Indirect Exposure in KYT** (DigitalCompliance.pro): Worked Haircut vs. FIFO vs. Poison denominator comparison — https://digitalcompliance.pro/blog/en/indirect-exposure-kyt
* **Provably Powerful Graph Neural Networks for Directed Multigraphs** (Egressy et al., AAAI 2024): Why standard message-passing GNNs fail WL expressivity on directed cycles and multi-edges — https://arxiv.org/abs/2306.11586

### Benchmarks, Visibility Limits & Analyst UX
* **IBM AMLWorld** (Altman et al., NeurIPS 2023): Multi-bank synthetic AML benchmark & evaluation standards — https://arxiv.org/html/2306.16424v3
* **AMLGentex** (AI Sweden / Swedbank / Handelsbanken): Open-source configurable AML simulator with Alert Budget K evaluation — https://github.com/aidotse/AMLGentex
* **BIS Innovation Hub — Project Aurora (2023):** Cross-institutional recall cliff (25% single-bank rules → >50% single-bank ML → ~80% cross-bank) — https://www.bis.org/publications/project-aurora-power-data-technology-and-collaboration-combat-money-laundering-across-institutions-and-borders.pdf
* **Decluttering Tabular Sequential Graphs to Counter Money Laundering** (Feedzai & Mastercard, IEEE VIS 2026): Why Horizontal Bank Swimlanes beat force-directed hairballs past 15 accounts — https://research.feedzai.com/oshuzuxa/2026/07/IEEEVis_The_Balance_between_Nuance_and_Clarity_Decluttering_Tabular_Sequential_Graphs_to_Counter_Money_Laundering.pdf
* **RBIH MuleHunter.AI Documentation:** India's production banking mule-detection architecture — https://docs.rbihub.in/mule-hunter

---

## Team Credits

- **Arnav Verma** — Synthetic Interbank Dataset & Isolated Evaluation Scorecard (`data/generate_data.py`, `eval/scorecard.py`)
- **Aayush Jha** — **PulseGraph**: Sliding-Window Temporal Multigraph, Tarjan SCC & Causal Motif Engine (`engine/graph.py`, `engine/motifs.py`, `engine/test_motifs.py`)
- **Karthik Maurya** — **FlowTrace & ClearScore**: Volume-Normalized PPR, Haircut/FIFO Taint Tracing & Explainable Causal Scorer (`engine/propagation.py`, `engine/scorer.py`)
- **Kaniesha Vaidya** — **RelayDesk**: FastAPI Forensic Ledger Service, Multi-Bank Analyst Workstation & Presentation (`api/`, `frontend/`, `docs/`)
