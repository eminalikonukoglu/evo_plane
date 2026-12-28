# W12.6 — Gerçek Arıza Fiziği, İki Motorlu Taban, Kritik Altyapı/Test ve Yakıt-Duyarlı Sentez

Tarih: 2026-12-28 · Dal: `w12-onarim` · Taban: `9e73240` + çalışma ağacında A2
(`px4_twin/synthesis.py`, `px4_twin/controller.py`) ve A3 ek2 (`airframe/definition.py` — taban
2×76000 N) + A4 testleri
Rol: **A5** (doküman / entegrasyon) · Durum: **KAPI 4 henüz yeniden koşulmadı.** W12.4/D4 r2 +
9001 kaydı **w12-v1 çağında, A1 arıza fiziği düzeltmesi ve W12.5 `w12-v2` ölçütü öncesi, tek
motorlu tabanla** üretildiğinden geçersizdir; yeni geçerli KAPI 4 W12.6 D4 koşuları
(`artifacts\w12_gate4_w126_s43`, `artifacts\w12_gate4_w126_s44`) ve son denetim **9002** (üçüncü
kez) sonrası bu raporun §6'sına eklenecek — **yer tutucu**. Eşikler değiştirilmedi; sürüm 0.20.0,
README iddia düzeltmeleri ve `main`'e birleştirme yapılmadı.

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

## 4. A2 — Yakıt-duyarlı otopilot sentezi (3. tur sürüyor)

**Tasarım (`px4_twin/synthesis.py`, `px4_twin/controller.py` — çalışma ağacı):**
- Amaç fonksiyonuna **`fuel_route_kg` ağırlığı 0.10** eklendi (sabit-rota yakıtı, flight_summary
  1.4.0; ham `fuel_per_nm_kg` ağırlığı 0.0'da kalır). Güvenlik terimleri (outcome_fail 100,
  crash 60, go_around/hard_landing 40, no_touchdown_float 30...) yakıt terimine baskın kalır.
- İzleme RMS ağırlıkları düşürüldü: `speed_track_rms_kt` 0.02 → 0.005, `alt_track_rms_ft`
  0.0005 → 0.00012 (DEFAULT AP'nin yakıt-verimli süzülme profili cezalandırılmasın diye).
- `ENERGY_PARAMS` 15 → **23** (yakıt kaldıraçları önce: `p3/p4/p5_theta_min_rad`,
  `p3/p5_speed_margin_kt`, `sb_margin_kt`, `sb_off_kt`, `p5_flat_theta_min_rad`, ... ve düşük
  itki tırmanış koruması **`climb_speed_guard_kt`** — varsayılan 0 = kapalı, eski tanımlar
  bayt-eşit); adımlar kaba (tek hamlede yakıt-duyarlı uca ulaşmak için).
- `FLIGHT_CALL_BUDGET` 240 → **300** uçuş çağrısı (30 adaylık); havuz uçuş işçisi varsayılanı
  **`min(10, cpu, havuz)`** (önce 8).
- Arıza-fazı havuz sınıfları: `engine_takeoff/climb/cruise/approach/landing`, `cg_shift_*`,
  `flap_gear_*`, `engine_heavy/light` (greedy havuz aynı türün farklı faz/ağırlık varyantlarını
  da kapsar).

**Mevcut sonuçlar (3. tur, `synth_v3`; koordinatör/A2 finaliyle güncellenecek):**

| Tohum | Kapı (40 uçuş, eşik 38) | Sabit-rota yakıt farkı (DEFAULT'a göre) | Full D→AP | \|td hata\| med. (kt) | G iniş p90 | Durum |
|---|---|---|---|---|---|---|
| 1040 | 39/40 | +%0,34 | 35/40 → 39/40 | 4,53 | 2,67 | KALDI (yakıt) |
| 1041 | 38/40 | +%1,06 | 35/40 → 38/40 | 4,95 | 2,85 | KALDI (yakıt) |
| 1042 | 37/40 | +%1,07 | 35/40 → 37/40 | 1,99 | 2,61 | KALDI |
| 1043 | 35/40 | +%1,30 | 35/40 → 35/40 | 5,21 | 3,16 | KALDI |
| 1044 | 39/40 | +%0,40 | 35/40 → 39/40 | 2,88 | 2,81 | KALDI (yakıt) |

- Referans DEFAULT (aynı 44+145 × 20 yakıt havuzu): full **35/40 (%87,5)**, sabit-rota medyan
  **3,7181 kg/nm** (ham 3,7367), |td hata| medyan 53,63 kt.
- Önceki sentez tabanına (`w12base`) göre yakıt farkı **+%2,73 → +%0,34…+%1,30** aralığına indi;
  ancak 5 tohumun hiçbiri **−%2 geliştirme hedefini** (ve KAPI 4'ün −%5'ini) karşılamadı
  (`passed=false`, 0/5).
- Açık sorunlar: **1042/1043'te göbek inişi crash** (güvenlik kapısı 37/40 ve 35/40 ile
  kaldı), **`m145-000006` asimetrik itki goaround** (engine takeoff'ta tek motor kaybı),
  yakıt hedefi −%2 henüz değil.
- **Devam eden 3. tur:** havuz sınıfı genişletme, asimetrik itki trim (go-around), yakıt < DEFAULT
  hedefi. **Bu satırlar koordinatör/A2 finaliyle güncellenecek**; nihai sentez ve 5 tohumluk
  doğrulama `scripts/w12_6_ap_validation.py` ile yeniden koşulmalıdır.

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

## 6. D4 / KAPI 4 — yer tutucu (henüz yeniden koşulmadı)

**Eşikler değiştirilmedi:** KAPI 4 performans `fuel_rel_delta ≤ −%0,05` + GA üst < 0; güvenlik
`full_rate ≥ %97/100` + `evaluate_safety.ok`; birlikte tasarım şampiyon < `champion_airframe_only`
(+ güvenlik); tekrarlanabilirlik ikinci şampiyon tabanı geçer. KAPI 3 güvenlik ≥ %50; ara kapı
5 tohum × 40 uçuş ≥ 38/40. Geliştirme hedefi −%2 yalnız ara basamaktır, KAPI 4 eşiği değildir.

**Geçersiz (tarihsel) kanıtlar:** `artifacts/w12_gate*`, `artifacts/w12_2_ap_gate`,
`artifacts/w12_gate4`, `artifacts/w12_gate4_seed44`, `artifacts/w12_gate4_r2`,
`artifacts/w12_gate4_seed44_r2`, 9000/9001 denetimleri — w12-v1 + A1 öncesi fizik + tek motor;
kabul aracı w12-v1 köklerini reddeder (CLI çıkış 2).

**Yeni koşular (önerilen kökler, `artifacts\w12_*_w126*`):**
- KAPI 3: `python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 47 --root artifacts\w12_gate3_seed47_w126 --max-minutes 0`
- D4 1. evrim: `... --n 20 --count 20 --seed 43 --root artifacts\w12_gate4_w126_s43 --max-minutes 0`
- D4 2. evrim: `... --n 20 --count 20 --seed 44 --root artifacts\w12_gate4_w126_s44 --max-minutes 0`
- Son denetim (**9002 — üçüncü kez**; raporda açıkça "son denetim üçüncü kez koşuldu (9000, 9001, 9002)" yazılacak):
  `python scripts\w12_acceptance.py --run-root artifacts\w12_gate4_w126_s43 --second-run-root artifacts\w12_gate4_w126_s44 --seed 9002 --count 100 --workers 24 --json artifacts\w12_gate4_w126_s43\w12_acceptance.json`

| Ölçüt | W12.6 ölçümü | Durum |
|---|---|---|
| KAPI 3 (seed 47, w12-v2) | **BEKLENİYOR** | yer tutucu |
| KAPI 4 güvenlik | **BEKLENİYOR** | yer tutucu |
| KAPI 4 performans | **BEKLENİYOR** | yer tutucu |
| KAPI 4 birlikte tasarım | **BEKLENİYOR** | yer tutucu |
| KAPI 4 tekrarlanabilirlik | **BEKLENİYOR** | yer tutucu |
| KAPI 4 kapısı | **BEKLENİYOR — henüz yeniden koşulmadı** | yer tutucu |

## 7. Dürüst notlar / riskler

1. **Hiçbir eşik gevşetilmedi; W12.6 KAPI 4 sonucu yoktur.** D4 r2/9001 (w12-v1 + A1 öncesi +
   tek motor) geçersizdir; sürüm 0.20.0, README düzeltmeleri ve `main` birleştirmesi KAPI 4
   geçene kadar yapılmayacaktır (plan §5/§9).
2. **A1 etkisi büyük:** gerçek arıza fiziğiyle 44+145 DEFAULT 34→27/40, eski seed 1040 AP
   39→33/40; tüm eski kapı/denetim sonuçları geçersizdir. KAPI 1/2/3 ve ara kapı yeniden
   koşulmadan D4 anlamsızdır; KAPI 1/2/3'ten biri düşerse D4 başlamaz.
3. **A2 yakıt hedefinin uzağında:** mevcut 5 tohumda kapı 39/38/37/35/39 (3/5 geçti), yakıt
   farkı +%0,34…+%1,30 (DEFAULT'a göre); KAPI 4 performans şartı ≤ −%5 ve GA üst < 0'dır —
   aradaki açık ~5,3–6,3 puandır. 1042/1043 göbek inişi crash ve `m145-000006` asimetrik itki
   goaround çözülmeden 5 tohumun tamamı ara kapıyı geçemez; 3. tur sürüyor.
4. **Onay havuzu dedupe etkisi:** W12.5 dedupe'ı `count=250` onay havuzlarını 12–16 satır
   değiştirdi (aynı seed aynı havuz değil); `count=100` kabul ve `count=20` güvenlik havuzları
   yapısal olarak değişmedi. Eski/yeni onay kararları birebir aynı senaryo kümesiyle
   kıyaslanmamalıdır.
5. **Tarihsel dokümanlar:** `docs/w12_2_*`, `w12_3_*`, `w12_d1`, `w12_d2`, `w12_d31`, `w12_d3`,
   `w12_4` ve `docs/w12_d4_raporu.md` §1'deki D4 r2/9001 kaydı tarihseldir; güncel taban
   2×76000 N, arızalar twin'de gerçek, ölçüt w12-v2'dir.
