"""A1 — Çok-nesilli zincirin kalıcı durumu (W10: ``run_state.json`` + resume).

Uzun gece koşuları (500 epok hedefi) kesintide en fazla bir epok kaybetmeli
ve tamamlanmış paketlerin bütünlüğü doğrulanabilmelidir. Bu modül
``orchestrator.multigen`` sürücüsünün ihtiyaç duyduğu **saf veri** katmanıdır:

* ``RUN_STATE_FILENAME`` — ``<out_root>/run_state.json``: zincirin devam
  edebilmesi için gereken tüm değişken durum (plan parametreleri,
  ``next_generation``, şampiyon özeti/skoru/nesli, şampiyon zinciri, strateji
  hafızası, değerlendirilmiş tanım/gövde parmak izleri, morf aday sayacı,
  nesil kayıtları, hatalar, epok süreleri, durma nedeni).
* ``atomic_write_json`` — benzersiz geçici ad (``.<pid>.<uuid>``) + ``os.replace``
  ile atomik yazım; yarım yazılmış dosya bırakmaz.
* ``load_run_state`` / ``validate_run_state`` — bozuk/eksik/uyumsuz durumu
  sessizce kabul etmez; açık Türkçe ``ValueError`` fırlatır (varsayım yok).
* ``snapshot_intact`` — tamamlanmış bir ``gen_NNN`` snapshot paketinin
  ``snapshot_manifest.json`` içindeki ``sha256`` özetini diskteki içerik
  dosyalarından yeniden hesaplayıp doğrular (eksik/bozuk dosya → ``False``;
  sürücü o nesli baştan koşar).

Kod sahipliği: A1 (plan.md §14.2). Bu modül yalnız standart kütüphane kullanır.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import uuid
from pathlib import Path
from typing import Any

__all__ = [
    "MANIFEST_FILENAME",
    "REQUIRED_STATE_KEYS",
    "RUN_STATE_FILENAME",
    "STATE_SCHEMA_VERSION",
    "atomic_write_json",
    "load_run_state",
    "save_run_state",
    "snapshot_intact",
    "validate_run_state",
]

RUN_STATE_FILENAME = "run_state.json"
#: Zincir durum dosyası adı (``<out_root>/run_state.json``).

STATE_SCHEMA_VERSION = 1
#: Durum şeması sürümü; uyumsuz sürüm açık hatayla reddedilir.

MANIFEST_FILENAME = "snapshot_manifest.json"
#: Snapshot paketi manifest dosyası (``snapshots`` sözleşmesi).

REQUIRED_STATE_KEYS: tuple[str, ...] = (
    "schema_version",
    "n_planned",
    "count",
    "base_seed",
    "paired",
    "early_stop",
    "max_minutes",
    "base_use_twin",
    "cruise_speedup",
    "next_generation",
    "produced_roots",
    "incumbent",
    "champion_score",
    "champion_generation",
    "incumbent_chain",
    "strategy_weights",
    "evaluated_fingerprints",
    "evaluated_airframes",
    "morph_attempt",
    "generations",
    "errors",
    "epoch_times",
    "stopped_reason",
)
#: ``run_state.json`` içinde zorunlu alanlar (resume doğrulaması).


def atomic_write_json(path: str | Path, payload: Any) -> bool:
    """JSON yükünü benzersiz geçici dosya + ``os.replace`` ile atomik yazar.

    Geçici ad ``.<dosya>.tmp.<pid>.<uuid12>`` biçimindedir: eşzamanlı iki
    yazıcı (ya da yarım kalmış önceki süreç) aynı geçici dosyaya çakışmaz.
    Yazım başarısızsa geçici dosya temizlenir ve ``False`` dönülür — çağıran
    (sürücü) kendi hata katmanıyla sürer.

    Args:
        path: Hedef dosya yolu.
        payload: JSON'a serileştirilebilir yük.

    Returns:
        ``True`` dosya atomik olarak yazıldı; ``False`` yazılamadı.
    """
    target = Path(path)
    tmp = target.with_name(
        f"{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:12]}"
    )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, target)
        return True
    except (OSError, TypeError, ValueError):
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def save_run_state(path: str | Path, state: dict[str, Any]) -> bool:
    """Zincir durumunu ``schema_version`` ile birlikte atomik yazar.

    Args:
        path: ``run_state.json`` yolu.
        state: Durum sözlüğü (sürüm alanı otomatik eklenir).

    Returns:
        ``atomic_write_json`` sonucu (``True`` başarılı).
    """
    payload = dict(state)
    payload["schema_version"] = STATE_SCHEMA_VERSION
    return atomic_write_json(path, payload)


def _is_number(value: Any) -> bool:
    """Sonlu ``int``/``float`` (bool hariç) mi?"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def validate_run_state(state: Any) -> dict[str, Any]:
    """Durum sözlüğünü şema/alan denetiminden geçirir ve geri döndürür.

    Args:
        state: ``json.loads`` çıktısı (ya da elle kurulmuş sözlük).

    Returns:
        Doğrulanmış durum sözlüğü (aynı nesne).

    Raises:
        TypeError: Kök nesne değilse ya da bir alanın tipi geçersizse.
        ValueError: Sürüm uyumsuzsa, zorunlu alan eksikse ya da kritik alan
            aralığı geçersizse. Mesaj Türkçe ve alanı açıklar.
    """
    if not isinstance(state, dict):
        raise TypeError("run_state.json kökü JSON nesnesi (dict) olmalı")
    missing = [key for key in REQUIRED_STATE_KEYS if key not in state]
    if missing:
        raise ValueError(f"run_state.json zorunlu alanlar eksik: {', '.join(missing)}")
    version = state.get("schema_version")
    if version != STATE_SCHEMA_VERSION:
        raise ValueError(
            f"run_state.json şema sürümü uyumsuz: {version!r} "
            f"(beklenen {STATE_SCHEMA_VERSION})"
        )
    for key in ("n_planned", "count", "next_generation", "champion_generation", "morph_attempt"):
        value = state.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"run_state.json alanı tamsayı olmalı: {key}={value!r}")
    if state["n_planned"] < 1:
        raise ValueError(f"run_state.json n_planned en az 1 olmalı: {state['n_planned']!r}")
    if state["count"] < 1:
        raise ValueError(f"run_state.json count en az 1 olmalı: {state['count']!r}")
    if state["champion_generation"] < -1:
        raise ValueError(
            f"run_state.json champion_generation geçersiz: {state['champion_generation']!r}"
        )
    if state["next_generation"] < 0:
        raise ValueError(
            f"run_state.json next_generation negatif olamaz: {state['next_generation']!r}"
        )
    if state["morph_attempt"] < 0:
        raise ValueError(
            f"run_state.json morph_attempt negatif olamaz: {state['morph_attempt']!r}"
        )
    for key in ("base_seed",):
        value = state.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"run_state.json alanı tamsayı olmalı: {key}={value!r}")
    for key in ("champion_score",):
        if not _is_number(state.get(key)):
            raise ValueError(f"run_state.json alanı sayısal olmalı: {key}={state.get(key)!r}")
    for key in ("max_minutes", "cruise_speedup"):
        if not _is_number(state.get(key)):
            raise ValueError(f"run_state.json alanı sayısal olmalı: {key}={state.get(key)!r}")
    if state["cruise_speedup"] <= 0:
        raise ValueError(
            f"run_state.json cruise_speedup pozitif olmalı: {state['cruise_speedup']!r}"
        )
    for key in ("paired", "early_stop", "base_use_twin"):
        if not isinstance(state.get(key), bool):
            raise TypeError(f"run_state.json alanı mantıksal olmalı: {key}={state.get(key)!r}")
    if not isinstance(state.get("stopped_reason"), str):
        raise TypeError("run_state.json stopped_reason metin olmalı")
    if state.get("incumbent") is not None and not isinstance(state.get("incumbent"), dict):
        raise TypeError("run_state.json incumbent sözlük ya da null olmalı")
    for key in ("produced_roots", "generations", "errors", "epoch_times", "incumbent_chain",
                "evaluated_fingerprints", "evaluated_airframes"):
        if not isinstance(state.get(key), list):
            raise TypeError(f"run_state.json alanı liste olmalı: {key}")
    if not isinstance(state.get("strategy_weights"), dict):
        raise TypeError("run_state.json strategy_weights sözlük olmalı")
    init_from = state.get("init_from")
    if init_from is not None and not isinstance(init_from, str):
        raise TypeError("run_state.json init_from metin ya da null olmalı")
    for index, item in enumerate(state["produced_roots"]):
        if not isinstance(item, str):
            raise TypeError(f"run_state.json produced_roots[{index}] metin olmalı")
    for index, item in enumerate(state["incumbent_chain"]):
        if not isinstance(item, dict) or not {"generation", "score", "champion_dir"} <= set(item):
            raise ValueError(
                f"run_state.json incumbent_chain[{index}] "
                "{generation, score, champion_dir} taşımalı"
            )
    for key in ("evaluated_fingerprints", "evaluated_airframes"):
        for index, item in enumerate(state[key]):
            if not isinstance(item, dict) or not {"period", "fingerprint", "generation"} <= set(item):
                raise ValueError(
                    f"run_state.json {key}[{index}] "
                    "{period, fingerprint, generation} taşımalı"
                )
    return state


def load_run_state(path: str | Path) -> dict[str, Any]:
    """``run_state.json``'ı okur ve doğrular.

    Args:
        path: Durum dosyası yolu.

    Returns:
        Doğrulanmış durum sözlüğü.

    Raises:
        FileNotFoundError: Dosya yoksa (mesaj Türkçe).
        ValueError: JSON bozuksa ya da şema/alan doğrulaması başarısızsa.
    """
    state_path = Path(path)
    if not state_path.is_file():
        raise FileNotFoundError(
            f"run_state.json bulunamadı: {state_path} "
            "(--resume için önce resume'suz bir koşum gerekir)"
        )
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"run_state.json okunamadı/bozuk ({state_path}): {exc}") from exc
    try:
        return validate_run_state(payload)
    except TypeError as exc:
        raise ValueError(f"run_state.json alan tipi geçersiz ({state_path}): {exc}") from exc


def snapshot_intact(snapshot_dir: str | Path) -> bool:
    """Tamamlanmış snapshot paketinin manifest SHA-256'sını diskten doğrular.

    Doğrulama (``snapshots.writer`` kuralıyla birebir): manifestteki boş
    olmayan tüm ``files`` yolları paket kökü (``snapshot_dir.parent``) altında
    var olmalı ve dosya adına göre alfabetik sırayla ham baytları tek bir
    SHA-256'ya beslenince manifestteki ``sha256`` değerini vermelidir.
    ``snapshot_manifest.json`` eksik/bozuk, listelenen dosya eksik ya da özet
    tutmuyorsa ``False`` döner (sürücü o nesli baştan koşar).

    Args:
        snapshot_dir: ``.../artifacts/genN_run/gen_NNN`` paket dizini.

    Returns:
        Paket bütünlüğü sağlamsa ``True``, değilse ``False``.
    """
    snap = Path(snapshot_dir)
    manifest_path = snap / MANIFEST_FILENAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(manifest, dict):
        return False
    files = manifest.get("files")
    recorded = manifest.get("sha256")
    if not isinstance(files, dict) or not isinstance(recorded, str) or not recorded:
        return False
    base_path = snap.parent
    try:
        base = base_path.resolve()
    except OSError:
        return False
    present: list[Path] = []
    for rel in files.values():
        if not isinstance(rel, str):
            return False
        if not rel:
            continue  # boş yol: manifestte "dosya yok" anlamına gelir
        try:
            candidate = (base_path / rel).resolve()
            candidate.relative_to(base)
        except (OSError, ValueError):
            return False
        if not candidate.is_file():
            return False
        present.append(candidate)
    if not present:
        return False
    try:
        digest = hashlib.sha256()
        for item in sorted(present, key=lambda entry: entry.name):
            digest.update(item.read_bytes())
    except OSError:
        return False
    return digest.hexdigest() == recorded
