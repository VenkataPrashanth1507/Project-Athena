#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
if [[ "$PREFIX" != *com.termux* ]]; then
  echo "Open this installer inside Android Termux."
  exit 2
fi
mkdir -p "$HOME/.shortcuts"
cat > "$HOME/.shortcuts/ATHENA" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$ROOT"
bash "$ROOT/RUN_ATHENA.sh"
EOF
chmod 700 "$HOME/.shortcuts/ATHENA"
echo "Athena launcher installed at ~/.shortcuts/ATHENA"
echo "If the Termux:Widget companion app is installed, add its widget to your Android home screen and tap ATHENA."
echo "Otherwise run: cd '$ROOT' && bash RUN_ATHENA.sh"
