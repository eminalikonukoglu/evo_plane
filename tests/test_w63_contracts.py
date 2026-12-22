"""W6.3 sözleşme testleri: ``batch_row`` ve ``queue_job`` yardımcı biçimleri (A10 QA).

İki yeni donmuş şemayı GERÇEK üretici çıktılarıyla doğrular:

1. ``batch_row`` — A3'ün ``generate_batch`` + ``row_to_csv_dict`` /
   ``rows_to_csv`` / ``parse_csv`` turu: varsayılan 1500 satır, özel eksenler,
   formül kaçışlı ``label``/``notes``, kanonik olmayan ``phases_json``, boş
   ``probability`` / ``payload_margin_kg`` hâlleri.
2. ``queue_job`` — A1'in ``QueueStore`` kuyruk akışı: ``list_jobs`` özetleri
   ve ``get_job`` tam kaydı; pending, running, done, canceled, failed,
   infra_failure ve reused durumları.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from engine.store import INFRA_FAILURE_ERROR, JOB_OUTCOMES, JOB_STATUSES, QueueStore
from scenarios.batch import (
    CSV_COLUMNS,
    BatchRow,
    generate_batch,
    parse_csv,
    row_to_csv_dict,
    rows_to_csv,
)

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_DIR: Path = REPO_ROOT / "contracts" / "schemas"
EXAMPLE_DIR: Path = REPO_ROOT / "contracts" / "examples"

#: Testlerde kullanılan tanım paketi (kuyruk işi üreticisi için sabit bağlam).
DEF_BUNDLE: dict[str, Any] = {
    "aircraft_def": {"aircraft_id": "f16"},
    "autopilot_def": {"name": "x", "gains": {}},
    "options": {"use_twin_commands": False, "cruise_speedup": 2.0},
}

#: Küçük eksen: 4 satır üretir (2 hız × none + engine), ilk 3'ü kullanılır.
SMALL_AXES: dict[str, Any] = {
    "speeds_kt": [0.0, 20.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none", "engine"],
    "severities": [1.0],
    "onset_phases": None,
}

#: ``queue_job`` şemasının zorunlu çekirdek alanları (list_jobs + get_job ortak).
CORE_QUEUE_FIELDS: tuple[str, ...] = (
    "id",
    "batch_id",
    "scenario_id",
    "label",
    "notes",
    "probability",
    "priority",
    "status",
    "attempts",
    "max_attempts",
    "worker_id",
    "reused",
    "outcome",
    "max_g",
    "failure_reasons",
    "wall_s",
    "error",
    "created_at",
    "started_at",
    "finished_at",
    "updated_at",
    "scenario_brief",
    "cancel_requested",
    "infra_failure",
)

#: Yalnız ``get_job`` tam kaydında bulunan isteğe bağlı alanlar.
GET_JOB_EXTRA_FIELDS: tuple[str, ...] = (
    "scenario_hash",
    "def_hash",
    "scenario",
    "summary",
    "run_dir",
)


def _load_json(path: Path) -> dict[str, Any]:
    """Verilen JSON dosyasını UTF-8 olarak okuyup sözlük döndürür."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _schema_errors(stem: str, instance: dict[str, Any]) -> list[str]:
    """``instance`` için draft 2020-12 şema hatalarını okunur satırlara çevirir."""
    schema = _load_json(SCHEMA_DIR / f"{stem}.schema.json")
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(instance), key=lambda err: list(err.path))
    return [
        f"{'/'.join(map(str, err.path)) or '<root>'}: {err.message}" for err in errors
    ]


def _assert_valid(stem: str, instance: dict[str, Any], label: str = "") -> None:
    """Örneğin ``stem`` şemasına uyduğunu doğrular; hataları tek iletide toplar."""
    problems = _schema_errors(stem, instance)
    assert not problems, f"{stem} ({label}) şemaya uymuyor:\n" + "\n".join(problems)


@pytest.fixture()
def queue_store(tmp_path: Path) -> Iterator[QueueStore]:
    """Geçici kuyruk dosyasıyla açılmış ``QueueStore`` (kapanışta bağlantı kapanır)."""
    with QueueStore(tmp_path / "queue.sqlite3") as store:
        yield store


# ------------------------------------------------------------------ şema sözleşmeleri


def test_batch_row_schema_pins_csv_columns() -> None:
    """batch_row şeması CSV_COLUMNS'un 18 kolonunu birebir zorunlu metin olarak tutar."""
    schema = _load_json(SCHEMA_DIR / "batch_row.schema.json")
    assert schema["x-version"] == "1.0.0"
    assert schema["title"] == "batch_row"
    assert schema["additionalProperties"] is False
    assert tuple(schema["required"]) == CSV_COLUMNS
    assert tuple(schema["properties"]) == CSV_COLUMNS
    assert len(CSV_COLUMNS) == 18
    for column, spec in schema["properties"].items():
        assert spec["type"] == "string", f"{column} metin (string) olmalı"
    description = schema["description"]
    for agent in ("A3", "A1", "A10"):
        assert agent in description, f"şema açıklamasında {agent} kimliği eksik"


def test_queue_job_schema_enums_match_store() -> None:
    """queue_job şeması zorunlu çekirdeği ve JOB_STATUSES/JOB_OUTCOMES enum'larını pinler."""
    schema = _load_json(SCHEMA_DIR / "queue_job.schema.json")
    assert schema["x-version"] == "1.0.0"
    assert schema["title"] == "queue_job"
    assert schema["additionalProperties"] is True
    assert tuple(schema["required"]) == CORE_QUEUE_FIELDS
    assert tuple(schema["properties"]["status"]["enum"]) == JOB_STATUSES
    assert schema["properties"]["outcome"]["enum"] == [*JOB_OUTCOMES, None]
    for field in GET_JOB_EXTRA_FIELDS:
        assert field in schema["properties"], f"get_job ek alanı şemada yok: {field}"
    brief_schema = schema["properties"]["scenario_brief"]
    assert brief_schema["additionalProperties"] is True
    description = schema["description"]
    for agent in ("A1", "A9", "A10"):
        assert agent in description, f"şema açıklamasında {agent} kimliği eksik"


# ------------------------------------------------------------------ batch_row (A3 CSV)


def test_batch_row_default_axis_rows_validate() -> None:
    """Varsayılan 1500 satırın tamamı row_to_csv_dict çıktısıyla şemayı geçmelidir."""
    rows = generate_batch(seed=42)
    assert len(rows) == 1500
    schema = _load_json(SCHEMA_DIR / "batch_row.schema.json")
    validator = Draft202012Validator(schema)
    problems: list[str] = []
    for index, row in enumerate(rows):
        csv_dict = row_to_csv_dict(row)
        assert list(csv_dict) == list(CSV_COLUMNS), f"satır {index}: kolon düzeni farklı"
        assert len(csv_dict) == 18
        for err in validator.iter_errors(csv_dict):
            where = "/".join(map(str, err.path)) or "<root>"
            problems.append(f"satır {index} ({row.scenario_id}) {where}: {err.message}")
    assert not problems, "varsayılan eksen satırları şemaya uymuyor:\n" + "\n".join(problems[:20])


def test_batch_row_custom_axes_and_formula_escape_validate() -> None:
    """Özel eksen, formül kaçışı, kanonik olmayan phases_json ve boş hücreler geçerli."""
    axes: dict[str, Any] = {
        "speeds_kt": [30.0],
        "directions_deg": [270.0],
        "mass_fractions": [1.2, 0.5],
        "cg_offsets_m": [-0.05],
        "failure_types": ["engine"],
        "severities": [0.8],
        "onset_phases": ["descent"],
    }
    rows = generate_batch(axes, seed=9)
    assert len(rows) == 2
    for row in rows:
        _assert_valid("batch_row", row_to_csv_dict(row), row.scenario_id)

    overloaded, light = rows
    overloaded_dict = row_to_csv_dict(overloaded)
    assert overloaded_dict["payload_margin_kg"] == "2400.0"
    assert overloaded_dict["failure_onset_phase"] == "descent"
    assert overloaded_dict["failure_severity"] == "0.8"
    assert overloaded_dict["phases_json"] == ""  # kanonik fazlar → boş hücre
    assert row_to_csv_dict(light)["payload_margin_kg"] == ""

    # Özel label/notes (formül kaçışı), kanonik olmayan fazlar, boş probability.
    scenario = dict(overloaded.scenario)
    scenario["phases"] = [
        {"name": "takeoff", "duration_s": 30.0},
        {"name": "cruise", "duration_s": 120.0, "altitude_ft": 20000.0},
    ]
    custom = BatchRow(
        scenario=scenario,
        label="=SUM(A1)",
        notes="+cmd|' /C calc'!A0",
        probability=None,
    )
    custom_dict = row_to_csv_dict(custom)
    assert custom_dict["label"] == "'=SUM(A1)"
    assert custom_dict["notes"] == "'+cmd|' /C calc'!A0"
    assert custom_dict["probability"] == ""
    assert custom_dict["payload_margin_kg"] == "2400.0"
    assert json.loads(custom_dict["phases_json"]) == scenario["phases"]
    _assert_valid("batch_row", custom_dict, "özel satır")


def test_batch_row_schema_rejects_malformed_rows() -> None:
    """Şema eksik/fazla kolonu ve sayı/boolean metni olmayan hücreyi reddeder."""
    row = row_to_csv_dict(generate_batch(seed=42)[0])
    missing = {key: value for key, value in row.items() if key != "seed"}
    assert _schema_errors("batch_row", missing)
    assert _schema_errors("batch_row", {**row, "extra_column": "x"})
    assert _schema_errors("batch_row", {**row, "mass_kg": "on iki bin"})
    assert _schema_errors("batch_row", {**row, "wind_shear_enabled": "evet"})


def test_batch_row_csv_roundtrip_preserves_dicts() -> None:
    """rows_to_csv → parse_csv → row_to_csv_dict turu aynı düz sözlükleri geri verir."""
    default_rows = generate_batch(seed=42)[:3]
    generation = generate_batch(
        {
            "speeds_kt": [30.0],
            "directions_deg": [270.0],
            "mass_fractions": [1.2],
            "cg_offsets_m": [0.05],
            "failure_types": ["engine"],
            "severities": [0.8],
            "onset_phases": ["descent"],
        },
        seed=9,
    )
    custom_scenario = dict(generation[0].scenario)
    custom_scenario["phases"] = [
        {"name": "takeoff", "duration_s": 30.0},
        {"name": "cruise", "duration_s": 120.0, "altitude_ft": 20000.0},
    ]
    custom_row = BatchRow(
        scenario=custom_scenario,
        label="=SUM(A1)",
        notes="@SUM(B1)",
        probability=None,
    )
    rows = [*default_rows, custom_row]
    csv_text = rows_to_csv(rows)

    result = parse_csv(csv_text)
    assert result.ok, f"CSV turu hatalı satır üretti: {result.errors}"
    assert result.total_rows == len(rows)
    assert len(result.rows) == len(rows)
    for original, parsed in zip(rows, result.rows, strict=True):
        before = row_to_csv_dict(original)
        after = row_to_csv_dict(parsed)
        assert after == before, f"{original.scenario_id}: tur farkı"
        _assert_valid("batch_row", after, original.scenario_id)


# ------------------------------------------------------------------ queue_job (A1 kuyruk)


def test_queue_job_pending_brief_and_full_record_validate(queue_store: QueueStore) -> None:
    """list_jobs özetleri ve get_job tam kaydı pending hâlde şemayı geçmelidir."""
    rows = generate_batch(SMALL_AXES, seed=7)[:3]
    created = queue_store.create_batch(
        rows, def_bundle=DEF_BUNDLE, label="W6.3 test", notes="bekleyen işler"
    )
    assert created["count"] == 3

    briefs = queue_store.list_jobs(batch_id=created["batch_id"])
    assert len(briefs) == 3
    for brief in briefs:
        _assert_valid("queue_job", brief, f"list_jobs özeti id={brief.get('id')}")
        assert set(CORE_QUEUE_FIELDS) <= set(brief)
        assert brief["status"] == "pending"
        assert brief["outcome"] is None
        assert brief["max_g"] is None
        assert brief["worker_id"] is None
        assert brief["started_at"] is None
        assert brief["finished_at"] is None
        assert brief["failure_reasons"] == []
        assert brief["reused"] is False
        assert brief["cancel_requested"] is False
        assert brief["infra_failure"] is False

    schema = _load_json(SCHEMA_DIR / "queue_job.schema.json")
    brief_required = set(schema["properties"]["scenario_brief"]["required"])
    for brief in briefs:
        job = queue_store.get_job(brief["id"])
        assert job is not None
        _assert_valid("queue_job", job, f"get_job id={brief['id']}")
        assert set(CORE_QUEUE_FIELDS) <= set(job)
        assert set(GET_JOB_EXTRA_FIELDS) <= set(job)
        nullable_fields = (
            "outcome",
            "max_g",
            "worker_id",
            "started_at",
            "finished_at",
            "error",
            "summary",
            "run_dir",
        )
        for field in nullable_fields:
            assert job[field] is None, f"pending işte {field} null olmalı"
        assert brief_required <= set(job["scenario_brief"])
        assert job["scenario"]["scenario_id"] == job["scenario_id"]
        _assert_valid("scenario", job["scenario"], f"get_job senaryosu id={job['id']}")


def test_queue_job_running_and_done_states_validate(queue_store: QueueStore) -> None:
    """claim sonrası running, complete sonrası done kayıtları şemayı geçmelidir."""
    rows = generate_batch(SMALL_AXES, seed=7)[:3]
    created = queue_store.create_batch(rows, def_bundle=DEF_BUNDLE)
    claimed = queue_store.claim(limit=1, worker_id="worker-w63", aging_s=0.0)
    assert len(claimed) == 1
    job_id = claimed[0]["id"]
    sid = claimed[0]["scenario_id"]

    running = queue_store.get_job(job_id)
    assert running is not None
    _assert_valid("queue_job", running, "running")
    assert running["status"] == "running"
    assert running["attempts"] == 1
    assert running["worker_id"] == "worker-w63"
    assert running["started_at"] is not None
    assert running["finished_at"] is None
    assert running["outcome"] is None
    assert running["summary"] is None
    assert running["run_dir"] is None

    summary = {
        "scenario_id": sid,
        "tier": 1,
        "outcome": "full_success",
        "max_g": 2.5,
        "failure_reasons": [],
        "tailstrike": False,
    }
    completed = queue_store.complete(
        job_id,
        lease_token=claimed[0]["lease_token"],
        summary=summary,
        run_dir="runs/x",
        wall_s=7.5,
    )
    assert completed is True

    done = queue_store.get_job(job_id)
    assert done is not None
    _assert_valid("queue_job", done, "done")
    assert done["status"] == "done"
    assert done["outcome"] == "full_success"
    assert done["max_g"] == 2.5
    assert done["failure_reasons"] == []
    assert done["wall_s"] == 7.5
    assert done["run_dir"] == "runs/x"
    assert done["summary"] == summary
    assert done["error"] is None
    assert done["infra_failure"] is False
    assert done["started_at"] is not None
    assert done["finished_at"] is not None
    assert done["started_at"] <= done["finished_at"]
    for brief in queue_store.list_jobs(batch_id=created["batch_id"]):
        _assert_valid("queue_job", brief, f"list_jobs done id={brief.get('id')}")


def test_queue_job_canceled_state_validates(queue_store: QueueStore) -> None:
    """cancel_batch sonrası canceled işlerin özeti ve tam kaydı geçerli olmalıdır."""
    rows = generate_batch(SMALL_AXES, seed=7)[:3]
    created = queue_store.create_batch(rows, def_bundle=DEF_BUNDLE)
    canceled = queue_store.cancel_batch(created["batch_id"])
    assert canceled == 3

    jobs = queue_store.list_jobs(batch_id=created["batch_id"])
    assert len(jobs) == 3
    for brief in jobs:
        _assert_valid("queue_job", brief, "canceled özet")
        assert brief["status"] == "canceled"
        assert brief["outcome"] is None
        assert brief["finished_at"] is not None
        full = queue_store.get_job(brief["id"])
        assert full is not None
        _assert_valid("queue_job", full, "canceled tam kayıt")
        assert full["status"] == "canceled"
        assert full["summary"] is None
        assert full["run_dir"] is None


def test_queue_job_infra_failure_state_validates(queue_store: QueueStore) -> None:
    """complete(infra_failure=True) sonrası işaretçi ve hata metni şemada geçerli olmalıdır."""
    rows = generate_batch(SMALL_AXES, seed=7)[:3]
    queue_store.create_batch(rows, def_bundle=DEF_BUNDLE)
    claimed = queue_store.claim(limit=1, worker_id="worker-w63", aging_s=0.0)
    assert len(claimed) == 1
    claim = claimed[0]
    summary = {
        "scenario_id": claim["scenario_id"],
        "tier": 1,
        "outcome": "failure",
        "max_g": 7.0,
        "failure_reasons": ["crash"],
        "tailstrike": False,
    }
    ok = queue_store.complete(
        claim["id"],
        lease_token=claim["lease_token"],
        summary=summary,
        run_dir=None,
        wall_s=1.25,
        infra_failure=True,
    )
    assert ok is True

    job = queue_store.get_job(claim["id"])
    assert job is not None
    _assert_valid("queue_job", job, "infra_failure tam kayıt")
    assert job["status"] == "done"
    assert job["infra_failure"] is True
    assert job["error"] == INFRA_FAILURE_ERROR
    assert job["outcome"] == "failure"
    assert job["failure_reasons"] == ["crash"]
    assert job["run_dir"] is None

    briefs = queue_store.list_jobs(batch_id=job["batch_id"])
    assert len(briefs) == 3
    for brief in briefs:
        _assert_valid("queue_job", brief, f"infra_failure özet id={brief.get('id')}")
    flagged = [brief for brief in briefs if brief["id"] == claim["id"]]
    assert len(flagged) == 1 and flagged[0]["infra_failure"] is True


def test_queue_job_failed_state_validates(queue_store: QueueStore) -> None:
    """Deneme hakkı biten iş ``failed`` durumu ve hata metniyle şemayı geçmelidir."""
    rows = generate_batch(SMALL_AXES, seed=7)[:3]
    queue_store.create_batch(rows, def_bundle=DEF_BUNDLE)
    first = queue_store.claim(limit=1, worker_id="worker-w63", aging_s=0.0)[0]
    state = queue_store.fail(
        first["id"], lease_token=first["lease_token"], error="runner çöktü", retry=True
    )
    assert state == "pending"  # ilk hata: tekrar hakkı var (max_attempts=2)
    second = queue_store.claim(limit=1, worker_id="worker-w63", aging_s=0.0)
    assert len(second) == 1 and second[0]["id"] == first["id"]
    state = queue_store.fail(
        second[0]["id"], lease_token=second[0]["lease_token"], error="runner yine çöktü", retry=True
    )
    assert state == "failed"

    job = queue_store.get_job(first["id"])
    assert job is not None
    _assert_valid("queue_job", job, "failed")
    assert job["status"] == "failed"
    assert job["attempts"] == 2
    assert job["error"] == "runner yine çöktü"
    assert job["finished_at"] is not None
    assert job["outcome"] is None
    assert job["summary"] is None


def test_queue_job_reused_state_validates(queue_store: QueueStore) -> None:
    """reuse ile kopyalanan done iş (reused=True, attempts=0, started_at=None) geçerlidir."""
    rows = generate_batch(SMALL_AXES, seed=7)[:3]
    queue_store.create_batch(rows, def_bundle=DEF_BUNDLE)
    claimed = queue_store.claim(limit=1, worker_id="worker-w63", aging_s=0.0)
    assert len(claimed) == 1
    ok = queue_store.complete(
        claimed[0]["id"],
        lease_token=claimed[0]["lease_token"],
        summary={
            "scenario_id": claimed[0]["scenario_id"],
            "tier": 1,
            "outcome": "full_success",
            "max_g": 2.5,
            "failure_reasons": [],
            "tailstrike": False,
        },
        wall_s=7.5,
    )
    assert ok is True

    second = queue_store.create_batch([rows[0]], def_bundle=DEF_BUNDLE, reuse=True)
    assert second["reused"] == 1
    briefs = queue_store.list_jobs(batch_id=second["batch_id"])
    assert len(briefs) == 1
    brief = briefs[0]
    _assert_valid("queue_job", brief, "reused özet")
    assert brief["status"] == "done"
    assert brief["reused"] is True
    assert brief["attempts"] == 0
    assert brief["started_at"] is None
    assert brief["outcome"] == "full_success"
    full = queue_store.get_job(brief["id"])
    assert full is not None
    _assert_valid("queue_job", full, "reused tam kayıt")
    assert full["reused"] is True
    assert full["summary"] is not None


# ------------------------------------------------------------------ örnek tazelik


def test_examples_match_real_producer_shapes() -> None:
    """İki yeni örnek, gerçek üretici çıktısının alan kümesini ve şemaları korur."""
    batch_example = _load_json(EXAMPLE_DIR / "batch_row.example.json")
    actual_row = row_to_csv_dict(generate_batch(seed=42)[0])
    assert set(batch_example) == set(actual_row) == set(CSV_COLUMNS)
    assert len(batch_example) == 18
    assert batch_example["scenario_id"] == actual_row["scenario_id"]
    assert batch_example["seed"] == actual_row["seed"]
    _assert_valid("batch_row", batch_example, "batch_row.example.json")

    queue_example = _load_json(EXAMPLE_DIR / "queue_job.example.json")
    _assert_valid("queue_job", queue_example, "queue_job.example.json")
    assert set(CORE_QUEUE_FIELDS) <= set(queue_example)
    assert set(GET_JOB_EXTRA_FIELDS) <= set(queue_example)
    assert queue_example["status"] in JOB_STATUSES
    assert queue_example["outcome"] in JOB_OUTCOMES
    _assert_valid("scenario", queue_example["scenario"], "örnek gömülü senaryo")
    assert queue_example["summary"] is not None
    _assert_valid("flight_summary", queue_example["summary"], "örnek gömülü özet")
    schema = _load_json(SCHEMA_DIR / "queue_job.schema.json")
    brief_required = set(schema["properties"]["scenario_brief"]["required"])
    assert set(queue_example["scenario_brief"]) == brief_required
