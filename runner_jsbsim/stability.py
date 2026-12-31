"""Yunuslama kararlılığını uçuş modelinin (JSBSim) kendisinden ölçer (W12.12).

AeroSandbox'ın statik marjı uçağın gerçekten uçtuğu modelden ortalama 0,45
yüksekti: 0,40 üst sınırı uçabilen uzun kanatları eliyor, ağırlık merkezi geride
ve kuyruğu küçük gövdeleri geçiriyordu. Burada iki büyüklük doğrudan ölçülür:

* ``margin``: 0–10° hücum açısında ``−dCm/dCL`` (elevator etkisi ayıklanmış).
  F-16 gibi hafif negatif olabilir; otopilot bunu taşır.
* ``pitch_power``: elevatorün burnu indirme gücü, ``|dCm/dδe|`` (1/rad).

``score`` ikisini birleştirir. Katsayılar 17 gövdenin 24'er tam görev
uçuşundaki başarısına uyduruldu; jiroskoplu otopilotla korelasyonu 0,93'tür
(AeroSandbox marjınınki 0,35). ``MIN_SCORE`` 23/24 ve üstünü geçirir, 18/24 ve
altını eler. Puan bir başarı olasılığı değildir: kimin uçurulacağını seçer,
terfi kararını yine uçuşlar verir.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from runner_jsbsim import flight as _flight
from runner_jsbsim._lazy import require_jsbsim

SCORE_MARGIN_GAIN: float = 5.36
SCORE_POWER_GAIN: float = 1.52
SCORE_OFFSET: float = 0.06
MIN_SCORE: float = 0.75

_ALPHAS_DEG: tuple[float, float] = (0.0, 10.0)
#: Elevator servosu hız sınırlıdır: her ``run_ic`` konumu biraz ilerletir. Bu
#: yüzden komut değil ölçülen konum kullanılır ve uçlar tekrar edilir.
_ELEVATOR_CMDS: tuple[float, ...] = (-1.0, -0.5, 0.0, 0.5, 1.0, 0.0, -1.0, 1.0)
_REFERENCE_SCENARIO: dict[str, Any] = {"mass_kg": 8500.0, "cg_offset_m": 0.0}
_REFERENCE_IC: dict[str, float] = {
    "ic/h-agl-ft": 3000.0,
    "ic/vc-kts": 150.0,
    "ic/gamma-deg": 0.0,
}


def _coefficients(fdm: Any, alpha_deg: float) -> tuple[float, float, float]:
    """Bir hücum açısında (Cm, CL, dCm/dδe); Cm ve CL sıfır elevator içindir."""
    get = fdm.get_property_value
    elevator: list[float] = []
    cm: list[float] = []
    cl: list[float] = []
    for command in _ELEVATOR_CMDS:
        for prop, value in _REFERENCE_IC.items():
            fdm.set_property_value(prop, value)
        fdm.set_property_value("ic/alpha-deg", alpha_deg)
        fdm.set_property_value("fcs/elevator-cmd-norm", command)
        fdm.run_ic()
        force = get("aero/qbar-psf") * get("metrics/Sw-sqft")
        elevator.append(get("fcs/elevator-pos-rad"))
        cm.append(get("moments/m-aero-lbsft") / (force * get("metrics/cbarw-ft")))
        cl.append(get("forces/fwz-aero-lbs") / force)
    slope_cm, cm0 = np.polyfit(elevator, cm, 1)
    _, cl0 = np.polyfit(elevator, cl, 1)
    return float(cm0), float(cl0), float(slope_cm)


def measure_pitch_stability(aircraft_def: Mapping[str, Any]) -> dict[str, float]:
    """Gövdeyi JSBSim'de kurup ``margin``, ``pitch_power`` ve ``score`` döndürür.

    Raises:
        RuntimeError: Ölçüm sonlu değilse. Hazırlanamayan tanımın hatası aynen yükselir.
    """
    variant = _flight.prepare_aircraft_variant(dict(aircraft_def))
    fdm = _flight._setup_fdm(require_jsbsim(), _REFERENCE_SCENARIO, variant)[0]
    low, high = (_coefficients(fdm, alpha) for alpha in _ALPHAS_DEG)
    lift = high[1] - low[1]
    margin = -(high[0] - low[0]) / lift if lift > 0.0 else math.nan
    pitch_power = abs(high[2])
    score = SCORE_MARGIN_GAIN * margin + SCORE_POWER_GAIN * pitch_power + SCORE_OFFSET
    if not math.isfinite(score):
        raise RuntimeError("JSBSim yunuslama kararlılığı ölçülemedi (sonlu değil)")
    return {"margin": margin, "pitch_power": pitch_power, "score": score}


def pitch_stability_reasons(measured: Mapping[str, float]) -> list[str]:
    """Ret nedenleri (boşsa gövde uçurulabilir)."""
    if measured["score"] >= MIN_SCORE:
        return []
    return [
        f"flight_stability:{measured['score']:.3f}<{MIN_SCORE:.2f} "
        f"(margin={measured['margin']:+.3f}, pitch_power={measured['pitch_power']:.2f})"
    ]
