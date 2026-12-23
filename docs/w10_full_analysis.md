# W10 — 10 Ajanlı Tam Analiz: "Morfoloji ve Otopilot Evrimi Neden Zayıf, 500 Epok ve Fütüristik Uçaklar İçin Ne Gerekir?"

Tarih: 2026-12-23 · Taban: `v0.17.0` (`b1d06cf`, 865 test) · Veri: `artifacts/w9b_chain` (30 epok, 600 aday + 580
eşleştirilmiş uçuş) · Yöntem: 10 SALT-OKU analiz ajanı (A1–A10) + 1 HTML uygulama ajanı (H1); hiçbir analiz
ajanı repo dosyası değiştirmedi. Ajan raporlarının tamamı bu oturumun geçmişindedir; ölçüm betikleri
`%TEMP%\ivmex\w10_analysis\a<N>\` altındadır.

Kullanıcının sorusu: **"uçağın morfolojik değişimi az olmuş — neden? otopilot evrimi de çok zayıf kalmış; 10 ajanla
projeyi her hâliyle analiz etsinler; eksik ve hatalar ne; fütüristik uçaklar (uçan kanat, çok farklı gövde formları)
ortaya çıkabilmeli; şu an ufak kalıyor, ileride 500 epoch koşacağız; AeroSandbox araçlarını daha fazla kullanalım;
HTML 4 sütun × 2 satır = 8 kutu olsun, en sonda şampiyon yazsın, oynatma hızı seçeneği olsun."**

> **Uygulama durumu (2026-12-23, v0.18.0):** §5'in **P0+P1 maddeleri (W10)** 8 ajanlı dalgayla uygulandı ve
> kapatıldı — madde madde ne yapıldığı, ölçümler, test sayıları ve **ertelenenler** için
> [`docs/w10_implementation_report.md`](w10_implementation_report.md) ve `plan.md` §21. Kısa özet: yeni
> skor/karar (G >3,0 cezası, partial 0,25, `max_g_land_p90`, SE/McNemar, 4 veto, gri bölge onayı, `audit_score`),
> 25 kazançlı otopilot genomu + 22 hedefli tohumlu keşif, iki yönlü morf + span-bending (b 20 m), uçuş ölçümü
> (`max_g_land`, `crash_cause`, `infra_failure` retry + oran dışı), profil bağlama, atalet tensörü + 25 tablo aero
> scaling + `control_surface_scale`/`tail_volume_ratio`, sözleşme v1.1.0, `--resume`/`--init-from`/slim paired/
> log/progress/`status --root`, timelapse `--from-chain`/`--step`/`--compact`/`--fast`. **Ertelenen (W11/W12):**
> tam uçak AeroBuildup (`ControlSurface`, `Fuselage`, stability derivatives) + gerçek `export_jsbsim_xml`, FCS
> mixer, kütle/atalet bütçesi, genom v2, `screen_definition`, uçan kanat/V-tail/canard/Kulfan; çok motorlu uçuş
> (`count>1` için `fcs/throttle-cmd-norm[i]`), TVC, morfing, BWB, Tier-2. Analizdeki bulgular tarihsel kayıt
> olarak aynen korunmuştur (v0.17.0 / W9b verisi).

---

## 1. Yönetici özeti (tek sayfa)

1. **Neden bu kadar az şey değişti?** Üç bağımsız kilit aynı anda kilitli:
   - **Arama kilidi (A1, A3):** `morph_step` tek yönlü greedy sabit adım atıyor (taper hep −0,10, twist hep −1,2°,
     camber hep +0,01); HOLD'da kaynak hep aynı şampiyon (gen_002) kaldığı için 29 adayda **yalnız 3 farklı
     `morph_genes` vektörü** oluştu (taper 0,9; taper 0,8 [**18 kez aynı**]; camber 0,01 + taper 0,8 [**9 kez aynı**]).
     `duplicate_of` bunu görmüyor çünkü keşif aksiyonu her turda parmak izini değiştiriyor. Gradyan yalnız `(b, S)`
     görüyor, span-bending cezası yok → b 14 m duvarına yapışıyor; sonraki 4 gradyan koşumu alanı eski hâline geri
     çekiyor. Kutuların ~%15'i gezildi (taper 0,8–0,9, camber 0–0,01, twist −2,4…0°; `airfoil` proposal'ı hiç yok).
   - **Fizik kilidi (A5, A10):** JSBSim varyantı stok `f16.xml`'in 41 aero fonksiyonundan yalnız **6'sını** ölçekliyor
     (5 LIFT α-eksenli + `CDDh`); `CmDh` dâhil 35'i, FCS, motor, iniş takımı, **atalet tensörü** (ixx 9496 … sabit)
     stok. `tail_volume_ratio`, `control_surface_scale`, `engine.count`, `mtow_kg` fizikte **ölü**; `Δcm0`/`ΔCLmax`
     hesaplanıp yazılmıyor. Motor yaması bant dışı (0,589 < 0,7) → stok tek F100 uçuyor. Otopilot geometriden
     bağımsız.
   - **Görev/otopilot kilidi (A6, A2):** Sabit 760 sn çizelge (stok f16 full'leri 756–760 sn'de; 80/271 full yalnız
     30 sn grace ile), faz hedefleri tutulamıyor (ALCALMA'da `_THETA_CLAMP[3]` yüzünden 4 900–7 400 ft eksik),
     `profile.json` uçuşta hiç okunmuyor (profil aksiyonları ölü), `_VC_SPEED_FLOOR_KT=140` gen_002'nin 123 kt'sini
     maskeliyor, **son 45 ft'te taban flare servosu** elevator+gazı eziyor, `structure.blocks` `step()`'te hiç
     okunmuyor. 148 aksiyon kaydının **88'i (%59)** uçuşa hiç dokunmuyor. 25 kazançtan yalnız 6'sı eşli.
   - **Sonuç:** Seçim iki yönlü cezalandırıcı: daha iyi süzülen form (camber 0,01 → `ΔCL0≈+0,12`) sabit çizelgede
     float ediyor (%63,4), daha kötü süzülen form (taper 0,8) 280 kt ile çakılıyor/go-around üretiyor (105 GA, 17
     crash, 69/72 >3 g). Şampiyonun kazancı "daha hızlı inişe gelmek" (temas medyanı 766→756 sn) + 2 slotu 262–281 kt
     temasla full'e çevirmek; **temas hızı kriteri yok** (290 temasta 150–165 kt bandında yalnız 1; 21 temas >250 kt
     "full").
2. **Otopilot neden zayıf?** Genom 6/25 kazanç; 140 kt tabanı + gaz doygunluğu (%99) + pitch kırpması (%88) +
   aileron limiti (%99,9) kazançların çoğunu etkisizleştiriyor; tur başına 5–7 aksiyon birlikte uygulanıyor (credit
   assignment yok); şampiyonun RCA'sı 27/27 turda aynı 4 ölü/etkisiz aksiyonu üretiyor; aday RCA'ları atılıyor;
   sentetik duyarlılıkta gerçek fark üreten `fw_pitch_att_kp`, `fw_pitch_rate_kp`, `fw_throttle_ki` hiç eşli değil.
3. **Ölçüm/seçim güvenilirliği (A4, A3, A8):** Aynı tanım 28 havuzda skor 0,397–0,587 (std **0,052**), tam %75–95;
   **varyansın %75'i G'den** (go-around pull-up'ları >4 g; `robust_max_g` top2 tek 6,65'lik uçuşla 4,98 → −1,0
   doygun). `PROMOTION_MARGIN=0,0001` gürültünün 1/300'ü → nötr adayda yanlış promosyon %27–45. Havuzun ilk 10
   senaryosu her koşumda aynı (etkin n=10). 60/600 aday uçuşu **altyapı düşmesi** (`failure`, boş reason, G=0) —
   hepsi aday tarafında; gen_001 %70→dropsuz %87,5, gen_010 %25→%62,5. Tek promosyonun margin'i (+0,0555) ≈ 1,08σ;
   winner's curse −0,0296; seed-43'te tabanla eşit.
4. **500 epok:** mevcut mekanikle **14,4 saat** sürer ama gen_002'den sonra yeni promosyon beklenmez (morf adım-2
   çıkmazı); varsayılan `--max-minutes 30` 17. epokta, `early_stop` gen_008'de keser; **~24,5 GB** diskin %99,7'si
   şampiyon telemetrisi; `--resume` yok; disk dolarsa **sessiz veri kaybı** (OSError yutuluyor, çıkış kodu 0).
   Önerilen paket (aşağıda §5) ile 500 epok **~19–22 saatte ~2 000 aday** değerlendirir ve fütüristik formları
   ancak W11 fizik işiyle üretir (§6).
5. **AeroSandbox 4.2.10:** bugün yalnız `Airfoil`(NeuralFoil), `Wing/WingXSec`, `Airplane`, `OperatingPoint`,
   `AeroBuildup`(yalın kanat), `VortexLatticeMethod` kullanılıyor. Ölçülen hazır araçlar: `KulfanAirfoil` (0,054 s),
   `AeroBuildup.run_with_stability_derivatives` (0,23 s; CLa, Cma, Cmq, Clp, Cnr, Clb, Cnb…), `ControlSurface`
   (segment başlangıç xsec'ine konursa; ±5° → dCL +0,091, dCm −0,191, dCl −0,066, dCn +0,0195), `Fuselage`
   (CD +0,0070, Cm +0,023), `LiftingLine` (0,07 s), `MassProperties` (<1 ms), `Propulsor`, `Opti`;
   `AVL/XFoil/MSES` ikilileri kurulu değil. Tam uçak AeroBuildup türevleri stok JSBSim tablolarından **4–15×** farklı
   → **mutlak değil çapa-göreli delta** kullanılmalı (stok F-16'da tam uçak VLM CLα +%4,3, yalın kanat −%7,8).

---

## 2. Ajan bazında özet tablo

| Ajan | Konu | En kritik bulgular | En önemli öneriler |
|---|---|---|---|
| **A1** | Morfoloji neden küçük | 29 adayda 3 morf vektörü; A/B/C sınıfları; b=14 duvarı, 2DV gradyan; `tail_volume_ratio`/`control_surface_scale`/`mtow` ölü; atalet sabit; `CL_TARGET=0,35` vs uçuş CL≈1,05; camber → float | Proposal'ı "morf aday sayacı"na bağla; `morph_step` iki yönlü + kademeli adaylar + `airfoil`; kutuları aç; CL hedefini göreve çek; span-bending cezası / b üst sınırı 16–20 m; keşif havuzuna sweep/tail/CS/cg; `aircraft_def` morf parmak iziyle aynı uçağı tekrar uçurma; izole morf testi; Kulfan + çok istasyonlu planform + tam uçak AeroBuildup + MassProperties + şema v2 |
| **A2** | Otopilot neden zayıf | 6/25 kazanç; 19'u hiç değişmedi; 148 kaydın %59'u ölü; 140 kt tabanı; gaz %99 doygun; son 45 ft taban flare servosu; GA'da twin yetkisiz; bloklar 0 etki; 60/600 drop; gen_002'nin 7 aksiyonu ayrıştırılamaz; gen_001 ile fark yalnız throttle/yaw | Düşen chunk'ları `infra_failure` yap; ölü aksiyonları kes; kalan 19 kazancı ekle (+ sıfır varsayılanlara toplamsal init); held RCA hafızası + hedef dedupe; keşif 6→20+, log-ölçekli adım merdiveni; K=3–6 tek-hedef adayı; havuz 40–60 + margin>2σ; aday doğrulama kapısı; gerçek bloklar (`flare_servo_twin`, `engine_out_recovery`, `tecs`, `phase_gain_schedule`); `DEFAULT_AUTOPILOT_DEF`'i `DEFAULT_GAINS`'ten türet |
| **A3** | Evrim algoritması + 500 epok | 1/29 promosyon (+0,0555 ≈ 1,08σ); aday ort 0,316; şampiyon 28 havuz ort 0,533±0,052 (G payı ~%75); 36-slot + 3'lü morf periyodu; `wing.area` slotu hep `auto` ile çakışık; plateau 3 tur/%0,05 pp = yazı-tura (13/15); early_stop gen_008; 500 epok 14,7 saat, 24,5 GB; `--max-minutes 30` → 17 epok; `_merge_ledger` O(n²) +83 dk | `--resume` + `run_state.json`; bütçe ön kontrolü/`--max-minutes 0`; uzun koşuda early_stop kapalı / plateau = "keşif modu"; slim paired (telemetri/snapshot atla, −1,5 saat); boost sinyalini şampiyon zincirine bağla; tohumlu RNG + morf ters yön; `--init-from`; onay havuzu; olay günlüğü birleştir; `_merge_ledger` önbelleği; K=4–8 popülasyon + MAP-Elites + kademeli değerlendirme (ekran 5–8 → tam 20/40 → onay) + paralel aday |
| **A4** | Seçim/skor/istatistik | Skor formülü; p99=max; havuzun ilk 10'u sabit (etkin n=10); gen_002 28 havuz 0,397–0,587; varyans %75 G; >4 G 69/69 go-around; G<3'te 20 pp tam ödülü; partial 0,5; gen_006 vakası (%40 tam 0,432 vs %90 tam 0,441); margin 0,0001 (1/147 adım); nötrde yanlış promosyon %27–45; plateau eşiği σ'nın %1'i | G cezası yalnız g>3; partial 0,5→0,25; sert güvenlik vetosu (HL/crash/iniş G); tailstrike lineer ceza; G metriği p90/iniş G'si (`max_g_land` 120 Hz) + GA G'sini ayır; `margin > z·SE` + gri bölge onayı (2–3 havuz/n=60); bileşen vetoları + `paired_b/c/se`; havuz = referans R + dönen D + güvenlik S, sabit hücre payı %25–30; plateau = keşif tetiği; out-of-sample `audit_score` |
| **A5** | Simülasyon sadakati/fizik | Şampiyon stoktan 10 yerde ayrı; 6/41 tablo; CLα +%22,5 ama `CmDh` değişmedi, `Δcm0` yazılmadı → statik marj −%18, stall 29,1°; atalet sabit (roll 1,6–2,5× fazla çevik); `count:2` yok, tek F100; kütle kırpımı %21; STRUCTURE kontakları stok; tam uçak AB vs JSBSim 4–15× fark → delta çapa | Ataleti geometri+kütleden ölçekle; aero scaling'i kalan 19 α-eksenli tabloya + `CmDh` + `Δcm0`; `control_surface_scale`/`tail_volume_ratio` bağla; motor `count` + per-engine itki; kontak noktalarını türet; yakıt tabanı oranlı; tohumlu dikey gust; tam uçak AB delta seti (gövde+CS+stability derivatives); mutlak tablo üretici (`export_jsbsim_xml`); kütle/atalet bütçesi; aero-fidelity testleri |
| **A6** | Görev profili/kontrol/uçuş kalitesi | 60/600 altyapı düşmesi; sınıf A/B/C/D sonuçları; 150–165 kt'de 1/290 temas, med 192,8, 21 >250 kt full; 80/271 full grace'e bağlı; faz hedefleri tutulamıyor (ALCALMA 4 900–7 400 ft eksik; SEYIR 330 kt vs 450); `evaluation_gate` skora girmiyor; `profile.json` uçuşta yok; `sensor_noise` sev≥0,9 → %49 float (idx04 29/29); `shear_energy_unmanaged` 25/45 shear kapalı | Profili koşuma bağla; faz sürelerini koşul-tabanlı esnet; INIS sonunu temas/GA'ya bağla + `no_touchdown_float` ikiye ayır; kütle kırpımını kaldır; twin flare yetkisi + hover (`hdot<+1`/LPF); `land_g`/`crash_cause` özete + düşenler `infra_failures`; değerlendirmeye temas hızı/batış kriteri; `cruise_speedup` run-gens'e; `dive_overspeed`; GA G-sınırlı + 20 s; TECS + gerçek autoland (Vref=1,25–1,35 Vs); profil genleri + dışsal kriterler; tabakalı havuz + sabit doğrulama seti |
| **A7** | HTML/timelapse ürünü | %94,5 `evo-data`; şampiyon bilgisi yok; hız seçici yok; 26/29 geçişte tepe fark ≤2,4 cm; panel 4 aday/şampiyon ayrımı yok; Mermaid yarışı; ok tuşu çift adım; 500 nesil 24,6 MB, 185 MB heap, 1002 polyline; 500 `--from-run` 53 560 karakter | `--from-chain` + rapor keşfi (`evo-meta`); en altta iki kolonlu 🏆 ŞAMPİYON kartı (terfi skoru 0,5617 vs son ölçüm 0,5313 ayrımıyla); hız seçici (0,5×/1×/2×/4×, `effectivePeriod`); panel 4'te `incumbent_score` + ★/◆; hayalet örnekleme; `surf_ref` tekilleştirme; 300 nokta; çip penceresi; Mermaid önbellek; `--split`; erişilebilirlik/mobil |
| **A8** | Veri/altyapı/disk | w9b 1403,5 MB, %99,7 champion telemetrisi; 500 epok K=1 23,3 GiB / K=5 69,5 GiB; C:'de 56 GiB → D: gerek; gzip 5,6×; `prune-telemetry` run-gens'i görmüyor; disk dolarsa sessiz kayıp / çıkış 0; `_merge_ledger` 500'de +83 dk; `run-gens` log/ilerleme yok; `status` yanlış | `--resume` + `chain_state.json`; disk-full sessizliğini kaldır + 2 GiB eşiği + `disk_low`; `prune-chain`; bayrak uyarısı; artımlı defter; champion telemetrisini tek yaz (gzip/parquet); paralel aday/kalıcı havuz; epok başına log + `progress.json` + `status --root`; `--from-chain-root`/`--step`; `prune-variants`; kuyruk/panel entegrasyonu (L) |
| **A9** | Sözleşme/şema/test | `to_dict` beyaz liste (spool/sfc kaybı); `PX4Twin.from_definition→to_definition` bilinmeyen alanları siliyor; `morph_genes` şemada yok; `tail_volume_ratio` exclusiveMinimum 0; mesh şemasız; `metrics.FAILURE_REASONS` 4 vs şema 7; pin yoğunluğu (GEN0_MESH_SHA256, `payload==EXAMPLE`, sihirli sayılar); marker yok | `aircraft_def` v1.1.0 (`morph_genes` + `planform`/`tails`/`propulsion`/`fuselage`, `tail_volume_ratio: minimum 0`, `dihedral_deg`); `definition.py` kayıpsız tur + `extra`; `autopilot_def` v1.1.0 (`gain_schedule`, `limits`, `fcs_blocks`, `architecture`) + `PX4Twin` koruması; `mesh.schema.json` + `mesh/2 surfaces`; `flight_summary` v1.3.0 yeni nedenler; `contracts/versions.json` + `test_contract_compat`; marker'lar (`slow/sim/http/golden`); sayı pinlerini değişmez tabanlı yap |
| **A10** | Fütüristik tasarım uzayı | Fizibilite: F0 kısıtlı bugün; F1 uçan kanat / F3 canard-delta kısmen; BWB/tandem/V-tail/morfing/çok motor/TVC yeni fizik; Kulfan/winglet kolay; 76 kaynakta fütüristik form adı 0; stok CLα 3,590 ↔ tam uçak VLM 3,746 | `aircraft_def` v2 blokları (`topology.layout`, `planform.stations[]`, `tail`, `fuselage`, `propulsion.engines[]`, `control_surfaces[]`, `morphing`, `mass_balance` atalet); uçurmadan `screen_definition` doğrulama hattı (trim/SM/L/D/türev/otorite, 0,3–0,5 s); W10→W12 yol haritası; form atlası vitrini |

---

## 3. Kök neden haritası (semptom → neden → kanıt)

| Semptom (kullanıcı) | Kök nedenler | Kanıt (özet) |
|---|---|---|
| "Morfolojik değişim az" | `morph_step` tek yönlü + HOLD'da kaynak sabit → 3 vektör, 18+9 kez aynı aday; kutuların %15'i; gradyan 2DV + b=14 m duvarı; sweep/tail/CS ölü; atalet sabit; `CL_TARGET=0,35`; sabit 760 sn çizelgesi yüksek L/D'yi cezalandırıyor | §1, A1 §1–2, A6 §1–2, A5 §1–2 |
| "Otopilot evrimi zayıf" | 6/25 kazanç; 148 kaydın %59'u ölü (profil uçuşta yok, bloklar okunmuyor, 140 kt tabanı); gaz/pitch/aileron doygunluğu; son 45 ft taban flare servosu; RCA 27/27 aynı; 5–7 aksiyon birlikte; havuz gürültüsü (std 0,052) > kazanç adımı (0,035) | A2 §1–2, A6 §2.3–2.4, A4 §2.2 |
| "Fütüristik uçaklar çıkmıyor" | Genom 5 kanat geni + 7 skaler; gövde/kuyruk/canard/V-tail/elevon/motor sayısı yok; JSBSim şablonu stok F-16 (41 tablo, FCS, atalet); tam uçak aero üretimi yok; `export_jsbsim_xml` stub | A10 §1–2, A5 §2, A1 §3 |
| "İleride 500 epok" | 104 sn/epok → 14,4 saat; varsayılan `--max-minutes 30` ve `early_stop` erken keser; `--resume` yok; 24,5 GB / %99,7 telemetri; disk dolarsa sessiz kayıp; popülasyon/ekranlama yok; periyodik keşif (36 slot / 3 morf) | A3 §1–2, A8 §1–2, A4 §2.9 |
| "Seçim güvenilir mi?" | Varyansın %75'i G'den; p99=max; G<3'te ödül; partial 0,5; margin 0,0001; nötrde %27–45 yanlış promosyon; havuzun yarısı sabit (etkin n=10); 60/600 altyapı düşmesi aday aleyhine; winner's curse −0,03 | A4 §2, A3 §1, A6 §1.1, A2 §2f |
| "HTML" | Şampiyon yok, hız seçici yok, 4 panel; 500 nesil 24,6 MB / 185 MB heap / 1002 polyline; 26/29 geçişte fark ≤2,4 cm; panel 4 aday/şampiyon ayrımı yok | A7 §1–3 |

---

## 4. En önemli çelişkiler / dikkat edilecek hususlar

1. **A3 vs A4 (G metriği):** A3 `top2`'nin acilen slim paired ile değiştirilmesini; A4 ise `top2`'nin tek go-around'la doyduğunu,
   skor G'si için **p90 (2. en yüksek) veya iniş G'si** kullanılmasını öneriyor. Sentez: önce özet ölçüme **`max_g_land`**
   (temas ±0,5 sn, fizik adımı) eklenir; skor G'si `max_g_land`'in p90'ı (veya top2'si) olur; uçuş tepe G'si ve go-around
   G'si ayrı (`maneuver_g90`) raporlanır; `max_g_p99` sözleşme alanı korunur (adı `max_g_peak`).
2. **A1 vs A6 (camber/float):** "Daha iyi süzülen uçak cezalanıyor" iki ayrı sorundan geliyor: sabit zaman çizelgesi
   (A6: olay-tabanlı faz) ve camber'in `ΔCL0`'ını tabloya yanlış/yetersiz yansıtan aero scaling (A5: α ekseni sıkışması,
   `CmDh` değişmemesi). İkisi birlikte düzeltilmeli; yoksa morf evrimi yine tek yönlü kalır.
3. **A9 vs A2/A4 (sözleşme):** `autopilot_def`/`aircraft_def` şemaları `additionalProperties: true` olduğundan alan
   eklemek şemayı kırmaz, ama `to_dict` (beyaz liste) ve `PX4Twin.from_definition→to_definition` yeni alanları
   **siler**. Şema v1.1.0 eklemek yeterli değil; `definition.py` + `controller.py` + `px4_twin/evolve.py` turunun
   kayıpsız hale gelmesi gerekir; yoksa tüm yeni genom boşuna olur.
4. **A8/A3/A4 (hız):** 500 epok bütçesi için kaldıraçlar çakışmıyor: slim paired (A3/A8, −%11), `cruise_speedup`
   (A6, −%30), kademeli değerlendirme (A1/A3/A4, K=4'te 1,6–2,7×), go-around 20 s (A6), artımlı defter (A8, −83 dk),
   ortak referans havuz (A4). Önerilen sıra: önce doğruluğu bozmayanlar (slim paired, artımlı defter, cruise_speedup,
   go-around 20 s), sonra ekranlama/onay, en son popülasyon.
5. **A5 uyarısı:** W10 fizik düzeltmeleri (atalet, aero scaling kapsamı, motor count) `gen_002` gibi çapa dışı
   tanımların uçuş sonuçlarını değiştirir → yeni fizik bir **sürüm/bayrak** (`physics_version`/`--physics v2`) arkasında
   ve gen0 kimlik kısa devresi korunarak yapılmalı; eski W9b skorlarıyla doğrudan kıyas yapılmamalı.

---

## 5. W10 öncelikli plan (birleştirilmiş, bağımlılık sıralı)

### 5.1 P0 — W9b'nin "yanlış ölçüm / yanlış karar" hataları (1–3 gün; hepsi S–M, düşük risk)

| # | İş | Ajan(lar) | Dosya | Kanıt/etki |
|---|---|---|---|---|
| 1 | **Düşen chunk'ları `infra_failure` yap:** `worker_entry` uçuş başına `try/except`; `_dropped_summary` skordan ayrı (`infra_failures` sayacı) + tekrar dene; küçük dilim | A2, A6 | `runner_jsbsim/runner.py`, `metrics/engine.py` | 60/600 uçuş; gen_001 %70→%87,5, gen_010 %25→%62,5; aday aleyhine önyargı biter |
| 2 | **Ölçüme `max_g_land` (120 Hz `land_nz`), `max_g_flight`, `crash_cause` ekle; `max_g=0` failure'ları G listesinden çıkar; `hard_landing` ile skor G'sini aynı ölçüme bağla** | A4, A6 | `runner_jsbsim/flight.py`, `metrics/engine.py` | 3 HL'nin 2'sinde özet G < 3,0; 60/1180 G=0; hedef (≤3,0) ölçülebilir olur |
| 3 | **Skor dengesi:** G cezası yalnız `g > 3,0` (3 altı ödül kaldır veya ≤0,01 tie-break); `WEIGHT_PARTIAL` 0,5→0,25; tailstrike lineer ceza (payda sabit 1,7); **sert güvenlik vetosu** (HL/crash artışı veya iniş G>3,0 → HOLD); karar `margin > z·SE` + **gri bölge onayı** (2–3 ek havuz) + bileşen vetoları (`Δfull≥0`, `Δhard_landing≤0`) + `paired_b/c/se` raporu | A4, A3 | `orchestrator/selection.py`, `orchestrator/multigen.py` | G 1,0'da %60 tam = %100 tam/G=3 yetkisi biter; gen_006 vakası; nötrde yanlış promosyon %27–45 → ~%5; +5 pp tespiti onayla %80+ |
| 4 | **G metriği:** skor G'si `max_g_land` üzerinden p90 (2. en yüksek) + ayrı `max`; GA pull-up G'si `maneuver_g90` ayrı; `robust_max_g` geriye uyum için kalır | A4 (A3 ile uzlaşı) | `orchestrator/selection.py`, `multigen.py` | 28-havuz skor std 0,0515 → ~0,023; 69/69 >4 G go-around'dan geliyor |
| 5 | **Otopilot ölü aksiyonlarını kes:** `fw_approach_speed_kt` ≤140 DECREASE → `skipped`; `profile.*` ya flight'a bağla ya tablodan çıkar; `flare.speed_law_block` gerçek yap ya kaldır; aynı etkin hedefe zıt iki aksiyonu birleştir (approach.speed_margin_kt + profile.approach_speed) | A2, A6 | `px4_twin/evolve.py`, `metrics/actions.py`, `px4_twin/controller.py` | 148 kaydın %59'u ölü → kalan aksiyonlar gerçek hedefe döner |
| 6 | **Kalan 19 kazancı canlı hedefe ekle** (`fw_pitch_att_kp/ki`, `fw_pitch_rate_kp`, `fw_pitch_alt_kp`, `fw_roll_att_*`, `fw_roll_head_ki`, `fw_roll_xtk_*`, `fw_yaw_head_kp`, `fw_yaw_rate_ki`, `fw_throttle_ki`, `steer_*`, `speedbrake_kp`) + sıfır varsayılanlara toplamsal init; `DEFAULT_AUTOPILOT_DEF`'i `DEFAULT_GAINS`'ten türet | A2 | `px4_twin/evolve.py`, `metrics/actions.py`, `metrics/strategy.py`, `runner_jsbsim/flight.py` | Genom 6→25; `fw_pitch_att_kp` ×1,5 → adımların %76'sında fark |
| 7 | **Morf araması kilidini kır:** proposal/`morph_round` "morf aday sayacı"na (HOLD'da ilerler, kabulde sıfırlanır) + `aircraft_def` parmak iziyle aynı uçağın aynı şampiyon döneminde tekrarını engelle; `morph_step` iki yönlü + kademeli adaylar (±taper 0,05/0,1/0,2, ±twist 0,6/1,2/2,4, ±camber 0,005/0,01/0,02, ±thickness, ±camber_pos) + `airfoil` proposal'ı; `PLANFORM_BOUNDS` taper 0,30–1,0, twist −6…+2°, `AIRFOIL_BOUNDS` m 0–0,08, t 0,06–0,16 | A1, A2 | `airframe/morphology.py`, `orchestrator/run0.py`, `orchestrator/multigen.py` | 29 adayda 3 vektör → ≥10–20 farklı; taper 0,35–0,7 ve ters yönler keşfedilir; 18 tekrar uçuş biter |
| 8 | **Gradyan bacağı:** `_structural_feedback`'e span-bending kütle terimi (`m_wing ∝ b^1.5` veya `b²`) + `wingspan` üst sınırı (sınıf/sürüm) 16–20 m; çok başlangıç/daha fazla DV (b, S, taper, twist, sweep) | A1, A10 | `airframe/optimizer.py`, `airframe/limit_box.py` | b 14 m duvarında donmaz; kutu 30 m iken optimizer b=20,4 m / J 0,0218 buldu |
| 9 | **Fizik hızlı kazanımları (sürüm bayraklı):** atalet tensörünü geometri+kütleden ölçekle (gen0'da faktör 1 → bayt-eşit); aero scaling'i kalan 19 α-eksenli tabloya + `CmDh`'a uygula, `Δcm0`'ı yaz; `control_surface_scale` + `tail_volume_ratio`'yu türev tablolarına bağla; motor `count` + per-engine itki (bant `count·max_thrust_n`), `spool_tau_s` tanımdan; kontak uçlarını türet (y=±b/2); yakıt tabanı oranlı | A5, A10 | `airframe/xml_export.py`, `runner_jsbsim/flight.py` | roll 1,6–2,5× fazla çeviklik biter; CLα/marj tutarlı; 2×76000 N tanım gerçekten uçar; `tail_volume_ratio`/`control_surface_scale` fizik kazanır |
| 10 | **Görev/iniş dürüstlüğü:** değerlendirmeye temas hızı (`vc ≤ Vref+15` veya `≥1,10 Vs`) + batış (`sink ≤ 1,5 m/s`) kriteri; `no_touchdown_float` → `phase_timeout_high` / `flare_hover`; `shear_energy_unmanaged` → `dive_overspeed` (Vmo/600 kt); GA çekilişini G-sınırlı yap + GA penceresi 20 s; `evaluation_gate` sonuçlarını özete yaz | A6 | `runner_jsbsim/flight.py`, `metrics/engine.py`, `contracts/schemas/flight_summary.schema.json` | 250–285 kt temaslar full sayılmaz; 64/105 GA >3 g azalır; teşhis etiketleri doğru |
| 11 | **Kütle kırpımı:** senaryo üretiminde `mass_kg ∈ [empty+min_fuel, empty+tank]` veya `MIN_FUEL_LBS`'i senaryoya ölçekle | A6, A5 | `scenarios/generator.py`, `runner_jsbsim/flight.py` | 600 senaryonun %49'u beyan dışı kütlede uçuyor |
| 12 | **HTML teslimi (H1):** en altta 🏆 ŞAMPİYON bölümü + oynatma hızı seçici + 4 sütun × 2 satır 8 panel + `--from-chain`/rapor keşfi; `preview_w9b`/`preview_w8` yeniden üretildi | H1, A7 | `timelapse/build.py`, `timelapse/README.md`, testler | (H1 raporunda ayrıntı) |

### 5.2 P1 — 500 epok dayanıklılığı ve ölçek (3–7 gün)

| # | İş | Ajan(lar) | Etki |
|---|---|---|---|
| 13 | **`--resume` + `run_state.json` / `chain_state.json`** (her epok atomik; tamamlanmış paket sha doğrulaması; `run_generations_report.json` artımlı) | A3, A8 | Kesinti = en fazla 1 epok; 500 epok 5×100 parçaya bölünebilir |
| 14 | **Disk-full sessizliği:** `epoch_times`/rapor OSError'ı logla; `GEN_STARTED/GEN_FAILED` try içine; `errors>0`/`time_budget`/`disk_low` çıkış kodları; boş disk eşiği 2 GiB / %5; snapshot atomik tmp→replace; `tmp.<pid>` | A8 | Sessiz veri kaybı biter |
| 15 | **Varsayılan/uyarı:** `--max-minutes 0` sınırsız + dry-run tahmini süre; `n>50` için erken duruş uyarısı/`--no-early-stop` önerisi; `--init-from <snap>` sıcak başlangıç | A3, A8 | Yanlış bayrakla 9/17 epokta kesilme biter; W9b şampiyonundan devam |
| 16 | **Slim paired** (`run_generation(..., write_telemetry=False, write_snapshot=False)` eşleştirilmiş koşuda) + **artımlı defter** (`_merge_ledger` yerine biriken satırlar) + **epok logu/progress.json** + `orchestrator.cli status --root` + tek olay dosyası | A3, A8 | −11 sn/epok + −83 dk (500'de) + görünür ilerleme/ETA |
| 17 | **`cruise_speedup`'ı run-gens'e aç** (SEYIR 300/760 s = %39,5; ×4 → −%29,6 adım) + **go-around 20 s** + temas sonrası erken bitiş | A6 | 500 epok maliyeti ~%30–40 düşer |
| 18 | **Telemetri/disk:** şampiyon telemetrisini tek yaz (gzip CSV ~2 MB / JSONL 16,3→2,2 MB; pyarrow `[sim]`); `prune-chain`/`prune-variants`; `--from-chain-root`/`--step`; panel `/api/storage` zinciri görsün | A8, A7 | 24,5 GB → ~1–4 GB; 500 epok HTML ~7–9 MB (Tier 1) |
| 19 | **Sözleşme v1.1.0:** `aircraft_def` (`morph_genes` şemada + `planform`/`tails`/`propulsion`/`fuselage`, `tail_volume_ratio: minimum 0`, `dihedral_deg`), `autopilot_def` (`gain_schedule`, `limits`, `fcs_blocks`, `architecture`); **`definition.py` kayıpsız tur + `extra`**, **`PX4Twin` `to_definition` koruması**; `mesh.schema.json` + `mesh/2 surfaces`; `flight_summary` v1.3.0; `contracts/versions.json` + `test_contract_compat`; test marker'ları + türetilmiş sayımlar | A9 | Yeni genom alanları 500 epok boyunca gerçekten taşınır; geriye uyum makine denetimli |
| 20 | **Keşif/çeşitlilik:** keşif havuzu 6→24+ (kalan kazançlar + `sweep`, `tail.volume_ratio`, `rudder.area`, `cg_fraction`, `flare.trigger_altitude_m`…), 36-slot periyodunu kır (tohumlu RNG), log-ölçekli adım merdiveni (±%15/±%35/±%60), `stagnant_rounds`'u şampiyon R-skoru/promosyon yokluğundan besle, plateau'yu "keşif modu" tetiğine çevir | A1, A2, A3, A4 | 500 epokta tekrar/ölü aksiyon biter; boost gerçek durgunlukta devreye girer |
| 21 | **Havuz:** referans R (sabit/katmanlı) + dönen D + güvenlik S; sabit hücre payı %25–30 (etkin n=10 → 15–17); kademeli n: ekran 20 → onay 60 → final 100–140; out-of-sample `audit_score` + winner's curse raporu | A4, A6 | Turlar arası CRN; plateau anlam kazanır; +5 pp tespit edilebilir; terfi kalitesi ölçülür |

### 5.3 P2 — W11: fütüristik formlar için fizik (≈1 hafta)

1. **Tam uçak aero:** `AeroBuildup` (gövde `Fuselage` + kuyruk/kanat + `ControlSurface`) `run_with_stability_derivatives` →
   tüm eksen türevleri (CLa, Cma, Cmq, Clp, Clr, Cnr, Cnb, Clb, CYb…) stok çapaya göre oranlanıp 19+ α-eksenli tabloya;
   tam uçak VLM ile çapraz kontrol; `LiftingLine` ile CLmax/stall kapısı.
2. **Gerçek `export_jsbsim_xml`** (stok şablon bağımsız): F-16-benzeri olmayan konfigürasyonlar için α×δe, α×β, Mach
   ızgaraları; FCS mixer üreticisi (`conventional`, `tailless_elevon`, `canard_elevon`, `ruddervator`, `tvc`).
3. **Kütle/atalet bütçesi:** kanat kg/m² (alan, AR, kalınlık), gövde ıslak alan, kuyruk, sabit sistem + payload →
   `MassProperties` + paralel eksen → CG zarfı + tensör → `mass_balance` (ixx…ixz).
4. **Genom v2:** `topology.layout` (conventional/flying_wing/canard/tandem/vtail/bwb/boxwing/lifting_body),
   `planform.stations[]` (3–6 istasyon: y_frac, chord, le_x, z, twist, airfoil [naca4|kulfan] + dihedral + winglet),
   `tail{kind, area, arm, span, sweep, dihedral}`, `fuselage{length, sections[]}`, `propulsion.engines[]`
   (konum/itki/vektör), `control_surfaces[]`, `morphing`, `mass_balance`.
5. **Uçurmadan doğrulama kapısı `screen_definition` (0,3–0,5 s/aday):** şema+kutu → trim/SM/CL_yaklaşma/L/D →
   kontrol otoritesi (ΔCL_δ, roll hızı, yaw) → doğrusallaştırılmış modlar → rapor; kalanlar gerekçeli ret.
6. **İlk aileler:** uçan kanat (elevon; VLM'de SM −0,096 → +0,029 MAC sweep 40°/taper 0,6/twist −3°/camber 0,02/cg 0,25
   ile mümkün), V-tail, canard/delta, Kulfan profiller, winglet; ardından BWB/tandem/kutu kanat.
7. **Çok motor + TVC + morfing (W12):** `<propulsion>` N motor + per-engine gaz, asimetrik itki, thruster yönü;
   3-B aero tablo/switch, pointmass kayması; `electric_engine`+propeller şablonu; **Tier-2** (top-5×3 tohum×40 senaryo
   + PX4 SITL çapraz) yalnız doğrulanmış adaylara.

### 5.4 "500 epokta ne görürüz" (koşullu senaryo — ölçüm değil)

Varsayım: 20 senaryo/epok paired, 5 işçi, ön kontrol ret %30–50, slim paired + cruise_speedup ×4 + onay havuzu →
~19–22 saat, ~20–26 bin uçuş; W9b rejimi 1/29 promosyon ≈ %3,4 (≈17 promosyon/500) ama anlamlılık+onay ile yanlış
promosyon ~%5–10. Yol haritası: **1–60** derinleştirme (tam %90→%93–97, ilk kez G p99 ≤3,0), **61–140** uçan kanat /
V-tail / canard / Kulfan, **141–260** BWB / tandem / kutu kanat (3–5 aile, 10–15 Pareto eliti), **261–380** çok motor /
TVC / morfing, **381–500** rafinasyon + Tier-2 → **1 genel şampiyon + 5–7 aile şampiyonu, 15–25 Pareto eliti**.
W11 fizik işi olmadan 500 epok tek ailede anlamlı çeşitlilik üretmez.

---

## 6. AeroSandbox 4.2.10 kullanım planı (özet)

| Araç | Bugün | Ne için kullanılacak | Süre | Zorluk |
|---|---|---|---|---|
| `Airfoil`/NeuralFoil | ✅ | profiller, CL0/CD0/CLmax, L/D; görev CL aralığında (0,8–1,4) | ms | — |
| `KulfanAirfoil` (CST 8+8) | ❌ | refleksli/kalın/keskin burun profiller; `naca4_coordinates` yanına `cst_coordinates` | 0,054 s/65 α | S/M |
| `Wing`/`WingXSec` (çok istasyon, dihedral, CS) | kısmi (2 kesit) | istasyonlu planform, twist dağılımı, control surfaces | <10 ms | S |
| `ControlSurface` + `with_control_deflections` | ❌ | δ türevleri → JSBSim kontrol tabloları; elevon/ruddervator/canard (CS **segment başlangıç xsec'ine** konmalı) | 6 defleks ≈0,25 s | S |
| `AeroBuildup` + `run_with_stability_derivatives` | yalın kanat 2 nokta | tam uçak (gövde+kuyruk+CS): CLa, Cma, Cmq, Clp, Cnr, Clb, Cnb, CYb, x_np… | 0,035–0,23 s | S/M |
| `Fuselage`/`FuselageXSec` | ❌ | gövde sürüklemesi/momenti (BWB, harman), ıslak alan → kütle bütçesi | 0,043 s (gövdeli) | S |
| `VortexLatticeMethod` | ✅ (görsel + planform) | çok yüzeyli planform taraması, ΔCp/akış görseli | 0,04–0,20 s | — |
| `LiftingLine` / `NonlinearLiftingLine` | ❌ | stall/CLmax ve indüklenmiş sürükleme (LL hızlı; NLL çevrimdışı doğrulama) | 0,07 s / 19,9 s | M / L |
| `MassProperties` + `mass_properties_*` + paralel eksen | ❌ | geometriden kütle/CG/atalet tensörü → `mass_balance` | <1 ms | S |
| `Propulsor` | ❌ | motor diski konumu/yarıçapı; dağıtık itki yerleşimi | <1 ms | M |
| `Opti` / `Atmosphere`/`OperatingPoint` / `DynamicsRigidBody3DBodyEuler` | casadi.Opti dolaylı | çok amaçlı planform eş-tasarımı; zarf noktaları (irtifa/Mach); hızlı 6-DOF trim/kararlılık doğrulaması | QP ms / — / ms | M/L |
| `AVL`/`XFoil`/`MSES` | ❌ (ikili yok) | bağımsız VLM/yüksek sadakat doğrulama → Tier-2 (kurulum sonrası) | — | L |

---

## 7. Dürüst sınırlar

- **Tier-1 güvenilirliği:** JSBSim + türetilmiş tablo bir fütüristik uçak için ancak yön/duyarlılık düzeyinde
  güvenilirdir; mutlak doğruluk için Tier-2 (PX4 SITL + 6-DOF çapraz) ve seçili noktalarda yüksek sadakatli çözücü
  gerekir. AeroBuildup tam uçak türevleri stok JSBSim tablolarından 4–15× farklı → mutlak değil çapa-göreli delta.
- **Ölçüm belirsizlikleri:** 60 düşmenin nedeni artefaktta yok (chunk istisnası imzası); seed-43 çapraz doğrulamasının
  ham dosyaları yok (rapor sayısı); faz-içi analiz 6 temsili CSV'ye dayanır (`phase_times`/`gates` özete yazılmıyor).
- **500 epok senaryosu koşullu** (kadans, ret oranı, promosyon hızı varsayımları); uygulama sonrası A/B koşusu şart.
- **Sözleşme değişiklikleri** (v1.1.0/v2) ayrı sürüm, migration, eski örneklerin korunması ve test matrisi gerektirir;
  eski `artifacts/w9b_chain` ile yeni fizik/skor karşılaştırmaları doğrudan yapılamaz.

## 8. Önerilen sıra (karar taslağı)

1. **Hemen (W10-P0):** #1–#12 — önce ölçüm/seçim dürüstlüğü (düşen chunk'lar, `max_g_land`, skor dengesi, veto, gri
   bölge, G p90), ölü aksiyonların kesilmesi + 19 kazancın açılması, morf sayacı + iki yönlü adaylar + b kutusu,
   fizik hızlı kazanımları (sürüm bayraklı), temas hızı kriteri, kütle kırpımı, HTML teslimi.
2. **Sonra (W10-P1):** #13–#21 — `--resume`/checkpoint, disk-full güvenliği, slim paired + artımlı defter + log/ETA,
   `cruise_speedup`, telemetri tek yazım, sözleşme v1.1.0 + kayıpsız tur, keşif havuzu 6→24 + RNG, referans havuz R
   + kademeli n.
3. **W11:** fütüristik fizik (tam uçak aero, `export_jsbsim_xml`, FCS mixer, kütle/atalet bütçesi, genom v2,
   `screen_definition`, uçan kanat/V-tail/canard/Kulfan).
4. **W12:** çok motor, TVC, morfing, BWB/lifting body, Tier-2.
5. **500 epok koşusu:** W10-P0/P1 ve W11 ilk aileleri tamamlandıktan sonra, D: sürücüsünde, `--resume` ile parçalı
   (5×100 epok) gece koşuları.
