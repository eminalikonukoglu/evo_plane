"""Tier-1 JSBSim koşumcusu — A4 (JSBSim Koşumcu).

İki kademeli huninin hızlı eleme katmanı (plan.md §4): senaryo havuzunu
``multiprocessing`` ile 5 süreçte koşar (plan.md §2 karar 24), porsiyon
batching'ini ``chunked`` ile yapar ve sonuçları ``summarize`` ile
``flight_summary`` sözleşmesine eşler. Görev profili ve başarı tanımı
plan.md §6'dan gelir: tam görev (kalkış → tırmanış → seyir → yaklaşma →
iniş); kaza, G > 3.0, pistten çıkma, hedef kaçırma = başarısızlık;
go-around = ``partial_success`` (plan.md §2 karar 9).

Gerçek koşum ``flight.run_flight`` içindedir: tek senaryo = f16 + reset00
üzerinde gerçek JSBSim fiziği (120 Hz) + PX4 ikizi çağrısı (100 Hz karar;
Faz-4 stub'ında Gen-0 taban otopilotuna kilitlenir). ``Tier1Runner.run``
havuzu ``plan_batches`` ile işçilere böler; her işçi ``worker_entry``
giriş noktasıyla kendi dilimini ``batch_size`` porsiyonlara bölüp koşar;
porsiyon başına ``timeout_s`` watchdog uygulanır — süresi aşan porsiyon
``failure`` olarak kapatılır, gece koşusu asla kilitlenmez (plan.md §2
karar 25). ``jsbsim`` içe aktarımı yalnızca ``_lazy.require_jsbsim``
üzerinden yapılır (tembel import). Parça-içi kooperatif iptal için
``worker_entry``/``Tier1Runner.run`` ``cancel_dir`` alır: her senaryodan önce
``<cancel_dir>/<safe_name(scenario_id)>.cancel`` işareti varsa senaryo uçuş
koşulmadan atlanır (özet/telemetri üretilmez).

Tanım-bazlı model (B1): ``worker_entry``/``Tier1Runner.run`` opsiyonel
``aircraft_def`` alır (``worker_entry``'de 8. konumsal argüman, havuz
``apply_async`` argüman listesinin 8. elemanı; ``Tier1Runner.run``'da
keyword-only, varsayılan ``None``). ``None`` → stok paket-içi ``f16``
(v1 davranışı birebir). Sözlük → ``run_flight`` tanım-bazlı JSBSim
varyantını üretir/önbellekten yükler (``flight.prepare_aircraft_variant``).

Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``
klasöründedir; koşum çıktıları ``artifacts/`` altında yayınlanır.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import re
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from runner_jsbsim._lazy import require_jsbsim
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF, NEW_FAILURE_REASONS, run_flight

__all__ = [
    "DEFAULT_BATCH_SIZE",
    "DEFAULT_TIMEOUT_S",
    "DEFAULT_WORKERS",
    "FAILURE_REASONS",
    "OUTCOMES",
    "Tier1Runner",
    "chunked",
    "main",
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
) + NEW_FAILURE_REASONS
# flight_summary.schema.json 1.2.0 "failure_reasons" enum'u; başarısızlık
# tanımı plan.md §2 karar 8: kaza, sert iniş (G > 3.0), pistten çıkma, hedef
# kaçırma. W4 kalıntı üçlüsü (``no_touchdown_float`` / ``goaround_abort`` /
# ``shear_energy_unmanaged``) ``flight.NEW_FAILURE_REASONS`` CANONICAL
# sabitinden import edilir — burada kopya tanım YASAKTIR (W4 plan §3).

DEFAULT_WORKERS: int = 5
# plan.md §2 karar 24: 5 çekirdek → 5 süreç (Windows Python + multiprocessing).

DEFAULT_BATCH_SIZE: int = 512
# İşçi başına porsiyon büyüklüğü; pickle/serileştirme maliyeti ile adil yük
# dağılımı dengesi (plan.md §14.1 A4: Tier-1 toplu koşum).

DEFAULT_TIMEOUT_S: float = 120.0
# Porsiyon başına watchdog süresi (saniye); aşan porsiyon düşürülür (Faz 1).

#: İptal işareti dosya adı için güvensiz karakterler (``engine.worker.safe_name`` ile aynı).
_CANCEL_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def _cancel_name(text: str) -> str:
    """Senaryo kimliğini iptal işareti dosya adına çevirir.

    Kural ``engine.worker.safe_name`` ile birebirdir (regex
    ``[^A-Za-z0-9_.-]+`` → ``_``, baş/sondaki ``._`` kırpılır, boşsa ``x``,
    en çok 120 karakter). ``runner_jsbsim`` motor modülüne bağımlı olmasın
    diye bilinçli küçük yerel kopyadır; iki taraf aynı senaryo için aynı adı
    üretmelidir (ör. Windows'ta ``:`` içeren kimlik ``_`` olur).
    """
    cleaned = _CANCEL_UNSAFE_NAME.sub("_", str(text)).strip("._") or "x"
    return cleaned[:120]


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
    touchdown: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Bir senaryonun ``flight_summary`` kaydını üretir (A4 → A7 sözleşmesi).

    ``contracts/schemas/flight_summary.schema.json`` (v1.2.0) alan adlarıyla
    birebir sözlük döndürür; ``tier`` her zaman ``"tier1"``dir (bu modül
    Tier-1 koşumcusudur, plan.md §14.1 A4). ``outcome`` şema enum'unda değilse
    ``ValueError`` fırlatır; ``failure_reasons`` üyeleri de enum'a karşı
    doğrulanır (W4 kalıntı üçlüsü dâhil). Başarı etiketleri plan.md §2 karar
    8/9'dan gelir: go-around her zaman ``partial_success`` sayılır, tam başarı
    ayrı sayaçta izlenir. ``touchdown`` (şema 1.2.0 opsiyonel blok) verilirse
    sözlüğe aynen eklenir; None kalırsa alan YAZILMAZ (temas ölçümü yok =
    varsayım yok).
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
    summary: dict[str, Any] = {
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
    if touchdown is not None:
        summary["touchdown"] = dict(touchdown)
    return summary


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
        *,
        telemetry_dir: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Path | None = None,
        aircraft_def: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Tier-1 toplu koşumu yürütür (plan.md §11 Faz 1; §14.1 A4).

        Ana hatlar:

        1. Havuz ``plan_batches`` ile işçi sayısına göre dengeli dilimlere
           bölünür; tek işçi / tek porsiyon durumu dışında her dilim
           ``multiprocessing.Pool`` ile işçi sürece gider (giriş noktası
           top-level ``worker_entry``'dir; pickle edilebilirlik için modül
           seviyesindedir).
        2. Her işçi kendi dilimini ``chunked(dilim, self.batch_size)`` ile
           porsiyonlar; her porsiyon ayrı bir havuz görevi olur.
        3. Watchdog/timeout: her görev ``apply_async`` ardından
           ``result.get(timeout=self.timeout_s)`` ile beklenir; süresi aşan
           porsiyon düşürülür ve uçuş kayıtları ``failure`` olarak
           kapatılır — gece koşusu asla kilitlenmez (plan.md §2 karar 25).
        4. Sonuç eşleme: dönen kayıtlar ``scenario_id`` anahtarıyla havuzla
           eşlenir ve havuz sırasına göre döndürülür; özeti olmayan senaryo
           (ör. ``cancel_dir`` işaretiyle atlanan) dönen listeye girmez.
        5. Yazım: ``telemetry_dir`` verilirse uçuş düzeyi ``flight_result``
           kayıtları o dizin altına yazılır; ``flight_summary`` listesi
           çağırana döner (tüketici: A7).
        6. Parça-içi iptal: ``cancel_dir`` verilirse ``worker_entry``'e
           iletilir; ``<cancel_dir>/<safe_name(scenario_id)>.cancel`` dosyası
           bulunan senaryolar uçuş koşulmadan atlanır (özet dönmez).

        Args:
            scenarios: scenario sözleşmesi kayıtları.
            aircraft_xml_path: Gövde XML yolu (sözleşme alanı; Tier-1 uçuşu
                artık modeli ``aircraft_def``'ten üretir — bu parametre
                Tier-2/geriye uyum için bilgi amaçlı taşınır, uçuşu değiştirmez).
            autopilot_def: autopilot_def sözleşme sözlüğü (ikiz kurulumu).
            telemetry_dir: 100 Hz telemetri CSV + flight_result yazım
                dizini; None ise telemetri üretilmez.
            use_twin_commands: True → PX4 ikiz komutları tüketilir
                (``twin_mode="real"``); False → Gen-0 taban sürer
                (``fallback``, varsayılan). ``worker_entry``'e iletilir.
            cruise_speedup: SEYIR fazı sim-süre sıkıştırma çarpanı
                (1.0 = kapalı, varsayılan). ``worker_entry``'e iletilir.
            cancel_dir: Parça-içi kooperatif iptal işaret dizini (keyword-only,
                varsayılan ``None``); ``worker_entry``'e (sıralı yolda anahtar
                sözcükle, havuz yolunda 7. konumsal argüman olarak) iletilir.
                İşareti bulunan senaryolar atlanır ve dönen listede yer almaz.
            aircraft_def: Parametrik gövde tanımı (``aircraft_def`` sözleşme
                sözlüğü; keyword-only, varsayılan ``None``). ``None`` → stok
                paket-içi ``f16`` (v1 davranışı birebir). Verilirse
                ``run_flight`` tanım-bazlı JSBSim varyantını üretip yükler
                (``worker_entry``'e sıralı yolda anahtar sözcükle, havuz
                yolunda 8. konumsal argüman olarak iletilir).

        Returns:
            ``flight_summary`` sözlükleri; havuz sırasıyla (atlanan senaryolar
            için kayıt yoktur).
        """
        if not scenarios:
            return []
        batches = plan_batches(list(scenarios))
        tasks = [
            (index, list(chunk))
            for index, batch in enumerate(batches)
            for chunk in chunked(batch, self.batch_size)
        ]
        summaries: dict[str, dict[str, Any]] = {}
        if self.workers == 1 or len(tasks) <= 1:
            # Tek işçi: süreç dotma maliyeti gereksiz; sıralı koşum.
            for _, chunk in tasks:
                for summary in worker_entry(
                    chunk,
                    aircraft_xml_path,
                    autopilot_def,
                    telemetry_dir=telemetry_dir,
                    use_twin_commands=use_twin_commands,
                    cruise_speedup=cruise_speedup,
                    cancel_dir=cancel_dir,
                    aircraft_def=aircraft_def,
                ):
                    summaries[summary["scenario_id"]] = summary
        else:
            pool = multiprocessing.Pool(processes=min(self.workers, len(tasks)))
            try:
                asyncs = [
                    (
                        chunk,
                        pool.apply_async(
                            worker_entry,
                            (
                                chunk,
                                aircraft_xml_path,
                                autopilot_def,
                                telemetry_dir,
                                use_twin_commands,
                                cruise_speedup,
                                cancel_dir,
                                aircraft_def,
                            ),
                        ),
                    )
                    for _, chunk in tasks
                ]
                for chunk, async_result in asyncs:
                    try:
                        for summary in async_result.get(timeout=self.timeout_s):
                            summaries[summary["scenario_id"]] = summary
                    except multiprocessing.TimeoutError:
                        for scenario in chunk:  # watchdog: porsiyonu düşür
                            summaries[scenario["scenario_id"]] = _dropped_summary(
                                scenario
                            )
                    except Exception:  # noqa: BLE001 — porsiyon hatası izole edilir
                        for scenario in chunk:  # gece koşusu kilitlenmez (karar 25)
                            summaries[scenario["scenario_id"]] = _dropped_summary(
                                scenario
                            )
            finally:
                pool.terminate()
                pool.join()
        return [
            summaries[s["scenario_id"]] for s in scenarios if s["scenario_id"] in summaries
        ]


def _dropped_summary(scenario: dict[str, Any]) -> dict[str, Any]:
    """Watchdog/istisna düşürmesi için kapanış ``flight_summary``'i üretir.

    plan.md §2 karar 25: süresi aşan porsiyon düşürülür ama havuz asla
    kilitlenmez; uçuş kaydı açıkça ``failure`` olarak kapanır. Serbest
    metrik alanları 0/False kalır; sebep listesi boştur (süresi aşan
    porsiyondan ölçüm gelmemiştir — uydurma sebep yazılmaz).
    """
    return summarize(scenario, "failure", 0.0)


def worker_entry(
    batch: list[dict[str, Any]],
    aircraft_xml_path: str,
    autopilot_def: dict[str, Any],
    telemetry_dir: Path | None = None,
    use_twin_commands: bool = False,
    cruise_speedup: float = 1.0,
    cancel_dir: Path | None = None,
    aircraft_def: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Tek işçi sürecinin giriş noktası — ``Pool`` görev hedefi.

    Her senaryo için gerçek JSBSim headless koşusu koşulur
    (``flight.run_flight``: 120 Hz fizik + PX4 ikizi komut kararı + Gen-0
    taban yedeği) ve sonuç ``summarize`` ile ``flight_summary`` sözlüğüne
    çevrilir. Placeholder'a elektronik sonuç ÜRETİLMEZ. ``telemetry_dir``
    verilirse her senaryonun 100 Hz telemetri CSV'si ve ``flight_result``
    kaydı o dizin altına yazılır. ``use_twin_commands=True`` ikiz komutlarını
    tüketir (``twin_mode="real"``); False Gen-0 tabanı sürdürür
    (``fallback``, v1 davranışı). ``cruise_speedup`` SEYIR fazı sim-süre
    sıkıştırmasıdır (1.0 = kapalı). ``aircraft_xml_path`` Tier-1'de bilgi
    amaçlıdır (sözleşme alanı; model kaynağı artık ``aircraft_def``'tir;
    bkz. ``Tier1Runner.run``).

    ``cancel_dir`` (7. konumsal argüman, varsayılan ``None``): verilmişse her
    senaryodan ÖNCE ``<cancel_dir>/<safe_name(scenario_id)>.cancel`` dosyası
    aranır (ad kuralı ``_cancel_name`` = ``engine.worker.safe_name``); dosya
    varsa senaryo uçuş koşulmadan ATLANIR — özet üretilmez, telemetri
    yazılmaz. Bu, motor işçisinin parça-içi kooperatif iptalidir.

    ``aircraft_def`` (8. konumsal argüman, varsayılan ``None``): parametrik
    gövde tanımı; ``run_flight``'a anahtar sözcükle geçirilir. ``None`` →
    stok paket-içi ``f16`` (v1 davranışı birebir); sözlük → tanım-bazlı
    JSBSim varyantı (üretim/önbellek ``flight.prepare_aircraft_variant``;
    hata stok modele düşmez, porsiyon istisnası olarak yüzeye çıkar).

    Dosya adları ``safe_name`` (``_cancel_name``) ile güvenlidir: telemetri
    ``<safe_name(scenario_id)>.csv``, flight_result
    ``<safe_name(scenario_id)>.flight_result.json`` (``:`` içeren kimlik
    Windows'ta NTFS ADS oluşturmaz; worker aynı kuralı kullanır).
    """
    try:
        require_jsbsim()
    except ImportError as exc:
        msg = (
            "Tier-1 işçi süreci jsbsim'i yükleyemedi; bağımlılıkları kurun: "
            "pip install -e '.[sim]'"
        )
        raise RuntimeError(msg) from exc
    summaries: list[dict[str, Any]] = []
    for scenario in batch:
        base_name = _cancel_name(scenario["scenario_id"])
        if cancel_dir is not None:
            marker = Path(cancel_dir) / f"{base_name}.cancel"
            if marker.exists():
                continue
        telemetry_path: Path | None = None
        if telemetry_dir is not None:
            # Dosya adı safe_name (_cancel_name) ile güvenli: Windows'ta ':' NTFS ADS oluşturmaz.
            telemetry_path = telemetry_dir / f"{base_name}.csv"
        metrics = run_flight(
            scenario,
            autopilot_def,
            telemetry_path=telemetry_path,
            use_twin_commands=use_twin_commands,
            cruise_speedup=cruise_speedup,
            aircraft_def=aircraft_def,
        )
        if telemetry_dir is not None and "flight_result" in metrics:
            result_path = telemetry_dir / f"{base_name}.flight_result.json"
            result_path.write_text(
                json.dumps(metrics["flight_result"], indent=2), encoding="utf-8"
            )
        summaries.append(
            summarize(
                scenario,
                metrics["outcome"],
                metrics["max_g"],
                failure_reasons=metrics["reasons"],
                sink_rate_ms=metrics["sink_rate_ms"],
                tailstrike=metrics["tailstrike"],
                runway_deviation_m=metrics["runway_deviation_m"],
                recovery_time_s=metrics["recovery_time_s"],
                touchdown=metrics.get("touchdown"),
            )
        )
    return summaries


def _package_version() -> str:
    """Kurulu paket sürümü (``importlib.metadata``; bulunamazsa ``0.0.0``)."""
    try:
        from importlib import metadata

        return metadata.version("evo-plane")
    except Exception:  # noqa: BLE001 — paket kurulu değilse CLI yine çalışsın
        return "0.0.0"


def main(argv: list[str] | None = None) -> int:
    """CLI: ``--smoke-gen`` hızlı doğrulama koşumu (varsayılanlar 3 senaryo / seed 42 / 1 işçi).

    ``scenarios.mission.gen_mission_scenarios(count, seed)`` ile senaryo
    havuzu üretir, ``Tier1Runner`` ile (varsayılan tek işçi, çakışmayan
    duvar süresi) gerçek JSBSim koşumunu yapar; her ``flight_summary``
    JSON'unu ``--out-dir`` altına yazar, ``flight_summary.schema.json``
    ile Draft 2020-12 doğrular ve Türkçe özet satırları + toplam duvar
    süresini yazdırır. ``--telemetry`` verilirse 100 Hz CSV + flight_result
    kayıtları da üretilir. ``--twin real`` PX4 ikiz komutlarını tüketir
    (``twin_mode="real"``); varsayılan ``fallback`` Gen-0 taban çizgisidir
    (v1 davranışı birebir korunur). ``--cruise-speedup`` SEYIR fazında
    sim-süre sıkıştırması açar (1.0 = kapalı; plan §10 revize notu).

    ``--smoke-gen``: hızlı doğrulama kipini açıkça seçer; verilmeyen
    ``--count`` / ``--seed`` / ``--workers`` / ``--out-dir`` için sırasıyla
    ``3`` / ``42`` / ``1`` / ``artifacts/smoke_gen`` kullanılır (bu değerler
    bayraksız varsayılanlarla aynıdır; bayrak geriye-uyum için korunur ve
    açıkça seçmek/help'te görmek içindir). Açıkça verilen bayraklar kazanır.

    Çıkış kodları: 0 başarı, 1 şema doğrulama hatası, 2 kullanım hatası ya
    da jsbsim eksikliği (``Hata: ... pip install -e ".[sim]"``).
    """
    parser = argparse.ArgumentParser(
        description="A4 Tier-1 gerçek JSBSim koşumcusu (plan.md §11 Faz 1)"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_package_version()}")
    parser.add_argument(
        "--smoke-gen",
        action="store_true",
        help=(
            "hızlı doğrulama kipi: verilmeyen --count/--seed/--workers/--out-dir için"
            " 3/42/1/artifacts/smoke_gen kullanılır (bayraksız varsayılanlarla aynı;"
            " açıkça seçmek için)"
        ),
    )
    parser.add_argument("--count", type=int, default=None, help="senaryo sayısı (varsayılan 3)")
    parser.add_argument("--seed", type=int, default=None, help="senaryo tohumu (varsayılan 42)")
    parser.add_argument(
        "--workers", type=int, default=None, help="işçi süreç sayısı (varsayılan 1; en az 1)"
    )
    parser.add_argument("--telemetry", action="store_true", help="100 Hz telemetri üret")
    parser.add_argument(
        "--twin",
        choices=("fallback", "real"),
        default="fallback",
        help=(
            "ikiz modu: fallback = Gen-0 taban otopilot (v1 davranışı, ikiz"
            " yalnızca prob); real = PX4Twin komutları tüketilir"
        ),
    )
    parser.add_argument(
        "--cruise-speedup",
        type=float,
        default=1.0,
        help=(
            "SEYIR fazı sim-süre sıkıştırma çarpanı (1.0 = kapalı;"
            " örn. 4 → seyir adımı 4×, süre kazancı plan §10 revize notu)"
        ),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="çıktı dizini (varsayılan: artifacts/smoke_gen)",
    )
    args = parser.parse_args(argv)

    count = 3 if args.count is None else int(args.count)
    seed = 42 if args.seed is None else int(args.seed)
    workers = 1 if args.workers is None else int(args.workers)
    out_dir = Path("artifacts/smoke_gen") if args.out_dir is None else Path(args.out_dir)
    if workers < 1:
        parser.error("--workers en az 1 olmalı")
    if count < 1:
        parser.error("--count en az 1 olmalı")
    if seed < 0:
        parser.error("--seed negatif olamaz")
    if not math.isfinite(args.cruise_speedup) or args.cruise_speedup <= 0.0:
        parser.error("--cruise-speedup sonlu ve > 0 olmalı")

    try:
        require_jsbsim()
    except ImportError:
        print(
            'Hata: jsbsim paketi kurulu değil; bağımlılıkları kurun: pip install -e ".[sim]"',
            file=sys.stderr,
        )
        return 2

    from scenarios.mission import gen_mission_scenarios

    scenarios = gen_mission_scenarios(count, seed)
    telemetry_dir = out_dir / "telemetry" if args.telemetry else None
    use_twin_commands = args.twin == "real"
    started = time.perf_counter()
    runner = Tier1Runner(workers=workers)
    try:
        summaries = runner.run(
            scenarios,
            "",
            dict(DEFAULT_AUTOPILOT_DEF),
            telemetry_dir=telemetry_dir,
            use_twin_commands=use_twin_commands,
            cruise_speedup=args.cruise_speedup,
        )
    except ImportError:
        print(
            'Hata: jsbsim paketi kurulu değil; bağımlılıkları kurun: pip install -e ".[sim]"',
            file=sys.stderr,
        )
        return 2
    wall = time.perf_counter() - started

    out_dir.mkdir(parents=True, exist_ok=True)
    schema_path = (
        Path(__file__).resolve().parents[1] / "contracts" / "schemas" / "flight_summary.schema.json"
    )
    validator = None
    try:
        import jsonschema

        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
    except ImportError:  # jsonschema opsiyonel: doğrulama olmadan da yaz
        pass

    failures = 0
    for summary in summaries:
        if validator is not None:
            errors = sorted(validator.iter_errors(summary), key=lambda e: list(e.path))
            if errors:
                failures += 1
                print(f"ŞEMA HATASI {summary['scenario_id']}: {errors[0].message}")
        out_dir.joinpath(f"flight_summary_{summary['scenario_id']}.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(
            f"{summary['scenario_id']}: outcome={summary['outcome']} "
            f"max_g={summary['max_g']:.3f} "
            f"sapma={summary['runway_deviation_m']:.1f} m "
            f"batış={summary['sink_rate_ms']:.2f} m/s "
            f"sebepler={summary['failure_reasons'] or '-'}"
        )
    if args.smoke_gen:
        print(f"kip: smoke-gen (hızlı doğrulama: {count} senaryo, seed {seed}, {workers} işçi)")
    print(f"ikiz modu: {args.twin}")
    if args.cruise_speedup != 1.0:
        print(f"seyir sıkıştırma: {args.cruise_speedup:g}×")
    print(f"toplam: {len(summaries)} uçuş / {wall:.2f} sn duvar süresi")
    print(f"çıktılar: {out_dir}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
