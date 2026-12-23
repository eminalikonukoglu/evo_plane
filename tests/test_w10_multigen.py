"""W10 çok-nesilli sürücü testleri (multigen + chain_state + CLI sözleşmeleri).

Kapsam:

* Gri bölge onayı: ``0 < margin ≤ z·SE`` → 2 ek bağımsız onay havuzu
  (``seed+1000``, ``seed+2000``) → terfi / "onay belirsiz" HOLD.
* Güvenlik vetoları: hard_landing / crash artışı, iniş G p90 > 3.0, tam başarı
  düşüşü → HOLD (onay havuzu koşulmaz).
* Gövde parmak izi tekrarı (``duplicate_airframe_of``) + tam tanım tekrarının
  önceliği.
* Resume: tam (terminal → yeni iş yok), yarım (kesinti → ``next_generation``),
  bozuk state (açık hata), eksik state, bozuk snapshot paketi → o nesil baştan.
* ``--init-from``: gen_000 atlanır, şampiyon verilen snapshot, ilk evrim gen_001.
* Slim paired (telemetri/snapshot yok), ``progress.json`` / ``run_state.json``,
  epok log satırı, ``cruise_speedup`` iletimi, ``audit_score`` (+ audit hatası),
  şampiyon zinciri skorlarının strateji girdisi + ``morph_round``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from orchestrator import multigen, run0
from orchestrator.chain_state import (
    RUN_STATE_FILENAME,
    load_run_state,
    save_run_state,
    snapshot_intact,
)
from orchestrator.multigen import (
    INCUMBENT_EVAL_DIRNAME,
    PROGRESS_FILENAME,
    RUN_REPORT_FILENAME,
    STOP_COMPLETED,
    STOP_PLATEAU,
    _aircraft_fingerprint,
    run_generations,
)
from orchestrator.state import EVENTS_FILENAME

FULL = "full_success"
PARTIAL = "partial_success"
FAIL = "failure"

Script = dict[int | tuple[int, str], tuple[tuple[Any, ...], ...]]


def _seed_of(scenario_id: str) -> int:
    """``m<seed>-<sıra>`` senaryo kimliğinden havuz tohumunu çözer."""
    return int(scenario_id.split("-", 1)[0][1:])


def _fake_summary(
    scenario_id: str,
    outcome: str,
    max_g: float,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """W10 flight_summary satırı: ``max_g_land`` / ``max_g_flight`` dolu."""
    row: dict[str, Any] = {
        "scenario_id": scenario_id,
        "tier": "tier1",
        "outcome": outcome,
        "max_g": max_g,
        "max_g_land": max_g,
        "max_g_flight": max_g,
        "failure_reasons": [],
        "tailstrike": False,
    }
    if extra:
        row.update(extra)
    return row


class _ScriptedRunner:
    """Tohuma (ve isteğe bağlı otopilot adına) göre script uygulayan dublör."""

    def __init__(
        self,
        workers: int,
        script: Script,
        fail_seeds: frozenset[int] = frozenset(),
    ) -> None:
        self.workers = workers
        self.script = script
        self.fail_seeds = fail_seeds
        self.calls: list[dict[str, Any]] = []

    def run(
        self,
        scenarios: list[dict],
        tag: str,
        autopilot_def: dict,
        use_twin_commands: bool = False,
        aircraft_def: dict | None = None,
        **kwargs: Any,
    ) -> list[dict]:
        """Çağrıyı kaydeder (cruise_speedup dâhil); script'i uygular."""
        assert scenarios, "koşum katmanı boş senaryo listesi almamalı"
        seed = _seed_of(str(scenarios[0]["scenario_id"]))
        name = str(autopilot_def.get("name", ""))
        self.calls.append(
            {
                "seed": seed,
                "scenario_ids": [str(item["scenario_id"]) for item in scenarios],
                "workers": self.workers,
                "tag": tag,
                "twin": bool(use_twin_commands),
                "name": name,
                "aircraft_def": aircraft_def,
                "cruise_speedup": kwargs.get("cruise_speedup"),
            }
        )
        if seed in self.fail_seeds:
            raise ValueError(f"sahte koşum çöktü (tohum {seed})")
        scripted = self.script.get((seed, name))
        if scripted is None:
            scripted = self.script[seed]
        assert len(scripted) == len(scenarios), "script/count uyumsuz"
        rows: list[dict[str, Any]] = []
        for item, entry in zip(scenarios, scripted, strict=True):
            outcome, max_g = entry[0], entry[1]
            extra = entry[2] if len(entry) > 2 else None
            rows.append(_fake_summary(str(item["scenario_id"]), outcome, max_g, extra))
        return rows


def _stub_run_flight() -> Any:
    """Şampiyon uçuşu taklit eden run_flight dublörü (küçük CSV yazar)."""

    def stub(
        scenario: dict,
        autopilot_def: dict,
        *,
        telemetry_path: Path | None = None,
        use_twin_commands: bool = False,
        aircraft_def: dict | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        del autopilot_def, use_twin_commands, aircraft_def, kwargs
        if telemetry_path is not None:
            telemetry_path.write_text(
                "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
                "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
                "0.0000,2,22000.0,20000.0,284.0,506.0,0.0,0.02,0.0,0.3,1.2,3.4\n",
                encoding="utf-8",
            )
        return {
            "outcome": "failure",
            "reasons": ["crash"],
            "max_g": 9.9,
            "flight_result": {"scenario_id": str(scenario["scenario_id"]), "tier": "tier1"},
        }

    return stub


def _install_stubs(
    monkeypatch: pytest.MonkeyPatch,
    script: Script,
    fail_seeds: frozenset[int] = frozenset(),
) -> list[_ScriptedRunner]:
    """Tier1Runner + run_flight stub'larını run0 modülüne bağlar."""
    created: list[_ScriptedRunner] = []

    def factory(workers: int) -> _ScriptedRunner:
        runner = _ScriptedRunner(workers, script, fail_seeds)
        created.append(runner)
        return runner

    monkeypatch.setattr(run0, "Tier1Runner", factory)
    monkeypatch.setattr(run0, "run_flight", _stub_run_flight())
    return created


def _read_events(out_root: Path) -> list[dict[str, Any]]:
    path = out_root / "artifacts" / EVENTS_FILENAME
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _events_by_name(events: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [record for record in events if record.get("event") == name]


def _promo(report: dict[str, Any], generation: int) -> dict[str, Any]:
    for record in report["generations"]:
        if record["generation"] == generation:
            return record["promotion"]
    raise AssertionError(f"gen_{generation:03d} kaydı yok")


# ------------------------------------------------------------------ gri bölge


def test_gray_zone_confirmed_by_two_pools_promotes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """0 < margin ≤ z·SE (b=1, c=0, n=2) → 2 onay havuzu → terfi + audit_score."""
    _install_stubs(
        monkeypatch,
        {
            700: ((FULL, 1.2), (FAIL, 1.2)),
            # Ana havuz: aday 2/2, şampiyon 1/2 → b=1, c=0; margin 0.3226 ≤ z·SE 0.5307
            701: ((FULL, 1.2), (FAIL, 1.2)),
            (701, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
            # Onay havuzu 1 (seed+1000=1700): aday 2/2 vs şampiyon 0/2
            1700: ((FAIL, 1.2), (FAIL, 1.2)),
            (1700, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
            # Onay havuzu 2 (seed+2000=2700)
            2700: ((FAIL, 1.2), (FAIL, 1.2)),
            (2700, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
            # Out-of-sample audit (seed+9000=9700, count=20)
            9700: tuple((FULL, 1.2) for _ in range(20)),
        },
    )

    report = run_generations(n_generations=2, count=2, base_seed=700, out_root=tmp_path)

    record = report["generations"][1]
    promotion = record["promotion"]
    assert promotion["decision"] == "promoted"
    assert promotion["gray"] is False
    assert promotion["confirm_pools"] == 2
    assert promotion["se"] == pytest.approx(0.3225806451612903)  # ana havuz SE'si
    assert promotion["paired_b"] == 1 and promotion["paired_c"] == 0
    assert promotion["paired_p_value"] == pytest.approx(0.5)  # McNemar b=1, c=0
    # Birleşik onay: her havuzda aday 1.0/1.55, şampiyon 0 → fark 0.645161, SE 0
    assert promotion["combined_margin"] == pytest.approx(1.0 / 1.55)
    assert promotion["combined_se"] == pytest.approx(0.0)
    assert promotion["candidate_score"] == pytest.approx(1.0 / 1.55)
    assert promotion["incumbent_score"] == pytest.approx(0.0)
    assert len(promotion["confirm_detail"]) == 2
    assert [pool["pool"] for pool in promotion["confirm_detail"]] == [1, 2]
    assert [pool["seed"] for pool in promotion["confirm_detail"]] == [1700, 2700]
    # Kayıt skoru adayın KENDİ (ana havuz) skoru; terfi onay havuzuyla verildi.
    assert record["score"] == pytest.approx(1.0 / 1.55)
    assert record["audit_score"] == pytest.approx(1.0 / 1.55)
    assert promotion["audit_score"] == pytest.approx(1.0 / 1.55)
    assert "audit_error" not in promotion
    assert report["champion"]["generation"] == 1
    # Onay havuzu çıktıları: <root>/confirm_eval/gen001_rK/{candidate,incumbent}
    for pool in (1, 2):
        base = tmp_path / "confirm_eval" / f"gen001_r{pool}"
        cand_dir = base / "candidate" / "artifacts" / "gen1_run"
        inc_dir = base / "incumbent" / "artifacts" / "gen1_run"
        assert json.loads((cand_dir / "flight_summaries.json").read_text(encoding="utf-8"))
        assert json.loads((inc_dir / "flight_summaries.json").read_text(encoding="utf-8"))
        # Slim koşum: snapshot / telemetri yazılmaz
        assert not (cand_dir / "gen_001").exists()
        assert not (inc_dir / "gen_001").exists()
        assert not list(cand_dir.glob("champion_flight_*"))
    # Audit çıktısı ayrı kökte
    assert (tmp_path / "audit_eval" / "gen001" / "artifacts" / "gen1_run").is_dir()
    events = _events_by_name(_read_events(tmp_path), "promotion")[-1]
    assert events["confirm_pools"] == "2"
    assert events["gray"] == "False"
    assert events["audit_score"] == "0.645161"


def test_gray_zone_stays_gray_is_held_onay_belirsiz(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Onay havuzları da birleşikte z·SE altında kalırsa HOLD ('onay belirsiz')."""
    _install_stubs(
        monkeypatch,
        {
            720: ((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            721: ((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            # Ana havuz: b=1, c=0, n=3 → margin 0.2151 ≤ z·SE 0.3538 → gray
            (721, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
            # Onay havuzları aynı zayıf deseni tekrar eder: birleşik fark 0.2151,
            # birleşik SE = sqrt(2·0.2151²)/2 = 0.1521 → z·SE 0.2501 > 0.2151 → gray
            1720: ((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            (1720, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
            2720: ((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            (2720, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
        },
    )

    report = run_generations(n_generations=2, count=3, base_seed=720, out_root=tmp_path)

    record = report["generations"][1]
    promotion = record["promotion"]
    assert promotion["decision"] == "held"
    assert promotion["gray"] is True
    assert promotion["confirm_pools"] == 2
    assert "onay belirsiz" in promotion["note"]
    assert promotion["combined_margin"] == pytest.approx(2.0 / 3.0 / 1.55 - 1.0 / 3.0 / 1.55)
    expected_se_k = (2.0 / 3.0 - 1.0 / 3.0) / 1.55
    assert promotion["combined_se"] == pytest.approx(expected_se_k / 2.0**0.5)
    assert promotion["audit_score"] is None  # terfi yok → audit yok
    assert "audit_score" not in record
    assert report["champion"]["generation"] == 0
    assert report["champion"]["score"] == pytest.approx(1.0 / 3.0 / 1.55)
    state = load_run_state(tmp_path / RUN_STATE_FILENAME)
    assert state["generations"][1]["promotion"]["gray"] is True
    assert state["champion_generation"] == 0
    assert state["morph_attempt"] == 1  # HOLD → morf aday sayacı ilerledi
    events = _events_by_name(_read_events(tmp_path), "promotion")[-1]
    assert events["gray"] == "True"
    assert events["confirm_pools"] == "2"
    assert "onay belirsiz" in events["note"]


# ------------------------------------------------------------------- vetolar


def _run_pair_case(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    base_seed: int,
    incumbent: tuple[tuple[Any, ...], ...],
    candidate: tuple[tuple[Any, ...], ...],
) -> dict[str, Any]:
    """Tek evrim turu (n=2) koşar; gen_001 promotion bloğunu döndürür."""
    count = len(incumbent)
    base_script = tuple((FULL, 1.2) for _ in range(count))
    _install_stubs(
        monkeypatch,
        {
            base_seed: base_script,
            base_seed + 1: incumbent,
            (base_seed + 1, "gen001-evolved"): candidate,
        },
    )
    report = run_generations(
        n_generations=2, count=count, base_seed=base_seed, out_root=tmp_path
    )
    return _promo(report, 1)


def test_veto_hard_landing_increase_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aday hard_landing sayısı şampiyonunkinden fazla → HOLD (hard_landing_artisi)."""
    promotion = _run_pair_case(
        monkeypatch,
        tmp_path / "hl",
        base_seed=740,
        incumbent=((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
        candidate=(
            (FULL, 1.2),
            (FULL, 1.2),
            (FAIL, 1.2, {"failure_reasons": ["hard_landing"]}),
        ),
    )
    assert promotion["decision"] == "held"
    assert promotion["veto_reasons"] == ["hard_landing_artisi"]
    assert promotion["confirm_pools"] == 0  # veto → onay havuzu koşulmaz
    assert promotion["gray"] is False
    assert promotion["paired"] is True
    assert "hard_landing_artisi" in promotion["note"]


def test_veto_crash_increase_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Aday crash sayısı şampiyonunkinden fazla → HOLD (crash_artisi)."""
    promotion = _run_pair_case(
        monkeypatch,
        tmp_path / "crash",
        base_seed=750,
        incumbent=((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
        candidate=(
            (FULL, 1.2),
            (FULL, 1.2),
            (FAIL, 1.2, {"failure_reasons": ["crash"]}),
        ),
    )
    assert promotion["decision"] == "held"
    assert promotion["veto_reasons"] == ["crash_artisi"]
    assert promotion["confirm_pools"] == 0


def test_veto_landing_g_p90_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Aday max_g_land_p90 > 3.0 → HOLD (inis_g_ihlali); p90 = 2. en yüksek."""
    promotion = _run_pair_case(
        monkeypatch,
        tmp_path / "landg",
        base_seed=760,
        incumbent=((FULL, 1.2), (FULL, 1.2), (FULL, 1.2), (FULL, 1.2)),
        candidate=(
            (FULL, 1.2, {"max_g_land": 3.6, "max_g_flight": 3.6}),
            (FULL, 1.2, {"max_g_land": 3.4, "max_g_flight": 3.2}),
            (FULL, 1.2, {"max_g_land": 1.2, "max_g_flight": 1.2}),
            (FULL, 1.2, {"max_g_land": 1.0, "max_g_flight": 1.0}),
        ),
    )
    assert promotion["decision"] == "held"
    assert promotion["veto_reasons"] == ["inis_g_ihlali"]
    assert promotion["max_g_land_p90"] == pytest.approx(3.4)
    assert promotion["maneuver_g90"] == pytest.approx(3.2)  # 2. en yüksek max_g_flight
    assert promotion["confirm_pools"] == 0


def test_veto_full_success_drop_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aday tam başarı oranı şampiyonunkinden düşük → HOLD (tam_basari_dususu)."""
    promotion = _run_pair_case(
        monkeypatch,
        tmp_path / "full",
        base_seed=770,
        incumbent=((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
        candidate=((FULL, 1.2), (PARTIAL, 1.2), (PARTIAL, 1.2)),
    )
    assert promotion["decision"] == "held"
    assert promotion["veto_reasons"] == ["tam_basari_dususu"]
    assert promotion["confirm_pools"] == 0


# --------------------------------------------------------- gövde parmak izi


def test_duplicate_airframe_is_held_without_paired_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aynı şampiyon döneminde aynı gövde (aircraft_fp) ikinci kez uçurulmaz.

    gen_002 (morph_round 0 → planform) aynı şampiyondan farklı otopilotla
    (keşif slotu 0) değerlendirilir; gen_003 (morph_round 1 → planform) aynı
    gövdeyi üretir → paired uçuş YOK, ``duplicate_airframe_of=2``.
    """
    runners = _install_stubs(
        monkeypatch,
        {
            800: ((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            # gen_001: aday 3/4 vs eşleştirilmiş taban 0/4 → b=3, c=0, n=4
            # (margin 0.4839 > z·SE 0.2653) → promoted.
            801: ((FAIL, 1.2),) * 4,
            (801, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
            # gen_002: aday %50, eşleştirilmiş şampiyon %100 → held (paired koşar).
            802: ((FULL, 1.2),) * 4,
            (802, "gen002-evolved"): ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            # gen_003: aday script'i ne olursa olsun paired uçuş yapılmaz.
            803: ((FAIL, 1.2),) * 4,
        },
    )

    report = run_generations(n_generations=4, count=4, base_seed=800, out_root=tmp_path)

    records = {record["generation"]: record for record in report["generations"]}
    assert records[1]["promotion"]["decision"] == "promoted"
    gen2 = records[2]
    assert gen2["promotion"]["decision"] == "held"
    assert gen2["paired"] is True
    assert gen2.get("duplicate_airframe_of") is None
    gen3 = records[3]
    assert gen3["status"] == "ok"
    assert gen3.get("duplicate_of") is None
    assert gen3["duplicate_airframe_of"] == 2
    assert gen3["paired"] is False
    assert gen3["aircraft_fingerprint"] == gen2["aircraft_fingerprint"]
    assert gen3["definition_fingerprint"] != gen2["definition_fingerprint"]
    assert gen3["promotion"]["decision"] == "held"
    assert gen3["promotion"]["duplicate_airframe_of"] == 2
    assert gen3["promotion"]["paired"] is False
    assert "gövde tekrarı" in gen3["promotion"]["note"]
    # seed 803'te yalnız aday koşumu var; eşleştirilmiş şampiyon çağrısı yok.
    calls = [call for runner in runners for call in runner.calls]
    seed_803 = [call for call in calls if call["seed"] == 803]
    assert len(seed_803) == 1 and seed_803[0]["name"] == "gen003-evolved"
    state = load_run_state(tmp_path / RUN_STATE_FILENAME)
    period1 = [
        item["generation"] for item in state["evaluated_airframes"] if item["period"] == 1
    ]
    assert period1 == [2]  # gövde tekrarı (gen_003) değerlendirilmiş sayılmaz
    assert state["morph_attempt"] == 2  # gen_002 + gen_003 held


def test_aircraft_fingerprint_ignores_metadata(tmp_path: Path) -> None:
    """``aircraft_fp`` yalnız aircraft_def'ten; kimlik/nesil dışarıda."""
    base = {
        "aircraft_id": "jet_a",
        "generation": 1,
        "geometry": {"wingspan_m": 10.0, "wing_area_m2": 28.0},
        "morph_genes": {"taper": 0.8},
    }
    first = tmp_path / "a"
    second = tmp_path / "b"
    changed = tmp_path / "c"
    for directory, payload in (
        (first, base),
        (second, {**base, "aircraft_id": "jet_b", "generation": 7}),
        (changed, {**base, "geometry": {"wingspan_m": 11.0, "wing_area_m2": 28.0}}),
    ):
        directory.mkdir()
        (directory / "aircraft_def.json").write_text(json.dumps(payload), encoding="utf-8")
    fp = _aircraft_fingerprint(first)
    assert fp is not None and len(fp) == 64
    assert _aircraft_fingerprint(second) == fp
    assert _aircraft_fingerprint(changed) != fp
    assert _aircraft_fingerprint(tmp_path / "yok") is None


# -------------------------------------------------------------------- resume


def _promote_two_gen_script(base_seed: int) -> Script:
    """n=2, count=2: gen_001 doğrudan promoted (b=2, c=0, se=0)."""
    return {
        base_seed: ((FULL, 1.2), (FAIL, 1.2)),
        base_seed + 1: ((FAIL, 1.2), (FAIL, 1.2)),
        (base_seed + 1, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
    }


def test_resume_after_completed_run_does_no_new_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Terminal (completed) state'e resume: yeni koşum yok, rapor aynı."""
    runners = _install_stubs(monkeypatch, _promote_two_gen_script(810))
    first = run_generations(n_generations=2, count=2, base_seed=810, out_root=tmp_path)
    assert first["completed"] == 2
    # taban + aday + paired + audit denemesi (audit script'siz → hata yutuldu)
    assert len(runners) == 4

    resumed = run_generations(
        n_generations=99, count=99, base_seed=999, out_root=tmp_path, resume=True
    )

    # State parametreleri geçerlidir; yeni runner/koşum oluşmadı.
    assert len(runners) == 4
    assert resumed["n_planned"] == 2 and resumed["count"] == 2
    assert resumed["base_seed"] == 810
    assert resumed["resumed"] is True
    assert resumed["completed"] == 2
    assert resumed["stopped_reason"] == STOP_COMPLETED
    assert resumed["champion"] == first["champion"]
    assert [r["generation"] for r in resumed["generations"]] == [0, 1]
    # Tamamlanan zincirde multigen_complete olayı ikinci kez yazılmaz.
    complete_events = _events_by_name(_read_events(tmp_path), "multigen_complete")
    assert len(complete_events) == 1


def test_resume_partial_state_continues_from_next_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Yarım (kesilmiş) state: next_generation'dan devam eder, paket baştan koşmaz."""
    base_seed = 820
    script = _promote_two_gen_script(base_seed)
    # n=3 için gen_002: eşleştirilmiş şampiyon (gen_001) %100, aday %50 → held.
    script[base_seed + 2] = ((FULL, 1.2), (FULL, 1.2))
    script[(base_seed + 2, "gen002-evolved")] = ((FULL, 1.2), (FAIL, 1.2))
    _install_stubs(monkeypatch, script)
    first = run_generations(n_generations=2, count=2, base_seed=base_seed, out_root=tmp_path)
    assert first["completed"] == 2
    # Kesinti simülasyonu: state'i gen_001 sonrası (next_generation=1, plan=3) kırp.
    state_path = tmp_path / RUN_STATE_FILENAME
    state = json.loads(state_path.read_text(encoding="utf-8"))
    from orchestrator import multigen as mg

    gen0_record = first["generations"][0]
    state["n_planned"] = 3
    state["next_generation"] = 1
    state["stopped_reason"] = ""
    state["generations"] = [gen0_record]
    state["epoch_times"] = [first["epoch_times"][0]]
    state["produced_roots"] = [gen0_record["run_dir"]]
    state["incumbent"] = mg._summary_from_record(gen0_record)
    state["champion_score"] = gen0_record["score"]
    state["champion_generation"] = 0
    state["incumbent_chain"] = [
        {
            "generation": 0,
            "score": gen0_record["score"],
            "champion_dir": gen0_record["snapshot_dir"],
        }
    ]
    state["evaluated_fingerprints"] = []
    state["evaluated_airframes"] = []
    state["strategy_weights"] = {}
    state["morph_attempt"] = 0
    state["errors"] = []
    save_run_state(state_path, state)

    runners: list[_ScriptedRunner] = []

    def tracking_factory(workers: int) -> _ScriptedRunner:
        runner = _ScriptedRunner(workers, script)
        runners.append(runner)
        return runner

    monkeypatch.setattr(run0, "Tier1Runner", tracking_factory)

    resumed = run_generations(
        n_generations=3, count=2, base_seed=base_seed, out_root=tmp_path, resume=True
    )

    assert resumed["completed"] == 3 and resumed["failed"] == 0
    assert [r["generation"] for r in resumed["generations"]] == [0, 1, 2]
    assert [e["generation"] for e in resumed["epoch_times"]] == [0, 1, 2]
    # gen_000 yeniden koşulmadı; yalnız seed 821 (gen_001 aday+paired) ve 822.
    seeds = [call["seed"] for runner in runners for call in runner.calls]
    assert base_seed not in seeds
    assert seeds.count(base_seed + 1) == 2  # aday + paired
    assert (base_seed + 2) in seeds
    assert resumed["champion"]["generation"] == 1
    assert resumed["stopped_reason"] == STOP_COMPLETED
    # gen_001 paketi ilk koşumdan korunmuş olmalı (yeniden yazılmadı).
    assert (
        Path(resumed["generations"][1]["run_dir"]) / "gen_001" / "metrics.json"
    ).is_file()


def test_resume_missing_corrupt_and_invalid_state_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """State yok / bozuk JSON / eksik alan / yanlış sürüm → açık hata."""
    empty = tmp_path / "bos"
    empty.mkdir()
    with pytest.raises(FileNotFoundError, match="run_state.json bulunamadı"):
        run_generations(n_generations=2, count=1, out_root=empty, resume=True)

    bad = tmp_path / "bozuk"
    bad.mkdir()
    (bad / RUN_STATE_FILENAME).write_text("{bu json değil", encoding="utf-8")
    with pytest.raises(ValueError, match="okunamadı/bozuk"):
        run_generations(n_generations=2, count=1, out_root=bad, resume=True)

    missing = tmp_path / "eksik"
    missing.mkdir()
    (missing / RUN_STATE_FILENAME).write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="zorunlu alanlar eksik"):
        run_generations(n_generations=2, count=1, out_root=missing, resume=True)

    # Geçerli bir state üretip sürümünü boz → uyumsuz şema hatası.
    good = tmp_path / "iyi"
    _install_stubs(monkeypatch, {830: ((FULL, 1.2),)})
    run_generations(n_generations=1, count=1, base_seed=830, out_root=good)
    state = json.loads((good / RUN_STATE_FILENAME).read_text(encoding="utf-8"))
    state["schema_version"] = 999
    (good / RUN_STATE_FILENAME).write_text(json.dumps(state), encoding="utf-8")
    with pytest.raises(ValueError, match="şema sürümü uyumsuz"):
        run_generations(n_generations=1, count=1, out_root=good, resume=True)
    # Tip bozukluğu (n_planned metin) da açık ValueError.
    state["schema_version"] = 1
    state["n_planned"] = "iki"
    (good / RUN_STATE_FILENAME).write_text(json.dumps(state), encoding="utf-8")
    with pytest.raises(ValueError, match="tamsayı olmalı"):
        run_generations(n_generations=1, count=1, out_root=good, resume=True)


def test_resume_corrupt_snapshot_redoes_that_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tamamlanmış paketin manifest sha'sı bozuksa o nesil ve sonrası baştan koşar."""
    base_seed = 840
    script = _promote_two_gen_script(base_seed)
    # Plan 3'e uzatılmış gibi gen_002 de tanımlı: held (şampiyon %100, aday %50).
    script[base_seed + 2] = ((FULL, 1.2), (FULL, 1.2))
    script[(base_seed + 2, "gen002-evolved")] = ((FULL, 1.2), (FAIL, 1.2))
    _install_stubs(monkeypatch, script)
    first = run_generations(n_generations=3, count=2, base_seed=base_seed, out_root=tmp_path)
    assert first["completed"] == 3

    # Kesinti durumu: gen_001 ve gen_002 tamamlanmış ama süreç finalize olmadan
    # ölmüş gibi state'i "devam ediyor" yap (plan 3, next_generation 1 değil 2).
    state_path = tmp_path / RUN_STATE_FILENAME
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["stopped_reason"] = ""
    state["next_generation"] = 2  # gen_002 henüz koşulmamış gibi görünür
    state["generations"] = state["generations"][:2]  # gen_000 + gen_001
    state["epoch_times"] = state["epoch_times"][:2]
    state["produced_roots"] = state["produced_roots"][:2]
    state["errors"] = []
    save_run_state(state_path, state)

    # gen_001 paketinin manifest sha'sını boz (içerik dosyası da bozulmuş olsun).
    snap_001 = Path(first["generations"][1]["snapshot_dir"])
    assert (snap_001 / "snapshot_manifest.json").is_file()
    assert snapshot_intact(snap_001) is True
    metrics_file = snap_001 / "metrics.json"
    original_metrics = metrics_file.read_text(encoding="utf-8")
    metrics_file.write_text(original_metrics + " ", encoding="utf-8")
    assert snapshot_intact(snap_001) is False

    runners: list[_ScriptedRunner] = []

    def tracking_factory(workers: int) -> _ScriptedRunner:
        runner = _ScriptedRunner(workers, script)
        runners.append(runner)
        return runner

    monkeypatch.setattr(run0, "Tier1Runner", tracking_factory)

    resumed = run_generations(
        n_generations=3, count=2, base_seed=base_seed, out_root=tmp_path, resume=True
    )

    # gen_001 bozuk → gen_001 ve gen_002 baştan koşuldu (gen_000 korunur).
    assert resumed["completed"] == 3 and resumed["failed"] == 0
    assert [r["generation"] for r in resumed["generations"]] == [0, 1, 2]
    assert [e["generation"] for e in resumed["epoch_times"]] == [0, 1, 2]
    seeds = [call["seed"] for runner in runners for call in runner.calls]
    assert base_seed not in seeds  # gen_000 yeniden koşulmadı
    assert seeds.count(base_seed + 1) == 2  # gen_001 aday + paired yeniden
    assert seeds.count(base_seed + 2) == 2  # gen_002 yeniden
    assert snapshot_intact(snap_001) is True  # paket taze yazıldı
    # State yeniden kuruldu: champion gen_001, gövde/pi tanım izleri tutarlı.
    final_state = load_run_state(state_path)
    assert final_state["champion_generation"] == 1
    assert final_state["next_generation"] == 3
    assert final_state["stopped_reason"] == STOP_COMPLETED
    assert len(final_state["incumbent_chain"]) == 3
    assert any(item["generation"] == 1 for item in final_state["evaluated_airframes"])


def test_snapshot_intact_detects_missing_and_tampered_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``snapshot_intact``: eksik manifest / eksik dosya / değişmiş dosya → False."""
    _install_stubs(monkeypatch, {850: ((FULL, 1.2),)})
    run_generations(n_generations=1, count=1, base_seed=850, out_root=tmp_path)
    snap = tmp_path / "artifacts" / "gen0_run" / "gen_000"
    assert snapshot_intact(snap) is True
    assert snapshot_intact(tmp_path / "yok") is False
    # Kopya üzerinde bozulmaları sına.
    copy_dir = tmp_path / "kopya"
    shutil.copytree(tmp_path / "artifacts" / "gen0_run", copy_dir)
    snap_copy = copy_dir / "gen_000"
    assert snapshot_intact(snap_copy) is True
    (snap_copy / "metrics.json").write_text("{}", encoding="utf-8")
    assert snapshot_intact(snap_copy) is False
    shutil.rmtree(snap_copy)
    shutil.copytree(snap, snap_copy)
    (snap_copy / "snapshot_manifest.json").unlink()
    assert snapshot_intact(snap_copy) is False


# ---------------------------------------------------------------- init-from


def test_init_from_skips_base_and_starts_from_given_champion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``init_from``: gen_000 taban koşusu atlanır, şampiyon snapshot, ilk evrim gen_001."""
    source_root = tmp_path / "kaynak"
    _install_stubs(monkeypatch, {900: ((FULL, 1.2), (FAIL, 1.2))})
    source = run_generations(n_generations=1, count=2, base_seed=900, out_root=source_root)
    snap_dir = Path(source["generations"][0]["snapshot_dir"])
    assert snap_dir.name == "gen_000"
    base_score = 0.5 / 1.55  # source gen_000: FULL, FAIL → tam %50, g=1.2

    # Yeni kök: base_seed=910; gen_000 atlanır → seed 910 hiç koşulmamalı.
    new_root = tmp_path / "yeni"
    runners = _install_stubs(
        monkeypatch,
        {
            911: ((FAIL, 1.2), (FAIL, 1.2)),  # eşleştirilmiş şampiyon (init) 0/2
            (911, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),  # b=2, c=0 → promoted
        },
    )

    report = run_generations(
        n_generations=2, count=2, base_seed=910, out_root=new_root, init_from=snap_dir
    )

    out = capsys.readouterr().out
    assert "[gen_000] 0.0s init-from" in out
    assert report["init_from"] == str(snap_dir)
    assert report["resumed"] is False
    assert report["n_planned"] == 2 and report["count"] == 2
    base_record = report["generations"][0]
    assert base_record["generation"] == 0
    assert base_record["init_from"] == str(snap_dir)
    assert base_record["snapshot_dir"] == str(snap_dir)
    assert base_record["score"] == pytest.approx(base_score)
    assert base_record["max_g_robust"] == pytest.approx(1.2)
    assert base_record["max_g_land_p90"] == pytest.approx(1.2)
    assert report["generations"][1]["promotion"]["decision"] == "promoted"
    assert report["champion"]["generation"] == 1
    # gen_000 taban koşumu atlandı → seed 910 (ve 910+9000 audit) koşulmadı;
    # ilk evrim gen_001 seed 911 ile koşuldu.
    calls = [call for runner in runners for call in runner.calls]
    seeds = [call["seed"] for call in calls]
    assert 910 not in seeds
    assert seeds.count(911) == 2  # aday + eşleştirilmiş şampiyon
    # İlk evrim kaynağı verilen snapshot dizinidir.
    started = {
        int(e["generation"]): e for e in _events_by_name(_read_events(new_root), "gen_started")
    }
    assert started[1]["source"] == str(snap_dir)
    # Epok listesi: gen_000 atlandığı için yalnız gen_001 var.
    assert [e["generation"] for e in report["epoch_times"]] == [1]
    assert report["champion"]["generation"] == 1

    # n=1 + init_from: hiç evrim yok; şampiyon verilen tanım.
    solo_root = tmp_path / "solo"
    solo_runners = _install_stubs(monkeypatch, {})
    solo = run_generations(
        n_generations=1, count=2, base_seed=920, out_root=solo_root, init_from=snap_dir
    )
    assert solo["init_from"] == str(snap_dir)
    assert solo["completed"] == 1 and solo["failed"] == 0
    assert solo["champion"]["generation"] == 0
    assert solo["champion"]["score"] == pytest.approx(base_score)
    assert solo["epoch_times"] == []
    assert all(not runner.calls for runner in solo_runners)

    # Geçersiz init_from yolu açık hata verir.
    with pytest.raises(ValueError, match="--init-from"):
        run_generations(
            n_generations=1, count=2, out_root=tmp_path / "yok", init_from=tmp_path / "olmayan"
        )


# ---------------------------------------------- slim paired / state / progress


def test_slim_paired_and_progress_state_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Slim paired (telemetri/snapshot yok) + run_state/progress/report/epok logu."""
    base_seed = 930
    _install_stubs(
        monkeypatch,
        {
            930: ((FULL, 1.2), (FAIL, 1.2)),  # taban 0.322581
            931: ((FAIL, 1.2), (FAIL, 1.2)),  # eşleştirilmiş taban 0.0
            (931, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),  # promoted 0.645161
            932: ((FULL, 1.2), (FULL, 1.2)),  # eşleştirilmiş şampiyon gen_001 0.645161
            (932, "gen002-evolved"): ((FAIL, 1.2), (FAIL, 1.2)),  # held (tam düşüş)
            9930: tuple((FULL, 1.2) for _ in range(20)),  # audit havuzu (count=20)
        },
    )
    calls: list[dict[str, Any]] = []
    original_run_generation = multigen.run_generation

    def spy_run_generation(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return original_run_generation(*args, **kwargs)

    monkeypatch.setattr(multigen, "run_generation", spy_run_generation)

    report = run_generations(n_generations=3, count=2, base_seed=base_seed, out_root=tmp_path)
    out = capsys.readouterr().out

    assert report["completed"] == 3 and report["failed"] == 0
    assert report["cruise_speedup"] == 1.0
    assert report["init_from"] is None
    # Epok log satırları print ile basılır.
    assert "[gen_000]" in out and "[gen_001]" in out and "[gen_002]" in out
    assert "şampiyon=gen_001 karar=promoted" in out
    assert "paired=" in out and "run=" in out and "skor=" in out

    # Slim paired: eşleştirilmiş şampiyon çağrısı telemetri/snapshot yazmaz.
    paired_calls = [
        kwargs
        for kwargs in calls
        if str(kwargs.get("out_root", "")).replace("\\", "/").endswith(INCUMBENT_EVAL_DIRNAME)
    ]
    assert len(paired_calls) == 2  # gen_001 + gen_002 turları
    for kwargs in paired_calls:
        assert kwargs["write_telemetry"] is False
        assert kwargs["write_snapshot"] is False
        assert kwargs["use_twin_commands"] is True
    paired_root = tmp_path / INCUMBENT_EVAL_DIRNAME / "artifacts" / "gen1_run"
    assert (paired_root / "flight_summaries.json").is_file()
    assert not (paired_root / "gen_001").exists()
    assert not list(paired_root.glob("champion_flight_*"))
    assert not (paired_root / "champion_flight_result.json").exists()
    candidate_root = tmp_path / "artifacts" / "gen1_run"
    assert (candidate_root / "gen_001" / "metrics.json").is_file()
    assert list(candidate_root.glob("champion_flight_*.csv"))

    # Audit: gen_001 promote sonrası seed 9930 count=20 koşuldu.
    audit_calls = [
        kwargs
        for kwargs in calls
        if str(kwargs.get("out_root", "")).replace("\\", "/").find("audit_eval") >= 0
    ]
    assert len(audit_calls) == 1
    assert audit_calls[0]["seed"] == base_seed + 9000
    assert audit_calls[0]["count"] == 20
    assert audit_calls[0]["write_telemetry"] is False
    assert audit_calls[0]["write_snapshot"] is False
    assert audit_calls[0]["use_twin_commands"] is True
    gen1 = report["generations"][1]
    assert gen1["audit_score"] == pytest.approx(1.0 / 1.55)
    assert gen1["promotion"]["audit_score"] == pytest.approx(1.0 / 1.55)

    # run_state.json: sözleşme alanları
    state = load_run_state(tmp_path / RUN_STATE_FILENAME)
    assert state["schema_version"] == 1
    assert state["n_planned"] == 3 and state["count"] == 2
    assert state["base_seed"] == base_seed
    assert state["paired"] is True and state["early_stop"] is True
    assert state["max_minutes"] == pytest.approx(30.0)
    assert state["base_use_twin"] is True
    assert state["cruise_speedup"] == pytest.approx(1.0)
    assert state["next_generation"] == 3
    assert len(state["produced_roots"]) == 3
    assert state["incumbent"]["snapshot_dir"] == report["champion"]["snapshot_dir"]
    assert state["champion_score"] == pytest.approx(1.0 / 1.55)
    assert state["champion_generation"] == 1
    assert len(state["incumbent_chain"]) == 3
    assert isinstance(state["strategy_weights"], dict)
    assert len(state["evaluated_fingerprints"]) == 2  # gen_001 + gen_002 değerlendirildi
    assert len(state["evaluated_airframes"]) == 2
    assert state["morph_attempt"] == 1  # gen_002 held
    assert [g["generation"] for g in state["generations"]] == [0, 1, 2]
    assert state["errors"] == []
    assert [e["generation"] for e in state["epoch_times"]] == [0, 1, 2]
    assert state["stopped_reason"] == STOP_COMPLETED
    assert report["state_path"] == str(tmp_path / RUN_STATE_FILENAME)

    # progress.json
    progress = json.loads((tmp_path / PROGRESS_FILENAME).read_text(encoding="utf-8"))
    assert progress["epoch"] == 3
    assert isinstance(progress["avg_s"], float) and progress["avg_s"] >= 0.0
    assert progress["eta_s"] == 0.0
    assert progress["disk_free_gb"] is None or isinstance(progress["disk_free_gb"], float)
    assert progress["champion_generation"] == 1
    assert progress["champion_score"] == pytest.approx(1.0 / 1.55)
    assert progress["errors"] == 0
    assert report["progress_path"] == str(tmp_path / PROGRESS_FILENAME)

    # Artımlı rapor dosyası ve epoch_times.json
    saved = json.loads((tmp_path / RUN_REPORT_FILENAME).read_text(encoding="utf-8"))
    assert saved["completed"] == 3 and saved["n_planned"] == 3
    assert saved["champion"] == report["champion"]
    times = json.loads((tmp_path / "epoch_times.json").read_text(encoding="utf-8"))
    assert times["n_planned"] == 3 and times["completed_epochs"] == 3


def test_report_written_incrementally_after_each_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her epok sonunda rapor/state diske yazılır (koşum ortasında da mevcut)."""
    base_seed = 940
    snapshots: list[dict[str, Any]] = []
    original_evolve = multigen.evolve_generation

    def spy_evolve(*args: Any, **kwargs: Any) -> dict[str, Any]:
        # gen_001 evrimi başlamadan önce gen_000 raporu + state'i diskte olmalı.
        report_path = tmp_path / RUN_REPORT_FILENAME
        if report_path.is_file():
            snapshots.append(json.loads(report_path.read_text(encoding="utf-8")))
        return original_evolve(*args, **kwargs)

    script = {
        base_seed: ((FULL, 1.2), (FAIL, 1.2)),
        base_seed + 1: ((FAIL, 1.2), (FAIL, 1.2)),
        (base_seed + 1, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
    }
    _install_stubs(monkeypatch, script)
    monkeypatch.setattr(multigen, "evolve_generation", spy_evolve)

    report = run_generations(n_generations=2, count=2, base_seed=base_seed, out_root=tmp_path)

    assert snapshots, "gen_000 sonrası artımlı rapor yazılmamış"
    first = snapshots[0]
    assert first["completed"] == 1 and first["n_planned"] == 2
    assert first["stopped_reason"] == ""  # koşum sürüyor
    assert [g["generation"] for g in first["generations"]] == [0]
    state_mid = first["champion"]["generation"]
    assert state_mid == 0
    assert report["completed"] == 2
    final_state = load_run_state(tmp_path / RUN_STATE_FILENAME)
    assert final_state["next_generation"] == 2
    assert final_state["stopped_reason"] == STOP_COMPLETED


# ----------------------------------------- cruise_speedup / strateji / audit


def test_cruise_speedup_propagates_to_generators_and_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``cruise_speedup`` run_generation + evolve_generation (+ runner) çağrılarına gider."""
    base_seed = 950
    runners = _install_stubs(monkeypatch, _promote_two_gen_script(base_seed))
    evolve_kwargs: list[dict[str, Any]] = []
    run_kwargs: list[dict[str, Any]] = []
    original_evolve = multigen.evolve_generation
    original_run = multigen.run_generation

    def spy_evolve(*args: Any, **kwargs: Any) -> dict[str, Any]:
        evolve_kwargs.append(kwargs)
        return original_evolve(*args, **kwargs)

    def spy_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
        run_kwargs.append(kwargs)
        return original_run(*args, **kwargs)

    monkeypatch.setattr(multigen, "evolve_generation", spy_evolve)
    monkeypatch.setattr(multigen, "run_generation", spy_run)

    report = run_generations(
        n_generations=2, count=2, base_seed=base_seed, out_root=tmp_path, cruise_speedup=4.0
    )

    assert report["cruise_speedup"] == 4.0
    assert len(evolve_kwargs) == 1
    assert evolve_kwargs[0]["cruise_speedup"] == 4.0
    assert evolve_kwargs[0]["morph_round"] == 0
    assert run_kwargs, "run_generation çağrıları yakalanmadı"
    assert all(kwargs["cruise_speedup"] == 4.0 for kwargs in run_kwargs)
    # run0, cruise_speedup != 1.0 iken runner.run'a kwarg geçirir (tüm uçuşlar).
    runner_calls = [call for runner in runners for call in runner.calls]
    assert runner_calls
    assert all(call["cruise_speedup"] == 4.0 for call in runner_calls)
    # Audit script'siz → audit hatası kayda düşer ama zincir tamamlanır.
    gen1 = report["generations"][1]
    assert gen1["promotion"]["decision"] == "promoted"
    assert gen1["promotion"]["audit_score"] is None
    assert "audit_error" in gen1["promotion"]
    assert report["stopped_reason"] == STOP_COMPLETED

    with pytest.raises(ValueError, match="cruise_speedup pozitif"):
        run_generations(n_generations=1, count=1, out_root=tmp_path / "x", cruise_speedup=0.0)


def test_strategy_uses_champion_chain_scores_and_morph_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``recent_success_rates`` = şampiyon zinciri skorları; ``morph_round`` HOLD'da ilerler."""
    base_seed = 960
    script: Script = {
        960: ((FULL, 1.2), (FAIL, 1.2)),  # gen_000: 0.322581
        961: ((FAIL, 1.2), (FAIL, 1.2)),  # eşleştirilmiş taban 0.0
        (961, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),  # promoted → 0.645161
        962: ((FULL, 1.2), (FULL, 1.2)),  # eşleştirilmiş şampiyon 0.645161
        (962, "gen002-evolved"): ((FULL, 1.2), (FAIL, 1.2)),  # held (tam düşüş)
        963: ((FULL, 1.2), (FULL, 1.2)),  # eşleştirilmiş şampiyon 0.645161
        (963, "gen003-evolved"): ((FAIL, 1.2), (FAIL, 1.2)),  # held
    }
    _install_stubs(monkeypatch, script)
    captured: list[dict[str, Any]] = []
    original_evolve = multigen.evolve_generation

    def spy_evolve(*args: Any, **kwargs: Any) -> dict[str, Any]:
        strategy = kwargs.get("strategy_input")
        captured.append(
            {
                "target_generation": kwargs.get("target_generation"),
                "morph_round": kwargs.get("morph_round"),
                "recent_success_rates": (
                    tuple(strategy.recent_success_rates) if strategy is not None else None
                ),
                "plateau_state": strategy.plateau_state if strategy is not None else None,
            }
        )
        return original_evolve(*args, **kwargs)

    monkeypatch.setattr(multigen, "evolve_generation", spy_evolve)

    report = run_generations(n_generations=4, count=2, base_seed=base_seed, out_root=tmp_path)

    assert [item["target_generation"] for item in captured] == [1, 2, 3]
    s0 = 0.5 / 1.55
    s1 = 1.0 / 1.55
    # gen_001 girdisi: zincir [gen_000]; aday oranları değil şampiyon skoru.
    assert captured[0]["recent_success_rates"] == pytest.approx((s0,))
    # gen_002 girdisi: gen_001 terfi etti → zincir [s0, s1] (aday 1.0.55 değil).
    assert captured[1]["recent_success_rates"] == pytest.approx((s0, s1))
    # gen_003 girdisi: gen_002 held, şampiyon skoru taze havuzdan yine s1.
    assert captured[2]["recent_success_rates"] == pytest.approx((s0, s1, s1))
    # morph_attempt: gen_001 ve gen_002'de 0 (terfi sonrası sıfır), gen_003'te 1.
    assert [item["morph_round"] for item in captured] == [0, 0, 1]
    assert [item["plateau_state"] for item in captured] == [
        "insufficient",
        "insufficient",
        "evolving",
    ]
    assert [g["promotion"]["decision"] for g in report["generations"][1:]] == [
        "promoted",
        "held",
        "held",
    ]
    state = load_run_state(tmp_path / RUN_STATE_FILENAME)
    assert state["morph_attempt"] == 2  # gen_002 + gen_003 held
    assert state["champion_generation"] == 1
    assert report["champion"]["score"] == pytest.approx(s1)
    assert report["stopped_reason"] == STOP_PLATEAU
def test_max_minutes_zero_is_unlimited_and_time_budget_resumable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`max_minutes <= 0` sınırsız; `time_budget` duruşu terminal değil (resume sürer)."""
    base_seed = 970
    script: Script = {
        base_seed: ((FULL, 1.2), (FAIL, 1.2)),
        base_seed + 1: ((FAIL, 1.2), (FAIL, 1.2)),
        (base_seed + 1, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
    }
    _install_stubs(monkeypatch, script)

    report = run_generations(
        n_generations=2, count=2, base_seed=base_seed, max_minutes=0.0, out_root=tmp_path
    )
    assert report["stopped_reason"] == STOP_COMPLETED
    assert report["completed"] == 2
    state = load_run_state(tmp_path / RUN_STATE_FILENAME)
    assert state["max_minutes"] == 0.0
    assert state["next_generation"] == 2

    # time_budget duruşu: state terminal sayılmaz, next_generation'dan sürer.
    budget_root = tmp_path / "butce"
    script2: Script = {
        base_seed + 10: ((FULL, 1.2), (FAIL, 1.2)),
        base_seed + 11: ((FAIL, 1.2), (FAIL, 1.2)),
        (base_seed + 11, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
    }
    _install_stubs(monkeypatch, script2)
    first = run_generations(n_generations=1, count=2, base_seed=base_seed + 10, out_root=budget_root)
    assert first["completed"] == 1
    state_path = budget_root / RUN_STATE_FILENAME
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["n_planned"] = 2
    state["stopped_reason"] = "time_budget"
    save_run_state(state_path, state)

    resumed = run_generations(n_generations=1, count=2, out_root=budget_root, resume=True)
    assert resumed["completed"] == 2 and resumed["failed"] == 0
    assert resumed["stopped_reason"] == STOP_COMPLETED
    assert resumed["champion"]["generation"] == 1
    assert resumed["generations"][1]["promotion"]["decision"] == "promoted"
