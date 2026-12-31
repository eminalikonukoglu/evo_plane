"""PX4Twin — PX4 kontrol yasalarının Python ikizi çekirdeği (A5).

plan.md §2 karar 18: Tier-1 eleme kontrolcüsü; şampiyon PX4 kontrol
yasalarının yüksek sadakatli hızlı Python replikası (~1M koşu hızı korunur,
plan.md §10 bütçe tablosu). plan.md §4: gerçek PX4 SITL uçuş başına pahalı
olduğundan Tier-1'de ikiz uçurulur, sınırda kalanlar Tier-2'de gerçek PX4
SITL ile doğrulanır (iki kademeli huni).

Bu modül yalnızca stdlib kullanır; CasADi gerektiren MPC/uyarlamalı
hesaplar ``px4_twin._lazy.require_casadi`` ile tembel yüklenir (plan.md
§2 karar 20).

Gerçek ``step`` (Faz 1): sabit kanat PX4 zincirinin Python replikası —
dıştan içe ``position_ctrl → attitude_ctrl → rate_ctrl → mixer`` kaskadı.
Rate ölçümü durum sözlüğünde gelmediği için tutum açılarının filtreli sonlu
farkıyla tahmin edilir (bkz. ``_RATE_FILTER_TAU``). Komut polariteleri
ampirik olarak doğrulanmıştır (2026-12-17 JSBSim f16 probu, repo dışı):
``elevator-cmd-norm`` + = burun AŞAĞI, ``aileron-cmd-norm`` + = sağa yatış,
havada ``rudder-cmd-norm`` + = SOLA yaw (gömülü yaw yasası ters çevirir),
yerde ``steer-cmd-norm`` + = sağa dönüş. Kazanç kaynağı: ``self.gains``
(autopilot_def sözleşmesi); eksik anahtarlar ``DEFAULT_GAINS`` Gen-0
varsayılanlarını kullanır. W10'dan itibaren A4'ün ``DEFAULT_AUTOPILOT_DEF``
tanımı bu 25 çekirdek (+4 opsiyonel flare) anahtarın tamamını doğrudan
``DEFAULT_GAINS``'ten taşır (tek kaynak; eski 3 anahtarlı kısmi tanım yok).
Ayrıca opsiyonel ``phase_targets`` (senaryo profili) ve bilinmeyen üst
düzey tanım alanlarının kayıpsız turu (``_extra``) bu modüldedir.

Hata sözleşmesi: tür ihlalleri ``TypeError``, değer/şema ihlalleri
``ValueError`` (Türkçe mesaj); QA kapısı (A10, plan.md §14.1) bunlara
dayanarak sözleşme testi yazabilir.

Sahiplik: A5 (plan.md §14.1/§14.2) — yazma hakkı yalnızca ``px4_twin/``.
Sözleşme: ``contracts/autopilot_def.schema.json`` v1.0.0 (plan.md §14.3-3);
üretici A5, tüketici A4 (JSBSim Koşumcu) ve A6 (PX4 SITL Katmanı).
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from px4_twin.channel_map import F16_CHANNEL_MAP
from px4_twin.utils import pid_step, saturation, slew_limiter

__all__ = ["DEFAULT_GAINS", "STATE_KEYS", "PX4Twin"]

# Şema dağarcıkları: contracts/autopilot_def.schema.json (family/source enum).
# plan.md §14.4-2 gereği sözleşme değişikliği sürüm artışı ister; bu kümeler
# şemayla birebir tutulur.
_FAMILY_VALUES: frozenset[str] = frozenset({"pid", "lqr", "mpc", "adaptive", "px4_param"})
_SOURCE_VALUES: frozenset[str] = frozenset({"twin", "px4", "candidate"})

#: ``step`` girdi durumunun zorunlu anahtarları — A4'ün 100 Hz çağrı sözlüğü
#: ile birebir (runner_jsbsim/flight.py, PX4Twin 100 Hz karar hızı).
STATE_KEYS: tuple[str, ...] = (
    "t", "alt", "agl", "vt", "vc", "hdot", "phi", "theta", "psi", "phase",
)

#: Sürülebilir fcs kanalları (haritadan türetilir; 6 kanal, role sırasıyla
#: mixer çıkışları: throttle, elevator, aileron, rudder, steer, speedbrake).
COMMAND_CHANNELS: tuple[str, ...] = tuple(
    channel.name for channel in F16_CHANNEL_MAP if channel.drivable
)

KT2FPS: float = 1.68781
#: kt → fps (A4 koşumcu ile aynı sabit; tek yönlü bağımlılık için kopya).

PHASE_COUNT: int = 6
#: Görev faz sayısı (scenarios.mission FULL_MISSION ile birebir).

_ALT_TARGETS_FT: tuple[float, ...] = (500.0, 22000.0, 22000.0, 8000.0, 1500.0, 0.0)
#: Faz bazlı varsayılan irtifa hedefleri (ft, MSL) — FULL_MISSION kopyası.
_SPD_TARGETS_KT: tuple[float, ...] = (180.0, 350.0, 450.0, 300.0, 180.0, 140.0)
#: Faz bazlı varsayılan hız hedefleri (kt); faz 0'da kullanılmaz (rampa yasası).

_THETA_CLAMP: tuple[tuple[float, float], ...] = (
    (-0.10, 0.26),   # 0 KALKIS (rotaasyon mantığı ayrı işlenir)
    (0.00, 0.26),    # 1 TIRMANIS
    (-0.06, 0.17),   # 2 SEYIR
    (-0.050, 0.06),  # 3 ALCALMA (sığ dalış)
    (-0.30, 0.06),   # 4 YAKLASMA (dalış)
    (-0.12, 0.14),   # 5 INIS (glideslope + flare payı)
)
#: Faz bazlı pitch setpoint sıkıştırma aralıkları (rad) — Gen-0 taban yasası
#: ile aynı tablo; ikiz guidance kazançları bunun üzerine biner.

_AILERON_LIMIT: tuple[float, ...] = (0.30, 0.15, 0.15, 0.15, 0.40, 0.40)
#: Faz bazlı aileron komut sınırı (Gen-0 taban yasası ile aynı).
_AILERON_TAKEOFF_LIMIT: float = 0.10
#: Faz 0 kalkış yuvarlanması/ilk tırmanış (AGL < 30 ft) aileron otoritesi tavanı.
#: Yerde kanat yatay hedeflenir (``_roll_setpoint`` → 0.0) ve yön burun tekeriyle
#: tutulur; ±0.30 aileron yüksek dinamik basınçta roll-rate döngüsünü limit-
#: cycle'a sokup gövdeyi zıplatıyordu (W7-C1 yan rüzgâr: uçak 5.5-5.8 ft AGL'de
#: sıçrayarak 370 kt'ye kadar kalkamıyor, döngü temizlenince ~250 kt'de
#: sıçramasız kalkıyor; yüksekte 2.9 g rotasyon sıçraması buradan geliyordu).
#: 0.10 aileron kanadı yatay tutmaya yeter; 30 ft üstünde tam limit (0.30) döner.
_AILERON_TAKEOFF_AGL_FT: float = 30.0
#: Faz 0 aileron kısıtının uygulandığı üst AGL sınırı (ft).

GROUND_AGL_FT: float = 5.6
#: agl bu değerin altındaysa ve t > 1.0 ise yerde sayılır (A4 kuralı).
AIRBORNE_AGL_FT: float = 100.0
#: Bu irtifaya çıkmışsa uçuş bayrağı kalıcı set edilir (speedbrake rollout).
ROTATION_VC_KT: float = 147.5
#: Rotaasyon hızı eşiği (kt). Gen-0 taban (135 + 25 × kütle kesri) kullanır;
#: ikiz durumunda kütle kesri gelmediğinden orta kütle (0.5) varsayılır.
ROTATION_AGL_FT: float = 200.0
#: Kalkış tırmanışında ilk 200 ft'de daha dik pitch hedefi (Gen-0 kuralı).
CLIMB_HANDOVER_START_AGL_FT: float = 200.0
#: Faz 1 (TIRMANIS) pitch yasasının kalkış yasasından devralmaya başladığı
#: AGL (ft). Bunun altında/yerde uçak hâlâ kalkış rejimindedir: pitch setpoint
#: faz 0 rotasyon/tırmanış yasasıyla sürer (W7-C1: t=40 s sabit faz geçişi
#: uçağı yerde/çok alçakta yakalarsa ani burun-yukarı sıçraması ve yerde
#: tekerlek kaldırma olmasın diye).
CLIMB_HANDOVER_END_AGL_FT: float = 600.0
#: Kalkış pitch yasasından faz 1 tırmanış yasasına doğrusal harmanın tamamlandığı
#: AGL (ft): 200→600 ft bandında kalkış değeri (0.16/0.12 rad) ile tırmanış
#: komutu karışır; 600 ft üstünde yasa tamamen tırmanış yasasıdır (bumpless
#: devir; ayrıca _THETA_SLEW_RATE sürüklemesi geçişi yumuşatır).

_ELEVATOR_LIMIT: float = 0.50
_RUDDER_LIMIT: float = 0.25
_STEER_LIMIT: float = 0.70
_THR_MIL: float = 0.5
#: Askeri güç komut tavanı (fcs/throttle1 = cmd × 2 → 0.5 = tam askeri).
_BANK_LIMIT: float = 0.20
_RATE_SP_LIMIT: float = 0.60
_YAW_SP_LIMIT: float = 0.30
_GYRO_MIN_COS_PITCH: float = 0.1
#: Jiroskop → Euler hızı dönüşümünde cos(theta) tabanı (|theta| ≈ 84°).

_RATE_FILTER_TAU: float = 0.12
#: Rate tahmini 1. derece alçak geçiren zaman sabiti (sn); 100 Hz örneklemede
#: sensör gürültüsünün türev kaynaklı sallasını bastırır. 0.20'den 0.12'ye
#: çekildi (2026-12-18): flare bandındaki faz gecikmesi θ takip hatası
#: üretiyor, taban otopilot gerçek q okurken ikiz fark üzerinden tahmin
#: ediyor; 0.12 sn gecikme/filtre dengesi flare takibini kurtarır
#: (diag_after3 kanıtı: 150 ft geçişinde +1.2 m/s pencere batışı).

_RATE_NOISE_TAU: float = 0.35
#: Gürültü modu tutum ön-süzgeci zaman sabiti (sn; W9-B4). W7 sonrası
#: kalan >3 g işlerin 13/14'ü ``sensor_noise`` idi: ``_read_state`` theta/phi
#: açılarına σ=0.01 rad (psi 0.008) beyaz gürültü ekler; sonlu fark bunu
#: q_raw std ≈ √2·σ/dt ≈ 1.7 rad/s'ye büyütür, ``_RATE_FILTER_TAU``=0.12
#: yalnız ~0.31 rad/s'ye indirir ve yüksek dinamik basınçta elevator/pitch
#: döngüsüne 3-4 g yük sıçraması taşır. Çözüm gürültü-farkındalıklı ön
#: süzgeçtir: ikinci fark (jitter) EMA'sı eşiği aşınca HAM RATE değil HAM
#: TUTUM AÇISI 1. derece alçak geçirilir, sonra farkı alınır (std
#: σ/(tau+dt) ≈ 0.028 rad/s → mevcut 0.12 LPF ile ~0.005 rad/s). Temiz
#: uçuşta (jitter eşiği altında) ön-süzgeç KAPALIDIR: çıktı bayt-bayt eski
#: yoldur (W7/C1 kazanımları korunur). ``0.0`` (monkeypatch) filtreyi
#: tümüyle kapatır → eski davranış birebir. 0.35 seçimi W7-90
#: ``sensor_noise`` 18'lik setinde tau taramasıyla (0.15/0.20/0.25/0.35:
#: tepe max G 2.935/2.843/3.307/2.704, tümü 0 kaza) belirlendi; 0.25'te
#: g42-000078 iniş zıplaması 3.307 g'ye çıkıyordu.
_NOISE_D2_TAU: float = 0.05
#: Jitter (ikinci fark) EMA zaman sabiti (sn): gürültü başlangıcında
#: ~0.05-0.1 sn içinde tam aktivasyon (hızlı ama tek örneklik darbe
#: tetiklemez).
_NOISE_D2_MIN: float = 0.0015
#: Gürültü skoru taban eşiği (rad; EMA |ikinci fark|). Bunun altında ön
#: süzgeç kapalıdır. Temiz uçuşta |d2| ≈ θ''·dt² ~ 1e-5..7e-4 rad
#: (θ'' ≤ 10 rad/s² için); sensor_noise σ=0.01 rad'da E|d2| ≈ 0.0195 rad —
#: arada ~4-20× ayrım vardır.
_NOISE_D2_FULL: float = 0.005
#: Tam aktivasyon eşiği (rad): taban→tam arası doğrusal ağırlık w∈[0,1]
#: ön-süzgeç zaman sabitini ``w·_RATE_NOISE_TAU`` yapar (kısmi şiddetli
#: gürültüde kısmi süzgeç).

_SLEW_RATES: dict[str, float] = {
    "fcs/throttle-cmd-norm": 3.0,
    "fcs/elevator-cmd-norm": 6.0,
    "fcs/aileron-cmd-norm": 6.0,
    "fcs/rudder-cmd-norm": 6.0,
    "fcs/steer-cmd-norm": 6.0,
    "fcs/speedbrake-cmd-norm": 2.0,
}
#: Kanal bazlı slew limitleri (birim/sn). Yüzeyler A4'ün Gen-0 alçak
#: geçireniyle (tau≈0.08 sn) karşılaştırılabilir agroda; throttle daha yavaş.

DEFAULT_GAINS: dict[str, float] = {
    "fw_pitch_alt_kp": 0.00045,   # rad/ft — alt hatası → pitch setpoint
    "fw_pitch_vs_kp": 0.0022,     # rad/(fps) — tırmanma hızı geri beslemesi
    "fw_pitch_att_kp": 2.2,       # rad/s per rad — tutum → q setpoint
    "fw_pitch_att_ki": 0.0,       # (pitch trim sapması gözlenmedi; kapalı)
    "fw_pitch_rate_kp": 1.5,      # cmd per rad/s — q döngüsü (polarite: -u)
    "fw_roll_att_kp": 2.2,        # rad/s per rad — tutum → p setpoint
    "fw_roll_att_ki": 0.25,       # rad/s per (rad·sn) — kanat trim integrali
    "fw_roll_rate_kp": 1.0,       # cmd per rad/s — p döngüsü
    "fw_roll_head_kp": 1.0,       # rad bank per rad rota hatası
    "fw_roll_head_ki": 0.15,      # rad bank per (rad·sn) — rota PI integrali
    "fw_roll_xtk_kp": 0.004,      # rad bank per m — enine-iz PD (cross_m)
    "fw_roll_xtk_ki": 0.00001,    # rad bank per (m·sn) — enine-iz integrali
    "fw_roll_xtk_kd": 0.08,       # rad bank per (m/sn) — enine-iz sönüm
    "fw_yaw_head_kp": 0.4,        # rad/s yaw SP per rad rota hatası
    "fw_yaw_rate_kp": 0.5,        # cmd per rad/s — r döngüsü (polarite: -u)
    "fw_yaw_rate_ki": 0.0,        # cmd per rad — crab trim integrali (Gen-0: kapalı)
    "steer_kp": 3.2,              # yerde burun tekeri P (rad hatası)
    "steer_kd": 1.0,              # yerde burun tekeri D (yaw hızı)
    "steer_ki": 0.8,              # cmd per (rad·sn) — yerde yön PI integrali
    "steer_kcross": 0.020,        # cmd per m — pist merkezi düzeltmesi (cross_m)
    "steer_kcross_ki": 0.0005,    # cmd per (m·sn) — yerde enine-iz integrali
    "fw_throttle_kp": 0.001,      # cmd per fps hız hatası (Gen-0 taban değeri)
    "fw_throttle_ki": 0.0004,     # cmd per (fps·sn); integral kıskacı ±300
    # Yaklaşma-hız referansı tabanı (kt) — plan §2b "150 kt taban"; A7
    # flare_speed_law satırının fw.approach_speed_kt hedefinin canlı taşıyıcısı.
    "fw_approach_speed_kt": 150.0,
    "speedbrake_kp": 0.1,         # deploy kesri per kt aşırı hız
    # W10: flare servosunun opsiyonel kazanç/parametre anahtarları — tanımsızsa
    # ``runner_jsbsim.flight`` modül sabitleri (45 ft, 4.5, 0.0035, 3.0 ft/s)
    # ve ikiz flare yasası aynı varsayılanları kullanır; geriye uyum bozulmaz.
    # W12 D2: ikiz flare yasası (``_flare_law``) bu 4 anahtarı
    # ``flare_authority == "twin"`` bayrağıyla devreye girdiğinde OKUR (bkz.
    # ``_FLARE_AUTHORITY_KEY``); bayrak yokken eski taban servo fallback kalır
    # ve ikiz bu anahtarları kullanmaz (eski yol bayt-eşit). Anahtar adları
    # "pitch" belirtecini taşır: ``channel_map.validate_mapping`` bir kazanç
    # anahtarını rol takma adlarına (PITCH: pitch/elevator/attitude/rate) göre
    # denetler; ``fw_flare_kp`` gibi çıplak adlar FAZLA bulgusu üretirdi
    # (channel_map.py bu dalgada başka ajanın/izin dışı dosya — ad bu yüzden
    # uyumlu seçildi; taban otopilot ayrıca eski ``fw_flare_*`` adlarını da
    # okur).
    "fw_flare_pitch_kp": 4.5,              # flare penceresi pitch kazancı
    "fw_flare_pitch_hdot_gain": 0.0035,    # rad / (ft/s) batış oransal kazancı
    "fw_flare_pitch_sink_fps": 3.0,        # flare batış hedefi (ft/s)
    "fw_flare_pitch_engage_agl_ft": 45.0,  # flare kapısı (ft AGL)
}
#: Gen-0 varsayılan kazanç seti (autopilot_def ``gains`` anahtarı yoksa).
#: Değerler A4'ün ispatlanmış Gen-0 taban otopilotuyla hizalı seçildi; pitch
#: rate sönümünün işareti 2026-12-17 polarite probuyla DÜZELTİLDİ (taban
#: yasasındaki -kd*q terimi gömülü FCS zincirinde antisönüm üretiyordu).
#: Anahtar adları validate_mapping rol takma adlarıyla bilinçli uyumlu:
#: pitch/roll/yaw/throttle/steer/speedbrake alt dizelerini taşır.
#:
#: Lateral kazançlar (runway_exit RCA'sı — A5 gece 2026-12-18):
#: * ``fw_roll_head_ki``: rota hatası → bank kaskadının integral üyesi.
#:   Yatay rüzgâr/trim sapmaları KALICI durumdur (crosswind offsets are
#:   steady-state); P-only dış döngü sapmayı hata olarak taşır — sentetik
#:   koşumda −0.0021 rad kalıcı rota hatası ve ~0.55 m/s enine sürüklenme
#:   ölçüldü; integral sapmayı komuta çevirip hatayı sıfırlar (P-only
#:   leaves bias). Anti-windup: bank komutu kıskaca çarparken donar.
#: * ``fw_roll_att_ki``: kanat-tutum (aileron trim) integrali. Telemetri
#:   kanıtı (m42-000000, sıfır rüzgâr): P-only tutum döngüsü aileron trim
#:   sapmasını TUTUM hatası olarak taşır — φ = −0.0022 rad kalıcı bank biası
#:   → yanal savurma → TD'de ~300 m sürüklenme. İç döngü integrali trim
#:   sapmasını komuta çevirir (dış döngüden hızlı: τ_i ≈ 8.8 sn < rota 12.5 sn).
#: * ``fw_roll_xtk_kp/_kd``: enine-iz (cross-track) hatası → bank L1-benzeri
#:   PD; kazançlar POZİTİF büyüklük taşır, YASA İşARETİ UYGULAR
#:   (katkı = −(kp·cross + kd·ċross): cross sağdaysa bank sola). Girdi
#:   ``state["cross_m"]`` İSTEĞE BAĞLIDIR: A4'ün ``_twin_state`` izdüşümü
#:   (STATE_KEYS, test-pinned 10 anahtar) bugün cross taşımaz; anahtar
#:   gelmediğinde yasa doğal olarak rota-hata hattına düşer (bkz.
#:   ``_read_cross_m``). A4 tarafı tek satırla besleyebilir. kp mertebesi:
#:   0.004 rad/m → 50 m ofset tam kıskaç (_XTK_BANK_LIMIT), 10 m ofset
#:   ~2.3° bank; sentetik N vakası 180 sn'de 30 m → <2 m nil'leme kanıtı.
#: * ``fw_yaw_rate_ki``: crab rudder trim integrali — r-hatasını (LPF'li)
#:   yalnız rota-tutuş bandında biriktirip SÜREKLİ rudder ofseti taşır.
#:   GEN-0'DA KAPALI (0.0): r sensör gürültüsü altında integral random-walk'ı
#:   kendi başına yanKay sapma üretebilir (m42-000002 kanıtı); evrim
#:   hedefi olarak açık kalabilir (test-pinned rudder −0.15 büyük hatada
#:   kapı sayesinde korunur).
#: * ``steer_ki``/``steer_kcross``: yerde yön PI + merkez-hat dönüşü (katkı
#:   −kcross·cross; cross sağdaysa burun solu). Eski 3 anahtarlı Gen-0
#:   tanımının açık ``steer_kp=0.2`` sapmasına karşı integral, yuvarlanma boyunca
#:   yatay rüzgâr burun-savurma momentini taşır (m42-000001 kanıtı: zayıf
#:   steer ile yerde +98 m sapma).
#:
#: Lateral integral disiplini (2026-12-18 gece koşum kanıtıyla): faz
#: geçişlerinde integral SIFIRLANMAZ — flare penceresinde (faz 4→5) silinen
#: crab/trim ofseti batışı ~+1.5 m/s artırıp solver çökmesine yol açtı
#: (m42-000001 crash). Reset yalnız yer↔hava kenarında yapılır (yön ekseni
#: değişir); trim öğrenimi görev boyunca taşınır. Integral GİRDİLERİ ham
#: değil _ERR_FILTER_TAU alçak geçirenden geçer: sensör gürültüsünün
#: integral random-walk'ı P terimlerinin tepkisini yavaşlatmadan bastırılır.

_THR_INTEGRAL_LIMIT: float = 300.0
_ATT_INTEGRAL_LIMIT: float = 0.2
_RATE_INTEGRAL_LIMIT: float = 0.5

_HEAD_INTEGRAL_LIMIT: float = 0.10
#: Rota PI integralinin bank kıskacı (rad). Trim-ölcüsünde tutulur: integral
#: manevra otoritesi DEĞİL, kalıcı sapma telafisidir. 0.05 → 0.10 (tarama
#: kanıtı): heavy-yük dengesiz triminde gereken φ_sp ofseti 0.05 kıskacı
#: aşınca ψ hatası kalıcı kalıp iz takibi sürüklenme besliyordu
#: (m42-000002: 200.2 → 198.2 m).
_YAW_INTEGRAL_LIMIT: float = 0.10
#: Crab rudder integrali kıskacı (cmd); P rudder sınırının (_RUDDER_LIMIT
#: 0.25) altında, trim-ölcüsünde.
_STEER_INTEGRAL_LIMIT: float = 0.60
#: Yerde yön PI integrali kıskacı (cmd); _STEER_LIMIT (0.70) altında.
_STEER_XTK_INTEGRAL_LIMIT: float = 200.0
#: Yerde enine-iz integrali kıskacı (m·sn; katkı = ki·I ≤ 0.10 cmd).
#: Yalnız ``cross_m`` gelip uçak yerdeyken birikir; psi integrali o anda
#: donduğu için kapalı-crab'ı bu üye taşır (sentetik Q vakası kanıtı).
_XTK_BANK_LIMIT: float = 0.20
#: Enine-iz PD bank katkısı tek başına bu sınırı aşamaz (ana _BANK_LIMIT ile
#: birlikte toplanır).
_XTK_INTEGRAL_LIMIT: float = 4000.0
#: Enine-iz integrali kıskacı (m·sn birim; katkı = ki·I ≤ 0.04 rad). Rota
#: integrali yerine KAPALI-CRAB'ı taşıyan üye: ``cross_m`` gelendiğinde rota
#: integrali DONAR (NPFG ayrımı — crab meşrudur, rota hatası nil'lenmez),
#: kalıcı rüzgâr sapmasını enine-iz integrali sıfıra indirir.
_CRAB_TRIM_BAND: float = 0.02
#: Crab rudder integralinin birikim bandı (rad rota hatası): yalnız rota
#: tutuşa yakınken (trim rejimi) birikir; büyük manevrada donar (P hükmeder,
#: windup ve pinned-davranış sapması önlenir).
_CROSS_FILTER_TAU: float = 0.5
#: Enine-iz hızının 1. derece alçak geçiren zaman sabiti (sn) — ``cross_m``
#: sonlu farkı gürültüsünün D katkısını yumuşatır (rate filtresiyle aynı
#: gerekçe, bkz. ``_RATE_FILTER_TAU``).
_ERR_FILTER_TAU: float = 2.0
#: Lateral integral GİRDİLERİNİN (rota/tutum/r hatası) alçak geçiren zaman
#: sabiti (sn). P terimleri ham hatayla çalışmaya devam eder; yalnız
#: integral girdisi filtrelenir — sensör gürültüsünün integralde
#: random-walk üretip kalıcı yanKay sapmaya dönüşmesi önlenir (m42-000002
#: kanıtı: filtresiz kabuk integrali seyirde +0.27 m/s sürüklenme besledi).
_THETA_SLEW_RATE: float = 0.06
#: Pitch setpoint sürükleme hızı (rad/sn) — taban otopilotun kanıtlanmış
#: ``theta_s`` yumuşatmasıyla aynı mertbe (0.0005 rad/adım × 120 Hz). Faz
#: geçişlerindeki ani guidance sıçramalarını (−0.30 dalış → flare) ve flare
#: mikro-geçişlerini yumuşatır; 150 ft geçişindeki pencere batışını ~1.6
#: m/s düşürür (GA eşiği altına — diag_after1/2 kanıtı).
_ELEVATOR_FILTER_TAU: float = 0.08
#: Elevator komut hedefine 1. derece alçak geçiren zaman sabiti (sn). Taban
#: Gen-0 otopilotu elevator'ini aynı tau ile filtreler (``_filt("e", ...,
#: 0.08)``); ikizde bu filtre yoktu, kalan sensör gürültüsü doğrudan
#: elevator'a taşınıyordu. Filtre hedefe (slew öncesi) uygulanır; temiz
#: uçuşta 0.08 sn gecikme mertebesindedir.
_THETA_SLEW_RATE_FLARE: float = 0.144
#: Son 60 ft'teki flare sürükleme hızı (rad/sn) — taban otopilotun 0.0012
#: rad/adım karşılığı; flare zamanında toplanabilsin diye hızlandırılır.
_THETA_FLARE_AGL_FT: float = 60.0
#: Flare hızlandırma yükseklik eşiği (ft AGL).
#:
#: Yaklaşma-hız yasası sabitleri (plan §2b Değişiklik 1; W3-C kanıtı;
#: W9-B4 yeniden tasarımı). Tarihçe: W3-C'de flare penceresine 204-216 kt
#: ile gelip 5,6 ft eşiğinde takımı sıkıştırma (temassız bitiş) için üç
#: parçalı bir yasa yazıldı: rampalı referans + pitch'e sınırlı burun-yukarı
#: boşaltma (``_VC_BLEED_*``, kapı üstü) + kapı-altı burun-aşağı glide
#: düzeltmesi (``_VC_GLIDE_*``); gaz PI'ı ve speedbrake kıskacı eski faz
#: hedeflerinde (180/140 kt) kalmıştı. Zincir 5'te real-twin nesilleri
#: 66/80 kaza üretti (temas 232-266 kt, batış 4,0-11,3 m/s): gaz PI'ı eski
#: faz hedefini tuttuğundan uçak YAVAŞLAYAMIYOR, kapı-altı pitch-down
#: yalnız süzülmeyi dikleştiriyordu → yasa W4-rev2'de kapatıldı
#: (``_VC_LAW_ENABLED=False``, bkz. docs/w4_closing_report.md).
#:
#: W9-B4 tasarımı — TECS-benzeri hız/irtifa ayrımı (iki hedef çatışmaz):
#:   (1) PITCH = irtifa/glide yolu: ``_pitch_setpoint`` hız geri beslemesi
#:       TAŞIMAZ; kapı-altı pitch-down ve kapı-üstü bleed terimleri
#:       KALDIRILDI (pitch yalnız alt-hatası + hdot + faz kıskacı + mush/
#:       stall korumaları; flare penceresi zaten taban otopilot flare
#:       servosunda).
#:   (2) GAZ PI'ı + speedbrake kıskacı = hız: faz 4 (YAKLAŞMA) ve 5 (İNİŞ)'te,
#:       ``set_targets(speed_fps=...)`` override'ı yokken, hız hedefi
#:       rampalı yaklaşma-hız referansıdır (``_approach_speed_ref``;
#:       ``_VC_REF_SLEW_KTPS`` 5 kt/sn rampa). TEK KURAL (W12 S2):
#:       yaklaşma hedefi = ``fw_approach_speed_kt`` + (profil YAKLASMA hızı
#:       − 180); varsayılan profilde (180 kt) 150 kt kalır, seyir 450 ↔ 449
#:       gibi profil farkları hedefi sıçratmaz. Fiziksel kıskaç
#:       [_VC_REF_MIN_KT, _VC_REF_MAX_KT] = [90, 200] kt. Speedbrake eşiği
#:       (hedef + 15 kt) aynı tek kuralın tabanlı durağan hedefini izler
#:       (``_approach_speed_target_fps``; rampa yalnız gaz PI'ının faz-4
#:       giriş adımını yumuşatır — rampalı referansla frenin 2-3 sn geri
#:       çekilmesi W7-90'da 5 outcome bozuyordu).
#:   (3) ALT GÜVENLİK TABANI: gaz/speedbrake hedefi
#:       ``_approach_speed_floor_kt`` altına inmez — varsayılan
#:       ``_VC_SPEED_FLOOR_KT`` (140 kt): GA düşük-hız eşiği 130 kt'nin
#:       (``runner_jsbsim.flight.GA_MIN_SPEED_KT``) 10 kt üstünde; evrim
#:       kazancı aşağı çekse bile uçak yavaş-hız go-around'una / stall'a
#:       itilmez. Daha düşük taban YALNIZ ``autopilot_def["limits"]``
#:       içinde sayısal stall hızı (``stall_speed_kt``/``v_stall_kt``)
#:       verilmişse açılır: taban = max(1.30 × Vs, 90) (güvenlik çarpanı
#:       1.30; zemin ``_VC_REF_MIN_KT`` = 90 kt). Bilgi yoksa taban 140 kt.
#:   (4) Faz 0-3 ve açık ``speed_fps`` override'ı BAYT-BAYT eski davranıştadır
#:       (GA penceresi: go-around'da taban otopilot yetkiyi alır; faz ≤3'te
#:       referans hiç üretilmez). ``_VC_LAW_ENABLED=False`` (monkeypatch)
#:       eski yolu birebir geri verir (A/B ölçümü ve testler için).
_VC_LAW_ENABLED: bool = True
_VC_REF_SLEW_KTPS: float = 5.0
#: Yaklaşma-hız referansının rampa hızı (kt/sn). Faz 3→4 sınırında referans
#: ölçülen hızdan başlar ve bu hızla tabana iner — adım sıçraması değil
#: sürüklenmiş rampadır (doğrulama R vakası: monoton, sıçramasız).
_VC_REF_MIN_KT: float = 90.0
_VC_REF_MAX_KT: float = 200.0
#: Yaklaşma-hız referansının fiziksel kıskacı (kt): bozuk/sıfır kazanç
#: yasayı kilitlemesin.
_VC_SPEED_FLOOR_KT: float = 140.0
#: Gaz PI'ı ve speedbrake kıskacının alt güvenlik tabanı (kt) — bkz. üstteki
#: (3); GA düşük-hız eşiği 130 kt'nin 10 kt üstü. Stall hızı bilgisi yoksa
#: (ya da geçersizse) her durumda bu taban uygulanır.
_APPROACH_PROFILE_REF_KT: float = 180.0
#: Tek kuralın referans noktası (kt): FULL_MISSION / ``_SPD_TARGETS_KT[4]``
#: (faz 4 YAKLASMA) kanonik hızı; profil yaklaşma hızı buradan saptığı kadar
#: hedefe eklenir — varsayılan profilde (180 kt) hedef ``fw_approach_speed_kt``.
_STALL_SPEED_SAFETY_FACTOR: float = 1.30
#: Stall hızı bilgisi verildiğinde alt taban çarpanı: taban =
#: max(1.30 × Vs, 90) (zemin ``_VC_REF_MIN_KT``; Vs yoksa 140 kt).
_STALL_SPEED_KEYS: tuple[str, ...] = ("stall_speed_kt", "v_stall_kt")
#: ``autopilot_def["limits"]`` içinde aranan opsiyonel stall hızı (kt)
#: anahtarları; bool/sayısal olmayan/sonlu olmayan/≤0 değer yok sayılır.
_PHASE5_GEAR_UP_SINK_BIAS_FPS: float = 24.0
#: Faz 5 (INIS) pitch yasasına takım YUKARIYKEN eklenen batış ön-yükü (ft/s,
#: aşağı pozitif; ``raw -= fw_pitch_vs_kp * ön_yük``). Opsiyonel durum anahtarı
#: ``state["gear_up"]`` (A4 `_twin_state` besler; yoksa 0 = nötr) yalnız takım
#: yukarıdayken devrededir: alt-hatası yasası saf oransal olduğundan irtifa
#: sıfıra yaklaşırken hdot hedefi de sıfıra çöküyor; takımı yukarı kilitli
#: ``flap_gear`` göbek inişinde daha az sürükleme + negatif trim alfa ile
#: uçak pist yüksekliğinde asılı kalıp 760 s görev duvarına takılıyordu
#: (no_touchdown_float). Normal (takım aşağı) inişler bu sabitten ETKİLENMEZ
#: (gear_up=0 → bayt-bayt eski yasa); değer W7-C1 ölçümüyle kalibre edilir.
_PHASE5_GEAR_UP_THETA_MIN_RAD: float = -0.24
#: Takım yukarı faz-5 dalış tabanı (rad): ``_THETA_CLAMP[5]`` tabanı (-0.12)
#: yerine geçer. Yüksek irtifada daha dik dalış (düşük sürüklemeli gövde
#: pistin üstüne vakitlice insin), 150 ft bandında batış profilinin kendisi
#: değişmediği için GA batış eşiği (6 m/s) korunur; 45 ft flare kapısı ve
#: altındaki baseline flare servosu aynen çalışır. Normal inişte (gear_up=0)
#: kullanılmaz.

# --- W12 D2 (A2): TECS + gain_schedule + ikiz flare yasası ------------------
# Aşağıdaki sabitler ve yollar YALNIZ autopilot_def opsiyonel alanları
# taşıdığında devrededir: ``gain_schedule`` (TECS + LQR kazanç çizelgesi) ve
# ``flare_authority == "twin"`` (ikiz flare servosu). İkisi de yokken ``step``
# BAYT-EŞİT eski davranıştadır (D1 testleri yeşil kalır).

_TECS_G_FTPS2: float = 32.174
#: Yerçekimi ivmesi (ft/s²): özgül toplam enerji E = h + V²/(2g) (ft).
_TECS_VT_RATE_TAU: float = 0.30
#: TECS enerji hızı Edot = hdot + V·Vdot/g için gerçek hava hızı türevinin
#: birinci derece alçak geçiren zaman sabiti (sn).
_TECS_ENERGY_DEFAULTS: dict[str, float] = {
    "k_energy": 0.35,    # boyutsuz — enerji hatası teriminin e_D içindeki payı
    "k_couple": 0.0004,  # rad/fps — hızlıysa burun yukarı (enerji dağılımı)
}
#: Yalnız ``gain_schedule["tecs"]`` bloğunda verilmediğinde kullanılan TECS
#: sabitleri. k_alt/k_edot/k_dist_p/k_dist_i verilmezse controller'ın mevcut
#: ``fw_pitch_alt_kp``/``fw_pitch_vs_kp``/``fw_throttle_kp``/``fw_throttle_ki``
#: kazançlarına düşülür (yapısal ayarın TECS içinde aynen taşınması).

_FLARE_HDOT_FILTER_TAU: float = 0.15
#: İkiz flare yasasının hdot alçak geçiren zaman sabiti (sn) — taban
#: otopilot ``FLARE_HDOT_FILTER_TAU_S`` = 0.15 ile aynı (gürültü bastırma).
_FLARE_INTEGRAL_GAIN: float = 0.0025
#: Flare batış hatası → pitch integral kazancı (rad/(ft/s·sn)) — taban
#: ``FLARE_INTEGRAL_GAIN`` ile aynı; batışı ``fw_flare_pitch_sink_fps``
#: hedefine kilitler, trim droop'unu ezer.
_FLARE_ERR_CLAMP_FPS: float = 3.0
_FLARE_ERR_CLAMP_MIN_FPS: float = -1.5
#: Flare integral hata kırpma aralığı (ft/s) — taban ``FLARE_ERR_CLAMP_*``.
_FLARE_THETA_MIN_RAD: float = -0.02
_FLARE_THETA_MAX_RAD: float = 0.10
#: Flare burun sınırları (rad) — taban ``FLARE_THETA_MIN/MAX_RAD``.
_FLARE_REARM_SINK_MS: float = 2.2
#: Flare kapısı yeniden silahlanma batış eşiği (m/s) — taban
#: ``FLARE_REARM_SINK_MS``: pencereye dik girişte kapı açılır; yumuşak yol
#: (``_flare_used``) yaklaşım başına tek atımlıktır.
_FLARE_SLEW_RATE: float = 0.30
#: Ikiz flare penceresinde pitch setpoint sürükleme hızı (rad/sn) = taban
#: ``FLARE_SLEW`` (0.0025 rad/adım × 120 Hz) — flare pull-up'ı vaktinde
#: tamamlanır; pencere dışı ``_THETA_SLEW_RATE``/``_THETA_SLEW_RATE_FLARE``.
_FPS2MS: float = 0.3048
#: ft/s → m/s (flare kapısı batış eşiği karşılaştırması).
_FLARE_AUTHORITY_KEY: str = "flare_authority"
#: ``autopilot_def`` üst düzey bayrağı (şema kökünde additionalProperties
#: serbesttir; ``PX4Twin._extra`` ile kayıpsız tur): ``"twin"`` ise ikiz
#: flare yasası devrededir ve ``flight.py`` taban flare servosunu çizmez;
#: yoksa/başka değer ise eski taban servo fallback olarak kalır.

#: ``gain_schedule`` sözleşmesi (autopilot_def.schema.json v1.1.0: üst düzey
#: anahtar → sayı sözlüğü; TÜM değerler sayısal olmalıdır):
#: * ``point_<i>``: nokta kaydı — ``alt_ft``, ``vc_kt``, ``mach`` (nokta
#:   koordinatı), ``trim_theta_rad``/``trim_elevator``/``trim_throttle``
#:   (trim), ``k_alt``/``k_edot``/``k_dist_p``/``k_dist_i`` (noktada geçerli
#:   LQR/TECS kıskaçlı kazançlar) ve LQR ham kazançları ``k_<durum>``.
#: * ``tecs``: ortak TECS sabitleri — ``k_energy``, ``k_couple``, ``k_alt``,
#:   ``k_edot``, ``k_dist_p``, ``k_dist_i``.
#: Controller en yakın noktayı (|Δalt|/5000 + |Δvc|/200) seçer; nokta
#: alanları ``tecs`` bloğunu ezer, eksikler mevcut ``_gain`` varsayılanına
#: düşer.


def _parse_gain_schedule(schedule: object) -> dict[str, object] | None:
    """``autopilot_def["gain_schedule"]`` sözlüğünü güvenli iç biçime çevirir.

    Şema sözleşmesi (v1.1.0) üst düzeyde anahtar → *sayı sözlüğü* ister;
    yapı ``{"point_<i>": {..., "alt_ft", "vc_kt"}, "tecs": {...}}``
    biçimindedir (bkz. modül sabiti notu). Geçersiz bloklar (sözlük değil,
    sayısal olmayan/bool/NaN değer taşır) sessizce atlanır; hiç geçerli
    nokta/TECS bloğu yoksa ``None`` döner — controller eski (bayt-eşit)
    yola düşer. Noktalar (alt_ft, vc_kt, giriş sırası) demetiyle sıralanır:
    aynı ``gain_schedule`` farklı anahtar sırasıyla aynı sonucu verir.

    Returns:
        ``{"points": [dict, ...], "tecs": dict}`` ya da ``None``.
    """
    if not isinstance(schedule, dict):
        return None
    points: list[dict[str, float]] = []
    tecs: dict[str, float] = {}
    key_order = sorted(
        (key for key in schedule if isinstance(key, str)),
        key=lambda item: (item != "tecs", item),
    )
    for key in key_order:
        block = schedule[key]
        if not isinstance(block, dict):
            continue
        clean: dict[str, float] = {}
        valid = True
        for name, value in block.items():
            if (
                not isinstance(name, str)
                or isinstance(value, bool)
                or not isinstance(value, (int, float))
            ):
                valid = False
                break
            number = float(value)
            if not math.isfinite(number):
                valid = False
                break
            clean[name] = number
        if not valid:
            continue
        if key == "tecs":
            tecs = clean
        elif key.startswith("point") and "alt_ft" in clean and "vc_kt" in clean:
            clean["_order"] = float(len(points))
            points.append(clean)
    if not points and not tecs:
        return None
    points.sort(key=lambda p: (p["alt_ft"], p["vc_kt"], p["_order"]))
    return {"points": points, "tecs": tecs}


# --- W12 D2 ek: opt-in enerji/iniş yönlendirmesi (energy_guidance = w12) ----
# YALNIZ autopilot_def üst düzey ``energy_guidance`` bloğu (mode "w12") varsa
# devrededir; blok yoksa tüm yeni yollar atlanır ve ``step`` bayt-eşit eski
# davranıştadır (D1/D2 testleri yeşil kalır). Amaç: faz 3-5'te hız tavanı
# korumalı irtifa yasası (hız aşımı → burun yukarı düzeltmesi, pitch tabanı
# derinleştirme), hız tavanına bağlı speedbrake ve flare'da hız-farkındalıklı
# hold-off (vc > temas hedefi + pay iken batış hedefi küçük → hız hedefe
# inene dek yer etkisinde bekle, sonra normal batışla temasa izin ver).
_EG_KEY: str = "energy_guidance"
#: W12 enerji modu varsayılan parametreleri. ``autopilot_def`` üst düzey
#: ``energy_guidance`` alanı (şema kökü ek alanlara açık; ``PX4Twin._extra``
#: ile kayıpsız tur) ``{"mode": "w12", <parametre>: sayı, ...}`` biçimindedir;
#: blokta eksik/geçersiz alan bu değerden gelir. Ölçümle kalibre: varsayılan
#: uçak ve 18,6 m kanat 1000/1005 descent parçasında iniş hedefini sağlar;
#: synth bu değerleri aday tanıma yazar.
_EG_DEFAULTS: dict[str, float] = {
    "p3_theta_min_rad": -0.35,   # faz 3 pitch alt kırpımı (rad; taban -0.05)
    "p4_theta_min_rad": -0.50,   # faz 4 pitch alt kırpımı (rad; taban -0.30)
    "p5_theta_min_rad": -0.30,   # faz 5 pitch alt kırpımı (rad; taban -0.12)
    "p3_theta_max_rad": 0.06,    # faz 3 pitch üst kırpımı (rad; taban 0.06)
    "p4_theta_max_rad": 0.06,    # faz 4 pitch üst kırpımı (rad; taban 0.06)
    "p5_theta_max_rad": 0.16,    # faz 5 pitch üst kırpımı (rad; taban 0.14)
    "speed_cap_kp": 0.0025,      # rad / fps — v_max aşımına pitch-up düzeltmesi
    "speed_cap_max_rad": 0.06,   # hız tavanı düzeltmesinin tek başına üst sınırı (rad)
    "p3_speed_margin_kt": 150.0, # v_max(3) = yaklaşma hedefi + bu (kt)
    "p4_margin_hi_kt": 215.0,    # v_max(4) yüksek AGL'de hedef + bu (kt)
    "p4_margin_lo_kt": 170.0,    # v_max(4) alçak AGL'de hedef + bu (kt)
    "p4_agl_hi_ft": 8000.0,      # faz 4 hız tavanı harman üst AGL (ft)
    "p4_agl_lo_ft": 1500.0,      # faz 4 hız tavanı harman alt AGL (ft)
    "p5_speed_margin_kt": 20.0,  # v_max(5) = yaklaşma hedefi + bu (kt)
    "sb_margin_kt": 0.0,         # speedbrake eşiği = max(v_max + bu, sb_off)
    "sb_off_kt": 160.0,          # bu hızın altında speedbrake KAPALI (kt)
    "flare_hold_margin_kt": 100.0,  # hold-off: vc > temas hedefi + bu (kt)
    "flare_hold_sink_fps": 0.5,  # hold-off batış hedefi (ft/s ~ 0.15 m/s)
    "flare_td_sink_fps": 2.0,    # temas batış hedefi (ft/s; AGL zamanlı profilin alt ucu)
    "flare_sched_agl_ft": 90.0,  # batış profili üst AGL (ft; 0 = kapalı → sabit flare_sink_fps)
    "flare_sched_agl_lo_ft": 30.0,  # batış profili alt AGL (ft)
    "flare_hold_agl_ft": 0.0,    # hold-off üst AGL (ft; 0 = sınırsız — eski davranış)
    "p5_flat_agl_hi_ft": 1100.0,  # faz 5 yaklaşma sığlaştırma üst AGL (ft)
    "p5_flat_agl_lo_ft": 80.0,   # faz 5 yaklaşma sığlaştırma alt AGL (ft)
    "p5_flat_theta_min_rad": -0.03,  # AGL <= lo iken faz 5 pitch alt kırpımı (rad)
    "flare_theta_min_rad": -0.02,    # hold-off/flare pitch alt kırpımı (rad)
    "flare_theta_max_rad": 0.30,     # normal flare pitch üst kırpımı (rad)
    "flare_hold_theta_max_rad": 0.24,  # hold-off pitch üst kırpımı (rad; aşırı çekişi keser)
    "flare_hold_kp": 0.012,      # W12 flare/hold-off PI: rad per (ft/s) batış hatası
    "flare_hold_ki": 0.004,      # W12 flare/hold-off PI: rad per ((ft/s)·sn)
    "flare_engage_agl_ft": 200.0,  # W12 modda flare kapısı AGL (ft; taban 45)
    "flare_sink_fps": 7.0,         # W12 modda üst (AGL ≥ flare_sched_agl_ft) batış hedefi (ft/s)
    "low_speed_thr_kp": 0.03,      # W12 D3.2: faz-5 düşük hız itki desteği (gaz/kt açık; 0 = kapalı)
    "low_speed_thr_margin_kt": 20.0,  # W12 D3.2: itki desteği eşiği = yaklaşma hedefi + bu (kt)
    "gear_guard_agl_ft": 400.0,    # gear-up faz-5 batış koruması üst AGL (ft)
    "gear_guard_sink_fps": 12.0,   # gear-up faz-5 batış eşiği (ft/s)
    "gear_guard_kp": 0.02,         # rad per (ft/s) aşım — gear-up batış koruması
    "climb_speed_guard_kt": 0.0,   # W12.6: faz-1 düşük-itki tırmanış koruması eşiği (kt; 0 = kapalı)
    "climb_speed_guard_theta_max_rad": 0.05,  # W12.6: koruma devrede pitch üst sınırı (rad)
    "ground_rudder_kt": 0.0,       # W12.6: yerde bu hızın (kt) üstünde aerodinamik rudder (0 = kapalı)
    "xtk_bank_limit_rad": 0.20,    # W12.6: enine-iz düzeltme yatış tavanı (rad; 0.20 = eski _XTK_BANK_LIMIT)
    "gear_up_flare_td_sink_fps": 0.0,  # W12.7: göbek inişinde flare (ft/s; 0 = kapalı/eski davranış)
    "flare_thr_sink_kp": 0.0,      # W12.7: flare'da batış fazlasına gaz desteği (gaz/(ft/s); 0 = kapalı)
    # W12.9 motor arızası palyesi: ``state["engine_out"]`` etkinken batış
    # profilinin yerine geçer (``eo_flare_sink_fps`` 0 = kapalı/eski davranış).
    "eo_flare_sink_fps": 0.0,
    "eo_flare_sched_agl_ft": 70.0,
    "eo_flare_sched_agl_lo_ft": 15.0,
    "takeoff_vc_cap_kt": 0.0,      # W12.8: faz-0 havada hız tavanı (KCAS; 0 = kapalı/eski davranış)
    "takeoff_vc_cap_band_kt": 40.0,  # W12.8: tavan üstünde gazın tamdan sıfıra indiği bant (kt)
    "climb_speed_kt": 0.0,         # W12.8: faz-1 hız hedefi (KTAS; 0 = görev profili hedefi)
}
#: Faz → (pitch alt, pitch üst) kırpım anahtarları (W12 enerji modu).
_EG_PHASE_CLAMP_KEYS: dict[int, tuple[str, str]] = {
    3: ("p3_theta_min_rad", "p3_theta_max_rad"),
    4: ("p4_theta_min_rad", "p4_theta_max_rad"),
    5: ("p5_theta_min_rad", "p5_theta_max_rad"),
}


def _parse_energy_guidance(block: object) -> dict[str, float] | None:
    """``autopilot_def["energy_guidance"]`` bloğunu güvenli iç biçime çevirir.

    ``mode`` dizgesi (küçük/büyük harf duyarsız) "w12" değilse ya da blok
    sözlük değilse ``None`` → eski (bayt-eşit) yol. Geçerli modda
    ``_EG_DEFAULTS`` kopyası alınır; blokta sonlu sayısal (bool değil) değer
    taşıyan bilinen anahtarlar varsayılanı ezer, geçersiz alanlar sessizce
    atlanır (opsiyonel alan disiplini — koşum ``twin_fault``'a itilmez).
    """
    if not isinstance(block, dict):
        return None
    mode = block.get("mode")
    if not isinstance(mode, str) or mode.strip().lower() != "w12":
        return None
    parsed = dict(_EG_DEFAULTS)
    for key in _EG_DEFAULTS:
        raw = block.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        number = float(raw)
        if math.isfinite(number):
            parsed[key] = number
    return parsed


# --- W12 D3.3: çevrim yapısı kütüphanesi (``loop_structure``) -----------------
# Opsiyonel üst düzey ``autopilot_def["loop_structure"]`` bloğu; YOKKEN (ya da
# tamamen varsayılan değerlerdeyken) tüm yeni çevrimler kapalıdır ve ``step``
# önceki davranışla bayt-eşittir. Blok, aşağıdaki beş çevrim ailesinden birer
# seçim taşır; bilinmeyen/geçersiz değerler sessizce varsayılana düşer:
#
# * ``pitch_vertical``: ``"direct"`` (W12 doğrudan alt→pitch yasası) |
#   ``"cascade_vs"`` (dış alt→dikey hız hedefi, iç VS PI → pitch; hdot hedefi
#   alt hatasından oransal, faz-5'te AGL ile sınırlanan batış tavanı; kendi
#   integrali ``_integrals["vs_pitch"]``, kazanımlar ``fw_vs_*``).
# * ``pitch_rate``: ``"p"`` (mevcut oransal rate iç çevrimi) | ``"pi"``
#   (``fw_pitch_rate_ki`` ile koşullu anti-windup'lı rate PI — kalıcı rate/trim
#   hatasını nil'ler; ``_pid("pitch_rate")`` slotu, limit
#   ``_RATE_INTEGRAL_LIMIT``).
# * ``flare``: ``"sink_pi"`` (mevcut W12 batış PI'ı + AGL programı + hold-off) |
#   ``"sink_pi_hddot"`` (ek hddot = d(hdot)/dt sönümleme/önsezi iç çevrimi:
#   ``theta -= fw_flare_hddot_kp · hddot_lpf``; batışı hızla keserken çekişi
#   yumuşatır, rüzgâr kaymasında batış artışına erken burun kaldırır).
# * ``speed``: ``"pi"`` (mevcut hız PI'ı) | ``"pi_accel"`` (faz 4-5'te
#   ``-fw_throttle_accel_ff · vt_dot`` ivme ileri beslemesi; yavaşlamayı gazla
#   önceden karşılar).
# * ``low_alt_guard``: ``False`` | ``True`` (faz 4-5'te AGL <
#   ``fw_sink_guard_agl_ft`` ve batış > ``fw_sink_guard_sink_fps`` iken
#   ``fw_sink_guard_kp`` ile pitch-up koruması; 150 ft'te 6 m/s batış
#   go-around eşiğine yaklaşmadan sınırlar).
_LOOP_KEY: str = "loop_structure"
_LOOP_DEFAULTS: dict[str, object] = {
    "pitch_vertical": "direct",
    "pitch_rate": "p",
    "flare": "sink_pi",
    "speed": "pi",
    "low_alt_guard": False,
}
_LOOP_CHOICES: dict[str, tuple[str, ...]] = {
    "pitch_vertical": ("direct", "cascade_vs"),
    "pitch_rate": ("p", "pi"),
    "flare": ("sink_pi", "sink_pi_hddot"),
    "speed": ("pi", "pi_accel"),
}
#: Çevrim kütüphanesi kazanımlarının başlangıç/varış noktası değerleri
#: (``gains`` sözlüğünde ``fw_*`` anahtarlarıyla taşınır; sentez yapı adaylarını
#: bu değerlerle koşar ve koordinat inişinde arar).
_LOOP_PARAM_DEFAULTS: dict[str, float] = {
    "fw_vs_alt_kp": 0.05,
    "fw_vs_kp": 0.008,
    "fw_vs_ki": 0.0005,
    "fw_vs_hdot_max_fps": 80.0,
    "fw_vs_low_agl_fps": 12.0,
    "fw_vs_blend_agl_ft": 2500.0,
    "fw_pitch_rate_ki": 0.06,
    "fw_flare_hddot_kp": 0.0012,
    "fw_throttle_accel_ff": 0.02,
    "fw_sink_guard_kp": 0.02,
    "fw_sink_guard_agl_ft": 400.0,
    "fw_sink_guard_sink_fps": 12.0,
}


def _parse_loop_structure(block: object) -> dict[str, object]:
    """``autopilot_def["loop_structure"]`` bloğunu güvenli iç biçime çevirir.

    Blok sözlük değilse ya da boş/yalnız varsayılan değerler içeriyorsa bile
    sözlük döner; geçersiz seçim (bilinmeyen dizge, bool olmayan bayrak)
    sessizce varsayılana düşer (opsiyonel alan disiplini — koşum
    ``twin_fault``'a itilmez). Blok yokken/``None`` iken tüm değerler
    varsayılandır → ``step`` bayt-eşit eski yoldadır.
    """
    parsed: dict[str, object] = dict(_LOOP_DEFAULTS)
    if not isinstance(block, dict):
        return parsed
    for key, choices in _LOOP_CHOICES.items():
        raw = block.get(key)
        if isinstance(raw, str):
            value = raw.strip().lower()
            if value in choices:
                parsed[key] = value
    raw_guard = block.get("low_alt_guard")
    if isinstance(raw_guard, bool):
        parsed["low_alt_guard"] = raw_guard
    return parsed


def _wrap_pi(angle: float) -> float:
    """Açıyı [-pi, pi] aralığına sarar (rota farkları için)."""
    while angle > math.pi:
        angle -= 2.0 * math.pi
    while angle < -math.pi:
        angle += 2.0 * math.pi
    return angle


def _check_scalar(value: object, name: str, lo: float, hi: float) -> float:
    """Sayısal skaleri doğrular; bool/künye dışı tür TypeError, aralık ValueError.

    Args:
        value: Doğrulanacak değer.
        name: Hata mesajlarında kullanılacak alan adı.
        lo: Alt sınır (dahil).
        hi: Üst sınır (dahil).

    Returns:
        float: Doğrulanmış float değer.

    Raises:
        TypeError: Değer bool ya da sayısal değilse.
        ValueError: Değer sonlu değilse ya da [lo, hi] dışındaysa.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} sayısal olmalı (int/float); gelen: {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} sonlu (finite) bir sayı olmalı; gelen: {number!r}")
    if number < lo or number > hi:
        raise ValueError(f"{name} [{lo}, {hi}] aralığında olmalı; gelen: {number!r}")
    return number


def _validate_gains(gains: dict[str, float]) -> None:
    """Kazanç sözlüğünü doğrular: anahtarlar dizge, değerler sayısal (bool hariç).

    Şema ``gains``'i serbest alanlı ``object`` olarak tanımlar; ikiz veri
    modeli değerleri ``float`` varsayar (plan.md §14.1 A5: ikiz kazançları).

    Raises:
        TypeError: ``gains`` sözlük değilse ya da anahtar/değer türü uymazsa.
    """
    if not isinstance(gains, dict):
        raise TypeError(f"gains sözlük olmalı (şema type: object); gelen: {type(gains).__name__}")
    for key, value in gains.items():
        if not isinstance(key, str):
            raise TypeError(f"gains anahtarı dizge olmalı; gelen: {key!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"gains[{key!r}] sayısal olmalı (int/float); gelen: {value!r}")


def _validate_blocks(blocks: list[str]) -> None:
    """Yapı blok listesinin türünü doğrular (liste, boş olmayan dizge öğeler).

    plan.md §2 karar 12: otopilot evrimi kazanç + yapı (kontrol bloğu
    ekleme/çıkarma); blok listesi bu evrimin sözleşmedeki taşıyıcısıdır.
    Boş liste, ``structure`` belirtilmemiş varsayılan durum olarak geçerlidir;
    ``minItems: 1`` kısıtı yalnızca ``from_definition`` içinde, sözleşmede
    ``structure`` alanı gerçekten verildiğinde zorlanır.

    Raises:
        TypeError: ``blocks`` liste değilse ya da bir öğe boş olmayan dizge
            değilse.
    """
    if not isinstance(blocks, list):
        raise TypeError(f"structure.blocks liste olmalı; gelen: {type(blocks).__name__}")
    for block in blocks:
        if not isinstance(block, str) or not block:
            raise TypeError(f"yapı blok adı boş olmayan dizge olmalı; gelen: {block!r}")


_KNOWN_DEFINITION_KEYS: frozenset[str] = frozenset(
    {"name", "generation", "family", "source", "gains", "structure"}
)
#: ``from_definition``'ın tanıdığı üst düzey sözleşme alanları; bunların
#: dışındakiler ``_extra`` içinde kayıpsız saklanır (v1.1 alanları).


def _phase_tuple(value: object, name: str, lo: float, hi: float) -> tuple[float, ...]:
    """6 fazlı hedef dizisini doğrular ve float demetine çevirir (W10).

    Raises:
        TypeError: Dizi/liste değilse ya da öğe bool/sayısal değilse.
        ValueError: Uzunluk ``PHASE_COUNT`` değilse ya da öğe sonlu değil /
            aralık dışıysa.
    """
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} dizi/liste olmalı; gelen: {type(value).__name__}")
    if len(value) != PHASE_COUNT:
        raise ValueError(
            f"{name} {PHASE_COUNT} faz içermeli; gelen uzunluk: {len(value)}"
        )
    out: list[float] = []
    for index, item in enumerate(value):
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise TypeError(f"{name}[{index}] sayısal olmalı; gelen: {item!r}")
        number = float(item)
        if not math.isfinite(number):
            raise ValueError(f"{name}[{index}] sonlu olmalı; gelen: {item!r}")
        if number < lo or number > hi:
            raise ValueError(f"{name}[{index}] [{lo}, {hi}] dışında: {number!r}")
        out.append(number)
    return tuple(out)


@dataclass(slots=True)
class PX4Twin:
    """Otopilot adayı: PX4 ikizinin kazanç seti + kontrol yapısı durumu.

    Alan adları ``contracts/autopilot_def.schema.json`` v1.0.0 ile birebir
    eşleşir; şemadaki iç içe ``structure.blocks`` düz ``structure_blocks``
    listesine açılır. Kazanç ve yapı evrilir (plan.md §2 karar 12), bu
    yüzden iki alan da değişebilir (non-frozen) ve varsayılanı boştur.

    ``step`` gerçek kontrol yasasını çalıştırır: faz bazlı irtifa/hız
    referans profili (``set_targets`` ile override edilebilir) → pitch/roll
    tutum PID'leri → filtreli rate tahmini üzerinden rate PID'leri → 6
    sürülebilir kanala normalize komut. Komutlar slew limiter + doygunluk
    geçirir; integral/durum ``reset()`` ile sıfırlanır.

    Attributes:
        name: Aday kimliği; yarış havuzu içinde benzersiz (şema minLength 1).
        generation: Adayın üretildiği evrim nesli (şema minimum 0).
        family: Kontrolcü ailesi; ikiz/parametre adayları ``px4_param``.
        source: Kaynak: ``twin`` / ``px4`` / ``candidate``.
        gains: Kazanç seti; anahtarlar ``DEFAULT_GAINS`` dağarcığını takip
            eder, eksik anahtar Gen-0 varsayılanına düşer.
        structure_blocks: Sıralı kontrol blok adları (ör. position_ctrl).

    Raises:
        TypeError: Alan türleri şemaya uymazsa.
        ValueError: Şema aralık/enum kısıtları ihlal edilirse.
    """

    name: str
    generation: int
    family: str
    source: str
    gains: dict[str, float] = field(default_factory=dict)
    structure_blocks: list[str] = field(default_factory=list)

    # --- dahili koşum durumu (slottan alanlar; şema verisi değildir) ---
    _extra: dict[str, object] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    #: ``from_definition`` sırasında görülen bilinmeyen ÜST DÜZEY alanlar
    #: (ör. autopilot_def v1.1 ``gain_schedule``/``limits``/``fcs_blocks``/
    #: ``architecture``); ``to_definition`` bunları geri yazar — kayıpsız tur.
    _phase_alt_ft: tuple[float, ...] = field(
        default=_ALT_TARGETS_FT, init=False, repr=False, compare=False
    )
    _phase_spd_kt: tuple[float, ...] = field(
        default=_SPD_TARGETS_KT, init=False, repr=False, compare=False
    )
    _integrals: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _prev_errors: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _rate_est: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _prev_att: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _prev_cmds: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _override: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _last_cmds: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _psi_ref: float | None = field(default=None, init=False, repr=False, compare=False)
    _prev_t: float | None = field(default=None, init=False, repr=False, compare=False)
    _was_airborne: bool = field(default=False, init=False, repr=False, compare=False)
    _agl_max: float = field(default=0.0, init=False, repr=False, compare=False)
    _was_on_ground: bool = field(default=False, init=False, repr=False, compare=False)
    _filters: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _theta_slew: float | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _cross_prev: float | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _cross_prev_t: float | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _cross_rate: float = field(default=0.0, init=False, repr=False, compare=False)
    _vc_ref: float | None = field(default=None, init=False, repr=False, compare=False)
    #: Yaklaşma-hız referansının sürüklenmiş değeri (fps); yalnız faz 4-5'te
    #: doludur (bkz. ``_approach_speed_ref``). Soğuk başlangıçta ölçülen
    #: hızdan başlar — faz sınırında adım sıçraması üretmez. Gaz PI'ı ve
    #: speedbrake kıskacının hız hedefini besler (W9-B4).
    _noise_ema: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    #: Kanal başına jitter skoru (EMA |ikinci fark|, rad) — gürültü tanılayıcı
    #: (bkz. ``_update_rate_estimate``, ``_NOISE_D2_*``).
    _att_filt: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    #: Kanal başına kontrol amaçlı tutum açısı: temiz uçuşta ham açıya
    #: BİREBİR eşit; gürültü modunda adaptif ön-süzgeçli açı (farkı alınıp
    #: rate tahminine ve tutum hatalarına girer).
    _prev_diff: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    #: Önceki adımın ham açı farkları (sarmalanmış; ikinci fark için).
    _prev_dt: float | None = field(default=None, init=False, repr=False, compare=False)
    #: Önceki adımın gerçek süresi (sn; değişken dt'de ikinci farkı ölçekler).
    _gsched: dict[str, object] | None = field(
        default=None, init=False, repr=False, compare=False
    )
    #: ``from_definition`` içinde ``_extra["gain_schedule"]``'dan çözülen
    #: çizelge (``_parse_gain_schedule``); yoksa ``None`` → eski yol.
    _eg: dict[str, float] | None = field(
        default=None, init=False, repr=False, compare=False
    )
    #: ``_extra["energy_guidance"]`` (mode "w12") çözümü
    #: (``_parse_energy_guidance``); yoksa ``None`` → eski yol (bayt-eşit).
    _loop: dict[str, object] = field(
        default_factory=lambda: dict(_LOOP_DEFAULTS), init=False, repr=False, compare=False
    )
    #: ``_extra["loop_structure"]`` çözümü (``_parse_loop_structure``);
    #: blok yoksa tüm çevrimler varsayılan (eski davranış bayt-eşit).
    _flare_twin: bool = field(default=False, init=False, repr=False, compare=False)
    #: ``_extra["flare_authority"] == "twin"`` ise True: ikiz flare yasası
    #: (W12 D2) faz 5 alçak irtifada devrede; değilse eski yol.
    _vt_prev: float | None = field(default=None, init=False, repr=False, compare=False)
    _vt_prev_t: float | None = field(default=None, init=False, repr=False, compare=False)
    _vt_rate: float = field(default=0.0, init=False, repr=False, compare=False)
    #: TECS enerji hızı için filtreli gerçek hava hızı türevi (fps/sn).
    _flare_latched: bool = field(default=False, init=False, repr=False, compare=False)
    _flare_used: bool = field(default=False, init=False, repr=False, compare=False)
    _flare_int: float = field(default=0.0, init=False, repr=False, compare=False)
    _flare_theta_ff: float = field(default=0.0, init=False, repr=False, compare=False)
    _flare_err_pos: float = field(default=0.0, init=False, repr=False, compare=False)
    _gear_flare_on: bool = field(default=False, init=False, repr=False, compare=False)
    _engine_out: bool = field(default=False, init=False, repr=False, compare=False)
    #: W12.7: flare PI batış hatası pozitif kısmı (ft/s) — gaz desteği için.
    #: ``_gear_flare_on``: göbek inişi flare'ı bu adımda etkin (hız freni
    #: açık kalır — CLsb kaldırma desteği kesilince göbek uçağı son anda
    #: düşüp sert iniş üretiyordu).
    #: Ikiz flare kapısı latch'i, tek-atımlık yumuşak yol bayrağı ve
    #: batış hatası integrali (taban otopilot flare_on/_flare_used/flare_int).
    #: ``_flare_theta_ff`` W12.7 göbek inişi flare'ında latch anındaki trim
    #: pitch referansıdır (göbek konfigürasyonunda trim açısı normal inişten
    #: çok daha negatif; PI çıkışı bunun üzerine binmek zorundadır).

    def __post_init__(self) -> None:
        """Şemanın temel kısıtlarını doğrular ve koşum durumunu sıfırlar.

        ``structure_blocks`` için boş liste geçerlidir (varsayılan durum);
        ``minItems: 1`` yalnızca sözleşmede ``structure`` verildiğinde
        zorlanır (bkz. ``from_definition``).
        """
        if not isinstance(self.name, str):
            raise TypeError(f"name dizge olmalı; gelen: {type(self.name).__name__}")
        if not self.name.strip():
            raise ValueError(f"name boş olamaz (şema minLength: 1); gelen: {self.name!r}")
        if isinstance(self.generation, bool) or not isinstance(self.generation, int):
            raise TypeError(
                f"generation tamsayı olmalı; gelen: {type(self.generation).__name__}"
            )
        if self.generation < 0:
            raise ValueError(
                f"generation 0'dan küçük olamaz (şema minimum: 0); gelen: {self.generation}"
            )
        if self.family not in _FAMILY_VALUES:
            raise ValueError(
                f"family şema dağarcığında değil: {self.family!r} "
                f"(izinli: {sorted(_FAMILY_VALUES)})"
            )
        if self.source not in _SOURCE_VALUES:
            raise ValueError(
                f"source şema dağarcığında değil: {self.source!r} "
                f"(izinli: {sorted(_SOURCE_VALUES)})"
            )
        _validate_gains(self.gains)
        _validate_blocks(self.structure_blocks)
        # Tür değişmezi: kazançlar her yoldan float olarak saklanır; int gibi
        # sayısal girdiler tek noktada zorlanır (bool yukarıda zaten reddedildi).
        self.gains = {key: float(value) for key, value in self.gains.items()}
        self.reset()

    @classmethod
    def from_definition(
        cls,
        definition: dict,
        *,
        phase_targets: tuple[tuple[float, ...], tuple[float, ...]] | None = None,
    ) -> PX4Twin:
        """``autopilot_def`` sözleşme sözlüğünden ikiz kurar (plan.md §14.3-3).

        Zorunlu alanlar (``name``, ``generation``, ``family``, ``source``)
        eksikse ``KeyError`` yakalanıp kurulum ipuçlu Türkçe ``ValueError``
        olarak raporlanır. Opsiyonel ``gains`` değerleri ``float``'a
        zorlanır; ``structure`` verilmişse ``blocks`` zorunludur ve şema
        kısıtları (dizge öğeler, ``minItems: 1``) denetlenir. Şema
        ``additionalProperties`` kısıtı içermediğinden bilinmeyen ÜST DÜZEY
        alanlar (ör. v1.1 ``gain_schedule``/``limits``/``fcs_blocks``/
        ``architecture``) ``_extra`` sözlüğünde saklanır ve ``to_definition``
        ile geri yazılır (W10 kayıpsız tur; ileriye dönük uyumluluk).

        W12 D2: opsiyonel v1.1 alanları ``_extra`` içinde kayıpsız taşınır ve
        ikisi davranışı etkiler: ``gain_schedule`` (TECS + LQR nokta çizelgesi;
        ``_parse_gain_schedule`` → ``_gsched``) faz ≥ 4 havada TECS yasasını
        devreye alır; ``flare_authority == "twin"`` bayrağı ikiz flare yasasını
        (``_flare_law``) açar. İkisi de yokken ``step`` bayt-eşit eski yoldur.

        ``phase_targets`` (W10, opsiyonel): senaryo/profil faz hedefleri
        ``(altitude_ft_tuple, speed_kt_tuple)`` — 6 fazlı; verilmezse
        ``FULL_MISSION`` sabitleri kullanılır. Yaklaşma hedefi tek kuraldır
        (W12 S2): ``fw_approach_speed_kt`` + (profil faz-4 hızı − 180),
        ``_approach_speed_floor_kt`` tabanı ve [90, 200] kt kıskacıyla;
        varsayılan profilde sonuç 150 kt'tir.

        Args:
            definition: Şemaya uygun (veya alt kümesinde zorunlu alanları
                taşıyan) sözleşme sözlüğü.
            phase_targets: Opsiyonel ``(alt_ft_demeti, spd_kt_demeti)`` faz
                profili; bkz. ``set_phase_targets``.

        Returns:
            PX4Twin: Doğrulanmış ikiz kaydı.

        Raises:
            ValueError: Zorunlu alan eksik ya da bir değer/şema kısıtı
                ihlal edilirse (enum, min 0, minItems, geçersiz faz hedefi).
            TypeError: ``definition`` sözlük değilse ya da alan türleri
                uymazsa.
        """
        if not isinstance(definition, dict):
            raise TypeError(
                f"autopilot_def tanımı sözlük olmalı; gelen: {type(definition).__name__}"
            )
        try:
            name = definition["name"]
            generation = definition["generation"]
            family = definition["family"]
            source = definition["source"]
        except KeyError as exc:
            missing = exc.args[0]
            raise ValueError(
                f"autopilot_def sözleşmesinde zorunlu alan eksik: {missing!r} "
                "(contracts/autopilot_def.schema.json — name, generation, family, source)"
            ) from exc
        gains_raw: dict[str, float] = definition.get("gains", {})
        _validate_gains(gains_raw)
        blocks: list[str] = []
        structure = definition.get("structure")
        if structure is not None:
            if not isinstance(structure, dict):
                raise TypeError(f"structure sözlük olmalı; gelen: {type(structure).__name__}")
            if "blocks" not in structure:
                raise ValueError("structure içinde blocks alanı zorunlu (şema required)")
            blocks = structure["blocks"]
            _validate_blocks(blocks)
            if not blocks:
                raise ValueError("structure.blocks boş olamaz (şema minItems: 1)")
        extra = {
            key: copy.deepcopy(value)
            for key, value in definition.items()
            if key not in _KNOWN_DEFINITION_KEYS
        }
        twin = cls(
            name=name,
            generation=generation,
            family=family,
            source=source,
            gains=gains_raw,
            structure_blocks=blocks,
        )
        twin._extra = extra
        # W12 D2: opsiyonel gain_schedule (TECS + LQR) ve flare yetkisi bayrağı.
        # Geçersiz gain_schedule sessizce None'a düşer (eski yol bayt-eşit);
        # flare_authority yalnız tam "twin" dizgesiyle devreye girer.
        twin._gsched = _parse_gain_schedule(extra.get("gain_schedule"))
        twin._eg = _parse_energy_guidance(extra.get(_EG_KEY))
        twin._loop = _parse_loop_structure(extra.get(_LOOP_KEY))
        raw_authority = extra.get(_FLARE_AUTHORITY_KEY)
        twin._flare_twin = (
            isinstance(raw_authority, str)
            and raw_authority.strip().lower() == "twin"
        )
        if phase_targets is not None:
            twin.set_phase_targets(*phase_targets)
        return twin

    def to_definition(self) -> dict:
        """Sözleşme sözlüğüne çevirir; ``from_definition`` ile gidiş-dönüş birebirdir.

        ``gains`` her zaman yazılır (boş sözlük şemaya uygundur);
        ``structure`` ise yalnızca bloklar doluyken yazılır, çünkü şema
        ``blocks`` için ``minItems: 1`` ister — boş listede alan çıkarılarak
        şema geçerliliği korunur. ``from_definition``'da görülen bilinmeyen
        üst düzey alanlar (``_extra``) derin kopyayla geri yazılır: W10
        kayıpsız tur (v1.1 şema alanları kaybolmaz).
        """
        payload: dict = {
            "name": self.name,
            "generation": self.generation,
            "family": self.family,
            "source": self.source,
            "gains": dict(self.gains),
        }
        if self.structure_blocks:
            payload["structure"] = {"blocks": list(self.structure_blocks)}
        for key, value in self._extra.items():
            payload[key] = copy.deepcopy(value)
        return payload

    def set_phase_targets(
        self,
        altitude_ft: object = None,
        speed_kt: object = None,
    ) -> None:
        """Opsiyonel profil faz hedeflerini bağlar (W10; 6 fazlı; W12 S2).

        ``None`` verilen eksen varsayılan ``_ALT_TARGETS_FT``/``_SPD_TARGETS_KT``
        (FULL_MISSION) kalır. Doğrulama W10'daki gibidir (6 faz; tip/aralık).
        Profilin yaklaşma hızı faz 4 (YAKLASMA) hücresinde saklanır; faz 4 ve 5
        aynı yaklaşma hedefini paylaşır (W12 S2 tek kural):
        ``fw_approach_speed_kt`` + (profil faz-4 hızı − 180), alt güvenlik
        tabanı (varsayılan 140 kt; stall bilgisi varsa max(1.30 × Vs, 90)) ve
        fiziksel kıskaç [_VC_REF_MIN_KT, _VC_REF_MAX_KT] = [90, 200] kt.
        Profil hedefleri diğer fazların (0-3, 5 hız/irtifa) yasalarında aynen
        kullanılır (ör. faz-5 gaz eşiği ``_phase_spd_kt[5]``).

        Args:
            altitude_ft: 6 uzunlukta irtifa hedefi dizisi (ft, MSL; ≥ 0) ya da
                ``None`` (varsayılan).
            speed_kt: 6 uzunlukta hız hedefi dizisi (kt; > 0) ya da ``None``
                (varsayılan).

        Raises:
            TypeError: Diziler dizi/liste değilse ya da öğeler sayısal değilse.
            ValueError: Uzunluk 6 değilse, değer sonlu değilse ya da aralık
                dışındaysa (irtifa < 0, hız ≤ 0, değerler 1e6 üstü).
        """
        self._phase_alt_ft = (
            _ALT_TARGETS_FT if altitude_ft is None else _phase_tuple(altitude_ft, "altitude_ft", 0.0, 1e6)
        )
        self._phase_spd_kt = (
            _SPD_TARGETS_KT if speed_kt is None else _phase_tuple(speed_kt, "speed_kt", 1e-6, 1e6)
        )
        # Hedef değişince rampalı yaklaşma-hız referansı ölçülen hızdan
        # yeniden başlasın (adım sıçraması yok).
        self._vc_ref = None

    def reset(self) -> None:
        """Dahili koşum durumunu sıfırlar (integral, önceki komut, rate tahmini).

        Yeni bir bölüm/koşum öncesi çağrılır; sözleşme alanlarına
        (``name``/``gains``/...) dokunmaz. İlk adımda türev KEYFI olmaması
        için rate tahmini ve önceki hata belleği boşaltılır; komut slew
        zinciri 0.0'dan yeniden başlar.
        """
        self._integrals.clear()
        self._prev_errors.clear()
        self._rate_est.clear()
        self._prev_att.clear()
        self._prev_cmds.clear()
        self._last_cmds.clear()
        self._psi_ref = None
        self._prev_t = None
        self._was_airborne = False
        self._agl_max = 0.0
        self._was_on_ground = False
        self._filters.clear()
        self._theta_slew = None
        self._cross_prev = None
        self._cross_prev_t = None
        self._cross_rate = 0.0
        self._vc_ref = None
        self._noise_ema.clear()
        self._att_filt.clear()
        self._prev_diff.clear()
        self._prev_dt = None
        self._vt_prev = None
        self._vt_prev_t = None
        self._vt_rate = 0.0
        self._flare_latched = False
        self._flare_used = False
        self._flare_int = 0.0
        self._flare_theta_ff = 0.0
        self._flare_err_pos = 0.0
        self._engine_out = False
        self._gear_flare_on = False

    def set_targets(
        self,
        altitude_ft: float | None = None,
        speed_fps: float | None = None,
        roll_rad: float | None = None,
        pitch_rad: float | None = None,
        heading_rad: float | None = None,
    ) -> None:
        """Faz profilini ve/veya tutum hedeflerini override eder (opsiyonel katman).

        A4'ün mevcut çağrısında hedefler faz profilinden gelir; bu metot
        ilerideki bağlantı (A6 köprüsü, sentetik doğrulama, manuel mod) için
        esneklik sağlar. Verilen değer override olarak saklanır; ``None``
        geçilen hedef VARSAYILANA döner (faz profili / rota tutuşu).

        Args:
            altitude_ft: Mutlak irtifa hedefi (ft, MSL) veya None.
            speed_fps: Gerçek hava hızı hedefi (fps) veya None.
            roll_rad: Doğrudan yatış tutum hedefi (rad) veya None; verilirse
                rota-bazlı bank yönetimi devre dışı kalır.
            pitch_rad: Doğrudan pitch tutum hedefi (rad) veya None; verilirse
                irtifa-hız guidance'ı devre dışı kalır.
            heading_rad: Rota referansı (rad); None ise ilk adımdaki psi
                yakalanır (pist uzantısı).

        Raises:
            TypeError: Değer sayısal değilse.
            ValueError: Değer sonlu değilse ya da fiziksel aralık dışındaysa.
        """
        if altitude_ft is None:
            self._override.pop("alt_ft", None)
        else:
            self._override["alt_ft"] = _check_scalar(altitude_ft, "altitude_ft", 0.0, 60000.0)
        if speed_fps is None:
            self._override.pop("spd_fps", None)
        else:
            self._override["spd_fps"] = _check_scalar(speed_fps, "speed_fps", 50.0, 1500.0)
        if roll_rad is None:
            self._override.pop("roll_rad", None)
        else:
            self._override["roll_rad"] = _check_scalar(roll_rad, "roll_rad", -0.5, 0.5)
        if pitch_rad is None:
            self._override.pop("pitch_rad", None)
        else:
            self._override["pitch_rad"] = _check_scalar(pitch_rad, "pitch_rad", -0.5, 0.6)
        if heading_rad is None:
            self._override.pop("heading_rad", None)
        else:
            value = _check_scalar(heading_rad, "heading_rad", -4.0 * math.pi, 4.0 * math.pi)
            self._override["heading_rad"] = _wrap_pi(value)

    @property
    def last_commands(self) -> dict[str, float]:
        """Son ``step`` çağrısının ürettiği komutların kopyasını döndürür."""
        return dict(self._last_cmds)

    @property
    def approach_speed_ref_kt(self) -> float | None:
        """Son yaklaşma-hız referansı (kt); yaklaşma/flare dışında ``None``.

        Doğrulama R/S vakalarının rampa/bant kanıtı için okunur; koşum
        durumunu değiştirmez (salt-okunur gözlem penceresi).
        """
        return None if self._vc_ref is None else self._vc_ref / KT2FPS

    def _gain(self, key: str) -> float:
        """Kazanç okur: ``self.gains`` öncelikli, yoksa Gen-0 varsayılanı."""
        value = self.gains.get(key)
        return DEFAULT_GAINS[key] if value is None else float(value)

    def _optional_gain(self, key: str, default: float) -> float:
        """Çevrim kütüphanesi kazancını okur; yoksa/geçersizse ``default``.

        ``DEFAULT_GAINS`` dağarcığında olmayan yeni ``fw_*`` anahtarları
        (``loop_structure`` çevrimleri) için güvenli okuma: tanımda yoksa
        varsayılan; bool/NaN sonsuz değilse varsayılan (asla yükseltmez).
        """
        value = self.gains.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return float(default)
        number = float(value)
        return number if math.isfinite(number) else float(default)

    def _pid(
        self,
        key: str,
        setpoint: float,
        measured: float,
        kp: float,
        ki: float,
        dt: float,
        integral_limit: float,
        freeze_integral: bool = False,
    ) -> float:
        """Tek PID eksenini çalıştırır ve durumunu slotta saklar.

        İlk adımda önceki hata güncel hatadan başlatılır (türev darbesi yok).
        Türev kazancı bilinçli 0: sönüm, ölçülen rate üzerinden iç P döngüsü
        tarafından sağlanır (hata-türevi D, 100 Hz gürültüyü büyütür).

        ``freeze_integral=True`` iken integral BİRİKTİRİLMEZ ama mevcut değer
        komutta kullanılmaya devam eder (koşullu entegrasyon anti-windup):
        doymuş komut ya da yer tutuşu sırasında integral şişmez; hata ters
        dönünce birikim çözülür. ``ki=0`` eksenlerde bayrak etkilidir.
        """
        if freeze_integral:
            error = setpoint - measured
            self._prev_errors[key] = error
            integral = self._integrals.get(key, 0.0)
            return kp * error + ki * integral
        u, error, integral = pid_step(
            setpoint,
            measured,
            self._prev_errors.get(key, setpoint - measured),
            self._integrals.get(key, 0.0),
            kp,
            ki,
            0.0,
            dt,
            integral_limit,
        )
        self._prev_errors[key] = error
        self._integrals[key] = integral
        return u

    def _reset_rate_memory(self, phi: float, theta: float, psi: float, t: float) -> None:
        """Rate tahmini ve gürültü süzgeci belleğini sıfırdan başlatır.

        İlk adım ve zaman sıçraması (t geriye gider ya da 0.5 sn'yi aşar)
        ortak yolu: tahmin 0.0, önceki tutum ham açı, ön-süzgeç ham açıya
        eşit, jitter EMA'sı 0, önceki fark yok.
        """
        self._rate_est = {"p": 0.0, "q": 0.0, "r": 0.0}
        self._prev_att = {"phi": phi, "theta": theta, "psi": psi}
        self._att_filt = {"phi": phi, "theta": theta, "psi": psi}
        self._prev_diff = {}
        self._noise_ema = {"phi": 0.0, "theta": 0.0, "psi": 0.0}
        self._prev_dt = None
        self._prev_t = t

    def _read_gyro(self, state: dict, phi: float, theta: float) -> dict[str, float] | None:
        """Opsiyonel jiroskop (``gyro_p/q/r``, rad/s) → tutum açılarının değişim hızları.

        Gövde hızları süzülmüş tutumla Euler hızlarına çevrilir; dönüş kanal adları
        ``p``/``q``/``r`` = phi/theta/psi hızıdır (``_rate_est`` ile aynı anlam).
        Anahtar yoksa ya da değer sonlu sayı değilse ``None``: rate'ler eskisi gibi
        açı farkından türetilir (``cross_m`` gibi asla yükseltmez).
        """
        rates: list[float] = []
        for key in ("gyro_p", "gyro_q", "gyro_r"):
            raw = state.get(key)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                return None
            if not math.isfinite(raw):
                return None
            rates.append(float(raw))
        p, q, r = rates
        roll = self._att_filt.get("phi", phi)
        pitch = self._att_filt.get("theta", theta)
        # Dik tutumda (|theta| → 90°) Euler hızları tanımsızdır; cos tabanı sınırlar.
        cos_pitch = max(_GYRO_MIN_COS_PITCH, math.cos(pitch))
        yaw_rate = q * math.sin(roll) + r * math.cos(roll)
        return {
            "p": p + math.sin(pitch) / cos_pitch * yaw_rate,
            "q": q * math.cos(roll) - r * math.sin(roll),
            "r": yaw_rate / cos_pitch,
        }

    def _update_rate_estimate(
        self,
        phi: float,
        theta: float,
        psi: float,
        t: float,
        gyro: dict[str, float] | None = None,
    ) -> None:
        """Tutum açılarının filtreli sonlu farkıyla gövde hızlarını tahmin eder.

        Durum sözlüğünde p/q/r gelmediği için rate'ler türetilir; geçen gerçek
        süre ``state["t"]`` farkından okunur (A4'ün 100 Hz çağrıları 120 Hz
        fizikte düzensiz aralıklıdır ve ``dt`` sabit geçilir — bölen olarak
        geçirilen ``dt`` değil, gerçek geçen süre kullanılır). Ham fark 1.
        derece alçak geçirenden geçirilir (``_RATE_FILTER_TAU``); ilk adımda
        ve zaman sıçramasında (t geriye gider ya da 0.5 sn'yi aşar) tahmin
        0.0'dan yeniden başlar. psi sarmalaması kısa yol farkıyla çözülür.

        Gürültü-farkındalıklı ön-süzgeç (W9-B4): ham açıların ikinci farkı
        (jitter) kanal başına EMA ile izlenir (``_NOISE_D2_TAU``). Skor
        ``_NOISE_D2_MIN`` altındaysa ağırlık w=0'dır ve yol BAYT-BAYT
        eskisidir (temiz uçuş: ön-süzgeç yok, ``_att_filt`` = ham açı).
        Gürültüde w∈(0,1] ölçekli 1. derece ön-süzgeç HAM AÇIYA uygulanır
        (zaman sabiti ``w·_RATE_NOISE_TAU``), fark ön-süzgeçli açıdan alınır
        ve mevcut ``_RATE_FILTER_TAU`` LPF'sine girer: q_raw gürültüsü
        √2·σ/dt ≈ 1.7 rad/s yerine σ/(tau+dt) ≈ 0.04 rad/s mertebesine
        iner (∼100×). ``_att_filt`` temiz yolda ham açıya birebir eşittir;
        ``step`` tutum hatalarında bu kanalı kullanır (gürültüde theta
        ölçüm gürültüsü de süzülür, temizde bit-eşit).

        W12.12: ön-süzgeç gürültüde ``w·0,35 sn`` gecikme ekliyordu; palyede
        burun ±10° salınıyor, onayda düşen 63 uçuşun 51'i ``sensor_noise``
        çıkıyordu. ``gyro`` verilmişse gürültülü kanalda açı jiroskopla
        öngörülüp ölçümle yavaşça düzeltilir (tamamlayıcı süzgeç, gecikmesiz)
        ve rate doğrudan jiroskoptan okunur. Temiz yol değişmez.
        """
        prev_t = self._prev_t
        if prev_t is None or not self._prev_att:
            self._reset_rate_memory(phi, theta, psi, t)
            return
        dt_true = t - prev_t
        if dt_true <= 0.0 or dt_true > 0.5:
            self._reset_rate_memory(phi, theta, psi, t)
            return
        raw = {"phi": phi, "theta": theta, "psi": psi}
        diffs = {
            "phi": _wrap_pi(phi - self._prev_att["phi"]),
            "theta": theta - self._prev_att["theta"],
            "psi": _wrap_pi(psi - self._prev_att["psi"]),
        }
        # 1) Jitter tanılayıcı: ikinci fark (değişken dt'de ölçekli) EMA'sı.
        #    Temiz uçuşta d2 ≈ θ''·dt² (~1e-5..7e-4 rad) eşiğin altında;
        #    sigma=0.01 rad beyaz gürültüde E|d2| ≈ 0.0195 rad (w=1).
        prev_dt = self._prev_dt
        if prev_dt is not None and prev_dt > 0.0 and self._prev_diff:
            ratio = dt_true / prev_dt
            a_noise = dt_true / (_NOISE_D2_TAU + dt_true)
            for key, d1 in diffs.items():
                if key not in self._prev_diff:
                    continue
                d2 = abs(d1 - self._prev_diff[key] * ratio)
                ema = self._noise_ema.get(key, 0.0)
                self._noise_ema[key] = ema + a_noise * (d2 - ema)
        # 2) Adaptif tutum ön-süzgeci + ham rate (temiz yolda bayt-bayt eski).
        raw_rates: dict[str, float] = {}
        for key, channel in (("phi", "p"), ("theta", "q"), ("psi", "r")):
            ema = self._noise_ema.get(key, 0.0)
            if _RATE_NOISE_TAU <= 0.0 or ema <= _NOISE_D2_MIN:
                # Temiz yol: ön-süzgeç kapalı — eski sonlu fark birebir.
                self._att_filt[key] = raw[key]
                raw_rates[channel] = diffs[key] / dt_true
                continue
            if gyro is not None:
                predicted = self._att_filt.get(key, self._prev_att[key]) + gyro[channel] * dt_true
                gain = dt_true / (_RATE_NOISE_TAU + dt_true)
                self._att_filt[key] = predicted + gain * _wrap_pi(raw[key] - predicted)
                raw_rates[channel] = gyro[channel]
                continue
            weight = saturation(
                (ema - _NOISE_D2_MIN) / (_NOISE_D2_FULL - _NOISE_D2_MIN), 0.0, 1.0
            )
            prev_filt = self._att_filt.get(key, self._prev_att[key])
            innovation = _wrap_pi(raw[key] - prev_filt)
            tau_eff = weight * _RATE_NOISE_TAU
            a_att = dt_true / (tau_eff + dt_true)
            self._att_filt[key] = prev_filt + a_att * innovation
            raw_rates[channel] = a_att * innovation / dt_true
        alpha = dt_true / (_RATE_FILTER_TAU + dt_true)
        self._rate_est["p"] += alpha * (raw_rates["p"] - self._rate_est["p"])
        self._rate_est["q"] += alpha * (raw_rates["q"] - self._rate_est["q"])
        self._rate_est["r"] += alpha * (raw_rates["r"] - self._rate_est["r"])
        self._prev_diff = diffs
        self._prev_dt = dt_true
        self._prev_att = raw
        self._prev_t = t

    def _stall_speed_kt(self) -> float | None:
        """``autopilot_def["limits"]`` içindeki opsiyonel stall hızını (kt) okur.

        Stall hızı bilgisi YALNIZ tanımla gelir (``_extra["limits"]``; W10
        kayıpsız turda saklanır): ``limits`` sözlüğünde ``stall_speed_kt`` ya
        da ``v_stall_kt`` anahtarı sayısal (bool değil), sonlu ve pozitifse
        döner. Uydurma stall hızı hesaplanmaz, ``airframe`` import edilmez;
        bilgi yoksa/geçersizse ``None`` (taban 140 kt kalır).
        """
        limits = self._extra.get("limits")
        if not isinstance(limits, dict):
            return None
        for key in _STALL_SPEED_KEYS:
            raw = limits.get(key)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                continue
            value = float(raw)
            if math.isfinite(value) and value > 0.0:
                return value
        return None

    def _approach_speed_floor_kt(self) -> float:
        """Yaklaşma hızı alt güvenlik tabanı (kt).

        Varsayılan ``_VC_SPEED_FLOOR_KT`` = 140 kt (GA düşük-hız eşiği 130
        kt'nin 10 kt üstü) her durumda uygulanır. Daha düşük taban YALNIZ
        tanımın ``limits`` sözlüğünde sayısal bir stall hızı
        (``stall_speed_kt`` ya da ``v_stall_kt``) verilmişse açılır:
        ``max(1.30 × Vs, 90)`` — güvenlik çarpanı
        ``_STALL_SPEED_SAFETY_FACTOR`` = 1.30, zemin kıskacı
        ``_VC_REF_MIN_KT`` = 90 kt. Stall hızı yoksa/geçersizse taban 140 kt.
        """
        stall_kt = self._stall_speed_kt()
        if stall_kt is None:
            return _VC_SPEED_FLOOR_KT
        return max(_STALL_SPEED_SAFETY_FACTOR * stall_kt, _VC_REF_MIN_KT)

    def _profile_speed_target_kt(self, phase: int = 4) -> float:
        """Yaklaşma (faz 4/5) hız hedefi (kt) — TEK KURAL (W12 S2).

        ``hedef = fw_approach_speed_kt + (profil yaklaşma hızı − 180)``;
        profil yaklaşma hızı faz 4 (YAKLASMA) hücresidir
        (``_phase_spd_kt[4]``; varsayılan 180 kt → varsayılan kazanç 150 kt
        ile sonuç 150 kt). Örnek: profil 160 kt → 150 + (160 − 180) = 130 →
        taban 140 kt; profil 200 kt → 170 kt. Alt güvenlik tabanı
        (``_approach_speed_floor_kt``: varsayılan 140 kt; stall bilgisi varsa
        max(1.30 × Vs, 90)) ``max`` ile uygulanır, ardından fiziksel kıskaç
        [_VC_REF_MIN_KT, _VC_REF_MAX_KT] = [90, 200] kt gelir.

        Faz 4 (YAKLASMA) ve 5 (INIS) aynı hedefi paylaşır (W10 sözleşmesi
        korunur); ``phase`` parametresi geriye uyum için kabul edilir, kural
        faz-bağımsızdır. Profilin INIS hızı (``_phase_spd_kt[5]``) taban
        otopilotun faz-5 gaz eşiğinde ve VC yasası kapalı yolda ayrıca
        kullanılmaya devam eder.
        """
        del phase
        profile_kt = self._phase_spd_kt[4]
        calculated_kt = self._gain("fw_approach_speed_kt") + (
            profile_kt - _APPROACH_PROFILE_REF_KT
        )
        target_kt = max(calculated_kt, self._approach_speed_floor_kt())
        return saturation(target_kt, _VC_REF_MIN_KT, _VC_REF_MAX_KT)

    def _approach_target_kt(self, phase: int = 4) -> float:
        """Yaklaşma-hız rampasının tabanlı/kıskanmış hedefi (kt).

        Tek kural ``_profile_speed_target_kt`` (W12 S2): alt güvenlik tabanı
        ve fiziksel kıskaç dahil; ``_approach_speed_ref`` rampası, gaz PI'ı ve
        speedbrake kıskacı bu hedefi paylaşır.
        """
        return self._profile_speed_target_kt(phase)

    def _approach_speed_target_fps(self, phase: int | None = None) -> float:
        """Kıskanmış ve tabanlı yaklaşma hızı hedefi (fps) — speedbrake kıskacı.

        ``_profile_speed_target_kt`` tek kuralının fps karşılığıdır:
        ``fw_approach_speed_kt`` + (profil yaklaşma hızı − 180), alt güvenlik
        tabanı (``_approach_speed_floor_kt``: varsayılan 140 kt; stall
        bilgisi varsa max(1.30 × Vs, 90)) ve [90, 200] kt kıskacı.
        ``_approach_speed_ref`` rampasının durağan (kararlı) hedefiyle aynı
        sayı; rampa yalnız gaz PI'ının faz-4 girişindeki adımını yumuşatır.
        Speedbrake kıskacı bu durağan hedefi (+15 kt eşik) kullanır: rampalı
        ``vc_ref`` kullanılsaydı faz-4 girişinde referans ölçülen hıza eşit
        başladığı için fren 2-3 sn geri çekilir, 40 kt rüzgârlı dalışta hız
        profili kayar ve W7-90'da 5 senaryonun outcome'u bozulurdu (W9-B4
        ölçümü; düz referans deneyi bu 5 senaryoyu birebir W7 sonucuna
        döndürdü).

        Faz 4 ve 5 aynı hedefi paylaşır (W12 S2); ``phase`` verilmezse faz 5
        kabul edilir (geriye uyum; kural faz-bağımsızdır).
        """
        target_phase = 4 if phase is None else phase
        return self._profile_speed_target_kt(target_phase) * KT2FPS

    def _approach_speed_ref(self, vc: float, dt_f: float, phase: int = 4) -> float:
        """Yaklaşma hız referansını rampalı üretir (plan §2b; W9-B4; W12 S2).

        Ham hedef tek kuraldır (``_approach_target_kt`` →
        ``_profile_speed_target_kt``): ``fw_approach_speed_kt`` + (profil
        yaklaşma hızı − 180); sözleşmede kazanç yoksa Gen-0 varsayılanı 150.0
        kullanılır. Alt güvenlik tabanı ``_approach_speed_floor_kt`` (varsayılan
        ``_VC_SPEED_FLOOR_KT`` = 140 kt; stall bilgisi varsa max(1.30 × Vs,
        90)) ve fiziksel kıskaç [_VC_REF_MIN_KT, _VC_REF_MAX_KT] = [90, 200] kt
        hedefe dahildir. Referans belleği boşsa (faz 4'e ilk giriş) ölçülen
        hızdan başlar: faz sınırında sıfır hata, adım sıçraması yok;
        sonrasında ``_VC_REF_SLEW_KTPS`` (5 kt/sn) hızına kıskanılır. W9-B4'ten
        itibaren referans gaz PI'ının hız hedefidir (TECS-benzeri hız/irtifa
        ayrımı: pitch irtifa/glide yolu, gaz hız); alt güvenlik tabanı step
        içinde hedefe ayrıca uygulanır. Speedbrake kıskacı aynı tek kuralın
        tabanlı durağan hedefini kullanır (``_approach_speed_target_fps``).

        Args:
            vc: Ölçülen kalibre hız (fps).
            dt_f: Adım süresi (sn).
            phase: Geçerli faz (W12 S2: faz 4 ve 5 aynı tek hedefi paylaşır;
                parametre geriye uyum için korunur).

        Returns:
            float: Sürüklenmiş hız referansı (fps); ``_vc_ref`` slotuna yazılır.
        """
        raw_kt = self._approach_target_kt(phase)
        raw = raw_kt * KT2FPS
        ref = self._vc_ref
        if ref is None:
            ref = vc  # soğuk başlangıç: rampa ölçülen hızdan iner (sıçrama yok)
        max_step = _VC_REF_SLEW_KTPS * KT2FPS * dt_f
        if ref > raw:
            ref = max(raw, ref - max_step)
        else:
            ref = min(raw, ref + max_step)
        self._vc_ref = ref
        return ref

    def _cascade_vs_raw(
        self,
        phase: int,
        alt_target: float,
        alt: float,
        agl: float,
        vc: float,
        hdot: float,
        dt_f: float,
    ) -> float:
        """``pitch_vertical="cascade_vs"``: dış alt→hdot_sp, iç VS PI → pitch.

        Dış çevrim: ``hdot_sp = clamp(fw_vs_alt_kp·(alt_target−alt),
        −max_desc, +30)``. Faz 5'te ``max_desc`` AGL ile harmanlanır
        (``fw_vs_low_agl_fps`` → ``fw_vs_hdot_max_fps``, ``fw_vs_blend_agl_ft``
        üstünde tam; alçak irtifada batış hedefi ~4 m/s'yi geçmez → 150 ft'te
        6 m/s go-around eşiği korunur). İç çevrim: ``theta_raw = fw_vs_kp·err +
        ∫fw_vs_ki·err dt`` (``err = hdot_sp − hdot``); integral
        ``_integrals["vs_pitch"]`` slotunda, W12 zarf sınırında doyma yönünde
        DONAR (koşullu anti-windup, kıskaç ±0.35 rad). Dönüş ``theta_raw``;
        W12 zarfı (p4/p5 kırpımı, faz-5 sığlaştırma, hız tavanı) çağıran
        ``_pitch_setpoint`` içinde aynen uygulanır.
        """
        k_alt = self._optional_gain(
            "fw_vs_alt_kp", float(_LOOP_PARAM_DEFAULTS["fw_vs_alt_kp"])
        )
        hdot_max = self._optional_gain(
            "fw_vs_hdot_max_fps", float(_LOOP_PARAM_DEFAULTS["fw_vs_hdot_max_fps"])
        )
        hdot_low = self._optional_gain(
            "fw_vs_low_agl_fps", float(_LOOP_PARAM_DEFAULTS["fw_vs_low_agl_fps"])
        )
        blend_agl = self._optional_gain(
            "fw_vs_blend_agl_ft", float(_LOOP_PARAM_DEFAULTS["fw_vs_blend_agl_ft"])
        )
        max_desc = hdot_max
        if phase == 5 and blend_agl > 0.0:
            frac = saturation(agl / blend_agl, 0.0, 1.0)
            max_desc = hdot_low + frac * max(0.0, hdot_max - hdot_low)
        hdot_sp = saturation(k_alt * (alt_target - alt), -max(0.0, max_desc), 30.0)
        err = hdot_sp - hdot
        kp = self._optional_gain("fw_vs_kp", float(_LOOP_PARAM_DEFAULTS["fw_vs_kp"]))
        ki = self._optional_gain("fw_vs_ki", float(_LOOP_PARAM_DEFAULTS["fw_vs_ki"]))
        integral = self._integrals.get("vs_pitch", 0.0)
        raw = kp * err + integral
        if self._eg is not None and phase in _EG_PHASE_CLAMP_KEYS:
            lo, hi, _ = self._eg_pitch_envelope(phase, agl, vc)
        else:
            lo, hi = _THETA_CLAMP[min(max(phase, 0), PHASE_COUNT - 1)]
        freeze = (raw >= hi and err > 0.0) or (raw <= lo and err < 0.0)
        if not freeze and dt_f > 0.0:
            integral = saturation(integral + ki * err * dt_f, -0.35, 0.35)
            self._integrals["vs_pitch"] = integral
        return kp * err + integral

    def _pitch_setpoint(
        self,
        phase: int,
        alt: float,
        agl: float,
        vc: float,
        hdot: float,
        on_ground: bool,
        gear_up: bool = False,
        dt_f: float = 0.01,
    ) -> float:
        """Position_ctrl pitch setpoint'ini üretir (faz profili + korumalar).

        ``set_targets(pitch_rad=...)`` verilmişse doğrudan o kullanılır
        (guidance bypass). Faz 0 kalkış: rotaasyon/tırmanış yasası; fazlar
        1-5: alt hatası + tırmanma hızı geri beslemesi, faz-bazlı sıkıştırma
        ve mush/stall korumaları Gen-0 taban yasasıyla aynıdır. Faz 1 sabit
        zamanlı başlar: uçak hâlâ yerdeyse/200 ft altındaysa kalkış yasası
        sürer, 200→600 ft bandında tırmanış yasasına doğrusal harmanlanır
        (W7-C1 bumpless kalkış→tırmanış devri).

        W9-B4: pitch yasası HIZ GERİ BESLEMESİ TAŞIMAZ (TECS-benzeri
        hız/irtifa ayrımı — hız gaz PI'ı + speedbrake'tedir). Eski yaklaşma-
        hız yasasının kapı-üstü burun-yukarı bleed (``_VC_BLEED_*``) ve
        kapı-altı burun-aşağı glide (``_VC_GLIDE_*``) terimleri kaldırıldı:
        ikisi de pitch'e hız hedefi enjekte edip irtifa/glide hedefiyle
        çatışıyordu; kapı-altı terim zincir 5'te 66/80 kazanın kaynağıydı
        (gaz eski hedefi tutarken pitch-down süzülmeyi dikleştiriyordu).
        Faz 5'te opsiyonel ``gear_up`` (takım yukarı kilidi) alt-hatası
        yasasının asılı kalmasını kesen batış ön-yükü ve daha dik dalış
        tabanı devreye alır (normal inişte ``gear_up=False`` → yasa değişmez).
        """
        pitch_override = self._override.get("pitch_rad")
        if pitch_override is not None:
            return pitch_override
        if phase == 0:
            return self._takeoff_pitch(agl, vc, on_ground)
        alt_target = self._override.get("alt_ft", self._phase_alt_ft[phase])
        raw = self._gain("fw_pitch_alt_kp") * (alt_target - alt)
        raw -= self._gain("fw_pitch_vs_kp") * hdot
        if (
            self._loop.get("pitch_vertical") == "cascade_vs"
            and phase in (4, 5)
            and not gear_up
            and "alt_ft" not in self._override
        ):
            # W12 D3.3 çevrim kütüphanesi: kaskad alt→dikey hız→pitch dış/iç
            # çevrimi (doğrudan alt→pitch yasasının alternatifi). Kırpım/hız
            # tavanı zarfı aşağıda aynen uygulanır.
            raw = self._cascade_vs_raw(phase, alt_target, alt, agl, vc, hdot, dt_f)
        if (
            phase == 5
            and gear_up
            and "alt_ft" not in self._override
        ):
            # Takım yukarı (ör. flap_gear kilitli göbek inişi): sıfır irtifa
            # hedefindeki asılı kalmayı kesen batış ön-yükü (normal iniş
            # gear_up=0 iken bu dal hiç çalışmaz).
            raw -= self._gain("fw_pitch_vs_kp") * _PHASE5_GEAR_UP_SINK_BIAS_FPS
        lo, hi = _THETA_CLAMP[phase]
        # W12 D2 ek (opt-in): energy_guidance mode "w12" — faz 3-5 havada hız
        # tavanı korumalı irtifa yasası. Önce irtifa yasası (derinleştirilmiş
        # pitch tabanıyla) kırpılır; ardından v_max üzerindeki hız farkı
        # TEK YÖNLÜ (yalnız aşımda) oransal burun-yukarı düzeltmesi eklenir:
        # uzak hedefte irtifa terimi −5 rad'lere doyduğundan düzeltmenin
        # kırpılmış theta_alt üzerine binmesi şarttır (aksi halde hız tavanı
        # etkisiz kalır — ölçüm: p3'te 310 kt). Blok yoksa bu dal hiç çalışmaz
        # → eski yasa bayt-eşit.
        # Takım yukarı (flap_gear) faz-5 inişinde W12 pitch yasası atlanır
        # (taban twin gear-up batış ön-yükü + dik dalış tabanı korunur);
        # bunun yerine alçak irtifada gear-up batış koruması uygulanır.
        eg_allowed = not (phase == 5 and gear_up and "alt_ft" not in self._override)
        eg_excess_fps = 0.0
        if (
            self._eg is not None
            and eg_allowed
            and not on_ground
            and phase in _EG_PHASE_CLAMP_KEYS
            and "alt_ft" not in self._override
        ):
            lo, hi, eg_excess_fps = self._eg_pitch_envelope(phase, agl, vc)
        if phase == 5 and gear_up:
            lo = min(lo, _PHASE5_GEAR_UP_THETA_MIN_RAD)
        theta_sp = min(max(raw, lo), hi)
        if (
            self._eg is not None
            and phase == 5
            and gear_up
            and not on_ground
            and "alt_ft" not in self._override
        ):
            # Gear-up (göbek) inişi batış koruması: 150 ft altında batış
            # > 6 m/s go-around tetiklemesin (taban gear-up dalışı sığ
            # kurtarma ile 145 ft'te 19,3 ft/s batışa ulaşıyordu).
            sink_fps = max(0.0, -hdot)
            guard_agl = self._eg["gear_guard_agl_ft"]
            guard_sink = self._eg["gear_guard_sink_fps"]
            if agl < guard_agl and sink_fps > guard_sink:
                theta_sp = min(
                    theta_sp + self._eg["gear_guard_kp"] * (sink_fps - guard_sink),
                    hi,
                )
        if (
            self._eg is not None
            and eg_allowed
            and eg_excess_fps > 0.0
            and not on_ground
            and phase in _EG_PHASE_CLAMP_KEYS
            and "alt_ft" not in self._override
        ):
            correction = min(
                self._eg["speed_cap_kp"] * eg_excess_fps,
                self._eg["speed_cap_max_rad"],
            )
            theta_sp = min(theta_sp + correction, hi)
        if (
            self._loop.get("low_alt_guard") is True
            and phase in (4, 5)
            and not on_ground
            and agl < self._optional_gain(
                "fw_sink_guard_agl_ft", float(_LOOP_PARAM_DEFAULTS["fw_sink_guard_agl_ft"])
            )
        ):
            # W12 D3.3 alçak irtifa koruma çevrimi: 150 ft'teki 6 m/s go-around
            # (sink_rate) eşiğine yaklaşmadan oransal pitch-up; zarf üst
            # kırpımı ``hi`` aşılmaz.
            sink_fps_guard = max(0.0, -hdot)
            guard_sink_fps = self._optional_gain(
                "fw_sink_guard_sink_fps",
                float(_LOOP_PARAM_DEFAULTS["fw_sink_guard_sink_fps"]),
            )
            if sink_fps_guard > guard_sink_fps:
                theta_sp = min(
                    theta_sp
                    + self._optional_gain(
                        "fw_sink_guard_kp", float(_LOOP_PARAM_DEFAULTS["fw_sink_guard_kp"])
                    )
                    * (sink_fps_guard - guard_sink_fps),
                    hi,
                )
        if phase == 1:
            # W7-C1 kalkış→tırmanış devri (bumpless): faz 1 sabit zamanlı
            # başlar; uçak hâlâ yerdeyse veya 200 ft altındaysa kalkış/rotasyon
            # yasası sürdürülür, 200→600 ft bandında tırmanış yasasına doğrusal
            # harmanlanır. Böylece yerdeyken 0.26 rad'lık burun-yukarı sıçraması
            # (ve geç/kalın kalkışta negatif nz) oluşmaz. 600 ft üstünde yasa
            # bayt-bayt eski tırmanış yasasıdır.
            takeoff_sp = self._takeoff_pitch(agl, vc, on_ground)
            if on_ground:
                theta_sp = takeoff_sp
            elif agl < CLIMB_HANDOVER_END_AGL_FT:
                frac = saturation(
                    (agl - CLIMB_HANDOVER_START_AGL_FT)
                    / (CLIMB_HANDOVER_END_AGL_FT - CLIMB_HANDOVER_START_AGL_FT),
                    0.0,
                    1.0,
                )
                theta_sp = takeoff_sp + frac * (theta_sp - takeoff_sp)
        if (
            self._eg is not None
            and phase == 1
            and not on_ground
            and self._eg["climb_speed_guard_kt"] > 0.0
            and vc < self._eg["climb_speed_guard_kt"] * KT2FPS
        ):
            # W12.6 düşük-itki tırmanış koruması (opt-in; ``climb_speed_guard_kt``
            # = 0 → eski davranış bayt-eşit). Motor arızası/derate ile itki
            # sınırlıyken (ör. tek motor %38 kalıntı, 12 t) tırmanış yasasının
            # 0,26 rad burun-yukarısı hızı 94 kt'ye düşürüp mush/çarpma
            # üretiyordu (m145-000010). Hız eşiğin altına inince pitch üst
            # sınırı ``climb_speed_guard_theta_max_rad`` (varsayılan 0.05;
            # faz-2 mush korumasıyla aynı) olur; burun indirilerek hız korunur.
            theta_sp = min(theta_sp, self._eg["climb_speed_guard_theta_max_rad"])
        if phase == 2 and vc < 240.0 * KT2FPS:  # mush koruması
            theta_sp = min(theta_sp, 0.05)
        if phase >= 4 and vc < 160.0 * KT2FPS:  # stall dalış koruması
            theta_sp = max(theta_sp, -0.02)
        if phase == 5 and on_ground:
            theta_sp = 0.0  # derotasyon
        return theta_sp

    def _takeoff_pitch(self, agl: float, vc: float, on_ground: bool) -> float:
        """Kalkış (faz 0) ve faz-1 düşük AGL devir pitch setpoint'i.

        Yerdeyken rotaasyon hızı eşiğinde 0.15 rad, altında 0.0 rad (burun
        yatık); havadayken ilk ``ROTATION_AGL_FT`` altında 0.16 rad, üstünde
        0.12 rad burun-yukarı (Gen-0 taban kuralı). Faz 1 bu yasayı yerde ve
        ``CLIMB_HANDOVER_END_AGL_FT`` üstüne kadar harmanla sürdürür.
        """
        if on_ground:
            if vc >= ROTATION_VC_KT * KT2FPS:
                return 0.15  # rotaasyon
            return 0.0  # yuvarlanma: burun yatık
        return 0.16 if agl < ROTATION_AGL_FT else 0.12

    def _cross_rate_update(self, cross_m: float, t: float) -> float:
        """Enine-iz hızını filtreli sonlu farkla üretir (``cross_m`` PD'si için).

        ``_update_rate_estimate`` ile aynı kalıp: gerçek geçen süre (``t``
        farkı) böler olarak kullanılır, ilk adımda ve zaman sıçramasında
        tahmin 0.0'dan yeniden başlar. Yalnız ``cross_m`` gelendiğinde
        çağrılır; gelmediğinde durum dokunulmaz.

        Args:
            cross_m: Bu adımın enine-iz hatası (m; sağ pozitif).
            t: Durum zamanı (sn).

        Returns:
            float: Filtreli enine-iz hızı (m/sn; sağa sürüklenme pozitif).
        """
        prev = self._cross_prev
        prev_t = self._cross_prev_t
        if prev is None or prev_t is None:
            self._cross_prev = cross_m
            self._cross_prev_t = t
            return 0.0
        dt_true = t - prev_t
        self._cross_prev = cross_m
        self._cross_prev_t = t
        if dt_true <= 0.0 or dt_true > 0.5:
            self._cross_rate = 0.0
            return 0.0
        alpha = dt_true / (_CROSS_FILTER_TAU + dt_true)
        self._cross_rate += alpha * ((cross_m - prev) / dt_true - self._cross_rate)
        return self._cross_rate

    def _roll_setpoint(
        self,
        psi_err: float,
        on_ground: bool,
        dt_f: float,
        psi_err_filt: float,
        cross_m: float | None = None,
        cross_rate: float = 0.0,
    ) -> float:
        """Attitude_ctrl yatış setpoint'i: rota PI + enine-iz PD (L1-benzeri).

        Kaskad dış döngüsü üç üyeli: P (``fw_roll_head_kp``·ψ hatası),
        koşullu integral (``fw_roll_head_ki`` — kalıcı trim/rüzgâr sapmasını
        bank trim'ine çevirir) ve opsiyonel enine-iz PD (``cross_m``
        gelendiğinde). Integral girdisi FİLTRELİ ψ hatasıdır (gürültü
        random-walk'ı bastırılır; P ham hatayla hızlı çalışır). Anti-windup:
        birleşik komut ``_BANK_LIMIT``'e değdiği an integral DONUR (koşullu
        entegrasyon); yerde bank yasası hiç birikim yapmaz (rota yerde
        burun tekeriyle tutulur).

        Args:
            psi_err: Sarmalanmış ham rota hatası (rad; psi_ref − psi) — P terimi.
            on_ground: Yerde yuvarlanma bayrağı.
            dt_f: Adım süresi (sn).
            psi_err_filt: Filtreli rota hatası (rad) — integral girdisi.
            cross_m: Enine-iz hatası (m) ya da None (hat düşer).
            cross_rate: Enine-iz hızı (m/sn; ``cross_m`` None ise 0.0).

        Returns:
            float: Bank setpoint'i (rad; ``±_BANK_LIMIT`` kıskacında).
        """
        roll_override = self._override.get("roll_rad")
        if roll_override is not None:
            return roll_override
        if on_ground:
            return 0.0  # yerde kanat yatay; rota burun tekeriyle tutulur
        head_p = self._gain("fw_roll_head_kp") * psi_err
        ki_head = self._gain("fw_roll_head_ki")
        head_i_prev = self._integrals.get("head_bank", 0.0)
        # W12.6 enine-iz yatış tavanı (opsiyonel EG parametresi; varsayılan
        # 0.20 = eski sabit → tanımsız/eski tanımlar bayt-eşit). Motor kaybı
        # gibi büyük asimetrik itki sapmalarında (m145-000006: kalkışta 47°
        # yana dönme, seyirde 12 km yanal sapma) 0.20 rad yatış 450 kt'de
        # ~27 km dönüş yarıçapı demekti; tavan yükseltilince uçak İNİS'ten çok
        # önce merkez hattına dönebilir. Küçük cross'larda (|<50 m|) xtk zaten
        # doygun değildir → normal uçuşta etkisizdir.
        xtk_limit = _XTK_BANK_LIMIT
        if self._eg is not None:
            xtk_limit = max(_XTK_BANK_LIMIT, float(self._eg["xtk_bank_limit_rad"]))
        bank_cap = max(_BANK_LIMIT, xtk_limit)
        xtk = 0.0
        if cross_m is not None:
            # Enine-iz döngüsü devrede: rota integrali DONAR (kapalı-crab
            # meşrudur; rota hatası kalıcı olmak ZORUNDA — rüzgâr crab'ı).
            # Kalıcı sapma, enine-iz integrali (İ = cross) tarafından
            # nil'lenir; iki integralin birbirini boğuşması böylece kesilir
            # (sentetik N vakası: head-I doyumu cross'u 6.2 m'de kilitliyordu).
            xtk_lp = self._filter("cross_lpf", cross_m, dt_f, _ERR_FILTER_TAU)
            ki_xtk = self._gain("fw_roll_xtk_ki")
            xtk_unclamped = -(
                self._gain("fw_roll_xtk_kp") * cross_m
                + self._gain("fw_roll_xtk_kd") * cross_rate
                + ki_xtk * self._integrals.get("xtk_bank", 0.0)
            )
            xtk_i = self._integrate(
                "xtk_bank",
                xtk_lp,
                dt_f,
                _XTK_INTEGRAL_LIMIT,
                freeze=abs(xtk_unclamped) >= xtk_limit,
            )
            xtk = saturation(
                -(
                    self._gain("fw_roll_xtk_kp") * cross_m
                    + self._gain("fw_roll_xtk_kd") * cross_rate
                    + ki_xtk * xtk_i
                ),
                -xtk_limit,
                xtk_limit,
            )
            head_freeze = True
        else:
            xtk_unclamped = head_p + ki_head * head_i_prev
            head_freeze = abs(xtk_unclamped) >= _BANK_LIMIT
            xtk = 0.0
        head_i = self._integrate(
            "head_bank",
            psi_err_filt,
            dt_f,
            _HEAD_INTEGRAL_LIMIT,
            freeze=head_freeze,
        )
        return saturation(head_p + xtk + ki_head * head_i, -bank_cap, bank_cap)

    @staticmethod
    def _read_gear_up(state: dict) -> bool:
        """İsteğe bağlı ``state["gear_up"]`` bayrağını savunmacı okur.

        A4'ün ``_read_state``/``_twin_state`` izdüşümü ``gear_up`` = 1.0
        taşır (takım komutu ve konumu yukarı — ``flap_gear`` kilitli göbek
        inişi); anahtar yoksa/bozuksa sessizce ``False`` döner (``cross_m``
        ile aynı opsiyonel-alan disiplini: asla yükseltmez).
        """
        return PX4Twin._read_flag(state, "gear_up")

    @staticmethod
    def _read_flag(state: dict, key: str) -> bool:
        """İsteğe bağlı 0/1 durum bayrağını savunmacı okur (yok/bozuk → ``False``)."""
        raw = state.get(key)
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            value = float(raw)
            if math.isfinite(value):
                return value >= 0.5
        return False

    @staticmethod
    def _read_cross_m(state: dict) -> float | None:
        """İsteğe bağlı ``state["cross_m"]`` değerini savunmacı okur.

        Enine-iz girdisi A4 tarafında bugün ``_twin_state`` izdüşümünde
        YOKTUR (``STATE_KEYS`` 10 anahtar; tests/test_flight_wiring.py
        projeksiyonu sabitler). Yasa geleceğe hazır: anahtar gelirse
        (sayısal, sonlu) L1-benzeri PD devreye girer; gelmezse ``None``
        döner ve yatış yasası rota-hata hattına düşer. Bu yol ASLA
        yükseltmez: kötü bir isteğe bağlı alan ikiz koşumunu
        ``twin_fault`` kilidine itmemeli (A4 sözleşmesi; bkz. modül
        docstring "hata sözleşmesi" ayrımı — zorunlu alanlarda ValueError,
        opsiyonel alanda sessiz düşüş).

        Args:
            state: ``step`` girdi durumu.

        Returns:
            float | None: Kullanılabilir enine-iz hata (m, pist merkezinin
            sağı pozitif) ya da None.
        """
        raw = state.get("cross_m")
        if raw is None or isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return None
        value = float(raw)
        if not math.isfinite(value) or abs(value) > 1e6:
            return None
        return value

    def _integrate(
        self, key: str, error: float, dt: float, limit: float, freeze: bool
    ) -> float:
        """Koşullu integral üyesi döndürür; durumu slotta saklar.

        Anti-windup iki kademelidir: ``freeze`` iken hata BİRİKTİRİLMEZ
        (koşullu entegrasyon — doymuş komut ya da yer tutuşu sırasında
        integral şişmez) ve değer ``±limit`` ile kıskanılır. ``key`` adı
        ``_integrals``/``_prev_errors`` slotlarında serbesttir; PID olmayan
        kullanıcılar ``_prev_errors``'a dokunmaz.

        Args:
            key: Integral slot anahtarı.
            error: Bu adımda birikecek hata.
            dt: Adım süresi (sn; pozitif).
            limit: Kıskaç (mutlak değer).
            freeze: True iken birikim dondurulur.

        Returns:
            float: Güncel integral değeri (komuta kazançla çarpılmaz).
        """
        current = self._integrals.get(key, 0.0)
        if not freeze:
            updated = saturation(current + error * dt, -limit, limit)
            self._integrals[key] = updated
            return updated
        return current

    def _on_ground_edge(self, on_ground: bool) -> None:
        """Yer↔hava kenar geçişinde enine-iz ölçüm belleğini tazeler.

        Gerekçe (2026-12-18 gece koşum kanıtı): faz geçişlerinde lateral
        integral sıfırlamak flare penceresinde trim boşluğu yaratır — silinen
        crab/rota-ofseti temas batışını ~+1.5 m/s artırıp iniş çökmesine yol
        açtı (m42-000001). ``steer_ground`` integrali de bilinçli olarak
        TAŞINIR: kalkış yuvarlanmasında öğrenilen burun tekeri ofseti iniş
        yuvarlanmasında da aynı eksendedir (takım aşağı, yön ekseni aynı);
        temas sonrası ±0.1 m mertebesindeki rollout sürüklenmesini kapatır
        (m42-000002 runway_exit 0.2 m marj kanıtı). Kıskacın üst sınırı
        (``_STEER_INTEGRAL_LIMIT``) bayat trimin zararını sınırlar; sıfırlama
        yalnız ``reset()``'tedir. Yalnız ``cross_m`` ölçüm belleği
        (hız/zaman damgası) eksende değiştiği için tazelenir.

        Args:
            on_ground: Bu adımın yerde yuvarlanma bayrağı.
        """
        if on_ground == self._was_on_ground:
            return
        self._was_on_ground = on_ground
        self._cross_prev = None
        self._cross_prev_t = None
        self._cross_rate = 0.0

    def _filter(self, key: str, value: float, dt_f: float, tau: float) -> float:
        """1. derece alçak geçiren filtre; durumu slotta saklar.

        İlk çağrıda filtre girdiye başlatılır (soğuk başlangıç rampası yok).
        Integral girdilerinin gürültü süzme dışında bir kullanımı yoktur;
        P terimleri ham hatayla çalışır.

        Args:
            key: Filtre slot anahtarı.
            value: Bu adımın ham girdisi.
            dt_f: Adım süresi (sn).
            tau: Zaman sabiti (sn; > 0).

        Returns:
            float: Filtrelenmiş değer.
        """
        current = self._filters.get(key)
        if current is None:
            self._filters[key] = value
            return value
        alpha = dt_f / (tau + dt_f)
        updated = current + alpha * (value - current)
        self._filters[key] = updated
        return updated

    def _throttle_base(self, phase: int, t: float, agl: float, vc: float, alt: float) -> float:
        """Faz bazlı itki tabanını (feedforward) üretir — Gen-0 taban yasası.

        Motor arıza/derate bilgisi ikiz durumunda taşınmadığı için tavan
        her koşulda askeri güçtür (``_THR_MIL``); arıza enjeksiyonu A4
        katmanında kalır (Gen-1'de failure alanı state'e eklenebilir).
        """
        if phase == 0:  # KALKIS: idle → askeri rampa
            if t < 0.5:
                return 0.0
            return min((t - 0.5) / 3.0, 1.0) * _THR_MIL
        if phase == 1:  # TIRMANIS
            if agl < 1500.0:
                return 0.50
            # Eşik profil TIRMANIS hızı + 30 kt (varsayılan 350 + 30 = 380 kt,
            # eski sabitle birebir; profilde tırmanış hızı değişirse ölçeklenir).
            return (
                0.30
                if vc > (self._phase_spd_kt[1] + 30.0) * KT2FPS
                else 0.42
            )
        if phase == 2:  # SEYIR: taban + yakalama desteği
            base = 0.30
            alt_target = self._override.get("alt_ft", self._phase_alt_ft[2])
            if alt_target - alt > 400.0:
                base = max(base, 0.42)
            return base
        if phase == 3:  # ALCALMA: itki destekli sığ dalış
            return 0.14
        if phase == 4:  # YAKLASMA: idle dalış
            return 0.08
        # INIS: eşik profil INIS hızı + 10 kt (varsayılan 140 + 10 = 150 kt,
        # W9 öncesi sabit eşikle birebir; profilde INIS hızı değişirse ölçeklenir).
        return 0.10 if vc > (self._phase_spd_kt[5] + 10.0) * KT2FPS else 0.20

    def _speedbrake_target(
        self, phase: int, vc: float, on_ground: bool, speed_target: float
    ) -> float:
        """Speedbrake hedef kesrini üretir (0..1; aşırı hız + rollout).

        ``speedbrake_kp`` kazancı kt bazlı aşırı hızı deploy kesrine çevirir
        (Gen-0 varsayılan 0.1 → +10 kt aşırı hızda tam deploy). PX4 fonksiyon
        kümesinde karşılığı olmadığından bu kanal ikiz-özel yedek slottur
        (channel_map ``bypass_report`` madde e).
        """
        if on_ground and self._was_airborne:
            return 1.0  # INIS rollout: aerodinamik fren
        if phase >= 4:
            excess_kt = (vc - (speed_target + 15.0 * KT2FPS)) / KT2FPS
            if excess_kt > 0.0:
                return min(self._gain("speedbrake_kp") * excess_kt, 1.0)
        return 0.0

    def _eg_vmax_kt(self, phase: int, agl: float, app_target_kt: float) -> float | None:
        """Enerji yönlendirmesi hız tavanı v_max (kt) — yalnız ``_eg`` varken.

        Faz 3: ``app_target + p3_speed_margin_kt``. Faz 4: AGL
        ``p4_agl_lo_ft``→``p4_agl_hi_ft`` bandında ``p4_margin_lo_kt``→
        ``p4_margin_hi_kt`` doğrusal harmanı (yüksekte geniş, alçakta dar
        hız tavanı). Faz 5: ``app_target + p5_speed_margin_kt``. Faz 0-2 ve
        bilinmeyen faz → ``None`` (müdahale yok). ``app_target_kt`` çağıranın
        verdiği yaklaşma/iniş hız hedefidir (``_approach_target_kt(4)``, kt).
        """
        eg = self._eg
        if eg is None or phase < 3 or phase > 5:
            return None
        if phase == 3:
            return app_target_kt + eg["p3_speed_margin_kt"]
        if phase == 4:
            lo_agl = eg["p4_agl_lo_ft"]
            hi_agl = eg["p4_agl_hi_ft"]
            m_lo = eg["p4_margin_lo_kt"]
            m_hi = eg["p4_margin_hi_kt"]
            if hi_agl <= lo_agl:
                margin = m_lo
            else:
                frac = saturation((agl - lo_agl) / (hi_agl - lo_agl), 0.0, 1.0)
                margin = m_lo + frac * (m_hi - m_lo)
            return app_target_kt + margin
        return app_target_kt + eg["p5_speed_margin_kt"]

    def _eg_pitch_envelope(self, phase: int, agl: float, vc: float) -> tuple[float, float, float]:
        """W12 enerji zarfı: ``(lo, hi, speed_cap_excess_fps)`` — yalnız ``_eg`` varken.

        ``_pitch_setpoint`` ve TECS (``gain_schedule``) pitch komutunun ortak
        güvenlik zarfıdır: faz 3-5 pitch alt/üst kırpımı (``_EG_DEFAULTS``),
        faz 5'te alçak irtifada ``p5_flat_agl_hi→p5_flat_agl_lo`` bandında
        ``p5_flat_theta_min_rad``'e harmanlanan alt kırpım (150 ft altında
        batış > 6 m/s go-around tetiklemesini önler) ve ``v_max`` üzerindeki
        hız aşımı (fps; hız tavanı düzeltmesi için). Sıra/kırpım matematiği
        W12 D2'den beri aynıdır (TECS dâhil tüm pitch yolları bunu kullanır;
        aksi hâlde LQR seçilen otopilot faz-4/5'te bu zarfı atlayıp dalışa
        giriyordu — KAPI 3 seed 47 go-around kök nedeni).
        """
        eg = self._eg
        assert eg is not None
        lo_key, hi_key = _EG_PHASE_CLAMP_KEYS[phase]
        lo, hi = eg[lo_key], eg[hi_key]
        if hi < lo:
            lo, hi = hi, lo
        if phase == 5:
            flat_hi = eg["p5_flat_agl_hi_ft"]
            flat_lo = eg["p5_flat_agl_lo_ft"]
            flat_min = eg["p5_flat_theta_min_rad"]
            if flat_hi > flat_lo:
                flat_frac = saturation((agl - flat_lo) / (flat_hi - flat_lo), 0.0, 1.0)
            else:
                flat_frac = 1.0
            lo_blend = flat_min + flat_frac * (lo - flat_min)
            lo = max(lo, lo_blend)
        excess_fps = 0.0
        vmax_kt = self._eg_vmax_kt(phase, agl, self._approach_target_kt(4))
        if vmax_kt is not None:
            excess_fps = max(0.0, vc - vmax_kt * KT2FPS)
        return lo, hi, excess_fps

    def _speedbrake_target_w12(
        self, phase: int, agl: float, vc: float, on_ground: bool
    ) -> float:
        """Enerji yönlendirmesi speedbrake hedefi (0..1) — yalnız ``_eg`` varken.

        Rollout'ta (yerde, havada olmuş) 1.0 (aerodinamik fren). Havada faz
        3-5'te eşik ``max(v_max + sb_margin_kt, sb_off_kt)``; bu eşiğin
        üzerindeki hız ``speedbrake_kp`` (deploy kesri/kt) ile kısılır.
        ``sb_off_kt`` altında her zaman 0 (yavaşken sürüklemeyi kapat,
        süzülmeyi yumuşat). Eşik altı → 0. ``_eg`` yoksa çağrılmaz.
        """
        if on_ground and self._was_airborne:
            return 1.0
        eg = self._eg
        if eg is None or phase < 3 or phase > 5:
            return 0.0
        vmax_kt = self._eg_vmax_kt(phase, agl, self._approach_target_kt(4))
        if vmax_kt is None:
            return 0.0
        threshold_kt = max(vmax_kt + eg["sb_margin_kt"], eg["sb_off_kt"])
        excess_kt = vc / KT2FPS - threshold_kt
        if excess_kt > 0.0:
            return min(self._gain("speedbrake_kp") * excess_kt, 1.0)
        return 0.0

    def _schedule_point(self, alt: float, vc: float) -> dict[str, float] | None:
        """``gain_schedule`` noktalarından (alt, kalibre hız) en yakınını seçer.

        Uzaklık ölçüsü ``|Δalt_ft|/5000 + |Δvc_kt|/200`` (ölçeklenmiş
        Manhattan); eşitlikte (alt, vc) sıralı ilk nokta deterministik kalır.
        Çizelge yoksa/boşsa ``None``.
        """
        schedule = self._gsched
        if not schedule:
            return None
        points = schedule.get("points")
        if not isinstance(points, list) or not points:
            return None
        best: dict[str, float] | None = None
        best_distance: float | None = None
        for point in points:
            distance = abs(alt - point["alt_ft"]) / 5000.0 + abs(vc - point["vc_kt"]) / 200.0
            if best_distance is None or distance < best_distance - 1e-12:
                best_distance = distance
                best = point
        return best

    def _update_vt_rate(self, vt: float, t: float) -> float:
        """Filtreli gerçek hava hızı türevi ``vt_dot`` (fps/sn) — yalnız TECS.

        ``_cross_rate_update`` ile aynı kalıp: gerçek geçen süre (``state["t"]``
        farkı) böler; ilk adımda ve zaman sıçramasında (t geriye ya da >0.5 sn)
        0.0'dan başlar; ham türev birinci derece alçak geçirenden (tau =
        ``_TECS_VT_RATE_TAU``) geçirilir. Yalnız ``gain_schedule`` varken
        çağrılır — eski yolda bu durum hiç dokunulmaz.
        """
        prev = self._vt_prev
        prev_t = self._vt_prev_t
        self._vt_prev = vt
        self._vt_prev_t = t
        if prev is None or prev_t is None:
            self._vt_rate = 0.0
            return 0.0
        dt_true = t - prev_t
        if dt_true <= 0.0 or dt_true > 0.5:
            self._vt_rate = 0.0
            return 0.0
        raw = (vt - prev) / dt_true
        alpha = dt_true / (_TECS_VT_RATE_TAU + dt_true)
        self._vt_rate += alpha * (raw - self._vt_rate)
        return self._vt_rate

    def _tecs_law(
        self,
        alt: float,
        vt: float,
        vc: float,
        hdot: float,
        t: float,
        alt_target: float,
        vt_target: float,
    ) -> tuple[float, float, float, float]:
        """TECS yasası: toplam enerji → pitch, enerji dağılımı → gaz (W12 D2).

        Özgül toplam enerji ``E = alt + vt²/(2g)`` (ft) ve enerji hızı
        ``Edot = hdot + vt·vt_dot/g`` (ft/sn). Hedef enerji
        ``E_ref = alt_target + vt_target²/(2g)``:

        * ``e_E = E_ref − E`` (ft; + = enerji açığı)
        * ``e_V = vt_target − vt`` (fps; + = yavaş)
        * ``e_D = e_V + k_energy·(g/vt)·e_E`` (fps; enerji dağılım hatası —
          kinetik hız hatası + toplam enerji hatasının hız-eşdeğeri payı)

        **Pitch (toplam enerji)**: ``k_alt·(alt_target − alt) − k_edot·Edot +
        k_couple·(vt − vt_target)`` — irtifa (potansiyel enerji) hatası +
        toplam enerji hızı sönümü (decelerasyonda burun yukarı, ivmelenmede
        aşağı: enerji takası) + hız hatası eşlemesi (hızlıysa hafif burun
        yukarı, yavaşsa aşağı — W9-B4'ün kaldırdığı kapı-altı burun-aşağı
        teriminin İŞARETÇE TERSİ, enerji dağılımı düzeltmesi).
        **Gaz (enerji dağılımı)**: ``e_D`` üzerinde PI (``k_dist_p``,
        ``k_dist_i``; kıskaç ``±_THR_INTEGRAL_LIMIT``) + faz itki tabanı.

        Kazançlar noktadan (``gain_schedule["point_*"]`` — LQR) ya da
        ``tecs`` bloğundan; yoksa yapısal ayarın ``fw_pitch_alt_kp``/
        ``fw_pitch_vs_kp``/``fw_throttle_kp``/``fw_throttle_ki`` kazançlarına
        düşülür. Bu metot YALNIZ ``_gsched`` varken çağrılır.

        Returns:
            (pitch_ham_rad, e_D_fps, k_dist_p, k_dist_i)
        """
        schedule = self._gsched or {}
        tecs_raw = schedule.get("tecs")
        tecs: dict[str, float] = tecs_raw if isinstance(tecs_raw, dict) else {}
        point = self._schedule_point(alt, vc)

        def pick(key: str, fallback_key: str) -> float:
            if point is not None and key in point:
                return float(point[key])
            if key in tecs:
                return float(tecs[key])
            return self._gain(fallback_key)

        k_alt = pick("k_alt", "fw_pitch_alt_kp")
        k_edot = pick("k_edot", "fw_pitch_vs_kp")
        k_dist_p = pick("k_dist_p", "fw_throttle_kp")
        k_dist_i = pick("k_dist_i", "fw_throttle_ki")
        k_energy = float(tecs.get("k_energy", _TECS_ENERGY_DEFAULTS["k_energy"]))
        k_couple = float(tecs.get("k_couple", _TECS_ENERGY_DEFAULTS["k_couple"]))
        g = _TECS_G_FTPS2
        vt_dot = self._update_vt_rate(vt, t)
        e_energy = (alt_target + vt_target * vt_target / (2.0 * g)) - (
            alt + vt * vt / (2.0 * g)
        )
        edot = hdot + vt * vt_dot / g
        e_speed = vt_target - vt
        e_dist = e_speed + k_energy * (g / max(vt, 50.0)) * e_energy
        theta_raw = (
            k_alt * (alt_target - alt)
            - k_edot * edot
            + k_couple * (vt - vt_target)
        )
        return theta_raw, e_dist, k_dist_p, k_dist_i

    def _flare_law(
        self,
        phase: int,
        agl: float,
        hdot: float,
        on_ground: bool,
        gear_up: bool,
        dt_f: float,
        vc: float = 0.0,
    ) -> tuple[bool, float]:
        """Ikiz flare yasası (W12 D2) — taban otopilot flare servosunun eşi.

        Yalnız ``autopilot_def["flare_authority"] == "twin"`` iken çağrılır.
        Faz 5, havada, takım aşağı ve alçak irtifada (``agl <
        fw_flare_pitch_engage_agl_ft``; varsayılan 45 ft) taban kapı mantığıyla
        aynı iki katmanlı latch: pencere girişinde ya dik batış (> 2.2 m/s) ya
        da yaklaşımın ilk yumuşak girişi (``_flare_used`` False) kapıyı açar;
        latch temas/pencere dışına çıkana dek tutulur.

        Servo (taban ``_BaselineAutopilot`` flare bloğuyla aynı):

        * ``sink_fps = max(0, −hdot_filt)`` (hdot LPF tau = 0.15 sn, üstel)
        * oransal pull-up ``prop = sink_fps · fw_flare_pitch_hdot_gain``
        * yavaş integral: ``err = clamp(sink_fps − sink_target, −1.5, 3.0)``;
          ``int += 0.0025·err·dt`` (kıskaç [−0.02, 0.10] rad); oransal pay üst
          sınıra (0.10 rad) dayalıysa integral DONAR (anti-windup, tabanla aynı)
        * ``theta = clamp(prop + int, −0.02, 0.10)`` rad

        **W12 ek (opt-in ``energy_guidance`` mode "w12"):** AGL zamanlı batış
        profili + PI: hedef batış ``flare_sink_fps`` ile başlar; AGL
        ``flare_sched_agl_ft`` → ``flare_sched_agl_lo_ft`` arasında doğrusal
        olarak temas batışına ``flare_td_sink_fps`` iner (temas batışı → iniş
        G sınırı ≤ 3 g). Üst == alt == 0 ise zamanlama kapalıdır (sabit
        ``flare_sink_fps``). Hız-farkındalıklı **hold-off**: ``vc >
        _approach_target_kt(5) + flare_hold_margin_kt`` iken (ve
        ``flare_hold_agl_ft`` > 0 ise ``agl ≤ flare_hold_agl_ft`` bandında)
        batış hedefi ``flare_hold_sink_fps`` (~0–1 ft/s; yer etkisinde batışı
        küçük tutup hızın temas hedefine inmesini bekle). PI çıkışı
        ``theta = clamp(flare_hold_kp·err + I, flare_theta_min_rad,
        flare_theta_max_rad)``; hold-off etkinken üst kırpım
        ``min(flare_theta_max_rad, flare_hold_theta_max_rad)``; integral
        ``flare_hold_ki·err·dt`` ile birikir, doygunlukta donar (anti-windup).
        Bu modda flare latch'i yapışkandır (pencere üstüne hafif balloon'da
        düşmez; temas/faz 5 çıkışında sıfırlanır) ve flare etkin P kazancı
        ``fw_pitch_rate_kp · kp_att = fw_flare_pitch_kp`` olur.
        ``energy_guidance`` yokken yukarıdaki eski davranış bayt-eşittir.

        Ayrıca flare etkinken pitch tutum kazancı ``fw_flare_pitch_kp /
        fw_pitch_rate_kp`` kullanılır (kaskad etkin P kazancı
        ``fw_pitch_rate_kp · kp_att = fw_flare_pitch_kp`` — taban flare
        servosunun ``-kp·(θ_s−θ) + kd·q`` yapısıyla eşdeğer; kd varsayılanı
        1.5 = taban ``kd``) ve pitch setpoint sürüklemesi ``_FLARE_SLEW_RATE``
        (0.30 rad/sn) olur. Yerde/faz 5 dışında latch, tek-atımlık bayrak ve
        integral sıfırlanır.

        Returns:
            (flare_active, theta_sp_rad)
        """
        if phase != 5 or on_ground:
            self._flare_latched = False
            self._flare_used = False
            self._flare_int = 0.0
            self._flare_err_pos = 0.0
            self._gear_flare_on = False
            self._filters.pop("flare_hdot_prev", None)
            self._filters.pop("flare_hddot", None)
            return False, 0.0
        current = self._filters.get("flare_hdot")
        if current is None:
            hdot_filt = hdot
        else:
            alpha = 1.0 - math.exp(-max(dt_f, 0.0) / _FLARE_HDOT_FILTER_TAU)
            hdot_filt = current + alpha * (hdot - current)
        self._filters["flare_hdot"] = hdot_filt
        engage_ft = (
            self._eg["flare_engage_agl_ft"]
            if self._eg is not None
            else self._gain("fw_flare_pitch_engage_agl_ft")
        )
        sink_ms = max(0.0, -hdot) * _FPS2MS
        # W12.7 göbek inişi (takım yukarı kilitli, ``flap_gear``) flare'ı:
        # ``gear_up_flare_td_sink_fps`` > 0 ise W12 flare PI'si gear-up
        # inişinde de devrededir ve temas batış hedefi bu değerdir (0 =
        # eski davranış bayt-eşit: flare kapısı gear_up'ta kapalı, pitch
        # yasası + gear-guard kullanılır — aday gövde ailesinde bu dal yer
        # etkisinde 1,5-2 fps ile süzülüp 820 s'de temas etmiyor ya da son
        # anda 5 m/s ile düşüyordu: m1520-000002/000007).
        gear_flare_td = 0.0
        if self._eg is not None:
            gear_flare_td = float(self._eg["gear_up_flare_td_sink_fps"])
        gear_flare = bool(gear_up and gear_flare_td > 0.0)
        gate_open = agl < engage_ft and (not gear_up or gear_flare)
        if gate_open and (sink_ms > _FLARE_REARM_SINK_MS or not self._flare_used):
            if not self._flare_latched:
                # W12.7 göbek inişi flare'ı: latch anındaki pitch trim
                # referansını (önceki theta_s) dondur — göbek uçuşunda trim
                # açısı çok negatif olduğundan PI çıkışı sıfır tabanlı
                # bırakılırsa ilk anda burun fırlar (süzülme/balloon).
                self._flare_theta_ff = (
                    self._theta_slew if self._theta_slew is not None else 0.0
                )
            self._flare_latched = True
        if self._eg is not None:
            # W12 enerji modu: yapışkan latch — pencere üstüne hafif balloon
            # olursa flare düşmez (hold-off sırasında hız beklenir).
            active = self._flare_latched
        else:
            active = self._flare_latched and gate_open
        if not active:
            # Pencere üstü balloon ya da kapı dışı: latch düşer; yumuşak yol
            # bayrağı TUTULUR (yeniden silahlanma dik batış şartına döner).
            self._flare_latched = False
            self._flare_int = 0.0
            self._flare_err_pos = 0.0
            self._gear_flare_on = False
            self._filters.pop("flare_hdot_prev", None)
            self._filters.pop("flare_hddot", None)
            return False, 0.0
        self._flare_used = True
        self._gear_flare_on = bool(gear_flare)
        sink_fps = max(0.0, -hdot_filt)
        sink_target = self._gain("fw_flare_pitch_sink_fps")
        hold_active = False
        if self._eg is not None:
            eg = self._eg
            # AGL zamanlı batış profili: yüksekte (AGL ≥ flare_sched_agl_ft)
            # yaklaşma batışı ``flare_sink_fps``; ``flare_sched_agl_ft`` →
            # ``flare_sched_agl_lo_ft`` arasında doğrusal olarak temas
            # batışına ``flare_td_sink_fps`` iner (temas batışı → iniş G
            # sınırı ≤ 3 g). Üst == alt == 0 ise zamanlama kapalıdır: sabit
            # ``flare_sink_fps`` (eski davranış).
            sink_target = eg["flare_sink_fps"]
            td_sink = gear_flare_td if gear_flare else eg["flare_td_sink_fps"]
            sched_hi = eg["flare_sched_agl_ft"]
            sched_lo = eg["flare_sched_agl_lo_ft"]
            if self._engine_out and not gear_flare and eg["eo_flare_sink_fps"] > 0.0:
                # W12.9: tek motorla uzun palye hızı eritip son saniyelerde
                # batışı büyütüyordu; daha geç başlayan kısa palye uçulur.
                sink_target = eg["eo_flare_sink_fps"]
                sched_hi = eg["eo_flare_sched_agl_ft"]
                sched_lo = eg["eo_flare_sched_agl_lo_ft"]
            if sched_hi > sched_lo:
                frac = saturation((agl - sched_lo) / (sched_hi - sched_lo), 0.0, 1.0)
            elif sched_hi == 0.0 and sched_lo == 0.0:
                frac = 1.0
            else:
                frac = 1.0 if agl >= sched_hi else 0.0
            sink_target = td_sink + frac * (sink_target - td_sink)
            hold_agl = eg["flare_hold_agl_ft"]
            if vc > 0.0 and not gear_flare and (hold_agl <= 0.0 or agl <= hold_agl):
                # Hold-off: hızı temas hedefi + payın üstündeyken batışı ~0 tut.
                td_target_kt = self._approach_target_kt(5)
                if vc / KT2FPS > td_target_kt + eg["flare_hold_margin_kt"]:
                    sink_target = eg["flare_hold_sink_fps"]
                    hold_active = True
        prop = sink_fps * self._gain("fw_flare_pitch_hdot_gain")
        theta_min = _FLARE_THETA_MIN_RAD
        theta_max = _FLARE_THETA_MAX_RAD
        if self._eg is not None:
            # W12 enerji modu flare/hold-off PI'si: hızlı integral + oransal
            # batış hatası (taban servo'nun yavaş integrali 0.5 ft/s hold-off
            # hedefine 6-7 sn'de zor yetişiyordu; hız düşerken alt limit
            # 150 ft'te batış >6 m/s go-around tetikliyordu).
            eg = self._eg
            theta_min = eg["flare_theta_min_rad"]
            theta_max = eg["flare_theta_max_rad"]
            if hold_active:
                # Hold-off aşırı çekişi (climb → grace kaybı) keser.
                theta_max = min(theta_max, eg["flare_hold_theta_max_rad"])
            if theta_max < theta_min:
                theta_min, theta_max = theta_max, theta_min
            hddot_term = 0.0
            if self._loop.get("flare") == "sink_pi_hddot":
                # W12 D3.3 flare hddot iç çevrimi (PD batış sönümü): hddot =
                # d(hdot)/dt (LPF tau 0.12 sn). Batış hızla kesilirken (hddot>0,
                # yüksek çekiş G'si) çekişi azaltır; rüzgâr kaymasında batış
                # artarken (hddot<0) erken burun kaldırır. Terim sıfırken eski
                # ifade bayt-eşittir.
                prev_hdot = self._filters.get("flare_hdot_prev")
                hddot_raw = 0.0
                if prev_hdot is not None and dt_f > 1e-6:
                    hddot_raw = min(max((hdot - prev_hdot) / dt_f, -80.0), 80.0)
                self._filters["flare_hdot_prev"] = hdot
                hddot_lpf = self._filter("flare_hddot", hddot_raw, dt_f, 0.12)
                hddot_term = -self._optional_gain(
                    "fw_flare_hddot_kp", float(_LOOP_PARAM_DEFAULTS["fw_flare_hddot_kp"])
                ) * hddot_lpf
            err = saturation(sink_fps - sink_target, -12.0, 12.0)
            # W12.7 gaz desteği yalnız batış planının alt bölgesinde (AGL ≤
            # flare_sched_agl_ft) birikir; üst bölgede hedef doğal yaklaşma
            # batışı (flare_sink_fps) olduğundan destek gereksiz ve ölü bant
            # çevresinde gaz titremesi/balloon üretirdi.
            sched_gate = sched_hi
            if sched_gate > 0.0 and agl <= sched_gate:
                self._flare_err_pos = max(0.0, err)
            else:
                self._flare_err_pos = 0.0
            integral = self._flare_int
            candidate = eg["flare_hold_kp"] * err + integral + hddot_term
            if not (
                (candidate >= theta_max and err > 0.0)
                or (candidate <= theta_min and err < 0.0)
            ):
                integral = saturation(
                    integral + eg["flare_hold_ki"] * err * dt_f, theta_min, theta_max
                )
            self._flare_int = integral
            theta = saturation(
                eg["flare_hold_kp"] * err + integral + hddot_term, theta_min, theta_max
            )
            if gear_flare:
                # W12.7: göbek inişi flare'ı trim referansı üzerine biner
                # (normal inişte gear_flare False → ifade bayt-eşit).
                theta = theta + self._flare_theta_ff
            return True, theta
        if prop < theta_max:
            err = saturation(
                sink_fps - sink_target,
                _FLARE_ERR_CLAMP_MIN_FPS,
                _FLARE_ERR_CLAMP_FPS,
            )
            self._flare_int = saturation(
                self._flare_int + _FLARE_INTEGRAL_GAIN * err * dt_f,
                theta_min,
                theta_max,
            )
        theta = saturation(prop + self._flare_int, theta_min, theta_max)
        return True, theta

    def step(self, state: dict, dt: float) -> dict[str, float]:
        """Tek kontrol adımını ilerletir; 6 sürülebilir kanala komut üretir.

        Zincir (dıştan içe): faz profili/hedefler → pitch guidance
        (``fw_pitch_alt_kp``/``fw_pitch_vs_kp``, faz sıkıştırmalı) → tutum
        PID'leri (roll/pitch att; yatta koşullu integral ile trim sapması
        nil'lenir) → rate PID'leri (filtreli p/q/r tahmini üzerinden) →
        mixer (kanal doygunlukları) → slew limiter. Hız hattı ayrı PI'dir
        (``fw_throttle_kp/ki``) ve faz tabanı feedforward'ının üzerine
        biner. Yatay zincir: rota PI (``fw_roll_head_ki``) + opsiyonel
        enine-iz PD (``state["cross_m"]`` gelirse L1-benzeri; gelmezse rota
        hattına düşer) + havada crab rudder trim integrali; yerde burun
        tekeri PD + yön integrali (``steer_ki``) + merkez-hat düzeltmesi
        (``steer_kcross``). Faz geçişinde lateral integraller tazelenir
        (``_lateral_phase_reset``). Komut polariteleri ampirik prob kaynaklı
        (2026-12-17): ``elevator +`` = burun AŞAĞI, ``aileron +`` = sağa
        yatış, havada ``rudder +`` = SOLA yaw, yerde ``steer +`` = sağa
        dönüş.

        W12 D2 (yalnız opsiyonel tanım alanlarıyla): ``gain_schedule`` varsa
        faz 4-5 havada pitch TECS toplam-enerji yasası (``_tecs_law``) ve gaz
        enerji-dağılımı PI'ı eski pitch/gaz yasalarının yerine geçer; en yakın
        nokta kazanımları ``tecs`` bloğunu ezer. ``flare_authority == "twin"``
        varsa faz 5 alçak irtifada taban flare servosunun eşi ``_flare_law``
        pitch setpoint'i üretir ve pitch tutum kazancı ``fw_flare_pitch_kp``
        olur. Bu iki alan yokken ``step`` BAYT-EŞİT eski davranıştadır.

        Args:
            state: Anlık durum sözlüğü; zorunlu anahtarlar ``STATE_KEYS``
                (A4'ün 100 Hz çağrısı: t, alt, agl, vt, vc, hdot, phi,
                theta, psi, phase). İsteğe bağlı ``cross_m`` (enine-iz
                hatası, m; sağ pozitif) gelirse enine-iz PD devreye girer;
                gelmezse ya da tür/değer bozuksa sessizce düşer (asla
                yükseltmez — twin_fault kilidi koruması). İsteğe bağlı
                ``gyro_p``/``gyro_q``/``gyro_r`` (rad/s) gelirse gürültülü
                tutum kanalları jiroskopla süzülür. Bilinmeyen diğer
                anahtarlar yoksayılır.
            dt: Adım süresi (saniye; 0 < dt <= 0.5).

        Returns:
            dict[str, float]: Sürülebilir kanal adları → normalize komut;
                değerler [-1, 1] (throttle [0, 1]) aralığındadır ve yalnızca
                ``COMMAND_CHANNELS`` (6 kanal) içerir. A4 tarafında
                ``_write(fdm, kanal, değer)`` ile fdm'e yazılır.

        Raises:
            TypeError: ``state`` sözlük değilse ya da bir değer sayısal değilse.
            ValueError: ``dt`` aralık dışı/sonlu değilse, zorunlu anahtar
                eksikse, bir durum değeri NaN/inf ise ya da hesap sonucu
                sonluluk kaybına uğrarsa.
        """
        if not isinstance(state, dict):
            raise TypeError(f"state sözlük olmalı; gelen: {type(state).__name__}")
        if isinstance(dt, bool) or not isinstance(dt, (int, float)):
            raise TypeError(f"dt sayısal olmalı (int/float); gelen: {dt!r}")
        dt_f = float(dt)
        if not math.isfinite(dt_f) or dt_f <= 0.0 or dt_f > 0.5:
            raise ValueError(f"dt (0, 0.5] aralığında sonlu olmalı; gelen: {dt_f!r}")
        missing = [key for key in STATE_KEYS if key not in state]
        if missing:
            raise ValueError(f"state sözlüğünde zorunlu anahtarlar eksik: {missing}")
        values: dict[str, float] = {}
        for key in STATE_KEYS:
            values[key] = _check_scalar(state[key], f"state[{key!r}]", -1e9, 1e9)

        t = values["t"]
        alt = values["alt"]
        agl = values["agl"]
        vt = values["vt"]
        vc = values["vc"]
        hdot = values["hdot"]
        phi = values["phi"]
        theta = values["theta"]
        psi = values["psi"]
        phase = min(max(round(values["phase"]), 0), PHASE_COUNT - 1)
        # W12.10: kalkıştan önce tekerlek teması (``state["wow"]``) da yer sayılır.
        # Sabit AGL eşiği gövdeye bağlıdır: evrilen gövdeler pistte 5.62-5.63
        # ft'te durup hep "havada" görünüyor, burun tekeri hiç çalışmıyordu.
        # İnişte kullanılmaz: ilk tekerlek değdiği an palye bırakılıp burun
        # piste çarpıyordu (m5032-000092, nz > 9).
        rolling = not self._was_airborne and self._read_flag(state, "wow")
        on_ground = (agl < GROUND_AGL_FT or rolling) and t > 1.0
        if agl > AIRBORNE_AGL_FT:
            self._was_airborne = True
        self._on_ground_edge(on_ground)

        self._update_rate_estimate(phi, theta, psi, t, self._read_gyro(state, phi, theta))
        p_est = self._rate_est["p"]
        q_est = self._rate_est["q"]
        r_est = self._rate_est["r"]
        # W9-B4: gürültü modunda ``_att_filt`` ön-süzgeçli açıyı taşır
        # (jitter eşiği altında ham açıya BİREBİR eşittir → temiz uçuşta
        # aşağıdaki tüm kullanımlar bayt-bayt eski davranıştadır).
        phi_ctrl = self._att_filt.get("phi", phi)
        theta_ctrl = self._att_filt.get("theta", theta)
        psi_ctrl = self._att_filt.get("psi", psi)

        heading_override = self._override.get("heading_rad")
        if heading_override is not None:
            psi_ref = heading_override
        elif self._psi_ref is None:
            psi_ref = psi  # ilk adım: pist uzantısı (rota tutuş referansı)
            self._psi_ref = psi_ref
        else:
            psi_ref = self._psi_ref
        psi_err = _wrap_pi(psi_ref - psi_ctrl)

        override_spd = self._override.get("spd_fps")
        vc_ref: float | None = None
        if _VC_LAW_ENABLED and phase >= 4 and override_spd is None:
            vc_ref = self._approach_speed_ref(vc, dt_f, phase)
        else:
            self._vc_ref = None
        if override_spd is not None:
            speed_target = override_spd
        elif vc_ref is not None:
            # W9-B4 TECS-benzeri hız/irtifa ayrımı: gaz PI'ı ve speedbrake
            # kıskacı rampalı yaklaşma-hız referansını izler. W12 S2: alt
            # güvenlik tabanı her durumda uygulanır (_approach_speed_floor_kt;
            # varsayılan 140 kt, stall bilgisi varsa max(1.30 × Vs, 90)); tek
            # kural hedefi (profil 180 → 150 kt) rampa ve speedbrake ile aynı.
            # Faz ≤3 / override / _VC_LAW_ENABLED=False yolları eski
            # _SPD_TARGETS_KT davranışındadır.
            speed_target = max(vc_ref, self._approach_speed_floor_kt() * KT2FPS)
        else:
            speed_target = self._phase_spd_kt[phase] * KT2FPS
            if phase == 1 and self._eg is not None and self._eg["climb_speed_kt"] > 0.0:
                # W12.8 tırmanış hız hedefi (opt-in; 0 → profil hedefi, bayt-eşit).
                speed_target = self._eg["climb_speed_kt"] * KT2FPS
        cross_m = self._read_cross_m(state)
        cross_rate = self._cross_rate_update(cross_m, t) if cross_m is not None else 0.0
        psi_err_filt = self._filter("psi_err", psi_err, dt_f, _ERR_FILTER_TAU)
        gear_up = self._read_gear_up(state)
        self._engine_out = self._read_flag(state, "engine_out")
        theta_sp = self._pitch_setpoint(
            phase, alt, agl, vc, hdot, on_ground, gear_up, dt_f=dt_f
        )
        # W12 D2: ikiz flare yasası — YALNIZ flare_authority == "twin" bayrağı
        # varken çağrılır; bayrak yoksa bu blok hiç çalışmaz (eski yol bayt-eşit).
        flare_active = False
        if self._flare_twin:
            flare_active, theta_flare = self._flare_law(
                phase, agl, hdot, on_ground, gear_up, dt_f, vc
            )
            if flare_active and "pitch_rad" not in self._override:
                theta_sp = theta_flare
        # W12 D2: TECS + kazanç çizelgesi — YALNIZ gain_schedule varken ve
        # faz >= 4 havada devrede; çizelge yoksa yeni duruma hiç dokunulmaz
        # (mevcut pitch/gaz yasaları bayt-eşit eski davranıştadır).
        tecs: tuple[float, float, float, float] | None = None
        # W12 D3.2: enerji yönlendirmesi varken faz-5 alçak irtifada (AGL <
        # p5_flat_agl_hi_ft) TECS pitch/gaz yasası devre dışıdır: W12 irtifa
        # yasası (sığlaştırma harmanı + hız tavanı + düşük-hız itki desteği)
        # devralır. TECS faz-5'te alt hedefi 0'a k_alt≈0.00135 rad/ft ile
        # dalıp 200 ft'te ~10 m/s batışa giriyordu; W12 zarfı yalnız kırpım
        # olarak uygulandığında bile batış 150 ft'te > 6 m/s kalıp sink_rate
        # go-around tetikliyordu (m1522-000008 vb.). LQR faz-4'te (yaklaşma,
        # yüksek AGL) etkin kalır.
        tecs_low_agl = (
            self._eg is not None
            and phase == 5
            and agl < self._eg["p5_flat_agl_hi_ft"]
        )
        if (
            self._gsched is not None
            and phase >= 4
            and not on_ground
            and not flare_active
            and "pitch_rad" not in self._override
            and not (phase == 5 and gear_up and "alt_ft" not in self._override)
            and not tecs_low_agl
        ):
            alt_target_tecs = self._override.get("alt_ft", self._phase_alt_ft[phase])
            theta_raw_tecs, e_dist, k_dist_p, k_dist_i = self._tecs_law(
                alt, vt, vc, hdot, t, alt_target_tecs, speed_target
            )
            lo_tecs, hi_tecs = _THETA_CLAMP[phase]
            theta_tecs = min(max(theta_raw_tecs, lo_tecs), hi_tecs)
            if (
                self._eg is not None
                and phase in _EG_PHASE_CLAMP_KEYS
                and "alt_ft" not in self._override
            ):
                # W12 D3.2: LQR/TECS pitch komutu da W12 enerji zarfına tabidir
                # (p4/p5 kırpımı + faz-5 sığlaştırma + hız tavanı düzeltmesi).
                # Zarf atlanınca TECS faz 5'te alt hedefi 0'a dalıp 16 m/s
                # batışa giriyor ve 150-100 ft arasında sink_rate go-around
                # tetikliyordu (KAPI 3 seed 47: 52/400 go-around, hepsi bu).
                lo_eg, hi_eg, excess_fps = self._eg_pitch_envelope(phase, agl, vc)
                theta_tecs = min(max(theta_tecs, lo_eg), hi_eg)
                if excess_fps > 0.0:
                    correction = min(
                        self._eg["speed_cap_kp"] * excess_fps,
                        self._eg["speed_cap_max_rad"],
                    )
                    theta_tecs = min(theta_tecs + correction, hi_eg)
            if vc < 160.0 * KT2FPS:  # stall dalış koruması (faz >= 4)
                theta_tecs = max(theta_tecs, -0.02)
            theta_sp = theta_tecs
            tecs = (theta_tecs, e_dist, k_dist_p, k_dist_i)
        # Pitch setpoint sürüklemesi: taban otopilotun kanıtlanmış theta_s
        # yumuşatması (faz/flare mikro-geçişlerinde ani burun komutunu keser;
        # flare penceresindeki pencere-batışını GA eşiği altına indirir).
        slew_rate = (
            _FLARE_SLEW_RATE
            if flare_active
            else (
                _THETA_SLEW_RATE_FLARE
                if phase == 5 and agl < _THETA_FLARE_AGL_FT
                else _THETA_SLEW_RATE
            )
        )
        if self._theta_slew is None:
            self._theta_slew = theta_sp  # ilk adım: soğuk rampa yok
        else:
            delta = theta_sp - self._theta_slew
            max_delta = slew_rate * dt_f
            self._theta_slew += min(max(delta, -max_delta), max_delta)
        theta_sp = self._theta_slew
        phi_sp = self._roll_setpoint(
            psi_err, on_ground, dt_f, psi_err_filt, cross_m, cross_rate
        )

        # --- attitude_ctrl: tutum hatası → rate setpoint (koşullu integral) ---
        att_err = phi_sp - phi_ctrl
        att_err_filt = self._filter("att_err", att_err, dt_f, _ERR_FILTER_TAU)
        kp_att = self._gain("fw_roll_att_kp")
        ki_att = self._gain("fw_roll_att_ki")
        att_unclamped = kp_att * att_err + ki_att * self._integrals.get("roll_att", 0.0)
        att_i = self._integrate(
            "roll_att",
            att_err_filt,
            dt_f,
            _ATT_INTEGRAL_LIMIT,
            freeze=abs(att_unclamped) >= _RATE_SP_LIMIT,
        )
        p_sp = saturation(
            kp_att * att_err + ki_att * att_i,
            -_RATE_SP_LIMIT,
            _RATE_SP_LIMIT,
        )
        kp_pitch_att = self._gain("fw_pitch_att_kp")
        if flare_active:
            # Kaskad etkin P: fw_pitch_rate_kp × kp_att = fw_flare_pitch_kp
            # (taban flare servosu -kp·(θ_s−θ) + kd·q ile eşdeğer kazanç).
            kp_pitch_att = self._gain("fw_flare_pitch_kp") / max(
                self._gain("fw_pitch_rate_kp"), 1e-6
            )
        q_sp = saturation(
            self._pid(
                "pitch_att",
                theta_sp,
                theta_ctrl,
                kp_pitch_att,
                self._gain("fw_pitch_att_ki"),
                dt_f,
                _ATT_INTEGRAL_LIMIT,
            ),
            -_RATE_SP_LIMIT,
            _RATE_SP_LIMIT,
        )
        r_sp = saturation(self._gain("fw_yaw_head_kp") * psi_err, -_YAW_SP_LIMIT, _YAW_SP_LIMIT)

        # --- rate_ctrl: rate hatası → yüzey komutu (polariteler prob kaynaklı) ---
        aileron_raw = self._pid(
            "roll_rate",
            p_sp,
            p_est,
            self._gain("fw_roll_rate_kp"),
            0.0,
            dt_f,
            _RATE_INTEGRAL_LIMIT,
        )
        aileron_limit = _AILERON_LIMIT[phase]
        if phase == 0 and agl < _AILERON_TAKEOFF_AGL_FT:
            aileron_limit = min(aileron_limit, _AILERON_TAKEOFF_LIMIT)
        aileron = saturation(aileron_raw, -aileron_limit, aileron_limit)
        pitch_rate_ki = (
            self._optional_gain(
                "fw_pitch_rate_ki", float(_LOOP_PARAM_DEFAULTS["fw_pitch_rate_ki"])
            )
            if self._loop.get("pitch_rate") == "pi"
            else 0.0
        )
        elevator_raw = self._pid(
            "pitch_rate",
            q_sp,
            q_est,
            self._gain("fw_pitch_rate_kp"),
            pitch_rate_ki,
            dt_f,
            _RATE_INTEGRAL_LIMIT,
        )
        elevator_cmd = -elevator_raw
        if _ELEVATOR_FILTER_TAU > 0.0:
            elevator_cmd = self._filter(
                "elevator_lpf", elevator_cmd, dt_f, _ELEVATOR_FILTER_TAU
            )
        elevator = saturation(elevator_cmd, -_ELEVATOR_LIMIT, _ELEVATOR_LIMIT)
        rudder_rate = self._pid(
            "yaw_rate",
            r_sp,
            r_est,
            self._gain("fw_yaw_rate_kp"),
            0.0,
            dt_f,
            _RATE_INTEGRAL_LIMIT,
        )
        # Crab trim integrali: r-hatasını (filtreli) yalnız rota-tutuş
        # bandında biriktirir (pinned rudder davranışı büyük hatada
        # değişmez; trim ofseti taşıyan rudder P-only dengede nil'lenemez —
        # bkz. DEFAULT_GAINS notu).
        crab_err = r_sp - r_est
        crab_err_filt = self._filter("crab_err", crab_err, dt_f, _ERR_FILTER_TAU)
        ki_yaw = self._gain("fw_yaw_rate_ki")
        crab_unclamped = -(rudder_rate + ki_yaw * self._integrals.get("yaw_crab", 0.0))
        crab_i = self._integrate(
            "yaw_crab",
            crab_err_filt,
            dt_f,
            _YAW_INTEGRAL_LIMIT,
            freeze=on_ground
            or abs(psi_err) > _CRAB_TRIM_BAND
            or abs(crab_unclamped) >= _RUDDER_LIMIT,
        )
        rudder_air = saturation(
            -(rudder_rate + ki_yaw * crab_i), -_RUDDER_LIMIT, _RUDDER_LIMIT
        )
        # Yerde yön PI + merkez-hat: zayıf steer_kp'ye karşı integral burun
        # tekeri otoritesini trim eder; doyumda donar (anti-windup).
        # NPFG ayrımı (havada N vakasının yerde karşılığı): cross_m gelip
        # uçak yerdeyken psi integrali DONAR — merkez hattı tutmak için
        # gereken kalıcı burun-tekeri açısı meşrudur; kalıcı yanal itkini
        # enine-iz integrali nil'ler. İkisi birlikte koşarsa psi-PI crab
        # açısını kovalayıp cross'u sonsuza kaçırmaktadır (sentetik Q
        # vakası: 19 m'e kaçış; integral donunca dengede 0 m).
        steer_pd = (
            self._gain("steer_kp") * psi_err
            - self._gain("steer_kd") * r_est
            - (self._gain("steer_kcross") * cross_m if cross_m is not None else 0.0)
        )
        ki_steer = self._gain("steer_ki")
        steer_i_prev = self._integrals.get("steer_ground", 0.0)
        xtk_i: float | None = None
        if cross_m is not None and on_ground:
            cross_lpf = self._filter("steer_cross", cross_m, dt_f, _ERR_FILTER_TAU)
            ki_xtk = self._gain("steer_kcross_ki")
            steer_unclamped = (
                steer_pd
                + ki_steer * steer_i_prev
                - ki_xtk * self._integrals.get("steer_xtk", 0.0)
            )
            xtk_i = self._integrate(
                "steer_xtk",
                cross_lpf,
                dt_f,
                _STEER_XTK_INTEGRAL_LIMIT,
                freeze=abs(steer_unclamped) >= _STEER_LIMIT,
            )
            steer_unclamped = steer_pd + ki_steer * steer_i_prev - ki_xtk * xtk_i
        else:
            steer_unclamped = steer_pd + ki_steer * steer_i_prev
        steer_i = self._integrate(
            "steer_ground",
            psi_err_filt,
            dt_f,
            _STEER_INTEGRAL_LIMIT,
            freeze=not on_ground
            or xtk_i is not None
            or abs(steer_unclamped) >= _STEER_LIMIT,
        )
        steer_term = (
            steer_pd
            + ki_steer * steer_i
            - (self._gain("steer_kcross_ki") * xtk_i if xtk_i is not None else 0.0)
        )
        steer = saturation(steer_term, -_STEER_LIMIT, _STEER_LIMIT)

        # --- hız hattı: faz tabanı + hız PI ---
        throttle_base = self._throttle_base(phase, t, agl, vc, alt)
        if phase == 0 and override_spd is None:
            # Faz 0 KALKIS: hız hedefi kullanılmaz (rampa yasası — bkz.
            # _SPD_TARGETS_KT notu). Hız PI'ı kapatılmazsa 180 kt'lik faz-0
            # hedefi kalkış rampasını kısıp uçağı yerde 180 kt'de tutuyor,
            # rotasyon hızına (F-16 modelinde ~210 kt) çıkmasını engelliyordu
            # → t=40 s faz 1 geçişi yerde/5 ft AGL'de yakalıyor, takım
            # toplanınca gövde yere çöküp nz sıçraması (4.4-5.3 g) üretiyordu
            # (W7-C1). Rampa tabanı tek başına tam askeri güce çıkar
            # (Gen-0 taban otopilotuyla aynı davranış); açık speed_fps
            # override'ı verildiyse PI yine çalışır.
            throttle = saturation(throttle_base, 0.0, _THR_MIL)
        else:
            if tecs is not None:
                # W12 D2 TECS: gaz = enerji dağılımı hatası e_D üzerinde PI
                # (ayrı integral slotu "tecs_throttle"; eski yol dokunulmaz).
                e_dist = tecs[1]
                k_dist_p = tecs[2]
                k_dist_i = tecs[3]
                integral = saturation(
                    self._integrals.get("tecs_throttle", 0.0) + e_dist * dt_f,
                    -_THR_INTEGRAL_LIMIT,
                    _THR_INTEGRAL_LIMIT,
                )
                self._integrals["tecs_throttle"] = integral
                throttle_pi = k_dist_p * e_dist + k_dist_i * integral
            else:
                throttle_pi = self._pid(
                    "throttle",
                    speed_target,
                    vt,
                    self._gain("fw_throttle_kp"),
                    self._gain("fw_throttle_ki"),
                    dt_f,
                    _THR_INTEGRAL_LIMIT,
                )
            throttle = saturation(throttle_base + throttle_pi, 0.0, _THR_MIL)
        if (
            self._loop.get("speed") == "pi_accel"
            and phase in (4, 5)
            and not on_ground
            and override_spd is None
        ):
            # W12 D3.3 hız çevrimi: PI + ivme ileri beslemesi. vt_dot LPF'li
            # sonlu farkla (tau 0.20 sn) kestirilir; yavaşlarken (vt_dot<0)
            # gaz önceden artırılır (rüzgâr kayması önsezisi), hızlanırken
            # kısılır. ``-fw_throttle_accel_ff·vt_dot``, kıskaç ±0.30.
            prev_vt = self._filters.get("accel_vt_prev")
            prev_vt_t = self._filters.get("accel_vt_prev_t")
            self._filters["accel_vt_prev"] = vt
            self._filters["accel_vt_prev_t"] = t
            vt_dot_raw = 0.0
            if prev_vt is not None and prev_vt_t is not None:
                dt_true = t - prev_vt_t
                if 0.0 < dt_true <= 0.5:
                    vt_dot_raw = min(max((vt - prev_vt) / dt_true, -80.0), 80.0)
            vt_dot_lpf = self._filter("accel_vt_dot", vt_dot_raw, dt_f, 0.20)
            accel_ff = -self._optional_gain(
                "fw_throttle_accel_ff",
                float(_LOOP_PARAM_DEFAULTS["fw_throttle_accel_ff"]),
            ) * vt_dot_lpf
            accel_ff = min(max(accel_ff, -0.30), 0.30)
            throttle = saturation(throttle + accel_ff, 0.0, _THR_MIL)
        if (
            self._eg is not None
            and phase == 5
            and not on_ground
            and override_spd is None
        ):
            # W12 D3.2 düşük-hız itki desteği: rüzgâr kayması/flare çekişiyle
            # hız (yaklaşma hedefi + pay) altına inince gaz oransal artırılır
            # (hız tavanı korumasının aynadaki eşi). Yokken şiddetli shear'lı
            # inişlerde uçak flare'da ~140 kt'ye düşüp 15° burunla "mush"
            # oluyor ve 3-5 g sert iniş üretiyordu (m145-000011,
            # m1041-000012, m1044-000010). 0 = kapalı → eski davranış bayt-eşit.
            low_speed_target_fps = (
                speed_target + self._eg["low_speed_thr_margin_kt"] * KT2FPS
            )
            deficit_kt = (low_speed_target_fps - vt) / KT2FPS
            if deficit_kt > 0.0:
                throttle = min(
                    _THR_MIL,
                    throttle + self._eg["low_speed_thr_kp"] * deficit_kt,
                )
            if self._flare_latched and self._eg["flare_thr_sink_kp"] > 0.0:
                # W12.7: flare'da batış hedefin üzerindeyken gaz desteği —
                # ağır/tek-motorlu gövdelerde hız düşüp alfa sınırlayıcısı
                # flare yetkisini kısarken itki enerji açığını kapatır
                # (açıkken 0.5 ft/s ölü bant; 0 = kapalı → eski davranış).
                excess_fps = max(0.0, self._flare_err_pos - 0.5)
                if excess_fps > 0.0:
                    throttle = min(
                        _THR_MIL,
                        throttle + self._eg["flare_thr_sink_kp"] * excess_fps,
                    )

        if (
            self._eg is not None
            and phase == 0
            and not on_ground
            and override_spd is None
            and self._eg["takeoff_vc_cap_kt"] > 0.0
        ):
            # W12.8 kalkış hız tavanı (opt-in; 0 = kapalı → bayt-eşit).
            # Faz 0 gaz yasası hıza bakmadan 40 sn tam askeri güçte kalıyordu:
            # iki motorlu taban 2300 ft'te ~580 KCAS'a hızlanıp (tırmanış hedefi
            # 350 kt) fazla enerjiyi faz 1'de sürüklemeyle yakıyordu. Tavanın
            # üstünde gaz ``takeoff_vc_cap_band_kt`` bandında sıfıra iner.
            band_fps = max(1.0, self._eg["takeoff_vc_cap_band_kt"]) * KT2FPS
            over_fps = vc - self._eg["takeoff_vc_cap_kt"] * KT2FPS
            if over_fps > 0.0:
                throttle = min(
                    throttle,
                    _THR_MIL * saturation(1.0 - over_fps / band_fps, 0.0, 1.0),
                )

        # Speedbrake kıskacı gaz PI'ıyla AYNI yaklaşma hızı hedefini izler
        # (W9-B4): faz 4-5'te kazancın kıskanmış/tabanlı durağan hedefi
        # (rampalı vc_ref değil — faz-4 girişinde freni geri çekmemesi için,
        # bkz. _approach_speed_target_fps); diğer yollarda eski
        # _SPD_TARGETS_KT / override hedefi bayt-bayt korunur.
        sb_speed_target = (
            self._approach_speed_target_fps(phase)
            if vc_ref is not None
            else speed_target
        )
        sb_target = self._speedbrake_target(phase, vc, on_ground, sb_speed_target)
        if self._eg is not None:
            # W12 enerji modu: hız tavanına bağlı speedbrake (faz 3-5, alt
            # eşik altında kapalı); blok yoksa yukarıdaki eski hedef bayt-eşit.
            sb_target = self._speedbrake_target_w12(phase, agl, vc, on_ground)
            if self._gear_flare_on:
                # W12.7: göbek inişi flare'ında hız freni açık kalır — CLsb
                # kaldırma desteği kesilirse (hız < eşik) uçak son anda düşer.
                sb_target = 1.0
        # W12.6 yerde aerodinamik rudder (opt-in; ``ground_rudder_kt`` = 0 →
        # eski davranış bayt-eşit: yerde rudder tam 0). Tek motor kaybıyla
        # kalkışta (m145-000006, %50 itki asimetrisi) burun tekeri tek başına
        # yönü tutamıyordu: uçak 20 s'de 47° yana dönüp 2,3 km sapıyor, İNİS'te
        # ``|cross| > GA_DEVIATION_M`` → go-around oluyordu. Eşik üstünde hava
        # rudderi (r_sp = fw_yaw_head_kp·psi_err) yerde de devrede kalır.
        ground_rudder = (
            self._eg is not None
            and on_ground
            and self._eg["ground_rudder_kt"] > 0.0
            and vc >= self._eg["ground_rudder_kt"] * KT2FPS
        )
        rudder = rudder_air if (not on_ground or ground_rudder) else 0.0
        steer_out = steer if on_ground else 0.0

        targets: dict[str, float] = {
            "fcs/throttle-cmd-norm": throttle,
            "fcs/elevator-cmd-norm": elevator,
            "fcs/aileron-cmd-norm": aileron,
            "fcs/rudder-cmd-norm": rudder,
            "fcs/steer-cmd-norm": steer_out,
            "fcs/speedbrake-cmd-norm": sb_target,
        }
        output: dict[str, float] = {}
        for channel, target in targets.items():
            if not math.isfinite(target):
                raise ValueError(
                    f"komut hesabı sonluluk kaybına uğradı: {channel!r} → {target!r}"
                )
            value = slew_limiter(
                self._prev_cmds.get(channel, 0.0),
                target,
                _SLEW_RATES[channel],
                dt_f,
            )
            value = saturation(value, -1.0, 1.0)
            self._prev_cmds[channel] = value
            output[channel] = value
        # Takma ad (aliasing) kuralı: döndürülen sözlük hiçbir dahili durumla
        # aynı nesne OLAMAZ. ``_last_cmds`` bağımsız kopyadır; ``reset()``
        # dahili sözlüğü temizlediğinde çağıranın elindeki son komutlar
        # bozulmamalıdır (A10 hata kaydı: step↔_last_cmds aliasing).
        self._last_cmds = dict(output)
        return output

    def calibrate(self, px4_summaries: list[dict]) -> dict:
        """İkizi gerçek PX4 sonuçlarına hizalar (Faz 1 kalibrasyonuna kadar stub).

        plan.md §10 risk 3: ikiz ile gerçek PX4 arasında sadakat farkı
        kalabilir; her nesilde ``flight_summary.json`` özetlerinden (A4/A6
        üretimi) ikiz–gerçek fark ölçülür ve kazançlar hizalanır.
        Steady-state'te bu adım A4 Tier-2 koşumuyla paralel koşar
        (plan.md §14.5). Dönüş sözlüğünün biçimi (fark metrikleri +
        hizalanan kazanç raporu) Faz 1'de kilitlenecektir.

        Args:
            px4_summaries: Gerçek PX4 koşumlarının görev özetleri.

        Returns:
            dict: Kalibrasyon raporu (Faz 1'de).

        Raises:
            NotImplementedError: Faz 1 kalibrasyonuna kadar bilinçli stub.
        """
        raise NotImplementedError("Faz 1 kalibrasyonunda etkinleşir")
