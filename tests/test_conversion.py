"""F-16U dönüşüm hattı iş mantığı testleri (A10 QA & Entegrasyon).

``airframe/conversion.py`` modülünün **gerçek davranışını** denetler (mevcut
``test_contracts.py`` şema/sahiplik odaklıdır; burada matematik ve kural
testleri gelir):

* kütle deltası matematiği: ``Δ = −pilot_removal + avionics_add + payload_used``
* payload sınırı: 200 kg bandının aşımı ``ValueError`` (plan.md §2 karar 29)
* CG işaret sözleşmesi (karar 29): CG'nin önündeki pilotun kaldırılması CG'yi
  **geriye** taşır — %MAC kesri (geri-pozitif) ARTMALI
* ``validate_spec`` olumsuz durumları ve ``compare`` özet sözlüğü
"""

from __future__ import annotations

import pytest

from airframe.conversion import (
    F16_GEN0_SOURCE,
    ConversionSpec,
    compare,
    convert,
    validate_spec,
)

#: Gömülü Gen 0 F-16 referansının boş ve maksimum kalkış kütleleri (kg).
SOURCE_EMPTY_KG: float = float(F16_GEN0_SOURCE["mass"]["empty_kg"])  # 7900.0
SOURCE_MTOW_KG: float = float(F16_GEN0_SOURCE["mass"]["mtow_kg"])  # 13900.0

#: Referans CG kesri (MAC fraction; geri-pozitif).
SOURCE_CG_FRACTION: float = float(F16_GEN0_SOURCE["geometry"]["cg_fraction"])  # 0.31

#: Varsayılan spec'in net kütle deltası: −136 (pilot) + 45 (aviyonik) + 0.
DEFAULT_DELTA_KG: float = -136.0 + 45.0


@pytest.mark.parametrize(
    ("payload_used_kg", "expected_empty_kg", "expected_mtow_kg"),
    [
        (0.0, 7809.0, 13809.0),  # -91
        (50.0, 7859.0, 13859.0),  # -41
        (200.0, 8009.0, 14009.0),  # +109 (bandın tavanı)
    ],
)
def test_mass_delta_math_is_exact(
    payload_used_kg: float, expected_empty_kg: float, expected_mtow_kg: float
) -> None:
    """Δ kütle, üç bileşenin cebirsel toplamı olmalı; empty ve mtow birlikte kayar."""
    result = convert({}, ConversionSpec(payload_used_kg=payload_used_kg))

    assert result.mass.empty_kg == pytest.approx(expected_empty_kg), "empty_kg deltası"
    assert result.mass.mtow_kg == pytest.approx(expected_mtow_kg), "mtow_kg deltası"
    assert result.mass.empty_kg == pytest.approx(
        SOURCE_EMPTY_KG + (-136.0 + 45.0 + payload_used_kg)
    )


def test_payload_over_200kg_raises_value_error() -> None:
    """Payload bandı (0-200 kg, karar 29) aşılırsa ``convert`` ValueError vermeli."""
    with pytest.raises(ValueError, match="payload_capacity_kg"):
        convert({}, ConversionSpec(payload_used_kg=201.0))


def test_payload_at_exactly_200kg_is_accepted() -> None:
    """200 kg tam sınırda yüklenebilmeli (kapalı aralık; bandın tavanı geçerli)."""
    result = convert({}, ConversionSpec(payload_used_kg=200.0))

    assert result.mass.empty_kg == pytest.approx(8009.0)


def test_pilot_removal_moves_cg_aft() -> None:
    """Karar 29 işaret sözleşmesi: pilot kaldırımı (CG'nin önünde) CG'yi geriye taşır.

    %MAC kesri geri-pozitiftir; dolayısıyla yeni ``cg_fraction`` ARTMALI.
    """

    before = convert({}, ConversionSpec(payload_used_kg=0.0))
    after = convert({}, ConversionSpec(payload_used_kg=200.0))

    summary = compare({}, after)
    assert after.geometry.cg_fraction is not None
    assert after.geometry.cg_fraction > SOURCE_CG_FRACTION, (
        "pilot kaldırımı CG'yi geriye taşmalı (%MAC artmalı)"
    )
    delta = summary["delta_cg_fraction"]
    assert delta is not None and delta > 0.0
    # Her iki varyant da referans CG'nin GERİSİNDE kalmalı (net moment ileri
    # yönde kütle kaybı; payload 0.35 m ileride olduğundan kaymayı kısmen
    # dengeler ama yönü değiştirmez).
    assert before.geometry.cg_fraction is not None
    assert before.geometry.cg_fraction > SOURCE_CG_FRACTION


def test_full_payload_cg_matches_reference_value() -> None:
    """200 kg payload ile CG kesri modül docstring sözleşmesindeki değere eşit."""

    result = convert({}, ConversionSpec(payload_used_kg=200.0))

    assert result.geometry.cg_fraction is not None
    assert round(result.geometry.cg_fraction, 4) == pytest.approx(0.3136)


def test_engine_and_identity_are_preserved() -> None:
    """Motor korunur (tek F100 turbofan); kimlik ``f16u_gNNN`` ve F-16 tabanı."""

    result = convert({}, None)

    assert result.aircraft_id == "f16u_g000"
    assert result.base_model == "f16 (JSBSim PRODUCTION)"
    assert result.engine.type == F16_GEN0_SOURCE["engine"]["type"]
    assert result.engine.count == F16_GEN0_SOURCE["engine"]["count"]
    assert result.engine.max_thrust_n == pytest.approx(
        float(F16_GEN0_SOURCE["engine"]["max_thrust_n"])
    )


def test_compare_reports_both_deltas() -> None:
    """``compare`` özeti: kimlikler + Δempty/Δmtow (aynı deltayla) + Δcg pozitif."""

    converted = convert({}, ConversionSpec(payload_used_kg=200.0))
    summary = compare({}, converted)

    assert summary["source_aircraft_id"] == F16_GEN0_SOURCE["aircraft_id"]
    assert summary["converted_aircraft_id"] == "f16u_g000"
    assert summary["generation"] == 0
    assert summary["delta_empty_kg"] == pytest.approx(109.0)
    assert summary["delta_mtow_kg"] == pytest.approx(109.0), "Δmtow = Δempty"
    assert summary["delta_cg_fraction"] is not None
    assert summary["delta_cg_fraction"] > 0.0


def test_validate_spec_default_is_clean() -> None:
    """Varsayılan spec geçerli: ihlal listesi boş dönmeli."""
    assert validate_spec(ConversionSpec()) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("pilot_removal_kg", -1.0),
        ("avionics_add_kg", -1.0),
        ("payload_capacity_kg", -1.0),
        ("payload_used_kg", -0.5),
    ],
)
def test_validate_spec_flags_negative_masses(field: str, value: float) -> None:
    """Negatif kütleler Türkçe ihlal mesajıyla işaretlenmeli."""
    spec = ConversionSpec(**{field: value})

    problems = validate_spec(spec)

    assert problems, f"{field}={value} ihlali raporlanmalı"
    assert any("negatif olamaz" in problem for problem in problems), problems
    assert any(field in problem for problem in problems), problems


def test_validate_spec_flags_payload_overuse() -> None:
    """``payload_used > payload_capacity`` ihlali açıkça raporlanmalı."""
    problems = validate_spec(ConversionSpec(payload_used_kg=250.0))

    assert len(problems) == 1
    assert "aşamaz" in problems[0]


def test_convert_rejects_non_dict_source() -> None:
    """Sözlük ne ``AircraftDefinition`` ne de dict ise TypeError Türkçe mesajla."""
    with pytest.raises(TypeError, match="sözlük ya da AircraftDefinition"):
        convert(42)  # type: ignore[arg-type]
