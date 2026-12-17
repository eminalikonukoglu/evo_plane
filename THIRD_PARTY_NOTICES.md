# Üçüncü Taraf Bildirimleri (Third-Party Notices)

Bu depodaki kod MIT lisanslıdır. Aşağıdaki açık kaynak projelerden yararlanılır;
lisanslar ve telif hakları ilgili projelere aittir.

## Çekirdek Araç Zinciri

| Proje | Kaynak | Lisans | evo_plane'deki Rolü |
|-------|--------|--------|---------------------|
| JSBSim | [JSBSim-Team/jsbsim](https://github.com/JSBSim-Team/jsbsim) | LGPL-2.1 | Fizik motoru; Tier-1/Tier-2 uçuş simülasyonu (A4/A6) |
| AeroSandbox | [peterdsharpe/AeroSandbox](https://github.com/peterdsharpe/AeroSandbox) | MIT | Gövde parametrik modelleme + gradyan optimizasyonu (A2) |
| PX4 Autopilot | [PX4/PX4-Autopilot](https://github.com/PX4/PX4-Autopilot) | BSD-3-Clause | Gerçek otopilot platformu ve SITL (A6) |
| px4-jsbsim-bridge | [Jaeyoung-Lim/px4-jsbsim-bridge](https://github.com/Jaeyoung-Lim/px4-jsbsim-bridge) (fork: [Auterion/px4-jsbsim-bridge](https://github.com/Auterion/px4-jsbsim-bridge)) | BSD-3-Clause | PX4 ↔ JSBSim SITL köprüsü |
| CasADi | [casadi/casadi](https://github.com/casadi/casadi) | LGPL-2.1 | MPC / uyarlamalı otopilot adaylarının optimizasyon altyapısı (A5) |

## Veri ve Görselleştirme

| Proje | Kaynak | Lisans | Rolü |
|-------|--------|--------|------|
| Apache Arrow (pyarrow) | [apache/arrow](https://github.com/apache/arrow) | Apache-2.0 | Telemetri ve snapshot parquet serileştirme (A4/A6/A8) |
| Plotly | [plotly/plotly.py](https://github.com/plotly/plotly.py) | MIT | Timelapse 3D panolar ve grafikler (A9) |
| Mermaid | [mermaid-js/mermaid](https://github.com/mermaid-js/mermaid) | MIT | Otopilot mimari şemaları (`autopilot_graph.mmd`, A8) |

## Geliştirme Araçları

| Proje | Kaynak | Lisans |
|-------|--------|--------|
| ruff | [astral-sh/ruff](https://github.com/astral-sh/ruff) | MIT |
| pytest | [pytest-dev/pytest](https://github.com/pytest-dev/pytest) | MIT |
| jsonschema | [python-jsonschema/jsonschema](https://github.com/python-jsonschema/jsonschema) | MIT |

## Not

- LGPL lisanslı bileşenler (JSBSim, CasADi) yalnızca **bağlanarak** (linking/library) kullanılır; kaynak kodu bu repoya kopyalanmaz.
- Burada listelenmeyen transitif bağımlılıklar ilgili paketlerin kendi lisanslarına tabidir.
