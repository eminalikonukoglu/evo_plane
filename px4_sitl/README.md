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
| `sitl.py` | `Tier2Runner` — yapılandırma (`from_config`), kurulum denetimi (`check_px4_install` — gerçek dosya kontrolleri), toplu koşum (`run`) | `run` **stub** (Faz 1) |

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
from px4_sitl import Tier2Runner, detect_wsl, wsl_distro_list

runner = Tier2Runner.from_config({"tier2_max_concurrent": 2, "use_wsl": True,
                                  "px4_dir": "C:/src/PX4-Autopilot"})
print(runner.concurrency)     # 2
print(detect_wsl())           # Windows/Linux algılama
print(wsl_distro_list())      # ör. ["Ubuntu-22.04"]
print(runner.check_px4_install())  # eksiklik listesi (boş = hazır)

runner.run(...)  # NotImplementedError: Faz 1 kalibrasyonunda etkinleşir
```

## Sahiplik

`OWNERSHIP.toml` gereği yalnızca **A6** bu klasöre yazar (glob `px4_sitl/*`);
diğer ajanlar yalnızca okur. Tüketilen girdiler: `aircraft.xml` (A2),
`scenario_pool.parquet` (A3), aday `autopilot_def.json` (A5). Çıktılar
`artifacts/` altından yayınlanır (plan.md §14.4).
