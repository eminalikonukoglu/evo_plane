"""Tier-1 JSBSim koşumcusu — A4 (JSBSim Koşumcu).

İki kademeli huninin hızlı eleme katmanı (plan.md §4): senaryo havuzunu
``multiprocessing`` ile 5 süreçte koşar (plan.md §2 karar 24), porsiyon
batching'ini ``chunked`` ile yapar ve sonuçları ``summarize`` ile
``flight_summary`` sözleşmesine eşler. Görev profili ve başarı tanımı
plan.md §6'dan gelir: tam görev (kalkış → tırmanış → seyir → yaklaşma →
iniş); kaza, G > 3.0, pistten çıkma, hedef kaçırma = başarısızlık;
go-around = ``partial_success`` (plan.md §2 karar 9).

Bu iskelette gerçek JSBSim koşumu henüz yoktur (Faz 1'de etkinleşir,
plan.md §11): ``Tier1Runner.run`` ve ``worker_entry`` stub davranır.
Buna karşılık batching, paralelleştirme iskeleti ve sonuç eşleme
yardımcıları (``chunked``, ``plan_batches``, ``summarize``) gerçektir ve
test edilebilir. ``jsbsim`` içe aktarımı yalnızca ``_lazy.require_jsbsim``
üzerinden yapılır (tembel import); bu modül jsbsim'i asla doğrudan yüklemez.

Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``
klasöründedir; koşum çıktıları ``artifacts/`` altında yayınlanır.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from runner_jsbsim._lazy import require_jsbsim

__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_TIMEOUT_S",
    "DEFAULT_WORKERS",
    "FAILURE_REASONS",
    "OUTCOMES",
    "Tier1Runner",
    "chunked",
    "plan_batches",
    "summarize",
    "worker_entry",
]

T = TypeVar("T")

OUTCOMES: tuple[str, ...] = ("full_success", "partial_success", "failure")
# flight_summary.schema.json "outcome" enum'u; go-around = partial_success
# (plan.md §2 karar 9: yarı başarı politikası).

FAILURE_REASONS: tuple[str, ...] = (
    "crash",
    "hard_landing",
    "runway_exit",
    "mission_target_missed",
)
# flight_summary.schema.json "failure_reasons" enum'u; başarısızlık tanımı
# plan.md §2 karar 8: kaza, sert iniş (G > 3.0), pistten çıkma, hedef kaçırma.

DEFAULT_WORKERS: int = 5
# plan.md §2 karar 24: 5 çekirdek → 5 süreç (Windows Python + multiprocessing).

DEFAULT_BATCH_SIZE: int = 512
# İşçi başına porsiyon büyüklüğü; pickle/serileştirme maliyeti ile adil yük
# dağılımı dengesi (plan.md §14.1 A4: Tier-1 toplu koşum).

DEFAULT_TIMEOUT_S: float = 120.0
# Porsiyon başına watchdog süresi (saniye); aşan porsiyon düşürülür (Faz 1).


def chunked(seq: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    """Sırayı ``size`` uzunlukta ardışık dilimlere böler.

    Son dilim ``size``'dan kısa olabilir; ``size <= 0`` ise ``ValueError``
    fırlatır. Tier-1 koşumunda hem işçi dilimleme hem porsiyonlama bu
    fonksiyon üzerinden yapılır (plan.md §14.1 A4: batching).
    """
    if size <= 0:
        raise ValueError(f"size pozitif olmalı: {size}")
    for start in range(0, len(seq), size):
        yield seq[start : start + size]


def plan_batches(scenarios: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Senaryo havuzunu işçi başına dengeli dilimlere böler.

    ``chunked`` ile havuz, ``DEFAULT_WORKERS`` işçiye (plan.md §2 karar 24:
    5 çekirdek → 5 süreç) eşit yaklaşan dilimler hâlinde paylaştırılır;
    bölünemeyen artış son dilimi kısaltır. Boş havuz boş liste döndürür.
    Faz 1'de ``Tier1Runner.run`` bu dilimleri ``Pool``'a dağıtır.
    """
    if not scenarios:
        return []
    size = -(-len(scenarios) // DEFAULT_WORKERS)  # yukarı yuvarlanmış bölüm
    return [list(batch) for batch in chunked(scenarios, size)]


def summarize(
    scenario: dict[str, Any],
    outcome: str,
    max_g: float,
    *,
    failure_reasons: list[str] | None = None,
    sink_rate_ms: float = 0.0,
    tailstrike: bool = False,
    runway_deviation_m: float = 0.0,
    recovery_time_s: float = 0.0,
) -> dict[str, Any]:
    """Bir senaryonun ``flight_summary`` kaydını üretir (A4 → A7 sözleşmesi).

    ``contracts/schemas/flight_summary.schema.json`` alan adlarıyla birebir
    sözlük döndürür; ``tier`` her zaman ``"tier1"``dir (bu modül Tier-1
    koşumcusudur, plan.md §14.1 A4). ``outcome`` şema enum'unda değilse
    ``ValueError`` fırlatır; ``failure_reasons`` üyeleri de enum'a karşı
    doğrulanır. Başarı etiketleri plan.md §2 karar 8/9'dan gelir: go-around
    her zaman ``partial_success`` sayılır, tam başarı ayrı sayaçta izlenir.
    """
    if outcome not in OUTCOMES:
        allowed = ", ".join(OUTCOMES)
        raise ValueError(f"bilinmeyen outcome: {outcome!r} (izinli: {allowed})")
    reasons = list(failure_reasons) if failure_reasons is not None else []
    unknown = [reason for reason in reasons if reason not in FAILURE_REASONS]
    if unknown:
        raise ValueError(f"bilinmeyen failure_reasons üyeleri: {unknown!r}")
    if max_g < 0.0:
        raise ValueError(f"max_g negatif olamaz: {max_g}")
    return {
        "scenario_id": scenario["scenario_id"],
        "tier": "tier1",
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": reasons,
        "sink_rate_ms": sink_rate_ms,
        "tailstrike": tailstrike,
        "runway_deviation_m": runway_deviation_m,
        "recovery_time_s": recovery_time_s,
    }


@dataclass(slots=True)
class Tier1Runner:
    """Tier-1 hızlı eleme koşumcusu (plan.md §14.1 A4; huni: plan.md §4).

    Varsayılanlar plan kararlarına bağlıdır: 5 işçi süreç (plan.md §2 karar
    24), 512 senaryoluk porsiyonlar ve porsiyon başına 120 s watchdog.
    ``run`` Faz 1'de etkinleşir; ``chunked``/``plan_batches``/``summarize``
    yardımcıları bugünden gerçek ve test edilebilirdir.
    """

    workers: int = DEFAULT_WORKERS
    batch_size: int = DEFAULT_BATCH_SIZE
    timeout_s: float = DEFAULT_TIMEOUT_S

    def __post_init__(self) -> None:
        """Alan aralıklarını doğrular."""
        if self.workers < 1:
            raise ValueError(f"workers en az 1 olmalı: {self.workers}")
        if self.batch_size < 1:
            raise ValueError(f"batch_size en az 1 olmalı: {self.batch_size}")
        if self.timeout_s <= 0.0:
            raise ValueError(f"timeout_s pozitif olmalı: {self.timeout_s}")

    def run(
        self,
        scenarios: Sequence[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Tier-1 toplu koşumu yürütür — STUB, Faz 1'de etkinleşir.

        Faz 1 ana hatları (plan.md §11 Faz 1; §14.1 A4 üretim listesi):

        1. Havuz, işçi sayısına göre dengeli dilimlere bölünür; her dilim
           ``multiprocessing.Pool(processes=self.workers)`` ile bir işçi
           sürece gider (giriş noktası top-level ``worker_entry`` olmalıdır;
           pickle edilebilirlik için modül seviyesindedir).
        2. Her işçi kendi dilimini ``chunked(dilim, self.batch_size)`` ile
           porsiyonlar; her porsiyon ayrı bir havuz görevi olur.
        3. Watchdog/timeout: her görev ``apply_async`` ardından
           ``result.get(timeout=self.timeout_s)`` ile beklenir; süresi aşan
           porsiyon düşürülür ve ilgili uçuş kaydı ``failure`` olarak
           kapatılır — gece koşusu asla kilitlenmez (plan.md §2 karar 25).
        4. Sonuç eşleme: dönen kayıtlar ``scenario_id`` anahtarıyla havuzla
           eşlenir; eksik/aşan sonuçlar açıkça işaretlenir.
        5. Yazım: uçuş düzeyi ``flight_result`` kayıtları ve telemetri
           parquet dosyaları A8'e değil ``artifacts/gen_NNN/flight_results/
           tier1/`` altına yazılır (plan.md §14.2: koşum çıktıları yalnızca
           ``artifacts/`` altından yayınlanır); ``flight_summary`` listesi
           çağırana döner (tüketici: A7).

        Bugün: gövde boştur; çağrı ``NotImplementedError`` fırlatır.
        """
        raise NotImplementedError(
            "Faz 1'de etkinleşir: JSBSim headless toplu koşum (plan.md §11 Faz 1)"
        )


def worker_entry(
    batch: list[dict[str, Any]],
    aircraft_xml_path: str,
    autopilot_def: dict[str, Any],
) -> list[dict[str, Any]]:
    """Tek işçi sürecinin giriş noktası — ``Pool`` görev hedefi (Faz 1).

    Faz 1'de her senaryo için JSBSim headless koşusu koşulur ve sonuç
    ``summarize`` ile ``flight_summary`` sözlüğüne çevrilir; placeholder'a
    elektronik sonuç ÜRETİLMEZ (yanlış ``failure`` etiketi eleme hunisini
    zehirler). Bu iskelette fonksiyon yalnızca tembel import zincirini
    doğrular: jsbsim kurulu değilse Türkçe ``RuntimeError``, kuruluysa
    koşum mantığı henüz yazılmadığı için ``NotImplementedError`` fırlatır.
    Böylece lazy-import zinciri jsbsim olmadan da test edilebilir.
    """
    try:
        require_jsbsim()
    except ImportError as exc:
        msg = (
            "Tier-1 işçi süreci jsbsim'i yükleyemedi; bağımlılıkları kurun: "
            "pip install -e '.[sim]'"
        )
        raise RuntimeError(msg) from exc
    raise NotImplementedError("Faz 1 koşum mantığı hazır değil (plan.md §11 Faz 1)")
