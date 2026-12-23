"""W11-XML — ``airframe.fcs_mixer`` birim testleri (plan §2.3).

Kapsam: beş mixer türü (conventional, tailless_elevon, canard_elevon,
ruddervator, tvc), layout varsayılan yüzey setleri, ``control_surfaces``
bloğundan özel yüzey/mix kurulumu, kanal/yüzey doğrusal karışımı, doygunluk
kırpma, hata doğrulaması ve determinizm.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest

from airframe.definition import AircraftDefinition
from airframe.fcs_mixer import (
    CHANNEL_NAMES,
    MIXER_KINDS,
    layout_mixer,
    mixed_deflections,
    mixer_kind_for_layout,
)


def _definition(layout: str | None, control_surfaces: Any = None) -> dict[str, Any]:
    """Asgari sözleşme sözlüğü (topology + opsiyonel control_surfaces)."""
    data: dict[str, Any] = {
        "aircraft_id": f"mixer_{layout or 'none'}",
        "generation": 0,
        "geometry": {
            "wingspan_m": 10.0,
            "wing_area_m2": 28.0,
            "sweep_deg": 30.0,
            "tail_volume_ratio": 0.0 if layout == "flying_wing" else 0.72,
            "gear_height_m": 2.0,
        },
        "mass": {"empty_kg": 6000.0, "mtow_kg": 11000.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 100000.0},
    }
    if layout is not None:
        data["topology"] = {"layout": layout}
    if control_surfaces is not None:
        data["control_surfaces"] = control_surfaces
    return data


def _surface(name: str, kind: str, side: str = "both", **extra: Any) -> dict[str, Any]:
    """Tek ``control_surfaces`` öğesi (surface kind'tan türetilir)."""
    surface = {
        "elevator": "htail",
        "aileron": "wing",
        "elevon": "wing",
        "rudder": "vtail",
        "ruddervator": "vtail",
        "canard": "canard",
        "flaperon": "wing",
        "tvc": "engine",
    }.get(kind, "wing")
    item: dict[str, Any] = {"name": name, "kind": kind, "surface": surface, "side": side}
    item.update(extra)
    return item


# ---------------------------------------------------------------------------
# mixer_kind_for_layout
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("layout", "expected"),
    [
        ("conventional", "conventional"),
        ("tandem", "conventional"),
        ("boxwing", "conventional"),
        ("flying_wing", "tailless_elevon"),
        ("bwb", "tailless_elevon"),
        ("lifting_body", "tailless_elevon"),
        ("v_tail", "ruddervator"),
        ("canard", "canard_elevon"),
        (None, "conventional"),
        ("bilinmeyen", "conventional"),
        ("  FLYING_WING ", "tailless_elevon"),
    ],
)
def test_mixer_kind_for_layout_defaults(layout: str | None, expected: str) -> None:
    """Layout → mixer türü eşlemesi (yüzey bloğu yokken)."""
    kind = mixer_kind_for_layout(layout)
    assert kind == expected
    assert kind in MIXER_KINDS


def test_mixer_kind_from_control_surfaces() -> None:
    """``control_surfaces`` türleri layout'tan önce gelir."""
    elevons = [_surface("le", "elevon", "left"), _surface("re", "elevon", "right")]
    assert mixer_kind_for_layout("flying_wing", elevons) == "tailless_elevon"
    assert mixer_kind_for_layout(None, elevons) == "tailless_elevon"
    # elevon + canard → canard_elevon
    assert mixer_kind_for_layout("conventional", [*elevons, _surface("c", "canard")]) == (
        "canard_elevon"
    )
    # canard layout + elevon → canard_elevon
    assert mixer_kind_for_layout("canard", elevons) == "canard_elevon"
    # ruddervator her şeyden önce
    ruddervators = [
        _surface("lr", "ruddervator", "left"),
        _surface("rr", "ruddervator", "right"),
    ]
    assert mixer_kind_for_layout("flying_wing", ruddervators) == "ruddervator"
    assert mixer_kind_for_layout("v_tail", [*ruddervators, *elevons]) == "ruddervator"
    # canard layout, geleneksel yüzeyler → canard_elevon
    classic = [
        _surface("canard", "canard"),
        _surface("al", "aileron", "left"),
        _surface("ar", "aileron", "right"),
        _surface("r", "rudder", "center"),
    ]
    assert mixer_kind_for_layout("canard", classic) == "canard_elevon"
    # yalnız TVC → tvc
    tvc = [_surface("nozzle", "tvc", "center")]
    assert mixer_kind_for_layout("conventional", tvc) == "tvc"
    # TVC + aero yüzeyleri → conventional (tvc tek başına belirleyici değil)
    plain = [
        _surface("e", "elevator"),
        _surface("al", "aileron", "left"),
        _surface("ar", "aileron", "right"),
        _surface("r", "rudder", "center"),
    ]
    assert mixer_kind_for_layout("conventional", [*tvc, *plain]) == "conventional"
    # canard yüzeyi (layout conventional olsa bile) → canard_elevon
    assert mixer_kind_for_layout("conventional", [*tvc, *classic]) == "canard_elevon"
    # açık elevator/aileron/rudder yüzeyleri → conventional
    assert mixer_kind_for_layout("flying_wing", classic[1:]) == "conventional"
    # boş liste / yalnız hız-freni layout varsayılanına düşer
    assert mixer_kind_for_layout("flying_wing", []) == "tailless_elevon"
    assert mixer_kind_for_layout("v_tail", [_surface("sb", "speedbrake")]) == "ruddervator"


# ---------------------------------------------------------------------------
# layout_mixer: varsayılan setler
# ---------------------------------------------------------------------------


def test_default_surfaces_and_channels_per_layout() -> None:
    """Beş varsayılan setin yüzeyleri, kanalları, işaretleri ve max_deg'i."""
    # conventional
    mixer = layout_mixer(_definition("conventional"))
    assert mixer["mixer"] == "conventional"
    assert mixer["physical"] == ["elevator", "aileron_left", "aileron_right", "rudder"]
    assert mixer["channels"]["elevator"]["max_deg"] == 20.0
    assert [(s["name"], s["sign"]) for s in mixer["channels"]["elevator"]["surfaces"]] == [
        ("elevator", 1.0)
    ]
    assert [
        (s["name"], s["side"], s["sign"]) for s in mixer["channels"]["aileron"]["surfaces"]
    ] == [("aileron_left", "left", 1.0), ("aileron_right", "right", -1.0)]
    assert [(s["name"], s["sign"]) for s in mixer["channels"]["rudder"]["surfaces"]] == [
        ("rudder", 1.0)
    ]
    for channel in CHANNEL_NAMES:
        for surf in mixer["channels"][channel]["surfaces"]:
            assert set(surf) >= {"name", "kind", "side", "sign", "delta_max_deg"}

    # flying_wing → 2 elevon
    mixer = layout_mixer(_definition("flying_wing"))
    assert mixer["mixer"] == "tailless_elevon"
    assert mixer["physical"] == ["left_elevon", "right_elevon"]
    assert [(s["name"], s["sign"]) for s in mixer["channels"]["elevator"]["surfaces"]] == [
        ("left_elevon", 1.0),
        ("right_elevon", 1.0),
    ]
    assert [(s["name"], s["sign"]) for s in mixer["channels"]["aileron"]["surfaces"]] == [
        ("left_elevon", 1.0),
        ("right_elevon", -1.0),
    ]
    assert mixer["channels"]["rudder"]["surfaces"] == []
    assert mixer["channels"]["rudder"]["max_deg"] == 0.0

    # v_tail → 2 ruddervator (rudder diferansiyel)
    mixer = layout_mixer(_definition("v_tail"))
    assert mixer["mixer"] == "ruddervator"
    assert mixer["physical"] == ["left_ruddervator", "right_ruddervator"]
    assert [(s["name"], s["sign"]) for s in mixer["channels"]["elevator"]["surfaces"]] == [
        ("left_ruddervator", 1.0),
        ("right_ruddervator", 1.0),
    ]
    assert [(s["name"], s["sign"]) for s in mixer["channels"]["rudder"]["surfaces"]] == [
        ("left_ruddervator", -1.0),
        ("right_ruddervator", 1.0),
    ]
    assert mixer["channels"]["aileron"]["surfaces"] == []

    # canard → canard + aileron + rudder (canard elevator işareti −1: TE-yukarı)
    mixer = layout_mixer(_definition("canard"))
    assert mixer["mixer"] == "canard_elevon"
    assert mixer["physical"] == ["canard", "aileron_left", "aileron_right", "rudder"]
    assert [(s["name"], s["kind"], s["sign"]) for s in mixer["channels"]["elevator"]["surfaces"]] == [
        ("canard", "canard", -1.0)
    ]
    assert [s["sign"] for s in mixer["channels"]["aileron"]["surfaces"]] == [1.0, -1.0]

    # topology yok → conventional; bwb/lifting_body → tailless_elevon; tandem → conventional
    assert layout_mixer(_definition(None))["mixer"] == "conventional"
    assert layout_mixer(_definition("bwb"))["physical"] == ["left_elevon", "right_elevon"]
    assert layout_mixer(_definition("lifting_body"))["mixer"] == "tailless_elevon"
    assert layout_mixer(_definition("tandem"))["mixer"] == "conventional"
    # notlar Türkçe ve deterministik
    assert mixer["notes"] and all(isinstance(note, str) and note for note in mixer["notes"])


def test_v_tail_default_notes_empty_aileron_channel() -> None:
    """v_tail varsayılanında aileron kanalı boştur ve notla bildirilir."""
    mixer = layout_mixer(_definition("v_tail"))
    assert any("aileron" in note for note in mixer["notes"])
    assert layout_mixer(_definition("flying_wing"))["channels"]["rudder"]["max_deg"] == 0.0


# ---------------------------------------------------------------------------
# mixed_deflections: doğrusal karışım
# ---------------------------------------------------------------------------


def test_mixed_deflections_linear_all_types() -> None:
    """Her mixer türünde kanal→yüzey doğrusal karışımı (derece)."""
    conv = layout_mixer(_definition("conventional"))
    out = mixed_deflections(conv, elevator_deg=10.0, aileron_deg=8.0, rudder_deg=-6.0)
    assert out == {
        "elevator": 10.0,
        "aileron_left": 8.0,
        "aileron_right": -8.0,
        "rudder": -6.0,
    }
    # varsayılanlar: tümü 0
    assert mixed_deflections(conv) == {
        "elevator": 0.0,
        "aileron_left": 0.0,
        "aileron_right": 0.0,
        "rudder": 0.0,
    }
    # yalnız elevator → aileronlar 0, elevator +10 (burun-aşağı yönü)
    out = mixed_deflections(conv, elevator_deg=10.0)
    assert out["elevator"] == pytest.approx(10.0)
    assert out["aileron_left"] == 0.0 and out["aileron_right"] == 0.0

    fw = layout_mixer(_definition("flying_wing"))
    out = mixed_deflections(fw, elevator_deg=10.0, aileron_deg=8.0)
    assert out["left_elevon"] == pytest.approx(18.0)
    assert out["right_elevon"] == pytest.approx(2.0)
    # elevon aileron diferansiyeli: sağa yatış (+) → sol elevon aşağı (+), sağ yukarı (−)
    out = mixed_deflections(fw, aileron_deg=8.0)
    assert out == {"left_elevon": pytest.approx(8.0), "right_elevon": pytest.approx(-8.0)}
    out = mixed_deflections(fw, elevator_deg=-10.0)
    assert out == {"left_elevon": pytest.approx(-10.0), "right_elevon": pytest.approx(-10.0)}

    vt = layout_mixer(_definition("v_tail"))
    out = mixed_deflections(vt, elevator_deg=10.0, rudder_deg=-6.0)
    assert out["left_ruddervator"] == pytest.approx(16.0)
    assert out["right_ruddervator"] == pytest.approx(4.0)
    # saf rudder: sağ +, sol − (diferansiyel)
    out = mixed_deflections(vt, rudder_deg=6.0)
    assert out == {
        "left_ruddervator": pytest.approx(-6.0),
        "right_ruddervator": pytest.approx(6.0),
    }

    canard = layout_mixer(_definition("canard"))
    out = mixed_deflections(canard, elevator_deg=10.0, aileron_deg=4.0, rudder_deg=3.0)
    # burun-aşağı (+) → canard TE-yukarı (−10°)
    assert out["canard"] == pytest.approx(-10.0)
    assert out["aileron_left"] == pytest.approx(4.0)
    assert out["aileron_right"] == pytest.approx(-4.0)
    assert out["rudder"] == pytest.approx(3.0)


def test_saturation_clipping_channel_and_surface() -> None:
    """Kanal komutu max_deg'e, fiziksel yüzey toplamı delta_max_deg'e kırpılır."""
    conv = layout_mixer(_definition("conventional"))
    # kanal doygunluğu: aileron 50° > max_deg 20 → ±20
    out = mixed_deflections(conv, aileron_deg=50.0)
    assert out["aileron_left"] == pytest.approx(20.0)
    assert out["aileron_right"] == pytest.approx(-20.0)
    out = mixed_deflections(conv, aileron_deg=-50.0)
    assert out["aileron_left"] == pytest.approx(-20.0)
    assert out["aileron_right"] == pytest.approx(20.0)
    # elevator 2× doygun → 20 (negatif yönde de simetrik)
    out = mixed_deflections(conv, elevator_deg=100.0)
    assert out["elevator"] == pytest.approx(20.0)
    out = mixed_deflections(conv, elevator_deg=-100.0)
    assert out["elevator"] == pytest.approx(-20.0)

    # yüzey doygunluğu: elevon toplamı 15+15=30 → 20'ye kırpılır
    fw = layout_mixer(_definition("flying_wing"))
    out = mixed_deflections(fw, elevator_deg=20.0, aileron_deg=20.0)
    assert out["left_elevon"] == pytest.approx(20.0)
    assert out["right_elevon"] == pytest.approx(0.0)
    out = mixed_deflections(fw, elevator_deg=20.0, aileron_deg=-20.0)
    assert out["left_elevon"] == pytest.approx(0.0)
    assert out["right_elevon"] == pytest.approx(20.0)
    out = mixed_deflections(fw, elevator_deg=15.0, aileron_deg=15.0)
    assert out == {"left_elevon": pytest.approx(20.0), "right_elevon": pytest.approx(0.0)}

    # ruddervator: elevator +20, rudder +20 → sağ 40→20, sol 0
    vt = layout_mixer(_definition("v_tail"))
    out = mixed_deflections(vt, elevator_deg=20.0, rudder_deg=20.0)
    assert out["right_ruddervator"] == pytest.approx(20.0)
    assert out["left_ruddervator"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# control_surfaces bloğu: özel yüzey/mix
# ---------------------------------------------------------------------------


def test_custom_control_surfaces_mix_weights_and_shared_elevon() -> None:
    """``mix`` ağırlıkları (magnitude + işaret) ve paylaşımlı canard+elevon."""
    surfaces = [
        _surface("canard", "canard", "both", deflection_max_deg=15.0, mix={"elevator": 0.5}),
        _surface(
            "left_elevon",
            "elevon",
            "left",
            deflection_max_deg=20.0,
            mix={"elevator": 1.0, "aileron": 0.5},
        ),
        _surface(
            "right_elevon",
            "elevon",
            "right",
            deflection_max_deg=20.0,
            mix={"elevator": 1.0, "aileron": -0.5},
        ),
    ]
    mixer = layout_mixer(_definition("canard", surfaces))
    assert mixer["mixer"] == "canard_elevon"
    assert mixer["physical"] == ["canard", "left_elevon", "right_elevon"]
    # elevator kanal sınırı = max yüzey delta_max = 20; canard ağırlığı 0.5, işaret + (açık mix)
    elev_ch = mixer["channels"]["elevator"]
    assert elev_ch["max_deg"] == 20.0
    by_name = {s["name"]: s for s in elev_ch["surfaces"]}
    assert by_name["canard"]["sign"] == 1.0 and by_name["canard"]["weight"] == 0.5
    assert by_name["canard"]["delta_max_deg"] == 15.0
    assert by_name["left_elevon"]["sign"] == 1.0 and by_name["left_elevon"]["weight"] == 1.0
    ail_ch = mixer["channels"]["aileron"]
    assert ail_ch["max_deg"] == 20.0
    ail_by_name = {s["name"]: s for s in ail_ch["surfaces"]}
    assert ail_by_name["left_elevon"]["sign"] == 1.0 and ail_by_name["left_elevon"]["weight"] == 0.5
    assert ail_by_name["right_elevon"]["sign"] == -1.0 and ail_by_name["right_elevon"]["weight"] == 0.5
    assert "canard" not in ail_by_name
    assert mixer["channels"]["rudder"]["surfaces"] == []

    # elevator 20°: canard = (20/20)·0.5·1·15 = 7.5; elevonlar 20
    # aileron 20°: left = 0.5·20 = 10; right = −10
    out = mixed_deflections(mixer, elevator_deg=20.0, aileron_deg=20.0)
    assert out["canard"] == pytest.approx(7.5)
    assert out["left_elevon"] == pytest.approx(20.0)  # 20 + 10 = 30 → delta_max 20'ye kırpılır
    assert out["right_elevon"] == pytest.approx(10.0)  # 20 − 10
    out = mixed_deflections(mixer, elevator_deg=10.0, aileron_deg=-10.0)
    assert out["canard"] == pytest.approx(0.5 * 0.5 * 15.0)  # norm 0.5 × weight 0.5 × 15
    assert out["left_elevon"] == pytest.approx(5.0)  # 10 − 5
    assert out["right_elevon"] == pytest.approx(15.0)  # 10 + 5


def test_control_surfaces_explicit_mix_overrides_side_defaults() -> None:
    """Açık ``mix`` yan-ofset varsayılan işaretini ezer; verilmeyen kanal 0'dır."""
    surfaces = [
        _surface("al", "aileron", "left", mix={"aileron": 0.25}),
        _surface("ar", "aileron", "right", mix={"aileron": 0.25}),  # ikisi de + (özdeş)
        _surface("sb", "speedbrake", "center", mix={"rudder": 0.5}),  # alışılmadık ama geçerli
    ]
    mixer = layout_mixer(_definition("conventional", surfaces))
    ail_surfaces = mixer["channels"]["aileron"]["surfaces"]
    assert [(s["name"], s["sign"], s["weight"]) for s in ail_surfaces] == [
        ("al", 1.0, 0.25),
        ("ar", 1.0, 0.25),
    ]
    out = mixed_deflections(mixer, aileron_deg=20.0)
    assert out["al"] == pytest.approx(5.0)
    assert out["ar"] == pytest.approx(5.0)
    assert out["sb"] == 0.0
    # rudder kanalı: sb (ağırlık 0.5) tek yüzey → max_deg 20, aileron kanalı max 20
    out = mixed_deflections(mixer, rudder_deg=20.0)
    assert out["sb"] == pytest.approx(10.0)
    # speedbrake hiçbir kanala bağlı değilse 0 döner ve fiziksel listede kalır
    mixer2 = layout_mixer(_definition("conventional", [_surface("sb", "speedbrake")]))
    assert mixer2["physical"] == ["sb"]
    assert mixed_deflections(mixer2, elevator_deg=10.0, aileron_deg=10.0, rudder_deg=10.0) == {
        "sb": 0.0
    }


def test_mixed_surfaces_with_explicit_mix_and_deflection_within_schema() -> None:
    """``deflection_max_deg`` 1–45; açık mix değeri 0 ağırlığı kanaldan düşürür."""
    surfaces = [
        _surface("e", "elevator", "both", deflection_max_deg=12.0),
        _surface("al", "aileron", "left", deflection_max_deg=12.0, mix={"aileron": 1.0}),
        _surface("ar", "aileron", "right", deflection_max_deg=12.0, mix={"aileron": 0.0}),
    ]
    mixer = layout_mixer(_definition("conventional", surfaces))
    assert mixer["channels"]["elevator"]["max_deg"] == 12.0
    assert [s["name"] for s in mixer["channels"]["aileron"]["surfaces"]] == ["al"]
    out = mixed_deflections(mixer, elevator_deg=12.0, aileron_deg=12.0)
    assert out == {"e": pytest.approx(12.0), "al": pytest.approx(12.0), "ar": 0.0}


# ---------------------------------------------------------------------------
# tvc mixer
# ---------------------------------------------------------------------------


def test_tvc_mixer_definition_and_mix() -> None:
    """TVC: itki vektörü kanalları (elevator + rudder), aileron boş, not düşülür."""
    tvc = [
        _surface(
            "tvc_nozzle",
            "tvc",
            "center",
            deflection_max_deg=15.0,
            mix={"elevator": 1.0, "rudder": 1.0},
        )
    ]
    mixer = layout_mixer(_definition("conventional", tvc))
    assert mixer["mixer"] == "tvc"
    assert mixer["physical"] == ["tvc_nozzle"]
    assert mixer["channels"]["elevator"]["max_deg"] == 15.0
    assert mixer["channels"]["rudder"]["max_deg"] == 15.0
    assert mixer["channels"]["aileron"]["max_deg"] == 0.0
    assert any("W12" in note for note in mixer["notes"])
    out = mixed_deflections(mixer, elevator_deg=5.0, rudder_deg=-6.0)
    assert out == {"tvc_nozzle": pytest.approx(-1.0)}
    # varsayılan tvc mix'i (mix yok): elevator +1, rudder +1
    mixer_default = layout_mixer(_definition("conventional", [_surface("nozzle", "tvc", "center")]))
    assert mixer_default["mixer"] == "tvc"
    out = mixed_deflections(mixer_default, elevator_deg=6.0, rudder_deg=3.0, aileron_deg=20.0)
    assert out == {"nozzle": pytest.approx(9.0)}
    # kırpma: 20 + 20 = 40 → 20
    out = mixed_deflections(mixer_default, elevator_deg=20.0, rudder_deg=20.0)
    assert out == {"nozzle": pytest.approx(20.0)}


def test_tvc_only_control_surfaces_on_any_layout_is_tvc() -> None:
    """Tek başına TVC yüzeyi olan her tanımda mixer=tvc; flaperon/rudder vb. eklenirse değil."""
    for layout in ("conventional", "flying_wing", "v_tail", "canard"):
        mixer = layout_mixer(
            _definition(layout, [_surface("nozzle", "tvc", "center", deflection_max_deg=10.0)])
        )
        assert mixer["mixer"] == "tvc"


# ---------------------------------------------------------------------------
# Hata doğrulaması, tanım nesnesi, determinizm
# ---------------------------------------------------------------------------


def test_definition_object_and_dict_equivalent() -> None:
    """``AircraftDefinition`` ve sözlük aynı mixer'i üretir (kayıpsız tur)."""
    data = _definition(
        "flying_wing",
        [_surface("le", "elevon", "left", deflection_max_deg=22.0)],
    )
    parsed = AircraftDefinition.from_dict(data)
    from_dict = layout_mixer(data)
    from_obj = layout_mixer(parsed)
    assert from_dict == from_obj
    assert from_obj["mixer"] == "tailless_elevon"
    assert from_obj["channels"]["elevator"]["max_deg"] == 22.0


def test_layout_mixer_accepts_definition_object_without_control_surfaces() -> None:
    """v2 bloğu boş tanım nesnesi: varsayılan conventional seti."""
    data = _definition("v_tail")
    del data["topology"]
    data["topology"] = {"layout": "v_tail"}
    parsed = AircraftDefinition.from_dict(data)
    mixer = layout_mixer(parsed)
    assert mixer["mixer"] == "ruddervator"
    assert mixer["physical"] == ["left_ruddervator", "right_ruddervator"]


def test_determinism_repeated_calls_identical() -> None:
    """Aynı tanım → bayt-eşit (dict eşitliği + fiziksel sıra) çıktı."""
    data = _definition(
        "conventional",
        [
            _surface("elevator", "elevator", "both", deflection_max_deg=18.0),
            _surface("al", "aileron", "left", deflection_max_deg=14.0),
            _surface("ar", "aileron", "right", deflection_max_deg=14.0),
            _surface("r", "rudder", "center", deflection_max_deg=22.0),
        ],
    )
    first = layout_mixer(copy.deepcopy(data))
    second = layout_mixer(copy.deepcopy(data))
    assert first == second
    assert list(first["channels"]) == list(CHANNEL_NAMES)
    cmd = {"elevator_deg": 7.5, "aileron_deg": -3.25, "rudder_deg": 4.0}
    assert mixed_deflections(first, **cmd) == mixed_deflections(second, **cmd)
    # girdi mutasyona uğramaz
    before = copy.deepcopy(data)
    layout_mixer(data)
    assert data == before


def test_control_surface_validation_errors() -> None:
    """Geçersiz ``control_surfaces`` öğeleri Türkçe ``ValueError`` fırlatır."""
    base = _definition("conventional")
    with pytest.raises(ValueError, match="kind"):
        layout_mixer({**base, "control_surfaces": [{"name": "x", "kind": "spoiler"}]})
    with pytest.raises(ValueError, match="name"):
        layout_mixer({**base, "control_surfaces": [{"name": "", "kind": "elevator"}]})
    with pytest.raises(ValueError, match="side"):
        layout_mixer(
            {**base, "control_surfaces": [_surface("e", "elevator", "up")]}
        )
    with pytest.raises(ValueError, match="deflection_max_deg"):
        layout_mixer(
            {**base, "control_surfaces": [_surface("e", "elevator", deflection_max_deg=90.0)]}
        )
    with pytest.raises(ValueError, match="mix"):
        layout_mixer(
            {**base, "control_surfaces": [_surface("e", "elevator", mix={"flap": 1.0})]}
        )
    with pytest.raises(ValueError, match="mix"):
        layout_mixer(
            {**base, "control_surfaces": [_surface("e", "elevator", mix={"elevator": 5.0})]}
        )
    with pytest.raises(ValueError, match="tekrar"):
        layout_mixer(
            {
                **base,
                "control_surfaces": [
                    _surface("al", "aileron", "left"),
                    _surface("al", "aileron", "right"),
                ],
            }
        )
    with pytest.raises(TypeError):
        layout_mixer({**base, "control_surfaces": "elevator"})
    with pytest.raises(TypeError):
        layout_mixer(12345)
    with pytest.raises(TypeError):
        layout_mixer({**base, "control_surfaces": ["elevator"]})


def test_mixed_deflections_validation_errors() -> None:
    """Geçersiz mixer/komut değerleri hata fırlatır (sessiz NaN yok)."""
    mixer = layout_mixer(_definition("conventional"))
    with pytest.raises(ValueError, match="elevator_deg"):
        mixed_deflections(mixer, elevator_deg=float("nan"))
    with pytest.raises(ValueError, match="aileron_deg"):
        mixed_deflections(mixer, aileron_deg=math.inf)
    with pytest.raises(TypeError):
        mixed_deflections("mixer", elevator_deg=1.0)
    with pytest.raises(TypeError):
        mixed_deflections({"channels": [], "physical": []})
    with pytest.raises(TypeError):
        mixed_deflections({"physical": []})
    with pytest.raises(ValueError, match="delta_max_deg"):
        mixed_deflections(
            {
                "physical": ["s"],
                "channels": {
                    "elevator": {
                        "max_deg": 10.0,
                        "surfaces": [
                            {"name": "s", "sign": 1.0, "weight": 1.0, "delta_max_deg": 0.0}
                        ],
                    }
                },
            }
        )


def test_mixed_deflections_hand_constructed_mixer() -> None:
    """Elle kurulmuş mixer sözlüğü de kabul edilir (sözleşme yapısı)."""
    mixer = {
        "mixer": "custom",
        "channels": {
            "elevator": {
                "max_deg": 10.0,
                "surfaces": [
                    {"name": "s1", "kind": "elevator", "side": "both", "sign": 1.0,
                     "weight": 1.0, "delta_max_deg": 10.0},
                    {"name": "s2", "kind": "elevator", "side": "both", "sign": -1.0,
                     "weight": 1.0, "delta_max_deg": 5.0},
                ],
            },
            "aileron": {"max_deg": 0.0, "surfaces": []},
            "rudder": {"max_deg": 0.0, "surfaces": []},
        },
        "physical": ["s1", "s2"],
    }
    out = mixed_deflections(mixer, elevator_deg=-10.0)
    assert out == {"s1": pytest.approx(-10.0), "s2": pytest.approx(5.0)}
    assert all(isinstance(value, float) for value in out.values())
