"""W12.2 A5 — CG düzeltmesi testleri (A3 ``cg_trim`` pointmass + A1 fiziksel CG).

Kapsam:

* **A3 XML:** legacy ``export_f16_variant`` ve generated ``export_jsbsim_aircraft``
  çıktısında ``mass_balance/pointmass[0]`` adı ``cg_trim``, ağırlık 0, konum
  (0, 0, 0); payload varsa sıra ``[cg_trim, payload-bay]``; ``verify_variant`` /
  ``verify_generated_variant`` True; iki ayrı dizine export bayt-eşit.
* **A1 doğrulama:** ``_cg_offset_m`` (yok/None/bool → 0; ±0.05; sınır dışı /
  metin / NaN / inf → Türkçe ``ValueError``).
* **Senaryo etkin tekilliği:** ``gen_mission_scenarios(count, seed)`` cg dâhil
  tam kayıt anahtarıyla tekil (20/20, 60/60, 250/250); cg dışı çekirdeği aynı
  olan çiftler (ör. m1500-000000 ↔ m1500-000010) yalnız ``cg_offset_m`` ile
  ayrılır.
* **Sim (``@pytest.mark.sim``):** ``_setup_fdm`` üç CG değerinde (aynı senaryo
  kimliği) toplam ağırlığı korur (±0.02 lb), hedef CG'yi tutar (±0.05 in),
  ``cg_trim`` pointmass'ini 800 lb / tank 2200 lb yapar, cg=0 yolunda balast 0
  ve ``cg_trim_x_in is None``; gerçek ``run_flight`` entegrasyonu m1500-000000
  (cg −0.05) ve m1500-000005 (cg 0.0) için ``aircraft_variant.mass`` yeni
  alanlarını doldurur, kütle senaryo ``mass_kg`` ile uyumludur ve en az bir
  uçuş metriği farklıdır.
"""

from __future__ import annotations

import copy
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from airframe.definition import default_aircraft_definition
from runner_jsbsim import flight as flight_mod

REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent


def _parse_xml(path: Path) -> ET.Element:
    return ET.fromstring(path.read_text(encoding="utf-8"))


def _pointmass_summary(root: ET.Element) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for node in root.findall("mass_balance/pointmass"):
        location = node.find("location")
        out.append(
            {
                "name": node.get("name"),
                "weight": float((node.findtext("weight") or "nan").strip()),
                "x": float((location.findtext("x") or "nan").strip()) if location is not None else None,
                "y": float((location.findtext("y") or "nan").strip()) if location is not None else None,
                "z": float((location.findtext("z") or "nan").strip()) if location is not None else None,
            }
        )
    return out


# ------------------------------------------------------------------ A3: XML cg_trim


@pytest.mark.sim
def test_generated_xml_cg_trim_first_verify_and_determinism(tmp_path: Path) -> None:
    """Generated XML: cg_trim ilk pointmass (0 lb, 0,0,0); payload sonra; bayt-eşit."""
    sys.path.insert(0, str(TESTS_DIR))
    import test_w11_aircraft_xml as w11xml

    from airframe.aircraft_xml import export_jsbsim_aircraft, verify_generated_variant

    defn = w11xml._make_def("conventional")
    plain_a = export_jsbsim_aircraft(
        copy.deepcopy(defn), tmp_path / "plain_a", reset_name="gen_variant",
        aero=w11xml._make_aero(defn), mass=w11xml._make_mass(defn),
    )
    plain_b = export_jsbsim_aircraft(
        copy.deepcopy(defn), tmp_path / "plain_b", reset_name="gen_variant",
        aero=w11xml._make_aero(defn), mass=w11xml._make_mass(defn),
    )
    pay_a = export_jsbsim_aircraft(
        copy.deepcopy(defn), tmp_path / "pay_a", reset_name="gen_variant",
        aero=w11xml._make_aero(defn), mass=w11xml._make_mass(defn, payload_kg=250.0),
        payload_kg=250.0, payload_station_m=1.5,
    )
    pay_b = export_jsbsim_aircraft(
        copy.deepcopy(defn), tmp_path / "pay_b", reset_name="gen_variant",
        aero=w11xml._make_aero(defn), mass=w11xml._make_mass(defn, payload_kg=250.0),
        payload_kg=250.0, payload_station_m=1.5,
    )
    # Doğrulayıcılar cg_trim'i zorunlu tutar.
    assert verify_generated_variant(plain_a) is True
    assert verify_generated_variant(plain_b) is True
    assert verify_generated_variant(pay_a) is True
    assert verify_generated_variant(pay_b) is True
    # İçerik: cg_trim her zaman ilk pointmass; payload ondan sonra.
    plain_root = _parse_xml(Path(plain_a["paths"]["aircraft"]))
    plain_pms = _pointmass_summary(plain_root)
    assert [item["name"] for item in plain_pms] == ["cg_trim"]
    assert plain_pms[0]["weight"] == pytest.approx(0.0)
    assert (plain_pms[0]["x"], plain_pms[0]["y"], plain_pms[0]["z"]) == (0.0, 0.0, 0.0)
    pay_root = _parse_xml(Path(pay_a["paths"]["aircraft"]))
    pay_pms = _pointmass_summary(pay_root)
    assert [item["name"] for item in pay_pms] == ["cg_trim", "payload-bay"]
    assert pay_pms[0]["weight"] == pytest.approx(0.0)
    assert pay_pms[1]["weight"] == pytest.approx(250.0 / 0.45359237, abs=2e-3)
    # Determinizm: iki ayrı dizin bayt-eşit ve sha256 haritaları aynı.
    for left, right in ((plain_a, plain_b), (pay_a, pay_b)):
        assert left["sha256"] == right["sha256"]
        for relative in left["sha256"]:
            assert (Path(left["out_dir"]) / relative).read_bytes() == (
                Path(right["out_dir"]) / relative
            ).read_bytes(), relative


@pytest.mark.sim
def test_legacy_export_cg_trim_first_verify_and_determinism(tmp_path: Path) -> None:
    """Legacy ``export_f16_variant``: cg_trim ilk pointmass; payload sonra; bayt-eşit."""
    from airframe import xml_export

    definition = default_aircraft_definition()
    plain_a = xml_export.export_f16_variant(definition, tmp_path / "leg_a", reset_name="gen_variant")
    plain_b = xml_export.export_f16_variant(
        copy.deepcopy(definition), tmp_path / "leg_b", reset_name="gen_variant"
    )
    pay_a = xml_export.export_f16_variant(
        copy.deepcopy(definition), tmp_path / "leg_pay_a", reset_name="gen_variant",
        payload_kg=250.0, payload_station_m=1.5,
    )
    assert xml_export.verify_variant(plain_a) is True
    assert xml_export.verify_variant(plain_b) is True
    assert xml_export.verify_variant(pay_a) is True
    plain_root = _parse_xml(Path(plain_a["paths"]["aircraft"]))
    plain_pms = _pointmass_summary(plain_root)
    assert plain_pms and plain_pms[0]["name"] == "cg_trim"
    assert plain_pms[0]["weight"] == pytest.approx(0.0)
    assert (plain_pms[0]["x"], plain_pms[0]["y"], plain_pms[0]["z"]) == (0.0, 0.0, 0.0)
    # Payload yokken tek pointmass cg_trim'dir (0 lb).
    assert [item["name"] for item in plain_pms] == ["cg_trim"]
    pay_root = _parse_xml(Path(pay_a["paths"]["aircraft"]))
    pay_pms = _pointmass_summary(pay_root)
    assert pay_pms[0]["name"] == "cg_trim"
    assert "payload-bay" in [item["name"] for item in pay_pms]
    assert [item["name"] for item in pay_pms].index("cg_trim") < [
        item["name"] for item in pay_pms
    ].index("payload-bay")
    # Determinizm: aynı girdi iki dizinde bayt-eşit XML + aynı sha256 haritası.
    assert plain_a["sha256"] == plain_b["sha256"]
    for relative in plain_a["sha256"]:
        assert (Path(plain_a["out_dir"]) / relative).read_bytes() == (
            Path(plain_b["out_dir"]) / relative
        ).read_bytes(), relative


# ------------------------------------------------------------------ A1: _cg_offset_m


def test_cg_offset_m_validation() -> None:
    assert flight_mod.CG_OFFSET_MAX_M == pytest.approx(0.5)
    assert flight_mod.CG_TRIM_BALLAST_MAX_LBS == pytest.approx(800.0)
    assert flight_mod.CG_TRIM_WEIGHT_TOL_LBS == pytest.approx(0.02)
    assert flight_mod.CG_TRIM_CG_TOL_IN == pytest.approx(0.05)
    assert flight_mod.M_PER_INCH == pytest.approx(0.0254)
    # Alan yok / None / bool → 0.0 (bool sayı değildir).
    assert flight_mod._cg_offset_m({}) == 0.0
    for neutral in (None, True, False):
        assert flight_mod._cg_offset_m({"cg_offset_m": neutral}) == 0.0
    # Geçerli değerler: işaret korunur, sınır ±0.5 kabul.
    for value in (-0.5, -0.05, 0.0, 0.05, 0.5, 0, -1e-9):
        assert flight_mod._cg_offset_m({"cg_offset_m": value}) == pytest.approx(float(value))
    # Sayısal değil / sonlu değil / sınır dışı → Türkçe ValueError (sessiz kırpma yok).
    for bad in ("0.05", [0.05], float("nan"), float("inf"), float("-inf"), 0.6, -0.6, 1.0):
        with pytest.raises(ValueError, match="cg_offset_m"):
            flight_mod._cg_offset_m({"cg_offset_m": bad})


# ------------------------------------------------------------------ senaryo etkin tekilliği


def test_mission_scenarios_unique_including_cg_and_core_duplicates() -> None:
    """cg dâhil tam kayıt tekil: 20/20, 60/60, 250/250 (44/145/1500/1800/1812)."""
    from scenarios.mission import gen_mission_scenarios

    for seed in (44, 145, 1500, 1800, 1812):
        for count in (20, 60, 250):
            scenarios = gen_mission_scenarios(count, seed=seed)
            keys = [json.dumps(item, sort_keys=True, ensure_ascii=False) for item in scenarios]
            assert len(keys) == count and len(set(keys)) == count, (seed, count)
            cgs = [float(item["cg_offset_m"]) for item in scenarios]
            assert all(math.isfinite(cg) and abs(cg) <= 0.5 for cg in cgs)
            assert any(abs(cg) > 1e-12 for cg in cgs)
            assert any(abs(cg) <= 1e-12 for cg in cgs)
    # 250'lik havuzda cg dışı çekirdeği aynı olan çiftler yalnız cg_offset_m ile ayrılır;
    # cg dâhil edilince hepsi tekil olur (m1500-000000 ↔ m1500-000010: -0.05 ↔ +0.05).
    scenarios250 = gen_mission_scenarios(250, seed=1500)
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in scenarios250:
        core = copy.deepcopy(item)
        core.pop("cg_offset_m", None)
        core.pop("scenario_id", None)
        groups.setdefault(json.dumps(core, sort_keys=True), []).append(item)
    dup_groups = [group for group in groups.values() if len(group) > 1]
    assert len(dup_groups) == 10  # W12.5: rüzgârsız kopyalar ayıklandı (eski 12)
    assert all(len({round(float(r["cg_offset_m"]), 9) for r in group}) > 1 for group in dup_groups)
    pair = next(
        group
        for group in dup_groups
        if {r["scenario_id"] for r in group} == {"m1500-000000", "m1500-000010"}
    )
    by_id = {r["scenario_id"]: r for r in pair}
    assert by_id["m1500-000000"]["cg_offset_m"] == pytest.approx(-0.05)
    assert by_id["m1500-000010"]["cg_offset_m"] == pytest.approx(0.05)
    core_a = {k: v for k, v in by_id["m1500-000000"].items() if k not in ("scenario_id", "cg_offset_m")}
    core_b = {k: v for k, v in by_id["m1500-000010"].items() if k not in ("scenario_id", "cg_offset_m")}
    assert core_a == core_b


# ------------------------------------------------------------------ sim: _setup_fdm ve uçuş


@pytest.mark.sim
def test_sim_cg_trim_setup_fdm_conserves_weight_and_hits_target_cg() -> None:
    """Varyant yolunda cg_offset_m fiziksel: ağırlık korunur, CG hedefi tutulur."""
    jsbsim = pytest.importorskip("jsbsim")
    from scenarios.mission import gen_mission_scenarios

    base_scenario = copy.deepcopy(gen_mission_scenarios(20, seed=1500)[0])
    aircraft_def = default_aircraft_definition().to_dict()
    variant = flight_mod.prepare_aircraft_variant(copy.deepcopy(aircraft_def))
    rows: dict[float, dict[str, Any]] = {}
    for delta in (-0.05, 0.0, 0.05):
        scenario = copy.deepcopy(base_scenario)
        scenario["cg_offset_m"] = delta
        fdm, _psi0, _lat0, _lon0, mass_real, _mass_frac, mass_info = flight_mod._setup_fdm(
            jsbsim, scenario, variant
        )
        assert mass_info is not None
        weight = float(fdm.get_property_value("inertia/weight-lbs"))
        cg_x = float(fdm.get_property_value("inertia/cg-x-in"))
        pointmass_weight = float(fdm.get_property_value("inertia/pointmass-weight-lbs[0]"))
        pointmass_x = float(fdm.get_property_value("inertia/pointmass-location-X-inches[0]"))
        tank_sum = sum(
            float(fdm.get_property_value(f"propulsion/tank[{index}]/contents-lbs"))
            for index in range(4)
        )
        rows[delta] = {
            "weight": weight,
            "cg_x": cg_x,
            "pointmass_weight": pointmass_weight,
            "pointmass_x": pointmass_x,
            "tank_sum": tank_sum,
            "mass_real": mass_real,
            "mass_info": mass_info,
        }
        assert mass_info["cg_offset_m"] == pytest.approx(delta)
        assert mass_info["mass_actual_lbs"] == pytest.approx(weight, abs=0.02)
        assert mass_info["mass_actual_kg"] == pytest.approx(mass_real, abs=0.05)
        # Kütle korunumu: empty + fuel (3000 lb) = toplam; balast yakıttan düşülür.
        assert mass_real * 2.20462 == pytest.approx(weight, rel=1e-4)
        if delta == 0.0:
            assert mass_info["cg_trim_ballast_lbs"] == pytest.approx(0.0)
            assert mass_info["cg_trim_x_in"] is None
            assert mass_info["fuel_tank_lbs"] == pytest.approx(mass_info["fuel_lbs"])
            assert pointmass_weight == pytest.approx(0.0)
            assert tank_sum == pytest.approx(mass_info["fuel_lbs"], abs=0.5)
        else:
            assert mass_info["cg_trim_ballast_lbs"] == pytest.approx(800.0)
            assert mass_info["cg_trim_x_in"] is not None
            assert mass_info["fuel_tank_lbs"] == pytest.approx(mass_info["fuel_lbs"] - 800.0)
            assert pointmass_weight == pytest.approx(800.0, abs=0.02)
            assert pointmass_x == pytest.approx(mass_info["cg_trim_x_in"], abs=0.01)
            assert tank_sum == pytest.approx(mass_info["fuel_tank_lbs"], abs=0.5)
    # Ağırlık üç CG değerinde de aynı (±0.02 lb tolerans).
    weight0 = rows[0.0]["weight"]
    assert rows[-0.05]["weight"] == pytest.approx(weight0, abs=0.02)
    assert rows[0.05]["weight"] == pytest.approx(weight0, abs=0.02)
    # CG hedefi: pozitif = CG İLERİ (yapısal X daha negatif); sapma ≤ 0.05 in.
    cg0 = rows[0.0]["cg_x"]
    for delta in (-0.05, 0.05):
        target = cg0 - delta / flight_mod.M_PER_INCH
        assert abs(rows[delta]["cg_x"] - target) <= flight_mod.CG_TRIM_CG_TOL_IN
    assert rows[0.05]["cg_x"] < cg0 < rows[-0.05]["cg_x"]


@pytest.mark.sim
def test_sim_cg_flight_integration_m1500_metrics_and_mass_fields() -> None:
    """Gerçek uçuş: m1500-000000 (cg −0.05) ile m1500-000005 (cg 0.0) farklı; mass alanları dolu."""
    pytest.importorskip("jsbsim")
    from scenarios.mission import gen_mission_scenarios

    scenarios = gen_mission_scenarios(20, seed=1500)
    by_id = {item["scenario_id"]: item for item in scenarios}
    aircraft_def = default_aircraft_definition().to_dict()
    autopilot_def = copy.deepcopy(dict(flight_mod.DEFAULT_AUTOPILOT_DEF))
    results: dict[str, dict[str, Any]] = {}
    for scenario_id in ("m1500-000000", "m1500-000005"):
        scenario = copy.deepcopy(by_id[scenario_id])
        results[scenario_id] = flight_mod.run_flight(
            scenario,
            copy.deepcopy(autopilot_def),
            use_twin_commands=True,
            aircraft_def=copy.deepcopy(aircraft_def),
        )
    first = results["m1500-000000"]
    zero = results["m1500-000005"]
    assert first["outcome"] in ("full_success", "partial_success", "failure")
    assert zero["outcome"] in ("full_success", "partial_success", "failure")
    mass_first = first["aircraft_variant"]["mass"]
    mass_zero = zero["aircraft_variant"]["mass"]
    assert mass_first["cg_offset_m"] == pytest.approx(-0.05)
    assert mass_first["cg_trim_ballast_lbs"] == pytest.approx(800.0)
    assert mass_first["cg_trim_x_in"] is not None
    assert mass_first["fuel_tank_lbs"] == pytest.approx(mass_first["fuel_lbs"] - 800.0)
    assert mass_zero["cg_offset_m"] == pytest.approx(0.0)
    assert mass_zero["cg_trim_ballast_lbs"] == pytest.approx(0.0)
    assert mass_zero["cg_trim_x_in"] is None
    assert mass_zero["fuel_tank_lbs"] == pytest.approx(mass_zero["fuel_lbs"])
    # Toplam kütle senaryo mass_kg ile uyumlu (mass_actual_kg varyantın gerçek toplamı).
    for scenario_id, mass in (("m1500-000000", mass_first), ("m1500-000005", mass_zero)):
        target = float(by_id[scenario_id]["mass_kg"])
        assert mass["target_mass_kg"] == pytest.approx(target, abs=0.1)
        assert abs(mass["mass_actual_kg"] - target) <= max(1.0, 0.01 * target)
        assert mass["empty_mass_lbs"] + mass["fuel_lbs"] == pytest.approx(
            mass["mass_actual_kg"] / 0.45359237, abs=0.05
        )
    # En az bir uçuş metriği farklı (iki senaryo farklı CG/kütle/rüzgâr taşır).
    metric_names = (
        "max_g_land", "fuel_used_kg", "fuel_per_nm_kg", "speed_track_rms_kt",
        "landing_distance_m", "td_speed_error_kt",
    )
    diffs = []
    for name in metric_names:
        a, b = first.get(name), zero.get(name)
        if a is None or b is None:
            if a is not b:
                diffs.append(name)
        elif abs(float(a) - float(b)) > 1e-3:
            diffs.append(name)
    assert diffs, {
        name: (first.get(name), zero.get(name)) for name in metric_names
    }
    # Fiziksel CG etkisi: m1500-000000'in balastı yakıt tankından düşülmüş, uçuş sonu
    # yakıt tüketimi/iniş G'si sıfır CG'li klonla aynı olmamalı (en az bir metrik).
    assert first["aircraft_id"] == zero["aircraft_id"] == "jet_f16class_g000"
