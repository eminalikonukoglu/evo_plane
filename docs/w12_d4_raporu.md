# W12 D4 — Kabul ve Sürüm Raporu (KAPI 4)

Tarih: 2026-12-23 · Dal: `w12-onarim` · Plan: [`docs/w12_duzeltme_plani_5_ajan.md`](w12_duzeltme_plani_5_ajan.md) §5 **D4** + §2 tohumlar + §9 kararlar
Rol: **A5** (kabul aracı, testler, rapor) · Durum: **KAPI 3 GEÇİLDİ (2026-12-25; d33 12/20 = %60); D4 koşuları başlatılacak — KAPI 4 ölçümü henüz yapılmadı**

> **W12.2 güncellemesi (2026-12-24):** KAPI 3 geçilmeden D4 başlatılmadı; W12.2 inceleme
> düzeltme turunda ara kapı (`scripts/w12_2_autopilot_gate.py`:
> 5 tohum 1040–1044 × 40 uçuş ≥ 38 tam) **GEÇTİ** (`artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`,
> 5/5 otopilot, 198/200 tam, 0 GA, 1 HL, 1 float). KAPI 3 aynı eşiklerle tekrarlandı
> (`artifacts/w12_gate3_seed47_d32`, 3033,34 s): 5/5 nesil 0 hata, 1308/1308 uçuş, 21 gövde,
> 0 terfi; **güvenlik geçen finalist 5/20 = %25,0 < %50 → KAPI 3 hâlâ KALDI** (hard landing ve
> pas geçme vetoları sıfır; kalan vetolar `temas_hizi_hatasi` 13 ve `crash_artisi` 7 — aday
> gövdelerin taban-gövde AP'siyle float/erken temas sorunu). Eşik gevşetilmedi; KAPI 4 ölçümü
> yapılmadı, `main`'e birleştirme/sürüm yok. Ayrıntı `docs/w12_2_inceleme_duzeltme_raporu.md` §4.3.

> **W12.3 güncellemesi (2026-12-25):** KAPI 3 d32 sonucu (5/20 = %25 < %50; kalan
> vetolar `temas_hizi_hatasi` 13 + `crash_artisi` 7, hard/GA 0) sonrası A4 ön eleme
> düzeltmesi yapıldı: 20'lik havuzdan **12 senaryo** (grid 0–9 + MC 12,17; ayrı tohum
> 1800+g+3·ofset) ve iniş uyumlu sıra `(crash, no_touchdown, hard_landing, -full,
> objective, index)`; 5 nesil retrospektifi **17/20 = %85** güvenli (eski düzende
> 5/20 = %25). Gerçek KAPI 3 koşusu `artifacts/w12_gate3_seed47_d33` tamamlandı ve
> **GEÇTİ: 12/20 = %60 ≥ %50** (5/5 nesil 0 hata, 3912/3912 uçuş, 21 gövde, 0 terfi; 4053 s).
> Eşikler değiştirilmedi. D4/KAPI 4 koşuları (20 nesillik iki tohum + 9000 son denetimi)
> başlatılabilir; ölçümler yapılınca bu rapor güncellenecek. Ayrıntı
> `docs/w12_3_inceleme_duzeltme_raporu.md` §6.


> **KAPI 4 ölçümü yapılmadı (dürüst durum).** Plan §5 kuralı: *"Bir kapı geçilmeden sonraki dalga
> başlamaz."* KAPI 3 (D3) iki gerçek 5 nesillik koşuda da **güvenlik geçen finalist oranı** satırında
> kaldı: ilk koşu `artifacts/w12_gate3_fail_safety` **7/20 = %35**; ön eleme + ortak sentez tohumu
> düzeltmesinden sonraki koşu `artifacts/w12_gate3` **9/20 = %45 < %50** (diğer satırlar geçti: 5/5
> nesil, 0 altyapı hatası, 21 farklı gövde, bütçe 1996/1996 — ayrıntı `docs/w12_d3_raporu.md` §5).
> Eşikler sonuç görüldükten sonra gevşetilmedi; bu nedenle 20 nesillik iki evrim koşusu (seed 43 ve
> seed 44) ve 9000'li tohumlardaki tek son denetim **başlatılmadı**; `main`'e birleştirme ve sürüm
> yapılmadı (plan §9: "Yayın: main dalına birleştirme yalnız KAPI 4 sonrasında"). Aşağıdaki KAPI 4
> tablosu, koşu komutları ve kabul aracı (`scripts/w12_acceptance.py`, 39 birim testi) KAPI 3
> geçildiğinde koşuma hazırdır; "Ölçüm" sütunlarında ölçüm yoktur.
>
> Bu belge D4'ün iskeletidir: kabul aracı `scripts/w12_acceptance.py`, birim testleri
> `tests/test_w12_d4_acceptance.py` ve komutlar hazırdır. Aşağıdaki **KAPI 4 tablosu** ile **koşu
> özeti** bölümleri, gerçek 20 nesillik iki evrim koşusu ve tek son denetim koşusundan gelen JSON
> ile doldurulur. Eşikler sonuç görüldükten sonra **gevşetilmez**; şart tutmazsa bu rapor bunu açıkça
> yazar (plan §5, §9).

## 1. KAPI 4 tablosu

Ölçüm sütunu `artifacts\w12_gate4\w12_acceptance.json` (araç çıktısı) ve
`w12_gate4` / `w12_gate4_seed44` koşularının `w12_report.json` dosyalarından
doldurulur. "Durum" hücreleri koşu sonrası `GEÇTİ` / `KALDI` olarak yazılır.

| Ölçüt | Şart (plan §5) | Ölçüm (`w12_acceptance.json` alanı) | Durum |
|---|---|---|---|
| **Güvenlik** | Şampiyon tabandan kötü değil; 100 uçuşta en az %97 tam başarı | koşu sonrası: `criteria.safety.ok`, `full`/`flights`/`full_rate` (≥ 0,97), `safety_ok`, `vetoes` ([evaluate_safety](../orchestrator/selection_w12.py): kaza/sert iniş artışı, iniş G p90 > 3,0 G, temas hızı > 15 kt, hız takibi), `baseline_full_rate` (tabanın kendi oranı) | koşu sonrası |
| **Performans** | Mil başına yakıt en az %5 düşük, güven aralığı sıfırı içermiyor | koşu sonrası: `criteria.performance.fuel_rel_delta` (≤ −0,05), `fuel_ci95` (üst sınır < 0), `fuel_delta_kg_per_nm`, `n_pairs`, `n_fuel_pairs`, `fuel_per_nm_kg_median_champion` / `_baseline`; `decision` **bilgi amaçlı** (n=100 < 250 → `need_more` beklenir; kabul kriteri `decision` değil, `fuel_rel_delta` + GA üst sınırıdır) | koşu sonrası |
| **Birlikte tasarım kanıtı** | Yeni gövde + yeni otopilot, yeni gövde + eski otopilotu geçer | koşu sonrası: `criteria.codesign.ok`; `fuel_median_champion` < `fuel_median_airframe_only` (ya da `fuel_rel_delta_vs_airframe_only` < 0); `fuel_ci95_vs_airframe_only`; `full_rate_champion` ≥ `full_rate_airframe_only`; `crash_count_*`, `hard_landing_count_*` ≤ | koşu sonrası |
| **Tekrarlanabilirlik** | İkinci bir evrim tohumu da tabanı geçer | koşu sonrası: `criteria.reproducibility.ok`; `fuel_rel_delta` < 0; `fuel_ci95` (üst < 0); `safety_ok` / `safety_vetoes` ya da `full_rate` ≥ `baseline_full_rate`; `second_champion` (seed 44 şampiyonu) | koşu sonrası |
| **KAPI 4 kapısı** | Dört ölçütün dördü de geçer | `gate4_passed` (`true` ⇔ dört `ok`), `failures` (boş olmalı), `warnings`, araç çıkış kodu `0` (geçti) / `1` (kaldı) / `2` (kullanım hatası) | koşu sonrası |

Koşu künyesi (koşu sonrası doldurulacak):

| Alan | Değer |
|---|---|
| Denetim tohumu (`--seed`) | 9000 (bant 9000–9099; **yalnız burada, bir kez**) |
| Havuz (`--count`) | 100 senaryo: `m9000-000000` … `m9000-000099` (CRN, dört konfigürasyonda aynı) |
| Config'ler | `baseline` (varsayılan uçak + `DEFAULT_AUTOPILOT_DEF`), `champion` (seed 43 şampiyonu), `champion_airframe_only` (şampiyon gövde + `DEFAULT_AUTOPILOT_DEF`), `second_champion` (seed 44 şampiyonu) |
| Uçuş sayısı | 4 × 100 = 400 uçuş (slim: `use_twin_commands=True`, telemetri/snapshot yazılmaz, `screen=False`) |
| İşçi / süre | `--workers 24` (makineye göre) · `runs.*.wall_s` koşu sonrası |
| Koşu tarihi / süre | koşu sonrası |
| 1. evrim (seed 43) | `completed`/`failed`, `errors`, `flights_total`/`flight_budget`, `safety_pass_rate`, `distinct_airframes_flown`, şampiyon `candidate_id` / `autopilot_method` — koşu sonrası |
| 2. evrim (seed 44) | aynı alanlar — koşu sonrası |
| Karar | koşu sonrası: `gate4_passed` = … → sürüm çıkar / rapor "şart tutmadı" yazar |

## 2. Koşu komutları

Repo kökünde (`C:\Users\108097\Desktop\KOVAN_2.0TEST\self_evolving_uav`), PowerShell:

```powershell
$env:PYTHONIOENCODING = "utf-8"

# 1. evrim (20 nesil, seed 43) — çıktı: artifacts\w12_gate4\w12_report.json, w12_state.json
python -m orchestrator.cli run-gens --strategy w12 --n 20 --count 20 --seed 43 --root artifacts\w12_gate4 --max-minutes 0

# 2. evrim (tekrarlanabilirlik, 20 nesil, seed 44) — çıktı: artifacts\w12_gate4_seed44\
python -m orchestrator.cli run-gens --strategy w12 --n 20 --count 20 --seed 44 --root artifacts\w12_gate4_seed44 --max-minutes 0

# Son denetim (KAPI 4): 400 uçuş, seed 9000, 100 senaryo → artifacts\w12_gate4\w12_acceptance.json
python scripts\w12_acceptance.py --run-root artifacts\w12_gate4 --second-run-root artifacts\w12_gate4_seed44 --seed 9000 --count 100 --workers 24 --json artifacts\w12_gate4\w12_acceptance.json
```

Notlar:

- Evrim koşuları uzun sürer (D3 dumanı: 1 nesil ≈ 8 dk; 20 nesil ≈ birkaç saat, onay
  havuzlarına göre değişir). `--max-minutes 0` = süre sınırı yok. Her iki koşu da
  16/8 işçi kuralını (`EVO_WORKERS`, `W12_SYNTH_WORKERS`) kendiliğinden kullanır.
- Son denetim **arka planda** koşulmalı (~400 uçuş; `runs.<config>.wall_s` ile ölçülür).
  JSON, KAPI 4 **kalsa da** yazılır (çıkış 1); böylece kanıt korunur. `--out`
  verilmezse uçuş çıktıları `<run-root>\acceptance\<config>\` altına gider.
- Araç yalnız `w12` koşu kökü kabul eder (`strategy="w12"`, `score_version="w12-v1"`;
  legacy/w10 → çıkış 2). Şampiyon tanımları `w12_report.json` yoksa
  `w12_state.json`'dan okunur.
- **Tohum disiplini:** `--seed` 9000–9099 dışında çıkış 2'dir. Son denetim "yalnız
  bir kez" yapılır (plan §2); araç her çalıştırmada aynı havuzu (seed 9000, 100
  senaryo) üretir. Zorunlu bir yeniden koşu olursa bu raporda açıkça "son denetim
  ikinci kez koşuldu" diye yazılmalı; aksi hâlde "tek sefer" şartı korunur.
- Denetimdeki `--cruise-speedup` verilmezse birincil koşunun `params.cruise_speedup`
  değeri kullanılır (varsayılan 1,0); ikinci koşunun değeri farklıysa `warnings`'e
  yazılır. Aynı `base_seed` ile üretilmiş ikinci koşu da uyarı alır.

## 3. Kabul aracı sözleşmesi (`scripts/w12_acceptance.py`)

**Saf değerlendirme (uçuşsuz, test edilebilir):**

```python
evaluate_acceptance(
    baseline_rows,                # taban uçuş özeti satırları
    champion_rows,                # birincil koşu şampiyonu
    airframe_only_rows=None,      # şampiyon gövde + DEFAULT_AUTOPILOT_DEF (None → codesign=None, kapı KALDI)
    second_champion_rows=None,    # ikinci evrim şampiyonu (None → reproducibility=None, kapı KALDI)
    *, seed=9000, count=100,
) -> dict
```

Dönüş: `schema="w12_acceptance/1"`, `score_version="w12-v1"`, `seed`, `count`,
`configs` (`baseline`, `champion`; verilmişse `champion_airframe_only`,
`second_champion` — her biri `{full, partial, failure, full_rate, crash_count,
hard_landing_count, max_g_land_p90, td_speed_error_abs_median_kt,
fuel_per_nm_kg_median, flights, n_infra_excluded}`), `criteria` (`safety`,
`performance`, `codesign`, `reproducibility`), `gate4_passed`, `failures`
(Türkçe), `thresholds`, `generated_at`.

**Kriterler (özet):**

- **safety:** şampiyon `full_rate ≥ 0,97` (geçerli uçuşlar; `infra_failure`
  dışarıda) **ve** `evaluate_safety(champion, baseline)["ok"]`.
- **performance:** `evaluate_promotion(champion, baseline,
  bootstrap_samples=2000)`: `fuel_rel_delta ≤ −0,05` **ve** `fuel_ci95[1] < 0`
  (`decision` kabul kriteri değildir; n=100 < 250 olduğundan `need_more`
  beklenir).
- **codesign:** şampiyon yakıt medyanı < `champion_airframe_only` medyanı (ya da
  `fuel_rel_delta < 0`) **ve** `full_rate ≥`, kaza sayısı `≤`, sert iniş sayısı
  `≤` (yeni gövde + eski otopilota göre).
- **reproducibility:** `second_champion` vs `baseline`: `fuel_rel_delta < 0`
  **ve** `fuel_ci95[1] < 0` **ve** (`evaluate_safety` ok **ya da** tam başarı
  oranı tabandan düşük değil). Eşik %5 değil, "tabanı geçme"dir.
- `gate4_passed` = dört kriterin de `ok` olması. Opsiyonel koşu verilmezse ilgili
  kriter `None` olur ve kapı **KALDI** (atlanamaz).

**CLI:** `--run-root` (zorunlu), `--second-run-root`, `--seed 9000`, `--count 100`,
`--workers` (varsayılan `resolve_workers()`), `--out` (varsayılan
`<run-root>/acceptance`), `--json` (varsayılan `<run-root>/w12_acceptance.json`),
`--baseline example`, `--cruise-speedup`. `--skip-flights` bilinçli olarak
**yoktur** (gerçek koşum). Çıkış kodları: `0` KAPI 4 geçti, `1` kaldı, `2`
kullanım/girdi hatası. `main(argv, run_fn=None)` — `run_fn` test enjeksiyonu
içindir (varsayılan `orchestrator.run0.run_generation`; w12 döngüsüyle aynı çağrı
imzası, satırlar özet sözlüğündeki `flight_summaries` ya da
`<run_dir>/flight_summaries.json`).

**Birim doğrulaması (bu hazırlıkta):** `tests/test_w12_d4_acceptance.py` →
**39 passed (~3 s)**; `ruff check scripts/w12_acceptance.py
tests/test_w12_d4_acceptance.py` → temiz. Testler sentetik satırlarla geçen tam
senaryo, güvenlik düşüşleri (96/100; 97/100 sınırı; kaza artışı; G p90 3,3 > 3,0 ve
3,0 sınırı; göreli G veto değil), yakıt −%4, GA sıfırı içeriyor, yakıt verisi yok,
birlikte tasarım (airframe_only daha iyi; airframe_only güvenlikte daha iyi),
tekrarlanabilirlik (ikinci tabanı geçemiyor; GA sıfırı içeriyor; OR kuralı iki yol),
`infra_failure` dışlama, boş şampiyon, eksik koşu (`None` → kapı KALDI), şampiyon
yükleyici (rapor önceliği, state yedeği, hatalar) ve CLI (`--help`, eksik argüman,
geçersiz değerler, eksik dosyalar, sahte `run_fn` ile 0/1/2 çıkışları, JSON anahtar
şeması, dosyadan satır okuma, uyarılar) sınar. Ağır sim testi eklenmedi.

## 4. KAPI 3 → D4 girdisi (koşu sonrası)

KAPI 3 (D3, `docs/w12_d3_raporu.md` §5): 5 nesillik gerçek koşu
`artifacts\w12_gate3\` altında koordinatörce yürütülmektedir. Sonuçları D4
girdisidir (KAPI 3 geçilmeden D4 koşuları başlatılmaz — plan §5 akışı):

| Ölçüt (KAPI 3) | Şart | Ölçüm (koşu sonrası `w12_report.json`) | Durum |
|---|---|---|---|
| Altyapı hatası | 0 | `errors`, `completed`, `failed` | koşu sonrası |
| Güvenlik | `safety_pass_rate ≥ 0,50` | `safety_finalists.passed/total` | koşu sonrası |
| Çeşitlilik | `distinct_airframes_flown ≥ 10` | `distinct_airframes_flown` | koşu sonrası |
| Bütçe | `flights_total ≤ flight_budget` | `flights_total`, `flight_budget`, `flight_budget_breakdown` | koşu sonrası |

## 5. README iddia taraması (sürüm kapanışı için — şimdi DOKUNULMADI)

Plan §5: "Şart tutarsa README'deki LQR, MPC ve Tier-2 iddiaları gerçek duruma göre
düzeltilir ve sürüm çıkar." Aşağıdaki tarama `Select-String -Path README.md -Pattern
"LQR|MPC|Tier-2"` ile yapıldı; **gerçek durum** sütunu kod/rapor kanıtına dayanır.
Bu hazırlıkta README'ye dokunulmadı; düzeltmeler KAPI 4 sonucundan sonra yapılır.

| README satırı | Bugünkü iddia (özet) | Gerçek durum (kanıt) | Sürümde önerilen düzeltme |
|---|---|---|---|
| 25 | "two-tier funnel: Tier-1 … **Tier-2** validates the borderline cases on real PX4 SITL" | Tier-2 döngüde **devrede değil**: `px4_sitl/` yalnız ilk çift-sim açılışı + MAVLink yakalama (README 121); toplu doğrulama yok (122); w12 döngüsü yalnız Tier-1 (JSBSim + PX4 ikizi) uçar | "Tier-2 (gerçek PX4 SITL) hedefi; döngüde bugün yalnız Tier-1 uçar, Tier-2 ilk açılış aşamasında" |
| 45 (mermaid) | "Tier-2: gerçek PX4 SITL doğrulama (geliştiriliyor)" | Doğru: `px4_sitl/` ilk açılış + `mavlink_capture.py`; doğrulama akışı yok | Aynen kalabilir ("geliştiriliyor") |
| 60 | "✅ Tier-2 · 30–50.000 koşu/nesil · Gerçek PX4 ile kanıt" | Satır 55'te "tasarım hedefleri" notu var ama ✅ işareti "çalışıyor" izlenimi veriyor; ölçülen Tier-2 koşu sayısı **yok** | ✅ yerine ⏳/🎯 (hedef) işareti; "henüz ölçülmedi" |
| 64 | "🧠 Otopilot havuzu · PID · LQR · MPC(CasADi) · uyarlamalı" | Bugün üretilen otopilot **`structured`** (yapısal PID + TECS + enerji yönlendirmesi + flare): D2 gerçek sentez (varsayılan uçak, seed 0) `method="structured"`, `selected=False`, "LQR aynı havuzda Aşama 1'i geçemedi (LQR 263,8869 ≥ Aşama 1 185,4125)"; D3 dumanı 16/16 aday yine `structured` (ör. c00: LQR 385,99 ≥ 366,53; c03: 344,21 ≥ 176,89). **LQR** sentez kodu var (`px4_twin/synthesis.py` Aşama 2 `_lqr_for_point` / `_stage2_design`; yalnız Aşama 1'den kesin iyi olursa `method="lqr"`) ama hiçbir gerçek sentezde seçilmedi. **MPC yok**: kodda MPC uygulaması yok; yalnız `px4_twin/_lazy.py::require_casadi` tembel köprüsü ve `pyproject.toml` `sim` ekstrasında `casadi>=3.6`. **Uyarlamalı** yok | "Bugün: yapısal PID + TECS ayarı (structured); LQR sentez kodu var, Aşama 1'i geçerse seçilir (henüz seçilmedi); MPC(CasADi)/uyarlamalı: plan hedefi, kod yok" |
| 121 | "Tier-2: JSBSim ↔ PX4 SITL bağlantısı · 🔄 ilk çift-sim açılışı + 90 sn MAVLink telemetri yakalama (53.804 çerçeve)" | Doğru (`px4_sitl/`: `bridge_config.py`, `container*.py`, `mavlink_capture.py`, `detect.py`) | Aynen kalabilir |
| 122 | "Tier-2: toplu doğrulama koşuları · ⏳ henüz uygulanmadı" | Doğru | Aynen |
| 123 | "LQR / MPC / uyarlamalı otopilot yarışı · ⏳ Faz 4" | Kısmen: **LQR** sentezi D2'de kodlandı (`method="lqr"` yolu + marj kapıları; testler `tests/test_w12_d2_synthesis.py`); gerçek sentezlerde seçilmedi (yukarıdaki kanıt). **MPC** ve **uyarlamalı** için kod yok | "LQR sentez kodu var (structured'ı geçerse seçilir; henüz seçilmedi) · MPC / uyarlamalı ⏳ yok" |
| 199 | Ajan tablosu: "A6 · PX4 SITL · `px4_sitl/` · WSL2 köprüsü, 2-3 eşzamanlı Tier-2 doğrulama" | Tasarım tablosu (gelecek iş) | Tasarım hedefi olduğu açık kalsın |
| 337 | Faz tablosu: "4 · Otopilot evrimi (PID/LQR/MPC yarışı) · ⏳" | stratejik hedef; bugünkü durum: w12 döngüsü her aday için otopilot sentezler (`structured`/`lqr`), yarış henüz gerçekleşmedi | Not: "w12 döngüsü otopilot sentezini devreye aldı (structured; LQR adayı hazır)" |
| 339 | Faz tablosu: "6 · Tam ölçek: ~1M Tier-1 + 30–50k Tier-2 gece koşuları · ⏳" | Hedef | Aynen |
| 392 | Lisans tablosu: "CasADi · LGPL-2.1 · MPC altyapısı" | `sim` ekstrasında bağımlılık + `require_casadi` köprüsü var; MPC kodu yok | "MPC için ayrılmış bağımlılık/köprü (MPC kodu yok)" veya aynen (lisans tablosu) |

Ek olarak sürüm kapanışında güncellenecekler: README üst durum satırı (27:
`v0.19.0 — W11`), `pyproject.toml` `version` (0.19.0 → **0.20.0** önerisi),
`CHANGELOG.md` `[Unreleased]` → `[0.20.0] — tarih`, README komut örnekleri (D3'te
eklenen `run-gens --strategy w12` zaten yeni varsayılanı anlatıyor), Mevcut Durum
tablosuna W12 satırı (KAPI 1–4 ölçümleri).

## 6. Sürüm kapanışı kontrol listesi

- [ ] KAPI 3 geçti (D3 raporu §5 tablosu dolduruldu; 0 altyapı hatası, güvenlik
      ≥ %50, ≥ 10 farklı gövde, bütçe aşılmadı) — KAPI 3 geçmeden D4 koşusu yok.
- [ ] 1. evrim: `artifacts\w12_gate4\w12_report.json` → `completed=20`, `failed=0`,
      `errors=[]`, `strategy="w12"`, `score_version="w12-v1"`.
- [ ] 2. evrim: `artifacts\w12_gate4_seed44\w12_report.json` → aynı kontroller
      (`base_seed=44`).
- [ ] Son denetim: `scripts\w12_acceptance.py ... --seed 9000 --count 100` → çıkış 0,
      `gate4_passed=true`, `failures=[]`; JSON `artifacts\w12_gate4\w12_acceptance.json`.
- [ ] §1 tablosu JSON'dan dolduruldu; §4 KAPI 3 satırları gerçek sayılarla yazıldı.
- [ ] KAPI 4 **geçtiyse**: README §5'teki LQR/MPC/Tier-2 satırları gerçek duruma göre
      düzeltildi, sürüm kapanışı yapıldı (0.20.0 önerisi), `main`e birleştirme yapıldı
      (plan §9: birleştirme yalnız KAPI 4 sonrasında).
- [ ] KAPI 4 **kalmadıysa**: bu rapor hangi kriterin hangi sayıyla kaldığını açıkça
      yazar, eşikler gevşetilmez, sürüm çıkarılmaz, README iddiaları düzeltilmez;
      `failures` satırları buraya aynen taşınır ve "son denetim yalnız bir kez"
      kuralı gereği havuz yeniden kullanılmaz (yeni koşu ancak yeni bir plan
      kararıyla).
- [ ] A5 doğrulaması: `ruff check .`, `pytest -q -o addopts=""` (tam paket) yeşil.

## 7. Açık işler

1. İki 20 nesillik evrim koşusu + son denetim koşusu (koordinatör; §2 komutları).
2. §1 ve §4 tablolarının doldurulması; KAPI 4 kararı.
3. KAPI 4 sonucuna göre README düzeltmeleri + sürüm kapanışı (veya "şart tutmadı"
   duyurusu). Bu hazırlıkta README'ye ve sürüm numarasına dokunulmadı.
4. KAPI 3 koşu sonucu (D3 raporu §5) — D4 girdisi.
