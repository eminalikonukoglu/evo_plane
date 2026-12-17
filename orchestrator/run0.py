"""A1 — Uçtan uca mini-nesil koşumu (plan.md §5-§8 döngüsünün ilk gerçek turu).

``run_mini_generation``; plan.md §5-§8'in tarif ettiği nesil döngüsünün ilk
GERÇEK turunu tek çağrıda koşar::

    plan (gen0.build_plan) → senaryo havuzu (A3 gen_mission_scenarios) →
    gerçek koşum (A4 Tier1Runner, JSBSim 120 Hz) → metrik (A7 evaluate) →
    snapshot paketi (A8 SnapshotWriter) → olay günlüğü (gen_events.jsonl)

Orkestrasyon bu modülde kalır; A3/A4/A7/A8 kodları değiştirilmez, yalnızca
import edilir (plan.md §14.2 tek yazar kuralı). Snapshot paketinin
``aircraft_mesh`` ve ``autopilot_graph`` girdileri bugün A2/A5 üreticileri
devrede olmadığından, koşum tanımından türetilen AÇIK yer tutucularla
doldurulur; üreticiler devreye girdiğinde bu çağrılar onlara bağlanır.

Şampiyon görev kaydı: koşum bittikten sonra en zorlu uçuş (önce ``failure``,
sonra ``partial_success``; eşitlikte en yüksek ``max_g``) seçilir ve
``run_flight`` deterministik olduğu için (RNG = scenario_id + seed) o
senaryo 100 Hz telemetriyle TEK SEFER yeniden koşularak kayda alınır.

Çıktı düzeni (``out_root`` varsayılanı: geçerli çalışma dizini)::

    artifacts/gen0_run/
      plan.json                     — bu koşuma göre daraltılmış Gen 0 planı
      scenarios.json                — koşulan senaryo havuzu (sözleşme kayıtları)
      flight_summaries.json         — A4 flight_summary kayıtları
      champion_flight_<id>.csv      — şampiyon uçuşun 100 Hz telemetrisi
      champion_flight_result.json   — şampiyon uçuşun flight_result kaydı
      gen_000/                      — A8 paketi (4 dosya + snapshot_manifest.json)

Olay günlüğü ``<out_root>/gen_events.jsonl``: başarıda ``gen0_run_complete``,
herhangi bir katmanda hata durumunda ``gen0_run_failed`` satırı eklenir ve
Türkçe ``RuntimeError`` fırlatılır (CLI çıkış kodu 2).

Kod sahipliği: A1 (plan.md §14.2) — ``orchestrator/`` dışına KOD yazılmaz;
``artifacts/`` klasörü koşum çıktı alanıdır (koşum ürünleri oraya yazılır).
"""

from __future__ import annotations

import csv
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from metrics.engine import evaluate
from orchestrator.gen0 import Gen0Plan, build_plan, to_json, validate_plan
from orchestrator.state import EVENTS_FILENAME, append_event
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF, run_flight
from runner_jsbsim.runner import Tier1Runner
from scenarios.mission import gen_mission_scenarios
from snapshots.writer import MANIFEST_FILENAME, SnapshotWriter

__all__ = ["GEN0_RUN_DIRNAME", "WORKERS_CEILING", "run_mini_generation"]

GEN0_RUN_DIRNAME = "gen0_run"
#: Mini koşum paket kökü: ``<out_root>/artifacts/gen0_run/``.

WORKERS_CEILING = 5
#: plan.md §2 karar 24: 5 çekirdek → en fazla 5 işçi süreci.

MINI_GENERATION = 0
#: Mini koşum her zaman Gen 0 taban çizgisini temsil eder (plan.md §11 Faz 1).

_OUTCOME_SEVERITY: dict[str, int] = {
    "failure": 0,
    "partial_success": 1,
    "full_success": 2,
}
#: Şampiyon seçiminde "en zorlu" sıralaması: kaza < yarı başarı < tam başarı.

_TELEMETRY_FLOAT_COLUMNS: tuple[str, ...] = (
    "t_s",
    "alt_ft",
    "agl_ft",
    "vc_kt",
    "vt_fps",
    "hdot_fps",
    "theta_rad",
    "phi_rad",
    "psi_rad",
    "nz",
    "cross_m",
)
#: ``run_flight`` 100 Hz telemetri CSV'sinin float sütunları (``phase`` int).


def _aircraft_mesh(plan: Gen0Plan) -> dict[str, Any]:
    """Gen 0 referans gövdesi için yer tutucu mesh sözlüğü üretir (A2 bekleniyor).

    Gerçek mesh üreticisi A2'dedir (plan.md §14.1); A2 devreye girene kadar
    snapshot paketi boş kalmasın diye planın referans gövdesi (karar 29:
    insanlı F-16) için minimum bir yer tutucu geometri yazılır. Alan adları
    A8 yazıcının demo biçimiyle uyumludur.

    Args:
        plan: Koşumun Gen 0 plan kaydı (``aircraft_id`` kayda yazılır).

    Returns:
        ``aircraft_mesh.json`` içeriği olarak yazılacak sözlük.
    """
    span = 9.45  # F-16 referans kanat açıklığı (m)
    return {
        "generation": MINI_GENERATION,
        "aircraft_id": plan.aircraft_id,
        "source": (
            "orchestrator.run0 yer tutucusu "
            "(gerçek üretici: A2, plan.md §14.1; koşum: JSBSim paket-içi f16)"
        ),
        "units": "m",
        "wing_span_m": span,
        "nodes": [
            [-0.5 * span, 0.0, 0.0],
            [0.5 * span, 0.0, 0.0],
            [-0.25 * span, 2.5, 0.0],
            [0.25 * span, 2.5, 0.0],
        ],
    }


def _autopilot_graph_mmd(autopilot_def: dict[str, Any]) -> str:
    """``autopilot_def`` sözlüğünden Mermaid blok şeması türetir (A5 bekleniyor).

    Gerçek şema üreticisi A5'tir; A5'in grafik çıktısı devreye girene kadar
    otopilot tanımının ``structure.blocks`` zinciri ve ``gains`` özeti
    okunabilir bir ``flowchart`` metnine çevrilir (Gen-0: px4_default
    kazanç seviyesine denk taban otopilot, plan.md §5).

    Args:
        autopilot_def: autopilot_def sözleşme sözlüğü (koşumda kullanılan).

    Returns:
        ``autopilot_graph.mmd`` dosyasına yazılacak Mermaid metni.
    """
    structure = autopilot_def.get("structure")
    blocks = [str(block) for block in (structure or {}).get("blocks", [])]
    gains = autopilot_def.get("gains")
    gain_note = ", ".join(
        f"{key}={value}" for key, value in sorted((gains or {}).items())
    )
    name = str(autopilot_def.get("name", "autopilot"))
    lines = ["flowchart LR", "    RC[RC/Telemetri] --> MUX[Mode Mux]"]
    previous = "MUX"
    for block in blocks:
        node = block.upper()
        lines.append(f"    {previous} --> {node}[{block}]")
        previous = node
    lines.append(f"    {previous} --> ACT[Aktüatörler]")
    target = blocks[0].upper() if blocks else "MUX"
    lines.append(f'    GAINS["{name} kazançları: {gain_note}"] --> {target}')
    return "\n".join(lines) + "\n"


def _select_champion(summaries: list[dict[str, Any]]) -> dict[str, Any]:
    """En zorlu uçuşun ``flight_summary`` kaydını seçer (snapshot şampiyonu).

    Sıralama: outcome ağırlığı (failure < partial_success < full_success),
    eşitlikte en yüksek ``max_g``, o da eşitlikte ``scenario_id``
    (determinizm; aynı havuz her zaman aynı şampiyonu verir).

    Args:
        summaries: A4 üretimi ``flight_summary`` sözlükleri (boş olamaz).

    Returns:
        Şampiyon olarak seçilen uçuş özeti sözlüğü.
    """
    return min(
        summaries,
        key=lambda item: (
            _OUTCOME_SEVERITY.get(str(item.get("outcome")), len(_OUTCOME_SEVERITY)),
            -float(item.get("max_g", 0.0)),
            str(item.get("scenario_id", "")),
        ),
    )


def _telemetry_rows(path: Path) -> list[dict[str, Any]]:
    """100 Hz telemetri CSV'sini snapshot ``champion_flight`` satırlarına çevirir.

    ``runner_jsbsim.flight.run_flight`` telemetri başlık düzeni okunur;
    ``phase`` sütunu tam sayıya, diğer sütunlar ``float``'a çevrilir
    (JSONL/parquet satır uyumu). Yazıcı tüm sütunları ``%.4f`` biçiminde
    döktüğü için ``phase`` de "0.0000" gibi bir metin gelebilir; bu yüzden
    ``float`` üzerinden sarılır.
    """
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        for record in csv.DictReader(handle):
            row: dict[str, Any] = {}
            for column, value in record.items():
                if column == "phase":
                    row[column] = int(float(value))
                elif column in _TELEMETRY_FLOAT_COLUMNS:
                    row[column] = float(value)
            rows.append(row)
    return rows


def _write_json(path: Path, payload: Any) -> None:
    """Sözlüğü/listeyi UTF-8, ``indent=2`` JSON olarak yazar (A1 JSON üslubu)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def run_mini_generation(
    count: int = 3,
    seed: int = 42,
    out_root: Path | None = None,
) -> dict[str, Any]:
    """Uçtan uca mini-nesil koşumunu yürütür ve özet sözlük döndürür.

    Akış: ``build_plan`` → ``gen_mission_scenarios`` → ``Tier1Runner`` ile
    GERÇEK JSBSim koşumu (işçi sayısı ``min(count, 5)``) → ``metrics.evaluate``
    → şampiyon uçuşun 100 Hz telemetrisi → ``SnapshotWriter`` paketi
    (``gen_000``) → ``gen0_run_complete`` olayı. Hata durumunda olay günlüğüne
    ``gen0_run_failed`` yazılır ve Türkçe ``RuntimeError`` fırlatılır.

    Args:
        count: Koşulacak senaryo (uçuş) sayısı; en az 1.
        seed: Senaryo üretim tohumu (tekrarlanabilirlik).
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini. Paket
            ``<out_root>/artifacts/gen0_run/`` altına, olay günlüğü
            ``<out_root>/gen_events.jsonl`` yoluna yazılır.

    Returns:
        Özet sözlüğü: ``success_rate``, ``partial_success_rate``, ``crash_rate``,
        ``max_g_p99``, ``max_g_peak``, ``wall_s``, sonuç sayaçları, şampiyon
        kimliği ve tüm çıktı dosya yolları.

    Raises:
        ValueError: ``count`` 1'den küçükse veya plan doğrulaması ihlal edilirse.
        RuntimeError: Herhangi bir katman (senaryo/koşum/metrik/snapshot) hata
            verirse; özgün hata ``from`` ile korunur.
    """
    if count < 1:
        raise ValueError(f"count en az 1 olmalı (mevcut: {count})")
    root = Path.cwd() if out_root is None else Path(out_root)
    run_dir = root / "artifacts" / GEN0_RUN_DIRNAME
    events_path = root / EVENTS_FILENAME
    workers = min(int(count), WORKERS_CEILING)
    t0 = time.perf_counter()
    try:
        plan = build_plan({"scenario_pool_size": int(count), "workers": workers})
        issues = validate_plan(plan)
        if issues:
            raise ValueError(f"Gen 0 planı geçersiz: {'; '.join(issues)}")
        scenarios = gen_mission_scenarios(int(count), int(seed))
        run_dir.mkdir(parents=True, exist_ok=True)
        plan_path = run_dir / "plan.json"
        plan_path.write_text(to_json(plan), encoding="utf-8")
        _write_json(run_dir / "scenarios.json", scenarios)

        runner = Tier1Runner(workers=workers)
        summaries = runner.run(scenarios, "", dict(DEFAULT_AUTOPILOT_DEF))
        _write_json(run_dir / "flight_summaries.json", summaries)

        scenario_map = {str(item["scenario_id"]): item for item in scenarios}
        metrics = evaluate(summaries, MINI_GENERATION, scenarios=scenario_map)

        champion = _select_champion(summaries)
        champion_id = str(champion["scenario_id"])
        csv_path = run_dir / f"champion_flight_{champion_id}.csv"
        raw = run_flight(
            scenario_map[champion_id],
            dict(DEFAULT_AUTOPILOT_DEF),
            telemetry_path=csv_path,
        )
        result_path = run_dir / "champion_flight_result.json"
        _write_json(result_path, raw.get("flight_result", raw))
        rows = _telemetry_rows(csv_path)

        writer = SnapshotWriter(root=run_dir)
        manifest = writer.write_generation_snapshot(
            generation=MINI_GENERATION,
            metrics=metrics,
            aircraft_mesh=_aircraft_mesh(plan),
            autopilot_graph_mmd=_autopilot_graph_mmd(dict(DEFAULT_AUTOPILOT_DEF)),
            champion_flight_rows=rows,
        )
        wall = round(time.perf_counter() - t0, 3)
        outcome_counts = Counter(str(item.get("outcome")) for item in summaries)
        summary: dict[str, Any] = {
            "generation": MINI_GENERATION,
            "count": int(count),
            "seed": int(seed),
            "workers": workers,
            "success_rate": float(metrics["full_success_rate"]),
            "partial_success_rate": float(metrics["partial_success_rate"]),
            "crash_rate": float(metrics["crash_rate"]),
            "max_g_p99": float(metrics["max_g_p99"]),
            "max_g_peak": max(float(item.get("max_g", 0.0)) for item in summaries),
            "outcomes": dict(sorted(outcome_counts.items())),
            "champion_scenario_id": champion_id,
            "wall_s": wall,
            "run_dir": str(run_dir),
            "plan_path": str(plan_path),
            "scenarios_path": str(run_dir / "scenarios.json"),
            "flight_summaries_path": str(run_dir / "flight_summaries.json"),
            "champion_csv_path": str(csv_path),
            "champion_result_path": str(result_path),
            "snapshot_dir": str(run_dir / f"gen_{MINI_GENERATION:03d}"),
            "manifest_path": str(run_dir / f"gen_{MINI_GENERATION:03d}" / MANIFEST_FILENAME),
            "metrics_path": str(run_dir / f"gen_{MINI_GENERATION:03d}" / "metrics.json"),
            "manifest_sha256": str(manifest["sha256"]),
            "events_path": str(events_path),
        }
        append_event(
            events_path,
            "gen0_run_complete",
            {
                "count": count,
                "seed": seed,
                "workers": workers,
                "full_success_rate": f"{metrics['full_success_rate']:.4f}",
                "max_g_p99": f"{metrics['max_g_p99']:.3f}",
                "wall_s": f"{wall:.2f}",
                "manifest": summary["manifest_path"],
                "sha256": summary["manifest_sha256"],
            },
        )
        return summary
    except Exception as exc:
        try:
            append_event(
                events_path,
                "gen0_run_failed",
                {
                    "count": count,
                    "seed": seed,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )
        except OSError:
            pass  # olay günlüğü yazılamazsa özgün hata kaybolmasın
        msg = f"Mini-nesil koşumu başarısız ({type(exc).__name__}): {exc}"
        raise RuntimeError(msg) from exc
