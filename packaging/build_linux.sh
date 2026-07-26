#!/usr/bin/env bash
# Build CANalyzer as a standalone Linux executable (onedir bundle).
# Usage:  packaging/build_linux.sh [--onefile]
set -euo pipefail
cd "$(dirname "$0")/.."

python -m pip install --quiet pyinstaller

EXTRA=""
if [[ "${1:-}" == "--onefile" ]]; then
    export ONE_FILE=1
    echo ">> Building single-file executable..."
else
    echo ">> Building onedir bundle..."
fi

python -m PyInstaller packaging/canalyzer.spec --distpath dist --workpath build --clean --noconfirm

echo ""
echo ">> Done. Output:"
if [[ "${1:-}" == "--onefile" ]]; then
    ls -lh dist/CANalyzer
else
    ls -lh dist/CANalyzer/CANalyzer
    echo ">> Run with: ./dist/CANalyzer/CANalyzer"
fi
