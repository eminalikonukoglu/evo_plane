"""A6 — MAVLink UDP telemetri yakalama (Tier-2 spike, docs/w4_five_agent_plan.md §2e).

Konteynerde boot eden gerçek PX4 SITL'ın **unicast** MAVLink telemetrisini
Windows ana makinesinde yakalar:

* ``UDP 14540`` — onboard/API bağlantısı (``px4-rc.mavlink``: ``-m onboard
  -o 14540``; yerel dinleme portu 14580),
* ``UDP 14550`` — GCS bağlantısı (``px4-rc.mavlink`` GCS öbeği; yerel dinleme
  portu 18570 ve zorunlu akışlar: ``LOCAL_POSITION_NED``, ``ATTITUDE``,
  ``GLOBAL_POSITION_INT``, ``ATTITUDE_QUATERNION``, ``POSITION_TARGET_LOCAL_NED``,
  ``SERVO_OUTPUT_RAW_0``, ``RC_CHANNELS`` — 50/20 Hz ``mavlink stream``).

Trafik yöntemi: PX4 MAVLink uçları partner adresini **yalnızca başlangıçta**
belirler (``mavlink_main.cpp:1197-1202`` varsayılan 127.0.0.1; gelen paketten
öğrenme yoktur) — bu nedenle ``px4_sitl.container_boot`` konteynerde PATH öne
eklenen ``px4-rc.mavlink`` override'ıyla her ``mavlink start`` satırına
``-t $MAVLINK_PARTNER_IP`` ekler; ana makine tarafı yalnızca dinler.

Kaldırım kuralı: bu modülün import'u **yalnızca stdlib** kullanır;
``pymavlink`` (pyproject ``[sim]`` extra — CI kurmaz) ``_lazy.require_pymavlink``
ile koşum anında yüklenir. Ham kayıt: UDP datagram baytları uç başına ``.bin``
dosyasına yazılır (artifacts/a6_tier2_spike/ — plan.md §14.4 yayın kuralı).

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir.
"""

from __future__ import annotations

import datetime as _dt
import json
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["CAPTURE_PORTS", "CaptureResult", "PortStats", "capture_ports"]

#: Tier-2 spike'ın dinlediği MAVLink UDP portları (onboard 14540, GCS 14550).
CAPTURE_PORTS: tuple[int, ...] = (14540, 14550)

#: Tek recvfrom tamponu (MAVLink datagramları küçüktür; 4096 güvenli büyüklük).
_RECV_BUFFER = 4096

#: Socket recv zamanaşımı (stop_event'e duyarlı yumuşak döngü için sn).
_RECV_TIMEOUT_S = 0.5

#: Özet örnek alanlarının tutulduğu mesaj tipleri (mimari notun eşleme tablosu
#: için son mesaj saklanır; tamamı sözlükte JSON'a düşebilir).
_SAMPLE_TYPES: frozenset[str] = frozenset(
    {
        "HEARTBEAT",
        "ATTITUDE",
        "ATTITUDE_QUATERNION",
        "LOCAL_POSITION_NED",
        "GLOBAL_POSITION_INT",
        "POSITION_TARGET_LOCAL_NED",
        "SERVO_OUTPUT_RAW_0",
        "RC_CHANNELS",
        "VFR_HUD",
        "STATUSTEXT",
        "COMMAND_ACK",
    }
)


def _utc_now_iso() -> str:
    """Şu anki UTC zamanını ISO-8601 metni olarak döndürür."""
    return _dt.datetime.now(_dt.UTC).isoformat(timespec="milliseconds")


@dataclass(slots=True)
class PortStats:
    """Tek UDP portunun yakalama istatistiği.

    Attributes:
        port: Dinlenen UDP portu (örn. 14540).
        packets: Alınan UDP datagram sayısı (MAVLink çerçeve sayısından
            bağımsız; tek datagramda birden çok çerçeve olabilir).
        bytes_total: Alınan toplam bayt (ham kayıt boyutuyla birebir).
        frames: Başarıyla çözümlenen MAVLink çerçeve sayısı.
        parse_errors: Çözümlenemeyen çerçeve/bozuk bayt sayısı.
        counts: Mesaj tipi → adet eşlemesi (sıralı rapor için).
        first_frame_at / last_frame_at: İlk/son çerçevenin yerel UTC zamanı.
        samples: ``_SAMPLE_TYPES`` altındaki tipler için son mesaj alanları.
        raw_path: Ham datagram kaydının yazıldığı ``.bin`` yolu (boş = yazılamadı).
    """

    port: int
    packets: int = 0
    bytes_total: int = 0
    frames: int = 0
    parse_errors: int = 0
    bind_ok: bool = True
    counts: dict[str, int] = field(default_factory=dict)
    first_frame_at: str = ""
    last_frame_at: str = ""
    samples: dict[str, dict[str, Any]] = field(default_factory=dict)
    raw_path: str = ""

    def observe(self, msg: Any, now_text: str) -> None:
        """Çözümlenmiş bir MAVLink mesajını istatistiğe işler.

        Args:
            msg: pymavlink mesaj nesnesi (``get_type``/``to_dict`` arayüzlü).
            now_text: Mesajın yakalandığı anın ISO metni.
        """
        mtype = msg.get_type()
        self.frames += 1
        self.counts[mtype] = self.counts.get(mtype, 0) + 1
        self.last_frame_at = now_text
        if not self.first_frame_at:
            self.first_frame_at = now_text
        if mtype in _SAMPLE_TYPES:
            try:
                self.samples[mtype] = msg.to_dict()
            except (AttributeError, TypeError, ValueError):  # alan dönüşümü tehlikesi
                self.samples[mtype] = {"get_type": mtype}

    def as_dict(self) -> dict[str, Any]:
        """İstatistiği JSON'a uygun düz sözlüğe çevirir (port anahtarlı)."""
        return {
            "port": self.port,
            "packets": self.packets,
            "bytes_total": self.bytes_total,
            "frames": self.frames,
            "parse_errors": self.parse_errors,
            "bind_ok": self.bind_ok,
            "counts": dict(sorted(self.counts.items(), key=lambda kv: -kv[1])),
            "first_frame_at": self.first_frame_at,
            "last_frame_at": self.last_frame_at,
            "samples": self.samples,
            "raw_path": self.raw_path,
        }


@dataclass(slots=True)
class CaptureResult:
    """Çok portlu yakalamanın toplu sonucu (tier2_run özetinin telemetri yarısı)."""

    started_at: str = ""
    ended_at: str = ""
    planned_duration_s: float = 0.0
    effective_duration_s: float = 0.0
    ports: dict[int, PortStats] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def total_frames(self) -> int:
        """Tüm portların toplam çözümlenmiş çerçeve sayısını döndürür."""
        return sum(stats.frames for stats in self.ports.values())

    def total_messages_by_type(self) -> dict[str, int]:
        """Tüm portların mesaj sayaçlarını birleştirir (azalan sıralı)."""
        merged: dict[str, int] = {}
        for stats in self.ports.values():
            for mtype, count in stats.counts.items():
                merged[mtype] = merged.get(mtype, 0) + count
        return dict(sorted(merged.items(), key=lambda kv: -kv[1]))

    def as_dict(self) -> dict[str, Any]:
        """Sonucu JSON'a uygun düz sözlüğe çevirir (port anahtarları metin)."""
        return {
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "planned_duration_s": round(self.planned_duration_s, 2),
            "effective_duration_s": round(self.effective_duration_s, 2),
            "total_frames": self.total_frames(),
            "total_messages_by_type": self.total_messages_by_type(),
            "ports": {str(port): stats.as_dict() for port, stats in sorted(self.ports.items())},
            "notes": list(self.notes),
        }


def require_capture_deps() -> None:
    """MAVLink yakalama bağımlılığını önden doğrular (fail-fast kapısı).

    ``Tier2Runner.run`` docker boot'tan ÖNCE çağırır: pymavlink kurulu
    değilse hiçbir konteyner işi başlamadan Türkçe ``ImportError`` yükselir
    (``px4_sitl._lazy.require_pymavlink`` mesajı: ``pip install -e '.[sim]'``).

    Raises:
        ImportError: pymavlink kurulu değilse.
    """
    _make_parser()


def _make_parser() -> Any:
    """pymavlink ``common`` lehçesiyle bir MAVLink ayrıştırıcı kurar.

    Parser-only kullanım: hiçbir şey göndermez (master ``None``); PX4'ün
    unicast akışlarını pasif çözer. ``common`` lehçesi HEARTBEAT/ATTITUDE/
    LOCAL_POSITION_NED dahil Tier-2 spike'ın beklediği tüm tipleri taşır.

    Returns:
        pymavlink ``MAVLink`` ayrıştırıcı nesnesi.

    Raises:
        ImportError: pymavlink kurulu değilse (``require_pymavlink`` mesajı).
    """
    from px4_sitl._lazy import require_pymavlink

    require_pymavlink()  # yoksa Türkçe ImportError — kapı tek yerden
    from pymavlink.dialects.v20 import common as mavdialect

    return mavdialect.MAVLink(None)


def _parse_error_type() -> tuple[type[BaseException], ...]:
    """pymavlink ayrıştırıcı hata sınıfını (ve yan istisnaları) döndürür.

    pymavlink 2.4.x'te ``MAVError`` üretilmiş dialekt modülünün İÇİNDE
    tanımlıdır (``dialects/v20/common.py``); ayrıştırma sırasında ayrıca
    ``struct.error``/``IndexError`` (kırpık çerçeve) da çıkabilir.
    Returns:
        Yakalanacak istisna sınıfları demeti.

    Raises:
        ImportError: pymavlink kurulu değilse (``require_pymavlink`` mesajı).
    """
    from px4_sitl._lazy import require_pymavlink

    require_pymavlink()
    import struct as _struct

    from pymavlink.dialects.v20 import common as mavdialect

    return (mavdialect.MAVError, _struct.error, ValueError, TypeError, KeyError, IndexError)


def _listen_port(
    port: int,
    deadline: float,
    stop_event: threading.Event,
    stats: PortStats,
    raw_path: Path,
) -> None:
    """Tek UDP portunu dinleyen iş parçacığı gövdesi (bloklayan; thread'de koşar).

    Args:
        port: Dinlenecek UDP portu.
        deadline: ``time.monotonic`` ölçüsüyle bitiş anı.
        stop_event: Erken durdurma sinyali (docker stop vb.).
        stats: Doldurulacak ``PortStats``.
        raw_path: Ham datagram kaydının yazılacağı ``.bin`` yolu.
    """
    parser = _make_parser()
    parse_errors_types = _parse_error_type()
    try:
        with raw_path.open("wb") as handle:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", port))
                sock.settimeout(_RECV_TIMEOUT_S)
                while time.monotonic() < deadline and not stop_event.is_set():
                    try:
                        chunk, _addr = sock.recvfrom(_RECV_BUFFER)
                    except TimeoutError:
                        continue
                    except OSError:
                        break  # soket kapandı/ortam kapattı — sessiz bitiş
                    stats.packets += 1
                    stats.bytes_total += len(chunk)
                    handle.write(chunk)
                    try:
                        messages = parser.parse_buffer(chunk) or []
                    except parse_errors_types:
                        stats.parse_errors += 1
                        messages = []
                    now_text = _utc_now_iso()
                    for msg in messages:
                        stats.observe(msg, now_text)
            finally:
                handle.flush()
                sock.close()
    except OSError:
        stats.bind_ok = False  # bind/log yazımı başarısız — sıfır çerçeve dürüst kayıt


def capture_ports(
    duration_s: float,
    raw_dir: str | Path,
    ports: tuple[int, ...] = CAPTURE_PORTS,
    stop_event: threading.Event | None = None,
) -> CaptureResult:
    """Verilen UDP portlarını ``duration_s`` boyunca dinler ve kaydeder.

    Her port için ayrı iş parçacığı açılır (eşzamanlılık=1 ilkesi koşum
    süreçlerine aittir; port başına hafif bir okuma parçacığı ağır yük
    değildir). Ham datagram baytları ``raw_dir`` altında
    ``raw_udp<port>.bin`` dosyalarına yazılır; çözümlenen mesajlar sayaç ve
    örnek alanları olarak ``CaptureResult``'ta toplanır.

    Args:
        duration_s: Dinleme süresi (saniye, duvar saati).
        raw_dir: Ham ``.bin`` kayıtlarının yazılacağı dizin (oluşturulur).
        ports: Dinlenecek UDP portları (varsayılan 14540 + 14550).
        stop_event: Erken durdurma; ``None`` ise yalnızca süre sayar.

    Returns:
        ``CaptureResult`` — istatistikler ve ham kayıt yolları dolu.

    Raises:
        ImportError: pymavlink kurulu değilse (``require_pymavlink`` mesajı).
        OSError: Port bind edilemezse (örn. QGC aynı portu tutuyorsa) — arayan
            karar verir; hata portun adıyla raporlanır.
    """
    directory = Path(raw_dir)
    directory.mkdir(parents=True, exist_ok=True)
    own_stop = stop_event if stop_event is not None else threading.Event()
    started_wall = time.monotonic()
    result = CaptureResult(
        started_at=_utc_now_iso(),
        planned_duration_s=float(duration_s),
    )

    threads: list[threading.Thread] = []
    for port in ports:
        stats = PortStats(port=port)
        raw_path = directory / f"raw_udp{port}.bin"
        stats.raw_path = str(raw_path)
        result.ports[port] = stats
        thread = threading.Thread(
            target=_listen_port,
            args=(port, started_wall + float(duration_s), own_stop, stats, raw_path),
            name=f"a6-mavlink-{port}",
            daemon=True,
        )
        threads.append(thread)
        thread.start()

    for thread in threads:
        thread.join()

    result.effective_duration_s = max(0.0, time.monotonic() - started_wall)
    result.ended_at = _utc_now_iso()
    return result


def probe_bind_conflicts(ports: tuple[int, ...] = CAPTURE_PORTS) -> dict[int, bool]:
    """UDP portlarının ana makinede bind edilebilirliğini ön-tarar (hızlı).

    Kısa ömürlü UDP soketleri bağlanıp kapatılır (``container._check_ports``
    ile aynı yöntem); UDP paylaşılır bağlanabildiğinden sonuç **ön işarettir**.
    Koşum öncesinde QGC gibi rakip dinleyicileri ana metinde belgelendirmek
    içindir.

    Args:
        ports: Sınanacak portlar (varsayılan 14540 + 14550).

    Returns:
        Port → ``True`` (büyük olasılıkla boş) eşlemesi.
    """
    import socket

    plan: dict[int, bool] = {}
    for port in ports:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", port))
                plan[port] = True
            finally:
                sock.close()
        except OSError:
            plan[port] = False
    return plan


def _json_default(value: Any) -> str:
    """``json.dump`` için son çare seri hale getirici (bytes vb.)."""
    return repr(value)


def save_capture_json(result: CaptureResult, path: str | Path) -> None:
    """``CaptureResult``'ı özet JSON dosyası olarak yazar (utf-8, girintili).

    Args:
        result: ``capture_ports`` çıktısı.
        path: Yazılacak JSON yolu (üst dizinler oluşturulur).
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"telemetry": result.as_dict()}
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default) + "\n",
        encoding="utf-8",
    )
