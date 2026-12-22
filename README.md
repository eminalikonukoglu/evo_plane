<div align="center">

# ✈️ evo_plane — Kendini Evrimleştiren Uçuş Motoru

**Kapalı Döngü Eş-Tasarım (Closed-Loop Co-Design) Motoru**
*Hem uçağı hem otopilotu, milyonlarca ekstrem senaryoyla birlikte evrimleştirir.*

<img src="assets/cover.jpeg" alt="evo_plane — nesil evrimi konsepti: trainer'dan F-15 ve F-35 sınıfına, oradan flying-wing İHA'ya" width="1000">

*Dört nesil, tek tünel: trainer'dan F-15 ve F-35 sınıfına, oradan geleceğin flying-wing İHA'sına — sinir ağları eşliğinde evrim (kavramsal görsel, Gemini).*

[![CI](https://github.com/eminalikonukoglu/evo_plane/actions/workflows/ci.yml/badge.svg)](https://github.com/eminalikonukoglu/evo_plane/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Agents](https://img.shields.io/badge/agents-10-8A2BE2)
![Status](https://img.shields.io/badge/status-Faz%203%20%7C%20aktif%20geli%C5%9Ftirme-orange)

[**Canlı Demo**](https://eminalikonukoglu.github.io/evo-plane/) · [Plan (30 Karar)](plan.md) · [Mimari](docs/architecture.md) · [Sözleşmeler](contracts/) · [Değişiklikler](CHANGELOG.md) · [Katkı](CONTRIBUTING.md)

</div>

---

> ### 🇬🇧 TL;DR
> **evo_plane** is a closed-loop co-design engine for simulated jet UAVs. Each *generation* evolves **both** the airframe (AeroSandbox, gradient-based, inside a fixed limit box) **and** the autopilot control laws, then flies them through stress scenarios: full mission profile, 0–40 kt wind with gust and shear, MTOW+20%, 4 failure types. The design is a two-tier funnel: **Tier-1** screens on JSBSim with a Python twin of the PX4 control laws, **Tier-2** validates the borderline cases on real PX4 SITL. Target: **≥99% mission success, max G ≤ 3.0**.
>
> **Status (v0.10.0):** the Tier-1 loop now applies design changes (RCA → actions → airframe/autopilot). With the A5 speed law disabled, chain 6 (`run-gens --n 5 --count 20 --seed 43`) reached **80/85/90/80%** full success in its four evolved generations vs **25–40%** for the un-evolved baseline flown on the same scenario seeds (controls); the chain average including the 35% gen-0 baseline is 74%. The max-G target (≤3.0) is not met yet (p99 5.3–6.1). Tier-2 has booted JSBSim and PX4 together and captured 53,804 real MAVLink frames in a 90 s spike, but batch validation is not implemented yet. Simulation only, no real hardware.

---

## 🎯 Neden?

Geleneksel döngüde uçak tasarlanır, sonra otopilot "uydurulur". Sınırda biri diğerini bozar: kuyruğu büyütürsün, atalet değişir, eski kontrolcü hantal kalır. **evo_plane bunu bir döngüye çevirir** — havacılık literatüründeki *Control Co-Design (CCD)* fikrinin, açık kaynak araçlarla ve 5 çekirdekte gece koşularıyla çalışan, kanıt üreten bir uygulaması.

**Nihai hedef:** milyonlarca ekstrem senaryodan sağ çıkmış, *kanıtlı* bir **jet + otopilot çifti** — kaza oranı ~0, 40 kt yan rüzgârda ve MTOW+%20 yükte jilet gibi iniş.

## ⚙️ Nasıl Çalışır?

```mermaid
flowchart TD
    A["Nesil N: gövde<br/>AeroSandbox, sabit limit kutusu"] -->|JSBSim XML| B["Senaryo havuzu<br/>grid köşeleri + Monte Carlo"]
    B --> C["Tier-1: JSBSim + PX4 ikizi<br/>hızlı eleme"]
    C -->|sınırda kalanlar + örneklem| D["Tier-2: gerçek PX4 SITL<br/>doğrulama (geliştiriliyor)"]
    C --> E["Metrik + kök neden analizi"]
    D -.-> E
    E -->|fiziksel| F["Gövde optimizasyonu"]
    E -->|kontrol| G["Otopilot kazançları"]
    F --> H["Snapshot"]
    G --> H
    H -->|nesil N+1| A
```

Tablodaki koşu sayıları **tasarım hedefleridir**; bugüne kadar ölçülenler [Mevcut Durum](#-mevcut-durum) bölümündedir.

| Sayı | Değer | Neden önemli |
|------|-------|--------------|
| 🔬 Tier-1 | ~1.000.000 koşu/nesil | Grid köşeleri + MC ile uç-durum kapsaması |
| ✅ Tier-2 | 30–50.000 koşu/nesil | Gerçek PX4 ile kanıt |
| 🎯 Hedef | %99 görev başarısı, max G ≤ 3.0 | Plan §2 karar 16 |
| ⏱️ Nesil | ölçüldü: 0,44 uçuş/sn (5 işçi) → gece ~16k koşu · Tier-1 hedefi revize: 15–30k/nesil ([kalibrasyon](plan.md)) | Gerçek uçuş 8,96 sn (760 sn sim) |
| 💾 Depolama | ~50–100 MB / 20 nesil | Snapshot-only politika |
| 🧠 Otopilot havuzu | PID · LQR · MPC(CasADi) · uyarlamalı | Plan §2 karar 10 |

## 📈 Mevcut Durum

**[Canlı demo](https://eminalikonukoglu.github.io/evo-plane/)**: kanat optimizasyonunu, iniş düzeltmesini ve kayıtlı tam görev uçuşlarını tarayıcıda inceleyin.

**W5 (v0.11.0) — 3B Morfoloji Stüdyosu + tanım birikimi.** Tek sayfalık vitrin (`artifacts/preview_w5/index.html`) A9 oynatıcısının 4 panelini korur ve tam genişlik **3B Morfoloji Stüdyosu** ekler: 997 düğüm / 890 dörtgen sabit topolojili uçak (gövde + kanat + kuyruk), **Yüzey / Basınç ΔCp / Akış / Tel kafes** modları, sürükle-döndür + zoom, önceki nesil hayaleti, nesiller arası **morph oynatma**; planform ve airfoil evrimi, NeuralFoil L/D ve planform J iyileşme eğrileri, nesil tablosu. Motor `airframe/morphology.py`: gerçek **AeroSandbox VLM** (480 panel, trim CL = 0.35, ΔCp panel yükü, akış çizgileri) + **NeuralFoil** + Nelder-Mead (profil) ve Powell (planform) turları. Ayrıntı: [W5 raporu](docs/w5_morphology_report.md).

| Nesil | Açıklık / alan | λ / burulma | Profil | L/D profil | CDi VLM | L/D toplam | J planform |
|-------|----------------|-------------|--------|-----------|---------|-----------|------------|
| 0 | 9.96 m / 27.87 m² | 1.000 / 0.00° | NACA 0012 | 62.80 | 0.01036 | 22.00 | 0.011662 |
| 1 | 14.00 m / 29.64 m² | 0.900 / −1.20° | NACA 1208 | 78.43 | 0.00554 | 35.07 | 0.006906 |
| 2 | 14.00 m / 29.60 m² | 0.801 / −2.40° | NACA 1308 | 78.60 | 0.00562 | 34.82 | 0.006694 |
| 3 | 14.00 m / 29.60 m² | 0.701 / −3.34° | NACA 1308 | 78.60 | 0.00579 | 34.23 | 0.006615 |
| 4 | 14.00 m / 29.60 m² | 0.601 / −2.70° | NACA 1308 | 78.60 | 0.00574 | 34.40 | 0.006588 |

**Zincir 7 (v0.11.0, `run-gens --n 5 --count 20 --seed 43 --root artifacts/w5_chain`, 423,33 sn, 0 hata):** tanım izleri (`aircraft_def.json`, `autopilot_def.json`) nesiller arası birikir; geometri gen_001'de 14.0 m / 29.64 m²'ye çıkar, gen_002'de alan 29.60 m²'ye ince ayar yapar ve sonraki nesillerde korunur (zincir 6'da gen_003–004 tabana, 9.96 m / 27.87 m²'ye düşüyordu). Kazanç `fw_throttle_kp` 0.40 → 0.44 → 0.484 → 0.50336 → 0.50551.

| Nesil (tohum) | Aksiyon (uyg./atla.) | Tam başarı | max G p99 | Bileşik skor |
|---------------|----------------------|-----------|-----------|--------------|
| gen_000 (43) | — (taban) | %35,00 | 4,021 | 0,2375 |
| gen_001 (44) | 9 / 3 | %80,00 | 5,442 | 0,3750 |
| gen_002 (45) | 5 / 2 | **%90,00** | 6,085 | **0,4250** |
| gen_003 (46) | 3 / 2 | %90,00 | 5,244 | 0,4250 |
| gen_004 (47) | 3 / 2 | %80,00 | 5,995 | 0,4000 |

Şampiyon gen_002 (skor 0,4250); gen_002 → gen_004 net iyileşme 0 olduğu için plateau kuralı zinciri durdurdu. Evrilmiş nesillerde kaza %0 (0/80). Bu zincirde aynı-tohum aksiyonsuz taban koşusu tekrarlanmadı.

> **Sınırlar (dürüst):** (1) Morfoloji genleri (profil, λ, burulma) uçuş dinamiğine geri beslenmez; JSBSim uçuşları sözleşme geometrisiyle (açıklık, alan, süpürme) koşar, W5 katmanı bu geometriyi VLM/NeuralFoil ile ayrıntılandırır ve kendi genlerini evrimleştirir. (2) Gövde/kanopi/lüle sabit F-16 referans şablonudur; VLM yalnız taşıyıcı yüzeyleri (kanat + kuyruklar) çözer. (3) ΔCp = F<sub>n</sub>/(q·A) bir VLM panel yüküdür, yüzey basıncı değildir; üst/alt yoğun ağ dörtgenleri aynı paneli paylaşır. (4) Planform turu kanat-yalnızdır: kanat-yalnız J 0.006906 → 0.006588 (−%4.6) iyileşirken tam uçak L/D toplamı gen_001 → gen_004'te 35.07 → 34.40 (−%1.9) olur (α_trim 3.81° → 4.23°). (5) L/D toplam = CL/(CDi_VLM + CD_NeuralFoil) yaklaşık birleştirmedir; NeuralFoil ampirik tahmincidir (Re 8×10⁶, M 0.30, CL 0.35). (6) 14.0 m, limit kutusunun üst sınırıdır; zincir tek tohumla (43) koşuldu; max G p99 4.0–6.1 ile ≤3.0 hedefi henüz karşılanmadı. Ayrıntı: [W5 raporu](docs/w5_morphology_report.md), [W4 kapanış raporu](docs/w4_closing_report.md).

**Önceki dalga (v0.10.0, W4):** kanat optimizasyonu (yapısal cezalı) sürükleme hedefi J 0,0605 → **0,0343** (−%43,3), kanat açıklığı 9,96 → **14,00 m**, 3 g sınırını aşan inişler (9 senaryo) 7 → **0**. Zincir 6: gen_000 %35 → %80 → %85 → **%90** → %80 (şampiyon gen_003, 0,4250); aynı-tohum aksiyonsuz taban %25–40 (toplam %32,5'e karşı evrilmiş %83,75). Zincir 5'te twin'li nesiller A5 ikiz hız yasası nedeniyle çökmüştü (66/80 kaza); yasa devre dışı (`_VC_LAW_ENABLED=False`). v0.9.1 notu: o koşuda 0 aksiyon uygulanmıştı; fark tohumlardan gelir, evrim kanıtı değildir.

| Bileşen | Durum |
|---------|-------|
| Tier-1 döngüsü (JSBSim + PX4 ikizi), RCA, snapshot, timelapse | ✅ çalışıyor |
| Tanım birikimi (gövde + kazanç izleri nesiller arası) | ✅ çalışıyor — zincir 7: gen2–4 geometrisi korunur |
| Gradyan tabanlı kanat optimizasyonu | ✅ çalışıyor |
| W5: 3B morfoloji (AeroSandbox VLM + NeuralFoil + 3B stüdyo) | ✅ çalışıyor — 5 nesil, 997 düğüm / 890 dörtgen, 4 görünüm modu |
| Tek kuyruk + motor işçisi + yönetim paneli + senaryo CSV (W6) | ✅ çalışıyor — panel API + 2 motor ile 10/10 gerçek uçuş, 0 hata |
| W6.1 sertleştirme: heartbeat, kooperatif iptal, telemetri politikası, altyapı bayrağı, tanım seçimi, kırılım/karşılaştırma, `engine.tools` | ✅ çalışıyor — 393 test; gerçek demo 4/4 (2 motor), v1→v2 migration doğrulandı |
| W6.2 ölçek/dayanıklılık: kalıcı havuz, yaşlanan öncelik, backoff, bisect izolasyon, denetim kaydı, sunucu taraflı sayfalama, `prune-telemetry`, `probability` faz ağırlığı | ✅ çalışıyor — 429 test; kalıcı havuzlu gerçek demo 4/4, v2→v3 migration, 120 işlik sayfalama |
| W6.3 güvenlik/ölçek: kullanıcı/rol/oturum + TLS, parça-içi kooperatif iptal, otomatik telemetri saklama, SQL agregasyonlu değerlendirme (250k sınırı kalktı), `batch_row` + `queue_job` şemaları | ✅ çalışıyor — 500 test; gerçek uçuşlu demo: 3 done + 1 parça-içi iptal, 30 000 işlik parti ≈0,33 sn değerlendirme; 9 sözleşme |
| RCA → aksiyon → gövde/otopilot evrimi | ✅ çalışıyor — zincir 7: gen_002 %90 (şampiyon) |
| Tier-2: JSBSim ↔ PX4 SITL bağlantısı | 🔄 ilk çift-sim açılışı + 90 sn MAVLink telemetri yakalama (53.804 çerçeve) |
| Tier-2: toplu doğrulama koşuları | ⏳ henüz uygulanmadı |
| LQR / MPC / uyarlamalı otopilot yarışı | ⏳ Faz 4 |

**Mühendislik notları:** [Gradyanlı evrim turu](docs/engineering/gradient_evolution.md) · [Flare ve temas düzeltmesi](docs/engineering/flare_touchdown.md) · [Jet modeli taraması](docs/jet_model_scan.md) · [W5 morfoloji raporu](docs/w5_morphology_report.md) · [W6 kuyruk/panel raporu](docs/w6_queue_admin_report.md)

## 🧰 Tek Kuyruk, Motor ve Yönetim Paneli (W6)

Senaryo listesini **CSV** olarak üret/yükle, **motorlara** (ayrı süreçler) tek kuyruktan koşturt, sonuçları **HTML panelde** değerlendir:

| Parça | Komut | Ne yapar |
|-------|-------|----------|
| Yönetim paneli | `python -m admin.server --port 8765` → <http://127.0.0.1:8765/> | Dashboard (kuyruk, işçiler, partiler, **Son işlemler / denetim kaydı**), senaryo listesi oluşturucu (tam çarpım / ağırlıklı örneklem, canlı kombinasyon + süre tahmini, **tanım paketi seçimi**: `--defs-root` altındaki `*_run/autopilot_def.json` + `use_twin_commands` / `cruise_speedup`), CSV indir/yükle, değerlendirme (`metrics.evaluate` + **ağırlıklı metrik**, RCA, outcome, **boyut kırılımı** (rüzgâr hızı/yön, kütle, arıza türü, faz), **parti karşılaştırma**, **altyapı şüpheli** rozeti, **sunucu taraflı filtre + sayfalama** (`/api/batches/<id>/jobs`), iş detayı + telemetri grafiği), kuyruk yönetimi (retry/iptal — çalışan iş dahil — /sil). **W6.3:** `--users-file` ile kullanıcı/rol girişi (`admin`/`operator`/`viewer`; `admin.auth` CLI; giriş katmanı, rol duyarlı kontroller), `--ssl-cert/--ssl-key` ile TLS 1.2+, SQL agregasyonlu değerlendirme |
| Motor işçisi | `python -m engine.worker --workers 5 --chunk 10 --telemetry-mode failed` | SQLite kuyruğundan (`artifacts/w6_queue/queue.sqlite3`) iş çeker, gerçek JSBSim + PX4 ikiziyle koşar, `flight_summary`'yı kuyruğa + `artifacts/w6_runs/` dizinine yazar; istenildiği kadar açılabilir (`--once`, `--max-chunks`, `--idle-exit`, `--worker-id`, `--heartbeat-interval`). Telemetri politikası: `--telemetry-mode all|failed|first|none`, `--telemetry-first N`, `--telemetry-gzip`. Çalışan iş panelden iptal istenebilir (kooperatif); chunk sürerken heartbeat thread'i motoru canlı tutar. **W6.2:** `--pool-mode auto|per_chunk|persistent` (kalıcı işçi havuzu), `--aging` (yaşlanan öncelik), `--retry-max-delay` (exponential backoff), `--no-isolate` (chunk-içi bisect retry kapat). **W6.3:** `--cancel-poll S` (parça-içi kooperatif iptal gözcüsü), `--telemetry-retention-days N` / `--telemetry-retention-interval S` (otomatik telemetri yaş temizliği) |
| Senaryo partisi | `python -m scenarios.batch --preset full --out senaryolar.csv` | Eksenlerden tam çarpım (varsayılan 1500 = mevcut grid) ya da ağırlıklı örneklem; CSV dışa/içe aktarma (formül enjeksiyonu kaçışlı) + satır bazlı doğrulama (`--check`); `probability` = üretim modeli olasılığı (açık faz listesinde toplam 1, otomatik faz çiziminde < 1) |
| Panelsiz araçlar | `python -m engine.tools stats\|enqueue-csv\|enqueue-generate\|purge\|prune-telemetry` | Sunucu açmadan kuyruğa CSV/üretilmiş parti ekleme, eski partileri/telemetri dosyalarını temizleme (`--dry-run`/`--yes`), istatistik |

- Panel ile motor **ayrı süreçlerdir**; tek ortak nokta kuyruk dosyası + `artifacts/w6_runs/`. Panel kapansa da motor çalışır; motor kapansa da panelden kuyruğa iş eklenir.
- Eksenler: rüzgâr hızı, yön, kütle kesri, CG, arıza türü; isteğe bağlı şiddet ve başlangıç fazı (listelenirse çarpıma girer: `1 + 4 × şiddet × faz` arıza varyantı). 200.000 satır güvenlik sınırı; süre tahmini ≈0,44 uçuş/sn (5 işçi ölçümü).
- Aynı fiziksel senaryo + aynı tanım paketi (`aircraft_def` + `autopilot_def` + `options`, `def_hash`) daha önce koştuysa `reuse` ile sonuç kopyalanır.
- **Adalet ve dayanıklılık (W6.2):** bekleyen iş her saat +1 etkin öncelik kazanır (`claim(aging_s=3600)`); başarısız işin tekrar gecikmesi üstel büyür (`retry_delay × 2^(deneme−1)`, tavan `--retry-max-delay`); runner istisnası chunk'ı değil yalnız sorunlu alt kümeyi/senaryoyu yeniden dener (chunk-içi **bisect retry**, `--no-isolate` kapatır); `--pool-mode persistent` (auto: `workers>1`) tek işçi havuzunu parçalar arasında yeniden kullanır; iptal edilen işin telemetrisi silinir.
- **Denetim kaydı:** panel üzerinden yapılan her mutasyon (`batch.generate/import/retry-failed/cancel/delete`, `job.retry/cancel`, `queue.retry-failed`) `audit` tablosuna yazılır (aktör: `X-Admin-Actor` başlığı ya da `admin`); Panel'de "Son işlemler" kartında ve `GET /api/audit` ucunda görünür.
- **Kimlik, roller, TLS (W6.3):** `python -m admin.auth add-user --file artifacts/w6_admin/users.json --user admin --role admin` (parola `getpass` ile; `list-users`/`remove-user`/`set-role` de var) ile kullanıcı dosyası; `python -m admin.server --users-file artifacts/w6_admin/users.json [--session-hours 12] [--ssl-cert cert.pem --ssl-key key.pem]`. Roller: `viewer` salt-okunur GET, `operator` yazma uçları (parti silme hariç), `admin` hepsi. `POST /api/login` → `HttpOnly; SameSite=Strict` imzalı çerez (`session_hours`), `GET /api/me`, `POST /api/logout`; users modunda audit aktörü oturum kullanıcısıdır (`X-Admin-Actor` yok sayılır); `--token` ve açık mod aynen korunur.
- **Parça-içi iptal + otomatik saklama (W6.3):** işçi `--cancel-poll` (varsayılan 1 sn) ile iptal isteğini gözcü thread'le izler ve runner'a `runs/<batch>/cancel` işaret dizinini verir; sıradaki senaryo uçağa çıkmadan atlanır (iş `canceled`, telemetrisi silinir). `--telemetry-retention-days N` worker başlarken ve boş döngüde `runs_root/*/telemetry` altındaki N günden eski dosyaları siler.
- **SQL agregasyonu (W6.3):** `/api/batches/<id>/evaluation` sayaç/outcome/weighted/max G/zirve sebepleri SQL'den, `rows` `rows_offset`/`rows_limit` ile SQL'den okunur (250k satır sınırı kalktı); `/breakdown` 5 boyutlu kovaları SQL `GROUP BY` ile hesaplar.
- **Demo (gerçek uçuşlar, 2026-12-21/22):** W6: panel API'siyle üretilmiş 6 senaryo + CSV dışa aktarılıp içe aktarılan 4 senaryo; iki motor aynı kuyruktan (`workers 2/chunk 3` ve `workers 1/chunk 2`, `--telemetry`): 10/10 tamam, 0 hata, tam başarı %100, max G p99 4.443 / 4.601; telemetri 76.001 satır → panelde 497 satır. **W6.1:** `python scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all` → 4/4 tamam, 0 hata, `.csv.gz` okuma + v1→v2 migration doğrulandı. **W6.2:** `python scripts/w6_demo.py --flights 4 --engines 1 --workers-per-engine 2 --chunk 2 --pool-mode persistent --telemetry-mode all` → 4/4 tamam, parça #2 8,3 sn (kalıcı havuz; `per_chunk` ile 11,8 sn), gerçek kuyruk v2→v3 migrate edildi, 120 işlik partide sayfalama (1–100 / 120 → 101–120 / 120) ve denetim kaydı panelde doğrulandı. **W6.3:** `python scripts/w63_demo.py --flights 4 --big-batch 30000` → users modu giriş (401/403/200), gerçek uçuşta parça-içi iptal (3 done + 1 canceled, 23,3 sn; iptal telemetrisi 404, `cancel` dizini temiz), 3 gün eski telemetri dosyası worker başlangıcında silindi, 30 000 işlik partide `/evaluation?rows_limit=5` 333,8 ms ve `rows_offset=29995` son sayfa, `/breakdown` 1 358,2 ms; giriş katmanı + admin dashboard + değerlendirme ekran görüntüleri doğrulandı. Ayrıntı: [W6 raporu](docs/w6_queue_admin_report.md).
- **Sınırlar:** Tier-1 uçuşu paket-içi f16 modelini kullanır (`aircraft_def` tanım paketinde taşınır, uçuş fiziğini değiştirmez; `autopilot_def` ve `options` etki eder); kuyruk tek makine (yerel SQLite) içindir; panel varsayılan localhost — `--users-file` ile kullanıcı/rol (PBKDF2 + HMAC imzalı stateless çerez; logout çerezi siler, eski çerez `session_hours` dolana kadar geçerli) ve `--ssl-cert/--ssl-key` ile TLS 1.2+ vardır (sertifika yönetimi operatörde; açık/token modu geliştirme içindir); iş `wall_s` yalnız tek işlik parçalarda dolar; kooperatif iptal uçuşlar arasında etkilidir (tek uçuşun ortasında kesilmez); telemetri ham CSV'dir (gzip opsiyonel; yaş temizliği `--telemetry-retention-days` ya da `prune-telemetry`/`purge` ile); değerlendirmede `rows` ve agregatlar SQL'dendir; `metrics` için `done` özetleri, RCA için senaryo haritası belleğe çözülür; `probability` otomatik faz çiziminde 1'den küçük toplam verir (açık faz listesinde 1; ağırlıklı metrikler orana dayanır); CSV/kuyruk biçimleri `batch_row`/`queue_job` 1.0.0 şemalarıyla dondu (çekirdek 7 sözleşme değişmedi).

## 🖼️ Galeri

<details open>
<summary><b>Kavram görselleri ve video</b> (Gemini ile üretilmiştir)</summary>

<br>

**1 · Nesil Evrimi** — Rüzgâr tünelinde üç nesil yan yana: kirli CFD haritalı trainer, temiz F-16 sınıfı avcı ve akış çizgileriyle yıkanan flying-wing. Ekrandaki hologramlar sistemin nesil başına ürettiği tasarım yüzeyi, kazanç eğrileri ve yakınsama grafiklerini temsil eder.

![Nesil Evrimi](assets/evolution_generations.jpeg)

**2 · Gövde Taraması (AeroSandbox)** — Lazer tarama düzlemi gövdeyi geçerken: akış çizgileri, yüzey basınç ısı haritası ve sağdaki holografik CFD panoları. AeroSandbox'ın her nesilde yaptığı işin kavramsal karşılığı — geometriyi yeniden-parametreleştirip gradyanlarla optimize etmek.

![CFD Taraması](assets/cfd_scanning.jpeg)

**3 · Kavram Videosu**

[![Kavram videosunu aç](assets/evolution_concept_poster.jpeg)](assets/evolution_concept.mp4)

*Videoyu açmak için görsele tıklayın.*

</details>

<details>
<summary><b>Timelapse oynatıcısı ne gösterir?</b></summary>

Timelapse oynatıcısı (`timelapse/`) her nesil için diske yazılan 4 dosyalık paketi (`aircraft_mesh.json`, `autopilot_graph.mmd`, `champion_flight.parquet`, `metrics.json`) tek sayfalık HTML'de 4 senkron panelde birleştirir:

1. **3D tel kafes morfoloji** — nesiller boyu kanat/kuyruk/sweep evrimi (ghost overlay)
2. **Otopilot mimari evrimi** — Mermaid blok şeması: yeni dallar, değişen kazançlar
3. **Şampiyon iniş karşılaştırması** — aynı 35 kt senaryosunda Gen 0 pistten çıkar → Gen N merkez çizgisi
4. **Performans eğrileri** — başarı % tırmanışı, max G düşüşü, slider + Oynat
5. **W5 — 3B Morfoloji Stüdyosu** (`python -m timelapse.showcase …`) — AeroSandbox VLM + NeuralFoil verisiyle Yüzey / Basınç ΔCp / Akış / Tel kafes modları, planform ve airfoil evrimi, L/D ve J iyileşme eğrileri

Demo önizleme: `python -m timelapse.build --demo` → `artifacts/preview_a9/index.html`

</details>

## 🤖 10-Agent Mimarisi

Repo, **10 özelleşmiş agent** tarafından paralel geliştirilir: her klasörün tek yazarı vardır, bileşenler yalnızca **donmuş JSON sözleşmeleri** üzerinden konuşur, main'e merge ancak QA kapısından geçer.

| ID | Agent | Klasör | Sorumluluk |
|----|-------|--------|------------|
| A1 | 🧠 Orkestratör | `orchestrator/` | Nesil döngüsü durum makinesi, config, CLI |
| A2 | 🛩️ Gövde | `airframe/` | AeroSandbox yeniden-parametreleştirme + gradyan optimizasyonu |
| A3 | 🎲 Senaryo | `scenarios/` | Grid + MC havuz, rüzgâr/gust/shear, 4 arıza türü |
| A4 | ⏱️ Koşumcu | `runner_jsbsim/` | Tier-1 toplu koşum, 5 süreç, tam görev düzeneği |
| A5 | 🧬 PX4 İkizi | `px4_twin/` | Şampiyon yasaların yüksek sadakatli Python replikası |
| A6 | 🛰️ PX4 SITL | `px4_sitl/` | WSL2 köprü, 2–3 eşzamanlı Tier-2 doğrulama |
| A7 | 📊 Metrik & RCA | `metrics/` | Başarı tanımı, kök neden sınıflandırıcı, plateau dedektörü |
| A8 | 💾 Snapshot | `snapshots/` | 4 dosyalık nesil paketi + sha256 manifest |
| A9 | 🎬 Timelapse | `timelapse/` | Tek sayfalık HTML evrim oynatıcısı |
| A10 | 🛡️ QA | `contracts/` + `tests/` | Şemalar, sahiplik linti, faz kapıları |

```
DALGA 0:  A1 ║ A10 ║ A3          ✔ tamam
DALGA 1:  A2 ║ A4 ║ A5 ║ A6     ✔ tamam
DALGA 2:  A7 ║ A8 ║ A9          ✔ tamam
DALGA 3:  entegrasyon kapısı    ✔ tamam
STEADY:   A2 → A3 → (A4∥A5) → A6 → A7 → A8 → [A9]   ← her nesil
```

Detay: [docs/architecture.md](docs/architecture.md) · Sahiplik: [contracts/OWNERSHIP.toml](contracts/OWNERSHIP.toml)

## 🚀 Hızlı Başlangıç

```bash
git clone https://github.com/eminalikonukoglu/evo_plane.git
cd evo_plane

# Windows (PowerShell)
.\scripts\setup_dev.ps1
# Linux / macOS / WSL2
bash scripts/setup_dev.sh
```

```bash
pytest -q                                  # sözleşme + sahiplik testleri
python -m orchestrator.cli status          # "Henüz koşum yok (Gen 0 bekleniyor)"
python -m scenarios.generator 200          # 200 senaryoluk havuz üret
python -m snapshots.writer --demo          # örnek nesil paketi
python -m timelapse.build --demo           # oynatıcı önizlemesi (HTML)
python -m metrics.engine                   # metrik + RCA + plateau demosu
```

Simülasyon bağımlılıkları (aerosandbox, jsbsim, casadi) ağır olduğundan varsayılan kurulumda **değildir**:

```bash
pip install -e ".[sim]"    # px4_twin, runner_jsbsim, airframe tam gücünü kullanır

python -m orchestrator.cli run-gen0 --count 3          # Gen 0 taban çizgisi
python -m orchestrator.cli run-gens --n 5 --seed 43    # 5 nesillik evrim zinciri

# W6: tek kuyruk + motor işçisi + yönetim paneli (ayrı süreçler)
python -m scenarios.batch --preset small --out artifacts/senaryolar.csv  # CSV üret (--check ile doğrula)
python -m admin.server --port 8765                                       # panel: http://127.0.0.1:8765/
python -m engine.worker --workers 5 --chunk 10 --telemetry-mode failed --pool-mode auto  # motor (ayrı terminal, çoklu açılabilir)
python -m engine.tools purge --queue artifacts/w6_queue/queue.sqlite3 --older-than-days 7 --dry-run  # bakım
python -m engine.tools prune-telemetry --runs-root artifacts/w6_runs --older-than-days 7 --dry-run  # telemetri bakımı
python scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all   # gerçek uçuşlu uçtan uca demo
python -m admin.auth add-user --file artifacts/w6_admin/users.json --user admin --role admin  # W6.3 kullanıcı (parola getpass ile)
python -m admin.server --users-file artifacts/w6_admin/users.json --port 8765                    # kullanıcı/rol girişli panel (TLS: --ssl-cert/--ssl-key)
python -m engine.worker --workers 5 --chunk 10 --telemetry-mode failed --cancel-poll 1 --telemetry-retention-days 14  # W6.3 iptal gözcüsü + otomatik saklama
python scripts/w63_demo.py --flights 4 --big-batch 30000   # W6.3 gerçek uçuşlu demo (auth + parça-içi iptal + büyük parti)

# W5: morfoloji sidecar'ları + 3B Morfoloji Stüdyosu vitrini (zincir 7 kökleri)
python -m airframe.morphology --from-run artifacts/w5_chain/artifacts/gen0_run --from-run artifacts/w5_chain/artifacts/gen1_run --from-run artifacts/w5_chain/artifacts/gen2_run --from-run artifacts/w5_chain/artifacts/gen3_run --from-run artifacts/w5_chain/artifacts/gen4_run --out-dir artifacts/w5_morph
python -m timelapse.showcase --from-run artifacts/w5_chain/artifacts/gen0_run --from-run artifacts/w5_chain/artifacts/gen1_run --from-run artifacts/w5_chain/artifacts/gen2_run --from-run artifacts/w5_chain/artifacts/gen3_run --from-run artifacts/w5_chain/artifacts/gen4_run --morph-dir artifacts/w5_morph --out artifacts/preview_w5
```

## 📜 Donmuş Sözleşmeler

Bileşenler birbirine kod ile değil, **sürümlü JSON sözleşmeleriyle** bağlanır — dalga 0'da donduruldu, değişiklik ancak sürüm artışı + orkestratör onayıyla olur:

| Sözleşme | Üretici → Tüketici | Ne taşır |
|----------|--------------------|----------|
| `aircraft_def` | A2 → A4, A6 | Parametrik gövde + limit kutusu uyumu |
| `scenario` | A3 → A4, A6 | Rüzgâr/kütle/CG/arıza + faz profili |
| `autopilot_def` | A5 → A4, A6 | Kazanç seti + kontrol yapı ağacı |
| `flight_result` | A4/A6 → A7 | 100 Hz telemetri referansı |
| `flight_summary` | A4/A6 → A7 | Başarı etiketi, G, tailstrike, pist sapması |
| `metrics` | A7 → A1, A2, A5, A8 | Nesil metrikleri + RCA + plateau |
| `snapshot_manifest` | A8 → A9 | Timelapse'in okuyacağı paket indeksi |
| `batch_row` | A3 → A1, A10 | CSV senaryo satırı (18 metin kolon; W6.3 yardımcı biçimi, 1.0.0) |
| `queue_job` | A1 → A9, A10 | Kuyruk işi görünümü (24 çekirdek alan + `get_job` opsiyonelleri; W6.3 yardımcı biçimi, 1.0.0) |

W6.3'te çekirdek 7 sözleşmeye ek olarak `batch_row` ve `queue_job` (1.0.0) donduruldu; çekirdek 7'nin içeriği/sürümü değişmedi (ayrıntı: [contracts/README.md](contracts/README.md)).

## 🧭 Yol Haritası

| Faz | İçerik | Durum |
|-----|--------|-------|
| 0 | İskelet + sözleşmeler + jet modeli seçimi | ✅ tamam — **F-16** baz alındı ([tarama raporu](docs/jet_model_scan.md)) |
| 1 | Gen 0 taban çizgisi + Tier hız kalibrasyonu | ✅ tamam — **kapalı döngü gerçek**: run-gen0 uçtan uca (%33,3 taban) · Tier-1 sabiti 0,02 ms/adım · ikiz gerçek PID'de |
| 2 | Kök neden analiz + snapshot döngüsü | ✅ **kapalı döngü gerçek** — ilk otomatik evrim turu döndü (gen_000→gen_001); RCA aksiyon zinciri tüm bacaklarıyla gerçek |
| 3 | Gövde evrim döngüsü (AeroSandbox devrede) | 🔄 **açılış tamam** — optimize_wing gerçek (J %58↓, JSBSim'e yüklendi) · ilk plateau duruşu gerçekleşti · devam: hedef=başarı oranı |
| 4 | Otopilot evrimi (PID/LQR/MPC yarışı) | ⏳ |
| 5 | 3 nesillik uçtan uca prototip + timelapse | ⏳ |
| 6 | Tam ölçek: ~1M Tier-1 + 30–50k Tier-2 gece koşuları | ⏳ |

## ❓ SSS

<details>
<summary><b>Gerçek uçak mı, simülasyon mu?</b></summary>

%100 simülasyon: JSBSim (fizik) + PX4 SITL (otopilot). Gerçek donanım hedeflenmiyor; ama evrim çıktısı PX4 parametre yapısında olduğu için gerçek platforma taşınma yolu açık.
</details>

<details>
<summary><b>Neden gerçek PX4 SITL, doğrudan Python kontrolcü değil?</b></summary>
Şampiyon tasarımın kanıtı gerçek otopilot platformunda üretilmeli. Maliyetini dengelemek için iki kademeli huni kullanıyoruz: milyonluk eleme PX4 ikiziyle, on binlerce doğrulama gerçek PX4'le.
</details>

<details>
<summary><b>Başlangıç uçağı hangi jet olacak?</b></summary>
Tarama tamamlandı: <b>F-16</b> seçildi — adayların tek <code>PRODUCTION</code> kalite etiketli JSBSim modeli; 41 Mach-bağımlı aero fonksiyonu, tam gömülü FCS ve literatürde fiili referans statüsü. Rapor: [docs/jet_model_scan.md](docs/jet_model_scan.md).
</details>

<details>
<summary><b>Evrimsel optimizasyon mu, gradyan mı?</b></summary>
Gövdede gradyan tabanlı (AeroSandbox'ın doğal gücü), otopilotta kazanç+yapı evrimi (yarış mekanizması). İkisi nesil döngüsünde el sıkışır.
</details>

<details>
<summary><b>Kaç nesil sürecek?</b></summary>
Plateau kuralı: 3 ardışık nesilde <%0.05 iyileşme → dur. Tipik koşuda 10–20 nesil bekleniyor.
</details>

## 🙏 Teşekkürler

| Proje | Lisans | Rolü |
|-------|--------|------|
| [JSBSim](https://github.com/JSBSim-Team/jsbsim) | LGPL-2.1 | Fizik motoru |
| [AeroSandbox](https://github.com/peterdsharpe/AeroSandbox) | MIT | Gövde tasarımı + gradyan optimizasyonu |
| [PX4 Autopilot](https://github.com/PX4/PX4-Autopilot) | BSD-3-Clause | Gerçek otopilot, SITL |
| [px4-jsbsim-bridge](https://github.com/Jaeyoung-Lim/px4-jsbsim-bridge) | BSD-3-Clause | PX4 ↔ JSBSim köprüsü |
| [CasADi](https://github.com/casadi/casadi) | LGPL-2.1 | MPC altyapısı |
| [Apache Arrow](https://github.com/apache/arrow) | Apache-2.0 | Parquet telemetri |
| [Plotly](https://github.com/plotly/plotly.py) | MIT | Görselleştirme |
| [Mermaid](https://github.com/mermaid-js/mermaid) | MIT | Mimari şemalar |

Detay: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## 🤝 Katkı

10-agent iş akışı, sahiplik kuralları ve dal adları için [CONTRIBUTING.md](CONTRIBUTING.md). Kısa versiyon: **tek yazar**, **donmuş sözleşme**, **PR + QA kapısı**.

## 📚 Atıf

Bu projeyi araştırmanızda kullanırsanız [CITATION.cff](CITATION.cff) dosyasındaki bilgileri kullanın; GitHub'daki **Cite this repository** düğmesi BibTeX ve APA çıktısı verir.

## 📄 Lisans

[MIT](LICENSE) — üçüncü taraf bileşenler kendi lisanslarına tabidir ([bildirimler](THIRD_PARTY_NOTICES.md)).

---

<div align="center">

*evo_plane — uçak tasarımı değil, evrim.* 🛩️

</div>
