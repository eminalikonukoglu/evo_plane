"""F05/H01 — kullanıcı yönetimi API'si (``/api/users``) ve oturum geçersizleştirme testleri.

Kapsam: admin'e özel kullanıcı listeleme/ekleme/silme/rol/parola uçları,
``user.*`` denetim kayıtları, silinen kullanıcının / düşürülen rolün eski çerezde
anında etkili olması (H01), dosyadan doğrudan değişikliğin yansıması,
``session_secret`` rotasyonu, açık/token modunda 400 ve ``/api/me.expires_at``.
"""

from __future__ import annotations

import base64
import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from admin import auth
from admin.server import AdminApp, create_server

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


def _cookie_pair(set_cookie: str) -> str:
    return set_cookie.split(";", 1)[0].strip()


def _write_users(path: Path, *, iterations: int = 1000) -> Path:
    auth.add_user(path, "yonetici", "admin-parola", "admin", iterations=iterations, now=1000.0)
    auth.add_user(
        path, "operator1", "operator-parola", "operator", iterations=iterations, now=1001.0
    )
    auth.add_user(path, "izleyici", "viewer-parola", "viewer", iterations=iterations, now=1002.0)
    return path


def _cookie_payload(cookie: str) -> dict[str, Any]:
    body = cookie.split("=", 1)[1].split(".", 1)[0]
    raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    return json.loads(raw.decode("utf-8"))  # type: ignore[no-any-return]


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
            "tmp": tmp_path,
        }
    finally:
        _stop(server, thread)


def _login_cookie(base: str, username: str, password: str) -> str:
    status, data, headers = _login(base, username, password)
    assert status == 200, (username, status, data)
    return _cookie_pair(headers["set-cookie"])


# ------------------------------------------------------------------ GET /api/users


def test_users_list_admin_only_and_mode_check(panel: dict[str, Any]) -> None:
    """GET /api/users: admin 200 (hash/salt yok); operator/viewer 403; açık/token 400."""
    base = panel["base"]
    admin_cookie = _login_cookie(base, "yonetici", "admin-parola")
    status, data, _, _ = _req(base, "GET", "/api/users", cookie=admin_cookie)
    assert status == 200
    assert data["auth_mode"] == "users"
    assert set(data) == {"users", "auth_mode"}
    users = data["users"]
    assert [user["username"] for user in users] == ["yonetici", "operator1", "izleyici"]
    for user in users:
        assert set(user) == {"username", "role", "iterations", "created_at"}
    assert {user["role"] for user in users} == {"admin", "operator", "viewer"}
    assert users == auth.list_users(panel["users_file"])

    operator_cookie = _login_cookie(base, "operator1", "operator-parola")
    viewer_cookie = _login_cookie(base, "izleyici", "viewer-parola")
    for cookie in (operator_cookie, viewer_cookie):
        status, err, _, _ = _req(base, "GET", "/api/users", cookie=cookie)
        assert status == 403
        assert err == {"error": "bu işlem için admin rolü gerekli"}
    status, err, _, _ = _req(base, "GET", "/api/users")
    assert status == 401 and err["auth_required"] is True

    # Açık ve token modları: kullanıcı yönetimi etkin değil → 400.
    open_app = AdminApp(panel["tmp"] / "open.sqlite3")
    status, raw, _, _ = open_app.handle("GET", "/api/users")
    assert status == 400
    assert "etkin değil" in json.loads(raw.decode("utf-8"))["error"]
    token_app = AdminApp(panel["tmp"] / "token.sqlite3", token="tok-f05")
    status, raw, _, _ = token_app.handle(
        "GET", "/api/users", headers={"X-Admin-Token": "tok-f05"}
    )
    assert status == 400
    assert "etkin değil" in json.loads(raw.decode("utf-8"))["error"]


def test_users_add_validation_and_audit(panel: dict[str, Any]) -> None:
    """POST add: kullanıcı ekler + audit; kısa parola/rol/ad/eksik alan/çift kayıt 400."""
    base = panel["base"]
    admin_cookie = _login_cookie(base, "yonetici", "admin-parola")
    status, data, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "add", "username": "yeni", "password": "yeni-parola", "role": "operator"},
        cookie=admin_cookie,
    )
    assert status == 200
    assert data["ok"] is True and len(data["users"]) == 4
    assert [u["username"] for u in data["users"]][-1] == "yeni"
    new_record = next(u for u in data["users"] if u["username"] == "yeni")
    assert new_record["role"] == "operator"
    assert auth.verify_credentials(panel["users_file"], "yeni", "yeni-parola") == "operator"
    # Yeni kullanıcı giriş yapabilir.
    new_cookie = _login_cookie(base, "yeni", "yeni-parola")
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=new_cookie)
    assert status == 200 and me["username"] == "yeni" and me["role"] == "operator"

    status, audit, _, _ = _req(
        base, "GET", "/api/audit?action=user.add&actor=yonetici", cookie=admin_cookie
    )
    assert status == 200 and len(audit["entries"]) == 1
    entry = audit["entries"][0]
    assert entry["action"] == "user.add" and entry["actor"] == "yonetici"
    assert entry["target"] == "yeni" and "operator" in entry["detail"]

    bad_payloads: list[tuple[dict[str, Any], str]] = [
        ({"action": "add", "username": "kisa", "password": "1234567", "role": "viewer"},
         "parola"),
        ({"action": "add", "username": "yeni", "password": "baska-parola", "role": "viewer"},
         "zaten var"),
        ({"action": "add", "username": "rolsuz", "password": "gecerli-parola", "role": "root"},
         "rol"),
        ({"action": "add", "username": "a b", "password": "gecerli-parola", "role": "viewer"},
         "kullanıcı adı"),
        ({"action": "add", "username": "eksik", "role": "viewer"}, "password"),
        ({"action": "add", "username": "eksik2", "password": "gecerli-parola"}, "role"),
        ({"action": "add", "password": "gecerli-parola", "role": "viewer"}, "username"),
        ({"action": "bilinmeyen", "username": "x"}, "action"),
        ({"username": "x"}, "action"),
    ]
    for payload, expected in bad_payloads:
        status, err, _, _ = _req(base, "POST", "/api/users", payload, cookie=admin_cookie)
        assert status == 400, payload
        assert expected in err["error"], (payload, err)
    assert len(auth.list_users(panel["users_file"])) == 4

    # Yetki: operator/viewer kullanıcı ekleyemez; dosya değişmez.
    operator_cookie = _login_cookie(base, "operator1", "operator-parola")
    viewer_cookie = _login_cookie(base, "izleyici", "viewer-parola")
    status, err, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "add", "username": "yetkisiz", "password": "gecerli-parola", "role": "admin"},
        cookie=operator_cookie,
    )
    assert status == 403 and err == {"error": "bu işlem için admin rolü gerekli"}
    status, err, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "add", "username": "yetkisiz", "password": "gecerli-parola", "role": "admin"},
        cookie=viewer_cookie,
    )
    assert status == 403 and err == {"error": "bu işlem için yetki yok (rol: viewer)"}
    assert len(auth.list_users(panel["users_file"])) == 4


# ------------------------------------------------------------------ rol / parola / silme


def test_set_role_updates_existing_session_immediately(panel: dict[str, Any]) -> None:
    """H01: rol düşürülünce eski çerez anında yeni rolü taşır; yazma 403; geri alma etkili."""
    base = panel["base"]
    admin_cookie = _login_cookie(base, "yonetici", "admin-parola")
    operator_cookie = _login_cookie(base, "operator1", "operator-parola")
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=operator_cookie)
    assert status == 200 and me["role"] == "operator" and me["can_write"] is True

    status, data, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "set-role", "username": "operator1", "role": "viewer"},
        cookie=admin_cookie,
    )
    assert status == 200 and data["ok"] is True
    assert next(u for u in data["users"] if u["username"] == "operator1")["role"] == "viewer"

    status, me, _, _ = _req(base, "GET", "/api/me", cookie=operator_cookie)
    assert status == 200
    assert me["username"] == "operator1" and me["role"] == "viewer"
    assert me["can_write"] is False and me["can_delete"] is False and me["can_admin"] is False
    # Eski çerezle yazma artık 403 (önceden 200 idi).
    status, err, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "yetkisiz", "axes": _TINY, "seed": 1}, cookie=operator_cookie,
    )
    assert status == 403 and err == {"error": "bu işlem için yetki yok (rol: viewer)"}
    status, state, _, _ = _req(base, "GET", "/api/state", cookie=operator_cookie)
    assert status == 200 and state["queue"]["counts"]["total"] == 0

    status, audit, _, _ = _req(
        base, "GET", "/api/audit?action=user.set-role", cookie=admin_cookie
    )
    assert status == 200 and len(audit["entries"]) == 1
    assert audit["entries"][0]["actor"] == "yonetici"
    assert audit["entries"][0]["target"] == "operator1"
    assert audit["entries"][0]["detail"] == "rol: viewer"

    # Rol geri yükseltilince aynı eski çerez yeniden yazabilir.
    status, _, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "set-role", "username": "operator1", "role": "operator"},
        cookie=admin_cookie,
    )
    assert status == 200
    status, created, _, _ = _req(
        base, "POST", "/api/batches/estimate", {"axes": _TINY}, cookie=operator_cookie
    )
    assert status == 200 and created["estimate"]["total"] == 4
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=operator_cookie)
    assert status == 200 and me["role"] == "operator" and me["can_write"] is True

    # Bilinmeyen kullanıcı 404; geçersiz rol 400.
    status, err, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "set-role", "username": "yok", "role": "admin"}, cookie=admin_cookie,
    )
    assert status == 404 and "bulunamadı" in err["error"]
    status, err, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "set-role", "username": "operator1", "role": "root"}, cookie=admin_cookie,
    )
    assert status == 400 and "rol" in err["error"]


def test_set_password_and_rotate_secret(panel: dict[str, Any]) -> None:
    """set-password parolayı değiştirir (audit'te parola yok); rotate_secret tüm oturumları düşürür."""
    base = panel["base"]
    admin_cookie = _login_cookie(base, "yonetici", "admin-parola")
    operator_cookie = _login_cookie(base, "operator1", "operator-parola")

    status, data, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "set-password", "username": "operator1", "password": "yeni-parola-1"},
        cookie=admin_cookie,
    )
    assert status == 200 and data["ok"] is True
    status, audit, _, _ = _req(
        base, "GET", "/api/audit?action=user.set-password", cookie=admin_cookie
    )
    assert status == 200 and len(audit["entries"]) == 1
    entry = audit["entries"][0]
    assert entry["actor"] == "yonetici" and entry["target"] == "operator1"
    assert "yeni-parola-1" not in json.dumps(audit, ensure_ascii=False)
    audit_all = _req(base, "GET", "/api/audit?limit=50", cookie=admin_cookie)[1]
    assert "yeni-parola-1" not in json.dumps(audit_all, ensure_ascii=False)

    status, _, _ = _login(base, "operator1", "operator-parola")
    assert status == 401
    status, data, _ = _login(base, "operator1", "yeni-parola-1")
    assert status == 200 and data["role"] == "operator"
    # Parola değişimi eski oturumu tek başına düşürmez (dokümante davranış).
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=operator_cookie)
    assert status == 200 and me["username"] == "operator1"

    # Kısa parola 400, bilinmeyen kullanıcı 404.
    status, err, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "set-password", "username": "operator1", "password": "kisa"},
        cookie=admin_cookie,
    )
    assert status == 400 and "parola" in err["error"]
    status, err, _, _ = _req(
        base, "POST", "/api/users",
        {"action": "set-password", "username": "yok", "password": "gecerli-parola"},
        cookie=admin_cookie,
    )
    assert status == 404

    # session_secret rotasyonu: iki eski çerez de anında geçersiz.
    old_secret = auth.load_users_file(panel["users_file"])["session_secret"]
    new_secret = auth.rotate_secret(panel["users_file"])
    assert new_secret != old_secret and len(new_secret) == 64
    for cookie in (admin_cookie, operator_cookie):
        status, err, _, _ = _req(base, "GET", "/api/me", cookie=cookie)
        assert status == 401 and err["auth_required"] is True
    # Yeni giriş çalışır; parolalar korunmuştur.
    fresh_admin = _login_cookie(base, "yonetici", "admin-parola")
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=fresh_admin)
    assert status == 200 and me["role"] == "admin"


def test_remove_user_invalidates_old_cookie_and_direct_file_edits(panel: dict[str, Any]) -> None:
    """H01: silinen kullanıcının çerezi 401; dosyadan doğrudan silme/rol değişimi de yansır."""
    base = panel["base"]
    admin_cookie = _login_cookie(base, "yonetici", "admin-parola")
    operator_cookie = _login_cookie(base, "operator1", "operator-parola")
    viewer_cookie = _login_cookie(base, "izleyici", "viewer-parola")

    status, data, _, _ = _req(
        base, "POST", "/api/users", {"action": "remove", "username": "operator1"},
        cookie=admin_cookie,
    )
    assert status == 200 and data["ok"] is True
    assert [u["username"] for u in data["users"]] == ["yonetici", "izleyici"]
    audit = _req(base, "GET", "/api/audit?action=user.remove", cookie=admin_cookie)[1]
    assert len(audit["entries"]) == 1
    assert audit["entries"][0]["actor"] == "yonetici"
    assert audit["entries"][0]["target"] == "operator1"

    # Silinen kullanıcının eski çerezi artık geçersiz: 401 (403 değil).
    for method, path, body in (
        ("GET", "/api/me", None),
        ("GET", "/api/state", None),
        ("POST", "/api/batches/generate", {"label": "hayalet", "axes": _TINY, "seed": 2}),
    ):
        status, err, _, _ = _req(base, method, path, body, cookie=operator_cookie)
        assert status == 401, (method, path)
        assert err == {"error": "yetkisiz: giriş gerekli", "auth_required": True}
    status, state, _, _ = _req(base, "GET", "/api/state", cookie=admin_cookie)
    assert state["queue"]["counts"]["total"] == 0 and state["batches"] == []
    status, err, _, _ = _req(
        base, "POST", "/api/users", {"action": "remove", "username": "operator1"},
        cookie=admin_cookie,
    )
    assert status == 404 and "bulunamadı" in err["error"]
    status, _, _ = _login(base, "operator1", "operator-parola")
    assert status == 401

    # Dosyadan doğrudan rol değişimi (API dışı) bir sonraki istekte yansır.
    assert auth.set_user_role(panel["users_file"], "izleyici", "operator") is True
    status, est, _, _ = _req(
        base, "POST", "/api/batches/estimate", {"axes": _TINY}, cookie=viewer_cookie
    )
    assert status == 200 and est["estimate"]["total"] == 4

    # Dosyadan doğrudan silme: izleyicinin çerezi de anında düşer.
    assert auth.remove_user(panel["users_file"], "izleyici") is True
    status, err, _, _ = _req(base, "GET", "/api/me", cookie=viewer_cookie)
    assert status == 401 and err["auth_required"] is True

    # Admin kendini silerse yanıt 200 döner, sonraki istek 401.
    status, data, _, _ = _req(
        base, "POST", "/api/users", {"action": "remove", "username": "yonetici"},
        cookie=admin_cookie,
    )
    assert status == 200 and data["users"] == []
    status, err, _, _ = _req(base, "GET", "/api/me", cookie=admin_cookie)
    assert status == 401


def test_open_and_token_mode_reject_user_mutations(tmp_path: Path) -> None:
    """POST /api/users açık/token modunda 400 (kullanıcı dosyası yok)."""
    open_app = AdminApp(tmp_path / "open.sqlite3")
    status, raw, _, _ = open_app.handle(
        "POST",
        "/api/users",
        json.dumps({"action": "add", "username": "a", "password": "gecerli-parola",
                    "role": "viewer"}).encode("utf-8"),
        {"Content-Type": "application/json"},
    )
    assert status == 400
    assert "etkin değil" in json.loads(raw.decode("utf-8"))["error"]
    assert open_app.users_file is None

    token_app = AdminApp(tmp_path / "token.sqlite3", token="tok-f05b")
    status, raw, _, _ = token_app.handle(
        "POST",
        "/api/users",
        json.dumps({"action": "add", "username": "a", "password": "gecerli-parola",
                    "role": "viewer"}).encode("utf-8"),
        {"Content-Type": "application/json", "X-Admin-Token": "tok-f05b"},
    )
    assert status == 400
    assert "etkin değil" in json.loads(raw.decode("utf-8"))["error"]
    status, raw, _, _ = token_app.handle("GET", "/api/users")
    assert status == 401


def test_me_expires_at_matches_session_cookie(panel: dict[str, Any]) -> None:
    """``/api/me.expires_at`` çerezdeki ``exp`` değerine eşit; oturum yenilemede tazelenir."""
    base = panel["base"]
    cookie = _login_cookie(base, "operator1", "operator-parola")
    payload = _cookie_payload(cookie)
    assert set(payload) == {"u", "r", "exp"}
    status, me, _, _ = _req(base, "GET", "/api/me", cookie=cookie)
    assert status == 200
    assert me["expires_at"] == pytest.approx(float(payload["exp"]))
    assert me["expires_at"] == pytest.approx(time.time() + 7200.0, abs=120.0)
    assert me["auth_mode"] == "users" and me["username"] == "operator1"


def test_state_and_defaults_hide_internal_details_from_non_admin(tmp_path: Path) -> None:
    """H39: users modunda viewer/operator yolları ve tam autopilot_def'i görmez; admin görür."""
    from engine.store import QueueStore

    users_file = _write_users(tmp_path / "users.json")
    defs_root = tmp_path / "defs"
    gen1 = defs_root / "gen1_run"
    gen1.mkdir(parents=True)
    (gen1 / "autopilot_def.json").write_text(
        json.dumps({"name": "ap-gen1", "generation": 1, "gains": {"kp": 1.0}}),
        encoding="utf-8",
    )
    runs_root = tmp_path / "runs"
    app = AdminApp(
        tmp_path / "queue.sqlite3", runs_root=runs_root, defs_root=defs_root,
        users_file=users_file,
    )
    server, thread, base = _serve(app)
    try:
        admin_cookie = _login_cookie(base, "yonetici", "admin-parola")
        operator_cookie = _login_cookie(base, "operator1", "operator-parola")
        viewer_cookie = _login_cookie(base, "izleyici", "viewer-parola")

        for cookie in (operator_cookie, viewer_cookie):
            status, state, _, _ = _req(base, "GET", "/api/state", cookie=cookie)
            assert status == 200
            assert state["server"]["runs_root"] is None
            assert state["server"]["defs_root"] is None
            assert state["default_def"]["autopilot_def"] is None
            assert isinstance(state["default_def"]["def_hash"], str)
            assert state["default_def"]["options"]["use_twin_commands"] is True
            assert state["server"]["auth_mode"] == "users"
            assert state["server"]["tls"] is False
            status, defaults, _, _ = _req(base, "GET", "/api/defaults", cookie=cookie)
            assert status == 200
            assert defaults["defs_root"] is None
            ap = defaults["bundle"]["autopilot_def"]
            assert "gains" not in ap and "structure" not in ap
            assert ap and set(ap) <= {"name", "family", "generation"}
            assert isinstance(ap["name"], str)
            assert set(defaults["bundle"]["aircraft_def"]) == {"aircraft_id"}
            preset = next(p for p in defaults["def_presets"] if p["def_key"] == "gen1_run")
            assert preset["source"] == "-" and "bundle" not in preset
            # viewer+ depolama özeti alabilir (yol sözleşmesi gereği döner).
            status, storage, _, _ = _req(base, "GET", "/api/storage", cookie=cookie)
            assert status == 200 and storage["runs_root"] == str(runs_root)
            assert storage["telemetry_files"] == 0 and storage["telemetry_bytes"] == 0

        # Admin her şeyi görür.
        status, state, _, _ = _req(base, "GET", "/api/state", cookie=admin_cookie)
        assert status == 200
        assert state["server"]["runs_root"] == str(runs_root)
        assert state["server"]["defs_root"] == str(defs_root)
        assert "gains" in state["default_def"]["autopilot_def"]
        status, defaults, _, _ = _req(base, "GET", "/api/defaults", cookie=admin_cookie)
        assert status == 200
        assert defaults["defs_root"] == str(defs_root)
        assert "gains" in defaults["bundle"]["autopilot_def"]
        preset = next(p for p in defaults["def_presets"] if p["def_key"] == "gen1_run")
        assert preset["source"] == "gen1_run"

        # H39: run_dir runs_root dışındaysa telemetri admin için de okunmaz.
        outside = tmp_path / "outside"
        (outside / "telemetry").mkdir(parents=True)
        status, _, _, _ = _req(
            base, "POST", "/api/batches/generate",
            {"label": "disari", "axes": _TINY, "seed": 4}, cookie=admin_cookie,
        )
        assert status == 200
        with QueueStore(tmp_path / "queue.sqlite3") as store:
            jobs = store.claim(limit=10, worker_id="w-h39", lease_s=60.0)
            assert len(jobs) == 4
        for job in jobs:
            (outside / "telemetry" / f"{job['scenario_id']}.csv").write_text(
                "t_s,alt_ft\n0.0,100\n", encoding="utf-8"
            )
        with QueueStore(tmp_path / "queue.sqlite3") as store:
            for job in jobs:
                assert store.complete(
                    job["id"], lease_token=job["lease_token"],
                    summary={
                        "scenario_id": job["scenario_id"], "tier": 1,
                        "outcome": "full_success", "max_g": 2.0,
                        "failure_reasons": [], "tailstrike": False,
                    },
                    run_dir=str(outside),
                )
        status, err, _, _ = _req(
            base, "GET", f"/api/jobs/{jobs[0]['id']}/telemetry", cookie=admin_cookie
        )
        assert status == 404 and "telemetri" in err["error"]
    finally:
        _stop(server, thread)


def test_delete_job_and_telemetry_prune_require_admin_role(panel: dict[str, Any]) -> None:
    """F18: DELETE /api/jobs/<id> ve POST /api/telemetry/prune yalnız admin; audit'li."""
    from engine.store import QueueStore

    base = panel["base"]
    admin_cookie = _login_cookie(base, "yonetici", "admin-parola")
    operator_cookie = _login_cookie(base, "operator1", "operator-parola")
    viewer_cookie = _login_cookie(base, "izleyici", "viewer-parola")
    status, created, _, _ = _req(
        base, "POST", "/api/batches/generate",
        {"label": "rol-silme", "axes": _TINY, "seed": 5}, cookie=operator_cookie,
    )
    assert status == 200
    with QueueStore(panel["queue"]) as store:
        claimed = store.claim(limit=4, worker_id="w-del-u", lease_s=60.0)
        assert len(claimed) == 4
        done, pending = claimed[0], claimed[1]
        assert store.complete(
            done["id"], lease_token=done["lease_token"],
            summary={
                "scenario_id": done["scenario_id"], "tier": 1, "outcome": "full_success",
                "max_g": 2.0, "failure_reasons": [], "tailstrike": False,
            },
        )
    denied_admin = {"error": "bu işlem için admin rolü gerekli"}
    denied_viewer = {"error": "bu işlem için yetki yok (rol: viewer)"}
    status, err, _, _ = _req(
        base, "DELETE", f"/api/jobs/{pending['id']}", cookie=operator_cookie
    )
    assert status == 403 and err == denied_admin
    status, err, _, _ = _req(
        base, "DELETE", f"/api/jobs/{done['id']}", cookie=viewer_cookie
    )
    assert status == 403 and err == denied_viewer
    status, err, _, _ = _req(base, "DELETE", f"/api/jobs/{done['id']}")
    assert status == 401
    status, err, _, _ = _req(
        base, "DELETE", f"/api/jobs/{pending['id']}", cookie=admin_cookie
    )
    assert status == 409
    status, res, _, _ = _req(
        base, "DELETE", f"/api/jobs/{done['id']}", cookie=admin_cookie
    )
    assert status == 200 and res == {"deleted": True, "job_id": done["id"]}
    status, audit, _, _ = _req(
        base, "GET", "/api/audit?action=job.delete", cookie=admin_cookie
    )
    entry = audit["entries"][0]
    assert entry["actor"] == "yonetici" and entry["target"] == f"iş #{done['id']}"

    # Telemetri budama yalnız admin.
    (panel["tmp"] / "runs").mkdir(exist_ok=True)
    prune_body = {"older_than_days": 7, "dry_run": True}
    for cookie, expected in ((operator_cookie, denied_admin), (viewer_cookie, denied_viewer)):
        status, err, _, _ = _req(
            base, "POST", "/api/telemetry/prune", prune_body, cookie=cookie
        )
        assert status == 403 and err == expected
    status, res, _, _ = _req(base, "POST", "/api/telemetry/prune", prune_body, cookie=admin_cookie)
    assert status == 200 and res["dry_run"] is True
    status, err, _, _ = _req(base, "POST", "/api/telemetry/prune", prune_body)
    assert status == 401

    # Parti notu: operator yazabilir, viewer yazamaz.
    bid = created["batch_id"]
    status, res, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/notes", {"notes": "operator notu"},
        cookie=operator_cookie,
    )
    assert status == 200 and res["notes"] == "operator notu"
    status, err, _, _ = _req(
        base, "POST", f"/api/batches/{bid}/notes", {"notes": "viewer notu"},
        cookie=viewer_cookie,
    )
    assert status == 403 and err == denied_viewer
    status, audit, _, _ = _req(
        base, "GET", "/api/audit?action=batch.notes", cookie=operator_cookie
    )
    entry = audit["entries"][0]
    assert entry["actor"] == "operator1" and entry["target"] == bid

    # Yeni uçlar kimliksiz 401.
    for method, path, body in (
        ("GET", "/api/users", None),
        ("POST", "/api/users", {"action": "add", "username": "x", "password": "gecerli-parola",
                                "role": "viewer"}),
        ("GET", "/api/storage", None),
        ("POST", "/api/telemetry/prune", prune_body),
        ("POST", f"/api/batches/{bid}/notes", {"notes": "x"}),
        ("DELETE", f"/api/jobs/{pending['id']}", None),
    ):
        status, err, _, _ = _req(base, method, path, body)
        assert status == 401, (method, path)
