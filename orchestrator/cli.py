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
kalbi (plan.md §8): gen_000 taban koşumu → döngüde evrim turu → şampiyon
seçim kararı (A5: bileşik skor, ``promoted``/``held``; W9-B3: aday ve
şampiyon aynı havuzda/CRN eşleştirilir, sağlam G üst-2 ortalaması kullanılır,
tekrar tanımlar eşleştirilmiş uçuş yapmadan ``held`` + ``duplicate_of``
kaydedilir) → defter + plateau denetimi (şampiyon zinciri üzerinden); plateau
(3 turda şampiyon skorunda <%0.05 pp net iyileşme) veya süre bütçesinde erken
durur, tekil nesil hatalarında zinciri şampiyon paketten sürdürür.
``--no-paired`` eşleştirilmiş değerlendirmeyi kapatır (varsayılan açık).
``--dry-run`` koşulacak zincirin planını (eşleştirme durumu + skor formülü
dâhil) basar. Her çağrı gen_000'dan başlar; kökte önceki koşum
(``gen_state.json`` ya da ``artifacts/gen0_run``) varsa üzerine yazma uyarısı
basılır — kaldığı yerden sürdürme (``--resume``) multigen durum saklamadığı
için ertelendi (G13).
"""

from __future__ import annotations

import argparse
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
            "sınır — nesil ortasında kesilmez)."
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
        "--root",
        default=".",
        help="Çıktı kökü; artifacts/genN_run/ ve olay günlüğü bunun altına yazılır.",
    )
    return parser


def _display(value: str) -> str:
    """Boş durum alanlarını okunur kısa çizgiyle gösterir."""
    return value if value else "-"


def _print_status(root: Path) -> int:
    """``gen_state.json`` varsa özetini yazdırır; yoksa sessiz durum yazar.

    Args:
        root: ``gen_state.json`` dosyasının arandığı kök dizin.

    Returns:
        Süreç çıkış kodu (her zaman ``EXIT_OK``).
    """
    state_path = root / STATE_FILENAME
    if not state_path.is_file():
        print("Henüz koşum yok (Gen 0 bekleniyor)")
        return EXIT_OK
    state = GenState.load(state_path)
    print(f"Durum dosyası      : {state_path}")
    print(f"Nesil              : {state.generation}")
    print(f"Faz                : {state.phase}")
    print(f"Şampiyon uçak      : {_display(state.champion_aircraft_id)}")
    print(f"Şampiyon otopilot  : {_display(state.champion_autopilot)}")
    print(f"Başlangıç (UTC)    : {_display(state.started_utc)}")
    print(f"Son güncelleme(UTC): {_display(state.updated_utc)}")
    return EXIT_OK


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
    from scenarios.mission import gen_mission_scenarios

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.evolve:
        return _evolve_command(args)

    count = int(args.count)
    seed = int(args.seed)
    plan = build_plan({"scenario_pool_size": count, "workers": min(count, 5)})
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


def _run_gens_command(args: argparse.Namespace) -> int:
    """``run-gens`` alt komutunu yürütür: çok-nesilli otomatik koşu sürücüsü.

    ``--dry-run``: koşulacak zincirin planını (nesil tohumları, plateau
    kuralı, süre bütçesi) basar; koşmaz, dosya yazmaz, olay kaydetmez.
    Gerçek modda ``orchestrator.multigen.run_generations`` çağrılır: gen_000
    taban koşumu, ardından her nesilde evrim turu + şampiyon seçim kararı
    (A5 kuralı) + defter + plateau kararı (şampiyon zinciri üzerinden);
    plateau kararında A7 boost merdiveni devreye girer ve yalnız tavan
    adımdan (×4) sonra da durgunluk sürerse — ya da süre bütçesi dolarsa —
    erken duruş olur; tekil nesil hatalarında zincir şampiyon paketten
    sürdürülür. Çıkış kodu: taban nesil patlarsa 2 (zincir kurulamaz), aksi
    halde 0 — nesil hataları raporda listelenir; sürücü görevini yine de
    tamamlamıştır.

    Kökte önceki bir koşumun izi (``gen_state.json`` ya da
    ``artifacts/gen0_run``) varsa, her çağrının gen_000'dan başlayıp mevcut
    paketlerin üzerine yazacağına dair Türkçe bir uyarı stderr'e basılır;
    ``--resume`` ertelendi (``orchestrator.multigen`` durum saklamıyor).

    Args:
        args: Çözümlenmiş CLI argümanları (``--n``, ``--count``, ``--seed``,
            ``--max-minutes``, ``--dry-run``, ``--root``).

    Returns:
        Süreç çıkış kodu (başarı 0, taban nesil hatası/argüman hatası 2).
    """
    from orchestrator.multigen import STOP_BASE_FAILED, run_generations

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    n = int(args.n)
    count = int(args.count)
    base_seed = int(args.seed)
    max_minutes = float(args.max_minutes)
    root = Path(args.root)
    early_stop = not bool(getattr(args, "no_early_stop", False))
    base_use_twin = not bool(getattr(args, "base_fallback", False))
    paired = not bool(getattr(args, "no_paired", False))

    if args.dry_run:
        from metrics.engine import PLATEAU_THRESHOLD_PCT, PLATEAU_WINDOW
        from orchestrator.selection import ROBUST_G_TOP_N

        seeds = ", ".join(f"gen_{gen:03d}:{base_seed + gen}" for gen in range(n))
        print("Çok-nesilli koşum planı (koşmaz, dosya yazmaz, olay kaydetmez)")
        print(f"Nesil sayısı     : {n}")
        print(f"Nesil başına uçuş: {count}")
        print(
            f"Tohumlar         : {seeds} (taban {base_seed}; nesil g → seed+g; "
            "eşleştirilmiş şampiyon aynı tohumu kullanır)"
        )
        print(f"Süre bütçesi     : {max_minutes:g} dk (yumuşak; nesil ortasında kesilmez)")
        print(
            f"Twin modu        : gen_000 {'twin-real' if base_use_twin else 'fallback'} · "
            f"evrilmiş nesiller twin-real · erken duruş {'açık' if early_stop else 'kapalı'}"
        )
        print(
            "Eşleştirilmiş değ.: "
            + (
                "açık — her evrim turunda şampiyon adayla AYNI havuzda "
                "(aynı seed/count, twin-real) <root>/incumbent_eval altında "
                "yeniden koşulur (CRN)"
                if paired
                else "kapalı (--no-paired) — şampiyonun kendi son ölçümüyle kıyaslanır"
            )
        )
        print(
            "Süre kaydı       : her nesil sonunda <root>/epoch_times.json güncellenir "
            "(epochs[].wall_s); zincir sonunda <root>/run_generations_report.json"
        )
        print(
            f"Plateau kuralı   : son {PLATEAU_WINDOW} turda şampiyon bileşik "
            f"skoru net iyileşme < %{PLATEAU_THRESHOLD_PCT:g} → A7 boost "
            f"merdiveni (×2/×3/×4); ×4 tavanında da durgunsa dur "
            f"(plan.md §2 karar 17)"
        )
        print(
            "Şampiyon kuralı  : bileşik skor (tam ×1.0 + yarı ×0.5 + G ters "
            f"×0.2 [sağlam G: üst-{ROBUST_G_TOP_N} ort., yoksa p99] + tailstrike "
            "cezası ×0.2 yalnız oran > 0 iken); aday şampiyonu %0.01 pp aşarsa "
            "yükselir (eşleştirilmiş skorlar), aşamazsa şampiyon tanımından "
            "tekrar türetilir (plan A5 maddesi)"
        )
        print(
            "Tekrar tespiti   : aynı şampiyona karşı aynı aday tanımı (kanonik "
            "sha256) yeniden eşleştirilmiş uçuş yapmadan held kaydedilir"
        )
        print(
            f"Koşmak için      : python -m orchestrator.cli run-gens "
            f"--n {n} --count {count} --seed {base_seed}"
        )
        return EXIT_OK

    if (root / STATE_FILENAME).is_file() or (root / "artifacts" / "gen0_run").exists():
        print(
            "Uyarı: bu kökte önceki bir koşum var (gen_state.json ya da "
            "artifacts/gen0_run); run-gens her çağrıda gen_000'dan başlar ve mevcut "
            "genN_run paketlerinin üzerine yazar. --resume ertelendi (multigen durum "
            "saklamıyor, state gerektiriyor). Yeni zincir için ayrı bir --root kullanın.",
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
    print(f"Toplam süre      : {report['wall_s']:.2f} sn (bütçe: {max_minutes:g} dk)")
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
