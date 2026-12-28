# W12.4 — Confirm Havuzu Chunk Watchdog Altyapı Hatası Düzeltmesi

Tarih: 2026-12-26 · Dal: `w12-onarim` · Taban: `dab472f` + çalışma ağacında A1'in
`runner_jsbsim/runner.py` değişikliği (`DEFAULT_BATCH_SIZE: 512 → 4`; `DEFAULT_TIMEOUT_S=120.0`
ve `plan_batches` değişmedi) + A5 test/doküman değişiklikleri
Rol: **A5** (test / doküman / doğrulama) · Durum: **A1 düzeltmesi yerinde ve `g001-c01` onay
havuzunda gerçek uçuşla doğrulandı (`promoted`, 250 çift, 0 infra); D4 yeniden koşuları
`artifacts\w12_gate4_r2` ve `artifacts\w12_gate4_seed44_r2` altında tamamlandı — sonuç §7:
seed 43 20/20 nesil, 2 terfi, şampiyon `g004-c00`; seed 44 20/20 nesil, 2 terfi, şampiyon
`g019-c00`; 9001 son denetimi `gate4_passed=false` (güvenlik ✓, tekrarlanabilirlik ✓,
performans ✗, birlikte tasarım ✗).** W12.6 notu: bu D4 r2 + 9001 sonucu **w12-v1 çağında,
A1 arıza fiziği düzeltmesi ve W12.5 `w12-v2` öncesi, tek motorlu tabanla** üretildiğinden
tarihseldir; HEAD'in kabul aracı w12-v1 köklerini reddeder (AcceptanceError, çıkış 2) —
güncel KAPI 4 W12.6 koşularıyla belirlenecek (`docs/w12_6_duzeltme_raporu.md`). A5 kaynak dosyalara yazmadı; yalnız `tests/*`,
`docs/*`, `CHANGELOG.md` ve `runner_jsbsim/README.md` (doküman) alanlarında çalıştı.
`git add/commit/checkout/restore` kullanılmadı; `artifacts\w12_gate4_r2*` dizinlerine
dokunulmadı.

## 1. Bulgu — D4'ün 0 terfi sonucu yanıltıcıydı

2026-12-25 D4 koşuları (`artifacts\w12_gate4` seed 43: 20/20 nesil, 15 208 uçuş, güvenlik
61/80 = %76,25; `artifacts\w12_gate4_seed44` seed 44: 20/20 nesil, 12 088 uçuş, güvenlik
70/80 = %87,5; ikisi de `--workers 12`) **0 terfi** vermiş, 9000 son denetimi dört ölçütte de
KALDI olarak raporlanmıştı (`gate4_passed=false`). İncelemede her `confirm250` havuzunun aday ve
adil taban (`fair_incumbent`) satırlarında **ilk 21 satırın (indeks 0..20)**
`infra_failure: true, infra_error: null` olduğu, dolayısıyla `n_pairs=229 < 250` kaldığı ve
havuzların `need_more` döndüğü görüldü. Yani koşular teknik olarak 0 hata ile bitmemişti:
onay havuzlarının ilk 21 satırı watchdog tarafından düşürülmüştü.

## 2. Kök neden — `plan_batches` + `chunked` + sıralı `get(timeout=120)` semantiği

1. `Tier1Runner.run` havuzu `plan_batches(list(scenarios), workers=self.workers)` ile işçi
   sayısına böler. `250` senaryo / `12` işçi → dilim boyu `ceil(250/12) = 21` → **11×21 + 19**.
2. Her dilim `chunked(dilim, self.batch_size)` ile porsiyonlara ayrılır; eski varsayılan
   `DEFAULT_BATCH_SIZE = 512` olduğundan **21 senaryoluk ilk dilim tek havuz görevine** düşer
   (19'luk dilim de tek görev). Tam görev uçuşu ~6–15 sn sürdüğünden 21 uçuşluk görev
   ~150–250 sn > `DEFAULT_TIMEOUT_S = 120.0`.
3. `Tier1Runner.run` görevleri **gönderim sırasıyla** `async_result.get(timeout=120.0)` ile
   bekler. 0. dilim (ilk 21 satır) 120 sn'de watchdog'a takılır; `_dropped_summary` ile o
   porsiyonun tüm satırları `outcome=failure`, `max_g=0.0`, `infra_failure=true`,
   `infra_error=null` olarak yazılır. Bu sırada diğer dilimler işçilerde bitmiş olduğundan
   onların `get` çağrıları anında döner — **yalnız ilk dilim düşer**.
4. Neden `workers=24` çoğunlukla sığıyordu: `ceil(250/24) = 11` (10–11 senaryoluk dilimler) →
   tek görev ~11 uçuş ≈ 80–130 sn; çoğu 120 sn altında kalıyordu. KAPI 3 d33'te (workers=24)
   gen1'de 11 satır düşmüş, `n_pairs=239` olmuş; diğer havuzlar 250 kalmıştı. Yani hata
   D4'ten önce de sınırda tetikleniyordu, `--workers 12` ile sistematik hâle geldi.
5. Aynı risk `engine.worker._PersistentPoolRunner.run` için de geçerliydi: `plan_batches(
   scenario_list)` (varsayılan `workers=5`) → 250 senaryoda 5×50'lik dilimler; 512'lik porsiyonla
   her 50'lik dilim tek görev olurdu. 4'lük porsiyonla 50'lik dilim 13 göreve (12×4+2) bölünür.

## 3. Etki analizi — kaç onay havuzu aslında terfi ettiriciydi

Eski D4 raporlarındaki `confirmation` kayıtları üzerinden (`n_pairs=229` nedeniyle
`need_more` kalan havuzlar; `fuel_ci95` tamamen negatif + veto yok):

| Koşu | Onaylı nesil | `need_more` + GA tamamen < 0 + veto yok | Örnek |
|---|---|---|---|
| seed 43 (`artifacts\w12_gate4`) | 15 | **8** (gen01, gen05, gen06, gen12, gen15, gen16, gen18, gen19) | gen01 `g001-c01`: `fuel_rel=-0,0269`, GA `[-0,0956, -0,0916]`, `veto_reasons=[]` |
| seed 44 (`artifacts\w12_gate4_seed44`) | 9 | **6** (gen02, gen03, gen12, gen13, gen17, gen19) | gen02 `g002-c07`: `fuel_rel=-0,0333`, GA `[-0,1209, -0,1147]`, `veto_reasons=[]` |

- `held` kalan havuzlar **gerçek veto** taşıyordu (`temas_hizi_hatasi`, `crash_artisi`,
  `inis_g_ihlali`); seed 44 gen05'in GA'sı sıfırı kesiyordu (`[-0,0013, +0,0060]`) → gerçekten
  `need_more`. Bu havuzların sonucu düzeltmeden bağımsızdır.
- Yani "0 terfi" sonucu teknik hatanın gölgesindeydi: en az 14 onay havuzu (8 + 6) yalnız
  düşen 21 satır yüzünden 250 çift eşiğine ulaşamadı. Bu havuzların düzeltmeden sonra
  terfi edeceği kestirimi güçlüdür; kesin sonuç D4 r2 gerçek koşusundan gelecektir.

## 4. A1 düzeltmesi ve gerçek doğrulama

**Kod değişikliği (`runner_jsbsim/runner.py`, A1):** `DEFAULT_BATCH_SIZE: int = 4` (önce 512);
yorum ve `Tier1Runner` docstring'i güncel. `DEFAULT_TIMEOUT_S = 120.0` **değişmedi**;
`plan_batches` **değişmedi**. 4'lük porsiyonla 21'lik dilim `4+4+4+4+4+1 = 6` göreve bölünür
(250 senaryo / 12 işçi → 71 görev, en büyük porsiyon 4); porsiyon başına ~26 sn (≤4 uçuş) →
120 sn watchdog'a yaklaşan görev yok. `engine/worker.py::_PersistentPoolRunner` ve
`runner_jsbsim/profile.py` `DEFAULT_BATCH_SIZE`'ı import ettiğinden ikisi de otomatik 4'e geçer.

**Gerçek uçuş doğrulaması (A1; seed 43 gen1 `g001-c01`, onay havuzu `confirm250`,
`gen_mission_scenarios(250, seed=5015)` × 2 taraf, `Tier1Runner(workers=12)`,
`batch_size=4`):**

| Ölçüm | Aday | Adil taban (`fair_incumbent`) |
|---|---|---|
| Satır | 250 | 250 |
| `infra_failure` | **0** | **0** |
| Sonuçlar | 248 full, 1 failure, 1 partial | 239 full, 8 partial, 3 failure |
| Duvar süresi | 138,37 s | 138,66 s |

Bölme: `batches` 11×21 + 19, `tasks=71`, `max_chunk=4`. `evaluate_promotion` sonucu:
**`decision="promoted"`**, `rung="confirm250"`, `n_pairs=250` (`n_pairs_available=250`,
`n_infra_excluded={candidate:0, incumbent:0}`), `fuel_rel_delta=-0,026974` (**−2,70%**),
`fuel_delta_kg_per_nm=-0,093712`, `fuel_ci95=[-0,095696, -0,091815]`, `veto_reasons=[]`,
`safety.ok=true` (`crash_artisi`: 0 vs 1; `hard_landing_artisi`: 1 vs 2; `inis_g_ihlali` p90
2,8439 vs 3,0802; `temas_hizi_hatasi` medyan 13,66 vs 13,82 kt, temas oranı 0,996 vs 0,968),
`fuel_coverage_ok=true`, `sample_ok=true`. Aynı havuz eski koşuda `n_pairs=229`,
GA `[-0,095615, -0,091606]`, veto yok → `need_more` idi.

Kanıt: `%TEMP%\ivmex\w12\d34\a1\` (`rows_candidate.json`, `rows_fair_incumbent.json`,
`promotion_result.json`, `run_summary.json`, `verify.log`). `ruff check runner_jsbsim` temiz
(A1).

## 5. A5 değişiklikleri (pin / test / doküman)

- **`tests/test_engine_worker.py`:**
  - `test_persistent_runner_defaults_and_lazy_import`: `DEFAULT_BATCH_SIZE == 4` pini (önce
    512), `_PersistentPoolRunner(workers=1).batch_size == 4` ek pini, alt süreç snippet'i
    `r.batch_size == 4` (timeout 120.0 aynı).
  - Yeni regresyon testi **`test_default_batch_size_keeps_confirm_pool_chunks_within_watchdog`**
    (gerçek uçuş yok): (1) `DEFAULT_BATCH_SIZE == 4`, `1 <= DEFAULT_BATCH_SIZE <= 8`,
    `DEFAULT_TIMEOUT_S == 120.0`, `Tier1Runner(workers=12)` varsayılanları ve
    `profile.DEFAULT_BATCH_SIZE == 4` + `profile._task_count(250) == 65` pinleri; (2)
    `plan_batches(250, workers=12)` → 11×21 + 19, `chunked(..., 4)` → 71 porsiyon, en büyüğü 4
    (ilk dilim 4+4+4+4+4+1, son dilim 4×4+3), eski 512'lik porsiyonla 12 dilimin de tek göreve
    düştüğü regresyon kanıtı; (3) `Tier1Runner.run(workers=12)` sahte havuzda 71 görev,
    tümü ≤4 senaryo, `worker_entry` hedefi, her `get(timeout=120.0)`, `terminate+join`;
    (4) `_PersistentPoolRunner(workers=12)` sahte havuzda 5 dilim × 50 → 65 görev, tümü ≤4,
    `get(timeout=120.0)`.
  - Etkilenmeyenler (açıkça değer veriyor): `tests/test_runner_cli.py:25` `_StubRunner(
    batch_size=512)`, `tests/test_runner_cancel.py:237,274` `batch_size=512`,
    `tests/test_w10_flight.py:289` `batch_size=512` — **dokunulmadı**.
- **Doküman:** yeni bu rapor; `CHANGELOG.md` başına W12.4 bölümü; `docs/w12_d4_raporu.md`
  başına W12.4 güncelleme notu (önceki KAPI 4 KALDI kaydı "hatalı: chunk watchdog; W12.4'te
  düzeltildi" notuyla tarihsel kayıt olarak korunur); `runner_jsbsim/README.md` 32, 45 ve 691.
  satırlardaki `batch_size=512` metinleri güncellendi.
- **`runner_jsbsim/profile.py` docstring'i (güncellendi — `debab35`):** `profile.py`
  `_execute_combo` docstring'indeki eski "batch_size=512" metni `debab35` ile
  `batch_size=4 — W12.4, ``DEFAULT_BATCH_SIZE``; timeout_s=120` olarak güncellendi (o
  commit'te satır 171; davranış `DEFAULT_BATCH_SIZE=4`'ü izler).

## 6. Dürüst notlar / riskler

1. **Önceki KAPI 4 KALDI kaydı tarihseldir:** 2026-12-25 D4 koşuları ve 9000 son denetimi bu
   chunk watchdog hatası nedeniyle geçersizdir; eşikler gevşetilmedi, hiçbir ölçüt değişmedi.
   `docs/w12_d4_raporu.md` §1'deki KAPI 4 tablosu yeni koşu sonuçlarıyla koordinatörce
   güncellenecek.
2. **Nihai 9000 denetimi ikinci kez koşulacak:** önceki 9000 denetimi hatalı D4 içindi; yeni D4
   r2 koşuları sonrası nihai denetim **yeni tohumla ikinci kez** koşulup raporda açıkça "son
   denetim ikinci kez koşuldu" denecektir (tohumun ikinci kez kullanılması kaydıyla).
3. **Doğrulama tek havuz:** A1'in gerçek uçuş doğrulaması seed 43 gen1 `g001-c01` içindir
   (250 × 2 taraf, 0 infra, `promoted`). Diğer 13 havuz (seed 43'te 8, seed 44'te 6) için
   terfi kestirimi güçlüdür ama gerçek sonuç D4 r2 koşusundan gelecektir; `held` havuzlar
   düzeltmeden bağımsız olarak gerçek veto taşımaya devam eder.
4. **Watchdog semantiği değişmedi:** `DEFAULT_TIMEOUT_S=120.0`, `result.get(timeout)` sırası ve
   düşen porsiyonun `infra_failure` yazımı aynıdır; düzeltme yalnız porsiyon boyutunu 4'e
   indirerek hiçbir görevin 120 sn'ye yaklaşmamasını sağlar (porsiyon başına ~26 sn).
5. **KAPI 3 d33'teki 11 satır düşmesi** (workers=24, gen1, `n_pairs=239`) aynı hatanın sınırda
   tezahürüdür; D4 r2 koşularında (workers=12) porsiyon 4 olduğundan beklenmez.
6. `--workers 24` ile 9000 son denetimi porsiyon 4'te 4×100 senaryo = 25 görev/konfig daha
   küçük porsiyonlarla koşar; sonuç değişmez, yalnız görev sayısı artar.

## 7. D4 r2 sonucu (koordinatör, 2026-12-28)

- **D4 r2 koşuları tamamlandı:** seed 43 `artifacts\w12_gate4_r2` — 20/20 nesil, 0 hata,
  **10 696/10 696 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3696, onay 3000`), güvenlik
  **65/80 = %81,25**, 81 gövde, **2 terfi** (gen1 `g001-c01` −%2,70; gen4 `g004-c00` −%0,08),
  22 691,5 s (6,3 saat); şampiyon `g004-c00` (6385,9 kg). Seed 44 `artifacts\w12_gate4_seed44_r2`
  — 20/20 nesil, 0 hata, **9 380/9 380 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 2880,
  onay 2500`), güvenlik **68/80 = %85,0**, 81 gövde, **2 terfi** (gen2 `g002-c07` −%3,34;
  gen19 `g019-c00` −%2,76), 20 791,5 s (5,8 saat); şampiyon `g019-c00` (6175,9 kg).
- **Son denetim — ikinci kez koşuldu (seed 9001, 100 senaryo, 400 uçuş, `--workers 24`,
  `artifacts\w12_gate4_r2\w12_acceptance.json`, `gate4_passed=false`):** ilk 9000 denetimi
  (2026-12-25) hatalı/terfisiz D4 içindi ve geçersizdir; nihai denetim taze 9001 havuzuyla
  ikinci kez koşuldu. Kriterler: **güvenlik GEÇTİ** (champion 100/100, 0 kaza/0 HL, G p90
  1,9902 vs baseline 98/100, 2 HL, G p90 3,1826), **tekrarlanabilirlik GEÇTİ** (ikinci şampiyon
  99/100, yakıt −%2,07, GA [−0,0784, −0,0598]); **performans KALDI** (champion 3,3177 vs
  baseline 3,2903 kg/nm → +%1,11, GA [+0,0293, +0,0441] kg/nm); **birlikte tasarım KALDI**
  (champion 3,3177 vs gövde-yalnız 3,2153 kg/nm → +%3,60; güvenlik 100/100 vs 32/100).
  **KAPI 4 KALDI**; eşikler değişmedi; sürüm/`main` yok. Ayrıntı `docs/w12_d4_raporu.md` §1.
- **`runner_jsbsim/profile.py:171` docstring'i:** `batch_size=4` olarak güncellendi (`debab35`).
- **A5 dosyaları:** `tests/test_engine_worker.py`, `docs/w12_4_chunk_watchdog_duzeltmesi.md`,
  `docs/w12_d4_raporu.md`, `runner_jsbsim/README.md`, `CHANGELOG.md`; kaynak değişiklik A1'in
  (`runner_jsbsim/runner.py`).

## 8. Doğrulama (A5)

- **Hedefli koşu:** `pytest -q -o addopts="" tests/test_engine_worker.py
  tests/test_runner_cancel.py tests/test_runner_cli.py tests/test_w12_d3_loop.py` →
  **100 passed in 371,13 s** (D4 r2 koşularıyla CPU paylaşımı); `tests/test_w10_flight.py -m
  "not slow and not sim"` → **19 passed, 2 deselected in 2,08 s**.
- **Tam paket:** `.venv\Scripts\python -m pytest -q` (slow/sim dâhil; `addopts="-q"` nedeniyle
  çift sessiz mod, özet satırı basılmaz): **2134 test collected; exit 0 — tümü geçti**, duvar
  süresi **1894,8 s (31 dk 35 sn)** (iki D4 r2 evrimiyle CPU paylaşımı); hata/flake yok.
  Log: `%TEMP%\ivmex\w12\d34\a5\full_pytest_w124.log`.
- **Ruff:** `ruff check tests scripts` → **All checks passed!**
- **Kapsam denetimi:** A5 değişiklikleri yalnız `tests/test_engine_worker.py`,
  `docs/w12_4_chunk_watchdog_duzeltmesi.md`, `docs/w12_d4_raporu.md`, `runner_jsbsim/README.md`,
  `CHANGELOG.md`; kaynak değişikliği A1'in (`runner_jsbsim/runner.py`); `artifacts\w12_gate4_r2*`
  dizinlerine dokunulmadı/okunmadı.
