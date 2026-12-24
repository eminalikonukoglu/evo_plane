"""Evrim aksiyonunu gövdeye uygulama + XML geri-dönüşüm kanıtı — A2 (Faz 2).

plan.md §4/§7 zincirinin gövde tarafındaki kapanışı: A7 ``recommend`` kök
neden kanıtından ``EvolutionAction`` listesi üretir (metrics/actions.py);
bu modül o aksiyonları **gerçekten** ``AircraftDefinition`` alanlarına
uygular ve sonucu JSBSim XML geri-dönüşümüyle kanıtlar::

    RCA (metrics.engine) → aksiyon (metrics.actions) → gövde (bu modül)
        → export_f16_variant → JSBSim load_model → XML'de alan kanıtı

Kapsam:

* ``ACTION_TARGET_MAP`` — A7 hedef dizgesi (``EvolutionAction.target_param``)
  → gövde alan yolu eşlemesi; A7 ``ACTION_TABLE``'ındaki 16 aksiyonun **tam
  kapsamını** taşır: gövde hedefleri bugün uygulanır, otopilot hedefleri
  A5'e, görev profili hedefleri A3/A1'e aittir, kütle bütçesi hedefi sözleşme
  alanı bekler (Faz 2+). ``coverage_table()`` bu kapsamı makine-okur listeler.
* ``ENGINE_TARGET_MAP`` — motor itki hedefleri (``engine.thrust``,
  ``engine.spool_tau``, ``engine.sfc``): A7 tablosunda henüz RCA üretmediği
  itki kolları ayrı haritada **gerçek** ``Engine`` alanlarına bağlanır ve
  ``export_f16_variant(engine_patch=True)`` ile motor XML'ine yazılır.
* ``apply_actions`` — ağırlığa göre ölçeklenen **küçük** göreli adımlarla
  alan güncellemesi; sabit limit kutusu (plan.md §2 karar 15) aşılamaz,
  kırpmalar ``ApplyResult.clamped``'e raporlanır, sahiplik dışı aksiyonlar
  ``ApplyResult.skipped``'e gerekçesiyle düşer.
* ``roundtrip_verify`` — uygulanan tanımı ``export_f16_variant`` ile gerçek
  f16.xml şablonundan *self-contained* JSBSim model dizinine aktarır, yazılan
  XML'i alan beklentileriyle doğrular (``verify_variant``) ve jsbsim
  kuruluysa ``load_model`` ile gerçekten yükler (``jsbsim_loaded`` kanıtı).

Adım boyu gerekçesi ("küçük adımlar, evrim yakınsaması"): nesil başına
geometri değişimi %2-%5 bandında sınırlandırılır — (1) Monte Carlo metrik
gürültüsü aksiyon etkisini maskelemez ya da tersine çevirmez, (2) Faz 3
gradyan optimizasyonu her nesilde güncel adaya yakın bir noktadan başlar,
(3) kötü bir aksiyon bir sonraki nesilde ters yönde küçük adımla
düzeltilebilir. Ağırlık (0-1) adımı yalnızca bu banda içinde ölçekler:
birincil aksiyon (0.90) bandın tepesine yakın, yardımcı (0.40) dibine yakın
etkir; ``recommend`` birleşmesi aynı hedefi tek aksiyonda topladığından
etkiler üst üste binmez.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import shutil
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from math import isclose, isfinite
from pathlib import Path
from typing import Any

from metrics.actions import (
    ACTION_TABLE,
    ActionType,
    Direction,
    EvolutionAction,
)

from .conversion import F16_GEN0_SOURCE
from .definition import AircraftDefinition, Engine, Geometry, Mass
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox
from .xml_export import (
    ENGINE_SFC_SCALE_BAND,
    ENGINE_SPOOL_TAU_BAND_S,
    ENGINE_THRUST_SCALE_BAND,
    GEN0_SPOOL_TAU_S,
    bypass_ratio_from_spool_tau,
    export_f16_variant,
    jsbsim_model_name,
    locate_f16_xml,
    locate_stock_engine_xml,
    verify_variant,
)

__all__ = [
    "ACTION_TARGET_MAP",
    "ENGINE_TARGET_MAP",
    "GRADIENT_WING_TARGETS",
    "MAX_ABS_SIGNED_STEP",
    "MAX_STEP_SCALE",
    "MIN_STEP_SCALE",
    "AppliedAction",
    "ApplyResult",
    "ClampedAction",
    "SkippedAction",
    "TargetSpec",
    "apply_actions",
    "coverage_table",
    "roundtrip_verify",
]

#: Etkin adım çarpanı bandı ve güvenlik tavanı (W9-B2). Varsayılan 1.0
#: geriye uyumludur; durgunluk boost merdiveni (×1/×2/×3/×4) apply katmanına
#: ``step_scale`` ile geçer: ``signed_step = yön × ağırlık × adım_boyu ×
#: step_scale``. En büyük adım boyu ±%5, weight ≤ 1, step_scale ≤ 4 →
#: |signed_step| ≤ 0.20 < 0.40 (taşma/negatiflik imkânsız).
MIN_STEP_SCALE: float = 0.25
MAX_STEP_SCALE: float = 4.0
MAX_ABS_SIGNED_STEP: float = 0.40

#: Gradyan kanat bacağını (``optimize_wing`` → ``apply_optimized``) tetikleyen
#: A7 hedefleri (W9-B2): ``wing.area`` küçük-adım + gradyanla yönetilir;
#: ``wing.structural_margin`` sözleşme alanı değildir (apply_actions doğrudan
#: yazmaz) — canlı yolu evolve_generation gradyan bacağıdır
#: (``run0._wing_gradient_leg``; ``impose_structural=True``).
GRADIENT_WING_TARGETS: frozenset[str] = frozenset({"wing.area", "wing.structural_margin"})

#: xml_export ile aynı birim sabitleri (JSBSim İngiliz birimleri ↔ sözleşme SI).
#: Burada yerel tutulur; xml_export'un özel (alt çizgili) adları import edilmez.
_FT2_PER_M2: float = 1.0 / 0.09290304  # m² başına feet²
_FT_PER_M: float = 1.0 / 0.3048  # metre başına feet
_KG_PER_LB: float = 1.0 / 0.45359237  # kg başına pound

#: Delta eşikleri: mutlak/karşılıklı toleranslar (float gürültüsüne karşı).
_DELTA_ABS_TOL: float = 1e-12
_XML_REL_TOL: float = 1e-4  # XML değerleri 4 ondalık basamağa yazılır
_XML_ABS_TOL: float = 1e-3

#: ``geometry.gear_height_m`` delta alanı. XML kanıtı çoklu kontak kanıtıdır
#: (``ground_reactions`` BOGEY z oran-ölçeklemesi) ve ``_XML_PROOF_SPECS``
#: kalıbına (tek düğüm + sabit çarpan) uymaz — ``_gear_xml_proof`` özel işler.
_GEAR_FIELD_PATH: str = "geometry.gear_height_m"

#: Gen 0 sözleşme iniş takımı boyu (m); XML z ölçek çarpanının ankrajı.
#: xml_export'un özel adı import edilmez (modül başındaki kural); aynı
#: kaynaktan (``F16_GEN0_SOURCE``) yerel sabit olarak okunur.
_GEN0_GEAR_M: float = float(F16_GEN0_SOURCE["geometry"]["gear_height_m"])

#: İtki kapısı delta alanları. XML kanıtı aircraft XML'de değil **motor
#: dosyasında** aranır (``export_f16_variant(engine_patch=True)``) ve
#: ``_XML_PROOF_SPECS`` kalıbına (tek düğüm + sabit çarpan) uymaz —
#: ``_engine_xml_proof`` özel işler (stok şablonla oran/çarpan denetimi).
_ENGINE_PROOF_FIELDS: frozenset[str] = frozenset(
    {
        "engine.max_thrust_n",
        "engine.spool_tau_s",
        "engine.sfc_scale",
    }
)


@dataclass(frozen=True, slots=True)
class TargetSpec:
    """A7 hedef dizgesinin gövde karşılığı (``ACTION_TARGET_MAP`` kaydı).

    Attributes:
        target_param: A7 ``EvolutionAction.target_param`` dizgesi.
        owner: Sahip yönlendirme etiketi (plan.md §14.1): ``"a2-airframe"``,
            ``"a2-a1-budget"``, ``"a5-autopilot"``, ``"a3-mission"``.
        field_path: ``AircraftDefinition`` üzerinde alan yolu (ör.
            ``"geometry.wing_area_m2"``); bugün uygulanamayan hedefler için
            ``None`` — donmuş sözleşmeye (plan.md §14.3) alan **eklenmez**,
            kapsamı bu kayıt raporlar.
        step_fraction: Birim ağırlık başına göreli adım boyu (ör. 0.02 =
            weight 1.0'da ±%2). Yalnızca ``field_path``'li kayıtlarda anlamlı.
        note: Kapsam notu; ``coverage_table`` ve skip gerekçesi buna düşer.
    """

    target_param: str
    owner: str
    field_path: str | None
    step_fraction: float
    note: str


#: A7 hedef dizgesi → gövde alan yolu eşlemesi. ``metrics.ACTION_TABLE``
#: (6 kök neden × 1-3 aksiyon = 16 aksiyon) içindeki **tüm ayrık hedeflerin**
#: kaydı buradadır: 4 gövde alanı bugün uygulanır; kalan hedeflerin sahipliği
#: ya da sözleşme alanı bekleme durumu ``TargetSpec`` üzerinde raporlanır.
ACTION_TARGET_MAP: dict[str, TargetSpec] = {
    # --- Bugün uygulanan gövde hedefleri (A2 sahipliği) ---------------------
    "wing.area": TargetSpec(
        target_param="wing.area",
        owner="a2-airframe",
        field_path="geometry.wing_area_m2",
        step_fraction=0.02,
        note=(
            "Kanat alanı ±%2/nesil (limit kutusu 20-40 m²); XML'de "
            "metrics/wingarea (FT2) olarak görünür. W9-B2: GRADIENT_WING_TARGETS "
            "üyesi → evolve_generation'da optimize_wing gradyan bacağı da devreye girer."
        ),
    ),
    "landing_gear.height": TargetSpec(
        target_param="landing_gear.height",
        owner="a2-airframe",
        field_path="geometry.gear_height_m",
        step_fraction=0.05,
        note=(
            "İniş takımı boyu ±%5/nesil (limit kutusu 1.2-2.6 m); XML'de "
            "ground_reactions BOGEY kontak z'lerine oran-ölçekle yansır."
        ),
    ),
    "tail.volume_ratio": TargetSpec(
        target_param="tail.volume_ratio",
        owner="a2-airframe",
        field_path="geometry.tail_volume_ratio",
        step_fraction=0.05,
        note=(
            "Kuyruk hacim oranı ±%5/nesil (limit kutusu 0.5-1.2); XML aero "
            "tabloları Faz 2'de parametrik bağlanır."
        ),
    ),
    "rudder.area": TargetSpec(
        target_param="rudder.area",
        owner="a2-airframe",
        field_path="geometry.control_surface_scale",
        step_fraction=0.05,
        note=(
            "Karar 14: kontrol yüzeyi boyutu evrimleşir; dümen alanına "
            "orantılı tek kol geometry.control_surface_scale (0.6-1.6)."
        ),
    ),
    # --- W10 keşif hedefi: kanat süpürme açısı (A7 tablosunda henüz yok) ----
    "wing.sweep": TargetSpec(
        target_param="wing.sweep",
        owner="a2-airframe",
        field_path="geometry.sweep_deg",
        step_fraction=0.04,
        note=(
            "Kanat süpürme açısı ±%4/nesil (limit kutusu 0-45°); keşif "
            "havuzundan gelebilir (A7 ACTION_TABLE'ında henüz satır yok); "
            "XML'de sweep_deg / mesh planform süpürmesiyle izlenir."
        ),
    ),
    # --- Faz 2+ bekleyen A2/A1 hedefleri ------------------------------------
    "payload.margin_kg": TargetSpec(
        target_param="payload.margin_kg",
        owner="a2-a1-budget",
        field_path=None,
        step_fraction=0.0,
        note=(
            "Sözleşmede payload marjı alanı yok; kütle bütçesi A3 "
            "senaryolarında mass_kg ile tüketilir (Faz 2+ kararı bekler)."
        ),
    ),
    # --- W4 §2c/§3 yeni RCA hedefi (canlı A2 yolu designer.optimize) --------
    "wing.structural_margin": TargetSpec(
        target_param="wing.structural_margin",
        owner="a2-airframe",
        field_path=None,
        step_fraction=0.0,
        note=(
            "Yapısal marj sözleşme alanı değildir (donmuş sözleşmeye alan "
            "eklenmez — plan.md §14.3); CANLI A2 yolu evolve_generation gradyan "
            "bacağıdır (W9-B2): GRADIENT_WING_TARGETS → run0._wing_gradient_leg → "
            "optimizer.optimize_wing(impose_structural=True) → apply_optimized "
            "(fate='applied_gradient', yapısal alan deltaları airframe_changed_fields'e "
            "girer). apply_actions doğrudan yazmaz (sözleşmede sayısal alan yok)."
        ),
    ),
    # --- A5 (PX4 ikizi) sahipliğindeki hedefler -----------------------------
    "yaw_pid.kp": TargetSpec(
        target_param="yaw_pid.kp",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 ikiz kazanç ağacı (autopilot_def) — A5 sahipliği.",
    ),
    "roll_pid.kp": TargetSpec(
        target_param="roll_pid.kp",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 ikiz kazanç ağacı (autopilot_def) — A5 sahipliği.",
    ),
    "heading_pid.kp": TargetSpec(
        target_param="heading_pid.kp",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 ikiz kazanç ağacı (autopilot_def) — A5 sahipliği.",
    ),
    "flare_pid.kp": TargetSpec(
        target_param="flare_pid.kp",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 ikiz kazanç ağacı (autopilot_def) — A5 sahipliği.",
    ),
    "throttle_pid.kp": TargetSpec(
        target_param="throttle_pid.kp",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 ikiz kazanç ağacı (autopilot_def) — A5 sahipliği.",
    ),
    "flare.trigger_altitude_m": TargetSpec(
        target_param="flare.trigger_altitude_m",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 kontrol yapı ağacı (blok ekleme) — A5 sahipliği.",
    ),
    "fw.approach_speed_kt": TargetSpec(
        target_param="fw.approach_speed_kt",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note=(
            "İkiz yaklaşma/flare hız referansı (W4 §2b kazanç yolu, 150-165 kt "
            "hedef bandı) — A5 sahipliği."
        ),
    ),
    "flare.speed_law_block": TargetSpec(
        target_param="flare.speed_law_block",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note=(
            "Flare penceresine yaklaşma-hız yasası bloğu (PX4 kontrol yapı "
            "ağacı; karar 12 kazanç+yapı) — A5 sahipliği."
        ),
    ),
    "engine_out.recovery_block": TargetSpec(
        target_param="engine_out.recovery_block",
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 kontrol yapı ağacı (blok ekleme) — A5 sahipliği.",
    ),
    # --- A3/A1 sahipliğindeki hedefler ---------------------------------------
    "engine_out.glide_profile": TargetSpec(
        target_param="engine_out.glide_profile",
        owner="a3-mission",
        field_path=None,
        step_fraction=0.0,
        note="Görev tanımı A3 üretir, A1 onaylar — gövde kapsamı dışı.",
    ),
    "approach.speed_margin_kt": TargetSpec(
        target_param="approach.speed_margin_kt",
        owner="a3-mission",
        field_path=None,
        step_fraction=0.0,
        note="Görev tanımı A3 üretir, A1 onaylar — gövde kapsamı dışı.",
    ),
    "profile.approach_speed": TargetSpec(
        target_param="profile.approach_speed",
        owner="a3-mission",
        field_path=None,
        step_fraction=0.0,
        note=(
            "Görev profili yaklaşma hızı (W4 §2c: fazladan enerji kaynakta "
            "kırpılır) — CANLI A3 yolu scenarios.mission.apply_profile_actions: "
            "YAKLAŞMA fazı hızına approach.speed_margin_kt ile aynı kuralla "
            "uygulanır (adım = ağırlık × 5 kt; bant 40-200 kt); A3 üretir, "
            "A1 onaylar — gövde kapsamı dışı."
        ),
    ),
}

# --- W10: A7 tablosuna eklenen kalan 19 otopilot kazancı (A5 sahipliği) ------
# A7 (W10) ``ACTION_TABLE``'ına kalan 19 PX4 kazancını ekledi; bu hedefler
# gövde alanı DEĞİLDİR (autopilot_def kazanç ağacı, A5
# ``px4_twin.evolve.GAIN_TARGET_MAP``). Harita bütünlüğü
# (``_validate_map``: tablo hedefleri ⊆ ``ACTION_TARGET_MAP``) ve
# ``coverage_table`` burada foreign kayıt bekler; gövde aksiyonu uygulamaz.
_W10_AUTOPILOT_GAIN_TARGETS: tuple[str, ...] = (
    "heading_pid.ki",
    "pitch_alt_pid.kp",
    "pitch_att_pid.ki",
    "pitch_att_pid.kp",
    "pitch_rate_pid.kp",
    "roll_att_pid.ki",
    "roll_att_pid.kp",
    "speedbrake_pid.kp",
    "steer.kcross",
    "steer.kcross_ki",
    "steer_pid.kd",
    "steer_pid.ki",
    "steer_pid.kp",
    "throttle_pid.ki",
    "xtk_pid.kd",
    "xtk_pid.ki",
    "xtk_pid.kp",
    "yaw_head_pid.kp",
    "yaw_pid.ki",
)
for _gain_target in _W10_AUTOPILOT_GAIN_TARGETS:
    ACTION_TARGET_MAP[_gain_target] = TargetSpec(
        target_param=_gain_target,
        owner="a5-autopilot",
        field_path=None,
        step_fraction=0.0,
        note="PX4 ikiz kazanç ağacı (autopilot_def) — A5 sahipliği (W10 kalan kazançlar).",
    )

# --- İtki kapısı hedefleri (ENGINE_TARGET_MAP) ------------------------------
#
# A7 ``ACTION_TABLE``'ında motor itkisi RCA'sı henüz yoktur; itki kolları
# burada AYRI haritada tutulur ki ``set(ACTION_TARGET_MAP)`` sözleşmesi
# (A7 tablosu birebir kapsamı) bozulmasın. ``apply_actions`` araması önce
# ``ACTION_TARGET_MAP``, sonra bu haritaya düşer. Alan yolları ``Engine``
# veri sınıfının gerçek alanlarıdır: ``max_thrust_n`` donmuş sözleşme
# alanıdır; ``spool_tau_s``/``sfc_scale`` sözleşmeye eklenmeyen A2 içi
# evrim kollarıdır (plan.md §14.3 — motor XML'ine ``engine_patch`` ile
# yazılır). A7 itki RCA'sı eklediğinde aksiyon ``AIRFRAME_GEOMETRY`` türüyle
# bu hedeflere akar; harita o gün hazır bekler.
ENGINE_TARGET_MAP: dict[str, TargetSpec] = {
    "engine.thrust": TargetSpec(
        target_param="engine.thrust",
        owner="a2-airframe",
        field_path="engine.max_thrust_n",
        step_fraction=0.02,
        note=(
            "Motor itkisi ±%2/nesil (Gen 0 ankajı 129000 N; thrust_scale "
            "bantı 0.30-1.60, W12.1); XML'de engine/F100-PW-229.xml "
            "milthrust/maxthrust (engine_patch=True)."
        ),
    ),
    "engine.spool_tau": TargetSpec(
        target_param="engine.spool_tau",
        owner="a2-airframe",
        field_path="engine.spool_tau_s",
        step_fraction=0.05,
        note=(
            "N2 spool zaman ölçeği ±%5/nesil (bant 1.6-2.6 sn; Gen 0 1.75 sn "
            "= stok bypass 0.4); XML'de engine bypassratio (ölçülmüş "
            "FGSpoolUp yasası: r = 68/(BPR+3) %/s)."
        ),
    ),
    "engine.sfc": TargetSpec(
        target_param="engine.sfc",
        owner="a2-airframe",
        field_path="engine.sfc_scale",
        step_fraction=0.02,
        note=(
            "Yakıt özgül tüketim ölçeği ±%2/nesil (bant 0.7-1.4; None = 1.0); "
            "XML'de engine tsfc/atsfc (engine_patch=True)."
        ),
    ),
}

#: İtki kollarının uygulama bantları — xml_export üretim bantlarından
#: (``ENGINE_*_BAND``) türetilir; ``engine.max_thrust_n`` LimitBox'ta
#: olmadığından (kutu geometri alanlarıdır) kırpma bu bantlarla yapılır.
_GEN0_MAX_THRUST_N: float = float(F16_GEN0_SOURCE["engine"]["max_thrust_n"])

_ENGINE_BANDS: dict[str, tuple[float, float]] = {
    "engine.max_thrust_n": (
        _GEN0_MAX_THRUST_N * ENGINE_THRUST_SCALE_BAND[0],
        _GEN0_MAX_THRUST_N * ENGINE_THRUST_SCALE_BAND[1],
    ),
    "engine.spool_tau_s": ENGINE_SPOOL_TAU_BAND_S,
    "engine.sfc_scale": ENGINE_SFC_SCALE_BAND,
}

#: ``None`` (atanmamış) itki kollarının Gen 0 baseline değerleri: adım bu
#: değerden itibaren mutlaklaştırılır (``engine.spool_tau_s`` None = stok
#: bypass davranışı; ``engine.sfc_scale`` None = ölçeksiz). Haritada olmayan
#: ``None`` alanlar genel kurala uyar: skip ("opsiyonel alan ve atanmamış").
_ENGINE_FIELD_DEFAULTS: dict[str, float] = {
    "engine.spool_tau_s": GEN0_SPOOL_TAU_S,
    "engine.sfc_scale": 1.0,
}

#: Bu modülün (gövde tarafının) sahiplik türleri; diğer türler skip'e düşer.
_AIRFRAME_OWNED_TYPES: frozenset[ActionType] = frozenset(
    {ActionType.AIRFRAME_GEOMETRY, ActionType.WEIGHT_BUDGET}
)

#: Sahiplik dışı aksiyon türleri için skip gerekçeleri (plan.md §4 dalı).
_FOREIGN_REASONS: dict[ActionType, str] = {
    ActionType.AUTOPILOT_GAIN: "otopilot kazancı A5 (PX4 ikizi) sahipliğindedir",
    ActionType.AUTOPILOT_STRUCTURE: "otopilot yapısı A5 (PX4 ikizi) sahipliğindedir",
    ActionType.MISSION_PROFILE: "görev profili A3 üretir, A1 onaylar",
}

#: Uygulanabilir bölümler ve veri sınıfları (alan adı doğrulaması için).
_SECTIONS: dict[str, type[Geometry | Mass | Engine]] = {
    "geometry": Geometry,
    "mass": Mass,
    "engine": Engine,
}


@dataclass(frozen=True, slots=True)
class AppliedAction:
    """Limit kutusuna çarpmadan uygulanan tek aksiyonun kaydı.

    Attributes:
        target_param: A7 hedef dizgesi.
        field_path: Güncellenen alan yolu (ör. ``"geometry.wing_area_m2"``).
        action_type: Aksiyon türü (A7 ``ActionType``).
        direction: Uygulanan yön (A7 ``Direction``).
        weight: Aksiyon ağırlığı (0-1).
        signed_step: Etkili işaretli göreli adım (yön × ağırlık × adım boyu).
        before: Uygulama öncesi alan değeri.
        after: Uygulama sonrası alan değeri (limit kutusu içinde).
    """

    target_param: str
    field_path: str
    action_type: ActionType
    direction: Direction
    weight: float
    signed_step: float
    before: float
    after: float


@dataclass(frozen=True, slots=True)
class ClampedAction:
    """Sabit limit kutusuna çarpıp kırpılan tek aksiyonun kaydı.

    İstenen değer kutu sınırının dışındaysa değer sessizce kenara itilmez:
    istenen ve uygulanan değer ikisi de raporlanır (plan.md §2 karar 15'in
    "ihlal sessizce sıkıştırılmaz" ilkesinin uygulama tarafındaki karşılığı).

    Attributes:
        target_param: A7 hedef dizgesi.
        field_path: Güncellenen alan yolu.
        action_type: Aksiyon türü (A7 ``ActionType``).
        direction: Uygulanan yön (A7 ``Direction``).
        weight: Aksiyon ağırlığı (0-1).
        signed_step: Etkili işaretli göreli adım.
        before: Uygulama öncesi alan değeri.
        requested: Limit kutusu öncesi istenen değer (kutu dışı olabilir).
        applied: Kutu sınırına kırpılmış uygulanan değer.
        bound: Hangi sınırın vurulduğuğu: ``"low"`` ya da ``"high"``.
    """

    target_param: str
    field_path: str
    action_type: ActionType
    direction: Direction
    weight: float
    signed_step: float
    before: float
    requested: float
    applied: float
    bound: str


@dataclass(frozen=True, slots=True)
class SkippedAction:
    """Uygulanamayan tek aksiyonun kaydı (gerekçe zorunlu).

    Sahiplik dışı türler (``AUTOPILOT_*`` → A5, ``MISSION_PROFILE`` → A3/A1)
    ve sözleşme alanı bekleyen hedefler buraya düşer; sayıları
    ``ApplyResult.skipped`` üzerinden nesil günlüğüne taşınır.

    Attributes:
        target_param: A7 hedef dizgesi.
        action_type: Aksiyon türü (A7 ``ActionType``).
        direction: İstenen yön (A7 ``Direction``).
        weight: Aksiyon ağırlığı (0-1).
        reason: Türkçe gerekçe (sahiplik / sözleşme alanı bekleniyor).
    """

    target_param: str
    action_type: ActionType
    direction: Direction
    weight: float
    reason: str


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """``apply_actions`` çıktısı: kayıt listeleri + sonuç tanımı.

    Attributes:
        applied: Limit kutusuna çarpmadan uygulanan aksiyonlar.
        clamped: Kutu sınırına kırpılan aksiyonlar (istenen/applied ikilisiyle).
        skipped: Uygulanamayan aksiyonlar (gerekçeyle).
        definition: Aksiyonların uygulandığı **yeni** tanım; girdi tanımı
            değiştirilmez (girdiyle hiçbir alt nesne paylaşılmaz).
    """

    applied: tuple[AppliedAction, ...]
    clamped: tuple[ClampedAction, ...]
    skipped: tuple[SkippedAction, ...]
    definition: AircraftDefinition


def _as_definition(value: AircraftDefinition | dict[str, Any], arg: str) -> AircraftDefinition:
    """Tanım girdisini normalleştirir: sözlükse katı biçimde ayrıştırır."""
    if isinstance(value, AircraftDefinition):
        return value
    if isinstance(value, dict):
        return AircraftDefinition.from_dict(value)
    raise TypeError(
        f"{arg} AircraftDefinition ya da şema sözlüğü olmalı; gelen: {type(value).__name__}"
    )


def _validate_map() -> None:
    """Haritaları içe aktarımda doğrular (A7 tablosu + alan yolu düzeni).

    1. A7 ``ACTION_TABLE``'ındaki her hedef dizgesi ``ACTION_TARGET_MAP``'te
       kayıtlı olmalı — A7 yeni hedef eklediğinde eksik kayıt import anında
       yakalanır.
    2. ``ENGINE_TARGET_MAP`` hedefleri ``ACTION_TARGET_MAP`` ile çakışamaz
       (arama sırası belirsizleşirdi) ve her hedef dizgesi benzersizdir.
    3. Her ``field_path`` bilinen bir bölümde (``geometry``/``mass``/``engine``)
       var olan bir veri alanına işaret etmelidir; ``definition.py`` alan
       adları buradan çapraz denetlenir (hedef: "alan adını TESPİT ET").
    """
    table_targets = {action.target_param for row in ACTION_TABLE.values() for action in row}
    missing = table_targets - set(ACTION_TARGET_MAP)
    if missing:
        raise RuntimeError(
            f"ACTION_TARGET_MAP A7 tablosundaki hedefleri eksik biliyor: {sorted(missing)}"
        )
    overlap = set(ACTION_TARGET_MAP) & set(ENGINE_TARGET_MAP)
    if overlap:
        raise RuntimeError(
            f"ENGINE_TARGET_MAP hedefleri ACTION_TARGET_MAP ile çakışıyor: {sorted(overlap)}"
        )
    for spec in (*ACTION_TARGET_MAP.values(), *ENGINE_TARGET_MAP.values()):
        if spec.field_path is None:
            continue
        section, _, field = spec.field_path.partition(".")
        if (
            section not in _SECTIONS
            or not field
            or field not in (f.name for f in fields(_SECTIONS[section]))
        ):
            raise RuntimeError(
                f"hedef haritası[{spec.target_param!r}] alan yolu tanımsız: {spec.field_path!r}"
            )


def _delta_map(
    definition_before: AircraftDefinition, definition_after: AircraftDefinition
) -> dict[str, dict[str, Any]]:
    """İki tanım arasındaki alan deltalarını sözleşme yollarıyla döndürür.

    Yalnızca değişen alanlar kaydedilir; sayısal alanlarda ``delta`` anahtarı
    taşınır (``after − before``), dizge alanlarında ``delta`` ``None``'dır.
    Kimlik alanları (``aircraft_id``/``generation``/``base_model``) evrim
    yükü taşımadığından dışlanır.
    """
    deltas: dict[str, dict[str, Any]] = {}
    for section in _SECTIONS:
        before_obj = getattr(definition_before, section)
        after_obj = getattr(definition_after, section)
        for f in fields(before_obj):
            before = getattr(before_obj, f.name)
            after = getattr(after_obj, f.name)
            if before == after:
                continue
            path = f"{section}.{f.name}"
            if isinstance(before, (int, float)) and isinstance(after, (int, float)):
                deltas[path] = {
                    "before": before,
                    "after": after,
                    "delta": after - before,
                }
            else:
                deltas[path] = {"before": before, "after": after, "delta": None}
    return deltas


def _lookup_target(target_param: str) -> TargetSpec | None:
    """Hedef dizgesini iki haritada arar (A7 tablosu, sonra itki kapısı)."""
    spec = ACTION_TARGET_MAP.get(target_param)
    return spec if spec is not None else ENGINE_TARGET_MAP.get(target_param)


def _validate_step_scale(value: Any, label: str = "step_scale") -> float:
    """Etkin adım çarpanını [MIN_STEP_SCALE, MAX_STEP_SCALE] bandında doğrular."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} sayısal olmalı; gelen: {value!r}")
    scale = float(value)
    if not isfinite(scale):
        raise ValueError(f"{label} sonlu olmalı; gelen: {value!r}")
    if not MIN_STEP_SCALE <= scale <= MAX_STEP_SCALE:
        raise ValueError(
            f"{label} [{MIN_STEP_SCALE}, {MAX_STEP_SCALE}] dışında: {scale} "
            "(durgunluk boost'u ×1/×2/×3/×4 adım çarpanıdır)"
        )
    return scale


def apply_actions(
    definition: AircraftDefinition | dict[str, Any],
    actions: Sequence[EvolutionAction],
    limit_box: LimitBox | None = None,
    *,
    step_scale: float = 1.0,
) -> ApplyResult:
    """Evrim aksiyonlarını gövde tanımına uygular (plan.md §4 Adım 6, A2 tarafı).

    Her aksiyon için etki büyüklüğü **ağırlıkla ölçeklenen küçük bir göreli
    adımdır**: ``signed_step = yön × ağırlık × adım_boyu`` ve yeni değer
    ``current × (1 + signed_step)``. Adım boyları ``ACTION_TARGET_MAP``'ten
    (kanat alanı ±%2, iniş takımı ±%5, kuyruk hacmi ±%5, kontrol yüzeyi
    ±%5) ve itki kollarında ``ENGINE_TARGET_MAP``'ten (itki ±%2, spool ±%5,
    SFC ±%2) gelir; gerekçe modül docstring'indedir ("küçük adımlar, evrim
    yakınsaması").
    Aksiyonlar **sırayla** uygulanır: aynı hedefe birden fazla aksiyon
    gelirse ikincisi birincinin çıktısı üzerinden hesaplanır (``recommend``
    birleşmesi zaten aynı hedefi tek aksiyonda toplar).

    Kural zinciri:

    1. ``action_type`` gövde sahipliğinde değilse (``AUTOPILOT_GAIN``/
       ``AUTOPILOT_STRUCTURE`` → A5, ``MISSION_PROFILE`` → A3/A1) aksiyon
       ``skipped``'e gerekçesiyle düşer — gövdeye dokunulmaz.
    2. Hedefin sözleşme alanı yoksa (ör. ``payload.margin_kg``) aksiyon
       ``skipped``'e düşer; donmuş sözleşmeye alan **eklenmez** (plan.md
       §14.3 — değişiklik yalnız sürüm artışıyla).
    3. İtki kollarında hedef alan ``None`` (Gen 0 baseline) ise adım baseline
       değerinden itibaren mutlaklaştırılır: ``engine.spool_tau_s`` için
       ``GEN0_SPOOL_TAU_S``, ``engine.sfc_scale`` için 1.0 (``None`` =
       "stok davranış" demektir; ilk adım tanımı açık değere bağlar).
    4. Uygulanabilir aksiyonun istenen değeri sabit limit kutusunun dışına
       çıkarsa (geometri alanları: kutu; itki kolları: ``_ENGINE_BANDS``)
       kutu sınırına kırpılır ve ``clamped``'e raporlanır: istenen değer,
       uygulanan değer ve vurulan sınır birlikte taşınır.

    Args:
        definition: Uygulanacak baz tanım (``AircraftDefinition`` ya da şema
            sözlüğü); **değiştirilmez**.
        actions: A7 aksiyon listesi (genelde ``metrics.actions.recommend``
            çıktısı); ``EvolutionAction`` dışı öğe reddedilir.
        limit_box: Uygulanacak kutu; ``None`` ise ``DEFAULT_LIMIT_BOX``
            (plan.md §2 karar 15: kutu nesiller arası sabittir).
        step_scale: Etkin adım çarpanı (varsayılan 1.0 — geriye uyum);
            durgunluk boost merdiveni ×1/×2/×3/×4'ü apply katmanına taşır.
            ``[MIN_STEP_SCALE, MAX_STEP_SCALE]`` dışı ``ValueError``; etkili
            adım ``MAX_ABS_SIGNED_STEP`` (±%40) tavanını aşamaz.

    Returns:
        ``ApplyResult``: ``applied``/``clamped``/``skipped`` kayıt demetleri ve
        ``definition`` alanında aksiyonların işlendiği yeni tanım. Kimlik
        alanları (``aircraft_id``/``generation``) korunur; nesil artışı
        çağırana (A1) aittir.

    Raises:
        TypeError: ``definition`` sözlük/tanım değilse, ``actions`` liste/
            demet değilse ya da öğeler ``EvolutionAction`` değilse.
        ValueError: Aksiyon ağırlığı (0, 1] bandı dışındaysa.
        RuntimeError: Sonuç tanımı yine de limit kutusu dışına çıkarsa
            (iç değişmez; kutu kırpması bunu normalde imkânsız kılar).
    """
    base = _as_definition(definition, "definition")
    if isinstance(actions, (str, bytes)) or not isinstance(actions, Sequence):
        raise TypeError(f"actions liste/demet olmalı; gelen: {type(actions).__name__}")
    scale = _validate_step_scale(step_scale)
    box = limit_box if limit_box is not None else DEFAULT_LIMIT_BOX
    if not isinstance(box, LimitBox):
        raise TypeError(f"limit_box LimitBox olmalı; gelen: {type(box).__name__}")

    applied: list[AppliedAction] = []
    clamped: list[ClampedAction] = []
    skipped: list[SkippedAction] = []
    updates: dict[str, float] = {}
    box_fields = set(box.field_names())

    for action in actions:
        if not isinstance(action, EvolutionAction):
            raise TypeError(f"aksiyon EvolutionAction olmalı: {action!r}")
        spec = _lookup_target(action.target_param)
        if spec is None:
            skipped.append(
                SkippedAction(
                    target_param=action.target_param,
                    action_type=action.action_type,
                    direction=action.direction,
                    weight=action.weight,
                    reason=(
                        "bilinmeyen hedef: ACTION_TARGET_MAP/ENGINE_TARGET_MAP'te "
                        "kayıt yok"
                    ),
                )
            )
            continue
        if action.action_type not in _AIRFRAME_OWNED_TYPES:
            skipped.append(
                SkippedAction(
                    target_param=action.target_param,
                    action_type=action.action_type,
                    direction=action.direction,
                    weight=action.weight,
                    reason=_FOREIGN_REASONS[action.action_type],
                )
            )
            continue
        if spec.field_path is None:
            skipped.append(
                SkippedAction(
                    target_param=action.target_param,
                    action_type=action.action_type,
                    direction=action.direction,
                    weight=action.weight,
                    reason=spec.note,
                )
            )
            continue
        if not 0.0 < action.weight <= 1.0:
            raise ValueError(f"{action.target_param}: ağırlık (0, 1] dışında: {action.weight}")

        section, field = spec.field_path.split(".")
        source = getattr(base, section)
        current = updates[spec.field_path] if spec.field_path in updates else getattr(source, field)
        if current is None:
            baseline = _ENGINE_FIELD_DEFAULTS.get(spec.field_path)
            if baseline is None:
                skipped.append(
                    SkippedAction(
                        target_param=action.target_param,
                        action_type=action.action_type,
                        direction=action.direction,
                        weight=action.weight,
                        reason=f"{spec.field_path} opsiyonel alan ve atanmamış",
                    )
                )
                continue
            current = baseline

        sign = 1.0 if action.direction is Direction.INCREASE else -1.0
        signed_step = sign * action.weight * spec.step_fraction * scale
        if abs(signed_step) > MAX_ABS_SIGNED_STEP + 1e-12:
            raise ValueError(
                f"{action.target_param}: etkili adım ±%{MAX_ABS_SIGNED_STEP * 100:.0f} "
                f"tavanını aşıyor: {signed_step:.4f} (weight={action.weight}, "
                f"step_scale={scale})"
            )
        requested = current * (1.0 + signed_step)
        final_value = requested
        bound: str | None = None
        if field in box_fields:
            low, high = getattr(box, field)
        elif spec.field_path in _ENGINE_BANDS:
            low, high = _ENGINE_BANDS[spec.field_path]
        else:
            low = high = None
        if low is not None:
            clipped = min(max(requested, low), high)
            if clipped != requested:  # min/max aynı nesneyi döndürür: kırpma yoksa eşit
                final_value = clipped
                bound = "low" if requested < low else "high"
        updates[spec.field_path] = final_value

        common: dict[str, Any] = {
            "target_param": action.target_param,
            "field_path": spec.field_path,
            "action_type": action.action_type,
            "direction": action.direction,
            "weight": action.weight,
            "signed_step": signed_step,
            "before": current,
        }
        if bound is None:
            applied.append(AppliedAction(**common, after=final_value))
        else:
            clamped.append(
                ClampedAction(**common, requested=requested, applied=final_value, bound=bound)
            )

    section_changes: dict[str, dict[str, float]] = {}
    for path, value in updates.items():
        section, field = path.split(".")
        section_changes.setdefault(section, {})[field] = value
    resulting = replace(
        base,
        geometry=replace(base.geometry, **section_changes.get("geometry", {})),
        mass=replace(base.mass, **section_changes.get("mass", {})),
        engine=replace(base.engine, **section_changes.get("engine", {})),
    )
    violations = resulting.validate_limits(box)
    if violations:  # iç değişmez: kutu kırpması bunu imkânsız kılar
        raise RuntimeError(f"uygulama sonrası limit kutusu ihlali: {violations}")
    return ApplyResult(
        applied=tuple(applied),
        clamped=tuple(clamped),
        skipped=tuple(skipped),
        definition=resulting,
    )


@dataclass(frozen=True, slots=True)
class _XmlProofSpec:
    """Değişen bir sözleşme alanının XML karşılığı (Faz 1 patch kapsamı).

    Attributes:
        field_path: Sözleşme alan yolu (``_delta_map`` anahtar biçimi).
        xml_field: Üretilen aircraft XML'inde ``ElementTree.find`` yolu.
        factor: Sözleşme (SI) değerini XML birimine çeviren çarpan.
        note: Kanıtın geçerlilik koşulu notu.
    """

    field_path: str
    xml_field: str
    factor: float
    note: str


#: Faz 1'de XML'e doğrudan patch'lenen alanların kanıt bağları. ``empty_kg``
#: bağının geçerlilik koşulu: nokta-kütle ekleri olmayan dışa aktarım —
#: ``roundtrip_verify`` her zaman payload/avionics 0 ile üretir.
_XML_PROOF_SPECS: tuple[_XmlProofSpec, ...] = (
    _XmlProofSpec(
        field_path="geometry.wing_area_m2",
        xml_field="metrics/wingarea",
        factor=_FT2_PER_M2,
        note="wing_area_m2 → metrics/wingarea (FT2); Faz 1 patch kapsamı.",
    ),
    _XmlProofSpec(
        field_path="geometry.wingspan_m",
        xml_field="metrics/wingspan",
        factor=_FT_PER_M,
        note="wingspan_m → metrics/wingspan (FT); Faz 1 patch kapsamı.",
    ),
    _XmlProofSpec(
        field_path="mass.empty_kg",
        xml_field="mass_balance/emptywt",
        factor=_KG_PER_LB,
        note=(
            "empty_kg → mass_balance/emptywt (LBS); nokta-kütle ekleri "
            "yoksa geçerli (roundtrip export payload/avionics=0 kullanır)."
        ),
    ),
)


def _xml_proofs(deltas: dict[str, dict[str, Any]], aircraft_xml: Path) -> list[dict[str, Any]]:
    """Değişen alanların XML kanıtlarını üretir (değişiklik görünür mü?)."""
    root = ET.parse(aircraft_xml).getroot()
    proofs: list[dict[str, Any]] = []
    for path, change in sorted(deltas.items()):
        if path == _GEAR_FIELD_PATH:
            proofs.append(_gear_xml_proof(change, aircraft_xml))
            continue
        if path in _ENGINE_PROOF_FIELDS:
            proofs.append(_engine_xml_proof(path, change, aircraft_xml))
            continue
        spec = next((s for s in _XML_PROOF_SPECS if s.field_path == path), None)
        if spec is None:
            proofs.append(
                {
                    "field_path": path,
                    "xml_field": None,
                    "before": change["before"],
                    "after": change["after"],
                    "visible": False,
                    "note": (
                        "Faz 1 XML patch kapsamı dışı; parametrik bağlama "
                        "Faz 2'de (aero/FCS tabloları; gear z oran-ölçekli "
                        "kapsamdadır)"
                    ),
                }
            )
            continue
        node = root.find(spec.xml_field)
        if node is None:
            proofs.append(
                {
                    "field_path": path,
                    "xml_field": spec.xml_field,
                    "before": change["before"],
                    "after": change["after"],
                    "visible": False,
                    "note": f"{spec.xml_field} düğümü üretilen XML'de yok",
                }
            )
            continue
        try:
            actual = float((node.text or "").strip())
        except ValueError:
            proofs.append(
                {
                    "field_path": path,
                    "xml_field": spec.xml_field,
                    "before": change["before"],
                    "after": change["after"],
                    "visible": False,
                    "note": f"{spec.xml_field} metni sayısal değil",
                }
            )
            continue
        expected_after = change["after"] * spec.factor
        expected_before = change["before"] * spec.factor
        matches_after = isclose(actual, expected_after, rel_tol=_XML_REL_TOL, abs_tol=_XML_ABS_TOL)
        differs_from_before = not isclose(
            actual, expected_before, rel_tol=_XML_REL_TOL, abs_tol=_XML_ABS_TOL
        )
        proofs.append(
            {
                "field_path": path,
                "xml_field": spec.xml_field,
                "before": change["before"],
                "after": change["after"],
                "expected_xml": expected_after,
                "actual_xml": actual,
                "visible": matches_after and differs_from_before,
                "note": spec.note,
            }
        )
    return proofs


def _gear_xml_proof(change: dict[str, Any], aircraft_xml: Path) -> dict[str, Any]:
    """``geometry.gear_height_m`` deltasının XML kanıtını üretir (çoklu kontak).

    ``export_f16_variant`` takım kontak z'lerini ``s = gear_height_m / gen0``
    oranıyla ölçekler (``xml_export._patch_gear_height``); kanıt, üretilen
    XML'in **her** ``type="BOGEY"`` kontak z'sinin kaynak şablon z'sine bu
    oranı yuvarlama toleransı içinde taşıdığını denetler (burun/ana gruplar
    ayrı satırlar hâlinde tabloda taşınır; STRUCTURE kontaklar kanıt dışıdır —
    dokunulmazlar). Skaler kanıt kalıbıyla uyum için ``expected_xml``/
    ``actual_xml`` alanları ölçek çarpanı düzeyinde raporlanır; kontak
    bazlı eski/yeni tablo ``contacts`` anahtarındadır.

    Şablon/JSBSim yoksa ya da kontak düğümleri beklenmedikse ``visible=False``
    kayıt döner — generic kanıt davranışıyla tutarlı (exception yükseltmez).
    """
    before_scale = change["before"] / _GEN0_GEAR_M
    expected_scale = change["after"] / _GEN0_GEAR_M
    base: dict[str, Any] = {
        "field_path": _GEAR_FIELD_PATH,
        "xml_field": "ground_reactions/contact[@name=*]/location/z (BOGEY)",
        "before": change["before"],
        "after": change["after"],
        "expected_xml": expected_scale,
        "note": (
            "gear_height_m → ground_reactions BOGEY kontak z oran-ölçeklemesi "
            "(s = gear_height_m/gen0; Gen 0 ankrajlı); expected_xml/actual_xml "
            "z ölçek çarpanıdır, kontak tablosu contacts anahtarındadır"
        ),
    }

    def fail(reason: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Eşleşememe kaydı: aynı şema, ``visible=False`` + gerekçe."""
        return {
            **base,
            "actual_xml": None,
            "contacts": rows,
            "visible": False,
            "note": f"{base['note']}; {reason}",
        }

    try:
        source_root = ET.parse(locate_f16_xml()).getroot()
        variant_root = ET.parse(aircraft_xml).getroot()
    except (OSError, ValueError, ET.ParseError) as exc:
        return fail(f"kaynak şablon okunamadı: {exc}", [])

    rows: list[dict[str, Any]] = []
    observed: list[float] = []
    for contact in source_root.findall("ground_reactions/contact"):
        if (contact.get("type") or "") != "BOGEY":
            continue
        name = contact.get("name") or "?"
        source_z = contact.find("location/z")
        variant_z = variant_root.find(
            f"ground_reactions/contact[@name='{name}']/location/z"
        )
        if source_z is None or variant_z is None:
            return fail(f"kontak z düğümü eksik: {name}", rows)
        try:
            z_source = float((source_z.text or "").strip())
            z_variant = float((variant_z.text or "").strip())
        except ValueError:
            return fail(f"kontak z metni sayısal değil: {name}", rows)
        scale_seen = z_variant / z_source
        observed.append(scale_seen)
        rows.append(
            {
                "name": name,
                "z_source_in": z_source,
                "z_variant_in": z_variant,
                "scale_observed": scale_seen,
            }
        )
    if not observed:
        return fail("kaynak şablonda BOGEY kontak yok", rows)

    mean_scale = sum(observed) / len(observed)
    uniform = all(
        isclose(value, mean_scale, rel_tol=_XML_REL_TOL, abs_tol=1e-9) for value in observed
    )
    matched = isclose(mean_scale, expected_scale, rel_tol=_XML_REL_TOL, abs_tol=1e-9)
    differs = not isclose(mean_scale, before_scale, rel_tol=_XML_REL_TOL, abs_tol=1e-9)
    return {
        **base,
        "actual_xml": mean_scale,
        "contacts": rows,
        "visible": bool(uniform and matched and differs),
        "note": base["note"] if uniform else f"{base['note']}; kontak ölçekleri tutarsız",
    }


def _engine_xml_proof(path: str, change: dict[str, Any], aircraft_xml: Path) -> dict[str, Any]:
    """İtki kapısı deltalarının motor XML kanıtı (``engine_patch`` kapısı).

    ``export_f16_variant(engine_patch=True)`` itki kollarını **motor
    dosyasına** yazar; kanıt, üretilen turbine XML'inin etiket değerlerini
    stok şablon değerleriyle ölçek ilişkisi içinde denetler:

    * ``engine.max_thrust_n`` → ``milthrust``/``maxthrust`` tek çarpanı
      (``thrust_scale = N / Gen0_129000``; iki etiket de aynı çarpanı
      taşımalıdır).
    * ``engine.spool_tau_s`` → ``bypassratio = 68·τ/35 − 3`` (ölçülmüş
      FGSpoolUp yasası; ``None`` = stok bypass davranışı).
    * ``engine.sfc_scale`` → ``tsfc``/``atsfc`` çarpanı (``None`` = 1.0).

    Şablon/dosya okunamaması ya da beklenmedik etiket, generic kanıt
    davranışıyla tutarlı biçimde ``visible=False`` kayıtta gerekçelenir
    (exception yükseltmez — koşum kanıtı engellenmez, yalanlanır).
    """
    base: dict[str, Any] = {
        "field_path": path,
        "xml_field": "engine/<turbine>.xml (motor dosyası)",
        "before": change["before"],
        "after": change["after"],
        "expected_xml": None,
        "actual_xml": None,
        "visible": False,
        "note": (
            "engine_patch kapısı: motor dosyası etiketleri tanım kollarıyla "
            "ölçeklenir (expected_xml/actual_xml ölçek ya da çarpan düzeyidir)"
        ),
    }

    def fail(reason: str) -> dict[str, Any]:
        """Eşleşememe kaydı: aynı şema, ``visible=False`` + gerekçe."""
        return {**base, "visible": False, "note": f"{base['note']}; {reason}"}

    def tag_value(root: ET.Element, tag: str) -> float:
        """Motor XML kökünden etiket değerini sayısal okur; yoksa ValueError."""
        node = root.find(tag)
        if node is None:
            raise ValueError(f"<{tag}> etiketi motor XML'inde yok")
        return float((node.text or "").strip())

    try:
        engine_name, template_path = locate_stock_engine_xml()
        variant_engine = aircraft_xml.parent / "engine" / f"{engine_name}.xml"
        if not variant_engine.is_file():
            return fail(f"üretilen motor dosyası yok: {variant_engine}")
        stock_root = ET.parse(template_path).getroot()
        variant_root = ET.parse(variant_engine).getroot()
    except (OSError, ValueError, ET.ParseError) as exc:
        return fail(f"motor XML okunamadı: {exc}")

    rel = {"rel_tol": _XML_REL_TOL, "abs_tol": 1e-9}
    try:
        if path == "engine.max_thrust_n":
            stocks = {tag: tag_value(stock_root, tag) for tag in ("milthrust", "maxthrust")}
            variants = {tag: tag_value(variant_root, tag) for tag in ("milthrust", "maxthrust")}
            expected = change["after"] / _GEN0_MAX_THRUST_N
            before = change["before"] / _GEN0_MAX_THRUST_N
            scales = {tag: variants[tag] / stocks[tag] for tag in stocks}
            uniform = all(
                isclose(value, scales["milthrust"], **rel) for value in scales.values()
            )
            matched = isclose(scales["milthrust"], expected, rel_tol=_XML_REL_TOL,
                              abs_tol=_XML_ABS_TOL)
            differs = not isclose(scales["milthrust"], before, **rel)
            return {
                **base,
                "xml_field": f"engine/{engine_name}.xml:milthrust,maxthrust",
                "expected_xml": expected,
                "actual_xml": scales["milthrust"],
                "tag_scales": scales,
                "stock_values": stocks,
                "variant_values": variants,
                "visible": bool(uniform and matched and differs),
                "note": (
                    "max_thrust_n → milthrust/maxthrust tek çarpan "
                    "(thrust_scale = N/129000; Gen 0 ankajlı)"
                    + ("" if uniform else "; etiket ölçekleri tutarsız")
                ),
            }
        if path == "engine.spool_tau_s":
            stock_bpr = tag_value(stock_root, "bypassratio")
            variant_bpr = tag_value(variant_root, "bypassratio")
            expected = bypass_ratio_from_spool_tau(float(change["after"]))
            before_tau = (
                GEN0_SPOOL_TAU_S if change["before"] is None else float(change["before"])
            )
            before = bypass_ratio_from_spool_tau(before_tau)
            matched = isclose(variant_bpr, expected, **rel)
            differs = not isclose(variant_bpr, before, **rel)
            return {
                **base,
                "xml_field": f"engine/{engine_name}.xml:bypassratio",
                "expected_xml": expected,
                "actual_xml": variant_bpr,
                "stock_value": stock_bpr,
                "visible": bool(matched and differs),
                "note": (
                    "spool_tau_s → bypassratio (ölçülmüş FGSpoolUp yasası "
                    "r = 68/(BPR+3) %/s; τ = 35/r sn; None = stok bypass)"
                ),
            }
        if path == "engine.sfc_scale":
            stocks = {tag: tag_value(stock_root, tag) for tag in ("tsfc", "atsfc")}
            variants = {tag: tag_value(variant_root, tag) for tag in ("tsfc", "atsfc")}
            after = 1.0 if change["after"] is None else float(change["after"])
            before = 1.0 if change["before"] is None else float(change["before"])
            ratios = {tag: variants[tag] / stocks[tag] for tag in stocks}
            uniform = all(isclose(value, ratios["tsfc"], **rel) for value in ratios.values())
            matched = isclose(ratios["tsfc"], after, rel_tol=_XML_REL_TOL, abs_tol=_XML_ABS_TOL)
            differs = not isclose(ratios["tsfc"], before, rel_tol=_XML_REL_TOL,
                                  abs_tol=_XML_ABS_TOL)
            return {
                **base,
                "xml_field": f"engine/{engine_name}.xml:tsfc,atsfc",
                "expected_xml": after,
                "actual_xml": ratios["tsfc"],
                "tag_ratios": ratios,
                "stock_values": stocks,
                "variant_values": variants,
                "visible": bool(uniform and matched and differs),
                "note": (
                    "sfc_scale → tsfc/atsfc çarpanı (None = 1.0; oturmuş "
                    "itkiye etkisi yok)"
                    + ("" if uniform else "; etiket çarpanları tutarsız")
                ),
            }
    except (ValueError, ZeroDivisionError) as exc:
        return fail(str(exc))
    return fail(f"itki kanıtı tanımsız alan: {path}")


def _load_model_in_jsbsim(out_dir: Path, model: str) -> tuple[bool, bool, str]:
    """Üretilen modeli gerçek JSBSim'de yüklemeyi dener.

    Yükleme tarifi ``export_f16_variant`` raporundaki ``load_recipe``'ın
    aynısıdır (README "Parametrik JSBSim XML Üretimi" kanıtının yolu).

    Returns:
        ``(denendi, yüklendi, ayrıntı)`` — ``denendi=False`` yalnız jsbsim
        kurulu değilken; ``yüklendi`` ``load_model`` bool değeri; ``ayrıntı``
        boş dizge = sorunsuz.
    """
    try:
        # Tembel import kasıtlıdır; jsbsim yalnızca [sim] extra'sındadır.
        import jsbsim
    except ImportError as exc:
        return (
            False,
            False,
            (
                f"jsbsim kurulu değil ({exc}); geri-dönüşüm yükleme kanıtı için "
                "\"pip install -e '.[sim]'\" ile kurulur"
            ),
        )
    try:
        fdm = jsbsim.FGFDMExec(None)  # None = tekerleğin paket-içi veri kökü
        fdm.set_debug_level(0)  # model yükleyici dökümünü susturur (A4 geleneği)
        fdm.set_root_dir(str(Path(jsbsim.__file__).resolve().parent))
        fdm.set_aircraft_path(str(out_dir))
        loaded = bool(fdm.load_model(model, False))
        if not loaded:
            return True, False, "load_model False döndürdü"
        return True, True, ""
    except Exception as exc:  # noqa: BLE001 — yükleyici her hata türünde kanıtla raporlanır
        return True, False, f"JSBSim yüklemesi hata verdi: {exc}"


def roundtrip_verify(
    definition_before: AircraftDefinition | dict[str, Any],
    definition_after: AircraftDefinition | dict[str, Any],
    *,
    work_dir: str | Path | None = None,
    cleanup: bool = False,
) -> dict[str, Any]:
    """Uygulanan tanımın gerçek XML geri-dönüşümünü kanıtlar (RCA→XML zinciri).

    Zincir: alan deltaları hesaplanır → ``definition_after``
    ``export_f16_variant`` ile **gerçek** f16.xml şablonundan
    *self-contained* JSBSim model dizinine aktarılır → ``verify_variant``
    self-check'i koşar → değişen alanların XML beklentileri yazılan dosyada
    aranır → jsbsim kuruluysa model ``load_model`` ile **gerçekten** yüklenir.
    Dışa aktarım payload/avionics 0 ile yapılır (kütle kanadı bozulmaz).

    Faz 1 kapsam notu: XML patch kapsamı ``metrics`` (wingarea/wingspan/
    chord), ``mass_balance`` ve ``ground_reactions`` BOGEY kontak z'lerinin
    ``gear_height_m`` oran-ölçeklemesidir (Gen 0 ankrajlı); aero tabloları
    Faz 2'de parametrik bağlanır. ``gear_height_m`` deltası XML'de
    kanıtlıdır — kanıt kaydının ``contacts`` alanında kontak bazlı eski/yeni
    z tablosu (inç) ve gözlenen ölçek çarpanı durur.

    İtki kapısı notu (Faz 2): dışa aktarım ``engine_patch=True`` ile yapılır;
    ``engine.*`` deltaları üretilen **motor dosyasında** kanılanır
    (``_engine_xml_proof`` — milthrust/maxthrust ölçeği, bypassratio spool
    yasası, tsfc/atsfc çarpanı) ve ``engine_patch`` manifest bloğu kanıt
    sözlüğünde aynen taşınır. Kimlik (Gen 0) deltada görünmez; motor dosyası
    bayt-bayta korunur.

    Args:
        definition_before: Aksiyon öncesi tanım (sözlük kabul edilir).
        definition_after: Aksiyon sonrası tanım (sözlük kabul edilir).
        work_dir: Üretim dizini; ``None`` ise ``tempfile`` altında yeni dizin
            açılır. Kanıt dosyaları burada kalır (diskte incelenebilir).
        cleanup: ``True`` ise üretim dizini kanıt üretildikten sonra silinir
            (gece koşuları için); varsayılan ``False`` — kanıt diskte kalır.

    Returns:
        Makine-okur kanıt sözlüğü (anahtarlar İngilizce, ``compare`` geleneği):

        * ``before_aircraft_id`` / ``after_aircraft_id``: kimlikler.
        * ``deltas``: değişen alan yolları → ``{"before", "after", "delta"}``.
        * ``changed_fields``: delta anahtar listesi.
        * ``export``: ``{"model", "out_dir", "aircraft_xml", "reset_xml",
          "patched_count"}`` — üretim özeti.
        * ``verify_variant_ok`` / ``verify_error``: self-check sonucu.
        * ``xml_proofs``: alan bazlı kanıt kayıtları (``visible`` bayrağı:
          beklenti XML'de gerçekten görünüyor mu?); ``gear_height_m`` kaydı
          kontak bazlı ``contacts`` tablosu taşır (eski/yeni z, inç).
        * ``xml_visible``: en az bir değişen alan XML'de kanıtlandı mı.
        * ``engine_patch``: ``export_f16_variant`` manifest bloğu (itki
          kollarının motor dosyasına yazım kanıtı; ``None`` olmaz — dışa
          aktarım daima ``engine_patch=True`` ile yapılır).
        * ``jsbsim_attempted`` / ``jsbsim_loaded`` / ``jsbsim_detail``:
          gerçek yükleme kanıtı (jsbsim kurulu değilse ``jsbsim_loaded=False``,
          ayrıntıda kurulum ipucu).
        * ``ok``: ``verify_variant_ok and jsbsim_loaded`` — kapı (gate) bayrağı.

    Raises:
        TypeError: Girdiler tanım/sözlük değilse; ``export_f16_variant``'ın
            şablona bağlı ``ValueError``'ları geçilir (şablon bozuksa üretim
            zaten yalanlanmalıdır).
    """
    before = _as_definition(definition_before, "definition_before")
    after = _as_definition(definition_after, "definition_after")
    deltas = _delta_map(before, after)

    out_dir = (
        Path(work_dir)
        if work_dir is not None
        else Path(tempfile.mkdtemp(prefix="evolve_roundtrip_"))
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    report = export_f16_variant(
        after,
        out_dir,
        reset_name=jsbsim_model_name(after.to_dict()),
        engine_patch=True,
    )
    aircraft_xml = Path(report["paths"]["aircraft"])

    try:
        verify_ok = bool(verify_variant(report))
        verify_error = ""
    except (ValueError, KeyError) as exc:
        verify_ok, verify_error = False, str(exc)

    proofs = _xml_proofs(deltas, aircraft_xml)
    attempted, loaded, detail = _load_model_in_jsbsim(out_dir, str(report["model"]))
    if cleanup:
        shutil.rmtree(out_dir, ignore_errors=True)

    return {
        "before_aircraft_id": before.aircraft_id,
        "after_aircraft_id": after.aircraft_id,
        "deltas": deltas,
        "changed_fields": sorted(deltas),
        "export": {
            "model": report["model"],
            "out_dir": report["out_dir"],
            "aircraft_xml": report["files"]["aircraft_xml"],
            "reset_xml": report["files"]["reset_xml"],
            "patched_count": report["patched_count"],
        },
        "verify_variant_ok": verify_ok,
        "verify_error": verify_error,
        "xml_proofs": proofs,
        "xml_visible": any(proof["visible"] for proof in proofs),
        "engine_patch": report.get("engine_patch"),
        "jsbsim_attempted": attempted,
        "jsbsim_loaded": loaded,
        "jsbsim_detail": detail,
        "ok": verify_ok and loaded,
    }


def coverage_table(*, include_engine: bool = False) -> list[dict[str, Any]]:
    """A7 tablosundaki 16 aksiyonun bugünkü gövde kapsamını listeler.

    Her satır bir ``EvolutionAction``'a karşılık gelir (A7 ``ACTION_TABLE``
    sırası korunur; aynı hedef iki kök nedende görünürse iki satır olur).
    ``status`` değerleri: ``"apply"`` (bugün uygulanır), ``"foreign"``
    (sahiplik başka agent'ta), ``"pending"`` (sözleşme alanı bekler —
    Faz 2+). README'deki kapsam tablosunun makine kaynağıdır.

    ``include_engine=True`` itki kapısı hedeflerini (``ENGINE_TARGET_MAP``)
    sona EKLER: motor itki RCA'sı A7 tablosunda henüz olmadığından bu satırlar
    varsayılan 16 satırlık kapsam sözleşmesine karışmaz; satır şeması aynıdır
    (``root_cause="engine_gate"``, ``action_type="engine_propulsion"``,
    ``status="apply"``, ``detail`` alan yolu + adım boyu).
    """
    rows: list[dict[str, Any]] = []
    for label, actions in ACTION_TABLE.items():
        for action in actions:
            spec = ACTION_TARGET_MAP[action.target_param]
            owned = action.action_type in _AIRFRAME_OWNED_TYPES
            if owned and spec.field_path is not None:
                status, detail = "apply", spec.field_path
            elif owned and action.target_param in GRADIENT_WING_TARGETS:
                status = "apply"
                detail = (
                    "gradyan: optimizer.optimize_wing(impose_structural=True) → "
                    "apply_optimized (run0._wing_gradient_leg); apply_actions doğrudan "
                    "yazmaz (sözleşme alanı değil)"
                )
            elif not owned:
                status, detail = "foreign", _FOREIGN_REASONS[action.action_type]
            else:
                status, detail = "pending", spec.note
            rows.append(
                {
                    "root_cause": label,
                    "action_type": str(action.action_type),
                    "target_param": action.target_param,
                    "direction": str(action.direction),
                    "weight": action.weight,
                    "owner": spec.owner,
                    "status": status,
                    "detail": detail,
                }
            )
    if include_engine:
        for spec in ENGINE_TARGET_MAP.values():
            rows.append(
                {
                    "root_cause": "engine_gate",
                    "action_type": "engine_propulsion",
                    "target_param": spec.target_param,
                    "direction": "increase_or_decrease",
                    "weight": 0.0,
                    "owner": spec.owner,
                    "status": "apply",
                    "detail": (
                        f"{spec.field_path} (adım ±%{spec.step_fraction * 100:.0f}/nesil; "
                        "engine_patch=True ile motor XML'ine yazılır)"
                    ),
                }
            )
    return rows


_validate_map()
