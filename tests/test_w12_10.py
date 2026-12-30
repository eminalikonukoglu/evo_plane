"""W12.10: yer algısı tekerlek temasından (evrilen gövdeler pistte 5.6 ft üstünde durur)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from px4_twin.controller import GROUND_AGL_FT, PX4Twin
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF


def _roll(agl: float, seconds: float = 2.0, **extra: Any) -> dict[str, float]:
    """Kalkış koşusunda burnu 0.2 rad sola sapmış uçağın son komutları."""
    definition = copy.deepcopy(DEFAULT_AUTOPILOT_DEF)
    twin = PX4Twin.from_definition(definition)
    twin._was_airborne = bool(extra.pop("landed", False))
    out: dict[str, float] = {}
    for index in range(int(seconds * 120)):  # rota ilk adımda kilitlenir, sonra sapma başlar
        state = {
            "t": 5.0 + index / 120.0, "alt": agl, "agl": agl, "vt": 80.0, "vc": 80.0,
            "hdot": 0.0, "phi": 0.0, "theta": 0.0, "psi": 3.1416 - (0.2 if index >= 60 else 0.0), "phase": 0,
            "cross_m": 0.0, **extra,
        }
        out = twin.step(state, 1.0 / 120.0)
    return out


def test_wheel_contact_means_on_ground_above_fixed_height() -> None:
    """5.63 ft'te duran gövdede burun tekeri tekerlek temasıyla devreye girer."""
    agl = GROUND_AGL_FT + 0.03
    assert _roll(agl)["fcs/steer-cmd-norm"] == 0.0
    steered = _roll(agl, wow=1.0)["fcs/steer-cmd-norm"]
    assert abs(steered) > 0.3
    assert steered == pytest.approx(_roll(GROUND_AGL_FT - 0.03)["fcs/steer-cmd-norm"])


def test_wheel_contact_flag_is_neutral_below_fixed_height() -> None:
    """Eşik altındaki (stok) gövdede ve temas yokken davranış değişmez."""
    low = GROUND_AGL_FT - 0.03
    assert _roll(low, wow=1.0) == _roll(low) == _roll(low, wow=0.0)
    high = GROUND_AGL_FT + 0.03
    assert _roll(high, wow=0.0) == _roll(high)
    assert _roll(high, wow=float("nan")) == _roll(high)


def test_wheel_contact_does_not_drop_the_nose_at_landing() -> None:
    """Uçmuş uçakta ilk tekerlek teması palyeyi bitirmez (AGL eşiği beklenir)."""
    agl = GROUND_AGL_FT + 0.5
    assert _roll(agl, wow=1.0, landed=True) == _roll(agl, wow=0.0, landed=True)
