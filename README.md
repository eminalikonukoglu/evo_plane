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
> **Status (v0.9.1):** the Tier-1 loop runs end to end, but improvement across generations has not been demonstrated yet (no design changes were applied in the recorded v0.9.1 chain). Tier-2 has booted JSBSim and PX4 together, but batch validation is not implemented yet. Simulation only, no real hardware.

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

| Ölçülen sonuç | Önce | Sonra |
|---------------|------|-------|
| Kanat optimizasyonu (yapısal cezalı), sürükleme hedefi J | 0,0605 | **0,0343** (−%43,3) |
| Kanat açıklığı | 9,96 m | 14,00 m (izin verilen üst sınır) |
| 3 g sınırını aşan inişler (9 senaryo) | 7 | **0** |

> **Nesiller arası gelişim henüz kanıtlanmadı.** v0.9.1 zincirinde (`run-gens --n 5 --seed 43`) tam başarı %33, %33, %33, %100, %67 ölçüldü. Ancak bu koşuda dört evrim turunun hiçbirinde gövde ya da otopilot değişikliği uygulanmadı; her nesil 3 farklı senaryo uçtu. Aradaki fark senaryolardan gelir, evrimden değil.

| Bileşen | Durum |
|---------|-------|
| Tier-1 döngüsü (JSBSim + PX4 ikizi), RCA, snapshot, timelapse | ✅ çalışıyor |
| Gradyan tabanlı kanat optimizasyonu | ✅ çalışıyor |
| Tier-2: JSBSim ↔ PX4 SITL bağlantısı | 🔄 ilk çift-sim açılışı yapıldı |
| Tier-2: toplu doğrulama koşuları | ⏳ henüz uygulanmadı |
| LQR / MPC / uyarlamalı otopilot yarışı | ⏳ Faz 4 |

**Mühendislik notları:** [Gradyanlı evrim turu](docs/engineering/gradient_evolution.md) · [Flare ve temas düzeltmesi](docs/engineering/flare_touchdown.md) · [Jet modeli taraması](docs/jet_model_scan.md)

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
