"""W7/A4 — ``runner_jsbsim.runner`` CLI testleri (G17, G07).

JSBSim koşumu yok: ``require_jsbsim`` ve ``Tier1Runner`` monkeypatch edilir.
Kapsam: ``--smoke-gen`` hızlı doğrulama varsayılanları (3/42/1), açık bayrakların
kazanması, ``--out-dir`` help varsayılanı, ``--version``, ``--workers``/``--count``
doğrulaması, jsbsim yoksa ``Hata: ... pip install -e ".[sim]"`` + rc 2.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

import pytest

import runner_jsbsim.runner as runner_mod
from runner_jsbsim.runner import main, summarize


class _FakeTier1Runner:
    """Gerçek Tier-1 koşumu yerine ``summarize`` ile sözleşme-uyumlu özet döndürür."""

    created: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, workers: int = 5, batch_size: int = 512, timeout_s: float = 120.0):
        self.workers = workers
        self.batch_size = batch_size
        self.timeout_s = timeout_s
        self.run_calls: list[dict[str, Any]] = []
        _FakeTier1Runner.created.append(
            {"instance": self, "workers": workers, "batch_size": batch_size, "timeout_s": timeout_s}
        )

    def run(
        self,
        scenarios: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_def: dict[str, Any],
        *,
        telemetry_dir: Path | None = None,
        use_twin_commands: bool = False,
        cruise_speedup: float = 1.0,
        cancel_dir: Path | None = None,
    ) -> list[dict[str, Any]]:
        self.run_calls.append(
            {
                "scenario_ids": [s["scenario_id"] for s in scenarios],
                "aircraft_xml_path": aircraft_xml_path,
                "telemetry_dir": telemetry_dir,
                "use_twin_commands": use_twin_commands,
                "cruise_speedup": cruise_speedup,
            }
        )
        return [summarize(s, "full_success", 2.5) for s in scenarios]


@pytest.fixture()
def fake_cli(monkeypatch: pytest.MonkeyPatch) -> type[_FakeTier1Runner]:
    _FakeTier1Runner.created = []

    def fake_require_jsbsim() -> None:
        return None

    monkeypatch.setattr(runner_mod, "require_jsbsim", fake_require_jsbsim)
    monkeypatch.setattr(runner_mod, "Tier1Runner", _FakeTier1Runner)
    return _FakeTier1Runner


def test_main_missing_jsbsim_prints_hata_and_returns_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing_jsbsim() -> None:
        raise ImportError("jsbsim paketi kurulu değil")

    monkeypatch.setattr(runner_mod, "require_jsbsim", missing_jsbsim)
    rc = main(["--count", "1", "--out-dir", str(tmp_path / "out")])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err
    assert 'pip install -e ".[sim]"' in err


def test_main_import_error_during_run_returns_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_require_jsbsim() -> None:
        return None

    class _BoomRunner:
        def __init__(self, workers: int = 5) -> None:
            pass

        def run(self, *_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
            raise ImportError("jsbsim yok")

    monkeypatch.setattr(runner_mod, "require_jsbsim", fake_require_jsbsim)
    monkeypatch.setattr(runner_mod, "Tier1Runner", _BoomRunner)
    rc = main(["--count", "1", "--out-dir", str(tmp_path / "out")])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and 'pip install -e ".[sim]"' in err


def test_main_default_smoke_profile_and_smoke_gen_flag(
    tmp_path: Path, fake_cli: type[_FakeTier1Runner], capsys: pytest.CaptureFixture[str]
) -> None:
    # Bayraksız: mevcut varsayılanlar 3 senaryo / seed 42 / 1 işçi / artifacts/smoke_gen.
    out1 = tmp_path / "out1"
    rc = main(["--out-dir", str(out1)])
    assert rc == 0
    text = capsys.readouterr().out
    assert "kip: smoke-gen" not in text
    assert "toplam: 3 uçuş" in text and f"çıktılar: {out1}" in text
    created = fake_cli.created[-1]
    assert created["workers"] == 1
    run_call = created["instance"].run_calls[0]
    assert len(run_call["scenario_ids"]) == 3
    assert run_call["scenario_ids"][0].startswith("m42-")
    assert (out1 / "flight_summary_m42-000000.json").is_file()

    # --smoke-gen: aynı hızlı doğrulama varsayılanları açıkça seçilir + satır basılır.
    out2 = tmp_path / "out2"
    rc = main(["--smoke-gen", "--out-dir", str(out2)])
    assert rc == 0
    text2 = capsys.readouterr().out
    assert "kip: smoke-gen (hızlı doğrulama: 3 senaryo, seed 42, 1 işçi)" in text2
    created2 = fake_cli.created[-1]
    assert created2["workers"] == 1
    assert len(created2["instance"].run_calls[0]["scenario_ids"]) == 3

    # Açık bayraklar --smoke-gen varsayılanlarını ezer.
    out3 = tmp_path / "out3"
    rc = main(
        [
            "--smoke-gen", "--count", "5", "--seed", "7", "--workers", "2",
            "--telemetry", "--twin", "real", "--cruise-speedup", "4",
            "--out-dir", str(out3),
        ]
    )
    assert rc == 0
    text3 = capsys.readouterr().out
    assert "kip: smoke-gen (hızlı doğrulama: 5 senaryo, seed 7, 2 işçi)" in text3
    assert "ikiz modu: real" in text3 and "seyir sıkıştırma: 4×" in text3
    created3 = fake_cli.created[-1]
    assert created3["workers"] == 2
    run3 = created3["instance"].run_calls[0]
    assert len(run3["scenario_ids"]) == 5 and run3["scenario_ids"][0].startswith("m7-")
    assert run3["telemetry_dir"] == out3 / "telemetry"
    assert run3["use_twin_commands"] is True and run3["cruise_speedup"] == pytest.approx(4.0)


def test_main_help_version_and_validation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0
    help_text = capsys.readouterr().out
    assert "--smoke-gen" in help_text and "artifacts/smoke_gen" in help_text
    assert "varsayılan: artifacts/smoke_gen" in help_text
    assert "--version" in help_text

    try:
        from importlib import metadata

        expected_version = metadata.version("evo-plane")
    except Exception:  # noqa: BLE001 — pragma: no cover
        expected_version = "0.0.0"
    with pytest.raises(SystemExit) as ver:
        main(["--version"])
    assert ver.value.code == 0
    assert expected_version in capsys.readouterr().out

    for bad in (
        ["--workers", "0"],
        ["--count", "0"],
        ["--seed", "-1"],
        ["--cruise-speedup", "nan"],
        ["--cruise-speedup", "0"],
    ):
        with pytest.raises(SystemExit) as invalid:
            main(bad)
        assert invalid.value.code == 2, bad
        capsys.readouterr()
