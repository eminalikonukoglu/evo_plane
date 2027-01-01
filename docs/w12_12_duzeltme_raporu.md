# W12.12 düzeltme raporu (2027-01-01)

Uçuştaki güvenlik sınırları, kapı eşikleri ve görev sonu kuralı değiştirilmedi. Değişen tek kural uçmadan
önceki kararlılık elemesidir (bölüm 2, kullanıcı onayıyla).

## 1. Jiroskop (`6cbd75b`)

Otopilot dönme hızını gürültülü açıların farkından hesaplıyordu; sensör gürültüsünde burnu geç düzeltiyordu.
Ölçülen p, q, r artık kullanılır; ölçüm yoksa eski yola düşer. Gürültüsüz uçuşlar birebir aynı kaldı (62/62).
En verimli deneme gövdesi gürültülü uçuşlarda 17/45'ten 43-45/45'e çıktı.

## 2. Kararlılık elemesi (`45adc11`)

Eski kural uçabilen gövdeleri eliyordu: elenen 40 gövde 320 uçuşun 309'unu başarmıştı. Yeni puan JSBSim uçuş
modelinden ölçülür: `5.36*marj + 1.52*yunuslama gücü + 0.06 >= 0.75`. Referans kütle 8500 kg'dır; eşik, ağır
görevleri de içeren uçuşlarla bu kütlede ayarlandı.

## 3. Gövdeye özel otopilot ve aday dağılımı (`1ddd12c`)

- Her nesilde en az yakan iki finaliste (boş yere şampiyona) kendi uçuş yasası aranır. 16 ayarın etkisi 24
  uçuşluk bir tasarımla bir kez ölçülür, sonra yalnız işe yarayan ayarlar oynatılır. Yeni yasa aramada
  kullanılmayan 100 senaryoda sınanır.
- Aday dağılımı: CMA 4, arşiv 5, çeşitlilik 1, AeroSandbox yönlendirmeli 12. Kanat alanı alt sınırı 20 m².

## 4. Bağımsız inceleme

İki işçi değişiklikleri salt okunur inceledi. Gerçek çıkan üç hata düzeltildi: mevcut yasanın sınav uçuşu
eksikse yeni yasanın kanıtsız kabulü, senaryolar aynı mı diye bakılmaması, aramada eksilen uçuşların sessiz
kalması. Üçü de yalnız eksik uçuşta devreye girer; kapı koşularında eksik uçuş yoktur. Kapılar düzeltmeden
önceki kodla (`1ddd12c`) koşuldu. "Kararlılık ağır görevde yanıltıyor" bulgusu doğrulanmadı: puanı
0,756-0,82 olan finalistler uçuşlarının %90-100'ünü tam başarıyla bitirdi.

## 5. Kontroller

| Kontrol | Sonuç |
|---|---|
| Test paketi | 2242 geçti, 1 atlandı (`166a00e`) |
| KAPI 1, varsayılan ve sentezlenmiş otopilot (adım 1 kodu) | **40/40** ve **40/40** |

## 6. Evrim koşuları ve son sınav (kod `1ddd12c`)

| Koşu | Güvenli finalist | Terfi | Uçuş yasası kabulü | Yakıt (terfilerin zincirleme hesabı) |
|---|---|---|---|---|
| KAPI 3, tohum 47, 5 nesil | 20/20 | 4 | 4/10 | −%14,6 |
| Uzun, tohum 45, 20 nesil | 71/80 | 5 (sonuncusu 9. nesilde) | 11/39 | −%14,0 |
| Uzun, tohum 46, 20 nesil | 75/80 | 6 (sonuncusu 7. nesilde) | 8/28 | −%16,2 |

Üç koşuda da altyapı hatası 0. KAPI 3 koşusu bellek azlığında 3. nesilde durduruldu ve `--resume` ile sürdü.

**KAPI 4 GEÇTİ (4/4 şart).** Denetim tohumu 9005, 100 senaryo, bir kez koşuldu. Asıl aday (tohum 46) sonuç
görülmeden önce seçildi.

| Uçak | Tam başarı | Kaza | Sert iniş | En sert iniş (sınır 3,0 G) | Yakıt (aynı rota, ortalama) |
|---|---|---|---|---|---|
| başlangıç uçağı | 100/100 | 0 | 0 | 2,53 | – |
| **şampiyon (tohum 46)** | **100/100** | 0 | 0 | 2,81 | **−%18,8** |
| şampiyon gövde + eski otopilot | 97/100 | 0 | 0 | 2,82 | −%17,6 |
| ikinci şampiyon (tohum 45) | 100/100 | 0 | 0 | 2,87 | −%16,9 |
| önceki şampiyon (W12.11, tohum 43) | 99/100 | 0 | 1 | 3,07 | −%16,1 |

- Aracın resmî sonucu −%18,7 (şart −%5); tablodaki değerler ham uçuşlardan ayrı sayımdır.
- Yeni şampiyon öncekinden aynı senaryolarda %3,2 az yakar (%95 aralık 2,9-3,5).
- Otopilotun payı aynı gövdede −%1,4 (1,2-1,6) ve 3 "inemedi" uçuşunun kurtarılması.

Sınırlar:
- Bu, 9000-9005 tohumlarıyla yapılan altıncı sınavdır; her sürüm yeni senaryolarla bir kez sınandı.
- **İkinci şampiyon hız takibi kuralını aşıyor** (ortanca +%10,3; sınır +%10). Tekrarlanabilirlik şartı, tam başarı
  tabandan düşük olmadığı için yine de geçti. Asıl şampiyon bu kuralın içindedir.
- Flap/iniş takımı arızasında iniş hızlıdır: hedefin ortalama 58 kt üstünde, en çok 109 kt (başlangıç uçağı
  51 ve 86). Bütün uçuşların ortanca sapması ise 12,8 kt'tan 8,0 kt'a indi.
- İki uzun koşunun şampiyonu da en küçük motorda (45 kN). Tohum 46 en küçük kanada (20 m²) da dayandı ve
  7. nesilden sonra gelişmedi.
- Kazancın çoğu gövde ve motordan gelir. Sonuç yalnız JSBSim benzetimidir.
