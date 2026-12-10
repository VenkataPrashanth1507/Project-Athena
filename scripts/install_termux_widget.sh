#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

REPO="${HOME}/Project-Athena"
SHORTCUTS="${HOME}/.shortcuts"
TARGET="${SHORTCUTS}/Athena-Refresh"

if [ ! -d "${REPO}/.git" ]; then
  echo "Repository not found at ${REPO}. Clone it into ~/Project-Athena first."
  exit 1
fi
if ! command -v proot-distro >/dev/null 2>&1; then
  echo "Install proot-distro in Termux first: pkg install proot-distro"
  exit 1
fi

mkdir -p "${SHORTCUTS}"
chmod 700 "${SHORTCUTS}"
cat > "${TARGET}" <<'WIDGET'
#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail
REPO="/data/data/com.termux/files/home/Project-Athena"
DEBIAN_COMMAND="cd '${REPO}' && { [ -x /opt/athena-venv/bin/python ] || { echo 'Athena Python environment is missing in Debian. Run the one-time setup first.'; exit 2; }; } && exec /opt/athena-venv/bin/python scripts/athena_tablet.py refresh --watch"

if command -v termux-wake-lock >/dev/null 2>&1; then termux-wake-lock || true; fi
STATUS=0
proot-distro login debian -- bash -lc "${DEBIAN_COMMAND}" || STATUS=$?
if command -v termux-wake-unlock >/dev/null 2>&1; then termux-wake-unlock || true; fi

if [ "${STATUS}" -eq 0 ]; then
  command -v termux-open-url >/dev/null 2>&1 && termux-open-url "https://project-athena-dashboard.onrender.com" || true
else
  command -v termux-open-url >/dev/null 2>&1 && termux-open-url "https://github.com/VenkataPrashanth1507/Project-Athena/actions" || true
fi
exit "${STATUS}"
WIDGET
chmod 700 "${TARGET}"

echo "Installed Termux:Widget shortcut: ${TARGET}"
echo "Add the Termux:Widget to the Android home screen and select Athena-Refresh."
echo "One-time prerequisite inside Debian: python3 scripts/athena_tablet.py setup"
