# W12.6 — Gerçek Arıza Fiziği, İki Motorlu Taban, Kritik Altyapı/Test ve Yakıt-Duyarlı Sentez

Tarih: 2026-12-28 · Dal: `w12-onarim` · Taban: `9e73240` (A1 + A3 + A4 + A6) + `d067678` (A3 ek2
iki motorlu taban 2×76000 N + A5 2. tur) + `85b66aa` (A2 yakıt-duyarlı sentez finali); A4 test
pin güncellemeleri 4. turda
Rol: **A5** (doküman / entegrasyon) · Durum: **A1–A7 tamamlandı; doğrulama koşuları yapıldı
(§6): KAPI 3 seed 47 (w12-v2) güvenlik satırında KALDI (1/20 = %5,0 < %50), KAPI 1 tazelemesi
DEFAULT AP ile 35/40 (KALDI) → D4/9002 başlatılmadı, KAPI 4 yeniden koşulmadı.** W12.4/D4 r2 +
9001 kaydı **w12-v1 çağında, A1 arıza fiziği düzeltmesi ve W12.5 `w12-v2` ölçütü öncesi, tek
motorlu tabanla** üretildiğinden geçersizdir. Eşikler değiştirilmedi (KAPI 4: performans ≤ −%5 +
GA üst < 0, güvenlik %97/100, birlikte tasarım, tekrarlanabilirlik; KAPI 3 %50; ara kapı 38/40);
sürüm 0.20.0, README iddia düzeltmeleri ve `main`'e birleştirme yapılmadı.

> **W12.6 notu (kapsam):** Bu turda üretilen/revize edilen dokümanlar:
> `docs/w12_6_duzeltme_raporu.md` (bu dosya), `docs/w12_d4_raporu.md` (W12.5 kapsam/geçersizlik
> notu + W12.6 §7), `docs/w12_4_chunk_watchdog_duzeltmesi.md`, `docs/w12_3_inceleme_duzeltme_raporu.md`,
> `docs/w12_{d1,d2,d31,2_inceleme}_*.md` (tarihsel W12.6 notu), `contracts/README.md`
> (`flight_summary` 1.4.0), `contracts/schemas/flight_summary.schema.json` (yalnız kök
> `description`), `CHANGELOG.md` (W12.6 bölümü), iki motorlu taban/Altyapı semantiği için
> `airframe/README.md`, `runner_jsbsim/README.md`, `scripts/README.md`, `engine/README.md`,
> `admin/README.md`, `docs/w6_queue_admin_report.md`, `plan.md` ve ilgili kaynak
> docstring'leri (yalnız metin). **`README.md` (kök) bu turda değiştirilmedi** — sürüm kapanışına
> bırakıldı (öneri listesi `docs/w12_d4_raporu.md` §5).

## 1. A1 — Twin modda motor ve CG arızaları artık gerçekten uygulanıyor

**Bulgu.** HEAD `2821c50` `runner_jsbsim/flight.py` içinde `_apply_twin_commands` ham ikiz
komutlarını (fast-path `node.set_double_value`) yazıyor, böylece arıza katmanının ürettiği taban
komutları (tek motor `thr_cap`/`thr_limit` tavanı ve `cg_shift` elevator bias'ı) ikiz modda
eziliyordu. Kapılar `use_twin_commands=True` (ikiz mod) koştuğu için `engine` ve `cg_shift`
senaryoları arızasız uçuşla birebir aynı sonucu veriyordu; **arıza fiziği fiilen maskeliydi**.

**Düzeltme (`runner_jsbsim/flight.py`, A1; `9e73240`).** `_BaselineAutopilot._twin_failure_overlay(channel, value)`
eklendi; `_apply_twin_commands` (fast-path ve yavaş yol), `run_flight` flare gaz devri ve
doygunluk ölçümü bu overlay'den geçirilir. Arıza yokken overlay değeri değiştirmez.

**Kanıt (A1; `%TEMP%\ivmex\w12\d36\a1\`):**
- `m1500-000001` (`engine`, approach, severity 1.0): seed 1040 AP ile twin modda
  **`full_success` → `failure` (`hard_landing`)**; `max_g_land` 1,6432 → 3,2923,
  `td_speed_error_kt` 2,17 → −13,19, yakıt 306,541 → 298,783 kg.
- `m1500-000008` (`cg_shift`, landing, 1.0): default AP yakıt 238,536 → 236,418 kg, `td_err`
  29,38 → 45,66; seed 1040 AP yakıt 247,176 → 241,122 kg, `g_land` 1,5931 → 1,7471.
- **44+145 (40 uçuş) DEFAULT AP: 34/40 → 27/40 full.** Eski seed 1040 AP: **39/40 → 33/40**
  (ara kapı eşiği 38/40 → artık KALIR).
- Arızasız, `failure.type="none"` klonları, `flap_gear`/`sensor_noise` ve legacy (non-twin)
  sonuçlar **tam sözlük bayt-eşit**; `ruff check runner_jsbsim` temiz; 52+53 hedefli hızlı test
  geçti; kalıcı regresyon `tests/test_w12_6_failures.py` (sim: engine/cg_shift twin etkisi +
  arızasız determinizm).

**Sonuç:** W12.6 öncesi üretilen **tüm kapı sonuçları geçersizdir**: KAPI 1
(`artifacts/w12_gate1/*`), KAPI 2 / ara kapı (`artifacts/w12_2_ap_gate/*`), KAPI 3
(`artifacts/w12_gate3_seed47_d32`, `artifacts/w12_gate3_seed47_d33`), D4 (`artifacts/w12_gate4*`),
D4 r2 (`artifacts/w12_gate4_r2`, `artifacts/w12_gate4_seed44_r2`) ve 9000/9001 denetimleri.
Eşikler gevşetilmedi; tümü W12.6'da yeniden koşulacak.

> Not (tasarım): twin modda tek motorlu `engine` arızası tüm fazlarda gazı `0.5×decay` tavanına
> kısar; taban (non-twin) otopilot bu tavanı yalnız faz 0/2/go-around/flare'de uygular. Kapılar
> twin modda koştuğu için iç tutarlıdır; twin ↔ taban kıyasında bu fark beklenmelidir.

## 2. Tek motorlu tabanın terk edilmesi ve iki motorlu taban (2×76000 N)

**Neden terk edildi (A1/A3 bulgusu).** Gerçek arıza fiziği açıldıktan sonra 44+145 havuzunda
**6 `engine` takeoff/climb** senaryosu düşük kalıntı itkiyle (%5–45) tek motorlu tabanda mutlak
güvenlik kapılarını fiziksel olarak ulaşılamaz kıldı. 100'lük kabul havuzlarında (9000/9001/9002)
**4–9 düşük irtifa `engine`** senaryosu vardır; tek motorlu tabanda KAPI 4 güvenlik şartı
**%97/100 imkânsızdır**. Plan kararı da "Hedef iki motor"dur; W12 D1 KAPI 1 fallback'i yalnız
arıza maskeli dönemde seçilmişti.

**2×76000 N ile ilk ölçüm (44+145, gerçek arızalarla):** DEFAULT AP **35/40** (engine 1, cg 3);
eski seed 1040 AP **36/40** (engine 4, cg 0). AP iyileştirmesi iki motorda da şarttır, ancak
hedef artık fiziksel olarak mümkündür.

**Yeni taban (`airframe/definition.py`, A3 ek2):** `default_aircraft_definition()` artık
`AircraftDefinition.example()` ile **birebir aynı 2×76000 N = 152 kN** tanımıdır (tek fark motor
bloğuydu; `DEFAULT_ENGINE_COUNT_OVERRIDE = None` = 2 motor, `1` yalnız ölçüm/deney amaçlı).
- Parmak izi: **`cb3cd636aed54b5f…`** (eski 1×129000 taban `9b8ffda2d75f…` — tarihsel).
- Motor yaması: toplam ölçek 152000/129000 = **1,178295** bant içi (0.30–1.60); motor başına
  0,589147; motor dosyası yamalanır.
- Statik itki: **151 978,55 N / 152 000 N = 0,999859** (±%3 içinde); simetri farkı **0**.
- `F16_GEN0_SOURCE` ankrajı (1×129000 N) ve `contracts/examples/*` **değişmedi** (donmuş örnek
  `aircraft_def.example.json` zaten 2×76000 N'dir).
- `--aircraft example` ve `example_two_engine` artık birebir aynı tanımdır (alias korunur).

## 3. A3 — Kritik altyapı, admin parity ve test sağlığı (A4)

| Bulgu | Düzeltme (kanıt) |
|---|---|
| `_PersistentPoolRunner` düşen dilimlerde `infra_failure=False` | `engine/worker.py`: `_drop` / eksik özet fallback'i `summarize(..., infra_failure=True, infra_error=<kısa hata>)`; `_is_infra_failure` açık bayrağı tanır (eski imza fallback'i korunur). `tests/test_engine_worker.py` +32 satır. |
| `numpy` bağımlılık değil, CI `.[dev]` koleksiyonu kırılır | `pyproject.toml`: `dependencies = ["numpy>=1.26,<3"]`. |
| CI `test` timeout 15 dk < ~31,6 dk tam paket | `.github/workflows/ci.yml`: `timeout-minutes: 60`; `actions/setup-node@v4` (node 20); `actions/upload-artifact@v4` (`if: always()`, `gate_*.json`, `if-no-files-found: warn`); pre-commit `ruff` `v0.17.7`. |
| `profile._task_count` sabit 5 dilim varsayımı | `runner_jsbsim/profile.py`: `_task_count(count, batch_size, workers=DEFAULT_WORKERS)`, `_effective_workers`/`_projected_wall_s` `workers` geçirir. Prob: `_task_count(10,4,10)=10`, projeksiyon 13,0 sn; `(250,4,10)=70`, `(250,4,12)=71`; tüm (count×workers) matrisinde `plan_batches+chunked` ile birebir. `runner_jsbsim/README.md` profil modeli W12.6 notuyla güncel. |
| Admin SQL agregatları `infra_failure=1` done işleri oranlara katıyor | `engine/store.py` (16 sorgu `COALESCE(infra_failure,0)=0`), `admin/evaluation.py` (`weighted_metrics`, `breakdown`), `admin/server.py`: `outcomes`/`weighted`/`max_g`/`breakdown` kovaları/`done_summaries` infra hariç; `infra_failures`/`counts.done`/`rows` tüm işler. `tests/test_admin_evaluation.py` +84 (parity), `test_queue_store.py`, `test_admin_server.py`, `test_admin_sql_eval.py` güncellendi. |
| `px4_twin/verification._default_def` 3 kazançlı kopya | `px4_twin/verification.py`: tembel `from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF` + `deepcopy` (tek kaynak, 29 kazanç); stdlib-only import korunur. |
| `.gitignore` `scratch/` yok | `.gitignore`: `scratch/`, `.scratch/`, `tmp/`. |
| A4 — kırılgan testler / sim koleksiyonu | `aerosandbox` üst düzey importları try/except + `pytest.mark.skipif` (`test_w11_aero_model/families/screening`); duvar saati eşikleri gevşetildi; `test_schema_v110` canlı artefakt bağımlılığı kaldırıldı; A1/A3 pin + regresyonları (`test_w12_6_failures.py`, `test_flight_wiring.py` +115, `test_twin_step.py`, `test_w12_d1_multimotor.py`). A4 turunda `pytest --collect-only` **2152 test** (sim'siz koleksiyon güvenli); bu turda A2 testleriyle **2178 collected**. |

**Açık kalan altyapı bulguları (A7 matrisinden):** bağımlılık üst sınırı/lock dosyası yok
(`numpy` dışında), action'lar SHA yerine major tag ile pinli, `__version__ = "0.1.0"` sabitleri
(`snapshots/`/`px4_twin/`/`px4_sitl/`), `test_physics_w10`/`test_morphology`/`test_morph_feedback`
`@pytest.mark.sim` eksikliği, 106 admin HTTP testi işaretsiz, `px4_sitl` test kapsamı,
`test_w12_d2_selection`/`test_w12_d3_loop` `slow` işareti, `test_baseline_gate` fake-passthrough
testi, atıl artifact temizliği. Bunlar bu turun kapsamı dışında bırakıldı; koordinatör kararıyla
sonraki tura kalır.

**A5 doküman:** W12.5 kapsam düzeltmeleri (`docs/w12_d4_raporu.md`, `w12_4`, `w12_3`, tarihsel
rapor başları), `contracts/README.md` `flight_summary` 1.4.0 + `fuel_route_kg`, şema kök
açıklaması (yalnız `description`), iki motorlu taban ve admin/infra semantiği README/docstring
güncellemeleri, bu rapor ve `CHANGELOG.md` W12.6 bölümü.

**A6 — `scripts/w12_6_ap_validation.py`:** otopilot yakıt/güvenlik **geliştirme** doğrulama aracı
(KAPI 4 kabul aracı DEĞİL; JSON `is_kapi4_acceptance=false`). 5 tohum (varsayılan 1040–1044)
sentez (`--reuse-dir` ile önbellek), ara kapı 44+145 × 20 ≥ 38/40, sabit-rota yakıt farkı hedefi
≤ `--fuel-max-rel` (−%2) ve AP full_rate ≥ DEFAULT; çıktı `schema="w12_6_ap_validation/1"`,
Türkçe `reasons`, çıkış 0/1/2. Gerçek koşu: `artifacts/w12_6_ap_validation/ap_validation.json`.

**A7 — bağımsız denetim özeti:** `%TEMP%\ivmex\w12\d36\a7\A7_DENETIM_RAPORU.md` (15:30 anlık
görüntüsü): 38 bulgu → **19 D, 3 K, 16 A**; kritik 4/4 düzeltildi (worker infra_failure, numpy,
sim koleksiyonu, CI timeout). Kalan açıklar §3 sonunda listelendi; W12.5 tutarlılık bulguları
(w12-v1/v2 kapsamı, D4 r2 "koşuluyor" başlıkları, README iddiaları) bu turda A5 tarafından
kapatıldı (README hariç — sürüm kapanışı).

## 4. A2 — Yakıt-duyarlı otopilot sentezi (tamamlandı, `85b66aa`)

**Tasarım (`px4_twin/synthesis.py`, `px4_twin/controller.py`):**
- Amaç fonksiyonunda **`DEFAULT_WEIGHTS["fuel_route_kg"] = 0.10** (sabit-rota yakıtı, flight_summary
  1.4.0); ham `fuel_per_nm_kg` ağırlığı 0.0'da kalır. İzleme RMS ağırlıkları:
  `speed_track_rms_kt 0.005`, `alt_track_rms_ft 0.00012`. Güvenlik terimleri (outcome_fail 100,
  crash 60, go_around/hard_landing 40, no_touchdown_float 30...) yakıt terimine baskın kalır.
- **`ENERGY_PARAMS` 24** (yakıt kaldıraçları önce + `climb_speed_guard_kt`); `_EG_BOUNDS` kaba
  adımlar; **`_EG_START`/`_GAIN_START` yakıt-duyarlı sıcak başlangıç** (`p3_theta_min −0.05`,
  `low_speed_thr_kp 0`, `p4` margin 15/15, `sb_off 200`, `xtk 0.40`; throttle `kp 0.0015`,
  `ki 0.0001`; `fw_throttle_ki` alt sınırı 0.0001).
- **`FLIGHT_CALL_BUDGET` 360**; havuz uçuş işçisi varsayılanı **10** (`min(10, cpu, havuz)`).
- Arıza-fazı havuz sınıfları: `gear_up_landing 9.0`, `engine_severe 5.0`, `engine_climb_severe 6.0`,
  `engine_takeoff_severe 5.0`, `engine_climb_takeoff_heavy 4.0`, `engine_degraded_heavy 3.0`,
  `flap_gear_landing 1.0` (`_SOURCE_POOL_SEEDS=1`); göbek inişi ve ciddi motor sınıfları havuzda.
- `px4_twin/controller.py`: `_EG_DEFAULTS` 37 → **41** (`climb_speed_guard_kt 0.0`,
  `climb_speed_guard_theta_max_rad 0.05`, `ground_rudder_kt 0.0`, `xtk_bank_limit_rad 0.20`;
  eski tanımlar bayt-eşit). **`xtk_bank_limit_rad = 0.40` asimetrik itki trimini çözdü:**
  `m145-000006` 40/40, `w12base+0.40` 40/40. Kök neden: tek motor kaybında yerde/yaklaşmada
  yanal dönüş `_XTK_BANK_LIMIT=0.20 rad` ile sınırlıydı → 12,6 km sapma; geniş limit merkez
  hattına dönüşü sağlar.

**Ara kapı (44+145, 40 uçuş, eşik ≥ 38/40) ve yakıt — 5 tohum final (`synth_v7`, resmî `row_fuel_per_nm`):**

| Tohum | Kapı | Resmî sabit-rota yakıt farkı | Ham rel | Full D→AP | \|td hata\| med. (kt) | G iniş p90 | Yapı (`loop_structure`) | Süre (s) |
|---|---|---|---|---|---|---|---|---|
| 1040 | **40/40** | **−%0,57** | −%1,13 | 35/40 → 40/40 | 8,25 | 2,699 | `cascade_vs+flare_hddot+speed_accel` | 366,2 |
| 1041 | **39/40** | **−%0,85** | −%0,93 | 35/40 → 39/40 | 5,15 | 2,754 | `rate_pi+flare_hddot` | 359,3 |
| 1042 | **39/40** | **−%0,68** | −%0,89 | 35/40 → 39/40 | 2,53 | 2,709 | `rate_pi` | 428,8 |
| 1043 | **40/40** | **−%0,87** | −%0,88 | 35/40 → 40/40 | 4,28 | 2,738 | `low_alt_guard+flare_hddot` | 426,3 |
| 1044 | **40/40** | **−%0,68** | −%0,08 | 35/40 → 40/40 | 3,35 | 2,762 | `base` | 297,1 |

- **Ara kapı 5/5 ≥ 38/40** (1040/1043/1044 40/40; 1041/1042 39/40). Kalan 2 non-full:
  **1041 `m145-000015` HL 3,074 g** (sınırda); **1042 `m145-000012` `no_touchdown_float`
  partial**. Toplam 5 tohumda 0 crash, 1 HL, 1 float.
- **Yakıt 5/5 tohum DEFAULT'ın ALTINDA** (resmî `row_fuel_per_nm`, 44+145): **−%0,57, −%0,85,
  −%0,68, −%0,87, −%0,68**; ham rel −%1,13…−%0,08. Paired medyan (44/145): −%0,09/+%0,03,
  −%0,35/−%0,22, −%0,39/−%0,16, −%0,15/−%0,06, −%0,03/+%0,06; birleşik ortalama −%0,06…−%0,39
  (1044'te +%0,04 — sınırda).
- Referans DEFAULT (aynı 44+145 yakıt havuzu): full **35/40 (%87,5)**, |td hata| medyan
  **53,63 kt**, G iniş p90 **3,07**; AP'ler full **39–40/40**, |td hata| **2,53–8,25 kt**,
  G iniş p90 **2,70–2,76**.
- Tüm tohumlar `method="structured"`; `flight_calls=340 ≤ 360`; süre 297–429 s (10 işçi; iki
  paralel koşuda 359–429 s); determinizm OK; `ruff check px4_twin` temiz; `px4_twin.verification`
  29/29.

**`scripts/w12_6_ap_validation.py` gerçek koşu (geliştirme aracı — KAPI 4 kabul aracı değil):**
- Koordinatör `--fuel-max-rel -0.02` ile `artifacts/w12_6_ap_validation/ap_validation.json`:
  **KALDI 0/5** — yalnız yakıt hedefi −%2'nin üstünde; ara kapı 5/5 geçti.
- `--fuel-max-rel -0.005` (geliştirme eşiği −%0,5) ile aynı araç: **GEÇTİ 5/5** (scratch
  `%TEMP%\ivmex\w12\d36\a2\validation_v7_m05.json`, 196,6 s).
- **Not:** KAPI 4'ün −%5'i ve birlikte tasarım (şampiyon yakıtı < gövde-yalnız DEFAULT AP) ayrıca
  D4/9002'de ölçülecek; AP'nin DEFAULT'a göre negatif olması co-design için gerekli ilk adımdır.

**Dürüst riskler (A2):**
- **−%2 hedefi tutmadı:** fizik gerekçesi — 2 motorlu rölanti 0,175 kg/s + rota kredisi
  2,48 kg/nm, başabaş ~264 kt; DEFAULT rölantide 340 kt süzülüp ~200 kt'de temas ediyor; W12
  zarfı 150 kt temas için 15–20 s daha uzun finâl → ~%0,3–0,5 maliyet.
- Paired medyan 1044'te +%0,04 / 1040 seed 145'te +%0,03; sıcak başlangıç gövde profiline duyarlı;
  `climb_speed_guard_kt` aranıyor ama açılmadı; kalan 2 non-full (yukarıda).
- KAPI 4 performans şartı (≤ −%5 + GA üst < 0) bu sonuçlarla henüz karşılanmış sayılmaz;
  D4/9002'de ölçülecek.

> **Önceki tur (tarihsel):** 3. tur ara tablosu (`synth_v3`): kapı 39/38/37/35/39, yakıt
> +%0,34…+%1,30, 1042/1043 göbek inişi crash ve `m145-000006` asimetrik itki goaround. Bu final
> turda havuz sınıfları (`gear_up_landing`, `engine_*_severe`), `xtk_bank_limit_rad=0.40` ve
> yakıt-duyarlı sıcak başlangıçla çözüldü; ara tablo tarihseldir.

## 5. W12.5 sözleşme/schema ve kapsam düzeltmeleri

- `contracts/README.md`: `flight_summary` **1.3.0 → 1.4.0** (geriye-uyumlu, W12.5) bölümü ve
  `fuel_route_kg` satırı (`number ≥ 0 | null`, 80 nm sabit rota yakıtı; üretici
  `runner_jsbsim/flight.py::run_flight` → `runner.py::summarize`; tüketici
  `orchestrator/selection_w12.py::row_fuel_per_nm` / `scripts/w12_acceptance.py`).
- `contracts/schemas/flight_summary.schema.json`: **yalnız kök `description`** metnine 1.4.0
  cümlesi eklendi; `x-version` (1.4.0), `properties`, `required`, `minimum`, `contracts/examples/*`
  değişmedi (`versions.json` zaten 1.4.0 / min_accepted 1.0.0).
- W12.5 kapsam notları: `docs/w12_d4_raporu.md` başlık + D4 r2 bloğu + §1 tablosu artık
  **w12-v1 çağı + A1 öncesi + tek motor** olduğu için geçersiz/tarihsel olarak işaretlendi;
  kabul aracının `score_version="w12-v1"` köklerini reddettiği (`AcceptanceError`, CLI çıkış 2)
  yazıldı; §2 komutları, §3 (`score_version="w12-v2"`), §4 (KAPI 3 d33 geçmişi geçersiz), §5
  (README taraması), §6 kontrol listesi (W12.6 kökleri + 9002) ve §7 (W12.6 açık işler) güncellendi.
  `docs/w12_4_chunk_watchdog_duzeltmesi.md` giriş "Durum" bloğu §7 sonucunu özetler; `w12_3`
  satır 85 "koşuluyor" çelişkisi §6 sonucuna atıfla düzeltildi; `w12_2`, `w12_3`, `w12_d1`,
  `w12_d2`, `w12_d31` raporlarının başına tarihsel W12.6 notu eklendi.
- İki motorlu taban ve admin/infra semantiği: `scripts/baseline_gate.py`, `scripts/w12_2_autopilot_gate.py`,
  `orchestrator/run0.py`, `orchestrator/w12_loop.py`, `airframe/xml_export.py`,
  `runner_jsbsim/flight.py` (yalnız docstring/yorum), `airframe/README.md`,
  `runner_jsbsim/README.md`, `scripts/README.md`, `engine/README.md`, `admin/README.md`,
  `docs/w6_queue_admin_report.md`, `plan.md`.

## 6. W12.6 doğrulama koşuları — KAPI 3 KALDI; D4 / KAPI 4 başlatılmadı

> **W12.7 notu (2026-12-29):** Bu bölümdeki w126 KAPI 3 sonucu (güvenlik 1/20 = %5, KALDI)
> W12.7 düzeltmeleriyle aşıldı: aynı tohum ve aynı eşiklerle `artifacts\w12_gate3_seed47_w127`
> **GEÇTİ: 13/20 = %65**; D4 `artifacts\w12_gate4_w127_s43` / `..._s44` tamamlandı; son denetim 9002
> (üçüncü kez) **KAPI 4 KALDI** (`gate4_passed=false`).
> Güncel durum: [`docs/w12_7_duzeltme_raporu.md`](w12_7_duzeltme_raporu.md).

**Durum (2026-12-28):** A1–A7 tamamlandı (A2 finali `85b66aa`, tam paket `fef5619`). Doğrulama
koşuları yapıldı: KAPI 1 tazelemesi DEFAULT AP ile **35/40 (KALDI)**, KAPI 2 satırları geçti,
**KAPI 3 seed 47 (w12-v2) güvenlik satırında KALDI: güvenlik geçen finalist 1/20 = %5,0 < %50**.
Plan kuralı ("bir kapı geçilmeden sonraki dalga başlamaz") gereği **D4 (20 nesil × 2 tohum) ve
9002 son denetimi başlatılmadı**; eşikler değiştirilmedi; sürüm 0.20.0, README düzeltmeleri ve
`main` birleştirmesi yapılmadı.

**Eşikler değiştirilmedi:** KAPI 4 performans `fuel_rel_delta ≤ −%0,05` + GA üst < 0; güvenlik
`full_rate ≥ %97/100` + `evaluate_safety.ok`; birlikte tasarım şampiyon < `champion_airframe_only`
(+ güvenlik); tekrarlanabilirlik ikinci şampiyon tabanı geçer. KAPI 3 güvenlik ≥ %50; ara kapı
5 tohum × 40 uçuş ≥ 38/40. Geliştirme hedefi −%2 ara basamaktı; A2 finalinde 5/5 tohum bu hedefi
tutmadı (bkz. §4), −%0,5 geliştirme eşiği 5/5 geçti; KAPI 4 eşiği (−%5) değişmedi.

**Geçersiz (tarihsel) kanıtlar:** `artifacts/w12_gate*`, `artifacts/w12_2_ap_gate`,
`artifacts/w12_gate4`, `artifacts/w12_gate4_seed44`, `artifacts/w12_gate4_r2`,
`artifacts/w12_gate4_seed44_r2`, 9000/9001 denetimleri — w12-v1 + A1 öncesi fizik + tek motor;
kabul aracı w12-v1 köklerini reddeder (CLI çıkış 2).

**W12.6 koşu sonuçları (`artifacts\w12_*_w126*`):**

- **KAPI 1 tazelemesi** (`artifacts/w12_gate1_w126/gate.json`, `--mode all`, example = 2×76000,
  DEFAULT AP, 44+145, 48,67 s): gate **35/40 (%87,5) < 38 → KALDI** (seed 44: 18/20 —
  `m44-000003` cg_shift@climb goaround_abort, `m44-000012` sensor_noise@takeoff HL 3,5165;
  seed 145: 17/20 — `m145-000003` cg_shift@landing GA, `m145-000006` engine@takeoff GA,
  `m145-000019` cg_shift@climb HL 3,0703). continuity 450↔449: fark 1 (≤1) → GEÇTİ;
  symmetry %0,0000 → GEÇTİ; static-thrust 151 978,55 N / 152 000 = 0,999859 → GEÇTİ;
  tam paket **2182 passed** (788,99 s) → GEÇTİ. **Dürüst not:** W12.1'deki 39/40 (1×129000,
  arıza maskeli) geçersizdir; A1 dürüst arıza fiziğiyle DEFAULT AP 2×76000 tabanda 35/40;
  "Sentez, sağlam taban ≥38/40" (KAPI 2) satırı 5/5 tohumla (40/39/39/40/40) geçer.
- **KAPI 2 tazelemesi:** sentezli AP 5 tohum (1040–1044) 44+145: 40/39/39/40/40 → 5/5 ≥ 38/40
  GEÇTİ; resmî rota yakıtı DEFAULT'a göre −%0,57…−%0,87 (5/5 < 0); `w12_6_ap_validation` −%2
  hedefiyle 0/5 KALDI (geliştirme hedefi), −%0,5 eşiğiyle 5/5 GEÇTİ. 18,6 m kanat sondası
  (2×76000 + A2 sentez, seed 5, havuz 1005): sentezli **17/20** (3 `no_touchdown_float`,
  0 failure; |td| medyan 2,49 kt) ≥ 15/20 GEÇTİ; DEFAULT AP 6/20.
- **KAPI 3** (seed 47, 5 nesil, w12-v2, `artifacts/w12_gate3_seed47_w126`, 2805 s, 0 hata):
  5/5 nesil, `errors=[]`, **2328/2328 uçuş**, **21 farklı gövde** → bu satırlar GEÇTİ;
  **güvenlik geçen finalist 1/20 = %5,0 < %50 → KALDI** (d33 12/20 = %60, A1 öncesi ve arızalar
  ikiz modda maskeliydi). Finalist değerlendirme uçuşları 301/400 tam (%75,3); 99 başarısız:
  flap_gear@approach 21, none@cruise 15, engine@climb 14, sensor_noise@approach 8,
  flap_gear@landing 7, engine@takeoff 6, cg_shift@cruise 5, engine@cruise 4, engine@approach 4,
  diğer 15; vetolar: inis_g_ihlali 18, hard_landing_artisi 16, temas_hizi_hatasi 9, crash_artisi 5.
  Terfi yok (şampiyon gen 0 tabanı 6400 kg, `cb3cd636aed5…`); gen 3'te `g003-c06` eval 20/20 +
  yakıt −%3,83 ile `promising` oldu, 250'lik onay havuzunda `hard_landing_artisi` (3 vs 2;
  izin 2,5) + `inis_g_ihlali` (p90 3,2577 > 3,0) → `held`.
  **Tanı:** taban gövde için sentezlenen tek AP (A2 sıcak başlangıç: `low_speed_thr_kp=0`,
  `p4_margin 15/15`, `sb_off=200`, `xtk 0,40` …) dürüst arıza senaryolarında (engine@climb/takeoff/
  cruise, flap_gear@approach, cg_shift, sensor_noise) CMA ile mutasyona uğramış aday gövdelerde
  taşınmıyor. Aday gövdesi g000-c12 + AP 1040 (eval 1520): yeni AP 15/20; `low_speed_thr_kp=0,03`
  → 18/20; `p4_margin 170/215` → 18/20; eski d33 AP'si 17/20 (kalan 3 engine HL 3,35–3,45);
  d33 AP'leriyle karşı-olgu (20 finalist, aynı havuzlar): 4/20 = %20; yarım adım aday gövde
  (×0,5 delta, 4 finalist): 13–17/20 tam, hiçbiri güvenli değil. Yani A2'nin AP'si geri alınsa
  bile KAPI 3 güvenlik satırı bu tabanla geçmiyor.
- **KAPI 4 / D4:** başlatılmadı (KAPI 3 KALDI). D4 komutları (yeni bir plan kararı olmadan
  koşulmaz; 9002 son denetimi yalnız bir kez kullanılabilir): `artifacts\w12_gate4_w126_s43` ve
  `artifacts\w12_gate4_w126_s44` (`run-gens --strategy w12 --n 20 --count 20 --seed 43|44`),
  ardından `scripts\w12_acceptance.py --run-root artifacts\w12_gate4_w126_s43 --second-run-root
  artifacts\w12_gate4_w126_s44 --seed 9002 --count 100 --workers 24` (üçüncü kez notu).

| Ölçüt | W12.6 ölçümü | Durum |
|---|---|---|
| KAPI 1 taban (44+145, DEFAULT AP) | 35/40 (%87,5) | **KALDI** (eşik 38/40; sentezli AP ile 5/5 ≥ 38/40) |
| KAPI 1 continuity / symmetry / static-thrust / testler | 1 / %0 / 0,999859 / 2182 passed | GEÇTİ |
| KAPI 2 sentez (5 tohum) / kanat 18,6 m / temas hızı | 40/39/39/40/40 / 17/20 / medyan 2,5–8,3 kt | GEÇTİ |
| KAPI 3 (seed 47, w12-v2) | 5/5 nesil, 0 hata, 2328 uçuş, 21 gövde; **güvenlik 1/20 = %5** | **KALDI** |
| KAPI 4 güvenlik / performans / birlikte tasarım / tekrarlanabilirlik | **başlatılmadı** (KAPI 3 KALDI) | — |
| KAPI 4 kapısı | **başlatılmadı — yeniden koşulmadı** | — |

**W12.7 (2026-12-29):** w126 sonucu W12.7 düzeltmeleriyle aşıldı — KAPI 3 seed 47 w127
`artifacts\w12_gate3_seed47_w127` **GEÇTİ: 13/20 = %65**; D4 `artifacts\w12_gate4_w127_s43` /
`..._s44` tamamlandı; son denetim 9002 (üçüncü kez) **KAPI 4 KALDI** (`gate4_passed=false`).
Ayrıntı: [`docs/w12_7_duzeltme_raporu.md`](w12_7_duzeltme_raporu.md) §6.

## 7. Dürüst notlar / riskler

1. **Hiçbir eşik gevşetilmedi; W12.6 KAPI 4 sonucu yoktur.** D4 r2/9001 (w12-v1 + A1 öncesi +
   tek motor) geçersizdir; sürüm 0.20.0, README düzeltmeleri ve `main` birleştirmesi KAPI 4
   geçene kadar yapılmayacaktır (plan §5/§9).
2. **A1 etkisi büyük:** gerçek arıza fiziğiyle 44+145 DEFAULT 34→27/40, eski seed 1040 AP
   39→33/40; tüm eski kapı/denetim sonuçları geçersizdir. KAPI 1/2/3 ve ara kapı yeniden
   koşulmadan D4 anlamsızdır; KAPI 1/2/3'ten biri düşerse D4 başlamaz.
3. **A2 yakıt-duyarlı sentez tamamlandı (`85b66aa`):** 5 tohum ara kapıyı geçti
   (40/39/39/40/40 ≥ 38/40; DEFAULT 35/40), resmî sabit-rota yakıtı DEFAULT'a göre 5/5 negatif
   (−%0,57…−%0,87; ham −%1,13…−%0,08). `scripts/w12_6_ap_validation.py` −%2 hedefiyle 0/5
   KALDI, −%0,5 geliştirme eşiğiyle 5/5 GEÇTİ. Dürüst sınır: −%2 hedefi fizik gerekçesiyle
   tutmadı (rölanti/rota kredisi başabaş ~264 kt; W12 150 kt temas zarfı ~%0,3–0,5 maliyet);
   paired medyan 1044'te +%0,04; kalan 2 non-full (1041 `m145-000015` HL 3,074 g sınırda;
   1042 `m145-000012` `no_touchdown_float` partial); `climb_speed_guard_kt` açılmadı; sıcak
   başlangıç gövde profiline duyarlı. KAPI 4 −%5 ve co-design D4/9002'de ölçülecek. Ayrıntı:
   `docs/w12_6_duzeltme_raporu.md` §4.
4. **Onay havuzu dedupe etkisi:** W12.5 dedupe'ı `count=250` onay havuzlarını 12–16 satır
   değiştirdi (aynı seed aynı havuz değil); `count=100` kabul ve `count=20` güvenlik havuzları
   yapısal olarak değişmedi. Eski/yeni onay kararları birebir aynı senaryo kümesiyle
   kıyaslanmamalıdır.
5. **Tarihsel dokümanlar:** `docs/w12_2_*`, `w12_3_*`, `w12_d1`, `w12_d2`, `w12_d31`, `w12_d3`,
   `w12_4` ve `docs/w12_d4_raporu.md` §1'deki D4 r2/9001 kaydı tarihseldir; güncel taban
   2×76000 N, arızalar twin'de gerçek, ölçüt w12-v2'dir.
