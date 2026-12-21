#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT"

RUN_TESTS=0
for arg in "$@"; do
  case "$arg" in
    --test)
      RUN_TESTS=1
      ;;
    -h|--help)
      echo "Usage: $(basename "$0") [--test]"
      echo ""
      echo "Runs the full mule detection pipeline and evaluation scorecard."
      echo "  --test    Run engine/test_motifs.py before executing the pipeline."
      exit 0
      ;;
    *)
      echo "Error: Unknown argument '$arg'" >&2
      echo "Usage: $(basename "$0") [--test]" >&2
      exit 1
      ;;
  esac
done

if [ -x "$ROOT/.venv/bin/python" ]; then
  PY="$ROOT/.venv/bin/python"
elif [ -x "/tmp/mules-venv/bin/python" ]; then
  PY="/tmp/mules-venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "Error: No Python interpreter found (.venv, /tmp/mules-venv, or python3)." >&2
  exit 1
fi

if [ ! -f "$ROOT/data/transactions.csv" ]; then
  echo "Error: Missing $ROOT/data/transactions.csv" >&2
  echo "Generate synthetic data first with: python3 data/generate_data.py" >&2
  exit 1
fi

echo "Using Python: $PY"
echo "Repository root: $ROOT"

if [ "$RUN_TESTS" -eq 1 ]; then
  echo "[0/3] Running motif tests (engine/test_motifs.py)..."
  "$PY" engine/test_motifs.py
fi

echo "[1/3] Running graph & ring detection (engine/graph.py)..."
"$PY" engine/graph.py

echo "[2/3] Running account risk scoring (engine/scorer.py)..."
"$PY" engine/scorer.py

echo "[3/3] Running evaluation scorecard (eval/scorecard.py)..."
"$PY" eval/scorecard.py \
  --scores data/out_scores.json \
  --rings data/out_rings.json \
  --accounts data/accounts.csv \
  --ground-truth data/ground_truth.csv
