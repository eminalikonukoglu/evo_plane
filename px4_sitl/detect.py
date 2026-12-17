"""A6 — PX4 SITL ortam algılama (plan.md §10 risk 1, §14.1).

Windows ana makinede WSL2 katmanının kullanılabilirliğini algılayan yardımcı
modül. Plan.md §10 risk 1 gereği PX4 SITL Windows'ta doğrudan çalışmazsa
Tier-2 süreçleri WSL2 içinde koşar; orkestratör (A1) Windows Python'da kalmaya
devam eder. Bu modül o kararı vermek için gereken en küçük arayüzü sağlar:
``detect_wsl`` (katman mevcut mu?) ve ``wsl_distro_list`` (hangi dağıtımlar
kurulu?). Algılama asla istisna fırlatmaz; her hata "yok" sayılır.

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir.
Yalnızca standart kütüphane kullanılır (os, subprocess).
"""

from __future__ import annotations

import os
import subprocess

__all__ = ["detect_wsl", "wsl_distro_list"]

_WSL_TIMEOUT_S = 15.0


def detect_wsl() -> bool:
    """WSL2 katmanının mevcudiyetini algılar (plan.md §10 risk 1).

    Kurallar:

    * Windows (``os.name == "nt"``): ``%SystemRoot%\\System32\\wsl.exe``
      dosyası varsa ``True`` (``SystemRoot`` yoksa varsayılan ``C:\\Windows``).
    * Linux: ``/proc/version`` içeriğinde "microsoft" geçiyorsa (büyük/küçük
      harf duyarsız) ``True`` — Python zaten WSL içinde koşuyordur.
    * Diğer tüm durumlar ve herhangi bir istisna: ``False``.

    Returns:
        WSL katmanı algılandıysa ``True``, aksi halde ``False``.
    """
    try:
        if os.name == "nt":
            system_root = os.environ.get("SystemRoot", r"C:\Windows")
            wsl_exe = os.path.join(system_root, "System32", "wsl.exe")
            return os.path.isfile(wsl_exe)
        with open("/proc/version", encoding="utf-8", errors="replace") as handle:
            return "microsoft" in handle.read().lower()
    except OSError:
        return False


def wsl_distro_list() -> list[str]:
    """Kurulu WSL dağıtımlarının adlarını döndürür (``wsl.exe -l -q``).

    ``detect_wsl()`` ``False`` döndürürse hiç subprocess çağrılmadan boş
    liste verilir. Aksi halde ``wsl.exe -l -q`` çalıştırılır; çıktı
    utf-16/latin-1 toleransıyla kod çözülüp temiz satır listesine çevrilir.
    subprocess herhangi bir nedenle başarısız olursa (wsl.exe bulunamadı,
    zaman aşımı, sıfırdan farklı çıkış kodu — ör. hiç dağıtım kurulu değilse)
    boş liste döndürülür; çağıran taraf asla istisna almaz.

    Returns:
        Dağıtım adları (örn. ``["Ubuntu-22.04", "Debian"]``); yoksa boş liste.
    """
    if not detect_wsl():
        return []
    try:
        completed = subprocess.run(
            ["wsl.exe", "-l", "-q"],
            capture_output=True,
            check=True,
            timeout=_WSL_TIMEOUT_S,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return _decode_wsl_lines(completed.stdout)


def _decode_wsl_lines(raw: bytes) -> list[str]:
    """wsl.exe çıktısını kod çözüp temiz satır listesine çevirir.

    ``wsl.exe`` Windows'ta varsayılan olarak UTF-16 (BOM'lu) çıktı üretir;
    bazı boru hattı senaryolarında ise BOM'suz UTF-16LE ya da düz (latin-1
    ile kayıpsız çözülebilir) baytlar gelebilir. Sırayla BOM'a, NUL bayt
    varlığına, sonra düz metne bakılır; kalan NUL'lar temizlenir.

    Args:
        raw: ``wsl.exe -l -q`` komutunun ham standart çıktısı.

    Returns:
        Boş olmayan, baştan/sondan temizlenmiş satırlar.
    """
    text: str
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    elif b"\x00" in raw:
        # BOM'suz UTF-16LE: ASCII dağıtım adlarında her ikinci bayt NUL'dur.
        text = raw.decode("utf-16-le", errors="replace")
    else:
        text = raw.decode("latin-1", errors="replace")
    cleaned = text.replace("\x00", "")
    return [line.strip() for line in cleaned.splitlines() if line.strip()]
