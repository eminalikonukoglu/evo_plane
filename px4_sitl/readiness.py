"""A6 — Tier-2 PX4 SITL derin hazırlık taraması (plan.md §2 kararlar 11–13/26, §10 risk 1).

Faz 1 köprü hazırlığının tespit katmanı (docs/jet_model_scan.md §5 madde 3:
PX4 köprü haritası öncesi ortam dürüstlüğü). ``detect.py``'nin ince arayüzü
(``detect_wsl`` / ``wsl_distro_list``) burada derinleştirilir:

* WSL dağıtım tablosu (ad/durum/sürüm — ``wsl.exe -l -v``, UTF-16 toleranslı),
* WSL içinde PX4-Autopilot kaynak ağacı ve derlenmiş SITL ikilisi denetimi,
* derleme araç zinciri (``make``/``cmake``/``gcc``) ve micro-XRCE-DDS ajanı,
* RAM / çekirdek sayısı (yalnız stdlib: ``os.cpu_count`` + WSL ``free -g``),
* 14540/14550/14560 UDP port çakışması ön taraması (yalnız plansal bilgi).

Kesin kural: bu modül **hiçbir şey kurmaz, hiçbir şey değiştirmez** — yalnızca
salt-okunur sorgular çalıştırır ve ``setup_plan`` ile SIRALI kurulum adım
metni üretir. Kurulumun kendisi kullanıcı onayıyla (SABAH) yapılır. Tüm
sorgular exception-safe'tir: her hata/limit aşımı "yok" sayılır, istisna
asla yukarı sızmaz.

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir.
Yalnızca standart kütüphane kullanılır (os, socket, subprocess, datetime, enum).
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import os
import socket
import subprocess
import sys
import time
from enum import Enum
from typing import Any

from px4_sitl.detect import _decode_wsl_lines, detect_wsl

__all__ = ["ReadinessLevel", "full_report", "setup_plan"]

#: Salt-okunur wsl.exe sorgularına uygulanan sert zamanaşımı (saniye).
_WSL_TIMEOUT_S = 20.0

#: Soğuk başlayan bir dağıtımda ilk sorgunun yutulmasına karşı yeniden deneme
#: sayısı (denemeler arası ``_RETRY_PAUSE_S`` beklenir). Salt-okunur sorgular
#: idempotenttir; gerçek "yok" yanıtı yeniden denemede de "yok" olarak döner.
_RUN_ATTEMPTS = 3
_RETRY_PAUSE_S = 1.5

#: Köprü planında kullanılacak MAVLink UDP portları (plansal ön tarama).
_PLANNED_PORTS: tuple[int, ...] = (14540, 14550, 14560)

#: PX4 SITL ikilisinin aranacağı bilinen göreli yollar (WSL içindeki köke göre).
#: İlk yol ana ağacın gerçek hedefidir (``make px4_sitl`` → ``px4_sitl_default``);
#: "airspeed" adlı yollar görev gereği taranan ancak ana ağaçta px4board'u
#: bulunmayan (muhtemel yerel forklara özgü) değişken adaylarıdır.
_PX4_BINARY_CANDIDATES: tuple[str, ...] = (
    "~/PX4-Autopilot/build/px4_sitl_default/bin/px4",
    "~/PX4-Autopilot/build/px4_sitl_airspeed_default/bin/px4",
    "~/PX4-Autopilot/build/px4_sitl_airspeed/bin/px4",
)

#: Köprü (BRIDGE_READY) için aranan ajan ikili adları; biri yeterlidir.
_BRIDGE_AGENT_NAMES: tuple[str, ...] = ("MicroXRCEAgent", "micro-xrce-dds-agent")

#: Derleme araç zinciri denetimi yapılan ikili adları.
_TOOLCHAIN_NAMES: tuple[str, ...] = ("make", "cmake", "gcc", "python3", "git")


class ReadinessLevel(str, Enum):
    """Tier-2 ortam hazırlık merdiveni (düşükten yükseğe).

    * ``NONE``: WSL katmanı yok; Tier-2 hiç koşamaz (plan.md §10 risk 1).
    * ``WSL_ONLY``: WSL2 var ama PX4-Autopilot kaynak ağacı yok.
    * ``PX4_SRC``: kaynak var; derlenmiş SITL ikilisi yok.
    * ``PX4_BUILT``: ikili var; köprü ajanı (micro-XRCE-DDS) yok.
    * ``BRIDGE_READY``: ikili + köprü ajanı var; kalan iş doğrulama koşumu
      (docs/jet_model_scan.md §5 madde 3: sakin hava trim + 1 arıza senaryosu).
    """

    NONE = "NONE"
    WSL_ONLY = "WSL_ONLY"
    PX4_SRC = "PX4_SRC"
    PX4_BUILT = "PX4_BUILT"
    BRIDGE_READY = "BRIDGE_READY"


def _host_wsl_argv() -> list[str]:
    """WSL çağrı önekini döndürür.

    Windows'ta ``["wsl.exe"]``; Linux'ta boş liste (Python zaten WSL/Linux
    içinde koşuyorsa komutlar doğrudan yerel kabukta çalışır).

    Returns:
        Çağrı öneki argüman listesi.
    """
    if os.name == "nt":
        return ["wsl.exe"]
    return []


def _run_wsl(args: list[str], timeout: float = _WSL_TIMEOUT_S) -> tuple[int, str]:
    """wsl.exe (veya yerel kabuk) komutunu çalıştırıp (dönüş kodu, stdout) verir.

    Çıktının kod çözmesi ``detect._decode_wsl_lines`` üzerinden yapılır: wsl.exe
    UTF-16 (BOM'lu/BOM'suz) veya düz bayt dönebilir; NUL'lar temizlenir.
    Herhangi bir hata (wsl.exe yok, zamanaşımı, başlatılamadı) ``(1, "")``
    döndürür; istisna asla yukarı sızmaz.

    Args:
        args: Önekten sonraki argümanlar (örn. ``["-l", "-v"]``).
        timeout: Sert zamanaşımı (saniye).

    Returns:
        ``(returncode, stdout_metni)``; hata durumunda ``(1, "")``.
    """
    try:
        completed = subprocess.run(
            _host_wsl_argv() + args,
            check=False,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    lines = _decode_wsl_lines(completed.stdout)
    return completed.returncode, "\n".join(lines)


def _distro_shell_argv(distro: str, shell_cmd: str) -> list[list[str]]:
    """Dağıtım içinde kabuk komutu için aday argüman listelerini üretir.

    Adaylar sırayla denenir: önce görev gereği ``bash -lc``, ``bash`` yoksa
    (rc 127, ör. docker-desktop'un minimal busybox dağıtımı) ``sh -c``. Böylece
    hem tam Ubuntu hem de dev toolchain'siz özel dağıtımlarda salt-okunur
    sorgular yine dürüst sonuç döndürür.

    Args:
        distro: Hedef WSL dağıtım adı; boşsa varsayılan dağıtım kullanılır.
        shell_cmd: Dağıtım içinde çalıştırılacak kabuk komutu.

    Returns:
        Denenecek argüman listeleri (sırayla).
    """
    if os.name != "nt":
        return [["bash", "-lc", shell_cmd]]
    distro_args = ["-d", distro] if distro else []
    return [
        _host_wsl_argv() + distro_args + ["bash", "-lc", shell_cmd],
        _host_wsl_argv() + distro_args + ["sh", "-c", shell_cmd],
    ]


def _run_in_distro(distro: str, shell_cmd: str) -> tuple[int, str]:
    """Bir komutu dağıtım içinde çalıştırır; bash yoksa sh'a düşer.

    Soğuk başlayan bir dağıtımda (ör. durum ``Stopped`` iken ilk sorgu
    dağıtımı otomatik başlatır) ilk komut WSL init yarışı nedeniyle boş
    dönebilir; bu yüzden başarısız denemeler ``_RUN_ATTEMPTS`` kez
    tekrarlanır. Salt-okunur sorgular idempotenttir — gerçek "yok" yanıtı
    yeniden denemede de "yok" olarak döner, sonuç yalan söylemez.

    Args:
        distro: Hedef WSL dağıtım adı; boşsa varsayılan dağıtım.
        shell_cmd: Kabuk komutu.

    Returns:
        ``(returncode, stdout_metni)``; tüm denemeler başarısızsa sonuncusu.
    """
    rc, out = 1, ""
    for attempt in range(_RUN_ATTEMPTS):
        for argv in _distro_shell_argv(distro, shell_cmd):
            rc, out = _run_wsl(argv)
            if rc != 127:  # 127: kabuk/ikili bulunamadı → sıradaki adayı dene
                break
        if rc == 0:
            return rc, out
        if attempt + 1 < _RUN_ATTEMPTS:
            time.sleep(_RETRY_PAUSE_S)
    return rc, out


def _parse_wsl_table(text: str) -> list[dict[str, str]]:
    """``wsl.exe -l -v`` tablosunu satır sözlüklerine çevirir.

    Beklenen biçim: ``NAME STATE VERSION`` başlığı ve satırlar
    ``* <ad> <durum> <sürüm>`` (``*`` varsayılan dağıtım işareti; UTF-16
    çıktıdaki NUL/KR kalıntıları ``_decode_wsl_lines`` tarafından temizlenir).

    Args:
        text: Kod çözülmüş tablo metni.

    Returns:
        ``{"name": ..., "state": ..., "version": ..., "default": "true|false"}``
        sözlükleri; ayrıştırılamayan satırlar sessizce atlanır.
    """
    rows: list[dict[str, str]] = []
    for line in text.splitlines():
        tokens = line.replace("*", " ").split()
        if len(tokens) < 3 or tokens[0].upper() == "NAME":
            continue
        rows.append(
            {
                "name": tokens[0],
                "state": tokens[1],
                "version": tokens[2],
                "default": "true" if "*" in line else "false",
            }
        )
    return rows


def _wsl_distro_table() -> list[dict[str, str]]:
    """Kurulu dağıtımların ad/durum/sürüm tablosunu salt-okunur toplar.

    ``wsl.exe -l -v`` çağrısı yalnızca Windows'ta yapılır; Linux tarafında
    (Python zaten WSL içindeyken) boş liste döner. Hata durumunda boş liste.

    Returns:
        ``_parse_wsl_table`` çıktısı; hiç dağıtım yoksa boş liste.
    """
    if os.name != "nt" or not detect_wsl():
        return []
    rc, text = _run_wsl(["-l", "-v"])
    if rc != 0:
        return []
    return _parse_wsl_table(text)


def _pick_primary_distro(rows: list[dict[str, str]]) -> str:
    """Geliştirmeye en uygun dağıtımı seçer (plansal tercih).

    Sıra: varsayılan işaretli ama ``docker-`` önekli olmayan dağıtım →
    ``docker-`` öneksiz ilk dağıtım → ilk dağıtım. ``docker-desktop`` özel
    amaçlı bir VM dağıtımı olduğu için geliştirme adayı olarak sona itilir.

    Args:
        rows: ``_wsl_distro_table`` çıktısı.

    Returns:
        Birincil dağıtım adı; tablo boşsa boş metin.
    """

    def _usable(row: dict[str, str]) -> bool:
        return not row["name"].startswith("docker-")

    for row in rows:
        if row["default"] == "true" and _usable(row):
            return row["name"]
    for row in rows:
        if _usable(row):
            return row["name"]
    return rows[0]["name"] if rows else ""


def _check_px4_source(distro: str) -> dict[str, Any]:
    """WSL içinde PX4-Autopilot kaynak ağacını denetler.

    ``ls -d ~/PX4-Autopilot`` klasör varlığını, ardından ``Makefile`` testi
    kaynak ağacın bütünlüğünü ayrı işaretler (boş/eksik klon ayrımı).

    Args:
        distro: Hedef dağıtım adı.

    Returns:
        ``{"found": bool, "path": str, "makefile": bool}``.
    """
    result: dict[str, Any] = {"found": False, "path": "", "makefile": False}
    rc, out = _run_in_distro(
        distro,
        "ls -d ~/PX4-Autopilot 2>/dev/null; "
        "test -f ~/PX4-Autopilot/Makefile && echo MAKEFILE_OK",
    )
    if rc != 0:
        return result
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    result["makefile"] = "MAKEFILE_OK" in lines
    paths = [ln for ln in lines if ln != "MAKEFILE_OK"]
    result["found"] = bool(paths)
    result["path"] = paths[0] if paths else ""
    return result


def _check_px4_binary(distro: str) -> dict[str, Any]:
    """Derlenmiş PX4 SITL ikilisini bilinen yollarda arar.

    ``px4_sitl_airspeed`` hedefi dahil bilinen derleme çıkış yolları tek tek
    ``[ -x ]`` ile sınanır (yürütülebilirlik denetimi; çıktı yolu raporlanır).

    Args:
        distro: Hedef dağıtım adı.

    Returns:
        ``{"found": bool, "paths": list[str]}`` — bulunan yürütülebilirler.
    """
    candidates = " ".join(_PX4_BINARY_CANDIDATES)
    rc, out = _run_in_distro(
        distro,
        f'for p in {candidates}; do [ -x "$p" ] && echo "$p"; done',
    )
    paths = [ln.strip() for ln in out.splitlines() if ln.strip()] if rc == 0 else []
    return {"found": bool(paths), "paths": paths}


def _check_toolchain(distro: str) -> dict[str, str]:
    """Derleme araç zinciri ve köprü ajanı ikililerini ``command -v`` ile arar.

    Args:
        distro: Hedef dağıtım adı.

    Returns:
        Ada → bulunan yol (yoksa ``""``) sözlüğü; tüm isimler anahtar olarak
        bulunur, böylece raporda "eksik" açıkça görünür.
    """
    names = _TOOLCHAIN_NAMES + _BRIDGE_AGENT_NAMES
    lookup = " ".join(names)
    rc, out = _run_in_distro(
        distro,
        f'for n in {lookup}; do p=$(command -v "$n" 2>/dev/null) && echo "$n=$p"; done',
    )
    found: dict[str, str] = {}
    if rc == 0:
        for line in out.splitlines():
            name, _, path = line.strip().partition("=")
            if name and path:
                found[name] = path
    return {name: found.get(name, "") for name in names}


def _check_resources(distro: str) -> dict[str, Any]:
    """RAM ve çekirdek sayısını toplar (psutil YOK — yalnız stdlib + WSL).

    Ana makine çekirdeği ``os.cpu_count``; WSL tarafı ``free -g`` (GiB tamsayı)
    ve ``nproc`` ile okunur. docker-desktop gibi bash'siz dağıtımlarda
    ``sh -c`` düşüşü sayesinde yine de sorgulanabilir.

    Args:
        distro: Hedef dağıtım adı.

    Returns:
        ``{"host_cores": int|None, "wsl_cores": int|None, "wsl_ram_gib": int|None}``.
    """
    report: dict[str, Any] = {
        "host_cores": os.cpu_count(),
        "wsl_cores": None,
        "wsl_ram_gib": None,
    }
    rc, out = _run_in_distro(distro, "free -g")
    for line in out.splitlines():
        tokens = line.split()
        if rc == 0 and len(tokens) >= 2 and tokens[0] == "Mem:":
            try:
                report["wsl_ram_gib"] = int(tokens[1])
            except ValueError:
                pass
            break
    rc_nproc, out_nproc = _run_in_distro(distro, "nproc")
    if rc_nproc == 0:
        first = out_nproc.strip().splitlines()[0] if out_nproc.strip() else ""
        try:
            report["wsl_cores"] = int(first)
        except ValueError:
            pass
    return report


def _check_ports() -> dict[str, bool]:
    """Planlanan MAVLink portlarının UDP boşluk ön taraması (plansal bilgi).

    Her port için ``SO_REUSEADDR`` ile kısa ömürlü bir UDP soketi bağlanıp
    hemen kapatılır: bağlanamıyorsa port büyük olasılıkla doludur. UDP'de
    paylaşılır bağlanma mümkün olduğundan bu bir **kesinlik değil ön işaret**
    kaydıdır; gerçek çakışma koşum anında görülür.

    Returns:
        Port metni → ``True`` (bağlanabildi = büyük olasılıkla boş) eşlemesi.
    """
    plan: dict[str, bool] = {}
    for port in _PLANNED_PORTS:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", port))
                plan[str(port)] = True
            finally:
                sock.close()
        except OSError:
            plan[str(port)] = False
    return plan


def _decide_level(
    wsl_detected: bool,
    source_found: bool,
    binary_found: bool,
    bridge_agent_found: bool,
) -> ReadinessLevel:
    """Ham tarama işaretlerinden hazırlık seviyesini belirler.

    Args:
        wsl_detected: ``detect_wsl()`` sonucu.
        source_found: PX4-Autopilot kaynak ağacı bulundu mu?
        binary_found: Derlenmiş SITL ikilisi bulundu mu?
        bridge_agent_found: Köprü ajanı (micro-XRCE-DDS) bulundu mu?

    Returns:
        İlk sağlanan eşiğe göre ``ReadinessLevel``.
    """
    if not wsl_detected:
        return ReadinessLevel.NONE
    if not source_found:
        return ReadinessLevel.WSL_ONLY
    if not binary_found:
        return ReadinessLevel.PX4_SRC
    if not bridge_agent_found:
        return ReadinessLevel.PX4_BUILT
    return ReadinessLevel.BRIDGE_READY


def full_report() -> dict[str, Any]:
    """Derin hazırlık taramasını çalıştırır ve rapor sözlüğü döndürür.

    ``detect.py``'yi temel alıp derinleştirir; hiçbir sorgu istisna
    fırlatmaz, hiçbir şey yazmaz/kurmaz. Seviye ``_decide_level`` ile
    belirlenir; plansal notlar Türkçe eklenir.

    Returns:
        Şu anahtarlara sahip rapor::

            {
              "generated_at": ISO-8601 zaman damgası,
              "wsl": {"detected": bool, "distros": [satır sözlükleri]},
              "primary_distro": str,
              "px4_source": {"found": bool, "path": str, "makefile": bool},
              "px4_binary": {"found": bool, "paths": [str]},
              "toolchain": {ada: str},
              "resources": {"host_cores", "wsl_cores", "wsl_ram_gib"},
              "port_plan": {"14540": bool, "14550": bool, "14560": bool},
              "level": "NONE|WSL_ONLY|PX4_SRC|PX4_BUILT|BRIDGE_READY",
              "notes": [Türkçe plansal not],
            }
    """
    wsl_detected = detect_wsl()
    distro_rows = _wsl_distro_table()
    primary = _pick_primary_distro(distro_rows)
    source = _check_px4_source(primary)
    binary = _check_px4_binary(primary)
    toolchain = _check_toolchain(primary)
    resources = _check_resources(primary)
    port_plan = _check_ports()

    bridge_agent_found = any(toolchain.get(name) for name in _BRIDGE_AGENT_NAMES)
    level = _decide_level(
        wsl_detected=wsl_detected,
        source_found=bool(source["found"]),
        binary_found=bool(binary["found"]),
        bridge_agent_found=bridge_agent_found,
    )

    notes: list[str] = []
    docker_only = bool(distro_rows) and all(
        row["name"].startswith("docker-") for row in distro_rows
    )
    if docker_only:
        notes.append(
            "Mevcut tek WSL dağıtımı docker-desktop (Docker Desktop'un özel VM'i); "
            "geliştirme/derleme için uygun değil — gerçek bir dağıtım gerekli."
        )
    elif not distro_rows and wsl_detected:
        notes.append("WSL platformu var ama kayıtlı dağıtım yok; distro kurulumu gerekli.")
    wsl_ram = resources.get("wsl_ram_gib")
    if wsl_ram is not None and wsl_ram < 16:
        notes.append(
            f"WSL VM belleği {wsl_ram} GiB görünüyor (plan karar 26: ana makine 16 GB; "
            "%USERPROFILE%\\.wslconfig ile VM limiti SABAH gözden geçirilebilir)."
        )
    notes.append(
        "Port ön taraması plansaldır (UDP paylaşılır bağlanabilir); kesin çakışma "
        "bilgisi köprü koşum anında doğrulanır."
    )
    notes.append("Bu tarama salt-okunurdur; kurulum yalnızca kullanıcı onayıyla (SABAH) yapılır.")

    return {
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "wsl": {
            "detected": wsl_detected,
            "distros": distro_rows,
        },
        "primary_distro": primary,
        "px4_source": source,
        "px4_binary": binary,
        "toolchain": toolchain,
        "resources": resources,
        "port_plan": port_plan,
        "level": level.value,
        "notes": notes,
    }


def setup_plan(level: ReadinessLevel | str) -> list[tuple[str, str]]:
    """Seviyeye göre SIRALI kurulum adım planı üretir (komut + açıklama).

    Plan **metnidir**: bu modül komutları yazdırmaz/çalıştırmaz. Yetki ilkesi
    (A6 Faz 1 kuralı): yönetici gerektiren adımlar yalnızca SABAH, kullanıcı
    onayıyla ve gerektiğinde yükseltilmiş izinle KULLANICI tarafından koşulur;
    ajan bu komutları asla çalıştırmaz. Ana hat yöneticisiz user-space yoldur:
    WSL içi ``git clone`` + ``make px4_sitl`` (ilk derleme 20–40 dk — gece/
    sabah penceresine uygundur).

    Args:
        level: ``ReadinessLevel`` üyesi ya da değeri (str). Bilinmeyen metin
            en düşük seviye (``NONE``) gibi davranır.

    Returns:
        ``(komut, Türkçe açıklama)`` ikilileri; hedef seviyeye kadar olan
        eksik halkaları sırayla kapsar.
    """
    if not isinstance(level, ReadinessLevel):
        try:
            level = ReadinessLevel(level)
        except ValueError:
            level = ReadinessLevel.NONE

    step_distro = (
        "wsl --install -d Ubuntu-24.04",
        (
            "Gerçek bir geliştirme dağıtımı kur (docker-desktop geliştirmeye uygun "
            "değil). WSL bileşeni zaten kuruluysa kullanıcı oturumunda çalışır; "
            "ilk kurulumda yönetici onayı istenebilir → SABAH, kullanıcı onayıyla."
        ),
    )
    step_boot = (
        "wsl -d Ubuntu-24.04",
        "Dağıtımı ilk aç; kullanıcı adı/şifre oluştur (sudo için gerekli).",
    )
    step_pkgs = (
        (
            "sudo apt update && sudo apt install -y git make cmake gcc g++ "
            "python3 python3-pip ninja-build"
        ),
        (
            "WSL içi derleme bağımlılıkları (dağıtım içi sudo; kullanıcı şifresi "
            "ister — ana makinede yönetici gerektirmez)."
        ),
    )
    step_clone = (
        (
            "git clone https://github.com/PX4/PX4-Autopilot.git ~/PX4-Autopilot "
            "--recursive"
        ),
        (
            "PX4-Autopilot kaynak ağacını user-space'e klonla (~2–5 GB disk, "
            "bağlantıya göre 10–30 dk; --recursive submodule'leri getirir)."
        ),
    )
    step_build = (
        "cd ~/PX4-Autopilot && make px4_sitl_default",
        (
            "İlk SITL derlemesi (20–40 dk — gece/sabah koşusuna uygun). Gerçek make "
            "hedefi px4_sitl_default'tur ('make px4_sitl' kısaltması eşdeğerdir); "
            "ikili build/px4_sitl_default/bin/px4 altında üretilir. Ana ağaçta "
            "'airspeed' adlı px4board yoktur (sorgulanan aday yerel fork'a özgü "
            "olabilir)."
        ),
    )
    step_agent = (
        (
            "git clone https://github.com/eProsima/Micro-XRCE-DDS-Agent.git "
            "~/MicroXRCE-Agent && cd ~/MicroXRCE-Agent && mkdir -p build && "
            "cd build && cmake -DCMAKE_INSTALL_PREFIX=$HOME/.local .. && make -j4 "
            "&& make install"
        ),
        (
            "micro-XRCE-DDS ajanını sudo'suz user-space kur ($HOME/.local; PATH'e "
            "~/.local/bin ekle). PX4 uXRCE-DDS köprüsünün karşısı budur."
        ),
    )
    step_verify = (
        "python -m px4_sitl.readiness",
        (
            "Taramayı yeniden koştur; seviyenin bir üst merdivene çıkması gerekir "
            "(Beklenen: WSL_ONLY → PX4_SRC → PX4_BUILT → BRIDGE_READY)."
        ),
    )
    step_smoke = (
        (
            'python -c "from px4_sitl.bridge_config import BridgeConfig, '
            'launch_command; print(launch_command(BridgeConfig()))"'
        ),
        (
            "Köprü smoke-test'i (jet_model_scan §5 madde 3): sakin hava trim + 1 "
            "arıza senaryosuyla JSBSim(F-16) ↔ PX4 köprü doğrulaması; PX4 tarafı "
            "'make px4_sitl jsbsim_<model>' (HEADLESS=1) ile koşar. Üretilen "
            "komut yalnızca görüntülenir; gerçek koşum SABAH, onaylı oturumda."
        ),
    )

    plan: list[tuple[str, str]] = []
    if level == ReadinessLevel.NONE:
        plan += [step_distro, step_boot]
    elif level == ReadinessLevel.WSL_ONLY:
        plan += [
            (
                "wsl -l -v",
                (
                    "Mevcut dağıtımları listele; tek dağıtım docker-desktop gibi "
                    "özel amaçlıysa gerçek bir dağıtım kur (bkz. NONE adımları), "
                    "değilse bu adımı geç."
                ),
            )
        ]
    if level.value in {ReadinessLevel.NONE.value, ReadinessLevel.WSL_ONLY.value}:
        plan += [step_pkgs, step_clone]
    if level.value in {
        ReadinessLevel.NONE.value,
        ReadinessLevel.WSL_ONLY.value,
        ReadinessLevel.PX4_SRC.value,
    }:
        plan += [step_build]
    if level.value in {
        ReadinessLevel.NONE.value,
        ReadinessLevel.WSL_ONLY.value,
        ReadinessLevel.PX4_SRC.value,
        ReadinessLevel.PX4_BUILT.value,
    }:
        plan += [step_agent]
    plan += [step_verify, step_smoke]
    return plan


def _print_report() -> None:
    """``python -m px4_sitl.readiness`` için Türkçe düz metin raporu basar.

    Konsol kod sayfası uyumsuzluklarına (cp125x, UTF-16 kalıntıları) karşı
    Windows konsolu UTF-8'e alınır (yalnızca bu sürecin konsolu; yönetici
    izni gerekmez) ve stdout/stderr ``encoding="utf-8", errors="replace"`` ile
    yeniden yapılandırılır; satır sonu NUL'lar zaten kod çözme katmanında
    temizlenmiştir. Borulanmış çıktıda UTF-8, konsolda Terminal UTF-8'i
    yakalar; eski kod sayfalarında kayıp karakter "�" olur, çökmez.
    """
    if os.name == "nt":
        with contextlib.suppress(Exception):  # konsol ayarı opsiyonel kozmetiktir
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)  # UTF-8 kod sayfası
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):  # egzotik akış olabilir
            stream.reconfigure(encoding="utf-8", errors="replace")

    report = full_report()
    level = report["level"]
    print("=== A6 Tier-2 PX4 SITL Hazırlık Raporu (salt-okunur tarama) ===")
    print(f"Zaman           : {report['generated_at']}")
    wsl = report["wsl"]
    if wsl["detected"]:
        rows = wsl["distros"]
        if rows:
            for row in rows:
                mark = "*" if row["default"] == "true" else " "
                print(
                    f"WSL dağıtımı    : {mark}{row['name']} "
                    f"(durum={row['state']}, wsl_v{row['version']})"
                )
        else:
            print("WSL dağıtımı    : kayıtlı dağıtım yok")
    else:
        print("WSL             : YOK (Tier-2 WSL yolu kapalı)")
    print(f"Birincil dağıtım: {report['primary_distro'] or '-'}")
    src = report["px4_source"]
    src_word = "VAR" if src["found"] else "YOK"
    path_text = f" ({src['path']})" if src["found"] else ""
    makefile_note = "" if not src["found"] or src["makefile"] else " [Makefile eksik!]"
    print(f"PX4 kaynak ağacı: {src_word}{path_text}{makefile_note}")
    bin_ = report["px4_binary"]
    print(f"SITL ikilisi    : {'VAR' if bin_['found'] else 'YOK'}")
    for path in bin_["paths"]:
        print(f"                  {path}")
    missing_tools = [name for name, path in report["toolchain"].items() if not path]
    found_tools = [name for name, path in report["toolchain"].items() if path]
    print(f"Araç zinciri    : {', '.join(found_tools) if found_tools else '-'}")
    print(f"Eksik araçlar   : {', '.join(missing_tools) if missing_tools else '-'}")
    res = report["resources"]
    print(f"Çekirdek        : ana={res['host_cores']}, wsl={res['wsl_cores']}")
    print(f"WSL RAM         : {res['wsl_ram_gib']} GiB (free -g)")
    ports = report["port_plan"]
    port_text = ", ".join(
        f"{port}:{'boş' if free else 'DOLU görünüyor'}" for port, free in sorted(ports.items())
    )
    print(f"Port ön taraması: {port_text} (plansal bilgi)")
    print(f"Hazırlık seviyesi: {level}")
    if report["notes"]:
        print("Notlar:")
        for note in report["notes"]:
            print(f"  - {note}")
    print()
    print(f"Önerilen kurulum planı ({level}):")
    for index, (command, description) in enumerate(setup_plan(level), start=1):
        print(f"  {index}) {command}")
        print(f"     {description}")
    print()
    print("UYARI: kurulum adımları yalnızca SABAH, kullanıcı onayıyla koşulur; "
          "bu tarama hiçbir şey kurmaz.")


if __name__ == "__main__":
    _print_report()
