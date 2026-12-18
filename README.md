<div align="center">

# ✈️ evo_plane — Kendini Evrimleştiren Uçuş Motoru

**Kapalı Döngü Eş-Tasarım (Closed-Loop Co-Design) Motoru**
*Hem uçağı hem otopilotu, milyonlarca ekstrem senaryoyla birlikte evrimleştirir.*

<img src="assets/evolution_generations.jpeg" alt="evo_plane — nesil evrimi konsepti: trainer'dan F-16 sınıfına, oradan flying-wing'e" width="1000">

*Üç nesil, tek tünel: trainer'dan F-16 sınıfına, oradan geleceğin flying-wing'ine — evo_plane'in vaadi tam olarak bu yolculuk (kavramsal görsel, Gemini).*

[![CI](https://github.com/eminalikonukoglu/evo_plane/actions/workflows/ci.yml/badge.svg)](https://github.com/eminalikonukoglu/evo_plane/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Agents](https://img.shields.io/badge/agents-10-8A2BE2)
![Status](https://img.shields.io/badge/status-Faz%202-evrim%20d%C3%B6ng%C3%BCs%C3%BC-orange)

[Plan (30 Karar)](plan.md) · [Mimari](docs/architecture.md) · [Sözleşmeler](contracts/) · [Katkı](CONTRIBUTING.md)

</div>

---

> ### 🇬🇧 TL;DR
> **evo_plane** is a closed-loop co-design engine: every *generation*, it evolves **both** the aircraft's airframe (AeroSandbox, gradient-based, fixed limit-box) **and** the autopilot control laws (**real PX4 SITL**) against ~1M stress scenarios (full mission profile, 0–40 kt wind + gust + shear, MTOW+20%, 4 failure types). A two-tier funnel keeps it fast: **Tier-1** screens ~1M runs with a high-fidelity Python twin of the champion PX4 laws; **Tier-2** validates 30–50k borderline runs on **real PX4 SITL**. Target: **≥99% mission success, max G ≤ 3.0**. Ten specialized agents build it in parallel under frozen JSON contracts and a single-writer ownership rule.

---

## 🎯 Neden?

Geleneksel döngüde uçak tasarlanır, sonra otopilot "uydurulur". Sınırda biri diğerini bozar: kuyruğu büyütürsün, atalet değişir, eski kontrolcü hantal kalır. **evo_plane bunu bir döngüye çevirir** — havacılık literatüründeki *Control Co-Design (CCD)* fikrinin, açık kaynak araçlarla ve 5 çekirdekte gece koşularıyla çalışan, kanıt üreten bir uygulaması.

**Nihai hedef:** milyonlarca ekstrem senaryodan sağ çıkmış, *kanıtlı* bir **jet + otopilot çifti** — kaza oranı ~0, 40 kt yan rüzgârda ve MTOW+%20 yükte jilet gibi iniş.

## ⚙️ Nasıl Çalışır?

```
   [ NESİL N: GÖVDE (AeroSandbox) ]        ← gradyan tabanlı, sabit limit kutusu
   kanat · kuyruk · iniş takımı · sweep · CG · kontrol yüzeyleri
                         │   JSBSim XML
                         ▼
   [ SENARYO HAVUZU — grid köşeleri + Monte Carlo ]
   tam görev profili · 0–40 kt + gust + shear · MTOW+%20 · 4 arıza türü
                         │
                         ▼
   [ TIER-1 · ~1M koşu · JSBSim + PX4 İKİZİ ]   ← şampiyon yasaların hızlı Python replikası
                         │   sınırda kalanlar + örneklem
                         ▼
   [ TIER-2 · 30–50k koşu · GERÇEK PX4 SITL ]   ← 2–3 eşzamanlı süreç (16 GB)
                         │   en kötü %X
                         ▼
   [ KÖK NEDEN ANALİZİ ]
   ├─ fiziksel → AeroSandbox gövdeyi yeniden optimize eder ──┐
   └─ kontrol  → PX4 kazanç + yapı evrilir ──────────────────┤
                         ▼                                    │
   [ SNAPSHOT ] ───────────────────  NESİL N+1 ◄──────────────┘
```

| Sayı | Değer | Neden önemli |
|------|-------|--------------|
| 🔬 Tier-1 | ~1.000.000 koşu/nesil | Grid köşeleri + MC ile uç-durum kapsaması |
| ✅ Tier-2 | 30–50.000 koşu/nesil | Gerçek PX4 ile kanıt |
| 🎯 Hedef | %99 görev başarısı, max G ≤ 3.0 | Plan §2 karar 16 |
| ⏱️ Nesil | ölçüldü: 0,44 uçuş/sn (5 işçi) → gece ~16k koşu · Tier-1 hedefi revize: 15–30k/nesil ([kalibrasyon](plan.md)) | Gerçek uçuş 8,96 sn (760 sn sim) |
| 💾 Depolama | ~50–100 MB / 20 nesil | Snapshot-only politika |
| 🧠 Otopilot havuzu | PID · LQR · MPC(CasADi) · uyarlamalı | Plan §2 karar 10 |

## 🖼️ Galeri

<details open>
<summary><b>Kavram görselleri ve video</b> (Gemini ile üretilmiştir)</summary>

<br>

**1 · Nesil Evrimi** — Rüzgâr tünelinde üç nesil yan yana: kirli CFD haritalı trainer, temiz F-16 sınıfı avcı ve akış çizgileriyle yıkanan flying-wing. Ekrandaki hologramlar sistemin nesil başına ürettiği tasarım yüzeyi, kazanç eğrileri ve yakınsama grafiklerini temsil eder.

![Nesil Evrimi](assets/evolution_generations.jpeg)

**2 · Gövde Taraması (AeroSandbox)** — Lazer tarama düzlemi gövdeyi geçerken: akış çizgileri, yüzey basınç ısı haritası ve sağdaki holografik CFD panoları. AeroSandbox'ın her nesilde yaptığı işin kavramsal karşılığı — geometriyi yeniden-parametreleştirip gradyanlarla optimize etmek.

![CFD Taraması](assets/cfd_scanning.jpeg)

**3 · Kavram Videosu**

<video src="assets/evolution_concept.mp4" controls muted width="720"></video>

*Video oynatılmazsa: [assets/evolution_concept.mp4](assets/evolution_concept.mp4)*

</details>

<details>
<summary><b>Oynatıcıdan gerçek çıktı neye benzeyecek?</b> (Faz 5'te)</summary>

Timelapse oynatıcısı (`timelapse/`) her nesil için diske yazılan 4 dosyalık paketi (`aircraft_mesh.json`, `autopilot_graph.mmd`, `champion_flight.parquet`, `metrics.json`) tek sayfalık HTML'de 4 senkron panelde birleştirir:

1. **3D tel kafes morfoloji** — nesiller boyu kanat/kuyruk/sweep evrimi (ghost overlay)
2. **Otopilot mimari evrimi** — Mermaid blok şeması: yeni dallar, değişen kazançlar
3. **Şampiyon iniş karşılaştırması** — aynı 35 kt senaryosunda Gen 0 pistten çıkar → Gen N merkez çizgisi
4. **Performans eğrileri** — başarı % tırmanışı, max G düşüşü, slider + Oynat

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
```

## 🎯 Gradyanlı Evrim Turu

Faz 3'te gövde evrimi **gerçek gradyanla** yön buluyor: `run-gen0 --evolve` (ve `run-gens` zinciri) kanat hedefini (`wing.area`) taşıyan her evrim turunda A2 çekirdeği [`airframe/optimizer.py`](airframe/optimizer.py) içindeki `optimize_wing`'i koşar — RCA'nın kanat hedefi artık kör ±%2 küçük adımı değil, **VLM-in-the-loop projeksiyonlu gradyan döngüsünün** (AeroSandbox + CasADi/ipopt adım alt-problemi, sabit limit kutusu + CL_α bant kısıtı, Armijo line search) ürettiği geometridir. Sonuç `apply_optimized` ile sabit limit kutusu onayıyla tanıma yazılır.

```bash
python -m orchestrator.cli run-gen0 --evolve --count 3 --seed 43   # gradyan varsayılan AÇIK
```

Turun kanıtları:

- **`gradient_optimizer` fark bloğu** (`evolution_diff.json`): iterasyon sayısı, çıkış gerekçesi, J iyileşme yüzdesi, süre, VLM çağrı sayısı, `wingspan_m`/`wing_area_m2` deltaları, clamp raporu (optimizer başlangıcı + son kutu onayı) ve dürüst köşe notu.
- **`gen_evolved.gradient`** olay alanı ve CLI `Gradyan bacağı` satırı; `run-gens` zincir kayıtlarında `gradient_wall_s` (`+grad` soneki) ile nesil başına süre etkisi ayrıca ölçülür.
- **Dürüst köşe notu:** yalın kanat modeli kütle modeline henüz bağlanmadığı için hedef fonksiyon J kutu içinde (açıklık, alan) artış yönünde eğimlidir — gerçek koşumda çözüm kutunun üst köşesine (≈13.999 m / ≈39.999 m²) yaklaşır. Bu ilk sorunun bilinen sınırıdır; yapısal ağırlık cezası Faz 3'ün devamında optimumu iç bölgeye çekecek (modül docstring'inde aynı not).
- **Güvenli düşüş:** optimizer patlarsa (casadi/ipopt sorunları) Türkçe `gen_gradient_fallback` olayı yazılır ve tur eski küçük-adım yoluyla sürer — gerileme yok. Aerosandbox/casadi kurulu değilse (`[sim]` extra'sı olmadan, CI ortamı) düşüş sessizdir ve nedeni diff bloğunda raporlanır.
- **Süre etkisi (ölçümlü):** sıcak süreçte nesil başına ~0.6–1 sn (ölçüm: 8 iterasyonda 0.59 sn); ilk tur aerosandbox/casadi import maliyetini süreç başına bir kez öder (~20–25 sn). `use_gradient=False` vererek bugünkü küçük-adım davranışına birebir dönebilirsiniz.

## 🛬 flare/temas nz — sert iniş düzeltmesi (Gen-0 baseline)

Gen-0 baseline'inın INIS bacağının son 15 saniyesi üç mekanizmanın bileşkesinde **temas anında 4.2–6.5 g'lik takım nz sivrilmesi** üretiyor ve her koşuyu `hard_landing`'e gönderiyordu (3 senaryonun 3'ü failure). Kök neden üç katmanlıydı ve üçü de düzeltildi:

1. **Doymuş dalış + gecikmiş toparlanma:** 1500 ft'lik INIS dalışı pitch clamp'i `th_lo=-0.12` rad'ta doyar; kıskacın bıraktığı yükseklikten itibaren doğal toparlanma, sürek/akort gecikmesi yüzünden geç kalır ve uçak **burun-aşağı (−2.3°…−3.4°) ve 2.3–3.4 m/s batışla** takıma girer. Takım yükü batışla hızla ölçeklenir (ölçüm: 0.62 m/s → 1.57 g; 2.4–3.2 m/s → 3.8–6.5 g, yaklaşma 206–227 kt bandında).
2. **Karşı-sönümlü sönümleme işareti:** Bu F16 FCS'inde **pozitif elevator komutu burun AŞAĞI** döndürür (`f16.xml` Cm tablosu: pos-rad +0.436 → Cm −0.18; açık-çevrim probu: e=−0.3 → theta yükselir). Baz yasadaki `−kd·q` bu işarette **anti-damping**'tir: burun düşerken burunu daha çok aşağı iter; son 13 ft'te burun-yukarı hedefe karşın theta −1°→−3.4°'e düştü (e_cmd'in kd payı toplamı ters yöne çeviriyordu). Düzeltme `+kd·q` — ama **yalnızca flare/temas penceresinde**: go-around acil çekilişi eski işaretle akort edildiği için genel davranış bit-identical kalır (m7-000003 gerileme denemesiyle doğrulandı).
3. **Temas sonrası hdot geri beslemesi:** İlk temastan sonra `−hdot` payı sekme (porpoise) döngüsünü besler — geri sekme tırmanışlarında burun-aşağı komut üretir ve ikinci/üçüncü temasta 14–15 g zirveler görülür. Düzeltme: temasta hdot geri beslemesi kapanır, hedef önce temas anındaki değerine **kilitlenir** (`TD_DEROT_DELAY_S=0.8`), sonra 0'a yumuşak süreklenir (`TD_SLEW`).

Yeni flare yasası (yalnızca faz-5, go-around hariç, **AGL + batış kapılı**): 45 ft altında ve batış > 2.2 m/s iken **batış-servosu** devreye girer — oransal burun-yukarı (`FLARE_HDOT_GAIN·(−hdot)`) + yavaş integral (batışı `FLARE_SINK_TARGET_FPS=3.0` ft/s ≈ 0.91 m/s hedefine kilitler; P-only döngünün ~1.8° trim droop'unu ezer). Kapı **kilitlidir** (latch): bir kez açılınca temasa dek açık — adım-başı kapı, servonun batışı eşiğin altına indirdiği son adımlarda eski dalış yasasını geri getirip temasi bozuyordu. Hedef sıfırdan büyüktür (takım yüksekliğinde hover yok; 5.6 ft temas-algılama eşiği ancak gerçek batışta geçilir) ve flare penceresinde pitch kazancı `FLARE_KP=4.5`'e yükselir (baz 2.2'de hedef-gerçek droop'u teması 1.6+ m/s'e sokuyordu).

**Önce/sonra nz eğrisi** (m42-000000, temas ±0.6 sn, 120 Hz):

```
nz (g)   ÖNCE: burun-aşağı 3.2 m/s temas → 6.5 g çekiç + sekmeler 14-15 g
  6.5 ┤              ║
  4   ┤           ╔══╝╔═╗
  2   ┤  ╔════════╝   ╚═╩═╗     ╔═╗        ( PIO: her sekme yeni çekiç )
  1   ┤══╝                ╚═════╝ ╚═════
 -2   ┼────┬────┬────┬────┬────┬────┬───→ t (temas t=0)
        -0.6      temas      +0.6  sn

nz (g)   SONRA: flare 45 ft → 0.6 m/s temas → tek yumuşak yük tepesi
 1.7 ┤                   ╔╗
 1.0 ┤═══════════════════╝ ╚══════════════════════════ ( sekme yok )
     ┼────┬────┬────┬────┬────┬────┬───→ t (temas t=0)
        -0.6      temas      +0.6  sn
```

**Ölçülmüş önce/sonra tablosu** (telemetri, temas ±0.5 sn pencere tepe |nz|):

| Senaryo | ÖNCE batış | ÖNCE theta | ÖNCE tepe nz | ÖNCE sonuç | SONRA batış | SONRA theta | SONRA tepe nz | SONRA sonuç |
|---------|-----------|------------|--------------|------------|-------------|-------------|---------------|-------------|
| m42-000000 | 3.24 m/s | −2.32° | 6.45 g | hard_landing | 0.64 m/s | −0.14° | 1.73 g | full_success |
| m42-000001 | 2.88 m/s | −2.76° | 4.16 g | hard_landing | 0.63 m/s | −0.10° | 1.60 g | full_success |
| m42-000002 | 2.27 m/s | −2.84° | 4.90 g | hard_landing | 0.65 m/s | −0.03° | 1.60 g | full_success |
| m7-000000 | 3.24 m/s | −2.48° | 6.45 g | hard_landing | 0.64 m/s | −0.14° | 1.73 g | full_success |
| m7-000004 | 2.41 m/s | +2.17° | 3.81 g | hard_landing | 0.56 m/s | −0.50° | 1.63 g | full_success |
| m7-000006 | 2.70 m/s | −2.99° | 5.18 g | hard_landing | 0.53 m/s | −0.23° | 1.35 g | full_success |
| m7-000009 | 1.02 m/s | −1.93° | 2.35 g | full_success | 0.79 m/s | −0.23° | 1.80 g | full_success |
| m7-000010 | 1.28 m/s | −2.31° | 1.68 g | full_success | 0.70 m/s | −0.42° | 1.88 g | full_success |
| m7-000011 | 2.65 m/s | −3.07° | 5.75 g | hard_landing | 0.72 m/s | −0.10° | 1.73 g | full_success |

Genişletilmiş havuz (seed 7, 12 senaryo): önce **2 full / 4 partial / 6 failure** → sonra **8 full / 3 partial / 1 failure**. Kalan tek failure m7-000003'ün 10.61 m/s'lik go-around dalış çakışmasıdır — önce ve sonra birebir aynı (kasıtlı olarak dokunulmadı; bakınız "DİKKAT (kapsam)"). Doğrulama: `pytest` 226/226, `ruff` temiz, aynı tohumla iki bağımsız koşum özetleri birebir aynı (belirleyicilik korunur).

### Varyant-adaptif flare + yetki devri (W3-C)

Zincir 3'ün teşhisi iki katmanlıydı: (1) **gerçek modda ikiz, tabanın flare komutlarını eziyordu** — flare penceresinde tabanın filtreli elevator + rölanti gazı ikiz yazımından sonra kanala yeniden yazılır (GA devri emsali); yatay kanal/süruptör ikizde kalır. (2) **Dar-niyet kapı** (>2,2 m/s) yumuşak gelen varyantları kapsamıyordu → kapı AGl-birincil: pencere girişi eşiksiz tek-atımlık flare, balloon/dik girişte `FLARE_REARM_SINK_MS=2.2` ile yeniden silahlanma (latch chatter korumasıyla). Şema v1.1.0 tüketimi bağlandı: `onset_phase: descent` gerçek faz olarak enjekte edilir, `payload.margin_kg` doğrulama olarak kütle hattına girer (marj üreticide türetilir; naif eklemeye karşı çift-sayım ölçülerek reddedildi).

m44 gerçek-mod üçlüsü: önce 3× hard_landing (1,97–2,10 m/s) → sonra **1 full_success (0,427 m/s) + 2 partial_success, hard_landing sıfır, nz ≤ 1,59 g**. Kalıntı (dürüst): iki kısmi sonuçta ikiz 204–216 kt hız yasasıyla gelip 5,6 ft eşiğinde takımı sıktöriyor (temas yok, failure yok) — kalıcı çözüm ikizin hız yasası (A5 sahası), burada bilinçli kapsam dışı. Taban regresyonu: m42 üçlüsü `--smoke-gen` 3/3 full_success (0,61–0,63 m/s) — değişiklik-öncesi koşumla `fc` içerik özdeş.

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

## 📄 Lisans

[MIT](LICENSE) — üçüncü taraf bileşenler kendi lisanslarına tabidir ([bildirimler](THIRD_PARTY_NOTICES.md)).

---

<div align="center">

*evo_plane — uçak tasarımı değil, evrim.* 🛩️

</div>
