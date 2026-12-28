"""W12 D1 — A1 çok motorlu uçuş düzeltmesi (S1) testleri.

Plan: ``docs/w12_duzeltme_plani_5_ajan.md`` §5 D1 A1.

Kapsam (çoğu sahte FDM stub'ı — hızlı birim testleri):

* ``_BaselineAutopilot(engine_count=2)`` ilk adımda TÜM motorlara
  ``propulsion/engine[i]/set-running = 1`` yazar (varsayılan tek motorda
  yalnız ``engine[0]``).
* Gaz fan-out'u ortak ``_write`` yolunda: ``engine_count > 1`` iken skaler
  ``fcs/throttle-cmd-norm`` + ``[0]`` aynı değer, ``i ≥ 1`` için
  ``min(2 × komut, 2.0)``; diğer kanallar fan-out'suz; ikiz komutları
  (``_apply_twin_commands``) aynı yoldan geçer.
* Motor arızası çok motorluda varsayılan **tek motor kaybıdır**
  (``engine_scope="single"``): yalnız ``engine[0]`` söner, diğerleri komutta;
  ``engine_scope="all"`` eski toplam kayıp davranışı; geçersiz değer
  ``ValueError``; ``ap.thr_cap`` kalan toplam kapasiteyi raporlar.
* ``_resolve_engine_count`` sırası: varyant manifesti ``propulsion.count`` →
  tanım ``engine.count`` → FDM (``propulsion/num-engines`` / katalog) → 1.
* ``_engine_patch_blocker`` toplam itki bandı (W12.1: 0.30–1.60 → örnek
  2×76000 ve tek motor 76000 içeride; tek motor 20000 dışarıda;
  turbofan/spool/sfc kontrolleri).
* ``@pytest.mark.sim`` gerçek uçuş: ``AircraftDefinition.example()`` iki
  motorlu uçuşta iki motorun itkisi eşit (< %1 fark).
"""

from __future__ import annotations

import importlib.util
import math
from typing import Any

import pytest

from px4_twin.controller import KT2FPS
from runner_jsbsim import flight as flight_mod
from runner_jsbsim.flight import (
    DEFAULT_AUTOPILOT_DEF,
    ENGINE_FAILURE_ALL_SCOPE,
    ENGINE_FAILURE_DEFAULT_SCOPE,
    ENGINE_THROTTLE_FANOUT_GAIN,
    THR_MIL,
    _apply_twin_commands,
    _BaselineAutopilot,
    _engine_failure_scope,
    _engine_patch_blocker,
    _resolve_engine_count,
)

THROTTLE = "fcs/throttle-cmd-norm"


class _RecordingFdm:
    """``set_property_value`` çağrılarını sözlükte ve sıralı listede tutar."""

    def __init__(self) -> None:
        self.props: dict[str, float] = {}
        self.writes: list[tuple[str, float]] = []

    def set_property_value(self, name: str, value: float) -> None:
        self.props[name] = value
        self.writes.append((name, value))


class _CountFdm:
    """Motor sayısı çözümü için sahte FDM (özellik + katalog)."""

    def __init__(
        self,
        props: dict[str, float] | None = None,
        catalog: Any = None,
        *,
        with_catalog: bool = True,
    ) -> None:
        self.props = dict(props or {})
        self._catalog = catalog
        if not with_catalog:
            self.get_property_catalog = None  # type: ignore[method-assign]

    def get_property_value(self, name: str) -> float:
        return float(self.props.get(name, 0.0))

    def get_property_catalog(self) -> Any:
        return self._catalog


def _ap_state(**overrides: float) -> dict[str, float]:
    state: dict[str, float] = {
        "t": 700.0,
        "alt": 1000.0,
        "agl": 1000.0,
        "vt": 300.0,
        "vc": 200.0 * KT2FPS,
        "hdot": 0.0,
        "theta": 0.0,
        "phi": 0.0,
        "psi": 0.0,
        "p": 0.0,
        "q": 0.0,
        "r": 0.0,
        "cross": 0.0,
        "mass_frac": 0.5,
        "was_airborne": 1.0,
        "td_time": -1.0,
        "phase": 4.0,
        "failure_phase": 99.0,
        "failure_t": 1e9,
        "nz": 1.0,
    }
    state.update(overrides)
    return state


# ------------------------------------------------------------ 1) motorları çalıştır


def test_baseline_step_starts_all_engines() -> None:
    """İlk adımda her motor için ``set-running=1``; tek adımda bir kez."""
    ground_state = _ap_state(
        phase=0.0, t=2.0, alt=5.5, agl=5.5, vc=40.0 * KT2FPS, vt=40.0, was_airborne=0.0
    )
    # Çok motorlu: engine[0] ve engine[1] çalışır.
    fdm2 = _RecordingFdm()
    ap2 = _BaselineAutopilot(0.0, {"type": "none"}, engine_count=2)
    ap2.step(2.0, ground_state, fdm2)
    assert fdm2.props["propulsion/engine[0]/set-running"] == 1
    assert fdm2.props["propulsion/engine[1]/set-running"] == 1
    assert "propulsion/engine[2]/set-running" not in fdm2.props
    # İkinci adımda set-running yeniden yazılmaz (engine_started bayrağı).
    ap2.step(2.0 + 1.0 / 120.0, ground_state, fdm2)
    names = [name for name, _value in fdm2.writes]
    assert names.count("propulsion/engine[0]/set-running") == 1
    assert names.count("propulsion/engine[1]/set-running") == 1
    # Üç motorlu: tümü.
    fdm3 = _RecordingFdm()
    ap3 = _BaselineAutopilot(0.0, {"type": "none"}, engine_count=3)
    ap3.step(2.0, ground_state, fdm3)
    for index in range(3):
        assert fdm3.props[f"propulsion/engine[{index}]/set-running"] == 1
    # Varsayılan tek motor: yalnız engine[0] (eski davranış birebir).
    fdm1 = _RecordingFdm()
    ap1 = _BaselineAutopilot(0.0, {"type": "none"})
    ap1.step(2.0, ground_state, fdm1)
    assert fdm1.props["propulsion/engine[0]/set-running"] == 1
    assert "propulsion/engine[1]/set-running" not in fdm1.props
    assert ap1.engine_count == 1 and ap2.engine_count == 2


@pytest.mark.parametrize("bad", [0, -1, True, False, 1.5, "2", None])
def test_baseline_autopilot_rejects_invalid_engine_count(bad: Any) -> None:
    """``engine_count`` en az 1 tam sayı olmalı; bool/ondalık/metin reddedilir."""
    with pytest.raises(ValueError, match="engine_count"):
        _BaselineAutopilot(0.0, {"type": "none"}, engine_count=bad)


# ------------------------------------------------------------ 2) gaz fan-out stub


def test_write_throttle_fanout_stub() -> None:
    """``fcs/throttle-cmd-norm`` çok motorluda skaler + [0] + [1..]=2×komut."""
    ap2 = _BaselineAutopilot(0.0, {"type": "none"}, engine_count=2)
    fdm = _RecordingFdm()
    ap2._write(fdm, THROTTLE, 0.3)
    assert fdm.props == {
        THROTTLE: pytest.approx(0.3),
        f"{THROTTLE}[0]": pytest.approx(0.3),
        f"{THROTTLE}[1]": pytest.approx(0.6, abs=1e-12),
    }
    assert ENGINE_THROTTLE_FANOUT_GAIN == pytest.approx(2.0)

    # Üst kırpım: komut 1.5 → skaler/[0] 1.0, [1] 2.0 (2 × 1.0).
    high = _RecordingFdm()
    ap2._write(high, THROTTLE, 1.5)
    assert high.props[THROTTLE] == pytest.approx(1.0)
    assert high.props[f"{THROTTLE}[0]"] == pytest.approx(1.0)
    assert high.props[f"{THROTTLE}[1]"] == pytest.approx(2.0)

    # Alt kırpım: komut −0.2 → 0.0.
    low = _RecordingFdm()
    ap2._write(low, THROTTLE, -0.2)
    assert low.props[THROTTLE] == pytest.approx(0.0)
    assert low.props[f"{THROTTLE}[0]"] == pytest.approx(0.0)
    assert low.props[f"{THROTTLE}[1]"] == pytest.approx(0.0)

    # Tek motor: yalnız skaler yazım (eski davranış bayt-eşit).
    ap1 = _BaselineAutopilot(0.0, {"type": "none"}, engine_count=1)
    one = _RecordingFdm()
    ap1._write(one, THROTTLE, 0.3)
    assert one.props == {THROTTLE: pytest.approx(0.3)}

    # Üç motor: [1] ve [2] ayrı kanallar, ikisi de 2 × komut.
    ap3 = _BaselineAutopilot(0.0, {"type": "none"}, engine_count=3)
    three = _RecordingFdm()
    ap3._write(three, THROTTLE, 0.25)
    assert three.props[THROTTLE] == pytest.approx(0.25)
    assert three.props[f"{THROTTLE}[0]"] == pytest.approx(0.25)
    assert three.props[f"{THROTTLE}[1]"] == pytest.approx(0.5)
    assert three.props[f"{THROTTLE}[2]"] == pytest.approx(0.5)

    # Diğer kanallar fan-out'suz (yalnız skaler; indeksli anahtar yok).
    other = _RecordingFdm()
    ap2._write(other, "fcs/elevator-cmd-norm", 0.4)
    assert other.props == {"fcs/elevator-cmd-norm": pytest.approx(0.4)}
    with pytest.raises(KeyError):
        ap2._write(other, "fcs/olmayan-kanal", 0.1)


def test_apply_twin_commands_uses_common_fanout_path() -> None:
    """İkiz komutları ``_apply_twin_commands`` → ``ap._write`` fan-out'unu kapsar."""
    ap2 = _BaselineAutopilot(0.0, {"type": "none"}, engine_count=2)
    fdm = _RecordingFdm()
    _apply_twin_commands(
        fdm,
        ap2,
        {
            THROTTLE: 0.3,
            "fcs/elevator-cmd-norm": 0.1,
            "fcs/speedbrake-cmd-norm": 1.0,
        },
    )
    assert fdm.props[THROTTLE] == pytest.approx(0.3)
    assert fdm.props[f"{THROTTLE}[0]"] == pytest.approx(0.3)
    assert fdm.props[f"{THROTTLE}[1]"] == pytest.approx(0.6)
    assert fdm.props["fcs/elevator-cmd-norm"] == pytest.approx(0.1)
    assert "fcs/elevator-cmd-norm[0]" not in fdm.props
    assert "fcs/elevator-cmd-norm[1]" not in fdm.props
    assert fdm.props["fcs/speedbrake-cmd-norm"] == pytest.approx(1.0)
    assert not any(key.startswith("fcs/speedbrake-cmd-norm[") for key in fdm.props)


# --------------------------------------------------- 3) motor arızası: kapsam stub


def _failure_state() -> dict[str, float]:
    """Faz 5, t=60, arıza t=0: gaz komutu 0.10 (vc=200 kt > 150), flare yok."""
    return _ap_state(
        phase=5.0,
        t=60.0,
        alt=500.0,
        agl=500.0,
        vc=200.0 * KT2FPS,
        vt=200.0 * KT2FPS,
        hdot=-5.0,
        theta=0.0,
        q=0.0,
        failure_phase=0.0,
        failure_t=0.0,
        was_airborne=1.0,
        td_time=-1.0,
    )


def test_engine_failure_default_single_scope_stub() -> None:
    """Çok motorluda varsayılan tek motor kaybı: engine[0] söner, [1] komutta."""
    state = _failure_state()
    failure = {"type": "engine", "onset_phase": "cruise", "severity": 1.0}
    ap = _BaselineAutopilot(0.0, failure, engine_count=2)
    assert ap.engine_scope == ENGINE_FAILURE_DEFAULT_SCOPE == "single"
    assert ap._engine_fail_indices == frozenset({0})
    fdm = _RecordingFdm()
    ap.step(60.0, state, fdm)
    decay = 0.05 + 0.95 * math.exp(-60.0 / 1.8)
    assert ap._engine_fail_decay == pytest.approx(decay, abs=1e-9)
    assert ap._engine_fail_decay == pytest.approx(0.05, abs=1e-6)
    cmd = 0.10  # faz 5 gaz: 0.10 (vc 200 > 140+10=150 kt)
    assert fdm.props[THROTTLE] == pytest.approx(cmd * decay, abs=1e-12)
    assert fdm.props[f"{THROTTLE}[0]"] == pytest.approx(cmd * decay, abs=1e-12)
    # Sağlam motor tam komutta: [1] = 2 × cmd (2 × 0.10 = 0.20).
    assert fdm.props[f"{THROTTLE}[1]"] == pytest.approx(2.0 * cmd, abs=1e-12)
    # Kalan toplam kapasite: (1 sağlam + 0.05) / 2 = 0.525 → thr_cap = 0.2625.
    assert ap.thr_cap == pytest.approx(THR_MIL * 0.525, abs=1e-12)
    assert ap.thr_cap == pytest.approx(0.2625, abs=1e-12)
    # W12.6: çok motorluda ikiz gaz tavanı YOK (fan-out decay'i _write'ta zaten var).
    assert ap._twin_thr_limit is None


def test_engine_failure_all_scope_stub_and_alias() -> None:
    """``engine_scope="all"`` (ya da ``scope="all"``) eski toplam itki kaybı."""
    state = _failure_state()
    for key in ("engine_scope", "scope"):
        failure = {
            "type": "engine",
            "onset_phase": "cruise",
            "severity": 1.0,
            key: "all",
        }
        ap = _BaselineAutopilot(0.0, failure, engine_count=2)
        assert ap.engine_scope == ENGINE_FAILURE_ALL_SCOPE == "all"
        assert ap._engine_fail_indices == frozenset({0, 1})
        fdm = _RecordingFdm()
        ap.step(60.0, state, fdm)
        decay = ap._engine_fail_decay
        assert decay == pytest.approx(0.05, abs=1e-6)
        cmd = 0.10
        assert fdm.props[THROTTLE] == pytest.approx(cmd * decay, abs=1e-12)
        assert fdm.props[f"{THROTTLE}[0]"] == pytest.approx(cmd * decay, abs=1e-12)
        # Tüm motorlar söner: [1] = 2 × cmd × decay = 0.1 × cmd (decay 0.05'te).
        assert fdm.props[f"{THROTTLE}[1]"] == pytest.approx(2.0 * cmd * decay, abs=1e-12)
        assert fdm.props[f"{THROTTLE}[1]"] == pytest.approx(0.1 * cmd, abs=1e-6)
        # Kalan kapasite (0.05 + 0.05) / 2 = 0.05 → thr_cap = 0.025.
        assert ap.thr_cap == pytest.approx(THR_MIL * 0.05, abs=1e-12)
        assert ap.thr_cap == pytest.approx(0.025, abs=1e-12)
        # W12.6: çok motorluda (all kapsamı dâhil) ikiz gaz tavanı yoktur.
        assert ap._twin_thr_limit is None


def test_engine_failure_before_onset_both_engines_full_command() -> None:
    """Arıza başlamadan önce iki motor da tam komutta; thr_cap = THR_MIL."""
    state = _ap_state(
        phase=5.0, t=60.0, alt=500.0, agl=500.0, vc=200.0 * KT2FPS, vt=200.0 * KT2FPS,
        hdot=-5.0, failure_phase=0.0, failure_t=100.0,
    )
    failure = {"type": "engine", "onset_phase": "cruise", "severity": 1.0}
    ap = _BaselineAutopilot(0.0, failure, engine_count=2)
    fdm = _RecordingFdm()
    ap.step(60.0, state, fdm)
    assert ap._engine_fail_decay == pytest.approx(1.0)
    assert fdm.props[THROTTLE] == pytest.approx(0.10)
    assert fdm.props[f"{THROTTLE}[0]"] == pytest.approx(0.10)
    assert fdm.props[f"{THROTTLE}[1]"] == pytest.approx(0.20)
    assert ap.thr_cap == pytest.approx(THR_MIL)
    assert ap._twin_thr_limit is None


def test_engine_failure_single_engine_legacy_unchanged() -> None:
    """Tek motorlu uçakta davranış eski toplam kayıpla birebir (fan-out yok)."""
    state = _failure_state()
    failure = {"type": "engine", "onset_phase": "cruise", "severity": 1.0}
    ap = _BaselineAutopilot(0.0, failure, engine_count=1)
    assert ap._engine_fail_indices == frozenset()
    fdm = _RecordingFdm()
    ap.step(60.0, state, fdm)
    assert ap.thr_cap == pytest.approx(THR_MIL * 0.05, abs=1e-12) == pytest.approx(0.025)
    # W12.6: tek motorda ikiz gaz tavanı thr_cap ile aynıdır; _apply_twin_commands kısar.
    assert ap._twin_thr_limit == pytest.approx(ap.thr_cap, abs=1e-12)
    assert THROTTLE in fdm.props
    assert f"{THROTTLE}[0]" not in fdm.props
    assert f"{THROTTLE}[1]" not in fdm.props
    capped = _RecordingFdm()
    _apply_twin_commands(capped, ap, {THROTTLE: 0.9})
    assert capped.props[THROTTLE] == pytest.approx(ap._twin_thr_limit, abs=1e-12)


@pytest.mark.parametrize("bad", ["both", "engine", "all_engines", 2, True, ["all"]])
def test_invalid_engine_scope_raises_value_error(bad: Any) -> None:
    """Geçersiz ``failure.engine_scope`` sessizce maskelenmez → ValueError."""
    with pytest.raises(ValueError, match="engine_scope"):
        _BaselineAutopilot(
            0.0, {"type": "engine", "engine_scope": bad}, engine_count=2
        )
    with pytest.raises(ValueError, match="engine_scope"):
        _engine_failure_scope({"engine_scope": bad})


def test_engine_failure_scope_parser() -> None:
    """``single``/``one``/``default`` → single; ``all`` (boşluklu/büyük) → all."""
    assert _engine_failure_scope(None) == "single"
    assert _engine_failure_scope({}) == "single"
    assert _engine_failure_scope({"type": "engine"}) == "single"
    for raw in ("single", " SINGLE ", "one", " default "):
        assert _engine_failure_scope({"engine_scope": raw}) == "single"
    for raw in ("all", " ALL ", "All"):
        assert _engine_failure_scope({"engine_scope": raw}) == "all"
    # engine_scope önceliklidir; yoksa scope okunur.
    assert _engine_failure_scope({"engine_scope": "single", "scope": "all"}) == "single"
    assert _engine_failure_scope({"engine_scope": None, "scope": "all"}) == "all"


# ------------------------------------------- 4) _resolve_engine_count sıra testi


def test_resolve_engine_count_order() -> None:
    """Sıra: manifest propulsion.count → tanım engine.count → FDM → 1."""
    catalog = (
        "propulsion/engine[0]/thrust-lbs\n"
        "propulsion/engine[1]/thrust-lbs\n"
        "propulsion/engine[2]/thrust-lbs\n"
        "position/h-sl-ft"
    )
    fdm_catalog = _CountFdm(catalog=catalog)
    definition2 = {"engine": {"count": 2, "type": "turbofan", "max_thrust_n": 76000.0}}
    # (1) Manifest propulsion.count hepsini ezer.
    variant3 = {"manifest": {"propulsion": {"count": 3}}}
    assert _resolve_engine_count(definition2, variant3, fdm_catalog) == 3
    # (2) Manifest yok/eksik/geçersiz → tanım engine.count (2).
    for variant in (
        None,
        {},
        {"manifest": {}},
        {"manifest": {"propulsion": {}}},
        {"manifest": {"propulsion": {"count": 0}}},
        {"manifest": {"propulsion": {"count": True}}},
        {"manifest": {"propulsion": {"count": "3"}}},
        {"manifest": {"propulsion": "3"}},
        {"manifest": "bozuk"},
    ):
        assert _resolve_engine_count(definition2, variant, fdm_catalog) == 2
    # (3) Tanım count geçersiz/yok → FDM kataloğu (engine[0..2] → 3).
    for definition in (
        None,
        {},
        {"engine": {}},
        {"engine": {"count": 0}},
        {"engine": {"count": True}},
        {"engine": {"count": "2"}},
    ):
        assert _resolve_engine_count(definition, {"manifest": {}}, fdm_catalog) == 3
    # FDM özelliği varsa katalogdan önce gelir: propulsion/num-engines = 4.
    fdm_num = _CountFdm(
        props={"propulsion/num-engines": 4.0},
        catalog=catalog,
    )
    assert _resolve_engine_count(None, {"manifest": {}}, fdm_num) == 4
    # FDM hiç motor göstermiyorsa/katalog yoksa varsayılan 1.
    fdm_empty = _CountFdm(catalog="position/h-sl-ft\nvelocities/vc-kts")
    assert _resolve_engine_count(None, {"manifest": {}}, fdm_empty) == 1
    fdm_no_catalog = _CountFdm(with_catalog=False)
    assert _resolve_engine_count(None, {"manifest": {}}, fdm_no_catalog) == 1
    # Stok yol (aircraft_def=None, variant=None): FDM'e bakmadan 1.
    assert _resolve_engine_count(None, None, fdm_num) == 1
    assert _resolve_engine_count(None, None, fdm_catalog) == 1


# ------------------------------------------- 5) _engine_patch_blocker toplam bant


def _definition(**engine_overrides: Any) -> Any:
    """``AircraftDefinition.example()`` kopyası; motor alanları override edilir."""
    from airframe.definition import AircraftDefinition

    data = AircraftDefinition.example().to_dict()
    data["engine"] = {**data["engine"], **engine_overrides}
    return AircraftDefinition.from_dict(data)


def test_engine_patch_blocker_total_thrust_band() -> None:
    """Bant TOPLAM itkiye göre: count × max_thrust_n / 129000 ∈ [0.30, 1.60] (W12.1)."""
    from airframe.conversion import F16_GEN0_SOURCE

    assert F16_GEN0_SOURCE["engine"]["max_thrust_n"] == pytest.approx(129000.0)
    # Örnek 2×76000 = 152000 → 1.178294 bant içi (W12: motor yaması uygulanır).
    assert _engine_patch_blocker(_definition()) is None
    assert _engine_patch_blocker(_definition(count=2, max_thrust_n=76000.0)) is None
    # W12.1: aynı 76000 N tek motorla toplam 0.589147 artık bant İÇİ (0.30–1.60).
    assert _engine_patch_blocker(_definition(count=1, max_thrust_n=76000.0)) is None
    # Bant dışı düşük örnek: 1×20000 N = 0.155039 (< 0.30).
    weak = _engine_patch_blocker(_definition(count=1, max_thrust_n=20000.0))
    assert weak is not None
    assert "thrust_scale bant dışı" in weak
    assert "toplam=1×20000.0 N" in weak
    assert "0.155039" in weak
    # 1×129000 = 1.0 içeride; 2×129000 = 2.0 dışarıda; 1×50000 = 0.388 ve
    # 1×48000 = 0.372 içeride; 3×50000 = 1.163 içeride (toplam kuralı);
    # 1×12000 = 0.093 (flying_wing preseti) dışarıda.
    assert _engine_patch_blocker(_definition(count=1, max_thrust_n=129000.0)) is None
    double_anchor = _engine_patch_blocker(_definition(count=2, max_thrust_n=129000.0))
    assert double_anchor is not None and "thrust_scale bant dışı" in double_anchor
    assert _engine_patch_blocker(_definition(count=1, max_thrust_n=50000.0)) is None
    assert _engine_patch_blocker(_definition(count=1, max_thrust_n=48000.0)) is None
    assert _engine_patch_blocker(_definition(count=3, max_thrust_n=50000.0)) is None
    flying_wing = _engine_patch_blocker(_definition(count=1, max_thrust_n=12000.0))
    assert flying_wing is not None and "thrust_scale bant dışı" in flying_wing
    assert "toplam=1×12000.0 N" in flying_wing
    # Spool / sfc bantları ve turbofan kapısı aynen kalır.
    assert _engine_patch_blocker(_definition(spool_tau_s=2.0)) is None
    assert _engine_patch_blocker(_definition(sfc_scale=1.2)) is None
    spool = _engine_patch_blocker(_definition(spool_tau_s=5.0))
    assert spool is not None and "spool_tau_s bant dışı" in spool
    spool_low = _engine_patch_blocker(_definition(spool_tau_s=1.0))
    assert spool_low is not None and "spool_tau_s bant dışı" in spool_low
    sfc = _engine_patch_blocker(_definition(sfc_scale=2.5))
    assert sfc is not None and "sfc_scale bant dışı" in sfc
    sfc_low = _engine_patch_blocker(_definition(sfc_scale=0.5))
    assert sfc_low is not None and "sfc_scale bant dışı" in sfc_low
    jet = _engine_patch_blocker(_definition(type="turbojet"))
    assert jet is not None and "turbofan" in jet
    # Bant kuralı xml_export.engine_patch_blocker ile aynı sonucu verir (tek kaynak).
    from airframe import xml_export

    assert xml_export.engine_patch_blocker(_definition()) is None
    assert xml_export.engine_patch_blocker(_definition(count=1, max_thrust_n=76000.0)) is None
    assert (
        xml_export.engine_patch_blocker(_definition(count=1, max_thrust_n=20000.0))
        is not None
    )


# ------------------------------------------- 6) @sim: gerçek uçuşta motor simetrisi


@pytest.mark.sim
def test_sim_real_flight_example_two_engines_thrust_equal(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gerçek JSBSim uçuşu (example 2 motor): iki motorun itkisi eşit (< %1).

    ``gen_mission_scenarios(20, seed=44)[0]`` (m44-000000, arıza yok) twin
    real ile koşulur; FDM sarmalayıcısı uçuş boyunca ``engine[0]`` ve
    ``engine[1]`` itkisini örnekler. İki motor da çalışır (``set-running``
    1/1) ve pozitif itki ürettiği tüm örneklerde göreli fark < %1'dir.
    """
    if importlib.util.find_spec("jsbsim") is None or importlib.util.find_spec(
        "aerosandbox"
    ) is None:
        pytest.skip("jsbsim/aerosandbox kurulu değil")
    import jsbsim

    from airframe.definition import AircraftDefinition
    from scenarios.mission import gen_mission_scenarios

    monkeypatch.setenv("EVO_VARIANT_CACHE", str(tmp_path / "variants"))
    scenario = gen_mission_scenarios(20, seed=44)[0]
    assert scenario["scenario_id"] == "m44-000000"
    assert scenario["failure"]["type"] == "none"
    aircraft_def = AircraftDefinition.example().to_dict()

    samples: list[tuple[float, float, float]] = []
    running: list[tuple[float, float]] = []

    class _RecordingFdm:
        def __init__(self, inner: Any) -> None:
            self._inner = inner
            self._step = 0

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def run(self) -> Any:
            ok = self._inner.run()
            self._step += 1
            if self._step % 12 == 0:  # 10 Hz
                t = float(self._inner.get_property_value("simulation/sim-time-sec"))
                t0 = float(self._inner.get_property_value("propulsion/engine[0]/thrust-lbs"))
                t1 = float(self._inner.get_property_value("propulsion/engine[1]/thrust-lbs"))
                samples.append((t, t0, t1))
                if self._step % 120 == 0:
                    running.append(
                        (
                            float(
                                self._inner.get_property_value(
                                    "propulsion/engine[0]/set-running"
                                )
                            ),
                            float(
                                self._inner.get_property_value(
                                    "propulsion/engine[1]/set-running"
                                )
                            ),
                        )
                    )
            return ok

    class _Proxy:
        __file__ = jsbsim.__file__

        def FGFDMExec(self, root: Any) -> _RecordingFdm:
            return _RecordingFdm(jsbsim.FGFDMExec(root))

    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: _Proxy())
    result = flight_mod.run_flight(
        scenario,
        dict(DEFAULT_AUTOPILOT_DEF),
        use_twin_commands=True,
        aircraft_def=aircraft_def,
    )
    assert result["outcome"] == "full_success"
    assert result["twin_mode"] == "real" and result["twin_fault"] is False
    assert result["aircraft_id"] == "jet_f16class_g000"
    # Her iki motor da uçuş boyunca çalışır (set-running 1/1).
    assert running, "set-running örnekleri toplanmadı"
    assert all(a == 1.0 and b == 1.0 for a, b in running[5:])
    # 5 s sonrası (kalkış sonrası) iki motorun itkisi pozitif ve eşit.
    airborne = [
        (t, t0, t1) for (t, t0, t1) in samples if t > 5.0 and t0 > 50.0 and t1 > 50.0
    ]
    assert len(airborne) > 500
    rel_diffs = [abs(t0 - t1) / max(abs(t0), abs(t1)) for _t, t0, t1 in airborne]
    assert max(rel_diffs) < 0.01
    mean0 = sum(t0 for _t, t0, _t1 in airborne) / len(airborne)
    mean1 = sum(t1 for _t, _t0, t1 in airborne) / len(airborne)
    assert mean0 > 100.0 and mean1 > 100.0
