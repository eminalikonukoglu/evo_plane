# W12: Düzeltme Planı (5 Ajan)

Tarih: 2026-12-23 · Taban: `v0.18.0` (`0b1a8dd`) + commit edilmemiş W11 dosyaları · Durum: **yalnız plan, kod değişmedi**

Dayanak rapor: [Self-Evolving UAV: kök neden analizi ve yol haritası](https://claude.ai/artifact/1V4qGrbHeU7xb666Wh32WT)

## 1. Amaç

Her gövde adayının kendi otopilotuyla uçtuğu ve daha iyi uçağın gerçekten seçildiği bir evrim döngüsü kurmak. Önce bozuk taban onarılır, sonra ölçüm, otopilot, gövde ve evrim sırayla düzeltilir.

### Düzeltilecek sorunlar

Ölçümler v0.18.0 kopyasında, kol başına 20 gerçek JSBSim uçuşuyla yapıldı.

| No | Sorun | Kanıt | Sorumlu |
|---|---|---|---|
| S1 | İki motorlu modelde yalnız `engine[0]` çalışıyor (`flight.py:1243`) | Taban 14/40, tek motorla 39/40 | A1, A3 |
| S2 | Profil değişince yaklaşma hedefi 150 kt'tan 180 kt'a sıçrıyor (`_profile_speed_bound`) | Seyir 450 → 449 kt: 19/20 → 9/20 | A2 |
| S3 | Taban başarısını denetleyen test yok, CI gerçek uçuş koşmuyor | 1171 test yeşilken taban %35 | A5 |
| S4 | Skorda yakıt, menzil, L/D ve ağırlık yok | `selection.py` formülü | A4 |
| S5 | İniş ölçütü gevşek | Medyan temas hızı 196–208 kt, hedef 150 kt | A1, A4 |
| S6 | Otopilot yeni gövdeye uyarlanmıyor | Büyük kanat: eski kazançla 3/20, yeniden ayarla 11/20 | A2, A4 |
| S7 | Kazanç adımları etkisiz ve yönü sabit tablodan geliyor | 19/20 → 19/20 | A4 |
| S8 | Kanat, deniz seviyesinde 100 m/s için optimize ediliyor | `optimizer.py`; görev 22.000 ft, 450 kt | A3 |
| S9 | Kanat kütlesi tanıma yazılmıyor, adım çok büyük | Açıklık 9,96 → 18,60 m, boş kütle 6400 kg'da sabit | A3 |
| S10 | Nesil başına tek aday, terfi için 20 uçuş | W9b: 580 çiftte 28 iyi, 271 kötü | A4 |
| S11 | Sürenin yaklaşık %90'ı Python döngüsünde, işçi sınırı 5 | Ham JSBSim 1,6 s, uçuş 15,5 s | A1, A4 |

## 2. Başlamadan önce

1. **W11 önce biter.** W11 aynı dosyalara yazıyor (`flight.py`, `run0.py`, `multigen.py`, `airframe/*`). Kendi oturumunda tamamlanır ve commit edilir; W12 o commit'ten başlar. W12 ajanları W11 sürerken bu klasörde çalışmaz.
2. W12 için ayrı dal açılır: `w12-onarim`. Satır numaraları W11 sonrası kayabilir; ajanlar kodu fonksiyon adıyla bulur.
3. Bütün W11 testleri yeşil olmadan W12 başlamaz.

### Senaryo tohumları

Aynı havuz hem ayar hem kabul için kullanılmaz.

| Amaç | Tohum |
|---|---|
| Taban kapısı | 44 ve 145 (20'şer uçuş) |
| Otopilot ayarı ve aday eleme | 1000–1999 |
| Terfi onayı | 5000–5999 |
| Son denetim, yalnız bir kez | 9000–9099 |

## 3. Ajanlar ve dosya sahipliği

Her dosyaya tek ajan yazar. Başka alanda değişiklik gerekiyorsa o alanın sahibine istek yazılır. Bu dağılım W12 süresince geçerlidir; `contracts/OWNERSHIP.toml` kalıcı olarak değişmez.

| Ajan | Rol | Yazabildiği yerler |
|---|---|---|
| **A1** | Uçuş ve ölçüm | `runner_jsbsim/*`, `scenarios/*` |
| **A2** | Otopilot | `px4_twin/*` |
| **A3** | Gövde ve fizik | `airframe/*` |
| **A4** | Evrim ve seçim | `orchestrator/*`, `metrics/*` |
| **A5** | Doğrulama ve entegrasyon | `tests/*`, `contracts/*`, `scripts/*`, `docs/*`, `.github/*`, `README.md`, `CHANGELOG.md`, `pyproject.toml` |

Ajanlar test önerilerini A5'e verir, A5 yazar. Commit'i yalnız A5 yapar. `admin/`, `engine/`, `timelapse/`, `snapshots/` ve `px4_sitl/` bu dalgada değişmez.

## 4. Ortak arayüzler

Kodlamadan önce A5 bunları dondurur. İmza değişikliği A5 onayı ister.

```python
# A2: px4_twin/synthesis.py (yeni)
def synthesize_autopilot(aircraft_def: dict, base_autopilot: dict, *,
                         weights: dict | None = None, seed: int = 0) -> dict
# {"ok", "autopilot_def", "method": "structured"|"lqr", "margins", "trim_points", "reasons"}

# A1: runner_jsbsim/linear.py (yeni)
def linearize_aircraft(aircraft_def: dict, points: list[dict]) -> list[dict]
# nokta başına: {"ok", "alt_ft", "vc_kt", "A", "B", "x_names", "u_names", "trim", "reason"}

# A1: runner_jsbsim/segments.py (yeni)
def run_segment(kind: str, scenario: dict, autopilot_def: dict, aircraft_def: dict) -> dict
# kind: "takeoff" | "approach" | "flare"

# A3: airframe/codesign.py (yeni)
def propose_airframe(aircraft_def: dict, *, genes: dict, max_step: float = 0.10) -> dict
# {"ok", "aircraft_def", "predicted", "constraints", "reasons"}
```

Uçuş özetine eklenecek alanlar (A1 üretir, A4 kullanır, A5 şemaya ekler):

`fuel_used_kg`, `distance_nm`, `fuel_per_nm_kg`, `td_speed_error_kt`, `sink_rate_ms`, `speed_track_rms_kt`, `alt_track_rms_ft`, `control_saturation_frac`

`linearize_aircraft`, A2 tarafından çağrılır. A2 kendi içinde JSBSim kurmaz, böylece uçuşla aynı model kullanılır.

## 5. Dalgalar

```
D1 Onarım      A1 + A2 + A3 + A5  ->  KAPI 1: taban sağlam
D2 Yapı taşları A1 + A2 + A3 + A4  ->  KAPI 2: parçalar tek başına kanıtlı
D3 Birleştirme A4 + A5             ->  KAPI 3: kısa evrim koşusu
D4 Kabul       A5                  ->  KAPI 4: sürüm
```

Bir kapı geçilmeden sonraki dalga başlamaz.

### D1: Tabanı onar

**A1: motorları çalıştır**
- Bütün motorlara `propulsion/engine[i]/set-running` yaz.
- Gazı `fcs/throttle-cmd-norm[i]` ile her motora gönder. Bunu ortak `_write` yolunda yap ki ikiz, flare ve go-around komutları da kapsansın.
- `_engine_patch_blocker` bandı motor başına değil, **toplam itkiye** göre denetlesin.
- Motor arızası senaryosunun anlamını yaz: varsayılan tek motor kaybıdır. Eski "toplam itki kaybı" davranışı ayrı seçenek olarak kalır.

**A3: itkiyi doğru ölçekle**
- `count = 2`, `max_thrust_n = 76000` için her motor 0,589 ölçekle yazılsın; toplam 152 kN olsun.
- Dikkat: motor yaması bugün bant dışı diye atlanıyor. Yalnız ikinci motor açılırsa uçak yaklaşık 2 × 129 kN ile uçar.
- Aynı kuralı W11'in `aircraft_xml.py` üreticisine uygula.

**A2: yaklaşma hızını tek kaynağa bağla**
- `_profile_speed_bound` dallanmasını kaldır.
- Tek kural: hedef = `fw_approach_speed_kt` + (profil yaklaşma hızı − 180). Varsayılan profilde sonuç bugünküyle aynı 150 kt kalır.
- 140 kt tabanı her durumda uygulansın. Daha düşük hız ancak hesaplanan stall hızı izin verirse açılır.

**A5: taban kapısını kur**
- `scripts/baseline_gate.py`: 40 uçuş, paralel, JSON çıktı, eşik altında sıfırdan farklı çıkış kodu.
- Süreklilik testi: seyir 450 ve 449 kt aynı 20 senaryoda karşılaştırılır.
- Simetri testi: rüzgârsız düz uçuşta iki motorun itkisi eşit olmalı.
- CI'a `[sim]` kurulu ayrı bir iş ekle. Her PR'da 8 uçuş, sürüm öncesi 40 uçuş.

**KAPI 1**

| Ölçüt | Şart |
|---|---|
| Taban, tohum 44 + 145 | En az 38/40 tam başarı |
| 450 ve 449 kt farkı | En çok 1 uçuş |
| İki motorun itki farkı | %1'den az |
| Toplam statik itki | Tanımın ±%3'ü |
| Mevcut testler | Yeşil; değişen her pin gerekçeli |

İki motorla 38/40 tutmazsa varsayılan tanım geçici olarak `count = 1` yapılır. İki motorlu uçuş açık iş olarak kalır ve D2 beklemez.

### D2: Yapı taşlarını kur

**A1: ölçüm, parça testleri ve hız**
1. Bölüm 4'teki özet alanlarını ekle. `fuel_end_lbs` uçuş sonucunda zaten var ama özete taşınmıyor.
2. `linear.py`: `do_trim` ve `FGLinearization` ile en az 6 nokta çöz. Sonucu sonlu farkla karşılaştır. FCS durumlarının modele girip girmediğini raporla.
3. `segments.py`: yaklaşma ve flare'i tam görev uçmadan sına.
4. Sinüs rüzgârın yanına tohumlu Dryden türbülansı ekle. Eski model seçenek olarak kalsın.
5. Hız: özellik okumalarını azalt, durum okumasını adım başına bire indir, telemetri kapalıyken gereksiz işi atla. Hedef en az 2 kat hız, aynı sonuç. Yetmezse Numba veya Rust ayrı iş olarak önerilir.

**A2: otopilot sentezi**
1. **Aşama 1, yapısal ayar:** mevcut 14 pitch, gaz, yatış ve flare parametresini parça testleriyle ara. Bu yolun işe yaradığı ölçüldü (3/20 → 11/20).
2. **Aşama 2, LQR:** hız ve irtifa noktalarında kazanç hesapla, `gain_schedule` bloğuna yaz. Enerji yönetimi için TECS kullan.
3. Aşama 2 ancak aynı havuzda Aşama 1'i geçerse varsayılan olur. Geçemezse Aşama 1 kalır.
4. Flare yetkisini taban servosundan ikize devret. Eski servo yedek kalsın.
5. Marj şartı: kazanç marjı en az 6 dB, faz marjı en az 45°.

**A3: bütün uçağı tasarla**
1. Hedefi iki noktaya taşı: 22.000 ft seyir ve yaklaşma. Amaç, mil başına yakıt.
2. `codesign.py`: `asb.Opti` + `AeroBuildup` ile açıklık, veter, sivrilme, burulma, süpürme, kuyruk ve trimi birlikte çöz.
3. Kısıtlar: statik marj, yaklaşma hızı, kök eğilme momenti, kanat yüklemesi, kumanda yetkisi. Kutu sınırına dayanan sonuç "kısıt eksik" uyarısı verir.
4. `mass_budget.py` sonucunu tanıma yaz: boş kütle, CG ve atalet.
5. Açıklık ve alan nesil başına en çok %10 değişsin.
6. W11'in `screening.py` modülü tamamlandıysa eleme için onu kullan, ikinci bir kopya yazma.

**A4: seçim kuralı** (sentetik verilerle geliştirilir, D3'te bağlanır)
1. **Önce güvenlik:** kaza ve sert iniş artmaz, iniş G'si en çok 3,0, temas hızı hatası en çok 15 kt, hız takibi yeterli.
2. **Sonra performans:** mil başına yakıt, boş kütle ve iniş mesafesine göre Pareto sıralaması.
3. Yakıt kıyası yalnız iki tarafın da tamamladığı senaryolarda yapılır. Yavaş uçarak yakıt kazanan aday hız şartında elenir.
4. Terfi, 250 eşleştirilmiş uçuşla ve güven aralığıyla verilir. Sonuç belirsizse 500'e çıkar.

**KAPI 2**

| Parça | Şart |
|---|---|
| Lineer model | Sonlu farkla baskın modlarda en çok %10 fark |
| Sentez, sağlam taban | En az 38/40 |
| Sentez, sondanın 18,6 m kanadı | Yeni havuzda en az 15/20 (bugün 11/20) |
| Temas hızı | Medyan hata en çok 15 kt |
| Gövde önerisi | Tanımdaki kütle, bütçeyle en çok %2 farklı |
| Uçuş hızı | En az 2 kat; 40 uçuşta sonuç etiketleri aynı |
| Seçim | Sentetik testte: aynı aday en çok %5 terfi eder, %5 daha iyi yakıt seçilir |

### D3: Evrim döngüsünü birleştir

**A4**
1. Yeni nesil akışı:
   1. 16 aday üret (CMA-ES ve çeşitlilik arşivi).
   2. Uçamayacak olanları AeroSandbox ile ele.
   3. Kalanların her birine `synthesize_autopilot` uygula.
   4. Parça testleriyle 4 adaya indir.
   5. 4 adayı ve şampiyonu aynı 20 senaryoda uçur.
   6. En iyiyi yalnız umut veriyorsa 250 uçuşla onayla.
2. Sabit aksiyon tablosu yön vermesin; yalnız rapor açıklaması olarak kalsın.
3. Gövde, yalnız otopilot ve birlikte değişiklik katkısını ayrı kaydet.
4. İşçi sınırını 5'ten `çekirdek sayısı − 4`'e çıkar, `EVO_WORKERS` ile değiştirilebilsin.
5. Uçak ailelerini ayrı nişlerde tut. D3'te yalnız konvansiyonel aile uçar.
6. Eski yol `--strategy legacy` ile bir sürüm boyunca kalsın.

**A5**
- Aynı tohumla iki koşunun aynı sonucu verdiğini sına.
- Yarıda kesilen koşunun `--resume` ile sürdüğünü sına.
- Eski skorlarla yeni skorların karşılaştırılmasını engelle; rapora `score_version` yaz.

**KAPI 3:** 5 nesillik koşu, 0 altyapı hatası. Adayların en az yarısı güvenlik şartlarını geçer. En az 10 farklı gövde uçar.

Uçuş bütçesi: nesil başına yaklaşık 100 tam uçuş, onay varsa 500 ek uçuş. Bugünkü ölçülen hızla (22 işçi, yaklaşık 1,15 uçuş/s) bu 1,5 ile 9 dakika eder. Sentez ve parça testleri bu hesabın dışındadır.

### D4: Kabul ve sürüm

A5, 20 nesillik koşuyu yürütür ve şampiyonu 9000'li tohumlarda bir kez sınar.

**KAPI 4**

| Ölçüt | Şart |
|---|---|
| Güvenlik | Şampiyon tabandan kötü değil, 100 uçuşta en az %97 tam başarı |
| Performans | Mil başına yakıt en az %5 düşük, güven aralığı sıfırı içermiyor |
| Birlikte tasarım kanıtı | Yeni gövde + yeni otopilot, yeni gövde + eski otopilotu geçer |
| Tekrarlanabilirlik | İkinci bir evrim tohumu da tabanı geçer |

Şart tutmazsa rapor bunu açıkça yazar, eşik sonradan gevşetilmez. Şart tutarsa README'deki LQR, MPC ve Tier-2 iddiaları gerçek duruma göre düzeltilir ve sürüm çıkar.

## 6. Kapsam dışı

- 500 nesillik koşu: KAPI 4 sonrasında.
- Uçan kanat, V-kuyruk ve canard uçuşu: konvansiyonel aile KAPI 4'ü geçince.
- MPC, uyarlamalı kontrol ve toplu PX4 SITL doğrulaması.
- Panel, TLS ve timelapse geliştirmeleri.

## 7. Riskler

| Risk | Önlem |
|---|---|
| W11 ile dosya çakışması | W11 commit edilmeden başlanmaz |
| İki motor düzeltmesi başka davranışları bozar | Geçici `count = 1` yolu |
| Lineer model uçuşu temsil etmez | Sonlu fark kontrolü; Aşama 1 yedeği |
| Otopilot ayar havuzunu ezberler | Ayrı tohumlar, tek seferlik son denetim |
| Optimizasyon model hatasını sömürür | %10 adım sınırı, sınıra dayanma uyarısı |
| Hızlandırma fiziği değiştirir | 40 uçuşta birebir karşılaştırma |

## 8. Her ajanın teslim biçimi

1. Değişen dosyalar ve kısa gerekçe.
2. Önce ve sonra ölçümü: aynı senaryolar, uçuş sayısı ve komut.
3. Çalışmayan veya ertelenen işler. **Ertelenen iş varsayılan uçağı etkiliyorsa kapı geçilmez.** S1 tam olarak bu yüzden kaçtı.
4. `ruff check .` ve ilgili testlerin sonucu.

## 9. Verilen kararlar

Kullanıcı kararları devretti (2026-12-23).

| Konu | Karar | Neden |
|---|---|---|
| W11 | Bitsin ve commit edilsin, W12 sonra başlasın | 13:01'de hâlâ yazılıyordu; yarıda kesmek kodu tutarsız bırakır |
| W11 sonrası evrim | KAPI 1 geçilmeden evrim koşusu ve 500 nesil yok | Bozuk tabanla alınan sonuç yanıltıcı olur |
| Performans hedefi | Mil başına yakıt | Görev sabit rotalı; havada kalış süresi yavaş uçmayı ödüllendirir |
| Motor sayısı | Hedef iki motor. KAPI 1 tutmazsa geçici olarak tek motor | Tek motorlu taban 39/40 ile kanıtlı |
| Otopilot | Önce yapısal ayar, LQR ancak onu geçerse | Yapısal ayarın yararı ölçüldü, LQR'ınki henüz ölçülmedi |
| Kapı eşikleri | Bu belgedeki değerler geçerli | Sonuç görüldükten sonra gevşetilmez |
| Yayın | `main` dalına birleştirme yalnız KAPI 4 sonrasında | Önceki sürüm bozuk tabanla çıktı |
