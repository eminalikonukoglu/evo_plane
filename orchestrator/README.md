# orchestrator — A1 Orkestratör Modülü

> plan.md referansları: **§3** (hesap/izleme ayrık), **§4** (nesil döngüsü), **§14** (10-agent mimarisi, A1 sahipliği).

## Rol

A1 (Orkestratör), Self-Evolving UAV projemin nesil döngüsünü yönetir: durum
makinesi, yapılandırma, CLI, gen dizin yönetimi ve agent dağıtımı. Bu modül
hesaplama yapmaz (plan.md §3); Tier-1/Tier-2 koşumları A4/A6'dadır, orkestratör
yalnızca akışı ilerletir ve her faz geçişinde `gen_state.json` dosyasını yazar.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `config.py` | `OrchestratorConfig` — eşikler + `load`/`save`/`validate` |
| `state.py` | `GenState` — faz makinesi (`idle → … → done`) + JSON kalıcılık |
| `cli.py` | `status` ve `run` alt komutları |

## Komutlar (depo kökünden)

```bash
# Durum özeti: gen_state.json yoksa "Henüz koşum yok (Gen 0 bekleniyor)"
python -m orchestrator.cli status

# Nesil döngüsünü başlat (Faz 0'da stub; Faz 1'de etkinleşir)
python -m orchestrator.cli run --config config.json --gens 20
```

`run` çıktı kodları: `0` başarı, `2` bilinen hata (eksik/bozuk config,
doğrulama ihlali, uygulanmamış koşum).

## Faz Makinesi (plan.md §4)

`idle → designing → scenario_pool → tier1 → tier2 → rca → snapshot → done`

Geriye dönük geçiş `ValueError` üretir; tanımsız faz adı da reddedilir.

## Sahiplik (plan.md §14.2, §14.4)

- Yazma hakkı: **yalnızca A1**, yalnızca `orchestrator/` klasöründe.
- Üretilen: `gen_state.json` (gen kök dizininde).
- Tüketilen: `config.json` (okur), tüm sözleşmeler yalnızca okuma amaçlı.
- Diğer agent'lar (A2-A10) bu klasöre yazamaz; `config.json` şemasına
  değişiklik ancak A1 onayıyla yapılır.

## Örnek `config.json`

```json
{
  "root": ".",
  "generations": 20,
  "tier1_scenarios": 1000000,
  "tier2_validations": 30000,
  "tier2_sample_seed": 42,
  "max_processes": 5,
  "tier2_max_concurrent": 3,
  "plateau_window": 3,
  "plateau_threshold_pct": 0.05,
  "target_success_rate": 0.99,
  "target_max_g": 3.0,
  "wind_max_kt": 40,
  "overload_pct": 20
}
```

Bilinmeyen anahtarlar hata vermez; `extra` sözlüğüne alınır (ileri uyumluluk).
Kısıtlar: `tier2_validations <= tier1_scenarios`, oranlar 0-1 aralığında,
`wind_max_kt > 0`, `overload_pct >= 0` (tam liste: `OrchestratorConfig.validate`).

## Kısıtlar

- Python 3.11+, yalnızca standart kütüphane; dış bağımlılık yok.
- Satır uzunluğu ≤ 100 (ruff); tam tip ipuçları + Türkçe docstring'ler.
