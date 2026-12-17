"""f16 FCS ↔ PX4 kanal haritası iş mantığı testleri (A10 QA & Entegrasyon).

``px4_twin/channel_map.py`` modülünün gerçek verisini ve denetleyicisini
sınar (veri: JSBSim master ``aircraft/f16/f16.xml`` 2026-12-17 doğrulaması):

* ``F16_CHANNEL_MAP``: tam 10 kanal, XML bildirim sırası, benzersiz adlar
* ``drivable=False`` kanal seti (TEF/LEF/Hook/Canopy — harici komut yok)
* ``embedded_channels()``: 6 gömülü-yasa kanalı (Risk 1 envanteri)
* ``validate_mapping``: boş tanım → BİLGİ + 6 EKSİK; tam kapsam → boş liste
"""

from __future__ import annotations

import pytest

from px4_twin.channel_map import (
    F16_CHANNEL_MAP,
    ChannelMap,
    FcsRole,
    validate_mapping,
)

#: XML ``<flight_control>`` bildirim sırasındaki 10 kanal (gerçek veri).
EXPECTED_XML_ORDER: tuple[str, ...] = (
    "fcs/tef-pos-norm",
    "fcs/aileron-cmd-norm",
    "fcs/elevator-cmd-norm",
    "fcs/rudder-cmd-norm",
    "fcs/steer-cmd-norm",
    "fcs/lef-pos-norm",
    "fcs/throttle-cmd-norm",
    "fcs/speedbrake-cmd-norm",
    "fcs/hook-pos-norm",
    "fcs/canopy-pos-norm",
)

#: Harici komut özelliği olmayan (otomatik planlanan) 4 kanal.
EXPECTED_NON_DRIVABLE: frozenset[str] = frozenset(
    {
        "fcs/tef-pos-norm",
        "fcs/lef-pos-norm",
        "fcs/hook-pos-norm",
        "fcs/canopy-pos-norm",
    }
)

#: Gömülü yasa taşıyan 6 kanal (Risk 1: ikiz bu eksenlere kazanç ÜRETMEZ).
EXPECTED_EMBEDDED: frozenset[str] = frozenset(
    {
        "fcs/tef-pos-norm",
        "fcs/aileron-cmd-norm",
        "fcs/elevator-cmd-norm",
        "fcs/rudder-cmd-norm",
        "fcs/lef-pos-norm",
        "fcs/speedbrake-cmd-norm",
    }
)

#: Şema required alanlarını taşıyan ama kapsam girdisi olmayan "boş" tanım.
EMPTY_AUTOPILOT_DEF: dict[str, object] = {
    "name": "aday",
    "generation": 0,
    "family": "pid",
    "source": "candidate",
}

#: Modül docstring'indeki tam kapsam örneği: tüm sürülebilir kanallar karşılanır.
FULL_COVERAGE_DEF: dict[str, object] = {
    "name": "aday",
    "generation": 0,
    "family": "px4_param",
    "source": "twin",
    "structure": {"blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"]},
    "gains": {"fw_throttle_kp": 0.4, "steer_kp": 0.2, "speedbrake_kp": 0.1},
}


def test_channel_map_has_exactly_ten_channels() -> None:
    """Gerçek f16.xml'de 10 kanal var; harita bu sayıyı birebir taşımali."""
    assert len(F16_CHANNEL_MAP) == 10
    assert len(F16_CHANNEL_MAP.actuators) == 10
    assert F16_CHANNEL_MAP.names() == EXPECTED_XML_ORDER


def test_channel_names_are_unique() -> None:
    """Kanal adları benzersiz olmalı (kabın iç tutarlılık kuralı)."""
    names = F16_CHANNEL_MAP.names()

    assert len(set(names)) == len(names) == 10


def test_non_drivable_channels_are_exactly_the_autoslaved_four() -> None:
    """``drivable=False`` kümesi TEF/LEF/Hook/Canopy olmalı (ikiz komut üretmez)."""

    non_drivable = {channel.name for channel in F16_CHANNEL_MAP if not channel.drivable}

    assert non_drivable == EXPECTED_NON_DRIVABLE
    assert all(channel.px4_topic.startswith("yok") for channel in F16_CHANNEL_MAP if not channel.drivable)


def test_embedded_law_channels_count_six() -> None:
    """Gömülü yasa envanteri tam 6 kanal olmalı (Risk 1 kanal-bazlı bayraklar)."""

    embedded = F16_CHANNEL_MAP.embedded_channels()

    assert len(embedded) == 6
    assert {channel.name for channel in embedded} == EXPECTED_EMBEDDED


def test_required_channels_are_six_drivable_flight_control_axes() -> None:
    """Zorunlu kanallar: sürülebilir ve SERVICE olmayan 6 eksen."""

    required = [
        channel for channel in F16_CHANNEL_MAP if channel.drivable and channel.role is not FcsRole.SERVICE
    ]

    assert len(required) == 6
    assert {channel.name for channel in required} == {
        "fcs/aileron-cmd-norm",
        "fcs/elevator-cmd-norm",
        "fcs/rudder-cmd-norm",
        "fcs/steer-cmd-norm",
        "fcs/throttle-cmd-norm",
        "fcs/speedbrake-cmd-norm",
    }


def test_core_axes_map_to_px4_actuator_controls_slots() -> None:
    """Çekirdek eksenler PX4 kanon sırasını izlemeli: roll/pitch/yaw/throttle."""
    expected_topics: dict[str, str] = {
        "fcs/aileron-cmd-norm": "actuator_controls_0[0]",
        "fcs/elevator-cmd-norm": "actuator_controls_0[1]",
        "fcs/rudder-cmd-norm": "actuator_controls_0[2]",
        "fcs/throttle-cmd-norm": "actuator_controls_0[3]",
    }

    for name, topic in expected_topics.items():
        channel = F16_CHANNEL_MAP.get(name)
        assert channel.px4_topic == topic, f"{name} PX4 slotu"
        assert channel.role in {FcsRole.ROLL, FcsRole.PITCH, FcsRole.YAW, FcsRole.THROTTLE}


def test_get_unknown_channel_raises_value_error() -> None:
    """Bilinmeyen kanal adı Türkçe ValueError ile reddedilmeli."""
    with pytest.raises(ValueError, match="kanal haritasında"):
        F16_CHANNEL_MAP.get("fcs/magic-wand-cmd-norm")


def test_by_role_groups_service_and_flap_channels() -> None:
    """``by_role``: SERVICE 2 kanal (Hook/Canopy), FLAP 2 kanal (TEF/LEF)."""

    assert [channel.name for channel in F16_CHANNEL_MAP.by_role(FcsRole.SERVICE)] == [
        "fcs/hook-pos-norm",
        "fcs/canopy-pos-norm",
    ]
    assert len(F16_CHANNEL_MAP.by_role(FcsRole.FLAP)) == 2


def test_channel_map_rejects_duplicates_and_wrong_types() -> None:
    """Kabın doğrulaması: tekrar eden adlar ValueError; demet dışı tür TypeError."""
    sample = F16_CHANNEL_MAP[0]

    with pytest.raises(ValueError, match="benzersiz"):
        ChannelMap(actuators=(sample, sample))
    with pytest.raises(TypeError, match="demet"):
        ChannelMap(actuators=[sample])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="FcsChannel"):
        ChannelMap(actuators=("fcs/x",))  # type: ignore[arg-type]


def test_validate_mapping_empty_def_reports_info_and_six_missing() -> None:
    """Boş tanım: 1 BİLGİ + 6 EKSİK (hiçbir sürülebilir kanal karşılanmıyor)."""

    report = validate_mapping(F16_CHANNEL_MAP, EMPTY_AUTOPILOT_DEF)

    assert len(report) == 7
    assert report[0].startswith("BİLGİ")
    missing = [line for line in report if line.startswith("EKSİK")]
    assert len(missing) == 6
    for channel in F16_CHANNEL_MAP:
        if channel.drivable and channel.role is not FcsRole.SERVICE:
            assert any(channel.name in line for line in missing), f"{channel.name} eksik raporu"


def test_validate_mapping_full_coverage_is_clean() -> None:
    """Tüm zorunlu kanallar karşılanınca rapor tamamen boş olmalı."""

    assert validate_mapping(F16_CHANNEL_MAP, FULL_COVERAGE_DEF) == []


def test_validate_mapping_reports_missing_and_non_drivable_warning() -> None:
    """Kısmi kapsam: EKSİK satırları + sürülemez kanala eşleşen UYARI (docstring örneği)."""

    partial = {
        "name": "aday",
        "generation": 0,
        "family": "pid",
        "source": "candidate",
        "structure": {"blocks": ["rate_ctrl", "tef_ctrl"]},
    }

    report = validate_mapping(F16_CHANNEL_MAP, partial)

    assert len(report) == 4, "3 EKSİK (steer|throttle|speedbrake) + 1 UYARI"
    assert not any(line.startswith("FAZLA") for line in report)
    assert report[-1].startswith("UYARI"), "tef_ctrl yalnız sürülemez kanalla eşleşir"
    assert any("fcs/steer-cmd-norm" in line for line in report)
    assert any("fcs/throttle-cmd-norm" in line for line in report)


def test_validate_mapping_flags_unmatched_tokens() -> None:
    """Hiçbir kanalla eşleşmeyen blok/kazanç FAZLA olarak raporlanmalı."""

    report = validate_mapping(
        F16_CHANNEL_MAP,
        {
            "name": "aday",
            "generation": 0,
            "family": "pid",
            "source": "candidate",
            "structure": {"blocks": ["mixer", "murphy_law_enforcer"]},
            "gains": {"turbo_encabulator_kp": 0.3},
        },
    )

    fazla = [line for line in report if line.startswith("FAZLA")]
    assert any("murphy_law_enforcer" in line for line in fazla), "yapı bloğu fazlası"
    assert any("turbo_encabulator_kp" in line for line in fazla), "kazanç fazlası"
    assert not any("mixer" in line for line in fazla), "yapısal belirteç fazla üretmez"


def test_validate_mapping_rejects_bad_structure_shapes() -> None:
    """Şema ihlalleri: blocks eksik/boş ValueError; yanlış türler TypeError."""

    with pytest.raises(ValueError, match="zorunlu"):
        validate_mapping(F16_CHANNEL_MAP, {"structure": {}})
    with pytest.raises(ValueError, match="boş olamaz"):
        validate_mapping(F16_CHANNEL_MAP, {"structure": {"blocks": []}})
    with pytest.raises(TypeError, match="sözlük olmalı"):
        validate_mapping(F16_CHANNEL_MAP, ["blok"])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="FcsChannel"):
        validate_mapping(["patates"], EMPTY_AUTOPILOT_DEF)  # type: ignore[list-item]
