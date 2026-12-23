"""Otopilot evrim uygulayıcı testleri (A10 QA & Entegrasyon — gece katmanı A5).

``px4_twin/evolve.py`` jsbsim'siz sınanır (uygulayıcı sözleşme işleyicidir):

* ``GAIN_TARGET_MAP``: A7 otopilot/görev hedeflerinin tam kapsamı (W10: 31
  kayıt); 25 kazanç hedefi GERÇEK ``DEFAULT_GAINS`` anahtarlarına eşlenir,
  3 yapı hedefi blok adıdır (``flare.speed_law_block`` tabloda yok, haritada
  geriye uyum kaydı), 3 görev hedefi A3/A1 skip'idir
* ``apply_gain_actions``: kazanç adımı ±%10·ağırlık (0.90 → ±%9), eksik
  anahtar ``DEFAULT_GAINS``'ten malzelenir (``from_default=True``); 0/negatif
  kazanç skip (toplamsal iki kazanç 0'dan açılır), sonlu olmayan kazanç
  ``ValueError``, pozitiflik değişmezi ``RuntimeError`` ile savunulur;
  ``min_value`` tabanı (ör. ``fw_approach_speed_kt`` 140 kt) kırpar
* yapı blokları: ``structure.blocks``'a ekleme, DECREASE skip, ikinci istek
  idempotent skip; girdi sözleşmesi MUTASYONA UĞRAMAZ
* ``roundtrip_def`` dumanı: birebir gidiş-dönüş + temiz harita + 10 adımlık
  sentetik ``step`` (NaN yok, komutlar aralığında)
"""

from __future__ import annotations

import math
from collections import Counter

import pytest

from metrics.actions import ActionType, Direction, EvolutionAction
from px4_twin.controller import DEFAULT_GAINS
from px4_twin.evolve import (
    GAIN_STEP_FRACTION,
    GAIN_TARGET_MAP,
    apply_gain_actions,
    coverage_table,
    roundtrip_def,
)
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

#: A7 tablosundaki otopilot kazanç/yapı + görev profili hedeflerinin sayısı
#: (W10: 25 kazanç + 3 yapı kaydı [speed_law_block geriye uyum] + 3 görev).
_MAP_TARGETS: int = 31

#: Kazanç hedefi → DEFAULT_GAINS gerçek anahtarı eşlemesi (25 kazanç; W10).
_GAIN_KEY_MAP: dict[str, str] = {
    "roll_pid.kp": "fw_roll_rate_kp",
    "heading_pid.kp": "fw_roll_head_kp",
    "heading_pid.ki": "fw_roll_head_ki",
    "yaw_pid.kp": "fw_yaw_rate_kp",
    "yaw_pid.ki": "fw_yaw_rate_ki",
    "throttle_pid.kp": "fw_throttle_kp",
    "throttle_pid.ki": "fw_throttle_ki",
    "flare_pid.kp": "fw_pitch_vs_kp",
    "fw.approach_speed_kt": "fw_approach_speed_kt",
    "pitch_alt_pid.kp": "fw_pitch_alt_kp",
    "pitch_att_pid.kp": "fw_pitch_att_kp",
    "pitch_att_pid.ki": "fw_pitch_att_ki",
    "pitch_rate_pid.kp": "fw_pitch_rate_kp",
    "roll_att_pid.kp": "fw_roll_att_kp",
    "roll_att_pid.ki": "fw_roll_att_ki",
    "xtk_pid.kp": "fw_roll_xtk_kp",
    "xtk_pid.ki": "fw_roll_xtk_ki",
    "xtk_pid.kd": "fw_roll_xtk_kd",
    "yaw_head_pid.kp": "fw_yaw_head_kp",
    "steer_pid.kp": "steer_kp",
    "steer_pid.kd": "steer_kd",
    "steer_pid.ki": "steer_ki",
    "steer.kcross": "steer_kcross",
    "steer.kcross_ki": "steer_kcross_ki",
    "speedbrake_pid.kp": "speedbrake_kp",
}


def _action(
    target: str,
    atype: ActionType = ActionType.AUTOPILOT_GAIN,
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


def _base() -> dict:
    """Gen-0 taban otopilot tanımının derin kopyası (girdi koruması için)."""
    return {
        **DEFAULT_AUTOPILOT_DEF,
        "gains": dict(DEFAULT_AUTOPILOT_DEF["gains"]),
        "structure": {
            "blocks": list(DEFAULT_AUTOPILOT_DEF["structure"]["blocks"]),
        },
    }


# --------------------------------------------------------------- GAIN_TARGET_MAP


def test_gain_target_map_covers_scope_with_real_default_gain_keys() -> None:
    """31 kayıt (25 kazanç); anahtarlar DEFAULT_GAINS dağarcından; bloklar adlı."""
    assert len(GAIN_TARGET_MAP) == _MAP_TARGETS
    assert len(_GAIN_KEY_MAP) == 25
    assert GAIN_STEP_FRACTION == pytest.approx(0.10)
    mapped = {
        target: spec.gain_key
        for target, spec in GAIN_TARGET_MAP.items()
        if spec.gain_key is not None
    }
    assert mapped == _GAIN_KEY_MAP

    for target, gain_key in _GAIN_KEY_MAP.items():
        spec = GAIN_TARGET_MAP[target]
        assert spec.gain_key == gain_key, target
        assert spec.gain_key in DEFAULT_GAINS, target
        assert spec.owner == "a5-autopilot", target

    assert GAIN_TARGET_MAP["engine_out.recovery_block"].structural_block == (
        "engine_out_recovery_guidance"
    )
    assert GAIN_TARGET_MAP["flare.trigger_altitude_m"].structural_block == (
        "flare_trigger_phase_gate"
    )
    assert GAIN_TARGET_MAP["flare.speed_law_block"].structural_block == (
        "flare_speed_law_guidance"
    )
    for target in (
        "engine_out.glide_profile",
        "approach.speed_margin_kt",
        "profile.approach_speed",
    ):
        assert GAIN_TARGET_MAP[target].owner == "a3-mission"
        assert GAIN_TARGET_MAP[target].gain_key is None


def test_apply_gain_actions_materializes_gain_from_default_with_weighted_step() -> None:
    """Eksik kazanç DEFAULT_GAINS'ten malzelenir: ±%10·weight çarpımsal adım."""
    base = _base()
    # DEFAULT_AUTOPILOT_DEF artık DEFAULT_GAINS'ten türetiliyor; anahtarı kaldır
    # ki malzeme yolu (from_default=True) sınansın.
    base["gains"].pop("fw_roll_rate_kp", None)

    result = apply_gain_actions(base, [_action("roll_pid.kp", weight=0.9)])

    assert len(result.applied_gains) == 1
    (gain,) = result.applied_gains
    assert gain.gain_key == "fw_roll_rate_kp"
    assert gain.before == pytest.approx(DEFAULT_GAINS["fw_roll_rate_kp"])
    assert gain.signed_step == pytest.approx(0.9 * 0.10)
    assert gain.after == pytest.approx(1.0 * 1.09)
    assert gain.from_default is True  # taban tanımda anahtar yoktu → malzendi
    assert result.definition["gains"]["fw_roll_rate_kp"] == pytest.approx(1.09)
    assert "fw_roll_rate_kp" not in base["gains"]  # girdi MUTASYONA UĞRAMAZ


def test_apply_gain_actions_scales_existing_gain_in_both_directions() -> None:
    """Sözleşmede var olan kazanç iki yönde de ±%10·weight ile ölçeklenir."""
    up = apply_gain_actions(
        {**_base(), "gains": {"fw_roll_rate_kp": 2.0}},
        [_action("roll_pid.kp", weight=1.0)],
    )
    (up_gain,) = up.applied_gains
    assert up_gain.from_default is False
    assert up_gain.after == pytest.approx(2.0 * 1.10)

    down = apply_gain_actions(
        {**_base(), "gains": {"fw_roll_rate_kp": 2.0}},
        [_action("roll_pid.kp", direction=Direction.DECREASE, weight=0.5)],
    )
    (down_gain,) = down.applied_gains
    assert down_gain.signed_step == pytest.approx(-0.05)
    assert down_gain.after == pytest.approx(2.0 * 0.95)
    assert down_gain.after > 0.0  # pozitiflik korunur


def test_apply_gain_actions_skips_nonpositive_gains_untouched() -> None:
    """0/negatif kazanç çarpımsal yasa ile iyileştirilemez: skip + dokunulmaz."""
    for broken in (0.0, -1.5):
        base = {**_base(), "gains": {"fw_roll_rate_kp": broken}}

        result = apply_gain_actions(base, [_action("roll_pid.kp")])

        assert result.applied_gains == () and result.applied_blocks == ()
        (skip,) = result.skipped
        assert skip.target_param == "roll_pid.kp"
        assert "pozitif değil" in skip.reason
        assert result.definition["gains"]["fw_roll_rate_kp"] == broken


def test_apply_gain_actions_blocks_idempotent_and_decrease_skip() -> None:
    """Yapı bloğu: ekleme uygulanır; DECREASE ve ikinci istek gerekçeyle skip."""
    first = _action("engine_out.recovery_block", ActionType.AUTOPILOT_STRUCTURE)
    second = _action("engine_out.recovery_block", ActionType.AUTOPILOT_STRUCTURE)
    decrease = _action(
        "engine_out.recovery_block",
        ActionType.AUTOPILOT_STRUCTURE,
        Direction.DECREASE,
    )

    result = apply_gain_actions(_base(), [first, second, decrease])

    assert len(result.applied_blocks) == 1
    (block,) = result.applied_blocks
    assert block.block == "engine_out_recovery_guidance"
    assert result.definition["structure"]["blocks"] == [
        *DEFAULT_AUTOPILOT_DEF["structure"]["blocks"],
        "engine_out_recovery_guidance",
    ]
    assert len(result.skipped) == 2
    assert "blok zaten mevcut" in result.skipped[0].reason  # idempotent uygulama
    assert "Faz 2+" in result.skipped[1].reason  # blok çıkarma bekliyor


def test_apply_gain_actions_skips_foreign_targets_without_touching_input() -> None:
    """Gövde/kütle/görev hedefleri sahiplik gerekçesiyle skip; sözleşme değişmez."""
    base = _base()
    actions = [
        _action("wing.area", ActionType.AIRFRAME_GEOMETRY),
        _action("payload.margin_kg", ActionType.WEIGHT_BUDGET),
        _action("engine_out.glide_profile", ActionType.MISSION_PROFILE),
    ]

    result = apply_gain_actions(base, actions)

    assert result.applied_gains == () and result.applied_blocks == ()
    assert [s.reason for s in result.skipped] == [
        "gövde geometrisi A2 sahipliğindedir (airframe/evolve.py)",
        "kütle bütçesi A2/A1 sahipliğindedir",
        "görev profili A3 üretir, A1 onaylar",
    ]
    assert result.definition["gains"] == base["gains"]
    assert result.definition["structure"] == base["structure"]


def test_apply_gain_actions_rejects_bad_inputs_and_nonfinite_gain() -> None:
    """Tip/ağırlık ihlalleri Türkçe hata; sonlu olmayan kazanç ValueError."""
    with pytest.raises(TypeError, match="PX4Twin"):
        apply_gain_actions(42, [_action("roll_pid.kp")])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="liste/demet"):
        apply_gain_actions(_base(), "roll_pid.kp")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="EvolutionAction"):
        apply_gain_actions(_base(), ["roll_pid.kp"])  # type: ignore[list-item]
    with pytest.raises(ValueError, match="ağırlık"):
        apply_gain_actions(_base(), [_action("roll_pid.kp", weight=0.0)])
    with pytest.raises(ValueError, match="sonlu"):
        apply_gain_actions(
            {**_base(), "gains": {"fw_roll_rate_kp": math.inf}},
            [_action("roll_pid.kp")],
        )


def test_roundtrip_def_smoke_passes_on_evolved_definition() -> None:
    """Evrilmiş sözleşme: birebir gidiş-dönüş + temiz harita + 10 adımlık duman."""
    before = _base()
    actions = [
        _action("roll_pid.kp", weight=0.9),
        _action("yaw_pid.kp", weight=0.4),
        _action(
            "engine_out.recovery_block",
            ActionType.AUTOPILOT_STRUCTURE,
            weight=0.6,
        ),
    ]
    after = apply_gain_actions(before, actions).definition

    report = roundtrip_def(before, after)

    assert report["before_roundtrip"] is True
    assert report["after_roundtrip"] is True
    assert report["mapping_clean"] is True
    assert report["validate_effective_findings"] == []
    assert report["smoke"]["ok"] is True
    assert report["smoke"]["steps"] == 10
    assert report["smoke"]["nan_count"] == 0
    assert report["smoke"]["range_violations"] == []
    assert set(report["gains_delta"]) == {
        "fw_roll_rate_kp",
        "fw_yaw_rate_kp",
    }
    assert report["blocks_added"] == ["engine_out_recovery_guidance"]
    assert report["ok"] is True


def test_coverage_table_reports_autopilot_scope() -> None:
    """57 satır (W10 tablosu): 44 apply (42 kazanç + 2 blok) / 13 foreign."""
    rows = coverage_table()

    assert len(rows) == 57
    assert Counter(row["status"] for row in rows) == {"apply": 44, "foreign": 13}

    apply_rows = [row for row in rows if row["status"] == "apply"]
    assert all(row["owner"] == "a5-autopilot" for row in apply_rows)
    gain_rows = [row for row in apply_rows if "gains." in str(row["detail"])]
    block_rows = [row for row in apply_rows if "structure.blocks" in str(row["detail"])]
    # 25 kazanç hedefinin tablodaki tüm satırları (bazıları birden çok RCA'da).
    assert len(gain_rows) == 42
    assert len({row["target_param"] for row in gain_rows}) == 25
    assert len(block_rows) == 2  # recovery_guidance + flare_trigger (speed_law çıktı)
    assert {row["target_param"] for row in block_rows} == {
        "engine_out.recovery_block",
        "flare.trigger_altitude_m",
    }

    foreign = [row for row in rows if row["status"] == "foreign"]
    mission = [row for row in foreign if row["owner"] == "a3-mission"]
    airframe = [row for row in foreign if row["owner"] == "a2-airframe"]
    assert {row["target_param"] for row in mission} == {
        "engine_out.glide_profile",
        "approach.speed_margin_kt",
        "profile.approach_speed",
    }
    assert {row["target_param"] for row in airframe} == {
        "wing.area",
        "landing_gear.height",
        "tail.volume_ratio",
        "rudder.area",
        "payload.margin_kg",
        "wing.structural_margin",
    }
