"""A6 — B2: F-16U JSBSim↔PX4 SITL köprü paketi reçetesi (salt-okunur plan üretici).

Bu modül, host'taki PX4 v1.18.0 kaynak ağacını **SALT OKUYARAK** F-16U modelini
gerçek PX4 SITL'de koşturacak köprü paketinin TAM kurulum reçetesini üretir.
Reçetenin üç katmanı:

1. ``BridgeRecipe`` — frozen veri sınıfı: model adı, SYS_AUTOSTART, kaynak/
   hedef XML yolları, init gövde dosyası içeriği ve beklenen ``make`` hedefi.
2. ``render_init_airframe`` / ``render_bridge_config_xml`` /
   ``render_install_commands`` — kurulumda **yazılacak** dosya içerikleri ve
   koşturulacak komut metinleri. Modül hiçbirini koşturmaz; kurulum SABAH,
   kullanıcı onayıyla yapılır (README "Kurulum disiplini" ilkesiyle aynı).
3. ``verify_recipe`` — planın şartlarını gerçek ağaca karşı denetler; yine
   salt-okunurdur (dosya yazmaz, make/docker çalıştırmaz).

Karar zinciri — her karar, PX4 v1.18.0 ağacının (git tag ``v1.18.0``,
``git describe --tags --always`` ile doğrulandı) aşağıdaki dosyalarından
satır referanslı kanıtlarla sabitlenmiştir; tahmin yoktur:

Kanıt 1 — make hedefi adı ve model listesi
    ``src/modules/simulation/simulator_mavlink/sitl_targets_jsbsim.cmake``:

    * satır 35-40: model listesi **hardcoded**tur (``rascal``, ``quadrotor_x``,
      ``hexarotor_x``, ``malolo``); glob ile üretilmez. Yeni bir modelin
      ``make px4_sitl jsbsim_<model>`` hedefi olabilmesi için bu listeye
      eklenmesi ZORUNLUDUR (satır 70 ``foreach(model ${models})``).
    * satır 49-52: airframe dosyaları ``*_jsbsim_*`` deseniyle glob'lanır;
      satır 78-79'da dosya adı ``<sys_autostart>_jsbsim_<model>``
      biçiminde çözülür → dosya adı hem SYS_AUTOSTART'ı hem model adını taşır.
    * satır 96: hedef adı ``jsbsim_${model}``; satır 97: "none" dünyası bile
      ``"LSZH"`` sahnesiyle koşar (varsayılan dünya = LSZH). Satır 103-104:
      açık dünya varyantı ``jsbsim_${model}__${world}``.
    * satır 90: airframe bulunamazsa yalnızca uyarı basılır; hedef yine
      üretilir — asıl bağ çalışma anında PX4 tarafında kurulur (kanıtta 4).
    * satır 63-68: varsayılan ``jsbsim`` hedefi rascal'a sabittir (satır 64);
      F-16U için ayrı hedef gereklidir.

Kanıt 2 — çalışma anı (sitl_run.sh)
    ``Tools/simulation/jsbsim/sitl_run.sh``:

    * satır 6-20: beş zorunlu argüman ``sitl_bin model world src_path
      build_path`` — cmake'in hedef komutlarıyla (Kanıt 1, satır 96-104)
      birebir eşleşir.
    * satır 44: ``export PX4_SIM_MODEL=jsbsim_${model}`` → PX4 tarafı
      airframe seçimi bu ortam değişkeniyle yapılır (Kanıt 4).
    * satır 49-66: model→JSBSim uçak adı eşlemesi **hardcoded case**'tir ve
      bilinmeyen modelde satır 62-64 ``exit 1`` ile çıkar. F-16U için bu
      case'e satır eklenmedikçe köprü hiç başlamaz (HEADLESS modda bile:
      kontrol, fgfs başlatılmadan önce işler).
    * satır 73: FlightGear uçak arama yolu
      ``Tools/simulation/jsbsim/jsbsim_bridge/models`` — model dizininin
      konumunun diskteki kanıtı (``models/Rascal``, ``models/quadrotor_x`` …).
    * satır 84: köprü ikilisi ``<model>`` (px4 tarafındaki kısa ad, örn.
      ``rascal``) ile çağrılır; ``-s scene/<world>.xml`` JSBSim başlangıç
      senaryosunu verir (ağaçta yalnız ``scene/LSZH.xml`` mevcut).

Kanıt 3 — köprünün uçak XML arama mantığı
    ``Tools/simulation/jsbsim/jsbsim_bridge`` (submodule):

    * ``src/main.cpp:47-50``: köprü, ilk argümanı (model adı) config dosyası
      olarak çözer: ``JSBSIM_ROOT_DIR/configs/<model>.xml``.
    * ``CMakeLists.txt:58``: ``JSBSIM_ROOT_DIR`` makrosu derleme anında
      köprü kaynak köküne sabitlenir → config dosyası köprünün kendi
      ``configs/`` dizininde OLMALIDIR.
    * ``src/jsbsim_bridge.cpp:97-149`` (``SetFdmConfigs``): satır 104-108 —
      config'te ``aircraft_directory`` yoksa varsayılan ``"models/" + model``;
      satır 112-116 — ``aircraft_model`` yoksa model adının kendisi.
      JSBSim uçak dosyası ``<aircraft_directory>/<aircraft_model>.xml``
      olarak yüklenir (satır 144-145); motor/sistem yolları uçak dizinine
      göredir (satır 127-128 ``SetEnginePath("Engines")`` /
      ``SetSystemsPath("systems")``). Diskteki rascal düzeni bu şablonu
      doğrular: ``models/Rascal/Rascal110-JSBSim.xml`` +
      ``models/Rascal/Engines/*.xml`` + ``models/Rascal/Systems/*``.
    * ``configs/rascal.xml:1-42``: config şablonu — ``aircraft_directory``
      (satır 3), ``aircraft_model`` (satır 4), ``tcp_port`` (satır 6-8) ve
      aktüatör kanal→``fcs/*`` eşlemesi (satır 21-42).
    * ``include/jsbsim_bridge.h:60`` (``kDefaultSITLTcpPort=4560``) ve
      ``include/mavlink_interface.h:55-58`` (14560 HIL UDP / 14550 GCS /
      14540 SDK) — ``bridge_config.py`` port kararlarıyla hizalı; PX4 yanı
      ``ROMFS/px4fmu_common/init.d-posix/px4-rc.mavlinksim:14,23``
      (``simulator_mavlink start -c $((4560+px4_instance))``) ile eşleşir.

Kanıt 4 — airframe dosyası: adlandırma, kayıt, sh biçemi
    * ``ROMFS/px4fmu_common/init.d-posix/rcS``: satır 44 —
      ``PX4_SYS_AUTOSTART`` ortam değişkeni verilirse onu kullanır; satır 56 —
      aksi hâlde airframes dizininde ``<digits>_${PX4_SIM_MODEL}`` adlı
      dosyadan numarayı çeker (dosya adı = SYS_AUTOSTART kaynağı; dosyanın
      içinde ``SYS_AUTOSTART`` satırı YOKTUR — ``1033_jsbsim_rascal``
      55 satırdır ve böyle bir satır içermez); satır 206 — airframe gövdesi
      ``airframes/<SYS_AUTOSTART>_*`` glob'uyla kaynaklanır → **AYNI numaraya
      sahip ikinci bir dosya (farklı son ek bile) param set'lerini çift
      uygular; numara kesinlikle benzersiz olmalıdır.**
    * ``ROMFS/px4fmu_common/init.d-posix/airframes/1033_jsbsim_rascal``
      (satır 1-55): biçem şablonu — ``#!/bin/sh`` açılışı, ``# @name …``
      yorum başlığı, ``. ${R}etc/init.d/rc.fw_defaults`` kaynak satırı
      (sabit kanat varsayılanları) ve ardından yalnızca ``param set-default``
      satırları. POSIX sh'dır (bashizm yok; rcS ``.`` ile kaynaklar).
      ``@type/@class`` etiketleri YOKTUR: ``Tools/px4airframes/srcparser.py``
      bu etiketleri zorunlu kılar (satır 416-427) ancak taralma yalnızca
      ``etc/init.d`` (ROMFS/CMakeLists.txt:150) ve
      ``ROMFS/px4fmu_common/init.d`` (px4_metadata.cmake:71) üzerinedir;
      ``init.d-posix`` bu taramaya girmez → jsbsim airframe'lerinde
      rascal/malolo gibi yalnız ``@name`` biçemi upstream-kanoniktir.
    * ``ROMFS/px4fmu_common/init.d-posix/airframes/CMakeLists.txt:34-130``:
      airframe dosyaları **glob'lanmaz, tek tek kaydedilir**
      (``px4_add_romfs_files``). Kayıtsız dosya ROMFS kopyasına girmez
      (tar→etc zinciri: ``ROMFS/CMakeLists.txt:120-136`` tar;
      140-165 ``${PX4_BINARY_DIR}/etc`` çıkarma + ``px_process_airframes.py``)
      → yeni airframe dosyası hem diske yazılmalı hem bu listeye
      eklenmelidir. Kayıt listesinde olmayan bir dosyanın varlığı derlemeyi
      bozmaz ama çalışma anında hiç görünmez.
    * Aynı ``CMakeLists.txt`` satır 52/55/59/70-71 ve 129-130: 1033/1036/
      3010/3011 jsbsim slotları DOLUDUR; 1040 ``1040_gazebo-classic_standard_
      vtol`` (satır 59) tarafından kullanılmaktadır — B2 görevinin "1040 boş
      mu?" sorusunun diskte doğrulanmış cevabı **HAYIR**'dır; satır 129-130'da
      resmi yedek aralık açıklaması vardır: ``# [22000, 22999] Reserve for
      custom models``. Bu nedenle modül, çakışmayı reddeder ve özel-model
      aralığını önerir (``find_free_airframe_id``).

Bu modülün sorumluluğu yalnızca ``px4_sitl/`` klasörüdür (plan.md §14.2, A6).
Stdlib dışı bağımlılık yoktur; Python ≥ 3.11 hedeflenir.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "CONTAINER_PX4_DIR",
    "CUSTOM_RANGE_END",
    "CUSTOM_RANGE_START",
    "MODEL_NAME",
    "TASK_SPEC_AIRFRAME_ID",
    "WORLD_DEFAULT",
    "BridgeRecipe",
    "BridgeTargets",
    "build_recipe",
    "find_free_airframe_id",
    "render_bridge_config_xml",
    "render_init_airframe",
    "render_install_commands",
    "scan_airframe_ids",
    "verify_recipe",
]

# --- Sabitler (her biri yukarıdaki kanıt maddelerine referanslıdır) ---------
#: B2 reçete görevinin istediği model adı (Kanıt 1: cmake glob deseni
#: ``*_jsbsim_*`` son eki; rcS:56 sed deseni ``<digits>_jsbsim_<model>``).
MODEL_NAME = "f16u"

#: Görev metninde istenen SYS_AUTOSTART adayı. Gerçek ağaçta 1040 DOLUDUR
#: (``airframes/CMakeLists.txt:59`` — ``1040_gazebo-classic_standard_vtol``;
#: ``rcS:206`` ``<id>_*`` glob çakışması). Bu nedenle varsayılan arama
#: ``find_free_airframe_id`` ile resmi özel-model aralığına yönelir.
TASK_SPEC_AIRFRAME_ID = 1040

#: Resmi özel-model yedek aralığı (``airframes/CMakeLists.txt:129-130``:
#: "# [22000, 22999] Reserve for custom models").
CUSTOM_RANGE_START = 22000
CUSTOM_RANGE_END = 22999

#: Varsayılan dünya/sahne (Kanıt 1: cmake satır 42-45 "worlds", satır 97
#: "none" hedefi bile LSZH sahnesiyle koşar; ağaçta yalnız scene/LSZH.xml var).
WORLD_DEFAULT = "LSZH"

#: Köprü MAVLink TCP portu (Kanıt 3: ``configs/rascal.xml:7``,
#: ``jsbsim_bridge.h:60``, ``px4-rc.mavlinksim:14,23``).
BRIDGE_TCP_PORT = 4560

#: Komut metinlerinde PX4 kök sabiti — container.py:84 mount yoluyla uyumlu
#: (``docker run -v <host>:/root/PX4-Autopilot``).
CONTAINER_PX4_DIR = "/root/PX4-Autopilot"

#: Kaynak XML'lerin konteynerdeki beklentisel stage dizini (host tarafındaki
#: ``artifacts/xml_preview/<varyant>`` klasörünün mount edileceği nokta).
SRC_STAGE_DIR_DEFAULT = "/root/f16u_src"

# PX4 ağacındaki kritik göreli yollar (kanıt dosyaları).
_REL_AIRFRAMES = Path("ROMFS/px4fmu_common/init.d-posix/airframes")
_REL_AIRFRAMES_CMAKELISTS = _REL_AIRFRAMES / "CMakeLists.txt"
_REL_SITL_RUN = Path("Tools/simulation/jsbsim/sitl_run.sh")
_REL_JSBSIM_BRIDGE = Path("Tools/simulation/jsbsim/jsbsim_bridge")
_REL_MODELS = _REL_JSBSIM_BRIDGE / "models"
_REL_CONFIGS = _REL_JSBSIM_BRIDGE / "configs"
_REL_SCENE = _REL_JSBSIM_BRIDGE / "scene"
_REL_SITL_TARGETS_CMAKE = Path("src/modules/simulation/simulator_mavlink/sitl_targets_jsbsim.cmake")

#: "Küçük/eksik ağaç" denetiminin yapı işaretleri: kök Makefile (site.py'ın
#: ``check_px4_install`` sözleşmesiyle uyumlu), posix rcS, JSBSim koşum
#: betiği ve köprü submodule'unun kaynak girişi (submodule'suz sığ klonu
#: reddetmek için; B2 ön koşulu: "sığ klon + tüm submodule'lar").
_PX4_TREE_MARKERS: tuple[Path, ...] = (
    Path("Makefile"),
    Path("ROMFS/px4fmu_common/init.d-posix/rcS"),
    _REL_SITL_RUN,
    _REL_JSBSIM_BRIDGE / "src" / "main.cpp",
)

# --- Veri sınıfları ----------------------------------------------------------


@dataclass(frozen=True)
class BridgeTargets:
    """Reçetenin PX4 ağacı içindeki hedef kopya/kayıt yolları (mutlak ``Path``).

    Alanların her biri Kanıt 1-4'te anlatılan zincire dayanır:

    * ``models_root`` — ``jsbsim_bridge/models``: ``sitl_run.sh:73`` (FG_AIRCRAFT)
      ve ``jsbsim_bridge.cpp:104-108`` (``aircraft_directory`` çözümü).
    * ``aircraft_xml`` — ``<model_dir>/<model>.xml``: ``jsbsim_bridge.cpp:144-145``
      (``SetAircraftPath`` + ``LoadModel``) ve diskteki rascal örneği
      (``models/Rascal/Rascal110-JSBSim.xml``).
    * ``engines_dir`` — ``<model_dir>/Engines``: ``jsbsim_bridge.cpp:127``
      (``SetEnginePath("Engines")``) + rascal disk düzeni
      (``models/Rascal/Engines/18x8.xml`` — uçak XML'i ``<engine file=…>`` ile
      ``Rascal110-JSBSim.xml:103`` atıfta bulunur).
    * ``systems_dir`` — ``<model_dir>/Systems``: rascal disk düzeni
      (``models/Rascal/Systems/110-autopilot.xml``); bizim ``gen_variant.xml``
      satır 290/295 ``<system file="pushback|hook">`` atfı yapar.
    * ``bridge_config_xml`` — ``configs/<model>.xml``: ``main.cpp:49`` +
      ``CMakeLists.txt:58`` (JSBSIM_ROOT_DIR makrosu).
    * ``airframes_dir`` / ``airframe_file`` — posix airframes dizini ve
      ``<id>_jsbsim_<model>`` dosyası (Kanıt 4).
    * ``airframes_cmakelists`` — kayıt listesi (Kanıt 4: tek-tek kayıt).
    * ``sitl_run_sh`` — case eki gereken betik (Kanıt 2, satır 49-66).
    * ``sitl_targets_cmake`` — models listesine ek gereken cmake (Kanıt 1,
      satır 35-40).
    * ``scene_world_xml`` — JSBSim başlangıç senaryosu (Kanıt 2, satır 84).
    """

    models_root: Path
    model_dir: Path
    aircraft_xml: Path
    engines_dir: Path
    engine_files: tuple[Path, ...]
    systems_dir: Path
    system_files: tuple[Path, ...]
    bridge_config_xml: Path
    airframes_dir: Path
    airframe_file: Path
    airframes_cmakelists: Path
    sitl_run_sh: Path
    sitl_targets_cmake: Path
    scene_world_xml: Path


@dataclass(frozen=True)
class BridgeRecipe:
    """F-16U köprü paketinin tam kurulum reçetesi (frozen).

    Attributes:
        model_name: PX4 tarafındaki kısa model adı (``f16u``); cmake hedef
            adının (``jsbsim_f16u``) ve ``PX4_SIM_MODEL`` değerinin
            (``jsbsim_f16u``) kaynağı (Kanıt 1-2).
        sys_autostart: Reçetede kullanılan airframe numarası. ``build_recipe``
            çakışma denetiminden geçen (boş) numarayı buraya yazar.
        requested_airframe_id: İstenen ilk numara (görev metninde 1040);
            çakışırsa ``sys_autostart`` farklılaşır ve ``id_resolution_note``
            gerekçeyi taşır.
        id_resolution_note: Numara çözümlemesinin insan-okur gerekçesi.
        px4_sim_model: rcS'e giren ortam değeri ``jsbsim_<model>``
            (``sitl_run.sh:44``, ``rcS:56``).
        airframe_file_name: ``<id>_jsbsim_<model>`` dosya adı (rcS:56 deseni).
        world: JSBSim sahne adı (varsayılan ``LSZH``; Kanıt 1/2).
        source_aircraft_xml: Bizim uçak XML'i (A2 çıktısı, ör. ``gen_variant.xml``).
        source_engine_xmls: Motor/itrüktör XML'leri (ör. ``F100-PW-229.xml``,
            ``direct.xml`` — uçak XML'i ``<engine file="F100-PW-229">`` ve
            ``<thruster file="direct">`` atıflarını yapar).
        source_systems_xmls: Uçak XML'inin ``<system file=…>`` atıflarının
            gerektirdiği sistem XML'leri (``Systems/*.xml``).
        paths: PX4 ağacı içindeki hedef yollar (:class:`BridgeTargets`).
        init_airframe_content: ``render_init_airframe`` çıktısı — kurulumda
            ``airframe_file`` yoluna yazılacak POSIX sh gövdesi.
        bridge_config_content: ``render_bridge_config_xml`` çıktısı — köprünün
            ``configs/<model>.xml`` dosyasının içeriği.
        make_target: Beklenen make hedefi ``jsbsim_<model>`` (Kanıt 1, satır
            96). Hedef, models listesi güncellenip cmake yeniden
            yapılandırıldıktan sonra var olur.
        px4_dir: Reçetenin üretildiği PX4 kaynak kökü.
        px4_root_in_shell: Komut metinlerindeki PX4 kökü (Docker mount yolu
            ``/root/PX4-Autopilot``; container.py:84 ile uyumlu).
    """

    model_name: str
    sys_autostart: int
    requested_airframe_id: int
    id_resolution_note: str
    px4_sim_model: str
    airframe_file_name: str
    world: str
    source_aircraft_xml: Path
    source_engine_xmls: tuple[Path, ...]
    source_systems_xmls: tuple[Path, ...]
    paths: BridgeTargets
    init_airframe_content: str
    bridge_config_content: str
    make_target: str
    px4_dir: Path
    px4_root_in_shell: str


# --- PX4 ağacı taraması (salt-okunur yardımcılar) ---------------------------


def _check_px4_tree(px4_dir: str | os.PathLike[str]) -> Path:
    """PX4 kaynak ağacının varlığını ve yeterliliğini salt-okunur doğrular.

    "Yetersiz ağaç" tanımı: kök dizin yok ya da ``_PX4_TREE_MARKERS``
    işaretlerinden biri eksik (kök Makefile; posix ``rcS``; ``sitl_run.sh``;
    ``jsbsim_bridge/src/main.cpp``). Submodule'suz sığ klon, köprü kaynağı
    olmadığı için reddedilir (B2 ön koşulu: "sığ klon + tüm submodule'lar").

    Args:
        px4_dir: PX4-Autopilot depo kökü.

    Returns:
        Çözümlenmiş (mutlak) kök ``Path``.

    Raises:
        ValueError: Kök dizin yok ya da işaret dosyalarından biri eksikse
            (Türkçe mesaj, eksiklerin listesiyle).
    """
    root = Path(px4_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(
            f"PX4 kaynak ağacı bulunamadı: '{px4_dir}'. "
            "B2 ön koşulu: %USERPROFILE%\\PX4-Autopilot (sığ klon + tüm submodule'lar)."
        )
    missing = [str(rel) for rel in _PX4_TREE_MARKERS if not (root / rel).exists()]
    if missing:
        raise ValueError(
            f"PX4 kaynak ağacı eksik/küçük görünüyor: '{root}' "
            f"(beklenen işaretler bulunamadı: {', '.join(missing)}). "
            "Depo kökünü mi gösteriyorsunuz? Submodule'lar eksikse: "
            "git submodule update --init --recursive"
        )
    return root


def scan_airframe_ids(px4_dir: str | os.PathLike[str]) -> dict[int, list[str]]:
    """posix airframes dizinindeki ``<id>_<ad>`` dosyalarını salt-okunur tarar.

    Dosya adı deseni ``^[0-9]+_(.+)$``: numara öneki SYS_AUTOSTART kaynağıdır
    (``rcS:56`` — sed ``'^\\([0-9][0-9]*\\)_'${PX4_SIM_MODEL}'$'``) ve ``rcS:206``
    ``<SYS_AUTOSTART>_*`` glob'u numara önekine göre kaynaklanır. ``.post``
    uzantılı dosyalar da numara taşır (cmake satır 55-59 bu dosyaları model
    eşlemesinden çıkarır ama ``rcS:206`` glob'u ``.post``'u da kapsar) — bu
    yüzden çakışma denetimi uzantıdan bağımsız çalışır.

    Args:
        px4_dir: PX4-Autopilot depo kökü.

    Returns:
        ``{numara: [dosya_adı, …]}`` sözlüğü (artan numara sırasıyla).
    """
    root = _check_px4_tree(px4_dir)
    airframes = root / _REL_AIRFRAMES
    found: dict[int, list[str]] = {}
    pattern = re.compile(r"^(\d+)_(.+)$")
    for entry in sorted(airframes.iterdir()):
        m = pattern.match(entry.name)
        if m is not None:
            found.setdefault(int(m.group(1)), []).append(entry.name)
    return dict(sorted(found.items()))


def _registered_airframe_ids(px4_dir: Path) -> set[int]:
    """``airframes/CMakeLists.txt`` kayıt listesindeki numaraları okur.

    ROMFS zinciri dosyaları glob'lamaYIP kaydettirir (Kanıt 4):
    ``px4_add_romfs_files(...)`` çağrısındaki her satır
    ``<numara>_<ad>[.post]`` desenli olabilir. Kayıtlı ama diske yazılmamış
    bir numara cmake'i ``FATAL_ERROR`` ile düşürür (``ROMFS/CMakeLists.txt:
    66-68``); diskte olan ama kayıtsız bir numara ise ROMFS kopyasına girmez
    (çalışma anında görünmez). İki durum da "dolu" sayılır.
    """
    cmakelists = px4_dir / _REL_AIRFRAMES_CMAKELISTS
    ids: set[int] = set()
    pattern = re.compile(r"^\s*(\d+)_")
    for line in cmakelists.read_text(encoding="utf-8", errors="replace").splitlines():
        m = pattern.match(line)
        if m is not None:
            ids.add(int(m.group(1)))
    return ids


def find_free_airframe_id(
    px4_dir: str | os.PathLike[str],
    *,
    preferred: int = TASK_SPEC_AIRFRAME_ID,
) -> int:
    """İlk **boş** airframe numarasını döndürür (salt-okunur).

    Arama sırası: önce ``preferred`` (görevin 1040 adayı), sonra resmi özel-
    model yedek aralığı 22000-22999 (``airframes/CMakeLists.txt:129-130``).
    "Boş" tanımı: numara, ne airframes dizinindeki hiçbir dosyada
    (``scan_airframe_ids``) ne de CMakeLists kayıt listesinde
    (``_registered_airframe_ids``) geçmez.

    Args:
        px4_dir: PX4-Autopilot depo kökü.
        preferred: Tercih edilen ilk numara (varsayılan görev adayı 1040).

    Returns:
        Boş bir numara.

    Raises:
        ValueError: Tercih edilen ve tüm özel-model aralığı doluysa.
    """
    root = _check_px4_tree(px4_dir)
    taken = set(scan_airframe_ids(root)) | _registered_airframe_ids(root)
    if preferred not in taken:
        return preferred
    for candidate in range(CUSTOM_RANGE_START, CUSTOM_RANGE_END + 1):
        if candidate not in taken:
            return candidate
    raise ValueError(
        f"Hem {preferred} hem {CUSTOM_RANGE_START}-{CUSTOM_RANGE_END} "
        "(resmi özel-model yedek aralığı, airframes/CMakeLists.txt:129-130) dolu. "
        "Yeni bir aralık seçmek px4 kaynağında kayıt düzenlemesi gerektirir."
    )


def _conflicting_airframe_names(px4_dir: Path, airframe_id: int) -> list[str]:
    """Verilen numarayı kullanan dosya/kayıt adlarını kanıt listesi olarak döndürür."""
    conflicts = list(scan_airframe_ids(px4_dir).get(airframe_id, []))
    if airframe_id in _registered_airframe_ids(px4_dir):
        conflicts.append(f"{_REL_AIRFRAMES_CMAKELISTS.as_posix()} kayıt listesi")
    return conflicts


# --- Reçete içerik şablonları -----------------------------------------------

#: Init gövde dosyası şablonu — ``1033_jsbsim_rascal`` biçemi birebir korunur
#: (Kanıt 4): ``#!/bin/sh`` + ``# @name`` başlığı + ``rc.fw_defaults`` kaynağı
#: + yalnız ``param set-default`` satırları. Parametre bloğu (satır 8-55)
#: kasıtlı olarak aynen taşınır: F-16U XML'i aynı dört FCS kanalını kullanır
#: (``gen_variant.xml`` satır 355/510/687/850: ``fcs/aileron-, elevator-,
#: rudder-, throttle-cmd-norm``) ve köprü config'i rascal kanal indekslerini
#: aynen koruduğu (``configs/rascal.xml:21-42``) için PX4→köprü servo kanal
#: eşleşmesi kurulur. Uçuş parametre kalibrasyonu (FW_*, NPFG_*) Tier-2 uçuş
#: testlerinin işidir; reçetenin işi doğru kanal kablajıdır.
_INIT_AIRFRAME_TEMPLATE = """\
#!/bin/sh
#
# @name F-16U SITL (JSBSim)
#
# Kaynak biçem: 1033_jsbsim_rascal (ROMFS/px4fmu_common/init.d-posix/airframes;
# satır 1-55). SYS_AUTOSTART bu dosyada yazılmaz; numara dosya adından gelir
# (rcS satır 56: <digits>_${PX4_SIM_MODEL}). PX4_SIM_MODEL=jsbsim_{model}.
#

. ${R}etc/init.d/rc.fw_defaults

param set-default FW_LND_ANG 5
param set-default FW_LND_FL_PMIN 9.5
param set-default FW_LND_FL_PMAX 20
param set-default FW_LND_FLALT 5

param set-default NPFG_PERIOD 25

param set-default FW_PR_FF 0.4
param set-default FW_PR_I 0.05
param set-default FW_PR_P 0.05

param set-default FW_R_TC 0.45
param set-default FW_RR_FF 0.4
param set-default FW_RR_I 0.132
param set-default FW_RR_P 0.085

param set-default FW_W_EN 1

param set-default MIS_TAKEOFF_ALT 20

param set-default NAV_ACC_RAD 15
param set-default NAV_DLL_ACT 2

param set-default RWTO_TKOFF 1
param set-default RWTO_PSP 8

param set-default CA_ROTOR_COUNT 1
param set-default CA_ROTOR0_PX 0.3

param set-default CA_SV_CS_COUNT 6
param set-default CA_SV_CS0_TRQ_R -0.5
param set-default CA_SV_CS0_TYPE 1
param set-default CA_SV_CS1_TRQ_R 0.5
param set-default CA_SV_CS1_TYPE 2
param set-default CA_SV_CS2_TRQ_P 1
param set-default CA_SV_CS2_TYPE 3
param set-default CA_SV_CS3_TRQ_Y 1
param set-default CA_SV_CS3_TYPE 4
param set-default CA_SV_CS4_TYPE 9
param set-default CA_SV_CS5_TYPE 10
param set-default PWM_MAIN_FUNC3 204
param set-default PWM_MAIN_FUNC4 205
param set-default PWM_MAIN_FUNC5 101
param set-default PWM_MAIN_FUNC6 201
param set-default PWM_MAIN_FUNC7 202
param set-default PWM_MAIN_FUNC8 203
param set-default PWM_MAIN_FUNC9 206
param set-default PWM_MAIN_REV 256
"""

#: Köprü config XML şablonu — ``configs/rascal.xml`` (satır 1-42) biçemi,
#: F-16U adlarına çevrilir. Aktüatör kanal özellikleri bizim XML'in
#: FCS kanallarıyla örtüşür (``gen_variant.xml`` satır 355/510/687/850);
#: kanal indeksleri (2/5/7/4) rascal ile aynı tutulur ki airframe'deki
#: ``PWM_MAIN_FUNC*`` kablolaması (Kanıt 4, rascal satır 48-54) aynen
#: çalışsın. ``tcp_port`` = 4560 (Kanıt 3).
_BRIDGE_CONFIG_TEMPLATE = """\
<model name="{model}">
    <jsbsimbridge>
        <aircraft_directory>models/{model}</aircraft_directory>
        <aircraft_model>{model}</aircraft_model>
    </jsbsimbridge>
    <mavlink_interface>
        <tcp_port>{tcp_port}</tcp_port>
    </mavlink_interface>
    <sensors>
        <imu>
        </imu>
        <gps>
        </gps>
        <barometer>
        </barometer>
        <magnetometer>
        </magnetometer>
        <airspeed>
        </airspeed>
    </sensors>
    <actuators>
        <channel name="rudder">
            <index>2</index>
            <scale>-1</scale>
            <property>fcs/rudder-cmd-norm</property>
        </channel>
        <channel name="aileron">
            <index>5</index>
            <scale>-1</scale>
            <property>fcs/aileron-cmd-norm</property>
        </channel>
        <channel name="elevator">
            <index>7</index>
            <scale>-1</scale>
            <property>fcs/elevator-cmd-norm</property>
        </channel>
        <channel name="throttle">
            <index>4</index>
            <scale>1</scale>
            <property>fcs/throttle-cmd-norm</property>
        </channel>
    </actuators>
</model>
"""

#: (8) ROMFS airframe kaydı yaması — ``python3 -c`` betiği; dosya yolu ve kayıt
#: adı argv ile gelir. Çapa: ``airframes/CMakeLists.txt:129-130`` yorum satırı
#: ("# [22000, 22999] Reserve for custom models"). ``sed`` yerine python3:
#: a/i/c metin kaçışları sed sürümleri arasında değişkendir; python3 ise PX4
#: derleme zincirinde garanti bir araçtır (ROMFS/CMakeLists.txt:149).
_PATCH_AIRFRAME_REGISTRATION = (
    "python3 -c 'import sys, pathlib\n"
    'p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")\n'
    "name = sys.argv[2]\n"
    'anchor = "# [22000, 22999] Reserve for custom models"\n'
    'assert name not in s, name + " zaten kayıtlı"\n'
    'assert anchor in s, "çapa bulunamadı: " + anchor\n'
    'p.write_text(s.replace(anchor, anchor + "\\n\\t" + name, 1), encoding="utf-8")\n'
    "'"
)

#: (9) ``sitl_run.sh`` case dalı yaması — model dalını ``*)`` kapanışından
#: HEMEN ÖNE ekler (kanıt: sitl_run.sh:49-66; bilinmeyen model satır 62-64
#: ``exit 1``). Girinti, kapanış satırının girintisiyle eşlenir.
_PATCH_SITL_RUN_CASE = (
    "python3 -c 'import sys, pathlib, re\n"
    'p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")\n'
    "model = sys.argv[2]\n"
    'close = re.compile(r"^([ \\t]*)\\*\\)[ \\t]*$", re.MULTILINE)\n'
    'branch = re.compile(r"^([ \\t]*)" + re.escape(model) + r"\\)[ \\t]*$", re.MULTILINE)\n'
    'assert not branch.search(s), model + " dalı zaten var"\n'
    "m = close.search(s)\n"
    'assert m, "*) kapanış satırı bulunamadı"\n'
    'block = m.group(1) + model + ")\\n            MODEL_NAME=\\"" + model + "\\"'
    '\\n            ;;\\n"\n'
    'p.write_text(s[: m.start()] + block + s[m.start():], encoding="utf-8")\n'
    "'"
)

#: (10) cmake model listesi yaması — ``f16u`` girdisini hardcoded ``malolo``
#: satırının arkasına ekler (kanıt: sitl_targets_jsbsim.cmake:35-40; hedef
#: adı satır 96 ``jsbsim_${model}``). cmake, girdi girintisini yok sayar.
_PATCH_CMAKE_MODELS = (
    "python3 -c 'import sys, pathlib, re\n"
    'p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding="utf-8")\n'
    "model = sys.argv[2]\n"
    'present = re.compile(r"^([ \\t]*)" + re.escape(model) + r"[ \\t]*$", re.MULTILINE)\n'
    'assert not present.search(s), model + " zaten listede"\n'
    'm = re.search(r"^([ \\t]*)malolo[ \\t]*$", s, re.MULTILINE)\n'
    'assert m, "malolo çapası bulunamadı"\n'
    'p.write_text(s[: m.end()] + "\\n" + m.group(1) + model + s[m.end():], encoding="utf-8")\n'
    "'"
)


# --- Reçete üretimi ----------------------------------------------------------


def build_recipe(
    px4_dir: str | os.PathLike[str],
    aircraft_xml_path: str | os.PathLike[str],
    engine_xml_path: str | os.PathLike[str] | Sequence[str | os.PathLike[str]],
    *,
    sys_autostart: int | None = None,
    model_name: str = MODEL_NAME,
    world: str = WORLD_DEFAULT,
    px4_root_in_shell: str = CONTAINER_PX4_DIR,
) -> BridgeRecipe:
    """PX4 ağacını SALT OKUYARAK F-16U köprü paketi reçetesini üretir.

    Adımlar (hepsi salt-okunur; tek bir byte yazılmaz):

    1. Ağaç denetimi (``_check_px4_tree``) — yok/küçük ağaçta Türkçe hata.
    2. Airframe numarası çakışma denetimi: ``sys_autostart=None`` ise
       ``TASK_SPEC_AIRFRAME_ID`` (1040) denenir; DOLUysa resmi özel-model
       aralığından (22000-22999, ``airframes/CMakeLists.txt:129-130``) ilk
       boş numara seçilir ve karar ``id_resolution_note`` ile belgelenir.
       Açık numara verilmişse esneklik YOKTUR: dolu numara ``ValueError``
       ile reddedilir (sessiz değişim yapılmaz).
    3. Model dizin yapısı jsbsim_bridge beklentisine göre hesaplanır
       (Kanıt 3): ``models/<model>/<model>.xml``, ``Engines/``, ``Systems/``,
       ``configs/<model>.xml``.
    4. Kaynak varlıklar doğrulanır (uçak XML'i, motor XML'leri, ``<parent>/
       Systems`` otomatik algılama) ve hedef kopya yolları sabitlenir.
    5. Init gövde dosyası içeriği ve köprü config XML'i üretilir (şablonlar
       Kanıt 3-4'e dayanır) ve reçeteye gömülür.

    Args:
        px4_dir: PX4-Autopilot depo kökü (ör. ``%USERPROFILE%\\PX4-Autopilot``).
        aircraft_xml_path: A2 çıktısı uçak XML'i (ör. F-16U varyant klasöründeki
            ``gen_variant.xml``).
        engine_xml_path: Motor/itrüktör XML'i(leri). F-16U için uçak XML'i iki
            atıf yapar (``<engine file="F100-PW-229">`` + ``<thruster
            file="direct">``, ``gen_variant.xml:234,239``) → iki dosya da
            verilmelidir (tek str ya da liste kabul edilir; hedefte adları
            korunur).
        sys_autostart: İstenen airframe numarası (``None`` = 1040 dene, doluysa
            resmi özel-model aralığından ilk boş).
        model_name: PX4/köprü tarafındaki model adı (varsayılan ``f16u``).
        world: JSBSim sahne adı (varsayılan ``LSZH``; ağaçta tek sahne).
        px4_root_in_shell: Komut metinlerindeki PX4 kök yolu (Docker mount).

    Returns:
        Doldurulmuş :class:`BridgeRecipe`.

    Raises:
        ValueError: Ağaç yok/küçük; kaynak XML(ler) bulunamadı; istenen
            airframe numarası dolu (kanıt listesiyle); model adı boş.
    """
    root = _check_px4_tree(px4_dir)
    name = model_name.strip()
    if not name:
        raise ValueError("model_name boş olamaz (jsbsim_<model> hedefi model adından üretilir).")

    # (1) Kaynak varlıklar.
    aircraft_xml = Path(aircraft_xml_path).expanduser().resolve()
    if not aircraft_xml.is_file():
        raise ValueError(f"Kaynak uçak XML'i bulunamadı: '{aircraft_xml}'")
    engine_paths_raw = (
        [engine_xml_path]
        if isinstance(engine_xml_path, (str, os.PathLike))
        else list(engine_xml_path)
    )
    engine_sources = tuple(
        Path(p).expanduser().resolve()
        for p in engine_paths_raw  # type: ignore[arg-type]
    )
    for engine_src in engine_sources:
        if not engine_src.is_file():
            raise ValueError(f"Kaynak motor XML'i bulunamadı: '{engine_src}'")

    # (2) Sistem XML'leri: uçak XML'inin yanındaki Systems/ otomatik algılanır.
    # Gerekçe: bizim XML ``<system file="pushback|hook">`` atfı yapar
    # (``gen_variant.xml:290,295``); köprü JSBSim'e sistem yolunu uçak
    # dizininden verir (``jsbsim_bridge.cpp:128``), rascal disk düzeninde bu
    # dosyalar ``models/Rascal/Systems/`` altındadır.
    systems_sources = tuple(sorted((aircraft_xml.parent / "Systems").glob("*.xml")))
    for system_src in systems_sources:
        if not system_src.is_file():  # pragma: no cover — glob yalnız dosya döndürür
            raise ValueError(f"Kaynak sistem XML'i bulunamadı: '{system_src}'")

    # (3) Airframe numarası çakışma denetimi (Kanıt 4).
    requested = TASK_SPEC_AIRFRAME_ID if sys_autostart is None else int(sys_autostart)
    conflicts = _conflicting_airframe_names(root, requested)
    if sys_autostart is None:
        if conflicts:
            resolved = find_free_airframe_id(root, preferred=requested)
            note = (
                f"İstenen {requested} DOLU ({'; '.join(conflicts)}) → "
                f"resmi özel-model yedek aralığından (22000-22999) ilk boş: {resolved}. "
                "Gerekçe: rcS:206 '<id>_*' glob'u aynı numaradaki farklı dosyaları "
                "da kaynaklar (çift param uygulaması); airframes/CMakeLists.txt:129-130 "
                "22000-22999 aralığını özel modellere ayırır."
            )
            airframe_id = resolved
        else:
            note = f"İstenen {requested} boş doğrulandı (disk + CMakeLists kayıt listesi)."
            airframe_id = requested
    elif conflicts:
        raise ValueError(
            f"AIRFRAME ÇAKIŞMASI: {requested} numarası zaten kullanımda: "
            f"{'; '.join(conflicts)}. Kanıt: rcS:206, 'airframes/<SYS_AUTOSTART>_*' "
            "glob'u aynı numaralı dosyaları çift kaynaklar; "
            f"boş numara için find_free_airframe_id(...), resmi yedek aralık "
            f"{CUSTOM_RANGE_START}-{CUSTOM_RANGE_END} (airframes/CMakeLists.txt:129-130)."
        )
    else:
        note = f"İstenen {requested} boş doğrulandı (disk + CMakeLists kayıt listesi)."
        airframe_id = requested

    # (4) Hedef dizin yapısı (Kanıt 1-4).
    airframes_dir = root / _REL_AIRFRAMES
    models_root = root / _REL_MODELS
    model_dir = models_root / name
    paths = BridgeTargets(
        models_root=models_root,
        model_dir=model_dir,
        aircraft_xml=model_dir / f"{name}.xml",
        engines_dir=model_dir / "Engines",
        engine_files=tuple(model_dir / "Engines" / src.name for src in engine_sources),
        systems_dir=model_dir / "Systems",
        system_files=tuple(model_dir / "Systems" / src.name for src in systems_sources),
        bridge_config_xml=root / _REL_CONFIGS / f"{name}.xml",
        airframes_dir=airframes_dir,
        airframe_file=airframes_dir / f"{airframe_id}_jsbsim_{name}",
        airframes_cmakelists=root / _REL_AIRFRAMES_CMAKELISTS,
        sitl_run_sh=root / _REL_SITL_RUN,
        sitl_targets_cmake=root / _REL_SITL_TARGETS_CMAKE,
        scene_world_xml=root / _REL_SCENE / f"{world}.xml",
    )

    return BridgeRecipe(
        model_name=name,
        sys_autostart=airframe_id,
        requested_airframe_id=requested,
        id_resolution_note=note,
        px4_sim_model=f"jsbsim_{name}",
        airframe_file_name=f"{airframe_id}_jsbsim_{name}",
        world=world,
        source_aircraft_xml=aircraft_xml,
        source_engine_xmls=engine_sources,
        source_systems_xmls=systems_sources,
        paths=paths,
        init_airframe_content=_INIT_AIRFRAME_TEMPLATE.replace("{model}", name),
        bridge_config_content=_BRIDGE_CONFIG_TEMPLATE.format(model=name, tcp_port=BRIDGE_TCP_PORT),
        make_target=f"jsbsim_{name}",
        px4_dir=root,
        px4_root_in_shell=px4_root_in_shell,
    )


def render_init_airframe(recipe: BridgeRecipe) -> str:
    """``<id>_jsbsim_f16u`` dosyasının POSIX sh içeriğini döndürür.

    İçerik ``build_recipe`` sırasında ``_INIT_AIRFRAME_TEMPLATE``'dan üretilip
    ``recipe.init_airframe_content`` alanına gömülmüştür; bu işlev aynı dizeyi
    döndürür (tek doğruluk kaynağı şablondur; ``1033_jsbsim_rascal`` biçemi:
    shebang, ``@name`` başlığı, ``. ${R}etc/init.d/rc.fw_defaults`` ve yalnız
    ``param set-default`` satırları — Kanıt 4). ``SYS_AUTOSTART`` satırı
    bilinçli olarak YOKTUR: numara dosya adından gelir (``rcS:56``).
    """
    return recipe.init_airframe_content


def render_bridge_config_xml(recipe: BridgeRecipe) -> str:
    """Köprünün ``configs/<model>.xml`` içeriğini döndürür.

    ``main.cpp:49`` config dosyasını ``JSBSIM_ROOT_DIR/configs/<argv[1]>.xml``
    olarak yükler; ``CMakeLists.txt:58`` kök makroyu köprü kaynak köküne
    sabitler. Şablon ``configs/rascal.xml:1-42`` biçemidir; aktüatör
    özellikleri F-16U FCS kanallarıyla aynıdır (``gen_variant.xml`` satır
    355/510/687/850), kanal indeksleri rascal eşlemesiyle korunur.
    """
    return recipe.bridge_config_content


def render_install_commands(
    recipe: BridgeRecipe,
    *,
    source_stage_dir: str = SRC_STAGE_DIR_DEFAULT,
) -> list[str]:
    """Kurulum komut METİNLERİNİ döndürür — koşturmaz.

    Dönen her öğe bir POSIX sh satırıdır (başına ``#`` gelenler açıklama
    satırıdır; heredoc öğeleri gömülü satır sonu içerir). Yollar,
    ``recipe.px4_root_in_shell`` (varsayılan ``/root/PX4-Autopilot`` —
    container.py:84 mount yolu) üzerinden kurularak hem WSL hem Docker
    varyantıyla uyumludur. Kaynak XML'lerin konteynerde
    ``source_stage_dir`` (varsayılan ``/root/f16u_src``) altında mount
    edilmiş varsayılır; host tarafındaki dizin
    ``artifacts/xml_preview/<varyant>/`` klasörüdür.

    Adım listesi (sıra kritik; gerekçeler parantez içinde):

    1. Stage mount ipucu (yorum) ve yol değişkenleri.
    2. Model dizinlerini oluştur: ``models/<model>{,/Engines,/Systems}``
       (Kanıt 3: jsbsim_bridge.cpp:107/127/128 beklentisi).
    3. Uçak XML'ini ``models/<model>/<model>.xml``'e kopyala (ad, config'teki
       ``aircraft_model`` ile ve ``LoadModel`` arama adıyla aynı olmalı).
    4. Motor/itrüktör XML'lerini ``Engines/`` altına kopyala (uçak XML'i
       ``<engine file="F100-PW-229">`` / ``<thruster file="direct">`` atfı —
       ``gen_variant.xml:234,239``; rascal örneği: ``Engines/18x8.xml``).
    5. Sistem XML'lerini ``Systems/`` altına kopyala (``<system file=…>``
       atıfları, ``gen_variant.xml:290,295``).
    6. Köprü config XML'ini yaz (heredoc, TIRNAKLI sınır belirteci — içerikteki
       ``${…}`` metinlerinin sh tarafından genişletilmemesi için).
    7. Airframe gövde dosyasını yaz (heredoc, TIRNAKLI sınır belirteci —
       ``${R}`` genişletilmemeli).
    8. ``airframes/CMakeLists.txt`` kayıt satırını ekle (Kanıt 4: kayıtsız
       dosya ROMFS tar'ına girmez → çalışma anında görünmez).
    9. ``sitl_run.sh`` case bloğuna ``f16u`` dalını ekle (Kanıt 2: bilinmeyen
       model ``exit 1`` — köprü hiç başlamaz; satır 49-66).
    10. cmake model listesine ``f16u`` ekle (Kanıt 1: satır 35-40 hardcoded;
        ``make px4_sitl jsbsim_f16u`` hedefi ancak böyle var olur).

    Yamalar (adım 8-10) bilinçli olarak ``sed`` yerine ``python3 -c``
    betikleridir: sed'in ``a/i/c`` metin kaçışları GNU/BBSD sürümleri
    arasında değişkendir; python3 ise PX4 derleme zincirinde garanti bir
    araçtır (``ROMFS/CMakeLists.txt:149`` ``${PYTHON_EXECUTABLE}``). Her
    betik, idempotentlik için hedefin "zaten var" durumunu doğrular.
    11. ``HEADLESS=1 make px4_sitl jsbsim_f16u`` — hedef, ``px4`` +
        ``jsbsim_bridge`` bağımlılıklarını derler ve SITL'i başsız başlatır
        (cmake satır 96-101; başsız koşum için bridge_config.py:141-143
        sözleşmesi). İlk derleme 20-40 dk'dır (px4_sitl/README.md).

    Args:
        recipe: Kurulacak reçete.
        source_stage_dir: Kaynak XML'lerin hedef kabukta görüneceği dizin.

    Returns:
        Sıralı komut satırları (yorum satırları dahil).
    """
    px4 = recipe.px4_root_in_shell.rstrip("/")
    stage = source_stage_dir.rstrip("/")
    model = recipe.model_name
    model_dir = f"{px4}/{_REL_MODELS.as_posix()}/{model}"
    config_path = f"{px4}/{_REL_CONFIGS.as_posix()}/{model}.xml"
    airframe_path = f"{px4}/{_REL_AIRFRAMES.as_posix()}/{recipe.airframe_file_name}"
    cmakelists_path = f"{px4}/{_REL_AIRFRAMES_CMAKELISTS.as_posix()}"
    sitl_run_path = f"{px4}/{_REL_SITL_RUN.as_posix()}"
    targets_cmake_path = f"{px4}/{_REL_SITL_TARGETS_CMAKE.as_posix()}"
    engine_targets = " ".join(f"{model_dir}/Engines/{p.name}" for p in recipe.paths.engine_files)
    engine_sources = " ".join(f"{stage}/{p.name}" for p in recipe.source_engine_xmls)
    system_targets = " ".join(f"{model_dir}/Systems/{p.name}" for p in recipe.paths.system_files)
    system_sources = " ".join(f"{stage}/Systems/{p.name}" for p in recipe.source_systems_xmls)

    # Yama betikleri (8-10) girintiyi hedef dosyadan okur; kanıt girinti
    # genişlikleri: sitl_run.sh case etiketleri 8 boşluk (satır 50:
    # "        rascal)"), cmake models listesi 2 tab (satır 39 "\\t\\tmalolo"),
    # airframes kayıt satırları 1 tab (CMakeLists.txt:52-59).
    commands = [
        "# [host] Kaynak XML'leri konteynere mount edin (örnek):",
        (
            f"#   docker run --rm -it -v <host_px4>:{px4} -v <host_f16u_varliklari>:{stage} "
            "px4io/px4-dev:latest bash"
        ),
        "# [kabuk] Ardından aşağıdaki satırları sırayla koşturun:",
        f'F16U_SRC="{stage}"; PX4ROOT="{px4}"',
        # (2) dizinler
        f'mkdir -p "{model_dir}/Engines" "{model_dir}/Systems"',
        # (3) uçak XML'i
        f'cp "{stage}/{recipe.source_aircraft_xml.name}" "{model_dir}/{model}.xml"',
        # (4) motor/itrüktör
        f'cp {engine_sources} "{model_dir}/Engines/"  # → {engine_targets}',
        # (5) sistemler
        f'cp {system_sources} "{model_dir}/Systems/"  # → {system_targets}',
        # (6) köprü config
        f"cat > \"{config_path}\" <<'PX4_CONFIG_EOF'",
        recipe.bridge_config_content.rstrip("\n"),
        "PX4_CONFIG_EOF",
        # (7) airframe gövdesi — TIRNAKLI heredoc: ${R} genişletilmez (POSIX sh)
        f"cat > \"{airframe_path}\" <<'PX4_AIRFRAME_EOF'",
        recipe.init_airframe_content.rstrip("\n"),
        "PX4_AIRFRAME_EOF",
        # (8) ROMFS kaydı (CMakeLists.txt:129-130 yorum satırından sonra) —
        # python3 yaması: sed'in a/i/c metin kaçışları GNU/BBSD arasında
        # değişkendir; python3 derleme konteynerinde garanti bir araçtır
        # (ROMFS/CMakeLists.txt:149 ${PYTHON_EXECUTABLE} kullanımı).
        "# ROMFS kaydı (CMakeLists.txt:129-130 özel-model yorumunun altına; Kanıt 4):",
        (_PATCH_AIRFRAME_REGISTRATION + f' "{cmakelists_path}" "{recipe.airframe_file_name}"'),
        # (9) sitl_run.sh case dalı
        "# sitl_run.sh:49-66 case bloğuna f16u dalı ('*)' öncesi; bilinmeyen model exit 1):",
        (_PATCH_SITL_RUN_CASE + f' "{sitl_run_path}" "{model}"'),
        # (10) cmake models listesi
        "# sitl_targets_jsbsim.cmake:35-40 model listesine f16u (make hedefinin koşulu):",
        (_PATCH_CMAKE_MODELS + f' "{targets_cmake_path}" "{model}"'),
        # (11) derle + başsız koşum
        "# Hedef; px4 + jsbsim_bridge bağımlılıklarını derler ve SITL'i koşar:",
        f'cd "{px4}" && HEADLESS=1 make px4_sitl {recipe.make_target}',
    ]
    return commands


# --- Doğrulama ---------------------------------------------------------------


def verify_recipe(px4_dir: str | os.PathLike[str], recipe: BridgeRecipe) -> list[str]:
    """Reçetenin şartlarını gerçek dosya durumuna karşı denetler (salt-okunur).

    Dönen satırlar ``[OK]``, ``[INFO]``, ``[UYARI]``, ``[HATA]`` önekli
    Türkçe bulgulardır. Hiçbir dosyaya yazılmaz; yazılabilirlik
    ``os.access`` ile en iyi çabayla (Windows'ta zayıf sinyal) okunur.

    Denetlenen şartlar ve gerekçeleri:

    * Ağaç işaretleri (``_PX4_TREE_MARKERS``) ve köprü submodule kaynağı.
    * ``scene/<world>.xml`` varlığı (``sitl_run.sh:84`` köprüye bu dosyayı
      verir; ağaçta yalnız LSZH.xml var).
    * Airframe numarası: hedef adıyla birebir dosya zaten varsa idempotent
      kurulum; aynı numarada FARKLI adlı dosya varsa ÇAKIŞMA (``rcS:206``
      ``<id>_*`` glob'u iki dosyayı birden kaynaklar).
    * Hedef dosyaların mevcut/içerik durumu: airframe gövdesi
      (``recipe.init_airframe_content`` ile karşılaştırma), köprü config XML'i,
      model dizini + uçak/motor/sistem dosyaları.
    * Kayıt yamalarının uygulanıp uygulanmadığı: airframes ``CMakeLists.txt``
      kayıt satırı, ``sitl_run.sh`` case dalı, cmake models listesi girdisi
      (uygulanmamışsa yapılacak adım numarasıyla ``[UYARI]``).
    * Yazılabilirlik: model üst dizini, ``configs/`` ve airframes dizinleri.

    Args:
        px4_dir: Denetlenecek PX4-Autopilot depo kökü.
        recipe: Denetlenecek reçete (``build_recipe`` çıktısı).

    Returns:
        Bulgular (sıralı metin listesi; ``[HATA]`` yoksa plan uygulanabilir).
    """
    root = _check_px4_tree(px4_dir)
    if recipe.px4_dir.resolve() != root:
        return [
            (
                f"[HATA] Reçete farklı bir ağaç için üretildi: {recipe.px4_dir} != {root}. "
                "Reçeteyi aynı px4_dir ile yeniden üretin."
            )
        ]

    findings: list[str] = []
    targets = recipe.paths

    # Ağaç işaretleri + sahne dosyası.
    for marker in _PX4_TREE_MARKERS:
        if (root / marker).exists():
            findings.append(f"[OK] Ağaç işareti mevcut: {marker.as_posix()}")
        else:
            findings.append(f"[HATA] Ağaç işareti yok: {marker.as_posix()}")
    if targets.scene_world_xml.is_file():
        findings.append(
            f"[OK] JSBSim sahne dosyası mevcut: {targets.scene_world_xml.relative_to(root).as_posix()}"
        )
    else:
        findings.append(
            f"[HATA] JSBSim sahne dosyası yok: "
            f"{targets.scene_world_xml.relative_to(root).as_posix()} "
            f"(sitl_run.sh:84 köprüye -s scene/{recipe.world}.xml verir)"
        )

    # Kaynak varlıklar hâlâ yerinde mi?
    for label, source in (
        ("uçak XML", recipe.source_aircraft_xml),
        *[(f"motor XML {i + 1}", p) for i, p in enumerate(recipe.source_engine_xmls)],
        *[(f"sistem XML {i + 1}", p) for i, p in enumerate(recipe.source_systems_xmls)],
    ):
        if source.is_file():
            findings.append(f"[OK] Kaynak {label} mevcut: {source.name}")
        else:
            findings.append(f"[HATA] Kaynak {label} yok: {source}")

    # Airframe slotu (Kanıt 4): çakışma / idempotent kurulum.
    existing_same_id = [
        entry.name
        for entry in sorted(targets.airframes_dir.iterdir())
        if re.match(rf"^{recipe.sys_autostart}_", entry.name)
    ]
    if not existing_same_id:
        findings.append(
            f"[OK] Airframe slotu boş: {recipe.sys_autostart} numaralı dosya yok "
            f"({_REL_AIRFRAMES.as_posix()})"
        )
    elif targets.airframe_file.name in existing_same_id:
        findings.append(
            f"[INFO] Airframe dosyası zaten mevcut (idempotent kurulum): "
            f"{targets.airframe_file.name}"
        )
    else:
        findings.append(
            f"[HATA] Airframe ÇAKIŞMASI: {recipe.sys_autostart} numarası "
            f"{', '.join(existing_same_id)} tarafından kullanılıyor "
            f"(rcS:206 '<id>_*' glob'u çift kaynaklama yapar)"
        )

    # Hedef dosya içerikleri (kurulum idempotent mi?).
    if targets.airframe_file.is_file():
        on_disk = targets.airframe_file.read_text(encoding="utf-8", errors="replace")
        if on_disk == recipe.init_airframe_content:
            findings.append("[OK] Airframe içeriği reçeteyle birebir uyumlu")
        else:
            findings.append(
                "[UYARI] Airframe dosyasının içeriği reçeteden farklı — "
                "render_init_airframe çıktısıyla güncelleyin (kurulum adımı 7)"
            )
    else:
        findings.append(
            f"[INFO] Airframe dosyası henüz yok (kurulum adımı 7 yazacak): "
            f"{targets.airframe_file.name}"
        )

    if targets.bridge_config_xml.is_file():
        on_disk = targets.bridge_config_xml.read_text(encoding="utf-8", errors="replace")
        if on_disk == recipe.bridge_config_content:
            findings.append("[OK] Köprü config XML içeriği reçeteyle birebir uyumlu")
        else:
            findings.append(
                "[UYARI] configs XML içeriği reçeteden farklı — "
                "render_bridge_config_xml çıktısıyla güncelleyin (kurulum adımı 6)"
            )
    else:
        findings.append(
            "[INFO] Köprü config XML henüz yok (kurulum adımı 6 yazacak): "
            f"configs/{recipe.model_name}.xml — main.cpp:49 bu dosyayı arar"
        )

    # Model dizin yapısı.
    if targets.model_dir.is_dir():
        findings.append(f"[INFO] Model dizini mevcut: {targets.model_dir}")
        required: list[tuple[Path, str]] = [
            (targets.aircraft_xml, "uçak XML"),
            *[(p, "motor XML") for p in targets.engine_files],
            *[(p, "sistem XML") for p in targets.system_files],
        ]
        for path, label in required:
            if path.is_file() and path.stat().st_size > 0:
                findings.append(f"[OK] Model dosyası mevcut: {label} → {path.name}")
            else:
                findings.append(f"[HATA] Model dosyası eksik: {label} → {path}")
    else:
        findings.append(
            "[INFO] Model dizini henüz yok (kurulum adımları 2-5 oluşturacak): "
            f"models/{recipe.model_name}/"
        )

    # Kayıt yamaları.
    cmakelists_text = targets.airframes_cmakelists.read_text(encoding="utf-8", errors="replace")
    if any(line.strip() == recipe.airframe_file_name for line in cmakelists_text.splitlines()):
        findings.append("[OK] airframes/CMakeLists.txt kayıt satırı mevcut")
    else:
        findings.append(
            "[UYARI] airframes/CMakeLists.txt'e kayıt SATIRI yok — kayıtsız dosya ROMFS "
            "tar'ına girmez (kurulum adımı 8; Kanıt 4)"
        )

    sitl_run_text = targets.sitl_run_sh.read_text(encoding="utf-8", errors="replace")
    if re.search(rf"^[ \t]*{re.escape(recipe.model_name)}\)$", sitl_run_text, re.MULTILINE):
        findings.append("[OK] sitl_run.sh case dalı mevcut")
    else:
        findings.append(
            "[UYARI] sitl_run.sh case dalı yok — bilinmeyen model exit 1 (satır 49-66; "
            "kurulum adımı 9)"
        )

    targets_text = targets.sitl_targets_cmake.read_text(encoding="utf-8", errors="replace")
    models_block = re.search(r"set\(models\s*(.*?)\)", targets_text, re.DOTALL)
    if models_block and re.search(rf"\b{re.escape(recipe.model_name)}\b", models_block.group(1)):
        findings.append("[OK] sitl_targets_jsbsim.cmake models listesinde girdi mevcut")
    else:
        findings.append(
            "[UYARI] cmake models listesinde girdi yok — 'make px4_sitl "
            f"{recipe.make_target}' hedefi henüz üretilemez (satır 35-40/96; kurulum adımı 10)"
        )
    findings.append(
        f"[INFO] Beklenen make hedefi: {recipe.make_target} (yamalar uygulandıktan ve "
        "cmake yeniden yapılandırıldıktan sonra var olur — PX4_ROMFS_CMAKE_FILES bağımlılığı "
        "ROMFS/CMakeLists.txt:128 kayıt dosyasını izler)"
    )

    # Yazılabilirlik (en iyi çaba; Windows'ta os.access zayıf sinyal).
    for parent, label in (
        (targets.airframes_dir, "airframes dizini"),
        (targets.models_root, "jsbsim_bridge/models"),
        (targets.bridge_config_xml.parent, "jsbsim_bridge/configs"),
    ):
        if parent.is_dir() and os.access(parent, os.W_OK):
            findings.append(f"[OK] Yazılabilir (en iyi çaba): {label}")
        elif not parent.is_dir():
            findings.append(f"[INFO] Henüz yok, oluşturulacak: {label}")
        else:
            findings.append(f"[UYARI] Yazılabilir değil görünüyor (os.access): {label}")

    return findings


# --- CLI raporu --------------------------------------------------------------


def _default_source_paths() -> tuple[Path, tuple[Path, ...]]:
    """Bu depodaki A2 F-16U çıktılarının varsayılan yollarını döndürür.

    Kök, modülün kendi konumundan türetilir: ``px4_sitl/`` → proje kökü →
    ``artifacts/xml_preview/f16u_g000_default/`` (uçak XML'i ``gen_variant.xml``,
    motorlar ``engine/F100-PW-229.xml`` + ``engine/direct.xml``). Varsayılan
    varyantın seçilmesi bir öznel karar değil, dizindeki kanıt ÜZERİNDEN
    yapılan seçimdir: ``f16u_g000_default`` adlı klasör projenin varsayılan
    F-16U varyantını taşır; p200 varyantı ``f16u_g000_p200`` altındadır.
    """
    repo_root = Path(__file__).resolve().parents[1]
    variant = repo_root / "artifacts" / "xml_preview" / "f16u_g000_default"
    aircraft = variant / "gen_variant.xml"
    engines = (variant / "engine" / "F100-PW-229.xml", variant / "engine" / "direct.xml")
    return aircraft, engines


def _px4_git_tag(px4_dir: Path) -> str:
    """PX4 sürüm etiketini salt-okunur okumaya çalışır (hata = "?")."""
    import subprocess

    try:
        out = subprocess.run(
            ["git", "-C", str(px4_dir), "describe", "--tags", "--always"],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        return out.stdout.strip() or "?"
    except (OSError, subprocess.SubprocessError):  # git yok/hata → raporda '?'
        return "?"


def _run_report(argv: Sequence[str] | None = None) -> int:
    """``python -m px4_sitl.bridge_recipe`` küçük raporunu üretir (salt-okunur).

    Rapor akışı: (1) 1040 çakışmasının kanıtlı gösterimi; (2) çözümlenmiş
    reçete + kopya haritası; (3) init gövde içeriği; (4) kurulum komutları;
    (5) ``verify_recipe`` bulguları. Hiçbir komut koşturulmaz.
    """
    aircraft_default, engines_default = _default_source_paths()
    parser = argparse.ArgumentParser(
        prog="px4_sitl.bridge_recipe",
        description="F-16U JSBSim↔PX4 SITL köprü paketi reçetesi (salt-okunur rapor).",
    )
    parser.add_argument("--px4-dir", default=str(Path.home() / "PX4-Autopilot"))
    parser.add_argument("--aircraft-xml", default=str(aircraft_default))
    parser.add_argument("--engine-xml", nargs="+", default=[str(p) for p in engines_default])
    parser.add_argument("--sys-autostart", type=int, default=None)
    parser.add_argument("--stage-dir", default=SRC_STAGE_DIR_DEFAULT)
    args = parser.parse_args(argv)

    with contextlib.suppress(Exception, ValueError):  # dekoratif güvenlik ağı
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

    px4_dir = Path(args.px4_dir)
    print("=" * 78)
    print("F-16U KÖPRÜ PAKETİ REÇETESİ — px4_sitl.bridge_recipe (salt-okunur)")
    print(f"PX4 ağacı : {px4_dir}  (git: {_px4_git_tag(px4_dir)})")
    print(f"Uçak XML  : {args.aircraft_xml}")
    print(f"Motor XML : {', '.join(args.engine_xml)}")
    print("=" * 78)

    # (1) Görev adayının kanıtlı denetimi: 1040 boş mu?
    try:
        _check_px4_tree(px4_dir)
    except ValueError as exc:
        print(f"[HATA] {exc}")
        return 1
    conflicts = _conflicting_airframe_names(_check_px4_tree(px4_dir), TASK_SPEC_AIRFRAME_ID)
    print()
    print(f"[ÇAKIŞMA DENETİMİ] {TASK_SPEC_AIRFRAME_ID} (görev adayı):")
    if conflicts:
        for name in conflicts:
            print(f"  - DOLU: {name}")
        print("  - Gerekçe: rcS:206 '<id>_*' glob çakışması; CMakeLists.txt:59 kayıt")
    else:
        print("  - BOŞ (hem disk hem kayıt listesi)")

    # (2) Reçete (varsayılan: otomatik çözümleme).
    recipe = build_recipe(
        px4_dir,
        args.aircraft_xml,
        args.engine_xml,
        sys_autostart=args.sys_autostart,
    )
    print()
    print(
        f"[REÇETE] model={recipe.model_name}  sys_autostart={recipe.sys_autostart}  "
        f"make={recipe.make_target}  world={recipe.world}"
    )
    print(f"  PX4_SIM_MODEL   = {recipe.px4_sim_model}")
    print(f"  airframe dosyası= {recipe.airframe_file_name}")
    print(f"  numara çözümü   = {recipe.id_resolution_note}")
    print()
    print("[KOPYA HARİTASI] kaynak → hedef (PX4 ağacı içinde):")
    targets = recipe.paths

    def rel(path: Path) -> str:
        """PX4 köküne göreli POSIX yol metni (rapor gösterimi)."""
        return path.relative_to(recipe.px4_dir).as_posix()

    rows: list[tuple[str, str]] = [
        (recipe.source_aircraft_xml.name, rel(targets.aircraft_xml)),
        *[
            (src.name, rel(dest))
            for src, dest in zip(recipe.source_engine_xmls, targets.engine_files, strict=True)
        ],
        *[
            (src.name, rel(dest))
            for src, dest in zip(recipe.source_systems_xmls, targets.system_files, strict=True)
        ],
        ("<üretilen config>", rel(targets.bridge_config_xml)),
        ("<üretilen airframe>", rel(targets.airframe_file)),
        ("(python3 yaması)", rel(targets.airframes_cmakelists)),
        ("(python3 yaması)", rel(targets.sitl_run_sh)),
        ("(python3 yaması)", rel(targets.sitl_targets_cmake)),
    ]
    for source_label, destination in rows:
        print(f"  {source_label:<24} → {destination}")

    # (3) Init gövde içeriği.
    print()
    print(f"[INIT GÖVDE DOSYASI] {recipe.airframe_file_name} (render_init_airframe):")
    for line in render_init_airframe(recipe).splitlines():
        print(f"  | {line}")

    # (4) Kurulum komutları.
    print()
    print(f"[KURULUM KOMUTLARI] (koşturulmaz; kabuk/Docker uyumlu kök={recipe.px4_root_in_shell}):")
    for index, command in enumerate(
        render_install_commands(recipe, source_stage_dir=args.stage_dir), 1
    ):
        if "\n" in command:
            first, *rest = command.splitlines()
            print(f"  {index:>2} | {first}")
            for tail in rest:
                print(f"      | {tail}")
        else:
            print(f"  {index:>2} | {command}")

    # (5) Doğrulama.
    print()
    print(f"[VERIFY_RECIPE] gerçek ağaca karşı denetim ({len(_PX4_TREE_MARKERS)}+ şart):")
    findings = verify_recipe(px4_dir, recipe)
    for finding in findings:
        print(f"  {finding}")
    errors = sum(1 for f in findings if f.startswith("[HATA]"))
    warnings = sum(1 for f in findings if f.startswith("[UYARI]"))
    print()
    print(
        f"ÖZET: {len(findings)} bulgu — {errors} HATA, {warnings} UYARI "
        f"(kalan: OK/INFO). HATA yoksa plan uygulanabilir durumdadır."
    )
    return 0 if errors == 0 else 1


if __name__ == "__main__":  # pragma: no cover — elle koşum kanıtı
    raise SystemExit(_run_report())
