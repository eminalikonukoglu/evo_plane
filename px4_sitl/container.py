"""A6 — Tier-2 PX4 SITL için Docker (konteyner) B planı taraması (admin'siz yol).

``readiness.py`` WSL yalnızca yolunu raporlar: ``docker-desktop`` dışında gerçek
bir dağıtım yoksa seviye ``WSL_ONLY``'de takılı kalır ve kurulum planı kullanıcı
tarafından ``wsl --install`` ile başlar. Bu modül **B planını** açar: Docker
Desktop zaten kuruluysa (daemon canlı) PX4 SITL tamamen konteyner içinde
derlenebilir/koşulabilir — **Windows yöneticisi gerekmez, dağıtım kurulumu
gerekmez, kullanıcı onay adımı yalnızca ilk konteyner koşumundadır** (plan.md
§10 risk 1'in ikinci çözüm kolu).

Kapsam (``readiness.py`` ile aynı ilke):

* Docker CLI varlığı + daemon canlılığı (``docker --version`` / ``docker version``),
* PX4 geliştirme imajı varlığı (``px4io/px4-dev-simulation`` — Docker Hub resmi
  PX4 dev imaj ailesi),
* Docker VM bellek bütçesi (``docker info`` ``MemTotal`` — WSL2 backend'de
  ``.wslconfig`` limitinin aynadır),
* MAVLink UDP port ön taraması (14540/14550/14560 — plansal bilgi),
* SIRALI kurulum planı **metin olarak**: imaj çekme → kaynak klonlama (host'ta,
  user-space) → konteyner içi derleme → konteynerli SITL koşumu → köprü smoke.

Kesin kural: bu modül **hiçbir şey çekmez, derlemez, koşturmaz** — yalnızca
salt-okunur sorgular çalıştırır ve plan metni üretir. Plan komutlarını koşturma
kararı kullanıcı onayıyla verilir. Tüm sorgular exception-safe'tir: her hata
"yok/kapalı" sayılır, istisna asla yukarı sızmaz.

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir. Yalnızca
standart kütüphane (os, subprocess, datetime, enum, shutil).
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import os
import shutil
import subprocess
import sys
from enum import Enum
from typing import Any

__all__ = [
    "PX4_DEV_IMAGE",
    "ContainerLevel",
    "container_report",
    "container_setup_plan",
    "suggested_clone_dir",
]

#: Docker CLI sorgularına uygulanan sert zamanaşımı (saniye). ``docker images``
#: yerel metadata okur (ağ yok); ``docker version`` daemon pingi hızlıdır.
_DOCKER_TIMEOUT_S = 15.0

#: Planın kullandığı PX4 geliştirme imajı (Docker Hub — PX4 projesinin resmi
#: birleşik derleme tabanı; SITL derleme araç zinciri içerir. Docker Hub API
#: doğrulaması 2026-12: depo ``px4io/px4-dev`` günceldir ancak ``latest``
#: etiketi YOK — yayın etiketi sürümlüdür; günceli ``v1.18.0`` (2026-11).
#: Eski ``px4-dev-simulation`` deposu kaldırıldı).
PX4_DEV_IMAGE = "px4io/px4-dev:v1.18.0"

#: ``PX4_DEV_IMAGE``'in depo kısmı (seviye kararı yalnız DERLEME imajını arar;
#: ``px4-sitl`` gibi yardımcı imajlar seviyeyi yükseltmez, yalnız raporda
#: listelenir).
PX4_DEV_REPO = "px4io/px4-dev"

#: Hızlı smoke imajı (opsiyonel adım): resmi hazir SITL konteyneri — PX4 + SIH
#: sim, tek komut, başsız, çok-mimari (764 MB). Köprü kurulumundan ÖNCE
#: "PX4 konteynerde açılıyor mu?" kanıtı için planlanır; kendi kaynak ağacımız
#: ve modelimiz için ``PX4_DEV_IMAGE`` derleme yolu gereklidir.
PX4_SITL_IMAGE = "px4io/px4-sitl"

#: İmaj taramasında aranan depo önekleri (etiket fark etmez: latest/deneysel).
_PX4_IMAGE_REPOS: tuple[str, ...] = (
    "px4io/px4-dev",
    "px4io/px4-sitl",
    "px4io/px4-dev-nuttx",
    "px4io/px4-dev-simulation",
)

#: Planlanan MAVLink UDP portları (plansal ön tarama — readiness ile aynı set).
_PLANNED_PORTS: tuple[int, ...] = (14540, 14550, 14560)

#: Konteyner içi PX4 kaynak ağacı bağlama noktası (kök dizin tutarlılığı).
_CONTAINER_PX4_DIR = "/root/PX4-Autopilot"


class ContainerLevel(str, Enum):
    """Docker B planı hazırlık merdiveni (düşükten yükseğe).

    * ``NO_DOCKER``: ``docker`` CLI yok (Docker Desktop kurulu değil) → B planı
      kapalı; WSL yolu (``readiness.setup_plan``) tek seçenek.
    * ``DAEMON_DOWN``: CLI var ama daemon yanıt vermiyor (Docker Desktop kapalı)
      → kullanıcı Desktop'u başlatır (yönetici gerekmez), plan kaldığı yerden.
    * ``IMAGE_NONE``: daemon canlı; PX4 dev imajı henüz çekilmemiş → ``docker pull``.
    * ``IMAGE_READY``: imaj var; kaynak klonu + konteyner içi derleme + koşum
      adımları planlanır. Köprü smoke adımı tüm seviyelerde bilgi amaçlıdır.
    """

    NO_DOCKER = "NO_DOCKER"
    DAEMON_DOWN = "DAEMON_DOWN"
    IMAGE_NONE = "IMAGE_NONE"
    IMAGE_READY = "IMAGE_READY"


def _run_docker(args: list[str], timeout: float = _DOCKER_TIMEOUT_S) -> tuple[int, str]:
    """``docker`` komutunu çalıştırıp ``(dönüş kodu, stdout metni)`` döndürür.

    Docker CLI çıktısı düz metindir (readiness'in uğraştığı UTF-16 wsl.exe
    kuralı burada yoktur); kod sayfası kalıntılarına karşı ``errors="replace"``
    ile çözülür. Herhangi bir hata (CLI yok, zamanaşımı, daemon kapalı)
    ``(1, "")`` döndürür — istisna asla yukarı sızmaz.

    Args:
        args: ``docker``'dan sonraki argümanlar (örn. ``["version", "--format", ...]``).
        timeout: Sert zamanaşımı (saniye).

    Returns:
        ``(returncode, stdout)``; hata durumunda ``(1, "")``.
    """
    try:
        completed = subprocess.run(
            ["docker", *args],
            check=False,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return completed.returncode, completed.stdout.decode("utf-8", errors="replace")


def _check_ports() -> dict[str, bool]:
    """MAVLink UDP portlarının boşluk ön taraması (readiness ile aynı yöntem).

    Her port için kısa ömürlü bir UDP soketi bağlanıp hemen kapatılır; UDP
    paylaşılır bağlanabildiğinden bu bir **ön işaret** kaydıdır, kesinlik değil.

    Returns:
        Port metni → ``True`` (büyük olasılıkla boş) eşlemesi.
    """
    import socket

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


def _list_image_tags() -> list[str]:
    """Yerel imaj listesinde PX4 dev deposu etiketlerini döndürür.

    ``docker images --format`` çıktısından ``_PX4_IMAGE_REPOS`` önekli
    ``dep:etiket`` satırları süzülür; daemon kapalıysa/hata varsa boş liste.

    Returns:
        Bulunan imaj etiketleri (örn. ``["px4io/px4-dev-simulation:latest"]``).
    """
    rc, out = _run_docker(["images", "--format", "{{.Repository}}:{{.Tag}}"])
    if rc != 0:
        return []
    tags: list[str] = []
    for line in out.splitlines():
        repo_tag = line.strip()
        if any(repo_tag.startswith(repo + ":") for repo in _PX4_IMAGE_REPOS):
            tags.append(repo_tag)
    return sorted(tags)


def _daemon_mem_gib() -> int | None:
    """Docker daemon'un bildirdiği toplam belleği GiB (int) döndürür.

    WSL2 backend'de bu, Docker Desktop VM'inin (``.wslconfig`` ile sınırlı)
    belleğidir; Tier-2 eşzamanlılık bütçesi için plansal girdidir.

    Returns:
        GiB tamsayı; okunamazsa ``None``.
    """
    rc, out = _run_docker(["info", "--format", "{{.MemTotal}}"])
    if rc != 0:
        return None
    text = out.strip()
    try:
        return int(int(text) / (1024**3))
    except ValueError:
        return None


def _decide_level(cli_found: bool, daemon_live: bool, image_tags: list[str]) -> ContainerLevel:
    """Ham işaretlerden Docker B planı hazırlık seviyesini belirler.

    Seviye yalnızca **derleme imajının** (``PX4_DEV_REPO``) varlığına bakar;
    yardımcı imajlar (``px4-sitl`` duman imajı vb.) seviyeyi yükseltmez.

    Args:
        cli_found: ``docker`` CLI yolu bulundu mu?
        daemon_live: ``docker version`` daemon bilgisi döndürdü mü?
        image_tags: Yerel PX4 dev imaj etiketleri.

    Returns:
        İlk sağlanan eşiğe göre ``ContainerLevel``.
    """
    if not cli_found:
        return ContainerLevel.NO_DOCKER
    if not daemon_live:
        return ContainerLevel.DAEMON_DOWN
    dev_present = any(tag.startswith(PX4_DEV_REPO + ":") for tag in image_tags)
    if not dev_present:
        return ContainerLevel.IMAGE_NONE
    return ContainerLevel.IMAGE_READY


def suggested_clone_dir() -> str:
    """Host'ta PX4 kaynak klonu için önerilen user-space dizini döndürür.

    Depoya yazma sahipliğini bozmamak için kaynak ağaç **repo dışında**,
    kullanıcının ana dizininde tutulur (``%USERPROFILE%\\PX4-Autopilot``).

    Returns:
        Mutlak önerilen klon dizini (Windows'ta ``C:\\Users\\<ad>\\PX4-Autopilot``).
    """
    return os.path.join(os.path.expanduser("~"), "PX4-Autopilot")


def container_report() -> dict[str, Any]:
    """Docker B planı taramasını çalıştırır ve rapor sözlüğü döndürür.

    Hiçbir sorgu istisna fırlatmaz, hiçbir şey çekmez/koşturmaz. Seviye
    ``_decide_level`` ile belirlenir; plansal notlar Türkçe eklenir.

    Returns:
        Şu anahtarlara sahip rapor::

            {
              "generated_at": ISO-8601 zaman damgası,
              "docker_cli": {"found": bool, "path": str},
              "daemon": {"live": bool, "server_version": str},
              "px4_images": [str],
              "daemon_mem_gib": int | None,
              "host_cores": int,
              "port_plan": {"14540": bool, ...},
              "clone_dir": str,
              "level": "NO_DOCKER|DAEMON_DOWN|IMAGE_NONE|IMAGE_READY",
              "notes": [Türkçe plansal not],
            }
    """
    cli_path = shutil.which("docker") or ""
    cli_found = bool(cli_path)

    server_version = ""
    daemon_live = False
    if cli_found:
        rc, out = _run_docker(["version", "--format", "{{.Server.Version}}"])
        if rc == 0:
            daemon_live = True
            server_version = out.strip()

    image_tags = _list_image_tags() if daemon_live else []
    mem_gib = _daemon_mem_gib() if daemon_live else None

    level = _decide_level(cli_found, daemon_live, image_tags)

    notes: list[str] = []
    if level is ContainerLevel.NO_DOCKER:
        notes.append(
            "docker CLI bulunamadı: Docker Desktop kurulu değilse B planı kapalı; "
            "Tier-2 için readiness.setup_plan (WSL yolu) tek seçenek kalır."
        )
    elif level is ContainerLevel.DAEMON_DOWN:
        notes.append(
            "docker CLI var ama daemon yanıt vermiyor — Docker Desktop'u başlatmak "
            "yönetici gerektirmez; başlatıldığında tarama bir üst seviyeye çıkar."
        )
    if level in (ContainerLevel.IMAGE_NONE, ContainerLevel.IMAGE_READY):
        notes.append(
            "B planı Windows yöneticisi ve dağıtım kurulumu GEREKTİRMEZ: PX4 kaynağı "
            "host'ta user-space klonlanır, derleme/koşum konteyner içinde çalışır."
        )
    if mem_gib is not None and mem_gib < 8:
        notes.append(
            f"Docker VM belleği {mem_gib} GiB (docker info MemTotal): tek SITL koşumu "
            "için yeterli olabilir; 2–3 eşzamanlı Tier-2 hedefi için "
            "%USERPROFILE%\\.wslconfig gözden geçirilmeli (readiness notuyla aynı bütçe)."
        )
    notes.append(
        "Port ön taraması plansaldır (UDP paylaşılır bağlanabilir); konteyner "
        "port yayını (-p) koşum anında kesin doğrulanır."
    )
    notes.append(
        "Bu tarama salt-okunurdur; imaj çekme/derleme yalnızca kullanıcı onayıyla yapılır."
    )

    return {
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "docker_cli": {"found": cli_found, "path": cli_path},
        "daemon": {"live": daemon_live, "server_version": server_version},
        "px4_images": image_tags,
        "daemon_mem_gib": mem_gib,
        "host_cores": os.cpu_count() or 0,
        "port_plan": _check_ports(),
        "clone_dir": suggested_clone_dir(),
        "level": level.value,
        "notes": notes,
    }


def container_setup_plan(level: ContainerLevel | str) -> list[tuple[str, str]]:
    """Seviyeye göre SIRALI kurulum adım planı üretir (komut + açıklama).

    Plan **metnidir**: bu modül komutları yazdırmaz/çalıştırmaz. Tüm adımlar
    Windows yöneticisi gerektirmez (konteyner işleri Docker Desktop'un kendi
    user-space daemon'ındadır). Windows kabuğu PowerShell varsayılır.

    Args:
        level: ``ContainerLevel`` üyesi ya da değeri (str). Bilinmeyen metin en
            düşük seviye (``NO_DOCKER``) gibi davranır.

    Returns:
        ``(komut, Türkçe açıklama)`` ikilileri; hedef seviyeye kadar eksik
        halkaları sırayla kapsar.
    """
    if not isinstance(level, ContainerLevel):
        try:
            level = ContainerLevel(level)
        except ValueError:
            level = ContainerLevel.NO_DOCKER

    clone_dir = suggested_clone_dir()
    mount_arg = f'-v "{clone_dir}:{_CONTAINER_PX4_DIR}"'

    step_start = (
        "Başlat menüsünden Docker Desktop'u başlat",
        (
            "Daemon yanıt verene kadar ~30 sn bekle; bu adım yönetici gerektirmez "
            "(Docker Desktop user-space servisi olarak koşar)."
        ),
    )
    step_pull = (
        f"docker pull {PX4_DEV_IMAGE}",
        (
            "PX4 derleme imajını çek (SITL derleme araç zinciri içerir; ~2–4 GB "
            "disk, bağlantıya göre 5–20 dk). Admin gerektirmez. OPSİYONEL hızlı "
            f"kanıt: `docker pull {PX4_SITL_IMAGE}` (764 MB) — hazir SITL "
            "konteyneri; bu makinede koşuldu: PX4 banner + init script boot "
            "kanıtı (konteynerde PX4 açılıyor — B planı işliyor)."
        ),
    )
    step_clone = (
        f'git clone https://github.com/PX4/PX4-Autopilot.git "{clone_dir}" --recursive',
        (
            "PX4 kaynak ağacını HOST'ta user-space'e klonla (repo dışı; ~2–5 GB disk, "
            "10–30 dk). Depoya yazma sahipliği bozulmaz."
        ),
    )
    step_build = (
        (
            f"docker run --rm {mount_arg} -w {_CONTAINER_PX4_DIR} "
            f'{PX4_DEV_IMAGE} bash -lc "make px4_sitl_default -j$(nproc)"'
        ),
        (
            "İlk SITL derlemesi KONTEYNERDE (20–40 dk; kaynak host'ta kalır, derleme "
            "çıktısı mount üzerinden host'a yazılır). Gerçek make hedefi "
            "px4_sitl_default'tur (readiness planıyla uyumlu)."
        ),
    )
    step_run = (
        (
            f"docker run --rm -p 14540-14560:14540-14560/udp {mount_arg} "
            f"-w {_CONTAINER_PX4_DIR} {PX4_DEV_IMAGE} "
            f'bash -lc "make px4_sitl jsbsim_f16u_jet HEADLESS=1"'
        ),
        (
            "Konteynerli SITL koşumu: MAVLink UDP portları yayınlanır (readiness "
            "port planıyla aynı). 'jsbsim_<model>' hedef adı PX4 sürümüne göre "
            "doğrulanır (plan C4 — PX4 sürüm seçimi Tier-2 açılışında netleşir)."
        ),
    )
    step_verify = (
        "python -m px4_sitl.container",
        (
            "Bu taramayı yeniden koştur; seviyenin bir üst merdivene çıkması gerekir "
            "(Beklenen: DAEMON_DOWN → IMAGE_NONE → IMAGE_READY)."
        ),
    )
    step_smoke = (
        (
            'python -c "from px4_sitl.bridge_config import BridgeConfig, '
            'launch_command; print(launch_command(BridgeConfig()))"'
        ),
        (
            "Köprü smoke-test'i (readiness planıyla aynı): sakin hava trim + 1 arıza "
            "senaryosuyla JSBSim(F-16) ↔ PX4 köprü doğrulaması. Komut ÜRETİLİR; "
            "gerçek koşum kullanıcı onayıyla."
        ),
    )

    plan: list[tuple[str, str]] = []
    if level is ContainerLevel.NO_DOCKER:
        plan += [
            (
                (
                    "Docker Desktop kur (kurulum programı kullanıcı onayı ister; "
                    "yönetici gerekmediği Windows sürümlerinde user-space kurulur)"
                ),
                (
                    "Bu makinede Docker CLI bulunamadı. Kuruluysa PATH'e bak; "
                    "kurulu değilse B planı yerine readiness.setup_plan (WSL yolu)."
                ),
            )
        ]
        return plan
    if level is ContainerLevel.DAEMON_DOWN:
        plan += [step_start, step_verify]
        return plan
    if level is ContainerLevel.IMAGE_NONE:
        plan += [step_pull, step_clone]
    if level is ContainerLevel.IMAGE_READY:
        plan += [step_build, step_run]
    plan += [step_verify, step_smoke]
    return plan


def _print_report() -> None:
    """``python -m px4_sitl.container`` için Türkçe düz metin raporu basar.

    ``readiness._print_report`` ile aynı konsol-stratejisi: Windows konsolu
    UTF-8'e alınır (yalnızca bu sürecin konsolu; yönetici izni gerekmez) ve
    akışlar ``encoding="utf-8", errors="replace"`` ile yeniden yapılandırılır.
    """
    if os.name == "nt":
        with contextlib.suppress(Exception):  # konsol ayarı opsiyonel kozmetiktir
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)  # UTF-8 kod sayfası
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):  # egzotik akış olabilir
            stream.reconfigure(encoding="utf-8", errors="replace")

    report = container_report()
    print("=== A6 Tier-2 Docker B planı taraması (salt-okunur) ===")
    print(f"Zaman           : {report['generated_at']}")
    cli = report["docker_cli"]
    cli_text = f"VAR ({cli['path']})" if cli["found"] else "YOK"
    print(f"docker CLI      : {cli_text}")
    daemon = report["daemon"]
    daemon_text = (
        f"CANLI (server v{daemon['server_version']})" if daemon["live"] else "YANITSIZ/KAPALI"
    )
    print(f"Daemon          : {daemon_text}")
    images = report["px4_images"]
    print(f"PX4 dev imajı   : {', '.join(images) if images else 'YOK'}")
    mem_gib = report["daemon_mem_gib"]
    print(f"Docker VM RAM   : {mem_gib if mem_gib is not None else '?'} GiB")
    print(f"Önerilen klon   : {report['clone_dir']}")
    ports = report["port_plan"]
    print(
        "Port ön taraması: "
        + ", ".join(
            f"{p}:{'boş' if free else 'DOLU görünüyor'}" for p, free in sorted(ports.items())
        )
        + " (plansal bilgi)"
    )
    print(f"Hazırlık seviyesi: {report['level']}")
    if report["notes"]:
        print("Notlar:")
        for note in report["notes"]:
            print(f"  - {note}")
    print()
    print(f"Önerilen kurulum planı ({report['level']}):")
    for index, (command, description) in enumerate(container_setup_plan(report["level"]), start=1):
        print(f"  {index}) {command}")
        print(f"     {description}")
    print()
    print(
        "UYARI: plan komutları yalnızca kullanıcı onayıyla koşulur; "
        "bu tarama hiçbir şey çekmez/derlemez/koşturmaz."
    )


if __name__ == "__main__":
    _print_report()
