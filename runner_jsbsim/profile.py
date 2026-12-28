"""Tier-1 paralel ölçekleme profili — A4 (JSBSim Koşumcu).

plan.md §10 kalibrasyon zincirinin ikinci halkası: ``smoke`` modülünün
ölçtüğü adım maliyeti (``per_step_ms``) TEK koşumlu bir fizik alt sınırıdır;
havuz ölçeğinde paralelleştirmenin gerçek getirisi ancak gerçek
``Tier1Runner`` toplu koşumlarıyla görülür. ``run_scaling_profile`` her
(senaryo sayısı × işçi sayısı) kombinasyonunu GERÇEK koşar — duvar süresi,
uçuş/sn ve işçi başına verim ölçülür; ``extrapolate`` ölçülen en iyi iş
hacminden 1M senaryoluk nesil süresini, kademeli iyileşme yüzdelerini ve
Amdahl tarzı doygunluk noktasını hesaplar.

Zaman bütçesi: uçuş başına maliyet ilk seri satırdan (veya kısa pilot
koşumundan) ölçülür; kalan kombinasyonlar granüler projeksiyonla
(``ceil(görev/işçi) × görev-başına-uçuş × uçuş-süresi``) pahalanır ve
bütçeye sığmayanlar en pahalıdan atılır. Atlanan kombinasyonlar
``executed=False`` satır olarak raporlanır (sessiz kırpma yoktur).
Koşum sırasında bütçe saparsa (BUDGET_TOLERANCE) kalan kombinasyonlar
da düşürülür. Varsayılan bütçede profil ~3-5 dakikayı aşmaz.

Aşırı yükleme koruması: istenen işçi sayısı ``os.cpu_count()`` ile
sınırlanır; telemetri YAZILMAZ (G/İ gürültüsü ölçümü bozar) ve ikiz
``fallback`` (Gen-0 v1 tabanı) modunda koşulur.

Determinizm: senaryo havuzu ``seed`` ile üretilir — aynı seed aynı havuzu
ve aynı sonuç dağılımını verir; duvar süreleri işletim sistemine bağlıdır
ve koşumdan koşuma doğal olarak değişir (buna göre okuyun).

Not (Windows): paralel satırlar ``multiprocessing`` kullanır; modülü komut
satırından (``python -m runner_jsbsim.profile``) veya ``if __name__ ==
"__main__"`` koruması altında çağırın.

Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``.
"""

from __future__ import annotations

import argparse
import itertools
import json
import multiprocessing
import os
import platform
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF
from runner_jsbsim.runner import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_WORKERS,
    OUTCOMES,
    Tier1Runner,
)

__all__ = [
    "BUDGET_TOLERANCE",
    "DEFAULT_PROFILE_BUDGET_S",
    "DEFAULT_PROFILE_COUNTS",
    "DEFAULT_PROFILE_SEED",
    "DEFAULT_PROFILE_WORKERS",
    "PILOT_COUNT",
    "PILOT_PRIOR_PER_FLIGHT_S",
    "POOL_OVERHEAD_S",
    "SATURATION_GAIN_PCT",
    "SKIP_BUDGET",
    "SKIP_OVERRUN",
    "extrapolate",
    "main",
    "run_scaling_profile",
]

DEFAULT_PROFILE_COUNTS: tuple[int, ...] = (10, 30)
#: Varsayılan havuz ölçekleri: küçük (eğri noktaları) + büyük (ölçek tutarlılığı).

DEFAULT_PROFILE_WORKERS: tuple[int, ...] = (1, 3, 5, 10)
#: Varsayılan işçi merdiveni; 10, varsayılan 5 işçinin (plan.md §2 karar 24:
#: 5 süreç) üzerindeki ölçeği de görmek için dahildir — ``Tier1Runner.run``
#: bölmeyi ``plan_batches(..., workers=self.workers)`` ile yapar.

DEFAULT_PROFILE_SEED: int = 42
#: Deterministik senaryo tohumu; aynı seed → aynı havuz → aynı sonuç dağılımı.

DEFAULT_PROFILE_BUDGET_S: float = 240.0
#: Izgara (grid) koşumları için duvar-süresi bütçesi (pilot hariç); plan
#: gereği profil toplamda ~3-5 dakikayı aşmamalıdır.

PILOT_COUNT: int = 2
#: Ayrı pilot koşumunun senaryo sayısı (yalnız seri taban satır bütçeye
#: sığmadığında koşulur; c = duvar / PILOT_COUNT).

PILOT_PRIOR_PER_FLIGHT_S: float = 10.0
#: Muhafazakâr önsel: referans koşumlardan uçuş başına ~7-10 sn (README).
#: Seri taban adayı bu önselle bütçeye sığıyorsa ayrı pilot koşulmaz.

POOL_OVERHEAD_S: float = 3.0
#: Havuz kurulum + işçi içe aktarma (jsbsim) sabit tepesi; projeksiyona
#: paralel satırlar için eklenir.

BUDGET_TOLERANCE: float = 1.25
#: Projeksiyon sapmasına karşı koşum-sırası bütçe toleransı (%25).

SATURATION_GAIN_PCT: float = 10.0
#: Doygunluk eşiği: bir işçi kademesinden sonrakine getiri bunun altına
#: inerse o kademe "anlamlı işçi sayısı" olarak raporlanır.

SKIP_BUDGET: str = "butce_kisit"
#: Bütçe projeksiyonuna sığmayıp baştan atlanan kombinasyon nedeni.

SKIP_OVERRUN: str = "butce_asimi"
#: Koşum sırasında bütçe toleransı aşılıp dinamik olarak düşen kombinasyon.


def _task_count(
    count: int, batch_size: int = DEFAULT_BATCH_SIZE, workers: int = DEFAULT_WORKERS
) -> int:
    """``Tier1Runner.run``'un açacağı görev (porsiyon) sayısını hesaplar.

    Koşumcu ile BİREBİR aritmetik: ``plan_batches(scenarios, workers=workers)``
    havuzu ``workers`` işçiye dengeli dilimler (``size = max(1, ceil(count /
    workers))``), her dilim ``chunked(..., batch_size)`` ile porsiyonlara
    ayrılır. ``Tier1Runner.run`` ``workers=self.workers`` geçirdiğinden görev
    sayısı da ``workers``'a bağlıdır; ``workers`` verilmezse eski davranış
    korunur (``DEFAULT_WORKERS`` = 5 dilim; plan.md §2 karar 24). Havuz
    işlemcisi ``min(workers, görev_sayısı)`` olduğundan bu sayı
    paralelleşmenin yapısal tavanını belirler. 0 senaryo → 0 görev.

    Raises:
        ValueError: ``workers`` ya da ``batch_size`` en az 1 tam sayı değilse
            (``plan_batches``/``chunked`` ile aynı doğrulama).
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise ValueError(f"workers en az 1 tam sayı olmalı: {workers!r}")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError(f"batch_size en az 1 tam sayı olmalı: {batch_size!r}")
    if count <= 0:
        return 0
    slice_size = max(1, -(-count // workers))  # plan_batches ile aynı bölüm
    full, remainder = divmod(count, slice_size)
    tasks = full * -(-slice_size // batch_size)
    if remainder:
        tasks += -(-remainder // batch_size)
    return tasks


def _effective_workers(count: int, workers: int, batch_size: int = DEFAULT_BATCH_SIZE) -> int:
    """Kombinasyonun gerçek paralellik derecesini döndürür.

    ``Tier1Runner.run``: tek işçi veya tek görev → sıralı koşum (1); aksi
    hâlde havuz ``min(workers, görev_sayısı)`` süreçle açılır. Görev sayısı
    ``_task_count(count, batch_size, workers)`` ile hesaplanır (``workers``
    dilim bölmesine girer). Küçük havuzlarda işçi sayısı görev sayısını
    aşarsa (ör. ``count < workers``) fazlası boşta kalır — ölçekleme
    eğrisinin düzleşme sebebi budur.
    """
    tasks = _task_count(count, batch_size, workers)
    if workers <= 1 or tasks <= 1:
        return 1
    return min(workers, tasks)


def _projected_wall_s(
    count: int, workers: int, per_flight_s: float, batch_size: int = DEFAULT_BATCH_SIZE
) -> float:
    """Granüler duvar-süresi projeksiyonu (bütçe kırpma girişi).

    Sürekli bölme işçi tanelenmesini gizler: ``ceil(görev/işçi)`` kadar
    görev en yüklü işçiye düşer; projeksiyon en yüklü işçinin süresidir.
    Görev sayısı ``_task_count(count, batch_size, workers)`` ile
    ``Tier1Runner.run`` bölmesiyle aynıdır. Paralel satırlara havuz kurulum
    tepesi (``POOL_OVERHEAD_S``) eklenir.
    """
    tasks = _task_count(count, batch_size, workers)
    if tasks <= 0:
        return 0.0
    effective = _effective_workers(count, workers, batch_size)
    busiest_tasks = -(-tasks // effective)
    projection = busiest_tasks * (count / tasks) * per_flight_s
    if effective > 1:
        projection += POOL_OVERHEAD_S
    return projection


def _execute_combo(
    scenarios: list[dict[str, Any]], workers: int
) -> tuple[float, dict[str, int], int]:
    """Tek kombinasyonun gerçek toplu koşumu; (duvar_sn, sonuçlar, düşen) döner.

    ``Tier1Runner`` varsayılanlarıyla (batch_size=4 — W12.4, ``DEFAULT_BATCH_SIZE``; timeout_s=120)
    koşar; telemetri yazılmaz, ikiz ``fallback`` modundadır (Gen-0 v1
    tabanı — deterministik sonuç). "Düşen" sayacı, watchdog/istisna
    kapanışının sezgisel izidir: ``failure`` + ``max_g=0.0`` + boş sebep
    listesi (gerçek kaza kayıtlarında sebep listesi doludur).
    """
    runner = Tier1Runner(workers=workers)
    started = time.perf_counter()
    summaries = runner.run(scenarios, "", dict(DEFAULT_AUTOPILOT_DEF))
    wall_s = time.perf_counter() - started
    outcome_counts: dict[str, int] = {outcome: 0 for outcome in OUTCOMES}
    dropped = 0
    for summary in summaries:
        outcome = summary["outcome"]
        outcome_counts[outcome] = outcome_counts.get(outcome, 0) + 1
        if outcome == "failure" and summary["max_g"] == 0.0 and not summary["failure_reasons"]:
            dropped += 1
    return wall_s, outcome_counts, dropped


def _make_row(
    count: int,
    workers: int,
    seed: int,
    *,
    effective_workers: int,
    projected_wall_s: float,
    executed: bool,
    reason: str | None,
    wall_s: float = 0.0,
    outcome_counts: dict[str, int] | None = None,
    dropped: int = 0,
) -> dict[str, Any]:
    """Bir (count, workers) kombinasyonunun profil satırını üretir.

    Koşulan satırlarda duvar süresi, uçuş/sn ve işçi başına verim ölçümden
    gelir; koşulmayan satırlarda (bütçe kırpma) yalnız projeksiyon bulunur
    ve metrik alanlar ``None``'dır — eksik ölçüm asla uydurulmaz.
    """
    row: dict[str, Any] = {
        "count": count,
        "workers": workers,
        "seed": seed,
        "effective_workers": effective_workers,
        "projected_wall_s": round(projected_wall_s, 3),
        "executed": executed,
        "reason": reason,
    }
    if not executed:
        row.update(
            wall_s=None,
            per_flight_s=None,
            flights_per_s=None,
            per_worker_flights_s=None,
            outcomes=None,
            watchdog_dropped=None,
        )
        return row
    flights_per_s = count / wall_s if wall_s > 0.0 else 0.0
    row.update(
        wall_s=round(wall_s, 3),
        per_flight_s=round(wall_s / count, 3) if count else None,
        flights_per_s=round(flights_per_s, 4),
        per_worker_flights_s=round(flights_per_s / workers, 4),
        outcomes=dict(outcome_counts or {}),
        watchdog_dropped=dropped,
    )
    return row


def run_scaling_profile(
    counts: tuple[int, ...] = DEFAULT_PROFILE_COUNTS,
    workers_options: tuple[int, ...] = DEFAULT_PROFILE_WORKERS,
    seed: int = DEFAULT_PROFILE_SEED,
    *,
    budget_s: float = DEFAULT_PROFILE_BUDGET_S,
) -> list[dict[str, Any]]:
    """Gerçek paralel ölçekleme eğrisini koşar; kombinasyon başına satır döner.

    Her satır bir (senaryo sayısı × işçi sayısı) kombinasyonunun GERÇEK
    ``Tier1Runner`` toplu koşumudur: duvar süresi, uçuş/sn, işçi başına
    verim ve sonuç dağılımı. Akış:

    1. Seri taban (işçi=1, en küçük havuz) hem eğrinin tabanı hem maliyet
       kalibrasyonudur; önsel maliyetle bütçeye sığıyorsa ayrı pilot
       koşulmaz (satır kendi pilotudur). Sığmıyorsa ``PILOT_COUNT``
       senaryoluk kısa pilot koşulur.
    2. Her kalan kombinasyon granüler projeksiyonla pahalanır; her işçi
       kademesinin en ucuz kombinasyonu ZORUNLU tutulur (eğri kopmaz),
       kalanlar maliyet artan sırada bütçeye sığındıkça eklenir.
    3. Koşum sırasında harcama + projeksiyon ``budget_s ×
       BUDGET_TOLERANCE`` aşarsa kalanlar dinamik olarak düşer
       (``SKIP_OVERRUN``); baştan sığmayanlar ``SKIP_BUDGET`` ile raporlanır.

    Args:
        counts: Havuz ölçekleri (hepsi ≥ 1; tekrarlar ayıklanır).
        workers_options: İşçi merdiveni (hepsi ≥ 1; ``os.cpu_count()`` ile
            sınırlanır — aşırı yükleme koruması).
        seed: Senaryo tohumu; aynı seed deterministik havuz üretir.
        budget_s: Izgara duvar-süresi bütçesi (pilot hariç; pozitif).

    Returns:
        Sözlük listesi; tüm kombinasyonlar (koşulan + atlanan) doğal
        (count, workers) sırada. Koşulan satırda ``executed=True`` ve
        ölçümler; atlananda ``executed=False``, ``reason`` ve projeksiyon.
        Duvar süreleri işletim sistemine bağlıdır; sonuç dağılımı
        (``outcomes``) seed ile deterministiktir.

    Raises:
        ValueError: ``budget_s`` ≤ 0 veya geçersiz counts/workers girişi.
    """
    if budget_s <= 0.0:
        raise ValueError(f"budget_s pozitif olmalı: {budget_s}")
    clean_counts = tuple(dict.fromkeys(int(c) for c in counts))
    clean_workers = tuple(dict.fromkeys(int(w) for w in workers_options))
    if not clean_counts or min(clean_counts) < 1:
        raise ValueError(f"counts en az 1 olmalı: {clean_counts}")
    if not clean_workers or min(clean_workers) < 1:
        raise ValueError(f"workers_options en az 1 olmalı: {clean_workers}")

    from scenarios.mission import gen_mission_scenarios  # tembel import (A4 kalıbı)

    cpu_cap = os.cpu_count() or 1  # aşırı yükleme koruması: cpu üstü işçi istenmez
    clean_workers = tuple(min(w, cpu_cap) for w in clean_workers)
    scenarios_by_count = {count: gen_mission_scenarios(count, seed) for count in clean_counts}

    min_count = min(clean_counts)
    all_combos = [(count, workers) for count in clean_counts for workers in clean_workers]

    # 1) Seri taban / pilot: maliyet kalibrasyonu (ölçülmüş uçuş sn'si).
    base_combo = (min_count, 1) if 1 in clean_workers else None
    base_row: dict[str, Any] | None = None
    per_flight_s: float
    if base_combo is not None and min_count * PILOT_PRIOR_PER_FLIGHT_S <= budget_s:
        # Taban satırı bütçeye sığıyor: satır kendi pilotudur (çifte koşum yok).
        wall_s, outcome_counts, dropped = _execute_combo(scenarios_by_count[min_count], 1)
        base_effective = _effective_workers(min_count, 1)
        base_row = _make_row(
            min_count,
            1,
            seed,
            effective_workers=base_effective,
            projected_wall_s=min_count * PILOT_PRIOR_PER_FLIGHT_S,
            executed=True,
            reason=None,
            wall_s=wall_s,
            outcome_counts=outcome_counts,
            dropped=dropped,
        )
        per_flight_s = wall_s / min_count
    else:
        pilot_scenarios = scenarios_by_count[min_count][:PILOT_COUNT]
        pilot_wall, _, _ = _execute_combo(pilot_scenarios, 1)
        per_flight_s = pilot_wall / max(1, len(pilot_scenarios))

    # 2) Projeksiyon + bütçe seçkisi: zorunlu çekirdek (her işçi kademesinin
    #    en ucuz kombinosu) + maliyet-artan açgözlü ekstralar.
    projected: dict[tuple[int, int], float] = {
        combo: _projected_wall_s(combo[0], combo[1], per_flight_s) for combo in all_combos
    }
    selected: list[tuple[int, int]] = []
    selection_s = 0.0  # seçim fazı: projeksiyon toplamı (plan maliyeti)
    if base_row is not None:
        selected.append(base_combo)  # type: ignore[arg-type]
        selection_s = float(base_row["wall_s"])  # gerçeği projeksiyona tercih et
    for workers in clean_workers:
        combo = (min_count, workers)
        if base_row is not None and combo == base_combo:
            continue
        selected.append(combo)
        selection_s += projected[combo]
    extras = [
        combo
        for combo in all_combos
        if combo not in selected
    ]
    extras.sort(key=lambda combo: (projected[combo], combo[0], combo[1]))
    for combo in extras:
        if selection_s + projected[combo] <= budget_s:
            selected.append(combo)
            selection_s += projected[combo]

    # 3) Koşum: seçilenler doğal sırada (taban zaten koştu); GERÇEK harcama
    #    (executed_s) + sıradaki projeksiyon toleransı aşarsa kalanlar dinamik
    #    olarak düşer — seçim projeksiyonları harcamaya sayılmaz.
    pending = sorted(
        (combo for combo in selected if combo != base_combo),
        key=lambda combo: (combo[0], combo[1]),
    )
    executed_rows: dict[tuple[int, int], dict[str, Any]] = {}
    skipped: dict[tuple[int, int], str] = {}
    if base_row is not None:
        executed_rows[base_combo] = base_row  # type: ignore[arg-type]
    executed_s = float(base_row["wall_s"]) if base_row is not None else 0.0
    for combo in pending:
        count, workers = combo
        if executed_s + projected[combo] > budget_s * BUDGET_TOLERANCE:
            skipped[combo] = SKIP_OVERRUN
            continue
        wall_s, outcome_counts, dropped = _execute_combo(scenarios_by_count[count], workers)
        executed_s += wall_s
        executed_rows[combo] = _make_row(
            count,
            workers,
            seed,
            effective_workers=_effective_workers(count, workers),
            projected_wall_s=projected[combo],
            executed=True,
            reason=None,
            wall_s=wall_s,
            outcome_counts=outcome_counts,
            dropped=dropped,
        )

    # 4) Rapor: tüm kombinasyonlar doğal sırada; koşulmayanlar nedenli.
    rows: list[dict[str, Any]] = []
    for combo in sorted(all_combos):
        count, workers = combo
        if combo in executed_rows:
            rows.append(executed_rows[combo])
            continue
        reason = skipped.get(combo, SKIP_BUDGET)
        rows.append(
            _make_row(
                count,
                workers,
                seed,
                effective_workers=_effective_workers(count, workers),
                projected_wall_s=projected[combo],
                executed=False,
                reason=reason,
            )
        )
    return rows


def extrapolate(
    results: list[dict[str, Any]], scenarios_per_gen: int = 1_000_000
) -> dict[str, Any]:
    """Ölçülen iş hacminden 1M senaryoluk nesil süresini ekstrapole eder.

    Koşulan satırlardan işçi kademesi başına en iyi uçuş/sn alınır;
    her kademe için ``scenarios_per_gen`` senaryonun saat cinsinden süresi,
    kademeler arası iyileşme yüzdeleri (ör. 3→5, 5→10 işçi) ve Amdahl
    tarzı doygunluk gözlemi üretilir. Küçük havuzda görev sayısı
    ``plan_batches(count, workers)`` dilimleri × ``chunked(..., batch_size)``
    porsiyonlarıyla sınırlıdır ve işçi sayısını kapaklayabilir; 1M ölçeğinde
    görev sayısı ~250000'e çıkar — bu yüzden kapaklı kademeler için DOĞRUSAL
    ÜST SINIR da raporlanır (ölçülmüş değerin yanında; uydurma ölçüm yerine
    açık varsayım).

    Args:
        results: ``run_scaling_profile`` satırları (``count``, ``workers``,
            ``wall_s`` alanlı sözlükler; ``executed=False`` satırlar atlanır).
        scenarios_per_gen: Ekstrapolasyon havuzu (≥ 1; plan.md §10: 1M).

    Returns:
        ``by_workers`` (kademe başına saat/hız), ``best``, ``improvements``
        (kademeler arası % kazanç + saat kazancı), ``saturation`` (anlamlı
        işçi sayısı + yapısal not) ve ``assumptions`` anahtarlı sözlük.

    Raises:
        ValueError: Koşulan satır yoksa veya ``scenarios_per_gen`` < 1 ise.
    """
    if scenarios_per_gen < 1:
        raise ValueError(f"scenarios_per_gen en az 1 olmalı: {scenarios_per_gen}")
    measured = [
        row
        for row in results
        if row.get("executed", True)
        and float(row.get("wall_s") or 0.0) > 0.0
        and int(row.get("count") or 0) > 0
    ]
    if not measured:
        raise ValueError("ekstrapolasyon için koşulmuş (executed) satır gerekli")

    by_level: dict[int, dict[str, Any]] = {}
    for row in measured:
        workers = int(row["workers"])
        flights_per_s = int(row["count"]) / float(row["wall_s"])
        current = by_level.get(workers)
        if current is None or flights_per_s > current["flights_per_s"]:
            by_level[workers] = {
                "workers": workers,
                "count": int(row["count"]),
                "flights_per_s": flights_per_s,
                "pool_capped": int(row.get("effective_workers") or workers) < workers,
            }

    levels = sorted(by_level)
    serial_level = levels[0]
    serial_fps = by_level[serial_level]["flights_per_s"]
    per_flight_measured_s = 1.0 / serial_fps  # fps = count/wall → uçuş başına = 1/fps

    by_workers: list[dict[str, Any]] = []
    for workers in levels:
        entry = by_level[workers]
        flights_per_s = entry["flights_per_s"]
        by_workers.append(
            {
                "workers": workers,
                "count": entry["count"],
                "flights_per_s": round(flights_per_s, 4),
                "hours_for_scenarios": round(
                    scenarios_per_gen / flights_per_s / 3600.0, 2
                ),
                "speedup_vs_serial": round(flights_per_s / serial_fps, 3),
                "efficiency_ratio": round(
                    flights_per_s / serial_fps * serial_level / workers, 3
                ),
                "pool_capped": entry["pool_capped"],
            }
        )

    best_entry = max(by_workers, key=lambda entry: entry["flights_per_s"])
    best = {
        "workers": best_entry["workers"],
        "flights_per_s": best_entry["flights_per_s"],
        "hours_for_scenarios": best_entry["hours_for_scenarios"],
    }

    improvements: list[dict[str, Any]] = []
    for lower, upper in itertools.pairwise(by_workers):
        gain = upper["flights_per_s"] / lower["flights_per_s"] - 1.0
        improvements.append(
            {
                "from_workers": lower["workers"],
                "to_workers": upper["workers"],
                "gain_pct": round(gain * 100.0, 1),
                "hours_saved": round(
                    lower["hours_for_scenarios"] - upper["hours_for_scenarios"], 2
                ),
            }
        )

    meaningful_workers = levels[-1]
    for index, improvement in enumerate(improvements):
        if improvement["gain_pct"] < SATURATION_GAIN_PCT:
            meaningful_workers = by_workers[index]["workers"]
            break

    tasks_at_scale = _task_count(scenarios_per_gen)
    capped_here = max(
        (int(row.get("effective_workers") or row["workers"]) for row in measured),
        default=DEFAULT_WORKERS,
    )
    if tasks_at_scale > capped_here:
        saturation_note = (
            f"ölçülen havuzlarda etkin işçi en fazla {capped_here} (küçük havuz: görev sayısı = "
            f"plan_batches(count, workers) dilimleri × chunked(porsiyon)); "
            f"{scenarios_per_gen:,} senaryo ölçeğinde {tasks_at_scale} görev üretilir ve "
            f"{capped_here}'ten büyük işçi sayıları yapısal olarak devreye girer. Ölçülen "
            "doygunluk küçük-havuz görev/dilim yapısından (plan_batches, varsayılan "
            f"{DEFAULT_WORKERS} dilim; porsiyon {DEFAULT_BATCH_SIZE}) kaynaklanır; kapaklı "
            "kademelerde doğrusal üst sınır raporlanır ama bellek bant genişliği doymadan "
            "garanti edilmez."
        )
    else:
        saturation_note = (
            f"{scenarios_per_gen:,} senaryo ölçeğinde bile görev sayısı ({tasks_at_scale}) "
            f"ölçülen işçi kapak ({capped_here}) altında; doygunluk yapısal görev sayısı "
            "sınırından kaynaklanır."
        )
    linear_upper: list[dict[str, Any]] = []
    for entry in by_workers:
        if entry["pool_capped"]:
            linear_upper.append(
                {
                    "workers": entry["workers"],
                    "hours_for_scenarios_upper_bound": round(
                        scenarios_per_gen
                        / (serial_fps * entry["workers"] / serial_level)
                        / 3600.0,
                        2,
                    ),
                    "note": "ölçülen değer küçük-havuz kapağı altında; üst sınır doğrusal varsayım",
                }
            )

    return {
        "scenarios_per_gen": scenarios_per_gen,
        "per_flight_measured_s": round(per_flight_measured_s, 3),
        "by_workers": by_workers,
        "best": best,
        "improvements": improvements,
        "linear_upper_bounds": linear_upper,
        "saturation": {
            "meaningful_workers": meaningful_workers,
            "gain_threshold_pct": SATURATION_GAIN_PCT,
            "tasks_at_scale": tasks_at_scale,
            "measured_pool_cap_workers": capped_here,
            "note": saturation_note,
        },
        "assumptions": {
            "twin_mode": "fallback",
            "telemetry": False,
            "batch_size": DEFAULT_BATCH_SIZE,
            "timeout_s": Tier1Runner().timeout_s,
            "note": (
                "gerçek Tier1Runner koşumu (ikiz+otopilot tepesi dahil); smoke "
                "fizik alt sınırı değildir ve real ikiz modu kapsam dışıdır"
            ),
        },
    }


def _parse_int_list(text: str, label: str) -> tuple[int, ...]:
    """Virgülle ayrılmış tam sayı listesini ayrıştırır (CLI yardımcısı)."""
    try:
        values = tuple(dict.fromkeys(int(part.strip()) for part in text.split(",") if part.strip()))
    except ValueError as exc:
        raise ValueError(f"--{label} tam sayı listesi olmalı: {text!r}") from exc
    if not values or min(values) < 1:
        raise ValueError(f"--{label} en az 1 olmalı: {text!r}")
    return values


def main(argv: list[str] | None = None) -> int:
    """CLI: ölçekleme profilini koşar; Türkçe tablo + ekstrapolasyon yazdırır.

    Sonuç JSON'u ``--out-dir`` (varsayılan ``artifacts/profile/`` —
    gitignored) altına ``profile_<ts>.json`` olarak yazılır. Seçenekler:
    ``--counts`` / ``--workers`` (virgüllü liste), ``--seed``,
    ``--budget-s``, ``--scenarios-per-gen``.
    """
    parser = argparse.ArgumentParser(
        description="A4 Tier-1 paralel ölçekleme profili (plan.md §10)"
    )
    parser.add_argument(
        "--counts", type=str, default="10,30", help="havuz ölçekleri (virgüllü)"
    )
    parser.add_argument(
        "--workers", type=str, default="1,3,5,10", help="işçi merdiveni (virgüllü)"
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_PROFILE_SEED, help="senaryo tohumu")
    parser.add_argument(
        "--budget-s",
        type=float,
        default=DEFAULT_PROFILE_BUDGET_S,
        help="ızgara bütçesi (sn)",
    )
    parser.add_argument(
        "--scenarios-per-gen", type=int, default=1_000_000, help="ekstrapolasyon havuzu"
    )
    parser.add_argument(
        "--out-dir", type=Path, default=Path("artifacts/profile"), help="JSON rapor dizini"
    )
    args = parser.parse_args(argv)

    counts = _parse_int_list(args.counts, "counts")
    workers_options = _parse_int_list(args.workers, "workers")
    rows = run_scaling_profile(counts, workers_options, args.seed, budget_s=args.budget_s)
    extrapolation = extrapolate(rows, args.scenarios_per_gen)

    print(f"Tier-1 paralel ölçekleme profili (seed={args.seed})")
    print(
        f"uçuş başına ölçüm: {extrapolation['per_flight_measured_s']:.3f} sn "
        "(seri taban; ikiz+otopilot dahil)"
    )
    print(
        f"{'senaryo':>7} | {'işçi':>4} | {'efkt':>4} | {'duvar sn':>9} | "
        f"{'uçuş/sn':>8} | {'işçi/sn':>8} | sonuçlar (tam/yarı/başarısız)"
    )
    for row in rows:
        if not row["executed"]:
            print(
                f"{row['count']:>7} | {row['workers']:>4} | {row['effective_workers']:>4} | "
                f"{'-':>9} | {'-':>8} | {'-':>8} | koşulmadı ({row['reason']}; "
                f"projeksiyon {row['projected_wall_s']:.1f} sn)"
            )
            continue
        outcomes = row["outcomes"]
        print(
            f"{row['count']:>7} | {row['workers']:>4} | {row['effective_workers']:>4} | "
            f"{row['wall_s']:>9.2f} | {row['flights_per_s']:>8.4f} | "
            f"{row['per_worker_flights_s']:>8.4f} | "
            f"{outcomes.get('full_success', 0)}/{outcomes.get('partial_success', 0)}/"
            f"{outcomes.get('failure', 0)}"
        )
    print()

    gen = extrapolation["scenarios_per_gen"]
    print(f"Ekstrapolasyon ({gen:,} senaryo / nesil):")
    for entry in extrapolation["by_workers"]:
        suffix = " (küçük-havuz kapağı)" if entry["pool_capped"] else ""
        print(
            f"  {entry['workers']:>2} işçi: {entry['flights_per_s']:.4f} uçuş/sn -> "
            f"{entry['hours_for_scenarios']:.1f} saat{suffix}"
        )
    for gain in extrapolation["improvements"]:
        print(
            f"  {gain['from_workers']}->{gain['to_workers']} işçi: "
            f"+%{gain['gain_pct']:.1f} (saatte {gain['hours_saved']:.1f} kazanım)"
        )
    best = extrapolation["best"]
    print(
        f"  en iyi: {best['workers']} işçi -> {best['hours_for_scenarios']:.1f} saat / nesil"
    )
    saturation = extrapolation["saturation"]
    print(
        f"  doygunluk: anlamlı işçi sayısı ~{saturation['meaningful_workers']} "
        f"(eşik %{saturation['gain_threshold_pct']:.0f})"
    )
    print(f"  {saturation['note']}")
    for bound in extrapolation["linear_upper_bounds"]:
        print(
            f"  {bound['workers']} işçi doğrusal üst sınır: "
            f"{bound['hours_for_scenarios_upper_bound']:.1f} saat ({bound['note']})"
        )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now(UTC):%Y%m%d_%H%M%S}"
    path = args.out_dir / f"profile_{stamp}.json"
    payload = {
        "kind": "runner_jsbsim.profile",
        "generated_at": datetime.now(UTC).isoformat(),
        "seed": args.seed,
        "budget_s": args.budget_s,
        "scenarios_per_gen": args.scenarios_per_gen,
        "machine": {
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "platform": platform.platform(),
            "mp_start_method": multiprocessing.get_start_method(),
        },
        "rows": rows,
        "extrapolation": extrapolation,
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print()
    print(f"rapor: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
