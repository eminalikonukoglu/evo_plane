# W12.3 — İniş Uyumlu Ön Eleme Düzeltmesi (A5 raporu)

Tarih: 2026-12-25 · Dal: `w12-onarim` · Taban: `efd48fb` + commit'siz çalışma ağacı
(koordinatörün W12.2 d32 doküman notu + **A4'ün `orchestrator/w12_loop.py` + `cli.py` W12.3
değişiklikleri**; A5 testleri/dokümanı)
Rol: **A5** (doğrulama / entegrasyon) · Durum: **A4 ön eleme düzeltmesi yerinde; A5 pinleri +
doküman güncel; gerçek KAPI 3 seed 47 koşusu `artifacts/w12_gate3_seed47_d33` altında
koordinatör tarafından koşuluyor — sonuç koordinatörce eklenecek.** A5 kaynak dosyalara
yazmadı; `tests/*`, `docs/*`, `CHANGELOG.md` alanlarında çalıştı. `git add/commit/checkout/restore`
kullanılmadı.

## 1. Teşhis — KAPI 3 seed 47 d32 sonucu ve kök neden

W12.2 sonrası gerçek KAPI 3 koşusu (`artifacts/w12_gate3_seed47_d32`, 3033,34 s / 50,6 dk):
5/5 nesil, 0 altyapı hatası, **1308/1308 uçuş**, 21 farklı gövde, 0 terfi; **güvenlik geçen
finalist 5/20 = %25 < %50 → KAPI 3 KALDI.** Kalan vetolar:

- **`temas_hizi_hatasi` 13:** hepsi `touchdown_drop` — aday temas oranı **0,80–0,95** vs adil
  taban **1,00**; adayın temas eden uçuşlarında medyan hız hatası 11,6–14,5 kt (≤15 kt sınırı
  içinde). Sorun hız hatası değil, **temas etmeyen uçuşlar** (temas hızı ölçülemiyor / oran
  düşüyor).
- **`crash_artisi` 7:** aday gövde uçuşları **362/400 tam**; 25 `no_touchdown_float` + 7 kaza
  (**6 `early_touch`, 1 `nz>9`**); adil taban 388/400 tam.
- **Hard landing / pas geçme vetoları sıfır** (W12.2 controller + sentez düzeltmesi tuttu).
- **Kök neden:** aday gövde (taban ±%10 adım) + taban-gövde AP'si float/erken temas üretiyor;
  eski **4 senaryoluk ön eleme** (`gen_mission_scenarios(4, prescreen_seed)`, ayrı tohum
  1812+g) **15/16 adaya 4/4** verdiği için iniş uyumluluğunu ayırt edemiyordu. Gen2
  retrospektifi: 16 adayın **5'i güvenli**; eski 4 finalistin **4'ü de vetolu**, güvenli 5
  adayın tamamı `not_in_top4` kalmıştı. Seçim kuralı (objective önceliği) tam görev güvenliğini
  öngörmüyordu.

## 2. A4 W12.3 düzeltmesi (uygulandı — `orchestrator/w12_loop.py`, `cli.py`)

- **Yeni sabitler:** `PRESCREEN_POOL_SIZE = 20`, `PRESCREEN_SCENARIO_INDICES = (0,1,2,3,4,5,6,
  7,8,9,12,17)`, `PRESCREEN_SCENARIOS = len(...) = 12` (önce 4).
- **Ön eleme havuzu:** `prescreen_pool = gen_mission_scenarios(20, prescreen_seed)` →
  `prescreen_scenarios = [pool[i] for i in indices]` (grid 0–9: sakin/ağır, arızasız/engine/
  flap_gear/cg_shift/sensor_noise + MC 12,17: güçlü rüzgâr/shear/CG vb.). Tohum formülü
  DEĞİŞMEDİ (`1800 + g + 3·offset`; 43→1800+g, 47→1812+g). `scenario_ids` sırası:
  `m<seed>-000000…000009, 000012, 000017`.
- **Kayıt/olay:** `record["prescreen"]` korunan alanlar + `pool_size: 20`,
  `indices: [0..9,12,17]`; `scenarios: 12`, `scenario_ids` 12 kimlik,
  `flights/full/budget = n_ok×12`. `candidates_prescreened` olayına `scenarios="12"`,
  `pool_size="20"`, `indices="0,1,2,3,4,5,6,7,8,9,12,17"`.
- **Aday `candidate["prescreen"]` yeni alanları:** `no_touchdown_count` (`td_speed_error_kt`
  sonlu değil YA DA `failure_reasons` içinde `no_touchdown_float` / `goaround_abort` /
  `crash`), `goaround_count` (`goaround_abort`), `touchdown_count` (temas eden = no-touchdown
  olmayan satır), `touchdown_ratio = touchdown_count / scenarios_expected` (expected 0 → 0.0);
  `crash_count` (`crash` reason ya da `crash_cause` dolu), `hard_landing_count`
  (`hard_landing` reason); `flights/full/partial/failure/crash_count/hard_landing_count/
  full_rate/scenario_ids/scenarios_expected/error` korunur (full_rate ve touchdown_ratio paydası
  12; `infra_failure` satırlar hiçbir sayaca girmez).
- **Finalist sıralaması (7'li):** `(no_rows, crash_count, no_touchdown_count,
  hard_landing_count, -full, objective_selected, index)` — satırsız/hatalı aday sonda;
  objective yoksa `objective_stage1`, o da yoksa `inf` → eskiden `(no_rows, crash+hard, -full,
  obj, index)`.
- **Bütçe etkisi:** prescreen `n_ok×12` (≤192/nesil; önce ≤64). Örnek: 2 nesil (14+15
  sentez-ok) 2016 → **2248** (gen0 756→**868**, gen1 1260→**1380**); seed 47 (12 sentez-ok)
  1128 → **1224**; onaysız nesil ≤**392** (önce 264), 250 onaylı **892**, 500 onaylı **1392**.
- **CLI dry-run:** "uçuş ön elemesi (ayrı havuz: 12 senaryo = grid 0–9 + MC 12,17) → 4
  finalist"; "Ön eleme: finalist sırası = (kaza az, temas etmeyen az, sert iniş az, 12/12 full,
  ortak-havuz objective, aday sırası); bütçe n_ok×12 ≤ 192 uçuş/nesil"; "Ön eleme tohumu:
  … ayrı havuz, eval'den bağımsız 20'lik havuzdan 12 senaryo: grid 0–9 + MC 12,17; 1800–1992
  bandı"; "Uçuş bütçesi: … + ön eleme ≤ 192 (n_ok×12) + onay 0/500/1000".
- A4 sahte doğrulaması: `%TEMP%\ivmex\w12\d3\a4\fake_loop_check.py` **321/321**; `ruff check
  orchestrator` temiz.

## 3. Retrospektif kanıt (koordinatör; aynı AP'ler 1040–1044 + aynı adaylar/eval havuzları)

Yeni 12 senaryoluk ön eleme + yeni sıra ile 5 neslin ilk 4 finalisti (güvenlik sonuçları
20'lik değerlendirme havuzundan):

| Nesil | AP tohumu | Yeni ilk 4 finalist | Güvenli | Eski düzende güvenli |
|---|---|---|---|---|
| gen0 | 1040 | `c09, c10, c12, c03` | **3/4** | 3/4 (c03 vetolu) |
| gen1 | 1041 | `c09, c10, c08, c00` | **3/4** | 1/4 (c05 güvenli) |
| gen2 | 1042 | `c10, c11, c05, c08` | **4/4** | **0/4** (güvenli 5 adayın tamamı top4 dışı) |
| gen3 | 1043 | `c02, c09, c10, c11` | **4/4** | 1/4 (c02 güvenli) |
| gen4 | 1044 | `c05, c07, c08, c10` | **3/4** | **0/4** (c05 vetolu) |
| **Toplam** | — | — | **17/20 = %85** | **5/20 = %25** |

17/20 ≥ %50 eşiği (eşik değiştirilmedi; bu bir **seçim** düzeltmesidir). Kanıt dosyaları:
`%TEMP%\ivmex\w12\d33\coord\retro_all_gens_summary.json`, `retro_all_gens.log`. Gerçek KAPI 3
koşusu bu kestirimi doğrulamak için `artifacts/w12_gate3_seed47_d33` altında koordinatör
tarafından koşuluyor; **sonuç koordinatörce eklenecek** (bu raporun §6'sı yer tutucu).

## 4. A5 3. faz test/doküman değişiklikleri

- `tests/test_w12_d3_loop.py` (39 test): `PRESCREEN_POOL_SIZE=20`,
  `PRESCREEN_SCENARIO_INDICES=(0..9,12,17)`, `PRESCREEN_SCENARIOS=12` pinleri; `_prescreen_row`
  varsayılanı `td_speed_error_kt=3.0`; aday `prescreen` tam sözlük pinleri (yeni
  `no_touchdown_count/goaround_count/touchdown_count/touchdown_ratio`, 12 kimlik,
  `scenarios_expected=12`); `record["prescreen"]` (`scenarios=12`, `pool_size=20`, `indices`,
  `n_ok×12`); `candidates_prescreened` olayı `scenarios="12"`, `pool_size="20"`, `indices`
  string; tüm bütçe/toplam literalleri: 2 nesil **2248** (gen0 868, gen1 1380, prescreen 348),
  ladder 1368, direct promoted/held 868, bad 368, attribute 368, screen-fail 176, base_failed
  168/208, resume eski state 868/1380/2248 (özet breakdown 2000, fark 248), seed47 **1224**
  (prescreen 144); `_prescreen_record` yeni alan testleri (no_touchdown: td None / reason /
  goaround; hard reason temas sayılır; infra sayılmaz); `_prescreen_sort_key` 7'li tuple +
  crash → no_touchdown → hard → full → objective → index sırası (c hard1 d no_td1'den önce;
  d crash0 b crash1'den önce); `test_prescreen_finalist_order_end_to_end` 12 senaryo
  (full 152/156, bütçe 368, uçuş 356); `test_prescreen_few_synthesized_all_finalists` 3×12=36
  (bütçe 108, uçuş 100); `test_budget_and_flights_consistency_with_missing_prescreen_rows`
  (`len(synth)*12`, 11/12 eksik satır); `test_fitness_differentiation...` full 12;
  `test_prescreen_pool_separate_from_eval_and_always_twelve` (eski `..._always_four`; count=2'de
  de 12 kimlik; seed 47 m1812 12 kimlik); CLI dry-run metin pinleri A4'ün gerçek metinleri;
  modül docstring'lerindeki "4 senaryo" ifadeleri güncellendi.
- `tests/test_w12_d2_selection.py` (27 test): `PRESCREEN_SCENARIOS == 12`,
  `PRESCREEN_POOL_SIZE == 20`, `PRESCREEN_SCENARIO_INDICES == (0..9,12,17)`, `__all__` pinleri.
- Etkilenmedikleri doğrulananlar: `tests/test_w12_2_gate_script.py` (11) +
  `tests/test_w12_d4_acceptance.py` (39) → 50 passed.
- **Doğrulama:** `pytest -q -o addopts="" tests/test_w12_d3_loop.py
  tests/test_w12_d2_selection.py` → **66 passed in 98,44 s**; `ruff check tests scripts` →
  **All checks passed!** Tam paket sonucu §7'de.

## 5. Dürüst notlar / riskler

1. **Bu bir seçim düzeltmesidir, eşik değil:** KAPI 3 güvenlik oranı eşiği (%50) ve diğer
   eşikler değiştirilmedi; 4→12 senaryoluk ön eleme + yeni sıra yalnız hangi 4 adayın finalist
   olacağını değiştirir. Retrospektifte 17/20 güvenli; **3/20 hâlâ crash/float** (gövde/AP
   uyumu tam değil, sınırda).
2. **Retrospektif sınırı:** 17/20 kestirimi aynı AP'ler ve aynı adaylarla yapıldı; gerçek
   KAPI 3 d33 koşusunda sentez/aday tohumları aynı formülle üretilecek ama uçuş koşumu yeni
   koşu; ayrıca yeni sıra `promising`/yakıt/terfi akışını değiştirebilir — retrospektifte
   fuel/promising etkisi ölçülmedi. Gerçek sonuç `artifacts/w12_gate3_seed47_d33` bekleniyor.
3. **KAPI 3 d33 sonucu gelmeden D4 başlatılmamalı** (plan kuralı: bir kapı geçilmeden sonraki
   dalga başlamaz); D4 20 nesillik iki koşu + 9000 son denetimi hâlâ yapılmadı.
4. **Açık işler (W12.2'den devam):** 25 kt mutlak hız tavanı karşılanmıyor (göreli +%10
   çalışıyor); iki motor (`example_two_engine` ayrı ölçülür; varsayılan 1×129000 N); LQR
   seçilmiyor; structured PM payı dar (~47° / eşik 45°); marj modeli `loop_structure`'ı
   kapsamıyor; eski structured/taban AP 34/40. KAPI 1/KAPI 2 bu turda yeniden koşulmadı.
5. **A5 kaynak dosyalara yazmadı;** `w12_loop.py`/`cli.py` değişiklikleri A4'ündür; KAPI 3
   d33 çıktısına dokunulmadı.

## 6. Durum / koordinatöre notlar

- **KAPI 3 tekrarı:** koordinatör `artifacts/w12_gate3_seed47_d33` altında koşuyor (seed 47,
  5 nesil, 20 count, aynı eşikler; W12.3 ön eleme 12 senaryo). **Sonuç:** koordinatör koşusu
  sonrası eklenecek (`artifacts/w12_gate3_seed47_d33/w12_report.json`; `docs/w12_d3_raporu.md`
  §5 tablosu ve bu raporun §6'sı). D4 sonuçtan önce başlatılmaz.
- **Dosyalar:** A5 değişiklikleri `tests/test_w12_d3_loop.py`, `tests/test_w12_d2_selection.py`,
  `docs/w12_3_inceleme_duzeltme_raporu.md`, `docs/w12_d4_raporu.md`, `CHANGELOG.md`; commit yok.

## 7. Doğrulama (A5 3. faz)

- **Hedefli koşu:** `pytest -q -o addopts="" tests/test_w12_d3_loop.py
  tests/test_w12_d2_selection.py` → **66 passed in 98,44 s** (39 + 27); etkilenmeyenler:
  `tests/test_w12_2_gate_script.py` + `tests/test_w12_d4_acceptance.py` → **50 passed in
  4,93 s**; dördü birlikte → **116 passed in 70,13 s**.
- **Tam paket:** `.venv\Scripts\python -m pytest -q` (slow/sim dâhil; `addopts="-q"` nedeniyle
  çift sessiz mod, özet satırı basılmaz): **2133 test collected; exit 0 — tümü geçti**, duvar
  süresi **950,8 s (15 dk 51 sn)** (KAPI 3 d33 koşusuyla CPU paylaşımı); hata/flake yok.
- **Ruff:** `ruff check tests scripts` → **All checks passed!**
- **Kapsam denetimi:** A5 değişiklikleri yalnız `tests/test_w12_d3_loop.py`,
  `tests/test_w12_d2_selection.py`, `docs/w12_3_inceleme_duzeltme_raporu.md`,
  `docs/w12_d4_raporu.md`, `CHANGELOG.md`; kaynak değişiklikleri A4'ün
  (`orchestrator/w12_loop.py`, `orchestrator/cli.py`); KAPI 3 d33 çıktısına dokunulmadı.
