# W12.9 düzeltme raporu (2026-12-30)

Kapı eşikleri değiştirilmedi. Aşağıdaki ölçümler sınav tohumlarını (9000–9003) kullanmaz.
Dayanak: 87 otopilot ayarı ve gövde genleri üzerinde yaklaşık 2.700 uçuşluk duyarlılık taraması.

## 1. Bulgular

| Bulgu | Kanıt |
|---|---|
| En büyük yakıt kazancı evrime kapalıydı: motor boyutu | 2 × 76 → 60 / 50 / 42 kN: −%2,5 / −%3,9 / −%4,6 (12 görev, kütle sabit) |
| Alt sınır tek motorla kalkıştır | 60, 50 ve 42 kN: 4/4 tam; 35 kN: 4/4 kaza; 76 kN: 2/4 |
| Onayda elenen adayları motor arızası eliyordu | W12.8 seed 47, ilk iki onay: 7 sert inişin 7'si motor arızalı uçuş |
| Arızalı inişte uzun palye hızı eritiyordu | Son 5 saniyede batış 3–4,5'ten 6–8 ft/s'ye büyüyor, alfa 16–17° |
| Aynı ayar iki duruma birden uymuyor | Kısa palye arızada 50/50, sağlam uçuşlarda 46/48 (şimdiki 48/48) |

W12.8 kodunun KAPI 3 koşusu (seed 47) **geçti**: 16/20 güvenli finalist, 21 gövde, 0 hata, 1 terfi.

## 2. Motor itkisi geni (`engine_thrust_n`)

- Motor başına 45–90 kN, nesil adımı ±%20. Kütle bütçesi motoru yeniden tartar: 76 → 60,8 kN boş
  kütleyi 372 kg düşürür.
- AeroSandbox tahminine kısmi güç verimi eklendi (`ENGINE_PART_LOAD_SLOPE`, yukarıdaki ölçümden).
  Yalnız iki motorlu tanımlarda uygulanır.
- Genom 10 → 11 boyut. Eski W12 koşuları `--resume` ile sürdürülemez.

## 3. Motor arızası palyesi (`eo_flare_*`)

Uçuş döngüsü, kalan itki kapasitesi %95'in altına inince otopilota `engine_out` bayrağı verir. Bayrak
etkinken batış profili 8 ft/s, 70 → 15 ft olur (normalde 7 ft/s, 90 → 30 ft).

| Motor arızalı 50 zor uçuş | Tam başarı | İniş G p90 / en yüksek |
|---|---|---|
| Önce | 46/50 | 2,84 / 3,64 |
| Sonra | **50/50** | **2,29 / 2,42** |

Ayar seçilirken kullanılmayan 48 arızalı uçuşta da 48/48 (en yüksek G 2,81 → 2,41). Sağlam uçuşlar değişmez.
Bedeli: arızalı uçuşlarda temas hızı hatası yaklaşık 8 kt büyür.

## 4. İniş yasası evrimi (`orchestrator/landing_evolution.py`)

Her nesilde 13 yaklaşma ve palye ayarından türetilen 8 aday iki aşamada sınanır:

1. **Seçim:** 12 senaryo (4'ü motor arızalı).
2. **Doğrulama:** seçimde kullanılmayan 40 senaryo (12'si motor arızalı). Yeni ayar yalnız orada da
   daha iyiyse kabul edilir.

Aşamalar başlangıç gövdesinde ve şampiyon gövdede uçar; güvenlik her gövdede ayrı aranır. Kabul edilen ayar
sonraki nesle, ortak otopiloda ve şampiyona geçer. Eski aramanın sorunu küçük havuzu ezberlemesiydi;
doğrulama aşaması bunun içindir.

**Deneme (4 nesil, başlangıç gövdesi + W12.8 şampiyonu, 1.344 uçuş):** hiçbir ayar kabul edilmedi. Üç nesilde
seçimi geçen bir aday çıktı; biri doğrulamada kazançsız, ikisi temas hızı ya da iniş G'si yüzünden kaldı.
Şimdiki iniş ayarları bu gövdelerde iyiye yakındır. Evrimin yararı, gövde (kanat, motor) değiştikçe
beklenir; henüz kanıtlanmadı.

## 5. Doğrulama

| Kontrol | Sonuç |
|---|---|
| Test paketi | 2216 geçti, 1 atlandı, 0 hata |
| KAPI 1 taban (tohum 44 + 145) | **40/40** (eşik 38) |
| KAPI 1 süreklilik 450 / 449 kt | 20/20 ve 20/20, fark 0 |
| KAPI 1 motor simetrisi / statik itki | %0 fark / 151,98 kN (beklenen 152,00) |

Değişen test sabitleri: gen sayısı (10 → 11), otopilot ayar sayısı (46 → 49) ve 11 boyutlu örneklemenin
değiştirdiği aday kimlikleri ile uçuş sayıları. Seçim kuralları aynı kaldı.

## 6. Sınırlar

- Motor geninin toplam kütleye etkisi uçuşta sınırlıdır: görev kütlesini senaryo belirler, hafifleyen boş
  kütle yakıt payına döner.
- 11 genli arama henüz evrim koşusuyla sınanmadı; sıradaki KAPI 3 koşusu bunun içindir.
