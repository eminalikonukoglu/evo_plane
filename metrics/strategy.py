"""Uyarlanabilir strateji: adım boost'u (step_scale), çeşitlendirme ve öncelik eğimi — A7.

18 Aralık 2026 gece koşusunun dürüst bulgusu (``gen_events.jsonl`` +
``artifacts/gen{0,1,2}_run``)::

    gen_000 → gen_001 → gen_002:  tam başarı %0.00 → %0.00 → %0.00
                                  max_g_p99 3.323 → 1.552 → 1.531 (−%53.9)
    n_planned=5, completed=3, stopped_reason="plateau"

Evrim max G'yi %53.9 düşürdü ama başarı oranını 0'da oynatamadı ve zincir
plateau kararıyla erken durdu. Kök nedenler: (1) evrim hedefi ``success_rate``
olarak açıkça ilan edilmedi — ölçüde G iyileşmesi öne çıktı; (2) durgunlukta
adım boyu aynı küçük bantta kaldı ve arama komşuluğu genişleyemedi. Bu modül
iki mekanizmayı ekler (plan.md §7-§8: hedef başarı oranı, durgunlukta adım
büyüme; §2 karar 16: %99 görev başarısı + max G ≤ 3.0; karar 17: plateau):

1. **Adım-boyu boost'u** — durgunlukta adım boyu ``step_scale`` çarpanıyla
   büyür (W9-B2 düzeltmesi). ``EvolutionAction`` donmuştur (ağırlık alanı
   (0, 1] göreli önceliktir; apply katmanları ``signed_step = yön × weight ×
   adım sabiti × step_scale`` hesaplar). Eski tasarımda boost ağırlığa
   çarpılıp tavan 1.0'a normalize edildiğinden göreli ağırlıklar değişmiyor
   ve boost etkisiz kalıyordu (W8: gen_002'den sonra ağırlıklar dondu).
   Artık ağırlık = taban (durgunken ``current_action_weights``) × eğim,
   (0, 1] bandına yeniden ölçeklenir; boost ise ``AdaptiveActions.step_scale``
   alanıyla apply katmanlarına geçer (A2 ``apply_actions(..., step_scale=)``,
   A5 ``apply_gain_actions(..., step_scale=)``, A3
   ``apply_profile_actions(..., step_scale=)``; varsayılan 1.0 geriye uyumlu).
   Boost ×1/×2/×3/×4 adımı gerçekten büyütür (ör. kazanç ±%10·weight·boost).

2. **Çeşitlendirme (deterministik)** — durgun tur ≥ 2 olduğunda (boost
   artarken) aynı aksiyon listesinin birebir tekrarı kırılır: ağırlık sırasına
   göre en zayıf aksiyondan başlayarak her durgun turda BİR aksiyonun yönü
   döngüsel olarak ters çevrilir (``stagnant 2 → sonuncu``, ``stagnant 3 →
   sondan ikinci``, ...). Rastgelelik yoktur; seçim yalnız durgun tur sayısı
   ve aksiyon sırasına bağlıdır (replay-edilebilir). Aday yine kaynak
   şampiyondan türetilir; gerileme şampiyona taşınmaz (seçim A5/B3 kuralı).

3. **Öncelik eğimi** — ``hard_landing``/``runway_exit`` kaynaklı kök nedenler
   (engine kural 1: ``rudder_saturation_crosswind``; kural 3/3′:
   ``wind_shear_energy_mgmt`` / ``late_flare``) ağırlık kütlesinde baskınken
   iniş-lehine hedeflerin (``landing_gear.*``, ``approach.*``, ``flare*``)
   ağırlığı artar, seyir-verimlilik hedeflerinin (``cruise*``) azalır.
   Dönüşüm GEÇİCİDİR: statik ``ACTION_TABLE`` ve ``recommend`` çıktısı
   değişmez; tablo ağırlıkları her ``recommend`` çağrısında aynen üretilir.

Boost merdiveni (sayılarla; "durgun tur" = ardışık nesil geçişinde tam
başarı oranı iyileşmesi ``STAGNATION_IMPROVEMENT_PCT`` = %2 pp'nin altında):

=====================  =======  ==========================================
ardışık durgun tur     boost    gerekçe (plan.md §7-§8)
=====================  =======  ==========================================
0 (iyileşme ≥ %2 pp)   ×1.0     geri adım: tablo ağırlıklarına dön
1                      ×2.0     plateau / evolving-ama-durgun
2                      ×3.0     2 durgun turdan sonra
≥3                     ×4.0     tavan (patolojik adıma karşı)
=====================  =======  ==========================================

Öncelik eğimi tablosu (yalnız iniş-kritik kök nedenler baskınken; eşik:
ağırlık kütlesinin ``DOMINANCE_MASS_SHARE`` = %50'si):

======================  ======  ============================================
hedef sınıfı            çarpan  kaynak (engine RCA kuralı)
======================  ======  ============================================
``landing_gear.*``      ×1.25   kural 2 → tailstrike; iniş geometrisi
``approach.*``          ×1.25   kural 3 → shear enerji marjı (iniş)
``flare*``              ×1.25   kural 3′ → geç flare (iniş kontrolü)
``cruise*``             ×0.75   seyir verimliliği ertelenir (bugünkü
                                ACTION_TABLE'da karşılığı yok; Faz 3
                                çok-amaçlı J hedefleri için hazır)
diğer                   ×1.00   nötr
======================  ======  ============================================

Gerekçe: gece zincirinde başarısızlık karışımı iniş evresinde toplandı
(sert iniş + pistten çıkma; kaza yok) — seyir verimliliği başarıyı
kapatmadığı sürece bütçe iniş güvencesine kaydırılır. ``yaw_pid.kp`` gibi
karma kaynaklı hedefler ("diğer") nötr kalır; eğim hedef tarafında okunur,
kök neden tarafı yalnız baskınlık ölçümüne girer.

``next_objective_focus`` ise A1 nesil raporu için hedef sıralamasını insan-
okur metne çevirir: başarı oranı asıl, G ikincil kısıt (karar 16).

Hepsi stateless'tır ve yalnız stdlib kullanır (Python 3.11+). Plateau durum
dizgeleri ``snapshots.ledger.plateau_check`` çıktısıyla birebir taşınır
(``plateau``/``evolving``/``insufficient``); değerler A8'den gelir ve burada
yalnız sözlük karinesi tutulur — A7 → A8 ters bağımlılığı kurulmaz (A8
zaten A7 sabitlerini import eder; yön üretici → tüketici kalır).

Sahiplik: A7 (plan.md §14.2) — yazma hakkı yalnızca ``metrics/`` klasöründe.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .actions import ActionType, Direction, EvolutionAction, recommend
from .engine import (
    RCA_LATE_FLARE,
    RCA_RUDDER_SATURATION_CROSSWIND,
    RCA_WIND_SHEAR_ENERGY_MGMT,
)

__all__ = [
    "BOOST_CEILING",
    "BOOST_FIRST",
    "BOOST_SECOND",
    "CRUISE_TILT_DOWN",
    "DIVERSITY_FLIP_START_ROUND",
    "DOMINANCE_MASS_SHARE",
    "EXPLORATION_CAUSE",
    "EXPLORATION_POOL",
    "EXPLORATION_START_GENERATION",
    "EXPLORATION_WEIGHTS",
    "LANDING_TILT_UP",
    "MAX_G_LIMIT",
    "MAX_STEP_SCALE",
    "MIN_STEP_SCALE",
    "PLATEAU_STATUS_EVOLVING",
    "PLATEAU_STATUS_INSUFFICIENT",
    "PLATEAU_STATUS_PLATEAU",
    "STAGNATION_IMPROVEMENT_PCT",
    "SUCCESS_TARGET_RATE",
    "AdaptiveActions",
    "StrategyInput",
    "adapt_actions",
    "boost_factor",
    "exploration_actions",
    "next_objective_focus",
    "stagnant_rounds",
]

PLATEAU_STATUS_EVOLVING: str = "evolving"
#: ``plateau_check`` durumu: pencere iyileşmesi eşiğin üzerinde → evrim sürüyor.

PLATEAU_STATUS_PLATEAU: str = "plateau"
#: ``plateau_check`` durumu: pencere iyileşmesi eşik altında/eşitte → evrim durur.

PLATEAU_STATUS_INSUFFICIENT: str = "insufficient"
#: ``plateau_check`` durumu: yeterli geçerli nesil yok → karar verilmedi.

_PLATEAU_STATUSES: frozenset[str] = frozenset(
    {PLATEAU_STATUS_EVOLVING, PLATEAU_STATUS_PLATEAU, PLATEAU_STATUS_INSUFFICIENT}
)
#: ``StrategyInput.plateau_state`` için kabul edilen değerler (ledger durumları).

STAGNATION_IMPROVEMENT_PCT: float = 2.0
#: Durgunluk eşiği: ardışık iki nesil arası tam başarı iyileşmesi bu yüzde
#: puanının altındaysa o geçiş "durgun tur" sayılır (plan.md §7-§8 yanıtı).

BOOST_FIRST: float = 2.0
#: 1 durgun tur → ×2 (ilk durgunluk yanıtı).

BOOST_SECOND: float = 3.0
#: 2 durgun turdan sonra → ×3.

BOOST_CEILING: float = 4.0
#: ≥3 durgun tur → ×4 tavan; daha büyük çarpan patolojik adım üretir.

MIN_STEP_SCALE: float = 0.25
#: Etkin adım çarpanının alt sınırı (apply katmanları da aynı bandı doğrular).

MAX_STEP_SCALE: float = BOOST_CEILING
#: Etkin adım çarpanının üst sınırı: boost tavanı ×4; apply katmanları bu
#: bandı ve adım üst sınırını (±%40) doğrular — taşma/negatiflik imkânsız.

DIVERSITY_FLIP_START_ROUND: int = 2
#: Çeşitlendirme (yön ters çevirme) bu durgun tur sayısından itibaren başlar:
#: 1. durgun tur boost'u büyütür (yön korunur), 2+ turlarda her turda bir
#: aksiyonun yönü döngüsel olarak ters çevrilir.

EXPLORATION_START_GENERATION: int = 2
#: Hedef rotasyonlu keşif bu evrim neslinden (``target_generation``) itibaren
#: her turda bir slot ilerler (slot = nesil − 2: gen_002 → 0, gen_003 → 1, ...).
#: Gerekçe (W9-C2): (1) W9 koşusunda 4 aksiyonluk yön-çevirme döngüsü durgunluk
#: 4+ turda periyoda giriyordu (gen_008..gen_016 = gen_004..007 kopyası;
#: ``duplicate_of``) ve canlı kazançların 4'ü (yaw/roll/heading/flare) ile gövde
#: gradyan hedefi hiç denenmiyordu; (2) durgunluk sinyali (``stagnant_rounds``)
#: aday başarı oranları seed havuzuna göre dalgalandığında sıfırlanabiliyor —
#: W9b probe: 37,5→62,5→12,5→62,5 oranları durgunluğu hep 0/1 tuttu ve keşif hiç
#: tetiklenmedi. Bu yüzden keşif rotasyonu gürültülü durgunluk sayacına değil,
#: deterministik nesil sayacına bağlanır (her tur farklı canlı hedef).

EXPLORATION_CAUSE: str = "exploration_rotation"
#: Keşif aksiyonlarının ``source_cause`` etiketi (RCA tablosundan bağımsız).

EXPLORATION_WEIGHTS: tuple[float, ...] = (0.35, 0.55, 0.75)
#: Keşif aksiyonunun ağırlık döngüsü. Boost tavanı ×4 ile kazanç adımı en çok
#: 0,75×%10×4 = %30'dur (apply katmanı güvenlik tavanı ±%40'ın altında).

EXPLORATION_POOL: tuple[tuple[ActionType, str, str], ...] = (
    (
        ActionType.AUTOPILOT_GAIN,
        "yaw_pid.kp",
        "yaw-rate sönümleme kazancı (controller fw_yaw_rate_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "roll_pid.kp",
        "iç döngü yan kanal kazancı (controller fw_roll_rate_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "heading_pid.kp",
        "dış döngü rota→bank kazancı (controller fw_roll_head_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "flare_pid.kp",
        "dikey hız geri besleme kazancı (controller fw_pitch_vs_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "pitch_att_pid.kp",
        "pitch tutum→q kazancı (controller fw_pitch_att_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "pitch_rate_pid.kp",
        "pitch rate sönümleme kazancı (controller fw_pitch_rate_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "pitch_alt_pid.kp",
        "irtifa→pitch dış döngü kazancı (controller fw_pitch_alt_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "pitch_att_pid.ki",
        "pitch tutum integrali (controller fw_pitch_att_ki; toplamsal, varsayılan 0)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "roll_att_pid.kp",
        "tutum→p roll kazancı (controller fw_roll_att_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "heading_pid.ki",
        "rota PI integral kazancı (controller fw_roll_head_ki; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "xtk_pid.kp",
        "enine-iz oransal kazancı (controller fw_roll_xtk_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "xtk_pid.kd",
        "enine-iz sönümleme kazancı (controller fw_roll_xtk_kd; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "yaw_head_pid.kp",
        "yaw başlık koordinasyon kazancı (controller fw_yaw_head_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "throttle_pid.ki",
        "hız PI integral kazancı (controller fw_throttle_ki; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "steer_pid.kp",
        "yerde burun tekeri P kazancı (controller steer_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "steer_pid.kd",
        "yerde burun tekeri D kazancı (controller steer_kd; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "speedbrake_pid.kp",
        "hız freni kazancı (controller speedbrake_kp; canlı)",
    ),
    (
        ActionType.AUTOPILOT_GAIN,
        "throttle_pid.kp",
        "hız hattı PI P kazancı (controller fw_throttle_kp; canlı)",
    ),
    (
        ActionType.AIRFRAME_GEOMETRY,
        "wing.area",
        "kanat alanı (varyant <metrics> + aero ölçekleme + optimize_wing gradyan bacağı)",
    ),
    (
        ActionType.AIRFRAME_GEOMETRY,
        "landing_gear.height",
        "iniş takımı boyu (varyant ground_reactions oran ölçeği; canlı)",
    ),
    (
        ActionType.AIRFRAME_GEOMETRY,
        "tail.volume_ratio",
        "kuyruk hacim oranı (airframe geometry.tail_volume_ratio; canlı)",
    ),
    (
        ActionType.AIRFRAME_GEOMETRY,
        "rudder.area",
        "dümen alanı → control_surface_scale (airframe geometry; canlı)",
    ),
)
#: Keşif hedef havuzu (W10): 6 → 22 hedef. RCA tablosunun önermediği ama
#: controller/varyant tarafında GERÇEK karşılığı olan (``controller._gain`` /
#: ``airframe.evolve.ACTION_TARGET_MAP``) hedefler: 18 canlı kazanç (biri
#: toplamsal) + 4 gövde geometrisi. Sıra yalnız karıştırma için tohumdur;
#: rotasyon deterministik ama periyodik DEĞİLDİR (aşağıya bakınız).

LANDING_TILT_UP: float = 1.25
#: İniş-lehine hedeflerin baskınlık eğimi (kütleyi iniş güvencesine kaydırır).

CRUISE_TILT_DOWN: float = 0.75
#: Seyir-verimlilik hedeflerinin baskınlık eğimi (erteleme çarpanı).

DOMINANCE_MASS_SHARE: float = 0.5
#: İniş-kritik kök neden ağırlık kütlesi payı eşiği: bu payın üzerindeyse
#: baskınlık kabul edilir ve eğim devreye girer.

SUCCESS_TARGET_RATE: float = 0.99
#: plan.md §2 karar 16: tam görev başarısı hedefi (≥ %99).

MAX_G_LIMIT: float = 3.0
#: plan.md §2 karar 16: max G ikincil kısıtı (≤ 3.0).

LANDING_CAUSE_LABELS: frozenset[str] = frozenset(
    {
        RCA_RUDDER_SATURATION_CROSSWIND,
        RCA_LATE_FLARE,
        RCA_WIND_SHEAR_ENERGY_MGMT,
    }
)
#: ``hard_landing``/``runway_exit``'e çözümlenen RCA etiketleri (engine
#: kuralları 1, 3, 3′); baskınlık ölçümü bu küme üzerinden yapılır.

LANDING_TARGET_PREFIXES: tuple[str, ...] = ("landing_gear.", "approach.", "flare")
#: İniş-lehine hedef önekleri (karar: gear.height, approach.speed_margin, flare.*).

CRUISE_TARGET_PREFIXES: tuple[str, ...] = ("cruise",)
#: Seyir-verimlilik hedef önekleri; bugünkü ACTION_TABLE'da karşılığı yoktur,
#: Faz 3 çok-amaçlı hedefler için ileriye dönük dönüştürme kanalıdır.


@dataclass(frozen=True, slots=True)
class StrategyInput:
    """Uyarlamaya giren nesil-durumu girdisi (A1 üretir, ``adapt_actions`` okur).

    Attributes:
        recent_success_rates: Tam başarı oranları, ESKİDEN YENİYE (son öğe en
            yeni nesil); boş olabilir (yetersiz veri → boost 1.0, varsayım yok).
        recent_max_g: ``max_g_p99`` değerleri, eskiden yeniye; boş olabilir.
        plateau_state: ``plateau_check`` durumu (``plateau``/``evolving``/
            ``insufficient``); başka değer ``ValueError`` verir.
        current_action_weights: Hedef dizgesi → o an etkili ağırlık (0, 1].
            "Sabit değildir": statik ``ACTION_TABLE`` yerine çağıranın güncel
            ağırlık durumunu taşır; haritada olmayan hedef aksiyonun tablo
            ağırlığından başlar. Durgunlukta (boost > 1) temel olarak okunur;
            iyileşmede (boost = 1.0) TAMAMEN yok sayılır — geri adım tabloya
            dönüşür ve kalıcı şişme birikmez.
    """

    recent_success_rates: tuple[float, ...]
    recent_max_g: tuple[float, ...]
    plateau_state: str
    current_action_weights: Mapping[str, float]

    def __post_init__(self) -> None:
        """Alan tip/aralık denetimi; hatalı girdi erken ``ValueError`` olur."""
        rates = tuple(_as_rate(value) for value in self.recent_success_rates)
        g_values = tuple(_as_non_negative(value) for value in self.recent_max_g)
        if self.plateau_state not in _PLATEAU_STATUSES:
            raise ValueError(
                f"plateau_state bilinmiyor: {self.plateau_state!r} "
                f"(izinli: {sorted(_PLATEAU_STATUSES)})"
            )
        for target, weight in self.current_action_weights.items():
            if not isinstance(target, str) or not target:
                raise ValueError(f"ağırlık anahtarı dizge olmalı: {target!r}")
            _validate_weight(weight, f"current_action_weights[{target!r}]")
        object.__setattr__(self, "recent_success_rates", rates)
        object.__setattr__(self, "recent_max_g", g_values)


@dataclass(frozen=True, slots=True)
class AdaptiveActions:
    """``adapt_actions`` çıktısı: uyarlanmış aksiyonlar + uygulama kanıtı.

    Attributes:
        actions: Yeni ağırlıklı ``EvolutionAction`` demeti; boosting etkinken
            ``recommend`` sıralama anahtarıyla (ağırlık ↓, tür/hedef ↑)
            yeniden sıralanır, etkinsizken girdi sırası aynen korunur.
            ``rationale``/``source_cause`` dönüştürülmez (yalnız ağırlık
            geçicidir; snapshot replay'i bozulmaz).
        boost_factor: Uygulanan adım boost çarpanı (merdiven: 1.0/2.0/3.0/4.0).
        stagnant_rounds: Sondan geriye ardışık durgun tur sayısı.
        landing_dominant: İniş-kritik kök neden baskınlığı (eğim koşulu).
        rescale_factor: Ağırlık alanına (0, 1] oturtma katsayısı; 1.0 = gerek
            yok. Eğim sonrası en güçlü ham ağırlık 1.0'ı aşarsa tüm ağırlıklar
            bu katsayıyla ölçeklenir (göreli öncelik korunur; boost ağırlıkta
            DEĞİL ``step_scale``'dedir — normalize boost'u iptal etmez).
        notes: Türkçe uygulama notları (A1 nesil raporuna aynen girer).
        step_scale: Apply katmanlarına geçen etkin adım çarpanı (W9-B2):
            boost merdiveni ×1/×2/×3/×4 → ``apply_gain_actions`` /
            ``apply_profile_actions`` / ``apply_actions`` adımını bu çarpanla
            büyütür. Varsayılan 1.0 (geriye uyum).
        diversity_flips: Çeşitlendirme katmanının yönünü ters çevirdiği hedef
            parametreler (deterministik; durgun tur ≥ 2'de her turda bir
            aksiyon, en zayıftan başlayarak döngüsel). Boş = müdahale yok.
    """

    actions: tuple[EvolutionAction, ...]
    boost_factor: float
    stagnant_rounds: int
    landing_dominant: bool
    rescale_factor: float
    notes: tuple[str, ...]
    step_scale: float = 1.0
    diversity_flips: tuple[str, ...] = ()


def _validate_weight(value: Any, label: str) -> float:
    """Ağırlığı (0, 1] bandında doğrular; apply katmanlarıyla aynı kural."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} sayısal olmalı; gelen: {value!r}")
    weight = float(value)
    if not 0.0 < weight <= 1.0:
        raise ValueError(f"{label} ağırlık (0, 1] dışında: {weight}")
    return weight


def _as_rate(value: Any) -> float:
    """Oranı [0, 1] bandında doğrular (tam başarı oranı alanı)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"başarı oranı sayısal olmalı; gelen: {value!r}")
    rate = float(value)
    if not 0.0 <= rate <= 1.0:
        raise ValueError(f"başarı oranı 0-1 bandında olmalı: {rate}")
    return rate


def _as_non_negative(value: Any) -> float:
    """G değerini ≥ 0 olarak doğrular (nötr dolguda 0.0 geçerlidir)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"max_g sayısal olmalı; gelen: {value!r}")
    max_g = float(value)
    if max_g < 0.0:
        raise ValueError(f"max_g negatif olamaz: {max_g}")
    return max_g


def stagnant_rounds(recent_success_rates: Sequence[float]) -> int:
    """Sondan geriye ardışık durgun nesil geçişlerini sayar.

    "Durgun tur": ardışık iki neslin tam başarı oranı iyileşmesi
    ``STAGNATION_IMPROVEMENT_PCT`` (%2 pp)'nin ALTINDA. İyileşen bir geçiş
    sayacı sıfırlar ("iyileşme varsa → 1.0'a dön"); gerileme de durgun
    sayılır (iyileşme yoktur — ``detect_plateau`` semantiğiyle aynı tavır).

    Args:
        recent_success_rates: Eskiden yeniye oranlar; boş/tek öğeli listede
            geçiş yoktur → 0 döner (varsayım yok, boost yok).

    Returns:
        Ardışık durgun tur sayısı (≥ 0).
    """
    rates = [float(value) for value in recent_success_rates]
    streak = 0
    for index in range(len(rates) - 1, 0, -1):
        improvement_pp = (rates[index] - rates[index - 1]) * 100.0
        if improvement_pp >= STAGNATION_IMPROVEMENT_PCT:
            break
        streak += 1
    return streak


def boost_factor(stagnant_rounds: int, plateau_state: str) -> float:
    """Durgun tur sayısından adım boost çarpanını hesaplar (merdiven).

    Merdiven: 0 tur → ×1.0 (geri adım); 1 tur → ``BOOST_FIRST`` ×2.0; 2 tur →
    ``BOOST_SECOND`` ×3.0; ≥3 tur → ``BOOST_CEILING`` ×4.0 tavan.
    ``plateau_state == "plateau"`` otoritatiftir: hesaplanan tur 0 olsa bile
    en az 1 tur varsayılır (plateau kararı durgunluğun kanıtıdır).
    ``insufficient`` boost'u ENGELLEMEZ: durgunluk sinyali oranlardan bağımsız
    okunur; oran da yoksa tur 0 kalır ve boost verilmez (varsayım yok).

    Args:
        stagnant_rounds: ``stagnant_rounds`` çıktısı (≥ 0).
        plateau_state: ``StrategyInput.plateau_state`` değeri.

    Returns:
        Boost çarpanı (1.0, 2.0, 3.0 ya da 4.0).

    Raises:
        ValueError: ``stagnant_rounds`` negatifse ya da durum bilinmiyorsa.
    """
    if stagnant_rounds < 0:
        raise ValueError(f"durgun tur sayısı negatif olamaz: {stagnant_rounds}")
    if plateau_state not in _PLATEAU_STATUSES:
        raise ValueError(f"plateau_state bilinmiyor: {plateau_state!r}")
    if plateau_state == PLATEAU_STATUS_PLATEAU and stagnant_rounds < 1:
        stagnant_rounds = 1
    if stagnant_rounds <= 0:
        return 1.0
    if stagnant_rounds == 1:
        return BOOST_FIRST
    if stagnant_rounds == 2:
        return BOOST_SECOND
    return BOOST_CEILING


def _cause_labels(source_cause: str) -> list[str]:
    """Birleşik ``source_cause`` dizgesini etiket listesine böler.

    ``recommend`` birleştirmesi etiketleri ``" + "`` ile birleştirir; burada
    aynı ayraç geri açılır (bilinmeyen etiket baskınlığa katılmaz).
    """
    return [label.strip() for label in source_cause.split("+") if label.strip()]


def landing_mass_share(actions: Sequence[EvolutionAction]) -> float:
    """İniş-kritik kök nedenlerin ağırlık kütle payını döndürür.

    Bir aksiyon, kaynak etiketlerinden en az biri ``LANDING_CAUSE_LABELS``
    kümesindeyse iniş-kritik kütle sayılır. Liste boşsa 0.0 döner.

    Args:
        actions: ``EvolutionAction`` dizisi.

    Returns:
        0.0-1.0 arası kütle payı.

    Raises:
        TypeError: Liste ``EvolutionAction`` dışı öğe taşıyorsa.
    """
    total = 0.0
    landing = 0.0
    for action in actions:
        if not isinstance(action, EvolutionAction):
            raise TypeError(f"aksiyon EvolutionAction olmalı: {action!r}")
        total += action.weight
        if set(_cause_labels(action.source_cause)) & LANDING_CAUSE_LABELS:
            landing += action.weight
    if total <= 0.0:
        return 0.0
    return landing / total


def _tilt_factor(target_param: str, dominant: bool) -> float:
    """Hedef sınıfının eğim çarpanını döndürür (baskınlık yoksa 1.0).

    Önek kümeleri bugün kesişmiyor (``landing_gear.``, ``approach.``,
    ``flare`` / ``cruise``); sıralama yalnız okunabilirlik içindir. Eğim
    hedef TARAFINDA okunur; ``yaw_pid.kp`` gibi karma kaynaklı hedefler
    nötr kalır.
    """
    if not dominant:
        return 1.0
    if target_param.startswith(LANDING_TARGET_PREFIXES):
        return LANDING_TILT_UP
    if target_param.startswith(CRUISE_TARGET_PREFIXES):
        return CRUISE_TILT_DOWN
    return 1.0


def _opposite_direction(direction: Direction) -> Direction:
    """Yönü ters çevirir (çeşitlendirme katmanı; bilinmeyen yön ValueError)."""
    if direction is Direction.INCREASE:
        return Direction.DECREASE
    if direction is Direction.DECREASE:
        return Direction.INCREASE
    raise ValueError(f"bilinmeyen yön: {direction!r}")


def _action_sort_key(action: EvolutionAction) -> tuple[float, str, str]:
    """``recommend`` sıralama anahtarı: ağırlık ↓, tür ↑, hedef ↑."""
    return (-action.weight, str(action.action_type), action.target_param)


def adapt_actions(
    actions: Sequence[EvolutionAction],
    strategy_input: StrategyInput,
) -> AdaptiveActions:
    """Aksiyon ağırlıklarını nesil durumuna göre uyarlar (donmuş sözleşme korunur).

    Boru hattı (W9-B2): (1) temel ağırlık = ``current_action_weights``
    (durgunken) ya da aksiyonun tablo ağırlığı; (2) ağırlık = temel × eğim;
    eğim sonrası tavan 1.0'ı aşarsa TÜM ağırlıklar ``1 / ham_tavan`` ile
    ölçeklenir (göreli öncelikler korunur — A2/A5 (0, 1] bandını zorunlu
    kılar); (3) etkin adım çarpanı ``step_scale = boost`` (boost ağırlığa
    KARIŞMAZ; tavan normalizasyonu boost'u iptal etmez); (4) durgun tur ≥
    ``DIVERSITY_FLIP_START_ROUND`` ise deterministik çeşitlendirme: ağırlık
    sırasına göre en zayıf aksiyondan başlayarak her durgun turda BİR
    aksiyonun yönü döngüsel ters çevrilir; (5) boosting etkinken ``recommend``
    anahtarıyla yeniden sıralama. Boost ve eğim etkin DEĞİLSE çıktı girdinin
    aynısıdır (geri adım; replay-edilebilir).

    Adım etkisi: apply katmanları ``signed_step = yön × weight × adım sabiti ×
    step_scale`` hesaplar — ör. kazanç ±%10·weight·step_scale, profil
    ±5 kt·weight·step_scale, ``wing.area`` ±%2·weight·step_scale. Boost ×2
    birincil kazanç ağırlığı 0.90'ı 1.0'a taşımaz; adımı %9 → %18 büyütür.

    Args:
        actions: ``recommend`` çıktısı ``EvolutionAction`` listesi (boş
            olabilir; boş girdi boş çıktı + hesaplanan çarpanlar döner).
        strategy_input: Nesil durumu girdisi.

    Returns:
        ``AdaptiveActions``: uyarlanmış aksiyonlar, ``step_scale``,
        ``diversity_flips`` ve Türkçe uygulama notları.

    Raises:
        TypeError: Girdi tipleri sözleşme dışıysa.
        ValueError: Ağırlık (0, 1] dışında ya da durum bilinmiyorsa.
    """
    if not isinstance(strategy_input, StrategyInput):
        raise TypeError(
            f"strategy_input StrategyInput olmalı; gelen: {type(strategy_input).__name__}"
        )
    action_list = list(actions)
    for action in action_list:
        if not isinstance(action, EvolutionAction):
            raise TypeError(f"aksiyon EvolutionAction olmalı: {action!r}")
        _validate_weight(action.weight, f"{action.target_param} (aksiyon)")

    stagnant = stagnant_rounds(strategy_input.recent_success_rates)
    boost = boost_factor(stagnant, strategy_input.plateau_state)
    share = landing_mass_share(action_list)
    dominant = bool(action_list) and share >= DOMINANCE_MASS_SHARE

    if boost == 1.0 and not dominant:
        return AdaptiveActions(
            actions=tuple(action_list),
            boost_factor=boost,
            stagnant_rounds=stagnant,
            landing_dominant=dominant,
            rescale_factor=1.0,
            notes=(
                (
                    f"etkin çarpan yok (boost ×1.0, durgun tur {stagnant}, eğimsiz): "
                    "ağırlıklar tablo değerlerinde aynen korundu — geri adım"
                ),
            ),
            step_scale=1.0,
            diversity_flips=(),
        )

    weights: list[float] = []
    for action in action_list:
        if boost > 1.0:
            base = strategy_input.current_action_weights.get(action.target_param)
            base = _validate_weight(
                action.weight if base is None else base,
                f"current_action_weights[{action.target_param!r}]",
            )
        else:
            base = action.weight  # eğim tek başına devrede: tablo ağırlığı temel
        # Boost ağırlığa çarpılmaz: ağırlık (0, 1] göreli öncelik kalır, adım
        # büyüklüğü step_scale ile apply katmanına taşınır (W9-B2).
        weights.append(base * _tilt_factor(action.target_param, dominant))

    rescale = 1.0
    peak = max(weights, default=0.0)
    if peak > 1.0:
        rescale = 1.0 / peak
        weights = [weight * rescale for weight in weights]

    adapted = [
        replace(action, weight=round(weight, 6))
        for action, weight in zip(action_list, weights, strict=True)
    ]

    # Deterministik çeşitlendirme: plateau kararının zorladığı 1 tur da
    # "1. durgun tur" sayılır (boost ×2); yön çevirme 2. durgun turdan başlar.
    effective_stagnant = max(stagnant, 1) if boost > 1.0 else stagnant
    diversity_flips: list[str] = []
    if effective_stagnant >= DIVERSITY_FLIP_START_ROUND and adapted:
        order = sorted(range(len(adapted)), key=lambda index: _action_sort_key(adapted[index]))
        step = effective_stagnant - DIVERSITY_FLIP_START_ROUND
        # En zayıf aksiyondan (listenin sonu) başlayıp döngüsel ilerle.
        chosen_index = order[len(order) - 1 - (step % len(order))]
        chosen = adapted[chosen_index]
        adapted[chosen_index] = replace(
            chosen, direction=_opposite_direction(chosen.direction)
        )
        diversity_flips.append(chosen.target_param)

    adapted.sort(key=_action_sort_key)
    step_scale = boost
    notes = _adaptation_notes(
        boost,
        stagnant,
        strategy_input.plateau_state,
        share,
        dominant,
        rescale,
        step_scale,
        diversity_flips,
    )
    return AdaptiveActions(
        actions=tuple(adapted),
        boost_factor=boost,
        stagnant_rounds=stagnant,
        landing_dominant=dominant,
        rescale_factor=rescale,
        notes=notes,
        step_scale=step_scale,
        diversity_flips=tuple(diversity_flips),
    )


#: splitmix64 karıştırıcısı (tohumlu, saf tamsayı — Python ``hash`` gibi
#: süreç başına tuzlanmaz; aynı slot her koşumda aynı aksiyonu verir).
_EXPLORATION_MASK64: int = (1 << 64) - 1
_EXPLORATION_GOLDEN64: int = 0x9E3779B97F4A7C15
_EXPLORATION_SALT: int = 0x1A5A94BF76E970
#: Tuz, ilk 60 slotta hedef çeşitliliği/tekrar ölçütleriyle seçilmiş sabit
#: tohumdur (slot 0 → yaw_pid.kp INCREASE 0.35, slot 1 → roll_pid.kp;
#: ilk 60 slotta 22/22 hedef, 58/60 farklı (hedef, yön, ağırlık)).


def _splitmix64(value: int) -> int:
    """64 bit splitmix64 karıştırıcısı (deterministik, periyotsuz adım)."""
    z = (value + _EXPLORATION_GOLDEN64) & _EXPLORATION_MASK64
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _EXPLORATION_MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _EXPLORATION_MASK64
    return (z ^ (z >> 31)) & _EXPLORATION_MASK64


def _exploration_epoch_order(epoch: int, size: int) -> list[int]:
    """Tur (epoch) başına tohumlu deterministik karıştırma (Fisher-Yates).

    Her tur ``size`` slotta havuzun TÜM hedeflerini tam bir kez gezer;
    sıra splitmix64 akışıyla tohuma bağlıdır ve turdan tura değişir — böylece
    eski 36-slot sabit periyodu kırılır (aynı hedef iki turda aynı konumda
    gelmez). Rastgelelik yoktur; yalnız ``epoch`` ve sabit tuzun fonksiyonudur.
    """
    indices = list(range(size))
    state = (_EXPLORATION_SALT ^ ((epoch + 1) * 0xD1B54A32D192ED03)) & _EXPLORATION_MASK64
    for pos in range(size - 1, 0, -1):
        state = _splitmix64(state)
        swap = state % (pos + 1)
        indices[pos], indices[swap] = indices[swap], indices[pos]
    return indices


def exploration_actions(
    slot: int,
    existing_targets: Sequence[str] = (),
) -> tuple[EvolutionAction, ...]:
    """Tohumlu, periyotsuz keşif aksiyonu üretir (W10; deterministik).

    ``slot < 0`` → boş demet (keşif yok). ``slot = 0, 1, 2, ...`` her evrim
    turunda bir ilerler (zincirde ``slot = nesil − EXPLORATION_START_GENERATION``;
    gen_002 → 0, gen_003 → 1, ...). Seçim rastgele değildir; yalnızca
    ``slot`` ve sabit tohumun (``_EXPLORATION_SALT``) splitmix64 karışımına
    bağlıdır (aynı slot → aynı aksiyon, koşumdan koşuma birebir):

    * **hedef** — ``epoch = slot // n`` (n = havuz boyu) turunun tohumlu
      Fisher-Yates karışımı (``_exploration_epoch_order``); her tur havuzun
      tüm hedeflerini bir kez gezer. Seçilen hedef o tur zaten
      ``existing_targets`` içindeyse karışık sırada ilerideki ilk boş hedefe
      geçilir (çakışan hedef yazılmaz; hepsi doluysa keşif eklenmez).
    * **yön** — ``splitmix64(tuz ^ slot × altın)`` karma değerinin düşük biti:
      çift → ``INCREASE``, tek → ``DECREASE``.
    * **ağırlık** — aynı karma değerin üst bitlerinden
      ``EXPLORATION_WEIGHTS`` (0.35 / 0.55 / 0.75) indeksi.

    W9'daki 6 hedefli doğrusal rotasyon (36-slot sabit periyodu) yerine 22
    hedefli karışık tur rotasyonu kullanılır: ilk 60 slotta 22 hedefin
    tamamı görülür, 60 slotun 58'i farklı (hedef, yön, ağırlık) üçlüsüdür ve
    ``slot`` ile ``slot + 36`` aynı aksiyonu ÜRETMEZ. ``source_cause``
    ``EXPLORATION_CAUSE``'tır; rastgelelik yoktur.

    Raises:
        TypeError: ``slot`` tam sayı ya da ``existing_targets`` dizi değilse.
    """
    if isinstance(slot, bool) or not isinstance(slot, int):
        raise TypeError(f"slot tam sayı olmalı: {slot!r}")
    if slot < 0:
        return ()
    pool = EXPLORATION_POOL
    n = len(pool)
    epoch, position = divmod(slot, n)
    order = _exploration_epoch_order(epoch, n)
    skip = {str(target) for target in existing_targets}
    chosen: tuple[ActionType, str, str] | None = None
    for offset in range(n):
        entry = pool[order[(position + offset) % n]]
        if entry[1] not in skip:
            chosen = entry
            break
    if chosen is None:
        return ()
    action_type, target, rationale = chosen
    mixed = (_EXPLORATION_SALT ^ (slot * _EXPLORATION_GOLDEN64)) & _EXPLORATION_MASK64
    digest = _splitmix64(mixed)
    direction = Direction.INCREASE if digest & 1 else Direction.DECREASE
    weight = EXPLORATION_WEIGHTS[(digest >> 32) % len(EXPLORATION_WEIGHTS)]
    return (
        EvolutionAction(
            action_type=action_type,
            target_param=target,
            direction=direction,
            weight=weight,
            rationale=(
                f"W10 keşif rotasyonu (slot {slot}, tur {epoch + 1}): {rationale}"
            ),
            source_cause=EXPLORATION_CAUSE,
        ),
    )


def _adaptation_notes(
    boost: float,
    stagnant: int,
    plateau_state: str,
    share: float,
    dominant: bool,
    rescale: float,
    step_scale: float = 1.0,
    diversity_flips: Sequence[str] = (),
) -> tuple[str, ...]:
    """Uygulama kararlarının Türkçe gerekçelerini kurar (A1 rapor kanıtı)."""
    notes = [
        (
            f"plateau_state={plateau_state!r}, durgun tur {stagnant} → boost ×{boost:.1f}; "
            f"etkin adım çarpanı step_scale={step_scale:.1f} "
            "(merdiven: 1 tur ×2, 2 tur ×3, ≥3 tur ×4 tavan; boost ağırlığa değil "
            "adıma uygulanır)"
        ),
        (
            f"iniş-kritik kök neden ağırlık payı %{share * 100:.1f} "
            f"(eşik %{DOMINANCE_MASS_SHARE * 100:.0f}) → "
            + (
                f"iniş-lehine ×{LANDING_TILT_UP}, seyir-verimlilik ×{CRUISE_TILT_DOWN}"
                if dominant
                else "eğim uygulanmadı"
            )
        ),
    ]
    if rescale != 1.0:
        notes.append(
            f"ağırlık alanı (0, 1] için yeniden ölçekleme ×{rescale:.4f} "
            "(eğim sonrası tavan 1.0; göreli öncelikler korundu; boost step_scale'de)"
        )
    if diversity_flips:
        notes.append(
            f"çeşitlendirme: durgun tur {stagnant} → yönü ters çevrilen aksiyon(lar): "
            f"{', '.join(diversity_flips)} (deterministik döngü; aday kaynak şampiyondan "
            "türetilir, gerileme şampiyona taşınmaz)"
        )
    return tuple(notes)


def next_objective_focus(metrics: dict[str, Any]) -> str:
    """Nesil metriklerinden insan-okur hedef metni üretir (A1 nesil raporu).

    Sıralama plan.md §2 karar 16'dan gelir: tam görev başarı oranı ASIL
    hedef (≥ %99), max G İKİNCİL kısıt (≤ 3.0). Gece koşusu bulgusu
    (max_g_p99 3.323 → 1.531, başarı ±0.0) bu sıralamanın nedenini gösterir:
    başarı oranı 0 iken G iyileştirmesi döngüyü ilerletmez.

    Args:
        metrics: ``evaluate`` çıktısı ya da ``metrics.json`` içeriği;
            ``full_success_rate`` zorunludur (yoksa ya da sayısal değilse
            ``ValueError``/``TypeError``), ``max_g_p99`` ve ``plateau``
            opsiyoneldir (eksikse metin bunu dürüstçe söyler).

    Returns:
        Çok satırlı Türkçe hedef metni (son satırda sondaki ``\\n`` yoktur).
    """
    if not isinstance(metrics, dict):
        raise TypeError(f"metrics sözlük olmalı; gelen: {type(metrics).__name__}")
    rate = _as_rate(metrics.get("full_success_rate"))
    gap_pp = max(0.0, (SUCCESS_TARGET_RATE - rate)) * 100.0
    lines = [
        (
            "Evrim hedefi (plan.md §2 karar 16): tam görev başarı oranı ASIL, "
            "max G ikincil kısıt."
        ),
        (
            f"Başarı: %{rate * 100:.2f} (hedef ≥ %{SUCCESS_TARGET_RATE * 100:.1f}); "
            f"kapanacak boşluk {gap_pp:.2f} pp."
        ),
    ]
    max_g_raw = metrics.get("max_g_p99")
    if max_g_raw is None:
        lines.append(
            "Max G: ölçülemedi (max_g_p99 yok) — ikincil kısıt bu turda denetlenemedi."
        )
    else:
        max_g = _as_non_negative(max_g_raw)
        band = "kısıt bandında (≤ 3.0)" if max_g <= MAX_G_LIMIT else "KISIT İHLALİ (> 3.0)"
        lines.append(
            f"Max G: {max_g:.3f} — {band}; başarı hedefi kapanmadan G iyileştirmesi "
            "öncelik sayılmaz (gece koşusu: G −%53.9, başarı ±0.0)."
        )
    plateau = metrics.get("plateau")
    detected = plateau.get("detected") if isinstance(plateau, dict) else None
    if detected is True:
        lines.append(
            "Plateau: karar 17 tetiklendi (pencere iyileşmesi ≤ %0.05 pp). Devam "
            "onayında durgunluk boost'u (adapt_actions) adımları büyütür; hedef "
            "başarı oranı, G değil."
        )
    elif detected is False:
        lines.append("Plateau: yok — evrim sürer; ölçüt başarıdaki net iyileşme.")
    else:
        lines.append("Plateau: bilgi yok (plateau alanı eksik/yetersiz veri).")
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover — gerçek-zincir doğrulama koşumu
    import json
    import sys
    from pathlib import Path

    # SALT okuma: A8 defteri zinciri kurar, plateau kararı verir (A8 → A7 yönü).
    from snapshots.ledger import build_ledger, plateau_check

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    roots = [Path("artifacts") / f"gen{index}_run" for index in range(3)]
    rows = [row for root in roots if root.is_dir() for row in build_ledger(root)]
    if not rows:
        print("gerçek zincir yok: artifacts/gen{0,1,2}_run altında gen_NNN paketi bulunamadı")
        raise SystemExit(0)

    verdict = plateau_check(rows)
    g_values = tuple(row.max_g_p99 for row in rows if row.max_g_p99 is not None)
    print("== Gerçek zincir (A8 defteri, SALT oku) ==")
    for row in rows:
        rate = "—" if row.success_rate is None else f"%{row.success_rate * 100:.2f}"
        max_g = "—" if row.max_g_p99 is None else f"{row.max_g_p99:.3f}"
        print(f"  gen_{row.generation:03d}: tam başarı {rate}, max_g_p99 {max_g}")
    drop = (
        (g_values[0] - g_values[-1]) / g_values[0] * 100.0
        if len(g_values) >= 2 and g_values[0] > 0
        else 0.0
    )
    print(
        f"  max G düşüşü: −%{drop:.1f}; tam başarı ±0.0 (0'da kaldı) → "
        f"plateau kararı: {verdict.status} ({verdict.note})"
    )

    base_weights: dict[str, float] = {}
    for count in range(2, len(rows) + 1):
        used = rows[:count]
        source = used[-1]
        evidence = json.loads((source.run_dir / "metrics.json").read_text(encoding="utf-8"))
        recommended = recommend(evidence)
        base_weights = {action.target_param: action.weight for action in recommended}
        rates_input = tuple(row.success_rate for row in used if row.success_rate is not None)
        g_used = tuple(row.max_g_p99 for row in used if row.max_g_p99 is not None)
        state = plateau_check(used).status
        strategy = StrategyInput(
            recent_success_rates=rates_input,
            recent_max_g=g_used,
            plateau_state=state,
            current_action_weights={},
        )
        result = adapt_actions(recommended, strategy)
        print(
            f"\n== adapt_actions — gen_{source.generation:03d} kanıtı, {count} oran "
            f"(streak {result.stagnant_rounds} → boost ×{result.boost_factor:.1f}, "
            f"step_scale={result.step_scale:.1f}, state={state!r}) =="
        )
        print(
            f"  {'hedef':<26} {'temel':>6} {'boost':>5} {'step':>5} {'eğim':>5} "
            f"{'sonra':>7} {'Δ':>7}"
        )
        for action in result.actions:
            before = base_weights[action.target_param]
            denominator = before * result.rescale_factor
            tilt = action.weight / denominator if denominator > 0 else 1.0
            delta = action.weight - before
            print(
                f"  {action.target_param:<26} {before:>6.2f} {result.boost_factor:>5.1f} "
                f"{result.step_scale:>5.1f} {tilt:>5.2f} {action.weight:>7.3f} "
                f"{delta:>+7.3f}"
            )
        for note in result.notes:
            print(f"  not: {note}")

    print("\n== next_objective_focus (gen_002 metrics.json + defter plateau kararı) ==")
    focus_metrics = dict(json.loads((rows[-1].run_dir / "metrics.json").read_text()))
    focus_metrics["plateau"] = {
        "detected": verdict.detected,
        "window_generations": verdict.window_generations,
        "improvement_pct": verdict.improvement_pct,
    }
    print(next_objective_focus(focus_metrics))
