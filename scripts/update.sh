#!/usr/bin/env bash
# Aktualizacja: BIP -> data/ -> docs/ -> git push (GitHub Pages publikuje sam).
# Użycie: scripts/update.sh [argumenty dla python -m pipeline.run]
# Zmienne: PYTHON (domyślnie .venv/bin/python albo python3).
set -euo pipefail
cd "$(dirname "$0")/.."

exec 9>".update.lock"
if ! flock -n 9; then
  echo "Aktualizacja juz trwa - koncze." >&2
  exit 0
fi

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
fi

git pull --rebase --autostash -q
"$PY" -m pipeline.run "$@"

git add data docs
if git diff --cached --quiet; then
  echo "Brak zmian do opublikowania."
  exit 0
fi
git commit -q -m "dane: aktualizacja $(date +%F)"
git push -q
echo "Opublikowano: $(git log -1 --format=%h)"
