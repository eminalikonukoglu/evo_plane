# metrics — A7 Metrik & Kök Neden

Başarı tanımı motoru, kural tabanlı kök neden (RCA) sınıflandırıcısı ve
plateau dedektörü. A4 (JSBSim Koşumcu) ve A6'nın (PX4 SITL) ürettiği
`flight_summary` kayıtlarını, `contracts/schemas/metrics.schema.json`
sözleşmesine uygun nesil metriklerine çevirir.

- **Plan referansları:** plan.md §14.1 A7 satırı; başarı ölçümü §6;
  kararlar §2 #8 (başarısızlık tanımı), #9 (go-around = yarı başarı),
  #16 (başarı hedefi), #17 (plateau/durma kriteri).
- **Üretir:** `metrics` sözlüğü (`metrics.json`), `rca` etiketleri
  (`rca_report.json` girdisi), `plateau` karar kaydı (`plateau_flag.json`
  girdisi) — tüketici A1 (Orkestratör), A2 (Gövde), A5 (PX4 İkizi),
  A8 (Snapshot & Veri).
- **Tüketir:** `flight_summary` kayıtları (A4 Tier-1 / A6 Tier-2);
  opsiyonel senaryo araması `scenario_id → scenario`
  (`scenario.schema.json`, A3 üretimi).
- **Sahiplik:** `a7 = ["metrics/*"]` (`contracts/OWNERSHIP.toml`,
  plan.md §14.2). Bu klasöre yalnızca A7 yazar.
- **Kurallar:** Python 3.11+, yalnız stdlib; satır uzunluğu ≤ 100 (ruff);
  tüm fonksiyonlar stateless.

## Genel API

Paket kökü isimleri PEP 562 ile tembel dışa aktarır (`scenarios/` deseni);
gerçek tanımlar `metrics.engine` içindedir.

| İsim | İmza özeti | Amaç |
|---|---|---|
| `evaluate` | `(summaries, generation, *, history=None, scenarios=None)` | Uçuş özetlerinden `metrics` sözlüğü |
| `classify_root_cause` | `(summaries, scenarios=None)` | Fiziksel/kontrol RCA etiketleri |
| `detect_plateau` | `(history, window=3, threshold_pct=0.05)` | Plateau karar kaydı |
| `MetricsEngine` | `dataclass(window, threshold_pct)` | Yukarıdakileri saran çağrı yüzeyi |
| `OUTCOMES`, `FAILURE_REASONS` | sabitler | `flight_summary` enum'larının ayna kopyası |
| `PLATEAU_WINDOW`, `PLATEAU_THRESHOLD_PCT`, `CROSSWIND_RULE_KT` | sabitler | Varsayılan eşikler |
| `RCA_*` | sabitler | Etiket dizgilerinin tek kaynağı |

## Metrik tanımları (plan.md §6)

`n = len(summaries)`; boş liste `ValueError("Değerlendirilecek uçuş özeti
yok")` verir.

| Metrik | Tanım | Hedef |
|---|---|---|
| `full_success_rate` | `outcome == "full_success"` sayısı / n | ≥ 0.99 (karar 16) |
| `partial_success_rate` | `outcome == "partial_success"` sayısı / n; go-around dahil, ayrı sayaç (karar 9) | raporlama |
| `crash_rate` | `outcome == "failure"` **ve** `"crash" ∈ failure_reasons` sayısı / n | ~0 |
| `max_g_p99` | `max_g` değerlerinin sıralı listede `ceil(0.99·(n−1))` indeksli yüzde değeri; sayısal değer yoksa 0.0 | ≤ 3.0 (karar 16) |
| `tailstrike_rate` | `tailstrike is True` oranı (opsiyonel alan; eksikse sayılmaz) | izleme |
| `plateau` | Aşağıdaki plateau kuralı; `history` verilmezse nötr dolgu: `{"detected": false, "window_generations": 3, "improvement_pct": 0.0}` (şema zorunlu alanı) | karar 17 |
| `rca` | `classify_root_cause(summaries, scenarios)` çıktısı | A2/A5 yönlendirme |
| `wind_limit_kt` | Bu aşamada hesaplanamıyor → **anahtar hiç konmaz** (opsiyonel şema alanı) | Faz 2+ |

Girdi sağlığı: `outcome` şema enum'u dışında bir değer içeriyorsa
`ValueError` fırlatılır (sessiz yanlış oran üretmemek için); sözlük olmayan
özet kayıtları da reddedilir.

## RCA kural tablosu (heuristic, şeffaf)

Her uçuş özeti ayrı ayrı değerlendirilir; etiketler toplanır,
tekilleştirilir ve alfabetik sıralanır. Çift etiketleme normaldir (bir
uçuş hem fiziksel hem kontrol etiketi alabilir). Etiket yoksa boş listeler
döner: `{"physical": [], "control": []}`. `scenarios` araması verilmezse
arama gerektiren kurallar (1, 2, 5) atlanır — bilinmeyen için varsayım
YOKTUR.

| # | Kategori | Etiket | Koşul |
|---|---|---|---|
| 1 | physical | `rudder_saturation_crosswind` | Arama VERİLMİŞ ve `wind.speed_kt >= 25` (knot) ve `failure_reasons` içinde `runway_exit` |
| 2 | physical | `tailstrike_high_weight` | Arama VERİLMİŞ ve kayıtta `mass_kg` **ve** `mtow` alanları var ve `mass_kg >= mtow` ve `tailstrike == true`. Not: `mtow` scenario şemasında yoktur; arama kaydında opsiyonel ek alan beklenir (Faz 2'de `aircraft_def` MTOW'u bağlanacak). `13000` gibi sabit varsayım **yoktur**. |
| 3 | physical | `wind_shear_energy_mgmt` | `failure_reasons` içinde `hard_landing` ve arama VERİLMİŞ ve `wind.shear.enabled == true` |
| 3′ | control | `late_flare` | `hard_landing` var ve kural 3 ateşlemedi (arama yok / shear bilgisi yok / shear kapalı) |
| 4 | control | `trajectory_tracking_weakness` | `failure_reasons` içinde `mission_target_missed` (arama gerekmez) |
| 5 | control | `engine_out_recovery_insufficient` | `outcome == "failure"` ve arama VERİLMİŞ ve `failure.type == "engine"` (arama yoksa kural atlanır) |

Fiziksel etiketler AeroSandbox gövde optimizasyonuna (A2), kontrol
etiketleri PX4 kazanç/yapı güncellemesine (A5) yönlendirilir (plan.md §4
kök neden analizi dalı).

## Plateau kuralı (plan.md §2 karar 17)

`detect_plateau(history, window=3, threshold_pct=0.05)`:

1. `history`: `generation` + `full_success_rate` alanlı, eskiden yeniye
   sıralı metrics kayıtları; sıralama sorumluluğu çağırandadır. Boş liste
   `ValueError` fırlatır.
2. Karşılaştırma için **en az `2·window`** kayıt gerekir: son `window`
   nesil ile hemen önceki `window` nesil (bitişik pencereler).
3. `improvement_pct = (max(son pencere) − max(önceki pencere)) × 100`
   (yüzde puanı). Değer `<= threshold_pct` ise `detected: true`
   (pencerede iyileşme < %0.05 → evrim durur).
4. Negatif fark (gerileme) çıktıda şema gereği (`minimum: 0`) `0.0`'a
   kırpılır; "iyileşme yok" sayıldığı için `detected` ham farkla hesaplanır
   ve gerilemede de `true` olur.
5. Yetersiz geçmişte (kayıt sayısı `< 2·window`) muhafazakâr sonuç:
   `detected: false` — evrim sürer, plateau iddia edilmez.

## Çalıştırma

```bash
python -c "import metrics"
python -m metrics.engine   # 5 uydurma uçuş özeti + 6 nesillik geçmiş demosu
```

## Faz 2 rafinasyon notları

- **RCA:** Kurallar bugün sabit eşikli heuristiklerdir (kural tablosu
  yukarıda). Faz 2'de (plan.md §11) `flight_result` telemetrisinden
  beslenen istatistik/ML tabanlı sınıflandırıcıya geçilecek; etiket
  sözlüğü sürümlenecek ve `rca_report.json`'a kanıt (tetiklenen kural,
  ölçüm değerleri) eklenecek.
- **`wind_limit_kt`:** Nesil içinde rüzgâr-aşamalı başarı eğrisinden eşik
  çıkarımı planlandı; senaryo başına yeterli koşum bandı oluşunca devreye
  alınacak (opsiyonel şema alanı bugün yazılmaz).
- **`max_g_p99`:** Şu an uçuş düzeyi `max_g` üzerinden; Faz 2'de telemetri
  örneklem düzeyinde p99'a geçilebilir (şu anki tanım sözleşmeyle uyumlu).
- **Plateau:** Bitişik iki pencere karşılaştırması kullanılır; yumuşatılmış
  (EMA) ve çok-pencereli varyantlar Faz 6'da (tam ölçek gece koşuları)
  değerlendirilecek.
