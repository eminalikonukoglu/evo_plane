"""Koşu koruması: klasör kilidi, durum yazımı, sentez önbelleği.

* ``run_lock`` — aynı çıktı klasöründe ikinci koşuyu reddeder. Kilit işletim
  sistemi dosya kilididir: süreç çökerse kendiliğinden kalkar.
* ``write_json_or_raise`` — durum yazılamazsa koşuyu açık hatayla durdurur.
* ``SynthesisCache`` — aynı gövde + otopilot + tohum + kod için otopilot ayarını
  bir kez hesaplar.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from orchestrator.chain_state import atomic_write_json

__all__ = [
    "LOCK_FILENAME",
    "SYNTH_CACHE_ENV",
    "RunLockedError",
    "StateWriteError",
    "SynthesisCache",
    "run_lock",
    "write_json_or_raise",
]

LOCK_FILENAME: str = "w12_run.lock"
SYNTH_CACHE_ENV: str = "W12_SYNTH_CACHE_DIR"
#: Önbellek klasörü (``off`` → kapalı; yoksa ``<repo>/artifacts/synth_cache``).

_REPO_ROOT: Path = Path(__file__).resolve().parents[1]
#: Sentez sonucunu belirleyen kod: biri değişirse eski kayıtlar kullanılmaz.
_CODE_DIRS: tuple[str, ...] = ("px4_twin", "runner_jsbsim", "scenarios", "airframe")


class RunLockedError(RuntimeError):
    """Klasörde başka bir koşu sürüyor."""


class StateWriteError(OSError):
    """Koşu durumu diske yazılamadı."""


@contextlib.contextmanager
def run_lock(root: str | Path) -> Iterator[None]:
    """``root`` için tekil koşu kilidini tutar; doluysa ``RunLockedError``."""
    path = Path(root) / LOCK_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RunLockedError(
                f"Bu klasörde başka bir koşu sürüyor: {Path(root)} "
                "(aynı klasöre ikinci koşu başlatılamaz)"
            ) from exc
        yield
    finally:
        # Dosyanın kapanması kilidi bırakır.
        handle.close()


def write_json_or_raise(path: str | Path, payload: Any, *, attempts: int = 5) -> None:
    """Atomik yazar; geçici dosya kilidine karşı yeniden dener, olmazsa durdurur."""
    for attempt in range(attempts):
        if atomic_write_json(path, payload):
            return
        if attempt + 1 < attempts:
            time.sleep(0.2 * (attempt + 1))
    raise StateWriteError(
        f"Koşu durumu yazılamadı: {path} (disk dolu, izin yok ya da dosya kilitli). "
        "Koşu, sonuç kaybetmemek için durduruldu; sorunu giderip --resume ile sürdürün."
    )


def _code_digest() -> str:
    """Sentez sonucunu etkileyen kaynak dosyaların özeti."""
    digest = hashlib.sha256()
    for name in _CODE_DIRS:
        for path in sorted((_REPO_ROOT / name).rglob("*.py")):
            digest.update(path.relative_to(_REPO_ROOT).as_posix().encode())
            digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


class SynthesisCache:
    """Başarılı otopilot ayarlarının disk önbelleği."""

    def __init__(self, directory: str | Path | None = None) -> None:
        raw = os.environ.get(SYNTH_CACHE_ENV, "").strip() if directory is None else ""
        self.enabled = raw.lower() != "off"
        self.directory = Path(
            directory or raw or _REPO_ROOT / "artifacts" / "synth_cache"
        )

    def path_for(
        self, aircraft_def: Mapping[str, Any], autopilot_def: Mapping[str, Any], seed: int
    ) -> Path:
        """Girdilerin ve kodun özetinden dosya yolu."""
        payload = json.dumps(
            [aircraft_def, autopilot_def, int(seed), _code_digest()],
            sort_keys=True,
            ensure_ascii=False,
        )
        name = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return self.directory / f"{name}.json"

    def load(self, path: Path) -> dict[str, Any] | None:
        """Kayıt varsa sonucu döndürür; bozuk kayıt yok sayılır."""
        if not self.enabled:
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return payload if isinstance(payload, dict) and payload.get("ok") else None

    def store(self, path: Path, result: Mapping[str, Any]) -> None:
        """Yalnız başarılı ve altyapı hatası görmemiş sonucu saklar.

        Yazılamazsa sessizce geçilir: önbellek yalnız hızlandırıcıdır.
        """
        if self.enabled and result.get("ok") and not result.get("infra_events"):
            atomic_write_json(path, copy.deepcopy(dict(result)))
