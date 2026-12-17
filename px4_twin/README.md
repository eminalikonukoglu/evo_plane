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
| `controller.py` | `PX4Twin`: sözleşme kaydı + `step`/`calibrate` iskeleti | API canlı; stub'lar |
| `channel_map.py` | `F16_CHANNEL_MAP` (10 gerçek f16 FCS kanalı) + `validate_mapping` + `bypass_report` | **Tam işlevsel** |
| `utils.py` | `saturation`, `slew_limiter`, `pid_step`, `wrap_angle_deg` | **Tam işlevsel** |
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

## Stub'lar ve Yol Haritası

- `PX4Twin.step(state, dt)` — **Faz 4'te etkinleşir**: PX4 rate/position
  döngülerinin Python replikası (plan.md §11 Faz 4). Planlanan zincir: içten
  dışa `mc_rate_control → mc_attitude_control → mc_position_control`; dış
  döngüden içe pozisyon → tutum → rate setpoint çevirisi, `self.gains`
  kazançlarıyla, mixer çıkışına kadar.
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
python -m ruff check px4_twin
```

Not: `slew_limiter` düz fonksiyondur `(value_prev, target, rate, dt)` —
fabrika deseni bilinçli olarak kullanılmadı; üçüncü komut bu imzaya
göredir.
