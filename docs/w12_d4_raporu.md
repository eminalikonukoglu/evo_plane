# W12 D4 — Kabul ve Sürüm Raporu (KAPI 4)

Tarih: 2026-12-23 · Dal: `w12-onarim` · Plan: [`docs/w12_duzeltme_plani_5_ajan.md`](w12_duzeltme_plani_5_ajan.md) §5 **D4** + §2 tohumlar + §9 kararlar
Rol: **A5** (kabul aracı, testler, rapor) · Durum: **KAPI 4 KALDI — şart tutmadı (geçerli W12.7 sonucu: 2026-12-29, D4 w127 s43/s44 + son denetim 9002 — üçüncü kez; güvenlik vetosu `inis_g_ihlali` + performans −%1,31 vs −%5; birlikte tasarım ✓, tekrarlanabilirlik ✓); sürüm 0.20.0 / README / `main` birleştirmesi yok**

> **W12.6 kapsam notu (2026-12-28):** Bu rapordaki "geçerli KAPI 4" sonucu
> **D4 r2 + 9001 denetimi** (aşağıdaki blok ve §1 tablosu) **w12-v1 çağında, W12.5 `w12-v2`
> ölçütü ve A1 arıza fiziği düzeltmesi (`9e73240`) öncesinde** üretilmiştir; ayrıca tek motorlu
> (`1×129000 N`) tabanla koşulmuştur. HEAD'in kabul aracı `scripts/w12_acceptance.py`,
> `score_version="w12-v1"` koşu köklerini **reddeder**: `AcceptanceError: w12_report.json:
> score_version 'w12-v1' (beklenen 'w12-v2')` (CLI çıkış 2; `artifacts\w12_gate4_r2`,
> `artifacts\w12_gate4_seed44_r2`, `artifacts\w12_gate4`). A1 düzeltmesiyle `engine` ve
> `cg_shift` arızaları twin modda gerçekten uygulandığından bu köklerin uçuş sonuçları da
> geçersizdir. Bu nedenle D4 r2 + 9001 kaydı **tarihsel kayıt** olarak korunur; **yeni geçerli
> KAPI 4 sonucu W12.7'dedir** (D4 `artifacts\w12_gate4_w127_s43`, `artifacts\w12_gate4_w127_s44`
> + son denetim 9002 — üçüncü kez; §1: **KALDI**, `gate4_passed=false`). W12.6 ayrıntıları:
> [`docs/w12_6_duzeltme_raporu.md`](w12_6_duzeltme_raporu.md); W12.7:
> [`docs/w12_7_duzeltme_raporu.md`](w12_7_duzeltme_raporu.md).
> Eşikler değişmedi; sürüm 0.20.0, README düzeltmeleri ve `main`'e birleştirme yapılmadı.

> **W12.4 / D4 r2 sonucu (tarihsel kayıt — w12-v1 çağı, A1 öncesi, tek motor; artık geçerli KAPI 4 değil): KAPI 4 KALDI ("şart tutmadı").** 2026-12-25
> D4 koşularındaki chunk watchdog hatası (`DEFAULT_BATCH_SIZE=512 → 4`;
> `docs/w12_4_chunk_watchdog_duzeltmesi.md`) düzeltildikten sonra iki 20 nesillik evrim yeniden
> koşuldu:
> - **Seed 43 r2 (`artifacts\w12_gate4_r2`):** 20/20 nesil, `errors=[]`, **10 696/10 696 uçuş**
>   (`base 2000, fair 1600, atıf 400, ön eleme 3696, onay 3000`), güvenlik **65/80 = %81,25**,
>   81 farklı gövde, **2 terfi** (gen1 `g001-c01` −%2,70; gen4 `g004-c00` −%0,08), süre
>   22 691,5 s (6,3 saat); şampiyon **`g004-c00`** (gen4, 6385,9 kg).
> - **Seed 44 r2 (`artifacts\w12_gate4_seed44_r2`):** 20/20 nesil, `errors=[]`, **9 380/9 380 uçuş**
>   (`base 2000, fair 1600, atıf 400, ön eleme 2880, onay 2500`), güvenlik **68/80 = %85,0**,
>   81 farklı gövde, **2 terfi** (gen2 `g002-c07` −%3,34; gen19 `g019-c00` −%2,76), süre
>   20 791,5 s (5,8 saat); şampiyon **`g019-c00`** (gen19, 6175,9 kg).
> - **Son denetim — ikinci kez koşuldu (2026-12-28, `--seed 9001 --count 100 --workers 24`,
>   4×100 = 400 uçuş, `artifacts\w12_gate4_r2\w12_acceptance.json`):** ilk 9000 denetimi
>   (2026-12-25) chunk watchdog hatalı/terfisiz D4 içindi ve geçersizdir; bu nihai denetim taze
>   9001 havuzuyla **ikinci kez** koşuldu (D4 raporu kuralı: açıkça "son denetim ikinci kez
>   koşuldu"). Eşikler değişmedi. **Sonuç: `gate4_passed=false`** — güvenlik **GEÇTİ**,
>   tekrarlanabilirlik **GEÇTİ**; **performans KALDI** (şampiyon yakıt 3,3177 vs taban 3,2903
>   kg/nm → **+%1,11**, GA [+0,0293, +0,0441] kg/nm) ve **birlikte tasarım KALDI** (şampiyon
>   3,3177 vs gövde-yalnız 3,2153 kg/nm → **+%3,60**; oysa güvenlik 100/100 vs 32/100).
>   Ayrıntı §1.
> Eşikler gevşetilmedi; **sürüm 0.20.0, README iddia düzeltmeleri ve `main`'e birleştirme
> yapılmadı** (plan §5). **Geçersizlik notu (W12.6):** bu bloktaki ölçümler w12-v1 ham kg/nm
> ölçütüyle ve A1 öncesi (motor/CG arızaları twin modda maskeli) fizikle alınmıştır; kabul aracı
> w12-v1 köklerini reddeder (çıkış 2) ve W12.6'da tüm kapı koşuları yeniden yapılacaktır.
> Aşağıdaki 2026-12-25 KALDI bloğu ve eski tablo da tarihsel kayıttır.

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


> **KAPI 4 sonucu (2026-12-25): KALDI — "şart tutmadı" (hatalı: chunk watchdog; W12.4'te düzeltildi — tarihsel kayıt).** İki 20 nesillik evrim koşusu
> (seed 43 `artifacts\w12_gate4`, seed 44 `artifacts\w12_gate4_seed44`) da 0 hata ile
> tamamlandı ancak **hiç terfi çıkmadı** (şampiyon gen0 taban gövdesi + varsayılan otopilot:
> 6400 kg, `9b8ffda2d75f…`). Bu nedenle 9000 son denetiminde (tek kez, 400 uçuş, 100 senaryo)
> dört config (`baseline`, `champion`, `champion_airframe_only`, `second_champion`) birebir
> aynı sonucu verdi: **98/100 tam (%98), yakıt medyan 3,3591 kg/nm, 0 kaza, 2 sert iniş, G p90
> 3,3072, temas hızı medyanı 56,81 kt**. KAPI 4'ün dört ölçütü de KALDI:
> güvenlik (`inis_g_ihlali`, `temas_hizi_hatasi` vetoları), performans (`fuel_rel_delta=+0,0000`,
> GA `[0, 0]`), birlikte tasarım (`fuel_rel_delta=+0,0000`), tekrarlanabilirlik
> (`fuel_rel_delta=+0,0000`, GA `[0, 0]`). `gate4_passed=false`, araç çıkışı 1; kanıt
> `artifacts\w12_gate4\w12_acceptance.json`. Eşikler gevşetilmedi; `main`'e birleştirme,
> sürüm 0.20.0 ve README iddia düzeltmeleri **yapılmadı** (plan §5: "Şart tutmazsa rapor bunu
> açıkça yazar, eşik sonradan gevşetilmez"). Aşağıdaki tarihsel notlar (2026-12-23/24/25) D4
> koşuları öncesindeki durumu belgeler; §1'deki D4 r2 + 9001 tablosu da W12.6'da geçersiz
> kalmıştır (tarihsel). Güncel durum §1/§7'de ve [`docs/w12_7_duzeltme_raporu.md`](w12_7_duzeltme_raporu.md) §6'dadır.

## 1. KAPI 4 tablosu — W12.7 geçerli sonuç (2026-12-29, son denetim 9002) + tarihsel D4 r2/9001

### W12.7 geçerli KAPI 4 sonucu — 2026-12-29 (D4 w127 s43/s44 + son denetim 9002, üçüncü kez): KALDI

Ölçüm: `artifacts\w12_gate4_w127_s43\w12_acceptance.json` (`schema="w12_acceptance/1"`, seed **9002**, count 100, workers 24, `score_version="w12-v2"`, `generated_at=2026-12-29T19:09:21+00:00`, `out_root="artifacts\w12_gate4_w127_s43\acceptance"`, **`gate4_passed=false`**). Koşu kökleri: `artifacts\w12_gate4_w127_s43` (seed 43), `artifacts\w12_gate4_w127_s44` (seed 44).
**Son denetim üçüncü kez koşuldu (9000, 9001, 9002):** 9000 (2026-12-25) hatalı/terfisiz D4 içindi, 9001 (2026-12-28) w12-v1 + A1 öncesi + tek motor içindi; ikisi de geçersizdir, 9002 taze tohumdur.

**D4 evrim koşuları (2×20 nesil, 20'lik havuz, `--workers 12`):** seed 43 `artifacts\w12_gate4_w127_s43` — 20/20 nesil, `errors=[]`, **8720/8720 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3720, onay 1000`), güvenlik **74/80 = %92,5**, 81 gövde, 12 960,57 s; şampiyon **`g001-c01`** (gen 1; empty 6230,83 kg; fp `714898b2ee14…`), tek terfi gen 1 (confirm seed 5015, `fuel_rel_delta=-0.00917`, CI [−0.04424, −0.02826], n=250); gen 18 `g018-c09` promising → held. Seed 44 `artifacts\w12_gate4_w127_s44` — 20/20 nesil, `errors=[]`, **12 728/12 728 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3228, onay 5500`), güvenlik **64/80 = %80,0**, 81 gövde, 16 014,87 s; şampiyon **`g013-c08`** (gen 13; empty 6349,19 kg; fp `a45960301d0d…`), terfiler gen 9 `g009-c00` (confirm 5137, −%0,973) ve gen 13 `g013-c08` (confirm 5197, −%2,197).

**`failures` (aynen iki satır):**
- `güvenlik: şampiyon tabana karşı veto aldı: inis_g_ihlali`
- `performans: mil başına yakıt düşüşü yetersiz: fuel_rel_delta=-0.0131 (gereken ≤ -0.05; en az %5 düşük)`

| Ölçüt | Şart (plan §5) | Ölçüm (seed 9002) | Durum |
|---|---|---|---|
| **Güvenlik** | Şampiyon tabandan kötü değil; 100 uçuşta en az %97 tam başarı | champion **98/100 = 0.98 ≥ 0.97** (`full_rate_ok=true`, infra 0; baseline **87/100 = 0.87**), 0 kaza, 2 HL; ancak `evaluate_safety` veto **`inis_g_ihlali`**: aday p90 **3.044 G > 3.0** (incumbent 3.3317, `relative_above=false`); diğer kontroller ok (kaza 0=0, HL 2 vs 3 delta −1, temas hızı 8.93 vs 55.695 kt, temas 100/100 vs 90/100) | **KALDI** |
| **Performans** | Mil başına yakıt en az %5 düşük, GA sıfırı içermiyor | champion **3.8279** vs baseline **3.8755 kg/nm** → `fuel_rel_delta=-0.01314` (**−%1,31**; gereken ≤ −0.05), `fuel_ci95=[-0.05688, -0.04373]` (`ci_ok=true`), `fuel_delta_kg_per_nm=-0.05027`, `n_pairs=100`, `n_fuel_pairs=85`; `decision="held"` | **KALDI** |
| **Birlikte tasarım** | Yeni gövde + yeni otopilot, yeni gövde + eski otopilottan iyi | champion 3.82791 vs champion_airframe_only 3.86361 kg/nm → `fuel_rel_delta_vs_airframe_only=-0.005258`, CI [−0.02256, −0.01735]; full_rate 0.98 vs 0.87; kaza 0=0; HL 2=2 → `ok=true` | **GEÇTİ** |
| **Tekrarlanabilirlik** | İkinci evrim tohumu da tabanı geçer | second_champion (`g013-c08`) vs baseline: 3.7579 vs 3.8755 kg/nm → `fuel_rel_delta=-0.03604` (**−%3,60**), CI [−0.14222, −0.13364] < 0, `fuel_delta_kg_per_nm=-0.13791`; full_rate **1.00 (100/100)**; `safety_ok=true` (vetoes []); `ok=true`; `decision="need_more"` (n=100<250) | **GEÇTİ** |
| **KAPI 4 kapısı** | Dört ölçütün dördü de geçer | `gate4_passed=false`; 2 `failures` satırı (güvenlik + performans); araç çıkışı 1 | **KALDI** |

**Config özeti (seed 9002, 100 uçuş/config, aynı havuz):**

| Config | full | partial | failure | full_rate | Kaza | HL | G p90 | \|td\| med. kt | Yakıt med. kg/nm |
|---|---|---|---|---|---|---|---|---|---|
| baseline (2×76000 taban + DEFAULT AP) | 87 | 10 | 3 | 0.87 | 0 | 3 | 3.3317 | 55.695 | 3.8755 |
| champion (`g001-c01`: gövde + AP) | 98 | 0 | 2 | 0.98 | 0 | 2 | 3.044 | 8.93 | 3.8279 |
| champion_airframe_only (şampiyon gövde + DEFAULT AP) | 87 | 11 | 2 | 0.87 | 0 | 2 | 3.0777 | 58.12 | 3.8636 |
| second_champion (`g013-c08`) | 100 | 0 | 0 | 1.00 | 0 | 0 | 2.5786 | 11.69 | 3.7579 |

**Teşhis (dürüst):** Bu kez KAPI 4'ü **performans** (şampiyon tabana göre yalnız −%1,31; gereken ≤ −%5) ve **güvenlik sınırı** (G p90 3.044 > 3.0 mutlak eşiği; `full_rate` 98/100 = 0.98 ≥ 0.97 olmasına rağmen `inis_g_ihlali` vetosu) kaybettirdi. Birlikte tasarım (şampiyon gövde+AP, gövde-yalnız+DEFAULT AP'den yakıtça ve full_rate'çe üstün) ve tekrarlanabilirlik (`g013-c08` 100/100, −%3,60) geçti. Eşikler gevşetilmedi; sürüm 0.20.0, README iddia düzeltmeleri ve `main` birleştirmesi yapılmadı; 9002 havuzu yeniden kullanılmaz.

### Tarihsel kayıt: D4 r2 + 9001 (2026-12-28, geçersiz)

> **Kapsam (W12.6):** Aşağıdaki tablo ve config özeti **w12-v1** ölçütü (ham `fuel_per_nm_kg`
> medyanı), **A1 arıza fiziği düzeltmesi öncesi** fizik (motor/CG arızaları twin modda maskeli)
> ve **tek motorlu 1×129000 N taban** ile üretilmiştir; bu nedenle artık geçerli KAPI 4 değildir ve
> yalnız tarihsel kayıttır. HEAD'in kabul aracı `score_version="w12-v1"` köklerini reddeder
> (`AcceptanceError`, CLI çıkış 2). W12.6'da D4/9002 başlatılmadı (KAPI 3 KALDI); **W12.7 geçerli
> KAPI 4 tablosu yukarıdadır** (son denetim 9002, 2026-12-29 — KALDI).

Ölçüm (tarihsel): `artifacts\w12_gate4_r2\w12_acceptance.json` (`schema="w12_acceptance/1"`, seed **9001**, count 100, workers 24, `generated_at=2026-12-28T08:03:53+00:00`, `gate4_passed=false`; `score_version="w12-v1"` — güncel araç w12-v2 bekler). Koşu kökleri: `artifacts\w12_gate4_r2` (seed 43), `artifacts\w12_gate4_seed44_r2` (seed 44).

| Ölçüt | Şart (plan §5) | Ölçüm | Durum |
|---|---|---|---|
| **Güvenlik** | Şampiyon tabandan kötü değil; 100 uçuşta en az %97 tam başarı | champion **100/100 (%100 ≥ %97)**, 0 kaza, 0 HL, G p90 **1,9902**; baseline 98/100, 2 HL, G p90 3,1826; `evaluate_safety` veto yok → `criteria.safety.ok=true` | **GEÇTİ** |
| **Performans** | Mil başına yakıt en az %5 düşük, güven aralığı sıfırı içermiyor | champion 3,317715 vs baseline 3,290275 kg/nm → `fuel_rel_delta=+0,01107` (**+%1,11**), `fuel_ci95=[+0,02930, +0,04407]` kg/nm tamamen > 0; `ok=false` | **KALDI** |
| **Birlikte tasarım kanıtı** | Yeni gövde + yeni otopilot, yeni gövde + eski otopilotu geçer | champion 3,317715 vs champion_airframe_only 3,2153 kg/nm → `fuel_rel_delta_vs_airframe_only=+0,03598` (**+%3,60**); güvenlik ise 100/100 vs 32/100 (3 kaza, 2 HL, 63 partial; G p90 3,9246) — yakıt şartı sağlanmadı → `ok=false` | **KALDI** |
| **Tekrarlanabilirlik** | İkinci bir evrim tohumu da tabanı geçer | second_champion (seed 44 `g019-c00`) 99/100, 0 kaza, 0 HL, G p90 2,3043, yakıt 3,24603 vs baseline 3,290275 → `fuel_rel_delta=-0,02068` (**−%2,07**), `fuel_ci95=[-0,07839, -0,05976]` tamamen < 0; `safety_vetoes=['temas_hizi_hatasi']` ama `full_rate` %99 ≥ taban %98 (OR kuralı) → `ok=true` | **GEÇTİ** |
| **KAPI 4 kapısı** | Dört ölçütün dördü de geçer | `gate4_passed=false`; 3 `failures` satırı (performans ×2 + birlikte tasarım); `warnings=[]`; araç çıkışı 1 | **KALDI** |

**Hata listesi (`failures`):** performans yakıt düşüşü yetersiz (`fuel_rel_delta=+0,0111`, gereken ≤ −0,05); performans GA %95 sıfırı içermiyor / üst sınır < 0 değil (`[+0,02930, +0,04407]`); birlikte tasarım şampiyon yeni gövde + eski otopilottan yakıtça üstün değil (3,3177 vs 3,2153 kg/nm; `+0,0360`).

**Config özeti (100 uçuş/config, aynı havuz seed 9001):**

| Config | Tam | Kaza | Sert iniş | G p90 | Temas hızı med. \|hata\| | Yakıt medyan (kg/nm) | Süre |
|---|---|---|---|---|---|---|---|
| baseline (taban uçak + DEFAULT AP) | 98/100 (%98) | 0 | 2 | 3,1826 | 54,33 kt | 3,290275 | 60,8 s |
| champion (seed 43 şampiyonu `g004-c00`) | **100/100 (%100)** | 0 | **0** | **1,9902** | **13,45 kt** | 3,317715 | 65,1 s |
| champion_airframe_only (g004-c00 gövde + DEFAULT AP) | 32/100 (%32) | 3 | 2 | 3,9246 | 46,95 kt | 3,2153 | 63,0 s |
| second_champion (seed 44 şampiyonu `g019-c00`) | 99/100 (%99) | 0 | 0 | 2,3043 | 13,35 kt | 3,24603 | 59,7 s |

**Koşu künyesi:**

| Alan | Değer |
|---|---|
| Denetim tohumu (`--seed`) | **9001** (9000–9099 bandı; **son denetim ikinci kez koşuldu**: ilk 9000 denetimi 2026-12-25'te hatalı/terfisiz D4 içindi, geçersiz) |
| Havuz (`--count`) | 100 senaryo `m9001-000000` … `m9001-000099` (CRN, dört config'te aynı) |
| Uçuş sayısı | 4 × 100 = 400 uçuş (slim; hepsi `ok`, `infra_failure` yok) |
| İşçi / süre | `--workers 24`; config süreleri 60,8 / 65,1 / 63,0 / 59,7 s |
| 1. evrim (seed 43 r2) | 20/20 nesil, `errors=[]`, **10 696/10 696 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 3696, onay 3000`), güvenlik **65/80 = %81,25**, 81 gövde, **2 terfi** (gen1, gen4), süre 22 691,5 s (6,3 saat); şampiyon `g004-c00` (6385,87 kg) |
| 2. evrim (seed 44 r2) | 20/20 nesil, `errors=[]`, **9 380/9 380 uçuş** (`base 2000, fair 1600, atıf 400, ön eleme 2880, onay 2500`), güvenlik **68/80 = %85,0**, 81 gövde, **2 terfi** (gen2, gen19), süre 20 791,5 s (5,8 saat); şampiyon `g019-c00` (6175,86 kg) |
| Karar | `gate4_passed=false` → **KAPI 4 KALDI, "şart tutmadı"**; sürüm 0.20.0, README düzeltmeleri ve `main`'e birleştirme **yapılmadı**. |

**Teşhis (dürüst):** İniş güvenliği ve tekrarlanabilirlik çözüldü (şampiyon %100/99 tam, 0 HL, G p90 1,99–2,30; aynı gövde + eski DEFAULT AP %32'de kalıyor: 3 kaza, 2 HL, 63 partial). KAPI 4'ü kaybettiren **yakıt**: sentezlenen yeni otopilot (enerji yönlendirmesi + `loop_structure`) aynı gövdede eski DEFAULT AP'ye göre **+%3,60 daha fazla yakıyor**; aday gövdenin adil tabana göre kazandığı ~%2,7 yakıt avantajını yiyor ve taban DEFAULT AP'ye karşı net **+%1,11**'e dönüşüyor (seed 44 şampiyonu ikinci tohumda −%2,07 ile tabanı geçebiliyor — tekrarlanabilirlik bu yüzden geçti). Sentez amaç ağırlıklarında `fuel_per_nm_kg=0.0` olduğundan sentez yakıtı optimize etmiyor; KAPI 4 performansı için sentez amaç fonksiyonuna/yapı seçimine yakıt terimi eklenmesi veya yakıt-dostu AP seçimi gerekir (eşik değişmeden).

## 2. Koşu komutları (W12.4 / w12-v1 dönemi — tarihsel)

> W12.6 güncel komutları (yeni kökler `artifacts\w12_*_w126*`, son denetim 9002) ve güncel
> `score_version="w12-v2"` akışı için [`docs/w12_6_duzeltme_raporu.md`](w12_6_duzeltme_raporu.md) §6'ya bakın.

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
- Araç yalnız `w12` koşu kökü kabul eder ve güncel `score_version="w12-v2"` bekler
  (`strategy="w12"`); `w12-v1` dahil farklı `score_version` taşıyan kökler `AcceptanceError`
  ile reddedilir (çıkış 2; ör. `w12_report.json: score_version 'w12-v1' (beklenen 'w12-v2')`),
  legacy/w10 da çıkış 2'dir. Şampiyon tanımları `w12_report.json` yoksa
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

Dönüş: `schema="w12_acceptance/1"`, `score_version="w12-v2"` (w12-v2'de yakıt
`row_fuel_per_nm` / `fuel_route_kg/80` üzerinden; eski w12-v1 kökleri reddedilir), `seed`, `count`,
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

## 4. KAPI 3 → D4 girdisi (tarihsel — A1 öncesi; W12.7'de yeniden koşuldu)

KAPI 3 (D3) sonucu `docs/w12_d3_raporu.md` §8 / `docs/w12_3_inceleme_duzeltme_raporu.md` §6:
`artifacts\w12_gate3_seed47_d33` — **12/20 = %60 ≥ %50; GEÇTİ** (5/5 nesil, 0 hata, 3912/3912
uçuş, 21 gövde, 4053,0 s). **W12.6 notu:** bu koşu tek motorlu taban, arıza maskeli twin mod ve
w12-v1 ölçütüyle yapıldığından geçerliliği yoktur; KAPI 3 seed 47 W12.6'da w126 ile yeniden
koşuldu (güvenlik 1/20 = %5, KALDI) ve W12.7'de aynı tohum/aynı eşiklerle w127 ile **GEÇTİ:
13/20 = %65** (`artifacts\w12_gate3_seed47_w127`; ayrıntı
[`docs/w12_7_duzeltme_raporu.md`](w12_7_duzeltme_raporu.md) §1). KAPI 3 geçildikten sonra D4
koşuları başlatılmıştı (§1, tarihsel).

## 5. README iddia taraması (sürüm kapanışı için — şimdi DOKUNULMADI)

Plan §5: "Şart tutarsa README'deki LQR, MPC ve Tier-2 iddiaları gerçek duruma göre
düzeltilir ve sürüm çıkar." Aşağıdaki tarama `Select-String -Path README.md -Pattern
"LQR|MPC|Tier-2"` ile yapıldı; **gerçek durum** sütunu kod/rapor kanıtına dayanır.
KAPI 4 henüz geçerli sonuç vermedi (D4 r2 + 9001 kaydı w12-v1 çağı + A1 öncesi + tek motor olduğundan **geçersizdir**; W12.6 yeniden koşusu bekleniyor) → plan §5 gereği README iddia düzeltmeleri ve sürüm **yapılmadı**; tarama kayıt olarak durur.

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

## 6. Sürüm kapanışı kontrol listesi (W12.7 — w12-v2; KAPI 4 KALDI)

- [x] **W12.7 ön koşulları:** KAPI 3 seed 47 (`artifacts\w12_gate3_seed47_w127`) **GEÇTİ: 13/20 = %65 ≥ %50** (5/5 nesil, 0 hata, 4256 uçuş, 21 gövde, şampiyon `g002-c04` 6253,64 kg; w126 1/20 = %5 KALDI); A1/A3/A2/A4 tamam (`e0232e7`, `6bf2694`); `ruff check .` temiz.
- [x] 1. evrim: `artifacts\w12_gate4_w127_s43\w12_report.json` → `completed=20`, `failed=0`, `errors=[]`, **8720/8720 uçuş**, güvenlik 74/80 = %92,5, 81 gövde, şampiyon `g001-c01` (gen 1; 6230,83 kg), 12 960,57 s; tek terfi gen 1.
- [x] 2. evrim: `artifacts\w12_gate4_w127_s44\w12_report.json` → `completed=20`, `failed=0`, `errors=[]`, **12 728/12 728 uçuş**, güvenlik 64/80 = %80,0, 81 gövde, şampiyon `g013-c08` (gen 13; 6349,19 kg), 16 014,87 s; terfiler gen 9 `g009-c00` ve gen 13 `g013-c08`.
- [x] Son denetim: `scripts\w12_acceptance.py --run-root artifacts\w12_gate4_w127_s43 --second-run-root artifacts\w12_gate4_w127_s44 --seed 9002 --count 100 --workers 24 --json artifacts\w12_gate4_w127_s43\w12_acceptance.json` → koşuldu; **`gate4_passed=false` — KAPI 4 KALDI**. Raporda açıkça **"son denetim üçüncü kez koşuldu (9000, 9001, 9002)"** yazıldı (9000/9001 geçersiz). `failures` aynen: `güvenlik: şampiyon tabana karşı veto aldı: inis_g_ihlali`; `performans: mil başına yakıt düşüşü yetersiz: fuel_rel_delta=-0.0131 (gereken ≤ -0.05; en az %5 düşük)`.
- [x] §1'deki W12.7 geçerli tablosu JSON'dan dolduruldu (config/criteria); D4 r2 + 9001 tablosu tarihsel kayıt olarak korunuyor.
- [ ] KAPI 4 **geçtiyse**: README §5'teki LQR/MPC/Tier-2/aircraft_def satırları gerçek duruma göre düzeltildi, sürüm kapanışı yapıldı (0.20.0 önerisi), `main`e birleştirme yapıldı — **KAPI 4 KALDI, uygulanmadı**.
- [x] KAPI 4 **kalmadıysa**: rapor hangi kriterin hangi sayıyla kaldığını açıkça yazar (**güvenlik** `inis_g_ihlali`: p90 3,044 > 3,0; **performans** `fuel_rel_delta=-0.0131` vs ≤ −0,05), eşikler gevşetilmez, sürüm çıkarılmaz, README iddiaları düzeltilmez; `failures` satırları buraya aynen taşındı; "son denetim yalnız bir kez" kuralı gereği 9002 havuzu yeniden kullanılmaz (yeni koşu ancak yeni bir plan kararıyla).
- [x] A5 doğrulaması: `ruff check .` temiz; tam paket **2183 passed (801,89 s)** (A4, `6bf2694`).

## 7. Açık işler (W12.7 sonrası — KAPI 4 KALDI)

1. **W12.7 sonucu (2026-12-29) — KAPI 3 GEÇTİ, KAPI 4 KALDI (son denetim 9002, üçüncü kez); sürüm/README/`main` yok:** KAPI 3 seed 47 (w12-v2) `artifacts\w12_gate3_seed47_w127\w12_report.json` → 5/5 nesil, 0 hata, 4256 uçuş, 21 gövde, **güvenlik 13/20 = %65 ≥ %50 → GEÇTİ** (w126 aynı tohum: 1/20 = %5 KALDI); şampiyon `g002-c04` (6253,64 kg). D4 `artifacts\w12_gate4_w127_s43` (20/20, 0 hata, 8720 uçuş, güvenlik %92,5, 81 gövde, 12 960,57 s, şampiyon `g001-c01` 6230,83 kg) ve `artifacts\w12_gate4_w127_s44` (20/20, 0 hata, 12 728 uçuş, güvenlik %80,0, 81 gövde, 16 014,87 s, şampiyon `g013-c08` 6349,19 kg) tamamlandı. **Son denetim 9002 (üçüncü kez; 9000, 9001 geçersiz) `artifacts\w12_gate4_w127_s43\w12_acceptance.json`: `gate4_passed=false` — KAPI 4 KALDI.** `failures` aynen: `güvenlik: şampiyon tabana karşı veto aldı: inis_g_ihlali` (p90 3,044 > 3,0; full_rate 98/100 = 0.98 ≥ 0.97) ve `performans: mil başına yakıt düşüşü yetersiz: fuel_rel_delta=-0.0131 (gereken ≤ -0.05; en az %5 düşük)` (medyan 3,8279 vs 3,8755 kg/nm). Birlikte tasarım GEÇTİ (3,8279 vs 3,8636; full 0.98 vs 0.87; HL 2=2), tekrarlanabilirlik GEÇTİ (`g013-c08` 100/100, −%3,60). Eşikler değişmedi; **sürüm 0.20.0, README iddia düzeltmeleri ve `main` birleştirmesi yapılmadı**; 9002 havuzu kullanıldı — yeniden kullanılmaz (yeni koşu ancak yeni bir plan kararıyla). Ayrıntı [`docs/w12_7_duzeltme_raporu.md`](w12_7_duzeltme_raporu.md) §6.
2. **A1–A7 tamamlandı; W12.6 doğrulaması (2026-12-28, tarihsel): KAPI 3 seed 47 (`artifacts/w12_gate3_seed47_w126`) güvenlik 1/20 = %5,0 < %50 → KALDI (5/5 nesil, 0 hata, 2328 uçuş, 21 gövde geçti); KAPI 1 tazelemesi DEFAULT AP ile 35/40 → KALDI; D4/9002 başlatılmadı:** W12.4/D4 r2 + 9001 kaydı w12-v1 çağında, A1 arıza fiziği düzeltmesi ve W12.5 `w12-v2` öncesi, tek motorlu tabanla üretildiğinden **geçersizdir** (kabul aracı `score_version="w12-v1"` köklerini reddeder: `AcceptanceError`, CLI çıkış 2; ayrıca `engine`/`cg_shift` arızaları twin modda maskeliydi). KAPI 3 d33 (`artifacts\w12_gate3_seed47_d33`, 12/20 = %60) da A1 öncesi olduğundan geçersizdir; KAPI 1/2/3 ve D4 W12.7'de yeni köklerle (`artifacts\w12_*_w127*`) yeniden koşuldu, nihai denetim taze tohum **9002** ile üçüncü kez yapıldı (sonuç madde 1). Eşikler değişmedi (KAPI 4: performans ≤ −%5 + GA üst < 0, güvenlik %97/100, birlikte tasarım, tekrarlanabilirlik; KAPI 3 %50; ara kapı 38/40).
3. **A2 yakıt-duyarlı sentez tamamlandı (`85b66aa`):** 2×76000 taban, gerçek arızalar, w12-v2; 5 tohum (1040–1044) ara kapı **40/39/39/40/40** (5/5 ≥ 38/40; DEFAULT 35/40); resmî sabit-rota yakıtı DEFAULT'a göre **5/5 negatif: −%0,57, −%0,85, −%0,68, −%0,87, −%0,68** (ham −%1,13…−%0,08); AP'ler full 39–40/40, |td| 2,53–8,25 kt, G iniş p90 2,70–2,76; 0 crash, 1 HL, 1 float (1041 `m145-000015` HL 3,074 g sınırda; 1042 `m145-000012` `no_touchdown_float` partial). Tasarım: `fuel_route_kg` ağırlığı 0.10, `ENERGY_PARAMS` 24, bütçe 360, 10 işçi, yakıt-duyarlı sıcak başlangıç, arıza-fazı havuz sınıfları, `_EG_DEFAULTS` 41, `xtk_bank_limit_rad=0.40` (asimetrik itki trimi; `m145-000006` 40/40). `scripts/w12_6_ap_validation.py`: −%2 hedefiyle **KALDI 0/5**, −%0,5 geliştirme eşiğiyle **GEÇTİ 5/5** (`validation_v7_m05.json`, 196,6 s). Dürüst sınır: −%2 hedefi fizik gerekçesiyle tutmadı (başabaş ~264 kt; W12 150 kt temas zarfı ~%0,3–0,5 maliyet); paired medyan 1044'te +%0,04; `climb_speed_guard_kt` açılmadı. KAPI 4 −%5 ve co-design D4/9002'de ölçülecek (ayrıntı `docs/w12_6_duzeltme_raporu.md` §4).
4. **Diğer açık işler:** 25 kt hız tavanı, LQR seçilmemesi, `loop_structure` marj kapsamı, `__version__` sabitleri (`0.1.0`), bağımlılık üst sınırı/lock ve action SHA pinleri, README sürüm kapanışı; ayrıntı `docs/w12_6_duzeltme_raporu.md`.
