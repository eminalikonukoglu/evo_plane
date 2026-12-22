"""Senaryo partisi üretici + CSV köprüsü — A3 (Senaryo Üretici), W6.

Mevcut ``ScenarioGenerator`` (grid + MC) ve ``gen_mission_scenarios`` API'lerinin
ÜZERİNE iki yetenek ekler (mevcut işlevler ve determinizm pinleri değişmez):

1. **Parametrik parti üretimi** — eksenleri serbestçe seçilebilen tam çarpım
   (``mode="factorial"``) ya da ağırlıklı örnekleme (``mode="weighted"``).
   Eksenler: rüzgâr hızı, yön, kütle kesri (0 boş … 1 MTOW, >1 MTOW çarpanı),
   CG ofseti, arıza türü; isteğe bağlı olarak arıza şiddeti ve başlangıç fazı
   (listelenirse tam çarpıma girer; boş bırakılırsa mevcut grid gibi türün
   kritik-faz dağılımından tohumlu çizilir). Varsayılan eksenler mevcut 1500
   köşelik grid ile **birebir aynı senaryoları** üretir (kimlik ön eki ``g``;
   ``scenario_id`` dışındaki tüm alanlar eşittir). Her satır ``probability``
   taşır: eksen ağırlıklarının (varsayılan eşit) çarpımı; otomatik çizilen
   başlangıç fazının dağılım ağırlığı (``FailureDistribution.phase_weights``)
   dahil. Otomatik fazda tür başına tek faz çizildiği için satırlar eşit
   olasılıklı değildir ve satır toplamı 1 değil, tür başına Σ_faz P²
   beklentisindedir; açık ``onset_phases`` listesinde ``w_phase`` çarpıma
   girer ve tam çarpımda toplam 1'dir.
2. **CSV köprüsü** — ``CSV_COLUMNS`` düz başlık düzeni; ``rows_to_csv`` /
   ``csv_bytes`` / ``parse_csv``. İçe aktarmada her satır bağımsız doğrulanır:
   geçerli satırlar ``scenario.schema.json`` (v1.1.0) kayıtlarına dönüşür,
   hatalı satırlar satır numarası + neden listesiyle raporlanır (tüm içe
   aktarma düşmez; boş zorunlu sayısal hücre de satır hatasıdır). Gust/shear/
   margin boş bırakılırsa üreticinin kurallarıyla türetilir. Formül
   enjeksiyonu sertleştirmesi: dışa aktarımda ``label`` / ``notes`` (ve
   ``scenario_id``) hücreleri ``=``, ``+``, ``-``, ``@``, sekme ya da CR ile
   başlıyorsa ya da ``'`` + bu öneklerle başlıyorsa başına tek ``'`` eklenir;
   içe aktarımda bu ön ek simetrik olarak çözülür (``export → import`` birebir
   aynı metni geri verir; ``'=SUM(A1)`` metni bozulmaz). ``label``/``notes``
   hücrelerinde baş/son boşluklar korunur (``strip`` uygulanmaz).

Normalizasyon notu: ``scenarios.models.Failure`` başlangıç fazını 5 değerle
sınırlar (``descent`` yok); şema v1.1.0 ve koşumcu (A4) ``descent``'i kabul
eder. Bu modül kayıtları sözlük olarak kurar ve ``ONSET_PHASE_VALUES`` (6
değer) + şema doğrulaması kullanır — model sınıflarına dokunulmaz.

CLI::

    python -m scenarios.batch --preset full --out senaryolar.csv
    python -m scenarios.batch --speeds 0,20,40 --failures none,engine --out kucuk.csv
    python -m scenarios.batch --check senaryolar.csv
    python -m scenarios.batch --mode weighted --count 200 --seed 7 --out agirlikli.csv
    python -m scenarios.batch --weighted 200 --seed 7 --out agirlikli.csv  # kısayol

Çıkış kodları: ``0`` başarı (``--out`` yoksa "dosya yazılmadı" uyarısı, yine 0),
``1`` ``--check`` hatalı satır buldu, ``2`` kullanım/ayrıştırma/G/Ç hatası
(``Hata: ...``).

Sahiplik: A3 — yalnız ``scenarios/`` klasörüne yazar (plan.md §14.2).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .generator import ScenarioGenerator
from .models import FAILURE_TYPES, ONSET_PHASES, PROFILE_VALUES

#: Şema v1.1.0 ``failure.onset_phase`` enum'u (6 değer; ``descent`` dahil).
ONSET_PHASE_VALUES: tuple[str, ...] = (
    "takeoff",
    "climb",
    "cruise",
    "descent",
    "approach",
    "landing",
)
#: Şema ``profile`` enum'u (``scenarios.models.PROFILE_VALUES`` ile aynı kaynak).

#: CSV başlık düzeni (düz kolonlar; iç içe alanlar sadeleştirilmiştir).
CSV_COLUMNS: tuple[str, ...] = (
    "scenario_id",
    "label",
    "notes",
    "probability",
    "seed",
    "profile",
    "wind_speed_kt",
    "wind_direction_deg",
    "wind_gust_kt",
    "wind_shear_enabled",
    "wind_shear_top_alt_m",
    "mass_kg",
    "cg_offset_m",
    "failure_type",
    "failure_onset_phase",
    "failure_severity",
    "payload_margin_kg",
    "phases_json",
)
#: İçe aktarmada zorunlu kolonlar (diğerleri varsayılan/türetimle dolar).
CSV_REQUIRED_COLUMNS: tuple[str, ...] = (
    "wind_speed_kt",
    "wind_direction_deg",
    "mass_kg",
    "failure_type",
)

#: Tam çarpım için güvenlik sınırı (yanlışlıkla milyonlarca satır üretmeyi keser).
MAX_FACTORIAL_ROWS: int = 200_000
#: Varsayılan eksenler — mevcut 1500 köşelik grid ile aynı (``onset_phases=None``
#: → başlangıç fazı türün kritik-faz dağılımından tohumlu çizilir).
DEFAULT_AXES: dict[str, Any] = {
    "speeds_kt": [0.0, 10.0, 20.0, 30.0, 40.0],
    "directions_deg": [0.0, 45.0, 90.0, 135.0, 180.0],
    "mass_fractions": [0.0, 0.5, 1.0, 1.2],
    "cg_offsets_m": [-0.05, 0.0, 0.05],
    "failure_types": ["none", "engine", "flap_gear", "cg_shift", "sensor_noise"],
    "severities": [1.0],
    "onset_phases": None,
}
_AXIS_KEYS: tuple[str, ...] = tuple(DEFAULT_AXES.keys())
_SHEAR_TOP_ALT_M: float = 600.0
_SHEAR_MIN_SPEED_KT: float = 15.0
_SAFE_ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-")


# --------------------------------------------------------------------------- satır


def canonical_json(payload: Any) -> str:
    """Deterministik JSON (anahtar sıralı, sık, UTF-8)."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def scenario_hash(scenario: dict[str, Any]) -> str:
    """Senaryonun fiziksel içerik özeti (``scenario_id`` ve ``seed`` hariç, SHA-256).

    Aynı fiziksel senaryo (profil, rüzgâr, kütle, CG, arıza, payload, phases)
    farklı kimlik/tohumla yazılsa bile aynı özeti verir → kuyrukta yineleme
    (reuse) tespiti buna dayanır.
    """
    body = {k: v for k, v in scenario.items() if k not in ("scenario_id", "seed")}
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class BatchRow:
    """Parti satırı: şema-geçerli senaryo + CSV/kuyruk üst verisi."""

    scenario: dict[str, Any]
    label: str = ""
    notes: str = ""
    probability: float | None = None

    @property
    def scenario_id(self) -> str:
        """Senaryo kimliği (``scenario['scenario_id']``)."""
        return str(self.scenario.get("scenario_id", ""))

    @property
    def content_hash(self) -> str:
        """Fiziksel içerik özeti (``scenario_hash``)."""
        return scenario_hash(self.scenario)

    def to_dict(self) -> dict[str, Any]:
        """JSON/kuyruk için sözlük (senaryo + üst veri)."""
        return {
            "scenario": self.scenario,
            "label": self.label,
            "notes": self.notes,
            "probability": self.probability,
            "content_hash": self.content_hash,
        }


@dataclass(slots=True)
class CsvParseResult:
    """``parse_csv`` çıktısı: geçerli satırlar + satır bazlı hatalar."""

    rows: list[BatchRow] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    total_rows: int = 0

    @property
    def ok(self) -> bool:
        """Hiç hatalı satır yok mu?"""
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        """API/JSON için özet (satırlar senaryo sözlükleriyle)."""
        return {
            "rows": [
                {
                    "scenario": r.scenario,
                    "label": r.label,
                    "notes": r.notes,
                    "probability": r.probability,
                    "content_hash": r.content_hash,
                }
                for r in self.rows
            ],
            "errors": list(self.errors),
            "total_rows": self.total_rows,
            "valid": len(self.rows),
            "invalid": len(self.errors),
        }


# ------------------------------------------------------------------- eksenler


def _as_float_list(name: str, values: Any) -> list[float]:
    if isinstance(values, (str, bytes)) or values is None:
        raise ValueError(f"eksen {name!r} sayı listesi olmalı: {values!r}")
    if not isinstance(values, Sequence):
        raise TypeError(f"eksen {name!r} dizi olmalı: {type(values).__name__}")
    out: list[float] = []
    for item in values:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise TypeError(f"eksen {name!r} sayısal değer bekliyor: {item!r}")
        number = float(item)
        if not math.isfinite(number):
            raise ValueError(f"eksen {name!r} sonlu olmalı: {item!r}")
        out.append(number)
    if not out:
        raise ValueError(f"eksen {name!r} boş olamaz")
    return out


def normalize_axes(axes: dict[str, Any] | None) -> dict[str, Any]:
    """Eksen sözlüğünü varsayılanlarla birleştirir ve doğrular.

    Raises:
        ValueError: Bilinmeyen eksen, boş liste, aralık dışı değer ya da
            geçersiz arıza türü/fazı.
    """
    merged: dict[str, Any] = dict(DEFAULT_AXES)
    if axes is not None:
        if not isinstance(axes, dict):
            raise TypeError(f"axes sözlük olmalı: {type(axes).__name__}")
        unknown = sorted(set(axes) - set(_AXIS_KEYS))
        if unknown:
            raise ValueError(f"bilinmeyen eksen anahtarları: {unknown} (izinli: {list(_AXIS_KEYS)})")
        merged.update(axes)
    out: dict[str, Any] = {
        "speeds_kt": _as_float_list("speeds_kt", merged["speeds_kt"]),
        "directions_deg": _as_float_list("directions_deg", merged["directions_deg"]),
        "mass_fractions": _as_float_list("mass_fractions", merged["mass_fractions"]),
        "cg_offsets_m": _as_float_list("cg_offsets_m", merged["cg_offsets_m"]),
        "severities": _as_float_list("severities", merged["severities"]),
    }
    for speed in out["speeds_kt"]:
        if speed < 0.0 or speed > 80.0:
            raise ValueError(f"rüzgâr hızı [0, 80] kt dışında: {speed}")
    for direction in out["directions_deg"]:
        if not 0.0 <= direction <= 360.0:
            raise ValueError(f"rüzgâr yönü [0, 360] dışında: {direction}")
    for fraction in out["mass_fractions"]:
        if fraction < 0.0:
            raise ValueError(f"kütle kesri negatif olamaz (0 = boş ağırlık): {fraction}")
    for severity in out["severities"]:
        if not 0.0 <= severity <= 1.0:
            raise ValueError(f"arıza şiddeti [0, 1] dışında: {severity}")
    types = merged["failure_types"]
    if isinstance(types, (str, bytes)) or not isinstance(types, Sequence) or not types:
        raise ValueError("failure_types boş olamaz")
    for ftype in types:
        if ftype not in FAILURE_TYPES:
            raise ValueError(f"bilinmeyen arıza türü: {ftype!r} (izinli: {list(FAILURE_TYPES)})")
    out["failure_types"] = list(types)
    phases = merged["onset_phases"]
    if phases is None or phases == "" or phases == []:
        out["onset_phases"] = None
    else:
        if isinstance(phases, (str, bytes)) or not isinstance(phases, Sequence):
            raise ValueError("onset_phases liste ya da boş (None) olmalı")
        phase_list = list(phases)
        for phase in phase_list:
            if phase not in ONSET_PHASE_VALUES:
                raise ValueError(
                    f"bilinmeyen başlangıç fazı: {phase!r} (izinli: {list(ONSET_PHASE_VALUES)})"
                )
        if not phase_list:
            raise ValueError("onset_phases boş olamaz (otomatik çizim için None verin)")
        out["onset_phases"] = phase_list
    return out


def _normalized_weights(name: str, values: Sequence[Any], weights: Any) -> list[float]:
    """Eksen ağırlıklarını doğrular ve toplamı 1 olacak biçimde normalize eder."""
    if weights is None:
        return [1.0 / len(values)] * len(values)
    raw = _as_float_list(f"weights.{name}", weights)
    if len(raw) != len(values):
        raise ValueError(
            f"weights.{name} uzunluğu ({len(raw)}) eksen uzunluğuyla ({len(values)}) uyuşmuyor"
        )
    if any(w < 0.0 for w in raw) or sum(raw) <= 0.0:
        raise ValueError(f"weights.{name} negatif olamaz ve toplamı pozitif olmalı")
    total = sum(raw)
    return [w / total for w in raw]


def _failure_variants_per_type(axes: dict[str, Any]) -> int:
    """Tek bir arıza türünün kombinasyona katkısı (none → 1)."""
    n_sev = len(axes["severities"])
    n_phase = len(axes["onset_phases"]) if axes["onset_phases"] is not None else 1
    return n_sev * n_phase


def count_combinations(
    axes: dict[str, Any] | None = None,
    *,
    mode: str = "factorial",
    count: int | None = None,
) -> dict[str, Any]:
    """Eksen listelerinden satır sayısını (ve kırılımını) hesaplar.

    Args:
        axes: Eksen sözlüğü (``None`` → ``DEFAULT_AXES``).
        mode: ``"factorial"`` (tam çarpım) ya da ``"weighted"`` (örneklem).
        count: ``weighted`` modda örnek sayısı (``factorial``'de yok sayılır).

    Returns:
        ``{"mode", "total", "breakdown": {"speeds", "directions", "mass", "cg",
        "failure_variants", "severities", "onset_phases"}}``.
    """
    ax = normalize_axes(axes)
    if mode == "weighted":
        if count is None or isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("weighted modda count ≥ 1 tam sayı olmalı")
        total = int(count)
        failure_variants = 0
    elif mode == "factorial":
        n_other = 0
        for ftype in ax["failure_types"]:
            n_other += 1 if ftype == "none" else _failure_variants_per_type(ax)
        failure_variants = n_other
        total = (
            len(ax["speeds_kt"])
            * len(ax["directions_deg"])
            * len(ax["mass_fractions"])
            * len(ax["cg_offsets_m"])
            * failure_variants
        )
    else:
        raise ValueError(f"bilinmeyen mod: {mode!r} (izinli: factorial, weighted)")
    return {
        "mode": mode,
        "total": int(total),
        "breakdown": {
            "speeds": len(ax["speeds_kt"]),
            "directions": len(ax["directions_deg"]),
            "mass": len(ax["mass_fractions"]),
            "cg": len(ax["cg_offsets_m"]),
            "failure_variants": failure_variants,
            "severities": len(ax["severities"]),
            "onset_phases": len(ax["onset_phases"]) if ax["onset_phases"] is not None else 0,
        },
    }


# ------------------------------------------------------------------- üretim


_CANONICAL_PHASES: list[dict[str, Any]] | None = None


def canonical_phases() -> list[dict[str, Any]]:
    """``full_mission`` profilinin kanonik 6 fazlı şema detayı (kopya)."""
    global _CANONICAL_PHASES
    if _CANONICAL_PHASES is None:
        from .mission import phases_to_schema  # tembel import: döngüyü kırar

        _CANONICAL_PHASES = [dict(p) for p in phases_to_schema()]
    return [dict(p) for p in _CANONICAL_PHASES]


def _build_record(
    *,
    scenario_id: str,
    seed: int,
    profile: str,
    speed_kt: float,
    direction_deg: float,
    gust_kt: float,
    shear_enabled: bool,
    shear_top_alt_m: float,
    mass_kg: float,
    cg_offset_m: float,
    failure_type: str,
    onset_phase: str,
    severity: float,
    payload_margin_kg: float | None,
    phases: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """``Scenario.to_dict()`` ile aynı anahtar düzeninde şema kaydı kurar."""
    record: dict[str, Any] = {
        "scenario_id": scenario_id,
        "seed": int(seed),
        "profile": profile,
        "wind": {
            "speed_kt": float(speed_kt),
            "direction_deg": float(direction_deg),
            "gust_kt": float(gust_kt),
            "shear": {"enabled": bool(shear_enabled), "top_alt_m": float(shear_top_alt_m)},
        },
        "mass_kg": float(mass_kg),
        "cg_offset_m": float(cg_offset_m),
        "failure": {
            "type": failure_type,
            "onset_phase": onset_phase,
            "severity": float(severity),
        },
    }
    if phases is not None:
        record["phases"] = [dict(p) for p in phases]
    if payload_margin_kg is not None:
        record["payload"] = {"margin_kg": float(payload_margin_kg)}
    return record


def _margin_for(mass_kg: float, mtow_kg: float) -> float | None:
    """MTOW üstü kütlede ``payload.margin_kg = kütle − MTOW`` (3 ondalık)."""
    if mass_kg > mtow_kg + 1e-9:
        return round(mass_kg - mtow_kg, 3)
    return None


def _auto_phase_probability(gen: ScenarioGenerator, ftype: str, phase: str) -> float:
    """Otomatik çizilen başlangıç fazının dağılım olasılığı (``ONSET_PHASES`` sırası)."""
    weights = gen.failure_distribution.phase_weights(ftype)
    total = sum(weights)
    return float(weights[ONSET_PHASES.index(phase)]) / float(total)


def _auto_label(
    speed: float,
    direction: float,
    fraction: float,
    cg: float,
    ftype: str,
    severity: float,
    phase: str,
) -> str:
    """İnsan-okur kısa etiket (panel tablolarında gösterilir)."""
    base = f"w{speed:g} d{direction:g} m{fraction:g} cg{cg:+g}"
    if ftype == "none":
        return f"{base} none"
    return f"{base} {ftype} s{severity:g} {phase}"


def generate_batch(
    axes: dict[str, Any] | None = None,
    *,
    mode: str = "factorial",
    count: int | None = None,
    seed: int = 42,
    weights: dict[str, Any] | None = None,
    base_empty_kg: float = 6400.0,
    mtow_kg: float = 12000.0,
    wind_max_kt: float = 40.0,
    max_rows: int = MAX_FACTORIAL_ROWS,
) -> list[BatchRow]:
    """Parametrik senaryo partisi üretir (tam çarpım ya da ağırlıklı örneklem).

    Tam çarpımda döngü sırası mevcut grid ile aynıdır: hız → yön → kütle kesri
    → CG → arıza türü → (şiddet × başlangıç fazı). ``onset_phases`` boşsa
    başlangıç fazı her (hız, yön, kütle, CG, tür) için bir kez, türün kritik-faz
    dağılımından tohumlu çizilir (birden çok şiddette aynı faz kullanılır).

    ``probability``: eksen ağırlıklarının çarpımı; otomatik çizilen başlangıç
    fazının dağılım ağırlığı dahil (``none`` dışı satır: ``p_base * w_sev *
    P_phase``, ``P_phase = phase_weights(ftype)[faz] / Σ ağırlık``). Açık
    ``onset_phases`` listesinde ek faz ağırlığı yoktur, ``w_phase`` çarpıma
    girer ve tam çarpımda toplam olasılık 1'dir. Otomatik fazda her faz
    kombinasyonu için tek faz çizildiğinden satır toplamı 1'e eşit değildir
    (tür başına beklenen katkı Σ_faz P² ağırlıklıdır).

    Args:
        axes: Eksen sözlüğü (``None`` → ``DEFAULT_AXES``; eksik anahtarlar
            varsayılandan gelir).
        mode: ``"factorial"`` (tam çarpım) ya da ``"weighted"`` (ağırlıklı
            örnekleme; ``count`` zorunlu).
        count: ``weighted`` modda satır sayısı.
        seed: Tohum (kimlik ön eki + otomatik faz çizimi + ağırlıklı seçim).
        weights: Eksen başına ağırlık listeleri (eksenle aynı uzunlukta;
            varsayılan eşit). ``probability`` bu ağırlıkların çarpımı; otomatik
            çizilen başlangıç fazının dağılım ağırlığı dahil.
        base_empty_kg, mtow_kg, wind_max_kt: ``ScenarioGenerator`` ile aynı
            gövde/rüzgâr parametreleri (gust, shear, kütle dönüşümü aynı
            yardımcılarla hesaplanır).
        max_rows: Güvenlik sınırı; aşılırsa ``ValueError``.

    Returns:
        ``BatchRow`` listesi (her satırda şema sözlüğü, etiket, olasılık).

    Raises:
        ValueError: Eksen/mod doğrulaması ya da güvenlik sınırı.
    """
    ax = normalize_axes(axes)
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError(f"seed negatif olmayan tam sayı olmalı: {seed!r}")
    if mode not in ("factorial", "weighted"):
        raise ValueError(f"bilinmeyen mod: {mode!r} (izinli: factorial, weighted)")
    if weights is None:
        weights = {}
    if not isinstance(weights, dict):
        raise TypeError(f"weights sözlük olmalı: {type(weights).__name__}")
    allowed_weight_keys = {
        "speeds_kt",
        "directions_deg",
        "mass_fractions",
        "cg_offsets_m",
        "failure_types",
        "severities",
        "onset_phases",
    }
    unknown_w = sorted(set(weights) - allowed_weight_keys)
    if unknown_w:
        raise ValueError(f"bilinmeyen ağırlık anahtarları: {unknown_w}")
    w_speed = _normalized_weights("speeds_kt", ax["speeds_kt"], weights.get("speeds_kt"))
    w_dir = _normalized_weights("directions_deg", ax["directions_deg"], weights.get("directions_deg"))
    w_mass = _normalized_weights("mass_fractions", ax["mass_fractions"], weights.get("mass_fractions"))
    w_cg = _normalized_weights("cg_offsets_m", ax["cg_offsets_m"], weights.get("cg_offsets_m"))
    w_ftype = _normalized_weights("failure_types", ax["failure_types"], weights.get("failure_types"))
    w_sev = _normalized_weights("severities", ax["severities"], weights.get("severities"))
    if ax["onset_phases"] is not None:
        w_phase: list[float] | None = _normalized_weights(
            "onset_phases", ax["onset_phases"], weights.get("onset_phases")
        )
    else:
        w_phase = None
        if "onset_phases" in weights:
            raise ValueError("onset_phases ağırlığı yalnız açık faz listesiyle kullanılabilir")

    gen = ScenarioGenerator(
        base_empty_kg=base_empty_kg, mtow_kg=mtow_kg, wind_max_kt=int(wind_max_kt), seed=seed
    )
    rng = random.Random(seed)
    phases_template = canonical_phases()
    rows: list[BatchRow] = []
    index = 0

    def make_row(
        *,
        prefix: str,
        speed: float,
        direction: float,
        fraction: float,
        cg: float,
        ftype: str,
        severity: float,
        phase: str,
        probability: float,
    ) -> BatchRow:
        nonlocal index
        mass = gen._mass_from_fraction(fraction)  # aynı paket yardımcısı
        record = _build_record(
            scenario_id=f"{prefix}{seed}-{index:06d}",
            seed=seed,
            profile="full_mission",
            speed_kt=speed,
            direction_deg=direction,
            gust_kt=gen._gust_kt(speed),
            shear_enabled=gen._shear_enabled(speed),
            shear_top_alt_m=_SHEAR_TOP_ALT_M,
            mass_kg=mass,
            cg_offset_m=cg,
            failure_type=ftype,
            onset_phase=phase,
            severity=0.0 if ftype == "none" else severity,
            payload_margin_kg=_margin_for(mass, mtow_kg),
            phases=phases_template,
        )
        index += 1
        return BatchRow(
            scenario=record,
            label=_auto_label(speed, direction, fraction, cg, ftype, 0.0 if ftype == "none" else severity, phase),
            probability=probability,
        )

    if mode == "factorial":
        est = count_combinations(ax, mode="factorial")["total"]
        if est > max_rows:
            raise ValueError(
                f"kombinasyon sayısı {est} güvenlik sınırı {max_rows} üstünde — eksenleri daraltın "
                "ya da ağırlıklı örnekleme (weighted) kullanın"
            )
        for si, speed in enumerate(ax["speeds_kt"]):
            for di, direction in enumerate(ax["directions_deg"]):
                for mi, fraction in enumerate(ax["mass_fractions"]):
                    for ci, cg in enumerate(ax["cg_offsets_m"]):
                        for fi, ftype in enumerate(ax["failure_types"]):
                            p_base = w_speed[si] * w_dir[di] * w_mass[mi] * w_cg[ci] * w_ftype[fi]
                            if ftype == "none":
                                rows.append(
                                    make_row(
                                        prefix="g", speed=speed, direction=direction,
                                        fraction=fraction, cg=cg, ftype=ftype, severity=0.0,
                                        phase="cruise", probability=p_base,
                                    )
                                )
                                continue
                            if ax["onset_phases"] is None:
                                # Mevcut grid gibi: faz tohumlu çizilir (tür başına bir kez).
                                phase = gen.failure_distribution.sample_phase(rng, ftype)
                                p_phase = _auto_phase_probability(gen, ftype, phase)
                                for vi, severity in enumerate(ax["severities"]):
                                    rows.append(
                                        make_row(
                                            prefix="g", speed=speed, direction=direction,
                                            fraction=fraction, cg=cg, ftype=ftype, severity=severity,
                                            phase=phase,
                                            probability=p_base * w_sev[vi] * p_phase,
                                        )
                                    )
                            else:
                                for pi, phase in enumerate(ax["onset_phases"]):
                                    assert w_phase is not None
                                    for vi, severity in enumerate(ax["severities"]):
                                        rows.append(
                                            make_row(
                                                prefix="g", speed=speed, direction=direction,
                                                fraction=fraction, cg=cg, ftype=ftype,
                                                severity=severity, phase=phase,
                                                probability=p_base * w_sev[vi] * w_phase[pi],
                                            )
                                        )
        return rows

    # mode == "weighted"
    if count is None or isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("weighted modda count ≥ 1 tam sayı olmalı")
    if count > max_rows:
        raise ValueError(f"count {count} güvenlik sınırı {max_rows} üstünde")
    for _ in range(count):
        si = rng.choices(range(len(ax["speeds_kt"])), weights=w_speed, k=1)[0]
        di = rng.choices(range(len(ax["directions_deg"])), weights=w_dir, k=1)[0]
        mi = rng.choices(range(len(ax["mass_fractions"])), weights=w_mass, k=1)[0]
        ci = rng.choices(range(len(ax["cg_offsets_m"])), weights=w_cg, k=1)[0]
        fi = rng.choices(range(len(ax["failure_types"])), weights=w_ftype, k=1)[0]
        ftype = ax["failure_types"][fi]
        prob = w_speed[si] * w_dir[di] * w_mass[mi] * w_cg[ci] * w_ftype[fi]
        if ftype == "none":
            rows.append(
                make_row(
                    prefix="w", speed=ax["speeds_kt"][si], direction=ax["directions_deg"][di],
                    fraction=ax["mass_fractions"][mi], cg=ax["cg_offsets_m"][ci], ftype=ftype,
                    severity=0.0, phase="cruise", probability=prob,
                )
            )
            continue
        vi = rng.choices(range(len(ax["severities"])), weights=w_sev, k=1)[0]
        if ax["onset_phases"] is not None:
            assert w_phase is not None
            pi = rng.choices(range(len(ax["onset_phases"])), weights=w_phase, k=1)[0]
            phase = ax["onset_phases"][pi]
            prob *= w_sev[vi] * w_phase[pi]
        else:
            phase = gen.failure_distribution.sample_phase(rng, ftype)
            prob *= w_sev[vi] * _auto_phase_probability(gen, ftype, phase)
        rows.append(
            make_row(
                prefix="w", speed=ax["speeds_kt"][si], direction=ax["directions_deg"][di],
                fraction=ax["mass_fractions"][mi], cg=ax["cg_offsets_m"][ci], ftype=ftype,
                severity=ax["severities"][vi], phase=phase, probability=prob,
            )
        )
    return rows


def rows_from_scenarios(
    scenarios: Sequence[dict[str, Any]],
    *,
    labels: Sequence[str] | None = None,
    notes: Sequence[str] | None = None,
    probabilities: Sequence[float | None] | None = None,
) -> list[BatchRow]:
    """Hazır senaryo sözlüklerini (ör. ``gen_mission_scenarios``) ``BatchRow``'a sarar."""
    rows: list[BatchRow] = []
    for idx, scenario in enumerate(scenarios):
        if not isinstance(scenario, dict):
            raise TypeError(f"senaryo sözlük olmalı (indeks {idx}): {type(scenario).__name__}")
        rows.append(
            BatchRow(
                scenario=scenario,
                label=str(labels[idx]) if labels is not None and idx < len(labels) else "",
                notes=str(notes[idx]) if notes is not None and idx < len(notes) else "",
                probability=(
                    probabilities[idx]
                    if probabilities is not None and idx < len(probabilities)
                    else None
                ),
            )
        )
    return rows


# ------------------------------------------------------------------- CSV yazma

#: Excel'in formül olarak yorumladığı hücre başlangıç karakterleri.
_CSV_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")


def _is_formula_like(text: str) -> bool:
    """Metin Excel formülü gibi yorumlanabilir mi (önek ya da ``'``+önek)? """
    if not text:
        return False
    if text[0] in _CSV_FORMULA_PREFIXES:
        return True
    rest = text.lstrip("'")
    return len(rest) < len(text) and bool(rest) and rest[0] in _CSV_FORMULA_PREFIXES


def _escape_csv_text(value: str) -> str:
    """``label``/``notes`` hücresinde formül enjeksiyonunu engeller (başa ``'``).

    Formül önekiyle (``=``, ``+``, ``-``, ``@``, sekme, CR) başlayan metnin yanı
    sıra ``'`` + formül önekiyle başlayan metin de kaçırılır (``'=SUM`` →
    ``''=SUM``); böylece ``_unescape_csv_text`` ile birebir tersinirdir ve
    gerçek ``'=SUM(A1)`` metni bozulmaz.
    """
    text = "" if value is None else str(value)
    if _is_formula_like(text):
        return "'" + text
    return text


def _unescape_csv_text(value: str) -> str:
    """Dışa aktarımın eklediği tek ``'`` ön ekini simetrik olarak çözer.

    ``'=SUM`` → ``=SUM``; ``''=SUM`` → ``'=SUM``; ``''=SUM`` gibi çok tırnaklı
    biçimlerde de yalnız tek tırnak atılır. ``'normal`` gibi formül olmayan
    değerler değişmez.
    """
    if not value.startswith("'"):
        return value
    rest = value[1:]
    if rest and rest[0] in _CSV_FORMULA_PREFIXES:
        return rest
    stripped = rest.lstrip("'")
    if len(stripped) < len(rest) and stripped and stripped[0] in _CSV_FORMULA_PREFIXES:
        return rest
    return value


def _fmt_num(value: Any) -> str:
    """CSV sayı biçimi: bool → 1/0, None → boş, float → kısa ondalık."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return repr(float(value))  # en kısa birebir tur gidiş-dönüş biçimi
    return str(value)


def row_to_csv_dict(row: BatchRow) -> dict[str, str]:
    """``BatchRow``'ı düz CSV sözlüğüne çevirir (tüm kolonlar metin)."""
    scenario = row.scenario
    wind = scenario.get("wind") if isinstance(scenario.get("wind"), dict) else {}
    shear = wind.get("shear") if isinstance(wind.get("shear"), dict) else {}
    failure = scenario.get("failure") if isinstance(scenario.get("failure"), dict) else {}
    payload = scenario.get("payload") if isinstance(scenario.get("payload"), dict) else {}
    phases = scenario.get("phases")
    canonical = canonical_phases() if scenario.get("profile") == "full_mission" else None
    phases_json = ""
    if phases is not None and phases != canonical:
        phases_json = json.dumps(phases, ensure_ascii=False, separators=(",", ":"))
    probability = row.probability
    return {
        "scenario_id": _escape_csv_text(str(scenario.get("scenario_id", ""))),
        "label": _escape_csv_text(row.label),
        "notes": _escape_csv_text(row.notes),
        "probability": "" if probability is None else repr(float(probability)),
        "seed": _fmt_num(scenario.get("seed")),
        "profile": str(scenario.get("profile", "full_mission")),
        "wind_speed_kt": _fmt_num(wind.get("speed_kt")),
        "wind_direction_deg": _fmt_num(wind.get("direction_deg")),
        "wind_gust_kt": _fmt_num(wind.get("gust_kt")),
        "wind_shear_enabled": _fmt_num(shear.get("enabled")),
        "wind_shear_top_alt_m": _fmt_num(shear.get("top_alt_m")),
        "mass_kg": _fmt_num(scenario.get("mass_kg")),
        "cg_offset_m": _fmt_num(scenario.get("cg_offset_m")),
        "failure_type": str(failure.get("type", "")),
        "failure_onset_phase": str(failure.get("onset_phase", "")),
        "failure_severity": _fmt_num(failure.get("severity")),
        "payload_margin_kg": _fmt_num(payload.get("margin_kg")),
        "phases_json": phases_json,
    }


def rows_to_csv(rows: Sequence[BatchRow]) -> str:
    """Satırları CSV metnine çevirir (başlık ``CSV_COLUMNS`` sırasıyla)."""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(CSV_COLUMNS), lineterminator="\r\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(row_to_csv_dict(row))
    return buffer.getvalue()


def csv_bytes(rows: Sequence[BatchRow]) -> bytes:
    """Excel uyumlu UTF-8 (BOM'lu) CSV baytları."""
    return rows_to_csv(rows).encode("utf-8-sig")


# ------------------------------------------------------------------- CSV okuma


_SCHEMA_VALIDATOR: Any = None
_SCHEMA_LOADED = False


def _schema_validator() -> Any:
    """``contracts/schemas/scenario.schema.json`` doğrulayıcısı (jsonschema varsa)."""
    global _SCHEMA_VALIDATOR, _SCHEMA_LOADED
    if _SCHEMA_LOADED:
        return _SCHEMA_VALIDATOR
    _SCHEMA_LOADED = True
    try:
        from jsonschema import Draft202012Validator

        path = Path(__file__).resolve().parents[1] / "contracts" / "schemas" / "scenario.schema.json"
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        _SCHEMA_VALIDATOR = Draft202012Validator(schema)
    except Exception:  # noqa: BLE001 — jsonschema yoksa/şema okunamazsa iç denetim yeterli
        _SCHEMA_VALIDATOR = None
    return _SCHEMA_VALIDATOR


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_scenario_record(record: dict[str, Any], *, use_jsonschema: bool = True) -> list[str]:
    """Senaryo kaydını iç kurallarla (ve varsa JSON Schema ile) doğrular.

    Returns:
        Hata iletileri listesi (boş → geçerli).
    """
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["kayıt sözlük olmalı"]
    sid = record.get("scenario_id")
    if not isinstance(sid, str) or not sid or not set(sid) <= _SAFE_ID_CHARS or len(sid) > 80:
        errors.append("scenario_id boş olamaz; yalnız A-Z a-z 0-9 _ . : - (en çok 80 karakter)")
    seed = record.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        errors.append("seed negatif olmayan tam sayı olmalı")
    if record.get("profile") not in PROFILE_VALUES:
        errors.append(f"profile geçersiz: {record.get('profile')!r}")
    wind = record.get("wind")
    if not isinstance(wind, dict):
        errors.append("wind bloğu eksik")
    else:
        for key in ("speed_kt", "direction_deg", "gust_kt"):
            if not _is_number(wind.get(key)):
                errors.append(f"wind.{key} sayı olmalı")
        if _is_number(wind.get("speed_kt")) and float(wind["speed_kt"]) < 0.0:
            errors.append("wind.speed_kt negatif olamaz")
        if _is_number(wind.get("gust_kt")) and float(wind["gust_kt"]) < 0.0:
            errors.append("wind.gust_kt negatif olamaz")
        if _is_number(wind.get("direction_deg")) and not 0.0 <= float(wind["direction_deg"]) <= 360.0:
            errors.append("wind.direction_deg [0, 360] dışında")
        shear = wind.get("shear")
        if not isinstance(shear, dict):
            errors.append("wind.shear bloğu eksik")
        else:
            if not isinstance(shear.get("enabled"), bool):
                errors.append("wind.shear.enabled boolean olmalı")
            if not _is_number(shear.get("top_alt_m")) or float(shear.get("top_alt_m", -1)) < 0.0:
                errors.append("wind.shear.top_alt_m negatif olmayan sayı olmalı")
    if not _is_number(record.get("mass_kg")) or float(record.get("mass_kg", 0.0)) <= 0.0:
        errors.append("mass_kg pozitif sayı olmalı")
    if not _is_number(record.get("cg_offset_m")):
        errors.append("cg_offset_m sayı olmalı")
    failure = record.get("failure")
    if not isinstance(failure, dict):
        errors.append("failure bloğu eksik")
    else:
        if failure.get("type") not in FAILURE_TYPES:
            errors.append(f"failure.type geçersiz: {failure.get('type')!r}")
        if failure.get("onset_phase") not in ONSET_PHASE_VALUES:
            errors.append(f"failure.onset_phase geçersiz: {failure.get('onset_phase')!r}")
        sev = failure.get("severity")
        if not _is_number(sev) or not 0.0 <= float(sev) <= 1.0:
            errors.append("failure.severity [0, 1] aralığında sayı olmalı")
    payload = record.get("payload")
    if payload is not None and (
        not isinstance(payload, dict)
        or not _is_number(payload.get("margin_kg"))
        or float(payload.get("margin_kg", -1.0)) < 0.0
    ):
        errors.append("payload.margin_kg negatif olmayan sayı olmalı")
    phases = record.get("phases")
    if phases is not None:
        if not isinstance(phases, list) or not phases:
            errors.append("phases boş olmayan dizi olmalı")
        else:
            for idx, phase in enumerate(phases):
                if not isinstance(phase, dict):
                    errors.append(f"phases[{idx}] sözlük olmalı")
                    continue
                if phase.get("name") not in ONSET_PHASE_VALUES:
                    errors.append(f"phases[{idx}].name geçersiz: {phase.get('name')!r}")
                if not _is_number(phase.get("duration_s")) or float(phase.get("duration_s", -1)) < 0.0:
                    errors.append(f"phases[{idx}].duration_s negatif olmayan sayı olmalı")
    if use_jsonschema and not errors:
        validator = _schema_validator()
        if validator is not None:
            for err in sorted(validator.iter_errors(record), key=lambda e: list(e.path)):
                where = "/".join(str(p) for p in err.path) or "<kök>"
                errors.append(f"şema: {where}: {err.message}")
    return errors


def _parse_float(
    raw: str,
    key: str,
    errors: list[str],
    *,
    default: float | None = None,
    required: bool = False,
) -> float | None:
    """CSV sayı hücresini ayrıştırır; boş zorunlu hücre satır hatası üretir."""
    text = raw.strip()
    if text == "":
        if required:
            errors.append(f"{key} zorunlu, boş olamaz")
            return None
        return default
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        errors.append(f"{key} sayı değil: {raw!r}")
        return None
    if not math.isfinite(value):
        errors.append(f"{key} sonlu değil: {raw!r}")
        return None
    return value


def _parse_bool(raw: str, key: str, errors: list[str], *, default: bool) -> bool:
    if raw == "":
        return default
    lowered = raw.strip().lower()
    if lowered in ("1", "true", "evet", "yes", "on"):
        return True
    if lowered in ("0", "false", "hayır", "hayir", "no", "off"):
        return False
    errors.append(f"{key} boolean değil: {raw!r} (1/0, true/false, evet/hayır)")
    return default


def parse_csv(
    text: str,
    *,
    default_seed: int = 42,
    base_empty_kg: float = 6400.0,
    mtow_kg: float = 12000.0,
    wind_max_kt: float = 40.0,
    use_jsonschema: bool = True,
) -> CsvParseResult:
    """CSV metnini senaryo kayıtlarına çevirir; hatalı satırları raporlar.

    Zorunlu kolonlar: ``wind_speed_kt``, ``wind_direction_deg``, ``mass_kg``,
    ``failure_type``. Diğer kolonlar boş bırakılabilir: ``seed`` (varsayılan
    ``default_seed``), ``profile`` (``full_mission``), ``wind_gust_kt`` ve
    ``wind_shear_*`` (üretici formülleri), ``cg_offset_m`` (0.0),
    ``failure_onset_phase`` (``cruise``), ``failure_severity`` (none → 0.0,
    diğer → 1.0), ``payload_margin_kg`` (MTOW üstünde kütle − MTOW),
    ``scenario_id`` (içerik özetinden ``c-<8 hex>``), ``phases_json``
    (``full_mission`` için kanonik fazlar). ``label``/``notes`` hücrelerinde
    dışa aktarımın eklediği tek ``'`` formül ön eki (``'=``, ``'+``, ``'-``,
    ``'@``, ``'<sekme>``, ``'<CR>``) simetrik olarak çözülür.

    Args:
        text: CSV metni (BOM'lu UTF-8 olabilir).
        default_seed: ``seed`` kolonu boş satırlar için tohum.
        base_empty_kg, mtow_kg, wind_max_kt: Gust türetimi ve margin için
            ``ScenarioGenerator`` parametreleri.
        use_jsonschema: Kayıtları ``scenario.schema.json`` ile de doğrula.

    Returns:
        ``CsvParseResult`` — geçerli ``rows`` ve satır bazlı ``errors``
        (``{"row": satır_no, "scenario_id": ..., "errors": [...]}``).

    Raises:
        ValueError: CSV başlığı okunamıyor ya da zorunlu kolonlar eksikse.
    """
    if not isinstance(text, str):
        raise TypeError(f"CSV metni str olmalı: {type(text).__name__}")
    text = text.removeprefix("\ufeff")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        raise ValueError("CSV başlık satırı yok")
    headers = [h.strip() for h in reader.fieldnames if h is not None]
    missing_cols = [c for c in CSV_REQUIRED_COLUMNS if c not in headers]
    if missing_cols:
        raise ValueError(
            f"CSV başlığında zorunlu kolon(lar) eksik: {missing_cols} (gerekli: {list(CSV_REQUIRED_COLUMNS)})"
        )
    result = CsvParseResult()
    seen_ids: dict[str, int] = {}
    for row_no, raw_row in enumerate(reader, start=2):
        # Değerler bilinçli olarak strip edilmez: label/notes boşlukları korunur;
        # sayısal/kimlik hücreleri _cell() ile ayrıştırma sırasında kırpılır.
        raw = {
            (k or "").strip(): ("" if v is None else str(v))
            for k, v in raw_row.items()
            if k is not None
        }
        if not any(value.strip() for value in raw.values()):
            continue

        def cell(key: str, _raw: dict[str, str] = raw) -> str:
            return _raw.get(key, "").strip()

        result.total_rows += 1
        errors: list[str] = []
        scenario_id = _unescape_csv_text(cell("scenario_id"))
        if scenario_id and (
            not set(scenario_id) <= _SAFE_ID_CHARS or len(scenario_id) > 80
        ):
            errors.append("scenario_id yalnız A-Z a-z 0-9 _ . : - içerebilir (en çok 80 karakter)")
        seed_text = cell("seed")
        seed = default_seed
        if seed_text:
            try:
                seed = int(seed_text)
                if seed < 0:
                    raise ValueError
            except ValueError:
                errors.append(f"seed negatif olmayan tam sayı değil: {seed_text!r}")
                seed = default_seed
        profile = cell("profile") or "full_mission"
        if profile not in PROFILE_VALUES:
            errors.append(f"profile geçersiz: {profile!r}")
        speed = _parse_float(
            cell("wind_speed_kt"), "wind_speed_kt", errors, required=True
        )
        if speed is not None and speed < 0.0:
            errors.append("wind_speed_kt negatif olamaz")
        direction = _parse_float(
            cell("wind_direction_deg"), "wind_direction_deg", errors, required=True
        )
        if direction is not None and not 0.0 <= direction <= 360.0:
            errors.append("wind_direction_deg [0, 360] dışında")
        mass = _parse_float(cell("mass_kg"), "mass_kg", errors, required=True)
        if mass is not None and mass <= 0.0:
            errors.append("mass_kg pozitif olmalı")
        cg = _parse_float(cell("cg_offset_m"), "cg_offset_m", errors, default=0.0)
        ftype = cell("failure_type")
        if ftype not in FAILURE_TYPES:
            errors.append(f"failure_type geçersiz: {ftype!r} (izinli: {list(FAILURE_TYPES)})")
        phase = cell("failure_onset_phase") or "cruise"
        if phase not in ONSET_PHASE_VALUES:
            errors.append(
                f"failure_onset_phase geçersiz: {phase!r} (izinli: {list(ONSET_PHASE_VALUES)})"
            )
        default_sev = 0.0 if ftype == "none" else 1.0
        severity = _parse_float(
            cell("failure_severity"), "failure_severity", errors, default=default_sev
        )
        if severity is not None and not 0.0 <= severity <= 1.0:
            errors.append("failure_severity [0, 1] dışında")
        if speed is not None:
            default_gust = round(min(float(wind_max_kt) * 0.5, 0.15 * speed), 1)
            default_shear = speed >= _SHEAR_MIN_SPEED_KT
        else:
            default_gust, default_shear = 0.0, False
        gust = _parse_float(cell("wind_gust_kt"), "wind_gust_kt", errors, default=default_gust)
        if gust is not None and gust < 0.0:
            errors.append("wind_gust_kt negatif olamaz")
        shear_enabled = _parse_bool(
            cell("wind_shear_enabled"), "wind_shear_enabled", errors, default=default_shear
        )
        top_alt = _parse_float(
            cell("wind_shear_top_alt_m"),
            "wind_shear_top_alt_m",
            errors,
            default=_SHEAR_TOP_ALT_M,
        )
        if top_alt is not None and top_alt < 0.0:
            errors.append("wind_shear_top_alt_m negatif olamaz")
        if cell("payload_margin_kg") != "":
            margin = _parse_float(cell("payload_margin_kg"), "payload_margin_kg", errors)
            if margin is not None and margin < 0.0:
                errors.append("payload_margin_kg negatif olamaz")
        else:
            margin = _margin_for(mass, mtow_kg) if (mass is not None and mass > 0.0) else None
        probability: float | None = None
        if cell("probability") != "":
            probability = _parse_float(cell("probability"), "probability", errors)
            if probability is not None and probability < 0.0:
                errors.append("probability negatif olamaz")
        phases: list[dict[str, Any]] | None
        phases_text = cell("phases_json")
        if phases_text:
            try:
                loaded_phases = json.loads(phases_text)
            except json.JSONDecodeError as exc:
                errors.append(f"phases_json JSON değil: {exc.msg}")
                loaded_phases = None
            if loaded_phases is not None and not isinstance(loaded_phases, list):
                errors.append("phases_json bir dizi olmalı")
                loaded_phases = None
            phases = loaded_phases
        elif profile == "full_mission":
            phases = canonical_phases()
        else:
            phases = None
        label = _unescape_csv_text(raw.get("label", ""))
        notes = _unescape_csv_text(raw.get("notes", ""))
        if errors:
            result.errors.append(
                {"row": row_no, "scenario_id": scenario_id, "errors": errors}
            )
            continue
        if (
            speed is None
            or direction is None
            or mass is None
            or gust is None
            or top_alt is None
            or severity is None
        ):
            # Savunma: yukarıdaki doğrulamalar hata eklemiş olmalı; yine de eksik kalırsa satır düşer.
            result.errors.append(
                {
                    "row": row_no,
                    "scenario_id": scenario_id,
                    "errors": errors or ["zorunlu sayısal alan eksik"],
                }
            )
            continue
        record = _build_record(
            scenario_id=scenario_id,
            seed=seed,
            profile=profile,
            speed_kt=speed,
            direction_deg=direction,
            gust_kt=gust,
            shear_enabled=shear_enabled,
            shear_top_alt_m=top_alt,
            mass_kg=mass,
            cg_offset_m=float(cg if cg is not None else 0.0),
            failure_type=ftype,
            onset_phase=phase,
            severity=severity,
            payload_margin_kg=margin,
            phases=phases,
        )
        if not scenario_id:
            scenario_id = "c-" + scenario_hash(record)[:8]
            record["scenario_id"] = scenario_id
        row_errors = validate_scenario_record(record, use_jsonschema=use_jsonschema)
        if scenario_id in seen_ids:
            row_errors.append(f"yinelenen scenario_id: {scenario_id!r} (önce satır {seen_ids[scenario_id]})")
        if row_errors:
            result.errors.append(
                {"row": row_no, "scenario_id": scenario_id, "errors": row_errors}
            )
            continue
        seen_ids[scenario_id] = row_no
        result.rows.append(
            BatchRow(scenario=record, label=label, notes=notes, probability=probability)
        )
    return result


# ------------------------------------------------------------------- yardımcı


def estimate_duration_s(total: int, *, flights_per_second: float = 0.44) -> float:
    """Kaba süre tahmini (saniye): ``total / flights_per_second``."""
    if total <= 0 or flights_per_second <= 0:
        return 0.0
    return total / flights_per_second


# ------------------------------------------------------------------- CLI

#: Hazır eksen seçimleri (CLI --preset ve admin paneli ön ayarları).
PRESETS: dict[str, dict[str, Any]] = {
    "full": {},
    "small": {
        "speeds_kt": [0.0, 20.0, 40.0],
        "directions_deg": [0.0, 90.0],
        "mass_fractions": [0.5, 1.0],
        "cg_offsets_m": [-0.05, 0.05],
        "failure_types": ["none", "engine", "sensor_noise"],
        "severities": [1.0],
        "onset_phases": None,
    },
}


def _csv_list(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip() != ""]


def _package_version() -> str:
    """Kurulu paket sürümü (``importlib.metadata``; bulunamazsa ``0.0.0``)."""
    try:
        from importlib import metadata

        return metadata.version("evo-plane")
    except Exception:  # noqa: BLE001 — paket kurulu değilse CLI yine çalışsın
        return "0.0.0"


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: eksenlerden CSV üret / CSV doğrula / tahmini sayı bas.

    Çıkış kodları: ``0`` başarı (``--out`` verilmezse uyarı basılır, yine 0),
    ``1`` ``--check`` hatalı satır buldu, ``2`` kullanım/ayrıştırma/G/Ç hatası
    (``Hata: ...``).
    """
    parser = argparse.ArgumentParser(
        prog="python -m scenarios.batch",
        description="Senaryo partisi üret (tam çarpım / ağırlıklı) ve CSV'ye yaz / CSV doğrula (W6).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_package_version()}")
    parser.add_argument(
        "--out", default=None, help="yazılacak CSV dosyası (verilmezse dosya yazılmaz, uyarı basılır)"
    )
    parser.add_argument("--check", default=None, metavar="CSV", help="CSV dosyasını doğrula (kuyruğa yazmaz)")
    parser.add_argument("--preset", choices=sorted(PRESETS), default=None, help="hazır eksen seçimi")
    parser.add_argument("--speeds", default=None, help="rüzgâr hızları kt, virgülle (ör. 0,10,20,30,40)")
    parser.add_argument("--directions", default=None, help="rüzgâr yönleri °, virgülle")
    parser.add_argument("--mass-fractions", default=None, help="kütle kesirleri (0 boş … 1 MTOW, 1.2 aşırı yük)")
    parser.add_argument("--cg-offsets", default=None, help="CG ofsetleri m, virgülle")
    parser.add_argument("--failures", default=None, help="arıza türleri: none,engine,flap_gear,cg_shift,sensor_noise")
    parser.add_argument("--severities", default=None, help="arıza şiddetleri (0..1), virgülle")
    parser.add_argument("--phases", default="", help="başlangıç fazları (boş = tohumlu otomatik çizim)")
    parser.add_argument(
        "--mode",
        choices=("factorial", "weighted"),
        default="factorial",
        help=(
            "üretim modu: factorial (tam çarpım, varsayılan) | weighted "
            "(ağırlıklı örneklem; --count gerekir)"
        ),
    )
    parser.add_argument("--count", type=int, default=None, help="weighted modda örnek sayısı")
    parser.add_argument(
        "--weighted",
        type=int,
        default=None,
        metavar="N",
        help="kısayol: --mode weighted --count N",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="tohum (kimlik ön eki + otomatik faz/örneklem; varsayılan 42)",
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=MAX_FACTORIAL_ROWS,
        help=f"güvenlik sınırı: en çok satır (varsayılan {MAX_FACTORIAL_ROWS})",
    )
    parser.add_argument("--weights-file", default=None, help="eksen ağırlıkları JSON dosyası")
    args = parser.parse_args(argv)
    if args.max_rows < 1:
        parser.error("--max-rows en az 1 olmalı")
    if args.seed < 0:
        parser.error("--seed negatif olamaz")

    if args.check:
        path = Path(args.check)
        if not path.is_file():
            print(f"Hata: CSV bulunamadı: {path}")
            return 2
        try:
            text = path.read_text(encoding="utf-8-sig")
            result = parse_csv(text, default_seed=args.seed)
        except (OSError, ValueError, TypeError) as exc:
            print(f"Hata: {exc}")
            return 2
        print(
            f"CSV doğrulama: {result.total_rows} veri satırı · geçerli {len(result.rows)} · "
            f"hatalı {len(result.errors)}"
        )
        for err in result.errors[:20]:
            print(f"  satır {err['row']} ({err.get('scenario_id') or '-'}): " + "; ".join(err["errors"]))
        if len(result.errors) > 20:
            print(f"  … ve {len(result.errors) - 20} hatalı satır daha")
        return 0 if result.ok else 1

    mode = args.mode
    count = args.count
    if args.weighted is not None:
        if count is not None and count != args.weighted:
            parser.error("--weighted ile --count farklı verilemez (aynı değeri kullanın)")
        mode = "weighted"
        count = args.weighted

    try:
        axes: dict[str, Any] = dict(PRESETS[args.preset]) if args.preset else dict(DEFAULT_AXES)
        if args.speeds is not None:
            axes["speeds_kt"] = [float(x.replace(",", ".")) for x in _csv_list(args.speeds)]
        if args.directions is not None:
            axes["directions_deg"] = [float(x.replace(",", ".")) for x in _csv_list(args.directions)]
        if args.mass_fractions is not None:
            axes["mass_fractions"] = [
                float(x.replace(",", ".")) for x in _csv_list(args.mass_fractions)
            ]
        if args.cg_offsets is not None:
            axes["cg_offsets_m"] = [float(x.replace(",", ".")) for x in _csv_list(args.cg_offsets)]
        if args.failures is not None:
            axes["failure_types"] = _csv_list(args.failures)
        if args.severities is not None:
            axes["severities"] = [float(x.replace(",", ".")) for x in _csv_list(args.severities)]
        if args.phases:
            axes["onset_phases"] = _csv_list(args.phases)
        elif args.phases == "":
            axes["onset_phases"] = None
        weights = None
        if args.weights_file:
            weights = json.loads(Path(args.weights_file).read_text(encoding="utf-8"))
        estimate = count_combinations(axes, mode=mode, count=count)
        rows = generate_batch(
            axes, mode=mode, count=count, seed=args.seed,
            weights=weights, max_rows=args.max_rows,
        )
    except (ValueError, TypeError, OSError) as exc:
        print(f"Hata: {exc}")
        return 2
    total_prob = sum(r.probability or 0.0 for r in rows)
    print(
        f"Senaryo partisi: mod={mode} · satır={len(rows)} (tahmin {estimate['total']}) · "
        f"seed={args.seed} · olasılık toplamı={total_prob:.6g}"
    )
    print(
        f"  kırılım: hız {estimate['breakdown']['speeds']} × yön {estimate['breakdown']['directions']} × "
        f"kütle {estimate['breakdown']['mass']} × CG {estimate['breakdown']['cg']} × arıza-çeşidi "
        f"{estimate['breakdown']['failure_variants']} · şiddet {estimate['breakdown']['severities']} · "
        f"faz {estimate['breakdown']['onset_phases'] or 'otomatik'}"
    )
    if rows:
        first = rows[0].scenario
        print(
            f"  ilk satır: {first['scenario_id']} · hız {first['wind']['speed_kt']} kt yön "
            f"{first['wind']['direction_deg']}° · kütle {first['mass_kg']} kg · arıza "
            f"{first['failure']['type']}"
        )
    if args.out:
        out = Path(args.out)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(csv_bytes(rows))
        except OSError as exc:
            print(f"Hata: {exc}")
            return 2
        print(f"  yazıldı: {out} ({len(rows)} satır, UTF-8 BOM'lu)")
    else:
        print("Uyarı: dosya yazılmadı (--out verin)")
    return 0


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
