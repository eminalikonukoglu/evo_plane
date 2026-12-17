# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/) · Sürümleme: [SemVer](https://semver.org/)

## [0.5.0] - 2026-12-17/18 (gece vardiyası)

### Added — Faz 1 kapanışı (kapalı döngü GERÇEK)
- **A5:** Gerçek `PX4Twin.step()` — ampirik polarite probuyla (JSBSim f16 üzerinde ölçülmüş: elevator += burun aşağı, rudder havada ters) PID hukuku; sentetik bitki doğrulaması **22/22 PASS** (`px4_twin/verification.py`); dönüş sözleşmesi: 6 drivable kanal sözlüğü (`af7ec33`).
- **A4:** İkiz komut bağlama — `--twin real|fallback`; fallback Gen-0 v1 ile **bayt-bayt özdeş**, real modda 3/3 uçuş uçtan uca tamam; ilk ölçülmüş evrim hedefi: **yatay tutuş** (merkez hattı 246–3.292 m açılıyor, G ~2,5→1,5) (`804604c`).
- **A1:** `run-gen0` uçtan uca mini-nesil — plan→senaryo→gerçek koşum→metrik→snapshot(sha256 doğrulandı)→olay günlüğü; Gen 0 tabanı: **%33,3 tam başarı** (`04934c6`).
- **A10:** İş-mantığı test paketi: **21 → 123 test** (`22c4d81`).

### Added — Faz 1 (dalga 5, ajanlar paralel)
- **A2:** F-16U dönüşüm katmanı (`ConversionSpec`/`convert`/`compare`: pilot −136 kg, aviyonik +45 kg, payload 0–200 kg, %MAC ilk-geçiş tahmini) + **parametrik f16 XML üreticisi** (`export_f16_variant`: gerçek JSBSim `f16.xml`'i patch'leyip self-contained varyant dizini yazar; JSBSim `load_model` + `load_ic` ile doğrulandı; `mass_balance_xml` çift-sayım hatası düzeltildi) (`8435263`, `bbf2e7e`).
- **A4:** jsbsim 1.3.3 `.venv`'e kuruldu; **smoke test** (f16 + reset00, gerçek koşum) → Tier-1 maliyet sabiti: 0,019–0,020 ms/adım, tam görev ≈ 1,16 sn, 1M/5 işçi ≈ 65 saat üst sınır (dengeleyici kollar plan §10'a işlendi) (`086807a`).
- **A5:** f16 FCS ↔ PX4 kanal haritası: ham XML'den doğrulanmış **10 gerçek kanal**, `drivable`/gömülü-yasa bayrakları, bypass raporu (Risk 1) (`65c0a32`).
- **A6:** Tier-2 readiness taraması: bu makine **WSL_ONLY** (yalnız docker-desktop dağıtımı); `BridgeConfig` + `launch_command` (`make px4_sitl jsbsim_f16u_jet`) + sıralı `setup_plan` merdiveni; kurulum sabah onayına bırakıldı (`0ebc7f5`).
- **A1:** Gen 0 plan üretici (`plan-gen0`, %5 huni kuralı, append-only olay günlüğü) (`22a4fa0`).
- **A3:** Tam görev profili motoru: 6 fazlı F-16 ölçekli profil (760 sn), rüzgâr zarf ölçekleme, sözleşme-uyumlu senaryo üretimi (`22a4fa0`).
- **A7:** Kök neden → evrim aksiyonu haritası (16 aksiyon, birleştirme + ağırlık sıralaması) (`96bfbdb`).
- **A8:** Snapshot okuyucu: `verify_hashes` (yeniden sha256), `diff_generation` (nesil delta raporu), CLI (`verify`/`diff`) (`63ff14b`).
- **A10:** İş-mantığı test paketi: **21 → 123 test** (6 yeni dosya, <4 sn) (`22c4d81`).

### Changed
- Remote URL'e kullanıcı adı gömüldü — GCM iki-hesap belirsizliği giderildi, etkileşimsiz push çalışıyor.
- Dependabot PR'leri birleştirildi: actions/checkout v7, actions/setup-python v7 (`c93d900`).
- README hero görseli tam genişlik; görseller `assets/`'e alındı, galeri bölümü (`78bf0c0`, `b2e164e`).

### Decisions
- **Faz 0 kapatıldı:** jet modeli taraması → **F-16** (tek `PRODUCTION` modeli; rapor `docs/jet_model_scan.md`) (`351f928`).
- **Karar 29:** F-16 → F-16U insansızlaştırma hattı; Gen 0 = insanlı referans (`a3cebec`).

## [0.4.1] - 2026-12-17

### Added
- **Dalga 0:** A1 orkestratör (`config`/`state`/CLI); A3 senaryo motoru (1.500 grid köşesi + seeded Monte Carlo, deterministik); A10 sözleşme altyapısı (7 JSON Schema + geçerli örnekler + `OWNERSHIP.toml`) ve 21 test.
- **Dalga 1:** A2 gövde (`AircraftDefinition`, sabit `LimitBox`, XML export iskeleti, lazy AeroSandbox); A4 JSBSim koşumcu (`Tier1Runner`, 5 işçi, batching gerçek); A5 PX4 ikizi (`PX4Twin` sözleşme gidiş-dönüşü + gerçek PID/slew/saturation yardımcıları); A6 PX4 SITL (`Tier2Runner`, **gerçek** `detect_wsl()`/`check_px4_install()`).
- **Dalga 2:** A7 metrik/RCA motoru (**gerçek** `evaluate`, kural tabanlı `classify_root_cause`, `detect_plateau`); A8 snapshot yazarı (`gen_NNN` paketi, sha256'lı manifest, parquet→jsonl fallback); A9 timelapse oynatıcı (tek sayfalık HTML, 4 panel: tel kafes canvas / Mermaid / yörünge SVG / performans eğrileri + generation slider).
- Tanıtım videosu (`assets/evolution_concept.mp4`) ve README gömümü.
- Üçüncü taraf bildirim dosyası (`THIRD_PARTY_NOTICES.md`) + README teşekkür tablosu.

### Changed
- `pyproject.toml`: lisans alanı SPDX biçimine geçildi (setuptools ≥77 uyumu).
- Kod tabanındaki tür hataları ruff TRY004 gereği `ValueError` → `TypeError` olarak ayrıştırıldı.

### Fixed
- `cg_fraction` sözleşme örneği 0.42 → 0.31 (sabit limit kutusuyla uyum — A2 çapraz bulgusu).
- A8: `champion_flight` boş payload durumunda sıfır satırlık jsonl yazımı (sözleşmedeki `minLength: 1` korunur).

## [0.4.0] - 2026-12-17

### Added
- 30 kararlık tasarım anketi sonuçları; plan v0.4 olarak `plan.md`'de (Karar Kaydı §2).
- 10-Agent paralel yürütme mimarisi: A1–A10 rolleri, klasör sahipliği, 7 donmuş sözleşme, dalgalar (plan §14).
- Profesyonel repo iskeleti: README, CI (lint + test), pyproject, .editorconfig, pre-commit.
- `contracts/`: 7 JSON Schema sözleşmesi + geçerli örnekler + `OWNERSHIP.toml` sahiplik tablosu.
- A1–A9 modül iskeletleri (typed stub'lar) + A10 testleri (`test_contracts`, `test_ownership`).
- Katkı altyapısı: CONTRIBUTING, PR/issue şablonları, geliştirme kurulum betikleri.
