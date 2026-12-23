"""W11 — tam uçak aerodinamik modeli (AeroSandbox 4.2.10: AeroBuildup).

Plan ``docs/w11_plan.md`` §2.1: ``estimate_aircraft_aero`` bir ``aircraft_def``
tanımından (``AircraftDefinition`` ya da sözlük; v1.1 blokları + v1.2
``topology`` / ``control_surfaces`` / ``mass_balance`` düz sözlük olarak okunur)
tam uçak aerodinamiğini çıkarır. Kullanılan **gerçek** AeroSandbox araçları:

* ``AeroBuildup`` + ``run_with_stability_derivatives`` — kararlılık türevleri
  (``CLa, CDa, Cma, CYb, Clb, Cnb, Clp, Cmq, Cnr, Cyp, Cnp, Cyr``, ``x_np``) ve
  ``CL0/CD0/Cm0`` referans çalışma noktasında (α=0, β=0, Mach varsayılan 0.30),
* gövde ``Fuselage`` / ``FuselageXSec`` (``fuselage.sections`` ya da türetilmiş
  zarf), çok istasyonlu ``Wing`` / ``WingXSec`` (``planform.stations`` ya da
  ``geometry`` + ``morph_genes`` fallback), kuyruk / V-kuyruk / canard / tandem
  / kutu kanat / uçan kanat temsilleri,
* ``ControlSurface`` + kanal → fiziksel yüzey karışımı (``fcs_mixer`` varsa
  onun ``layout_mixer`` sözleşmesi; yoksa aynı yapıda yerel yedek) ve sanal
  kanal (``elevator`` / ``aileron`` / ``rudder``) başına derece başına türevler
  (AeroBuildup kontrol yüzeyi etkisi δ=0 komşuluğunda doğrusaldır; tek yönlü
  ileri fark, h = min(1°, 0.25·δ_max)),
* ``KulfanAirfoil`` (CST 8+8; ``airframe.kulfan`` üzerinden; ``naca4`` nesnesi
  ve ad dizgeleri de desteklenir),
* ``LiftingLine`` (hızlı, kaba α taraması: CLmax / stall açısı; izole kanat),
* ``VortexLatticeMethod`` (izole kanat CL'sinin AeroBuildup kanat CL'sine
  çapraz kontrolü).

Koordinat sözleşmesi (plan §1)
-------------------------------
Genom v2 gövde ekseni: **x ileri, y sağa, z yukarı**; ``le_x_m`` kanat kök
hücum kenarına göre (x=0 kök LE; geriye süpürme → uçta **negatif**
``le_x_m``). AeroSandbox x-ekseni **geriye** pozitiftir: ``asb_x = -x_body``.
Dönüşüm tek yerde, ``_body_to_asb`` içindedir. ASB orijini (x=0) kanat kök
LE'sidir; gövde burnu ``-0.34·L``, kuyruk ucu ``+0.66·L`` (kanat kök LE'si
gövde boyunun %34'ünde, morphology oranı). ``tails.arm_m`` CG'den kuyruk
AÇ'ına pozitif mesafedir (ASB x'te ``x_cg + arm_m``).

Geriye uyum notu: ``planform.stations[].le_x_m`` değerleri ``geometry.sweep_deg``
ile işaretçe çelişirse (ör. ``sweep_deg=+40`` iken uçta ``le_x_m=+2.7`` —
x-geriye-pozitif yazılmış örnekler) modül bunu **uyarıyla** x-geriye-pozitif
kabul eder (``le_x_sign_convention = "compat_aft_positive"``); plan kuralına
uyan tanımlarda (uçta negatif ``le_x_m``) dönüşüm ``asb_x = -(le_x - le_x_kök)``
şeklindedir ve uyarı üretilmez.

İşaret sözleşmesi (``fcs_mixer`` ile uyumlu)
--------------------------------------------
* Sanal kanal komutları: ``elevator > 0`` **burun-aşağı**, ``aileron > 0``
  **sağa yatış** (roll right), ``rudder > 0`` **burnu sağa** (yaw right).
* Fiziksel yüzey pozitifi: yatay yüzeylerde firar kenarı **aşağı** (TE-down);
  dikey dümende TE sola (burun sağa); V-kuyruk panellerinde TE-down.
* Beklenen türev işaretleri: konvansiyonel / uçan kanat / V-kuyruk için
  ``dCL/dδe > 0``, ``dCm/dδe < 0``, ``dCl/dδa > 0``, ``dCn/dδr > 0``.
  Canard düzeninde burun-aşağı komutu canard'ı TE-yukarı kaldırdığından
  ``dCL/dδe < 0`` (ve ``dCm/dδe < 0``) olur — fiziksel canard davranışı.
* Kararlılık türevleri (``CLa, Cma, Clb, ...``) **radyan** başına,
  ``*_per_deg`` kopyaları derece başına; kontrol türevleri ``*_ddelta_deg``
  **derece girdi** başına; kontrol yüzeyi δ_max/momentler CG'ye (``x_cg_m``)
  göredir. ``Cyp/Cnp/Cyr`` AeroBuildup'ta ``CYp/CYp/CYr`` adıyla döner (aynı
  değerler her iki adla raporlanır).

Dürüst sınırlar
---------------
AeroBuildup yarı ampirik bir yöntemdir (NeuralFoil 2B + indüklenmiş direnç +
gövde sürtünme/moment korelasyonları): tam uçak türevleri stok JSBSim
tablolarından kat kat farklı çıkabilir (plan §2.1 notu). Modül mutlak doğruluk
değil, geometriye duyarlı, deterministik bir türev/tablo seti üretir.
``LiftingLine`` taraması kaba ızgaralıdır (±%3 CLmax, ±2° stall); VLM
ince-taşıyıcı yüzey olduğundan kamberli profillerde kamber kaldırmasının bir
kısmını kaçırır (``rel_diff`` sistematik negatif olabilir). ``winglet.toe_deg``
aerodinamik modele girmez (yalnız özet); ``speedbrake`` / ``flap`` / ``tvc``
kanalları sanal kanal setinde yoktur (itki vektörü W12).

Determinizm: rastgelelik yoktur; aynı tanım + parametreler için çıktı
(``timing_s`` hariç) birebir aynıdır. Süreç-içi ``lru_cache`` (kanonik JSON
anahtarı) tekrar çağrıları hızlandırır; ``clear_aero_cache()`` temizler.

Uygulama notları
----------------
* Tailless düzenler (``flying_wing``/``tailless``/``bwb``/``lifting_body``):
  yatay kuyruk/canard çizilmez; ``fuselage`` bloğu yoksa gövde eklenmez (uçan
  kanat gövdesiz modellenir); ``tails.vstab_area_m2 > 0`` verilirse tek dikey
  fin eklenir (yaw otoritesi için).
* V-kuyruk: AeroSandbox sol tarafa (y<0) uzanan eğik finin yerel çerçevesini
  aynalar; fiziksel TE-down sol fin için ASB negatif, sağ fin için ASB pozitif
  sapmadır (ölçümle doğrulandı). ``elevator`` her iki paneli ortak, ``rudder``
  diferansiyel sürer.
* ``fcs_mixer`` v_tail varsayılan yüzey seti yalnız 2 ruddervator içerir
  (aileron kanalı boş); aero modeli bu durumda kanat aileronlarını
  (``aileron_left``/``aileron_right``) ekler ve uyarı verir.
* Kontrol yüzeyi türevleri δ=0'dan ileri farkla (h = min(1°, 0.25·δ_max))
  ölçülür: AeroBuildup'ın NeuralFoil hinge modeli |δ| ≤ birkaç derecede
  doğrusal ve simetriktir; beklenen işaret tutmazsa (ör. ters mix) uyarı
  üretilir. Yeni bir AeroBuildup çağrısı gerektirmeyen yanal α×β tablosu
  (``grid.lateral_2d``) ve δ çapa interpolasyonu (5 çapa, ikinci derece
  Lagrange) süre hedefini (~0.5–0.8 s) korumak içindir; doğruluk sınırları
  ``grid.elevator.method`` alanında yazılıdır.
"""

from __future__ import annotations

import copy
import json
import math
import numbers
import re
import time
import warnings as _pywarnings
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import pairwise
from typing import Any

import numpy as np

from . import kulfan as _kulfan

__all__ = [
    "AERO_MODEL_VERSION",
    "CL_TRIM_TARGET",
    "DEFAULT_ALPHA_DEG",
    "DEFAULT_BETA_DEG",
    "DEFAULT_DELTA_DEG",
    "DEFAULT_MACH",
    "VREF_STALL_FACTOR",
    "aero_cache_info",
    "build_asb_airplane",
    "clear_aero_cache",
    "estimate_aircraft_aero",
]

#: Sonuç sözlüğü şema sürümü (``result["model_version"]``).
AERO_MODEL_VERSION: str = "w11_aero_model/1.0"

#: Trim hedefi taşıma katsayısı (plan §2.1: "CL=0.4–0.5 ağırlık/kanat yüklemesiyle
#: tutarlı"; seyir/loiter için tipik 0.45 sabit alınır).
CL_TRIM_TARGET: float = 0.45

#: Varsayılan hücum açısı ızgarası (derece; −8…18, 14 nokta).
DEFAULT_ALPHA_DEG: tuple[float, ...] = tuple(float(v) for v in range(-8, 19, 2))

#: Varsayılan yan kayma ızgarası (derece; −10…10, 7 nokta).
DEFAULT_BETA_DEG: tuple[float, ...] = (
    -10.0, -6.6667, -3.3333, 0.0, 3.3333, 6.6667, 10.0,
)

#: Varsayılan elevator sapma ızgarası (derece; −20…20, 9 nokta).
DEFAULT_DELTA_DEG: tuple[float, ...] = tuple(float(v) for v in range(-20, 21, 5))

#: Varsayılan seyir Mach sayısı (``mach=None`` → 0.30; 3000 m'de ≈ 98.6 m/s).
DEFAULT_MACH: float = 0.30

#: Yaklaşma hızı çarpanı: V_ref = 1.3 · V_s → CL_approach = CL_max / 1.3².
VREF_STALL_FACTOR: float = 1.3

#: Kanat kök LE'sinin gövde boyu içindeki yeri (morphology ``_WING_ROOT_LE_FRACTION``).
_WING_ROOT_LE_FRACTION: float = 0.34

#: F-16 sınıfı gövde boyu / açıklık oranı (morphology: 15.03 m / 9.96 m).
_FUSE_LENGTH_OVER_SPAN: float = 15.03 / 9.96

#: Varsayılan (fallback) kanat dihedrali — morphology ``WING_DIHEDRAL_DEG``.
_FALLBACK_DIHEDRAL_DEG: float = 2.0

#: Geçerli topoloji düzenleri (plan §1.1 enum + geriye uyum "tailless").
_VALID_LAYOUTS: tuple[str, ...] = (
    "conventional", "flying_wing", "canard", "tandem", "v_tail", "bwb",
    "boxwing", "lifting_body", "tailless",
)
_TAILLESS_LAYOUTS: frozenset[str] = frozenset({"flying_wing", "tailless", "bwb"})

#: ``tails.kind`` → topoloji düzeni eşlemesi (``topology`` yoksa).
_TAIL_KIND_TO_LAYOUT: dict[str, str] = {
    "conventional": "conventional",
    "t_tail": "conventional",
    "three_surface": "conventional",
    "v_tail": "v_tail",
    "canard": "canard",
    "tailless": "flying_wing",
}

#: Kuyruk yüzeyi varsayılan oranları (morphology sabitleri).
_HSTAB_SPAN_FRACTION: float = 0.56
_HSTAB_TAPER: float = 0.55
_HSTAB_SWEEP_DEG: float = 30.0
_HSTAB_AREA_REF_FRACTION: float = 0.26
_HSTAB_VOLUME_REF: float = 0.72
_HSTAB_TAIL_END_FRAC: float = 0.985  # gövde boyu kesri (burundan)
_FIN_HEIGHT_FRAC: float = 0.185
_FIN_ROOT_CHORD_FRAC: float = 0.20
_FIN_TAPER: float = 0.42
_FIN_SWEEP_DEG: float = 34.3
_FIN_Z_ROOT_FRAC: float = 0.024  # morphology 0.36 m / 15.03 m
_FIN_AREA_REF: float = _FIN_HEIGHT_FRAC * _FIN_ROOT_CHORD_FRAC * (1.0 + _FIN_TAPER) / 2.0

#: Türetilmiş gövde kesit profili (x_frac, genişlik kesri, yükseklik kesri).
_DEFAULT_FUSE_XFRAC: tuple[float, ...] = (0.0, 0.06, 0.17, 0.29, 0.42, 0.58, 0.74, 0.89, 1.0)
_DEFAULT_FUSE_WFRAC: tuple[float, ...] = (0.04, 0.17, 0.37, 0.57, 0.72, 0.67, 0.56, 0.44, 0.12)
_DEFAULT_FUSE_HFRAC: tuple[float, ...] = (0.05, 0.20, 0.42, 0.64, 0.78, 0.72, 0.60, 0.45, 0.13)

#: Sanal kanal adları (sıra sabit).
_CHANNELS: tuple[str, ...] = ("elevator", "aileron", "rudder")

#: Yüzey türü → varsayılan monte bileşeni (şema enum'u ile uyumlu).
_DEFAULT_SURFACE_BY_KIND: dict[str, str] = {
    "elevator": "htail", "aileron": "wing", "elevon": "wing",
    "ruddervator": "vtail", "canard": "canard", "flaperon": "wing",
    "speedbrake": "wing", "flap": "wing", "rudder": "vtail", "tvc": "engine",
}

#: Kontrol yüzeyi geometri varsayılanları: kind → (span_frac, chord_frac).
_CS_GEOMETRY_DEFAULTS: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {
    "elevator": ((0.10, 0.90), (0.68, 1.00)),
    "aileron": ((0.55, 1.00), (0.72, 1.00)),
    "elevon": ((0.55, 1.00), (0.72, 1.00)),
    "rudder": ((0.15, 0.85), (0.65, 1.00)),
    "ruddervator": ((0.12, 0.85), (0.68, 1.00)),
    "canard": ((0.15, 0.85), (0.70, 1.00)),
    "flaperon": ((0.55, 1.00), (0.72, 1.00)),
    "flap": ((0.30, 0.85), (0.72, 1.00)),
    "speedbrake": ((0.30, 0.80), (0.65, 1.00)),
    "tvc": ((0.00, 0.00), (0.50, 1.00)),
}

#: Kontrol yüzeyi ölçek katsayısı varsayılanı (``geometry.control_surface_scale``).
_DEFAULT_CS_SCALE: float = 1.0

#: Varsayılan CG kesri (geometry.cg_fraction ve mass_balance.cg_fraction yoksa).
_DEFAULT_CG_FRACTION: float = 0.31

#: Trim aramasında Newton düzeltme toleransları (CL ve |Cm|) ve en çok adım.
_TRIM_TOL_CL: float = 0.01
_TRIM_TOL_CM: float = 0.01
_TRIM_MAX_EVALS: int = 3

#: LiftingLine kaba stall taraması: ilk üç hücum açısı ve uç uzatmaları (derece).
_LL_ALPHA_SEED: tuple[float, ...] = (12.0, 16.0, 20.0)
_LL_ALPHA_LOW: float = 8.0
_LL_ALPHA_HIGH: float = 24.0

#: VLM çapraz kontrol çözünürlüğü (kanat panel ızgarası).
_VLM_SPANWISE: int = 8
_VLM_CHORDWISE: int = 4

#: Varsayılan referans hız (m/s; VLM/izole kanat ölçümleri Mach'tan bağımsız).
_REF_VELOCITY_MS: float = 100.0
#: VLM crosscheck için trim yoksa kullanılan hücum açısı (derece).
_VLM_FALLBACK_ALPHA_DEG: float = 4.0
#: AeroBuildup kontrol yüzeyi ölçümünde varsayılan referans hız (m/s).
_AB_REF_VELOCITY_MS: float = 100.0

#: Sonuç sözlüğü tepe düzeyinde zorunlu anahtarlar (sözleşme, plan §2.1).
RESULT_KEYS: tuple[str, ...] = (
    "ok", "aircraft_id", "layout", "timing_s", "reference", "geometry_summary",
    "stability", "control", "grid", "vlm_crosscheck", "warnings",
)

# =============================================================================
# 1) Sayısal yardımcılar
# =============================================================================


def _require_aerosandbox() -> Any:
    """AeroSandbox'ı tembel import eder; yoksa Türkçe ``ImportError`` fırlatır."""
    try:
        import aerosandbox as asb
    except ImportError as exc:  # pragma: no cover — sim extra'sı kurulu venv'de test edilir
        raise ImportError(
            "W11 tam uçak aero modeli için aerosandbox gerekli: pip install '.[sim]'"
        ) from exc
    return asb


def _is_number(value: Any) -> bool:
    """Bool olmayan sonlu gerçek sayı mı?"""
    if isinstance(value, (bool, np.bool_)):
        return False
    if not isinstance(value, numbers.Real):
        return False
    return math.isfinite(float(value))


def _as_float(value: Any, where: str) -> float:
    """Sonlu gerçek sayıyı ``float`` yapar; değilse Türkçe ``ValueError``."""
    if not _is_number(value):
        raise ValueError(f"{where} sonlu sayısal olmalı: {value!r}")
    return float(value)


def _opt_float(
    mapping: dict[str, Any],
    key: str,
    where: str,
    *,
    default: float | None = None,
    lo: float | None = None,
    hi: float | None = None,
    lo_open: bool = False,
    hi_open: bool = False,
) -> float | None:
    """Sözlükten opsiyonel sayıyı aralık denetimiyle okur (yoksa ``default``)."""
    if key not in mapping or mapping[key] is None:
        return default
    value = _as_float(mapping[key], f"{where}.{key}")
    if lo is not None:
        bad = value <= lo if lo_open else value < lo
        if bad:
            raise ValueError(f"{where}.{key} alt sınırı ihlal ediyor: {value}")
    if hi is not None:
        bad = value >= hi if hi_open else value > hi
        if bad:
            raise ValueError(f"{where}.{key} üst sınırı ihlal ediyor: {value}")
    return value


def _scalar(value: Any) -> float:
    """AeroSandbox çıktısındaki 0-boyutlu diziyi/floatı Python floatına çevirir."""
    return float(np.asarray(value, dtype=float).reshape(-1)[0])


def _arr(value: Any) -> np.ndarray:
    """AeroSandbox dizi çıktısını düz ``float`` numpy dizisine çevirir."""
    return np.asarray(value, dtype=float).reshape(-1)


def _trapz(y: np.ndarray, x: np.ndarray) -> float:
    """Klasik yamuk integrali (numpy sürümünden bağımsız)."""
    return float(np.sum(0.5 * (y[1:] + y[:-1]) * np.diff(x)))


def _finite_or_none(value: Any) -> float | None:
    """Sonluysa ``float``, değilse ``None`` (sonuçlarda NaN taşınmaz)."""
    try:
        number = float(np.asarray(value, dtype=float).reshape(-1)[0])
    except (TypeError, ValueError, IndexError):  # pragma: no cover — savunmacı
        return None
    return number if math.isfinite(number) else None


def _clean_list(values: Any) -> list[float | None]:
    """Dizi elemanlarını sonlu ``float`` / ``None`` listesine çevirir."""
    out: list[float | None] = []
    for item in np.asarray(values, dtype=float).reshape(-1):
        out.append(float(item) if math.isfinite(float(item)) else None)
    return out


def _json_default(obj: Any) -> Any:
    """Kanonik JSON anahtarı için sayısal olmayan tipleri güvenle serileştirir."""
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return str(obj)


def _canonical_json(payload: Any) -> str:
    """Sözlüğü deterministik JSON anahtarına çevirir (anahtar sırası sabit)."""
    return json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=_json_default
    )


# =============================================================================
# 2) Tanım normalizasyonu ve düzen çözümü
# =============================================================================


def _normalize_definition(definition: Any) -> dict[str, Any]:
    """``AircraftDefinition`` ya da sözlüğü düz sözlüğe çevirir ve temel alanları doğrular.

    v1.2 blokları ``to_dict()`` çıktısında (alan ya da ``extra``) yer alır;
    eksikse nesne niteliği / ``extra`` üzerinden güvenle okunur.

    Raises:
        ValueError: Tanım türü, ``geometry`` zorunlu alanları ya da opsiyonel
            blok tipleri geçersizse (Türkçe mesaj).
    """
    data: Any
    if isinstance(definition, dict):
        data = copy.deepcopy(definition)
    else:
        to_dict = getattr(definition, "to_dict", None)
        if not callable(to_dict):
            raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
                "tanım AircraftDefinition ya da dict olmalı; "
                f"gelen: {type(definition).__name__}"
            )
        try:
            data = to_dict()
        except Exception as exc:  # pragma: no cover — bozuk tanım nesnesi
            raise ValueError(f"tanım sözlüğe çevrilemedi: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("to_dict() sözlük döndürmedi")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
        data = copy.deepcopy(data)
        for block in ("topology", "control_surfaces", "morphing", "mass_balance"):
            if block not in data:
                value = getattr(definition, block, None)
                if value is None and isinstance(getattr(definition, "extra", None), dict):
                    value = definition.extra.get(block)
                if value is not None:
                    data[block] = copy.deepcopy(value)
    if not isinstance(data, dict):
        raise ValueError("tanım sözlük olmalı")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError

    geometry = data.get("geometry")
    if not isinstance(geometry, dict):
        raise ValueError("tanımda 'geometry' sözlüğü yok (aircraft_def v1.1+)")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
    for key in ("wingspan_m", "wing_area_m2"):
        value = _as_float(geometry.get(key), f"geometry.{key}")
        if value <= 0.0:
            raise ValueError(f"geometry.{key} pozitif olmalı: {value}")
    sweep = _opt_float(geometry, "sweep_deg", "geometry", default=0.0)
    tail_v = _opt_float(geometry, "tail_volume_ratio", "geometry", default=0.0, lo=0.0)
    _opt_float(geometry, "cg_fraction", "geometry", lo=0.0, hi=1.0)
    _opt_float(geometry, "control_surface_scale", "geometry", lo=0.0, lo_open=True)
    _opt_float(geometry, "gear_height_m", "geometry", lo=0.0, lo_open=True)
    if sweep is None or tail_v is None:  # pragma: no cover — _opt_float default döndürür
        raise ValueError("geometry.sweep_deg / tail_volume_ratio okunamadı")

    mass = data.get("mass")
    if mass is not None:
        if not isinstance(mass, dict):
            raise ValueError(f"mass sözlük olmalı; gelen: {type(mass).__name__}")
        for key in ("empty_kg", "mtow_kg"):
            if mass.get(key) is not None:
                value = _as_float(mass[key], f"mass.{key}")
                if value <= 0.0:
                    raise ValueError(f"mass.{key} pozitif olmalı: {value}")
        if (
            mass.get("empty_kg") is not None
            and mass.get("mtow_kg") is not None
            and float(mass["empty_kg"]) > float(mass["mtow_kg"])
        ):
            raise ValueError(
                f"mass.empty_kg mtow_kg'den büyük olamaz: {mass['empty_kg']} > {mass['mtow_kg']}"
            )

    for block in ("planform", "tails", "fuselage", "topology", "mass_balance", "morphing"):
        value = data.get(block)
        if value is not None and not isinstance(value, dict):
            raise ValueError(f"{block} sözlük ya da None olmalı; gelen: {type(value).__name__}")
    cs = data.get("control_surfaces")
    if cs is not None and not isinstance(cs, list):
        raise ValueError(
            f"control_surfaces liste ya da None olmalı; gelen: {type(cs).__name__}"
        )

    topology = data.get("topology")
    if isinstance(topology, dict) and topology.get("layout") is not None:
        layout = str(topology.get("layout")).strip().lower()
        if layout not in _VALID_LAYOUTS:
            raise ValueError(
                f"topology.layout geçersiz: {topology.get('layout')!r}; geçerli: {_VALID_LAYOUTS}"
            )
    tails = data.get("tails")
    if isinstance(tails, dict) and tails.get("kind") is not None:
        kind = str(tails.get("kind")).strip().lower()
        if kind not in _TAIL_KIND_TO_LAYOUT:
            raise ValueError(
                f"tails.kind geçersiz: {tails.get('kind')!r}; "
                f"geçerli: {tuple(_TAIL_KIND_TO_LAYOUT)}"
            )
    mb = data.get("mass_balance")
    if isinstance(mb, dict):
        _opt_float(mb, "cg_fraction", "mass_balance", lo=0.0, hi=1.0)
    return data


def _morph_genes(data: dict[str, Any]) -> Any:
    """``morph_genes`` sözlüğünden ``MorphGenes`` üretir (yoksa varsayılanlar)."""
    from .morphology import MORPH_GENE_KEYS, MorphGenes

    raw = data.get("morph_genes")
    if raw is None:
        return MorphGenes()
    if not isinstance(raw, dict):
        raise ValueError(f"morph_genes sözlük ya da None olmalı: {type(raw).__name__}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
    unknown = sorted(str(k) for k in raw if k not in MORPH_GENE_KEYS)
    if unknown:
        raise ValueError(f"morph_genes bilinmeyen anahtar: {unknown}; geçerli: {MORPH_GENE_KEYS}")
    values = {k: _as_float(v, f"morph_genes.{k}") for k, v in raw.items()}
    try:
        return MorphGenes(**values)
    except ValueError as exc:
        raise ValueError(f"morph_genes geçersiz: {exc}") from exc


def _resolve_layout(data: dict[str, Any]) -> tuple[str, str]:
    """(layout, tail_kind) çözümü; ``topology.layout`` önceliklidir."""
    topology = data.get("topology") or {}
    tails = data.get("tails") or {}
    tail_kind = str(tails.get("kind")).strip().lower() if tails.get("kind") is not None else None
    layout = str(topology.get("layout")).strip().lower() if topology.get("layout") else None
    if layout is None:
        layout = _TAIL_KIND_TO_LAYOUT.get(tail_kind or "conventional", "conventional")
    if tail_kind is None:
        if layout in _TAILLESS_LAYOUTS or layout == "lifting_body":
            tail_kind = "tailless"
        elif layout == "v_tail":
            tail_kind = "v_tail"
        elif layout == "canard":
            tail_kind = "canard"
        else:
            tail_kind = "conventional"
    return layout, tail_kind


# =============================================================================
# 3) Profil çözümü (naca4 nesnesi / Kulfan CST nesnesi / ad dizgesi)
# =============================================================================

#: Profil önbelleği: kanonik anahtar → (asb profil nesnesi, özet sözlüğü).
_AIRFOIL_CACHE: dict[tuple[Any, ...], tuple[Any, dict[str, Any]]] = {}

_NACA4_NAME_RE = re.compile(r"^naca\s*[0-9]{4,5}$")


def _default_naca_from_genes(genes: Any) -> tuple[float, float, float]:
    """``MorphGenes`` → varsayılan NACA 4-haneli (m, p, t) üçlüsü."""
    return (float(genes.camber), float(genes.camber_pos), float(genes.thickness))


def _airfoil_from_spec(
    spec: Any, default_naca: tuple[float, float, float], where: str
) -> tuple[Any, dict[str, Any]]:
    """Profil tanımını (ad / ``naca4`` / ``kulfan`` / ``None``) gerçek ASB profiline çevirir.

    Returns:
        ``(profil, özet)``; özet ``{"name", "kind"}`` (+ Kulfan için
        ``max_thickness``, ``max_camber``) içerir.

    Raises:
        ValueError: Profil tanımı geçersiz ya da çözülemiyorsa (Türkçe mesaj).
    """
    asb = _require_aerosandbox()
    key: tuple[Any, ...]
    if spec is None:
        m, p, t = (float(v) for v in default_naca)
        spec = {"kind": "naca4", "m": m, "p": p, "t": t}
    if isinstance(spec, str):
        text = spec.strip()
        if not text:
            raise ValueError(f"{where}: profil adı boş olamaz")
        preset = _kulfan.resolve_kulfan_preset(text)
        if preset is not None:
            spec = {k: v for k, v in preset.items() if k != "description"}
        else:
            key = ("str", text.lower())
            cached = _AIRFOIL_CACHE.get(key)
            if cached is not None:
                return cached
            low = text.lower()
            if _NACA4_NAME_RE.match(low):
                digits = re.sub(r"[^0-9]", "", low)
                name = f"naca{digits}"
                try:
                    with _pywarnings.catch_warnings():
                        _pywarnings.simplefilter("ignore")
                        af = asb.Airfoil(name)
                except Exception as exc:
                    raise ValueError(f"{where}: NACA profili çözülemedi: {spec!r} ({exc})") from exc
                kind = "naca4" if len(digits) == 4 else "naca5"
                info = {"name": name, "kind": kind}
            else:
                try:
                    with _pywarnings.catch_warnings():
                        _pywarnings.simplefilter("ignore")
                        af = asb.Airfoil(name=text)
                except Exception as exc:
                    raise ValueError(f"{where}: profil çözülemedi: {spec!r} ({exc})") from exc
                if af.coordinates is None or len(af.coordinates) == 0:
                    raise ValueError(f"{where}: profil çözülemedi (boş koordinat): {spec!r}")
                info = {"name": str(af.name or text), "kind": "database"}
            _AIRFOIL_CACHE[key] = (af, info)
            return af, dict(info)
    if not isinstance(spec, dict):
        raise ValueError(  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
            f"{where}: airfoil ad dizgesi ya da nesne olmalı; gelen: {type(spec).__name__}"
        )
    kind_raw = spec.get("kind")
    if not isinstance(kind_raw, str) or not kind_raw.strip():
        raise ValueError(f"{where}.kind zorunlu ('naca4' | 'kulfan'): {kind_raw!r}")
    kind = kind_raw.strip().lower()
    if kind == "naca4":
        m = _as_float(spec.get("m"), f"{where}.m")
        p = _as_float(spec.get("p"), f"{where}.p")
        t = _as_float(spec.get("t"), f"{where}.t")
        if not 0.0 <= m <= 0.09:
            raise ValueError(f"{where}.m [0, 0.09] aralığında olmalı: {m}")
        if not 0.2 <= p <= 0.6:
            raise ValueError(f"{where}.p [0.2, 0.6] aralığında olmalı: {p}")
        if not 0.05 <= t <= 0.2:
            raise ValueError(f"{where}.t [0.05, 0.2] aralığında olmalı: {t}")
        key = ("naca4", round(m, 6), round(p, 6), round(t, 6))
        cached = _AIRFOIL_CACHE.get(key)
        if cached is not None:
            return cached
        from .morphology import airfoil_name, naca4_coordinates

        coords = naca4_coordinates(m, p, t)
        name = airfoil_name(m, p, t)
        af = asb.Airfoil(name=name.replace(" ", ""), coordinates=coords)
        info = {"name": name, "kind": "naca4", "m": m, "p": p, "t": t}
        _AIRFOIL_CACHE[key] = (af, info)
        return af, dict(info)
    if kind == "kulfan":
        upper = spec.get("upper")
        lower = spec.get("lower")
        te = spec.get("trailing_edge_thickness", 0.0)
        if te is None:
            te = 0.0
        name_raw = spec.get("name")
        name = str(name_raw).strip() if isinstance(name_raw, str) and name_raw.strip() else ""
        up_list = list(upper) if isinstance(upper, (list, tuple, np.ndarray)) else upper
        lo_list = list(lower) if isinstance(lower, (list, tuple, np.ndarray)) else lower
        if not name:
            name = "kulfan_custom"
        try:
            te_f = _as_float(te, f"{where}.trailing_edge_thickness")
            af = _kulfan.kulfan_airfoil(up_list, lo_list, te_f, name)
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from exc
        key = (
            "kulfan",
            tuple(round(float(v), 8) for v in np.asarray(af.upper_weights).reshape(-1)),
            tuple(round(float(v), 8) for v in np.asarray(af.lower_weights).reshape(-1)),
            round(float(af.TE_thickness), 8),
            str(name),
        )
        info = {
            "name": str(name),
            "kind": "kulfan",
            "max_thickness": round(float(af.max_thickness()), 5),
            "max_camber": round(float(af.max_camber()), 5),
            "trailing_edge_thickness": round(float(af.TE_thickness), 6),
        }
        _AIRFOIL_CACHE[key] = (af, info)
        return af, dict(info)
    raise ValueError(f"{where}.kind bilinmeyen: {kind_raw!r} (geçerli: 'naca4', 'kulfan')")


# =============================================================================
# 4) Geometri kurucuları
# =============================================================================


@dataclass
class _Surface:
    """Tek taşıyıcı yüzey (kanat / kuyruk / fin / canard ...) kaydı."""

    name: str
    group: str
    wing: Any
    segments: list[tuple[float, float]]
    summary: dict[str, Any]
    symmetric: bool


@dataclass
class _Bundle:
    """Geometri + kontrol planı demeti (``_estimate_cached`` ve ``build_asb_airplane``)."""

    airplane: Any
    wing_only_airplane: Any
    reference: dict[str, Any]
    geometry_summary: dict[str, Any]
    layout: str
    aircraft_id: str
    warnings: list[str] = field(default_factory=list)
    surfaces: dict[str, _Surface] = field(default_factory=dict)
    control: dict[str, Any] = field(default_factory=dict)
    x_cg_asb: float = 0.0
    mac: float = 1.0
    area_ref: float = 1.0
    span_ref: float = 1.0
    mtow_kg: float | None = None
    cs_names: list[str] = field(default_factory=list)


def _body_to_asb(x_body: float, y: float, z: float) -> list[float]:
    """Genom v2 gövde ekseni → AeroSandbox noktası (**tek dönüşüm noktası**).

    Gövde: x ileri (+), y sağa (+), z yukarı (+). AeroSandbox: x geriye (+),
    y sağa (+), z yukarı (+) → ``asb_x = -x_body``.
    """
    return [-float(x_body), float(y), float(z)]


def _surface_metrics(area: float, span: float, taper: float) -> dict[str, float]:
    """Trapez kanadın (alan, açıklık, taper) → kök/uç kord, MAC, y_MAC, yarım açıklık."""
    if area <= 0.0 or span <= 0.0 or taper <= 0.0:
        raise ValueError(f"yüzey ölçüleri pozitif olmalı: alan={area}, açıklık={span}, taper={taper}")
    root_chord = 2.0 * area / (span * (1.0 + taper))
    tip_chord = root_chord * taper
    mac = (2.0 / 3.0) * root_chord * (1.0 + taper + taper**2) / (1.0 + taper)
    y_mac = (span / 6.0) * (1.0 + 2.0 * taper) / (1.0 + taper)
    return {
        "root_chord_m": root_chord, "tip_chord_m": tip_chord, "mac_m": mac,
        "y_mac_m": y_mac, "half_span_m": span / 2.0,
    }


def _validate_winglet(raw: Any, warnings: list[str]) -> dict[str, Any] | None:
    """``planform.winglet`` bloğunu doğrular; boş/``None`` ise ``None``."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"planform.winglet sözlük ya da None olmalı: {type(raw).__name__}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
    if not raw:
        return None
    wl = {
        "height_m": _opt_float(raw, "height_m", "planform.winglet", default=0.0, lo=0.0, hi=3.0),
        "cant_deg": _opt_float(raw, "cant_deg", "planform.winglet", default=0.0, lo=0.0, hi=90.0),
        "toe_deg": _opt_float(raw, "toe_deg", "planform.winglet", default=0.0, lo=-15.0, hi=15.0),
        "sweep_deg": _opt_float(
            raw, "sweep_deg", "planform.winglet", default=45.0, lo=-10.0, hi=60.0
        ),
    }
    if wl["height_m"] <= 0.0:
        return {"height_m": 0.0, "cant_deg": wl["cant_deg"], "toe_deg": wl["toe_deg"],
                "sweep_deg": wl["sweep_deg"], "applied": False}
    if abs(wl["toe_deg"]) > 1e-9:
        warnings.append("planform.winglet.toe_deg aerodinamik modele uygulanmaz (yalnız özet)")
    return {
        "height_m": wl["height_m"], "cant_deg": wl["cant_deg"], "toe_deg": wl["toe_deg"],
        "sweep_deg": wl["sweep_deg"], "applied": True,
    }


def _wing_from_stations(
    name: str,
    stations: list[Any],
    b_ref: float,
    dihedral_deg: float,
    default_naca: tuple[float, float, float],
    winglet_fields: Any,
    sweep_declared: float | None,
    warnings: list[str],
) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """``planform.stations`` → çok istasyonlu ``Wing`` + özet + metrikler."""
    asb = _require_aerosandbox()
    where = "planform.stations"
    if not isinstance(stations, list) or len(stations) < 2:
        raise ValueError(f"{where} en az 2 istasyon içeren liste olmalı")
    parsed: list[dict[str, Any]] = []
    for i, st in enumerate(stations):
        w = f"{where}[{i}]"
        if not isinstance(st, dict):
            raise ValueError(f"{w} sözlük olmalı; gelen: {type(st).__name__}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
        yf = _as_float(st.get("y_frac"), f"{w}.y_frac")
        if not 0.0 <= yf <= 1.0:
            raise ValueError(f"{w}.y_frac [0, 1] aralığında olmalı: {yf}")
        chord = _as_float(st.get("chord_m"), f"{w}.chord_m")
        if chord <= 0.0:
            raise ValueError(f"{w}.chord_m pozitif olmalı: {chord}")
        le_x = _opt_float(st, "le_x_m", w, default=0.0)
        z_m = _opt_float(st, "z_m", w, default=None)
        twist = _opt_float(st, "twist_deg", w, default=0.0)
        parsed.append({
            "y_frac": yf, "chord_m": chord, "le_x_m": float(le_x), "z_m": z_m,
            "twist_deg": float(twist), "airfoil": st.get("airfoil"),
            "where_airfoil": f"{w}.airfoil", "where": w,
        })
    parsed.sort(key=lambda item: item["y_frac"])
    for a, b in pairwise(parsed):
        if b["y_frac"] - a["y_frac"] <= 1e-9:
            raise ValueError(f"{where}: y_frac tekrar ediyor ({a['y_frac']})")
    if parsed[0]["y_frac"] > 0.02 or parsed[-1]["y_frac"] < 0.98:
        raise ValueError(
            f"{where} kökten (y_frac≈0) uca (y_frac≈1) uzanmalı; "
            f"gelen aralık: [{parsed[0]['y_frac']}, {parsed[-1]['y_frac']}]"
        )
    half = b_ref / 2.0
    le_root = parsed[0]["le_x_m"]
    le_tip = parsed[-1]["le_x_m"]
    y_tip = (parsed[-1]["y_frac"] - parsed[0]["y_frac"]) * half
    le_sign = 1.0
    convention = "body_x_forward"
    implied = math.degrees(math.atan2(-(le_tip - le_root), y_tip)) if y_tip > 1e-9 else 0.0
    if (
        sweep_declared is not None
        and abs(sweep_declared) > 5.0
        and abs(implied) > 5.0
        and implied * sweep_declared < 0.0
    ):
        le_sign = -1.0
        convention = "compat_aft_positive"
        warnings.append(
            "planform.stations[].le_x_m ile geometry.sweep_deg işaretçe çelişiyor "
            f"(istasyonlardan ok ok={implied:+.1f}°, sweep_deg={sweep_declared:+.1f}°); "
            "le_x_m x-geriye-pozitif kabul edildi (plan kuralı: x ileri +, geriye süpürme → "
            "uçta negatif le_x_m)"
        )
        implied = -implied
    explicit_z = any(p["z_m"] is not None and abs(p["z_m"]) > 1e-9 for p in parsed)
    tan_dih = math.tan(math.radians(dihedral_deg))
    xsecs: list[Any] = []
    station_summaries: list[dict[str, Any]] = []
    airfoils: list[dict[str, Any]] = []
    ys: list[float] = []
    xs: list[float] = []
    cs: list[float] = []
    zs: list[float] = []
    for p in parsed:
        y = p["y_frac"] * half
        z = float(p["z_m"]) if explicit_z else tan_dih * y
        if explicit_z and p["z_m"] is None:
            z = 0.0
        x_le_asb = -le_sign * (p["le_x_m"] - le_root)
        af, ainfo = _airfoil_from_spec(p["airfoil"], default_naca, p["where_airfoil"])
        xsecs.append(
            asb.WingXSec(
                xyz_le=[x_le_asb, y, z], chord=p["chord_m"], twist=p["twist_deg"], airfoil=af
            )
        )
        ys.append(y)
        xs.append(x_le_asb)
        cs.append(p["chord_m"])
        zs.append(z)
        if not any(a["name"] == ainfo["name"] and a["kind"] == ainfo["kind"] for a in airfoils):
            airfoils.append(ainfo)
        station_summaries.append({
            "y_frac": round(p["y_frac"], 6), "y_m": round(y, 5), "chord_m": p["chord_m"],
            "le_x_m": p["le_x_m"], "x_le_asb_m": round(x_le_asb, 5), "z_m": round(z, 5),
            "twist_deg": p["twist_deg"], "airfoil": ainfo,
        })
    y_arr = np.asarray(ys, dtype=float)
    c_arr = np.asarray(cs, dtype=float)
    x_arr = np.asarray(xs, dtype=float)
    z_arr = np.asarray(zs, dtype=float)
    grid_y = np.linspace(y_arr[0], y_arr[-1], 401)
    c_g = np.interp(grid_y, y_arr, c_arr)
    s_half = _trapz(c_g, grid_y)
    area_computed = 2.0 * s_half
    mac = 2.0 * _trapz(c_g * c_g, grid_y) / (2.0 * s_half)
    y_mac = _trapz(grid_y * c_g, grid_y) / s_half
    x_le_at_mac = float(np.interp(y_mac, y_arr, x_arr))
    z_le_at_mac = float(np.interp(y_mac, y_arr, z_arr))
    root_chord = float(c_arr[0])
    tip_chord = float(c_arr[-1])
    dihedral_effective = math.degrees(math.atan2(float(z_arr[-1] - z_arr[0]), max(float(y_arr[-1] - y_arr[0]), 1e-9)))
    sweep_effective = math.degrees(math.atan2(float(x_arr[-1] - x_arr[0]), max(float(y_arr[-1] - y_arr[0]), 1e-9)))

    winglet_summary: dict[str, Any] | None = None
    winglet_total_area = 0.0
    if isinstance(winglet_fields, dict) and winglet_fields.get("applied"):
        h = float(winglet_fields["height_m"])
        cant = math.radians(float(winglet_fields["cant_deg"]))
        sw = math.radians(float(winglet_fields["sweep_deg"]))
        x_t, y_t, z_t, c_t = float(x_arr[-1]), float(y_arr[-1]), float(z_arr[-1]), float(c_arr[-1])
        # Not: AeroSandbox her kesitin yerel çerçevesini komşu kesitle arasındaki
        # y/z farkından kurar; kanat ucuyla AYNI y/z'de ikinci bir kesit eklenirse
        # çerçeve NaN olur. Bu yüzden winglet kesitleri uçtan itibaren h'nin
        # %40 ve %100'ünde konumlanır (uç kesit → winglet ilk kesit ilk segmenttir).
        c_w1 = max(0.65 * c_t, 0.04)
        c_wtip = max(0.35 * c_t, 0.03)
        af_w, ainfo_w = _airfoil_from_spec(
            {"kind": "naca4", "m": 0.0, "p": 0.4, "t": 0.09}, default_naca, "planform.winglet"
        )
        if h * math.cos(cant) <= 1e-6 and h * math.sin(cant) <= 1e-6:  # pragma: no cover
            warnings.append("planform.winglet: height_m çok küçük; winglet eklenmedi")
        else:
            f1 = 0.40
            wl1_le = [
                x_t + 0.02 * c_t + math.tan(sw) * f1 * h,
                y_t + f1 * h * math.sin(cant),
                z_t + f1 * h * math.cos(cant),
            ]
            wl_tip_le = [
                x_t + 0.02 * c_t + math.tan(sw) * h,
                y_t + h * math.sin(cant),
                z_t + h * math.cos(cant),
            ]
            xsecs.append(asb.WingXSec(xyz_le=wl1_le, chord=c_w1, twist=0.0, airfoil=af_w))
            xsecs.append(asb.WingXSec(xyz_le=wl_tip_le, chord=c_wtip, twist=0.0, airfoil=af_w))
            c_base_eff = c_t + (c_w1 - c_t) * 0.5
            winglet_total_area = 2.0 * h * 0.5 * (c_base_eff + c_w1) * f1 + 2.0 * h * 0.5 * (
                c_w1 + c_wtip
            ) * (1.0 - f1)
            winglet_summary = {
                "height_m": h, "cant_deg": float(winglet_fields["cant_deg"]),
                "toe_deg": float(winglet_fields["toe_deg"]),
                "sweep_deg": float(winglet_fields["sweep_deg"]),
                "root_chord_m": round(c_w1, 5), "tip_chord_m": round(c_wtip, 5),
                "area_m2": round(winglet_total_area, 5),
                "airfoil": ainfo_w,
                "note": (
                    "toe_deg uygulanmaz; kanat referans alanı/açıklığı winglet'siz değerlerdir; "
                    "winglet kesitleri uçtan %40 ve %100 yükseklikte"
                ),
            }
    wing = asb.Wing(name=name, symmetric=True, xsecs=xsecs)
    summary = {
        "name": name, "source": "stations", "stations": station_summaries,
        "airfoils": airfoils, "airfoil_default": airfoils[0] if airfoils else None,
        "root_chord_m": round(root_chord, 5), "tip_chord_m": round(tip_chord, 5),
        "taper": round(tip_chord / root_chord, 5), "mac_m": round(mac, 5),
        "mac_y_m": round(y_mac, 5), "x_le_at_mac_asb_m": round(x_le_at_mac, 5),
        "z_le_at_mac_m": round(z_le_at_mac, 5),
        "area_computed_m2": round(area_computed, 5),
        "span_computed_m": round(2.0 * float(y_arr[-1]), 5),
        "sweep_effective_deg": round(sweep_effective, 3),
        "dihedral_effective_deg": round(dihedral_effective, 3),
        "dihedral_deg": dihedral_deg, "dihedral_source": "stations.z_m" if explicit_z else "dihedral_deg",
        "le_x_sign_convention": convention, "winglet": winglet_summary,
        "winglet_area_m2": round(winglet_total_area, 5),
        "n_xsecs": len(xsecs),
    }
    metrics = {
        "root_chord_m": root_chord, "tip_chord_m": tip_chord, "mac_m": mac,
        "y_mac_m": y_mac, "x_le_at_mac_asb": x_le_at_mac, "area_computed": area_computed,
        "sweep_effective_deg": sweep_effective, "dihedral_effective_deg": dihedral_effective,
        "airfoil_default": airfoils[0] if airfoils else None,
    }
    return wing, summary, metrics


def _wing_from_taper(
    name: str,
    *,
    area: float,
    span: float,
    taper: float,
    sweep_deg: float,
    x_le_root: float,
    z_root: float,
    dihedral_deg: float,
    twist_tip_deg: float,
    airfoil: tuple[Any, dict[str, Any]],
    n_xsecs: int = 2,
) -> tuple[Any, list[tuple[float, float]], dict[str, Any]]:
    """Trapez kanadı 2–5 istasyonlu ``Wing`` olarak kurar (fallback ve kuyruklar)."""
    asb = _require_aerosandbox()
    metrics = _surface_metrics(area, span, taper)
    af, ainfo = airfoil
    fracs = [i / (n_xsecs - 1) for i in range(n_xsecs)]
    tan_sw = math.tan(math.radians(sweep_deg))
    tan_dih = math.tan(math.radians(dihedral_deg))
    half = span / 2.0
    xsecs: list[Any] = []
    for yf in fracs:
        y = yf * half
        chord = metrics["root_chord_m"] + (metrics["tip_chord_m"] - metrics["root_chord_m"]) * yf
        xsecs.append(
            asb.WingXSec(
                xyz_le=[x_le_root + tan_sw * y, y, z_root + tan_dih * y],
                chord=chord, twist=twist_tip_deg * yf, airfoil=af,
            )
        )
    wing = asb.Wing(name=name, symmetric=True, xsecs=xsecs)
    segments = [(fracs[i], fracs[i + 1]) for i in range(n_xsecs - 1)]
    summary = {
        "name": name, "area_m2": round(area, 5), "span_m": round(span, 5),
        "taper": round(taper, 5), "root_chord_m": round(metrics["root_chord_m"], 5),
        "tip_chord_m": round(metrics["tip_chord_m"], 5), "mac_m": round(metrics["mac_m"], 5),
        "mac_y_m": round(metrics["y_mac_m"], 5), "sweep_deg": round(sweep_deg, 4),
        "dihedral_deg": round(dihedral_deg, 4), "twist_tip_deg": round(twist_tip_deg, 4),
        "x_le_root_asb_m": round(x_le_root, 5), "z_root_m": round(z_root, 5),
        "x_ac_asb_m": round(x_le_root + tan_sw * metrics["y_mac_m"] + 0.25 * metrics["mac_m"], 5),
        "airfoil": ainfo, "n_xsecs": n_xsecs,
    }
    return wing, segments, summary


def _canted_fin(
    name: str,
    group: str,
    *,
    area: float,
    height: float,
    taper: float,
    sweep_deg: float,
    x_le_root: float,
    z_root: float,
    y_root: float,
    cant_deg: float,
    side: float,
    airfoil: tuple[Any, dict[str, Any]],
) -> _Surface:
    """Dikey / eğik fin (tek fin ya da V-kuyruk paneli) kurar."""
    asb = _require_aerosandbox()
    metrics = _surface_metrics(area, height, taper)
    af, ainfo = airfoil
    cant = math.radians(cant_deg)
    sw = math.tan(math.radians(sweep_deg))
    fracs = [0.0, 1.0]
    xsecs: list[Any] = []
    for t in fracs:
        xsecs.append(
            asb.WingXSec(
                xyz_le=[
                    x_le_root + sw * t * height,
                    side * (y_root + t * height * math.sin(cant)),
                    z_root + t * height * math.cos(cant),
                ],
                chord=metrics["root_chord_m"] + (metrics["tip_chord_m"] - metrics["root_chord_m"]) * t,
                twist=0.0, airfoil=af,
            )
        )
    wing = asb.Wing(name=name, symmetric=False, xsecs=xsecs)
    segments = [(fracs[i], fracs[i + 1]) for i in range(len(fracs) - 1)]
    summary = {
        "name": name, "group": group, "area_m2": round(area, 5),
        "slanted_height_m": round(height, 5), "taper": round(taper, 5),
        "root_chord_m": round(metrics["root_chord_m"], 5),
        "tip_chord_m": round(metrics["tip_chord_m"], 5), "mac_m": round(metrics["mac_m"], 5),
        "sweep_deg": round(sweep_deg, 4), "cant_deg": round(cant_deg, 4),
        "side": "right" if side > 0 else "left", "y_root_m": round(side * y_root, 5),
        "z_root_m": round(z_root, 5), "x_le_root_asb_m": round(x_le_root, 5),
        "x_ac_asb_m": round(x_le_root + sw * metrics["y_mac_m"] + 0.25 * metrics["mac_m"], 5),
        "airfoil": ainfo, "n_xsecs": len(xsecs),
    }
    return _Surface(name=name, group=group, wing=wing, segments=segments, summary=summary,
                    symmetric=False)


# =============================================================================
# 5) Kontrol yüzeyi planı (fiziksel yüzeyler → AeroSandbox ControlSurface)
# =============================================================================


def _parse_frac_pair(value: Any, default: tuple[float, float], where: str) -> tuple[float, float]:
    """``[a, b]`` kesir çiftini doğrular (0 ≤ a < b ≤ 1; sıra zorlanmaz → sıralanır)."""
    if value is None:
        return float(default[0]), float(default[1])
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{where} 2 sayılık liste olmalı: {value!r}")
    a = _as_float(value[0], f"{where}[0]")
    b = _as_float(value[1], f"{where}[1]")
    if not (0.0 <= a <= 1.0 and 0.0 <= b <= 1.0):
        raise ValueError(f"{where} değerleri [0, 1] aralığında olmalı: {value!r}")
    lo, hi = (a, b) if a <= b else (b, a)
    if hi - lo <= 1e-6:
        raise ValueError(f"{where} sıfır genişlikte olamaz: {value!r}")
    return lo, hi


def _default_mix(kind: str, side: str) -> dict[str, float]:
    """``fcs_mixer`` varsayılan kanal ağırlıkları (yedek mixer için aynı sözleşme)."""
    aileron_sign = -1.0 if side == "right" else 1.0
    if kind == "elevator":
        return {"elevator": 1.0}
    if kind == "aileron":
        return {"aileron": aileron_sign}
    if kind == "rudder":
        return {"rudder": 1.0}
    if kind == "elevon":
        return {"elevator": 1.0, "aileron": aileron_sign}
    if kind == "ruddervator":
        return {"elevator": 1.0, "rudder": 1.0 if side != "left" else -1.0}
    if kind == "canard":
        return {"elevator": -1.0}
    if kind == "flaperon":
        return {"aileron": aileron_sign}
    if kind == "tvc":
        return {"elevator": 1.0, "rudder": 1.0}
    return {}


def _internal_layout_mixer(data: dict[str, Any]) -> dict[str, Any]:
    """``fcs_mixer`` yoksa aynı sözleşme yapısında yerel yedek mixer."""
    layout = ""
    topology = data.get("topology")
    if isinstance(topology, dict) and topology.get("layout") is not None:
        layout = str(topology.get("layout")).strip().lower()
    if not layout:
        tails = data.get("tails")
        kind = str(tails.get("kind", "")).strip().lower() if isinstance(tails, dict) else ""
        layout = _TAIL_KIND_TO_LAYOUT.get(kind, "conventional")

    def make(name: str, kind: str, side: str, surface: str) -> dict[str, Any]:
        return {
            "name": name, "kind": kind, "surface": surface, "side": side,
            "deflection_max_deg": 20.0, "mix": _default_mix(kind, side),
        }

    raw = data.get("control_surfaces")
    surfaces: list[dict[str, Any]] = []
    if isinstance(raw, list) and raw:
        for i, item in enumerate(raw):
            where = f"control_surfaces[{i}]"
            if not isinstance(item, dict):
                raise ValueError(f"{where} sözlük olmalı: {type(item).__name__}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError(f"{where}.name boş olmayan metin olmalı: {name!r}")
            kind = str(item.get("kind", "")).strip().lower()
            if kind not in _DEFAULT_SURFACE_BY_KIND:
                raise ValueError(f"{where}.kind geçersiz: {item.get('kind')!r}")
            side = str(item.get("side", "both")).strip().lower()
            if side not in ("both", "left", "right", "center"):
                raise ValueError(f"{where}.side geçersiz: {side!r}")
            surface = str(item.get("surface") or _DEFAULT_SURFACE_BY_KIND[kind]).strip().lower()
            dmax = _opt_float(item, "deflection_max_deg", where, default=20.0, lo=1.0, hi=45.0)
            mix_raw = item.get("mix")
            if isinstance(mix_raw, dict) and mix_raw:
                mix: dict[str, float] = {}
                for key, val in mix_raw.items():
                    ch = str(key).strip().lower()
                    if ch not in _CHANNELS:
                        raise ValueError(f"{where}.mix bilinmeyen kanal: {key!r}")
                    w = _as_float(val, f"{where}.mix.{ch}")
                    if abs(w) > 2.0:
                        raise ValueError(f"{where}.mix.{ch} [-2, 2] aralığında olmalı: {w}")
                    if w != 0.0:
                        mix[ch] = w
            else:
                mix = _default_mix(kind, side)
            surfaces.append({
                "name": name.strip(), "kind": kind, "surface": surface, "side": side,
                "deflection_max_deg": float(dmax if dmax is not None else 20.0), "mix": mix,
            })
        if len({s["name"] for s in surfaces}) != len(surfaces):
            raise ValueError("control_surfaces yüzey adları benzersiz olmalı")
    elif layout in _TAILLESS_LAYOUTS or layout == "lifting_body":
        surfaces = [
            make("left_elevon", "elevon", "left", "wing"),
            make("right_elevon", "elevon", "right", "wing"),
        ]
    elif layout == "v_tail":
        surfaces = [
            make("left_ruddervator", "ruddervator", "left", "vtail"),
            make("right_ruddervator", "ruddervator", "right", "vtail"),
        ]
    elif layout == "canard":
        surfaces = [
            make("canard", "canard", "both", "canard"),
            make("aileron_left", "aileron", "left", "wing"),
            make("aileron_right", "aileron", "right", "wing"),
            make("rudder", "rudder", "center", "vtail"),
        ]
    else:
        surfaces = [
            make("elevator", "elevator", "both", "htail"),
            make("aileron_left", "aileron", "left", "wing"),
            make("aileron_right", "aileron", "right", "wing"),
            make("rudder", "rudder", "center", "vtail"),
        ]
    channels: dict[str, dict[str, Any]] = {
        ch: {"max_deg": 0.0, "surfaces": []} for ch in _CHANNELS
    }
    for surf in surfaces:
        for ch in _CHANNELS:
            w = surf["mix"].get(ch)
            if w is None or abs(w) < 1e-12:
                continue
            channels[ch]["surfaces"].append({
                "name": surf["name"], "kind": surf["kind"], "side": surf["side"],
                "sign": 1.0 if w > 0.0 else -1.0, "weight": abs(float(w)),
                "delta_max_deg": float(surf["deflection_max_deg"]),
            })
            channels[ch]["max_deg"] = max(
                channels[ch]["max_deg"], float(surf["deflection_max_deg"])
            )
    mixer_name = {
        "flying_wing": "tailless_elevon", "bwb": "tailless_elevon",
        "lifting_body": "tailless_elevon", "v_tail": "ruddervator",
        "canard": "canard_elevon",
    }.get(layout, "conventional")
    return {
        "mixer": mixer_name, "layout": layout, "channels": channels,
        "physical": [s["name"] for s in surfaces],
        "notes": ["fcs_mixer kullanılamadı: yerel (internal) yedek mixer"],
        "source": "internal",
    }


def _resolve_mixer(data: dict[str, Any], warnings: list[str]) -> dict[str, Any]:
    """``fcs_mixer.layout_mixer`` (varsa) ya da yerel yedek mixer; kopya döndürür."""
    try:
        from . import fcs_mixer as _fcs_mixer

        mixer = _fcs_mixer.layout_mixer(data)
        channels = mixer.get("channels") if isinstance(mixer, dict) else None
        if not isinstance(channels, dict) or not isinstance(mixer.get("physical"), list):
            raise TypeError("fcs_mixer.layout_mixer beklenen yapıyı döndürmedi")
        out = {
            "mixer": mixer.get("mixer"), "layout": mixer.get("layout"),
            "channels": channels, "physical": list(mixer.get("physical")),
            "notes": list(mixer.get("notes") or []), "source": "fcs_mixer",
        }
        return copy.deepcopy(out)
    except ValueError:
        raise
    except (ImportError, AttributeError, TypeError, KeyError) as exc:
        warnings.append(
            f"fcs_mixer kullanılamadı ({type(exc).__name__}); aero modeli yerel yedek mixer kullandı"
        )
        return copy.deepcopy(_internal_layout_mixer(data))


def _plan_controls(
    data: dict[str, Any],
    layout: str,
    surfaces: dict[str, _Surface],
    cs_scale: float,
    warnings: list[str],
) -> dict[str, Any]:
    """Fiziksel yüzeyleri + karışımı AeroSandbox ``ControlSurface`` efektörlerine çevirir.

    Sanal kanal komutları ``fcs_mixer`` sözleşmesini izler (elevator + = burun-aşağı,
    aileron + = sağa yatış, rudder + = burnu sağa). Her kanal için AeroSandbox
    kontrol yüzeyi adı → ağırlık sözlüğü üretilir; komut ``δ`` iken ASB yüzeyi
    ``ağırlık · δ`` kadar sapar.
    """
    mixer = _resolve_mixer(data, warnings)
    aileron_def = mixer["channels"].get("aileron") or {}
    if not aileron_def.get("surfaces") and layout not in (
        "flying_wing", "tailless", "bwb", "lifting_body", "canard"
    ):
        # Or. fcs_mixer v_tail varsayilan seti yalniz 2 ruddervator icerir; kanat
        # uzerinde aileron kanali bos kalir. Aero modeli fiziksel olarak var olan
        # kanat aileronlarini ekler (uyariyla) - aksi halde roll otoritesi 0 gorunur.
        synth_entries = [
            {"name": "aileron_left", "kind": "aileron", "side": "left", "sign": 1.0,
             "weight": 1.0, "delta_max_deg": 20.0},
            {"name": "aileron_right", "kind": "aileron", "side": "right", "sign": -1.0,
             "weight": 1.0, "delta_max_deg": 20.0},
        ]
        names_now = set(mixer.get("physical") or [])
        synth_entries = [e for e in synth_entries if e["name"] not in names_now]
        if synth_entries:
            mixer["channels"]["aileron"] = {"max_deg": 20.0, "surfaces": synth_entries}
            for entry in synth_entries:
                mixer["physical"].append(entry["name"])
            warnings.append(
                f"mixer 'aileron' kanali bos (layout={layout!r}); aero modeli kanat "
                "aileronlarini (aileron_left/aileron_right) ekledi"
            )
    raw_items = data.get("control_surfaces") or []
    raw_params: dict[str, dict[str, Any]] = {}
    surface_field: dict[str, str] = {}
    for i, item in enumerate(raw_items):
        where = f"control_surfaces[{i}]"
        if not isinstance(item, dict):
            raise ValueError(f"{where} sözlük olmalı: {type(item).__name__}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
        name = str(item.get("name", "")).strip()
        kind = str(item.get("kind", "")).strip().lower()
        sf = str(item.get("surface") or _DEFAULT_SURFACE_BY_KIND.get(kind, "wing")).strip().lower()
        if sf not in ("wing", "htail", "vtail", "canard", "engine"):
            raise ValueError(f"{where}.surface geçersiz: {sf!r}")
        surface_field[name] = sf
        default_span, default_chord = _CS_GEOMETRY_DEFAULTS.get(
            kind, ((0.30, 0.90), (0.70, 1.00))
        )
        raw_params[name] = {
            "span_frac": _parse_frac_pair(item.get("span_frac"), default_span, f"{where}.span_frac"),
            "chord_frac": _parse_frac_pair(
                item.get("chord_frac"), default_chord, f"{where}.chord_frac"
            ),
        }

    # Mixer kanallarından fiziksel yüzey listesi (ad → kind/side/mix/delta_max)
    phys: dict[str, dict[str, Any]] = {}
    for ch in _CHANNELS:
        ch_def = mixer["channels"].get(ch) or {}
        for entry in ch_def.get("surfaces") or []:
            if not isinstance(entry, dict) or "name" not in entry:
                raise ValueError(f"mixer kanalı {ch} yüzey girdisi geçersiz: {entry!r}")
            name = str(entry["name"])
            p = phys.setdefault(name, {
                "name": name, "kind": str(entry.get("kind", "")).strip().lower(),
                "side": str(entry.get("side", "both")).strip().lower(),
                "delta_max_deg": float(entry.get("delta_max_deg", 20.0)), "mix": {},
            })
            p["mix"][ch] = float(entry.get("sign", 1.0)) * float(entry.get("weight", 1.0))
    order = [n for n in mixer.get("physical", []) if n in phys]
    order += [n for n in phys if n not in order]

    eff: dict[str, dict[str, float]] = {ch: {} for ch in _CHANNELS}
    cs_registry: dict[str, dict[str, Any]] = {}

    def add_eff(ch: str, cs_name: str, weight: float) -> None:
        if abs(weight) < 1e-12:
            return
        eff[ch][cs_name] = eff[ch].get(cs_name, 0.0) + float(weight)

    def register(
        cs_name: str, *, group: str, symmetric: bool, span: tuple[float, float],
        hinge: float, owner: str,
    ) -> None:
        cur = cs_registry.get(cs_name)
        if cur is None:
            cs_registry[cs_name] = {
                "group": group, "symmetric": bool(symmetric),
                "span_frac": [float(span[0]), float(span[1])], "hinge_point": float(hinge),
                "physical": [owner],
            }
        else:
            cur["span_frac"][0] = min(cur["span_frac"][0], float(span[0]))
            cur["span_frac"][1] = max(cur["span_frac"][1], float(span[1]))
            cur["hinge_point"] = min(cur["hinge_point"], float(hinge))
            if owner not in cur["physical"]:
                cur["physical"].append(owner)

    mapped_physical: list[dict[str, Any]] = []
    has_vtail_fins = "vtail_left" in surfaces and "vtail_right" in surfaces

    for name in order:
        p = phys[name]
        kind, side, mix = p["kind"], p["side"], p["mix"]
        sf = surface_field.get(name) or _DEFAULT_SURFACE_BY_KIND.get(kind, "wing")
        geom = raw_params.get(name)
        if geom is None:
            d_span, d_chord = _CS_GEOMETRY_DEFAULTS.get(kind, ((0.30, 0.90), (0.70, 1.00)))
            geom = {"span_frac": d_span, "chord_frac": d_chord}
        hinge = 1.0 - (1.0 - float(geom["chord_frac"][0])) * cs_scale
        hinge = min(max(hinge, 0.45), 0.92)
        span = (float(geom["span_frac"][0]), float(geom["span_frac"][1]))
        rec = {
            "name": name, "kind": kind, "side": side, "surface": sf,
            "mix": {k: float(v) for k, v in mix.items()},
            "span_frac": [span[0], span[1]],
            "chord_frac": [float(geom["chord_frac"][0]), float(geom["chord_frac"][1])],
            "hinge_point": round(hinge, 4),
            "deflection_max_deg": float(p["delta_max_deg"]),
            "mapped": False, "asb_cs": [],
        }
        if kind in ("tvc", "speedbrake", "flap") or sf == "engine":
            rec["note"] = "sanal kanal efektörü değil (TVC/speedbrake/flap aero modelde kanal dışı)"
            mapped_physical.append(rec)
            continue
        if sf == "wing":
            w_e = mix.get("elevator", 0.0)
            if w_e != 0.0:
                coeff = w_e if side in ("both", "center") else 0.5 * w_e
                add_eff("elevator", "aero_wing_sym", coeff)
                register("aero_wing_sym", group="wing", symmetric=True, span=span,
                         hinge=hinge, owner=name)
                rec["mapped"] = True
                rec["asb_cs"].append("aero_wing_sym")
            for ch in ("aileron", "rudder"):
                w = mix.get(ch, 0.0)
                if w == 0.0:
                    continue
                if side in ("both", "center"):
                    coeff = w
                else:
                    coeff = 0.5 * w * (1.0 if side == "right" else -1.0)
                add_eff(ch, "aero_wing_anti", coeff)
                register("aero_wing_anti", group="wing", symmetric=False, span=span,
                         hinge=hinge, owner=name)
                rec["mapped"] = True
                if "aero_wing_anti" not in rec["asb_cs"]:
                    rec["asb_cs"].append("aero_wing_anti")
        elif sf in ("htail", "canard"):
            target: str | None = None
            if sf == "htail":
                for cand in ("htail", "tandem", "boxwing_upper"):
                    if cand in surfaces:
                        target = cand
                        break
            elif "canard" in surfaces:
                target = "canard"
            if target is None:
                warnings.append(
                    f"control_surfaces[{name}]: '{sf}' yüzeyi bu düzende yok; yüzey atlandı"
                )
                rec["note"] = f"'{sf}' yüzeyi düzende yok"
                mapped_physical.append(rec)
                continue
            w_e = mix.get("elevator", 0.0)
            if w_e != 0.0:
                coeff = w_e if side in ("both", "center") else 0.5 * w_e
                cs_name = f"aero_{target}_elev"
                add_eff("elevator", cs_name, coeff)
                register(cs_name, group=target, symmetric=True, span=span, hinge=hinge,
                         owner=name)
                rec["mapped"] = True
                rec["asb_cs"].append(cs_name)
        elif sf == "vtail":
            if "fin" in surfaces:
                w_r = mix.get("rudder", 0.0)
                if w_r != 0.0:
                    coeff = w_r if side in ("both", "center") else 0.5 * w_r
                    add_eff("rudder", "aero_fin_rudder", coeff)
                    register("aero_fin_rudder", group="fin", symmetric=True, span=span,
                             hinge=hinge, owner=name)
                    rec["mapped"] = True
                    rec["asb_cs"].append("aero_fin_rudder")
                if mix.get("elevator", 0.0) != 0.0:
                    rec["note"] = "dikey fin üzerinde elevator kanalı aero modelde yok sayılır"
            elif has_vtail_fins:
                # AeroSandbox'ta sol tarafa (y<0) uzanan egik finin yerel cercevesi
                # aynalanir: sol finin ASB sapmasi, ayni fiziksel TE-down icin sag
                # finin tersidir (olculdu: sol +d -> Cm>0, sag +d -> Cm<0; ikisi +d ->
                # saf yaw). Fiziksel TE-down: sag fin ASB +, sol fin ASB -.
                w_e = mix.get("elevator", 0.0)
                if w_e != 0.0:
                    targets_e = []
                    if side in ("both", "center", "left"):
                        targets_e.append(("vtail_left", -w_e))
                    if side in ("both", "center", "right"):
                        targets_e.append(("vtail_right", w_e))
                    for grp, coeff in targets_e:
                        cs_name = f"aero_{grp}"
                        add_eff("elevator", cs_name, coeff)
                        register(cs_name, group=grp, symmetric=True, span=span, hinge=hinge,
                                 owner=name)
                        rec["mapped"] = True
                        if cs_name not in rec["asb_cs"]:
                            rec["asb_cs"].append(cs_name)
                w_r = mix.get("rudder", 0.0)
                if w_r != 0.0:
                    if side == "left":
                        targets_r = [("vtail_left", -w_r)]
                    elif side == "right":
                        targets_r = [("vtail_right", w_r)]
                    else:
                        # "both" ruddervator: sag fiziksel +w (TE-down), sol -w (TE-up);
                        # ASB isaretleri: sag +w, sol -(-w) = +w
                        targets_r = [("vtail_left", w_r), ("vtail_right", w_r)]
                    for grp, coeff in targets_r:
                        cs_name = f"aero_{grp}"
                        add_eff("rudder", cs_name, coeff)
                        register(cs_name, group=grp, symmetric=True, span=span, hinge=hinge,
                                 owner=name)
                        rec["mapped"] = True
                        if cs_name not in rec["asb_cs"]:
                            rec["asb_cs"].append(cs_name)
            else:
                warnings.append(
                    f"control_surfaces[{name}]: 'vtail' yüzeyi bu düzende yok; yüzey atlandı"
                )
                rec["note"] = "'vtail' yüzeyi düzende yok"
        mapped_physical.append(rec)

    # Etkin (sıfır olmayan ağırlıklı) ASB kontrol yüzeyleri
    active_cs: list[str] = []
    for cs_name in sorted(cs_registry):
        if any(abs(eff[ch].get(cs_name, 0.0)) > 1e-12 for ch in _CHANNELS):
            active_cs.append(cs_name)
    for ch in _CHANNELS:
        eff[ch] = {n: w for n, w in eff[ch].items() if abs(w) > 1e-12 and n in active_cs}

    # ControlSurface nesnelerini segment başlangıcı xsec'lerine ekle
    asb = _require_aerosandbox()
    for cs_name in active_cs:
        reg = cs_registry[cs_name]
        surf = surfaces.get(reg["group"])
        if surf is None:  # pragma: no cover — savunmacı
            warnings.append(f"efektör {cs_name}: '{reg['group']}' yüzeyi bulunamadı; atlandı")
            continue
        s0, s1 = reg["span_frac"]
        chosen: list[int] = []
        for idx, (a, b) in enumerate(surf.segments):
            if b > s0 + 1e-9 and a < s1 - 1e-9:
                chosen.append(idx)
        if not chosen:
            mids = [0.5 * (a + b) for a, b in surf.segments]
            target_mid = 0.5 * (s0 + s1)
            chosen = [int(np.argmin([abs(m - target_mid) for m in mids]))]
        for idx in chosen:
            xsec = surf.wing.xsecs[idx]
            if xsec.control_surfaces is None:
                xsec.control_surfaces = []
            xsec.control_surfaces.append(
                asb.ControlSurface(
                    name=cs_name, symmetric=bool(reg["symmetric"]),
                    hinge_point=float(reg["hinge_point"]), trailing_edge=True, deflection=0.0,
                )
            )
        reg["segments"] = [list(surf.segments[i]) for i in chosen]

    channels_out: dict[str, dict[str, Any]] = {}
    cs_summary: list[dict[str, Any]] = []
    for cs_name in active_cs:
        reg = cs_registry[cs_name]
        cs_summary.append({
            "asb_cs": cs_name, "group": reg["group"], "symmetric": reg["symmetric"],
            "span_frac": reg["span_frac"], "hinge_point": round(reg["hinge_point"], 4),
            "segments": [[round(a, 4), round(b, 4)] for a, b in reg.get("segments", [])],
            "physical": list(reg["physical"]),
            "channel_weights": {
                ch: round(float(eff[ch].get(cs_name, 0.0)), 6) for ch in _CHANNELS
            },
        })
    for ch in _CHANNELS:
        weights = dict(eff[ch])
        mixer_ch = mixer["channels"].get(ch) or {}
        max_deg = _finite_or_none(mixer_ch.get("max_deg", 0.0))
        available = bool(weights) and max_deg is not None and max_deg > 0.0
        channels_out[ch] = {
            "available": available,
            "delta_max_deg": float(max_deg) if (available and max_deg is not None) else 0.0,
            "weights": weights if available else {},
        }
        if not available:
            warnings.append(
                f"kontrol kanalı '{ch}' için etkin yüzey yok: türevler 0 raporlanır"
            )
    phys_by_name = {rec["name"]: rec for rec in mapped_physical}
    mixer_summary = {
        "mixer": mixer.get("mixer"), "source": mixer.get("source"),
        "channels": {
            ch: {
                "max_deg": float((mixer["channels"].get(ch) or {}).get("max_deg", 0.0) or 0.0),
                "surfaces": list(((mixer["channels"].get(ch) or {}).get("surfaces")) or []),
            }
            for ch in _CHANNELS
        },
        "physical": list(mixer.get("physical") or []),
        "notes": list(mixer.get("notes") or []),
    }
    return {
        "mixer": mixer_summary,
        "cs_names": active_cs,
        "channels": channels_out,
        "cs_registry": {n: cs_registry[n] for n in active_cs},
        "cs_summary": cs_summary,
        "physical_summary": [phys_by_name[n] for n in order if n in phys_by_name],
    }


def _build_fuselage(
    data: dict[str, Any],
    L: float,
    b_ref: float,
    layout: str,
    warnings: list[str],
    include_fuselage: bool,
) -> tuple[Any | None, dict[str, Any]]:
    """``fuselage.sections`` ya da türetilmiş zarf → ``asb.Fuselage`` + özet."""
    asb = _require_aerosandbox()
    fus = data.get("fuselage") or {}
    x_nose = -_WING_ROOT_LE_FRACTION * L
    x_tail = x_nose + L
    sections_raw = fus.get("sections")
    xsecs: list[Any] = []
    if sections_raw is not None:
        if not isinstance(sections_raw, list) or len(sections_raw) < 2:
            raise ValueError("fuselage.sections en az 2 kesit içeren liste olmalı")
        parsed: list[dict[str, float]] = []
        for i, sec in enumerate(sections_raw):
            w = f"fuselage.sections[{i}]"
            if not isinstance(sec, dict):
                raise ValueError(f"{w} sözlük olmalı; gelen: {type(sec).__name__}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
            xf = _as_float(sec.get("x_frac"), f"{w}.x_frac")
            if not 0.0 <= xf <= 1.0:
                raise ValueError(f"{w}.x_frac [0, 1] aralığında olmalı: {xf}")
            width = _as_float(sec.get("width_m"), f"{w}.width_m")
            height = _as_float(sec.get("height_m"), f"{w}.height_m")
            if width <= 0.0:
                raise ValueError(f"{w}.width_m pozitif olmalı: {width}")
            if height <= 0.0:
                raise ValueError(f"{w}.height_m pozitif olmalı: {height}")
            z_off = _opt_float(sec, "z_offset_m", w, default=0.0)
            parsed.append({"x_frac": xf, "width_m": width, "height_m": height,
                           "z_offset_m": float(z_off if z_off is not None else 0.0)})
        parsed.sort(key=lambda item: item["x_frac"])
        for a, b in pairwise(parsed):
            if b["x_frac"] - a["x_frac"] <= 1e-9:
                raise ValueError(f"fuselage.sections: x_frac tekrar ediyor ({a['x_frac']})")
        for p in parsed:
            x_body = _WING_ROOT_LE_FRACTION * L - p["x_frac"] * L
            xyz = _body_to_asb(x_body, 0.0, p["z_offset_m"])
            xsecs.append(
                asb.FuselageXSec(xyz_c=xyz, width=p["width_m"], height=p["height_m"], shape=2.0)
            )
        max_width = _opt_float(fus, "max_width_m", "fuselage", default=max(p["width_m"] for p in parsed), lo=0.0, lo_open=True)
        max_height = _opt_float(fus, "max_height_m", "fuselage", default=max(p["height_m"] for p in parsed), lo=0.0, lo_open=True)
        source = "sections"
    else:
        if layout in ("flying_wing", "tailless", "bwb") and not fus:
            summary = {
                "included": False, "source": "none", "length_m": 0.0, "max_width_m": 0.0,
                "max_height_m": 0.0, "n_sections": 0, "x_nose_asb_m": None,
                "x_tail_asb_m": None,
                "note": (
                    f"layout={layout!r} ve fuselage bloğu yok: uçan kanat gövdesiz modellendi "
                    "(gövde istenirse fuselage.sections ya da length_m/max_width_m/max_height_m verin)"
                ),
            }
            return None, summary
        if layout == "bwb":
            def_w, def_h = 0.30 * b_ref, 0.07 * b_ref
        elif layout == "lifting_body":
            def_w, def_h = 0.16 * b_ref, 0.18 * b_ref
        else:
            def_w, def_h = 1.44 * (L / 15.03), 1.60 * (L / 15.03)
        max_width = _opt_float(fus, "max_width_m", "fuselage", default=def_w, lo=0.0, lo_open=True)
        max_height = _opt_float(fus, "max_height_m", "fuselage", default=def_h, lo=0.0, lo_open=True)
        assert max_width is not None and max_height is not None
        for xf, wf, hf in zip(_DEFAULT_FUSE_XFRAC, _DEFAULT_FUSE_WFRAC, _DEFAULT_FUSE_HFRAC):
            x_body = _WING_ROOT_LE_FRACTION * L - xf * L
            xyz = _body_to_asb(x_body, 0.0, 0.0)
            xsecs.append(
                asb.FuselageXSec(
                    xyz_c=xyz, width=max(max_width * wf, 1e-3), height=max(max_height * hf, 1e-3),
                    shape=2.0,
                )
            )
        source = "derived"
    summary = {
        "included": bool(include_fuselage), "source": source, "length_m": round(L, 5),
        "max_width_m": round(float(max_width), 5), "max_height_m": round(float(max_height), 5),
        "n_sections": len(xsecs), "x_nose_asb_m": round(x_nose, 5),
        "x_tail_asb_m": round(x_tail, 5),
        "section_origin": "x_frac 0 = burun (asb -0.34·L), 1 = kuyruk ucu (asb +0.66·L)",
    }
    if not include_fuselage:
        summary["note"] = "include_fuselage=False: gövde modele katılmadı"
        return None, summary
    fuse = asb.Fuselage(name="fuselage", xsecs=xsecs)
    return fuse, summary


def _build_geometry(data: dict[str, Any], *, include_fuselage: bool = True) -> _Bundle:
    """Doğrulanmış tanım sözlüğünden AeroSandbox uçağı + özet + kontrol planını kurar."""
    asb = _require_aerosandbox()
    warnings: list[str] = []
    geometry = data["geometry"]
    b_ref = float(geometry["wingspan_m"])
    area_ref = float(geometry["wing_area_m2"])
    sweep_decl = float(geometry["sweep_deg"])
    tail_v = float(geometry.get("tail_volume_ratio", 0.0) or 0.0)
    cs_scale = float(geometry.get("control_surface_scale") or _DEFAULT_CS_SCALE)
    genes = _morph_genes(data)
    default_naca = _default_naca_from_genes(genes)
    layout, tail_kind = _resolve_layout(data)
    aircraft_id = str(data.get("aircraft_id") or "unnamed_aircraft")
    planform = data.get("planform") or {}
    tails = data.get("tails") or {}
    fus = data.get("fuselage") or {}
    L = _opt_float(
        fus, "length_m", "fuselage", default=_FUSE_LENGTH_OVER_SPAN * b_ref, lo=0.0, lo_open=True
    )
    assert L is not None
    x_nose_asb = -_WING_ROOT_LE_FRACTION * L
    tail_end_asb = (_HSTAB_TAIL_END_FRAC - _WING_ROOT_LE_FRACTION) * L
    z_fin_root = _FIN_Z_ROOT_FRAC * L
    surfaces: dict[str, _Surface] = {}

    # ---- Ana kanat -----------------------------------------------------------
    stations = planform.get("stations")
    dihedral_default = _FALLBACK_DIHEDRAL_DEG if stations is None else 0.0
    dihedral_deg = _opt_float(planform, "dihedral_deg", "planform", default=dihedral_default)
    assert dihedral_deg is not None
    winglet_fields = _validate_winglet(planform.get("winglet"), warnings)
    if stations is not None:
        wing, wing_summary, metrics = _wing_from_stations(
            "main_wing", stations, b_ref, dihedral_deg, default_naca, winglet_fields,
            sweep_decl if "sweep_deg" in geometry else None, warnings,
        )
    else:
        af, ainfo = _airfoil_from_spec(None, default_naca, "varsayılan kanat profili")
        wing, segments, core = _wing_from_taper(
            "main_wing", area=area_ref, span=b_ref, taper=float(genes.taper),
            sweep_deg=sweep_decl, x_le_root=0.0, z_root=0.0, dihedral_deg=dihedral_deg,
            twist_tip_deg=float(genes.tip_twist_deg), airfoil=(af, ainfo), n_xsecs=3,
        )
        half = b_ref / 2.0
        y_mac = float(core["mac_y_m"])
        x_le_at_mac = math.tan(math.radians(sweep_decl)) * y_mac
        st_summaries = []
        for yf in (0.0, 0.5, 1.0):
            y = yf * half
            chord = core["root_chord_m"] + (core["tip_chord_m"] - core["root_chord_m"]) * yf
            st_summaries.append({
                "y_frac": yf, "y_m": round(y, 5), "chord_m": round(chord, 5), "le_x_m": round(-math.tan(math.radians(sweep_decl)) * y, 5),
                "x_le_asb_m": round(math.tan(math.radians(sweep_decl)) * y, 5),
                "z_m": round(math.tan(math.radians(dihedral_deg)) * y, 5),
                "twist_deg": round(float(genes.tip_twist_deg) * yf, 4), "airfoil": ainfo,
            })
        wing_summary = {
            **core, "source": "fallback", "stations": st_summaries, "airfoils": [ainfo],
            "airfoil_default": ainfo, "x_le_at_mac_asb_m": round(x_le_at_mac, 5),
            "area_computed_m2": round(area_ref, 5), "span_computed_m": round(b_ref, 5),
            "sweep_effective_deg": round(sweep_decl, 3),
            "dihedral_effective_deg": round(dihedral_deg, 3),
            "dihedral_source": "planform.dihedral_deg" if "dihedral_deg" in planform else "fallback",
            "le_x_sign_convention": "body_x_forward", "winglet": None, "winglet_area_m2": 0.0,
            "taper": round(float(genes.taper), 5),
            "mac_y_m": round(y_mac, 5), "x_ac_asb_m": core["x_ac_asb_m"],
            "morph_genes": {k: float(getattr(genes, k)) for k in (
                "camber", "camber_pos", "thickness", "taper", "tip_twist_deg"
            )},
            "note": "planform.stations yok: geometry + morph_genes ile 3 istasyonlu trapez kanat",
        }
        metrics = {
            "root_chord_m": core["root_chord_m"], "tip_chord_m": core["tip_chord_m"],
            "mac_m": core["mac_m"], "y_mac_m": y_mac, "x_le_at_mac_asb": x_le_at_mac,
            "area_computed": area_ref, "sweep_effective_deg": sweep_decl,
            "dihedral_effective_deg": dihedral_deg, "airfoil_default": ainfo,
        }
    wing_mac = float(metrics["mac_m"])
    area_computed = float(metrics["area_computed"])
    if abs(area_computed - area_ref) / area_ref > 0.15:
        warnings.append(
            f"kanat istasyon alanı ({area_computed:.2f} m²) geometry.wing_area_m2 "
            f"({area_ref:.2f} m²) ile uyuşmuyor (>%15); referans alan geometry değeri"
        )
    if stations is not None:
        st_y = [float(s["y_frac"]) for s in wing_summary["stations"]]
        y0, y1 = st_y[0], st_y[-1]
        span_raw = max(y1 - y0, 1e-9)
        segments = [
            ((a - y0) / span_raw, (b - y0) / span_raw) for a, b in pairwise(st_y)
        ]
        wing_summary["sweep_deg_geometry"] = round(sweep_decl, 4)
    else:
        wing_summary["sweep_deg_geometry"] = round(sweep_decl, 4)
    surfaces["wing"] = _Surface(
        name="main_wing", group="wing", wing=wing, segments=segments, summary=wing_summary,
        symmetric=True,
    )
    x_le_at_mac = float(metrics["x_le_at_mac_asb"])
    x_cg = x_le_at_mac + 0.0
    mb = data.get("mass_balance") or {}
    if mb.get("cg_fraction") is not None:
        cg_fraction = float(mb["cg_fraction"])
        cg_source = "mass_balance"
    elif geometry.get("cg_fraction") is not None:
        cg_fraction = float(geometry["cg_fraction"])
        cg_source = "geometry"
    else:
        cg_fraction = _DEFAULT_CG_FRACTION
        cg_source = "default"
        warnings.append(
            f"cg_fraction tanımlı değil (geometry/mass_balance); varsayılan {_DEFAULT_CG_FRACTION} kullanıldı"
        )
    x_cg = x_le_at_mac + cg_fraction * wing_mac
    x_wing_ac = x_le_at_mac + 0.25 * wing_mac
    wing_taper = float(wing_summary.get("taper") or 1.0)
    sweep_eff = float(metrics["sweep_effective_deg"])
    root_airfoil_tuple = (wing.xsecs[0].airfoil, wing_summary["airfoils"][0])
    mtow = data.get("mass", {}).get("mtow_kg") if isinstance(data.get("mass"), dict) else None
    mtow_kg = float(mtow) if _is_number(mtow) and float(mtow) > 0.0 else None

    # ---- Kuyruk / canard / tandem / kutu kanat parametreleri -----------------
    arm = _opt_float(tails, "arm_m", "tails", lo=0.0)
    t_sweep = _opt_float(tails, "sweep_deg", "tails")
    t_dihedral = _opt_float(tails, "dihedral_deg", "tails", default=0.0)
    t_taper = _opt_float(tails, "taper", "tails", lo=0.1, hi=1.0)
    t_thick = _opt_float(tails, "thickness_ratio", "tails", default=0.09, lo=0.03, hi=0.18)
    fin_cant = _opt_float(tails, "fin_cant_deg", "tails", default=35.0, lo=0.0, hi=45.0)
    h_area_in = _opt_float(tails, "hstab_area_m2", "tails", lo=0.0)
    v_area_in = _opt_float(tails, "vstab_area_m2", "tails", lo=0.0)
    c_area_in = _opt_float(tails, "canard_area_m2", "tails", lo=0.0)
    span_in = _opt_float(tails, "span_m", "tails", lo=0.0)
    assert t_dihedral is not None and t_thick is not None and fin_cant is not None
    tail_source = "tails" if tails else "fallback"
    tail_af = _airfoil_from_spec(
        {"kind": "naca4", "m": 0.0, "p": 0.4, "t": t_thick}, default_naca, "kuyruk profili"
    )
    ht_area_fb = min(
        max(_HSTAB_AREA_REF_FRACTION * area_ref * (tail_v / _HSTAB_VOLUME_REF), 0.0),
        0.45 * area_ref,
    )
    fin_area_fb = _FIN_AREA_REF * L * L
    is_tailless_layout = layout in ("flying_wing", "tailless", "bwb", "lifting_body")
    if is_tailless_layout and ((h_area_in or 0.0) > 0.0 or (c_area_in or 0.0) > 0.0):
        warnings.append(
            f"topology.layout={layout!r}: tailless düzende yatay kuyruk/canard yok sayılır "
            "(vstab_area_m2>0 ise yalnız dikey fin eklenir)"
        )

    # ---- Konvansiyonel / kutu kanat yatay kuyruğu ----------------------------
    if layout == "conventional":
        h_area = h_area_in if h_area_in is not None else ht_area_fb
        if h_area > 1e-6:
            h_taper = t_taper if t_taper is not None else _HSTAB_TAPER
            h_span = span_in if (span_in is not None and span_in > 0.0) else _HSTAB_SPAN_FRACTION * b_ref
            h_sweep = t_sweep if t_sweep is not None else _HSTAB_SWEEP_DEG
            hm = _surface_metrics(h_area, h_span, h_taper)
            if arm is not None:
                x_le = x_cg + arm - math.tan(math.radians(h_sweep)) * hm["y_mac_m"] - 0.25 * hm["mac_m"]
            else:
                x_le = tail_end_asb - math.tan(math.radians(h_sweep)) * hm["half_span_m"] - hm["tip_chord_m"]
            hwing, hseg, hsum = _wing_from_taper(
                "htail", area=h_area, span=h_span, taper=h_taper, sweep_deg=h_sweep,
                x_le_root=x_le, z_root=0.0, dihedral_deg=t_dihedral, twist_tip_deg=0.0,
                airfoil=tail_af, n_xsecs=2,
            )
            hsum.update({"role": "htail", "source": tail_source, "arm_m": round(hsum["x_ac_asb_m"] - x_cg, 5)})
            surfaces["htail"] = _Surface("htail", "htail", hwing, hseg, hsum, True)

    # ---- Dikey fin (tek) ------------------------------------------------------
    want_fin = layout in ("conventional", "canard", "tandem", "boxwing") or (
        is_tailless_layout and (v_area_in or 0.0) > 0.0
    )
    if want_fin:
        v_area = v_area_in if v_area_in is not None else fin_area_fb
        if v_area > 1e-6:
            f_taper = t_taper if t_taper is not None else _FIN_TAPER
            f_sweep = t_sweep if t_sweep is not None else _FIN_SWEEP_DEG
            scale = math.sqrt(v_area / fin_area_fb)
            height = _FIN_HEIGHT_FRAC * L * scale
            fm = _surface_metrics(v_area, height, f_taper)
            if arm is not None:
                x_le = x_cg + arm - math.tan(math.radians(f_sweep)) * fm["y_mac_m"] - 0.25 * fm["mac_m"]
            else:
                x_le = tail_end_asb - math.tan(math.radians(f_sweep)) * height - fm["tip_chord_m"]
            fin_surf = _canted_fin(
                "vfin", "fin", area=v_area, height=height, taper=f_taper, sweep_deg=f_sweep,
                x_le_root=x_le, z_root=z_fin_root, y_root=0.0, cant_deg=0.0, side=1.0,
                airfoil=tail_af,
            )
            fin_surf.summary.update({
                "role": "fin", "source": tail_source,
                "arm_m": round(fin_surf.summary["x_ac_asb_m"] - x_cg, 5),
            })
            surfaces["fin"] = fin_surf

    # ---- V-kuyruk (iki eğik fin, ruddervator) --------------------------------
    if layout == "v_tail":
        total_in = (h_area_in or 0.0) + (v_area_in or 0.0)
        explicit = h_area_in is not None or v_area_in is not None
        ht_fb = ht_area_fb if ht_area_fb > 0.0 else _HSTAB_AREA_REF_FRACTION * area_ref
        total = total_in if explicit else ht_fb + fin_area_fb
        if total > 1e-6:
            lam = t_taper if t_taper is not None else _FIN_TAPER
            sweep_v = t_sweep if t_sweep is not None else _FIN_SWEEP_DEG
            y_root_v = 0.04 * L
            sin_c = math.sin(math.radians(fin_cant))
            if span_in is not None and span_in > 0.0 and sin_c > 0.1:
                height = max((span_in / 2.0 - y_root_v) / sin_c, 0.05 * L)
            else:
                height = _FIN_HEIGHT_FRAC * L * math.sqrt(total / (ht_fb + fin_area_fb))
            area_each = total / 2.0
            vm = _surface_metrics(area_each, height, lam)
            if arm is not None:
                x_le = x_cg + arm - math.tan(math.radians(sweep_v)) * vm["y_mac_m"] - 0.25 * vm["mac_m"]
            else:
                x_le = tail_end_asb - math.tan(math.radians(sweep_v)) * height - vm["tip_chord_m"]
            for side, tag in ((-1.0, "vtail_left"), (1.0, "vtail_right")):
                vs = _canted_fin(
                    tag, tag, area=area_each, height=height, taper=lam, sweep_deg=sweep_v,
                    x_le_root=x_le, z_root=z_fin_root, y_root=y_root_v, cant_deg=fin_cant,
                    side=side, airfoil=tail_af,
                )
                vs.summary.update({
                    "role": "vtail_panel", "source": tail_source,
                    "total_vtail_area_m2": round(total, 5),
                    "arm_m": round(vs.summary["x_ac_asb_m"] - x_cg, 5),
                })
                surfaces[tag] = vs

    # ---- Canard ---------------------------------------------------------------
    want_canard = (layout == "canard") or (layout == "conventional" and tail_kind == "three_surface")
    if want_canard:
        c_area = c_area_in if c_area_in is not None else 0.20 * area_ref
        if c_area > 1e-6:
            c_span = span_in if (span_in is not None and span_in > 0.0) else 0.40 * b_ref
            c_taper = t_taper if t_taper is not None else 0.50
            c_sweep = t_sweep if t_sweep is not None else 10.0
            cm = _surface_metrics(c_area, c_span, c_taper)
            # Not: schema'da ``tails.arm_m`` kuyruk (ARKA) yüzeyler içindir; canard
            # konumu kanat kök LE'sinin 0.16·L önünden (gövde boyunun ~%18'i) alınır.
            x_ac_target = -0.16 * L
            x_le = x_ac_target - math.tan(math.radians(c_sweep)) * cm["y_mac_m"] - 0.25 * cm["mac_m"]
            if x_le < x_nose_asb + 0.02 * L:
                warnings.append(
                    f"canard gövde burnunun önüne taşıyor: kök LE burnun %2 gerisine kaydırıldı "
                    f"(istenen x_le={x_le:.2f} m, sınır={x_nose_asb + 0.02 * L:.2f} m)"
                )
                x_le = x_nose_asb + 0.02 * L
            cwing, cseg, csum = _wing_from_taper(
                "canard", area=c_area, span=c_span, taper=c_taper, sweep_deg=c_sweep,
                x_le_root=x_le, z_root=0.0, dihedral_deg=t_dihedral, twist_tip_deg=0.0,
                airfoil=tail_af, n_xsecs=2,
            )
            csum.update({
                "role": "canard", "source": tail_source,
                "arm_m": round(csum["x_ac_asb_m"] - x_cg, 5),
            })
            surfaces["canard"] = _Surface("canard", "canard", cwing, cseg, csum, True)

    # ---- Tandem arka kanat ----------------------------------------------------
    if layout == "tandem":
        t_area = h_area_in if (h_area_in is not None and h_area_in > 0.0) else 0.55 * area_ref
        t_span = span_in if (span_in is not None and span_in > 0.0) else 0.75 * b_ref
        t_tap = t_taper if t_taper is not None else wing_taper
        t_sw = t_sweep if t_sweep is not None else sweep_eff
        tm = _surface_metrics(t_area, t_span, t_tap)
        x_ac_target = x_cg + (arm if arm is not None else 0.28 * L)
        x_le = x_ac_target - math.tan(math.radians(t_sw)) * tm["y_mac_m"] - 0.25 * tm["mac_m"]
        twing, tseg, tsum = _wing_from_taper(
            "tandem_wing", area=t_area, span=t_span, taper=t_tap, sweep_deg=t_sw,
            x_le_root=x_le, z_root=0.03 * L, dihedral_deg=t_dihedral, twist_tip_deg=0.0,
            airfoil=root_airfoil_tuple, n_xsecs=2,
        )
        tsum.update({"role": "tandem_rear", "source": "tails" if h_area_in is not None else "derived",
                     "arm_m": round(tsum["x_ac_asb_m"] - x_cg, 5)})
        surfaces["tandem"] = _Surface("tandem_wing", "tandem", twing, tseg, tsum, True)

    # ---- Kutu kanat üst kanadı ------------------------------------------------
    if layout == "boxwing":
        u_area = h_area_in if (h_area_in is not None and h_area_in > 0.0) else 0.50 * area_ref
        u_span = span_in if (span_in is not None and span_in > 0.0) else b_ref
        u_tap = t_taper if t_taper is not None else wing_taper
        u_sw = t_sweep if t_sweep is not None else sweep_eff
        um = _surface_metrics(u_area, u_span, u_tap)
        x_ac_target = x_wing_ac + (arm if arm is not None else 0.16 * L)
        x_le = x_ac_target - math.tan(math.radians(u_sw)) * um["y_mac_m"] - 0.25 * um["mac_m"]
        uwing, useg, usum = _wing_from_taper(
            "boxwing_upper", area=u_area, span=u_span, taper=u_tap, sweep_deg=u_sw,
            x_le_root=x_le, z_root=0.14 * b_ref, dihedral_deg=t_dihedral, twist_tip_deg=0.0,
            airfoil=root_airfoil_tuple, n_xsecs=2,
        )
        usum.update({"role": "boxwing_upper", "source": "tails" if h_area_in is not None else "derived"})
        surfaces["boxwing_upper"] = _Surface("boxwing_upper", "boxwing_upper", uwing, useg, usum, True)

    # ---- Gövde ----------------------------------------------------------------
    fuse, fuse_summary = _build_fuselage(data, L, b_ref, layout, warnings, include_fuselage)

    # ---- Kontrol yüzeyleri ----------------------------------------------------
    control = _plan_controls(data, layout, surfaces, cs_scale, warnings)

    # ---- Airplane nesneleri ---------------------------------------------------
    wings = [surfaces[g].wing for g in surfaces]
    airplane = asb.Airplane(
        name=aircraft_id, xyz_ref=[x_cg, 0.0, 0.0], s_ref=area_ref, c_ref=wing_mac,
        b_ref=b_ref, wings=wings, fuselages=[fuse] if fuse is not None else [],
    )
    wing_only_wing = copy.deepcopy(surfaces["wing"].wing)
    for xsec in wing_only_wing.xsecs:
        xsec.control_surfaces = []
    wing_only = asb.Airplane(
        name=f"{aircraft_id}__wing_only", xyz_ref=[x_cg, 0.0, 0.0], s_ref=area_ref,
        c_ref=wing_mac, b_ref=b_ref, wings=[wing_only_wing],
    )
    reference = {
        "area_m2": area_ref, "span_m": b_ref, "mac_m": wing_mac,
        "aspect_ratio": b_ref * b_ref / area_ref,
        "root_chord_m": float(metrics["root_chord_m"]),
        "tip_chord_m": float(metrics["tip_chord_m"]),
        "cg_x_m": x_cg, "aero_origin_x_m": 0.0,
        "mac_y_m": float(metrics["y_mac_m"]),
        "x_le_at_mac_asb_m": x_le_at_mac,
        "wing_area_computed_m2": area_computed,
        "axes": "AeroSandbox: x geriye (+), y sağa (+), z yukarı (+); orijin x=0 = kanat kök LE",
    }
    geometry_summary = {
        "coordinate_transform": {
            "body": "x ileri (+), y sağa (+), z yukarı (+); x=0 kanat kök LE",
            "asb": "x geriye (+), y sağa (+), z yukarı (+); asb_x = -x_body",
            "asb_origin": "kanat kök LE (x=0); gövde burnu -0.34·L, kuyruk ucu +0.66·L",
            "le_x_sign_convention": wing_summary.get("le_x_sign_convention", "body_x_forward"),
        },
        "wing": wing_summary,
        "surfaces": [surfaces[g].summary for g in surfaces if g != "wing"],
        "fuselage": fuse_summary,
        "cg": {
            "cg_fraction": cg_fraction, "source": cg_source, "x_cg_asb_m": round(x_cg, 5),
            "x_le_at_mac_asb_m": round(x_le_at_mac, 5),
        },
        "control_surfaces": control["cs_summary"],
        "physical_control_surfaces": control["physical_summary"],
        "tail_volume_ratio": tail_v,
        "morph_genes": {k: float(getattr(genes, k)) for k in (
            "camber", "camber_pos", "thickness", "taper", "tip_twist_deg"
        )},
        "tail_kind": tail_kind,
    }
    return _Bundle(
        airplane=airplane, wing_only_airplane=wing_only, reference=reference,
        geometry_summary=geometry_summary, layout=layout, aircraft_id=aircraft_id,
        warnings=warnings, surfaces=surfaces, control=control, x_cg_asb=x_cg,
        mac=wing_mac, area_ref=area_ref, span_ref=b_ref, mtow_kg=mtow_kg,
        cs_names=list(control["cs_names"]),
    )


# =============================================================================
# 6) AeroBuildup koşumları: kontrol türevleri, trim, LiftingLine, VLM, ızgara
# =============================================================================


def _deflected_run(ab: Any, cs_names: Sequence[str], mapping: dict[str, float]) -> Any:
    """Kontrol yüzeylerini ayarlayıp ``ab.run()`` koşar, sonra δ=0'a döndürür."""
    full = {str(n): 0.0 for n in cs_names}
    for key, value in mapping.items():
        if key in full:
            full[key] = full[key] + float(value)
    for wing in ab.airplane.wings:
        wing.set_control_surface_deflections(full)
    try:
        return ab.run()
    finally:
        zero = {str(n): 0.0 for n in cs_names}
        for wing in ab.airplane.wings:
            wing.set_control_surface_deflections(zero)


def _control_derivatives(
    asb: Any,
    ab: Any,
    bundle: _Bundle,
    base_vals: dict[str, float],
    warnings: list[str],
) -> dict[str, Any]:
    """Sanal kanal başına derece başına kontrol türevleri (δ=0'dan ileri fark)."""
    del asb  # arayüz tutarlılığı için alınır (kullanılmıyor)
    key_map = (
        ("CL", "dCL_ddelta_deg"), ("CD", "dCD_ddelta_deg"), ("Cm", "dCm_ddelta_deg"),
        ("Cl", "dCl_ddelta_deg"), ("Cn", "dCn_ddelta_deg"), ("CY", "dCY_ddelta_deg"),
    )
    control: dict[str, Any] = {}
    for ch in _CHANNELS:
        ch_plan = bundle.control["channels"][ch]
        entry: dict[str, Any] = {
            "available": bool(ch_plan["available"]),
            "delta_max_deg": float(ch_plan["delta_max_deg"]),
            "units": "1/deg (sanal kanal komutu derece)",
            "method": "ileri fark: (f(+h) - f(0)) / h, h = min(1°, 0.25·delta_max)",
        }
        if not ch_plan["available"]:
            for _, out_name in key_map:
                entry[out_name] = 0.0
            entry["perturbation_deg"] = 0.0
            control[ch] = entry
            continue
        dmax = float(ch_plan["delta_max_deg"])
        h = max(min(1.0, 0.25 * dmax), 0.05)
        mapping = {n: w * h for n, w in ch_plan["weights"].items()}
        try:
            res = _deflected_run(ab, bundle.cs_names, mapping)
        except ValueError:
            raise
        except Exception as exc:  # AeroSandbox sayısal istisnası açık ValueError'a çevrilir
            raise ValueError(
                f"AeroBuildup kontrol yüzeyi koşumu başarısız (kanal={ch}, h={h}°): "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        entry["perturbation_deg"] = h
        for src, out_name in key_map:
            delta_val = (_scalar(res[src]) - base_vals[src]) / h
            value = _finite_or_none(delta_val)
            if value is None:
                warnings.append(f"control.{ch}.{out_name}: sonlu olmayan türev → 0.0")
                value = 0.0
            entry[out_name] = value
        # İşaret teşhisi (hata değil, uyarı): fcs_mixer sözleşmesi elevator + = burun-aşağı
        # (dCm < 0), aileron + = sağa yatış (dCl > 0), rudder + = burnu sağa (dCn > 0).
        expected_signs = {
            "elevator": ("dCm_ddelta_deg", -1.0), "aileron": ("dCl_ddelta_deg", 1.0),
            "rudder": ("dCn_ddelta_deg", 1.0),
        }
        sign_key, sign_expected = expected_signs[ch]
        if entry[sign_key] * sign_expected <= 0.0:
            warnings.append(
                f"control.{ch}: beklenen işaret ({sign_key} {'>' if sign_expected > 0 else '<'} 0) "
                f"sağlanmıyor (ölçülen {entry[sign_key]:+.5f}); channel mix/işaretlerini kontrol edin"
            )
        control[ch] = entry
    return control


def _lifting_line_stall(
    asb: Any, wing_only: Any, atm: Any, velocity: float, warnings: list[str]
) -> dict[str, Any]:
    """İzole kanatta ``LiftingLine`` ile kaba CLmax / stall açısı taraması."""
    method = (
        "LiftingLine (model_size='small', spanwise_resolution=1): izole kanat, "
        "kaba 3-4 noktalı α taraması + parabol tepe rafinasyonu"
    )
    try:
        op = asb.OperatingPoint(
            atmosphere=atm, velocity=float(velocity), alpha=float(_LL_ALPHA_SEED[0]), beta=0.0
        )
        ll = asb.LiftingLine(
            airplane=wing_only, op_point=op, model_size="small", spanwise_resolution=1
        )

        def cl_at(alpha: float) -> float:
            op.alpha = float(alpha)
            return _scalar(ll.run()["CL"])

        pts: dict[float, float] = {a: cl_at(a) for a in _LL_ALPHA_SEED}
        if pts[_LL_ALPHA_SEED[2]] >= pts[_LL_ALPHA_SEED[1]] and pts[_LL_ALPHA_SEED[2]] >= pts[_LL_ALPHA_SEED[0]]:
            pts[_LL_ALPHA_HIGH] = cl_at(_LL_ALPHA_HIGH)
        elif pts[_LL_ALPHA_SEED[0]] >= pts[_LL_ALPHA_SEED[1]] and pts[_LL_ALPHA_SEED[0]] >= pts[_LL_ALPHA_SEED[2]]:
            pts[_LL_ALPHA_LOW] = cl_at(_LL_ALPHA_LOW)
        alphas_sorted = sorted(pts)
        cls = [float(pts[a]) for a in alphas_sorted]
        if not all(math.isfinite(v) for v in cls):
            raise ValueError("LiftingLine sonlu olmayan CL döndürdü")
        imax = int(np.argmax(cls))
        apex = float(alphas_sorted[imax])
        cl_best = float(cls[imax])
        if 0 < imax < len(cls) - 1:
            x = np.array([alphas_sorted[imax - 1], alphas_sorted[imax], alphas_sorted[imax + 1]])
            y = np.array([cls[imax - 1], cls[imax], cls[imax + 1]])
            coeffs = np.polyfit(x, y, 2)
            if float(coeffs[0]) < -1e-9:
                a_fit = float(np.clip(-coeffs[1] / (2.0 * coeffs[0]), x[0], x[2]))
                c_fit = float(np.polyval(coeffs, a_fit))
                if c_fit >= cl_best:
                    apex, cl_best = a_fit, c_fit
        return {
            "CL_max_ll": float(cl_best), "alpha_stall_ll_deg": float(apex),
            "lifting_line": {
                "alpha_samples_deg": [float(a) for a in alphas_sorted],
                "CL_samples": cls, "method": method, "scope": "izole kanat (kuyruk/gövde yok)",
            },
        }
    except Exception as exc:  # noqa: BLE001 — AeroSandbox sayısal istisnası kısmi sonuca çevrilir
        warnings.append(f"LiftingLine CLmax hesabı yapılamadı: {type(exc).__name__}: {exc}")
        return {
            "CL_max_ll": None, "alpha_stall_ll_deg": None,
            "lifting_line": {"method": method, "error": f"{type(exc).__name__}: {exc}"},
        }


def _vlm_crosscheck(
    asb: Any,
    wing_only: Any,
    atm: Any,
    velocity: float,
    alpha_deg: float,
    warnings: list[str],
) -> dict[str, Any]:
    """İzole kanatta VLM CL'si ile AeroBuildup CL'sini karşılaştırır."""
    base = {
        "alpha_deg": float(alpha_deg), "CL_buildup": None, "CL_vlm": None, "rel_diff": None,
        "method": (
            f"izole kanat (gövde/kuyruk yok): AeroBuildup vs VortexLatticeMethod "
            f"{_VLM_SPANWISE}x{_VLM_CHORDWISE} (α={float(alpha_deg):.2f}°, β=0)"
        ),
        "note": (
            "VLM ince taşıyıcı yüzey yöntemidir; kamberli profillerde 2B kamber "
            "kaldırmasının bir kısmını kaçırır → rel_diff kamberli kanatta sistematik "
            "negatif olabilir"
        ),
    }
    try:
        op = asb.OperatingPoint(
            atmosphere=atm, velocity=float(velocity), alpha=float(alpha_deg), beta=0.0
        )
        cl_b = _scalar(asb.AeroBuildup(airplane=wing_only, op_point=op).run()["CL"])
        vlm = asb.VortexLatticeMethod(
            airplane=wing_only, op_point=op, spanwise_resolution=_VLM_SPANWISE,
            chordwise_resolution=_VLM_CHORDWISE,
        )
        cl_v = _scalar(vlm.run()["CL"])
        out = dict(base)
        out["CL_buildup"] = _finite_or_none(cl_b)
        out["CL_vlm"] = _finite_or_none(cl_v)
        if out["CL_buildup"] is not None and out["CL_vlm"] is not None and abs(cl_b) > 1e-6:
            out["rel_diff"] = float((cl_v - cl_b) / abs(cl_b))
        return out
    except Exception as exc:  # noqa: BLE001 — AeroSandbox sayısal istisnası kısmi sonuca çevrilir
        warnings.append(f"VLM çapraz kontrolü yapılamadı: {type(exc).__name__}: {exc}")
        out = dict(base)
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out


def _failed_trim(note: str) -> dict[str, Any]:
    """Trim hesaplanamadığında dönen boş (None alanlı, NaN'siz) trim bloğu."""
    return {
        "alpha_trim_deg": None, "delta_e_trim_deg": None, "CL_trim": None,
        "CD_trim": None, "LD_trim": None, "trim_converged": False,
        "trim_residual_cm": None, "trim_error_cl": None, "trim_iterations": 0,
        "trim_target_CL": CL_TRIM_TARGET, "trim_linearized": True, "trim_method": note,
    }


def _compute_trim(
    asb: Any,
    ab: Any,
    bundle: _Bundle,
    atm: Any,
    velocity: float,
    base_vals: dict[str, float],
    c_la: float | None,
    c_ma: float | None,
    elev: dict[str, Any],
    warnings: list[str],
) -> dict[str, Any]:
    """(α, δe) trim çözümü: Cm(α,δ)=0 ve CL(α,δ)=CL_TRIM_TARGET (doğrusal çözüm + Newton)."""
    target = CL_TRIM_TARGET
    cl0, cm0 = base_vals["CL"], base_vals["Cm"]
    note = "doğrusal türev çözümü + AeroBuildup ile Newton düzeltmesi"
    if c_la is None or c_ma is None or abs(c_la) < 1e-6:
        warnings.append("trim için CLa/Cma geçersiz; trim hesaplanamadı")
        return _failed_trim(note)
    a_deg = float(c_la) * math.pi / 180.0
    c_deg = float(c_ma) * math.pi / 180.0
    b_deg = float(elev["dCL_ddelta_deg"])
    d_deg = float(elev["dCm_ddelta_deg"])
    dmax = float(elev["delta_max_deg"])
    det = a_deg * d_deg - b_deg * c_deg
    usable = bool(elev["available"]) and abs(det) > 1e-12 and dmax > 0.0 and abs(a_deg) > 1e-12
    if usable:
        rhs1 = target - cl0
        rhs2 = -cm0
        alpha = (rhs1 * d_deg - b_deg * rhs2) / det
        delta = (a_deg * rhs2 - c_deg * rhs1) / det
        if abs(delta) > dmax:
            delta = math.copysign(dmax, delta)
            alpha = (target - cl0 - b_deg * delta) / a_deg
            warnings.append(
                f"trim elevatörü doygun: doğrusal çözüm {delta:+.2f}° (sınır {dmax:.1f}°); "
                "δ sınırına kırpıldı, α CL hedefine göre çözüldü"
            )
    else:
        delta = 0.0
        alpha = (target - cl0) / a_deg
        warnings.append(
            "trim için elevator otoritesi yetersiz (kanal yok / determinant ~0); yalnız α ile denendi"
        )
    alpha = float(min(max(alpha, -10.0), 25.0))
    weights = bundle.control["channels"]["elevator"]["weights"] if elev["available"] else {}
    cl_ach: float | None = None
    cd_ach: float | None = None
    cm_ach: float | None = None
    iterations = 0
    for _ in range(_TRIM_MAX_EVALS):
        op = asb.OperatingPoint(
            atmosphere=atm, velocity=float(velocity), alpha=float(alpha), beta=0.0
        )
        ab.op_point = op
        mapping = {n: w * delta for n, w in weights.items()}
        res = _deflected_run(ab, bundle.cs_names, mapping)
        iterations += 1
        cl_ach = _finite_or_none(res["CL"])
        cd_ach = _finite_or_none(res["CD"])
        cm_ach = _finite_or_none(res["Cm"])
        if cl_ach is None or cd_ach is None or cm_ach is None:
            break
        if abs(cl_ach - target) <= _TRIM_TOL_CL and abs(cm_ach) <= _TRIM_TOL_CM:
            break
        if not usable or iterations >= _TRIM_MAX_EVALS:
            break
        r1 = target - cl_ach
        r2 = -cm_ach
        da = (r1 * d_deg - b_deg * r2) / det
        dd = (a_deg * r2 - c_deg * r1) / det
        alpha_new = alpha + da
        delta_new = delta + dd
        if abs(delta_new) > dmax:
            dd_eff = math.copysign(dmax, delta_new) - delta
            delta_new = delta + dd_eff
            alpha_new = alpha + (r1 - b_deg * dd_eff) / a_deg
        alpha = float(min(max(alpha_new, -10.0), 25.0))
        delta = float(delta_new)
    ab.op_point = asb.OperatingPoint(
        atmosphere=atm, velocity=float(velocity), alpha=0.0, beta=0.0
    )
    converged = bool(
        cl_ach is not None and cm_ach is not None
        and abs(cl_ach - target) <= 0.025 and abs(cm_ach) <= 0.025
    )
    if not converged:
        warnings.append("trim yakınsamadı: CL/Cm hedeflerinden sapma tolerans dışında")
    ld = (
        float(cl_ach / cd_ach)
        if (cl_ach is not None and cd_ach is not None and cd_ach > 1e-9) else None
    )
    return {
        "alpha_trim_deg": alpha, "delta_e_trim_deg": delta, "CL_trim": cl_ach,
        "CD_trim": cd_ach, "LD_trim": ld, "trim_converged": converged,
        "trim_residual_cm": cm_ach,
        "trim_error_cl": (cl_ach - target) if cl_ach is not None else None,
        "trim_iterations": iterations, "trim_target_CL": target,
        "trim_linearized": not bool(usable), "trim_method": note,
    }


def _vec(raw: Any, n: int, label: str) -> np.ndarray:
    """Vektörel AeroBuildup çıktısını ``n`` uzunlukta diziye çevirir (boyut denetimi)."""
    array = _arr(raw)
    if array.size != n:
        raise ValueError(
            f"AeroBuildup vektörel çıktı boyutu beklenmedik ({label}): {array.size} != {n}"
        )
    return array


def _lagrange3(xs: np.ndarray, values: np.ndarray, xq: float) -> np.ndarray:
    """3 en yakın düğümle ikinci derece Lagrange interpolasyonu (``values``: (n, na))."""
    idx = np.argsort(np.abs(xs - xq))[:3]
    idx = np.sort(idx)
    weights = np.ones(len(idx), dtype=float)
    for a, i in enumerate(idx):
        for b, j in enumerate(idx):
            if i != j:
                weights[a] *= (xq - xs[j]) / (xs[i] - xs[j])
    return np.tensordot(weights, values[idx], axes=(0, 0))


def _compute_grid(
    asb: Any,
    bundle: _Bundle,
    atm: Any,
    velocity: float,
    alphas: Sequence[float],
    betas: Sequence[float],
    deltas: Sequence[float],
    warnings: list[str],
) -> dict[str, Any]:
    """α / β / δ ızgaraları: gerçek AeroBuildup vektörel koşumları + δ interpolasyonu.

    * ``CL_alpha/D_alpha/Cm_alpha``: δ=0'da tek vektörel koşum (n_alpha nokta).
    * ``elevator.CL/Cm/CD`` ``[n_alpha][n_delta]``: δ ∈ {−D, −D/2, 0, D/2, D}
      (D = max|delta_deg|) çapalarında vektörel koşum; ara δ değerleri 3 en
      yakın çapadan ikinci derece Lagrange ile (kontrol yüzeyi etkisi δ'da
      pürüzsüz; ±D/2 çapaları stall köşesindeki eğriselliği de yakalar).
    * ``lateral``: α=0, δ=0'da β eksenli 1B tablo (``Cl_beta/Cn_beta/CY_beta`` =
      β noktalarındaki katsayı değerleri); ``lateral_2d`` tüm α×β ızgarası.
    """
    na, nb, nd = len(alphas), len(betas), len(deltas)
    alpha_arr = np.asarray(alphas, dtype=float)
    beta_arr = np.asarray(betas, dtype=float)
    delta_arr = np.asarray(deltas, dtype=float)
    op_a = asb.OperatingPoint(
        atmosphere=atm, velocity=float(velocity), alpha=alpha_arr, beta=0.0
    )
    ab_vec = asb.AeroBuildup(airplane=bundle.airplane, op_point=op_a)
    ra = ab_vec.run()
    cl_a = _vec(ra["CL"], na, "CL(alpha)")
    cd_a = _vec(ra["CD"], na, "CD(alpha)")
    cm_a = _vec(ra["Cm"], na, "Cm(alpha)")

    # ---- elevator 2B tablosu ------------------------------------------------
    ch_plan = bundle.control["channels"]["elevator"]
    d_span = float(np.max(np.abs(delta_arr))) if nd else 0.0
    if ch_plan["available"] and d_span > 0.0:
        anchors = [-d_span, -0.5 * d_span, 0.0, 0.5 * d_span, d_span]
    else:
        anchors = [0.0]
    anchor_vals: dict[str, list[np.ndarray]] = {"CL": [], "Cm": [], "CD": []}
    for a_val in anchors:
        if abs(a_val) < 1e-12 or not ch_plan["available"]:
            tables = {"CL": cl_a, "Cm": cm_a, "CD": cd_a}
        else:
            mapping = {n: w * a_val for n, w in ch_plan["weights"].items()}
            ra_d = _deflected_run(ab_vec, bundle.cs_names, mapping)
            tables = {
                "CL": _vec(ra_d["CL"], na, f"CL(alpha,delta={a_val})"),
                "Cm": _vec(ra_d["Cm"], na, f"Cm(alpha,delta={a_val})"),
                "CD": _vec(ra_d["CD"], na, f"CD(alpha,delta={a_val})"),
            }
        for key in ("CL", "Cm", "CD"):
            anchor_vals[key].append(tables[key])
    axis = np.asarray(anchors, dtype=float)
    cube = {k: np.stack(anchor_vals[k], axis=0) for k in ("CL", "Cm", "CD")}  # (na_anchor, na)
    elev_tables: dict[str, list[list[float | None]]] = {}
    for key in ("CL", "Cm", "CD"):
        table = np.zeros((na, nd), dtype=float)
        for j in range(nd):
            d_val = float(delta_arr[j])
            if axis.size == 1:
                col = cube[key][0]
            else:
                nearest = int(np.argmin(np.abs(axis - d_val)))
                if abs(axis[nearest] - d_val) <= 1e-9:
                    col = cube[key][nearest]
                elif axis.size == 2:
                    col = np.array([np.interp(d_val, axis, cube[key][:, i]) for i in range(na)])
                else:
                    col = _lagrange3(axis, cube[key], d_val)
            if not np.all(np.isfinite(col)):
                warnings.append(f"grid.elevator.{key}: sonlu olmayan değer(ler) 0.0'a çekildi")
                col = np.where(np.isfinite(col), col, 0.0)
            table[:, j] = col
        elev_tables[key] = [[float(v) for v in row] for row in table]
    if not ch_plan["available"]:
        warnings.append(
            "grid.elevator: elevator kanalı etkin değil; tablo δ=0 (α taraması) ile dolduruldu"
        )
    elev_block = {
        "CL": elev_tables["CL"], "Cm": elev_tables["Cm"], "CD": elev_tables["CD"],
        "alpha_deg": [float(a) for a in alpha_arr], "delta_deg": [float(d) for d in delta_arr],
        "anchor_delta_deg": [float(a) for a in anchors],
        "evaluated_delta_deg": [float(a) for a in anchors],
        "method": (
            "AeroBuildup vektörel α koşumları δ çapalarında (−D, −D/2, 0, D/2, D); istenen "
            "δ değerleri 3 en yakın çapadan ikinci derece Lagrange interpolasyonu. Doğruluk "
            "(conventional örnek, δ=+15° doğrudan koşuma karşı): α≤8°'de ≲0.012 CL / 0.02 Cm / "
            "0.001 CD; büyük δ + stall köşesinde (α≥16°) ~0.07 CL / 0.12 Cm'a çıkabilir"
        ),
    }

    # ---- yanal (β) tabloları --------------------------------------------------
    op_b = asb.OperatingPoint(
        atmosphere=atm, velocity=float(velocity), alpha=0.0, beta=beta_arr
    )
    rb = asb.AeroBuildup(airplane=bundle.airplane, op_point=op_b).run()
    cl_b = _vec(rb["Cl"], nb, "Cl(beta)")
    cn_b = _vec(rb["Cn"], nb, "Cn(beta)")
    cy_b = _vec(rb["CY"], nb, "CY(beta)")
    lateral = {
        "alpha_deg_ref": 0.0, "beta_deg": [float(b) for b in beta_arr],
        "Cl_beta": _clean_list(cl_b), "Cn_beta": _clean_list(cn_b),
        "CY_beta": _clean_list(cy_b),
        "note": (
            "Cl_beta/Cn_beta/CY_beta: α=0°, δ=0'da her β noktasındaki katsayı değerleri "
            "(β eksenli 1B tablo); eğimler stability.Clb/Cnb/CYb (1/rad)"
        ),
    }
    grid_out: dict[str, Any] = {
        "alpha_deg": [float(a) for a in alpha_arr],
        "beta_deg": [float(b) for b in beta_arr],
        "delta_deg": [float(d) for d in delta_arr],
        "CL_alpha": _clean_list(cl_a), "CD_alpha": _clean_list(cd_a),
        "Cm_alpha": _clean_list(cm_a),
        "elevator": elev_block, "lateral": lateral,
        "alpha_reference_deg": 0.0,
    }
    try:
        aa, bb = np.meshgrid(alpha_arr, beta_arr, indexing="ij")
        op_2d = asb.OperatingPoint(
            atmosphere=atm, velocity=float(velocity), alpha=aa.reshape(-1), beta=bb.reshape(-1)
        )
        r2 = asb.AeroBuildup(airplane=bundle.airplane, op_point=op_2d).run()
        grid_out["lateral_2d"] = {
            "shape": "[n_alpha][n_beta]",
            "alpha_deg": [float(a) for a in alpha_arr],
            "beta_deg": [float(b) for b in beta_arr],
            "Cl": [[float(v) for v in row] for row in _vec(r2["Cl"], na * nb, "Cl(a,b)").reshape(na, nb)],
            "Cn": [[float(v) for v in row] for row in _vec(r2["Cn"], na * nb, "Cn(a,b)").reshape(na, nb)],
            "CY": [[float(v) for v in row] for row in _vec(r2["CY"], na * nb, "CY(a,b)").reshape(na, nb)],
        }
    except Exception as exc:  # noqa: BLE001 — isteğe bağlı ek tablo, kısmi sonuç
        warnings.append(f"grid.lateral_2d hesaplanamadı: {type(exc).__name__}: {exc}")
    return grid_out


def _stability_block(
    res: dict[str, Any],
    base_vals: dict[str, float],
    bundle: _Bundle,
    warnings: list[str],
) -> dict[str, Any]:
    """``run_with_stability_derivatives`` çıktısını sözleşme adlarına eşler."""
    raw_map: dict[str, str] = {
        "CLa": "CLa", "CDa": "CDa", "Cma": "Cma", "CYa": "CYa", "Cla": "Cla", "Cna": "Cna",
        "CLb": "CLb", "CDb": "CDb", "CYb": "CYb", "Clb": "Clb", "Cnb": "Cnb", "Cmb": "Cmb",
        "CLp": "CLp", "CDp": "CDp", "CYp": "Cyp", "Clp": "Clp", "Cmp": "Cmp", "Cnp": "Cnp",
        "CLq": "CLq", "CDq": "CDq", "CYq": "CYq", "Clq": "Clq", "Cmq": "Cmq", "Cnq": "Cnq",
        "CLr": "CLr", "CDr": "CDr", "CYr": "Cyr", "Clr": "Clr", "Cmr": "Cmr", "Cnr": "Cnr",
    }
    stab: dict[str, Any] = {
        "CL0": base_vals["CL"], "CD0": base_vals["CD"], "Cm0": base_vals["Cm"],
        "CY0": base_vals["CY"], "Cl0": base_vals["Cl"], "Cn0": base_vals["Cn"],
    }
    for src, dst in raw_map.items():
        if src not in res:
            stab[dst] = None
            continue
        value = _finite_or_none(res[src])
        if value is None:
            warnings.append(f"stability.{dst}: AeroBuildup sonlu olmayan değer döndürdü → None")
        stab[dst] = value
    # AeroBuildup adlarıyla takma adlar (CYp/CYp → Cyp/Cyr eşlemesi)
    stab["CYp"] = stab["Cyp"]
    stab["CYr"] = stab["Cyr"]
    for name in ("CLa", "CDa", "Cma", "CYa", "CYb", "Clb", "Cnb", "Clp", "Cmq", "Cnr",
                 "Cyp", "Cnp", "Cyr", "Clr", "Cmq"):
        value = stab.get(name)
        stab[f"{name}_per_deg"] = (value * math.pi / 180.0) if value is not None else None
    x_np = _finite_or_none(res["x_np"]) if "x_np" in res else None
    stab["x_np_m"] = x_np
    stab["x_cg_m"] = bundle.x_cg_asb
    stab["x_np_lateral_m"] = (
        _finite_or_none(res["x_np_lateral"]) if "x_np_lateral" in res else None
    )
    if x_np is not None:
        stab["static_margin"] = (x_np - bundle.x_cg_asb) / bundle.mac
    else:
        stab["static_margin"] = None
        warnings.append("x_np hesaplanamadı (CLa ≈ 0?); static_margin None")
    stab["units"] = {
        "CLa/CDa/Cma/CYb/Clb/Cnb/Clp/Cmq/Cnr/Cyp/Cnp/Cyr/Clr": "1/rad",
        "*_per_deg": "1/deg (aynı türevin derece başına kopyası)",
        "x_np_m/x_cg_m": "m (AeroSandbox x; x=0 kanat kök LE)",
        "static_margin": "(x_np - x_cg) / mac (boyutsuz)",
        "alpha_trim_deg/delta_e_trim_deg/alpha_stall_ll_deg": "derece",
    }
    stab["moment_reference"] = "x_cg_m (AeroSandbox x), y=0, z=0"
    return stab


_CONVENTIONS: dict[str, Any] = {
    "frame": (
        "Genom v2 gövde ekseni: x ileri (+), y sağa (+), z yukarı (+); le_x_m kök LE'ye "
        "göre (geriye süpürme → uçta negatif). AeroSandbox: x geriye (+), y sağa (+), "
        "z yukarı (+); asb_x = -x_body. ASB orijini x=0 = kanat kök LE."
    ),
    "stability_derivatives": (
        "CLa, CDa, Cma, CYb, Clb, Cnb, Clp, Cmq, Cnr, Cyp, Cnp, Cyr ... radyan başına "
        "(1/rad); *_per_deg kopyaları derece başına; momentler CG'ye (x_cg_m) göre."
    ),
    "control_derivatives": (
        "control.<kanal>.*_ddelta_deg: sanal kanal komutunun (elevator/aileron/rudder) "
        "derecesi başına türev; elevator + = burun-aşağı, aileron + = sağa yatış, "
        "rudder + = burnu sağa (fcs_mixer sözleşmesi)."
    ),
    "deflection_sign": {
        "elevator": "konvansiyonel/uçan kanat/V-kuyruk: dCL/dδe > 0, dCm/dδe < 0; canard: dCL/dδe < 0, dCm/dδe < 0",
        "aileron": "dCl/dδa > 0 (sağa yatış), dCn/dδa ≈ 0",
        "rudder": "dCn/dδr > 0 (burun sağa), dCY/dδr < 0",
    },
    "grid_lateral": (
        "grid.lateral.Cl_beta/Cn_beta/CY_beta: α=0°, δ=0'da β noktalarındaki katsayı "
        "değerleri; grid.lateral_2d: [n_alpha][n_beta] tam tablo."
    ),
    "trim": (
        f"CL_trim hedefi sabit {CL_TRIM_TARGET} (seyir/loiter); α ve δe birlikte çözülür; "
        f"CL_approach = CL_max_ll / {VREF_STALL_FACTOR}² (V_ref = {VREF_STALL_FACTOR}·V_s)."
    ),
}


def _cache_key_definition(data: dict[str, Any]) -> str:
    """Tanım sözlüğünün kanonik JSON anahtarı (JSON uyumsuz anahtarlar için yedek)."""
    try:
        return _canonical_json(data)
    except TypeError:
        def stringify(obj: Any) -> Any:
            if isinstance(obj, dict):
                return {str(k): stringify(v) for k, v in obj.items()}
            if isinstance(obj, (list, tuple)):
                return [stringify(v) for v in obj]
            return obj

        return _canonical_json(stringify(data))


# =============================================================================
# 7) Önbellekli çekirdek ve genel API
# =============================================================================


@lru_cache(maxsize=128)
def _estimate_cached(
    def_key: str,
    alphas: tuple[float, ...],
    betas: tuple[float, ...],
    deltas: tuple[float, ...],
    altitude_m: float,
    mach: float,
    with_grid: bool,
    with_stability: bool,
) -> dict[str, Any]:
    """``estimate_aircraft_aero`` çekirdeği (``lru_cache``; sonuç kopyalanarak verilir)."""
    t_start = time.perf_counter()
    data = json.loads(def_key)
    t0 = time.perf_counter()
    bundle = _build_geometry(data, include_fuselage=True)
    timings: dict[str, float] = {
        "geometry": time.perf_counter() - t0, "buildup": 0.0, "grid": 0.0,
        "lifting_line": 0.0, "vlm": 0.0, "trim": 0.0,
    }
    warnings = bundle.warnings
    asb = _require_aerosandbox()
    atm = asb.Atmosphere(altitude=float(altitude_m))
    a_sound = float(atm.speed_of_sound())
    rho = float(atm.density())
    velocity = float(mach) * a_sound
    op_ref = asb.OperatingPoint(atmosphere=atm, velocity=velocity, alpha=0.0, beta=0.0)
    ab = asb.AeroBuildup(airplane=bundle.airplane, op_point=op_ref)
    t0 = time.perf_counter()
    try:
        if with_stability:
            res = ab.run_with_stability_derivatives()
        else:
            res = ab.run()
    except ValueError:
        raise
    except Exception as exc:  # AeroSandbox sayısal istisnası açık ValueError'a çevrilir
        raise ValueError(
            "AeroBuildup temel uçak koşumu başarısız (geometri sayısal olarak geçersiz "
            f"olabilir): {type(exc).__name__}: {exc}"
        ) from exc
    base_vals = {k: _scalar(res[k]) for k in ("CL", "CD", "Cm", "Cl", "Cn", "CY")}
    timings["buildup"] += time.perf_counter() - t0

    t0 = time.perf_counter()
    control = _control_derivatives(asb, ab, bundle, base_vals, warnings)
    timings["buildup"] += time.perf_counter() - t0

    stability: dict[str, Any] = {}
    if with_stability:
        stability = _stability_block(res, base_vals, bundle, warnings)
        t0 = time.perf_counter()
        try:
            trim = _compute_trim(
                asb, ab, bundle, atm, velocity, base_vals, stability.get("CLa"),
                stability.get("Cma"), control["elevator"], warnings,
            )
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001 — trim kısmi başarısızlığı sonucu çökertmez
            warnings.append(f"trim hesabı başarısız: {type(exc).__name__}: {exc}")
            trim = _failed_trim(f"basarisiz: {type(exc).__name__}")
        timings["trim"] = time.perf_counter() - t0
        timings["buildup"] += timings["trim"]
        stability.update(trim)
        t0 = time.perf_counter()
        ll_res = _lifting_line_stall(asb, bundle.wing_only_airplane, atm, velocity, warnings)
        timings["lifting_line"] = time.perf_counter() - t0
        stability.update(ll_res)
        cl_max = ll_res.get("CL_max_ll")
        stability["CL_approach"] = (
            float(cl_max) / (VREF_STALL_FACTOR ** 2)
            if isinstance(cl_max, (int, float)) and math.isfinite(float(cl_max)) else None
        )
        if (
            isinstance(cl_max, (int, float)) and float(cl_max) > 0.0
            and bundle.mtow_kg is not None and rho > 0.0
        ):
            weight = bundle.mtow_kg * 9.80665
            v_stall = math.sqrt(2.0 * weight / (rho * bundle.area_ref * float(cl_max)))
            stability["V_stall_ms"] = v_stall
            stability["V_ref_ms"] = v_stall * VREF_STALL_FACTOR
            stability["wing_loading_kg_m2"] = bundle.mtow_kg / bundle.area_ref
            stability["CL_approach_note"] = (
                f"CL_approach = CL_max_ll / {VREF_STALL_FACTOR}²; V_ref = {VREF_STALL_FACTOR}·V_s "
                "(mtow_kg, deniz seviyesi yoğunluğu yerine verilen irtifa yoğunluğu)"
            )
        else:
            stability["V_stall_ms"] = None
            stability["V_ref_ms"] = None
    else:
        stability = {
            "CL0": base_vals["CL"], "CD0": base_vals["CD"], "Cm0": base_vals["Cm"],
            "note": "with_stability=False: kararlılık türevleri, trim ve LiftingLine atlandı",
        }

    t0 = time.perf_counter()
    alpha_vlm = _VLM_FALLBACK_ALPHA_DEG
    if with_stability:
        alpha_trim = stability.get("alpha_trim_deg")
        if isinstance(alpha_trim, (int, float)) and math.isfinite(float(alpha_trim)):
            alpha_vlm = float(alpha_trim)
    vlm_check = _vlm_crosscheck(
        asb, bundle.wing_only_airplane, atm, velocity, alpha_vlm, warnings
    )
    timings["vlm"] = time.perf_counter() - t0

    grid: dict[str, Any] = {}
    if with_grid:
        t0 = time.perf_counter()
        try:
            grid = _compute_grid(
                asb, bundle, atm, velocity, alphas, betas, deltas, warnings
            )
        except Exception as exc:  # noqa: BLE001 — ızgara kısmi başarısızlığı
            warnings.append(f"ızgara hesabı başarısız: {type(exc).__name__}: {exc}")
            grid = {}
        timings["grid"] = time.perf_counter() - t0

    timings["total"] = time.perf_counter() - t_start
    reynolds_mac: float | None = None
    try:
        mu = float(atm.dynamic_viscosity())
        if mu > 0.0:
            reynolds_mac = velocity * bundle.mac / mu
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):  # pragma: no cover — Atmosphere arayüz farkı
        reynolds_mac = None
    return {
        "ok": True,
        "aircraft_id": bundle.aircraft_id,
        "layout": bundle.layout,
        "model_version": AERO_MODEL_VERSION,
        "timing_s": {k: round(float(v), 6) for k, v in timings.items()},
        "reference": bundle.reference,
        "geometry_summary": bundle.geometry_summary,
        "stability": stability,
        "control": control,
        "grid": grid,
        "vlm_crosscheck": vlm_check,
        "mixer": bundle.control["mixer"],
        "operating_point": {
            "altitude_m": float(altitude_m), "mach": float(mach), "velocity_ms": velocity,
            "speed_of_sound_ms": a_sound, "density_kg_m3": rho,
            "reynolds_mac": reynolds_mac,
            "atmosphere": "AeroSandbox Atmosphere(altitude) varsayılan (differentiable) model",
        },
        "conventions": copy.deepcopy(_CONVENTIONS),
        "warnings": list(warnings),
    }


def _validate_axis(
    values: Any, default: tuple[float, ...], name: str, lo: float, hi: float
) -> tuple[float, ...]:
    """Eksen listesini doğrular (sonlu, aralıkta, boş değil, en çok 401 nokta)."""
    if values is None:
        return tuple(float(v) for v in default)
    if isinstance(values, (str, bytes)) or not isinstance(values, (Sequence, np.ndarray)):
        raise ValueError(f"{name} sayı dizisi ya da None olmalı: {type(values).__name__}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
    items = list(np.asarray(values, dtype=object).reshape(-1)) if isinstance(
        values, np.ndarray
    ) else list(values)
    if not items:
        raise ValueError(f"{name} boş olamaz")
    if len(items) > 401:
        raise ValueError(f"{name} en çok 401 nokta içerebilir: {len(items)}")
    out: list[float] = []
    for i, item in enumerate(items):
        value = _as_float(item, f"{name}[{i}]")
        if not lo <= value <= hi:
            raise ValueError(f"{name}[{i}] [{lo}, {hi}] derece aralığında olmalı: {value}")
        out.append(value)
    return tuple(out)


def estimate_aircraft_aero(
    definition: Any,
    *,
    alpha_deg: Sequence[float] | None = None,
    beta_deg: Sequence[float] | None = None,
    delta_deg: Sequence[float] | None = None,
    altitude_m: float = 3000.0,
    mach: float | None = None,
    with_grid: bool = True,
    with_stability: bool = True,
) -> dict[str, Any]:
    """Tam uçak aerodinamik modeli: türevler, trim, kontrol, ızgara, VLM çapraz kontrolü.

    Args:
        definition: ``AircraftDefinition`` ya da ``aircraft_def`` sözlüğü (v1.1
            blokları + v1.2 ``topology`` / ``control_surfaces`` / ``mass_balance``
            düz sözlük olarak okunur; değiştirilmez).
        alpha_deg: Hücum açısı ızgarası (derece; ``None`` → −8…18, 14 nokta).
        beta_deg: Yan kayma ızgarası (derece; ``None`` → −10…10, 7 nokta).
        delta_deg: Elevator sapma ızgarası (derece; ``None`` → −20…20, 9 nokta).
        altitude_m: İrtifa (m; ISA/AeroSandbox atmosferi; varsayılan 3000 m).
        mach: Seyir Mach sayısı (``None`` → 0.30); hız = mach · a(irtifa).
        with_grid: ``False`` → α/β/δ ızgaraları hesaplanmaz (``grid = {}``).
        with_stability: ``False`` → kararlılık türevleri, trim ve LiftingLine
            atlanır (``stability`` yalnız CL0/CD0/Cm0 içerir).

    Returns:
        ``docs/w11_plan.md`` §2.1 anahtar yapısında sözlük: ``ok, aircraft_id,
        layout, timing_s, reference, geometry_summary, stability, control,
        grid, vlm_crosscheck, warnings`` (+ ek: ``model_version, mixer,
        operating_point, conventions``). NaN/Inf taşımaz (sonlu olmayan
        değerler ``None`` + ``warnings`` olur).

    Raises:
        ValueError: Tanım/geometri/eksen/irtifa/Mach geçersizse (Türkçe mesaj).
        ImportError: AeroSandbox kurulu değilse.
    """
    data = _normalize_definition(definition)
    alphas = _validate_axis(alpha_deg, DEFAULT_ALPHA_DEG, "alpha_deg", -30.0, 40.0)
    betas = _validate_axis(beta_deg, DEFAULT_BETA_DEG, "beta_deg", -45.0, 45.0)
    deltas = _validate_axis(delta_deg, DEFAULT_DELTA_DEG, "delta_deg", -60.0, 60.0)
    altitude = _as_float(altitude_m, "altitude_m")
    if not -500.0 <= altitude <= 30000.0:
        raise ValueError(f"altitude_m [-500, 30000] m aralığında olmalı: {altitude}")
    mach_value = DEFAULT_MACH if mach is None else _as_float(mach, "mach")
    if not 0.0 < mach_value <= 0.95:
        raise ValueError(f"mach (0, 0.95] aralığında olmalı: {mach_value}")
    key = _cache_key_definition(data)
    result = _estimate_cached(
        key, alphas, betas, deltas, float(altitude), float(mach_value),
        bool(with_grid), bool(with_stability),
    )
    return copy.deepcopy(result)


def build_asb_airplane(definition: Any, *, include_fuselage: bool = True) -> Any:
    """Tanımdan gerçek AeroSandbox ``Airplane`` kurar (kanat + kuyruk/canard + gövde + CS).

    Args:
        definition: ``AircraftDefinition`` ya da ``aircraft_def`` sözlüğü.
        include_fuselage: ``False`` → gövde (``fuselage``) modele katılmaz.

    Returns:
        ``aerosandbox.Airplane``; ``xyz_ref = [x_cg, 0, 0]`` (CG), referanslar
        ``s_ref/b_ref/c_ref`` tanımdan; kontrol yüzeyleri ``ControlSurface``
        nesneleri olarak segment başlangıcı kesitlerine eklenmiştir.

    Raises:
        ValueError: Geometri/tanım geçersizse (Türkçe mesaj).
    """
    data = _normalize_definition(definition)
    bundle = _build_geometry(data, include_fuselage=bool(include_fuselage))
    return bundle.airplane


def clear_aero_cache() -> None:
    """Aero modeli önbelleklerini (sonuç + profil + Kulfan) temizler."""
    _estimate_cached.cache_clear()
    _AIRFOIL_CACHE.clear()
    _kulfan.clear_kulfan_cache()


def aero_cache_info() -> Any:
    """``_estimate_cached`` önbellek istatistikleri (``functools`` ``CacheInfo``)."""
    return _estimate_cached.cache_info()





