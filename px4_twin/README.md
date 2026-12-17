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
faz profili / set_targets  ──►  position_ctrl: theta_sp (alt+hdot, faz clamp'li)
                               speed hattı : thr = faz_tabanı + hız PI
attitude_ctrl: phi_sp = clamp(k_head*psi_err, ±0.20)
               (theta_sp, phi_sp) ──► tutum PID'leri (pid_step) ──► p/q rate SP
rate_ctrl    : filtreli p/q/r tahmini (tutum farkı, tau=0.2 sn LPF)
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
| `fw_pitch_rate_kp` | 1.0 | cmd per rad/s | rate_ctrl |
| `fw_roll_att_kp` / `_ki` | 2.2 / 0.0 | rad/s per rad | attitude_ctrl |
| `fw_roll_rate_kp` | 1.0 | cmd per rad/s | rate_ctrl |
| `fw_roll_head_kp` | 1.0 | rad bank per rad rota hatası | attitude_ctrl |
| `fw_yaw_head_kp` | 0.4 | rad/s SP per rad | attitude_ctrl |
| `fw_yaw_rate_kp` | 0.5 | cmd per rad/s | rate_ctrl |
| `steer_kp` / `steer_kd` | 3.2 / 1.0 | cmd per rad / per rad/s | GEAR_STEER |
| `fw_throttle_kp` / `_ki` | 0.001 / 0.0004 | cmd per fps / fps·sn | THROTTLE |
| `speedbrake_kp` | 0.1 | deploy kesri per kt aşırı hız | SPEEDBRAKE |

Notlar: A4'ün donmuş Gen-0 tanımı yalnız `fw_throttle_kp`, `steer_kp`,
`speedbrake_kp` taşır — diğer eksenler DEFAULT_GAINS ile uçar (bilinçli
Gen-0 kararı; evrim kazanç anahtarlarını genişlettikçe ikiz doğrudan
kullanır). Anahtar adları `validate_mapping` rol takma adlarıyla uyumludur:
tam dağarcıklı bir tanım `validate_mapping == []` verir. Motor arıza/derate
bilgisi ikiz durumunda taşınmadığından itki tavanı askeri güçtür (0.5).

### Sentetik bitki sonuçları (`python -m px4_twin.verification`, 2026-12-17)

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
| I denetim | slew/NaN/sınır ihlali | 0 / 0 / 0 | = 0 |
| J sözleşme | from→to dönüşümü + `validate_mapping` | birebir / `[]` | — |
| K kazanç | def kazancı fiilen etkili | evet | — |
| G/H koruma | NaN/inf/dt → Türkçe `ValueError` | evet | — |

Özet: **22/22 PASS**. Roll/pitch kaskadı rate-geribeslemesiyle 1. derece
overdamped yerleşir (aşım ~0); hız hattı PI integraliyle kalıcı hatayı
siler; irtifa kalıntısı P-guidance yapısından gelen analitik 71 ft'tir
(Gen-0 ±200 ft alt_dev kapısının içinde).

### A4 entegrasyon durumu (Gen-0 v2 raporu)

* `runner_jsbsim.runner --smoke-gen` (3 senaryo, seed 42): `twin_stub`
  bayrağı artık **False** — gerçek `step` 100 Hz'de koşuyor, kilit düşmüyor.
* v1→v2 özet farkı: **yok** (m42-000000 failure 2.472 g/2.1 m; m42-000001
  full_success 2.499 g/4.2 m; m42-000002 failure 2.771 g/17.3 m). Neden:
  `flight.py` mevcut hâliyle `twin.step` **dönüş değerini tüketmiyor**; taban
  otopilot komut yazmaya devam ediyor. İkizin komutlarının devreye girmesi
  için A4 tarafında dönüş sözlüğünün `_write`'e bağlanması yeterlidir
  (sözleşme yukarıda kilitli); o noktada başarı oranlarının değişmesi
  normaldir ve beklenen değer taşır.
* Kilit (`except NotImplementedError`) yalnızca twin gerçekten
  kullanılamazsa tetiklenir; normal yolda artık yükseltilmez. NaN/inf girdi
  ve dt ihlalleri Türkçe `ValueError` yükseltir (A4 isterse defensive
  catch ekleyebilir).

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
python -m px4_twin.verification      # sentetik bitki dogrulama raporu (22 vaka)
python -m ruff check px4_twin
```

Not: `slew_limiter` düz fonksiyondur `(value_prev, target, rate, dt)` —
fabrika deseni bilinçli olarak kullanılmadı; üçüncü komut bu imzaya
göredir.
