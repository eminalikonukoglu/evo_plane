"""Gövde evrim uygulayıcı testleri (A10 QA & Entegrasyon — gece katmanı A2).

``airframe/evolve.py`` jsbsim'siz sınanır (uygulayıcı saf veri işleyicidir):

* ``ACTION_TARGET_MAP``: A7 ``ACTION_TABLE``'ındaki 28 aksiyonun tam kapsamı
  (18 ayrık hedef); uygulanan 4 gövde hedefinin alan yolları/adım boyları
* ``apply_actions`` apply/clamp/skip üçlüsü — tailstrike kanıt senaryosu:
  gear +%4.5 limit kutusuna çarpmadan uygulanır; aşırı adım kutu sınırına
  kırpılır (istenen/uygulanan/sınır üçlüsü raporlanır)
* girdi tanımı MUTASYONA UĞRAMAZ (frozen koruması: sonuç yeni nesne)
* ``AUTOPILOT_*``/görev hedefleri sahiplik gerekçesiyle skip; bilinmeyen
  hedef sessiz kayıp olmadan skip; ağırlık/tip denetimleri
* ``coverage_table``: 28 satır, apply/pending/foreign dağılımı (5/3/20)
"""

from __future__ import annotations

from collections import Counter
from dataclasses import fields, replace

import pytest

from airframe.definition import AircraftDefinition
from airframe.evolve import ACTION_TARGET_MAP, apply_actions, coverage_table
from airframe.limit_box import DEFAULT_LIMIT_BOX
from metrics.actions import (
    ACTION_TABLE,
    ActionType,
    Direction,
    EvolutionAction,
    recommend,
)

#: A7 tablosu dışından haritada kalan kayıtlar (W10): ``wing.sweep`` keşif
#: hedefi eklendi; ``flare.speed_law_block`` eski ``autopilot_def`` uyumu için
#: haritada kalır (A7 W10'da tablodan çıkardı; ``recommend`` üretmez).
_EXTRA_MAP_TARGETS: frozenset[str] = frozenset({"wing.sweep", "flare.speed_law_block"})


def _action(
    target: str,
    atype: ActionType = ActionType.AIRFRAME_GEOMETRY,
    direction: Direction = Direction.INCREASE,
    weight: float = 0.9,
) -> EvolutionAction:
    """Test aksiyonu kurar (EvolutionAction frozen sözleşmesi)."""
    return EvolutionAction(
        action_type=atype,
        target_param=target,
        direction=direction,
        weight=weight,
        rationale="test gerekçesi",
        source_cause="test",
    )


def _snapshot(definition: AircraftDefinition) -> dict[str, object]:
    """Tanımın kimlik + bölüm alanlarını düz sözlük olarak kopyalar."""
    shot: dict[str, object] = {
        "aircraft_id": definition.aircraft_id,
        "generation": definition.generation,
    }
    for section in ("geometry", "mass", "engine"):
        obj = getattr(definition, section)
        for f in fields(obj):
            shot[f"{section}.{f.name}"] = getattr(obj, f.name)
    return shot


# ------------------------------------------------------------- ACTION_TARGET_MAP


def test_action_target_map_covers_all_action_rows() -> None:
    """A7 tablosundaki HER aksiyon hedefi haritada kayıtlı (eksiksiz).

    W10: A7 tablosu kalan 19 otopilot kazancıyla genişledi (57 satır); A2
    haritası bu hedefleri A5 sahipliğinde foreign kayıt olarak kapsar.
    ``wing.sweep`` keşif hedefi tablo dışından eklenir; ``flare.speed_law_block``
    eski autopilot_def uyumu için haritada kalır.
    """
    table_targets = {
        action.target_param for row in ACTION_TABLE.values() for action in row
    }

    assert table_targets <= set(ACTION_TARGET_MAP)
    assert set(ACTION_TARGET_MAP) - table_targets == _EXTRA_MAP_TARGETS
    assert "wing.sweep" in ACTION_TARGET_MAP
    assert len([a for row in ACTION_TABLE.values() for a in row]) == sum(
        len(row) for row in ACTION_TABLE.values()
    )


def test_action_target_map_apply_specs_and_owners() -> None:
    """Uygulanan gövde hedefleri gerçek alan yollarına, sahipler etiketlidir."""
    applied = {
        "wing.area": ("geometry.wing_area_m2", 0.02, "a2-airframe"),
        "landing_gear.height": ("geometry.gear_height_m", 0.05, "a2-airframe"),
        "tail.volume_ratio": ("geometry.tail_volume_ratio", 0.05, "a2-airframe"),
        "rudder.area": ("geometry.control_surface_scale", 0.05, "a2-airframe"),
        # W10: süpürme açısı keşif hedefi.
        "wing.sweep": ("geometry.sweep_deg", 0.04, "a2-airframe"),
    }

    for target, (field_path, step, owner) in applied.items():
        spec = ACTION_TARGET_MAP[target]
        assert spec.field_path == field_path, target
        assert spec.step_fraction == pytest.approx(step), target
        assert spec.owner == owner, target

    assert ACTION_TARGET_MAP["payload.margin_kg"].owner == "a2-a1-budget"
    assert ACTION_TARGET_MAP["payload.margin_kg"].field_path is None
    assert ACTION_TARGET_MAP["yaw_pid.kp"].owner == "a5-autopilot"
    assert ACTION_TARGET_MAP["engine_out.glide_profile"].owner == "a3-mission"


# ------------------------------------------------------------------ apply_actions


def test_apply_actions_tailstrike_chain_applies_and_skips() -> None:
    """Tailstrike kanıt senaryosu: gear +%4.5 clamp'siz, wing +%3, payload skip."""
    actions = recommend({"root_causes": ["tailstrike_high_weight"]})
    assert [(a.target_param, a.weight) for a in actions] == [
        ("landing_gear.height", 0.90),
        ("wing.area", 0.60),
        ("payload.margin_kg", 0.40),
    ]

    example = AircraftDefinition.example()
    result = apply_actions(example, actions)

    assert len(result.applied) == 2
    assert len(result.clamped) == 0  # +%4.5 kutuya (1.2-2.6) çarpmaz
    assert len(result.skipped) == 1

    gear, wing = result.applied
    assert gear.field_path == "geometry.gear_height_m"
    assert gear.signed_step == pytest.approx(0.9 * 0.05)
    assert gear.before == pytest.approx(2.05)
    assert gear.after == pytest.approx(2.05 * 1.045)
    assert wing.field_path == "geometry.wing_area_m2"
    assert wing.after == pytest.approx(27.87 * (1.0 + 0.6 * 0.02))

    (skip,) = result.skipped
    assert skip.target_param == "payload.margin_kg"
    assert "payload marjı" in skip.reason  # sözleşme alanı bekliyor
    assert result.definition.geometry.gear_height_m == pytest.approx(2.05 * 1.045)


def test_apply_actions_clamps_excessive_step_at_box_bound() -> None:
    """Aşırı adım kutu sınırına kırpılır: istenen/uygulanan/sınır raporlanır."""
    example = AircraftDefinition.example()
    near_top = replace(example, geometry=replace(example.geometry, gear_height_m=2.5))

    result = apply_actions(near_top, [_action("landing_gear.height", weight=1.0)])

    assert result.applied == () and result.skipped == ()
    (clamped,) = result.clamped
    assert clamped.before == pytest.approx(2.5)
    assert clamped.requested == pytest.approx(2.5 * 1.05)  # 2.625 > 2.6
    assert clamped.applied == pytest.approx(2.6)  # DEFAULT_LIMIT_BOX üst sınırı
    assert clamped.bound == "high"
    assert result.definition.geometry.gear_height_m == pytest.approx(2.6)


def test_apply_actions_never_mutates_input_definition() -> None:
    """Girdi tanım frozen koruması: uygulama sonrası birebir aynı kalır."""
    example = AircraftDefinition.example()
    before = _snapshot(example)

    result = apply_actions(
        example,
        [
            _action("landing_gear.height"),
            _action("wing.area", weight=0.6),
            _action("tail.volume_ratio"),
        ],
    )

    assert _snapshot(example) == before  # girdi mutasyona uğramaz
    assert result.definition is not example
    assert result.definition.geometry is not example.geometry
    assert result.definition.geometry.gear_height_m == pytest.approx(2.05 * 1.045)
    assert example.geometry.gear_height_m == pytest.approx(2.05)


def test_apply_actions_skips_foreign_types_with_ownership_reasons() -> None:
    """AUTOPILOT_*/MISSION_PROFILE sahiplik dışıdır: gerekçeyle skip, gövde dokunulmaz."""
    example = AircraftDefinition.example()
    actions = [
        _action("yaw_pid.kp", ActionType.AUTOPILOT_GAIN),
        _action("engine_out.recovery_block", ActionType.AUTOPILOT_STRUCTURE),
        _action("approach.speed_margin_kt", ActionType.MISSION_PROFILE),
    ]

    result = apply_actions(example, actions)

    assert result.applied == () and result.clamped == ()
    assert [s.target_param for s in result.skipped] == [
        "yaw_pid.kp",
        "engine_out.recovery_block",
        "approach.speed_margin_kt",
    ]
    assert [s.reason for s in result.skipped] == [
        "otopilot kazancı A5 (PX4 ikizi) sahipliğindedir",
        "otopilot yapısı A5 (PX4 ikizi) sahipliğindedir",
        "görev profili A3 üretir, A1 onaylar",
    ]
    assert result.definition == example  # gövdeye dokunulmadı


def test_apply_actions_skips_unknown_target_without_silent_loss() -> None:
    """Haritada kayıtsız hedef sessiz kayıp olmaz: skip + gerekçe."""
    result = apply_actions(
        AircraftDefinition.example(),
        [_action("nacelle.length")],
    )

    assert result.applied == ()
    (skip,) = result.skipped
    assert skip.target_param == "nacelle.length"
    assert "bilinmeyen hedef" in skip.reason
    assert "ACTION_TARGET_MAP" in skip.reason


def test_apply_actions_rejects_invalid_weights_and_inputs() -> None:
    """Ağırlık (0, 1] dışı ValueError; tip ihlalleri TypeError."""
    example = AircraftDefinition.example()

    with pytest.raises(ValueError, match="ağırlık"):
        apply_actions(example, [_action("wing.area", weight=0.0)])
    with pytest.raises(ValueError, match="ağırlık"):
        apply_actions(example, [_action("wing.area", weight=1.5)])
    with pytest.raises(TypeError, match="EvolutionAction"):
        apply_actions(example, ["wing.area"])  # type: ignore[list-item]
    with pytest.raises(TypeError, match="liste/demet"):
        apply_actions(example, "wing.area")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="AircraftDefinition"):
        apply_actions(42, [_action("wing.area")])  # type: ignore[arg-type]


def test_apply_actions_accepts_dict_input_and_keeps_identity() -> None:
    """Şema sözlüğü girdi kabul edilir; kimlik alanları (id/generation) korunur."""
    example = AircraftDefinition.example()

    result = apply_actions(
        example.to_dict(),
        [_action("landing_gear.height"), _action("wing.area", weight=0.6)],
    )

    assert result.definition.aircraft_id == "jet_f16class_g000"
    assert result.definition.generation == 0
    assert len(result.applied) == 2


# ----------------------------------------------------------------- coverage_table


def test_coverage_table_lists_full_scope_with_statuses() -> None:
    """A7 tablosundaki tüm satırlar: 7 apply (4 alan + 1 gradyan + ...) / 1 pending."""
    rows = coverage_table()
    total_actions = sum(len(row) for row in ACTION_TABLE.values())

    assert len(rows) == total_actions
    counts = Counter(row["status"] for row in rows)
    assert counts["apply"] == 7
    assert counts["pending"] == 1
    assert counts["foreign"] == total_actions - 8

    apply_rows = [row for row in rows if row["status"] == "apply"]
    assert all(row["owner"] == "a2-airframe" for row in apply_rows)
    field_rows = [row for row in apply_rows if str(row["detail"]).startswith("geometry.")]
    gradient_rows = [row for row in apply_rows if not str(row["detail"]).startswith("geometry.")]
    assert {row["target_param"] for row in field_rows} == {
        "wing.area",
        "landing_gear.height",
        "tail.volume_ratio",
        "rudder.area",
    }
    # W9-B2: wing.structural_margin artık canlı — gradyan bacağı yoluyla.
    assert {row["target_param"] for row in gradient_rows} == {"wing.structural_margin"}
    assert all("gradyan" in str(row["detail"]) for row in gradient_rows)
    assert all("impose_structural=True" in str(row["detail"]) for row in gradient_rows)

    pending = [row for row in rows if row["status"] == "pending"]
    assert {row["target_param"] for row in pending} == {"payload.margin_kg"}
    assert pending[0]["owner"] == "a2-a1-budget"

    foreign = [row for row in rows if row["status"] == "foreign"]
    assert {row["owner"] for row in foreign} == {"a5-autopilot", "a3-mission"}


def test_apply_actions_wing_sweep_step_and_clamp() -> None:
    """W10: wing.sweep → geometry.sweep_deg; ±%4 adım, 0–45° kutusuna kırpılır."""
    example = AircraftDefinition.example()

    up = apply_actions(example, [_action("wing.sweep", weight=0.5)])
    assert up.skipped == () and up.clamped == ()
    (applied,) = up.applied
    assert applied.field_path == "geometry.sweep_deg"
    assert applied.signed_step == pytest.approx(0.5 * 0.04)
    assert applied.after == pytest.approx(40.0 * 1.02)
    assert up.definition.geometry.sweep_deg == pytest.approx(40.8)

    down = apply_actions(
        example, [_action("wing.sweep", direction=Direction.DECREASE, weight=1.0)]
    )
    assert down.definition.geometry.sweep_deg == pytest.approx(40.0 * 0.96)

    # Üst sınır 45°: yüksek ağırlıkla istenen değer kırpılır ve raporlanır.
    high = replace(example, geometry=replace(example.geometry, sweep_deg=44.0))
    clamped = apply_actions(high, [_action("wing.sweep", weight=1.0)])
    (record,) = clamped.clamped
    assert record.requested == pytest.approx(44.0 * 1.04)
    assert record.applied == pytest.approx(45.0)
    assert record.bound == "high"
    assert clamped.definition.geometry.sweep_deg == pytest.approx(45.0)


def test_limit_box_is_the_single_default_source() -> None:
    """apply_actions kutu vermeden DEFAULT_LIMIT_BOX'u kullanır (karar 15)."""
    assert DEFAULT_LIMIT_BOX.gear_height_m == (1.2, 2.6)
    assert DEFAULT_LIMIT_BOX.wingspan_m == (8.0, 20.0)  # W10: 14→20 m
    assert DEFAULT_LIMIT_BOX.sweep_deg == (0.0, 45.0)
    assert DEFAULT_LIMIT_BOX.field_names() == (
        "wingspan_m",
        "wing_area_m2",
        "sweep_deg",
        "tail_volume_ratio",
        "gear_height_m",
        "cg_fraction",
        "control_surface_scale",
    )
