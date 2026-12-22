"""B5 — morfoloji genlerinin tanıma, aero scaling'e ve mesh'e geri beslenmesi testleri.

Kapsam:

* ``AircraftDefinition.morph_genes``: opsiyonel alan, geriye uyumlu ``to_dict``
  (``None`` iken çıktı örnek JSON'la birebir), ``from_dict`` roundtrip, kanonik
  5-gen sözlüğü, ``MorphGenes`` sınır doğrulaması (geçersiz → ``ValueError``),
  ``dataclasses.replace``, ``jsonschema.Draft202012Validator`` şema geçişi.
* ``morphology.morph_step``: deterministiklik (aynı girdi → aynı tanım + aynı
  rapor, ``wall_s`` hariç), anlamlı ve sınır içi gen değişimi, rapor alanları,
  mevcut genlerden devam, bütçe/argüman doğrulaması, sınırda sıfır adım yasağı.
* ``xml_export.export_f16_variant(aero_scaling=True)``: ``morph_genes=None``
  kimlik (XML bayt-eşit) ve morph'lu varyantta gerçek NeuralFoil+VLM deltaları
  (CLα/CD0/α0/k), manifest ``morph_genes`` bloğu, LIFT/CDDh tablo farkı,
  ``verify_variant`` ve determinizm.
* ``mesh_export.export_aircraft_mesh``: morph yok → eski sha256; morph'lu
  geometride taper kord + uç burulma z dönüşü, meta alanları, determinizm.
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from airframe.definition import AircraftDefinition
from airframe.mesh_export import export_aircraft_mesh

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA: dict[str, Any] = json.loads(
    (REPO_ROOT / "contracts" / "schemas" / "aircraft_def.schema.json").read_text(encoding="utf-8")
)
EXAMPLE: dict[str, Any] = json.loads(
    (REPO_ROOT / "contracts" / "examples" / "aircraft_def.example.json").read_text(encoding="utf-8")
)

#: Morph'suz ``AircraftDefinition.example()`` mesh imzası (B5 öncesi pin).
GEN0_MESH_SHA256: str = (
    "6c853214a2219fd1958a02617f328843af6111c1a1ecada62e6e84f1253c12f2"
)

MORPH_EXPORT: dict[str, float] = {
    "camber": 0.02,
    "camber_pos": 0.4,
    "thickness": 0.12,
    "taper": 0.7,
    "tip_twist_deg": -2.0,
}


def _schema_errors(payload: dict[str, Any]) -> list[Any]:
    """Draft 2020-12 şema doğrulama hataları (boş = geçerli)."""
    validator = Draft202012Validator(SCHEMA)
    return sorted(validator.iter_errors(payload), key=lambda err: list(err.path))


def _strip_wall(report: dict[str, Any]) -> dict[str, Any]:
    """Zaman ölçümü ``wall_s`` hariç rapor kopyası (determinizm karşılaştırması)."""
    clone = copy.deepcopy(report)
    clone.pop("wall_s", None)
    return clone


def _assert_genes_approx(actual: dict[str, float], expected: dict[str, float]) -> None:
    """Gen sözlüklerini anahtar bazında yaklaşık karşılaştırır."""
    assert set(actual) == set(expected)
    for key, value in expected.items():
        assert actual[key] == pytest.approx(value), key


# ------------------------------------------------------------- morph_genes alanı


def test_morph_genes_default_keeps_example_and_schema() -> None:
    """Varsayılan tanımda ``morph_genes`` yoktur; to_dict örnekle birebir, şema geçer."""
    definition = AircraftDefinition.example()

    assert definition.morph_genes is None
    payload = definition.to_dict()
    assert payload == EXAMPLE
    assert "morph_genes" not in payload
    assert json.dumps(payload, ensure_ascii=False) == json.dumps(EXAMPLE, ensure_ascii=False)
    assert _schema_errors(payload) == []

    parsed = AircraftDefinition.from_dict(EXAMPLE)
    # Örnek JSON sözleşme alanlarını taşır; base_model A2 içi alandır (to_dict dışı).
    assert parsed.base_model == ""
    assert parsed.morph_genes is None
    assert parsed.to_dict() == EXAMPLE
    assert parsed.to_dict() == payload


def test_morph_genes_roundtrip_schema_and_replace() -> None:
    """Kısmi gen sözlüğü kanonik 5-gen'e tamamlanır; şema geçer; replace çalışır."""
    base = AircraftDefinition.example()
    partial = {"camber": 0.02, "taper": 0.9, "tip_twist_deg": -1.2}
    definition = replace(base, morph_genes=dict(partial))

    expected = {
        "camber": 0.02,
        "camber_pos": 0.4,
        "thickness": 0.12,
        "taper": 0.9,
        "tip_twist_deg": -1.2,
    }
    assert definition.morph_genes == expected
    payload = definition.to_dict()
    assert payload["morph_genes"] == expected
    assert _schema_errors(payload) == []
    # Geriye uyumlu alanlar değişmez.
    assert payload["geometry"] == EXAMPLE["geometry"]
    assert payload["mass"] == EXAMPLE["mass"]
    assert payload["engine"] == EXAMPLE["engine"]
    # from_dict roundtrip + sözlük girdisi kopyalanır (dış mutasyon etkilemez).
    raw = copy.deepcopy(payload)
    parsed = AircraftDefinition.from_dict(raw)
    assert parsed.morph_genes == expected
    raw["morph_genes"]["camber"] = 0.08
    assert parsed.morph_genes["camber"] == 0.02
    roundtrip = AircraftDefinition.from_dict(definition.to_dict())
    assert roundtrip.to_dict() == definition.to_dict()
    assert roundtrip.morph_genes == expected
    # replace mevcut genleri taşır, başka genle değiştirir.
    replaced = replace(definition, generation=1)
    assert replaced.morph_genes == expected and replaced.generation == 1
    changed = replace(definition, morph_genes={"thickness": 0.11})
    assert changed.morph_genes == {
        "camber": 0.0,
        "camber_pos": 0.4,
        "thickness": 0.11,
        "taper": 1.0,
        "tip_twist_deg": 0.0,
    }
    assert AircraftDefinition.from_dict(changed.to_dict()).to_dict() == changed.to_dict()


@pytest.mark.parametrize(
    "morph_genes",
    [
        "bozuk",
        [0.02],
        {"bilinmeyen": 1.0},
        {"camber": 0.10},
        {"camber": -0.01},
        {"camber_pos": 0.10},
        {"camber_pos": 0.70},
        {"thickness": 0.01},
        {"thickness": 0.30},
        {"taper": 0.0},
        {"taper": 0.10},
        {"taper": 1.50},
        {"tip_twist_deg": -20.0},
        {"tip_twist_deg": 10.0},
        {"camber": float("nan")},
        {"camber": float("inf")},
        {"camber": "0.02"},
        {"camber": True},
    ],
)
def test_morph_genes_invalid_raises_value_error(morph_genes: Any) -> None:
    """MorphGenes kuralları dışı / tip dışı morph_genes → ValueError (tanım kurulmaz)."""
    with pytest.raises(ValueError, match="morph_genes"):
        AircraftDefinition(
            aircraft_id="x", generation=0,
            geometry=AircraftDefinition.example().geometry,
            mass=AircraftDefinition.example().mass,
            engine=AircraftDefinition.example().engine,
            morph_genes=morph_genes,
        )
    with pytest.raises(ValueError, match="morph_genes"):
        AircraftDefinition.from_dict({**EXAMPLE, "morph_genes": morph_genes})


# ------------------------------------------------------------------- morph_step


def test_morph_step_rejects_invalid_budget_and_input() -> None:
    """Budget pozitif tam sayı değilse ValueError; tanım benzeri olmayan girdi TypeError."""
    from airframe.morphology import morph_step

    base = AircraftDefinition.example()
    for bad in (0, -2, 1.5, True, None):
        with pytest.raises(ValueError, match="budget"):
            morph_step(base, budget=bad)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="AircraftDefinition"):
        morph_step(object())  # type: ignore[arg-type]


def test_morph_step_deterministic_meaningful_and_bounded() -> None:
    """İlk adım: deterministik, anlamlı küçük değişim, sınır içi, rapor tutarlı."""
    pytest.importorskip("aerosandbox")
    from airframe.morphology import MorphGenes, morph_step

    base = AircraftDefinition.example()
    first_def, first_report = morph_step(base, budget=6)
    second_def, second_report = morph_step(base, budget=6)

    # Determinizm: aynı girdi → birebir aynı tanım + aynı rapor (wall_s hariç).
    assert first_def == second_def
    assert first_def.morph_genes == second_def.morph_genes
    assert _strip_wall(first_report) == _strip_wall(second_report)
    assert first_report["wall_s"] == pytest.approx(second_report["wall_s"], abs=5.0)
    assert isinstance(first_report["wall_s"], float) and first_report["wall_s"] >= 0.0

    # Rapor sözleşmesi: before/after/delta/wall_s/method.
    for key in ("before", "after", "delta", "wall_s", "method"):
        assert key in first_report
    after = first_report["after"]
    before = first_report["before"]
    assert before == {
        "camber": 0.0, "camber_pos": 0.4, "thickness": 0.12,
        "taper": 1.0, "tip_twist_deg": 0.0,
    }
    assert first_def.morph_genes is not None
    _assert_genes_approx(after, first_def.morph_genes)
    for key in before:
        assert first_report["delta"][key] == pytest.approx(after[key] - before[key], abs=1e-6)

    # Anlamlı ve küçük güvenli değişim (örnek bant: kamber ~0.01–0.03, taper ~0.9,
    # burulma ~−1°; kalınlık 0.12 civarı).
    assert 0.005 <= after["camber"] <= 0.03
    assert 0.10 <= after["thickness"] <= 0.13
    assert 0.85 <= after["taper"] <= 0.95
    assert -1.5 <= after["tip_twist_deg"] <= -0.5
    assert first_report["changed_genes"] == [
        key for key in ("camber", "camber_pos", "thickness", "taper", "tip_twist_deg")
        if abs(first_report["delta"][key]) > 1e-9
    ]
    assert len(first_report["changed_genes"]) >= 1
    assert first_report["evaluations"]["total"] <= first_report["budget"] == 6
    assert first_report["evaluations"]["total"] > 0
    assert first_report["airfoil"]["L_over_D_after"] > first_report["airfoil"]["L_over_D_before"]
    assert first_report["planform"]["J_after"] < first_report["planform"]["J_before"]

    # Sınırlar: MorphGenes yeniden doğrulamayı geçer; girdi dokunulmamıştır.
    genes = MorphGenes(**after)
    assert genes.airfoil_name.startswith("NACA")
    assert base.morph_genes is None
    assert first_def.geometry == base.geometry
    assert first_def.mass == base.mass
    assert first_def.engine == base.engine
    assert first_def.aircraft_id == base.aircraft_id
    assert first_def.generation == base.generation


def test_morph_step_continues_from_existing_genes_and_chain() -> None:
    """Mevcut morph_genes'ten başlar, bütçe küçültmesi çalışır, zincir sınırda kalır."""
    pytest.importorskip("aerosandbox")
    from airframe.morphology import MorphGenes, morph_step

    base = AircraftDefinition.example()
    start = replace(
        base,
        morph_genes={"camber": 0.02, "thickness": 0.10, "taper": 0.8, "tip_twist_deg": -2.0},
    )
    stepped, report = morph_step(start, budget=4)
    assert report["before"] == {
        "camber": 0.02, "camber_pos": 0.4, "thickness": 0.10,
        "taper": 0.8, "tip_twist_deg": -2.0,
    }
    assert report["evaluations"]["total"] <= 4
    assert stepped != start and stepped.morph_genes != start.morph_genes
    assert stepped.morph_genes is not None
    MorphGenes(**stepped.morph_genes)

    chained, chain_report = morph_step(stepped, budget=6)
    assert chained != stepped
    assert chained.morph_genes is not None
    assert chain_report["before"] == report["after"]
    MorphGenes(**chained.morph_genes)
    # İkinci çağrı da deterministik.
    again, again_report = morph_step(start, budget=4)
    assert again == stepped and _strip_wall(again_report) == _strip_wall(report)


def test_morph_step_never_zero_step_at_hard_bounds() -> None:
    """Tüm adaylar sınırda olsa bile yedek nudge ile en az bir gen değişir."""
    pytest.importorskip("aerosandbox")
    from airframe.morphology import MorphGenes, morph_step

    base = AircraftDefinition.example()
    at_bounds = replace(
        base,
        morph_genes={
            "camber": 0.09,
            "camber_pos": 0.20,
            "thickness": 0.05,
            "taper": 0.25,
            "tip_twist_deg": -10.0,
        },
    )
    stepped, report = morph_step(at_bounds, budget=2)
    assert stepped.morph_genes != at_bounds.morph_genes
    assert report["changed_genes"], "sıfır adım atılmamalı"
    assert stepped.morph_genes is not None
    MorphGenes(**stepped.morph_genes)  # sınırlar içinde (aksini MorphGenes reddeder)


# --------------------------------------------------- JSBSim aero scaling (morph)


def test_export_f16_variant_morph_none_identity_byte_same(tmp_path: Path) -> None:
    """morph_genes yok → aero_scaling kimlik kısa devresi; XML bayt-eşit, manifest ek alansız."""
    pytest.importorskip("aerosandbox")
    pytest.importorskip("jsbsim")
    from airframe.xml_export import export_f16_variant, verify_variant

    base = AircraftDefinition.example()
    plain = export_f16_variant(
        base, tmp_path / "plain", reset_name="gen_variant", aero_scaling=False
    )
    identity = export_f16_variant(
        base, tmp_path / "identity", reset_name="gen_variant", aero_scaling=True
    )
    assert identity["aero_scaling"]["identity"] is True
    assert "morph_genes" not in identity["aero_scaling"]
    assert "morph_genes" not in identity
    assert identity["sha256"]["gen_variant.xml"] == plain["sha256"]["gen_variant.xml"]
    assert verify_variant(identity) is True

    # Taban genler açıkça verilse de deltalar 0'a çöker (kimlik); XML aynı kalır,
    # manifest yalnız morph bloğunu ekler.
    base_genes = replace(
        base,
        morph_genes={
            "camber": 0.0, "camber_pos": 0.4, "thickness": 0.12,
            "taper": 1.0, "tip_twist_deg": 0.0,
        },
    )
    explicit = export_f16_variant(
        base_genes, tmp_path / "explicit", reset_name="gen_variant", aero_scaling=True
    )
    assert explicit["aero_scaling"]["identity"] is True
    assert explicit["morph_genes"]["genes"]["taper"] == pytest.approx(1.0)
    assert explicit["sha256"]["gen_variant.xml"] == plain["sha256"]["gen_variant.xml"]
    assert verify_variant(explicit) is True


def test_export_f16_variant_morph_changes_aero_tables_and_manifest(tmp_path: Path) -> None:
    """Morph genleri aero scaling deltalarını ve tabloları gerçekten değiştirir."""
    pytest.importorskip("aerosandbox")
    pytest.importorskip("jsbsim")
    from airframe.xml_export import (
        _find_function_table,
        _parse_preserving,
        _parse_table_data,
        export_f16_variant,
        verify_variant,
    )

    base = AircraftDefinition.example()
    morph_def = replace(base, morph_genes=dict(MORPH_EXPORT))
    plain = export_f16_variant(
        base, tmp_path / "plain", reset_name="gen_variant", aero_scaling=False
    )
    report = export_f16_variant(
        morph_def, tmp_path / "morph", reset_name="gen_variant", aero_scaling=True
    )
    repeat = export_f16_variant(
        morph_def, tmp_path / "repeat", reset_name="gen_variant", aero_scaling=True
    )
    assert verify_variant(report) is True
    assert report["sha256"]["gen_variant.xml"] == repeat["sha256"]["gen_variant.xml"]
    assert report["sha256"]["gen_variant.xml"] != plain["sha256"]["gen_variant.xml"]

    aero = report["aero_scaling"]
    assert aero.get("identity") is not True
    morph = aero["morph_genes"]
    assert report["morph_genes"] == morph  # üst düzey kopya
    _assert_genes_approx(morph["genes"], MORPH_EXPORT)
    assert morph["before"]["genes"]["taper"] == pytest.approx(1.0)
    _assert_genes_approx(morph["after"]["genes"], MORPH_EXPORT)
    for key in ("before", "after", "delta"):
        assert key in morph
    assert aero["scale_factors"]["alpha_axis_shift_rad"] == pytest.approx(
        morph["delta"]["alpha_axis_shift_rad"]
    )

    factors = aero["scale_factors"]
    delta = morph["delta"]
    # taper 0.7 (+%4 CLα), kalınlık/kamber (CD0 +0.00033), washout (Δα0 +0.87°),
    # kamber CL0 kayması baskın → toplam α ekseni kayması negatif.
    assert factors["cl_alpha_ratio"] == pytest.approx(1.0468, abs=0.01)
    assert delta["cl_alpha_ratio_vlm"] == pytest.approx(1.0468, abs=0.01)
    assert factors["cd0_offset"] == pytest.approx(0.000334, abs=5e-5)
    assert delta["cd0_neuralfoil"] == pytest.approx(0.000334, abs=5e-5)
    assert delta["cl0_neuralfoil"] == pytest.approx(0.2484, abs=0.01)
    assert delta["cl_max_neuralfoil"] > 0.1
    assert factors["k_correction"] == pytest.approx(-0.001686, abs=2e-4)
    assert delta["alpha0_shift_deg_vlm"] == pytest.approx(0.865, abs=0.05)
    assert delta["camber_alpha0_shift_deg"] < -3.0
    assert factors["alpha_axis_shift_rad"] < -0.03
    assert factors["alpha_axis_multiplier"] == pytest.approx(1.0 / factors["cl_alpha_ratio"])

    # XML tablo kanıtı: LIFT α düğümleri ×mult + Δα0; değerler korunur.
    root_plain = _parse_preserving(tmp_path / "plain" / "gen_variant.xml").getroot()
    root_morph = _parse_preserving(tmp_path / "morph" / "gen_variant.xml").getroot()
    cl_name = "aero/coefficient/CLDh"
    cl_plain_cols, cl_plain_rows = _parse_table_data(
        _find_function_table(root_plain, cl_name), cl_name
    )
    cl_morph_cols, cl_morph_rows = _parse_table_data(
        _find_function_table(root_morph, cl_name), cl_name
    )
    mult = factors["alpha_axis_multiplier"]
    shift = factors["alpha_axis_shift_rad"]
    assert cl_morph_cols == cl_plain_cols
    assert len(cl_morph_rows) == len(cl_plain_rows)
    for (old_alpha, old_vals), (new_alpha, new_vals) in zip(cl_plain_rows, cl_morph_rows):
        assert new_alpha == pytest.approx(old_alpha * mult + shift, abs=6e-5)
        assert new_vals == pytest.approx(old_vals, abs=1e-6)  # CL değerleri korunur

    cd_name = "aero/coefficient/CDDh"
    cd_plain_cols, cd_plain_rows = _parse_table_data(
        _find_function_table(root_plain, cd_name), cd_name
    )
    cd_morph_cols, cd_morph_rows = _parse_table_data(
        _find_function_table(root_morph, cd_name), cd_name
    )
    assert cd_morph_cols == cd_plain_cols
    # CD örnek hücresi: eski + ΔCD0 + Δk·CL_stock² (6 ondalık biçim toleransı).
    mid = len(cd_plain_rows) // 2
    for col in range(len(cd_plain_cols)):
        old_cd = cd_plain_rows[mid][1][col]
        cl_stock = cl_plain_rows[mid][1][col]
        expected = old_cd + factors["cd0_offset"] + factors["k_correction"] * cl_stock**2
        assert cd_morph_rows[mid][1][col] == pytest.approx(expected, abs=2e-6)
        assert cd_morph_rows[mid][0] == pytest.approx(
            cd_plain_rows[mid][0] * mult + shift, abs=6e-5
        )


# -------------------------------------------------------------------------- mesh


def test_mesh_without_morph_keeps_old_sha_and_meta() -> None:
    """morph_genes yok → mesh bayt-bayt eski çıktı (eski sha256 pini korunur)."""
    mesh = export_aircraft_mesh(AircraftDefinition.example())
    payload = mesh.payload
    assert payload["sha256"] == GEN0_MESH_SHA256
    assert len(payload["points"]) == 28 and len(payload["edges"]) == 38
    assert "morph_genes" not in payload["meta"]
    assert payload["meta"]["taper_ratio"] == 1.0
    assert payload["meta"]["twist_tip_deg"] == 0.0
    assert payload["wing"]["taper_ratio"] == 1.0
    assert payload["wing"]["twist_tip_deg"] == 0.0
    assert payload["wing"]["airfoil"] == "naca0012"
    # Varyant XML yolu morph'suz çeyiz üretmez (definition benzeri anahtar yok).
    assert "morph_genes_applied" not in payload["provenance"]


def test_mesh_with_morph_reflects_taper_twist_and_differs() -> None:
    """morph'lu geometri: uç kord = kök×taper, uç TE burulma kadar z'de döner, sha değişir."""
    base = AircraftDefinition.example()
    morph_def = replace(base, morph_genes=dict(MORPH_EXPORT))
    plain = export_aircraft_mesh(base).payload
    mesh = export_aircraft_mesh(morph_def, generation=1).payload
    repeat = export_aircraft_mesh(morph_def, generation=1).payload

    assert mesh["sha256"] != plain["sha256"]
    assert mesh["points"] != plain["points"]
    assert mesh == repeat  # determinizm
    assert mesh["sha256"] == repeat["sha256"]

    meta = mesh["meta"]
    assert meta["taper_ratio"] == pytest.approx(0.7)
    assert meta["twist_tip_deg"] == pytest.approx(-2.0)
    _assert_genes_approx(meta["morph_genes"], MORPH_EXPORT)
    assert meta["node_count"] == 28 and meta["segment_count"] == 38
    assert len(mesh["points"]) == 28 and len(mesh["edges"]) == 38

    wing = mesh["wing"]
    assert wing["taper_ratio"] == pytest.approx(0.7)
    assert wing["twist_tip_deg"] == pytest.approx(-2.0)
    assert wing["airfoil"] == "naca2412"
    mean_chord = base.geometry.wing_area_m2 / base.geometry.wingspan_m
    root_chord = 2.0 * mean_chord / (1.0 + 0.7)
    tip_chord = root_chord * 0.7
    stations = wing["stations"]
    theta = math.radians(-2.0)
    assert stations[0]["chord_m"] == pytest.approx(root_chord, rel=1e-5)
    assert stations[-1]["chord_m"] == pytest.approx(tip_chord, rel=1e-5)
    assert stations[-1]["twist_deg"] == pytest.approx(-2.0)
    assert stations[-1]["x_te_m"] == pytest.approx(
        stations[-1]["x_le_m"] - tip_chord * math.cos(theta), abs=1e-5
    )
    assert stations[-1]["z_te_m"] == pytest.approx(-tip_chord * math.sin(theta), abs=1e-5)
    # Alan korunumu: yamuk planform = (cr+ct)/2·b = S.
    assert 0.5 * (stations[0]["chord_m"] + stations[-1]["chord_m"]) * (
        base.geometry.wingspan_m
    ) == pytest.approx(base.geometry.wing_area_m2, rel=1e-4)

    # Sağ kanat çiftleri 7..14 (LE, TE): uç LE 13, uç TE 14.
    # Uç TE: x = x_le − c·cos(twist), z = −c·sin(twist) > 0 (washout, TE yukarı).
    tip_le = mesh["points"][13]
    tip_te = mesh["points"][14]
    assert tip_le[1] == pytest.approx(base.geometry.wingspan_m / 2.0)
    assert tip_le[2] == pytest.approx(0.0)
    assert tip_te[1] == pytest.approx(base.geometry.wingspan_m / 2.0)
    assert tip_te[0] == pytest.approx(
        stations[-1]["x_le_m"] - tip_chord * math.cos(theta), abs=1e-5
    )
    assert tip_te[2] == pytest.approx(-tip_chord * math.sin(theta), abs=1e-5)
    assert tip_te[2] > 0.05

    # Farklı morph genleri → farklı noktalar/sha; morph'lu sözlük girdisi aynı sonuç.
    other = export_aircraft_mesh(
        replace(base, morph_genes={**MORPH_EXPORT, "taper": 0.8}), generation=1
    ).payload
    assert other["points"] != mesh["points"]
    assert other["sha256"] != mesh["sha256"]
    from_dict = export_aircraft_mesh(morph_def.to_dict(), generation=1).payload
    assert from_dict["sha256"] == mesh["sha256"]
    assert from_dict["points"] == mesh["points"]
