"""Kök neden → aksiyon haritası iş mantığı testleri (A10 QA & Entegrasyon).

``metrics/actions.py`` modülünün gerçek davranışını denetler:

* ``ACTION_TABLE`` etiketleri ``metrics.engine`` RCA sabitleriyle birebir
  eşleşmeli (modül import anında ``RuntimeError`` ile kendini korur; test
  hem içe aktarımın yaşadığını hem küme eşitliğini ayrıca doğrular); W10'da
  her etiket 1-8 aksiyon taşır (19 yeni kazanç hedefi 11 RCA satırına
  dağıtıldı)
* ``recommend`` birleştirme: iki kök neden aynı hedefe işaret ederse
  ağırlıklar toplanır (tavan 1.0), gerekçe/kaynak birleşir
* bilinmeyen etiket ``ValueError``, kanıt anahtarı yoksa ``ValueError``
* ``explain``: boş liste döngünün hareketsizliğini anlatmalı
"""

from __future__ import annotations

import pytest

from metrics.actions import (
    ACTION_TABLE,
    RCA_ALIASES,
    ActionType,
    Direction,
    EvolutionAction,
    explain,
    recommend,
)
from metrics.engine import (
    RCA_APPROACH_ENERGY_EXCESS,
    RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
    RCA_FLARE_SPEED_LAW,
    RCA_HEAVY_SHEAR_CRASH,
    RCA_LATE_FLARE,
    RCA_LATERAL_ENERGY_MGMT,
    RCA_RUDDER_SATURATION_CROSSWIND,
    RCA_SHEAR_ENERGY_MGMT,
    RCA_TAILSTRIKE_HIGH_WEIGHT,
    RCA_TRAJECTORY_TRACKING_WEAKNESS,
    RCA_WIND_SHEAR_ENERGY_MGMT,
)

#: engine.py'daki 11 RCA sabiti — tablo anahtar kümesinin referansı
#: (W4-A7: 5 kural eklendi — flare_speed_law, approach_energy_excess,
#: lateral_energy_mgmt, shear_energy_mgmt, heavy_shear_crash).
EXPECTED_RCA_LABELS: frozenset[str] = frozenset(
    {
        RCA_APPROACH_ENERGY_EXCESS,
        RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
        RCA_FLARE_SPEED_LAW,
        RCA_HEAVY_SHEAR_CRASH,
        RCA_LATE_FLARE,
        RCA_LATERAL_ENERGY_MGMT,
        RCA_RUDDER_SATURATION_CROSSWIND,
        RCA_SHEAR_ENERGY_MGMT,
        RCA_TAILSTRIKE_HIGH_WEIGHT,
        RCA_TRAJECTORY_TRACKING_WEAKNESS,
        RCA_WIND_SHEAR_ENERGY_MGMT,
    }
)

#: Testlerde kullanılan kanıt sözlüğü üretici.
def _evidence(*causes: str) -> dict[str, object]:
    """Verilen RCA etiketlerinden kanıt sözlüğü üretir."""
    return {"root_causes": list(causes)}


def test_action_table_keys_match_engine_rca_constants() -> None:
    """Tablo anahtarları engine RCA etiketleriyle birebir eşleşmeli.

    ``actions`` modülü import anında bu eşleşmeyi denetler ve uyuşmazlıkta
    ``RuntimeError`` fırlatır; buradaki test o korumanın A10 gözlemidir:
    içe aktarım başarıyla yaşadıysa tablo tutarlıdır, küme eşitliği de
    bunu açıkça kanıtlar.
    """

    assert set(ACTION_TABLE) == EXPECTED_RCA_LABELS


def test_all_aliases_point_into_action_table() -> None:
    """Hiçbir takma ad bilinmeyen etikete gitmemeli (import-time kuralının örtüsü)."""
    assert set(RCA_ALIASES)  # takma ad tablosu boş değil
    assert set(RCA_ALIASES.values()) <= EXPECTED_RCA_LABELS


@pytest.mark.parametrize("label", sorted(EXPECTED_RCA_LABELS))
def test_table_actions_respect_weight_and_cause_contract(label: str) -> None:
    """Her etiket 1-8 aksiyon taşır; ağırlık (0,1] ve source_cause etikete eşit."""
    actions = ACTION_TABLE[label]

    assert 1 <= len(actions) <= 8
    targets = [action.target_param for action in actions]
    assert len(targets) == len(set(targets)), f"{label}: hedef satır içinde tekrar ediyor"
    for action in actions:
        assert 0.0 < action.weight <= 1.0, f"{label}: ağırlık bandı dışı {action.weight}"
        assert action.source_cause == label
        assert action.rationale, "gerekçe boş olamaz"


def test_recommend_merges_shared_target_wing_area() -> None:
    """Tailstrike (%60) + shear (%40) aynı hedefi paylaşır: ağırlık toplamı 1.0.

    ``wing.area`` hem tailstrike_high_weight hem wind_shear_energy_mgmt
    tablosunda var; birleştirme sonrası tek aksiyon kalmalı.
    """
    actions = recommend(_evidence(RCA_TAILSTRIKE_HIGH_WEIGHT, RCA_WIND_SHEAR_ENERGY_MGMT))

    wing_actions = [a for a in actions if a.target_param == "wing.area"]
    assert len(wing_actions) == 1, "aynı hedef tek aksiyonda birleşmeli"
    merged = wing_actions[0]
    assert merged.weight == pytest.approx(1.0), "ağırlık toplamı 0.60 + 0.40"
    assert merged.action_type is ActionType.AIRFRAME_GEOMETRY
    assert merged.direction is Direction.INCREASE
    assert merged.source_cause == (
        f"{RCA_TAILSTRIKE_HIGH_WEIGHT} + {RCA_WIND_SHEAR_ENERGY_MGMT}"
    )
    assert " | " in merged.rationale, "gerekçeler birleşmeli"


def test_recommend_merged_weight_is_capped_at_one() -> None:
    """Birleştirilen ağırlık hiçbir koşulda 1.0'ı aşmamalı (yaw_pid.kp: 0.4+0.4)."""
    actions = recommend(
        _evidence(RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT, RCA_RUDDER_SATURATION_CROSSWIND)
    )

    yaw_actions = [a for a in actions if a.target_param == "yaw_pid.kp"]
    assert len(yaw_actions) == 1
    assert yaw_actions[0].weight <= 1.0
    assert yaw_actions[0].weight == pytest.approx(0.8)


def test_recommend_sorts_actions_by_weight_descending() -> None:
    """Çıktı ağırlığa göre azalan sırada olmalı (belgeleme sözleşmesi)."""
    actions = recommend(_evidence(RCA_TAILSTRIKE_HIGH_WEIGHT, RCA_WIND_SHEAR_ENERGY_MGMT))

    weights = [action.weight for action in actions]
    assert weights == sorted(weights, reverse=True)
    assert actions, "iki etiketten aksiyon üretilmeli"


def test_recommend_single_label_single_action_list() -> None:
    """Tek etiket birleştirme gerektirmez: tablodaki sıra korunmalı."""
    actions = recommend(_evidence(RCA_LATE_FLARE))

    assert [action.target_param for action in actions] == ["flare_pid.kp", "flare.trigger_altitude_m"]
    assert actions[0].weight == pytest.approx(0.90)


def test_recommend_resolves_aliases() -> None:
    """Takma ad ile tam etiket aynı aksiyon listesini üretmeli."""
    via_alias = recommend(_evidence("tailstrike"))
    via_full = recommend(_evidence(RCA_TAILSTRIKE_HIGH_WEIGHT))

    assert via_alias == via_full


def test_recommend_unknown_label_raises_value_error() -> None:
    """Bilinmeyen etiket için varsayım YOKTUR: ValueError Türkçe mesajla."""
    with pytest.raises(ValueError, match="bilinmeyen kök neden etiketi"):
        recommend(_evidence("bunu_hicbilmez"))


def test_recommend_missing_evidence_key_raises_value_error() -> None:
    """Ne ``root_causes`` ne ``rca`` varsa sessiz boş liste DÖNMEZ; ValueError."""
    with pytest.raises(ValueError, match="kök neden anahtarı"):
        recommend({})


def test_recommend_empty_cause_list_returns_empty() -> None:
    """Boş etiket listesi boş aksiyon listesi döndürmeli (döngü hareketsiz kalır)."""
    assert recommend({"root_causes": []}) == []


def test_recommend_rejects_non_numeric_success_rate() -> None:
    """success_rate 0-1 bandı dışındaysa ValueError; metin ise TypeError olmalı."""
    with pytest.raises(ValueError, match="0-1 bandında"):
        recommend({"root_causes": [], "success_rate": 1.5})
    with pytest.raises(TypeError, match="sayısal olmalı"):
        recommend({"root_causes": [], "success_rate": "yuksek"})


def test_explain_empty_list_describes_idle_loop() -> None:
    """Boş aksiyon listesi döngünün neden değişmediğini anlatan metin döndürmeli."""

    text = explain([])

    assert "üretilmedi" in text
    assert "değiştirmez" in text
    assert "\n" not in text, "boş liste tek satır olmalı"


def test_explain_formats_each_action_with_routing_label() -> None:
    """Özet her aksiyonu numaralandırır; yönlendirme etiketi ve ARTIR/AZALT içerir."""
    actions = recommend(_evidence(RCA_TAILSTRIKE_HIGH_WEIGHT))

    text = explain(actions)
    lines = text.splitlines()

    assert lines[0] == f"Evrim aksiyon özeti ({len(actions)} aksiyon):"
    assert len(lines) == len(actions) + 1
    assert any("GÖVDE -> A2 (AeroSandbox)" in line for line in lines)
    assert all("ARTIR" in line or "AZALT" in line for line in lines[1:])


def test_explain_rejects_non_action_items() -> None:
    """Liste dışı girdi ve EvolutionAction dışı öğe TypeError olmalı."""
    action = recommend(_evidence(RCA_LATE_FLARE))[0]

    with pytest.raises(TypeError, match="liste olmalı"):
        explain(action)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="EvolutionAction olmalı"):
        explain([action, "patates"])  # type: ignore[list-item]


def test_evolution_action_is_immutable() -> None:
    """Aksiyonlar donmuş: snapshot'a yazılan kayıt sonradan değiştirilemez."""
    action = recommend(_evidence(RCA_LATE_FLARE))[0]

    with pytest.raises(AttributeError):
        action.weight = 0.1  # type: ignore[misc]
    assert isinstance(action, EvolutionAction)
