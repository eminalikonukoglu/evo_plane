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
    """``--help`` çıkış kodu 0; tüm alt komut adları çıktıda görünür."""
    with pytest.raises(SystemExit) as info:
        cli.main(["--help"])
    assert info.value.code == 0
    out = capsys.readouterr().out
    for subcommand in ("status", "run", "plan-gen0", "run-gen0", "run-gens"):
        assert subcommand in out, f"--help çıktısında {subcommand} yok"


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
