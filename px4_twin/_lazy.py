"""Tembel (lazy) bağımlılık köprüsü — A5 (PX4 İkizi).

``px4_twin`` paketinin kaldırım kuralı: çekirdek modüller yalnızca stdlib
kullanır; CasADi (plan.md §2 karar 20 — MPC/uyarlamalı adayların araç
seti) yalnızca gerektiğinde ve yalnızca buradan yüklenir. Böylece
``python -c "import px4_twin"`` CasADi kurulu olmayan ortamlarda da
çalışır; eksik bağımlılık Türkçe ve kurulum ipuçlu bir hata ile
raporlanır.

Sahiplik: A5 (plan.md §14.2) — yazma hakkı yalnızca ``px4_twin/``.
"""

from __future__ import annotations

import importlib
from types import ModuleType

__all__ = ["require_casadi"]

_CASADI_SETUP_HINT = "pip install -e '.[sim]'"


def require_casadi() -> ModuleType:
    """CasADi modülünü tembel yükler; yoksa Türkçe ``ImportError`` yükseltir.

    MPC/uyarlamalı otopilot adaylarının modelleme katmanı CasADi ister
    (plan.md §2 karar 20, §11 Faz 4). Import çağrı anında yapılır; paket
    import'u bu bağımlılığa asla zorlanmaz. ``importlib`` sys.modules
    önbelleğini kullandığı için tekrarlanan çağrılar ucuza döner.

    Returns:
        ModuleType: ``casadi`` modülü.

    Raises:
        ImportError: CasADi kurulu değilse; mesaj kurulum komutunu içerir.

    Not:
        Kasıtlı olarak doctest örneklenmez; davranış (istisna mı, modül mü
        döneceği) kurulu ortama bağlıdır. Kullanım kalıbı::

            casadi = require_casadi()   # kuruluysa döner, değilse ImportError
    """
    try:
        return importlib.import_module("casadi")
    except ImportError as exc:
        raise ImportError(
            "CasADi bulunamadı: MPC/uyarlamalı aday hesapları için gerekli "
            "(plan.md §2 karar 20). Kurulum: " + _CASADI_SETUP_HINT
        ) from exc
