"""Pytest ortam kurulumu (A10 QA & Entegrasyon).

Paket depo kökünden düzenlenebilir kurulmamışsa bile test modüllerinin
(``airframe``, ``scenarios``, ``metrics`` ...) import edilebilmesini sağlar:
repo kökü ``sys.path``'in başına eklenir. Kök dizinde ``__init__.py``
bulunmayan düz ``tests/`` düzeninde pytest yalnızca ``tests/`` klasörünü
sys.path'e ekler; bu yüzden kök buradan bağlanır.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT: Path = Path(__file__).resolve().parents[1]

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# ``[sim]`` ekstrası kurulu değilken ``sim`` işaretli testler atlanır. CI test işi
# ekstrayı bilinçli kurmaz (temiz kurulum kanıtı); scipy oraya aerosandbox ile gelir.
SIM_MODULES: tuple[str, ...] = ("jsbsim", "aerosandbox", "scipy")
MISSING_SIM: tuple[str, ...] = tuple(
    name for name in SIM_MODULES if importlib.util.find_spec(name) is None
)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Simülasyon paketleri eksikse ``sim`` işaretli testleri nedeniyle atla."""
    if not MISSING_SIM:
        return
    skip = pytest.mark.skip(reason="[sim] kurulu değil: " + ", ".join(MISSING_SIM))
    for item in items:
        if item.get_closest_marker("sim") is not None:
            item.add_marker(skip)
