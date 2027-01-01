"""W10-PHYS — fizik hızlı kazanımları testleri (xml_export).

Kapsam (docs/w10_full_analysis.md §5 madde 9 + A5/A10):

* **Atalet tensörü:** ``Ixx=Ixx0·(m/m0)·r²``, ``Iyy=Iyy0·(m/m0)``,
  ``Izz=Izz0·(m/m0)``, ``Ixz=Ixz0·(m/m0)·r`` (m0=7900 kg, b0=9.96 m);
  ankrajda (m0, b0) çarpan 1 → XML bayt-eşit (sha256 pini); manifest
  ``inertia`` bloğu, ``patches`` kayıtları, ``verify_variant`` pozitif
  tanımlılık + formül denetimi ve kurcalama yakalama.
* **aero-scaling kapsamı:** 24 α-eksenli tablo (5 LIFT + 19 korunan) +
  CDDh poları = 25 kayıt; α düğümleri ``×mult + shift``; 2B α×β
  tablolarında yalnız α ekseni; ``Δcm0`` CmDh değerlerine sabit ofset;
  ``ΔCLmax`` yalnız manifestte; korunan 16 fonksiyon değişmez; kimlikte
  (morph_genes=None) XML bayt-eşit; determinizm.
* **control_surface_scale + tail_volume_ratio:** δa/δr tabloları ×cs,
  δe (CLDh/CmDh) yalnız δe farkı ×cs·tail, kuyruk tabloları (Cmq/Cnb/
  Cndr/Cldr + CYdr) ×tail, metrics htailarea/vtailarea ×tail; FCS
  ``range`` dokunulmaz (çift sayım yok); varsayılanlarda no-op; ratio=0
  (tailless) sıfıra kırpar; bant dışı cs ``ValueError``.
* **Motor ``count`` + per-engine itki:** ``total_thrust_scale(count,
  max_thrust_n)``; ``example()`` 2×76000 N=152 kN bant içi → motor yaması
  uygulanır (milthrust/maxthrust ×0.589); ``<engine>/<thruster>`` 2 kez
  klonlanır (y=±0.06·span); ``verify_variant`` motor başına kanıt;
  ``export_engine_patch``/``_engine_patch_values`` geriye uyumlu ``count``
  parametresi.
"""

from __future__ import annotations

import copy
import json
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from airframe import xml_export
from airframe.conversion import F16_GEN0_SOURCE
from airframe.definition import AircraftDefinition, Engine
from airframe.xml_export import (
    CONTROL_SURFACE_SCALE_BAND,
    ENGINE_THRUST_SCALE_BAND,
    export_engine_patch,
    export_f16_variant,
    locate_f16_xml,
    locate_stock_engine_xml,
    total_thrust_scale,
    verify_variant,
)

MORPH_EXPORT: dict[str, float] = {
    "camber": 0.02,
    "camber_pos": 0.4,
    "thickness": 0.12,
    "taper": 0.7,
    "tip_twist_deg": -2.0,
}

#: Ankraj (F16_GEN0_SOURCE: m0=7900 kg, b0=9.96 m, cs=1, tail=0.72, count=1)
#: düz dışa aktarım XML imzası — W12.2: her varyantta sıfır-kütleli ``cg_trim``
#: pointmass'i ilk sırada (JSBSim indeksi 0; A1 senaryo cg_offset_m için);
#: diğer katmanlar ankrajda no-op olduğundan bayt-eşitlik pini korunur.
ANCHOR_XML_SHA256: str = (
    "60444ed884fa7eb77fc455ee5a0407cbdb395454f142410f0768ed21fb48fff8"
)

LIFT_ALPHA_FUNCTIONS: tuple[str, ...] = (
    "aero/coefficient/CLDh",
    "aero/coefficient/CLDlef",
    "aero/coefficient/CLDsb",
    "aero/coefficient/CLq",
    "aero/coefficient/CLq_Dsb",
)

EXTENDED_ALPHA_FUNCTIONS: tuple[str, ...] = (
    "aero/coefficient/CmDh",
    "aero/coefficient/CmDsb",
    "aero/coefficient/Cmq",
    "aero/coefficient/Clp",
    "aero/coefficient/Clr",
    "aero/coefficient/Clb",
    "aero/coefficient/Clda",
    "aero/coefficient/Cldr",
    "aero/coefficient/Cnb",
    "aero/coefficient/Cnp",
    "aero/coefficient/Cnr",
    "aero/coefficient/Cnda",
    "aero/coefficient/Cndr",
    "aero/coefficient/CYp",
    "aero/coefficient/CYr",
    "aero/coefficient/CDDlef",
    "aero/coefficient/CDDsb",
    "aero/coefficient/CDq",
    "aero/coefficient/CDq_Dlef",
)

KEPT_FUNCTIONS: tuple[str, ...] = (
    "aero/coefficient/CDmach",
    "aero/coefficient/CYb_M",
    "aero/coefficient/Clb_M",
    "aero/coefficient/Clda_M",
    "aero/coefficient/Cldr_M",
    "aero/coefficient/Cma_M",
    "aero/coefficient/Cnb_M",
    "aero/coefficient/Cnda_M",
    "aero/coefficient/Cndr_M",
    "aero/function/kCLge",
    "aero/coefficient/CDDflaps",
    "aero/coefficient/CDgear",
    "aero/coefficient/CLDflaps",
    "aero/coefficient/CYb",
    "aero/coefficient/CYDa",
    "aero/coefficient/CYdr",
)

CONTROL_MODIFIED_FUNCTIONS: list[str] = [
    "aero/coefficient/CLDh",
    "aero/coefficient/CmDh",
    "aero/coefficient/Clda",
    "aero/coefficient/Clda_M",
    "aero/coefficient/Cnda",
    "aero/coefficient/Cnda_M",
    "aero/coefficient/Cldr",
    "aero/coefficient/Cldr_M",
    "aero/coefficient/Cndr",
    "aero/coefficient/Cndr_M",
    "aero/coefficient/CYdr",
]

TAIL_MODIFIED_FUNCTIONS: list[str] = [
    "aero/coefficient/CLDh",
    "aero/coefficient/CmDh",
    "aero/coefficient/Cldr",
    "aero/coefficient/Cldr_M",
    "aero/coefficient/Cndr",
    "aero/coefficient/Cndr_M",
    "aero/coefficient/Cmq",
    "aero/coefficient/Cnb",
    "aero/coefficient/CYdr",
]

#: Stok f16.xml atalet değerleri (SLUG*FT2) — kaynak XML'den okunur.
STOCK_INERTIA: dict[str, float] = {
    "ixx": 9496.0,
    "iyy": 55814.0,
    "izz": 63100.0,
    "ixz": -982.0,
}


# --------------------------------------------------------------- yardımcılar


def _anchor_definition() -> AircraftDefinition:
    """``F16_GEN0_SOURCE`` ankraj tanımı (kimlik: tüm çarpanlar 1)."""
    return AircraftDefinition.from_dict(dict(F16_GEN0_SOURCE))


def _aircraft_root(report: dict[str, Any]) -> ET.Element:
    """Üretilen aircraft XML'ini yorumları koruyarak ayrıştırır."""
    return xml_export._parse_preserving(Path(report["paths"]["aircraft"])).getroot()


def _table_data(root: ET.Element, name: str) -> tuple[Any, list[Any]]:
    """Fonksiyonun tablosunu (kolonlar, satırlar) olarak okur."""
    table = xml_export._find_function_table(root, name)
    return xml_export._parse_table_data(table, name)


def _constant_value(root: ET.Element, name: str) -> float:
    """Sabit değerli fonksiyonun ``<product>/<value>`` metnini sayıya çevirir."""
    function = xml_export._find_function(root, name)
    node = xml_export._require_node(function, "product/value", name)
    return xml_export._number(node, f"{name}/value")


def _assert_table_values_approx(
    actual: tuple[float, ...] | None,
    expected: tuple[float, ...] | None,
    where: str,
    *,
    abs_tol: float = 2e-6,
) -> None:
    """İki tablo satır kümesinin değerlerini hücre hücre karşılaştırır."""
    assert actual == expected or actual == pytest.approx(expected, abs=abs_tol), where


# --------------------------------------------------- total_thrust_scale / bant


def test_total_thrust_scale_count_semantics_and_band() -> None:
    """Toplam itki = count × max_thrust_n; bant toplam oran üzerinden."""
    assert total_thrust_scale(1, 129000.0) == pytest.approx(1.0)
    assert total_thrust_scale(2, 76000.0) == pytest.approx(152000.0 / 129000.0)
    assert total_thrust_scale(2, 64500.0) == pytest.approx(1.0)
    low, high = ENGINE_THRUST_SCALE_BAND
    # W12.1: bant 0.30–1.60 (toplam 38 700–206 400 N) — 1×76000 N (0.589) artık
    # bant İÇİ (motor yaması uygulanır); dışarıda kalan örnek 1×20000 N (0.155).
    assert (low, high) == (0.30, 1.60)
    in_band = total_thrust_scale(2, 76000.0)
    assert low <= in_band <= high  # example() bant İÇİ
    assert low <= total_thrust_scale(1, 76000.0) <= high  # tek motor 76k bant İÇİ
    assert total_thrust_scale(1, 76000.0) == pytest.approx(76000.0 / 129000.0)
    assert total_thrust_scale(1, 20000.0) == pytest.approx(20000.0 / 129000.0)
    assert not (low <= total_thrust_scale(1, 20000.0) <= high)  # 1×20k bant dışı
    assert not (low <= total_thrust_scale(1, 12000.0) <= high)  # flying_wing preseti dışı
    assert low <= total_thrust_scale(1, 60000.0) <= high  # 0.465
    assert low <= total_thrust_scale(1, 48000.0) <= high  # 0.372
    assert low <= total_thrust_scale(1, 129000.0) <= high  # 1.0
    assert not (low <= total_thrust_scale(1, 38700.0 * 0.99) <= high)  # alt sınır altı

    for bad_count in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="engine.count"):
            total_thrust_scale(bad_count, 76000.0)  # type: ignore[arg-type]
    for bad_thrust in (0.0, -5.0, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="max_thrust_n"):
            total_thrust_scale(1, bad_thrust)


def test_engine_patch_values_backward_compatible_and_count_override() -> None:
    """``_engine_patch_values`` 1-arg eski 3'lü dönüş; ``count`` override'ı."""
    example = AircraftDefinition.example()  # 2 × 76000 N → 1.1783 (bant içi)
    scale, tau, sfc = xml_export._engine_patch_values(example)
    assert scale == pytest.approx(152000.0 / 129000.0)
    assert tau is None and sfc == 1.0
    scale_count2, _, _ = xml_export._engine_patch_values(example, count=2)
    assert scale_count2 == pytest.approx(scale)

    anchor = _anchor_definition()
    assert xml_export._engine_patch_values(anchor) == (pytest.approx(1.0), None, 1.0)
    with pytest.raises(ValueError, match="thrust_scale bant dışı"):
        xml_export._engine_patch_values(anchor, count=2)  # 2 × 129k = 258k → 2.0


# --------------------------------------------------------------- atalet tensörü


def test_inertia_anchor_noop_keeps_xml_byte_same(tmp_path: Path) -> None:
    """Ankrajda (m0=7900 kg, b0=9.96 m) atalet çarpanları 1 → XML bayt-eşit."""
    pytest.importorskip("jsbsim")
    anchor = _anchor_definition()
    plain = export_f16_variant(anchor, tmp_path / "plain", reset_name="gen_variant")
    with_engine = export_f16_variant(
        anchor, tmp_path / "engine", reset_name="gen_variant", engine_patch=True
    )
    assert plain["sha256"]["gen_variant.xml"] == ANCHOR_XML_SHA256
    assert with_engine["sha256"]["gen_variant.xml"] == ANCHOR_XML_SHA256
    assert plain["patched_count"] == 4
    assert [entry["field"] for entry in plain["patches"]] == [
        "metrics/wingarea",
        "metrics/wingspan",
        "metrics/chord",
        "mass_balance/emptywt",
    ]
    inertia = plain["inertia"]
    assert inertia["identity"] is True
    assert inertia["anchor"] == {"m0_kg": 7900.0, "b0_m": 9.96}
    assert inertia["before"] == STOCK_INERTIA
    assert inertia["after"] == STOCK_INERTIA
    assert inertia["scale"] == pytest.approx(
        {"mass": 1.0, "span": 1.0, "ixx": 1.0, "iyy": 1.0, "izz": 1.0, "ixz": 1.0}
    )
    assert verify_variant(plain) is True and verify_variant(with_engine) is True
    assert with_engine["propulsion"]["identity"] is True
    assert with_engine["engine_patch"]["identity"] is True


def test_inertia_formula_on_example_and_span_scaling(tmp_path: Path) -> None:
    """Örnek tanımda beklenen Ixx/Iyy/Izz/Ixz; açıklık r=1.2'de r²/r ölçeği."""
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()  # m=6400 kg, b=9.96 m
    report = export_f16_variant(
        example, tmp_path / "example", reset_name="gen_variant", aero_scaling=False
    )
    inertia = report["inertia"]
    mass_scale = 6400.0 / 7900.0
    assert inertia["m_kg"] == pytest.approx(6400.0)
    assert inertia["b_m"] == pytest.approx(9.96)
    assert inertia["scale"]["mass"] == pytest.approx(mass_scale)
    assert inertia["scale"]["span"] == pytest.approx(1.0)
    expected = {
        "ixx": 9496.0 * mass_scale,
        "iyy": 55814.0 * mass_scale,
        "izz": 63100.0 * mass_scale,
        "ixz": -982.0 * mass_scale,
    }
    # Formülün sayısal pini (m/m0 = 0.81012658…).
    assert expected["ixx"] == pytest.approx(7692.9620, abs=1e-3)
    assert expected["iyy"] == pytest.approx(45216.4051, abs=1e-3)
    assert expected["izz"] == pytest.approx(51118.9873, abs=1e-3)
    assert expected["ixz"] == pytest.approx(-795.5443, abs=1e-3)
    for field, value in expected.items():
        assert inertia["scale"][field] == pytest.approx(mass_scale)
        assert inertia["after"][field] == pytest.approx(value, abs=5e-4)
        assert inertia["identity"] is False
    assert inertia["before"] == STOCK_INERTIA
    # patches: dört atalet alanı da sayısal değişimle kaydedildi.
    patch_fields = [entry["field"] for entry in report["patches"]]
    for field in ("ixx", "iyy", "izz", "ixz"):
        assert f"mass_balance/{field}" in patch_fields
    # XML gerçekten yazılan değerleri taşır.
    root = _aircraft_root(report)
    mass_balance = root.find("mass_balance")
    assert mass_balance is not None
    for field, value in expected.items():
        node = mass_balance.find(field)
        assert node is not None and node.get("unit") == "SLUG*FT2"
        assert float((node.text or "").strip()) == pytest.approx(value, abs=5e-4)
    assert verify_variant(report) is True
    json.dumps(report)  # manifest JSON'a dökülebilir

    # Açıklık ölçeği r = 11.952/9.96 = 1.2: Ixx ×r², Ixz ×r, Iyy/Izz değişmez.
    wide = replace(
        example, geometry=replace(example.geometry, wingspan_m=9.96 * 1.2)
    )
    wide_report = export_f16_variant(
        wide, tmp_path / "wide", reset_name="gen_variant", aero_scaling=False
    )
    wide_inertia = wide_report["inertia"]
    assert wide_inertia["scale"]["span"] == pytest.approx(1.2)
    assert wide_inertia["scale"]["ixx"] == pytest.approx(mass_scale * 1.44)
    assert wide_inertia["scale"]["iyy"] == pytest.approx(mass_scale)
    assert wide_inertia["scale"]["izz"] == pytest.approx(mass_scale)
    assert wide_inertia["scale"]["ixz"] == pytest.approx(mass_scale * 1.2)
    assert wide_inertia["after"]["ixx"] == pytest.approx(
        9496.0 * mass_scale * 1.44, abs=5e-4
    )
    assert wide_inertia["after"]["iyy"] == pytest.approx(
        55814.0 * mass_scale, abs=5e-4
    )
    assert wide_inertia["after"]["ixz"] == pytest.approx(
        -982.0 * mass_scale * 1.2, abs=5e-4
    )
    assert verify_variant(wide_report) is True


def test_inertia_verify_detects_manifest_tampering(tmp_path: Path) -> None:
    """``verify_variant`` atalet formülü/pozitif tanımlılık tutarsızlığını yakalar."""
    pytest.importorskip("jsbsim")
    report = export_f16_variant(
        AircraftDefinition.example(),
        tmp_path / "example",
        reset_name="gen_variant",
        aero_scaling=False,
    )
    assert verify_variant(report) is True

    bad_scale = copy.deepcopy(report)
    bad_scale["inertia"]["scale"]["ixx"] = 9.0
    with pytest.raises(ValueError, match="inertia doğrulaması"):
        verify_variant(bad_scale)

    bad_after = copy.deepcopy(report)
    bad_after["inertia"]["after"]["iyy"] += 100.0
    with pytest.raises(ValueError, match="inertia doğrulaması"):
        verify_variant(bad_after)


# ----------------------------------------------- aero-scaling kapsamı (Δcm0 dâhil)


@pytest.fixture(scope="module")
def morph_reports(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Morph'lu (VLM+NeuralFoil) ve düz örnek tanım dışa aktarımları (bir kez)."""
    pytest.importorskip("aerosandbox")
    pytest.importorskip("jsbsim")
    base = tmp_path_factory.mktemp("w10_morph")
    example = AircraftDefinition.example()
    morph_def = replace(example, morph_genes=dict(MORPH_EXPORT))
    plain = export_f16_variant(
        example, base / "plain", reset_name="gen_variant", aero_scaling=False
    )
    morph = export_f16_variant(
        morph_def, base / "morph", reset_name="gen_variant", aero_scaling=True
    )
    repeat = export_f16_variant(
        morph_def, base / "repeat", reset_name="gen_variant", aero_scaling=True
    )
    return {
        "base": base,
        "plain": plain,
        "morph": morph,
        "repeat": repeat,
        "morph_def": morph_def,
    }


def test_aero_scaling_covers_25_tables_alpha_axis_and_delta_cm0(
    morph_reports: dict[str, Any],
) -> None:
    """24 α-eksenli tablo + CDDh poları; α dönüşümü, Δcm0 ofseti, ΔCLmax manifest."""
    report = morph_reports["morph"]
    plain = morph_reports["plain"]
    repeat = morph_reports["repeat"]
    assert verify_variant(report) is True
    assert report["sha256"]["gen_variant.xml"] == repeat["sha256"]["gen_variant.xml"]
    assert report["sha256"]["gen_variant.xml"] != plain["sha256"]["gen_variant.xml"]

    aero = report["aero_scaling"]
    assert aero["identity"] is False
    assert aero["tables_applied_count"] == 25
    assert len(aero["tables"]) == 25
    assert aero["kept"] == list(KEPT_FUNCTIONS)
    assert len(aero["kept"]) == 16
    functions = [record["function"] for record in aero["tables"]]
    assert functions == [*LIFT_ALPHA_FUNCTIONS, *EXTENDED_ALPHA_FUNCTIONS, "aero/coefficient/CDDh"]
    for record in aero["tables"]:
        assert record["applied"]["alpha_axis"] is True
        assert record["alpha_axis"] == "row"
        assert record["applied"]["alpha_axis_multiplier"] == pytest.approx(
            aero["scale_factors"]["alpha_axis_multiplier"]
        )

    mult = aero["scale_factors"]["alpha_axis_multiplier"]
    shift = aero["scale_factors"]["alpha_axis_shift_rad"]
    delta_cm0 = aero["scale_factors"]["delta_cm0"]
    assert mult == pytest.approx(1.0 / aero["scale_factors"]["cl_alpha_ratio"])
    assert shift == pytest.approx(-0.05660103, abs=1e-6)
    assert delta_cm0 == pytest.approx(0.00257884, abs=1e-7)
    morph_block = aero["morph_genes"]
    assert report["morph_genes"] == morph_block
    assert morph_block["delta"]["alpha_axis_shift_rad"] == pytest.approx(shift)
    assert morph_block["applied"]["delta_cm0_offset"] == pytest.approx(delta_cm0, abs=1e-8)

    root_plain = _aircraft_root(plain)
    root_morph = _aircraft_root(report)
    by_name = {record["function"]: record for record in aero["tables"]}

    # 19 korunan α-eksenli tablo: α başlıkları ×mult+shift; değerler korunur
    # (CmDh'ye Δcm0 sabit ofseti eklenir).
    for name in EXTENDED_ALPHA_FUNCTIONS:
        record = by_name[name]
        cols_plain, rows_plain = _table_data(root_plain, name)
        cols_morph, rows_morph = _table_data(root_morph, name)
        assert cols_morph == cols_plain, name  # β/δe kolon ekseni değişmez
        assert len(rows_morph) == len(rows_plain), name
        for (old_alpha, old_values), (new_alpha, new_values) in zip(
            rows_plain, rows_morph
        ):
            assert new_alpha == pytest.approx(old_alpha * mult + shift, abs=6e-5), name
            if name == "aero/coefficient/CmDh":
                expected = tuple(value + delta_cm0 for value in old_values)
                _assert_table_values_approx(new_values, expected, name)
            else:
                _assert_table_values_approx(new_values, old_values, name)
            assert record["alpha_axis_shift_rad"] == pytest.approx(shift)
        assert record["values_modified"] is (name == "aero/coefficient/CmDh")

    # CmDh: değerlerin tamamı sabit ofset kadar kaydı; örnek hücre doğru.
    cm_record = by_name["aero/coefficient/CmDh"]
    sample = cm_record["value_sample"]
    assert sample is not None
    assert sample["new"] == pytest.approx(sample["old"] + delta_cm0, abs=1e-6)
    assert cm_record["applied"]["values"] == "cm0_offset"
    assert cm_record["applied"]["value_offset"] == pytest.approx(delta_cm0)
    # Örnek hücre δe=0 kolonundadır (kanat-gövde tabanı).
    cm_cols, cm_rows = _table_data(root_morph, "aero/coefficient/CmDh")
    assert cm_cols[sample["column_index"]] == 0.0
    assert cm_rows[sample["row_index"]][1][sample["column_index"]] == pytest.approx(
        sample["new"], abs=1e-6
    )

    # 2B α×β tablosu (Clb): yalnız α ekseni döner; β kolonları ve değerler sabit.
    clb_cols_plain, clb_rows_plain = _table_data(root_plain, "aero/coefficient/Clb")
    clb_cols_morph, clb_rows_morph = _table_data(root_morph, "aero/coefficient/Clb")
    assert clb_cols_plain is not None and len(clb_cols_plain) >= 6
    assert clb_cols_morph == clb_cols_plain
    assert clb_rows_morph[0][0] == pytest.approx(clb_rows_plain[0][0] * mult + shift, abs=6e-5)
    assert clb_rows_morph[-1][0] == pytest.approx(
        clb_rows_plain[-1][0] * mult + shift, abs=6e-5
    )
    for (_, old_vals), (_, new_vals) in zip(clb_rows_plain, clb_rows_morph):
        _assert_table_values_approx(new_vals, old_vals, "Clb")

    # 5 LIFT α tablosu da kapsamda (ör. CLq değerleri korunur, α döner).
    clq_record = by_name["aero/coefficient/CLq"]
    assert clq_record["values_modified"] is False
    _, clq_rows_plain = _table_data(root_plain, "aero/coefficient/CLq")
    _, clq_rows_morph = _table_data(root_morph, "aero/coefficient/CLq")
    assert clq_rows_morph[0][0] == pytest.approx(
        clq_rows_plain[0][0] * mult + shift, abs=6e-5
    )
    _assert_table_values_approx(clq_rows_morph[0][1], clq_rows_plain[0][1], "CLq")

    # ΔCLmax: yalnız manifestte raporlanır; CLDh tepe değeri DEĞİŞMEZ.
    delta_cl_max = aero["scale_factors"]["delta_cl_max_manifest_only"]
    assert delta_cl_max == pytest.approx(0.19554783, abs=1e-6)
    assert morph_block["applied"]["delta_cl_max_manifest_only"] == pytest.approx(
        delta_cl_max, abs=1e-8
    )
    cl_plain = [
        value
        for _, values in _table_data(root_plain, "aero/coefficient/CLDh")[1]
        for value in values
    ]
    cl_morph = [
        value
        for _, values in _table_data(root_morph, "aero/coefficient/CLDh")[1]
        for value in values
    ]
    assert max(cl_morph) == pytest.approx(max(cl_plain), abs=1e-9)
    assert max(cl_plain) > 1.5  # CLDh gerçekten kaldırma tablosu
    assert "ΔCLmax" in " ".join(morph_block["notes"])
    assert "yalnız manifestte" in " ".join(morph_block["notes"])

    # Korunan 16 fonksiyon aero-scaling tarafından değiştirilmez.
    for name in ("aero/coefficient/CDmach", "aero/coefficient/CYb_M", "aero/coefficient/Cma_M"):
        table_plain = xml_export._find_function_table(root_plain, name)
        table_morph = xml_export._find_function_table(root_morph, name)
        assert (table_plain.find("tableData").text or "") == (
            table_morph.find("tableData").text or ""
        ), name
    for name in ("aero/coefficient/CYb", "aero/coefficient/CYDa", "aero/coefficient/CYdr"):
        assert _constant_value(root_morph, name) == pytest.approx(
            _constant_value(root_plain, name)
        )


def test_aero_scaling_geometry_only_without_morph(tmp_path: Path) -> None:
    """morph_genes=None + farklı geometri: 25 tablo, kayma/Δcm0 = 0, CmDh değeri korunur."""
    pytest.importorskip("aerosandbox")
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()
    varied = replace(
        example,
        geometry=replace(example.geometry, wing_area_m2=30.0, wingspan_m=10.5),
    )
    plain = export_f16_variant(
        example, tmp_path / "plain", reset_name="gen_variant", aero_scaling=False
    )
    report = export_f16_variant(
        varied, tmp_path / "geo", reset_name="gen_variant", aero_scaling=True
    )
    assert verify_variant(report) is True
    aero = report["aero_scaling"]
    assert aero["identity"] is False
    assert "morph_genes" not in aero and "morph_genes" not in report
    assert len(aero["tables"]) == 25
    assert aero["scale_factors"]["cl_alpha_ratio"] != pytest.approx(1.0)
    assert aero["scale_factors"]["alpha_axis_shift_rad"] == 0.0
    assert aero["scale_factors"]["delta_cm0"] == 0.0
    assert aero["scale_factors"]["delta_cl_max_manifest_only"] == 0.0
    by_name = {record["function"]: record for record in aero["tables"]}
    for name in EXTENDED_ALPHA_FUNCTIONS:
        assert by_name[name]["values_modified"] is False
        assert by_name[name]["applied"]["values"] == "kept"
    mult = aero["scale_factors"]["alpha_axis_multiplier"]
    root_plain = _aircraft_root(plain)
    root_report = _aircraft_root(report)
    _, rows_plain = _table_data(root_plain, "aero/coefficient/CmDh")
    _, rows_report = _table_data(root_report, "aero/coefficient/CmDh")
    assert rows_report[0][0] == pytest.approx(rows_plain[0][0] * mult, abs=6e-5)
    for (_, old_vals), (_, new_vals) in zip(rows_plain, rows_report):
        _assert_table_values_approx(new_vals, old_vals, "CmDh")


def test_morph_none_identity_and_explicit_base_genes_byte_same(tmp_path: Path) -> None:
    """``morph_genes=None`` kimlik kısa devresi; taban genler de deltaları 0'a çözer."""
    pytest.importorskip("aerosandbox")
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()
    plain = export_f16_variant(
        example, tmp_path / "plain", reset_name="gen_variant", aero_scaling=False
    )
    identity = export_f16_variant(
        example, tmp_path / "identity", reset_name="gen_variant", aero_scaling=True
    )
    assert identity["aero_scaling"]["identity"] is True
    assert identity["aero_scaling"]["scale_factors"]["delta_cm0"] == 0.0
    assert "morph_genes" not in identity["aero_scaling"]
    assert identity["sha256"]["gen_variant.xml"] == plain["sha256"]["gen_variant.xml"]
    assert verify_variant(identity) is True

    base_genes = replace(
        example,
        morph_genes={
            "camber": 0.0,
            "camber_pos": 0.4,
            "thickness": 0.12,
            "taper": 1.0,
            "tip_twist_deg": 0.0,
        },
    )
    explicit = export_f16_variant(
        base_genes, tmp_path / "explicit", reset_name="gen_variant", aero_scaling=True
    )
    assert explicit["aero_scaling"]["identity"] is True
    assert explicit["sha256"]["gen_variant.xml"] == plain["sha256"]["gen_variant.xml"]
    assert verify_variant(explicit) is True


# --------------------------------- control_surface_scale + tail_volume_ratio


def test_control_and_tail_scale_tables_metrics_and_no_double_count(
    tmp_path: Path,
) -> None:
    """cs=1.25, ratio=1.08 (tail ×1.5): δa ×1.25, δr ×1.875, δe farkı ×1.875."""
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()
    plain = export_f16_variant(
        example, tmp_path / "plain", reset_name="gen_variant", aero_scaling=False
    )
    scaled_def = replace(
        example,
        geometry=replace(
            example.geometry, control_surface_scale=1.25, tail_volume_ratio=1.08
        ),
    )
    report = export_f16_variant(
        scaled_def, tmp_path / "scaled", reset_name="gen_variant", aero_scaling=False
    )
    repeat = export_f16_variant(
        scaled_def, tmp_path / "repeat", reset_name="gen_variant", aero_scaling=False
    )
    assert verify_variant(report) is True
    assert report["sha256"]["gen_variant.xml"] == repeat["sha256"]["gen_variant.xml"]
    assert report["sha256"]["gen_variant.xml"] != plain["sha256"]["gen_variant.xml"]

    control = report["control_surface_scale"]
    tail = report["tail_volume_ratio"]
    assert control["identity"] is False
    assert control["control_surface_scale"] == pytest.approx(1.25)
    assert control["factor"] == pytest.approx(1.25)
    assert control["band"] == list(CONTROL_SURFACE_SCALE_BAND)
    assert [entry["function"] for entry in control["modified"]] == CONTROL_MODIFIED_FUNCTIONS
    assert tail["identity"] is False
    assert tail["tail_volume_ratio"] == pytest.approx(1.08)
    assert tail["anchor"] == pytest.approx(0.72)
    assert tail["factor"] == pytest.approx(1.5)
    assert tail["tailless_zero_clamp"] is False
    assert [entry["function"] for entry in tail["modified"]] == TAIL_MODIFIED_FUNCTIONS

    cs_factor = 1.25
    tail_factor = 1.08 / 0.72
    assert tail_factor == pytest.approx(1.5)
    combined = cs_factor * tail_factor
    root_plain = _aircraft_root(plain)
    root_report = _aircraft_root(report)

    # δa tabloları (control-only): tüm hücreler ×cs.
    for name in (
        "aero/coefficient/Clda",
        "aero/coefficient/Clda_M",
        "aero/coefficient/Cnda",
        "aero/coefficient/Cnda_M",
    ):
        cols_plain, rows_plain = _table_data(root_plain, name)
        cols_report, rows_report = _table_data(root_report, name)
        assert cols_report == cols_plain, name
        for (_, old_values), (_, new_values) in zip(rows_plain, rows_report):
            expected = tuple(value * cs_factor for value in old_values)
            _assert_table_values_approx(new_values, expected, name)

    # δr tabloları (control × tail): tüm hücreler ×1.875.
    for name in (
        "aero/coefficient/Cldr",
        "aero/coefficient/Cldr_M",
        "aero/coefficient/Cndr",
        "aero/coefficient/Cndr_M",
    ):
        _, rows_plain = _table_data(root_plain, name)
        _, rows_report = _table_data(root_report, name)
        for (_, old_values), (_, new_values) in zip(rows_plain, rows_report):
            expected = tuple(value * combined for value in old_values)
            _assert_table_values_approx(new_values, expected, name)

    # Kuyruk-only tablolar (Cmq, Cnb): tüm hücreler ×tail.
    for name in ("aero/coefficient/Cmq", "aero/coefficient/Cnb"):
        cols_plain, rows_plain = _table_data(root_plain, name)
        cols_report, rows_report = _table_data(root_report, name)
        assert cols_report == cols_plain, name
        for (_, old_values), (_, new_values) in zip(rows_plain, rows_report):
            expected = tuple(value * tail_factor for value in old_values)
            _assert_table_values_approx(new_values, expected, name)

    # δe tabloları (CLDh, CmDh): δe=0 kolonu değişmez; diğer kolonlar
    # base + cs·tail·(value − base).
    for name in ("aero/coefficient/CLDh", "aero/coefficient/CmDh"):
        cols_plain, rows_plain = _table_data(root_plain, name)
        cols_report, rows_report = _table_data(root_report, name)
        assert cols_report == cols_plain
        assert cols_report is not None
        zero_idx = cols_report.index(0.0)
        for (_, old_values), (_, new_values) in zip(rows_plain, rows_report):
            base = old_values[zero_idx]
            expected = tuple(
                value if col == zero_idx else base + combined * (value - base)
                for col, value in enumerate(old_values)
            )
            _assert_table_values_approx(new_values, expected, name)
            assert new_values[zero_idx] == pytest.approx(old_values[zero_idx], abs=1e-9)

    # CYdr sabiti (δr) ×1.875; eşleşen örnek kayıt manifestte.
    cy_plain = _constant_value(root_plain, "aero/coefficient/CYdr")
    cy_report = _constant_value(root_report, "aero/coefficient/CYdr")
    assert cy_report == pytest.approx(cy_plain * combined, abs=1e-6)
    cy_entry = next(
        entry for entry in control["modified"] if entry["function"] == "aero/coefficient/CYdr"
    )
    assert cy_entry["kind"] == "value"
    assert cy_entry["factor"] == pytest.approx(combined)
    assert cy_entry["value"]["new"] == pytest.approx(cy_report, abs=1e-6)

    # metrics htailarea/vtailarea ×tail (FT2) + patches kaydı.
    metrics = root_report.find("metrics")
    assert metrics is not None
    for tag, stock in (("htailarea", 63.7), ("vtailarea", 54.75)):
        node = metrics.find(tag)
        assert node is not None
        assert float((node.text or "").strip()) == pytest.approx(stock * tail_factor, abs=1e-3)
        assert tail["metrics"][tag]["old"] == pytest.approx(stock)
        assert tail["metrics"][tag]["new"] == pytest.approx(stock * tail_factor, abs=1e-4)
        assert tail["metrics"][tag]["factor"] == pytest.approx(tail_factor)
    patch_fields = {entry["field"] for entry in report["patches"]}
    assert {"metrics/htailarea", "metrics/vtailarea"} <= patch_fields
    assert any("aero/coefficient/CYdr" in field for field in patch_fields)

    # FCS aerosurface_scale range değerleri dokunulmaz (çift sayım yok).
    fc_plain = root_plain.find("flight_control")
    fc_report = root_report.find("flight_control")
    assert fc_plain is not None and fc_report is not None
    assert ET.tostring(fc_plain) == ET.tostring(fc_report)


def test_control_tail_defaults_noop_and_single_factor(tmp_path: Path) -> None:
    """Varsayılanlar no-op; cs-only ve tail-only bağımsız ölçekler; bant dışı hata."""
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()
    plain = export_f16_variant(
        example, tmp_path / "plain", reset_name="gen_variant", aero_scaling=False
    )
    assert plain["control_surface_scale"]["identity"] is True
    assert plain["control_surface_scale"]["modified"] == []
    assert plain["tail_volume_ratio"]["identity"] is True
    assert plain["tail_volume_ratio"]["modified"] == []
    assert plain["tail_volume_ratio"]["metrics"] == {}
    assert not any("CYdr" in entry["field"] or "tailarea" in entry["field"]
                   for entry in plain["patches"])

    # control_surface_scale=None → 1.0 (varsayılan) → aynı baytlar.
    none_cs = replace(example, geometry=replace(example.geometry, control_surface_scale=None))
    none_report = export_f16_variant(
        none_cs, tmp_path / "none_cs", reset_name="gen_variant", aero_scaling=False
    )
    assert none_report["control_surface_scale"]["control_surface_scale"] == 1.0
    assert none_report["control_surface_scale"]["identity"] is True
    assert none_report["sha256"]["gen_variant.xml"] == plain["sha256"]["gen_variant.xml"]

    # cs-only (1.25): kuyruk bloğu kimlik, Cmq/htailarea değişmez.
    cs_only_def = replace(
        example, geometry=replace(example.geometry, control_surface_scale=1.25)
    )
    cs_only = export_f16_variant(
        cs_only_def, tmp_path / "cs_only", reset_name="gen_variant", aero_scaling=False
    )
    assert verify_variant(cs_only) is True
    assert cs_only["control_surface_scale"]["identity"] is False
    assert [e["function"] for e in cs_only["control_surface_scale"]["modified"]] == (
        CONTROL_MODIFIED_FUNCTIONS
    )
    assert cs_only["tail_volume_ratio"]["identity"] is True
    assert cs_only["tail_volume_ratio"]["modified"] == []
    assert cs_only["tail_volume_ratio"]["metrics"] == {}
    root_plain = _aircraft_root(plain)
    root_cs = _aircraft_root(cs_only)
    _, cmq_plain = _table_data(root_plain, "aero/coefficient/Cmq")
    _, cmq_cs = _table_data(root_cs, "aero/coefficient/Cmq")
    _assert_table_values_approx(cmq_cs[0][1], cmq_plain[0][1], "Cmq cs-only")
    assert float(root_cs.find("metrics/htailarea").text.strip()) == pytest.approx(63.7)
    assert _constant_value(root_cs, "aero/coefficient/CYdr") == pytest.approx(
        _constant_value(root_plain, "aero/coefficient/CYdr") * 1.25, abs=1e-6
    )

    # tail-only (ratio=1.08 → ×1.5): kontrol bloğu kimlik, Clda değişmez.
    tail_only_def = replace(
        example, geometry=replace(example.geometry, tail_volume_ratio=1.08)
    )
    tail_only = export_f16_variant(
        tail_only_def, tmp_path / "tail_only", reset_name="gen_variant", aero_scaling=False
    )
    assert verify_variant(tail_only) is True
    assert tail_only["control_surface_scale"]["identity"] is True
    assert tail_only["control_surface_scale"]["modified"] == []
    assert tail_only["tail_volume_ratio"]["identity"] is False
    assert [e["function"] for e in tail_only["tail_volume_ratio"]["modified"]] == (
        TAIL_MODIFIED_FUNCTIONS
    )
    root_tail = _aircraft_root(tail_only)
    _, clda_plain = _table_data(root_plain, "aero/coefficient/Clda")
    _, clda_tail = _table_data(root_tail, "aero/coefficient/Clda")
    _assert_table_values_approx(clda_tail[0][1], clda_plain[0][1], "Clda tail-only")
    _, cmq_tail = _table_data(root_tail, "aero/coefficient/Cmq")
    assert cmq_tail[0][1] == pytest.approx(
        tuple(v * 1.5 for v in cmq_plain[0][1]), abs=2e-6
    )
    assert float(root_tail.find("metrics/htailarea").text.strip()) == pytest.approx(
        63.7 * 1.5, abs=1e-4
    )
    assert float(root_tail.find("metrics/vtailarea").text.strip()) == pytest.approx(
        54.75 * 1.5, abs=1e-4
    )

    # Bant dışı control_surface_scale sessizce kırpılmaz.
    for bad in (0.5, 1.7):
        bad_def = replace(
            example, geometry=replace(example.geometry, control_surface_scale=bad)
        )
        with pytest.raises(ValueError, match="control_surface_scale bant dışı"):
            export_f16_variant(
                bad_def, tmp_path / f"bad_{bad}", reset_name="gen_variant", aero_scaling=False
            )


@pytest.mark.sim
def test_tailless_tail_ratio_zero_clamps_tail_derivatives(tmp_path: Path) -> None:
    """ratio=0 (tailless) → kuyruk türevleri sıfıra kırpılır; CLDh δe farkı 0."""
    stock_root = xml_export._parse_preserving(locate_f16_xml()).getroot()
    root = xml_export._parse_preserving(locate_f16_xml()).getroot()
    patches: list[dict[str, str]] = []
    stub = SimpleNamespace(
        geometry=SimpleNamespace(control_surface_scale=1.0, tail_volume_ratio=0.0)
    )
    control, tail = xml_export._patch_control_and_tail(root, stub, patches)  # type: ignore[arg-type]
    assert control["identity"] is True
    assert control["modified"] == []
    assert tail["identity"] is False
    assert tail["factor"] == 0.0
    assert tail["tailless_zero_clamp"] is True
    assert tail["tail_volume_ratio"] == 0.0
    assert [e["function"] for e in tail["modified"]] == TAIL_MODIFIED_FUNCTIONS
    # Dikey/yatay kuyruk tabloları sıfırlandı, CYdr de sıfır.
    for name in ("aero/coefficient/Cmq", "aero/coefficient/Cnb",
                 "aero/coefficient/Cndr", "aero/coefficient/Cldr"):
        _, rows = _table_data(root, name)
        assert all(
            value == pytest.approx(0.0, abs=1e-9)
            for _, values in rows
            for value in values
        ), name
    assert _constant_value(root, "aero/coefficient/CYdr") == pytest.approx(0.0, abs=1e-9)
    # CLDh: her α satırında tüm δe kolonları δe=0 değerine eşit (δe farkı 0).
    cols, rows = _table_data(root, "aero/coefficient/CLDh")
    assert cols is not None
    zero_idx = cols.index(0.0)
    for _, values in rows:
        base = values[zero_idx]
        assert all(value == pytest.approx(base, abs=1e-6) for value in values)
    # δe=0 kolonu stok değerini korur.
    _, stock_rows = _table_data(stock_root, "aero/coefficient/CLDh")
    assert rows[0][1][zero_idx] == pytest.approx(stock_rows[0][1][zero_idx], abs=1e-9)
    # metrics htailarea/vtailarea sıfır + patches kaydı.
    metrics = root.find("metrics")
    assert metrics is not None
    for tag in ("htailarea", "vtailarea"):
        assert float(metrics.find(tag).text.strip()) == pytest.approx(0.0)
        assert tail["metrics"][tag]["new"] == pytest.approx(0.0)
        assert tail["metrics"][tag]["factor"] == 0.0
    patch_fields = {entry["field"] for entry in patches}
    assert {"metrics/htailarea", "metrics/vtailarea"} <= patch_fields

    # ratio=0.36 → çarpan 0.5; negatif oran ValueError.
    half_root = xml_export._parse_preserving(locate_f16_xml()).getroot()
    half_stub = SimpleNamespace(
        geometry=SimpleNamespace(control_surface_scale=1.0, tail_volume_ratio=0.36)
    )
    _, half_tail = xml_export._patch_control_and_tail(half_root, half_stub, [])  # type: ignore[arg-type]
    assert half_tail["factor"] == pytest.approx(0.5)
    _, stock_cmq = _table_data(stock_root, "aero/coefficient/Cmq")
    _, half_cmq = _table_data(half_root, "aero/coefficient/Cmq")
    _assert_table_values_approx(half_cmq[0][1], tuple(v * 0.5 for v in stock_cmq[0][1]), "Cmq")

    with pytest.raises(ValueError, match="tail_volume_ratio"):
        xml_export._patch_control_and_tail(
            xml_export._parse_preserving(locate_f16_xml()).getroot(),
            SimpleNamespace(
                geometry=SimpleNamespace(control_surface_scale=1.0, tail_volume_ratio=-0.1)
            ),
            [],
        )

    # Gerçek tanım yolu (sözleşme: tail_volume_ratio >= 0) uçtan uca: tailless
    # varyant export + verify_variant.
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()
    tailless_def = replace(
        example, geometry=replace(example.geometry, tail_volume_ratio=0.0)
    )
    report = export_f16_variant(
        tailless_def, tmp_path / "tailless", reset_name="gen_variant", aero_scaling=False
    )
    assert verify_variant(report) is True
    tail_block = report["tail_volume_ratio"]
    assert tail_block["identity"] is False
    assert tail_block["factor"] == 0.0
    assert tail_block["tailless_zero_clamp"] is True
    assert [e["function"] for e in tail_block["modified"]] == TAIL_MODIFIED_FUNCTIONS
    assert report["control_surface_scale"]["identity"] is True
    tailless_root = _aircraft_root(report)
    _, cmq = _table_data(tailless_root, "aero/coefficient/Cmq")
    assert all(abs(value) < 1e-9 for _, values in cmq for value in values)
    assert float(tailless_root.find("metrics/htailarea").text.strip()) == pytest.approx(0.0)
    assert float(tailless_root.find("metrics/vtailarea").text.strip()) == pytest.approx(0.0)


def test_control_tail_verify_detects_tampering(tmp_path: Path) -> None:
    """``_verify_control_tail`` örnek hücre, metrics ve identity tutarlılığını denetler."""
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()
    scaled_def = replace(
        example,
        geometry=replace(
            example.geometry, control_surface_scale=1.25, tail_volume_ratio=1.08
        ),
    )
    report = export_f16_variant(
        scaled_def, tmp_path / "scaled", reset_name="gen_variant", aero_scaling=False
    )
    assert verify_variant(report) is True

    bad_cell = copy.deepcopy(report)
    bad_cell["control_surface_scale"]["modified"][0]["value_sample"]["new"] += 0.5
    with pytest.raises(ValueError, match="örnek değer uyuşmuyor"):
        verify_variant(bad_cell)

    bad_metric = copy.deepcopy(report)
    bad_metric["tail_volume_ratio"]["metrics"]["htailarea"]["new"] += 1.0
    with pytest.raises(ValueError, match="metrics/htailarea"):
        verify_variant(bad_metric)

    bad_identity = copy.deepcopy(report)
    bad_identity["control_surface_scale"]["identity"] = True
    with pytest.raises(ValueError, match="identity blokta"):
        verify_variant(bad_identity)


# --------------------------------------------- motor count + per-engine itki


def test_engine_count_example_applies_patch_and_clones_engines(tmp_path: Path) -> None:
    """``example()`` 2×76000 N: motor yaması uygulanır, 2 engine/thruster klonlanır."""
    pytest.importorskip("jsbsim")
    example = AircraftDefinition.example()
    report = export_f16_variant(
        example,
        tmp_path / "twin",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=True,
    )
    repeat = export_f16_variant(
        example,
        tmp_path / "twin_repeat",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=True,
    )
    assert verify_variant(report) is True
    assert report["sha256"] == repeat["sha256"]  # determinizm (XML + motor dosyası)

    expected_total = 2 * 76000.0 / 129000.0
    per_engine = expected_total / 2.0
    engine = report["engine_patch"]
    assert engine["identity"] is False
    assert engine["count"] == 2
    assert engine["thrust_scale"] == pytest.approx(expected_total)  # 1.17829…
    assert engine["per_engine_thrust_scale"] == pytest.approx(per_engine)  # 0.58915…
    assert per_engine == pytest.approx(0.5891472868, abs=1e-9)
    assert engine["max_thrust_n"] == pytest.approx(76000.0)
    assert engine["per_engine_thrust_n"] == pytest.approx(76000.0)
    assert engine["total_thrust_n"] == pytest.approx(152000.0)
    expected_mil = 17800.0 * per_engine
    expected_max = 29000.0 * per_engine
    assert expected_mil == pytest.approx(10486.821705, abs=1e-4)
    assert expected_max == pytest.approx(17085.271318, abs=1e-4)
    assert engine["values"]["milthrust"] == pytest.approx(expected_mil)
    assert engine["values"]["maxthrust"] == pytest.approx(expected_max)
    assert engine["values"]["tsfc"] == pytest.approx(0.74)
    assert engine["values"]["atsfc"] == pytest.approx(2.05)
    assert engine["values"]["bypassratio"] == pytest.approx(0.4)
    assert set(engine["changes"]) == {"milthrust", "maxthrust"}
    assert engine["changes"]["milthrust"]["old"] == pytest.approx(17800.0)
    assert engine["changes"]["milthrust"]["new"] == pytest.approx(expected_mil)
    assert engine["output_sha256"] != engine["source_sha256"]

    # Motor dosyası diskte motor-başı ölçekli değerleri taşır.
    engine_path = Path(report["out_dir"]) / engine["engine_file"]
    engine_root = ET.parse(engine_path).getroot()
    assert engine_root.tag == "turbine_engine"
    assert float(engine_root.find("milthrust").text.strip()) == pytest.approx(
        expected_mil, abs=1e-4
    )
    assert float(engine_root.find("maxthrust").text.strip()) == pytest.approx(
        expected_max, abs=1e-4
    )
    assert float(engine_root.find("tsfc").text.strip()) == pytest.approx(0.74)
    assert float(engine_root.find("bypassratio").text.strip()) == pytest.approx(0.4)
    stock_name, stock_path = locate_stock_engine_xml()
    assert engine["engine_name"] == stock_name
    assert engine["source_sha256"] == xml_export._sha256_file(stock_path)
    assert engine_path.read_bytes() != stock_path.read_bytes()

    # Uçak XML'i: 2 <engine>, her birinde <thruster>, simetrik y = ±0.06·span.
    root = _aircraft_root(report)
    propulsion = root.find("propulsion")
    assert propulsion is not None
    engines = propulsion.findall("engine")
    assert len(engines) == 2
    assert len(propulsion.findall("tank")) == 4  # tanklar korunur
    expected_y_m = 0.06 * 9.96  # ±0.5976 m
    y_values_in: list[float] = []
    for engine_el in engines:
        assert engine_el.get("file") == "F100-PW-229"
        thruster = engine_el.find("thruster")
        assert thruster is not None and thruster.get("file") == "direct"
        location = thruster.find("location")
        assert location is not None and location.get("unit") == "IN"
        y_values_in.append(float(location.find("y").text.strip()))
        assert float(location.find("x").text.strip()) == pytest.approx(0.0)
        assert float(location.find("z").text.strip()) == pytest.approx(0.0)
        orient = thruster.find("orient")
        assert orient is not None and orient.get("unit") == "DEG"
        for axis in ("roll", "pitch", "yaw"):
            assert float(orient.find(axis).text.strip()) == pytest.approx(0.0)
    assert y_values_in[0] == pytest.approx(-expected_y_m / 0.0254, abs=1e-3)
    assert y_values_in[1] == pytest.approx(expected_y_m / 0.0254, abs=1e-3)

    prop = report["propulsion"]
    assert prop["count"] == 2 and prop["engine_instances"] == 2
    assert prop["cloned"] is True and prop["identity"] is False
    assert prop["engine_file"] == "F100-PW-229" and prop["thruster_file"] == "direct"
    assert prop["total_thrust_n"] == pytest.approx(152000.0)
    assert prop["thrust_per_engine_n"] == pytest.approx(76000.0)
    assert len(prop["thrusters"]) == 2
    assert prop["thrusters"][0]["location_m"]["y"] == pytest.approx(-expected_y_m, abs=1e-5)
    assert prop["thrusters"][1]["location_m"]["y"] == pytest.approx(expected_y_m, abs=1e-5)
    assert prop["thrusters"][0]["location_in"]["y"] == pytest.approx(y_values_in[0])
    assert prop["thrusters"][1]["location_in"]["y"] == pytest.approx(y_values_in[1])
    assert report["engine"]["count"] == 2
    assert report["engine"]["total_thrust_n"] == pytest.approx(152000.0)
    json.dumps(report)


def test_engine_count_single_identity_and_export_engine_patch_compat(tmp_path: Path) -> None:
    """Ankraj count=1 kimlik; ``export_engine_patch`` 2-arg + count override."""
    pytest.importorskip("jsbsim")
    anchor = _anchor_definition()
    stock_name, stock_path = locate_stock_engine_xml()
    stock_bytes = stock_path.read_bytes()

    report = export_f16_variant(
        anchor,
        tmp_path / "anchor_engine",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=True,
    )
    assert report["sha256"]["gen_variant.xml"] == ANCHOR_XML_SHA256
    assert report["propulsion"]["identity"] is True
    assert report["propulsion"]["count"] == 1
    assert report["propulsion"]["thrusters"][0]["location_m"]["y"] == pytest.approx(0.0)
    root = _aircraft_root(report)
    assert len(root.findall("propulsion/engine")) == 1
    engine = report["engine_patch"]
    assert engine["identity"] is True
    assert engine["count"] == 1
    assert engine["thrust_scale"] == pytest.approx(1.0)
    assert engine["per_engine_thrust_scale"] == pytest.approx(1.0)
    assert engine["total_thrust_n"] == pytest.approx(129000.0)
    assert engine["changes"] == {}
    assert engine["output_sha256"] == engine["source_sha256"]
    engine_file = Path(report["out_dir"]) / engine["engine_file"]
    assert engine_file.read_bytes() == stock_bytes
    assert verify_variant(report) is True

    # export_engine_patch: eski 2-arg çağrı (count'suz) geriye uyumlu.
    result = export_engine_patch(anchor, tmp_path / "standalone_anchor")
    assert result.identity is True
    assert result.count == 1
    assert result.per_engine_thrust_scale == pytest.approx(1.0)
    assert result.total_thrust_n == pytest.approx(129000.0)
    assert result.engine_name == stock_name
    assert (tmp_path / "standalone_anchor" / "engine" / f"{stock_name}.xml").read_bytes() == (
        stock_bytes
    )

    # example() (2×76000): dosya motor-başı 0.589147 ile yamalı.
    example_result = export_engine_patch(
        AircraftDefinition.example(), tmp_path / "standalone_example"
    )
    assert example_result.identity is False
    assert example_result.count == 2
    assert example_result.thrust_scale == pytest.approx(2 * 76000.0 / 129000.0)
    assert example_result.per_engine_thrust_scale == pytest.approx(76000.0 / 129000.0)
    assert example_result.values["milthrust"] == pytest.approx(10486.821705, abs=1e-4)
    assert example_result.values["maxthrust"] == pytest.approx(17085.271318, abs=1e-4)
    assert example_result.changes["milthrust"]["new"] == pytest.approx(
        17800.0 * 76000.0 / 129000.0
    )

    # 2 × 64500 N = 129000 N → toplam ölçek 1.0 bant içi; motor-başı 0.5.
    twin_half = replace(
        anchor, engine=Engine(type="turbofan", count=2, max_thrust_n=64500.0)
    )
    half_report = export_f16_variant(
        twin_half,
        tmp_path / "twin_half",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=True,
    )
    assert verify_variant(half_report) is True
    half_engine = half_report["engine_patch"]
    assert half_engine["identity"] is False
    assert half_engine["thrust_scale"] == pytest.approx(1.0)
    assert half_engine["per_engine_thrust_scale"] == pytest.approx(0.5)
    assert half_engine["total_thrust_n"] == pytest.approx(129000.0)
    assert half_engine["values"]["milthrust"] == pytest.approx(8900.0)
    assert half_engine["values"]["maxthrust"] == pytest.approx(14500.0)

    # Tek motor 20000 N (toplam 0.155) bant dışı → motor yaması ValueError.
    # (W12.1: 1×76000 N = 0.589 artık bant İÇİ; dışarıda kalan örnek 1×20000 N.)
    single_weak = replace(
        anchor, engine=Engine(type="turbofan", count=1, max_thrust_n=20000.0)
    )
    with pytest.raises(ValueError, match="thrust_scale bant dışı"):
        export_f16_variant(
            single_weak,
            tmp_path / "single_weak",
            reset_name="gen_variant",
            aero_scaling=False,
            engine_patch=True,
        )
    # Tek motor 76000 N (0.589) artık bant içi → motor yaması uygulanır.
    single_76k = replace(
        anchor, engine=Engine(type="turbofan", count=1, max_thrust_n=76000.0)
    )
    report_76k = export_f16_variant(
        single_76k,
        tmp_path / "single_76k",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=True,
    )
    assert verify_variant(report_76k) is True
    assert report_76k["engine_patch"]["identity"] is False
    assert report_76k["engine_patch"]["thrust_scale"] == pytest.approx(76000.0 / 129000.0)
    assert report_76k["engine_patch"]["per_engine_thrust_scale"] == pytest.approx(
        76000.0 / 129000.0
    )
    assert report_76k["engine_patch"]["total_thrust_n"] == pytest.approx(76000.0)
    with pytest.raises(ValueError, match="thrust_scale bant dışı"):
        export_engine_patch(anchor, tmp_path / "bad_override", count=2)

    # engine_patch=False: motor bloğu yine klonlanır, motor dosyası stok kalır.
    no_patch = export_f16_variant(
        AircraftDefinition.example(),
        tmp_path / "no_patch",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=False,
    )
    assert "engine_patch" not in no_patch
    assert no_patch["propulsion"]["count"] == 2
    no_patch_engine = no_patch["sha256"][f"engine/{stock_name}.xml"]
    assert no_patch_engine == xml_export._sha256_file(stock_path)
    assert len(_aircraft_root(no_patch).findall("propulsion/engine")) == 2


def test_propulsion_and_engine_verify_detect_tampering(tmp_path: Path) -> None:
    """``verify_variant`` propulsion/engine count tutarsızlıklarını yakalar."""
    pytest.importorskip("jsbsim")
    report = export_f16_variant(
        AircraftDefinition.example(),
        tmp_path / "twin",
        reset_name="gen_variant",
        aero_scaling=False,
        engine_patch=True,
    )
    assert verify_variant(report) is True

    bad_count = copy.deepcopy(report)
    bad_count["propulsion"]["count"] = 3
    with pytest.raises(ValueError, match="motor bloğu sayısı"):
        verify_variant(bad_count)

    bad_thruster = copy.deepcopy(report)
    bad_thruster["propulsion"]["thrusters"][0]["location_m"]["y"] = 9.0
    with pytest.raises(ValueError, match=r"thruster\[0\] y"):
        verify_variant(bad_thruster)

    bad_engine = copy.deepcopy(report)
    bad_engine["engine_patch"]["count"] = 3
    with pytest.raises(ValueError, match="engine_patch doğrulaması"):
        verify_variant(bad_engine)

    bad_scale = copy.deepcopy(report)
    bad_scale["engine_patch"]["per_engine_thrust_scale"] = 0.1
    with pytest.raises(ValueError, match="per_engine_thrust_scale"):
        verify_variant(bad_scale)


# ------------------------------------------- α eksen düzeni yardımcı birim testi


def test_alpha_axis_layout_and_scale_supports_row_and_column() -> None:
    """``_alpha_axis_layout`` lookup'tan okur; kolon ekseni de desteklenir."""
    row_table = ET.fromstring(
        '<table><independentVar lookup="row">aero/alpha-rad</independentVar>'
        '<independentVar lookup="column">aero/beta-rad</independentVar>'
        "<tableData>0 1\n0 2</tableData></table>"
    )
    col_table = ET.fromstring(
        '<table><independentVar lookup="row">aero/beta-rad</independentVar>'
        '<independentVar lookup="column">aero/alpha-rad</independentVar>'
        "<tableData>0 1\n0 2</tableData></table>"
    )
    one_d = ET.fromstring(
        "<table><independentVar>aero/alpha-rad</independentVar>"
        "<tableData>0 1\n1 2</tableData></table>"
    )
    beta_only = ET.fromstring(
        "<table><independentVar>aero/beta-rad</independentVar>"
        "<tableData>0 1\n1 2</tableData></table>"
    )
    assert xml_export._alpha_axis_layout(row_table, "row") == "row"
    assert xml_export._alpha_axis_layout(col_table, "col") == "column"
    assert xml_export._alpha_axis_layout(one_d, "1d") == "row"
    with pytest.raises(ValueError, match="alpha-rad"):
        xml_export._alpha_axis_layout(beta_only, "beta")

    rows = [(-0.1, (1.0, 2.0)), (0.1, (3.0, 4.0))]
    cols = (0.0, 0.5)
    new_cols, new_rows = xml_export._scale_alpha_axis(
        cols, rows, "column", 2.0, 0.0, "col-test"
    )
    assert new_cols == pytest.approx((0.0, 1.0))
    assert new_rows == rows  # kolon ekseninde satır başlıkları/değerler aynı
    new_cols_row, new_rows_row = xml_export._scale_alpha_axis(
        None, rows, "row", 2.0, 0.25, "row-test"
    )
    assert new_cols_row is None
    assert [h for h, _ in new_rows_row] == pytest.approx([0.05, 0.45])
    assert new_rows_row[0][1] == rows[0][1]
    with pytest.raises(ValueError, match="artan değil"):
        xml_export._scale_alpha_axis(None, rows, "row", -1.0, 0.0, "bad")
