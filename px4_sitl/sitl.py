"""A6 — Tier-2 PX4 SITL koşum yöneticisi (plan.md §2 karar 11/19/26, §4, §14.1).

``Tier2Runner``, evrim hunisinin ikinci kademesindeki (Tier-2) gerçek PX4 SITL
doğrulama koşumlarını yönetir: nesil başına 30–50k+ koşu (karar 19), 16 GB
RAM'de 2–3 eşzamanlı PX4 süreci (karar 26). ``check_px4_install`` gerçek dosya
denetimi yapar; ``run`` docs/w4_five_agent_plan.md §2e ile **gerçek tek
senaryo spike**'a dönüştürüldü: kanıtlı konteyner boot reçetesi (px4dev-jsbsim:v1
+ host mount + SYS_AUTOSTART=22000) uçurulur, MAVLink telemetri yakalanır ve
``tier2_run`` özet JSON'u üretilir. **Tam görev eşlemesi sonraki daldadır** —
bu dal "kanıt sınıfı değişti" kanıtını üretir (boot + telemetri + sn/uçuş
kalibrasyonu, plan §10 P7'nin ilk verisi).

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir.
Tüketilen girdiler: ``aircraft.xml`` (A2), ``scenario_pool`` (A3), aday
``autopilot_def`` kayıtları (A5). Üretilen çıktılar: ``flight_result*.parquet``
ve ``flight_summary.json`` (plan.md §14.3 sözleşmeleri 4 ve 5; A7 tüketir) —
spike sürümünde ham MAVLink kaydı + ``tier2_run`` özeti.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from px4_sitl.container_boot import (
    AIRFRAME_SYS_AUTOSTART,
    MAVLINK_CAPTURE_PORTS,
    PX4_BRIDGE_IMAGE,
    BootReport,
    boot_and_watch,
    build_run_argv,
    check_host_tree,
    stop_container,
    write_mavlink_override,
)
from px4_sitl.mavlink_capture import (
    capture_ports,
    probe_bind_conflicts,
    require_capture_deps,
    save_capture_json,
)

__all__ = ["Tier2Runner"]

#: Spike varsayılan MAVLink yakalama süresi (plan §2e: ~60–120 sn bandı).
DEFAULT_CAPTURE_S = 90.0

#: Boot kanıt satırı ("Simulator connected") için üst süre (ilk koşuda docker
#: soğuk başlangıcı + JSBSim model yükleme payı dahil).
DEFAULT_BOOT_TIMEOUT_S = 180.0

#: Dosya/konteyner adında güvenli olmayan karakterlerin yerine geçen çizgi.
_SAFE_SUB = re.compile(r"[^A-Za-z0-9_.-]+")


def _as_bool(value: Any, default: bool) -> bool:
    """Sözlükten gelen değeri gevşek biçimde bool'a çevirir.

    ``bool("false")`` tuzaklarına karşı metin değerlerinde duyarlıdır: doğru
    sayılan metinler "1", "true", "yes", "on", "evet"; kalan her metin
    ``False`` sayılır. ``None`` gelirse varsayılan kullanılır; diğer
    tiplerde standart ``bool(value)`` uygulanır.

    Args:
        value: Yapılandımadan gelen ham değer.
        default: ``value`` ``None`` ise kullanılacak varsayılan.

    Returns:
        Çevrilmiş bool değeri.
    """
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "evet"}
    return bool(value)


def _safe_slug(text: str, fallback: str = "scenario") -> str:
    """Metni dosya/konteyner adı güvenli hale indirger (uzunluk 48'e kadar)."""
    slug = _SAFE_SUB.sub("-", (text or "").strip()).strip("-.")
    return (slug or fallback)[:48]


def _default_out_dir() -> Path:
    """Spike çıktılarının varsayılan dizini (repo kökü: artifacts/a6_tier2_spike)."""
    return Path.cwd() / "artifacts" / "a6_tier2_spike"


@dataclass(slots=True)
class Tier2Runner:
    """Tier-2 gerçek PX4 SITL doğrulama koşumcusu (plan.md §4, adım 4).

    Attributes:
        concurrency: Eşzamanlı PX4 SITL süreç sayısı. 16 GB RAM'de bellek
            güvenliği için varsayılan 3'tür (plan.md §2 karar 26: 2–3 süreç);
            orkestratör yapılandırmasındaki karşılığı ``tier2_max_concurrent``.
            SPIKE KISITI (docs/w4_five_agent_plan.md §2e): Docker VM 5 GiB —
            ``run`` bunu 1'e sıkıştırır; kod buna göre tasarlanmıştır.
        timeout_s: Tek bir SITL koşumunun sert zamanaşımı (saniye). Zamanaşan
            koşum kuyruğu kilitlemeden ``failure`` olarak kaydedilir.
        px4_dir: PX4-Autopilot deposunun kök dizini (``Makefile`` ve
            ``Platforms/PX4-SITL`` bunun altında beklenir). Boşsa spike,
            ``check_px4_install`` eksikliği raporlar.
        use_wsl: Tier-2 süreçlerinin WSL2 içinde koşturulacağı (plan.md §10
            risk 1). ``True`` iken ``check_px4_install`` ana makinedeki
            ``make`` denetimini atlar; denetim WSL tarafına devredilir.
    """

    concurrency: int = 3
    timeout_s: float = 600.0
    px4_dir: str = ""
    use_wsl: bool = False

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Tier2Runner:
        """Orkestratör tarzı düz sözlükten koşumcu örneği kurar.

        Bilinen anahtarlar tiplerine zorlanır; eksikler varsayılan kalır.
        Orkestratör (A1) ``config.json``'ında eşzamanlılığı
        ``tier2_max_concurrent`` anahtarıyla taşır; bu adaş da kabul edilir
        (entegrasyon uyumluluğu için). Bilinmeyen anahtarlar yok sayılır.

        Args:
            config: Düz yapılandırma sözlüğü. Tanınan anahtarlar:
                ``concurrency`` / ``tier2_max_concurrent`` (int),
                ``timeout_s`` (float), ``px4_dir`` (str),
                ``use_wsl`` (bool; "1"/"true"/"evet" metinleri de doğrudur).

        Returns:
            Doldurulmuş bir ``Tier2Runner`` örneği.
        """
        base = cls()
        concurrency_raw = config.get(
            "concurrency", config.get("tier2_max_concurrent", base.concurrency)
        )
        return cls(
            concurrency=int(concurrency_raw),
            timeout_s=float(config.get("timeout_s", base.timeout_s)),
            px4_dir=str(config.get("px4_dir", base.px4_dir)),
            use_wsl=_as_bool(config.get("use_wsl"), base.use_wsl),
        )

    def run(
        self,
        scenarios: list[dict[str, Any]],
        aircraft_xml_path: str,
        autopilot_candidates: list[dict[str, Any]],
        *,
        out_dir: str | Path | None = None,
        capture_s: float = DEFAULT_CAPTURE_S,
        boot_timeout_s: float = DEFAULT_BOOT_TIMEOUT_S,
        image: str = PX4_BRIDGE_IMAGE,
    ) -> list[dict[str, Any]]:
        """Tier-2 koşumunu çalıştırır — SPIKE: gerçek **tek** senaryo (§2e).

        Kanıtlı boot reçetesini kodlar (artifacts/a6_bridge_smoke_keylines.txt,
        2026-12-18) ve boot sonrası MAVLink telemetriyi yakalar:

        1. **Senaryo seçimi:** İlk senaryo koşulur (sıra kuyruğu LPT benzeri
           dengeleme planlanmıştır; spike'ta tek öğe vardır).
        2. **Boot:** ``docker run --rm`` + host PX4 ağacı mount + PATH öne ek
           ``px4-rc.mavlink`` override (``-t $MAVLINK_PARTNER_IP``) +
           ``sitl_run.sh f16u LSZH`` (SYS_AUTOSTART=22000). Boot kanıt satırı
           ``Simulator connected on TCP port 4560`` beklenir.
        3. **Telemetri:** UDP 14540 (onboard) + 14550 (GCS) dinlenir; ham
           datagram baytları ``.bin``'e, çözümlenen mesajlar tip başına
           sayaca yazılır (pymavlink — ``[sim]`` extra, tembel import).
        4. **Kapanış:** Yalnızca kendi konteynerimiz ``docker stop`` ile
           durdurulur; docker daemon/motoruna hiçbir işlem yapılmaz.
        5. **Özet:** ``tier2_run`` JSON'u (başlangıç/bitiş, süre, boot kanıt
           satırları, mesaj sayıları, sn/uçuş kalibrasyonu) ve keyline
           dosyası ``out_dir`` altına yazılır; kayıt listesi döner.

        Notlar (bilinçli spike sınırı — plan §2e): ``aircraft_xml_path`` ve
        ``autopilot_candidates`` bu sürümde kullanılmaz (F-16U model paketi
        host ağacında kurulu; görev komutlama sonraki daldadır). Eşzamanlılık
        1'e sıkıştırılır (Docker VM 5 GiB).

        Args:
            scenarios: Senaryo kayıtları (scenario sözleşmesi, A3 çıktısı);
                ilk öğe uçurulur.
            aircraft_xml_path: JSBSim gövde XML'inin yolu (spike'ta kullanılmaz).
            autopilot_candidates: Aday otopilot tanımları (spike'ta kullanılmaz).
            out_dir: Çıktı dizini; ``None`` → ``<cwd>/artifacts/a6_tier2_spike``.
            capture_s: MAVLink dinleme süresi (saniye; 60–120 bandı önerilir).
            boot_timeout_s: Boot kanıt satırı için üst süre (saniye).
            image: Köprü imajı (varsayılan kanıtlı ``px4dev-jsbsim:v1``).

        Returns:
            Koşum başına kayıt sözlükleri (spike'ta tam bir öğe):
            ``scenario_id``, ``tier="tier2"``, ``status``
            (``success|partial|failure``), süre alanları, ``telemetry_ref``
            (yalnızca ``artifacts/`` altı), ``msg_counts``, boot/telemetri
            alt raporları, ``sec_per_flight`` kalibrasyonu.

        Raises:
            ImportError: pymavlink kurulu değilse (``px4_sitl._lazy`` mesajı:
                ``pip install -e '.[sim]'``).
            FileNotFoundError: Host PX4 ağacında ``px4-rc.mavlink`` yoksa.
        """
        if not scenarios:
            return []
        scenario = dict(scenarios[0])
        require_capture_deps()  # pymavlink yoksa boot'tan ÖNCE Türkçe ImportError
        scenario_id = _safe_slug(str(scenario.get("scenario_id", "oneshot")))
        out_root = Path(out_dir) if out_dir is not None else _default_out_dir()
        stamp = _dt.datetime.now().strftime("%H%M%S")
        run_dir = out_root / f"run_{stamp}_{scenario_id}"
        run_dir.mkdir(parents=True, exist_ok=True)

        px4_root = self.px4_dir.strip() or str(Path.home() / "PX4-Autopilot")
        record: dict[str, Any] = {
            "scenario_id": scenario_id,
            "tier": "tier2",
            "spike": True,
            "started_at": _now_iso(),
            "px4_dir": px4_root,
            "image": image,
            "sys_autostart": AIRFRAME_SYS_AUTOSTART,
            "capture_ports": list(MAVLINK_CAPTURE_PORTS),
        }

        tree_issues = check_host_tree(px4_root)
        if tree_issues:
            record["status"] = "failure"
            record["failure_reasons"] = ["host_tree_incomplete"]
            record["notes"] = tree_issues
            record["ended_at"] = _now_iso()
            try:
                record["telemetry_ref"] = run_dir.relative_to(Path.cwd()).as_posix()
            except ValueError:
                record["telemetry_ref"] = run_dir.resolve().as_posix()
            _write_run_artifacts(run_dir, out_root, record, BootReport())
            return [record]
        bind_plan = probe_bind_conflicts(tuple(MAVLINK_CAPTURE_PORTS))
        busy = [str(port) for port, free in bind_plan.items() if not free]
        notes: list[str] = []
        if busy:
            notes.append(
                f"UDP {', '.join(busy)} ana makinede DOLU görünüyor (ön işaret; "
                "QGC benzeri bir dinleyici telemetriyi gölgeleyebilir)"
            )

        override_path = write_mavlink_override(px4_root, run_dir / "override")
        record["mavlink_override"] = Path(override_path).name
        container_name = f"a6-tier2-{_safe_slug(scenario_id, 'run')}-{stamp}"
        argv = build_run_argv(px4_root, run_dir / "override", container_name, image=image)
        started_wall = time.monotonic()
        boot_report, proc, _lines = boot_and_watch(
            argv, run_dir / "boot.log", boot_timeout_s
        )
        record["boot"] = boot_report.as_dict()
        if not boot_report.boot_ok and not boot_report.notes:
            notes.append("Boot kanıt satırı gelmedi; telemetri yakalama atlandı.")

        capture = None
        if boot_report.boot_ok:
            try:
                capture = capture_ports(float(capture_s), run_dir, MAVLINK_CAPTURE_PORTS)
                record["capture"] = capture.as_dict()
                save_capture_json(capture, run_dir / "telemetry_summary.json")
            except OSError as exc:
                notes.append(f"UDP yakalama hatası: {exc}")

        stopped = stop_container(container_name)
        try:
            proc.wait(timeout=45)
        except subprocess.TimeoutExpired:
            notes.append("docker run süreci stop sonrası 45 sn'de kapanmadı (terminate).")
        if proc.poll() is None:
            proc.terminate()
            with contextlib.suppress(Exception):
                proc.wait(timeout=15)
        record["returncode"] = int(proc.returncode) if proc.returncode is not None else -1
        record["container_stopped"] = bool(stopped)
        record["ended_at"] = _now_iso()
        total_wall = time.monotonic() - started_wall
        record["total_wall_s"] = round(total_wall, 2)
        record["sec_per_flight"] = round(total_wall, 2)  # 1 senaryo / koşum (P7 ilk veri)
        if boot_report.boot_ok and capture is not None:
            effective = max(capture.effective_duration_s, 1e-6)
            record["sample_rate_hz"] = round(capture.total_frames() / effective, 1)
            status = "success" if capture.total_frames() > 0 else "partial"
        elif boot_report.boot_ok:
            status = "partial"
        else:
            status = "failure"
        record["status"] = status
        if status == "failure":
            record["failure_reasons"] = ["boot_failed"]
        if notes:
            record["notes"] = notes
        try:
            record["telemetry_ref"] = run_dir.relative_to(Path.cwd()).as_posix()
        except ValueError:
            record["telemetry_ref"] = run_dir.resolve().as_posix()

        _write_run_artifacts(run_dir, out_root, record, boot_report)
        return [record]

    def check_px4_install(self) -> list[str]:
        """PX4-Autopilot kurulum ön koşullarını denetler; eksikleri listeler.

        Gerçek dosya sistemi denetimi yapılır (plan.md §10 risk 1, Faz 0
        erken doğrulaması):

        * ``px4_dir`` boş mu / mevcut bir dizin mi?
        * Kökünde ``Makefile`` var mı?
        * ``Platforms/PX4-SITL`` klasörü var mı?
        * ``use_wsl=False`` ise ana makinede ``make`` var mı
          (``shutil.which``)? WSL2 modunda bu denetim WSL tarafına
          devredilir (derleme araçları WSL dağıtımının içindedir).

        Returns:
            Türkçe eksiklik mesajlarının listesi; boş liste "temel kurulum
            hazır" anlamına gelir (JSBSim köprüsünün kurulması Faz 1'de ayrı
            bir adımdır).
        """
        issues: list[str] = []
        trimmed = self.px4_dir.strip()
        if not trimmed:
            issues.append(
                "px4_dir boş: PX4-Autopilot kök dizini yapılandırılmamış "
                "(Tier2Runner.from_config ile 'px4_dir' anahtarını verin)"
            )
            return issues
        px4_root = Path(trimmed)
        if not px4_root.is_dir():
            issues.append(f"px4_dir mevcut bir dizin değil: {px4_root}")
            return issues
        makefile = px4_root / "Makefile"
        if not makefile.is_file():
            issues.append(f"PX4 Makefile bulunamadı: {makefile}")
        sitl_dir = px4_root / "Platforms" / "PX4-SITL"
        if not sitl_dir.is_dir():
            issues.append(f"PX4-SITL platform klasörü bulunamadı: {sitl_dir}")
        if not self.use_wsl and shutil.which("make") is None:
            issues.append(
                "Ana makinede 'make' bulunamadı (PATH); PX4 derlemesi için gerekli "
                "(use_wsl=True ise bu denetim WSL tarafına devredilir)"
            )
        return issues


def _now_iso() -> str:
    """Yerel saatle ISO-8601 zaman damgası (saniye çözünürlük)."""
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _write_run_artifacts(
    run_dir: Path,
    out_root: Path,
    record: dict[str, Any],
    boot_report: BootReport,
) -> None:
    """Run dizinine ``tier2_run`` özeti + keyline dosyasını yazar.

    Args:
        run_dir: Koşum çıktı dizini (boot.log, raw*.bin, override/ içinde).
        out_root: Üst çıktı kökü (son özet buraya da kopyalanır).
        record: ``run`` kaydı (doldurulmuş hâliyle yazılır).
        boot_report: Boot raporu (argv kanıtı buraya yazılır).
    """
    payload = {
        "tier2_run": record,
        "boot": boot_report.as_dict(),
        "argv": boot_report.argv,
    }
    summary_path = run_dir / "tier2_run_summary.json"
    summary_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    keyline_path = run_dir / "keylines.txt"
    capture_dict = record.get("capture") or {}
    if capture_dict:
        top = ", ".join(
            f"{name}={count}"
            for name, count in list(capture_dict.get("total_messages_by_type", {}).items())[:6]
        )
        telemetri_note = f"telemetri: {capture_dict.get('total_frames', 0)} çerçeve ({top})"
    else:
        telemetri_note = "telemetri: yok (boot kanıtı gelmedi ya da UDP yakalanamadı)"
    keyline_path.write_text(
        "\n".join(
            [
                *[f"{name}: {'BULUNDU' if ok else 'yok'}" for name, ok in boot_report.keylines.items()],
                telemetri_note,
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    out_root.mkdir(parents=True, exist_ok=True)
    try:  # son özeti kökte de göster (son koşum kanıtı — önceki koşumlar korunur)
        (out_root / "tier2_run_summary.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        pass


# CLI ----------------------------------------------------------------------
#: Kısa CLI açıklaması (Türkçe; ``python -m px4_sitl.sitl --help``).
_CLI_DESCRIPTION = (
    "A6 Tier-2 spike: tek senaryoyu gerçek PX4 SITL + JSBSim F-16U ile uçur, "
    "MAVLink telemetrisini yakala ve tier2_run özeti üret "
    "(docs/w4_five_agent_plan.md §2e)."
)


def _load_scenario_file(path: str | Path) -> dict[str, Any]:
    """Senaryo JSON'unu yükler; liste ise ilk öğeyi seçer.

    Args:
        path: ``artifacts/arch_chain4/gen0_run/scenarios.json`` tarzı dosya
            (tek nesne ya da senaryo listesi).

    Returns:
        Tek senaryo sözlüğü.

    Raises:
        FileNotFoundError: Dosya yoksa.
        ValueError: JSON boş liste ya da nesne değilse.
    """
    source = Path(path)
    data = json.loads(source.read_text(encoding="utf-8"))
    if isinstance(data, list):
        if not data:
            raise ValueError(f"Senaryo dosyası boş liste: {source}")
        return dict(data[0])
    if isinstance(data, dict):
        return dict(data)
    raise ValueError(f"Senaryo dosyası nesne/liste olmalı: {source}")


def _setup_console_utf8() -> None:
    """Windows konsolunu bu süreç için UTF-8'e alır (kozmik; yönetici gerekmez)."""
    if os.name == "nt":
        with contextlib.suppress(Exception):
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)  # UTF-8 kod sayfası
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _cli(argv: list[str] | None = None) -> int:
    """``python -m px4_sitl.sitl`` CLI yolu (spike one-shot).

    Args:
        argv: Komut satırı argümanları (``None`` → ``sys.argv[1:]``).

    Returns:
        Çıkış kodu: 0 = boot + telemetri; 1 = boot/telemetri başarısız;
        2 = kullanım hatası.
    """
    parser = argparse.ArgumentParser(prog="python -m px4_sitl.sitl", description=_CLI_DESCRIPTION)
    parser.add_argument(
        "--one-shot",
        metavar="SCENARIO_JSON",
        required=True,
        help="Tek senaryo JSON'u (liste ise ilk öğe; ör. artifacts/arch_chain4/gen0_run/scenarios.json)",
    )
    parser.add_argument(
        "--out-dir",
        default=None,
        help="Çıktı dizini (varsayılan: <cwd>/artifacts/a6_tier2_spike)",
    )
    parser.add_argument(
        "--px4-dir",
        default=str(Path.home() / "PX4-Autopilot"),
        help="Host PX4-Autopilot kökü (varsayılan: %%USERPROFILE%%\\PX4-Autopilot)",
    )
    parser.add_argument(
        "--capture-s",
        type=float,
        default=DEFAULT_CAPTURE_S,
        help=f"MAVLink dinleme süresi sn (varsayılan {DEFAULT_CAPTURE_S:.0f}; 60–120 bandı)",
    )
    parser.add_argument(
        "--boot-timeout-s",
        type=float,
        default=DEFAULT_BOOT_TIMEOUT_S,
        help=f"Boot kanıt satırı üst süresi sn (varsayılan {DEFAULT_BOOT_TIMEOUT_S:.0f})",
    )
    parser.add_argument(
        "--image",
        default=PX4_BRIDGE_IMAGE,
        help=f"Köprü imajı (varsayılan {PX4_BRIDGE_IMAGE})",
    )
    args = parser.parse_args(argv)

    try:
        scenario = _load_scenario_file(args.one_shot)
    except (OSError, ValueError) as exc:
        print(f"HATA: senaryo dosyası okunamadı: {exc}")
        return 2

    runner = Tier2Runner.from_config({"concurrency": 1, "px4_dir": args.px4_dir})
    try:
        records = runner.run(
            [scenario],
            aircraft_xml_path="",
            autopilot_candidates=[],
            out_dir=args.out_dir,
            capture_s=args.capture_s,
            boot_timeout_s=args.boot_timeout_s,
            image=args.image,
        )
    except ImportError as exc:
        print(f"HATA: {exc}")
        return 1
    record = records[0] if records else {}
    status = str(record.get("status", "failure"))
    print("=== A6 Tier-2 spike koşumu (tek senaryo) ===")
    print(f"Senaryo        : {record.get('scenario_id')}")
    print(f"Durum          : {status}")
    print(f"Boot kanıtı    : {'VAR' if record.get('boot', {}).get('boot_ok') else 'YOK'} "
          f"({record.get('boot', {}).get('boot_wait_s', 0)} sn)")
    counts = record.get("capture", {}).get("total_messages_by_type", {})
    if isinstance(counts, dict) and counts:
        top = ", ".join(f"{name}={count}" for name, count in list(counts.items())[:6])
        print(f"Telemetri      : frames={record.get('capture', {}).get('total_frames')} ({top})")
    print(f"sn/uçuş        : {record.get('sec_per_flight')} (P7 ilk kalibrasyon verisi)")
    out_dir = record.get("telemetry_ref") or ""
    print(f"Çıktı dizini   : {out_dir or '(yazılamadı)'}")
    return 0 if status == "success" else 1


if __name__ == "__main__":
    _setup_console_utf8()
    raise SystemExit(_cli())
