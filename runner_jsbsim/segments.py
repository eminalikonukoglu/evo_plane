"""Görev parçası koşumu — W12 D2 A1 (plan §4 ortak arayüz + §5 D2).

``run_segment(kind, scenario, autopilot_def, aircraft_def)`` tam görevi
uçmadan görevin ilgili bölümünü tek başına, deterministik gerçek JSBSim +
``PX4Twin`` twin-real (``use_twin_commands=True``) + taban otopilot yoluyla
koşar. Uçuş döngüsü ``flight.run_flight``'ın kendisidir (``_segment`` iç
parametresi): aynı 120 Hz döngü, aynı FCS/otopilot/ikiz/flare/go-around
mantığı; yalnız başlangıç IC'si, başlangıç fazı ve bitiş koşulu değişir.
Telemetri/CSV yazılmaz, ``cruise_speedup`` kullanılmaz.

Parçalar (başlangıç IC'si senaryonun ``phases`` profilinden türetilir;
``scenario.phases`` yoksa ``FULL_MISSION``):

* ``"takeoff"`` — KALKIS fazının tamamı + TIRMANIS fazının ilk 10 saniyesi
  (``TAKEOFF_CLIMB_LEAD_S``). Başlangıç: FDM'nin pist başı reset IC'si
  (pist hizasında, yerde, 5,5 ft; hız 0) — tam görevin kalkışıyla aynı.
* ``"approach"`` — YAKLASMA fazının girişinden (``phase_start[4]``) itibaren
  yaklaşma + iniş; temas + 0,5 sn iniş-G penceresi tamamlanınca biter.
  Başlangıç IC'si: irtifa = ALCALMA fazı hedef irtifası (``alt_targets[3]``;
  varsayılan 8000 ft — güvenli irtifa), hız = ALCALMA hedef hızı
  (``spd_targets[3]``; varsayılan 300 kt), gamma = 0 (düz uçuş), pist
  merkez hattı (reset lat/lon, pist yönü).
* ``"descent"`` — W12 D2 ek parça (A2 sentezi tam görev iniş enerjisi için):
  ALCALMA fazının girişinden (``phase_start[3]``) itibaren faz 3 → 4 → 5 ve
  temas koşulur (sim ~300 s). Başlangıç IC'si: irtifa = SEYIR fazı hedef
  irtifası (``alt_targets[2]``; varsayılan 22 000 ft), hız = SEYIR hedef hızı
  (``spd_targets[2]``; varsayılan 450 kt), gamma = 0, pist merkez hattı.
  Temas + 0,5 sn iniş-G penceresi tamamlanınca biter; ``outcome_ok``
  approach/flare ile aynı iniş kalitesi tanımıdır.
* ``"flare"`` — son yaklaşma/flare penceresi: başlangıç zamanı INIS fazının
  bitişinden ``FLARE_LEAD_S = 12,0`` sn önce (``mission_end_s − 12``; INIS
  başlangıcından öne alınmaz), temasa kadar koşar. Başlangıç IC'si profilden
  türetilir: flare irtifası = yaklaşma hedef irtifasının %6'sı
  (``alt_targets[4] × FLARE_ALT_FRAC``; varsayılan 1500 × 0,06 = 90 ft AGL;
  [50, 100] ft bandına kırpılır), hız = yaklaşma hedef hızı + 20 kt
  (``spd_targets[4] + FLARE_SPEED_MARGIN_KT``; varsayılan 180 + 20 = 200 kt),
  süzülüş açısı ``FLARE_GAMMA_DEG = −2,0°``; pist hizasında. Bu pencere taban
  uçakta ~10–15 s sürer ve flare yasası/iniş kalitesi için ayırt edicidir.

``ok`` = parça koşabildi (istisna yok); ``outcome_ok`` = parça hedefi
sağlandı (ham metrikler her zaman döner):

* takeoff: kaza/go-around yok, uçak TIRMANIS fazına geçti (``phase ≥ 1``),
  pencere sonunda AGL ≥ 150 ft ve hız ≥ 130 kt, temasa geri dönüş yok.
* approach / flare / descent: temas var (``touchdown``), kaza/go-around yok,
  temas hızı hatası ``|td_speed_error_kt| ≤ 15 kt`` (plan §9 hedefi 150 kt,
  A4 güvenlik eşiği), temas batışı ``sink_rate_ms ≤ 3,0 m/s`` (≈ 590 fpm; A3
  INIS kapısı 10,1 ft/s ≈ 3,08 m/s) ve ``max_g_land ≤ 3,0`` (sert iniş
  eşiği). W12 D2: ``descent`` (faz 3-5) da bu iniş kalitesi tanımını kullanır.

W12 D2 notu: ``descent`` parçası A2'nin ``px4_twin/synthesis.py`` tam görev
iniş enerjisi değerlendirmesi için eklendi; ``flare_authority="twin"``
otopilot tanımıyla çağrıldığında flare yetkisi ikizdedir (``flight.py``
W12 D2 bayrağı).

Dönüş sözlüğü (sabit anahtarlar): ``ok, kind, duration_s, outcome_ok,
touchdown, touchdown_speed_kt, td_speed_error_kt, sink_rate_ms, max_g,
fuel_used_kg, distance_nm, fuel_per_nm_kg, speed_track_rms_kt,
alt_track_rms_ft, control_saturation_frac, reason, elapsed_s`` (ek olarak
``max_g_land, go_around, ga_reason, crashed`` bilgi alanları).

Sahiplik: A1 (plan §3) — ``runner_jsbsim/*``.
"""

from __future__ import annotations

import time
from typing import Any

from runner_jsbsim import flight as _flight

__all__ = [
    "FLARE_ALT_FRAC",
    "FLARE_GAMMA_DEG",
    "FLARE_LEAD_S",
    "FLARE_SPEED_MARGIN_KT",
    "LANDING_MAX_G",
    "LANDING_MAX_SINK_MS",
    "LANDING_TD_SPEED_TOL_KT",
    "SEGMENT_KINDS",
    "TAKEOFF_CLIMB_LEAD_S",
    "run_segment",
]

SEGMENT_KINDS: tuple[str, ...] = ("takeoff", "approach", "flare", "descent")
#: Desteklenen parça türleri (plan §4 + W12 D2 A2 sentezi için ``descent``).

TAKEOFF_CLIMB_LEAD_S: float = 10.0
#: Takeoff segmentinin TIRMANIS fazına taşan ucu (sn): kalkış + tırmanış başı.

FLARE_LEAD_S: float = 12.0
#: Flare penceresi: INIS fazı bitişinden (görev sonu) kaç saniye önce başlar.

FLARE_ALT_FRAC: float = 0.06
#: Flare IC irtifası = yaklaşma hedef irtifası (``alt_targets[4]``) × bu kesir
#: (varsayılan 1500 ft → 90 ft AGL); [50, 100] ft bandına kırpılır.

FLARE_ALT_MIN_FT: float = 50.0
FLARE_ALT_MAX_FT: float = 100.0
#: Flare IC irtifa kırpım bandı (ft AGL): güvenli kısa finâl penceresi.

FLARE_SPEED_MARGIN_KT: float = 20.0
#: Flare IC hızı = yaklaşma hedef hızı (``spd_targets[4]``) + bu pay (kt).

FLARE_GAMMA_DEG: float = -2.0
#: Flare IC süzülüş açısı (derece; aşağı negatif — hafif süzülüş).

LANDING_TD_SPEED_TOL_KT: float = 15.0
#: İniş hedefi temas hızı hatası sınırı (kt; plan §5 A4 güvenlik şartı).

LANDING_MAX_SINK_MS: float = 3.0
#: İniş hedefi temas batışı sınırı (m/s ≈ 590 fpm; A3 INIS kapısı 10,1 ft/s).

LANDING_MAX_G: float = 3.0
#: İniş hedefi iniş G'si sınırı (hard_landing eşiği).

TAKEOFF_MIN_AGL_FT: float = 150.0
TAKEOFF_MIN_VC_KT: float = 130.0
#: Takeoff hedefi: tırmanış başında en az AGL (ft) ve hız (kt).


def _segment_spec(kind: str, scenario: dict[str, Any]) -> dict[str, Any]:
    """Parça türüne göre ``run_flight(_segment=...)`` spec'ini kurar."""
    plan = _flight._scenario_phase_plan(scenario)
    alt_targets = plan.alt_targets
    spd_targets = plan.spd_targets
    phase_start = plan.phase_start
    if kind == "takeoff":
        climb_start = float(phase_start[1])
        climb_end = float(phase_start[2])
        end_time = min(climb_start + TAKEOFF_CLIMB_LEAD_S, climb_end)
        return {
            "kind": kind,
            "start_phase": 0,
            "start_time_s": 0.0,
            "end_time_s": end_time if end_time > 0.0 else climb_start,
            "ic": None,
        }
    if kind == "approach":
        approach_alt = float(alt_targets[3])
        if approach_alt <= 0.0:
            approach_alt = float(alt_targets[4])
        approach_speed = float(spd_targets[3])
        return {
            "kind": kind,
            "start_phase": 4,
            "start_time_s": float(phase_start[4]),
            "stop_on_touchdown": True,
            "ic": {
                "ic/h-sl-ft": approach_alt,
                "ic/vc-kts": approach_speed,
                "ic/gamma-deg": 0.0,
                "ic/phi-deg": 0.0,
                "ic/beta-deg": 0.0,
            },
        }
    if kind == "descent":
        # W12 D2: ALCALMA (faz 3) girişinden yaklaşma + iniş + temas (faz 3-5).
        descent_alt = float(alt_targets[2])
        if descent_alt <= 0.0:
            descent_alt = float(alt_targets[3])
        descent_speed = float(spd_targets[2])
        return {
            "kind": kind,
            "start_phase": 3,
            "start_time_s": float(phase_start[3]),
            "stop_on_touchdown": True,
            "ic": {
                "ic/h-sl-ft": descent_alt,
                "ic/vc-kts": descent_speed,
                "ic/gamma-deg": 0.0,
                "ic/phi-deg": 0.0,
                "ic/beta-deg": 0.0,
            },
        }
    if kind == "flare":
        lead = min(FLARE_LEAD_S, max(0.0, float(phase_start[5])))
        start_s = max(float(phase_start[5]), float(plan.mission_end_s) - lead)
        flare_alt = float(alt_targets[4]) * FLARE_ALT_FRAC
        flare_alt = min(FLARE_ALT_MAX_FT, max(FLARE_ALT_MIN_FT, flare_alt))
        flare_speed = float(spd_targets[4]) + FLARE_SPEED_MARGIN_KT
        return {
            "kind": kind,
            "start_phase": 5,
            "start_time_s": start_s,
            "stop_on_touchdown": True,
            "ic": {
                "ic/h-sl-ft": round(flare_alt, 2),
                "ic/vc-kts": round(flare_speed, 2),
                "ic/gamma-deg": float(FLARE_GAMMA_DEG),
                "ic/phi-deg": 0.0,
                "ic/beta-deg": 0.0,
            },
        }
    raise ValueError(
        f"bilinmeyen segment türü: {kind!r} (izinli: {list(SEGMENT_KINDS)})"
    )


def run_segment(
    kind: str,
    scenario: dict[str, Any],
    autopilot_def: dict[str, Any],
    aircraft_def: dict[str, Any],
) -> dict[str, Any]:
    """Tek görev parçasını gerçek JSBSim + PX4 ikiziyle koşar (plan §4).

    Args:
        kind: ``"takeoff"`` | ``"approach"`` | ``"flare"`` | ``"descent"``
            (W12 D2: ALCALMA girişinden faz 3-5 + temas); başka değer
            ``ValueError``.
        scenario: senaryo sözleşmesi kaydı (wind/mass_kg/failure/phases).
            Başlangıç IC'si ve faz hedefleri ``phases``'ten türetilir.
        autopilot_def: ``autopilot_def`` sözlüğü (``None`` → varsayılan
            Gen-0 taban tanımı; ``run_flight`` kuralı).
        aircraft_def: ``aircraft_def`` sözlüğü (``None`` → stok f16).

    Returns:
        Sabit anahtarlı sözlük: ``ok`` (parça koşabildi), ``kind``,
        ``duration_s`` (simüle edilen segment süresi, sn), ``outcome_ok``
        (parça hedefi; docstring başındaki tanımlar), ``touchdown`` (bool),
        ``touchdown_speed_kt`` (temas hızı, kt; yoksa None),
        ``td_speed_error_kt`` (``touchdown_speed_kt − 150``; yoksa None),
        ``sink_rate_ms`` (temas batışı m/s; yoksa None), ``max_g``,
        ``fuel_used_kg``, ``distance_nm``, ``fuel_per_nm_kg``,
        ``speed_track_rms_kt``, ``alt_track_rms_ft``,
        ``control_saturation_frac``, ``reason`` (None ya da açıklama),
        ``elapsed_s`` (duvar süresi, sn) + bilgi alanları ``max_g_land``,
        ``crashed``, ``go_around``, ``ga_reason``.
    """
    if kind not in SEGMENT_KINDS:
        raise ValueError(
            f"bilinmeyen segment türü: {kind!r} (izinli: {list(SEGMENT_KINDS)})"
        )
    started = time.perf_counter()
    spec = _segment_spec(kind, scenario)

    def _base(reason: str | None) -> dict[str, Any]:
        return {
            "ok": False,
            "kind": kind,
            "duration_s": None,
            "outcome_ok": False,
            "touchdown": False,
            "touchdown_speed_kt": None,
            "td_speed_error_kt": None,
            "sink_rate_ms": None,
            "max_g": None,
            "fuel_used_kg": None,
            "distance_nm": None,
            "fuel_per_nm_kg": None,
            "speed_track_rms_kt": None,
            "alt_track_rms_ft": None,
            "control_saturation_frac": None,
            "reason": reason,
            "elapsed_s": round(time.perf_counter() - started, 4),
            "max_g_land": None,
            "crashed": False,
            "go_around": False,
            "ga_reason": None,
        }

    try:
        metrics = _flight.run_flight(
            scenario,
            autopilot_def,
            telemetry_path=None,
            use_twin_commands=True,
            cruise_speedup=1.0,
            aircraft_def=aircraft_def,
            _segment=spec,
        )
    except Exception as exc:  # noqa: BLE001 — parça hatası sözlükle döner
        return _base(f"{type(exc).__name__}: {exc}"[:400])

    touched = bool(metrics.get("touched"))
    touchdown_block = metrics.get("touchdown")
    touchdown_speed = (
        float(touchdown_block["vc_kt"])
        if isinstance(touchdown_block, dict) and "vc_kt" in touchdown_block
        else None
    )
    td_speed_error = metrics.get("td_speed_error_kt")
    sink_rate = float(metrics["sink_rate_ms"]) if touched else None
    crashed = bool(metrics.get("crashed"))
    go_around = bool(metrics.get("go_around"))
    max_g = metrics.get("max_g")
    max_g_land = metrics.get("max_g_land")
    end_state = metrics.get("segment_end_state") or {}
    phase_times = metrics.get("phase_times") or []
    duration_s = round(sum(float(v) for v in phase_times), 3)

    landing_ok = bool(
        touched
        and not crashed
        and not go_around
        and td_speed_error is not None
        and abs(float(td_speed_error)) <= LANDING_TD_SPEED_TOL_KT
        and sink_rate is not None
        and sink_rate <= LANDING_MAX_SINK_MS
        and max_g_land is not None
        and float(max_g_land) <= LANDING_MAX_G
    )
    reason: str | None = None
    if kind == "takeoff":
        end_phase = int(end_state.get("phase", 0))
        end_agl = float(end_state.get("agl_ft", 0.0))
        end_vc = float(end_state.get("vc_kt", 0.0))
        outcome_ok = bool(
            not crashed
            and not go_around
            and not touched
            and end_phase >= 1
            and end_agl >= TAKEOFF_MIN_AGL_FT
            and end_vc >= TAKEOFF_MIN_VC_KT
        )
        if not outcome_ok:
            reason = (
                f"kalkış hedefi sağlanmadı: crashed={crashed}, go_around={go_around}, "
                f"touched={touched}, phase={end_phase}, agl={end_agl:.1f} ft, "
                f"vc={end_vc:.1f} kt"
            )
    else:
        outcome_ok = landing_ok
        if not outcome_ok:
            parts: list[str] = []
            if crashed:
                parts.append(f"kaza ({metrics.get('crash_cause')})")
            if go_around:
                parts.append(f"go-around ({metrics.get('ga_reason')})")
            if not touched:
                parts.append("temas yok")
            else:
                if td_speed_error is not None and (
                    abs(float(td_speed_error)) > LANDING_TD_SPEED_TOL_KT
                ):
                    parts.append(
                        f"temas hızı hatası {float(td_speed_error):+.2f} kt "
                        f"(sınır ±{LANDING_TD_SPEED_TOL_KT:g})"
                    )
                if sink_rate is not None and sink_rate > LANDING_MAX_SINK_MS:
                    parts.append(
                        f"batış {sink_rate:.2f} m/s (sınır {LANDING_MAX_SINK_MS:g})"
                    )
                if max_g_land is not None and float(max_g_land) > LANDING_MAX_G:
                    parts.append(
                        f"iniş G {float(max_g_land):.2f} (sınır {LANDING_MAX_G:g})"
                    )
            reason = "; ".join(parts) if parts else "iniş hedefi sağlanmadı"

    return {
        "ok": True,
        "kind": kind,
        "duration_s": duration_s,
        "outcome_ok": outcome_ok,
        "touchdown": touched,
        "touchdown_speed_kt": touchdown_speed,
        "td_speed_error_kt": (
            None if td_speed_error is None else round(float(td_speed_error), 2)
        ),
        "sink_rate_ms": None if sink_rate is None else round(sink_rate, 3),
        "max_g": max_g,
        "fuel_used_kg": metrics.get("fuel_used_kg"),
        "distance_nm": metrics.get("distance_nm"),
        "fuel_per_nm_kg": metrics.get("fuel_per_nm_kg"),
        "speed_track_rms_kt": metrics.get("speed_track_rms_kt"),
        "alt_track_rms_ft": metrics.get("alt_track_rms_ft"),
        "control_saturation_frac": metrics.get("control_saturation_frac"),
        "reason": reason,
        "elapsed_s": round(time.perf_counter() - started, 4),
        "max_g_land": max_g_land,
        "crashed": crashed,
        "go_around": go_around,
        "ga_reason": metrics.get("ga_reason"),
    }
