# px4_twin — PX4 İkizi (A5)

Şampiyon PX4 kontrol yasalarının **yüksek sadakatli hızlı Python replikası**
(plan.md §2 karar 18). Gerçek PX4 SITL uçuş başına pahalı olduğundan Tier-1'de
senaryo havuzu ikizle uçurulur; sınırda kalanlar Tier-2'de gerçek PX4 SITL ile
doğrulanır — **iki kademeli huni** (plan.md §4). Hedef: ~1M koşu hızını korurken
elemeyi gerçekçi tutmak (plan.md §10 bütçe tablosu).

**Sahiplik:** A5 — bu klasöre yalnızca A5 yazar (`contracts/OWNERSHIP.toml`,
plan.md §14.2). Tüketiciler: A4 (JSBSim Koşumcu), A6 (PX4 SITL Katmanı);
A1 salt okur.

## Modüller

| Dosya | İçerik | Durum |
|---|---|---|
| `controller.py` | `PX4Twin`: sözleşme kaydı + **gerçek `step`** (PID kaskadı) | **Tam işlevsel (Faz 1)** |
| `channel_map.py` | `F16_CHANNEL_MAP` (10 gerçek f16 FCS kanalı) + `validate_mapping` + `bypass_report` | **Tam işlevsel** |
| `evolve.py` | RCA→otopilot: `GAIN_TARGET_MAP` + `apply_gain_actions` + `roundtrip_def` | **Tam işlevsel (Faz 2)** |
| `utils.py` | `saturation`, `slew_limiter`, `pid_step`, `wrap_angle_deg` | **Tam işlevsel** |
| `verification.py` | Sentetik bitki doğrulaması (`python -m px4_twin.verification`) | **Tam işlevsel** |
| `_lazy.py` | `require_casadi()` — CasADi tembel yükleme | Canlı |

Kaldırım kuralı: çekirdek modüller **yalnızca stdlib** kullanır; numpy/casadi
pakete import edilmez (istemci kuralı). CasADi gerektiren MPC/uyarlamalı
hesaplar yalnızca `_lazy.require_casadi()` üzerinden, çağrı anında yüklenir
(plan.md §2 karar 20).

## f16 Kanal Haritası (jet_model_scan.md §4 Risk 1 çözümü)

f16'nın gömülü FCS'i (roll-rate PID, g-load düzeltme, hız kompansiyonu) PX4
komut zinciriyle çakışabilir; ikiz bu nedenle **`fcs/*-cmd-norm` seviyesinde**
sürülür. `px4_twin/channel_map.py` bu eşlemeyi taşır. Kanal adları ve gömülü
bileşenler JSBSim master `aircraft/f16/f16.xml` `<flight_control>` bölümünden
ham XML düzeyinde doğrulanmıştır (**10 `<channel>`**; 2026-12-17). PX4
tarafı: çekirdek eksenler `actuator_controls_0` grubu ([0] roll, [1] pitch,
[2] yaw, [3] throttle — mc/fw ortak kanon); yardımcı fonksiyon adları PX4
release/1.14 `src/lib/mixer_module/output_functions.yaml`'dan doğrulanmıştır
(`Landing_Gear`=400, `Landing_Gear_Wheel`=440).

| XML `<channel>` | İkizin yazdığı/izlediği özellik | Rol | PX4 topic | Gömülü yasa riski |
|---|---|---|---|---|
| Roll | `fcs/aileron-cmd-norm` | ROLL | `actuator_controls_0[0]` | **Yüksek** — `roll-rate-pid` + `aileron-speed-compensated`; flaperon ayrı kanal değil (TEF ile karışır) |
| Pitch | `fcs/elevator-cmd-norm` | PITCH | `actuator_controls_0[1]` | **Yüksek** — `g-load-pid` + `n-pilot-z-correction` (g-load düzeltme), alpha/G limiter, `pitch-scheduler` (hız kompansiyonu) |
| Yaw | `fcs/rudder-cmd-norm` | YAW | `actuator_controls_0[2]` | **Yüksek** — `yaw-load-pid` + `yaw-scheduler`; rudder trim ayrı kanal değil (`fcs/yaw-trim-cmd-norm` girdisi) |
| Landing Gear | `fcs/steer-cmd-norm` | GEAR_STEER | `Landing_Gear_Wheel` (fonksiyon 440) | Düşük — hıza bağlı açı planlaması açık-döngü; takım komutu `gear/gear-cmd-norm` → `Landing_Gear` (400) |
| Throttle | `fcs/throttle-cmd-norm` | THROTTLE | `actuator_controls_0[3]` | Yok — düz normalleştirme, gömülü kapalı-döngü yasa yok |
| Speedbrake | `fcs/speedbrake-cmd-norm` | SPEEDBRAKE | yedek slot (Faz 1'de kilitlenir) | Orta — `speedbrake-alpha-limiter` otomatiği komutu kesebilir |
| Flaps (TEF) | `fcs/tef-pos-norm` (izleme) | FLAP | yok — sürülemez | **Yüksek** — gear-wow ile otomatik; harici komut özelliği yok |
| Leading Edge Flap | `fcs/lef-pos-norm` (izleme) | FLAP | yok — sürülemez | **Yüksek** — AoA/Mach otomatik planlama; harici komut yok |
| Hook | `fcs/hook-pos-norm` | SERVICE | yok — uçuş-kontrol dışı | Yok |
| Canopy | `fcs/canopy-pos-norm` | SERVICE | yok — uçuş-kontrol dışı | Yok |

Notlar:

- Gerçek XML'de "flaperon" ve "rudder trim" ayrı kanal değildir: flaperon
  karışımı Roll kanalının içinde, rudder trim Yaw kanalının girdisindedir.
- `Hook`/`Canopy` gerçek XML kanallarıdır ama uçuş-kontrol aktüatörü
  değildir; `FcsRole.SERVICE` bu yüzden enum'a eklendi (görev listesindeki
  7 rol + gerçek veri önceliği).
- `drivable=False` kanallarda (TEF/LEF/Hook/Canopy) ikiz komut üretmez;
  A6 köprüsü salt-okunur izler.
- Risk 1'in tam karar metni `bypass_report()` çıktısıdır; kanal kapsamı
  denetimi `validate_mapping()` ile yapılır:

```python
from px4_twin.channel_map import F16_CHANNEL_MAP, validate_mapping, bypass_report

len(F16_CHANNEL_MAP.actuators)                                # 10 (gerçek XML kanal sayısı)
issues = validate_mapping(F16_CHANNEL_MAP, autopilot_def)     # eksik/fazla kanal raporu (Türkçe)
print(bypass_report())                                        # Risk 1 karar metni
```

## Sözleşme: `autopilot_def` v1.0.0

`PX4Twin` alanları `contracts/schemas/autopilot_def.schema.json` ile birebir
eşleşir (plan.md §14.3-3); şemadaki iç içe `structure.blocks` düz
`structure_blocks` listesine açılır. Zorunlu alanlar: `name`, `generation`,
`family`, `source`; opsiyonel: `gains`, `structure`.

```python
from px4_twin.controller import PX4Twin

t = PX4Twin.from_definition({
    "name": "px4_twin_champion_g000",
    "generation": 0,
    "family": "px4_param",
    "source": "twin",
    "gains": {"mc_roll_p": 0.4, "mc_pitch_p": 0.5},
    "structure": {"blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"]},
})
assert t.to_definition() == <yukarıdaki sözlük>   # gidiş-dönüş birebir
```

Doğrulama hataları Türkçe `ValueError` olarak yükselir: zorunlu alan eksikse
`KeyError` yakalanıp kurulum ipuçlu mesaja çevrilir; `family`/`source` şema
enum'larıyla, `generation >= 0` ve `structure.blocks` (`minItems: 1`) şema
kısıtlarıyla denetlenir. `to_definition()` çıktısında `structure` alanı
yalnızca bloklar doluyken yazılır (boş liste şemanın `minItems: 1`
kısıtını ihlal ederdi).

## Kazanç Aksiyonu Uygulaması (RCA → autopilot_def — Faz 2)

`px4_twin/evolve.py`, plan.md §4/§7 zincirinin **otopilot bacağını** kapatır.
A7 `recommend` kök neden kanıtından `EvolutionAction` listesi üretir; A2
gövde hedeflerini uygular (airframe/evolve.py); bu modül otopilot
hedeflerini **gerçekten** `autopilot_def` sözleşmesine yazar ve sonucu
ikizin kendisiyle kanıtlar:

```
RCA (metrics.engine) → aksiyon (metrics.actions)
    → gövde (A2: airframe/evolve.py)  +  otopilot (A5: px4_twin/evolve.py)
        → PX4Twin.from_definition → validate_mapping [] → step() dumanı (10 adım)
```

### Eşleme tablosu (`GAIN_TARGET_MAP`)

Anahtar adları `DEFAULT_GAINS`'ten doğrulanmıştır; A7'nin çağrıştırdığı
anahtar ikizde yoksa **en yakın gerçek anahtar** seçilir ve gerekçesi
tablodadır (`roundtrip_def`'in `gains_delta` kanıtı seçimin fiilen etkili
olduğunu gösterir):

| A7 hedefi | autopilot_def karşılığı | Tür | Seçim gerekçesi |
|---|---|---|---|
| `roll_pid.kp` | `gains["fw_roll_rate_kp"]` | kazanç (canlı) | A7 gerekçesi "iç döngü yan kanal kazancı" — ikizde bu p rate PID'sidir (cmd per rad/s); `controller._gain("fw_roll_rate_kp")` |
| `heading_pid.kp` | `gains["fw_roll_head_kp"]` | kazanç (canlı) | A7'nin çağrıştırdığı `fw_heading_kp` **yok**; rota takibinin gerçek dış döngü kazancı rota hatasını bank setpoint'ine çeviren `fw_roll_head_kp`'dir (`fw_yaw_head_kp` yalnız rudder koordinasyon SP'si üretir, takip döngüsü değildir); `controller._gain("fw_roll_head_kp")` |
| `yaw_pid.kp` | `gains["fw_yaw_rate_kp"]` | kazanç (canlı) | r rate döngüsü (havada yaw damper; yerde steer kanalı ayrıdır ve A7 hedefi değildir); `controller._gain("fw_yaw_rate_kp")` |
| `throttle_pid.kp` | `gains["fw_throttle_kp"]` | kazanç (canlı) | hız hattı PI'nin P kazancı — anahtar birebir (A4 Gen-0 tanımının taşıdığı hız kazancı); `controller._gain("fw_throttle_kp")` |
| `flare_pid.kp` | `gains["fw_pitch_vs_kp"]` | kazanç (canlı) | ikizde **ayrı flare PID'i yok** (flare = Faz-5 glideslope + VS yasası, `_THETA_CLAMP[5]`); A7 gerekçesi "oturma hızı kontrolü"nün fiilî taşıyıcısı VS geri besleme kazancıdır — arttıkça dalış hızı pitch setpoint'ini daha agresif yukarı iter; `controller._gain("fw_pitch_vs_kp")` |
| `fw.approach_speed_kt` | `gains["fw_approach_speed_kt"]` | kazanç (canlı) | A7 `flare_speed_law` DECREASE hedefi → yaklaşma-hız referansı tabanı (kt; DEFAULT_GAINS 150.0); `controller._approach_speed_ref` bu kazancı `controller._gain("fw_approach_speed_kt")` ile okur (W9-B4) |
| `engine_out.recovery_block` | `structure.blocks += "engine_out_recovery_guidance"` | yapı | plan.md karar 12: blok listesi yapı evriminin sözleşme taşıyıcısıdır; şemada `structure.blocks` **mevcuttur**, sözleşmeye dokunulmaz |
| `flare.trigger_altitude_m` | `structure.blocks += "flare_trigger_phase_gate"` | yapı | flare tetik irtifası faz kapısı bloğu olarak taşınır; `DEFAULT_GAINS`'te sayısal karşılığı YOK (uydurulmadı — pending blok taşıyıcısı) |
| `flare.speed_law_block` | `structure.blocks += "flare_speed_law_guidance"` | yapı | flare penceresi yaklaşma-hız yasası bloğu; `'guidance'` yapısal belirteçli, `validate_mapping` temiz |
| `engine_out.glide_profile` | — (skip) | görev | A7 tablosunda türü **MISSION_PROFILE**: süzülme profili görev tanımıdır; A3 üretir, A1 onaylar. Hedef dizgesi `engine_out.*` önekli olsa bile sahiplik A7 türünden okunur |
| `approach.speed_margin_kt` | — (skip) | görev | A3/A1 sahipliği |
| `profile.approach_speed` | — (skip) | görev | A3 `apply_profile_actions` bacağı (YAKLAŞMA hızı ±5 kt × ağırlık × step_scale, bant 40-200 kt) |

**Canlı okuma kanıtı:** `GAIN_TARGET_MAP`'teki altı kazanç anahtarının tamamı
`controller.py` içinde `_gain("<anahtar>")` ile gerçekten okunur;
`tests/test_live_actions.py` bunu kaynak taramasıyla doğrular (ölü/uydurma
anahtar yok). `coverage_table()` kazanç satırlarının `detail` alanına
"(controller._gain canlı okur)" notunu ekler. W9-B2'de `yaw_pid.kp`
(`fw_yaw_rate_kp`), `fw.approach_speed_kt` (`fw_approach_speed_kt`) ve
`flare_pid.kp` (`fw_pitch_vs_kp`) canlı okuma zincirine bağlanmıştır.

Yapı blok adları bilinçli olarak `channel_map` yapısal belirteçlerini
("guidance"/"phase") taşır: `validate_mapping` bu adlara FAZLA/UYARI
bulgusu üretmez, kanal kapsamı kanıtı temiz kalır. Bloğun **davranışsal**
gerçeklenmesi ikizde Faz 2+ işidir; bugün sözleşme taşıyıcısı (blok adı)
yazılır. Gövde hedefleri (`wing.area`, `landing_gear.height`,
`tail.volume_ratio`, `rudder.area`, `payload.margin_kg`) haritada bilinçli
YOKTUR — A2'nin `ACTION_TARGET_MAP` kapsamıdır; `coverage_table()` tüm A7
tablosunu her iki sahiplikle birlikte listeler.

### Adım boyu ve kazanç pozitifliği

- **Çarpımsal adım:** `signed_step = yön × ağırlık × %10 × step_scale`
  (`GAIN_STEP_FRACTION = 0.10`; `step_scale` varsayılan 1.0 — W9-B2). Birincil
  aksiyon (w=0.90) step_scale=1'de ±%9, yardımcı (w=0.40) ±%4 etkir.
  Gerekçe: (1) kazanç duyarlılığı geometriden yüksek — tek nesilde büyük
  adım aşım/salınım/doyum eşiği gibi tepki karakterini değiştirip Monte
  Carlo sinyalini boğar; (2) PX4 tuner pratiği: evrim döngüsü ince-ayar
  rejimindedir (%5-10 bandı); (3) kötü adım sonraki nesilde ters yönde
  küçük adımla düzeltilebilir.
- **Adım çarpanı (`step_scale`, W9-B2):** A7 `adapt_actions` durgunluk boost
  merdivenini (×1/×2/×3/×4) `AdaptiveActions.step_scale` ile bu katmana
  geçirir; `evolve_generation` → `apply_gain_actions(..., step_scale=)`.
  Aynı kaynak tanımdan `fw_roll_head_kp` (w=0.90): ×1 → 1.09, ×2 → 1.18,
  ×3 → 1.27, ×4 → 1.36 (kesin artan). **Güvenlik bandı:**
  `step_scale ∈ [MIN_STEP_SCALE, MAX_STEP_SCALE] = [0.25, 4.0]` (dışı/sonlu
  değil/bool-dizge `ValueError`/`TypeError`); etkili adım tavanı
  `|signed_step| ≤ MAX_ABS_SIGNED_STEP = 0.40` (±%40; weight ≤ 1, %10, ×4 ile
  zaten en fazla ±%40 — aşım `ValueError`). Clamp yoktur; değer her adımda
  ≥ 0.60 × kazanç > 0 kalır.
- **Malzemeleme:** hedef kazanç anahtarı sözleşmede yoksa `DEFAULT_GAINS`
  değerinden türetilir ve sözleşmeye **yazılır** (`from_default=True`);
  yoksa değişiklik ikiz koşumunda görünmez olurdu (ikiz eksik anahtarı
  varsayılanla uçurur).
- **Pozitiflik:** pozitif kazanç × (1 ± 0.40) her zaman pozitiftir
  (değişmez `RuntimeError` ile savunulur). `gains`'te 0/negatif gelen
  hedef kazancı **dokunulmaz** ve `skipped`'e gerekçeyle düşer — çarpımsal
  yasa sıfırı hareket ettiremez, negatif kazanç polarite bozar.
- **İdempotency:** aynı blok ikinci kez istenirse skip (gerekçeyle);
  aksiyonlar sırayla uygulanır, aynı hedefe ikinci aksiyon birincinin
  çıktısı üzerinden hesaplanır (`recommend` birleşmesi zaten tek
  aksiyonda toplar).
- **Kimlik:** `name`/`generation`/`family`/`source` korunur; nesil artışı
  çağırana (A1) aittir. Girdi sözleşmesi değiştirilmez.

### Gerçek kanıt (2026-12-17 koşumu)

Beş kök neden birleşik girdi (success_rate 0.97) → `recommend` 12
aksiyon verir (5 gövde, 5 kazanç, 2 yapı); otopilot bacağı:

```python
from metrics.actions import recommend
from px4_twin import apply_gain_actions, roundtrip_def

base_def = {
    "name": "px4_twin_champion_g000", "generation": 0,
    "family": "px4_param", "source": "twin",
    "gains": {"fw_throttle_kp": 0.001, "steer_kp": 3.2, "speedbrake_kp": 0.1},
    "structure": {"blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"]},
}
actions = recommend({
    "root_causes": ["tracking", "flare", "wind_shear", "engine_out", "crosswind"],
    "success_rate": 0.97,
})
result = apply_gain_actions(base_def, actions)
proof = roundtrip_def(base_def, result.definition)
assert proof["ok"]
```

Uygulama kaydı (`result`):

```
gain  flare_pid.kp               -> fw_pitch_vs_kp   0.0022 -> 0.002398 (w=0.90, +%9, from_default)
gain  roll_pid.kp                -> fw_roll_rate_kp  1.0    -> 1.09    (w=0.90, +%9, from_default)
gain  yaw_pid.kp                 -> fw_yaw_rate_kp   0.5    -> 0.54    (w=0.80, +%8, from_default)
gain  heading_pid.kp             -> fw_roll_head_kp  1.0    -> 1.06    (w=0.60, +%6, from_default)
gain  throttle_pid.kp            -> fw_throttle_kp   0.001  -> 0.00106 (w=0.60, +%6, sözleşmede vardı)
block engine_out.recovery_block  += engine_out_recovery_guidance
block flare.trigger_altitude_m   += flare_trigger_phase_gate
skip  tail.volume_ratio / rudder.area / wing.area  → gövde A2 sahipliği
skip  approach.speed_margin_kt / engine_out.glide_profile → görev A3/A1
```

`roundtrip_def` kanıtı (`proof["ok"] == True`): gidiş-dönüş birebir
(before/after), `gains_delta` 5 anahtar, `blocks_added` 2 blok,
`validate_findings == []` (ham), `validate_effective_findings == []`
(DEFAULT_GAINS birleştirmeli — ikiz koşumda eksik anahtarı varsayılanla
tamamladığı için kanal kapsamı kanıtı etkin sette aranır), duman:
**10 adım / NaN 0 / aralık ihlali 0** (yer → seyir → yaklaşma → iniş
dilimleri, 6 kanalın tamamı).

Sıfır/negatif kazanç ve DECREASE-yapı korumaları da kanıtlandı:
`fw_yaw_rate_kp: 0.0` ve `-0.5` girişlerinde kazanç dokunulmadan
`skipped`'e düşer (gerekçe: "çarpımsal adım pozitifliği bozar");
`structure` DECREASE aksiyonu "blok çıkarma Faz 2+ kararı bekler" ile
skip olur.

## Kontrol Yardımcıları (bugün test edilebilir)

```python
from px4_twin.utils import pid_step, saturation, slew_limiter, wrap_angle_deg

saturation(1.7, -1.0, 1.0)              # 1.0
slew_limiter(0.0, 10.0, 2.0, 1.0)       # 2.0  (rate*dt tavan adım)
slew_limiter(2.0, 1.0, 2.0, 1.0)        # 1.0  (ini yönü simetrik)
u, err, integ = pid_step(1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.1)
                                        # (1.0, 1.0, 0.1); integral ±limit clamp'li
wrap_angle_deg(190.0)                  # -170.0; +180 → -180'e sarar ([-180, 180))
```

Hepsi saf (yan etkisiz) fonksiyonlardır; `pid_step` durumunu
`(u, yeni_error, yeni_integral)` dönüşüyle çağırana taşır ve `dt <= 0`'da
`ValueError` yükseltir.

## Gerçek step() (Faz 1 — A5 doğrulaması)

`PX4Twin.step(state, dt)` artık stub değil: sabit kanat PX4 zincirinin
Python replikasını 100 Hz'de çalıştırır ve **6 sürülebilir kanala normalize
komut** döndürür (`{kanal_adı: değer}`; değerler [-1,1], throttle [0,1]).
A4 tarafında dönüş, `_write(fdm, kanal, değer)` ile fdm'e yazılmaya hazırdır.

### Mimari: dıştan içe kaskad

```
faz profili / set_targets  ──►  position_ctrl: theta_sp (alt+hdot, faz clamp'li
                               + setpoint sürüklemesi 0.06 rad/s, flare'de 0.144)
speed hattı : thr = faz_tabanı + hız PI
attitude_ctrl: phi_sp = clamp(head_P + xtk_PD + head_I, ±0.20)
               (rota PI + enine-iz PD kaskadı — bkz. "Lateral yasa" bölümü)
               (theta_sp, phi_sp) ──► tutum PID'leri (pid_step) ──► p/q rate SP
rate_ctrl    : filtreli p/q/r tahmini (tutum farkı, tau=0.12 sn LPF)
               ──► rate PID'leri (pid_step) ──► yüzey komutları
mixer        : kanal doygunlukları + slew limiter + son saturasyon
```

* Girdi sözleşmesi: `state` anahtarları A4'ün 100 Hz çağrısıyla birebir
  (`STATE_KEYS`: t, alt, agl, vt, vc, hdot, phi, theta, psi, phase).
* Durumda p/q/r gelmediği için rate'ler tutum açılarının filtreli sonlu
  farkıyla türetilir; geçen gerçek süre `state["t"]` farkından okunur
  (A4'ün 100 Hz çağrıları 120 Hz fizikte düzensiz aralıklıdır, `dt` sabit
  geçilir). İlk adımda türev darbesi yoktur.
* Yerde (agl<5.6 ft, t>1 sn): burun tekeri PD yönlendirme (steer) + derotasyon;
  havada: rudder yaw damper. Ayrıca `set_targets(...)` override katmanı ve
  `reset()` (integral/önceki-komut/rate durumu) mevcuttur.

### Komut polaritesi — ampirik prob (2026-12-17, JSBSim f16, repo dışı)

| Kanal | Komut işareti | Prob gözlemi (±0.2 cmd, 350 kt, 2 sn) |
|---|---|---|
| `fcs/elevator-cmd-norm` | **+ = burun AŞAĞI** | dq = −0.106 rad/s, dθ = −0.157 rad |
| `fcs/aileron-cmd-norm` | **+ = sağa yatış** | dp = +0.514 rad/s, dφ = +0.697 rad |
| `fcs/rudder-cmd-norm` | **+ = SOLA yaw** (gömülü yasa ters çevirir) | dψ = −0.0045 rad (±0.05 @ 300 kt) |
| `fcs/steer-cmd-norm` (yerde) | **+ = sağa dönüş** | dψ = +4.68 rad / 6 sn @ 0.3 cmd |

Önemli bulgu: Gen-0 taban yasasının pitch sönüm terimi (−kd·q) bu polarite
altında **antisönüm** üretir; ikiz prob-doğrulanmış işaretle (+kd·q_est)
yazar. Bu fark "Gen-0 v2" davranış değişiminin parçasıdır.

### Kazanç kaynağı

Kazançlar `self.gains`'ten (autopilot_def sözleşmesi) okunur; eksik anahtar
`DEFAULT_GAINS` Gen-0 varsayılanına düşer:

| Anahtar | Gen-0 varsayılan | Birim | Blok |
|---|---|---|---|
| `fw_pitch_alt_kp` | 0.00045 | rad/ft | position_ctrl |
| `fw_pitch_vs_kp` | 0.0022 | rad/(fps) | position_ctrl |
| `fw_pitch_att_kp` / `_ki` | 2.2 / 0.0 | rad/s per rad | attitude_ctrl |
| `fw_pitch_rate_kp` | 1.5 | cmd per rad/s | rate_ctrl |
| `fw_roll_att_kp` / `_ki` | 2.2 / 0.25 | rad/s per rad, per rad·sn | attitude_ctrl |
| `fw_roll_rate_kp` | 1.0 | cmd per rad/s | rate_ctrl |
| `fw_roll_head_kp` / `_ki` | 1.0 / 0.15 | rad bank per rad, per rad·sn | attitude_ctrl |
| `fw_roll_xtk_kp` / `_ki` / `_kd` | 0.004 / 0.00001 / 0.08 | rad bank per m, per m·sn, per (m/sn) | attitude_ctrl (cross_m) |
| `fw_yaw_head_kp` | 0.4 | rad/s SP per rad | attitude_ctrl |
| `fw_yaw_rate_kp` / `_ki` | 0.5 / 0.0 | cmd per rad/s, per rad | rate_ctrl |
| `steer_kp` / `steer_kd` | 3.2 / 1.0 | cmd per rad / per rad/s | GEAR_STEER |
| `steer_ki` / `steer_kcross` / `steer_kcross_ki` | 0.8 / 0.020 / 0.0005 | cmd per rad·sn, per m, per m·sn | GEAR_STEER |
| `fw_throttle_kp` / `_ki` | 0.001 / 0.0004 | cmd per fps / fps·sn | THROTTLE |
| `speedbrake_kp` | 0.1 | deploy kesri per kt aşırı hız | SPEEDBRAKE |

Notlar: A4'ün donmuş Gen-0 tanımı yalnız `fw_throttle_kp`, `steer_kp`,
`speedbrake_kp` taşır — diğer eksenler DEFAULT_GAINS ile uçar (bilinçli
Gen-0 kararı; evrim kazanç anahtarlarını genişlettikçe ikiz doğrudan
kullanır). Anahtar adları `validate_mapping` rol takma adlarıyla uyumludur:
tam dağarcıklı bir tanım `validate_mapping == []` verir. Motor arıza/derate
bilgisi ikiz durumunda taşınmadığından itki tavanı askeri güçtür (0.5).

### Lateral yasa (runway_exit RCA'sı — 2026-12-18 gece koşumu)

Gen-0 dış döngü `phi_sp = clamp(kp·psi_err, ±0.20)` idi: **P-only**. Runway
exit'in havadaki kökü budur — yatay rüzgâr ve aileron trim sapması KALICI
durumlardır; P-only döngü bunları komuta çevirip hatayı sıfırlayamaz
("P-only leaves bias"). Yeni kaskad:

```
psi_err ──► head_P (kp=1.0) ─────────────┐
psi_err ──► LPF(2 sn) ──► head_I (ki=0.15, kıskaç ±0.10 rad,┤
                          bank kıskacında donar)             ├─► phi_sp (±0.20)
cross_m ──► xtk PD (kp=0.004, kd=0.08) ───┘                  │
cross_m ──► LPF ──► xtk_I (ki=1e-5, ±4000 m·sn)              │
phi ──► att PI (kp=2.2, ki=0.25) ──► p SP ──► roll rate PID ─┘
```

* **NPFG ayrımı:** `cross_m` geldiğinde rota integrali DONAR (kapalı-crab
  meşrudur; rota hatasının kalıcı olması ZORUNLUDUR — rüzgâr crab açısı
  ister). Kalıcı yanal sapmayı enine-iz integrali nil'ler. İki integralin
  birbirini boğuşması sentetik N vakasında kanıtlandı: head-I doyumu
  cross'u 6.2 m'de kilitliyordu; ayrımda 1.3 m'e iner.
* **Yerde aynı ayrım:** `cross_m` + yerdeyken psi integrali donar;
  `steer_kcross_ki` (0.0005 cmd/(m·sn), kıskaç ±200 m·sn) kalıcı yanal
  itkini burun tekeri trimiyle taşır (sentetik Q vakası: 10 m ofset +
  0.15 m/s itki → 60 sn'de ~1 m, 180 sn'de 0.06 m).
* **Integral disiplini:** faz geçişlerinde lateral integraller
  SIFIRLANMAZ (flare penceresinde silinen crab trimi batışı +1.5 m/s
  artırıp m42-000001'i çökertmişti); `steer_ground` yalnız
  `reset()`'te sıfırlanır, kalkışta öğrenilen trim iniş yuvarlanmasına
  taşınır. Integral GİRDİLERİ (psi/att/crab hatası) 2 sn LPF'den geçer —
  sensör gürültüsünün integral random-walk'ı bastırılır (m42-000002:
  filtresiz kabuk integrali seyirde +0.27 m/s sürüklenme besliyordu).
* **Sadakat ekleri:** pitch setpoint sürüklemesi (0.06 rad/s, son 60 ft'te
  0.144 — taban otopilotun kanıtlanmış `theta_s` yumuşatması) ve
  `fw_pitch_rate_kp` 1.0→1.5 + rate LPF 0.20→0.12 sn: flare bandındaki
  θ takip hatasını taban-autopilot mertebesine indirir (GA eşiği altına
  pencere batışı — diag_after3/4 kanıtı).

**`cross_m` sözleşmesi (A4'e tek satırlık istek):** A4'ün `_twin_state`
izdüşümü test-pinned 10 `STATE_KEYS` taşır ve `"cross"` anahtarını düşürür.
İkiz `state["cross_m"]`'i İSTEĞE BAĞLI okur (`_read_cross_m`): anahtar
gelmezse yasa doğal olarak rota-hat hattına düşer (bugünkü durum), gelir
enine-iz döngüsü devreye girer. A4 tarafında `"cross_m":
m.get("cross", 0.0)` benzeri tek satır yeterlidir; kötü/bozuk değerler
sessiz düşer, `ValueError` kilidine itmez (doğrulama P-savunma vakası).

### Sentetik bitki sonuçları (`python -m px4_twin.verification`, 2026-12-18)

1. derece bitkiler (polariteler prob kaynaklı), 100 Hz, tüm vakalarda slew
ihlali 0 / NaN 0 / sınır ihlali 0:

| Vaka | Ölçüt | Değer | Eşik |
|---|---|---|---|
| A roll 0.25 rad | kalıcı hata | 0.0000 rad | ≤ 0.005 |
| A roll | aşım | 0.0000 rad | ≤ 0.080 |
| B pitch 0.10 rad | kalıcı hata | 0.0000 rad | ≤ 0.005 |
| B pitch | aşım | 0.0000 rad | ≤ 0.050 |
| C rota +0.3 rad | kalıcı hata | 0.0000 rad | ≤ 0.020 |
| C rota | aşım | 0.0113 rad | ≤ 0.050 |
| D hız 460 fps | kalıcı hata | 0.4668 fps | ≤ 2.0 |
| E irtifa 9000→12000 ft | kalıcı hata | 71.11 ft (yapısal: trim θ/kp_alt) | ≤ 100 |
| E irtifa | aşım | 0.0 ft | ≤ 150 |
| F yerde steer +0.1 rad | kalıcı hata | 0.0000 rad | ≤ 0.005 |
| M rota-PI + kalıcı yaw sapması (bias 0.010 rad/s) | kalıcı hata | 0.0000 rad | ≤ 0.005 |
| M rota-bias | aşım | 0.0458 rad | ≤ 0.050 |
| N enine-iz PD (cross_m beslemeli, 30 m + 0.5 m/s) | cross kalıntısı | 1.33 m | ≤ 2.0 |
| O yedek-hat (cross_m OKUNMAZ anahtar) | sürüklenme belirgin (≥20 m) | evet | — |
| P bozuk cross_m (dizge/bool/NaN/1e9/inf) | sessiz düşüş + birebir çıktı | evet | — |
| Q yerde merkez-hat (10 m + 0.15 m/s) | cross kalıntısı | 1.05 m | ≤ 1.5 |
| I denetim | slew/NaN/sınır ihlali | 0 / 0 / 0 | = 0 |
| J sözleşme | from→to dönüşümü + `validate_mapping` | birebir / `[]` | — |
| K kazanç | def kazancı fiilen etkili | evet | — |
| L alias | reset sonrası dönen sözlük korunur | evet | — |
| G/H koruma | NaN/inf/dt → Türkçe `ValueError` | evet | — |

Özet: **29/29 PASS** (23 eski vaka + M/N/O/P/Q lateral ailesi ve L/P
sözleşme vakaları). Roll/pitch kaskadı rate-geribeslemesiyle 1. derece
overdamped yerleşir (aşım ~0); hız hattı PI integraliyle kalıcı hatayı
siler; irtifa kalıntısı P-guidance yapısından gelen analitik 71 ft'tir
(Gen-0 ±200 ft alt_dev kapısının içinde); M vakası "P-only leaves bias"
 RCA'sinin sentetik kanıtıdır (kalıcı rota hatası 0.0000).

### A4 entegrasyon durumu (2026-12-18 gece koşumu)

* `runner_jsbsim.runner --smoke-gen --twin real` (3 senaryo, seed 42):
  gerçek `step` 100 Hz'de komut yazıyor (`_apply_twin_commands` tüketimi
  A4 tarafında aktif); `twin_fault` kilidi düşmüyor (3/3 uçuş).
* Kabul koşumu (`artifacts/diag_final`, yeni GA kuralıyla flight.py):
  sapma **301.9 → 6.1 / 246.4 → 174.4 / 467.0 → 198.2 m** (BEFORE → AFTER;
  −98% / −29% / −58%). Üçü de piste iniyor: `runway_exit` ve GA-ile
  `partial_success` yok; kalan `hard_landing` (nz>3.0) taban otopilotun
  flare bölümünün bu havuzdaki paylaşılmış eksiğidir — baseline fallback
  da aynı koşuda üç uçuşu hard_landing ile indirir (2.1/2.7/2.1 m).
* Kalan iki açık (A4 sahipliğinde): (1) `_twin_state`'e `cross_m`
  beslemesi (yukarıdaki sözleşme; m42-000001'deki 174 m'in ana çaresi),
  (2) taban flare/GA eşiği ince ayarı (GA pencere batışı 6.0 m/s eşiğine
  ~0.2 m/s marjla yapışıyor; baseline kendi dahil üç senaryoda da
  nz>3.0 ile iniyor).

## W7-C1 uçuş kalitesi — kalkış geçişi ve G sıçramaları (2026-12-22)

W7 öncesi 90 gerçek uçuşun (5 işçi, gerçek JSBSim + ikiz `real` mod) 54'ünde
`max_g > 3.0` idi (p99/zirve 5.278; 74 full_success). Telemetri imzası: zirve
|nz| 3.0–5.28 g t≈40.76–40.92 s, **faz 1**, AGL≈2.4 ft, VC 174–184 kt.

**Kök neden (ölçümle doğrulandı):** Faz 0'da (KALKIS) `step` hız PI'ını
`_SPD_TARGETS_KT[0]=180 kt` hedefiyle çalıştırıyordu; PI kalkış rampasını
kısıp uçağı pistte 180.6 kt'de tutuyordu. F-16 modeli bu hızda burnunu
kaldıramıyor (rotasyon ~205–220 kt), uçak 40 s boyunca AGL 5.5 ft'de kalıyor;
t=40.0 s'de sabit zamanlı faz 1 geçişi takımı toplayıp (gear=0) gövdeyi yere
düşürüyor ve nz −2.4…−5.3 g sıçraması üretiyordu (ardından göbekten kalkıp
görevi tamamlıyordu).

**Değişiklikler (`px4_twin/controller.py`):**

1. **Faz 0 hız PI'ı kapalı** (açık `set_targets(speed_fps=...)` override'ı
   hariç): `_SPD_TARGETS_KT` notundaki "faz 0'da kullanılmaz (rampa yasası)"
   ile uyumlu; rampa tam askeri güce (0.5) çıkar, uçak ~22–26 s'de rotasyona
   girip tırmanır (t=40'ta ~500–960 ft AGL).
2. **Faz 1 kalkış→tırmanış devri (bumpless):** faz 1 yerdeyse (ya da
   `on_ground`) faz 0 rotasyon yasası (0.15/0.0 rad) birebir sürer; havada
   `ROTATION_AGL_FT` 200 ft altında kalkış tırmanış yasası (0.16 rad), 200→600
   ft bandında (`CLIMB_HANDOVER_START/END_AGL_FT`) tırmanış yasasına doğrusal
   harman, 600 ft üstünde eski tırmanış yasası. Sabit zamanlı geçiş uçağı
   yerde/çok alçakta yakalasa bile ani 0.26 rad pitch-up sıçraması olmaz.
3. **Kalkış yuvarlanmasında aileron limiti:** faz 0 ve AGL < 30 ft'de aileron
   tavanı 0.10; yüksek dinamik basınçta ±0.30 aileron roll-rate döngüsünü
   limit-cycle'a sokup gövdeyi zıplatıyor, yan rüzgârda kalkışı ~370 kt'ye
   geciktirip 2.9 g rotasyon sıçraması üretiyordu.
4. **Faz 5 `gear_up` opsiyonel dalı:** `state["gear_up"]` (A4 `_read_state`/
   `_twin_state` besler; yoksa 0) yalnız takım yukarı kilitli göbek inişinde
   (`flap_gear` tam arıza) devreye girer: `raw -= fw_pitch_vs_kp·24 fps` batış
   ön-yükü + dalış tabanı −0.24 rad (`_PHASE5_GEAR_UP_*`). Alt-hatası yasası
   saf oransal olduğundan sıfır irtifada hdot hedefi çöküyordu; takım yukarı
   (düşük sürükleme, negatif trim alfa) uçak pist yüksekliğinde asılı kalıp
   760 s duvarına takılıyordu. `gear_up=False` (normal iniş) bayt-bayt eski
   yasadır. `_VC_LAW_ENABLED=False` durumuna dokunulmadı.
5. **Elevator komut filtresi** `_ELEVATOR_FILTER_TAU = 0.08 s` (slew öncesi;
   taban Gen-0 otopilotuyla aynı tau): `sensor_noise` gürültüsünün (theta
   σ=0.01 → sonlu fark q tahmini) elevator'a taşıdığı yüksek frekanslı yük
   salınımını azaltır (W7 90'da >3 g 15→14, max 4.28→4.05 g; bir partial
   go-around full_success'e döndü).

**Ölçüm (gerçek uçuş, `use_twin_commands=True`, varsayılan `DEFAULT_AUTOPILOT_DEF`
+ `AircraftDefinition.example()`):**

| Set | Önce | Sonra |
|---|---|---|
| Temiz demo 4'lüsü (`demo_axes(4)`) | 4/4 full, max G **4.443 / 4.028** | 4/4 full, max G **1.748 / 1.926**; batış 0.449 / 0.331 m/s |
| Geniş sonda 18 (0/20/40 kt × 0/90/180° × none/engine, m=1.0) | 16/18 full, **18/18 >3 g**, max 5.278, ort 4.279 | 16/18 full (aynı 2 goaround/shear), **0/18 >3 g**, max 2.412, ort 1.928 |
| W7 tam set 90 | 74 full / 12 partial / 4 fail; **54 >3 g**, p99 5.278, ort 3.421 | **80 full / 6 partial / 4 fail** (crash 2, hard_landing 2); **14 >3 g**, p99 4.051 (tavan indeks), ort 2.294 |

**Dürüst kalan >3 g kaynakları (W7 90 sonrası):** 14 işin 13'ü
`sensor_noise` senaryolarıdır (gürültünün sonlu-fark rate tahminine ve pitch
döngüsüne taşıdığı yüksek frekanslı yük; 250–310 kt/400+ kt yüksek dinamik
basınçta belirgin; max 3.06–4.05 g, biri hard_landing) — q tahminini
değiştiren alternatifler (pencere regresyonu, p/q ek LPF) temiz uçuşta
3.7–4.6 g limit-cycle ürettiğinden reddedildi; kalan çözüm gerçek gövde
rate'lerinin (p/q/r) durum sözleşmesine eklenmesi veya gürültü-farkındalıklı
süzgeçtir (C1 kapsamı dışı). Kalan 1 iş `cg_shift` hard_landing (temas
sink 1.13 m/s, 210 kt) — tabanla aynı sayıda (2) hard_landing vardır.

## W9-B4 kontrol tarafı — yaklaşma-hız yasası (VC law) + gürültü-farkındalıklı rate süzgeci (2026-12-22)

W8 30-epok analizi + W7 raporu (§14) iki açık bırakmıştı: (1) kapalı A5
yaklaşma-hız yasası (`_VC_LAW_ENABLED=False`), (2) W7 sonrası kalan >3 g
işlerin 13/14'ü olan `sensor_noise` G sıçramaları. W9-B4 ikisini de
`px4_twin/controller.py` içinde çözer (yeni durum anahtarı YOK; `STATE_KEYS`
10 zorunlu anahtar değişmedi, `runner_jsbsim/*` dosyalarına dokunulmadı).

### VC law — TECS-benzeri hız/irtifa ayrımı

Eski tasarım (W3-C) pitch'e sınırlı burun-yukarı bleed (kapı üstü, 150 ft)
ve kapı-altı burun-aşağı glide ekliyor, gaz PI'ı ile speedbrake kıskacını
eski faz hedeflerinde (180/140 kt) bırakıyordu: uçak yavaşlayamıyor, kapı-altı
pitch-down yalnız süzülmeyi dikleştiriyordu (zincir 5: 66/80 kaza). Yeni
tasarım iki hedefi ayırır ve iki actuator'ı aynı yaklaşma hızına bağlar:

```
faz 4/5 + speed_fps override yok  ──►  _approach_speed_ref(vc, dt)
   fw_approach_speed_kt (kt, [90, 200] kt kıskacı, varsayılan 150)
   soğuk başlangıç: ölçülen vc → _VC_REF_SLEW_KTPS = 5 kt/sn rampa
        ├─► gaz PI hız hedefi = max(vc_ref, 140 kt)        (_VC_SPEED_FLOOR_KT)
        └─► speedbrake kıskacı = kazancın kıskanmış/tabanlı durağan hedefi + 15 kt
pitch (position_ctrl) = YALNIZ irtifa/hdot + faz kıskacı + mush/stall korumaları
```

* **Pitch hız geri beslemesi taşımaz:** `_VC_BLEED_*` ve `_VC_GLIDE_*`
  sabitleri ile `_pitch_setpoint`'in `speed_ref` parametresi KALDIRILDI;
  eski kapının (150 ft) altında fazla hız pitch setpoint'ini taban
  davranıştan farklı burun-aşağı bastırmaz (test:
  `test_below_old_gate_excess_speed_does_not_push_pitch_down`).
* **Gaz hedefi uyumu:** faz 4 (YAKLAŞMA) ve 5 (İNİŞ)'te, `speed_fps`
  override'ı yokken gaz PI'ı rampalı `vc_ref`'i izler; alt güvenlik tabanı
  140 kt'dir (GA düşük-hız eşiği 130 kt'nin 10 kt üstü — evrim kazancı
  `fw_approach_speed_kt`'yi aşağı çekse bile uçak low_speed go-around'una /
  stall'a itilmez). `fw_approach_speed_kt` kazancı (B2 `fw.approach_speed_kt`
  aksiyonu) artık gaz hedefini gerçekten değiştirir.
* **Speedbrake rampası — ölçümle düzeltilen tasarım kararı:** ilk denemede
  speedbrake kıskacı da rampalı `vc_ref`'i izledi; faz 4 girişinde referans
  ölçülen hıza (~300 kt) eşit başladığı için eşik `vc+15` olup fren 2-3 sn
  geri çekildi, 40 kt rüzgârlı dalışta hız profili kaydı ve W7-90'da 5
  senaryonun outcome'u bozuldu (aşağıdaki tablo). Düzeltme: speedbrake
  kıskacı aynı kazancın kıskanmış/tabanlı DURAĞAN hedefini kullanır
  (`_approach_speed_target_fps`); gaz PI'ı rampalı referansı izlemeye devam
  eder (yüksek hızda PI zaten negatif → gaz 0; temiz uçuş yörüngesi
  birebir W7 ile aynı kalır).
* **Değişmeyen yollar:** faz 0-3 ve `set_targets(speed_fps=...)` override'ı
  bayt-bayt eski davranıştadır; `_VC_LAW_ENABLED=False` (monkeypatch) eski
  yolu birebir geri verir; gözlem penceresi `approach_speed_ref_kt` korunur.

**İlk deneme (speedbrake rampalı vc_ref) — W7-90 outcome değişimleri (5):**

| Senaryo | W7 | İlk deneme | Not |
|---|---|---|---|
| g42-000039 cg_shift | full_success | partial (no_touchdown_float) | faz-4 girişi fren geri çekilmesi |
| g42-000069 cg_shift | partial (no_touchdown_float) | full_success | sınır durum |
| g42-000075 none | full_success | partial (goaround_abort) | 40 kt rüzgâr dalışı |
| g42-000079 cg_shift | full_success | failure (crash) | 40 kt rüzgâr dalışı |
| g42-000087 flap_gear | full_success | partial (goaround_abort) | 40 kt rüzgâr dalışı |

Düz referans deneyi (`_approach_speed_ref` rampasız) bu 5 senaryoyu birebir
W7 sonucuna döndürdü; kalıcı tasarım (rampalı gaz + durağan speedbrake
hedefi) tüm temiz/engine/flap_gear/cg_shift özetlerini W7 ile birebir aynı
bıraktı (aşağıda 72/90 bit-eşit).

### Gürültü-farkındalıklı rate süzgeci (`sensor_noise`)

Kök neden: `_read_state` theta/phi'ye σ=0.01 rad (psi 0.008) beyaz gürültü
ekler; sonlu fark `q_raw = Δθ/dt` bunu std ≈ √2·σ/dt ≈ 1.7 rad/s'ye büyütür,
mevcut `_RATE_FILTER_TAU=0.12` LPF yalnız ~0.31 rad/s'ye indirir; yüksek
dinamik basınçta elevator/pitch döngüsüne 3-4 g sıçrama taşar.

Çözüm (`_update_rate_estimate` içinde, yeni durum anahtarı yok):

```
ham açı farkı d1 ──► jitter EMA: |d2| = |d1_k − d1_{k−1}·(dt_k/dt_{k−1})|
                     (_NOISE_D2_TAU=0.05 sn, taban _NOISE_D2_MIN=0.0015 rad)
temiz (ema ≤ taban): ön-süzgeç KAPALI → eski sonlu fark BİREBİR
gürültülü: w ∈ (0,1] → HAM AÇIYA 1. derece ön-süzgeç τ = w·_RATE_NOISE_TAU
           (0.35 sn) → fark ön-süzgeçli açıdan → mevcut 0.12 sn LPF
           ``_att_filt`` (ön-süzgeçli açı) tutum hatalarında da kullanılır
```

* HAM RATE değil HAM AÇI süzülür: fark öncesi süzgeç q gürültüsünü
  σ/(τ+dt) ≈ 0.028 rad/s'ye, 0.12 sn LPF ardından ~0.005 rad/s'ye indirir
  (~60× bastırma; eski ~0.31 rad/s'ye karşı). Sentetik testte (σ=0.01,
  sabit tutum) q tahmini std 0.081 → 0.005 rad/s, elevator std 0.029 →
  0.007 cmd, p2p 0.165 → 0.029 cmd.
* Temiz uçuşta jitter eşiğin altında kalır (|d2| ≈ θ''·dt² ~ 1e-5..7e-4 rad):
  ön-süzgeç KAPALI, `_att_filt` ham açıya birebir eşit → çıktı bayt-bayt
  eski yoldur (`_RATE_NOISE_TAU=0` ile test kanıtı). `_RATE_NOISE_TAU=0.0`
  (monkeypatch) filtreyi tümüyle kapatır.
* τ taraması (W7-90 `sensor_noise` 18'lik seti, tepe max G):
  0.15 → 2.935; 0.20 → 2.843; 0.25 → 3.307 (g42-000078 iniş zıplaması
  3.31 g); **0.35 → 2.704** (seçilen). Üç değerde de 18/18 <3 g ve 0 kaza;
  0.25'teki 3.31 g, sensör gürültüsünden değil iniş sonrası yer zıplamasından
  (nz tepe 6 ft AGL'de, temas+0.5 sn sonrası) geliyordu.
* Kalan gürültü kanalları: `vc` (±2 kt), `alt` (±15 ft), `hdot` (±2 ft/s)
  ayrıca süzülmez (theta_sp sürüklemesi + rampalı referans bunları zaten
  bastırır; G sıçramalarının kaynağı q tahminiydi).

### Gerçek uçuş doğrulaması (JSBSim, `use_twin_commands=True`, `Tier1Runner(workers=1)`, varsayılan `DEFAULT_AUTOPILOT_DEF`)

Yöntem: W7 resmi 90 senaryosu (`artifacts/w7_quality` havuzu, seed 42;
30 hız × yön × 5 arıza) önce/sonra koşuldu: "önce" = W7 sonrası referans
özetleri (4 senaryoda taze koşumla bit-eşitliği doğrulandı; `before_sensor18`
18/18 birebir aynı) ve `_VC_LAW_ENABLED=False` / `_RATE_NOISE_TAU=0` ile
bayrak kapatma; "sonra" = varsayılan yeni kod (VC açık + süzgeç açık).
Not: koşumlar W7 `flight.py` sürümüyle yapıldı (B1'in `aircraft_def`
değişikliği öncesi; B1 geriye uyumlu stok f16 varsayılanı).

**Temiz demo 4'lüsü (hız 0/20 kt, yön 90°, none/engine, m=1.0):** önce ve
sonra **4/4 full_success, birebir aynı**: max G 1.748 / 1.926, temas hızı
221.1 / 221.3 kt, batış 0.449 / 0.331 m/s.

**Yaklaşma/iniş ağırlıklı set (hız 0/20/40 × yön 0/90/180 × none/engine/
sensor_noise, m=1.0; 27 senaryo):**

| Set | Önce | Sonra |
|---|---|---|
| none+engine 18 | 16 full / 2 partial / 0 fail; 0 >3 g; G ort 1.928, max 2.412; TD vc 221.88 [214.8–229.4] kt; batış ort 0.411, max 0.930 | **birebir aynı** (18/18 özet bit-eşit) |
| sensor_noise 9 | 6 full / 3 partial / 0 fail; **5 >3 g**; G ort 2.973, max 3.364 | **7 full / 2 partial / 0 fail; 0 >3 g**; G ort 1.963, max 2.317 |
| **Toplam 27** | 22 full / 5 partial / 0 fail; 5 >3 g; G ort 2.276, max 3.364; TD vc 221.55; batış ort 0.397, max 0.930 | **23 full / 4 partial / 0 fail; 0 >3 g**; G ort 1.940, max 2.412; TD vc 222.15; batış ort 0.410, max 0.930 |

**W7 tam 90 set (ölçüm: `sensor_noise` 18'i τ=0.35 final; diğer 72 senaryo
birebir W7 ile aynı):**

| Ölçüt | W7 (önce) | W9-B4 (sonra) |
|---|---|---|
| full / partial / failure | 80 / 6 / 4 | **82 / 5 / 3** |
| crash / hard_landing / tailstrike | 2 / 2 / 0 | **2 / 1 / 0** |
| max G > 3.0 iş sayısı | **14 / 90** | **1 / 90** (g42-000064 cg_shift hard_landing 3.767 — önceden de vardı) |
| max G ort / tepe | 2.294 / 4.051 | **2.087 / 3.767** |
| temas hızı ort / aralık (kt) | 226.86 [194.8–290.1] | 226.91 [194.8–290.1] |
| temas batışı ort / tepe (m/s) | 0.783 / 8.730 | 0.778 / 8.730 |
| W7 özetiyle bit-eşit senaryo | — | **72 / 90** (none/engine/flap_gear/cg_shift 18/18/18/18) |

**`sensor_noise` 18 senaryosu (önce → sonra):** 13/18 >3 g → **0/18 >3 g**;
G ort 3.204 → 2.166; tepe 4.051 (g42-000083) → 2.704 (g42-000033); bir
`hard_landing` failure (g42-000063, 3.364 g) → full_success (2.575 g); bir
`goaround_abort` partial (g42-000048) → full_success; kalan 2 partial
(g42-000058, g42-000088; `goaround_abort,shear_energy_unmanaged` — 40 kt
rüzgâr dalış enerjisi, gürültüden bağımsız) aynı outcome'la korunur; max G
tepe 4.051 → 2.704, ortalama 3.204 → 2.166, kaza 0 → 0. Hiçbir temiz /
engine / flap_gear / cg_shift senaryosunda özet değişmedi (0 regresyon).

**Dürüst sınır — temas hızı neden ~150-165 kt bandına inmedi:** mevcut görev
profilinde faz 4 (YAKLAŞMA) ~11.000 ft'te başlar, hedef irtifa 1500 ft'tir →
pitch −0.30 rad kıskacına oturur, uçak dalışta ~400 kt'ye hızlanır; faz 5
hedefi 0 ft ile −0.12 rad dalış, temas ~210-225 kt. Bu profilde gaz PI'ı
faz 4-5 boyunca zaten negatif (gaz 0) ve speedbrake zaten tam açık (>hedef+25
kt) olduğundan yeni yaklaşma hedefi (150 kt) yörüngeyi değiştirmez — temiz
uçuş özetleri bu yüzden birebir aynıdır (tasarım gereği regresyon yok).
Hedefin fiilen uçulabilmesi faz 4/5 irtifa-hız profilinin (A3 görev profili:
örn. daha erken/yavaş alçalma, YAKLAŞMA hedef hızı) değişmesini gerektirir;
kontrol yasası tarafı hazırdır (`fw_approach_speed_kt` artık gaz hedefini ve
speedbrake eşiğini sürer).

### Testler

* Yeni `tests/test_control_w9.py` **16 test**: `_VC_LAW_ENABLED` varsayılanı
  ve sabitler; faz 4/5 gaz hedefi `vc_ref`'i izler (eski 180/140 kt ile
  farklı); kazanç değişince hedef değişir; 5 kt/sn rampa (aşağı/yukarı);
  [90, 200] kt kıskacı; 140 kt alt güvenlik tabanı; faz ≤3 ve `speed_fps`
  override'ı bayrak kapalıyla bayt-bayt aynı; speedbrake kıskacı yeni hedefi
  izler ve ilk adımda devreye girer; bleed/glide sabitleri yok + pitch
  setpoint hız girdisi almaz; eski kapı altında fazla hız pitch/elevator'ı
  bastırmaz; theta gürültüsünde q/elevator salınımı eskiye göre küçük
  (σ=0.01; q std <0.25×, elevator std/p2p <0.5×); temiz uçuşta bit-eşit;
  gürültü altında sabit pitch-rate manevrası izlenir; `reset()` süzgeç
  belleğini temizler.
* Mevcut pinler değişmedi (`tests/test_twin_step.py`,
  `tests/test_flight_quality.py` yeşil); `python -m px4_twin.verification`
  **29/29**; ruff temiz.
* Hedefli koşum: `pytest tests/test_control_w9.py tests/test_twin_step.py
  tests/test_flight_quality.py -q` → **47 passed**.

## Stub'lar ve Yol Haritası

- `PX4Twin.step(state, dt)` — **gerçek** (Faz 1): yukarıdaki "Gerçek step()"
  bölümü. plan.md §11 Faz 4'teki çoklu-rotor (mc_) zinciri genişlemesi ayrı
  iş maddesidir; mevcut yasa sabit kanat görevine kilitlidir.
- `PX4Twin.calibrate(px4_summaries)` — **Faz 1 kalibrasyonunda etkinleşir**:
  ikiz vs gerçek PX4 fark ölçümü + kazanç hizalama.

## Kalibrasyon Döngüsü

plan.md §10 risk 3: ikiz ile gerçek PX4 arasında sadakat farkı kalabilir;
ikizin parametreleri **her nesilde** gerçek PX4 sonuçlarıyla yeniden
hizalanır. Akış (plan.md §14.5 steady-state):

```
A4 Tier-2 koşumu (flight_summary.json) ──► A5 calibrate(px4_summaries)
        │                                        │
        └──◄── ikiz kazançları güncel autopilot_def.json ──► sonraki nesil
```

Kalibrasyon, A4 koşumuyla **paralel** koşar; tek yönlü bağımlılık korunur
(üretici A5 → tüketici A4/A6, döngüsel bağımlılık yok — plan.md §14.4-6).

## CasADi Kurulum Notu

`px4_twin` çekirdeği CasADi'siz çalışır (`import px4_twin` her ortamda).
MPC/uyarlamalı aday hesapları gerektiğinde:

```bash
pip install -e '.[sim]'    # casadi + aerosandbox + jsbsim (pyproject [sim] extra)
```

Eksikse `require_casadi()` Türkçe `ImportError` ile kurulum komutunu gösterir.

## Doğrulama (repo kökünden)

```bash
python -c "import px4_twin"
python -c "from px4_twin.controller import PX4Twin; t = PX4Twin.from_definition({'name':'v0','generation':0,'family':'px4_param','source':'px4'}); print(t.name)"
python -c "from px4_twin.utils import slew_limiter; print(slew_limiter(0.0, 1.0, 2.0, 1.0), slew_limiter(2.0, 1.0, 2.0, 1.0))"
python -c "from px4_twin.channel_map import F16_CHANNEL_MAP; print(len(F16_CHANNEL_MAP.actuators))"
python -c "from px4_twin.channel_map import F16_CHANNEL_MAP, validate_mapping; d = {'name': 'a', 'generation': 0, 'family': 'pid', 'source': 'candidate'}; print(validate_mapping(F16_CHANNEL_MAP, d)[0])"
python -m px4_twin.verification      # sentetik bitki dogrulama raporu (29 vaka)
python -c "from px4_twin.evolve import coverage_table; [print(r['status'], r['target_param'], '->', r['detail']) for r in coverage_table()]"
python -m ruff check px4_twin
```

Not: `slew_limiter` düz fonksiyondur `(value_prev, target, rate, dt)` —
fabrika deseni bilinçli olarak kullanılmadı; üçüncü komut bu imzaya
göredir.
