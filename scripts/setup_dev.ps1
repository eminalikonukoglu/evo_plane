# Geliştirme ortamı kurulumu (Windows / PowerShell)
$ErrorActionPreference = "Stop"

python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\pip install -e ".[dev]"

.\.venv\Scripts\pytest -q

Write-Host ""
Write-Host "Hazır! Aktivasyon: .\.venv\Scripts\Activate.ps1"
Write-Host "Simülasyon bağımlılıkları için: pip install -e `".[sim]`""
