# W4 PLANI — 5 Ajanlı Uygulama (2026-12-18, Analiz Dalgası Çıktısı)

> **Kaynak:** 3 analiz ajanının kanıtlı raporu (A-mimari, B-performans, C-risk).
> **Hedef:** kaldıraç sırasına göre 5 paralel teslim, sıfır çakışma, her adım koşum-kanıtlı.
> **Kural:** tek-yazar sahiplik (`contracts/OWNERSHIP.toml` birebir) · şema DONMUŞ (değişiklik = sürüm artışı + koordinatör onayı) · "hatasız" = sürpriz yok: her bilinçli kırılma burada önceden listelidir (§6).

---

## 0. Hedef zinciri (nicel)

| Ölçüt | Zincir 4 (bugün) | W4 sonrası hedef | Kanıt yeri |
|-------|------------------|------------------|------------|
| Tam başarı (zincir ort.) | %53,3 (8/15) | **≥%80** (temassız 4 koşum çözülürse) | zincir 5 `metrics.json` |
| Evrim aksiyonları | 4 tur × 0 aksiyon | **≥1 turda ≥3 aksiyon** (RCA hattı beslenir) | `gen_events.jsonl` |
| max G ölçümü | AGL>100 ft kör (CSV'de 6,1 g görünmez) | tüm fazlarda gerçek | `flight_summary` + CSV çapraz |
| Temas algılama | sink=0,0'da takım 5,6 ft'te sıkışık | 1 Hz'de görünür iniş | champion CSV min AGL |
| Tier-2 koşum hattı | `Tier2Runner.run` = stub | **≥1 senaryo gerçek PX4'te uçtu** | `artifacts/a6_*` |
| Yarış havuzu | tek yasa (ikiz PID) | **LQR/MPC aday iskeleti** (koşuma hazır değil, üretime hazır) | `px4_twin/` |
| Test kapsamı | multigen/cli/timelapse = 0 test | multigen+cli+timelapse ≥15 yeni test | pytest 226→≥241 |
| Kanıt hijyeni | keyline'lar git dışında | kanıt-tier: özetler repo'da | `tests/data/` |

---

## 1. Aşama diyagramı (bağımlılıklar net)

```
Aşama 1  [A10] şema v1.2.0 (enum genişleme, OPSİYONEL alanlar)
   │
   ├─── (paralel başlar) ────────────────────────────────┐
Aşama 2a [A4] G-metriği + temas + reason üretimi          │
Aşama 2b [A5] ikiz hız yasası                             │ (2a,2b,2c şema
Aşama 2c [A7] RCA etiketleri + aksiyon haritası           │  sabitlerini
Aşama 2d [A2] designer.optimize (RCA→gövde)               │  import eder)
Aşama 2e [A6] Tier-2 gerçek koşum SPIKE                   │
   │                                                      │
Aşama 3  [koordinatör=a1] entegrasyon: commitler, tam test, ruff,
         çapraz-uyum (a4 reason ↔ a7 etiket ↔ a10 enum)
   │
Aşama 4  [koordinatör] ZİNCİR 5: run-gens --n 5 --count 20 --seed 43
   │
Aşama 5  [koordinatör] kapanış: CHANGELOG 0.10.0, timelapse final,
         plan.md, README, push
```

**Kritik sıra kuralı:** A10'un şema PR'ı **ilk** merge edilir; 2a/2c/2d şema enum sabitlerini `contracts/schemas/flight_summary.schema.json`'dan (ya da a7 sabit modülünden) import ederek yazmeli — **kopya sabit yazmak yasak** (Analiz-A bulgusu R: G=3.0 üç kopya dersinden).

---

## 2. Görev kartları

### 2a) A4 — `runner_jsbsim/*` — "Dürüst Telemetri" (süre: ~1 saat)

| Öğe | Tanım |
|-----|-------|
| **Amaç** | G metriğinin kör noktasını kapat; temas algılamayı sağlamlaştır; kalan kalıntıları `failure_reasons`'e döktür (a7/a10'un hammaddesi) |
| **Değişiklik 1** | `flight.py:1381-1383` AGL>100 ft muafiyeti → **kaldır** (tüm fazlar nz'yi özete sayar); CSV kanalı zaten 100 Hz — özet max_g ile CSV çapraz testi |
| **Değişiklik 2** | Temas penceresi: `agl < 5.6` + sink>0 şartı yerine **adım-bazlı 3 koşul** (AGl eşik + |ΔAGl| küçük + hız vektörü yer-yönlü); kilitlenmede (sink=0) 5,6 ft bandına ~0,1 ft/s inen adım da temas sayılır |
| **Değişiklik 3** | Kalan outcome'lara reason üretimi: temassız-bitmiş → `"no_touchdown_float"`; GA'ya kaçmış (sapma>200/enerji) → `"goaround_abort"`; shear-enerji yönetimsizliği (600+ kt dive) → `"shear_energy_unmanaged"` (a10 enum adlarıyla birebir — §3) |
| **YASAK** | `px4_twin/`, `scenarios/`, şema dosyası yazma; skor formülü (`selection.py`) dokunma |
| **Bilinçli kırılma (§6 K1)** | geçmiş koşumların özet alanları değişir (max_g, reasons) → determinizm kanıtları YENİDEN taban kurulur |
| **Kanıt (koşum)** | (1) m42 üçlüsü fallback → 3/3 full + CSV↔özet max_g eşleşmesi tablosu; (2) m44-000001 eski temassız koşumu → yeni `no_touchdown_float` reason'lı partial; (3) determinizm çift koşum; (4) ruff+pytest |
| **Teslim** | dosya listesi + önce/sonra özet alanı tablosu + kanıt dizini `artifacts/a4_w4/` |

### 2b) A5 — `px4_twin/*` — "İkiz Hız Yasası" (süre: ~1,5 saat)

| Öğe | Tanım |
|-----|-------|
| **Amaç** | flare penceresinde ikiz yaklaşım hızını 204–216 kt → **~150–165 kt** bandına indir; temassız 2 partial'ı temasa ulaştır (kaldıraç 1: %53→%80) |
| **Değişiklik 1** | yaklaşma/flare fazında hız seti hattı: mevcut throttle/pitch kaskadına yaklaşma-hız referansı (senaryo/mission approach speed'i ya da 150 kt taban) — `controller.py` |
| **Değişiklik 2** | `verification.py`'ye ≥6 yeni vaka: (a) 204 kt girişte hız kabarması yok, (b) flare penceresinde vc bandı, (c) GA penceresinde devir yok (W3-C yetki devri geriye-uyum), (d) yatay kanal etkilenmez (cross_m PI çıktıları değişmez) |
| **YASAK** | `runner_jsbsim/`, `orchestrator/`, şema yazma; LQR/MPC bu dalda KOŞUMA GİRMEZ (sadece a6 spike'ının arayüz notu) |
| **Kanıt (koşum)** | m44-000001 + m47-000002 gerçek-mod koşum: temas gerçekleşir (sink>0, min AGL <5,6 ft), outcome yükselir; m42 üçlüsü REGRESYON YOK (3/3 full, batış 0,61–0,63) |
| **Teslim** | kazanç/yasa değişim listesi + önce/sonra vc profili (son-30-sn medyan) + test sayısı |

### 2c) A7 — `metrics/*` — "RCA'yı Gördür" (süre: ~1 saat)

| Öğe | Tanım |
|-----|-------|
| **Amaç** | aksiyon hattının beslenmesi: crash/temassız/GA reason'larını RCA etiketlerine çevir; 3+ yeni aksiyon hedefi üret (a5/a2'nin tükettiği) |
| **Değişiklik 1** | `engine.classify_root_cause`: yeni kural blokları — `no_touchdown_float`→`control: flare_speed_law` + `physical: approach_energy_excess`; `goaround_abort`→`control: lateral_energy_mgmt`; `shear_energy_unmanaged`→`physical: shear_energy_mgmt`; `crash`→`physical: heavy_shear_crash` (mevcut 4 kural setine **ekleme**, mevcut kurallara dokunma) |
| **Değişiklik 2** | `actions.py` ACTION_TABLE: 3 yeni aksiyon hedefi — `fw.approach_speed_kt` (a5 kazanç yolu), `wing.structural_margin` (a2 yolu), `profile.approach_speed` (a3 yolu) — `TargetSpec` biçiminde, limit kutusu kaynağı yazılı |
| **YASAK** | `runner_jsbsim/` (a4'ün enum'larını yalnız import edip tüket), `px4_twin/`, şema dosyaları |
| **Kanıt** | gerçek koşum özetleriyle RCA: gen_004'ün 1 partial + gen_000'ın crash'i → nonempty `rca` + `recommend` ≥3 aksiyon; mevcut zincir-3 özetleriyle REGRESYON (eski 4 reason davranışı bayt-bayt aynı); determinizm |
| **Teslim** | kural→etiket→aksiyon tablosu + gerçek koşum çıktısı |

### 2d) A2 — `airframe/*` — "RCA→Gövde Tam Döngü" (süre: ~1 saat)

| Öğe | Tanım |
|-----|-------|
| **Amaç** | P4'ün kapanması: `designer.optimize` (RCA-ağırlıklı çok-amaçlı, satır 406-408 stub) gerçekleştirilir; a7'nin `wing.structural_margin` hedefini tüketir |
| **Değişiklik** | stub → gerçek: RCA etiketlerinden ağırlık seti → `optimizer.optimize_wing` çağrısı (mevcut gradyan motoru; impose_structural=True default) → `ApplyResult` döner; boş RCA → eski sinyal (davranış değişmez) |
| **YASAK** | `metrics/` import SALT (a7'nin sabitleri; erken-modül bağımlılığı değil, lazy); `orchestrator/` (run0 bağlama benim işim) |
| **Kanıt** | (1) stub-sinyal koşumu ile yeni koşumun çıkışı karşılaştırma (boş RCA → özdeş); (2) dolu RCA ile optimize koşumu (J değerleri, apply_edilen alanlar); (3) Gen 0 bayt-çapası (aero_scaling) DOKUNULMAMIŞ sha256 kanıtı; (4) pytest 226 |
| **Teslim** | fonksiyon imzası + kanıt tablosu |

### 2e) A6 — `px4_sitl/*` — "Tier-2 Gerçek Koşum SPIKE" (süre: ~2 saat; kalite-kapı hedefi ≥1 uçan senaryo)

| Öğe | Tanım |
|-----|-------|
| **Amaç** | P1'ın ilk taşması: `Tier2Runner.run` stub'ı → **tek senaryoyu gerçek PX4 SITL + JSBSim F-16U ile uçur** ve flight_summary'ye eşlenebilir ham kanıt üret |
| **Kapsam (spike sınırı)** | (1) `bridge_recipe` kurulumu zaten canlı → `sitl_run.sh f16u LSZH` boot (kanıtlı); (2) boot sonrası **MAVLink telemetri yakalama** (pymavlink — pyproject `[sim]` extra'sına ekler, CI'ya girmez); (3) basit otopilot akış: PX4'i POSCTL/auto ile LSZH kalkışına oturtmak yerine **ilkel yol**: SITL'i başlat → telemetri log → kapanış → ham MAVLink kaydı → `tier2_run` özet JSON (zaman/görev başlıkları + telemetri sayısı); (4) **tam görev eşlemesi SONRAKİ dalda** — bu dal "kanıt sınıfı değişti" kanıtını üretir |
| **YASAK** | `orchestrator/` (Tier2Runner'ı kim çağırır bağlaması benim), `runner_jsbsim/`, şema; docker daemon KILL/motor yeniden başlatma (istisna: R6 gerektirirse raporla) |
| **Bilinçli sınır** | 5 GiB VM: eşzamanlılık=1; sn/uçuş kalibrasyonu ölçülür ve plan §10'a yazılır (P7 kapanışının ilk verisi) |
| **Kanıt** | (1) konteynerde ≥1 tam boot+telemetri koşumu (log keyline `artifacts/a6_tier2_spike/`); (2) `python -m px4_sitl.sitl --one-shot <scenario>` gerçek koşum çıktısı; (3) sn/uçuş ölçümü |
| **Teslim** | mimari not (sonraki dalın tam görev eşlemesi için) + kanıt |

### 2f) A10 — `contracts/ + tests/ + scripts/ + docs/ + .github/` — "Şema 1.2.0 + Test Güvencesi + Kanıt-Tier" (süre: ~1,5 saat)

| Öğe | Tanım |
|-----|-------|
| **Şema v1.2.0** | `flight_summary.schema.json`: (1) `failure_reasons` enum'una `no_touchdown_float`/`goaround_abort`/`shear_energy_unmanaged` ekle; (2) **opsiyonel** `touchdown: {agl_ft, sink_ms, vc_kt, timestamp}` bloğu (a4 doldurur); **geriye-uyum kanıtı**: v1.1.0-era özetler v1.2.0'da VALID (W2-E deseni, çift-şema koşumu) |
| **Testler (+15 hedef)** | (a) `test_multigen.py` YENİ (≥8): mock'lu zincir — şampiyon promote/hold/tekrar-sarma, boost reset (gen_004 ×1 kanıt senaryosu), plateau insufficient/completed, havuz-başına out_root yazım (gen_events artifacts altına — `65a2f1f` davranışı pin); (b) `test_cli.py` (≥4): parse + exit kodları + help; (c) `test_timelapse_build.py` (≥3): rozet matrisi birimleri (28/38 gerçek, nodes-only stub, <12 eşiği) |
| **CI** | `.github/workflows/ci.yml`: fresh-clone import duman testi (`python -c "import orchestrator, airframe, runner_jsbsim, px4_twin, px4_sitl, scenarios, metrics, snapshots, timelapse"`) + `[sim]` job'ı İSTİSFARLA eklenmez (ağırlık; doc'da gerekçe) — yalnız import dumanı |
| **Kanıt-tier** | `tests/data/proof/` altına: a6_bridge_smoke_keylines.txt, a4_flare_fix/summary.json, a2_engine_evidence/summary özet kopyaları (KAYNAK: mevcut artifacts; ham log dışarıda kalır) + README'de tier kuralı |
| **YASAK** | 2a-2e modüllerine YAZMA (tests/* kendine ait; conftest fixture paylaşımlı değil) |
| **Kanıt** | jsonschema çift-şema koşumu + pytest (226+15) + CI duman listesi |
| **Teslim** | sürüm notu + rozet matrisi güncel + yeni test adları |

---

## 3. Şema 1.2.0 sabit tablosu (tek kaynak — a10 yazar, diğerleri import eder)

| Alan | Değer | Üreten | Tüketen |
|------|-------|--------|---------|
| `failure_reasons` enum ek | `no_touchdown_float`, `goaround_abort`, `shear_energy_unmanaged` | a4 (flight.py) | a7 (kural anahtarları), a9 (timelapse sebep etiketi — opsiyonel) |
| `touchdown` bloğu (opsiyonel) | `{agl_ft ≥0, sink_ms ≥0, vc_kt >0, timestamp ≥0}` | a4 | a9 panel4, a7 ileride |
| RCA etiket ek | `flare_speed_law`, `approach_energy_excess`, `lateral_energy_mgmt`, `shear_energy_mgmt`, `heavy_shear_crash` | a7 | a2 (gövde ağırlık seti), a5 (kazanç hedefi notu) |
| Aksiyon hedef ek | `fw.approach_speed_kt`, `wing.structural_margin`, `profile.approach_speed` | a7 | a5/a2/a3 (apply yolları — bu dalda yalnız a2 canlı; a5/a3 sonraki dal uygulaması, a7 hedefi üretmeye başlar) |

> **Önem (hatasızlık):** a7 aksiyonları üretmeye başlar ama **uğramayan modüllerde apply yok** → `apply_actions` bunları `pending` sınıfına düşürür (mevcut davranış). Zincir 5'te aksiyon sayısı ≥3 BEKLENİR, apply edilen sayı bilinçli düşük olabilir — bunun dürüst raporlanması kuraldır.

---

## 4. Koordinatör (a1=ben) aşamaları — zaman ve komutlar

| Adım | İş | Komut/kanıt |
|------|-----|-------------|
| 0 | Bu planı commit'le (docs/w4_five_agent_plan.md + plan.md işaretçisi) | git add docs/ plan.md |
| 1 | A10 şema PR'ını entegre et (çift-şema koşumu teyit) | `python -c "jsonschema"` çift-VALID |
| 2a-e | 5 ajanın teslimini sırayla bağımsız doğrula (her biri: ruff + pytest + gerçek koşum tekrarı) | her teslim için tablo |
| 3 | Çapraz-uyum denetimi: enum adı a4↔a10↔a7 birebir (grep), `MAX_G_LIMIT` kopya sayısı 3→1 (tek kaynak `metrics.strategy.MAX_G_LIMIT` — `metrics/strategy.py`; `metrics/__init__.py` dışa aktarır, ayrı sabit modülü açılmadı; a4/a2 lazy import'a geçer) | grep sayıları |
| 4 | ZİNCİR 5: `python -m orchestrator.cli run-gens --n 5 --count 20 --seed 43` (~15 dk, arka plan) | outcomes tablosu |
| 5 | Kapanış: CHANGELOG 0.10.0 + timelapse `--from-run` ×5 + plan/README senkron + push | linkler |

**Paralellik kuralı:** Aşama 2'de 5 ajan farklı glob'larda — `test_ownership.py` PASS olmalı. A4↔a7 enum etkileşimi: a4 enum'ları şemadan (a10) import eder, a7 de şemadan — kopya yok.

---

## 5. Doğrulama matrisi (her teslimin çıkış kapısı)

| Ajan | ruff | pytest | Gerçek koşum kanıtı | Regresyon kanıtı |
|------|------|--------|---------------------|------------------|
| A10 | ✅ | 241 hedef | çift-şema VALID koşumu | v1.1.0 örnekler VALID |
| A4 | ✅ | 226+ | CSV↔özet G eşleşme tablosu | m42 3/3 full korunur |
| A5 | ✅ | 226+6 | m44 temassız → temas | m42/m46 davranış değişmez |
| A7 | ✅ | 226+ | gen_004 partial → RCA nonempty | eski 4 reason davranışı özdeş |
| A2 | ✅ | 226 | dolu RCA → optimize koşumu | boş RCA → özdeş sinyal |
| A6 | ✅ | 226 (sitl testleri hariç) | ≥1 telemetri boot koşumu | container taraması değişmez |
| Koordinatör | repo | tam | ZİNCİR 5 raporu | zincir 4 kıyas tablosu |

---

## 6. Bilinçli kırılmalar listesi (sürpriz sıfır ilkesi)

| # | Kırılma | Neden | Telafi |
|---|---------|-------|--------|
| K1 | Eski koşum özetleri (max_g/reasons) yeni koşumda farklı | G-metriği kör noktası + reason üretimi kapanır | determinizm kanıtları yeni tabandan yeniden kurulur (çift-koşum içsel kıyas); eski artifacts arşivde kalır (`arch_*`) |
| K2 | `metrics.strategy.MAX_G_LIMIT` (`metrics/strategy.py`) — G_LIMIT tek kaynak (`metrics/__init__.py` dışa aktarır; ayrı sabit modülü açılmadı) | 3-kopya sabit riski (Analiz-A) | a4/a2 lazy import'a geçer; davranış sayısal olarak birebir (3.0) |
| K3 | pymavlink pyproject `[sim]` extra'sına girer | A6 telemetri spike'ı | CI kurmaz (hafif); README'de kurulum notu |
| K4 | `flight_result` şemadaki "parquet" sözü JSON'da kalır | parquet üretimi yok | A10 docstring notu; parquet bu dalda hedef DEĞİL |

---

## 7. Rollback ve acil müdahale

| Durum | Aksiyon |
|-------|---------|
| Ajan teslimi pytest'i düşürür | koordinatör teslimi RED — ajan follow-up; repo korunur (commit seçmeli) |
| Zincir 5 aksiyon-uygulamada çöker | `--count 20 → 3` küçült + a7 aksiyonlarını `pending`-moda al (rollback flağı: `W4_ACTIONS_LIVE=False`) |
| Tier-2 spike MCP/docker motorunu kilitler | a6 spike'ı `--dry-run` moda alır; konteyner derleme kanıtı zaten duruyor (P1 kaybı yok) |
| Şema 1.2.0 geriye-uyum kanıtı başarısız | PR red — enum eklemeleri yalnız şema uyarı olmayan (additionalProperties) alana taşınır |

---

## 8. Başarı ölçütü (dal kapanışının tek cümle tanımı)

**Zincir 5 raporunda: tam başarı ort. ≥%80 VE ≥1 turda ≥3 aksiyon uygulanmış VE özet-CSV G çapraz doğrulaması tam VE Tier-2'de ≥1 senaryo gerçek PX4 telemetrisiyle koşmuş — dördü de aynı gecede, 5 push + 1 zincir kanıtıyla.**

---

## 9. Kapanış sonucu (2026-12-21, sürüm 0.10.0)

Tam rapor: [`docs/w4_closing_report.md`](w4_closing_report.md). Özet:

- **Zincir 5 (ilk ölçüm):** twin'li nesiller (gen_001–004) A5 hız yasası nedeniyle çöktü — 66/80 crash,
  tam başarı %15/%15/%25/%10; şampiyon taban gen_000 (%35). Arşiv: `artifacts/arch_chain5/`.
- **Onarım:** A5 hız yasası `_VC_LAW_ENABLED=False` ile devre dışı (W3-C twin davranışı; `9e20afb`).
- **Zincir 6 (onarım sonrası):** gen_000 %35 → gen_001 %80 → gen_002 %85 → gen_003 **%90** → gen_004 %80;
  crash yalnız tabanda (3), evrilmiş nesillerde 0; şampiyon gen_003 (skor 0,4250); 412,87 sn, 0 hata.
  Tur başına uygulanan aksiyon: 9 / 5 / 5 / 2.
- **Aynı-tohum kontrolü:** aksiyonsuz taban `run-gen0 --seed {44..47}` → %40 / %30 / %35 / %25
  (toplam 26/80 = %32,5); evrilmiş adaylar aynı tohumlarda +40…+55 puan (toplam 67/80 = %83,75).
  Fark tohum değişiminden değil, aksiyonlardan geliyor.
- **Ölçüt tablosu:** aksiyon ≥3 ✓, CSV↔özet G çapraz ✓ (A4 bataryası), Tier-2 gerçek telemetri ✓ (A6 spike);
  "zincir ort. ≥%80" taban dahil %74,0 ile KISMEN (evrilmiş 4 nesil ort. %83,75, dördü de ≥%80).
- **Kalan:** A5 hız yasasının doğru tasarımı (gaz hedefi uyumu, kapı-altı pitch-down yok), kazanç/gövde
  devrinin nesiller arası birikmesi, max G ≤ 3,0, Tier-2 toplu doğrulama.
