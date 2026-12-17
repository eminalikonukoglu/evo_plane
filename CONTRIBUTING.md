# Katkı Kılavuzu (Agent Workflow)

Bu repodaki geliştirme **10 paralel agent** tarafından yürütülür. Kurallar `plan.md §14`'te tanımlıdır; özet:

## Tek Yazar Kuralı
Her klasörün **tek sahibi** vardır: [`contracts/OWNERSHIP.toml`](contracts/OWNERSHIP.toml). Başka bir agent'ın klasörüne yazmak sözleşme ihlalidir; `tests/test_ownership.py` bunu doğrular.

## Dal Yapısı
| Agent | Branch |
|-------|--------|
| A1 Orkestratör | `agent/a1-orkestrator` |
| A2 Gövde | `agent/a2-govde` |
| A3 Senaryo | `agent/a3-senaryo` |
| A4 JSBSim Koşumcu | `agent/a4-jsbsim` |
| A5 PX4 İkizi | `agent/a5-px4-ikizi` |
| A6 PX4 SITL | `agent/a6-px4-sitl` |
| A7 Metrik & RCA | `agent/a7-metrik-rca` |
| A8 Snapshot | `agent/a8-snapshot` |
| A9 Timelapse | `agent/a9-timelapse` |
| A10 QA | `agent/a10-qa` |

## Merge (QA Kapısı)
1. `pytest -q` ve `ruff check .` yerelde yeşil olmalı.
2. PR açılır; **A10 (QA)** onayı olmadan main'e merge olmaz.
3. Sözleşme değişikliği (`contracts/`) = sürüm artışı + A1 onayı + tüketen agentlara back-compat penceresi.

## Commit Mesajları (Conventional Commits)
```
feat(airframe): kanat optimizasyonu sürücü eklendi
fix(metrics): tailstrike eşiği çift sayımı
chore(ci): python 3.12 matrisi
```

## Geliştirme Ortamı
```bash
# Windows
.\scripts\setup_dev.ps1
# Linux/macOS
bash scripts/setup_dev.sh
```

## Stil
- Python 3.11+, tam tip ipuçları, satır limiti 100 (ruff).
- Docstring'ler Türkçe; her dosyanın başında ilgili `plan.md` bölümü referansı.
- Ağır bağımlılıklar (aerosandbox, jsbsim, casadi, plotly) **lazy import** edilir; yoksa anlaşılır hata fırlatır.
