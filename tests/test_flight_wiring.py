"""JSBSim bağlama kolonu kablaj testleri (A10 QA & Entegrasyon — Faz 2/1).

``runner_jsbsim/flight.py`` (A4'ün gece yenilenen ikiz komut bağlama katmanı)
jsbsim İÇE AKTARMADAN sınanır — modül importu tembeldir (``_lazy``) ve
sınanan yardımcılar safır:

* ``run_flight`` imzası: ``use_twin_commands=False`` varsayılanı (v1 uyumu)
* import zinciri jsbsim'i ÇEKMEZ (``require_jsbsim`` tembel kapı)
* ``_apply_twin_commands`` / ``_BaselineAutopilot._write``: sürülemez kanal
  ``KeyError``, sonlu olmayan değer ``ValueError``, rol bazlı kıskaç
* ``_twin_state``: STATE_KEYS projeksiyonu (fazladan alanlar düşer)
* Gen-0 taban otopilotu jsbsim'siz bir adım uçurulabilir (ev sahipliği)

Testler koşum çağIRMAYACAK: gerçek fdm yerine kayıt yapmış sahte fdm.
"""

from __future__ import annotations

import inspect
import math
import subprocess
import sys
from pathlib import Path

import pytest

from px4_twin.controller import COMMAND_CHANNELS, DEFAULT_GAINS, STATE_KEYS
from runner_jsbsim import _lazy, flight
from runner_jsbsim.flight import (
    DEFAULT_AUTOPILOT_DEF,
    DRIVABLE_FCS_CHANNELS,
    _apply_twin_commands,
    _BaselineAutopilot,
    _twin_state,
    run_flight,
)


class _RecordingFdm:
    """``set_property_value`` çağrılarını sözlüğe kaydeden sahte FDM."""

    def __init__(self) -> None:
        self.props: dict[str, float] = {}

    def set_property_value(self, name: str, value: float) -> None:
        """Özelliği son yazılan değerle saklar (JSBSim yüzeyiyle aynı imza)."""
        self.props[name] = value


def _baseline() -> _BaselineAutopilot:
    """Gen-0 taban otopilotunu nötr arıza ile kurar (jsbsim'siz)."""
    return _BaselineAutopilot(0.0, {})


def _six_commands() -> dict[str, float]:
    """Bant içinde 6 sürülebilir kanal komutu üretir."""
    return {
        "fcs/throttle-cmd-norm": 0.7,
        "fcs/elevator-cmd-norm": 0.25,
        "fcs/aileron-cmd-norm": -0.3,
        "fcs/rudder-cmd-norm": 0.2,
        "fcs/steer-cmd-norm": 0.5,
        "fcs/speedbrake-cmd-norm": 1.0,
    }


# ------------------------------------------------------------------ imza/import


def test_run_flight_defaults_to_fallback_mode_for_v1_compatibility() -> None:
    """``use_twin_commands`` varsayılanı False (v1 davranışı); keyword-only."""
    parameters = inspect.signature(run_flight).parameters

    assert "use_twin_commands" in parameters
    use_twin = parameters["use_twin_commands"]
    assert use_twin.default is False
    assert use_twin.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["telemetry_path"].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters["telemetry_path"].default is None


def test_import_chain_stays_jsbsim_free() -> None:
    """flight modülü importu jsbsim'i YÜKLEMEMELİ (tembel ``require_jsbsim``).

    W12 D1 notu: A3'ün motor yaması (legacy + generated) stok motor şablonunu
    bulmak için jsbsim paket dizinini ``import jsbsim`` ile çözer; bu yüzden
    motor yaması koşturan başka testler aynı pytest sürecinde jsbsim'i
    ``sys.modules``'a bırakabilir. Pin sıra-bağımsız olsun diye import zinciri
    taze bir alt süreçte doğrulanır (ana süreçteki modül durumu kirletilmez).
    """
    assert flight.require_jsbsim is _lazy.require_jsbsim, "tembel kapı devre dışı"
    repo_root = Path(__file__).resolve().parents[1]
    code = (
        "import sys; import runner_jsbsim.flight; "
        "assert 'jsbsim' not in sys.modules, 'flight importu jsbsim yukledi'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-1000:]


def test_drivable_channels_match_twin_command_channels() -> None:
    """Koşumcunun sürülebilir kümesi ikiz komut kanallarıyla birebir."""
    assert DRIVABLE_FCS_CHANNELS == COMMAND_CHANNELS
    assert len(DRIVABLE_FCS_CHANNELS) == 6
    assert "fcs/elevator-cmd-norm" in DRIVABLE_FCS_CHANNELS
    assert "fcs/tef-pos-norm" not in DRIVABLE_FCS_CHANNELS


def test_twin_state_projects_exactly_state_keys() -> None:
    """``_twin_state`` fat fdm durumundan 10 zorunlu + opsiyonel alanları alır.

    Zorunlu 10 anahtar ``STATE_KEYS`` sözleşmesidir (pin'li). ``cross_m``
    A5'in koordinatör aktarımıdır: ikizin enine-iz PD döngüsünü besler
    (opsiyonel — bozuk/eksik değerde ikiz heading-only yola sessiz düşer,
    ``px4_twin.verification`` P-savunma vakası). ``gear_up`` W7-C1 opsiyonel
    anahtarıdır: faz-5 takım-yukarı (göbek inişi) batış ön-yükünü besler;
    eksikse ikiz nötr (0.0) okur. Diğer fat alanları
    (``p/q/r/nz/was_airborne``) izdüşüme SIZMAZ.
    """
    fat: dict[str, float] = {
        **{key: float(index) for index, key in enumerate(STATE_KEYS)},
        "p": 0.1,
        "q": 0.2,
        "r": 0.3,
        "nz": 1.5,
        "cross": 4.2,
        "gear_up": 1.0,
        "was_airborne": 1.0,
    }

    projected = _twin_state(1.25, fat)

    assert set(projected) == {*STATE_KEYS, "cross_m", "gear_up"}
    assert projected["t"] == 1.25
    assert projected["vc"] == float(STATE_KEYS.index("vc"))
    assert projected["cross_m"] == 4.2  # enine-iz hata metre cinsinden taşınır
    assert projected["gear_up"] == 1.0  # W7-C1 opsiyonel takım-yukarı bayrağı
    assert "p" not in projected and "nz" not in projected
    assert "was_airborne" not in projected

    fallback = dict(fat)
    del fallback["gear_up"]
    assert _twin_state(1.25, fallback)["gear_up"] == 0.0  # eksik → nötr


# --------------------------------------------------------- komut yazım yolu


def test_apply_twin_commands_writes_all_drivable_channels() -> None:
    """Gerçek mod: 6 kanal komutu sahte fdm'e bant içinde yazar."""
    fdm = _RecordingFdm()

    _apply_twin_commands(fdm, _baseline(), _six_commands())

    assert fdm.props == _six_commands()


def test_write_clamps_to_role_band() -> None:
    """``_write`` kıskacı: throttle [0,1]; diğer sürülebilir kanallar [-1,1]."""
    fdm = _RecordingFdm()
    ap = _baseline()

    ap._write(fdm, "fcs/throttle-cmd-norm", 1.5)
    assert fdm.props["fcs/throttle-cmd-norm"] == 1.0
    ap._write(fdm, "fcs/throttle-cmd-norm", -0.5)
    assert fdm.props["fcs/throttle-cmd-norm"] == 0.0
    ap._write(fdm, "fcs/elevator-cmd-norm", 2.0)
    assert fdm.props["fcs/elevator-cmd-norm"] == 1.0
    ap._write(fdm, "fcs/aileron-cmd-norm", -3.0)
    assert fdm.props["fcs/aileron-cmd-norm"] == -1.0
    ap._write(fdm, "fcs/speedbrake-cmd-norm", -2.0)
    assert fdm.props["fcs/speedbrake-cmd-norm"] == -1.0
    ap._write(fdm, "fcs/steer-cmd-norm", 0.9)
    assert fdm.props["fcs/steer-cmd-norm"] == 0.9


def test_apply_rejects_non_drivable_channel_with_key_error() -> None:
    """Harita dışı/sürülemez kanal KeyError; fdm'e sessiz yazım OLMAZ."""
    for bad_channel in ("fcs/tef-pos-norm", "fcs/warp-drive-cmd-norm"):
        fdm = _RecordingFdm()

        with pytest.raises(KeyError, match="sürülemez"):
            _apply_twin_commands(fdm, _baseline(), {bad_channel: 0.5})

        assert fdm.props == {}, f"{bad_channel} fdm'e sızmış"


def test_apply_rejects_non_finite_command_values() -> None:
    """NaN/inf ikiz komutu ValueError; sessiz maskeleme yoktur."""
    for bad_value in (float("nan"), float("inf")):
        fdm = _RecordingFdm()

        with pytest.raises(ValueError, match="sonlu değil"):
            _apply_twin_commands(
                fdm, _baseline(), {"fcs/elevator-cmd-norm": bad_value}
            )

        assert fdm.props == {}


# ------------------------------------------------- taban otopilot ev sahipliği


def test_baseline_autopilot_step_runs_without_jsbsim() -> None:
    """Gen-0 taban otopilotu sahte fdm ile adım atabilir; ev sahipliği yazılır."""
    fdm = _RecordingFdm()
    ap = _baseline()
    state: dict[str, float] = {
        "t": 0.0,
        "alt": 0.0,
        "agl": 0.0,
        "vt": 0.0,
        "vc": 0.0,
        "hdot": 0.0,
        "theta": 0.0,
        "phi": 0.0,
        "psi": 0.0,
        "p": 0.0,
        "q": 0.0,
        "r": 0.0,
        "cross": 0.0,
        "mass_frac": 0.5,
        "was_airborne": 0.0,
        "td_time": -1.0,
        "phase": 0.0,
    }

    ap.step(0.0, state, fdm)

    assert fdm.props["propulsion/engine[0]/set-running"] == 1
    assert fdm.props["gear/gear-cmd-norm"] == 1.0
    assert fdm.props["fcs/brake-cmd"] == 0.0
    for channel in DRIVABLE_FCS_CHANNELS:
        value = fdm.props[channel]
        assert math.isfinite(value), f"{channel} sonlu değil"
        assert -1.0 <= value <= 1.0, f"{channel} bant dışı: {value}"
    assert fdm.props["fcs/throttle-cmd-norm"] == 0.0, "kalkışta ilk 0.5 sn rölanti"
    assert fdm.props["fcs/elevator-cmd-norm"] == pytest.approx(-0.0012, abs=1e-9)


def test_default_autopilot_def_is_frozen_gen0_contract() -> None:
    """Gen-0 tanımı W10'da DEFAULT_GAINS'ten türetilir (tek kaynak, kayıpsız)."""
    core_keys = {key for key in DEFAULT_GAINS if not key.startswith("fw_flare_pitch_")}
    assert len(core_keys) == 25
    assert set(DEFAULT_GAINS) - core_keys == {
        "fw_flare_pitch_kp",
        "fw_flare_pitch_hdot_gain",
        "fw_flare_pitch_sink_fps",
        "fw_flare_pitch_engage_agl_ft",
    }
    assert DEFAULT_AUTOPILOT_DEF == {
        "name": "gen0-baseline",
        "generation": 0,
        "family": "px4_param",
        "source": "twin",
        "gains": dict(DEFAULT_GAINS),
        "structure": {
            "blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"],
        },
    }
    # W7/W9 twin varsayılanları korunur; Gen-0 tanımı bunlarla tutarlıdır.
    assert DEFAULT_AUTOPILOT_DEF["gains"]["fw_throttle_kp"] == 0.001
    assert DEFAULT_AUTOPILOT_DEF["gains"]["steer_kp"] == 3.2
    assert DEFAULT_AUTOPILOT_DEF["gains"]["speedbrake_kp"] == 0.1
