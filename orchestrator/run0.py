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

Otomatik evrim turu (``evolve_generation``, ``run-gen0 --evolve``): döngünün
TAM bir turu, ilk kez otomatik. Kaynak nesil paketinin (``gen_000``) GERÇEK
``metrics.json`` sonuçları kanıt olur (``evidence``); A7 ``recommend`` kök
nedenleri ``EvolutionAction`` listesine çevirir; A2 ``apply_actions`` gövde
hedeflerini (sabit limit kutusuyla) ve A5 ``apply_gain_actions`` otopilot
kazanç/yapı hedeflerini uygular; evrilmiş tanım/otopilotla ``run_generation``
ile yeni nesil GERÇEK koşulur; ``gen_N+1`` paketi yazılır ve
gen_N↔gen_N+1 defter/fark özeti üretilir. A2/A5 kodları değiştirilmez,
yalnızca import edilir. Dürüstlük ilkesi: hiçbir aksiyon uygulanmasa bile tur
tamamlanır ve durum raporlanır — ilk turun amacı MEKANİZMANIN döndüğünün
kanıtıdır; ölçüm değişimi bonustur.

Çıktı düzeni (``out_root`` varsayılanı: geçerli çalışma dizini)::

    artifacts/gen0_run/               — gen 0 mini koşumu (run_mini_generation)
      plan.json                     — bu koşuma göre daraltılmış Gen 0 planı
      scenarios.json                — koşulan senaryo havuzu (sözleşme kayıtları)
      flight_summaries.json         — A4 flight_summary kayıtları
      champion_flight_<id>.csv      — şampiyon uçuşun 100 Hz telemetrisi
      champion_flight_result.json   — şampiyon uçuşun flight_result kaydı
      gen_000/                      — A8 paketi (4 dosya + snapshot_manifest.json)

    artifacts/gen1_run/               — evrim turu (evolve_generation)
      plan.json / scenarios.json / flight_summaries.json / champion_*  — yeni neslin iz dosyaları
      evolution_ledger.txt          — gen_000↔gen_001 A8 defter tablosu + plateau kararı
      evolution_diff.json           — iki neslin metrik/aksiyon fark özeti
      gen_001/                      — A8 paketi (4 dosya + snapshot_manifest.json)

Olay günlüğü ``<out_root>/gen_events.jsonl``: mini koşumda ``gen0_run_complete``
/ ``gen0_run_failed``; evrim turunda ``gen_evolved`` (aksiyonlar dahil) /
``gen_evolve_failed`` satırları eklenir ve Türkçe ``RuntimeError`` fırlatılır
(CLI çıkış kodu 2).

Kod sahipliği: A1 (plan.md §14.2) — ``orchestrator/`` dışına KOD yazılmaz;
``artifacts/`` klasörü koşum çıktı alanıdır (koşum ürünleri oraya yazılır).
"""

from __future__ import annotations

import csv
import json
import re
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from airframe.definition import AircraftDefinition
from airframe.evolve import ApplyResult, apply_actions
from airframe.limit_box import DEFAULT_LIMIT_BOX
from metrics.actions import ActionType, EvolutionAction, explain, recommend
from metrics.engine import evaluate
from orchestrator.gen0 import Gen0Plan, build_plan, to_json, validate_plan
from orchestrator.state import EVENTS_FILENAME, append_event
from px4_twin.evolve import GainApplyResult, apply_gain_actions
from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF, run_flight
from runner_jsbsim.runner import Tier1Runner
from scenarios.mission import (
    MissionPhase,
    ProfileActionResult,
    apply_profile_actions,
    gen_mission_scenarios,
    mission_total_s,
)
from snapshots.ledger import (
    GenerationRow,
    PlateauVerdict,
    build_ledger,
    ledger_table,
    plateau_check,
)
from snapshots.writer import MANIFEST_FILENAME, SnapshotWriter

__all__ = [
    "EVOLVED_AIRCRAFT_ID_TEMPLATE",
    "EVOLVED_AUTOPILOT_NAME_TEMPLATE",
    "EVOLVE_EVENT",
    "EVOLVE_FAILED_EVENT",
    "GEN0_RUN_DIRNAME",
    "PROFILE_TRACE_FILENAME",
    "WORKERS_CEILING",
    "evolution_preview",
    "evolve_generation",
    "run_generation",
    "run_mini_generation",
]

GEN0_RUN_DIRNAME = "gen0_run"
#: Mini koşum paket kökü: ``<out_root>/artifacts/gen0_run/``.

WORKERS_CEILING = 5
#: plan.md §2 karar 24: 5 çekirdek → en fazla 5 işçi süreci.

MINI_GENERATION = 0
#: Mini koşum her zaman Gen 0 taban çizgisini temsil eder (plan.md §11 Faz 1).

EVOLVE_EVENT = "gen_evolved"
#: Evrim turunun başarı olayı: aksiyonlar ve iki neslin ölçüleri dahildir.

EVOLVE_FAILED_EVENT = "gen_evolve_failed"
#: Evrim turunun hata olayı (kanıttan koşuma herhangi bir katmanda hata).

EVOLVE_ERROR_LABEL = "Evrim turu"
#: Evrim turu hatalarında ``RuntimeError`` mesaj öneki.

EVOLVED_AIRCRAFT_ID_TEMPLATE = "jet_f16class_g{generation:03d}"
#: Evrilmiş gövde kimliği deseni (taban: ``AircraftDefinition.example()``).

EVOLVED_AUTOPILOT_NAME_TEMPLATE = "gen{generation:03d}-evolved"
#: Evrilmiş otopilot adı deseni (taban: ``DEFAULT_AUTOPILOT_DEF``).

PROFILE_TRACE_FILENAME = "profile.json"
#: Evrilmiş görev profilinin run dizinine yazılan iz dosyası (A3 → A4/A6
#: zincirinin sözleşme taşıyıcısı; ``gen_mission_scenarios(profile=...)``
#: girdisinin kalıcı kanıtı; zincirde bir sonraki turun tabanı).

_SOURCE_DIR_PATTERN = re.compile(r"^gen_(\d{3,})$")
#: Kaynak nesil paketi dizin adı deseni (yazıcı ``gen_{generation:03d}``).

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


def _generation_mesh(
    plan: Gen0Plan,
    aircraft_def: dict[str, Any] | None,
    generation: int,
) -> dict[str, Any]:
    """Nesil snapshot'ının ``aircraft_mesh`` sözlüğünü üretir.

    ``aircraft_def`` verilmezse (Gen 0 yolu) ``_aircraft_mesh`` yer tutucusu
    aynen kullanılır. Verilirse (evrim turu) evrilmiş tanımın açıklığı, kanat
    alanı ve kuyruk hacmi okunarak gerçek değerli bir mesh sözlüğü yazılır:
    geometri Tier-1 fizikte etkisizdir (paket-içi f16); kanıt snapshot
    paketinde ve Tier-2 XML zincirinde görünür (dürüstlük notu).

    Args:
        plan: Koşum planı (yedek ``aircraft_id`` kaynağı).
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü ya da ``None``.
        generation: Snapshot'ın nesil numarası.

    Returns:
        ``aircraft_mesh.json`` içeriği olarak yazılacak sözlük.
    """
    if aircraft_def is None:
        return _aircraft_mesh(plan)
    geometry = aircraft_def.get("geometry") or {}
    span = float(geometry.get("wingspan_m", 9.45))
    return {
        "generation": generation,
        "aircraft_id": str(aircraft_def.get("aircraft_id", plan.aircraft_id)),
        "source": (
            "evrilmiş aircraft_def'ten (A2 apply_actions; koşum: JSBSim paket-içi f16)"
        ),
        "units": "m",
        "wing_span_m": span,
        "wing_area_m2": float(geometry.get("wing_area_m2", 27.87)),
        "tail_volume_ratio": float(geometry.get("tail_volume_ratio", 0.72)),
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
    ``float`` üzerinden sarılır. Yazıcının dosya SONUNA eklediği
    ``# meta twin_mode=...`` kanıt satırı (``_TelemetryWriter.finalize``)
    yorum satırı olarak atlanır — aksi halde float'a çevrim patlar.
    """
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        data_lines = (line for line in handle if not line.lstrip().startswith("#"))
        for record in csv.DictReader(data_lines):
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


def run_generation(
    count: int = 3,
    seed: int = 42,
    out_root: Path | None = None,
    *,
    generation: int = MINI_GENERATION,
    aircraft_def: dict[str, Any] | None = None,
    autopilot_def: dict[str, Any] | None = None,
    profile: Sequence[MissionPhase] | None = None,
    use_twin_commands: bool = False,
    plan_overrides: dict[str, Any] | None = None,
    complete_event: str | None = "gen0_run_complete",
    failed_event: str = "gen0_run_failed",
    error_label: str = "Mini-nesil koşumu",
) -> dict[str, Any]:
    """Uçtan uca tek nesil koşumunu yürütür ve özet sözlük döndürür (çekirdek).

    ``run_mini_generation`` ile aynı boru hattı — plan → senaryo →
    ``Tier1Runner`` GERÇEK koşum → ``metrics.evaluate`` → şampiyon telemetrisi
    → ``SnapshotWriter`` paketi → olay günlüğü — fakat evrim turunun
    ihtiyaçları için parametreli:

    * ``generation``: paket numarası (``gen_{generation:03d}``) ve koşum
      dizini (``gen0`` için ``gen0_run``, diğerlerinde ``genN_run``).
    * ``aircraft_def`` / ``autopilot_def``: evrilmiş tanım/otopilot
      sözlükleri; ``None`` Gen-0 varsayıllarına (paket-içi f16 /
      ``DEFAULT_AUTOPILOT_DEF``) düşer.
    * ``profile``: görev profili demeti (A3 ``apply_profile_actions``
      çıktısı gibi); ``None`` (varsayılan) ``FULL_MISSION``'a düşer ve
      v1 davranışı birebir sürer. ``None`` dışında bir profil verilirse
      havuz ``gen_mission_scenarios(profile=...)`` ile o profilden üretilir
      ve faz detayı ``profile.json`` iz dosyasına yazılır (kanıt + zincir).
    * ``use_twin_commands``: ``True`` → PX4 ikiz komutları TÜKETİLİR
      (twin real mod); ``False`` (varsayılan) Gen-0 tabanı sürer.
    * ``complete_event``: başarı olayı adı; ``None`` olay yazmaz (evrim
      turu kendi zengin olayını yazar). ``failed_event`` / ``error_label``
      hata olayını ve Türkçe ``RuntimeError`` önekini seçer.

    Args:
        count: Koşulacak senaryo (uçuş) sayısı; en az 1.
        seed: Senaryo üretim tohumu (tekrarlanabilirlik).
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini.
        generation: Nesil numarası (paket/dizin adlandırması + metrikler).
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü; ``None`` = taban.
        autopilot_def: ``autopilot_def`` sözleşme sözlüğü; ``None`` = taban.
        profile: Görev profili demeti; ``None`` = ``FULL_MISSION``.
        use_twin_commands: İkiz komutlarının tüketilmesi (twin real mod).
        plan_overrides: ``build_plan``'a ek geçersiz kılmalar (ör. ``notes``).
        complete_event: Başarı olayı adı; ``None`` olay yazmaz.
        failed_event: Hata olayı adı.
        error_label: ``RuntimeError`` mesaj öneki.

    Returns:
        Özet sözlüğü: ``generation``, ``success_rate``, ``partial_success_rate``,
        ``crash_rate``, ``max_g_p99``, ``max_g_peak``, ``outcomes``,
        ``champion_scenario_id``, ``wall_s`` ve tüm çıktı dosya yolları.

    Raises:
        ValueError: ``count`` 1'den küçükse, profil kanonik 6 fazı taşımıyorsa
            veya plan doğrulaması ihlal edilirse.
        RuntimeError: Herhangi bir katman hata verirse; özgün hata ``from``
            ile korunur.
    """
    if count < 1:
        raise ValueError(f"count en az 1 olmalı (mevcut: {count})")
    root = Path.cwd() if out_root is None else Path(out_root)
    run_name = GEN0_RUN_DIRNAME if generation == MINI_GENERATION else f"gen{generation}_run"
    run_dir = root / "artifacts" / run_name
    events_path = root / EVENTS_FILENAME
    workers = min(int(count), WORKERS_CEILING)
    autopilot = (
        dict(autopilot_def) if autopilot_def is not None else dict(DEFAULT_AUTOPILOT_DEF)
    )
    t0 = time.perf_counter()
    try:
        overrides: dict[str, Any] = {"scenario_pool_size": int(count), "workers": workers}
        if plan_overrides:
            overrides.update(plan_overrides)
        plan = build_plan(overrides)
        issues = validate_plan(plan)
        if issues:
            raise ValueError(f"Gen {generation} planı geçersiz: {'; '.join(issues)}")
        scenarios = gen_mission_scenarios(int(count), int(seed), profile=profile)
        run_dir.mkdir(parents=True, exist_ok=True)
        plan_path = run_dir / "plan.json"
        plan_path.write_text(to_json(plan), encoding="utf-8")
        _write_json(run_dir / "scenarios.json", scenarios)
        profile_trace_path = run_dir / PROFILE_TRACE_FILENAME
        if profile is not None:
            _write_json(profile_trace_path, _profile_trace(profile))

        runner = Tier1Runner(workers=workers)
        if use_twin_commands:
            summaries = runner.run(scenarios, "", autopilot, use_twin_commands=True)
        else:
            summaries = runner.run(scenarios, "", autopilot)
        _write_json(run_dir / "flight_summaries.json", summaries)

        scenario_map = {str(item["scenario_id"]): item for item in scenarios}
        metrics = evaluate(summaries, generation, scenarios=scenario_map)

        champion = _select_champion(summaries)
        champion_id = str(champion["scenario_id"])
        csv_path = run_dir / f"champion_flight_{champion_id}.csv"
        if use_twin_commands:
            raw = run_flight(
                scenario_map[champion_id],
                autopilot,
                telemetry_path=csv_path,
                use_twin_commands=True,
            )
        else:
            raw = run_flight(scenario_map[champion_id], autopilot, telemetry_path=csv_path)
        result_path = run_dir / "champion_flight_result.json"
        _write_json(result_path, raw.get("flight_result", raw))
        rows = _telemetry_rows(csv_path)

        writer = SnapshotWriter(root=run_dir)
        manifest = writer.write_generation_snapshot(
            generation=generation,
            metrics=metrics,
            aircraft_mesh=_generation_mesh(plan, aircraft_def, generation),
            autopilot_graph_mmd=_autopilot_graph_mmd(autopilot),
            champion_flight_rows=rows,
        )
        wall = round(time.perf_counter() - t0, 3)
        outcome_counts = Counter(str(item.get("outcome")) for item in summaries)
        gen_dirname = f"gen_{generation:03d}"
        summary: dict[str, Any] = {
            "generation": generation,
            "count": int(count),
            "seed": int(seed),
            "workers": workers,
            "use_twin_commands": bool(use_twin_commands),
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
            "profile_trace_path": str(profile_trace_path) if profile is not None else "",
            "snapshot_dir": str(run_dir / gen_dirname),
            "manifest_path": str(run_dir / gen_dirname / MANIFEST_FILENAME),
            "metrics_path": str(run_dir / gen_dirname / "metrics.json"),
            "manifest_sha256": str(manifest["sha256"]),
            "events_path": str(events_path),
        }
        if complete_event is not None:
            append_event(
                events_path,
                complete_event,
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
                failed_event,
                {
                    "count": count,
                    "seed": seed,
                    "generation": generation,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )
        except OSError:
            pass  # olay günlüğü yazılamazsa özgün hata kaybolmasın
        msg = f"{error_label} başarısız ({type(exc).__name__}): {exc}"
        raise RuntimeError(msg) from exc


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

    Bu fonksiyon ``run_generation``'ın Gen 0 varsayıllı ince sarmalayıcısıdır
    (imza ve davranış v1'den birebir korunur); evrim turu
    ``evolve_generation`` parametreli çekirdeği kullanır.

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
    return run_generation(count, seed, out_root)


def _load_source_metrics(source_run_dir: Path) -> dict[str, Any]:
    """Kaynak nesil paketinden kanıt (``metrics.json``) okur ve denetler.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../gen0_run/gen_000``).

    Returns:
        ``metrics.json`` içeriği (``rca`` alanı kanıt kök nedenlerini taşır).

    Raises:
        FileNotFoundError: Paket ya da ``metrics.json`` yoksa.
        TypeError: İçerik JSON nesnesi (dict) değilse.
        ValueError: Kök neden alanı yoksa (A7 ``recommend`` için kanıt boş
            olamaz; sessiz varsayım YOKTUR).
    """
    metrics_path = source_run_dir / "metrics.json"
    if not source_run_dir.is_dir():
        raise FileNotFoundError(
            f"kaynak nesil paketi bulunamadı: {source_run_dir} "
            "(önce 'python -m orchestrator.cli run-gen0' koşun)"
        )
    if not metrics_path.is_file():
        raise FileNotFoundError(f"kaynak pakette metrics.json yok: {metrics_path}")
    payload: Any = json.loads(metrics_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"metrics.json JSON kökü nesne (dict) olmalı: {metrics_path}")
    if "rca" not in payload and "root_causes" not in payload:
        raise ValueError(
            f"metrics.json'da kök neden alanı yok ('rca'): {metrics_path} "
            "(A7 recommend kanıtsız aksiyon üretmez; varsayım YOKTUR)"
        )
    return payload


def _source_generation(source_run_dir: Path, metrics: dict[str, Any]) -> int:
    """Kaynak paketin nesil numarasını dizin adından (``gen_NNN``) çözer.

    Args:
        source_run_dir: Kaynak paket dizini.
        metrics: Yedek kaynak (``metrics.json`` → ``generation`` alanı).

    Returns:
        Nesil numarası (0 ve üstü).

    Raises:
        ValueError: Ne dizin adı desene uyduğunda ne de ``metrics.json``
            sayısal bir ``generation`` alanı taşıdığında.
    """
    match = _SOURCE_DIR_PATTERN.fullmatch(source_run_dir.name)
    if match:
        return int(match.group(1))
    value = metrics.get("generation")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return int(value)
    raise ValueError(
        f"kaynak paketin nesil numarası çözümlenemedi: {source_run_dir.name!r} "
        "(dizin adı gen_NNN deseni değil ve metrics.json'da generation alanı yok)"
    )


def _profile_trace(profile: Sequence[MissionPhase]) -> dict[str, Any]:
    """Evrilmiş görev profilinin iz sözlüğünü üretir (``profile.json`` içeriği).

    Faz detayları ``MissionPhase.to_dict`` ile birebir serileştirilir; donmuş
    ``scenario.schema.json`` faz-detay alanı taşımadığından (``PROFILE_
    CONTRACT_NOTE``) bu dosya evrilmiş profelin kanıt ve zincir taşıyıcısıdır:
    A4/A6 tüketicileri ve bir sonraki evrim turunun tabanı buradan okur.

    Args:
        profile: Görev profili demeti (``apply_profile_actions`` çıktısı).

    Returns:
        ``source``/``total_s``/``phases`` anahtarlı sözlük.
    """
    return {
        "source": (
            "apply_profile_actions (A3) — evrilmiş görev profili; "
            "run_generation profile.json izi"
        ),
        "total_s": mission_total_s(tuple(profile)),
        "phases": [phase.to_dict() for phase in profile],
    }


def _load_source_profile(source_run_dir: Path) -> tuple[MissionPhase, ...] | None:
    """Kaynak run dizinindeki ``profile.json`` izini okur (profil zinciri).

    Zincir kuralı: kaynak paketin run dizininde iz varsa EVRİLMİŞ profil
    taban alınır (nesiller arası birikim); iz YOKSA ``None`` döner ve A3
    ``FULL_MISSION`` tabanıyla çalışır (Gen-0 taban çizgisi; varsayım yok).
    Var olan izin bozuk olması sessizce tabana düşürülMEZ: ``ValueError``
    fırlatılır — evrim birikimini kaybetmek sessizce olur olmaz.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../genN_run/gen_NNN``).

    Returns:
        Kaynak profili demeti ya da iz yoksa ``None``.

    Raises:
        TypeError: İz JSON kökü nesne değilse.
        ValueError: İçerik bozuksa (kanonik 6 faz taşımıyor) — A3 doğrulaması.
    """
    trace_path = source_run_dir.parent / PROFILE_TRACE_FILENAME
    if not trace_path.is_file():
        return None
    payload = _load_json_object(trace_path)
    phases = payload.get("phases")
    if not isinstance(phases, list):
        raise TypeError(f"profile izi 'phases' listesi taşımalı: {trace_path}")
    return _profile_from_dicts(phases, trace_path)


def _profile_from_dicts(
    phase_dicts: list[Any], origin: Path
) -> tuple[MissionPhase, ...]:
    """İz sözlüklerini ``MissionPhase`` demetine çevirip A3 doğrulamasına verir.

    Args:
        phase_dicts: ``MissionPhase.to_dict`` biçiminde sözlük listesi.
        origin: Hata mesajlarında gösterilecek iz dosyası.

    Returns:
        Doğrulanmış profil demeti (kanonik 6 faz; ``gen_mission_scenarios``
        ve ``apply_profile_actions``'ın kabul ettiği biçim).

    Raises:
        (KeyError/TypeError/ValueError): Alan eksik/tip yanlış/kanonik sıra
            bozuk — mesaj iz dosyasını gösterir.
    """
    try:
        return tuple(
            MissionPhase(
                name=str(item["name"]),
                duration_s=float(item["duration_s"]),
                altitude_ft=float(item["altitude_ft"]),
                speed_kt=float(item["speed_kt"]),
                evaluation_gate=str(item["evaluation_gate"]),
                wind_envelope_kt=float(item["wind_envelope_kt"]),
                effective_wind_kt=float(item.get("effective_wind_kt", 0.0)),
            )
            for item in phase_dicts
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"profile izi okunamadı: {origin} ({exc})") from exc


def _profile_changes(
    base_profile: tuple[MissionPhase, ...] | None,
    result: ProfileActionResult,
) -> dict[str, Any]:
    """Profil bacağının değişim özetini üretir ("hangi faz ne kadar").

    Args:
        base_profile: Uygulama tabanı (``None`` = ``FULL_MISSION``).
        result: A3 ``apply_profile_actions`` sonucu.

    Returns:
        ``base`` (taban kaynağı), ``changed_phases`` (faz/hedef/önce/sonra/
        adım/kırpım kayıtları), ``applied_actions`` ve ``skipped_actions``
        anahtarlı sözlük.
    """
    return {
        "base": "FULL_MISSION" if base_profile is None else "kaynak profilden devralındı",
        "changed_phases": [
            {
                "phase": item.phase_name,
                "target_param": item.target_param,
                "before_kt": item.before_kt,
                "after_kt": item.after_kt,
                "step_kt": item.signed_step_kt,
                "bound": item.bound,
            }
            for item in result.applied
        ],
        "applied_actions": len(result.applied),
        "skipped_actions": len(result.skipped),
    }


def _profile_changes_line(changes: dict[str, Any]) -> str:
    """Profil değişim özetini olay günlüğü için tek satıra indirger."""
    entries = changes.get("changed_phases") or []
    if not entries:
        return "-"
    return "; ".join(
        f"{item['phase']} {item['before_kt']:.4g}→{item['after_kt']:.4g} kt"
        for item in entries
    )


def _action_fates(
    actions: list[EvolutionAction],
    air: ApplyResult,
    ap: GainApplyResult,
    profile: ProfileActionResult | None = None,
) -> list[dict[str, Any]]:
    """Aksiyon başına kader kaydı üretir: uygulandı/kırpıldı/atlandı + gerekçe.

    Üç uygulayıcının (A2 gövde, A5 otopilot, A3 görev profili) kayıtları
    ``target_param`` üzerinden birleştirilir; aksiyon listesi çağıran
    (``evolve_generation``) tarafından sahipliklerine göre AYRIŞTIRILDIĞI
    için kayıtlar çakışmaz: her hedef yalnız sahibinin kaydını taşır.
    Hiçbir yerde uygulanmayan aksiyon ``fate="skipped"`` olur ve gerekçesi
    Türkçe taşınır (sessiz kayıp yok). Sıralama A7 ``recommend`` sırasını
    izler.

    Args:
        actions: A7 aksiyon listesi (sıra korunur).
        air: A2 ``apply_actions`` sonucu (mission_profile dışı hedefler).
        ap: A5 ``apply_gain_actions`` sonucu (mission_profile dışı hedefler).
        profile: A3 ``apply_profile_actions`` sonucu (mission_profile
            hedefler); ``None`` = profil bacağı yok (eski davranış).

    Returns:
        Sözlük listesi: ``target_param``, ``action_type``, ``direction``,
        ``weight``, ``fate`` (``applied``/``clamped``/``skipped``), ``owner``
        ve ``detail`` (değer geçişi ya da skip gerekçesi).
    """
    records: dict[str, dict[str, Any]] = {}

    def _put(target: str, update: dict[str, Any]) -> None:
        record = records.setdefault(target, {})
        incoming, current = update["fate"], record.get("fate")
        if current in {"applied", "clamped"} and incoming == "skipped":
            return  # uygulanan aksiyonun üstüne sahiplik dışı skip yazılmaz
        if current == "skipped" and incoming == "skipped":
            return  # ilk gerekçe kazanır
        record.update(update)

    if profile is not None:
        for item in profile.applied:
            clamp_note = "" if item.bound is None else f" ({item.bound} banda kırpıldı)"
            _put(
                item.target_param,
                {
                    "fate": "applied",
                    "owner": "a3-mission",
                    "detail": (
                        f"profile.{item.phase_name}: {item.before_kt:.4g} → "
                        f"{item.after_kt:.4g} kt (adım {item.signed_step_kt:+.4g})"
                        f"{clamp_note}"
                    ),
                },
            )
        for item in profile.skipped:
            _put(
                item.target_param,
                {"fate": "skipped", "owner": "-", "detail": item.reason},
            )
    for item in (*air.applied, *air.clamped):
        if getattr(item, "bound", None):  # ClampedAction: kutu sınırına kırpıldı
            detail = (
                f"{item.field_path}: {item.before:.4g} istenen {item.requested:.4g} "
                f"→ kırpıldı {item.applied:.4g} ({item.bound} sınırı)"
            )
            fate = "clamped"
        else:
            detail = f"{item.field_path}: {item.before:.4g} → {item.after:.4g}"
            fate = "applied"
        _put(item.target_param, {"fate": fate, "owner": "a2-airframe", "detail": detail})
    for item in ap.applied_gains:
        materialized = " (varsayılandan malzendi)" if item.from_default else ""
        _put(
            item.target_param,
            {
                "fate": "applied",
                "owner": "a5-autopilot",
                "detail": (
                    f"gains.{item.gain_key}: {item.before:.4g} → {item.after:.4g}"
                    f"{materialized}"
                ),
            },
        )
    for item in ap.applied_blocks:
        _put(
            item.target_param,
            {
                "fate": "applied",
                "owner": "a5-autopilot",
                "detail": f"structure.blocks += {item.block}",
            },
        )
    for item in (*air.skipped, *ap.skipped):
        _put(item.target_param, {"fate": "skipped", "owner": "-", "detail": item.reason})

    ordered: list[dict[str, Any]] = []
    for action in actions:
        record = records.get(
            action.target_param, {"fate": "skipped", "owner": "-", "detail": "kayıt yok"}
        )
        ordered.append(
            {
                "target_param": action.target_param,
                "action_type": str(action.action_type),
                "direction": str(action.direction),
                "weight": float(action.weight),
                **record,
            }
        )
    return ordered


def _fates_line(records: list[dict[str, Any]]) -> str:
    """Kader kayıtlarını olay günlüğü için tek satır özete indirger."""
    return "; ".join(f"{record['target_param']}:{record['fate']}" for record in records)


def _metrics_brief(generation: int, package_dir: Path, metrics: dict[str, Any]) -> dict[str, Any]:
    """Fark özeti için bir neslin kırpılmış metrik görünümünü üretir.

    Args:
        generation: Nesil numarası.
        package_dir: Paket dizini (iz için).
        metrics: ``metrics.json`` içeriği (eksik alanlar 0.0 dolgulanır).

    Returns:
        ``full_success_rate``/``partial_success_rate``/``crash_rate``/
        ``max_g_p99``/``tailstrike_rate``/``rca`` anahtarlı kısa sözlük.
    """
    rca = metrics.get("rca") or {}
    return {
        "generation": generation,
        "package_dir": str(package_dir),
        "full_success_rate": float(metrics.get("full_success_rate", 0.0)),
        "partial_success_rate": float(metrics.get("partial_success_rate", 0.0)),
        "crash_rate": float(metrics.get("crash_rate", 0.0)),
        "max_g_p99": float(metrics.get("max_g_p99", 0.0)),
        "tailstrike_rate": float(metrics.get("tailstrike_rate", 0.0)),
        "rca": {
            "physical": [str(item) for item in rca.get("physical", [])],
            "control": [str(item) for item in rca.get("control", [])],
        },
    }


def _peak_max_g(summaries_path: Path) -> float | None:
    """``flight_summaries.json``'daki en yüksek ``max_g``'yi döndürür.

    Args:
        summaries_path: Kaynak neslin uçuş özeti dosyası.

    Returns:
        En yüksek ``max_g``; dosya okunamıyorsa veya kayıt yoksa ``None``
        (varsayım yok — ölçülemeyen değer raporlanamaz).
    """
    try:
        payload: Any = json.loads(summaries_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, list):
        return None
    peaks = [
        float(item["max_g"])
        for item in payload
        if isinstance(item, dict) and "max_g" in item
    ]
    return max(peaks) if peaks else None


def _ledger_text(
    source_root: Path,
    target_root: Path,
    rows: list[GenerationRow],
    verdict: PlateauVerdict,
) -> str:
    """Evrim turunun defter + plateau özet metnini kurar.

    Args:
        source_root: Kaynak nesillerin run kökü (``artifacts/gen0_run``).
        target_root: Yeni neslin run kökü (``artifacts/gen1_run``).
        rows: İki kökten birleştirilmiş ``build_ledger`` satırları.
        verdict: ``plateau_check`` kararı.

    Returns:
        ``evolution_ledger.txt`` içeriği (A8 tablo üslubu, Türkçe).
    """
    lines = [
        "== A8 Nesil Defteri — otomatik evrim turu ==",
        f"Kökler: {source_root} + {target_root}",
        ledger_table(rows),
        "",
        "== Plateau Kararı ==",
        f"Durum   : {verdict.status}",
    ]
    if verdict.improvement_pct is not None:
        lines.append(f"İyileşme: {verdict.improvement_pct:.4f} pp")
    if verdict.evaluated:
        lines.append(
            "Nesiller: " + ", ".join(f"gen_{gen:03d}" for gen in verdict.evaluated)
        )
    lines.append(f"Not     : {verdict.note}")
    return "\n".join(lines) + "\n"


def evolution_preview(source_run_dir: str | Path) -> dict[str, Any]:
    """Evrim turunu koşmadan önizler: kaynak kanıtı + A7 aksiyon özeti.

    ``run-gen0 --evolve --dry-run``'ın veri kaynağıdır: kaynak
    ``metrics.json`` okunur, A7 ``recommend`` koşulur ve aksiyonlar
    ``explain`` ile Türkçeleştirilir; mission_profile hedefleri (A3
    ``apply_profile_actions`` bacağı) ayrıca sayılır ve hedefleri listelenir.
    Hiçbir dosya yazmaz, olay kaydetmez.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../gen0_run/gen_000``).

    Returns:
        Önizleme sözlüğü: ``source_run_dir``, ``source_generation``,
        ``target_generation``, ``root_causes``, ``actions_total``,
        ``profile_actions_total``, ``profile_targets`` ve ``actions_text``
        (Türkçe aksiyon özeti).

    Raises:
        FileNotFoundError: Kaynak paket/metrics.json yoksa.
        ValueError: Kanıt kök neden alanı yoksa veya etiket bilinmiyorsa.
    """
    source = Path(source_run_dir)
    evidence = _load_source_metrics(source)
    generation = _source_generation(source, evidence)
    rca = evidence.get("rca") or {}
    actions = recommend(evidence)
    profile_actions = [
        action for action in actions if action.action_type == ActionType.MISSION_PROFILE
    ]
    return {
        "source_run_dir": str(source),
        "source_generation": generation,
        "target_generation": generation + 1,
        "root_causes": {
            "physical": [str(item) for item in rca.get("physical", [])],
            "control": [str(item) for item in rca.get("control", [])],
        },
        "actions_total": len(actions),
        "profile_actions_total": len(profile_actions),
        "profile_targets": sorted({item.target_param for item in profile_actions}),
        "actions_text": explain(actions),
    }


def evolve_generation(
    source_run_dir: str | Path,
    count: int = 3,
    seed: int = 43,
    use_twin: bool = True,
    out_root: Path | None = None,
) -> dict[str, Any]:
    """Kaynak neslin gerçek sonuçlarından bir sonraki nesli üretir (evrim turu).

    plan.md §5-§8 döngüsünün TAM bir turu, ilk kez otomatik::

        kaynak metrics.json (evidence) → A7 recommend → aksiyon listesi →
        A2 apply_actions (sabit limit kutusu) + A5 apply_gain_actions +
        A3 apply_profile_actions (mission_profile bacağı; profil zinciri
        tabanı kaynak ``profile.json`` izinden devralınır) →
        evrilmiş tanım/otopilot/profille GERÇEK koşum (run_generation,
        twin real) → gen_N+1 paketi (SnapshotWriter) → gen_N↔gen_N+1
        defter + fark özeti → ``gen_evolved`` olayı

    Dürüstlük ilkesi: hiçbir aksiyon uygulanamasa bile tur tamamlanır ve
    durum (apply/skip sayıları, gerekçeler) raporlanır — ilk turun amacı
    MEKANİZMANIN döndüğünün kanıtıdır; ölçüm değişimi bonustur. Kapsam notu:
    Tier-1 koşumu paket-içi f16 kullanır; gövde (geometri) aksiyonları
    Tier-1 fizikte değil snapshot mesh + Tier-2 XML zincirinde görünür;
    kazanç aksiyonları ``use_twin=True`` modda gerçekten uçuşu değiştirir.
    Profil aksiyonu evrilmiş profili ``profile.json`` izine yazar ve havuz
    tabanına verir; donmuş ``scenario.schema.json`` faz detayı taşımadığı
    için senaryo kayıtları profil sürümünden bağımsızdır — fizik etkisi
    A4/A6 tüketicisinin sahipliğidir.
    Yeni nesil kendi senaryo havuzuyla (``count``/``seed``) koşar; kaynak
    havuzdan farklı tohum, oran kıyasını mutlak değil göstergesel kılar.

    Args:
        source_run_dir: Kaynak nesil paketi (``.../artifacts/gen0_run/gen_000``).
        count: Yeni nesilde koşulacak senaryo sayısı; en az 1.
        seed: Yeni senaryo havuzu tohumu.
        use_twin: ``True`` → PX4 ikiz komutları tüketilir (twin real mod).
        out_root: Çıktı kökü; ``None`` ise geçerli çalışma dizini. Yeni
            nesil ``<out_root>/artifacts/genN_run/`` altına yazılır.

    Returns:
        Evrim turu özeti: aksiyon sayıları (``actions_applied`` /
        ``actions_clamped`` / ``actions_skipped`` ve aksiyon başına ``fate``
        kayıtları; ``owner`` alanı ``a2-airframe``/``a5-autopilot``/
        ``a3-mission``), profil bacağı (``profile_applied``/
        ``profile_skipped``/``profile_changes``/``profile_trace_path``),
        iki neslin ``success_rate`` / ``max_g_p99`` değerleri ve deltaları,
        evrilmiş tanım/otopilot izleri, defter/fark dosya yolları ve
        plateau kararı.

    Raises:
        FileNotFoundError: Kaynak paket/metrics.json yoksa.
        RuntimeError: Herhangi bir katman (kanıt/uygulama/koşum/özet) hata
            verirse; olay günlüğüne ``gen_evolve_failed`` yazılır, özgün
            hata ``from`` ile korunur.
    """
    source = Path(source_run_dir)
    root = Path.cwd() if out_root is None else Path(out_root)
    events_path = root / EVENTS_FILENAME
    t0 = time.perf_counter()
    try:
        evidence = _load_source_metrics(source)
        source_generation = _source_generation(source, evidence)
        target_generation = source_generation + 1
        actions = recommend(evidence)
        # Sahiplik ayrıştırması: mission_profile hedefleri A3'e, kalanlar
        # A2/A5'e gider — kayıtlar çakışmaz, sessiz kayıp oluşmaz.
        profile_actions = [
            action for action in actions if action.action_type == ActionType.MISSION_PROFILE
        ]
        other_actions = [
            action for action in actions if action.action_type != ActionType.MISSION_PROFILE
        ]
        source_profile = _load_source_profile(source)  # profil zinciri tabanı

        air_result = apply_actions(
            AircraftDefinition.example(), other_actions, limit_box=DEFAULT_LIMIT_BOX
        )
        evolved_aircraft = replace(
            air_result.definition,
            generation=target_generation,
            aircraft_id=EVOLVED_AIRCRAFT_ID_TEMPLATE.format(generation=target_generation),
        )
        ap_result = apply_gain_actions(dict(DEFAULT_AUTOPILOT_DEF), other_actions)
        profile_result = apply_profile_actions(profile_actions, profile=source_profile)
        evolved_autopilot = dict(ap_result.definition)
        evolved_autopilot["name"] = EVOLVED_AUTOPILOT_NAME_TEMPLATE.format(
            generation=target_generation
        )
        evolved_autopilot["generation"] = target_generation
        fates = _action_fates(actions, air_result, ap_result, profile_result)
        # Profil zinciri: devralınan ya da bu turda evrilen profil koşuma
        # verilir ve ``profile.json`` izine yazılır; ne devralma ne uygulama
        # varsa ``None`` — ``run_generation`` FULL_MISSION'a düşer (Gen-0
        # davranışı birebir; gereksiz iz dosyası yazılmaz).
        profile_for_run = (
            profile_result.profile
            if (source_profile is not None or profile_result.applied)
            else None
        )
    except Exception as exc:
        try:
            append_event(
                events_path,
                EVOLVE_FAILED_EVENT,
                {
                    "source": str(source),
                    "stage": "evidence_or_apply",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )
        except OSError:
            pass  # olay günlüğü yazılamazsa özgün hata kaybolmasın
        msg = f"{EVOLVE_ERROR_LABEL} başarısız ({type(exc).__name__}): {exc}"
        raise RuntimeError(msg) from exc

    core = run_generation(
        count=count,
        seed=seed,
        out_root=out_root,
        generation=target_generation,
        aircraft_def=evolved_aircraft.to_dict(),
        autopilot_def=evolved_autopilot,
        profile=profile_for_run,
        use_twin_commands=use_twin,
        plan_overrides={
            "aircraft_id": evolved_aircraft.aircraft_id,
            "autopilot": str(evolved_autopilot["name"]),
            "notes": (
                f"Gen {target_generation}: gen_{source_generation:03d} RCA "
                "aksiyonları uygulanmış tanım/otopilotla evrim turu koşumu."
            ),
        },
        complete_event=None,  # evrim turu kendi zengin olayını sonda yazar
        failed_event=EVOLVE_FAILED_EVENT,
        error_label=EVOLVE_ERROR_LABEL,
    )

    try:
        target_root = Path(core["run_dir"])
        source_root = source.parent
        rows = sorted(
            [*build_ledger(source_root), *build_ledger(target_root)],
            key=lambda row: row.generation,
        )
        verdict = plateau_check(rows)
        ledger_path = target_root / "evolution_ledger.txt"
        ledger_path.write_text(
            _ledger_text(source_root, target_root, rows, verdict), encoding="utf-8"
        )

        target_metrics = _load_json_object(Path(core["metrics_path"]))
        source_rate = float(evidence.get("full_success_rate", 0.0))
        target_rate = float(target_metrics.get("full_success_rate", 0.0))
        source_p99 = float(evidence.get("max_g_p99", 0.0))
        target_p99 = float(target_metrics.get("max_g_p99", 0.0))
        source_peak = _peak_max_g(source_root / "flight_summaries.json")
        changed_fields = sorted(
            {
                str(getattr(item, "field_path", ""))
                for item in (*air_result.applied, *air_result.clamped)
                if getattr(item, "field_path", "")
            }
        )
        gains_delta = {
            item.gain_key: {
                "before": item.before,
                "after": item.after,
                "from_default": item.from_default,
            }
            for item in ap_result.applied_gains
        }
        blocks_added = [item.block for item in ap_result.applied_blocks]
        profile_changes = _profile_changes(source_profile, profile_result)
        diff: dict[str, Any] = {
            "mode": "evolve",
            "source": _metrics_brief(
                source_generation, source, evidence
            ),
            "target": _metrics_brief(
                target_generation,
                target_root / f"gen_{target_generation:03d}",
                target_metrics,
            ),
            "deltas": {
                "success_rate": round(target_rate - source_rate, 6),
                "max_g_p99": round(target_p99 - source_p99, 6),
                "max_g_peak": (
                    None
                    if source_peak is None
                    else round(core["max_g_peak"] - source_peak, 6)
                ),
                "success_rate_source": source_rate,
                "success_rate_target": target_rate,
                "max_g_p99_source": source_p99,
                "max_g_p99_target": target_p99,
                "max_g_peak_source": source_peak,
                "max_g_peak_target": core["max_g_peak"],
            },
            "actions": fates,
            "airframe_changed_fields": changed_fields,
            "gains_delta": gains_delta,
            "blocks_added": blocks_added,
            "profile_changes": profile_changes,
            "scenario_pool": {
                "count": int(count),
                "seed": int(seed),
                "note": (
                    "yeni nesil kendi havuzuyla koştu (kaynak havuz tohumu "
                    "farklı olabilir); oran kıyası göstergeseldir"
                ),
            },
            "tier1_note": (
                "Tier-1 paket-içi f16 fizik kullanır: gövde aksiyonları "
                "Tier-1 fizikte değil mesh + Tier-2 XML zincirinde görünür; "
                "kazanç aksiyonları twin real modda uçuşu değiştirir; profil "
                "aksiyonu evrilmiş profili profile.json izine ve havuz "
                "tabanına taşır — donmuş scenario.schema.json faz detayı "
                "taşımadığından senaryo kayıtları profil sürümünden "
                "bağımsızdır, fizik etkisi A4/A6 tüketicisinin sahipliğidir"
            ),
            "plateau": {
                "status": verdict.status,
                "detected": verdict.detected,
                "improvement_pct": verdict.improvement_pct,
                "note": verdict.note,
            },
        }
        diff_path = target_root / "evolution_diff.json"
        _write_json(diff_path, diff)

        applied = sum(1 for r in fates if r["fate"] in {"applied", "clamped"})
        clamped = sum(1 for r in fates if r["fate"] == "clamped")
        skipped = sum(1 for r in fates if r["fate"] == "skipped")
        wall_total = round(time.perf_counter() - t0, 3)
        summary: dict[str, Any] = dict(core)
        summary["run_wall_s"] = core["wall_s"]
        summary["wall_s"] = wall_total
        summary.update(
            {
                "mode": "evolve",
                "source_run_dir": str(source),
                "source_generation": source_generation,
                "target_generation": target_generation,
                "aircraft_id": evolved_aircraft.aircraft_id,
                "autopilot_name": str(evolved_autopilot["name"]),
                "evidence_root_causes": diff["source"]["rca"],
                "actions_total": len(fates),
                "actions_applied": applied,
                "actions_clamped": clamped,
                "actions_skipped": skipped,
                "actions": fates,
                "airframe_changed_fields": changed_fields,
                "gains_delta": gains_delta,
                "blocks_added": blocks_added,
                "profile_applied": len(profile_result.applied),
                "profile_skipped": len(profile_result.skipped),
                "profile_changes": profile_changes,
                "profile_line": _profile_changes_line(profile_changes),
                "profile_trace_path": str(core.get("profile_trace_path", "")),
                "source_success_rate": source_rate,
                "target_success_rate": target_rate,
                "success_rate_delta": diff["deltas"]["success_rate"],
                "source_max_g_p99": source_p99,
                "target_max_g_p99": target_p99,
                "max_g_p99_delta": diff["deltas"]["max_g_p99"],
                "source_max_g_peak": source_peak,
                "ledger_path": str(ledger_path),
                "diff_path": str(diff_path),
                "plateau": diff["plateau"],
            }
        )
        append_event(
            events_path,
            EVOLVE_EVENT,
            {
                "source": str(source),
                "target_package": str(core["snapshot_dir"]),
                "source_generation": f"{source_generation:03d}",
                "target_generation": f"{target_generation:03d}",
                "actions_total": (
                    f"{len(fates)} ({applied} uygulandı, {clamped} kırpıldı, "
                    f"{skipped} atlandı)"
                ),
                "actions": _fates_line(fates),
                "profile": _profile_changes_line(profile_changes),
                "source_success_rate": f"{source_rate:.4f}",
                "target_success_rate": f"{target_rate:.4f}",
                "success_rate_delta": f"{target_rate - source_rate:+.4f}",
                "max_g_p99": f"{source_p99:.3f} → {target_p99:.3f}",
                "twin_mode": "real" if use_twin else "fallback",
                "manifest": str(core["manifest_path"]),
                "sha256": str(core["manifest_sha256"]),
                "wall_s": f"{wall_total:.2f}",
                "diff": str(diff_path),
            },
        )
        return summary
    except Exception as exc:
        try:
            append_event(
                events_path,
                EVOLVE_FAILED_EVENT,
                {
                    "source": str(source),
                    "stage": "ledger_or_diff",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                },
            )
        except OSError:
            pass  # olay günlüğü yazılamazsa özgün hata kaybolmasın
        msg = f"{EVOLVE_ERROR_LABEL} başarısız ({type(exc).__name__}): {exc}"
        raise RuntimeError(msg) from exc


def _load_json_object(path: Path) -> dict[str, Any]:
    """JSON dosyasını okur; kök nesne (dict) değilse ``TypeError`` fırlatır."""
    payload: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError(f"JSON kökü nesne (dict) olmalı: {path}")
    return payload
