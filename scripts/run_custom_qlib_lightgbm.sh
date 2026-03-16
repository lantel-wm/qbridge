#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

CONDA_ENV="qlib"
PYTHONPATH_PREFIX="$ROOT_DIR"
if [[ -n "${PYTHONPATH:-}" ]]; then
  export PYTHONPATH="$PYTHONPATH_PREFIX:$PYTHONPATH"
else
  export PYTHONPATH="$PYTHONPATH_PREFIX"
fi

DATA_CSV_DIR="$ROOT_DIR/data/qlib_csv_daily_hfq"
QLIB_BIN_DIR="$ROOT_DIR/data/qlib_bin_daily_hfq"
WORKFLOW_CONFIG="$ROOT_DIR/configs/qlib/workflow_custom_lightgbm.yaml"
BENCHMARK_CSV="$DATA_CSV_DIR/SH000300.csv"
STOCK_INFO_CSV="$ROOT_DIR/data/ashare_stock_info.csv"
CALENDAR_FILE="$QLIB_BIN_DIR/calendars/day.txt"
INSTRUMENTS_FILE="$QLIB_BIN_DIR/instruments/all.txt"
FILTERED_MARKET_NAME="ashare_mainboard_no_st"
FILTERED_INSTRUMENTS_FILE="$QLIB_BIN_DIR/instruments/${FILTERED_MARKET_NAME}.txt"
BENCHMARK_FEATURE="$QLIB_BIN_DIR/features/sh000300/close.day.bin"
MPLCONFIGDIR="$ROOT_DIR/tmp/matplotlib"
XDG_CACHE_HOME="$ROOT_DIR/tmp/cache"
VISUAL_OUTPUT_ROOT="$ROOT_DIR/outputs/qlib_lightgbm"
REBUILD_BIN="${QBRIDGE_REBUILD_BIN:-0}"

mkdir -p "$MPLCONFIGDIR" "$XDG_CACHE_HOME" "$VISUAL_OUTPUT_ROOT"
export MPLCONFIGDIR
export XDG_CACHE_HOME

run_in_env() {
  conda run --no-capture-output -n "$CONDA_ENV" env PYTHONPATH="$PYTHONPATH" MPLCONFIGDIR="$MPLCONFIGDIR" XDG_CACHE_HOME="$XDG_CACHE_HOME" "$@"
}

echo "[1/6] Checking qlib and lightgbm imports"
run_in_env python - <<'PY'
import lightgbm
from local_qlib.handler import Alpha158NoVwap
import qlib
from pathlib import Path

print("qlib:", Path(qlib.__file__).resolve())
print("lightgbm:", Path(lightgbm.__file__).resolve())
print("handler:", Alpha158NoVwap.__module__)
PY

echo "[2/6] Ensuring benchmark CSV exists"
if [[ ! -f "$BENCHMARK_CSV" ]]; then
  run_in_env python -m local_qlib.akshare_downloader --symbol SH000300 --start-date 2005-01-01
fi

echo "[3/6] Ensuring qlib bin data exists"
if [[ "$REBUILD_BIN" == "1" || ! -f "$CALENDAR_FILE" || ! -f "$INSTRUMENTS_FILE" || ! -f "$BENCHMARK_FEATURE" ]]; then
  run_in_env python "$ROOT_DIR/scripts/dump_custom_qlib_data.py" dump_all \
    --data_path "$DATA_CSV_DIR" \
    --qlib_dir "$QLIB_BIN_DIR" \
    --freq day \
    --max_workers 8
else
  echo "Using existing qlib bin data at $QLIB_BIN_DIR"
fi

echo "[4/6] Refreshing filtered instruments market"
run_in_env python "$ROOT_DIR/scripts/build_filtered_instruments.py" \
  --stock-info-csv "$STOCK_INFO_CSV" \
  --source-instruments "$INSTRUMENTS_FILE" \
  --output-market "$FILTERED_MARKET_NAME" \
  --output-dir "$QLIB_BIN_DIR/instruments"
if [[ ! -f "$FILTERED_INSTRUMENTS_FILE" ]]; then
  echo "Filtered instruments file was not created: $FILTERED_INSTRUMENTS_FILE" >&2
  exit 1
fi

echo "[5/6] Running provider smoke check"
run_in_env python "$ROOT_DIR/scripts/check_qlib_provider.py" --market "$FILTERED_MARKET_NAME"

echo "[6/6] Running qlib workflow and exporting visualizations"
run_in_env python "$ROOT_DIR/scripts/run_qlib_workflow_with_visuals.py" \
  --config "$WORKFLOW_CONFIG" \
  --output-root "$VISUAL_OUTPUT_ROOT" \
  --artifact-path visualization
