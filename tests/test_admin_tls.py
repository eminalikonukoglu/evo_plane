"""G16 — ``admin.tls`` (sertifika üret/doğrula + bitiş uyarısı) testleri."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from admin import tls


def _write_pair(tmp_path: Path) -> tuple[Path, Path]:
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    cert.write_text(
        "-----BEGIN CERTIFICATE-----\nMIIBfake\n-----END CERTIFICATE-----\n", encoding="utf-8"
    )
    key.write_text(
        "-----BEGIN PRIVATE KEY-----\nMIIEfake\n-----END PRIVATE KEY-----\n", encoding="utf-8"
    )
    return cert, key


# ------------------------------------------------------------------ tarih ayrıştırma


def test_parse_not_after_and_decode_errors(tmp_path: Path) -> None:
    """``Dec 22 12:00:00 2027 GMT`` → UTC datetime; bozuk metin/dosya → None."""
    parsed = tls._parse_not_after("Dec 22 12:00:00 2027 GMT")
    assert parsed == datetime(2027, 12, 22, 12, 0, 0, tzinfo=UTC)
    assert tls._parse_not_after("Jun  1 00:00:00 2030 GMT") == datetime(
        2030, 6, 1, 0, 0, 0, tzinfo=UTC
    )
    for bad in ("", "bozuk", "Xxx 1 00:00:00 2030 GMT", "Dec 99 99:99:99 2030 GMT", None):
        assert tls._parse_not_after(bad) is None  # type: ignore[arg-type]

    assert tls.decode_cert_not_after(tmp_path / "yok.pem") is None
    garbage = tmp_path / "bozuk.pem"
    garbage.write_text("bu bir sertifika değil", encoding="utf-8")
    assert tls.decode_cert_not_after(garbage) is None
    assert tls.days_until_expiry(garbage) is None
    assert tls.days_until_expiry(tmp_path / "yok.pem") is None


def test_days_until_expiry_with_fixed_now(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Kalan gün = (bitiş − now) / 86400; bitiş geçmişteyse negatif."""
    import admin.tls as tls_module

    not_after = datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(tls_module, "decode_cert_not_after", lambda _path: not_after)
    reference = datetime(2026, 12, 22, 0, 0, 0, tzinfo=UTC)
    assert tls.days_until_expiry("x.pem", now=reference) == pytest.approx(10.0)
    assert tls.days_until_expiry(
        "x.pem", now=datetime(2027, 1, 2, 0, 0, 0, tzinfo=UTC)
    ) == pytest.approx(-1.0)


def test_expiry_warning_thresholds(monkeypatch: pytest.MonkeyPatch) -> None:
    """30 günden az → uyarı; 30+ → yok; dolmuş → 'süresi dolmuş' iletisi."""
    assert tls.expiry_warning("x.pem", days_left=29.9) is not None
    assert "Uyarı:" in (tls.expiry_warning("x.pem", days_left=29.9) or "")
    assert "doluyor" in (tls.expiry_warning("x.pem", days_left=12.34) or "")
    assert "12.3 gün" in (tls.expiry_warning("x.pem", days_left=12.34) or "")
    assert tls.expiry_warning("x.pem", days_left=30.0) is None
    assert tls.expiry_warning("x.pem", days_left=365.0) is None
    expired = tls.expiry_warning("x.pem", days_left=-0.5)
    assert expired is not None and "süresi dolmuş" in expired
    assert tls.expiry_warning("x.pem", days_left=None) is None


# ------------------------------------------------------------------ check


def test_check_cert_pair_rejects_missing_and_bad_pem(tmp_path: Path) -> None:
    """Eksik dosya / PEM başlığı yok / bozuk içerik → Türkçe ValueError."""
    cert, key = _write_pair(tmp_path)
    with pytest.raises(ValueError, match="sertifika dosyası bulunamadı"):
        tls.check_cert_pair(tmp_path / "yok.pem", key)
    with pytest.raises(ValueError, match="anahtar dosyası bulunamadı"):
        tls.check_cert_pair(cert, tmp_path / "yok.pem")

    plain = tmp_path / "duz.txt"
    plain.write_text("sadece metin", encoding="utf-8")
    with pytest.raises(ValueError, match="sertifika PEM biçiminde değil"):
        tls.check_cert_pair(plain, key)
    with pytest.raises(ValueError, match="anahtar PEM biçiminde değil"):
        tls.check_cert_pair(cert, plain)
    # PEM başlıkları var ama içerik bozuk: ssl yükleyemez → uyuşmuyor/yüklenemedi.
    with pytest.raises(ValueError, match="yüklenemedi|uyuşmuyor"):
        tls.check_cert_pair(cert, key)


def test_check_cli_success_warning_and_no_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """check CLI: geçerli çift 0 + rapor; <30 gün uyarı satırı; >=30 gün uyarı yok."""
    cert, key = _write_pair(tmp_path)
    checked: list[tuple[str, str]] = []
    monkeypatch.setattr(tls, "verify_key_pair", lambda c, k: checked.append((str(c), str(k))))
    now = datetime.now(tz=UTC)

    monkeypatch.setattr(tls, "decode_cert_not_after", lambda _path: now + timedelta(days=400))
    rc = tls.main(["check", "--cert", str(cert), "--key", str(key)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Sertifika :" in out and "Geçerlilik:" in out and "kalan: 400" in out
    assert "Uyarı:" not in out
    assert checked == [(str(cert), str(key))]

    monkeypatch.setattr(tls, "decode_cert_not_after", lambda _path: now + timedelta(days=10))
    rc = tls.main(["check", "--cert", str(cert), "--key", str(key)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Uyarı:" in out and "doluyor" in out and "10.0 gün" in out

    monkeypatch.setattr(tls, "decode_cert_not_after", lambda _path: now - timedelta(days=2))
    rc = tls.main(["check", "--cert", str(cert), "--key", str(key)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Uyarı:" in out and "süresi dolmuş" in out


def test_check_cli_errors_return_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """check CLI: eksik/bozuk dosya → stderr 'Hata:' + çıkış kodu 2."""
    cert, key = _write_pair(tmp_path)
    rc = tls.main(["check", "--cert", str(tmp_path / "yok.pem"), "--key", str(key)])
    assert rc == 2
    assert "Hata:" in capsys.readouterr().err
    rc = tls.main(["check", "--cert", str(cert), "--key", str(key)])
    assert rc == 2
    assert "Hata:" in capsys.readouterr().err


# ------------------------------------------------------------------ gen


class _FakeCompleted:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_generate_requires_openssl_and_validates_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """openssl yoksa açık Türkçe hata + rc 2; days/cn doğrulaması."""
    monkeypatch.setattr(tls.shutil, "which", lambda _name: None)
    out_dir = tmp_path / "tls-out"
    with pytest.raises(ValueError, match="openssl bulunamadı"):
        tls.generate_certificate(out_dir)
    assert not out_dir.exists() or not any(out_dir.iterdir())
    rc = tls.main(["gen", "--out-dir", str(out_dir)])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Hata:" in err and "openssl" in err

    for bad_days in (0, -1, 4000, True):
        with pytest.raises(ValueError, match="--days"):
            tls.generate_certificate(out_dir, days=bad_days)  # type: ignore[arg-type]
    for bad_cn in ("", "a b", "/kotu", "x" * 65):
        with pytest.raises(ValueError, match="--cn"):
            tls.generate_certificate(out_dir, cn=bad_cn)
    rc = tls.main(["gen", "--out-dir", str(out_dir), "--days", "0"])
    assert rc == 2 and "Hata:" in capsys.readouterr().err


def test_generate_certificate_invokes_openssl_and_falls_back_without_addext(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """openssl komutu (kabuk yok) doğru argümanlarla çağrılır; -addext başarısızsa onsuz denenir."""
    monkeypatch.setattr(tls.shutil, "which", lambda name: f"/usr/bin/{name}")
    calls: list[list[str]] = []

    def fake_run_success(command: list[str], **kwargs: Any) -> _FakeCompleted:
        calls.append(list(command))
        assert kwargs.get("check") is False
        assert "shell" not in kwargs
        out_path = Path(command[command.index("-out") + 1])
        key_path = Path(command[command.index("-keyout") + 1])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("-----BEGIN CERTIFICATE-----\nX\n-----END CERTIFICATE-----\n",
                            encoding="utf-8")
        key_path.write_text("-----BEGIN PRIVATE KEY-----\nY\n-----END PRIVATE KEY-----\n",
                            encoding="utf-8")
        return _FakeCompleted(0)

    monkeypatch.setattr(tls.subprocess, "run", fake_run_success)
    out_dir = tmp_path / "sertler"
    result = tls.generate_certificate(out_dir, days=30, cn="panel.local")
    assert result == {
        "cert": str(out_dir / "cert.pem"),
        "key": str(out_dir / "key.pem"),
        "days": 30,
        "cn": "panel.local",
    }
    assert len(calls) == 1
    command = calls[0]
    assert command[0] == "/usr/bin/openssl"
    assert command[1:4] == ["req", "-x509", "-newkey"]
    assert "rsa:2048" in command and "-nodes" in command
    assert command[command.index("-days") + 1] == "30"
    assert command[command.index("-subj") + 1] == "/CN=panel.local"
    addext = command[command.index("-addext") + 1]
    assert "DNS:panel.local" in addext and "DNS:localhost" in addext
    assert "IP:127.0.0.1" in addext

    rc = tls.main(["gen", "--out-dir", str(out_dir), "--days", "30", "--cn", "localhost"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Sertifika üretildi:" in out and str(out_dir / "cert.pem") in out
    assert "--ssl-cert" in out and "--ssl-key" in out

    # -addext desteklemeyen eski openssl: ilk deneme rc=1, ikinci deneme onsuz başarılı.
    attempts: list[list[str]] = []

    def fake_run_fallback(command: list[str], **kwargs: Any) -> _FakeCompleted:
        attempts.append(list(command))
        if "-addext" in command:
            return _FakeCompleted(1, stderr="req: unknown option -addext")
        return fake_run_success(command, **kwargs)

    monkeypatch.setattr(tls.subprocess, "run", fake_run_fallback)
    out_dir2 = tmp_path / "eski-openssl"
    result2 = tls.generate_certificate(out_dir2, days=7, cn="localhost")
    assert result2["cert"] == str(out_dir2 / "cert.pem")
    assert len(attempts) == 2
    assert "-addext" in attempts[0] and "-addext" not in attempts[1]

    # İki deneme de başarısız → Türkçe hata + rc 2.
    error_attempts: list[list[str]] = []

    def fake_run_fail(command: list[str], **kwargs: Any) -> _FakeCompleted:
        error_attempts.append(list(command))
        return _FakeCompleted(1, stderr="sertifika üretilemedi: ayrıntı")

    monkeypatch.setattr(tls.subprocess, "run", fake_run_fail)
    with pytest.raises(ValueError, match="openssl sertifika üretemedi"):
        tls.generate_certificate(tmp_path / "hata", days=7)
    assert len(error_attempts) == 2
    rc = tls.main(["gen", "--out-dir", str(tmp_path / "hata2")])
    assert rc == 2
    assert "Hata:" in capsys.readouterr().err


def test_generate_handles_subprocess_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """openssl çalıştırılamazsa (OSError) Türkçe ValueError."""
    monkeypatch.setattr(tls.shutil, "which", lambda _name: "openssl")

    def fake_run(command: list[str], **kwargs: Any) -> Any:
        raise OSError("exec format error")

    monkeypatch.setattr(tls.subprocess, "run", fake_run)
    with pytest.raises(ValueError, match="openssl çalıştırılamadı"):
        tls.generate_certificate(tmp_path / "x")


def test_tls_cli_help_and_version(capsys: pytest.CaptureFixture[str]) -> None:
    """--help bayrakları içerir; --version sürüm basar; bilinmeyen komut argparse hatası."""
    with pytest.raises(SystemExit) as excinfo:
        tls.main(["--help"])
    assert excinfo.value.code == 0
    help_out = capsys.readouterr().out
    for token in ("gen", "check", "--version"):
        assert token in help_out, token
    with pytest.raises(SystemExit) as excinfo:
        tls.main(["gen", "--help"])
    assert excinfo.value.code == 0
    gen_help = capsys.readouterr().out
    for token in ("--out-dir", "--days", "--cn"):
        assert token in gen_help, token
    with pytest.raises(SystemExit) as excinfo:
        tls.main(["check", "--help"])
    assert excinfo.value.code == 0
    check_help = capsys.readouterr().out
    for token in ("--cert", "--key"):
        assert token in check_help, token
    with pytest.raises(SystemExit) as excinfo:
        tls.main(["--version"])
    assert excinfo.value.code == 0
    assert "admin.tls" in capsys.readouterr().out
    with pytest.raises(SystemExit) as excinfo:
        tls.main(["gen"])  # --out-dir zorunlu
    assert excinfo.value.code == 2
    capsys.readouterr()
