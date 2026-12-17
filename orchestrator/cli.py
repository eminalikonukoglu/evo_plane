"""A1 — Orkestratör komut satırı arayüzü (plan.md §3, §4, §14.1).

Kullanım (depo kökünden)::

    python -m orchestrator.cli status
    python -m orchestrator.cli run --config config.json --gens 20
    python -m orchestrator.cli plan-gen0 --dry-run

``run`` alt komutu Faz 0 iskeletinde bilinçli olarak bir susturucudur
(stub): yapılandırma yüklenip doğrulanır, ardından gerçek nesil döngüsü
çağrılır. Döngü gövdesi Faz 1'de etkinleşir (plan.md §11 yol haritası).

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
(gövde) ve A5 (otopilot) uygulayıcılarına gider, evrilmiş tanım/otopilotla
``gen_001`` GERÇEK koşulur (twin real mod) ve gen_000↔gen_001 defter/fark
özeti yazılır. ``--dry-run`` bu turun önizlemesini basar.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from orchestrator.config import OrchestratorConfig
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
        "run", help="Nesil döngüsünü başlatır (Faz 1'de etkinleşir)."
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
            "aksiyonlarını A2/A5 uygulayıcılarına uygulayarak gen_001 "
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


def run_generation_loop(config: OrchestratorConfig) -> None:
    """Nesil döngüsünü çalıştırır (Faz 0 iskeletinde stub).

    plan.md §4'teki nesil akışını (designing → scenario_pool → tier1 →
    tier2 → rca → snapshot) sırayla yönetmesi beklenir; uygulama
    Faz 1'de etkinleşir (plan.md §11).

    Args:
        config: Doğrulanmış orkestratör yapılandırması.

    Raises:
        NotImplementedError: Faz 1'e kadar bilinçli olarak yükseltilir.
    """
    raise NotImplementedError("Faz 1'de etkinleşir")


def _run_command(args: argparse.Namespace) -> int:
    """``run`` alt komutunu yürütür: yükle, doğrula, stub döngüyü çağır.

    Args:
        args: Çözümlenmiş CLI argümanları.

    Returns:
        Süreç çıkış kodu (başarı 0, bilinen hata 2).
    """
    config_path = Path(args.config)
    try:
        config = OrchestratorConfig.load(config_path)
    except FileNotFoundError as exc:
        print(f"Hata: {exc}")
        return EXIT_ERROR
    except json.JSONDecodeError as exc:
        print(f"Hata: Yapılandırma dosyası bozuk JSON içeriyor: {config_path} ({exc})")
        return EXIT_ERROR

    if args.gens is not None:
        config.generations = args.gens
    if args.root:
        config.root = Path(args.root)

    issues = config.validate()
    if issues:
        print("Yapılandırma geçersiz; şu ihlaller bulundu:")
        for issue in issues:
            print(f"  - {issue}")
        return EXIT_ERROR

    print(
        "Yapılandırma yüklendi ve doğrulandı: "
        f"generations={config.generations}, "
        f"tier1_scenarios={config.tier1_scenarios}, "
        f"tier2_validations={config.tier2_validations}, "
        f"root={config.root}"
    )
    try:
        run_generation_loop(config)
    except NotImplementedError as exc:
        print(f"Koşum henüz uygulanmadı ({exc}).")
        return EXIT_ERROR
    return EXIT_OK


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
    from orchestrator.run0 import GEN0_RUN_DIRNAME, evolve_generation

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


def main(argv: list[str] | None = None) -> int:
    """CLI giriş noktası; süreç çıkış kodunu döndürür.

    Args:
        argv: Komut satırı bağımsız değişkenleri; ``None`` ise
            ``sys.argv`` kullanılır (argparse davranışı).

    Returns:
        0: Başarı. 2: Bilinen hata (eksik/bozuk config, doğrulama ihlali,
        uygulanmamış koşum, mini-nesil koşum hatası). Tanınmayan
        argümanlarda argparse kendisi 2 ile çıkar.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        return _print_status(Path(args.root))
    if args.command == "plan-gen0":
        return _plan_gen0_command(args)
    if args.command == "run-gen0":
        return _run_gen0_command(args)
    return _run_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
