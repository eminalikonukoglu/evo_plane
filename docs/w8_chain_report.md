# W8 — 30 Epokluk Evrim Koşusu (2026-12-22)

`python -m orchestrator.cli run-gens --n 30 --count 20 --seed 43 --root artifacts/w8_chain --max-minutes 180 --no-early-stop`

- **Kurulum:** adil taban — gen_000 dâhil tüm nesiller twin-real (`use_twin_commands=True`); 20 senaryo/epok, 5 işçi, gradyan kanat bacağı açık; `--no-early-stop` ile plateau erken duruşu kapalı (30 neslin tamamı koşuldu).
- **Sonuç:** **30/30 tamam, 0 hata**, durma nedeni `completed` (plateau kararı `detected=True`, iyileşme %0,0); toplam **1343.8 sn = 22.4 dk**; epok süreleri toplamı 1330.8 sn, ortalama **44.4 sn** (en kısa 40.6, en uzun 51.7; medyan 44.1 sn).
- **Şampiyon:** **gen_014** — skor **0.5515** (%95 tam başarı, max G p99 3,240). Taban gen_000: %90, p99 3,205, skor 0,5443. Promoted nesiller: gen_014.
- **%100 tam başarıya ulaşan adaylar:** gen_003, gen_008 (G cezası yüzünden `held`).
- **Kaynaklar:** süreler `artifacts/w8_chain/epoch_times.json` (her epokta güncellendi); tam rapor `artifacts/w8_chain/run_generations_report.json`; olay günlüğü `artifacts/w8_chain/artifacts/gen_events.jsonl`; koşum logu `artifacts/w8_chain_run.log`.
- **HTML oynatıcı:** `artifacts/preview_w8/index.html` (30 nesil, dört panel gerçek; alt etiket `Gen g · sıra/30 · süre X,X sn`). Üretim: `python -m timelapse.build --from-run artifacts/w8_chain/artifacts/gen0_run ... --from-run artifacts/w8_chain/artifacts/gen29_run --out artifacts/preview_w8`. Headless Edge ile doğrulandı (etiket: `Gen 0 · 1/30 · süre 43,9 sn`).

## Epok tablosu

| Epok | Mod | Tohum | Süre (sn) | Tam başarı | max G p99 | Skor | Karar | Aksiyon (uyg./top.) |
|------|-----|-------|-----------|------------|-----------|------|-------|---------------------|
| gen_000 | base | 43 | 43.8 | %90 | 3.205 | 0.5443 | taban | - |
| gen_001 | evolve | 44 | 44.0 | %90 | 3.331 | 0.5129 | held | 4/5 |
| gen_002 | evolve | 45 | 44.1 | %90 | 3.633 | 0.4800 | held | 4/5 |
| gen_003 | evolve | 46 | 48.4 | %100 | 3.586 | 0.5121 | held | 4/5 |
| gen_004 | evolve | 47 | 45.5 | %85 | 3.567 | 0.4775 | held | 4/5 |
| gen_005 | evolve | 48 | 46.3 | %95 | 3.943 | 0.4460 | held | 4/5 |
| gen_006 | evolve | 49 | 46.1 | %85 | 3.760 | 0.4485 | held | 4/5 |
| gen_007 | evolve | 50 | 44.3 | %90 | 3.616 | 0.4701 | held | 4/5 |
| gen_008 | evolve | 51 | 43.2 | %100 | 3.656 | 0.5015 | held | 4/5 |
| gen_009 | evolve | 52 | 42.0 | %90 | 3.606 | 0.4715 | held | 4/5 |
| gen_010 | evolve | 53 | 42.4 | %90 | 3.407 | 0.5140 | held | 4/5 |
| gen_011 | evolve | 54 | 41.8 | %95 | 3.630 | 0.4931 | held | 4/5 |
| gen_012 | evolve | 55 | 45.0 | %95 | 3.914 | 0.4504 | held | 4/5 |
| gen_013 | evolve | 56 | 41.8 | %90 | 3.184 | 0.5349 | held | 4/5 |
| gen_014 | evolve | 57 | 42.2 | %95 | 3.240 | 0.5515 | **promoted** | 4/5 |
| gen_015 | evolve | 58 | 41.4 | %85 | 3.888 | 0.4044 | held | 4/5 |
| gen_016 | evolve | 59 | 42.0 | %90 | 3.612 | 0.4832 | held | 4/5 |
| gen_017 | evolve | 60 | 40.6 | %95 | 3.397 | 0.5279 | held | 4/5 |
| gen_018 | evolve | 61 | 40.7 | %80 | 3.276 | 0.5086 | held | 4/5 |
| gen_019 | evolve | 62 | 46.9 | %90 | 3.376 | 0.5186 | held | 4/5 |
| gen_020 | evolve | 63 | 45.7 | %90 | 3.470 | 0.5046 | held | 4/5 |
| gen_021 | evolve | 64 | 43.0 | %90 | 3.525 | 0.4837 | held | 4/5 |
| gen_022 | evolve | 65 | 45.2 | %85 | 3.245 | 0.5258 | held | 4/5 |
| gen_023 | evolve | 66 | 50.8 | %85 | 3.266 | 0.5226 | held | 4/5 |
| gen_024 | evolve | 67 | 51.1 | %85 | 3.415 | 0.5003 | held | 4/5 |
| gen_025 | evolve | 68 | 43.3 | %95 | 3.592 | 0.4987 | held | 4/5 |
| gen_026 | evolve | 69 | 44.1 | %95 | 3.421 | 0.5118 | held | 4/5 |
| gen_027 | evolve | 70 | 41.2 | %95 | 3.275 | 0.5463 | held | 4/5 |
| gen_028 | evolve | 71 | 45.0 | %95 | 3.506 | 0.5116 | held | 4/5 |
| gen_029 | evolve | 72 | 47.3 | %90 | 4.008 | 0.4125 | held | 4/5 |

## Dürüst değerlendirme

1. **Taban zaten yüksek:** twin-real gen_000 %90 tam başarı ve 3,205 max G p99 ile 0,5443 skorla başladı (W7 düzeltmeleri sonrası: kalkış geçişi temiz, kaza yok). 29 evrim turu boyunca yalnız **gen_014** şampiyonu geçebildi (%95, p99 3,240, skor 0,5515 → **+0,0072**); diğer 28 aday `held` kaldı (skorlar 0,4044–0,5463).
2. **Başarı ↔ G ödünleşimi:** gen_003 ve gen_008 %100 tam başarıya ulaştı ama p99 3,59/3,66 → G cezası (bileşik skorda `max_g_p99` ters ×0,3) gen_000'ın 3,205'ini geçmelerini engelledi. Yani seçim kuralı G'yi başarı kadar önemsiyor; bu hedef (max G ≤ 3,0) için doğru ama başarı oranındaki kazancı gizliyor.
3. **Seçim kuralı amaç fonksiyonu:** `score` bileşik (tam ×1,0 + yarı ×0,5 + G ters ×0,3 + tailstrike ters ×0,2; normalizasyonlu). 20 senaryoluk havuzda %5'lik başarı adımları ve ~0,1–0,3 G farkı skoru belirliyor; zincir sonunda plateau (`improvement_pct=0.0`) — şampiyon gen_014'ten sonra skor 15 turda iyileşmedi.
4. **Sınırlar:** tek zincir, tek tohum ailesi (seed 43 → epok g tohumu 43+g), 20 senaryo/epok (gürültü yüksek); nesiller farklı havuzlarla koşar (tohum politikası); aksiyonlar her turda 4/5 uygulandı (profil + otopilot kazancı + gövde küçük adımları). G p99 3,18–4,01 aralığında kaldı; ≤3,0 hedefi henüz görülmedi.
5. **W8 dersi:** adil taban + twin-real ile evrim kazancı mütevazı (skor +%1,3 relatif); büyük sıçrama için A5 hız yasası, `sensor_noise` G gürültüsü ve seçim kuralı/aksiyon çeşitliliği gerekli.
