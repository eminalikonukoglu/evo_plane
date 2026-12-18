"""Kök neden -> evrim aksiyonu haritası — A7 (Metrik & RCA), Faz 1.

``metrics.engine.classify_root_cause`` çıktısındaki her kök neden etiketini
plan.md §4 akışının Adım 6 güncelleme hedefine çevirir — bu döngünün kalbi
budur: fiziksel kök neden AeroSandbox gövde optimizasyonuna (A2), kontrol
kök neden PX4 kazanç/yapı güncellemesine (A5) gider.

Kural tablosu ``ACTION_TABLE`` statiktir ve şeffaftır; her etiket 1–3
aksiyon taşır. Ağırlık (0–1) önceliktir ve plan.md §4/§7'deki güncelleme
yönlendirmesini izler: kök nedenin kendi kategorisindeki birincil aksiyon
0.90, destekleyici aynı-kategori aksiyon 0.60, yardımcı aksiyon 0.40.
Aksiyon hedefleri F-16 taban çizgisine (``docs/jet_model_scan.md``: kanat
alanı 27.9 m², açıklık 30 ft, F100-PW-229 17.8k/29k lbf) ve A2 sabit limit
kutusuna (``airframe/limit_box.py``) işaret eder.

Aksiyon sözleşmesi (``EvolutionAction``) bilinçli olarak
``contracts/schemas/metrics.schema.json``'a eklenmemiştir: sözleşme donmuştur
(değişiklik = sürüm artışı + A1 onayı). Bu yapı A7'nin iç sözleşmesidir;
tüketen agent'lar (A1, A2, A5) ``recommend``/``explain`` üzerinden okur.

Sunulan saf fonksiyonlar:

* ``recommend`` — kanıt sözlüğünden (``root_causes``/``rca``) ağırlığa göre
  sıralanmış, çakışan hedefleri birleştirilmiş aksiyon listesi
* ``explain``   — insan-okur Türkçe özet (A1 nesil rapor formatı)

Hepsi stateless'tır ve yalnız stdlib kullanır (Python 3.11+). Bilinmeyen
etiket için varsayım YOKTUR (engine.py geleneği): ``ValueError`` fırlatılır.

Sahiplik: A7 (plan.md §14.2) — yazma hakkı yalnızca ``metrics/`` klasöründe.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .engine import (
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

__all__ = [
    "ACTION_TABLE",
    "RCA_ALIASES",
    "ActionType",
    "Direction",
    "EvolutionAction",
    "explain",
    "recommend",
]


class ActionType(StrEnum):
    """Evrim aksiyonu türü — plan.md §4 Adım 6 güncelleme hedefini taşır.

    Fiziksel/kontrol ayrımının haritası:

    * ``AIRFRAME_GEOMETRY`` ve ``WEIGHT_BUDGET`` -> AeroSandbox gövdesi (A2)
    * ``AUTOPILOT_GAIN`` ve ``AUTOPILOT_STRUCTURE`` -> PX4 tarafı (A5)
    * ``MISSION_PROFILE`` -> görev tanımı (A3 üretir, A1 onaylar)
    """

    AIRFRAME_GEOMETRY = "airframe_geometry"
    AUTOPILOT_GAIN = "autopilot_gain"
    AUTOPILOT_STRUCTURE = "autopilot_structure"
    MISSION_PROFILE = "mission_profile"
    WEIGHT_BUDGET = "weight_budget"


class Direction(StrEnum):
    """Aksiyon yönü: hedef parametre artırılır mı azaltılır mı."""

    INCREASE = "increase"
    DECREASE = "decrease"


@dataclass(frozen=True, slots=True)
class EvolutionAction:
    """Tek bir evrim aksiyonu: hangi taraf, hangi parametreyi, hangi yöne?

    Alanlar:

    * ``action_type`` — aksiyonun türü (gövde/otopilot/profil/kütle).
    * ``target_param`` — hedef parametre dizgesi (ör. ``"wing.area"``,
      ``"roll_pid.kp"``, ``"landing_gear.height"``); nesil günlükleri bu
      dizge üzerinden hangi XML/PX4 parametresinin değiştiğini izler.
    * ``direction`` — artırım/azaltım yönü.
    * ``weight`` — 0–1 arası öncelik: birincil 0.90, destekleyici 0.60,
      yardımcı 0.40 (plan.md §4/§7 güncelleme yönlendirmesi).
    * ``rationale`` — Türkçe, insan-okur gerekçe (A1 nesil raporuna girer).
    * ``source_cause`` — aksiyonu üreten kök neden etiketi (engine RCA
      sabiti); birleştirmede etiketler ``" + "`` ile birleşir.

    Frozen: aksiyonlar immutabl'dır; snapshot'a yazılabilir ve replay
    edilebilir (plan.md §3 hesap/izleme ayrık ilkesiyle uyumlu).
    """

    action_type: ActionType
    target_param: str
    direction: Direction
    weight: float
    rationale: str
    source_cause: str


ACTION_TABLE: dict[str, tuple[EvolutionAction, ...]] = {
    RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT: (
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_STRUCTURE,
            target_param="engine_out.recovery_block",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "Motor arızasında yetersiz toparlanma kazançla değil yapıyla giderilir: "
                "süzülme ve güvenli iniş alanı seçimi bloğu kontrol ağacına eklenir "
                "(karar 12: kazanç + yapı evrimi; tek turbofan F100 29k lbf senaryosu)."
            ),
            source_cause=RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
        ),
        EvolutionAction(
            action_type=ActionType.MISSION_PROFILE,
            target_param="engine_out.glide_profile",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "Motor kaybı senaryosunun süzülme profili görev tanımına yazılır: "
                "enerji-optimal hız ve menzil penceresi profil olarak paylaşılır."
            ),
            source_cause=RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="yaw_pid.kp",
            direction=Direction.INCREASE,
            weight=0.40,
            rationale=(
                "Tek motor itki kaybındaki asimetrik yaw bozulması hızla bastırılır; "
                "rudder_saturation_crosswind kök nedeni aynı hedefi paylaşır ve "
                "birleşir."
            ),
            source_cause=RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
        ),
    ),
    RCA_LATE_FLARE: (
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="flare_pid.kp",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "Flare fazında pitch kazancı yükseltilerek oturma hızı kontrolü erken "
                "güçlenir; sert iniş (G > 3.0) burada kontrol kaynağıdır (kural 3')."
            ),
            source_cause=RCA_LATE_FLARE,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_STRUCTURE,
            target_param="flare.trigger_altitude_m",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "Yapı değişikliği: flare tetikleme irtifası yükseltilerek manevraya "
                "daha erken başlanır; kazanç tek başına yetmezse blok eklenir "
                "(karar 12: kazanç + yapı)."
            ),
            source_cause=RCA_LATE_FLARE,
        ),
    ),
    RCA_RUDDER_SATURATION_CROSSWIND: (
        EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="tail.volume_ratio",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "Yan rüzgârda pistten çıkmanın gövde kaynağı kuyruk yetkisizliğidir: "
                "kuyruk hacim oranı limit kutusunun (0.5-1.2) üst bandına büyütülerek "
                "25+ kt rüzgâra ekstra dümen yetkisi sağlanır."
            ),
            source_cause=RCA_RUDDER_SATURATION_CROSSWIND,
        ),
        EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="rudder.area",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "Dümen yüzeyi büyütülür (karar 14: kontrol yüzeyi boyutları "
                "evrimleşir); doyuma giden yönlendirme talebi artırılmış alanda "
                "karşılanır."
            ),
            source_cause=RCA_RUDDER_SATURATION_CROSSWIND,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="yaw_pid.kp",
            direction=Direction.INCREASE,
            weight=0.40,
            rationale=(
                "Yardımcı kontrol katkısı: yönlendirme kazancı yükseltilerek doyum "
                "eşiği geç erişilir; kök neden fiziksel olduğundan gövde "
                "aksiyonları önceliklidir (plan.md §4 dalı)."
            ),
            source_cause=RCA_RUDDER_SATURATION_CROSSWIND,
        ),
    ),
    RCA_TAILSTRIKE_HIGH_WEIGHT: (
        EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="landing_gear.height",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "MTOW+%20 kütlede rotasyonda kuyruk teması: iniş takımı boyu limit "
                "kutusunun (1.2-2.6 m) üst bandına uzatılarak rotasyon sırasında "
                "kuyruğa yerden kontrol açısı kazandırılır."
            ),
            source_cause=RCA_TAILSTRIKE_HIGH_WEIGHT,
        ),
        EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="wing.area",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "27.9 m² taban kanat alanı ağır kütlede yetersiz kaldırma üretir ve "
                "rotasyonu geciktirir: limit kutusu (20-40 m²) içinde alan artışı "
                "erken rotasyon sağlar."
            ),
            source_cause=RCA_TAILSTRIKE_HIGH_WEIGHT,
        ),
        EvolutionAction(
            action_type=ActionType.WEIGHT_BUDGET,
            target_param="payload.margin_kg",
            direction=Direction.DECREASE,
            weight=0.40,
            rationale=(
                "Kütle bileşeninden katkı: MTOW+%20 bandında payload marjı ve kütle "
                "dağılımı (CG dahil) yeniden değerlendirilir; F-16U dönüşümünde "
                "(pilot -136 kg / otonomi +45 kg) tailstrike dostu yöne çekilir."
            ),
            source_cause=RCA_TAILSTRIKE_HIGH_WEIGHT,
        ),
    ),
    RCA_TRAJECTORY_TRACKING_WEAKNESS: (
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="roll_pid.kp",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "Yörünge sapması iç döngü yan kanal kazancı ile düzeltilir; görev "
                "hedefi kaçırma takip zayıflığının birincil kontrol imzasıdır "
                "(kural 4)."
            ),
            source_cause=RCA_TRAJECTORY_TRACKING_WEAKNESS,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="heading_pid.kp",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "Dış döngü rota (heading) kazancı artırılarak yol noktası sapması "
                "daha agresif kapatılır; iç-dış döngü çifti PX4 ikiz kazanç "
                "ağacına (autopilot_def.structure.blocks) işaret eder."
            ),
            source_cause=RCA_TRAJECTORY_TRACKING_WEAKNESS,
        ),
    ),
    RCA_WIND_SHEAR_ENERGY_MGMT: (
        EvolutionAction(
            action_type=ActionType.MISSION_PROFILE,
            target_param="approach.speed_margin_kt",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "Shear katmanında enerji marjı: yaklaşma hızına rüzgâr kesmesi payı "
                "eklenerek ani enerji kaybına karşı hız tamponu korunur."
            ),
            source_cause=RCA_WIND_SHEAR_ENERGY_MGMT,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="throttle_pid.kp",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "Gaz kanalı tepkisi hızlandırılır; ani enerji kayıplarında itki "
                "düzeltmesi gecikmeden devreye girer (F100 29k lbf yetki bandı)."
            ),
            source_cause=RCA_WIND_SHEAR_ENERGY_MGMT,
        ),
        EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="wing.area",
            direction=Direction.INCREASE,
            weight=0.40,
            rationale=(
                "Kaldırma marjı: alan artışı aynı yaklaşımda daha düşük hıza izin "
                "verir; tailstrike_high_weight kök nedeni aynı hedefi paylaşır ve "
                "birleşir."
            ),
            source_cause=RCA_WIND_SHEAR_ENERGY_MGMT,
        ),
    ),
    # --- W4 genişlemesi (plan.md w4_five_agent_plan.md §2c/§3) ---------------
    # Kalıntı outcome reason'ları (a4 üretimi: no_touchdown_float /
    # goaround_abort / shear_energy_unmanaged / crash) için yeni etiket
    # satırları. Yeni hedef dizgileri plan §3 tablosuyla birebir pinli:
    # ``fw.approach_speed_kt`` (a5 kazanç yolu), ``wing.structural_margin``
    # (a2 yolu), ``profile.approach_speed`` (a3 yolu). Bu dalda yalnız a2
    # apply'ı canlıdır; uğramayan modüllerde aksiyon ``skipped``/
    # ``pending`` düşer — mevcut davranış, değiştirilmez.
    RCA_FLARE_SPEED_LAW: (
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="fw.approach_speed_kt",
            direction=Direction.DECREASE,
            weight=0.90,
            rationale=(
                "Temassız float'ın kontrol kaynağı yüksek yaklaşma hızıdır: ikiz "
                "yaklaşma/flare hız referansı 204-216 kt bandından görev yaklaşma "
                "hızına (150-165 kt hedef bandı, W4 §2b) çekilir (a5 kazanç yolu)."
            ),
            source_cause=RCA_FLARE_SPEED_LAW,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_STRUCTURE,
            target_param="flare.speed_law_block",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "Yapı değişikliği: flare penceresine yaklaşma-hız yasası bloğu "
                "eklenir; kazanç tek başına hız referansını taşımazsa yasa kontrol "
                "ağacına yazılır (karar 12: kazanç + yapı)."
            ),
            source_cause=RCA_FLARE_SPEED_LAW,
        ),
    ),
    RCA_APPROACH_ENERGY_EXCESS: (
        EvolutionAction(
            action_type=ActionType.MISSION_PROFILE,
            target_param="profile.approach_speed",
            direction=Direction.DECREASE,
            weight=0.90,
            rationale=(
                "Fazladan yaklaşma enerjisi kaynakta kırpılır: görev profilinin "
                "yaklaşma hızı düşürülerek ikiz ve özet hatlara tek kaynaklı hız "
                "referansı sağlanır (a3 profil yolu)."
            ),
            source_cause=RCA_APPROACH_ENERGY_EXCESS,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="throttle_pid.kp",
            direction=Direction.INCREASE,
            weight=0.40,
            rationale=(
                "Yardımcı: fazladan enerjide gaz kanalı tepkisi hızlanır; "
                "wind_shear_energy_mgmt kök nedeni aynı hedefi paylaşır ve "
                "birleşir."
            ),
            source_cause=RCA_APPROACH_ENERGY_EXCESS,
        ),
    ),
    RCA_LATERAL_ENERGY_MGMT: (
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="heading_pid.kp",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "GA'ya kaçışın yanal izi dış döngü rota kazancı ile erken "
                "kapatılır; sapma > 200 m bandında yanal enerji birikimi "
                "birincil kontrol imzasıdır (kural 7)."
            ),
            source_cause=RCA_LATERAL_ENERGY_MGMT,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="roll_pid.kp",
            direction=Direction.INCREASE,
            weight=0.60,
            rationale=(
                "Destekleyici: iç döngü yanal kanal kazancı artırılarak GA "
                "geçişinde yuvarlanma salınımı bastırılır; "
                "trajectory_tracking_weakness kök nedeni aynı hedefi paylaşır ve "
                "birleşir."
            ),
            source_cause=RCA_LATERAL_ENERGY_MGMT,
        ),
    ),
    RCA_SHEAR_ENERGY_MGMT: (
        EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="wing.structural_margin",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "Shear dalışında dinamik basınç yükü kanat yapısal marjını "
                "eritir: marj optimize_wing impose_structural yoluyla artırılır "
                "(a2 yolu; limit kutusu kanat bandında kalır)."
            ),
            source_cause=RCA_SHEAR_ENERGY_MGMT,
        ),
        EvolutionAction(
            action_type=ActionType.MISSION_PROFILE,
            target_param="profile.approach_speed",
            direction=Direction.DECREASE,
            weight=0.60,
            rationale=(
                "Destekleyici: shear katmanına girişte profil yaklaşma hızı "
                "düşürülerek dalışa beslenen enerji kaynakta kırpılır; "
                "approach_energy_excess kök nedeni aynı hedefi paylaşır ve "
                "birleşir."
            ),
            source_cause=RCA_SHEAR_ENERGY_MGMT,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="throttle_pid.kp",
            direction=Direction.INCREASE,
            weight=0.40,
            rationale=(
                "Yardımcı: aşırı hızda gaz kesme tepkisi hızlanır; "
                "wind_shear_energy_mgmt / approach_energy_excess aynı hedefi "
                "paylaşır ve birleşir."
            ),
            source_cause=RCA_SHEAR_ENERGY_MGMT,
        ),
    ),
    RCA_HEAVY_SHEAR_CRASH: (
        EvolutionAction(
            action_type=ActionType.AIRFRAME_GEOMETRY,
            target_param="wing.structural_margin",
            direction=Direction.INCREASE,
            weight=0.90,
            rationale=(
                "Kazanın yapısal okuması: ağır shear yükü altında kanat marjı "
                "optimize_wing impose_structural yoluyla artırılır (a2 yolu; "
                "shear_energy_mgmt kök nedeni aynı hedefi paylaşır ve birleşir)."
            ),
            source_cause=RCA_HEAVY_SHEAR_CRASH,
        ),
        EvolutionAction(
            action_type=ActionType.MISSION_PROFILE,
            target_param="profile.approach_speed",
            direction=Direction.DECREASE,
            weight=0.60,
            rationale=(
                "Destekleyici: dalışa beslenen yaklaşma enerjisi profil hız "
                "sınırıyla kırpılır; aynı hedefi paylaşan etiketlerle birleşir."
            ),
            source_cause=RCA_HEAVY_SHEAR_CRASH,
        ),
        EvolutionAction(
            action_type=ActionType.AUTOPILOT_GAIN,
            target_param="throttle_pid.kp",
            direction=Direction.INCREASE,
            weight=0.40,
            rationale=(
                "Yardımcı: aşırı hızda gaz kesme tepkisi hızlanır; aynı hedefi "
                "paylaşan etiketlerle birleşir (F100 29k lbf yetki bandı)."
            ),
            source_cause=RCA_HEAVY_SHEAR_CRASH,
        ),
    ),
}


RCA_ALIASES: dict[str, str] = {
    # Şeffaf kısaltma haritası: tam RCA etiketi yerine geçen takma adlar.
    # Tam etiketler zaten kabul edilir; buradakiler ek rahatlıktır.
    "crosswind": RCA_RUDDER_SATURATION_CROSSWIND,
    "engine_out": RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
    "flare": RCA_LATE_FLARE,
    "shear": RCA_WIND_SHEAR_ENERGY_MGMT,
    "tailstrike": RCA_TAILSTRIKE_HIGH_WEIGHT,
    "tracking": RCA_TRAJECTORY_TRACKING_WEAKNESS,
    "wind_shear": RCA_WIND_SHEAR_ENERGY_MGMT,
}


_ROUTING_LABELS: dict[ActionType, str] = {
    # explain çıktısındaki yönlendirme etiketleri (plan.md §14.1 üretici->tüketici).
    ActionType.AIRFRAME_GEOMETRY: "GÖVDE -> A2 (AeroSandbox)",
    ActionType.AUTOPILOT_GAIN: "OTOPİLOT-KAZANÇ -> A5 (PX4)",
    ActionType.AUTOPILOT_STRUCTURE: "OTOPİLOT-YAPI -> A5 (PX4)",
    ActionType.MISSION_PROFILE: "GÖREV PROFİLİ -> A3/A1",
    ActionType.WEIGHT_BUDGET: "KÜTLE BÜTÇESİ -> A2/A1",
}


def _validate_table() -> None:
    """Tabloyu içe aktarımda doğrular: birebir etiket eşleşmesi ve ağırlıklar.

    ``ACTION_TABLE`` anahtarları ``metrics.engine`` RCA etiketleriyle birebir
    eşleşmek zorundadır (yeni etiket eklenirse tablonun da güncellenmesi
    import anında yakalanır).
    """
    expected = {
        RCA_APPROACH_ENERGY_EXCESS,
        RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT,
        RCA_FLARE_SPEED_LAW,
        RCA_HEAVY_SHEAR_CRASH,
        RCA_LATERAL_ENERGY_MGMT,
        RCA_LATE_FLARE,
        RCA_RUDDER_SATURATION_CROSSWIND,
        RCA_SHEAR_ENERGY_MGMT,
        RCA_TAILSTRIKE_HIGH_WEIGHT,
        RCA_TRAJECTORY_TRACKING_WEAKNESS,
        RCA_WIND_SHEAR_ENERGY_MGMT,
    }
    if set(ACTION_TABLE) != expected:
        raise RuntimeError("ACTION_TABLE anahtarları engine RCA etiketleriyle birebir değil")
    dangling = {alias for alias, target in RCA_ALIASES.items() if target not in ACTION_TABLE}
    if dangling:
        raise RuntimeError(f"RCA_ALIASES bilinmeyen etikete gidiyor: {sorted(dangling)}")
    for label, actions in ACTION_TABLE.items():
        if not 1 <= len(actions) <= 3:
            raise RuntimeError(f"{label}: aksiyon sayısı 1-3 bandı dışında")
        for action in actions:
            if not 0.0 < action.weight <= 1.0:
                raise RuntimeError(f"{label}: ağırlık (0, 1] dışında: {action.weight}")
            if action.source_cause != label:
                raise RuntimeError(f"{label}: source_cause etiketle uyuşmuyor")


_validate_table()


def _unique(values: Iterable[str]) -> list[str]:
    """Sırayı koruyarak tekilleştirir (birleşik gerekçe/kaynak dizgileri için)."""
    return list(dict.fromkeys(values))


def _collect_causes(evidence: dict[str, Any]) -> list[str]:
    """Kanıt sözlüğünden kök neden etiketlerini toplar, doğrular, tekilleştirir.

    ``root_causes`` (düz etiket listesi) ve ``rca`` (evaluate çıktısındaki
    ``{"physical": [...], "control": [...]}`` kaydı) birlikte desteklenir;
    ikisi birden verilirse birleştirilir. Ne ``root_causes`` ne ``rca``
    anahtarı yoksa ``ValueError`` fırlatılır (sessiz boş aksiyon listesi
    döngüyü yanlış iyimser yapmaz).
    """
    has_key = ("root_causes" in evidence) or ("rca" in evidence)
    if not has_key:
        raise ValueError("kanıtta kök neden anahtarı yok: 'root_causes' ya da 'rca' gerekli")
    causes: list[str] = []

    raw_causes = evidence.get("root_causes")
    if raw_causes is not None:
        if not isinstance(raw_causes, (list, tuple)):
            raise TypeError(f"'root_causes' liste olmalı; gelen: {type(raw_causes).__name__}")
        for cause in raw_causes:
            if not isinstance(cause, str):
                raise TypeError(f"kök neden etiketi dizge olmalı: {cause!r}")
            causes.append(cause)

    raw_rca = evidence.get("rca")
    if raw_rca is not None:
        if not isinstance(raw_rca, dict):
            raise TypeError(f"'rca' sözlük olmalı; gelen: {type(raw_rca).__name__}")
        for key in ("physical", "control"):
            values = raw_rca.get(key)
            if values is None:
                continue
            if not isinstance(values, (list, tuple)):
                raise TypeError(f"'rca.{key}' liste olmalı; gelen: {type(values).__name__}")
            for cause in values:
                if not isinstance(cause, str):
                    raise TypeError(f"rca.{key} etiketi dizge olmalı: {cause!r}")
                causes.append(cause)

    return _unique(causes)


def _validated_success_rate(evidence: dict[str, Any]) -> float | None:
    """Başarı oranını (verilmişse) doğrular ve döndürür.

    ``success_rate`` ya da ``full_success_rate`` anahtarı kabul edilir (0-1
    bandı dışındaki değerler reddedilir). Ağırlık tablosu bugün statiktir:
    bu alan davranışı değiştirmez, A1 nesil raporu için bağlamdır. Faz 2'de
    kanıt-temelli ağırlık kalibrasyonunun girdisi olacaktır (bkz. README).
    """
    value = evidence.get("success_rate", evidence.get("full_success_rate"))
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"success_rate sayısal olmalı; gelen: {value!r}")
    rate = float(value)
    if not 0.0 <= rate <= 1.0:
        raise ValueError(f"success_rate 0-1 bandında olmalı: {rate}")
    return rate


def _resolve_label(label: str) -> str:
    """Etiketi ACTION_TABLE anahtarına çözümler; bilinmeyende ValueError."""
    if label in ACTION_TABLE:
        return label
    alias_target = RCA_ALIASES.get(label)
    if alias_target is not None:
        return alias_target
    raise ValueError(
        f"bilinmeyen kök neden etiketi: {label!r} "
        f"(bilinen: {sorted(ACTION_TABLE)} / takma adlar: {sorted(RCA_ALIASES)})"
    )


def _merge_actions(actions: list[EvolutionAction]) -> list[EvolutionAction]:
    """Çakışan hedefleri birleştirir: aynı (tür, hedef) tek aksiyonda toplanır.

    İki kök neden aynı hedef parametreyi işaret ederse ağırlıklar toplanır
    (tavan 1.0), gerekçeler birleşir ve ``source_cause`` etiketler
    ``" + "`` ile birleşir. Aynı hedefte çelişen yön bulunamaz (tablo
    tutarlılığı); bulunursa ``ValueError`` fırlatılır.
    """
    groups: dict[tuple[ActionType, str], list[EvolutionAction]] = {}
    for action in actions:
        groups.setdefault((action.action_type, action.target_param), []).append(action)

    merged: list[EvolutionAction] = []
    for (action_type, target_param), group in groups.items():
        directions = {action.direction for action in group}
        if len(directions) != 1:
            raise ValueError(
                f"çelişen yön aynı hedefte birleşemez: {action_type}.{target_param}"
            )
        merged.append(
            EvolutionAction(
                action_type=action_type,
                target_param=target_param,
                direction=directions.pop(),
                weight=min(1.0, sum(action.weight for action in group)),
                rationale=" | ".join(_unique(action.rationale for action in group)),
                source_cause=" + ".join(sorted(_unique(a.source_cause for a in group))),
            )
        )
    return merged


def recommend(evidence: dict[str, Any]) -> list[EvolutionAction]:
    """Kök neden kanıtını evrim aksiyonlarına çevirir (plan.md §4 Adım 6).

    ``evidence`` alanları:

    * ``root_causes`` — RCA etiket dizgileri listesi (tam etiket ya da
      ``RCA_ALIASES`` takma adı; örn. ``"tailstrike"``).
    * ``rca`` — alternatif kanıt biçimi: ``evaluate`` çıktısındaki
      ``{"physical": [...], "control": [...]}`` kaydı.
    * ``success_rate`` / ``full_success_rate`` — opsiyonel 0-1 bağlam;
      bugün doğrulanır ama ağırlıkları değiştirmez (tablo statiktir).

    Davranış: her etiketin tablo aksiyonları toplanır, aynı (tür, hedef)
    çifti birleştirilir (ağırlık toplamı, tavan 1.0; gerekçe birleşik),
    sonuç ağırlığa göre azalan, eşitlikte (tür, hedef) alfabetik sıralanır.

    Bilinmeyen etiket ``ValueError``; tip ihlali ``TypeError`` fırlatır.
    Boş etiket listesi boş liste döndürür (aksiyon üretme = döngünün bu
    turda gövdeyi ya da otopilotu değiştirmemesi).

    Örnek::

        recommend({"root_causes": ["tailstrike"], "success_rate": 0.97})
    """
    if not isinstance(evidence, dict):
        raise TypeError(f"evidence sözlük olmalı; gelen: {type(evidence).__name__}")
    causes = _collect_causes(evidence)
    _validated_success_rate(evidence)

    collected: list[EvolutionAction] = []
    for cause in causes:
        collected.extend(ACTION_TABLE[_resolve_label(cause)])
    if not collected:
        return []

    merged = _merge_actions(collected)
    return sorted(
        merged,
        key=lambda action: (-action.weight, str(action.action_type), action.target_param),
    )


def explain(actions: list[EvolutionAction]) -> str:
    """Aksiyon listesini insan-okur Türkçe özete çevirir (A1 nesil raporu).

    Liste olduğu gibi numaralandırılır (sıralama sorumluluğu üretendedir;
    ``recommend`` zaten ağırlığa göre sıralı döner). Her satır yönlendirme
    etiketi, hedef parametre, yön, ağırlık, gerekçe ve kaynak kök nedeni
    gösterir. Liste boşsa döngünün neden hareketsiz kaldığını söyler.

    Liste dışı girdi ya da ``EvolutionAction`` dışı öğe ``TypeError``.
    """
    if not isinstance(actions, (list, tuple)):
        raise TypeError(f"actions liste olmalı; gelen: {type(actions).__name__}")
    for action in actions:
        if not isinstance(action, EvolutionAction):
            raise TypeError(f"aksiyon EvolutionAction olmalı: {action!r}")
    if not actions:
        return (
            "Evrim aksiyonu üretilmedi: kök neden etiketi yok ya da etiketler "
            "aksiyona dönüşmedi; döngü bu nesilde gövdeyi ya da otopilotu değiştirmez."
        )

    lines = [f"Evrim aksiyon özeti ({len(actions)} aksiyon):"]
    for index, action in enumerate(actions, start=1):
        route = _ROUTING_LABELS[action.action_type]
        move = "ARTIR" if action.direction is Direction.INCREASE else "AZALT"
        lines.append(
            f"{index:2d}. [{route}] {action.target_param} {move} "
            f"(ağırlık {action.weight:.2f}) {action.rationale} "
            f"[kaynak: {action.source_cause}]"
        )
    return "\n".join(lines)
