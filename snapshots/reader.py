"""A8 — Snapshot okuyucu ve doğrulayıcı (plan.md §8, §14.1).

``snapshots.writer``'ın ürettiği 4 dosyalık "Evrim Özeti Paketi"nin **okuma
tarafı**: manifest doğrulama, SHA-256 bütünlük denetimi ve iki nesil arası
fark raporu. Tüketiciler (plan.md §14.1): A9 (Timelapse Oynatıcı) paketleri
manifest üzerinden okur; A1 (Orkestratör) nesil raporuna güvenmeden önce
bütünlüğü buradan doğrular. Bu modül **salt okurdur**: hiçbir paket dosyasını
değiştirmez, yalnızca rapor üretir.

Üç ana işlev:

* ``load_manifest``    — manifesti okur, sözleşme alan setine göre doğrular.
* ``verify_hashes``    — manifestteki dosyaların SHA-256 bütünlüğünü yeniden
  hesaplar (``snapshots.writer.combined_sha256`` kuralıyla birebir aynı).
* ``diff_generation``  — iki nesil paketini karşılaştırır: hangi dosyalar
  değişti/büyüdü/küçüldü ve ``metrics.json`` alan farkları (A1'in nesil
  raporu ile A9'un zaman çizelgesi/slider'ının temel verisi).

Şema dosyası bilinçli olarak **okunmaz** (gerekçe):
``contracts/schemas/snapshot_manifest.schema.json`` DONMUŞ bir sözleşmedir
(v1.0.0); zorunlu alan seti bu modüldeki sabitlere birebir kopyalanmıştır.
Çalışma anında şema okumak/parselamak yerine alan listesi kodda tutulur; böyle
ce (1) yalnızca standart kütüphane kullanılır (``jsonschema`` bağımlılığı
doğmaz), (2) şema-örnek uyumu zaten ``tests/test_contracts.py`` tarafından
denetlenir, (3) okuyucu her dizinden bağımsız çalışır. Şemanın yeni bir
sürümü çıkarsa bu sabitleri güncellemek A8'in (bu modülün) sorumluluğudur.

Sahiplik: A8 (plan.md §14.2) — yazma hakkı yalnızca ``snapshots/`` klasöründe.
Yalnızca standart kütüphane kullanılır (Python 3.11+).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict, cast

from snapshots.writer import MANIFEST_FILENAME, combined_sha256

__all__ = [
    "DiffReport",
    "FieldDelta",
    "FileDiff",
    "ManifestDict",
    "ManifestFilesDict",
    "VerifyReport",
    "diff_generation",
    "load_manifest",
    "resolve_manifest_paths",
    "verify_hashes",
]

# snapshot_manifest.schema.json (v1.0.0) "required" listesinin kod kopyası.
# Şema DONMUŞTUR; sürüm değişirse bu sabit de güncellenmelidir (modül docstring).
REQUIRED_MANIFEST_FIELDS: tuple[str, ...] = ("created_utc", "files", "generation", "sha256")

# manifest.files altındaki 4 zorunlu anahtar (şema: files.required). Bu sıra,
# raporlardaki satır sırasını da belirler (yazıcının yazım sırasıyla aynı).
REQUIRED_FILE_KEYS: tuple[str, ...] = (
    "aircraft_mesh",
    "autopilot_graph",
    "champion_flight",
    "metrics",
)

# Şema: sha256 "64 onaltılık karakter"; yazıcı küçük harf üretir, okuyucu aynısını ister.
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")

# Float gürültüsünü bastırmak için metrics delta yuvarlama hassasiyeti.
_METRIC_DELTA_DIGITS = 6


class ManifestFilesDict(TypedDict):
    """Manifest ``files`` alt nesnesinin tip kopyası (şema ``properties``).

    ``champion_flight`` kayıt yoksa boş string olabilir (``snapshots/README.md``
    tüketim notu 4); diğer üç anahtar şemada ``minLength: 1`` ile doludur.
    """

    aircraft_mesh: str
    autopilot_graph: str
    champion_flight: str
    metrics: str


class ManifestDict(TypedDict):
    """``snapshot_manifest.json`` kök nesnesinin tip kopyası (şema ``properties``)."""

    generation: int
    files: ManifestFilesDict
    sha256: str
    created_utc: str


@dataclass(frozen=True, slots=True)
class VerifyReport:
    """Bir nesil paketinin bütünlük raporu (``verify_hashes`` çıktısı).

    Attributes:
        gen_dir: Doğrulanan paket dizini.
        generation: Manifestten okunan nesil numarası.
        manifest_sha256: Manifestin beyan ettiği birleşik özet.
        recomputed_sha256: Diskten yeniden hesaplanan özet; eksik dosya varsa
            ``None`` (eksik özetle karşılaştırma anlamsızdır).
        ok: Beyan edilen özetle disk özeti eşleşen dosyalar (kök-göreli yol).
        broken: Dosyası diskte olan ama birleşik özeti eşleşmeyen paketin
            **tüm mevcut** dosyaları (şüpheli listesi; aşağıdaki nota bakınız).
        missing: Manifestte listeli ama diskte bulunamayan dosyalar.
        total_bytes: Okunabilen dosyaların toplam boyutu.
        file_sizes: Dosya başına bayt sayısı (anahtar: kök-göreli yol).
        file_digests: Dosya başına SHA-256 (teşhis amaçlı; manifestte dosya
            bazlı özet bulunmadığı için birleşik özet eşleşmezse hangi
            dosyanın değiştiği bu özetlerle karşılaştırılarak dışarıda
            bulunabilir).

    Not: DONMUŞ manifest sözleşmesinde dosya bazlı özet yoktur; bu yüzden
    birleşik özet uyuşmazlığı tek tek dosyalara izole edilemez. ``broken``
    bu nedenle "kesin bozuk" değil "paket bütünlüğü bozuk, bu dosyalar
    şüpheli" anlamındadır. ``valid`` yalnızca eksik yok ve birleşik özet
    eşleştiğinde ``True``'dur.
    """

    gen_dir: Path
    generation: int
    manifest_sha256: str
    recomputed_sha256: str | None
    ok: tuple[str, ...]
    broken: tuple[str, ...]
    missing: tuple[str, ...]
    total_bytes: int
    file_sizes: dict[str, int]
    file_digests: dict[str, str]

    @property
    def valid(self) -> bool:
        """Paketin güvenle okunabilir olup olmadığı (eksik yok + özet eşleşti)."""
        return (
            not self.missing
            and not self.broken
            and self.recomputed_sha256 == self.manifest_sha256
        )


@dataclass(frozen=True, slots=True)
class FileDiff:
    """Tek bir içerik dosyasının A→B farkı (``DiffReport.file_diffs`` öğesi).

    Attributes:
        key: Manifest anahtarı (``aircraft_mesh`` ... ``metrics``).
        rel: Kök-göreli dosya yolu (etiket olarak B'ninki, yoksa A'nınki).
        a_bytes / b_bytes: Taraflardaki boyut; dosya yoksa ``None``.
        a_sha256 / b_sha256: Taraflardaki dosya-bazlı SHA-256; yoksa ``None``.
        content_changed: Her iki tarafta da dosya var ve özetleri farklı.
        byte_delta: ``b_bytes - a_bytes``; bir taraf eksikse ``None``.
    """

    key: str
    rel: str
    a_bytes: int | None
    b_bytes: int | None
    a_sha256: str | None
    b_sha256: str | None
    content_changed: bool
    byte_delta: int | None


@dataclass(frozen=True, slots=True)
class FieldDelta:
    """Tek bir metrics alanının A→B değer farkı (``DiffReport.metrics_changed``).

    Alan yolları iç içe sözlükler için nokta ile düzleştirilir (ör.
    ``plateau.improvement_pct``). Liste türü alanlarda (ör. ``rca.physical``)
    ``delta`` anlamsızdır ve ``None`` kalır.
    """

    field: str
    old: Any
    new: Any
    delta: float | None


@dataclass(frozen=True, slots=True)
class DiffReport:
    """İki nesil paketi arasındaki fark raporu (``diff_generation`` çıktısı).

    Attributes:
        a_dir / b_dir: Karşılaştırılan paket dizinleri (A = eski, B = yeni).
        a_generation / b_generation: Manifestlerden okunan nesil numaraları.
        a_package_sha256 / b_package_sha256: Paketlerin manifest ``sha256``'ları.
        same_package_sha256: İki paketin birleşik özeti aynı mı (aynı içerik).
        file_diffs: Şema anahtar sırasına göre dosya bazlı farklar.
        changed: İçeriği (bayt düzeyinde) değişen dosyalar.
        grew: Boyutu büyüyen dosyalar (``changed`` ile kesişebilir).
        shrank: Boyutu küçülen dosyalar (``changed`` ile kesişebilir).
        unchanged: İçeriği ve boyutu aynı kalan dosyalar.
        a_total_bytes / b_total_bytes / total_byte_delta: Paket içerik
            toplamları ve farkı (eksik dosyalar toplanmaz).
        metrics_added: Yalnız B'de görünen düzleştirilmiş alan yolları.
        metrics_removed: Yalnız A'da görünen düzleştirilmiş alan yolları.
        metrics_changed: Ortak alanlarda değer farkları (sıralı).
    """

    a_dir: Path
    b_dir: Path
    a_generation: int
    b_generation: int
    a_package_sha256: str
    b_package_sha256: str
    same_package_sha256: bool
    file_diffs: tuple[FileDiff, ...]
    changed: tuple[str, ...]
    grew: tuple[str, ...]
    shrank: tuple[str, ...]
    unchanged: tuple[str, ...]
    a_total_bytes: int
    b_total_bytes: int
    total_byte_delta: int
    metrics_added: tuple[str, ...]
    metrics_removed: tuple[str, ...]
    metrics_changed: tuple[FieldDelta, ...]


@dataclass(frozen=True, slots=True)
class _FileFact:
    """Dahili: bir taraftaki dosyanın disk gerçeği (yol/boyut/özet)."""

    rel: str
    path: Path | None
    size: int | None
    digest: str | None


def load_manifest(gen_dir: Path) -> ManifestDict:
    """Nesil paketinin manifestini okur ve sözleşme alan setine göre doğrular.

    Denetlenen sözleşme: ``snapshot_manifest.schema.json`` (v1.0.0) — alan
    listesi koddaki sabitlerden gelir, şema dosyası okunmaz (gerekçe için
    modül docstring'ine bakınız). Manifestte listelenmeyen ek alanlar ileriye
    dönük uyumluluk için serbesttir (şemada ``additionalProperties`` kısıtı yok).

    Args:
        gen_dir: Nesil paket dizini (``.../evolution_snapshots/gen_NNN``).

    Returns:
        Doğrulanmış manifest sözlüğü.

    Raises:
        FileNotFoundError: Manifest dosyası yoksa.
        TypeError: JSON kökü bir nesne (dict), ``files`` alt nesnesi ya da
            ``files.*`` değerleri beklenen tipte değilse.
        ValueError: Zorunlu alan eksik ya da değer/biçem sözleşmeye aykırıysa
            (Türkçe mesajlı).
    """
    path = gen_dir / MANIFEST_FILENAME
    if not path.is_file():
        msg = (
            f"Snapshot manifesti bulunamadı: {path} "
            f"(beklenen dosya adı: {MANIFEST_FILENAME}; paketi SnapshotWriter yazar — plan.md §8)"
        )
        raise FileNotFoundError(msg)
    payload: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        msg = f"Manifest JSON kökü bir nesne (dict) olmalıdır: {path}"
        raise TypeError(msg)

    missing_fields = [name for name in REQUIRED_MANIFEST_FIELDS if name not in payload]
    if missing_fields:
        msg = (
            f"Manifest'te zorunlu alan(lar) eksik: {', '.join(missing_fields)} "
            f"(dosya: {path}; sözleşme: snapshot_manifest.schema.json v1.0.0)"
        )
        raise ValueError(msg)

    generation = payload["generation"]
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
        msg = (
            f"Manifest 'generation' alanı 0 veya daha büyük bir tamsayı olmalıdır; "
            f"gelen: {generation!r} (dosya: {path})"
        )
        raise ValueError(msg)

    files_payload = payload["files"]
    if not isinstance(files_payload, dict):
        msg = f"Manifest 'files' alanı bir nesne (dict) olmalıdır: {path}"
        raise TypeError(msg)
    for key in REQUIRED_FILE_KEYS:
        if key not in files_payload:
            msg = f"Manifest 'files.{key}' alt alanı eksik (dosya: {path})"
            raise ValueError(msg)
        value = files_payload[key]
        if not isinstance(value, str):
            msg = (
                f"Manifest 'files.{key}' alanı metin (str) olmalıdır; "
                f"gelen: {value!r} (dosya: {path})"
            )
            raise TypeError(msg)
        if key != "champion_flight" and not value:
            msg = (
                f"Manifest 'files.{key}' alanı boş olamaz (şema minLength: 1): {path}"
            )
            raise ValueError(msg)

    sha256_value = payload["sha256"]
    if not isinstance(sha256_value, str) or not _SHA256_PATTERN.fullmatch(sha256_value):
        msg = (
            f"Manifest 'sha256' alanı 64 haneli küçük harfli onaltılık özet olmalıdır; "
            f"gelen: {sha256_value!r} (dosya: {path})"
        )
        raise ValueError(msg)

    created_utc = payload["created_utc"]
    if not isinstance(created_utc, str) or not created_utc:
        msg = (
            f"Manifest 'created_utc' alanı dolu bir metin olmalıdır; "
            f"gelen: {created_utc!r} (dosya: {path})"
        )
        raise ValueError(msg)
    try:
        datetime.fromisoformat(created_utc)
    except ValueError as exc:
        msg = (
            f"Manifest 'created_utc' alanı RFC 3339 tarih-zaman biçiminde olmalıdır; "
            f"gelen: {created_utc!r} ({exc}) (dosya: {path})"
        )
        raise ValueError(msg) from exc

    return cast(ManifestDict, payload)


def resolve_manifest_paths(manifest: ManifestDict, gen_dir: Path) -> dict[str, Path]:
    """Manifestteki dolu ``files.*`` yollarını disk yollarına çözer.

    Yol kuralı (``snapshots/README.md``): ``files.*`` değerleri snapshot
    **köküne** göre relatiftir (``gen_000/metrics.json`` gibi) ve posix
    ayracı kullanır; kök, ``gen_dir``'in üst dizinidir. Boş rel yol
    (yalnızca ``champion_flight`` için mümkündür) sözlüğe alınmaz — o anahtar
    bu pakette içerik dosyası anlamına gelmez (README tüketim notu 4).

    Args:
        manifest: ``load_manifest`` çıktısı manifest sözlüğü.
        gen_dir: Nesil paket dizini; üst dizini kök kabul edilir.

    Returns:
        Anahtar (``aircraft_mesh`` ... ``metrics``) → çözülmüş disk yolu;
        yalnızca dolu yollar için giriş içerir.

    Raises:
        ValueError: Rel yol mutlaksa, sürücü harfi içeriyorsa veya ``..``
            ile kökten kaçmaya çalışıyorsa.
    """
    resolved: dict[str, Path] = {}
    for key in REQUIRED_FILE_KEYS:
        rel = manifest["files"][key]
        if rel:
            resolved[key] = _safe_resolve(rel, gen_dir)
    return resolved


def verify_hashes(gen_dir: Path) -> VerifyReport:
    """Manifestin gösterdiği her dosya için SHA-256 bütünlüğünü yeniden hesaplar.

    Kural, yazıcıyla birebir aynıdır (``snapshots.writer.combined_sha256``):
    listedeki içerik dosyaları adlarına göre alfabetik sırayla tek bir
    ``hashlib.sha256()`` özetine beslenir ve sonuç manifestteki ``sha256``
    alanıyla karşılaştırılır. Manifestte dosya bazlı özet bulunmadığı (DONMUŞ
    sözleşme) için özet uyuşmazlığı dosyalara izole edilemez; ayrıntılar için
    ``VerifyReport`` docstring'ine bakınız. Manifestte listelenmeyen dosyalar
    kapsam dışıdır (yazıcı da geçici dosyaları özete katmaz — aynı kural).

    Args:
        gen_dir: Nesil paket dizini (``gen_NNN``).

    Returns:
        ``VerifyReport`` — ok/broken/missing listeleri, toplam boyut ve
        dosya bazlı teşhis özetleriyle birlikte.

    Raises:
        FileNotFoundError: Manifest dosyası yoksa.
        TypeError: Manifest JSON kökü nesne değilse.
        ValueError: Manifest sözleşmeye aykırıysa (``load_manifest`` ile aynı).
    """
    manifest = load_manifest(gen_dir)
    paths = resolve_manifest_paths(manifest, gen_dir)

    present: list[Path] = []
    present_rels: list[str] = []
    missing: list[str] = []
    sizes: dict[str, int] = {}
    digests: dict[str, str] = {}
    total_bytes = 0

    for key in REQUIRED_FILE_KEYS:
        rel = manifest["files"][key]
        if not rel:
            continue  # kayıt yok (README tüketim notu 4): doğrulanacak dosya yok.
        path = paths[key]
        if not path.is_file():
            missing.append(rel)
            continue
        data = path.read_bytes()  # bayt-birebir özet için dosyanın tamamı okunur.
        digests[rel] = hashlib.sha256(data).hexdigest()
        sizes[rel] = len(data)
        total_bytes += len(data)
        present.append(path)
        present_rels.append(rel)

    recomputed = combined_sha256(present) if not missing else None
    combined_matches = recomputed is not None and recomputed == manifest["sha256"]
    ok = tuple(present_rels) if combined_matches else ()
    broken = () if combined_matches else tuple(present_rels)

    return VerifyReport(
        gen_dir=gen_dir,
        generation=manifest["generation"],
        manifest_sha256=manifest["sha256"],
        recomputed_sha256=recomputed,
        ok=ok,
        broken=broken,
        missing=tuple(missing),
        total_bytes=total_bytes,
        file_sizes=sizes,
        file_digests=digests,
    )


def diff_generation(a_dir: Path, b_dir: Path) -> DiffReport:
    """İki nesil paketini manifest + içerik + metrics düzeyinde karşılaştırır.

    A1'in nesil raporu ve A9'un zaman çizelgesi (slider) için temel veridir:
    hangi dosyaların içeriği değişti, hangileri büyüdü/küçüldü (bayt farkı)
    ve ``metrics.json`` alanlarında hangi farklar var (sayısal alanlarda
    delta). İçerik karşılaştırması dosya bazlı SHA-256 ile yapılır; dosya
    boyutu farkı ise ayrı raporlanır (içerik değişmeden boyut değişemez,
    ama içerik değişip boyut aynı kalabilir).

    Args:
        a_dir: Eski (başlangıç) nesil paket dizini.
        b_dir: Yeni (hedef) nesil paket dizini.

    Returns:
        ``DiffReport``.

    Raises:
        FileNotFoundError / TypeError / ValueError: İki taraftan birinin
            manifesti yoksa veya sözleşmeye aykırıysa (``load_manifest`` ile aynı).
    """
    a_manifest = load_manifest(a_dir)
    b_manifest = load_manifest(b_dir)
    a_facts = _collect_facts(a_dir, a_manifest)
    b_facts = _collect_facts(b_dir, b_manifest)

    file_diffs: list[FileDiff] = []
    changed: list[str] = []
    grew: list[str] = []
    shrank: list[str] = []
    unchanged: list[str] = []
    for key in REQUIRED_FILE_KEYS:
        a_fact, b_fact = a_facts[key], b_facts[key]
        content_changed = (
            a_fact.digest is not None
            and b_fact.digest is not None
            and a_fact.digest != b_fact.digest
        )
        byte_delta = (
            b_fact.size - a_fact.size
            if a_fact.size is not None and b_fact.size is not None
            else None
        )
        rel_label = a_fact.rel or b_fact.rel
        file_diffs.append(
            FileDiff(
                key=key,
                rel=rel_label,
                a_bytes=a_fact.size,
                b_bytes=b_fact.size,
                a_sha256=a_fact.digest,
                b_sha256=b_fact.digest,
                content_changed=content_changed,
                byte_delta=byte_delta,
            )
        )
        if content_changed:
            changed.append(rel_label)
        elif a_fact.digest is not None and b_fact.digest is not None:
            unchanged.append(rel_label)
        if byte_delta is not None and byte_delta > 0:
            grew.append(rel_label)
        elif byte_delta is not None and byte_delta < 0:
            shrank.append(rel_label)

    metrics_added, metrics_removed, metrics_changed = _diff_metrics(a_facts, b_facts)
    a_total = sum(size for f in a_facts.values() if (size := f.size) is not None)
    b_total = sum(size for f in b_facts.values() if (size := f.size) is not None)

    return DiffReport(
        a_dir=a_dir,
        b_dir=b_dir,
        a_generation=a_manifest["generation"],
        b_generation=b_manifest["generation"],
        a_package_sha256=a_manifest["sha256"],
        b_package_sha256=b_manifest["sha256"],
        same_package_sha256=a_manifest["sha256"] == b_manifest["sha256"],
        file_diffs=tuple(file_diffs),
        changed=tuple(changed),
        grew=tuple(grew),
        shrank=tuple(shrank),
        unchanged=tuple(unchanged),
        a_total_bytes=a_total,
        b_total_bytes=b_total,
        total_byte_delta=b_total - a_total,
        metrics_added=metrics_added,
        metrics_removed=metrics_removed,
        metrics_changed=metrics_changed,
    )


# ------------------------------------------------------------------ yardımcı


def _safe_resolve(rel: str, gen_dir: Path) -> Path:
    """Kök-göreli manifest yolunu çözer; kökten kaçış denemelerini reddeder.

    Args:
        rel: Manifest ``files.*`` değeri (posix ayracıyla kök-göreli yol).
        gen_dir: Nesil paket dizini; üst dizini snapshot köküdür.

    Returns:
        Çözülmüş disk yolu (``gen_dir.parent / rel``).

    Raises:
        ValueError: Yol mutlaksa, sürücü harfi içeriyorsa veya ``..``
            bölümü varsa (güvenilir okuyucu taahhüdü: manifest yolları
            paket kökünün dışına çıkamaz).
    """
    candidate = Path(rel)
    if candidate.is_absolute() or candidate.drive or ".." in candidate.parts:
        msg = (
            f"Manifest yolu paket kökünden kaçmaya çalışıyor (izin verilmez): {rel!r} "
            f"(paket dizini: {gen_dir})"
        )
        raise ValueError(msg)
    return gen_dir.parent / candidate


def _collect_facts(gen_dir: Path, manifest: ManifestDict) -> dict[str, _FileFact]:
    """Bir paketteki 4 dosyanın disk gerçeğini toplar (yol/boyut/özet).

    Args:
        gen_dir: Nesil paket dizini.
        manifest: Aynı paketin doğrulanmış manifesti.

    Returns:
        Anahtar → ``_FileFact``; dosya yoksa boyut/özet ``None`` kalır,
        rel yolu boşsa (``champion_flight`` kayıt yoksa) hepsi ``None``'dır.
    """
    paths = resolve_manifest_paths(manifest, gen_dir)
    facts: dict[str, _FileFact] = {}
    for key in REQUIRED_FILE_KEYS:
        rel = manifest["files"][key]
        if not rel:
            facts[key] = _FileFact(rel="", path=None, size=None, digest=None)
            continue
        path = paths[key]
        if not path.is_file():
            facts[key] = _FileFact(rel=rel, path=path, size=None, digest=None)
            continue
        data = path.read_bytes()
        facts[key] = _FileFact(
            rel=rel,
            path=path,
            size=len(data),
            digest=hashlib.sha256(data).hexdigest(),
        )
    return facts


def _diff_metrics(
    a_facts: dict[str, _FileFact],
    b_facts: dict[str, _FileFact],
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[FieldDelta, ...]]:
    """İki tarafın ``metrics.json`` içeriğini düzleştirip karşılaştırır.

    Args:
        a_facts: A tarafının dosya gerçekleri.
        b_facts: B tarafının dosya gerçekleri.

    Returns:
        ``(yalnız_b_alanları, yalnız_a_alanları, ortak_değişen_farkları)``;
        bir tarafın metrics dosyası okunamıyorsa üçü de boş tuple döner.
    """
    a_metrics = _load_metrics(a_facts)
    b_metrics = _load_metrics(b_facts)
    if a_metrics is None or b_metrics is None:
        return (), (), ()
    a_flat = _flatten_metrics(a_metrics)
    b_flat = _flatten_metrics(b_metrics)

    added = tuple(sorted(set(b_flat) - set(a_flat)))
    removed = tuple(sorted(set(a_flat) - set(b_flat)))
    deltas: list[FieldDelta] = []
    for field_name in sorted(set(a_flat) & set(b_flat)):
        old, new = a_flat[field_name], b_flat[field_name]
        if old == new:
            continue
        delta: float | None = None
        if (
            isinstance(old, (int, float))
            and isinstance(new, (int, float))
            and not isinstance(old, bool)
            and not isinstance(new, bool)
        ):
            delta = round(float(new) - float(old), _METRIC_DELTA_DIGITS)
        deltas.append(FieldDelta(field=field_name, old=old, new=new, delta=delta))
    return added, removed, tuple(deltas)


def _load_metrics(facts: dict[str, _FileFact]) -> dict[str, Any] | None:
    """Facts içinden ``metrics.json`` içeriğini okur; okunamıyorsa ``None`` döner."""
    fact = facts["metrics"]
    if fact.path is None or not fact.path.is_file():
        return None
    payload: Any = json.loads(fact.path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else None


def _flatten_metrics(payload: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """İç içe metrics sözlüğünü nokta yollu düz bir sözlüğe indirger.

    Liste türü değerler yaprak sayılır (elemanları ayrıştırılmaz).

    Args:
        payload: ``metrics.json`` içeriği.
        prefix: Özyineleme sırasında eklenen üst alan öneki (boş bırakılır).

    Returns:
        ``"plateau.improvement_pct"`` gibi alan yolu → değer sözlüğü.
    """
    flat: dict[str, Any] = {}
    for key, value in payload.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten_metrics(value, path))
        else:
            flat[path] = value
    return flat


# ---------------------------------------------------------------------- CLI


def _print_verify(report: VerifyReport) -> None:
    """``verify`` komutunun Türkçe çıktısını basar.

    Args:
        report: ``verify_hashes`` raporu.
    """
    print("== A8 Snapshot Doğrulama (snapshots.reader, plan.md §8) ==")
    print(f"Paket           : {report.gen_dir} (nesil {report.generation})")
    print(f"Manifest sha256 : {report.manifest_sha256}")
    recomputed = report.recomputed_sha256 or "(hesaplanamadı — eksik dosya var)"
    print(f"Yeniden hesap   : {recomputed}")
    print("-- Dosyalar")
    for rel, digest in report.file_digests.items():
        tag = "OK" if rel in report.ok else "ŞÜPHELİ"
        size = report.file_sizes.get(rel, 0)
        print(f"  {rel:<44}{size:>9} bayt  {tag}  {digest[:16]}…")
    if report.missing:
        print(f"Eksik dosyalar  : {', '.join(report.missing)}")
    file_count = len(report.ok) + len(report.broken) + len(report.missing)
    if report.valid:
        print(
            f"Sonuç           : DOĞRULANDI "
            f"({file_count}/{file_count} dosya, toplam {report.total_bytes} bayt)"
        )
    else:
        reasons: list[str] = []
        if report.missing:
            reasons.append(f"{len(report.missing)} dosya eksik")
        if report.broken:
            reasons.append("birleşik sha256 eşleşmiyor (şüpheli dosyalar yukarıda)")
        print(f"Sonuç           : HATA — {'; '.join(reasons)} (çıkış kodu 2)")


def _file_diff_note(item: FileDiff) -> str:
    """``FileDiff`` satırı için kısa Türkçe durum notu üretir.

    Args:
        item: Dosya bazlı fark kaydı.

    Returns:
        Tek satırlık Türkçe özet (ör. ``içerik değişti, büyüdü (+8 bayt)``).
    """
    if item.a_bytes is None and item.b_bytes is None:
        return "her iki tarafta da içerik dosyası yok"
    if item.a_bytes is None:
        return "yalnız B'de var"
    if item.b_bytes is None:
        return "yalnız A'da var"
    if not item.content_changed and item.byte_delta == 0:
        return "aynı"
    tags: list[str] = []
    tags.append("içerik değişti" if item.content_changed else "içerik aynı")
    if item.byte_delta is not None and item.byte_delta > 0:
        tags.append(f"büyüdü ({item.byte_delta:+d} bayt)")
    elif item.byte_delta is not None and item.byte_delta < 0:
        tags.append(f"küçüldü ({item.byte_delta:+d} bayt)")
    return ", ".join(tags)


def _print_diff(report: DiffReport) -> None:
    """``diff`` komutunun Türkçe çıktısını basar.

    Args:
        report: ``diff_generation`` raporu.
    """
    print("== A8 Snapshot Fark (snapshots.reader.diff_generation) ==")
    print(f"A : {report.a_dir} (nesil {report.a_generation}, sha256={report.a_package_sha256})")
    print(f"B : {report.b_dir} (nesil {report.b_generation}, sha256={report.b_package_sha256})")
    same = "EVET" if report.same_package_sha256 else "HAYIR (nesillere göre beklenir)"
    print(f"Paket özeti aynı mı: {same}")
    print(
        f"Toplam boyut    : {report.a_total_bytes} -> {report.b_total_bytes} bayt "
        f"(fark {report.total_byte_delta:+d})"
    )
    print("-- Dosyalar (A -> B)")
    for item in report.file_diffs:
        label = item.rel if item.rel else "(yok)"
        print(f"  {item.key:<17}{label:<42}{_file_diff_note(item)}")
    print("-- Metrics alan farkları (A -> B; yalnız değişenler)")
    if not (report.metrics_changed or report.metrics_added or report.metrics_removed):
        print("  (fark yok)")
    for item in report.metrics_changed:
        if item.delta is None:
            print(f"  {item.field:<30}{item.old!r} -> {item.new!r}")
        else:
            print(
                f"  {item.field:<30}{item.old!r} -> {item.new!r}  (fark {item.delta:+g})"
            )
    for name in report.metrics_added:
        print(f"  {name:<30}(yalnız B'de)")
    for name in report.metrics_removed:
        print(f"  {name:<30}(yalnız A'da)")


def main(argv: list[str] | None = None) -> int:
    """Komut satırı arayüzü: ``verify <gen_dir>`` ve ``diff <a> <b>``.

    Örnekler::

        python -m snapshots.reader verify artifacts/preview_a8/gen_001
        python -m snapshots.reader diff artifacts/preview_a8/gen_000 artifacts/preview_a8/gen_001

    Args:
        argv: Komut satırı argümanları; ``None`` ise ``sys.argv`` kullanılır.

    Returns:
        Süreç çıkış kodu: ``verify`` için 0 (doğrulandı) ya da 2 (bozuk/eksik
        paket veya okuma hatası); ``diff`` için 0 (karşılaştırma yapıldı) ya
        da 2 (okuma hatası).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="python -m snapshots.reader",
        description="A8 snapshot okuyucu/doğrulayıcı (plan.md §8, §14.1).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    verify_parser = subparsers.add_parser(
        "verify",
        help="Nesil paketini manifest üzerinden doğrular (bozuksa çıkış kodu 2).",
    )
    verify_parser.add_argument(
        "gen_dir",
        type=Path,
        help="Nesil paket dizini (ör. evolution_snapshots/gen_000).",
    )
    diff_parser = subparsers.add_parser(
        "diff",
        help="İki nesil paketini karşılaştırır (dosya + metrics farkları).",
    )
    diff_parser.add_argument(
        "a_dir",
        type=Path,
        help="Eski nesil paket dizini (ör. evolution_snapshots/gen_000).",
    )
    diff_parser.add_argument(
        "b_dir",
        type=Path,
        help="Yeni nesil paket dizini (ör. evolution_snapshots/gen_001).",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "verify":
            report = verify_hashes(args.gen_dir)
            _print_verify(report)
            return 0 if report.valid else 2
        _print_diff(diff_generation(args.a_dir, args.b_dir))
    except (OSError, TypeError, ValueError) as exc:
        print(f"HATA: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
