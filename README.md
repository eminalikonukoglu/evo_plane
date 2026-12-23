<div align="center">

# ✈️ evo_plane — Kendini Evrimleştiren Uçuş Motoru

**Kapalı Döngü Eş-Tasarım (Closed-Loop Co-Design) Motoru**
*Hem uçağı hem otopilotu, milyonlarca ekstrem senaryoyla birlikte evrimleştirir.*

<img src="assets/cover.jpeg" alt="evo_plane — nesil evrimi konsepti: trainer'dan F-15 ve F-35 sınıfına, oradan flying-wing İHA'ya" width="1000">

*Dört nesil, tek tünel: trainer'dan F-15 ve F-35 sınıfına, oradan geleceğin flying-wing İHA'sına — sinir ağları eşliğinde evrim (kavramsal görsel, Gemini).*

[![CI](https://github.com/eminalikonukoglu/evo_plane/actions/workflows/ci.yml/badge.svg)](https://github.com/eminalikonukoglu/evo_plane/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Agents](https://img.shields.io/badge/agents-10-8A2BE2)
![Status](https://img.shields.io/badge/status-Faz%203%20%7C%20aktif%20geli%C5%9Ftirme-orange)

[**Canlı Demo**](https://eminalikonukoglu.github.io/evo-plane/) · [Plan (30 Karar)](plan.md) · [Mimari](docs/architecture.md) · [Operatör Rehberi](docs/operator_guide.md) · [Sözleşmeler](contracts/) · [Değişiklikler](CHANGELOG.md) · [Katkı](CONTRIBUTING.md)

</div>

---

> ### 🇬🇧 TL;DR
> **evo_plane** is a closed-loop co-design engine for simulated jet UAVs. Each *generation* evolves **both** the airframe (AeroSandbox, gradient-based, inside a fixed limit box) **and** the autopilot control laws, then flies them through stress scenarios: full mission profile, 0–40 kt wind with gust and shear, MTOW+20%, 4 failure types. The design is a two-tier funnel: **Tier-1** screens on JSBSim with a Python twin of the PX4 control laws, **Tier-2** validates the borderline cases on real PX4 SITL. Target: **≥99% mission success, max G ≤ 3.0**.
>
> **Status (v0.19.0 — W11):** W11 brings futuristic airframe physics (`docs/w11_plan.md`, `docs/w11_implementation_report.md`): **genome v2** (`aircraft_def` 1.2.0: `topology.layout`, `control_surfaces[]`, `planform.stations[]` with naca4/Kulfan airfoils + winglet, `tails`, `fuselage.sections`, `propulsion.vector_deg`, `morphing`, `mass_balance`), **full-aircraft aerodynamics** (`airframe/aero_model.py`: AeroBuildup stability derivatives + ControlSurface + Fuselage + Kulfan + LiftingLine + VLM), **mass/inertia budget** (`airframe/mass_budget.py`: AeroSandbox `MassProperties`), **FCS mixer** (conventional, tailless_elevon, canard_elevon, ruddervator, tvc) and a **stock-independent JSBSim XML generator** (`airframe/aircraft_xml.py`: complete `fdm_config`, verified in JSBSim for 4 layouts + 4 synthetic defs), **`screen_definition`** (no-flight gate: trim, static margin, L/D, control authority, modes; 0.54 s warm), **8 family presets** (`airframe/families.py`: conventional, flying_wing, v_tail, canard + tandem, bwb, boxwing, lifting_body — all pass schema + limit box + screening), and evolution integration (`run-gens --layout`, generated variant path, screening gate with flightless `screened_out` holds, `topology` morph proposals). Legacy definitions (no `topology`) keep the old path byte-for-byte. Honest limits: generated XML still copies the stock F100 engine (no thrust scaling; W12 D1 A3), exotic families are screen+XML validated only (closed-loop flights pending W12), `aero/clsq` is always 0 in JSBSim 1.3.3 (CL proven via `aero/coefficient/CLtb`). Simulation only, no real hardware.
>
> **W10 (v0.18.0):** W10 applies the 10-agent analysis (`docs/w10_full_analysis.md`) with an 8-agent implementation wave (`docs/w10_implementation_report.md`). **Selection/measurement honesty:** new score `(1.0·full + 0.25·partial + 0.20·G_pen + 0.10·TS_pen)/1.55` (G penalty only above 3.0, linear tailstrike 0–2/20), G metric from landing-G p90 (`max_g_land_p90`), paired statistics (`se`, McNemar `b/c/p`), **vetoes** (hard-landing/crash increase, landing-G violation, full-rate drop), **gray-zone confirmation** (2 extra pools), out-of-sample `audit_score`. **Autopilot genome 6→25 gains** (additive mode for zero-defaults, 140 kt floor, 22-target seeded exploration, opposing profile actions dropped). **Morphology:** two-way stepped `morph_step`, wider bounds, span-bending penalty (`b^2.5`), wingspan limit 20 m (VLM gradient lands at b=18.6 m, J 0.0605→0.0296), `wing.sweep`, slimmer paired runs, new `morph_attempt` counter, airframe-fingerprint dedup. **Flight/measurement:** `max_g_land` (120 Hz `land_nz`), `crash_cause`, `infra_failure` retry, **profile binding** (scenario `phases` drive phase targets; 160 kt profile → hard landing G 4.65 vs 180 kt → full G 1.92), hover grace + flare hdot LPF, realistic scenario mass 7 761–12 276 kg, G-limited 20 s go-around, `DEFAULT_AUTOPILOT_DEF["gains"] = DEFAULT_GAINS`. **Physics:** inertia tensor from geometry+mass (example ixx 9496→7693), aero scaling 6→25 tables + Δcm0, `control_surface_scale`/`tail_volume_ratio` wired, engine `count` semantics (XML layer). **Contracts v1.1.0** (aircraft_def/autopilot_def additive) + lossless `definition` round-trip. **Scale for 500 epochs:** `--resume`/`run_state.json`, `--init-from`, `--max-minutes 0`, `--cruise-speedup`, epoch logs/`progress.json`/`status --root`, configurable per `--step 5`/`--compact`/`--max-full-gens` (synthetic 500 gens 4.1 MB) and streaming JSONL. 1171 tests pass; 3-epoch smoke probe 0 errors. Deferred: W11 futuristic physics (full-aircraft AeroBuildup/ControlSurface/Fuselage, real `export_jsbsim_xml`, FCS mixer, genome v2, flying wing/V-tail/canard) and multi-engine flight throttle channels. Simulation only, no real hardware.

---

## 🎯 Neden?

Geleneksel döngüde uçak tasarlanır, sonra otopilot "uydurulur". Sınırda biri diğerini bozar: kuyruğu büyütürsün, atalet değişir, eski kontrolcü hantal kalır. **evo_plane bunu bir döngüye çevirir** — havacılık literatüründeki *Control Co-Design (CCD)* fikrinin, açık kaynak araçlarla ve 5 çekirdekte gece koşularıyla çalışan, kanıt üreten bir uygulaması.

**Nihai hedef:** milyonlarca ekstrem senaryodan sağ çıkmış, *kanıtlı* bir **jet + otopilot çifti** — kaza oranı ~0, 40 kt yan rüzgârda ve MTOW+%20 yükte jilet gibi iniş.

## ⚙️ Nasıl Çalışır?

```mermaid
flowchart TD
    A["Nesil N: gövde<br/>AeroSandbox, sabit limit kutusu"] -->|JSBSim XML| B["Senaryo havuzu<br/>grid köşeleri + Monte Carlo"]
    B --> C["Tier-1: JSBSim + PX4 ikizi<br/>hızlı eleme"]
    C -->|sınırda kalanlar + örneklem| D["Tier-2: gerçek PX4 SITL<br/>doğrulama (geliştiriliyor)"]
    C --> E["Metrik + kök neden analizi"]
    D -.-> E
    E -->|fiziksel| F["Gövde optimizasyonu"]
    E -->|kontrol| G["Otopilot kazançları"]
    F --> H["Snapshot"]
    G --> H
    H -->|nesil N+1| A
```

Tablodaki koşu sayıları **tasarım hedefleridir**; bugüne kadar ölçülenler [Mevcut Durum](#-mevcut-durum) bölümündedir.

| Sayı | Değer | Neden önemli |
|------|-------|--------------|
| 🔬 Tier-1 | ~1.000.000 koşu/nesil | Grid köşeleri + MC ile uç-durum kapsaması |
| ✅ Tier-2 | 30–50.000 koşu/nesil | Gerçek PX4 ile kanıt |
| 🎯 Hedef | %99 görev başarısı, max G ≤ 3.0 | Plan §2 karar 16 |
| ⏱️ Nesil | ölçüldü: 0,44 uçuş/sn (5 işçi) → gece ~16k koşu · Tier-1 hedefi revize: 15–30k/nesil ([kalibrasyon](plan.md)) | Gerçek uçuş 8,96 sn (760 sn sim) |
| 💾 Depolama | ~50–100 MB / 20 nesil | Snapshot-only politika |
| 🧠 Otopilot havuzu | PID · LQR · MPC(CasADi) · uyarlamalı | Plan §2 karar 10 |

## 📈 Mevcut Durum

**[Canlı demo](https://eminalikonukoglu.github.io/evo-plane/)**: kanat optimizasyonunu, iniş düzeltmesini ve kayıtlı tam görev uçuşlarını tarayıcıda inceleyin.

**W5 (v0.11.0) — 3B Morfoloji Stüdyosu + tanım birikimi.** Tek sayfalık vitrin (`artifacts/preview_w5/index.html`) A9 oynatıcısının 4 panelini korur ve tam genişlik **3B Morfoloji Stüdyosu** ekler: 997 düğüm / 890 dörtgen sabit topolojili uçak (gövde + kanat + kuyruk), **Yüzey / Basınç ΔCp / Akış / Tel kafes** modları, sürükle-döndür + zoom, önceki nesil hayaleti, nesiller arası **morph oynatma**; planform ve airfoil evrimi, NeuralFoil L/D ve planform J iyileşme eğrileri, nesil tablosu. Motor `airframe/morphology.py`: gerçek **AeroSandbox VLM** (480 panel, trim CL = 0.35, ΔCp panel yükü, akış çizgileri) + **NeuralFoil** + Nelder-Mead (profil) ve Powell (planform) turları. Ayrıntı: [W5 raporu](docs/w5_morphology_report.md).

| Nesil | Açıklık / alan | λ / burulma | Profil | L/D profil | CDi VLM | L/D toplam | J planform |
|-------|----------------|-------------|--------|-----------|---------|-----------|------------|
| 0 | 9.96 m / 27.87 m² | 1.000 / 0.00° | NACA 0012 | 62.80 | 0.01036 | 22.00 | 0.011662 |
| 1 | 14.00 m / 29.64 m² | 0.900 / −1.20° | NACA 1208 | 78.43 | 0.00554 | 35.07 | 0.006906 |
| 2 | 14.00 m / 29.60 m² | 0.801 / −2.40° | NACA 1308 | 78.60 | 0.00562 | 34.82 | 0.006694 |
| 3 | 14.00 m / 29.60 m² | 0.701 / −3.34° | NACA 1308 | 78.60 | 0.00579 | 34.23 | 0.006615 |
| 4 | 14.00 m / 29.60 m² | 0.601 / −2.70° | NACA 1308 | 78.60 | 0.00574 | 34.40 | 0.006588 |

**Zincir 7 (v0.11.0, `run-gens --n 5 --count 20 --seed 43 --root artifacts/w5_chain`, 423,33 sn, 0 hata):** tanım izleri (`aircraft_def.json`, `autopilot_def.json`) nesiller arası birikir; geometri gen_001'de 14.0 m / 29.64 m²'ye çıkar, gen_002'de alan 29.60 m²'ye ince ayar yapar ve sonraki nesillerde korunur (zincir 6'da gen_003–004 tabana, 9.96 m / 27.87 m²'ye düşüyordu). Kazanç `fw_throttle_kp` 0.40 → 0.44 → 0.484 → 0.50336 → 0.50551.

| Nesil (tohum) | Aksiyon (uyg./atla.) | Tam başarı | max G p99 | Bileşik skor |
|---------------|----------------------|-----------|-----------|--------------|
| gen_000 (43) | — (taban) | %35,00 | 4,021 | 0,2375 |
| gen_001 (44) | 9 / 3 | %80,00 | 5,442 | 0,3750 |
| gen_002 (45) | 5 / 2 | **%90,00** | 6,085 | **0,4250** |
| gen_003 (46) | 3 / 2 | %90,00 | 5,244 | 0,4250 |
| gen_004 (47) | 3 / 2 | %80,00 | 5,995 | 0,4000 |

Şampiyon gen_002 (skor 0,4250); gen_002 → gen_004 net iyileşme 0 olduğu için plateau kuralı zinciri durdurdu. Evrilmiş nesillerde kaza %0 (0/80).

> **Dürüst düzeltme (W7, aynı-tohum aksiyonsuz taban koşusu — `artifacts/w7_baseline/baseline_summary.json`):** gen_000 tanımlarıyla, aynı seed havuzlarında (44–47), aynı twin-real modunda (`use_twin_commands=True`) ve 20 senaryoyla koşulan taban, evrilmiş nesillerle **birebir aynı outcome'ları** verdi (her nesilde 20/20; tam başarı %80/%90/%90/%80; bileşik skorlar aynı; yalnız max G p99 küçük farklarla: ör. gen_002 taban 6,188 vs evrilmiş 6,085; gen_004 taban 5,432 vs evrilmiş 5,995). Yani zincir 7'deki gen_000 %35 → gen_001–004 %80–90 farkı evrim aksiyonlarından değil; gen_000'ın `use_twin_commands=False` (fallback) ile, evrilmiş nesillerin `use_twin=True` (real twin) + farklı seed havuzlarıyla koşulmasından gelir. Evrim aksiyonlarının başarıya katkısı bu zincirde gösterilemedi; sonraki zincirlerde taban ile evrilmiş nesiller aynı twin modunda ve otomatik aksiyonsuz A/B ile kıyaslanmalıdır.

> **Sınırlar (dürüst):** (1) Morfoloji genleri (profil, λ, burulma) uçuş dinamiğine geri beslenmez; JSBSim uçuşları sözleşme geometrisiyle (açıklık, alan, süpürme) koşar, W5 katmanı bu geometriyi VLM/NeuralFoil ile ayrıntılandırır ve kendi genlerini evrimleştirir. (2) Gövde/kanopi/lüle sabit F-16 referans şablonudur; VLM yalnız taşıyıcı yüzeyleri (kanat + kuyruklar) çözer. (3) ΔCp = F<sub>n</sub>/(q·A) bir VLM panel yüküdür, yüzey basıncı değildir; üst/alt yoğun ağ dörtgenleri aynı paneli paylaşır. (4) Planform turu kanat-yalnızdır: kanat-yalnız J 0.006906 → 0.006588 (−%4.6) iyileşirken tam uçak L/D toplamı gen_001 → gen_004'te 35.07 → 34.40 (−%1.9) olur (α_trim 3.81° → 4.23°). (5) L/D toplam = CL/(CDi_VLM + CD_NeuralFoil) yaklaşık birleştirmedir; NeuralFoil ampirik tahmincidir (Re 8×10⁶, M 0.30, CL 0.35). (6) 14.0 m, limit kutusunun üst sınırıdır; zincir tek tohumla (43) koşuldu; max G p99 4.0–6.1 ile ≤3.0 hedefi henüz karşılanmadı. Ayrıntı: [W5 raporu](docs/w5_morphology_report.md), [W4 kapanış raporu](docs/w4_closing_report.md).

**W7 (v0.16.0) — uçuş kalitesi, UX/güvenlik düzeltmeleri ve zincir 7 tabanı.** Kalkış geçişi düzeltildi (faz 0 hız PI'ı kapalı → askeri güç rampası; ~22–26 s'de kalkış; faz 1 bumpless devir; AGL<30 ft aileron tavanı; takım WOW/AGL koruması; takım yukarı kilitli göbek inişi için `gear_up` dalı; elevator LPF τ=0,08 s). **W7 90 uçuşluk A/B** (`scripts/w7_batch.py`, aynı 90 senaryo, 5 işçi, `use_twin_commands=True`): tam başarı **%82,2 → %88,9** (74→80), yarı %13,3→%6,7, kaza %2,2 (aynı), **max G p99 5,28 → 4,05**, ortalama 3,42 → 2,29, **>3 g iş 54 → 14**; temiz demo 4'lüsünde max G 4,44 → **1,75**; kalan 14 işin 13'ü `sensor_noise` (gürültünün sonlu-fark rate tahminine taşması), 1'i `cg_shift` sert iniş. `profile.approach_speed` eşlendi (A3 profili). 5 ajanlı UX denetimi (54 hata + 36 eksik özellik, [`docs/ux_audit_report.md`](docs/ux_audit_report.md)) ve 5 ajanlı düzeltme dalgası: panel arayüzü yenilendi (Kuyruk sayfalama/filtreler, ilerleme %/ETA, dışa aktarma paketi, iş detayı çekmecesi + `&job=`, Kullanıcılar sekmesi, denetim çekmecesi, terim sözlüğü, etkileşimli telemetri, sistem kartı), sunucu sertleştirildi (oturum-kullanıcı tazeleme, tamsayı/`Content-Length`/JSON güvenliği, login hız sınırı + başarısız giriş audit'i, parola ≥8, `Content-Type`/`Origin`, `/api/users`, telemetri CSV, `DELETE /api/jobs/<id>`, storage/prune), kuyruk/araçlar (`doctor`, `workers/jobs/job/batch/audit/backup/vacuum/set-default-def`, atomik `enqueue=false`, reuse `infra_failure` dışlama, lease yenileme, işçi/parça başına iptal dizini, worker `--progress-interval/--log-file/--stop-file`), `admin.tls`, [`docs/operator_guide.md`](docs/operator_guide.md). Ayrıntı: [W6 raporu](docs/w6_queue_admin_report.md) §14.

**W10 (v0.18.0) — 10 ajanlı analizin 8 ajanla uygulanması.** `docs/w10_full_analysis.md` §5'in P0+P1 maddeleri 8 paralel ajanla (SEL, CONTRACTS, EVOL, GAINS, PHYS, MULTI, CORE, UI-SCALE) uygulandı; ayrıntı **[W10 uygulama raporu](docs/w10_implementation_report.md)**. Öne çıkanlar: yeni skor/karar (G cezası yalnız >3,0'da, partial 0,25, tailstrike doğrusal, `max_g_land_p90`, `se`/McNemar, 4 veto, gri bölge onayı, `audit_score`); otopilot genomu 6→**25 kazanç** (additive iki kazanç, 140 kt tabanı, 22 hedefli tohumlu keşif, zıt profil çifti eleme); morf `morph_step` iki yönlü + kademeli adaylar + kutular açıldı + span-bending (b^2,5) + `wingspan` 20 m + `wing.sweep` (VLM: b=18,6 m, J 0,0605→0,0296); uçuş ölçümü (`max_g_land` 120 Hz, `crash_cause`, `infra_failure` retry), profil bağlama (160 kt → hard_landing G 4,65; 180 kt → full G 1,92), hover grace + flare LPF, senaryo kütlesi 7 761–12 276 kg, G-sınırlı 20 sn go-around, `DEFAULT_AUTOPILOT_DEF["gains"]=DEFAULT_GAINS`; fizik (atalet tensörü, aero scaling 25 tablo + Δcm0, `control_surface_scale`/`tail_volume_ratio`, motor `count` xml katmanı); sözleşme v1.1.0 + kayıpsız tanım turu; 500 epok ölçekleme (`--resume`/`run_state.json`, `--init-from`, `--max-minutes 0`, `--cruise-speedup`, artımlı defter + slim paired, epok logu/`progress.json`/`status --root`, timelapse `--from-chain`/`--step`/`--compact`/`--max-full-gens` akışlı okuma). Test **877 → 1171**; 3 nesillik gerçek sonda (`artifacts/w10_probe`): 3/3, 0 hata, slim paired 36,6→19,2 sn, veto ve gövde-tekrarı çalıştı. Ertelenenler: W11 fütüristik fizik (tam uçak AeroBuildup/ControlSurface/Fuselage, gerçek `export_jsbsim_xml`, FCS mixer, genom v2, uçan kanat/V-tail/canard), çok motorlu uçuş (`fcs/throttle-cmd-norm[i]`), olay-tabanlı görev, twin flare devri, `mesh.schema.json`/`flight_summary` v1.3.0.

**W9 (v0.17.0) — 5 ajanlı düzeltme dalgası (B1–B5) + 30 epokluk W9b koşusu + 3B uçak görünümü.** W8 analizinin (`docs/w8_evolution_analysis.md`) 10 mantık hatası kapatıldı: tanım-bazlı Tier-1 JSBSim varyantı (def-hash önbellek; `aircraft_def=None` → stok f16 bayt-bayt), `step_scale=boost` + deterministik çeşitlilik + 6 canlı kazanç + `wing.area`/`wing.structural_margin` gradyan bacağı, eşleştirilmiş seçim (şampiyon adayla aynı havuzda) + sağlam G (üst-2 ort.) + skor dengesi (G 0,2; tailstrike yalnız >0'da) + dedup, A5 hız yasası + gürültü-farkındalıklı rate süzgeci (W7-90: 82 full / 5 partial / 3 fail; >3 g **14→1**), `morph_genes` → JSBSim aero scaling + mesh. İlk W9 koşusu (`w9_chain`, 17/30'da durduruldu) iki kök neden gösterdi: 760 sn sabit görev sonu (stok f16 bile 758,9 sn'de temas; varyant 8 sn geç kalıyordu → `no_touchdown_float`) ve camber 0,01 morf adımı (sabit çizelgede uçağı süzüyor). Düzeltmeler: **iniş ek süresi** (30 sn, AGL ≤ 500 ft, alçalma; gen0 varyantı 6/20→15/20 full), **keşif rotasyonu** (`exploration_actions(slot)`: yaw/roll/heading/flare kp, `wing.area`, `landing_gear.height`; 36 slot), **morf öneri döngüsü** (`planform/planform/auto`). **W9b (`artifacts/w9b_chain`, 30 epok, 20 senaryo, seed 43, twin-real, paired, `--no-early-stop`): 30/30 tamam, 0 hata, 52,0 dk (ort 104,0 sn/epok)**; **30/30 benzersiz tanım, 0 tekrar** (W8: 5 benzersiz, 25 tekrar); **şampiyon gen_002** — %75 → **%90 full** (kendi havuzunda 18/20, 0 kaza, max G p99 **2,999**), eşleştirilmiş skor **0,5063 → 0,5617**; tanımı: `morph_genes` taper 0,9 / twist −1,2° + gradyan kanat (açıklık 9,96 → **14,0 m**, alan 27,87 → **29,65 m²**) + `fw_throttle_kp` 0,48, `fw_approach_speed_kt` 123, `fw_yaw_rate_kp` 0,535, `flare_speed_law_guidance` bloğu. Gradyan bacağı 6 nesilde canlı (gen_001/002/006/012/018/024); keşif 6 hedefin tümünü denedi. Aynı-havuz doğrulaması: seed-45'te taban 13/20 → şampiyon 18/20; seed-43'te 15/20 → 16/20 (2 `hard_landing`, skor ≈ eşit). Dürüst: sonraki 28 aday şampiyonu geçemedi (plateau); 20/27 adayın G p99'u > 3,0 (6,4–6,7) → **zincir geneli max G ≤ 3,0 hedefi sağlanmadı**; `morph_step` planformu tek yönlü azaltıyor (taper 0,9 sonrası 0,8 hep kötü), keşif havuzu 36 slotta periyodik. HTML: **`artifacts/preview_w9b/index.html`** (30 nesil, yeni 3B uçak görünümü). Ayrıntı: [W9 raporu](docs/w9_evolution_report.md).

**W8 — 30 epokluk evrim koşusu (2026-12-22, `artifacts/w8_chain`).** Adil taban: gen_000 dâhil tüm nesiller twin-real (`use_twin_commands=True`), 20 senaryo/epok, 5 işçi, `--no-early-stop`; **30/30 tamam, 0 hata, 22.4 dk** (ortalama **44.4 sn/epok**; en kısa 40.6, en uzun 51.7 sn). Şampiyon **gen_014** (skor **0,5515**, %95 tam başarı, max G p99 3,240) — gen_000 tabanı %90 / 3,205 / 0,5443'tü; gen_001–029'un tamamı 4/5 aksiyon uyguladı, yalnız gen_014 `promoted` oldu; gen_003 ve gen_008 %100 tam başarıya ulaştı ama G cezası yüzünden `held` kaldı; zincir sonunda plateau. Süreler `artifacts/w8_chain/epoch_times.json`; HTML oynatıcı **`artifacts/preview_w8/index.html`** (30 nesil, etiket `Gen 14 · 15/30 · süre 42,2 sn`). Ayrıntı: [W8 30 epok raporu](docs/w8_chain_report.md).

**Önceki dalga (v0.10.0, W4):** kanat optimizasyonu (yapısal cezalı) sürükleme hedefi J 0,0605 → **0,0343** (−%43,3), kanat açıklığı 9,96 → **14,00 m**, 3 g sınırını aşan inişler (9 senaryo) 7 → **0**. Zincir 6: gen_000 %35 → %80 → %85 → **%90** → %80 (şampiyon gen_003, 0,4250); aynı-tohum aksiyonsuz taban %25–40 (toplam %32,5'e karşı evrilmiş %83,75). Zincir 5'te twin'li nesiller A5 ikiz hız yasası nedeniyle çökmüştü (66/80 kaza); yasa devre dışı (`_VC_LAW_ENABLED=False`). v0.9.1 notu: o koşuda 0 aksiyon uygulanmıştı; fark tohumlardan gelir, evrim kanıtı değildir.

| Bileşen | Durum |
|---------|-------|
| Tier-1 döngüsü (JSBSim + PX4 ikizi), RCA, snapshot, timelapse | ✅ çalışıyor |
| Tanım birikimi (gövde + kazanç izleri nesiller arası) | ✅ çalışıyor — zincir 7: gen2–4 geometrisi korunur |
| Gradyan tabanlı kanat optimizasyonu | ✅ çalışıyor |
| W5: 3B morfoloji (AeroSandbox VLM + NeuralFoil + 3B stüdyo) | ✅ çalışıyor — 5 nesil, 997 düğüm / 890 dörtgen, 4 görünüm modu |
| Tek kuyruk + motor işçisi + yönetim paneli + senaryo CSV (W6) | ✅ çalışıyor — panel API + 2 motor ile 10/10 gerçek uçuş, 0 hata |
| W6.1 sertleştirme: heartbeat, kooperatif iptal, telemetri politikası, altyapı bayrağı, tanım seçimi, kırılım/karşılaştırma, `engine.tools` | ✅ çalışıyor — 393 test; gerçek demo 4/4 (2 motor), v1→v2 migration doğrulandı |
| W6.2 ölçek/dayanıklılık: kalıcı havuz, yaşlanan öncelik, backoff, bisect izolasyon, denetim kaydı, sunucu taraflı sayfalama, `prune-telemetry`, `probability` faz ağırlığı | ✅ çalışıyor — 429 test; kalıcı havuzlu gerçek demo 4/4, v2→v3 migration, 120 işlik sayfalama |
| W6.3 güvenlik/ölçek: kullanıcı/rol/oturum + TLS, parça-içi kooperatif iptal, otomatik telemetri saklama, SQL agregasyonlu değerlendirme (250k sınırı kalktı), `batch_row` + `queue_job` şemaları | ✅ çalışıyor — 711 test (W7 sonrası toplam; önceden 500); gerçek uçuşlu demo: 3 done + 1 parça-içi iptal, 30 000 işlik parti ≈0,33 sn değerlendirme; 9 sözleşme |
| W7 (v0.16.0) UX denetimi + operatör araçları: H01–H54 / G01–G18 düzeltmeleri, `engine.tools doctor/workers/jobs/job/batch/audit/backup/vacuum/set-default-def`, `admin.auth set-password/rotate-secret/list-users --with-last-login`, worker `--progress-interval/--log-file/--stop-file`, panel kullanıcı yönetimi/filtre/dışa aktarma, max G/kalkış geçişi, `profile.approach_speed`, `scripts/_demo_common.py` + `scripts/README.md`, `docs/operator_guide.md` | ✅ çalışıyor — 711 test (W7 sonrası toplam); W7 90 uçuşluk A/B: tam başarı %88,9 (öncesi %82,2), max G p99 4,05 (öncesi 5,28), >3 g 14/90 (öncesi 54/90); zincir 7 tabanı aksiyon etkisi göstermedi (aşağıdaki düzeltme); `--version`, `scripts/w7_batch.py`, `docs/ux_audit_report.md` |
| W10 (v0.18.0) 8 ajanlı uygulama: yeni skor/karar (G >3,0 ceza, partial 0,25, `max_g_land_p90`, SE/McNemar, 4 veto, gri bölge, `audit_score`), 25 kazanç + additive + 140 kt tabanı, 22 hedefli tohumlu keşif, iki yönlü morf + span-bending b^2,5 + wingspan 20 m + `wing.sweep`, `max_g_land`/`crash_cause`/`infra_failure`, profil bağlama, hover grace + flare LPF, kütle 7 761–12 276 kg, G-sınırlı 20 s GA, atalet tensörü + aero 25 tablo + cs/tail + motor `count`, sözleşme v1.1.0 + kayıpsız tur, `--resume`/`--init-from`/`--cruise-speedup`/slim paired/log/`status --root`, timelapse `--from-chain`/`--step`/`--compact`/`--fast` | ✅ çalışıyor — **1171 test**; 3 nesillik sonda 0 hata (slim paired 36,6→19,2 sn; veto + gövde tekrarı + gradyan 2,4 sn); W11 fütüristik fizik ertelendi |
| W11 (v0.19.0) 7 ajanlı dalga (2 dalga): genom v2 (`aircraft_def` 1.2.0: topology, control_surfaces, Kulfan/naca4 istasyonlar, winglet, tails, fuselage.sections, mass_balance), tam uçak AeroBuildup (`aero_model.py`: stabilite türevleri, ControlSurface, Fuselage, LiftingLine, VLM), kütle/atalet bütçesi (`mass_budget.py`: AeroSandbox MassProperties), FCS mixer + stok-bağımsız JSBSim XML (`aircraft_xml.py`: 4 düzen + 4 sentetik JSBSim'de doğrulandı), `screen_definition` (0,54 s sıcak: trim/SM/L/D/otorite/modlar), 8 aile preseti (hepsi şema+kutu+ekran), entegrasyon (`--layout`, üretilmiş varyant yolu, `screened_out` uçuşsuz held, topoloji morf önerisi) | ✅ çalışıyor — ekran/XML/JSBSim açık döngü doğrulandı; üretilmiş XML stok F100 itkisi kullanır (motor ölçeklemesi W12 D1); ailelerin kapalı döngü uçuşu W12 |
| W9 (v0.17.0) 5 ajanlı dalga (B1–B5) + W9b 30 epok: tanım-bazlı Tier-1 varyantı, `step_scale` boost + keşif rotasyonu + morf öneri döngüsü, paired seçim + sağlam G + skor dengesi + dedup, VC law + gürültü süzgeci, `morph_genes` → aero scaling + mesh; timelapse 3B uçak renderer'ı | ✅ çalışıyor — **865 test**; W7-90: 82 full / 5 partial / 3 fail, >3 g 14→1; W9b: 30/30 benzersiz tanım, 0 tekrar, **gen_002 promoted %75→%90** (eşl. 0,5063→0,5617, max G 2,999), gradyan 6 nesil canlı (14,0 m / 29,65 m²), şampiyon morf taper 0,9 / twist −1,2°; 28 aday geçemedi (plateau), 20/27 aday G p99 > 3,0 (hedef açık); `artifacts/preview_w9b/index.html` |
| RCA → aksiyon → gövde/otopilot evrimi | ✅ çalışıyor — W9b: gen_002 %90 (şampiyon, gradyan kanat + planform morf + yaw kazancı) |
| Tier-2: JSBSim ↔ PX4 SITL bağlantısı | 🔄 ilk çift-sim açılışı + 90 sn MAVLink telemetri yakalama (53.804 çerçeve) |
| Tier-2: toplu doğrulama koşuları | ⏳ henüz uygulanmadı |
| LQR / MPC / uyarlamalı otopilot yarışı | ⏳ Faz 4 |

**Mühendislik notları:** [Gradyanlı evrim turu](docs/engineering/gradient_evolution.md) · [Flare ve temas düzeltmesi](docs/engineering/flare_touchdown.md) · [Jet modeli taraması](docs/jet_model_scan.md) · [W5 morfoloji raporu](docs/w5_morphology_report.md) · [W6 kuyruk/panel raporu](docs/w6_queue_admin_report.md)

## 🧰 Tek Kuyruk, Motor ve Yönetim Paneli (W6)

Senaryo listesini **CSV** olarak üret/yükle, **motorlara** (ayrı süreçler) tek kuyruktan koşturt, sonuçları **HTML panelde** değerlendir:

| Parça | Komut | Ne yapar |
|-------|-------|----------|
| Yönetim paneli | `python -m admin.server --port 8765` → <http://127.0.0.1:8765/> | Dashboard (kuyruk, işçiler, partiler, **Son işlemler / denetim kaydı**, depolama), senaryo listesi oluşturucu (tam çarpım / ağırlıklı örneklem, canlı kombinasyon + süre tahmini, **tanım paketi seçimi**: `--defs-root` altındaki `*_run/autopilot_def.json` + `use_twin_commands` / `cruise_speedup`), CSV indir/yükle (önizleme/şablon/hata raporu), değerlendirme (`metrics.evaluate` + **ağırlıklı metrik**, RCA, outcome, **boyut kırılımı** (rüzgâr hızı/yön, kütle, arıza türü, faz), **parti karşılaştırma**, **altyapı şüpheli** rozeti, **sunucu taraflı filtre + sayfalama** (`/api/batches/<id>/jobs`), **iş detayı** + telemetri grafiği + aksiyonlar + `&job=` bağlantısı, **dışa aktarma** JSON/CSV + `/api/jobs/<id>/telemetry?format=csv`), kuyruk yönetimi (filtreler + sayfalama, retry/iptal — çalışan iş dahil —, `retry-failed` failed/canceled/both, parti notu (`POST /api/batches/<id>/notes`), parti silme + iş silme (`DELETE /api/jobs/<id>`), toplu işlemler), **Kullanıcılar** sekmesi (admin: `GET/POST /api/users`, parola, oturum geçersizleştirme), depolama + telemetri budama (`GET /api/storage`, `POST /api/telemetry/prune`). **W6.3:** `--users-file` ile kullanıcı/rol girişi (`admin`/`operator`/`viewer`; `admin.auth` CLI; giriş katmanı, rol duyarlı kontroller), `--ssl-cert/--ssl-key` ile TLS 1.2+, SQL agregasyonlu değerlendirme; **W7:** `--version`, `/api/me.expires_at`, `/api/audit?action=&actor=`, `/api/jobs?infra_failure=&reused=`, güvenlik/sağlamlaştırma düzeltmeleri (H01–H54) |
| Motor işçisi | `python -m engine.worker --workers 5 --chunk 10 --telemetry-mode failed` | SQLite kuyruğundan (`artifacts/w6_queue/queue.sqlite3`, `EVO_QUEUE` ile ezilir) iş çeker, gerçek JSBSim + PX4 ikiziyle koşar, `flight_summary`'yı kuyruğa + `artifacts/w6_runs/` (`EVO_RUNS_DIR`) dizinine yazar; istenildiği kadar açılabilir (`--once`, `--max-chunks`, `--idle-exit`, `--worker-id`, `--heartbeat-interval`). Telemetri politikası: `--telemetry-mode all|failed|first|none`, `--telemetry-first N`, `--telemetry-gzip`. Çalışan iş panelden iptal istenebilir (kooperatif); chunk sürerken heartbeat thread'i motoru canlı tutar. **W6.2:** `--pool-mode auto|per_chunk|persistent` (kalıcı işçi havuzu), `--aging` (yaşlanan öncelik), `--retry-max-delay` (exponential backoff), `--no-isolate` (chunk-içi bisect retry kapat). **W6.3:** `--cancel-poll S` (parça-içi kooperatif iptal gözcüsü), `--telemetry-retention-days N` / `--telemetry-retention-interval S` (otomatik telemetri yaş temizliği). **W7:** `--progress-interval S` (parça içi ilerleme/ETA), `--log-file FILE` (çıktıyı dosyaya yaz), `--stop-file FILE` (zarif durdurma işareti), `--version`; hata yollarında ham traceback yerine `Hata: ...` + çıkış 2, `Ctrl+C` çıkış 130, geçici SQLite kilitlerinde backoff |
| Senaryo partisi | `python -m scenarios.batch --preset full --out senaryolar.csv` | Eksenlerden tam çarpım (varsayılan 1500 = mevcut grid) ya da ağırlıklı örneklem (`--mode weighted --count 200`); CSV dışa/içe aktarma (formül enjeksiyonu kaçışlı) + satır bazlı doğrulama (`--check`); `probability` = üretim modeli olasılığı (açık faz listesinde toplam 1, otomatik faz çiziminde < 1). **W7:** `--version`; hatalı argümanlarda (`--speeds abc`, eksik `--weights-file`) `Hata:` + çıkış 2; `--out` verilmezse uyarı |
| Panelsiz araçlar | `python -m engine.tools doctor\|stats\|enqueue-csv\|enqueue-generate\|workers\|jobs\|job\|batch\|audit\|backup\|vacuum\|purge\|prune-telemetry\|set-default-def` | Kurulum/ortam denetimi (`doctor [--queue Q] [--runs-root R] [--json]`, çıkış 0/1/2), kuyruk istatistiği, sunucu açmadan kuyruğa CSV/üretilmiş parti ekleme, işçi/iş/parti işlemleri (`workers`, `jobs [--status --outcome --batch --search --infra-failure --reused --limit --offset --order --json]`, `job cancel/retry --id`, `batch cancel/retry-failed/delete/notes --id`; mutasyonlar `--dry-run` ya da `--yes` ister, audit aktörü `cli`), denetim kaydı (`audit [--limit --action --actor --export FILE.csv\|FILE.json --older-than-days N --yes --json]`), yedek (`backup --queue --out DIR` → `queue-<YYYYmmdd-HHMMSS>.sqlite3`), `vacuum --queue [--dry-run\|--yes]`, varsayılan tanım paketi (`set-default-def --queue --autopilot-def FILE [--aircraft-def FILE] [--options JSON] [--dry-run\|--yes]`), eski parti/telemetri dosyalarını temizleme (`purge`/`prune-telemetry ... --dry-run\|--yes`), `--json`, `--version` |

- Panel ile motor **ayrı süreçlerdir**; tek ortak nokta kuyruk dosyası + `artifacts/w6_runs/`. Panel kapansa da motor çalışır; motor kapansa da panelden kuyruğa iş eklenir.
- Eksenler: rüzgâr hızı, yön, kütle kesri, CG, arıza türü; isteğe bağlı şiddet ve başlangıç fazı (listelenirse çarpıma girer: `1 + 4 × şiddet × faz` arıza varyantı). 200.000 satır güvenlik sınırı; süre tahmini ≈0,44 uçuş/sn (5 işçi ölçümü).
- Aynı fiziksel senaryo + aynı tanım paketi (`aircraft_def` + `autopilot_def` + `options`, `def_hash`) daha önce koştuysa `reuse` ile sonuç kopyalanır.
- **Adalet ve dayanıklılık (W6.2):** bekleyen iş her saat +1 etkin öncelik kazanır (`claim(aging_s=3600)`); başarısız işin tekrar gecikmesi üstel büyür (`retry_delay × 2^(deneme−1)`, tavan `--retry-max-delay`); runner istisnası chunk'ı değil yalnız sorunlu alt kümeyi/senaryoyu yeniden dener (chunk-içi **bisect retry**, `--no-isolate` kapatır); `--pool-mode persistent` (auto: `workers>1`) tek işçi havuzunu parçalar arasında yeniden kullanır; iptal edilen işin telemetrisi silinir.
- **Denetim kaydı:** panel üzerinden yapılan her mutasyon (`batch.generate/import/retry-failed/cancel/delete`, `batch.notes`, `job.retry/cancel/delete`, `queue.retry-failed`, `telemetry.prune`, `user.*` işlemleri) `audit` tablosuna yazılır (aktör: users modunda oturum kullanıcısı, açık/token modunda `X-Admin-Actor` başlığı ya da `admin`; CLI aktörü `cli`); Panel'de "Son işlemler" kartında ve `GET /api/audit?limit=&action=&actor=` ucunda görünür. `python -m engine.tools audit [--limit --action --actor --export --older-than-days --yes]` ile listelenir/dışa aktarılır/temizlenir.
- **Kimlik, roller, TLS (W6.3 + W7):** `python -m admin.auth add-user --user admin --role admin` (parola `getpass` ile ya da `--password-stdin`; `--file` verilmezse `EVO_USERS_FILE` ya da `artifacts/w6_admin/users.json`; `list-users [--with-last-login] [--queue]`, `remove-user`, `set-role`, `set-password`, `rotate-secret` de var) ile kullanıcı dosyası; `python -m admin.server --users-file artifacts/w6_admin/users.json [--session-hours 12] [--ssl-cert cert.pem --ssl-key key.pem]`. Roller: `viewer` salt-okunur GET, `operator` yazma uçları (parti/iş silme ve kullanıcı yönetimi hariç), `admin` hepsi. `POST /api/login` → `HttpOnly; SameSite=Strict` imzalı çerez (`session_hours`), `GET /api/me` (`expires_at` dahil), `POST /api/logout`; users modunda audit aktörü oturum kullanıcısıdır (`X-Admin-Actor` yok sayılır); `--token` ve açık mod aynen korunur. Parola en az 8 karakterdir; silinen/düşürülen kullanıcının çerezi bir sonraki istekte geçersiz olur, `rotate-secret` tüm oturumları anında kapatır, `GET/POST /api/users` panelden kullanıcı yönetimi sağlar (admin).
- **Parça-içi iptal + otomatik saklama (W6.3):** işçi `--cancel-poll` (varsayılan 1 sn) ile iptal isteğini gözcü thread'le izler ve runner'a `runs/<batch>/cancel` işaret dizinini verir; sıradaki senaryo uçağa çıkmadan atlanır (iş `canceled`, telemetrisi silinir). `--telemetry-retention-days N` worker başlarken ve boş döngüde `runs_root/*/telemetry` altındaki N günden eski dosyaları siler. **W7:** `--progress-interval S` parça ortasında ilerleme/ETA satırı basar, `--log-file FILE` çıktıyı dosyaya yazar, `--stop-file FILE` dosyası görününce işçi zarifçe durur; `Ctrl+C` çıkış kodu 130'dur.
- **Operatör rehberi ve betikler:** kurulum → `doctor` → kullanıcı yönetimi → panel → motor → izleme → değerlendirme → bakım akışı için [docs/operator_guide.md](docs/operator_guide.md); demo/batch betikleri (`scripts/w6_demo.py`, `w63_demo.py`, `w7_batch.py`) ve `_demo_common.py` için [scripts/README.md](scripts/README.md).
- **SQL agregasyonu (W6.3):** `/api/batches/<id>/evaluation` sayaç/outcome/weighted/max G/zirve sebepleri SQL'den, `rows` `rows_offset`/`rows_limit` ile SQL'den okunur (250k satır sınırı kalktı); `/breakdown` 5 boyutlu kovaları SQL `GROUP BY` ile hesaplar.
- **Demo (gerçek uçuşlar, 2026-12-21/22):** W6: panel API'siyle üretilmiş 6 senaryo + CSV dışa aktarılıp içe aktarılan 4 senaryo; iki motor aynı kuyruktan (`workers 2/chunk 3` ve `workers 1/chunk 2`, `--telemetry`): 10/10 tamam, 0 hata, tam başarı %100, max G p99 4.443 / 4.601; telemetri 76.001 satır → panelde 497 satır. **W6.1:** `python scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all` → 4/4 tamam, 0 hata, `.csv.gz` okuma + v1→v2 migration doğrulandı. **W6.2:** `python scripts/w6_demo.py --flights 4 --engines 1 --workers-per-engine 2 --chunk 2 --pool-mode persistent --telemetry-mode all` → 4/4 tamam, parça #2 8,3 sn (kalıcı havuz; `per_chunk` ile 11,8 sn), gerçek kuyruk v2→v3 migrate edildi, 120 işlik partide sayfalama (1–100 / 120 → 101–120 / 120) ve denetim kaydı panelde doğrulandı. **W6.3:** `python scripts/w63_demo.py --flights 4 --big-batch 30000` → users modu giriş (401/403/200), gerçek uçuşta parça-içi iptal (3 done + 1 canceled, 23,3 sn; iptal telemetrisi 404, `cancel` dizini temiz), 3 gün eski telemetri dosyası worker başlangıcında silindi, 30 000 işlik partide `/evaluation?rows_limit=5` 333,8 ms ve `rows_offset=29995` son sayfa, `/breakdown` 1 358,2 ms; giriş katmanı + admin dashboard + değerlendirme ekran görüntüleri doğrulandı. **W7 (2026-12-22):** `scripts/w6_demo.py` (2 uçuş, 1 motor) ve `scripts/w63_demo.py --telemetry-retention-days 14` (2 uçuş; H54: eşik 3 günden büyükken eski telemetri silindi, iptal + auth + audit BAŞARILI) ortak `scripts/_demo_common.py` ile gerçek uçuşla doğrulandı; `scripts/w7_batch.py` 90 senaryoluk A/B koşusu ve zaman damgalı özet korumasıyla hazır.  **W7 A/B (2026-12-22):** `scripts/w7_batch.py` aynı 90 senaryo: `W7 oncesi` `b20261222-070237-49c3` → `W7 sonrasi` `b20261222-090127-1afb`; tam başarı %82,2 → %88,9, max G p99 5,278 → 4,051, ortalama 3,421 → 2,294, >3 g 54 → 14 iş, kaza %2,2 sabit (`/api/compare` deltası: +0,0667 tam başarı, −1,2268 p99). Ayrıntı: [W6 raporu](docs/w6_queue_admin_report.md) §14, [operatör rehberi](docs/operator_guide.md), [scripts/README.md](scripts/README.md), [UX denetim raporu](docs/ux_audit_report.md).
- **Sınırlar:** Tier-1 uçuşu paket-içi f16 modelini kullanır (`aircraft_def` tanım paketinde taşınır, uçuş fiziğini değiştirmez; `autopilot_def` ve `options` etki eder); kuyruk tek makine (yerel SQLite) içindir; panel varsayılan localhost — `--users-file` ile kullanıcı/rol (PBKDF2 + HMAC imzalı stateless çerez; silinen/düşürülen kullanıcı sonraki istekte reddedilir, `rotate-secret` tüm çerezleri anında geçersiz kılar, logout çerezi siler) ve `--ssl-cert/--ssl-key` ile TLS 1.2+ vardır (sertifika yönetimi operatörde; açık/token modu geliştirme içindir); iş `wall_s` yalnız tek işlik parçalarda dolar; kooperatif iptal uçuşlar arasında etkilidir (tek uçuşun ortasında kesilmez); telemetri ham CSV'dir (gzip opsiyonel; yaş temizliği `--telemetry-retention-days` ya da `prune-telemetry`/`purge`/panel `/api/telemetry/prune` ile); değerlendirmede `rows` ve agregatlar SQL'dendir; `metrics` için `done` özetleri, RCA için senaryo haritası belleğe çözülür; `probability` otomatik faz çiziminde 1'den küçük toplam verir (açık faz listesinde 1; ağırlıklı metrikler orana dayanır); CSV/kuyruk biçimleri `batch_row`/`queue_job` 1.0.0 şemalarıyla dondu (çekirdek 7 sözleşme değişmedi); `run-gens` her çağrıda gen_000'dan başlar — kökte önceki koşum varsa uyarı basılır, kaldığı yerden sürdürme (`--resume`) multigen durum saklamadığı için ertelendi (ayrı `--root` kullanın). W7 kalanı: A5 yaklaşma-hız yasası (`_VC_LAW_ENABLED=False`) hâlâ kapalı; kooperatif iptal tek uçuşun (`run_flight`) ortasında kesmez; max G > 3 g kalan 14/90 işin 13'ü `sensor_noise` (gürültü-farkındalıklı süzgeç / gerçek p,q,r durum sözleşmesi gerekli), 1'i `cg_shift` sert iniş; W7 90 işte kaza 2, sert iniş 2 (tabanla aynı); `admin.tls gen`/TLS canlı el sıkışması `openssl` olmayan ortamda yalnız sahte bağlamla test edildi; panelde kırılım hızlı süzgeci 20 000 iş sınırına kadar tarar; eşzamanlı bağlantı semaforu yok (30 sn soket zaman aşımı var).

## 🖼️ Galeri

<details open>
<summary><b>Kavram görselleri ve video</b> (Gemini ile üretilmiştir)</summary>

<br>

**1 · Nesil Evrimi** — Rüzgâr tünelinde üç nesil yan yana: kirli CFD haritalı trainer, temiz F-16 sınıfı avcı ve akış çizgileriyle yıkanan flying-wing. Ekrandaki hologramlar sistemin nesil başına ürettiği tasarım yüzeyi, kazanç eğrileri ve yakınsama grafiklerini temsil eder.

![Nesil Evrimi](assets/evolution_generations.jpeg)

**2 · Gövde Taraması (AeroSandbox)** — Lazer tarama düzlemi gövdeyi geçerken: akış çizgileri, yüzey basınç ısı haritası ve sağdaki holografik CFD panoları. AeroSandbox'ın her nesilde yaptığı işin kavramsal karşılığı — geometriyi yeniden-parametreleştirip gradyanlarla optimize etmek.

![CFD Taraması](assets/cfd_scanning.jpeg)

**3 · Kavram Videosu**

[![Kavram videosunu aç](assets/evolution_concept_poster.jpeg)](assets/evolution_concept.mp4)

*Videoyu açmak için görsele tıklayın.*

</details>

<details>
<summary><b>Timelapse oynatıcısı ne gösterir?</b></summary>

Timelapse oynatıcısı (`timelapse/`) her nesil için diske yazılan 4 dosyalık paketi (`aircraft_mesh.json`, `autopilot_graph.mmd`, `champion_flight.parquet`, `metrics.json`) tek sayfalık HTML'de 4 senkron panelde birleştirir:

1. **3D tel kafes morfoloji** — nesiller boyu kanat/kuyruk/sweep evrimi (ghost overlay)
2. **Otopilot mimari evrimi** — Mermaid blok şeması: yeni dallar, değişen kazançlar
3. **Şampiyon iniş karşılaştırması** — aynı 35 kt senaryosunda Gen 0 pistten çıkar → Gen N merkez çizgisi
4. **Performans eğrileri** — başarı % tırmanışı, max G düşüşü, slider + Oynat
5. **W5 — 3B Morfoloji Stüdyosu** (`python -m timelapse.showcase …`) — AeroSandbox VLM + NeuralFoil verisiyle Yüzey / Basınç ΔCp / Akış / Tel kafes modları, planform ve airfoil evrimi, L/D ve J iyileşme eğrileri

Demo önizleme: `python -m timelapse.build --demo` → `artifacts/preview_a9/index.html`

</details>

## 🤖 10-Agent Mimarisi

Repo, **10 özelleşmiş agent** tarafından paralel geliştirilir: her klasörün tek yazarı vardır, bileşenler yalnızca **donmuş JSON sözleşmeleri** üzerinden konuşur, main'e merge ancak QA kapısından geçer.

| ID | Agent | Klasör | Sorumluluk |
|----|-------|--------|------------|
| A1 | 🧠 Orkestratör | `orchestrator/` | Nesil döngüsü durum makinesi, config, CLI |
| A2 | 🛩️ Gövde | `airframe/` | AeroSandbox yeniden-parametreleştirme + gradyan optimizasyonu |
| A3 | 🎲 Senaryo | `scenarios/` | Grid + MC havuz, rüzgâr/gust/shear, 4 arıza türü |
| A4 | ⏱️ Koşumcu | `runner_jsbsim/` | Tier-1 toplu koşum, 5 süreç, tam görev düzeneği |
| A5 | 🧬 PX4 İkizi | `px4_twin/` | Şampiyon yasaların yüksek sadakatli Python replikası |
| A6 | 🛰️ PX4 SITL | `px4_sitl/` | WSL2 köprü, 2–3 eşzamanlı Tier-2 doğrulama |
| A7 | 📊 Metrik & RCA | `metrics/` | Başarı tanımı, kök neden sınıflandırıcı, plateau dedektörü |
| A8 | 💾 Snapshot | `snapshots/` | 4 dosyalık nesil paketi + sha256 manifest |
| A9 | 🎬 Timelapse | `timelapse/` | Tek sayfalık HTML evrim oynatıcısı |
| A10 | 🛡️ QA | `contracts/` + `tests/` | Şemalar, sahiplik linti, faz kapıları |

```
DALGA 0:  A1 ║ A10 ║ A3          ✔ tamam
DALGA 1:  A2 ║ A4 ║ A5 ║ A6     ✔ tamam
DALGA 2:  A7 ║ A8 ║ A9          ✔ tamam
DALGA 3:  entegrasyon kapısı    ✔ tamam
STEADY:   A2 → A3 → (A4∥A5) → A6 → A7 → A8 → [A9]   ← her nesil
```

Detay: [docs/architecture.md](docs/architecture.md) · Sahiplik: [contracts/OWNERSHIP.toml](contracts/OWNERSHIP.toml)

## 🚀 Hızlı Başlangıç

```bash
git clone https://github.com/eminalikonukoglu/evo_plane.git
cd evo_plane

# Windows (PowerShell)
.\scripts\setup_dev.ps1
# Linux / macOS / WSL2
bash scripts/setup_dev.sh
```

```powershell
pytest -q                                  # sözleşme + sahiplik testleri
python -m orchestrator.cli --version       # sürüm (orchestrator, engine.tools/worker, admin.*, scenarios.batch, runner)
python -m orchestrator.cli status          # "Henüz koşum yok (Gen 0 bekleniyor)"
python -m scenarios.generator 200          # 200 senaryoluk havuz üret
python -m snapshots.writer --demo          # örnek nesil paketi
python -m timelapse.build --demo           # oynatıcı önizlemesi (HTML)
python -m metrics.engine                   # metrik + RCA + plateau demosu
python -m engine.tools doctor              # W7: kurulum/ortam denetimi (jsbsim, şema, dizin, port, sözleşmeler)
```

Simülasyon bağımlılıkları (aerosandbox, jsbsim, casadi) ağır olduğundan varsayılan kurulumda **değildir**:

```powershell
pip install -e ".[sim]"    # px4_twin, runner_jsbsim, airframe tam gücünü kullanır

python -m orchestrator.cli run-gen0 --count 3          # Gen 0 taban çizgisi
python -m orchestrator.cli run-gens --n 5 --seed 43    # 5 nesillik evrim zinciri (yeni zincir için ayrı --root)
python -m orchestrator.cli run-gens --n 30 --count 20 --seed 43 --root artifacts/w9b_chain --max-minutes 180 --no-early-stop  # W9b: 30 epok (paired + tanım varyantı + morf); süreler <root>/epoch_times.json
python -m orchestrator.cli run-gens --n 500 --resume --root D:\evo\runs\chain --max-minutes 0 --no-early-stop --cruise-speedup 4  # W10: 500 epok (parçalı; state <root>/run_state.json)
python -m orchestrator.cli run-gens --strategy w12 --n 2 --count 20 --seed 43 --root artifacts/w12_d3 --max-minutes 60  # W12 D3: yeni döngü (CMA-ES + otopilot sentezi + w12-v1; varsayılan strateji w12, eski yol --strategy legacy; durum <root>/w12_state.json)
python -m orchestrator.cli status --root artifacts/w12_d3   # W12: şampiyon, son nesil kararları, uçuş/bütçe, uçan farklı gövde
python -m orchestrator.cli status --root artifacts/w10_probe                          # W10: zincir özeti/ETA
python -m orchestrator.cli run-gens --layout flying_wing --n 3 --count 20 --seed 43 --root artifacts/w11_fw --max-minutes 60  # W11: genom v2 aile tabanı (ekran kapısı + üretilmiş XML varyantı)
python -c "import json; from airframe.screening import screen_definition; print(screen_definition(json.load(open('tests/data/aircraft_def_v120_sample.json'))))"  # W11: uçurmadan doğrulama kapısı
python -m timelapse.build --from-chain artifacts/w9b_chain --out artifacts/preview_w9b  # W10: 500 epok için --step N / --compact / --max-full-gens K / --fast

# W6: tek kuyruk + motor işçisi + yönetim paneli (ayrı süreçler)
python -m engine.tools doctor --json                                    # W7: tanı çıktısı (makine okur)
python -m scenarios.batch --preset small --out artifacts/senaryolar.csv # CSV üret (--check ile doğrula)
python -m scenarios.batch --mode weighted --count 200 --seed 42 --out artifacts/senaryolar.csv  # W7: ağırlıklı örneklem
python -m admin.server --port 8765                                      # panel: http://127.0.0.1:8765/
python -m engine.worker --workers 5 --chunk 10 --telemetry-mode failed --pool-mode auto  # motor (ayrı terminal, çoklu açılabilir)
python -m engine.worker --workers 5 --chunk 10 --telemetry-mode failed --cancel-poll 1 --telemetry-retention-days 14 --progress-interval 5 --log-file artifacts/w6_worker.log --stop-file artifacts/w6_worker.stop  # W7: ilerleme/log/durdurma
python -m engine.tools workers --queue artifacts/w6_queue/queue.sqlite3  # panelsiz: işçi listesi
python -m engine.tools jobs --queue artifacts/w6_queue/queue.sqlite3 --status failed  # panelsiz: iş listesi
python -m engine.tools job cancel --queue artifacts/w6_queue/queue.sqlite3 --id 12 --dry-run   # önce rapor
python -m engine.tools job cancel --queue artifacts/w6_queue/queue.sqlite3 --id 12 --yes       # uygula (mutasyonlar --dry-run ya da --yes ister)
python -m engine.tools job retry --queue artifacts/w6_queue/queue.sqlite3 --id 12 --yes
python -m engine.tools batch cancel --queue artifacts/w6_queue/queue.sqlite3 --id <batch_id> --yes
python -m engine.tools batch retry-failed --queue artifacts/w6_queue/queue.sqlite3 --id <batch_id> --status both --yes
python -m engine.tools batch delete --queue artifacts/w6_queue/queue.sqlite3 --id <batch_id> --yes
python -m engine.tools batch notes --queue artifacts/w6_queue/queue.sqlite3 --id <batch_id> --notes "not" --yes
python -m engine.tools audit --queue artifacts/w6_queue/queue.sqlite3 --limit 20 --action batch.generate --actor admin
python -m engine.tools audit --queue artifacts/w6_queue/queue.sqlite3 --export artifacts/audit_export.json
python -m engine.tools audit --queue artifacts/w6_queue/queue.sqlite3 --older-than-days 90 --yes
python -m engine.tools backup --queue artifacts/w6_queue/queue.sqlite3 --out artifacts/backups
python -m engine.tools vacuum --queue artifacts/w6_queue/queue.sqlite3 --dry-run
python -m engine.tools vacuum --queue artifacts/w6_queue/queue.sqlite3 --yes
python -m engine.tools set-default-def --queue artifacts/w6_queue/queue.sqlite3 --autopilot-def artifacts/w5_chain/artifacts/gen2_run/autopilot_def.json --options '{"use_twin_commands": true}' --yes
python -m engine.tools purge --queue artifacts/w6_queue/queue.sqlite3 --older-than-days 7 --dry-run  # bakım
python -m engine.tools prune-telemetry --runs-root artifacts/w6_runs --older-than-days 7 --dry-run  # telemetri bakımı
python scripts/w6_demo.py --flights 4 --engines 2 --telemetry-mode all   # gerçek uçuşlu uçtan uca demo
python -m admin.auth add-user --file artifacts/w6_admin/users.json --user admin --role admin --password-stdin  # W6.3/W7 kullanıcı (parola getpass ya da stdin)
python -m admin.auth set-password --file artifacts/w6_admin/users.json --user admin --password-stdin
python -m admin.auth rotate-secret --file artifacts/w6_admin/users.json  # tüm oturumları geçersiz kıl
python -m admin.auth list-users --file artifacts/w6_admin/users.json --with-last-login --queue artifacts/w6_queue/queue.sqlite3
python -m admin.server --users-file artifacts/w6_admin/users.json --port 8765  # kullanıcı/rol girişli panel
python -m admin.server --users-file artifacts/w6_admin/users.json --port 8765 --ssl-cert cert.pem --ssl-key key.pem  # TLS 1.2+ (https://)
python scripts/w63_demo.py --flights 4 --big-batch 30000   # W6.3 gerçek uçuşlu demo (auth + parça-içi iptal + büyük parti)
python scripts/w7_batch.py --queue artifacts/w7_quality/queue.sqlite3 --runs-dir artifacts/w7_quality/runs --label "W7 sonrasi" --compare-with-batch <onceki_batch_id>  # W7: 90 senaryoluk A/B koşusu

# W5: morfoloji sidecar'ları + 3B Morfoloji Stüdyosu vitrini (zincir 7 kökleri)
python -m airframe.morphology --from-run artifacts/w5_chain/artifacts/gen0_run --from-run artifacts/w5_chain/artifacts/gen1_run --from-run artifacts/w5_chain/artifacts/gen2_run --from-run artifacts/w5_chain/artifacts/gen3_run --from-run artifacts/w5_chain/artifacts/gen4_run --out-dir artifacts/w5_morph
python -m timelapse.showcase --from-run artifacts/w5_chain/artifacts/gen0_run --from-run artifacts/w5_chain/artifacts/gen1_run --from-run artifacts/w5_chain/artifacts/gen2_run --from-run artifacts/w5_chain/artifacts/gen3_run --from-run artifacts/w5_chain/artifacts/gen4_run --morph-dir artifacts/w5_morph --out artifacts/preview_w5
```

### 📍 Varsayılan Yollar ve Ortam Değişkenleri

Komutlar göreli yolları **çalışma dizinine (depo kökü)** göre çözer. Birden çok terminal/oturumda aynı
kuyruğu karıştırmamak için ortam değişkenleriyle ezilebilir:

| Amaç | Varsayılan | Ortam değişkeni | Not |
|------|-----------|-----------------|-----|
| Kuyruk SQLite dosyası | `artifacts/w6_queue/queue.sqlite3` | `EVO_QUEUE` | `engine.worker`, `engine.tools`, `admin.server`, `admin.auth list-users --queue` |
| Koşum çıktı kökü (telemetri/özetler) | `artifacts/w6_runs` | `EVO_RUNS_DIR` | `engine.worker --runs-dir` varsayılanı |
| Kullanıcı dosyası | `artifacts/w6_admin/users.json` | `EVO_USERS_FILE` | `admin.auth --file` varsayılanı |
| W6 demo | `artifacts/w6_demo_run/queue.sqlite3`, `artifacts/w6_demo_run/runs` | — (betik sabitleri, `--queue`/`--runs-dir` ile değiştirin) | `scripts/w6_demo.py` |
| W6.3 demo | `artifacts/w63_demo_run1/queue.sqlite3`, `artifacts/w63_demo_run1/runs` | — (`--queue`/`--runs-dir`) | `scripts/w63_demo.py` |
| W7 toplu koşu | `artifacts/w7_quality/queue.sqlite3`, `artifacts/w7_quality/runs` | — (`--queue`/`--runs-dir`) | `scripts/w7_batch.py` |

Yedek/audit/temizlik çıktıları (`backup --out`, `audit --export`) verilen yola yazılır. Şema
yükseltmelerinde eski kuyruk dosyasının yanına otomatik `.bak-<sürüm>-<zaman>` yedeği bırakılır.

## 📜 Donmuş Sözleşmeler

Bileşenler birbirine kod ile değil, **sürümlü JSON sözleşmeleriyle** bağlanır — dalga 0'da donduruldu, değişiklik ancak sürüm artışı + orkestratör onayıyla olur:

| Sözleşme | Üretici → Tüketici | Ne taşır |
|----------|--------------------|----------|
| `aircraft_def` | A2 → A4, A6 | Parametrik gövde + limit kutusu uyumu |
| `scenario` | A3 → A4, A6 | Rüzgâr/kütle/CG/arıza + faz profili |
| `autopilot_def` | A5 → A4, A6 | Kazanç seti + kontrol yapı ağacı |
| `flight_result` | A4/A6 → A7 | 100 Hz telemetri referansı |
| `flight_summary` | A4/A6 → A7 | Başarı etiketi, G, tailstrike, pist sapması |
| `metrics` | A7 → A1, A2, A5, A8 | Nesil metrikleri + RCA + plateau |
| `snapshot_manifest` | A8 → A9 | Timelapse'in okuyacağı paket indeksi |
| `batch_row` | A3 → A1, A10 | CSV senaryo satırı (18 metin kolon; W6.3 yardımcı biçimi, 1.0.0) |
| `queue_job` | A1 → A9, A10 | Kuyruk işi görünümü (24 çekirdek alan + `get_job` opsiyonelleri; W6.3 yardımcı biçimi, 1.0.0) |

W6.3'te çekirdek 7 sözleşmeye ek olarak `batch_row` ve `queue_job` (1.0.0) donduruldu; çekirdek 7'nin içeriği/sürümü değişmedi (ayrıntı: [contracts/README.md](contracts/README.md)).

## 🧭 Yol Haritası

| Faz | İçerik | Durum |
|-----|--------|-------|
| 0 | İskelet + sözleşmeler + jet modeli seçimi | ✅ tamam — **F-16** baz alındı ([tarama raporu](docs/jet_model_scan.md)) |
| 1 | Gen 0 taban çizgisi + Tier hız kalibrasyonu | ✅ tamam — **kapalı döngü gerçek**: run-gen0 uçtan uca (%33,3 taban) · Tier-1 sabiti 0,02 ms/adım · ikiz gerçek PID'de |
| 2 | Kök neden analiz + snapshot döngüsü | ✅ **kapalı döngü gerçek** — ilk otomatik evrim turu döndü (gen_000→gen_001); RCA aksiyon zinciri tüm bacaklarıyla gerçek |
| 3 | Gövde evrim döngüsü (AeroSandbox devrede) | 🔄 **açılış tamam** — optimize_wing gerçek (J %58↓, JSBSim'e yüklendi) · ilk plateau duruşu gerçekleşti · devam: hedef=başarı oranı |
| 4 | Otopilot evrimi (PID/LQR/MPC yarışı) | ⏳ |
| 5 | 3 nesillik uçtan uca prototip + timelapse | ⏳ |
| 6 | Tam ölçek: ~1M Tier-1 + 30–50k Tier-2 gece koşuları | ⏳ |

## 🩺 Sorun Giderme

Ayrıntılı akış ve komut örnekleri: [docs/operator_guide.md](docs/operator_guide.md).

| Belirti | Neden / çözüm |
|---------|----------------|
| `ModuleNotFoundError: jsbsim` / `jsbsim yüklenemedi` | Varsayılan kurulumda simülasyon bağımlılıkları yoktur. `.\.venv\Scripts\python -m pip install -e ".[sim]"` ile kurun; `python -m engine.tools doctor` çıkış 0 vermeli (1 = kritik sorun, 2 = kullanım hatası). **jsbsim yalnız motor/runner sürecinde gerekir**; panel, `engine.tools` ve `scenarios.batch` onsuz da açılır. |
| Port dolu / izin (`WinError 10013`, `EADDRINUSE`, `PermissionError`) | Panel `Hata: 127.0.0.1:8765 kullanılamıyor ... --port ile başka port deneyin` basar. `--port 8766` ya da `--port 0` (boş port seçilir) kullanın; 1024 altı portlar için yönetici izni gerekir; portu tutan süreci kapatın. |
| `401` / `403` | **401:** users modunda giriş yok/oturum süresi dolmuş (`{"error": "yetkisiz: giriş gerekli", "auth_required": true}`); tarayıcıdan giriş yapın, API'de `POST /api/login` çerezini kullanın; token modunda `X-Admin-Token: <token>` başlığı (eski `?token=` de kabul edilir). Oturum `--session-hours` (varsayılan 12) boyunca geçerlidir; kalan süre `/api/me.expires_at` alanındadır. **403:** rol yetkisi — `viewer` yalnız GET, `operator` yazma uçları (parti/iş silme ve kullanıcı yönetimi hariç), `admin` hepsi. Kullanıcı silinir/rolü düşürülürse eski çerez sonraki istekte geçersiz olur; `python -m admin.auth rotate-secret --file <users.json>` tüm oturumları anında kapatır. |
| Kuyruk kilitli / `database is locked` | Aynı SQLite dosyasına başka işçi/panel/araç yazıyor. WAL modu okumaya izin verir; yoğun yazma anlarında kısa süre sonra tekrar deneyin. Bakım (`backup`, `vacuum`, `purge`) öncesi işçileri `--stop-file` ile durdurun ya da `--once` bitmesini bekleyin. Dosyayı ağ/OneDrive paylaşımı yerine yerel diskte tutun; `python -m engine.tools doctor` bütünlüğü (`integrity_check`) denetler. |
| Şema uyumsuzluğu | Kuyruk şeması `w6_queue/3`'tür; `w6_queue/1` ve `/2` açılışta otomatik yükseltilir (önce `.bak-<sürüm>-<zaman>` yedeği alınır). Bilinmeyen/daha yeni sürüm açık hatayla reddedilir (`Hata: ...` + çıkış 2) — depoyu güncelleyin ya da yedekten dönün. Tanı: `python -m engine.tools doctor`. |
| Kullanıcı dosyası bozuk / `--users-file` yok | Panel dosya yoksa/bozuksa açılmaz. Yeni dosya için `python -m admin.auth add-user --file artifacts/w6_admin/users.json --user admin --role admin` (dosya yoksa + `session_secret` üretir); bozuk dosyayı düzeltin ya da yedekten dönün; dosya izinlerini yalnız sunucu kullanıcısına açın. `admin.auth` varsayılan dosyası `EVO_USERS_FILE` ya da `artifacts/w6_admin/users.json`'dur. |
| TLS sertifika hatası | `--ssl-cert` ve `--ssl-key` birlikte verilmelidir (PEM); anahtar sertifikaya ait olmalı, dosyalar okunabilir ve sertifika süresi geçerli olmalıdır. TLS 1.2+ kullanılır; URL `https://` olur, oturum çerezine `Secure` eklenir. `python -m admin.tls check --cert cert.pem --key key.pem` doğrular ve bitişe 30 günden az kaldıysa uyarır; `python -m admin.tls gen --out-dir artifacts/w6_admin --days 365` (openssl PATH'te olmalı) kendinden imzalı sertifika üretir. |
| `run-gens` neden gen_000'dan başlıyor? | Her çağrı yeni zincir başlatır; kökte `gen_state.json` ya da `artifacts/gen0_run` varsa uyarı basılır ve mevcut paketlerin üzerine yazılır. Kaldığı yerden sürdürme (`--resume`) `orchestrator.multigen` durum saklamadığı için ertelendi; yeni koşu için ayrı `--root` kullanın. |

## ❓ SSS

<details>
<summary><b>Gerçek uçak mı, simülasyon mu?</b></summary>

%100 simülasyon: JSBSim (fizik) + PX4 SITL (otopilot). Gerçek donanım hedeflenmiyor; ama evrim çıktısı PX4 parametre yapısında olduğu için gerçek platforma taşınma yolu açık.
</details>

<details>
<summary><b>Neden gerçek PX4 SITL, doğrudan Python kontrolcü değil?</b></summary>
Şampiyon tasarımın kanıtı gerçek otopilot platformunda üretilmeli. Maliyetini dengelemek için iki kademeli huni kullanıyoruz: milyonluk eleme PX4 ikiziyle, on binlerce doğrulama gerçek PX4'le.
</details>

<details>
<summary><b>Başlangıç uçağı hangi jet olacak?</b></summary>
Tarama tamamlandı: <b>F-16</b> seçildi — adayların tek <code>PRODUCTION</code> kalite etiketli JSBSim modeli; 41 Mach-bağımlı aero fonksiyonu, tam gömülü FCS ve literatürde fiili referans statüsü. Rapor: [docs/jet_model_scan.md](docs/jet_model_scan.md).
</details>

<details>
<summary><b>Evrimsel optimizasyon mu, gradyan mı?</b></summary>
Gövdede gradyan tabanlı (AeroSandbox'ın doğal gücü), otopilotta kazanç+yapı evrimi (yarış mekanizması). İkisi nesil döngüsünde el sıkışır.
</details>

<details>
<summary><b>Kaç nesil sürecek?</b></summary>
Plateau kuralı: 3 ardışık nesilde <%0.05 iyileşme → dur. Tipik koşuda 10–20 nesil bekleniyor.
</details>

## 🙏 Teşekkürler

| Proje | Lisans | Rolü |
|-------|--------|------|
| [JSBSim](https://github.com/JSBSim-Team/jsbsim) | LGPL-2.1 | Fizik motoru |
| [AeroSandbox](https://github.com/peterdsharpe/AeroSandbox) | MIT | Gövde tasarımı + gradyan optimizasyonu |
| [PX4 Autopilot](https://github.com/PX4/PX4-Autopilot) | BSD-3-Clause | Gerçek otopilot, SITL |
| [px4-jsbsim-bridge](https://github.com/Jaeyoung-Lim/px4-jsbsim-bridge) | BSD-3-Clause | PX4 ↔ JSBSim köprüsü |
| [CasADi](https://github.com/casadi/casadi) | LGPL-2.1 | MPC altyapısı |
| [Apache Arrow](https://github.com/apache/arrow) | Apache-2.0 | Parquet telemetri |
| [Plotly](https://github.com/plotly/plotly.py) | MIT | Görselleştirme |
| [Mermaid](https://github.com/mermaid-js/mermaid) | MIT | Mimari şemalar |

Detay: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## 🤝 Katkı

10-agent iş akışı, sahiplik kuralları ve dal adları için [CONTRIBUTING.md](CONTRIBUTING.md). Kısa versiyon: **tek yazar**, **donmuş sözleşme**, **PR + QA kapısı**.

## 📚 Atıf

Bu projeyi araştırmanızda kullanırsanız [CITATION.cff](CITATION.cff) dosyasındaki bilgileri kullanın; GitHub'daki **Cite this repository** düğmesi BibTeX ve APA çıktısı verir.

## 📄 Lisans

[MIT](LICENSE) — üçüncü taraf bileşenler kendi lisanslarına tabidir ([bildirimler](THIRD_PARTY_NOTICES.md)).

---

<div align="center">

*evo_plane — uçak tasarımı değil, evrim.* 🛩️

</div>
