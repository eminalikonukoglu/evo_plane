# Self-Evolving UAV — Kapalı Döngü Eş-Tasarım (Co-Design) Motoru

> **Durum:** v0.15.0 — **W6.3 (güvenlik, parça-içi iptal, SQL agregasyonu, sözleşme terfii) kapandı** (3 ajan + B3 + koordinatör; W6.2'nin üzerine). Panel: **`admin/auth.py`** (kullanıcı dosyası JSON; PBKDF2-HMAC-SHA256 200k; HMAC-SHA256 imzalı `HttpOnly; SameSite=Strict` oturum çerezi, `session_hours=12`; CLI `add-user|list-users|remove-user|set-role`), auth modları `users|token|open`, `POST /api/login`–`/api/logout`, `GET /api/me`, roller (`admin`: hepsi; `operator`: yazma ama parti silme 403; `viewer`: salt-okunur GET), users modunda `X-Admin-Actor` yok sayılır (audit aktörü oturum kullanıcısı; `auth.login`/`auth.logout`), `--ssl-cert/--ssl-key` ile TLS 1.2+ (`Secure` çerez); UI giriş katmanı `#login-overlay`, `#who`/`#btn-logout`, rol duyarlı kontroller. Motor: **parça-içi kooperatif iptal** (`worker_entry`/`Tier1Runner` `cancel_dir` marker'ı + işçide iptal gözcüsü thread'i, `--cancel-poll`, varsayılan 1 sn), **otomatik telemetri yaş politikası** (`--telemetry-retention-days` / `--telemetry-retention-interval`; `prune_telemetry`). Değerlendirme: **SQL agregasyonu** (`evaluation_aggregates`, `breakdown_aggregates`, `done_summaries`, `scenario_map`, `failure_reason_counts`; JSON1) — `/evaluation` `rows`'u `LIMIT/OFFSET` ile sayfalar, `EVALUATION_MAX_ROWS` (250k) kalktı; `/breakdown` SQL kovaları; `/compare` `rows_limit=1`. Sözleşme: **`batch_row` 1.0.0** (18 metin kolon) ve **`queue_job` 1.0.0** (24 çekirdek + 5 opsiyonel) şemaları + örnekleri; `EXPECTED_STEMS` 7 → 9; çekirdek 7 şema değişmedi; kuyruk şeması `w6_queue/3` kaldı. Kanıt: `scripts/w63_demo.py --flights 4 --big-batch 30000` → gerçek uçuşta 3 done + 1 parça-içi canceled (23,3 sn; iptal telemetrisi 404), eski telemetri worker başlangıcında silindi, users modu 401/403/200, 30 000 işlik partide `/evaluation?rows_limit=5` 333,8 ms, `/breakdown` 1 358,2 ms; headless Edge ile giriş katmanı + dashboard (audit) + değerlendirme görüntüleri. Test **429 → 500**; ruff temiz. Önceki: W6.2 (v0.14.0), W6.1 (v0.13.0), W6 (v0.12.0), W5 (v0.11.0), W4 (v0.10.0). Ayrıntı: `docs/w6_queue_admin_report.md` (§13 W6.3).
> **KALAN:** (1) Morfoloji genlerinin (profil, λ, burulma) JSBSim uçuş dinamiğine geri beslenmesi ve planform turuna kuyruk etkileşimi; (2) A5 hız yasasının doğru tasarımı — gaz hedefi uyumu + kapı-altı pitch-down yok (şu an kapalı); (3) max G ≤ 3,0 hedefi (zincir 6/7 p99 4,0–6,1; demolar 3,9–4,6); (4) Tier-2 toplu doğrulama koşuları; (5) `profile.approach_speed` hedef adı eşlenmiyor (`approach.speed_margin_kt`); (6) span cezası (ertelendi); (7) zincir 7 için aynı-tohum aksiyonsuz taban koşusu; (8) kooperatif iptalin tek uçuş (`run_flight`) ortasında da kesilebilmesi; (9) oturum iptal listesi/2FA/parola karmaşıklık politikası ve TLS sertifika yönetimi; (10) telemetri arşivleme/zamanlanmış saklama katmanı; (11) çok büyük partide `done_summaries`/`scenario_map` belleğe çözümünün akışlı hale getirilmesi ve breakdown önbelleği; (12) kullanıcı dosyası yazma kilidi + çok makine dağıtımı; (13) ileri şema migration aracı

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
