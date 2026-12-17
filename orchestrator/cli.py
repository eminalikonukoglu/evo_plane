"""A1 — Orkestratör komut satırı arayüzü (plan.md §3, §4, §14.1).

Kullanım (depo kökünden)::

    python -m orchestrator.cli status
    python -m orchestrator.cli run --config config.json --gens 20

``run`` alt komutu Faz 0 iskeletinde bilinçli olarak bir susturucudur
(stub): yapılandırma yüklenip doğrulanır, ardından gerçek nesil döngüsü
çağrılır. Döngü gövdesi Faz 1'de etkinleşir (plan.md §11 yol haritası).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from orchestrator.config import OrchestratorConfig
from orchestrator.state import GenState

EXIT_OK = 0
EXIT_ERROR = 2

STATE_FILENAME = "gen_state.json"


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
    return _run_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
