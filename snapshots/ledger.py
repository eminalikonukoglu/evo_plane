"""A8 — Nesil Defteri (generation ledger; plan.md §8, §2 karar 17, §14.1).

``snapshots.writer``'ın yazdığı ve ``snapshots.reader``'ın doğruladığı
``gen_NNN`` paketlerinin **tek kaynak tablosu**: run kökü altındaki tüm
paketler keşfedilir, her biri için manifest + SHA-256 bütünlüğü +
``metrics.json`` alanları okunarak bir ``GenerationRow`` satırı üretilir.
Plateau teyidi, A1 nesil raporu ve README özetleri bu tabloyu kullanır;
paket başına dosya okuma/yorumlama yükü tek yerde toplanır ve
``snapshots.reader``'ın doğrulama katmanı yeniden yazılmaz, çağrılır.

Dört ana parça:

* ``build_ledger``   — ``run_root`` altındaki ``gen_NNN`` paketlerini
  keşfeder, her biri için ``snapshots.reader.verify_hashes`` +
  ``load_manifest`` + ``metrics.json`` alanlarından satır üretir. Bozuk
  paket ATLANMAZ: ``valid=False`` satır olarak işaretlenir.
* ``plateau_check``  — plan.md §2 karar 17 kuralını defter üzerinde
  oynatır: son ``window`` GEÇERLİ nesildeki tam başarı oranı net
  iyileşmesi eşik yüzde puanının altında/eşitse plateau; yeterli geçerli
  satır yoksa ``status="insufficient"`` (karar verilmez, varsayım yok).
* ``ledger_table``   — Türkçe hizalı tablo metni (A1 raporuna ve
  ``snapshots/README.md``'ye olduğu gibi kopyalanacak biçim).
* CLI: ``python -m snapshots.ledger <run_root>`` — tablo + plateau kararı.

Plateau kuralının iki uygulayıcısı vardır ve bilinçli olarak ayrıdır:
``metrics.engine.detect_plateau`` (A7) koşum anında iki bitişik pencerenin
EN İYİ oranlarını kıyaslar ve en az ``2 * window`` kayıt ister;
``plateau_check`` (bu modül) paket arşivi ÜZERİNDE pencerenin net
iyileşmesini (en yeni − pencerenin en eski nesli) ölçer ve yetersiz veriyi
``insufficient`` olarak ayrı raporlar. Pencere (3) ve eşik (%0.05 pp)
değerleri A7'den ``PLATEAU_WINDOW`` / ``PLATEAU_THRESHOLD_PCT`` sabitleriyle
alınır: eşik tek yerde yaşar, iki uygulayıcı asla ayrışamaz. Eşitlik
durumunda (tam %0.05 pp) da plateau ilan edilir — A7 semantiğiyle birebir.

Sahiplik: A8 (plan.md §14.2) — yazma hakkı yalnızca ``snapshots/`` klasöründe.
Yalnızca standart kütüphane kullanılır (Python 3.11+).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from metrics.engine import PLATEAU_THRESHOLD_PCT, PLATEAU_WINDOW
from snapshots.reader import (
    ManifestDict,
    VerifyReport,
    load_manifest,
    resolve_manifest_paths,
    verify_hashes,
)

__all__ = [
    "GenerationRow",
    "PlateauVerdict",
    "build_ledger",
    "ledger_table",
    "plateau_check",
]

# Yazıcının dizin adı biçimiyle aynı desen (``snapshots.writer._GEN_DIR_PATTERN``
# özeldir; burada birebir kopya tutulur — reader'daki donmuş şema sabiti
# geleneğiyle aynı gerekçe: tüketici modül kendi kopyasıyla bağımsız çalışır).
_GEN_DIR_PATTERN = re.compile(r"^gen_(\d{3,})$")

_SHA_SHORT_LEN = 12
#: ``GenerationRow.sha_short``: manifest ``sha256`` ilk 12 onaltılık hanesi.

_RCA_MAX_CHARS = 24
#: Tabloda kök neden etiketi kesme sınırı (aşımada ``…`` ile kısaltılır).

_STATUS_PLATEAU = "plateau"
#: Karar durumu: pencere iyileşmesi eşik altında/eşitte → evrim durur.

_STATUS_EVOLVING = "evolving"
#: Karar durumu: pencere iyileşmesi eşiğin üzerinde → evrim sürer.

_STATUS_INSUFFICIENT = "insufficient"
#: Karar durumu: pencereyi dolduracak kadar geçerli satır yok → karar verilmez.


@dataclass(frozen=True, slots=True)
class GenerationRow:
    """Defterin tek satırı: bir nesil paketinin özeti (``build_ledger`` çıktısı).

    Attributes:
        generation: Manifestin nesil numarası; manifest okunamadıysa dizin
            adından (``gen_NNN``) türetilen sayı.
        run_dir: Paket dizini (``.../gen_NNN``).
        sha_short: Manifest ``sha256`` ilk 12 onaltılık hanesi; manifest
            okunamadıysa boş string.
        success_rate: ``metrics.json`` → ``full_success_rate`` (0.0–1.0 arası
            oran); okunamadıysa ``None``.
        crash_rate: ``metrics.json`` → ``crash_rate``; okunamadıysa ``None``.
        max_g_p99: ``metrics.json`` → ``max_g_p99`` (G); okunamadıysa ``None``.
        rca_top: En sık kök neden etiketi (``metrics.json`` → ``rca``);
            fiziksel etiketler kontrol etiketlerinden önce alınır, frekans
            eşitliğinde alfabetik seçim yapılır (bkz. ``_top_root_cause``).
            Etiket yoksa boş string.
        file_count: Manifestin listelediği içerik dosyası sayısı
            (ok + şüpheli + eksik); manifest okunamadıysa 0.
        total_bytes: Doğrulanabilen dosyaların toplam bayt sayısı
            (``VerifyReport.total_bytes``); manifest okunamadıysa 0.
        created_utc: Manifestin RFC 3339 yazım zaman damgası; okunamadıysa "".
        valid: Paket sağlam mı: ``VerifyReport.valid`` (eksik yok + birleşik
            özet eşleşti) VE ``metrics.json`` okunup ``full_success_rate``
            veriyor. Bozuk paketin satırı atlanmaz; bu bayrak ``False`` olur
            ve ``note`` Türkçe gerekçeyi taşır.
        note: ``valid=False`` durumunda (ve manifest/dizin adı uyuşmazlığında)
            Türkçe gerekçe; sorun yoksa boş string.
    """

    generation: int
    run_dir: Path
    sha_short: str
    success_rate: float | None
    crash_rate: float | None
    max_g_p99: float | None
    rca_top: str
    file_count: int
    total_bytes: int
    created_utc: str
    valid: bool = True
    note: str = ""


@dataclass(frozen=True, slots=True)
class PlateauVerdict:
    """``plateau_check`` kararı (plan.md §2 karar 17'nin defter yansıması).

    Attributes:
        status: ``"plateau"`` (dur), ``"evolving"`` (evrim sürüyor) ya da
            ``"insufficient"`` (yeterli geçerli satır yok; karar verilmedi).
        detected: Plateau bayrağı; ``insufficient`` durumunda ``None``. A7
            ``detect_plateau`` semantiğiyle birebirdir: iyileşme eşiğe EŞİT
            de olsa plateau ilan edilir (``<=``).
        improvement_pct: Pencere içi net iyileşme, yüzde puanı cinsinden;
            gerileme (negatif fark) raporda 0.0'a kırpılır. ``insufficient``
            durumunda ``None``.
        window_generations: Kullanılan pencere uzunluğu (A7 ``PLATEAU_WINDOW``).
        threshold_pct: İyileşme eşiği, yüzde puanı (A7 ``PLATEAU_THRESHOLD_PCT``).
        evaluated: Karara giren nesil numaraları (eskiden yeniye);
            ``insufficient`` durumunda boş tuple.
        note: Türkçe insan-okur özet (CLI ve raporlarda aynen kullanılır).
    """

    status: str
    detected: bool | None
    improvement_pct: float | None
    window_generations: int
    threshold_pct: float
    evaluated: tuple[int, ...]
    note: str


def build_ledger(run_root: Path) -> list[GenerationRow]:
    """Run kökü altındaki tüm ``gen_NNN`` paketlerinden defter satırları üretir.

    Keşif dizin adıyla yapılır (``gen_<en az 3 hane>`` deseni; yazıcı biçimi).
    Manifesti olmayan / sözleşmeye aykırı / bütünlüğü bozuk / metrics'i
    okunamayan paketler ATLANMAZ: ``valid=False`` + Türkçe ``note`` ile satır
    olur (defter, arşivin dürüst aynasıdır; sessiz eleme yapılmaz).
    ``gen_NNN`` olmayan girişler (plan.json, champion CSV'leri vb.) kapsam
    dışıdır; kök dizin yoksa boş liste döner.

    Args:
        run_root: ``gen_NNN`` paketlerinin üst dizini (ör.
            ``artifacts/gen0_run`` ya da ``evolution_snapshots``).

    Returns:
        Nesil numarasına göre artan sıralı ``GenerationRow`` listesi.
    """
    root = Path(run_root)
    if not root.is_dir():
        return []
    found: list[tuple[int, Path]] = []
    for entry in root.iterdir():
        match = _GEN_DIR_PATTERN.fullmatch(entry.name)
        if entry.is_dir() and match:
            found.append((int(match.group(1)), entry))
    return [_build_row(gen_dir, number) for number, gen_dir in sorted(found)]


def plateau_check(
    rows: list[GenerationRow],
    *,
    window: int = PLATEAU_WINDOW,
    threshold_pct: float = PLATEAU_THRESHOLD_PCT,
) -> PlateauVerdict:
    """Defter satırları üzerinde plateau kararı üretir (plan.md §2 karar 17).

    Kural (birebir): son ``window`` GEÇERLİ nesilde tam başarı oranı net
    iyileşmesi (pencerenin en yeni − en eski oranı; yüzde puanı) eşiğden
    küçük ya da EŞİTSE plateau ilan edilir. Negatif fark (gerileme) de
    "iyileşme yok" sayılır ve plateau verir — A7 ``detect_plateau`` ile aynı
    tavrın defter yansımasıdır. Geçerli satır sayısı pencereyi doldurmuyorsa
    karar VERİLEMEZ: ``status="insufficient"`` döner; ``detected=False``
    (evrim sürüyor) varsayımı YAPILMAZ.

    Bozuk satırlar (``valid=False``) ve ``success_rate``'i ölçülemeyen
    satırlar pencereye giremez: karar yalnızca doğrulanmış veriyle verilir.

    Args:
        rows: ``build_ledger`` çıktısı (nesil sırasıyla: eskiden yeniye).
        window: Pencere uzunluğu (varsayılan: A7 ``PLATEAU_WINDOW`` = 3).
        threshold_pct: Eşik, yüzde puanı (varsayılan: A7
            ``PLATEAU_THRESHOLD_PCT`` = 0.05).

    Returns:
        ``PlateauVerdict``.

    Raises:
        ValueError: ``window < 1`` ya da ``threshold_pct < 0`` (A7 ile aynı
            sınır denetimi).
    """
    if window < 1:
        msg = f"window en az 1 olmalı: {window}"
        raise ValueError(msg)
    if threshold_pct < 0.0:
        msg = f"threshold_pct negatif olamaz: {threshold_pct}"
        raise ValueError(msg)

    usable = [row for row in rows if row.valid and row.success_rate is not None]
    if len(usable) < window:
        found_gens = ", ".join(f"gen_{row.generation:03d}" for row in usable) or "yok"
        return PlateauVerdict(
            status=_STATUS_INSUFFICIENT,
            detected=None,
            improvement_pct=None,
            window_generations=window,
            threshold_pct=threshold_pct,
            evaluated=(),
            note=(
                f"plateau kararı için en az {window} geçerli nesil gerekli; "
                f"defterde {len(usable)} ölçülebilir geçerli satır var ({found_gens})"
            ),
        )

    window_rows = usable[-window:]
    first_rate = window_rows[0].success_rate
    last_rate = window_rows[-1].success_rate
    if first_rate is None or last_rate is None:  # pragma: no cover — yukarıda elendi
        msg = "pencere satırlarında success_rate beklenmedik biçimde None"
        raise ValueError(msg)
    improvement_pp = (last_rate - first_rate) * 100.0
    detected = improvement_pp <= threshold_pct
    gens = tuple(row.generation for row in window_rows)
    span = f"gen_{gens[0]:03d} → gen_{gens[-1]:03d}"
    if detected:
        status = _STATUS_PLATEAU
        note = (
            f"son {window} geçerli nesilde ({span}) net iyileşme "
            f"{max(improvement_pp, 0.0):.4f} pp, eşik {threshold_pct} pp'nin "
            "altında/eşitte → evrim durur (plan.md §2 karar 17)"
        )
    else:
        status = _STATUS_EVOLVING
        note = (
            f"son {window} geçerli nesilde ({span}) net iyileşme "
            f"{improvement_pp:.4f} pp, eşik {threshold_pct} pp'nin üzerinde "
            "→ evrim sürüyor"
        )
    return PlateauVerdict(
        status=status,
        detected=detected,
        improvement_pct=round(max(improvement_pp, 0.0), 6),
        window_generations=window,
        threshold_pct=threshold_pct,
        evaluated=gens,
        note=note,
    )


def ledger_table(rows: list[GenerationRow]) -> str:
    """Defter satırlarını Türkçe hizalı bir metin tablosuna döker.

    Çıktı; A1 nesil raporuna ve ``snapshots/README.md``'ye olduğu gibi
    kopyalanabilecek biçimdedir: başlık + ayraç + satırlar, sütun
    genişlikleri içeriğe göre otomatik, sayısal sütunlar sağa hizalı.
    Eksik değerler ``—``, bozuk satırlar ``BOZUK`` etiketiyle gösterilir
    (satır yine de tabloda YER ALIR — defter atlamaz). Boş defterde tek
    satırlık Türkçe açıklama döner.

    Args:
        rows: ``build_ledger`` çıktısı.

    Returns:
        Çok satırlı tablo metni (son satırda sondaki ``\n`` yoktur).
    """
    if not rows:
        return "(defter boş: run_root altında gen_NNN paketi bulunamadı)"
    cells = [_row_cells(row) for row in rows]
    widths = [
        max(len(header), *(len(row_cells[index]) for row_cells in cells))
        for index, header in enumerate(_TABLE_HEADERS)
    ]
    header_line = "  ".join(
        _pad(header, width, align)
        for header, width, align in zip(_TABLE_HEADERS, widths, _TABLE_ALIGN)
    )
    separator = "  ".join("-" * width for width in widths)
    body = [
        "  ".join(
            _pad(cell, width, align)
            for cell, width, align in zip(row_cells, widths, _TABLE_ALIGN)
        )
        for row_cells in cells
    ]
    return "\n".join([header_line, separator, *body])


# ------------------------------------------------------------------ yardımcı


def _build_row(gen_dir: Path, dir_generation: int) -> GenerationRow:
    """Tek bir ``gen_NNN`` paketi için defter satırı üretir.

    Okuma yalnızca ``snapshots.reader`` API'leri üzerinden yapılır
    (``verify_hashes`` → bütünlük, ``load_manifest`` → sözleşme alanları,
    ``resolve_manifest_paths`` → ``metrics.json`` yolu); burada yeniden
    yazım YOKTUR. Reader'ın fırlattığı her hata bozuk satıra dönüşür.

    Args:
        gen_dir: Paket dizini.
        dir_generation: Dizin adından türetilen nesil numarası.

    Returns:
        ``GenerationRow`` — paket bozuksa bile (``valid=False`` + ``note``).
    """
    try:
        report = verify_hashes(gen_dir)
        manifest = load_manifest(gen_dir)
    except (OSError, TypeError, ValueError) as exc:
        return GenerationRow(
            generation=dir_generation,
            run_dir=gen_dir,
            sha_short="",
            success_rate=None,
            crash_rate=None,
            max_g_p99=None,
            rca_top="",
            file_count=0,
            total_bytes=0,
            created_utc="",
            valid=False,
            note=f"manifest okunamadı/doğrulanamadı: {exc}",
        )

    notes: list[str] = []
    if not report.valid:
        notes.append(_integrity_note(report))
    if report.generation != dir_generation:
        notes.append(
            f"manifest generation ({report.generation}) dizin adıyla "
            f"({dir_generation}) uyuşmuyor"
        )
    success, crash, max_g, rca_top, metrics_note = _metrics_fields(gen_dir, manifest)
    if metrics_note:
        notes.append(metrics_note)
    elif success is None:
        notes.append("metrics.json'da sayısal 'full_success_rate' alanı yok")
    return GenerationRow(
        generation=report.generation,
        run_dir=gen_dir,
        sha_short=report.manifest_sha256[:_SHA_SHORT_LEN],
        success_rate=success,
        crash_rate=crash,
        max_g_p99=max_g,
        rca_top=rca_top,
        file_count=len(report.ok) + len(report.broken) + len(report.missing),
        total_bytes=report.total_bytes,
        created_utc=str(manifest["created_utc"]),
        valid=report.valid and metrics_note == "" and success is not None,
        note="; ".join(notes),
    )


def _metrics_fields(
    gen_dir: Path,
    manifest: ManifestDict,
) -> tuple[float | None, float | None, float | None, str, str]:
    """Manifestin gösterdiği ``metrics.json``'dan defter alanlarını çeker.

    Args:
        gen_dir: Paket dizini (yol çözümü için kök referansı).
        manifest: Doğrulanmış manifest sözlüğü.

    Returns:
        ``(success_rate, crash_rate, max_g_p99, rca_top, not)``; okuma
        başarısızsa ilk üçü ``None``, ``rca_top`` boş ve ``not`` Türkçe
        gerekçe olur. Başarılı okumada ``not`` boş string'dir.
    """
    try:
        path = resolve_manifest_paths(manifest, gen_dir).get("metrics")
        if path is None:
            return None, None, None, "", "manifest 'files.metrics' yolu boş"
        payload: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return None, None, None, "", "metrics.json JSON kökü bir nesne (dict) değil"
    except (OSError, TypeError, ValueError) as exc:
        return None, None, None, "", f"metrics.json okunamadı: {exc}"
    return (
        _as_number(payload.get("full_success_rate")),
        _as_number(payload.get("crash_rate")),
        _as_number(payload.get("max_g_p99")),
        _top_root_cause(payload.get("rca")),
        "",
    )


def _integrity_note(report: VerifyReport) -> str:
    """``VerifyReport.valid=False`` durumunun Türkçe gerekçesini kurar.

    Args:
        report: ``verify_hashes`` çıktısı.

    Returns:
        Noktalı virgülle birleştirilmiş tek satırlık gerekçe.
    """
    parts: list[str] = []
    if report.missing:
        parts.append(f"eksik dosya(lar): {', '.join(report.missing)}")
    if report.broken:
        parts.append(
            "birleşik sha256 eşleşmiyor (şüpheli: " + ", ".join(report.broken) + ")"
        )
    return "; ".join(parts) or "bütünlük doğrulanamadı"


def _top_root_cause(rca: Any) -> str:
    """``metrics.json`` → ``rca`` alanından en sık kök neden etiketini seçer.

    Sözleşme (metrics.schema.json v1.0.0) etiketleri TEKİL küme olarak
    taşır; tek kayıttan gerçek frekans okunamaz. Seçim kuralı: önce
    fiziksel etiketler (fiziksel sınırlar kontrol ayarlarından temeldir —
    plan.md §4 Adım 6: fiziksel kök neden gövdeye, kontrol kök neden
    otopilota gider), frekans eşitliğinde alfabetik ilk etiket. Hiç etiket
    yoksa boş string döner.

    Args:
        rca: ``metrics.json`` içindeki ``rca`` değeri (dict beklenir).

    Returns:
        En sık kök neden etiketi ya da boş string.
    """
    if not isinstance(rca, dict):
        return ""
    for key in ("physical", "control"):
        value = rca.get(key)
        labels = [str(item) for item in value if str(item)] if isinstance(value, list) else []
        counts = Counter(labels)
        if counts:
            best = max(counts.values())
            return min(label for label, count in counts.items() if count == best)
    return ""


def _as_number(value: Any) -> float | None:
    """Değeri ``float``'a çevirir; bool/None/sayı dışı değerlerde ``None`` döner.

    Args:
        value: ``metrics.json`` alan değeri.

    Returns:
        Sayısal değerin ``float`` karşılığı ya da ``None``.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


# -------------------------------------------------------------------- tablo


_TABLE_HEADERS: tuple[str, ...] = (
    "Nesil",
    "Paket SHA (12)",
    "Tam başarı",
    "Kaza",
    "MaxG p99",
    "Kök neden (en sık)",
    "Dosya",
    "Bayt",
    "Zaman (UTC)",
    "Durum",
)
#: Tablo başlıkları (``ledger_table`` çıktısının ilk satırı).

_TABLE_ALIGN: tuple[str, ...] = ("r", "l", "r", "r", "r", "l", "r", "r", "l", "l")
#: Sütun hizaları: ``r`` sağa (sayısal), ``l`` sola (metin).


def _row_cells(row: GenerationRow) -> list[str]:
    """Bir defter satırının tablo hücre metinlerini üretir.

    Args:
        row: Defter satırı.

    Returns:
        ``_TABLE_HEADERS`` ile aynı sırada hücre metinleri; eksik değerler
        ``—`` olarak gösterilir.
    """
    return [
        f"{row.generation:03d}",
        row.sha_short if row.sha_short else "—",
        _fmt_pct(row.success_rate),
        _fmt_pct(row.crash_rate),
        _fmt_fixed(row.max_g_p99, 3),
        _truncate(row.rca_top, _RCA_MAX_CHARS),
        str(row.file_count),
        str(row.total_bytes),
        _fmt_time(row.created_utc),
        "OK" if row.valid else "BOZUK",
    ]


def _pad(text: str, width: int, align: str) -> str:
    """Hücre metnini verilen hizaya göre genişliğe getirir.

    Args:
        text: Hücre metni.
        width: Hedef sütun genişliği.
        align: ``"r"`` (sağa) ya da ``"l"`` (sola).

    Returns:
        Dolgulu hücre metni.
    """
    return text.rjust(width) if align == "r" else text.ljust(width)


def _fmt_pct(rate: float | None) -> str:
    """Oranı yüzde metnine çevirir (``0.3333`` → ``%33.33``); ``None`` → ``—``."""
    return "—" if rate is None else f"%{rate * 100:.2f}"


def _fmt_fixed(value: float | None, digits: int) -> str:
    """Sayıyı sabit basamaklı metne çevirir (``2.771``); ``None`` → ``—``."""
    return "—" if value is None else f"{value:.{digits}f}"


def _truncate(text: str, limit: int) -> str:
    """Metni ``limit`` karaktere ``…`` ile kısaltır; boşsa ``—`` döner."""
    if not text:
        return "—"
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _fmt_time(created_utc: str) -> str:
    """RFC 3339 zaman damgasını ``YYYY-AA-GG SS:DD`` biçimine indirger.

    Args:
        created_utc: Manifest ``created_utc`` değeri (``Z`` sonekli olabilir).

    Returns:
        Dakika hassasiyetli kısa zaman metni; boş girdide ``—``, ayrıştırma
        başarısızlığında ham metnin ilk 16 karakteri.
    """
    if not created_utc:
        return "—"
    try:
        moment = datetime.fromisoformat(created_utc)
    except ValueError:
        return _truncate(created_utc, 16)
    return moment.strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------- CLI


def _print_verdict(verdict: PlateauVerdict) -> None:
    """Plateau karar bölümünün Türkçe çıktısını basar.

    Args:
        verdict: ``plateau_check`` kararı.
    """
    titles: dict[str, str] = {
        _STATUS_PLATEAU: "PLATEAU — EVRİM DURUR (insan onayı: sonuç incelemesi)",
        _STATUS_EVOLVING: "EVRİM SÜRÜYOR",
        _STATUS_INSUFFICIENT: "YETERSİZ VERİ — KARAR VERİLEMEDİ",
    }
    print("== Plateau Kararı (plan.md §2 karar 17: 3 ardışık nesilde <%0.05 iyileşme) ==")
    print(f"Durum   : {titles.get(verdict.status, verdict.status)}")
    print(f"Pencere : {verdict.window_generations} geçerli nesil, eşik {verdict.threshold_pct} pp")
    if verdict.improvement_pct is None:
        print("İyileşme: — (hesaplanamadı)")
    else:
        print(f"İyileşme: {verdict.improvement_pct:.4f} pp")
    if verdict.evaluated:
        print("Nesiller: " + " → ".join(f"gen_{gen:03d}" for gen in verdict.evaluated))
    print(f"Not     : {verdict.note}")


def main(argv: list[str] | None = None) -> int:
    """Komut satırı arayüzü: ``python -m snapshots.ledger <run_root>``.

    Defter tablosunu ve plateau kararını Türkçe olarak basar (A1 raporuna ve
    README'ye kopyalanacak biçim).

    Örnek::

        python -m snapshots.ledger artifacts/gen0_run

    Args:
        argv: Komut satırı argümanları; ``None`` ise ``sys.argv`` kullanılır.

    Returns:
        Süreç çıkış kodu: 0 (defter kuruldu, karar basıldı) ya da 2 (kök
        dizin yok).
    """
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="python -m snapshots.ledger",
        description="A8 Nesil Defteri (plan.md §8): paket tablosu + plateau kararı.",
    )
    parser.add_argument(
        "run_root",
        type=Path,
        help="gen_NNN paketlerinin üst dizini (ör. artifacts/gen0_run).",
    )
    args = parser.parse_args(argv)
    if not args.run_root.is_dir():
        print(f"HATA: dizin bulunamadı: {args.run_root}")
        return 2
    rows = build_ledger(args.run_root)
    print("== A8 Nesil Defteri (snapshots.ledger, plan.md §8) ==")
    print(f"Kök: {args.run_root}")
    print(ledger_table(rows))
    print()
    _print_verdict(plateau_check(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
