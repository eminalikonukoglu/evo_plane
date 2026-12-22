"""Evrim aksiyonunu otopilota uygulama + sözleşme geri-dönüşüm kanıtı — A5 (Faz 2).

plan.md §4/§7 zincirinin otopilot tarafındaki kapanışı: A7 ``recommend`` kök
neden kanıtından ``EvolutionAction`` listesi üretir (metrics/actions.py);
A2 gövde aksiyonlarını uygular (airframe/evolve.py); bu modül otopilot
hedeflerini **gerçekten** ``autopilot_def`` sözleşmesine uygular ve sonucu
ikizin kendisiyle kanıtlar::

    RCA (metrics.engine) → aksiyon (metrics.actions)
        → gövde (A2: airframe/evolve.py) + otopilot (bu modül)
        → PX4Twin.from_definition → validate_mapping [] → step() dumanı

Kapsam:

* ``GAIN_TARGET_MAP`` — A7 hedef dizgesi (``EvolutionAction.target_param``)
  → ``autopilot_def.gains`` anahtarı / yapısal blok eşlemesi. A7
  ``ACTION_TABLE``'ındaki otopilot ve görev hedeflerinin **tam kapsamını**
  taşır: 6 kazanç hedefinin tamamı canlıdır (W9-B2: ``yaw_pid.kp`` →
  ``fw_yaw_rate_kp`` ve ``fw.approach_speed_kt`` → ``fw_approach_speed_kt``
  dâhil her kazanç anahtarı controller'da ``_gain("<anahtar>")`` ile okunur;
  ``tests/test_live_actions.py`` bunu kaynak taramasıyla doğrular), 3 yapı
  hedefi blok adı olarak ``structure.blocks``'a yazılır, 3 görev profili
  hedefi A3/A1 sahipliğindedir (skip). ``coverage_table()`` bu kapsamı
  makine-okur listeler.
* ``apply_gain_actions`` — ağırlıkla ve ``step_scale`` ile ölçeklenen
  **küçük** çarpımsal adımla kazanç güncellemesi (kp başına ±%10 bandı;
  durgunluk boost'u ``step_scale`` ×1/×2/×3/×4 → adım ±%40 tavanına kadar
  büyür); kazanç pozitifliği korunur, sahiplik dışı aksiyonlar
  ``GainApplyResult.skipped``'e gerekçesiyle düşer.
* ``roundtrip_def`` — uygulanan sözleşmenin ``from_definition →
  to_definition`` gidiş-dönüş birebirliği + ``validate_mapping`` kanıtı +
  10 adımlık sentetik ``step`` dumanı (NaN yok, komutlar aralığında).

Eşleme tablosu ve seçim gerekçesi (anahtar adları ``DEFAULT_GAINS``'ten
doğrulanmıştır; A7'nin çağrıştırdığı anahtar ikizde yoksa en yakın gerçek
anahtar seçilir ve gerekçesi burada tutulur):

* ``roll_pid.kp``     → ``gains["fw_roll_rate_kp"]`` — A7 gerekçesi "iç döngü
  yan kanal kazancı": ikizde yan kanalın iç döngüsü p rate PID'sidir
  (``fw_roll_rate_kp``, cmd per rad/s).
* ``heading_pid.kp``  → ``gains["fw_roll_head_kp"]`` — A7'nin işaret ettiği
  ``fw_heading_kp`` adında bir anahtar DEFAULT_GAINS'te YOK; rota takibinin
  gerçek dış döngü kazancı rota hatasını bank setpoint'ine çeviren
  ``fw_roll_head_kp``'dir (rad bank per rad). ``fw_yaw_head_kp`` ise yalnız
  rudder koordinasyon SP'si üretir; yol noktası takip döngüsü değildir.
* ``yaw_pid.kp``      → ``gains["fw_yaw_rate_kp"]`` — r rate döngüsü (havada
  yaw damper; yerde steer kanalı ayrıdır ve A7 hedefi değildir).
* ``throttle_pid.kp`` → ``gains["fw_throttle_kp"]`` — hız hattı PI'nin P
  kazancı; anahtar birebir (A4 Gen-0 tanımının taşıdığı tek hız kazancı).
* ``flare_pid.kp``    → ``gains["fw_pitch_vs_kp"]`` — ikizde ayrı bir flare
  PID'i yoktur: flare, Faz-5 glideslope + dikey hız yasasıdır
  (``_THETA_CLAMP[5]`` flare payıyla). A7 gerekçesi "oturma hızı kontrolü"nün
  fiilî taşıyıcısı VS geri besleme kazancıdır: ``fw_pitch_vs_kp`` arttıkça
  dalış hızı pitch setpoint'ini daha agresif yukarı iter (serbest düşüşte
  burun kaldırma tepkisi güçlenir). ``fw_pitch_alt_kp`` glideslope hatasını
  taşır; oturma hızını düzeltmez — bu yüzden VS kazancı seçildi.
* ``engine_out.recovery_block``, ``flare.trigger_altitude_m`` → kazanç
  DEĞİL, yapı: ``structure.blocks``'a blok adı eklenir (plan.md §2 karar 12:
  blok listesi yapı evriminin sözleşme taşıyıcısıdır; şema ``structure.blocks``
  alanı mevcuttur, sözleşmeye dokunulmaz). Blok adları ``channel_map``
  yapısal belirteçlerini ("guidance"/"phase") taşır ki ``validate_mapping``
  bunlara FAZLA bulgusu üretmesin. Blokun davranışsal gerçeklenmesi ikizde
  Faz 2+ işidir; bugün sözleşme taşıyıcısı yazılır.
* ``engine_out.glide_profile`` → skip: A7 tablosunda türü MISSION_PROFILE
  (otopilot değil görev profili aksiyonu; A3 üretir, A1 onaylar). Hedef
  dizgesi ``engine_out.*`` önekli olsa bile sahiplik A7 türünden okunur.

Adım boyu gerekçesi ("küçük adımlar, evrim yakınsaması" — A2'nin gövde
ilkesinin kontrol karşılığı): nesil başına kazanç değişimi ağırlıkla
ölçeklenen ±%10 bandında sınırlandırılır (``GAIN_STEP_FRACTION``):
(1) kazanç duyarlılığı geometriden yüksektir — tek nesilde %10 üstü adım
aşım/salınım/doyum eşiği gibi tepki karakterini değiştirip Monte Carlo
metrik gürültüsünü maskeleyebilir; (2) PX4 tuner pratiği kaba ayarı büyük
adımla, ince ayarı %5-10 bandıyla yapar; evrim döngüsü ince-ayar
rejimindedir; (3) kötü bir adım sonraki nesilde ters yönde küçük adımla
düzeltilebilir. ``recommend`` birleşmesi aynı hedefi tek aksiyonda
topladığından etkiler üst üste binmez.

W9-B2 adım çarpanı: ``apply_gain_actions(..., step_scale=...)`` (varsayılan
1.0 — geriye uyum). A7 ``adapt_actions`` durgunluk boost merdivenini
(×1/×2/×3/×4) bu çarpanla geçirir: etkili adım
``signed_step = yön × ağırlık × %10 × step_scale``. ``step_scale``
``[MIN_STEP_SCALE, MAX_STEP_SCALE]`` = [0.25, 4.0] bandı dışındaysa
``ValueError``; güvenlik tavanı ``MAX_ABS_SIGNED_STEP`` = ±%40'tır (weight ≤
1, %10, ×4 → en fazla ±%40; aşım ``ValueError``). Böylece değer her adımda
pozitif kalır (en kötü 0.60 × kazanç) ve taşma imkânsızdır; pozitiflik iç
değişmezi yine ``RuntimeError`` ile savunulur. Clamp (değer kırpma) YOK:
değer bandı yerine adım tavanı doğrulanır.

Kazanç pozitifliği: pozitif kazanç × (1 ± 0.40) her zaman pozitiftir
(değişmez, ``RuntimeError`` ile savunulur); ``gains``'te 0/negatif gelen
hedef kazancı DOKUNULMAZ ve ``skipped``'e gerekçeyle düşer — çarpımsal yasa
sıfır kazancı hareket ettiremez, negatif kazanç ise polarite bozar.

Sahiplik: A5 (plan.md §14.1/§14.2); yazma hakkı yalnızca ``px4_twin/``.
Sözleşme: ``contracts/autopilot_def.schema.json`` v1.0.0 DONMUŞTUR; kazanç
alanları şemanın serbest ``gains`` alanında taşınır, yapı ``structure.blocks``
ile — bu modül sözleşmeye alan EKLEMEZ.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from metrics.actions import ACTION_TABLE, ActionType, Direction, EvolutionAction

from .channel_map import F16_CHANNEL_MAP, validate_mapping
from .controller import COMMAND_CHANNELS, DEFAULT_GAINS, PX4Twin

__all__ = [
    "GAIN_STEP_FRACTION",
    "GAIN_TARGET_MAP",
    "MAX_ABS_SIGNED_STEP",
    "MAX_STEP_SCALE",
    "MIN_STEP_SCALE",
    "AppliedBlock",
    "AppliedGain",
    "GainApplyResult",
    "GainTargetSpec",
    "SkippedAction",
    "apply_gain_actions",
    "coverage_table",
    "roundtrip_def",
]

#: Birim ağırlık başına göreli kazanç adımı:
#: ``signed_step = yön × ağırlık × 0.10 × step_scale``. Birincil aksiyon
#: (0.90) step_scale=1'de ±%9, yardımcı (0.40) ±%4 etkir; gerekçe modül
#: docstring'indedir ("küçük adımlar, evrim yakınsaması").
GAIN_STEP_FRACTION: float = 0.10

MIN_STEP_SCALE: float = 0.25
#: Etkin adım çarpanı alt sınırı (metrics.strategy.MIN_STEP_SCALE ile aynı).

MAX_STEP_SCALE: float = 4.0
#: Etkin adım çarpanı üst sınırı: durgunluk boost tavanı ×4.

MAX_ABS_SIGNED_STEP: float = 0.40
#: Tek aksiyonun işaretli göreli adım tavanı (|signed_step| ≤ 0.40):
#: weight ≤ 1, GAIN_STEP_FRACTION = 0.10, step_scale ≤ 4 → en fazla ±%40;
#: pozitif kazanç × (1 − 0.40) = 0.60 × kazanç > 0 — taşma/negatiflik imkânsız.

#: Bu modülün (otopilot tarafının) sahiplik türleri; diğer türler skip'e düşer.
_OWNED_TYPES: frozenset[ActionType] = frozenset(
    {ActionType.AUTOPILOT_GAIN, ActionType.AUTOPILOT_STRUCTURE}
)

#: Sahiplik dışı aksiyon türleri için skip gerekçeleri (plan.md §4 dalı).
_FOREIGN_REASONS: dict[ActionType, str] = {
    ActionType.AIRFRAME_GEOMETRY: "gövde geometrisi A2 sahipliğindedir (airframe/evolve.py)",
    ActionType.WEIGHT_BUDGET: "kütle bütçesi A2/A1 sahipliğindedir",
    ActionType.MISSION_PROFILE: "görev profili A3 üretir, A1 onaylar",
}


@dataclass(frozen=True, slots=True)
class GainTargetSpec:
    """A7 hedef dizgesinin otopilot karşılığı (``GAIN_TARGET_MAP`` kaydı).

    Attributes:
        target_param: A7 ``EvolutionAction.target_param`` dizgesi.
        owner: Sahip yönlendirme etiketi (plan.md §14.1): ``"a5-autopilot"``
            ya da ``"a3-mission"``.
        gain_key: ``autopilot_def.gains`` anahtarı (``DEFAULT_GAINS``
            dağarcından); kazanç olmayan hedeflerde ``None``.
        structural_block: Yapı hedeflerinde ``structure.blocks``'a eklenecek
            blok adı; kazanç hedeflerinde ``None``. Adlar ``channel_map``
            yapısal belirteçleriyle seçilir (``validate_mapping`` FAZLA
            üretmesin diye).
        note: Kapsam notu; skip gerekçesi ve ``coverage_table`` buna düşer.
    """

    target_param: str
    owner: str
    gain_key: str | None
    structural_block: str | None
    note: str


#: A7 hedef dizgesi → otopilot karşılığı eşlemesi. ``metrics.ACTION_TABLE``
#: içindeki otopilot kazanç/yapı hedefleri ve görev profili hedeflerinin
#: tamamı burada kayıtlıdır; gövde hedefleri A2'nin
#: ``airframe.evolve.ACTION_TARGET_MAP``'ine aittir ve bilinçli olarak
#: burada YOKTUR (sahiplik ayrımı, plan.md §14.1).
GAIN_TARGET_MAP: dict[str, GainTargetSpec] = {
    # --- Bugün uygulanan kazanç hedefleri (A5 sahipliği) --------------------
    "roll_pid.kp": GainTargetSpec(
        target_param="roll_pid.kp",
        owner="a5-autopilot",
        gain_key="fw_roll_rate_kp",
        structural_block=None,
        note=(
            "A7 'iç döngü yan kanal kazancı' → p rate PID'si; DEFAULT_GAINS "
            "1.0 (cmd per rad/s)."
        ),
    ),
    "heading_pid.kp": GainTargetSpec(
        target_param="heading_pid.kp",
        owner="a5-autopilot",
        gain_key="fw_roll_head_kp",
        structural_block=None,
        note=(
            "fw_heading_kp yok; en yakın gerçek anahtar dış döngü rota→bank "
            "kazancı fw_roll_head_kp (rad bank per rad rota hatası). "
            "fw_yaw_head_kp yalnız rudder koordinasyon SP'sidir."
        ),
    ),
    "yaw_pid.kp": GainTargetSpec(
        target_param="yaw_pid.kp",
        owner="a5-autopilot",
        gain_key="fw_yaw_rate_kp",
        structural_block=None,
        note=(
            "r rate döngüsü (havada yaw damper); DEFAULT_GAINS 0.5 "
            "(cmd per rad/s). CANLI: controller._gain('fw_yaw_rate_kp') "
            "yaw-rate kanalını sürer."
        ),
    ),
    "throttle_pid.kp": GainTargetSpec(
        target_param="throttle_pid.kp",
        owner="a5-autopilot",
        gain_key="fw_throttle_kp",
        structural_block=None,
        note=(
            "Hız hattı PI P kazancı; anahtar birebir (Gen-0 taban 0.001, "
            "cmd per fps)."
        ),
    ),
    "flare_pid.kp": GainTargetSpec(
        target_param="flare_pid.kp",
        owner="a5-autopilot",
        gain_key="fw_pitch_vs_kp",
        structural_block=None,
        note=(
            "Ayrı flare PID'i yok (Faz-5 glideslope+VS yasası); A7 'oturma "
            "hızı kontrolü' → VS geri besleme kazancı fw_pitch_vs_kp "
            "(rad/(fps)). CANLI: controller._gain('fw_pitch_vs_kp') dikey hız "
            "yasasında (faz 3-5) okunur."
        ),
    ),
    "fw.approach_speed_kt": GainTargetSpec(
        target_param="fw.approach_speed_kt",
        owner="a5-autopilot",
        gain_key="fw_approach_speed_kt",
        structural_block=None,
        note=(
            "A7 flare_speed_law DECREASE hedefi → yaklaşma-hız referansı "
            "tabanı (kt); ikiz faz 4-5'te bu kazancı controller._approach_speed_ref "
            "içinde _gain('fw_approach_speed_kt') ile canlı okur (W9-B4 hız "
            "yasası). DEFAULT_GAINS 150.0 (plan §2b '150 kt taban')."
        ),
    ),
    # --- Bugün uygulanan yapı hedefleri (blok adı sözleşmeye yazılır) -------
    "engine_out.recovery_block": GainTargetSpec(
        target_param="engine_out.recovery_block",
        owner="a5-autopilot",
        gain_key=None,
        structural_block="engine_out_recovery_guidance",
        note=(
            "Motor arızası toparlanma bloğu structure.blocks'a eklenir "
            "(karar 12); 'guidance' yapısal belirteçlidir → validate_mapping "
            "temiz. Blok davranışı Faz 2+'da ikizde gerçeklenir."
        ),
    ),
    "flare.trigger_altitude_m": GainTargetSpec(
        target_param="flare.trigger_altitude_m",
        owner="a5-autopilot",
        gain_key=None,
        structural_block="flare_trigger_phase_gate",
        note=(
            "Flare tetik irtifası faz kapısı bloğu olarak structure.blocks'a "
            "yazılır; 'phase' yapısal belirteçlidir → validate_mapping temiz. "
            "DEFAULT_GAINS'te karşılık gelen sayısal anahtar YOK (uydurulmadı); "
            "blok adı sözleşme taşıyıcısıdır, davranışı ikizde henüz bağlanmadı."
        ),
    ),
    "flare.speed_law_block": GainTargetSpec(
        target_param="flare.speed_law_block",
        owner="a5-autopilot",
        gain_key=None,
        structural_block="flare_speed_law_guidance",
        note=(
            "A7 W4 yapı hedefi: flare penceresine yaklaşma-hız yasası bloğu; "
            "structure.blocks'a 'flare_speed_law_guidance' yazılır "
            "('guidance' yapısal belirteçlidir → validate_mapping temiz). "
            "Blok adı sözleşme taşıyıcısıdır; yasanın davranışı bu dalda "
            "controller.py'de canlıdır (fw_approach_speed_kt kazanç yolu)."
        ),
    ),
    # --- A3/A1 sahipliğindeki hedefler (skip) --------------------------------
    "engine_out.glide_profile": GainTargetSpec(
        target_param="engine_out.glide_profile",
        owner="a3-mission",
        gain_key=None,
        structural_block=None,
        note=(
            "A7 türü MISSION_PROFILE: süzülme profili görev tanımıdır; A3 "
            "üretir, A1 onaylar — hedef dizgesi engine_out.* olsa da "
            "otopilot kapsamı dışı."
        ),
    ),
    "approach.speed_margin_kt": GainTargetSpec(
        target_param="approach.speed_margin_kt",
        owner="a3-mission",
        gain_key=None,
        structural_block=None,
        note="Görev tanımı A3 üretir, A1 onaylar — otopilot kapsamı dışı.",
    ),
    "profile.approach_speed": GainTargetSpec(
        target_param="profile.approach_speed",
        owner="a3-mission",
        gain_key=None,
        structural_block=None,
        note=(
            "A7 W4 MISSION_PROFILE hedefi (approach_energy_excess / "
            "shear_energy_mgmt satırları): görev profili yaklaşma hızı A3 "
            "üretir, A1 onaylar — otopilot kapsamı dışı (ikiz tarafındaki "
            "canlı yol fw.approach_speed_kt kazancıdır)."
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class AppliedGain:
    """Kazanç pozitifliğini bozmadan uygulanan tek kazanç aksiyonunun kaydı.

    Attributes:
        target_param: A7 hedef dizgesi.
        gain_key: Güncellenen ``autopilot_def.gains`` anahtarı.
        action_type: Aksiyon türü (A7 ``ActionType``; AUTOPILOT_GAIN).
        direction: Uygulanan yön (A7 ``Direction``).
        weight: Aksiyon ağırlığı (0-1).
        signed_step: Etkili işaretli göreli adım
            (yön × ağırlık × %10 × ``step_scale``).
        before: Uygulama öncesi kazanç (anahtar yoksa DEFAULT_GAINS değeri).
        after: Uygulama sonrası kazanç (pozitif; clamp yok).
        from_default: Kazanç anahtarı sözleşmede yoktu ve DEFAULT_GAINS
            değerinden türetildi mi? (True ise uygulama anahtarı
            *malzemeler*: evrim izi sözleşmeye yazılır.)
        step_scale: Uygulamada kullanılan etkin adım çarpanı (varsayılan 1.0).
    """

    target_param: str
    gain_key: str
    action_type: ActionType
    direction: Direction
    weight: float
    signed_step: float
    before: float
    after: float
    from_default: bool
    step_scale: float = 1.0


@dataclass(frozen=True, slots=True)
class AppliedBlock:
    """``structure.blocks``'a eklenen tek yapı aksiyonunun kaydı.

    Attributes:
        target_param: A7 hedef dizgesi.
        block: Eklenen blok adı (``validate_mapping`` ile uyumlu seçilir).
        action_type: Aksiyon türü (A7 ``ActionType``; AUTOPILOT_STRUCTURE).
        direction: İstenen yön (bugün yalnız INCREASE uygulanır).
        weight: Aksiyon ağırlığı (0-1; blok ekleme sayısal adım taşımaz).
        note: Kapsam notu (blok adının seçim gerekçesi + Faz 2+ davranış).
    """

    target_param: str
    block: str
    action_type: ActionType
    direction: Direction
    weight: float
    note: str


@dataclass(frozen=True, slots=True)
class SkippedAction:
    """Uygulanamayan tek aksiyonun kaydı (gerekçe zorunlu).

    Gövde/kütle hedefleri (A2), görev profili hedefleri (A3/A1), haritada
    kayıtsız hedefler ve pozitiflik korumasına takılan kazançlar buraya
    düşer; sayıları ``GainApplyResult.skipped`` üzerinden nesil günlüğüne
    taşınır.

    Attributes:
        target_param: A7 hedef dizgesi.
        action_type: Aksiyon türü (A7 ``ActionType``).
        direction: İstenen yön (A7 ``Direction``).
        weight: Aksiyon ağırlığı (0-1).
        reason: Türkçe gerekçe (sahiplik / pozitiflik / kapsam).
    """

    target_param: str
    action_type: ActionType
    direction: Direction
    weight: float
    reason: str


@dataclass(frozen=True, slots=True)
class GainApplyResult:
    """``apply_gain_actions`` çıktısı: kayıt listeleri + sonuç sözleşmesi.

    Attributes:
        applied_gains: Kazanç aksiyonlarında uygulananlar.
        applied_blocks: Yapı aksiyonlarında ``structure.blocks``'a eklenenler.
        skipped: Uygulanamayan aksiyonlar (gerekçeyle).
        definition: Aksiyonların işlendiği **yeni** ``autopilot_def``
            sözlüğü (kanonik şema alt kümesi; girdi değiştirilmez).
    """

    applied_gains: tuple[AppliedGain, ...]
    applied_blocks: tuple[AppliedBlock, ...]
    skipped: tuple[SkippedAction, ...]
    definition: dict


def _as_contract(value: PX4Twin | dict[str, Any], arg: str) -> dict:
    """Sözleşme girdisini kanonik sözlüğe normalleştirir (girdi değişmez).

    ``PX4Twin`` → ``to_definition()``; sözlük → ``from_definition`` ile şema
    doğrulamasından geçirilip ``to_definition`` ile kanonik biçime çevrilir.
    Böylece uygulama her zaman şema-geçerli, ikiz-anlamlı bir sözleşme
    üretir; bilinmeyen alanlar (şema ``additionalProperties`` kısıtlamaz)
    ikizin kendi davranışıyla aynı şekilde düşer.
    """
    if isinstance(value, PX4Twin):
        return value.to_definition()
    if isinstance(value, dict):
        return PX4Twin.from_definition(value).to_definition()
    raise TypeError(
        f"{arg} PX4Twin ya da autopilot_def sözlüğü olmalı; gelen: {type(value).__name__}"
    )


def _validate_map() -> None:
    """Haritayı içe aktarımda doğrular (A7 kapsamı + kazanç/blok uyumu).

    1. A7 ``ACTION_TABLE``'ındaki her AUTOPILOT_GAIN/AUTOPILOT_STRUCTURE/
       MISSION_PROFILE hedefi haritada kayıtlı olmalı — A7 yeni hedef
       eklediğinde eksik kayıt import anında yakalanır.
    2. Her ``gain_key`` ``DEFAULT_GAINS`` dağarcında olmalı ("alan adını
       TESPİT ET" hedefi; en yakın anahtar seçimi burada çapraz denetlenir).
    3. Her ``structural_block`` adı ``validate_mapping``'e göre kanal
       haritasıyla uyumlu olmalı (FAZLA/UYARI üretmemeli).
    """
    scoped = {ActionType.AUTOPILOT_GAIN, ActionType.AUTOPILOT_STRUCTURE, ActionType.MISSION_PROFILE}
    targets = {
        action.target_param
        for row in ACTION_TABLE.values()
        for action in row
        if action.action_type in scoped
    }
    missing = targets - set(GAIN_TARGET_MAP)
    if missing:
        raise RuntimeError(
            f"GAIN_TARGET_MAP A7 tablosundaki otopilot/görev hedeflerini eksik biliyor: "
            f"{sorted(missing)}"
        )
    for spec in GAIN_TARGET_MAP.values():
        if spec.gain_key is not None and spec.gain_key not in DEFAULT_GAINS:
            raise RuntimeError(
                f"GAIN_TARGET_MAP[{spec.target_param!r}] kazanç anahtarı DEFAULT_GAINS'te yok: "
                f"{spec.gain_key!r}"
            )
        if spec.structural_block is None:
            continue
        probe = {
            "name": "gain_target_map_probe",
            "generation": 0,
            "family": "px4_param",
            "source": "twin",
            "structure": {"blocks": [spec.structural_block]},
        }
        findings = [
            finding
            for finding in validate_mapping(F16_CHANNEL_MAP, probe)
            if finding.startswith(("FAZLA", "UYARI"))
        ]
        if findings:
            raise RuntimeError(
                f"GAIN_TARGET_MAP[{spec.target_param!r}] yapı bloğu kanal haritasıyla "
                f"uyumsuz: {spec.structural_block!r} → {findings}"
            )


def _validate_step_scale(value: Any, label: str = "step_scale") -> float:
    """Etkin adım çarpanını [MIN_STEP_SCALE, MAX_STEP_SCALE] bandında doğrular."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} sayısal olmalı; gelen: {value!r}")
    scale = float(value)
    if not math.isfinite(scale):
        raise ValueError(f"{label} sonlu olmalı; gelen: {value!r}")
    if not MIN_STEP_SCALE <= scale <= MAX_STEP_SCALE:
        raise ValueError(
            f"{label} [{MIN_STEP_SCALE}, {MAX_STEP_SCALE}] dışında: {scale} "
            "(durgunluk boost'u ×1/×2/×3/×4 adım çarpanıdır)"
        )
    return scale


def apply_gain_actions(
    definition: PX4Twin | dict[str, Any],
    actions: Sequence[EvolutionAction],
    *,
    step_scale: float = 1.0,
) -> GainApplyResult:
    """Evrim aksiyonlarını otopilot sözleşmesine uygular (plan.md §4 Adım 6, A5).

    Kazanç aksiyonu (``AUTOPILOT_GAIN``): etki büyüklüğü ağırlıkla ölçeklenen
    küçük çarpımsal adımdır — ``signed_step = yön × ağırlık × %10`` ve yeni
    değer ``current × (1 + signed_step)``. Gerekçe modül docstring'inde
    ("küçük adımlar"; clamp yok — adım başına ±%10 zaten küçüktür, sertifika
    tavanı Faz 2+). Anahtar sözleşmede yoksa ``DEFAULT_GAINS`` değerinden
    malzelenir (``from_default=True``): evrim izi sözleşmeye yazılır, yoksa
    ikiz koşumunda değişiklik görünmez olurdu. Aksiyonlar **sırayla**
    uygulanır; aynı hedefe ikinci aksiyon gelirse birincinin çıktısı
    üzerinden hesaplanır (``recommend`` birleşmesi zaten tek aksiyon toplar).

    Yapı aksiyonu (``AUTOPILOT_STRUCTURE``): hedef ``GAIN_TARGET_MAP``'teki
    blok adı ``structure.blocks``'a eklenir (şemada alan mevcuttur; sözleşme
    DONMUŞ — alan eklenmez). DECREASE yönü bugün uygulanmaz (blok çıkarma
    Faz 2+ kararı) ve skip olur; aynı blok ikinci kez istenirse idempotent
    skip olur.

    Kural zinciri (A2 ``apply_actions`` ile paralel):

    1. ``action_type`` otopilot sahipliğinde değilse (gövde → A2, görev →
       A3/A1) aksiyon ``skipped``'e gerekçesiyle düşer — otopilota
       dokunulmaz.
    2. Hedef haritada kayıtsızsa ``skipped``'e düşer (sessiz kayıp yok).
    3. Hedef kazanç sözleşmede 0/negatifse ``skipped``'e düşer: çarpımsal
       adım pozitifliği korur ama sıfır/negatifi iyileştiremez (negatif
       kazanç polarite bozar); kazanç pozitifliği değişmezi
       ``RuntimeError`` ile savunulur (uç durum; normal yolda imkânsız).

    Args:
        definition: Uygulanacak baz sözleşme (``autopilot_def`` sözlüğü ya
            da ``PX4Twin``); **değiştirilmez**. Sözlük ``from_definition``
            ile doğrulanıp kanonik biçime çevrilir.
        actions: A7 aksiyon listesi (genelde ``metrics.actions.recommend``
            çıktısı); ``EvolutionAction`` dışı öğe reddedilir.
        step_scale: Etkin adım çarpanı (varsayılan 1.0 — geriye uyum);
            durgunluk boost merdiveni ×1/×2/×3/×4'ü apply katmanına taşır.
            ``[MIN_STEP_SCALE, MAX_STEP_SCALE]`` dışı ``ValueError``; etkili
            adım ``MAX_ABS_SIGNED_STEP`` (±%40) tavanını aşamaz.

    Returns:
        GainApplyResult: ``applied_gains``/``applied_blocks``/``skipped``
        kayıt demetleri ve ``definition`` alanında aksiyonların işlendiği
        yeni sözleşme sözlüğü. Kimlik alanları (``name``/``generation``)
        korunur; nesil artışı çağırana (A1) aittir.

    Raises:
        TypeError: ``definition`` sözlük/ikiz değilse, ``actions``
            liste/demet değilse ya da öğeler ``EvolutionAction`` değilse.
        ValueError: Aksiyon ağırlığı (0, 1] bandı dışındaysa ya da hedef
            kazanç sonlu değilse.
        RuntimeError: Pozitiflik değişmezi ihlal edilirse (iç değişmez;
            normal yolda imkânsız).
    """
    base = _as_contract(definition, "definition")
    if isinstance(actions, (str, bytes)) or not isinstance(actions, Sequence):
        raise TypeError(f"actions liste/demet olmalı; gelen: {type(actions).__name__}")
    scale = _validate_step_scale(step_scale)

    gains: dict[str, float] = dict(base["gains"])
    blocks: list[str] = list(base.get("structure", {}).get("blocks", []))

    applied_gains: list[AppliedGain] = []
    applied_blocks: list[AppliedBlock] = []
    skipped: list[SkippedAction] = []

    for action in actions:
        if not isinstance(action, EvolutionAction):
            raise TypeError(f"aksiyon EvolutionAction olmalı: {action!r}")
        if action.action_type not in _OWNED_TYPES:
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
        spec = GAIN_TARGET_MAP.get(action.target_param)
        if spec is None:
            skipped.append(
                SkippedAction(
                    target_param=action.target_param,
                    action_type=action.action_type,
                    direction=action.direction,
                    weight=action.weight,
                    reason="bilinmeyen hedef: GAIN_TARGET_MAP'te kayıt yok",
                )
            )
            continue
        if not 0.0 < action.weight <= 1.0:
            raise ValueError(f"{action.target_param}: ağırlık (0, 1] dışında: {action.weight}")

        if spec.gain_key is not None:
            current = gains.get(spec.gain_key)
            from_default = current is None
            if from_default:
                current = DEFAULT_GAINS[spec.gain_key]
            current = float(current)
            if not math.isfinite(current):
                raise ValueError(
                    f"{action.target_param}: kazanç sonlu olmalı; gelen: {current!r}"
                )
            if current <= 0.0:
                skipped.append(
                    SkippedAction(
                        target_param=action.target_param,
                        action_type=action.action_type,
                        direction=action.direction,
                        weight=action.weight,
                        reason=(
                            f"{spec.gain_key} pozitif değil ({current!r}); çarpımsal adım "
                            "pozitifliği bozar — kazanç dokunulmadan bırakıldı"
                        ),
                    )
                )
                continue
            sign = 1.0 if action.direction is Direction.INCREASE else -1.0
            signed_step = sign * action.weight * GAIN_STEP_FRACTION * scale
            if abs(signed_step) > MAX_ABS_SIGNED_STEP + 1e-12:
                raise ValueError(
                    f"{action.target_param}: etkili adım ±%{MAX_ABS_SIGNED_STEP * 100:.0f} "
                    f"tavanını aşıyor: {signed_step:.4f} (weight={action.weight}, "
                    f"step_scale={scale})"
                )
            after = current * (1.0 + signed_step)
            if not math.isfinite(after) or after <= 0.0:
                raise RuntimeError(  # iç değişmez: pozitif × (1 ± 0.4) her zaman pozitif
                    f"pozitiflik değişmezi ihlali: {spec.gain_key} {current!r} → {after!r}"
                )
            gains[spec.gain_key] = after
            applied_gains.append(
                AppliedGain(
                    target_param=action.target_param,
                    gain_key=spec.gain_key,
                    action_type=action.action_type,
                    direction=action.direction,
                    weight=action.weight,
                    signed_step=signed_step,
                    before=current,
                    after=after,
                    from_default=from_default,
                    step_scale=scale,
                )
            )
            continue

        # Yapı hedefi: blok adı structure.blocks'a eklenir (karar 12).
        block = spec.structural_block
        if action.direction is not Direction.INCREASE:
            skipped.append(
                SkippedAction(
                    target_param=action.target_param,
                    action_type=action.action_type,
                    direction=action.direction,
                    weight=action.weight,
                    reason="blok çıkarma/değiştirme Faz 2+ kararı bekler; bugün yalnız ekleme",
                )
            )
            continue
        if block in blocks:
            skipped.append(
                SkippedAction(
                    target_param=action.target_param,
                    action_type=action.action_type,
                    direction=action.direction,
                    weight=action.weight,
                    reason=f"yapı bloğu {block!r} zaten mevcut (idempotent uygulama)",
                )
            )
            continue
        blocks.append(block)
        applied_blocks.append(
            AppliedBlock(
                target_param=action.target_param,
                block=block,
                action_type=action.action_type,
                direction=action.direction,
                weight=action.weight,
                note=spec.note,
            )
        )

    payload: dict = dict(base)
    payload["gains"] = gains
    if blocks:
        payload["structure"] = {"blocks": blocks}
    return GainApplyResult(
        applied_gains=tuple(applied_gains),
        applied_blocks=tuple(applied_blocks),
        skipped=tuple(skipped),
        definition=payload,
    )


#: Duman koşusunun adım süresi (sn) — ikizin 100 Hz karar hızı.
_SMOKE_DT: float = 0.01


def _smoke_states() -> list[dict[str, Any]]:
    """10 adımlık sentetik durum dizisi üretir (yer → seyir → yaklaşma → iniş).

    Amaç kanıttır, uçuş değildir: üç faz diliminde ikizin tüm sürülebilir
    kanalları (steer yerde, rudder/aileron/elevator havada, throttle her
    fazda) en az bir kez komut üretir. Değerler A4 koşumcusunun gerçek
    aralıklarından (fps, ft, rad) örneklenmiştir.
    """
    return [
        # 1-2: yerde yuvarlanma (steer + throttle aktif)
        {"t": 10.00, "alt": 0.0, "agl": 5.0, "vt": 120.0, "vc": 120.0, "hdot": 0.0,
         "phi": 0.0, "theta": 0.0, "psi": 0.0, "phase": 0},
        {"t": 10.01, "alt": 0.0, "agl": 5.0, "vt": 140.0, "vc": 140.0, "hdot": 0.0,
         "phi": 0.0, "theta": 0.0, "psi": 0.0, "phase": 0},
        # 3-6: seyir (aileron/elevator/rudder/throttle aktif)
        {"t": 12.00, "alt": 22000.0, "agl": 20000.0, "vt": 590.0, "vc": 590.0,
         "hdot": 0.0, "phi": 0.0, "theta": 0.03, "psi": 0.0, "phase": 2},
        {"t": 12.01, "alt": 22000.0, "agl": 20000.0, "vt": 585.0, "vc": 585.0,
         "hdot": 2.0, "phi": 0.01, "theta": 0.03, "psi": 0.01, "phase": 2},
        {"t": 12.02, "alt": 22010.0, "agl": 20010.0, "vt": 580.0, "vc": 580.0,
         "hdot": 5.0, "phi": 0.02, "theta": 0.04, "psi": 0.02, "phase": 2},
        {"t": 12.03, "alt": 22030.0, "agl": 20030.0, "vt": 575.0, "vc": 575.0,
         "hdot": 8.0, "phi": 0.03, "theta": 0.04, "psi": 0.03, "phase": 2},
        # 7-8: alçalma + yaklaşma dalışı
        {"t": 13.00, "alt": 8000.0, "agl": 7000.0, "vt": 500.0, "vc": 500.0,
         "hdot": -25.0, "phi": 0.0, "theta": -0.02, "psi": 0.0, "phase": 3},
        {"t": 13.01, "alt": 1500.0, "agl": 1200.0, "vt": 420.0, "vc": 420.0,
         "hdot": -15.0, "phi": 0.0, "theta": -0.01, "psi": 0.0, "phase": 4},
        # 9-10: iniş / flare
        {"t": 14.00, "alt": 300.0, "agl": 250.0, "vt": 260.0, "vc": 260.0,
         "hdot": -8.0, "phi": 0.0, "theta": -0.01, "psi": 0.0, "phase": 5},
        {"t": 14.01, "alt": 30.0, "agl": 20.0, "vt": 230.0, "vc": 230.0,
         "hdot": -4.0, "phi": 0.0, "theta": 0.05, "psi": 0.0, "phase": 5},
    ]


def _smoke_commands(twin: PX4Twin, states: list[dict[str, Any]]) -> dict[str, Any]:
    """İkizi ``states`` üzerinden uçurur; NaN/aralık kanıtı üretir.

    Kanal aralıkları: throttle [0, 1], diğer kanallar [-1, 1] (``step``
    sözleşmesi). ``step`` Türkçe ``ValueError``/``TypeError`` yükseltirse
    kanıt hata mesajıyla raporlanır (sessiz geçilmez).
    """
    report: dict[str, Any] = {
        "steps": 0,
        "nan_count": 0,
        "range_violations": [],
        "channels": list(COMMAND_CHANNELS),
        "error": "",
    }
    violations = report["range_violations"]
    try:
        for index, state in enumerate(states):
            commands = twin.step(state, _SMOKE_DT)
            if set(commands) != set(COMMAND_CHANNELS):
                missing = sorted(set(COMMAND_CHANNELS) - set(commands))
                violations.append(f"adım {index}: eksik kanallar {missing}")
            for channel, value in commands.items():
                if not math.isfinite(value):
                    report["nan_count"] += 1
                    continue
                lo, hi = (0.0, 1.0) if channel == "fcs/throttle-cmd-norm" else (-1.0, 1.0)
                if not lo <= value <= hi:
                    violations.append(f"adım {index}: {channel}={value!r} [{lo}, {hi}] dışında")
            report["steps"] += 1
    except (TypeError, ValueError) as exc:
        report["error"] = str(exc)
    report["ok"] = (
        report["error"] == ""
        and report["nan_count"] == 0
        and not violations
        and report["steps"] == len(states)
    )
    return report


def roundtrip_def(
    definition_before: PX4Twin | dict[str, Any],
    definition_after: PX4Twin | dict[str, Any],
) -> dict[str, Any]:
    """Uygulanan sözleşmenin gerçek geri-dönüşümünü kanıtlar (RCA→ikiz zinciri).

    Zincir: iki sözleşme de ``from_definition → to_definition`` çevrimiyle
    birebir test edilir (ikizin veri modeli kayıp yapmıyor mu?) → kazanç
    deltaları ve eklenen bloklar raporlanır → ``validate_mapping`` hem ham
    hem **etkili** kazanç setiyle koşar → ``after`` ikiziyle 10 adımlık
    sentetik ``step`` dumanı uçurulur (NaN yok, komutlar aralığında).

    Etkili kazanç notu: ikiz koşumda eksik kazanç anahtarını
    ``DEFAULT_GAINS`` varsayılanıyla tamamlar (``controller._gain``); bu
    yüzden kanal kapsamı kanıtı ({@literal validate_mapping == []})
    ``{**DEFAULT_GAINS, **after.gains}`` birleşimi üzerinden aranır — ham
    bulgular da ayrıca raporlanır (A4 Gen-0 tanımı gibi kısmi kazançlı
    sözleşmelerde EKSİK satırları hamraporda görünüp etkili raporda
    kaybolur; bu bilgilendirici, hata değil).

    Args:
        definition_before: Aksiyon öncesi sözleşme (sözlük ya da ikiz).
        definition_after: Aksiyon sonrası sözleşme (sözlük ya da ikiz).

    Returns:
        Makine-okur kanıt sözlüğü (anahtarlar İngilizce, ``compare``
        geleneği; değerler/Türkçe mesajlar):

        * ``before_roundtrip`` / ``after_roundtrip``: gidiş-dönüş birebirlik.
        * ``gains_delta``: değişen kazanç anahtarları → ``{"before",
          "after", "from_default"}`` (``before`` anahtar sözleşmede yoksa
          etkin değer DEFAULT_GAINS'ten taşınır; ``from_default`` bunu
          işaretler).
        * ``blocks_added``: ``structure.blocks``'a eklenen bloklar.
        * ``validate_findings``: ham ``validate_mapping(after)`` bulguları.
        * ``validate_effective_findings``: DEFAULT_GAINS birleştirmeli
          bulgular (kanal kapsamı kanıtı).
        * ``mapping_clean``: etkili bulgular boş mu?
        * ``smoke``: ``{"steps", "nan_count", "range_violations",
          "channels", "error", "ok"}``.
        * ``ok``: birebirlik + temiz harita + duman — kapı (gate) bayrağı.

    Raises:
        TypeError: Girdiler sözleşme/ikiz değilse.
        ValueError: Şema kısıtları (zorunlu alan, enum, minItems) ihlal
            edilirse — kanıt üretilemez, sebep girdi sidefılığıdır.
    """
    before = _as_contract(definition_before, "definition_before")
    after = _as_contract(definition_after, "definition_after")

    twin_before = PX4Twin.from_definition(before)
    twin_after = PX4Twin.from_definition(after)
    before_roundtrip = twin_before.to_definition() == before
    after_roundtrip = twin_after.to_definition() == after

    gains_delta = {
        key: {
            "before": before["gains"].get(key, DEFAULT_GAINS.get(key)),
            "after": after["gains"][key],
            "from_default": key not in before["gains"],
        }
        for key in sorted(set(before["gains"]) | set(after["gains"]))
        if before["gains"].get(key, DEFAULT_GAINS.get(key)) != after["gains"].get(key)
    }
    blocks_before = list(before.get("structure", {}).get("blocks", []))
    blocks_after = list(after.get("structure", {}).get("blocks", []))
    blocks_added = [block for block in blocks_after if block not in blocks_before]

    raw_findings = validate_mapping(F16_CHANNEL_MAP, after)
    effective = dict(after)
    effective["gains"] = {**DEFAULT_GAINS, **after["gains"]}
    effective_findings = validate_mapping(F16_CHANNEL_MAP, effective)

    smoke = _smoke_commands(PX4Twin.from_definition(after), _smoke_states())

    return {
        "before_roundtrip": before_roundtrip,
        "after_roundtrip": after_roundtrip,
        "gains_delta": gains_delta,
        "blocks_added": blocks_added,
        "validate_findings": raw_findings,
        "validate_effective_findings": effective_findings,
        "mapping_clean": effective_findings == [],
        "smoke": smoke,
        "ok": (
            before_roundtrip
            and after_roundtrip
            and effective_findings == []
            and bool(smoke["ok"])
        ),
    }


def coverage_table() -> list[dict[str, Any]]:
    """A7 tablosundaki otopilot/görev aksiyonlarının bugünkü kapsamını listeler.

    Her satır bir ``EvolutionAction``'a karşılık gelir (A7 ``ACTION_TABLE``
    sırası korunur; aynı hedef iki kök nedende görünürse iki satır olur).
    ``status`` değerleri: ``"apply"`` (bugün uygulanır — kazanç ya da blok),
    ``"foreign"`` (sahiplik başka agent'ta — gövde A2, görev A3/A1).
    Gövde hedefleri haritada bilinçli YOKTUR (A2
    ``ACTION_TARGET_MAP``'inin kapsamı); README'deki eşleme tablosunun
    makine kaynağıdır.
    """
    rows: list[dict[str, Any]] = []
    for label, actions in ACTION_TABLE.items():
        for action in actions:
            spec = GAIN_TARGET_MAP.get(action.target_param)
            owned = action.action_type in _OWNED_TYPES
            if spec is not None and owned:
                if spec.gain_key is not None:
                    status = "apply"
                    detail = (
                        f"gains.{spec.gain_key} ±{GAIN_STEP_FRACTION:.0%}/ağırlık "
                        "×step_scale (controller._gain canlı okur)"
                    )
                else:
                    status = "apply"
                    detail = f"structure.blocks += {spec.structural_block}"
                owner = spec.owner
            elif spec is not None:
                status = "foreign"
                detail = spec.note
                owner = spec.owner
            else:
                status = "foreign"
                detail = _FOREIGN_REASONS[action.action_type]
                owner = "a2-airframe"
            rows.append(
                {
                    "root_cause": label,
                    "action_type": str(action.action_type),
                    "target_param": action.target_param,
                    "direction": str(action.direction),
                    "weight": action.weight,
                    "owner": owner,
                    "status": status,
                    "detail": detail,
                }
            )
    return rows


_validate_map()
