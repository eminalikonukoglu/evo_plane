"""W6 — Senaryo partisi (``scenarios.batch``) ve CSV köprüsü testleri.

Saf/izole: dosya sistemi yalnız ``tmp_path``; hızlı (koşum yok). Kapsam:
parametrik tam çarpım + ağırlıklı örneklem, mevcut 1500 grid ile birebir
eşleşme, CSV tur gidiş-dönüşü, satır bazlı hata raporu, varsayılan türetimler,
şema doğrulaması ve CLI.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scenarios.batch import (
    CSV_COLUMNS,
    DEFAULT_AXES,
    ONSET_PHASE_VALUES,
    BatchRow,
    canonical_phases,
    count_combinations,
    csv_bytes,
    generate_batch,
    main,
    normalize_axes,
    parse_csv,
    rows_from_scenarios,
    rows_to_csv,
    scenario_hash,
    validate_scenario_record,
)
from scenarios.generator import ScenarioGenerator
from scenarios.mission import gen_mission_scenarios

_CUSTOM_AXES = {
    "speeds_kt": [0.0, 20.0],
    "directions_deg": [0.0, 90.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none", "engine"],
    "severities": [0.5, 1.0],
    "onset_phases": ["cruise", "approach"],
}


# ------------------------------------------------------- üretim: grid eşleşmesi


def test_default_axes_reproduce_existing_grid_exactly() -> None:
    """Varsayılan eksenler mevcut 1500 köşelik grid ile birebir aynı senaryoları verir."""
    rows = generate_batch(seed=42)
    grid = ScenarioGenerator(seed=42).build_grid_corners()
    assert len(rows) == len(grid) == 1500
    for row, legacy in zip(rows, grid, strict=True):
        legacy_dict = legacy.to_dict()
        assert row.scenario["scenario_id"].startswith("g42-")
        assert legacy_dict["scenario_id"].startswith("s42-")
        a = {k: v for k, v in row.scenario.items() if k != "scenario_id"}
        b = {k: v for k, v in legacy_dict.items() if k != "scenario_id"}
        assert a == b
        assert validate_scenario_record(row.scenario) == []
    assert len({r.scenario_id for r in rows}) == 1500
    assert sum(r.probability or 0.0 for r in rows) == pytest.approx(1.0, abs=1e-9)
    assert all(r.probability == pytest.approx(1.0 / 1500, abs=1e-12) for r in rows)
    # Etiket okunur: ilk satır (0 kt, 0°, boş ağırlık, cg -0.05, none).
    assert rows[0].label == "w0 d0 m0 cg-0.05 none"
    assert rows[0].scenario["mass_kg"] == pytest.approx(6400.0)
    # 1.2 kesir → MTOW × 1.2 = 14400 kg, payload.margin_kg = 2400.
    heavy = [r for r in rows if r.scenario["mass_kg"] > 14000.0]
    assert heavy and all(r.scenario["payload"]["margin_kg"] == pytest.approx(2400.0) for r in heavy)
    # none dışı türlerde şiddet 1.0, faz 6 şema değerinden biri; arızasızlar cruise/0.
    for row in rows:
        failure = row.scenario["failure"]
        if failure["type"] == "none":
            assert failure["severity"] == 0.0 and failure["onset_phase"] == "cruise"
        else:
            assert failure["severity"] == 1.0
            assert failure["onset_phase"] in ONSET_PHASE_VALUES


def test_factorial_axes_with_severity_and_phase_axes() -> None:
    """Şiddet ve başlangıç fazı listelenince tam çarpıma girer; none tek varyanttır."""
    est = count_combinations(_CUSTOM_AXES)
    assert est["total"] == 20  # 2 hız × 2 yön × (1 none + 1 tür × 2 şiddet × 2 faz)
    assert est["breakdown"] == {
        "speeds": 2, "directions": 2, "mass": 1, "cg": 1,
        "failure_variants": 5, "severities": 2, "onset_phases": 2,
    }
    rows = generate_batch(_CUSTOM_AXES, seed=7)
    assert len(rows) == 20
    assert sum(r.probability or 0.0 for r in rows) == pytest.approx(1.0, abs=1e-9)
    none_rows = [r for r in rows if r.scenario["failure"]["type"] == "none"]
    assert len(none_rows) == 4  # 2 hız × 2 yön, tek varyant
    engine_pairs = {
        (r.scenario["failure"]["severity"], r.scenario["failure"]["onset_phase"])
        for r in rows if r.scenario["failure"]["type"] == "engine"
    }
    assert engine_pairs == {(0.5, "cruise"), (0.5, "approach"), (1.0, "cruise"), (1.0, "approach")}
    assert all(r.scenario["failure"]["onset_phase"] in ONSET_PHASE_VALUES for r in rows)
    # Etiket biçimi: "w20 d90 m1 cg+0 engine s0.5 approach"
    labels = {r.label for r in rows}
    assert "w20 d90 m1 cg+0 engine s0.5 approach" in labels
    assert "w0 d0 m1 cg+0 none" in labels
    assert len({r.scenario_id for r in rows}) == 20
    # Varsayılanlar (eksik anahtar): yalnız hız verilirse diğerleri varsayılandan gelir.
    ax = normalize_axes({"speeds_kt": [10.0, 30.0]})
    assert ax["directions_deg"] == DEFAULT_AXES["directions_deg"]
    assert ax["onset_phases"] is None


def test_count_combinations_default_and_guards() -> None:
    """Varsayılan kırılım 5×5×4×3×(1+4×1×1)=1500; güvenlik sınırı ve doğrulamalar."""
    est = count_combinations()
    assert est["total"] == 1500
    assert est["breakdown"]["failure_variants"] == 5
    with pytest.raises(ValueError, match="güvenlik sınırı"):
        generate_batch(_CUSTOM_AXES, max_rows=10)
    with pytest.raises(ValueError, match="bilinmeyen eksen"):
        normalize_axes({"speeds": [1.0]})
    with pytest.raises(ValueError, match="boş olamaz"):
        normalize_axes({"speeds_kt": []})
    with pytest.raises(ValueError, match="arıza türü"):
        normalize_axes({"failure_types": ["ufo"]})
    with pytest.raises(ValueError, match="başlangıç fazı"):
        normalize_axes({"onset_phases": ["orbit"]})
    with pytest.raises(ValueError, match="rüzgâr hızı"):
        normalize_axes({"speeds_kt": [-5.0]})
    with pytest.raises(ValueError, match="şiddeti"):
        normalize_axes({"severities": [1.5]})
    with pytest.raises(TypeError):
        normalize_axes({"speeds_kt": ["20"]})
    with pytest.raises(ValueError, match="bilinmeyen mod"):
        generate_batch(mode="kaos")
    with pytest.raises(ValueError, match="count"):
        generate_batch(_CUSTOM_AXES, mode="weighted")


def test_weighted_mode_deterministic_and_probability() -> None:
    """Ağırlıklı mod: aynı tohum aynı satırlar; olasılık eksen ağırlıklarının çarpımı."""
    axes = {"speeds_kt": [0.0, 20.0, 40.0], "directions_deg": [0.0], "mass_fractions": [1.0],
            "cg_offsets_m": [0.0], "failure_types": ["none", "engine"], "severities": [1.0]}
    weights = {"speeds_kt": [1.0, 2.0, 1.0], "failure_types": [3.0, 1.0]}
    a = generate_batch(axes, mode="weighted", count=60, seed=5, weights=weights)
    b = generate_batch(axes, mode="weighted", count=60, seed=5, weights=weights)
    assert [r.scenario for r in a] == [r.scenario for r in b]
    assert len(a) == 60 and all(r.scenario_id.startswith("w5-") for r in a)
    assert len({r.scenario_id for r in a}) == 60
    speed_counts = {s: sum(1 for r in a if r.scenario["wind"]["speed_kt"] == s) for s in (0.0, 20.0, 40.0)}
    assert speed_counts[20.0] > speed_counts[0.0]
    # Olasılık: hız ağırlığı (1/4, 2/4, 1/4) × tür ağırlığı (3/4, 1/4) → 3/16..6/16 arası.
    for row in a:
        ftype = row.scenario["failure"]["type"]
        p_type = 0.75 if ftype == "none" else 0.25
        p_speed = {0.0: 0.25, 20.0: 0.5, 40.0: 0.25}[row.scenario["wind"]["speed_kt"]]
        assert row.probability == pytest.approx(p_type * p_speed)
    # Tohum değişince örnek değişir.
    c = generate_batch(axes, mode="weighted", count=60, seed=6, weights=weights)
    assert [r.scenario for r in a] != [r.scenario for r in c]
    with pytest.raises(ValueError, match="weights.speeds_kt"):
        generate_batch(axes, mode="weighted", count=5, seed=1, weights={"speeds_kt": [1.0, 2.0]})
    with pytest.raises(ValueError, match="onset_phases ağırlığı"):
        generate_batch(axes, mode="weighted", count=5, seed=1, weights={"onset_phases": [1.0]})


# ------------------------------------------------------------------- CSV


def test_csv_roundtrip_preserves_scenario_label_and_probability() -> None:
    """Üret → CSV → içe aktar: senaryo, etiket ve olasılık aynen döner; 2. tur kararlı."""
    rows = generate_batch(_CUSTOM_AXES, seed=11)
    text = rows_to_csv(rows)
    assert text.splitlines()[0].split(",") == list(CSV_COLUMNS)
    result = parse_csv(text)
    assert result.ok and result.total_rows == 20 and len(result.rows) == 20
    for original, parsed in zip(rows, result.rows, strict=True):
        assert parsed.scenario == original.scenario
        assert parsed.label == original.label
        assert parsed.probability == pytest.approx(original.probability or 0.0, abs=1e-9)
        assert validate_scenario_record(parsed.scenario) == []
    # Aynı satırlar ikinci dışa aktarımda birebir aynı CSV'yi verir (kararlı biçim).
    assert rows_to_csv(result.rows) == text
    raw = csv_bytes(rows)
    assert raw.startswith(b"\xef\xbb\xbf")  # Excel uyumlu UTF-8 BOM
    assert parse_csv(raw.decode("utf-8-sig")).ok


def test_csv_noncanonical_phases_roundtrip() -> None:
    """Kanonik olmayan phases dizisi phases_json kolonunda korunur."""
    rows = generate_batch({"speeds_kt": [10.0], "directions_deg": [0.0], "mass_fractions": [1.0],
                           "cg_offsets_m": [0.0], "failure_types": ["none"]}, seed=1)
    row = rows[0]
    custom_phases = canonical_phases()
    custom_phases[2]["duration_s"] = 123.0
    row.scenario["phases"] = custom_phases
    text = rows_to_csv([row])
    assert '""duration_s"":123.0' in text  # CSV içinde çift tırnak kaçışlı JSON
    parsed = parse_csv(text)
    assert parsed.ok and parsed.rows[0].scenario["phases"] == custom_phases
    # Kanonik fazlarda phases_json boş kalır (taze satır; yukarıdaki satır mutasyona uğradı).
    fresh = generate_batch({"speeds_kt": [10.0], "directions_deg": [0.0], "mass_fractions": [1.0],
                            "cg_offsets_m": [0.0], "failure_types": ["none"]}, seed=1)[0]
    default_text = rows_to_csv([fresh])
    assert default_text.splitlines()[1].endswith(",")


def test_parse_csv_minimal_header_defaults_and_row_errors() -> None:
    """Zorunlu 4 kolonla varsayılan türetim; hatalı satırlar raporlanır, iyiler geçer."""
    header = "scenario_id,wind_speed_kt,wind_direction_deg,mass_kg,failure_type"
    csv_text = header + "\n" + (
        "ok-heavy,20,90,13000,engine\n"      # satır 2: geçerli, margin 1000 türetilir
        "ok-none,5,0,9000,none\n"            # satır 3: geçerli, şiddet 0 türetilir
        ",30,180,8000,sensor_noise\n"        # satır 4: kimlik içerikten türetilir
        "bad-speed,abc,90,9000,engine\n"     # satır 5: hata (sayı değil)
        "bad-type,20,90,9000,ufo\n"          # satır 6: hata (tür)
        "bad-mass,20,90,-1,engine\n"         # satır 7: hata (kütle)
        "bad-dir,20,400,9000,engine\n"       # satır 8: hata (yön)
        "dupe,20,90,9000,engine\n"           # satır 9: geçerli
        "dupe,30,90,9000,engine\n"           # satır 10: yinelenen kimlik
        ",, \n"                              # satır 11: boş → atlanır
    )
    result = parse_csv(csv_text, default_seed=77)
    assert result.total_rows == 9
    assert len(result.rows) == 4
    assert [r.scenario_id for r in result.rows[:2]] == ["ok-heavy", "ok-none"]
    assert result.rows[2].scenario_id.startswith("c-") and len(result.rows[2].scenario_id) == 10
    assert result.rows[3].scenario_id == "dupe"
    error_rows = {e["row"]: e["errors"] for e in result.errors}
    assert sorted(error_rows) == [5, 6, 7, 8, 10]
    assert any("wind_speed_kt" in msg for msg in error_rows[5])
    assert any("failure_type" in msg for msg in error_rows[6])
    assert any("mass_kg" in msg for msg in error_rows[7])
    assert any("wind_direction_deg" in msg for msg in error_rows[8])
    assert any("yinelenen scenario_id" in msg for msg in error_rows[10])

    heavy = result.rows[0].scenario
    assert heavy["wind"]["gust_kt"] == pytest.approx(3.0)
    assert heavy["wind"]["shear"] == {"enabled": True, "top_alt_m": 600.0}
    assert heavy["failure"] == {"type": "engine", "onset_phase": "cruise", "severity": 1.0}
    assert heavy["payload"] == {"margin_kg": 1000.0}
    assert heavy["seed"] == 77 and heavy["profile"] == "full_mission"
    assert heavy["phases"] == canonical_phases()
    assert heavy["cg_offset_m"] == 0.0
    none = result.rows[1].scenario
    assert none["wind"]["gust_kt"] == pytest.approx(0.8)
    assert none["wind"]["shear"]["enabled"] is False
    assert none["failure"] == {"type": "none", "onset_phase": "cruise", "severity": 0.0}
    assert "payload" not in none
    assert result.rows[2].scenario["failure"]["type"] == "sensor_noise"
    assert result.rows[2].probability is None
    for row in result.rows:
        assert validate_scenario_record(row.scenario) == []
    # Hatalı satır sayısı özeti
    assert result.to_dict()["invalid"] == 5 and result.to_dict()["valid"] == 4
    assert not result.ok


def test_parse_csv_header_and_phases_json_errors() -> None:
    """Zorunlu kolon eksikliği/boş metin ValueError; bozuk phases_json satır hatası."""
    with pytest.raises(ValueError, match="zorunlu kolon"):
        parse_csv("wind_speed_kt,mass_kg\n20,9000\n")
    with pytest.raises(ValueError, match="başlık"):
        parse_csv("")
    csv_text = (
        "scenario_id,wind_speed_kt,wind_direction_deg,mass_kg,failure_type,phases_json,"
        "profile,failure_onset_phase,failure_severity\n"
        'p1,20,90,9000,engine,"not-json",full_mission,descent,0.7\n'  # bozuk JSON
        'p2,20,90,9000,engine,"[]",full_mission,descent,0.7\n'        # boş dizi → şema hatası
        "p3,20,90,9000,engine,,cruise,descent,0.7\n"                  # geçerli: descent + cruise profili
    )
    result = parse_csv(csv_text)
    assert [e["row"] for e in result.errors] == [2, 3]
    assert len(result.rows) == 1
    row = result.rows[0].scenario
    assert row["scenario_id"] == "p3" and row["profile"] == "cruise"
    assert row["failure"]["onset_phase"] == "descent" and row["failure"]["severity"] == 0.7
    assert "phases" not in row  # full_mission dışı profilde faz detayı yazılmaz


def test_validate_scenario_record_catches_bad_fields() -> None:
    """İç doğrulayıcı eksik/aralık dışı alanları Türkçe iletilerle yakalar."""
    good = generate_batch({"speeds_kt": [10.0], "directions_deg": [0.0], "mass_fractions": [1.0],
                           "cg_offsets_m": [0.0], "failure_types": ["none"]}, seed=1)[0].scenario
    assert validate_scenario_record(good) == []
    bad = json.loads(json.dumps(good))
    bad["scenario_id"] = "kötü id!"
    bad["seed"] = -1
    bad["profile"] = "tur"
    bad["wind"]["speed_kt"] = -2
    bad["wind"]["direction_deg"] = 361
    bad["wind"]["shear"]["enabled"] = "evet"
    bad["mass_kg"] = 0
    bad["cg_offset_m"] = "x"
    bad["failure"]["type"] = "ufo"
    bad["failure"]["onset_phase"] = "orbit"
    bad["failure"]["severity"] = 1.2
    bad["payload"] = {"margin_kg": -5}
    bad["phases"] = [{"name": "orbit", "duration_s": -1}]
    messages = " | ".join(validate_scenario_record(bad))
    for expected in ("scenario_id", "seed", "profile", "wind.speed_kt", "wind.direction_deg",
                     "wind.shear.enabled", "mass_kg", "cg_offset_m", "failure.type",
                     "failure.onset_phase", "failure.severity", "payload.margin_kg", "phases[0]"):
        assert expected in messages, expected
    assert validate_scenario_record("x")  # type: ignore[arg-type]


def test_rows_from_scenarios_wraps_mission_pool() -> None:
    """``gen_mission_scenarios`` çıktısı sarılıp CSV turundan aynı senaryolarla döner."""
    pool = gen_mission_scenarios(5, seed=3)
    rows = rows_from_scenarios(pool)
    assert all(isinstance(r, BatchRow) and r.scenario == s for r, s in zip(rows, pool, strict=True))
    parsed = parse_csv(rows_to_csv(rows), default_seed=3)
    assert parsed.ok and [r.scenario for r in parsed.rows] == pool
    # Fiziksel içerik özeti: kimlik/tohumdan bağımsız, içerik değişince değişir.
    assert scenario_hash(pool[0]) == scenario_hash(pool[0])
    other = dict(pool[0], scenario_id="baska", seed=999)
    assert scenario_hash(other) == scenario_hash(pool[0])
    changed = json.loads(json.dumps(pool[0]))
    changed["wind"]["speed_kt"] = 39.0
    assert scenario_hash(changed) != scenario_hash(pool[0])


def test_cli_generate_and_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI: ``--preset small --out`` CSV yazar; ``--check`` doğrular; bozuk dosyada çıkış 1."""
    out_csv = tmp_path / "kucuk.csv"
    rc = main(["--preset", "small", "--out", str(out_csv), "--seed", "5"])
    assert rc == 0
    captured = capsys.readouterr().out
    assert "Senaryo partisi" in captured and "72 satır" in captured and "yazıldı" in captured
    assert out_csv.read_bytes().startswith(b"\xef\xbb\xbf")
    rc = main(["--check", str(out_csv)])
    assert rc == 0
    assert "geçerli 72 · hatalı 0" in capsys.readouterr().out
    # Bozuk satır eklenmiş dosya → çıkış kodu 1 + satır raporu.
    bad_csv = tmp_path / "bozuk.csv"
    text = out_csv.read_text(encoding="utf-8-sig")
    bad_csv.write_text(text + "bozuk,abc,0,9000,engine\r\n", encoding="utf-8-sig")
    rc = main(["--check", str(bad_csv)])
    assert rc == 1
    assert "hatalı 1" in capsys.readouterr().out
    # Özel eksenler ve faz listesi CLI'da birleşir.
    rc = main(["--speeds", "10,20", "--directions", "0", "--failures", "engine", "--severities",
               "0.5,1", "--phases", "cruise,approach", "--preset", "full", "--out",
               str(tmp_path / "ozel.csv")])
    assert rc == 0
    line = capsys.readouterr().out.splitlines()[0]
    assert "satır=96" in line  # 2 hız × 1 yön × 4 kütle × 3 CG × (1 tür × 2 şiddet × 2 faz)
    assert main(["--check", str(tmp_path / "yok.csv")]) == 2
    assert main(["--speeds", "-1", "--preset", "full"]) == 2
