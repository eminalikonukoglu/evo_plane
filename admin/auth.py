"""W6.3 — Yönetim paneli kullanıcı, parola ve oturum çerezi yardımcıları.

Yalnız standart kütüphane kullanılır. Kullanıcılar tek bir JSON dosyasında tutulur::

    {
      "version": 1,
      "session_secret": "<64 altıgen karakter = 32 bayt>",
      "users": [
        {
          "username": "ayse",
          "role": "admin" | "operator" | "viewer",
          "salt": "<32 altıgen karakter = 16 bayt>",
          "hash": "<64 altıgen karakter = PBKDF2-HMAC-SHA256>",
          "iterations": 200000,
          "created_at": 1730000000.0
        }
      ]
    }

Parolalar PBKDF2-HMAC-SHA256 ile tuzlanır; oturum çerezi imzalı bir belirteçtir
(``base64url(JSON) + "." + HMAC-SHA256``). Oturum durumu sunucuda saklanmaz:
çerez istemcide taşınır, ``POST /api/logout`` yalnız tarayıcıdaki çerezi siler.

CLI::

    python -m admin.auth add-user --file artifacts/w6_admin/users.json \\
        --user ayse --role admin
    python -m admin.auth list-users --file artifacts/w6_admin/users.json [--with-last-login]
    python -m admin.auth set-role --file artifacts/w6_admin/users.json --user ayse --role operator
    python -m admin.auth set-password --file artifacts/w6_admin/users.json --user ayse --password-stdin
    python -m admin.auth rotate-secret --file artifacts/w6_admin/users.json
    python -m admin.auth remove-user --file artifacts/w6_admin/users.json --user ayse

``--file`` verilmezse ``EVO_USERS_FILE`` ortam değişkeni ya da
``artifacts/w6_admin/users.json`` kullanılır. Parola politikası: en az
``MIN_PASSWORD_LENGTH`` (8) karakter. ``--password`` geriye uyum için kalır;
``--password-stdin`` (borudan/ortamdan) parolayı komut geçmişine yazmamak için önerilir.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import getpass
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import time
from datetime import UTC, datetime
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

#: Kullanıcı dosyası şema sürümü.
USERS_VERSION: int = 1
#: Geçerli roller (yetki sırası ``ROLE_ORDER`` ile aynı değildir; sıra ayrı tutulur).
ROLES: tuple[str, ...] = ("admin", "operator", "viewer")
#: Rol yetki sırası: küçük değer daha az yetki.
ROLE_ORDER: dict[str, int] = {"viewer": 0, "operator": 1, "admin": 2}
#: Oturum çerezinin adı.
SESSION_COOKIE: str = "evo_admin_session"
#: PBKDF2 varsayılan iterasyon sayısı.
DEFAULT_ITERATIONS: int = 200_000
#: PBKDF2 iterasyon üst sınırı (dosyadan gelen aşırı değer girişi kilitlemesin).
MAX_ITERATIONS: int = 5_000_000
#: Parola en az uzunluğu (karakter).
MIN_PASSWORD_LENGTH: int = 8
#: Varsayılan kullanıcı dosyası (``EVO_USERS_FILE`` yoksa).
DEFAULT_USERS_FILE: str = "artifacts/w6_admin/users.json"
#: Varsayılan kuyruk dosyası (``list-users --with-last-login`` için; ``EVO_QUEUE`` yoksa).
DEFAULT_QUEUE_FILE: str = "artifacts/w6_queue/queue.sqlite3"
#: Kullanıcı adı kuralı: 1-40 karakter; harf, rakam, ``_``, ``.``, ``-``.
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
#: Denetim kaydındaki son giriş zamanı sorgusunun sınırı (``--with-last-login``).
LAST_LOGIN_ACTION: str = "auth.login"
_SALT_HEX = re.compile(r"^[0-9a-fA-F]{32}$")
_HASH_HEX = re.compile(r"^[0-9a-fA-F]{64}$")
_SECRET_HEX = re.compile(r"^[0-9a-fA-F]{64}$")
#: Kullanıcı bulunamadığında zamanlama farkını azaltmak için kullanılan sahte değerler.
_DUMMY_SALT = bytes(16)
_DUMMY_ITERATIONS = DEFAULT_ITERATIONS
_DUMMY_HASH = bytes(32)


# ------------------------------------------------------------------ doğrulama


def _validate_username(username: Any) -> str:
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
        raise ValueError(
            "kullanıcı adı 1-40 karakter olmalı; yalnız A-Z, a-z, 0-9, _, ., - içerebilir"
        )
    return username


def _validate_password(password: Any) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"parola en az {MIN_PASSWORD_LENGTH} karakter olmalı")
    try:
        password.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("parola UTF-8 ile kodlanamıyor") from exc
    return password


def password_policy_text() -> str:
    """Parola politikasının kısa Türkçe açıklaması (CLI/API iletileri için)."""
    return f"parola en az {MIN_PASSWORD_LENGTH} karakter olmalı"


def _validate_role(role: Any) -> str:
    if not isinstance(role, str) or role not in ROLES:
        raise ValueError(f"geçersiz rol: {role!r} (geçerli: {', '.join(ROLES)})")
    return role


def _validate_iterations(iterations: Any) -> int:
    if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 1:
        raise ValueError("iterations pozitif tam sayı olmalı")
    if iterations > MAX_ITERATIONS:
        raise ValueError(f"iterations en çok {MAX_ITERATIONS} olabilir")
    return iterations


def _validate_timestamp(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} sayı olmalı")  # noqa: TRY004 — sözleşme: doğrulama hatası ValueError
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} sonlu bir sayı olmalı")
    return number


def _secret_bytes(secret_hex: Any) -> bytes:
    if not isinstance(secret_hex, str) or not _SECRET_HEX.fullmatch(secret_hex):
        raise ValueError("session_secret 32 bayt (64 altıgen karakter) olmalı")
    return bytes.fromhex(secret_hex)


def _validate_users_data(data: Any) -> None:
    """Kullanıcı dosyası içeriğini doğrular; bozuksa açık ``ValueError`` fırlatır."""
    if not isinstance(data, dict):
        raise ValueError(  # noqa: TRY004 — bozuk dosya içeriği tek tip ValueError ile bildirilir
            "kullanıcı dosyası bozuk: kök nesne (JSON object) olmalı"
        )
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version != USERS_VERSION:
        raise ValueError(f"kullanıcı dosyası bozuk: version {USERS_VERSION} (tam sayı) olmalı")
    try:
        _secret_bytes(data.get("session_secret"))
    except ValueError as exc:
        raise ValueError(f"kullanıcı dosyası bozuk: {exc}") from exc
    users = data.get("users")
    if not isinstance(users, list):
        raise ValueError(  # noqa: TRY004 — bozuk dosya içeriği tek tip ValueError ile bildirilir
            "kullanıcı dosyası bozuk: users listesi olmalı"
        )
    seen: set[str] = set()
    for index, user in enumerate(users):
        if not isinstance(user, dict):
            raise ValueError(  # noqa: TRY004 — bozuk dosya içeriği tek tip ValueError ile bildirilir
                f"kullanıcı dosyası bozuk: users[{index}] nesne olmalı"
            )
        username = user.get("username")
        if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
            raise ValueError(f"kullanıcı dosyası bozuk: users[{index}].username geçersiz")
        if username in seen:
            raise ValueError(f"kullanıcı dosyası bozuk: yinelenen kullanıcı adı: {username}")
        seen.add(username)
        if user.get("role") not in ROLES:
            raise ValueError(f"kullanıcı dosyası bozuk: {username} için rol geçersiz")
        salt = user.get("salt")
        if not isinstance(salt, str) or not _SALT_HEX.fullmatch(salt):
            raise ValueError(f"kullanıcı dosyası bozuk: {username} için salt 16 bayt hex olmalı")
        digest = user.get("hash")
        if not isinstance(digest, str) or not _HASH_HEX.fullmatch(digest):
            raise ValueError(f"kullanıcı dosyası bozuk: {username} için hash 32 bayt hex olmalı")
        try:
            _validate_iterations(user.get("iterations"))
            _validate_timestamp(user.get("created_at"), f"{username}.created_at")
        except ValueError as exc:
            raise ValueError(f"kullanıcı dosyası bozuk: {exc}") from exc


def _public_user(record: dict[str, Any]) -> dict[str, Any]:
    """Kullanıcı kaydından hash/salt içermeyen genel görünümü çıkarır."""
    return {
        "username": record["username"],
        "role": record["role"],
        "iterations": record["iterations"],
        "created_at": record["created_at"],
    }


def _hash_password(password: str, salt_hex: str, iterations: int) -> str:
    raw = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
    )
    return raw.hex()


def _dummy_pbkdf2(password: str) -> None:
    """Olmayan kullanıcı için de PBKDF2 çalıştırır (kaba zamanlama farkını azaltır)."""
    try:
        raw = password.encode("utf-8")
    except UnicodeEncodeError:
        raw = b"x"
    candidate = hashlib.pbkdf2_hmac("sha256", raw, _DUMMY_SALT, _DUMMY_ITERATIONS)
    hmac.compare_digest(candidate, _DUMMY_HASH)


# ------------------------------------------------------------------ kullanıcı dosyası


def load_users_file(path: str | Path) -> dict[str, Any]:
    """Kullanıcı dosyasını okur ve doğrular.

    Dosya yoksa ``FileNotFoundError``, içerik bozuksa Türkçe iletili ``ValueError``
    fırlatır. Geçerliyse dosyadaki sözlüğü döndürür.
    """
    target = Path(path)
    try:
        text = target.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"kullanıcı dosyası bulunamadı: {target}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"kullanıcı dosyası bozuk (UTF-8 değil): {target}") from exc
    except OSError as exc:
        raise ValueError(f"kullanıcı dosyası okunamadı: {target}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"kullanıcı dosyası bozuk (geçersiz JSON): {target}: {exc.msg} (satır {exc.lineno})"
        ) from exc
    except (RecursionError, MemoryError) as exc:
        raise ValueError(f"kullanıcı dosyası bozuk (iç içe geçmiş JSON): {target}") from exc
    _validate_users_data(data)
    return data


def save_users_file(path: str | Path, data: dict[str, Any]) -> None:
    """Kullanıcı dosyasını doğrulayıp atomik olarak yazar (geçici dosya + replace)."""
    target = Path(path)
    _validate_users_data(data)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def add_user(
    path: str | Path,
    username: str,
    password: str,
    role: str,
    *,
    iterations: int = DEFAULT_ITERATIONS,
    now: float | None = None,
) -> dict[str, Any]:
    """Yeni kullanıcı ekler; dosya yoksa ``session_secret`` ile birlikte oluşturur.

    Dönüş: hash/salt içermeyen kullanıcı sözlüğü (``username``, ``role``,
    ``iterations``, ``created_at``). Kullanıcı zaten varsa ``ValueError``.
    """
    username = _validate_username(username)
    password = _validate_password(password)
    role = _validate_role(role)
    iterations = _validate_iterations(iterations)
    created_at = time.time() if now is None else _validate_timestamp(now, "now")

    target = Path(path)
    try:
        data = load_users_file(target)
    except FileNotFoundError:
        data = {
            "version": USERS_VERSION,
            "session_secret": secrets.token_hex(32),
            "users": [],
        }
    if any(item.get("username") == username for item in data["users"]):
        raise ValueError(f"kullanıcı zaten var: {username}")
    salt = secrets.token_hex(16)
    record: dict[str, Any] = {
        "username": username,
        "role": role,
        "salt": salt,
        "hash": _hash_password(password, salt, iterations),
        "iterations": iterations,
        "created_at": created_at,
    }
    data["users"].append(record)
    save_users_file(target, data)
    return _public_user(record)


def remove_user(path: str | Path, username: str) -> bool:
    """Kullanıcıyı siler; bulunduysa ``True``, yoksa ``False`` (dosya yoksa hata)."""
    data = load_users_file(path)
    remaining = [item for item in data["users"] if item.get("username") != username]
    if len(remaining) == len(data["users"]):
        return False
    data["users"] = remaining
    save_users_file(path, data)
    return True


def set_user_role(path: str | Path, username: str, role: str) -> bool:
    """Kullanıcının rolünü değiştirir; bulunduysa ``True``, yoksa ``False``."""
    role = _validate_role(role)
    data = load_users_file(path)
    for item in data["users"]:
        if item.get("username") == username:
            if item.get("role") != role:
                item["role"] = role
                save_users_file(path, data)
            return True
    return False


def set_password(
    path: str | Path,
    username: str,
    password: str,
    *,
    iterations: int | None = None,
) -> bool:
    """Kullanıcının parolasını yeni rastgele tuzla değiştirir; bulunduysa ``True``.

    Args:
        path: Kullanıcı JSON dosyası.
        username: Kullanıcı adı.
        password: Yeni parola (``MIN_PASSWORD_LENGTH`` en az).
        iterations: Yeni PBKDF2 iterasyonu (``None`` → kayıttaki mevcut değer korunur).

    Not: Oturum çerezi ``session_secret`` ile imzalandığından parola değişimi
    mevcut oturumları tek başına düşürmez; tüm oturumları hemen geçersiz kılmak
    için ``rotate_secret(path)`` çağırın.
    """
    new_password = _validate_password(password)
    chosen_iterations = None if iterations is None else _validate_iterations(iterations)
    data = load_users_file(path)
    record = next((item for item in data["users"] if item.get("username") == username), None)
    if record is None:
        return False
    effective = (
        int(record["iterations"]) if chosen_iterations is None else int(chosen_iterations)
    )
    salt = secrets.token_hex(16)
    record["salt"] = salt
    record["hash"] = _hash_password(new_password, salt, effective)
    record["iterations"] = effective
    save_users_file(path, data)
    return True


def rotate_secret(path: str | Path) -> str:
    """``session_secret`` için yeni 32 baytlık rastgele sır üretir ve dosyaya yazar.

    Eski sırla imzalanmış tüm oturum çerezleri anında geçersiz olur (kullanıcılar
    ve parolalar değişmez). Dönüş: yeni sır (64 altıgen karakter).
    """
    data = load_users_file(path)
    old_secret = str(data["session_secret"])
    new_secret = secrets.token_hex(32)
    while new_secret == old_secret:  # pragma: no cover — 2^-256 olasılık
        new_secret = secrets.token_hex(32)
    data["session_secret"] = new_secret
    save_users_file(path, data)
    return new_secret


def list_users(path: str | Path) -> list[dict[str, Any]]:
    """Kullanıcıları hash/salt olmadan listeler (``username``, ``role``, ``iterations``, ``created_at``)."""
    data = load_users_file(path)
    return [_public_user(item) for item in data["users"]]


def last_login_times(queue_path: str | Path) -> dict[str, float]:
    """Kuyruk denetim kaydından kullanıcı başına son başarılı giriş zamanı.

    ``audit`` tablosundaki ``action = 'auth.login'`` kayıtlarının ``actor``
    başına en büyük ``at`` değerini döndürür. Kuyruk dosyası yoksa, tablo yoksa
    ya da dosya okunamıyorsa boş sözlük döner (hata fırlatmaz).
    """
    target = Path(queue_path)
    if not target.is_file():
        return {}
    uri = target.resolve().as_uri() + "?mode=ro"
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=1.0)
        rows = connection.execute(
            "SELECT actor, MAX(at) FROM audit WHERE action = ? GROUP BY actor",
            (LAST_LOGIN_ACTION,),
        ).fetchall()
    except (sqlite3.Error, OSError, ValueError):
        return {}
    finally:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:  # pragma: no cover — kapanış hatası yok sayılır
                pass
    result: dict[str, float] = {}
    for actor, last_at in rows:
        try:
            result[str(actor)] = float(last_at)
        except (TypeError, ValueError):  # pragma: no cover — bozuk satır atlanır
            continue
    return result


def default_users_file() -> str:
    """Varsayılan kullanıcı dosyası: ``EVO_USERS_FILE`` ortam değişkeni ya da sabit yol."""
    value = os.environ.get("EVO_USERS_FILE", "").strip()
    return value or DEFAULT_USERS_FILE


def default_queue_file() -> str:
    """Varsayılan kuyruk dosyası: ``EVO_QUEUE`` ortam değişkeni ya da sabit yol."""
    value = os.environ.get("EVO_QUEUE", "").strip()
    return value or DEFAULT_QUEUE_FILE


def package_version() -> str:
    """Kurulu ``evo-plane`` sürümü (``importlib.metadata``; bulunamazsa ``0.0.0``)."""
    try:
        return importlib_metadata.version("evo-plane")
    except importlib_metadata.PackageNotFoundError:  # pragma: no cover — kurulum dışı
        return "0.0.0"


def verify_credentials(path: str | Path, username: str, password: str) -> str | None:
    """Kullanıcı adı + parolayı doğrular; başarılıysa rolü, değilse ``None`` döner.

    Parola karşılaştırması PBKDF2 çıktısı üzerinde ``hmac.compare_digest`` ile
    sabit zamanlıdır. Kullanıcı bulunamazsa da sahte bir PBKDF2 çalıştırılır.
    """
    if not isinstance(username, str) or not isinstance(password, str):
        _dummy_pbkdf2("")
        return None
    data = load_users_file(path)
    record = next((item for item in data["users"] if item["username"] == username), None)
    if record is None:
        _dummy_pbkdf2(password)
        return None
    try:
        salt = bytes.fromhex(record["salt"])
        expected = bytes.fromhex(record["hash"])
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(record["iterations"])
        )
    except (ValueError, UnicodeEncodeError):
        return None
    if hmac.compare_digest(candidate, expected):
        return str(record["role"])
    return None


# ------------------------------------------------------------------ roller


def role_allows(role: str, need: str) -> bool:
    """``role`` en az ``need`` yetkisinde mi? Bilinmeyen rol/yetki → ``False``."""
    have = ROLE_ORDER.get(role)
    wanted = ROLE_ORDER.get(need)
    if have is None or wanted is None:
        return False
    return have >= wanted


# ------------------------------------------------------------------ oturum çerezi


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.b64decode(text + padding, altchars=b"-_", validate=True)


def _session_signature(key: bytes, body: str) -> bytes:
    return hmac.new(key, body.encode("ascii"), hashlib.sha256).digest()


def make_session_cookie(
    secret_hex: str,
    username: str,
    role: str,
    *,
    hours: float = 12.0,
    now: float | None = None,
) -> str:
    """İmzalı oturum çerezi değeri üretir: ``base64url(payload).base64url(imza)``.

    Payload: ``{"u": kullanıcı, "r": rol, "exp": son kullanma (unix sn)}``.
    """
    key = _secret_bytes(secret_hex)
    username = _validate_username(username)
    role = _validate_role(role)
    hours_f = _validate_timestamp(hours, "hours")
    if hours_f < 0:
        raise ValueError("hours negatif olamaz")
    base = time.time() if now is None else _validate_timestamp(now, "now")
    payload = {"u": username, "r": role, "exp": base + hours_f * 3600.0}
    raw = json.dumps(
        payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    body = _b64url_encode(raw)
    return body + "." + _b64url_encode(_session_signature(key, body))


def read_session_cookie(
    secret_hex: str,
    cookie_value: str,
    *,
    now: float | None = None,
    include_exp: bool = False,
) -> dict[str, Any] | None:
    """Oturum çerezini doğrular → ``{"username", "role"}``; geçersizse ``None``.

    ``include_exp=True`` ise sonuçta çerezdeki son kullanma zamanı (unix sn)
    ``"exp"`` anahtarıyla da döner (``/api/me.expires_at`` için).
    """
    key = _secret_bytes(secret_hex)
    if not isinstance(cookie_value, str):
        return None
    value = cookie_value.strip()
    parts = value.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    body, signature_text = parts
    try:
        signature = _b64url_decode(signature_text)
        expected = _session_signature(key, body)
    except (ValueError, binascii.Error, UnicodeEncodeError):
        return None
    if len(signature) != len(expected) or not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(_b64url_decode(body).decode("utf-8"))
    except (ValueError, binascii.Error, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    username = payload.get("u")
    role = payload.get("r")
    exp = payload.get("exp")
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
        return None
    if not isinstance(role, str) or role not in ROLES:
        return None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    exp_f = float(exp)
    if not math.isfinite(exp_f):
        return None
    base = time.time() if now is None else _validate_timestamp(now, "now")
    if exp_f <= base:
        return None
    result: dict[str, Any] = {"username": username, "role": role}
    if include_exp:
        result["exp"] = exp_f
    return result


def cookie_header(
    name: str, value: str, *, max_age_s: int, secure: bool = False
) -> str:
    """``Set-Cookie`` başlık değerini üretir (HttpOnly, SameSite=Strict, Path=/)."""
    cookie_name = str(name).strip()
    if not cookie_name or any(ch in cookie_name for ch in "=; \t\r\n"):
        raise ValueError("çerez adı geçersiz")
    cookie_value = str(value)
    if any(ch in cookie_value for ch in ";\r\n"):
        raise ValueError("çerez değeri geçersiz")
    max_age = int(max_age_s)
    if max_age < 0:
        raise ValueError("max_age_s negatif olamaz")
    parts = [
        f"{cookie_name}={cookie_value}",
        "HttpOnly",
        "SameSite=Strict",
        "Path=/",
        f"Max-Age={max_age}",
    ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def get_cookie(headers: dict[str, str] | None, name: str = SESSION_COOKIE) -> str | None:
    """İstek başlıklarındaki ``Cookie`` satırından adlandırılmış çerezi çıkarır."""
    for key, raw in (headers or {}).items():
        if str(key).lower() != "cookie":
            continue
        for piece in str(raw or "").split(";"):
            if "=" not in piece:
                continue
            cookie_name, cookie_value = piece.split("=", 1)
            if cookie_name.strip() == name:
                candidate = cookie_value.strip()
                if len(candidate) >= 2 and candidate[0] == '"' and candidate[-1] == '"':
                    candidate = candidate[1:-1]
                return candidate
    return None


# ------------------------------------------------------------------ CLI


def _format_created(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts), tz=UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (OverflowError, OSError, ValueError):
        return str(ts)


def _build_parser() -> argparse.ArgumentParser:
    file_help = (
        "kullanıcı JSON dosyası (varsayılan: EVO_USERS_FILE ortam değişkeni ya da "
        f"{DEFAULT_USERS_FILE})"
    )
    parser = argparse.ArgumentParser(
        prog="python -m admin.auth",
        description="W6.3 yönetim paneli kullanıcı dosyası yönetimi (parolalar PBKDF2 ile saklanır).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {package_version()}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add-user", help="kullanıcı ekle (dosya yoksa oluşturulur)")
    add.add_argument("--file", default=default_users_file(), help=file_help)
    add.add_argument("--user", required=True, help="kullanıcı adı ([A-Za-z0-9_.-]{1,40})")
    add.add_argument("--role", required=True, choices=ROLES, help="rol")
    add_password_source(add)
    add.add_argument(
        "--iterations",
        type=int,
        default=DEFAULT_ITERATIONS,
        help=f"PBKDF2 iterasyon sayısı (varsayılan {DEFAULT_ITERATIONS})",
    )

    listing = sub.add_parser("list-users", help="kullanıcıları listele (hash/salt gösterilmez)")
    listing.add_argument("--file", default=default_users_file(), help=file_help)
    listing.add_argument(
        "--with-last-login",
        action="store_true",
        help="denetim kaydından (auth.login) son giriş zamanını da göster",
    )
    listing.add_argument(
        "--queue",
        default=default_queue_file(),
        help=(
            "son giriş için okunacak kuyruk SQLite dosyası "
            f"(varsayılan: EVO_QUEUE ortam değişkeni ya da {DEFAULT_QUEUE_FILE})"
        ),
    )

    remove = sub.add_parser("remove-user", help="kullanıcıyı sil")
    remove.add_argument("--file", default=default_users_file(), help=file_help)
    remove.add_argument("--user", required=True, help="kullanıcı adı")

    set_role = sub.add_parser("set-role", help="kullanıcının rolünü değiştir")
    set_role.add_argument("--file", default=default_users_file(), help=file_help)
    set_role.add_argument("--user", required=True, help="kullanıcı adı")
    set_role.add_argument("--role", required=True, choices=ROLES, help="yeni rol")

    set_password_parser = sub.add_parser("set-password", help="kullanıcının parolasını değiştir")
    set_password_parser.add_argument("--file", default=default_users_file(), help=file_help)
    set_password_parser.add_argument("--user", required=True, help="kullanıcı adı")
    add_password_source(set_password_parser)
    set_password_parser.add_argument(
        "--iterations",
        type=int,
        default=None,
        help="yeni PBKDF2 iterasyon sayısı (verilmezse kayıttaki değer korunur)",
    )

    rotate = sub.add_parser(
        "rotate-secret",
        help="session_secret'ı yenile (eski tüm oturum çerezleri anında geçersiz olur)",
    )
    rotate.add_argument("--file", default=default_users_file(), help=file_help)
    return parser


def add_password_source(parser: argparse.ArgumentParser) -> None:
    """``--password`` (geriye uyum) ile ``--password-stdin`` (önerilen) seçeneklerini ekler."""
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--password",
        default=None,
        help="parola (komut geçmişine düşer; geriye uyum için; --password-stdin önerilir)",
    )
    group.add_argument(
        "--password-stdin",
        action="store_true",
        help="parolayı standart girdiden oku (komut geçmişine yazmaz; önerilen)",
    )


def _resolve_password(args: argparse.Namespace) -> str:
    """``--password`` / ``--password-stdin`` / iki kez getpass ile parolayı okur."""
    if getattr(args, "password", None) is not None:
        return str(args.password)
    if getattr(args, "password_stdin", False):
        line = sys.stdin.readline()
        if line == "":
            raise ValueError("--password-stdin: standart girdiden parola okunamadı")
        return line.rstrip("\r\n")
    first = getpass.getpass("Parola: ")
    second = getpass.getpass("Parola (tekrar): ")
    if first != second:
        raise ValueError("parolalar eşleşmiyor")
    return first


def _cmd_add_user(args: argparse.Namespace) -> int:
    password = _resolve_password(args)
    user = add_user(
        args.file, args.user, password, args.role, iterations=int(args.iterations)
    )
    print(
        f"Kullanıcı eklendi: {user['username']} "
        f"(rol: {user['role']}, iterasyon: {user['iterations']})"
    )
    return 0


def _cmd_list_users(args: argparse.Namespace) -> int:
    users = list_users(args.file)
    if not users:
        print("Kayıtlı kullanıcı yok.")
        return 0
    last_logins = last_login_times(args.queue) if args.with_last_login else {}
    header: list[str] = ["KULLANICI", "ROL", "ITERASYON", "OLUŞTURMA"]
    if args.with_last_login:
        header.append("SON GİRİŞ")
    rows: list[list[str]] = [header]
    for user in users:
        row = [
            str(user["username"]),
            str(user["role"]),
            str(user["iterations"]),
            _format_created(user["created_at"]),
        ]
        if args.with_last_login:
            last_at = last_logins.get(str(user["username"]))
            row.append(_format_created(last_at) if last_at is not None else "-")
        rows.append(row)
    column_count = len(header)
    widths = [max(len(row[i]) for row in rows) for i in range(column_count)]
    for row in rows:
        cells = [row[i].ljust(widths[i]) for i in range(column_count)]
        print("  ".join(cells).rstrip())
    return 0


def _cmd_remove_user(args: argparse.Namespace) -> int:
    if not remove_user(args.file, args.user):
        print(f"Hata: kullanıcı bulunamadı: {args.user}", file=sys.stderr)
        return 2
    print(f"Kullanıcı silindi: {args.user}")
    return 0


def _cmd_set_role(args: argparse.Namespace) -> int:
    if not set_user_role(args.file, args.user, args.role):
        print(f"Hata: kullanıcı bulunamadı: {args.user}", file=sys.stderr)
        return 2
    print(f"Rol güncellendi: {args.user} → {args.role}")
    return 0


def _cmd_set_password(args: argparse.Namespace) -> int:
    password = _resolve_password(args)
    iterations = None if args.iterations is None else int(args.iterations)
    if not set_password(args.file, args.user, password, iterations=iterations):
        print(f"Hata: kullanıcı bulunamadı: {args.user}", file=sys.stderr)
        return 2
    updated = next(
        (item for item in list_users(args.file) if item["username"] == args.user), None
    )
    suffix = f" (iterasyon: {updated['iterations']})" if updated is not None else ""
    print(f"Parola güncellendi: {args.user}{suffix}")
    return 0


def _cmd_rotate_secret(args: argparse.Namespace) -> int:
    rotate_secret(args.file)
    print("Oturum sırrı yenilendi; eski tüm oturum çerezleri geçersiz.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI girişi; başarıda 0, hatalı işlem/doğrulamada 2 döner."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "add-user":
            return _cmd_add_user(args)
        if args.command == "list-users":
            return _cmd_list_users(args)
        if args.command == "remove-user":
            return _cmd_remove_user(args)
        if args.command == "set-role":
            return _cmd_set_role(args)
        if args.command == "set-password":
            return _cmd_set_password(args)
        if args.command == "rotate-secret":
            return _cmd_rotate_secret(args)
    except (ValueError, OSError, sqlite3.Error, OverflowError) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
