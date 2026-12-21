# px4_sitl — A6: PX4 SITL Katmanı

> Sahip ajan: **A6 (PX4 SITL Katmanı)** · plan.md referansları: §2 karar 11/19/26, §4, §10 risk 1, §14.1–§14.3

## Tier-2 rolü

Evrim hunisinin ikinci kademesidir (plan.md §4): Tier-1'de (JSBSim + PX4 ikizi,
~1M koşu) hızlı elemeden **sınırda kalan** senaryolar burada **gerçek PX4 SITL**
ile doğrulanır — nesil başına hedef **30–50k+ koşu** (karar 19). Aday
otopilotlar (PID / LQR / MPC-CasADi / uyarlamalı) her turda uçurulur; sonuçlar
`flight_result` (sözleşme 4) ve `flight_summary` (sözleşme 5) sözleşmeleriyle
A7'ye (Metrik & Kök Neden) yayınlanır. Go-around `partial_success` sayılır
(karar 9).

## Bileşenler

| Dosya | İçerik | Durum |
|---|---|---|
| `detect.py` | `detect_wsl()` — WSL2 varlık algılama; `wsl_distro_list()` — kurulu dağıtımlar | **Gerçek** |
| `sitl.py` | `Tier2Runner` — yapılandırma (`from_config`), kurulum denetimi (`check_px4_install` — gerçek dosya kontrolleri), **tek-senaryo spike koşumu** (`run`) + `--one-shot` CLI | `run` **gerçek spike** (W4 §2e) |
| `_lazy.py` | `require_pymavlink()` — MAVLink yakalama bağımlılığının tembel yüklemesi (import = yalnız stdlib; CI ``[sim]`` kurmaz) | **Gerçek** |
| `mavlink_capture.py` | UDP 14540/14550 MAVLink yakalama: ham datagram ``.bin`` kaydı + tip başına mesaj sayacı + son-mesaj örnekleri (pymavlink `common` lehçesi, parser-only) | **Gerçek** (W4 §2e) |
| `container_boot.py` | Kanıtlı boot reçetesi koşturucusu: `docker run` argv üretimi (mount + PATH öne ek + partner IP çözümü), `px4-rc.mavlink` `-t` override üretimi, boot keyline bekleyici, **yalnızca kendi konteynerini** durduran `stop_container` | **Gerçek** (W4 §2e) |
| `readiness.py` | `full_report()` — derin hazırlık taraması (dağıtım tablosu, PX4 kaynak/ikili, araç zinciri, RAM/çekirdek, port ön taraması); `ReadinessLevel` merdiveni; `setup_plan()` — SIRALI kurulum planı | **Gerçek** (salt-okunur tarama) |
| `container.py` | `container_report()` — Docker B planı taraması (CLI/daemon, PX4 dev imajı, VM RAM, port ön taraması); `ContainerLevel` merdiveni; `container_setup_plan()` — SIRALI konteyner kurulum planı | **Gerçek** (salt-okunur tarama) |
| `bridge_recipe.py` | `build_recipe()` — F-16U köprü paketi reçetesi (PX4 v1.18 kaynağından okunmuş: model dizini, `22000_jsbsim_f16u` init gövdesi, 3 yama noktası); `render_init_airframe` / `render_bridge_config_xml` / `render_install_commands` / `verify_recipe` — kurulum komutlarını ÜRETİR, koşturmaz | **Gerçek** (salt-okunur üretim + çakışma denetimi) |
| `bridge_config.py` | `BridgeConfig` — frozen köprü yapılandırması (14560 HIL / 14550 GCS, 120 Hz + lockstep gerekçesi); `launch_command()` — gerçek PX4 başlatma komut dizesi üretimi (çalıştırmaz) | **Gerçek** |

## WSL2 stratejisi (plan.md §10 risk 1)

PX4 SITL'ın Windows'ta doğrudan çalışmama riskine karşı strateji:

1. `detect_wsl()` önce Windows tarafında `%SystemRoot%\System32\wsl.exe`
   varlığına, Linux tarafında `/proc/version` içindeki "microsoft" imzasına
   bakar; hiçbir koşulda istisna fırlatmaz (hata = "yok").
2. `wsl_distro_list()` ile kurulu dağıtımlar listelenir (`wsl.exe -l -q`);
   çıktı utf-16/latin-1 toleransıyla kod çözülür.
3. `Tier2Runner.use_wsl=True` seçilirse Tier-2 süreçleri WSL2 içinde koşar;
   **orkestratör (A1) Windows Python'da kalmaya devam eder** — yalnızca Tier-2
   süreçleri WSL'e devredilir. Bu doğrulama Faz 0'da erken yapılır.

## Faz 1 Hazırlık — derin readiness taraması (docs/jet_model_scan.md §5 madde 3)

`readiness.py`, `detect.py`'yi derinleştirir ve **salt-okunur**dür: hiçbir şey
kurmaz/değiştirmez, tüm sorgular timeout'lu subprocess + exception-safe
koddan geçer (wsl.exe UTF-16 çıktısı `detect._decode_wsl_lines` ile
temizlenir). `full_report()` şu denetimleri yapar:

| Denetim | Yöntem |
|---|---|
| WSL dağıtım adı/durum/sürüm | `wsl.exe -l -v` tablosu (UTF-16 toleranslı, `*` = varsayılan) |
| PX4-Autopilot kaynak ağacı | `wsl.exe bash -lc "ls -d ~/PX4-Autopilot …"` + `Makefile` testi |
| Derlenmiş SITL ikilisi | `build/px4_sitl_default/bin/px4` ve aday yollar üzerinde `[ -x ]` |
| Araç zinciri / köprü ajanı | `command -v` döngüsü: make, cmake, gcc, python3, git, MicroXRCEAgent, micro-xrce-dds-agent |
| RAM / çekirdek | stdlib `os.cpu_count` + WSL `free -g` / `nproc` (psutil yok) |
| Port ön taraması | 14540/14550/14560 UDP bind testi — **yalnız plansal bilgi** |

### Hazırlık merdiveni (`ReadinessLevel`)

| Seviye | Anlamı |
|---|---|
| `NONE` | WSL yok — Tier-2 WSL yolu kapalı |
| `WSL_ONLY` | WSL2 var; PX4 kaynak ağacı yok |
| `PX4_SRC` | kaynak var; derlenmiş ikili yok |
| `PX4_BUILT` | ikili var; köprü ajanı (micro-XRCE-DDS) yok |
| `BRIDGE_READY` | ikili + ajan var; kalan iş smoke-test koşumu (sakin hava trim + 1 arıza) |

### `setup_plan()` örneği (seviyeye göre SIRALI adımlar; komut + açıklama)

```python
from px4_sitl.readiness import ReadinessLevel, setup_plan
for cmd, desc in setup_plan(ReadinessLevel.WSL_ONLY):
    print(cmd, "#", desc)
```

Örnek çıktı (kısaltılmış):

```
sudo apt update && sudo apt install -y git make cmake gcc g++ python3 python3-pip ninja-build
   # WSL içi derleme bağımlılıkları (dağıtım içi sudo; kullanıcı şifresi ister ...)
git clone https://github.com/PX4/PX4-Autopilot.git ~/PX4-Autopilot --recursive
   # PX4-Autopilot kaynak ağacını user-space'e klonla (~2–5 GB disk ...)
cd ~/PX4-Autopilot && make px4_sitl_default
   # İlk SITL derlemesi (20–40 dk — gece/sabah koşusuna uygun ...)
```

### Kurulum disiplini

> **Kurulum SABAH, kullanıcı onayıyla.** Bu modülün planladığı adımların
> hiçbiri otomatik koşulmaz; yönetici/sudo gerektirebilecek adımlar (ör.
> ilk WSL dağıtım kurulumu) yükseltilmiş izinle yalnızca kullanıcı
> oturumunda yapılır. Ajanın yapabildiği tek şey: taramak (`full_report`),
> plan üretmek (`setup_plan`) ve komut dizesi hazırlamak (`launch_command`).

## Docker B planı — `container.py` (admin'siz Tier-2 yolu)

WSL yolu gerçek bir dağıtım kurulumu (`wsl --install -d Ubuntu-24.04`) ister;
`container.py` bunu **atlamatanın** ikinci kolunu açar: Docker Desktop zaten
kuruluysa PX4 SITL tamamen konteynerde derlenir/koşulur — **Windows yöneticisi
gerekmez**. Kaynak ağaç host'ta user-space'e (`%USERPROFILE%\PX4-Autopilot`)
klonlanır, derleme ve koşum resmi **`px4io/px4-dev`** imajıyla (Ubuntu LTS derleme
tabanı; Docker Hub API doğrulaması 2026-12: eski `px4-dev-simulation` deposu
kaldırıldı/güncel ad `px4-dev`) mount edilen konteynerde çalışır. Opsiyonel hızlı
kanıt: resmi **`px4io/px4-sitl`** hazir konteyneri (764 MB, başsız SITL) tek
komutla "PX4 konteynerde açılıyor mu?" duman testi verir.

Hazırlık merdiveni (`ContainerLevel`): `NO_DOCKER` → `DAEMON_DOWN` →
`IMAGE_NONE` → `IMAGE_READY`. Tarama yine **salt-okunurdur** (hiçbir şey
çekmez/derlemez/koşturmaz); kurulum planı metin üretir:

```python
from px4_sitl.container import ContainerLevel, container_setup_plan, container_report
rapor = container_report()          # docker CLI/daemon/imaj/RAM/port taraması
print(rapor["level"])               # örn. "IMAGE_NONE"
for cmd, desc in container_setup_plan(rapor["level"]):
    print(cmd)                      # docker pull … / git clone … / docker run …
```

Doğrulanmış örnek tarama (bu makine): docker CLI VAR, daemon CANLI (v29.7.2),
yardımcı imaj `px4io/px4-sitl:latest` VAR (hazir SITL — **duman testi koşuldu:
PX4 banner + `init.d-posix/rcS` boot kanıtı, `artifacts/a6_container_smoke.txt`**),
derleme imajı YOK → seviye `IMAGE_NONE`; Docker VM RAM 5 GiB (`.wslconfig`
bütçesi readiness notuyla paylaşımlı — tek SITL koşumu yeterli olabilir,
2–3 eşzamanlılık için gözden geçirme önerilir). Seviye kararı yalnızca derleme
imajını (`px4io/px4-dev:*`) sayar; yardımcı imaj merdiveni yükseltmez.

### Kurulum disiplini (Docker B planı)

> **Kurulum SABAH, kullanıcı onayıyla.** Bu modülün planladığı adımların
> hiçbiri otomatik koşulmaz; yönetici/sudo gerektirebilecek adımlar (ör.
> ilk WSL dağıtım kurulumu) yükseltilmiş izinle yalnızca kullanıcı
> oturumunda yapılır. Ajanın yapabildiği tek şey: taramak (`full_report`),
> plan üretmek (`setup_plan`) ve komut dizesi hazırlamak (`launch_command`).

Köprü parametre kararları (`bridge_config.py`): HIL state **14560** (JSBSim
köprüsü), GCS **14550** (QGroundControl); 14540 offboard/API için bilinçli
dışı. JSBSim **120 Hz** + `lockstep=True`: 8,33 ms adım jet sınıfı gövde için
yeterli, 16 GB'da 2–3 eşzamanlılık bütçesine (karar 26) uygun; lockstep PX4
saatini sim zamanına kilitler (ana ağaçta `nolockstep.px4board` ayrı bir
değişken olduğu için SITL default'u lockstep'tir) — tekrarlanabilir telemetri
A7 kök-neden analizinin ön koşuludur.

## PX4 kurulum ön koşulları

`Tier2Runner.check_px4_install()` şu denetimleri yapar (gerçek):

- `px4_dir` dolu ve mevcut bir dizin (PX4-Autopilot deposunun kökü),
- kökte `Makefile`,
- `Platforms/PX4-SITL` klasörü,
- `use_wsl=False` ise ana makinede `make` (PATH üzerinde); WSL2 modunda bu
  denetim WSL tarafına devredilir.

Ek ön koşullar (Faz 1 köprü kurulumunda ele alınır): PX4 bağımlılıkları
(`make`, `python3`, `pip` periphery), ilk derleme (`make px4_sitl_default`) ve
JSBSim köprüsü. Ayrıca karar 13.2: kullanılacak PX4 LTS/main sürümü Faz 0'da
netleştirilecek.

## 2–3 eşzamanlılık gerekçesi (plan.md §2 karar 26)

Donanım **16 GB RAM** ile sınırlıdır; her PX4 SITL örneği (simülasyon + JSBSim
köprüsü + telemetri tamponları) belirgin bellek harcar. Tier-2 koşumunun
geliştirme ajanlarıyla ve izleme yüküyle aynı makinede paylaşılması gerektiği
için eşzamanlı PX4 süreci **2–3 ile sınırlıdır** (varsayılan `concurrency=3`,
orkestratörde `tier2_max_concurrent`). Faz 1 hız kalibrasyonu (karar 13.3)
gerçek koşum süresini ölçerek Tier-2 örnekleme stratejisini (risk 2: sınırda
senaryoların önceliklendirilmesi) ayarlar; kuyruk **en kötü senaryo önce**
sıralanır (LPT benzeri dengeleme) ve süreç başına `timeout_s` watchdog'u
zamanaşan koşumu `failure` olarak kaydeder.

## Kullanım

```python
from px4_sitl import (BridgeConfig, ContainerLevel, ReadinessLevel, Tier2Runner,
                      container_report, container_setup_plan, detect_wsl,
                      full_report, launch_command, setup_plan, wsl_distro_list)

runner = Tier2Runner.from_config({"tier2_max_concurrent": 2, "use_wsl": True,
                                  "px4_dir": "C:/src/PX4-Autopilot"})
print(runner.concurrency)     # 2
print(detect_wsl())           # Windows/Linux algılama
print(wsl_distro_list())      # ör. ["Ubuntu-22.04"]
print(runner.check_px4_install())  # eksiklik listesi (boş = hazır)

report = full_report()        # derin tarama: seviye + kaynak + port planı
print(report["level"], report["resources"])
for cmd, desc in setup_plan(report["level"]):
    print(cmd)                # SIRALI kurulum adımları (koşulmaz — SABAH, onaylı)

creport = container_report()  # Docker B planı: admin'siz konteyner yolu
for cmd, desc in container_setup_plan(creport["level"]):
    print(cmd)                # docker pull/clone/run adımları (koşulmaz — onaylı)

cfg = BridgeConfig()          # 14560 HIL / 14550 GCS, 120 Hz, lockstep=True
print(launch_command(cfg))    # gerçek komut dizesi (çalıştırmaz)

# W4 §2e spike — TEK senaryo koşumu (docker daemon'a dokunulmaz):
#   python -m px4_sitl.sitl --one-shot artifacts/arch_chain4/gen0_run/scenarios.json
#   # çıktı: artifacts/a6_tier2_spike/run_<saat>_<id>/{boot.log, raw_udp14540.bin,
#   #        raw_udp14550.bin, tier2_run_summary.json, telemetry_summary.json, keylines.txt}
```

## Tier-2 SPIKE — gerçek boot + MAVLink telemetri (docs/w4_five_agent_plan.md §2e)

`Tier2Runner.run` artık **ilk senaryoyu gerçek PX4 SITL + JSBSim F-16U ile
uçurur** (spike sınırı: tam görev eşlemesi sonraki dalda). Kanıtlı reçete
(``a6_bridge_smoke_keylines.txt``) kodlanmıştır:

1. **İmaj**: `px4dev-jsbsim:v1` — `px4io/px4-dev:v1.18.0` + JSBSim C++ v1.3.3 +
   `jsbsim_bridge` (C++17 yamalı). `px4io/px4-sitl:latest` yalnız stok duman
   imajıdır: JSBSim C++ kitaplığı, köprü derlemesi ve F-16U airframe'i
   olmadığından kanıtlı F-16U boot'unu üretmez.
2. **Host mount**: `%USERPROFILE%\PX4-Autopilot → /root/PX4-Autopilot` (derlenen
   `bin/px4` 50,6 MB host ağacında; `a6_container_build` kanıtı).
3. **Model/dünya**: `sitl_run.sh f16u LSZH` → `PX4_SIM_MODEL=jsbsim_f16u` →
   airframe `22000_jsbsim_f16u` → `SYS_AUTOSTART=22000` (rcS satır 56).
4. **Telemetri**: PX4 MAVLink uçları partner adresini yalnız başlangıçta bilir
   (`mavlink_main.cpp:1197` — varsayılan 127.0.0.1, öğrenme yok). Konteynerde
   PATH öne eklenen `px4-rc.mavlink` override'ı her `mavlink start` satırına
   `-t $MAVLINK_PARTNER_IP` ekler; IP `host.docker.internal`'den çözülür
   (Windows ana makinesine unicast — Docker Desktop UDP yolu duman kanıtlı).
   Ana makine `UDP 14540` (onboard) + `14550` (GCS) dinler.
5. **Yaşam döngüsü**: boot kanıt satırı `Simulator connected on TCP port 4560`
   beklenir; yakalama (varsayılan 90 sn, plan bandı 60–120) bitince
   **yalnızca bizim konteynerimiz** `docker stop` ile durdurulur. Docker
   daemon/motoruna ASLA kill/restart yapılmaz; eşzamanlılık=1 (Docker VM 5 GiB).

Çıktı sözleşmesi (spike): `tier2_run_summary.json` — başlangıç/bitiş zamanı,
süre, boot kanıt satırları, mesaj tipi başına sayaç (HEARTBEAT,
LOCAL_POSITION_NED, ATTITUDE, ...), `sec_per_flight` (sn/uçuş — plan §10 P7'nin
ilk kalibrasyon verisi) ve `telemetry_ref` (artifacts altı ham kayıt yolu).

## MAVLink → flight_summary eşleme taslağı (sonraki dal için)

| MAVLink akışı (port) | flight_summary alanına eşlenebilir | Yöntem taslağı |
|---|---|---|
| `LOCAL_POSITION_NED` (14550) | `touchdown.sink_ms`, `touchdown.agl_ft` | iniş penceresinde `vz` ekstremumu; `z` referansla AGl |
| `ATTITUDE`/`ATTITUDE_QUATERNION` (14550) | `runway_deviation_m`, yörünge hatası | `yaw` + (x,y) LSZH pist doğrultusuna projeksiyon |
| `VFR_HUD` (varsa) / `AIRSPEED` türetim | `touchdown.vc_kt` | `airspeed` iniş eşiğinde örnekleme |
| `GLOBAL_POSITION_INT` (14550) | iniş noktası / runway_exit | lat/lon → pist lokal çerçevesi |
| `SERVO_OUTPUT_RAW_0` (14550) | kontrol yüzeyi aktivitesi / trim | kanal sapma entegrali |
| `COMMAND_ACK` (14540, gelecek dal) | görev komut kabul izleri | komut-ack eşleştirme (offboard 14580 publish gerektirir) |
| `HEARTBEAT` (14550) | outcome sınıflandırması (armed/mode) | `custom_mode`/`base_mode` geçiş zaman çizgisi |
| `STATUSTEXT` (14550) | `failure_reasons` delilleri | PX4 uyarı metinleri (örn. land detector) |

> Bu tablo **taslaktır**: alan eşlemesi ve eşikler sonraki dalın (tam görev
> eşlemesi) işidir; §2e spike yalnız "kanıt sınıfı değişti" kanıtını üretir.

## Sahiplik

`OWNERSHIP.toml` gereği yalnızca **A6** bu klasöre yazar (glob `px4_sitl/*`);
diğer ajanlar yalnızca okur. Tüketilen girdiler: `aircraft.xml` (A2),
`scenario_pool.parquet` (A3), aday `autopilot_def.json` (A5). Çıktılar
`artifacts/` altından yayınlanır (plan.md §14.4).
