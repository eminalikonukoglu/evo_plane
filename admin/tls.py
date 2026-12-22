"""G16 — TLS sertifika yardımcısı (``admin.tls``): üret, doğrula, bitiş uyarısı.

Kullanım::

    python -m admin.tls gen --out-dir artifacts/w6_tls --days 365 --cn localhost
    python -m admin.tls check --cert artifacts/w6_tls/cert.pem --key artifacts/w6_tls/key.pem

``gen`` sertifikayı ``openssl`` ile üretir (``cert.pem`` + ``key.pem``; SAN: ``CN``,
``localhost``, ``127.0.0.1``). ``openssl`` PATH'te yoksa açık Türkçe hata + çıkış
kodu 2 döner. ``check`` PEM dosyalarının okunabilirliğini, sertifika/anahtar
uyumunu (``ssl.SSLContext.load_cert_chain``) ve sertifikanın bitiş tarihini
denetler; 30 günden az kaldıysa uyarı satırı basar. Yalnız standart kütüphane
kullanılır (``openssl`` yalnız ``gen`` için harici çağrıdır).
"""

from __future__ import annotations

import argparse
import re
import shutil
import ssl
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from admin.auth import package_version

#: Sertifika bitişine kaç günden az kaldığında uyarı verileceği.
WARN_DAYS: float = 30.0
#: ``gen`` çıktı dosya adları.
CERT_FILENAME: str = "cert.pem"
KEY_FILENAME: str = "key.pem"
#: ``--days`` ve ``--cn`` sınırları.
MIN_DAYS: int = 1
MAX_DAYS: int = 3650
_CN_RE = re.compile(r"^[A-Za-z0-9_.*-]{1,64}$")
_PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_MONTHS: dict[str, int] = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


# ------------------------------------------------------------------ sertifika okuma


def _parse_not_after(text: str) -> datetime | None:
    """``ssl._ssl._test_decode_cert`` biçimi (``Dec 22 12:00:00 2027 GMT``) → UTC datetime."""
    parts = str(text or "").split()
    if len(parts) < 4:
        return None
    month = _MONTHS.get(parts[0][:3].lower())
    if month is None:
        return None
    try:
        day = int(parts[1])
        hour, minute, second = (int(piece) for piece in parts[2].split(":"))
        year = int(parts[3])
        return datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except (ValueError, TypeError):
        return None


def decode_cert_not_after(cert_path: str | Path) -> datetime | None:
    """Sertifikanın bitiş zamanını (UTC) çözer; okunamazsa ``None`` döner."""
    target = Path(cert_path)
    decoder = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if decoder is None:  # pragma: no cover — CPython dışı ortam
        return None
    try:
        info = decoder(str(target))
    except (OSError, ValueError, ssl.SSLError):
        return None
    if not isinstance(info, dict):
        return None
    return _parse_not_after(str(info.get("notAfter") or ""))


def days_until_expiry(
    cert_path: str | Path, *, now: datetime | None = None
) -> float | None:
    """Sertifikanın bitişine kalan gün (negatif → süresi dolmuş); çözülemezse ``None``."""
    not_after = decode_cert_not_after(cert_path)
    if not_after is None:
        return None
    reference = datetime.now(tz=UTC) if now is None else now
    return (not_after - reference).total_seconds() / 86400.0


def verify_key_pair(cert_path: str | Path, key_path: str | Path) -> None:
    """Sertifika + anahtarın birlikte yüklenebildiğini doğrular (uyumsuzsa ``ValueError``)."""
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    except (ssl.SSLError, OSError, ValueError) as exc:
        raise ValueError(
            f"sertifika/anahtar yüklenemedi ya da birbiriyle uyuşmuyor: {exc}"
        ) from exc


def _read_pem(path: Path, label: str) -> str:
    if not path.is_file():
        raise ValueError(f"{label} dosyası bulunamadı: {path}")
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ValueError(f"{label} dosyası okunamadı: {path}: {exc}") from exc


def check_cert_pair(cert_path: str | Path, key_path: str | Path) -> dict[str, Any]:
    """Sertifika + anahtar çiftini doğrular → özet sözlüğü (geçersizse ``ValueError``).

    Dönüş: ``{"cert", "key", "not_after", "days_left"}``. PEM başlıkları, anahtar
    uyumu (``verify_key_pair``) ve bitiş tarihi denetlenir.
    """
    cert = Path(cert_path)
    key = Path(key_path)
    cert_text = _read_pem(cert, "sertifika")
    key_text = _read_pem(key, "anahtar")
    if "-----BEGIN CERTIFICATE-----" not in cert_text:
        raise ValueError(f"sertifika PEM biçiminde değil (BEGIN CERTIFICATE yok): {cert}")
    if not _PRIVATE_KEY_RE.search(key_text):
        raise ValueError(f"anahtar PEM biçiminde değil (PRIVATE KEY yok): {key}")
    verify_key_pair(cert, key)
    not_after = decode_cert_not_after(cert)
    if not_after is None:
        raise ValueError(f"sertifika çözümlenemedi (PEM bozuk olabilir): {cert}")
    days_left = (not_after - datetime.now(tz=UTC)).total_seconds() / 86400.0
    return {"cert": str(cert), "key": str(key), "not_after": not_after, "days_left": days_left}


# ------------------------------------------------------------------ sertifika üretme


def generate_certificate(
    out_dir: str | Path, *, days: int = 365, cn: str = "localhost"
) -> dict[str, Any]:
    """``openssl`` ile kendinden imzalı sertifika + anahtar üretir.

    Returns:
        ``{"cert", "key", "days", "cn"}`` yolları.

    Raises:
        ValueError: ``days``/``cn`` geçersiz, ``openssl`` bulunamadı ya da üretim
            başarısız (Türkçe ileti; ``openssl`` yoksa ileti bunu açıkça söyler).
    """
    if isinstance(days, bool) or not isinstance(days, int) or not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"--days {MIN_DAYS}..{MAX_DAYS} arasında tam sayı olmalı")
    if not isinstance(cn, str) or not _CN_RE.fullmatch(cn):
        raise ValueError(
            "--cn 1-64 karakter olmalı; yalnız A-Z, a-z, 0-9, _, ., -, * içerebilir"
        )
    openssl = shutil.which("openssl")
    if not openssl:
        raise ValueError(
            "openssl bulunamadı; sertifika üretmek için OpenSSL kurup PATH'e ekleyin "
            "(ör. Windows: winget install ShiningLight.OpenSSL.Light) ya da mevcut bir "
            "sertifikayı --ssl-cert/--ssl-key ile kullanın"
        )
    directory = Path(out_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"çıktı dizini oluşturulamadı: {directory}: {exc}") from exc
    cert_path = directory / CERT_FILENAME
    key_path = directory / KEY_FILENAME
    base_cmd = [
        openssl,
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(key_path),
        "-out",
        str(cert_path),
        "-days",
        str(days),
        "-subj",
        f"/CN={cn}",
    ]
    san_dns = "localhost" if cn.startswith("*") else cn
    san = f"subjectAltName=DNS:{san_dns},DNS:localhost,IP:127.0.0.1"
    attempts = [base_cmd + ["-addext", san], base_cmd]
    last_error = ""
    for index, command in enumerate(attempts):
        if index > 0:
            for leftover in (cert_path, key_path):
                try:
                    leftover.unlink()
                except OSError:
                    pass
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as exc:
            raise ValueError(f"openssl çalıştırılamadı: {exc}") from exc
        if completed.returncode == 0 and cert_path.is_file() and key_path.is_file():
            return {"cert": str(cert_path), "key": str(key_path), "days": days, "cn": cn}
        last_error = (completed.stderr or completed.stdout or "").strip()
    raise ValueError(f"openssl sertifika üretemedi: {last_error[:300] or 'bilinmeyen hata'}")


# ------------------------------------------------------------------ CLI


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m admin.tls",
        description="TLS sertifika yardımcısı: openssl ile üret (gen) ya da PEM doğrula (check).",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {package_version()}"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("gen", help="kendinden imzalı sertifika + anahtar üret (openssl)")
    gen.add_argument("--out-dir", required=True, help="çıktı dizini (cert.pem + key.pem)")
    gen.add_argument("--days", type=int, default=365, help="geçerlilik (gün; varsayılan 365)")
    gen.add_argument("--cn", default="localhost", help="Common Name (varsayılan localhost)")
    check = sub.add_parser("check", help="sertifika + anahtar PEM dosyalarını doğrula")
    check.add_argument("--cert", required=True, help="sertifika dosyası (PEM)")
    check.add_argument("--key", required=True, help="özel anahtar dosyası (PEM)")
    return parser


def _cmd_gen(args: argparse.Namespace) -> int:
    result = generate_certificate(args.out_dir, days=int(args.days), cn=str(args.cn))
    not_after = decode_cert_not_after(result["cert"])
    expiry = not_after.strftime("%Y-%m-%d") if not_after is not None else "?"
    print(f"Sertifika üretildi: {result['cert']}")
    print(f"Anahtar           : {result['key']}")
    print(f"CN: {result['cn']} · geçerlilik: {result['days']} gün · bitiş: {expiry}")
    print(
        "Panel: python -m admin.server --ssl-cert "
        f"{result['cert']} --ssl-key {result['key']}"
    )
    return 0


def expiry_warning(cert_path: str | Path, *, days_left: float | None = None) -> str | None:
    """Sertifika 30 günden az kaldıysa (ya da dolduysa) Türkçe uyarı satırı döner."""
    remaining = days_until_expiry(cert_path) if days_left is None else days_left
    if remaining is None or remaining >= WARN_DAYS:
        return None
    not_after = decode_cert_not_after(cert_path)
    expiry = not_after.strftime("%Y-%m-%d %H:%M UTC") if not_after is not None else "?"
    if remaining < 0:
        return (
            f"Uyarı: TLS sertifikasının süresi dolmuş ({expiry}); yenilemek için: "
            "python -m admin.tls gen --out-dir <dizin>"
        )
    return (
        f"Uyarı: TLS sertifikası {remaining:.1f} gün içinde doluyor ({expiry}); yenilemek "
        "için: python -m admin.tls gen --out-dir <dizin>"
    )


def _cmd_check(args: argparse.Namespace) -> int:
    info = check_cert_pair(args.cert, args.key)
    not_after: datetime = info["not_after"]
    days_left: float = info["days_left"]
    print(f"Sertifika : {info['cert']}")
    print(f"Anahtar   : {info['key']}")
    print(
        f"Geçerlilik: {not_after.strftime('%Y-%m-%d %H:%M:%S UTC')} "
        f"(kalan: {days_left:.1f} gün)"
    )
    if days_left < WARN_DAYS:
        warning = expiry_warning(args.cert, days_left=days_left)
        if warning:
            print(warning)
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
        if args.command == "gen":
            return _cmd_gen(args)
        if args.command == "check":
            return _cmd_check(args)
    except (ValueError, OSError, ssl.SSLError) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":  # pragma: no cover — CLI girişi
    sys.exit(main())
