"""Tembel (lazy) bağımlılık köprüsü — A6 (PX4 SITL Katmanı).

``px4_sitl`` paketinin kaldırım kuralı: çekirdek modüller yalnızca stdlib
kullanır; ``pymavlink`` (Tier-2 MAVLink telemetri yakalama — plan.md §4,
docs/w4_five_agent_plan.md §2e) yalnızca gerektiğinde ve yalnızca buradan
yüklenir. Böylece ``import px4_sitl`` pymavlink kurulu olmayan ortamlarda
(CI dahil — ``[sim]`` extra'sı CI'da KURULMAZ) da çalışır; eksik bağımlılık
Türkçe ve kurulum ipuçlu bir hata ile raporlanır.

Sahiplik: A6 (plan.md §14.2) — yazma hakkı yalnızca ``px4_sitl/``.
"""

from __future__ import annotations

import importlib
from types import ModuleType

__all__ = ["require_pymavlink"]

_PYMAVLINK_SETUP_HINT = "pip install -e '.[sim]'"


def require_pymavlink() -> ModuleType:
    """``pymavlink`` modülünü tembel yükler; yoksa Türkçe ``ImportError`` yükseltir.

    Tier-2 spike'ın MAVLink UDP telemetri yakalama katmanı (``UDP 14540/14550``,
    docs/w4_five_agent_plan.md §2e kanıt sınıfı) pymavlink ister. Import çağrı
    anında yapılır; ``px4_sitl`` paket import'u bu bağımlılığa asla zorlanmaz.
    ``importlib`` sys.modules önbelleğini kullandığı için tekrarlanan çağrılar
    ucuza döner.

    Returns:
        ModuleType: ``pymavlink`` modülü.

    Raises:
        ImportError: pymavlink kurulu değilse; mesaj kurulum komutunu içerir.
    """
    try:
        return importlib.import_module("pymavlink")
    except ImportError as exc:
        raise ImportError(
            "pymavlink bulunamadı: Tier-2 MAVLink telemetri yakalama için gerekli "
            "(docs/w4_five_agent_plan.md §2e; pyproject [sim] extra — CI kurmaz). "
            "Kurulum: " + _PYMAVLINK_SETUP_HINT
        ) from exc
