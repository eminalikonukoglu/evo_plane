# Gradyanlı Evrim Turu

> Mühendislik notu · [README'ye dön](../../README.md) · [Değişiklik günlüğü](../../CHANGELOG.md)

Faz 3'te gövde evrimi **gerçek gradyanla** yön buluyor: `run-gen0 --evolve` (ve `run-gens` zinciri) kanat hedefini (`wing.area`) taşıyan her evrim turunda A2 çekirdeği [`airframe/optimizer.py`](../../airframe/optimizer.py) içindeki `optimize_wing`'i koşar — RCA'nın kanat hedefi artık kör ±%2 küçük adımı değil, **VLM-in-the-loop projeksiyonlu gradyan döngüsünün** (AeroSandbox + CasADi/ipopt adım alt-problemi, sabit limit kutusu + CL_α bant kısıtı, Armijo line search) ürettiği geometridir. Sonuç `apply_optimized` ile sabit limit kutusu onayıyla tanıma yazılır.

```bash
python -m orchestrator.cli run-gen0 --evolve --count 3 --seed 43   # gradyan varsayılan AÇIK
```

Turun kanıtları:

- **`gradient_optimizer` fark bloğu** (`evolution_diff.json`): iterasyon sayısı, çıkış gerekçesi, J iyileşme yüzdesi, süre, VLM çağrı sayısı, `wingspan_m`/`wing_area_m2` deltaları, clamp raporu (optimizer başlangıcı + son kutu onayı) ve dürüst köşe notu.
- **`gen_evolved.gradient`** olay alanı ve CLI `Gradyan bacağı` satırı; `run-gens` zincir kayıtlarında `gradient_wall_s` (`+grad` soneki) ile nesil başına süre etkisi ayrıca ölçülür.
- **Dürüst köşe notu:** yalın kanat modeli kütle modeline henüz bağlanmadığı için hedef fonksiyon J kutu içinde (açıklık, alan) artış yönünde eğimlidir — gerçek koşumda çözüm kutunun üst köşesine (≈13.999 m / ≈39.999 m²) yaklaşır. Bu ilk sorunun bilinen sınırıdır; yapısal ağırlık cezası Faz 3'ün devamında optimumu iç bölgeye çekecek (modül docstring'inde aynı not).
- **Güvenli düşüş:** optimizer patlarsa (casadi/ipopt sorunları) Türkçe `gen_gradient_fallback` olayı yazılır ve tur eski küçük-adım yoluyla sürer — gerileme yok. Aerosandbox/casadi kurulu değilse (`[sim]` extra'sı olmadan, CI ortamı) düşüş sessizdir ve nedeni diff bloğunda raporlanır.
- **Süre etkisi (ölçümlü):** sıcak süreçte nesil başına ~0.6–1 sn (ölçüm: 8 iterasyonda 0.59 sn); ilk tur aerosandbox/casadi import maliyetini süreç başına bir kez öder (~20–25 sn). `use_gradient=False` vererek bugünkü küçük-adım davranışına birebir dönebilirsiniz.
