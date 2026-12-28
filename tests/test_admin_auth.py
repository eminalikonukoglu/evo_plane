"""W6.3 — Yönetim paneli kimlik doğrulama (``admin.auth`` + ``admin.server``) testleri.

Kapsam: kullanıcı dosyası (PBKDF2, atomik yazma, doğrulama), oturum çerezi
(imza/süre), roller, CLI, users/token/open modları, HTTP giriş/çıkış/me,
rol tabanlı 403'ler, denetim aktörü, ``Secure`` çerez bayrağı ve TLS doğrulaması.
"""

from __future__ import annotations

import base64
import copy
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import admin.server as server_module
from admin import auth
from admin.server import AdminApp, create_server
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


# ------------------------------------------------------------------ yardımcılar


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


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
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, Any, bytes, dict[str, str]]:
    headers: dict[str, str] = {}
    data: bytes | None = None
    if raw_body is not None:
        data = raw_body
        headers["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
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
            resp_headers = {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = int(exc.code)
        resp_headers = {k.lower(): v for k, v in exc.headers.items()}
    ctype = resp_headers.get("content-type", "")
    parsed = json.loads(raw.decode("utf-8")) if "application/json" in ctype else None
    return status, parsed, raw, resp_headers


def _login(
    base: str, username: str, password: str, *, extra_headers: dict[str, str] | None = None
) -> tuple[int, Any, dict[str, str]]:
    status, data, _, headers = _req(
        base,
        "POST",
        "/api/login",
        {"username": username, "password": password},
        extra_headers=extra_headers,
    )
    return status, data, headers


def _cookie_pair(set_cookie: str) -> str:
    return set_cookie.split(";", 1)[0].strip()


def _write_users(path: Path, *, iterations: int = 2000) -> Path:
    auth.add_user(path, "yonetici", "admin-parola", "admin", iterations=iterations, now=1000.0)
    auth.add_user(
        path, "operator1", "operator-parola", "operator", iterations=iterations, now=1001.0
    )
    auth.add_user(path, "izleyici", "viewer-parola", "viewer", iterations=iterations, now=1002.0)
    return path


@pytest.fixture()
def panel(tmp_path: Path) -> Iterator[dict[str, Any]]:
    users_file = _write_users(tmp_path / "users.json")
    queue_path = tmp_path / "queue.sqlite3"
    app = AdminApp(
        queue_path,
        runs_root=tmp_path / "runs",
        users_file=users_file,
        session_hours=2.0,
    )
    server, thread, base = _serve(app)
    try:
        yield {
            "base": base,
            "app": app,
            "queue": queue_path,
            "users_file": users_file,
        }
    finally:
        _stop(server, thread)


# ------------------------------------------------------------------ birim: kullanıcı dosyası


def test_add_user_verify_and_list_users(tmp_path: Path) -> None:
    """add_user dosyayı oluşturur; PBKDF2 doğrulaması, hash/salt gizliliği ve kalıcılık."""
    path = tmp_path / "alt" / "users.json"
    created = auth.add_user(
        path, "ayse", "gizli-parola", "admin", iterations=1234, now=1000.0
    )
    assert created == {
        "username": "ayse",
        "role": "admin",
        "iterations": 1234,
        "created_at": 1000.0,
    }
    data = auth.load_users_file(path)
    assert data["version"] == 1
    assert len(data["session_secret"]) == 64
    assert len(bytes.fromhex(data["session_secret"])) == 32
    assert len(data["users"]) == 1
    record = data["users"][0]
    assert set(record) == {
        "username", "role", "salt", "hash", "iterations", "created_at",
    }
    assert len(record["salt"]) == 32 and len(record["hash"]) == 64
    assert record["iterations"] == 1234 and record["created_at"] == 1000.0
    text = path.read_text(encoding="utf-8")
    assert "gizli-parola" not in text

    assert auth.verify_credentials(path, "ayse", "gizli-parola") == "admin"
    assert auth.verify_credentials(path, "ayse", "yanlis-parola") is None
    assert auth.verify_credentials(path, "olmayan", "gizli-parola") is None

    listed = auth.list_users(path)
    assert listed == [created]
    assert "salt" not in listed[0] and "hash" not in listed[0]

    # İkinci kullanıcı eklemek session_secret'ı değiştirmez; geçici dosya bırakılmaz.
    auth.add_user(path, "veli", "baska-parola", "viewer", iterations=1000, now=1001.0)
    again = auth.load_users_file(path)
    assert again["session_secret"] == data["session_secret"]
    assert [u["username"] for u in again["users"]] == ["ayse", "veli"]
    assert list(path.parent.glob("*.tmp")) == [] and list(path.parent.glob(".*.tmp")) == []


def test_add_user_validation_errors_and_duplicate(tmp_path: Path) -> None:
    """Kullanıcı adı/parola/rol/iterasyon/now doğrulamaları Türkçe ValueError; tekrar ekleme hata."""
    path = tmp_path / "users.json"
    for bad_username in ("", "a b", "a" * 41, "ayşe", "a/b", "a;b"):
        with pytest.raises(ValueError):
            auth.add_user(path, bad_username, "parola-1", "viewer")
    for bad_password in ("", "12345", "1234567"):
        with pytest.raises(ValueError, match="parola"):
            auth.add_user(path, "ayse", bad_password, "viewer")
    for bad_role in ("root", "", "ADMIN"):
        with pytest.raises(ValueError, match="rol"):
            auth.add_user(path, "ayse", "parola-1", bad_role)
    for bad_iterations in (0, -5, True, 1.5, auth.MAX_ITERATIONS + 1):
        with pytest.raises(ValueError):
            auth.add_user(path, "ayse", "parola-1", "viewer", iterations=bad_iterations)  # type: ignore[arg-type]
    for bad_now in (float("nan"), float("inf"), True, "dün"):
        with pytest.raises(ValueError):
            auth.add_user(path, "ayse", "parola-1", "viewer", now=bad_now)  # type: ignore[arg-type]
    assert not path.exists()

    auth.add_user(path, "ayse", "parola-1", "viewer")
    with pytest.raises(ValueError, match="zaten var"):
        auth.add_user(path, "ayse", "baska-parola", "admin")
    assert len(auth.load_users_file(path)["users"]) == 1


def test_remove_user_set_role_and_persistence(tmp_path: Path) -> None:
    """remove_user / set_user_role bulunamayan kayıtta False; değişiklikler diske yazılır."""
    path = _write_users(tmp_path / "users.json")
    secret = auth.load_users_file(path)["session_secret"]
    assert auth.remove_user(path, "olmayan") is False
    assert auth.set_user_role(path, "olmayan", "admin") is False
    with pytest.raises(ValueError, match="rol"):
        auth.set_user_role(path, "izleyici", "root")

    assert auth.set_user_role(path, "izleyici", "operator") is True
    assert auth.verify_credentials(path, "izleyici", "viewer-parola") == "operator"
    assert next(u for u in auth.list_users(path) if u["username"] == "izleyici")["role"] == (
        "operator"
    )
    assert auth.set_user_role(path, "izleyici", "operator") is True

    assert auth.remove_user(path, "operator1") is True
    assert auth.remove_user(path, "operator1") is False
    assert auth.verify_credentials(path, "operator1", "operator-parola") is None
    reloaded = auth.load_users_file(path)
    assert [u["username"] for u in reloaded["users"]] == ["yonetici", "izleyici"]
    assert reloaded["session_secret"] == secret


def test_load_missing_and_corrupt_users_files(tmp_path: Path) -> None:
    """Eksik dosya FileNotFoundError; bozuk JSON/şema açık Türkçe ValueError."""
    missing = tmp_path / "yok.json"
    for call in (
        lambda: auth.load_users_file(missing),
        lambda: auth.list_users(missing),
        lambda: auth.remove_user(missing, "ayse"),
        lambda: auth.set_user_role(missing, "ayse", "admin"),
    ):
        with pytest.raises(FileNotFoundError, match="kullanıcı dosyası bulunamadı"):
            call()

    path = tmp_path / "users.json"
    auth.add_user(path, "ayse", "parola-1", "admin", iterations=1000, now=1000.0)
    valid = auth.load_users_file(path)

    path.write_text("{bozuk json", encoding="utf-8")
    with pytest.raises(ValueError, match="bozuk"):
        auth.load_users_file(path)
    path.write_bytes(b"\xff\xfe\x00bozuk")
    with pytest.raises(ValueError, match="bozuk"):
        auth.load_users_file(path)

    def mutated(change: Any) -> Any:
        data = copy.deepcopy(valid)
        change(data)
        return data

    bad_payloads: list[Any] = [
        [1, 2, 3],
        mutated(lambda d: d.__setitem__("version", 2)),
        mutated(lambda d: d.__setitem__("version", 1.0)),
        mutated(lambda d: d.__setitem__("version", "1")),
        mutated(lambda d: d.__setitem__("version", "1.0")),
        mutated(lambda d: d.__setitem__("version", True)),
        mutated(lambda d: d["users"][0].__setitem__("iterations", auth.MAX_ITERATIONS + 1)),
        mutated(lambda d: d.__setitem__("session_secret", "aa" * 16)),
        mutated(lambda d: d.__setitem__("session_secret", "z" * 64)),
        mutated(lambda d: d.__setitem__("users", {})),
        mutated(lambda d: d.__setitem__("users", ["ayse"])),
        mutated(lambda d: d["users"][0].__setitem__("username", "a b")),
        mutated(lambda d: d["users"].append(copy.deepcopy(d["users"][0]))),
        mutated(lambda d: d["users"][0].__setitem__("role", "root")),
        mutated(lambda d: d["users"][0].__setitem__("salt", "00" * 8)),
        mutated(lambda d: d["users"][0].__setitem__("hash", "zz")),
        mutated(lambda d: d["users"][0].__setitem__("iterations", 0)),
        mutated(lambda d: d["users"][0].__setitem__("iterations", True)),
        mutated(lambda d: d["users"][0].__setitem__("created_at", "dün")),
    ]
    for payload in bad_payloads:
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError, match="bozuk"):
            auth.load_users_file(path)
        with pytest.raises(ValueError, match="bozuk"):
            auth.save_users_file(tmp_path / "yeni.json", payload)
    assert not (tmp_path / "yeni.json").exists()


# ------------------------------------------------------------------ birim: oturum çerezi + roller


def test_session_cookie_roundtrip_tamper_and_expiry() -> None:
    """Çerez payload'ı u/r/exp; yanlış secret, kurcalanmış imza/gövde ve süre → None."""
    secret = "ab" * 32
    cookie = auth.make_session_cookie(secret, "ayse", "operator", hours=2.0, now=1000.0)
    body, signature = cookie.split(".")
    payload = json.loads(_b64decode(body).decode("utf-8"))
    assert payload == {"u": "ayse", "r": "operator", "exp": 1000.0 + 7200.0}
    assert signature and "." not in signature
    assert auth.read_session_cookie(secret, cookie, now=1000.0) == {
        "username": "ayse", "role": "operator",
    }
    assert auth.read_session_cookie(secret, cookie, now=8199.0) == {
        "username": "ayse", "role": "operator",
    }
    assert auth.read_session_cookie(secret, cookie, now=8200.0) is None
    assert auth.read_session_cookie(secret, cookie, now=9999.0) is None
    assert auth.read_session_cookie("cd" * 32, cookie, now=1000.0) is None
    swapped_body = body[:-1] + ("A" if body[-1] != "A" else "B")
    assert auth.read_session_cookie(secret, swapped_body + "." + signature, now=1000.0) is None
    swapped_sig = signature[:-1] + ("A" if signature[-1] != "A" else "B")
    assert auth.read_session_cookie(secret, body + "." + swapped_sig, now=1000.0) is None
    for bad in ("", "abc", "a.b.c", ".", "a.", ".b", "!!!.???"):
        assert auth.read_session_cookie(secret, bad, now=1000.0) is None
    assert auth.read_session_cookie(secret, None, now=1000.0) is None  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        auth.make_session_cookie("kisa", "ayse", "admin")
    with pytest.raises(ValueError):
        auth.make_session_cookie(secret, "ay se", "admin")
    with pytest.raises(ValueError):
        auth.make_session_cookie(secret, "ayse", "root")
    with pytest.raises(ValueError):
        auth.make_session_cookie(secret, "ayse", "admin", hours=-1)


def test_roles_cookie_header_and_cookie_parser() -> None:
    """ROLES/ROLE_ORDER/role_allows; Set-Cookie bayrakları; Cookie başlığı ayrıştırma."""
    assert auth.ROLES == ("admin", "operator", "viewer")
    assert auth.ROLE_ORDER == {"viewer": 0, "operator": 1, "admin": 2}
    assert auth.SESSION_COOKIE == "evo_admin_session"
    assert auth.role_allows("admin", "admin") is True
    assert auth.role_allows("admin", "viewer") is True
    assert auth.role_allows("operator", "viewer") is True
    assert auth.role_allows("operator", "operator") is True
    assert auth.role_allows("operator", "admin") is False
    assert auth.role_allows("viewer", "viewer") is True
    assert auth.role_allows("viewer", "operator") is False
    assert auth.role_allows("root", "viewer") is False
    assert auth.role_allows("admin", "root") is False

    header = auth.cookie_header(auth.SESSION_COOKIE, "abc.def", max_age_s=43200)
    assert header == (
        "evo_admin_session=abc.def; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200"
    )
    cleared = auth.cookie_header(auth.SESSION_COOKIE, "", max_age_s=0, secure=True)
    assert cleared == (
        "evo_admin_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0; Secure"
    )
    with pytest.raises(ValueError):
        auth.cookie_header("a b", "x", max_age_s=1)
    with pytest.raises(ValueError):
        auth.cookie_header("a", "x;y", max_age_s=1)
    with pytest.raises(ValueError):
        auth.cookie_header("a", "x", max_age_s=-1)

    assert auth.get_cookie({"cookie": "a=1; evo_admin_session=xyz.123; b=2"}) == "xyz.123"
    assert auth.get_cookie({"Cookie": 'evo_admin_session="quoted.value"'}) == "quoted.value"
    assert auth.get_cookie({"X-Other": "evo_admin_session=xyz"}) is None
    assert auth.get_cookie({}) is None


def test_verify_credentials_uses_stored_iterations_and_dummy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Doğrulama kayıtlı iterasyonu kullanır; olmayan kullanıcıda sahte PBKDF2 çalışır."""
    path = tmp_path / "users.json"
    auth.add_user(path, "ayse", "parola-1", "operator", iterations=77, now=1.0)
    calls: list[tuple[int, int]] = []
    real = auth.hashlib.pbkdf2_hmac

    def fake(hash_name: str, password: bytes, salt: bytes, iterations: int, dklen: Any = None):
        calls.append((iterations, len(salt)))
        return real(hash_name, password, salt, iterations, dklen)

    monkeypatch.setattr(auth.hashlib, "pbkdf2_hmac", fake)
    assert auth.verify_credentials(path, "ayse", "parola-1") == "operator"
    assert calls == [(77, 16)]
    calls.clear()
    assert auth.verify_credentials(path, "yok", "parola-1") is None
    assert calls == [(auth.DEFAULT_ITERATIONS, 16)]
    calls.clear()
    assert auth.verify_credentials(path, "ayse", "yanlis") is None
    assert calls == [(77, 16)]


# ------------------------------------------------------------------ CLI


def test_auth_cli_add_list_set_role_remove(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI: add-user/list-users/set-role/remove-user çıkış kodları ve hash'siz çıktı."""
    path = tmp_path / "users.json"
    base_args = ["--file", str(path)]
    assert auth.main(
        ["add-user", *base_args, "--user", "ayse", "--role", "admin",
         "--password", "parola-1", "--iterations", "1000"]
    ) == 0
    out = capsys.readouterr().out
    assert "Kullanıcı eklendi: ayse" in out and "admin" in out and "parola-1" not in out
    assert auth.verify_credentials(path, "ayse", "parola-1") == "admin"
    assert auth.load_users_file(path)["users"][0]["iterations"] == 1000

    assert auth.main(
        ["add-user", *base_args, "--user", "veli", "--role", "viewer",
         "--password", "parola-2", "--iterations", "1000"]
    ) == 0
    capsys.readouterr()

    assert auth.main(["list-users", *base_args]) == 0
    out = capsys.readouterr().out
    data = auth.load_users_file(path)
    assert "KULLANICI" in out and "ayse" in out and "veli" in out and "viewer" in out
    for record in data["users"]:
        assert record["hash"] not in out and record["salt"] not in out
    assert "hash" not in out.lower() and "salt" not in out.lower()

    assert auth.main(["set-role", *base_args, "--user", "veli", "--role", "operator"]) == 0
    assert "Rol güncellendi: veli" in capsys.readouterr().out
    assert auth.verify_credentials(path, "veli", "parola-2") == "operator"

    assert auth.main(["remove-user", *base_args, "--user", "veli"]) == 0
    assert "Kullanıcı silindi: veli" in capsys.readouterr().out
    assert [u["username"] for u in auth.list_users(path)] == ["ayse"]

    # Hatalı işlemler: çıkış kodu 2 + stderr'de "Hata: ...".
    assert auth.main(["remove-user", *base_args, "--user", "veli"]) == 2
    assert "Hata:" in capsys.readouterr().err
    assert auth.main(["set-role", *base_args, "--user", "yok", "--role", "admin"]) == 2
    assert "Hata:" in capsys.readouterr().err
    assert auth.main(
        ["add-user", *base_args, "--user", "ayse", "--role", "viewer", "--password", "parola-3"]
    ) == 2
    assert "zaten var" in capsys.readouterr().err
    assert auth.main(
        ["add-user", *base_args, "--user", "can", "--role", "viewer", "--password", "kisa"]
    ) == 2
    assert "Hata:" in capsys.readouterr().err
    assert auth.main(["list-users", "--file", str(tmp_path / "yok.json")]) == 2
    assert "Hata:" in capsys.readouterr().err


def test_auth_cli_add_user_prompts_password_twice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--password`` yoksa getpass iki kez sorar; eşleşmezse eklemez ve 2 döner."""
    path = tmp_path / "users.json"
    answers = iter(["parola-1", "parola-1"])
    monkeypatch.setattr(auth.getpass, "getpass", lambda prompt="": next(answers))
    assert auth.main(
        ["add-user", "--file", str(path), "--user", "ayse", "--role", "admin",
         "--iterations", "1000"]
    ) == 0
    assert auth.verify_credentials(path, "ayse", "parola-1") == "admin"
    capsys.readouterr()

    answers = iter(["parola-2", "farkli-2"])
    assert auth.main(
        ["add-user", "--file", str(path), "--user", "veli", "--role", "viewer",
         "--iterations", "1000"]
    ) == 2
    captured = capsys.readouterr()
    assert "Hata:" in captured.err and "eşleşmiyor" in captured.err
    assert [u["username"] for u in auth.list_users(path)] == ["ayse"]


# ------------------------------------------------------------------ HTTP: users modu


def test_users_mode_public_routes_and_unauthenticated_401(panel: dict[str, Any]) -> None:
    """users modu: /, health, login, logout public; diğer uçlar 401 + auth_required."""
    base = panel["base"]
    status, _, raw, headers = _req(base, "GET", "/")
    assert status == 200 and "text/html" in headers["content-type"]
    html = raw.decode("utf-8")
    assert 'var TOKEN = "";' in html
    for marker in (
        'id="login-overlay"', 'id="login-user"', 'id="login-pass"', 'id="login-btn"',
        'id="login-err"', 'id="who"', 'id="btn-logout"', "Giriş yap", "salt-okunur rol",
    ):
        assert marker in html, marker
    status, health, _, _ = _req(base, "GET", "/api/health")
    assert status == 200 and health["ok"] is True
    status, logout, _, headers = _req(base, "POST", "/api/logout")
    assert status == 200 and logout == {"ok": True}
    assert "Max-Age=0" in headers["set-cookie"]
    assert "HttpOnly" in headers["set-cookie"] and "SameSite=Strict" in headers["set-cookie"]
    assert "Path=/" in headers["set-cookie"]

    for method, path, body in (
        ("GET", "/api/state", None),
        ("GET", "/api/me", None),
        ("GET", "/api/defaults", None),
        ("GET", "/api/batches", None),
        ("GET", "/api/yok", None),
        ("POST", "/api/batches/generate", {"axes": _TINY}),
        ("POST", "/api/batches/x/delete", {}),
        ("POST", "/", {}),
    ):
        status, data, _, _ = _req(base, method, path, body)
        assert status == 401, (method, path)
        assert data == {"error": "yetkisiz: giriş gerekli", "auth_required": True}


def test_login_logout_cookie_me_and_audit(panel: dict[str, Any]) -> None:
    """Yanlış parola 401; doğru giriş Set-Cookie + /api/me; logout Max-Age=0; audit kayıtları."""
    base = panel["base"]
    for username, password in (
        ("operator1", "yanlis-parola"),
        ("olmayan", "operator-parola"),
        ("operator1", ""),
    ):
        status, data, headers = _login(base, username, password)
        assert status == 401
        assert data == {"error": "kullanıcı adı veya parola hatalı"}
        assert "set-cookie" not in headers
    status, data, _, _ = _req(base, "POST", "/api/login", {"username": "operator1"})
    assert status == 401 and data["error"] == "kullanıcı adı veya parola hatalı"
    status, data, _, _ = _req(base, "POST", "/api/login", raw_body=b"{bozuk")
    assert status == 400 and "geçersiz JSON" in data["error"]

    login_started = time.time()
    status, login, headers = _login(base, "operator1", "operator-parola")
    assert status == 200 and login == {"ok": True, "username": "operator1", "role": "operator"}
    set_cookie = headers["set-cookie"]
    for part in ("evo_admin_session=", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=7200"):
        assert part in set_cookie, part
    assert "; Secure" not in set_cookie
    cookie = _cookie_pair(set_cookie)

    status, me, _, _ = _req(base, "GET", "/api/me", cookie=cookie)
    login_finished = time.time()
    assert status == 200
    expires_at = me.pop("expires_at")
    assert isinstance(expires_at, float)
    # exp = oturum imzalanma anı + 7200 sn; imzalama bu iki duvar saati arasında
    # olduğundan gerçek saate/sunucu gecikmesine bağlı ±120 sn toleransı yerine
    # dar ve deterministik aralık kullanılır (küçük saat oynamalarına 1 sn pay).
    assert login_started + 7200.0 - 1.0 <= expires_at <= login_finished + 7200.0 + 1.0
    assert me == {
        "auth_mode": "users",
        "username": "operator1",
        "role": "operator",
        "can_write": True,
        "can_delete": False,
        "can_admin": False,
    }
    status, state, _, _ = _req(base, "GET", "/api/state", cookie=cookie)
    assert status == 200 and state["server"]["auth_mode"] == "users"
    assert state["audit"][0]["action"] == "auth.login"
    assert state["audit"][0]["actor"] == "operator1"
    assert state["audit"][0]["target"] == "-" and state["audit"][0]["detail"] == "giriş"

    status, out, _, headers = _req(base, "POST", "/api/logout", {}, cookie=cookie)
    assert status == 200 and out == {"ok": True}
    cleared = headers["set-cookie"]
    assert cleared.startswith("evo_admin_session=;")
    for part in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=0"):
        assert part in cleared, part

    # Stateless imza: logout sunucuda oturum tutmaz, yalnız çerezi siler; eski çerez
    # elle gönderilirse süresi dolana dek çalışmaya devam eder (dokümante davranış).
    status, state_after, _, _ = _req(base, "GET", "/api/state", cookie=cookie)
    assert status == 200
    assert state_after["audit"][0]["action"] == "auth.logout"
    assert state_after["audit"][0]["actor"] == "operator1"
    assert state_after["audit"][0]["target"] == "-" and state_after["audit"][0]["detail"] == "çıkış"


def test_admin_me_and_secure_cookie_when_ssl_enabled(panel: dict[str, Any]) -> None:
    """admin /api/me tüm yetkiler; ssl_enabled iken giriş ve çıkış çerezleri ``Secure``."""
    panel["app"].ssl_enabled = True
    base = panel["base"]
    login_started = time.time()
    status, login, headers = _login(base, "yonetici", "admin-parola")
    assert status == 200 and login["role"] == "admin"
    set_cookie = headers["set-cookie"]
    assert "; Secure" in set_cookie and "Max-Age=7200" in set_cookie
    cookie = _cookie_pair(set_cookie)
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=cookie)
    login_finished = time.time()
    assert status == 200
    expires_at = me.pop("expires_at")
    assert isinstance(expires_at, float)
    # exp, login_started ile login_finished arasındaki imzalama anı + 7200 sn'dir.
    assert login_started + 7200.0 - 1.0 <= expires_at <= login_finished + 7200.0 + 1.0
    assert me == {
        "auth_mode": "users",
        "username": "yonetici",
        "role": "admin",
        "can_write": True,
        "can_delete": True,
        "can_admin": True,
    }
    status, _, _, headers = _req(base, "POST", "/api/logout", {}, cookie=cookie)
    assert status == 200 and headers["set-cookie"].endswith("; Max-Age=0; Secure")


def test_viewer_role_is_read_only_and_gets_403(panel: dict[str, Any]) -> None:
    """viewer: GET'ler 200; POST/PUT/DELETE 403 (rol: viewer); hiçbir şey oluşmaz."""
    base = panel["base"]
    status, login, headers = _login(base, "izleyici", "viewer-parola")
    assert status == 200 and login["role"] == "viewer"
    cookie = _cookie_pair(headers["set-cookie"])
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=cookie)
    assert status == 200
    assert me["can_write"] is False and me["can_delete"] is False and me["can_admin"] is False

    for path in (
        "/api/state", "/api/defaults", "/api/audit", "/api/batches", "/api/jobs",
        "/api/batches", "/api/compare?a=x&b=y",
    ):
        status, _, _, _ = _req(base, "GET", path, cookie=cookie)
        assert status in (200, 400, 404), path  # GET yetkisi var; yalnız iş kuralı hataları olur
        assert status != 401 and status != 403

    expected = {"error": "bu işlem için yetki yok (rol: viewer)"}
    calls = (
        ("POST", "/api/batches/generate", {"label": "v", "axes": _TINY}),
        ("POST", "/api/batches/import", {"csv": "x"}),
        ("POST", "/api/batches/estimate", {"axes": _TINY}),
        ("POST", "/api/csv/export", {"axes": _TINY}),
        ("POST", "/api/batches/x/retry-failed", {}),
        ("POST", "/api/batches/x/cancel", {}),
        ("POST", "/api/batches/x/delete", {}),
        ("POST", "/api/jobs/1/retry", {}),
        ("POST", "/api/jobs/1/cancel", {}),
        ("POST", "/api/queue/retry-failed", {}),
        ("POST", "/api/bilinen-bir-uc-degil", {}),
        ("PUT", "/api/state", {}),
        ("DELETE", "/api/batches/x/delete", None),
    )
    for method, path, body in calls:
        status, data, _, _ = _req(base, method, path, body, cookie=cookie)
        assert status == 403, (method, path)
        assert data == expected, (method, path)
    status, state, _, _ = _req(base, "GET", "/api/state", cookie=cookie)
    assert status == 200 and state["queue"]["counts"]["total"] == 0
    assert state["batches"] == []
    # Public uçlar viewer için de açık: logout çalışır.
    status, out, _, _ = _req(base, "POST", "/api/logout", {}, cookie=cookie)
    assert status == 200 and out == {"ok": True}


def test_operator_write_audit_actor_and_delete_forbidden(panel: dict[str, Any]) -> None:
    """operator yazabilir; X-Admin-Actor yok sayılır; delete 403 admin ister."""
    from scenarios.batch import generate_batch, rows_to_csv

    base = panel["base"]
    status, _, headers = _login(base, "operator1", "operator-parola")
    assert status == 200
    cookie = _cookie_pair(headers["set-cookie"])
    spoof = {"X-Admin-Actor": "sahte-aktor"}

    status, created, _, _ = _req(
        base,
        "POST",
        "/api/batches/generate",
        {"label": "op-parti", "axes": _TINY, "seed": 7},
        cookie=cookie,
        extra_headers=spoof,
    )
    assert status == 200 and created["count"] == 4
    bid = created["batch_id"]
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=10", cookie=cookie)
    assert status == 200
    assert audit["entries"][0]["action"] == "batch.generate"
    assert audit["entries"][0]["actor"] == "operator1"  # "sahte-aktor" değil!
    assert audit["entries"][0]["target"] == bid

    # operator'ın izinli diğer yazma uçları.
    csv_text = rows_to_csv(generate_batch(_TINY, seed=5))
    for path, body in (
        ("/api/batches/estimate", {"axes": _TINY}),
        ("/api/csv/export", {"axes": _TINY, "seed": 5}),
        ("/api/batches/import", {"label": "op-csv", "csv": csv_text, "seed": 5}),
    ):
        status, _, _, _ = _req(base, "POST", path, body, cookie=cookie, extra_headers=spoof)
        assert status == 200, path

    status, jr, _, _ = _req(base, "GET", f"/api/jobs?batch_id={bid}&status=pending", cookie=cookie)
    assert status == 200 and len(jr["jobs"]) == 4
    job_id = jr["jobs"][0]["id"]
    for path in (
        f"/api/jobs/{job_id}/cancel",
        f"/api/jobs/{job_id}/retry",
        f"/api/batches/{bid}/cancel",
        f"/api/batches/{bid}/retry-failed",
        "/api/queue/retry-failed",
    ):
        status, _, _, _ = _req(base, "POST", path, {}, cookie=cookie, extra_headers=spoof)
        assert status == 200, path

    status, denied, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/delete", {}, cookie=cookie, extra_headers=spoof
    )
    assert status == 403
    assert denied == {"error": "bu işlem için admin rolü gerekli"}
    status, _, _, _ = _req(base, "GET", f"/api/batches/{bid}/evaluation", cookie=cookie)
    assert status == 200  # parti silinmedi

    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=50", cookie=cookie)
    assert status == 200
    actors = {entry["actor"] for entry in audit["entries"]}
    assert actors == {"operator1"}


def test_admin_role_can_delete_and_actor_ignores_header(panel: dict[str, Any]) -> None:
    """admin: üret + sil 200; denetim aktörü daima oturum kullanıcısı."""
    base = panel["base"]
    status, login, headers = _login(base, "yonetici", "admin-parola")
    assert status == 200 and login["role"] == "admin"
    cookie = _cookie_pair(headers["set-cookie"])
    spoof = {"X-Admin-Actor": "baskasi"}
    status, created, _, _ = _req(
        base,
        "POST",
        "/api/batches/generate",
        {"label": "silinecek", "axes": _TINY, "seed": 9},
        cookie=cookie,
        extra_headers=spoof,
    )
    assert status == 200
    bid = created["batch_id"]
    status, deleted, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/delete", {}, cookie=cookie, extra_headers=spoof
    )
    assert status == 200 and deleted == {"deleted": 4, "batch_id": bid}
    status, audit, _, _ = _req(base, "GET", "/api/audit?limit=10", cookie=cookie)
    assert status == 200
    actions = [entry["action"] for entry in audit["entries"]]
    assert actions[:3] == ["batch.delete", "batch.generate", "auth.login"]
    assert all(entry["actor"] == "yonetici" for entry in audit["entries"])


def test_users_with_token_accepts_token_as_admin(tmp_path: Path) -> None:
    """users + --token: token admin sayılır (actor ``token``); HTML token'ı sızdırmaz."""
    users_file = _write_users(tmp_path / "users.json")
    app = AdminApp(tmp_path / "q.sqlite3", users_file=users_file, token="paylasim-sir")
    server, thread, base = _serve(app)
    try:
        status, _, raw, _ = _req(base, "GET", "/")
        assert status == 200
        html = raw.decode("utf-8")
        assert 'var TOKEN = "";' in html and "paylasim-sir" not in html
        status, health, _, _ = _req(base, "GET", "/api/health")
        assert status == 200 and health["ok"] is True

        status, data, _, _ = _req(base, "GET", "/api/state")
        assert status == 401 and data.get("auth_required") is True
        status, data, _, _ = _req(base, "GET", "/api/state", token="yanlis")
        assert status == 401 and data.get("auth_required") is True

        status, me, _, _ = _req(base, "GET", "/api/me", token="paylasim-sir")
        assert status == 200
        assert me == {
            "auth_mode": "users",
            "username": "token",
            "role": "admin",
            "can_write": True,
            "can_delete": True,
            "can_admin": True,
            "expires_at": None,
        }
        status, me_q, _, _ = _req(base, "GET", "/api/me?token=paylasim-sir")
        assert status == 200 and me_q["username"] == "token"
        # Token, çerezden önce gelir: viewer çerezi + token → token/admin.
        _, _, headers = _login(base, "izleyici", "viewer-parola")
        viewer_cookie = _cookie_pair(headers["set-cookie"])
        status, me_mix, _, _ = _req(
            base, "GET", "/api/me", token="paylasim-sir", cookie=viewer_cookie
        )
        assert status == 200 and me_mix["username"] == "token" and me_mix["role"] == "admin"

        status, _, _, _ = _req(base, "GET", "/api/state", token="paylasim-sir")
        assert status == 200
        status, created, _, _ = _req(
            base, "POST", "/api/batches/generate",
            {"label": "token-parti", "axes": _TINY, "seed": 3},
            token="paylasim-sir", extra_headers={"X-Admin-Actor": "yok-sayilir"},
        )
        assert status == 200
        bid = created["batch_id"]
        status, deleted, _, _ = _req(
            base, "POST", f"/api/batches/{bid}/delete", {}, token="paylasim-sir"
        )
        assert status == 200 and deleted["deleted"] == 4
        status, audit, _, _ = _req(base, "GET", "/api/audit?limit=10", token="paylasim-sir")
        assert status == 200
        token_entries = [
            e for e in audit["entries"] if e["action"] in ("batch.generate", "batch.delete")
        ]
        assert [e["action"] for e in token_entries] == ["batch.delete", "batch.generate"]
        assert all(e["actor"] == "token" for e in token_entries)
    finally:
        _stop(server, thread)


def test_open_and_token_modes_me(tmp_path: Path) -> None:
    """Open modu eski davranış + /api/me; token modu eski 401 iletisi + /api/me."""
    open_app = AdminApp(tmp_path / "open.sqlite3")
    assert open_app.auth_mode == "open"
    server, thread, base = _serve(open_app)
    try:
        status, me, _, _ = _req(base, "GET", "/api/me")
        assert status == 200
        assert me == {
            "auth_mode": "open",
            "username": "admin",
            "role": "admin",
            "can_write": True,
            "can_delete": True,
            "can_admin": True,
            "expires_at": None,
        }
        status, me2, _, _ = _req(
            base, "GET", "/api/me", extra_headers={"X-Admin-Actor": "acik-aktor"}
        )
        assert status == 200 and me2["username"] == "acik-aktor"
        status, login_err, _ = _login(base, "ayse", "parola-1")
        assert status == 400 and "etkin değil" in login_err["error"]
        status, state, _, _ = _req(base, "GET", "/api/state")
        assert status == 200 and state["server"]["auth_mode"] == "open"
        status, _, raw, headers = _req(base, "GET", "/")
        assert status == 200 and "text/html" in headers["content-type"]
        assert 'var TOKEN = "";' in raw.decode("utf-8")
    finally:
        _stop(server, thread)

    token_app = AdminApp(tmp_path / "token.sqlite3", token="tok-w63")
    assert token_app.auth_mode == "token"
    server, thread, base = _serve(token_app)
    try:
        status, data, _, _ = _req(base, "GET", "/api/state")
        assert status == 401
        assert data == {
            "error": "yetkisiz: X-Admin-Token başlığı ya da ?token= gerekli"
        }
        status, _, _, _ = _req(base, "GET", "/")
        assert status == 401
        status, _, raw, _ = _req(base, "GET", "/?token=tok-w63")
        assert status == 200 and 'var TOKEN = "tok-w63";' in raw.decode("utf-8")
        status, me, _, _ = _req(base, "GET", "/api/me", token="tok-w63")
        assert status == 200
        assert me["auth_mode"] == "token" and me["username"] == "admin"
        assert me["role"] == "admin" and me["can_delete"] is True
        status, me2, _, _ = _req(
            base, "GET", "/api/me", token="tok-w63",
            extra_headers={"X-Admin-Actor": "token-ajani"},
        )
        assert status == 200 and me2["username"] == "token-ajani"
    finally:
        _stop(server, thread)


# ------------------------------------------------------------------ yapılandırma / CLI / TLS


def test_admin_app_rejects_missing_or_corrupt_users_file(tmp_path: Path) -> None:
    """users_file yok/bozuk → açılışta hata; auth_mode seçimi; session_hours doğrulaması."""
    queue = tmp_path / "q.sqlite3"
    with pytest.raises(FileNotFoundError, match="kullanıcı dosyası bulunamadı"):
        AdminApp(queue, users_file=tmp_path / "yok.json")
    corrupt = tmp_path / "bozuk.json"
    corrupt.write_text("{bozuk", encoding="utf-8")
    with pytest.raises(ValueError, match="bozuk"):
        AdminApp(queue, users_file=corrupt)

    valid = _write_users(tmp_path / "users.json", iterations=100)
    for hours in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="session_hours"):
            AdminApp(queue, users_file=valid, session_hours=hours)
    assert AdminApp(queue).auth_mode == "open"
    assert AdminApp(queue, token="t").auth_mode == "token"
    mixed = AdminApp(queue, token="t", users_file=valid)
    assert mixed.auth_mode == "users" and mixed.token == "t"
    assert mixed.users_file == valid and mixed.session_hours == 12.0
    assert mixed.ssl_enabled is False


def test_create_server_tls_flags_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TLS: sertifika/anahtar birlikte; TLS 1.2+ bağlamı, sarma ve ``app.ssl_enabled``."""
    app = AdminApp(tmp_path / "q.sqlite3")
    with pytest.raises(ValueError, match="birlikte verilmeli"):
        create_server(app, "127.0.0.1", 0, ssl_certfile="sert.pem")
    with pytest.raises(ValueError, match="birlikte verilmeli"):
        create_server(app, "127.0.0.1", 0, ssl_keyfile="anahtar.pem")
    plain = create_server(app, "127.0.0.1", 0)
    try:
        assert app.ssl_enabled is False
    finally:
        plain.server_close()

    calls: dict[str, Any] = {}

    class FakeContext:
        def __init__(self, protocol: int) -> None:
            calls["protocol"] = protocol
            self.minimum_version: Any = None

        def load_cert_chain(self, certfile: str, keyfile: str) -> None:
            calls["chain"] = (certfile, keyfile)
            calls["min_version"] = self.minimum_version

        def wrap_socket(
            self, sock: Any, server_side: bool = False, do_handshake_on_connect: bool = True
        ) -> Any:
            calls["wrap"] = {
                "server_side": server_side,
                "do_handshake_on_connect": do_handshake_on_connect,
            }
            return sock

    monkeypatch.setattr(server_module.ssl, "SSLContext", FakeContext)
    tls_server = create_server(
        app, "127.0.0.1", 0, ssl_certfile="sert.pem", ssl_keyfile="anahtar.pem"
    )
    try:
        assert calls["protocol"] == server_module.ssl.PROTOCOL_TLS_SERVER
        assert calls["min_version"] == server_module.ssl.TLSVersion.TLSv1_2
        assert calls["chain"] == ("sert.pem", "anahtar.pem")
        assert app.ssl_enabled is True
        # H24: dinleme soketi create_server'da sarılmaz; el sıkışma accept döngüsünde
        # değil, kabul edilen soketin worker thread'inde (do_handshake_on_connect=False).
        assert "wrap" not in calls
        tls_thread = threading.Thread(
            target=tls_server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        tls_thread.start()
        try:
            base = f"http://127.0.0.1:{tls_server.server_address[1]}"
            status, health, _, _ = _req(base, "GET", "/api/health")
            assert status == 200 and health["ok"] is True
            assert calls["wrap"] == {
                "server_side": True,
                "do_handshake_on_connect": False,
            }
        finally:
            tls_server.shutdown()
            tls_thread.join(timeout=5)
    finally:
        tls_server.server_close()


def test_server_cli_help_banner_and_startup_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help yeni bayrakları içerir; başlangıç çıktısı auth modu + https; hatalı kurulum 2."""
    with pytest.raises(SystemExit) as excinfo:
        server_main(["--help"])
    assert excinfo.value.code == 0
    help_out = capsys.readouterr().out
    for flag in (
        "--users-file", "--session-hours", "--ssl-cert", "--ssl-key", "--token", "--open",
    ):
        assert flag in help_out, flag

    rc = server_main(
        ["--queue", str(tmp_path / "q.sqlite3"), "--users-file", str(tmp_path / "yok.json"),
         "--port", "0"]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "kullanıcı dosyası bulunamadı" in err

    rc = server_main(
        ["--queue", str(tmp_path / "q2.sqlite3"), "--ssl-cert", "sert.pem", "--port", "0"]
    )
    assert rc == 2
    assert "birlikte verilmeli" in capsys.readouterr().err

    class DummyServer:
        server_address = ("127.0.0.1", 9999)

        def serve_forever(self, poll_interval: float = 0.25) -> None:
            return None

        def server_close(self) -> None:
            return None

    def fake_create_server(app: AdminApp, host: str, port: int, **kwargs: Any) -> DummyServer:
        app.ssl_enabled = bool(kwargs.get("ssl_certfile"))
        return DummyServer()

    monkeypatch.setattr(server_module, "create_server", fake_create_server)
    users_file = _write_users(tmp_path / "users.json", iterations=100)
    rc = server_main(
        ["--queue", str(tmp_path / "q3.sqlite3"), "--users-file", str(users_file),
         "--ssl-cert", "s.pem", "--ssl-key", "k.pem", "--port", "0"]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "https://127.0.0.1:9999/" in out
    assert "kullanıcı girişi (3 kullanıcı)" in out

    rc = server_main(["--queue", str(tmp_path / "q4.sqlite3"), "--port", "0"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "http://127.0.0.1:9999/" in out and "açık mod" in out

    rc = server_main(["--queue", str(tmp_path / "q5.sqlite3"), "--token", "tok", "--port", "0"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "http://127.0.0.1:9999/" in out and "token gerekli" in out


# ------------------------------------------------------------------ W7: parola/sır/CLI


def test_set_password_and_rotate_secret_functions(tmp_path: Path) -> None:
    """set_password: yeni tuz+hash, iterasyon korunur/verilir; rotate_secret tüm çerezleri düşürür."""
    path = _write_users(tmp_path / "users.json")
    before = auth.load_users_file(path)
    old_secret = before["session_secret"]
    old_operator = next(u for u in before["users"] if u["username"] == "operator1")
    old_salt, old_hash = old_operator["salt"], old_operator["hash"]

    assert auth.set_password(path, "operator1", "yeni-parola-1") is True
    after = auth.load_users_file(path)
    updated = next(u for u in after["users"] if u["username"] == "operator1")
    assert updated["hash"] != old_hash and updated["salt"] != old_salt
    assert len(updated["salt"]) == 32 and len(updated["hash"]) == 64
    assert updated["iterations"] == old_operator["iterations"]  # verilmezse korunur
    assert after["session_secret"] == old_secret  # parola değişimi sırrı döndürmez
    assert auth.verify_credentials(path, "operator1", "operator-parola") is None
    assert auth.verify_credentials(path, "operator1", "yeni-parola-1") == "operator"
    # Diğer kullanıcılar etkilenmez.
    assert auth.verify_credentials(path, "yonetici", "admin-parola") == "admin"
    assert auth.verify_credentials(path, "izleyici", "viewer-parola") == "viewer"

    assert auth.set_password(path, "operator1", "baska-parola-2", iterations=333) is True
    assert auth.load_users_file(path)["users"][1]["iterations"] == 333
    assert auth.verify_credentials(path, "operator1", "baska-parola-2") == "operator"

    assert auth.set_password(path, "olmayan", "gecerli-parola") is False
    for bad in ("", "kisa", "1234567"):
        with pytest.raises(ValueError, match="parola"):
            auth.set_password(path, "operator1", bad)
    for bad_it in (0, -1, True, auth.MAX_ITERATIONS + 1):
        with pytest.raises(ValueError, match="iterations"):
            auth.set_password(path, "operator1", "gecerli-parola", iterations=bad_it)  # type: ignore[arg-type]
    assert auth.verify_credentials(path, "operator1", "baska-parola-2") == "operator"

    cookie = auth.make_session_cookie(old_secret, "operator1", "operator", hours=12.0)
    new_secret = auth.rotate_secret(path)
    assert new_secret != old_secret and len(new_secret) == 64
    assert auth.load_users_file(path)["session_secret"] == new_secret
    assert auth.read_session_cookie(old_secret, cookie) == {
        "username": "operator1", "role": "operator",
    }
    assert auth.read_session_cookie(new_secret, cookie) is None
    # Parolalar korunur.
    assert auth.verify_credentials(path, "operator1", "baska-parola-2") == "operator"
    with pytest.raises(FileNotFoundError):
        auth.rotate_secret(tmp_path / "yok.json")
    with pytest.raises(FileNotFoundError):
        auth.set_password(tmp_path / "yok.json", "ayse", "gecerli-parola")


def test_session_cookie_include_exp(tmp_path: Path) -> None:
    """read_session_cookie varsayılan şekli korur; include_exp=True ``exp`` döndürür."""
    secret = "ab" * 32
    cookie = auth.make_session_cookie(secret, "ayse", "operator", hours=2.0, now=1000.0)
    assert auth.read_session_cookie(secret, cookie, now=1000.0) == {
        "username": "ayse", "role": "operator",
    }
    with_exp = auth.read_session_cookie(secret, cookie, now=1000.0, include_exp=True)
    assert with_exp == {"username": "ayse", "role": "operator", "exp": 8200.0}
    assert auth.read_session_cookie(secret, cookie, now=9999.0, include_exp=True) is None


def test_auth_cli_set_password_rotate_secret_and_stdin(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI: set-password (getpass/stdin/--password), rotate-secret, add-user --password-stdin."""
    import io

    path = tmp_path / "users.json"
    base_args = ["--file", str(path)]
    assert auth.main(
        ["add-user", *base_args, "--user", "ayse", "--role", "admin",
         "--password", "ilk-parola", "--iterations", "1000"]
    ) == 0
    capsys.readouterr()
    old_secret = auth.load_users_file(path)["session_secret"]

    # --password-stdin (önerilen): satır sonu kırpılır, parola geçmişe yazılmaz.
    monkeypatch.setattr(auth.sys, "stdin", io.StringIO("stdin-parola-1\n"))
    assert auth.main(
        ["set-password", *base_args, "--user", "ayse", "--password-stdin"]
    ) == 0
    out = capsys.readouterr().out
    assert "Parola güncellendi: ayse" in out and "stdin-parola-1" not in out
    assert auth.verify_credentials(path, "ayse", "stdin-parola-1") == "admin"
    assert auth.load_users_file(path)["users"][0]["iterations"] == 1000

    # --password (geriye uyum) + --iterations.
    assert auth.main(
        ["set-password", *base_args, "--user", "ayse", "--password", "argv-parola-2",
         "--iterations", "4321"]
    ) == 0
    out = capsys.readouterr().out
    assert "4321" in out and "argv-parola-2" not in out
    assert auth.load_users_file(path)["users"][0]["iterations"] == 4321
    assert auth.verify_credentials(path, "ayse", "argv-parola-2") == "admin"

    # getpass iki kez sorar; eşleşmezse değiştirmez.
    answers = iter(["prompt-parola-3", "prompt-parola-3"])
    monkeypatch.setattr(auth.getpass, "getpass", lambda prompt="": next(answers))
    assert auth.main(["set-password", *base_args, "--user", "ayse"]) == 0
    capsys.readouterr()
    assert auth.verify_credentials(path, "ayse", "prompt-parola-3") == "admin"
    answers = iter(["bir-parola-x", "baska-parola-y"])
    monkeypatch.setattr(auth.getpass, "getpass", lambda prompt="": next(answers))
    assert auth.main(["set-password", *base_args, "--user", "ayse"]) == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "eşleşmiyor" in err
    assert auth.verify_credentials(path, "ayse", "prompt-parola-3") == "admin"

    # Hatalar: bilinmeyen kullanıcı, kısa parola, boş stdin, birlikte kullanım.
    assert auth.main(
        ["set-password", *base_args, "--user", "yok", "--password", "gecerli-parola"]
    ) == 2
    assert "bulunamadı" in capsys.readouterr().err
    assert auth.main(
        ["set-password", *base_args, "--user", "ayse", "--password", "kisa"]
    ) == 2
    assert "Hata:" in capsys.readouterr().err
    monkeypatch.setattr(auth.sys, "stdin", io.StringIO(""))
    assert auth.main(["set-password", *base_args, "--user", "ayse", "--password-stdin"]) == 2
    assert "parola okunamadı" in capsys.readouterr().err
    with pytest.raises(SystemExit) as excinfo:
        auth.main(
            ["set-password", *base_args, "--user", "ayse", "--password", "x",
             "--password-stdin"]
        )
    assert excinfo.value.code == 2
    capsys.readouterr()

    # add-user --password-stdin.
    monkeypatch.setattr(auth.sys, "stdin", io.StringIO("veli-parola-1\n"))
    assert auth.main(
        ["add-user", *base_args, "--user", "veli", "--role", "viewer",
         "--password-stdin", "--iterations", "1000"]
    ) == 0
    capsys.readouterr()
    assert auth.verify_credentials(path, "veli", "veli-parola-1") == "viewer"

    # rotate-secret: sır değişir, eski çerez geçersiz, kullanıcılar/parolalar korunur.
    cookie = auth.make_session_cookie(old_secret, "ayse", "admin", hours=12.0)
    assert auth.main(["rotate-secret", *base_args]) == 0
    out = capsys.readouterr().out
    new_secret = auth.load_users_file(path)["session_secret"]
    assert new_secret != old_secret and new_secret not in out
    assert "geçersiz" in out
    assert auth.read_session_cookie(new_secret, cookie) is None
    assert auth.verify_credentials(path, "ayse", "prompt-parola-3") == "admin"
    assert auth.main(["rotate-secret", "--file", str(tmp_path / "yok.json")]) == 2
    assert "Hata:" in capsys.readouterr().err


def test_last_login_times_and_list_users_with_last_login(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``last_login_times`` audit'ten son auth.login zamanı; CLI --with-last-login sütunu."""
    from engine.store import QueueStore

    queue = tmp_path / "queue.sqlite3"
    path = _write_users(tmp_path / "users.json")
    assert auth.last_login_times(queue) == {}
    with QueueStore(queue) as store:
        store.add_audit("ayse", "auth.login", target="-", detail="giriş", now=1000.0)
        store.add_audit("ayse", "auth.login", target="-", detail="giriş", now=2500.0)
        store.add_audit("veli", "auth.login", target="-", detail="giriş", now=1500.0)
        store.add_audit("ayse", "batch.generate", target="b1", detail="-", now=9000.0)
        store.add_audit("baskasi", "auth.login_failed", target="-", detail="-", now=9500.0)
    assert auth.last_login_times(queue) == {"ayse": 2500.0, "veli": 1500.0}
    # Bozuk/kuyruk olmayan dosya → boş sözlük (hata yok).
    bad = tmp_path / "bozuk.sqlite3"
    bad.write_text("bu sqlite değil", encoding="utf-8")
    assert auth.last_login_times(bad) == {}
    assert auth.last_login_times(tmp_path / "yok.sqlite3") == {}

    base_args = ["--file", str(path)]
    assert auth.main(
        ["add-user", *base_args, "--user", "ayse", "--role", "admin",
         "--password", "ayse-parola-1", "--iterations", "1000"]
    ) == 0
    assert auth.main(
        ["add-user", *base_args, "--user", "veli", "--role", "viewer",
         "--password", "veli-parola-1", "--iterations", "1000"]
    ) == 0
    assert auth.main(
        ["add-user", *base_args, "--user", "cansu", "--role", "operator",
         "--password", "cansu-parola-1", "--iterations", "1000"]
    ) == 0
    capsys.readouterr()

    # Varsayılan (bayrak yok): SON GİRİŞ sütunu yok.
    assert auth.main(["list-users", *base_args]) == 0
    plain = capsys.readouterr().out
    assert "SON GİRİŞ" not in plain
    # --with-last-login: ayse/veli tarih, cansu "-", başarısız giriş sayılmaz.
    assert auth.main(
        ["list-users", *base_args, "--with-last-login", "--queue", str(queue)]
    ) == 0
    out = capsys.readouterr().out
    assert "SON GİRİŞ" in out
    lines = {line.split()[0]: line for line in out.splitlines()[1:] if line.strip()}
    assert "2020-01-01" in lines["ayse"] or "1970-01-01" in lines["ayse"]
    assert lines["ayse"].rstrip().endswith(auth._format_created(2500.0))
    assert lines["veli"].rstrip().endswith(auth._format_created(1500.0))
    assert lines["cansu"].rstrip().endswith("-")
    assert "hash" not in out.lower() and "salt" not in out.lower() and "9500" not in out
    # Kuyruk dosyası yoksa tüm girişler "-", hata yok.
    assert auth.main(
        ["list-users", *base_args, "--with-last-login", "--queue", str(tmp_path / "yok.sqlite3")]
    ) == 0
    missing_out = capsys.readouterr().out
    assert auth._format_created(2500.0) not in missing_out
    assert all(line.rstrip().endswith("-") for line in missing_out.splitlines()[1:] if line)


def test_auth_cli_default_file_env_and_version(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--file verilmezse EVO_USERS_FILE ya da varsayılan yol; --version sürüm basar."""
    monkeypatch.delenv("EVO_USERS_FILE", raising=False)
    assert auth.default_users_file() == auth.DEFAULT_USERS_FILE
    assert auth.DEFAULT_USERS_FILE == "artifacts/w6_admin/users.json"
    monkeypatch.setenv("EVO_USERS_FILE", str(tmp_path / "env-users.json"))
    assert auth.default_users_file() == str(tmp_path / "env-users.json")
    assert auth.main(
        ["add-user", "--user", "ayse", "--role", "admin", "--password", "env-parola-1",
         "--iterations", "1000"]
    ) == 0
    capsys.readouterr()
    env_path = tmp_path / "env-users.json"
    assert env_path.is_file() and auth.verify_credentials(env_path, "ayse", "env-parola-1") == "admin"
    assert auth.main(["list-users"]) == 0
    assert "ayse" in capsys.readouterr().out

    with pytest.raises(SystemExit) as excinfo:
        auth.main(["--version"])
    assert excinfo.value.code == 0
    version_out = capsys.readouterr().out
    assert version_out.strip().startswith("python -m admin.auth ")
    assert "." in version_out

    # --help yeni komutları listeler.
    with pytest.raises(SystemExit) as excinfo:
        auth.main(["--help"])
    assert excinfo.value.code == 0
    help_out = capsys.readouterr().out
    for command in ("add-user", "list-users", "remove-user", "set-role", "set-password",
                    "rotate-secret", "--version"):
        assert command in help_out, command
