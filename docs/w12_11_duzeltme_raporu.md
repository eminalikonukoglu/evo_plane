# W12.11 düzeltme raporu (2026-12-31)

Kapı eşikleri, güvenlik kuralları ve görev sonu penceresi değiştirilmedi. Sınav tohumları kullanılmadı.

## 1. Neden gerekti: W12.10 kısa denemesi (KAPI 3, tohum 47, 5 nesil)

Kapının şartları sağlandı (15/20 güvenli finalist, 21 farklı gövde, 0 altyapı hatası), ama **terfi çıkmadı**.
W12.9 aynı denemede 2 terfi ve −%8,0 yakıt bulmuştu.

| Onay (250 uçuş) | Yakıt: başlangıca göre | Neden elendi |
|---|---|---|
| g003-c17 | −%9,2 | hız sapması +%10,7 (sınır +%10); 250/250 tam başarı |
| g004-c16 | −%8,9 | hız sapması +%10,4; 250/250 tam başarı |
| g000-c19 | – | 10 uçuş "inemedi" |
| g001-c21 | – | 3 sert iniş (motor arızası) |
| g002-c00 | – | 1 sert iniş, 1 kaza |

## 2. Kök nedenler

1. **445 kt tırmanış yalnız olgun gövdelerde denenmişti.** Başlangıç gövdesinde hız sapmasını tek başına +%9,2
   yapıyor; verimli gövde üstüne ~%2-3 ekleyip sınırı aşıyor.
2. **Uçuş yasası evrimi kalan payı harcadı.** `p3_speed_margin_kt` 200 → 177'yi %0,2 yakıt için kabul etti.
3. **"İnemedi" sayılan uçaklar süzülmüyordu.** Bütün uçaklar (başlangıç uçağı dahil) ortalama 765-775. saniyede
   iniyor; görev ise 760'ta bitiyor. 760'tan sonra 0,3 sn süzgeçli dikey hız bir an +2 ft/s'yi aşarsa uçuş
   kesiliyor. Bkz. bölüm 5.

## 3. Düzeltmeler (yalnız evrilen otopilotlar; varsayılan otopilot değişmedi)

- Tırmanış 445 → **415 KTAS** (250 KCAS kalkış tavanı aynı).
- `p5_flat_agl_hi_ft` 1100 → **950 ft**: son yaklaşma daha geç sığlaşır.
- Uçuş yasası evrimi: hız payı +%6 → **+%4** (başlangıç uçağına göre), `p5_flat_agl_hi_ft` aranan ayarlara eklendi.

## 4. Ölçümler

Tırmanış hızı (40 senaryo, başlangıç uçağına göre yakıt / hız sapması):

| Gövde | 445 kt | 430 kt | 415 kt |
|---|---|---|---|
| başlangıç | −%3,7 / +%9,2 | −%3,4 / +%6,0 | −%3,1 / +%2,7 |
| g000-c19 | −%7,4 / +%11,7 | −%7,1 / +%8,7 | −%6,7 / +%5,2 |
| g003-c17 | −%8,9 / +%10,3 | −%8,7 / +%7,8 | −%8,3 / +%4,6 |
| g004-c16 | −%8,6 / +%10,9 | −%8,4 / +%7,3 | −%8,1 / +%4,1 |

Olgun gövdeler, ayar seçiminde kullanılmayan havuz (tohum 7501, 100'er uçuş, 415 kt ve 800 ft ile): iki şampiyon ve
W12.9 onayında elenen beş gövde **700/700** tam başarı, yakıt −%10,7 … −%12,7, hız sapması −%2,4 … +%3,5. Aynı
gövdede eski otopilota göre yakıt −%1,7 (43) ve −%1,9 (44).

Sığlaştırma irtifası (4 gövde, 40'ar senaryo): 1100 ft 159/160, 950 ft **160/160**, 800 ft 160/160. Temas hızı
hatası (sınır 15 kt) sırayla 6-10, **8-11**, 11-14 kt.

## 5. Açık bulgu: görev sonu kuralı güvenli inişleri kesiyor (DEĞİŞTİRİLMEDİ)

Aynı uçuşlar, yalnız deney betiğinde, "uçak en alçak noktasının 50 ft üstüne tırmanmadıkça 820. saniyeye kadar bekle"
kuralıyla da ölçüldü (1.330 uçuş). Bugünkü kuralın kestiği **22 uçuşun 19'u güvenle indi**, 1'i sert indi (3,02 G),
2'si yine inemedi (kesilenlerin 15'i önceden düştüğü bilinen senaryolardan, 7'si rastgele havuzdan). Kural başlangıç uçağını hiç kesmedi; geç yavaşlayan verimli gövdeleri kesiyor. Sensör gürültüsü
senaryolarında karar, gürültülü dikey hız ölçümüyle veriliyor. Değişiklik ölçüm kuralını etkilediği için
kullanıcı kararı bekliyor.

## 6. Doğrulama

| Kontrol | Sonuç |
|---|---|
| Test paketi | 2221 geçti, 1 atlandı (hız payı +%6'yı sabitleyen bir test +%4'e güncellendi) |
| KAPI 1 taban, varsayılan otopilot | **40/40** (eşik 38) |
| KAPI 1 taban, sentezlenmiş otopilot | **40/40** (eşik 38) |
| KAPI 1 süreklilik, simetri, statik itki | 20/20 ve 20/20; %0; 151,98 kN (beklenen 152,00) |

Yeni kod henüz bir evrim koşusunda sınanmadı; sıradaki adım kısa KAPI 3'ün tekrarıdır.
