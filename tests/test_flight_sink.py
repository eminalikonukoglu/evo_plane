"""Batış tanımı ve telemetri kanalı testleri (A10 QA & Entegrasyon — A4 güncesi).

``runner_jsbsim/flight.py``'ın yeni batış tanımı jsbsim KOŞUMSUZ sınanır:

* ``sink_rate_ms`` = temas penceresi ortalaması: ``TD_WIN_SAMPLES`` fizik
  adımlık (0,2 sn ≈ 24 örnek) pencerenin ortalama dikey hızı; m/s, aşağı
  pozitif — ``CRASH_SINK_MS`` eşiği aynı birimde ve temas penceresiyle uyumlu
* faz-5 A3 kapısı ``td_sink``'i ft/s'e çevirerek tüketir (birim tutarlılığı)
* ``_TelemetryWriter`` CSV meta satırı ``#`` önekli yorumdur: A1'in
  ``_telemetry_rows`` okuyucusu (``orchestrator.run0``) meta satırını
  atlayarak yazıcı çıktısını birebir sözer
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import pytest

from orchestrator.run0 import _telemetry_rows
from runner_jsbsim.flight import (
    CRASH_SINK_MS,
    DT,
    FPS2MS,
    TD_WIN_SAMPLES,
    TD_WINDOW_S,
    _eval_gate,
    _TelemetryWriter,
)

#: ``run_flight`` 100 Hz telemetri başlığı (yazıcı `_HEADER` düzeninin aynısı).
TELEMETRY_HEADER: str = (
    "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
    "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
)


def _write_sample_csv(path: Path, twin_mode: str = "fallback") -> int:
    """Yazıcıyla iki satırlık örnek CSV üretir; meta satırı dahildir."""
    writer = _TelemetryWriter(path)
    writer.write([0.0, 0, 100.0, 50.0, 180.0, 303.8, 2.5, 0.15, 0.01, 0.3, 1.0, 0.5])
    writer.write([0.01, 0, 100.1, 50.1, 180.1, 303.9, 2.6, 0.16, 0.01, 0.3, 1.0, 0.5])
    writer.finalize(twin_mode, twin_stub=False, twin_fault=False)
    return writer.rows


# ------------------------------------------------------------------ batış tanımı


def test_sink_definition_constants_and_contact_window_average() -> None:
    """Temas penceresi: 0,2 sn ≈ 24 fizik adımı; eşik m/s biriminde uyumlu."""
    assert DT == pytest.approx(1.0 / 120.0)
    assert TD_WINDOW_S == pytest.approx(0.2)
    assert TD_WIN_SAMPLES == round(TD_WINDOW_S / DT) == 24
    assert CRASH_SINK_MS == pytest.approx(6.0)

    # Birim zinciri: koşum pencereye -hdot · FPS2MS yazar (m/s, aşağı pozitif);
    # 6 m/s dalışın fps karşılığı geri çevrildiğinde eşiğin kendisidir.
    descent_fps = 6.0 / FPS2MS  # ≈ 19.685 fps aşağı
    assert descent_fps * FPS2MS == pytest.approx(CRASH_SINK_MS, rel=1e-9)

    # Eşik sınırı (tam 6.0 m/s pencere ortalaması; dyadic seçim: birebir 6.0):
    # sıkı > karşılaştırması eşitlikte kaza sayılmaz.
    at_limit = deque([4.0] * 12 + [8.0] * 12)
    sink = max(0.0, sum(at_limit) / len(at_limit))
    assert sink == CRASH_SINK_MS
    assert not sink > CRASH_SINK_MS

    # Pencere ortalaması eşiğin altında/üstündeyse karar net değişir.
    below = max(0.0, sum(deque([5.5] * TD_WIN_SAMPLES)) / TD_WIN_SAMPLES)
    assert below < CRASH_SINK_MS  # sert iniş sayılmaz
    beyond = max(0.0, sum(deque([6.5] * TD_WIN_SAMPLES)) / TD_WIN_SAMPLES)
    assert beyond > CRASH_SINK_MS  # aşım → kaza eşiği

    single = deque([6.0] * 1)  # tek-örnek: pencere tanımıyla karışmaz
    assert len(single) != TD_WIN_SAMPLES


def test_eval_gate_phase5_consumes_td_sink_in_matching_units() -> None:
    """INIS kapısı td_sink'i ft/s'e çevirir; kaza seviyesi batış kapıyı kırar."""
    gentle = _eval_gate(5, None, {"touched": True, "td_sink": 3.0})
    assert gentle["phase"] == "INIS"
    assert gentle["gate"] == "sink_rate < 600 fpm"
    assert gentle["threshold"] == pytest.approx(10.1)
    assert gentle["value"] == pytest.approx(3.0 / FPS2MS, abs=1e-2)  # ≈ 9.84 ft/s
    assert gentle["passed"] is True

    crash_level = _eval_gate(5, None, {"touched": True, "td_sink": CRASH_SINK_MS})
    assert crash_level["value"] == pytest.approx(CRASH_SINK_MS / FPS2MS, abs=1e-2)
    assert crash_level["passed"] is False  # 6.0 m/s ≈ 19.7 ft/s > 10.1 eşik

    go_around = _eval_gate(5, None, {"touched": False, "td_sink": 0.0})
    assert go_around["value"] is None  # temas yok: kapı ölçülemez
    assert go_around["passed"] is False


# ----------------------------------------------------------------- telemetri CSV


def test_telemetry_writer_meta_line_is_comment_prefixed(tmp_path: Path) -> None:
    """Meta satırı veri satırlarının SONUNA eklenir ve ``#`` ile başlar."""
    path = tmp_path / "nested" / "champion_flight_m1-000000.csv"

    rows_written = _write_sample_csv(path, twin_mode="real")

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == TELEMETRY_HEADER.rstrip("\n")  # başlık ilk satır
    assert len(lines) == rows_written + 2  # başlık + 2 veri + 1 meta
    meta = lines[-1]
    assert meta.startswith("# meta ")  # CSV okuyucuları için yorum satırı
    assert "twin_mode=real" in meta
    assert "twin_stub=False" in meta
    assert "twin_fault=False" in meta
    assert f"data_rows={rows_written}" in meta


def test_telemetry_rows_skip_writer_meta_comment(tmp_path: Path) -> None:
    """A1 okuyucusu yazıcı CSV'sini meta satırını atlayarak bütünün okur."""
    path = tmp_path / "champion_flight_m1-000000.csv"
    _write_sample_csv(path)

    rows = _telemetry_rows(path)

    assert len(rows) == 2  # meta satırı satır sayısına karışmaz
    assert all(isinstance(row["phase"], int) and row["phase"] == 0 for row in rows)
    assert rows[0]["alt_ft"] == pytest.approx(100.0)
    assert rows[0]["cross_m"] == pytest.approx(0.5)
    assert rows[1]["hdot_fps"] == pytest.approx(2.6)

    meta_only = tmp_path / "meta_only.csv"
    meta_only.write_text(
        TELEMETRY_HEADER + "# meta twin_mode=fallback twin_stub=False data_rows=0\n",
        encoding="utf-8",
    )
    assert _telemetry_rows(meta_only) == []  # yalnız meta: boş ama patlamaz
