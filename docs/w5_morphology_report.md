# W5 — 3B Morfoloji Stüdyosu ve Tanım Birikimi (v0.11.0)

Tarih: 2026-12-21 · Sürüm: 0.11.0 · Kapsam: tanım birikimi (`orchestrator/run0.py`),
morfoloji boru hattı (`airframe/morphology.py`), zincir 7 ve tek sayfalık vitrin
(`timelapse/showcase.py` → `artifacts/preview_w5/index.html`).

## 1. Özet

| Teslim | Ne yapar | Kanıt |
|--------|----------|-------|
| **Tanım birikimi** (`orchestrator/run0.py`) | Her koşum kökü `aircraft_def.json` + `autopilot_def.json` izi yazar; `evolve_generation` sonraki turu bu ize dayandırır | Zincir 7: gen2–gen4 açıklık/alan **14.0 m / 29.60 m²**'de kalır (zincir 6'da gen3–4 tabana düşüyordu); 2 yeni test |
| **Morfoloji boru hattı** (`airframe/morphology.py`) | AeroSandbox VLM (480 panel, trim, ΔCp, akış çizgileri) + NeuralFoil + Powell planform + Nelder-Mead airfoil turları; 997 düğüm / 890 dörtgen sabit topolojili 3B ağ | 5 nesil sidecar (`artifacts/w5_morph/morph_g000..g004.json`, şema `w5_morphology/1`, SHA-256); 7 test |
| **Zincir 7** (`run-gens --n 5 --count 20 --seed 43 --root artifacts/w5_chain`) | 5 nesil, 423,33 sn, 0 hata; şampiyon gen_002 (skor 0,4250) | `artifacts/w5_chain/artifacts/gen{0..4}_run`; snapshot manifestleri 4 dosya (değişmedi) |
| **3B Morfoloji Stüdyosu vitrini** (`timelapse/showcase.py`) | A9 oynatıcının 4 paneli + tam genişlik W5 bölümü: 3B görüntüleyici (Yüzey / Basınç ΔCp / Akış / Tel kafes), planform, airfoil, L/D, J eğrileri, aero tablosu | `artifacts/preview_w5/index.html` (610 KB); headless Edge görsel doğrulaması + JS hatasız DOM testi; 9 test |

**Vitrin:** `artifacts/preview_w5/index.html` — açıp 5. bölümde nesil çiplerine/oynat'a basın;
fareyle sürükleyip döndürün, tekerlekle yakınlaştırın.

## 2. Tanım birikimi (run0.py)

**Tasarım.** `run_generation` run dizinine iki iz dosyası yazar: `aircraft_def.json` ve
`autopilot_def.json`. İzler snapshot paketinin (`gen_NNN/`) **dışındadır**; `snapshot_manifest.json`
4 dosyalık (`aircraft_mesh`, `autopilot_graph`, `champion_flight`, `metrics`) kuralını korur,
paket özeti değişmez. `evolve_generation` tabanı `source.parent`'taki (şampiyon paketin koşum
kökü) izden okur: `_load_source_aircraft_def` / `_load_source_autopilot_def`. İz yoksa (eski
paketler) davranış eskisi gibidir (`example()` / `DEFAULT`) ve `evolution_base.source` bunu
açıkça raporlar. Bozuk iz sessizce yutulmaz: `ValueError` → `RuntimeError` (CLI hata kodu).
`evolution_diff.json` ve özet `evolution_base` bloğu taşır (`aircraft_id_before`, `geometry_before`,
iz yolları).

**Zincir 6 vs zincir 7 (aynı tohum 43, 5 nesil × 20 senaryo):**

| Nesil | Zincir 6 açıklık / alan | Zincir 7 açıklık / alan | Zincir 7 tabanı | `fw_throttle_kp` |
|-------|-------------------------|-------------------------|-----------------|------------------|
| gen_000 | 9.96 m / 27.87 m² | 9.96 m / 27.87 m² | — (taban) | 0.40 |
| gen_001 | 14.00 m / 29.64 m² | 14.00 m / 29.64 m² | gen0 izi | 0.44 |
| gen_002 | 14.00 m / 29.64 m² | 14.00 m / 29.60 m² | gen1 izi | 0.484 |
| gen_003 | 9.96 m / 27.87 m² | 14.00 m / 29.60 m² | gen2 izi | 0.50336 |
| gen_004 | 9.96 m / 27.87 m² | 14.00 m / 29.60 m² | gen2 izi (şampiyon) | 0.50551 |

Zincir 6'da her tur `example()` tabanından türediği için gen_001 ve gen_002 aynı geometriye
sahipti; gen_003–004 tabana geri düşüyordu (birikim yok). Zincir 7'de geometri gen_001'de
9.96 → 14.0 m'ye (limit kutusunun üst sınırı) ve alan 27.87 → 29.64 m²'ye çıkar, gen_002'de alan
29.60 m²'ye ince ayar yapar ve **sonraki nesillerde korunur**; kazançlar her turda birikir.
gen_003 ve gen_004 şampiyon kuralı gereği gen_002 tanımından türetildi (`fate` sayımları:
gen1 9 uygulandı/3 atlandı, gen2 5/2, gen3 3/2, gen4 3/2).

**Testler:** `test_second_evolution_accumulates_definition_and_gains` (1. tur izleri, manifest
dosya kümesinin değişmediği, 2. turun `actions_total == 0` ile tanım/kazançları koruduğu,
`evolution_base` yolları) ve `test_corrupt_source_aircraft_def_trace_fails_loudly`.

## 3. Zincir 7 sonuçları

`python -m orchestrator.cli run-gens --n 5 --count 20 --seed 43 --root artifacts/w5_chain`
(423,33 sn; bütçe 30 dk):

| Nesil (tohum) | Aksiyon (uyg./atla.) | Tam başarı | max G p99 | Bileşik skor | Süre | Şampiyon |
|---------------|----------------------|-----------|-----------|--------------|------|----------|
| gen_000 (43) | — (taban) | %35,00 | 4,021 | 0,2375 | 86,8 sn | gen_000 |
| gen_001 (44) | 9 / 3 | %80,00 | 5,442 | 0,3750 | 157,3 sn | gen_001 (değişti) |
| gen_002 (45) | 5 / 2 | **%90,00** | 6,085 | **0,4250** | 54,9 sn | gen_002 (değişti) |
| gen_003 (46) | 3 / 2 | %90,00 | 5,244 | 0,4250 | 60,5 sn | gen_002 korundu (tekrar-sarma) |
| gen_004 (47) | 3 / 2 | %80,00 | 5,995 | 0,4000 | 50,6 sn | gen_002 korundu |

Sonuç: **plateau** (gen_002 → gen_004 net iyileşme 0,0000 pp < 0,05 pp eşiği) → zincir durdu;
şampiyon gen_002 (skor 0,4250). Evrilmiş nesillerde kaza %0 (crash 0/80). Bu zincirde
aynı-tohum aksiyonsuz taban koşusu **tekrarlanmadı**; W4'teki aksiyonsuz tabanla (%32,5)
karşılaştırma burada kanıt olarak kullanılmaz.

## 4. Morfoloji boru hattı (`airframe/morphology.py`)

- **Genler (morfoloji):** kamber `m`, kamber konumu `p`, kalınlık `t` (NACA 4-haneli, kapalı firar
  kenarı); `taper` λ, uç burulma (negatif = uç aşağı/washout); dihedral sabit 2.0°.
  Kutular: m ∈ [0, 0.06], p ∈ [0.25, 0.55], t ∈ [0.08, 0.14]; λ ∈ [0.35, 1.0], burulma [−3.5°, 0°].
- **Yerleşim:** `c_root = 2S/(b(1+λ))`, `c_tip = λ·c_root`, MAC ve `y_MAC` kapalı form; kök LE
  `0.34·L`; dihedral 2°; yatay kuyruk alanı normalize kuyruk hacmi oranından
  `S_h = 0.26·S·(V_H/0.72)`, uç TE `0.985·L`; dikey kuyruk F-16 oranlarında. Gövde/kanopi/lüle
  **sabit şablon** (F-16 referans oranları, 15.03 m).
- **Yoğun ağ:** 997 düğüm / 890 dörtgen; parçalar: kanat (9 açıklık durağı × 25 halka, iki yan +
  uç kapakları), yatay kuyruk (5 × 17), dikey kuyruk (4 × 17), gövde (17 süper-elips halka × 14),
  kanopi (6 × 7), lüle. Bölgeler: `wing, wing_cs, wing_tip, hstab, hstab_cs, hstab_tip, fin,
  fin_cs, fin_tip, fuselage, canopy, nozzle`. **Topoloji her nesilde aynıdır** (HTML'de düğüm
  enterpolasyonlu 3B morf).
- **VLM (tam uçak):** kanat + yatay kuyruk (aynalı) + dikey kuyruk; 12 açıklık × 8 kiriş × 5 yüzey
  = **480 panel**; V = 100 m/s; trim hedefi CL = 0.35 (1.5° ve 6.5° sekant + düzeltme adımı;
  hedefe sapma ≤ ~0.001). `ΔCp = F_n/(q·A)` panel yükü (üst yüzey +); 8 tohumlu 44 adımlı VLM
  akış çizgileri.
- **NeuralFoil (profil):** 65 hücum açısı (−4°..12°), CL = 0.35'te doğrusal enterpolasyon;
  Re = 8×10⁶, M = 0.30, n_crit = 9.0; L/D, CD, α, `analysis_confidence` döner.
- **Turlar:** gen 0 = taban genler (NACA 0012, dikdörtgen λ=1.0, burulma 0). Her sonraki nesil:
  (1) **airfoil turu** — Nelder-Mead, en çok 24 iterasyon, başlangıç simpleks adımı
  (0.004, 0.04, 0.006), amaç NeuralFoil L/D maksimumu; (2) **planform turu** — Powell, 2 iterasyon,
  kanat-yalnız VLM (8×5) trim CDi'si + μ·eğilme indeksi, `J = CDi_wing + μ·bend`, μ = 0.0013;
  **tur başına güven kutusu** ±0.10 taper, ±1.2° burulma (küresel kutuyla kesişim) → morfoloji
  nesil nesil birikir. Tüm değerlendirmeler iz olarak sidecar'a yazılır.
- **Sidecar (`morph_gNNN.json`, şema `w5_morphology/1`):** `genes`, `geometry` (sözleşme özeti +
  yerleşim), `aero` (VLM, airfoil, planform), `optimization` (kümülatif turlar + izler), `mesh`
  (düğüm/dörtgen/bölge/ΔCp), `streamlines`, `provenance`, kanonik `sha256`.

**Komut:**
`python -m airframe.morphology --from-run artifacts\w5_chain\artifacts\gen0_run … gen4_run --out-dir artifacts\w5_morph`

## 5. Morfoloji serisi (zincir 7'nin gerçek geometrisiyle)

| Gen | Açıklık m | Alan m² | AR | λ | Burulma° | Profil | m | p | t | L/D af | CD af | α af° | güven | CDi VLM | Cm | α trim° | L/D top | J planform | ΔJ |
|-----|-----------|---------|----|----|----------|--------|------|------|--------|--------|--------|-------|-------|---------|--------|---------|---------|------------|-----|
| 0 | 9.96 | 27.87 | 3.56 | 1.000 | 0.00 | NACA 0012 | 0.0000 | 0.400 | 0.1200 | 62.80 | 0.00557 | 3.18 | 0.961 | 0.01036 | −0.0661 | 5.35 | 22.00 | 0.011662 | — |
| 1 | 14.00 | 29.64 | 6.61 | 0.900 | −1.20 | NACA 1208 | 0.0143 | 0.250 | 0.0800 | 78.43 | 0.00446 | 1.74 | 0.947 | 0.00554 | −0.0919 | 3.81 | 35.07 | 0.006906 | −40.8% |
| 2 | 14.00 | 29.60 | 6.62 | 0.801 | −2.40 | NACA 1308 | 0.0141 | 0.264 | 0.0800 | 78.60 | 0.00445 | 1.75 | 0.947 | 0.00562 | −0.0966 | 4.20 | 34.82 | 0.006694 | −42.6% |
| 3 | 14.00 | 29.60 | 6.62 | 0.701 | −3.34 | NACA 1308 | 0.0141 | 0.264 | 0.0800 | 78.60 | 0.00445 | 1.75 | 0.947 | 0.00579 | −0.0998 | 4.49 | 34.23 | 0.006615 | −43.3% |
| 4 | 14.00 | 29.60 | 6.62 | 0.601 | −2.70 | NACA 1308 | 0.0141 | 0.264 | 0.0800 | 78.60 | 0.00445 | 1.75 | 0.947 | 0.00574 | −0.1000 | 4.23 | 34.40 | 0.006588 | −43.5% |

**Optimizasyon turları (nesil başına):**

| Gen | Airfoil değ. / iter. | L/D önce → sonra | Planform değ. / iter. | J önce → sonra | λ önce → sonra | Burulma önce → sonra |
|-----|----------------------|------------------|-----------------------|----------------|----------------|----------------------|
| 1 | 43 / 24 | 62.804 → 78.434 | 92 / 2 | 0.007230 → 0.006906 | 1.000 → 0.9005 | 0.00° → −1.199° |
| 2 | 44 / 24 | 78.434 → 78.603 | 95 / 2 | 0.006901 → 0.006694 | 0.9005 → 0.8011 | −1.199° → −2.399° |
| 3 | 46 / 24 | 78.603 → 78.603 | 75 / 2 | 0.006694 → 0.006615 | 0.8011 → 0.7012 | −2.399° → −3.343° |
| 4 | 46 / 24 | 78.603 → 78.603 | 81 / 2 | 0.006615 → 0.006588 | 0.7012 → 0.6013 | −3.343° → −2.696° |

Toplam: **180 NeuralFoil** ve **344 planform** değerlendirmesi (her nokta sidecar izinde).

**Okuma (dürüst):**

- **Airfoil:** gen_001'de NACA 0012 → NACA 1208 (t alt sınıra 0.08'e indi, m 0.0143, p alt sınıra
  0.25): L/D **62.80 → 78.43 (+%24.9)**. gen_002'de küçük bir düzeltme (78.60, +%0.2); gen_003 ve
  gen_004'te airfoil L/D **değişmedi** (kutu içi en iyi nokta; 24 iterasyonluk tur bütçesi yine de
  harcandı — 46'şar değerlendirme). Yani airfoil morfolojisi 2 turda yakınsadı; stüdyoda NACA 0012
  ile NACA 1308 arasındaki şekil farkı (kamber + alt sınıra inen kalınlık) açıkça görünür.
- **Planform:** λ her turda güven adımının sınırına yakın düştü: **1.000 → 0.900 → 0.801 → 0.701 →
  0.601**; uç burulma −3.343°'ye kadar indi, sonra Powell −2.696°'ye çekti. J = CDi_wing + μ·bend
  (μ = 0.0013) 0.011662 → 0.006588 (**−%43.5**). Bu düşüşün büyük kısmı gen_000→gen_001'deki
  **açıklık/alan değişimidir** (AR 3.56 → 6.61). Aynı geometride (14.0 m / 29.60 m², gen_001→gen_004)
  kanat-yalnız J 0.006906 → 0.006588 (**−%4.6**): CDi_wing 0.005670 → 0.005534, eğilme indeksi
  0.9508 → 0.8109. Yani gen_002–004'teki morfoloji değişimi (λ 0.90 → 0.60, burulma) tamamen
  genlerden gelir ve stüdyoda 3B olarak izlenir.
- **Tam uçak VLM:** CDi 0.01036 → 0.00554 → 0.00562 → 0.00579 → 0.00574; L/D toplam (CL/(CDi+CD_af))
  22.00 → 35.07 → 34.82 → 34.23 → 34.40 (**+%56.4** gen0→gen4; **−%1.9** gen1→gen4). Kanat-yalnız
  planform hedefi ve airfoil L/D iyileşirken tam uçak trim CDi'si gen_001'den sonra hafif arttı
  (α_trim 3.81° → 4.23°; sabit kuyrukla daha fazla burulmuş/inceltilmiş kanadın trim etkileşimi).
  Planform turu kuyruk etkileşimini içermez — bu bir model sınırıdır ve veride gizlenmemiştir.
- **ΔCp aralığı** (480 panel): gen0 0.000–1.749; gen1 0.000–1.133; gen2 0.000–1.211; gen3
  0.000–1.341; gen4 0.000–1.078. ΔCp tek yönlü (≥ 0) bir panel yüküdür.

## 6. Vitrin: 3B Morfoloji Stüdyosu (`artifacts/preview_w5/index.html`)

`python -m timelapse.showcase --from-run artifacts\w5_chain\artifacts\gen0_run … gen4_run --morph-dir artifacts\w5_morph --out artifacts\preview_w5`

- A9 oynatıcının 4 paneli korunur (veri aynı `evo-data`); eski 2B tel kafes paneli CSS ile
  gizlenir; W5 bölümü ve 2. panel (otopilot mimarisi) tam genişliktir. Alt nesil kaydırıcısı
  W5 stüdyosuyla iki yönlü senkrondur (generation numarasıyla eşlenir).
- **3B görüntüleyici** (Canvas2D, painter sıralı, perspektif, Lambert + parlaklık, dünya ışığı):
  - **Yüzey:** bölge renkleri (gövde, kanopi, lüle, kanat, flaperon, kanat ucu, yatay kuyruk,
    elevatör, dikey kuyruk, rudder) + panel dikiş çizgileri.
  - **Basınç ΔCp:** taşıyıcı yüzey dörtgenleri VLM panel yüküyle ısı skalasında; gövde/kanopi/lüle
    renksiz; lejantta ölçek ve "ΔCp = F_n/(q·A) — yüzey basıncı değil, üst/alt yüzey aynı paneli
    paylaşır" notu.
  - **Akış:** ΔCp renkli yüzey + animasyonlu VLM akış çizgileri (8 çizgi, 44 nokta; baş kayan
    parlamalar; yön tohumdan sahaya).
  - **Tel kafes:** tüm dörtgen kenarları bölge renginde, derinlik solgusuyla (x-ray mühendislik
    görünümü).
  - **Denetimler:** sürükle = yörünge (orbit), tekerlek = zoom (9–75 m), Shift+sürükle veya sağ
    tuş = kaydır, çift tık = sıfırla; ön ayarlar: Üst çapraz (212°, 23°), Ön çapraz, Yan, Üst
    (0°, 88°); "Önceki nesil hayaleti" (düğüm enterpolasyonu değil, tel kafes overlay), "Yavaş
    döndür"; 5 gen çipi, ◀ ▶, **Morf oynat** (0.75 sn düğüm-enterpolasyonlu morph + 0.85 sn
    bekleme; ΔCp de değerler arasında enterpole edilir).
  - **HUD:** seçili nesil, profil, λ, burulma, açıklık, alan, mod; morph sırasında "Gen a → Gen b
    (%t)".
- **Yan panel:** gen başlığı + kaynak koşum dizini; genler (m, p, t, λ, burulma, dihedral);
  geometri (açıklık, alan, AR, süpürme, kök/uç kord, MAC, yatay kuyruk); aero (CL, CDi VLM,
  L/D toplam, Cm, α trim, panel sayısı, L/D profil, CD, α profil, güven, ΔCp aralığı, J); bu
  neslin optimizasyon turu (yöntem, önce → sonra, değerlendirme/iterasyon); gen 0'a göre değişim
  (yeşil iyi / kırmızı kötü oklu yüzdeler).
- **a · Planform evrimi:** üstten, gerçek ölçek (5 m ölçek çubuğu), tüm nesillerin kanat
  izdüşümleri + seçili neslin dolgusu, uç kirişi, MAC kirişi, referans CG, yatay kuyruk; gen 0
  (dikdörtgen, 9.96 m) ile gen 1–4 (14.0 m, λ 0.90 → 0.60) arasındaki fark açıkça görülür.
- **b · Airfoil kesiti evrimi:** NACA 4-haneli halkalar eşit kordda üst üste; seçili profil
  dolgulu + kamber çizgisi + en kalın kesit ölçüsü (t); dikey eksen ×2.4 büyütme (belirtilir).
  NACA 0012 → NACA 1208/1308 şekil değişimi görünür.
- **c · Airfoil L/D eğrisi:** 180 değerlendirme; ham iz (açık mavi noktalar) + o ana kadarki en
  iyi (sarı basamak); nesil sınırları kesikli çizgi, ortada nesil etiketi; tur sonu değerleri
  (62.80 → 78.43 → 78.60 → 78.60 → 78.60; +%25.2). Her nesil önceki en iyiden başlar.
- **d · Planform J eğrisi:** 344 değerlendirme; J (sarı) ve CDi_wing (kesikli mavi); tur sonu
  J'leri (0.01166 → 0.00691 → 0.00669 → 0.00662 → 0.00659; −%43.5). Notta gen0→gen1 düşüşünün
  büyük kısmının açıklık/AR değişimi olduğu veriden hesaplanarak yazılır.
- **e · Tablo:** 19 sütun (profil, açıklık, alan, AR, λ, burulma, m, t, CL, CDi, L/D top, Δ L/D,
  α trim, L/D af, güven, J, Δ J, değerlendirme sayıları); satıra tıkla → nesil seçilir.
- **Yöntem ve dürüst sınırlar** açılır paneli: gövde şablonu, VLM kapsamı, ΔCp tanımı,
  NeuralFoil koşulları, optimizasyon kutuları, zincir geometrisi, akış çizgileri, sidecar şeması.

**Doğrulama (headless Edge, `--headless=new --screenshot`):** gen0 Yüzey, gen1 Yüzey + gen0
hayaleti, gen3 Basınç ΔCp, gen4 Akış, gen4 Tel kafes, gen0→gen4 morph %57 ara kare, gen1 Üst
görünüm, gen1 Ön çapraz + ΔCp, gen2 ΔCp (940 px dar yerleşim; tek sütun), eski paneller (2–4)
W5 ile birlikte. Ek olarak `--dump-dom` ile script hatası yakalama: mod/görünüm/nesil
değişimlerinin tümü çağrıldı, `window.__errs == []`, `W5Studio.state() == {cur: 4, gen: 4,
mode: "surface", …}`, 5 tablo satırı + 5 çip DOM'da. `node --check` JS sözdizimi temiz.
Sorun çıkan ve düzeltilen iki şey: (1) eğri toplamları kümülatif turları her nesilde yeniden
sayıyordu (447/889 → 180/344), (2) `requestAnimationFrame` zaman damgası ile `performance.now()`
farklı saatler olduğunda morph yüzdesi taşabiliyordu → tek `clockNow()` + [0, 1] kırpma.

**Boyut:** `index.html` 610 KB (A9 verisi ~215 KB + morf verisi 376 KB + JS/CSS ~70 KB).
Harici bağımlılık yoktur (Mermaid CDN yalnız eski 2. panel için, offline'da `<pre>` yedeği).

## 7. Dürüst sınırlar

1. **Gövde/kanopi/lüle sabit şablondur** (F-16 referans çizim oranları, 15.03 m); evrilmez ve
   VLM'e girmez. 3B görünümdeki gövde şekli estetik/bağlam içindir, aerodinamik hesap değildir.
2. **ΔCp bir VLM panel yüküdür** (`F_n/(q·A)`), yüzey basınç dağılımı değildir. VLM tek yüzeyli
   taşıma modelidir: yoğun ağın üst ve alt yüzey dörtgenleri en yakın panelin yükünü paylaşır;
   yüklü (≥ 0) değerlerdir; gövde/kanopi/lülede tanımlı değildir.
3. **NeuralFoil** ampirik bir profil tahmincisidir (Re 8×10⁶, M 0.30, n_crit 9.0, CL 0.35);
   uçuş testi ya da yüksek doğruluklu RANS değildir. Toplam L/D = CL/(CDi_VLM + CD_af) yaklaşık
   bir birleştirmedir; VLM sürüklemesi indüklenmiş sürüklemeyi içerir, gövde sürüklemesi içermez.
4. **Planform turu kanat-yalnızdır** (8×5 VLM, kuyruk yok). Tam uçak trim CDi'si gen_001'den
   sonra artabilir; nihai tam-uçak L/D eğrisi bunu gösterir (34.40 vs 35.07).
5. **Morfoloji genleri uçuş dinamiğine geri beslenmez:** JSBSim uçuşları sözleşme geometrisi
   (açıklık, alan, süpürme) ile koşar; W5 morfoloji katmanı bu geometriyi gerçek VLM/NeuralFoil
   ile ayrıntılandırır ve kendi genlerini (profil, λ, burulma) evrimleştirir. İki katman aynı
   zincir geometrisini paylaşır; morfoloji skoru uçuş skorunu etkilemez.
6. **Güven adımı bir tercihtir:** ±0.10 λ / ±1.2° tur başına, μ = 0.0013. Farklı seçimler farklı
   yörünge verir; gen_001'de λ 0.9005 ve burulma −1.199° güven kutusu sınırına yakındır (küresel
   kutu değil, tur kutusu bağlayıcıdır).
7. **Zincir 7 tek tohumla (43) koşuldu**; aynı-tohum aksiyonsuz taban W5'te tekrarlanmadı.
   Gen_002 → gen_004 arasında başarı %90 → %90 → %80 dalgalanır (farklı senaryo tohumları) ve
   plateau kuralı durur. Geometri 14.0 m limit kutusunun üst sınırdır.
8. **Airfoil turu gen_003–004'te iyileşme üretmedi** (aynı noktada kaldı); bu turlar yine de
   bütçe (46 değerlendirme) harcar ve izde görünür.

## 8. Testler, sözleşmeler, sürüm

- Test paketi: **297 test yeşil** (önceki 281 + `tests/test_morphology.py` 7 + `tests/test_showcase.py` 9).
  `test_morphology.py`: NACA halkası/LE/TE, gen doğrulaması, yerleşim ölçekleri, sabit topoloji +
  uç kapağı kapanması, eğilme indeksi kapalı form, sentetik koşum kökünden tanım toplama; gerçek
  AeroSandbox entegrasyonu (`importorskip`) 2 nesillik kısa seri (VLM trim CL≈0.35, 480 panel,
  ΔCp taşıyıcı/taşıyıcı-olmayan ayrımı, gen1 genlerinin iyileşmesi, sidecar SHA).
  `test_showcase.py`: sidecar yükleme/doğrulama (sha, şema, sayaç, tip, eksik dosya), topoloji
  koruması, enjeksiyon noktaları + `</script>` kaçışı, varlıkların harici bağımlılık içermemesi
  ve dürüstlük notları, sentetik uçtan uca kurucu, uyuşmazlık/bozuk sidecar hataları, CLI `main`.
- `ruff check .` temiz (satır sınırı 100).
- **Sözleşme değişikliği yoktur** (`contracts/` dokunulmadı; `flight_summary`, `metrics`,
  `snapshot_manifest` şemaları aynı). Yeni dosyalar: `airframe/morphology.py`,
  `timelapse/showcase.py`, `timelapse/showcase_assets.py`, `tests/test_morphology.py`,
  `tests/test_showcase.py`, `docs/w5_morphology_report.md`.
- Değişen: `orchestrator/run0.py` (iz yazımı + `evolution_base`), `tests/test_evolve_generation.py`
  (+2 test), `timelapse/README.md`, `README.md`, `CHANGELOG.md`, `plan.md`, `pyproject.toml`,
  `CITATION.cff` (0.11.0).
- Büyük çıktılar gitignored `artifacts/` altındadır: `artifacts/w5_chain/` (zincir 7 kökü),
  `artifacts/w5_morph/` (sidecar'lar), `artifacts/preview_w5/index.html` (vitrin); zincir 6
  (`artifacts/gen{0..4}_run/`) değiştirilmedi.
