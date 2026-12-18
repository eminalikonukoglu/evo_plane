# Flare ve temas nz: sert iniş düzeltmesi (Gen 0)

> Mühendislik notu · [README'ye dön](../../README.md) · [Değişiklik günlüğü](../../CHANGELOG.md)

Gen-0 baseline'inın INIS bacağının son 15 saniyesi üç mekanizmanın bileşkesinde **temas anında 4.2–6.5 g'lik takım nz sivrilmesi** üretiyor ve her koşuyu `hard_landing`'e gönderiyordu (3 senaryonun 3'ü failure). Kök neden üç katmanlıydı ve üçü de düzeltildi:

1. **Doymuş dalış + gecikmiş toparlanma:** 1500 ft'lik INIS dalışı pitch clamp'i `th_lo=-0.12` rad'ta doyar; kıskacın bıraktığı yükseklikten itibaren doğal toparlanma, sürek/akort gecikmesi yüzünden geç kalır ve uçak **burun-aşağı (−2.3°…−3.4°) ve 2.3–3.4 m/s batışla** takıma girer. Takım yükü batışla hızla ölçeklenir (ölçüm: 0.62 m/s → 1.57 g; 2.4–3.2 m/s → 3.8–6.5 g, yaklaşma 206–227 kt bandında).
2. **Karşı-sönümlü sönümleme işareti:** Bu F16 FCS'inde **pozitif elevator komutu burun AŞAĞI** döndürür (`f16.xml` Cm tablosu: pos-rad +0.436 → Cm −0.18; açık-çevrim probu: e=−0.3 → theta yükselir). Baz yasadaki `−kd·q` bu işarette **anti-damping**'tir: burun düşerken burunu daha çok aşağı iter; son 13 ft'te burun-yukarı hedefe karşın theta −1°→−3.4°'e düştü (e_cmd'in kd payı toplamı ters yöne çeviriyordu). Düzeltme `+kd·q` — ama **yalnızca flare/temas penceresinde**: go-around acil çekilişi eski işaretle akort edildiği için genel davranış bit-identical kalır (m7-000003 gerileme denemesiyle doğrulandı).
3. **Temas sonrası hdot geri beslemesi:** İlk temastan sonra `−hdot` payı sekme (porpoise) döngüsünü besler — geri sekme tırmanışlarında burun-aşağı komut üretir ve ikinci/üçüncü temasta 14–15 g zirveler görülür. Düzeltme: temasta hdot geri beslemesi kapanır, hedef önce temas anındaki değerine **kilitlenir** (`TD_DEROT_DELAY_S=0.8`), sonra 0'a yumuşak süreklenir (`TD_SLEW`).

Yeni flare yasası (yalnızca faz-5, go-around hariç, **AGL + batış kapılı**): 45 ft altında ve batış > 2.2 m/s iken **batış-servosu** devreye girer — oransal burun-yukarı (`FLARE_HDOT_GAIN·(−hdot)`) + yavaş integral (batışı `FLARE_SINK_TARGET_FPS=3.0` ft/s ≈ 0.91 m/s hedefine kilitler; P-only döngünün ~1.8° trim droop'unu ezer). Kapı **kilitlidir** (latch): bir kez açılınca temasa dek açık — adım-başı kapı, servonun batışı eşiğin altına indirdiği son adımlarda eski dalış yasasını geri getirip temasi bozuyordu. Hedef sıfırdan büyüktür (takım yüksekliğinde hover yok; 5.6 ft temas-algılama eşiği ancak gerçek batışta geçilir) ve flare penceresinde pitch kazancı `FLARE_KP=4.5`'e yükselir (baz 2.2'de hedef-gerçek droop'u teması 1.6+ m/s'e sokuyordu).

**Önce/sonra nz eğrisi** (m42-000000, temas ±0.6 sn, 120 Hz):

```
nz (g)   ÖNCE: burun-aşağı 3.2 m/s temas → 6.5 g çekiç + sekmeler 14-15 g
  6.5 ┤              ║
  4   ┤           ╔══╝╔═╗
  2   ┤  ╔════════╝   ╚═╩═╗     ╔═╗        ( PIO: her sekme yeni çekiç )
  1   ┤══╝                ╚═════╝ ╚═════
 -2   ┼────┬────┬────┬────┬────┬────┬───→ t (temas t=0)
        -0.6      temas      +0.6  sn

nz (g)   SONRA: flare 45 ft → 0.6 m/s temas → tek yumuşak yük tepesi
 1.7 ┤                   ╔╗
 1.0 ┤═══════════════════╝ ╚══════════════════════════ ( sekme yok )
     ┼────┬────┬────┬────┬────┬────┬───→ t (temas t=0)
        -0.6      temas      +0.6  sn
```

**Ölçülmüş önce/sonra tablosu** (telemetri, temas ±0.5 sn pencere tepe |nz|):

| Senaryo | ÖNCE batış | ÖNCE theta | ÖNCE tepe nz | ÖNCE sonuç | SONRA batış | SONRA theta | SONRA tepe nz | SONRA sonuç |
|---------|-----------|------------|--------------|------------|-------------|-------------|---------------|-------------|
| m42-000000 | 3.24 m/s | −2.32° | 6.45 g | hard_landing | 0.64 m/s | −0.14° | 1.73 g | full_success |
| m42-000001 | 2.88 m/s | −2.76° | 4.16 g | hard_landing | 0.63 m/s | −0.10° | 1.60 g | full_success |
| m42-000002 | 2.27 m/s | −2.84° | 4.90 g | hard_landing | 0.65 m/s | −0.03° | 1.60 g | full_success |
| m7-000000 | 3.24 m/s | −2.48° | 6.45 g | hard_landing | 0.64 m/s | −0.14° | 1.73 g | full_success |
| m7-000004 | 2.41 m/s | +2.17° | 3.81 g | hard_landing | 0.56 m/s | −0.50° | 1.63 g | full_success |
| m7-000006 | 2.70 m/s | −2.99° | 5.18 g | hard_landing | 0.53 m/s | −0.23° | 1.35 g | full_success |
| m7-000009 | 1.02 m/s | −1.93° | 2.35 g | full_success | 0.79 m/s | −0.23° | 1.80 g | full_success |
| m7-000010 | 1.28 m/s | −2.31° | 1.68 g | full_success | 0.70 m/s | −0.42° | 1.88 g | full_success |
| m7-000011 | 2.65 m/s | −3.07° | 5.75 g | hard_landing | 0.72 m/s | −0.10° | 1.73 g | full_success |

Genişletilmiş havuz (seed 7, 12 senaryo): önce **2 full / 4 partial / 6 failure** → sonra **8 full / 3 partial / 1 failure**. Kalan tek failure m7-000003'ün 10.61 m/s'lik go-around dalış çakışmasıdır — önce ve sonra birebir aynı (kasıtlı olarak dokunulmadı; bakınız "DİKKAT (kapsam)"). Doğrulama: `pytest` 226/226, `ruff` temiz, aynı tohumla iki bağımsız koşum özetleri birebir aynı (belirleyicilik korunur).

## Varyant-adaptif flare + yetki devri (W3-C)

Zincir 3'ün teşhisi iki katmanlıydı: (1) **gerçek modda ikiz, tabanın flare komutlarını eziyordu** — flare penceresinde tabanın filtreli elevator + rölanti gazı ikiz yazımından sonra kanala yeniden yazılır (GA devri emsali); yatay kanal/süruptör ikizde kalır. (2) **Dar-niyet kapı** (>2,2 m/s) yumuşak gelen varyantları kapsamıyordu → kapı AGl-birincil: pencere girişi eşiksiz tek-atımlık flare, balloon/dik girişte `FLARE_REARM_SINK_MS=2.2` ile yeniden silahlanma (latch chatter korumasıyla). Şema v1.1.0 tüketimi bağlandı: `onset_phase: descent` gerçek faz olarak enjekte edilir, `payload.margin_kg` doğrulama olarak kütle hattına girer (marj üreticide türetilir; naif eklemeye karşı çift-sayım ölçülerek reddedildi).

m44 gerçek-mod üçlüsü: önce 3× hard_landing (1,97–2,10 m/s) → sonra **1 full_success (0,427 m/s) + 2 partial_success, hard_landing sıfır, nz ≤ 1,59 g**. Kalıntı (dürüst): iki kısmi sonuçta ikiz 204–216 kt hız yasasıyla gelip 5,6 ft eşiğinde takımı sıktöriyor (temas yok, failure yok) — kalıcı çözüm ikizin hız yasası (A5 sahası), burada bilinçli kapsam dışı. Taban regresyonu: m42 üçlüsü `--smoke-gen` 3/3 full_success (0,61–0,63 m/s) — değişiklik-öncesi koşumla `fc` içerik özdeş.
