"""W7 — Yönetim paneli güvenlik / sağlamlık testleri (H07, H08, H09, H22, H25, H38, H41, H42).

Kapsam: katı tamsayı ayrıştırma + taşma 400; gövde başlıkları (Content-Length /
Transfer-Encoding) ve ham soket testleri; gövdenin auth'tan sonra okunması;
Content-Type / Origin doğrulaması; boş gövde reddi; genel 500 JSON + log;
JSON derinlik/RecursionError/MemoryError; token kaçışı + log maskeleme;
giriş hız sınırı (429 + Retry-After + audit); HEAD/OPTIONS/PATCH; CLI dostu
port/izin hataları, --version, EVO_* ortam değişkenleri, TLS bitiş uyarısı.
"""

from __future__ import annotations

import errno
import http.client
import io
import json
import logging
import socket
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import admin.server as server_module
from admin import auth
from admin.server import (
    INT64_MAX,
    INT64_MIN,
    MAX_BODY_BYTES,
    MAX_JSON_BODY_BYTES,
    AdminApp,
    ApiError,
    _coerce_int,
    _mask_token_in_text,
    create_server,
)
from admin.server import main as server_main

_TINY = {
    "speeds_kt": [10.0, 30.0],
    "directions_deg": [0.0],
    "mass_fractions": [1.0],
    "cg_offsets_m": [0.0],
    "failure_types": ["none", "engine"],
    "severities": [1.0],
    "onset_phases": None,
}


def _serve(app: AdminApp) -> tuple[Any, threading.Thread, str]:
    server = create_server(app, "127.0.0.1", 0)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_address[1]}"


def _stop(server: Any, thread: threading.Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _req(
    base: str,
    method: str,
    path: str,
    body: Any = None,
    *,
    token: str | None = None,
    cookie: str | None = None,
    raw_body: bytes | None = None,
    content_type: str | None = "application/json",
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, Any, bytes, dict[str, str]]:
    headers: dict[str, str] = {}
    data: bytes | None = None
    if raw_body is not None:
        data = raw_body
        if content_type is not None and content_type != "":
            headers["Content-Type"] = content_type
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        if content_type is not None and content_type != "":
            headers["Content-Type"] = content_type
    if token is not None:
        headers["X-Admin-Token"] = token
    if cookie is not None:
        headers["Cookie"] = cookie
    if extra_headers:
        headers.update(extra_headers)
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            status = int(response.status)
            resp_headers = {key.lower(): value for key, value in response.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = int(exc.code)
        resp_headers = {key.lower(): value for key, value in exc.headers.items()}
    ctype = resp_headers.get("content-type", "")
    parsed = json.loads(raw.decode("utf-8")) if "application/json" in ctype else None
    return status, parsed, raw, resp_headers


def _login(base: str, username: str, password: str) -> tuple[int, Any, dict[str, str]]:
    status, data, _, headers = _req(
        base, "POST", "/api/login", {"username": username, "password": password}
    )
    return status, data, headers


def _raw_request(port: int, payload: bytes, *, timeout: float = 5.0) -> bytes:
    """Ham TCP isteği gönderir ve sunucu bağlantıyı kapatana dek tüm yanıtı okur."""
    chunks: list[bytes] = []
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(payload)
        while True:
            try:
                data = sock.recv(65536)
            except (TimeoutError, ConnectionResetError, OSError):
                break
            if not data:
                break
            chunks.append(data)
    return b"".join(chunks)


def _raw_status(response: bytes) -> int:
    first_line = response.split(b"\r\n", 1)[0].decode("latin-1")
    parts = first_line.split()
    return int(parts[1]) if len(parts) > 1 else 0


def _raw_json_body(response: bytes) -> dict[str, Any]:
    _, _, body = response.partition(b"\r\n\r\n")
    return json.loads(body.decode("utf-8"))  # type: ignore[no-any-return]


def _write_users(path: Path, *, iterations: int = 1000) -> Path:
    auth.add_user(path, "yonetici", "admin-parola", "admin", iterations=iterations, now=1000.0)
    auth.add_user(
        path, "operator1", "operator-parola", "operator", iterations=iterations, now=1001.0
    )
    return path


@pytest.fixture()
def open_panel(tmp_path: Path) -> Iterator[dict[str, Any]]:
    app = AdminApp(tmp_path / "queue.sqlite3", runs_root=tmp_path / "runs")
    server, thread, base = _serve(app)
    try:
        yield {
            "base": base,
            "app": app,
            "port": server.server_address[1],
            "queue": tmp_path / "queue.sqlite3",
            "tmp": tmp_path,
        }
    finally:
        _stop(server, thread)


def _users_panel(
    tmp_path: Path, **kwargs: Any
) -> tuple[AdminApp, Any, threading.Thread, str, Path]:
    users_file = _write_users(tmp_path / "users.json")
    app = AdminApp(tmp_path / "queue.sqlite3", users_file=users_file, **kwargs)
    server, thread, base = _serve(app)
    return app, server, thread, base, users_file


# ------------------------------------------------------------------ H07: katı tamsayı


def test_coerce_int_strict_unit() -> None:
    """Regex/metin, sonlu tam float, 64 bit sınır; 1.9/1e3/inf/NaN/bool/aşırı → ApiError 400."""
    assert _coerce_int(None, "x", 5) == 5
    assert _coerce_int("", "x", 5) == 5
    assert _coerce_int("12", "x") == 12
    assert _coerce_int(" -7 ", "x") == -7
    assert _coerce_int("+4", "x") == 4
    assert _coerce_int("007", "x") == 7
    assert _coerce_int(3.0, "x") == 3
    assert _coerce_int(0, "x") == 0
    assert _coerce_int(INT64_MAX, "x") == INT64_MAX
    assert _coerce_int(INT64_MIN, "x") == INT64_MIN
    assert _coerce_int(str(INT64_MAX), "x") == INT64_MAX
    assert _coerce_int(str(INT64_MIN), "x") == INT64_MIN
    assert _coerce_int(5, "x", minimum=1, maximum=10) == 5
    assert _coerce_int(1, "x", minimum=1, maximum=10) == 1
    assert _coerce_int(10, "x", minimum=1, maximum=10) == 10

    bad_values: list[Any] = [
        "1.9", "1e3", "1E3", "inf", "-inf", "nan", "Infinity", "0.0", "12.0",
        "1_000", "0x10", "true", "abc", "  ", "9" * 5000, "9223372036854775808",
        str(10**30), float("inf"), float("-inf"), float("nan"), 1.9, 0.5,
        INT64_MAX + 1, INT64_MIN - 1, 2**63, True, False, {}, [], [1], (1,),
    ]
    for value in bad_values:
        with pytest.raises(ApiError) as excinfo:
            _coerce_int(value, "limit")
        assert excinfo.value.status == 400
        assert "limit" in excinfo.value.message
    with pytest.raises(ApiError, match="limit"):
        _coerce_int(0, "limit", minimum=1, maximum=10)
    with pytest.raises(ApiError, match="limit"):
        _coerce_int(11, "limit", minimum=1, maximum=10)
    with pytest.raises(ApiError, match="limit"):
        _coerce_int("11", "limit", minimum=1, maximum=10)


def test_http_numeric_edges_return_400_json(open_panel: dict[str, Any]) -> None:
    """limit=inf/1e400/1.9/1e3, offset=10^19, dev iş kimliği → 400 JSON (bağlantı kopmaz)."""
    base = open_panel["base"]
    bad_paths = (
        "/api/jobs?limit=inf",
        "/api/jobs?limit=1e400",
        "/api/jobs?limit=1.9",
        "/api/jobs?limit=1e3",
        "/api/jobs?limit=-1e5",
        "/api/jobs?offset=10000000000000000000",
        "/api/jobs?offset=9223372036854775808",
        "/api/audit?limit=inf",
        "/api/audit?limit=1.9",
        "/api/batches/x/jobs?limit=1e3",
        "/api/batches/x/jobs?offset=99999999999999999999999",
        "/api/batches/x/evaluation?rows_limit=1e3",
        "/api/batches/x/evaluation?rows_offset=100000000000000000000",
        "/api/jobs/99999999999999999999999999",
        "/api/jobs/99999999999999999999999999/telemetry",
        "/api/jobs/99999999999999999999999999/cancel",
    )
    for path in bad_paths:
        method = "POST" if path.endswith("/cancel") else "GET"
        status, data, _, _ = _req(base, method, path, {} if method == "POST" else None)
        assert status == 400, path
        assert isinstance(data, dict) and data.get("error"), path
    # Sunucu ayakta ve sonraki istekler normal.
    status, health, _, _ = _req(base, "GET", "/api/health")
    assert status == 200 and health["ok"] is True

    # JSON gövdedeki sayısal uçlar (1e400 → inf, 10^25 → int64 dışı, "inf" metni).
    axes = json.dumps(_TINY)
    raw_bodies = (
        f'{{"axes": {axes}, "seed": 1e400}}',
        f'{{"axes": {axes}, "seed": 10000000000000000000000000}}',
        f'{{"axes": {axes}, "seed": -5}}',
        f'{{"axes": {axes}, "priority": "inf"}}',
        f'{{"axes": {axes}, "priority": 100000000000000000000}}',
        f'{{"axes": {axes}, "max_attempts": 100000}}',
        f'{{"axes": {axes}, "max_attempts": 0}}',
        f'{{"axes": {axes}, "max_attempts": 10.5}}',
        f'{{"axes": {axes}, "mode": "weighted", "count": 1e400}}',
        f'{{"axes": {axes}, "seed": 1.5}}',
        f'{{"axes": {axes}, "seed": true}}',
    )
    for raw in raw_bodies:
        status, data, _, _ = _req(
            base, "POST", "/api/batches/generate", raw_body=raw.encode("utf-8")
        )
        assert status == 400, raw
        assert data and data.get("error"), raw
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert status == 200 and state["queue"]["counts"]["total"] == 0

    # Sınır değerler kabul edilir: seed 0, max_attempts 1000, priority int64.
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "sinir", "axes": _TINY, "seed": 0, "enqueue": False, "reuse": False,
         "priority": 5, "max_attempts": 1000},
    )
    assert status == 200 and created["count"] == 4 and created["canceled"] == 4


# ------------------------------------------------------------------ H11-part: JSON tipleri


def test_json_type_validation_generate_and_import(open_panel: dict[str, Any]) -> None:
    """bool alanlar gerçek bool; seed ≥ 0; max_attempts ≤ 1000; def + def_key → 400."""
    from scenarios.batch import generate_batch, rows_to_csv

    base = open_panel["base"]
    status, defaults, _, _ = _req(base, "GET", "/api/defaults")
    assert status == 200
    bundle = defaults["bundle"]

    bad_generate: list[tuple[dict[str, Any], str]] = [
        ({"axes": _TINY, "enqueue": "false"}, "enqueue"),
        ({"axes": _TINY, "enqueue": 0}, "enqueue"),
        ({"axes": _TINY, "enqueue": None, "reuse": "true"}, "reuse"),
        ({"axes": _TINY, "reuse": 1}, "reuse"),
        ({"axes": _TINY, "label": 123}, "label"),
        ({"axes": _TINY, "notes": ["x"]}, "notes"),
        ({"axes": _TINY, "def": bundle, "def_key": "__default__"}, "birlikte"),
        ({"axes": _TINY, "def": bundle, "def_key": "gen2_run"}, "birlikte"),
        ({"axes": _TINY, "seed": -1}, "seed"),
        ({"axes": _TINY, "max_attempts": 1001}, "max_attempts"),
        ({"axes": _TINY, "max_attempts": 1.5}, "max_attempts"),
    ]
    for payload, expected in bad_generate:
        status, err, _, _ = _req(base, "POST", "/api/batches/generate", payload)
        assert status == 400, payload
        assert expected in err["error"], (payload, err)

    csv_text = rows_to_csv(generate_batch(_TINY, seed=5))
    bad_import: list[tuple[dict[str, Any], str]] = [
        ({"csv": csv_text, "enqueue": "false"}, "enqueue"),
        ({"csv": csv_text, "reuse": 0}, "reuse"),
        ({"csv": csv_text, "seed": -3}, "seed"),
        ({"csv": csv_text, "max_attempts": 1001}, "max_attempts"),
        ({"csv": csv_text, "priority": 2**63}, "priority"),
        ({"csv": csv_text, "def": bundle, "def_key": "__default__"}, "birlikte"),
        ({"csv": csv_text, "label": []}, "label"),
    ]
    for payload, expected in bad_import:
        status, err, _, _ = _req(base, "POST", "/api/batches/import", payload)
        assert status == 400, expected
        assert expected in err["error"], (expected, err)

    status, state, _, _ = _req(base, "GET", "/api/state")
    assert state["queue"]["counts"]["total"] == 0 and state["batches"] == []

    # Geçerli değerler çalışır.
    status, res, _, _ = _req(
        base, "POST", "/api/batches/import",
        {"csv": csv_text, "seed": 0, "enqueue": False, "reuse": False, "max_attempts": 1000,
         "priority": 3, "label": "csv-gecerli", "notes": "not"},
    )
    assert status == 200 and res["count"] == 4 and res["canceled"] == 4 and res["pending"] == 0


# ------------------------------------------------------------------ H07/H41: 500 JSON + log


def test_handle_general_exception_keyerror_and_sqlite_500_json(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Beklenmeyen Exception/KeyError/sqlite3.Error → Türkçe 500 JSON + log; ValueError 400."""
    app = AdminApp(tmp_path / "q.sqlite3")

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("beklenmedik arıza")

    original_store = app.store
    app.store = boom  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR, logger="evo.admin.server"):
        status, raw, ctype, _ = app.handle("GET", "/api/state")
    assert status == 500 and "application/json" in ctype
    payload = json.loads(raw.decode("utf-8"))
    assert "sunucu iç hatası" in payload["error"] and "RuntimeError" in payload["error"]
    assert "beklenmedik arıza" in payload["error"]
    assert any("beklenmeyen sunucu hatası" in record.message for record in caplog.records)

    def key_boom(*_args: Any, **_kwargs: Any) -> Any:
        raise KeyError("scenario_id")

    app.store = key_boom  # type: ignore[method-assign]
    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="evo.admin.server"):
        status, raw, _, _ = app.handle("GET", "/api/batches")
    assert status == 500  # H41: KeyError artık 404 değil, genel 500 JSON
    payload = json.loads(raw.decode("utf-8"))
    assert "sunucu iç hatası" in payload["error"] and "KeyError" in payload["error"]
    assert caplog.records

    def sqlite_boom(*_args: Any, **_kwargs: Any) -> Any:
        raise sqlite3.OperationalError("disk I/O error")

    app.store = sqlite_boom  # type: ignore[method-assign]
    status, raw, _, _ = app.handle("GET", "/api/state")
    assert status == 500
    payload = json.loads(raw.decode("utf-8"))
    assert "kuyruk veritabanı hatası" in payload["error"]
    assert "disk I/O error" in payload["error"]

    def value_boom(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("kötü değer")

    app.store = value_boom  # type: ignore[method-assign]
    status, raw, _, _ = app.handle("GET", "/api/state")
    assert status == 400 and json.loads(raw.decode("utf-8"))["error"] == "kötü değer"

    def overflow_boom(*_args: Any, **_kwargs: Any) -> Any:
        raise OverflowError("taşma")

    app.store = overflow_boom  # type: ignore[method-assign]
    status, raw, _, _ = app.handle("GET", "/api/state")
    assert status == 400 and "taşma" in json.loads(raw.decode("utf-8"))["error"]

    app.store = original_store  # type: ignore[method-assign]
    status, raw, _, _ = app.handle("GET", "/api/health")
    assert status == 200
    # Bilinmeyen iş (KeyError değil) hâlâ 404.
    status, raw, _, _ = app.handle("GET", "/api/yok")
    assert status == 404
    status, _, _, _ = app.handle("GET", "/api/jobs/999")
    assert status == 404


# ------------------------------------------------------------------ H08: gövde başlıkları


def test_raw_content_length_and_transfer_encoding_rejected(open_panel: dict[str, Any]) -> None:
    """Negatif/çoklu/geçersiz Content-Length ve chunked → 400 JSON + Connection: close."""
    port = open_panel["port"]
    prefix = f"POST /api/batches/estimate HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
    body_headers = "Content-Type: application/json\r\n"
    cases: list[tuple[bytes, str]] = [
        (prefix + body_headers + "Content-Length: -5\r\n\r\n", "Content-Length"),
        (prefix + body_headers + "Content-Length: abc\r\n\r\n", "Content-Length"),
        (prefix + body_headers + "Content-Length: 12abc\r\n\r\n", "Content-Length"),
        (prefix + body_headers + "Content-Length: +5\r\n\r\n", "Content-Length"),
        (prefix + body_headers + "Content-Length: 1.5\r\n\r\n", "Content-Length"),
        (prefix + body_headers + "Content-Length:\r\n\r\n", "Content-Length"),
        (prefix + body_headers + "Content-Length: 5\r\nContent-Length: 5\r\n\r\n{}",
         "Content-Length"),
        (prefix + body_headers + "Content-Length: 2, 2\r\n\r\n{}", "Content-Length"),
        (
            prefix + body_headers + "Transfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n",
            "Transfer-Encoding",
        ),
        (prefix + body_headers + "Transfer-Encoding: identity\r\n\r\n", "Transfer-Encoding"),
    ]
    for raw, expected in cases:
        response = _raw_request(port, raw.encode("ascii"))
        assert _raw_status(response) == 400, raw
        header_part = response.split(b"\r\n\r\n", 1)[0].lower()
        assert b"application/json" in header_part
        assert b"connection: close" in header_part
        payload = _raw_json_body(response)
        assert expected in payload["error"], (raw, payload)
    # Sunucu etkilenmedi.
    status, _, _, _ = _req(open_panel["base"], "GET", "/api/health")
    assert status == 200


def test_raw_content_length_limits_and_partial_body(open_panel: dict[str, Any]) -> None:
    """JSON gövde sınırı 4 MB (import 32 MB) → 413; eksik gövde → 400."""
    port = open_panel["port"]
    host = f"Host: 127.0.0.1:{port}\r\n"
    raw = (
        f"POST /api/batches/estimate HTTP/1.1\r\n{host}Content-Type: application/json\r\n"
        f"Content-Length: {MAX_JSON_BODY_BYTES + 1}\r\n\r\n"
    ).encode("ascii")
    response = _raw_request(port, raw)
    assert _raw_status(response) == 413
    assert "sınırını aşıyor" in _raw_json_body(response)["error"]
    assert b"connection: close" in response.split(b"\r\n\r\n", 1)[0].lower()

    raw = (
        f"POST /api/batches/import HTTP/1.1\r\n{host}Content-Type: application/json\r\n"
        f"Content-Length: {MAX_BODY_BYTES + 1}\r\n\r\n"
    ).encode("ascii")
    response = _raw_request(port, raw)
    assert _raw_status(response) == 413 and "32 MB" in _raw_json_body(response)["error"]

    # Geçerli küçük gövde ham sokette çalışır (keep-alive yanıtı).
    raw = (
        f"POST /api/batches/estimate HTTP/1.1\r\n{host}Content-Type: application/json\r\n"
        "Content-Length: 2\r\nConnection: close\r\n\r\n{}"
    ).encode("ascii")
    response = _raw_request(port, raw)
    assert _raw_status(response) == 200
    assert _raw_json_body(response)["estimate"]["total"] == 1500

    # Content-Length 100 ama yalnız 2 bayt gönderilip yazma ucu kapatılırsa → 400 eksik.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.settimeout(5)
        sock.sendall(
            (
                f"POST /api/batches/estimate HTTP/1.1\r\n{host}"
                "Content-Type: application/json\r\nContent-Length: 100\r\n\r\n{}"
            ).encode("ascii")
        )
        sock.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    response = b"".join(chunks)
    assert _raw_status(response) == 400
    assert "eksik" in _raw_json_body(response)["error"]


def test_body_not_read_before_authentication(tmp_path: Path) -> None:
    """H08: users modunda yetkisiz POST'un devasa gövdesi okunmadan 401 döner (bloklamaz)."""
    _app, server, thread, base, _users = _users_panel(tmp_path)
    port = server.server_address[1]
    try:
        raw = (
            f"POST /api/batches/generate HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            "Content-Type: application/json\r\nContent-Length: 3500000\r\n\r\n"
        ).encode("ascii")
        started = time.monotonic()
        response = _raw_request(port, raw, timeout=5.0)
        elapsed = time.monotonic() - started
        # Gövde beklenmedi: yanıt hızlı döner. Eşik yüklü CI/CPU paylaşımında
        # flake olmayacak kadar geniş; gövdeyi okuyan sunucu 5 sn istemci
        # zaman aşımına takılıp boş yanıt (status 0) verir ve yine yakalanır.
        assert elapsed < 20.0
        assert _raw_status(response) == 401
        payload = _raw_json_body(response)
        assert payload == {"error": "yetkisiz: giriş gerekli", "auth_required": True}
        header_part = response.split(b"\r\n\r\n", 1)[0].lower()
        assert b"connection: close" in header_part
        # Geçersiz çerezle de gövde okunmadan 401.
        raw_bad_cookie = (
            f"POST /api/batches/generate HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            "Cookie: evo_admin_session=bozuk.cerez\r\n"
            "Content-Type: application/json\r\nContent-Length: 3500000\r\n\r\n"
        ).encode("ascii")
        started = time.monotonic()
        response = _raw_request(port, raw_bad_cookie, timeout=5.0)
        assert time.monotonic() - started < 20.0  # gövde beklenmedi (yüklü CI payı)
        assert _raw_status(response) == 401
        # Sunucu sağlıklı yanıt vermeye devam eder.
        status, health, _, _ = _req(base, "GET", "/api/health")
        assert status == 200 and health["ok"] is True
    finally:
        _stop(server, thread)


# ------------------------------------------------------------------ H25: Content-Type / Origin / boş gövde


def test_content_type_required_and_empty_body_rejected(open_panel: dict[str, Any]) -> None:
    """Gövde gönderen JSON uçları application/json ister (415); zorunlu gövdede boş → 400."""
    base = open_panel["base"]
    app: AdminApp = open_panel["app"]
    raw_json = json.dumps({"axes": _TINY}).encode("utf-8")
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
        status, err, _, _ = _req(
            base, "POST", "/api/batches/estimate", raw_body=raw_json, content_type=ctype
        )
        assert status == 415, ctype
        assert "Content-Type application/json olmalı" in err["error"] and ctype in err["error"]
    # Doğrudan handle: Content-Type hiç yoksa da 415 (eksik).
    status, raw, _, _ = app.handle("POST", "/api/batches/estimate", raw_json, {})
    assert status == 415 and "eksik" in json.loads(raw.decode("utf-8"))["error"]
    # application/json (+ charset, büyük harf) kabul edilir.
    for ctype in ("application/json", "application/json; charset=utf-8", "APPLICATION/JSON"):
        status, est, _, _ = _req(
            base, "POST", "/api/batches/estimate", raw_body=raw_json, content_type=ctype
        )
        assert status == 200 and est["estimate"]["total"] == 4, ctype
    # text/plain ile ağır generate reddedilir (1500'lik parti oluşmaz).
    status, err, _, _ = _req(
        base, "POST", "/api/batches/generate", raw_body=b"{}", content_type="text/plain"
    )
    assert status == 415
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert state["batches"] == []

    # Zorunlu gövde uçları: boş / yalnız boşluk gövde → 400 JSON "gövde gerekli".
    required = (
        ("POST", "/api/batches/generate"),
        ("POST", "/api/batches/import"),
        ("POST", "/api/batches/estimate"),
        ("POST", "/api/csv/export"),
        ("POST", "/api/telemetry/prune"),
        ("POST", "/api/batches/x/notes"),
    )
    for method, path in required:
        for raw_body in (b"", b"   ", b"\n"):
            status, err, _, _ = _req(
                base, method, path, raw_body=raw_body, content_type="application/json"
            )
            assert status == 400, (path, raw_body)
            assert "gövde gerekli" in err["error"], (path, raw_body)
    # Boş gövde + yanlış Content-Type yine 400 (gövde yokken 415 değil).
    status, err, _, _ = _req(
        base, "POST", "/api/batches/generate", raw_body=b"", content_type="text/plain"
    )
    assert status == 400 and "gövde gerekli" in err["error"]

    # Gövdesiz meşru POST'lar çalışmaya devam eder.
    status, out, _, _ = _req(base, "POST", "/api/logout")
    assert status == 200 and out == {"ok": True}
    status, out, _, _ = _req(base, "POST", "/api/queue/retry-failed")
    assert status == 200 and out == {"retried": 0}
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate", {"axes": _TINY, "seed": 3}
    )
    assert status == 200
    bid = created["batch_id"]
    status, out, _, _ = _req(base, "POST", f"/api/batches/{bid}/cancel")
    assert status == 200 and out["canceled"] == 4
    status, out, _, _ = _req(base, "POST", f"/api/batches/{bid}/retry-failed")
    assert status == 200 and out["retried"] == 4
    # Gövde opsiyonel retry-failed: geçersiz status 400, geçersiz JSON 400, yanlış CT 415.
    status, out, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", {"status": "both"}
    )
    assert status == 200 and out["retried"] == 0
    status, err, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", {"status": "hepsi"}
    )
    assert status == 400 and "status" in err["error"]
    status, err, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", raw_body=b"{bozuk"
    )
    assert status == 400 and "geçersiz JSON" in err["error"]
    status, err, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/retry-failed", raw_body=b'{"status": "both"}',
        content_type="text/plain",
    )
    assert status == 415
    status, out, _, _ = _req(base, "POST", f"/api/batches/{bid}/delete")
    assert status == 200 and out["deleted"] == 4


def test_origin_validation_blocks_cross_origin(open_panel: dict[str, Any]) -> None:
    """H25: farklı Origin → 403; aynı origin / localhost:<port> kabul; LAN aynı origin kabul."""
    app: AdminApp = open_panel["app"]
    base: str = open_panel["base"]
    port = open_panel["port"]

    def call(origin: str | None, host: str | None = None) -> int:
        headers: dict[str, str] = {}
        if origin is not None:
            headers["Origin"] = origin
        if host is not None:
            headers["Host"] = host
        status, _, _, _ = app.handle("GET", "/api/health", headers=headers)
        return int(status)

    host = f"127.0.0.1:{port}"
    assert call(None, host) == 200
    assert call(f"http://127.0.0.1:{port}", host) == 200
    assert call(f"https://127.0.0.1:{port}", host) == 200
    assert call(f"http://localhost:{port}", host) == 200
    assert call(f"http://[::1]:{port}", host) == 200
    assert call("http://192.168.1.5:8765", "192.168.1.5:8765") == 200
    assert call(f"http://127.0.0.1:{port}") == 200  # Host yok → loopback kabul
    assert call("http://localhost") == 200

    for bad_origin, bad_host in (
        ("http://evil.example", host),
        (f"http://evil.example:{port}", host),
        ("http://127.0.0.1:1", host),
        (f"http://localhost:{port + 1}", host),
        ("https://127.0.0.1:9999", host),
        ("null", host),
        ("file://", host),
        ("http://127.0.0.1", host),
        ("javascript:alert(1)", host),
        (f"http://127.0.0.1:{port}/yol", host),
        (f"http://kullanici@127.0.0.1:{port}", host),
        ("http://evil.example", None),
        ("http://127.0.0.2:8765", host),
    ):
        status = call(bad_origin, bad_host)
        assert status == 403, (bad_origin, bad_host)

    # HTTP uçtan uca: yabancı Origin ile ağır üretim 403, parti oluşmaz.
    status, err, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"axes": _TINY}, extra_headers={"Origin": "http://evil.example"},
    )
    assert status == 403 and "origin izin verilmiyor" in err["error"]
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"axes": _TINY, "seed": 1}, extra_headers={"Origin": f"http://127.0.0.1:{port}"},
    )
    assert status == 200 and created["count"] == 4
    status, state, _, _ = _req(base, "GET", "/api/state")
    assert len(state["batches"]) == 1


def test_origin_check_protects_public_login(tmp_path: Path) -> None:
    """Farklı origin'den /api/login → 403; audit'e giriş denemesi yazılmaz."""
    _app, server, thread, base, _users = _users_panel(tmp_path)
    try:
        status, err, _, _ = _req(
            base, "POST", "/api/login",
            {"username": "operator1", "password": "operator-parola"},
            extra_headers={"Origin": "http://evil.example"},
        )
        assert status == 403 and "origin" in err["error"]
        status, _audit, _, _ = _req(base, "GET", "/api/audit?action=auth.login_failed",
                                    extra_headers={"Origin": "http://evil.example"})
        assert status == 403
        # Doğru yerel origin ile giriş çalışır.
        port = server.server_address[1]
        status, login, _, headers = _req(
            base, "POST", "/api/login",
            {"username": "operator1", "password": "operator-parola"},
            extra_headers={"Origin": f"http://127.0.0.1:{port}"},
        )
        assert status == 200 and login["role"] == "operator" and "set-cookie" in headers
    finally:
        _stop(server, thread)


# ------------------------------------------------------------------ H22: RecursionError / MemoryError


def test_deep_json_body_returns_400_and_deep_autopilot_def_skipped(
    open_panel: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Derin iç içe JSON gövdesi → 400 JSON; derin autopilot_def.json keşfi çökertmez."""
    base = open_panel["base"]
    app: AdminApp = open_panel["app"]
    for raw_body in (b"[" * 3000, b'{"a":' * 3000):
        status, err, _, _ = _req(
            base, "POST", "/api/batches/estimate", raw_body=raw_body
        )
        assert status == 400, raw_body[:10]
        assert "geçersiz JSON" in err["error"]
    # 50 000 derinlikli geçerli JSON nesnesi: json.loads RecursionError → 400 (çökme yok).
    deep_valid = b'{"a":' * 50_000 + b"1" + b"}" * 50_000
    status, err, _, _ = _req(base, "POST", "/api/batches/estimate", raw_body=deep_valid)
    assert status == 400
    assert "geçersiz JSON" in err["error"] and "derin" in err["error"]
    status, _, _, _ = _req(base, "GET", "/api/health")
    assert status == 200

    # Doğrudan handle: derin gövde yine 400 (bağlantı kopmaz).
    status, raw, _, _ = app.handle(
        "POST", "/api/batches/estimate", b"[" * 5000, {"Content-Type": "application/json"}
    )
    assert status == 400 and "geçersiz JSON" in json.loads(raw.decode("utf-8"))["error"]

    def memory_boom(*_args: Any, **_kwargs: Any) -> Any:
        raise MemoryError("bellek yok")

    monkeypatch.setattr(server_module.json, "loads", memory_boom)
    with pytest.raises(ApiError) as excinfo:
        AdminApp._json_body(b"{}")
    assert excinfo.value.status == 400 and "belleğe sığmıyor" in excinfo.value.message
    monkeypatch.undo()

    # Derin autopilot_def.json: keşif sırasında RecursionError yutulur, sunucu 200 döner.
    deep_dir = tmp_path / "defs" / "deep_run"
    deep_dir.mkdir(parents=True)
    deep_text = '{"a":' * 4000 + "1" + "}" * 4000
    (deep_dir / "autopilot_def.json").write_text(deep_text, encoding="utf-8")
    deep_app = AdminApp(tmp_path / "deep.sqlite3", defs_root=tmp_path / "defs")
    status, raw, _, _ = deep_app.handle("GET", "/api/defaults")
    assert status == 200
    presets = json.loads(raw.decode("utf-8"))["def_presets"]
    assert [preset["def_key"] for preset in presets] == ["__default__"]
    # _read_json_object tek başına da None döner (taşma/derinlik).
    assert server_module._read_json_object(deep_dir / "autopilot_def.json") is None
    assert server_module._read_json_object(deep_dir) is None  # dizin → OSError


# ------------------------------------------------------------------ H38: token


def test_token_escape_in_html_and_compare_digest(tmp_path: Path) -> None:
    """HTML'e gömülen token güvenli kaçışla yazılır; </script> ham HTML'de oluşmaz."""
    tricky = "</script><script>alert(\"x\")</script>&'\\tok"
    app = AdminApp(tmp_path / "q.sqlite3", token=tricky)
    server, thread, base = _serve(app)
    try:
        quoted = urllib.parse.quote(tricky, safe="")
        status, _, raw, headers = _req(base, "GET", f"/?token={quoted}")
        assert status == 200 and "text/html" in headers["content-type"]
        html = raw.decode("utf-8")
        assert "</script><script>alert(" not in html
        assert tricky not in html
        marker = 'var TOKEN = "'
        start = html.index(marker) + len(marker)
        end = html.index('";', start)
        embedded = html[start:end]
        assert "<" not in embedded and ">" not in embedded and "&" not in embedded
        assert json.loads('"' + embedded + '"') == tricky
        # ?token= ve X-Admin-Token hâlâ çalışır; yanlış token 401.
        status, me, _, _ = _req(base, "GET", "/api/me", token=tricky)
        assert status == 200 and me["username"] == "admin"
        status, _, _, _ = _req(base, "GET", "/api/me", token=tricky + "x")
        assert status == 401
        status, _, _, _ = _req(base, "GET", "/api/me?token=" + quoted)
        assert status == 200
        # Basit token biçimi korunur (mevcut testlerin beklediği).
        assert app._token_equals(tricky) is True
        assert app._token_equals(tricky + "x") is False
        assert app._token_equals(None) is False
        assert app._token_equals(123) is False
    finally:
        _stop(server, thread)
    simple = AdminApp(tmp_path / "q2.sqlite3", token="tok-w7")
    status, raw, _, _ = simple.handle("GET", "/?token=tok-w7")
    assert status == 200 and 'var TOKEN = "tok-w7";' in raw.decode("utf-8")


def test_verbose_log_masks_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """H38: verbose günlük satırında ?token=… maskelenir; ham sır log'a düşmez."""
    secret = "cok-gizli-token-123"
    app = AdminApp(tmp_path / "q.sqlite3", token=secret)
    server = create_server(app, "127.0.0.1", 0, verbose=True)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    buffer = io.StringIO()
    monkeypatch.setattr(sys, "stderr", buffer)
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        status, _, _, _ = _req(base, "GET", f"/?token={secret}")
        assert status == 200
        status, _, _, _ = _req(base, "GET", f"/api/health?token={secret}&x=1")
        assert status == 200
        status, _, _, _ = _req(base, "GET", f"/api/state?token={secret}")
        assert status == 200
    finally:
        _stop(server, thread)
    logged = buffer.getvalue()
    assert "token=***" in logged
    assert secret not in logged
    # Header ile token log'a hiç yazılmaz (URL'de yok).
    buffer.truncate(0)
    buffer.seek(0)
    server = create_server(app, "127.0.0.1", 0, verbose=True)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        status, _, _, _ = _req(base, "GET", "/api/me", token=secret)
        assert status == 200
    finally:
        _stop(server, thread)
    assert secret not in buffer.getvalue()

    assert _mask_token_in_text("GET /?token=abc&x=1 HTTP/1.1") == (
        "GET /?token=***&x=1 HTTP/1.1"
    )
    assert _mask_token_in_text("a?TOKEN=xyz") == "a?TOKEN=***"
    assert _mask_token_in_text("token=a&token=b") == "token=***&token=***"
    assert _mask_token_in_text("token yok") == "token yok"


# ------------------------------------------------------------------ H09: giriş hız sınırı


def test_login_rate_limit_user_scope_429_retry_after_and_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """3 hatalı giriş → 4. deneme (doğru parola bile) 429 + Retry-After; audit login_failed."""
    clock = {"now": 1_000_000.0}
    monkeypatch.setattr(server_module.time, "time", lambda: clock["now"])
    _app, server, thread, base, _users = _users_panel(
        tmp_path, login_max_failures=3, login_ip_max_failures=10, login_window_s=60.0
    )
    try:
        for attempt in range(3):
            status, data, headers = _login(base, "operator1", "yanlis-parola")
            assert status == 401, attempt
            assert data == {"error": "kullanıcı adı veya parola hatalı"}
            assert "set-cookie" not in headers
        status, data, headers = _login(base, "operator1", "operator-parola")
        assert status == 429
        assert "çok fazla başarısız giriş" in data["error"]
        retry_after = int(headers["retry-after"])
        assert 1 <= retry_after <= 60
        assert data["retry_after"] == retry_after
        assert "set-cookie" not in headers
        # Başka kullanıcı aynı IP'den giriş yapabilir (kullanıcı adı başına sayaç).
        status, login, headers = _login(base, "yonetici", "admin-parola")
        assert status == 200 and login["role"] == "admin" and "set-cookie" in headers
        admin_cookie = headers["set-cookie"].split(";", 1)[0].strip()
        # Eşikteki 3 hatalı deneme audit'e yazıldı; 429 reddi ek kayıt yazmaz.
        status, audit, _, _ = _req(
            base, "GET", "/api/audit?action=auth.login_failed", cookie=admin_cookie
        )
        assert status == 200 and len(audit["entries"]) == 3
        assert all(
            e["actor"] == "operator1" and e["action"] == "auth.login_failed"
            and e["target"] == "-" for e in audit["entries"]
        )

        # Pencere dolunca (61 sn) tekrar denenebilir.
        clock["now"] += 61.0
        status, login, headers = _login(base, "operator1", "operator-parola")
        assert status == 200 and login["role"] == "operator"
        assert "set-cookie" in headers
    finally:
        _stop(server, thread)


def test_login_rate_limit_ip_scope_and_window_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """IP başına eşik: farklı kullanıcı adları aynı IP'den eşiği doldurunca 429; pencere sonu açılır."""
    clock = {"now": 2_000_000.0}
    monkeypatch.setattr(server_module.time, "time", lambda: clock["now"])
    app, server, thread, base, _users = _users_panel(
        tmp_path, login_max_failures=5, login_ip_max_failures=2, login_window_s=30.0
    )
    try:
        status, _, _ = _login(base, "operator1", "yanlis-1")
        assert status == 401
        status, _, _ = _login(base, "operator1", "yanlis-2")
        assert status == 401
        # IP eşiği (2) doldu: doğru bilgilerle başka kullanıcı bile 429.
        status, data, headers = _login(base, "yonetici", "admin-parola")
        assert status == 429 and int(headers["retry-after"]) >= 1
        assert data["retry_after"] == int(headers["retry-after"])
        # Aynı kullanıcı farklı IP'den (doğrudan handle) engellenmez.
        status, _, _, _ = app.handle(
            "POST", "/api/login",
            json.dumps({"username": "yonetici", "password": "admin-parola"}).encode("utf-8"),
            {"Content-Type": "application/json"}, client_ip="10.0.0.9",
        )
        assert status == 200
        # Pencere bitince aynı IP'den tekrar giriş.
        clock["now"] += 31.0
        status, login, _ = _login(base, "yonetici", "admin-parola")
        assert status == 200 and login["role"] == "admin"
    finally:
        _stop(server, thread)


def test_login_rate_limit_per_username_across_ips_and_bad_payloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kullanıcı adı sayacı IP'den bağımsız; eksik/tipli alanlar da 401 + login_failed."""
    clock = {"now": 3_000_000.0}
    monkeypatch.setattr(server_module.time, "time", lambda: clock["now"])
    app = AdminApp(
        tmp_path / "q.sqlite3",
        users_file=_write_users(tmp_path / "users.json"),
        token="tok-hiz",
        login_max_failures=2,
        login_ip_max_failures=50,
        login_window_s=120.0,
    )

    def attempt(payload: dict[str, Any], ip: str) -> tuple[int, dict[str, Any], dict[str, str]]:
        status, raw, _, headers = app.handle(
            "POST", "/api/login",
            json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"},
            client_ip=ip,
        )
        return status, json.loads(raw.decode("utf-8")), headers

    status, data, _ = attempt({"username": "operator1", "password": "yanlis-1"}, "10.0.0.1")
    assert status == 401
    status, data, _ = attempt({"username": "operator1"}, "10.0.0.2")  # parola yok
    assert status == 401
    # Aynı kullanıcı adı için 3. deneme, farklı IP'den bile 429.
    status, data, headers = attempt(
        {"username": "operator1", "password": "operator-parola"}, "10.0.0.3"
    )
    assert status == 429 and data["retry_after"] >= 1
    assert int(headers["Retry-After"]) == data["retry_after"]
    # Olmayan kullanıcı denemeleri de audit'e yazılır (actor = denenen ad).
    status, data, _ = attempt({"username": "hayalet", "password": "x"}, "10.0.0.4")
    assert status == 401
    status, data, _ = attempt({"username": 123, "password": "x"}, "10.0.0.5")
    assert status == 401  # tip hatası → 401 + audit (actor "-")
    status, raw, _, _ = app.handle(
        "GET", "/api/audit?action=auth.login_failed", headers={"X-Admin-Token": "tok-hiz"}
    )
    assert status == 200
    assert status == 200
    entries = json.loads(raw.decode("utf-8"))["entries"]
    actors = [entry["actor"] for entry in entries]
    assert actors.count("operator1") == 2
    assert "hayalet" in actors and "-" in actors
    assert all(entry["target"] == "-" for entry in entries)

    # Başarılı giriş kullanıcı sayacını sıfırlar: 2 hata + başarı + 1 hata → engellenmez.
    status, data, _ = attempt(
        {"username": "yonetici", "password": "yanlis-1"}, "10.0.0.6"
    )
    assert status == 401
    status, data, _ = attempt(
        {"username": "yonetici", "password": "yanlis-2"}, "10.0.0.7"
    )
    assert status == 401
    clock["now"] += 121.0  # pencereyi kaydır (IP sayacı da temizlenir)
    status, data, _ = attempt(
        {"username": "yonetici", "password": "admin-parola"}, "10.0.0.6"
    )
    assert status == 200
    status, data, _ = attempt(
        {"username": "yonetici", "password": "yanlis-3"}, "10.0.0.6"
    )
    assert status == 401
    status, data, _ = attempt(
        {"username": "yonetici", "password": "admin-parola"}, "10.0.0.6"
    )
    assert status == 200  # önceki hata temizlendi, eşik (2) dolmadı


def test_login_requires_json_content_type_and_body(tmp_path: Path) -> None:
    """/api/login: boş gövde 400, text/plain 415, geçersiz JSON 400."""
    _app, server, thread, base, _users = _users_panel(tmp_path)
    try:
        status, err, _, _ = _req(base, "POST", "/api/login", raw_body=b"")
        assert status == 400 and "gövde gerekli" in err["error"]
        status, err, _, _ = _req(
            base, "POST", "/api/login",
            raw_body=json.dumps({"username": "operator1", "password": "operator-parola"}).encode(),
            content_type="text/plain",
        )
        assert status == 415
        status, err, _, _ = _req(base, "POST", "/api/login", raw_body=b"{bozuk")
        assert status == 400 and "geçersiz JSON" in err["error"]
    finally:
        _stop(server, thread)


# ------------------------------------------------------------------ H41: HEAD/OPTIONS/PATCH


def test_head_options_patch_return_json_with_allow(open_panel: dict[str, Any]) -> None:
    """HEAD → 405 JSON (gövdesiz) + Allow; OPTIONS → 200 JSON + Allow; PATCH → 404 JSON."""
    port = open_panel["port"]
    expected_allow = "GET, POST, PUT, DELETE, OPTIONS"

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("HEAD", "/api/health")
        resp = conn.getresponse()
        body = resp.read()
        assert resp.status == 405
        assert resp.getheader("Allow") == expected_allow
        assert "application/json" in (resp.getheader("Content-Type") or "")
        assert body == b""
        assert int(resp.getheader("Content-Length") or "0") > 0
    finally:
        conn.close()

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("OPTIONS", "/api/state")
        resp = conn.getresponse()
        raw = resp.read()
        assert resp.status == 200
        assert resp.getheader("Allow") == expected_allow
        assert "application/json" in (resp.getheader("Content-Type") or "")
        payload = json.loads(raw.decode("utf-8"))
        assert payload == {"ok": True, "allow": ["GET", "POST", "PUT", "DELETE", "OPTIONS"]}
    finally:
        conn.close()

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(
            "PATCH", "/api/state", body=b"{}",
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        raw = resp.read()
        assert resp.status == 404
        assert "application/json" in (resp.getheader("Content-Type") or "")
        assert "uç bulunamadı: PATCH /api/state" in json.loads(raw.decode("utf-8"))["error"]
    finally:
        conn.close()


# ------------------------------------------------------------------ H42 / G10 / G07 / G12 / G16: CLI


def test_server_cli_version_session_hours_and_sqlite_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--version; session_hours üst sınırı; sqlite3.Error → 'Hata:' rc 2; geçersiz port rc 2."""
    with pytest.raises(SystemExit) as excinfo:
        server_main(["--version"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert out.strip().startswith("python -m admin.server ") and "." in out

    q = tmp_path / "q.sqlite3"
    with pytest.raises(ValueError, match="session_hours"):
        AdminApp(q, session_hours=24.0 * 30.0 + 1.0)
    assert AdminApp(q, session_hours=24.0 * 30.0).session_hours == 720.0
    rc = server_main(["--queue", str(q), "--session-hours", "999", "--port", "0"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "session_hours" in err

    # Kuyruk yolu dizin → sqlite3.OperationalError → traceback yok, 'Hata:' + rc 2.
    rc = server_main(["--queue", str(tmp_path), "--port", "0"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "Traceback" not in err

    # Geçersiz port (0..65535 dışı) → 'Hata:' + rc 2.
    rc = server_main(["--queue", str(tmp_path / "p.sqlite3"), "--port", "70000"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "port" in err.lower()


def test_server_cli_friendly_bind_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """G10: EADDRINUSE/WinError 10048/10013 → dostu 127.0.0.1:<port> iletisi + rc 2."""
    for exc in (
        OSError(errno.EADDRINUSE, "Address already in use"),
        PermissionError(errno.EACCES, "Permission denied"),
    ):
        msg = server_module._startup_error_message(exc, "127.0.0.1", 8765)
        assert msg.startswith("Hata: 127.0.0.1:8765 kullanılamıyor")
        assert "--port ile başka bir port deneyin" in msg
        assert msg.startswith("Hata:")

    win_exc = OSError(10048, "WinError 10048: adres kullanımda")
    assert server_module._is_bind_error(win_exc) is True
    assert server_module._is_bind_error(OSError(errno.ENOENT, "yok")) is False
    assert "kullanılamıyor" in server_module._startup_error_message(
        win_exc, "127.0.0.1", 9000
    )
    assert server_module._startup_error_message(
        ValueError("TLS için --ssl-cert ve --ssl-key birlikte verilmeli"), "127.0.0.1", 9000
    ) == "Hata: TLS için --ssl-cert ve --ssl-key birlikte verilmeli"
    win_error_attr = OSError("bağlanamadı")
    win_error_attr.winerror = 10013  # type: ignore[attr-defined]
    assert server_module._is_bind_error(win_error_attr) is True

    def fake_create_server(app: AdminApp, host: str, port: int, **kwargs: Any) -> Any:
        raise OSError(errno.EADDRINUSE, "Address already in use")

    monkeypatch.setattr(server_module, "create_server", fake_create_server)
    rc = server_main(
        ["--queue", str(tmp_path / "fb.sqlite3"), "--host", "127.0.0.1", "--port", "8765",
         "--token", "t"]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata: 127.0.0.1:8765 kullanılamıyor" in err
    assert "--port ile başka bir port deneyin" in err


def test_server_cli_env_defaults_and_tls_expiry_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """G12: EVO_USERS_FILE/EVO_QUEUE/EVO_RUNS_DIR varsayılanları; G16: bitiş uyarısı satırı."""
    users_file = _write_users(tmp_path / "env-users.json")
    env_queue = tmp_path / "env-queue.sqlite3"
    env_runs = tmp_path / "env-runs"
    monkeypatch.setenv("EVO_USERS_FILE", str(users_file))
    monkeypatch.setenv("EVO_QUEUE", str(env_queue))
    monkeypatch.setenv("EVO_RUNS_DIR", str(env_runs))

    seen: dict[str, Any] = {}

    class DummyServer:
        server_address = ("127.0.0.1", 9123)

        def serve_forever(self, poll_interval: float = 0.25) -> None:
            return None

        def server_close(self) -> None:
            return None

    def fake_create_server(app: AdminApp, host: str, port: int, **kwargs: Any) -> DummyServer:
        seen["app"] = app
        return DummyServer()

    monkeypatch.setattr(server_module, "create_server", fake_create_server)
    rc = server_main(["--port", "0"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "kullanıcı girişi (2 kullanıcı)" in out
    assert "http://127.0.0.1:9123/" in out
    app = seen["app"]
    assert app.users_file == users_file and app.auth_mode == "users"
    assert Path(app.queue_path) == env_queue
    assert app.runs_root == env_runs
    assert env_queue.is_file()
    assert "Koşum  :" in out or "Kosum" in out or str(env_runs) in out

    # G16: ssl-cert verilip expiry_warning uyarı döndürürse başlangıçta satır basılır.
    monkeypatch.setattr(
        server_module.admin_tls, "expiry_warning",
        lambda cert: "Uyarı: TLS sertifikası 5.0 gün içinde doluyor (test)",
    )
    rc = server_main(
        ["--queue", str(tmp_path / "q-tls.sqlite3"), "--ssl-cert", "s.pem",
         "--ssl-key", "k.pem", "--port", "0"]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "Uyarı: TLS sertifikası 5.0 gün içinde doluyor (test)" in out

    # Uyarı hesaplanırken hata olsa bile başlangıç engellenmez (best-effort).
    def warning_boom(_cert: str) -> str | None:
        raise RuntimeError("sertifika okunamadı")

    monkeypatch.setattr(server_module.admin_tls, "expiry_warning", warning_boom)
    rc = server_main(
        ["--queue", str(tmp_path / "q-tls2.sqlite3"), "--ssl-cert", "s.pem",
         "--ssl-key", "k.pem", "--port", "0"]
    )
    assert rc == 0
    capsys.readouterr()

    # --ssl-cert tek başına → rc 2 (create_server gerçek).
    monkeypatch.setattr(server_module, "create_server", create_server)
    rc = server_main(
        ["--queue", str(tmp_path / "q-tls3.sqlite3"), "--ssl-cert", "s.pem", "--port", "0"]
    )
    assert rc == 2
    assert "birlikte verilmeli" in capsys.readouterr().err
