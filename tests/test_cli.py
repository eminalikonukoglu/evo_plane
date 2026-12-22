"""CLI testleri (A10 QA & Entegrasyon — W4 plan §2f).

İki komut satırı arayüzünün sözleşmesi pelenir:

* ``orchestrator.cli`` (A1): alt komut çözümlemesinin TAM izi (status/run/
  plan-gen0/run-gen0/run-gens; tüm bayraklar + varsayılanlar), bilinmeyen
  komutta argparse çıkış kodu 2, ``--help`` duman çıktısı ve
  ``status``'ün "koşum yok" yolu (``gen_state.json`` yoksa Türkçe satır).
* ``timelapse.build`` (A9 arayüzü): ``--from-run`` ``action="append"``
  davranışı — bayrak birden çok kez verilebilir, kökler listede toplanır
  (W3 çok-nesil birleşim sözleşmesi; koşum YAPILMAZ, yalnız çözümleme).

Not: koşum üreten yollar (run-gen0/run-gens gerçek modu) burada koşulmaz;
ağır katmanlar test_multigen/test_run0/test_evolve_generation kapsamındadır.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from orchestrator import cli
from orchestrator.state import GenState
from timelapse import build as timelapse_build

# ------------------------------------------------------ orchestrator.cli parser


def test_parser_traces_every_subcommand() -> None:
    """Tüm alt komutlar çözümlenir: bayrak hedefleri + varsayılanlar tam."""
    parser = cli._build_parser()

    status = parser.parse_args(["status", "--root", "R"])
    assert status.command == "status" and status.root == "R"

    run_args = parser.parse_args(["run", "--config", "c.json", "--gens", "7", "--root", "R"])
    assert run_args.command == "run"
    assert run_args.config == "c.json" and run_args.gens == 7 and run_args.root == "R"

    plan = parser.parse_args(
        ["plan-gen0", "--pool", "40", "--tier1", "500", "--tier2", "20",
         "--dry-run", "--root", "R"]
    )
    assert plan.command == "plan-gen0"
    assert (plan.pool, plan.tier1, plan.tier2) == (40, 500, 20)
    assert plan.dry_run is True and plan.root == "R"

    run0_args = parser.parse_args(
        ["run-gen0", "--count", "5", "--seed", "9", "--evolve", "--dry-run", "--root", "R"]
    )
    assert run0_args.command == "run-gen0"
    assert (run0_args.count, run0_args.seed) == (5, 9)
    assert run0_args.evolve is True and run0_args.dry_run is True and run0_args.root == "R"

    gens = parser.parse_args(
        ["run-gens", "--n", "5", "--count", "20", "--seed", "43",
         "--max-minutes", "15.5", "--root", "R"]
    )
    assert gens.command == "run-gens"
    assert (gens.n, gens.count, gens.seed, gens.max_minutes) == (5, 20, 43, 15.5)

    # Varsayılanlar: count=3, seed=42/43, n=2, bütçe 30 dk, root="."
    bare_gens = parser.parse_args(["run-gens"])
    assert (bare_gens.n, bare_gens.count, bare_gens.seed) == (2, 3, 43)
    assert bare_gens.max_minutes == 30.0 and bare_gens.dry_run is False
    assert bare_gens.root == "."
    assert bare_gens.no_early_stop is False and bare_gens.base_fallback is False
    assert bare_gens.no_paired is False  # W9-B3: eşleştirilmiş değerlendirme varsayılan açık
    unpaired = parser.parse_args(["run-gens", "--no-paired"])
    assert unpaired.no_paired is True
    bare_run0 = parser.parse_args(["run-gen0"])
    assert (bare_run0.count, bare_run0.seed, bare_run0.evolve) == (3, 42, False)


def test_unknown_command_and_missing_command_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    """Bilinmeyen komut / komutsuz çağrı: argparse çıkış kodu 2 + mesaj stderr."""
    with pytest.raises(SystemExit) as info:
        cli.main(["yok-boyle-komut"])
    assert info.value.code == cli.EXIT_ERROR == 2
    assert "yok-boyle-komut" in capsys.readouterr().err

    with pytest.raises(SystemExit) as info:
        cli.main([])
    assert info.value.code == 2


def test_help_smoke_lists_all_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    """``--help`` çıkış kodu 0; tüm alt komut adları ve ``--version`` görünür."""
    with pytest.raises(SystemExit) as info:
        cli.main(["--help"])
    assert info.value.code == 0
    out = capsys.readouterr().out
    for subcommand in ("status", "run", "plan-gen0", "run-gen0", "run-gens"):
        assert subcommand in out, f"--help çıktısında {subcommand} yok"
    assert "--version" in out


def test_version_flag_uses_package_metadata(capsys: pytest.CaptureFixture[str]) -> None:
    """``--version`` çıkış 0; sürüm ``orchestrator.__version__`` (paket metaverisi)."""
    import orchestrator

    with pytest.raises(SystemExit) as info:
        cli.main(["--version"])
    assert info.value.code == 0
    out = capsys.readouterr().out
    assert orchestrator.__version__ in out
    assert orchestrator.__version__ != "0.1.0"


def test_run_command_redirects_to_run_gens(capsys: pytest.CaptureFixture[str]) -> None:
    """Kullanımdan kalkan ``run``: run-gens yönlendirmesi + çıkış 2 (config okunmaz)."""
    code = cli.main(["run", "--config", "olmayan-config.json"])

    out = capsys.readouterr().out
    assert code == cli.EXIT_ERROR == 2
    assert "Hata: 'run' kullanımdan kalktı; 'run-gens' kullanın" in out
    assert "python -m orchestrator.cli run-gens --n 2 --count 3" in out
    assert "Faz 1" not in out


def test_run_gens_warns_when_previous_state_exists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Kökte önceki koşum varsa (gen_state.json) gen_000 uyarısı stderr'e basılır."""
    from orchestrator import multigen

    calls: list[dict[str, object]] = []

    def fake_run_generations(**kwargs: object) -> dict[str, object]:
        calls.append(kwargs)
        return {
            "n_planned": 1,
            "completed": 1,
            "failed": 0,
            "generations": [],
            "champion": None,
            "errors": [],
            "plateau": {"status": "insufficient", "note": "yetersiz veri"},
            "stopped_reason": "completed",
            "wall_s": 0.1,
            "events_path": str(tmp_path / "artifacts" / "gen_events.jsonl"),
        }

    monkeypatch.setattr(multigen, "run_generations", fake_run_generations)
    (tmp_path / cli.STATE_FILENAME).write_text("{}", encoding="utf-8")

    code = cli.main(["run-gens", "--n", "1", "--count", "1", "--root", str(tmp_path)])

    captured = capsys.readouterr()
    assert code == cli.EXIT_OK
    assert "Uyarı:" in captured.err
    assert "--resume" in captured.err and "gen_000" in captured.err
    assert calls and calls[0]["n_generations"] == 1

    # Temiz kökte uyarı yok
    clean_root = tmp_path / "temiz"
    clean_root.mkdir()
    code2 = cli.main(["run-gens", "--n", "1", "--count", "1", "--root", str(clean_root)])
    captured2 = capsys.readouterr()
    assert code2 == cli.EXIT_OK
    assert "Uyarı:" not in captured2.err


def test_run_gens_passes_early_stop_and_base_twin_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``--no-early-stop`` ve ``--base-fallback`` run_generations'a aktarılır; süreler basılır."""
    from orchestrator import multigen

    calls: list[dict[str, object]] = []

    def fake_run_generations(**kwargs: object) -> dict[str, object]:
        calls.append(kwargs)
        return {
            "n_planned": 2,
            "completed": 2,
            "failed": 0,
            "paired": bool(kwargs.get("paired", True)),
            "generations": [
                {
                    "generation": 1,
                    "status": "ok",
                    "seed": 102,
                    "success_rate": 1.0,
                    "max_g_p99": 3.586,
                    "max_g_robust": 2.6,
                    "score": 0.519294,
                    "wall_s": 5.1,
                    "actions_applied": 4,
                    "actions_skipped": 1,
                    "promotion": {
                        "decision": "promoted",
                        "candidate_score": 0.519294,
                        "incumbent_score": 0.505294,
                        "paired": True,
                        "incumbent_seed": 102,
                    },
                }
            ],
            "champion": None,
            "errors": [],
            "plateau": {"status": "plateau", "note": "durgun"},
            "stopped_reason": "completed",
            "wall_s": 12.5,
            "events_path": str(tmp_path / "artifacts" / "gen_events.jsonl"),
            "epoch_times": [
                {"generation": 0, "wall_s": 6.2},
                {"generation": 1, "wall_s": 5.9},
            ],
            "epoch_times_path": str(tmp_path / "epoch_times.json"),
            "report_path": str(tmp_path / "run_generations_report.json"),
        }

    monkeypatch.setattr(multigen, "run_generations", fake_run_generations)

    code = cli.main(
        [
            "run-gens", "--n", "2", "--count", "1", "--root", str(tmp_path),
            "--no-early-stop", "--base-fallback",
        ]
    )

    out = capsys.readouterr().out
    assert code == cli.EXIT_OK
    assert calls and calls[0]["early_stop"] is False
    assert calls[0]["base_use_twin"] is False
    assert calls[0]["paired"] is True  # varsayılan: eşleştirilmiş açık
    assert "Nesil süreleri   : gen_000 6.2sn · gen_001 5.9sn" in out
    assert str(tmp_path / "epoch_times.json") in out
    assert str(tmp_path / "run_generations_report.json") in out
    # Özet çıktısı eşleştirilmiş skorları + sağlam G'yi gösterir.
    assert "Eşleştirilmiş değ.: açık" in out
    assert "g_robust=2.600" in out
    assert "(eşleştirilmiş)" in out
    assert "aday 0.5193 vs şampiyon 0.5053" in out

    # Bayraksız varsayılan: early_stop=True, base_use_twin=True, paired=True
    code2 = cli.main(["run-gens", "--n", "2", "--count", "1", "--root", str(tmp_path)])
    assert code2 == cli.EXIT_OK
    assert calls[1]["early_stop"] is True and calls[1]["base_use_twin"] is True
    assert calls[1]["paired"] is True

    # --no-paired: run_generations'a paired=False geçer; özet kapalıyı basar.
    code4 = cli.main(
        ["run-gens", "--n", "2", "--count", "1", "--root", str(tmp_path), "--no-paired"]
    )
    out4 = capsys.readouterr().out
    assert code4 == cli.EXIT_OK
    assert calls[2]["paired"] is False
    assert "Eşleştirilmiş değ.: kapalı (--no-paired)" in out4

    # Kuru koşum bayrakları ve W9-B3 kurallarını gösterir
    code3 = cli.main(
        ["run-gens", "--n", "3", "--dry-run", "--no-early-stop", "--base-fallback"]
    )
    dry_out = capsys.readouterr().out
    assert code3 == cli.EXIT_OK
    assert "Twin modu        : gen_000 fallback" in dry_out
    assert "erken duruş kapalı" in dry_out
    assert "Eşleştirilmiş değ.: açık" in dry_out
    assert "×0.2" in dry_out and "üst-2 ort." in dry_out
    assert "Tekrar tespiti" in dry_out

    code5 = cli.main(["run-gens", "--n", "2", "--dry-run", "--no-paired"])
    dry_out2 = capsys.readouterr().out
    assert code5 == cli.EXIT_OK
    assert "Eşleştirilmiş değ.: kapalı (--no-paired)" in dry_out2


def test_status_without_state_prints_no_run_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``gen_state.json`` yoksa 'Henüz koşum yok' yazılır ve çıkış 0'dır."""
    empty_root = tmp_path / "bos"
    empty_root.mkdir()

    code = cli.main(["status", "--root", str(empty_root)])

    assert code == cli.EXIT_OK == 0
    assert "Henüz koşum yok" in capsys.readouterr().out


def test_status_with_state_file_prints_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Mevcut ``gen_state.json``: nesil/faz/şampiyon alanları yazılır."""
    state = GenState(
        generation=2,
        phase="snapshot",
        champion_aircraft_id="jet_f16class_g001",
        champion_autopilot="gen001-evolved",
    )
    state_path = tmp_path / cli.STATE_FILENAME
    state.save(state_path)

    code = cli.main(["status", "--root", str(tmp_path)])

    out = capsys.readouterr().out
    assert code == cli.EXIT_OK
    assert "gen_002" in out or "2" in out
    assert "snapshot" in out
    assert "jet_f16class_g001" in out and "gen001-evolved" in out


def test_status_blank_fields_render_dash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Boş durum alanları kısa çizgiyle gösterilir (``_display`` sözleşmesi)."""
    state = GenState(generation=0, phase="idle")
    state.save(tmp_path / cli.STATE_FILENAME)

    code = cli.main(["status", "--root", str(tmp_path)])

    out = capsys.readouterr().out
    assert code == cli.EXIT_OK
    assert "-" in out  # boş şampiyon alanları '-' basılır


# ------------------------------------------------------------- timelapse.build


def test_timelapse_from_run_flag_appends_roots(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``--from-run`` append davranışı: kökler listede toplanır, koşum yok."""
    captured: dict[str, object] = {}

    def fake_from_run(run_dirs: list[Path], out: Path | None) -> int:
        captured["run_dirs"] = list(run_dirs)
        captured["out"] = out
        return 7

    monkeypatch.setattr(timelapse_build, "_run_from_run", fake_from_run)

    code = timelapse_build.main(
        [
            "--from-run", str(tmp_path / "gen0_run"),
            "--from-run", str(tmp_path / "gen1_run"),
            "--out", str(tmp_path / "out.html"),
        ]
    )

    assert code == 7  # gerçek üretim yerine stub'un dönüşü
    assert captured["run_dirs"] == [tmp_path / "gen0_run", tmp_path / "gen1_run"]
    assert captured["out"] == tmp_path / "out.html"
    assert not (tmp_path / "out.html").exists()  # koşum yapılmadı


def test_timelapse_demo_flag_beats_from_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--demo`` verilirse ``--from-run`` yok sayılır (main sözleşmesi)."""
    monkeypatch.setattr(
        timelapse_build, "_run_demo", lambda out: captured.update(demo=out) or 5
    )
    captured: dict[str, object] = {}

    code = timelapse_build.main(["--demo", "--from-run", "artifacts/gen0_run"])

    assert code == 5
    assert "demo" in captured and "from-run" not in captured


def test_state_file_is_json_object_roundtrip(tmp_path: Path) -> None:
    """status'un okuduğu durum dosyası JSON nesnesidir ve geri yüklenir."""
    state = GenState(generation=1, phase="tier1", champion_autopilot="ap-x")
    state.save(tmp_path / cli.STATE_FILENAME)

    payload = json.loads((tmp_path / cli.STATE_FILENAME).read_text(encoding="utf-8"))
    assert payload["phase"] == "tier1"

    loaded = GenState.load(tmp_path / cli.STATE_FILENAME)
    assert loaded.generation == 1 and loaded.champion_autopilot == "ap-x"
