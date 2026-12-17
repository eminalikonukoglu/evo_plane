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
"""

from __future__ import annotations

import argparse
import json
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


def main(argv: list[str] | None = None) -> int:
    """CLI giriş noktası; süreç çıkış kodunu döndürür.

    Args:
        argv: Komut satırı bağımsız değişkenleri; ``None`` ise
            ``sys.argv`` kullanılır (argparse davranışı).

    Returns:
        0: Başarı. 2: Bilinen hata (eksik/bozuk config, doğrulama ihlali,
        uygulanmamış koşum). Tanınmayan argümanlarda argparse kendisi
        2 ile çıkar.
    """
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        return _print_status(Path(args.root))
    if args.command == "plan-gen0":
        return _plan_gen0_command(args)
    return _run_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
