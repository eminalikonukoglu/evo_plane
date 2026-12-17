# evo_plane — Self-Evolving UAV Eş-Tasarım Motoru

![CI](https://github.com/eminalikonukoglu/evo_plane/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

**Kapalı Döngü Eş-Tasarım (Closed-Loop Co-Design) Motoru:** Her nesilde hem uçağın aerodinamik gövdesini (AeroSandbox) hem de otopilot kontrol yasalarını (gerçek PX4 SITL) birlikte evrimleştiren, milyonlarca ekstrem senaryodan kanıt üreten sistem.

> Nihai hedef: evrim geçirmiş, **kanıtlanmış bir jet + otopilot çifti** — görev başarısı ≥ %99, max G ≤ 3.0.

## Tanıtım Videosu

<video src="assets/evolution_concept.mp4" controls muted width="720"></video>

*Video görüntülenmezse: [assets/evolution_concept.mp4](assets/evolution_concept.mp4)* — yapay zeka ile üretilmiş kavramsal görsel (Gemini).

## Nasıl Çalışır?

```
[AeroSandbox gövde optimizasyonu] → [Senaryo havuzu: grid + Monte Carlo]
        → [Tier-1: JSBSim + PX4 ikizi, ~1M koşu]
        → [Tier-2: gerçek PX4 SITL, 30–50k koşu]
        → [Kök neden analizi: fiziksel mi / kontrol mü]
        → [Snapshot kaydı] → (Nesil N+1)
```

Tüm detay: **[plan.md](plan.md)** (30 karar + 10-agent mimarisi, v0.4).

## 10 Agent

| ID | Agent | Sorumluluk | Klasör |
|----|-------|------------|--------|
| A1 | Orkestratör | Nesil döngüsü, config, durum makinesi | `orchestrator/` |
| A2 | Gövde | AeroSandbox yeniden-parametreleştirme + gradyan optimizasyonu | `airframe/` |
| A3 | Senaryo | Grid + Monte Carlo, rüzgâr/gust/shear, 4 arıza türü | `scenarios/` |
| A4 | JSBSim Koşumcu | Tier-1 toplu koşum, 5 süreç, tam görev düzeneği | `runner_jsbsim/` |
| A5 | PX4 İkizi | Şampiyon PX4 yasalarının yüksek sadakatli Python replikası | `px4_twin/` |
| A6 | PX4 SITL | WSL2 köprü, 2–3 eşzamanlı süreç, Tier-2 doğrulama | `px4_sitl/` |
| A7 | Metrik & RCA | Başarı tanımı, kök neden sınıflandırıcı, plateau dedektörü | `metrics/` |
| A8 | Snapshot & Veri | 4 dosyalık nesil paketi + manifest | `snapshots/` |
| A9 | Timelapse | Tek sayfalık HTML evrim oynatıcısı | `timelapse/` |
| A10 | QA & Entegrasyon | Sözleşme şemaları, sahiplik linti, faz kapıları | `contracts/` + `tests/` |

## Hızlı Başlangıç

```bash
git clone https://github.com/eminalikonukoglu/evo_plane.git
cd evo_plane

# Windows (PowerShell)
.\scripts\setup_dev.ps1
# veya Linux/macOS
bash scripts/setup_dev.sh

pytest -q          # sözleşme + sahiplik testleri koşar
```

Simülasyon bağımlılıkları (AeroSandbox, JSBSim, CasADi) ağır olduğu için varsayılan kurulumda **değildir**; gerektiğinde:

```bash
pip install -e ".[sim]"
```

## Repo Yapısı

```
evo_plane/
├── plan.md              # Ana plan: 30 karar, evrim döngüsü, yol haritası
├── contracts/           # Donmuş sözleşme şemaları (JSON Schema) + örnekler + OWNERSHIP.toml
├── orchestrator/        # A1 … timelapse/   # A9 — agent modülleri
├── tests/               # A10: sözleşme + sahiplik testleri
├── docs/                # Mimari dokümantasyon
├── artifacts/           # Koşum çıktıları (gitignored, yeniden üretilir)
├── evolution_snapshots/ # Nesil snapshot paketleri (gitignored)
└── scripts/             # Geliştirme kurulum betikleri
```

## Kurallar (Kısa)

1. **Tek yazar:** Her klasörün tek sahibi agent var; diğerleri sadece okur. Tablo: [`contracts/OWNERSHIP.toml`](contracts/OWNERSHIP.toml)
2. **Sözleşmeler donuktur:** `contracts/` değişikliği = sürüm artışı + orkestratör onayı.
3. **PR + QA kapısı:** Her agent kendi dalında çalışır (`agent/a1-orkestrator` … `agent/a10-qa`); main'e merge ancak A10 testlerini geçen PR ile.
4. **Conventional Commits** kullanılır (`feat:`, `fix:`, `chore:` …). Detay: [CONTRIBUTING.md](CONTRIBUTING.md)

## Yol Haritası

| Faz | İçerik | Durum |
|-----|--------|-------|
| 0 | İskelet + sözleşmeler + jet modeli seçimi | 🟡 İskelet ✅ · jet taraması açık |
| 1 | Gen 0 taban çizgisi + hız kalibrasyonu | ⏳ |
| 2 | Kök neden analiz + snapshot | ⏳ |
| 3 | Gövde evrim döngüsü | ⏳ |
| 4 | Otopilot evrimi (PX4 yarışı) | ⏳ |
| 5 | 3 nesillik prototip + timelapse | ⏳ |
| 6 | Tam ölçek (~1M + 30–50k), gece koşuları | ⏳ |

## Teşekkürler — Faydalanılan Açık Kaynak Projeler

| Proje | Lisans | Rolü |
|-------|--------|------|
| [JSBSim](https://github.com/JSBSim-Team/jsbsim) | LGPL-2.1 | Fizik motoru (Tier-1/Tier-2 uçuş simülasyonu) |
| [AeroSandbox](https://github.com/peterdsharpe/AeroSandbox) | MIT | Gövde tasarımı ve gradyan optimizasyonu |
| [PX4 Autopilot](https://github.com/PX4/PX4-Autopilot) | BSD-3-Clause | Gerçek otopilot platformu, SITL |
| [px4-jsbsim-bridge](https://github.com/Jaeyoung-Lim/px4-jsbsim-bridge) | BSD-3-Clause | PX4 ↔ JSBSim SITL köprüsü |
| [CasADi](https://github.com/casadi/casadi) | LGPL-2.1 | MPC/uyarlamalı otopilot altyapısı |
| [Apache Arrow](https://github.com/apache/arrow) | Apache-2.0 | Telemetri/snapshot parquet |
| [Plotly](https://github.com/plotly/plotly.py) | MIT | Timelapse 3D görselleştirme |
| [Mermaid](https://github.com/mermaid-js/mermaid) | MIT | Otopilot mimari şemaları |

Detaylı bildirim: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## Lisans

[MIT](LICENSE)
