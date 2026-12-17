# snapshots/ — A8 Snapshot & Veri (plan.md §3, §8, §14.1)

Nesil sonunda diske yazılan **4 dosyalık "Evrim Özeti Paketi"**nin yazıcı modülü.
Plan.md §3 gereği canlı izleme yoktur: hesap akışı snapshot yazımından etkilenmez,
paket nesil sonunda **bir kez** yazılır. A9 (Timelapse Oynatıcı) paketleri
`snapshot_manifest.json` üzerinden okur (plan.md §14.1: A8 üretir → A9 tüketir).

## Paket içeriği (plan.md §8)

Dizin düzeni: `evolution_snapshots/gen_000/`, `gen_001/`, ... (ad biçimi `gen_{N:03d}`).

| Dosya | İçerik | Kaynak veri (üreten agent) |
|---|---|---|
| `aircraft_mesh.json` | 3B kanat/gövde koordinatları | A2 `aircraft_mesh.json` |
| `autopilot_graph.mmd` | PX4 kontrol yapısı blok şeması + kazanç özeti (Mermaid) | A5 `autopilot_def.json` |
| `champion_flight.parquet` veya `champion_flight.jsonl` | En zorlu senaryodaki örnek görev kaydı (100 Hz) | Şampiyonun temsili telemetrisi (A7 akışından) |
| `metrics.json` | Tam/yarı başarı %, max G, rüzgâr limiti, tailstrike oranı | A7 `metrics.json` (`metrics.schema.json` v1.0.0) |
| `snapshot_manifest.json` | Paket indeksi (A9'un okuduğu manifest) | Bu modül |

## Parquet / JSONL fallback kuralı

| Koşul | Yazılan dosya | Manifest `files.champion_flight` |
|---|---|---|
| `pyarrow` içe alınabiliyor | `champion_flight.parquet` | `gen_NNN/champion_flight.parquet` |
| `pyarrow` yok (Faz 0'daki durum) | `champion_flight.jsonl` (her satır bir JSON nesnesi) | `gen_NNN/champion_flight.jsonl` |
| Satır listesi `None` veya boş | Dosya yazılmaz | `""` (boş string) |

- Bu fallback **şema ihlali değildir**: `snapshot_manifest.schema.json` içinde
  `files.champion_flight` serbest `string` alanıdır; dosya adı serbesttir.
- Faz 1'de `pyarrow` devreye girdiğinde yazıcı **otomatik** parquet'e döner;
  eski nesillerin `.jsonl` dosyaları yerinde kalır. A9 her iki biçimi de okumalıdır:
  parquet → tablodan satır dict; jsonl → satır satır `json.loads`.
- Aktif biçim `snapshots.writer.HAS_PYARROW` ve `CHAMPION_FLIGHT_BASENAME`
  sabitlerinden sorgulanabilir.
- JSONL satırları UTF-8, `ensure_ascii=False`; her satırın sonu `\n`.

## Manifest alanları (`contracts/schemas/snapshot_manifest.schema.json` v1.0.0 ile birebir)

| Alan | Tip | Anlam |
|---|---|---|
| `generation` | integer (≥ 0) | Nesil numarası (`gen_NNN` dizin numarası) |
| `files.aircraft_mesh` | string | `aircraft_mesh.json` yolu |
| `files.autopilot_graph` | string | `autopilot_graph.mmd` yolu |
| `files.champion_flight` | string | Parquet/jsonl yolu; kayıt yoksa `""` |
| `files.metrics` | string | `metrics.json` yolu |
| `sha256` | string (64 onaltılık karakter) | Aşağıdaki birleşik özet |
| `created_utc` | string (RFC 3339 UTC) | Yazım anı; `2026-12-17T03:00:00Z` biçiminde |

**sha256 kuralı:** paketteki içerik dosyaları **dosya adına göre alfabetik**
sırayla (`aircraft_mesh.json` → `autopilot_graph.mmd` → `champion_flight.*` →
`metrics.json`) ham baytları tek bir `hashlib.sha256()` özetine beslenir ve 64
haneli onaltılık dize elde edilir. Manifestin kendisi özete **dahil değildir**
(döngüsel bağımlılık olmasın); `files.champion_flight` boşsa o dosya özete
katılmaz (kalan 3 dosya). Yeniden hesaplama: `snapshots.writer.combined_sha256`.

**Yol kuralı:** `files.*` değerleri manifestin **snapshot köküne** göre
relatiftir (`gen_000/metrics.json` gibi) ve posix ayracı (`/`) kullanır.
A9 kökü `evolution_snapshots/` kabul edip yolları ona göre çözer.

## API özeti

| Üye | İş |
|---|---|
| `SnapshotWriter(root=Path("evolution_snapshots"))` | Yazıcı/okuyucu (dataclass, `slots=True`) |
| `write_generation_snapshot(generation, metrics, aircraft_mesh, autopilot_graph_mmd, champion_flight_rows=None)` | Paketi yazar, manifest sözlüğünü döndürür |
| `load_generation_manifest(generation)` | Manifesti okur; yoksa Türkçe mesajla `FileNotFoundError` |
| `list_generations()` | Manifesti olan `gen_NNN` dizinlerini sıralı döndürür (yarım kalanlar sayılmaz) |
| `combined_sha256(files)` | Alfabetik sıralı birleşik SHA-256 özeti |

`snapshots.reader` (okuma/doğrulama tarafı — ayrıntı: aşağıdaki bölüm):

| Üye | İş |
|---|---|
| `load_manifest(gen_dir)` | Manifesti okur ve sözleşme alan setine göre doğrular; `ManifestDict` döndürür |
| `resolve_manifest_paths(manifest, gen_dir)` | `files.*` yolunu snapshot köküne göre çözer (dolu yollar) |
| `verify_hashes(gen_dir)` | Birleşik SHA-256'yı yeniden hesaplar; `VerifyReport` döndürür |
| `diff_generation(a_dir, b_dir)` | İki nesil arasında dosya + metrics farkı; `DiffReport` döndürür |

Yalnızca standart kütüphane kullanılır (`argparse`, `dataclasses`, `datetime`,
`hashlib`, `json`, `pathlib`, `re`, `shutil`, `typing`); `pyarrow` opsiyoneldir
ve yalnızca parquet yazımı için denenir. Python 3.11+ hedeflidir
(`datetime.UTC`, PEP 604 birleşim tipleri).

## Okuma ve Doğrulama (`snapshots/reader.py`)

Yazılan paketi **okuyan ve güvenilirliğini kanıtlayan** modül; salt okurdur
(hiçbir paket dosyasını değiştirmez). Tüketiciler: A9 (Timelapse) ve A1
(Orkestratör) — plan.md §14.1.

| İşlev | İş | Hata davranışı |
|---|---|---|
| `load_manifest(gen_dir) -> ManifestDict` | `snapshot_manifest.json`'ı okur, zorunlu alan setini (`generation`, `files.*` × 4, `sha256`, `created_utc`) ve tiplerini/biçemini doğrular | Dosya yok → `FileNotFoundError`; JSON kökü/`files` nesne ya da `files.*` metin değil → `TypeError`; eksik/aykırı alan → **Türkçe mesajlı `ValueError`** |
| `verify_hashes(gen_dir) -> VerifyReport` | Manifestteki her dosyanın varlığını, boyutunu ve dosya bazlı SHA-256'sını toplar; yazıcıyla **aynı kural** (`combined_sha256`) ile birleşik özeti yeniden hesaplayıp manifesttekiyle karşılaştırır | `load_manifest` hataları; raporda eksik/şüpheli ayrımı yapılır |
| `diff_generation(a_dir, b_dir) -> DiffReport` | İki nesil paketini karşılaştırır: dosya bazlı içerik değişimi (SHA-256), büyüdü/küçüldü (bayt farkı), toplam boyut farkı ve `metrics.json` alan farkları (iç içe alanlar nokta yolla düzleştirilir, sayısal alanlarda `delta`) | İki taraftan biri bozuksa `load_manifest` hataları |

**Şema dosyası neden okunmaz?** `snapshot_manifest.schema.json` DONMUŞ bir
sözleşmedir (v1.0.0); zorunlu alan listesi okuyucudaki
`REQUIRED_MANIFEST_FIELDS` / `REQUIRED_FILE_KEYS` sabitlerine birebir
kopyalanmıştır. Böylece (1) yalnız stdlib kalır (`jsonschema` gerekmez),
(2) şema-örnek uyumu zaten `tests/test_contracts.py` ile denetlenir,
(3) okuyucu her dizinden bağımsız çalışır. Şema sürümü değişirse bu sabitleri
güncellemek A8'in sorumluluğudur.

**`VerifyReport` semantiği:** DONMUŞ manifestte dosya bazlı özet yoktur;
bu yüzden birleşik özet uyuşmazlığı tek bir dosyaya izole edilemez. Özet
eşleşmezse paketteki tüm mevcut dosyalar `broken` listesine (şüpheli) düşer
ve dosya bazlı özetler `file_digests` alanında teşhis için raporlanır.
`missing` listesi manifestte listeli ama diskte olmayan dosyaları tutar;
`valid` yalnızca eksik yok **ve** birleşik özet eşleştiğinde `True`'dur.
Manifestte listelenmeyen dosyalar kapsam dışıdır (yazıcı da geçici dosyaları
özete katmaz — aynı kural). `files.champion_flight` boşsa (`""`) o dosya
doğrulama ve fark raporlarının dışında bırakılır.

**CLI (Türkçe çıktı):**

```
python -m snapshots.reader verify evolution_snapshots/gen_000   # çıkış kodu: 0 doğrulandı, 2 bozuk/eksik
python -m snapshots.reader diff evolution_snapshots/gen_000 evolution_snapshots/gen_001
```

`verify` çıktısı: paket/nesil bilgisi, manifest ve yeniden hesaplanan
`sha256`, dosya başına boyut + özet + OK/ŞÜPHELİ etiketi, toplam boyut ve
sonuç satırı. `diff` çıktısı: A→B dosya tablosu (içerik değişti, büyüdü,
küçüldü, aynı), toplam boyut farkı ve metrics alan farkları (ör.
`full_success_rate: 0.912 -> 0.942 (fark +0.03)`).

**Güvenlik notu:** `files.*` yolları çözülürken mutlak yol, sürücü harfi veya
`..` içeren (paket kökünden kaçmaya çalışan) yollar Türkçe `ValueError` ile
reddedilir — manifest yolları paket kökünün dışına çıkamaz.

## Sahiplik ve demo

- Yazma sahipliği: **a8** = `snapshots/*` (`contracts/OWNERSHIP.toml`, plan.md §14.2);
  çıktı dizini `evolution_snapshots/` (A9 salt okur).
- Demo gerçek arşive **dokunmaz**: `python -m snapshots.writer --demo` komutu
  `artifacts/preview_a8/` altına `gen_000`–`gen_002` örnek paketleri yazar ve
  özet basar (`gen_002` bilerek `champion_flight_rows=None` örneğidir).
  `--clean` demo kökünü siler; `--demo --clean` önce siler sonra taze yazar.
- Demo verisi deterministiktir; `created_utc` dışında her koşuda aynı baytlar üretilir.

## A9 tüketim notu

1. `list_generations()` ile (veya dizin taramasıyla) nesil listesini al.
2. Her `snapshot_manifest.json`'ı oku; `files.*` yollarını snapshot köküne göre çöz.
3. `sha256`'yı `combined_sha256` ile doğrula (bütünlük kontrolü) — hazır
   doğrulama + rapor için `snapshots.reader.verify_hashes` kullanılabilir.
4. `files.champion_flight` boşsa (`""`) o nesilde temsili görev kaydı yoktur;
   timelapse'te "temsili görev karşılaştırma" panelini o nesil için boş göstermeye hazırlıklı ol.
5. `metrics.json`'ı `metrics.schema.json` v1.0.0 ile doğrulayarak oku;
   `champion_flight` biçimini `HAS_PYARROW`/dosya uzantısından seç (`.parquet`/`.jsonl`).
