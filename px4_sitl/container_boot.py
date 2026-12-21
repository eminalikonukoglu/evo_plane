"""A6 — konteynerli PX4 SITL + JSBSim F-16U boot reçetesi (Tier-2 spike koşturucu).

Kanıtlı boot reçetesini (artifacts/a6_bridge_smoke_keylines.txt, 2026-12-18)
kodlaştırır:

1. **İmaj**: ``px4dev-jsbsim:v1`` — ``px4io/px4-dev:v1.18.0`` derleme imajı
   üzerine JSBSim C++ v1.3.3 kaynak kurulumu + ``jsbsim_bridge`` (C++17 yamalı)
   içeren köprü imajı. NOT: ``px4io/px4-sitl:latest`` yalnız stok duman imajıdır
   (764 MB); JSBSim C++ kitaplığı, ``jsbsim_bridge`` derlemesi ve F-16U
   airframe'i OLMADIĞI için kanıtlı F-16U boot'unu üretemez (Kanıt:
   ``a6_bridge_smoke.txt``'in "Unknown model jsbsim_f16u" erken denemesi).
2. **Host mount**: ``C:\\Users\\<ad>\\PX4-Autopilot`` → ``/root/PX4-Autopilot``
   (derlenen ``bin/px4`` 50,6 MB host ağacında kalır — a6_container_build kanıtı).
3. **Model/dünya**: ``sitl_run.sh f16u LSZH`` → ``PX4_SIM_MODEL=jsbsim_f16u`` →
   airframe dosyası ``22000_jsbsim_f16u`` → ``SYS_AUTOSTART=22000`` (rcS satır 56:
   numara dosya adından gelir).
4. **Telemetri yönlendirme**: PX4 MAVLink uçları partner adresini yalnız
   başlangıçta bilir (varsayılan 127.0.0.1); konteynerde PATH öne eklenen
   ``px4-rc.mavlink`` override'ı her ``mavlink start`` satırına
   ``-t $MAVLINK_PARTNER_IP`` ekler. Partner IP konteyner içinde
   ``host.docker.internal``'den çözülür (Windows ana makinesine unicast; UDP
   gelişi ana makinede doğrulandı: saha testi ``RECV ping2 from 127.0.0.1``).
5. **Yaşam döngüsü**: ``docker run`` (ilişik, ``--rm``, adı benzersiz) stdout
   anahtar satır taramasıyla okunur ("Simulator connected on TCP port 4560");
   yakalama bitince **yalnızca kendi konteynerimiz** ``docker stop`` ile
   nazikçe durdurulur. Docker daemon/motoruna ASLA dokunulmaz (kural:
   kill/restart yok; takılırsa raporda belirtilir).

Eşzamanlılık=1: Docker VM 5 GiB (a6_container_build notu) — bu modül tek
konteyner örneği açar; koşumcuların çağrı tarafı da tek senaryoyla sınırlıdır.

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir.
Yalnızca standart kütüphane (subprocess, threading, pathlib, ...).
"""

from __future__ import annotations

import datetime as _dt
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "AIRFRAME_SYS_AUTOSTART",
    "BOOT_KEYLINE",
    "MAVLINK_CAPTURE_PORTS",
    "PX4_BRIDGE_IMAGE",
    "BootReport",
    "boot_and_watch",
    "check_host_tree",
    "stop_container",
    "write_mavlink_override",
]

#: Kanıtlı köprü imajı (px4-dev:v1.18.0 + JSBSim C++ v1.3.3 + jsbsim_bridge).
PX4_BRIDGE_IMAGE = "px4dev-jsbsim:v1"

#: Konteyner içi PX4 kaynak ağacı bağlama noktası (derleme kanıtıyla aynı).
CONTAINER_PX4_DIR = "/root/PX4-Autopilot"

#: Konteyner içi PATH öne ek dizini (px4-rc.mavlink override'ı burada).
CONTAINER_OVERRIDE_DIR = "/a6_overrides"

#: Kanıtlı F-16U gövdesi: PX4_SIM_MODEL=f16u → airframe 22000_jsbsim_f16u.
SIM_MODEL = "f16u"
SIM_WORLD = "LSZH"
AIRFRAME_SYS_AUTOSTART = 22000

#: Boot kanıt anahtar satırı (smoke keyline L1359'un birebir kod hâli).
BOOT_KEYLINE = "Simulator connected on TCP port 4560"

#: Boot'ta aranan ikincil kanıt alt dizeleri (keyline dosyasıyla hizalı).
_BOOT_SECONDARY: tuple[str, ...] = (
    "JSBSim Flight Dynamics Model",
    "found model autostart file as SYS_AUTOSTART",
)

#: Spike'ın dinlediği MAVLink UDP portları (mavlink_capture ile aynı).
MAVLINK_CAPTURE_PORTS: tuple[int, ...] = (14540, 14550)

#: docker CLI sorgularına zamanaşımı (container._DOCKER_TIMEOUT_S ile aynı ölçek).
_DOCKER_TIMEOUT_S = 15.0

#: ``docker run`` stdout okumasında satır başına üst sınır (bozuk uzun satır koruması).
_MAX_LINE_BYTES = 64 * 1024

#: ``host.docker.internal`` çözümlemesinin Python one-liner'ı (konteyner içi;
#: px4-dev imajında python3 garantidir — derleme imajı ailesi).
_RESOLVE_SNIPPET = (
    "import socket;"
    "print(socket.gethostbyname('host.docker.internal'))"
)

_GW_RESOLVE_SNIPPET = (
    "import socket;"
    "print(socket.gethostbyname('gateway.docker.internal'))"
)


def _utc_now_iso() -> str:
    """Şu anki UTC zamanını ISO-8601 metni olarak döndürür."""
    return _dt.datetime.now(_dt.UTC).isoformat(timespec="milliseconds")


@dataclass(slots=True)
class BootReport:
    """Tek boot denemesinin raporu (tier2_run özetinin boot yarısı).

    Attributes:
        argv: Çalıştırılan ``docker run ...`` argüman vektörü (kanıt için).
        container_name: Bizim konteynerimizin benzersiz adı (stop kapsamı).
        log_path: Boot logunun yazıldığı dosya yolu.
        keylines: Anahtar satır → bulunma durumu eşlemesi.
        boot_ok: ``BOOT_KEYLINE`` görüldü mü (köprü ⇄ PX4 TCP 4560 bağlandı)?
        boot_wait_s: Boot kanıt satırına kadar geçen süre (saniye; görülmediyse
            boot zamanaşımı kadar).
        returncode: ``docker run`` sürecinin dönüş kodu (hâlâ çalışıyorsa -1).
        partner_ip: MAVLink partner (ana makine) IP çözümlemesinin sonucu.
        notes: Türkçe plansal/koşumsal notlar (hatalar buraya yazılır).
    """

    argv: list[str] = field(default_factory=list)
    container_name: str = ""
    log_path: str = ""
    keylines: dict[str, bool] = field(default_factory=dict)
    boot_ok: bool = False
    boot_wait_s: float = 0.0
    returncode: int = -1
    partner_ip: str = ""
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """Raporu JSON'a uygun düz sözlüğe çevirir."""
        return {
            "container_name": self.container_name,
            "log_path": self.log_path,
            "keylines": dict(self.keylines),
            "boot_ok": self.boot_ok,
            "boot_wait_s": round(self.boot_wait_s, 2),
            "returncode": self.returncode,
            "partner_ip": self.partner_ip,
            "notes": list(self.notes),
        }


def check_host_tree(px4_dir: str | Path) -> list[str]:
    """Host PX4 ağacının spike ön koşullarını salt-okunur denetler.

    Kanıtlı reçetenin diskteki dört bileşeni aranır: derlenen SITL ikilisi
    (``bin/px4``), JSBSim köprü ikilisi (``build_jsbsim_bridge/jsbsim_bridge``),
    F-16U airframe kaynağı (``22000_jsbsim_f16u``) ve LSZH sahnesi. Hiçbir şey
    yazmaz; eksikleri Türkçe listeler (boş liste = boot'a hazır).

    Args:
        px4_dir: PX4-Autopilot depo kökü (host tarafı).

    Returns:
        Türkçe eksiklik mesajlarının listesi.
    """
    issues: list[str] = []
    root = Path(px4_dir)
    if not root.is_dir():
        return [f"px4_dir mevcut bir dizin değil: {root}"]
    bin_px4 = root / "build" / "px4_sitl_default" / "bin" / "px4"
    if not bin_px4.is_file() or bin_px4.stat().st_size == 0:
        issues.append(f"SITL ikilisi yok/boş: {bin_px4} (make px4_sitl_default kanıtı)")
    bridge_bin = root / "build" / "px4_sitl_default" / "build_jsbsim_bridge" / "jsbsim_bridge"
    if not bridge_bin.is_file():
        issues.append(f"jsbsim_bridge ikilisi yok: {bridge_bin} (px4dev-jsbsim:v1 kanalı)")
    airframe = root / "ROMFS" / "px4fmu_common" / "init.d-posix" / "airframes" / (
        f"{AIRFRAME_SYS_AUTOSTART}_jsbsim_{SIM_MODEL}"
    )
    if not airframe.is_file():
        issues.append(f"F-16U airframe dosyası yok: {airframe} (SYS_AUTOSTART={AIRFRAME_SYS_AUTOSTART})")
    scene = root / "Tools" / "simulation" / "jsbsim" / "jsbsim_bridge" / "scene" / f"{SIM_WORLD}.xml"
    if not scene.is_file():
        issues.append(f"Sahne dosyası yok: {scene}")
    return issues


def write_mavlink_override(
    px4_dir: str | Path,
    out_dir: str | Path,
    partner_var: str = "MAVLINK_PARTNER_IP",
) -> Path:
    """Kanıtlı ``px4-rc.mavlink``'in ``-t partner`` override kopyasını üretir.

    Kaynak dosya (öncelik: derlenen rootfs ``etc/init.d-posix/px4-rc.mavlink``,
    yedek: ROMFS kaynağı) salt-okunur okunur; yalnızca ``mavlink start`` ile
    başlayan ve ``-t`` içermeyen satırlara `` -t "${<partner_var>:-127.0.0.1}"``
    eklenir (değişiklik satır başına tek ve kanıtlanabilir). Üretilen dosya
    ``out_dir`` altına yazılır; konteynerde ``PATH`` öne eklenerek rcS'in
    ``. px4-rc.mavlink`` araması (rcS satır 13: "search path for sourcing
    px4-rc.*") bu kopyayı bulur — PX4 çoklu-arac belgelerinin standart
    override mekanizması.

    Args:
        px4_dir: PX4-Autopilot depo kökü (host tarafı).
        out_dir: Override dizini (docker'a ro mount edilir; kanıt için
            artifacts altına da yazılabilir).
        partner_var: Partner IP ortam değişkeni adı.

    Returns:
        Yazılan override dosyasının yolu.

    Raises:
        FileNotFoundError: Kaynak ``px4-rc.mavlink`` ağaçta yoksa.
    """
    root = Path(px4_dir)
    candidates = (
        root / "build" / "px4_sitl_default" / "etc" / "init.d-posix" / "px4-rc.mavlink",
        root / "ROMFS" / "px4fmu_common" / "init.d-posix" / "px4-rc.mavlink",
    )
    source = next((path for path in candidates if path.is_file()), None)
    if source is None:
        raise FileNotFoundError(f"px4-rc.mavlink ağaçta bulunamadı: {candidates}")
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines()
    patched = 0
    body: list[str] = []
    for line in lines:
        stripped = line.strip()
        if (
            stripped.startswith("mavlink start")
            and " -t " not in stripped
            and " -p " not in stripped
        ):
            line = line.rstrip() + f" -t \"${{{partner_var}:-127.0.0.1}}\""
            patched += 1
        body.append(line)
    out: list[str] = [
        "# A6 Tier-2 spike override — kanitli boot recetesinin MAVLink partner yonlendirmesi.",
        f"# Kaynak: {source.name} (PX4 v1.18.0 host agaci; tek degisiklik asagida).",
        "# Her 'mavlink start' satirina -t \"${" + partner_var + ":-127.0.0.1}\" eklendi.",
        "# PX4 mavlink ucu partner adresini yalniz baslangicta bilir (mavlink_main.cpp:1197),",
        "# gelen paketten ogrenmez; bu yuzden ana makine unicast'i baslangicta verilmelidir.",
        f"# yamali satir sayisi: {patched}",
        f"if [ -z \"${{{partner_var}}}\" ]; then",
        f"  {partner_var}=$(python3 -c \"{_RESOLVE_SNIPPET}\" 2>/dev/null)",
        "fi",
        f"if [ -z \"${{{partner_var}}}\" ]; then",
        f"  {partner_var}=$(python3 -c \"{_GW_RESOLVE_SNIPPET}\" 2>/dev/null)",
        "fi",
        *body,
    ]
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "px4-rc.mavlink"
    target.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    return target


def build_run_argv(
    px4_dir: str | Path,
    override_dir: str | Path,
    container_name: str,
    image: str = PX4_BRIDGE_IMAGE,
    extra_env: dict[str, str] | None = None,
) -> list[str]:
    """Kanıtlı boot için ``docker run ...`` argüman vektörünü kurar.

    Komut zinciri: ``bash -lc`` içinde (1) ``PATH`` öne eklenir (override
    keşfi için), (2) partner IP ``host.docker.internal``'den çözülür
    (yedek: ``gateway.docker.internal``; kanıt: saha duman testi 192.168.65.254),
    (3) ``exec`` ile kanıtlı ``sitl_run.sh <bin> f16u LSZH <src> <build>``
    çağrılır (Tools/simulation/jsbsim/sitl_run.sh — 5 zorunlu argüman).

    Args:
        px4_dir: Host PX4 kökü (mount sol yanı).
        override_dir: PATH öne ek override dizini (host).
        container_name: Benzersiz konteyner adı (stop kapsamı buraya kadar).
        image: Köprü imajı (varsayılan kanıtlı ``px4dev-jsbsim:v1``).
        extra_env: Ek ``-e`` ortam değişkenleri (örn. elle partner IP).

    Returns:
        ``subprocess`` hazır argüman listesi (``docker`` ilk öğe).
    """
    mount_px4 = f"{Path(px4_dir).resolve()}:{CONTAINER_PX4_DIR}"
    mount_override = f"{Path(override_dir).resolve()}:{CONTAINER_OVERRIDE_DIR}:ro"
    inner = (
        f"export PATH=\"{CONTAINER_OVERRIDE_DIR}:$PATH\"; "
        "if [ -z \"$MAVLINK_PARTNER_IP\" ]; then "
        f"MAVLINK_PARTNER_IP=$(python3 -c \"{_RESOLVE_SNIPPET}\" 2>/dev/null); fi; "
        "if [ -z \"$MAVLINK_PARTNER_IP\" ]; then "
        f"MAVLINK_PARTNER_IP=$(python3 -c \"{_GW_RESOLVE_SNIPPET}\" 2>/dev/null); fi; "
        "if [ -z \"$MAVLINK_PARTNER_IP\" ]; then MAVLINK_PARTNER_IP=127.0.0.1; fi; "
        "echo A6_PARTNER_IP=$MAVLINK_PARTNER_IP; "
        "exec "
        f"bash Tools/simulation/jsbsim/sitl_run.sh "
        f"{CONTAINER_PX4_DIR}/build/px4_sitl_default/bin/px4 {SIM_MODEL} {SIM_WORLD} "
        f"{CONTAINER_PX4_DIR} {CONTAINER_PX4_DIR}/build/px4_sitl_default"
    )
    argv = [
        "docker",
        "run",
        "--rm",
        "--name",
        container_name,
        "-v",
        mount_px4,
        "-v",
        mount_override,
        "-w",
        CONTAINER_PX4_DIR,
    ]
    for key, value in (extra_env or {}).items():
        argv += ["-e", f"{key}={value}"]
    argv += [image, "bash", "-lc", inner]
    return argv


def stop_container(container_name: str, grace_s: float = 20.0) -> bool:
    """YALNIZCA bizim konteynerimizi nazikçe durdurur (daemon'a dokunmaz).

    Args:
        container_name: ``boot_and_watch``'in ürettiği benzersiz ad.
        grace_s: Nazik durdurma bekleme süresi (``docker stop -t``).

    Returns:
        ``True`` = stop çağrısı başarılı (dönüş kodu 0); ``False`` = konteyner
        zaten yok/başarısız (rapor notuyla geçilir).
    """
    if not container_name:
        return False
    try:
        completed = subprocess.run(
            ["docker", "stop", "-t", str(int(grace_s)), container_name],
            check=False,
            capture_output=True,
            timeout=_DOCKER_TIMEOUT_S + grace_s,
        )
        return completed.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def boot_and_watch(
    argv: list[str],
    log_path: str | Path,
    boot_timeout_s: float,
    stop_event: threading.Event | None = None,
) -> tuple[BootReport, subprocess.Popen[Any], list[str]]:
    """``docker run``'ı başlatır; stdout/stderr'ı loga yazarak anahtar satır arar.

    Okuma arka plan parçacığında yapılır (bloklayan ``readline`` ana akışı
    kilitlemesin); her satır hem log dosyasına (ham, utf-8 replace) hem anahtar
    satır taramasına girer. Boot kanıtı gelirse olay set edilir; süreç
    **durdurulmaz** — durdurma kararı arayana aittir (``stop_container``).

    Args:
        argv: ``build_run_argv`` çıktısı.
        log_path: Boot logunun yazılacağı dosya (üst dizinler oluşturulur).
        boot_timeout_s: Boot kanıt satırı için üst süre (saniye).
        stop_event: Arayanın erken iptal sinyali.

    Returns:
        ``(BootReport, docker run Popen, yakalanan log satırları)`` — süreç
        halen çalışıyor olabilir; ``BootReport.returncode`` -1 demektir.
    """
    report = BootReport(
        argv=list(argv),
        container_name=argv[argv.index("--name") + 1] if "--name" in argv else "",
        log_path=str(log_path),
    )
    for token in (BOOT_KEYLINE, *_BOOT_SECONDARY):
        report.keylines[token] = False
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    lines_lock = threading.Lock()
    boot_event = threading.Event()
    start = time.monotonic()

    try:
        proc: subprocess.Popen[Any] = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        report.notes.append(f"docker run başlatılamadı: {exc}")
        report.returncode = 127
        return report, proc, lines

    def _reader() -> None:
        try:
            assert proc.stdout is not None
            with open(log_path, "ab") as handle:
                for raw in proc.stdout:
                    if len(raw) > _MAX_LINE_BYTES:  # bozuk uzun satır koruması
                        raw = raw[:_MAX_LINE_BYTES]
                    text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                    handle.write(raw)
                    with lines_lock:
                        lines.append(text)
                    for token in report.keylines:
                        if not report.keylines[token] and token in text:
                            report.keylines[token] = True
                            if token == BOOT_KEYLINE:
                                report.boot_ok = True
                                report.boot_wait_s = time.monotonic() - start
                                boot_event.set()
        except (OSError, ValueError):
            pass  # log yazımı/dosya kapanması — kanıt zaten raporlandı

    reader = threading.Thread(target=_reader, name="a6-boot-log", daemon=True)
    reader.start()
    deadline = start + float(boot_timeout_s)
    while not boot_event.is_set() and time.monotonic() < deadline:
        if proc.poll() is not None:
            break  # süreç erken bitti (çökme/hızlı çıkış) — bekleme anlamsız
        if stop_event is not None and stop_event.is_set():
            break
        time.sleep(0.2)
    if report.boot_ok and report.boot_wait_s == 0.0:
        report.boot_wait_s = time.monotonic() - start
    if not report.boot_ok and proc.poll() is None:
        report.notes.append(
            f"Boot kanıt satırı {boot_timeout_s:.0f} sn içinde gelmedi "
            f"('{BOOT_KEYLINE}'); süreç ayakta bırakılıyor — arayan durdursun."
        )
    return report, proc, lines
