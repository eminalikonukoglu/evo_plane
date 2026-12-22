"""W7/A4 — Senaryo partisi/CSV/model doğrulama testleri (H03, H50, H51, H53, G09).

Kapsam: boş zorunlu sayısal CSV hücreleri (AssertionError yok, satır hatası),
formül kaçışı simetrisi + boşluk koruma + BOM/CRLF roundtrip, CLI hata/çıkış
kodları (rc 0/1/2), ``scenarios.models`` doğrulamaları (NaN/inf, enum, seed,
scenario_id) ve panel içe aktarma yolunun boş hücrede 500 vermemesi.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from scenarios.batch import (
    CSV_COLUMNS,
    BatchRow,
    generate_batch,
    main,
    parse_csv,
    row_to_csv_dict,
    rows_to_csv,
)
from scenarios.models import (
    SCENARIO_ID_PATTERN,
    Failure,
    Scenario,
    Wind,
)


def _base_row(seed: int = 1) -> BatchRow:
    return generate_batch(
        {
            "speeds_kt": [10.0],
            "directions_deg": [0.0],
            "mass_fractions": [1.0],
            "cg_offsets_m": [0.0],
            "failure_types": ["none"],
        },
        seed=seed,
    )[0]


# ------------------------------------------------- H03: boş zorunlu hücreler


def test_parse_csv_empty_required_numeric_cells_are_row_errors() -> None:
    header = "scenario_id,wind_speed_kt,wind_direction_deg,mass_kg,failure_type"
    csv_text = header + "\n" + (
        "ok,20,90,9000,engine\n"
        "bos-hiz,,90,9000,engine\n"
        "bos-yon,20,,9000,engine\n"
        "bos-kutle,20,90,,engine\n"
        "bosluk-hiz,   ,90,9000,engine\n"
        "ok2,5,180,8000,none\n"
    )
    result = parse_csv(csv_text)
    assert [r.scenario_id for r in result.rows] == ["ok", "ok2"]
    assert result.total_rows == 6 and len(result.errors) == 4
    by_row = {e["row"]: " | ".join(e["errors"]) for e in result.errors}
    assert sorted(by_row) == [3, 4, 5, 6]
    assert "wind_speed_kt" in by_row[3] and "boş" in by_row[3]
    assert "wind_direction_deg" in by_row[4] and "boş" in by_row[4]
    assert "mass_kg" in by_row[5] and "boş" in by_row[5]
    assert "wind_speed_kt" in by_row[6]
    # Hatalı satırlar diğer satırların işlenmesini durdurmaz; geçerli satırlar şema-uyumlu.
    assert result.rows[0].scenario["wind"]["speed_kt"] == pytest.approx(20.0)
    assert result.rows[1].scenario["failure"]["type"] == "none"


def test_cli_check_empty_required_cell_returns_1_not_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    csv_path = tmp_path / "bos.csv"
    csv_path.write_text(
        "scenario_id,wind_speed_kt,wind_direction_deg,mass_kg,failure_type\n"
        "ok,20,90,9000,engine\n"
        "eksik,20,90,,engine\n",
        encoding="utf-8",
    )
    rc = main(["--check", str(csv_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "hatalı 1" in out and "mass_kg" in out and "boş" in out


def test_panel_import_empty_required_cell_returns_400_not_500(tmp_path: Path) -> None:
    """Panel içe aktarma yolu: boş zorunlu hücre satır hatası olur (500/AssertionError yok)."""
    from admin.server import AdminApp, create_server

    queue_path = tmp_path / "q.sqlite3"
    app = AdminApp(queue_path, runs_root=tmp_path / "runs")
    server = create_server(app, "127.0.0.1", 0)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        body = json.dumps(
            {
                "csv": (
                    "scenario_id,wind_speed_kt,wind_direction_deg,mass_kg,failure_type\n"
                    "ok,20,90,9000,engine\n"
                    "eksik,20,90,,engine\n"
                ),
                "enqueue": False,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            base + "/api/batches/import",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                status = int(response.status)
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            payload = json.loads(exc.read().decode("utf-8"))
        assert status == 200, payload
        assert payload["count"] == 1 and payload["invalid"] == 1
        assert payload["errors"][0]["row"] == 3
        assert any("mass_kg" in msg for msg in payload["errors"][0]["errors"])
        # Yalnız boş hücreli satır varsa: 400 + satır bazlı errors (eski davranış 500 idi).
        bad_body = json.dumps(
            {
                "csv": (
                    "scenario_id,wind_speed_kt,wind_direction_deg,mass_kg,failure_type\n"
                    "eksik,,90,9000,engine\n"
                )
            }
        ).encode("utf-8")
        bad_request = urllib.request.Request(
            base + "/api/batches/import",
            data=bad_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(bad_request, timeout=20) as response:
                bad_status = int(response.status)
                bad_payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            bad_status = int(exc.code)
            bad_payload = json.loads(exc.read().decode("utf-8"))
        assert bad_status == 400, bad_payload
        errors = bad_payload.get("errors") or []
        assert errors and any("wind_speed_kt" in m for m in errors[0]["errors"])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# ------------------------------------------- H50: formül kaçışı + boşluk koruma


def test_csv_formula_escape_symmetric_roundtrip_with_padding_bom_crlf() -> None:
    base = _base_row(seed=2)
    cases: list[tuple[str, str]] = [
        ("=SUM(A1:A2)", "@cmd | calc"),
        ("'=SUM(A1)", "'@cmd"),
        ("''=SUM(A1)", "'''+not"),
        ("'-tuzak", "'+not"),
        ("\tsekme", "\rCR"),
        ("'normal", "'normal not"),
        ("duz", "duz not"),
        ("  padded  ", "  notlar  "),
        (" boşluklu etiket ", " boşluklu not "),
    ]
    rows = [
        BatchRow(
            scenario=dict(base.scenario, scenario_id=f"rt-{i}"),
            label=label,
            notes=notes,
            probability=base.probability,
        )
        for i, (label, notes) in enumerate(cases)
    ]
    dicts = [row_to_csv_dict(r) for r in rows]
    assert dicts[0]["label"] == "'=SUM(A1:A2)" and dicts[0]["notes"] == "'@cmd | calc"
    assert dicts[1]["label"] == "''=SUM(A1)" and dicts[1]["notes"] == "''@cmd"
    assert dicts[2]["label"] == "'''=SUM(A1)" and dicts[2]["notes"] == "''''+not"
    assert dicts[3]["label"] == "''-tuzak" and dicts[3]["notes"] == "''+not"
    assert dicts[4]["label"] == "'\tsekme" and dicts[4]["notes"] == "'\rCR"
    assert dicts[5]["label"] == "'normal" and dicts[5]["notes"] == "'normal not"
    assert dicts[6]["label"] == "duz" and dicts[6]["notes"] == "duz not"
    assert dicts[7]["label"] == "  padded  " and dicts[7]["notes"] == "  notlar  "
    assert dicts[8]["label"] == " boşluklu etiket " and dicts[8]["notes"] == " boşluklu not "

    text = rows_to_csv(rows)
    assert "\r\n" in text  # CRLF satır sonu
    bom_bytes = rows_to_csv(rows).encode("utf-8-sig")
    assert bom_bytes.startswith(b"\xef\xbb\xbf")

    for variant in (text, bom_bytes.decode("utf-8-sig"), "\ufeff" + text):
        result = parse_csv(variant)
        assert result.ok and len(result.rows) == len(cases), result.errors
        for original, parsed in zip(rows, result.rows, strict=True):
            assert parsed.label == original.label, (original.label, parsed.label)
            assert parsed.notes == original.notes, (original.notes, parsed.notes)
            assert parsed.scenario == original.scenario
            assert row_to_csv_dict(parsed) == row_to_csv_dict(original)
        # 2. dışa aktarım birebir aynı CSV'yi verir (kararlı biçim).
        assert rows_to_csv(result.rows) == text

    # Ham CRLF + BOM'lu minimal CSV: boşluklu etiket korunur, formül öneki çözülür.
    raw = (
        "\ufeffscenario_id,wind_speed_kt,wind_direction_deg,mass_kg,failure_type,label,notes\r\n"
        "r1,20,90,9000,engine,  bosluklu  ,''=SUM(A1)\r\n"
    )
    parsed = parse_csv(raw)
    assert parsed.ok and parsed.rows[0].label == "  bosluklu  "
    assert parsed.rows[0].notes == "'=SUM(A1)"


def test_csv_scenario_id_formula_prefix_escaped_and_roundtrip() -> None:
    """H40: ``-`` ile başlayan geçerli senaryo kimliği dışa aktarımda kaçırılır, içe aktarımda döner."""
    base = _base_row(seed=3)
    row = BatchRow(scenario=dict(base.scenario, scenario_id="-2"), label="x", notes="y")
    csv_dict = row_to_csv_dict(row)
    assert csv_dict["scenario_id"] == "'-2"
    result = parse_csv(rows_to_csv([row]))
    assert result.ok and result.rows[0].scenario_id == "-2"
    assert result.rows[0].label == "x" and result.rows[0].notes == "y"


# ------------------------------------------- H51 / G09: CLI hata ve çıkış kodları


def test_cli_error_paths_print_hata_and_return_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad_weights = tmp_path / "bozuk.json"
    bad_weights.write_text("{bozuk json", encoding="utf-8")
    wrong_weights = tmp_path / "yanlis.json"
    wrong_weights.write_text('{"speeds_kt": [1.0, 2.0]}', encoding="utf-8")
    no_columns = tmp_path / "kolonsuz.csv"
    no_columns.write_text("wind_speed_kt,mass_kg\n20,9000\n", encoding="utf-8")

    invocations = [
        ["--speeds", "abc", "--preset", "full"],
        ["--directions", "1,x", "--preset", "full"],
        ["--weights-file", str(tmp_path / "yok.json"), "--mode", "weighted", "--count", "5"],
        ["--weights-file", str(bad_weights), "--mode", "weighted", "--count", "5"],
        ["--weights-file", str(wrong_weights), "--mode", "weighted", "--count", "5"],
        ["--check", str(no_columns)],
        ["--max-rows", "5", "--preset", "small"],
        ["--mode", "weighted", "--count", "0"],
    ]
    for argv in invocations:
        rc = main(argv)
        out = capsys.readouterr().out
        assert rc == 2, (argv, out)
        assert "Hata:" in out, (argv, out)
        assert "Traceback" not in out


def test_cli_weighted_alias_out_warning_version_and_help(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # --out yoksa uyarı basılır, rc 0.
    rc = main(["--preset", "small"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "dosya yazılmadı (--out verin)" in out

    # --weighted N takma adı = --mode weighted --count N; aynı tohum aynı CSV'yi verir.
    csv_alias = tmp_path / "alias.csv"
    assert main(["--weighted", "10", "--seed", "3", "--out", str(csv_alias)]) == 0
    out_alias = capsys.readouterr().out
    assert "mod=weighted" in out_alias and "satır=10" in out_alias and "yazıldı" in out_alias
    csv_mode = tmp_path / "mode.csv"
    assert main(
        ["--mode", "weighted", "--count", "10", "--seed", "3", "--out", str(csv_mode)]
    ) == 0
    capsys.readouterr()
    assert csv_alias.read_bytes() == csv_mode.read_bytes()

    with pytest.raises(SystemExit) as conflict:
        main(["--weighted", "10", "--count", "5"])
    assert conflict.value.code == 2
    capsys.readouterr()

    try:
        from importlib import metadata

        expected_version = metadata.version("evo-plane")
    except Exception:  # noqa: BLE001 — pragma: no cover
        expected_version = "0.0.0"
    with pytest.raises(SystemExit) as ver:
        main(["--version"])
    assert ver.value.code == 0
    assert expected_version in capsys.readouterr().out

    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0
    help_text = capsys.readouterr().out
    assert "--weighted" in help_text and "--version" in help_text
    assert "üretim modu" in help_text and "tohum" in help_text and "güvenlik sınırı" in help_text
    assert str(CSV_COLUMNS[0]) in rows_to_csv([])  # CSV başlığı sabit


# ------------------------------------------- H53: scenarios.models doğrulamaları


def _valid_wind(**overrides: Any) -> Wind:
    kwargs: dict[str, Any] = {
        "speed_kt": 10.0,
        "direction_deg": 90.0,
        "gust_kt": 2.0,
        "shear_enabled": False,
        "shear_top_alt_m": 600.0,
    }
    kwargs.update(overrides)
    return Wind(**kwargs)


def _valid_failure(**overrides: Any) -> Failure:
    kwargs: dict[str, Any] = {"type": "none", "onset_phase": "cruise", "severity": 0.0}
    kwargs.update(overrides)
    return Failure(**kwargs)


def _valid_scenario(**overrides: Any) -> Scenario:
    kwargs: dict[str, Any] = {
        "scenario_id": "m43-000001",
        "seed": 42,
        "profile": "full_mission",
        "wind": _valid_wind(),
        "mass_kg": 9000.0,
        "cg_offset_m": 0.0,
        "failure": _valid_failure(),
        "payload_margin_kg": None,
    }
    kwargs.update(overrides)
    return Scenario(**kwargs)


@pytest.mark.parametrize("field", ["speed_kt", "direction_deg", "gust_kt", "shear_top_alt_m"])
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, "10"])
def test_wind_rejects_nonfinite_and_wrong_types(field: str, bad: Any) -> None:
    with pytest.raises(ValueError):
        _valid_wind(**{field: bad})


def test_wind_valid_and_range_checks() -> None:
    wind = _valid_wind()
    assert wind.to_dict()["speed_kt"] == 10.0
    assert _valid_wind(speed_kt=0, gust_kt=0, direction_deg=0, shear_top_alt_m=0).speed_kt == 0
    for bad in (
        {"speed_kt": -1.0},
        {"gust_kt": -0.1},
        {"direction_deg": 360.1},
        {"direction_deg": -0.1},
        {"shear_top_alt_m": -1.0},
        {"shear_enabled": "evet"},
        {"shear_enabled": 1},
    ):
        with pytest.raises(ValueError):
            _valid_wind(**bad)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.01, 1.01, True, "0.5"])
def test_failure_rejects_bad_severity(bad: Any) -> None:
    with pytest.raises(ValueError):
        _valid_failure(severity=bad)
    with pytest.raises(ValueError):
        _valid_failure(type="ufo")
    with pytest.raises(ValueError):
        _valid_failure(onset_phase="orbit")
    assert _valid_failure(type="engine", onset_phase="approach", severity=0.5).severity == 0.5


def test_scenario_rejects_invalid_fields_and_accepts_schema_valid() -> None:
    scenario = _valid_scenario()
    record = scenario.to_dict()
    assert record["scenario_id"] == "m43-000001"
    assert record["profile"] == "full_mission"
    assert "payload" not in record
    # Geçerli biçimler: farklı önekler, iki nokta, alt çizgi, 80 karakter.
    for sid in ("m43-000001", "g42-000000", "s42-000001", "w5-000000", "f7-000001",
                "a_b.c:d-1", "x" * 80):
        assert _valid_scenario(scenario_id=sid).scenario_id == sid
        assert SCENARIO_ID_PATTERN.match(sid)

    invalid_ids: list[Any] = [
        "", "a b", "a/b", "kötü", "x" * 81, "a'b", "abc\n", None, 123
    ]
    for sid in invalid_ids:
        with pytest.raises(ValueError):
            _valid_scenario(scenario_id=sid)

    for bad_seed in (-1, 1.5, True, False, "42", None):
        with pytest.raises(ValueError):
            _valid_scenario(seed=bad_seed)

    for bad_profile in ("bogus", "descent", "", None):
        with pytest.raises(ValueError):
            _valid_scenario(profile=bad_profile)

    for bad_mass in (0.0, -5.0, float("nan"), float("inf"), True, "9000"):
        with pytest.raises(ValueError):
            _valid_scenario(mass_kg=bad_mass)

    for bad_cg in (float("nan"), float("inf"), float("-inf"), True, "0"):
        with pytest.raises(ValueError):
            _valid_scenario(cg_offset_m=bad_cg)

    for bad_margin in (-0.1, float("nan"), float("inf"), True, "5"):
        with pytest.raises(ValueError):
            _valid_scenario(payload_margin_kg=bad_margin)

    for bad_kwargs in ({"wind": {"speed_kt": 1.0}}, {"failure": {"type": "none"}}):
        with pytest.raises(ValueError):
            _valid_scenario(**bad_kwargs)


def test_generated_scenario_ids_and_records_match_model_contract() -> None:
    rows = generate_batch(seed=42)
    for row in (rows[0], rows[-1]):
        assert SCENARIO_ID_PATTERN.match(row.scenario_id)
    assert rows[0].scenario_id == "g42-000000"
    # Varsayılan üretim kaydı Scenario modeliyle aynı alanları taşır (to_dict uyumu).
    record = rows[0].scenario
    rebuilt = _valid_scenario(
        scenario_id=record["scenario_id"],
        seed=record["seed"],
        profile=record["profile"],
        wind=Wind(
            speed_kt=record["wind"]["speed_kt"],
            direction_deg=record["wind"]["direction_deg"],
            gust_kt=record["wind"]["gust_kt"],
            shear_enabled=record["wind"]["shear"]["enabled"],
            shear_top_alt_m=record["wind"]["shear"]["top_alt_m"],
        ),
        mass_kg=record["mass_kg"],
        cg_offset_m=record["cg_offset_m"],
        failure=Failure(
            type=record["failure"]["type"],
            onset_phase=record["failure"]["onset_phase"],
            severity=record["failure"]["severity"],
        ),
        payload_margin_kg=(record.get("payload") or {}).get("margin_kg"),
    )
    assert rebuilt.to_dict() == record
