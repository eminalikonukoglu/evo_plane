"""W12 D3 A4 — İşçi sayısı çözümü (plan §5 D3 A4-4; S11).

Eski davranış: ``run_generation`` işçi sayısını ``min(count, WORKERS_CEILING=5)``
ile sınırlıyordu (plan.md §2 karar 24). W12 D3'ten itibaren varsayılan işçi
sayısı ``EVO_WORKERS`` ortam değişkeni pozitif tamsayıysa o değer, değilse
``max(1, os.cpu_count() − 4)`` olarak çözülür. Çağıran açıkça ``workers``
verirse çözümleyici o değeri aynen kullanır (``None`` = çözümle).

Kullanım::

    from orchestrator.workers import resolve_workers
    n = resolve_workers()          # EVO_WORKERS ya da max(1, cpu − 4)
    n = resolve_workers(3)         # açık değer → 3
    n = resolve_workers(None)      # ortam / CPU kuralı

Kod sahipliği: A4 (``orchestrator/*``). Yalnız standart kütüphane kullanır.
"""

from __future__ import annotations

import os

__all__ = [
    "EVO_WORKERS_ENV",
    "WORKER_MARGIN",
    "resolve_workers",
]

EVO_WORKERS_ENV: str = "EVO_WORKERS"
#: İşçi sayısını geçersiz kılan ortam değişkeni (pozitif tamsayı).

WORKER_MARGIN: int = 4
#: Varsayılan işçi sayısı: ``max(1, cpu_count − WORKER_MARGIN)``.


def _env_workers() -> int | None:
    """``EVO_WORKERS`` pozitif tamsayıysa döndürür; yoksa/geçersizse ``None``."""
    raw = os.environ.get(EVO_WORKERS_ENV)
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    if value <= 0:
        return None
    return value


def resolve_workers(workers: int | None = None) -> int:
    """Etkin işçi (süreç) sayısını çözer.

    * ``workers`` açıkça verilmişse (``None`` değilse) doğrulanır ve aynen
      döndürülür (pozitif tamsayı değilse ``ValueError``).
    * Aksi halde ``EVO_WORKERS`` ortam değişkeni pozitif tamsayıysa o döner.
    * Değilse ``max(1, os.cpu_count() − WORKER_MARGIN)`` döner (CPU sayısı
      bilinmiyorsa 1).

    Args:
        workers: Açık işçi sayısı ya da ``None`` (ortam / CPU kuralı).

    Returns:
        En az 1 işçi sayısı.

    Raises:
        ValueError: Açık ``workers`` değeri pozitif tamsayı değilse.
    """
    if workers is not None:
        if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
            raise ValueError(f"workers pozitif tamsayı olmalı (mevcut: {workers!r})")
        return int(workers)
    env_value = _env_workers()
    if env_value is not None:
        return env_value
    cpu = os.cpu_count() or 1
    return max(1, int(cpu) - WORKER_MARGIN)
