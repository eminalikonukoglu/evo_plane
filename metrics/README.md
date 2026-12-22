# metrics — A7 Metrik & Kök Neden

Başarı tanımı motoru, kural tabanlı kök neden (RCA) sınıflandırıcısı,
plateau dedektörü ve uyarlanabilir strateji katmanı. A4 (JSBSim Koşumcu)
ve A6'nın (PX4 SITL) ürettiği `flight_summary` kayıtlarını,
`contracts/schemas/metrics.schema.json` sözleşmesine uygun nesil
metriklerine çevirir.

- **Plan referansları:** plan.md §14.1 A7 satırı; başarı ölçümü §6;
  kararlar §2 #8 (başarısızlık tanımı), #9 (go-around = yarı başarı),
  #16 (başarı hedefi), #17 (plateau/durma kriteri); uyarlanabilir strateji
  §7-§8 (hedef başarı oranı, durgunlukta adım büyüme).
- **Üretir:** `metrics` sözlüğü (`metrics.json`), `rca` etiketleri
  (`rca_report.json` girdisi), `plateau` karar kaydı (`plateau_flag.json`
  girdisi), kök neden → evrim aksiyonu önerileri (`recommend`, A2/A5
  girdisi), uyarlanmış aksiyon ağırlıkları (`adapt_actions`, A1 boost
  kararı) — tüketici A1 (Orkestratör), A2 (Gövde), A5 (PX4 İkizi),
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
| `recommend` | `(evidence) -> list[EvolutionAction]` | Kök neden kanıtından ağırlığa göre sıralı evrim aksiyonları |
| `explain` | `(actions) -> str` | Aksiyon listesinin insan-okur Türkçe özeti (A1 rapor formatı) |
| `EvolutionAction` | frozen dataclass | Tek aksiyon: tür, hedef parametre, yön, ağırlık, gerekçe, kaynak |
| `ActionType`, `Direction` | `StrEnum` | Aksiyon türü ve artır/azalt yönü |
| `ACTION_TABLE` | sabit tablo | RCA etiketi → 1-3 aksiyon; engine etiketleriyle birebir |
| `RCA_ALIASES` | sabit harita | Kısaltma takma adları (ör. `tailstrike` → `tailstrike_high_weight`) |
| `StrategyInput` | frozen dataclass | Uyarlama girdisi: oran geçmişi, G geçmişi, plateau durumu, güncel ağırlıklar |
| `AdaptiveActions` | frozen dataclass | Uyarlanmış aksiyonlar + `boost_factor`, `step_scale` (×1..×4), `stagnant_rounds`, `landing_dominant`, `rescale_factor`, `diversity_flips`, `notes` |
| `adapt_actions` | `(actions, StrategyInput) -> AdaptiveActions` | Durgunluk boost'u (`step_scale` adım çarpanı) + iniş önceliği eğimi (ağırlık) + deterministik yön çeşitlendirmesi (`diversity_flips`) |
| `stagnant_rounds`, `boost_factor`, `landing_mass_share` | saf fonksiyonlar | Durgun tur sayacı, boost merdiveni, iniş kütle payı |
| `next_objective_focus` | `(metrics) -> str` | İnsan-okur hedef metni: başarı oranı asıl, G ikincil (karar 16) |
| `PLATEAU_STATUS_*` | sabitler | `plateau_check` durum dizgeleriyle birebir karine |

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
| 6a | control | `flare_speed_law` | `failure_reasons` içinde `no_touchdown_float` (arama gerekmez). Reason a4 üretimidir (`runner_jsbsim/flight.py` `NEW_FAILURE_REASONS`; şema v1.2.0 enum'u — LITERAL kullanılır, import kurulmaz). |
| 6b | physical | `approach_energy_excess` | Aynı kural 6 tetiklemesi: `no_touchdown_float` → çift etiket (kontrol + fiziksel). |
| 7 | control | `lateral_energy_mgmt` | `failure_reasons` içinde `goaround_abort` (GA'ya kaçış: sapma > 200 m / enerji). |
| 8 | physical | `shear_energy_mgmt` | `failure_reasons` içinde `shear_energy_unmanaged` (600+ kt shear dalışı; kural 3'ten bağımsız — `hard_landing` şartı yoktur). |
| 9 | physical | `heavy_shear_crash` | `failure_reasons` içinde `crash`. Kayasız eşleme: a4 üretimine geçene kadar eski zincir kazaları da aynı etiketi alır; ayrım Faz 2 rafinasyonunun işidir. |

W4 genişlemesi (kurallar 6-9) plan `docs/w4_five_agent_plan.md` §2c/§3
tablosuyla pinlidir; mevcut kurallar (1-5) bayt-bayt korunmuştur (regresyon
kanıtı: `artifacts/a7_w4/regression_before.json` ↔ `regression_after.json`,
eski enum kalıplarında çıktı birebir).

Fiziksel etiketler AeroSandbox gövde optimizasyonuna (A2), kontrol
etiketleri PX4 kazanç/yapı güncellemesine (A5) yönlendirilir (plan.md §4
kök neden analizi dalı).

## Kök Neden → Aksiyon haritası (`metrics.actions`)

RCA etiketlerini plan.md §4 Adım 6'daki güncelleme hedefine çeviren statik
kural tablosu. Tanım `metrics/actions.py` içinde; etiket anahtarları
`metrics.engine` RCA sabitlerinden alınır ve içe aktarımda birebir
eşleşme doğrulanır (engine'e yeni etiket eklenirse tablo eksikliği import
anında `RuntimeError` verir).

**Yönlendirme (döngünün kalbi):** fiziksel kök neden → gövde (A2
AeroSandbox), kontrol kök neden → otopilot (A5 PX4). `MISSION_PROFILE`
görev tanımına (A3 üretir, A1 onaylar), `WEIGHT_BUDGET` kütle bütçesine
(A2/A1) gider.

**Ağırlık şeması (öncelik):** kök nedenin kendi kategorisindeki birincil
aksiyon **0.90**, destekleyici aynı-kategori aksiyon **0.60**, kategoriler
arası yardımcı aksiyon **0.40**. Hedef parametreler F-16 taban çizgisine
(`docs/jet_model_scan.md`: kanat alanı 27.9 m², açıklık 30 ft, F100-PW-229
17.8k/29k lbf) ve A2 limit kutusuna (`airframe/limit_box.py`: açıklık
8-14 m, alan 20-40 m², kuyruk hacim oranı 0.5-1.2, takım boyu 1.2-2.6 m)
işaret eder.

| Etiket | Tür | Hedef parametre | Yön | Ağırlık | Gerekçe (özet) |
|---|---|---|---|---|---|
| `engine_out_recovery_insufficient` | autopilot_structure | `engine_out.recovery_block` | artır | 0.90 | Süzülme + güvenli iniş alanı bloğu kontrol yapısına eklenir (karar 12) |
| | mission_profile | `engine_out.glide_profile` | artır | 0.60 | Motor kaybı süzülme profili görev tanımına yazılır |
| | autopilot_gain | `yaw_pid.kp` | artır | 0.40 | Asimetrik itki yaw bozulması bastırılır (crosswind etiketiyle birleşir) |
| `late_flare` | autopilot_gain | `flare_pid.kp` | artır | 0.90 | Flare pitch kazancı erken güçlenir; sert inişin kontrol kaynağı (kural 3′) |
| | autopilot_structure | `flare.trigger_altitude_m` | artır | 0.60 | Tetikleme irtifası yükseltilerek flare'e erken başlanır |
| `rudder_saturation_crosswind` | airframe_geometry | `tail.volume_ratio` | artır | 0.90 | Kuyruk hacmi limit kutusu (0.5-1.2) üst bandına büyür; 25+ kt yetkisi |
| | airframe_geometry | `rudder.area` | artır | 0.60 | Dümen yüzeyi büyütülür (karar 14: kontrol yüzeyi evrimi) |
| | autopilot_gain | `yaw_pid.kp` | artır | 0.40 | Yardımcı: doyum eşiği geç erişilir; gövde aksiyonları öncelikli |
| `tailstrike_high_weight` | airframe_geometry | `landing_gear.height` | artır | 0.90 | Takım boyu limit kutusu (1.2-2.6 m) üst bandına uzatılır |
| | airframe_geometry | `wing.area` | artır | 0.60 | 27.9 m² taban alan ağır kütlede yetersiz; 20-40 m² bandında artış |
| | weight_budget | `payload.margin_kg` | azalt | 0.40 | Kütle marjı/dağılımı (CG dahil) yeniden değerlendirilir (F-16U hattı) |
| `trajectory_tracking_weakness` | autopilot_gain | `roll_pid.kp` | artır | 0.90 | İç döngü yan kanal kazancı (kural 4) |
| | autopilot_gain | `heading_pid.kp` | artır | 0.60 | Dış döngü rota kazancı; iç-dış çifti PX4 ikiz kazanç ağacına işaret eder |
| `wind_shear_energy_mgmt` | mission_profile | `approach.speed_margin_kt` | artır | 0.90 | Yaklaşma hızına shear payı eklenir (enerji tamponu) |
| | autopilot_gain | `throttle_pid.kp` | artır | 0.60 | Gaz kanalı tepkisi hızlanır (F100 29k lbf yetki bandı) |
| | airframe_geometry | `wing.area` | artır | 0.40 | Kaldırma marjı (`tailstrike_high_weight` ile aynı hedefi paylaşır) |
| `flare_speed_law` | autopilot_gain | `fw.approach_speed_kt` | azalt | 0.90 | İkiz yaklaşma/flare hız referansı 204-216 kt → 150-165 kt hedef bandına iner (a5 kazanç yolu; kural 6) |
| | autopilot_structure | `flare.speed_law_block` | artır | 0.60 | Flare penceresine yaklaşma-hız yasası bloğu eklenir (karar 12) |
| `approach_energy_excess` | mission_profile | `profile.approach_speed` | azalt | 0.90 | Profil yaklaşma hızı düşürülür; fazladan enerji kaynakta kırpılır (a3 yolu; kural 6b) |
| | autopilot_gain | `throttle_pid.kp` | artır | 0.40 | Fazladan enerjide gaz tepkisi hızlanır (`wind_shear_energy_mgmt` ile birleşir) |
| `lateral_energy_mgmt` | autopilot_gain | `heading_pid.kp` | artır | 0.90 | GA kaçışının yanal izi dış döngü rota kazancı ile kapatılır (kural 7) |
| | autopilot_gain | `roll_pid.kp` | artır | 0.60 | İç döngü yanal kanal (`trajectory_tracking_weakness` ile birleşir) |
| `shear_energy_mgmt` | airframe_geometry | `wing.structural_margin` | artır | 0.90 | Shear dalışında kanat yapısal marjı `optimize_wing` impose_structural yoluyla artırılır (a2 yolu; kural 8) |
| | mission_profile | `profile.approach_speed` | azalt | 0.60 | Shear girişte profil hızı kırpılır (`approach_energy_excess` ile birleşir) |
| | autopilot_gain | `throttle_pid.kp` | artır | 0.40 | Aşırı hızda gaz kesme tepkisi hızlanır |
| `heavy_shear_crash` | airframe_geometry | `wing.structural_margin` | artır | 0.90 | Kazanın yapısal okuması: ağır shear yükünde kanat marjı artırılır (a2 yolu; kural 9) |
| | mission_profile | `profile.approach_speed` | azalt | 0.60 | Dalışa beslenen yaklaşma enerjisi profil sınırıyla kırpılır |
| | autopilot_gain | `throttle_pid.kp` | artır | 0.40 | Aşırı hızda gaz kesme tepkisi hızlanır |

W4 notu (plan §3 "Önem"): yeni hedeflerden `wing.structural_margin` (a2)
bu dalda canlı apply'a girer; `fw.approach_speed_kt` (a5) ve
`profile.approach_speed` (a3) uğramayan modüllerde `skipped`/`pending`
düşer — mevcut davranış, dürüst raporlanır. Zincir 5'te aksiyon sayısı ≥3
beklenir, apply edilen sayı bilinçli düşük olabilir.

**Birleştirme kuralı:** iki kök neden aynı (tür, hedef) çiftini işaret
ederse tek aksiyonda birleşir — ağırlıklar toplanır (tavan 1.0), gerekçeler
` | ` ile birleşir, `source_cause` etiketleri ` + ` ile birleşir. Aynı
hedefte çelişen yön tabloda yoktur; görülürse `ValueError` fırlatır.

**Takma adlar (`RCA_ALIASES`):** `tailstrike`, `wind_shear`/`shear`,
`crosswind`, `flare`, `tracking`, `engine_out`. Tam etiketler de kabul
edilir; **bilinmeyen etiket `ValueError`** fırlatır — sessiz boş aksiyon
listesi döngüyü yanlış iyimser yapmaz (engine'in "bilinmeyene varsayım
yok" ilkesi, `evaluate`'in bilinmeyen `outcome` davranışıyla aynı).

**Kanıt sözlüğü (`recommend(evidence)`):** `root_causes` (düz etiket
listesi) ya da `rca` (`evaluate` çıktısındaki
`{"physical": [...], "control": [...]}` kaydı; ikisi birden verilirse
birleştirilir) gerekir; `success_rate`/`full_success_rate` (0-1) opsiyonel
bağlamdır — bugün doğrulanır ama ağırlıkları değiştirmez (tablo statiktir;
Faz 2'de kanıt-temelli kalibrasyon girdisi olacaktır).

**Sözleşme notu:** `EvolutionAction` bilinçli olarak
`metrics.schema.json`'a eklenmemiştir (donmuş sözleşme; değişiklik = sürüm
artışı + A1 onayı). A7 iç yapısıdır; A1/A2/A5 `recommend`/`explain`
üzerinden okur.

### Örnek (gerçek çıktı)

```python
from metrics.actions import recommend, explain

recommend({"root_causes": ["tailstrike"], "success_rate": 0.97})
```

```json
[
  {
    "action_type": "airframe_geometry",
    "target_param": "landing_gear.height",
    "direction": "increase",
    "weight": 0.9,
    "rationale": "MTOW+%20 kütlede rotasyonda kuyruk teması: iniş takımı boyu limit kutusunun (1.2-2.6 m) üst bandına uzatılarak rotasyon sırasında kuyruğa yerden kontrol açısı kazandırılır.",
    "source_cause": "tailstrike_high_weight"
  },
  {
    "action_type": "airframe_geometry",
    "target_param": "wing.area",
    "direction": "increase",
    "weight": 0.6,
    "rationale": "27.9 m² taban kanat alanı ağır kütlede yetersiz kaldırma üretir ve rotasyonu geciktirir: limit kutusu (20-40 m²) içinde alan artışı erken rotasyon sağlar.",
    "source_cause": "tailstrike_high_weight"
  },
  {
    "action_type": "weight_budget",
    "target_param": "payload.margin_kg",
    "direction": "decrease",
    "weight": 0.4,
    "rationale": "Kütle bileşeninden katkı: MTOW+%20 bandında payload marjı ve kütle dağılımı (CG dahil) yeniden değerlendirilir; F-16U dönüşümünde (pilot -136 kg / otonomi +45 kg) tailstrike dostu yöne çekilir.",
    "source_cause": "tailstrike_high_weight"
  }
]
```

İki kök neden birlikte verildiğinde `wing.area` birleşir (0.6 + 0.4 →
tavan 1.0) ve öne çıkar:

```python
recommend({"rca": {"physical": ["tailstrike_high_weight", "wind_shear_energy_mgmt"], "control": []}})
print(explain(recommend({"root_causes": ["tailstrike_high_weight", "wind_shear_energy_mgmt"]})))
```

```text
Evrim aksiyon özeti (5 aksiyon):
 1. [GÖVDE -> A2 (AeroSandbox)] wing.area ARTIR (ağırlık 1.00) 27.9 m² taban kanat alanı ağır kütlede yetersiz kaldırma üretir ve rotasyonu geciktirir: limit kutusu (20-40 m²) içinde alan artışı erken rotasyon sağlar. | Kaldırma marjı: alan artışı aynı yaklaşımda daha düşük hıza izin verir; tailstrike_high_weight kök nedeni aynı hedefi paylaşır ve birleşir. [kaynak: tailstrike_high_weight + wind_shear_energy_mgmt]
 2. [GÖVDE -> A2 (AeroSandbox)] landing_gear.height ARTIR (ağırlık 0.90) MTOW+%20 kütlede rotasyonda kuyruk teması: iniş takımı boyu limit kutusunun (1.2-2.6 m) üst bandına uzatılarak rotasyon sırasında kuyruğa yerden kontrol açısı kazandırılır. [kaynak: tailstrike_high_weight]
 3. [GÖREV PROFİLİ -> A3/A1] approach.speed_margin_kt ARTIR (ağırlık 0.90) Shear katmanında enerji marjı: yaklaşma hızına rüzgâr kesmesi payı eklenerek ani enerji kaybına karşı hız tamponu korunur. [kaynak: wind_shear_energy_mgmt]
 4. [OTOPİLOT-KAZANÇ -> A5 (PX4)] throttle_pid.kp ARTIR (ağırlık 0.60) Gaz kanalı tepkisi hızlandırılır; ani enerji kayıplarında itki düzeltmesi gecikmeden devreye girer (F100 29k lbf yetki bandı). [kaynak: wind_shear_energy_mgmt]
 5. [KÜTLE BÜTÇESİ -> A2/A1] payload.margin_kg AZALT (ağırlık 0.40) Kütle bileşeninden katkı: MTOW+%20 bandında payload marjı ve kütle dağılımı (CG dahil) yeniden değerlendirilir; F-16U dönüşümünde (pilot -136 kg / otonomi +45 kg) tailstrike dostu yöne çekilir. [kaynak: tailstrike_high_weight]
```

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

## Uyarlanabilir Strateji (`metrics.strategy`)

**Bulgudan doğdu:** 18 Aralık 2026 gece koşusunda gen_000→gen_002 zinciri
max G'yi **%53.9** düşürdü (3.323 → 1.552 → 1.531) ama tam başarı oranını
**%0.00'da** tuttu ve zincir plateau kararıyla erken durdu
(`n_planned=5, completed=3, stopped_reason="plateau"`). Ölçüm G
iyileşmesini öne çıkarıyor, döngü ise başarıyı kapatamıyordu; adım boyu
her turda aynı küçük bantta (A2: ±%2-5·weight, A5: ±%10·weight) kalınca
arama komşuluğu genişleyemedi.

Modül iki mekanizmayla yanıt verir ve **donmuş sözleşmeye dokunmaz**
(`EvolutionAction`'a alan eklenmez; `ACTION_TABLE` ve `recommend` çıktısı
değişmez — dönüşüm geçicidir ve her turda yeniden hesaplanır):

### 1) Adım-boyu boost'u (plan.md §7-§8; W9-B2 düzeltmesi)

Adım apply katmanında ağırlık VE **etkin adım çarpanıyla** ölçeklenir
(`signed_step = yön × weight × adım sabiti × step_scale`; wing ±%2·weight,
gear/tail/rudder ±%5·weight, ikiz kazançlar ±%10·weight, profil ±5 kt·weight).
W8'de boost ağırlığa çarpılıp tavan 1.0'a normalize edildiğinden göreli
ağırlıklar değişmiyor, ×2/×3/×4 adımı büyütmüyordu (gen_002'den sonra
ağırlıklar dondu). W9-B2 ile:

- **ağırlık** = taban (durgunken `current_action_weights`, iyileşmede tablo
  ağırlığı) × eğim; (0, 1] bandına yalnız eğim tavanı aşarsa `1/ham_tavan`
  ile ölçeklenir (göreli öncelik korunur, en güçlü aksiyon 1.0);
- **boost ağırlığa KARIŞMAZ**: `AdaptiveActions.step_scale = boost` alanıyla
  apply katmanlarına geçer — `evolve_generation` →
  `apply_gain_actions(..., step_scale=)`, `apply_profile_actions(...,
  step_scale=)`, `apply_actions(..., step_scale=)`. Varsayılan
  `step_scale=1.0` geriye uyumludur (eski çağıranlar/testler değişmez);
- **güvenlik**: `step_scale` bandı `[MIN_STEP_SCALE, MAX_STEP_SCALE]` =
  [0.25, 4.0] (dışı `ValueError`); kazanç adımı tavanı
  `|signed_step| ≤ MAX_ABS_SIGNED_STEP = 0.40` (aşım `ValueError`, weight ≤ 1
  ve ×4 ile zaten en fazla ±%40); pozitiflik iç değişmezi (`RuntimeError`)
  korunur; durgunluk sıfırlanınca `step_scale` ×1'e döner.

"Durgun tur" = ardışık iki neslin tam başarı iyileşmesi **%2 pp**'nin altında
(`STAGNATION_IMPROVEMENT_PCT`).

| ardışık durgun tur | boost = step_scale | birincil kazanç adımı (w=0.90) | anlam |
|---|---|---|---|
| 0 (iyileşme ≥ %2 pp) | ×1.0 | ±%9 | geri adım: `current_action_weights` yok sayılır, tablo ağırlıkları aynen döner |
| 1 | ×2.0 | ±%18 | plateau ya da evolving-ama-durgun (ilk yanıt) |
| 2 | ×3.0 | ±%27 | 2 durgun turdan sonra; yön çeşitlendirmesi başlar |
| ≥3 | ×4.0 | ±%36 | tavan (`BOOST_CEILING`; patolojik adıma karşı) |

Aynı kaynak tanımdan örnek (`fw_roll_head_kp`, w=0.90): ×1 → 1.09, ×2 → 1.18,
×3 → 1.27, ×4 → 1.36 — adımlar kesin farklı ve artar.

Kurallar: `plateau_state="plateau"` otoritatiftir (en az 1 durgun tur);
`"insufficient"` boost'u engellemez — durgunluk sinyali oranlardan
bağımsız okunur, oran da yoksa boost **verilmez** (varsayım yok).
Ağırlık alanı apply katmanlarıyla aynıdır, **(0, 1]**; boost tavan
normalizasyonuna girmediği için artık iptal edilmez.

### 2) Deterministik çeşitlendirme (W9-B2)

Durgun tur `DIVERSITY_FLIP_START_ROUND = 2`'ye ulaştığında (boost artarken)
aynı aksiyon listesinin birebir tekrarı kırılır: ağırlık sırasına göre
**en zayıf aksiyondan** başlanarak her durgun turda BİR aksiyonun yönü
döngüsel olarak ters çevrilir (`stagnant 2 → sonuncu`, `stagnant 3 → sondan
ikinci`, ...; döngü listenin başına sarar). Ters çevrilen hedefler
`AdaptiveActions.diversity_flips` alanında, gerekçe `notes` alanında
raporlanır. Rastgelelik yoktur; seçim yalnız durgun tur sayısı ve
sıralamaya bağlıdır (replay-edilebilir). Boş aksiyon listesi, boost ×1 ve
1. durgun tur yön değiştirmez. Aynı kaynak şampiyondan ardışık durgun
turlar (ör. stagnant 1/2/3 → boost ×2/×3/×4) farklı `gains`/`profile`/
`aircraft_def` adayları üretir; her aday kaynak şampiyondan türetilir,
gerileme şampiyona taşınmaz (seçim kuralı B3).

### 3) Öncelik eğimi (iniş-lehine kaynak kaydırma)

Koşul: iniş-kritik kök nedenler (kural 1 `rudder_saturation_crosswind` =
pistten çıkma; kural 3/3′ `wind_shear_energy_mgmt`/`late_flare` = sert
iniş) aksiyon ağırlık kütlesinin **≥ %50**'sidir
(`DOMINANCE_MASS_SHARE`). Koşul sağlanınca hedef sınıfı bazlı geçici
dönüşüm:

| hedef sınıfı | çarpan | gerekçe + kaynak (RCA) |
|---|---|---|
| `landing_gear.*` | ×1.25 | iniş geometrisi; kural 2 hattı (tailstrike) |
| `approach.*` | ×1.25 | yaklaşma enerji marjı; kural 3 (shear, sert iniş) |
| `flare*` | ×1.25 | flare kontrolü; kural 3′ (geç flare, sert iniş) |
| `cruise*` | ×0.75 | seyir verimliliği ertelenir; bugünkü tabloda karşılığı yok, Faz 3 çok-amaçlı J hedefleri için kanal hazır |
| diğer (ör. `yaw_pid.kp`, `tail.volume_ratio`) | ×1.00 | nötr — eğim hedef tarafında okunur, kök neden tarafı yalnız baskınlık ölçümüne girer |

Gerekçe: gece zincirinde başarısızlık karışımı iniş evresinde toplandı
(sert iniş + pistten çıkma; kaza yok) — başarı kapanana kadar bütçe iniş
güvencesine kaydırılır.

### API akışı (A1 kullanımı)

```python
from metrics import StrategyInput, adapt_actions, next_objective_focus, recommend
from snapshots.ledger import build_ledger, plateau_check  # A8, salt oku

rows = build_ledger(run_root)                      # defter satırları
verdict = plateau_check(rows)                      # plateau | evolving | insufficient
rates = [r.success_rate for r in rows if r.success_rate is not None]
actions = recommend(evidence)                      # statik tablo önerisi
strategy = StrategyInput(
    recent_success_rates=rates,                    # eskiden yeniye
    recent_max_g=[r.max_g_p99 for r in rows],
    plateau_state=verdict.status,
    current_action_weights={},                     # boş = tablo ağırlıkları temel
)
adapted = adapt_actions(actions, strategy)         # boost + eğim uygulanmış
print(next_objective_focus(metrics_dict))          # A1 raporu hedef metni
```

`current_action_weights` sabit değildir: A1 isterse önceki turun
uyarlanmış ağırlıklarını geri besler (durgunlukta göreli öncelikler turdan
tura taşınır); boost 1.0'a düştüğünde harita yok sayılır ve tablo
ağırlıklarına tam geri adım yapılır (kalıcı şişme birikmez). Boost her
durgun turda adımı `step_scale` üzerinden büyütür; `evolve_generation`
`AdaptiveActions.step_scale` değerini üç apply bacağına da aynı geçirir.
`adapt_actions` `rationale`/`source_cause` alanlarını değiştirmez;
`AdaptiveActions.notes` Türkçe gerekçeleri, `boost_factor` /
`step_scale` / `stagnant_rounds` / `landing_dominant` / `rescale_factor` /
`diversity_flips` ise karar kanıtını taşır.

### Örnek (gerçek zincir, `python -m metrics.strategy`)

gen_002 plateau noktasında (3 oran %0.00 → durgun tur 2 → **×3**; iniş
kütle payı %79.2 → eğim devrede):

```text
hedef                       temel boost  step  eğim   sonra       Δ
flare_pid.kp                 0.90   3.0   3.0  1.25   1.000  +0.100   ← iniş-lehine ↑
approach.speed_margin_kt     0.90   3.0   3.0  1.25   1.000  +0.100   ← iniş-lehine ↑
tail.volume_ratio            0.90   3.0   3.0  1.00   0.800  -0.100
engine_out.recovery_block    0.90   3.0   3.0  1.00   0.800  -0.100
yaw_pid.kp                   0.80   3.0   3.0  1.00   0.711  -0.089
flare.trigger_altitude_m     0.60   3.0   3.0  1.25   0.667  +0.067   ← iniş-lehine ↑
...
```

Uyarlanmış ağırlıklar (0, 1] bandında göreli önceliktir; boost ağırlığa
değil `step_scale`'e yazılır). Adım etkisi ör. `flare_pid.kp`:
%10×1.00×3.0 = **%30/nesil** (×1'de %9 olurdu), `wing.area`:
%2×0.356×3.0 = %2.13/nesil. Bu turda durgun tur 2 olduğundan
`diversity_flips` ayrıca en zayıf aksiyonun yönünü çevirir.

## Çalıştırma

```bash
python -c "import metrics"
python -m metrics.engine   # 5 uydurma uçuş özeti + 6 nesillik geçmiş demosu
python -m metrics.strategy # GERÇEK gen_000→gen_002 zinciri: boost + eğim + hedef metni
python -c "from metrics.actions import recommend; print(recommend({'root_causes': ['tailstrike'], 'success_rate': 0.97}))"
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
- **Aksiyon ağırlıkları:** Tablo statik önceliklerdir (0.90/0.60/0.40);
  `success_rate`, plateau durumu ve nesil geçmişiyle kanıt-temelli
  ağırlık kalibrasyonu Faz 2/3'te tabloya bağlanacaktır (bugün sessiz
  ağırlık değişimi yoktur — çıktı replay edilebilir kalır). İlk adım
  atıldı: `metrics.strategy` kalibrasyonu statik tablonun ÜSTÜNDE geçici
  bir dönüşüm olarak uygular (durgunluk boost'u + iniş eğimi); tablo ve
  `recommend` çıktısı değişmediği için replay-edilebilirlik korunur.
  Faz 2/3'te dönüşüm kanıta (uçuş telemetrisi, aksiyon başına kader
  kaydı) bağlanacak ve `cruise*` hedefleri çok-amaçlı J ile tabloya
  girecektir.

## W9-C2: keşif rotasyonu (`exploration_actions`)

W9 zincirinde 4 aksiyonluk yön-çevirme döngüsü durgunluk 4+ turda periyoda
giriyordu (`gen_008..gen_016` = `gen_004..007` kopyası; `duplicate_of` ile
eşleştirilmiş uçuş atlandı) ve canlı kazançların 4'ü (yaw/roll/heading/flare)
ile gövde hedefleri hiç denenmiyordu. Durgunluk sinyali (`stagnant_rounds`)
aday başarı oranları seed havuzuna göre dalgalandığında sıfırlanabildiği için
(W9b probe: %37,5 → %62,5 → %12,5 → %62,5 durgunluğu 0/1 tuttu) keşif
**gürültülü durgunluk sayacına değil, deterministik nesil slotuna** bağlandı:

| Öğe | Değer |
|---|---|
| `EXPLORATION_START_GENERATION` | `2` — zincirde `slot = nesil − 2` (gen_002 → 0, gen_003 → 1, ...) |
| `exploration_actions(slot, existing_targets)` | slot < 0 → boş; değilse havuzdan sıradaki hedef (çakışan hedef atlanır) |
| `EXPLORATION_POOL` (6 hedef) | `yaw_pid.kp`, `roll_pid.kp`, `heading_pid.kp`, `flare_pid.kp` (controller `_gain`: `fw_yaw_rate_kp`, `fw_roll_rate_kp`, `fw_roll_head_kp`, `fw_pitch_vs_kp`), `wing.area` (gradyan bacağı dâhil), `landing_gear.height` (`ground_reactions` oran ölçeği) |
| Yön / ağırlık | `visit = slot // 6`: çift → INCREASE, tek → DECREASE; ağırlık `(0.35, 0.55, 0.75)[visit % 3]` |
| Periyot | 6 hedef × 2 yön × 3 ağırlık = **36 slot** (29 evrim turunda her aday tanımı farklı) |
| Determinizm | Rastgelelik yok; aynı slot + aynı mevcut hedefler → aynı aksiyon (`source_cause = exploration_rotation`) |

`evolve_generation` keşif aksiyonunu `adapt_actions` sonrası listeye ekler
(`strategy_block["exploration"]`, `strategy_applied.exploration` olayı,
`action_weights` hafızasına dâhil). `multigen.run_generations` her evrim
turunda `exploration_round = nesil − EXPLORATION_START_GENERATION` geçirir;
`exploration_round` verilmezse slot `stagnant_rounds − 2`'dir (tek turluk
çağrılar). W9b 6 nesillik probe: gen_001 (morf planform adımı) %87,5 → %100
full ile şampiyon oldu; gen_002..005 adayları sırasıyla yaw/roll/heading/
flare keşif aksiyonlarıyla **farklı tanımlar** üretti (tekrar yok).
