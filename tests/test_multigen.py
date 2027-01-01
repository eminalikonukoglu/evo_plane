"""Çok-nesilli sürücü testleri (A10 QA & Entegrasyon — W4 plan §2f).

``orchestrator/multigen.py`` (A1, ``run_generations``) jsbsim'siz sınanır —
test_run0.py/test_evolve_generation.py deseninde yalnız koşum katmanı
(``Tier1Runner`` + ``run_flight``) stub'lanır; ``evaluate`` (A7), şampiyon
seçimi (A5 ``orchestrator.selection``), defter + plateau kararı (A8
``snapshots.ledger``), boost merdiveni (A7 ``metrics.strategy``) ve
snapshot paket yazımı (A8 ``SnapshotWriter``) GERÇEK kalır:

* şampiyon promote: aday bileşik skoru eşiği aşar → ``promoted`` +
  şampiyon nesli değişir,
* HOLD → tekrar-sarma (gen_004 gece-koşusu senaryosu): kaynak %100 → hedef
  %66.67 adayı eşiği aşamaz → ``held``; sonraki tur ŞAMPİYON tanımından
  türetilir (reddedilen adayın paketi değil) ve iyileşen son geçiş boost
  merdivenini ×1'e düşürür (kanıt: eski ``gen_events.jsonl`` L172 —
  gitignore'lu; davranış bu testle pelenir),
* plateau ``insufficient``: pencereyi dolduracak "2 ölçülebilir geçerli
  satır" kararı vermez, koşum sürer (varsayım yok),
* plan tükendiğinde durgunluk sürüyorsa ``stopped_reason="plateau"``,
  aksi halde ``completed``; boost merdiveni ×1→×2→×3→×4 tavanında
  (``BOOST_TOP_STAGNANT``) erken duruş,
* havuz ``count`` parametresi: nesil başına senaryo sayısı + tohum zinciri
  (``base_seed + g``),
* olay günlüğü ``<out_root>/artifacts/gen_events.jsonl`` altına yazılır
  (0.9.1 ``out_root`` → ``artifacts`` davranışı; 65a2f1f pelenir),
* arıza toleransı: tekil nesil patlarsa ``gen_failed`` olayı + zincir son
  sağlam paketten sürer; taban patlarsa ``base_generation_failed`` +
  dürüst rapor (istisna yükselmez),
* ``promotion`` olay yükünde skor alanlarının ``%.6f`` biçimi,
* W9-B3: eşleştirilmiş (aynı havuz/CRN) aday-şampiyon değerlendirmesi
  (``incumbent_eval/`` ayrı kök), sağlam G (üst-2 ort.) kararı, tekrar
  tespiti (``duplicate_of``; dönem anahtarı = şampiyon nesli) ve
  ``paired=False`` (``--no-paired``) eşleştirilmemiş kolu.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from orchestrator import run0
from orchestrator.multigen import (
    BOOST_TOP_STAGNANT,
    INCUMBENT_EVAL_DIRNAME,
    MULTIGEN_COMPLETE_EVENT,
    PROMOTION_EVENT,
    STOP_BASE_FAILED,
    STOP_COMPLETED,
    STOP_PLATEAU,
    _definition_fingerprint,
    _duplicate_of,
    _robust_g_from_run_dir,
    run_generations,
)
from orchestrator.selection import score
from orchestrator.state import EVENTS_FILENAME

#: ``run_flight`` 100 Hz telemetri başlığı (runner_jsbsim.flight yazıcı düzeni).
TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)

FULL = "full_success"
PARTIAL = "partial_success"
FAIL = "failure"


def _seed_of(scenario_id: str) -> int:
    """``m<seed>-<sıra>`` senaryo kimliğinden havuz tohumunu çözer."""
    return int(scenario_id.split("-", 1)[0][1:])


def _fake_summary(
    scenario_id: str,
    outcome: str,
    max_g: float,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Script'e uyan tek flight_summary (W10: max_g_land / max_g_flight dolu).

    ``extra`` alanları (ör. ``max_g_land``, ``failure_reasons``) taban değerleri
    ezer; varsayılan ``max_g_land = max_g_flight = max_g`` (CORE sözleşmesi).
    """
    row: dict[str, Any] = {
        "scenario_id": scenario_id,
        "tier": "tier1",
        "outcome": outcome,
        "max_g": max_g,
        "max_g_land": max_g,
        "max_g_flight": max_g,
        # W10: kaza/hard_landing vetoları ``failure_reasons``'tan okunur; varsayılan
        # FAIL nedensiz başarısızlıktır (testler kaza/hard_landing'i ``extra`` ile verir).
        "failure_reasons": [],
        "tailstrike": False,
    }
    if extra:
        row.update(extra)
    return row


class _ScriptedRunner:
    """Tohuma göre senaryolanmış özet havuzu döndüren Tier1Runner dublörü.

    Nesil g havuzu tohumu ``base_seed + g`` olduğundan senaryo kimliği
    önekinden nesil belirlenir; script her tohum için ``count`` uzunlukta
    ``(outcome, max_g)`` çiftleri taşır. W9-B3 eşleştirilmiş değerlendirmede
    aynı tohumda iki ayrı tanım koşar (aday ``genNNN-evolved``, şampiyon kendi
    adı): script anahtarı ``(tohum, otopilot adı)`` ise o tanıma özeldir,
    yoksa tohumun varsayılanı kullanılır. ``fail_seeds``'teki tohumlar
    katman çöküşünü taklit etmek için yükseltir.
    """

    def __init__(
        self,
        workers: int,
        script: dict[int | tuple[int, str], tuple[tuple[str, float], ...]],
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
        """Çağrıyı kaydeder; script'teki davranışı uygular (çöküş dahil)."""
        del kwargs  # W9-B2 ileride ek argüman geçirebilir (ör. step_scale)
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
                TELEMETRY_HEADER
                + "0.0000,2,22000.0000,20000.0000,284.0000,506.0000,0.0000,"
                "0.0200,0.0000,0.3000,1.2000,3.4000\n"
                "0.0100,2,22000.1000,20000.1000,284.1000,506.1000,0.0000,"
                "0.0201,0.0000,0.3000,1.2000,3.4001\n",
                encoding="utf-8",
            )
        return {
            "outcome": "failure",
            "reasons": ["crash"],
            "max_g": 9.9,
            "flight_result": {
                "scenario_id": str(scenario["scenario_id"]),
                "tier": "tier1",
            },
        }

    return stub


def _install_stubs(
    monkeypatch: pytest.MonkeyPatch,
    script: dict[int | tuple[int, str], tuple[tuple[str, float], ...]],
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
    """``<out_root>/artifacts/gen_events.jsonl`` (sürücü günlüğü) okunur."""
    path = out_root / "artifacts" / EVENTS_FILENAME
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _read_run0_events(out_root: Path) -> list[dict[str, Any]]:
    """``<out_root>/gen_events.jsonl`` (run0 koşum katmanı günlüğü) okunur."""
    path = out_root / EVENTS_FILENAME
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _events_by_name(events: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """Verilen olay adına ait kayıtları sırayla döndürür."""
    return [record for record in events if record.get("event") == name]


# ------------------------------------------------------------------ şampiyon


def test_champion_promoted_when_candidate_beats_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aday bileşik skoru eşikten fazla geçerse şampiyon değişir (promoted)."""
    _install_stubs(
        monkeypatch,
        {
            101: ((FULL, 1.2), (FAIL, 1.2)),  # gen_000 (taban): tam %50 → 0.5/1.55
            # gen_001 aynı havuz (seed 102): aday %100 → 1.0/1.55; eşleştirilmiş
            # şampiyon (taban) %0 → 0.0 (CRN: aynı seed, farklı tanım).
            # Tüm çiftler aday lehine (b=2, c=0, se=0) → doğrudan promoted.
            102: ((FAIL, 1.2), (FAIL, 1.2)),
            (102, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
        },
    )

    report = run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    promotion = report["generations"][1]["promotion"]
    assert promotion["decision"] == "promoted"
    # W10 skoru: (1.0·tam + 0.25·yarı + 0.20·G_pen + 0.10·TS) / 1.55; g ≤ 3 → G_pen 0.
    assert promotion["candidate_score"] == pytest.approx(1.0 / 1.55)
    assert promotion["incumbent_score"] == pytest.approx(0.0)
    assert promotion["margin"] == pytest.approx(1.0 / 1.55)
    assert promotion["margin"] > promotion["threshold"]  # eşik %0.01 pp aşılır
    assert promotion["champion_generation"] == 1
    assert promotion["paired"] is True
    assert promotion["incumbent_seed"] == 102
    # W10 karar kanıtı alanları
    assert promotion["se"] == pytest.approx(0.0)
    assert promotion["veto_reasons"] == []
    assert promotion["gray"] is False
    assert promotion["confirm_pools"] == 0
    assert (promotion["paired_b"], promotion["paired_c"]) == (2, 0)
    assert promotion["paired_p_value"] == pytest.approx(0.25)  # kesin McNemar b=2, c=0
    assert promotion["max_g_land_p90"] == pytest.approx(1.2)
    assert promotion["maneuver_g90"] == pytest.approx(1.2)
    assert promotion["audit_score"] is None  # audit havuzu script'te yok → hata yutuldu
    assert "audit_error" in promotion
    record = report["generations"][1]
    assert record["paired"] is True
    assert record["paired_incumbent_score"] == pytest.approx(0.0)
    assert record["max_g_robust"] == pytest.approx(1.2)
    assert record["max_g_land_p90"] == pytest.approx(1.2)
    assert record["maneuver_g90"] == pytest.approx(1.2)
    assert record["incumbent_max_g_land_p90"] == pytest.approx(1.2)
    assert record["incumbent_maneuver_g90"] == pytest.approx(1.2)
    assert record["paired_incumbent_max_g_robust"] == pytest.approx(1.2)
    assert report["champion"] == {
        "generation": 1,
        "score": pytest.approx(1.0 / 1.55),
        "snapshot_dir": report["generations"][1]["snapshot_dir"],
    }


def test_promotion_event_score_formatting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``promotion`` olay yükü skorları %.6f biçimiyle taşır (JSONL güvenliği)."""
    _install_stubs(
        monkeypatch,
        {
            101: ((FULL, 1.2), (FAIL, 1.2)),
            102: ((FAIL, 1.2), (FAIL, 1.2)),
            (102, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
        },
    )

    run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    (promotion_event,) = _events_by_name(_read_events(tmp_path), PROMOTION_EVENT)
    assert promotion_event["generation"] == "001"
    assert promotion_event["decision"] == "promoted"
    assert re.fullmatch(r"\d\.\d{6}", promotion_event["candidate_score"])
    assert re.fullmatch(r"\d\.\d{6}", promotion_event["incumbent_score"])
    assert re.fullmatch(r"[+-]\d\.\d{6}", promotion_event["margin"])
    assert promotion_event["threshold"] == "0.000100"
    assert promotion_event["champion_generation"] == "001"
    # W9-B3: eşleştirilmiş değerlendirme + iki tarafın p99 ve sağlam G'si.
    assert promotion_event["paired"] == "True"
    assert promotion_event["incumbent_seed"] == "102"
    assert promotion_event["candidate_max_g_p99"] == "1.200"
    assert promotion_event["candidate_max_g_robust"] == "1.200"
    assert promotion_event["incumbent_max_g_p99"] == "1.200"
    assert promotion_event["incumbent_max_g_robust"] == "1.200"
    # W10 olay alanları (SE, veto, gri, onay havuzu, iniş G p90, audit).
    assert promotion_event["se"] == "0.000000"
    assert promotion_event["veto_reasons"] == "-"
    assert promotion_event["gray"] == "False"
    assert promotion_event["confirm_pools"] == "0"
    assert (promotion_event["paired_b"], promotion_event["paired_c"]) == ("2", "0")
    assert promotion_event["paired_p_value"] == "0.250000"
    assert promotion_event["max_g_land_p90"] == "1.200"
    assert promotion_event["maneuver_g90"] == "1.200"
    assert promotion_event["audit_score"] == "-"


# ----------------------------------------------------------- HOLD/tekrar-sarma


@pytest.mark.sim
def test_hold_rewraps_from_champion_and_boost_resets_to_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HOLD → sonraki tur ŞAMPİYON tanımından türetilir; boost şampiyon skorunu izler.

    W10 zinciri: gen_001 promote; gen_002 adayı eşleştirilmiş şampiyona yenilir
    (held + tam başarı düşüşü vetosu) → gen_003 aynı şampiyondan türetilir
    (tekrar-sarma) ama gövdesi gen_002 ile aynıdır → paired uçuş YAPMADAN
    ``duplicate_airframe_of=2`` ile held; gen_004 morf aday sayacı 2'de
    (``auto`` önerisi) yeni gövdeyle koşulur ve durgunluk boost ×2 ile
    yükselir. Strateji girdisi ŞAMPİYON zincirinin skorlarıdır: gen_002
    şampiyon skorunu 0.430→0.645 yükselttiği için gen_003 boost ×1.0'a döner;
    gen_003 skoru 0.645'te bıraktığı için gen_004 durgun (stagnant 1 → ×2).
    """
    one_full = ((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2))  # tam %33.33 → 0.215054
    two_thirds = ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2))  # tam %66.67 → 0.430108
    perfect = ((FULL, 1.2), (FULL, 1.2), (FULL, 1.2))  # tam %100 → 0.645161
    perfect_soft = ((FULL, 1.0), (FULL, 1.0), (FULL, 1.0))  # g ≤ 3 → G cezası 0
    all_fail = ((FAIL, 1.2), (FAIL, 1.2), (FAIL, 1.2))  # tam %0 → 0.0
    runners = _install_stubs(
        monkeypatch,
        {
            200: one_full,  # gen_000 (taban): 0.215054
            # gen_001 (seed 201): aday two_thirds vs eşleştirilmiş taban all_fail
            # (b=2, c=0 → margin 0.430 > z·SE 0.354) → promoted.
            201: all_fail,
            (201, "gen001-evolved"): two_thirds,
            # gen_002 (seed 202): eşleştirilmiş şampiyon gen_001 perfect (0.645161),
            # aday two_thirds (0.430108) → held; şampiyon skoru taze havuzdan 0.645.
            202: perfect,
            (202, "gen002-evolved"): two_thirds,
            # gen_003 (seed 203): aynı şampiyondan (gen_001) aynı morf önerisi
            # (morph_round 1 → planform, round 0 ile aynı) → gövde parmak izi
            # gen_002 ile aynı → paired uçuş yok, duplicate_airframe_of=2.
            203: two_thirds,
            (203, "gen003-evolved"): two_thirds,
            # gen_004 (seed 204): morph_round 2 → auto (farklı gövde), boost ×2;
            # eşleştirilmiş şampiyon gen_001 one_full (0.215054), aday perfect_soft
            # (0.645161): b=2, c=0 → promoted.
            204: one_full,
            (204, "gen004-evolved"): perfect_soft,
        },
    )

    report = run_generations(n_generations=5, count=3, base_seed=200, out_root=tmp_path)

    records = {record["generation"]: record for record in report["generations"]}
    # gen_001: temiz terfi
    gen1 = records[1]
    assert gen1["promotion"]["decision"] == "promoted"
    assert gen1["promotion"]["candidate_score"] == pytest.approx(2.0 / 3.0 / 1.55)
    assert gen1["promotion"]["incumbent_score"] == pytest.approx(0.0)
    assert gen1["promotion"]["gray"] is False
    # gen_002: held (gerileme + tam başarı düşüşü vetosu); şampiyon skoru taze havuzdan
    gen2 = records[2]
    assert gen2["promotion"]["decision"] == "held"
    assert gen2["promotion"]["paired"] is True
    assert gen2["promotion"]["veto_reasons"] == ["tam_basari_dususu"]
    assert gen2["promotion"]["candidate_score"] == pytest.approx(2.0 / 3.0 / 1.55)
    assert gen2["promotion"]["incumbent_score"] == pytest.approx(1.0 / 1.55)
    assert gen2["promotion"]["champion_generation"] == 1
    # gen_003: gövde tekrarı → eşleştirilmiş uçuş YOK, held
    gen3 = records[3]
    assert gen3["status"] == "ok"
    assert gen3.get("duplicate_of") is None
    assert gen3["duplicate_airframe_of"] == 2
    assert gen3["paired"] is False
    assert gen3["promotion"]["decision"] == "held"
    assert gen3["promotion"]["duplicate_airframe_of"] == 2
    assert gen3["promotion"]["paired"] is False
    assert gen3["promotion"]["incumbent_seed"] is None
    assert "gövde tekrarı" in gen3["promotion"]["note"]
    assert gen3["definition_fingerprint"] != records[2]["definition_fingerprint"]
    assert gen3["aircraft_fingerprint"] == records[2]["aircraft_fingerprint"]
    # Strateji girdisi şampiyon zinciri: gen_002'de skor 0.430→0.645 yükseldi →
    # gen_003 boost ×1.0 (sıfırlanma); gen_003 skoru korudu → gen_004 stagnant 1 ×2.
    assert gen3["strategy_boost"] == 1.0
    assert gen3["strategy_stagnant"] == 0
    gen4 = records[4]
    assert gen4["promotion"]["decision"] == "promoted"
    assert gen4["promotion"]["gray"] is False
    assert gen4["promotion"]["champion_generation"] == 4
    assert gen4["promotion"]["candidate_score"] == pytest.approx(1.0 / 1.55)
    assert gen4["promotion"]["incumbent_score"] == pytest.approx(1.0 / 3.0 / 1.55)
    assert gen4["strategy_boost"] == 2.0
    assert gen4["strategy_stagnant"] == 1
    assert gen4.get("duplicate_airframe_of") is None

    events = _read_events(tmp_path)
    started = {
        int(record["generation"]): record for record in _events_by_name(events, "gen_started")
    }
    # Tekrar-sarma: gen_003 ve gen_004 turları, REDDEDİLEN gen_002 adayından
    # değil, ŞAMPİYON gen_001 tanımından türetilmiştir.
    assert started[3]["source"] == records[1]["snapshot_dir"]
    assert started[3]["source"] != records[2]["snapshot_dir"]
    assert started[4]["source"] == records[1]["snapshot_dir"]
    strategy_events = _events_by_name(_read_run0_events(tmp_path), "strategy_applied")
    boost_by_target = {
        int(record["target_generation"]): float(record["boost_factor"])
        for record in strategy_events
    }
    assert boost_by_target[3] == pytest.approx(1.0)
    assert boost_by_target[4] == pytest.approx(2.0)
    # seed 203'te YALNIZ aday koşumu var (gövde tekrarı → eşleştirilmiş uçuş yok).
    calls = [call for runner in runners for call in runner.calls]
    seed_203 = [call for call in calls if call["seed"] == 203]
    assert len(seed_203) == 1 and seed_203[0]["name"] == "gen003-evolved"
    # Durum dosyası: morf aday sayacı terfiyle sıfırlandı; gövde parmak izleri
    # aynı şampiyon döneminde (period 1) iki değerlendirilmiş gövde (gen_002, gen_004).
    state = json.loads((tmp_path / "run_state.json").read_text(encoding="utf-8"))
    assert state["morph_attempt"] == 0
    assert state["champion_generation"] == 4
    period1 = [
        item["generation"]
        for item in state["evaluated_airframes"]
        if item["period"] == 1
    ]
    assert sorted(period1) == [2, 4]
    assert report["stopped_reason"] == STOP_PLATEAU
    assert report["champion"]["generation"] == 4


# ------------------------------------------------------------------- plateau


def test_plateau_insufficient_keeps_chain_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pencereyi dolduracak satır yokken karar 'insufficient'; koşum sürer.

    A8 kuralı birebir: "2 ölçülebilir geçerli satır" 3 nesillik pencereyi
    doldurmaz → karar VERİLEMEZ (``detected=None``), erken duruş YOKTUR.
    """
    _install_stubs(
        monkeypatch,
        {
            110: ((FAIL, 1.2),),  # gen_000: tam %0
            111: ((FAIL, 1.2),),  # eşleştirilmiş taban (seed 111): tam %0
            (111, "gen001-evolved"): ((FULL, 1.2),),  # gen_001: tam %100 → promoted
        },
    )

    report = run_generations(n_generations=2, count=1, base_seed=110, out_root=tmp_path)

    assert report["plateau"]["status"] == "insufficient"
    assert report["plateau"]["detected"] is None
    assert "2 ölçülebilir geçerli satır" in report["plateau"]["note"]
    assert all(
        record["plateau_status"] == "insufficient" for record in report["generations"]
    )
    assert report["stopped_reason"] == STOP_COMPLETED
    assert (report["completed"], report["failed"]) == (2, 0)


def test_completed_cycle_reports_final_champion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan tükenince 'completed'; son pencere iyileşiyorsa plateau sayılmaz."""
    _install_stubs(
        monkeypatch,
        {
            # gen_000: tam %0 + yarı %50 → 0.25·0.5/1.55 = 0.080645
            120: ((FAIL, 1.2), (PARTIAL, 1.2)),
            121: ((FAIL, 1.2), (FAIL, 1.2)),  # eşleştirilmiş taban (seed 121) → 0.0
            (121, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),  # → 0.645161 promoted
            122: ((FULL, 1.2), (FAIL, 1.2)),  # eşleştirilmiş şampiyon gen_001 → 0.322581
            # b=1, c=0, n=2 → margin 0.3226 ≤ z·SE 0.5307 → GRI BÖLGE.
            (122, "gen002-evolved"): ((FULL, 1.2), (FULL, 1.2)),
            # 2 onay havuzu (seed+1000, seed+2000) adayı net üstün doğrular.
            1120: ((FAIL, 1.2), (FAIL, 1.2)),
            (1120, "gen002-evolved"): ((FULL, 1.2), (FULL, 1.2)),
            2120: ((FAIL, 1.2), (FAIL, 1.2)),
            (2120, "gen002-evolved"): ((FULL, 1.2), (FULL, 1.2)),
            # Out-of-sample audit havuzu (base_seed+9000, count=20).
            9120: tuple((FULL, 1.2) for _ in range(20)),
        },
    )

    report = run_generations(n_generations=3, count=2, base_seed=120, out_root=tmp_path)

    assert report["stopped_reason"] == STOP_COMPLETED
    assert report["completed"] == 3 and report["failed"] == 0
    assert report["champion"]["generation"] == 2
    assert report["plateau"]["status"] == "evolving"
    decisions = [
        record["promotion"]["decision"]
        for record in report["generations"]
        if "promotion" in record
    ]
    assert decisions == ["promoted", "promoted"]
    # gen_002 gri bölgeden 2 onay havuzuyla terfi etti; audit skoru kayda girdi.
    gen2 = report["generations"][2]
    promotion = gen2["promotion"]
    assert promotion["confirm_pools"] == 2
    assert promotion["combined_se"] == pytest.approx(0.0)
    assert promotion["combined_margin"] == pytest.approx(1.0 / 1.55)
    assert promotion["candidate_score"] == pytest.approx(1.0 / 1.55)
    assert promotion["incumbent_score"] == pytest.approx(0.0)
    assert gen2["audit_score"] == pytest.approx(1.0 / 1.55)
    assert promotion["audit_score"] == pytest.approx(1.0 / 1.55)
    # Onay havuzu çıktıları ayrı kökte (confirm_eval/gen002_rK/{candidate,incumbent}).
    for pool in (1, 2):
        pool_dir = tmp_path / "confirm_eval" / f"gen002_r{pool}"
        assert (pool_dir / "candidate" / "artifacts" / "gen2_run" / "flight_summaries.json").is_file()
        assert (pool_dir / "incumbent" / "artifacts" / "gen2_run" / "flight_summaries.json").is_file()


def test_boost_ladder_climbs_and_stops_at_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Durgunlukta merdiven ×1→×2→×3→×4 tırmanır; tavan turunda erken durur.

    Şampiyon skoru sabit kalır (her nesil aynı oranlarda uçar) → plateau
    kararları birikir; ``stagnant_rounds >= BOOST_TOP_STAGNANT (3)`` olan
    turun SONUNDA zincir ``stopped_reason="plateau"`` ile durur.
    """
    stagnant_script: dict[int, tuple[tuple[str, float], ...]] = {
        seed: ((FULL, 1.2), (FAIL, 1.2)) for seed in range(130, 136)
    }
    _install_stubs(monkeypatch, stagnant_script)

    report = run_generations(n_generations=6, count=2, base_seed=130, out_root=tmp_path)

    boosts = [record.get("strategy_boost") for record in report["generations"][1:]]
    assert [round(boost, 1) for boost in boosts if boost is not None][:4] == [
        1.0,
        2.0,
        3.0,
        4.0,
    ]
    assert report["stopped_reason"] == STOP_PLATEAU
    assert report["completed"] == 5 and report["failed"] == 0
    assert report["n_planned"] == 6
    assert report["plateau"]["status"] == "plateau"
    assert report["plateau"]["detected"] is True
    assert report["champion"]["generation"] == 0
    # Tavan tura sayısı kurala bağlıdır (kopya sabit yasak).
    assert BOOST_TOP_STAGNANT == 3


# --------------------------------------------------------------- havuz/olaylar


def test_pool_count_and_seed_chain_per_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``count`` havuzu nesil başına uygulanır; tohum zinciri ``seed + g``dir."""
    # W12 D3: workers = min(count, resolve_workers()); düşük çekirdekli CI'da da 4 işçi.
    monkeypatch.setenv("EVO_WORKERS", "8")
    runners = _install_stubs(
        monkeypatch,
        {
            55: tuple((FULL, 1.2) for _ in range(4)),
            56: tuple((FAIL, 1.2) for _ in range(4)),
        },
    )

    report = run_generations(n_generations=2, count=4, base_seed=55, out_root=tmp_path)

    assert report["count"] == 4 and report["base_seed"] == 55
    # Üç koşum: taban (seed 55) + aday (seed 56) + eşleştirilmiş şampiyon
    # (seed 56, aynı havuz/CRN) — her run_generation yeni runner üretir.
    assert len(runners) == 3
    assert runners[0].calls[0]["scenario_ids"] == [
        "m55-000000",
        "m55-000001",
        "m55-000002",
        "m55-000003",
    ]
    assert runners[1].calls[0]["scenario_ids"] == [
        f"m56-{index:06d}" for index in range(4)
    ]
    assert runners[1].calls[0]["name"] == "gen001-evolved"
    assert runners[2].calls[0]["scenario_ids"] == [
        f"m56-{index:06d}" for index in range(4)
    ]
    assert runners[2].calls[0]["name"] == "gen0-baseline"  # eşleştirilmiş taban
    assert runners[2].calls[0]["twin"] is True
    assert runners[0].calls[0]["workers"] == 4  # min(count, resolve_workers()=8) (W12 D3)
    assert report["generations"][0]["seed"] == 55
    assert report["generations"][1]["seed"] == 56


def test_events_log_written_under_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Olay günlüğü ``<out_root>/artifacts/`` altına yazılır (65a2f1f davranışı).

    0.9.1'de ``out_root`` köküne değil ``artifacts`` altına taşındı; sürücü
    raporu ile disk aynı yolu göstermeli, kökte kopya OLMAMALIDIR.
    """
    _install_stubs(
        monkeypatch,
        {
            60: ((FULL, 1.2),),
            # gen_001 adayı (seed 61) FULL → 1.0/1.55; eşleştirilmiş taban
            # (seed 61) FAIL → 0.0; count=1 → se None, eşik tie-breaker → promoted.
            61: ((FAIL, 1.2),),
            (61, "gen001-evolved"): ((FULL, 1.2),),
        },
    )

    report = run_generations(n_generations=2, count=1, base_seed=60, out_root=tmp_path)

    expected = tmp_path / "artifacts" / EVENTS_FILENAME
    assert report["events_path"] == str(expected)
    assert expected.is_file()
    events = _read_events(tmp_path)
    names = [record["event"] for record in events]
    assert names[0] == "gen_started"
    assert MULTIGEN_COMPLETE_EVENT == "multigen_complete"
    assert names[-1] == MULTIGEN_COMPLETE_EVENT
    # Sürücü olayları kökteki (run0 katmanı) günlüğe SIZMAZ: 0.9.1'de sürücü
    # günlüğü artifacts altına taşındı (65a2f1f); koşum katmanının kendi
    # olayları (gen0_run_complete ...) ayrı dosyada sürer.
    root_log = tmp_path / EVENTS_FILENAME
    if root_log.is_file():
        root_events = [
            json.loads(line)
            for line in root_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert "multigen_complete" not in {r["event"] for r in root_events}
    complete = _events_by_name(events, MULTIGEN_COMPLETE_EVENT)[-1]
    assert complete["n_planned"] == "2"
    assert complete["completed"] == "2" and complete["failed"] == "0"
    assert complete["stopped_reason"] == STOP_COMPLETED
    assert complete["champion_generation"] == "001"


# ---------------------------------------------------------------- hata toleransı


def test_mid_chain_failure_records_and_continues_from_last_good(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tekil nesil patlarsa: ``gen_failed`` olayı + zincir son sağlam paketten."""
    _install_stubs(
        monkeypatch,
        {
            300: ((FULL, 1.2), (FULL, 1.2)),  # gen_000 sağlam
            301: ((FULL, 1.2), (FULL, 1.2)),  # gen_001 ÇÖKER (fail_seeds)
            302: ((FULL, 1.2), (FAIL, 1.2)),  # gen_002 held
        },
        fail_seeds=frozenset({301}),
    )

    report = run_generations(n_generations=3, count=2, base_seed=300, out_root=tmp_path)

    assert (report["completed"], report["failed"]) == (2, 1)
    error_record = report["generations"][1]
    assert error_record["status"] == "error"
    assert error_record["generation"] == 1
    assert "sahte koşum çöktü" in error_record["error"]
    assert report["errors"][0]["generation"] == 1
    # Zincir durmaz: gen_002 son sağlam paketten (şampiyon gen_000) türetilir.
    events = _read_events(tmp_path)
    started = {
        int(record["generation"]): record for record in _events_by_name(events, "gen_started")
    }
    assert started[2]["source"] == report["generations"][0]["snapshot_dir"]
    (failed_event,) = _events_by_name(events, "gen_failed")
    assert failed_event["generation"] == "001"
    assert "sahte koşum çöktü" in failed_event["error"]
    assert report["champion"]["generation"] == 0


def test_base_generation_failure_stops_chain_honestly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taban nesil patlarsa: zincir kurulamaz, dürüst rapor + istisna yok."""
    _install_stubs(
        monkeypatch,
        {400: ((FULL, 1.2), (FULL, 1.2))},
        fail_seeds=frozenset({400}),
    )

    report = run_generations(n_generations=2, count=2, base_seed=400, out_root=tmp_path)

    assert report["stopped_reason"] == STOP_BASE_FAILED
    assert report["champion"] is None
    assert (report["completed"], report["failed"]) == (0, 1)
    assert report["generations"][0]["status"] == "error"
    assert report["plateau"]["status"] == "insufficient"  # nötr başlangıç
    events = _read_events(tmp_path)
    (failed_event,) = _events_by_name(events, "gen_failed")
    assert failed_event["generation"] == "000"
    complete = _events_by_name(events, MULTIGEN_COMPLETE_EVENT)[-1]
    assert complete["stopped_reason"] == STOP_BASE_FAILED
    assert "champion_generation" not in complete  # dürüst rapor: şampiyon yok


# --------------------------------------------------- W8: süre kaydı + bayraklar


def test_epoch_times_and_report_are_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her nesil süresi ``epoch_times.json``'a yazılır; tam rapor diske düşer."""
    _install_stubs(
        monkeypatch,
        {
            101: ((FULL, 1.2), (FAIL, 1.2)),
            102: ((FULL, 1.2), (FAIL, 1.2)),
            (102, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
        },
    )

    report = run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    times_path = tmp_path / "epoch_times.json"
    assert times_path.is_file()
    assert report["epoch_times_path"] == str(times_path)
    data = json.loads(times_path.read_text(encoding="utf-8"))
    assert data["n_planned"] == 2 and data["completed_epochs"] == 2
    epochs = data["epochs"]
    assert [item["generation"] for item in epochs] == [0, 1]
    assert [item["mode"] for item in epochs] == ["base", "evolve"]
    assert all(item["status"] == "ok" for item in epochs)
    assert all(isinstance(item["wall_s"], float) and item["wall_s"] >= 0.0 for item in epochs)
    assert all("run_wall_s" in item for item in epochs)
    # Eşleştirilmiş koşu tur süresine dâhil (ayrı paired_wall_s kanıtı).
    assert epochs[1]["paired"] is True
    assert isinstance(epochs[1]["paired_wall_s"], float)
    assert epochs[1]["paired_wall_s"] >= 0.0
    assert data["total_wall_s"] >= epochs[-1]["wall_s"]
    assert report["epoch_times"] == epochs

    report_file = tmp_path / "run_generations_report.json"
    assert report_file.is_file()
    assert report["report_path"] == str(report_file)
    saved = json.loads(report_file.read_text(encoding="utf-8"))
    assert saved["completed"] == 2 and saved["n_planned"] == 2
    assert saved["epoch_times"] == epochs
    assert saved["early_stop"] is True and saved["base_use_twin"] is True
    assert saved["paired"] is True


def test_base_generation_uses_twin_real_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gen 0 tabanı varsayılan olarak twin-real koşar (evrilmiş nesillerle aynı mod)."""
    runners = _install_stubs(
        monkeypatch,
        {
            60: ((FULL, 1.2),),
            61: ((FULL, 1.0),),
        },
    )

    run_generations(n_generations=2, count=1, base_seed=60, out_root=tmp_path)

    calls = [call for runner in runners for call in runner.calls]
    assert any(call["seed"] == 60 and call["twin"] is True for call in calls)
    assert all(call["twin"] is True for call in calls)


def test_base_fallback_flag_restores_old_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``base_use_twin=False`` gen 0'ı fallback, evrilmiş nesilleri twin-real koşar."""
    runners = _install_stubs(
        monkeypatch,
        {
            70: ((FULL, 1.2),),
            71: ((FULL, 1.0),),
        },
    )

    report = run_generations(
        n_generations=2, count=1, base_seed=70, out_root=tmp_path, base_use_twin=False
    )

    calls = [call for runner in runners for call in runner.calls]
    assert any(call["seed"] == 70 and call["twin"] is False for call in calls)
    assert any(call["seed"] == 71 and call["twin"] is True for call in calls)
    assert report["base_use_twin"] is False


def test_no_early_stop_runs_all_planned_generations_on_plateau(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``early_stop=False``: tavan boost'ta durgunluk sürse de planlanan nesil sayısı koşulur."""
    stagnant_script: dict[int, tuple[tuple[str, float], ...]] = {
        seed: ((FULL, 1.2), (FAIL, 1.2)) for seed in range(140, 146)
    }
    _install_stubs(monkeypatch, stagnant_script)

    report = run_generations(
        n_generations=6, count=2, base_seed=140, out_root=tmp_path, early_stop=False
    )

    assert report["completed"] == 6 and report["failed"] == 0
    assert report["n_planned"] == 6
    assert report["stopped_reason"] == STOP_COMPLETED
    assert report["plateau"]["detected"] is True
    assert len(report["epoch_times"]) == 6
    saved = json.loads((tmp_path / "epoch_times.json").read_text(encoding="utf-8"))
    assert saved["completed_epochs"] == 6 and len(saved["epochs"]) == 6


# ------------------------------------------- W9-B3: eşleştirilmiş değerlendirme


def test_paired_incumbent_runs_same_pool_in_separate_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Şampiyon adayla AYNI havuzda (seed/count/twin-real) ayrı kökte koşulur.

    CRN kanıtı: seed 102'de iki koşum vardır (aday ``gen001-evolved`` +
    eşleştirilmiş şampiyon ``gen0-baseline``); ikisi de aynı senaryo
    kimliklerini ve twin-real modunu kullanır. Şampiyonun tanımı kendi run
    dizininden yüklenir; çıktı ``incumbent_eval/artifacts/gen1_run`` altına
    yazılır, adayın ``artifacts/gen1_run`` paketi kirlenmez.
    """
    runners = _install_stubs(
        monkeypatch,
        {
            101: ((FULL, 1.2), (FAIL, 1.2)),
            102: ((FULL, 1.2), (FAIL, 1.2)),
            (102, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2)),
        },
    )

    run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    calls = [call for runner in runners for call in runner.calls]
    seed_102 = [call for call in calls if call["seed"] == 102]
    assert [call["name"] for call in seed_102] == ["gen001-evolved", "gen0-baseline"]
    assert seed_102[0]["scenario_ids"] == seed_102[1]["scenario_ids"] == [
        "m102-000000",
        "m102-000001",
    ]
    assert seed_102[0]["twin"] is True and seed_102[1]["twin"] is True

    candidate_root = tmp_path / "artifacts" / "gen1_run"
    paired_root = tmp_path / INCUMBENT_EVAL_DIRNAME / "artifacts" / "gen1_run"
    # Aday paketi kendi havuz sonuçlarını taşır; eşleştirilmiş kopya ayrı kökte.
    candidate_summaries = json.loads(
        (candidate_root / "flight_summaries.json").read_text(encoding="utf-8")
    )
    paired_summaries = json.loads(
        (paired_root / "flight_summaries.json").read_text(encoding="utf-8")
    )
    assert [row["outcome"] for row in candidate_summaries] == [FULL, FULL]
    assert [row["outcome"] for row in paired_summaries] == [FULL, FAIL]
    # W10 slim paired: eşleştirilmiş koşu telemetri/snapshot YAZMAZ (skor/karar
    # için flight_summaries yeterli); adayın kendi paketi tam kalır.
    assert not (paired_root / "gen_001").exists()
    assert not list(paired_root.glob("champion_flight_*"))
    assert (candidate_root / "gen_001" / "metrics.json").is_file()
    # Eşleştirilmiş koşu şampiyonun TANIMINI kullanır (kendi adı/kimliği).
    base_autopilot = json.loads(
        (tmp_path / "artifacts" / "gen0_run" / "autopilot_def.json").read_text(encoding="utf-8")
    )
    paired_autopilot = json.loads(
        (paired_root / "autopilot_def.json").read_text(encoding="utf-8")
    )
    candidate_autopilot = json.loads(
        (candidate_root / "autopilot_def.json").read_text(encoding="utf-8")
    )
    assert paired_autopilot["name"] == "gen0-baseline"
    assert paired_autopilot["gains"] == base_autopilot["gains"]
    assert candidate_autopilot["name"] == "gen001-evolved"
    # Eşleştirilmiş koşu adayın olay günlüğüne karışmaz (ayrı out_root).
    assert not (tmp_path / INCUMBENT_EVAL_DIRNAME / "artifacts" / EVENTS_FILENAME).exists()


def test_paired_same_pool_holds_candidate_that_unpaired_would_promote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W8 tohum hatası regresyonu: aynı-havuz karşılaştırması şampiyonu korur.

    Taban kendi havuzunda (seed 101) skoru 0.105882; aday seed 102'de 0.400.
    Eski (eşleştirilmemiş) kural adayı yükseltirdi. Eşleştirilmiş şampiyon
    seed 102'de 0.694118 → aday kaybeder (held) ve şampiyonun skoru taze
    aynı-havuz koşusundan güncellenir.
    """
    _install_stubs(
        monkeypatch,
        {
            101: ((FAIL, 1.2), (FAIL, 1.2)),  # taban: skor 0.0
            102: ((FULL, 1.2), (FULL, 1.2)),  # eşleştirilmiş taban: 1.0/1.55
            (102, "gen001-evolved"): ((FULL, 1.2), (FAIL, 1.2)),  # aday: 0.5/1.55
        },
    )

    report = run_generations(n_generations=2, count=2, base_seed=101, out_root=tmp_path)

    records = {record["generation"]: record for record in report["generations"]}
    promotion = records[1]["promotion"]
    assert promotion["decision"] == "held"
    assert promotion["paired"] is True and promotion["incumbent_seed"] == 102
    assert promotion["candidate_score"] == pytest.approx(0.5 / 1.55)
    assert promotion["incumbent_score"] == pytest.approx(1.0 / 1.55)
    assert promotion["incumbent_score"] > promotion["candidate_score"]
    assert promotion["veto_reasons"] == ["tam_basari_dususu"]  # aday tam oranı düşük
    # Adayın kendi skoru ayrı; eşleştirilmiş şampiyon skoru ayrı alanlarda.
    assert records[1]["score"] == pytest.approx(0.5 / 1.55)
    assert records[1]["paired_incumbent_score"] == pytest.approx(1.0 / 1.55)
    assert records[0]["score"] == pytest.approx(0.0)
    # Şampiyon SKORU aynı-havuz koşusuyla güncellenir; tanımı/paketi değişmez.
    assert report["champion"]["generation"] == 0
    assert report["champion"]["score"] == pytest.approx(1.0 / 1.55)
    assert report["champion"]["snapshot_dir"] == records[0]["snapshot_dir"]
    # Eski eşleştirilmemiş kıyas (aday 0.3226 > taban 0.0) yükseltirdi.
    assert score(records[1]) > score(records[0])


def test_robust_g_prevents_single_extreme_flight_from_deciding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tek uç 4.0 g'lık uçuş p99'u 4.0 yapar; sağlam G (üst-2 ort. = 2.6) korur.

    Aday %100 başarılı (1 uçuş 4.0, 2 uçuş 1.2); eşleştirilmiş şampiyon
    %66.67 (hepsi 1.2). p99 ile aday 0.470588 < 0.498039 → held olurdu;
    sağlam G ile 0.611765 > 0.498039 → promoted. Yani tek uç uçuş terfi
    kararını tek başına belirlemez.
    """
    _install_stubs(
        monkeypatch,
        {
            301: ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
            302: ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
            # Tek uç uçuş 4.0 g (max_g = max_g_land = max_g_flight = 4.0).
            (302, "gen001-evolved"): ((FULL, 4.0), (FULL, 1.2), (FULL, 1.2)),
            # Eşleştirilmiş istatistik b=1, c=0 → GRI BÖLGE; 2 onay havuzu adayı
            # net üstün doğrular (b=2, c=0 → margin 0.430 > z·SE 0.354).
            1301: ((FAIL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            (1301, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
            2301: ((FAIL, 1.2), (FAIL, 1.2), (FAIL, 1.2)),
            (2301, "gen001-evolved"): ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2)),
        },
    )

    report = run_generations(n_generations=2, count=3, base_seed=301, out_root=tmp_path)

    record = report["generations"][1]
    promotion = record["promotion"]
    assert record["max_g_p99"] == pytest.approx(4.0)  # n=3'te p99 = maksimum
    assert record["max_g_robust"] == pytest.approx(2.6)  # (4.0 + 1.2) / 2
    assert record["max_g_land_p90"] == pytest.approx(1.2)  # 2. en yüksek max_g_land
    assert record["maneuver_g90"] == pytest.approx(1.2)
    assert record["paired_incumbent_max_g_p99"] == pytest.approx(1.2)
    assert record["paired_incumbent_max_g_robust"] == pytest.approx(1.2)
    assert promotion["candidate_max_g_p99"] == pytest.approx(4.0)
    assert promotion["candidate_max_g_robust"] == pytest.approx(2.6)
    assert promotion["max_g_land_p90"] == pytest.approx(1.2)
    assert promotion["incumbent_max_g_p99"] == pytest.approx(1.2)
    assert promotion["incumbent_max_g_robust"] == pytest.approx(1.2)
    assert promotion["confirm_pools"] == 2  # gri bölge → 2 onay havuzu
    assert promotion["decision"] == "promoted"
    # Kayıt skoru adayın kendi (ana havuz) skoru; terfi kararı onay havuzlarının
    # birleşik skorlarıyla verilir (aday 2/3, şampiyon 0).
    assert record["score"] == pytest.approx(1.0 / 1.55)
    assert promotion["candidate_score"] == pytest.approx((2.0 / 3.0) / 1.55)
    assert promotion["incumbent_score"] == pytest.approx(0.0)
    assert promotion["combined_margin"] == pytest.approx((2.0 / 3.0) / 1.55)
    # Karşı olgu: yalnız p99 kullanılsaydı G cezası (−(4−3)/1 = −1 ×0.20) uygulanırdı.
    candidate_p99_only = {
        "success_rate": 1.0,
        "partial_success_rate": 0.0,
        "max_g_p99": 4.0,
        "tailstrike_rate": 0.0,
    }
    assert score(candidate_p99_only) == pytest.approx(0.8 / 1.55)
    # Sağlam G (2.6 ≤ 3) ve iniş p90 (1.2 ≤ 3) ceza yazmaz (G cezası yalnız g > 3).
    robust_only = {
        "success_rate": 1.0,
        "partial_success_rate": 0.0,
        "max_g_robust": 2.6,
        "max_g_p99": 4.0,
        "tailstrike_rate": 0.0,
    }
    assert score(robust_only) == pytest.approx(1.0 / 1.55)
    # Rapor olaylarında iki G değeri de görünür.
    promotion_events = _events_by_name(_read_events(tmp_path), PROMOTION_EVENT)
    promotion_event = promotion_events[-1]
    assert promotion_event["candidate_max_g_p99"] == "4.000"
    assert promotion_event["candidate_max_g_robust"] == "2.600"
    assert promotion_event["incumbent_max_g_p99"] == "1.200"
    assert promotion_event["incumbent_max_g_robust"] == "1.200"
    assert promotion_event["max_g_land_p90"] == "1.200"
    completed_event = _events_by_name(_read_events(tmp_path), "gen_completed")[-1]
    assert completed_event["max_g_p99"] == "4.000"
    assert completed_event["max_g_robust"] == "2.600"
    assert completed_event["max_g_land_p90"] == "1.200"


# --------------------------------------------------- W9-B3: tekrar tespiti


def test_duplicate_candidate_definition_is_held_without_paired_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Aynı aday tanımı ikinci kez üretilirse eşleştirilmiş uçuş yapılmaz.

    gen_002 ve gen_003 aynı şampiyondan (gen_001) aynı ağırlık/adımla
    türetilir: tanım parmak izi birebir aynıdır (ad/kimlik/nesil hariç).
    gen_003'te aday kendi script'inde kazanacak kadar iyi olsa bile eşleştirilmiş
    uçuş çağrısı yapılmaz; tur ``held`` + ``duplicate_of=2`` kaydedilir.
    W9 keşif rotasyonu (her evrim turunda farklı canlı hedef → her aday farklı
    tanım) bu senaryoda kapatılır: tekrar tespiti güvenlik ağı izole sınanır.
    """
    import orchestrator.multigen as multigen_mod

    monkeypatch.setattr(multigen_mod, "EXPLORATION_START_GENERATION", 99)
    # Morf öneri döngüsü de (planform/planform/auto) sabitlenir: aksi hâlde
    # gen_002 (planform) ve gen_003 (auto) farklı morph_genes üretir.
    morphology_mod = pytest.importorskip("airframe.morphology")
    monkeypatch.setattr(morphology_mod, "morph_proposal_for_round", lambda _i: "planform")
    one_full = ((FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2), (FAIL, 1.2))  # %25
    two_full = ((FULL, 1.2), (FULL, 1.2), (FAIL, 1.2), (FAIL, 1.2))  # %50
    three_full = ((FULL, 1.2), (FULL, 1.2), (FULL, 1.2), (FAIL, 1.2))  # %75
    all_fail = ((FAIL, 1.2),) * 4  # %0 → 0.0
    all_full = ((FULL, 1.2),) * 4  # %100 → 1.0/1.55 = 0.645161
    soft_full = ((FULL, 1.0),) * 4  # %100, g ≤ 3 → G cezası 0 → 0.645161
    runners = _install_stubs(
        monkeypatch,
        {
            500: one_full,  # gen_000: %25 → 0.161290
            # gen_001 (seed 501): aday %50; eşleştirilmiş taban %0 (b=2, c=0,
            # n=4 → margin 0.3226 > z·SE 0.3065) → promoted (0.322581).
            501: all_fail,
            (501, "gen001-evolved"): two_full,
            # gen_002 (seed 502): aday %75; eşleştirilmiş şampiyon gen_001 %100
            # → held (şampiyon skoru taze eşleştirilmiş koşudan 0.645161).
            502: all_full,
            (502, "gen002-evolved"): three_full,
            # gen_003 (seed 503): evolve (keşif kapalı + morf önerisi sabit) aynı
            # şampiyondan (gen_001) aynı tanımı üretir → tekrar tespiti; paired YOK.
            503: two_full,
            (503, "gen003-evolved"): soft_full,
        },
    )

    report = run_generations(n_generations=4, count=4, base_seed=500, out_root=tmp_path)

    records = {record["generation"]: record for record in report["generations"]}
    assert records[1]["promotion"]["decision"] == "promoted"
    assert records[1]["promotion"]["candidate_score"] == pytest.approx(0.5 / 1.55)
    assert records[2]["promotion"]["decision"] == "held"
    assert records[2]["promotion"]["incumbent_score"] == pytest.approx(1.0 / 1.55)
    gen3 = records[3]
    assert gen3["status"] == "ok"
    assert gen3["duplicate_of"] == 2
    assert gen3.get("duplicate_airframe_of") is None  # tam tanım kontrolü önce gelir
    assert gen3["paired"] is False
    assert gen3["definition_fingerprint"] == records[2]["definition_fingerprint"]
    assert gen3["score"] == pytest.approx(1.0 / 1.55)  # adayın kendi skoru
    assert gen3["promotion"]["decision"] == "held"
    assert gen3["promotion"]["duplicate_of"] == 2
    assert gen3["promotion"]["paired"] is False
    assert gen3["promotion"]["incumbent_seed"] is None
    assert "gen_002" in gen3["promotion"]["note"]
    assert gen3["promotion"]["incumbent_score"] == pytest.approx(1.0 / 1.55)
    # Şampiyon değişmedi; raporun durma nedeni tekrar tespitinden etkilenmedi.
    assert report["champion"]["generation"] == 1
    assert report["champion"]["snapshot_dir"] == records[1]["snapshot_dir"]
    assert report["champion"]["score"] == pytest.approx(1.0 / 1.55)
    assert report["stopped_reason"] == STOP_COMPLETED
    # seed 503'te YALNIZ aday koşumu var; eşleştirilmiş şampiyon çağrısı yok.
    calls = [call for runner in runners for call in runner.calls]
    seed_503 = [call for call in calls if call["seed"] == 503]
    assert len(seed_503) == 1
    assert seed_503[0]["name"] == "gen003-evolved"
    # Önceki tur (seed 502) eşleştirilmiş koşuyu yaptı: aday + şampiyon gen_001.
    seed_502 = [call for call in calls if call["seed"] == 502]
    assert {call["name"] for call in seed_502} == {"gen002-evolved", "gen001-evolved"}
    # Olay ve süre kayıtları tekrar kararını taşır.
    events = {event["generation"]: event for event in _events_by_name(
        _read_events(tmp_path), PROMOTION_EVENT
    )}
    assert events["003"]["decision"] == "held"
    assert events["003"]["duplicate_of"] == "002"
    assert events["003"]["paired"] == "False"
    assert "(parmak izi aynı)" in events["003"]["note"]
    epoch3 = report["epoch_times"][3]
    assert epoch3["paired"] is False and epoch3["duplicate_of"] == 2


def test_duplicate_period_key_uses_champion_generation() -> None:
    """Dönem anahtarı şampiyon neslidir: yeni şampiyon → yeni değerlendirme."""
    evaluated = {(0, "fp-abc"): 2}
    assert _duplicate_of(evaluated, 0, "fp-abc") == 2
    assert _duplicate_of(evaluated, 1, "fp-abc") is None  # farklı şampiyon dönemi
    assert _duplicate_of(evaluated, 0, None) is None  # parmak izi yok → tekrar yok


def test_definition_fingerprint_ignores_metadata_and_detects_changes(
    tmp_path: Path,
) -> None:
    """Parmak izi üst veriden (ad/kimlik/nesil) bağımsız; tanım değişince değişir."""

    def write_def(
        name: str,
        aircraft: dict[str, Any],
        autopilot: dict[str, Any],
        profile: dict[str, Any] | None = None,
    ) -> Path:
        run_dir = tmp_path / name
        run_dir.mkdir(parents=True)
        (run_dir / "aircraft_def.json").write_text(
            json.dumps(aircraft), encoding="utf-8"
        )
        (run_dir / "autopilot_def.json").write_text(
            json.dumps(autopilot), encoding="utf-8"
        )
        if profile is not None:
            (run_dir / "profile.json").write_text(json.dumps(profile), encoding="utf-8")
        return run_dir

    aircraft = {
        "aircraft_id": "jet_f16class_g002",
        "generation": 2,
        "geometry": {"wingspan_m": 9.96, "wing_area_m2": 27.87},
        "mass": {"empty_kg": 7000.0, "mtow_kg": 11200.0},
        "engine": {"type": "turbofan", "count": 1, "max_thrust_n": 76000.0},
    }
    autopilot = {
        "name": "gen002-evolved",
        "generation": 2,
        "family": "px4_param",
        "source": "twin",
        "gains": {"fw_throttle_kp": 0.42},
        "structure": {"blocks": ["position_ctrl", "rate_ctrl"]},
    }
    profile = {
        "source": "x",
        "total_s": 760.0,
        "phases": [{"name": "CRUISE", "speed_kt": 250.0}],
    }
    first = write_def("a", aircraft, autopilot, profile)
    # Aynı tanım, farklı üst veri (aircraft_id/generation/name) → aynı iz.
    renamed_aircraft = {**aircraft, "aircraft_id": "jet_f16class_g003", "generation": 3}
    renamed_autopilot = {**autopilot, "name": "gen003-evolved", "generation": 3}
    second = write_def("b", renamed_aircraft, renamed_autopilot, profile)
    # Profil izi üst verisi (source/total_s) değişse de fazlar aynı → aynı iz.
    trace_only = {"source": "başka", "total_s": 999.0, "phases": profile["phases"]}
    third = write_def("c", renamed_aircraft, renamed_autopilot, trace_only)
    fp = _definition_fingerprint(first)
    assert fp is not None and len(fp) == 64
    assert _definition_fingerprint(second) == fp
    assert _definition_fingerprint(third) == fp
    # Kazanç değişimi → farklı iz.
    tuned_autopilot = {**renamed_autopilot, "gains": {"fw_throttle_kp": 0.5}}
    assert _definition_fingerprint(write_def("d", renamed_aircraft, tuned_autopilot, profile)) != fp
    # Profil fazı değişimi → farklı iz (profil yoksa None fazı, farklı iz).
    changed_profile = {**profile, "phases": [{"name": "CRUISE", "speed_kt": 240.0}]}
    assert (
        _definition_fingerprint(write_def("e", renamed_aircraft, renamed_autopilot, changed_profile))
        != fp
    )
    assert (
        _definition_fingerprint(write_def("f", renamed_aircraft, renamed_autopilot))
        != fp
    )
    # Zorunlu tanım dosyası yoksa parmak izi çıkarılamaz → None (tekrar sayılmaz).
    empty_dir = tmp_path / "bos"
    empty_dir.mkdir()
    assert _definition_fingerprint(empty_dir) is None
    assert _definition_fingerprint(tmp_path / "yok") is None


# ------------------------------------------------------- W9-B3: --no-paired


def test_paired_false_restores_unpaired_comparison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``paired=False``: eşleştirilmiş koşu yok, eski kıyaslama; sağlam G kalır."""
    runners = _install_stubs(
        monkeypatch,
        {
            101: ((FAIL, 1.2), (FAIL, 1.2)),
            102: ((FULL, 1.2), (FULL, 1.2)),
        },
    )

    report = run_generations(
        n_generations=2, count=2, base_seed=101, out_root=tmp_path, paired=False
    )

    calls = [call for runner in runners for call in runner.calls]
    seed_102 = [call for call in calls if call["seed"] == 102]
    assert len(seed_102) == 1 and seed_102[0]["name"] == "gen001-evolved"
    assert not (tmp_path / INCUMBENT_EVAL_DIRNAME).exists()
    record = report["generations"][1]
    promotion = record["promotion"]
    assert promotion["decision"] == "promoted"
    assert promotion["paired"] is False
    assert promotion["incumbent_seed"] is None
    assert promotion["candidate_score"] == pytest.approx(1.0 / 1.55)
    assert promotion["incumbent_score"] == pytest.approx(0.0)  # tabanın kendi ölçümü
    assert promotion["se"] is None  # eşleştirilmemiş mod: SE/veto yok
    assert promotion["veto_reasons"] == []
    assert record["paired"] is False
    assert record["paired_incumbent_score"] == pytest.approx(0.0)
    assert record["max_g_robust"] == pytest.approx(1.2)
    assert record["max_g_land_p90"] == pytest.approx(1.2)
    assert report["paired"] is False
    assert report["champion"]["generation"] == 1
    assert _robust_g_from_run_dir(tmp_path / "artifacts" / "gen0_run") == pytest.approx(1.2)
