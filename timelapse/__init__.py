"""A9 — Evrim Timelapse Oynatıcısı paketi (plan.md §9, §14.1 A9 satırı).

``PlayerBuilder``, A8'in yazdığı ``evolution_snapshots/gen_NNN/`` paketlerini
toplar ve tek sayfalık interaktif HTML oynatıcı üretir (plan.md §2 karar
#22): 3D jet morfolojisi, otopilot mimari evrimi, şampiyon iniş
karşılaştırması ve performans/risk eğrisi; altta Generation Slider +
Oynat/Duraklat düğmesi.

Dışa açılan isimler tembel yüklenir (PEP 562); böylece
``python -m timelapse.build`` çalışırken modül çift-import uyarısı üretilmez.

Sahiplik: A9 (plan.md §14.2) — yazma hakkı yalnızca ``timelapse/`` klasöründe.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "MERMAID_CDN_URL",
    "PlayerBuilder",
]

_EXPORT_MODULES: dict[str, str] = {
    "MERMAID_CDN_URL": ".build",
    "PlayerBuilder": ".build",
}


def __getattr__(name: str) -> Any:
    """Paket düzeyinde tembel dışa aktarım (PEP 562)."""
    module_name = _EXPORT_MODULES.get(name)
    if module_name is None:
        raise AttributeError(f"timelapse paketinde {name!r} yok")
    import importlib

    return getattr(importlib.import_module(module_name, __name__), name)


def __dir__() -> list[str]:
    """``dir(timelapse)`` için dışa açık isimleri döndürür."""
    return sorted(__all__)
