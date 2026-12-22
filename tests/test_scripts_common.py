"""``scripts/_demo_common.py`` ve demo betikleri için ağsız birim testleri.

Kapsam (A5 — H54/G18):
* Saf yardımcılar: ``slugify``, ``unique_summary_path``, ``fmt_num``,
  ``fmt_rate``, ``worker_command``.
* ``http_json`` / ``PanelClient`` başarı + HTTP hata yolu (sahte ``urlopen`` /
  sahte opener; gerçek ağ yok).
* ``wait_settled`` / ``wait_all_running`` sahte istemci ve sahte süreçle.
* ``w63_demo.retention_age_days`` saf yaş hesabı (H54: eşik > 3 gün).
* Üç betiğin ``--help`` dumanı (``subprocess``, hızlı).
"""

from __future__ import annotations

import http.cookiejar
import io
import json
import os
import subprocess
import sys
import urllib.error
from datetime import datetime
from email.message import Message
from pathlib import Path
from typing import Any, Self

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import _demo_common
import w6_demo
import w7_batch
import w63_demo

# --------------------------------------------------------------- sahte HTTP nesneleri


class _FakeResponse:
    """``urllib`` yanıtı taklidi: ``status``, ``headers.items()``, ``read()``, bağlam yöneticisi."""

    def __init__(
        self,
        status: int = 200,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._body = body
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class _FakeOpener:
    """``PanelClient.opener`` taklidi: sıradaki yanıtı ya da istisnayı döndürür."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.requests: list[tuple[Any, float]] = []

    def open(self, request: Any, timeout: float = 0.0) -> Any:
        self.requests.append((request, timeout))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _FakeProc:
    """``subprocess.Popen`` yerine yalnız ``poll()`` taşıyan sahte süreç."""

    def __init__(self, code: int | None) -> None:
        self.code = code

    def poll(self) -> int | None:
        return self.code


def _http_error(
    code: int, body: bytes, content_type: str = "application/json"
) -> urllib.error.HTTPError:
    headers = Message()
    headers["Content-Type"] = content_type
    return urllib.error.HTTPError(
        "http://panel.test/api/x", code, "hata", headers, io.BytesIO(body)
    )


def _json_response(payload: Any, status: int = 200) -> _FakeResponse:
    body = json.dumps(payload).encode("utf-8")
    return _FakeResponse(status, body, {"Content-Type": "application/json"})


# --------------------------------------------------------------- http_json


def test_http_json_sends_json_body_and_parses_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[Any, float]] = []
    responses = [
        _FakeResponse(
            200, b'{"batch_id": "b1"}', {"Content-Type": "application/json; charset=utf-8"}
        )
    ]

    def fake_urlopen(request: Any, timeout: float = 0.0) -> Any:
        calls.append((request, timeout))
        item = responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(_demo_common.urllib.request, "urlopen", fake_urlopen)

    status, data = _demo_common.http_json(
        "http://panel.test", "POST", "/api/batches/generate", {"a": 1}, timeout=5.0
    )

    assert status == 200 and data == {"batch_id": "b1"}
    request, timeout = calls[0]
    assert timeout == 5.0
    assert request.full_url == "http://panel.test/api/batches/generate"
    assert request.method == "POST"
    assert request.data == b'{"a": 1}'
    assert request.get_header("Content-type") == "application/json"


def test_http_json_error_path_returns_status_and_json_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses: list[Any] = [
        _http_error(404, b'{"error": "parti yok"}'),
        _FakeResponse(200, b"duz metin", {"Content-Type": "text/plain"}),
    ]

    def fake_urlopen(request: Any, timeout: float = 0.0) -> Any:
        item = responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(_demo_common.urllib.request, "urlopen", fake_urlopen)

    status, data = _demo_common.http_json("http://panel.test", "GET", "/api/x")
    assert status == 404 and data == {"error": "parti yok"}

    status2, data2 = _demo_common.http_json("http://panel.test", "GET", "/api/y")
    assert status2 == 200 and data2 is None  # JSON olmayan gövde çözülmez


# --------------------------------------------------------------- PanelClient


def test_panel_client_sends_cookie_opener_and_handles_http_error() -> None:
    client = _demo_common.PanelClient("http://panel.test")
    assert client.base == "http://panel.test"
    assert isinstance(client.jar, http.cookiejar.CookieJar)

    opener = _FakeOpener(
        [
            _FakeResponse(
                200,
                b'{"role": "admin"}',
                {
                    "Content-Type": "application/json",
                    "Set-Cookie": "evo_session=abc; HttpOnly; SameSite=Strict",
                },
            ),
            _http_error(401, b'{"error": "giris gerekli"}'),
        ]
    )
    client.opener = opener

    status, data, headers = client.call(
        "POST", "/api/login", {"username": "u", "password": "p"}
    )
    assert status == 200 and data == {"role": "admin"}
    assert headers["set-cookie"].startswith("evo_session=")
    assert headers["content-type"] == "application/json"
    request = opener.requests[0][0]
    assert request.full_url == "http://panel.test/api/login"
    assert request.method == "POST"
    assert request.data == b'{"username": "u", "password": "p"}'

    status2, data2, headers2 = client.call("GET", "/api/me")
    assert status2 == 401 and data2 == {"error": "giris gerekli"}
    assert headers2["content-type"] == "application/json"


# --------------------------------------------------------------- bekleme döngüleri


def test_wait_settled_polls_until_no_pending_or_running() -> None:
    client = _demo_common.PanelClient("http://panel.test")
    client.opener = _FakeOpener(
        [
            _json_response({"counts": {"pending": 1, "running": 0}}),
            _json_response({"counts": {"pending": 0, "running": 0}, "evaluated": 4}),
        ]
    )

    ev = _demo_common.wait_settled(client, "b1", timeout_s=5.0, rows_limit=50, poll_s=0.001)

    assert ev["evaluated"] == 4
    paths = [request.full_url for request, _ in client.opener.requests]
    assert paths == ["http://panel.test/api/batches/b1/evaluation?rows_limit=50"] * 2


def test_wait_settled_timeout_returns_last_payload() -> None:
    client = _demo_common.PanelClient("http://panel.test")
    client.opener = _FakeOpener([_json_response({"counts": {"pending": 2}})])

    ev = _demo_common.wait_settled(client, "b1", timeout_s=0.0, poll_s=0.001)

    assert ev == {"counts": {"pending": 2}}
    assert len(client.opener.requests) == 1


def test_wait_settled_accepts_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    urls: list[str] = []

    def fake_urlopen(request: Any, timeout: float = 0.0) -> Any:
        urls.append(request.full_url)
        return _json_response({"counts": {"pending": 0, "running": 0}, "ok": True})

    monkeypatch.setattr(_demo_common.urllib.request, "urlopen", fake_urlopen)

    ev = _demo_common.wait_settled("http://panel.test", "b2", timeout_s=5.0, poll_s=0.001)

    assert ev == {"counts": {"pending": 0, "running": 0}, "ok": True}
    assert urls == ["http://panel.test/api/batches/b2/evaluation"]


def test_wait_all_running_true_and_false_paths() -> None:
    client = _demo_common.PanelClient("http://panel.test")
    running = {"jobs": [{"id": 1, "status": "running"}, {"id": 2, "status": "running"}]}
    client.opener = _FakeOpener([_json_response(running)])

    ok, jobs = _demo_common.wait_all_running(
        client, "b1", 2, _FakeProc(None), timeout_s=5.0, poll_s=0.001
    )
    assert ok is True and len(jobs) == 2

    pending = {"jobs": [{"id": 1, "status": "pending"}]}
    client.opener = _FakeOpener([_json_response(pending)])

    ok2, jobs2 = _demo_common.wait_all_running(
        client, "b1", 1, _FakeProc(0), timeout_s=5.0, poll_s=0.001
    )
    assert ok2 is False and jobs2 == pending["jobs"]


# --------------------------------------------------------------- saf yardımcılar


def test_slugify_matches_legacy_rule() -> None:
    assert _demo_common.slugify("W7 oncesi") == "W7_oncesi"
    assert _demo_common.slugify("W7 öncesi") == "W7_öncesi"  # isalnum unicode harfi korur
    assert _demo_common.slugify("  W7 / A-B  ") == "W7___A-B"
    assert _demo_common.slugify("!!!") == "kosu"
    assert _demo_common.slugify("", fallback="x") == "x"


def test_unique_summary_path_adds_timestamp_on_collision(tmp_path: Path) -> None:
    stem = "w7_W7"
    first = _demo_common.unique_summary_path(tmp_path, stem)
    assert first == tmp_path / "w7_W7.json"
    first.write_text("{}", encoding="utf-8")

    now = datetime(2026, 12, 22, 14, 5, 9)
    second = _demo_common.unique_summary_path(tmp_path, stem, now=now)
    assert second == tmp_path / "w7_W7_20261222-140509.json"
    second.write_text("{}", encoding="utf-8")

    third = _demo_common.unique_summary_path(tmp_path, stem, now=now)
    assert third == tmp_path / "w7_W7_20261222-140509-2.json"


def test_worker_command_contract_and_extra_args() -> None:
    cmd = _demo_common.worker_command(
        queue_path=Path("q.sqlite3"),
        runs_root=Path("runs"),
        chunk=10,
        worker_id="wid",
        workers=5,
        telemetry_mode="failed",
        pool_mode="persistent",
        extra_args=("--cancel-poll", "0.5"),
    )
    assert cmd[:3] == [sys.executable, "-m", "engine.worker"]
    assert cmd[cmd.index("--queue") + 1] == "q.sqlite3"
    assert cmd[cmd.index("--runs-dir") + 1] == "runs"
    assert cmd[cmd.index("--workers") + 1] == "5"
    assert cmd[cmd.index("--chunk") + 1] == "10"
    assert cmd[cmd.index("--poll") + 1] == "0.25"
    assert "--once" in cmd
    assert cmd[cmd.index("--telemetry-mode") + 1] == "failed"
    assert cmd[cmd.index("--pool-mode") + 1] == "persistent"
    assert cmd.index("--cancel-poll") > cmd.index("--pool-mode")
    assert cmd[-2:] == ["--worker-id", "wid"]

    no_once = _demo_common.worker_command(
        queue_path=Path("q"), runs_root=Path("r"), chunk=1, worker_id="w", once=False
    )
    assert "--once" not in no_once


def test_script_wrappers_preserve_command_contract() -> None:
    w6_cmd = w6_demo.engine_command(
        queue_path=Path("q"),
        runs_root=Path("r"),
        workers_per_engine=2,
        chunk=2,
        telemetry_mode="all",
        engine_index=0,
        pool_mode="persistent",
    )
    assert w6_cmd[w6_cmd.index("--workers") + 1] == "2"
    assert w6_cmd[w6_cmd.index("--pool-mode") + 1] == "persistent"
    assert w6_cmd[-2:] == ["--worker-id", "demo-1"]

    w63_cmd = w63_demo.worker_command(
        queue_path=Path("q"),
        runs_root=Path("r"),
        chunk=4,
        cancel_poll=0.5,
        retention_days=2.0,
        worker_id="w63-demo",
    )
    assert w63_cmd[w63_cmd.index("--workers") + 1] == "1"
    assert w63_cmd[w63_cmd.index("--cancel-poll") + 1] == "0.5"
    assert w63_cmd[w63_cmd.index("--telemetry-retention-days") + 1] == "2.0"
    assert w63_cmd[w63_cmd.index("--telemetry-retention-interval") + 1] == "3600"
    assert w63_cmd[-2:] == ["--worker-id", "w63-demo"]

    w7_cmd = w7_batch.worker_command(
        queue_path=Path("q"),
        runs_root=Path("r"),
        workers=3,
        chunk=10,
        telemetry_mode="failed",
        pool_mode="persistent",
        worker_id="w7-batch",
    )
    assert w7_cmd[w7_cmd.index("--workers") + 1] == "3"
    assert w7_cmd[w7_cmd.index("--telemetry-mode") + 1] == "failed"
    assert w7_cmd[-2:] == ["--worker-id", "w7-batch"]


def test_fmt_helpers() -> None:
    assert _demo_common.fmt_num(None) == "-"
    assert _demo_common.fmt_num(True) == "-"
    assert _demo_common.fmt_num(1.23456, 2) == "1.23"
    assert _demo_common.fmt_num(3) == "3.000"
    assert _demo_common.fmt_num("abc") == "abc"
    assert _demo_common.fmt_num("abc", text=False) == "-"
    assert w6_demo._fmt_num(2.5) == "2.500"
    assert w6_demo._fmt_rate(0.5) == "0.500"
    assert w63_demo._fmt_num("x") == "-"
    assert w7_batch._fmt(None) == "-"

    assert _demo_common.fmt_rate(0.5) == "0.500"
    assert _demo_common.fmt_rate(True) == "-"
    assert _demo_common.fmt_rate("0.5") == "-"
    assert _demo_common.fmt_rate(None) == "-"


# --------------------------------------------------------------- H54: w63 retention yaşı


@pytest.mark.parametrize(
    ("retention_days", "expected_age"),
    [(0.5, 3.0), (1.0, 3.0), (2.0, 3.0), (3.0, 4.0), (3.5, 4.5), (14.0, 15.0)],
)
def test_w63_retention_age_is_always_older_than_threshold(
    retention_days: float, expected_age: float
) -> None:
    age = w63_demo.retention_age_days(retention_days)
    assert age == expected_age
    assert age > retention_days


# --------------------------------------------------------------- G18: w7 hata yolu


def test_w7_batch_reports_admin_app_error_with_rc2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_admin_app(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("şema uyumsuz")

    monkeypatch.setattr(w7_batch, "AdminApp", fake_admin_app)

    rc = w7_batch.main(
        [
            "--queue", str(tmp_path / "queue.sqlite3"),
            "--runs-dir", str(tmp_path / "runs"),
        ]
    )

    out = capsys.readouterr().out
    assert rc == 2
    assert "Hata: panel açılamadı: RuntimeError: şema uyumsuz" in out


# --------------------------------------------------------------- --help dumanı


@pytest.mark.parametrize("script", ["w6_demo.py", "w63_demo.py", "w7_batch.py"])
def test_script_help_runs(script: str) -> None:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    completed = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script), "--help"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "usage:" in completed.stdout.lower()
