#!/usr/bin/env bash
# Arranca King of the Road en el prefijo aislado.
#
# Por defecto usa una ventana de 800x600 (truck.ini: fullscreen=off) para no
# tapar el escritorio. Para una sesión aislada de 1024x768:
#   DESKTOP=king,1024x768 ./analysis/scripts/run_game.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export WINEPREFIX="$ROOT/wine_env"
export WINEDEBUG="${WINEDEBUG:--all}"

cd "$WINEPREFIX/drive_c/target_app"

if [[ -n "${DESKTOP:-}" ]]; then
  exec wine explorer "/desktop=$DESKTOP" 'C:\target_app\King.exe'
fi

exec wine 'C:\target_app\King.exe'
