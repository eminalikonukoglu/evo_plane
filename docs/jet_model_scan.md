# JSBSim Jet Modeli Aday Taraması — Faz 0 Kararı

> **Durum:** ✅ Tamamlandı — **Tavsiye: F-16** (`aircraft/f16/f16.xml` + `reset00.xml`)
> **Yöntem:** JSBSim-Team/jsbsim `master` dalının tam dosya ağacı (jsDelivr API) + aday XML'lerinin ham içerik analizi (raw.githubusercontent) + web doğrulaması. Ajan: A2 (Faz 0 görevi, plan §13.1).

## 1. Resmi Depo Jet Envanteri (`aircraft/`, 62 klasör)

**Jet / jet-trainer (doğrulandı, 11+):** `f16` · `T38` · `T37` · `f15` · `f22` · `f104` · `A4` · `F4N` · `F80C` · `737` · `XB-70` · `Concorde`

**Diğer jet nakliye/business:** `737` · `787-8` · `A320` · `B747` · `MD11` · `fokker100` · `global5000`

**Jet DEĞİL (dışlandı — doğrulandı):** `X15` (XLR99 **roket** motoru, `engine/XLR99.xml`), `Shuttle` (SSME/SRB), `LM` (ay modülü), `pc7`/`fokker50` (turboprop), `x24b`, balonlar, helikopter (`ah1s`).

## 2. Kıyas Tablosu (sayılar ham XML'den ölçüldü)

| Model | Kalite | Ölçek (boş / max) | Kanat | Motor (doğrulanmış itki) | Aero fn/tablo | FCS kanal | Teker | Not |
|---|---|---|---|---|---|---|---|---|
| **f16** ⭐ | `PRODUCTION` (rev 1.95) | 7.9 t boş / ~13.9 t tam | 27.9 m², 30 ft | 1× F100-PW-229: 17.8k/29k lbf | **41 / 41** (Mach-eksenli) | 10 | 10 | ixz≠0 çapraz atalet; `reset00` pist IC'leri |
| T38 | `BETA`, Aeromatic v0.8 | 3.4 t / 5.7 t | 15.8 m², 25.25 ft | 2× J85-GE-5: 2.05k/2.9k lbf | 25 / 9 | 7 | 9 | XML kendi notu: *"guesses"* |
| T37 | Jeff Scott (Roskam) | 1.8 t / 3.0 t | 16.9 m², 33.83 ft | 2× J69-T25: 1.025 lbf | 41 / 8 | 6 | 3 | **vtailarm=0 (eksik)**; iyy<ixx kuşkulu |
| 737 | `BETA`, Culp+Aeromatic | 37.6 t / ~67 t | 108.8 m², 94.7 ft | 2× CFM56: 20k lbf (BPR 5.9) | 25 / 12 | 7 | 3 | Generic; flap/slat basit döküm |
| f15 | alternatif | ~9 t boş, 2× F100 | 56.5 m² | 2× F100-PW-229 | 26 / 15 | 5 | 9 | Sağlam ama f16'dan az detaylı |
| f104 | alternatif (modüler) | 8,850 lb yakıt, 1× J79 | 18.2 m² | J79-GE-11A | 35 / 30 | FCS ayrı 15 dosyada | 7 | Sweep-evrimine en az elverişli kanat |
| f22 | alternatif | 18,700 lb yakıt, 2× F119 | 78 m² | 2× F119-PW-1 | 48 / 61 | 7 | 3 | 121 KB — tahmin-temelli veri, QA riski |
| 787-8/A320/B747 | ölçek referansı | — | 325/122/525 m² | trent_1000: 66.5k lbf | 1–26 fn (force-temelli) | 1–6 | — | Katsayı granülerliği evrim için kaba |

## 3. Kriter Bazlı Değerlendirme

- **XML bütünlüğü:** f16 tek başına `PRODUCTION` etiketli; tek dosyada 41 aero fonksiyonu + tam gömülü FCS + çapraz atalet. Diğerleri `BETA` ya da etiketsiz; T37'de ölçülebilir eksik (vtailarm=0).
- **Topluluk desteği (doğrulandı):** JSBSim Reference Manual teşekkür sayfası F-16'yı Erik Hofman'ın başlıca katkısı sayıyor; 2025–2026 akademik çalışmalar (arXiv 2505.01953 RL ortamı; ScienceDirect F-16 hava-hava RL; JOSS JSBSim makalesi) F-16'yı fiili referans model kullanıyor.
- **Koşum hızı (beklenti — ölçülmedi):** T-38/T-37 en hafif; F-16 tablolar nedeniyle orta (~%20–50 ek yükleme beklentisi); 737 uzun görev süresi. Tier-1'de (1M koşu) bu farklar sınırlayıcı değil.
- **Evrim potansiyeli:** Dört adayda da hedef parametreler XML'de düz sayılar: `metrics` (span/alan/kuyruk arm), aero tabloları, `mass_balance`, tank/gear konumları, motor itkisi. F-16'nın Mach-eksenli zengin tablo seti geometri değişiminin fizikte ayrıştırılabilir olmasını sağlıyor; kontrol yüzeyi dökümü en geniş (flaperon, LEF/TEF, speedbrake, steering).

## 4. Net Tavsiye ve Gerekçe

**→ F-16 seçilmeli.** Tek `PRODUCTION` kalite etiketli model; veri bütünlüğü en yüksek; literatürde fiili referans; ölçek (7.9 t boş / ~13.9 t tam) plan §2'deki 9–12 t bandına oturuyor; tek turbofan, motor arızası senaryolarının modellenmesini en basit tutuyor.

### Riskler ve Önlemler

1. **FCS'a gömülü kontrol yasaları:** Roll-rate PID, g-load düzeltme, hız-kompansasyonu XML'de doğrulandı — PX4 ikizi `fcs/*-cmd-norm` seviyesinde sürmeli; FCS artırım bypass kolu Faz 0'da test edilmeli (beklenti).
2. **Kütle modeli sabit noktalı:** Boş kütle tek `emptywt` (17,400 lb) — MTOW+%20 senaryoları için payload/yakıt reset dosyasına XML-eklemeyle taşınmalı; senaryo üreticisi `reset00` şablonuna bağlanmalı.
3. **İniş takımı verisi hassasiyeti:** 10 temas noktasının sürtünme/serbestlik parametreleri 40 kt yan rüzgâr + pistten çıkma ölçümünde baskın — yer-fiziği QA'sı olmadan Gen 0 taban çizgisi güvenilir sayılmamalı (beklenti).

## 5. Faz 1'e Giriş — İlk Yapılacaklar

1. **Smoke-test koşumu:** f16 + reset00 ile kalkış→seyir→iniş tek koşu; trim doğrulaması + birim-koşu süresi ölçümü (Tier-1 maliyet sabiti).
2. **Parametrik XML üretici:** `<metrics>`, aero tabloları, `mass_balance`, tank/gear bloklarını AeroSandbox çıktısına bağlayan şablon katman; Gen 0 taban çizgisi dondurma + sürüm kilidi.
3. **PX4 köprü haritası:** `fcs/*-cmd-norm` kanallarının PX4 aktüatör arayüzüne eşlemesi + FCS bypass kolu; sakin hava trim + 1 arıza senaryosuyla Tier-2 köprü doğrulaması.

## 6. Kaynaklar

- Depo ağacı: `github.com/JSBSim-Team/jsbsim/tree/master/aircraft` · jsDelivr: `data.jsdelivr.com/v1/packages/gh/JSBSim-Team/jsbsim@master`
- Analiz edilen modeller: `aircraft/{f16,T38,T37,737,f15,f104,A4,f22,F80C,F4N,787-8,A320,B747,fokker100,global5000}`
- Motor dosyaları: `engine/{F100-PW-229,J85-GE-5,J69-T25,CFM56,XLR99}.xml` (XLR99 roket ✓ — X15 dışlama gerekçesi)
- PyPI: jsbsim **1.3.3**, `win_amd64` tekerlekleri mevcut (Windows orkestratör uyumu ✓)
- Akademik: JSBSim Reference Manual acknowledgements · arXiv 2505.01953 · ScienceDirect S147403462500881X · JOSS 10.21105/joss.11129

*Sayıların tamamı ham XML'den ölçüldü; koşum hızı kıyasları ve FlightGear özdeşliği "beklenti" olarak işaretlidir.*
