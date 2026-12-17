# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/) · Sürümleme: [SemVer](https://semver.org/)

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
