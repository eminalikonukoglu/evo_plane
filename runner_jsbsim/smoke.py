"""Faz 1 smoke-test koşumu ve Tier-1 maliyet sabiti — A4 (JSBSim Koşumcu).

plan.md §11 Faz 1 (Tier-1 hız ölçümü + kalibrasyon) ve
docs/jet_model_scan.md §5 madde 1: f16 + ``reset00`` ile tek koşu;
entegrasyon doğrulaması + birim-koşu süresi ölçümü (plan.md §10:
tahminler gerçek ölçümle kalibre edilecek). Koşum bilinçli olarak
YÖNETİMSİZDİR (otopilot yok): smoke = entegrasyon + zamanlama; kontrol
mantığı ``Tier1Runner``/``worker_entry`` ile Faz 1 devamında eklenir.
Hedef sürüm jsbsim 1.3.3: bağlamlar snake_case (``load_model``, ``run_ic``).
Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from runner_jsbsim._lazy import require_jsbsim
from runner_jsbsim.runner import DEFAULT_WORKERS

__all__ = [
    "MEASURE_RUNS",
    "MISSION_MULTIPLIER",
    "SMOKE_DT_S",
    "SMOKE_SECONDS",
    "WARMUP_STEPS",
    "Tier1CostEstimate",
    "run_smoke",
]

SMOKE_SECONDS: float = 60.0  # varsayılan smoke sim süresi (saniye)
SMOKE_DT_S: float = 1.0 / 120.0  # adım aralığı (s); koşumcunun hedef dt'si
MISSION_MULTIPLIER: float = 8.0  # 60 sn smoke ↔ ~8 dk tam görev (plan.md §6)
WARMUP_STEPS: int = 120  # ölçüm öncesi ısınma adımı; soğuk-önbellek etkisini siler
MEASURE_RUNS: int = 3  # ölçüm turları; en iyi (en düşük duvar süreli) tur raporlanır


def run_smoke(
    seconds: float = SMOKE_SECONDS, dt: float = SMOKE_DT_S, report_dir: Path | None = None
) -> dict[str, Any]:
    """f16 + reset00 yönetimsiz smoke koşumu; ölçüm sözlüğü döndürür.

    ``FGFDMExec`` default veri köküyle açılır; ``f16`` yüklenir,
    ``reset00`` IC'leri okunur (2. arg zorunlu: True = aircraft dizini),
    ``run_ic`` ile duruma işlenir (olmadan okumalar çöp kalır) ve ``dt``
    adımlarla ``seconds`` sim saniyesi koşulur — otopilot YOKTUR (bkz.
    modül docstring'i). Dönen alanlar: ``sim_time``, ``steps``,
    ``wall_time_s``, ``per_step_ms``, ``model_load_s``, ``altitude_ft``
    (ASL), ``speed_fps`` (Vt), ``engine_on``, ``solver_ok``;
    ``report_dir`` verilirse ``smoke_f16_<ts>.json`` yazılır, yolu
    ``report_path`` olarak eklenir. Zamanlamadan önce ayrı bir geçici
    ``FGFDMExec`` örneğinde ``WARMUP_STEPS`` adımlık ısınma koşulur;
    ardından ``MEASURE_RUNS`` taze örnek koşulur ve en düşük duvar süreli
    tur raporlanır (işletim sistemi jitter'i fizik taban maliyetini
    şişirmesin diye; sim saati her turda tam 0'dan başlar).
    """
    if seconds <= 0.0 or dt <= 0.0:
        raise ValueError(f"seconds ve dt pozitif olmalı: {seconds}, {dt}")
    jsbsim = require_jsbsim()
    try:
        warm = jsbsim.FGFDMExec(None)  # ısınma örneği: atık, ölçüme katılmaz
        warm.set_debug_level(0)
        warm.load_model("f16")
        warm.load_ic("reset00", True)
        for _ in range(WARMUP_STEPS):  # soğuk-önbellek etkisini siler
            warm.run()
        del warm
        fdm: Any = None
        walls: list[float] = []
        ran, steps = True, 0
        engine_on, model_load_s = False, 0.0
        for run_i in range(MEASURE_RUNS):
            fdm = jsbsim.FGFDMExec(None)  # None = tekerleğin paket-içi veri kökü
            fdm.set_debug_level(0)  # model yükleyicinin dökümünü susturur
            start = time.perf_counter()
            fdm.load_model("f16")
            if run_i == 0:  # sıcak-önbellek yükleme maliyeti (ısınma sonrası)
                model_load_s = time.perf_counter() - start
            fdm.load_ic("reset00", True)  # 2. arg zorunlu; True = stored path
            fdm.set_dt(dt)
            fdm.run_ic()  # IC'leri duruma işler; olmadan okumalar çöp kalır
            engine_on = bool(fdm.get_property_value("propulsion/engine[0]/set-running"))
            ran, steps, start = True, 0, time.perf_counter()
            for _ in range(max(1, round(seconds / dt))):
                if not fdm.run():  # False: çözücü durdu (çözemsizlik vb.)
                    ran = False
                    break
                steps += 1
            walls.append(time.perf_counter() - start)
        wall_time_s = min(walls)  # en iyi tur = jitter'siz fizik taban maliyeti
    except Exception as exc:  # bağlam hataları sürümler arasında oynar
        raise RuntimeError(
            f"JSBSim smoke koşumu başarısız (hedef jsbsim 1.3.3): {exc!r}"
        ) from exc
    result: dict[str, Any] = {
        "model": "f16", "ic": "reset00", "dt_s": dt, "requested_seconds": seconds,
        "solver_ok": ran, "steps": steps, "measure_runs": MEASURE_RUNS,
        "wall_time_s": wall_time_s,
        "per_step_ms": wall_time_s / steps * 1000.0 if steps else 0.0,
        "model_load_s": model_load_s,
        "sim_time": float(fdm.get_property_value("simulation/sim-time-sec")),
        "altitude_ft": float(fdm.get_property_value("position/h-sl-ft")),
        "speed_fps": float(fdm.get_property_value("velocities/vt-fps")),
        "engine_on": engine_on,
    }
    if report_dir is not None:
        report_dir.mkdir(parents=True, exist_ok=True)
        path = report_dir / f"smoke_f16_{datetime.now(UTC):%Y%m%d_%H%M%S}.json"
        payload = {"kind": "runner_jsbsim.smoke", "smoke": result}
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        result["report_path"] = str(path)
    return result


def Tier1CostEstimate(
    smoke_result: dict[str, Any], scenarios_per_gen: int = 1_000_000,
    workers: int = DEFAULT_WORKERS, mission_multiplier: float = MISSION_MULTIPLIER,
) -> dict[str, Any]:
    """Smoke ölçümünden Tier-1 nesil süresi tahmini (plan.md §10 kalibrasyonu).

    Denklem: ``per_flight_mission_s = (duvar_sn / sim_sn) × görev_sn`` ve
    ``generation_hours = per_flight_mission_s × senaryo / işçi / 3600``.
    Görev uzunluğu smoke uzunluğundan bağımsızdır:
    ``mission_sim_seconds = SMOKE_SECONDS × mission_multiplier = 480 sn``.
    ``mission_multiplier=8.0`` gerekçesi: standart 60 sn smoke ↔ ~8 dk tam
    görev (480/60; profil plan.md §6: kalkış→tırmanış→seyir→yaklaşma→iniş).
    Sonuç fizik ALT SINIRIDIR: PX4 ikizi kontrol maliyeti ve telemetri
    yazımı dahil değildir; gerçek nesil süresi bunun üstünde çıkar.
    """
    if scenarios_per_gen < 1 or workers < 1 or mission_multiplier <= 0.0:
        raise ValueError("scenarios_per_gen>=1, workers>=1, mission_multiplier>0 olmalı")
    seconds = float(smoke_result["sim_time"])
    wall = float(smoke_result["wall_time_s"])
    if seconds <= 0.0 or wall <= 0.0:
        raise ValueError("smoke_result sim_time/wall_time_s pozitif olmalı")
    wall_per_sim_s = wall / seconds
    mission_sim_s = SMOKE_SECONDS * mission_multiplier  # 480 sn = ~8 dk görev
    per_flight_s = wall_per_sim_s * mission_sim_s
    return {
        "per_flight_mission_s": per_flight_s,
        "generation_hours": per_flight_s * scenarios_per_gen / workers / 3600.0,
        "assumptions": {
            "smoke_sim_seconds": seconds, "smoke_wall_time_s": wall,
            "wall_per_sim_second_s": wall_per_sim_s,
            "mission_multiplier": mission_multiplier, "mission_sim_seconds": mission_sim_s,
            "scenarios_per_gen": scenarios_per_gen, "workers": workers,
            "includes_px4_twin_and_io": False,
            "note": "fizik alt sınırı; plan.md §10 hedefi 8-14 saat/nesil",
        },
    }


def main(argv: list[str] | None = None) -> int:
    """CLI: smoke koşar, ölçümleri Türkçe satırlarla yazdırır."""
    p = argparse.ArgumentParser(description="A4 f16 smoke-test koşumu (plan.md §11 Faz 1)")
    p.add_argument("--seconds", type=float, default=SMOKE_SECONDS, help="sim saniyesi")
    p.add_argument("--dt", type=float, default=SMOKE_DT_S, help="adım aralığı (s)")
    p.add_argument("--estimate", action="store_true", help="Tier-1 maliyet tahmini yazdır")
    p.add_argument("--report-dir", type=Path, default=None, help="JSON rapor dizini")
    args = p.parse_args(argv)
    r = run_smoke(args.seconds, args.dt, args.report_dir)
    print(f"model/ic: {r['model']} + {r['ic']}  dt={r['dt_s']:.6f} sn")
    print(f"model yüklemesi: {r['model_load_s'] * 1000:.1f} ms")
    print(f"koşum: {r['steps']} adım / {r['sim_time']:.2f} sn sim / {r['wall_time_s']:.3f} duvar")
    print(f"adım maliyeti: {r['per_step_ms']:.4f} ms  solver_ok={r['solver_ok']}")
    durum = "açık" if r["engine_on"] else "kapalı"
    print(f"son durum: {r['altitude_ft']:.1f} ft irtifa, {r['speed_fps']:.2f} fps, motor {durum}")
    if "report_path" in r:
        print(f"rapor: {r['report_path']}")
    if args.estimate:
        est = Tier1CostEstimate(r)
        a = est["assumptions"]
        print(f"uçuş başına (tam görev): {est['per_flight_mission_s']:.3f} sn")
        print(
            f"Tier-1 nesil tahmini: {a['scenarios_per_gen']:,} senaryo / {a['workers']} işçi -> "
            f"{est['generation_hours']:.1f} saat (fizik alt sınırı; PX4 ikizi dahil değil)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
