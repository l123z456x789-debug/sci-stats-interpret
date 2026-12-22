#!/bin/sh
# run_pipeline.sh -- one-shot G01 series unification run.
# Usage: sh run_pipeline.sh [INPUT_DIR] [OUTPUT_DIR]
# Defaults: /input and /app/output (platform runtime layout).
set -u
SKILL_DIR="${SKILL_DIR:-/skills/weekly-skill}"
[ -d "$SKILL_DIR" ] || SKILL_DIR="/app/submission"
INPUT_DIR="${1:-/input}"
OUTPUT_DIR="${2:-/app/output}"
WORK_DIR="${WORK_DIR:-/app/work}"

mkdir -p "$WORK_DIR" "$OUTPUT_DIR"

PY="python3"
command -v python3 >/dev/null 2>&1 || PY="python"

echo "[1/5] unify series"
"$PY" "$SKILL_DIR/tools/unify_series.py" \
    --input-dir "$INPUT_DIR" --output-dir "$OUTPUT_DIR" --work-dir "$WORK_DIR" --json \
    > "$WORK_DIR/unify_summary.json" 2>&1
UNIFY_RC=$?
echo "unify exit=$UNIFY_RC"

echo "[2/5] render PNG previews"
"$PY" "$SKILL_DIR/tools/svg_render.py" --output-dir "$OUTPUT_DIR" --json \
    > "$WORK_DIR/render_summary.json" 2>&1 || true

echo "[3/5] self check (writes verification.json)"
"$PY" "$SKILL_DIR/tools/qa_check.py" \
    --input-dir "$INPUT_DIR" --output-dir "$OUTPUT_DIR" --json \
    > "$WORK_DIR/qa_summary.json" 2>&1 || true

echo "[4/5] build result.json"
CASE_JSON="$INPUT_DIR/case.json"
"$PY" "$SKILL_DIR/tools/build_result.py" \
    --case "$CASE_JSON" --output-dir "$OUTPUT_DIR" --json \
    > "$WORK_DIR/result_summary.json" 2>&1 || true

echo "[5/5] final self check (result.json presence)"
"$PY" "$SKILL_DIR/tools/qa_check.py" \
    --input-dir "$INPUT_DIR" --output-dir "$OUTPUT_DIR" --json \
    >> "$WORK_DIR/qa_summary.json" 2>&1 || true

echo "=== pipeline finished; artifacts in $OUTPUT_DIR ==="
ls -la "$OUTPUT_DIR"
exit $UNIFY_RC
