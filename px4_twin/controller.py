"""PX4Twin — PX4 kontrol yasalarının Python ikizi çekirdeği (A5).

plan.md §2 karar 18: Tier-1 eleme kontrolcüsü; şampiyon PX4 kontrol
yasalarının yüksek sadakatli hızlı Python replikası (~1M koşu hızı korunur,
plan.md §10 bütçe tablosu). plan.md §4: gerçek PX4 SITL uçuş başına pahalı
olduğundan Tier-1'de ikiz uçurulur, sınırda kalanlar Tier-2'de gerçek PX4
SITL ile doğrulanır (iki kademeli huni).

Bu modül yalnızca stdlib kullanır; CasADi gerektiren MPC/uyarlamalı
hesaplar ``px4_twin._lazy.require_casadi`` ile tembel yüklenir (plan.md
§2 karar 20).

Gerçek ``step`` (Faz 1): sabit kanat PX4 zincirinin Python replikası —
dıştan içe ``position_ctrl → attitude_ctrl → rate_ctrl → mixer`` kaskadı.
Rate ölçümü durum sözlüğünde gelmediği için tutum açılarının filtreli sonlu
farkıyla tahmin edilir (bkz. ``_RATE_FILTER_TAU``). Komut polariteleri
ampirik olarak doğrulanmıştır (2026-12-17 JSBSim f16 probu, repo dışı):
``elevator-cmd-norm`` + = burun AŞAĞI, ``aileron-cmd-norm`` + = sağa yatış,
havada ``rudder-cmd-norm`` + = SOLA yaw (gömülü yaw yasası ters çevirir),
yerde ``steer-cmd-norm`` + = sağa dönüş. Kazanç kaynağı: ``self.gains``
(autopilot_def sözleşmesi); eksik anahtarlar ``DEFAULT_GAINS`` Gen-0
varsayılanlarını kullanır (A4'ün donmuş Gen-0 tanımı yalnızca
``fw_throttle_kp``/``steer_kp``/``speedbrake_kp`` taşır — diğer eksenler
varsayılanla uçar; not ayrıca ``DEFAULT_GAINS`` docstring'inde).

Hata sözleşmesi: tür ihlalleri ``TypeError``, değer/şema ihlalleri
``ValueError`` (Türkçe mesaj); QA kapısı (A10, plan.md §14.1) bunlara
dayanarak sözleşme testi yazabilir.

Sahiplik: A5 (plan.md §14.1/§14.2) — yazma hakkı yalnızca ``px4_twin/``.
Sözleşme: ``contracts/autopilot_def.schema.json`` v1.0.0 (plan.md §14.3-3);
üretici A5, tüketici A4 (JSBSim Koşumcu) ve A6 (PX4 SITL Katmanı).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from px4_twin.channel_map import F16_CHANNEL_MAP
from px4_twin.utils import pid_step, saturation, slew_limiter

__all__ = ["DEFAULT_GAINS", "STATE_KEYS", "PX4Twin"]

# Şema dağarcıkları: contracts/autopilot_def.schema.json (family/source enum).
# plan.md §14.4-2 gereği sözleşme değişikliği sürüm artışı ister; bu kümeler
# şemayla birebir tutulur.
_FAMILY_VALUES: frozenset[str] = frozenset({"pid", "lqr", "mpc", "adaptive", "px4_param"})
_SOURCE_VALUES: frozenset[str] = frozenset({"twin", "px4", "candidate"})

#: ``step`` girdi durumunun zorunlu anahtarları — A4'ün 100 Hz çağrı sözlüğü
#: ile birebir (runner_jsbsim/flight.py, PX4Twin 100 Hz karar hızı).
STATE_KEYS: tuple[str, ...] = (
    "t", "alt", "agl", "vt", "vc", "hdot", "phi", "theta", "psi", "phase",
)

#: Sürülebilir fcs kanalları (haritadan türetilir; 6 kanal, role sırasıyla
#: mixer çıkışları: throttle, elevator, aileron, rudder, steer, speedbrake).
COMMAND_CHANNELS: tuple[str, ...] = tuple(
    channel.name for channel in F16_CHANNEL_MAP if channel.drivable
)

KT2FPS: float = 1.68781
#: kt → fps (A4 koşumcu ile aynı sabit; tek yönlü bağımlılık için kopya).

PHASE_COUNT: int = 6
#: Görev faz sayısı (scenarios.mission FULL_MISSION ile birebir).

_ALT_TARGETS_FT: tuple[float, ...] = (500.0, 22000.0, 22000.0, 8000.0, 1500.0, 0.0)
#: Faz bazlı varsayılan irtifa hedefleri (ft, MSL) — FULL_MISSION kopyası.
_SPD_TARGETS_KT: tuple[float, ...] = (180.0, 350.0, 450.0, 300.0, 180.0, 140.0)
#: Faz bazlı varsayılan hız hedefleri (kt); faz 0'da kullanılmaz (rampa yasası).

_THETA_CLAMP: tuple[tuple[float, float], ...] = (
    (-0.10, 0.26),   # 0 KALKIS (rotaasyon mantığı ayrı işlenir)
    (0.00, 0.26),    # 1 TIRMANIS
    (-0.06, 0.17),   # 2 SEYIR
    (-0.050, 0.06),  # 3 ALCALMA (sığ dalış)
    (-0.30, 0.06),   # 4 YAKLASMA (dalış)
    (-0.12, 0.14),   # 5 INIS (glideslope + flare payı)
)
#: Faz bazlı pitch setpoint sıkıştırma aralıkları (rad) — Gen-0 taban yasası
#: ile aynı tablo; ikiz guidance kazançları bunun üzerine biner.

_AILERON_LIMIT: tuple[float, ...] = (0.30, 0.15, 0.15, 0.15, 0.40, 0.40)
#: Faz bazlı aileron komut sınırı (Gen-0 taban yasası ile aynı).

GROUND_AGL_FT: float = 5.6
#: agl bu değerin altındaysa ve t > 1.0 ise yerde sayılır (A4 kuralı).
AIRBORNE_AGL_FT: float = 100.0
#: Bu irtifaya çıkmışsa uçuş bayrağı kalıcı set edilir (speedbrake rollout).
ROTATION_VC_KT: float = 147.5
#: Rotaasyon hızı eşiği (kt). Gen-0 taban (135 + 25 × kütle kesri) kullanır;
#: ikiz durumunda kütle kesri gelmediğinden orta kütle (0.5) varsayılır.
ROTATION_AGL_FT: float = 200.0
#: Kalkış tırmanışında ilk 200 ft'de daha dik pitch hedefi (Gen-0 kuralı).

_ELEVATOR_LIMIT: float = 0.50
_RUDDER_LIMIT: float = 0.25
_STEER_LIMIT: float = 0.70
_THR_MIL: float = 0.5
#: Askeri güç komut tavanı (fcs/throttle1 = cmd × 2 → 0.5 = tam askeri).
_BANK_LIMIT: float = 0.20
_RATE_SP_LIMIT: float = 0.60
_YAW_SP_LIMIT: float = 0.30
_RATE_FILTER_TAU: float = 0.2
#: Rate tahmini 1. derece alçak geçiren zaman sabiti (sn); 100 Hz örneklemede
#: sensör gürültüsünün türev kaynaklı sallasını bastırır.

_SLEW_RATES: dict[str, float] = {
    "fcs/throttle-cmd-norm": 3.0,
    "fcs/elevator-cmd-norm": 6.0,
    "fcs/aileron-cmd-norm": 6.0,
    "fcs/rudder-cmd-norm": 6.0,
    "fcs/steer-cmd-norm": 6.0,
    "fcs/speedbrake-cmd-norm": 2.0,
}
#: Kanal bazlı slew limitleri (birim/sn). Yüzeyler A4'ün Gen-0 alçak
#: geçireniyle (tau≈0.08 sn) karşılaştırılabilir agroda; throttle daha yavaş.

DEFAULT_GAINS: dict[str, float] = {
    "fw_pitch_alt_kp": 0.00045,   # rad/ft — alt hatası → pitch setpoint
    "fw_pitch_vs_kp": 0.0022,     # rad/(fps) — tırmanma hızı geri beslemesi
    "fw_pitch_att_kp": 2.2,       # rad/s per rad — tutum → q setpoint
    "fw_pitch_att_ki": 0.0,       # (opsiyonel; Gen-0'da kapalı)
    "fw_pitch_rate_kp": 1.0,      # cmd per rad/s — q döngüsü (polarite: -u)
    "fw_roll_att_kp": 2.2,        # rad/s per rad — tutum → p setpoint
    "fw_roll_att_ki": 0.0,
    "fw_roll_rate_kp": 1.0,       # cmd per rad/s — p döngüsü
    "fw_roll_head_kp": 1.0,       # rad bank per rad rota hatası
    "fw_yaw_head_kp": 0.4,        # rad/s yaw SP per rad rota hatası
    "fw_yaw_rate_kp": 0.5,        # cmd per rad/s — r döngüsü (polarite: -u)
    "steer_kp": 3.2,              # yerde burun tekeri P (rad hatası)
    "steer_kd": 1.0,              # yerde burun tekeri D (yaw hızı)
    "fw_throttle_kp": 0.001,      # cmd per fps hız hatası (Gen-0 taban değeri)
    "fw_throttle_ki": 0.0004,     # cmd per (fps·sn); integral kıskacı ±300
    "speedbrake_kp": 0.1,         # deploy kesri per kt aşırı hız
}
#: Gen-0 varsayılan kazanç seti (autopilot_def ``gains`` anahtarı yoksa).
#: Değerler A4'ün ispatlanmış Gen-0 taban otopilotuyla hizalı seçildi; pitch
#: rate sönümünün işareti 2026-12-17 polarite probuyla DÜZELTİLDİ (taban
#: yasasındaki -kd*q terimi gömülü FCS zincirinde antisönüm üretiyordu).
#: Anahtar adları validate_mapping rol takma adlarıyla bilinçli uyumlu:
#: pitch/roll/yaw/throttle/steer/speedbrake alt dizelerini taşır.

_THR_INTEGRAL_LIMIT: float = 300.0
_ATT_INTEGRAL_LIMIT: float = 0.2
_RATE_INTEGRAL_LIMIT: float = 0.5


def _wrap_pi(angle: float) -> float:
    """Açıyı [-pi, pi] aralığına sarar (rota farkları için)."""
    while angle > math.pi:
        angle -= 2.0 * math.pi
    while angle < -math.pi:
        angle += 2.0 * math.pi
    return angle


def _check_scalar(value: object, name: str, lo: float, hi: float) -> float:
    """Sayısal skaleri doğrular; bool/künye dışı tür TypeError, aralık ValueError.

    Args:
        value: Doğrulanacak değer.
        name: Hata mesajlarında kullanılacak alan adı.
        lo: Alt sınır (dahil).
        hi: Üst sınır (dahil).

    Returns:
        float: Doğrulanmış float değer.

    Raises:
        TypeError: Değer bool ya da sayısal değilse.
        ValueError: Değer sonlu değilse ya da [lo, hi] dışındaysa.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} sayısal olmalı (int/float); gelen: {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} sonlu (finite) bir sayı olmalı; gelen: {number!r}")
    if number < lo or number > hi:
        raise ValueError(f"{name} [{lo}, {hi}] aralığında olmalı; gelen: {number!r}")
    return number


def _validate_gains(gains: dict[str, float]) -> None:
    """Kazanç sözlüğünü doğrular: anahtarlar dizge, değerler sayısal (bool hariç).

    Şema ``gains``'i serbest alanlı ``object`` olarak tanımlar; ikiz veri
    modeli değerleri ``float`` varsayar (plan.md §14.1 A5: ikiz kazançları).

    Raises:
        TypeError: ``gains`` sözlük değilse ya da anahtar/değer türü uymazsa.
    """
    if not isinstance(gains, dict):
        raise TypeError(f"gains sözlük olmalı (şema type: object); gelen: {type(gains).__name__}")
    for key, value in gains.items():
        if not isinstance(key, str):
            raise TypeError(f"gains anahtarı dizge olmalı; gelen: {key!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"gains[{key!r}] sayısal olmalı (int/float); gelen: {value!r}")


def _validate_blocks(blocks: list[str]) -> None:
    """Yapı blok listesinin türünü doğrular (liste, boş olmayan dizge öğeler).

    plan.md §2 karar 12: otopilot evrimi kazanç + yapı (kontrol bloğu
    ekleme/çıkarma); blok listesi bu evrimin sözleşmedeki taşıyıcısıdır.
    Boş liste, ``structure`` belirtilmemiş varsayılan durum olarak geçerlidir;
    ``minItems: 1`` kısıtı yalnızca ``from_definition`` içinde, sözleşmede
    ``structure`` alanı gerçekten verildiğinde zorlanır.

    Raises:
        TypeError: ``blocks`` liste değilse ya da bir öğe boş olmayan dizge
            değilse.
    """
    if not isinstance(blocks, list):
        raise TypeError(f"structure.blocks liste olmalı; gelen: {type(blocks).__name__}")
    for block in blocks:
        if not isinstance(block, str) or not block:
            raise TypeError(f"yapı blok adı boş olmayan dizge olmalı; gelen: {block!r}")


@dataclass(slots=True)
class PX4Twin:
    """Otopilot adayı: PX4 ikizinin kazanç seti + kontrol yapısı durumu.

    Alan adları ``contracts/autopilot_def.schema.json`` v1.0.0 ile birebir
    eşleşir; şemadaki iç içe ``structure.blocks`` düz ``structure_blocks``
    listesine açılır. Kazanç ve yapı evrilir (plan.md §2 karar 12), bu
    yüzden iki alan da değişebilir (non-frozen) ve varsayılanı boştur.

    ``step`` gerçek kontrol yasasını çalıştırır: faz bazlı irtifa/hız
    referans profili (``set_targets`` ile override edilebilir) → pitch/roll
    tutum PID'leri → filtreli rate tahmini üzerinden rate PID'leri → 6
    sürülebilir kanala normalize komut. Komutlar slew limiter + doygunluk
    geçirir; integral/durum ``reset()`` ile sıfırlanır.

    Attributes:
        name: Aday kimliği; yarış havuzu içinde benzersiz (şema minLength 1).
        generation: Adayın üretildiği evrim nesli (şema minimum 0).
        family: Kontrolcü ailesi; ikiz/parametre adayları ``px4_param``.
        source: Kaynak: ``twin`` / ``px4`` / ``candidate``.
        gains: Kazanç seti; anahtarlar ``DEFAULT_GAINS`` dağarcığını takip
            eder, eksik anahtar Gen-0 varsayılanına düşer.
        structure_blocks: Sıralı kontrol blok adları (ör. position_ctrl).

    Raises:
        TypeError: Alan türleri şemaya uymazsa.
        ValueError: Şema aralık/enum kısıtları ihlal edilirse.
    """

    name: str
    generation: int
    family: str
    source: str
    gains: dict[str, float] = field(default_factory=dict)
    structure_blocks: list[str] = field(default_factory=list)

    # --- dahili koşum durumu (slottan alanlar; şema verisi değildir) ---
    _integrals: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _prev_errors: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _rate_est: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _prev_att: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _prev_cmds: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _override: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _last_cmds: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _psi_ref: float | None = field(default=None, init=False, repr=False, compare=False)
    _prev_t: float | None = field(default=None, init=False, repr=False, compare=False)
    _was_airborne: bool = field(default=False, init=False, repr=False, compare=False)
    _agl_max: float = field(default=0.0, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Şemanın temel kısıtlarını doğrular ve koşum durumunu sıfırlar.

        ``structure_blocks`` için boş liste geçerlidir (varsayılan durum);
        ``minItems: 1`` yalnızca sözleşmede ``structure`` verildiğinde
        zorlanır (bkz. ``from_definition``).
        """
        if not isinstance(self.name, str):
            raise TypeError(f"name dizge olmalı; gelen: {type(self.name).__name__}")
        if not self.name.strip():
            raise ValueError(f"name boş olamaz (şema minLength: 1); gelen: {self.name!r}")
        if isinstance(self.generation, bool) or not isinstance(self.generation, int):
            raise TypeError(
                f"generation tamsayı olmalı; gelen: {type(self.generation).__name__}"
            )
        if self.generation < 0:
            raise ValueError(
                f"generation 0'dan küçük olamaz (şema minimum: 0); gelen: {self.generation}"
            )
        if self.family not in _FAMILY_VALUES:
            raise ValueError(
                f"family şema dağarcığında değil: {self.family!r} "
                f"(izinli: {sorted(_FAMILY_VALUES)})"
            )
        if self.source not in _SOURCE_VALUES:
            raise ValueError(
                f"source şema dağarcığında değil: {self.source!r} "
                f"(izinli: {sorted(_SOURCE_VALUES)})"
            )
        _validate_gains(self.gains)
        _validate_blocks(self.structure_blocks)
        # Tür değişmezi: kazançlar her yoldan float olarak saklanır; int gibi
        # sayısal girdiler tek noktada zorlanır (bool yukarıda zaten reddedildi).
        self.gains = {key: float(value) for key, value in self.gains.items()}
        self.reset()

    @classmethod
    def from_definition(cls, definition: dict) -> PX4Twin:
        """``autopilot_def`` sözleşme sözlüğünden ikiz kurar (plan.md §14.3-3).

        Zorunlu alanlar (``name``, ``generation``, ``family``, ``source``)
        eksikse ``KeyError`` yakalanıp kurulum ipuçlu Türkçe ``ValueError``
        olarak raporlanır. Opsiyonel ``gains`` değerleri ``float``'a
        zorlanır; ``structure`` verilmişse ``blocks`` zorunludur ve şema
        kısıtları (dizge öğeler, ``minItems: 1``) denetlenir. Şema
        ``additionalProperties`` kısıtı içermediğinden bilinmeyen alanlar
        yoksayılır (ileriye dönük uyumluluk).

        Args:
            definition: Şemaya uygun (veya alt kümesinde zorunlu alanları
                taşıyan) sözleşme sözlüğü.

        Returns:
            PX4Twin: Doğrulanmış ikiz kaydı.

        Raises:
            ValueError: Zorunlu alan eksik ya da bir değer/şema kısıtı
                ihlal edilirse (enum, min 0, minItems).
            TypeError: ``definition`` sözlük değilse ya da alan türleri
                uymazsa.
        """
        if not isinstance(definition, dict):
            raise TypeError(
                f"autopilot_def tanımı sözlük olmalı; gelen: {type(definition).__name__}"
            )
        try:
            name = definition["name"]
            generation = definition["generation"]
            family = definition["family"]
            source = definition["source"]
        except KeyError as exc:
            missing = exc.args[0]
            raise ValueError(
                f"autopilot_def sözleşmesinde zorunlu alan eksik: {missing!r} "
                "(contracts/autopilot_def.schema.json — name, generation, family, source)"
            ) from exc
        gains_raw: dict[str, float] = definition.get("gains", {})
        _validate_gains(gains_raw)
        blocks: list[str] = []
        structure = definition.get("structure")
        if structure is not None:
            if not isinstance(structure, dict):
                raise TypeError(f"structure sözlük olmalı; gelen: {type(structure).__name__}")
            if "blocks" not in structure:
                raise ValueError("structure içinde blocks alanı zorunlu (şema required)")
            blocks = structure["blocks"]
            _validate_blocks(blocks)
            if not blocks:
                raise ValueError("structure.blocks boş olamaz (şema minItems: 1)")
        return cls(
            name=name,
            generation=generation,
            family=family,
            source=source,
            gains=gains_raw,
            structure_blocks=blocks,
        )

    def to_definition(self) -> dict:
        """Sözleşme sözlüğüne çevirir; ``from_definition`` ile gidiş-dönüş birebirdir.

        ``gains`` her zaman yazılır (boş sözlük şemaya uygundur);
        ``structure`` ise yalnızca bloklar doluyken yazılır, çünkü şema
        ``blocks`` için ``minItems: 1`` ister — boş listede alan çıkarılarak
        şema geçerliliği korunur.
        """
        payload: dict = {
            "name": self.name,
            "generation": self.generation,
            "family": self.family,
            "source": self.source,
            "gains": dict(self.gains),
        }
        if self.structure_blocks:
            payload["structure"] = {"blocks": list(self.structure_blocks)}
        return payload

    def reset(self) -> None:
        """Dahili koşum durumunu sıfırlar (integral, önceki komut, rate tahmini).

        Yeni bir bölüm/koşum öncesi çağrılır; sözleşme alanlarına
        (``name``/``gains``/...) dokunmaz. İlk adımda türev KEYFI olmaması
        için rate tahmini ve önceki hata belleği boşaltılır; komut slew
        zinciri 0.0'dan yeniden başlar.
        """
        self._integrals.clear()
        self._prev_errors.clear()
        self._rate_est.clear()
        self._prev_att.clear()
        self._prev_cmds.clear()
        self._last_cmds.clear()
        self._psi_ref = None
        self._prev_t = None
        self._was_airborne = False
        self._agl_max = 0.0

    def set_targets(
        self,
        altitude_ft: float | None = None,
        speed_fps: float | None = None,
        roll_rad: float | None = None,
        pitch_rad: float | None = None,
        heading_rad: float | None = None,
    ) -> None:
        """Faz profilini ve/veya tutum hedeflerini override eder (opsiyonel katman).

        A4'ün mevcut çağrısında hedefler faz profilinden gelir; bu metot
        ilerideki bağlantı (A6 köprüsü, sentetik doğrulama, manuel mod) için
        esneklik sağlar. Verilen değer override olarak saklanır; ``None``
        geçilen hedef VARSAYILANA döner (faz profili / rota tutuşu).

        Args:
            altitude_ft: Mutlak irtifa hedefi (ft, MSL) veya None.
            speed_fps: Gerçek hava hızı hedefi (fps) veya None.
            roll_rad: Doğrudan yatış tutum hedefi (rad) veya None; verilirse
                rota-bazlı bank yönetimi devre dışı kalır.
            pitch_rad: Doğrudan pitch tutum hedefi (rad) veya None; verilirse
                irtifa-hız guidance'ı devre dışı kalır.
            heading_rad: Rota referansı (rad); None ise ilk adımdaki psi
                yakalanır (pist uzantısı).

        Raises:
            TypeError: Değer sayısal değilse.
            ValueError: Değer sonlu değilse ya da fiziksel aralık dışındaysa.
        """
        if altitude_ft is None:
            self._override.pop("alt_ft", None)
        else:
            self._override["alt_ft"] = _check_scalar(altitude_ft, "altitude_ft", 0.0, 60000.0)
        if speed_fps is None:
            self._override.pop("spd_fps", None)
        else:
            self._override["spd_fps"] = _check_scalar(speed_fps, "speed_fps", 50.0, 1500.0)
        if roll_rad is None:
            self._override.pop("roll_rad", None)
        else:
            self._override["roll_rad"] = _check_scalar(roll_rad, "roll_rad", -0.5, 0.5)
        if pitch_rad is None:
            self._override.pop("pitch_rad", None)
        else:
            self._override["pitch_rad"] = _check_scalar(pitch_rad, "pitch_rad", -0.5, 0.6)
        if heading_rad is None:
            self._override.pop("heading_rad", None)
        else:
            value = _check_scalar(heading_rad, "heading_rad", -4.0 * math.pi, 4.0 * math.pi)
            self._override["heading_rad"] = _wrap_pi(value)

    @property
    def last_commands(self) -> dict[str, float]:
        """Son ``step`` çağrısının ürettiği komutların kopyasını döndürür."""
        return dict(self._last_cmds)

    def _gain(self, key: str) -> float:
        """Kazanç okur: ``self.gains`` öncelikli, yoksa Gen-0 varsayılanı."""
        value = self.gains.get(key)
        return DEFAULT_GAINS[key] if value is None else float(value)

    def _pid(
        self,
        key: str,
        setpoint: float,
        measured: float,
        kp: float,
        ki: float,
        dt: float,
        integral_limit: float,
    ) -> float:
        """Tek PID eksenini çalıştırır ve durumunu slotta saklar.

        İlk adımda önceki hata güncel hatadan başlatılır (türev darbesi yok).
        Türev kazancı bilinçli 0: sönüm, ölçülen rate üzerinden iç P döngüsü
        tarafından sağlanır (hata-türevi D, 100 Hz gürültüyü büyütür).
        """
        u, error, integral = pid_step(
            setpoint,
            measured,
            self._prev_errors.get(key, setpoint - measured),
            self._integrals.get(key, 0.0),
            kp,
            ki,
            0.0,
            dt,
            integral_limit,
        )
        self._prev_errors[key] = error
        self._integrals[key] = integral
        return u

    def _update_rate_estimate(self, phi: float, theta: float, psi: float, t: float) -> None:
        """Tutum açılarının filtreli sonlu farkıyla gövde hızlarını tahmin eder.

        Durum sözlüğünde p/q/r gelmediği için rate'ler türetilir; geçen gerçek
        süre ``state["t"]`` farkından okunur (A4'ün 100 Hz çağrıları 120 Hz
        fizikte düzensiz aralıklıdır ve ``dt`` sabit geçilir — bölen olarak
        geçirilen ``dt`` değil, gerçek geçen süre kullanılır). Ham fark 1.
        derece alçak geçirenden geçirilir (``_RATE_FILTER_TAU``); ilk adımda
        ve zaman sıçramasında (t geriye gider ya da 0.5 sn'yi aşar) tahmin
        0.0'dan yeniden başlar. psi sarmalaması kısa yol farkıyla çözülür.
        """
        prev_t = self._prev_t
        if prev_t is None or not self._prev_att:
            self._rate_est = {"p": 0.0, "q": 0.0, "r": 0.0}
            self._prev_att = {"phi": phi, "theta": theta, "psi": psi}
            self._prev_t = t
            return
        dt_true = t - prev_t
        if dt_true <= 0.0 or dt_true > 0.5:
            self._rate_est = {"p": 0.0, "q": 0.0, "r": 0.0}
            self._prev_att = {"phi": phi, "theta": theta, "psi": psi}
            self._prev_t = t
            return
        p_raw = (phi - self._prev_att["phi"]) / dt_true
        q_raw = (theta - self._prev_att["theta"]) / dt_true
        r_raw = _wrap_pi(psi - self._prev_att["psi"]) / dt_true
        alpha = dt_true / (_RATE_FILTER_TAU + dt_true)
        self._rate_est["p"] += alpha * (p_raw - self._rate_est["p"])
        self._rate_est["q"] += alpha * (q_raw - self._rate_est["q"])
        self._rate_est["r"] += alpha * (r_raw - self._rate_est["r"])
        self._prev_att = {"phi": phi, "theta": theta, "psi": psi}
        self._prev_t = t

    def _pitch_setpoint(
        self, phase: int, alt: float, agl: float, vc: float, hdot: float, on_ground: bool
    ) -> float:
        """Position_ctrl pitch setpoint'ini üretir (faz profili + korumalar).

        ``set_targets(pitch_rad=...)`` verilmişse doğrudan o kullanılır
        (guidance bypass). Faz 0 kalkış: rotaasyon/tırmanış yasası; fazlar
        1-5: alt hatası + tırmanma hızı geri beslemesi, faz-bazlı sıkıştırma
        ve mush/stall korumaları Gen-0 taban yasasıyla aynıdır.
        """
        pitch_override = self._override.get("pitch_rad")
        if pitch_override is not None:
            return pitch_override
        if phase == 0:
            if on_ground:
                if vc >= ROTATION_VC_KT * KT2FPS:
                    return 0.15  # rotaasyon
                return 0.0  # yuvarlanma: burun yatık
            return 0.16 if agl < ROTATION_AGL_FT else 0.12
        alt_target = self._override.get("alt_ft", _ALT_TARGETS_FT[phase])
        raw = self._gain("fw_pitch_alt_kp") * (alt_target - alt)
        raw -= self._gain("fw_pitch_vs_kp") * hdot
        lo, hi = _THETA_CLAMP[phase]
        theta_sp = min(max(raw, lo), hi)
        if phase == 2 and vc < 240.0 * KT2FPS:  # mush koruması
            theta_sp = min(theta_sp, 0.05)
        if phase >= 4 and vc < 160.0 * KT2FPS:  # stall dalış koruması
            theta_sp = max(theta_sp, -0.02)
        if phase == 5 and on_ground:
            theta_sp = 0.0  # derotasyon
        return theta_sp

    def _roll_setpoint(self, psi_err: float, on_ground: bool) -> float:
        """Attitude_ctrl yatış setpoint'ini üretir (rota hatası → bank)."""
        roll_override = self._override.get("roll_rad")
        if roll_override is not None:
            return roll_override
        if on_ground:
            return 0.0  # yerde kanat yatay; rota burun tekeriyle tutulur
        bank = self._gain("fw_roll_head_kp") * psi_err
        return min(max(bank, -_BANK_LIMIT), _BANK_LIMIT)

    def _throttle_base(self, phase: int, t: float, agl: float, vc: float, alt: float) -> float:
        """Faz bazlı itki tabanını (feedforward) üretir — Gen-0 taban yasası.

        Motor arıza/derate bilgisi ikiz durumunda taşınmadığı için tavan
        her koşulda askeri güçtür (``_THR_MIL``); arıza enjeksiyonu A4
        katmanında kalır (Gen-1'de failure alanı state'e eklenebilir).
        """
        if phase == 0:  # KALKIS: idle → askeri rampa
            if t < 0.5:
                return 0.0
            return min((t - 0.5) / 3.0, 1.0) * _THR_MIL
        if phase == 1:  # TIRMANIS
            if agl < 1500.0:
                return 0.50
            return 0.30 if vc > 380.0 * KT2FPS else 0.42
        if phase == 2:  # SEYIR: taban + yakalama desteği
            base = 0.30
            alt_target = self._override.get("alt_ft", _ALT_TARGETS_FT[2])
            if alt_target - alt > 400.0:
                base = max(base, 0.42)
            return base
        if phase == 3:  # ALCALMA: itki destekli sığ dalış
            return 0.14
        if phase == 4:  # YAKLASMA: idle dalış
            return 0.08
        return 0.10 if vc > 150.0 * KT2FPS else 0.20  # INIS

    def _speedbrake_target(
        self, phase: int, vc: float, on_ground: bool, speed_target: float
    ) -> float:
        """Speedbrake hedef kesrini üretir (0..1; aşırı hız + rollout).

        ``speedbrake_kp`` kazancı kt bazlı aşırı hızı deploy kesrine çevirir
        (Gen-0 varsayılan 0.1 → +10 kt aşırı hızda tam deploy). PX4 fonksiyon
        kümesinde karşılığı olmadığından bu kanal ikiz-özel yedek slottur
        (channel_map ``bypass_report`` madde e).
        """
        if on_ground and self._was_airborne:
            return 1.0  # INIS rollout: aerodinamik fren
        if phase >= 4:
            excess_kt = (vc - (speed_target + 15.0 * KT2FPS)) / KT2FPS
            if excess_kt > 0.0:
                return min(self._gain("speedbrake_kp") * excess_kt, 1.0)
        return 0.0

    def step(self, state: dict, dt: float) -> dict[str, float]:
        """Tek kontrol adımını ilerletir; 6 sürülebilir kanala komut üretir.

        Zincir (dıştan içe): faz profili/hedefler → pitch guidance
        (``fw_pitch_alt_kp``/``fw_pitch_vs_kp``, faz sıkıştırmalı) → tutum
        PID'leri (roll/pitch att) → rate PID'leri (filtreli p/q/r tahmini
        üzerinden) → mixer (kanal doygunlukları) → slew limiter. Hız hattı
        ayrı PI'dir (``fw_throttle_kp/ki``) ve faz tabanı feedforward'ının
        üzerine biner. Yerde: burun tekeri PD yönlendirme + derotasyon;
        havada: rudder yaw damper (ampirik ters polarite, prob 2026-12-17).

        Args:
            state: Anlık durum sözlüğü; zorunlu anahtarlar ``STATE_KEYS``
                (A4'ün 100 Hz çağrısı: t, alt, agl, vt, vc, hdot, phi,
                theta, psi, phase). Bilinmeyen anahtarlar yoksayılır.
            dt: Adım süresi (saniye; 0 < dt <= 0.5).

        Returns:
            dict[str, float]: Sürülebilir kanal adları → normalize komut;
                değerler [-1, 1] (throttle [0, 1]) aralığındadır ve yalnızca
                ``COMMAND_CHANNELS`` (6 kanal) içerir. A4 tarafında
                ``_write(fdm, kanal, değer)`` ile fdm'e yazılır.

        Raises:
            TypeError: ``state`` sözlük değilse ya da bir değer sayısal değilse.
            ValueError: ``dt`` aralık dışı/sonlu değilse, zorunlu anahtar
                eksikse, bir durum değeri NaN/inf ise ya da hesap sonucu
                sonluluk kaybına uğrarsa.
        """
        if not isinstance(state, dict):
            raise TypeError(f"state sözlük olmalı; gelen: {type(state).__name__}")
        if isinstance(dt, bool) or not isinstance(dt, (int, float)):
            raise TypeError(f"dt sayısal olmalı (int/float); gelen: {dt!r}")
        dt_f = float(dt)
        if not math.isfinite(dt_f) or dt_f <= 0.0 or dt_f > 0.5:
            raise ValueError(f"dt (0, 0.5] aralığında sonlu olmalı; gelen: {dt_f!r}")
        missing = [key for key in STATE_KEYS if key not in state]
        if missing:
            raise ValueError(f"state sözlüğünde zorunlu anahtarlar eksik: {missing}")
        values: dict[str, float] = {}
        for key in STATE_KEYS:
            values[key] = _check_scalar(state[key], f"state[{key!r}]", -1e9, 1e9)

        t = values["t"]
        alt = values["alt"]
        agl = values["agl"]
        vt = values["vt"]
        vc = values["vc"]
        hdot = values["hdot"]
        phi = values["phi"]
        theta = values["theta"]
        psi = values["psi"]
        phase = min(max(round(values["phase"]), 0), PHASE_COUNT - 1)
        on_ground = agl < GROUND_AGL_FT and t > 1.0
        if agl > AIRBORNE_AGL_FT:
            self._was_airborne = True

        self._update_rate_estimate(phi, theta, psi, t)
        p_est = self._rate_est["p"]
        q_est = self._rate_est["q"]
        r_est = self._rate_est["r"]

        heading_override = self._override.get("heading_rad")
        if heading_override is not None:
            psi_ref = heading_override
        elif self._psi_ref is None:
            psi_ref = psi  # ilk adım: pist uzantısı (rota tutuş referansı)
            self._psi_ref = psi_ref
        else:
            psi_ref = self._psi_ref
        psi_err = _wrap_pi(psi_ref - psi)

        speed_target = self._override.get("spd_fps", _SPD_TARGETS_KT[phase] * KT2FPS)
        theta_sp = self._pitch_setpoint(phase, alt, agl, vc, hdot, on_ground)
        phi_sp = self._roll_setpoint(psi_err, on_ground)

        # --- attitude_ctrl: tutum hatası → rate setpoint ---
        p_sp = saturation(
            self._pid(
                "roll_att",
                phi_sp,
                phi,
                self._gain("fw_roll_att_kp"),
                self._gain("fw_roll_att_ki"),
                dt_f,
                _ATT_INTEGRAL_LIMIT,
            ),
            -_RATE_SP_LIMIT,
            _RATE_SP_LIMIT,
        )
        q_sp = saturation(
            self._pid(
                "pitch_att",
                theta_sp,
                theta,
                self._gain("fw_pitch_att_kp"),
                self._gain("fw_pitch_att_ki"),
                dt_f,
                _ATT_INTEGRAL_LIMIT,
            ),
            -_RATE_SP_LIMIT,
            _RATE_SP_LIMIT,
        )
        r_sp = saturation(self._gain("fw_yaw_head_kp") * psi_err, -_YAW_SP_LIMIT, _YAW_SP_LIMIT)

        # --- rate_ctrl: rate hatası → yüzey komutu (polariteler prob kaynaklı) ---
        aileron_raw = self._pid(
            "roll_rate",
            p_sp,
            p_est,
            self._gain("fw_roll_rate_kp"),
            0.0,
            dt_f,
            _RATE_INTEGRAL_LIMIT,
        )
        aileron = saturation(aileron_raw, -_AILERON_LIMIT[phase], _AILERON_LIMIT[phase])
        elevator_raw = self._pid(
            "pitch_rate",
            q_sp,
            q_est,
            self._gain("fw_pitch_rate_kp"),
            0.0,
            dt_f,
            _RATE_INTEGRAL_LIMIT,
        )
        elevator = saturation(-elevator_raw, -_ELEVATOR_LIMIT, _ELEVATOR_LIMIT)
        rudder_rate = self._pid(
            "yaw_rate",
            r_sp,
            r_est,
            self._gain("fw_yaw_rate_kp"),
            0.0,
            dt_f,
            _RATE_INTEGRAL_LIMIT,
        )
        rudder_air = saturation(-rudder_rate, -_RUDDER_LIMIT, _RUDDER_LIMIT)
        steer_raw = self._gain("steer_kp") * psi_err - self._gain("steer_kd") * r_est
        steer = saturation(steer_raw, -_STEER_LIMIT, _STEER_LIMIT)

        # --- hız hattı: faz tabanı + hız PI ---
        throttle_base = self._throttle_base(phase, t, agl, vc, alt)
        throttle_pi = self._pid(
            "throttle",
            speed_target,
            vt,
            self._gain("fw_throttle_kp"),
            self._gain("fw_throttle_ki"),
            dt_f,
            _THR_INTEGRAL_LIMIT,
        )
        throttle = saturation(throttle_base + throttle_pi, 0.0, _THR_MIL)

        sb_target = self._speedbrake_target(phase, vc, on_ground, speed_target)
        rudder = 0.0 if on_ground else rudder_air
        steer_out = steer if on_ground else 0.0

        targets: dict[str, float] = {
            "fcs/throttle-cmd-norm": throttle,
            "fcs/elevator-cmd-norm": elevator,
            "fcs/aileron-cmd-norm": aileron,
            "fcs/rudder-cmd-norm": rudder,
            "fcs/steer-cmd-norm": steer_out,
            "fcs/speedbrake-cmd-norm": sb_target,
        }
        output: dict[str, float] = {}
        for channel, target in targets.items():
            if not math.isfinite(target):
                raise ValueError(
                    f"komut hesabı sonluluk kaybına uğradı: {channel!r} → {target!r}"
                )
            value = slew_limiter(
                self._prev_cmds.get(channel, 0.0),
                target,
                _SLEW_RATES[channel],
                dt_f,
            )
            value = saturation(value, -1.0, 1.0)
            self._prev_cmds[channel] = value
            output[channel] = value
        # Takma ad (aliasing) kuralı: döndürülen sözlük hiçbir dahili durumla
        # aynı nesne OLAMAZ. ``_last_cmds`` bağımsız kopyadır; ``reset()``
        # dahili sözlüğü temizlediğinde çağıranın elindeki son komutlar
        # bozulmamalıdır (A10 hata kaydı: step↔_last_cmds aliasing).
        self._last_cmds = dict(output)
        return output

    def calibrate(self, px4_summaries: list[dict]) -> dict:
        """İkizi gerçek PX4 sonuçlarına hizalar (Faz 1 kalibrasyonuna kadar stub).

        plan.md §10 risk 3: ikiz ile gerçek PX4 arasında sadakat farkı
        kalabilir; her nesilde ``flight_summary.json`` özetlerinden (A4/A6
        üretimi) ikiz–gerçek fark ölçülür ve kazançlar hizalanır.
        Steady-state'te bu adım A4 Tier-2 koşumuyla paralel koşar
        (plan.md §14.5). Dönüş sözlüğünün biçimi (fark metrikleri +
        hizalanan kazanç raporu) Faz 1'de kilitlenecektir.

        Args:
            px4_summaries: Gerçek PX4 koşumlarının görev özetleri.

        Returns:
            dict: Kalibrasyon raporu (Faz 1'de).

        Raises:
            NotImplementedError: Faz 1 kalibrasyonuna kadar bilinçli stub.
        """
        raise NotImplementedError("Faz 1 kalibrasyonunda etkinleşir")
