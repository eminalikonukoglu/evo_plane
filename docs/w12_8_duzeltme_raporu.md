# W12.8 düzeltme raporu (2026-12-30)

Kapı eşikleri değiştirilmedi. Aşağıdaki provalar sınav tohumlarını (9000–9002) kullanmaz.

## 1. Bulgular

| Bulgu | Kanıt |
|---|---|
| KAPI 1'i düşüren uçak değil, eski varsayılan otopilottu | Aynı gövde: eski 35/40, ayarlı 40/40 (yeni 100 senaryoda 87 ve 100) |
| Kalkış ve tırmanış yasası yakıt harcıyordu | Faz 0'da 40 sn tam güç: 2300 ft'te 597 KTAS (tırmanış hedefi 350). Faz 1 profil hızını irtifada yavaş kalan KTAS olarak uyguluyor |
| Finalistler yakıta göre seçilmiyordu | Ortak otopilot objective'i eşitliyor, sıra indekse düşüyordu |
| AeroSandbox yakıtı biliyor, inişi bilmiyor | İlk denemede önerilen 6 gövde ön elemede 7–10/12 kaldı (süzülme, pas geçme) |
| Döngü ile sınav farklı şeyi ölçüyordu | Terfi önceki şampiyona, KAPI 4 başlangıç uçağına göre |

## 2. Tırmanış yasası

10 senaryo, başlangıç gövdesi, ayarlı otopilota göre:

| Kalkış tavanı / tırmanış hedefi | Yakıt | Hız sapması |
|---|---|---|
| 250 KCAS / 375 KTAS | −%2,0 | −%1,4 |
| 250 KCAS / 385 KTAS | −%2,4 | +%0,9 |
| 250 KCAS / 400 KTAS | −%3,4 | +%4,3 |
| 280 KCAS / 450 KTAS | −%5,3 | +%17,3 (güvenlik vetosu) |

- Hız sapması vetosu +%10'dur. Düşük sürtünmeli gövde bunun %5–7'sini harcadığı için yasaya +%1 pay
  bırakıldı. Daha hızlı yasalar daha çok kazandırır ama vetoya takılır.
- Kazanç ölçüt oyunu değildir: seyir kısaltılıp mesafe eşitlenince ham yakıt farkı rota ölçütüyle
  aynı çıkıyor (`test_climb_law_saves_fuel_on_equal_distance`).

## 3. Güvenlik modeli

Ön eleme geçmişinden (`x` → tam başarı oranı) ridge regresyonu. Eski üç koşuda yalnız geçmiş nesillerle
tahmin: AUC 0,83–0,95; güvenli dediği üst yarının %92–100'ü gerçekten güvenli.

## 4. KAPI 4 provası (60 senaryo, tohum 7502)

| Uçak | Tam başarı | Yakıt | Veto |
|---|---|---|---|
| Başlangıç gövdesi + varsayılan otopilot | 60/60 | – | – |
| W12.7 seed 44 gövdesi + varsayılan otopilot | 60/60 | −%3,3 | yok |
| W12.7 seed 44 gövdesi + yeni sentez | 60/60 | **−%5,8** | yok |

Kazancın yaklaşık %3,3'ü gövdeden, %2,5'i otopilottan geliyor.

## 5. Denenip bırakılanlar

- **Sabit CAS tırmanışı:** aynı hız sapmasında sabit 385–400 KTAS hedefinden iyi değil.
- **Yaklaşmada takımı erken indirme:** hız sapması −%7,7 ama yakıt +%1,1 ve yeni süzülmeler
  (başlangıç gövdesi 16/16 → 14–15/16).
- **Dalış sınırını −0,32 rad yapmak:** süzülen bir gövdeyi 10/12'den 12/12'ye çıkardı, hız sapmasını
  %1–3 artırdı. Küçük örneklem; uygulanmadı.

## 6. Sınırlar

- Otopilot evrimi bugün tırmanış yasası seçimidir; diğer değerler sabittir (`_PARAM_SEARCH_ENABLED=False`).
- Birlikte tasarım kanıtı, tırmanış yasasının varsayılan otopilotta olmamasına dayanır.
- Yakıtın yaklaşık yarısı kalkış ve tırmanıştadır; gövde araması yalnız seyri hedefler.
