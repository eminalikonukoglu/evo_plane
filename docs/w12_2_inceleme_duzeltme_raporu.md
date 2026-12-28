# W12.2 — İnceleme Sonrası İniş Odaklı Düzeltme Turu (A5 durum raporu)

> **W12.6 notu:** Bu rapor 1×129000 tek motorlu taban, arıza maskeli twin mod ve w12-v1/v2 öncesi dönem koşullarıyla üretilmiştir; güncel taban 2×76000, arızalar twin'de gerçek; sonuçlar tarihseldir.

Tarih: 2026-12-24 · Dal: `w12-onarim` · Taban: `4a05996` + commit'siz çalışma ağacı
(A1/A3/A4 + A2 kaynak düzeltmeleri tamam; A5 testleri, `autopilot_def` şeması 1.2.0, ara kapı
betiği ve dokümanı tamam; **gerçek ara kapı koordinatör koşusunda GEÇTİ (5/5 otopilot,
198/200)**; KAPI 3 tekrarı koordinatör tarafından `artifacts/w12_gate3_seed47_d32` altında
koşuldu: 5/5 nesil 0 hata, 1308/1308 uçuş, 21 gövde, 0 terfi, **güvenlik 5/20 = %25 < %50 →
KAPI 3 KALDI**; eşik gevşetilmedi, D4 başlatılmadı)
Rol: **A5** (doğrulama / entegrasyon) · Durum: **A1/A2/A3/A4 kaynak tamam; gerçek ara kapı
GEÇTİ (5/5 otopilot, 198/200); KAPI 3 tekrarı KALDI (5/20 = %25)** — A5 kaynak dosyalara
yazmadı; `tests/*`, `scripts/*`, `contracts/*`, `docs/*`, `CHANGELOG.md` alanlarında çalıştı.
`git add/commit/checkout/restore` kullanılmadı.

> Kullanıcının `4a05996` incelemesi ve direktifi: "Evrimi durdurup önce inişi çözün:
> 1) otopilotu yalnız taban gövdede, tam görev uçuşlarıyla ve daha geniş havuzla ayarlayın
> (hedef hem sert inişi hem pas geçmeyi azaltmak); 2) kopya senaryoları ve ön eleme
> sızıntısını giderin; 3) farklı tohumlarla üretilen 5 otopilotun her biri taban gövdede
> 40 uçuşta en az 38 tam başarı alsın (yeni ara kapı); 4) ancak bundan sonra KAPI 3'ü aynı
> eşikle tekrarlayın." Bu raporda A1/A2/A3/A4 düzeltmelerinin kanıtları, A5 testleri/şema/
> ara kapı betiği ve KAPI 3 için kalan işler açıkça ayrılmıştır.

## 1. Kullanıcı bulguları → düzeltme eşlemesi

| # | Kullanıcı bulgusu (özet) | Düzeltme (A1/A2/A3/A4) | A5 kanıtı / durum |
|---|---|---|---|
| 1 | **Pas geçmeler raporlanmamış:** taban gövde yeni otopilotlarla 400 uçuşta 52 `goaround_abort`, 51 `hard_landing`; incelenen 15 pas geçmenin hepsi yere yakın aşırı hızlı alçalma (bir kısmı rüzgârsız/arızasız) | **A2 (tamamlandı):** kök neden LQR/TECS'in faz 5'te alçak irtifada alt hedefi 0'a dalıp 16 m/s batışa girmesiydi; `_eg_pitch_envelope()` tek W12 zarfı, TECS faz 5'te `AGL < p5_flat_agl_hi_ft (1100 ft)` iken devre dışı → eski gen2 LQR AP 44+145'te 40/40 (önce 20 GA). Tam görev sentezi + ceza ağırlıkları (`go_around=40`, `hard_landing=40`, `crash=60`, `no_touchdown_float=30`, ...) ile 5 tohumda 0 GA. **A4:** taban gövde için nesil başına TEK ortak sentez. **A5 ara kapı:** `goaround_count` (`goaround_abort` + summary `go_around`), `hard_landing_count`, `crash_count` ayrı raporlanır | A2 ölçümü: 5 tohum toplam **198/200 tam, 0 GA, 1 HL, 1 float**; `scripts/w12_2_autopilot_gate.py` + 11 test hazır; gerçek 5 AP koşusu koordinatörde — §4 |
| 2 | **Otopilot ayarı güvenilir değil:** aynı taban gövde 20 uçuşta 5–20 tam; ayar yalnız 6 kısa parçayla yapılıyor | **A4:** sentez artık **taban gövdede** (`default_aircraft_definition()`, `morph_genes` yok) ve nesil başına **tek** çağrı; tüm screened adaylar aynı AP'yi paylaşır. **A2 (tamamlandı):** sentezi tam görev uçuşlarıyla (`run_flight`, `use_twin_commands=True`, `cruise_speedup=1.0`) ve 20'lik havuzdan deterministik sınıf örtmesiyle seçilen **10 senaryoluk** havuzda yeniden yazdı; 8 yapı adayı (`LOOP_CANDIDATES`) + 12 çevrim parametresi + 15 enerji parametresi + 14 yapısal parametre koordinat inişi; bütçe 240 tam görev uçuşu; iç paralel `_FlightRunner` (8 işçi) | A2 ölçümü: 5 tohum **39/40, 40/40, 39/40, 40/40, 40/40** (198/200), 0 GA; süre 335–418 s; determinizm birebir. A5: `tests/test_w12_d2_synthesis.py` 17 test (14 hızlı + 2 sim + 1 slow gerçek), `tests/test_w12_d2_controller.py` 27 test, ara kapı betiği; §2.5, §4 |
| 3 | **Kopya senaryolar / `cg_offset_m` etkisiz:** 20'de ~16, 250'de ~180 etkin; cg uçuşu hiç değiştirmemiş | **A3:** legacy + generated XML'e her zaman sıfır-kütleli **`cg_trim` pointmass[0]** (JSBSim indeksi 0; payload sonra; `patches`'e yazılmaz; doğrulayıcılar zorunlu tutar). **A1:** `cg_offset_m` fiziksel uygulanıyor (`CG_OFFSET_MAX_M=0.5`, balast `min(800, fuel/2)` tanklardan düşülür, ikinci `run_ic`, ağırlık ±0,02 lb / CG ±0,05 in doğrulama; `mass_info`: `cg_offset_m`, `cg_trim_ballast_lbs`, `cg_trim_x_in`, `fuel_tank_lbs`; cg=0 bayt-eşit yol) | `tests/test_w12_2_cg.py` 6 test (4 hızlı: XML sıra/verify/determinizm, `_cg_offset_m`, senaryo etkin tekilliği; 2 sim: `_setup_fdm` ağırlık korunumu + hedef CG, gerçek `run_flight` m1500-000000 / m1500-000005). Ölçüm: cg dâhil tam kayıt 20/20, 60/60, 250/250 tekil (seed 44/145/1500/1800/1812); 250'de cg dışı çekirdeği aynı 12 çiftin hepsi cg ile ayrılıyor (ör. m1500-000000 ↔ m1500-000010: −0,05 ↔ +0,05) |
| 4 | **Ön eleme sızıntılı:** adaylar sonra puanlandıkları 20 senaryonun ilk 4'üyle seçiliyor | **A4:** ön eleme ayrı tohum havuzu: `prescreen_seed_for(g, base_seed) = 1800 + g + 3·offset` (`W12_PRESCREEN_SEED_BASE=1800`, `PRESCREEN_SEED_OFFSET_STRIDE=3`, `W12_PRESCREEN_SEED_MAX=1992`); `gen_mission_scenarios(4, prescreen_seed)` (count'tan bağımsız hep 4). Bantlar ayrık: sentez 1000–1486 · eval 1500–1776 · ön eleme 1800–1992 · onay 5000–5999. Nesil/olay/rapor: `prescreen_seed`, `eval_seed`, `prescreen.seed`, `prescreen.eval_seed`, `prescreen.scenario_ids = m1800+...`; olay `gen_started`/`candidates_prescreened` `prescreen_seed` taşır | `tests/test_w12_d2_selection.py::test_prescreen_seed_bands_disjoint_and_formula` (27 test dosyada); `tests/test_w12_d3_loop.py` akış pinleri (m1800/m1812/m1801); `test_prescreen_pool_separate_from_eval_and_always_four` (count=2'de bile 4 senaryo, eval m1500-* ayrık) |
| 5 | **%1 sert iniş toleransı 20 uçuşta işe yaramıyor:** 1/20 = %5 → tek HL adayı eliyor | **A4:** sayı tabanlı tolerans: `allowed = max(HARD_LANDING_TOLERANCE_MIN_COUNT=1.0, 0.01·n)`; veto YALNIZ `cand_hl > inc_hl` VE `cand_hl > allowed`; `checks["hard_landing_artisi"]` alanları `allowed_count`, `count_exceeds_tolerance`, `rate_exceeded` (= sayı sonucu, geriye uyum), `tolerance`; `thresholds["hard_landing_tolerance_min_count"]`; `_veto_detail_lines` yeni metin | `tests/test_w12_d2_selection.py::test_veto_hard_landing` matrisi: 20'de 1 → veto yok (need_more/250, terfi süreci engellenmez), 2 → veto; 100'de 1 → yok, 2 → veto; 250'de 1–2 → yok, 3 → veto; delta 0 → yok; aday<taban → yok; 250'de 1 HL + %5 iyi yakıt → promoted, 3 HL → held + metin pini. `tests/test_w12_d4_acceptance.py` 39 test (1/100 artık veto değil, 2/100 veto) |
| 6 | **Açık kalanlar:** iki motor, 25 kt hız tavanı, hiç seçilmeyen LQR | W12.2 kapsamı dışı bırakıldı (önce iniş + ara kapı + KAPI 3 tekrarı). Mevcut durum dürüstçe: varsayılan tanım 1×129000 N (KAPI 1 için `example_two_engine` 2×76000 ayrı ölçülür); TAS-rampa ölçümünde 25 kt mutlak tavanı hâlâ karşılanmıyor (göreli +%10 çalışıyor); LQR gerçek sentezde seçilmiyor (structured kazanıyor) | Açık iş; W12.1 raporu §7'deki notlar geçerli |

## 2. Yapılan düzeltmelerin kanıtları (A1/A3/A4 + A5)

### 2.1 A3 — `cg_trim` pointmass (XML)

- **Legacy `airframe/xml_export.py::export_f16_variant`** ve **generated `airframe/aircraft_xml.py::export_jsbsim_aircraft`**: `<mass_balance>` bloğuna her zaman **ilk** `<pointmass name="cg_trim">` eklenir; ağırlık `0.000` lb, konum (0, 0, 0) in; payload/aviyonik varsa ondan **sonra** gelir. `patches`'e yazılmaz → ankraj XML imzası yeni normaldir (`ANCHOR_XML_SHA256 = 60444ed884fa…`), iki export da bayt-eşit determinizmi korur.
- **Doğrulayıcılar:** `verify_variant` ve `verify_generated_variant` `mass_balance/pointmass[0]` adının `cg_trim` ve ağırlığının 0 olduğunu zorunlu denetler; generated payload yokken yalnız `cg_trim`, payload varken `["cg_trim", "payload-bay"]` sırası.
- **Kanıt:** `tests/test_w12_2_cg.py::test_generated_xml_cg_trim_first_verify_and_determinism` ve `test_legacy_export_cg_trim_first_verify_and_determinism`; `tests/test_w11_aircraft_xml.py` payload/pointmass pinleri güncellendi (2 pointmass, sıra); `tests/test_physics_w10.py` yeni sha pini. A3 scratch `w12_d32_a3_results.json`: legacy/generated default ve payload için `verify=True`, `first_pointmass_name="cg_trim"`, `deterministic_sha/bytes=True` (payload'lı legacy `cg_trim` + `payload-bay`).

### 2.2 A1 — fiziksel `cg_offset_m` (balast + ikinci `run_ic`) ve `mass_info`

- Sabitler: `CG_OFFSET_MAX_M=0.5`, `CG_TRIM_BALLAST_MAX_LBS=800.0`, `CG_TRIM_WEIGHT_TOL_LBS=0.02`, `CG_TRIM_CG_TOL_IN=0.05`, `M_PER_INCH=0.0254`.
- `_cg_offset_m`: alan yok / `None` / `bool` → 0,0; ±0,5 kabul; `"0.05"`, NaN, ±inf, |değer|>0,5 → Türkçe `ValueError` (sessiz kırpma yok).
- `_apply_cg_trim`: yalnız varyant yolunda ve cg≠0'da; ilk `run_ic` sonrası `m_p = min(800 lb, fuel×0,5)` yakıttan düşülür (önce dış tanklar 2–3, sonra iç 0–1), sıfır-kütleli `cg_trim` pointmass'ine (indeks 0) yazılır; balast X moment dengesinden; ikinci `run_ic`; toplam ağırlık ±0,02 lb, `inertia/cg-x-in` hedef ±0,05 in doğrulanır; sapma → `RuntimeError`. cg=0 yolunda ek yazım/ikinci `run_ic` yoktur.
- `mass_info` / `run_flight` `aircraft_variant.mass`: `cg_offset_m`, `cg_trim_ballast_lbs`, `cg_trim_x_in`, `fuel_tank_lbs` alanları eklendi (cg=0'da `0.0 / 0.0 / None / fuel_lbs`).
- **Ölçüm (A1 scratch `cg_new.log`, m1500-000000 aynı senaryo kimliği, taban tanım 1×129000 N, `use_twin_commands=True`):**

| `cg_offset_m` | balast (lb) | `cg_trim_x_in` | tank yakıtı (lb) | `max_g_land` | `fuel_used_kg` | `landing_distance_m` | `speed_track_rms_kt` | sonuç |
|---|---|---|---|---|---|---|---|---|
| −0,05 | 800,0 | −132,3 | 2200,0 | **2,9478** | **237,719** | 440,39 | 80,289 | full_success |
| 0,00 | 0,0 | None | 3000,0 | **1,9438** | **238,536** | 452,07 | 79,829 | full_success |
| +0,05 | 800,0 | −216,5 | 2200,0 | 2,0895 | 239,538 | 460,28 | 79,280 | full_success |

- **Sim testleri (`test_w12_2_cg.py`, `@pytest.mark.sim`):** `test_sim_cg_trim_setup_fdm_conserves_weight_and_hits_target_cg` — üç CG değerinde ağırlık korunumu, hedef CG yönü (pozitif = CG ileri, yapısal X daha negatif), pointmass 800 lb, tank 2200 lb, cg=0'da balast 0 / `cg_trim_x_in is None`; `test_sim_cg_flight_integration_m1500_metrics_and_mass_fields` — m1500-000000 (cg −0,05) ve m1500-000005 (cg 0,0) gerçek uçuşta `aircraft_variant.mass` yeni alanları dolu, kütle senaryo `mass_kg` ile uyumlu, en az bir uçuş metriği farklı. İkisi de **2 passed (12,32 s)**.
- **Dürüst taban kapısı etkisi:** cg fiziksel olunca varsayılan otopilotla taban kapısı 40 uçuşta **39/40 → 34/40** oldu (6 `hard_landing`); nedeni A2 otopilot senteziyle çözülecek (A1 raporu; `m44-000015` artık G 3,0494 `hard_landing`). KAPI 1 bu turda yeniden koşulmadı; gerçek sayı KAPI 3 öncesi A2 sonrası kapılarda görülecek.

### 2.3 A4 — taban gövde tek sentezi, ön eleme bandı, sayı tabanlı tolerans

- **Taban gövde sentezi:** `synthesize_autopilot` yalnız `_default_base_aircraft_def()` (= `default_aircraft_definition().to_dict()`; `morph_genes` yok; parmak izi `9b8ffda2d75f…`) ile, screened ≥1 ise nesil başına **bir kez seri** çağrılır. Tüm screened adaylar aynı sentez kaydını/AP'yi paylaşır (`autopilot_source="base_airframe"`, ayrı kopyalar). Nesil kaydında `autopilot_source` + `synthesis` özeti (`autopilot_source`, `airframe="base"`, `airframe_fingerprint`, `seed`, `calls`, `eligible`, `ok`, `failed`, `method`, `objective_selected`, `reasons`); olay `candidates_synthesized` alanları `airframe`, `synthesis_airframe_fingerprint`, `autopilot_source`, `synth_seed`, `synth_calls` ("0"/"1"), `workers` (geriye uyum).
- **Ortak fail / screened=0:** ortak sentez `ok=False` → tüm screened adaylar `synth_failed`, `errors`'a TEK kayıt (`stage="synthesis"`, `config="base"`), ön eleme çağrılmaz, yalnız şampiyon uçuşu (count=8'de 8 uçuş, breakdown `{base:40, fair:0, attr:0, pre:0, confirm:0}`); screened=0 → sentez hiç çağrılmaz (`calls=0`, `eligible=0`).
- **Tohum bantları (ayrık):** aşağıdaki tablo `prescreen_seed_for` ile birlikte; tüm geçerli (tohum, nesil) çiftlerinde bant içi ve kesişimsiz doğrulandı (`test_w12_d2_selection.py::test_prescreen_seed_bands_disjoint_and_formula`).

| `base_seed` | ofset | sentez `1000+g+10·ofset` (bant) | eval `1500+g+5·ofset` (bant) | **ön eleme `1800+g+3·ofset`** | onay `5000+15g+2·ofset` (+7) |
|---|---|---|---|---|---|
| 43 | 0 | 1000 + g (1000–1486) | 1500 + g (1500–1776) | **1800 + g** (1800–1992) | 5000 + 15g (+7) |
| 47 | 4 | 1040 + g | 1520 + g | **1812 + g** | 5008 + 15g (+7) → 5015 + 15g |
| 42 | 42 | 1420 + g | 1710 + g | **1926 + g** | 5084 + 15g (+7) |
| tüm geçerli çiftler | — | ≤ 1486 | en büyük geçerli 1770 (formül üstü 1776) | en büyük geçerli 1986 (formül üstü 1992) | ≤ 5999 |

- **Sert iniş toleransı matrisi (`HARD_LANDING_TOLERANCE_RATE=0.01`, `HARD_LANDING_TOLERANCE_MIN_COUNT=1.0`, `allowed=max(1, 0.01·n)`):**

| Havuz (n çift) | `allowed` | Aday HL | Taban HL | Veto? | `count_exceeds_tolerance` | Açıklama |
|---|---|---|---|---|---|---|
| 20 | 1,00 | 1 | 0 | **yok** (`need_more`, hedef 250; terfi süreci engellenmez) | False | 1 > 1 değil |
| 20 | 1,00 | 2 | 0 | **var** (`held`) | True | 2 > 1 |
| 100 | 1,00 | 1 | 0 | **yok** | False | 1 > 1 değil |
| 100 | 1,00 | 2 | 0 | **var** | True | 2 > 1 |
| 250 | 2,50 | 1 | 0 | **yok** | False | — |
| 250 | 2,50 | 2 | 0 | **yok** | False | — |
| 250 | 2,50 | 3 | 0 | **var** | True | 3 > 2,5; ayrıntı metni: `... (izin edilen 2.50 = max(1, tolerans 0.010·n); oran 0.012; sayı aşıldı=True)` |
| 250 | 2,50 | 3 | 3 | **yok** (delta 0, VE kuralı) | True | sayı aşıldı ama sayı artışı yok |
| 250 | 2,50 | 3 | 4 | **yok** (aday tabandan az) | True | delta −1 |
| 250 (onay, %5 iyi yakıt) | 2,50 | 1 | 0 | yok → **promoted** | False | 250'de 1 toleranslı |

- `thresholds.hard_landing_tolerance_min_count` hem `evaluate_safety` hem `evaluate_promotion` çıktısında; `HARD_LANDING_TOLERANCE_MIN_COUNT` `selection_w12` + `selection` re-export.
- **Test sayıları (W12.2 A5 sonrası):** `tests/test_w12_d3_loop.py` **39** (36 D3.1/D3.2 pin güncellemesi + 3 yeni W12.2 sözleşme testi); `tests/test_w12_d2_selection.py` **27**; `tests/test_w12_d4_acceptance.py` **39** (değişmedi, geçiyor).

### 2.4 Senaryo etkin tekilliği (A1+A3+A5)

- `tests/test_w12_2_cg.py::test_mission_scenarios_unique_including_cg_and_core_duplicates`: seed 44/145/1500/1800/1812 için 20/60/250 tam JSON kaydı (cg dâhil) birebir tekil (20/20, 60/60, 250/250); cg aralığı ±0,5 içinde, hem sıfır hem sıfır-dışı CG var. Seed 1500, 250'lik havuzda cg dışı çekirdeği aynı **12 çift** var; her çiftte `cg_offset_m` farklı (ör. m1500-000000 −0,05 ↔ m1500-000010 +0,05) ve cg dâhil edilince hepsi tekil. Bu çiftler A1'in fiziksel CG uygulamasıyla artık ayrı uçuş davranışı üretir (yukarıdaki §2.2 ölçümü cg değişiminin uçuşu değiştirdiğini gösterir).
- Not: Senaryo üreticisi (`scenarios/mission.py`) bu turda değiştirilmedi; kullanıcının "20'de ~16" gözlemi bizim örneklediğimiz tohumlarda tam kayıt tekilliğiyle doğrulanmadı (20/20 tekil); 250'deki 12 çekirdek kopyası cg ile ayrılıyor. Sayı farkı kullanıcının farklı bir tohum/ölçüt kullanmasından kaynaklanabilir; A2 pin fazında yeniden kontrol edilmeli.

## 3. A5 değişiklik özeti (bu tur, 1. faz)

- **Pin güncellemeleri:** `tests/test_w12_d3_loop.py` (harness: `fake_synthesize` taban tanımda `morph_genes` yok; tek sentez çağrısı; tüm 2 nesil/akış/onay/seed47/CLI pinleri; 39 test), `tests/test_w12_d2_selection.py` (sayı tabanlı tolerans matrisi + `HARD_LANDING_TOLERANCE_MIN_COUNT` + prescreen bant formülü/ayrıklığı; 27 test), `tests/test_physics_w10.py` (yeni `ANCHOR_XML_SHA256`), `tests/test_w11_aircraft_xml.py` (cg_trim pointmass pinleri). `tests/test_w12_d4_acceptance.py` değişmedi (39 test geçiyor).
- **Yeni testler:** `tests/test_w12_2_cg.py` 6 test (4 hızlı XML/`_cg_offset_m`/senaryo tekilliği + 2 `@pytest.mark.sim`); `tests/test_w12_2_gate_script.py` 11 test (saf toplama/passed mantığı, reuse, CLI `--help`/kullanım hataları/fake dünya geçen-kalan kapı, JSON şeması, autopilot kaydı, `--reuse-dir`).
- **Ara kapı betiği:** `scripts/w12_2_autopilot_gate.py` (aşağıda §4).
- **Doküman:** bu rapor; `CHANGELOG.md` W12.2 bölümü; `docs/w12_d4_raporu.md` ve `docs/w12_d31_duzeltme_raporu.md` devam notları.

## 4. A2 sentezi (tamam) + ara kapı + KAPI 3 tekrarı (BEKLEMEDE)

### 4.1 Ara kapı betiği (`scripts/w12_2_autopilot_gate.py`) — hazır; gerçek koşu GEÇTİ (5/5 otopilot)

**Sonuç (koordinatör gerçek koşusu — GEÇTİ):** `artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`, `elapsed_s=1675.256` (~27,9 dk, `workers=8`). Üst düzey: `schema="w12_2_autopilot_gate/1"`, `aircraft="example"`, `base_fingerprint=9b8ffda2d75f566f36749311ec0bb03967686330e4dad4b2e773df0d78d23e84`, `seeds=[1040,1041,1042,1043,1044]`, `gate_seeds=[44,145]`, `count=20`, `min_full=38`, `min_autopilots=5`, `workers=8`, `passed=true`, `passed_autopilots=5`, `failed_autopilots=0`, `total_autopilots=5`.

| Tohum | Tam | Partial | Failure | `failure_reasons` | GA | HL | `max_g_land` max / mean / n | Sentez süresi | Yapı (`loop_structure`) |
|---|---|---|---|---|---|---|---|---|---|
| 1040 | **39/40** | 0 | 1 | `{"hard_landing": 1}` | 0 | 1 | **3,1371** / 1,6235 / 40 | 269,803 s | `direct / p / sink_pi / pi / false` (base) |
| 1041 | **40/40** | 0 | 0 | `{}` | 0 | 0 | 2,3138 / 1,648 / 40 | 263,254 s | `cascade_vs / p / sink_pi_hddot / pi_accel / false` |
| 1042 | **39/40** | 1 | 0 | `{"no_touchdown_float": 1}` | 0 | 0 | 2,1369 / 1,6671 / 39 | 273,652 s | `cascade_vs / p / sink_pi_hddot / pi_accel / false` |
| 1043 | **40/40** | 0 | 0 | `{}` | 0 | 0 | 2,6177 / 1,6832 / 40 | 304,666 s | `direct / pi / sink_pi / pi / false` |
| 1044 | **40/40** | 0 | 0 | `{}` | 0 | 0 | 2,1565 / 1,6151 / 40 | 323,869 s | `direct / p / sink_pi / pi_accel / true` |
| **Toplam** | **198/200 (%99)** | 1 | 1 | 1 HL + 1 float | **0** | **1** | — | — | **5/5 otopilot ≥38/40 → GEÇTİ** |

Not: JSON'daki `max_g` uçuş-özeti maksimumudur; iniş G'si `max_g_land` sütunundadır. 5 tohumun tamamı `method="structured"`, `synthesis.ok=true`. A2'nin tohum-başına sentez ölçümüyle (1040 39/40, 1041 40/40, 1042 39/40, 1043 40/40, 1044 40/40) birebir uyumlu.

Amaç (kullanıcı direktifi 3): **farklı tohumlarla üretilen 5 otopilotun her biri taban gövdede 40 uçuşta en az 38 tam başarı alsın.** Varsayılanlar: `--seeds 1040,1041,1042,1043,1044` (KAPI 3 seed 47'nin 5 nesil sentez tohumları), `--gate-seeds 44,145`, `--count 20` (2×20 = 40 uçuş/AP), `--min-full 38`, `--aircraft example` (`baseline_gate.aircraft_definition("example")` = `default_aircraft_definition()`), `--min-autopilots 5`, `--workers` (varsayılan `default_workers`: `min(cpu−4, uçuş)`), `--json` (varsayılan `artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`), `--reuse-dir` (kayıtlı `autopilot_def` JSON'larıyla sentezi atla).

Akış: her tohum için `synthesize_autopilot(base_def, DEFAULT_AUTOPILOT_DEF, seed=S)` (taban gövde; A2'nin yeni sentezi); `ok` değilse ya da `autopilot_def` yoksa tohum failed kaydedilir (kapı `passed=False`); başarılıysa `autopilot_def` `<json dizini>/autopilots/seed_<S>.json` altına yazılır. Her gate tohumu için `gen_mission_scenarios(count, seed=gate_seed)` + `run_flights(..., aircraft_def=base_def, workers=..., autopilot_def=ap_def)`; `summarize_gate_seed` + `aggregate_autopilot_gate` ile full/partial/failure, `failure_reasons` (hard_landing, goaround_abort, crash, no_touchdown_float, temas hızı vb. ayrı), `goaround_count` (reason `goaround_abort` ya da summary `go_around`; aynı uçuşta ikisi de varsa 1), `hard_landing_count`, `crash_count`, `max_g`, `max_g_land` (max/mean/n), süreler; `ap_passed = full >= min_full`. Kayıt: `seed`, `synthesis` kısa özet (ok, method, margins ok/GM/PM, elapsed_s, stage1 tuning havuzu/tohumu), `autopilot_def`, `gate` bloğu. Üst düzey: `schema="w12_2_autopilot_gate/1"`, `aircraft="example"`, `base_fingerprint` (taban tanım `9b8ffda2d75f…`), `seeds`, `gate_seeds`, `count`, `min_full`, `min_autopilots`, `workers`, `reuse_dir`, `passed`, `reason`, `passed_autopilots`, `failed_autopilots`, `total_autopilots`, `autopilots[]`, `elapsed_s`. `passed = all(ap_passed) and len(autopilots) >= min_autopilots`; çıkış kodları 0 geçti / 1 kaldı / 2 kullanım hatası.

**`--reuse-dir` biçimi:** dizinde tohum başına `seed_<S>.json` (veya `ap_<S>.json`, `autopilot_<S>.json`, `<S>.json`, `*<S>*.json`) aranır; içerik ham `autopilot_def`, `{"autopilot_def": ...}` ya da `autopilots` listeli kapı JSON'u olabilir. Sentez bir kez koşulduktan sonra aynı kapı `--reuse-dir artifacts\w12_2_ap_gate\autopilots` ile uçuşları tekrarlayabilir (sentez çağrılmaz).

**Koordinatör komutu (A2 bitince; gerçek sentez + uçuşlar; bu turda A5 çalıştırmadı — CPU'da A2 çalışıyor):**

```powershell
python scripts\w12_2_autopilot_gate.py --seeds 1040,1041,1042,1043,1044 --gate-seeds 44,145 --count 20 --min-full 38 --workers 8 --json artifacts\w12_2_ap_gate\w12_2_autopilot_gate.json
```

Beklenen süre: A2 yeni sentezi tohum başına ~4–8 dk (5 tohum seri) + 10 × 20 uçuş gate; `--reuse-dir` ile yalnız gate uçuşları. Kapı geçmezse (ör. 1 AP 37/40) JSON `reason` suçlu tohumu ve sayıyı verir; **kapı geçilmeden KAPI 3 tekrarı başlatılmamalıdır.**

**Test durumu:** `tests/test_w12_2_gate_script.py` 11 test geçti; `--help` hızlı (ağır içe aktarma yok); gerçek sentez/uçuş yok.

### 4.2 A2 (`px4_twin/synthesis.py` + `controller.py`) — tamamlandı (W12.2)

**Kök nedenler (A2 analizi).** (a) Pas geçmelerin kaynağı: eski gen2 LQR AP'nin TECS yasası
faz 5'te alt hedefi 0 ft'e dalıp 200 ft civarında ~10 m/s batışa giriyordu; W12 zarfı yalnız
kırpım olarak uygulandığında bile batış 150 ft'te 6 m/s go-around eşiğini aşıyordu
(52/400 pas geçmenin tamamı bu). (b) Sert inişlerin kaynağı: ana tekerlek darbesi + düşük
hızda (rüzgâr kayması/flare çekişiyle ~140 kt'ye düşüp 15° burunla) "mush" olup 3–5 g G
üretmesi.

**Controller düzeltmeleri (`px4_twin/controller.py`).**
- `_eg_pitch_envelope()`: W12 zarfı (faz 3–5 pitch kırpımı, faz-5 alçak irtifa sığlaştırma
  harmanı, hız tavanı aşımı) tek yerde; `_pitch_setpoint` ve TECS aynı zarfı kullanır.
- TECS faz-5 düşük AGL atlaması: `self._eg is not None and phase == 5 and agl <
  p5_flat_agl_hi_ft (1100 ft)` iken TECS pitch/gaz yasası devre dışıdır; W12 irtifa yasası
  (sığlaştırma + hız tavanı + düşük-hız itki desteği) devralır. LQR faz 4'te etkin kalır;
  eski gen2 LQR AP 44+145'te **40/40** (önce 20 GA).
- Düşük-hız itki desteği: `_EG_DEFAULTS`'a `low_speed_thr_kp=0.03`,
  `low_speed_thr_margin_kt=20.0` eklendi (**35 → 37 anahtar**); faz 5'te hız (yaklaşma
  hedefi + pay) altına inince gaz oransal artırılır (0 = kapalı, eski davranış bayt-eşit).
- **Çevrim yapısı kütüphanesi (`loop_structure`):** opsiyonel `autopilot_def["loop_structure"]`
  bloğu — `pitch_vertical: "direct"|"cascade_vs"`, `pitch_rate: "p"|"pi"`,
  `flare: "sink_pi"|"sink_pi_hddot"`, `speed: "pi"|"pi_accel"`, `low_alt_guard: bool`;
  yeni 12 `gains` anahtarı (`fw_vs_alt_kp`, `fw_vs_kp`, `fw_vs_ki`, `fw_vs_hdot_max_fps`,
  `fw_vs_low_agl_fps`, `fw_vs_blend_agl_ft`, `fw_pitch_rate_ki`, `fw_flare_hddot_kp`,
  `fw_throttle_accel_ff`, `fw_sink_guard_kp`, `fw_sink_guard_agl_ft`,
  `fw_sink_guard_sink_fps`); `_LOOP_KEY`, `_LOOP_DEFAULTS`, `_LOOP_CHOICES`,
  `_LOOP_PARAM_DEFAULTS`, `_parse_loop_structure`; blok yok/geçersizse eski davranış
  bayt-eşit (A2 `check_loop_byteeq.py` + A5 `test_loop_structure_absent_default_or_invalid_step_byte_equal`).

**Synthesis yeniden yazımı (`px4_twin/synthesis.py`).**
- **Aşama 1 tam görev:** `_flight_call` → `run_flight(scenario, autopilot_def,
  use_twin_commands=True, cruise_speedup=1.0, aircraft_def=...)`; telemetri yok;
  `run_segment` hiç çağrılmıyor (`stage1.segment_calls = 0`, `stage2.segment_calls = 0`).
- **Havuz:** `_tuning_pool(seed)` 20'lik havuzdan deterministik greedy sınıf örtmesiyle
  seçilen **10 senaryoluk liste** (TUNING_POOL_SIZE=10); sınıflar: calm/fault-free, wind,
  sensor_noise, engine, flap_gear, cg_shift, cg_shift_heavy, cg_neg/cg_pos, heavy/light,
  shear... `_pool_scenarios_meta(scenarios, pool_seed)` 2 argüman, `kind="full_mission"`,
  `cloned=False` + `cg_offset_m/gust_kt/shear/calm/fault_free/classes`.
- **Ceza/ağırlıklar:** `DEFAULT_WEIGHTS`: `outcome_fail=100, go_around=40, hard_landing=40,
  crash=60, no_touchdown_float=30, other_failure=20, g_margin=4, g_excess=20,
  td_speed_error_kt=0.2, sink_rate_ms=4.0, speed_track_rms_kt=0.02,
  alt_track_rms_ft=0.0005, control_saturation_frac=2.0, fuel_per_nm_kg=0.0`;
  `_flight_score`/`_segment_score` (eski ad korunmuş) tam görev özetiyle çalışır
  (`outcome`, `reasons`/`failure_reasons`, `max_g_land`, `touchdown` dict/None);
  `no_touchdown` → `no_touchdown_float` alias; G payı 2,5 g üstü `g_margin`, 3,0 g üstü
  `g_excess`; `outcome=="full_success"` + sebepsiz/GO/kaza/sert inişsiz tam başarı.
- **Yapı araması:** 8 güvenli yapı adayı (`LOOP_CANDIDATES`: `base`, `rate_pi`,
  `flare_hddot`, `rate_pi+flare_hddot`, `cascade_vs+flare_hddot+speed_accel`,
  `low_alt_guard+flare_hddot`, `low_alt_guard+speed_accel`,
  `low_alt_guard+flare_hddot+speed_accel`) her tohumda havuzda koşulur (base ilk, 7
  alternatif tohumla karıştırılmış sırada), en düşük amaçlı yapı seçilir (eşitlikte base).
  Sonra koordinat inişi: `LOOP_PARAMS` (12, seçilen yapının aktifleri) → `ENERGY_PARAMS`
  (15: 13 + `low_speed_thr_kp`, `low_speed_thr_margin_kt`) → `STRUCTURED_PARAMS` (14,
  tohumla karıştırılmış). Sabitler: `FLIGHT_CALL_BUDGET=240` (24 havuz koşumu: 8 yapı + en
  çok 14 parametre + 1 onarım + 1 LQR), `SEGMENT_CALL_BUDGET=108` legacy duruyor.
- **Yeni imza/dönüş:** `synthesize_autopilot(aircraft_def, base_autopilot, *, weights=None,
  seed=0, flight_workers=None, flight_fn=None)`; `_FlightRunner` kalıcı
  `ProcessPoolExecutor` (iç paralellik `flight_workers` / `W12_SYNTH_FLIGHT_WORKERS`;
  `flight_fn` verilince seri/1 işçi). `stage1` yeni alanlar: `flight_calls`,
  `flight_call_budget`, `flight_workers`, `segments` → `flights` (eski ad da korunur),
  `gains` 14 yapısal + `loop_gains`, `loop_structure`, `loop_structure_id`, `loop_search`
  (`candidates[]`, `selected`, `slots=7`, `available`, `base_objective`), `base_gains`,
  `base_loop_gains`, `base_ok`, `full_successes`, `base_full_successes`, `class_counts`,
  `base_class_counts`, `accepted_moves`, `scenarios` (10 sınıf kaydı),
  `margin_repair.segment_calls=0`/`flight_calls`; `energy_guidance` bloğu **38 anahtar**
  (mode + 37); `stage2.flight_calls` (10 LQR değerlendirmesi); `stage2.segment_calls=0`.
  LQR 5 tohumda da aynı havuzda Aşama 1'i geçemedi → `method="structured"`.

**A2 ölçümü (scratch `%TEMP%\ivmex\w12\d32\a2\synth_*_final*`).**

| Tohum | Yapı seçimi | Tam başarı | Not | Süre |
|---|---|---|---|---|
| 1040 | `base` | **39/40** | 1 sert iniş: `m145-000011` G 3,137 | ~340–420 s (aralık) |
| 1041 | `cascade_vs+flare_hddot+speed_accel` | **40/40** | 0 GA, 0 HL | 335–418 s (5 tohum aralığı) |
| 1042 | `cascade_vs+flare_hddot+speed_accel` | **39/40** | 1 float: `m145-000017` | — |
| 1043 | `rate_pi` | **40/40** | 0 GA, 0 HL | — |
| 1044 | `low_alt_guard+speed_accel` | **40/40** | 0 GA, 0 HL | — |
| **Toplam** | — | **198/200 (%99)** | **0 GA, 1 HL, 1 float** | determinizm: 1042 iki koşu birebir |

Ayrıca `px4_twin/verification` 29/29, `ruff check px4_twin` temiz, `check_loop_byteeq.py`
(blok yok/varsayılan/geçersiz → `step` bayt-eşit) doğrulandı. **Dürüst riskler:**
(a) 2 uçuş non-full (1 HL + 1 float) — 39/40 ve 39/40 sınırda; (b) doğrusal marj modeli
`loop_structure` çevrimlerini kapsamıyor (marjlar structured W12 direct yasası + EG üzerinden
hesaplanır; cascade/rate PI/flare hddot/speed accel/guard'ın doğrusal karşılığı yok);
(c) LQR hâlâ seçilmiyor (5 tohumda da stage1 geçildi); (d) eski structured AP/controller
taban otopilotu cg fiziksel ile 34/40 (bu A2 senteziyle çözülmesi beklenen sorundu; sentezli
AP'ler ayrı ölçülür).

### 4.3 KAPI 3 tekrarı — koşuldu: 5/20 = %25 < %50 → KAPI 3 KALDI (eşik gevşetilmedi)

Komut (koordinatör, 2026-12-24): `python -m orchestrator.cli run-gens --strategy w12 --n 5 --count 20 --seed 47 --root artifacts\w12_gate3_seed47_d32 --max-minutes 0` — **3033,34 sn = 50,6 dk**, çıkış 0; `artifacts/w12_gate3_seed47_d32/w12_report.json`.

| Ölçüt | Şart | Ölçüm | Durum |
|---|---|---|---|
| Nesil / altyapı | 5 nesil, `errors == []` | 5/5 nesil, `failed=0`, `errors=[]`, `stopped_reason="completed"` | GEÇTİ |
| Güvenlik geçen finalist | ≥ %50 (10/20) | **5/20 = %25,0** (`safety_finalists {passed:5,total:20}`; nesil başına 3/4, 1/4, 0/4, 1/4, 0/4) | **KALDI** |
| Uçan farklı gövde | ≥ 10 | **21** | GEÇTİ |
| Uçuş bütçesi | `flights_total ≤ flight_budget` | **1308 / 1308** (`base 500 + fair_incumbent 400 + attribution 100 + prescreen 308 + confirm 0`) | GEÇTİ |
| Terfi | — | 0 terfi (şampiyon gen_000 tabanı, 6400 kg, fp `9b8ffda2d75f…`) | — |

**Nesil özeti (sentez tohumu → seçilen çevrim yapısı; adil taban = şampiyon gövde + aynı AP; finalistler = aday gövde + aynı AP):**

| Nesil | AP tohumu / yapı | Adil taban (20 uçuş) | Finalist tam/20 (4 aday) | Veto (4 aday) | Güvenlik geçen |
|---|---|---|---|---|---|
| 0 | 1040 / base | 19 tam + 1 float | 18, 20, 19, 20 (77/80) | `crash_artisi` 1 | c09, c10, c12 → **3/4** |
| 1 | 1041 / cascade_vs+flare_hddot+speed_accel | 19 tam + 1 HL | 19, 19, 15, 20 (73/80) | `temas_hizi_hatasi` 3, `crash_artisi` 1 | c05 → **1/4** |
| 2 | 1042 / cascade_vs+flare_hddot+speed_accel | 20 tam | 17, 15, 19, 18 (69/80) | `temas_hizi_hatasi` 4, `crash_artisi` 1 | **0/4** |
| 3 | 1043 / rate_pi | 20 tam | 18, 18, 20, 18 (74/80) | `crash_artisi` 3, `temas_hizi_hatasi` 2 | c02 → **1/4** |
| 4 | 1044 / low_alt_guard+speed_accel | 19 tam + 1 HL | 16, 18, 16, 19 (69/80) | `temas_hizi_hatasi` 4, `crash_artisi` 1 | **0/4** |
| **Toplam** | — | **388/400 tam** (97/100 ×4: 4 float + 8 HL) | **362/400 tam (%90,5)**; 26 partial (25 float + 1 go-around), 12 failure (5 HL + 7 crash) | `temas_hizi_hatasi` **13**, `crash_artisi` **7**; `hard_landing_artisi` 0, `inis_g_ihlali` 0, `hiz_takibi_yetersiz` 0 | **5/20 = %25** |

**Neden KALDI — kalan sorun otopilot değil, aday gövdenin taban-gövde AP'siyle uyumu:**
- **Hard landing ve pas geçme vetosu bitti:** 20 finalist × 20 = 400 aday uçuşunda **0 `hard_landing_artisi`, 0 `inis_g_ihlali`, 0 go-around vetosu**; toplam yalnız 1 `goaround_abort` ve 5 `hard_landing` uçuşu (adil tabanda 8 HL). Önceki seed 47 koşusu (%0; 51 HL + 52 GA) ile karşılaştırıldığında iniş kalitesi çözüldü; ara kapıdaki 39–40/40 sonucu KAPI 3'te adil tabanda 19–20/20 olarak doğrulandı.
- **Kalan iki veto:** (1) **`temas_hizi_hatasi` 13/20** — hiçbirinde medyan mutlak temas hızı hatası > 15 kt değil (11,6–14,5 kt); hepsi **`touchdown_drop`**: adayın temas oranı 0,80–0,95 (16–19/20) iken adil taban 1,00 (20/20). Temas etmeyen uçuşlar çoğunlukla **`no_touchdown_float`** (25/400) ve kazalar. (2) **`crash_artisi` 7/20** — adaylarda 7 kaza (6 `early_touch`, 1 `nz>9`), adil tabanda 0 kaza. Toplam aday uçuşlarında 25 float + 7 crash = 32 uçuş (%8) hedefi tutmuyor; adil tabanda 4 float + 0 crash (%1).
- **Güvenlik geçen 5 aday** (g000-c09, g000-c10, g000-c12, g001-c05, g003-c02) güvenlik vetosu almadı ama hiçbiri yakıt/Pareto'da adil tabanı geçemedi (`fuel_rel_delta` +0,003 … +0,056, hepsi daha kötü) → `promising=[]`, onay havuzu tetiklenmedi, 0 terfi.
- **Kök neden (kanıtlı):** A4 direktifiyle otopilot yalnız **taban gövdede** sentezleniyor ve tüm adaylar aynı AP'yi kullanıyor. Taban gövde + AP 388/400 tam; aday gövdeler (kanat alanı/süpürme/itki/CG gen mutasyonları) aynı AP ile 25 kez inişe geçemiyor (float) ve 7 kez kaza yapıyor (6 erken temas, 1 nz>9). Sıradaki iş aday gövde genomunun taban-gövde AP'siyle iniş uyumluluğu: genom bantlarını/screen'i bu yönde sıkılaştırmak ya da sentez havuzunu gövde belirsizliklerine dayanıklı hale getirmek (kullanıcı direktifi "yalnız taban gövde" olduğundan bu ayrı bir karar). Uçan aday geometrisi (düzeltme): finalist kayıtlarındaki `genes` istenen (adım öncesi) değerlerdir; uçan gerçek geometri `propose_airframe` adım bandı içindedir — kanat açıklığı 9,18–10,96 m (taban 9,96), kanat alanı 26,3–30,0 m² (taban 27,87), sweep 35,5–41,4° (taban 40), `control_surface_scale` 0,85–1,15 (taban 1,0). Float ve erken temas kazaları tek bir genden çok bileşime bağlı: float yapan adaylarda sık görülen uçlar büyük açıklık/alan (10,96 m / 29,6–30,0 m²) + düşük süpürme (35,5°) + düşük kontrol yüzeyi (0,85) bileşimleri; kazaların çoğu `control_surface_scale` 0,85–0,94 adaylarında. Eşik gevşetilmedi; D4 başlatılmadı.

## 5. Dürüst notlar / kalan eksikler

1. **Ara kapı GEÇTİ; KAPI 3 KALDI:** ara kapı `artifacts/w12_2_ap_gate/w12_2_autopilot_gate.json`
   — 5/5 otopilot ≥38/40, 198/200 tam, 0 GA, 1 HL, 1 float (`elapsed_s=1675.256`, ~27,9 dk).
   KAPI 3 tekrarı (`artifacts/w12_gate3_seed47_d32`, 3033,34 s): 5/5 nesil, 0 hata, 1308/1308
   uçuş, 21 gövde, 0 terfi; **güvenlik geçen finalist 5/20 = %25 < %50 → KAPI 3 KALDI**
   (eşikler gevşetilmedi, D4 başlatılmadı). Ayrıntı §4.3.
2. **KAPI 3'te kalan sorun:** hard landing/pas geçme vetosu yok (0 `hard_landing_artisi`,
   0 `inis_g_ihlali`, 0 go-around vetosu); vetolar `temas_hizi_hatasi` 13 (hepsi
   `touchdown_drop`: aday temas oranı 0,80–0,95 vs adil taban 1,00) ve `crash_artisi` 7.
   Aday gövde uçuşları 362/400 tam; 25 `no_touchdown_float` + 7 kaza (6 `early_touch`,
   1 `nz>9`). Adil taban (şampiyon gövde + aynı AP) 388/400 tam. A2'nin 2 non-full'u
   (1040: m145-000011 HL G 3,137; 1042: m145-000017 float) ara kapıda 39/40 sınırındaydı;
   KAPI 3'te taban gövdede 19–20/20 görüldü, sorun aday gövdelere taşındı.
3. **Marj modeli `loop_structure`'ı kapsamıyor:** doğrusal marj hesabı structured direct
   yasası + EG üzerinden; cascade_vs/rate_pi/flare_hddot/speed_accel/low_alt_guard
   çevrimlerinin doğrusal karşılığı yok. Marj şartı `ok=True` olsa da seçilen yapının
   doğrusal marjı ayrıca doğrulanmış değildir.
4. **LQR hâlâ seçilmiyor** (5 tohumda da aynı tam görev havuzunda Aşama 1'i geçemedi);
   eski gen2 LQR AP'nin TECS/go-around düzeltmesi controller'da duruyor (44+145 40/40).
5. **Eski structured AP / taban otopilot 34/40** (cg fiziksel, 6 hard_landing): A2
   sentezinin çözdüğü sorun; varsayılan otopilotla KAPI 1 hâlâ 34/40'dır, kapılar bu turda
   yeniden koşulmadı.
6. **25 kt mutlak hız tavanı** hâlâ karşılanmıyor (TAS-rampa ölçümünde adaylar ~62–64 kt,
   taban ~80 kt; göreli +%10 çalışıyor); **iki motor** (`example_two_engine` 2×76000 ayrı
   ölçülür; varsayılan 1×129000) ve LQR seçimi açık iş olarak duruyor.
7. **Senaryo kopya sayısı:** bizim ölçümümüzde 20 uçuşta tam kayıt (cg dâhil) 20/20 tekil;
   250'de cg dışı çekirdek 12 çift paylaşıyor ve cg ile ayrılıyor. Kullanıcının "20'de ~16"
   gözlemiyle fark varsa farklı tohum/ölçüt olabilir; A2 pin fazında kontrol edilmeli.
8. **Testler:** tam paket sonucu §6'da; gerçek sentez testi (`test_real_synthesis_default_
   aircraft_seed0`) ~6–7 dk sürer ve `@slow @sim` işaretlidir.

## 6. A5 2. faz değişiklikleri (W12.2)

- **Pin güncellemeleri + yeni testler:** `tests/test_w12_d2_controller.py` 20 → **27 test**
  (`_EG_DEFAULTS` 35 → 37; `low_speed_thr_*`; `_parse_loop_structure` varsayılan/geçersiz/
  büyük-küçük harf; `loop_structure` yok/varsayılan/geçersiz → `step` bayt-eşit; roundtrip
  `loop_structure`; `cascade_vs` alçak AGL batış tavanı + `low_alt_guard`; `pitch_rate=pi`
  anti-windup + `reset`; `flare=sink_pi_hddot` + filtre temizliği; `speed=pi_accel` ivme
  ileri beslemesi; düşük-hız itki desteği; `_eg_pitch_envelope` + TECS faz-5 düşük AGL
  atlaması). `tests/test_w12_d2_synthesis.py` **17 test** (FakeSim artık `flight_fn` sağlar;
  tam görev 240 uçuş bütçesi: s1 230 + LQR 10 / unstable'da s1 230; `segment_calls=0`;
  10 senaryoluk havuz kimlikleri seed 0/3/5/1040–1044; `loop_search` base ilk + 8 aday +
  seçilen `rate_pi+flare_hddot` + `loop_gains`; yeni `_segment_score` sınıf/G payı
  testleri; `weights` alias/merge; sahte determinizm + `flight_fn` seri (1 işçi);
  gerçek sentez testi yeni süre/alan pinleri, timeout <900 s). `tests/test_w12_d2_segments.py`
  (approach 182,9/32,91/0,666/2,0103 → **178,7/28,75/0,672/2,1236**; flare 179,8; descent
  185,0/35,0 → **180,4/30,45**; fiziksel CG m44-000000 cg −0,05). `tests/test_w12_d2_dryden.py`
  PIN'leri 178,7 / 0,672 / 2,1236 / 28,75. `tests/test_w10_flight.py` slow-sim WOW testi
  pinleri fiziksel CG'ye göre: m44-000015 AGL 5,789, vc 195,7, touchdown 764,73 sn,
  landing_distance 530,28 m, max_g_land 3,0494 (**outcome failure hard_landing** — taban
  otopilot cg +0,0126), speed 80,913, alt 7519,18; m44-000000 touchdown 782,62 sn,
  landing_distance 440,39, max_g_land 2,9478, speed 80,289, alt 7341,03 (full_success).
- **Şema:** `contracts/schemas/autopilot_def.schema.json` `x-version` **1.1.0 → 1.2.0**,
  opsiyonel `loop_structure` nesnesi (5 alan, enum/default, `additionalProperties:false`,
  kök `required` dışında; `gains` açıklaması 12 çevrim kazanımını anar);
  `contracts/versions.json` `autopilot_def.current = 1.2.0` (`min_accepted` 1.0.0);
  `contracts/README.md` sürüm geçmişi W12.2 bölümü + test referansı; donmuş
  `contracts/examples/*` **dokunulmadı**. `tests/test_schema_autopilot_v110.py` x-version
  pini güncellendi (v1.1.0 içerik/örnek geçerli); `tests/test_contract_compat.py` yeni
  `test_autopilot_def_v120_is_additive_and_optional`; yeni `tests/test_w12_2_loop_structure.py`
  (şema 1.2.0, donmuş v1.0.0 + v1.1.0 örnekleri geçerli, `loop_structure` geçerli
  varyantlar, 12 geçersiz blok reddi, PX4Twin kayıpsız tur).
- **Doküman:** bu rapor; `CHANGELOG.md` W12.2 bölümü A2 tamamlandı + A5 2. faz +
  doğrulama sonuçları.
- **Doğrulama:** hedefli koşu (`test_w12_d2_controller`, `test_w12_d2_synthesis`,
  `test_w12_d2_segments`, `test_w12_d2_dryden`, `test_contracts`, `test_contract_compat`,
  `test_schema_autopilot_v110`, `test_w12_2_loop_structure`; `-m "not slow"`):
  **208 passed, 1 deselected** (47,74 s; sim linearize/structured marj + segments/dryden
  dâhil). `test_w12_2_loop_structure.py` 17 test (5 fonksiyon + 12 parametrik geçersiz blok);
  `test_w10_flight.py` WOW slow-sim + segments + dryden: 36 passed (40,59 s).
- **Tam paket (`pytest -q`, slow/sim dâhil; addopts `-q` nedeniyle çift sessiz mod):**
  2133 test toplandı; **2. koşu exit 0 — 2133 passed** (duvar süresi ~1040 s / 17 dk 20 sn;
  KAPI 3 koşusuyla CPU paylaşımı). İlk koşu: 1 failed — `tests/test_admin_auth.py::
  test_users_mode_public_routes_and_unauthenticated_401` (`ConnectionAbortedError [WinError
  10053]`, yerel HTTP bağlantısı kopması; W12.2 ile ilgisiz flake); aynı test izolasyonda 3/3,
  dosyada 25/25 geçti, ikinci tam koşu temiz. Kaynak kod değiştirilmedi.
- **Ruff:** `ruff check tests scripts` → **All checks passed!** (`contracts/` altında Python
  dosyası yok; şema JSON doğrulaması testlerle yapıldı).
