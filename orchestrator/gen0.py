"""A1 — Gen 0 taban çizgisi plan üretici (plan.md §11 Faz 1, §2, §5).

Faz 1'in ilk adımı, Gen 0 koşusunun **planını** diske yazmaktır: insanlı
F-16 referans gövdesi (karar 29) + PX4 varsayılan kazançları (§5) ile tam
görev profili taraması (§6) küçük ölçekli bir A3 grid havuzu üzerinde
koşulur; Tier-1/Tier-2 hız kalibrasyonu bu planın bütçe sayılarıyla yapılır.

Plan kendisi hesap koşmaz (plan.md §3); yalnızca A3/A4/A6'nın üreteceği
sözleşmeleri (plan.md §14.3) referanslar. Üretilen JSON
``artifacts/gen0/plan.json`` altına yazılır (CLI: ``plan-gen0``).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

#: plan.md §2 karar 29: Gen 0 = insanlı F-16 referans taban çizgisi;
#: insansız F-16U varyantı ancak Gen 1'de başlar.
AIRCRAFT_ID_DEFAULT = "f16_base"

#: plan.md §5 Gen 0: hazır jet + PX4 varsayılan kazançlar (yarış havuzu yok).
AUTOPILOT_DEFAULT = "px4_default"

#: plan.md §6: tam görev profili — kalkış → tırmanış → seyir → yaklaşma → iniş.
MISSION_PROFILE_DEFAULT = "full_mission_v1"

#: Faz 1 Gen 0 taban çizgisi için A3 grid havuzu (karar 7: grid + MC hibrit;
#: tam ölçek ~1M ancak Faz 6'da devreye girer, plan.md §11).
SCENARIO_POOL_DEFAULT = 1500

#: plan.md §2 karar 18 / §4: Tier-1 ~1M koşu ölçeği; Gen 0'da bütçe üst
#: sınırı olarak plana yazılır (kalibrasyon küçük havuzla yapılır).
TIER1_BUDGET_DEFAULT = 1_000_000

#: plan.md §2 karar 19: Tier-2 30–50k koşu bandının alt ucu.
TIER2_BUDGET_DEFAULT = 30_000

#: plan.md §2 karar 24: 5 çekirdek → 5 multiprocessing süreci.
WORKERS_DEFAULT = 5

#: plan.md §4 huni oranı: Tier-2, Tier-1 bütçesinin en fazla %5'i.
TIER2_MAX_RATIO = 0.05

#: Bu planın ürettiği JSON sürümü (sözleşme-dostu sürüm alanı; artış =
#: alan anlamı değişti, plan.md §14.3 sürüm disiplinine paralel).
PLAN_VERSION = "1.0.0"

#: plan.md §14.3: Gen 0 akışında üretilip tüketilecek donmuş sözleşmeler.
#: Plan bunları yalnızca referanslar; sözleşmeler A10'a aittir (§14.4).
CONTRACT_SCHEMAS: tuple[str, ...] = (
    "aircraft_def.schema.json",
    "scenario.schema.json",
    "autopilot_def.schema.json",
    "flight_result.schema.json",
    "flight_summary.schema.json",
    "metrics.schema.json",
    "snapshot_manifest.schema.json",
)

#: ``build_plan``'a verilebilecek tam sayı alanları.
_INT_FIELDS: frozenset[str] = frozenset(
    {"scenario_pool_size", "tier1_budget", "tier2_budget", "workers"}
)

#: ``build_plan``'a verilebilecek metin alanları (plan_version hariç:
#: sürüm koddaki sabitten gelir, yapılandırmayla değiştirilemez).
_STR_FIELDS: frozenset[str] = frozenset(
    {"aircraft_id", "autopilot", "mission_profile", "notes"}
)

#: OrchestratorConfig (config.json) anahtarlarından plan alanlarına eşleme;
#: böylece tüm ``config.json`` sözlüğü doğrudan ``build_plan``'a geçilebilir.
_FIELD_ALIASES: dict[str, str] = {
    "tier1_scenarios": "tier1_budget",
    "tier2_validations": "tier2_budget",
    "max_processes": "workers",
}


@dataclass(slots=True)
class Gen0Plan:
    """Gen 0 taban çizgisi koşusunun plan kaydı (plan.md §11 Faz 1).

    Attributes:
        aircraft_id: Gövde tanımı (karar 29: insanlı F-16 referansı;
            ``aircraft_def.schema.json`` üreticisi A2'dir).
        autopilot: Otopilot adayı (§5 Gen 0: PX4 varsayılan kazançlar;
            ``autopilot_def.schema.json`` üreticisi A5'tir).
        scenario_pool_size: Gen 0 A3 grid senaryo havuzu büyüklüğü
            (``scenario.schema.json`` üreticisi A3'tür).
        tier1_budget: Tier-1 hızlı eleme koşu bütçesi (§4 ~1M ölçeği).
        tier2_budget: Tier-2 gerçek PX4 SITL doğrulama bütçesi (karar 19).
        workers: Tier-1 multiprocessing süreç sayısı (karar 24).
        mission_profile: Görev profili etiketi (§6 tam görev profili).
        plan_version: Plan JSON sürümü (:data:`PLAN_VERSION`).
        contracts: Bu planın üretim/tüketim zincirinde referansladığı
            donmuş sözleşme şemaları (§14.3, salt okuma).
        notes: Serbest metin notu (insan okur; motor yalnızca alanları
            kullanır).
    """

    aircraft_id: str = AIRCRAFT_ID_DEFAULT
    autopilot: str = AUTOPILOT_DEFAULT
    scenario_pool_size: int = SCENARIO_POOL_DEFAULT
    tier1_budget: int = TIER1_BUDGET_DEFAULT
    tier2_budget: int = TIER2_BUDGET_DEFAULT
    workers: int = WORKERS_DEFAULT
    mission_profile: str = MISSION_PROFILE_DEFAULT
    plan_version: str = PLAN_VERSION
    contracts: tuple[str, ...] = CONTRACT_SCHEMAS
    notes: str = (
        "Gen 0: insanlı F-16 referans taban çizgisi (karar 29); PX4 "
        "varsayılan kazançlarıyla tam görev profili taraması (plan.md §5)."
    )


def build_plan(config: dict | None = None) -> Gen0Plan:
    """Gen 0 planını üretir; ``config`` ile alanlar geçersiz kılınabilir.

    ``config`` sözlüğündeki bilinen anahtarlar plan alanlarına eşlenir:
    alan adları birebir kabul edilir; ayrıca ``OrchestratorConfig`` ile
    ortak anahtarlar takma ad olarak desteklenir (``tier1_scenarios`` →
    ``tier1_budget``, ``tier2_validations`` → ``tier2_budget``,
    ``max_processes`` → ``workers``). Değerler tipline göre ``int`` /
    ``str``'e çevrilir (``OrchestratorConfig.load`` deseni). Bilinmeyen
    anahtarlar yoksayılır; böylece bütün bir ``config.json`` sözlüğü
    güvenle geçirilebilir. ``plan_version`` ve ``contracts`` kasıtlı
    olarak geçersiz kılınamaz: sürüm koddan, sözleşme listesi
    plan.md §14.3'ten gelir.

    Args:
        config: Geçersiz kılma sözlüğü; ``None`` veya boşsa tüm alanlar
            varsayılanlarla üretilir.

    Returns:
        Doldurulmuş bir ``Gen0Plan`` örneği.
    """
    overrides: dict[str, object] = {}
    if config:
        for key, raw in config.items():
            name = _FIELD_ALIASES.get(str(key), str(key))
            if name == "contracts" and isinstance(raw, (list, tuple)):
                overrides[name] = tuple(str(item) for item in raw)
            elif name in _INT_FIELDS:
                overrides[name] = int(raw)
            elif name in _STR_FIELDS:
                overrides[name] = str(raw)
    return Gen0Plan(**overrides)  # type: ignore[arg-type]


def validate_plan(plan: Gen0Plan) -> list[str]:
    """Planın tutarlılığını denetler; ihlalleri Türkçe metinle döndürür.

    Kontroller plan.md kararlarıyla uyumludur: Tier-2 bütçesi huni oranı
    gereği Tier-1 bütçesinin en fazla %5'i olabilir (plan.md §4: pahalı
    gerçek PX4 SITL koşuları yalnızca sınırda kalanlara ayrılır), senaryo
    havuzu Tier-1 bütçesini aşamaz ve kimlik alanları boş olamaz.

    Args:
        plan: Denetlenecek plan örneği.

    Returns:
        İhlal mesajlarının listesi; boş liste planın geçerli olduğunu
        gösterir.
    """
    issues: list[str] = []
    if plan.scenario_pool_size < 1:
        issues.append(
            f"scenario_pool_size en az 1 olmalı (mevcut: {plan.scenario_pool_size})"
        )
    if plan.tier1_budget < 1:
        issues.append(f"tier1_budget en az 1 olmalı (mevcut: {plan.tier1_budget})")
    if plan.tier2_budget < 1:
        issues.append(f"tier2_budget en az 1 olmalı (mevcut: {plan.tier2_budget})")
    if plan.workers < 1:
        issues.append(f"workers en az 1 olmalı (mevcut: {plan.workers})")
    tier2_ceiling = int(plan.tier1_budget * TIER2_MAX_RATIO)
    if plan.tier2_budget > tier2_ceiling:
        issues.append(
            f"tier2_budget ({plan.tier2_budget}), tier1_budget'ın "
            f"%{TIER2_MAX_RATIO * 100:.0f}'ini ({tier2_ceiling}) aşamaz "
            "(plan.md §4 iki kademeli huni oranı)"
        )
    if plan.scenario_pool_size > plan.tier1_budget:
        issues.append(
            f"scenario_pool_size ({plan.scenario_pool_size}), tier1_budget "
            f"({plan.tier1_budget}) değerini aşamaz"
        )
    if not plan.aircraft_id:
        issues.append("aircraft_id boş olamaz (karar 29: f16_base)")
    if not plan.autopilot:
        issues.append("autopilot boş olamaz (§5: px4_default)")
    if not plan.mission_profile:
        issues.append("mission_profile boş olamaz (§6: full_mission_v1)")
    return issues


def to_json(plan: Gen0Plan) -> str:
    """Planı sözleşme-dostu JSON metnine çevirir.

    UTF-8 uyumlu (``ensure_ascii=False``), girintili (indent 2) ve sondaki
    satır sonu dahil; ``OrchestratorConfig.save`` ve ``GenState.save``
    ile aynı JSON üslubunu izler.

    Args:
        plan: Serileştirilecek plan örneği.

    Returns:
        Dosyaya yazılmaya veya stdout'a basılmaya hazır JSON metni.
    """
    return json.dumps(asdict(plan), ensure_ascii=False, indent=2) + "\n"
