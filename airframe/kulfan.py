"""W11 — Kulfan CST (Class-Shape Transformation) profil yardımcıları (8+8).

``aircraft_def`` v1.2.0 ``planform.stations[].airfoil`` nesnesi
``{"kind": "kulfan", "upper": [8 sayı], "lower": [8 sayı],
"trailing_edge_thickness": 0–0.03, "name"?: str}`` biçimindedir (plan
``docs/w11_plan.md`` §1.2). Bu modül:

* CST ağırlıklarını doğrular ve gerçek AeroSandbox ``KulfanAirfoil`` üretir
  (``kulfan_airfoil``; süreç-içi ``lru_cache`` — aynı katsayı seti ikinci kez
  kurulmaz),
* kapalı profil koordinatlarını döndürür (``kulfan_coordinates``),
* NeuralFoil polar özetini çıkarır (``kulfan_polar_summary``: CL0, CD0,
  CLmax, hedef CL'de L/D ve hücum açısı),
* sözleşme biçiminde ``airfoil`` nesnesi üretir (``kulfan_spec``) ve hazır
  8+8 katsayı setleri sunar (``KULFAN_PRESETS``).

Hazır setler AeroSandbox ``Airfoil.to_kulfan_airfoil(n_weights_per_side=8,
use_leading_edge_modification=False)`` ile NACA profillerine fit edilmiştir
(noz-kenar modifikasyonu yok → yalnız 8+8 CST ağırlığı + TE kalınlığı, v1.2
şemasıyla birebir):

* ``KULFAN_CAMBERED_2``: NACA 2410 fiti — maksimum kamber ≈ %1.9, kalınlık
  ≈ %10.0, TE kalınlığı ≈ 0.0021; NeuralFoil CL(α) NACA 2410'dan ≤ 0.02 sapar.
* ``KULFAN_SYMMETRIC_12``: NACA 0012 fiti — simetrik, kalınlık ≈ %12.0.

Dürüst sınır: ``KulfanAirfoil`` nesneleri önbellekten **aynı örnek** olarak
döner; çağıranlar profili mutasyona uğratmamalıdır (ör. ``add_control_surface``
için ``.copy()`` kullanın). Polar özeti NeuralFoil'in 2B tahminidir; 3B etkiler
ve viskoz ölçekleme ``aero_model`` içindedir.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

import numpy as np

__all__ = [
    "KULFAN_CAMBERED_2",
    "KULFAN_PRESETS",
    "KULFAN_SYMMETRIC_12",
    "KULFAN_WEIGHTS_PER_SIDE",
    "clear_kulfan_cache",
    "kulfan_airfoil",
    "kulfan_coordinates",
    "kulfan_polar_summary",
    "kulfan_preset_spec",
    "kulfan_spec",
    "resolve_kulfan_preset",
]

#: CST açıklık katsayısı sayısı (üst ve alt yüzey için ayrı ayrı; v1.2 şeması).
KULFAN_WEIGHTS_PER_SIDE: int = 8

#: v1.2 şemasında ``trailing_edge_thickness`` üst sınırı 0.03; modül biraz
#: payla 0.05'e kadar kabul eder (şema dışı tanımlar yine reddedilmez).
KULFAN_MAX_TE_THICKNESS: float = 0.05

#: Polar özeti varsayılan hücum açısı ızgarası (derece; kaba ama yeterli).
_POLAR_ALPHA_DEG: tuple[float, ...] = (-4.0, -2.0, 0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0)
_POLAR_DEFAULT_RE: float = 8.0e6
_POLAR_DEFAULT_MACH: float = 0.3


def _require_aerosandbox() -> Any:
    """AeroSandbox'ı tembel import eder; yoksa Türkçe ``ImportError`` fırlatır."""
    try:
        import aerosandbox as asb
    except ImportError as exc:  # pragma: no cover — sim extra'sı kurulu venv'de test edilir
        raise ImportError(
            "Kulfan profilleri için aerosandbox gerekli: pip install '.[sim]'"
        ) from exc
    return asb


def _real(value: Any, where: str) -> float:
    """Sonlu gerçek sayıyı ``float`` olarak döndürür; değilse Türkçe ``ValueError``."""
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f"{where} sayısal olmalı: {value!r}")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{where} sonlu olmalı: {value!r}")
    return number


def _validate_cst(
    upper: Sequence[float],
    lower: Sequence[float],
    trailing_edge_thickness: float,
    where: str = "kulfan",
) -> tuple[tuple[float, ...], tuple[float, ...], float]:
    """CST 8+8 ağırlıklarını ve TE kalınlığını doğrular (demet döndürür)."""
    out: list[tuple[float, ...]] = []
    for label, weights in (("upper", upper), ("lower", lower)):
        if isinstance(weights, (str, bytes)) or not isinstance(weights, (Sequence, np.ndarray)):
            raise ValueError(f"{where}.{label} {KULFAN_WEIGHTS_PER_SIDE} sayılık dizi olmalı")  # noqa: TRY004 — sözleşme: geçersiz tür → ValueError
        values = list(np.asarray(weights, dtype=object).reshape(-1)) if isinstance(
            weights, np.ndarray
        ) else list(weights)
        if len(values) != KULFAN_WEIGHTS_PER_SIDE:
            raise ValueError(
                f"{where}.{label} tam {KULFAN_WEIGHTS_PER_SIDE} katsayı içermeli; "
                f"gelen: {len(values)}"
            )
        out.append(tuple(_real(v, f"{where}.{label}[{i}]") for i, v in enumerate(values)))
    te = _real(trailing_edge_thickness, f"{where}.trailing_edge_thickness")
    if not 0.0 <= te <= KULFAN_MAX_TE_THICKNESS:
        raise ValueError(
            f"{where}.trailing_edge_thickness [0, {KULFAN_MAX_TE_THICKNESS}] aralığında "
            f"olmalı: {te}"
        )
    return out[0], out[1], te


def _preset_spec(
    name: str,
    upper: Sequence[float],
    lower: Sequence[float],
    trailing_edge_thickness: float,
    description: str,
) -> dict[str, Any]:
    """Doğrulanmış hazır Kulfan tanım sözlüğü (v1.2 ``airfoil`` nesnesi + açıklama)."""
    up, lo, te = _validate_cst(upper, lower, trailing_edge_thickness, f"KULFAN[{name}]")
    return {
        "kind": "kulfan",
        "name": name,
        "upper": list(up),
        "lower": list(lo),
        "trailing_edge_thickness": te,
        "description": description,
    }


#: Kamberli (≈ %2 kamber, ≈ %10 kalınlık) 8+8 CST seti — NACA 2410 fiti.
KULFAN_CAMBERED_2: dict[str, Any] = _preset_spec(
    "kulfan_cambered_2",
    upper=(0.141801, 0.142335, 0.214554, 0.152356, 0.187066, 0.171579, 0.180401, 0.184101),
    lower=(-0.147489, -0.110873, -0.074486, -0.060371, -0.08791, -0.038802, -0.06315, -0.048316),
    trailing_edge_thickness=0.002128,
    description="NACA 2410 fiti: kamber ~%1.9, kalinlik ~%10.0 (8+8 CST, LE modsuz)",
)

#: Simetrik (≈ %12 kalınlık) 8+8 CST seti — NACA 0012 fiti.
KULFAN_SYMMETRIC_12: dict[str, Any] = _preset_spec(
    "kulfan_symmetric_12",
    upper=(0.172884, 0.151563, 0.173763, 0.127681, 0.164818, 0.126376, 0.145898, 0.1392),
    lower=(-0.172884, -0.151563, -0.173763, -0.127681, -0.164818, -0.126376, -0.145898, -0.1392),
    trailing_edge_thickness=0.002548,
    description="NACA 0012 fiti: simetrik, kalinlik ~%12.0 (8+8 CST, LE modsuz)",
)

#: Ad → hazır Kulfan tanımı (küçük harf, alt çizgili anahtarlar).
KULFAN_PRESETS: dict[str, dict[str, Any]] = {
    KULFAN_CAMBERED_2["name"]: KULFAN_CAMBERED_2,
    KULFAN_SYMMETRIC_12["name"]: KULFAN_SYMMETRIC_12,
}


def _normalize_preset_key(name: str) -> str:
    """Hazır set adını anahtar biçimine çevirir (küçük harf, boşluk/tire → ``_``)."""
    return "_".join(str(name).strip().lower().replace("-", " ").split())


def resolve_kulfan_preset(name: str) -> dict[str, Any] | None:
    """Hazır Kulfan setini adından bulur; yoksa ``None`` (kopya döner)."""
    if not isinstance(name, str) or not name.strip():
        return None
    key = _normalize_preset_key(name)
    preset = KULFAN_PRESETS.get(key)
    return copy.deepcopy(preset) if preset is not None else None


def kulfan_preset_spec(name: str) -> dict[str, Any]:
    """Hazır Kulfan setinin v1.2 ``airfoil`` nesnesini döndürür (kopya).

    Raises:
        KeyError: Ad bilinen hazır setlerden biri değilse (Türkçe mesaj).
    """
    preset = resolve_kulfan_preset(name)
    if preset is None:
        raise KeyError(
            f"bilinmeyen Kulfan hazır seti: {name!r}; geçerli: {sorted(KULFAN_PRESETS)}"
        )
    preset.pop("description", None)
    return preset


@lru_cache(maxsize=64)
def _kulfan_airfoil_cached(
    upper: tuple[float, ...],
    lower: tuple[float, ...],
    trailing_edge_thickness: float,
    name: str,
    leading_edge_weight: float,
) -> Any:
    """Önbellekli ``asb.KulfanAirfoil`` kurucusu (aynı katsayı seti → aynı örnek)."""
    asb = _require_aerosandbox()
    # Not: agirliklar numpy dizisi olarak verilir; AeroSandbox'in
    # ``blend_with_another_airfoil``/``subdivide_sections`` yolu (VLM,
    # LiftingLine) agirliklari skalerle carpar - Python listesi bu yolda
    # TypeError verir (olculdu: aerosandbox 4.2.10, kulfan_airfoil.py:957).
    return asb.KulfanAirfoil(
        name=name,
        upper_weights=np.asarray(upper, dtype=float),
        lower_weights=np.asarray(lower, dtype=float),
        TE_thickness=float(trailing_edge_thickness),
        leading_edge_weight=float(leading_edge_weight),
    )


def kulfan_airfoil(
    upper: Sequence[float],
    lower: Sequence[float],
    trailing_edge_thickness: float = 0.0,
    name: str = "kulfan_custom",
    *,
    leading_edge_weight: float = 0.0,
) -> Any:
    """CST 8+8 katsayılarından gerçek AeroSandbox ``KulfanAirfoil`` üretir.

    Args:
        upper: Üst yüzey CST ağırlıkları (8 sonlu sayı).
        lower: Alt yüzey CST ağırlıkları (8 sonlu sayı).
        trailing_edge_thickness: Firar kenarı kalınlığı (kord kesri; 0–0.05).
        name: Profil adı (``KulfanAirfoil.name``).
        leading_edge_weight: Noz-kenar mod şiddeti (varsayılan 0; v1.2 şeması
            bu alanı taşımadığı için normal kullanımda 0'dır).

    Returns:
        ``aerosandbox.KulfanAirfoil`` (önbellekli örnek — mutasyona uğratmayın).

    Raises:
        ValueError: Ağırlık sayısı/değerleri ya da TE kalınlığı geçersizse.
        ImportError: AeroSandbox kurulu değilse.
    """
    up, lo, te = _validate_cst(upper, lower, trailing_edge_thickness, "kulfan")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"kulfan.name boş olmayan metin olmalı: {name!r}")
    lew = _real(leading_edge_weight, "kulfan.leading_edge_weight")
    return _kulfan_airfoil_cached(up, lo, te, name.strip(), lew)


def kulfan_coordinates(
    upper: Sequence[float],
    lower: Sequence[float],
    trailing_edge_thickness: float = 0.0,
    name: str = "kulfan_custom",
    *,
    n_side: int | None = None,
) -> np.ndarray:
    """Kulfan profilinin kapalı koordinatları ``(N, 2)`` ``[x/c, y/c]`` (kopya).

    ``n_side`` verilmezse ``KulfanAirfoil``'ın tam koordinat ızgarası döner
    (399 nokta: üst TE→LE, alt LE→TE). ``n_side`` verilirse her yüzey için o
    kadar nokta içeren yeniden panelenmiş profil döner (``n_side`` ≥ 4).
    """
    af = kulfan_airfoil(upper, lower, trailing_edge_thickness, name)
    if n_side is None:
        return np.array(af.coordinates, dtype=float, copy=True)
    if isinstance(n_side, bool) or not isinstance(n_side, int) or n_side < 4:
        raise ValueError(f"kulfan_coordinates.n_side ≥ 4 tam sayı olmalı: {n_side!r}")
    repaneled = af.repanel(n_points_per_side=int(n_side))
    return np.array(repaneled.coordinates, dtype=float, copy=True)


def kulfan_spec(
    upper: Sequence[float],
    lower: Sequence[float],
    trailing_edge_thickness: float = 0.0,
    name: str = "kulfan_custom",
) -> dict[str, Any]:
    """Doğrulanmış CST katsayılarını v1.2 ``planform.stations[].airfoil`` nesnesine çevirir."""
    up, lo, te = _validate_cst(upper, lower, trailing_edge_thickness, "kulfan")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"kulfan.name boş olmayan metin olmalı: {name!r}")
    return {
        "kind": "kulfan",
        "upper": list(up),
        "lower": list(lo),
        "trailing_edge_thickness": te,
        "name": name.strip(),
    }


@lru_cache(maxsize=128)
def _kulfan_polar_cached(
    upper: tuple[float, ...],
    lower: tuple[float, ...],
    trailing_edge_thickness: float,
    cl_target: float,
    re: float,
    mach: float,
) -> dict[str, Any]:
    """Önbellekli NeuralFoil polar özeti (yalnız düz sayılar / ``None``)."""
    af = _kulfan_airfoil_cached(upper, lower, trailing_edge_thickness, "kulfan_polar", 0.0)
    alphas = np.asarray(_POLAR_ALPHA_DEG, dtype=float)
    aero = af.get_aero_from_neuralfoil(alpha=alphas, Re=float(re), mach=float(mach))
    cl = np.asarray(aero["CL"], dtype=float).reshape(-1)
    cd = np.asarray(aero["CD"], dtype=float).reshape(-1)
    cm = np.asarray(aero["CM"], dtype=float).reshape(-1)
    conf = None
    if "analysis_confidence" in aero:
        conf_arr = np.asarray(aero["analysis_confidence"], dtype=float).reshape(-1)
        if conf_arr.size and np.all(np.isfinite(conf_arr)):
            conf = float(conf_arr.mean())
    if not (np.all(np.isfinite(cl)) and np.all(np.isfinite(cd))):
        raise ValueError("NeuralFoil Kulfan profili için sonlu olmayan polar döndürdü")

    cl0 = float(np.interp(0.0, alphas, cl))
    imax = int(np.argmax(cl))
    zero = np.where((cl[:-1] <= 0.0) & (cl[1:] >= 0.0))[0]
    if zero.size:
        i0 = int(zero[0])
        frac0 = (0.0 - cl[i0]) / (cl[i0 + 1] - cl[i0])
        cd0 = float(cd[i0] + frac0 * (cd[i0 + 1] - cd[i0]))
    else:
        cd0 = float(cd.min())
    target = np.where((cl[:-1] <= cl_target) & (cl[1:] >= cl_target))[0]
    if target.size:
        i = int(target[0])
        denom = cl[i + 1] - cl[i]
        frac = (cl_target - cl[i]) / denom if abs(denom) > 1e-12 else 0.0
        alpha_t: float | None = float(alphas[i] + frac * (alphas[i + 1] - alphas[i]))
        cd_t: float | None = float(cd[i] + frac * (cd[i + 1] - cd[i]))
        ld_t: float | None = float(cl_target / cd_t) if abs(cd_t) > 1e-12 else None
    else:
        alpha_t = None
        cd_t = None
        ld_t = None
    return {
        "ok": bool(cd0 > 0.0),
        "cl0": cl0,
        "cd0": cd0,
        "cm0": float(np.interp(0.0, alphas, cm)),
        "cd_min": float(cd.min()),
        "cl_max": float(cl[imax]),
        "alpha_cl_max_deg": float(alphas[imax]),
        "cl_target": float(cl_target),
        "cd_at_cl_target": cd_t,
        "ld_at_cl_target": ld_t,
        "alpha_deg_at_cl_target": alpha_t,
        "confidence": conf,
        "alpha_deg": [float(a) for a in alphas],
        "CL": [float(v) for v in cl],
        "CD": [float(v) for v in cd],
    }


def kulfan_polar_summary(
    upper: Sequence[float],
    lower: Sequence[float],
    trailing_edge_thickness: float = 0.0,
    *,
    cl_target: float = 0.45,
    re: float = _POLAR_DEFAULT_RE,
    mach: float = _POLAR_DEFAULT_MACH,
    name: str = "kulfan_custom",
) -> dict[str, Any]:
    """Kulfan profilinin NeuralFoil polar özeti (önbellekli).

    Returns:
        ``{"ok", "cl0", "cd0", "cm0", "cd_min", "cl_max", "alpha_cl_max_deg",
        "cl_target", "cd_at_cl_target", "ld_at_cl_target",
        "alpha_deg_at_cl_target", "confidence", "alpha_deg", "CL", "CD",
        "max_camber", "max_thickness", "name"}``. Hedef CL aralık dışında
        kalırsa hedefe bağlı alanlar ``None`` olur (NaN döndürülmez).
    """
    up, lo, te = _validate_cst(upper, lower, trailing_edge_thickness, "kulfan")
    cl_t = _real(cl_target, "kulfan_polar_summary.cl_target")
    re_v = _real(re, "kulfan_polar_summary.re")
    mach_v = _real(mach, "kulfan_polar_summary.mach")
    if re_v <= 0.0:
        raise ValueError(f"kulfan_polar_summary.re pozitif olmalı: {re_v}")
    if not 0.0 < mach_v <= 0.95:
        raise ValueError(f"kulfan_polar_summary.mach (0, 0.95] aralığında olmalı: {mach_v}")
    core = _kulfan_polar_cached(up, lo, te, cl_t, re_v, mach_v)
    af = _kulfan_airfoil_cached(up, lo, te, name if isinstance(name, str) and name else "k", 0.0)
    out = dict(core)
    out["alpha_deg"] = list(core["alpha_deg"])
    out["CL"] = list(core["CL"])
    out["CD"] = list(core["CD"])
    out["max_camber"] = float(af.max_camber())
    out["max_thickness"] = float(af.max_thickness())
    out["name"] = str(name)
    return out


def clear_kulfan_cache() -> None:
    """Kulfan profil ve polar önbelleklerini temizler (testler için)."""
    _kulfan_airfoil_cached.cache_clear()
    _kulfan_polar_cached.cache_clear()
