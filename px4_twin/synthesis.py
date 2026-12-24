"""Otopilot sentezi (W12 D2 A2) — yapısal ayar + LQR/TECS + marj denetimi.

Plan: ``docs/w12_duzeltme_plani_5_ajan.md`` §4 (ortak arayüz) ve §5 D2 A2.
Tek giriş noktası :func:`synthesize_autopilot`:

    synthesize_autopilot(aircraft_def, base_autopilot, *, weights=None, seed=0)

İki aşama, aynı parça havuzu (``runner_jsbsim.segments.run_segment``:
``descent`` + ``flare``) üzerinde değerlendirilir; Aşama 2 ancak Aşama 1'i
AYNI havuzda geçerse varsayılan olur (plan §9 kararı: önce yapısal ayar, LQR
ancak onu geçerse):

**Aşama 1 — yapısal ayar.** İki parametre kümesi birlikte aranır:

1. **W12 enerji/iniş yönlendirmesi** (``ENERGY_PARAMS``, 13 parametre;
   ``autopilot_def["energy_guidance"]`` bloğuna yazılır, aşağıya bakın;
   bantlar ``_EG_BOUNDS``): ``flare_td_sink_fps``, ``p5_speed_margin_kt``,
   ``flare_hold_kp``, ``flare_hold_ki``, ``flare_sched_agl_ft``,
   ``flare_sched_agl_lo_ft``, ``flare_sink_fps``, ``flare_engage_agl_ft``,
   ``p5_theta_max_rad``, ``p4_theta_min_rad``, ``p4_margin_lo_kt``,
   ``p4_margin_hi_kt``, ``speed_cap_max_rad`` (W12 D3.1: AGL zamanlı batış
   profili üçlüsü eklendi; ``flare_hold_margin_kt`` sabit 100 kt).
2. **Eski 14 pitch/gaz/yatış/flare kazanımı** (``DEFAULT_GAINS``'ten; listesi
   aşağıdaki ``STRUCTURED_PARAMS``):

   * pitch (5): ``fw_pitch_alt_kp``, ``fw_pitch_vs_kp``, ``fw_pitch_att_kp``,
     ``fw_pitch_att_ki`` (varsayılan 0 → toplamsal adım), ``fw_pitch_rate_kp``
   * gaz (2): ``fw_throttle_kp``, ``fw_throttle_ki``
   * yatış/enine-iz (3): ``fw_roll_att_kp``, ``fw_roll_rate_kp``, ``fw_roll_xtk_kp``
   * flare (4): ``fw_flare_pitch_kp``, ``fw_flare_pitch_hdot_gain``,
     ``fw_flare_pitch_sink_fps``, ``fw_flare_pitch_engage_agl_ft``

(``fw_roll_xtk_ki`` varsayılan 1e-5 ile yaklaşma/flare segmentlerinde etkisiz
kaldığından; ``fw_roll_head_*/fw_roll_xtk_kd/fw_yaw_*/steer_*/speedbrake_kp``
set dışı bırakıldı — pitch/gaz/yatış/flare 14 parametre bütçesi.)

Arama deterministik tohumlu koordinat inişidir (``random.Random(seed)``
eski kazanım sırasını ve ilk yönleri belirler; aday değeri yalnız fonksiyondur,
duvar saati karar vermez): öncelik sırası önce sabit sıralı ``ENERGY_PARAMS``
(13), sonra tohumla karıştırılmış ``STRUCTURED_PARAMS`` (14); 1. süpürme
her parametre × ± adım, 2. süpürme yalnız 1. süpürmede iyileşen parametreler ×
yarım adım (bütçe kalırsa). Parça havuzu (``_tuning_pool``; W12 D3.1 sensor
gürültüsü genişletmesi): ``gen_mission_scenarios(20, seed=1000 + (seed mod
1000))`` içinden **2 sabit descent** (3: ağır ~12 t + 20 kt rüzgâr + shear +
cg_shift; 4: hafif + sensor_noise 1.0) + **1 sensor_noise descent** (uygun
onset approach/descent/cruise arasından approach öncelikli, en yüksek
severity; yoksa indeks 3'ün ``sensor_noise/approach/0.6`` klonu) + **2 sabit
flare** (4: gürültülü; 10: ağır ~12 t + rüzgârlı) + **kalan en güçlü
sensor_noise flare** (varsa; onset farkına bakılmaz — ``run_segment``
gürültüyü faz kapısı olmadan tüm parçaya uygular). Böylece her tohumda 3
descent + 3 flare (6 parça çağrısı/aday): seed 0 → 1000: descent [3, 4, 9],
flare [4, 10, 11]; seed 5 → 1005: descent [3, 4, 19], flare [4, 10, 9];
eklenen gürültü senaryoları havuzdaki kullanılmamış indekslerden seçilir
(aynı senaryo iki kez SAYILMAZ; indeks 4 D2'den beri hem descent hem flare
listesindedir). count=20 ŞARTTIR: senaryo üreticisi sayıya göre farklı dizilim
üretir (count=4'ün senaryoları tam görev havuzuyla aynı değildir). Descent
faz 3→5 uçup iner (~2,1–2,7 sn), flare hızlıdır (~0,2 sn sıcak süreçte).
Önbellek tam (kazanımlar + enerji bloğu) anahtarıyla çalışır; taban = bir aday
(6 çağrı). Parça çağrısı bütçesi ``SEGMENT_CALL_BUDGET = 108``: bir adaylık
pay (6, ``per_move``) yapısal marj onarımının havuz değerlendirmesi için
ayrılır → arama bütçesi 102 (17 aday); toplam ``stage1.segment_calls`` ≤ 108;
duvar süresi ~115–135 sn (``elapsed_s``).
Parametre kutuları DAR GÜVENLİ BANTLARDIR (``_PARAM_BOUNDS``: pitch/yatış
±%25–40, throttle 0.5×–2×, flare batış hedefi yalnız yukarı ≥3.0 ft/s, pitch
tutum integrali ≤0.01; ``_EG_BOUNDS``: enerji bloğu kutuları): geniş bantlı
arama parça vekilinde iyileşirken tam görevde varsayılan uçakta hard_landing
üretiyordu (39/40 → 31/40); dar bantlarla sağlam taban korunur.

Amaç fonksiyonu (küçük daha iyi) — ``weights`` anahtarları ve VARSAYILANLARI:

==========================  ======  ============================================
anahtar                     varsay. segment alanı / anlamı
==========================  ======  ============================================
``td_speed_error_kt``       1.0     |td_speed_error_kt| (kt; temas hızı hatası)
``sink_rate_ms``            3.0     sink_rate_ms (m/s; temas batışı; 3 m/s sınırı)
``speed_track_rms_kt``      0.2     speed_track_rms_kt (kt; 100 kt RMS = 20 puan)
``alt_track_rms_ft``        0.005   alt_track_rms_ft (ft; 1000 ft RMS = 5 puan)
``control_saturation_frac`` 2.0     control_saturation_frac (0..1 doygunluk)
``outcome_fail``            25.0    segment ``ok``/``outcome_ok`` değilse ceza
``no_touchdown``            60.0    ``touchdown`` False ya da ``crashed`` ise ek ceza
``hard_landing``            25.0    ``max_g_land > 3.0`` (g) ise ek ceza (D3.1)
==========================  ======  ============================================

``weights`` verilirse varsayılanların üzerine merge edilir (0 = kapat);
varsayılanda olmayan anahtarlar ilgili segment özet alanına doğrusal ağırlık
olarak uygulanır (ör. ``fuel_per_nm_kg``). Girdi doğrulaması: sözlük,
anahtarlar dizge, değerler sonlu ve ≥ 0 (bool/negatif → ``ValueError`` /
``TypeError``). Aynı ağırlıklar sensor_noise parçaları dahil her parçaya
uygulanır (gürültülü parçada sert iniş aynı ``outcome_fail`` +
``hard_landing`` + ``sink_rate_ms`` cezalarını alır).

**Aşama 2 — LQR + TECS.** ``runner_jsbsim.linear.linearize_aircraft`` ile
5 noktada (``LINEAR_POINTS``: 8000/6000/3000/1500/500 ft, 300→160 kt yaklaşma
zarfı; 22000 ft seyir noktası dahil edilmez — gerekçe ``LINEAR_POINTS``
yorumunda) enine-boyuna indirgenmiş (pitch ekseni) A/B matrisleri alınır,
``scipy.linalg.solve_continuous_are`` ile sürekli LQR çözülür (Q/R sabitleri
``LQR_Q``/``LQR_R``). Nokta başına kazançlar ``autopilot_def["gain_schedule"]``
bloguna yazılır (autopilot_def.schema.json v1.1.0: üst düzey anahtar → sayı
sözlüğü; TÜM değerler sayısal, kayıpsız tur):

* ``point_<i>`` → ``alt_ft``, ``vc_kt``, ``mach``, ``trim_theta_rad``,
  ``trim_elevator``, ``trim_throttle`` (varsa), ``k_alt`` (rad/ft; LQR irtifa
  kazancı / pitch kazancı oranı), ``k_edot`` (rad/(ft/s); enerji hızı sönümü,
  LQR hız/pitch oranı; yoksa Aşama 1 ``fw_pitch_vs_kp``), ``k_dist_p``
  (cmd/fps; LQR gaz/hız kazancı), ``k_dist_i`` (Aşama 1 ``fw_throttle_ki``),
  ``k_elev_<durum>`` / ``k_thr_<durum>`` (ham LQR kazançları), ``gain_margin_db``
  ve ``phase_margin_db`` (o noktanın en dar marjı).
* ``tecs`` → ``k_energy`` (0.35), ``k_couple`` (0.0004), ``k_alt``,
  ``k_edot``, ``k_dist_p``, ``k_dist_i`` (Aşama 1 ayarlı kazançları; nokta
  alanı yoksa TECS bunları kullanır).

Controller (``px4_twin/controller.py``) ``gain_schedule`` görüldüğünde faz ≥ 4
havada TECS yasasını uygular: ``E = alt + V²/(2g)``, ``Edot = hdot + V·Vdot/g``,
``e_D = e_V + k_energy·(g/V)·e_E``; pitch = toplam enerji hızı + irtifa
(potansiyel enerji) geri beslemesi, gaz = enerji dağılımı hatası ``e_D``
üzerinde PI. En yakın nokta ``|Δalt|/5000 + |Δvc|/200`` ile seçilir ve
noktanın ``k_alt/k_edot/k_dist_p/k_dist_i`` değerleri ``tecs`` bloğunu ezer.
``gain_schedule`` yoksa controller bayt-eşit eski yoldadır.

**Marj şartı (W12 D3.1: SEÇİLEN otopilot için).** Her doğrusallaştırma
noktasında kazanç marjı ≥ **6 dB** ve faz marjı ≥ **45°** aranır
(``MARGIN_GM_MIN_DB`` / ``MARGIN_PM_MIN_DEG``; 10⁻³–10³ rad/s logaritmik
ızgara, ``_loop_margins``; geçiş yoksa sentinel: kazanç 100 dB, faz 180°;
nokta marjı iki kanalın en darıdır). İki marj bloğu ayrı hesaplanır ve
raporlanır:

* **``stage1_margins`` (structured → uçan yapısal yasalar):**
  ``_structured_point_margins`` uçan yapısal otopilotun doğrusal modelini
  kurar (pitch alt/vs dış döngüsü + W12 hız tavanı, pitch tutum/rate kaskadı
  ``fw_pitch_att_kp/ki`` + ``fw_pitch_rate_kp`` + komut LPF τ=0.08 sn, gaz PI
  ``fw_throttle_kp/ki``; tesis A/B'si doğrusallaştırmadan). Kanal marjı
  döngü-tesis-girişi kesilerek (diğer kanal kapalı), dönüş oranı
  ``L(jω) = −c (jωI − A_open)⁻¹ b_inj``; kapalı çevrim kararlı olmalı.
  Structured marjlar geçmiyorsa ``_repair_structured_gains`` kazanımları
  güvenli bant içinde deterministik aday sırasıyla düzeltir (ör. gaz kanalı
  PM 31–34° < 45° → ``fw_throttle_kp`` 0.001→0.002; bant üst sınırı,
  eşikler gevşetilmez), onarılan aday havuzda bir kez değerlendirilir
  (``stage1.margin_repair``: değişen kazanımlar, önce/sonra amaç ve marj);
  geçen aday yoksa ``ok=False`` + gerekçe.
* **``stage2_margins`` (LQR → ``gain_schedule``):** indirgenmiş döngü kazancı
  ``L(jω) = K (jωI − A)⁻¹ B`` (elevator ve gaz kanalları) LQR kazancıyla.

**Seçim ve ``ok``.** ``method = "lqr"`` ancak ``stage2_margins`` tüm
noktalarda geçer, LQR tasarımı en az bir noktada başarılı olur ve LQR adayı
aynı parça havuzunda Aşama 1'den (onarılmış haliyle) KESİN daha düşük amaç
değeri verirse seçilir; aksi halde ``method = "structured"`` (Aşama 1 sonucu
döner; gerekçe ``reasons``'ta, ``stage2`` her iki durumda da raporlanır).
Dönüşte ``margins`` = **seçilen yöntemin** marj bloğudur (``method`` alanı
``"structured"`` | ``"lqr"``; anahtarlar: ``ok``, ``method``, ``points``
[``point``, ``alt_ft``, ``vc_kt``, ``gain_margin_db``, ``phase_margin_db``,
kanal başına ``*_elevator``/``*_throttle``, ``stable``, ``ok``],
``skipped_points``, ``gain_margin_min_db``, ``phase_margin_min_deg``,
``worst_gain_margin_db``/``worst_gm_db``, ``worst_phase_margin_deg``/
``worst_pm_deg``). ``stage1_margins`` ve ``stage2_margins`` ayrıca üst
düzeydedir. ``ok`` = **Aşama 1 tamamlandı VE seçilen otopilotun marj şartı
tüm noktalarda geçti**: (a) Aşama 1 geçerli bir ``autopilot_def`` üretti,
(b) doğrusal model en az bir noktada çözüldü ve seçilen yöntemin TÜM çözülen
noktalarında marjlar eşikleri sağladı. Doğrusallaştırma hiç çalışmadıysa ya
da seçilen yöntemin herhangi bir noktasının marjı yetersizse ``ok = False``
(``autopilot_def`` Aşama 1 sonucu olarak yine döner; gerekçe ``reasons``'ta).

**Flare yetkisi ve W12 enerji bloğu (opt-in).** Üretilen ``autopilot_def``
üst düzey ``flare_authority = "twin"`` bayrağı ve ``energy_guidance`` bloğu
(``{"mode": "w12", <ENERGY_PARAMS>: değer, <diğer>: controller
``_EG_DEFAULTS`` varsayılanı}``) taşır. İkisi de şema kökünde ek alandır
(``contracts/schemas/autopilot_def.schema.json`` kökü ek alanlara açık;
``PX4Twin._extra`` ile kayıpsız tur; ``architecture`` dizge kalır). Blok
controller'da faz 3–5 hız tavanı korumalı irtifa yasasını, hız tavanına bağlı
speedbrake'i ve faz 5'te hız-farkındalıklı flare/hold-off PI'sını açar; blok
yokken ``step`` bayt-eşit eski yoldur. ``flare_authority = "twin"`` ikiz
controller'ın ``_flare_law`` yasasını (W12 bloğu varsa W12 PI/hold-off)
çalıştırır; ``flight.py`` bu bayrakla taban flare servo yazımını atlar.
Aşama 1 adayları her iki alanla birlikte değerlendirilir; eski 4 flare
kazanımı (``fw_flare_pitch_*``) taban servonun anahtarlarıdır ve arama
kümesinde kalır.

**Determinizm.** Aynı ``(aircraft_def, base_autopilot, weights, seed)``
girdisiyle ``elapsed_s`` dışındaki tüm alanlar birebir aynıdır (arama
tohumlanmış; nokta/anahtar sırası sabit; duvar saati karar vermez; segment
özetlerinin ``elapsed_s`` alanı objective'e girmez). Ayar havuzu tohumu
``1000 + (seed mod 1000)`` — 1000–1999 bandı (ör. seed=0 → 1000, seed=5 →
1005); değerlendirme havuzu başka tohumlardan (ör. 1100) gelmelidir.

Tembel bağımlılıklar: ``runner_jsbsim.segments``, ``runner_jsbsim.linear``,
``numpy``/``scipy`` ve ``scenarios.mission`` çağrı anında import edilir;
modül importu stdlib dışı paket yüklemez ve JSBSim çağırmaz.

Sahiplik: A2 (W12 D2) — ``px4_twin/*``.
"""

from __future__ import annotations

import copy
import math
import random
import time
from collections.abc import Mapping, Sequence
from typing import Any

from px4_twin.controller import _EG_DEFAULTS, _ELEVATOR_FILTER_TAU, DEFAULT_GAINS

__all__ = [
    "DEFAULT_WEIGHTS",
    "ENERGY_PARAMS",
    "HARD_LANDING_MAX_G",
    "LINEAR_POINTS",
    "LQR_Q",
    "LQR_R",
    "MARGIN_GM_MIN_DB",
    "MARGIN_PM_MIN_DEG",
    "SEGMENT_CALL_BUDGET",
    "STRUCTURED_PARAMS",
    "synthesize_autopilot",
]

# --------------------------------------------------------------------------- sabitler

#: Aşama 1'de aranan 14 parametre (docstring'deki liste; sıra deterministiktir).
STRUCTURED_PARAMS: tuple[str, ...] = (
    "fw_pitch_alt_kp",
    "fw_pitch_vs_kp",
    "fw_pitch_att_kp",
    "fw_pitch_att_ki",
    "fw_pitch_rate_kp",
    "fw_throttle_kp",
    "fw_throttle_ki",
    "fw_roll_att_kp",
    "fw_roll_rate_kp",
    "fw_roll_xtk_kp",
    "fw_flare_pitch_kp",
    "fw_flare_pitch_hdot_gain",
    "fw_flare_pitch_sink_fps",
    "fw_flare_pitch_engage_agl_ft",
)

#: Parametre başına (alt, üst, adım) sınırları. Çarpımsal olmayan (0 tabanlı
#: ya da mutlak adımlı) parametreler açıkça verilir. Değerler [alt, üst] içine
#: kırpılır; adım 1. süpürmede tam, 2. süpürmede yarıdır.
#:
#: DAR GÜVENLİ BANTLAR (W12 D2 ölçümü): parça (segment) vekili tam görevin
#: faz 3→4→5 durum taşınmasını birebir görmez (approach parçası 8000 ft/300 kt
#: IC'den başlar; tam görevde faz 4 girişi ~14 000 ft, faz 5 girişi ~2 300-3 700
#: ft'dir). Geniş bantlı arama (0.25×–4×) ilk ölçümde varsayılan uçakta
#: 39/40 → 31/40 (9 sert iniş, max G 7.05) ve probe'da 8/20 → 8/20 (11 float)
#: üretti. Bu yüzden pitch/yatış kazanımları ±%25–40 bantla sınırlıdır, pitch
#: tutum integrali 0'dan yalnız küçük adımla (≤0.01) açılır, flare batış hedefi
#: yalnız YUKARI (≥3.0 ft/s; düşürmek 18.6 m kanatta float'ı artırdı), flare
#: batış kazancı/kazancı ölçülü artar. Bkz. rapor §2.
_PARAM_BOUNDS: dict[str, tuple[float, float, float]] = {
    "fw_pitch_alt_kp": (0.00045 * 0.70, 0.00045 * 1.30, 0.00045 * 0.12),
    "fw_pitch_vs_kp": (0.0022 * 0.70, 0.0022 * 1.35, 0.0022 * 0.12),
    "fw_pitch_att_kp": (2.2 * 0.75, 2.2 * 1.25, 2.2 * 0.10),
    "fw_pitch_att_ki": (0.0, 0.01, 0.005),
    "fw_pitch_rate_kp": (1.5 * 0.75, 1.5 * 1.25, 1.5 * 0.10),
    "fw_throttle_kp": (0.001 * 0.5, 0.001 * 2.0, 0.001 * 0.25),
    "fw_throttle_ki": (0.0004 * 0.5, 0.0004 * 2.0, 0.0004 * 0.25),
    "fw_roll_att_kp": (2.2 * 0.60, 2.2 * 1.40, 2.2 * 0.15),
    "fw_roll_rate_kp": (1.0 * 0.60, 1.0 * 1.40, 1.0 * 0.15),
    "fw_roll_xtk_kp": (0.004 * 0.50, 0.004 * 1.50, 0.004 * 0.20),
    "fw_flare_pitch_kp": (3.6, 5.8, 0.5),
    "fw_flare_pitch_hdot_gain": (0.0028, 0.0060, 0.0005),
    "fw_flare_pitch_sink_fps": (3.0, 4.2, 0.4),
    "fw_flare_pitch_engage_agl_ft": (30.0, 60.0, 6.0),
}

#: W12 D2 ek: opt-in enerji/iniş yönlendirmesi parametreleri (``energy_guidance``
#: bloğunda koşan aktif arama kümesi; sıra öncelik sırasıdır — önce bunlar
#: aranır, bütçe kalırsa ``STRUCTURED_PARAMS`` 14 kazanımı denenir). Sabit
#: kalan W12 parametreleri (p3/p4 tavanları, sb_margin, p4 AGL bandı, flare
#: theta_min, hold_sink 0.5, mode "w12" ve aşağıdaki nottaki üç sabit) controller
#: ``_EG_DEFAULTS``'tan gelir ve sentez çıktısındaki bloğa aynen yazılır.
ENERGY_PARAMS: tuple[str, ...] = (
    "flare_td_sink_fps",
    "p5_speed_margin_kt",
    "flare_hold_kp",
    "flare_hold_ki",
    "flare_sched_agl_ft",
    "flare_sched_agl_lo_ft",
    "flare_sink_fps",
    "flare_engage_agl_ft",
    "p5_theta_max_rad",
    "p4_theta_min_rad",
    "p4_margin_lo_kt",
    "p4_margin_hi_kt",
    "speed_cap_max_rad",
)
#: W12 D3.1: ``flare_td_sink_fps`` (temas batış hedefi), ``flare_sched_agl_ft``
#: ve ``flare_sched_agl_lo_ft`` (AGL zamanlı batış profili) eklendi;
#: ``flare_hold_margin_kt`` (hold-off hız payı) aramadan çıkarıldı: varsayılan
#: 100 kt ile hold-off ancak 250 kt üzerinde açılır (W12 hız tavanı 160–170 kt
#: olduğundan pratikte etkisiz; düşük değerler ağır senaryolarda erken
#: yükselmeye yol açıyordu) ve sabit olarak ``_EG_DEFAULTS``'tan gelir.
#: Not (W12 ölçümü): ``flare_theta_max_rad`` (0.30), ``flare_hold_theta_max_rad``
#: (0.24) ve ``p5_flat_agl_hi_ft`` (1100) sabit tutulur. Ölçüm: flare tavanını
#: 0.24'e düşüren arama tam görev kapısında varsayılan uçağı 39/40 → 31/40
#: (ağır senaryolarda 9 hard_landing) yapıyordu; geniş flatten bandını (1100→
#: 900) daraltmak probe'da 20/20 → 15/20 düşürüyordu.

#: Enerji parametresi başına (alt, üst, adım) sınırları. Adımlar kaba
#: tutuldu (eşik aşmalı yanıt yüzeyi); değer [alt, üst] içine kırpılır.
#: ``flare_sched_agl_ft == 0`` profili kapatır (sabit ``flare_sink_fps``).
_EG_BOUNDS: dict[str, tuple[float, float, float]] = {
    "flare_td_sink_fps": (1.4, 4.0, 0.5),
    "p5_speed_margin_kt": (5.0, 25.0, 5.0),
    "flare_hold_kp": (0.008, 0.028, 0.004),
    "flare_hold_ki": (0.002, 0.008, 0.001),
    "flare_sched_agl_ft": (50.0, 160.0, 20.0),
    "flare_sched_agl_lo_ft": (10.0, 50.0, 10.0),
    "flare_sink_fps": (5.0, 10.0, 1.0),
    "flare_engage_agl_ft": (140.0, 280.0, 40.0),
    "p5_theta_max_rad": (0.04, 0.22, 0.04),
    "p4_theta_min_rad": (-0.62, -0.38, 0.06),
    "p4_margin_lo_kt": (100.0, 200.0, 25.0),
    "p4_margin_hi_kt": (160.0, 260.0, 25.0),
    "speed_cap_max_rad": (0.03, 0.12, 0.02),
}

#: Parça çağrısı bütçesi (``run_segment`` çağrı sayısı; önbellek düşülmüş).
#: W12 D3.1 havuzu aday başına 6 çağrıdır (3 descent + 3 flare; ölçüm:
#: descent ~2,1–2,7 sn, flare ~0,2 sn sıcak süreçte → aday ~6,5 sn).
#: Bütçenin bir adaylık payı (``per_move`` = 6) yapısal marj onarımının havuz
#: değerlendirmesi için ayrılır: arama bütçesi ``SEGMENT_CALL_BUDGET -
#: per_move`` = 102 → 17 aday (10. enerji parametresi ``p4_theta_min_rad``
#: dahil) + onarım 6 çağrı = 108; toplam tek sentez ~115–135 sn.
SEGMENT_CALL_BUDGET: int = 108

#: Sert iniş eşiği (g; ``flight.HARD_NZ`` / ``segments.LANDING_MAX_G`` ile
#: aynı): iniş G'si bunun üzerine çıkan parça ``hard_landing`` cezası alır.
HARD_LANDING_MAX_G: float = 3.0

#: Varsayılan amaç ağırlıkları (modül docstring tablosu; küçük daha iyi).
#: Ölçek: temas hızı hatası 1 puan/kt (ana hedef); hız/irtifa RMS ikincil
#: (100 kt RMS = 20 puan, 1000 ft RMS = 5 puan); batış 3 puan/(m/s) (güvenlik
#: 3 m/s sınırına yaklaşınca belirgin ceza); segment hedefi kaçırma 25 puan;
#: temas yok/kaza ayrıca 60 puan (metrikler None diye objective düşmesin);
#: sert iniş (``max_g_land > HARD_LANDING_MAX_G``) ayrıca ``hard_landing``
#: (25 puan, W12 D3.1: sensor_noise dahil TÜM parçalarda aynı ağırlık).
DEFAULT_WEIGHTS: dict[str, float] = {
    "td_speed_error_kt": 1.0,
    "sink_rate_ms": 3.0,
    "speed_track_rms_kt": 0.2,
    "alt_track_rms_ft": 0.005,
    "control_saturation_frac": 2.0,
    "outcome_fail": 25.0,
    "no_touchdown": 60.0,
    "hard_landing": 25.0,
}

#: Marj şartı eşikleri (plan §5 D2 A2 madde 5).
MARGIN_GM_MIN_DB: float = 6.0
MARGIN_PM_MIN_DEG: float = 45.0
#: Geçiş yoksa marj sentinelleri (sonsuz marj; sayısal, deterministik).
_MARGIN_GM_SENTINEL_DB: float = 100.0
_MARGIN_PM_SENTINEL_DEG: float = 180.0

#: Doğrusallaştırma noktaları (irtifa ft, kalibre hız kt): 5 nokta yaklaşma
#: zarfı (TECS/LQR yasası controller'da faz ≥ 4'te, yani yaklaşma/iniş
#: irtifa-hız zarfında etkindir: 8000→500 ft, 300→160 kt). Seyir noktası
#: (22000 ft/450 kt) bilinçli olarak DIŞARIDA: o noktada doğrusallaştırılmış
#: phugoid hafif kararsız (λ≈+0.007) olduğundan throttle döngüsü faz marjı
#: 31° (< 45° şartı) çıkıyor; yasa o zarfda hiç çalışmadığından çizelgeye
#: alınmaz (ölçüm: docs/w12 D2 A2 raporu).
LINEAR_POINTS: tuple[dict[str, float], ...] = (
    {"alt_ft": 8000.0, "vc_kt": 300.0},
    {"alt_ft": 6000.0, "vc_kt": 280.0},
    {"alt_ft": 3000.0, "vc_kt": 230.0},
    {"alt_ft": 1500.0, "vc_kt": 190.0},
    {"alt_ft": 500.0, "vc_kt": 160.0},
)

#: LQR durum/çıkış ağırlıkları (indirgenmiş pitch ekseni; ft/fps/rad birimleri:
#: irtifa hatası, hız hatası, pitch tutumu/rate'i ve enerji hızı).
LQR_Q: dict[str, float] = {
    "alt": 1.0 / (200.0 * 200.0),
    "vt": 1.0 / (40.0 * 40.0),
    "theta": 1.0,
    "q": 4.0,
    "alpha": 0.0,
    "w": 0.0,
}
#: LQR kumanda ağırlıkları (elevator/gaz normalize komut). Gaz ağırlığı
#: 25.0: indirgenmiş modelde tam gaz → Vt ivmesi ~66 ft/s² olduğundan küçük R
#: (0.5) 0.4 sn'lik bir hız döngüsü (K ≈ 0.035 cmd/fps, hız hedefi rampasında
#: doymuş gaz) üretir; R=25 → K ≈ 0.005 cmd/fps, τ ≈ 3 sn (kaskad + motor
#: spool zaman ölçeğiyle uyumlu, doygunluk payı bırakır).
LQR_R: dict[str, float] = {
    "elevator": 1.0,
    "throttle": 25.0,
}

_TECS_BLOCK_DEFAULTS: dict[str, float] = {
    "k_energy": 0.35,
    "k_couple": 0.0004,
}

_FREQ_GRID: tuple[float, float, int] = (1e-3, 1e3, 2400)
#: Marj taraması: 10^-3..10^3 rad/s logaritmik ızgara (deterministik).


# --------------------------------------------------------------------------- doğrulama


def _as_number(value: Any) -> float | None:
    """Sonlu gerçek sayıysa ``float``, değilse (bool/NaN/Inf/dizge) ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _merge_weights(weights: Mapping[str, Any] | None) -> dict[str, float]:
    """Varsayılan ağırlıkları kullanıcı ağırlıklarıyla birleştirir ve doğrular."""
    merged = dict(DEFAULT_WEIGHTS)
    if weights is None:
        return merged
    if not isinstance(weights, Mapping):
        raise TypeError(f"weights sözlük olmalı; gelen: {type(weights).__name__}")
    for key, value in weights.items():
        if not isinstance(key, str) or not key:
            raise TypeError(f"weights anahtarı boş olmayan dizge olmalı; gelen: {key!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"weights[{key!r}] sayısal olmalı; gelen: {value!r}")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"weights[{key!r}] sonlu olmalı; gelen: {value!r}")
        if number < 0.0:
            raise ValueError(f"weights[{key!r}] negatif olamaz; gelen: {value!r}")
        merged[key] = number
    return merged


def _scenario_seed(seed: int) -> int:
    """Ayar senaryosu tohumu: ``1000 + (seed mod 1000)`` (1000–1999 bandı)."""
    return 1000 + (int(seed) % 1000)


#: Ayar havuzu (W12 D2 ek; W12 D3.1: sensor_noise genişletmesi):
#: ``gen_mission_scenarios(20, seed=scenario_seed)`` içinden
#: **2 sabit descent + en az 1 sensor_noise descent + 2 sabit flare +
#: mümkünse 1 sensor_noise flare**. count=20 şarttır: senaryo üreticisi sayıya
#: göre farklı dizilim üretir (count=4'ün 3. senaryosu tam görev havuzundaki
#: 3. senaryoyla aynı değildir). Sabit descent: 3 (ağır ~12 t, 20 kt rüzgâr +
#: shear, cg_shift) ve 4 (hafif, sensor_noise 1.0); sabit flare: 4 (gürültülü)
#: ve 10 (ağır ~12 t, rüzgârlı).
#:
#: **Sensor gürültüsü (W12 D3.1 kullanıcı bulgusu):** ilk onay havuzundaki sert
#: inişlerin çoğu ``sensor_noise`` arızasındaydı; ayar havuzuna gürültülü
#: senaryolar eklenir:
#:
#: * (b) uygun onset'li (``_NOISE_ONSET_PHASES``: approach/descent/cruise) en
#:   yüksek severity'li ``sensor_noise`` senaryosu descent olarak eklenir
#:   (``onset_phase == "approach"`` öncelikli; eşitlikte en düşük indeks).
#:   Havuzda uygun gürültülü senaryo yoksa ilk descent (indeks 3) klonlanır:
#:   ``failure = {"type": "sensor_noise", "onset_phase": "approach",
#:   "severity": 0.6}`` ve kimlik ``m<tohum>-9<indeks>`` (sayısal son ek —
#:   ``flight.py`` gürültü RNG'si son eki tamsayı okur).
#: * (c)+(d) sabit 2 flare + kalan (kullanılmayan) en yüksek severity'li
#:   ``sensor_noise`` senaryosu flare olarak eklenir (varsa; onset farkına
#:   bakılmaz: ``run_segment`` gürültüyü faz kapısı olmadan tüm parçaya
#:   uygular). Böylece her tohumda 3 descent + 3 flare (5–6 çağrı/aday)
#:   olur: ör. seed 0 → 1000: descent [3, 4, 9], flare [4, 10, 11];
#:   seed 5 → 1005: descent [3, 4, 19], flare [4, 10, 9].
#:
#: Aynı senaryo iki kez sayılmaz (indeks kümesi). Descent ~2,1–2,7 sn, flare
#: ~0,2 sn sıcak süreçte → aday ~6,5 sn; çağrı bütçesi
#: ``SEGMENT_CALL_BUDGET`` ile sınırlıdır (bkz. sabit notu).
_TUNING_POOL_SIZE: int = 20
_DESCENT_SCENARIO_INDICES: tuple[int, ...] = (3, 4)
_FLARE_SCENARIO_INDICES: tuple[int, ...] = (4, 10)
_NOISE_ONSET_PHASES: tuple[str, ...] = ("approach", "descent", "cruise")
_FALLBACK_NOISE_SEVERITY: float = 0.6
_CLONE_ID_BASE: int = 900_000


def _is_sensor_noise(scenario: Mapping[str, Any]) -> bool:
    """Senaryonun arızası ``sensor_noise`` mı?"""
    failure = scenario.get("failure")
    return isinstance(failure, Mapping) and str(failure.get("type")) == "sensor_noise"


def _noise_severity(scenario: Mapping[str, Any]) -> float:
    """``sensor_noise`` ise severity (yoksa 0.0)."""
    if not _is_sensor_noise(scenario):
        return 0.0
    failure = scenario.get("failure") or {}
    severity = _as_number(failure.get("severity"))
    return 0.0 if severity is None else float(severity)


def _noise_onset(scenario: Mapping[str, Any]) -> str | None:
    """``sensor_noise`` ise onset_phase (değilse None)."""
    if not _is_sensor_noise(scenario):
        return None
    failure = scenario.get("failure") or {}
    onset = failure.get("onset_phase")
    return None if onset is None else str(onset)


def _clone_with_sensor_noise(
    scenario: Mapping[str, Any], pool_seed: int, source_index: int
) -> dict[str, Any]:
    """Descent senaryosunu ``sensor_noise/approach`` yaparak klonlar.

    Kimlik ``m<pool_seed>-<900000+source_index>`` olur (havuzdaki hiçbir
    indeksle çakışmaz; ``flight.py`` gürültü RNG tohumu
    ``int(scenario_id.split("-")[-1]) + seed`` tamsayı okur).
    """
    clone = copy.deepcopy(dict(scenario))
    clone["failure"] = {
        "type": "sensor_noise",
        "onset_phase": "approach",
        "severity": float(_FALLBACK_NOISE_SEVERITY),
    }
    clone["scenario_id"] = f"m{int(pool_seed)}-{_CLONE_ID_BASE + int(source_index):06d}"
    return clone


def _tuning_pool(seed: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Aşama 1/2 parça havuzu: ([descent senaryoları], [flare senaryoları]).

    ``gen_mission_scenarios(_TUNING_POOL_SIZE, seed=_scenario_seed(seed))``
    görev senaryosu şemasını (rüzgâr, kütle, cg, arıza, fazlar) taşır;
    ``run_segment`` bunların descent/flare dilimini uçar. Tohum 1000–1999
    bandına eşlenir (``_scenario_seed``): ör. seed=0 → 1000, seed=5 → 1005.
    Havuz içeriği modül docstring'indeki kurala göre seçilir (2 sabit
    descent + 1 sensor_noise descent + 2 sabit flare + 1 sensor_noise flare).
    """
    from scenarios.mission import gen_mission_scenarios

    pool_seed = _scenario_seed(seed)
    scenarios = gen_mission_scenarios(_TUNING_POOL_SIZE, seed=pool_seed)
    descents = [copy.deepcopy(scenarios[index]) for index in _DESCENT_SCENARIO_INDICES]
    flares = [copy.deepcopy(scenarios[index]) for index in _FLARE_SCENARIO_INDICES]
    used: set[int] = set(_DESCENT_SCENARIO_INDICES) | set(_FLARE_SCENARIO_INDICES)

    # (b) uygun onset'li sensor_noise descent: approach öncelikli, en yüksek
    # severity, eşitlikte en düşük indeks.
    eligible: list[tuple[int, int, float, int]] = []
    for index, scenario in enumerate(scenarios):
        if index in used or not _is_sensor_noise(scenario):
            continue
        onset = _noise_onset(scenario)
        if onset not in _NOISE_ONSET_PHASES:
            continue
        eligible.append(
            (0 if onset == "approach" else 1, -_noise_severity(scenario), index, index)
        )
    if eligible:
        eligible.sort()
        chosen = eligible[0][2]
        descents.append(copy.deepcopy(scenarios[chosen]))
        used.add(chosen)
    else:
        source_index = _DESCENT_SCENARIO_INDICES[0]
        descents.append(_clone_with_sensor_noise(scenarios[source_index], pool_seed, source_index))

    # (c)+(d) sabit 2 flare + kalan en güçlü sensor_noise flare (varsa; onset
    # farkına bakılmaz — run_segment gürültüyü faz kapısı olmadan uygular).
    best: tuple[float, int] | None = None
    for index, scenario in enumerate(scenarios):
        if index in used or not _is_sensor_noise(scenario):
            continue
        key = (_noise_severity(scenario), -index)
        if best is None or key > best:
            best = (key[0], index)
    if best is not None:
        flares.append(copy.deepcopy(scenarios[best[1]]))
        used.add(best[1])
    return descents, flares


def _pool_scenarios_meta(
    descents: Sequence[Mapping[str, Any]],
    flares: Sequence[Mapping[str, Any]],
    pool_seed: int,
) -> list[dict[str, Any]]:
    """``stage1.scenarios``: hangi senaryo hangi parçada (ad, tür, arıza...)."""
    from scenarios.mission import gen_mission_scenarios

    pool = gen_mission_scenarios(_TUNING_POOL_SIZE, seed=int(pool_seed))
    id_to_index = {str(item.get("scenario_id")): i for i, item in enumerate(pool)}
    records: list[dict[str, Any]] = []
    for kind, members in (("descent", descents), ("flare", flares)):
        for position, scenario in enumerate(members):
            sid = str(scenario.get("scenario_id"))
            failure = scenario.get("failure") or {}
            wind = scenario.get("wind") or {}
            records.append(
                {
                    "name": f"{kind}_{position}",
                    "kind": kind,
                    "scenario_id": sid,
                    "pool_seed": int(pool_seed),
                    "pool_index": id_to_index.get(sid),
                    "cloned": sid not in id_to_index,
                    "failure_type": str(failure.get("type")),
                    "failure_onset_phase": (
                        None if failure.get("onset_phase") is None else str(failure.get("onset_phase"))
                    ),
                    "failure_severity": float(_as_number(failure.get("severity")) or 0.0),
                    "sensor_noise": _is_sensor_noise(scenario),
                    "noise_onset_phase": _noise_onset(scenario),
                    "noise_severity": float(_noise_severity(scenario)),
                    "mass_kg": float(_as_number(scenario.get("mass_kg")) or 0.0),
                    "wind_kt": float(_as_number(wind.get("speed_kt")) or 0.0),
                }
            )
    return records


# --------------------------------------------------------------------------- parça çağrısı


class _SegmentsUnavailable(RuntimeError):
    """``runner_jsbsim.segments`` yok/import edilemiyor (Aşama 1 durur)."""


def _segment_call(
    kind: str, scenario: dict[str, Any], autopilot_def: dict[str, Any], aircraft_def: dict[str, Any]
) -> dict[str, Any]:
    """``run_segment`` tembel çağrısı (tek parça; kopyalarla izole edilir)."""
    try:
        from runner_jsbsim import segments as segments_module
    except Exception as exc:  # modül henüz yazılmamış olabilir
        raise _SegmentsUnavailable(
            f"runner_jsbsim.segments import edilemedi: {type(exc).__name__}: {exc}"
        ) from exc
    run_segment = getattr(segments_module, "run_segment", None)
    if not callable(run_segment):
        raise _SegmentsUnavailable("runner_jsbsim.segments.run_segment çağrılabilir değil")
    summary = run_segment(
        kind,
        copy.deepcopy(scenario),
        copy.deepcopy(autopilot_def),
        copy.deepcopy(aircraft_def),
    )
    if not isinstance(summary, dict):
        raise TypeError(f"run_segment({kind!r}) sözlük döndürmedi: {type(summary).__name__}")
    return summary


def _segment_score(summary: dict[str, Any], weights: Mapping[str, float]) -> tuple[float, bool]:
    """Tek parça özetini ağırlıklı skalara çevirir (küçük daha iyi).

    Varsayılan beş metrik + ``outcome_fail`` + ``no_touchdown`` +
    ``hard_landing`` (``max_g_land > HARD_LANDING_MAX_G``) cezaları;
    kullanıcı ağırlığı eklenen başka bir alan varsa o alan sayısal ve
    sonluysa ağırlığıyla toplanır. ``td_speed_error_kt`` mutlak değerle girer
    (işaret hedefin altı/üstü bilgisini taşır ama ceza simetriktir). Aynı
    ağırlıklar sensor_noise parçaları dahil her parçaya uygulanır.
    """
    score = 0.0
    ok = bool(summary.get("ok", False)) and bool(summary.get("outcome_ok", True))
    if not ok:
        score += weights.get("outcome_fail", 0.0)
    if summary.get("crashed") or summary.get("touchdown") is False:
        # İniş parçası hedefleri (approach/flare) temas ister: temas yoksa ya
        # da kaza varsa metrikler None olduğundan objective yanıltıcı düşmesin.
        score += weights.get("no_touchdown", 0.0)
    # Sert iniş cezası (``max_g_land > HARD_LANDING_MAX_G``): sensor_noise
    # parçaları dahil TÜM parçalarda aynı ağırlıkla uygulanır (W12 D3.1:
    # gürültüde sert inişi düşürmek için outcome_fail'ten AYRI, açık ceza).
    max_g_land = _as_number(summary.get("max_g_land"))
    if max_g_land is not None and max_g_land > HARD_LANDING_MAX_G:
        score += weights.get("hard_landing", 0.0)
    for key, weight in weights.items():
        if weight == 0.0 or key in ("outcome_fail", "no_touchdown", "hard_landing"):
            continue
        raw = summary.get(key)
        number = _as_number(raw)
        if number is None:
            continue
        if key == "td_speed_error_kt":
            number = abs(number)
        score += weight * number
    return score, ok


class _SegmentEvaluator:
    """Parça havuzu (2–4 descent + 2–3 flare) + önbellek + çağrı bütçesi sayacı."""

    def __init__(
        self,
        aircraft_def: dict[str, Any],
        base_autopilot: dict[str, Any],
        descent_scenarios: list[dict[str, Any]],
        flare_scenarios: list[dict[str, Any]],
        weights: Mapping[str, float],
    ) -> None:
        self.aircraft_def = copy.deepcopy(dict(aircraft_def))
        self.base_autopilot = copy.deepcopy(dict(base_autopilot))
        self.descent_scenarios = [copy.deepcopy(dict(item)) for item in descent_scenarios]
        self.flare_scenarios = [copy.deepcopy(dict(item)) for item in flare_scenarios]
        self.weights = dict(weights)
        self.calls = 0
        self._cache: dict[tuple[str, int, tuple[tuple[str, float], ...]], dict[str, Any]] = {}

    def _pool(self) -> list[tuple[str, str, int, dict[str, Any]]]:
        """Havuz üyeleri: (anahtar, parça türü, senaryo indeksi, senaryo)."""
        members: list[tuple[str, str, int, dict[str, Any]]] = []
        for index, scenario in enumerate(self.descent_scenarios):
            members.append((f"descent_{index}", "descent", index, scenario))
        for index, scenario in enumerate(self.flare_scenarios):
            members.append((f"flare_{index}", "flare", index, scenario))
        return members

    def candidate_definition(
        self, gains: Mapping[str, float], eg: Mapping[str, float] | None = None
    ) -> dict[str, Any]:
        """Aday otopilot tanımı: taban kopya + kazanım merge + W12 enerji bloğu.

        ``energy_guidance`` bloğu ``_EG_DEFAULTS`` kopyası üzerine ``eg`` aktif
        değerleriyle yazılır (mode "w12"); ``flare_authority = "twin"``.
        """
        definition = copy.deepcopy(self.base_autopilot)
        merged = definition.get("gains")
        merged = dict(merged) if isinstance(merged, dict) else {}
        merged.update({key: float(value) for key, value in gains.items()})
        definition["gains"] = merged
        definition["flare_authority"] = "twin"
        block: dict[str, Any] = {"mode": "w12"}
        block.update({key: float(value) for key, value in _EG_DEFAULTS.items()})
        if eg is not None:
            for key, value in eg.items():
                if key in _EG_DEFAULTS:
                    block[key] = float(value)
        definition["energy_guidance"] = block
        return definition

    def evaluate(
        self, gains: Mapping[str, float], eg: Mapping[str, float] | None = None
    ) -> dict[str, Any]:
        """Aday (kazanımlar + enerji bloğu) kümesini descent + flare havuzunda koşar."""
        eg_vals = {
            key: float(_EG_DEFAULTS[key]) if eg is None or key not in eg else float(eg[key])
            for key in ENERGY_PARAMS
        }
        cache_key = tuple(
            (key, round(float(gains[key]), 12)) for key in STRUCTURED_PARAMS
        ) + tuple((f"eg:{key}", round(eg_vals[key], 12)) for key in ENERGY_PARAMS)
        autopilot_def = self.candidate_definition(gains, eg_vals)
        segments: dict[str, dict[str, Any]] = {}
        scores: dict[str, float] = {}
        oks: dict[str, bool] = {}
        for name, kind, index, scenario in self._pool():
            key = (kind, index, cache_key)
            summary = self._cache.get(key)
            if summary is None:
                self.calls += 1
                summary = _segment_call(kind, scenario, autopilot_def, self.aircraft_def)
                self._cache[key] = summary
            segments[name] = summary
            score, ok = _segment_score(summary, self.weights)
            scores[name] = score
            oks[name] = ok
        total = sum(scores[name] for name, _, _, _ in self._pool())
        return {
            "objective": total,
            "scores": scores,
            "ok": oks,
            "segments": segments,
            "gains": {key: float(gains[key]) for key in STRUCTURED_PARAMS},
            "energy_guidance": dict(eg_vals),
        }

    def evaluate_definition(self, autopilot_def: dict[str, Any]) -> dict[str, Any]:
        """Hazır bir tanımı (ör. LQR çizelgeli) önbelleksiz parça havuzunda koşar."""
        segments: dict[str, dict[str, Any]] = {}
        scores: dict[str, float] = {}
        oks: dict[str, bool] = {}
        for name, kind, _index, scenario in self._pool():
            self.calls += 1
            summary = _segment_call(kind, scenario, autopilot_def, self.aircraft_def)
            segments[name] = summary
            score, ok = _segment_score(summary, self.weights)
            scores[name] = score
            oks[name] = ok
        return {
            "objective": sum(scores.values()),
            "scores": scores,
            "ok": oks,
            "segments": segments,
        }


# --------------------------------------------------------------------------- Aşama 1


def _start_gains(base_autopilot: Mapping[str, Any]) -> dict[str, float]:
    """Başlangıç kazanımları: taban tanım → ``DEFAULT_GAINS`` (taban değeri korunur).

    Taban tanımda olan değer olduğu gibi başlangıçtır (bant dışı olsa bile
    değiştirilmez — sentez tabanın dışına yalnız iyileşme görürse çıkar);
    eksik anahtar ``DEFAULT_GAINS``'ten gelir.
    """
    raw_gains = base_autopilot.get("gains")
    source = raw_gains if isinstance(raw_gains, dict) else {}
    start: dict[str, float] = {}
    for key in STRUCTURED_PARAMS:
        value = _as_number(source.get(key))
        if value is None:
            value = float(DEFAULT_GAINS[key])
        start[key] = float(value)
    return start


def _clamp_param(key: str, value: float) -> float:
    """Parametre değerini tanımlı [alt, üst] kutusuna kırpar (kazanım ya da eg)."""
    lo, hi, _ = _EG_BOUNDS[key] if key in _EG_BOUNDS else _PARAM_BOUNDS[key]
    return min(max(value, lo), hi)


def _better(candidate: float, incumbent: float) -> bool:
    """Amaç karşılaştırması (küçük daha iyi; eşitlik mevcut adaya kalır)."""
    return candidate < incumbent - 1e-9


def _clean_segments(segments: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Sonuçtaki segment özetlerinden duvar-saati alanlarını (``elapsed_s``) atar.

    Determinizm sözleşmesi: aynı girdiyle ``elapsed_s`` dışındaki her alan
    birebir aynıdır; segment özetlerinin kendi ``elapsed_s`` değeri duvar
    saatine bağlı olduğundan rapor kopyasından çıkarılır.
    """
    cleaned: dict[str, dict[str, Any]] = {}
    for name, summary in segments.items():
        cleaned[name] = {
            key: copy.deepcopy(value)
            for key, value in summary.items()
            if key != "elapsed_s"
        }
    return cleaned


def _search_stage1(
    evaluator: _SegmentEvaluator,
    base_autopilot: Mapping[str, Any],
    seed: int,
    budget: int = SEGMENT_CALL_BUDGET,
) -> dict[str, Any]:
    """Deterministik tohumlu koordinat inişi (W12 enerji bloğu + 14 kazanım).

    Öncelik sırası: önce ``ENERGY_PARAMS`` (13 enerji/flare parametresi; sabit
    öncelik sırası), ardından ``STRUCTURED_PARAMS`` (14 eski kazanım;
    tohumla karıştırılmış sıra). Her parametre için tohumla seçilen yön ±
    adım; iyileşmezse ters yön. İkinci süpürme yalnız iyileşen parametrelere
    yarım adım (bütçe kalırsa). Aday başına parça çağrısı havuz uzunluğudur
    (5–7: 3–4 descent + 3 flare); önbellek tam (kazanım + enerji) anahtarıyla
    çalışır. ``budget`` çağıranın verdiği arama bütçesidir (sentezde
    ``SEGMENT_CALL_BUDGET - per_move``: marj onarımı için bir adaylık pay).
    """
    rng = random.Random(int(seed))
    # Enerji parametreleri SABİT öncelik sırasıyla denenir (bütçe kısıtlı;
    # kritik flare/iniş parametreleri her zaman sıraya girer); tohum yalnız
    # yönleri ve eski 14 kazanımın (STRUCTURED_PARAMS) sırasını belirler.
    eg_order = list(ENERGY_PARAMS)
    gain_order = list(STRUCTURED_PARAMS)
    rng.shuffle(gain_order)
    order: list[tuple[str, str]] = [("eg", key) for key in eg_order] + [
        ("gain", key) for key in gain_order
    ]
    directions: dict[tuple[str, str], tuple[int, int]] = {}
    for kind, key in order:
        first = 1 if rng.random() < 0.5 else -1
        directions[(kind, key)] = (first, -first)

    current = _start_gains(base_autopilot)
    start_eg = {key: float(_EG_DEFAULTS[key]) for key in ENERGY_PARAMS}
    base_eval = evaluator.evaluate(current, start_eg)
    best_gains = dict(current)
    best_eg = dict(start_eg)
    best_eval = base_eval
    improved: list[str] = []
    per_move = len(evaluator.descent_scenarios) + len(evaluator.flare_scenarios)

    def try_move(kind: str, key: str, step_scale: float) -> bool:
        """Mevcut en iyi üzerinden ± adımı dener; iyiyse kabul eder."""
        nonlocal best_gains, best_eg, best_eval
        bounds = _EG_BOUNDS if kind == "eg" else _PARAM_BOUNDS
        _, _, step = bounds[key]
        for sign in directions[(kind, key)]:
            if evaluator.calls + per_move > budget:
                return False
            trial_gains = dict(best_gains)
            trial_eg = dict(best_eg)
            target = trial_eg if kind == "eg" else trial_gains
            raw = target[key] + sign * step * step_scale
            if key == "fw_pitch_att_ki":
                raw = max(0.0, raw)
            value = _clamp_param(key, raw)
            if value == target[key]:
                continue
            target[key] = value
            result = evaluator.evaluate(trial_gains, trial_eg)
            if _better(result["objective"], best_eval["objective"]):
                best_gains = trial_gains
                best_eg = trial_eg
                best_eval = result
                return True
        return False

    for kind, key in order:
        if evaluator.calls + per_move > budget:
            break
        if try_move(kind, key, 1.0) and key not in improved:
            improved.append(key)
    second_wave = [(kind, key) for kind, key in order if key in improved]
    for kind, key in second_wave:
        if evaluator.calls + per_move > budget:
            break
        try_move(kind, key, 0.5)

    full_eg: dict[str, Any] = {"mode": "w12"}
    full_eg.update({key: float(value) for key, value in _EG_DEFAULTS.items()})
    for key in ENERGY_PARAMS:
        full_eg[key] = float(best_eg[key])
    return {
        "gains": {key: float(best_gains[key]) for key in STRUCTURED_PARAMS},
        "energy_guidance": full_eg,
        "active_energy_guidance": {key: float(best_eg[key]) for key in ENERGY_PARAMS},
        "objective": float(best_eval["objective"]),
        "base_objective": float(base_eval["objective"]),
        "base_gains": {key: float(current[key]) for key in STRUCTURED_PARAMS},
        "base_energy_guidance": start_eg,
        "scores": dict(best_eval["scores"]),
        "ok": dict(best_eval["ok"]),
        "segments": _clean_segments(best_eval["segments"]),
        "base_scores": dict(base_eval["scores"]),
        "improved": list(improved),
        "segment_calls": evaluator.calls,
    }


# --------------------------------------------------------------------------- doğrusallaştırma + LQR


def _norm_name(raw: Any) -> str:
    """Durum/kumanda adını küçük harfli alfanümerik biçime indirger."""
    return "".join(ch for ch in str(raw).lower() if ch.isalnum())


def _find_state(x_names: list[Any], kind: str) -> int | None:
    """``x_names`` içinde indirgenmiş boylamsal durumu ad sezgisiyle arar."""
    for index, raw in enumerate(x_names):
        name = _norm_name(raw)
        if kind == "theta":
            if "theta" in name and "dot" not in name and "rate" not in name:
                return index
            if name in ("pitch", "pitchrad"):
                return index
        elif kind == "q":
            if name in ("q", "qrads", "qradsec", "qradsecs", "pitchrate", "qdot"):
                return index
            if name.startswith("q") and ("rad" in name or "deg" in name):
                return index
        elif kind == "vt":
            if name in (
                "u",
                "ufps",
                "ufts",
                "vt",
                "vtfps",
                "vc",
                "vckts",
                "tas",
                "vtas",
                "airspeed",
                "airspeedfps",
                "truespeed",
            ):
                return index
            if name == "ubody" or (
                name.startswith(("u", "ubody")) and ("fps" in name or "fts" in name)
            ):
                return index
        elif kind == "alt":
            if name in ("h", "hft", "alt", "altft", "altitude", "altitudemsl", "z", "zft", "height", "heightft"):
                return index
            if name.startswith(("alt", "hft", "height")):
                return index
        elif kind == "alpha":
            if "alpha" in name or name == "aoa":
                return index
        elif kind == "w" and (
            name in ("w", "wfps", "wfts") or (name.startswith("w") and "fps" in name)
        ):
            return index
    return None


def _find_input(u_names: list[Any], kind: str) -> int | None:
    """``u_names`` içinde elevator/gaz kolonunu ad sezgisiyle arar.

    JSBSim FGLinearization adları (``ThtlCmd``/``DaCmd``/``DeCmd``/``DrCmd`` →
    ``thtlcmd``/``dacmd``/``decmd``/``drcmd``) ve açık adlar (``elevator``/
    ``throttle``) birlikte eşlenir.
    """
    for index, raw in enumerate(u_names):
        name = _norm_name(raw)
        if kind == "elevator" and (
            "elev" in name or name in ("decmd", "de", "decmdnorm")
        ):
            return index
        if kind == "throttle" and (
            "thrott" in name
            or name in ("thr", "thtlcmd", "thtl", "throttlecmdnorm")
            or name.startswith("thtl")
        ):
            return index
    return None


def _pick_trim_number(
    trim: Any, tokens: tuple[str, ...], *, degrees_to_rad: bool = False
) -> float | None:
    """``trim`` sözlüğünde verilen belirteçleri içeren ilk sayısal değeri bulur.

    ``degrees_to_rad`` açıkken ``*_deg`` anahtarı radyana çevrilir; radyan
    anahtarı varsa önceliklidir (alfabetik sıralamada ``_deg`` önce gelir —
    bu yüzden önce radyan anahtarı aranır).
    """
    if not isinstance(trim, dict):
        return None
    keys = sorted((str(key) for key in trim), key=str)
    if degrees_to_rad:
        ordered = [key for key in keys if "rad" in key.lower()] + [
            key for key in keys if "rad" not in key.lower()
        ]
    else:
        ordered = keys
    for key in ordered:
        lname = key.lower()
        if any(token in lname for token in tokens):
            number = _as_number(trim.get(key))
            if number is None:
                continue
            if degrees_to_rad and "deg" in lname:
                number = math.radians(number)
            return number
    return None


def _sanitize(value: Any) -> Any:
    """JSON-uyumlu, deterministik kopya (numpy/özel sayıları yerel türe çevirir)."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, Mapping):
        return {str(key): _sanitize(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    if hasattr(value, "tolist"):
        return _sanitize(value.tolist())
    if hasattr(value, "item"):
        try:
            return _sanitize(value.item())
        except Exception:  # noqa: BLE001
            return str(value)
    return str(value)


def _loop_margins(
    a_matrix: Any, b_col: Any, k_row: Any
) -> tuple[float, float] | None:
    """``L(jω) = K (jωI − A)⁻¹ B`` için (kazanç marjı dB, faz marjı °).

    Dönüş ``None`` ise matris çözülemedi (nokta atlanır). Geçiş yoksa
    sentinel değerler (kazanç 100 dB, faz 180°). Kararlılık bu fonksiyonun
    işi değildir: tam çok-girdili kapalı çevrim ``A − B K``
    ``_lqr_for_point`` içinde ayrıca denetlenir (tek kanal açıkken diğer
    kanalın kapalı olması beklenmez — loop-at-input marjı).
    """
    import numpy as np

    a = np.asarray(a_matrix, dtype=float)
    b = np.asarray(b_col, dtype=float).reshape(-1, 1)
    k = np.asarray(k_row, dtype=float).reshape(1, -1)
    if a.ndim != 2 or a.shape[0] != a.shape[1] or b.shape[0] != a.shape[0]:
        return None
    if k.shape[1] != a.shape[0]:
        return None
    omega_lo, omega_hi, count = _FREQ_GRID
    omega = np.logspace(math.log10(omega_lo), math.log10(omega_hi), count)
    identity = np.eye(a.shape[0], dtype=complex)
    loop = np.empty(count, dtype=complex)
    for index, om in enumerate(omega):
        try:
            sol = np.linalg.solve(1j * om * identity - a, b)
        except np.linalg.LinAlgError:
            loop[index] = 0.0j
            continue
        loop[index] = complex((k @ sol).reshape(-1)[0])
    mag = np.abs(loop)
    if not np.all(np.isfinite(mag)):
        return None
    phase = np.degrees(np.unwrap(np.angle(loop)))
    # Başlangıç fazını (-180, 180] aralığına indir (unwrap dalı doğru olsun).
    turns = math.floor((phase[0] + 180.0) / 360.0)
    phase = phase - 360.0 * turns

    # Faz geçişi (gain margin): unwrapped fazın −180°'nin tek katlarını kestiği yer.
    gain_margin_db = _MARGIN_GM_SENTINEL_DB
    gm_found = False
    for index in range(count - 1):
        p0, p1 = phase[index], phase[index + 1]
        for target in (-180.0, -540.0, -900.0, 180.0, 540.0):
            if (p0 - target) == 0.0:
                frac = 0.0
            elif (p0 - target) * (p1 - target) < 0.0:
                frac = (target - p0) / (p1 - p0)
            else:
                continue
            mag_at = float(
                10.0
                ** (
                    math.log10(max(float(mag[index]), 1e-300))
                    + frac
                    * (
                        math.log10(max(float(mag[index + 1]), 1e-300))
                        - math.log10(max(float(mag[index]), 1e-300))
                    )
                )
            )
            if mag_at <= 0.0:
                gm_db = _MARGIN_GM_SENTINEL_DB
            else:
                gm_db = -20.0 * math.log10(mag_at)
            if (not gm_found) or gm_db < gain_margin_db:
                gain_margin_db = gm_db
            gm_found = True
    if not gm_found:
        gain_margin_db = _MARGIN_GM_SENTINEL_DB

    # Kazanç geçişi (phase margin): |L| = 1 (0 dB) kesişimleri.
    phase_margin_deg = _MARGIN_PM_SENTINEL_DEG
    pm_found = False
    logmag = np.log10(np.maximum(mag, 1e-300))
    for index in range(count - 1):
        m0, m1 = logmag[index], logmag[index + 1]
        if (m0 == 0.0) or (m0 * m1 < 0.0):
            frac = 0.0 if m0 == 0.0 else (0.0 - m0) / (m1 - m0)
            phase_at = phase[index] + frac * (phase[index + 1] - phase[index])
            pm = 180.0 + phase_at
            if (not pm_found) or pm < phase_margin_deg:
                phase_margin_deg = pm
            pm_found = True
    if not pm_found:
        phase_margin_deg = _MARGIN_PM_SENTINEL_DEG
    return float(gain_margin_db), float(phase_margin_deg)


def _lqr_for_point(
    result: Mapping[str, Any],
    stage1_gains: Mapping[str, float],
) -> dict[str, Any]:
    """Bir doğrusallaştırma noktasından LQR kazancı + marj tasarımı üretir.

    Returns:
        ``{"ok": bool, "reason": str | None, ...}``: başarılıysa nokta bloğu
        sayısal alanları (``k_alt``, ``k_edot``, ``k_dist_p``, ``k_dist_i``,
        ham ``k_elev_*``/``k_thr_*``, marjlar) + ``point_metrics``.
    """
    if not result.get("ok", False):
        return {"ok": False, "reason": str(result.get("reason") or "doğrusallaştırma başarısız")}
    try:
        import numpy as np
        from scipy.linalg import solve_continuous_are
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"scipy/numpy yok: {type(exc).__name__}: {exc}"}
    try:
        a_full = np.asarray(result["A"], dtype=float)
        b_full = np.asarray(result["B"], dtype=float)
        if b_full.ndim == 1:
            b_full = b_full.reshape(-1, 1)
        x_names = list(result.get("x_names") or [])
        u_names = list(result.get("u_names") or [])
        if a_full.ndim != 2 or a_full.shape[0] != a_full.shape[1]:
            return {"ok": False, "reason": "A matrisi kare değil"}
        if b_full.shape[0] != a_full.shape[0]:
            return {"ok": False, "reason": "B satır sayısı A ile uyuşmuyor"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"A/B okunamadı: {type(exc).__name__}: {exc}"}

    n_x = a_full.shape[0]
    if not x_names or len(x_names) != n_x:
        x_names = [str(i) for i in range(n_x)]
    if not u_names or len(u_names) != b_full.shape[1]:
        u_names = [str(i) for i in range(b_full.shape[1])]

    theta_idx = _find_state(x_names, "theta")
    q_idx = _find_state(x_names, "q")
    vt_idx = _find_state(x_names, "vt")
    alt_idx = _find_state(x_names, "alt")
    alpha_idx = _find_state(x_names, "alpha")
    w_idx = _find_state(x_names, "w")
    elev_idx = _find_input(u_names, "elevator")
    thr_idx = _find_input(u_names, "throttle")
    if theta_idx is None or q_idx is None or alt_idx is None or elev_idx is None:
        return {
            "ok": False,
            "reason": (
                "boylamsal durum/kumanda adları eşlenemedi "
                f"(x_names={x_names[:6]}..., u_names={u_names[:6]}...)"
            ),
        }
    if vt_idx is None and alpha_idx is None and w_idx is None:
        return {"ok": False, "reason": "hız ekseni (u/vt/alpha/w) x_names içinde bulunamadı"}

    # İndirgenmiş durum seçimi: [theta, q, alt, hız (vt|alpha|w), (w alpha yoksa)]
    selected_states: list[tuple[str, int]] = [("theta", theta_idx), ("q", q_idx)]
    if vt_idx is not None:
        selected_states.append(("vt", vt_idx))
    elif alpha_idx is not None:
        selected_states.append(("alpha", alpha_idx))
    if w_idx is not None and w_idx not in [idx for _, idx in selected_states]:
        selected_states.append(("w", w_idx))
    selected_states.append(("alt", alt_idx))
    selected_inputs: list[tuple[str, int]] = [("elevator", elev_idx)]
    if thr_idx is not None:
        selected_inputs.append(("throttle", thr_idx))

    state_indices = [idx for _, idx in selected_states]
    input_indices = [idx for _, idx in selected_inputs]
    a_r = a_full[np.ix_(state_indices, state_indices)]
    b_r = b_full[np.ix_(state_indices, input_indices)]
    if not np.all(np.isfinite(a_r)) or not np.all(np.isfinite(b_r)):
        return {"ok": False, "reason": "indirgenmiş A/B sonlu değil"}

    q_diag = []
    for name, _ in selected_states:
        q_diag.append(float(LQR_Q.get(name, 0.0)))
    r_diag = [float(LQR_R.get(name, 1.0)) for name, _ in selected_inputs]
    q_matrix = np.diag(q_diag)
    r_matrix = np.diag(r_diag)
    try:
        p_matrix = solve_continuous_are(a_r, b_r, q_matrix, r_matrix)
        k_matrix = np.linalg.solve(r_matrix, b_r.T @ p_matrix)
    except Exception as exc:  # noqa: BLE001 — CARE çözülemedi (kararsız/tekil)
        return {"ok": False, "reason": f"CARE çözülemedi: {type(exc).__name__}: {exc}"}
    if not np.all(np.isfinite(k_matrix)):
        return {"ok": False, "reason": "LQR kazancı sonlu değil"}

    state_col = {name: i for i, (name, _) in enumerate(selected_states)}
    input_row = {name: i for i, (name, _) in enumerate(selected_inputs)}
    elev_row = k_matrix[input_row["elevator"]]
    k_theta = float(elev_row[state_col["theta"]])
    k_q = float(elev_row[state_col["q"]])
    k_alt_raw = float(elev_row[state_col["alt"]])
    if abs(k_theta) < 1e-12:
        return {"ok": False, "reason": "LQR pitch kazancı sıfır (k_theta ≈ 0)"}

    # Tam çok-girdili kapalı çevrim kararlılığı (LQR garantisi; marj
    # denetiminden bağımsız sert şart).
    try:
        closed_eig = np.linalg.eigvals(a_r - b_r @ k_matrix)
    except np.linalg.LinAlgError:
        return {"ok": False, "reason": "kapalı çevrim özdeğerleri hesaplanamadı"}
    stable = bool(np.all(closed_eig.real < 0.0))

    point_block: dict[str, float] = {}
    k_alt = abs(k_alt_raw / k_theta)
    speed_state = "vt" if "vt" in state_col else ("alpha" if "alpha" in state_col else None)
    # k_edot (TECS enerji hızı sönümü) kaskadın uçuş-yolu sönümüdür; LQR
    # bunu theta/q döngüsünde taşır, elevator→Vt oranı fiziksel olarak
    # ~1e-6 mertebesindedir (anlamsız). Oran Aşama 1'in 0.1×–10× bandındaysa
    # LQR oranı, değilse Aşama 1 fw_pitch_vs_kp kullanılır.
    base_edot = float(stage1_gains["fw_pitch_vs_kp"])
    raw_edot = (
        abs(float(elev_row[state_col[speed_state]]) / k_theta)
        if speed_state is not None
        else 0.0
    )
    if base_edot > 0.0 and 0.1 * base_edot <= raw_edot <= 10.0 * base_edot:
        k_edot = raw_edot
    else:
        k_edot = base_edot
    k_dist_p = float(stage1_gains["fw_throttle_kp"])
    if "throttle" in input_row:
        thr_row = k_matrix[input_row["throttle"]]
        if speed_state is not None:
            raw_k = float(thr_row[state_col[speed_state]])
            if abs(raw_k) > 1e-12:
                k_dist_p = abs(raw_k)
        for name, col in state_col.items():
            point_block[f"k_thr_{name}"] = float(thr_row[col])
        point_block["k_thr_alt"] = float(thr_row[state_col["alt"]])
    for name, col in state_col.items():
        point_block[f"k_elev_{name}"] = float(elev_row[col])
    # Aşırı büyük/küçük oranlara karşı güvenli band (Aşama 1 değerinin 0.25×–4×'ü):
    # CARE sayısal bozukluğu kontrolcüye taşınmaz; band dışı ise gerekçe eklenir.
    band_note: list[str] = []
    for key, value, base_key in (
        ("k_alt", k_alt, "fw_pitch_alt_kp"),
        ("k_edot", k_edot, "fw_pitch_vs_kp"),
        ("k_dist_p", k_dist_p, "fw_throttle_kp"),
    ):
        base = float(stage1_gains[base_key])
        if base > 0.0 and not (0.25 * base <= value <= 4.0 * base):
            band_note.append(f"{key}:{value:.6g} band dışı ({base:.6g})")
    point_block["k_alt"] = float(k_alt)
    point_block["k_edot"] = float(k_edot)
    point_block["k_dist_p"] = float(k_dist_p)
    point_block["k_dist_i"] = float(stage1_gains["fw_throttle_ki"])

    # Marjlar: indirgenmiş döngü kazancı, elevator (ve varsa gaz) kanalı.
    elev_col = input_row["elevator"]
    elev_margin = _loop_margins(a_r, b_r[:, elev_col], elev_row)
    if elev_margin is None:
        return {"ok": False, "reason": "elevator döngü marjı hesaplanamadı"}
    gm_e, pm_e = elev_margin
    gm_worst, pm_worst = gm_e, pm_e
    if "throttle" in input_row:
        thr_col = input_row["throttle"]
        thr_margin = _loop_margins(a_r, b_r[:, thr_col], k_matrix[input_row["throttle"]])
        if thr_margin is not None:
            gm_t, pm_t = thr_margin
            gm_worst = min(gm_worst, gm_t)
            pm_worst = min(pm_worst, pm_t)
            point_block["gain_margin_db_throttle"] = float(gm_t)
            point_block["phase_margin_db_throttle"] = float(pm_t)
    point_block["gain_margin_db"] = float(gm_worst)
    point_block["phase_margin_db"] = float(pm_worst)
    point_block["gain_margin_db_elevator"] = float(gm_e)
    point_block["phase_margin_db_elevator"] = float(pm_e)
    point_block["stable"] = 1.0 if stable else 0.0
    margin_ok = bool(
        stable and gm_worst >= MARGIN_GM_MIN_DB and pm_worst >= MARGIN_PM_MIN_DEG
    )
    return {
        "ok": True,
        "block": point_block,
        "margin_ok": margin_ok,
        "gain_margin_db": float(gm_worst),
        "phase_margin_db": float(pm_worst),
        "stable": bool(stable),
        "band_note": band_note,
        "k_theta": k_theta,
        "k_q": k_q,
        "a_r": a_r,
        "b_r": b_r,
        "k_matrix": k_matrix,
    }


def _mach_from(alt_ft: float, vc_kt: float) -> float:
    """Kaba Mach tahmini (standart atmosfer; yalnız çizelge etiketi/rapor)."""
    alt_m = max(0.0, alt_ft) * 0.3048
    temp_k = max(216.65, 288.15 - 0.0065 * min(alt_m, 11000.0))
    a_ms = math.sqrt(1.4 * 287.05 * temp_k)
    v_ms = vc_kt * 0.514444
    return v_ms / a_ms if a_ms > 0.0 else 0.0


def _point_alt_vc(
    result: Mapping[str, Any], index: int, points: Sequence[Mapping[str, float]]
) -> tuple[float, float]:
    """Doğrusallaştırma noktasının (alt_ft, vc_kt) değerleri (yedek: LINEAR_POINTS)."""
    alt_ft = _as_number(result.get("alt_ft"))
    vc_kt = _as_number(result.get("vc_kt"))
    fallback = points[min(index, len(points) - 1)] if points else {"alt_ft": 0.0, "vc_kt": 0.0}
    if alt_ft is None:
        alt_ft = float(fallback.get("alt_ft", 0.0))
    if vc_kt is None:
        vc_kt = float(fallback.get("vc_kt", 0.0))
    return float(alt_ft), float(vc_kt)


def _structured_point_margins(
    result: Mapping[str, Any],
    gains: Mapping[str, float],
    energy: Mapping[str, float],
) -> dict[str, Any]:
    """Bir doğrusallaştırma noktasında yapısal (structured) yasaların marjları.

    Uçan yapısal otopilotun (``energy_guidance`` mode "w12" bloğuyla) doğrusal
    modeli ``result["A"]/["B"]`` üzerine kurulur (W12 D3.1 — madde 5: marj
    SEÇİLEN otopilot için ölçülür):

    * boylamsal durumlar: Vt, Alpha (varsa), Theta, Q, Alt; ``hdot = dAlt/dt``
      (``A[Alt, :]`` satırı = JSBSim ``position/h-sl-ft`` türevi);
    * dış pitch yasası: ``theta_sp = −fw_pitch_alt_kp·δAlt −
      fw_pitch_vs_kp·δhdot (+ hız tavanı)``; W12 hız tavanı
      (``min(speed_cap_kp·max(0, vc − v_max), ...)``) tek yönlü olduğundan
      doğrusal modelde yalnız trim hızı ``v_max(phase, agl)`` üzerindeyse
      etkindir (``speed_cap_kp·δVt``; LINEAR_POINTS hızları tavanın altında
      olduğundan nominal noktalarda katsayı 0'dır). Faz: AGL ≤ 1500 ft → faz 5,
      üstü → faz 4; yaklaşma hedefi ``fw_approach_speed_kt`` (150 kt);
    * pitch tutum kaskadı: ``q_sp = fw_pitch_att_kp·(theta_sp − δTheta) +
      fw_pitch_att_ki·ξ_att`` (``fw_pitch_att_ki > 0`` ise ξ_att durumu);
    * rate döngüsü + komut LPF: ``e_cmd = −fw_pitch_rate_kp·(q_sp − δQ)``,
      ``tau·ė = e_cmd − e`` (``tau = _ELEVATOR_FILTER_TAU`` = 0.08 sn); tesis
      elevator girdisi ``e``'dir;
    * gaz PI: ``u_t = −fw_throttle_kp·δVt + fw_throttle_ki·ξ_thr``
      (``fw_throttle_ki > 0`` ise ξ_thr durumu; hız referansı rampası
      zamanlayıcı tabanlı → pertürbasyonu 0).

    Kanal marjı (döngü-tesis-girişi): kanalın tesis girdisi kesilir (diğer
    kanal kapalı kalır), dönüş oranı ``L(jω) = −c (jωI − A_open)⁻¹ b_inj`` →
    :func:`_loop_margins` ile kazanç/faz marjı (elevator + gaz; en darı noktanın
    marjıdır). ``stable`` = kapalı çevrim ``A_aug`` tüm özdeğerleri negatif
    reel kısımlı. Dönüş: ``ok``, ``stable``, ``margin_ok``, ``gain_margin_db``,
    ``phase_margin_db``, kanal başına marjlar, ``speed_cap_active``,
    ``vmax_kt``, ``states``, ``elevator_lpf_tau_s``.
    """
    if not result.get("ok", False):
        return {"ok": False, "reason": str(result.get("reason") or "doğrusallaştırma başarısız")}
    try:
        import numpy as np
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"numpy yok: {type(exc).__name__}: {exc}"}
    try:
        a_full = np.asarray(result["A"], dtype=float)
        b_full = np.asarray(result["B"], dtype=float)
        if b_full.ndim == 1:
            b_full = b_full.reshape(-1, 1)
        x_names = list(result.get("x_names") or [])
        u_names = list(result.get("u_names") or [])
        if a_full.ndim != 2 or a_full.shape[0] != a_full.shape[1]:
            return {"ok": False, "reason": "A matrisi kare değil"}
        if b_full.shape[0] != a_full.shape[0]:
            return {"ok": False, "reason": "B satır sayısı A ile uyuşmuyor"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"A/B okunamadı: {type(exc).__name__}: {exc}"}
    n_x = a_full.shape[0]
    if not x_names or len(x_names) != n_x:
        x_names = [str(i) for i in range(n_x)]
    if not u_names or len(u_names) != b_full.shape[1]:
        u_names = [str(i) for i in range(b_full.shape[1])]

    theta_idx = _find_state(x_names, "theta")
    q_idx = _find_state(x_names, "q")
    vt_idx = _find_state(x_names, "vt")
    alpha_idx = _find_state(x_names, "alpha")
    alt_idx = _find_state(x_names, "alt")
    elev_idx = _find_input(u_names, "elevator")
    thr_idx = _find_input(u_names, "throttle")
    if theta_idx is None or q_idx is None or alt_idx is None or elev_idx is None:
        return {"ok": False, "reason": "yapısal marj: boylamsal durum/kumanda adları eşlenemedi"}

    # Boylamsal durum kümesi (LQR indirgemesiyle aynı): [vt?, alpha?, theta, q, alt].
    lon: list[int] = []
    idx: dict[str, int] = {}
    for name, original in (
        ("vt", vt_idx),
        ("alpha", alpha_idx),
        ("theta", theta_idx),
        ("q", q_idx),
        ("alt", alt_idx),
    ):
        if original is not None:
            idx[name] = len(lon)
            lon.append(int(original))
    n = len(lon)
    a_l = a_full[np.ix_(lon, lon)]
    b_e = b_full[lon, elev_idx]
    thr_loop = thr_idx is not None and "vt" in idx
    b_t = b_full[lon, thr_idx] if thr_idx is not None else None
    hdot_row = a_full[alt_idx, lon]

    k_alt = float(gains["fw_pitch_alt_kp"])
    k_vs = float(gains["fw_pitch_vs_kp"])
    kp_att = float(gains["fw_pitch_att_kp"])
    ki_att = float(gains["fw_pitch_att_ki"])
    k_rate = float(gains["fw_pitch_rate_kp"])
    kp_thr = float(gains["fw_throttle_kp"])
    ki_thr = float(gains["fw_throttle_ki"])
    tau_e = float(_ELEVATOR_FILTER_TAU) if _ELEVATOR_FILTER_TAU > 0.0 else 0.08

    alt_num = _as_number(result.get("alt_ft"))
    vc_num = _as_number(result.get("vc_kt"))
    alt_ft = 0.0 if alt_num is None else float(alt_num)
    vc_kt = 0.0 if vc_num is None else float(vc_num)
    phase = 5 if alt_ft <= 1500.0 else 4
    app_raw = _as_number(gains.get("fw_approach_speed_kt", 150.0))
    app_kt = 150.0 if app_raw is None else float(app_raw)
    if phase == 4:
        lo_agl = float(_as_number(energy.get("p4_agl_lo_ft")) or 1500.0)
        hi_agl = float(_as_number(energy.get("p4_agl_hi_ft")) or 8000.0)
        m_lo = float(_as_number(energy.get("p4_margin_lo_kt")) or 170.0)
        m_hi = float(_as_number(energy.get("p4_margin_hi_kt")) or 215.0)
        if hi_agl > lo_agl:
            frac = min(max((alt_ft - lo_agl) / (hi_agl - lo_agl), 0.0), 1.0)
        else:
            frac = 0.0
        vmax_kt = app_kt + m_lo + frac * (m_hi - m_lo)
    else:
        p5_margin = _as_number(energy.get("p5_speed_margin_kt"))
        vmax_kt = app_kt + (10.0 if p5_margin is None else float(p5_margin))
    speed_cap_active = bool("vt" in idx and vc_kt > vmax_kt + 1e-9)
    cap_raw = _as_number(energy.get("speed_cap_kp"))
    k_cap = (0.0025 if cap_raw is None else float(cap_raw)) if speed_cap_active else 0.0

    has_att_i = ki_att > 0.0
    has_thr_i = thr_loop and ki_thr > 0.0
    extra = 1 + (1 if has_att_i else 0) + (1 if has_thr_i else 0)
    nz = n + extra
    pos = n
    i_att = pos if has_att_i else None
    if has_att_i:
        pos += 1
    i_thr = pos if has_thr_i else None
    if has_thr_i:
        pos += 1
    i_e = pos

    a_aug = np.zeros((nz, nz))
    a_aug[:n, :n] = a_l
    a_aug[:n, i_e] += b_e
    if thr_loop:
        a_aug[:n, idx["vt"]] += b_t * (-kp_thr)
        if has_thr_i:
            a_aug[:n, i_thr] += b_t * ki_thr
    e_att = np.zeros(nz)
    e_att[:n] = -k_vs * hdot_row
    e_att[idx["alt"]] += -k_alt
    e_att[idx["theta"]] += -1.0
    if "vt" in idx:
        e_att[idx["vt"]] += k_cap
    if has_att_i:
        a_aug[i_att, :] = e_att
    if has_thr_i:
        a_aug[i_thr, idx["vt"]] = -1.0
    e_q = np.zeros(nz)
    e_q[idx["q"]] = 1.0
    e_ie = np.zeros(nz)
    e_ie[i_e] = 1.0
    e_cmd = k_rate * (e_q - kp_att * e_att)
    if has_att_i:
        e_cmd[i_att] = -k_rate * ki_att
    a_aug[i_e, :] = (e_cmd - e_ie) / tau_e
    if not np.all(np.isfinite(a_aug)):
        return {"ok": False, "reason": "yapısal kapalı çevrim sonlu değil"}
    try:
        stable = bool(np.all(np.linalg.eigvals(a_aug).real < 0.0))
    except np.linalg.LinAlgError:
        return {"ok": False, "reason": "yapısal kapalı çevrim özdeğerleri hesaplanamadı"}

    # Elevator döngüsü: tesis girdisi kesilir (gaz döngüsü kapalı kalır).
    a_open = a_aug.copy()
    a_open[:n, i_e] -= b_e
    b_inj = np.zeros(nz)
    b_inj[:n] = b_e
    k_row = np.zeros(nz)
    k_row[i_e] = -1.0
    elev_margin = _loop_margins(a_open, b_inj, k_row)
    if elev_margin is None:
        return {"ok": False, "reason": "yapısal elevator döngü marjı hesaplanamadı"}
    gm_e, pm_e = elev_margin
    gm_worst, pm_worst = gm_e, pm_e
    thr_margin: tuple[float, float] | None = None
    if thr_loop:
        # Gaz döngüsü: tesis girdisi kesilir (elevator döngüsü kapalı kalır).
        a_open_t = a_aug.copy()
        a_open_t[:n, idx["vt"]] -= b_t * (-kp_thr)
        if has_thr_i:
            a_open_t[:n, i_thr] -= b_t * ki_thr
        b_inj_t = np.zeros(nz)
        b_inj_t[:n] = b_t
        c_t = np.zeros(nz)
        c_t[idx["vt"]] = -kp_thr
        if has_thr_i:
            c_t[i_thr] = ki_thr
        thr_margin = _loop_margins(a_open_t, b_inj_t, -c_t)
        if thr_margin is not None:
            gm_worst = min(gm_worst, thr_margin[0])
            pm_worst = min(pm_worst, thr_margin[1])
    margin_ok = bool(stable and gm_worst >= MARGIN_GM_MIN_DB and pm_worst >= MARGIN_PM_MIN_DEG)
    return {
        "ok": True,
        "stable": stable,
        "margin_ok": margin_ok,
        "gain_margin_db": float(gm_worst),
        "phase_margin_db": float(pm_worst),
        "gain_margin_db_elevator": float(gm_e),
        "phase_margin_db_elevator": float(pm_e),
        "gain_margin_db_throttle": None if thr_margin is None else float(thr_margin[0]),
        "phase_margin_db_throttle": None if thr_margin is None else float(thr_margin[1]),
        "speed_cap_active": speed_cap_active,
        "vmax_kt": float(vmax_kt),
        "states": [name for name, _ in sorted(idx.items(), key=lambda kv: kv[1])],
        "elevator_lpf_tau_s": float(tau_e),
    }


def _empty_margins(method: str | None = None) -> dict[str, Any]:
    """Boş marj bloğu iskeleti (``method``: "structured" | "lqr" | None).

    ``worst_gain_margin_db``/``worst_phase_margin_deg`` eski adlar,
    ``worst_gm_db``/``worst_pm_deg`` kısa adlar (ikisi de aynı değeri taşır).
    """
    return {
        "ok": False,
        "method": method,
        "gain_margin_min_db": float(MARGIN_GM_MIN_DB),
        "phase_margin_min_deg": float(MARGIN_PM_MIN_DEG),
        "worst_gain_margin_db": None,
        "worst_phase_margin_deg": None,
        "worst_gm_db": None,
        "worst_pm_deg": None,
        "points": [],
        "skipped_points": [],
    }


def _set_margin_summary(block: dict[str, Any], worst_gm: float, worst_pm: float) -> None:
    """En dar kazanç/faz marjını yazar (eski + kısa adlı anahtarlar birlikte)."""
    block["worst_gain_margin_db"] = float(worst_gm)
    block["worst_phase_margin_deg"] = float(worst_pm)
    block["worst_gm_db"] = float(worst_gm)
    block["worst_pm_deg"] = float(worst_pm)


def _structured_margins(
    results: Sequence[Mapping[str, Any]],
    gains: Mapping[str, float],
    energy: Mapping[str, float],
    points: Sequence[Mapping[str, float]],
) -> dict[str, Any]:
    """Tüm noktalar için yapısal (structured) marj bloğu (``stage1_margins``).

    Dönüş şekli seçilen yöntem marj bloğuyla aynıdır: ``ok``, ``method``
    ("structured"), ``points`` [``point``, ``alt_ft``, ``vc_kt``,
    ``gain_margin_db``, ``phase_margin_db``, kanal başına
    ``*_elevator``/``*_throttle``, ``stable``, ``ok``], ``skipped_points``,
    ``gain_margin_min_db``, ``phase_margin_min_deg``, ``worst_gain_margin_db``,
    ``worst_phase_margin_deg``, ``worst_gm_db``, ``worst_pm_deg``.
    ``ok`` = en az bir nokta çözüldü ve TÜM çözülen noktaların marjları geçti.
    """
    block = _empty_margins("structured")
    margin_points: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    designs_ok = 0
    for index, result in enumerate(results):
        if not isinstance(result, Mapping):
            continue
        alt_ft, vc_kt = _point_alt_vc(result, index, points)
        point_name = f"point_{index}"
        design = _structured_point_margins(result, gains, energy)
        if not design.get("ok", False):
            skipped.append(
                {
                    "point": point_name,
                    "alt_ft": alt_ft,
                    "vc_kt": vc_kt,
                    "reason": str(design.get("reason")),
                }
            )
            continue
        designs_ok += 1
        record: dict[str, Any] = {
            "point": point_name,
            "alt_ft": alt_ft,
            "vc_kt": vc_kt,
            "gain_margin_db": float(design["gain_margin_db"]),
            "phase_margin_db": float(design["phase_margin_db"]),
            "gain_margin_db_elevator": float(design["gain_margin_db_elevator"]),
            "phase_margin_db_elevator": float(design["phase_margin_db_elevator"]),
            "stable": bool(design["stable"]),
            "ok": bool(design["margin_ok"]),
        }
        if design.get("gain_margin_db_throttle") is not None:
            record["gain_margin_db_throttle"] = float(design["gain_margin_db_throttle"])
        if design.get("phase_margin_db_throttle") is not None:
            record["phase_margin_db_throttle"] = float(design["phase_margin_db_throttle"])
        margin_points.append(record)
    block["points"] = margin_points
    block["skipped_points"] = skipped
    if margin_points:
        block["ok"] = bool(designs_ok > 0 and all(point["ok"] for point in margin_points))
        worst_gm = min(point["gain_margin_db"] for point in margin_points)
        worst_pm = min(point["phase_margin_db"] for point in margin_points)
        _set_margin_summary(block, worst_gm, worst_pm)
    return block


def _margin_slack(block: Mapping[str, Any]) -> float:
    """Marj bloğunun en dar payı (puan: min(GM−6 dB, PM−45°)); geçerliyse > 0."""
    points = block.get("points") or []
    if not points:
        return -1e9
    slack = 1e9
    for point in points:
        if not point.get("stable", True):
            return -1e9
        gm = _as_number(point.get("gain_margin_db"))
        pm = _as_number(point.get("phase_margin_db"))
        if gm is None or pm is None:
            return -1e9
        slack = min(slack, gm - MARGIN_GM_MIN_DB, pm - MARGIN_PM_MIN_DEG)
    return float(slack)


def _failing_channels(block: Mapping[str, Any]) -> set[str]:
    """Marj şartını geçmeyen kanallar: ``"throttle"`` / ``"elevator"``."""
    failing: set[str] = set()
    for point in block.get("points") or []:
        if point.get("ok", False):
            continue
        if not point.get("stable", True):
            failing.update(("throttle", "elevator"))
            continue
        gm_e = _as_number(point.get("gain_margin_db_elevator"))
        pm_e = _as_number(point.get("phase_margin_db_elevator"))
        if (gm_e is not None and gm_e < MARGIN_GM_MIN_DB) or (
            pm_e is not None and pm_e < MARGIN_PM_MIN_DEG
        ):
            failing.add("elevator")
        gm_t = _as_number(point.get("gain_margin_db_throttle"))
        pm_t = _as_number(point.get("phase_margin_db_throttle"))
        if (gm_t is not None and gm_t < MARGIN_GM_MIN_DB) or (
            pm_t is not None and pm_t < MARGIN_PM_MIN_DEG
        ):
            failing.add("throttle")
    return failing


#: Yapısal marj onarımı: kanal başına kazanım adayları (öncelik sırası).
#: Tek parametre adımları önce (throttle: kp yukarı → faz payı artar, sonra
#: ki aşağı; elevator: pitch kaskadı kazanımları ±%20–60), sonra throttle için
#: ikili (kp × ki) kombinasyonları denenir. Değerler ``_PARAM_BOUNDS`` içine
#: kırpılır — sınırlar/eşikler GEVŞETİLMEZ. Ölçüm (varsayılan uçak,
#: varsayılan kazanımlar): gaz kanalı PM 30.7–33.7° (< 45°) → kp 0.001→0.002
#: (×2, bant üst sınırı) ile PM 47–53°.
_STRUCTURED_REPAIR_LADDER: tuple[tuple[str, str, tuple[float, ...]], ...] = (
    ("throttle", "fw_throttle_kp", (1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0)),
    ("throttle", "fw_throttle_ki", (0.75, 0.5, 0.25, 0.0)),
    ("elevator", "fw_pitch_rate_kp", (0.8, 1.2, 0.65, 1.4, 0.5, 1.6)),
    ("elevator", "fw_pitch_att_kp", (0.8, 1.2, 0.65, 1.4)),
    ("elevator", "fw_pitch_vs_kp", (0.75, 1.25, 0.5, 1.5)),
    ("elevator", "fw_pitch_alt_kp", (0.75, 1.25, 0.5, 1.5)),
    ("elevator", "fw_pitch_att_ki", (0.004, 0.008, 0.0)),
)
_STRUCTURED_REPAIR_MAX_TRIALS: int = 96


def _margin_failure_text(block: Mapping[str, Any], prefix: str) -> str:
    """Marjı geçmeyen noktaları insan-okur metne çevirir."""
    failed = []
    for point in block.get("points") or []:
        if point.get("ok", False):
            continue
        gm = _as_number(point.get("gain_margin_db"))
        pm = _as_number(point.get("phase_margin_db"))
        failed.append(
            f"{point.get('point')} (GM {0.0 if gm is None else gm:.1f} dB, "
            f"PM {0.0 if pm is None else pm:.1f}°)"
        )
    return f"{prefix} marj şartı geçmedi (GM ≥ 6 dB, PM ≥ 45°): " + ", ".join(failed)


def _repair_structured_gains(
    results: Sequence[Mapping[str, Any]],
    gains: Mapping[str, float],
    energy: Mapping[str, float],
    points: Sequence[Mapping[str, float]],
    base_margins: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Yapısal marj şartı geçmiyorsa kazanımları güvenli bantta düzeltir.

    Sıra deterministiktir (tohumdan bağımsız): önce geçmeyen kanalların tek
    parametre adayları, sonra gaz kanalı için (kp, ki) ikilileri denenir.
    İlk geçen aday seçilir (tüm noktalarda GM ≥ 6 dB, PM ≥ 45°, kararlı).

    Returns:
        ``{"ok": bool, "gains": dict (14 STRUCTURED_PARAMS), "changed":
        {param: (eski, yeni)}, "margins": blok, "trials": int, "reason":
        str | None}``.
    """
    base = (
        dict(base_margins)
        if base_margins is not None
        else _structured_margins(results, gains, energy, points)
    )
    gains_now = {key: float(gains[key]) for key in STRUCTURED_PARAMS}
    if base.get("ok", False):
        return {"ok": True, "gains": gains_now, "changed": {}, "margins": base, "trials": 0, "reason": None}
    if not base.get("points"):
        return {
            "ok": False,
            "gains": gains_now,
            "changed": {},
            "margins": base,
            "trials": 0,
            "reason": "doğrusallaştırma noktası yok (yapısal marj hesaplanamadı)",
        }
    failing = _failing_channels(base) or {"throttle", "elevator"}
    best = {"slack": _margin_slack(base), "margins": base, "changed": {}}
    trials = 0

    def consider(trial: Mapping[str, float], changed: dict[str, tuple[float, float]]) -> dict[str, Any] | None:
        nonlocal trials, best
        if trials >= _STRUCTURED_REPAIR_MAX_TRIALS:
            return None
        trials += 1
        block = _structured_margins(results, trial, energy, points)
        slack = _margin_slack(block)
        if slack > best["slack"]:
            best = {"slack": slack, "margins": block, "changed": dict(changed)}
        if block.get("ok", False):
            return {
                "ok": True,
                "gains": dict(trial),
                "changed": dict(changed),
                "margins": block,
                "trials": trials,
                "reason": None,
            }
        return None

    for channel, key, scales in _STRUCTURED_REPAIR_LADDER:
        if channel not in failing or trials >= _STRUCTURED_REPAIR_MAX_TRIALS:
            continue
        bval = gains_now[key]
        for scale in scales:
            raw = bval + scale if key == "fw_pitch_att_ki" else bval * scale
            value = _clamp_param(key, raw)
            if abs(value - gains_now[key]) < 1e-12:
                continue
            trial = dict(gains_now)
            trial[key] = value
            found = consider(trial, {key: (gains_now[key], value)})
            if found is not None:
                return found
    if "throttle" in failing and trials < _STRUCTURED_REPAIR_MAX_TRIALS:
        kp_base = gains_now["fw_throttle_kp"]
        ki_base = gains_now["fw_throttle_ki"]
        for kp_scale in (1.25, 1.5, 1.75, 2.0):
            for ki_scale in (0.75, 0.5, 0.25):
                kp_new = _clamp_param("fw_throttle_kp", kp_base * kp_scale)
                ki_new = _clamp_param("fw_throttle_ki", ki_base * ki_scale)
                if abs(kp_new - kp_base) < 1e-12 and abs(ki_new - ki_base) < 1e-12:
                    continue
                trial = dict(gains_now)
                trial["fw_throttle_kp"] = kp_new
                trial["fw_throttle_ki"] = ki_new
                changed: dict[str, tuple[float, float]] = {}
                if abs(kp_new - kp_base) >= 1e-12:
                    changed["fw_throttle_kp"] = (kp_base, kp_new)
                if abs(ki_new - ki_base) >= 1e-12:
                    changed["fw_throttle_ki"] = (ki_base, ki_new)
                found = consider(trial, changed)
                if found is not None:
                    return found
    return {
        "ok": False,
        "gains": gains_now,
        "changed": {},
        "margins": best["margins"] if best["margins"].get("points") else base,
        "trials": trials,
        "reason": "yapısal marj şartı güvenli bant içindeki kazanım düzeltmeleriyle sağlanamadı",
    }


def _linearize_points(
    aircraft_def: Mapping[str, Any], reasons: list[str]
) -> tuple[list[Mapping[str, Any]], bool]:
    """``linearize_aircraft`` çağrısı (tüm ``LINEAR_POINTS``; tek çağrı).

    Returns:
        ``(results, attempted)``: doğrusallaştırma sonuçları (sözlük listesi)
        ve çağrının denendiği bilgisi. Hata/boş sonuçta ``([], ...)`` ve
        gerekçe ``reasons``'a eklenir. Nokta hataları sonuç listesinde
        ``ok=False`` kayıt olarak kalır.
    """
    points = [dict(point) for point in LINEAR_POINTS]
    try:
        from runner_jsbsim import linear as linear_module
    except Exception as exc:  # noqa: BLE001
        reasons.append(
            f"Aşama 2 atlandı: runner_jsbsim.linear import edilemedi ({type(exc).__name__}: {exc})"
        )
        return [], False
    linearize = getattr(linear_module, "linearize_aircraft", None)
    if not callable(linearize):
        reasons.append("Aşama 2 atlandı: runner_jsbsim.linear.linearize_aircraft çağrılabilir değil")
        return [], False
    try:
        results = linearize(copy.deepcopy(dict(aircraft_def)), copy.deepcopy(points))
    except Exception as exc:  # noqa: BLE001
        reasons.append(
            f"Aşama 2 atlandı: linearize_aircraft hata verdi ({type(exc).__name__}: {exc})"
        )
        return [], True
    if not isinstance(results, (list, tuple)) or not results:
        reasons.append("Aşama 2 atlandı: linearize_aircraft boş/geçersiz sonuç döndürdü")
        return [], True
    return [item for item in results if isinstance(item, Mapping)], True


def _lqr_design_from_results(
    results: Sequence[Mapping[str, Any]],
    stage1_gains: Mapping[str, float],
    reasons: list[str],
) -> dict[str, Any]:
    """Aşama 2 LQR/TECS tasarımı + marjlar (doğrusallaştırma sonuçları hazır).

    Nokta başına :func:`_lqr_for_point` kazancı + marjlar; tüm noktalarda
    geçerli tasarım varsa ``schedule`` (``tecs`` + ``point_i`` blokları).
    """
    points = [dict(point) for point in LINEAR_POINTS]
    point_records: list[dict[str, Any]] = []
    trim_points: list[dict[str, Any]] = []
    margin_points: list[dict[str, Any]] = []
    skipped_points: list[dict[str, Any]] = []
    schedule: dict[str, dict[str, float]] = {}
    designs_ok = 0
    for index, result in enumerate(results):
        if not isinstance(result, Mapping):
            continue
        alt_ft, vc_kt = _point_alt_vc(result, index, points)
        trim_raw = result.get("trim")
        trim_point: dict[str, Any] = {
            "alt_ft": alt_ft,
            "vc_kt": vc_kt,
            "ok": bool(result.get("ok", False)),
        }
        mach = _as_number(result.get("mach"))
        if mach is None:
            mach = _mach_from(alt_ft, vc_kt)
        trim_point["mach"] = float(mach)
        if result.get("reason"):
            trim_point["reason"] = str(result.get("reason"))
        if trim_raw is not None:
            trim_point["trim"] = _sanitize(trim_raw)
        modes = result.get("modes")
        if modes is not None:
            trim_point["modes"] = _sanitize(modes)
        trim_points.append(trim_point)

        design = _lqr_for_point(result, stage1_gains)
        point_name = f"point_{index}"
        if not design.get("ok", False):
            point_records.append(
                {
                    "point": point_name,
                    "alt_ft": float(alt_ft),
                    "vc_kt": float(vc_kt),
                    "ok": False,
                    "reason": str(design.get("reason")),
                }
            )
            skipped_points.append(
                {
                    "point": point_name,
                    "alt_ft": float(alt_ft),
                    "vc_kt": float(vc_kt),
                    "reason": str(design.get("reason")),
                }
            )
            continue
        designs_ok += 1
        block = dict(design["block"])
        block["alt_ft"] = float(alt_ft)
        block["vc_kt"] = float(vc_kt)
        block["mach"] = float(mach)
        trim_dict = trim_raw if isinstance(trim_raw, dict) else {}
        trim_theta = _pick_trim_number(trim_dict, ("theta",), degrees_to_rad=True)
        trim_alpha = _pick_trim_number(trim_dict, ("alpha", "aoa"), degrees_to_rad=True)
        # Komut düzeyi trim değerleri FGLinearization u0 vektöründen (norm):
        # u_names sırası (ThtlCmd, DaCmd, DeCmd, DrCmd) ya da ad eşlemesi.
        trim_elev: float | None = None
        trim_thr: float | None = None
        u0_raw = result.get("u0")
        u_names_raw = result.get("u_names")
        u0_list = _sanitize(u0_raw) if u0_raw is not None else None
        u_names_list = list(u_names_raw) if isinstance(u_names_raw, (list, tuple)) else []
        if isinstance(u0_list, list) and len(u0_list) >= len(u_names_list) and u_names_list:
            thr_col = _find_input(u_names_list, "throttle")
            elev_col = _find_input(u_names_list, "elevator")
            if thr_col is not None:
                trim_thr = _as_number(u0_list[thr_col])
            if elev_col is not None:
                trim_elev = _as_number(u0_list[elev_col])
        if trim_elev is None:
            trim_elev = _pick_trim_number(trim_dict, ("elevator_cmd", "elev_cmd", "elevator"))
        if trim_thr is None:
            trim_thr = _pick_trim_number(
                trim_dict, ("throttle_cmd", "thr_cmd", "throttle_cmd_norm")
            )
        if trim_theta is not None:
            block["trim_theta_rad"] = float(trim_theta)
        if trim_elev is not None:
            block["trim_elevator"] = float(trim_elev)
        if trim_thr is not None:
            block["trim_throttle"] = float(trim_thr)
        if trim_alpha is not None:
            block["trim_alpha_rad"] = float(trim_alpha)
        for key in list(block):
            if isinstance(block[key], bool) or not isinstance(block[key], (int, float)):
                del block[key]
        schedule[point_name] = {key: float(block[key]) for key in sorted(block)}
        margin_record = {
            "point": point_name,
            "alt_ft": float(alt_ft),
            "vc_kt": float(vc_kt),
            "gain_margin_db": float(design["gain_margin_db"]),
            "phase_margin_db": float(design["phase_margin_db"]),
            "stable": bool(design["stable"]),
            "ok": bool(design["margin_ok"]),
        }
        if "gain_margin_db_throttle" in block:
            margin_record["gain_margin_db_throttle"] = float(block["gain_margin_db_throttle"])
        if "phase_margin_db_throttle" in block:
            margin_record["phase_margin_db_throttle"] = float(block["phase_margin_db_throttle"])
        margin_points.append(margin_record)
        point_records.append(
            {
                "point": point_name,
                "alt_ft": float(alt_ft),
                "vc_kt": float(vc_kt),
                "ok": True,
                "margin_ok": bool(design["margin_ok"]),
                "gain_margin_db": float(design["gain_margin_db"]),
                "phase_margin_db": float(design["phase_margin_db"]),
                "band_note": list(design["band_note"]),
            }
        )

    if schedule:
        tecs_block = {
            "k_energy": float(_TECS_BLOCK_DEFAULTS["k_energy"]),
            "k_couple": float(_TECS_BLOCK_DEFAULTS["k_couple"]),
            "k_alt": float(stage1_gains["fw_pitch_alt_kp"]),
            "k_edot": float(stage1_gains["fw_pitch_vs_kp"]),
            "k_dist_p": float(stage1_gains["fw_throttle_kp"]),
            "k_dist_i": float(stage1_gains["fw_throttle_ki"]),
        }
        full_schedule: dict[str, dict[str, float]] | None = {"tecs": tecs_block}
        full_schedule.update(schedule)
    else:
        full_schedule = None

    margins = _empty_margins("lqr")
    margins["points"] = margin_points
    margins["skipped_points"] = skipped_points
    if margin_points:
        margins["ok"] = bool(designs_ok > 0 and all(point["ok"] for point in margin_points))
        worst_gm = min(point["gain_margin_db"] for point in margin_points)
        worst_pm = min(point["phase_margin_db"] for point in margin_points)
        _set_margin_summary(margins, worst_gm, worst_pm)
    if not schedule:
        reasons.append("Aşama 2: hiçbir noktada geçerli LQR tasarımı yapılamadı")
    elif not margins["ok"]:
        failed = [p["point"] for p in margin_points if not p["ok"]]
        reasons.append(
            "LQR marj şartı geçmedi (GM ≥ 6 dB, PM ≥ 45°): " + ", ".join(failed)
        )
    return {
        "points": point_records,
        "trim_points": trim_points,
        "margins": margins,
        "schedule": full_schedule,
    }

# --------------------------------------------------------------------------- ana giriş


def synthesize_autopilot(
    aircraft_def: dict,
    base_autopilot: dict,
    *,
    weights: dict | None = None,
    seed: int = 0,
) -> dict:
    """Bir gövde tanımı için otopilot sentezler (yapısal ayar → LQR/TECS seçimi).

    Args:
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü (doğrusallaştırma ve
            parça uçuşlarında kullanılır; değiştirilmez).
        base_autopilot: Taban ``autopilot_def`` sözlüğü; Aşama 1 kazanımları
            ``base_autopilot["gains"]`` üzerine merge edilir, diğer alanlar
            korunur (üst düzey ``flare_authority`` sentez çıktısında
            ``"twin"`` olarak yazılır — bkz. modül docstring).
        weights: Amaç ağırlıkları (``DEFAULT_WEIGHTS`` üzerine merge; 0 =
            kapat); ``None`` → varsayılanlar. Doğrulama: negatif/sayısal
            olmayan değer ``ValueError``/``TypeError``.
        seed: Arama tohumu ve ayar senaryosu tohumu
            (``1000 + (seed mod 1000)``; deterministik).

    Returns:
        dict: ``ok``, ``autopilot_def``, ``method`` (``"structured"`` |
        ``"lqr"``), ``margins`` (SEÇİLEN yöntemin marjları; ``method`` alanlı),
        ``stage1_margins`` (structured), ``stage2_margins`` (LQR),
        ``trim_points``, ``reasons``, ``stage1``, ``stage2``, ``objective``,
        ``elapsed_s``. ``stage1``: ``gains``, ``energy_guidance``,
        ``active_energy_guidance``, ``base_energy_guidance``, ``scores``,
        ``base_scores``, ``ok``, ``improved``, ``segment_calls``, ``segments``,
        ``tuning_scenario_seed``, ``tuning_pool`` (``seed``, ``descent``,
        ``flare``, ``sensor_noise``), ``scenarios`` (segment başına senaryo
        kimliği/arıza/gürültü bilgisi), ``margin_repair`` (yapısal marj
        onarımı kaydı ya da None). ``ok`` = Aşama 1 tamamlandı VE seçilen
        otopilotun marj şartı tüm noktalarda geçti (bkz. docstring "Seçim ve
        ok").

    Raises:
        TypeError: ``aircraft_def``/``base_autopilot`` sözlük değilse ya da
            ``weights`` türü uyumsuzsa.
        ValueError: ``weights`` değeri negatif/sonlu değilse ya da
            ``base_autopilot`` zorunlu alanları taşımıyorsa.
    """
    started = time.perf_counter()
    if not isinstance(aircraft_def, dict):
        raise TypeError(f"aircraft_def sözlük olmalı; gelen: {type(aircraft_def).__name__}")
    if not isinstance(base_autopilot, dict):
        raise TypeError(f"base_autopilot sözlük olmalı; gelen: {type(base_autopilot).__name__}")
    for required in ("name", "generation", "family", "source"):
        if required not in base_autopilot:
            raise ValueError(
                f"base_autopilot zorunlu alanı taşımıyor: {required!r} "
                "(autopilot_def sözleşmesi)"
            )
    merged_weights = _merge_weights(weights)
    reasons: list[str] = []

    base_copy = copy.deepcopy(dict(base_autopilot))
    start_gains = _start_gains(base_autopilot)
    structured_def = copy.deepcopy(base_copy)
    merged_gains = structured_def.get("gains")
    merged_gains = dict(merged_gains) if isinstance(merged_gains, dict) else {}
    merged_gains.update(start_gains)
    structured_def["gains"] = merged_gains
    structured_def["flare_authority"] = "twin"

    result: dict[str, Any] = {
        "ok": False,
        "autopilot_def": structured_def,
        "method": "structured",
        "margins": _empty_margins(None),
        "stage1_margins": _empty_margins("structured"),
        "stage2_margins": _empty_margins("lqr"),
        "trim_points": [],
        "reasons": reasons,
        "stage1": None,
        "stage2": None,
        "objective": {
            "weights": {key: float(value) for key, value in sorted(merged_weights.items())},
            "stage1": None,
            "stage2": None,
            "selected": None,
        },
        "elapsed_s": 0.0,
    }
    points = [dict(point) for point in LINEAR_POINTS]

    # ---- parça havuzu (segments) ----
    try:
        descent_scenarios, flare_scenarios = _tuning_pool(seed)
        scenarios_meta = _pool_scenarios_meta(
            descent_scenarios, flare_scenarios, _scenario_seed(seed)
        )
    except Exception as exc:  # noqa: BLE001
        reasons.append(f"Ayar senaryosu üretilemedi: {type(exc).__name__}: {exc}")
        result["elapsed_s"] = round(time.perf_counter() - started, 3)
        return result
    evaluator = _SegmentEvaluator(
        aircraft_def,
        base_autopilot,
        descent_scenarios,
        flare_scenarios,
        merged_weights,
    )
    per_move = len(descent_scenarios) + len(flare_scenarios)
    # Yapısal marj onarımı uygulanırsa onarılmış adayın havuz değerlendirmesi
    # için bir adaylık pay ayrılır (toplam stage1 çağrısı ≤ SEGMENT_CALL_BUDGET).
    search_budget = max(per_move, SEGMENT_CALL_BUDGET - per_move)
    try:
        stage1_raw = _search_stage1(evaluator, base_autopilot, int(seed), search_budget)
    except _SegmentsUnavailable as exc:
        reasons.append(f"Aşama 1 yapılamadı: {exc}")
        result["elapsed_s"] = round(time.perf_counter() - started, 3)
        return result
    except Exception as exc:  # noqa: BLE001 — parça çökmesi sentezi çökertmesin
        reasons.append(f"Aşama 1 parça değerlendirmesi hata verdi: {type(exc).__name__}: {exc}")
        result["elapsed_s"] = round(time.perf_counter() - started, 3)
        return result

    stage1_gains = {key: float(stage1_raw["gains"][key]) for key in STRUCTURED_PARAMS}
    stage1_eg_full = copy.deepcopy(dict(stage1_raw["energy_guidance"]))

    # ---- Aşama 2: doğrusallaştırma (TEK çağrı) + seçilen yöntemin marjları ----
    stage2_started = time.perf_counter()
    linear_results, linear_attempted = _linearize_points(aircraft_def, reasons)

    # Yapısal (structured) otopilotun kapalı çevrim marjları — uçan yasalar.
    stage1_margins = _structured_margins(
        linear_results, stage1_gains, stage1_eg_full, points
    )
    repair_record: dict[str, Any] | None = None
    if linear_results and not stage1_margins.get("ok", False):
        repair = _repair_structured_gains(
            linear_results, stage1_gains, stage1_eg_full, points, stage1_margins
        )
        repair_record = {
            "attempted": True,
            "trials": int(repair["trials"]),
            "margin_ok": bool(repair["margins"].get("ok", False)),
            "changed": {
                key: [float(pair[0]), float(pair[1])]
                for key, pair in repair["changed"].items()
            },
            "reason": repair.get("reason"),
            "applied": False,
        }
        if repair.get("ok", False) and repair["changed"]:
            objective_before = float(stage1_raw["objective"])
            repaired_gains = {key: float(repair["gains"][key]) for key in STRUCTURED_PARAMS}
            trial_eval = evaluator.evaluate(
                repaired_gains, stage1_raw["active_energy_guidance"]
            )
            stage1_gains = repaired_gains
            stage1_margins = repair["margins"]
            repair_record["applied"] = True
            repair_record["objective_before"] = objective_before
            repair_record["objective_after"] = float(trial_eval["objective"])
            repair_record["segment_calls"] = per_move
            stage1_raw = dict(stage1_raw)
            stage1_raw.update(
                {
                    "gains": dict(stage1_gains),
                    "objective": float(trial_eval["objective"]),
                    "scores": dict(trial_eval["scores"]),
                    "ok": dict(trial_eval["ok"]),
                    "segments": _clean_segments(trial_eval["segments"]),
                    "improved": list(stage1_raw["improved"])
                    + [f"repair:{key}" for key in repair["changed"]],
                    "segment_calls": int(evaluator.calls),
                }
            )

    stage1_def = copy.deepcopy(base_copy)
    merged = stage1_def.get("gains")
    merged = dict(merged) if isinstance(merged, dict) else {}
    merged.update(stage1_gains)
    stage1_def["gains"] = merged
    stage1_def["flare_authority"] = "twin"
    stage1_def["energy_guidance"] = copy.deepcopy(stage1_eg_full)
    result["stage1_margins"] = stage1_margins
    noise_ids = [item["scenario_id"] for item in scenarios_meta if item["sensor_noise"]]
    result["stage1"] = {
        "objective": float(stage1_raw["objective"]),
        "base_objective": float(stage1_raw["base_objective"]),
        "gains": {key: float(stage1_gains[key]) for key in STRUCTURED_PARAMS},
        "base_gains": dict(stage1_raw["base_gains"]),
        "energy_guidance": copy.deepcopy(stage1_eg_full),
        "active_energy_guidance": dict(stage1_raw["active_energy_guidance"]),
        "base_energy_guidance": dict(stage1_raw["base_energy_guidance"]),
        "scores": {key: float(value) for key, value in stage1_raw["scores"].items()},
        "base_scores": {key: float(value) for key, value in stage1_raw["base_scores"].items()},
        "ok": {key: bool(value) for key, value in stage1_raw["ok"].items()},
        "improved": list(stage1_raw["improved"]),
        "segment_calls": int(stage1_raw["segment_calls"]),
        "segments": stage1_raw["segments"],
        "tuning_scenario_seed": _scenario_seed(int(seed)),
        "tuning_pool": {
            "seed": _scenario_seed(int(seed)),
            "descent": [item["scenario_id"] for item in descent_scenarios],
            "flare": [item["scenario_id"] for item in flare_scenarios],
            "sensor_noise": noise_ids,
        },
        "scenarios": scenarios_meta,
        "margin_repair": repair_record,
    }
    result["objective"]["stage1"] = float(stage1_raw["objective"])
    result["autopilot_def"] = stage1_def

    # ---- Aşama 2: LQR/TECS tasarımı (aynı doğrusallaştırma sonuçları) ----
    if linear_results:
        lqr = _lqr_design_from_results(linear_results, stage1_gains, reasons)
    else:
        lqr = {
            "points": [],
            "trim_points": [],
            "margins": _empty_margins("lqr"),
            "schedule": None,
        }
    stage2_margins = lqr["margins"]
    result["stage2_margins"] = stage2_margins
    result["trim_points"] = lqr["trim_points"]
    schedule = lqr.get("schedule")
    stage2_record: dict[str, Any] = {
        "attempted": bool(linear_attempted),
        "points_ok": sum(1 for point in lqr["points"] if point.get("ok")),
        "points_total": len(lqr["points"]),
        "points": lqr["points"],
        "margin_ok": bool(stage2_margins.get("ok", False)),
        "objective": None,
        "selected": False,
        "reason": None,
        "segment_calls": 0,
        "elapsed_s": 0.0,
    }

    selected_margins = copy.deepcopy(stage1_margins)
    if schedule is not None and stage2_margins.get("ok", False):
        lqr_def = copy.deepcopy(stage1_def)
        lqr_def["gain_schedule"] = copy.deepcopy(schedule)
        lqr_def["architecture"] = "px4_cascaded_pid_tecs_lqr"
        lqr_def["fcs_blocks"] = [
            {"id": "tecs_energy_guidance", "type": "tecs", "params": {"pitch": "total_energy", "throttle": "energy_distribution"}},
            {"id": "lqr_gain_schedule", "type": "lqr", "params": {"points": float(len(schedule) - 1)}},
            {"id": "flare_servo", "type": "flare", "params": {"authority": 1.0 if lqr_def.get("flare_authority") == "twin" else 0.0}},
        ]
        try:
            calls_before = evaluator.calls
            lqr_eval = evaluator.evaluate_definition(lqr_def)
            stage2_record["segment_calls"] = evaluator.calls - calls_before
            lqr_objective = float(lqr_eval["objective"])
            stage2_record["objective"] = lqr_objective
            stage2_record["scores"] = {
                key: float(value) for key, value in lqr_eval["scores"].items()
            }
            stage2_record["ok"] = {key: bool(value) for key, value in lqr_eval["ok"].items()}
            stage2_record["segments"] = _clean_segments(lqr_eval["segments"])
            result["objective"]["stage2"] = lqr_objective
            if _better(lqr_objective, float(stage1_raw["objective"])):
                result["method"] = "lqr"
                result["autopilot_def"] = lqr_def
                result["objective"]["selected"] = float(lqr_objective)
                stage2_record["selected"] = True
                stage2_record["reason"] = "LQR aynı havuzda Aşama 1'i geçti"
                selected_margins = copy.deepcopy(stage2_margins)
            else:
                result["method"] = "structured"
                result["autopilot_def"] = stage1_def
                result["objective"]["selected"] = float(stage1_raw["objective"])
                stage2_record["selected"] = False
                stage2_record["reason"] = (
                    f"LQR aynı havuzda Aşama 1'i geçemedi "
                    f"(LQR {lqr_objective:.4f} ≥ Aşama 1 {stage1_raw['objective']:.4f})"
                )
                reasons.append(
                    "LQR aynı havuzda Aşama 1'i geçemedi "
                    f"(LQR {lqr_objective:.4f} ≥ Aşama 1 {stage1_raw['objective']:.4f}); "
                    "Aşama 1 (yapısal ayar) seçildi"
                )
        except Exception as exc:  # noqa: BLE001
            reasons.append(
                f"Aşama 2 LQR parça değerlendirmesi hata verdi: {type(exc).__name__}: {exc}"
            )
            result["method"] = "structured"
            result["autopilot_def"] = stage1_def
            result["objective"]["selected"] = float(stage1_raw["objective"])
            stage2_record["reason"] = f"LQR değerlendirme hatası: {type(exc).__name__}"
    else:
        result["method"] = "structured"
        result["autopilot_def"] = stage1_def
        result["objective"]["selected"] = float(stage1_raw["objective"])
        if schedule is not None and not stage2_margins.get("ok", False):
            stage2_record["reason"] = "Marj şartı geçmedi; LQR seçilmedi"
        elif schedule is None:
            stage2_record["reason"] = "LQR tasarımı yok"
        if schedule is None and not any("Aşama 2" in text for text in reasons):
            reasons.append("Aşama 2: LQR çizelgesi üretilemedi; Aşama 1 (yapısal ayar) seçildi")

    # Seçilen yöntemin marjları (``margins``) + ``ok`` = Aşama 1 tamam VE
    # seçilen otopilotun marj şartı tüm noktalarda geçti.
    selected_margins["method"] = result["method"]
    result["margins"] = selected_margins
    stage2_record["elapsed_s"] = round(time.perf_counter() - stage2_started, 3)
    result["stage2"] = stage2_record
    selected_ok = bool(selected_margins.get("ok", False))
    result["ok"] = bool(stage1_raw is not None and selected_ok)
    if not selected_ok:
        if result["method"] == "structured":
            if stage1_margins.get("points"):
                reasons.append(_margin_failure_text(stage1_margins, "Aşama 1 (structured)"))
        else:
            reasons.append(_margin_failure_text(stage2_margins, "LQR"))
        if not any("Marj" in text or "Aşama 2" in text for text in reasons):
            reasons.append("Marj şartı geçmedi ya da doğrusal model çözülemedi")
    result["elapsed_s"] = round(time.perf_counter() - started, 3)
    return result
