# W8 - 30 Epokluk Evrim Koşusu: Bağımsız Analiz (2026-12-22)

> **W9 düzeltme durumu (2026-12-22):** Bu analizdeki 10 mantık hatası 5 ajanla (B1–B5, `b4a93c6`) kapatıldı;
> ilk W9 koşusunun ortaya çıkardığı iki kök neden (760 sn sabit görev sonu + camber morf adımı) düzeltildi
> (`c6c88f5`) ve 30 epokluk W9b koşusu yapıldı (`artifacts/w9b_chain`): 30/30 benzersiz tanım, 1 promosyon
> (gen_002 %75→%90 full, eşleştirilmiş 0,5063→0,5617), gradyan kanat bacağı 6 kez canlı, morf genleri
> şampiyonda. Kapanış tablosu ve dürüst sınırlar: **`docs/w9_evolution_report.md`**. Aşağıdaki metin
> W8 anının tarihsel kaydıdır.

Kaynak: `artifacts/w8_chain/` (30 epok, `run_generations_report.json`, `epoch_times.json`, her `genN_run/` altında `aircraft_def.json`, `autopilot_def.json`, `profile.json`, `evolution_diff.json`, `gen_NNN/metrics.json`, `flight_summaries.json`, `aircraft_mesh.json`) + kod (`orchestrator/run0.py`, `orchestrator/multigen.py`, `orchestrator/selection.py`, `metrics/strategy.py`, `px4_twin/evolve.py`, `runner_jsbsim/flight.py`, `runner_jsbsim/runner.py`, `airframe/xml_export.py`, `airframe/optimizer.py`, `airframe/morphology.py`).

## 1. Yönetici özeti

- 30/30 epok tamamlandı, 0 hata, 22,4 dk, ortalama 44,4 sn/epok. Şampiyon **gen_014** (skor 0,5515; %95 tam başarı; max G p99 3,240); taban **gen_000** (0,5443; %90; 3,205). Tek `promoted` gen_014.
- **30 koşum = yalnız 5 benzersiz tanım:** gen_000 (taban), gen_001 (aday A), **gen_002–gen_014 aynı aday B (13 kez)**, gen_015 (aday C1), **gen_016–gen_029 aynı aday C2 (14 kez)**. 26 tur aynı tanımın farklı seed havuzuyla tekrarıdır.
- **Evrim kazancı kanıtlanmadı:** Aday B'nin 13 seed koşusunun skor ortalaması **0,4886 ± 0,0319** (aralık 0,4460–0,5515); gen_014 bu dağılımın **+1,98σ** üstünde (seed 57 şansı). Aday C2: ort 0,5040 ± 0,0302, hiçbiri 0,5515'i geçemedi. Taban gen_000 yalnız bir kez (seed 43) değerlendirildi. Şampiyon değişimi "aynı adayın 13 denemede bir kez yüksek çekmesi" (winner's curse) ile açıklanır.
- **Morfoloji hiç değişmedi:** 30 nesilde `aircraft_def` geometrisi birebir aynı (9,96 m / 27,87 m² / sweep 40° / taper 1,0 / twist 0°); `aircraft_mesh` noktaları gen_000 = gen_029 (28 nokta / 38 kenar). `airframe_changed_fields: []`, `gradient_wall_s` tüm nesillerde yok. Değişen tek şey 3 twin kazancı (`fw_roll_head_kp` 1,0→1,21; `fw_roll_rate_kp` 1,0→1,1378; `fw_throttle_kp` 0,4→0,4363 — yalnız şampiyon gen_014'te 1,10 / 1,0667 / 0,4178) ve YAKLAŞMA fazı hızı (180 → 173,4 kt).
- **JSBSim/AeroSandbox yeteneklerinin tamamı kullanılmadı:** Tier-1 uçuşu stok `f16` + `reset00` ile koşuyor (`flight.py`: `FGFDMExec(None); load_model("f16"); load_ic("reset00", True)`); `export_f16_variant` (parametrik XML, VLM aero scaling, motor yaması, kütle/CG, iniş takımı) ve AeroSandbox VLM/NeuralFoil Tier-1 uçuşunda **devrede değil**; W5 morfoloji genleri (kamber/kalınlık/taper/burulma) `run-gens` döngüsüne bağlı değil; Tier-2 PX4 SITL döngüde yok.

## 2. 30 epok gerçekte ne yaptı?

| Tanım (parmak izi) | Genler | Açıklama | Sonuç |
|---|---|---|---|
| Taban | gen_000 | `AircraftDefinition.example()` + `DEFAULT_AUTOPILOT_DEF`, twin-real | şampiyon (0,5443) |
| Aday A | gen_001 | ağırlıklar 0,9/0,6/0,6/0,4 → `fw_roll_head_kp` 1,0→1,09, `fw_roll_rate_kp` 1,0→1,06, `fw_throttle_kp` 0,4→0,416, YAKLAŞMA 180→177 kt | held (0,5129) |
| Aday B | gen_002–gen_014 (13 kez) | ağırlıklar boost ×2 sonrası 1,0/0,667/0,667/0,444 → kazançlar +%10 / +%6,67 / +%4,44, YAKLAŞMA 176,7 kt; **her tur birebir aynı tanım** | 12 × held, gen_014 promoted (0,5515, seed 57) |
| Aday C1 | gen_015 | gen_014'ten boost ×1 (tablo ağırlıkları 0,9/0,6/0,6/0,4) → 1,199 / 1,1307 / 0,4345, YAKLAŞMA 173,7 | held (0,4044) |
| Aday C2 | gen_016–gen_029 (14 kez) | gen_014'ten boost ×2 → 1,21 / 1,1378 / 0,4363, YAKLAŞMA 173,4; **her tur birebir aynı tanım** | 14 × held (en iyi gen_027 0,5463) |

RCA her turda neredeyse aynı: kaynak şampiyonun RCA'sı ağırlıkla `phys=[shear_energy_mgmt]`, `ctrl=[lateral_energy_mgmt]` → önerilen 5 aksiyon: `wing.structural_margin` (her tur `skipped`), `heading_pid.kp`, `roll_pid.kp`, `profile.approach_speed`, `throttle_pid.kp` (4'ü uygulandı). 30 neslin 600 uçuşunda 12 RCA kuralından yalnız 6'sı tetiklendi: `shear_energy_mgmt`, `lateral_energy_mgmt`, `approach_energy_excess`, `flare_speed_law`, `wind_shear_energy_mgmt`, `heavy_shear_crash`.

## 3. Morfoloji neden aynı kaldı? (4 katman)

1. **Aksiyon tetiklenmesi:** `apply_actions` (airframe) `wing.structural_margin`'i skipped sayıyor (sözleşme alanı değil). `wing.area` yalnız `tailstrike_high_weight` / `wind_shear_energy_mgmt` RCA'larında öneriliyor; kaynak şampiyonda (gen_000, gen_014) bu RCA'lar yok → hiç önerilmedi.
2. **Gradyan bacağı:** `run0.evolve_generation` AeroSandbox `optimize_wing` bacağını yalnız `_has_wing_target(actions)` → `wing.area` varsa çağırıyor. W8'de hiç çağrılmadı (`gradient_wall_s` yok, `airframe_changed_fields: []`). Yani AeroSandbox 30 epokta hiç kullanılmadı.
3. **Tier-1 uçuşuna kopukluk (kök neden):** `run0.run_generation` → `Tier1Runner.run`/`run_flight` yalnız `autopilot_def` + `options` alır; `aircraft_def` yalnız JSON/snapshot/mesh'e yazılır. `runner_jsbsim/flight.py` `aircraft_xml_path`'i hiç kullanmaz (0 geçiş); her koşuda `FGFDMExec(None)`, `load_model("f16")`, `load_ic("reset00", True)` — paket-içi stok F-16. `airframe/xml_export.export_f16_variant` (geometri/mass-CG/gear height + VLM aero scaling + motor yaması) yalnız testlerde/W4–W5 raporlarında; Tier-1 uçağında yüklenmiyor. Sonuç: `wing.area`/optimize_wing çalışsa bile uçuş metrikleri değişmezdi (yalnız JSON + mesh + timelapse görseli).
4. **W5 morfoloji genleri:** kamber/kalınlık/taper/burulma `airframe/morphology.py`'deki ayrı `evolve_morphology_series` hattında; `orchestrator/` içinde "morph" referansı yok (0). `aircraft_def` şemasında bu genler yok; mesh `aircraft_def` geometrisinden üretiliyor → 30 nesilde 28 nokta/38 kenar poligonu, 9,96 m / 27,87 m², taper 1,0, twist 0° sabit.

## 4. JSBSim / AeroSandbox yetenek envanteri

| Yetenek | W8'de kullanıldı mı? | Kanıt / not |
|---|---|---|
| `FGFDMExec(None)` + `load_model("f16")` + `load_ic("reset00")` + 120 Hz | ✅ | `flight.py:1085-1106`; stok paket F-16 |
| Stok f16 aero tabloları (41 fonksiyon), stok F100 motor XML, stok ground reactions | ✅ (stok) | Paket modeli aynen; tanıma göre ölçekleme yok |
| `fcs/aileron|elevator|rudder|throttle|speedbrake|steer-cmd-norm`, `gear/gear-cmd-norm`, `fcs/brake-cmd` (6+2 kanal) | ✅ | `flight.py:865-964`; JSBSim FCS'i devre dışı, komutlar doğrudan yazılıyor |
| `atmosphere/wind-north|east-fps` (sabit rüzgâr + 7 sn sinüs gust + yükseklikle shear ölçeği) | ✅ (manuel) | `flight.py:1499-1504`; JSBSim'in türbülans/gust/atmosfer modelleri kullanılmıyor |
| Kütle: yakıt tankları (`propulsion/tank[0..3]/contents-lbs`) + `set-running` + özel `ENGINE_SPOOL_TAU_S=1.8` | ✅ (kısmi) | `_setup_fdm`; motor arızası özel 1. derece sönümle, JSBSim motor yaması değil |
| **Parametrik JSBSim XML (`export_f16_variant`):** `<metrics>`, `<mass_balance>`, `<ground_reactions>` gear height, VLM aero scaling (`_patch_aero_scaling`: LIFT α ekseni CLα oranı, CDDh polar ΔCD0/Δk), motor yaması (thrust/TSFC/BPR), reset payload | ❌ | Yalnız `airframe/xml_export.py` + testler; Tier-1 uçuşunda `aircraft_xml_path` bilgi amaçlı (0 kullanım) |
| **AeroSandbox VLM + NeuralFoil** (`analyze_wing`, `airframe/morphology.py`) | ❌ (W8'de) | Yalnız `airframe/optimizer.py`, `xml_export` aero scaling ve W5 morph hattı; W8'de gradient leg hiç çalışmadı (`grad=-` tüm nesiller) |
| W5 morfoloji genleri (kamber, kalınlık, taper, burulma) → uçuş dinamiği | ❌ | `aircraft_def`'te yok; run-gens'te morphology çağrısı yok |
| JSBSim'in kendi FCS'i (f16 fly-by-wire) | ❌ | Tasarım gereği PX4 ikizi (Python) + doğrudan yüzey komutları |
| JSBSim türbülans/gust/atmosfer modelleri, trim/hold | ❌ | Manuel rüzgâr/gust/shear |
| Tier-2 PX4 SITL köprüsü / toplu doğrulama | ❌ | `px4_sitl/` dosyaları var; `run-gens` döngüsünde yok |

## 5. İyileşmeler / kötüleşmeler (istatistik)

- Skor dökümü (ağırlıklar: başarı 1,0 · yarı 0,5 · G ters 0,3 · tailstrike ters 0,2; normalizatör 2,0):
  - gen_000: `(0,90·1,0 + 0,10·0,5 + 0,3·(−0,2046) + 0,2·1,0)/2 = 0,5443`
  - gen_014: `(0,95·1,0 + 0,05·0,5 + 0,3·(−0,2400) + 0,2·1,0)/2 = 0,5515` → **+0,0072** (relatif +%1,3)
  - gen_003 (%100): `(1,0 + 0 + 0,3·(−0,5861) + 0,2·1,0)/2 = 0,5121` → **held** (G cezası)
- Aynı aday B'nin 13 seed koşusu: skor **0,4886 ± 0,0319** (0,4460–0,5515), tam başarı %85–100, p99 3,184–3,943. gen_014 = ort + **1,98σ**.
- Aynı aday C2'nin 14 seed koşusu: skor **0,5040 ± 0,0302** (0,4125–0,5463), tam başarı %80–95, p99 3,245–4,008. Hiçbiri gen_014'ü geçemedi.
- Ölçüm gürültüsü (σ≈0,03) şampiyon farkından (0,0072) 4× büyük → **evrim kazancı bu koşuda gösterilemedi**.
- 600 uçuş toplamı: full 545, partial 46, failure 9; sebepler: `goaround_abort` 39, `shear_energy_unmanaged` 39, `no_touchdown_float` 7, `hard_landing` 5, `crash` 4; tailstrike 0.
- G p99 hiçbir nesilde ≤ 3,0 değil (3,18–4,01); en kötü gen_029 (4,008). W7'nin temiz demo setindeki 1,75–1,93 g ile karıştırılmamalı: bu havuz 0–40 kt rüzgâr × 5 arıza türü içeriyor.
- W7 öncesi zincirlerdeki "%35 → %80–90" sıçraması evrimden değil, gen_000'ın fallback ile koşulması + twin-real geçişiydi (W7'de düzeltildi). W8 adil tabanla başladığı için taban zaten %90.

## 6. Mantık hataları / tasarım kusurları

1. **Boost merdiveni etkisiz (`metrics/strategy.py::adapt_actions`):** boost>1 iken `base = current_action_weights` (önceki turun normalize edilmiş ağırlıkları) × boost; `peak > 1` olunca tüm ağırlıklar `1/peak` ile ölçekleniyor → **göreli ağırlıklar değişmiyor**. gen_001 (0,9/0,6/0,6/0,4) → gen_002'de (1,0/0,667/0,667/0,444) normalize olduktan sonra ×2, ×3, ×4 ve durgunluk sıfırlamaları hep aynı vektörü veriyor. Bu yüzden 28 tur aynı adımlarla tekrarlandı; "durgunlukta adım büyütme" hiç gerçekleşmedi.
2. **Deterministik aday + tekrar:** her held turda aynı şampiyondan aynı RCA → aynı 4 aksiyon → aynı yön → aynı adım → birebir aynı aday. Stokastik çeşitlilik, farklı aksiyon hedefi seçimi, adım ölçeği çeşitlemesi veya tekrar tespiti yok. 13–14 kez aynı aday koşuldu.
3. **Nesil başına farklı seed havuzu (`seed = base_seed + g`):** aday ile şampiyon hep farklı 20 senaryoluk havuzlarda ölçülüyor (ortak rastgele sayı yok). Aday B'nin 13 havuzdaki skor std'si 0,032 → seçim gürültü üzerinden. Ayrıca 20 senaryoda başarı adımları %5.
4. **`max_g_p99` aslında maksimum:** `metrics.engine._percentile`: `index = ceil(0.99·(n−1))`; n=20 → 19 → son eleman (max). Tek bir `sensor_noise`/hard-landing uçuşu tüm G bileşenini belirliyor; "p99" adı yanıltıcı.
5. **Seçim skoru G'yi başarı pahasına baskın kılabiliyor:** G cezası >3,0'da iki kat eğimli (4,0'da −1); 0,3 ağırlık / 2,0 normalizatör ile 0,38 G farkı ≈ 0,057 skor, 10 pp başarı farkı ≈ 0,075 skor. %100 başarılı gen_003 (p99 3,586 → 0,5121) şampiyon olamadı. Tailstrike 0 olduğu için 0,2'lik ters bileşen her skora sabit +0,1 ekliyor (ayırt edici değil).
6. **Airframe/morfoloji döngüsü kopuk:** (a) `wing.structural_margin` skipped + `_has_wing_target` yalnız `wing.area` arıyor → structural yol hiç tetiklenmiyor; (b) `wing.area` yalnız iki RCA'da öneriliyor, kaynak şampiyonda oluşmadı; (c) kök neden: `aircraft_def` Tier-1 uçuşuna girmiyor (stok f16); (d) W5 genleri `run-gens`'e bağlı değil.
7. **Aksiyon uzayı dar + deneyim atılıyor:** 30 nesilde yalnız 4 hedef uygulandı (3 twin kazancı + yaklaşma hızı); `flare_pid.kp`, `fw.approach_speed_kt`, `yaw_pid.kp`, `engine_out.*`, `wing.area`, `tail.volume_ratio`, `rudder.area`, `landing_gear.height` hiç denenmedi. Held adayların RCA'ları (`heavy_shear_crash`, `wind_shear_energy_mgmt`, `approach_energy_excess`) bir sonraki tura taşınmıyor (kaynak her zaman şampiyon).
8. **Plateau/erken duruş etkileşimi:** held turlarda şampiyon skoru tekrarlanıyor → 3 turda plateau kaçınılmaz; varsayılan `run-gens` (W8 bayrakları olmadan) gen_003 sonunda erken dururdu; gen_014 gibi turlar hiç görülmezdi. W8'de `--no-early-stop` kapatıldı ama adaptif strateji yine de aynı ağırlıkla tekrar etti.
9. **`wing.structural_margin` skipped her tur `actions_skipped=1`:** "4/5 uygulandı" raporu yanıltıcı; planlanan hedefin uygulayıcısı ancak `wing.area` üzerinden tetiklenen gradient bacağı (yani başka bir hedef).
10. **Değerlendirme kapsamı:** tüm sonuçlar Tier-1 twin-real (`use_twin_commands=True`) + stok f16; Tier-2 gerçek PX4 SITL doğrulaması yok; twin'de `fw_roll_head_kp` / `fw_roll_rate_kp` / `fw_throttle_kp` gerçekten okunuyor (controller'da 3/2/4 kullanım) ama `heading_pid.kp → fw_roll_head_kp` semantik yaklaştırma (twin'de heading kazancı yok).

## 7. Öneriler (öncelikli)

1. `export_f16_variant`'ı Tier-1 uçuşuna bağla (opt-in tanım-bazlı JSBSim modeli: aero scaling + motor yaması + kütle/CG + gear height); W5 morf genlerini `aircraft_def`/XML aero scaling'e taşı; `wing.area`/`wing.structural_margin` → gerçek `optimize_wing` + uçuşa yansıyan geometri.
2. `adapt_actions` boost mantığını düzelt (gerçek adım büyütme ya da ağırlık tavanına kırpma); aday tanımını parmak iziyle karşılaştırıp tekrarı atla; farklı aksiyon hedefleri/yönleri deneyen çeşitlilik ekle.
3. Aday ve şampiyonu **aynı havuzda / ortak rastgele sayılarla** değerlendir; havuzu büyüt (≥100 senaryo) ve p99'u doğru tanımla (veya p95 + max ayrı).
4. Seçim kuralını hedef odaklı düzenle: max G ≤ 3,0 kısıtını sağlayan adaya bonus/öncelik, aksi halde başarıyı feda etmeyen ağırlık; tailstrike 0'da sabit katkıyı kaldır.
5. Held adayların RCA/deneyimini zincir hafızasına kat; aksiyon uzayını genişlet (uygulanabilir tüm twin kazançları + profil + gövde).
6. G'yi 3,0 altına indirmek için evrimden önce kontrol tarafı: A5 yaklaşma-hız yasası (`_VC_LAW_ENABLED=False`), `sensor_noise` gürültü-farkındalıklı süzgeç (W7'de 13/14 >3 g kaynağı).
