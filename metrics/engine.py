"""Metrik motoru ve kök neden sınıflandırıcı — A7 (Metrik & Kök Neden).

``flight_summary`` kayıtlarını (A4/A6 üretimi) ``metrics`` sözleşmesi
sözlüğüne çevirir (plan.md §14.1 A7). Başarı tanımı plan.md §6'dan gelir:
kaza, iniş G > 3.0, pistten çıkma, görev hedefi kaçırma = başarısızlık
(plan.md §2 karar 8); go-around = yarı başarı (plan.md §2 karar 9).
Hedefler: tam görev başarısı >= %99, max G <= 3.0 (plan.md §2 karar 16).

Üç saf fonksiyon sunar:

* ``evaluate``            — uçuş özetlerinden nesil metrikleri
* ``classify_root_cause`` — kural tabanlı RCA: fiziksel/kontrol etiketleri
* ``detect_plateau``      — plateau dedektörü (plan.md §2 karar 17)

Hepsi stateless'tır ve yalnız stdlib kullanır (Python 3.11+). RCA kuralları
bu aşamada sezgiseldir; Faz 2'de ML/istatistikle rafine edilecektir
(plan.md §11 Faz 2). Kural tablosu ve rafinasyon notları için
``metrics/README.md`` dosyasına bakınız.

Sahiplik: A7 (plan.md §14.2) — yazma hakkı yalnızca ``metrics/`` klasöründe.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

__all__ = [
    "FAILURE_REASONS",
    "OUTCOMES",
    "PLATEAU_THRESHOLD_PCT",
    "PLATEAU_WINDOW",
    "RCA_APPROACH_ENERGY_EXCESS",
    "RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT",
    "RCA_FLARE_SPEED_LAW",
    "RCA_HEAVY_SHEAR_CRASH",
    "RCA_LATERAL_ENERGY_MGMT",
    "RCA_LATE_FLARE",
    "RCA_RUDDER_SATURATION_CROSSWIND",
    "RCA_SHEAR_ENERGY_MGMT",
    "RCA_TAILSTRIKE_HIGH_WEIGHT",
    "RCA_TRAJECTORY_TRACKING_WEAKNESS",
    "RCA_WIND_SHEAR_ENERGY_MGMT",
    "MetricsEngine",
    "classify_root_cause",
    "detect_plateau",
    "evaluate",
]

OUTCOMES: tuple[str, ...] = ("full_success", "partial_success", "failure")
# flight_summary.schema.json "outcome" enum'u (A4/A6 → A7 sözleşmesi);
# go-around = partial_success (plan.md §2 karar 9: yarı başarı politikası).

FAILURE_REASONS: tuple[str, ...] = (
    "crash",
    "hard_landing",
    "runway_exit",
    "mission_target_missed",
)
# flight_summary.schema.json "failure_reasons" enum'u; başarısızlık tanımı
# plan.md §2 karar 8: kaza, sert iniş (G > 3.0), pistten çıkma, hedef kaçırma.

PLATEAU_WINDOW: int = 3
# plan.md §2 karar 17: iyileşme penceresi (3 ardışık nesil).

PLATEAU_THRESHOLD_PCT: float = 0.05
# plan.md §2 karar 17: pencere iyileşmesi bu yüzde puanının altındaysa dur.

CROSSWIND_RULE_KT: float = 25.0
# RCA kural 1 eşiği: >= 25 kt rüzgâr + pistten çıkma → dümen doyumu etiketi.

RCA_RUDDER_SATURATION_CROSSWIND: str = "rudder_saturation_crosswind"
RCA_TAILSTRIKE_HIGH_WEIGHT: str = "tailstrike_high_weight"
RCA_WIND_SHEAR_ENERGY_MGMT: str = "wind_shear_energy_mgmt"
RCA_LATE_FLARE: str = "late_flare"
RCA_TRAJECTORY_TRACKING_WEAKNESS: str = "trajectory_tracking_weakness"
RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT: str = "engine_out_recovery_insufficient"

# W4 genişlemesi (plan.md w4_five_agent_plan.md §2c/§3): kalıntı outcome
# reason'ları için yeni RCA etiketleri. a4'ün canonical ``NEW_FAILURE_REASONS``
# üçlüsü (``runner_jsbsim/flight.py``; şema v1.2.0 enum'u) burada LITERAL
# kullanılır — import kurulmaz, birebir eşlik koordinatör grep'iyle denetlenir
# (tek-kaynak ilkesi: a10 şema sabiti, a4 üretimi, a7 kural anahtarı).
RCA_FLARE_SPEED_LAW: str = "flare_speed_law"
RCA_APPROACH_ENERGY_EXCESS: str = "approach_energy_excess"
RCA_LATERAL_ENERGY_MGMT: str = "lateral_energy_mgmt"
RCA_SHEAR_ENERGY_MGMT: str = "shear_energy_mgmt"
RCA_HEAVY_SHEAR_CRASH: str = "heavy_shear_crash"


def _as_reasons(summary: dict[str, Any]) -> list[str]:
    """Uçuş özetindeki ``failure_reasons`` listesini güvenle döndürür."""
    reasons = summary.get("failure_reasons")
    if isinstance(reasons, (list, tuple)):
        return [str(reason) for reason in reasons]
    return []


def _as_number(value: Any) -> float | None:
    """Sayıyı ``float``'a çevirir; bool/None/sayı dışı değerlerde ``None`` döner."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _percentile(values: list[float], pct: float) -> float:
    """Sıralı listede ``ceil(p * (n - 1))`` indeksli yüzde değeri döndürür.

    A7 kuralı: ``max_g_p99``, sıralı ``max_g`` değerlerinde tavan indeksle
    alınır. Boş listede şema alt sınırıyla uyumlu olarak ``0.0`` döner.
    """
    if not values:
        return 0.0
    ordered = sorted(values)
    index = math.ceil(pct * (len(ordered) - 1))
    return ordered[min(index, len(ordered) - 1)]


def _neutral_plateau() -> dict[str, Any]:
    """Geçmiş verilmediğinde nötr plateau kaydı (şemanın zorunlu alanı)."""
    return {
        "detected": False,
        "window_generations": PLATEAU_WINDOW,
        "improvement_pct": 0.0,
    }


def evaluate(
    summaries: list[dict[str, Any]],
    generation: int,
    *,
    history: list[dict[str, Any]] | None = None,
    scenarios: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Uçuş özetlerinden ``metrics`` sözleşmesi sözlüğü üretir.

    ``summaries``: A4/A6 üretimi ``flight_summary`` kayıtları (boş liste
    ``ValueError`` fırlatır). ``generation``: metriklerin ait olduğu nesil
    (şemada ``minimum: 0``). İsteğe bağlı ``history`` verilirse ``plateau``
    ``detect_plateau`` ile hesaplanır; verilmezse şema zorunlu alanı nötr
    dolguyla doldurulur. İsteğe bağlı ``scenarios`` araması RCA kurallarına
    senaryo bağlamı verir (bkz. ``classify_root_cause``).

    ``wind_limit_kt`` bu aşamada hesaplanamadığı için anahtar hiç konmaz
    (opsiyonel şema alanı). Sonuç, ``contracts/schemas/metrics.schema.json``
    alan adlarıyla birebir sözlüktür.

    W10: ``infra_failure: True`` taşıyan uçuşlar (izole edilmiş istisna /
    watchdog düşmesi — ölçüm gelmemiştir) oranların, G dağılımının ve RCA'nın
    paydasından **çıkarılır**; başarısızlık olarak sayılmazlar. Geçerli hiç
    uçuş kalmazsa ``ValueError`` fırlatılır (nesil 0% başarı diye yazılmaz).
    """
    if not summaries:
        raise ValueError("Değerlendirilecek uçuş özeti yok")
    if generation < 0:
        raise ValueError(f"generation negatif olamaz: {generation}")
    for summary in summaries:
        if not isinstance(summary, dict):
            raise TypeError(f"uçuş özeti sözlük olmalı: {summary!r}")
    valid = [summary for summary in summaries if not summary.get("infra_failure")]
    if not valid:
        raise ValueError(
            "Değerlendirilebilecek geçerli uçuş yok: tüm özetler infra_failure"
        )
    unknown = sorted(
        {
            str(summary.get("outcome"))
            for summary in valid
            if summary.get("outcome") not in OUTCOMES
        }
    )
    if unknown:
        allowed = ", ".join(OUTCOMES)
        raise ValueError(f"bilinmeyen outcome değerleri: {unknown!r} (izinli: {allowed})")

    full = 0
    partial = 0
    crashes = 0
    tailstrikes = 0
    g_values: list[float] = []
    for summary in valid:
        outcome = summary.get("outcome")
        reasons = _as_reasons(summary)
        if outcome == "full_success":
            full += 1
        elif outcome == "partial_success":
            partial += 1
        elif outcome == "failure" and "crash" in reasons:
            crashes += 1
        if summary.get("tailstrike") is True:
            tailstrikes += 1
        max_g = _as_number(summary.get("max_g"))
        if max_g is not None:
            g_values.append(max_g)

    total = len(valid)
    plateau = detect_plateau(history) if history is not None else _neutral_plateau()
    return {
        "generation": generation,
        "full_success_rate": full / total,
        "partial_success_rate": partial / total,
        "crash_rate": crashes / total,
        "max_g_p99": _percentile(g_values, 0.99),
        "plateau": plateau,
        "tailstrike_rate": tailstrikes / total,
        "rca": classify_root_cause(valid, scenarios),
    }


def classify_root_cause(
    summaries: list[dict[str, Any]],
    scenarios: dict[str, dict[str, Any]] | None = None,
) -> dict[str, list[str]]:
    """Kural tabanlı, şeffaf kök neden sınıflandırması üretir.

    HEURISTIK: kurallar sabit eşikli sezgisellerdir ve tamamen şeffaftır;
    Faz 2'de koşum telemetrisinden beslenen ML/istatistik sınıflandırıcıyla
    rafine edilecektir (plan.md §11 Faz 2). Kural tablosu:
    ``metrics/README.md``.

    ``scenarios``: opsiyonel ``scenario_id → scenario`` araması
    (scenario.schema.json alan adları); verilmezse arama gerektiren
    kurallar (1, 2, 5) atlanır — bilinmeyen için varsayım YOKTUR. Her uçuş
    özeti ayrı ayrı değerlendirilir; çift etiketleme normaldir. Etiketler
    tekilleştirilip alfabetik sıralanır; hiç etiket yoksa boş listeler döner.
    """
    physical: set[str] = set()
    control: set[str] = set()
    for summary in summaries:
        if not isinstance(summary, dict):
            raise TypeError(f"uçuş özeti sözlük olmalı: {summary!r}")
        raw = (scenarios or {}).get(str(summary.get("scenario_id") or ""))
        scenario = raw if isinstance(raw, dict) else None
        wind: dict[str, Any] = (scenario or {}).get("wind") or {}
        failure: dict[str, Any] = (scenario or {}).get("failure") or {}
        reasons = _as_reasons(summary)

        # Kural 1 — güçlü rüzgârda pistten çıkma → dümen doyumu (fiziksel).
        speed_kt = _as_number(wind.get("speed_kt"))
        if speed_kt is not None and speed_kt >= CROSSWIND_RULE_KT and "runway_exit" in reasons:
            physical.add(RCA_RUDDER_SATURATION_CROSSWIND)

        # Kural 2 — MTOW ve üstü kütlede tailstrike → ağırlık kaynaklı (fiziksel).
        # "mtow" scenario şemasında yoktur; arama kaydında opsiyonel ek alandır.
        # Varsayım (ör. sabit 13000 kg) YOK: alanlardan biri yoksa kural atlanır.
        mass_kg = _as_number((scenario or {}).get("mass_kg"))
        mtow_kg = _as_number((scenario or {}).get("mtow"))
        if (
            mass_kg is not None
            and mtow_kg is not None
            and mass_kg >= mtow_kg
            and summary.get("tailstrike") is True
        ):
            physical.add(RCA_TAILSTRIKE_HIGH_WEIGHT)

        # Kural 3 — sert iniş: shear etkinse enerji yönetimi (fiziksel);
        # shear bilgisi yok/kapalıysa kontrol tarafına yazılır (geç flare).
        if "hard_landing" in reasons:
            if (wind.get("shear") or {}).get("enabled") is True:
                physical.add(RCA_WIND_SHEAR_ENERGY_MGMT)
            else:
                control.add(RCA_LATE_FLARE)

        # Kural 4 — görev hedefi kaçtı → yörünge takip zayıflığı (kontrol).
        if "mission_target_missed" in reasons:
            control.add(RCA_TRAJECTORY_TRACKING_WEAKNESS)

        # Kural 5 — motor arızalı senaryoda başarısızlık → toparlanma (kontrol).
        if (
            summary.get("outcome") == "failure"
            and scenario is not None
            and failure.get("type") == "engine"
        ):
            control.add(RCA_ENGINE_OUT_RECOVERY_INSUFFICIENT)

        # Kural 6 — W4: temassız-bitmiş uçuş (float) → çift etiket: flare
        # hız yasası zayıflığı (kontrol) + fazladan yaklaşma enerjisi
        # (fiziksel). Reason a4 üretimidir (şema v1.2.0 enum'u; LITERAL).
        if "no_touchdown_float" in reasons:
            control.add(RCA_FLARE_SPEED_LAW)
            physical.add(RCA_APPROACH_ENERGY_EXCESS)

        # Kural 7 — W4: GA'ya kaçış (sapma > 200 m / enerji) → yanal kanalın
        # GA-enerji yönetimi zayıflığı (kontrol).
        if "goaround_abort" in reasons:
            control.add(RCA_LATERAL_ENERGY_MGMT)

        # Kural 8 — W4: shear-enerji yönetimsizliği (600+ kt dalış) → shear
        # enerji yönetimi (fiziksel); eski kural 3 etiketinden bağımsızdır
        # (``hard_landing`` şartı yoktur, a4 üretimi ayrı reason'dur).
        if "shear_energy_unmanaged" in reasons:
            physical.add(RCA_SHEAR_ENERGY_MGMT)

        # Kural 9 — W4: kaza → ağır shear çakışması (fiziksel). Kayasız
        # eşleme: reason arşivde a4 üretimine geçene kadar eski zincir
        # kazaları da aynı etiketi alır (varsayım yok — yalnız reason'a
        # bakılır; ayrım Faz 2 rafinasyonunun işidir).
        if "crash" in reasons:
            physical.add(RCA_HEAVY_SHEAR_CRASH)

    return {"physical": sorted(physical), "control": sorted(control)}


def _rate_of(entry: dict[str, Any]) -> float:
    """Geçmiş kaydındaki ``full_success_rate`` değerini doğrulayıp döndürür."""
    rate = _as_number(entry.get("full_success_rate")) if isinstance(entry, dict) else None
    if rate is None:
        raise ValueError(f"geçmiş kaydında sayısal full_success_rate yok: {entry!r}")
    return rate


def detect_plateau(
    history: list[dict[str, Any]],
    window: int = PLATEAU_WINDOW,
    threshold_pct: float = PLATEAU_THRESHOLD_PCT,
) -> dict[str, Any]:
    """Plateau dedektörü (plan.md §2 karar 17).

    ``history``: ``generation`` + ``full_success_rate`` alanlı, eskiden
    yeniye sıralı metrics kayıtları (sıralamayı çağıran sorumludur; boş
    liste ``ValueError`` fırlatır). Son ``window`` nesildeki en yüksek tam
    görev başarısı oranı ile hemen önceki ``window`` neslin (bitişik
    pencerenin) en yükseği arasındaki fark, yüzde puanı cinsinden
    ``threshold_pct``'ten küçük/eşitse plateau ilan edilir.

    Çıktı, metrics.schema.json'daki ``plateau`` alanıyla birebir sözlüktür:

    * Negatif fark (gerileme) şema gereği (``minimum: 0``) ``0.0``'a kırpılır;
      "iyileşme yok" sayıldığı için ``detected`` ham farkla hesaplanır ve
      gerilemede de ``True`` olur.
    * Kıyaslama için en az ``2 * window`` kayıt gerekir; yetersiz geçmişte
      muhafazakâr sonuç verilir: ``detected: False`` (evrim sürer).
    """
    if not history:
        raise ValueError("Geçmiş boş: plateau değerlendirilemez")
    if window < 1:
        raise ValueError(f"window en az 1 olmalı: {window}")
    if threshold_pct < 0.0:
        raise ValueError(f"threshold_pct negatif olamaz: {threshold_pct}")
    rates = [_rate_of(entry) for entry in history]
    if len(rates) < 2 * window:
        return {
            "detected": False,
            "window_generations": window,
            "improvement_pct": 0.0,
        }
    recent_best = max(rates[-window:])
    prior_best = max(rates[-2 * window : -window])
    improvement_pp = (recent_best - prior_best) * 100.0
    return {
        "detected": improvement_pp <= threshold_pct,
        "window_generations": window,
        "improvement_pct": round(max(improvement_pp, 0.0), 6),
    }


@dataclass(frozen=True, slots=True)
class MetricsEngine:
    """Stateless metrik/RCA/plateau motoru — çağıranlar için sarmalayıcı.

    Metotlar modül düzeyindeki saf fonksiyonları sarmalar; ``window`` ve
    ``threshold_pct`` yalnızca plateau varsayılanlarını taşır (plan.md §2
    karar 17: 3 nesil pencere, %0.05 eşik). Durum tutulmaz; her çağrı
    girdisinden bağımsız sonuç üretir.
    """

    window: int = PLATEAU_WINDOW
    threshold_pct: float = PLATEAU_THRESHOLD_PCT

    def evaluate(
        self,
        summaries: list[dict[str, Any]],
        generation: int,
        *,
        history: list[dict[str, Any]] | None = None,
        scenarios: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Nesil metriklerini üretir (bkz. modül fonksiyonu ``evaluate``)."""
        return evaluate(summaries, generation, history=history, scenarios=scenarios)

    def classify_root_cause(
        self,
        summaries: list[dict[str, Any]],
        scenarios: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, list[str]]:
        """Kök neden etiketlerini üretir (bkz. ``classify_root_cause``)."""
        return classify_root_cause(summaries, scenarios)

    def detect_plateau(
        self,
        history: list[dict[str, Any]],
        window: int | None = None,
        threshold_pct: float | None = None,
    ) -> dict[str, Any]:
        """Plateau durumunu hesaplar; ``None`` parametreler örnek varsayılanıdır."""
        return detect_plateau(
            history,
            self.window if window is None else window,
            self.threshold_pct if threshold_pct is None else threshold_pct,
        )


if __name__ == "__main__":  # pragma: no cover — demo koşumu
    import json

    # Uydurma senaryo araması: kural 1, 2, 3, 5 bağlamlarını taşır.
    demo_scenarios: dict[str, dict[str, Any]] = {
        "sc_001_xwind": {
            "wind": {"speed_kt": 32.0, "shear": {"enabled": False}},
            "mass_kg": 12000.0,
            "failure": {"type": "none"},
        },
        "sc_002_mtow": {
            "wind": {"speed_kt": 8.0, "shear": {"enabled": False}},
            "mass_kg": 14000.0,
            "mtow": 13000.0,  # şemada yok; arama kaydında opsiyonel ek alan
            "failure": {"type": "none"},
        },
        "sc_003_shear": {
            "wind": {"speed_kt": 12.0, "shear": {"enabled": True}},
            "mass_kg": 11000.0,
            "failure": {"type": "none"},
        },
        "sc_004_engine": {
            "wind": {"speed_kt": 5.0, "shear": {"enabled": False}},
            "mass_kg": 10500.0,
            "failure": {"type": "engine", "onset_phase": "climb", "severity": 1.0},
        },
    }

    # Uydurma flight_summary havuzu: her kuralın tetiklendiği 5 uçuş.
    demo_summaries: list[dict[str, Any]] = [
        {
            "scenario_id": "sc_001_xwind",
            "tier": "tier1",
            "outcome": "failure",
            "max_g": 3.4,
            "failure_reasons": ["crash", "runway_exit"],
        },
        {
            "scenario_id": "sc_002_mtow",
            "tier": "tier1",
            "outcome": "failure",
            "max_g": 2.8,
            "failure_reasons": ["hard_landing"],
            "tailstrike": True,
        },
        {
            "scenario_id": "sc_003_shear",
            "tier": "tier2",
            "outcome": "failure",
            "max_g": 2.2,
            "failure_reasons": ["hard_landing"],
        },
        {
            "scenario_id": "sc_004_engine",
            "tier": "tier1",
            "outcome": "failure",
            "max_g": 1.9,
            "failure_reasons": ["mission_target_missed"],
        },
        {
            "scenario_id": "sc_005_clean",
            "tier": "tier1",
            "outcome": "full_success",
            "max_g": 2.1,
            "tailstrike": False,
        },
    ]

    print("== evaluate (5 uydurma uçuş özeti, nesil 0, senaryo aramasıyla) ==")
    print(json.dumps(evaluate(demo_summaries, 0, scenarios=demo_scenarios), indent=2))

    # 6 nesillik uydurma geçmiş: son pencere neredeyse düz → plateau beklenir.
    demo_history: list[dict[str, Any]] = [
        {"generation": 0, "full_success_rate": 0.40},
        {"generation": 1, "full_success_rate": 0.55},
        {"generation": 2, "full_success_rate": 0.90},
        {"generation": 3, "full_success_rate": 0.895},
        {"generation": 4, "full_success_rate": 0.9004},
        {"generation": 5, "full_success_rate": 0.9002},
    ]
    print("== detect_plateau (6 nesillik geçmiş, pencere 3, eşik %0.05) ==")
    print(json.dumps(detect_plateau(demo_history), indent=2))

    # Gerileme kırpma örneği: negatif iyileşme 0.0'a kırpılır, detected True kalır.
    demo_regress: list[dict[str, Any]] = [
        {"generation": index, "full_success_rate": rate}
        for index, rate in enumerate((0.90, 0.88, 0.86, 0.80, 0.75, 0.70))
    ]
    print("== detect_plateau (gerileme örneği) ==")
    print(json.dumps(detect_plateau(demo_regress), indent=2))
