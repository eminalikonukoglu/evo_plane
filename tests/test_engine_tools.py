"""W6.1 — Kuyruk araçları (``engine.tools``) testleri.

Saf/izole: SQLite + CSV + JSON dosyaları yalnız ``tmp_path`` altında; gerçek uçuş
yoktur. Kapsam: CSV içe aktarma (kısmi hata, ``--no-enqueue``, reuse, özel tanım
paketi), üretilmiş parti (ön ayar, özel eksen, weighted, ``enqueue=False``), tanım
paketi çözümü (dosya + seçenek geçersiz kılma), parti temizliği (dry-run/uygula,
``runs_root`` güvenliği, durum süzgeci), telemetri temizliği (yaş süzgeci,
dry-run/uygula, kapsam dışı dosyalar) ve CLI alt komutları (``stats``,
``enqueue-csv``, ``enqueue-generate``, ``purge``, ``prune-telemetry``).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

from engine.store import QueueStore, def_bundle_hash
from engine.tools import (
    enqueue_csv,
    enqueue_generated,
    main,
    prune_telemetry,
    purge_batches,
    resolve_def_bundle,
)
from scenarios.batch import generate_batch, rows_to_csv

_AXES3 = {
    "speeds_kt": [0.0, 10.0, 20.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none"],
}


#: 18 kolonlu CSV başlığına hizalı bozuk satır (wind_speed_kt = "abc").
_BAD_CSV_ROW = "bozuk,bozuk,not,1,42,full_mission,abc,0,,1,600,9000,0,engine,cruise,1.0,,\r\n"


def _bundle(gain: float = 0.4, *, twins: bool = True, speedup: float = 1.0) -> dict[str, Any]:
    return {
        "aircraft_def": {"aircraft_id": "f16", "geometry": {"wingspan_m": 9.96}},
        "autopilot_def": {"name": "px4_twin", "gains": {"fw_throttle_kp": gain}},
        "options": {"use_twin_commands": twins, "cruise_speedup": speedup},
    }


def _summary(sid: str, outcome: str = "full_success", max_g: float = 3.0) -> dict[str, Any]:
    return {
        "scenario_id": sid,
        "tier": 1,
        "outcome": outcome,
        "max_g": max_g,
        "failure_reasons": [] if outcome == "full_success" else ["crash"],
        "tailstrike": False,
    }


# --------------------------------------------------------------- enqueue_csv


def test_enqueue_csv_partial_errors_enqueues_valid_rows(tmp_path: Path) -> None:
    """3 geçerli + 1 bozuk satır: geçerliler kuyruğa girer, hata satır numarasıyla raporlanır."""
    rows = generate_batch(_AXES3, seed=42)
    csv_text = rows_to_csv(rows) + _BAD_CSV_ROW
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.set_default_def(_bundle())
        result = enqueue_csv(store, csv_text, label="csv-parti", notes="ilk deneme", now=1234.5)
        assert result["count"] == 3 and result["pending"] == 3 and result["reused"] == 0
        assert result["total_rows"] == 4 and result["invalid"] == 1
        assert result["errors"][0]["row"] == 5
        assert result["errors"][0]["scenario_id"] == "bozuk"
        assert "wind_speed_kt" in " ".join(result["errors"][0]["errors"])
        batch = store.get_batch(result["batch_id"])
        assert batch is not None
        assert batch["label"] == "csv-parti" and batch["notes"] == "ilk deneme"
        assert batch["source"] == "csv" and batch["mode"] == "csv"
        assert batch["seed"] == 42 and batch["axes"] is None
        assert batch["created_at"] == pytest.approx(1234.5)
        assert batch["meta"] == {"total_rows": 4, "import_errors": 1}
        assert batch["scenario_count"] == 3
        pending = store.list_jobs(batch_id=result["batch_id"], status="pending")
        assert len(pending) == 3
        assert {j["label"] for j in pending} == {r.label for r in rows}
        assert store.stats()["counts"]["pending"] == 3


def test_enqueue_csv_no_enqueue_cancels_and_reuse_skips_done(tmp_path: Path) -> None:
    """``enqueue=False`` bekleyenleri iptal eder; ``reuse`` bitmiş işlerin sonucunu kopyalar."""
    csv_text = rows_to_csv(generate_batch(_AXES3, seed=42))
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.set_default_def(_bundle())
        first = enqueue_csv(store, csv_text, label="ilk")
        assert first["pending"] == 3
        claimed = store.claim(limit=10, worker_id="w-test", lease_s=60.0)
        assert len(claimed) == 3
        for job in claimed:
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=_summary(job["scenario_id"])
            )
        again = enqueue_csv(store, csv_text, label="tekrar", reuse=True)
        assert again["count"] == 3 and again["reused"] == 3 and again["pending"] == 0
        fresh = enqueue_csv(store, csv_text, label="taze", reuse=False)
        assert fresh["reused"] == 0 and fresh["pending"] == 3
        not_enqueued = enqueue_csv(store, csv_text, label="iptal", enqueue=False, reuse=False)
        assert not_enqueued["pending"] == 0 and not_enqueued["count"] == 3
        canceled = store.list_jobs(batch_id=not_enqueued["batch_id"], status="canceled")
        assert len(canceled) == 3
        assert store.list_jobs(batch_id=not_enqueued["batch_id"], status="pending") == []
        assert store.stats()["counts"]["canceled"] == 3


def test_enqueue_csv_requires_default_def_or_bundle_and_valid_rows(tmp_path: Path) -> None:
    """Boş kuyrukta varsayılan tanım yoksa ``ValueError``; açık paket yeter; bozuk CSV'de hata."""
    csv_text = rows_to_csv(generate_batch(_AXES3, seed=42))
    with QueueStore(tmp_path / "q.sqlite3") as store:
        with pytest.raises(ValueError, match="varsayılan tanım paketi yok"):
            enqueue_csv(store, csv_text, label="x")
        with pytest.raises(ValueError, match="varsayılan tanım paketi yok"):
            enqueue_generated(store, label="x")
        # Açık paket verilince varsayılan tanım gerekmez.
        direct = enqueue_csv(store, csv_text, label="paketli", def_bundle=_bundle())
        assert direct["pending"] == 3
        with pytest.raises(ValueError, match="zorunlu kolon"):
            enqueue_csv(store, "wind_speed_kt,mass_kg\n20,9000\n", label="x", def_bundle=_bundle())
        bad_only = "wind_speed_kt,wind_direction_deg,mass_kg,failure_type\nabc,0,9000,engine\n"
        with pytest.raises(ValueError, match="geçerli satır yok"):
            enqueue_csv(store, bad_only, label="x", def_bundle=_bundle())
        assert len(store.list_batches()) == 1


# --------------------------------------------------------------- tanım paketi


def test_resolve_def_bundle_custom_files_and_option_overrides(tmp_path: Path) -> None:
    """Dosyadan autopilot/aircraft bloğu, seçenek geçersiz kılma ve hata yolları."""
    autopilot = {"name": "ozel_pid", "gains": {"fw_throttle_kp": 0.9}}
    aircraft = {"aircraft_id": "ozel-ucak", "geometry": {"wingspan_m": 11.0}}
    ap_path = tmp_path / "autopilot.json"
    ac_path = tmp_path / "aircraft.json"
    ap_path.write_text(json.dumps(autopilot), encoding="utf-8")
    ac_path.write_text(json.dumps(aircraft), encoding="utf-8")
    with QueueStore(tmp_path / "q.sqlite3") as store:
        with pytest.raises(ValueError, match="varsayılan tanım paketi yok"):
            resolve_def_bundle(store)
        # Varsayılan paket yok: yalnız autopilot dosyasıyla paket kurulur (f16 yedeği).
        bundle = resolve_def_bundle(store, autopilot_def_path=ap_path)
        assert bundle["autopilot_def"] == autopilot
        assert bundle["aircraft_def"] == {"aircraft_id": "f16"}
        assert bundle["options"] == {"use_twin_commands": True, "cruise_speedup": 1.0}
        # Taban varsa yalnız autopilot verilince tabanın aircraft_def'i korunur.
        base = store.set_default_def(_bundle(gain=0.33, twins=True, speedup=1.5))
        only_ap = resolve_def_bundle(store, autopilot_def_path=ap_path)
        assert only_ap["autopilot_def"] == autopilot
        assert only_ap["aircraft_def"] == base["aircraft_def"]
        assert only_ap["options"] == {"use_twin_commands": True, "cruise_speedup": 1.5}
        # İki dosya + seçenek geçersiz kılma.
        custom = resolve_def_bundle(
            store,
            autopilot_def_path=ap_path,
            aircraft_def_path=ac_path,
            use_twin_commands=False,
            cruise_speedup=2.0,
        )
        assert custom["aircraft_def"] == aircraft and custom["autopilot_def"] == autopilot
        assert custom["options"] == {"use_twin_commands": False, "cruise_speedup": 2.0}
        # Özel paketle enqueue_csv: def_hash değişir, parti paketi dosyalarla eşleşir.
        csv_text = rows_to_csv(generate_batch(_AXES3, seed=42))
        default_hash = def_bundle_hash(base)
        result = enqueue_csv(store, csv_text, label="ozel", def_bundle=custom)
        stored = store.get_batch(result["batch_id"])
        assert stored is not None
        assert stored["def_hash"] != default_hash
        assert stored["def_bundle"]["autopilot_def"] == autopilot
        assert stored["def_bundle"]["aircraft_def"] == aircraft
        assert stored["options"] == {"use_twin_commands": False, "cruise_speedup": 2.0}
        # Hata yolları.
        with pytest.raises(ValueError, match="bulunamadı"):
            resolve_def_bundle(store, autopilot_def_path=tmp_path / "yok.json")
        broken = tmp_path / "bozuk.json"
        broken.write_text("{bozuk", encoding="utf-8")
        with pytest.raises(ValueError, match="okunamadı"):
            resolve_def_bundle(store, autopilot_def_path=broken)
        listing = tmp_path / "liste.json"
        listing.write_text("[1, 2]", encoding="utf-8")
        with pytest.raises(TypeError, match="nesne"):
            resolve_def_bundle(store, autopilot_def_path=listing)
        with pytest.raises(ValueError, match="cruise_speedup"):
            resolve_def_bundle(store, cruise_speedup=0.0)


# --------------------------------------------------------------- enqueue_generated


def test_enqueue_generated_preset_custom_axes_weighted_and_no_enqueue(tmp_path: Path) -> None:
    """Preset small → 72; özel eksen → 240; weighted+count → count; enqueue=False → iptal."""
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.set_default_def(_bundle())
        small = enqueue_generated(store, label="kucuk", preset="small", seed=42, now=1000.0)
        assert small["count"] == 72 and small["pending"] == 72 and small["reused"] == 0
        assert small["estimate"]["mode"] == "factorial"
        assert small["estimate"]["total"] == 72
        assert small["estimate"]["breakdown"] == {
            "speeds": 3,
            "directions": 2,
            "mass": 2,
            "cg": 2,
            "failure_variants": 3,
            "severities": 1,
            "onset_phases": 0,
        }
        batch = store.get_batch(small["batch_id"])
        assert batch is not None
        assert batch["source"] == "generated" and batch["mode"] == "factorial"
        assert batch["seed"] == 42 and batch["created_at"] == pytest.approx(1000.0)
        assert batch["axes"]["speeds_kt"] == [0.0, 20.0, 40.0]
        assert batch["axes"]["failure_types"] == ["none", "engine", "sensor_noise"]
        assert batch["meta"]["row_count"] == 72 and batch["meta"]["preset"] == "small"
        assert batch["scenario_count"] == 72
        assert len(store.list_jobs(batch_id=small["batch_id"], status="pending")) == 72
        # Özel eksenler (kısmi sözlük varsayılanlarla tamamlanır): 2×5×4×3×(1+1)=240.
        custom = enqueue_generated(
            store,
            label="ozel",
            notes="not",
            axes={"speeds_kt": [0.0, 20.0], "failure_types": ["none", "engine"]},
            priority=5,
            max_attempts=3,
        )
        assert custom["count"] == 240 and custom["estimate"]["total"] == 240
        assert custom["pending"] == 240
        custom_jobs = store.list_jobs(batch_id=custom["batch_id"], status="pending")
        assert len(custom_jobs) == 240
        assert all(j["priority"] == 5 and j["max_attempts"] == 3 for j in custom_jobs)
        # Ağırlıklı örneklem: count kadar satır; estimate modu weighted.
        weighted = enqueue_generated(
            store,
            label="agirlikli",
            axes={
                "speeds_kt": [0.0, 20.0, 40.0],
                "directions_deg": [0.0],
                "mass_fractions": [1.0],
                "cg_offsets_m": [0.0],
                "failure_types": ["none", "engine"],
            },
            mode="weighted",
            count=11,
            seed=5,
            weights={"speeds_kt": [1.0, 2.0, 1.0]},
        )
        assert weighted["count"] == 11 and weighted["pending"] == 11
        assert weighted["estimate"]["mode"] == "weighted" and weighted["estimate"]["total"] == 11
        weighted_batch = store.get_batch(weighted["batch_id"])
        assert weighted_batch is not None and weighted_batch["mode"] == "weighted"
        # enqueue=False → işler iptal edilir, pending 0.
        not_enqueued = enqueue_generated(store, label="iptal", preset="small", enqueue=False)
        assert not_enqueued["count"] == 72 and not_enqueued["pending"] == 0
        assert len(store.list_jobs(batch_id=not_enqueued["batch_id"], status="canceled")) == 72
        assert store.list_jobs(batch_id=not_enqueued["batch_id"], status="pending") == []
        # Hata yolları.
        with pytest.raises(ValueError, match="ön ayar"):
            enqueue_generated(store, label="x", preset="dev")
        with pytest.raises(ValueError, match="count"):
            enqueue_generated(store, label="x", preset="small", mode="weighted")
        with pytest.raises(ValueError, match="güvenlik sınırı"):
            enqueue_generated(store, label="x", preset="small", max_rows=10)
        with pytest.raises(ValueError, match="bilinmeyen eksen"):
            enqueue_generated(store, label="x", axes={"speeds": [1.0]})
        assert len(store.list_batches()) == 4


# --------------------------------------------------------------- purge_batches


def test_purge_batches_dry_run_then_delete_with_runs_root(tmp_path: Path) -> None:
    """Yalnız eski + tamamen terminal parti aday; dry-run silmez, uygula DB + dizin siler."""
    now = 1_700_000_000.0
    day = 86400.0
    q = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    (runs_root / "eski" / "summaries").mkdir(parents=True)
    (runs_root / "eski" / "summaries" / "s.json").write_text("{}", encoding="utf-8")
    for name in ("yeni", "bekleyen", "calisan"):
        (runs_root / name).mkdir(parents=True)
    outside = tmp_path / "disarida"
    outside.mkdir()
    (outside / "koru.txt").write_text("koru", encoding="utf-8")
    with QueueStore(q) as store:
        store.set_default_def(_bundle())
        rows = generate_batch(_AXES3, seed=42)  # 3 satır
        # Eski parti: 2 iş, ikisi de done → tek aday.
        store.create_batch(
            rows[:2], def_bundle=_bundle(), label="eski etiket", batch_id="eski",
            now=now - 10 * day,
        )
        claimed = store.claim(limit=10, worker_id="w-test", lease_s=60.0, now=now - 10 * day + 5)
        assert [j["scenario_id"] for j in claimed] == [rows[0].scenario_id, rows[1].scenario_id]
        for job in claimed:
            assert store.complete(
                job["id"], lease_token=job["lease_token"], summary=_summary(job["scenario_id"]),
                now=now - 10 * day + 6,
            )
        # Yeni parti: terminal ama 1 günlük → yaş nedeniyle aday değil.
        store.create_batch(
            rows[:1], def_bundle=_bundle(), label="yeni", batch_id="yeni", now=now - 1 * day,
            reuse=False,
        )
        assert store.cancel_batch("yeni", now=now - day + 1) == 1
        # Eski ama bekleyen işi olan parti (1 done + 1 pending) → aday değil.
        store.create_batch(
            rows[:2], def_bundle=_bundle(), label="bekleyen", batch_id="bekleyen",
            now=now - 20 * day, reuse=False,
        )
        first = store.claim(limit=1, worker_id="w-test", lease_s=60.0, now=now - 20 * day + 5)
        assert len(first) == 1 and first[0]["batch_id"] == "bekleyen"
        assert store.complete(
            first[0]["id"], lease_token=first[0]["lease_token"],
            summary=_summary(first[0]["scenario_id"]), now=now - 20 * day + 6,
        )
        # Eski ve çalışan (running) işi olan parti → aday değil.
        store.create_batch(
            rows[:1], def_bundle=_bundle(), label="calisan", batch_id="calisan",
            now=now - 20 * day, priority=10, reuse=False,
        )
        running = store.claim(limit=1, worker_id="w-test", lease_s=10 * day, now=now - 20 * day + 7)
        assert len(running) == 1 and running[0]["batch_id"] == "calisan"

        dry = purge_batches(store, older_than_days=5, runs_root=runs_root, dry_run=True, now=now)
        assert dry["dry_run"] is True and dry["deleted"] == [] and dry["removed_dirs"] == []
        assert [c["batch_id"] for c in dry["candidates"]] == ["eski"]
        cand = dry["candidates"][0]
        assert cand["label"] == "eski etiket" and cand["total"] == 2
        assert cand["created_at"] == pytest.approx(now - 10 * day)
        assert cand["age_days"] == pytest.approx(10.0)
        assert cand["done"] == 2 and cand["pending"] == 0 and cand["counts"]["done"] == 2
        # Deneme modu hiçbir şeyi silmez.
        assert store.get_batch("eski") is not None
        assert (runs_root / "eski" / "summaries" / "s.json").is_file()

        done = purge_batches(store, older_than_days=5, runs_root=runs_root, dry_run=False, now=now)
        assert done["dry_run"] is False
        assert [c["batch_id"] for c in done["candidates"]] == ["eski"]
        assert done["deleted"] == ["eski"]
        assert done["removed_dirs"] == [str(runs_root / "eski")]
        assert store.get_batch("eski") is None and store.list_jobs(batch_id="eski") == []
        assert not (runs_root / "eski").exists()
        for name in ("yeni", "bekleyen", "calisan"):
            assert store.get_batch(name) is not None
            assert (runs_root / name).is_dir()
        assert (outside / "koru.txt").read_text(encoding="utf-8") == "koru"
        # İkinci tur: aday kalmadı.
        again = purge_batches(store, older_than_days=5, runs_root=runs_root, dry_run=False, now=now)
        assert again["candidates"] == [] and again["deleted"] == [] and again["removed_dirs"] == []


def test_purge_batches_runs_root_safety_status_filter_and_missing_dir(tmp_path: Path) -> None:
    """``runs_root`` dışı korunur, olmayan dizin sessiz atlanır, durum süzgeci toplamı tutmalı."""
    now = 1_700_000_000.0
    day = 86400.0
    runs_root = tmp_path / "runs"
    runs_root.mkdir()
    # Dışarıdaki dizin: batch_id "../kacis" → safe_name "kacis"; dışarıdaki asla silinmez.
    outside = tmp_path / "kacis"
    outside.mkdir()
    (outside / "koru.txt").write_text("koru", encoding="utf-8")
    with QueueStore(tmp_path / "q.sqlite3") as store:
        store.set_default_def(_bundle())
        rows = generate_batch(_AXES3, seed=42)
        # 1) runs_root=None: parti silinir ama koşum dizinine dokunulmaz.
        (runs_root / "korunan").mkdir()
        store.create_batch(
            rows[:1], def_bundle=_bundle(), label="korunan", batch_id="korunan",
            now=now - 10 * day,
        )
        assert store.cancel_batch("korunan", now=now - 10 * day + 1) == 1
        no_root = purge_batches(store, older_than_days=5, dry_run=False, now=now)
        assert no_root["deleted"] == ["korunan"] and no_root["removed_dirs"] == []
        assert (runs_root / "korunan").is_dir()
        # 2) Durum süzgeci: 1 done + 1 failed parti yalnız statuses=("done",) ile aday olmaz.
        store.create_batch(
            rows[:2], def_bundle=_bundle(), label="karisik", batch_id="karisik",
            now=now - 10 * day, reuse=False,
        )
        claimed = store.claim(limit=10, worker_id="w-test", lease_s=60.0, now=now - 10 * day + 5)
        assert len(claimed) == 2 and all(j["batch_id"] == "karisik" for j in claimed)
        assert store.complete(
            claimed[0]["id"], lease_token=claimed[0]["lease_token"],
            summary=_summary(claimed[0]["scenario_id"]), now=now - 10 * day + 6,
        )
        state = store.fail(
            claimed[1]["id"], lease_token=claimed[1]["lease_token"], error="deneme hatası",
            retry=False, now=now - 10 * day + 6,
        )
        assert state == "failed"
        only_done = purge_batches(
            store, older_than_days=5, statuses=("done",), dry_run=True, now=now
        )
        assert only_done["candidates"] == []
        both = purge_batches(
            store, older_than_days=5, statuses=("done", "failed"), dry_run=True, now=now
        )
        assert [c["batch_id"] for c in both["candidates"]] == ["karisik"]
        # 3) Yol geçişi denemesi + dizini olmayan + dizini olan partiler.
        for bid in ("../kacis", "dizinsiz"):
            store.create_batch(
                rows[:1], def_bundle=_bundle(), label=bid, batch_id=bid, now=now - 10 * day,
                reuse=False,
            )
            assert store.cancel_batch(bid, now=now - 10 * day + 1) == 1
        (runs_root / "dizinli").mkdir()
        (runs_root / "dizinli" / "summaries").mkdir()
        store.create_batch(
            rows[:1], def_bundle=_bundle(), label="dizinli", batch_id="dizinli",
            now=now - 10 * day, reuse=False,
        )
        assert store.cancel_batch("dizinli", now=now - 10 * day + 1) == 1
        result = purge_batches(
            store, older_than_days=5, runs_root=runs_root, dry_run=False, now=now
        )
        assert sorted(result["deleted"]) == ["../kacis", "dizinli", "dizinsiz", "karisik"]
        # Yalnız runs_root/dizinli vardı ve silindi; dışarıdaki kacis ve korunan dizini durur.
        assert result["removed_dirs"] == [str(runs_root / "dizinli")]
        assert not (runs_root / "dizinli").exists()
        assert not (runs_root / "kacis").exists()
        assert (outside / "koru.txt").read_text(encoding="utf-8") == "koru"
        assert (runs_root / "korunan").is_dir()
        # Hata yolları.
        with pytest.raises(ValueError, match="bilinmeyen durum"):
            purge_batches(store, statuses=("done", "ufo"))
        with pytest.raises(ValueError, match="negatif"):
            purge_batches(store, older_than_days=-1)


# --------------------------------------------------------------- prune_telemetry


def test_prune_telemetry_candidates_dry_run_then_delete(tmp_path: Path) -> None:
    """Yalnız eski ``.csv``/``.csv.gz`` telemetri aday; dry-run silmez, uygula siler."""
    now = 1_700_000_000.0
    day = 86400.0
    runs_root = tmp_path / "runs"
    files = {
        "B1": ["a.csv", "b.csv.gz", "notes.txt"],
        "B2": ["eski.csv", "summary.json", "yeni.csv"],
    }
    for batch_dir, names in files.items():
        telemetry = runs_root / batch_dir / "telemetry"
        telemetry.mkdir(parents=True)
        for name in names:
            target = telemetry / name
            target.write_bytes(b"x" * 1000)
            age = 1 * day if name == "yeni.csv" else 6 * day
            os.utime(target, (now - age, now - age))
    # Kök altındaki başka bir CSV (telemetry dizini değil) ve kök dışı dosya kapsam dışı.
    stray = runs_root / "B1" / "disarida.csv"
    stray.write_bytes(b"x" * 500)
    os.utime(stray, (now - 30 * day, now - 30 * day))
    outside = tmp_path / "kacis"
    outside.mkdir()
    (outside / "koru.csv").write_bytes(b"x" * 500)
    os.utime(outside / "koru.csv", (now - 30 * day, now - 30 * day))

    expected = [
        str(runs_root / "B1" / "telemetry" / "a.csv"),
        str(runs_root / "B1" / "telemetry" / "b.csv.gz"),
        str(runs_root / "B2" / "telemetry" / "eski.csv"),
    ]
    dry = prune_telemetry(runs_root, older_than_days=5, dry_run=True, now=now)
    assert dry["dry_run"] is True
    assert dry["runs_root"] == str(runs_root)
    assert dry["candidates"] == expected
    assert dry["deleted"] == []
    assert dry["freed_bytes"] == 3000  # dry-run'da da adayların toplam boyutu
    for path in expected:
        assert Path(path).is_file()

    applied = prune_telemetry(runs_root, older_than_days=5, dry_run=False, now=now)
    assert applied["dry_run"] is False
    assert applied["candidates"] == expected
    assert applied["deleted"] == expected
    assert applied["freed_bytes"] == 3000
    for path in expected:
        assert not Path(path).exists()
    # Kapsam dışı ve yeni dosyalar kalır.
    assert (runs_root / "B2" / "telemetry" / "summary.json").is_file()
    assert (runs_root / "B2" / "telemetry" / "yeni.csv").is_file()
    assert (runs_root / "B1" / "telemetry" / "notes.txt").is_file()
    assert stray.is_file() and (outside / "koru.csv").is_file()
    # İkinci tur: aday kalmadı.
    again = prune_telemetry(runs_root, older_than_days=5, dry_run=False, now=now)
    assert again["candidates"] == [] and again["deleted"] == [] and again["freed_bytes"] == 0
    # Varsayılan eşik 7 gün: kalan 1 günlük telemetri aday değil.
    default = prune_telemetry(runs_root, now=now)
    assert default["dry_run"] is True and default["candidates"] == []
    # Hata yolları: olmayan kök, dosya kökü, negatif eşik.
    with pytest.raises(ValueError, match="runs_root"):
        prune_telemetry(tmp_path / "yok", older_than_days=5, now=now)
    with pytest.raises(ValueError, match="runs_root"):
        prune_telemetry(runs_root / "B2" / "telemetry" / "summary.json", now=now)
    with pytest.raises(ValueError, match="negatif"):
        prune_telemetry(runs_root, older_than_days=-1, now=now)


# --------------------------------------------------------------- CLI


def test_cli_stats_json_and_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``stats --json`` saf JSON; metin özeti Türkçe; olmayan kuyruk dosyası şemayla kurulur."""
    q = tmp_path / "yeni" / "q.sqlite3"
    rc = main(["stats", "--queue", str(q), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"]["total"] == 0 and payload["counts"]["pending"] == 0
    assert payload["path"] == str(q)
    assert q.is_file()  # stats, olmayan kuyruk dosyasını şemayla oluşturur
    assert main(["stats", "--queue", str(q)]) == 0
    text = capsys.readouterr().out
    assert "Kuyruk:" in text and "toplam 0" in text and "bekleyen 0" in text
    with QueueStore(q) as store:
        store.set_default_def(_bundle())
        enqueue_generated(store, label="kucuk", preset="small")
    assert main(["stats", "--queue", str(q), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"]["pending"] == 72 and payload["counts"]["total"] == 72
    assert main(["stats", "--queue", str(q)]) == 0
    text = capsys.readouterr().out
    assert "toplam 72" in text and "bekleyen 72" in text and "tam başarı oranı" in text
    assert main(["olmayan-komut"]) == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_cli_enqueue_csv_and_generate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """CLI: eksik CSV → 2; CSV ekleme/hatalı satır raporu; --no-enqueue; preset/eksen/weighted."""
    q = tmp_path / "q.sqlite3"
    with QueueStore(q) as store:
        store.set_default_def(_bundle())
    rc = main([
        "enqueue-csv", "--queue", str(q), "--csv", str(tmp_path / "yok.csv"), "--label", "x",
    ])
    assert rc == 2
    captured = capsys.readouterr()
    assert "Hata:" in captured.err and "bulunamadı" in captured.err
    rows = generate_batch(_AXES3, seed=42)
    csv_file = tmp_path / "senaryolar.csv"
    csv_file.write_bytes(rows_to_csv(rows).encode("utf-8-sig") + _BAD_CSV_ROW.encode("utf-8"))
    rc = main([
        "enqueue-csv", "--queue", str(q), "--csv", str(csv_file), "--label", "csv-cli",
        "--notes", "cli notu", "--max-errors-shown", "5",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Parti " in out and "csv-cli" in out
    assert "3 geçerli satır" in out and "3 bekleyen" in out
    assert "4 toplam satır · 1 hatalı" in out
    assert "satır 5 (bozuk)" in out and "wind_speed_kt" in out
    with QueueStore(q) as store:
        batches = store.list_batches()
        assert len(batches) == 1 and batches[0]["label"] == "csv-cli"
        assert batches[0]["notes"] == "cli notu" and batches[0]["counts"]["pending"] == 3
    # --no-enqueue: parti eklenir, bekleyenler iptal edilir.
    rc = main([
        "enqueue-csv", "--queue", str(q), "--csv", str(csv_file), "--label", "csv-iptal",
        "--no-enqueue", "--no-reuse",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "0 bekleyen" in out and "kuyruğa alınmadı" in out
    with QueueStore(q) as store:
        assert store.stats()["counts"]["canceled"] == 3
    # --preset small → 72; özel eksenler → 240; weighted + count → 5.
    rc = main([
        "enqueue-generate", "--queue", str(q), "--label", "gen-kucuk",
        "--preset", "small", "--seed", "7",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "72 satır (tahmin 72)" in out and "72 bekleyen" in out and "mod=factorial" in out
    rc = main([
        "enqueue-generate", "--queue", str(q), "--label", "gen-ozel",
        "--speeds", "0,20", "--failures", "none,engine",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "240 satır (tahmin 240)" in out and "hız 2 × yön 5 × kütle 4 × CG 3" in out
    rc = main([
        "enqueue-generate", "--queue", str(q), "--label", "gen-agirlikli",
        "--preset", "small", "--mode", "weighted", "--count", "5",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "5 satır (tahmin 5)" in out and "mod=weighted" in out
    with QueueStore(q) as store:
        assert store.stats()["counts"]["pending"] == 3 + 72 + 240 + 5
        by_label = {b["label"]: b for b in store.list_batches()}
        assert by_label["gen-kucuk"]["seed"] == 7 and by_label["gen-kucuk"]["mode"] == "factorial"
        assert by_label["gen-kucuk"]["axes"]["speeds_kt"] == [0.0, 20.0, 40.0]
        assert by_label["gen-agirlikli"]["mode"] == "weighted"
        assert by_label["gen-agirlikli"]["meta"]["estimate_total"] == 5
    # Tanım dosyası + seçenek bayrakları CLI'dan partiye yansır.
    custom_ap = {"name": "cli_ozel", "gains": {"fw_throttle_kp": 0.55}}
    ap_file = tmp_path / "ap.json"
    ap_file.write_text(json.dumps(custom_ap), encoding="utf-8")
    rc = main([
        "enqueue-generate", "--queue", str(q), "--label", "gen-def", "--preset", "small",
        "--autopilot-def", str(ap_file), "--no-twin-commands", "--cruise-speedup", "2.0",
    ])
    assert rc == 0
    capsys.readouterr()
    with QueueStore(q) as store:
        gen_def = next(b for b in store.list_batches() if b["label"] == "gen-def")
        full = store.get_batch(gen_def["batch_id"])
        assert full is not None
        assert full["def_bundle"]["autopilot_def"] == custom_ap
        assert full["def_bundle"]["aircraft_def"] == _bundle()["aircraft_def"]
        assert full["options"] == {"use_twin_commands": False, "cruise_speedup": 2.0}
        assert full["def_hash"] != def_bundle_hash(_bundle())
    # Hatalı kullanım/veri → 2 + Türkçe Hata satırı.
    rc = main([
        "enqueue-generate", "--queue", str(q), "--label", "x", "--preset", "small",
        "--mode", "weighted",
    ])
    assert rc == 2 and "Hata:" in capsys.readouterr().err
    rc = main(["enqueue-generate", "--queue", str(q), "--label", "x", "--speeds", "abc"])
    assert rc == 2 and "Hata:" in capsys.readouterr().err
    rc = main([
        "enqueue-generate", "--queue", str(q), "--label", "x", "--preset", "small",
        "--weights-file", str(tmp_path / "agirlik-yok.json"),
    ])
    assert rc == 2 and "bulunamadı" in capsys.readouterr().err


def test_cli_purge_requires_mode_flag_and_applies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``purge``: bayraksız/çift bayrak → 2; ``--dry-run`` → 0 silmez; ``--yes`` → 0 siler."""
    now = time.time()
    day = 86400.0
    q = tmp_path / "q.sqlite3"
    runs_root = tmp_path / "runs"
    (runs_root / "eski").mkdir(parents=True)
    (runs_root / "eski" / "x.txt").write_text("x", encoding="utf-8")
    with QueueStore(q) as store:
        store.set_default_def(_bundle())
        rows = generate_batch(_AXES3, seed=42)
        store.create_batch(
            rows[:2], def_bundle=_bundle(), label="eski", batch_id="eski", now=now - 10 * day
        )
        assert store.cancel_batch("eski", now=now - 10 * day + 1) == 2
        store.create_batch(
            rows[:1], def_bundle=_bundle(), label="taze", batch_id="taze", now=now - 1 * day,
            reuse=False,
        )
        assert store.cancel_batch("taze", now=now - day + 1) == 1
    rc = main(["purge", "--queue", str(q), "--older-than-days", "5"])
    assert rc == 2
    captured = capsys.readouterr()
    assert "Hata:" in captured.err and "--dry-run" in captured.err
    rc = main(["purge", "--queue", str(q), "--dry-run", "--yes"])
    assert rc == 2 and "birlikte" in capsys.readouterr().err
    rc = main(["purge", "--queue", str(q), "--older-than-days", "-1", "--dry-run"])
    assert rc == 2 and "negatif" in capsys.readouterr().err
    rc = main(["purge", "--queue", str(q), "--statuses", "done,ufo", "--dry-run"])
    assert rc == 2 and "bilinmeyen durum" in capsys.readouterr().err
    # Deneme: yalnız aday raporu, silme yok.
    rc = main([
        "purge", "--queue", str(q), "--older-than-days", "5",
        "--runs-root", str(runs_root), "--dry-run",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "1 aday parti" in out and "eski" in out and "hiçbir şey silinmedi" in out
    assert "2 iş (done 0, failed 0, canceled 2)" in out
    with QueueStore(q) as store:
        assert store.get_batch("eski") is not None
    assert (runs_root / "eski" / "x.txt").is_file()
    # --yes: partiyi + koşum dizinini siler; taze parti kalır.
    rc = main([
        "purge", "--queue", str(q), "--older-than-days", "5",
        "--runs-root", str(runs_root), "--yes",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "1 aday parti · 1 parti silindi · 1 koşum dizini kaldırıldı" in out
    assert "silindi: eski" in out
    with QueueStore(q) as store:
        assert store.get_batch("eski") is None and store.get_batch("taze") is not None
    assert not (runs_root / "eski").exists()
    # Aday kalmayınca --yes yine 0.
    rc = main(["purge", "--queue", str(q), "--older-than-days", "5", "--yes"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "0 aday parti · 0 parti silindi" in out


def test_cli_prune_telemetry_requires_mode_flag_and_applies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``prune-telemetry``: bayraksız/çift bayrak → 2; ``--dry-run`` → 0 silmez; ``--yes`` siler."""
    now = time.time()
    day = 86400.0
    runs_root = tmp_path / "runs"
    telemetry = runs_root / "B1" / "telemetry"
    telemetry.mkdir(parents=True)
    old = telemetry / "eski.csv"
    fresh = telemetry / "yeni.csv"
    old.write_bytes(b"a" * 2048)
    fresh.write_bytes(b"b" * 2048)
    os.utime(old, (now - 10 * day, now - 10 * day))
    os.utime(fresh, (now - day, now - day))
    rc = main(["prune-telemetry", "--runs-root", str(runs_root), "--older-than-days", "5"])
    assert rc == 2
    captured = capsys.readouterr()
    assert "Hata:" in captured.err and "--dry-run" in captured.err
    rc = main([
        "prune-telemetry", "--runs-root", str(runs_root), "--older-than-days", "5",
        "--dry-run", "--yes",
    ])
    assert rc == 2 and "birlikte" in capsys.readouterr().err
    rc = main([
        "prune-telemetry", "--runs-root", str(tmp_path / "yok"), "--older-than-days", "5",
        "--dry-run",
    ])
    assert rc == 2 and "Hata:" in capsys.readouterr().err
    rc = main([
        "prune-telemetry", "--runs-root", str(runs_root), "--older-than-days", "5", "--dry-run",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "1 telemetri dosyası aday" in out and "MB" in out and "dry-run" in out
    assert "eski.csv" in out and "yeni.csv" not in out
    assert old.is_file() and fresh.is_file()
    rc = main([
        "prune-telemetry", "--runs-root", str(runs_root), "--older-than-days", "5", "--yes",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "1 telemetri dosyası aday" in out and "MB" in out and "silindi" in out
    assert "silindi: " in out
    assert not old.exists() and fresh.is_file()
    # Aday kalmayınca --yes yine 0.
    rc = main([
        "prune-telemetry", "--runs-root", str(runs_root), "--older-than-days", "5", "--yes",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "0 telemetri dosyası aday" in out and "silindi" in out
