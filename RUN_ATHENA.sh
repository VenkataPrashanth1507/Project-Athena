#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
if [[ "$PREFIX" != *com.termux* ]]; then
  echo "This launcher is for Android Termux."
  exit 2
fi
echo "Athena Tablet Console · checking scientific runtime"
pkg install -y termux-tools >/dev/null
# Android/Termux supplies timezone data through the system; tzdata is not a Termux package.
export TZ="${TZ:-$(getprop persist.sys.timezone 2>/dev/null || echo UTC)}"
if ! command -v python >/dev/null 2>&1; then
  pkg install -y python >/dev/null
fi
if ! python -c 'import numpy, pandas' >/dev/null 2>&1; then
  if ! pkg install -y python-numpy python-pandas >/dev/null; then
    echo "Scientific packages unavailable in standard repo; trying Termux User Repository..."
    pkg install -y tur-repo >/dev/null
    echo "Refreshing package indexes after enabling TUR..."
    pkg update -y
    echo "Installing NumPy and Pandas from Termux repositories..."
    pkg install -y python-numpy python-pandas
  fi
fi
python - <<'PY'
try:
    import numpy, pandas
    print("Runtime:", numpy.__version__, "/", pandas.__version__)
except Exception as exc:
    raise SystemExit("NumPy/Pandas missing. Try pkg install tur-repo && pkg install python-numpy python-pandas.") from exc
PY
echo "Running fail-closed tablet regression checks..."
python -m unittest discover -s tablet -p 'test_*.py' -q
OUTDIR="$HOME/storage/shared/Download/Athena"
if [[ ! -d "$HOME/storage/shared" ]]; then
  echo "Requesting storage permission..."
  termux-setup-storage || true
fi
if [[ ! -d "$HOME/storage/shared/Download" ]]; then
  OUTDIR="$ROOT/tablet_output"
fi
mkdir -p "$OUTDIR"
echo "Running Athena V2, V3, Precision-first, RRF and mean-rank models..."
CODE=0
python -u "$ROOT/tablet/run_athena_tablet.py" --output-dir "$OUTDIR" "$@" || CODE=$?
HTML="$OUTDIR/athena_predictions.html"
if [[ -f "$HTML" ]] && command -v termux-open >/dev/null 2>&1; then
  termux-open "$HTML" >/dev/null 2>&1 || true
fi
echo "Results: $HTML"
exit "$CODE"
