"""W12 D1 — A3 motor itki ölçekleme + generated engine_patch + throttle_gain testleri.

Plan: ``docs/w12_duzeltme_plani_5_ajan.md`` §5 D1 A3.

Kapsam:

* Generated (v2) export motor dosyasını da yamalar: ``example()`` 2×76000 N
  (toplam 152 kN = 1.178294 bant içi) → ``applied=True``, motor-başı
  0.589147; diskteki ``engine/F100-PW-229.xml`` etiketleri ``values`` ile
  eşit; 2 ``<engine>``; FCS ``throttle_gain`` 2.0 (stok f16 sözleşmesi:
  0.5 = askerî güç, 1.0 = tam art-yakıcı); ``verify_variant`` True; iki
  dizine export bayt-eşit.
* W12.1: bant 0.30–1.60 (toplam 38 700–206 400 N) → ``conventional``
  1×76000 N (0.589) artık bant İÇİdir: ``applied=True``, motor-başı 0.589147,
  ``values`` yamalı. Bant dışı örnekler: sentetik ``single_20k``
  (1×20000 N = 0.155) ve ``flying_wing`` (1×12000 N = 0.093):
  ``applied=False``, ``identity=True``, açık ``skip_reason``, motor dosyası
  stok şablonun bayt-eşit kopyası, ``verify_variant`` True.
* ``spool_tau_s=2.0, sfc_scale=1.2`` (tandem): ``bypassratio=0.885714``,
  ``tsfc=0.888``, ``atsfc=2.46``, beş etiket değişir; bant dışı spool/sfc ve
  turbojet atlanır.
* Bozulma kanıtı: ``values`` değiştirilirse ya da motor dosyası stokla
  değiştirilirse ``verify_variant`` hata verir.
* ``@pytest.mark.sim`` statik itki: legacy example ve generated tandem
  (2 motor) toplam itkisi 152 kN'ın ±%3'ü, motor farkı < %1 (legacy fan-out:
  taban 1.0 + ``[1]`` 2.0; generated: skaler taban 1.0 yeterli).
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from airframe import aircraft_xml, xml_export
from airframe.definition import AircraftDefinition
from airframe.families import family_definition

LBF_TO_N: float = 4.4482216152605
TOTAL_THRUST_SCALE: float = 152000.0 / 129000.0
PER_ENGINE_THRUST_SCALE: float = 76000.0 / 129000.0
STOCK_VALUES: dict[str, float] = {
    "milthrust": 17800.0,
    "maxthrust": 29000.0,
    "tsfc": 0.74,
    "atsfc": 2.05,
    "bypassratio": 0.4,
}
PATCHED_VALUES: dict[str, float] = {
    "milthrust": 17800.0 * PER_ENGINE_THRUST_SCALE,
    "maxthrust": 29000.0 * PER_ENGINE_THRUST_SCALE,
    "tsfc": 0.74,
    "atsfc": 2.05,
    "bypassratio": 0.4,
}


def _require_export_deps() -> None:
    """Generated export gerçek aero_model/mass_budget (AeroSandbox) ve motor
    yaması için stok JSBSim şablonunu (jsbsim paket dizini) ister."""
    if importlib.util.find_spec("aerosandbox") is None or importlib.util.find_spec(
        "jsbsim"
    ) is None:
        pytest.skip("aerosandbox/jsbsim kurulu değil (generated export)")


def _stock_bytes() -> bytes:
    _name, path = xml_export.locate_stock_engine_xml()
    return path.read_bytes()


def _disk_values(report: dict[str, Any]) -> dict[str, float]:
    ep = report["engine_patch"]
    engine_path = Path(report["out_dir"]) / ep["engine_file"]
    return xml_export._engine_tag_values(
        engine_path.read_text(encoding="utf-8"), xml_export._ENGINE_PATCH_TAGS
    )


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, Any]]:
    """Örnek + tandem + conventional (bant İÇİ) + single_20k (bant dışı) export."""
    _require_export_deps()
    root = tmp_path_factory.mktemp("w12_engine_patch")
    single_20k = AircraftDefinition.example().to_dict()
    single_20k["aircraft_id"] = "jet_single_20000"
    # W12.1: bant dışı örnek için sentetik tek motor 20000 N (0.155).
    single_20k["engine"] = {**single_20k["engine"], "count": 1, "max_thrust_n": 20000.0}
    definitions = {
        "example": AircraftDefinition.example().to_dict(),
        "tandem": family_definition("tandem", generation=0),
        "conventional": family_definition("conventional", generation=0),
        "single_20k": single_20k,
    }
    reports: dict[str, dict[str, Any]] = {}
    for name, definition in definitions.items():
        reports[name] = aircraft_xml.export_jsbsim_aircraft(
            definition, root / name, reset_name="gen_variant"
        )
    return reports


# ------------------------------------------- 1) bant içi: example ve tandem


def test_generated_example_and_tandem_engine_patch_applied(
    generated: dict[str, dict[str, Any]],
) -> None:
    """Example 2×76000 (ve tandem) generated export: yama uygulanır, kanıtlanır."""
    stock = _stock_bytes()
    for name in ("example", "tandem"):
        report = generated[name]
        assert report["kind"] == "generated"
        assert report["propulsion"]["count"] == 2
        assert report["propulsion"]["total_thrust_n"] == pytest.approx(152000.0)
        assert report["propulsion"]["thrust_per_engine_n"] == pytest.approx(76000.0)
        assert report["propulsion"]["engine_file"] == "F100-PW-229"
        ep = report["engine_patch"]
        assert ep["applied"] is True
        assert ep["skip_reason"] is None
        assert ep["identity"] is False
        assert ep["engine_type"] == "turbofan"
        assert ep["engine_file"] == "engine/F100-PW-229.xml"
        assert ep["count"] == 2
        assert ep["max_thrust_n"] == pytest.approx(76000.0)
        assert ep["thrust_scale"] == pytest.approx(TOTAL_THRUST_SCALE, abs=1e-9)
        assert ep["per_engine_thrust_scale"] == pytest.approx(
            PER_ENGINE_THRUST_SCALE, abs=1e-9
        )
        assert ep["total_thrust_n"] == pytest.approx(152000.0)
        assert ep["values"]["milthrust"] == pytest.approx(10486.821705, abs=1e-6)
        assert ep["values"]["maxthrust"] == pytest.approx(17085.271318, abs=1e-6)
        assert ep["values"]["tsfc"] == pytest.approx(0.74)
        assert ep["values"]["atsfc"] == pytest.approx(2.05)
        assert ep["values"]["bypassratio"] == pytest.approx(0.4)
        for tag, expected in PATCHED_VALUES.items():
            assert ep["values"][tag] == pytest.approx(expected, abs=1e-6, rel=1e-9)
        assert set(ep["changes"]) == {"milthrust", "maxthrust"}
        # Diskteki motor dosyası: etiketler values ile eşit, stok değil, imza tutarlı.
        disk = _disk_values(report)
        for tag in xml_export._ENGINE_PATCH_TAGS:
            assert disk[tag] == pytest.approx(ep["values"][tag], abs=1e-6)
        engine_path = Path(report["out_dir"]) / ep["engine_file"]
        engine_bytes = engine_path.read_bytes()
        assert engine_bytes != stock
        assert ep["source_sha256"] == hashlib.sha256(stock).hexdigest()
        assert ep["output_sha256"] == hashlib.sha256(engine_bytes).hexdigest()
        # Uçak XML'i: 2 <engine>, indeksli gaz çıkışı, throttle_gain 2.0.
        root = ET.parse(report["paths"]["aircraft"]).getroot()
        engines = root.findall("propulsion/engine")
        assert len(engines) == 2
        assert all(engine.get("file") == "F100-PW-229" for engine in engines)
        outputs = {
            (node.text or "").strip()
            for node in root.find("flight_control").iter("output")
        }
        assert "fcs/throttle-pos-norm[0]" in outputs
        assert "fcs/throttle-pos-norm[1]" in outputs
        assert "fcs/throttle-pos-norm" not in outputs
        gains = [
            float(node.findtext("gain"))
            for node in root.iter("pure_gain")
            if "throttle" in (node.get("name") or "")
        ]
        assert len(gains) == 2
        assert all(gain == pytest.approx(2.0) for gain in gains)
        assert report["fcs"]["throttle_gain"] == pytest.approx(2.0)
        # Doğrulama: verify_variant True, checks engine_patch içerir.
        assert report["verification"]["ok"] is True
        assert "engine_patch" in report["verification"]["checks"]
        assert report["verification"]["engine_patch"]["applied"] is True
        assert report["verification"]["engine_patch"]["identity"] is False
        assert xml_export.verify_variant(report) is True
        assert aircraft_xml.verify_generated_variant(report) is True


def test_generated_export_two_dirs_byte_equal(tmp_path: Path) -> None:
    """Aynı tanım iki ayrı dizine bayt-eşit XML + motor dosyası üretir."""
    _require_export_deps()
    definition = AircraftDefinition.example().to_dict()
    first = aircraft_xml.export_jsbsim_aircraft(
        definition, tmp_path / "one", reset_name="gen_variant"
    )
    second = aircraft_xml.export_jsbsim_aircraft(
        copy.deepcopy(definition), tmp_path / "two", reset_name="gen_variant"
    )
    assert first["engine_patch"]["applied"] is True
    assert first["sha256"] == second["sha256"]
    assert first["engine_patch"]["output_sha256"] == second["engine_patch"]["output_sha256"]
    for relative, digest in first["sha256"].items():
        bytes_one = (Path(first["out_dir"]) / relative).read_bytes()
        bytes_two = (Path(second["out_dir"]) / relative).read_bytes()
        assert bytes_one == bytes_two, relative
        assert hashlib.sha256(bytes_one).hexdigest() == digest, relative
    engine_rel = first["engine_patch"]["engine_file"]
    assert (Path(first["out_dir"]) / engine_rel).read_bytes() == (
        Path(second["out_dir"]) / engine_rel
    ).read_bytes()


# ------------------------------------------- 2) bant dışı: stok kopya + skip


def test_generated_conventional_single_76000_now_in_band_applied(
    generated: dict[str, dict[str, Any]],
) -> None:
    """W12.1: conventional 1×76000 N = 0.589 artık bant İÇİ (0.30–1.60) → yama uygulanır."""
    report = generated["conventional"]
    ep = report["engine_patch"]
    assert report["propulsion"]["count"] == 1
    assert report["propulsion"]["total_thrust_n"] == pytest.approx(76000.0)
    assert ep["applied"] is True
    assert ep["skip_reason"] is None
    assert ep["identity"] is False
    assert ep["count"] == 1
    assert ep["max_thrust_n"] == pytest.approx(76000.0)
    assert ep["thrust_scale"] == pytest.approx(76000.0 / 129000.0, abs=1e-9)
    assert ep["per_engine_thrust_scale"] == pytest.approx(76000.0 / 129000.0, abs=1e-9)
    assert ep["total_thrust_n"] == pytest.approx(76000.0)
    assert ep["values"] == pytest.approx(PATCHED_VALUES)
    assert _disk_values(report) == pytest.approx(PATCHED_VALUES)
    assert report["verification"]["ok"] is True
    assert report["verification"]["engine_patch"]["applied"] is True
    assert xml_export.verify_variant(report) is True
    assert aircraft_xml.verify_generated_variant(report) is True


def test_generated_single_20000_out_of_band_skips_with_stock_copy(
    generated: dict[str, dict[str, Any]],
) -> None:
    """Bant dışı örnek (W12.1): tek motor 20000 N = 0.155 → yama atlanır, stok kopya kalır."""
    report = generated["single_20k"]
    stock = _stock_bytes()
    ep = report["engine_patch"]
    assert ep["applied"] is False
    assert ep["identity"] is True
    assert isinstance(ep["skip_reason"], str)
    assert "thrust_scale bant dışı" in ep["skip_reason"]
    assert "toplam=1×20000.0 N" in ep["skip_reason"]
    assert ep["changes"] == {}
    assert ep["count"] == 1
    assert ep["max_thrust_n"] == pytest.approx(20000.0)
    assert ep["thrust_scale"] == pytest.approx(20000.0 / 129000.0, abs=1e-9)
    assert ep["per_engine_thrust_scale"] == pytest.approx(20000.0 / 129000.0, abs=1e-9)
    assert ep["total_thrust_n"] == pytest.approx(20000.0)
    assert ep["values"] == pytest.approx(STOCK_VALUES)
    assert ep["requested"] == {"spool_tau_s": None, "sfc_scale": None}
    # Diskte motor dosyası stok şablonun bayt-eşit kopyası; imzalar stok.
    engine_bytes = (Path(report["out_dir"]) / ep["engine_file"]).read_bytes()
    assert engine_bytes == stock
    assert ep["source_sha256"] == ep["output_sha256"] == hashlib.sha256(stock).hexdigest()
    assert _disk_values(report) == pytest.approx(STOCK_VALUES)
    assert report["verification"]["ok"] is True
    assert report["verification"]["engine_patch"]["applied"] is False
    assert report["verification"]["engine_patch"]["identity"] is True
    assert xml_export.verify_variant(report) is True
    assert any("engine_patch atlandi" in note for note in report["notes"])


def test_generated_flying_wing_12000_out_of_band(tmp_path: Path) -> None:
    """Flying wing 1×12000 = 0.093 bant dışı: stok motor kopyası + skip_reason."""
    _require_export_deps()
    definition = family_definition("flying_wing", generation=0)
    assert definition["engine"]["count"] == 1
    assert definition["engine"]["max_thrust_n"] == pytest.approx(12000.0)
    report = aircraft_xml.export_jsbsim_aircraft(
        definition, tmp_path / "flying_wing", reset_name="gen_variant"
    )
    ep = report["engine_patch"]
    assert ep["applied"] is False
    assert ep["identity"] is True
    assert "thrust_scale bant dışı" in ep["skip_reason"]
    assert ep["thrust_scale"] == pytest.approx(12000.0 / 129000.0, abs=1e-9)
    assert ep["total_thrust_n"] == pytest.approx(12000.0)
    assert (Path(report["out_dir"]) / ep["engine_file"]).read_bytes() == _stock_bytes()
    assert xml_export.verify_variant(report) is True


# ------------------------------------------- 3) spool_tau_s / sfc_scale


def test_generated_spool_and_sfc_in_band_rewrites_five_tags(tmp_path: Path) -> None:
    """Tandem + spool 2.0 sn + sfc 1.2: beş etiket de değişir, doğrulanır."""
    _require_export_deps()
    definition = family_definition("tandem", generation=0)
    definition["engine"]["spool_tau_s"] = 2.0
    definition["engine"]["sfc_scale"] = 1.2
    report = aircraft_xml.export_jsbsim_aircraft(
        definition, tmp_path / "spool_sfc", reset_name="gen_variant"
    )
    ep = report["engine_patch"]
    assert ep["applied"] is True
    assert ep["skip_reason"] is None
    assert ep["identity"] is False
    assert ep["engine_type"] == "turbofan"
    assert ep["spool_tau_s"] == pytest.approx(2.0)
    assert ep["sfc_scale"] == pytest.approx(1.2)
    expected_bypass = xml_export.bypass_ratio_from_spool_tau(2.0)
    assert expected_bypass == pytest.approx(0.8857142857, abs=1e-9)
    assert ep["bypass_ratio"] == pytest.approx(expected_bypass, abs=1e-9)
    assert ep["values"]["bypassratio"] == pytest.approx(0.885714, abs=1e-6)
    assert ep["values"]["tsfc"] == pytest.approx(0.888, abs=1e-9)
    assert ep["values"]["atsfc"] == pytest.approx(2.46, abs=1e-9)
    assert ep["values"]["milthrust"] == pytest.approx(10486.821705, abs=1e-6)
    assert ep["values"]["maxthrust"] == pytest.approx(17085.271318, abs=1e-6)
    assert set(ep["changes"]) == {
        "milthrust",
        "maxthrust",
        "tsfc",
        "atsfc",
        "bypassratio",
    }
    disk = _disk_values(report)
    assert disk["bypassratio"] == pytest.approx(0.885714, abs=1e-6)
    assert disk["tsfc"] == pytest.approx(0.888, abs=1e-6)
    assert disk["atsfc"] == pytest.approx(2.46, abs=1e-6)
    for tag in xml_export._ENGINE_PATCH_TAGS:
        assert disk[tag] == pytest.approx(ep["values"][tag], abs=1e-6)
    assert report["verification"]["engine_patch"]["applied"] is True
    assert xml_export.verify_variant(report) is True


def test_generated_out_of_band_spool_sfc_turbojet_skipped(tmp_path: Path) -> None:
    """spool 5.0 / sfc 2.5 / turbojet: yama atlanır, stok motor kopyası kalır."""
    _require_export_deps()
    stock = _stock_bytes()
    base = family_definition("tandem", generation=0)
    cases = (
        ("spool_bad", {"spool_tau_s": 5.0}, "spool_tau_s bant dışı"),
        ("sfc_bad", {"sfc_scale": 2.5}, "sfc_scale bant dışı"),
        ("turbojet", {"type": "turbojet"}, "turbofan"),
    )
    for name, override, needle in cases:
        definition = copy.deepcopy(base)
        definition["engine"].update(override)
        report = aircraft_xml.export_jsbsim_aircraft(
            definition, tmp_path / name, reset_name="gen_variant"
        )
        ep = report["engine_patch"]
        assert ep["applied"] is False, name
        assert ep["identity"] is True, name
        assert isinstance(ep["skip_reason"], str) and needle in ep["skip_reason"], name
        assert ep["changes"] == {}, name
        assert ep["values"] == pytest.approx(STOCK_VALUES), name
        assert (Path(report["out_dir"]) / ep["engine_file"]).read_bytes() == stock, name
        assert report["verification"]["ok"] is True, name
        assert report["verification"]["engine_patch"]["applied"] is False, name
        assert xml_export.verify_variant(report) is True, name
    # Atlama nedeni istek değerlerini taşır (tanı; sessiz kırpma yok).
    spool_report = aircraft_xml.export_jsbsim_aircraft(
        {**copy.deepcopy(base), "engine": {**base["engine"], "spool_tau_s": 5.0}},
        tmp_path / "spool_requested",
        reset_name="gen_variant",
    )
    assert spool_report["engine_patch"]["requested"]["spool_tau_s"] == pytest.approx(5.0)


# ------------------------------------------- 4) bozulma kanıtları


def test_generated_verify_catches_tampered_values_and_engine_file(tmp_path: Path) -> None:
    """values değiştirilir ya da motor dosyası stokla değiştirilirse verify hata."""
    _require_export_deps()
    definition = AircraftDefinition.example().to_dict()

    # (a) Rapordaki values milthrust değiştirilir → diskle uyuşmaz → hata.
    report_a = aircraft_xml.export_jsbsim_aircraft(
        copy.deepcopy(definition), tmp_path / "tamper_values", reset_name="gen_variant"
    )
    bad_values = copy.deepcopy(report_a)
    bad_values["engine_patch"]["values"]["milthrust"] = 99999.0
    with pytest.raises(ValueError, match="engine_patch doğrulaması"):
        xml_export.verify_variant(bad_values)
    assert xml_export.verify_variant(report_a) is True

    # (b) Motor dosyası stok şablonla değiştirilir (sha256 haritası ve
    #     output_sha256 da stokla güncellenir → sha kapısı geçilir) → diskteki
    #     etiketler rapordaki values ile uyuşmaz → verify hata verir.
    report_b = aircraft_xml.export_jsbsim_aircraft(
        copy.deepcopy(definition), tmp_path / "tamper_file", reset_name="gen_variant"
    )
    engine_rel = report_b["engine_patch"]["engine_file"]
    engine_path = Path(report_b["out_dir"]) / engine_rel
    stock_bytes = _stock_bytes()
    stock_sha = hashlib.sha256(stock_bytes).hexdigest()
    engine_path.write_bytes(stock_bytes)
    report_b["sha256"][engine_rel] = stock_sha
    report_b["engine_patch"]["output_sha256"] = stock_sha
    with pytest.raises(ValueError, match="engine_patch doğrulaması"):
        xml_export.verify_variant(report_b)

    # (c) Uygulanmış yama "atlandı" gibi raporlanır → dosya stok değil → hata.
    report_c = aircraft_xml.export_jsbsim_aircraft(
        copy.deepcopy(definition), tmp_path / "tamper_skip", reset_name="gen_variant"
    )
    bad_skip = copy.deepcopy(report_c)
    bad_skip["engine_patch"]["applied"] = False
    bad_skip["engine_patch"]["skip_reason"] = "uydurma"
    with pytest.raises(ValueError, match="engine_patch doğrulaması"):
        xml_export.verify_variant(bad_skip)


def test_legacy_export_example_engine_patch_matches_generated_values(tmp_path: Path) -> None:
    """Legacy ``export_f16_variant`` yaması generated ile aynı değerleri yazar."""
    _require_export_deps()
    report = xml_export.export_f16_variant(
        AircraftDefinition.example(),
        tmp_path / "legacy",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=True,
    )
    ep = report["engine_patch"]
    assert ep["identity"] is False
    assert ep["count"] == 2
    assert ep["thrust_scale"] == pytest.approx(TOTAL_THRUST_SCALE, abs=1e-9)
    assert ep["per_engine_thrust_scale"] == pytest.approx(PER_ENGINE_THRUST_SCALE, abs=1e-9)
    assert ep["total_thrust_n"] == pytest.approx(152000.0)
    for tag, expected in PATCHED_VALUES.items():
        assert ep["values"][tag] == pytest.approx(expected, abs=1e-6, rel=1e-9)
    assert set(ep["changes"]) == {"milthrust", "maxthrust"}
    disk = xml_export._engine_tag_values(
        (Path(report["out_dir"]) / ep["engine_file"]).read_text(encoding="utf-8"),
        xml_export._ENGINE_PATCH_TAGS,
    )
    for tag in xml_export._ENGINE_PATCH_TAGS:
        assert disk[tag] == pytest.approx(ep["values"][tag], abs=1e-6)
    assert xml_export.verify_variant(report) is True


# ------------------------------------------- 5) @sim: statik itki (legacy + generated)


def _static_thrust_lbs(jsbsim: Any, entry: dict[str, Any], aircraft_def: dict[str, Any]) -> list[float]:
    """Varyantı yükler, 2 motoru çalıştırır, tam gaz fan-out ile 2 s statik koşar."""
    from runner_jsbsim import flight as flight_mod

    scenario = {
        "scenario_id": "w12-static-000001",
        "seed": 1,
        "profile": "full_mission",
        "mass_kg": 9000.0,
        "cg_offset_m": 0.0,
        "wind": {
            "speed_kt": 0.0,
            "direction_deg": 0.0,
            "gust_kt": 0.0,
            "shear": {"enabled": False, "top_alt_m": 0.0},
        },
        "failure": {"type": "none", "onset_phase": "takeoff", "severity": 0.0},
    }
    fdm, psi0, _lat, _lon, _mass, _frac, _info = flight_mod._setup_fdm(
        jsbsim, scenario, entry
    )
    count = flight_mod._resolve_engine_count(aircraft_def, entry, fdm)
    ap = flight_mod._BaselineAutopilot(psi0, {"type": "none"}, engine_count=count)
    for index in range(count):
        fdm.set_property_value(f"propulsion/engine[{index}]/set-running", 1)
    # Statik tutma: Mach ≈ 0 (öteleme integratörü kapalı).
    fdm.set_property_value("simulation/integrator/rate/translational", 0)
    ap._write(fdm, "fcs/throttle-cmd-norm", 1.0)
    for _ in range(round(2.0 / flight_mod.DT)):
        fdm.run()
    return [
        float(fdm.get_property_value(f"propulsion/engine[{index}]/thrust-lbs"))
        for index in range(count)
    ]


@pytest.mark.sim
def test_sim_static_thrust_legacy_and_generated_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Legacy example + generated tandem: statik toplam 152 kN ±%3, motor farkı <%1."""
    if importlib.util.find_spec("jsbsim") is None or importlib.util.find_spec(
        "aerosandbox"
    ) is None:
        pytest.skip("jsbsim/aerosandbox kurulu değil")
    jsbsim = pytest.importorskip("jsbsim")
    from runner_jsbsim import flight as flight_mod

    monkeypatch.setenv("EVO_VARIANT_CACHE", str(tmp_path / "variants"))
    legacy_def = AircraftDefinition.example().to_dict()
    legacy_entry = flight_mod.prepare_aircraft_variant(legacy_def)
    legacy_block = legacy_entry["manifest"]["engine_patch"]
    assert legacy_block["identity"] is False
    assert legacy_block["count"] == 2
    assert legacy_block["thrust_scale"] == pytest.approx(TOTAL_THRUST_SCALE, abs=1e-9)
    assert legacy_block["per_engine_thrust_scale"] == pytest.approx(
        PER_ENGINE_THRUST_SCALE, abs=1e-9
    )
    legacy_thrusts = _static_thrust_lbs(jsbsim, legacy_entry, legacy_def)
    assert len(legacy_thrusts) == 2
    legacy_total_n = sum(legacy_thrusts) * LBF_TO_N
    assert legacy_total_n == pytest.approx(152000.0, rel=0.03)
    legacy_rel = abs(legacy_thrusts[0] - legacy_thrusts[1]) / max(legacy_thrusts)
    assert legacy_rel < 0.01

    # Generated yol: tandem (2×76000, bant içi) — FCS skaler gazı ×2 sürer.
    gen_def = family_definition("tandem", generation=0)
    gen_entry = flight_mod.prepare_aircraft_variant(gen_def)
    gen_block = gen_entry["manifest"]["engine_patch"]
    assert gen_block["applied"] is True
    assert gen_block["identity"] is False
    assert gen_block["count"] == 2
    gen_thrusts = _static_thrust_lbs(jsbsim, gen_entry, gen_def)
    assert len(gen_thrusts) == 2
    gen_total_n = sum(gen_thrusts) * LBF_TO_N
    assert gen_total_n == pytest.approx(152000.0, rel=0.03)
    gen_rel = abs(gen_thrusts[0] - gen_thrusts[1]) / max(gen_thrusts)
    assert gen_rel < 0.01
