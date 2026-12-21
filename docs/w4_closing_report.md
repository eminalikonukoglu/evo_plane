# W4 Kapanış Raporu (2026-12-21) — sürüm 0.10.0

Kaynak plan: `docs/w4_five_agent_plan.md` (§8 başarı ölçütü). Dalga: 6 ajan
(A10, A7, A2, A4, A6, A5) + koordinatör; A5 oturumu API hatasıyla düşünce
koordinatör devraldı ve hız yasasını devre dışı bırakıp zincir 6'yı koştu.
Tüm sayılar aşağıdaki koşumların `flight_summaries.json` / `metrics.json` /
`gen_events.jsonl` dosyalarından okunmuştur.

## 1. Teslim tablosu

| Ajan | Teslim | Kanıt (disk, gitignored) | Doğrulama |
|------|--------|--------------------------|-----------|
| A10 | `flight_summary` şema 1.2.0: `failure_reasons` +3 kanonik etiket, opsiyonel `touchdown{agl_ft,sink_ms,vc_kt,timestamp}`; 48 yeni test (226→274); CI fresh-clone import dumanı; kanıt-tier `tests/data/proof/` | `docs/w4_a10_delivery.md` | pytest 274+, çift şema VALID |
| A7 | RCA kural 6–9 (`flare_speed_law`, `approach_energy_excess`, `lateral_energy_mgmt`, `shear_energy_mgmt`, `heavy_shear_crash`); ACTION_TABLE 16→28 aksiyon / 11 etiket | `artifacts/a7_w4/rca_evidence.json` | gen_000..004 RCA nonempty |
| A2 | `AirframeDesigner.optimize` gerçek (RCA ağırlığı → `optimizer.optimize_wing`; boş RCA'da uyumluluk yolu); K2: `_G_LIMIT` lazy import (tek kaynak `metrics.strategy.MAX_G_LIMIT`); `airframe/evolve.py` ACTION_TARGET_MAP 18 ayrık hedef | `artifacts/a2_w4/` | gradyan gerçek koşum (J %42,9 iyileşme, 9 iter) |
| A4 | Dürüst telemetri: AGL>100 ft G muafiyeti kaldırıldı (100 Hz CSV kafesinden `g_acc`), üç koşullu `_touchdown_step()`, `NEW_FAILURE_REASONS` kanonik + `touchdown` bloğu | `artifacts/a4_w4/{REPORT.md,battery.log}` | batarya **OVERALL: PASS** (m42_smoke, det_pair, m44_real_tel, g_m42, g_m44, predicate, schema_validation); CSV↔özet G fark 0,00e+00; determinizm sha eşit |
| A6 | Tier-2 gerçek koşum spike: `px4_sitl/{container_boot,mavlink_capture,_lazy,sitl}.py` (pymavlink lazy, `[sim]` extra) | `artifacts/a6_tier2_spike/` | boot 2,94 sn (TCP 4560); **53.804 MAVLink çerçeve / 90,02 sn / 0 parse hatası** (ATTITUDE 9.710, GLOBAL_POSITION_INT 6.360, LOCAL_POSITION_NED 5.206); RC=0 |
| A5 | İkiz yaklaşma hız yasası (WIP) → **zincir 5 çöküşü sonrası devre dışı** (`_VC_LAW_ENABLED=False`) | `px4_twin/controller.py`, commit `9e20afb`; sweep: `artifacts/a5_w4/` | bkz. §2–§3; ikiz doğrulama 29/29 |

Diğer: `10c5b3b` pyproject `[sim]` extra; `74b045e` PR #3 birleştirme (README,
CI matrisi, CITATION, docs/engineering); `c197d02` 7 bayat test-pini +
`channel_map._REFERENCE_GAIN_KEYS`; `d7eab20` PR #4 (README/CHANGELOG dürüst
yorum düzeltmesi); `9e20afb` A5 anahtarı.

## 2. Zincir 5 — ilk W4 ölçümü (başarısız, arşiv: `artifacts/arch_chain5/`)

Koşum: `run-gens --n 5 --count 20 --seed 43`, 342,22 sn, 0 hata.
Zincir 4'te 4 turda da 0 aksiyon uygulanmıştı; zincir 5 aksiyon hattının ilk
canlı koşumudur (9 uygulandı / 3 atlandı her turda; gradyan wing_area
28,09→29,64 m², açıklık 9,96→14 m).

| Nesil | Tam | Partial | Crash | MaxG p99 | Skor |
|-------|-----|---------|-------|----------|------|
| gen_000 (taban) | %35,00 (7/20) | 9 | 3 | 4,0206 | 0,2375 |
| gen_001 | %15,00 (3/20) | 0 | 17 | 5,4419 | 0,0250 |
| gen_002 | %15,00 (3/20) | 0 | 17 | 6,1321 | 0,0250 |
| gen_003 | %25,00 (5/20) | 0 | 15 | 8,4141 | 0,0750 |
| gen_004 | %10,00 (2/20) | 1 | 17 | 6,2886 | 0,0125 |

Kök neden: A5 hız yasası (`948ae66`). Faz ≥4'te `agl>150 ft` iken hız taşmasına
burun-yukarı bleed (max 0,06 rad), `agl<150 ft` iken burun-aşağı glide (max
0,04 rad); gaz PI'ı ve speedbrake eski faz hız hedeflerinde kaldığından yasa
uçağı yavaşlatamıyor, yalnız süzülmeyi dikleştiriyordu. Twin'li nesillerin
66 crash'i tek imzayla geldi: temas hızı 232–266 kt, batış 4,0–11,3 m/s
(ör. m44-000000: vc 246,4 kt / sink 5,68 m/s). Aksiyon `fw.approach_speed_kt`
150→136,5 düşürmesi taşmayı büyütüp kısır döngüyü besledi.

## 3. Onarım — A5 hız yasası devre dışı (`9e20afb`)

`px4_twin/controller.py`: `_VC_LAW_ENABLED = False`; `vc_ref` yalnız bu anahtar
açıkken üretiliyor, aksi halde `None` → `_pitch_setpoint(..., speed_ref=None)`
eski yolu bayt-bayt izler (W3-C twin davranışı). `DEFAULT_GAINS` içindeki
`fw_approach_speed_kt` korunur (GAIN_TARGET_MAP `_validate_map()` ve 12-kayıt
pinleri bozulmaz); yasa gaz hedefi uyumu + kapı-altı terim düzeltmesiyle ayrı
görevde yeniden açılacak. Doğrulama: pytest 279/279, ruff temiz,
`python -m px4_twin.verification` 29/29.

## 4. Zincir 6 — onarım sonrası

Koşum: `run-gens --n 5 --count 20 --seed 43`, 412,87 sn, 0 hata.

| Nesil | Tohum | Tam | Partial | Failure | Crash | MaxG p99 | Skor | Aksiyon (uyg/atla) |
|-------|-------|-----|---------|---------|-------|----------|------|--------------------|
| gen_000 | 43 | %35,00 (7/20) | 9 | 4 (crash 3, hard_landing 1) | 3 | 4,0206 | 0,2375 | — |
| gen_001 | 44 | %80,00 (16/20) | 2 | 2 (hard_landing 2) | **0** | 5,4419 | 0,3750 | 9 / 3 (+grad 26,8 sn) |
| gen_002 | 45 | %85,00 (17/20) | 3 | 0 | **0** | 6,1321 | 0,4125 | 5 / 2 |
| gen_003 | 46 | **%90,00 (18/20)** | 2 | 0 | **0** | 5,2863 | **0,4250** | 5 / 2 |
| gen_004 | 47 | %80,00 (16/20) | 4 | 0 | **0** | 5,6692 | 0,4000 | 2 / 0 |

- Şampiyon **gen_003 (skor 0,4250)**; gen_001→gen_002→gen_003 üç terfi;
  gen_004 adayı 0,4000 < 0,4250 → şampiyon korundu (tekrar-sarma).
  Plateau kararı: evolving; durma nedeni: completed.
- Uygulanan aksiyonlar (tur başına, `evolution_diff.json`): gen_001 — 5 kazanç
  (`fw_throttle_kp` 0.4→0.44, `fw_approach_speed_kt` 150→136.5, `fw_roll_head_kp`
  1→1.09, `fw_roll_rate_kp` 1→1.06, `fw_yaw_rate_kp` 0.5→0.52), 2 blok
  (`engine_out_recovery_guidance`, `flare_speed_law_guidance`), profil
  `approach.speed_margin_kt` 180→184.5, gradyan kanat (28,09→29,64 m²; 9,96→14 m);
  gen_002 — 3 kazanç (`fw_throttle_kp` 0.44, `fw_roll_head_kp` 1.09,
  `fw_roll_rate_kp` 1.06), profil 184.5→189, gradyan kanat; gen_003 — 3 kazanç
  (`fw_throttle_kp` 0.4→0.432, `fw_roll_head_kp` 1.09, `fw_roll_rate_kp` 1.06)
  + etkisiz `fw_approach_speed_kt` 136.5, `flare_speed_law_guidance` bloğu
  (profil devralındı 189); gen_004 — 2 kazanç (`fw_roll_head_kp` 1.09,
  `fw_roll_rate_kp` 1.06), profil devralındı.
- Partial kalıntılar: `goaround_abort` (+`shear_energy_unmanaged`), 2×
  `no_touchdown_float` (gen_004), 2 × `hard_landing` (gen_001, batış 1,17 ve
  1,38 m/s). Go-around kaynaklı partial'lar taban gen_000'de de var (7 kez).
- Timelapse final: `artifacts/preview_final/index.html` — 5 nesil, 4 panelin
  dördü de gerçek; nesil seçici + 0,6 sn/nesil morf.

## 5. Kontrol koşuları — tohum karıştırıcısı ayrıştırıldı

Zincirde her nesil farklı tohum kullanır (`seed + g`: 44, 45, 46, 47). Zincir
4'ün yorum hatasını (0 aksiyonla "gelişme") tekrarlamamak için, **aynı
tohumlarda aksiyonsuz taban** koşuldu: `run-gen0 --count 20 --seed {44..47}`
(aynı kod, A5 yasası kapalı; gen_000 == taban; senaryo havuzları evrilmiş
nesillerle birebir aynı — tek fark evrilmiş profildeki `approach.speed_kt`).

| Tohum | Kontrol (taban) tam | Kontrol MaxG p99 | Evrilmiş gen tam | Evrilmiş MaxG p99 | Fark | Başarısız→full / full→başarısız |
|-------|---------------------|------------------|------------------|-------------------|------|--------------------------------|
| 44 | %40,0 (8/20) | 3,4021 | gen_001 %80,0 | 5,4419 | **+40,0 puan** | 9 / 1 |
| 45 | %30,0 (6/20) | 8,0349 | gen_002 %85,0 | 6,1321 | **+55,0 puan** | 11 / 0 |
| 46 | %35,0 (7/20) | 7,1093 | gen_003 %90,0 | 5,2863 | **+55,0 puan** | 11 / 0 |
| 47 | %25,0 (5/20) | 3,4044 | gen_004 %80,0 | 5,6692 | **+55,0 puan** | 12 / 1 |
| **Toplam** | **26/80 = %32,5** (crash 10, hard_landing 3) | — | **67/80 = %83,75** (failure 2, crash 0) | — | **+51,25 puan** | 43 / 2 |

Yorum: aynı senaryolarda aksiyonsuz taban %25–40'ta kalırken evrilmiş adaylar
%80–90'a çıkıyor; fark tohum değişiminden gelmiyor, uygulanan aksiyonlardan
geliyor. Bu, W4'ün evrim iddiasının ilk kez aynı-tohum kontrollü kanıtıdır.

**Sınırlar (dürüst):**
- `evolve_generation` her turu taban tanımlardan türetir (`aircraft =
  AircraftDefinition.example()`, `autopilot = DEFAULT_AUTOPILOT_DEF` +
  o turun aksiyonları; `orchestrator/run0.py` satır ~1434/1460); nesiller arası
  devralınan tek şey profil zinciridir (`profile.json`). Yani gen_002–004
  "üst üste birikmiş kazançlar" değil, taban + o turun aksiyon setidir.
- `fw_approach_speed_kt` aksiyonu yasa kapalıyken etkisizdir (originating
  `fw.approach_speed_kt` hedefi); aksiyon bütçesinin bir kısmı boşa gidiyor.
- Max G p99 evrilmiş adaylarda 5,29–6,13 (kontrol 3,40–8,03); hedef ≤3,0
  hiçbir nesilde yok. Dürüst G ölçümü (A4) yükü görünür kıldı.
- Tek zincir, nesil başına 20 senaryo (kontrol dahil 180 uçuş); istatistiksel
  güvene değil, aynı-tohum kontrollü farka dayanır.

## 6. W4 başarı ölçütü değerlendirmesi (plan §8)

| Ölçüt | Durum | Kanıt |
|-------|-------|-------|
| Zincir ort. tam başarı ≥%80 | **KISMEN** — zincir 6 tüm-nesil ort. %74,0 (gen_000 tabanı %35 dahil); evrilmiş 4 nesil ort. %83,75, dördü de ≥%80; aynı-tohum taban kontrolü %32,5 | bu rapor §4–§5 |
| ≥1 turda ≥3 aksiyon uygulanmış | **EVET** — gen_001 9, gen_002 5, gen_003 5 uygulandı | `artifacts/gen{1..4}_run/evolution_diff.json` |
| Özet–CSV G çapraz doğrulaması tam | **EVET** — A4 bataryası OVERALL PASS | `artifacts/a4_w4/battery.log` |
| Tier-2'de ≥1 gerçek PX4 telemetrisi | **EVET** (spike) — 53.804 çerçeve / 90,02 sn, 0 parse hatası; toplu Tier-2 doğrulaması hâlâ yok | `artifacts/a6_tier2_spike/` |

Sonuç: 4 ölçütten 3'ü tam sağlandı; "zincir ortalaması ≥%80" ölçütü taban
nesli dahil edildiğinde sağlanmadı (%74), evrilmiş nesiller bazında sağlandı
(%83,75). W4 hedefi %80'e ulaşmak için kalan iş: `goaround_abort` /
`no_touchdown_float` partial'ları (hız yasasının doğru tasarımı) ve hard_landing
eşiği.

## 7. Kalan işler

1. A5 hız yasasının doğru tasarımı: gaz hedefi + referans uyumu (gaz PI'ı
   yaklaşma referansını takip etmeli), kapı-altı pitch-down terimi kaldırma;
   yasa açılınca `fw_approach_speed_kt` aksiyonu anlam kazanır.
2. Kazanç/gövde devrinin nesiller arası birikmesi (evolve_generation taban
   yerine şampiyon tanımından başlasın) — ayrı karar.
3. max G ≤ 3,0 hedefi (flare/çekiliş yükü; dürüst G ile artık ölçülebilir).
4. Tier-2 toplu doğrulama koşuları (A6 spike altyapısı hazır).
5. `profile.approach_speed` hedefi `approach.speed_margin_kt` adıyla
   eşlenmiyor (a3 bilinçli notu; aksiyon tablosunda skipped).
