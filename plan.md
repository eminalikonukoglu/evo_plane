# Self-Evolving UAV — Kapalı Döngü Eş-Tasarım (Co-Design) Motoru

> **Durum:** v0.16.0 — **W7 (uçuş kalitesi, UX/güvenlik düzeltmeleri, zincir 7 tabanı) kapandı** (C1 kontrol + C3 profil + 5 ajanlı UX denetimi + 5 ajanlı düzeltme dalgası A1–A5 + koordinatör). Uçuş: kalkış geçişi düzeltildi (faz 0 hız PI kapalı → askeri güç rampası, ~22–26 s kalkış; faz 1 bumpless devir; AGL<30 ft aileron tavanı; takım WOW/AGL koruması; `gear_up` göbek inişi dalı; elevator LPF τ=0,08 s); W7 90 uçuşluk resmi A/B (`scripts/w7_batch.py`, `artifacts/w7_quality`): tam başarı **%82,2 → %88,9** (74→80), max G p99 **5,278 → 4,051**, ortalama 3,421 → 2,294, >3 g **54 → 14** iş, kaza %2,2 sabit; temiz demo max G 4,443 → **1,748**; kalan 14 işin 13'ü `sensor_noise`. `profile.approach_speed` eşlendi (A3). Zincir 7 aynı-tohum aksiyonsuz taban koşusu: evrilmiş nesillerle 20/20 aynı outcome (dürüst düzeltme: fark fallback→twin-real + seed havuzu; aksiyon etkisi gösterilemedi). UX denetimi (`docs/ux_audit_report.md`): 54 hata + 36 eksik özellik; düzeltme dalgası A1 (panel UI yenilendi: F01–F18 + H10/H11/H27–H36/H43–H49), A2 (admin/auth: H01/H07–H09/H11/H13/H22–H26/H37–H42 + `/api/users`, telemetri CSV, `DELETE /api/jobs/<id>`, storage/prune, `admin.tls`, set-password/rotate-secret), A3 (store sözleşmesi + H02/H04/H14/H16–H18/H20/H52/H54 + `doctor`/`workers`/`jobs`/`job`/`batch`/`audit`/`backup`/`vacuum`/`set-default-def`), A4 (worker: lease yenileme, DB dayanıklılığı, havuz terminate, işçi/parça başına iptal dizini, `--progress-interval/--log-file/--stop-file`; runner `safe_name`; scenarios: boş hücre, CSV kaçış simetrisi, model doğrulama, CLI), A5 (docs/operator_guide, scripts/_demo_common, README, orchestrator sürüm/`run` yönlendirmesi). Test **500 → 711**; ruff temiz; editable metadata 0.16.0. Kısmi/ertelenen: G13 `run-gens --resume`; TLS canlı el sıkışma testi (openssl yok). Önceki: W6.3 (v0.15.0), W6.2 (v0.14.0), W6.1 (v0.13.0), W6 (v0.12.0), W5 (v0.11.0), W4 (v0.10.0). Ayrıntı: `docs/w6_queue_admin_report.md` (§14 W7), `docs/ux_audit_report.md`. **W8 (2026-12-22) — 30 epokluk adil twin-real tabanlı zincir** (`artifacts/w8_chain`): 30/30 tamam, 0 hata, 22.4 dk, ort 44.4 sn/epok; şampiyon **gen_014** (skor 0,5515, %95, max G p99 3,240); taban gen_000 %90 / 3,205 / 0,5443; yalnız gen_014 `promoted` (gen_003, gen_008 %100 ama G cezasından `held`); süreler `epoch_times.json`, HTML `artifacts/preview_w8/index.html`, ayrıntı `docs/w8_chain_report.md`.
> **KALAN:** (1) Morfoloji genlerinin (profil, λ, burulma) JSBSim uçuş dinamiğine geri beslenmesi ve planform turuna kuyruk etkileşimi; (2) A5 yaklaşma-hız yasasının doğru tasarımı — gaz hedefi uyumu + kapı-altı pitch-down yok (`_VC_LAW_ENABLED=False` hâlâ kapalı; W7'de yapılmadı); (3) max G ≤ 3,0: temiz demoda 1,75–1,93 sağlandı, W7 90'da 14/90 >3 g → 13'ü `sensor_noise` (gürültü-farkındalıklı süzgeç / gerçek p,q,r durum sözleşmesi), 1'i `cg_shift` sert iniş; (4) Tier-2 toplu doğrulama koşuları; (5) span cezası (optimizasyon modelinde span-bending/kütle terimi); (6) otomatik aksiyonsuz A/B (W8'de taban twin-real yapıldı, 30 epokluk zincir koşuldu, süre kaydı + HTML eklendi; zincir 7'de aksiyon etkisi gösterilememişti); (7) kooperatif iptalin tek uçuş (`run_flight`) ortasında da kesilebilmesi (C4 yapılmadı); (8) oturum iptal listesi/2FA, yaygın-parola kara listesi, eşzamanlı bağlantı semaforu (30 sn soket zaman aşımı var); (9) TLS canlı el sıkışma testi (`openssl` kurulu ortamda) ve sertifika yenileme otomasyonu; (10) telemetri arşivleme/zamanlanmış saklama katmanı; (11) çok büyük partide `done_summaries`/`scenario_map` akışlı hâle getirme + breakdown önbelleği; panel kırılım hızlı süzgecinin 20 000 iş sınırı; (12) kullanıcı dosyası yazma kilidi + çok makine dağıtımı; (13) ileri şema migration aracı; (14) `run-gens --resume` (multigen durum saklamıyor; uyarı + ayrı `--root` önerisi var)

## 1. Vizyon

Sistem, tek yönlü bir test aracı değildir; her nesilde (jenerasyonda) **uçağın aerodinamik gövdesini** ve **otopilot kontrol yasalarını birlikte** evrimleştiren bir Kapalı Döngü Eş-Tasarım (Closed-Loop Co-Design) Motorudur.

Havacılık mühendisliğinde *Control Co-Design (CCD)* adı verilen bu yaklaşımda uçak ve otopilot birbirinden bağımsız değildir; birbirinin sınırlarını telafi ederek birlikte gelişir.

**Başlangıç noktası:** JSBSim'deki hazır bir **jet** modeli; gövde AeroSandbox ile yeniden-parametreleştirilip evrime açılır.

**Hedef:** Evrim geçirmiş, milyonlarca ekstrem senaryodan kanıtlanmış, **"efsane" bir jet uçağı + otopilot çifti** — kaza oranı ~0, sert rüzgârda ve arıza yükünde jilet gibi görev tamamlayan bir uçak.

## 2. Karar Kaydı (30 Soruluk Anket Sonucu)

### A. Uçak ve Senaryo Tanımı

| # | Konu | Karar |
|---|------|-------|
| 1 | Başlangıç uçağı | **JSBSim hazır jet modeli**; amac evrimle efsane bir jet. Aday taraması Faz 0'da: **F-16 (önerilen)**, T-38 sınıfı jet trainer, 737 sınıfı yolcu uçağı |
| 2 | Sınıf/ölçek | Başlangıç modelinin sınıfı belirler (F-16 → ~9–12 t; 737 → 40–80 t; nesil süreleri buna göre değişir) |
| 3 | Senaryo kapsamı | **Tam görev profili** (kalkış → tırmanış → seyir → yaklaşma → iniş) |
| 4 | Arıza türleri | **Hepsi:** motor (turbofan) arızası, flap/iniş takımı arızası, CG kayması/aşırı yük, sensör gürültüsü/gecikme |
| 5 | Rüzgâr aralığı | **0–40 kt** (sabit yan, baş, karma) + gust + **shear katmanı** (Dryden türbülansı yok) |
| 6 | Ağırlık/CG | **MTOW + %20 aşırı yük** + ileri/geri CG kaymaları |
| 7 | Senaryo üretimi | **Grid + Monte Carlo hibrit** |
| 8 | Başarısızlık tanımı | **Hepsi:** kaza, sert iniş (G > 3.0), pistten çıkma, görev hedefi kaçırma |
| 9 | Go-around politikası | **Yarı başarı** (go-around yapan uçuş tam başarı sayılmaz; nihai hâlâ iniş zorunlu) |

### B. Otopilot ve Evrim Döngüsü

| # | Konu | Karar |
|---|------|-------|
| 10 | Otopilot yarış havuzu | **Modern yöntemler dahil:** PID, LQR, MPC/uyarlamalı, PX4 tabanlı |
| 11 | Otopilot platformu | **Gerçek PX4 SITL** |
| 12 | Otopilot evrim düzeyi | **Kazanç + yapı** (parametre + kontrol bloğu ekleme/çıkarma) |
| 13 | Gövde optimizasyonu | **Gradyan tabanlı** (AeroSandbox) |
| 14 | Evrimleşecek geometriler | **Hepsi:** kanat açıklığı/alanı, kuyruk hacmi/alanı, iniş takımı boyu, ok açısı, CG, kontrol yüzeyi boyutları |
| 15 | Geometri kısıtları | **Sabit limit kutusu** (jet için cömert tutulur; hedef "efsane jet") |
| 16 | Başarı hedefi | **%99 görev başarı + max G ≤ 3.0** |
| 17 | Durma kriteri | **Plateau: 3 ardışık nesilde < %0.05 iyileşme → dur** |
| 18 | Tier-1 eleme kontrolcüsü | **PX4 ikizi** — şampiyon PX4 kontrol yasalarının yüksek sadakatli hızlı Python replikası (~1M koşu hızı korunur) |
| 19 | Tier-2 doğrulama hacmi | **30–50k+ koşu / nesil** (gerçek PX4 SITL) |
| 20 | MPC/uyarlamalı araç seti | **CasADi** |

### C. Operasyon

| # | Konu | Karar |
|---|------|-------|
| 21 | Veri saklama | **Sadece snapshotlar** |
| 22 | Timelapse formatı | **Tek sayfalık interaktif HTML oynatıcı** |
| 23 | Çalışma ortamı | **Windows Python** (PX4 SITL gerekirse WSL2 katmanı; bkz. Bölüm 10 risk) |
| 24 | Paralelleştirme | **Python multiprocessing** (5 çekirdek → 5 süreç) |
| 25 | İnsan onayı | **Tam otomatik gece koşuları**; timelapse sabah izlenir |
| 26 | Donanım | **16 GB RAM** → Tier-2'de **2–3 eşzamanlı PX4 süreci** |
| 27 | Depo | Klasör adı düzeltildi: `self_evolving_uav` |
| 28 | İlk çıktı | **Faz 0+1:** iskelet + Gen 0 taban çizgisi |
| 29 | Gövde hattı | **F-16 → F-16U dönüşümü:** Gen 0 = insanlı F-16 referans taban çizgisi; evrim hedefi **insansız varyant** (pilot+koltuk+kanopi kaldırılır ~136 kg, otonomi/datalink + sensör paketi eklenir, CG ileri→geri kayar, payload bölmesi 0–200 kg parametrik) — QF-16 sınıfı meşru dönüşüm hattı |
| 31 | Tier-1 hız | **Seyir sıkıştırma `cruise_speedup=4.0`** gece Tier-1 koşularında açıkça seçilir (gerçek ölçüm: %29 duvar kazancı, outcomes korunur; 8× reddedildi — G>3 fizik ihlali; `speedup=1` yayın taban çizgisi bayt-determinizmli kalır). Kod varsayılanı 1.0; orkestratör yapılandırmasında 4.0 |
| 32 | Tier-2 Docker B planı | **`px4_sitl/container.py`** — PX4 SITL derleme/koşum Docker konteynerinde (resmi **`px4io/px4-dev`** derleme tabanı; Docker Hub API doğrulaması 2026-12: eski `px4-dev-simulation` deposu yok; opsiyonel hızlı smoke: `px4io/px4-sitl` 764 MB hazir SITL); kaynak host'ta user-space klonlanır. Windows yöneticisi VE `wsl --install` gerektirmez; Docker Desktop daemon'ı yeterli (doğrulanmış: v29.7.2 canlı, seviye `IMAGE_NONE` → plan: pull → clone → konteyner derleme → koşum). WSL yolu (karar 11) alternatif olarak kalır; tarama salt-okunur, kurulum kullanıcı onayıyla |
| 33 | Arıza taban dağılımı (A3) | **Stratified arıza profili** kabul edildi — eski MC/grid arıya zinciri arşivlendi, **aynı seed eski havuzu birebir üretmez** (kabul: eski dağılım faz-şiddet ekseninde bilgi yoksunuydu). Yeni taban: none %40 + 4 tür eşit ağırlık, kritik-faz öncelikli faz ağırlıkları, tür-bantlı şiddet; `gen_failure_stratified(n)` 20 tür-faz hücresinde dengeli matris üretir. Şema 1.0.0 DONMUŞ kaldı (failure.{type,onset_phase,severity} tamamı kullanıldı — ek alan gerekmedi); özel dağılım için `ScenarioGenerator(..., failure_distribution=FailureDistribution(...))` |
| 34 | Şampiyon seçim kuralı (A1/orkestratör) | **Bileşik skor** = tam başarı ×1.0 + yarı ×0.5 + G (ters; 3.0 sınır üstü negatif ceza, ideal 1.0) ×0.3 + tailstrike (ters) ×0.2, ölçülebilir bileşene normalize; **promote eşiği +0.0001** (tie-breaker) — altındaki her aday HOLD → şampiyon korunur, sonraki tur şampiyon tanımından türetilir (tekrar-sarma; reddedilen adayın paketi ezilmez). Plateau artık şampiyon zincirinden ölçülür. Gerçek 5-nesil koşum: gen_001+002 promoted (kıl payı +0.00045), 003+004 held, duruş `champion=gen_002 skor 0.4006` |
| 35 | Kanat gradyanında yapısal fizik (A2) | **`impose_structural=True` zincirde AÇIK** (`orchestrator.run0.GRADIENT_IMPOSE_STRUCTURAL`): kütle geri-beslemesi (kanat kesri 0.13, alan çapası Gen 0 27.87 m²) + karar 16 max-G sert cezası → optimum kutu üst köşesinden **iç bölgeye çekilir** (ölçümlü koşum: b=14.0, S=29.651 m², J %43.29↓, n_limit 2.81 ≤ 3.0, MTOW_est 12053 kg). Dürüst sınıf: açıklık span-bending cezası yokluğunda kutu üstünde kalır (Faz 3 devamı). Aero tabloları: `xml_export`'a **aero-scaling katmanı** (`aero_scaling=True`) — LIFT α-eksenli tablolar + CDDh polar'ı VLM oranlarıyla ölçekler; Gen 0 çapasında tablolara dokunulmaz (bayt-uyum); determinizm sha256 eşit; JSBSim iki model de yüklenir (α=5° CL: stok 0.4096 → ölçekli 0.4461) |
| 36 | Go-around + arıza derinliği (A4/koşum) | **GA = yarı başarı** (karar 9 koşumda): INIS'te \|sapma\|>200 m VEYA flare penceresi batış>6,0 m/s VEYA hız<130 kt → 60 sn güvenli tırmanış, `partial_success`; koruyucular: AGL<100 ft altında GA denenmez, itki kapasitesi<0.20'de GA denenmez (motor şiddeti ≳0.6 normal failure yolu) — GA kaza ikamesi DEĞİL (grid'de 2 senaryo GA'ya rağmen failure/crash doğrulandı). Şemalar DONMUŞ kaldı (`partial_success` enum zaten vardı). Arıza derinliği: engine spool-down (τ=1.8 sn üstel; %86/@3 sn, %96/@6 sn), flap_gear sev-bantlı (≥0.5 donma / 0.3–0.5 rampalı 2–4 sn / ≤0.3 normal), cg_shift τ=1.5 sn rampa, sensor_noise baro+hız kanalları (RNG akışı sonuna eklendi → eski diziler korunur) |
| 37 | İkiz state sözleşmesi + entegrasyon bulgusu | **`_twin_state` = 10 zorunlu + opsiyonel `cross_m`** (koordinatör, A5 aktarımı): ikizin enine-iz PD döngüsü devreye girdi — entegrasyon zinciri (5 nesil, seed 43, 125 sn) sapmayı **0,1–0,2 m**'ye indirdi (gece: 246–3292 m); max_g_p99 3.323→1.593; şampiyon kuralı + tekrar-sarma + boost ×1→×4 + dürüst plateau canlı (`champion=gen_001`). **Kalan tek engel:** TD-anı nz sivrilmesi >3,0 g → `hard_landing` (batış 2,0–2,2 m/s zaten <3,0; flare derotasyon rötuşu sonraki dalga — dar ve ölçülmüş hedef). GA bu havuzda uyuyor (tetik koşulları oluşmuyor — beklenen) |

## 3. Mimari Kural: Hesap ve İzleme Ayrık

- Tüm testler **headless**, 5 çekirdekte tam hızda akar (Windows Python + multiprocessing).
- Canlı dashboard **yok**; nesil sonunda yalnızca hafif "Evrim Özeti Paketi" (snapshot) diske yazılır.
- Süreç bitince tek tıkla çalışan **Evrim Timelapse Oynatıcısı** (HTML) tüm gelişimi film gibi izletir.
- İzleme, hesaplamayı %1 bile yavaşlatmaz (~200 MB RAM, yalnız açıkken).
- Koşular **tam otomatiktir**; insan onayı yalnızca plateau sonrası sonuç incelemesinde girer.

## 4. Evrim Döngüsü (Nesil Başına Akış)

Gerçek PX4 SITL uçuş başına pahalıdır; milyonluk senaryoyu doğrudan onunla koşmak pratik değildir. Çözüm: **iki kademeli huni (funnel)**. Tier-1'de şampiyon PX4 kontrol yasalarının **yüksek sadakatli Python ikizi** uçurulur (hız korunur, eleme gerçekçidir); Tier-2'de sınırda kalanlar **gerçek PX4 SITL** ile doğrulanır.

```
   [ NESİL N: UÇAK TASARIMI (AeroSandbox) ]
   Kanat açıklığı/alanı, kuyruk hacmi, iniş takımı boyu, ok açısı, CG, kontrol yüzeyleri
   (Baz: JSBSim hazır jet modeli — yeniden-parametreleştirme, sabit limit kutusu)
                         │
                         ▼  (Yeni uçak fiziği JSBSim XML'e aktarılır)
   [ SENARYO HAVUZU: Grid + Monte Carlo ]
   Tam görev profili · 0–40 kt + gust + shear · MTOW+%20 · 4 arıza türü
                         │
                         ▼
   [ TIER-1: HIZLI ELEME (JSBSim + PX4 İKİZİ, 5 çekirdek, ~1M koşu) ]
   Şampiyon kontrol yasalarının yüksek sadakatli Python replikasıyla uçurulur
                         │
                         ▼  (Sınırda hayatta kalanlar + rastgele örneklem)
   [ TIER-2: GERÇEK PX4 SITL DOĞRULAMASI (30–50k koşu, 2–3 eşzamanlı süreç) ]
   Aday otopilotlar: PID / LQR / MPC(CasADi) / uyarlamalı kazanç+yapı varyantları
                         │
                         ▼  (En kötü başarısızlar ayıklanır)
   [ KÖK NEDEN ANALİZİ (Hata Ayrıştırıcı) ]
   ├─► Sorun Fiziksel mi? (rudder doyumu, tailstrike, kaldırma yetersizliği)
   │      └──► AeroSandbox gövdeyi gradyan-tabanlı yeniden optimize eder ──┐
   │                                                                        │
   └─► Sorun Kontrol Mü? (salınım, geç flare, arıza sonrası toparlanma)     │
          └──► PX4 kazançları ve kontrol yapısı güncellenir ─────────────────┤
                         │
                         ▼
   [ SNAPSHOT KAYDI ] ──►  (NESİL N+1 BAŞLAR)
```

| Adım | Araç | Çıktı |
|---|---|---|
| 1. Gövde yeniden-parametreleştirme + optimizasyon | AeroSandbox (gradyan tabanlı) | Geometri + aero katsayılar → JSBSim XML |
| 2. Senaryo havuzu üretimi | Grid + Monte Carlo üretici | ~1M senaryoluk havuz |
| 3. Tier-1 hızlı eleme | JSBSim + **PX4 ikizi** (Python) | Hayatta kalan + sınırda olanlar |
| 4. Tier-2 PX4 SITL doğrulama | PX4 SITL + JSBSim köprüsü (2–3 süreç) | Gerçek otopilot sonuçları |
| 5. Kök neden analizi | Hata ayrıştırıcı | Fiziksel mi / kontrol mü etiketi |
| 6. Güncelleme | AeroSandbox veya PX4 tarafı | Yeni gövde veya yeni kontrol yasası |
| 7. Snapshot | Kaydedici | `gen_NNN/` paketi → sonraki nesil |

## 5. Nesil Projeksiyonu (Beklenen Evrim Hikâyesi)

- **Gen 0 — Hazır jet + PX4 varsayılan kazançlar:** Seçilen JSBSim jet modeli geometrisi olduğu gibi; PX4 varsayılan parametreleriyle tam görev profili taraması. *Beklenen sonuç:* Sakin havada görev başarılı; 40 kt yan rüzgârda pistten çıkma, MTOW+%20'de tailstrike, turbofan arızasında yetersiz toparlanma.
- **Gen 1 — F-16U dönüşümü + gövde evrimi #1 (karar 29):** İnsanlıdan insansıza geçiş: pilot+koltuk+kanopi ~136 kg kaldırılır, otonomi/datalink/sensör paketi +45 kg eklenir, payload bölmesi 0–200 kg parametrik; CG ileri→geri kayar. Ardından Tier verisinin fiziksel kök nedenlerine göre kanat açıklığı/alanı, kuyruk hacmi, iniş takımı boyu, ok açısı ve kontrol yüzeyleri **sabit limit kutusu** içinde gradyan-tabanlı optimize edilir.
- **Gen 2 — Otopilot evrimi (gövde sabit):** Yeni atalet momenti eski kazançları hantal bırakır. PID / LQR / MPC(CasADi) / uyarlamalı adayları Tier-2'de yarışır; kazanç **ve** yapı değişiklikleri evrilir.
- **Gen N — Uç durum mükemmelleşmesi:** Görev başarısı %99'a ve G ≤ 3.0'a yaklaştıkça iyileşme yavaşlar; **3 ardışık nesilde < %0.05 iyileşme** görülünce evrim durur ve timelapse üretilir.

## 6. Senaryo Tanımı ve Başarı Ölçümü

**Görev profili (tam görev):** kalkış → tırmanış → seyir → yaklaşma → iniş.

**Parametre aralıkları:**

| Parametre | Aralık |
|---|---|
| Rüzgâr hızı | 0–40 kt (yan, baş, karma) + gust + irtifa-bağımlı shear katmanı |
| Kütle | Boş ağırlık → MTOW + %20 |
| CG | İleri/geri kayma (limit dahili ve sınır aşımı denemeleri) |
| Arıza enjeksiyonu | Motor, flap/iniş takımı, CG/aşırı yük, sensör gürültüsü/gecikme |
| Üretim yöntemi | Kritik köşeler grid + boşluklar Monte Carlo |

**Başarısızlık kriterleri (herhangi biri = başarısız):** kaza · iniş G > 3.0 · pistten çıkma/kabul edilemez sapma · görev hedefi kaçırma.

**Go-around:** Yapılan go-around **yarı başarı** olarak kaydedilir (tam başarı sayılmaz); raporlarda tam/yarı başarı ayrı sayaçlarla izlenir.

**Metrikler:** tam görev başarı %, yarı başarı %, kaza oranı, max G, sink rate, tailstrike oranı, pist sapması, yaklaşım sapması, arıza sonrası toparlanma süresi.

**Hedef:** tam görev başarısı **≥ %99**, max G **≤ 3.0**.

## 7. Teknik Bileşenler

| Bileşen | Görev |
|---|---|
| Python orkestratör | Nesil döngüsünü yönetir; Windows Python üzerinde, tam otomatik |
| AeroSandbox | Hazır jet modelini yeniden-parametreleştirir, gradyan-tabanlı optimize eder |
| JSBSim | Fizik motoru; Tier-1 headless toplu koşum |
| **PX4 ikizi** | Tier-1 kontrolcüsü: şampiyon PX4 yasalarının yüksek sadakatli hızlı Python replikası |
| PX4 SITL + JSBSim köprüsü | Tier-2 gerçek otopilot doğrulaması (16 GB'da 2–3 eşzamanlı süreç) |
| CasADi | MPC/uyarlamalı otopilot adaylarının modelleme araç seti |
| Senaryo üretici | Grid + Monte Carlo havuz üretimi (rüzgâr+k gust+shear, kütle, CG, arızalar) |
| Hata ayrıştırıcı | Başarısızlıkları fiziksel/kontrol olarak sınıflandırır |
| Snapshot yazıcı | Nesil sonunda 4 dosyalık özet paketi yazar |
| Timelapse oynatıcı | Tek sayfalık HTML oynatıcı |

## 8. Snapshot Spesifikasyonu (Nesil Başına ~Birkaç MB)

```
evolution_snapshots/
├── gen_000/
│   ├── aircraft_mesh.json       # O nesildeki uçağın 3D kanat/gövde koordinatları (AeroSandbox)
│   ├── autopilot_graph.mmd      # PX4 kontrol yapısı: blok şeması + kazanç özeti (Mermaid)
│   ├── champion_flight.parquet  # O neslin en zorlu senaryodaki örnek görev kaydı (100 Hz)
│   └── metrics.json             # Tam/yarı başarı %, max G, rüzgar limiti, tailstrike oranı
├── gen_001/
│   ...
└── gen_010/
```

## 9. Evrim Timelapse Oynatıcısı (HTML)

Tüm nesiller tamamlandığında çalışır; altta **Generation Slider** (Gen 0 ──●── Gen N) ve **Oynat** butonu bulunur. Oynatınca 4 ekran senkronize akar:

1. **3D Jet Morfolojisi (üst sol):** Kanat açıklığının, kuyruk boyutunun, ok açısının ve gövde oranlarının nesiller boyu morphing geçişiyle evrimi (ghost overlay ile kıyaslama).
2. **Otopilot Mimari/Kod Evrimi (üst sağ):** PX4 kontrol yapısındaki eklenen dallar, değişen kazançlar, blok diyagram evrimi (Mermaid/Graphviz).
3. **Temsili Görev Karşılaştırması (alt sol):** Birebir aynı ekstrem senaryoda (ör. 35 kt yan rüzgâr + shear + MTOW+%20 + motor arızası) her neslin görev yörüngesi üst üste.
4. **Performans ve Risk Eğrisi (alt sağ):** Tam başarı yüzdesi tırmanışı ve max G düşüşü.
5. **W5 — 3B Morfoloji Stüdyosu (v0.11.0, tam genişlik):** AeroSandbox VLM (480 panel, trim ΔCp, akış çizgileri) + NeuralFoil turlarıyla 997 düğüm / 890 dörtgen sabit topolojili 3B uçak; Yüzey / Basınç ΔCp / Akış / Tel kafes modları, orbit/zoom/pan, önceki nesil hayaleti, düğüm-enterpolasyonlu morph oynatma; planform ve airfoil evrim panelleri, L/D ve J iyileşme eğrileri, nesil tablosu. Kurucu: `timelapse/showcase.py`, çıktı: `artifacts/preview_w5/index.html`; ayrıntı: `docs/w5_morphology_report.md`.

## 10. Kaynak Bütçesi, Riskler ve Süre

> Sayılar tahmindir; Faz 1'deki gerçek hız ölçümüyle kalibre edilecek.

| Kalem | Değer |
|---|---|
| Tier-1 eleme | ~1M JSBSim + PX4 ikizi koşusu |
| Tier-2 doğrulama | 30–50k gerçek PX4 SITL koşusu (2–3 eşzamanlı süreç, 16 GB RAM) |
| 1 nesil (toplam) | Hedef 8–14 saat (Tier-2 hacmine göre); kesintisiz gece koşusu |
| 1 hafta | ~5–7 nesil |

> **Ölçülen gerçek #2 (18 Aralık 2026 gece, A4 ölçekleme profili — `runner_jsbsim/profile.py`):**
> Gerçek uçuş maliyeti **8,96 sn/uçuş** (smoke'un 1,16 sn fizik-alt-sınır tahmininin ~7,8 katı: ikiz + otopilot + model yükleme + havuz verimi %78).
> Ölçülen throughput: 0,44 uçuş/sn (5 işçi, en iyi ölçüm) → **1M senaryo / 5 işçi ≈ 635 saat** — plan hedefinin çok üzerinde.
> Kritik bulgu: küçük havuzda `plan_batches` sabiti 5 dilim → 10 işçi devreye giremez; 1M'de kapak açılır (10 işçi doğrusal üst sınır ≈ 249 saat, ölçülmedi).
> **Revize karar (koordinatör, 18 Aralık gece):** Tier-1 etkin hedef **~15–30k koşu/nesil** (gece başına ~16k), kalan bütçe (a) seyir fazı sim-süre kısaltma (760→~300 sn), (b) 10+ işçi (büyük havuzda), (c) Tier-1 filtre oranına göre Tier-2 büyütme ile harcanır. "~1M/nesil" hedefi Faz 3 hız iyileştirmelerine (C-adım işleme, ikiz vektörizasyonu) bağlandı; README sayı tablosu güncellendi.
| Snapshot arşivi (20 nesil) | ~50–100 MB |
| İzleme yükü | Sıfır CPU; yalnız oynatma sırasında ~200 MB RAM |

**Bilinen riskler ve önlemler:**

1. **PX4 SITL Windows uyumu:** PX4 SITL Windows'ta doğrudan çalışmazsa WSL2 katmanı kullanılır; orkestratör Windows Python'da kalmaya devam eder, sadece Tier-2 süreçleri WSL2'de koşar. Faz 0'da erken doğrulanacak.
2. **30–50k Tier-2 hacmi:** 16 GB RAM'de nesil süresini uzatabilir. Faz 1'de PX4 koşum hızı ölçülür; gerekirse Tier-2 örnekleme stratejisi (sınırda senaryoların önceliklendirilmesi) ayarlanır.
3. **PX4 ikizi sadakati:** İkiz ile gerçek PX4 arasında davranış farkı kalabilir; ikizin parametreleri her nesilde gerçek PX4 sonuçlarıyla yeniden hizalanır (kalibrasyon adımı).
4. **Jet ölçeği:** F-16 gibi büyük modellerde uçuş süreleri uzundur; senaryo üreticisi görev fazı kısaltmaları (örn. seyir fazının hızlandırılması) destekleyecek şekilde yazılır.

## 11. Yol Haritası

> Her fazın paralel agent dalgalarıyla (Dalga 0–3) eşleşmesi **Bölüm 14**'tedir.

- **Faz 0 — İskelet:** Klasör yapısı + Python orkestratör iskeleti + JSBSim jet modeli aday taraması (F-16 / T-38 sınıfı / 737 sınıfı → seçim) + PX4 SITL ↔ JSBSim köprü doğrulaması (Windows/WSL2).
- **Faz 1 — Gen 0 taban çizgisi:** Tam görev profili test düzeneği; senaryo üretici (rüzgâr+gust+shear / kütle / CG / 4 arıza türü); metrik motoru; Tier-1 ve Tier-2 hız ölçümü + kalibrasyon.
- **Faz 2 — Analiz:** Kök neden ayrıştırıcı (fiziksel/kontrol) + snapshot yazıcı.
- **Faz 3 — Gövde evrim döngüsü:** AeroSandbox gradyan-tabanlı optimizasyon döngüye girer (sabit limit kutusu).
- **Faz 4 — Otopilot evrimi:** PX4 kazanç + yapı evrimi; PID/LQR/MPC(CasADi)/uyarlamalı yarışı.
- **Faz 5 — Prototip:** 3 nesillik (Gen 0 → Gen 2) uçtan uca akış + HTML timelapse oynatıcı.
- **Faz 6 — Ölçekleme:** Tam ölçek (~1M Tier-1 + 30–50k Tier-2), çok nesilli otomatik gece koşuları, plateau tespiti.

## 12. Şu Ana Alınmış Tasarım Kararlarının Gerekçeleri

- **Hazır jet modeli + evrim hedefi:** "Efsane bir jet" hayali için sıfırdan tasarım yerine, gerçek veriye sahip bir jetin evrimleştirilmesi daha güvenilir ve daha hızlı kanıt üretir; AeroSandbox geometriyi yine de cömertçe yeniden şekillendirir.
- **PX4 ikizi (Tier-1):** Kaba bir PID yerine şampiyon yasaların birebir ikizi kullanılarak eleme hem hızlı hem gerçekçi kalır; 1M koşu hızı korunur.
- **Go-around = yarı başarı:** Otopilotun güvenli kaçış kararı yok sayılmaz ama nihai hedef gerçek iniş olduğu için tam başarıda sayılmaz.
- **Sadece snapshot saklama:** Depolama ve I/O minimumda; timelapse arşivi yeterli kanıt sunar.
- **Tam otomatik koşu:** Gece boyu insan müdahalesi olmadan nesiller ilerler; sabah timelapse ile değerlendirme yapılır.

## 13. Kalan Küçük Kararlar (Faz 0'da Netleştirilecek)

1. ~~**Jet modeli seçimi:**~~ ✅ **F-16 seçildi** — tarama raporu: `docs/jet_model_scan.md` (2026-12-17).
2. ~~**PX4 sürümü:**~~ ✅ **v1.18.0** (2026-11 yayın; `px4io/px4-dev:v1.18.0` derleme konteyneriyle eşleşir — Docker B planı, karar 32). **JSBSim SITL v1.18'de yerleşik:** `sitl_targets_jsbsim.cmake` model listesinden `<sys>_jsbsim_<model>` hedefleri üretir (mevcut: rascal/malolo/quadrotor_x/hexarotor_x; jsbsim_bridge submodule). F-16U reçetesi: A2 `aircraft.xml`'i jsbsim uçak dizinine paketle + `1040_jsbsim_f16u` init gövde dosyası → `make px4_sitl jsbsim_f16u` (B2 köprü görevi).
3. ~~**Tier-2 kalibrasyonu:**~~ 🔄 **Altyapı TAM + İLK ÇİFT-SİM KOŞUMU** (2026-12-18): PX4 v1.18.0 konteynerde derlendi (1160/1160, `bin/px4` 50.6 MB); JSBSim C++ v1.3.3 kaynak kurulumu + `jsbsim_bridge` derlemesi (C++17 yamalı); **F-16U çift-sim boot smoke GERÇEKLEŞTİ: `Simulator connected on TCP port 4560`, SYS_AUTOSTART=22000 bizim gövde dosyasıyla, 100 sn yaşam kanıtı** (`artifacts/a6_bridge_smoke_keylines.txt` + tam log `a6_bridge_smoke_full.log`) — sıfır admin. Kalan: çift-sim senaryo koşumları (PX4 kararları → Tier-2 30–50k bütçesi) ve hız kalibrasyonu.
4. ~~**Tier-1 hız kalibrasyonu:**~~ ✅ **Ölçüldü** — 0,019–0,020 ms/adım; 1M/5 işçi ≈ 65 saat üst sınır; dengeleyici kollar §10'da (2026-12-18 gece).

---

5. **İkiz hız yasası kalıntısı (W3-C kanıtı):** flare penceresinde ikiz 204–216 kt ile gelen iki varyantı temassız bırakıyor (partial_success; failure/nz yok) — yaklaşma-fazı enerji/hız devrinin A5 sahasında kalıcı çözümü sonraki dalın hedefi.

## 13.5 W4 Dalı: 5-Ajanlı Uygulama Planı (Analiz Dalgası Çıktısı)

3 analiz ajanının kanıtlı bulgularına hizalı 5-paralel-teslim planı: **A4 dürüst-telemetri + A5 ikiz hız yasası + A7 RCA'yı-gördür + A2 RCA→gövde döngüsü + A6 Tier-2 gerçek koşum spike'ı + A10 şema v1.2.0/test/kanıt-tier**. Tam görev kartları, aşama diyagramı, bilinçli-kırılma listesi ve doğrulama matrisi: [`docs/w4_five_agent_plan.md`](docs/w4_five_agent_plan.md). Hedef: zincir 5'te tam başarı ≥%80, aksiyon hattı canlı, Tier-2'de ≥1 gerçek koşum.

## 14. 10-Agent Paralel Yürütme Mimarisi

Hız iki kaynaktan gelir: (1) bağımsız modüllerin paralel geliştirilmesi, (2) uzun hesap koşularının (JSBSim/PX4) geliştirme ajanlarından ayrı akması. Çakışmayı önleyen tek kural ailesi: **tek yazar + donmuş sözleşmeler + QA kapısı**.

### 14.1 Agent Kadrosu

| ID | Agent | Sorumluluk | Yazma Sahipliği | Ürettiği | Tüketdiği |
|----|-------|-----------|------------------|----------|-----------|
| A1 | **Orkestratör** | Nesil döngüsü durum makinesi, config, CLI, gen dizin yönetimi, agent dağıtımı | `orchestrator/` | `gen_state.json` | tüm sözleşmeler (oku) |
| A2 | **Gövde (AeroSandbox)** | Jet modelinin yeniden-parametreleştirilmesi, gradyan optimizasyonu, XML + mesh üretimi | `airframe/` | `aircraft_def.json`, `aircraft.xml`, `aircraft_mesh.json` | `metrics.json`, `rca_report.json` |
| A3 | **Senaryo Üretici** | Grid+MC havuzlar, rüzgâr+gust+shear modeli, 4 arıza türü, tohum/yinelenebilirlik | `scenarios/` | `scenario_pool.parquet`, `scenario.spec.json` | `config.json` |
| A4 | **JSBSim Koşumcu** | Tier-1 toplu koşum, tam görev düzeneği, multiprocessing (5 süreç), watchdog | `runner_jsbsim/` | `flight_result*.parquet`, `flight_summary.json` | `aircraft.xml`, `scenario_pool.parquet`, `autopilot_def.json` |
| A5 | **PX4 İkizi** | Şampiyon PX4 yasalarının yüksek sadakatli Python replikası; her nesilde gerçek PX4'e kalibrasyon | `px4_twin/` | `autopilot_def.json` (ikiz kazançları) | `metrics.json` (kalibrasyon) |
| A6 | **PX4 SITL Katmanı** | WSL2/Windows kurulumu, JSBSim köprüsü, 2–3 eşzamanlı süreç yöneticisi, Tier-2 koşumu | `px4_sitl/` | `flight_result*.parquet` (Tier-2), `flight_summary.json` | `aircraft.xml`, `scenario_pool.parquet`, aday `autopilot_def.json`'lar |
| A7 | **Metrik & Kök Neden** | Başarı tanımı motoru (kaza, G>3, pist çıkışı, hedef kaçırma, go-around yarı başarı), RCA sınıflandırıcı, plateau dedektörü | `metrics/` | `metrics.json`, `rca_report.json`, `plateau_flag.json` | `flight_result*.parquet`, `flight_summary.json` |
| A8 | **Snapshot & Veri** | 4 dosyalık paket şemaları, yazıcı, arşiv, `evolution_snapshots/` | `snapshots/` | `gen_NNN/` paketleri, `snapshot_manifest.json` | `metrics.json`, `rca_report.json`, `aircraft_mesh.json` |
| A9 | **Timelapse Oynatıcı** | Tek sayfalık HTML oynatıcı: 4 ekran, slider, morphing | `timelapse/` | `timelapse/index.html` | `snapshot_manifest.json` |
| A10 | **QA & Entegrasyon** | Sözleşme şemaları + sahiplik linti, determinizm/replay testleri, faz kapıları (gate), PR onayı | `contracts/`, `tests/` | `contracts/*.schema.json`, test raporları, gate sonuçları | tüm sözleşmeler |

### 14.2 Klasör Sahipliği Haritası

```
self_evolving_uav/
├── contracts/            ← A10 yazar (değişiklik yalnız sürüm artışıyla)
├── orchestrator/         ← A1
├── airframe/             ← A2
├── scenarios/            ← A3
├── runner_jsbsim/        ← A4
├── px4_twin/             ← A5
├── px4_sitl/             ← A6
├── metrics/              ← A7
├── snapshots/            ← A8 (yazıcı kodu)
├── timelapse/            ← A9
├── engine/               ← A1 (W6: tek kuyruk SQLite + motor işçisi)
├── admin/                ← A1 (W6: yönetim paneli — motor süreçlerinden ayrı)
├── tests/                ← A10
├── artifacts/            ← koşum çıktıları; yalnız üreten agent yazar, herkes okur
│   ├── gen_NNN/aircraft.xml, scenario_pool.parquet, flight_result*.parquet, ...
└── evolution_snapshots/  ← A8 çıktısı (A9 okur)
```

### 14.3 Donmuş Sözleşmeler (Contracts)

Faz 0'da A10 yazar, sürümü kilitlenir; değişiklik ancak sürüm artışı + A1 onayı ile:

1. `aircraft_def.schema.json` — parametrik gövde tanımı (A2 → A4, A6)
2. `scenario.schema.json` — senaryo kaydı: rüzgâr, kütle, CG, arıza, faz profili (A3 → A4, A6)
3. `autopilot_def.schema.json` — otopilot adayı: kazanç seti + yapı ağacı (A5 → A4, A6)
4. `flight_result.schema.json` — uçuş telemetri parquet şeması (A4/A6 → A7)
5. `flight_summary.schema.json` — görev sonucu: başarı etiketi, G, sink rate, tailstrike... (A4/A6 → A7)
6. `metrics.schema.json` — nesil metrikleri + RCA etiketleri + plateau durumu (A7 → A1, A2, A5, A8)
7. `snapshot_manifest.schema.json` — timelapse'in okuyacağı paket indeksi (A8 → A9)

### 14.4 Çakışma Önleme Kuralları

1. **Tek yazar:** Bir dosyaya yazma hakkı yalnızca sahibi agent'ta. Diğerleri yalnızca okur.
2. **Sözleşme değişikliği = sürüm artışı:** `contracts/` altında küçük bir değişiklik bile sürüm yükseltme + A1 onayı ister; tüketen agent'lar eski sürümü desteklemeyi bir sürüm boyunca sürdürür (back-compat penceresi).
3. **PR + QA kapısı:** Her agent kendi dalında (`agent/a1-orkestrator` ... `agent/a10-qa`) çalışır; main'e merge ancak A10'un gate testlerini geçen PR ile olur.
4. **Worktree izolasyonu:** Her agent kendi git worktree'sinde çalışır; aynı dosyada iki agent asla aynı anda bulunmaz.
5. **Hesap/geliştirme ayrımı:** Uzun koşumlar (JSBSim/PX4 batch, gece koşuları) arka plan işleridir; geliştirme ajanları koşum beklerken kendi modüllerinde ilerler. Koşum çıktıları yalnızca `artifacts/` üzerinden yayınlanır; kimse başka birinin iç durumuna dokunmaz.
6. **Yönlü bağımlılık:** Üretici → tüketici tek yönlüdür; döngüsel bağımlılık üretmek sözleşme ihlalidir (lint A10'da).

### 14.5 Paralel Dalgalar (DAG)

```
DALGA 0 (temel, paralel):   A1 iskelet+repo+worktree'ler ║ A10 sözleşmeler+test çerçevesi ║ A3 senaryo şeması v1
                              │
DALGA 1 (motorlar, paralel): A2 gövde ║ A4 koşumcu ║ A5 PX4 ikizi ║ A6 PX4 SITL katmanı
                              │
DALGA 2 (analiz+izleme):     A7 metrik+RCA ║ A8 snapshot ║ A9 timelapse
                              │
DALGA 3 (entegrasyon):       A10 kapısı → Gen 0 taban çizgisi → Tier hız kalibrasyonu
                              │
STEADY-STATE (her nesil):    A2 → A3 → (A4 ∥ A5 kalibrasyon) → A6 → A7 → A8 → [A9]
```

- Dalga 0–2 içindeki agent'lar birbirini beklemez; hepsi kendi sözleşmesine uygun kodu yazar, entegrasyon Dalga 3'te tek noktada yapılır.
- Steady-state'te sıralı adımlar tek yönlü bağımlılık zinciridir; paralelleştirilebilenler (A4 koşumu ile A5 kalibrasyonu, A9 güncellemesi) eşzamanlı koşar.

### 14.6 Faz ↔ Dalga Eşlemesi

| Faz | Dalgalar | Not |
|-----|----------|-----|
| Faz 0 | Dalga 0 + A2'nin jet modeli taraması | F-16 / T-38 sınıfı / 737 adayları A2 tarafından değerlendirilir |
| Faz 1 | Dalga 1 tamamlanır + Dalga 3 ilk kapı | Gen 0 taban çizgisi, hız kalibrasyonu |
| Faz 2 | Dalga 2 tamamlanır | RCA + snapshot üretimi canlı |
| Faz 3 | Steady-state başlar (A2 aktif evrimde) | Gövde evrim döngüsü |
| Faz 4 | Steady-state (A5/A6 aktif evrimde) | Otopilot yarışı |
| Faz 5 | A9 timelapse tam sürüm | 3 nesillik uçtan uca prototip |
| Faz 6 | Tam ölçek steady-state | 1M Tier-1 + 30–50k Tier-2, gece koşuları |

### 14.7 Depo ve GitHub Gereksinimleri

- `git init` + GitHub'da **private** repo (kök: `self_evolving_uav` üst klasörü).
- 10 branch: `agent/a1-orkestrator` ... `agent/a10-qa`; ana dal `main`.
- Her agent kendi worktree dizininde çalışır; merge'ler A10 QA kapısından geçer.
- **Ön koşul:** Depo sahibinin GitHub kullanıcı adı/onayı (push hakları için). *(Not: GitHub'da "Emin Ali Konukoğlu" adına doğrulanmış bir hesap bulunamadı; benzer soyadlı hesaplar farklı kişilere ait görünüyor — kullanıcı adı teyit edilecek.)*


## 15. W6 Dalı: Tek Kuyruk + Motor İşçisi + Yönetim Paneli (v0.12.0)

Hedef: sistemi birçok kez açıp **tek kuyruktan** test listesi (CSV) beslemek; motorun ayrı bir "engine" gibi çalışması; yönetim panelinin motorlardan ayrı süreçte değerlendirmeyi HTML'de göstermesi, dashboard ve senaryo listesi oluşturmayı üstlenmesi.

| Bileşen | Klasör (sahip) | Giriş noktası | Özet |
|---------|----------------|---------------|------|
| Senaryo partisi + CSV | `scenarios/` (A3; yeni modül `batch.py`) | `python -m scenarios.batch` | Eksenler: hız, yön, kütle kesri, CG, arıza türü, şiddet, başlangıç fazı. `factorial` (tam çarpım; varsayılan 1500 = mevcut grid) / `weighted` (ağırlıklı örneklem); `probability` kolonu; `CSV_COLUMNS` (18 kolon) dışa/içe aktarma; satır bazlı hata raporu; `jsonschema` doğrulaması; 200.000 satır güvenlik sınırı |
| Tek kuyruk | `engine/store.py` (A1) | `QueueStore(path)` | SQLite WAL, şema `w6_queue/1`: `meta`, `batches`, `jobs`, `workers`. Atomik `claim` (öncelik + id, `attempts+1`, lease token/süre), süresi dolan lease kurtarma, `complete`/`fail` (gecikmeli retry), `retry_job`/`retry_failed`, `cancel_job`/`cancel_batch`, `delete_batch` (running engeli), reuse (`scenario_hash + def_hash`), `stats`/`list_jobs`/`evaluation_inputs` |
| Motor işçisi | `engine/worker.py` (A1) | `python -m engine.worker` | Uzun ömürlü süreç: `claim` → partiye göre grupla → `Tier1Runner.run(scenarios, "", autopilot_def, telemetry_dir=…, use_twin_commands=…, cruise_speedup=…)` → `runs/<batch_id>/summaries/<scenario_id>.json` (+ `telemetry/`) → `complete`/`fail`; `--workers/--chunk/--poll/--lease/--retry-delay/--runs-dir/--telemetry/--once/--max-chunks/--idle-exit/--worker-id`; kalp atışı |
| Yönetim paneli | `admin/server.py`, `admin/assets.py` (A1) | `python -m admin.server` | `ThreadingHTTPServer` + tek sayfa HTML (harici bağımlılık yok): Panel (dashboard), Senaryo Listesi (oluşturucu + canlı tahmin + CSV indir/yükle), Değerlendirme (`metrics.evaluate(summaries, 0, scenarios=…)`, RCA, outcome, filtrelenebilir tablo, iş detayı + telemetri grafiği), Kuyruk (retry/iptal/detay). Varsayılan `127.0.0.1`; `--token`; 32 MB gövde sınırı; `#tab=eval&batch=…&job=…` bağlantıları |
| Testler | `tests/test_scenario_batch.py` (11), `test_queue_store.py` (11), `test_engine_worker.py` (10), `test_admin_server.py` (9) | `pytest -q` | Toplam 338 test yeşil; `ruff check .` temiz |

Akış (özet)::

    [Panel / CLI] --CSV üret|yükle--> [SQLite kuyruk] <--claim/complete-- [engine.worker #1..#N] --runs/--> [Panel değerlendirme]
                                          (artifacts/w6_queue/queue.sqlite3)                 (artifacts/w6_runs/)

Kanıt (gerçek JSBSim + PX4 ikizi, 2026-12-21): 6 üretilmiş + 4 CSV senaryosu; iki motor (`workers 2/chunk 3` ve `workers 1/chunk 2`, `--telemetry --idle-exit 6`) aynı kuyruktan → 10/10 tamam, 0 hata; A 6 iş / 2 parça (15,5 + 15,9 sn), B 4 iş / 2 parça (15,8 + 15,8 sn); tam başarı %100; max G p99 4.443 / 4.601; telemetri 76.001 satır → panelde 497 satır. Ayrıntı, CSV/kuyruk sözleşmeleri, API tablosu ve dürüst sınırlar: [`docs/w6_queue_admin_report.md`](docs/w6_queue_admin_report.md).

## 16. W6.1 Dalı: Sertleştirme (v0.12.0 → v0.13.0, 5 ajan / 2 dalga)

W6 kapanışında listelenen yüksek etkili eksikler kapatıldı (dalga 1: A1 engine, A3 panel UI, A4 `engine.tools`, A5 e2e + demo; dalga 2: A2 admin API + `admin/evaluation.py`):

| # | Eksik (W6) | W6.1 çözümü | Dosya(lar) | Test |
|---|-----------|-------------|------------|------|
| 1 | Uzun chunk'ta engine "ölü" görünüyordu | `run_worker(heartbeat_interval_s=10)` daemon thread'i; `touch_worker` yalnız kalp atışı/durum/güncel iş yazar | `engine/store.py`, `engine/worker.py` | `test_engine_worker.py` (+10) |
| 2 | Çalışan iş iptal edilemiyordu | `cancel_requested` kolonu; `request_cancel` (pending → `canceled`, running → `cancel_requested`), `cancel_running`, worker'da runner öncesi/sonrası kooperatif kontrol | `engine/store.py`, `engine/worker.py`, `admin/server.py` | `test_queue_store.py` (+7), `test_engine_worker.py`, `test_admin_server.py` |
| 3 | Telemetri disk politikası yoktu (7,3 MB/uçuş) | `--telemetry-mode all|failed|first|none`, `--telemetry-first N`, `--telemetry-gzip` (`.csv.gz`); panel `.csv` + `.csv.gz` okur | `engine/worker.py`, `admin/server.py` | `test_engine_worker.py`, `test_admin_server.py` |
| 4 | Watchdog düşmesi gerçek başarısızlıktan ayırt edilemiyordu | `infra_failure` bayrağı (outcome failure + failure_reasons boş + max_g 0) + `error` notu; panelde "altyapı?" rozeti + "Altyapı şüpheli" kartı + header pill | `engine/store.py`, `engine/worker.py`, `admin/server.py`, `admin/assets.py` | `test_queue_store.py`, `test_engine_worker.py`, `test_admin_server.py` |
| 5 | Panelden tanım paketi seçimi yoktu | `--defs-root` (varsayılan `artifacts`) altında `*_run/autopilot_def.json` (+ `aircraft_def.json`) keşfi → `/api/defaults.def_presets`; `generate`/`import` gövdesinde `def_key` + `options_override` (`use_twin_commands`, `cruise_speedup`); UI'da seçici + bilgi satırı | `admin/server.py`, `admin/assets.py` | `test_admin_server.py` |
| + | Değerlendirme derinliği (ağırlıklı metrik, kırılım, karşılaştırma) | `admin/evaluation.py` (`weighted_metrics`, `breakdown`, `compare_evaluations`); `/evaluation.weighted`, `/api/batches/<id>/breakdown`, `/api/compare?a=&b=`; UI kartları/tabloları | `admin/evaluation.py`, `admin/server.py`, `admin/assets.py` | `test_admin_evaluation.py` (15), `test_admin_server.py` |
| + | Panelsiz kuyruk yönetimi + bakım | `engine/tools.py`: `stats`, `enqueue-csv`, `enqueue-generate`, `purge` (`--dry-run`/`--yes`, `runs_root` güvenliği) | `engine/tools.py` | `test_engine_tools.py` (10) |
| + | Uçtan uca otomatik test + gerçek demos | `tests/test_w6_e2e.py` (iki worker + HTTP, CSV reuse 9/9), `scripts/w6_demo.py` (panel thread + paralel gerçek motor süreçleri) | `tests/test_w6_e2e.py`, `scripts/w6_demo.py` | 3 test + gerçek demo |

Kanıt: test **393** (338 + 55); `ruff check .` temiz. Gerçek uçuşlu demo (`scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all`): 2 motor süreci, 4/4 done, 0 hata, tam başarı %100, max G p99 4.443 (ort. 4.236), telemetri 76.001 satır → 497 satır (stride 153). Gerçek v1 kuyruk dosyası (`artifacts/w6_queue`) açılışta `w6_queue/2`ye migrate edildi (10 done korunur). Ek entegrasyon kontrolü: `failed` modu yalnız başarısız işlerin dosyasını tutar (`g4-000001.csv`, `g4-000003.csv`), `first` modu ilk N, `--telemetry-gzip` → `.csv.gz` ve panel ucu 200 `compressed: true`. Panel ekran görüntüleri (headless Edge): tanım seçici (gen0–gen4 paketleri), ağırlıklı metrik + kırılım, karşılaştırma tablosu, iş detayı + telemetri grafiği. Ayrıntı: `docs/w6_queue_admin_report.md` §11.

## 17. W6.2 Dalı: Ölçek, Adalet ve Dayanıklılık (v0.14.0)

W6.1 sonrası kalan açıkların yazılım tarafı kapatıldı (dalga 1: A1' engine, A3' panel UI, A4' batch/tools; dalga 2: A2' admin API; koordinatör: `scripts/w6_demo.py --pool-mode`, e2e genişletme, entegrasyon, doküman).

| # | Açık (W6.1) | W6.2 çözümü | Dosya(lar) | Test |
|---|-------------|-------------|------------|------|
| 1 | Parça başına yeni `multiprocessing.Pool` | `_PersistentPoolRunner` (tek `spawn` Pool parçalar arası yeniden kullanılır; `--pool-mode auto|per_chunk|persistent`) | `engine/worker.py` | +16 worker testi |
| 2 | Adalet / backoff / zehir senaryo | `claim(aging_s=3600)` yaşlanan öncelik; üstel backoff (`--retry-max-delay`); chunk-içi bisect retry (`--no-isolate`); iptal edilen işin telemetrisi silinir | `engine/store.py`, `engine/worker.py` | +5 store, worker testleri |
| 3 | Büyük partide panel (tüm satırlar tek yanıtta) | `/api/batches/<id>/evaluation?rows_limit&rows_offset` (`rows_total/rows_truncated`); `/api/batches/<id>/jobs` (sunucu taraflı filtre/sayfa/sıra); `/api/jobs.total`; UI ◀ ▶ sayfalama + 250 ms aramalı debounce | `admin/server.py`, `admin/assets.py` | +10 admin testi, +1 e2e |
| 4 | Denetim kaydı yok | `audit` tablosu (`w6_queue/3`), `add_audit`/`list_audit`, tüm mutasyon uçlarında kayıt (`X-Admin-Actor`), `/api/audit`, `state.audit`, Panel "Son işlemler" kartı | `engine/store.py`, `admin/server.py`, `admin/assets.py` | store + admin testleri |
| 5 | Telemetri temizliği elle (parti bazlı purge) | `engine.tools prune-telemetry --runs-root DIR [--older-than-days 7] (--dry-run|--yes)` (yaş bazlı `.csv`/`.csv.gz` silme, kök altı güvenlik) | `engine/tools.py` | +2 tools testi |
| 6 | `probability` faz dağılımını içermiyordu | Otomatik çizilen faz için `P(faz|tür)` çarpıma eklenir (açık faz listesinde toplam 1; otomatik çizimde ≈0,413 — beklenen Σ P²); formül dokümante | `scenarios/batch.py` | +2 batch testi |
| 7 | CSV formül enjeksiyonu | `label`/`notes` `= + - @ \t \r` → başa `'`; içe aktarımda simetrik çözüm | `scenarios/batch.py` | batch testi |

Kanıt: test **429** (393 + 36); `ruff check .` temiz. Gerçek uçuşlu demo (kalıcı havuz): 1 motor · workers=2 · chunk=2 → 4/4 done, 0 hata, parça #1 13,1 sn (havuz + JSBSim ısınma), parça #2 8,3 sn (havuz yeniden kullanımı); `--pool-mode per_chunk` karşılaştırması parça #2 **11,8 sn** (tek örneklem). Gerçek `artifacts/w6_queue` kuyruğu v2→v3 migrate edildi (10 done korunur). Panelde 120 işlik "Pager demosu" (enqueue=false → 120 canceled → retry-failed → cancel; audit: batch.generate/retry-failed/cancel) ile sayfalama (1–100 / 120 → 101–120 / 120) ve "Son işlemler" kartı headless Edge ile doğrulandı. Ayrıntı: `docs/w6_queue_admin_report.md` §12.

## 18. W6.3 Dalı: Güvenlik, Parça-İçi İptal, SQL Agregasyonu ve Sözleşme Terfii (v0.15.0)

W6.2 sonrası kalan açıkların (rapor §12.7) yazılım tarafı kapatıldı. Dalga 1: **B1** (engine+runner), **B2** (admin auth+TLS+UI), **B4** (contracts); dalga 2: **B3** (admin/server SQL entegrasyonu); koordinatör: `scripts/w63_demo.py`, `tests/test_w6_e2e.py` W6.3 testi, `scenarios = scenario_map(...) if summaries else {}` optimizasyonu, entegrasyon, doküman/sürüm/push.

| # | Açık (W6.2 §12.7) | W6.3 çözümü | Dosya(lar) | Test |
|---|-------------------|-------------|------------|------|
| 1 | Kooperatif iptal parça sınırında | `worker_entry`/`Tier1Runner` `cancel_dir` marker'ı (her senaryodan önce); işçide iptal gözcüsü thread'i (`_worker_cancel_watch`, `--cancel-poll`, varsayılan 1 sn), `runs/<batch>/cancel` oluşturma + parça sonunda temizlik; atlanan senaryo `canceled` + telemetri silinir | `runner_jsbsim/runner.py`, `engine/worker.py` | +5 `test_runner_cancel`, +9 worker, demo |
| 2 | Telemetri yaş temizliği elle | `--telemetry-retention-days` / `--telemetry-retention-interval`; başlangıç + boş döngüde `engine.tools.prune_telemetry(..., dry_run=False)`; silinen dosya logu; hata yutulur | `engine/worker.py` | worker testleri, demo (eski dosya silindi) |
| 3 | Panel güvenliği: token, kullanıcı/rol yok, TLS yok | `admin/auth.py` (PBKDF2-HMAC-SHA256, HMAC imzalı stateless çerez, `admin/operator/viewer`, CLI); `/api/login`–`/api/logout`, `/api/me`; `_ROLE_POLICY` (operator parti silemez, viewer salt-okunur); users modunda `X-Admin-Actor` yok sayılır; `--ssl-cert/--ssl-key` TLS 1.2+ (`Secure`); UI giriş katmanı + rol duyarlı kontroller | `admin/auth.py` (yeni), `admin/server.py`, `admin/assets.py` | +20 `test_admin_auth`, +1 e2e |
| 4 | Değerlendirme 250k satır sınırı | `evaluation_aggregates`, `breakdown_aggregates`, `done_summaries`, `scenario_map`, `failure_reason_counts` (JSON1); `_compute_evaluation` SQL'dan + `rows` `LIMIT/OFFSET` (offset sınırsız); `_api_breakdown` SQL kovaları; `_api_compare` `rows_limit=1`; `EVALUATION_MAX_ROWS` kaldırıldı | `engine/store.py`, `admin/server.py` | +11 `test_admin_sql_eval`, +8 `test_queue_store`, 3000 işlik parti testi, 30k demo |
| 5 | CSV/kuyruk biçimleri donmuş şema değil | `batch_row` 1.0.0 (18 metin kolon, `additionalProperties: false`) + örnek; `queue_job` 1.0.0 (24 çekirdek + 5 opsiyonel) + örnek; `EXPECTED_STEMS` 7 → 9; çekirdek 7 şema değişmedi | `contracts/`, `tests/test_contracts.py`, `tests/test_w63_contracts.py` | +4 contracts, +13 w63_contracts |

Kanıt: test **500** (429 + 71); `ruff check .` temiz; kuyruk şeması `w6_queue/3`. Gerçek uçuşlu demo (`scripts/w63_demo.py --flights 4 --big-batch 30000`, `artifacts/w63_demo_run2`): users modu 401/403/200 + sahte `X-Admin-Actor` yok sayıldı; tek motor `--workers 1 --chunk 4 --cancel-poll 0.5 --telemetry-mode all` → iş #4 `running` iken iptal → `canceled` (3 done full_success + 1 canceled, 0 failed, parça 23,3 sn); iptal edilen işin telemetrisi 404, done iş 76 001 satır (dönen 497); `cancel` dizini temiz; 3 gün eski sahte telemetri worker başlangıcında silindi (`1 dosya silindi · 0.002 MB`); 30 000 iş 4,30 sn'de üretildi, `/evaluation?rows_limit=5` 333,8 ms (5/30000, truncated; `rows_offset=29995` son sayfa 5 satır, truncated=false), `/breakdown` 1 358,2 ms; audit 4 kayıt (auth.login ×2, batch.generate, job.cancel; aktör `admin-user`/`viewer-user`). Headless Edge: giriş katmanı, admin dashboard (audit kartı) ve değerlendirme sekmesi görüntülendi. Ayrıntı: `docs/w6_queue_admin_report.md` §13.

## 19. W7 Dalı: Uçuş Kalitesi, UX/Güvenlik Düzeltmeleri ve Zincir 7 Tabanı (v0.16.0)

W7'nin amacı: uçuş kalitesini iyileştirmek (kalkış geçişi + max G, `profile.approach_speed`), zincir 7'nin evrim iddiasını aynı-tohum tabanla sınamak ve kullanıcı deneyimi denetimiyle bulunan hataları/eksikleri kapatmaktı. 5 denetim ajanı (D1–D3 hata, F1–F2 eksik özellik) → 54 hata + 36 eksik özellik raporladı (`docs/ux_audit_report.md`); 5 düzeltme ajanı (A1–A5) bunları uyguladı; C1 kontrol, C3 profil, koordinatör taban koşusu + A/B + doküman/kapanış.

| İş | Ajan(lar) | Sonuç | Kanıt |
|----|-----------|-------|-------|
| Kalkış geçişi + G sıçramaları (max G) | C1 | Faz 0 hız PI'ı kapalı (askeri güç rampası, ~22–26 s kalkış), faz 1 bumpless devir (yerde rotasyon yasası, <200 ft tırmanış, 200–600 ft harman), AGL<30 ft aileron tavanı 0.10, takım WOW/AGL koruması (faz<5: agl>150 → gear 0), opsiyonel `gear_up` ikiz anahtarı + faz 5 göbek inişi yasası (batış ön-yükü +24 fps, dalış tabanı −0.24 rad), gear-up flare servosu atlama, elevator LPF τ=0.08 s | `tests/test_flight_quality.py` (10), `test_flight_wiring.py` güncel, `px4_twin.verification` 29/29 |
| `profile.approach_speed` eşlemesi | C3 | `PROFILE_APPROACH_SPEED_TARGET` + `APPROACH_SPEED_TARGETS`; iki hedef de YAKLAŞMA fazı hızına aynı kuralla (5 kt × ağırlık, [40, 200] kt, kırpım/`bound`, sıfır harekette skipped, istifleme) | `test_mission` 22 → 36 |
| Zincir 7 aynı-tohum aksiyonsuz taban | koordinatör (v0.15.0 worktree) | gen_000 tanımları, seed 44–47, `use_twin_commands=True`, 20 senaryo: evrilmiş nesillerle **20/20 aynı outcome**, aynı bileşik skor; yalnız max G p99 küçük farklar | `artifacts/w7_baseline/baseline_summary.json` |
| UX denetimi | D1, D2, D3, F1, F2 | 54 hata (2 Kritik, 10 Yüksek, 28 Orta, 14 Düşük) + 36 eksik özellik (11 P1, 19 P2, 6 P3) | `docs/ux_audit_report.md` |
| Panel UI düzeltmeleri + F01–F18 | A1 | `admin/assets.py` yenilendi (~5296 satır): Kuyruk sayfalama + outcome/parti/altyapı/reuse filtreleri (F01), ilerleme %/ETA + görünür hata dilimi + doğru durum (F02), dışa aktarma paketi (JSON/Kırılım/İşler/Karşılaştırma/Telemetri CSV; F03), iş detayı çekmecesi + zaman çizelgesi + aksiyonlar + `&job=` (F04), "Kullanıcılar" sekmesi (F05), denetim çekmecesi + filtre (F06), giriş/oturum UX + kalan süre + token formu + builder koruması (F07), not/klonla (F08), toplu seçim + `retry-failed status` + onay modalı (F09), Senaryo Listesi doğrulama/yardım/canlı tahmin/ağırlık (F10), CSV şablon/önizleme/hata raporu (F11), eval sayfa boyutu/sıralama (F12), kırılım/RCA tıklama + terim sözlüğü (F13), etkileşimli telemetri (F14), sistem kartı + işçi config + kopyalanabilir komut (F15), erişilebilirlik (F16), `tr-TR` biçim (F17), parti/iş silme + çoklu silme + telemetri budama (F18); H10 çift tıklama kilidi, H11 `selectJob` yarışı, H27–H36, H43–H49 | `tests/test_admin_ui_assets.py` (9), `node --check`, sahte-DOM 8 senaryo + gerçek sunucu dumanı, headless Edge ekran görüntüleri |
| Admin API/auth güvenlik | A2 | H01 oturum-kullanıcı/rol tazeleme; H07 katı tamsayı + 500 JSON; H08 `Content-Length`/TE + tembel gövde + 4/32 MB sınırları; H09 login hız sınırı (kullanıcı 5/IP 20 / 300 sn, 429 + `Retry-After`) + `auth.login_failed` audit + parola ≥8; H11 katı bool/seed/max_attempts/priority/def_key çakışması; H13 `create_batch(enqueue=)`; H22 RecursionError + NaN/Infinity reddi; H23 telemetri 422/413 + tek geçiş; H24 TLS handshake worker thread'de (10 sn); H25 `Content-Type`/`Origin` + boş gövde reddi; H26 import 20 000 satır + keşif TTL önbelleği; H37 audit action/actor; H38 `compare_digest` + token log maskeleme + güvenli HTML kaçışı; H39 yol ifşası kısıtı + `run_dir` doğrulaması; H41 HEAD/OPTIONS JSON + 405/500 JSON; H42 CLI `sqlite3.Error` + sınırlar; yeni uçlar `/api/users` CRUD (audit `user.*`), telemetri CSV (`?format=csv`), `POST /api/batches/<id>/notes`, `retry-failed status`, `DELETE /api/jobs/<id>`, `/api/storage`, `/api/telemetry/prune`, `/api/me.expires_at`; `admin.auth set-password/rotate-secret/--password-stdin/--with-last-login`; `admin/tls.py gen/check`; `--version`; dostu port hatası; `EVO_*` varsayılanları | auth 20→25, server 29→40, yeni `test_admin_users_api` 9, `test_admin_security` 21, `test_admin_tls` 10 (toplam 131 admin testi) |
| Store + tools | A3 | Store sözleşmesi: `create_batch(enqueue=)` atomik canceled (H13), `retry_failed(status=)`, `list_jobs/count_jobs(infra_failure, reused)` + LIKE kaçışı + limit/offset/outcome/order doğrulaması (H18), `list_audit(actor=)`, `set_batch_notes`, `delete_job`, `prune_audit`; H02 reuse `infra_failure`/`error` dışlama, H04 `fail(retry)` `cancel_requested=0`, H14 reuse `summary.scenario_id`, H17 sonlu `probability`/`cruise_speedup`, H52 sürüm kontrolü DDL'den önce + `.bak-*` yedeği + `migration_note`, cancel'da `worker_id=NULL`, bozuk JSON dayanıklılığı. Tools: `doctor` (G01), `workers|jobs|job|batch|audit|backup|vacuum|set-default-def` (G02/G06), `--json` (G08), `stats` ek alanlar + migration satırı (G11), `--version`, `EVO_QUEUE`/`EVO_RUNS_DIR` (G12), `older_than_days` sonluluk (H16), `purge` `dir_errors` (H20), `prune-telemetry` `.flight_result.json` (H06), enqueue `enqueue=False` | `test_store_w7` 17, `test_tools_cli` 17 (store+tools 77 test) |
| Worker + runner + scenarios | A4 | H05 lease yenileme thread'i (`lease_s/3`), H06 `safe_name` telemetri/flight_result + `.flight_result.json` temizliği + `first` kotası senaryo başına, H12 `Hata:`/rc 2 + `complete/fail` için kısa backoff'lu yeniden deneme, H15 havuz timeout'ta terminate + taze havuz, H19 işçi/parça başına `cancel/<worker>-<chunk_seq>-cancel/`, H03 boş zorunlu CSV hücresi satır hatası, H50 kaçış simetrisi + `.strip()` kaldırma (+ H40 `scenario_id` kaçışı), H51/G09 batch CLI hata kodları + `--weighted` takma adı, H53 model doğrulamaları, H54 argüman doğrulamaları + Ctrl+C 130, G03 `--progress-interval/--log-file/--stop-file`, G17 `--smoke-gen`, `--version`, `EVO_*`; runner ImportError → `Hata:`/rc 2 | `test_worker_robustness` 22, `test_scenarios_validation` 35, `test_runner_cli` 5 (+ `test_runner_cancel` +1) |
| Docs + scripts + orchestrator | A5 | `scripts/_demo_common.py` + `scripts/README.md`; `w63_demo` retention yaşı `max(3.0, gün+1)` (H54), `w6_demo` ok koşulu, `w7_batch` çakışmasız özet + `AdminApp` hata yakalama + sıkı ok; `orchestrator.__version__`/`--version`, `run` → `run-gens` yönlendirmesi (rc 2) + önceki koşum uyarısı (`--resume` ertelendi); README v0.16.0 + Hızlı Başlangıç + varsayılan yollar tablosu + Sorun Giderme; `docs/operator_guide.md` | `test_scripts_common` 22, `test_cli` 12, `test_multigen` 10 (44 test) |

**W7 resmi A/B koşusu** (`python scripts/w7_batch.py --queue artifacts/w7_quality/queue.sqlite3 --runs-dir artifacts/w7_quality/runs --label "W7 sonrasi" --workers 5 --chunk 10 --pool-mode persistent --telemetry-mode failed --compare-with-batch b20261222-070237-49c3`; 90 gerçek uçuş, 5 işçi, `use_twin_commands=True`, 178,9 sn):

| Ölçüt | W7 öncesi (`b20261222-070237-49c3`) | W7 sonrası (`b20261222-090127-1afb`) | Fark (`/api/compare`) |
|-------|-------------------------------------|---------------------------------------|------------------------|
| Tam başarı | 74/90 (%82,2) | **80/90 (%88,9)** | **+6,67 pp** |
| Yarı başarı | 12/90 (%13,3) | 6/90 (%6,7) | −6,67 pp |
| Başarısız | 4/90 (kaza 2, sert iniş 2) | 4/90 (kaza 2, sert iniş 2) | 0 |
| max G p99 | 5,278 | **4,051** | −1,227 |
| Ortalama max G | 3,421 | **2,294** | −1,126 |
| >3 g iş | 54/90 | **14/90** | −40 |
| tailstrike | 0 | 0 | 0 |

- Kalan >3 g: 13/14 `sensor_noise` (gürültünün sonlu-fark rate tahminine → elevator/pitch döngüsüne taşması; max 3,06–4,05 g; 11 full, 1 partial, 1 hard_landing) + 1 `cg_shift` hard_landing (064; tabanla aynı 2 hard_landing). Alternatif süzgeçler (kayan pencere regresyonu, ek LPF'ler) temiz uçuşta 3,7–4,6 g limit-cycle ürettiği için reddedildi; köklü çözüm gerçek p/q/r'nin durum sözleşmesine eklenmesi ya da gürültü-farkındalıklı süzgeç.
- C1 iç doğrulaması: temiz demo 4'lüsü max G 4,443/4,028 → **1,748/1,926** (4/4 full); 18'lik sonda 18/18 >3 g → **0/18** (max 5,278 → 2,412; 16/18 full aynı); `px4_twin.verification` 29/29.
- Panel dumanı (headless Edge, gerçek sunucu + `artifacts/w7_quality`): Dashboard (Kullanıcılar sekmesi, Sistem ve depolama kartı: 106 dosya · 120,0 MB + budama, kopyalanabilir `--queue` yollu komut, Satır: Değerlendir/CSV/dene/sil, "Tümünü gör") ve Değerlendirme ("Değerlendirmeyi indir ▾", "? Terimler", "Yeniden dene (hepsi 0 + iptal 0)", "Seçilenleri yeniden dene", "Notu düzenle", "Bu ayarları yükle", `tr-TR` sayı biçimi, tıklanabilir RCA/outcome/kırılım çipleri, kova içi sayaçlar) sorunsuz render edildi.
- Test: **711 test** (+211; W6.3'te 500) — admin 131, A1 statik 9, A3 yeni 34, A4 yeni 63 (22+35+5+1), A5 yeni/ek 34 (22+12), C1 10 + C3 14, kalan mevcut testler; `ruff check .` temiz; editable metadata `pip install -e . --no-deps` ile 0.16.0.

### 19.1 W7 sonrası kalan açıklar (dürüst)

1. **A5 hız yasası (VC law)** hâlâ kapalı (`_VC_LAW_ENABLED=False`): W7'de ele alınmadı; gaz hedefi uyumu + kapı-altı pitch-down düzeltmesiyle yeniden açılması gerekiyor.
2. **max G > 3 g:** temiz demoda ve 18'lik sondada büyük ölçüde çözüldü (1,75–2,41 g); W7 90'da 14/90 iş >3 g (13 `sensor_noise`, 1 `cg_shift` hard_landing). Gürültü-farkındalıklı süzgeç / p,q,r durum sözleşmesi sonraki dalga.
3. **Kooperatif iptal tek uçuşun ortasında kesmez** (C4 yapılmadı; parça-içi iptal uçuşlar arasında etkili).
4. **Zincir 7 dersi:** aynı-tohum aksiyonsuz taban evrilmiş nesillerle birebir aynı outcome'ları verdi (fallback→twin-real + seed farkı); `run_generations` tabanı twin-real yapmalı ve aksiyonsuz A/B otomatikleşmeli. Zincir 7'nin "evrim kazancı" iddiası bu nedenle geçersiz kılındı (README düzeltildi).
5. **Denetim kalanları:** G13 `run-gens --resume` ertelendi (multigen state yok; uyarı + ayrı `--root`); H24/G16 TLS canlı el sıkışması `openssl` olmayan ortamda yalnız sahte bağlamla test edildi; H21 yalnız 30 sn soket zaman aşımı (eşzamanlı bağlantı semaforu yok); G15 yaygın-parola kara listesi yok (≥8); F13 hızlı süzgeç 20 000 işe kadar tarar; F05 "son admin" koruması sunucu hatasıyla bildirilir; 2FA/oturum iptal listesi yok.
6. **Önceki KALAN'lardan açık kalanlar:** morfoloji geri beslemesi (Tier-1 hâlâ paket-içi f16; `aircraft_def` uçuş fiziğini değiştirmiyor), span cezası, Tier-2 toplu doğrulama, telemetri arşivleme/zamanlanmış saklama, çok büyük partide `done_summaries`/`scenario_map` akışlı çözüm + breakdown önbelleği, kullanıcı dosyası yazma kilidi + çok makine dağıtımı, ileri şema migration aracı, LQR/MPC.

## 20. W9 Dalı: 5 Ajanlı Düzeltme Dalgası, W9b 30 Epokluk Koşu ve 3B Uçak Görünümü (v0.17.0)

W9'un amacı: W8 analizinin (`docs/w8_evolution_analysis.md`) 10 mantık hatasını 5 ajanla (B1–B5) düzeltmek, düzeltilmiş sürücüyle 30 epokluk adil bir koşu yapmak ve evrim kazançlarını kanıtlamaktı. Araştırma/kapanış raporu: **`docs/w9_evolution_report.md`**.

| İş | Ajan(lar) | Sonuç | Kanıt |
|----|-----------|-------|-------|
| B1 — tanım-bazlı Tier-1 JSBSim varyantı | B1 | `aircraft_def` → `export_f16_variant` (aero scaling + motor yaması + kütle/CG + gear height); def-hash + `xml_export.py` imzalı atomik önbellek (`artifacts/w6_variants`, `EVO_VARIANT_CACHE`); `aircraft_def=None` → stok f16 + reset00 bayt-bayt; varyantta boş ağırlık JSBSim `inertia/weight-lbs` (tanımla çapraz kontrol) + yakıt senaryo `mass_kg`'a; export hatası açık hata (fallback yok); `Tier1Runner.run`/`run_flight`/`worker_entry` (8. argüman)/`_PersistentPoolRunner`/`_process_group` | `test_flight_variant` 21; geometri duyarlılığı: alan +%15/açıklık +%10 → crash→partial, hard_landing→full; önbellek 0,0007–0,0009 sn |
| B2 — boost + çeşitlilik + canlı aksiyonlar + gradyan + morf | B2 | `step_scale = boost` (×1..×4 farklı adım; bant [0,25–4], tavan ±%40); durgunlukta deterministik yön-çevirme; 6 canlı kazanç (`_gain` doğrulamalı); `wing.area` + `wing.structural_margin` → `optimize_wing` gradyan bacağı (`fate=applied_gradient`, `actions_gradient`, `airframe_changed_fields`); `morph_step` çağrısı; `aircraft_def` uçuşa geçer | `test_boost_steps` 27, `test_live_actions` 8, `test_evolve_generation` +3 |
| B3 — eşleştirilmiş seçim + sağlam G + skor dengesi + dedup | B3 | `paired=True` (şampiyon aynı seed havuzunda, `incumbent_eval/`, `--no-paired`); `robust_max_g` = üst-2 ort. (`max_g_robust`); G ağırlığı 0,3→0,2; tailstrike yalnız `rate>0`; tanım parmak izi tekrarında uçuşsuz `held` + `duplicate_of` | `test_selection_w9` 10, `test_multigen` 21, `test_cli` 13 |
| B4 — A5 hız yasası + `sensor_noise` süzgeci | B4 | `_VC_LAW_ENABLED=True` (pitch = glide yolu; gaz PI rampalı `fw_approach_speed_kt`, 140 kt taban; speedbrake durağan hedef +15 kt; kapı-altı pitch-down/bleed kalktı); gürültü-farkındalıklı rate ön-süzgeci (temiz uçuşta kapalı, τ 0,35 s) | W7-90: 82 full / 5 partial / 3 fail, >3 g 14→1; `sensor_noise` 18: 13→0 (>3 g), 16 full; temiz 72/72 bit-eşit; `test_control_w9` 16; `px4_twin.verification` 29/29 |
| B5 — morfoloji geri beslemesi | B5 | `morph_genes` (opsiyonel; şema dosyaları değişmedi); `morph_step` deterministik (NeuralFoil + VLM); `_patch_aero_scaling` morph deltaları (ΔCD0/ΔCL0/ΔCLmax + CLα/Δα0/Δk, α ekseni kayması); mesh'te taper/burulma (`None` iken eski sha256) | `test_morph_feedback` 28; örnek CLα oranı 1,0468, Δα0 −3,24° |
| İlk W9 koşusu (`w9_chain`) | koordinatör | 17/30'da durduruldu: gen0 %30 full (14/20 `no_touchdown_float`), adaylar %0, gen_008–016 periyot-4 kopya. Kök neden: 760 sn sabit görev sonu (stok f16 758,92 sn'de temas; varyant 94 ft AGL, −12 ft/s → ~8 sn geç) + camber 0,01 morf adımı (8 senaryo: 6 partial + 2 failure, temas yok; yalnız planform 7/8 full) | ayrıştırma probları (3 senaryo × varyant/stok × VC açık/kapalı) |
| W9 düzeltmeleri (`c6c88f5`) | koordinatör | `LANDING_GRACE_S=30 sn`, `LANDING_GRACE_MAX_AGL_FT=500 ft`, `_landing_grace_active` (faz 5, GA/temas/kaza yok, AGL ≤ 500, hdot < 0; `t<760` bayt-bayt); `exploration_actions(slot)` (6 canlı hedef: yaw/roll/heading/flare kp, `wing.area`, `landing_gear.height`; yön+3 ağırlık; 36 slot; `multigen` `exploration_round = nesil − 2`); `morph_step(proposal=auto|planform|airfoil)` + `MORPH_PROPOSAL_CYCLE=("planform","planform","auto")` (morf turu = `nesil − 1`) | gen0 varyantı 6/20→15/20 full, stok 19/20 değişmedi; `test_w9_fixes` 12; toplam 857 |
| W9b — 30 epokluk koşu (`artifacts/w9b_chain`) | koordinatör | `run-gens --n 30 --count 20 --seed 43 --root artifacts/w9b_chain --max-minutes 180 --no-early-stop`: 30/30 tamam, 0 hata, **52,0 dk** (ort 104,0 sn/epok); **30/30 benzersiz tanım, 0 tekrar**; **gen_002 promoted** (%90 full, eşl. 0,5063→0,5617; kendi havuzunda 18/20, 0 kaza, max G p99 2,999); şampiyon: `morph_genes` taper 0,9/twist −1,2° + gradyan kanat (14,0 m / 29,65 m²) + `fw_throttle_kp` 0,48, `fw_approach_speed_kt` 123, `fw_yaw_rate_kp` 0,535; gradyan 6 nesilde canlı; 28 aday geçemedi (plateau); 20/27 aday G p99 > 3,0 | aynı-havuz: seed-45 taban 13/20 → şampiyon 18/20; seed-43 15/20 → 16/20 (2 hard_landing, skor ≈ eşit); `artifacts/preview_w9b/index.html`; `docs/w9_evolution_report.md` |
| 3B uçak görünümü (`2fde706`) | ajan | timelapse mesh paneli: `derive_surface(mesh)` (gövde/kanat/stabilize/kanopi/nozzle; `wing.stations` + `morph_genes`; mesh JSON değişmez) + canvas 2D perspektif renderer (ressam sıralaması, arka yüz eleme, Lambert/speküler, zemin ızgarası/gölge, eksen), sürükle-döndür + zoom + otomatik turntable, önceki nesil hayaleti, SVG yedeği | `test_timelapse_mesh3d` 8; `preview_w8` + `preview_w9b` yeniden üretildi; headless Edge ekran görüntüleri (`%TEMP%\ivmex\w9b_ui\mesh3d_before.png` / `mesh3d_after.png`, `w9b_timelapse.png`) |

**W9 sonrası kalan açıklar (dürüst):** (1) max G ≤ 3,0 zincir genelinde sağlanmadı — şampiyon 2,999 sınırda, 20/27 aday 6,4–6,7'ye sıçradı (taper 0,8 / camber varyantları); (2) `morph_step` planformu tek yönlü azaltıyor (şampiyon taper 0,9 sonrası 0,8 hep kötü) — ters yön/adım çeşitliliği yok; (3) keşif hedef havuzu 36 slotta periyodik, genişletilmeli; (4) şampiyonun üstünlüğü havuz başına değişiyor (seed-43'te 2 hard_landing, skor ≈ taban); (5) havuz 20, turlar arası CRN yok; (6) `AircraftDefinition.example()` ↔ JSBSim kalibrasyonu (motor yaması bant dışı 0,589 → atlanıyor; `mass_kg=6400` senaryolarında yakıt alt sınırı kırpımı 7761 kg); (7) Tier-2 yok; (8) devreden KALAN'lar: C4 uçuş içi iptal, `run-gens --resume`, TLS canlı test, 2FA, telemetri arşivleme, akışlı `done_summaries`/breakdown önbelleği, kullanıcı dosyası kilidi + çok makine, ileri migration, LQR/MPC, span cezası, held aday RCA hafızası.

## 21. W10 Dalı: 10 Ajanlı Analizin 8 Ajanla Uygulanması (v0.18.0)

W10'un amacı: 10 ajanlı analizin (`docs/w10_full_analysis.md`) §5 P0+P1 maddelerini 8 paralel uygulama ajanıyla (SEL, CONTRACTS, EVOL, GAINS, PHYS, MULTI, CORE, UI-SCALE; ayrık dosya sahipliği, `git add/commit` yok) hayata geçirmek ve koordinatör entegrasyonuyla kapatmaktı. Uygulama raporu: **`docs/w10_implementation_report.md`**.

| İş | Ajan | Sonuç | Kanıt |
|----|------|-------|-------|
| Skor + karar | SEL | `(1,0·tam + 0,25·yarı + 0,20·G_içerik + 0,10·TS_içerik)/1,55`; G cezası yalnız g>3,0'da (3<g<4 → −(g−3), ≥4 → −1; 3,0 altında ödül yok); G anahtarı önceliği `max_g_land_p90`→`max_g_robust`→`max_g_p99`→`max_g_peak`; `tailstrike_component = −min(1, 10·rate)` (koordinatör: SEL'in 20·rate'i 1/20'de doyuyordu → 0–2/20 doğrusal); `second_highest`, `paired_outcome_stats` (b/c/SE/McNemar kesin p), `classify_promotion` (promoted/held/gray), `decide_promotion(se=, veto_reasons=)` | `test_selection_w10` 16; kanıt skorları: %100/G≤3 = 0,6452; %100/G=4 = 0,5161; %90+%10yarı/G=3,05 = 0,5903 |
| Çok-nesil sürücü | MULTI | `max_g_land_p90=second_highest(max_g_land)`, `maneuver_g90`; 4 veto (`hard_landing_artisi`, `crash_artisi`, `inis_g_ihlali`, `tam_basari_dususu`); **gri bölge** → 2 bağımsız onay havuzu (`confirm_eval/genNNN_rK`, `seed+1000/+2000`) birleşik SE; `PROMOTE` sonrası out-of-sample `audit_score` (`seed+9000`); slim paired (telemetri/snapshot yok); `recent_success_rates` = şampiyon zinciri; `morph_attempt`; **gövde parmak izi dedup**; `--resume`+`run_state.json` (atomik, sha doğrulamalı), `--init-from`, `--max-minutes 0` (sınırsız), `--cruise-speedup`, epok logu, `progress.json`, `status --root`, artımlı defter | `test_w10_multigen` 19, `test_multigen` 60; sonda: slim paired 36,6→19,2 sn |
| Otopilot genomu | GAINS | 6→**25 kazanç** (19 yeni canlı `controller._gain` hedefi); `GainTargetSpec{mode,min_value,max_value}`; `fw_pitch_att_ki`/`fw_yaw_rate_ki` additive (±0,02×w×step_scale, 0'dan); `fw_approach_speed_kt` taban **140 kt** (kırpma/skip); `flare.speed_law_block` önerilerden çıktı (varsa skip); zıt etkin çift (`approach.speed_margin_kt`↔`profile.approach_speed`) elenir; keşif havuzu 6→**22 hedef**, `splitmix64` tohumlu karışım (36-slot periyodu kırıldı); `coverage_table` 57 satır | `test_w10_gains` + `test_live_actions/test_twin_evolve/test_actions/test_boost_steps` 92 |
| Morf + gradyan + run0 | EVOL | `morph_step` iki yönlü + kademeli adaylar (planform taper ±0,10, twist ±1,2°, ikili; airfoil camber±0,01, thickness±0,01, camber_pos±0,05); kutular taper 0,30–1,0 / twist −6…+2° / m 0–0,08 / p 0,20–0,60 / t 0,06–0,16; `budget` 10 (ilk adım pinleri korundu); `wing.sweep` hedefi; **span-bending cezası** `mass_ratio=(S/S_ref)·(b/b_ref)^2,5`; `wingspan` kutusu 14→**20 m** (gerçek VLM: **b=18,60 m**, J 0,0605→**0,0296**, 12 iter); `run_generation(..., scenarios=None, write_telemetry, write_snapshot, cruise_speedup)`; `evolve_generation(..., morph_round=None, cruise_speedup)` | `test_w10_morph` 8; `test_morph_feedback` değişmeden geçti |
| Uçuş/ölçüm/kontrol/görev | CORE | Özet: `max_g_flight`, `max_g_land` (temas ±0,5 sn, 120 Hz `land_nz`), `crash_cause`, `infra_failure`/`infra_error`; `max_g=max(100 Hz, max_g_land)`; `worker_entry` senaryo başına try/except + 1 retry → `infra_failure: true`; **`infra_failure` satırları oran/G/veto/paired paydası dışında** (`metrics/engine.evaluate` + `multigen._measure`, koordinatör: tümü düşmüşse evaluate hata verir, nesil 0% başarı yazılmaz); **profil bağlama** (`scenario["phases"]` → `PX4Twin`/`_BaselineAutopilot`; profil yaklaşma hızı değişmişse faz 4/5 hedefi odur, 140 kt tabanı uygulanmaz); hover grace LPF `hdot<+1,0 ft/s`; flare hdot LPF τ=0,15 s; opsiyonel 4 flare kazancı; senaryo kütlesi **[7760,78, 12275,84] kg**; go-around 60→**20 s** + G-sınırlı çekiliş; `DEFAULT_AUTOPILOT_DEF["gains"]=dict(DEFAULT_GAINS)` (29 anahtar; `steer_kp 3,2`, `fw_throttle_kp 0,001`); `PX4Twin` bilinmeyen üst alanları `_extra`'da korur | `test_w10_flight` 19, `test_w10_infra_exclusion` 6; profil 160 kt → hard_landing (G 4,65, sink 4,46) / 180 kt → full (G 1,92, sink 0,25); m43-000003 crash→partial goaround_abort; `px4_twin.verification` 29/29 |
| Fizik | PHYS | **Atalet tensörü** her zaman (`Ixx∝m·r²`, `Iyy=Izz∝m`, `Ixz∝m·r`; ankrajda no-op; örnek: ixx 9496→7693, iyy 55814→45216, izz 63100→51119, ixz −982→−795,5); **aero scaling 6→25 tablo** (24 α-eksenli + `CDDh` poları; `Δcm0` `CmDh`'ye ofset; `ΔCLmax` yalnız manifest; `kept` 35→16); `control_surface_scale` + `tail_volume_ratio` türevler + `metrics/htailarea|vtailarea` (ratio=0 tailless; varsayılanda no-op); motor `count` xml katmanı (`total_thrust_scale=count·N/129000`, motor-başı ölçek 0,589, `<thruster>` klonu y=±0,5976 m, manifest `propulsion`) | `test_physics_w10` 60; ankraj XML sha'sı W10 öncesiyle aynı |
| Sözleşme v1.1.0 | CONTRACTS | `aircraft_def` **1.1.0** additive (`morph_genes` kapalı blok, `tail_volume_ratio: minimum 0`, opsiyonel `planform`/`tails`/`propulsion`/`fuselage`, `engine.spool_tau_s`/`sfc_scale`); `autopilot_def` **1.1.0** (`gain_schedule`, `limits`, `fcs_blocks`, `architecture`); `contracts/versions.json`; `definition.py` kayıpsız `to_dict`/`from_dict` (yeni bloklar + `extra`); donmuş `contracts/examples/*` değişmedi; pytest marker'ları (`slow/sim/http/golden`) | `test_contract_compat`, `test_schema_aircraft_v110`, `test_schema_autopilot_v110` (+56); örnekler eski sürümle geçerli |
| Timelapse 500 epok | UI-SCALE | `--from-chain <kök>` (sayısal sıralı), `--step N`, `--compact`/`--no-compact` (`surf_ref`/`flight_ref`; N>60 otomatik), `--max-full-gens K` (çapa tam + hafif), `--fast`; **akışlı JSONL seyreltme** (287–338 → 45 ms/nesil); 30 nesil `--from-chain` 14,2 s→3,2–3,5 s; 30 nesil non-compact 1,72 MB, `--compact` 1,02 MB; sentetik 500 nesil `--compact --max-full-gens 24 --fast` **4,12 MB** (~9 s) | `test_timelapse_*` 56; H1'in 8 paneli + 🏆 şampiyon + hız seçici korunur; `preview_w9b` (1681 KB) + `preview_w8` (1656 KB) yeniden üretildi; `_estimate_composite_score` W10 formülüne güncellendi |
| Entegrasyon + kapanış | koordinatör | 2 kırık pin düzeltildi (`test_evolve_generation`: `fw_throttle_kp` = `DEFAULT_GAINS` 0,001; `DEFAULT_AUTOPILOT_DEF["gains"]==DEFAULT_GAINS`); tailstrike eğimi 20→10; `infra_failure` dışlama (`metrics/engine.evaluate` + `multigen._measure` + 6 yeni test); timelapse skor tahmini W10; 3 nesillik gerçek sonda (`artifacts/w10_probe`, `--n 3 --count 6 --seed 43 --max-minutes 30 --no-early-stop`): 3/3 tamam, 0 hata, 122,1 sn; gen_001 veto (`inis_g_ihlali`, `tam_basari_dususu`, 16 uygulandı/1 atlandı, +grad 2,4 sn), gen_002 `duplicate_airframe_of=gen_001` (+grad 1,5 sn); `run_state.json`/`progress.json`/`epoch_times.json`/`status --root` çalıştı | tam paket **1171 passed** (önceki 877 → +294; 9 yeni test dosyası), `ruff check .` temiz; sürüm 0.18.0, tag `v0.18.0` |

**W10 sonrası kalan açıklar (dürüst):** (1) W11 fütüristik fizik yapılmadı: tam uçak `AeroBuildup` (`ControlSurface`, `Fuselage`, `run_with_stability_derivatives`) delta seti, stok şablondan bağımsız gerçek `export_jsbsim_xml`, FCS mixer (elevon/ruddervator/canard), `MassProperties` kütle/atalet bütçesi, genom v2 (`topology.layout`, `planform.stations[]`, `tail`, `fuselage`, `propulsion.engines[]`, `control_surfaces[]`, `morphing`), `screen_definition`, `KulfanAirfoil`, uçan kanat / V-tail / canard aileleri; (2) çok motorlu uçuş: `flight.py::_engine_patch_blocker` hâlâ `max_thrust_n/129000` kullanıyor → `example()` motor yamasını uçuşta atlar (xml katmanı hazır; JSBSim'de genel `fcs/throttle-cmd-norm` yalnız motor[0]'ı besliyor — `throttle-cmd-norm[i]` yazımı + motor-başı arıza/spool W11); `_ENGINE_BANDS` tek-motor bandı bu yüzden tutarlı; (3) `LimitBox.tail_volume_ratio` hâlâ (0,5–1,2) — `definition` 0 kabul ediyor ama `validate_limits` tailless=0'ı ihlal sayar; `conversion.py` yeni blokları taşımıyor; (4) olay-tabanlı görev çizelgesi (faz koşul süreleri), temas hızı/batış kriteriyle outcome değişimi, `dive_overspeed` adı, twin flare yasasının taban servodan devralınması; (5) `mesh.schema.json`, `flight_summary` v1.3.0 (yeni neden kodları), `prune-chain`, telemetri tek yazım/gzip; (6) 500 nesilde H1 çipleri DOM'da uzun (çip katlama UX); (7) yeni skor/taban/fizikle W9b ve W7-90 toplu A/B yeniden koşulmadı — adil kıyas için yeni 30 epokluk koşu gerekir; (8) 2 motorlu gen0 uçuşları motor yaması atlandığı için 1 motorlu itkiyle uçmaya devam eder; gri bölge onayı + audit ekstra uçuş maliyeti getirir (slim hafifletir); `infra_failure` satırları `flight_summaries.json`'da kalır (outcome `failure`); W12.6 A3 düzeltmesiyle admin `/evaluation` (SQL agregatları: `outcomes`, `weighted`, `max_g`, `breakdown` kovaları) ve `done_summaries` de bu satırları dışarıda bırakır (`metrics.evaluate` ile aynı payda; `infra_failures` ve `counts.done` tüm `done` işleri sayar).

## 22. W11 Dalı: Fütüristik Formlar İçin Fizik — Genom v2, Tam Uçak Aero, Gerçek JSBSim XML, Kütle Bütçesi, `screen_definition`, İlk Aileler (v0.19.0)

W11'in amacı: W10 analizinin §5.3 madde 1–6'sını (madde 7 = W12) hayata geçirmek — F-16 sınıfı konvansiyonel şablonun dışındaki tanımların şemada yaşaması, AeroSandbox 4.2.10 ile tam uçak aerodinamiği, stok şablondan bağımsız gerçek JSBSim XML + FCS mixer, kütle/atalet bütçesi, uçurmadan hızlı doğrulama kapısı ve ilk aile presetleri. Plan: **`docs/w11_plan.md`**, rapor: **`docs/w11_implementation_report.md`**.

| İş | Ajan | Sonuç | Kanıt |
|----|------|-------|-------|
| Genom v2 (`aircraft_def` 1.2.0) | CONTRACTS | Yeni kök bloklar `topology`, `control_surfaces[]`, `morphing`, `mass_balance`; `planform.stations[].airfoil` string\|naca4\|kulfan(8+8) + `winglet`; `tails` + `arm_m/sweep/dihedral/taper/thickness_ratio/fin_cant`; `fuselage.sections`; `propulsion.units[].vector_deg/name`; `LimitBox.tail_volume_ratio` (0,0–1,2); `definition.py` tipli alanlar + kayıpsız tur; `contracts/versions.json`; `contracts/examples/*` donmuş | `test_schema_aircraft_v120` 247, `test_contract_compat` 34, `test_schema_aircraft_v110` 76 (3 pin koordinatörce v1.2'ye bağlandı); örnek `tests/data/aircraft_def_v120_sample.json` (koordinatör: le_x negatif, Kulfan preset, elevon mix düzeltildi) |
| Tam uçak aero | AERO | `airframe/aero_model.py` (`estimate_aircraft_aero`), `airframe/kulfan.py`; AeroBuildup `run_with_stability_derivatives` (Fuselage + çok istasyonlu Wing/WingXSec + winglet + kuyruk/canard + ControlSurface), KulfanAirfoil, LiftingLine CLmax/stall, VLM çapraz; `lru_cache` | `test_w11_aero_model` 66; `example()` CLa 4,04/Cma −1,08/SM 0,268/CL_trim 0,458/L/D 12,9; uçan kanat CLa 4,09/Cma −0,072/SM +0,018/L/D 29,5; `with_grid=False` 0,45–0,60 s, tam 0,72–0,91 s, önbellek 0,0003 s |
| Kütle/atalet bütçesi | MASS | `airframe/mass_budget.py` (`estimate_mass_budget`, `mass_balance_block`, `wetted_area`); AeroSandbox `MassProperties` + `mass_properties_of_rectangular_prism`/`ellipsoid` + paralel eksen; kanat `62·(AR/4)^0,35·(0,12/t)^0,5` kg/m², gövde 22 kg/m², motor itki/75–55–20 N/kg | `test_w11_mass_budget` 14; `example()` 6400 kg, CG 0,3203, Ixx 15 654/Iyy 33 515/Izz 48 471 kg·m², 0,105 ms; span 10→18 m Ixx 16 255→76 487 |
| FCS mixer + gerçek JSBSim XML | XML | `airframe/fcs_mixer.py` (conventional, tailless_elevon, canard_elevon, ruddervator, tvc; kanal işaret sözleşmesi); `airframe/aircraft_xml.py` (`export_jsbsim_aircraft`: tam `fdm_config` — metrics, mass_balance, ground_reactions 3 BOGEY + 3 STRUCTURE, propulsion 4 tank + motor kopyası, sade flight_control, 6 eksen aerodynamics α×δe/β/p-q-r/kontrol türevleri, deterministik, reset_<ad>.xml); `xml_export.export_jsbsim_xml` delegasyonu + `verify_variant` generated dalı | `test_w11_fcs_mixer` 27, `test_w11_aircraft_xml` 25 (9 sim); 8 düzen JSBSim'de yüklendi + 5 s açık döngü: `inertia/weight-lbs` Δ=0, CL tablo interp birebir, durum sonlu; +elevator → +pos-rad → Cmtb burun-aşağı; ret: üretilen XML stok F100 itkisini olduğu gibi kopyalar (motor ölçeklemesi W12 D1) |
| `screen_definition` | SCREEN | `airframe/screening.py`: şema, limit kutusu, kütle (dolu ≤ MTOW, kanat yüklemesi 80–650 kg/m², T/W ≥ 0,18), trim (\|δe\| ≤ 0,85·δe_max, L/D ≥ 5, CL aralığı), statik marj [0,02; 0,40] + Cma<0, kontrol otoritesi (elevator 0,05; roll ≥ 25 °/s; yaw 0,015; tailless muaf), doğrusallaştırılmış modlar (SP, phugoid, holland roll, spiral); Türkçe neden kodları | `test_w11_screening` 18; sıcak 0,538 s/aday; `example()` ok (SM 0,268, L/D 12,9); ret kodları: `static_margin:-0.197<0.02`, `limits:...dışında`, `thrust_to_weight:0.034<0.18`, `elevator_authority:0.0494<0.05`, `schema:...` |
| İlk aileler | FAMILIES | `airframe/families.py`: 8 preset (conventional, flying_wing, v_tail, canard + tandem, bwb, boxwing, lifting_body); `family_definition`, `list_families`, `next_family`; flying_wing: sweep 45°, taper 0,55, twist −3°, camber 0,02, cg 0,25, Kulfan uç, winglet 0,5 m, elevon; v_tail: 12 m² eğik fin + ruddervator + aileron; canard: AR 11,6 kanat + 1,2 m² canard + fin | `test_w11_families` 67; 8/8 ekran ok (SM 0,052–0,333; L/D 14–32; trim 3,7–7,4°); SM tablosu raporda |
| Entegrasyon | EVOL | `prepare_aircraft_variant`: `topology` varsa `_prepare_generated_aircraft_variant` + `variant_cache_key(export_kind="generated")` (legacy anahtar bayt-eşit); `run_generation(..., screen=None)` ekran kapısı + `screening.json` + uçuşsuz `screened_out` + `GEN_SCREENED`; `multigen`: `layout` (gen_000 `family_definition`), `screened_out` → uçuşsuz held (`veto_reasons=["screen_reddi"]`), state `layout`; CLI `run-gens --layout`; `morphology`: `V2_MORPH_PROPOSAL_CYCLE`, `morph_proposal_for_round_v2`, `morph_step(proposal="topology")` → `next_family` (`family_switch`, `morph_genes` korunur); legacy davranış birebir | `test_w11_integration` 23; eski setler 140/140; soğuk generated export 1,27–3,03 s, sıcak önbellek 0,056–0,088 s; 8 preset `prepare_aircraft_variant` sorunsuz |
| Kapanış | koordinatör | Örnek/koordinat düzeltmeleri (le_x negatif, Kulfan preset, elevon mix), 3 v1.1 pin + 1 aero testi güncellendi; `docs/w11_implementation_report.md`, README/CHANGELOG/`plan.md` §22, sürüm 0.19.0, tag `v0.19.0`; gerçek uçuş probu `artifacts/w11_probe/*` | Tam paket yeşil, `ruff check .` temiz; sonda sonuçları raporda |

**W11 sonrası kalan açıklar (dürüst):** (1) üretilmiş XML motor itki ölçeklemesi yapmaz (stok F100 129 kN kopyası; `engine.max_thrust_n/count` yalnız tank/rapor) — W12 D1 A3 düzeltir; (2) per-engine gaz (`fcs/throttle-cmd-norm[i]`) ve tüm motorları çalıştırma W12 D1 A1; (3) uçan kanat/V-kuyruk/canard/ikincil ailelerin kapalı döngü uçuşu yapılmadı (ekran + XML + açık döngü doğrulandı); W12 D3'te yalnız konvansiyonel aile uçar; (4) `screen_definition` mod formülleri doğrusallaştırılmış yaklaşımlar (tam doğrusallaştırma W12 D2 `runner_jsbsim/linear.py`); (5) AeroBuildup yarı ampirik — mutlak doğruluk değil tutarlılık kapısı; VLM kamberli uçan kanatta rel %21 kayıp (belgeli); (6) `mass_balance.items` çift sayım semantiği (items yalnız motor/payload; v1.2 örneğindeki `wing_structure/avionics/engine` uyarı üretir); (7) `grid.elevator` δ ekseni 5 çapadan Lagrange (α ≤ 8°'de ≲0,012 CL); (8) dinamik morfing, TVC uçuşu, BWB/tandem/kutu kanat uçuş doğrulaması, Tier-2, 500 epok W12+ kapsamında.
