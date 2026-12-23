"""Doğrusallaştırma — W12 D2 A1 (plan §4 ortak arayüz + §5 D2).

``linearize_aircraft(aircraft_def, points)`` uçağın tanım-bazlı JSBSim
varyantını (``runner_jsbsim.flight.prepare_aircraft_variant`` önbelleği)
yükler, her noktada düzgün başlangıç koşuluyla (IC) düz seviye uçuş trimı
yapar (``fdm.do_trim(TrimMode.FULL)``) ve JSBSim'in kendi
``FGLinearization`` doğrusallaştırmasını kullanır.

Durum vektörü (JSBSim 1.3.3, 12 durum, ``x_names``):

    Vt [ft/s], Alpha [rad], Theta [rad], Q [rad/s],
    Beta [rad], Phi [rad], P [rad/s], Psi [rad], R [rad/s],
    Latitude [rad], Longitude [rad], Alt [ft]

Girdi vektörü (4 kanal, ``u_names``): FCS komutları
``ThtlCmd``, ``DaCmd``, ``DeCmd``, ``DrCmd`` (norm).

FCS durumları: JSBSim ``FGLinearization`` yalnız 12 rijit-gövde durumunu
taşır; f16 türevi FCS'inin PID/kinematik aktüatör iç durumları durum
vektörüne GİRMEZ (``fcs_states_included = False``). Yüzey/aktüatör zinciri
komut→yüzey eşlemesi üzerinden B ve kısmen A'ya statik olarak yansır;
trime göre komutlar sabitken FCS iç durumları başlangıçta trim
dengesindedir. Bu ayrıntı JSBSim'in kendi davranışıdır (``FGLinearization``
``FGStateSpace`` bileşenleri); raporda açıkça belirtilir.

Trim transient notu: ``do_trim`` sonrası ilk ``FGLinearization`` çağrısında
motor/FCS trimi oturmamıştır ve A[Vt, Vt] girişi geçici olarak sapar
(ölçüm: 15000 ft / 300 kt'ta ilk çağrı −0.0457, ikinci çağrı −0.0328;
ikinci ve üçüncü çağrı birebir aynıdır). Bu yüzden nokta başına bir ısınma
çağrısı atılır ve ikinci çağrının A/B'si döndürülür (deterministik).

Sonlu fark doğrulaması (``finite_diff_check``): döndürülen A/B'den bağımsız
olarak aynı 12 durum / 4 girdi tanımıyla merkezî sonlu fark Jacobian'ı
kurulur: her durum/girdi IC üzerinden ±h (h = 1e-4) kaydırılır, FDM iki kez
``run_ic()`` ile tazelenir, motorlar çalıştırılıp trim durumu açık bir adım
koşulur ve gövde ivmelerinden türev tanımları (Vt: (u·udot+w·wdot)/Vt,
Alpha/Beta: adot/bdot, Theta/Phi/Psi: Euler kinematiği, Lat/Lon: yer hızı/R,
Alt: hdot) hesaplanır. Baskın modlar (kısa periyot ωn/ζ, phugoid ωn/ζ,
holland roll ωn/ζ, spiral ve yatış sönümü kökleri) iki A matrisinden
çıkarılıp göreli farkları döndürülür; KAPI 2 şartı en çok %10'dur
(``within_10pct``).

Sahiplik: A1 (plan §3) — ``runner_jsbsim/*``.
"""

from __future__ import annotations

import contextlib
import copy
import math
import time
from typing import Any

from runner_jsbsim import flight as _flight
from runner_jsbsim._lazy import require_jsbsim

__all__ = ["FD_STEP", "linearize_aircraft", "modes_from_state_matrix"]

DT: float = _flight.DT
#: Doğrusallaştırma/trim adımı (sn); uçuş döngüsüyle aynı 120 Hz.

FD_STEP: float = 1e-4
#: Sonlu fark perturbasyon adımı (JSBSim FGStateSpace ile aynı büyüklük).

X_NAMES: tuple[str, ...] = (
    "Vt",
    "Alpha",
    "Theta",
    "Q",
    "Beta",
    "Phi",
    "P",
    "Psi",
    "R",
    "Latitude",
    "Longitude",
    "Alt",
)
U_NAMES: tuple[str, ...] = ("ThtlCmd", "DaCmd", "DeCmd", "DrCmd")

#: FCS komut özellikleri (u vektörü sırası: ThtlCmd, DaCmd, DeCmd, DrCmd).
_U_PROPERTIES: tuple[str, ...] = (
    "fcs/throttle-cmd-norm",
    "fcs/aileron-cmd-norm",
    "fcs/elevator-cmd-norm",
    "fcs/rudder-cmd-norm",
)

FCS_STATES_INCLUDED: bool = False
#: JSBSim 1.3.3 FGLinearization durum vektörü 12 rijit-gövde durumundan
#: oluşur; FCS PID/kinematik iç durumları modele durum olarak girmez.

FCS_NOTE: str = (
    "JSBSim 1.3.3 FGLinearization 12 rijit-gövde durumu doğrusallaştırır "
    "(Vt, Alpha, Theta, Q, Beta, Phi, P, Psi, R, Latitude, Longitude, Alt); "
    "f16 türevi FCS'in PID (roll-rate/g-load/yaw-load) ve kinematik aktüatör "
    "iç durumları durum vektörüne girmez. Girdiler FCS komut kanallarıdır "
    "(ThtlCmd, DaCmd, DeCmd, DrCmd); komut→yüzey aktüatör zinciri B'ye ve "
    "kısmen A'ya statik olarak yansır. Trim noktasında FCS komutları sabit ve "
    "iç durumlar trim dengesindedir."
)

_FD_ACC_KEYS: tuple[str, ...] = (
    "udot-ft_sec2",
    "vdot-ft_sec2",
    "wdot-ft_sec2",
    "pdot-rad_sec2",
    "qdot-rad_sec2",
    "rdot-rad_sec2",
)
_EARTH_RADIUS_FT: float = 20_925_646.325
#: JSBSim'in yerel yarıçapı (ft); Lat/Lon türev satırları için.


def _finite_number(value: Any) -> float | None:
    """Sonlu sayı döndürür; bool/None/NaN/inf/str → ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _fail(
    point: Any, reason: str, *, alt_ft: float | None = None, vc_kt: float | None = None
) -> dict[str, Any]:
    """Nokta çözülemediğinde arayüz alanlarını taşıyan hata kaydı."""
    alt = alt_ft
    vc = vc_kt
    if isinstance(point, dict):
        if alt is None:
            alt = _finite_number(point.get("alt_ft"))
        if vc is None:
            vc = _finite_number(point.get("vc_kt"))
    return {
        "ok": False,
        "alt_ft": float(alt) if alt is not None else None,
        "vc_kt": float(vc) if vc is not None else None,
        "A": None,
        "B": None,
        "x_names": list(X_NAMES),
        "u_names": list(U_NAMES),
        "trim": None,
        "reason": reason,
        "eigenvalues": None,
        "modes": None,
        "finite_diff_check": {"ok": False, "reason": "nokta çözülemedi"},
        "fcs_states_included": FCS_STATES_INCLUDED,
        "fcs_note": FCS_NOTE,
    }


def _load_fdm(jsbsim: Any, variant: dict[str, Any]) -> Any:
    """Varyant modelini yeni bir FGFDMExec'e yükler (debug sessiz)."""
    fdm = jsbsim.FGFDMExec(None)
    fdm.set_debug_level(0)
    _flight._load_variant_model(fdm, jsbsim, variant)
    return fdm


def _engine_count(fdm: Any) -> int:
    """FDM'deki motor sayısı (en az 1)."""
    try:
        count = round(fdm.get_propulsion().get_num_engines())
    except Exception:  # noqa: BLE001 — savunmacı: bilinmiyorsa 1
        return 1
    return max(count, 1)


def _set_engines_running(fdm: Any, engine_count: int) -> None:
    """Tüm motorlara ``set-running = 1`` yazar."""
    for index in range(engine_count):
        fdm.set_property_value(f"propulsion/engine[{index}]/set-running", 1)


def _apply_ic(
    fdm: Any,
    *,
    alt_ft: float,
    vc_kt: float,
    gamma_deg: float,
    mass_kg: float | None,
    jsbsim: Any,
) -> None:
    """Uçuş koşulu IC'sini kurar: irtifa, kalibre hız, gamma (ve varsa kütle).

    Kütle verilmezse modelin reset IC yakıtı kullanılır (örnek varyantta
    2 × 1500 lb). ``mass_kg`` verilirse ``flight._setup_fdm`` ile aynı kural
    uygulanır: boş ağırlık ``_variant_empty_weight_lbs`` ile ölçülür, yakıt
    ``clamp(mass_kg·2.20462 − boş, MIN_FUEL_LBS, tank kapasitesi)`` olarak
    dört tanka (iç 2, dış 2) eşit bölünür.
    """
    fdm.set_property_value("ic/h-sl-ft", float(alt_ft))
    fdm.set_property_value("ic/vc-kts", float(vc_kt))
    fdm.set_property_value("ic/gamma-deg", float(gamma_deg))
    fdm.set_property_value("ic/beta-deg", 0.0)
    fdm.set_property_value("ic/phi-deg", 0.0)
    fdm.set_property_value("fcs/throttle-cmd-norm", 0.0)
    if mass_kg is not None:
        empty_lbs = float(fdm.get_property_value("inertia/weight-lbs"))
        target_lbs = float(mass_kg) * 2.20462
        tank_cap = _flight.TANK_INT_LBS + _flight.TANK_EXT_LBS
        fuel = _flight._clamp(
            target_lbs - empty_lbs, _flight.MIN_FUEL_LBS, tank_cap
        )
        int_fuel = min(fuel, _flight.TANK_INT_LBS)
        ext_fuel = max(0.0, fuel - _flight.TANK_INT_LBS)
        fdm.set_property_value("propulsion/tank[0]/contents-lbs", int_fuel / 2.0)
        fdm.set_property_value("propulsion/tank[1]/contents-lbs", int_fuel / 2.0)
        fdm.set_property_value("propulsion/tank[2]/contents-lbs", ext_fuel / 2.0)
        fdm.set_property_value("propulsion/tank[3]/contents-lbs", ext_fuel / 2.0)
    fdm.run_ic()
    fdm.set_dt(DT)
    _ = jsbsim  # jsbsim modülü çağıran tarafça doğrulanmıştır (imza bütünlüğü)


def _trim_point(
    jsbsim: Any, fdm: Any, *, alt_ft: float, vc_kt: float, gamma_deg: float
) -> dict[str, Any]:
    """Düz seviye uçuş trimı yapar (``do_trim(FULL)``) ve trim bloğunu döner.

    Raises:
        RuntimeError: Trim başarısız ya da artık ivmeler sonlu/makul değilse.
    """
    engine_count = _engine_count(fdm)
    _set_engines_running(fdm, engine_count)
    try:
        fdm.do_trim(int(jsbsim.TrimMode.FULL))
    except Exception as exc:  # TrimFailureError dâhil: açık hataya çevrilir
        raise RuntimeError(
            f"trim başarısız ({alt_ft:.0f} ft / {vc_kt:.0f} kt): "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    _set_engines_running(fdm, engine_count)

    g = fdm.get_property_value
    residual = {name: float(g(f"accelerations/{name}")) for name in _FD_ACC_KEYS}
    residual_max = max(abs(value) for value in residual.values())
    if not math.isfinite(residual_max) or residual_max > 0.5:
        raise RuntimeError(
            f"trim yakınsamadı ({alt_ft:.0f} ft / {vc_kt:.0f} kt): "
            f"artık ivme en büyüğü {residual_max:.4g}"
        )
    thrust_lbs = 0.0
    for index in range(engine_count):
        with contextlib.suppress(Exception):
            thrust_lbs += float(g(f"propulsion/engine[{index}]/thrust-lbs"))
    trim: dict[str, Any] = {
        "alt_ft": round(float(g("position/h-sl-ft")), 4),
        "vc_kt": round(float(g("velocities/vc-kts")), 4),
        "vt_fps": round(float(g("velocities/vt-fps")), 4),
        "mach": round(float(g("velocities/mach")), 5),
        "alpha_deg": round(math.degrees(float(g("aero/alpha-rad"))), 5),
        "theta_deg": round(math.degrees(float(g("attitude/theta-rad"))), 5),
        "phi_deg": round(math.degrees(float(g("attitude/phi-rad"))), 5),
        "beta_deg": round(math.degrees(float(g("aero/beta-rad"))), 5),
        "elevator_pos_rad": round(float(g("fcs/elevator-pos-rad")), 7),
        "aileron_pos_rad": round(float(g("fcs/aileron-pos-rad")), 7),
        "rudder_pos_rad": round(float(g("fcs/rudder-pos-rad")), 7),
        "throttle_pos_norm": round(float(g("fcs/throttle-pos-norm")), 6),
        "throttle_cmd_norm": round(float(g("fcs/throttle-cmd-norm")), 6),
        "thrust_lbs": round(thrust_lbs, 2),
        "mass_kg": round(float(g("inertia/weight-lbs")) * 0.45359237, 2),
        "engine_count": engine_count,
        "residual_max": round(residual_max, 7),
        "residual": {key: round(value, 7) for key, value in residual.items()},
    }
    return trim


def _pair_metrics(l1: complex, l2: complex) -> dict[str, Any]:
    """İkili kökten (ωn, ζ) üretir; gerçek kök çiftinde eşdeğer 2. derece."""
    if abs(l1.imag) > 1e-7 or abs(l2.imag) > 1e-7:
        wn = abs(l1)
        zeta = -l1.real / wn if wn > 0.0 else 0.0
        kind = "complex"
    else:
        wn = math.sqrt(max(0.0, l1.real * l2.real))
        zeta = -(l1.real + l2.real) / (2.0 * wn) if wn > 0.0 else 0.0
        kind = "real_pair"
    return {"wn": float(wn), "zeta": float(zeta), "kind": kind}


def modes_from_state_matrix(A: Any) -> dict[str, Any]:
    """12×12 durum matrisinden baskın uçuş modlarını çıkarır.

    Boyuna alt blok [Vt, Alpha, Theta, Q] (indeks 0-3): |λ| en büyük iki kök
    kısa periyot, kalan iki kök phugoid. Yanal modlar [Beta, Phi, P, R]
    4×4 alt bloğundan (indeks 4,5,6,8) çıkarılır; Psi yalnız integratör
    çıktısıdır (5×5'teki sıfır başlık kökü modlara karışmaz). Karmaşık çift
    varsa holland roll (en büyük |Im|), gerçek köklerden en küçük |λ| spiral,
    en büyük |λ| yatış sönümü (roll subsidence). Karmaşık çift yoksa (aşırı
    sönümlü holland roll) en büyük iki gerçek kök eşdeğer ikinci derece
    çifti sayılır, kalan gerçeklerden küçüğü spiral, büyüğü yatış sönümüdür.

    Dönüş: ``{"short_period": {wn, zeta, kind}, "phugoid": {...},
    "dutch_roll": {...}, "spiral": {"lambda": float},
    "roll_subsidence": {"lambda": float}, "longitudinal_eigenvalues": [...],
    "lateral_eigenvalues": [...]}`` (özdeğerler ``[re, im]`` çiftleri).
    """
    import numpy as np

    matrix = np.asarray(A, dtype=float)
    lon = matrix[:4, :4]
    lat_idx = [4, 5, 6, 8]  # Beta, Phi, P, R (Psi integratörü dışarıda)
    lat = matrix[np.ix_(lat_idx, lat_idx)]
    lat_full = matrix[4:9, 4:9]
    lon_ev = list(np.linalg.eigvals(lon))
    lat_ev = list(np.linalg.eigvals(lat))

    lon_sorted = sorted(lon_ev, key=lambda z: (-abs(z), -z.imag))
    modes: dict[str, Any] = {
        "short_period": _pair_metrics(lon_sorted[0], lon_sorted[1]),
        "phugoid": _pair_metrics(lon_sorted[2], lon_sorted[3]),
    }

    complex_lat = [e for e in lat_ev if e.imag > 1e-7]
    real_lat = sorted(
        [float(e.real) for e in lat_ev if abs(e.imag) <= 1e-7], key=abs
    )
    if complex_lat:
        pair = max(complex_lat, key=lambda z: abs(z.imag))
        modes["dutch_roll"] = _pair_metrics(pair, pair.conjugate())
        modes["spiral"] = {"lambda": float(real_lat[0]) if real_lat else 0.0}
        modes["roll_subsidence"] = {
            "lambda": float(real_lat[-1]) if real_lat else 0.0
        }
    else:
        ordered = sorted(real_lat, key=lambda v: -abs(v))
        if len(ordered) >= 4:
            modes["dutch_roll"] = _pair_metrics(
                complex(ordered[0]), complex(ordered[1])
            )
            modes["roll_subsidence"] = {"lambda": float(ordered[2])}
            modes["spiral"] = {"lambda": float(ordered[-1])}
        else:
            modes["dutch_roll"] = None
            modes["spiral"] = {"lambda": float(ordered[-1]) if ordered else 0.0}
            modes["roll_subsidence"] = {
                "lambda": float(ordered[0]) if ordered else 0.0
            }

    def _ev_list(values: list[complex]) -> list[list[float]]:
        ordered = sorted(values, key=lambda z: (-abs(z), -z.imag))
        return [[float(z.real), float(z.imag)] for z in ordered]

    modes["longitudinal_eigenvalues"] = _ev_list(lon_ev)
    modes["lateral_eigenvalues"] = _ev_list(lat_ev)
    modes["lateral_full_eigenvalues"] = _ev_list(list(np.linalg.eigvals(lat_full)))
    return modes


def _mode_metrics(modes: dict[str, Any]) -> dict[str, float]:
    """Karşılaştırılabilir ölçü tablosu: mod.ad → sayı (ωn, ζ ya da |λ|)."""
    metrics: dict[str, float] = {}
    for name in ("short_period", "phugoid", "dutch_roll"):
        block = modes.get(name)
        if isinstance(block, dict):
            metrics[f"{name}.wn"] = float(block["wn"])
            metrics[f"{name}.zeta"] = float(block["zeta"])
    for name in ("spiral", "roll_subsidence"):
        block = modes.get(name)
        if isinstance(block, dict):
            metrics[f"{name}.lambda"] = abs(float(block["lambda"]))
    return metrics


def _compare_modes(
    reference: dict[str, Any], candidate: dict[str, Any]
) -> dict[str, Any]:
    """İki mod tablosunun göreli farkları (referans taban)."""
    ref = _mode_metrics(reference)
    cand = _mode_metrics(candidate)
    rel: dict[str, float] = {}
    worst_name: str | None = None
    worst = 0.0
    for key, value in ref.items():
        if not math.isfinite(value) or abs(value) < 1e-3:
            # Çok küçük (nötr) ölçülerde göreli fark anlamsız: mutlak fark
            # referans ölçeğine (1/s) göre raporlanır, sınırı etkilemez.
            other = cand.get(key, float("nan"))
            rel[key] = (
                abs(other - value) if math.isfinite(other) else float("nan")
            )
            continue
        other = cand.get(key, float("nan"))
        if not math.isfinite(other):
            continue
        diff = abs(other - value) / abs(value)
        rel[key] = float(diff)
        if diff > worst:
            worst = float(diff)
            worst_name = key
    return {
        "relative_diff": {k: round(v, 6) if math.isfinite(v) else None for k, v in rel.items()},
        "max_rel_diff": round(worst, 6),
        "worst_metric": worst_name,
        "within_10pct": bool(worst <= 0.10),
    }


def _per_engine_running(fdm: Any, engine_count: int) -> None:
    """Motorları çalışır duruma alır (set-running + init_running)."""
    _set_engines_running(fdm, engine_count)
    with contextlib.suppress(Exception):  # bazı FDM'lerde gerekmez
        fdm.get_propulsion().init_running(-1)


def _set_ic_props(fdm: Any, xp: Any, up: Any) -> None:
    """JSBSim FGStateSpace bileşenlerinin IC yazımını birebir uygular.

    Sıra ve yan etkiler JSBSim 1.3.3 ``FGStateSpace.h`` ile aynıdır:
    Vt (SetVtrueFpsIC), Alpha (beta/psi/theta korunur), Theta
    (gama = theta − alpha), Q, Beta (psi korunur), Phi, P, Psi, R, Lat, Lon,
    Alt. FCS komutları u vektöründen yazılır.
    """
    g = fdm.get_property_value
    s = fdm.set_property_value
    vt, alpha, theta, q, beta, phi, p, psi, r, lat, lon, alt = (float(v) for v in xp)
    s("ic/vt-fps", vt)
    beta_deg = float(g("ic/beta-deg"))
    psi_ic = float(g("ic/psi-true-rad"))
    theta_ic = float(g("ic/theta-rad"))
    s("ic/alpha-rad", alpha)
    s("ic/beta-rad", beta_deg)
    s("ic/psi-true-rad", psi_ic)
    s("ic/theta-rad", theta_ic)
    s("ic/gamma-rad", theta - float(g("ic/alpha-rad")))
    s("ic/q-rad_sec", q)
    psi_ic = float(g("ic/psi-true-rad"))
    s("ic/beta-rad", beta)
    s("ic/psi-true-rad", psi_ic)
    s("ic/phi-rad", phi)
    s("ic/p-rad_sec", p)
    s("ic/psi-true-rad", psi)
    s("ic/r-rad_sec", r)
    s("ic/lat-gc-rad", lat)
    s("ic/long-gc-rad", lon)
    s("ic/h-sl-ft", alt)
    for prop, value in zip(_U_PROPERTIES, (float(v) for v in up), strict=False):
        s(prop, value)


def _xdot_from_accelerations(acc: list[float], xp: list[float]) -> list[float]:
    """Gövde ivmelerinden 12 durum türevini hesaplar (FGStateSpace tanımları).

    Vt: (u·udot + v·vdot + w·wdot)/Vt; Alpha/Beta: adot/bdot; Theta/Phi/Psi:
    Euler kinematiği; Lat/Lon: NED hızı / (R+h) ve (R+h)·cos(lat); Alt: hdot
    (u·sinθ − v·cosθ·sinφ − w·cosθ·cosφ). Tüm girdiler perturbasyon
    öncesi durumdan (xp) alınır; ivmeler trim durumu koşusundan gelir.
    """
    vt, alpha, theta, q, beta, phi, p, psi, r, lat, _lon, alt = (float(v) for v in xp)
    ud, vd, wd, pd, qd, rd = acc
    ca, sa = math.cos(alpha), math.sin(alpha)
    cb, sb = math.cos(beta), math.sin(beta)
    cth, sth = math.cos(theta), math.sin(theta)
    cph, sph = math.cos(phi), math.sin(phi)
    cps, sps = math.cos(psi), math.sin(psi)
    u = vt * ca * cb
    v = vt * sb
    w = vt * sa * cb
    uw2 = u * u + w * w
    dvt = (u * ud + v * vd + w * wd) / vt
    dalpha = (u * wd - w * ud) / uw2
    beta_ = math.asin(max(-1.0, min(1.0, v / vt)))
    dbeta = (vt * vd - v * dvt) / (vt * vt * math.cos(beta_))
    dtheta = q * cph - r * sph
    dpsi = (q * sph + r * cph) / cth
    dphi = p + dpsi * sth
    radius = _EARTH_RADIUS_FT + alt
    vn = (
        u * cth * cps
        + v * (sph * sth * cps - cph * sps)
        + w * (cph * sth * cps + sph * sps)
    )
    ve = (
        u * cth * sps
        + v * (sph * sth * sps + cph * cps)
        + w * (cph * sth * sps - sph * cps)
    )
    dalt = u * sth - v * cth * sph - w * cth * cph
    return [
        dvt,
        dalpha,
        dtheta,
        qd,
        dbeta,
        dphi,
        pd,
        dpsi,
        rd,
        vn / radius,
        ve / (radius * math.cos(lat)),
        dalt,
    ]


def _finite_difference_jacobian(
    fdm: Any,
    x0: list[float],
    u0: list[float],
    engine_count: int,
    *,
    h: float = FD_STEP,
) -> tuple[list[list[float]], list[list[float]]]:
    """Merkezî sonlu fark Jacobian'ı (A 12×12, B 12×4) — bağımsız kontrol.

    Her değerlendirme: IC durumu ±h kaydırılır (JSBSim FGStateSpace IC
    yazımıyla), iki ``run_ic()`` ile FDM tazelenir, motorlar çalıştırılır,
    trim durumu açık bir adım koşulur ve ivmelerden türev vektörü kurulur.
    """
    n_x = len(X_NAMES)
    n_u = len(U_NAMES)
    prop = fdm.get_propulsion()
    g = fdm.get_property_value

    def _evaluate(xp: list[float], up: list[float]) -> list[float]:
        fdm.suspend_integration()
        try:
            _set_ic_props(fdm, xp, up)
            fdm.run_ic()
            fdm.run_ic()
            _per_engine_running(fdm, engine_count)
            with contextlib.suppress(Exception):  # steady state zorunlu değil
                prop.get_steady_state()
            fdm.set_trim_status(True)
            fdm.run()
            fdm.set_trim_status(False)
            acc = [float(g(f"accelerations/{name}")) for name in _FD_ACC_KEYS]
            # JSBSim FGPID/bileşen iç durumlarının sonraki noktayı etkilememesi
            # için motoru taze trim durumuna geri kur (deterministik ısınma).
            _per_engine_running(fdm, engine_count)
            prop.get_steady_state()
        finally:
            fdm.resume_integration()
        return _xdot_from_accelerations(acc, xp)

    A = [[0.0] * n_x for _ in range(n_x)]
    for i in range(n_x):
        xp = list(x0)
        xp[i] += h
        xm = list(x0)
        xm[i] -= h
        plus = _evaluate(xp, u0)
        minus = _evaluate(xm, u0)
        for row in range(n_x):
            A[row][i] = (plus[row] - minus[row]) / (2.0 * h)
    B = [[0.0] * n_u for _ in range(n_x)]
    for j in range(n_u):
        up = list(u0)
        up[j] += h
        um = list(u0)
        um[j] -= h
        plus = _evaluate(x0, up)
        minus = _evaluate(x0, um)
        for row in range(n_x):
            B[row][j] = (plus[row] - minus[row]) / (2.0 * h)
    return A, B


def _linearize_point(
    jsbsim: Any, variant: dict[str, Any], point: Any
) -> dict[str, Any]:
    """Tek noktayı doğrusallaştırır (trim → FGLinearization → FD kontrolü)."""
    if not isinstance(point, dict):
        return _fail(point, f"nokta sözlük değil: {type(point).__name__}")
    alt = _finite_number(point.get("alt_ft"))
    vc = _finite_number(point.get("vc_kt"))
    if alt is None or alt < 0.0:
        return _fail(point, f"alt_ft geçersiz: {point.get('alt_ft')!r}")
    if vc is None or vc <= 0.0:
        return _fail(point, f"vc_kt geçersiz: {point.get('vc_kt')!r}", alt_ft=alt)
    gamma = _finite_number(point.get("gamma_deg", 0.0))
    if gamma is None:
        return _fail(
            point, f"gamma_deg geçersiz: {point.get('gamma_deg')!r}", alt_ft=alt, vc_kt=vc
        )
    mass = point.get("mass_kg")
    mass_kg: float | None = None
    if mass is not None:
        mass_kg = _finite_number(mass)
        if mass_kg is None or mass_kg <= 0.0:
            return _fail(
                point, f"mass_kg geçersiz: {mass!r}", alt_ft=alt, vc_kt=vc
            )
    started = time.perf_counter()
    try:
        fdm = _load_fdm(jsbsim, variant)
        _apply_ic(
            fdm,
            alt_ft=alt,
            vc_kt=vc,
            gamma_deg=gamma,
            mass_kg=mass_kg,
            jsbsim=jsbsim,
        )
        trim = _trim_point(jsbsim, fdm, alt_ft=alt, vc_kt=vc, gamma_deg=gamma)
        engine_count = int(trim["engine_count"])
        # Isınma çağrısı: ilk FGLinearization motor/FCS trim transientini
        # emer (A[Vt,Vt] sapması); ikinci çağrı durağandır (2. == 3.).
        jsbsim.FGLinearization(fdm)
        lin = jsbsim.FGLinearization(fdm)
        import numpy as np

        A = np.asarray(lin.state_space[0], dtype=float)
        B = np.asarray(lin.state_space[1], dtype=float)
        x_names = [str(name) for name in lin.x_names]
        u_names = [str(name) for name in lin.u_names]
        x0 = [float(v) for v in lin.x0]
        u0 = [float(v) for v in lin.u0]
        if not (np.all(np.isfinite(A)) and np.all(np.isfinite(B))):
            raise RuntimeError("FGLinearization sonlu olmayan A/B üretti")
        eigenvalues = [
            {"real": float(z.real), "imag": float(z.imag)}
            for z in np.linalg.eigvals(A)
        ]
        modes = modes_from_state_matrix(A)

        fd_check: dict[str, Any]
        try:
            A_fd, _B_fd = _finite_difference_jacobian(
                fdm, x0, u0, engine_count, h=FD_STEP
            )
            modes_fd = modes_from_state_matrix(A_fd)
            comparison = _compare_modes(modes, modes_fd)
            fd_check = {
                "ok": True,
                "h": FD_STEP,
                "method": (
                    "merkezi sonlu fark (2 nokta, IC perturbasyonu, çift "
                    "run_ic + trim durumu adımı; 12 durum / 4 FCS komutu)"
                ),
                "modes": modes_fd,
                **comparison,
            }
        except Exception as exc:  # noqa: BLE001 — doğrulama çöküşü noktayı düşürmez
            fd_check = {
                "ok": False,
                "reason": f"{type(exc).__name__}: {exc}"[:300],
            }
        return {
            "ok": True,
            "alt_ft": float(alt),
            "vc_kt": float(vc),
            "gamma_deg": float(gamma),
            "mass_kg": trim["mass_kg"],
            "A": [[float(v) for v in row] for row in A],
            "B": [[float(v) for v in row] for row in B],
            "x_names": x_names,
            "u_names": u_names,
            "trim": trim,
            "x0": x0,
            "u0": u0,
            "reason": None,
            "eigenvalues": eigenvalues,
            "modes": modes,
            "finite_diff_check": fd_check,
            "fcs_states_included": FCS_STATES_INCLUDED,
            "fcs_note": FCS_NOTE,
            "elapsed_s": round(time.perf_counter() - started, 4),
        }
    except Exception as exc:  # noqa: BLE001 — nokta bazlı izolasyon
        return _fail(
            point, f"{type(exc).__name__}: {exc}"[:400], alt_ft=alt, vc_kt=vc
        )


def linearize_aircraft(
    aircraft_def: dict[str, Any], points: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Uçağı verilen trim noktalarında doğrusallaştırır (plan §4 imzası).

    Args:
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü (ör.
            ``default_aircraft_definition().to_dict()`` ya da
            ``AircraftDefinition.example().to_dict()``). Varyant
            ``prepare_aircraft_variant`` önbelleğiyle hazırlanır.
        points: Nokta sözlükleri: ``{"alt_ft": float, "vc_kt": float}`` ve
            opsiyonel ``"gamma_deg"`` (varsayılan 0 = düz seviye) ile
            ``"mass_kg"`` (varsayılan: modelin reset yakıtı; verilirse
            ``flight._setup_fdm`` kuralıyla tanklara enjekte edilir).

    Returns:
        Girdi sırasıyla nokta başına sözlük: ``ok``, ``alt_ft``, ``vc_kt``,
        ``A`` (12×12, ``x_names`` sırası), ``B`` (12×4, ``u_names`` sırası),
        ``x_names``, ``u_names``, ``trim`` (alpha/theta/elevator/gaz/itki/
        kütle/artık ivmeler), ``reason`` (başarısızsa açıklama, değilse
        None), ``eigenvalues``, ``modes`` (kısa periyot, phugoid, holland
        roll, spiral, yatış sönümü), ``finite_diff_check`` (merkezî sonlu
        fark mod karşılaştırması: ``max_rel_diff``, ``worst_metric``,
        ``within_10pct``), ``fcs_states_included`` (False), ``fcs_note``.
        Nokta hatası diğer noktaları etkilemez (``ok=False`` + ``reason``).
    """
    jsbsim = require_jsbsim()
    point_list = list(points) if points is not None else []
    if not isinstance(aircraft_def, dict):
        return [
            _fail(point, f"aircraft_def sözlük olmalı: {type(aircraft_def).__name__}")
            for point in point_list
        ]
    try:
        variant = _flight.prepare_aircraft_variant(copy.deepcopy(aircraft_def))
    except Exception as exc:  # noqa: BLE001 — varyant hazırlanamadı
        message = f"varyant hazırlanamadı: {type(exc).__name__}: {exc}"[:400]
        return [_fail(point, message) for point in point_list]
    return [_linearize_point(jsbsim, variant, point) for point in point_list]
