"""Senaryo veri modelleri — A3 (Senaryo Üretici).

``contracts/scenario.schema.json`` alan adlarıyla birebir eşleşen veri
sınıfları. Senaryo tanımı plan.md §6'yı izler: tam görev profili (kalkış →
tırmanış → seyir → alçalma → yaklaşma → iniş), 0–40 kt rüzgâr + gust + shear
katmanı, boş ağırlık → MTOW+%20 kütle aralığı ve 4 arıza türü.

Şema v1.1.0 (geriye-uyumlu) üretim dolgusu: ``to_dict`` çıktısı zorunlu
alanların DÜZENİNİ koruyup sona opsiyonel ``phases`` dizisini ekler;
``payload.margin_kg`` yalnızca üretici (``ScenarioGenerator``) aşırıyük
marjını TÜRETEBİLDİĞİNDE yazılır — alan yoksa tüketiciler nötr davranır
(v1.0.0 geriye-uyumu).

Sahiplik: A3 (plan.md §14.1); yazma hakkı yalnızca ``scenarios/`` klasöründe.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

FAILURE_TYPES: tuple[str, ...] = (
    "none",
    "engine",
    "flap_gear",
    "cg_shift",
    "sensor_noise",
)
# Desteklenen arıza türleri (plan.md §2 karar 4: motor, flap/iniş takımı,
# CG kayması/aşırı yük, sensör gürültüsü; "none" arızasız köşeler içindir).

ONSET_PHASES: tuple[str, ...] = ("takeoff", "climb", "cruise", "approach", "landing")
# Görev fazları (plan.md §6); arıza enjeksiyonu bunlardan birinde başlar.


@dataclass(frozen=True, slots=True)
class Wind:
    """Rüzgâr durumu: hız, yön, gust ve irtifa-bağımlı shear katmanı.

    plan.md §2 karar 5: 0–40 kt sabit yan/baş/karma rüzgâr + gust + shear
    katmanı (Dryden türbülansı yok).
    """

    speed_kt: float
    direction_deg: float
    gust_kt: float
    shear_enabled: bool
    shear_top_alt_m: float

    def __post_init__(self) -> None:
        """Temel fiziksel aralıkları doğrular."""
        if self.speed_kt < 0.0:
            raise ValueError(f"speed_kt negatif olamaz: {self.speed_kt}")
        if self.gust_kt < 0.0:
            raise ValueError(f"gust_kt negatif olamaz: {self.gust_kt}")
        if not 0.0 <= self.direction_deg <= 360.0:
            raise ValueError(f"direction_deg [0, 360] dışında: {self.direction_deg}")
        if self.shear_top_alt_m < 0.0:
            raise ValueError(f"shear_top_alt_m negatif olamaz: {self.shear_top_alt_m}")

    def to_dict(self) -> dict[str, Any]:
        """Şema anahtar adlarıyla sözlük döndürür (shear → {enabled, top_alt_m})."""
        return {
            "speed_kt": self.speed_kt,
            "direction_deg": self.direction_deg,
            "gust_kt": self.gust_kt,
            "shear": {
                "enabled": self.shear_enabled,
                "top_alt_m": self.shear_top_alt_m,
            },
        }


@dataclass(frozen=True, slots=True)
class Failure:
    """Arıza enjeksiyonu: tür, başlangıç görev fazı ve şiddet (0..1).

    plan.md §2 karar 4. Şiddet 0.0 = arızasız, 1.0 = tam şiddet.
    """

    type: str
    onset_phase: str
    severity: float

    def __post_init__(self) -> None:
        """Sözcük dağarcığını ve şiddet aralığını doğrular."""
        if self.type not in FAILURE_TYPES:
            raise ValueError(f"bilinmeyen arıza türü: {self.type!r}")
        if self.onset_phase not in ONSET_PHASES:
            raise ValueError(f"bilinmeyen görev fazı: {self.onset_phase!r}")
        if not 0.0 <= self.severity <= 1.0:
            raise ValueError(f"severity [0, 1] aralığında değil: {self.severity}")

    def to_dict(self) -> dict[str, Any]:
        """Şema anahtar adlarıyla sözlük döndürür ({type, onset_phase, severity})."""
        return {
            "type": self.type,
            "onset_phase": self.onset_phase,
            "severity": self.severity,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class Scenario:
    """Tek uçuş senaryosu kaydı (A3 → A4/A6 sözleşme kaydı).

    ``profile`` varsayılanı tam görev profilidir (plan.md §2 karar 3, §6).
    Alanlar salt okunurdur ve anahtar-kelime ile kurulur; ``to_dict`` çıktısı
    ``contracts/scenario.schema.json`` alan adlarıyla birebir eşleşir.

    ``payload_margin_kg`` şema v1.1.0 ``payload.margin_kg`` alanının üretici
    türetimidir (MTOW üstü aşırıyük miktarı, kg): ``None`` → alan ŞEMAYA
    YAZILMAZ (v1.0.0 geriye-uyumu; tüketiciler nötr); sayı → ``payload``
    bloğu ``{"margin_kg": <değer>}`` olarak eklenir. Türetim üreticinin işidir
    (``ScenarioGenerator``: kütle MTOW üstündeyse ``kütle − MTOW``); bu model
    alanı yalnızca türetilmiş değeri taşır.
    """

    scenario_id: str
    seed: int
    profile: str = "full_mission"
    wind: Wind
    mass_kg: float
    cg_offset_m: float
    failure: Failure
    payload_margin_kg: float | None = None

    def __post_init__(self) -> None:
        """Kütle gibi temel alanları doğrular; CG'de sınır aşımına izin verilir."""
        if self.mass_kg <= 0.0:
            raise ValueError(f"mass_kg pozitif olmalı: {self.mass_kg}")
        if self.payload_margin_kg is not None:
            margin = self.payload_margin_kg
            if isinstance(margin, bool) or not isinstance(margin, (int, float)):
                raise TypeError(
                    f"payload_margin_kg sayısal olmalı ya da None: {margin!r}"
                )
            if margin < 0.0:
                raise ValueError(
                    f"payload_margin_kg negatif olamaz (şema minimum 0): {margin}"
                )

    def to_dict(self) -> dict[str, Any]:
        """Şemayla birebir eşleşen sözlük döndürür (v1.1.0 dolgusu dahil).

        Anahtar DÜZENİ korunur (şema 1.0.0 required alanları önce, sırasıyla);
        v1.1.0 opsiyonel alanlar yalnızca SONA EKLENİR:

        * ``phases``: 6 fazlı görev detayı — yalnız ``profile`` tam görev
          profiliyken yazılır (tek-faz profilde 6 fazlı detay yalan olurdu).
          İçerik ``mission.phases_to_schema`` ile kod tanımından çevrilir;
          tembel import, ``mission → generator → models`` döngüsünü kırar.
        * ``payload``: ``payload_margin_kg`` türetildiyse
          ``{"margin_kg": ...}`` bloğu; türetilmediyse alan hiç görünmez.
        """
        record: dict[str, Any] = {
            "scenario_id": self.scenario_id,
            "seed": self.seed,
            "profile": self.profile,
            "wind": self.wind.to_dict(),
            "mass_kg": self.mass_kg,
            "cg_offset_m": self.cg_offset_m,
            "failure": self.failure.to_dict(),
        }
        if self.profile == "full_mission":
            from .mission import phases_to_schema  # tembel import: döngüyü kırar

            record["phases"] = phases_to_schema()
        if self.payload_margin_kg is not None:
            record["payload"] = {"margin_kg": self.payload_margin_kg}
        return record
