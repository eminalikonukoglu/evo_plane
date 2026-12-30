# W12.10 düzeltme raporu (2026-12-30)

Kapı eşikleri ve güvenlik kuralları değiştirilmedi. Ayar ölçümleri sınav tohumlarını (9000–9003) kullanmaz.

## 1. KAPI 4 sonucu (W12.9 kodu, son denetim tohumu 9003): **KALDI**

İki uzun koşu (tohum 43 ve 44, 20'şer nesil) hatasız tamamlandı. Birincil şampiyon: tohum 43, `g013-c10`.

| Şart | Sonuç |
|---|---|
| Güvenlik (tam başarı ≥ %97, veto yok) | GEÇTİ: 99/100 (başlangıç uçağı 96/100) |
| Yakıt (≥ %5 az, GA < 0) | GEÇTİ: **−%10,6** |
| Tekrarlanabilirlik (ikinci tohum) | GEÇTİ: 100/100, **−%9,5** |
| Birlikte tasarım (yeni gövde + eski otopilota göre) | **KALDI**: yakıt −%0,5, ama tam başarı 99'a karşı 100, sert iniş 1'e karşı 0 |

Kalan uçuş `m9003-000019`: 3,06 G (sınır 3,0), sensör gürültüsü + ağır kütle + yan rüzgâr. Sınav başka
tohumla tekrarlanmadı.

Sınavdan sonra, sınav dışı iki havuzda (7301 ve 7501, 250'şer uçuş) aynı otopilot 500/500, eski otopilot
495/500 aldı. Yani güvenlikteki geride kalma tek uçuşluk dalgalanmaydı; asıl zayıflık otopilot kazancının
küçüklüğüdür (−%0,6).

## 2. Bulgular

| Bulgu | Kanıt |
|---|---|
| En verimli adayları hız sapması ve iniş eliyordu | Onayda %10–13 az yakan adaylar `hiz_takibi_yetersiz` ya da `temas_hizi_hatasi` aldı |
| Düşük sürtünmeli gövde alçalmada geç kalıyordu | 300 kt tavanıyla yaklaşmaya 13.300 ft'te girip 26° dalıyor |
| Hızlı alçalma tek başına yetmez | Şampiyonda yakıtı %0,9 artırıyor, ama hız sapmasını 87 → 72 kt düşürüyor |
| Açılan pay tutumlu tırmanışa yeter | 430–460 kt tırmanış önce sınırı aşıyordu (+%16–18), şimdi +%5–6 |
| Tırmanış ayarını seçen havuz çok küçüktü | 10 uçuşta hız ölçümü ±%4–6 oynuyor; seçim tohuma göre değişip bütün koşuya taşınıyordu |
| Bazı gövdeler hafifken hiç kalkmıyordu | Sabit 5,6 ft yer eşiği; 69 arşiv gövdesinin 47'si pistte "havada" sayılıyor |

## 3. Düzeltmeler

- **Alçalma + tırmanış + temas (yalnız evrilen otopilotlar):** `p3_speed_margin_kt` 150 → 200, tırmanış
  250 KCAS / 445 KTAS, `flare_td_sink_fps` 2,0 → 1,6. Sentez tırmanışı artık 10 uçuşla elemez
  (60 → 30 uçuş). Temas 1,4 ft/s denendi, bir uçuş pistte süzülüp inemediği için kullanılmadı.
- **Varsayılan otopilot değişmedi.** Kıyas uçağına da verilen bir yakıt maliyeti evrimin kazancını
  olduğundan büyük gösterirdi.
- **Yer algılama:** kalkıştan önce tekerlek teması da yer sayılır. İnişte kullanılmaz: ilk denemede burun
  piste çarpıyordu (m5032-000092).
- **Uçuş yasası evrimi:** tırmanış ayarları eklendi, aday 8 → 12, arama şampiyon gövdede. Hız sapması
  sınırı başlangıç uçağına göre +%6 (kapının sınırı +%10).

## 4. Doğrulama uçuşları (ayar seçiminde kullanılmayan havuz, tohum 7501)

| Uçak ve otopilot | Tam başarı | Yakıt: başlangıca göre | Yakıt: eski otopilota göre | Hız sapması | En sert iniş |
|---|---|---|---|---|---|
| Başlangıç uçağı | 250/250 | – | – | – | 3,00 G |
| 43 şampiyonu, eski otopilot | 247/250 | −%10,1 | – | +%8,9 | 3,55 G |
| 43 şampiyonu, W12.9 | 250/250 | −%10,6 | −%0,6 | +%9,9 | 2,97 G |
| 43 şampiyonu, **W12.10** | **250/250** | **−%12,0** | **−%2,1** | +%5,5 | 2,76 G |
| 44 şampiyonu, eski otopilot | 250/250 | −%9,0 | – | +%8,3 | 2,86 G |
| 44 şampiyonu, W12.9 | 250/250 | −%9,5 | −%0,6 | +%8,5 | 2,82 G |
| 44 şampiyonu, **W12.10** | **250/250** | **−%11,0** | **−%2,3** | +%5,7 | 2,93 G |

Bu tabloda tırmanış 450 kt'tır; koda 445 kt yazıldı (seyir hızının altında kalma kuralı).

W12.9 onayında elenen beş gövde, 445 kt ile 100'er uçuş: **500/500**, yakıt −%11,9 … −%12,9, hız
sapması +%2,2 … +%7,8.

## 5. Doğrulama

| Kontrol | Sonuç |
|---|---|
| Test paketi | 2221 geçti, 1 atlandı, 0 hata |
| KAPI 1 taban, varsayılan otopilot | **40/40** (eşik 38) |
| KAPI 1 taban, sentezlenmiş otopilot | **40/40** (eşik 38) |
| KAPI 1 süreklilik, motor simetrisi, statik itki | 20/20 ve 20/20, fark 0; %0 fark; 151,98 kN (beklenen 152,00) |

Bilerek değişen test: "varsayılan otopilot = sentez başlangıcı" kuralına alçalma hızı ve temas batışı için
gerekçeli iki istisna eklendi. Diğer değişiklikler uçuş sayısı ve sahte uçuş puanı sabitleridir.

## 6. Sınırlar

- Yeni değerleri evrim değil, elle yapılan ölçümler buldu. Uçuş yasası evrimi 5 nesillik denemede
  (1.840 uçuş) hiçbir yeni ayar kabul ettiremedi; otopilotun kendi kendine gelişmesi hâlâ zayıf halkadır.
- W12.10 henüz bir evrim koşusunda sınanmadı. Sıradaki adım kısa KAPI 3, sonra uzun koşular ve
  kullanılmamış bir sınav tohumudur (9004).
