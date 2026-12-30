"""f16 FCS ↔ PX4 kanal haritası — A5 (PX4 İkizi), Faz 1 görevi.

``docs/jet_model_scan.md`` §4 Risk 1'in çözüm katmanı: JSBSim F-16 modelinin
gömülü FCS'i (roll-rate PID, g-load düzeltme, hız kompansiyonu) PX4 komut
zinciriyle çakışabileceğinden ikiz **``fcs/*-cmd-norm`` seviyesinde** sürülür.
Bu modül iki taraf arasındaki kanal eşlemesini ve gömülü yasa risk bayraklarını
taşır: ``F16_CHANNEL_MAP`` (gerçek veri), ``validate_mapping`` (autopilot_def
sözleşme uyumu) ve ``bypass_report`` (Risk 1 karar metni).

Veri kaynağı (gerçek veri, tahmin değil): JSBSim-Team/jsbsim ``master`` dalı
``aircraft/f16/f16.xml`` ``<flight_control>`` bölümü; 2026-12-17 tarihinde ham
XML'den bileşen düzeyinde doğrulandı. Dosyada tam **10** ``<channel>`` vardır
(XML bildirim sırasıyla): Flaps, Roll, Pitch, Yaw, Landing Gear, Leading Edge
Flap, Throttle, Speedbrake, Hook, Canopy. Görev listesindeki
"elevator/aileron/rudder/..." dökümü yüzey-terimlidir; gerçek karşılıkları:
flaperon ayrı kanal değildir (Roll kanalının içinde TEF sinyaliyle karışır:
``fcs/flaperon-summer``), rudder trim ayrı kanal değildir (Yaw kanalının
girdisi: ``fcs/yaw-trim-cmd-norm``), TEF/LEF/Hook/Canopy'nin harici komut
özelliği yoktur (dahilî/otomatik planlama) — bu yüzden ``drivable=False``.

PX4 eşleme şeması (gerekçe):
* Çekirdek eksenler PX4'ün kalıcı tutum/itki kontrol grubunun sırasını izler:
  ``actuator_controls_0[0]`` = roll, ``[1]`` = pitch, ``[2]`` = yaw,
  ``[3]`` = throttle (mc/fw ortak kanon). İkiz köprüsü (A6) bu grup
  çıktısını havaframe mixer'ı üzerinden ``ActuatorOutputs``'a karıştırır.
* Yardımcı fonksiyon adları PX4 ``release/1.14``
  ``src/lib/mixer_module/output_functions.yaml`` dosyasından doğrulanmıştır:
  ``Landing_Gear`` = 400, ``Landing_Gear_Wheel`` = 440.
* ``flaps``/``speedbrake`` için ortak fonksiyon kümesinde karşılık YOKTUR
  (main ve release/1.14 dallarında da doğrulandı); bu nedenle Speedbrake için
  yedek slot kararı Faz 1 köprü doğrulamasına, TEF/LEF için salt-okunur
  izlemeye bırakılmıştır (bkz. ``bypass_report``).

``FcsRole.SERVICE`` üyesi görev listesindeki 7 rolün dışındadır: gerçek
XML'de 10 kanalın 2'si (Hook, Canopy) uçuş-kontrol aktüatörü değildir; gerçek
veri önceliklidir (jet_model_scan.md §2 "FCS kanal: 10"), bu yüzden enum tek
üyeyle genişletildi ve gerekçe kanal ``notes`` alanlarına yazıldı.

Hata sözleşmesi: tür ihlalleri ``TypeError``, değer/şema ihlalleri
``ValueError`` (Türkçe mesaj; ``controller.py`` ile aynı sözleşme). Tüm
fonksiyonlar saf (yan etkisizdir); yalnız stdlib kullanılır.

Sahiplik: A5 (plan.md §14.1/§14.2) — yazma hakkı yalnızca ``px4_twin/``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "F16_CHANNEL_MAP",
    "ChannelMap",
    "FcsChannel",
    "FcsRole",
    "bypass_report",
    "validate_mapping",
]


class FcsRole(StrEnum):
    """f16 FCS kanalının PX4 komut zincirindeki rolü.

    Görev listesindeki 7 rol (PITCH/ROLL/YAW/THROTTLE/FLAP/SPEEDBRAKE/
    GEAR_STEER) birebir korunmuştur; ``SERVICE``, gerçek XML kanallarını
    (Hook, Canopy) kapsamak için eklenmiş tek üyedir (bkz. modül docstring'i).
    """

    PITCH = "PITCH"
    ROLL = "ROLL"
    YAW = "YAW"
    THROTTLE = "THROTTLE"
    FLAP = "FLAP"
    SPEEDBRAKE = "SPEEDBRAKE"
    GEAR_STEER = "GEAR_STEER"
    SERVICE = "SERVICE"


@dataclass(frozen=True, slots=True)
class FcsChannel:
    """Tek bir f16 FCS kanalının eşleme kaydı (donmuş, hash'lenebilir).

    Attributes:
        name: İkizin yazacağı (veya izleyeceği) JSBSim ``fcs/`` özelliği.
            Sürülebilir kanallarda bu bir ``*-cmd-norm`` komut özelliğidir;
            sürülemez (otomatik planlanan) kanallarda kanalın birincil
            durumu olan ``*-pos-norm`` özelliğidir.
        role: PX4 komut zincirindeki rol (``FcsRole``).
        px4_topic: PX4 tarafındaki karşılık; çekirdek eksenler
            ``actuator_controls_0[i]``, doğrulanmış yardımcı fonksiyonlar
            ``Landing_Gear``/``Landing_Gear_Wheel``; PX4 karşılığı olmayanlar
            için "yok (...)" ifadesi (gerekçe modül docstring'inde).
        f16_embedded_law: f16 FCS'inin bu kanalda gömülü düzeltmesi var mı?
            jet_model_scan.md §4 Risk 1'in kanal bazlı işareti.
        notes: Doğrulanmış XML bileşenleri + eşleme gerekçesi (Türkçe).
        drivable: Kanala dışarıdan komut yazılabilir mi? JSBSim'de harici
            komut özelliği olmayan (otomatik planlanan) kanallarda False;
            ikiz bu kanallarda komut üretmez, A6 köprüsü izler.
    """

    name: str
    role: FcsRole
    px4_topic: str
    f16_embedded_law: bool
    notes: str
    drivable: bool = True


@dataclass(frozen=True, slots=True)
class ChannelMap:
    """FcsChannel kayıtlarının donmuş toplamı (kanal haritası kabı).

    Examples:
        >>> from px4_twin.channel_map import F16_CHANNEL_MAP
        >>> len(F16_CHANNEL_MAP.actuators)
        10
        >>> F16_CHANNEL_MAP.get("fcs/elevator-cmd-norm").role.value
        'PITCH'
        >>> len(F16_CHANNEL_MAP.embedded_channels())
        6
    """

    actuators: tuple[FcsChannel, ...]

    def __post_init__(self) -> None:
        """Kabın iç tutarlılığını doğrular (tür + benzersiz kanal adı)."""
        if not isinstance(self.actuators, tuple):
            raise TypeError(
                "actuators demet (tuple) olmalı; gelen: "
                f"{type(self.actuators).__name__}"
            )
        for channel in self.actuators:
            if not isinstance(channel, FcsChannel):
                raise TypeError(
                    f"actuators öğeleri FcsChannel olmalı; gelen: "
                    f"{type(channel).__name__}"
                )
        names: list[str] = [channel.name for channel in self.actuators]
        duplicates: list[str] = sorted(
            {name for name in names if names.count(name) > 1}
        )
        if duplicates:
            raise ValueError(
                f"kanal adları benzersiz olmalı; tekrar edenler: {duplicates}"
            )

    def __len__(self) -> int:
        """Kanal sayısını döndürür (``len(F16_CHANNEL_MAP)`` == 10)."""
        return len(self.actuators)

    def __iter__(self) -> Iterator[FcsChannel]:
        """Kanallar üzerinde yineler (``for ch in F16_CHANNEL_MAP``)."""
        return iter(self.actuators)

    def __getitem__(self, index: int) -> FcsChannel:
        """Konuma göre kanal döndürür; sınır dışı ``IndexError`` yükseltir."""
        return self.actuators[index]

    def names(self) -> tuple[str, ...]:
        """Tüm kanal adlarını (``fcs/`` özelliklerini) sırayla döndürür."""
        return tuple(channel.name for channel in self.actuators)

    def get(self, name: str) -> FcsChannel:
        """Adla kanal arar; bulunamazsa Türkçe ``ValueError`` yükseltir."""
        for channel in self.actuators:
            if channel.name == name:
                return channel
        raise ValueError(
            f"kanal haritasında {name!r} yok; bilinen kanallar: "
            f"{list(self.names())}"
        )

    def by_role(self, role: FcsRole) -> tuple[FcsChannel, ...]:
        """Verilen roldeki kanalları harita sırasıyla döndürür."""
        return tuple(channel for channel in self.actuators if channel.role is role)

    def embedded_channels(self) -> tuple[FcsChannel, ...]:
        """Gömülü yasa taşıyan (``f16_embedded_law=True``) kanalları döndürür."""
        return tuple(channel for channel in self.actuators if channel.f16_embedded_law)


#: f16 FCS'inin 10 gerçek kanalı — JSBSim master ``aircraft/f16/f16.xml``
#: `<flight_control>` bildirim sırasıyla (2026-12-17 doğrulaması).
F16_CHANNEL_MAP: ChannelMap = ChannelMap(
    actuators=(
        FcsChannel(
            name="fcs/tef-pos-norm",
            role=FcsRole.FLAP,
            px4_topic="yok (salt-okunur izleme)",
            f16_embedded_law=True,
            drivable=False,
            notes=(
                "XML kanalı 'Flaps' (TEF). Harici komut özelliği yok: gear-wow "
                "ile otomatik açılır; Roll kanalında flaperon karışımına girer "
                "(fcs/flaperon-summer, -fcs/tef-control). İkiz komut üretmez."
            ),
        ),
        FcsChannel(
            name="fcs/aileron-cmd-norm",
            role=FcsRole.ROLL,
            px4_topic="actuator_controls_0[0]",
            f16_embedded_law=True,
            notes=(
                "XML kanalı 'Roll'. Gömülü: fcs/roll-rate-pid (roll-rate PID) + "
                "fcs/aileron-speed-compensated (hız kompansiyonu). Flaperon "
                "ayrı kanal değildir; left/right-flaperon-norm bu kanalda TEF "
                "sinyaliyle karışır."
            ),
        ),
        FcsChannel(
            name="fcs/elevator-cmd-norm",
            role=FcsRole.PITCH,
            px4_topic="actuator_controls_0[1]",
            f16_embedded_law=True,
            notes=(
                "XML kanalı 'Pitch'. Gömülü: fcs/g-load-pid + "
                "fcs/n-pilot-z-correction (g-load düzeltme), "
                "fcs/alpha-limiter-norm + fcs/elevator-cmd-limiter (koruma), "
                "fcs/pitch-scheduler (hız kompansiyonu); "
                "fcs/pitch-trim-cmd-norm ikincil girdi."
            ),
        ),
        FcsChannel(
            name="fcs/rudder-cmd-norm",
            role=FcsRole.YAW,
            px4_topic="actuator_controls_0[2]",
            f16_embedded_law=True,
            notes=(
                "XML kanalı 'Yaw'. Gömülü: fcs/yaw-load-pid + "
                "fcs/yaw-scheduler (hız kompansiyonu). Rudder trim ayrı kanal "
                "DEĞİL: fcs/yaw-trim-cmd-norm bu kanalın girdisidir ('varsa "
                "rudder trim' sorusunun gerçek yanıtı budur)."
            ),
        ),
        FcsChannel(
            name="fcs/steer-cmd-norm",
            role=FcsRole.GEAR_STEER,
            px4_topic="Landing_Gear_Wheel (fonksiyon 440)",
            f16_embedded_law=False,
            notes=(
                "XML kanalı 'Landing Gear' (burun tekeri direksiyonu). Hıza "
                "bağlı açı planlaması (fcs/scheduled-steer-pos-deg) açık-"
                "döngü giriş şekillendirmedir; gömülü kapalı-döngü yasa "
                "sayılmadı. Takım komutu gear/gear-cmd-norm → Landing_Gear "
                "(fonksiyon 400)."
            ),
        ),
        FcsChannel(
            name="fcs/lef-pos-norm",
            role=FcsRole.FLAP,
            px4_topic="yok (salt-okunur izleme)",
            f16_embedded_law=True,
            drivable=False,
            notes=(
                "XML kanalı 'Leading Edge Flap'. AoA/Mach ile otomatik "
                "planlanır (fcs/lef-control); harici komut özelliği yok — "
                "ikiz komut üretmez, köprü izler."
            ),
        ),
        FcsChannel(
            name="fcs/throttle-cmd-norm",
            role=FcsRole.THROTTLE,
            px4_topic="actuator_controls_0[3]",
            f16_embedded_law=False,
            notes=(
                "XML kanalı 'Throttle'. Tek F100-PW-229; fcs/throttle1 "
                "üzerinden düz normalleştirme — gömülü kapalı-döngü yasa yok "
                "(hız kompansiyonu yasaları Roll/Pitch/Yaw kanallarındadır)."
            ),
        ),
        FcsChannel(
            name="fcs/speedbrake-cmd-norm",
            role=FcsRole.SPEEDBRAKE,
            px4_topic="actuator_outputs yedek slotu (Faz 1'de kilitlenir)",
            f16_embedded_law=True,
            notes=(
                "XML kanalı 'Speedbrake'. fcs/speedbrake-alpha-limiter + "
                "fcs/speedbrake-initiate otomatiği yüksek AoA'da komutu "
                "kesebilir; PX4 v1.14 ortak fonksiyon kümesinde "
                "speedbrake/airbrake karşılığı yoktur (output_functions.yaml "
                "doğrulaması)."
            ),
        ),
        FcsChannel(
            name="fcs/hook-pos-norm",
            role=FcsRole.SERVICE,
            px4_topic="yok (uçuş-kontrol dışı)",
            f16_embedded_law=False,
            drivable=False,
            notes=(
                "XML kanalı 'Hook' (iniş kancası). Uçuş-kontrol zinciri dışı "
                "hizmet kanalı; SERVICE rolünün gerekçesi modül docstring'inde."
            ),
        ),
        FcsChannel(
            name="fcs/canopy-pos-norm",
            role=FcsRole.SERVICE,
            px4_topic="yok (uçuş-kontrol dışı)",
            f16_embedded_law=False,
            drivable=False,
            notes=(
                "XML kanalı 'Canopy'. Uçuş-kontrol zinciri dışı hizmet kanalı; "
                "fcs/canopy-trigger / fcs/canopy-control dahilî otomatiktir."
            ),
        ),
    )
)

#: Rol → eşleşme takma adları (küçük harf, alt dize eşleşmesi). "speed"
#: bilinçli olarak THROTTLE takma adlarında YOKTUR: "speedbrake" ile yanlış
#: pozitif eşleşmeyi önler (hız kontrolü için "tecs"/"throttle" kullanılır).
_ROLE_ALIASES: dict[FcsRole, tuple[str, ...]] = {
    FcsRole.PITCH: ("pitch", "elevator", "attitude", "rate"),
    FcsRole.ROLL: ("roll", "aileron", "attitude", "rate"),
    FcsRole.YAW: ("yaw", "rudder", "attitude", "rate"),
    FcsRole.THROTTLE: ("throttle", "tecs", "autothrottle", "energy"),
    FcsRole.FLAP: ("flap", "tef", "lef", "flaperon"),
    FcsRole.SPEEDBRAKE: ("speedbrake", "airbrake", "spoiler", "brake"),
    FcsRole.GEAR_STEER: ("steer", "gear", "wheel", "taxi", "ground"),
    FcsRole.SERVICE: (),
}

#: Yapısal (kanal-sürücü olmayan) blok belirteçleri; FAZLA raporu üretmez.
_STRUCTURAL_TOKENS: tuple[str, ...] = (
    "mixer",
    "allocator",
    "position",
    "navigation",
    "guidance",
    "mission",
    "phase",
    "monitor",
    "watchdog",
    "output",
    "slew",
)

#: Kanala değil ikiz yasasına referans olan kazanç anahtarları (kanal sürücüsü
#: değildir; ``fw_approach_speed_kt`` yaklaşma-hızı referansıdır, kt) — FAZLA
#: raporu üretmez (A5 hız yasası, W4-A5). ``fw_flare_hddot_kp`` flare yasasının
#: pitch hedefini sönümler; adı kanal takma adı taşımaz (W12.8).
_REFERENCE_GAIN_KEYS: frozenset[str] = frozenset(
    {"fw_approach_speed_kt", "fw_flare_hddot_kp"}
)


def _matches(token: str, channel: FcsChannel) -> bool:
    """Belirtecin kanal rolüyle eşleşip eşleşmediğini döndürür (alt dize).

    Args:
        token: Küçük harfe indirilmiş yapı bloğu veya kazanç anahtarı.
        channel: Eşleşme testine giren kanal kaydı.

    Returns:
        bool: Rol takma adlarından biri belirtecin içinde geçiyorsa True.
    """
    return any(alias in token for alias in _ROLE_ALIASES[channel.role])


def validate_mapping(
    map: ChannelMap | Sequence[FcsChannel],
    autopilot_def: dict,
) -> list[str]:
    """Kanal haritasını ``autopilot_def`` sözleşmesine göre denetler.

    Donmuş ``contracts/schemas/autopilot_def.schema.json`` v1.0.0'ın yapısını
    okur: ``structure.blocks`` (yapı ağacı) ve ``gains`` anahtarları üzerinde
    kanal kapsamını arar. Kapsam kuralı: bir kanal, rolüne ait takma ad
    (ör. PITCH için "pitch|elevator|attitude|rate") içeren bir blok veya
    kazanç anahtarıyla karşılanır. Yalnızca sürülebilir (``drivable=True``)
    ve ``SERVICE`` olmayan kanallar ZORUNLU sayılır; otomatik planlanan
    kanallar (TEF/LEF/Hook/Canopy) için referans alan blok/anahtar UYARI
    üretir (ikiz bu kanalları süremez). Kanal sürücüsü olmayan referans
    kazanç anahtarları (``_REFERENCE_GAIN_KEYS``: ör. ``fw_approach_speed_kt``,
    yaklaşma-hızı referansı kt) kapsam dışıdır; FAZLA raporu üretmez. Şema düzeyi tam doğrulama (zorunlu
    alanlar, enum'lar, ``generation >= 0``) ``PX4Twin.from_definition``'ın
    görevidir; burada yalnız tüketilen alanların tür/şema uyarısı yapılır.

    Args:
        map: ``ChannelMap`` ya da ``FcsChannel`` listesi/demeti.
        autopilot_def: Sözleşme sözlüğü (tam tanım veya alt kümesi).

    Returns:
        list[str]: Bulgu listesi (Türkçe), sırayla: ``BİLGİ`` (kapsam girdisi
        yoksa tek satır), ``EKSİK`` (karşılanmayan zorunlu kanallar, harita
        sırasıyla), ``FAZLA`` (hiçbir kanalla eşleşmeyen blok/anahtarlar),
        ``UYARI`` (yalnız sürülemez kanallarla eşleşen blok/anahtarlar).
        Sorun yoksa boş liste.

    Raises:
        TypeError: ``map``/``autopilot_def``/alt alan türleri uymazsa.
        ValueError: ``structure.blocks`` eksik (şema required) veya boş
            (şema minItems: 1) ise.

    Examples:
        >>> bos = {"name": "aday", "generation": 0, "family": "pid", "source": "candidate"}
        >>> len(validate_mapping(F16_CHANNEL_MAP, bos))  # BİLGİ + 6 EKSİK
        7
        >>> iyi = {
        ...     "name": "aday", "generation": 0, "family": "px4_param", "source": "twin",
        ...     "structure": {"blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"]},
        ...     "gains": {"fw_throttle_kp": 0.4, "steer_kp": 0.2, "speedbrake_kp": 0.1},
        ... }
        >>> validate_mapping(F16_CHANNEL_MAP, iyi)
        []
        >>> uyari = {
        ...     "name": "aday", "generation": 0, "family": "pid", "source": "candidate",
        ...     "structure": {"blocks": ["rate_ctrl", "tef_ctrl"]},
        ... }
        >>> rapor = validate_mapping(F16_CHANNEL_MAP, uyari)
        >>> len(rapor)  # 3 EKSİK (steer|throttle|speedbrake) + 1 UYARI
        4
        >>> rapor[-1][:5]
        'UYARI'
    """
    if isinstance(map, ChannelMap):
        channels: tuple[FcsChannel, ...] = map.actuators
    elif isinstance(map, (list, tuple)):
        for item in map:
            if not isinstance(item, FcsChannel):
                raise TypeError(
                    f"map öğeleri FcsChannel olmalı; gelen: {type(item).__name__}"
                )
        channels = tuple(map)
    else:
        raise TypeError(
            "map ChannelMap veya FcsChannel dizisi olmalı; gelen: "
            f"{type(map).__name__}"
        )
    if not isinstance(autopilot_def, dict):
        raise TypeError(
            f"autopilot_def sözlük olmalı; gelen: {type(autopilot_def).__name__}"
        )
    structure: object = autopilot_def.get("structure")
    blocks: list[str] = []
    if structure is not None:
        if not isinstance(structure, dict):
            raise TypeError(
                f"structure sözlük olmalı; gelen: {type(structure).__name__}"
            )
        if "blocks" not in structure:
            raise ValueError("structure içinde blocks alanı zorunlu (şema required)")
        raw_blocks: object = structure["blocks"]
        if not isinstance(raw_blocks, list):
            raise TypeError(
                f"structure.blocks liste olmalı; gelen: {type(raw_blocks).__name__}"
            )
        for block in raw_blocks:
            if not isinstance(block, str) or not block:
                raise TypeError(
                    f"yapı blok adı boş olmayan dizge olmalı; gelen: {block!r}"
                )
        if not raw_blocks:
            raise ValueError("structure.blocks boş olamaz (şema minItems: 1)")
        blocks = raw_blocks
    gains: object = autopilot_def.get("gains")
    gain_keys: list[str] = []
    if gains is not None:
        if not isinstance(gains, dict):
            raise TypeError(f"gains sözlük olmalı; gelen: {type(gains).__name__}")
        for key in gains:
            if not isinstance(key, str):
                raise TypeError(f"gains anahtarı dizge olmalı; gelen: {key!r}")
        gain_keys = list(gains)

    required: tuple[FcsChannel, ...] = tuple(
        channel
        for channel in channels
        if channel.drivable and channel.role is not FcsRole.SERVICE
    )
    nd_channels: tuple[FcsChannel, ...] = tuple(
        channel
        for channel in channels
        if not channel.drivable or channel.role is FcsRole.SERVICE
    )
    covered: set[int] = set()
    fazla: list[str] = []
    uyari: list[str] = []

    def _scan(tokens: list[str], kind: str, allow_structural: bool) -> None:
        """Belirteçleri kapsama arar; FAZLA/UYARI bulgularını biriktirir."""
        for token in tokens:
            low = token.lower()
            hit = [i for i, channel in enumerate(required) if _matches(low, channel)]
            if hit:
                covered.update(hit)
                continue
            nd_hit = [channel for channel in nd_channels if _matches(low, channel)]
            if nd_hit:
                nd_names = ", ".join(channel.name for channel in nd_hit)
                uyari.append(
                    f"UYARI: {kind} {token!r} yalnızca sürülemez kanallarla "
                    f"eşleşiyor ({nd_names}) — ikiz bu kanalı süremez."
                )
                continue
            if allow_structural and any(st in low for st in _STRUCTURAL_TOKENS):
                continue
            fazla.append(
                f"FAZLA: {kind} {token!r} haritalı sürülebilir kanallarla "
                "eşleşmiyor."
            )

    _scan(blocks, "yapı bloğu", allow_structural=True)
    _scan(
        [key for key in gain_keys if key not in _REFERENCE_GAIN_KEYS],
        "kazanç anahtarı",
        allow_structural=False,
    )

    issues: list[str] = []
    if not blocks and not gain_keys:
        issues.append(
            "BİLGİ: autopilot_def'te structure/gains yok — kapsam boş; "
            "tüm sürülebilir kanallar karşılanmıyor."
        )
    for index, channel in enumerate(required):
        if index not in covered:
            hint = "|".join(_ROLE_ALIASES[channel.role][:4])
            issues.append(
                f"EKSİK: {channel.name!r} ({channel.role.value}) — eşleşen "
                f"blok/kazanç yok (aranan: {hint})."
            )
    issues.extend(fazla)
    issues.extend(uyari)
    return issues


def bypass_report() -> str:
    """Risk 1 karar metnini üretir: gömülü yasa ↔ PX4 zinciri çakışması.

    ``docs/jet_model_scan.md`` §4 Risk 1'in kanal bazlı çözüm metni; kanal
    listesi ``F16_CHANNEL_MAP``'ten türetilir (tek veri kaynağı). A4 (Koşumcu)
    ve A6 (PX4 SITL Katmanı) köprü tasarımlarının uyması gereken sürüş
    seviyesi, kanal kuralı ve Faz 1 bypass testi kararlarını içerir.

    Returns:
        str: Çok satırlı Türkçe karar metni (kayıt, gömülü yasa envanteri,
        çakışma mekanizması, bypass kolu, denetim bölümleri).
    """
    embedded: tuple[FcsChannel, ...] = F16_CHANNEL_MAP.embedded_channels()
    lines: list[str] = [
        "== f16 FCS gömülü yasa ↔ PX4 komut zinciri: çakışma ve bypass raporu ==",
        (
            "Kaynak: docs/jet_model_scan.md §4 Risk 1; aircraft/f16/f16.xml FCS "
            "(10 kanal, 2026-12-17 ham XML doğrulaması)."
        ),
        "",
        (
            "1) GÖMÜLÜ YASALAR (f16_embedded_law=True; "
            f"{len(embedded)} kanal):"
        ),
    ]
    for channel in embedded:
        lines.append(f"   - {channel.name} ({channel.role.value}): {channel.notes}")
    lines.extend(
        [
            "",
            "2) ÇAKIŞMA MEKANİZMASI:",
            (
                "   PX4 zinciri dıştan içe position→attitude→rate olarak kapanır. "
                "İkiz, gömülü yasalı eksenlere kendi rate/damping katmanını "
                "bindirirse ÇİFT SARGI oluşur: fazlalık kazanç → salınım/yapay "
                "damping; plan.md §10 risk 3'teki ikiz↔gerçek-PX4 kalibrasyonu "
                "yanlış kazanca hizalanır."
            ),
            "",
            "3) BYPASS KOLU (karar):",
            (
                "   a. Gen 0 sürüş seviyesi: fcs/*-cmd-norm — gömülü yasalar AKTİK "
                "kalır (f16 sadakati üstün); ikiz yalnız dış döngü setpoint'ini "
                "cmd-norm'a çevirir, iç düzeltmeyi f16 FCS yapar."
            ),
            (
                "   b. Kanal kuralı: f16_embedded_law=True eksenlerde ikiz iç "
                "döngü kazancı ÜRETMEZ (pass-through); yalnız THROTTLE "
                "(fcs/throttle-cmd-norm) ve GEAR_STEER (fcs/steer-cmd-norm) "
                "gömülü yasasızdır → ikiz tam yetkili."
            ),
            (
                "   c. FLAP kanalları (TEF/LEF) drivable=False: ikiz flap komutu "
                "ÜRETMEZ; A6 köprüsü bu kanalları salt-okunur izler (JSBSim'de "
                "harici komut özelliği yoktur)."
            ),
            (
                "   d. Faz 1 bypass testi (jet_model_scan.md §5-3): sakin hava "
                "trim + tek arıza senaryosu; gömülü-yasa-açık koşumu ile JSBSim "
                "FCS override (artırım bypass) koşumu karşılaştırılır; kanal "
                "bazlı fark eşiği aşarsa bayrak matrisi güncellenir."
            ),
            (
                "   e. SPEEDBRAKE: PX4'te karşılık fonksiyon yok; ikiz komutu "
                "FCS alpha otomatiği tarafından kesebileceğinden Tier-2'de "
                "izlenmelidir."
            ),
            "",
            (
                "4) DENETİM: validate_mapping() bu kuralları autopilot_def "
                "yapısı üzerinde uygular; embedded_law=True eksenlere fazladan "
                "rate bloğu 'FAZLA/UYARI' olarak, karşılanmayan kanallar "
                "'EKSİK' olarak raporlanır."
            ),
        ]
    )
    return "\n".join(lines)
