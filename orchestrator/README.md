# orchestrator — A1 Orkestratör Modülü

> plan.md referansları: **§3** (hesap/izleme ayrık), **§4** (nesil döngüsü), **§14** (10-agent mimarisi, A1 sahipliği).

## Rol

A1 (Orkestratör), Self-Evolving UAV projemin nesil döngüsünü yönetir: durum
makinesi, yapılandırma, CLI, gen dizin yönetimi ve agent dağıtımı. Bu modül
hesaplama yapmaz (plan.md §3); Tier-1/Tier-2 koşumları A4/A6'dadır, orkestratör
yalnızca akışı ilerletir ve her faz geçişinde `gen_state.json` dosyasını yazar.

## Dosyalar

| Dosya | İçerik |
|---|---|
| `config.py` | `OrchestratorConfig` — eşikler + `load`/`save`/`validate` |
| `state.py` | `GenState` — faz makinesi (`idle → … → done`) + JSON kalıcılık; ayrıca `gen_events.jsonl` olay günlüğü (`append_event`/`read_events`) |
| `gen0.py` | `Gen0Plan` — Gen 0 taban çizgisi plan üretici (`build_plan`/`validate_plan`/`to_json`) |
| `run0.py` | `run_mini_generation` — uçtan uca mini-nesil koşumu; `run_generation` (parametreli çekirdek) + `evolve_generation` — otomatik evrim turu (plan → senaryo → koşum → metrik → snapshot → olay) |
| `multigen.py` | `run_generations` — çok-nesilli otomatik koşu sürücüsü: gen_000 → şampiyon kuralı (A5) → evrim turları → eşleştirilmiş (aynı havuz/CRN) aday-şampiyon karşılaştırması, sağlam G, tekrar tespiti (dedup) → şampiyon zinciri plateau erken duruşu (plan.md §8 gece koşusu) |
| `selection.py` | `CompositeScore`/`score`/`decide_promotion`/`robust_max_g` — şampiyon/seçim kuralı: bileşik skor (karar 16 hizalı; W9-B3 dengeli ağırlıklar + sağlam G + yalnız >0 tailstrike cezası) + `promoted`/`held` yükseltme kararı (gerileme koruması; plan A5 maddesi) |
| `cli.py` | `status`, `run`, `plan-gen0`, `run-gen0` (`--evolve` dahil) ve `run-gens` alt komutları (`--no-paired`, `--no-early-stop`, `--base-fallback`, `--dry-run`) |

## Komutlar (depo kökünden)

```bash
# Durum özeti: gen_state.json yoksa "Henüz koşum yok (Gen 0 bekleniyor)"
python -m orchestrator.cli status

# Nesil döngüsünü başlat (Faz 0'da stub; Faz 1'de etkinleşir)
python -m orchestrator.cli run --config config.json --gens 20

# Gen 0 planını üret: artifacts/gen0/plan.json + gen0_planned olayı
python -m orchestrator.cli plan-gen0

# Planı yalnızca yazdır (dosya yazmaz, olay kaydetmez)
python -m orchestrator.cli plan-gen0 --dry-run

# Bütçe geçersiz kılmalarıyla üret
python -m orchestrator.cli plan-gen0 --pool 2000 --tier1 1000000 --tier2 30000

# Mini-nesil koşumu: 3 uçuşluk GERÇEK JSBSim turu (≈7 sn/uçuş)
python -m orchestrator.cli run-gen0 --count 3 --seed 42

# Önce ne koşacağına bak (koşmaz, dosya yazmaz)
python -m orchestrator.cli run-gen0 --count 3 --seed 42 --dry-run

# Otomatik evrim turu önizlemesi: kaynak paketi okur, A7 aksiyonlarını basar
python -m orchestrator.cli run-gen0 --evolve --count 3 --seed 43 --dry-run

# Otomatik evrim turu: gen_000'ın gerçek sonuçlarından gen_001'i üretir
python -m orchestrator.cli run-gen0 --evolve --count 3 --seed 43

# Çok-nesilli koşum planı: tohum zinciri + plateau kuralı (koşmaz)
python -m orchestrator.cli run-gens --n 2 --count 3 --seed 43 --dry-run

# Çok-nesilli otomatik koşu: gen_000 → evrim turları → plateau erken duruşu
python -m orchestrator.cli run-gens --n 2 --count 3 --seed 43

# Gece ölçeği: 10 nesil, 30 dk yumuşak süre bütçesi
python -m orchestrator.cli run-gens --n 10 --count 3 --seed 43 --max-minutes 30

# Eşleştirilmiş değerlendirmeyi kapat (eski eşleştirilmemiş kıyaslama)
python -m orchestrator.cli run-gens --n 10 --count 3 --seed 43 --no-paired
```

`run` ve `plan-gen0` çıktı kodları: `0` başarı, `2` bilinen hata
(doğrulama ihlali, eksik/bozuk config, uygulanmamış koşum). `run-gen0`
için `2`, koşum katmanlarından birinin hatası demektir. `run-gens` için
`2`, yalnızca taban nesil (gen_000) hatası ya da argüman hatasıdır —
sonraki nesillerin hataları raporda listelenir, çıkış kodu yine `0`'dır.

## Mini-Nesil Koşumu (`run-gen0`, plan.md §5-§8)

`run-gen0`, nesil döngüsünün **ilk gerçek turunu** tek komutta koşar.
Orkestrasyon `orchestrator/run0.py` içindedir; A3/A4/A7/A8 modülleri
değiştirilmez, yalnızca import edilir (plan.md §14.2 tek yazar kuralı):

1. **Plan** — `gen0.build_plan`, `scenario_pool_size = count` ve
   `workers = min(count, 5)` ile daraltılır; `validate_plan` ihlali
   durumunda hiçbir şey koşulmaz.
2. **Senaryo** — `scenarios.mission.gen_mission_scenarios(count, seed)`
   gerçek tam görev profili (6 faz, 760 sn) havuzu üretir.
3. **Gerçek koşum** — `runner_jsbsim.Tier1Runner` senaryoları JSBSim f16
   üzerinde 120 Hz fizikle uçurur (uçuş başına ≈7 sn; porsiyon aşımı
   watchdog ile `failure` kapanır, plan.md §2 karar 25).
4. **Metrik** — `metrics.engine.evaluate(summaries, generation=0,
   scenarios=...)` → `metrics.schema.json` kaydı (başarı oranları,
   `max_g_p99`, RCA).
5. **Snapshot** — `snapshots.writer.SnapshotWriter` paketi
   `artifacts/gen0_run/gen_000/` altına yazar: `aircraft_mesh.json`,
   `autopilot_graph.mmd`, `metrics.json`, `champion_flight` (JSONL/parquet)
   ve `snapshot_manifest.json` (sha256'lı). Mesh/graf bugün A2/A5
   üreticileri devrede olmadığı için koşum tanımından türetilen açık yer
   tutuculardır; **şampiyon görev kaydı gerçektir**: en zorlu uçuş
   (failure < partial_success < full_success; eşitlikte en yüksek `max_g`)
   seçilir ve `run_flight` deterministik olduğundan (RNG = scenario_id +
   seed) o senaryo 100 Hz telemetriyle tek sefer daha koşularak kaydedilir.
6. **Olay günlüğü** — `<root>/gen_events.jsonl`'ye append-only
   `gen0_run_complete` (başarı) ya da `gen0_run_failed` (herhangi bir
   katmanda hata + Türkçe mesaj) satırı eklenir.

Ek iz dosyaları paket köküne yazılır: `plan.json`, `scenarios.json`,
`flight_summaries.json`, `champion_flight_<id>.csv` (100 Hz) ve
`champion_flight_result.json`.

### Örnek çıktı

```text
$ python -m orchestrator.cli run-gen0 --count 3 --seed 42
Mini-nesil koşumu tamamlandı (plan.md §5-§8 ilk gerçek tur)
Nesil           : 0
Senaryo / işçi  : 3 / 3 (seed=42)
Tam başarı      : %33.3
Yarı başarı     : %0.0
Kaza oranı      : %66.7
max G (p99/tepe): 1.164 / 1.164
Süre            : 11.87 sn
Şampiyon uçuş   : m42-000001
Snapshot paketi : artifacts/gen0_run/gen_000
Manifest        : artifacts/gen0_run/gen_000/snapshot_manifest.json
Olay günlüğü    : gen_events.jsonl
```

Oranlar koşuma göre değişir (Gen-0 taban otopilotu bilinçli olarak vasıfsızdır,
plan.md §5); önemli olan sayıların **gerçek uçuşlardan** gelmesidir.

### `--dry-run`

Planı ve senaryo havuzunu gösterir; koşmaz, dosya yazmaz, olay kaydetmez:

```text
$ python -m orchestrator.cli run-gen0 --count 3 --seed 42 --dry-run
{ ... Gen0Plan JSON ... }
Senaryo sayısı : 3 (seed=42)
  m42-000000: ruzgar=0.0kt kutle=11200kg ariza=none@takeoff
  ...
Koşmak için    : python -m orchestrator.cli run-gen0 --count 3 --seed 42
```

## Otomatik Evrim Turu (`run-gen0 --evolve`, plan.md §5-§8 TAM tur)

`run-gen0 --evolve`, nesil döngüsünün **tam bir turunu ilk kez otomatik**
koşar: gen_000'ın gerçek sonuçlarını okur, RCA → aksiyon → uygulama → yeni
nesil koşumu → defter/fark zincirini tek komutta döndürür. A2/A3/A5/A7/A8
kodları değiştirilmez, yalnızca import edilir (plan.md §14.2):

1. **Kanıt** — kaynak paket (varsayılan `artifacts/gen0_run/gen_000`)
   `metrics.json`'ının `rca` alanı kanıttır (`orchestrator.run0.
   _load_source_metrics`); kök neden alanı yoksa tur Türkçe hatayla durur
   (varsayım YOKTUR).
2. **Aksiyon üretimi** — `metrics.actions.recommend(evidence)` kanıtı
   ağırlıklı `EvolutionAction` listesine çevirir (`--evolve --dry-run`
   bu listeyi `explain` ile önizler ve profil bacağını sayar; koşmaz,
   dosya yazmaz).
3. **Uygulama (sahiplik ayrıştırması)** — aksiyon listesi sahipliğine göre
   ayrıştırılır: `airframe.evolve.apply_actions` gövde hedeflerini sabit
   limit kutusuyla (`airframe.limit_box.DEFAULT_LIMIT_BOX`),
   `px4_twin.evolve.apply_gain_actions` kazanç/yapı hedeflerini,
   `scenarios.mission.apply_profile_actions` mission_profile hedeflerini
   (`owner=a3-mission`) uygular. Sahiplik dışı hedefler `skipped`'e
   gerekçesiyle düşer (sessiz kayıp yok); kader tablosu
   `evolution_diff.json`'dadır. Kimlik alanı artışı
   (gen/aircraft_id/otopilot adı) çağıran A1'e aittir.
4. **Yeni nesil koşumu** — `run_generation(generation=1, aircraft_def=...,
   autopilot_def=..., profile=..., use_twin_commands=True)` evrilmiş
   tanım/otopilot/profille GERÇEK koşar: `artifacts/gen1_run/` altında
   plan/scenarios/summaries/şampiyon telemetrisi + `gen_001` snapshot
   paketi + evrilmiş profelin `profile.json` izi. Profil zinciri: kaynak
   paketin run dizininde iz varsa evrilmiş profil TABAN alınır (birikim);
   iz yoksa `FULL_MISSION`. `use_twin=True` (varsayılan) PX4 ikiz
   komutlarını TÜKETİR (twin real mod) — kazanç aksiyonları uçuşu
   gerçekten değiştirir.
5. **Defter + fark** — `snapshots.ledger.build_ledger` iki run kökünü
   birleştirir; `evolution_ledger.txt` (A8 tablo + plateau kararı) ve
   `evolution_diff.json` (metrik deltaları + aksiyon kaderleri + kazanç
   deltaları + `profile_changes`) `artifacts/gen1_run/` altına yazılır.
6. **Olay günlüğü** — `gen_events.jsonl`'ye aksiyon ve profil değişimini
   taşıyan tek `gen_evolved` satırı eklenir; hata durumunda
   `gen_evolve_failed`.

### Örnek çıktı (GERÇEK koşum, 2026-12-17 — A3 bacağı bağlıyken)

```text
$ python -m orchestrator.cli run-gen0 --evolve --count 3 --seed 43
Evrim turu tamamlandı (plan.md §5-§8 tam tur: RCA → aksiyon → nesil)
Kaynak paket    : artifacts\gen0_run\gen_000
Aksiyonlar      : 5 üretildi → 5 uygulandı / 0 atlandı
  - flare_pid.kp [applied] ağırlık=0.90 gains.fw_pitch_vs_kp: 0.0022 → 0.002398 (varsayılandan malzendi)
  - approach.speed_margin_kt [applied] ağırlık=0.90 profile.YAKLASMA: 180 → 184.5 kt (adım +4.5)
  - throttle_pid.kp [applied] ağırlık=0.60 gains.fw_throttle_kp: 0.4 → 0.424
  - flare.trigger_altitude_m [applied] ağırlık=0.60 structure.blocks += flare_trigger_phase_gate
  - wing.area [applied] ağırlık=0.40 geometry.wing_area_m2: 27.87 → 28.09
Profil değişimi : YAKLASMA 180→184.5 kt
Tam başarı      : %0.0 → %0.0
max G (p99)     : 3.323 → 1.574
İkiz modu       : real
Senaryo / işçi  : 3 / 3 (seed=43)
Şampiyon uçuş   : m43-000001
Defter özeti    : artifacts\gen1_run\evolution_ledger.txt
Fark özeti      : artifacts\gen1_run\evolution_diff.json
Snapshot paketi : artifacts\gen1_run\gen_001
Manifest        : artifacts\gen1_run\gen_001\snapshot_manifest.json
Olay günlüğü    : gen_events.jsonl
```

Kaynak kanıt: `rca = {physical: [wind_shear_energy_mgmt],
control: [late_flare]}` → A7 5 aksiyon üretti; sahiplik ayrıştırmasıyla
HEPSİ uygulandı (5/5, 0 skip):

| Hedef | Tür | Kader (sahip) | Kanıt |
|---|---|---|---|
| `flare_pid.kp` | otopilot kazancı | uygulandı (a5) | `gains.fw_pitch_vs_kp`: 0.0022 → 0.002398 (+%9, varsayılandan malzendi) |
| `approach.speed_margin_kt` | görev profili | uygulandı (a3) | `profile.YAKLASMA`: 180 → 184.5 kt (adım +4.5, bant içinde) |
| `throttle_pid.kp` | otopilot kazancı | uygulandı (a5) | `gains.fw_throttle_kp`: 0.4 → 0.424 (+%6) |
| `flare.trigger_altitude_m` | otopilot yapı | uygulandı (a5) | `structure.blocks += flare_trigger_phase_gate` |
| `wing.area` | gövde geometri | uygulandı (a2) | `geometry.wing_area_m2`: 27.87 → 28.09 (+%0.8, limit kutusu içinde) |

Profil bacağının kalıcı izleri: `artifacts/gen1_run/profile.json` (evrilmiş
6 fazın tamamı, `total_s` dahil — zincirde bir sonraki turun tabanı) ve
`evolution_diff.json → profile_changes` (`base`/`changed_phases`/uygulama
sayıları). `gen_events.jsonl`'deki `gen_evolved` satırı `profile` alanıyla
taşınır.

gen_000↔gen_001 defteri (her iki paket `OK`, bütünlük SHA-256 doğrulu):

```text
Nesil  Paket SHA (12)  Tam başarı   Kaza  MaxG p99  Kök neden (en sık)  Durum
  000  f97d5e936604         %0.00  %0.00     3.323  wind_shear_…        OK
  001  8ab5695bb468         %0.00  %0.00     1.574  wind_shear_…        OK
Plateau : insufficient (karar için en az 3 geçerli nesil gerekli)
```

### Dürüstlük notu (bu çıktı nasıl okunur)

- **Mekanizma kanıtı gelmiştir**: kanıt → 5 aksiyon → 5 uygulama
  (A2+A3+A5) → evrilmiş tanım/otopilot/profil → GERÇEK 3+1 uçuş (twin
  real, `twin_stub=False twin_fault=False`) → `gen_001` paketi +
  `profile.json` izi → defter/fark → `gen_evolved` olayı.
- **Ölçüm değişimi bonus'tur, nedensel kanıt değildir**: gen_001 kendi
  senaryo havuzuyla koştu (seed 43) ve diskteki gen_000 paketi bu
  koşumdan farklı bir havuzun ürünüdür (Faz 3 gece koşusunun bıraktığı
  paket; tam %0.0 / kısmi %33.3). `max_g_p99` 3.323 → 1.574 düşüşü
  havuz farkı dahil göstergeseldir; küçük havuzda oranlar gürültülüdür.
  Tekil turun amacı mekanizmanın döndüğünü kanıtlamaktır.
- **Profil bacağının Tier-1 kapsamı** (donmuş şema sözleşmesi): A3
  aksiyonu GERÇEKTEN uygulandı (YAKLASMA 180 → 184.5 kt) ve evrilmiş
  profil `profile.json`'a yazıldı; ancak `scenario.schema.json` faz
  detayı taşımadığı için senaryo kayıtları profil sürümünden
  bağımsızdır (`inject_phase` yalnızca `profile` enum string'i yazar) ve
  Tier-1 koşumcu faz hedeflerini paket-içi `FULL_MISSION` sabitinden
  alır — bu turda da koşum paketi aynı sha ile yeniden üretildi
  (`8ab5695bb468`). Evrilmiş hızın fizikte etkisi A4/A6 tüketicilerinin
  profili `scenarios.mission` üzerinden okumasıyla gerçekleşir
  (sahiplik notu, `evolution_diff.json → tier1_note`).
- **Tier-1 kapsamı (gövde/kazanç)**: koşum paket-içi f16 fizik kullanır;
  gövde aksiyonu (`wing.area`) Tier-1 fizikte değil snapshot
  `aircraft_mesh.json` + Tier-2 XML zincirinde görünür. Kazanç
  aksiyonları twin real modda gerçekten komut üretimini değiştirir. Bu
  kapsam notu `evolution_diff.json → tier1_note` alanında da taşınır.

### API

- `orchestrator.run0.run_generation(count, seed, out_root, *, generation,
  aircraft_def, autopilot_def, profile, use_twin_commands, plan_overrides,
  complete_event, failed_event, error_label)` — parametreli nesil koşumu
  çekirdeği; `run_mini_generation` bu çekirdeğin Gen 0 ince
  sarmalayıcısıdır (v1 imza/davranış birebir korunur; `profile=None`
  varsayılanı `FULL_MISSION`'a düşer). Profil verilirse havuz o profille
  doğrulanır ve faz detayı `profile.json` izine yazılır.
- `orchestrator.run0.evolve_generation(source_run_dir, count=3, seed=43,
  use_twin=True, out_root=None)` — evrim turu; dönen sözlükte
  `actions_total/actions_applied/actions_skipped`, aksiyon başına `fate`
  kayıtları (`owner`: `a2-airframe`/`a5-autopilot`/`a3-mission`),
  profil bacağı (`profile_applied/profile_skipped/profile_changes/
  profile_trace_path`), `source_/target_success_rate`, `max_g_p99_delta`,
  `gains_delta`, `blocks_added`, `plateau` ve tüm dosya yolları bulunur.
- `orchestrator.run0.evolution_preview(source_run_dir)` — `--dry-run`
  önizlemesinin veri kaynağı; `profile_actions_total`/`profile_targets`
  alanları profil bacağını önceden sayar (koşmaz, yazmaz).

## Çok-Nesilli Koşu (`run-gens`, plan.md §8 gece koşusu)

`run-gens`, nesil zincirini **tek komutta** koşan otomatik sürücüdür —
gece koşusunun kalbi: gen_000 taban koşumu → her turda evrim turu → şampiyon
seçim kararı (A5) → defter + plateau denetimi. Orkestrasyon
`orchestrator/multigen.py` içindedir;
A2/A4/A5/A7/A8 kodları değiştirilmez, yalnızca import edilir (plan.md §14.2):

1. **Taban** — `run_generation(generation=0, seed=base_seed, use_twin_commands=True)`:
   gen_000 GERÇEK koşumu (`artifacts/gen0_run/gen_000`) ve İLK ŞAMPİYON. Taban
   varsayılan olarak evrilmiş nesillerle AYNI modda (twin-real) koşar; eski
   fallback taban davranışı için `--base-fallback` (`base_use_twin=False`).
2. **Evrim turu** — `evolve_generation(şampiyon paketi, seed=base_seed+g,
   target_generation=g)`: RCA → aksiyon → evrilmiş tanım/otopilotla
   GERÇEK koşum (twin real) → `artifacts/genN_run/` paketi. Tur numarası
   deneme sırasıdır; şampiyon soyu `source_generation` ile izlenir.
3. **Eşleştirilmiş değerlendirme — CRN (W9-B3, varsayılan açık)** — W8'de
   her nesil farklı tohum havuzuyla (`seed = base_seed + g`) koşuyordu;
   aday ile şampiyon hiç aynı havuzda kıyaslanmıyordu (aynı aday 13 ayrı
   seed'de 0,4460–0,5515 aralığında salındı, gen_014 winner's curse ile
   şampiyon oldu). Artık her evrim turunda aday kendi havuzunda
   koştuktan sonra iktidardaki şampiyon **aynı** `seed` / `count` havuzunda
   (aynı `use_twin_commands=True`) `run_generation` ile yeniden koşulur:
   - şampiyonun tanımı kendi run dizinindeki `aircraft_def.json`,
     `autopilot_def.json`, `profile.json` izlerinden yüklenir (profil
     yoksa `None` → FULL_MISSION),
   - çıktı ayrı köke yazılır: `<root>/incumbent_eval/artifacts/genN_run/`;
     adayın `artifacts/genN_run` paketi, snapshot'ları ve timelapse kökleri
     KİRLENMEZ; eşleştirilmiş koşu olayları
     `incumbent_eval/gen_events.jsonl` altına gider,
   - karar `decide_promotion(aday, şampiyon_aynı_havuz)` ile verilir;
     `held` turunda bile şampiyonun skoru taze eşleştirilmiş koşudan gelir
     (`champion_score`), şampiyonun paketi/snapshot yolu değişmez,
   - eşleştirilmiş koşu tur süresine (`wall_s`,
     `epoch_times[].paired_wall_s`) ve `--max-minutes` yumuşak bütçesine
     dâhildir.
   `--no-paired` (`paired=False`) eşleştirilmiş koşuyu kapatır ve eski
   (şampiyonun kendi son ölçümüyle) kıyaslamaya döner.
4. **Sağlam G (W9-B3)** — `max_g_p99`, `metrics.engine._percentile` kuralıyla
   (`ceil(0.99·(n−1))`) n=20'de sıralı dizinin **maksimumudur**; tek uç
   uçuş tüm G bileşenini belirlerdi. Terfi/plateau/kayıt skorlarında adayın
   ve eşleştirilmiş şampiyonun `flight_summaries.json` `max_g` değerlerinden
   **üst-2 ortalaması** (`selection.robust_max_g`; 20 uçuşta bir 4,0 g +
   19×1,2 g → 2,6) `max_g_robust` alanına yazılır ve skor bunu kullanır;
   `max_g_robust` yoksa eski `max_g_p99`'a düşülür (geriye uyum). Rapor ve
   olayda her iki G değeri de (p99 + sağlam) görünür.
5. **Şampiyon kararı (A5)** — aday, eşleştirilmiş şampiyonu bileşik skorda
   **%0.01 pp'den (0.0001) fazla** geçerse `promoted` (şampiyon değişir,
   zincir aday paketinden sürer); geçemezse `held` — aday REDDEDİLİR ve
   **sonraki tur şampiyon tanımından TEKRAR türetilir** (tekrar-sarma; son
   tanımdan değil). Gerileme zincire taşınmaz; reddedilen adayın paketi
   kanıt olarak kalır.
6. **Tekrar tespiti (W9-B3)** — her adayın tanım parmak izi (`aircraft_def`
   + `autopilot_def` + profil; `generation` / `name` / `aircraft_id` gibi
   üst verilerden bağımsız kanonik sha256) hesaplanır. Aday tanımı **aynı
   şampiyona** karşı (dönem anahtarı = şampiyon nesli) daha önce
   değerlendirilmiş bir tanımla birebir aynıysa o tur eşleştirilmiş uçuş
   YAPMADAN `held` kaydedilir: `promotion.decision="held"`,
   `promotion.duplicate_of=<önceki generation>`, kayıtta `duplicate_of`,
   `promotion.paired=False`, `promotion.incumbent_seed=None` ve açık Türkçe
   `note`. `stopped_reason` bundan etkilenmez; plateau zincirinde tur durgun
   sayılır. Aynı tanım farklı şampiyon döneminde (ör. yeni şampiyondan
   sonra) tekrar oluşursa yeni değerlendirmedir (eşleştirilmiş koşu yapılır).
   Not: adayı üreten `evolve_generation` tek nesil koşumunu yine yapar;
   tekrar tespiti ikinci (eşleştirilmiş şampiyon) uçuşu ve karşılaştırmayı
   atlar.
7. **Defter + plateau** — plateau kararı ham nesil zinciri yerine
   **şampiyon zinciri** üzerinden verilir: son 3 turdaki iktidardaki
   şampiyonun bileşik skorlarının (eşleştirilmiş/CRN skorları) net
   iyileşmesi <%0.05 pp ise plateau (plan.md §2 karar 17) → karar zinciri
   ANINDA durdurmaz, A7 boost merdiveni devreye girer; yalnız tavan adımdan
   (×4) sonra da durgunluk sürerse ERKEN DURAR. Pencere dolmadıysa karar
   `insufficient`'tir ve koşum SÜRER — yetersiz veri plateau sayılmaz,
   varsayım YOKTUR. `--no-early-stop` (`early_stop=False`) erken duruşu
   kapatır: tavan boost'ta durgunluk sürse de planlanan `--n` neslin tamamı
   koşulur (`stopped_reason="completed"`; süre bütçesi yine geçerlidir).
8. **Süre bütçesi** — `--max-minutes` aşıldığında YENİ nesil başlatılmaz
   (yumuşak sınır: denetim nesil sınırlarında yapılır, koşan nesil
   kesilmez); eşleştirilmiş koşu süresi bütçeye dâhildir.
9. **Hata toleransı** — bir nesil patlarsa (eşleştirilmiş şampiyon koşumu
   dâhil) kalan nesiller DURMAZ: hata rapora + olay günlüğüne yazılır ve
   zincir **şampiyon paketten** sürer. Yalnız taban (gen_000) patlarsa
   zincir kurulamaz → çıkış kodu 2.
10. **Olay günlüğü** — sürücü katmanı `gen_started` / `gen_completed` /
    `gen_failed` / `promotion` / `multigen_complete` satırları ekler;
    koşum katmanının kendi olayları (`gen0_run_complete`, `gen_evolved`,
    `gen_evolve_failed`) aynen sürer. `gen_completed` `max_g_p99` yanında
    `max_g_robust` taşır; `promotion` olayı `paired`, `incumbent_seed`,
    aday/şampiyonun `*_max_g_p99` + `*_max_g_robust` değerleri ve tekrar
    turunda `duplicate_of` alanlarını taşır (tümü metin, JSONL güvenliği).
11. **Nesil süreleri** — her nesil turu bitince `<root>/epoch_times.json`
    güncellenir (`epochs[i] = {generation, seed, status, mode, wall_s,
    run_wall_s, paired, paired_wall_s?, duplicate_of?, gradient_wall_s?}` +
    `total_wall_s`); zincir sonunda tam rapor
    `<root>/run_generations_report.json` dosyasına yazılır ve CLI
    `Nesil süreleri` satırını basar. `timelapse.build` bu kayıttan
    nesil süresini okuyup oynatıcı etiketinde (`Gen 5 · süre 71,2 sn`)
    gösterir.

Tohum politikası: her evrim turu kendi senaryo havuzu tohumuyla koşar
(`seed = base_seed + generation`); aynı tur içinde aday ve şampiyon AYNI
havuzda eşleştirilir (CRN), ancak ardışık turların havuzları farklıdır —
turlar arası şampiyon skoru kıyası (plateau zinciri) bu yüzden hâlâ havuz
gürültüsünü taşır (dürüstlük notu).

### Şampiyon Seçim Kuralı (plan A5 maddesi + W9-B3, `orchestrator.selection`)

Gece zinciri önce "son nesil" tanımını **doğrusal** taşıyordu: kötüleşen bir
tur sonraki turların tabanı olmaya devam ediyor, gerileme kalıcılaşıyordu
(gerileme koruması yok). Şimdi zincir bir **şampiyon** taşır ve her aday
eşleştirilmiş (aynı havuz/CRN) bileşik skorla kıyaslanır:

| Bileşen | Ağırlık | Yön | Gerekçe (plan.md / W9-B3) |
|---|---|---|---|
| `success_rate` | 1.0 | yukarı | karar 16: "%99 görev başarısı" birincil hedef |
| `partial_success_rate` | 0.5 | yukarı | §6: go-around = yarı başarı (tamın yarısı değer) |
| `max_g_robust` (yoksa `max_g_p99`) | 0.2 | ters (G Ceza ölçeği) | karar 16: max G ≤ 3.0; W9: 0.3 → 0.2 |
| `tailstrike_rate` | 0.2 (yalnız oran > 0) | negatif ceza | W8'de 0 oran her skora sabit +0.1 ekliyordu; kaldırıldı |

**Sağlam G (`robust_max_g`)**: havuzdaki `max_g` değerlerinin en yüksek
`ROBUST_G_TOP_N = 2` tanesinin ortalamasıdır. W8 kusuru: `max_g_p99` kuralı
`ceil(0.99·(n−1))` ile n=20'de sıralı dizinin **maksimumunu** verir; tek bir
uç uçuş (ör. sensor_noise/hard-landing) tüm G bileşenini belirlerdi. Üst-2
ortalaması o uçuşu seyreltir (bir 4,0 g + 19×1,2 g → 2,6), iki kötü uçuş yine
de cezayı taşır; n=1'de değerin kendisine eşitlenir. `flight_summaries.json`
yoksa/eski çağıran `max_g_robust` vermezse skor `max_g_p99`'a düşer (geriye
uyum). Rapor/olayda her iki G değeri de ayrı alanlarda görünür.

**Skor formülü** (ölçülebilir bileşenler üzerinden):

```text
G_içerik(g):  g ≤ 1.0 → 1.0
              1.0 < g ≤ 3.0 → (3.0 − g) / 2.0       # karar 16 sınırına lineer
              g > 3.0 → max(−1.0, −(g − 3.0))       # sert ceza; g ≥ 4.0'da doyar
pay   = 1.0·başarı + 0.5·yarı + 0.2·G_içerik − (tailstrike > 0 ise) 0.2·tailstrike_rate
payda = 1.0 + 0.5 + 0.2 + (tailstrike > 0 ise) 0.2   # ölçülemeyen bileşen düşer
skor  = kırp(pay / payda, 0, 1)
```

- **G cezası** (`max_g_robust` yoksa `max_g_p99`, [-1, 1]): `g ≤ 1.0` → tam
  puan; `1.0–3.0` arası lineer 1.0 → 0.0; **`g > 3.0` sert ceza** — ceza
  eğimi ödül eğiminin iki katıdır ve `g ≥ 4.0`'ta doyar (bileşen −1.0;
  ağırlıkla −0.2).
- **Tailstrike yalnız cezadır**: oran 0 iken bileşen skora ve aktif ağırlığa
  GİRMEZ (W8'de 30 neslin tamamında tailstrike 0 olduğundan eski ters
  bileşen her skora sabit +0.1 ekliyor, hiçbir adayı ayırt etmiyordu); oran
  > 0 iken `−0.2·tailstrike_rate` katkısı ve 0.2 aktif ağırlığı ile gerçek
  cezadır.
- **Skor** 0..1 aralığında ve mono yukarıdır; ölçülemeyen bileşen skora
  girmez, ağırlığı normalizatörden düşer (varsayım yok — eksik ölçüm sıfır
  SAYILMAZ).
- **Örnek hesaplar (W8 sayıları, tailstrike 0 → payda 1.7)**:
  - taban %90 / p99 3.205: `(0.90 + 0.2·(−0.205)) / 1.7 = 0.5053`
  - aday %100 / p99 3.586: `(1.00 + 0.2·(−0.586)) / 1.7 = 0.5193` → tabanı
    geçer (+0.0140; eski formülde 0.5121 < 0.5443 kalıyordu)
  - ağır G %100 / p99 4.0: `(1.00 + 0.2·(−1.0)) / 1.7 = 0.4706` → %90 / 3.205
    tabanına açık farkla kaybeder (−0.0347)
  - yumuşak %100 / p99 1.0: `1.20 / 1.7 = 0.7059`; %20 tailstrike eklenirse
    `(1.20 − 0.04) / 1.9 = 0.6105`
  - `test_multigen` beklentileri: %50 / 1.2 → 0.4000; %100 / 1.2 → 0.6941;
    %66.67 / 1.2 → 0.4980; %100 / 1.0 → 0.7059.
- **Karar eşiği**: `aday > şampiyon + 0.0001` (%0.01 pp — tie breaker;
  küçük havuz gürültüsünde kura-üstü farklar şampiyon değiştiremez).
  Aksi her durumda `held`: şampiyon tanımı zincirde KALIR.
- **Eşleştirilmiş vs `--no-paired`**: varsayılan `paired=True` aday ve
  şampiyonu aynı havuzda koşar (CRN); `--no-paired` eski kıyaslamaya döner
  (sağlam G yine uygulanır, ama şampiyonun skoru kendi son ölçümünden gelir).
- **Tekrar tespiti**: aynı şampiyon döneminde (dönem anahtarı = şampiyon
  nesli) aynı kanonik tanım parmak izi ikinci kez üretilirse eşleştirilmiş
  uçuş yapılmaz; `held` + `duplicate_of` + açık `note` raporlanır.
- **Plateau artık şampiyon zinciri üzerindendir**: son 3 turdaki
  İKTİDARDAKİ şampiyon skorlarının (eşleştirilmiş/CRN skorları) net
  iyileşmesi ölçülür; held turlarda şampiyonun taze eşleştirilmiş skoru
  zincire girer; tekrar turları durgun tur sayılır.

`CompositeScore` bileşen katkılarını `contributions()` ile de raporlar
(`max_g_p99` anahtarı G katkısını taşır; `tailstrike_rate` yalnız > 0 iken
vardır); `promotion` olayı ve zincir kayıtları aday/şampiyon skorlarını ve
iki tarafın p99 + sağlam G değerlerini ayrı ayrı taşır (kanıt denetlenebilir).

### Örnek çıktı biçimi (W9-B3; değerler temsilîdir)

```text
$ python -m orchestrator.cli run-gens --n 3 --count 20 --seed 43
Çok-nesilli koşum tamamlandı (plan.md §8 gece koşusu sürücüsü)
Plan / sonuç     : 3 nesil → 3 tamam, 0 hata
Eşleştirilmiş değ.: açık (şampiyon her turda adayla aynı havuzda koşuldu)
Nesil zinciri:
  gen_000 tohum=43  tam=%90.00  max_g_p99=3.205  g_robust=2.900  skor=0.5053  süre=41.6sn  OK
  gen_001 tohum=44  tam=%100.00  max_g_p99=3.586  g_robust=3.100  skor=0.5193  süre=58.2sn  OK  [şampiyon değişti (eşleştirilmiş): aday 0.5193 vs şampiyon 0.5053]  (aksiyon: 4 uygulandı / 1 atlandı)
Şampiyon        : gen_001 (skor 0.5193)
Hata listesi     : yok
Plateau kararı   : ...
Durma nedeni     : completed (planlanan nesiller tamamlandı)
Toplam süre      : 176.09 sn (bütçe: 30 dk)
Nesil süreleri   : gen_000 41.6sn · gen_001 58.2sn · gen_002 ...
Süre kaydı       : epoch_times.json
Rapor dosyası    : run_generations_report.json
Olay günlüğü     : artifacts\gen_events.jsonl
```

Zincir kaydındaki W9-B3 alanları (örnek gen_001):

| Alan | Örnek | Anlam |
|---|---|---|
| `score` | 0.5193 | adayın kendi bileşik skoru (eşleştirilmiş havuzda) |
| `paired_incumbent_score` | 0.5053 | eşleştirilmiş şampiyonun aynı havuzdaki skoru |
| `max_g_p99` / `max_g_robust` | 3.586 / 3.100 | adayın p99 ve üst-2 ort. G değerleri |
| `paired_incumbent_max_g_p99` / `_robust` | 3.205 / 2.900 | eşleştirilmiş şampiyonun G değerleri |
| `incumbent_seed` | 44 | eşleştirilmiş koşunun tohumu |
| `duplicate_of` | (yok; tekrar turunda ör. 2) | aynı tanımın önceki değerlendirme nesli |
| `promotion.paired` / `promotion.incumbent_seed` | `true` / 44 | karar bloğunun eşleştirme kanıtı |

Olay günlüğündeki sürücü zinciri (koşum katmanı olayları araya serpilir):

```text
gen_completed      generation=000 success_rate=0.9000 max_g_p99=3.205 max_g_robust=2.900 plateau=insufficient
gen_started        generation=001 seed=44 source=artifacts\gen0_run\gen_000
gen_evolved        ... actions_total="5 (4 uygulandı, 0 kırpıldı, 1 atlandı)" max_g_p99="3.205 → 3.586" twin_mode=real
gen_completed      generation=001 success_rate=1.0000 max_g_p99=3.586 max_g_robust=3.100 plateau=insufficient actions="4 uygulandı / 1 atlandı"
promotion          generation=001 decision=promoted candidate_score=0.519294 incumbent_score=0.505294 margin=+0.014000 threshold=0.000100 champion_generation=001 paired=True incumbent_seed=44 candidate_max_g_p99=3.586 candidate_max_g_robust=3.100 incumbent_max_g_p99=3.205 incumbent_max_g_robust=2.900 note="..."
multigen_complete  n_planned=3 completed=3 failed=0 stopped_reason=completed plateau_status=... champion_generation=001 champion_score=0.519294 total_wall_s=...
```

Tekrar tespiti turunda `promotion` olayı `paired=False`, `incumbent_seed=-`,
`duplicate_of=002` ve açık `note` taşır; `gen_completed` olayı da
`max_g_robust` alanını içerir. Eşleştirilmiş şampiyon koşumu
`incumbent_eval/artifacts/genN_run/` altına yazılır; süresi
`epoch_times.json` içinde `paired_wall_s` olarak ayrıca görünür.

`held` durumunda sonraki turun `gen_started.source` alanı ŞAMPİYONUN
paketini gösterir (tekrar-sarma kanıtı: kaynak, reddedilen son tur değil
şampiyondur); `promoted` durumunda ise adayın paketini gösterir ve
`champion_generation` ilerler.

### Dürüstlük notu (bu çıktı nasıl okunur)

- **Mekanizma kanıtı**: taban → evrim turu (twin real) → eşleştirilmiş
  şampiyon koşusu (`incumbent_eval/`) → aynı-havuz skor kararı → birleşik
  defter → plateau kararı → `multigen_complete`.
- **Aynı tur içinde aday ve şampiyon aynı havuzdadır (CRN)**; W8'in
  "her nesil farklı tohum" kusuru kapandı. Ancak ardışık turlar farklı
  tohumlarla koşar: plateau zinciri turlar arası skorları kıyasladığı için
  hâlâ havuz gürültüsü taşır (havuzu büyütmek ≥100 senaryo ayrı bir adım).
- **Sağlam G (üst-2 ort.) p99'un n=20'de maksimum olma kusurunu seyreltir**;
  p99 ve sağlam G rapor/olayda ayrı ayrı durur, böylece iki istatistik
  denetlenebilir. `max_g_p99` hâlâ sözleşme alanıdır ve raporda korunur.
- **Skor dengesi (W9-B3)**: başarı ×1.0, yarı başarı ×0.5, G ×0.2,
  tailstrike cezası yalnız oran > 0 iken ×0.2. %100 / p99 3.586 adayı
  %90 / 3.205 tabanını geçer; ağır G (%100 / 4.0) aynı tabana kaybeder;
  tailstrike 0 artık sabit +0.1 eklemez.
- **Tekrar tespiti**: aynı şampiyona karşı aynı kanonik tanım ikinci kez
  üretilirse eşleştirilmiş uçuş yapılmadan `held` + `duplicate_of` yazılır;
  adayı üreten `evolve_generation` koşumu bu turda yine yapılmıştır (tekrar
  tespiti ikinci uçuşu ve karşılaştırmayı atlar; `stopped_reason` değişmez).
- **Plateau kararı şampiyon zincirinden gelir**: karar, son 3 turdaki
  iktidardaki şampiyonun eşleştirilmiş bileşik skorları üzerinden verilir
  (ham oran defteri yalnız A7 strateji girdisinde kullanılır); eski
  turlardan kalan paketler karara karışmaz.

### API

- `orchestrator.multigen.run_generations(n_generations=2, count=3,
  base_seed=43, max_minutes=30.0, out_root=None, *, early_stop=True,
  base_use_twin=True, paired=True)` — sürücü çekirdeği. Dönen rapor:
  `generations` (nesil başına `success_rate` / `max_g_p99` / `max_g_robust`
  / `max_g_peak` / `tailstrike_rate` / adayın kendi bileşik skoru `score` /
  `wall_s` + `plateau_status`; evrim turlarında `paired`,
  `paired_incumbent_score`, `paired_incumbent_max_g_p99` /
  `paired_incumbent_max_g_robust`, `incumbent_seed`, `duplicate_of`,
  `definition_fingerprint`, aksiyon sayıları ve `promotion` karar bloğu:
  `decision`/`candidate_score`/`incumbent_score`/`margin`/`threshold`/
  `champion_generation`/`paired`/`incumbent_seed`/iki tarafın G değerleri/
  `duplicate_of`/`note`), `errors` (hata listesi), `completed` / `failed`,
  `paired` (üst düzey bayrak), final `champion` bloğu
  (`generation`/`score`/`snapshot_dir`), son `plateau` kararı (şampiyon
  zinciri üzerinden; status/detected/improvement_pct/evaluated/note),
  `stopped_reason` (`completed` | `plateau` | `time_budget` |
  `base_generation_failed`), `epoch_times` (her tur `wall_s`/`run_wall_s` +
  `paired`/`paired_wall_s`/`duplicate_of`), toplam `wall_s` ve
  `events_path`/`report_path`/`epoch_times_path`.
- `orchestrator.selection.score(metrics)` / `composite_score(metrics)` —
  ölçüm sözlüğünü bileşik şampiyon skoruna indirger (0..1; ağırlık tablosu
  yukarıda; `max_g_robust` varsa G onu kullanır, yoksa `max_g_p99`; eksik
  bileşen hariç tutulur, varsayım yok).
- `orchestrator.selection.robust_max_g(values)` — havuzdaki `max_g`
  değerlerinin üst-2 ortalaması (sağlam G); geçerli değer yoksa `None`.
- `orchestrator.selection.decide_promotion(candidate, incumbent)` —
  `PromotionDecision` üretir: `decision` (`promoted`/`held`), skorlar,
  `margin`, `threshold` (%0.01 pp tie-breaker) ve Türkçe `note`.
- `orchestrator.selection.CompositeScore` — donmuş bileşen kaydı;
  `value` (skor), `contributions()` (ağırlıklı bileşen kanıtı),
  `g_value` (`max_g_robust` varsa o, yoksa `max_g_p99`), `g_component`
  (G Ceza ölçeği), `tailstrike_component` (yalnız > 0 iken negatif)
  erişimcileri.
- `orchestrator.cli run-gens --no-paired` — eşleştirilmiş değerlendirmeyi
  kapatır (varsayılan açık); `--dry-run` eşleştirme durumunu, yeni skor
  formülünü, sağlam G'yi ve tekrar tespitini basar.

## Gen 0 Planlama (plan.md §11 Faz 1)

`plan-gen0`, Gen 0 taban çizgisi koşusunun planını üretir. Plan kendisi hesap
koşmaz (plan.md §3); A3/A4/A6'nın üreteceği sözleşmeleri referanslar ve koşum
bütçelerini sabitler. JSON çıktısı `artifacts/gen0/plan.json` altına yazılır
(`artifacts/` gitignored; plan dosyası yeniden üretilebilir).

### Varsayılanlar (plan.md karar kaydından)

| Alan | Varsayılan | Kaynak |
|---|---|---|
| `aircraft_id` | `f16_base` | karar 29: Gen 0 = insanlı F-16 referansı |
| `autopilot` | `px4_default` | §5 Gen 0: hazır jet + PX4 varsayılan kazançlar |
| `scenario_pool_size` | `1500` | A3 grid havuzu (karar 7; tam ölçek Faz 6) |
| `tier1_budget` | `1000000` | karar 18 / §4: Tier-1 ~1M koşu ölçeği |
| `tier2_budget` | `30000` | karar 19: Tier-2 30–50k bandının alt ucu |
| `workers` | `5` | karar 24: 5 çekirdek → 5 süreç |
| `mission_profile` | `full_mission_v1` | §6: kalkış→tırmanış→seyir→yaklaşma→iniş |
| `contracts` | 7 şema listesi | §14.3: donmuş sözleşmeler (salt okuma) |

`build_plan`, `OrchestratorConfig` ile ortak anahtarları takma ad olarak kabul
eder (`tier1_scenarios` → `tier1_budget`, `tier2_validations` → `tier2_budget`,
`max_processes` → `workers`); bilinmeyen anahtarlar yoksayılır.

### Doğrulama (`validate_plan`)

- `tier2_budget ≤ tier1_budget × %5` — plan.md §4 iki kademeli huni oranı.
- `scenario_pool_size ≤ tier1_budget` — havuz, Tier-1 bütçesini aşamaz.
- Bütçeler/havuz/işçi sayısı ≥ 1; kimlik alanları boş olamaz.

İhlal varsa **hiçbir dosya yazılmaz**, ihlaller yazdırılır ve çıkış `2` olur.

### Olay günlüğü

`plan-gen0` (dry-run olmayan) yazımdan sonra kök dizindeki
`gen_events.jsonl`'ye append-only bir `gen0_planned` satırı ekler
(`orchestrator.state.append_event`); `gen_state.json` faz şeması
değişmez. `--dry-run` modunda olay kaydedilmez.

## Faz Makinesi (plan.md §4)

`idle → designing → scenario_pool → tier1 → tier2 → rca → snapshot → done`

Geriye dönük geçiş `ValueError` üretir; tanımsız faz adı da reddedilir.

## Sahiplik (plan.md §14.2, §14.4)

- Yazma hakkı: **yalnızca A1**, yalnızca `orchestrator/` klasöründe.
- Üretilen: `gen_state.json` (gen kök dizininde).
- Tüketilen: `config.json` (okur), tüm sözleşmeler yalnızca okuma amaçlı.
- Diğer agent'lar (A2-A10) bu klasöre yazamaz; `config.json` şemasına
  değişiklik ancak A1 onayıyla yapılır.

## Örnek `config.json`

```json
{
  "root": ".",
  "generations": 20,
  "tier1_scenarios": 1000000,
  "tier2_validations": 30000,
  "tier2_sample_seed": 42,
  "max_processes": 5,
  "tier2_max_concurrent": 3,
  "plateau_window": 3,
  "plateau_threshold_pct": 0.05,
  "target_success_rate": 0.99,
  "target_max_g": 3.0,
  "wind_max_kt": 40,
  "overload_pct": 20
}
```

Bilinmeyen anahtarlar hata vermez; `extra` sözlüğüne alınır (ileri uyumluluk).
Kısıtlar: `tier2_validations <= tier1_scenarios`, oranlar 0-1 aralığında,
`wind_max_kt > 0`, `overload_pct >= 0` (tam liste: `OrchestratorConfig.validate`).

## Kısıtlar

- Python 3.11+, yalnızca standart kütüphane; dış bağımlılık yok.
- Satır uzunluğu ≤ 100 (ruff); tam tip ipuçları + Türkçe docstring'ler.

## W9 kapanış notları (keşif rotasyonu, morf önerisi, iniş ek süresi)

- **Keşif rotasyonu:** `multigen.run_generations` her evrim turunda
  `evolve_generation(..., exploration_round=nesil − EXPLORATION_START_GENERATION)`
  geçirir (`metrics.strategy.EXPLORATION_START_GENERATION = 2`). gen_001
  yalnız RCA aksiyonları + morf; gen_002'den itibaren her turda havuzdan
  sıradaki canlı hedef (yaw/roll/heading/flare kazançları, `wing.area`,
  `landing_gear.height`) eklenir → aday tanımları periyoda girmez
  (`duplicate_of` yalnız güvenlik ağıdır). `evolve_generation` doğrudan
  çağrıldığında `exploration_round=None` ise slot `stagnant_rounds − 2`'dir.
- **Morf öneri döngüsü:** `evolve_generation` morf turunu `target_generation − 1`
  ile seçer (`airframe.morphology.morph_proposal_for_round`: planform,
  planform, auto). `morph_optimizer.proposal` raporda görünür.
- **İniş ek süresi:** `runner_jsbsim.flight` 760 sn görev sonunda kısa
  finâlde alçalan uçağa `LANDING_GRACE_S = 30 sn` ek süre tanır (ayrıntı:
  `runner_jsbsim/README.md`).
- **W9b kısa probe (6 nesil × 8 senaryo):** gen_000 %87,5 full → gen_001
  (morf planform adımı) %100 full, eşleştirilmiş skor 0,5435 → 0,6062
  **promoted**; gen_002..005 keşif hedefleriyle farklı adaylar üretti,
  hiçbiri tekrar değil, şampiyon gen_001 korundu.
