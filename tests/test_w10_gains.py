"""W10-GAINS: 25 kazanç eşlemesi, toplamsal init, 140 kt kırpma, keşif rotasyonu.

Kapsam:

* ``GAIN_TARGET_MAP`` → ``DEFAULT_GAINS`` 25 çekirdek kazancın tamamı eşli;
  her anahtar ``px4_twin/controller.py`` içinde ``_gain("<anahtar>")`` ile
  okunur (kaynak regex taraması) ve her kazanç hedefi ``ACTION_TABLE``'da
  en az bir ``AUTOPILOT_GAIN`` satırı taşır.
* Toplamsal iki kazanç (``pitch_att_pid.ki`` → ``fw_pitch_att_ki``,
  ``yaw_pid.ki`` → ``fw_yaw_rate_ki``; varsayılan 0): adım = yön × ağırlık ×
  0.02 × step_scale; 0'dan açılır, taban 0.0'ın altına inmez, ``step_scale``
  [0.25, 4.0] bandı yine uygulanır.
* ``fw.approach_speed_kt`` tabanı 140 kt (controller ``_VC_SPEED_FLOOR_KT``):
  sonuç <140 → 140'a kırpılır (``clamped=True``, ``requested_after``/``note``);
  140'tayken DECREASE → ``skipped`` "tabanda (140 kt)".
* ``flare.speed_law_block`` ``ACTION_TABLE``'dan çıktı (artık önerilmiyor);
  ``GAIN_TARGET_MAP``'te geriye uyum kaydı kalır (eski tanımlarda blok
  ekleme/mevcut blok skip'i aynı).
* Zıt etkin-parametre çifti (``approach.speed_margin_kt`` INCREASE +
  ``profile.approach_speed`` DECREASE) birlikte gelirse ikisi de elenir.
* Keşif rotasyonu (``metrics.strategy.exploration_actions``): W10 tohumlu
  splitmix64 tur rotasyonu (22 hedef), determinist, ilk 60 slotta ≥12 (gerçekte
  22) farklı hedef, 36-slot sabit periyodu kırık.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from airframe.evolve import ACTION_TARGET_MAP
from metrics.actions import (
    ACTION_TABLE,
    ActionType,
    Direction,
    EvolutionAction,
    _drop_conflicting_effective_targets,
    recommend,
)
from metrics.engine import (
    RCA_APPROACH_ENERGY_EXCESS,
    RCA_FLARE_SPEED_LAW,
    RCA_SHEAR_ENERGY_MGMT,
    RCA_WIND_SHEAR_ENERGY_MGMT,
)
from metrics.strategy import (
    EXPLORATION_CAUSE,
    EXPLORATION_POOL,
    EXPLORATION_WEIGHTS,
    exploration_actions,
)
from px4_twin import controller as controller_module
from px4_twin.controller import DEFAULT_GAINS
from px4_twin.evolve import (
    GAIN_ADDITIVE_STEP_FRACTION,
    GAIN_MIN_FLOOR_FRACTION,
    GAIN_TARGET_MAP,
    apply_gain_actions,
    coverage_table,
)

#: Görev listesindeki 25 çekirdek kazanç anahtarı (DEFAULT_GAINS tabanı).
_CORE_25: frozenset[str] = frozenset(
    {
        "fw_pitch_alt_kp",
        "fw_pitch_vs_kp",
        "fw_pitch_att_kp",
        "fw_pitch_att_ki",
        "fw_pitch_rate_kp",
        "fw_roll_att_kp",
        "fw_roll_att_ki",
        "fw_roll_rate_kp",
        "fw_roll_head_kp",
        "fw_roll_head_ki",
        "fw_roll_xtk_kp",
        "fw_roll_xtk_ki",
        "fw_roll_xtk_kd",
        "fw_yaw_head_kp",
        "fw_yaw_rate_kp",
        "fw_yaw_rate_ki",
        "steer_kp",
        "steer_kd",
        "steer_ki",
        "steer_kcross",
        "steer_kcross_ki",
        "fw_throttle_kp",
        "fw_throttle_ki",
        "fw_approach_speed_kt",
        "speedbrake_kp",
    }
)

#: W10'da eklenen 19 hedef → anahtar (DEFAULT_GAINS'ten doğrulanır).
_NEW_19: dict[str, str] = {
    "pitch_alt_pid.kp": "fw_pitch_alt_kp",
    "pitch_att_pid.kp": "fw_pitch_att_kp",
    "pitch_att_pid.ki": "fw_pitch_att_ki",
    "pitch_rate_pid.kp": "fw_pitch_rate_kp",
    "roll_att_pid.kp": "fw_roll_att_kp",
    "roll_att_pid.ki": "fw_roll_att_ki",
    "heading_pid.ki": "fw_roll_head_ki",
    "xtk_pid.kp": "fw_roll_xtk_kp",
    "xtk_pid.ki": "fw_roll_xtk_ki",
    "xtk_pid.kd": "fw_roll_xtk_kd",
    "yaw_head_pid.kp": "fw_yaw_head_kp",
    "yaw_pid.ki": "fw_yaw_rate_ki",
    "throttle_pid.ki": "fw_throttle_ki",
    "steer_pid.kp": "steer_kp",
    "steer_pid.kd": "steer_kd",
    "steer_pid.ki": "steer_ki",
    "steer.kcross": "steer_kcross",
    "steer.kcross_ki": "steer_kcross_ki",
    "speedbrake_pid.kp": "speedbrake_kp",
}

#: Toplamsal (varsayılanı 0) iki kazanç.
_ADDITIVE: dict[str, str] = {
    "pitch_att_pid.ki": "fw_pitch_att_ki",
    "yaw_pid.ki": "fw_yaw_rate_ki",
}


def _action(
    target: str,
    direction: Direction = Direction.INCREASE,
    weight: float = 0.9,
    atype: ActionType = ActionType.AUTOPILOT_GAIN,
) -> EvolutionAction:
    """Test aksiyonu kurar (EvolutionAction frozen sözleşmesi)."""
    return EvolutionAction(
        action_type=atype,
        target_param=target,
        direction=direction,
        weight=weight,
        rationale="W10 test gerekçesi",
        source_cause="test",
    )


def _base(gains: dict[str, float] | None = None, blocks: list[str] | None = None) -> dict:
    """Minimal geçerli autopilot_def sözleşmesi (girdi mutasyonu testlere kapalı)."""
    return {
        "name": "w10-test",
        "generation": 0,
        "family": "px4_param",
        "source": "twin",
        "gains": dict(gains or {}),
        "structure": {"blocks": list(blocks if blocks is not None else ["position_ctrl"])},
    }


# ------------------------------------------------- 1) 25 kazanç eşlemesi + okuma


def test_all_core_gains_are_mapped_owner_and_action_table_covered() -> None:
    """25 çekirdek DEFAULT_GAINS anahtarı GAIN_TARGET_MAP'te (19'u yeni)."""
    mapped = {
        target: spec.gain_key
        for target, spec in GAIN_TARGET_MAP.items()
        if spec.gain_key is not None
    }
    assert len(mapped) == 25
    assert len(set(mapped.values())) == 25
    assert set(mapped.values()) == _CORE_25
    assert _CORE_25 <= set(DEFAULT_GAINS)
    assert len(_NEW_19) == 19
    for target, key in _NEW_19.items():
        assert mapped[target] == key
        assert key in DEFAULT_GAINS
        spec = GAIN_TARGET_MAP[target]
        assert spec.owner == "a5-autopilot"
        assert spec.structural_block is None
        assert spec.mode in {"multiplicative", "additive"}
    # Map'teki her kazanç hedefi ACTION_TABLE'da AUTOPILOT_GAIN satırı taşır.
    table_targets = {
        action.target_param
        for row in ACTION_TABLE.values()
        for action in row
        if action.action_type is ActionType.AUTOPILOT_GAIN
    }
    assert set(mapped) <= table_targets


def test_all_25_mapped_gain_keys_are_read_by_controller_gain_regex() -> None:
    """Controller kaynağı ``_gain("<anahtar>")`` regex'i 25 hedefin tamamını kapsar."""
    source = Path(controller_module.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r'_gain\(\s*"([^"]+)"\s*\)', source))
    mapped = {
        spec.gain_key
        for spec in GAIN_TARGET_MAP.values()
        if spec.gain_key is not None
    }
    assert mapped == _CORE_25
    missing = mapped - used
    assert not missing, f"controller'da _gain ile okunmayan eşli kazançlar: {sorted(missing)}"
    # Yeni 19'dan örnekler (sesli kanıt).
    for key in ("fw_pitch_att_kp", "fw_pitch_rate_kp", "fw_throttle_ki", "steer_kd"):
        assert key in used


def test_new_gain_targets_in_action_table_weights_and_types() -> None:
    """19 yeni hedef tabloda AUTOPILOT_GAIN + INCREASE; ağırlık 0.4-0.9."""
    rows = [
        (label, action)
        for label, actions in ACTION_TABLE.items()
        for action in actions
        if action.target_param in _NEW_19
    ]
    assert {action.target_param for _, action in rows} == set(_NEW_19)
    for label, action in rows:
        assert action.action_type is ActionType.AUTOPILOT_GAIN, action.target_param
        assert action.direction is Direction.INCREASE, action.target_param
        assert 0.4 <= action.weight <= 0.9, (action.target_param, action.weight)
        assert action.source_cause == label
    # Tüm tablo ağırlıkları 0.4-0.9 bandında (mevcut 11 RCA satırı dâhil).
    for actions in ACTION_TABLE.values():
        for action in actions:
            assert 0.4 <= action.weight <= 0.9


# ------------------------------------------------------------- 2) toplamsal mod


def test_additive_gains_open_from_zero_with_absolute_step() -> None:
    """Sıfır varsayılanlı iki kazanç toplamsal: 0 + yön×w×0.02×step_scale."""
    for target, gain_key in _ADDITIVE.items():
        spec = GAIN_TARGET_MAP[target]
        assert spec.mode == "additive"
        assert spec.min_value == pytest.approx(0.0)
        assert DEFAULT_GAINS[gain_key] == pytest.approx(0.0)
        assert GAIN_ADDITIVE_STEP_FRACTION == pytest.approx(0.02)

        result = apply_gain_actions(
            _base(), [_action(target, weight=0.5)], step_scale=2.0
        )
        (gain,) = result.applied_gains
        assert gain.mode == "additive"
        assert gain.from_default is True
        assert gain.before == pytest.approx(0.0)
        assert gain.signed_step == pytest.approx(0.5 * 0.02 * 2.0)
        assert gain.after == pytest.approx(0.02)
        assert gain.clamped is False
        assert gain.requested_after is None
        assert result.definition["gains"][gain_key] == pytest.approx(0.02)

        # [0.25, 4.0] step_scale bandı toplamsal yolda da zorunlu.
        with pytest.raises(ValueError, match="step_scale"):
            apply_gain_actions(_base(), [_action(target)], step_scale=0.2)
        maxed = apply_gain_actions(_base(), [_action(target, weight=1.0)], step_scale=4.0)
        assert maxed.applied_gains[0].signed_step == pytest.approx(0.08)

        # Mevcut pozitif değerden iki yön de mutlak adımla.
        existing = _base(gains={gain_key: 0.05})
        down = apply_gain_actions(
            existing,
            [_action(target, direction=Direction.DECREASE, weight=0.5)],
        )
        (down_gain,) = down.applied_gains
        assert down_gain.from_default is False
        assert down_gain.signed_step == pytest.approx(-0.01)
        assert down_gain.after == pytest.approx(0.04)
        assert down_gain.clamped is False


def test_additive_gain_floor_zero_and_negative_contract_skip() -> None:
    """Toplamsal kazanç: 0'da DECREASE tabanda skip; sıfır altına kırpma; negatif skip."""
    for target, gain_key in _ADDITIVE.items():
        # Varsayılan/0 tabanında azaltma → skipped ("tabanda (0)").
        at_zero = apply_gain_actions(
            _base(gains={gain_key: 0.0}),
            [_action(target, direction=Direction.DECREASE, weight=0.9)],
        )
        assert at_zero.applied_gains == ()
        (skip,) = at_zero.skipped
        assert skip.target_param == target
        assert "tabanda (0)" in skip.reason
        assert at_zero.definition["gains"][gain_key] == pytest.approx(0.0)

        # Küçük pozitif değerden büyük azaltma: negatife düşmez, 0'a kırpılır.
        clamped = apply_gain_actions(
            _base(gains={gain_key: 0.01}),
            [_action(target, direction=Direction.DECREASE, weight=1.0)],
            step_scale=4.0,
        )
        (record,) = clamped.applied_gains
        assert record.clamped is True
        assert record.requested_after == pytest.approx(0.01 - 0.08)
        assert record.after == pytest.approx(0.0)
        assert "taban 0" in record.note
        assert clamped.definition["gains"][gain_key] == pytest.approx(0.0)

        # Negatif sözleşme değeri toplamsal adımla iyileştirilemez → skip.
        broken = apply_gain_actions(
            _base(gains={gain_key: -0.02}),
            [_action(target, weight=0.5)],
        )
        assert broken.applied_gains == ()
        (neg_skip,) = broken.skipped
        assert "negatif" in neg_skip.reason
        assert broken.definition["gains"][gain_key] == pytest.approx(-0.02)


# -------------------------------------------------------- 3) 140 kt kırpma/skip


def test_fw_approach_speed_floor_140_clamps_and_skips() -> None:
    """fw.approach_speed_kt: <140 → 140'a kırpılır; 140'ta DECREASE → skipped."""
    spec = GAIN_TARGET_MAP["fw.approach_speed_kt"]
    assert spec.mode == "multiplicative"
    assert spec.min_value == pytest.approx(140.0)
    assert spec.min_value == pytest.approx(controller_module._VC_SPEED_FLOOR_KT)
    assert DEFAULT_GAINS["fw_approach_speed_kt"] == pytest.approx(150.0)

    # 150 × (1 − 0.09) = 136.5 < 140 → 140'a kırpıldı.
    clamped = apply_gain_actions(
        _base(), [_action("fw.approach_speed_kt", Direction.DECREASE, 0.9)]
    )
    (record,) = clamped.applied_gains
    assert record.clamped is True
    assert record.before == pytest.approx(150.0)
    assert record.signed_step == pytest.approx(-0.09)
    assert record.requested_after == pytest.approx(136.5)
    assert record.after == pytest.approx(140.0)
    assert "kırpıldı" in record.note and "140" in record.note
    assert clamped.definition["gains"]["fw_approach_speed_kt"] == pytest.approx(140.0)

    # 145 × (1 − 0.04) = 139.2 < 140 → yine 140'a kırpılır.
    small = apply_gain_actions(
        _base(gains={"fw_approach_speed_kt": 145.0}),
        [_action("fw.approach_speed_kt", Direction.DECREASE, 0.4)],
    )
    (record2,) = small.applied_gains
    assert record2.clamped is True
    assert record2.requested_after == pytest.approx(139.2)
    assert record2.after == pytest.approx(140.0)

    # 150 × (1 − 0.04) = 144 ≥ 140 → kırpma yok.
    free = apply_gain_actions(
        _base(), [_action("fw.approach_speed_kt", Direction.DECREASE, 0.4)]
    )
    (record3,) = free.applied_gains
    assert record3.clamped is False
    assert record3.requested_after is None
    assert record3.after == pytest.approx(144.0)

    # 140'ta DECREASE → skipped "tabanda (140 kt)"; tanım 140'ta kalır.
    floor = apply_gain_actions(
        _base(gains={"fw_approach_speed_kt": 140.0}),
        [_action("fw.approach_speed_kt", Direction.DECREASE, 0.9)],
    )
    assert floor.applied_gains == ()
    (skip,) = floor.skipped
    assert "tabanda (140 kt)" in skip.reason
    assert floor.definition["gains"]["fw_approach_speed_kt"] == pytest.approx(140.0)

    # Taban 140'ta INCREASE serbest: 140 × 1.09 = 152.6.
    up = apply_gain_actions(
        _base(gains={"fw_approach_speed_kt": 140.0}),
        [_action("fw.approach_speed_kt", Direction.INCREASE, 0.9)],
    )
    (up_record,) = up.applied_gains
    assert up_record.clamped is False
    assert up_record.after == pytest.approx(140.0 * 1.09)


def test_other_gains_have_safe_positive_floor_and_clamp_record() -> None:
    """Diğer çarpımsal kazançlar varsayılan×0.25 tabanlı; kırpma applied'da görünür."""
    assert GAIN_MIN_FLOOR_FRACTION == pytest.approx(0.25)
    for target, spec in GAIN_TARGET_MAP.items():
        if spec.gain_key is None:
            continue
        assert spec.min_value is not None, target
        if spec.gain_key == "fw_approach_speed_kt":
            assert spec.min_value == pytest.approx(140.0)
        elif spec.mode == "additive":
            assert spec.min_value == pytest.approx(0.0)
        else:
            assert spec.min_value == pytest.approx(
                DEFAULT_GAINS[spec.gain_key] * GAIN_MIN_FLOOR_FRACTION
            )
            assert spec.min_value > 0.0

    # heading_pid.kp → fw_roll_head_kp (varsayılan 1.0, taban 0.25):
    floor = GAIN_TARGET_MAP["heading_pid.kp"].min_value
    assert floor == pytest.approx(0.25)
    near = apply_gain_actions(
        _base(gains={"fw_roll_head_kp": 0.26}),
        [_action("heading_pid.kp", Direction.DECREASE, 0.9)],
    )
    (record,) = near.applied_gains
    assert record.clamped is True
    assert record.requested_after == pytest.approx(0.26 * 0.91)
    assert record.after == pytest.approx(0.25)
    assert "taban 0.25" in record.note

    # Tabanın tam üstünde azaltma → skipped, tanım 0.25'te kalır.
    at_floor = apply_gain_actions(
        _base(gains={"fw_roll_head_kp": 0.25}),
        [_action("heading_pid.kp", Direction.DECREASE, 0.9)],
    )
    assert at_floor.applied_gains == ()
    (skip,) = at_floor.skipped
    assert "tabanda (0.25)" in skip.reason
    assert at_floor.definition["gains"]["fw_roll_head_kp"] == pytest.approx(0.25)


# ------------------------------------------- 4) flare.speed_law_block çıkarıldı


def test_flare_speed_law_block_not_recommended_but_backward_compatible() -> None:
    """flare.speed_law_block ACTION_TABLE'dan çıktı; harita kaydı geriye uyum."""
    table_targets = {
        action.target_param for row in ACTION_TABLE.values() for action in row
    }
    assert "flare.speed_law_block" not in table_targets
    actions = recommend({"root_causes": [RCA_FLARE_SPEED_LAW]})
    targets = [action.target_param for action in actions]
    assert targets[0] == "fw.approach_speed_kt"
    assert set(targets) == {
        "fw.approach_speed_kt",
        "pitch_att_pid.kp",
        "pitch_rate_pid.kp",
        "pitch_att_pid.ki",
    }
    assert actions[0].action_type is ActionType.AUTOPILOT_GAIN
    assert actions[0].direction is Direction.DECREASE
    assert actions[0].weight == pytest.approx(0.90)
    assert not any(action.action_type is ActionType.AUTOPILOT_STRUCTURE for action in actions)
    assert all(
        action.target_param != "flare.speed_law_block" for action in actions
    )
    rows = coverage_table()
    assert all(
        row["target_param"] != "flare.speed_law_block" for row in rows
    )
    assert {row["target_param"] for row in rows if row["status"] == "apply"} >= {
        "fw.approach_speed_kt"
    }

    # GAIN_TARGET_MAP kaydı duruyor: eski autopilot_def'lerde blok ekleme/skip.
    spec = GAIN_TARGET_MAP["flare.speed_law_block"]
    assert spec.gain_key is None
    assert spec.structural_block == "flare_speed_law_guidance"
    block_action = _action(
        "flare.speed_law_block",
        Direction.INCREASE,
        0.6,
        ActionType.AUTOPILOT_STRUCTURE,
    )
    added = apply_gain_actions(_base(), [block_action])
    assert [block.block for block in added.applied_blocks] == ["flare_speed_law_guidance"]
    existing = apply_gain_actions(
        _base(blocks=["position_ctrl", "flare_speed_law_guidance"]),
        [block_action],
    )
    assert existing.applied_blocks == ()
    (skip,) = existing.skipped
    assert skip.target_param == "flare.speed_law_block"
    assert "blok zaten mevcut" in skip.reason
    assert existing.definition["structure"]["blocks"] == [
        "position_ctrl",
        "flare_speed_law_guidance",
    ]


# ------------------------------------- 5) zıt etkin-parametre çiftini eleme


def test_opposite_effective_speed_actions_are_both_dropped() -> None:
    """approach.speed_margin_kt (+) ile profile.approach_speed (−) birlikte → ikisi de yok."""
    wind = recommend({"root_causes": [RCA_WIND_SHEAR_ENERGY_MGMT]})
    wind_targets = {action.target_param for action in wind}
    assert "approach.speed_margin_kt" in wind_targets
    assert "profile.approach_speed" not in wind_targets

    excess = recommend({"root_causes": [RCA_APPROACH_ENERGY_EXCESS]})
    excess_targets = {action.target_param for action in excess}
    assert "profile.approach_speed" in excess_targets
    assert "approach.speed_margin_kt" not in excess_targets

    both = recommend(
        {"root_causes": [RCA_WIND_SHEAR_ENERGY_MGMT, RCA_APPROACH_ENERGY_EXCESS]}
    )
    both_targets = {action.target_param for action in both}
    assert "approach.speed_margin_kt" not in both_targets
    assert "profile.approach_speed" not in both_targets
    # Diğer aksiyonlar korunur (net 0 üreten çift dışında her şey yerinde).
    assert {"throttle_pid.kp", "throttle_pid.ki", "speedbrake_pid.kp"} <= both_targets
    assert {"wing.area", "pitch_alt_pid.kp", "pitch_att_pid.ki"} <= both_targets

    # wind_shear (+) + shear_energy_mgmt (profile.approach_speed −) → ikisi de elenir.
    mixed = recommend(
        {"root_causes": [RCA_WIND_SHEAR_ENERGY_MGMT, RCA_SHEAR_ENERGY_MGMT]}
    )
    mixed_targets = {action.target_param for action in mixed}
    assert "approach.speed_margin_kt" not in mixed_targets
    assert "profile.approach_speed" not in mixed_targets
    assert "wing.structural_margin" in mixed_targets

    # Kural yalnız ZIT yönlü çifti eler; aynı yönlü çift korunur.
    same = [
        _action("approach.speed_margin_kt", Direction.INCREASE, 0.5,
                ActionType.MISSION_PROFILE),
        _action("profile.approach_speed", Direction.INCREASE, 0.5,
                ActionType.MISSION_PROFILE),
    ]
    assert _drop_conflicting_effective_targets(same) == same


# --------------------------------------------- 6) keşif rotasyonu (W10)


def test_exploration_rotation_deterministic_diverse_and_nonperiodic() -> None:
    """22 hedefli tohumlu tur rotasyonu: determinist, çeşitli, 36-periyodu kırık."""
    assert len(EXPLORATION_POOL) == 22
    assert EXPLORATION_WEIGHTS == (0.35, 0.55, 0.75)
    assert exploration_actions(-1) == ()

    def _triple(action: EvolutionAction) -> tuple[str, Direction, float]:
        return (action.target_param, action.direction, action.weight)

    first = [_triple(exploration_actions(slot)[0]) for slot in range(60)]
    second = [_triple(exploration_actions(slot)[0]) for slot in range(60)]
    assert first == second  # determinizm (rastgelelik yok)
    # İlk 60 slotta hedef çeşitliliği yüksek: 22/22 hedef, istenen taban ≥12.
    target_count = len({item[0] for item in first})
    assert target_count == 22
    assert target_count >= 12
    # Tekrar düşük: 60 slotun en az 50'si farklı (hedef, yön, ağırlık) üçlüsü.
    assert len(set(first)) >= 50
    # 36-slot sabit periyodu kırık: 0..23 ve 36..59 çiftlerinin hiçbiri eşit değil.
    assert any(first[slot] != first[slot + 36] for slot in range(24))
    assert all(first[slot] != first[slot + 36] for slot in range(24))
    window_36 = [exploration_actions(slot)[0] for slot in range(36)]
    assert len({_triple(action) for action in window_36}) >= 30

    # Havuzdaki her hedef gerçek bir runtime karşılığına sahip; türler eşleşir.
    pool_map = {target: (atype, rationale) for atype, target, rationale in EXPLORATION_POOL}
    assert len(pool_map) == 22
    for slot in range(60):
        action = exploration_actions(slot)[0]
        assert action.source_cause == EXPLORATION_CAUSE
        assert action.weight in EXPLORATION_WEIGHTS
        assert action.direction in {Direction.INCREASE, Direction.DECREASE}
        atype, rationale = pool_map[action.target_param]
        assert action.action_type is atype
        assert rationale in action.rationale
        if atype is ActionType.AUTOPILOT_GAIN:
            spec = GAIN_TARGET_MAP[action.target_param]
            assert spec.gain_key in DEFAULT_GAINS
        else:
            assert action.target_param in ACTION_TARGET_MAP

    # existing_targets: çakışan hedef atlanır, hepsi doluysa keşif yok.
    slot0 = exploration_actions(0)[0].target_param
    skipped = exploration_actions(0, [slot0])[0]
    assert skipped.target_param != slot0
    every = [entry[1] for entry in EXPLORATION_POOL]
    assert exploration_actions(0, every) == ()
    with pytest.raises(TypeError):
        exploration_actions(True)  # type: ignore[arg-type]
