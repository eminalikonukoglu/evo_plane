#!/usr/bin/env bash
# Geliştirme ortamı kurulumu (Linux/macOS/WSL2)
set -euo pipefail

python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -e ".[dev]"

.venv/bin/pytest -q

echo ""
echo "Hazır! Aktivasyon: source .venv/bin/activate"
echo 'Simülasyon bağımlılıkları için: pip install -e ".[sim]"'
