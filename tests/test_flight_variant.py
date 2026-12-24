"""B1 — Tanım-bazlı (parametrik) JSBSim varyantı testleri (``runner_jsbsim.flight``).

Kapsam:

* (a) ``aircraft_def=None`` → stok ``f16`` + ``reset00`` yolu (eski davranış).
* (b) ``aircraft_def`` verilince ``export_f16_variant`` çağrılır (aero_scaling,
  engine_patch) ve varyant modeli ``set_aircraft_path`` + ``load_model`` +
  ``load_ic(reset_<model>)`` ile yüklenir; ``run_flight`` sonucu
  ``aircraft_id``/``aircraft_variant``/``flight_result`` alanlarını taşır.
* (c) Aynı tanımın ikinci çağrısı önbellekten gelir (export tekrar etmez).
* (d) Export/şema hatası → açık Türkçe hata; stok f16'ya fallback YOK.
* (e) ``worker_entry`` / ``Tier1Runner.run`` / ``_PersistentPoolRunner``
  ``aircraft_def`` iletimi (havuz girişine 8. argüman).
* (f) ``engine.worker._process_group`` bundle'daki ``aircraft_def``'i kabul
  eden runner'a geçirir, eski (kabul etmeyen) runner'a geçirmez.
* W12 D1: motor yaması bandı toplam itkiye göredir — sözleşme örneği
  ``AircraftDefinition.example()`` 2×76000 N = 152 kN (1.178) bant içidir,
  motor yaması uygulanır (motor-başı 0.589147); W12.1: bant 0.30–1.60 →
  tek motor 76000 N (0.589) da bant içidir; bant dışı örnek tek motor
  20000 N'dir (0.155) — yalnız motor yaması atlanır ve neden kayda geçer.
* Entegrasyon: gerçek ``export_f16_variant`` (VLM) + gerçek ``run_flight``
  (jsbsim) tek senaryoda; süre makul tutulur (tek uçuş, önbellek tmp dizin).

Sahte FDM/JSBSim ile birim testleri hızlıdır; gerçek entegrasyon testi
VLM + tek uçuş maliyeti kadardır (jsbsim/aerosandbox yoksa atlanır).
"""

from __future__ import annotations

import copy
import importlib.util
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import engine.worker as worker_mod
import runner_jsbsim.flight as flight_mod
import runner_jsbsim.runner as runner_mod
from airframe import xml_export
from engine.store import QueueStore
from engine.worker import _PersistentPoolRunner, _process_group
from runner_jsbsim.flight import (
    VARIANT_CACHE_ENV,
    _publish_variant_dir,
    _setup_fdm,
    _variant_from_cache,
    prepare_aircraft_variant,
    run_flight,
    variant_cache_key,
)
from runner_jsbsim.runner import Tier1Runner, worker_entry
from scenarios.batch import generate_batch

REPO_ROOT: Path = Path(__file__).resolve().parents[1]

ANCHOR_AIRCRAFT_DEF: dict[str, Any] = {
    "aircraft_id": "jet_f16class_g000",
    "generation": 0,
    "geometry": {
        "wingspan_m": 9.96,
        "wing_area_m2": 27.87,
        "sweep_deg": 40.0,
        "tail_volume_ratio": 0.72,
        "gear_height_m": 2.05,
        "cg_fraction": 0.31,
        "control_surface_scale": 1.0,
    },
    "mass": {"empty_kg": 7900.0, "mtow_kg": 13900.0},
    "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 129000.0},
}
#: ``airframe.conversion.F16_GEN0_SOURCE`` ile aynı değerler: xml_export
#: açısından kimlik çapası (aero ölçek 1, motor ölçeği 1, CG/gear no-op).


def _anchor_def(
    aircraft_id: str = "jet_f16class_g000",
    *,
    wing_area_m2: float | None = None,
    wingspan_m: float | None = None,
    max_thrust_n: float | None = None,
) -> dict[str, Any]:
    """Çapa tanımının kopyası; geometri/itki isteğe göre değiştirilir."""
    data = copy.deepcopy(ANCHOR_AIRCRAFT_DEF)
    data["aircraft_id"] = aircraft_id
    if wing_area_m2 is not None:
        data["geometry"]["wing_area_m2"] = wing_area_m2
    if wingspan_m is not None:
        data["geometry"]["wingspan_m"] = wingspan_m
    if max_thrust_n is not None:
        data["engine"]["max_thrust_n"] = max_thrust_n
    return data


def _scenario(sid: str = "m42-000001") -> dict[str, Any]:
    """Sahte uçuş yolu testleri için asgari senaryo sözlüğü."""
    return {
        "scenario_id": sid,
        "seed": 42,
        "mass_kg": 9000.0,
        "wind": {"speed_kt": 0.0, "direction_deg": 0.0, "gust_kt": 0.0},
        "failure": {"type": "none"},
    }


def _kg_to_lbs(kg: float) -> float:
    """kg → lb (``xml_export`` / JSBSim birim çevirisiyle aynı: ``/ 0.45359237``)."""
    return kg / 0.45359237


class _RecordingFdm:
    """Sahte ``FGFDMExec``: yükleme çağrılarını kaydeder; kütle modeli gerçekçi.

    ``inertia/weight-lbs`` = ``empty_weight_lbs + Σ tank içerikleri`` (tank
    yakıtı ancak ``run_ic`` sonrası ağırlığa katılır — JSBSim 1.3.3 davranışı);
    ``load_ic`` reset00 benzeri iç tankları 1500'er lb doldurur ama bu, okunan
    boş ağırlığı kirletmez.
    """

    def __init__(self, root: Any = None, empty_weight_lbs: float = 17630.0) -> None:
        self.root_arg = root
        self.empty_weight_lbs = float(empty_weight_lbs)
        self.calls: list[tuple[Any, ...]] = []
        self.props: dict[str, float] = {}
        self.tanks: dict[int, float] = {0: 0.0, 1: 0.0, 2: 0.0, 3: 0.0}
        self._ic_weight_applied = False
        self.dt: float | None = None

    def set_debug_level(self, level: Any) -> None:
        self.calls.append(("set_debug_level", level))

    def set_root_dir(self, path: str) -> None:
        self.calls.append(("set_root_dir", path))

    def set_aircraft_path(self, path: str) -> None:
        self.calls.append(("set_aircraft_path", path))

    def load_model(self, name: str, *rest: Any) -> bool:
        self.calls.append(("load_model", name, *rest))
        return True

    def load_ic(self, name: str, *rest: Any) -> bool:
        self.calls.append(("load_ic", name, *rest))
        self.tanks = {0: 1500.0, 1: 1500.0, 2: 0.0, 3: 0.0}
        self._ic_weight_applied = False
        return True

    def run_ic(self) -> None:
        self.calls.append(("run_ic",))
        self._ic_weight_applied = True

    def set_dt(self, dt: float) -> None:
        self.dt = dt
        self.calls.append(("set_dt", dt))

    def set_property_value(self, name: str, value: float) -> None:
        if name.startswith("propulsion/tank[") and name.endswith("]/contents-lbs"):
            index = int(name[len("propulsion/tank[") : -len("]/contents-lbs")])
            self.tanks[index] = float(value)
            return
        self.props[name] = value

    def get_property_value(self, name: str) -> float:
        if name == "inertia/weight-lbs":
            tank_lbs = sum(self.tanks.values()) if self._ic_weight_applied else 0.0
            return self.empty_weight_lbs + tank_lbs
        if name in ("position/h-agl-ft", "position/h-sl-ft"):
            return 5.5
        if name == "gear/gear-pos-norm":
            return 1.0
        if name.startswith("gear/gear-cmd-norm"):
            return 0.0
        if name in (
            "simulation/sim-time-sec",
            "velocities/vt-fps",
            "velocities/vc-kts",
            "velocities/h-dot-fps",
            "attitude/phi-rad",
            "attitude/theta-rad",
            "attitude/psi-rad",
            "velocities/p-rad_sec",
            "velocities/q-rad_sec",
            "velocities/r-rad_sec",
            "accelerations/n-pilot-z-norm",
            "position/lat-gc-deg",
            "position/long-gc-deg",
            "aero/beta-deg",
            "aero/alpha-rad",
        ):
            return 0.0
        return self.props.get(name, 0.0)

    def run(self) -> bool:
        self.calls.append(("run",))
        return False  # ilk adımda çözücü durdu → döngü hızlı biter (sahte)


class _FakeJsbsim:
    """Sahte ``jsbsim`` modülü: ``FGFDMExec`` fabrikası çağrıları kaydeder."""

    __file__ = str(REPO_ROOT / "runner_jsbsim" / "_fake_jsbsim.py")

    def __init__(self, empty_weight_lbs: float = 17630.0) -> None:
        self.empty_weight_lbs = float(empty_weight_lbs)
        self.fdms: list[_RecordingFdm] = []

    def FGFDMExec(self, root: Any) -> _RecordingFdm:
        fdm = _RecordingFdm(root, self.empty_weight_lbs)
        self.fdms.append(fdm)
        return fdm


def _patch_export(
    monkeypatch: pytest.MonkeyPatch,
    *,
    error: Exception | None = None,
    aero_identity: bool = False,
    engine_identity: bool = False,
) -> dict[str, list[Any]]:
    """``export_f16_variant``/``verify_variant``'ı sahte fabrikayla değiştirir.

    Sahte export gerçek dosya düzenini (``<model>.xml``, ``reset_<model>.xml``)
    hedef dizine yazar ve manifest sözlüğü döndürür; ``calls`` kayıtları
    ``{"aircraft_id", "aero_scaling", "engine_patch", "reset_name"}``.
    """
    calls: dict[str, list[Any]] = {"export": [], "verify": []}

    def fake_export(
        definition: Any,
        out_dir: str | Path,
        *,
        reset_name: str = "gen_variant",
        payload_kg: float = 0.0,
        payload_station_m: float = 0.0,
        avionics_kg: float = 0.0,
        avionics_station_m: float = 0.0,
        aero_scaling: bool = False,
        engine_patch: bool = False,
    ) -> dict[str, Any]:
        if error is not None:
            raise error
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        model = reset_name
        aircraft_xml = out / f"{model}.xml"
        reset_xml = out / f"reset_{model}.xml"
        aircraft_xml.write_text("<fdm_config/>", encoding="utf-8")
        reset_xml.write_text("<initialize/>", encoding="utf-8")
        calls["export"].append(
            {
                "aircraft_id": definition.aircraft_id,
                "aero_scaling": aero_scaling,
                "engine_patch": engine_patch,
                "reset_name": reset_name,
            }
        )
        report: dict[str, Any] = {
            "aircraft_id": definition.aircraft_id,
            "model": model,
            "out_dir": str(out.resolve()),
            "files": {
                "aircraft_xml": f"{model}.xml",
                "reset_xml": f"reset_{model}.xml",
                "copied": [],
            },
            "paths": {
                "aircraft": str(aircraft_xml.resolve()),
                "reset": str(reset_xml.resolve()),
            },
            "sha256": {f"{model}.xml": "x", f"reset_{model}.xml": "y"},
            "aero_scaling": {
                "enabled": bool(aero_scaling),
                "identity": aero_identity,
                "scale_factors": {
                    "cl_alpha_ratio": 1.0 if aero_identity else 1.05,
                    "alpha_axis_multiplier": 1.0 if aero_identity else 0.952,
                    "cd0_offset": 0.0 if aero_identity else -1e-5,
                    "k_correction": 0.0 if aero_identity else -0.004,
                },
            },
        }
        if engine_patch:
            if engine_identity:
                report["engine_patch"] = {
                    "identity": True,
                    "thrust_scale": 1.0,
                    "changes": {},
                }
            else:
                # W12 D1: motor yaması değerleri (sahte export; stok F100
                # şablonu okunmaz — ``locate_stock_engine_xml`` jsbsim paket
                # dizinini import ettiğinden bu süreç jsbsim'siz kalır).
                # Formül gerçek ``_compute_engine_patch`` ile aynıdır: toplam
                # ölçek thrust_scale, dosyaya motor-başı ölçek yazılır.
                engine = definition.engine
                scale = xml_export.total_thrust_scale(engine.count, engine.max_thrust_n)
                per_engine = scale / engine.count
                sfc = 1.0 if engine.sfc_scale is None else float(engine.sfc_scale)
                tau = engine.spool_tau_s
                bypass = (
                    0.4
                    if tau is None
                    else xml_export.bypass_ratio_from_spool_tau(float(tau))
                )
                stock = {
                    "milthrust": 17800.0,
                    "maxthrust": 29000.0,
                    "tsfc": 0.74,
                    "atsfc": 2.05,
                    "bypassratio": 0.4,
                }
                new_values = {
                    "milthrust": stock["milthrust"] * per_engine,
                    "maxthrust": stock["maxthrust"] * per_engine,
                    "tsfc": stock["tsfc"] * sfc,
                    "atsfc": stock["atsfc"] * sfc,
                    "bypassratio": bypass,
                }
                changes = {
                    tag: {"old": stock[tag], "new": new_values[tag]}
                    for tag in xml_export._ENGINE_PATCH_TAGS
                    if abs(new_values[tag] - stock[tag]) > 1e-9
                }
                report["engine_patch"] = {
                    "identity": not changes,
                    "thrust_scale": scale,
                    "per_engine_thrust_scale": per_engine,
                    "count": engine.count,
                    "max_thrust_n": engine.max_thrust_n,
                    "total_thrust_n": engine.count * float(engine.max_thrust_n),
                    "spool_tau_s": tau,
                    "bypass_ratio": bypass,
                    "sfc_scale": sfc,
                    "values": new_values,
                    "changes": changes,
                }
        return report

    def fake_verify(report: dict[str, Any]) -> bool:
        calls["verify"].append(report.get("model"))
        return True

    monkeypatch.setattr(xml_export, "export_f16_variant", fake_export)
    monkeypatch.setattr(xml_export, "verify_variant", fake_verify)
    return calls


@pytest.fixture()
def variant_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Önbelleği testin geçici dizinine yönlendirir (repo ``artifacts`` kirlenmez)."""
    cache_root = tmp_path / "variant_cache"
    monkeypatch.setenv(VARIANT_CACHE_ENV, str(cache_root))
    return cache_root


@pytest.fixture()
def telemetry_tmp(tmp_path: Path) -> Path:
    """Telemetri CSV'leri için geçici dizin."""
    directory = tmp_path / "telemetry"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


# ------------------------------------------------------------------ (a) stok yol


def test_run_flight_signature_has_keyword_only_aircraft_def() -> None:
    """``aircraft_def`` keyword-only ve varsayılanı None (eski çağrılar birebir)."""
    params = inspect.signature(run_flight).parameters
    assert "aircraft_def" in params
    assert params["aircraft_def"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["aircraft_def"].default is None
    assert params["use_twin_commands"].default is False
    assert params["cruise_speedup"].default == 1.0


def test_stock_path_uses_f16_and_reset00_without_variant_prep(
    monkeypatch: pytest.MonkeyPatch, telemetry_tmp: Path
) -> None:
    """(a) ``aircraft_def=None`` → stok ``f16`` + ``reset00``; varyant hazırlığı çağrılmaz."""
    fake = _FakeJsbsim()

    def forbidden(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("aircraft_def=None iken prepare_aircraft_variant çağrılmamalı")

    monkeypatch.setattr(flight_mod, "prepare_aircraft_variant", forbidden)
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake)

    setup_fdm, *_ = _setup_fdm(fake, _scenario())
    assert ("load_model", "f16") in setup_fdm.calls
    assert ("load_ic", "reset00", True) in setup_fdm.calls
    assert not any(call[0] == "set_aircraft_path" for call in setup_fdm.calls)

    fake2 = _FakeJsbsim()
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake2)
    telemetry = telemetry_tmp / "stock.csv"
    result = run_flight(_scenario(), telemetry_path=telemetry)
    assert result["aircraft_id"] == "f16"
    assert "aircraft_variant" not in result
    assert result["flight_result"]["aircraft_id"] == "f16"
    assert "aircraft_model" not in result["flight_result"]
    assert len(fake2.fdms) == 1
    assert ("load_model", "f16") in fake2.fdms[0].calls
    assert ("load_ic", "reset00", True) in fake2.fdms[0].calls
    assert telemetry.is_file()


# ------------------------------------------------- (b)/(c) varyant export + cache


def test_variant_export_is_called_with_aero_scaling_and_engine_patch(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(b) ``aircraft_def`` verilince export_f16_variant(aero_scaling=True, engine_patch=True)."""
    calls = _patch_export(monkeypatch)
    definition = _anchor_def("jet_f16class_area105", max_thrust_n=135450.0)
    entry = prepare_aircraft_variant(definition)
    assert len(calls["export"]) == 1
    call = calls["export"][0]
    assert call["aircraft_id"] == "jet_f16class_area105"
    assert call["aero_scaling"] is True and call["engine_patch"] is True
    assert call["reset_name"] == "jet_f16class_area105"
    assert calls["verify"] == ["jet_f16class_area105"]
    assert entry["aircraft_id"] == "jet_f16class_area105"
    assert entry["model"] == "jet_f16class_area105"
    assert entry["reset_ic"] == "reset_jet_f16class_area105"
    assert entry["from_cache"] is False
    assert entry["export_s"] >= 0.0
    assert entry["out_dir"].startswith(str(variant_cache.resolve()))
    cache_dir = Path(entry["out_dir"])
    assert (cache_dir / "jet_f16class_area105.xml").is_file()
    assert (cache_dir / "reset_jet_f16class_area105.xml").is_file()
    assert (cache_dir / "manifest.json").is_file()
    # manifest yayınlanan dizini gösterir (tmp yolu sızmaz)
    manifest = json.loads((cache_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["out_dir"] == entry["out_dir"]
    assert manifest["variant_cache"]["engine_patch_applied"] is True
    assert manifest["aero_scaling"]["identity"] is False


def test_same_aircraft_def_second_call_hits_cache_without_export(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(c) Aynı tanımın ikinci çağrısı export'u tekrarlamaz (cache hit, süre ~0)."""
    calls = _patch_export(monkeypatch)
    definition = _anchor_def("jet_cache_hit")
    first = prepare_aircraft_variant(definition)
    second = prepare_aircraft_variant(copy.deepcopy(definition))
    assert len(calls["export"]) == 1
    assert len(calls["verify"]) == 1
    assert first["from_cache"] is False
    assert second["from_cache"] is True
    assert second["cache_key"] == first["cache_key"]
    assert second["out_dir"] == first["out_dir"]
    assert second["model"] == first["model"]
    assert second["export_s"] == 0.0
    assert second["manifest"]["aero_scaling"]["identity"] is False
    # Farklı tanım farklı anahtar → yeni export.
    other = _anchor_def("jet_cache_hit", wing_area_m2=31.0)
    assert variant_cache_key(other) != variant_cache_key(definition)
    third = prepare_aircraft_variant(other)
    assert len(calls["export"]) == 2
    assert third["from_cache"] is False
    # Kanonik anahtar: anahtar sırası farklı aynı sözlük aynı hash.
    reordered = {key: definition[key] for key in reversed(list(definition))}
    assert variant_cache_key(reordered) == variant_cache_key(definition)


def test_publish_variant_dir_race_loser_uses_winner_directory(tmp_path: Path) -> None:
    """Yayın yarışı: ikinci süreç kaybeder, tmp dizinini siler, kazanan dizin kalır."""
    model = "race_model"
    winner = tmp_path / "winner_tmp"
    loser = tmp_path / "loser_tmp"
    for directory, marker in ((winner, "winner"), (loser, "loser")):
        directory.mkdir()
        (directory / f"{model}.xml").write_text(f"<fdm_config>{marker}</fdm_config>",
                                                encoding="utf-8")
        (directory / f"reset_{model}.xml").write_text("<initialize/>", encoding="utf-8")
        (directory / "manifest.json").write_text(f'{{"who": "{marker}"}}', encoding="utf-8")
    cache_dir = tmp_path / "published"
    assert _publish_variant_dir(winner, cache_dir, model) is True
    assert _publish_variant_dir(loser, cache_dir, model) is False
    assert not loser.exists() and not winner.exists()
    assert (cache_dir / f"{model}.xml").read_text(encoding="utf-8") == (
        "<fdm_config>winner</fdm_config>"
    )
    entry = _variant_from_cache(cache_dir, "key", "ac", model)
    assert entry is not None and entry["from_cache"] is True
    assert entry["manifest"] == {"who": "winner"}


def test_variant_setup_fdm_loads_variant_model_and_reset(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Varyant FDM'ye set_root_dir + set_aircraft_path + load_model(model, False) + reset IC."""
    _patch_export(monkeypatch)
    entry = prepare_aircraft_variant(_anchor_def("jet_load_ok", max_thrust_n=135450.0))
    fake = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(7900.0))
    fdm, *_ = _setup_fdm(fake, _scenario(), entry)
    assert ("set_aircraft_path", entry["out_dir"]) in fdm.calls
    assert ("load_model", "jet_load_ok", False) in fdm.calls
    assert ("load_ic", "reset_jet_load_ok", True) in fdm.calls
    assert not any(call[:2] == ("load_model", "f16") for call in fdm.calls)
    assert not any(call[:2] == ("load_ic", "reset00") for call in fdm.calls)
    assert ("run_ic",) in fdm.calls
    assert fdm.dt == pytest.approx(1.0 / 120.0)


def test_variant_run_flight_reports_aircraft_id_variant_and_flight_result(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch, telemetry_tmp: Path
) -> None:
    """``run_flight(aircraft_def=...)`` varyant modelini yükler; sonuç alanları additive."""
    _patch_export(monkeypatch)
    fake = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(7900.0))
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake)
    definition = _anchor_def("jet_wire_1", max_thrust_n=135450.0)
    telemetry = telemetry_tmp / "jet_wire_1.csv"
    result = run_flight(_scenario(), aircraft_def=definition, telemetry_path=telemetry)
    assert result["aircraft_id"] == "jet_wire_1"
    variant = result["aircraft_variant"]
    assert variant["mass"]["empty_mass_kg"] == pytest.approx(7900.0, abs=0.05)
    assert variant["mass"]["target_mass_kg"] == pytest.approx(9000.0)
    assert variant["aircraft_id"] == "jet_wire_1"
    assert variant["model"] == "jet_wire_1"
    assert variant["from_cache"] is False
    assert variant["engine_patch"] is True
    assert variant["aero_scaling"]["enabled"] is True
    assert variant["aero_scaling"]["identity"] is False
    assert variant["engine_patch_manifest"]["identity"] is False
    assert variant["cache_key"] == variant_cache_key(definition)
    fr = result["flight_result"]
    assert fr["aircraft_id"] == "jet_wire_1"
    assert fr["aircraft_model"] == "jet_wire_1"
    assert fr["aircraft_def_hash"] == variant["cache_key"]
    # Mevcut alanlar korunur (şema zorunluları + telemetri)
    for key in ("scenario_id", "tier", "autopilot", "telemetry_ref", "sample_rate_hz"):
        assert key in fr
    assert fr["tier"] == "tier1"
    assert len(fake.fdms) == 1
    assert ("load_model", "jet_wire_1", False) in fake.fdms[0].calls
    assert not any(call[:2] == ("load_model", "f16") for call in fake.fdms[0].calls)
    assert telemetry.is_file()
    # İkinci uçuş: önbellekten (export tekrar yok).
    assert prepare_aircraft_variant(definition)["from_cache"] is True


def test_example_definition_engine_patch_applied_in_band(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W12 D1: sözleşme örneği 2×76000 N = 152 kN toplam bant İÇİ → motor yaması.

    Eski W10 pini ``test_example_definition_engine_patch_skipped_explicitly``
    "76000 N tek motor oranı 0.589 bant dışı" diye yamayı atıyordu; W12'de
    bant toplam itkiye göre (152000/129000 = 1.178294) denetlenir ve motor
    dosyasına motor-başı 0.589147 yazılır.
    """
    from airframe.definition import AircraftDefinition

    calls = _patch_export(monkeypatch)
    example = AircraftDefinition.example().to_dict()
    entry = prepare_aircraft_variant(example)
    assert calls["export"][0]["engine_patch"] is True  # toplam bant içi → yama istenir
    assert calls["export"][0]["aero_scaling"] is True
    assert entry["manifest"]["engine_patch"]["identity"] is False
    assert "engine_patch_skip_reason" not in entry
    assert "engine_patch" not in entry  # legacy: uygulanan yamada entry alanı eklenmez
    block = entry["manifest"]["engine_patch"]
    assert block["per_engine_thrust_scale"] == pytest.approx(0.5891472868, abs=1e-9)
    assert block["thrust_scale"] == pytest.approx(1.1782945736, abs=1e-9)
    assert block["total_thrust_n"] == pytest.approx(152000.0)
    assert block["values"]["milthrust"] == pytest.approx(10486.821705, abs=1e-6)
    assert block["values"]["maxthrust"] == pytest.approx(17085.271318, abs=1e-6)
    variant_cache_block = entry["manifest"]["variant_cache"]
    assert variant_cache_block["engine_patch_requested"] is True
    assert variant_cache_block["engine_patch_applied"] is True
    assert variant_cache_block["engine_patch_skip_reason"] is None
    assert entry["cache_key"] == variant_cache_key(example, engine_patch=True)
    # Model yine varyant dizininden yüklenecek (stok f16 değil).
    fake = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(6400.0))
    fdm, *_ = _setup_fdm(fake, _scenario(), entry)
    assert ("load_model", "jet_f16class_g000", False) in fdm.calls
    assert not any(call[:2] == ("load_model", "f16") for call in fdm.calls)
    # Önbellekten ikinci çağrı: skip reason yok, kanıt aynı.
    second = prepare_aircraft_variant(copy.deepcopy(example))
    assert second["from_cache"] is True
    assert "engine_patch_skip_reason" not in second
    assert second["manifest"]["variant_cache"]["engine_patch_applied"] is True
    assert len(calls["export"]) == 1
    # Bant içi itki (1.05 × 129000) motor yamasını açar (tek motor).
    in_band = _anchor_def("jet_engine_patch_ok", max_thrust_n=135450.0)
    entry2 = prepare_aircraft_variant(in_band)
    assert calls["export"][-1]["engine_patch"] is True
    assert entry2["manifest"]["engine_patch"]["identity"] is False
    assert "engine_patch_skip_reason" not in entry2


def test_single_engine_20000_definition_engine_patch_skipped_explicitly(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bant dışı örnek: tek motor 20000 N (toplam 0.155) → yalnız motor yaması atlanır.

    W12.1: bant 0.30–1.60 olduğundan 1×76000 N (0.589) artık bant İÇİdir
    (yama uygulanır); dışarıda kalan örnek 1×20000 N'dir.
    """
    from airframe.definition import AircraftDefinition

    calls = _patch_export(monkeypatch)
    single = AircraftDefinition.example().to_dict()
    single["aircraft_id"] = "jet_single_20000"
    single["engine"] = {"type": "turbofan", "count": 1, "max_thrust_n": 20000.0}
    entry = prepare_aircraft_variant(single)
    assert calls["export"][0]["engine_patch"] is False  # bant dışı → yama istenmez
    assert calls["export"][0]["aero_scaling"] is True
    assert entry["engine_patch"] is False
    assert "thrust_scale bant dışı" in entry["engine_patch_skip_reason"]
    assert "toplam=1×20000.0 N" in entry["engine_patch_skip_reason"]
    assert "engine_patch" not in entry["manifest"]  # motor dosyası yamalanmadı
    assert "engine_patch_applied" in entry["manifest"]["variant_cache"]
    assert entry["manifest"]["variant_cache"]["engine_patch_requested"] is True
    assert entry["manifest"]["variant_cache"]["engine_patch_applied"] is False
    assert entry["cache_key"] == variant_cache_key(single, engine_patch=False)
    # Model yine varyant dizininden yüklenecek (stok f16 değil).
    fake = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(6400.0))
    fdm, *_ = _setup_fdm(fake, _scenario(), entry)
    assert ("load_model", "jet_single_20000", False) in fdm.calls
    assert not any(call[:2] == ("load_model", "f16") for call in fdm.calls)


# --------------------------------------------------- (d) export hatası → açık hata


def test_export_error_raises_explicit_turkish_error_without_stock_fallback(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(d) Export hatası açık Türkçe RuntimeError; stok f16'ya düşülmez, FDM kurulmaz."""
    _patch_export(monkeypatch, error=RuntimeError("AeroSandbox/VLM kurulu değil"))
    definition = _anchor_def("jet_export_boom")
    with pytest.raises(RuntimeError) as excinfo:
        prepare_aircraft_variant(definition)
    text = str(excinfo.value)
    assert "jet_export_boom" in text and "üretilemedi" in text
    assert "AeroSandbox/VLM kurulu değil" in text
    # Önbellekte yarım/bozuk girdi ve artık tmp dizin kalmadı.
    leftovers = list(variant_cache.iterdir()) if variant_cache.exists() else []
    assert leftovers == []
    # run_flight: hata FDM kurulmadan yükselir (stok f16 yükleme yok).
    fake = _FakeJsbsim()
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake)
    with pytest.raises(RuntimeError, match="üretilemedi"):
        run_flight(_scenario(), aircraft_def=definition)
    assert fake.fdms == []


def test_schema_invalid_aircraft_def_raises_value_error_without_fallback(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Şema dışı tanım (eksik geometry) ValueError; export hiç çağrılmaz, stok yok."""
    calls = _patch_export(monkeypatch)
    bad = {"aircraft_id": "jet_bad", "generation": 0, "mass": {}, "engine": {}}
    with pytest.raises(ValueError, match="şema dışı"):
        prepare_aircraft_variant(bad)
    with pytest.raises(ValueError, match="şema dışı"):
        prepare_aircraft_variant({"aircraft_id": "jet_bad"})
    with pytest.raises(TypeError, match="sözlük"):
        prepare_aircraft_variant("f16")  # type: ignore[arg-type]
    assert calls["export"] == []
    assert not variant_cache.exists() or list(variant_cache.iterdir()) == []
    fake = _FakeJsbsim()
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake)
    with pytest.raises(ValueError, match="şema dışı"):
        run_flight(_scenario(), aircraft_def=bad)
    assert fake.fdms == []


def test_load_failure_raises_explicit_error(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``load_model`` False dönerse açık RuntimeError (sessiz stok dönüşü yok)."""
    _patch_export(monkeypatch)
    entry = prepare_aircraft_variant(_anchor_def("jet_load_fail"))

    class _FailFdm(_RecordingFdm):
        def load_model(self, name: str, *rest: Any) -> bool:
            self.calls.append(("load_model", name, *rest))
            return False

    class _FailJsbsim(_FakeJsbsim):
        def FGFDMExec(self, root: Any) -> _RecordingFdm:
            fdm = _FailFdm(root)
            self.fdms.append(fdm)
            return fdm

    with pytest.raises(RuntimeError, match="yüklenemedi"):
        _setup_fdm(_FailJsbsim(), _scenario(), entry)


# ---------------------------------------- varyant kütle hesabı (toplam = mass_kg)


def _scenario_mass(mass_kg: float, sid: str = "m42-000001") -> dict[str, Any]:
    """Sahte uçuş yolu için belirli toplam kütleli senaryo."""
    scenario = _scenario(sid)
    scenario["mass_kg"] = mass_kg
    return scenario


def test_variant_total_mass_matches_scenario_mass_kg(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Varyantta toplam kütle senaryo ``mass_kg``'a eşitlenir (JSBSim boş ağırlık)."""
    _patch_export(monkeypatch)
    fake = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(7900.0))
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake)
    definition = _anchor_def("jet_mass_12000")
    result = run_flight(_scenario_mass(12000.0), aircraft_def=definition)
    fdm = fake.fdms[0]
    target_lbs = 12000.0 * 2.20462
    weight_lbs = fdm.get_property_value("inertia/weight-lbs")
    assert weight_lbs == pytest.approx(target_lbs, rel=0.01)
    assert result["mass_real_kg"] == pytest.approx(12000.0, rel=0.01)
    assert abs(result["mass_real_kg"] - 12000.0) <= 1.0
    mass = result["aircraft_variant"]["mass"]
    assert mass["clamped"] is False and mass["clamp"] is None
    assert mass["empty_mass_kg"] == pytest.approx(7900.0, abs=0.1)
    assert mass["empty_mass_lbs"] == pytest.approx(_kg_to_lbs(7900.0), abs=0.1)
    assert mass["target_mass_kg"] == pytest.approx(12000.0)
    assert mass["fuel_lbs"] == pytest.approx(target_lbs - _kg_to_lbs(7900.0), abs=0.5)
    assert mass["mass_actual_kg"] == pytest.approx(12000.0, rel=0.001)
    assert abs(mass["mass_delta_kg"]) <= 1.0
    assert sum(fdm.tanks.values()) == pytest.approx(mass["fuel_lbs"], abs=0.5)
    # stok sabit DRY_LBS ile değil, ölçülen varyant boş ağırlığıyla yakıt sonu
    assert result["fuel_end_lbs"] == round(weight_lbs - _kg_to_lbs(7900.0), 0)


def test_stock_path_keeps_legacy_dry_weight_fuel_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(b) Stok yol (``aircraft_def=None``): DRY_LBS=17630, kırpım, mass_real aynen."""
    fake = _FakeJsbsim()  # stok boş 17630 lb
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake)
    result = run_flight(_scenario_mass(9000.0))  # hedef 19841.6 lb < 17630+3000 → min_fuel
    fdm = fake.fdms[0]
    assert "aircraft_variant" not in result
    assert result["aircraft_id"] == "f16"
    assert sum(fdm.tanks.values()) == pytest.approx(3000.0)
    assert [call[0] for call in fdm.calls].count("run_ic") == 1  # ek boş-ağırlık ölçümü yok
    assert result["mass_real_kg"] == round((17630.0 + 3000.0) * 0.45359237, 0)
    assert result["fuel_end_lbs"] == 3000.0
    # 12 t: eski formül (DRY_LBS + clamp(12000*2.20462 - 17630, ...)) birebir.
    fake12 = _FakeJsbsim()
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake12)
    res12 = run_flight(_scenario_mass(12000.0))
    expected_fuel = 12000.0 * 2.20462 - 17630.0
    assert sum(fake12.fdms[0].tanks.values()) == pytest.approx(expected_fuel)
    assert res12["mass_real_kg"] == round((17630.0 + expected_fuel) * 0.45359237, 0)
    assert res12["aircraft_id"] == "f16"


def test_different_empty_masses_same_scenario_both_reach_target_mass(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(c) Boş kütlesi 6400 vs 7900 kg iki tanım da 12000 kg senaryoda ~12000 kg toplam."""
    from airframe.definition import AircraftDefinition

    _patch_export(monkeypatch)
    definitions = (
        ("example_6400", AircraftDefinition.example().to_dict(), 6400.0),
        ("anchor_7900", _anchor_def("jet_mass_anchor_7900"), 7900.0),
    )
    outcomes: dict[str, tuple[dict[str, Any], _FakeJsbsim]] = {}
    for label, definition, empty_kg in definitions:
        fake = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(empty_kg))
        monkeypatch.setattr(flight_mod, "require_jsbsim", lambda fake=fake: fake)
        outcomes[label] = (
            run_flight(_scenario_mass(12000.0), aircraft_def=definition),
            fake,
        )
    for label, (result, fake) in outcomes.items():
        weight_lbs = fake.fdms[0].get_property_value("inertia/weight-lbs")
        assert weight_lbs == pytest.approx(12000.0 * 2.20462, rel=0.01), label
        assert result["mass_real_kg"] == pytest.approx(12000.0, rel=0.01), label
        mass = result["aircraft_variant"]["mass"]
        assert mass["clamped"] is False and mass["clamp"] is None, label
        assert abs(mass["mass_delta_kg"]) <= 1.0, label
    ex_mass = outcomes["example_6400"][0]["aircraft_variant"]["mass"]
    an_mass = outcomes["anchor_7900"][0]["aircraft_variant"]["mass"]
    assert ex_mass["empty_mass_kg"] == pytest.approx(6400.0, abs=0.1)
    assert an_mass["empty_mass_kg"] == pytest.approx(7900.0, abs=0.1)
    # Hafif gövdeye daha çok yakıt yüklenir; toplam hedefte buluşur.
    assert ex_mass["fuel_lbs"] > an_mass["fuel_lbs"]
    assert ex_mass["mass_actual_kg"] == pytest.approx(
        an_mass["mass_actual_kg"], rel=0.001
    )


def test_variant_mass_clamp_max_tank_and_min_fuel_reported(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tank tavanı / alt yakıt sınırı kırpımı açık raporlanır; gerçek toplam yazılır."""
    from airframe.definition import AircraftDefinition

    _patch_export(monkeypatch)
    # (a) 14000 kg hedef, 6400 kg gövde: 14109.6 + 12954 lb = 12275 kg → max_tank
    example = AircraftDefinition.example().to_dict()
    fake_hi = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(6400.0))
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake_hi)
    res_hi = run_flight(_scenario_mass(14000.0), aircraft_def=example)
    mass_hi = res_hi["aircraft_variant"]["mass"]
    expected_hi_lbs = _kg_to_lbs(6400.0) + 12954.0
    assert mass_hi["clamped"] is True and mass_hi["clamp"] == "max_tank"
    assert mass_hi["fuel_lbs"] == pytest.approx(12954.0, abs=0.5)
    assert mass_hi["mass_actual_kg"] == pytest.approx(
        expected_hi_lbs * 0.45359237, abs=1.0
    )
    assert mass_hi["mass_actual_kg"] < 14000.0 and mass_hi["mass_delta_kg"] < -1000.0
    assert res_hi["mass_real_kg"] == pytest.approx(mass_hi["mass_actual_kg"], abs=1.0)
    assert fake_hi.fdms[0].get_property_value("inertia/weight-lbs") == pytest.approx(
        expected_hi_lbs, abs=1.0
    )
    # (b) 7000 kg hedef, 7900 kg gövde: 17416.5 + 3000 lb = 9260 kg → min_fuel
    anchor = _anchor_def("jet_mass_minfuel")
    fake_lo = _FakeJsbsim(empty_weight_lbs=_kg_to_lbs(7900.0))
    monkeypatch.setattr(flight_mod, "require_jsbsim", lambda: fake_lo)
    res_lo = run_flight(_scenario_mass(7000.0), aircraft_def=anchor)
    mass_lo = res_lo["aircraft_variant"]["mass"]
    expected_lo_lbs = _kg_to_lbs(7900.0) + 3000.0
    assert mass_lo["clamped"] is True and mass_lo["clamp"] == "min_fuel"
    assert mass_lo["fuel_lbs"] == pytest.approx(3000.0, abs=0.5)
    assert mass_lo["mass_actual_kg"] == pytest.approx(
        expected_lo_lbs * 0.45359237, abs=1.0
    )
    assert mass_lo["mass_actual_kg"] > 7000.0 and mass_lo["mass_delta_kg"] > 1000.0
    assert res_lo["mass_real_kg"] == pytest.approx(mass_lo["mass_actual_kg"], abs=1.0)


def test_variant_empty_weight_cross_check_mismatch_raises(
    variant_cache: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSBSim boş ağırlığı tanımın ``mass.empty_kg`` değeriyle çelişirse açık hata."""
    _patch_export(monkeypatch)
    entry = prepare_aircraft_variant(_anchor_def("jet_mass_mismatch"))
    fake = _FakeJsbsim(empty_weight_lbs=18000.0)  # tanım 7900 kg ≈ 17416.5 lb
    with pytest.raises(RuntimeError, match="boş ağırlığı tanımla uyuşmuyor"):
        _setup_fdm(fake, _scenario_mass(12000.0), entry)


# -------------------------------------- (e) worker_entry / runner / havuz iletimi


def test_worker_entry_forwards_aircraft_def_to_run_flight(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    """(e) ``worker_entry`` 8. konumsal argüman ``aircraft_def``'i ``run_flight``'a geçirir."""
    calls: list[dict[str, Any]] = []

    def fake_run_flight(
        scenario: dict[str, Any],
        autopilot_def: dict[str, Any] | None = None,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        aircraft_def: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        calls.append({"scenario_id": scenario["scenario_id"], "aircraft_def": aircraft_def})
        return {
            "outcome": "full_success",
            "max_g": 2.0,
            "reasons": [],
            "sink_rate_ms": 0.8,
            "tailstrike": False,
            "runway_deviation_m": 5.0,
            "recovery_time_s": 0.0,
        }

    monkeypatch.setattr(runner_mod, "require_jsbsim", lambda: None)
    monkeypatch.setattr(runner_mod, "run_flight", fake_run_flight)
    definition = _anchor_def("jet_worker_entry")
    summaries = worker_entry(
        [_scenario("w1")], "", {"name": "ap"}, None, False, 1.0, None, definition
    )
    assert [s["scenario_id"] for s in summaries] == ["w1"]
    assert calls[-1]["aircraft_def"] == definition
    # Varsayılan: aircraft_def=None → eski davranış.
    worker_entry([_scenario("w2")], "", {"name": "ap"})
    assert calls[-1]["aircraft_def"] is None


def test_tier1_runner_and_persistent_pool_forward_aircraft_def(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    """(e) ``Tier1Runner.run`` sıralı yol + ``_PersistentPoolRunner`` 8 argüman."""
    seen: list[dict[str, Any]] = []

    def fake_run_flight(
        scenario: dict[str, Any],
        autopilot_def: dict[str, Any] | None = None,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        aircraft_def: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        seen.append({"scenario_id": scenario["scenario_id"], "aircraft_def": aircraft_def})
        return {
            "outcome": "full_success",
            "max_g": 2.0,
            "reasons": [],
            "sink_rate_ms": 0.8,
            "tailstrike": False,
            "runway_deviation_m": 5.0,
            "recovery_time_s": 0.0,
        }

    monkeypatch.setattr(runner_mod, "require_jsbsim", lambda: None)
    monkeypatch.setattr(runner_mod, "run_flight", fake_run_flight)
    definition = _anchor_def("jet_tier1_seq")
    summaries = Tier1Runner(workers=1).run(
        [_scenario("s1"), _scenario("s2")], "", {"name": "ap"}, aircraft_def=definition
    )
    assert [s["scenario_id"] for s in summaries] == ["s1", "s2"]
    assert [c["aircraft_def"] for c in seen] == [definition, definition]

    # _PersistentPoolRunner: 8 parametreli sahte giriş 8. argüman olarak aircraft_def alır.
    calls: list[tuple[Any, ...]] = []

    class _Async:
        def __init__(self, value: Any) -> None:
            self._value = value

        def get(self, timeout: float | None = None) -> Any:
            return self._value

    class _SyncPool:
        def apply_async(self, func: Any, args: tuple[Any, ...] = ()) -> _Async:
            calls.append(args)
            return _Async(func(*args))

        def terminate(self) -> None:
            pass

        def join(self) -> None:
            pass

    def entry8(
        batch: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        telemetry_dir: Any = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Any = None,
        aircraft_def: Any = None,
    ) -> list[dict[str, Any]]:
        return [
            {
                "scenario_id": s["scenario_id"],
                "tier": "tier1",
                "outcome": "full_success",
                "max_g": 2.0,
                "failure_reasons": [],
            }
            for s in batch
        ]

    pool_runner = _PersistentPoolRunner(1, batch_size=8, timeout_s=2.0, pool=_SyncPool(),
                                        entry=entry8)
    out = pool_runner.run(
        [_scenario("p1")], "f16.xml", {"name": "ap"}, cancel_dir=None, aircraft_def=definition
    )
    assert [s["scenario_id"] for s in out] == ["p1"]
    assert len(calls) >= 1 and all(len(args) == 8 for args in calls)
    assert all(args[7] == definition for args in calls)


# ------------------------------- (f) _process_group bundle aircraft_def yönlendirmesi


def _bundle() -> dict[str, Any]:
    return {
        "aircraft_def": copy.deepcopy(ANCHOR_AIRCRAFT_DEF),
        "autopilot_def": {"name": "px4_twin", "gains": {"fw_throttle_kp": 0.4}},
        "options": {"use_twin_commands": False, "cruise_speedup": 1.0},
    }


def test_process_group_passes_bundle_aircraft_def_to_accepting_runner(
    tmp_path: Path,
) -> None:
    """(f) Bundle ``aircraft_def`` kabul eden runner'a ``aircraft_def=`` ile geçer."""

    class AcceptingRunner:
        def __init__(self) -> None:
            self.aircraft_defs: list[Any] = []

        def run(
            self,
            scenarios: list[dict[str, Any]],
            aircraft_xml_path: str,
            autopilot_def: dict[str, Any],
            *,
            telemetry_dir: Path | None = None,
            use_twin_commands: bool = False,
            cruise_speedup: float = 1.0,
            cancel_dir: Path | None = None,
            aircraft_def: dict[str, Any] | None = None,
        ) -> list[dict[str, Any]]:
            self.aircraft_defs.append(aircraft_def)
            return [
                {
                    "scenario_id": s["scenario_id"],
                    "tier": "tier1",
                    "outcome": "full_success",
                    "max_g": 2.0,
                    "failure_reasons": [],
                }
                for s in scenarios
            ]

    axes = {
        "speeds_kt": [0.0, 20.0],
        "directions_deg": [0.0],
        "mass_fractions": [1.0],
        "cg_offsets_m": [0.0],
        "failure_types": ["none", "engine"],
    }
    bundle = _bundle()
    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(axes, seed=5)[:2]
        store.create_batch(rows, def_bundle=bundle, batch_id="B1AD", now=1.0, reuse=False)
        jobs = store.claim(limit=10, worker_id="w", lease_s=60.0, now=1.0)
        batch = store.get_batch("B1AD")
        assert batch is not None
        runner = AcceptingRunner()
        result = _process_group(
            store,
            runner=runner,
            worker_id="w",
            jobs=jobs,
            batch=batch,
            runs_root=tmp_path / "runs",
            telemetry=False,
            lease_s=60.0,
            retry_delay_s=0.0,
            clock=lambda: 1.0,
        )
        assert result["done"] == 2 and result["error"] is None
        assert runner.aircraft_defs == [bundle["aircraft_def"]]


def test_process_group_does_not_pass_aircraft_def_to_old_runner(tmp_path: Path) -> None:
    """(f) ``aircraft_def`` kabul etmeyen eski runner'a gönderilmez (imza bozulmaz)."""

    class LegacyRunner:
        def __init__(self) -> None:
            self.calls = 0

        def run(
            self,
            scenarios: list[dict[str, Any]],
            aircraft_xml_path: str,
            autopilot_def: dict[str, Any],
            *,
            telemetry_dir: Path | None = None,
            use_twin_commands: bool = False,
            cruise_speedup: float = 1.0,
        ) -> list[dict[str, Any]]:
            self.calls += 1
            return [
                {
                    "scenario_id": s["scenario_id"],
                    "tier": "tier1",
                    "outcome": "full_success",
                    "max_g": 2.0,
                    "failure_reasons": [],
                }
                for s in scenarios
            ]

    with QueueStore(tmp_path / "q.sqlite3") as store:
        rows = generate_batch(
            {
                "speeds_kt": [10.0, 30.0],
                "directions_deg": [0.0],
                "mass_fractions": [1.0],
                "cg_offsets_m": [0.0],
                "failure_types": ["none", "engine"],
            },
            seed=6,
        )[:2]
        store.create_batch(rows, def_bundle=_bundle(), batch_id="LGAD", now=1.0, reuse=False)
        jobs = store.claim(limit=10, worker_id="w", lease_s=60.0, now=1.0)
        batch = store.get_batch("LGAD")
        assert batch is not None
        runner = LegacyRunner()
        result = _process_group(
            store,
            runner=runner,
            worker_id="w",
            jobs=jobs,
            batch=batch,
            runs_root=tmp_path / "runs",
            telemetry=False,
            lease_s=60.0,
            retry_delay_s=0.0,
            clock=lambda: 1.0,
        )
        assert result["done"] == 2 and result["error"] is None
        assert runner.calls == 1
        assert worker_mod._runner_accepts_aircraft_def(runner) is False
        assert worker_mod._runner_accepts_aircraft_def(
            type("R", (), {"run": lambda self, *a, **k: []})()
        ) is True  # **kwargs kabul eden runner


# ------------------------------------------- entegrasyon: gerçek export + uçuş


def test_real_export_and_run_flight_geometry_variant(
    variant_cache: Path, telemetry_tmp: Path
) -> None:
    """Gerçek ``export_f16_variant`` (VLM + motor yaması) + gerçek ``run_flight``.

    Geometri değiştirilmiş (alan +%10, açıklık +%5) ve itkisi bant içinde
    (+%5) tanım: manifest aero-scaling kimlik DIŞI + motor yaması değişmiş;
    uçuş geçerli özet döndürür; ikinci hazırlık önbellekten gelir. Gerçek
    JSBSim uçuşu izole alt süreçte koşar: ana test sürecine ``jsbsim``
    importu sızmaz (``test_flight_wiring`` temiz-import kanıtı korunur).
    """
    if importlib.util.find_spec("jsbsim") is None or importlib.util.find_spec(
        "aerosandbox"
    ) is None:
        pytest.skip("jsbsim/aerosandbox kurulu değil")
    definition = _anchor_def(
        "jet_int_area110",
        wing_area_m2=round(27.87 * 1.10, 6),
        wingspan_m=round(9.96 * 1.05, 6),
        max_thrust_n=135450.0,
    )
    telemetry = telemetry_tmp / "integration.csv"
    script = """
import json, sys
from pathlib import Path
from runner_jsbsim.flight import prepare_aircraft_variant, run_flight
from scenarios.mission import gen_mission_scenarios
definition = json.loads(sys.argv[2])
scenario = gen_mission_scenarios(1, seed=42)[0]
res = run_flight(scenario, aircraft_def=definition, telemetry_path=Path(sys.argv[1]))
again = prepare_aircraft_variant(definition)
out = {
    "outcome": res["outcome"],
    "max_g": res["max_g"],
    "aircraft_id": res["aircraft_id"],
    "variant": res["aircraft_variant"],
    "flight_result": res["flight_result"],
    "again": {
        "from_cache": again["from_cache"],
        "export_s": again["export_s"],
        "cache_key": again["cache_key"],
    },
}
print("B1_JSON:" + json.dumps(out))
"""
    env = {
        **os.environ,
        VARIANT_CACHE_ENV: str(variant_cache),
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.run(
        [sys.executable, "-c", script, str(telemetry), json.dumps(definition)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=240,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    payload: dict[str, Any] | None = None
    for line in proc.stdout.splitlines():
        if line.startswith("B1_JSON:"):
            payload = json.loads(line[len("B1_JSON:") :])
    assert payload is not None, proc.stdout[-2000:]
    assert payload["outcome"] in ("full_success", "partial_success", "failure")
    assert payload["max_g"] >= 0.0
    assert payload["aircraft_id"] == "jet_int_area110"
    variant = payload["variant"]
    assert variant["model"] == "jet_int_area110"
    assert variant["from_cache"] is False
    assert variant["engine_patch"] is True
    assert variant["aero_scaling"]["enabled"] is True
    assert variant["aero_scaling"]["identity"] is False
    assert variant["engine_patch_manifest"]["identity"] is False
    assert variant["engine_patch_manifest"]["changes"] == ["maxthrust", "milthrust"]
    flight_result = payload["flight_result"]
    assert flight_result["aircraft_id"] == "jet_int_area110"
    assert flight_result["aircraft_model"] == "jet_int_area110"
    assert flight_result["aircraft_def_hash"] == variant["cache_key"]
    # Manifest diskte: aero ölçek oranı kimlik değil, motor yaması kanıtlı.
    manifest_path = Path(variant["out_dir"]) / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert not manifest["aero_scaling"].get("identity", False)
    assert manifest["aero_scaling"]["scale_factors"]["cl_alpha_ratio"] != 1.0
    assert manifest["engine_patch"]["identity"] is False
    assert payload["again"]["from_cache"] is True
    assert payload["again"]["export_s"] == 0.0
    assert payload["again"]["cache_key"] == variant["cache_key"]
    assert telemetry.is_file()
