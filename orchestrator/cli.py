"""A1 — Orkestratör komut satırı arayüzü (plan.md §3, §4, §14.1).

Kullanım (depo kökünden)::

    python -m orchestrator.cli --version
    python -m orchestrator.cli status
    python -m orchestrator.cli plan-gen0 --dry-run
    python -m orchestrator.cli run-gens --n 2 --count 3

``run`` alt komutu kullanımdan kalktı: yapılandırma yüklemek yerine
``run-gens``e yönlendiren açık Türkçe mesajı basar ve 2 koduyla çıkar
(G13). ``--version`` sürümü tek kaynaktan (``orchestrator.__version__`` →
kurulu ``evo-plane`` paket metaverisi) yazar (G07).

``plan-gen0`` (Faz 1) Gen 0 taban çizgisi planını üretir: ``--dry-run``
verilirse plan yalnızca stdout'a yazdırılır; verilmezse
``artifacts/gen0/plan.json`` dosyasına yazılır ve ``gen_events.jsonl``
günlüğüne ``gen0_planned`` olayı kaydedilir.

``run-gen0`` (Faz 1) uçtan uca mini-nesil koşumudur: plan → senaryo →
gerçek JSBSim koşumu → metrik → snapshot → olay günlüğü tek komutta
(``orchestrator.run0.run_mini_generation``). ``--dry-run`` planı ve
senaryo sayısını gösterir, koşmaz ve hiçbir dosya yazmaz.

``run-gen0 --evolve`` otomatik evrim turudur (plan.md §5-§8 döngüsünün
TAM turu): ``artifacts/gen0_run/gen_000`` paketinin gerçek
``metrics.json`` sonuçları kanıt olur, A7 ``recommend`` aksiyonları A2
(gövde), A5 (otopilot) ve A3 (görev profili) uygulayıcılarına gider,
evrilmiş tanım/otopilot/profille ``gen_001`` GERÇEK koşulur (twin real
mod) ve gen_000↔gen_001 defter/fark özeti yazılır. Kanat hedefi
(``wing.area``) aksiyonlarda varsa A2 ``optimize_wing`` gradyan bacağı
devrededir (varsayılan; düşüşte küçük-adım yolu raporlanır). ``--dry-run``
bu turun önizlemesini basar.

``run-gens`` (Faz 3) çok-nesilli otomatik koşu sürücüsüdür — gece koşusunun
kalbi (plan.md §8; W10): gen_000 taban koşumu (ya da ``--init-from`` ile
sıcak başlangıç) → döngüde evrim turu → şampiyon seçim kararı (W10: paired
SE + güvenlik vetoları + gri bölgede 2 onay havuzu + PROMOTE sonrası
out-of-sample audit) → artımlı defter + plateau denetimi (şampiyon zinciri
üzerinden); plateau veya süre bütçesinde erken durur, tekil nesil hatalarında
zinciri şampiyon paketten sürdürür. ``--no-paired`` eşleştirilmiş
değerlendirmeyi kapatır; ``--max-minutes 0`` sınırsız; ``--resume``
``run_state.json``'dan ``next_generation`` itibarıyla devam eder;
``--cruise-speedup`` SEYIR sıkıştırma çarpanıdır. ``--dry-run`` koşulacak
zincirin planını (W10 karar kuralları, uyarılar, tahmini süre dâhil) basar.
``status --root`` ``gen_state.json`` yanında ``run_state.json`` /
``epoch_times.json`` varsa zincir özetini (tamamlanan/planlanan, ortalama
süre, son skorlar, şampiyon, kalan süre) basar; ``w12_state.json`` /
``w12_report.json`` varsa W12 evrim özetini (strateji, ``score_version``,
şampiyon, son nesil kararları, uçuşlar, uçan farklı gövde) basar.

W12 D3: ``run-gens --strategy {w12, legacy}`` (varsayılan **w12**). ``w12``
yeni evrim döngüsünü (``orchestrator.w12_loop.run_w12_generations``: CMA-ES +
arşiv/çeşitlilik adayları → ``propose_airframe`` → ekran → taban gövde için
nesil başına tek ``synthesize_autopilot`` (adaylar aynı AP'yi paylaşır) → 4 finalist
→ 20 senaryo → w12-v1 güvenlik kapısı + 250/500 onay havuzu)
çağırır; ``--dry-run`` W12 planını basar. ``legacy`` eski W10
``orchestrator.multigen.run_generations`` yolunu birebir çağırır (rapor
``strategy="legacy"``, ``score_version="w10-v1"``). Her iki stratejide
``--workers`` işçi sayısını açıkça verir (varsayılan: ``EVO_WORKERS`` ya da
``max(1, çekirdek − 4)``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from orchestrator import __version__
from orchestrator.gen0 import build_plan, to_json, validate_plan
from orchestrator.state import EVENTS_FILENAME, GenState, append_event

EXIT_OK = 0
EXIT_ERROR = 2

STATE_FILENAME = "gen_state.json"

#: Gen 0 planının yazıldığı klasör ve dosya adı (kök: ``--root``).
GEN0_DIRNAME = "gen0"
PLAN_FILENAME = "plan.json"


def _build_parser() -> argparse.ArgumentParser:
    """CLI argüman çözümleyicisini kurar ve döndürür."""
    parser = argparse.ArgumentParser(
        prog="orchestrator.cli",
        description="Self-Evolving UAV orkestratör CLI (A1, plan.md §14.1).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="sürümü yazdır ve çık (evo-plane paket metaverisi).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    status_cmd = subparsers.add_parser(
        "status", help="gen_state.json özetini yazdırır."
    )
    status_cmd.add_argument(
        "--root",
        default=".",
        help="gen_state.json arama kökü (varsayılan: geçerli dizin).",
    )

    run_cmd = subparsers.add_parser(
        "run",
        help=(
            "Kullanımdan kalktı: 'run-gens' kullanın (yönlendirme mesajı basar, çıkış 2)."
        ),
    )
    run_cmd.add_argument(
        "--config", required=True, help="Yapılandırma JSON dosyasının yolu."
    )
    run_cmd.add_argument(
        "--gens",
        type=int,
        default=None,
        help="Nesil sayısı; verilirse config.generations değerini ezer.",
    )
    run_cmd.add_argument(
        "--root",
        default=".",
        help="Koşum kök dizini; verilirse config.root değerini ezer.",
    )

    plan_cmd = subparsers.add_parser(
        "plan-gen0",
        help="Gen 0 taban çizgisi planını üretir (plan.md §11 Faz 1).",
    )
    plan_cmd.add_argument(
        "--pool",
        type=int,
        default=None,
        help="Senaryo havuzu büyüklüğü (varsayılan: 1500 — A3 grid).",
    )
    plan_cmd.add_argument(
        "--tier1",
        type=int,
        default=None,
        help="Tier-1 koşu bütçesi (varsayılan: 1000000).",
    )
    plan_cmd.add_argument(
        "--tier2",
        type=int,
        default=None,
        help="Tier-2 doğrulama bütçesi (varsayılan: 30000).",
    )
    plan_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Planı yalnızca stdout'a yazdırır; plan.json yazılmaz ve "
            "gen0_planned olayı kaydedilmez."
        ),
    )
    plan_cmd.add_argument(
        "--root",
        default=".",
        help="Çıktı kökü; artifacts/gen0/ ve olay günlüğü bunun altına yazılır.",
    )

    run0_cmd = subparsers.add_parser(
        "run-gen0",
        help=(
            "Uçtan uca mini-nesil koşumu: plan → senaryo → JSBSim koşumu → "
            "metrik → snapshot → olay günlüğü (plan.md §5-§8)."
        ),
    )
    run0_cmd.add_argument(
        "--count",
        type=int,
        default=3,
        help="Koşulacak senaryo (uçuş) sayısı (varsayılan: 3).",
    )
    run0_cmd.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Senaryo üretim tohumu (varsayılan: 42).",
    )
    run0_cmd.add_argument(
        "--evolve",
        action="store_true",
        help=(
            "Otomatik evrim turu: gen_000 paketini kaynak alıp RCA "
            "aksiyonlarını A2/A5/A3 uygulayıcılarına uygulayarak gen_001 "
            "koşumunu üretir (twin real mod)."
        ),
    )
    run0_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Planı ve senaryo sayısını gösterir; koşmaz, dosya yazmaz ve "
            "olay kaydetmez."
        ),
    )
    run0_cmd.add_argument(
        "--root",
        default=".",
        help="Çıktı kökü; artifacts/gen0_run/ ve olay günlüğü bunun altına yazılır.",
    )

    gens_cmd = subparsers.add_parser(
        "run-gens",
        help=(
            "Çok-nesilli otomatik koşu sürücüsü: gen_000 → evrim turları → "
            "plateau denetimi (plan.md §8 gece koşusu)."
        ),
    )
    gens_cmd.add_argument(
        "--n",
        type=int,
        default=2,
        help="Nesil sayısı (gen_000 dahil; varsayılan: 2).",
    )
    gens_cmd.add_argument(
        "--count",
        type=int,
        default=3,
        help="Nesil başına senaryo (uçuş) sayısı (varsayılan: 3).",
    )
    gens_cmd.add_argument(
        "--seed",
        type=int,
        default=43,
        help=(
            "Taban senaryo tohumu; nesil g kendi havuzunu seed+g tohumuyla "
            "üretir (varsayılan: 43)."
        ),
    )
    gens_cmd.add_argument(
        "--max-minutes",
        type=float,
        default=30.0,
        help=(
            "Toplam duvar süresi bütçesi, dakika (varsayılan: 30; yumuşak "
            "sınır — nesil ortasında kesilmez; 0 veya negatif = sınırsız)."
        ),
    )
    gens_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Koşulacak zincirin planını gösterir; koşmaz, dosya yazmaz ve "
            "olay kaydetmez."
        ),
    )
    gens_cmd.add_argument(
        "--no-early-stop",
        action="store_true",
        help=(
            "Plateau erken duruşunu kapatır: tavan boost adımında durgunluk sürse "
            "de planlanan --n neslin tamamı koşulur (süre bütçesi yine geçerli)."
        ),
    )
    gens_cmd.add_argument(
        "--base-fallback",
        action="store_true",
        help=(
            "Gen 0 tabanını twin-real yerine fallback (use_twin_commands=False) ile "
            "koşturur — eski (v0.11–v0.16) zincir davranışı; evrilmiş nesillerle "
            "aynı mod için varsayılan twin-real'dır."
        ),
    )
    gens_cmd.add_argument(
        "--no-paired",
        action="store_true",
        help=(
            "Eşleştirilmiş (aynı havuz/CRN) değerlendirmeyi kapatır: her evrim "
            "turunda şampiyon adayla aynı seed/count havuzunda yeniden koşulmaz; "
            "eski eşleştirilmemiş kıyaslama kullanılır (varsayılan: paired açık)."
        ),
    )
    gens_cmd.add_argument(
        "--resume",
        action="store_true",
        help=(
            "<root>/run_state.json'dan kaldığı yerden sürdürür (next_generation); "
            "state yoksa/bozuksa açık hata; tamamlanmış paketlerin snapshot sha'sı "
            "doğrulanır, bozuk/eksik nesil baştan koşulur. State parametreleri "
            "(--n/--count/--seed/bütçe) bu çağrıda geçerlidir."
        ),
    )
    gens_cmd.add_argument(
        "--init-from",
        default=None,
        help=(
            "Şampiyon snapshot dizini (ör. .../artifacts/gen0_run/gen_000): gen_000 "
            "taban koşusu atlanır, şampiyon bu tanımdır, ilk evrim gen_001."
        ),
    )
    gens_cmd.add_argument(
        "--cruise-speedup",
        type=float,
        default=1.0,
        help=(
            "SEYIR fazı sim-süre sıkıştırma çarpanı (varsayılan: 1.0; ör. 4.0) — "
            "run_generation/evolve_generation çağrılarına geçirilir."
        ),
    )
    gens_cmd.add_argument(
        "--layout",
        default=None,
        help=(
            "W11 aile adı (airframe.families; ör. flying_wing, v_tail, canard): "
            "gen_000 tabanı family_definition(layout, generation=0) tanımıyla "
            "koşar; rapor/olay layout alanını taşır. --init-from ile birlikte "
            "verilirse init_from kazanır (layout yalnız raporda kalır). "
            "Bilinmeyen layout açık hatadır."
        ),
    )
    gens_cmd.add_argument(
        "--strategy",
        choices=("w12", "legacy"),
        default="w12",
        help=(
            "Evrim stratejisi: 'w12' (varsayılan; W12 D3: CMA-ES + otopilot sentezi + "
            "w12-v1 seçim kuralı, 250/500 onay havuzu) ya da 'legacy' (eski W10 "
            "run_generations yolu: sabit aksiyon tablosu + w10-v1 skoru)."
        ),
    )
    gens_cmd.add_argument(
        "--workers",
        type=int,
        default=None,
        help=(
            "Uçuş işçi (süreç) sayısı; verilmezse EVO_WORKERS ortam değişkeni ya da "
            "max(1, çekirdek sayısı − 4) kullanılır (her iki stratejide geçerli)."
        ),
    )
    gens_cmd.add_argument(
        "--root",
        default=".",
        help="Çıktı kökü; artifacts/genN_run/ ve olay günlüğü bunun altına yazılır.",
    )
    return parser


def _display(value: str) -> str:
    """Boş durum alanlarını okunur kısa çizgiyle gösterir."""
    return value if value else "-"


RUN_STATE_FILENAME = "run_state.json"
EPOCH_TIMES_FILENAME = "epoch_times.json"
#: Çok-nesilli zincirin kalıcı durum / süre dosyaları (``status`` özeti).


def _read_json_dict(path: Path) -> dict[str, Any] | None:
    """JSON nesnesi okur; dosya yoksa/bozuksa ``None`` döner (status güvenliği)."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _print_chain_status(root: Path) -> bool:
    """``run_state.json`` / ``epoch_times.json`` varsa zincir özetini basar.

    Özet: tamamlanan/planlanan nesil, ortalama epok süresi, son skorlar,
    şampiyon, kalan süre tahmini (ETA) ve süre bütçesi. Hiçbir zincir izi
    yoksa hiçbir şey basmaz ve ``False`` döner.

    Args:
        root: Zincir kökü (``run_state.json`` / ``epoch_times.json`` aranır).

    Returns:
        Zincir özeti basıldıysa ``True``.
    """
    state_path = root / RUN_STATE_FILENAME
    times_path = root / EPOCH_TIMES_FILENAME
    state = _read_json_dict(state_path) if state_path.is_file() else None
    times = _read_json_dict(times_path) if times_path.is_file() else None
    if state is None and times is None:
        return False
    if state is not None:
        print(f"Zincir durumu      : {state_path}")
    elif times is not None:
        print(f"Zincir durumu      : {times_path}")

    generations = state.get("generations") if isinstance(state, dict) else None
    records = [item for item in generations if isinstance(item, dict)] if isinstance(
        generations, list
    ) else []
    epochs = (
        times.get("epochs")
        if isinstance(times, dict) and isinstance(times.get("epochs"), list)
        else (state.get("epoch_times", []) if isinstance(state, dict) else [])
    )
    epoch_rows = [item for item in epochs if isinstance(item, dict)]
    n_planned = None
    if isinstance(state, dict) and isinstance(state.get("n_planned"), int):
        n_planned = int(state["n_planned"])
    elif isinstance(times, dict) and isinstance(times.get("n_planned"), int):
        n_planned = int(times["n_planned"])
    completed = (
        sum(1 for item in records if item.get("status") == "ok")
        if records
        else len(epoch_rows)
    )
    if n_planned is not None:
        print(f"Tamamlanan/planlanan: {completed} / {n_planned}")
    else:
        print(f"Tamamlanan nesil  : {completed}")
    walls = [
        float(item["wall_s"])
        for item in epoch_rows
        if isinstance(item.get("wall_s"), (int, float))
        and not isinstance(item.get("wall_s"), bool)
    ]
    avg_s = sum(walls) / len(walls) if walls else 0.0
    print(f"Ortalama süre     : {avg_s:.1f} sn/nesil ({len(walls)} epok)")
    ok_records = [item for item in records if item.get("status") == "ok"]
    score_records = [
        item for item in ok_records if isinstance(item.get("score"), (int, float))
    ]
    if score_records:
        tail = score_records[-5:]
        print(
            "Son skorlar       : "
            + " · ".join(
                f"gen_{int(item.get('generation', 0)):03d}={float(item['score']):.4f}"
                for item in tail
            )
        )
    if isinstance(state, dict):
        champ_gen = state.get("champion_generation")
        champ_score = state.get("champion_score")
        if isinstance(champ_gen, int) and champ_gen >= 0 and isinstance(
            champ_score, (int, float)
        ):
            print(
                f"Şampiyon          : gen_{champ_gen:03d} "
                f"(skor {float(champ_score):.4f})"
            )
        else:
            print("Şampiyon          : yok")
        next_generation = state.get("next_generation")
        remaining = (
            max(0, int(n_planned) - int(next_generation))
            if n_planned is not None and isinstance(next_generation, int)
            else None
        )
        if remaining is not None:
            eta_s = avg_s * remaining
            print(
                f"Kalan süre (tah.) : {eta_s:.1f} sn (~{eta_s / 60.0:.1f} dk, "
                f"{remaining} nesil kaldı)"
            )
        max_minutes = state.get("max_minutes")
        if isinstance(max_minutes, (int, float)) and not isinstance(max_minutes, bool):
            if float(max_minutes) <= 0:
                print("Süre bütçesi      : sınırsız")
            else:
                spent_s = sum(walls)
                remaining_budget = max(0.0, float(max_minutes) * 60.0 - spent_s)
                print(
                    f"Süre bütçesi      : {float(max_minutes):g} dk "
                    f"(kalan ~{remaining_budget / 60.0:.1f} dk)"
                )
        stopped = str(state.get("stopped_reason") or "")
        if stopped:
            print(
                f"Zincir durumu     : {stopped} "
                f"({_STOP_REASON_LABELS.get(stopped, stopped)})"
            )
        elif isinstance(state.get("next_generation"), int):
            print("Zincir durumu     : devam ediyor / kesintiye uğramış (--resume)")
    return True


def _print_status(root: Path) -> int:
    """``gen_state.json`` ve/veya zincir durumu varsa özetini yazdırır.

    ``gen_state.json`` yoksa ama ``run_state.json`` / ``epoch_times.json``
    varsa "Henüz koşum yok" yerine çok-nesilli zincir özeti basılır.

    Args:
        root: Durum dosyalarının arandığı kök dizin.

    Returns:
        Süreç çıkış kodu (her zaman ``EXIT_OK``).
    """
    state_path = root / STATE_FILENAME
    printed_state = False
    if state_path.is_file():
        state = GenState.load(state_path)
        print(f"Durum dosyası      : {state_path}")
        print(f"Nesil              : {state.generation}")
        print(f"Faz                : {state.phase}")
        print(f"Şampiyon uçak      : {_display(state.champion_aircraft_id)}")
        print(f"Şampiyon otopilot  : {_display(state.champion_autopilot)}")
        print(f"Başlangıç (UTC)    : {_display(state.started_utc)}")
        print(f"Son güncelleme(UTC): {_display(state.updated_utc)}")
        printed_state = True
    printed_chain = _print_chain_status(root)
    printed_w12 = _print_w12_status(root)
    if not printed_state and not printed_chain and not printed_w12:
        print("Henüz koşum yok (Gen 0 bekleniyor)")
    return EXIT_OK


W12_STATE_FILENAME = "w12_state.json"
W12_REPORT_FILENAME = "w12_report.json"
#: W12 D3 evrim döngüsünün kalıcı durum / rapor dosyaları (``status`` özeti).


def _fmt_optional_num(value: Any, spec: str = ".2f") -> str:
    """İsteğe bağlı sayıyı biçimler; None/geçersiz için kısa çizgi döner."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "-"
    return format(float(value), spec)


def _print_w12_status(root: Path) -> bool:
    """``w12_state.json`` / ``w12_report.json`` varsa W12 evrim özetini basar.

    Hiçbir W12 izi yoksa hiçbir şey basmaz ve ``False`` döner (legacy zincir
    özetini etkilemez).
    """
    state_path = root / W12_STATE_FILENAME
    report_path = root / W12_REPORT_FILENAME
    state = _read_json_dict(state_path) if state_path.is_file() else None
    report = _read_json_dict(report_path) if report_path.is_file() else None
    if state is None and report is None:
        return False
    source = report if report is not None else state
    assert source is not None
    print(f"W12 evrim durumu  : {state_path if state is not None else report_path}")
    print(
        f"Strateji          : {source.get('strategy', 'w12')} "
        f"(score_version={source.get('score_version', '-')})"
    )
    params = source.get("params") if isinstance(source.get("params"), dict) else {}
    n_planned = source.get("n_planned", params.get("n_generations"))
    completed = source.get("completed")
    if completed is None and state is not None:
        completed = sum(
            1
            for item in state.get("generations", [])
            if isinstance(item, dict) and item.get("status") == "ok"
        )
    if n_planned is not None:
        print(f"Tamamlanan/planlanan: {completed if completed is not None else 0} / {n_planned}")
    champion = source.get("champion") if isinstance(source.get("champion"), dict) else None
    if champion:
        candidate_id = champion.get("candidate_id")
        origin_text = f"/{candidate_id}" if candidate_id else ""
        print(
            f"Şampiyon          : gen_{int(champion.get('generation', 0)):03d}{origin_text} "
            f"(empty_kg={_fmt_optional_num(champion.get('empty_kg'))}, "
            f"fingerprint={str(champion.get('fingerprint', ''))[:12]})"
        )
    else:
        print("Şampiyon          : yok")
    generations = (
        source.get("generations") if isinstance(source.get("generations"), list) else []
    )
    rows: list[str] = []
    for record in generations:
        if not isinstance(record, dict):
            continue
        decision = "promoted" if record.get("promoted") else (
            "held" if record.get("status") == "ok" else "error"
        )
        summary = (
            (record.get("champion_flight") or {}).get("summary")
            if isinstance(record.get("champion_flight"), dict)
            else None
        )
        full_rate = summary.get("full_rate") if isinstance(summary, dict) else None
        text = f"gen_{int(record.get('generation', 0)):03d}={decision}"
        if isinstance(full_rate, (int, float)) and not isinstance(full_rate, bool):
            text += f"/full {float(full_rate):.2f}"
        rows.append(text)
    if rows:
        print("Son nesil kararları: " + " · ".join(rows[-5:]))
    if "flights_total" in source:
        print(
            f"Uçuşlar           : {source.get('flights_total')} / bütçe "
            f"{source.get('flight_budget')}"
        )
    if "distinct_airframes_flown" in source:
        print(f"Uçan farklı gövde : {source.get('distinct_airframes_flown')}")
    stopped = str(source.get("stopped_reason") or "")
    if stopped:
        print(f"W12 durumu        : {stopped}")
    elif isinstance(source.get("next_generation"), int):
        print("W12 durumu        : devam ediyor / kesintiye uğramış (--resume)")
    return True


def _run_command(args: argparse.Namespace) -> int:
    """``run`` alt komutunu yürütür: kullanımdan kalktı, ``run-gens``e yönlendirir.

    Args:
        args: Çözümlenmiş CLI argümanları (uyumluluk için kabul edilir;
            yapılandırma artık okunmaz/doğrulanmaz).

    Returns:
        Her zaman ``EXIT_ERROR`` (2).
    """
    del args
    print(
        "Hata: 'run' kullanımdan kalktı; 'run-gens' kullanın "
        "(ör. python -m orchestrator.cli run-gens --n 2 --count 3)"
    )
    return EXIT_ERROR


def _plan_gen0_command(args: argparse.Namespace) -> int:
    """``plan-gen0`` alt komutunu yürütür: plan üret, doğrula, yay.

    Plan önce ``build_plan`` ile üretilir ve ``validate_plan`` ile
    denetlenir; ihlal varsa yazma işlemi hiç yapılmaz. ``--dry-run``
    modunda plan yalnızca stdout'a yazdırılır (JSON çıktısı
    ayrıştırılabilir kalsın diye tek başına basılır). Normal modda
    ``artifacts/gen0/plan.json`` yazılır ve ``gen_events.jsonl``
    günlüğüne ``gen0_planned`` olayı eklenir.

    Args:
        args: Çözümlenmiş CLI argümanları (``--pool``, ``--tier1``,
            ``--tier2``, ``--dry-run``, ``--root``).

    Returns:
        Süreç çıkış kodu (başarı 0, doğrulama ihlali 2).
    """
    overrides: dict[str, int] = {}
    if args.pool is not None:
        overrides["scenario_pool_size"] = int(args.pool)
    if args.tier1 is not None:
        overrides["tier1_budget"] = int(args.tier1)
    if args.tier2 is not None:
        overrides["tier2_budget"] = int(args.tier2)

    plan = build_plan(overrides)
    issues = validate_plan(plan)
    if issues:
        print("Gen 0 planı geçersiz; şu ihlaller bulundu:")
        for issue in issues:
            print(f"  - {issue}")
        return EXIT_ERROR

    plan_json = to_json(plan)
    if args.dry_run:
        print(plan_json, end="")
        return EXIT_OK

    root = Path(args.root)
    plan_path = root / "artifacts" / GEN0_DIRNAME / PLAN_FILENAME
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(plan_json, encoding="utf-8")

    events_path = root / EVENTS_FILENAME
    record = append_event(
        events_path,
        "gen0_planned",
        {
            "aircraft_id": plan.aircraft_id,
            "autopilot": plan.autopilot,
            "mission_profile": plan.mission_profile,
            "scenario_pool_size": plan.scenario_pool_size,
            "tier1_budget": plan.tier1_budget,
            "tier2_budget": plan.tier2_budget,
            "plan_path": str(plan_path),
        },
    )
    print(f"Gen 0 planı yazıldı : {plan_path}")
    print(f"Olay kaydedildi     : {events_path} ({record['time_utc']})")
    return EXIT_OK


def _run_gen0_command(args: argparse.Namespace) -> int:
    """``run-gen0`` alt komutunu yürütür: dry-run'da gösterir, gerçek modda koşar.

    ``--evolve`` verilirse akış ``_evolve_command``'a devredilir (otomatik
    evrim turu; gen_000 kaynaktan alınır). Verilmezse v1 davranışı aynen
    sürer: ``--dry-run`` plan daraltıp senaryo önizlemesi basar, koşum
    YAPILMAZ; gerçek modda ``orchestrator.run0.run_mini_generation``
    çağrılır ve Türkçe özet basılır; hata durumunda (koşum katmanı zaten
    olay günlüğüne ``gen0_run_failed`` yazar) süreç çıkış kodu 2 ile biter.

    Args:
        args: Çözümlenmiş CLI argümanları (``--count``, ``--seed``,
            ``--evolve``, ``--dry-run``, ``--root``).

    Returns:
        Süreç çıkış kodu (başarı 0, bilinen hata 2).
    """
    # Ağır import zinciri (runner_jsbsim/snapshots) yalnızca bu komutta
    # yüklenir; ``status``/``plan-gen0`` hızlı kalmaya devam eder.
    from orchestrator.run0 import run_mini_generation
    from orchestrator.workers import resolve_workers
    from scenarios.mission import gen_mission_scenarios

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.evolve:
        return _evolve_command(args)

    count = int(args.count)
    seed = int(args.seed)
    plan = build_plan(
        {"scenario_pool_size": count, "workers": min(count, resolve_workers())}
    )
    issues = validate_plan(plan)
    if issues:
        print("Mini-nesil koşumu planı geçersiz; şu ihlaller bulundu:")
        for issue in issues:
            print(f"  - {issue}")
        return EXIT_ERROR

    if args.dry_run:
        scenarios = gen_mission_scenarios(count, seed)
        print(to_json(plan), end="")
        print(f"Senaryo sayısı : {len(scenarios)} (seed={seed})")
        for record in scenarios:
            wind = record["wind"]
            failure = record["failure"]
            print(
                f"  {record['scenario_id']}: ruzgar={wind['speed_kt']:.1f}kt "
                f"kutle={record['mass_kg']:.0f}kg "
                f"ariza={failure['type']}@{failure['onset_phase']}"
            )
        print(
            f"Koşmak için    : python -m orchestrator.cli run-gen0 "
            f"--count {count} --seed {seed}"
        )
        return EXIT_OK

    try:
        summary = run_mini_generation(count, seed, out_root=Path(args.root))
    except Exception as exc:  # noqa: BLE001 — Türkçe hata + çıkış 2 (olay yazıldı)
        print(f"Hata: {exc}")
        return EXIT_ERROR

    print("Mini-nesil koşumu tamamlandı (plan.md §5-§8 ilk gerçek tur)")
    print(f"Nesil           : {summary['generation']}")
    print(f"Senaryo / işçi  : {summary['count']} / {summary['workers']} (seed={summary['seed']})")
    print(f"Tam başarı      : %{summary['success_rate'] * 100:.1f}")
    print(f"Yarı başarı     : %{summary['partial_success_rate'] * 100:.1f}")
    print(f"Kaza oranı      : %{summary['crash_rate'] * 100:.1f}")
    print(f"max G (p99/tepe): {summary['max_g_p99']:.3f} / {summary['max_g_peak']:.3f}")
    print(f"Süre            : {summary['wall_s']:.2f} sn")
    print(f"Şampiyon uçuş   : {summary['champion_scenario_id']}")
    print(f"Snapshot paketi : {summary['snapshot_dir']}")
    print(f"Manifest        : {summary['manifest_path']}")
    print(f"Olay günlüğü    : {summary['events_path']}")
    return EXIT_OK


def _evolve_command(args: argparse.Namespace) -> int:
    """``run-gen0 --evolve``: otomatik evrim turu (gen_000 → gen_001).

    ``--dry-run``: kaynak paketi okur, A7 ``recommend`` aksiyonlarını
    üretir ve Türkçe özetini basar; koşmaz, dosya yazmaz, olay kaydetmez.
    Gerçek modda ``orchestrator.run0.evolve_generation`` çağrılır: aksiyonlar
    A2/A5 uygulayıcılarına gider, evrilmiş tanım/otopilotla gen_001 GERÇEK
    koşulur (twin real), gen_000↔gen_001 defter/fark özeti yazılır ve
    ``gen_evolved`` olayı kaydedilir. Hata durumunda çıkış kodu 2 (olay
    günlüğüne ``gen_evolve_failed`` yazılmıştır).

    Args:
        args: Çözümlenmiş CLI argümanları (``--count``, ``--seed``,
            ``--dry-run``, ``--root``).

    Returns:
        Süreç çıkış kodu (başarı 0, bilinen hata 2).
    """
    from orchestrator.run0 import GEN0_RUN_DIRNAME, evolve_generation, gradient_line

    source = Path(args.root) / "artifacts" / GEN0_RUN_DIRNAME / "gen_000"
    count = int(args.count)
    seed = int(args.seed)

    if args.dry_run:
        from orchestrator.run0 import evolution_preview

        try:
            preview = evolution_preview(source)
        except (OSError, TypeError, ValueError, RuntimeError) as exc:
            print(f"Hata: {exc}")
            return EXIT_ERROR
        print("Evrim turu önizleme (koşmaz, dosya yazmaz, olay kaydetmez)")
        print(f"Kaynak paket    : {preview['source_run_dir']}")
        causes = preview["root_causes"]
        print(
            f"Kök nedenler    : fiziksel={causes['physical'] or '-'} "
            f"kontrol={causes['control'] or '-'}"
        )
        print(preview["actions_text"])
        print(
            f"Profil bacağı   : {preview['profile_actions_total']} mission_profile "
            f"aksiyonu ({', '.join(preview['profile_targets']) or '-'})"
        )
        print(
            "Gradyan bacağı  : "
            + (
                "devrede — optimize_wing (bütçe 20 iter) wing.area hedefiyle koşacak"
                if preview.get("gradient_planned")
                else "yok (wing.area hedefi üretilmedi)"
            )
        )
        print(
            f"Hedef koşum     : gen_{preview['target_generation']:03d} "
            f"(count={count}, seed={seed}, twin=real)"
        )
        print(
            f"Koşmak için     : python -m orchestrator.cli run-gen0 --evolve "
            f"--count {count} --seed {seed}"
        )
        return EXIT_OK

    try:
        summary = evolve_generation(source, count=count, seed=seed, out_root=Path(args.root))
    except Exception as exc:  # noqa: BLE001 — Türkçe hata + çıkış 2 (olay yazıldı)
        print(f"Hata: {exc}")
        return EXIT_ERROR

    print("Evrim turu tamamlandı (plan.md §5-§8 tam tur: RCA → aksiyon → nesil)")
    print(f"Kaynak paket    : {summary['source_run_dir']}")
    print(
        f"Aksiyonlar      : {summary['actions_total']} üretildi → "
        f"{summary['actions_applied']} uygulandı / {summary['actions_skipped']} atlandı"
    )
    for record in summary["actions"]:
        print(
            f"  - {record['target_param']} [{record['fate']}] "
            f"ağırlık={record['weight']:.2f} {record['detail']}"
        )
    gradient = summary.get("gradient_optimizer")
    if isinstance(gradient, dict):
        print(f"Gradyan bacağı  : {gradient_line(gradient)}")
    print(f"Profil değişimi : {summary['profile_line']}")
    print(
        f"Tam başarı      : %{summary['source_success_rate'] * 100:.1f} → "
        f"%{summary['target_success_rate'] * 100:.1f}"
    )
    print(
        f"max G (p99)     : {summary['source_max_g_p99']:.3f} → "
        f"{summary['target_max_g_p99']:.3f}"
    )
    print(f"İkiz modu       : {'real' if summary['use_twin_commands'] else 'fallback'}")
    print(f"Senaryo / işçi  : {summary['count']} / {summary['workers']} (seed={summary['seed']})")
    print(f"Şampiyon uçuş   : {summary['champion_scenario_id']}")
    print(f"Defter özeti    : {summary['ledger_path']}")
    print(f"Fark özeti      : {summary['diff_path']}")
    print(f"Snapshot paketi : {summary['snapshot_dir']}")
    print(f"Manifest        : {summary['manifest_path']}")
    print(f"Olay günlüğü    : {summary['events_path']}")
    return EXIT_OK


def _chain_row(record: dict[str, Any]) -> str:
    """Rapor zincir kaydını tek satırlık Türkçe metne indirger.

    Args:
        record: ``run_generations`` raporundaki tek zincir kaydı
            (``status="ok"`` ya da ``status="error"``).

    Returns:
        ``gen_NNN tohum=... tam=%.. max_g_p99=.. [g_robust=..] skor=.. süre=..sn OK``
        biçiminde satır; evrim turlarında şampiyon kararı (eşleştirilmiş skor
        işareti + tekrar tespitinde ``[tekrar: gen_NNN]``) ve aksiyon özeti,
        hata kayıtlarında hata mesajı taşınır.
    """
    head = f"gen_{int(record['generation']):03d} tohum={record['seed']}"
    if record.get("status") != "ok":
        return f"{head}  HATA ({record['error_type']}): {record['error']}"
    line = (
        f"{head}  tam=%{float(record['success_rate']) * 100:.2f}  "
        f"max_g_p99={float(record['max_g_p99']):.3f}  "
    )
    if record.get("max_g_robust") is not None:  # W9-B3 sağlam G (üst-2 ort.)
        line += f"g_robust={float(record['max_g_robust']):.3f}  "
    line += (
        f"skor={float(record.get('score', 0.0)):.4f}  "
        f"süre={float(record['wall_s']):.1f}sn  OK"
    )
    promotion = record.get("promotion")
    if isinstance(promotion, dict):  # A5 şampiyon kuralının tur kararı
        decision = str(promotion.get("decision", "-"))
        suffix = " (eşleştirilmiş)" if promotion.get("paired") else ""
        line += (
            f"  [{_PROMOTION_LABELS.get(decision, decision)}{suffix}:"
            f" aday {float(promotion.get('candidate_score', 0.0)):.4f} vs "
            f"şampiyon {float(promotion.get('incumbent_score', 0.0)):.4f}]"
        )
        duplicate_of = promotion.get("duplicate_of")
        if duplicate_of is not None:  # W9-B3 tekrar tespiti
            line += f"  [tekrar: gen_{int(duplicate_of):03d}]"
        duplicate_airframe_of = promotion.get("duplicate_airframe_of")
        if duplicate_airframe_of is not None:  # W10 gövde tekrarı
            line += f"  [gövde tekrarı: gen_{int(duplicate_airframe_of):03d}]"
        veto_reasons = promotion.get("veto_reasons")
        if isinstance(veto_reasons, list) and veto_reasons:  # W10 güvenlik vetosu
            line += "  [veto: " + ", ".join(str(reason) for reason in veto_reasons) + "]"
        if promotion.get("gray"):  # W10 gri bölge (onay belirsiz → HOLD)
            line += "  [gri bölge]"
        confirm_pools = promotion.get("confirm_pools")
        if isinstance(confirm_pools, int) and confirm_pools > 0:  # W10 onay havuzları
            line += f"  [onay: {confirm_pools} havuz]"
    audit_score = record.get("audit_score")
    if isinstance(audit_score, (int, float)):  # W10 out-of-sample audit
        line += f"  [audit={float(audit_score):.4f}]"
    if record.get("mode") == "evolve":
        line += (
            f"  (aksiyon: {record['actions_applied']} uygulandı /"
            f" {record['actions_skipped']} atlandı)"
        )
        gradient_wall = record.get("gradient_wall_s")
        if gradient_wall is not None:  # gradyan bacağının nesil süresine katkısı
            line += f" +grad {float(gradient_wall):.1f}sn"
        boost = record.get("strategy_boost")
        if boost is not None:  # A7 adaptif strateji sütunu (durgun tur sayısıyla)
            line += f" boost ×{float(boost):.1f}/{int(record.get('strategy_stagnant', 0))}durgun"
    return line


_STOP_REASON_LABELS: dict[str, str] = {
    "completed": "planlanan nesiller tamamlandı",
    "plateau": "plateau sürdü → boost merdiveni tavanında (×4) da durgunluk",
    "time_budget": "süre bütçesi doldu → kibar duruş",
    "base_generation_failed": "taban nesil başarısız → zincir kurulamadı",
}
#: ``stopped_reason`` değerlerinin Türkçe açıklamaları (CLI çıktısı).

_PROMOTION_LABELS: dict[str, str] = {
    "promoted": "şampiyon değişti",
    "held": "şampiyon korundu (tekrar-sarma)",
}
#: ``promotion.decision`` değerlerinin Türkçe açıklamaları (CLI çıktısı).


DEFAULT_EPOCH_ESTIMATE_S = 120.0
#: Tahmini süre hesabında (epoch_times.json yokken) varsayılan epok süresi.


def _estimate_chain_seconds(root: Path, n_generations: int) -> tuple[float, float]:
    """Zincir tahmini süresini (ort. epok, toplam) döndürür.

    Geçmiş ``epoch_times.json`` varsa ölçülmüş ortalama epok süresi kullanılır;
    yoksa ``DEFAULT_EPOCH_ESTIMATE_S`` varsayımı (varsayım açıkça sabittir —
    yalnız uyarı/ETA içindir, karar değildir).

    Args:
        root: Çıktı kökü (``epoch_times.json`` aranır).
        n_generations: Planlanan nesil sayısı.

    Returns:
        ``(ortalama_epok_sn, tahmini_toplam_sn)``.
    """
    times = _read_json_dict(root / EPOCH_TIMES_FILENAME)
    average = DEFAULT_EPOCH_ESTIMATE_S
    if times is not None and isinstance(times.get("epochs"), list):
        walls = [
            float(item["wall_s"])
            for item in times["epochs"]
            if isinstance(item, dict)
            and isinstance(item.get("wall_s"), (int, float))
            and not isinstance(item.get("wall_s"), bool)
            and float(item["wall_s"]) > 0
        ]
        if walls:
            average = sum(walls) / len(walls)
    return average, average * max(0, int(n_generations))


def _run_gens_w12_command(args: argparse.Namespace) -> int:
    """``run-gens --strategy w12``: yeni W12 evrim döngüsünü yürütür.

    Desteklenen bayraklar: ``--n --count --seed --root --max-minutes --resume
    --workers --cruise-speedup``; ``--layout`` yalnız ``conventional`` (ya da
    verilmez). ``--no-paired``, ``--init-from``, ``--base-fallback`` w12'de
    açık hatadır (çıkış 2); ``--no-early-stop`` yok sayılır (w12'de plateau
    erken duruşu yoktur, bilgi satırı basılır). ``--dry-run`` planı basar,
    dosya yazmaz.
    """
    from orchestrator.w12_loop import (
        CONFIRM_SEED_OFFSET_STRIDE,
        EVAL_SEED_OFFSET_STRIDE,
        PRESCREEN_SEED_OFFSET_STRIDE,
        SYNTH_SEED_OFFSET_STRIDE,
        W12_LAYOUT,
        W12_PRESCREEN_SEED_BASE,
        W12_PRESCREEN_SEED_MAX,
        W12_SEED_OFFSET_MOD,
        W12_SYNTH_SEED_BASE,
        W12_SYNTH_SEED_MAX,
        W12_SYNTH_SEED_MIN,
        confirm_seed2_for,
        confirm_seed_for,
        eval_seed_for,
        max_generations_for_seed,
        prescreen_seed_for,
        resolve_synth_workers,
        run_w12_generations,
        seed_offset_for,
    )
    from orchestrator.workers import resolve_workers

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    n = int(args.n)
    count = int(args.count)
    base_seed = int(args.seed)
    max_minutes = float(args.max_minutes)
    root = Path(args.root)
    resume = bool(getattr(args, "resume", False))
    workers_arg = getattr(args, "workers", None)
    cruise_speedup = float(getattr(args, "cruise_speedup", 1.0))
    layout = getattr(args, "layout", None)

    unsupported = []
    if bool(getattr(args, "no_paired", False)):
        unsupported.append("--no-paired")
    if getattr(args, "init_from", None):
        unsupported.append("--init-from")
    if bool(getattr(args, "base_fallback", False)):
        unsupported.append("--base-fallback")
    if unsupported:
        print(
            "Hata: w12 stratejisinde şu bayraklar desteklenmez: "
            + ", ".join(unsupported)
            + " (eski yol için --strategy legacy kullanın)"
        )
        return EXIT_ERROR
    if layout is not None and str(layout) != W12_LAYOUT:
        print(
            "Hata: w12 stratejisinde yalnız konvansiyonel aile "
            f"(--layout {W12_LAYOUT}) desteklenir; gelen: {layout!r} "
            "(diğer aileler D3 kapsamı dışı)"
        )
        return EXIT_ERROR
    if not resume:
        if base_seed < 0:
            print(f"Hata: --seed negatif olmayan tamsayı olmalı (mevcut: {base_seed})")
            return EXIT_ERROR
        seed_limit = max_generations_for_seed(base_seed)
        if n < 1 or n > seed_limit:
            print(
                f"Hata: --n 1..{seed_limit} aralığında olmalı (mevcut: {n}; "
                f"base_seed={base_seed} → ofset {seed_offset_for(base_seed)}; "
                "onay tohum bandı 5000–5999)"
            )
            return EXIT_ERROR
        if count < 1:
            print(f"Hata: --count en az 1 olmalı (mevcut: {count})")
            return EXIT_ERROR
    try:
        flight_workers = resolve_workers(workers_arg)
        synth_workers = resolve_synth_workers()
    except ValueError as exc:
        print(f"Hata: {exc}")
        return EXIT_ERROR
    early_stop_flag = bool(getattr(args, "no_early_stop", False))
    unlimited = max_minutes <= 0

    if args.dry_run:
        seed_offset = seed_offset_for(base_seed)
        eval_seeds = ", ".join(
            f"gen_{gen:03d}:{eval_seed_for(gen, base_seed)}"
            for gen in range(min(n, 6))
        )
        prescreen_seeds = ", ".join(
            f"gen_{gen:03d}:{prescreen_seed_for(gen, base_seed)}"
            for gen in range(min(n, 6))
        )
        confirm_seeds = ", ".join(
            f"gen_{gen:03d}:{confirm_seed_for(gen, base_seed)}+"
            f"{confirm_seed2_for(gen, base_seed) - confirm_seed_for(gen, base_seed)}"
            for gen in range(min(n, 6))
        )
        print("W12 evrim koşum planı (koşmaz, dosya yazmaz, olay kaydetmez)")
        print("Strateji         : w12 (score_version=w12-v1)")
        print(f"Nesil sayısı     : {n}")
        print(
            f"Nesil başına uçuş: {count} senaryo/config × 5 config (4 finalist + şampiyon)"
            " + adil taban 4×count (şampiyon gövde + aday AP)"
        )
        print(
            "Aday akışı       : 16 aday = 8 CMA-ES + 4 arşiv/elit + 4 çeşitlilik → "
            "screen → sentez (TABAN GÖVDE, nesil başına 1 sentez; adaylar aynı AP'yi "
            "paylaşır) → uçuş ön elemesi (ayrı havuz: 12 senaryo = grid 0–9 + MC 12,17) "
            "→ 4 finalist"
        )
        print(
            f"Tohum ofseti     : offset = base_seed mod {W12_SEED_OFFSET_MOD} = "
            f"{base_seed} mod {W12_SEED_OFFSET_MOD} = {seed_offset}"
        )
        print(
            f"Sentez tohumları : {W12_SYNTH_SEED_BASE} + g + "
            f"{SYNTH_SEED_OFFSET_STRIDE}·offset (= {W12_SYNTH_SEED_BASE + seed_offset * SYNTH_SEED_OFFSET_STRIDE} + g; "
            "taban gövde, nesil başına 1 sentez; adaylar aynı AP'yi paylaşır) → "
            f"{W12_SYNTH_SEED_MIN}–{W12_SYNTH_SEED_MAX} bandı"
        )
        print(
            "Ön eleme         : finalist sırası = (kaza az, temas etmeyen az, sert iniş az, "
            "12/12 full, ortak-havuz objective, aday sırası); bütçe n_ok×12 ≤ 192 uçuş/nesil"
        )
        print(
            f"Ön eleme tohumu  : prescreen_seed = {W12_PRESCREEN_SEED_BASE} + g + "
            f"{PRESCREEN_SEED_OFFSET_STRIDE}·offset "
            f"(= {W12_PRESCREEN_SEED_BASE + seed_offset * PRESCREEN_SEED_OFFSET_STRIDE} + g; "
            "ayrı havuz, eval'den bağımsız 20'lik havuzdan 12 senaryo: grid 0–9 + MC 12,17; "
            f"{W12_PRESCREEN_SEED_BASE}–{W12_PRESCREEN_SEED_MAX} bandı) "
            f"({prescreen_seeds}{' …' if n > 6 else ''})"
        )
        print(
            f"Değerlendirme    : eval_seed = 1500 + g + {EVAL_SEED_OFFSET_STRIDE}·offset "
            f"(= {1500 + seed_offset * EVAL_SEED_OFFSET_STRIDE} + g) "
            f"({eval_seeds}{' …' if n > 6 else ''})"
        )
        print(
            "Adil kıyas       : fair_incumbent = şampiyon gövde + ortak sentezli AP "
            "(taban gövde sentezi; aynı otopilot; 4×count uçuş); onayda şampiyon tarafı "
            "da şampiyon gövde + aynı AP"
        )
        print(
            "Onay havuzu      : confirm_seed = 5000 + 15g + "
            f"{CONFIRM_SEED_OFFSET_STRIDE}·offset (= {5000 + seed_offset * CONFIRM_SEED_OFFSET_STRIDE} + 15g; "
            f"+7 ikinci 250) ({confirm_seeds}{' …' if n > 6 else ''})"
        )
        if unlimited:
            print("Süre bütçesi     : sınırsız (--max-minutes 0)")
        else:
            print(f"Süre bütçesi     : {max_minutes:g} dk (nesil sınırında denetlenir)")
        print(
            f"İşçiler          : uçuş {flight_workers} · sentez seri (taban gövde, "
            f"nesil başına 1 sentez; synth_workers={synth_workers} geriye uyum, "
            "kullanılmaz; W12_SYNTH_WORKERS/EVO_WORKERS)"
        )
        print(
            "Uçuş bütçesi     : nesil başına 100 (5×20: şampiyon + 4 finalist) + "
            "adil taban 80 (4×20 fair_incumbent) + atıf 20 (airframe_only) + "
            "ön eleme ≤ 192 (n_ok×12) + onay 0/500/1000"
        )
        if early_stop_flag:
            print("Not              : w12'de plateau erken duruşu yok; --no-early-stop yok sayılır")
        if resume:
            state_file = root / W12_STATE_FILENAME
            state_note = (
                str(state_file)
                if state_file.is_file()
                else f"{state_file} (YOK — --resume hata verir)"
            )
            print(
                f"Sürdürme         : --resume açık ({state_note}); state parametreleri "
                "geçerlidir, next_generation'dan devam edilir"
            )
        print(
            "Süre kaydı       : her nesil sonunda <root>/w12_state.json (atomik) ve "
            "<root>/w12_report.json; olaylar <root>/w12_events.jsonl"
        )
        print(
            "Seçim kuralı     : w12-v1 — güvenlik kapısı (crash/hard_landing sayı "
            "tabanlı tolerans: izin=max(1, %1·n)/G≤3.0/temas≤15kt/hız takibi) → "
            "yakıt GA'sı (250 çift, belirsizse 500) → terfi"
        )
        print(
            f"Koşmak için      : python -m orchestrator.cli run-gens --strategy w12 "
            f"--n {n} --count {count} --seed {base_seed} --root {root}"
        )
        return EXIT_OK

    if early_stop_flag:
        print(
            "Not: w12 stratejisinde plateau erken duruşu yoktur; "
            "--no-early-stop yok sayıldı.",
            file=sys.stderr,
        )
    try:
        report = run_w12_generations(
            n_generations=n,
            count=count,
            base_seed=base_seed,
            max_minutes=max_minutes,
            out_root=root,
            resume=resume,
            layout=layout,
            workers=workers_arg,
            cruise_speedup=cruise_speedup,
        )
    except Exception as exc:  # noqa: BLE001 — Türkçe hata + çıkış 2
        print(f"Hata: {exc}")
        return EXIT_ERROR

    reason = str(report.get("stopped_reason", ""))
    champion = report.get("champion") if isinstance(report.get("champion"), dict) else None
    safety_rate = report.get("safety_pass_rate")
    print("W12 evrim koşumu tamamlandı (CMA-ES + taban-gövde otopilot sentezi + w12-v1 seçim)")
    print(
        f"Strateji         : {report.get('strategy', 'w12')} "
        f"(score_version={report.get('score_version', '-')})"
    )
    print(
        f"Plan / sonuç     : {report.get('n_planned')} nesil → "
        f"{report.get('completed')} tamam, {report.get('failed')} hata"
    )
    print("Nesil zinciri:")
    for record in report.get("generations", []):
        if not isinstance(record, dict):
            continue
        decision = "promoted" if record.get("promoted") else (
            "held" if record.get("status") == "ok" else "error"
        )
        champion_flight = (
            record.get("champion_flight")
            if isinstance(record.get("champion_flight"), dict)
            else {}
        )
        summary = (
            champion_flight.get("summary")
            if isinstance(champion_flight.get("summary"), dict)
            else {}
        )
        counts = record.get("counts") if isinstance(record.get("counts"), dict) else {}
        print(
            f"  gen_{int(record.get('generation', 0)):03d}: {decision} · "
            f"aday {counts.get('sampled', 0)} (sentez {counts.get('synthesized_ok', 0)}, "
            f"finalist {counts.get('finalists', 0)}, uçan {counts.get('flown', 0)}) · "
            f"şampiyon full %{100.0 * float(summary.get('full_rate', 0.0)):.1f} · "
            f"uçuş {record.get('flights', 0)} · {float(record.get('wall_s', 0.0)):.1f} sn"
        )
    if champion:
        print(
            f"Şampiyon         : gen_{int(champion.get('generation', 0)):03d} "
            f"(empty_kg={_fmt_optional_num(champion.get('empty_kg'))}, "
            f"fingerprint={str(champion.get('fingerprint', ''))[:12]})"
        )
    else:
        print("Şampiyon         : yok")
    print(f"Hata listesi     : {len(report.get('errors') or [])} hata")
    for item in report.get("errors") or []:
        print(
            f"  - gen_{int(item.get('generation', 0)):03d} [{item.get('stage')}]: "
            f"{item.get('error')}"
        )
    print(
        "Güvenlik geçen   : "
        + (
            "-"
            if safety_rate is None
            else f"%{100.0 * float(safety_rate):.1f} "
            f"({report.get('safety_finalists', {}).get('passed')}/"
            f"{report.get('safety_finalists', {}).get('total')})"
        )
    )
    print(f"Uçan farklı gövde: {report.get('distinct_airframes_flown')}")
    breakdown = (
        report.get("flight_budget_breakdown")
        if isinstance(report.get("flight_budget_breakdown"), dict)
        else {}
    )
    print(
        f"Uçuş / bütçe     : {report.get('flights_total')} / {report.get('flight_budget')} "
        f"(taban {breakdown.get('base', 0)}, "
        f"adil taban {breakdown.get('fair_incumbent', 0)}, "
        f"atıf {breakdown.get('attribution', 0)}, "
        f"ön eleme {breakdown.get('prescreen', 0)}, "
        f"onay {breakdown.get('confirm', 0)})"
    )
    print(f"Durma nedeni     : {reason}")
    print(f"Toplam süre      : {float(report.get('elapsed_s', 0.0)):.2f} sn")
    print(f"Durum dosyası    : {report.get('state_path', '-')}")
    print(f"Rapor dosyası    : {report.get('report_path', '-')}")
    print(f"Olay günlüğü     : {report.get('events_path', '-')}")
    return EXIT_ERROR if reason == "base_failed" else EXIT_OK


def _run_gens_command(args: argparse.Namespace) -> int:
    """``run-gens`` alt komutunu yürütür: çok-nesilli otomatik koşu sürücüsü.

    ``--strategy w12`` (varsayılan) yeni W12 D3 döngüsünü
    (``orchestrator.w12_loop.run_w12_generations``) çağırır; ``--strategy
    legacy`` eski W10 ``orchestrator.multigen.run_generations`` yolunu birebir
    çağırır. Legacy yolda ``--dry-run``: planı (tohumlar, bütçe, eşleştirme,
    W10 karar kuralları, init-from/cruise-speedup, uyarılar, tahmini süre)
    basar; koşmaz, dosya yazmaz. ``--max-minutes <= 0`` sınırsızdır. ``n > 50``
    + erken duruş açıkken ve tahmini süre bütçeyi aşarken uyarı stderr'e basılır.

    Args:
        args: Çözümlenmiş CLI argümanları.

    Returns:
        Süreç çıkış kodu (başarı 0, taban nesil hatası/argüman hatası 2).
    """
    from orchestrator.multigen import STOP_BASE_FAILED, run_generations

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if str(getattr(args, "strategy", "w12") or "w12") == "w12":
        return _run_gens_w12_command(args)

    n = int(args.n)
    count = int(args.count)
    base_seed = int(args.seed)
    max_minutes = float(args.max_minutes)
    root = Path(args.root)
    early_stop = not bool(getattr(args, "no_early_stop", False))
    base_use_twin = not bool(getattr(args, "base_fallback", False))
    paired = not bool(getattr(args, "no_paired", False))
    resume = bool(getattr(args, "resume", False))
    init_from = getattr(args, "init_from", None)
    cruise_speedup = float(getattr(args, "cruise_speedup", 1.0))
    layout = getattr(args, "layout", None)
    if layout is not None:
        # W11: bilinmeyen layout dry-run'da da açık hata (çıkış 2).
        try:
            from airframe.families import FAMILIES
        except ImportError as exc:
            print(f"Hata: aile modülü (airframe.families) yüklenemedi: {exc}")
            return EXIT_ERROR
        if layout not in FAMILIES:
            known = ", ".join(sorted(str(name) for name in FAMILIES))
            print(f"Hata: bilinmeyen layout: {layout!r}; geçerli aileler: {known}")
            return EXIT_ERROR
    unlimited = max_minutes <= 0
    estimate_avg, estimate_total = _estimate_chain_seconds(root, n)
    early_stop_warning = (
        n > 50 and early_stop
    )
    budget_warning = (not unlimited) and estimate_total > max_minutes * 60.0

    if args.dry_run:
        from metrics.engine import PLATEAU_THRESHOLD_PCT, PLATEAU_WINDOW

        seeds = ", ".join(f"gen_{gen:03d}:{base_seed + gen}" for gen in range(n))
        print("Çok-nesilli koşum planı (koşmaz, dosya yazmaz, olay kaydetmez)")
        print(f"Nesil sayısı     : {n}")
        print(f"Nesil başına uçuş: {count}")
        print(
            f"Tohumlar         : {seeds} (taban {base_seed}; nesil g → seed+g; "
            "eşleştirilmiş şampiyon aynı tohumu kullanır)"
        )
        if unlimited:
            print("Süre bütçesi     : sınırsız (--max-minutes 0)")
        else:
            print(
                f"Süre bütçesi     : {max_minutes:g} dk (yumuşak; nesil ortasında kesilmez)"
            )
        print(
            f"Twin modu        : gen_000 {'twin-real' if base_use_twin else 'fallback'} · "
            f"evrilmiş nesiller twin-real · erken duruş {'açık' if early_stop else 'kapalı'}"
        )
        print(
            "Eşleştirilmiş değ.: "
            + (
                "açık — her evrim turunda şampiyon adayla AYNI havuzda "
                "(aynı seed/count, twin-real, slim: telemetri/snapshot yok) "
                "<root>/incumbent_eval altında yeniden koşulur (CRN)"
                if paired
                else "kapalı (--no-paired) — şampiyonun kendi son ölçümüyle kıyaslanır"
            )
        )
        print(
            f"SEYIR hız çarpanı: ×{cruise_speedup:g} "
            "(run_generation/evolve_generation çağrılarına geçirilir)"
        )
        if init_from:
            print(
                f"Sıcak başlangıç  : {init_from} — gen_000 taban koşusu atlanır, "
                "şampiyon bu snapshot tanımıdır, ilk evrim gen_001"
            )
        if layout is not None:
            if init_from:
                print(
                    f"Aile (layout)    : {layout} — --init-from verildi: init_from "
                    "kazanır, layout yalnız rapor/olay alanında kalır"
                )
            else:
                print(
                    f"Aile (layout)    : {layout} — gen_000 tabanı "
                    f"family_definition({layout!r}, generation=0) tanımıyla koşar"
                )
        if resume:
            state_file = root / RUN_STATE_FILENAME
            state_note = (
                str(state_file)
                if state_file.is_file()
                else f"{state_file} (YOK — --resume hata verir)"
            )
            print(
                f"Sürdürme         : --resume açık ({state_note}); state parametreleri "
                "geçerlidir, next_generation'dan devam edilir"
            )
        print(
            "Süre kaydı       : her nesil sonunda <root>/epoch_times.json, "
            "<root>/progress.json ve <root>/run_generations_report.json artımlı; "
            "<root>/run_state.json (atomik) resume içindir"
        )
        print(
            f"Plateau kuralı   : son {PLATEAU_WINDOW} turda şampiyon bileşik "
            f"skoru net iyileşme < %{PLATEAU_THRESHOLD_PCT:g} → A7 boost "
            "merdiveni (×2/×3/×4); ×4 tavanında da durgunsa dur "
            "(plan.md §2 karar 17)"
        )
        print(
            "Şampiyon kuralı  : bileşik skor (tam ×1.0 + yarı ×0.25 + G cezası ×0.20 "
            "[yalnız G>3; iniş p90: 2. en yüksek max_g_land] + tailstrike ×0.10) "
            "/ 1.55 sabit payda; aday farkı margin > z·SE (z=1.645) ise yükselir"
        )
        print(
            "Gri bölge onayı  : 0 < margin ≤ z·SE → 2 ek bağımsız onay havuzu "
            "(seed+1000, seed+2000; birleşik fark/SE) — hâlâ belirsizse HOLD"
        )
        print(
            "Güvenlik vetoları: hard_landing artışı, crash artışı, iniş G p90 > 3.0, "
            "tam başarı düşüşü → HOLD; PROMOTE sonrası sabit havuzda audit_score"
        )
        print(
            "Tekrar tespiti   : aynı şampiyona karşı aynı aday tanımı (kanonik "
            "sha256) ya da aynı gövde (aircraft_fp) yeniden eşleştirilmiş uçuş "
            "yapmadan held kaydedilir"
        )
        print(
            f"Tahmini süre     : {estimate_total:.0f} sn (~{estimate_total / 60.0:.1f} dk; "
            f"{estimate_avg:.0f} sn/nesil)"
        )
        if early_stop_warning:
            print(
                f"Uyarı            : n={n} > 50 ve erken duruş açık — erken duruş "
                "plateau'da kesebilir; --no-early-stop önerilir"
            )
        if budget_warning:
            print(
                f"Uyarı            : tahmini süre ~{estimate_total / 60.0:.1f} dk, "
                f"--max-minutes {max_minutes:g} dk bütçesini aşıyor; zincir süre "
                "bütçesiyle erken kesilebilir (sınırsız için --max-minutes 0)"
            )
        print(
            f"Koşmak için      : python -m orchestrator.cli run-gens "
            f"--n {n} --count {count} --seed {base_seed}"
        )
        return EXIT_OK

    if early_stop_warning:
        print(
            f"Uyarı: n={n} > 50 ve erken duruş açık — erken duruş plateau'da "
            "kesebilir; --no-early-stop önerilir.",
            file=sys.stderr,
        )
    if budget_warning:
        print(
            f"Uyarı: tahmini süre ~{estimate_total / 60.0:.1f} dk, --max-minutes "
            f"{max_minutes:g} dk bütçesini aşıyor; zincir süre bütçesiyle erken "
            "kesilebilir (sınırsız için --max-minutes 0).",
            file=sys.stderr,
        )

    if not resume and not init_from and (
        (root / STATE_FILENAME).is_file() or (root / "artifacts" / "gen0_run").exists()
    ):
        print(
            "Uyarı: bu kökte önceki bir koşum var (gen_state.json ya da "
            "artifacts/gen0_run); run-gens her çağrıda gen_000'dan başlar ve mevcut "
            "genN_run paketlerinin üzerine yazar. Kaldığı yerden sürmek için "
            "--resume kullanın (run_state.json gerekir); yeni zincir için ayrı bir "
            "--root kullanın.",
            file=sys.stderr,
        )

    try:
        report = run_generations(
            n_generations=n,
            count=count,
            base_seed=base_seed,
            max_minutes=max_minutes,
            out_root=root,
            early_stop=early_stop,
            base_use_twin=base_use_twin,
            paired=paired,
            resume=resume,
            init_from=init_from,
            cruise_speedup=cruise_speedup,
            layout=layout,
            workers=getattr(args, "workers", None),
        )
    except Exception as exc:  # noqa: BLE001 — Türkçe hata + çıkış 2 (olay yazıldı)
        print(f"Hata: {exc}")
        return EXIT_ERROR

    verdict = report["plateau"]
    print("Çok-nesilli koşum tamamlandı (plan.md §8 gece koşusu sürücüsü)")
    print(
        f"Plan / sonuç     : {report['n_planned']} nesil → "
        f"{report['completed']} tamam, {report['failed']} hata"
    )
    if report.get("init_from"):
        print(f"Başlangıç paketi : {report['init_from']} (gen_000 atlandı)")
    if report.get("layout"):
        print(f"Aile (layout)    : {report['layout']}")
    speedup = report.get("cruise_speedup")
    if isinstance(speedup, (int, float)) and float(speedup) != 1.0:
        print(f"SEYIR hız çarpanı: ×{float(speedup):g}")
    if "paired" in report:
        print(
            "Eşleştirilmiş değ.: "
            + (
                "açık (şampiyon her turda adayla aynı havuzda koşuldu)"
                if report.get("paired")
                else "kapalı (--no-paired)"
            )
        )
    print("Nesil zinciri:")
    for record in report["generations"]:
        print(f"  {_chain_row(record)}")
    champion = report.get("champion")
    if isinstance(champion, dict):
        print(
            f"Şampiyon        : gen_{int(champion['generation']):03d} "
            f"(skor {float(champion['score']):.4f})"
        )
    else:
        print("Şampiyon        : yok (taban nesil başarısız)")
    if report["errors"]:
        print(f"Hata listesi     : {report['failed']} hata")
        for item in report["errors"]:
            print(f"  - gen_{int(item['generation']):03d}: {item['error']}")
    else:
        print("Hata listesi     : yok")
    print(f"Plateau kararı   : {verdict['status']} — {verdict['note']}")
    reason = str(report["stopped_reason"])
    print(f"Durma nedeni     : {reason} ({_STOP_REASON_LABELS.get(reason, '-')})")
    budget_text = "sınırsız" if unlimited else f"{max_minutes:g} dk"
    print(f"Toplam süre      : {report['wall_s']:.2f} sn (bütçe: {budget_text})")
    epochs = report.get("epoch_times") or []
    if epochs:
        print(
            "Nesil süreleri   : "
            + " · ".join(
                f"gen_{int(item['generation']):03d} {float(item['wall_s']):.1f}sn"
                for item in epochs
            )
        )
        print(f"Süre kaydı       : {report.get('epoch_times_path', '-')}")
    if report.get("state_path"):
        print(f"Durum dosyası    : {report['state_path']}")
    print(f"Rapor dosyası    : {report.get('report_path', '-')}")
    print(f"Olay günlüğü     : {report['events_path']}")
    return EXIT_ERROR if reason == STOP_BASE_FAILED else EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """CLI giriş noktası; süreç çıkış kodunu döndürür.

    Args:
        argv: Komut satırı bağımsız değişkenleri; ``None`` ise
            ``sys.argv`` kullanılır (argparse davranışı).

    Returns:
        0: Başarı. 2: Bilinen hata (kullanımdan kalkan ``run`` komutu, plan
        doğrulama ihlali, mini-nesil koşum hatası, çok-nesilli koşumda taban
        nesil hatası). Tanınmayan argümanlarda argparse kendisi 2 ile çıkar.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        return _print_status(Path(args.root))
    if args.command == "plan-gen0":
        return _plan_gen0_command(args)
    if args.command == "run-gen0":
        return _run_gen0_command(args)
    if args.command == "run-gens":
        return _run_gens_command(args)
    return _run_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
