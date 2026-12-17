"""Pytest ortam kurulumu (A10 QA & Entegrasyon).

Paket depo kökünden düzenlenebilir kurulmamışsa bile test modüllerinin
(``airframe``, ``scenarios``, ``metrics`` ...) import edilebilmesini sağlar:
repo kökü ``sys.path``'in başına eklenir. Kök dizinde ``__init__.py``
bulunmayan düz ``tests/`` düzeninde pytest yalnızca ``tests/`` klasörünü
sys.path'e ekler; bu yüzden kök buradan bağlanır.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parents[1]

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
