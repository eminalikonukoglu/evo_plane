"""W12 D2 A1 — doğrusallaştırma (``runner_jsbsim/linear.py``) KAPI 2 testleri.

Şart (plan §5 KAPI 2): "Lineer model — Sonlu farkla baskın modlarda en çok
%10 fark". Kapsam (``@pytest.mark.sim`` — gerçek JSBSim + FGLinearization):

* 6 nokta (5000/300; 15000/200,300,450; 22000/300,450) ok,
* A 12×12 / B 12×4, ``x_names`` (12) / ``u_names`` (4), trim bloğu dolu,
* ``finite_diff_check.within_10pct`` hepsi True ve ``max_rel_diff ≤ 0.10``,
* ``fcs_states_included is False`` (FCS iç durumları modele girmez),
* determinizm (aynı nokta → aynı A/B/trim/modes), JSON serileştirilebilir,
* hatalı nokta → ``ok=False`` + ``reason`` (diğer noktalar etkilenmez),
* ``AircraftDefinition.example()`` (iki motor) 1 nokta ok,
* ``mass_kg`` kütle etkisi (trim kütlesi + A değişir).
"""

from __future__ import annotations

import json
import math

import pytest

from runner_jsbsim.linear import FCS_STATES_INCLUDED, FD_STEP, linearize_aircraft

POINTS_6: tuple[dict[str, float], ...] = (
    {"alt_ft": 5000.0, "vc_kt": 300.0},
    {"alt_ft": 15000.0, "vc_kt": 200.0},
    {"alt_ft": 15000.0, "vc_kt": 300.0},
    {"alt_ft": 15000.0, "vc_kt": 450.0},
    {"alt_ft": 22000.0, "vc_kt": 300.0},
    {"alt_ft": 22000.0, "vc_kt": 450.0},
)
X_NAMES = ("Vt", "Alpha", "Theta", "Q", "Beta", "Phi", "P", "Psi", "R",
           "Latitude", "Longitude", "Alt")
U_NAMES = ("ThtlCmd", "DaCmd", "DeCmd", "DrCmd")
TRIM_KEYS = {
    "alt_ft", "vc_kt", "vt_fps", "mach", "alpha_deg", "theta_deg", "phi_deg",
    "beta_deg", "elevator_pos_rad", "aileron_pos_rad", "rudder_pos_rad",
    "throttle_pos_norm", "throttle_cmd_norm", "thrust_lbs", "mass_kg",
    "engine_count", "residual_max", "residual",
}


def _max_abs_diff(a: list[list[float]], b: list[list[float]]) -> float:
    return max(abs(x - y) for row_a, row_b in zip(a, b) for x, y in zip(row_a, row_b))


@pytest.mark.sim
def test_sim_six_points_ok_shape_trim_and_finite_diff() -> None:
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition

    aircraft_def = default_aircraft_definition().to_dict()
    results = linearize_aircraft(aircraft_def, [dict(point) for point in POINTS_6])
    assert len(results) == len(POINTS_6)
    worst_overall = 0.0
    for point, result in zip(POINTS_6, results):
        label = f"{point['alt_ft']:.0f}/{point['vc_kt']:.0f}"
        assert result["ok"] is True, f"{label}: {result.get('reason')}"
        assert result["reason"] is None
        assert result["alt_ft"] == pytest.approx(point["alt_ft"])
        assert result["vc_kt"] == pytest.approx(point["vc_kt"])
        assert result["x_names"] == list(X_NAMES)
        assert result["u_names"] == list(U_NAMES)
        assert len(result["x_names"]) == 12 and len(result["u_names"]) == 4
        A, B = result["A"], result["B"]
        assert len(A) == 12 and all(len(row) == 12 for row in A)
        assert len(B) == 12 and all(len(row) == 4 for row in B)
        assert all(math.isfinite(v) for row in A for v in row)
        assert all(math.isfinite(v) for row in B for v in row)
        assert result["fcs_states_included"] is False
        assert FCS_STATES_INCLUDED is False
        assert isinstance(result["fcs_note"], str) and result["fcs_note"]

        trim = result["trim"]
        assert isinstance(trim, dict) and TRIM_KEYS <= set(trim)
        assert trim["alt_ft"] == pytest.approx(point["alt_ft"], abs=1.0)
        assert trim["vc_kt"] == pytest.approx(point["vc_kt"], abs=1.0)
        assert trim["mass_kg"] > 0.0 and trim["thrust_lbs"] > 0.0
        assert trim["residual_max"] < 0.5
        assert abs(trim["alpha_deg"]) < 20.0
        assert trim["throttle_pos_norm"] > 0.0  # art-yakıcı bölgesinde 1'i aşabilir (>1.1)
        assert trim["engine_count"] >= 1

        modes = result["modes"]
        for name in ("short_period", "phugoid", "dutch_roll", "spiral", "roll_subsidence"):
            assert name in modes, f"{label}: mod {name} yok"
        assert modes["short_period"]["wn"] > 0.0
        assert modes["phugoid"]["wn"] > 0.0

        fd = result["finite_diff_check"]
        assert fd["ok"] is True, f"{label}: {fd.get('reason')}"
        assert fd["h"] == pytest.approx(FD_STEP)
        assert fd["within_10pct"] is True, f"{label}: en kötü {fd}"
        assert 0.0 <= fd["max_rel_diff"] <= 0.10, f"{label}: {fd['max_rel_diff']}"
        assert isinstance(fd["worst_metric"], str)
        assert isinstance(fd["relative_diff"], dict) and fd["relative_diff"]
        assert isinstance(fd["modes"], dict) and "short_period" in fd["modes"]
        worst_overall = max(worst_overall, float(fd["max_rel_diff"]))
    assert worst_overall <= 0.10

    # JSON serileştirilebilir (NaN yok).
    encoded = json.dumps(results, allow_nan=False)
    assert len(encoded) > 1000


@pytest.mark.sim
def test_sim_determinism_and_point_isolation() -> None:
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition

    aircraft_def = default_aircraft_definition().to_dict()
    first = linearize_aircraft(aircraft_def, [{"alt_ft": 15000.0, "vc_kt": 300.0}])[0]
    second = linearize_aircraft(aircraft_def, [{"alt_ft": 15000.0, "vc_kt": 300.0}])[0]
    assert first["ok"] is True and second["ok"] is True
    assert first["A"] == second["A"]
    assert first["B"] == second["B"]
    assert first["x0"] == second["x0"] and first["u0"] == second["u0"]
    assert first["trim"] == second["trim"]
    assert first["modes"] == second["modes"]
    assert first["finite_diff_check"]["max_rel_diff"] == second["finite_diff_check"]["max_rel_diff"]


@pytest.mark.sim
def test_sim_bad_points_return_ok_false_with_reason_and_do_not_affect_others() -> None:
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition

    aircraft_def = default_aircraft_definition().to_dict()
    points = [
        {"alt_ft": -1.0, "vc_kt": 300.0},   # geçersiz irtifa
        {"alt_ft": 15000.0, "vc_kt": 0.0},  # geçersiz hız
        {"alt_ft": 15000.0, "vc_kt": 300.0},  # geçerli (izolasyon kanıtı)
        {"alt_ft": 60000.0, "vc_kt": 50.0},  # trim başarısız (fiziksel olarak imkânsız)
    ]
    results = linearize_aircraft(aircraft_def, points)
    assert len(results) == 4
    for index in (0, 1, 3):
        bad = results[index]
        assert bad["ok"] is False, index
        assert isinstance(bad["reason"], str) and bad["reason"]
        assert bad["A"] is None and bad["B"] is None and bad["trim"] is None
        assert bad["alt_ft"] == pytest.approx(points[index]["alt_ft"])
        assert bad["vc_kt"] == pytest.approx(points[index]["vc_kt"])
        assert bad["fcs_states_included"] is False
        assert bad["finite_diff_check"]["ok"] is False
    assert "alt_ft" in results[0]["reason"]
    assert "vc_kt" in results[1]["reason"]
    assert "trim" in results[3]["reason"].lower()
    good = results[2]
    assert good["ok"] is True and good["finite_diff_check"]["within_10pct"] is True
    # Geçersiz aircraft_def → her nokta ok=False + neden (çöküş yok).
    broken = linearize_aircraft(["not", "a", "dict"], [points[2]])  # type: ignore[arg-type]
    assert len(broken) == 1 and broken[0]["ok"] is False and "sözlük" in broken[0]["reason"]


@pytest.mark.sim
def test_sim_example_two_engine_point_ok() -> None:
    pytest.importorskip("jsbsim")
    from airframe.definition import AircraftDefinition

    aircraft_def = AircraftDefinition.example().to_dict()
    assert aircraft_def["engine"]["count"] == 2
    result = linearize_aircraft(aircraft_def, [{"alt_ft": 15000.0, "vc_kt": 300.0}])[0]
    assert result["ok"] is True, result.get("reason")
    assert result["trim"]["engine_count"] == 2
    assert result["trim"]["mass_kg"] == pytest.approx(7760.78, abs=1.0)
    assert result["fcs_states_included"] is False
    assert len(result["A"]) == 12 and len(result["A"][0]) == 12
    assert len(result["B"]) == 12 and len(result["B"][0]) == 4
    fd = result["finite_diff_check"]
    assert fd["ok"] is True and fd["within_10pct"] is True and fd["max_rel_diff"] <= 0.10


@pytest.mark.sim
def test_sim_mass_kg_affects_trim_and_dynamics() -> None:
    pytest.importorskip("jsbsim")
    from airframe.definition import default_aircraft_definition

    aircraft_def = default_aircraft_definition().to_dict()
    point = {"alt_ft": 15000.0, "vc_kt": 300.0}
    light = linearize_aircraft(aircraft_def, [{**point, "mass_kg": 9000.0}])[0]
    heavy = linearize_aircraft(aircraft_def, [{**point, "mass_kg": 11000.0}])[0]
    default = linearize_aircraft(aircraft_def, [point])[0]
    assert light["ok"] is True and heavy["ok"] is True and default["ok"] is True
    assert light["trim"]["mass_kg"] == pytest.approx(9000.0, abs=1.0)
    assert heavy["trim"]["mass_kg"] == pytest.approx(11000.0, abs=1.0)
    assert light["trim"]["mass_kg"] != pytest.approx(heavy["trim"]["mass_kg"])
    # Kütle değişince A matrisi (dinamik) belirgin değişir; B de en az bir girişte değişir.
    assert _max_abs_diff(light["A"], heavy["A"]) > 1e-3
    assert _max_abs_diff(light["A"], default["A"]) > 1e-3
    assert _max_abs_diff(light["B"], heavy["B"]) > 1e-6
    # Ağır uçak aynı hızda daha yüksek hücum açısı/thrust ister.
    assert heavy["trim"]["alpha_deg"] > light["trim"]["alpha_deg"]
    assert heavy["trim"]["thrust_lbs"] > light["trim"]["thrust_lbs"]
