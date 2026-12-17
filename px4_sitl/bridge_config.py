"""A6 — Tier-2 JSBSim ↔ PX4 SITL köprü yapılandırması (plan.md §7, §2 karar 11/19/26).

Faz 1 köprü hazırlığının bağlantı/koşum parametre katmanı
(docs/jet_model_scan.md §5 madde 3: PX4 köprü haritası öncesi sözleşme).
``BridgeConfig``, JSBSim fizik süreci ile gerçek PX4 SITL süreci arasındaki
MAVLink UDP portlarını, simülasyon frekans/lockstep kararını ve PX4 hava aracı
(airframe) adını tek bir değiştirilemez (frozen) veri sınıfında taşır;
``launch_command`` bu yapılandırmadan **gerçek** PX4 başlatma komut dizesini
üretir — komut yalnızca üretilir, asla çalıştırılmaz (kurulum/koşum SABAH,
kullanıcı onayıyla).

Sahiplik (plan.md §14.2): yalnızca ``px4_sitl/`` klasörü A6'ya aittir.
Yalnızca standart kütüphane kullanılır (dataclasses).
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["BridgeConfig", "launch_command"]


@dataclass(frozen=True)
class BridgeConfig:
    """JSBSim ↔ PX4 SITL köprü bağlantı ve koşum parametreleri (değiştirilemez).

    Port haritası (PX4 SITL MAVLink varsayılanlarıyla hizalı):

    * ``hil_state_port=14560`` — PX4 → JSBSim köprüsü yönünde ``HIL_STATE`` /
      ``HIL_STATE_QUATERNION`` telemetri akışı ve köprünün aktüatör komutlarını
      taşıdığı kanal. 14540/14550'nin aksine HIL akışı sim köprüsüne özeldir;
      GCS/offboard trafiğiyle karışmaması için ayrı portta tutulur.
    * ``gcs_port=14550`` — GCS (ör. QGroundControl) MAVLink bağlantısı; Tier-2
      gözleminde kuyruk/kalkış izleri buradan izlenebilir.
    * 14540 (offboard/API/SDK varsayılanı) köprü için kullanılmaz — bilinçli
      olarak dışarıda bırakılmıştır (ROS 2/offboard deneysi Tier-2'nin işi
      değildir; plan.md §2 karar 11: platform "gerçek PX4 SITL").

    Frekans/lockstep gerekçesi — neden JSBSim 120 Hz ve ``lockstep=True``:

    * 120 Hz, JSBSim'in gerçek-zamanlı eşleşme senaryolarında (FlightGear
      köprüsü dahil) tarihsel olarak önerilen entegrasyon oranıdır; ~8.33 ms
      adım, jet sınıfı bir gövdede (F-16 → F-16U hattı, plan.md §2 karar 29)
      aerodinamik tablo çözünürlüğü ve kontrol yüzeyi aktüatör bandı için
      yeterlidir.
    * 120 Hz aynı zamanda 16 GB RAM'de 2–3 eşzamanlı PX4 süreci bütçesiyle
      (karar 26) uyumludur: daha yüksek oranlar çekirdek başına yükü şişirip
      eşzamanlılığın 2'ye düşmesine yol açar.
    * ``lockstep=True``: PX4'ün sim saatine kilitlenmesi köprü trafiğini
      deterministik yapar. Lockstep kapalıysa PX4 ana makine saatiyle serbest
      koşar; yük dalgalanmalarında JSBSim-PX4 arası telemetri kayar, aynı
      senaryonun tekrarı üretilemez — Tier-2'nin A7'ye (kök neden) verdiği
      telemetrinin karşılaştırılabilirliği bozulur. Bu nedenle varsayılan
      ``True``; ana PX4 ağacında lockstep'in varsayılan olduğu
      (``nolockstep.px4board``'un ayrı bir değişken olmasıyla doğrulanır)
      uyumludur. Yalnızca köprü smoke-test'inde bir tutarlılık sorunu
      görülürse kalibrasyonla tekrar değerlendirilir (Faz 1 hız kalibrasyonu,
      karar 13.3).

    Attributes:
        vehicle: PX4 airframe adı. Varsayılan ``f16u_jet``: A2'nin ``aircraft.xml``
            (F-16) çıktısına ve plan.md §2 karar 29'daki F-16U dönüşüm hattına
            işaret eden özel hava aracı kaydı; Faz 1'de PX4 ROMFS'a eklenir.
            Köprü etkin airframe'ler 14560'tan HIL akışını bekler.
        hil_state_port: PX4 → köprü HIL state MAVLink UDP portu (varsayılan 14560).
        gcs_port: GCS (QGroundControl) MAVLink UDP portu (varsayılan 14550).
        sim_rate_hz: JSBSim fizik entegrasyon frekansı (Hz); varsayılan 120.0.
        lockstep: PX4 SITL lockstep modu; sim saati kilitleme (varsayılan ``True``).
        use_wsl: Üretilen komutun WSL2 üzerinden sarmalanması (Windows
            orkestratör + WSL Tier-2 stratejisi, plan.md §10 risk 1).
        wsl_distro: Hedef WSL dağıtım adı; boş metin = ``wsl.exe`` varsayılan
            dağıtım (``-d`` bayrağı yazılmaz).
        px4_root: WSL (veya yerel) içindeki PX4-Autopilot kök dizini.

    Raises:
        ValueError: Port aralık dışıysa ya da ``sim_rate_hz`` pozitif değilse
            (``__post_init__`` doğrulaması; frozen sınıfa değer yazmaz).
    """

    vehicle: str = "f16u_jet"
    hil_state_port: int = 14560
    gcs_port: int = 14550
    sim_rate_hz: float = 120.0
    lockstep: bool = True
    use_wsl: bool = True
    wsl_distro: str = ""
    px4_root: str = "~/PX4-Autopilot"

    def __post_init__(self) -> None:
        """Alan değerlerini üretim öncesi doğrular (yazma yapmaz).

        Raises:
            ValueError: ``hil_state_port``/``gcs_port`` 1024–65535 aralığı
                dışındaysa veya ``sim_rate_hz`` pozitif değilse.
        """
        for name in ("hil_state_port", "gcs_port"):
            port = int(getattr(self, name))
            if not 1024 <= port <= 65535:
                raise ValueError(f"{name} 1024–65535 aralığında olmalı: {port}")
        if self.sim_rate_hz <= 0:
            raise ValueError(f"sim_rate_hz pozitif olmalı: {self.sim_rate_hz}")

    def hil_state_ep(self) -> str:
        """Köprünün dinleyeceği HIL state UDP uç nokta metnini döndürür.

        Returns:
            ``udp://:<port>`` biçiminde uç nokta (yerel dinleme).
        """
        return f"udp://:{self.hil_state_port}"

    def gcs_ep(self) -> str:
        """GCS hedef UDP uç nokta metnini döndürür.

        Returns:
            ``udp://<ana makine>:<port>`` biçiminde uç nokta.
        """
        return f"udp://localhost:{self.gcs_port}"


def launch_command(cfg: BridgeConfig) -> str:
    """Yapılandırmadan **gerçek** PX4 SITL başlatma komut dizesini üretir.

    Komut yalnızca dize olarak üretilir; çalıştırılmaz. Şablon, PX4'ün resmi
    JSBSim sim arka ucunun belgelenmiş biçimidir (docs.px4.io "JSBSim
    Simulation"): WSL modunda
    ``wsl.exe [-d <dağıtım>] bash -lc "cd <px4_root> && HEADLESS=1 make
    px4_sitl jsbsim_<vehicle>"``; yerel modda sarmalama yoktur. ``HEADLESS=1``
    görsel FlightGear penceresini kapatır (gece toplu koşum için zorunlu).
    Hisse senedi (stock) modeller: ``jsbsim_rascal`` (düzenlemeli uçak),
    ``jsbsim_quadrotor_x``, ``jsbsim_hexarotor_x``; ``f16u_jet`` gibi özel
    jet modeli Faz 1'de ``Tools/simulation/jsbsim`` altına kaydedilince aynı
    şablonla koşar. HIL/GCS portları ve frekans/lockstep eşleşmesi tek doğruluk
    kaynağı olarak bu sınıfta tutulur.

    Args:
        cfg: Köprü yapılandırması.

    Returns:
        Kopyala-yapıştır edilebilir komut dizesi.
    """
    make_cmd = (
        f"cd {cfg.px4_root} && HEADLESS=1 make px4_sitl jsbsim_{cfg.vehicle}"
    )
    if not cfg.use_wsl:
        return make_cmd
    distro_flag = f"-d {cfg.wsl_distro} " if cfg.wsl_distro else ""
    return f"wsl.exe {distro_flag}bash -lc \"{make_cmd}\""
