"""Otopilot sentezi (W12 D3.2/D3.3) — tam görev uçuşları + çevrim yapısı + LQR/TECS.

Tek giriş noktası :func:`synthesize_autopilot`::

    synthesize_autopilot(aircraft_def, base_autopilot, *, weights=None, seed=0,
                         flight_workers=None, flight_fn=None)

**Neden tam görev?** W12 D2/D3.1 sentezi yalnız 6 kısa parça (``run_segment``:
3 descent + 3 flare) üzerinde ayar yapıyordu; parça vekili tam görevin faz
3→4→5 durum taşınmasını, rüzgâr kaymasını, flare'ın 200 ft'ten itibaren
başlamasını ve temas anını görmediğinden KAPI 3 seed 47'de sentezli
otopilotlar taban gövdede 400 uçuşta 52 go-around + 51 sert iniş üretti
(LQR seçilen nesillerde phase-5 TECS dalışı; ayrıca şiddetli shear'da flare
mush'u). W12 D3.2'den itibaren **ANA ÖLÇÜT tam görev uçuşudur**
(``runner_jsbsim.flight.run_flight``: tam görev, ``use_twin_commands=True``,
``cruise_speedup=1.0``, telemetri yok). ``run_segment`` hiç çağrılmaz.

**Senaryo havuzu.** ``_scenario_seed(seed) = 1000 + (seed mod 1000)``;
``gen_mission_scenarios(20, seed=pool_seed)`` içinden **10 senaryoluk**
(``TUNING_POOL_SIZE``) çeşitlilik sınıflarını kapsayan alt küme deterministik
greedy örtme ile seçilir (``_tuning_pool``): her tohumda indeks 0 (rüzgârsız,
hafif, arızasız, cg=-0,05 m) çapa olarak dahildir; ardından kapalı sınıf
ağırlıkları en yüksek senaryo seçilir (rüzgârsız/arızasız hafif ve mümkünse
başka rüzgârsız-arızasız, ağır-arızasız, rüzgârlı/arızasız, sensor_noise,
engine, flap_gear, cg_shift, cg≤-0,03 / cg≥+0,03, hafif/ağır, rüzgârlı/shear,
şiddetli rüzgâr; W12.6: arıza fazı sınıfları ``engine_takeoff/climb/cruise/
approach/landing``, ``cg_shift_*``, ``flap_gear_*`` ve ``engine_heavy/light`` —
greedy havuz aynı arıza türünün farklı faz/ağırlık varyantlarını da kapsar).
Eşitlik tohum-türevli karıştırılmış sırayla bozulur; farklı
tohumlar farklı havuz üretir (MC indeksleri 10-19 tohumla değişir). Havuz
içeriği ``stage1.tuning_pool`` ve ``stage1.scenarios`` (sınıflar dâhil)
raporlanır.

**Amaç fonksiyonu (küçük daha iyi; uçuş başına).** ``_segment_score`` (ad
geriye uyum için korunur; eş anlamlı ``_flight_score``) bir tam görev
``run_flight`` özetini cezalandırır:

====================================  ========  ==============================================
anahtar                               varsay.   anlam
====================================  ========  ==============================================
``outcome_fail``                      100.0     ``outcome != full_success`` (herhangi bir başarısızlık)
``go_around``                         40.0      go-around / ``goaround_abort`` ek cezası
``hard_landing``                      40.0      ``hard_landing`` / ``max_g_land > 3,0`` ek cezası
``crash``                             60.0      kaza (``crash`` / ``crashed`` / ``crash_cause``)
``no_touchdown_float``                30.0      temassız biten float (``no_touchdown_float``)
``other_failure``                     20.0      diğer partial/failure (``runway_exit``, ``tailstrike``,
                                                ``shear_energy_unmanaged``, bilinmeyen)
``g_margin``                          4.0       ``max(0, max_g_land − 2,5)`` (3,0'a yaklaşma payı)
``g_excess``                          20.0      ``max(0, max_g_land − 3,0)`` (sert iniş eşiği aşımı)
``td_speed_error_kt``                 0.2       ``|td_speed_error_kt|`` (kt)
``sink_rate_ms``                      4.0       temas batışı (m/s)
``speed_track_rms_kt``                0.005     tam görev hız takip RMS'i (kt; W12.6: 0.02→0.005)
``alt_track_rms_ft``                  0.00012   tam görev irtifa takip RMS'i (ft; W12.6: 0.0005→0.00012)
``control_saturation_frac``           2.0       kontrol doygunluk oranı (0..1)
``fuel_per_nm_kg``                    0.0       ham mil başına yakıt (kg/nm; varsayılan kapalı)
``fuel_route_kg``                     0.10      sabit-rota yakıtı (kg; W12.5 80 nm ölçütü — W12.6)
====================================  ========  ==============================================

Tek uçuşluk başarısızlık cezası ≥ 100 puan olduğundan toplamda **tam başarı
oranı her şeyin önündedir** (havuzda 10/10 tam, 9/10 + 1 go-around'dan daima
daha iyidir); ardından G payı, batış, temas hızı hatası ve takip gelir.

**Yakıt terimi (W12.6).** Amaçtaki ``fuel_route_kg`` (``flight_summary``
1.4.0 sabit-rota yakıtı: yakıt 80 nm sabit rotaya indirgenir; KAPI 4
performans/birlikte tasarım ölçütünün aynısı — ham ``fuel_per_nm_kg``
DEĞİL) doğrusal terimdir; varsayılan ağırlık **0.10 puan/kg**
(``DEFAULT_WEIGHTS``). Kalibrasyon: tipik tam uçuşta terim ~27-35 puan;
ancak tek uçuşluk en küçük başarısızlık cezası 130 puan (``outcome_fail``
100 + ``no_touchdown_float`` 30; 130/0.10 = 1300 kg sabit-rota yakıtına
eşdeğer) olduğundan **güvenlik terimleri (outcome_fail 100, crash 60,
go_around/hard_landing 40, no_touchdown_float 30, g_margin 4×ΔG,
g_excess 20×ΔG) daima baskındır** — hiçbir yakıt kazancı tek bir uçuş
başarısızlığını (havuzda ~2700 kg) dengeleyemez. Yumuşak terimler arasında
yakıt ayırt edicidir: 5 kg (≈ %1.8) = 0.50 puan/uçuş ≈ 2.5 kt temas hızı
hatası ≈ 0.125 m/s batış ≈ 0.125 g G payı. W12.6'da takip RMS ağırlıkları
da düşürüldü (hız 0.02→0.005, irtifa 0.0005→0.00012): eski ağırlıklarla
DEFAULT AP'nin yakıt-verimli süzülme profili (rms_v≈80 kt, rms_h≈7300 ft)
sıkı-profilli W12 yörüngesine karşı 1000 ft başına 0.50 puan (≈5 kg yakıt)
cezalandırılıyordu ve sentez yakıt kaldıraçlarını hiç kabul edemiyordu.
Terim yalnız yakıt alanı sayısal olan uçuşlarda uygulanır (temassız uçuşta
alan yoktur; zaten ≥ 130 puan ceza alır). ``fuel_per_nm_kg`` anahtarı geriye
uyum için 0.0 ağırlıkla kalır. Yapı seçimi (8 yapı adayı) aynı ağırlıklı
amaçla yapıldığından yakıt farkı yapı tercihini de etkiler.
``weights`` verilirse varsayılanların üzerine merge edilir; eski anahtar
``no_touchdown`` → ``no_touchdown_float`` eşlenir; varsayılanda olmayan
anahtar özet alanında sayısal değer varsa doğrusal ağırlıkla uygulanır
(ör. ``fuel_per_nm_kg``, ``dive_sink_ms``), yoksa yok sayılır (``objective.
weights``'ta görünür). Negatif/sayısal olmayan değer hata verir.

**Çevrim yapısı kütüphanesi (W12 D3.3).** ``autopilot_def["loop_structure"]``
beş çevrim ailesinden seçim taşır (``px4_twin.controller._parse_loop_structure``):

* ``pitch_vertical``: ``direct`` (W12 alt→pitch) | ``cascade_vs`` (dış
  alt→hdot_sp, iç VS PI → pitch; kazanımlar ``fw_vs_*``)
* ``pitch_rate``: ``p`` | ``pi`` (``fw_pitch_rate_ki``, koşullu anti-windup)
* ``flare``: ``sink_pi`` | ``sink_pi_hddot`` (``fw_flare_hddot_kp`` ile
  hddot sönümleme/önsezi iç çevrimi)
* ``speed``: ``pi`` | ``pi_accel`` (``fw_throttle_accel_ff`` ivme ileri beslemesi)
* ``low_alt_guard``: ``False`` | ``True`` (``fw_sink_guard_*`` alçak irtifa
  batış koruması)

Blok yokken controller bayt-eşit eski yoldur. Sentez Aşama 1'de önce **yapı
araması** yapar: ``base`` (tüm varsayılan çevrimler) + 7 güvenli alternatif
(``rate_pi``, ``flare_hddot``, ``rate_pi+flare_hddot``,
``cascade_vs+flare_hddot+speed_accel``, ``low_alt_guard+flare_hddot``,
``low_alt_guard+speed_accel``, ``low_alt_guard+flare_hddot+speed_accel``;
sıra tohumla karışır), başlangıç kazanımları/enerji varsayılanlarıyla ve
aktif çevrim parametrelerinin başlangıç değerleriyle tam görev havuzunda
koşulur (8 havuz koşumu = 80 uçuş çağrısı). En düşük amaçlı yapı seçilir
(eşitlikte ``base`` korunur → kötü yapı seçilmez); ``stage1.loop_search``
aday skorlarını/seçileni raporlar. Sonra
kazanım/parametre koordinat inişi **seçilen yapı üzerinde** yürür; arama
sırası: aktif çevrim parametreleri (``LOOP_PARAMS``), sonra ``ENERGY_PARAMS``
(23 enerji/iniş parametresi; **W12.6'da yakıt-duyarlı öncelik sırası**: önce
iniş profili/yakıt kaldıraçları — ``p3_theta_min_rad``, ``p4_theta_min_rad``,
``p5_theta_min_rad``, ``p3_speed_margin_kt``, ``p5_speed_margin_kt``,
``low_speed_thr_kp``, ``p4_margin_lo_kt``, ``p4_margin_hi_kt``,
``speed_cap_max_rad``, ``sb_margin_kt``, ``sb_off_kt``,
``p5_flat_theta_min_rad`` — ardından flare/iniş güvenlik ve tempo
parametreleri ile düşük-itki tırmanış koruması ``climb_speed_guard_kt``),
sonra tohumla karıştırılmış ``STRUCTURED_PARAMS`` (14 kazanım). Adımlar
kaba seçildi (tek adım varsayılandan yakıt-duyarlı uca ~1 hamlede ulaşır),
böylece sınırlı bütçede koordinat inişi yakıt kaldıraçlarını gerçekten
deneyebilir.

**Bütçe ve süre.** Havuz 10 senaryo, aday başına 10 tam görev uçuşu
(``per_move = 10``); ``FLIGHT_CALL_BUDGET = 300`` uçuş çağrısı = 30 adaylık
(8 yapı adayı + en çok 20 parametre adayı + 1 marj onarımı değerlendirmesi +
1 LQR değerlendirmesi; W12.6: 240 → 300, yakıt kaldıraçlarına arama payı).
Tam görev uçuşu ~6-8 sn; havuz içi senaryolar ``ProcessPoolExecutor`` ile
paralel (varsayılan ``min(10, cpu, havuz)`` işçi; ``flight_workers``
parametresi ya da ``W12_SYNTH_FLIGHT_WORKERS`` ortam değişkeni;
``flight_workers=1`` / ``flight_fn`` enjeksiyonu seri ve test dostu).
Ölçüm: 10 işçiyle havuz koşumu ~9-11 sn → tek sentez ~5,5-7 dk. Sonuçlar
gönderim sırasına göre toplanır, toplamlar sabit havuz sırasında yapılır;
aynı girdiyle ``elapsed_s`` dışındaki her alan birebir aynıdır.
``stage1.segment_calls = 0``'dır (segment çağrısı yok); gerçek uçuş sayısı
``stage1.flight_calls`` (ve ``stage2.flight_calls``) alanındadır.
``SEGMENT_CALL_BUDGET = 108`` yalnız geriye uyum için bırakılmıştır (kullanılmaz).

**Marj onarımı ve LQR.** Aşama 2 değişmedi: ``_linearize_points`` (5 nokta) →
``_structured_margins`` → gerekirse ``_repair_structured_gains`` (onarılan
kazanım tam görev havuzunda 1 adaylık bütçeyle değerlendirilir; yeni kazanım
kabul edilir) → ``_lqr_design_from_results``. LQR ancak ``stage2_margins``
geçer, tasarım üretilir VE bütçe kalırsa (1 adaylık = 10 uçuş) aynı tam görev
havuzunda değerlendirilir; Aşama 1'den KESİN daha düşük amaç verirse seçilir,
aksi hâlde (ya da bütçe yoksa) ``method = "structured"`` kalır (gerekçe
``reasons``/``stage2.reason``). LQR tanımı seçilen ``loop_structure`` ve
enerji bloğunu taşır; controller faz-5 alçak irtifada TECS yerine W12
yasasını uygular.

Çıktı sözleşmesi (mevcut anahtarlar korunur): ``ok, autopilot_def, method,
margins, stage1_margins, stage2_margins, trim_points, reasons, stage1,
stage2, objective, elapsed_s``. ``stage1``: ``objective, base_objective,
gains, base_gains, loop_gains, base_loop_gains, energy_guidance,
active_energy_guidance, base_energy_guidance, loop_structure,
loop_structure_id, loop_search {candidates, selected}, scores, base_scores,
ok, base_ok, improved, accepted_moves, segment_calls (0), flight_calls,
flight_call_budget, flight_workers, pool_size, full_successes,
base_full_successes, full_rate, class_counts, flights, base_flights, segments
(= flights; eski ad korunur), tuning_scenario_seed, tuning_pool {seed, size,
indices, scenarios, sensor_noise}, scenarios, margin_repair``. ``stage2``:
``attempted, points_ok, points_total, points, margin_ok, objective, selected,
reason, segment_calls (0), flight_calls, elapsed_s`` (+ skorlar).
``ok`` = Aşama 1 tamamlandı VE seçilen otopilotun marj şartı tüm noktalarda
geçti (davranış W12 D2 ile aynı).

Tembel bağımlılıklar: ``runner_jsbsim.flight``, ``scenarios.mission``,
``runner_jsbsim.linear``, ``numpy``/``scipy`` çağrı anında import edilir;
modül importu stdlib dışı paket yüklemez ve JSBSim çağırmaz.

Sahiplik: A2 (W12 D2/D3.2/D3.3) — ``px4_twin/*``.
"""

from __future__ import annotations

import copy
import math
import os
import random
import statistics
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor
from typing import Any, Self

from px4_twin.controller import (
    _EG_DEFAULTS,
    _ELEVATOR_FILTER_TAU,
    _LOOP_PARAM_DEFAULTS,
    DEFAULT_GAINS,
)

__all__ = [
    "CLIMB_PARAMS",
    "DEFAULT_WEIGHTS",
    "ENERGY_PARAMS",
    "FLIGHT_CALL_BUDGET",
    "HARD_LANDING_MAX_G",
    "LINEAR_POINTS",
    "LOOP_CANDIDATES",
    "LOOP_PARAMS",
    "LQR_Q",
    "LQR_R",
    "MARGIN_GM_MIN_DB",
    "MARGIN_PM_MIN_DEG",
    "SEGMENT_CALL_BUDGET",
    "STRUCTURED_PARAMS",
    "TUNING_POOL_SIZE",
    "synthesize_autopilot",
]

# --------------------------------------------------------------------------- sabitler

#: Aşama 1'de aranan 14 yapısal kazanım (sıra deterministiktir; adlar W12
#: D2'den beri korunur). Bantlar ``_PARAM_BOUNDS``; 4 ``fw_flare_pitch_*``
#: kazanımı twin+eg flare'ı altında ikincil olsa da (pitch tutum P'si
#: ``fw_flare_pitch_kp`` hariç) eski tanımlarla uyum için kümede kalır.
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

#: Parametre başına (alt, üst, adım) sınırları (DAR GÜVENLİ BANTLAR; W12 D2
#: ölçümüyle kalibre: geniş bantlı arama tam görevde 39/40 → 31/40 üretmişti).
#: Değer [alt, üst] içine kırpılır; adım 1. süpürmede tam, 2. süpürmede yarıdır.
_PARAM_BOUNDS: dict[str, tuple[float, float, float]] = {
    "fw_pitch_alt_kp": (0.00045 * 0.70, 0.00045 * 1.30, 0.00045 * 0.12),
    "fw_pitch_vs_kp": (0.0022 * 0.70, 0.0022 * 1.35, 0.0022 * 0.12),
    "fw_pitch_att_kp": (2.2 * 0.75, 2.2 * 1.25, 2.2 * 0.10),
    "fw_pitch_att_ki": (0.0, 0.01, 0.005),
    "fw_pitch_rate_kp": (1.5 * 0.75, 1.5 * 1.25, 1.5 * 0.10),
    "fw_throttle_kp": (0.001 * 0.5, 0.001 * 2.0, 0.001 * 0.25),
    # W12.6: ki alt sınırı 0.0002 → 0.0001 (yakıt kaldıracı: düşük integral
    # kazancı seyir/tırmanışta hafif düşük hız → daha az yakıt; 1040'da
    # 0.0002→0.0001 rota yakıtı −%0.39→−%0.91, paired medyan +%0.18→−%0.19,
    # 40/40 korunuyor).
    "fw_throttle_ki": (0.0004 * 0.25, 0.0004 * 2.0, 0.0004 * 0.25),
    "fw_roll_att_kp": (2.2 * 0.60, 2.2 * 1.40, 2.2 * 0.15),
    "fw_roll_rate_kp": (1.0 * 0.60, 1.0 * 1.40, 1.0 * 0.15),
    "fw_roll_xtk_kp": (0.004 * 0.50, 0.004 * 1.50, 0.004 * 0.20),
    "fw_flare_pitch_kp": (3.6, 5.8, 0.5),
    "fw_flare_pitch_hdot_gain": (0.0028, 0.0060, 0.0005),
    "fw_flare_pitch_sink_fps": (3.0, 4.2, 0.4),
    "fw_flare_pitch_engage_agl_ft": (30.0, 60.0, 6.0),
}

#: W12 enerji/iniş yönlendirmesi parametreleri (``energy_guidance`` bloğu;
#: ÖNCELİK SIRASI: önce bunlar aranır). W12 D3.2: ``low_speed_thr_kp`` ve
#: ``low_speed_thr_margin_kt`` eklendi (faz-5 düşük-hız itki desteği; şiddetli
#: rüzgâr kaymasında 140 kt'ye düşüp 15° burunla mush olup 3-5 g sert iniş
#: üretiyordu). **W12.6 (yakıt-duyarlı sentez):** yakıt tanısı (bkz. rapor):
#: sentezli AP ile DEFAULT AP arasındaki yakıt farkı faz 3-5'te oluşuyordu —
#: W12 varsayılanları faz-3 dalışını derin (−0.35 rad) tutup 8000 ft hedefine
#: erken iniyor, faz-4/5'te hız tavanı + düşük eşikli speedbrake + düz uçuş
#: harmanı ile yavaş/alçak bir finâle zorlayıp son yaklaşmada gaz yakıyordu;
#: DEFAULT AP ise sığ faz-3 süzülmesi + dik faz-4 dalışı + yüksek hızlı inişle
#: neredeyse tamamen rölantide uçuyor. Bu yüzden aranabilir küme genişletildi:
#: ``p3_theta_min_rad``, ``p5_theta_min_rad``, ``p3_speed_margin_kt``,
#: ``sb_margin_kt``, ``sb_off_kt``, ``p5_flat_theta_min_rad`` (mevcut
#: ``_EG_DEFAULTS`` alanları) + W12.6 düşük-itki tırmanış koruması
#: ``climb_speed_guard_kt`` (controller; varsayılan 0 = kapalı → eski
#: tanımlar bayt-eşit). Sabit kalan diğer EG parametreleri
#: ``_EG_DEFAULTS``'tan gelir; sıra = koordinat inişi önceliği (bütçe sınırlı
#: olduğundan yakıt kaldıraçları önce).
ENERGY_PARAMS: tuple[str, ...] = (
    "p3_theta_min_rad",
    "low_speed_thr_kp",
    "p4_margin_lo_kt",
    "p4_margin_hi_kt",
    "sb_off_kt",
    "p5_flat_theta_min_rad",
    "p4_theta_min_rad",
    "p5_theta_min_rad",
    "speed_cap_max_rad",
    "flare_td_sink_fps",
    "flare_sched_agl_ft",
    "flare_sched_agl_lo_ft",
    "flare_sink_fps",
    "sb_margin_kt",
    "p3_speed_margin_kt",
    "p5_speed_margin_kt",
    "flare_engage_agl_ft",
    "flare_hold_kp",
    "flare_hold_ki",
    "flare_hold_margin_kt",
    "low_speed_thr_margin_kt",
    "p5_theta_max_rad",
    "xtk_bank_limit_rad",
    "climb_speed_guard_kt",
)

#: Sentez başlangıç enerji değerleri (``_EG_DEFAULTS`` üzerine ölçülmüş
#: sapmalar; ``start_eg`` ve ``base_energy_guidance`` bu değerleri taşır).
#: ``xtk_bank_limit_rad=0.40``: W12.6 asimetrik-itki yanal sapma düzeltmesi —
#: 2 motorlu tabanda tek motor kaybıyla kalkışta (m145-000006) uçak 1,3 km
#: yana sürüklenip İNİS'te go-around üretiyordu; 0.40 rad yatış tavanıyla 40/40
#: (w12base 39/40). Varsayılan (0.20) eski tanımlar için bayt-eşit kalır.
_EG_START: dict[str, float] = {
    # W12.7 gövde-aile dayanıklılığı (W12.6 yakıt-duyarlı başlangıç üzerine):
    # p3 dalış tabanı −0.05 (W12.6) → −0.20. W12.6'nın sığ dalışı yüksek
    # kaldırmalı/düşük sürüklemeli aday gövdelerde faz-5'e çok yüksekte girip
    # geç/hızlı finâle yol açıyordu; DEFAULT −0.35 ise eski w126 finalist
    # gövdelerinde sert iniş üretiyordu. −0.20 orta noktası iki gövde setinde
    # de hedefi karşılar: w126 finalistleri (eski codesign) 13/20 güvenli,
    # güncel codesign gövdeleri 10/20 güvenli; taban gövdede 44+145 kapısı
    # 40/40 ve resmî rota yakıtı −%0.72 (DEFAULT'a göre; −0.05: −%0.59 ama
    # yeni gövdede 6/20; −0.35: −%0.60 ama eski gövdede 6/20). Düşük-hız itki
    # desteği kapalı, p4 hız tavanı payları 15 kt, sb_off 200. Koordinat
    # inişi kapalıdır (bkz. ``_PARAM_SEARCH_ENABLED``).
    "p3_theta_min_rad": -0.20,
    "low_speed_thr_kp": 0.0,
    "p4_margin_lo_kt": 15.0,
    "p4_margin_hi_kt": 15.0,
    "sb_off_kt": 200.0,
    "xtk_bank_limit_rad": 0.40,
    # W12.10: alçalma hız tavanı 300 → 350 kt. Düşük sürtünmeli gövde 300 kt'ta
    # yaklaşmaya 13.300 ft'te girip 26° dalıyor, piste geç ve hızlı varıyordu.
    # Elenen üç verimli gövde 750/750 (önce 746) ve güvenlik kapısını geçti;
    # hız sapması ~10 kt azaldı. Tek başına ~%0,9 yakıt harcar; kazancı, açtığı
    # hız payını kullanan daha hızlı tırmanışla gelir (``_CLIMB_LAW_CANDIDATES``).
    "p3_speed_margin_kt": 200.0,
    # W12.10: temas batışı 2,0 → 1,6 ft/s. Motor arızasının palyesi ayrı olduğu
    # için normal iniş yumuşatılabilir; 1,4'te bir uçuş pistte süzülüp inemedi.
    "flare_td_sink_fps": 1.6,
}


#: W12.7 gövde-aile dayanıklılığı için sabit (aranmayan) EG başlangıçları:
#: ``gear_up_flare_td_sink_fps=1.5`` — flap_gear arızasında takım yukarı
#: kilitliyken (göbek inişi) W12 flare PI'si trim referansı üzerine binerek
#: süzülür ve 1,5 ft/s (~0,46 m/s) temas batışıyla iner (kapalıyken aday
#: gövdelerde 2-5 m/s temas / float); ``flare_thr_sink_kp=0.075`` — flare
#: alt bölgesinde (AGL ≤ ``flare_sched_agl_ft``) batış hedefi aşımına gaz
#: desteği (gaz/(ft/s), 0.5 ft/s ölü bant). Ağır (12000 kg) ve tek motorlu
#: inişlerde hız düşüp F16 FBW alfa sınırlayıcısı flare yetkisini kısarken
#: itki açığı kapatır; taban gövdede kapı/geçit sonuçları korunur.
_EG_FIXED_START: dict[str, float] = {
    "gear_up_flare_td_sink_fps": 1.5,
    "flare_thr_sink_kp": 0.075,
    # W12.9 motor arızası palyesi (yalnız arızada etkin).
    "eo_flare_sink_fps": 8.0,
    "eo_flare_sched_agl_ft": 70.0,
    "eo_flare_sched_agl_lo_ft": 15.0,
    # W12.11 son yaklaşma daha geç sığlaşır (1100 → 950 ft). 800 ft'te 600 uçuşta
    # sert iniş 3 → 1, ama temas hızı hatası 14 kt'a çıkıyordu (sınır 15). 950'de
    # 4 gövdede 160/160, hata 8-11 kt, yakıt ~%0,1 daha az.
    "p5_flat_agl_hi_ft": 950.0,
}


#: Tırmanış yasası (``takeoff_vc_cap_kt`` KCAS, ``climb_speed_kt`` KTAS); amacı
#: düşürüyorsa seçilir. Neden gerekli: eski yasa kalkışta 40 sn tam askeri güçte
#: kalıp ~580 KCAS'a hızlanıyor, sonra profil 350 kt'yi KTAS sanıp irtifada yavaş
#: tırmanıyordu (profil alçakta IAS verir).
#: W12.10: W12.8 dört adayı 10 uçuşluk havuzda hız sapmasına göre eliyordu. O
#: havuzda ölçüm ±%4-6 oynar, seçim tohuma göre değişir ve ortak otopilotla bütün
#: koşuya taşınırdı. Şimdi tek değer, 7 evrilmiş gövdede 1.000 uçuşta sınanmış
#: olanıdır (hızlı alçalmayla birlikte hız sapması +%2-8). Gövdeye uyarlama 40
#: senaryoda doğrulayan uçuş yasası evriminin, veto 250 uçuşluk onayın işidir.
#: W12.11: 445 → 415 KTAS. 445 yalnız olgun gövdelerde denenmişti; başlangıç
#: gövdesinde hız sapması +%9,2 (sınır +%10), ilk nesil adaylarında +%10-12 idi ve
#: 250/250 uçan iki adayın terfisini engelledi. 415: +%3-6, bedeli ~%0,5 yakıt.
#: Olgun gövdede payı uçuş yasası evrimi yeniden kullanabilir.
CLIMB_PARAMS: tuple[str, ...] = ("takeoff_vc_cap_kt", "climb_speed_kt")
_CLIMB_LAW_CANDIDATES: tuple[tuple[float, float], ...] = ((250.0, 415.0),)


def _pool_speed_rms(evaluation: Mapping[str, Any]) -> float | None:
    """Havuz uçuşlarının medyan ``speed_track_rms_kt`` değeri (yoksa ``None``)."""
    values = [
        float(value)
        for flight in evaluation["flights"].values()
        if isinstance(value := flight.get("speed_track_rms_kt"), (int, float))
        and math.isfinite(value)
    ]
    return float(statistics.median(values)) if values else None


def _start_eg() -> dict[str, float]:
    """Sentez başlangıç EG değerleri (``_EG_DEFAULTS`` + ``_EG_START``).

    W12.7: ``_EG_FIXED_START`` anahtarları (ENERGY_PARAMS dışı, sabit) da
    eklenir; ``best_eg`` bu değerleri taşır ve AP tanımının
    ``energy_guidance`` bloğuna yazılır.
    """
    eg = {
        key: float(_EG_START.get(key, _EG_DEFAULTS[key])) for key in ENERGY_PARAMS
    }
    for key, value in _EG_FIXED_START.items():
        eg[key] = float(value)
    return eg

#: Enerji parametresi başına (alt, üst, adım). ``flare_td_sink_fps`` alt
#: sınırı 1,0 ft/s: daha düşük hedefler (≤1,0) tam görev havuzunda float
#: (``no_touchdown_float``) üretiyordu; 1,0-3,0 bandı güvenli. W12.6: yakıt
#: kaldıracı parametrelerinde adımlar KABA seçildi — koordinat inişi her
#: parametreyi birinci sırada bir (ikinci dalgada yarım) adım oynatabildiğinden
#: varsayılan değerden yakıt-duyarlı uca (ör. ``p3_theta_min_rad`` −0.35 →
#: −0.05) tek hamlede ulaşılır. Bantlar ölçümle daraltıldı: sert sınırlar
#: (ör. ``p4_theta_min_rad`` −0.50 altına inilmez; daha derin dalış
#: hard_landing/crash üretti) ve güvenli uçlar korunur.
_EG_BOUNDS: dict[str, tuple[float, float, float]] = {
    "p3_theta_min_rad": (-0.35, -0.05, 0.30),
    "p4_theta_min_rad": (-0.50, -0.24, 0.20),
    "p5_theta_min_rad": (-0.30, -0.08, 0.18),
    "p3_speed_margin_kt": (150.0, 320.0, 100.0),
    "p5_speed_margin_kt": (20.0, 120.0, 60.0),
    "low_speed_thr_kp": (0.0, 0.03, 0.03),
    "p4_margin_lo_kt": (15.0, 260.0, 155.0),
    "p4_margin_hi_kt": (15.0, 300.0, 200.0),
    "speed_cap_max_rad": (0.0, 0.12, 0.06),
    "sb_margin_kt": (0.0, 120.0, 40.0),
    "sb_off_kt": (120.0, 240.0, 40.0),
    "p5_flat_theta_min_rad": (-0.14, -0.02, 0.05),
    "flare_td_sink_fps": (1.0, 3.0, 0.25),
    "flare_sink_fps": (5.0, 10.0, 1.0),
    "flare_engage_agl_ft": (140.0, 280.0, 40.0),
    "flare_sched_agl_ft": (50.0, 160.0, 20.0),
    "flare_sched_agl_lo_ft": (10.0, 50.0, 10.0),
    "flare_hold_kp": (0.006, 0.024, 0.003),
    "flare_hold_ki": (0.002, 0.008, 0.001),
    "flare_hold_margin_kt": (20.0, 120.0, 20.0),
    "low_speed_thr_margin_kt": (5.0, 30.0, 5.0),
    "p5_theta_max_rad": (0.04, 0.22, 0.04),
    "xtk_bank_limit_rad": (0.20, 0.60, 0.20),
    "climb_speed_guard_kt": (0.0, 300.0, 120.0),
}

#: Çevrim kütüphanesi parametreleri (``gains`` içinde ``fw_*``; yalnız seçilen
#: ``loop_structure`` çevrimlerinin aktif parametreleri aranır). Sıra öncelik
#: sırasıdır: ağırlık merkezi dikey kaskad parametreleri, sonra rate PI,
#: flare hddot, hız ivme FF, batış koruması.
LOOP_PARAMS: tuple[str, ...] = (
    "fw_vs_alt_kp",
    "fw_vs_kp",
    "fw_vs_ki",
    "fw_vs_hdot_max_fps",
    "fw_vs_low_agl_fps",
    "fw_vs_blend_agl_ft",
    "fw_pitch_rate_ki",
    "fw_flare_hddot_kp",
    "fw_throttle_accel_ff",
    "fw_sink_guard_kp",
    "fw_sink_guard_agl_ft",
    "fw_sink_guard_sink_fps",
)

#: Çevrim parametresi başına (alt, üst, adım) sınırları.
_LOOP_BOUNDS: dict[str, tuple[float, float, float]] = {
    "fw_vs_alt_kp": (0.02, 0.12, 0.02),
    # W12 D3.3: cascade_vs iç VS çevrimi kp>=0.008 ve ki>=0.0005 ile ağır
    # rüzgâr kayması/aft CG'de (m44-000003, m145-000011) 6 m/s batış zarfını
    # koruyor; daha zayıf iç çevrim 150 ft altında sink_rate/çarpma üretiyordu.
    "fw_vs_kp": (0.008, 0.012, 0.002),
    "fw_vs_ki": (0.0005, 0.0015, 0.00025),
    "fw_vs_hdot_max_fps": (40.0, 110.0, 15.0),
    "fw_vs_low_agl_fps": (6.0, 18.0, 3.0),
    "fw_vs_blend_agl_ft": (1500.0, 4000.0, 500.0),
    "fw_pitch_rate_ki": (0.0, 0.3, 0.05),
    "fw_flare_hddot_kp": (0.0, 0.0036, 0.0006),
    "fw_throttle_accel_ff": (0.0, 0.05, 0.01),
    "fw_sink_guard_kp": (0.005, 0.06, 0.01),
    "fw_sink_guard_agl_ft": (200.0, 600.0, 75.0),
    "fw_sink_guard_sink_fps": (8.0, 18.0, 2.0),
}

#: Tam görev çağrısı bütçesi (``run_flight`` çağrı sayısı; önbellek düşülmüş).
#: 300 = 30 havuz koşumu (10 uçuş/havuz): 8 yapı adayı (80) + en çok 20
#: parametre adayı (200) + 1 marj onarımı (10) + 1 LQR değerlendirmesi (10).
#: W12.6: 240 → 300 (yakıt kaldıraçları ve arıza koruması için arama payı;
#: 10 işçiyle tek sentez ~5,5-7 dk).
FLIGHT_CALL_BUDGET: int = 360

#: Geriye uyum (W12 D2/D3.1 parça çağrısı bütçesi); yeni sentezde KULLANILMAZ —
#: ``stage1.segment_calls = 0``, gerçek sayaç ``flight_calls``'tur.
SEGMENT_CALL_BUDGET: int = 108

#: Ayar havuzu boyutu (tam görev senaryosu; 20'lik havuzdan seçilir).
TUNING_POOL_SIZE: int = 10
#: Seçim kaynağı havuz boyutu (senaryo üreticisi sayıya duyarlıdır; 20 şart).
_SOURCE_POOL_SIZE: int = 20
#: Ayar havuzu kaynağı: kaç ardışık tohumun 20'lik havuzu birleştirilir
#: (W12.6: 1 → 4; kanonik ağır arıza şablonlarının tüm başlangıç fazlarını
#: kapsamak için; bkz. ``_tuning_sources``).
_SOURCE_POOL_SEEDS: int = 1
#: Yapı aramasında ``base`` dışında koşulacak aday sayısı (toplam 8 havuz koşumu).
_LOOP_SEARCH_SLOTS: int = 7
#: Varsayılan iç paralellik işçi üst sınırı (W12.6: 8 → 10; 10 senaryoluk
#: havuz tek dalgada koşar, bütçe artışı süreyi uzatmaz).
_DEFAULT_FLIGHT_WORKERS: int = 10

#: Sert iniş eşiği (g; ``flight.HARD_NZ`` ile aynı).
HARD_LANDING_MAX_G: float = 3.0
#: G payı yumuşak eşiği: ``g_margin`` ağırlığı ``max(0, G − 2,5)`` için.
G_SOFT_MAX: float = 2.5

#: Varsayılan amaç ağırlıkları (modül docstring tablosu; küçük daha iyi).
DEFAULT_WEIGHTS: dict[str, float] = {
    "td_speed_error_kt": 0.2,
    "sink_rate_ms": 4.0,
    # W12.6: takip RMS ağırlıkları düşürüldü (0.02→0.005, 0.0005→0.00012).
    # Gerekçe: W12 D2'nin parça dönemi kalıntısı olan bu terimler DEFAULT
    # AP'nin (rms_v≈80 kt, rms_h≈7300 ft) yakıt-verimli süzülme profilini
    # cezalandırıp sentezi W12'nin sıkı-profil (pahalı) yörüngesine kilitliyordu:
    # 1000 ft irtifa RMS artışı 0.50 puan (≈5 kg yakıt) ediyordu. Yeni
    # değerlerde 1000 ft ≈ 0.12 puan ≈ 1.2 kg; güvenlik cezaları (≥130 puan)
    # değişmedi.
    "speed_track_rms_kt": 0.005,
    "alt_track_rms_ft": 0.00012,
    "control_saturation_frac": 2.0,
    "g_margin": 4.0,
    "g_excess": 20.0,
    "outcome_fail": 100.0,
    "go_around": 40.0,
    "hard_landing": 40.0,
    "crash": 60.0,
    "no_touchdown_float": 30.0,
    "other_failure": 20.0,
    "fuel_per_nm_kg": 0.0,
    # W12.6 sabit-rota yakıtı (kg; 80 nm): 0.10 puan/kg — en küçük güvenlik
    # cezası (no_touchdown_float 130 puan) 1300 kg'a eşdeğer → güvenlik
    # terimleri baskın; yumuşak terimler arasında (td hata, batış, G payı)
    # yakıt ayırt edici: 5 kg ≈ %1.8 ≈ 0.5 puan/uçuş ≈ 2.5 kt td hatası.
    "fuel_route_kg": 0.10,
}

#: Amaçta doğrusal özet alanı olmayan (sınıf/ceza) ağırlık anahtarları.
_NON_LINEAR_WEIGHT_KEYS: frozenset[str] = frozenset(
    {
        "outcome_fail",
        "go_around",
        "hard_landing",
        "crash",
        "no_touchdown_float",
        "no_touchdown",
        "other_failure",
        "g_margin",
        "g_excess",
    }
)
#: Eski anahtar → yeni anahtar eşlemesi (``weights`` geriye uyum).
_WEIGHT_ALIASES: dict[str, str] = {"no_touchdown": "no_touchdown_float"}

#: Marj şartı eşikleri (plan §5 D2 A2 madde 5).
MARGIN_GM_MIN_DB: float = 6.0
MARGIN_PM_MIN_DEG: float = 45.0
_MARGIN_GM_SENTINEL_DB: float = 100.0
_MARGIN_PM_SENTINEL_DEG: float = 180.0

#: Doğrusallaştırma noktaları (irtifa ft, kalibre hız kt): 5 nokta yaklaşma zarfı.
LINEAR_POINTS: tuple[dict[str, float], ...] = (
    {"alt_ft": 8000.0, "vc_kt": 300.0},
    {"alt_ft": 6000.0, "vc_kt": 280.0},
    {"alt_ft": 3000.0, "vc_kt": 230.0},
    {"alt_ft": 1500.0, "vc_kt": 190.0},
    {"alt_ft": 500.0, "vc_kt": 160.0},
)

#: LQR durum/çıkış ağırlıkları (indirgenmiş pitch ekseni).
LQR_Q: dict[str, float] = {
    "alt": 1.0 / (200.0 * 200.0),
    "vt": 1.0 / (40.0 * 40.0),
    "theta": 1.0,
    "q": 4.0,
    "alpha": 0.0,
    "w": 0.0,
}
#: LQR kumanda ağırlıkları (elevator/gaz normalize komut).
LQR_R: dict[str, float] = {
    "elevator": 1.0,
    "throttle": 25.0,
}

_TECS_BLOCK_DEFAULTS: dict[str, float] = {
    "k_energy": 0.35,
    "k_couple": 0.0004,
}

_FREQ_GRID: tuple[float, float, int] = (1e-3, 1e3, 2400)


# --------------------------------------------------------------------------- çevrim yapısı adayları


def _structure_candidate(
    candidate_id: str,
    *,
    vertical: str = "direct",
    rate: str = "p",
    flare: str = "sink_pi",
    speed: str = "pi",
    guard: bool = False,
) -> dict[str, Any]:
    """Bir çevrim yapısı adayı: kimlik, ``loop_structure`` bloğu ve aktif parametreler."""
    structure = {
        "pitch_vertical": vertical,
        "pitch_rate": rate,
        "flare": flare,
        "speed": speed,
        "low_alt_guard": guard,
    }
    active: list[str] = []
    if vertical == "cascade_vs":
        active += [
            "fw_vs_alt_kp",
            "fw_vs_kp",
            "fw_vs_ki",
            "fw_vs_hdot_max_fps",
            "fw_vs_low_agl_fps",
            "fw_vs_blend_agl_ft",
        ]
    if rate == "pi":
        active.append("fw_pitch_rate_ki")
    if flare == "sink_pi_hddot":
        active.append("fw_flare_hddot_kp")
    if speed == "pi_accel":
        active.append("fw_throttle_accel_ff")
    if guard:
        active += ["fw_sink_guard_kp", "fw_sink_guard_agl_ft", "fw_sink_guard_sink_fps"]
    return {"id": candidate_id, "structure": structure, "loop_params": tuple(active)}


#: Çevrim yapısı aday havuzu: ``base`` + 7 güvenli alternatif (toplam 8 havuz
#: koşumu; her tohum 8'ini de koşar, alternatiflerin sırası tohumla karışır).
#: Adaylar 10 zor senaryoluk stres kümesinde (ağır + rüzgâr/shear + cg ±0,05
#: + cg_shift + sensor_noise, 44/145/1040/1044) önce doğrulandı: ham
#: ``cascade_vs`` (flare_hddot ve speed_accel olmadan) ve ham
#: ``low_alt_guard`` ağır shear'da sırasıyla çarpma/float ürettiğinden
#: havuzda YALNIZ güvenli kombinasyonlar aranır (ham yapılar controller
#: kütüphanesinde durur; bkz. controller._LOOP_DEFAULTS).
_LOOP_CANDIDATE_POOL: tuple[dict[str, Any], ...] = (
    _structure_candidate("base"),
    _structure_candidate("rate_pi", rate="pi"),
    _structure_candidate("flare_hddot", flare="sink_pi_hddot"),
    _structure_candidate("rate_pi+flare_hddot", rate="pi", flare="sink_pi_hddot"),
    _structure_candidate(
        "cascade_vs+flare_hddot+speed_accel",
        vertical="cascade_vs",
        flare="sink_pi_hddot",
        speed="pi_accel",
    ),
    _structure_candidate("low_alt_guard+flare_hddot", guard=True, flare="sink_pi_hddot"),
    _structure_candidate("low_alt_guard+speed_accel", guard=True, speed="pi_accel"),
    _structure_candidate(
        "low_alt_guard+flare_hddot+speed_accel",
        guard=True,
        flare="sink_pi_hddot",
        speed="pi_accel",
    ),
)
#: Genel ad listesi (``stage1.loop_search.available``).
LOOP_CANDIDATES: tuple[str, ...] = tuple(item["id"] for item in _LOOP_CANDIDATE_POOL)
_LOOP_CANDIDATE_BY_ID: dict[str, dict[str, Any]] = {
    item["id"]: item for item in _LOOP_CANDIDATE_POOL
}


# --------------------------------------------------------------------------- doğrulama / ağırlık


def _as_number(value: Any) -> float | None:
    """Sonlu gerçek sayıysa ``float``, değilse (bool/NaN/Inf/dizge) ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _merge_weights(weights: Mapping[str, Any] | None) -> dict[str, float]:
    """Varsayılan ağırlıkları kullanıcı ağırlıklarıyla birleştirir/doğrular.

    Eski anahtar ``no_touchdown`` → ``no_touchdown_float`` eşlenir (kullanıcı
    ikisini birden verdiyse açık ``no_touchdown_float`` kazanır). Varsayılanda
    olmayan anahtarlar sözlükte korunur; özet alanında sayısal değer varsa
    doğrusal uygulanır, yoksa yok sayılır.
    """
    merged = dict(DEFAULT_WEIGHTS)
    if weights is None:
        return merged
    if not isinstance(weights, Mapping):
        raise TypeError(f"weights sözlük olmalı; gelen: {type(weights).__name__}")
    validated: dict[str, float] = {}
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
        validated[key] = number
    for key, number in validated.items():
        target = _WEIGHT_ALIASES.get(key)
        if target is not None:
            if target not in validated:
                merged[target] = number
            if key not in merged:
                merged[key] = number
            continue
        merged[key] = number
    return merged


def _scenario_seed(seed: int) -> int:
    """Ayar senaryosu tohumu: ``1000 + (seed mod 1000)`` (1000–1999 bandı)."""
    return 1000 + (int(seed) % 1000)


# --------------------------------------------------------------------------- senaryo havuzu

#: Çeşitlilik sınıfı ağırlıkları (greedy örtme; kapalı sınıfın ağırlığı kadar
#: kazanç). ``calm_ff_light_cgneg`` = rüzgârsız + arızasız + hafif + cg≤-0,03
#: (indeks 0 çapası); ağırlığı en yüksek olduğundan ilk seçilen odur.
_POOL_FEATURE_WEIGHTS: dict[str, float] = {
    "calm_ff_light_cgneg": 10.0,
    "calm_fault_free": 5.0,
    "low_wind_fault_free": 3.0,
    "heavy_fault_free": 4.0,
    "windy_fault_free": 3.0,
    "sensor_noise": 5.0,
    "sensor_noise_high": 2.0,
    "sensor_noise_mid": 1.0,
    "engine": 4.0,
    "flap_gear": 4.0,
    "cg_shift": 4.0,
    "cg_shift_heavy": 5.0,
    "cg_neg": 2.0,
    "cg_pos": 2.0,
    "light": 2.0,
    "heavy": 2.0,
    "windy_shear": 3.0,
    "strong_wind": 2.0,
    # W12.6 göbek inişi / ciddi motor sınıfları (havuzda garanti):
    # ``gear_up_landing`` = flap_gear + sev>=0.5 + faz approach/takeoff/cruise
    # (takım yukarı kilitli → göbek inişi; 1042/1043'te havuzda olmadığı için
    # AP 222 kt'de yere değip crash ediyordu). ``flap_gear_landing`` (takım
    # zaten aşağı → zararsız) ağırlığı düşürüldü. ``engine_severe`` (sev>=0.95),
    # ``engine_climb_takeoff_heavy`` (faz climb/takeoff + ağır; 1043'te
    # m44/145-1 HL 3.16) ve ``engine_degraded_heavy`` (0.4<=sev<0.95 + ağır;
    # 1041'de m145-10 HL) sınıfları eklendi.
    "gear_up_landing": 9.0,
    "flap_gear_landing": 1.0,
    "engine_severe": 5.0,
    "engine_climb_takeoff_heavy": 4.0,
    "engine_climb_severe": 6.0,
    "engine_takeoff_severe": 5.0,
    "engine_degraded_heavy": 3.0,
    # W12.6 arıza-fazı/ağırlık sınıfları: A1 gerçek arıza fiziğinden sonra
    # (motor kaybı ikiz modda gerçekten uygulanır) havuzun yalnız "engine"
    # sınıfını bir kez kapsaması yetmiyordu — aynı 20'lik kaynaktaki
    # engine@takeoff/climb (ağır + rüzgâr/shear) senaryoları havuz dışında
    # kalıp sentez kapıda (m44-1/m145-1) 6 g sert iniş üretiyordu (seed 1041).
    # Faz ve ağırlık sınıfları greedy seçimde farklı arıza-fazı senaryolarını
    # ödüllendirir (havuz boyutu 10 kalır).
    "engine_takeoff": 4.0,
    "engine_climb": 4.0,
    "engine_cruise": 3.0,
    "engine_approach": 3.0,
    "engine_landing": 3.0,
    "engine_heavy": 4.0,
    "engine_light": 1.0,
    "cg_shift_takeoff": 3.0,
    "cg_shift_climb": 3.0,
    "cg_shift_cruise": 3.0,
    "cg_shift_approach": 2.0,
    "cg_shift_landing": 3.0,
    "flap_gear_takeoff": 3.0,
    "flap_gear_climb": 3.0,
    "flap_gear_cruise": 2.0,
    "flap_gear_approach": 2.0,
}


def _pool_features(scenario: Mapping[str, Any]) -> set[str]:
    """Senaryonun çeşitlilik sınıfları (havuz seçimi ve raporlama için)."""
    wind = scenario.get("wind") if isinstance(scenario.get("wind"), Mapping) else {}
    failure = scenario.get("failure") if isinstance(scenario.get("failure"), Mapping) else {}
    ftype = str(failure.get("type") or "none")
    severity = _as_number(failure.get("severity")) or 0.0
    wind_kt = _as_number(wind.get("speed_kt")) or 0.0
    gust_kt = _as_number(wind.get("gust_kt")) or 0.0
    shear_raw = wind.get("shear")
    shear = bool(shear_raw.get("enabled")) if isinstance(shear_raw, Mapping) else False
    mass_kg = _as_number(scenario.get("mass_kg")) or 0.0
    cg_m = _as_number(scenario.get("cg_offset_m")) or 0.0
    calm = wind_kt <= 5.0 and not shear and gust_kt <= 1.0
    fault_free = ftype == "none" or severity <= 0.0
    light = mass_kg <= 9000.0
    heavy = mass_kg >= 11000.0
    feats: set[str] = set()
    if calm and fault_free:
        feats.add("calm_fault_free")
    if calm and fault_free and light and cg_m <= -0.03:
        feats.add("calm_ff_light_cgneg")
    if fault_free and wind_kt <= 10.0 and not shear:
        feats.add("low_wind_fault_free")
    if fault_free and heavy:
        feats.add("heavy_fault_free")
    if fault_free and (wind_kt >= 15.0 or shear):
        feats.add("windy_fault_free")
    if ftype == "sensor_noise":
        feats.add("sensor_noise")
        feats.add("sensor_noise_high" if severity >= 0.8 else "sensor_noise_mid")
    elif ftype in ("engine", "flap_gear", "cg_shift"):
        feats.add(ftype)
        if ftype == "cg_shift" and heavy:
            # Ağır gövde + CG kayması (ör. 12 t, cg -0,05, 20 kt rüzgâr +
            # shear + cg_shift 1.0): çevrim yapısı için kritik zarf; hafif
            # cg_shift ile kapanmasın diye ayrı sınıf (W12 D3.3).
            feats.add("cg_shift_heavy")
    if cg_m <= -0.03:
        feats.add("cg_neg")
    if cg_m >= 0.03:
        feats.add("cg_pos")
    if light:
        feats.add("light")
    if heavy:
        feats.add("heavy")
    if wind_kt >= 15.0 or shear:
        feats.add("windy_shear")
    if wind_kt >= 30.0 or gust_kt >= 4.5:
        feats.add("strong_wind")
    # W12.6: arıza fazı + motor arızasında ağırlık sınıfı (greedy havuz
    # seçimi aynı arıza türünün farklı faz/ağırlık varyantlarını da kapsasın;
    # ör. engine@takeoff ağır+rüzgâr ile engine@cruise hafif ayrı sınıflardır).
    phase = str(failure.get("onset_phase") or "").strip().lower()
    if ftype in ("engine", "flap_gear", "cg_shift") and severity > 0.0 and phase:
        feats.add(f"{ftype}_{phase}")
    if ftype == "engine" and severity > 0.0:
        feats.add("engine_heavy" if heavy else "engine_light")
        if severity >= 0.95:
            feats.add("engine_severe")
            if heavy and phase == "climb":
                feats.add("engine_climb_severe")
            elif heavy and phase == "takeoff":
                feats.add("engine_takeoff_severe")
        elif 0.4 <= severity < 0.95 and heavy:
            feats.add("engine_degraded_heavy")
        if phase in ("climb", "takeoff") and heavy:
            feats.add("engine_climb_takeoff_heavy")
    if ftype == "flap_gear" and severity >= 0.5 and phase in ("approach", "takeoff", "cruise"):
        feats.add("gear_up_landing")
    return feats


def _select_pool_indices(
    scenarios: Sequence[Mapping[str, Any]], pool_seed: int, size: int = TUNING_POOL_SIZE
) -> list[int]:
    """Deterministik greedy çeşitlilik örtmesi: seçilen havuz indeksleri (artan sıralı).

    İndeks 0 (rüzgârsız/ağırlıksız hafif arıza yok çapası) mutlaka dahildir;
    her adımda kapalı sınıf ağırlığı en yüksek senaryo seçilir. Eşitlik
    ``random.Random(pool_seed)`` ile karıştırılmış sıraya göre bozulur
    (deterministik; farklı tohum farklı MC seçimi).
    """
    count = len(scenarios)
    if count <= 0:
        return []
    size = max(1, min(int(size), count))
    shuffled = list(range(count))
    random.Random(int(pool_seed)).shuffle(shuffled)
    rank = {index: position for position, index in enumerate(shuffled)}
    features = [_pool_features(item) for item in scenarios]
    anchor = 0 if count > size or 0 in range(count) else shuffled[0]
    chosen = [anchor]
    covered = set(features[anchor])
    while len(chosen) < size:
        best_index: int | None = None
        best_key: tuple[float, int] | None = None
        for index in range(count):
            if index in chosen:
                continue
            gain = sum(
                _POOL_FEATURE_WEIGHTS.get(feature, 1.0)
                for feature in features[index] - covered
            )
            key = (gain, -rank[index])
            if best_key is None or key > best_key:
                best_key = key
                best_index = index
        if best_index is None:
            break
        chosen.append(best_index)
        covered |= features[best_index]
    return sorted(chosen)


def _tuning_sources(pool_seed: int) -> list[dict[str, Any]]:
    """Ayar havuzu kaynakları: ``_SOURCE_POOL_SEEDS`` ardışık tohumun 20'lik havuzu.

    W12.6: tek tohumun 20'lik havuzunda kanonik ağır arıza şablonunun (ör.
    engine@climb 1.0, 12 t, rüzgâr+shear) **başlangıç fazı tohuma göre
    değişir** (takeoff/climb/cruise/approach) ve o tohumda yalnız biri
    bulunur; sentez bu yüzden görmediği faz varyantında (m44/145-1: 5-6 g
    hard_landing; 1042/1043'te göbek inişi) kırılıyordu. Dört ardışık
    kaynağın birleşimi (80 senaryo) tüm faz/şiddet sınıflarını içerir;
    greedy örtme 10'lu havuzu bu birleşimden seçer.
    """
    from scenarios.mission import gen_mission_scenarios

    out: list[dict[str, Any]] = []
    for source_seed in range(int(pool_seed), int(pool_seed) + _SOURCE_POOL_SEEDS):
        out.extend(gen_mission_scenarios(_SOURCE_POOL_SIZE, seed=source_seed))
    return out


def _tuning_pool(seed: int) -> list[dict[str, Any]]:
    """Tam görev ayar havuzu: ``_tuning_sources`` birleşiminden seçilmiş
    ``TUNING_POOL_SIZE`` senaryo.

    ``gen_mission_scenarios(20, seed=_scenario_seed(seed) + k)`` (k = 0..3)
    birleşimi üretilir; seçim ``_select_pool_indices`` (çeşitlilik sınıflarını
    kapsayan greedy örtme; çapa = k=0 havuzunun indeks 0'ı). Dönüş: birleşim
    sırasına göre senaryo kopyaları (uzunluk 10).
    """
    pool_seed = _scenario_seed(seed)
    scenarios = _tuning_sources(pool_seed)
    chosen = _select_pool_indices(scenarios, pool_seed, TUNING_POOL_SIZE)
    return [copy.deepcopy(scenarios[index]) for index in chosen]


def _pool_scenarios_meta(
    scenarios: Sequence[Mapping[str, Any]], pool_seed: int
) -> list[dict[str, Any]]:
    """``stage1.scenarios``: havuz üyelerinin kimlik/arıza/sınıf kayıtları.

    ``pool_seed``/``pool_index`` üyenin geldiği kaynak tohum ve o kaynaktaki
    indeksidir; ``cloned`` = üye k=0 (ana tohum) havuzunda değil (yardımcı
    kaynak tohumlardan seçilmiş).
    """
    from scenarios.mission import gen_mission_scenarios

    own_ids: dict[str, int] = {}
    id_map: dict[str, tuple[int, int]] = {}
    for source_seed in range(int(pool_seed), int(pool_seed) + _SOURCE_POOL_SEEDS):
        source = gen_mission_scenarios(_SOURCE_POOL_SIZE, seed=source_seed)
        for i, item in enumerate(source):
            sid = str(item.get("scenario_id"))
            id_map[sid] = (source_seed, i)
            if source_seed == int(pool_seed):
                own_ids[sid] = i
    records: list[dict[str, Any]] = []
    for position, scenario in enumerate(scenarios):
        sid = str(scenario.get("scenario_id"))
        failure = scenario.get("failure") if isinstance(scenario.get("failure"), Mapping) else {}
        wind = scenario.get("wind") if isinstance(scenario.get("wind"), Mapping) else {}
        shear_raw = wind.get("shear")
        features = _pool_features(scenario)
        source_seed, source_index = id_map.get(sid, (int(pool_seed), -1))
        records.append(
            {
                "name": f"scenario_{position}",
                "kind": "full_mission",
                "scenario_id": sid,
                "pool_seed": int(source_seed),
                "pool_index": int(source_index),
                "cloned": sid not in own_ids,
                "failure_type": str(failure.get("type")),
                "failure_onset_phase": (
                    None if failure.get("onset_phase") is None else str(failure.get("onset_phase"))
                ),
                "failure_severity": float(_as_number(failure.get("severity")) or 0.0),
                "sensor_noise": "sensor_noise" in features,
                "noise_onset_phase": (
                    str(failure.get("onset_phase"))
                    if str(failure.get("type")) == "sensor_noise"
                    and failure.get("onset_phase") is not None
                    else None
                ),
                "noise_severity": (
                    float(_as_number(failure.get("severity")) or 0.0)
                    if str(failure.get("type")) == "sensor_noise"
                    else 0.0
                ),
                "mass_kg": float(_as_number(scenario.get("mass_kg")) or 0.0),
                "cg_offset_m": float(_as_number(scenario.get("cg_offset_m")) or 0.0),
                "wind_kt": float(_as_number(wind.get("speed_kt")) or 0.0),
                "gust_kt": float(_as_number(wind.get("gust_kt")) or 0.0),
                "shear": bool(shear_raw.get("enabled")) if isinstance(shear_raw, Mapping) else False,
                "calm": "calm_fault_free" in features,
                "fault_free": str(failure.get("type") or "none") in ("none",)
                or float(_as_number(failure.get("severity")) or 0.0) <= 0.0,
                "classes": sorted(features),
            }
        )
    return records


# --------------------------------------------------------------------------- tam görev çağrısı / puan


class _FlightsUnavailable(RuntimeError):
    """``runner_jsbsim.flight.run_flight`` yok/import edilemiyor (Aşama 1 durur)."""


def _flight_call(
    scenario: dict[str, Any], autopilot_def: dict[str, Any], aircraft_def: dict[str, Any]
) -> dict[str, Any]:
    """``run_flight`` tembel çağrısı (tam görev, twin komutları, telemetri yok)."""
    try:
        from runner_jsbsim import flight as flight_module
    except Exception as exc:  # modül henüz yazılmamış olabilir
        raise _FlightsUnavailable(
            f"runner_jsbsim.flight import edilemedi: {type(exc).__name__}: {exc}"
        ) from exc
    run_flight = getattr(flight_module, "run_flight", None)
    if not callable(run_flight):
        raise _FlightsUnavailable("runner_jsbsim.flight.run_flight çağrılabilir değil")
    summary = run_flight(
        copy.deepcopy(scenario),
        copy.deepcopy(autopilot_def),
        use_twin_commands=True,
        cruise_speedup=1.0,
        aircraft_def=copy.deepcopy(aircraft_def),
    )
    if not isinstance(summary, dict):
        raise TypeError(f"run_flight sözlük döndürmedi: {type(summary).__name__}")
    return summary


def _infra_failure_summary(exc: BaseException) -> dict[str, Any]:
    """Uçuş istisnası özeti: tam başarısızlık sınıfı (altyapı hatası işaretli)."""
    return {
        "outcome": "failure",
        "reasons": ["infra_failure"],
        "failure_reasons": ["infra_failure"],
        "infra_failure": True,
        "infra_error": f"{type(exc).__name__}: {exc}"[:400],
        "max_g_land": None,
        "max_g": 0.0,
        "sink_rate_ms": 0.0,
        "td_speed_error_kt": None,
        "touchdown": None,
        "touched": False,
        "crashed": False,
        "go_around": False,
        "crash_cause": None,
    }


def _flight_task(
    scenario: dict[str, Any], autopilot_def: dict[str, Any], aircraft_def: dict[str, Any]
) -> dict[str, Any]:
    """İşçi süreci görevi: tek tam görev uçuşu; diğer istisnalar altyapı özeti olur."""
    try:
        return _flight_call(scenario, autopilot_def, aircraft_def)
    except _FlightsUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 — havuz çökmesin, skorlansın
        return _infra_failure_summary(exc)


def _flight_class(summary: Mapping[str, Any]) -> str:
    """Tam görev özetini sınıflandırır: full_success | go_around | crash |
    hard_landing | no_touchdown_float | other_failure."""
    outcome = str(summary.get("outcome") or "full_success")
    raw_reasons = summary.get("reasons")
    if raw_reasons is None:
        raw_reasons = summary.get("failure_reasons")
    reasons = [str(item) for item in (raw_reasons or [])]
    go_around = bool(summary.get("go_around")) or "goaround_abort" in reasons
    crash = (
        "crash" in reasons
        or bool(summary.get("crashed"))
        or (
            outcome == "failure"
            and bool(summary.get("crash_cause"))
            and "hard_landing" not in reasons
            and "runway_exit" not in reasons
        )
    )
    max_g_land = _as_number(summary.get("max_g_land"))
    hard = "hard_landing" in reasons or (
        max_g_land is not None and max_g_land > HARD_LANDING_MAX_G
    )
    raw_td = summary.get("touchdown")
    if isinstance(raw_td, Mapping):
        touched = bool(summary.get("touched", True))
    elif isinstance(raw_td, bool):
        touched = raw_td
    else:
        touched = bool(summary.get("touched", False))
    if outcome == "full_success" and not reasons and not go_around and not crash and not hard:
        return "full_success"
    if crash:
        return "crash"
    if go_around:
        return "go_around"
    if hard:
        return "hard_landing"
    if "no_touchdown_float" in reasons or (
        outcome != "full_success" and not touched and not crash and not go_around
    ):
        return "no_touchdown_float"
    return "other_failure"


def _segment_score(summary: dict[str, Any], weights: Mapping[str, float]) -> tuple[float, bool]:
    """Tek tam görev uçuş özetini ağırlıklı skalara çevirir (küçük daha iyi).

    Dönüş ``(score, full_success)``. Sınıf cezaları (``outcome_fail`` +
    sınıfa özgü ``go_around``/``hard_landing``/``crash``/``no_touchdown_float``/
    ``other_failure``), sürekli G payı terimleri (``g_margin`` eşik 2,5 g;
    ``g_excess`` eşik 3,0 g) ve sayısal özet alanları (``td_speed_error_kt``
    mutlak değerle; ``sink_rate_ms``, ``speed_track_rms_kt``,
    ``alt_track_rms_ft``, ``control_saturation_frac`` ve varsa kullanıcı
    ağırlıklı diğer sayısal alanlar) toplanır. Ad ``_segment_score`` geriye
    uyum için korunmuştur; eş anlamlısı ``_flight_score``'tur.
    """
    flight_class = _flight_class(summary)
    full = flight_class == "full_success"
    score = 0.0
    if not full:
        score += float(weights.get("outcome_fail", 0.0))
        class_key = {
            "go_around": "go_around",
            "hard_landing": "hard_landing",
            "crash": "crash",
            "no_touchdown_float": "no_touchdown_float",
        }.get(flight_class, "other_failure")
        score += float(weights.get(class_key, 0.0))
    max_g_land = _as_number(summary.get("max_g_land"))
    if max_g_land is not None:
        score += float(weights.get("g_margin", 0.0)) * max(0.0, max_g_land - G_SOFT_MAX)
        score += float(weights.get("g_excess", 0.0)) * max(0.0, max_g_land - HARD_LANDING_MAX_G)
    for key, weight in weights.items():
        if weight == 0.0 or key in _NON_LINEAR_WEIGHT_KEYS:
            continue
        number = _as_number(summary.get(key))
        if number is None:
            continue
        if key == "td_speed_error_kt":
            number = abs(number)
        score += float(weight) * number
    return score, full


#: Eş anlamlı ad (yeni kod/raporlarda ``_flight_score``).
_flight_score = _segment_score


def _clean_flights(flights: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Rapor kopyasından duvar-saati/makine alanlarını (``wall_s``,
    ``aircraft_variant``) atar (determinizm sözleşmesi)."""
    cleaned: dict[str, dict[str, Any]] = {}
    for name, summary in flights.items():
        cleaned[name] = {
            key: copy.deepcopy(value)
            for key, value in summary.items()
            if key not in ("wall_s", "aircraft_variant")
        }
    return cleaned


def _flight_class_counts(flights: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """Havuzdaki sınıf dağılımı (full_success, go_around, hard_landing, ...)."""
    counts = {
        "full_success": 0,
        "go_around": 0,
        "hard_landing": 0,
        "crash": 0,
        "no_touchdown_float": 0,
        "other_failure": 0,
    }
    for summary in flights.values():
        counts[_flight_class(summary)] += 1
    return counts


# --------------------------------------------------------------------------- uçuş koşucusu


#: Ayar uçuşu bekleme sınırı (sn): aşılırsa havuz yenilenir ve uçuş bir kez
#: daha denenir; tek takılan uçuş bütün koşuyu dondurmaz.
FLIGHT_TIMEOUT_S: float = 180.0


class _FlightRunner:
    """Tam görev uçuşlarını seri ya da kalıcı ``ProcessPoolExecutor`` ile koşar.

    İşçi havuzu sentez boyunca bir kez açılır (her adayda yeniden süreç
    başlatmaz); sonuçlar gönderim sırasına göre döner (deterministik toplam).
    ``flight_fn`` verilirse (test enjeksiyonu) seri çağrılır:
    ``flight_fn(scenario, autopilot_def, aircraft_def) -> dict``.
    """

    def __init__(
        self,
        workers: int,
        flight_fn: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self.flight_fn = flight_fn
        self.workers = 1 if flight_fn is not None else max(1, int(workers))
        self._executor: ProcessPoolExecutor | None = None
        #: Tamamlanamayan ya da yeniden denenen uçuş sayısı (sonuç önbelleğe girmez).
        self.infra_events = 0

    def __enter__(self) -> Self:
        if self.workers > 1 and self.flight_fn is None:
            self._executor = ProcessPoolExecutor(max_workers=self.workers)
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def close(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None

    def _restart_executor(self) -> None:
        """Takılı/ölü işçileri kapatıp taze havuz açar."""
        executor = self._executor
        if executor is not None:
            for process in list((getattr(executor, "_processes", None) or {}).values()):
                process.terminate()
            executor.shutdown(wait=False, cancel_futures=True)
        self._executor = ProcessPoolExecutor(max_workers=self.workers)

    def _run_parallel(
        self, cases: Sequence[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]
    ) -> list[dict[str, Any]]:
        """Paralel koşum; takılan uçuş ya da ölen işçi bir kez yeniden denenir."""
        results: dict[int, dict[str, Any]] = {}
        errors: dict[int, BaseException] = {}
        for _attempt in range(2):
            pending = [index for index in range(len(cases)) if index not in results]
            if not pending:
                break
            assert self._executor is not None
            futures: dict[int, Any] = {}
            broken = False
            try:
                for index in pending:
                    futures[index] = self._executor.submit(_flight_task, *cases[index])
            except BrokenExecutor as exc:
                broken = True
                errors.update(dict.fromkeys(pending, exc))
            deadline = time.monotonic() + FLIGHT_TIMEOUT_S * math.ceil(
                len(pending) / self.workers
            )
            for index, future in futures.items():
                try:
                    results[index] = future.result(
                        timeout=max(0.0, deadline - time.monotonic())
                    )
                except (TimeoutError, BrokenExecutor) as exc:
                    broken = True
                    errors[index] = exc
            if broken:
                self.infra_events += len(pending) - sum(i in results for i in pending)
                self._restart_executor()
        return [
            results[index] if index in results else _infra_failure_summary(errors[index])
            for index in range(len(cases))
        ]

    def run(self, cases: Sequence[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]) -> list[dict[str, Any]]:
        """``(senaryo, autopilot_def, aircraft_def)`` üçlülerini koşar; sıra korunur."""
        if not cases:
            return []
        if self._executor is not None:
            return self._run_parallel(cases)
        results: list[dict[str, Any]] = []
        for scenario, autopilot_def, aircraft_def in cases:
            if self.flight_fn is not None:
                try:
                    summary = self.flight_fn(
                        copy.deepcopy(scenario),
                        copy.deepcopy(autopilot_def),
                        copy.deepcopy(aircraft_def),
                    )
                except _FlightsUnavailable:
                    raise
                except Exception as exc:  # noqa: BLE001
                    summary = _infra_failure_summary(exc)
                if not isinstance(summary, dict):
                    summary = _infra_failure_summary(
                        TypeError(f"flight_fn sözlük döndürmedi: {type(summary).__name__}")
                    )
                results.append(summary)
            else:
                results.append(_flight_task(scenario, autopilot_def, aircraft_def))
        return results


class _FullFlightEvaluator:
    """Tam görev havuzu (10 senaryo) + önbellek + çağrı sayacı."""

    def __init__(
        self,
        aircraft_def: dict[str, Any],
        base_autopilot: dict[str, Any],
        scenarios: Sequence[dict[str, Any]],
        weights: Mapping[str, float],
        runner: _FlightRunner,
    ) -> None:
        self.aircraft_def = copy.deepcopy(dict(aircraft_def))
        self.base_autopilot = copy.deepcopy(dict(base_autopilot))
        self.scenarios = [copy.deepcopy(dict(item)) for item in scenarios]
        self.weights = dict(weights)
        self.runner = runner
        self.calls = 0
        self._cache: dict[tuple[str, tuple[tuple[str, Any], ...]], dict[str, Any]] = {}

    def _names(self) -> list[str]:
        return [f"scenario_{index}" for index in range(len(self.scenarios))]

    def candidate_definition(
        self,
        gains: Mapping[str, float],
        eg: Mapping[str, float] | None = None,
        loop_structure: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Aday tanımı: taban kopya + kazanım merge + W12 enerji bloğu + yapı bloğu."""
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
        if loop_structure is not None:
            definition["loop_structure"] = copy.deepcopy(dict(loop_structure))
        return definition

    def _cache_key(
        self,
        gains: Mapping[str, float],
        eg: Mapping[str, float],
        loop_structure: Mapping[str, Any] | None,
    ) -> tuple[tuple[str, Any], ...]:
        items: list[tuple[str, Any]] = []
        for key in sorted(gains):
            items.append((f"g:{key}", round(float(gains[key]), 12)))
        for key in sorted(eg):
            items.append((f"e:{key}", round(float(eg[key]), 12)))
        if loop_structure is not None:
            for key in sorted(loop_structure):
                items.append((f"l:{key}", loop_structure[key]))
        return tuple(items)

    def _score_flights(
        self, flights: Mapping[str, dict[str, Any]]
    ) -> tuple[float, dict[str, float], dict[str, bool]]:
        scores: dict[str, float] = {}
        oks: dict[str, bool] = {}
        total = 0.0
        for name in sorted(flights):
            score, ok = _segment_score(flights[name], self.weights)
            scores[name] = float(score)
            oks[name] = bool(ok)
            total += float(score)
        return total, scores, oks

    def evaluate(
        self,
        gains: Mapping[str, float],
        eg: Mapping[str, float] | None = None,
        loop_structure: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Adayı (kazanımlar + enerji + çevrim yapısı) tam görev havuzunda koşar."""
        eg_vals = {
            key: (float(_EG_DEFAULTS[key]) if eg is None or key not in eg else float(eg[key]))
            for key in _EG_DEFAULTS
        }
        gains_vals = {str(key): float(value) for key, value in gains.items()}
        cache_key = self._cache_key(gains_vals, eg_vals, loop_structure)
        autopilot_def = self.candidate_definition(gains_vals, eg_vals, loop_structure)
        names = self._names()
        flights: dict[str, dict[str, Any]] = {}
        missing: list[int] = []
        for index, name in enumerate(names):
            key = (name, cache_key)
            cached = self._cache.get(key)
            if cached is not None:
                flights[name] = cached
            else:
                missing.append(index)
        if missing:
            cases = [
                (self.scenarios[index], autopilot_def, self.aircraft_def) for index in missing
            ]
            self.calls += len(cases)
            summaries = self.runner.run(cases)
            for index, summary in zip(missing, summaries):
                name = names[index]
                self._cache[(name, cache_key)] = summary
                flights[name] = summary
        total, scores, oks = self._score_flights(flights)
        ordered_flights = {name: flights[name] for name in names}
        counts = _flight_class_counts(ordered_flights)
        return {
            "objective": float(total),
            "scores": scores,
            "ok": oks,
            "flights": ordered_flights,
            "gains": gains_vals,
            "energy_guidance": {key: eg_vals[key] for key in _EG_DEFAULTS},
            "loop_structure": copy.deepcopy(dict(loop_structure)) if loop_structure is not None else None,
            "full_successes": int(counts["full_success"]),
            "pool_size": len(names),
            "class_counts": counts,
        }

    def evaluate_definition(self, autopilot_def: dict[str, Any]) -> dict[str, Any]:
        """Hazır bir tanımı (ör. LQR çizelgeli) tam görev havuzunda önbelleksiz koşar."""
        names = self._names()
        cases = [
            (scenario, autopilot_def, self.aircraft_def) for scenario in self.scenarios
        ]
        self.calls += len(cases)
        summaries = self.runner.run(cases)
        flights = {name: summary for name, summary in zip(names, summaries)}
        total, scores, oks = self._score_flights(flights)
        counts = _flight_class_counts(flights)
        return {
            "objective": float(total),
            "scores": scores,
            "ok": oks,
            "flights": flights,
            "full_successes": int(counts["full_success"]),
            "pool_size": len(names),
            "class_counts": counts,
        }


# --------------------------------------------------------------------------- Aşama 1


#: W12.6 yakıt-duyarlı sıcak başlangıç kazanımları (``_EG_START`` ile aynı
#: amaç): marj onarımının zaten seçtiği throttle kazanımları (kp 0.001→0.0015,
#: ki 0.0004→0.0002) + kanıtlanmış yakıt iyileştirmesi ki 0.0002→0.0001
#: (düşük integral kazancı → hafif düşük seyir/tırmanış hızı → daha az yakıt;
#: 1040'da rota yakıtı −%0.39→−%0.91, paired medyan +%0.18→−%0.19, gate
#: 40/40). Koordinat inişi ve marj onarımı bu değerleri değiştirebilir.
_GAIN_START: dict[str, float] = {
    "fw_throttle_kp": 0.0015,
    "fw_throttle_ki": 0.0001,
}


def _start_gains(base_autopilot: Mapping[str, Any]) -> dict[str, float]:
    """Başlangıç kazanımları: taban tanım → ``DEFAULT_GAINS`` (taban değeri
    korunur; ``_GAIN_START``'taki anahtarlar sıcak başlangıç değerini alır)."""
    raw_gains = base_autopilot.get("gains")
    source = raw_gains if isinstance(raw_gains, dict) else {}
    start: dict[str, float] = {}
    for key in STRUCTURED_PARAMS:
        value = _as_number(source.get(key))
        if value is None:
            value = float(DEFAULT_GAINS[key])
        start[key] = float(value)
    for key, value in _GAIN_START.items():
        if key in start:
            start[key] = float(value)
    return start


def _clamp_param(key: str, value: float) -> float:
    """Parametre değerini tanımlı [alt, üst] kutusuna kırpar (kazanım/eg/loop)."""
    if key in _LOOP_BOUNDS:
        lo, hi, _ = _LOOP_BOUNDS[key]
    elif key in _EG_BOUNDS:
        lo, hi, _ = _EG_BOUNDS[key]
    else:
        lo, hi, _ = _PARAM_BOUNDS[key]
    return min(max(value, lo), hi)


def _param_bounds(key: str) -> tuple[float, float, float]:
    """Parametrenin (alt, üst, adım) üçlüsü (loop/eg/kazanım)."""
    if key in _LOOP_BOUNDS:
        return _LOOP_BOUNDS[key]
    if key in _EG_BOUNDS:
        return _EG_BOUNDS[key]
    return _PARAM_BOUNDS[key]


def _better(candidate: float, incumbent: float) -> bool:
    """Amaç karşılaştırması (küçük daha iyi; eşitlik mevcut adaya kalır)."""
    return candidate < incumbent - 1e-9


#: W12.7 gövde-aile dayanıklılığı: sabit çevrim yapısı (``rate_pi +
#: flare_hddot``). Başlangıç değerleriyle 44+145 kapısı 40/40 ve resmî rota
#: yakıtı DEFAULT'a göre −%0.59; w126 finalist setinde (20 gövde) 13/20 güvenli
#: (diğer 7 yapının aynı başlangıçla kapısı 38-40/40, yakıtı −%0.14…−%0.77,
#: finalist güvenliği 9-12/20). Yapı araması yalnız karşılaştırma tabanı
#: (``base``) + bu yapıyı koşar ve bu yapıyı seçer.
_ROBUST_LOOP_ID: str = "rate_pi+flare_hddot"
#: W12.7: taban gövdeye özel koordinat inişi KAPALI. Kabul edilen hamleler
#: (p3_theta_min −0.35, p4_margin_lo 170, flare_td_sink 1.75, flare_sched_agl
#: 70-110, fw_flare_hddot_kp 0.0006/0.0018, sink_guard ...) taban gövde ayar
#: havuzunda amacı düşürse de aday gövde ailesinde iniş güvenliğini bozuyordu:
#: w126 finalist 20 gövde — sabit başlangıç 13/20, hamleli sentez 7/20 (kapı
#: 40/40 kalırken). Aynı sebeple yapı araması da dayanıklı yapıyla sınırlıdır.
_PARAM_SEARCH_ENABLED: bool = False


def _search_stage1(
    evaluator: _FullFlightEvaluator,
    base_autopilot: Mapping[str, Any],
    seed: int,
    call_limit: int,
) -> dict[str, Any]:
    """Yapı seçimi + (kapalıysa atlanan) deterministik koordinat inişi.

    1. **Yapı seçimi:** W12.7'de aday listesi ``base`` (karşılaştırma tabanı)
       + dayanıklı yapı ``_ROBUST_LOOP_ID`` ile sınırlıdır ve dayanıklı yapı
       seçilir (``_PARAM_SEARCH_ENABLED=False`` iken); klasik modda ``base``
       + tohumla karıştırılmış ilk ``_LOOP_SEARCH_SLOTS`` alternatif koşulur,
       en düşük amaçlısı seçilir (eşitlikte ``base``).
    2. **Koordinat inişi:** ``_PARAM_SEARCH_ENABLED`` açıkken parametre sırası
       = seçilen yapının aktif çevrim parametreleri (``LOOP_PARAMS`` sırası) +
       ``ENERGY_PARAMS`` (W12.6 yakıt-duyarlı öncelik sırası) + tohumla
       karıştırılmış ``STRUCTURED_PARAMS`` (14). W12.7'de kapalıdır: seçilen
       otopilot başlangıç değerlerini (``_start_gains`` + ``_start_eg``) ve
       seçilen yapının varsayılan çevrim kazanımlarını taşır
       (``accepted_moves=[]``, ``improved=[]``).
    """
    rng = random.Random(int(seed))
    per_move = len(evaluator.scenarios)
    start_gains = _start_gains(base_autopilot)
    start_eg = _start_eg()

    # ---- 1. yapı seçimi ----
    base_candidate = _LOOP_CANDIDATE_BY_ID["base"]
    alternatives = [
        item for item in _LOOP_CANDIDATE_POOL if item["id"] != "base"
    ]
    random.Random(int(seed) * 7919 + 17).shuffle(alternatives)
    robust_candidate = _LOOP_CANDIDATE_BY_ID.get(_ROBUST_LOOP_ID)
    if robust_candidate is not None:
        structure_candidates = [base_candidate, robust_candidate]
    else:
        structure_candidates = [base_candidate] + alternatives[:_LOOP_SEARCH_SLOTS]
    picked: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, float]]] = {}
    loop_records: list[dict[str, Any]] = []
    selected_candidate: dict[str, Any] | None = None
    selected_eval: dict[str, Any] | None = None
    selected_loop_gains: dict[str, float] = {}
    base_result_eval: dict[str, Any] | None = None
    for candidate in structure_candidates:
        if evaluator.calls + per_move > call_limit:
            break
        loop_gains = {
            key: float(_LOOP_PARAM_DEFAULTS[key]) for key in candidate["loop_params"]
        }
        trial_gains = {**start_gains, **loop_gains}
        result = evaluator.evaluate(
            trial_gains, start_eg, loop_structure=candidate["structure"]
        )
        counts = result["class_counts"]
        loop_records.append(
            {
                "id": str(candidate["id"]),
                "structure": copy.deepcopy(candidate["structure"]),
                "objective": float(result["objective"]),
                "full_successes": int(result["full_successes"]),
                "pool_size": int(result["pool_size"]),
                "go_around": int(counts["go_around"]),
                "hard_landing": int(counts["hard_landing"]),
                "crash": int(counts["crash"]),
                "no_touchdown_float": int(counts["no_touchdown_float"]),
                "other_failure": int(counts["other_failure"]),
                "scores": dict(result["scores"]),
                "ok": dict(result["ok"]),
                "loop_params": dict(loop_gains),
            }
        )
        if candidate["id"] == "base":
            base_result_eval = result
        picked[str(candidate["id"])] = (candidate, result, loop_gains)
        if selected_eval is None or _better(result["objective"], selected_eval["objective"]):
            selected_candidate = candidate
            selected_eval = result
            selected_loop_gains = loop_gains
    if _ROBUST_LOOP_ID in picked:
        # W12.7: dayanıklı yapı koşulduysa amaç karşılaştırmasına bakılmadan
        # seçilir (gerekçe: _ROBUST_LOOP_ID yorumu).
        selected_candidate, selected_eval, selected_loop_gains = picked[_ROBUST_LOOP_ID]
    if selected_candidate is None or selected_eval is None:
        raise _FlightsUnavailable("yapı araması hiç koşulamadı (uçuş çağrısı yok)")
    base_record = loop_records[0] if loop_records else {}
    selected_structure = copy.deepcopy(selected_candidate["structure"])
    selected_id = str(selected_candidate["id"])

    current_gains = {**start_gains, **selected_loop_gains}
    current_eg = dict(start_eg)
    best_gains = dict(current_gains)
    best_eg = dict(current_eg)
    best_eval = selected_eval

    # ---- 2. koordinat inişi (seçilen yapı üzerinde) ----
    loop_order = [key for key in LOOP_PARAMS if key in selected_candidate["loop_params"]]
    eg_order = list(ENERGY_PARAMS)
    gain_order = list(STRUCTURED_PARAMS)
    rng.shuffle(gain_order)
    order: list[tuple[str, str]] = (
        [("loop", key) for key in loop_order]
        + [("eg", key) for key in eg_order]
        + [("gain", key) for key in gain_order]
    )
    directions: dict[tuple[str, str], tuple[int, int]] = {}
    for kind, key in order:
        first = 1 if rng.random() < 0.5 else -1
        directions[(kind, key)] = (first, -first)
    improved: list[str] = []
    accepted_moves: list[dict[str, Any]] = []

    def try_move(kind: str, key: str, step_scale: float) -> bool:
        nonlocal best_gains, best_eg, best_eval
        _, _, step = _param_bounds(key)
        for sign in directions[(kind, key)]:
            if evaluator.calls + per_move > call_limit:
                return False
            trial_gains = dict(best_gains)
            trial_eg = dict(best_eg)
            target = trial_eg if kind == "eg" else trial_gains
            raw = target[key] + sign * step * step_scale
            if key in ("fw_pitch_att_ki", "fw_pitch_rate_ki", "fw_flare_hddot_kp", "fw_vs_ki", "fw_throttle_accel_ff", "low_speed_thr_kp"):
                raw = max(0.0, raw)
            value = _clamp_param(key, raw)
            if value == target[key]:
                continue
            old_value = target[key]
            target[key] = value
            result = evaluator.evaluate(
                trial_gains, trial_eg, loop_structure=selected_structure
            )
            if _better(result["objective"], best_eval["objective"]):
                best_gains = trial_gains
                best_eg = trial_eg
                best_eval = result
                accepted_moves.append(
                    {
                        "param": key,
                        "kind": kind,
                        "from": float(old_value),
                        "to": float(value),
                        "objective": float(result["objective"]),
                        "full_successes": int(result["full_successes"]),
                    }
                )
                return True
        return False

    for kind, key in order:
        if not _PARAM_SEARCH_ENABLED or evaluator.calls + per_move > call_limit:
            break
        if try_move(kind, key, 1.0) and key not in improved:
            improved.append(key)
    second_wave = [(kind, key) for kind, key in order if key in improved]
    for kind, key in second_wave:
        if not _PARAM_SEARCH_ENABLED or evaluator.calls + per_move > call_limit:
            break
        try_move(kind, key, 0.5)

    # ---- 3. tırmanış yasası (W12.8; seçilen yapı ve parametreler üzerinde) ----
    climb_law: dict[str, float] = {
        key: float(_EG_DEFAULTS[key]) for key in CLIMB_PARAMS
    }
    climb_records: list[dict[str, Any]] = []
    base_speed_rms = _pool_speed_rms(best_eval)
    for values in _CLIMB_LAW_CANDIDATES:
        if evaluator.calls + per_move > call_limit:
            break
        law = dict(zip(CLIMB_PARAMS, values, strict=True))
        result = evaluator.evaluate(
            dict(best_gains), {**best_eg, **law}, loop_structure=selected_structure
        )
        accepted = _better(result["objective"], best_eval["objective"])
        climb_records.append(
            {
                **law,
                "objective": float(result["objective"]),
                "full_successes": int(result["full_successes"]),
                "speed_track_rms_kt": _pool_speed_rms(result),
                "accepted": bool(accepted),
            }
        )
        if accepted:
            climb_law = law
            best_eval = result
    best_eg = {**best_eg, **climb_law}

    full_eg: dict[str, Any] = {"mode": "w12"}
    full_eg.update({key: float(value) for key, value in _EG_DEFAULTS.items()})
    for key in _EG_DEFAULTS:
        if key in best_eg:
            full_eg[key] = float(best_eg[key])
    loop_gains_final = {
        key: float(best_gains[key]) for key in selected_candidate["loop_params"]
    }
    structured_gains_final = {key: float(best_gains[key]) for key in STRUCTURED_PARAMS}
    best_flights = best_eval["flights"]
    counts = best_eval["class_counts"]
    return {
        "gains": structured_gains_final,
        "loop_gains": loop_gains_final,
        "energy_guidance": full_eg,
        "active_energy_guidance": {key: float(best_eg[key]) for key in ENERGY_PARAMS},
        "climb_law": {
            "selected": dict(climb_law),
            "base_speed_track_rms_kt": base_speed_rms,
            "candidates": climb_records,
        },
        "base_energy_guidance": start_eg,
        "base_gains": {key: float(start_gains[key]) for key in STRUCTURED_PARAMS},
        "base_loop_gains": {
            key: float(_LOOP_PARAM_DEFAULTS[key]) for key in selected_candidate["loop_params"]
        },
        "loop_structure": selected_structure,
        "loop_structure_id": selected_id,
        "loop_search": {
            "candidates": loop_records,
            "selected": selected_id,
            "slots": _LOOP_SEARCH_SLOTS,
            "available": list(LOOP_CANDIDATES),
            "base_objective": float(base_record.get("objective", best_eval["objective"])),
        },
        "objective": float(best_eval["objective"]),
        "base_objective": float(base_record.get("objective", best_eval["objective"])),
        "scores": dict(best_eval["scores"]),
        "base_scores": dict(base_record.get("scores", best_eval["scores"])),
        "ok": dict(best_eval["ok"]),
        "base_ok": dict(base_record.get("ok", best_eval["ok"])),
        "flights": dict(best_flights),
        "base_flights": (
            dict(base_result_eval["flights"]) if base_result_eval is not None else {}
        ),
        "full_successes": int(best_eval["full_successes"]),
        "base_full_successes": int(base_record.get("full_successes", best_eval["full_successes"])),
        "pool_size": int(best_eval["pool_size"]),
        "class_counts": dict(counts),
        "base_class_counts": {
            key: int(base_record.get(key, 0))
            for key in (
                "go_around",
                "hard_landing",
                "crash",
                "no_touchdown_float",
                "other_failure",
            )
        },
        "improved": list(improved),
        "accepted_moves": accepted_moves,
        "segment_calls": 0,
        "flight_calls": int(evaluator.calls),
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


def _resolve_flight_workers(
    flight_workers: int | None, pool_size: int, flight_fn: Any
) -> int:
    """İç paralellik işçi sayısı: param > ``W12_SYNTH_FLIGHT_WORKERS`` > min(8, cpu, havuz)."""
    if flight_fn is not None:
        return 1
    raw: Any = flight_workers
    if raw is None:
        raw = os.environ.get("W12_SYNTH_FLIGHT_WORKERS")
    workers = _DEFAULT_FLIGHT_WORKERS
    if raw is not None and not isinstance(raw, bool):
        try:
            value = int(raw)
            if value >= 1:
                workers = value
        except (TypeError, ValueError):
            workers = _DEFAULT_FLIGHT_WORKERS
    return max(1, min(workers, os.cpu_count() or 1, max(1, int(pool_size))))


def synthesize_autopilot(
    aircraft_def: dict,
    base_autopilot: dict,
    *,
    weights: dict | None = None,
    seed: int = 0,
    flight_workers: int | None = None,
    flight_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict:
    """Taban gövde için tam görev uçuşlarıyla otopilot sentezler (W12 D3.2/D3.3).

    Akış: (1) tohumun 20'lik tam görev havuzundan 10 senaryoluk çeşitlilik
    kapsayan havuz (``_tuning_pool``); (2) Aşama 1: çevrim yapısı adayları
    (``base`` + tohumla seçilmiş 7 alternatif) tam görev havuzunda koşulur,
    en iyisi seçilir; seçilen yapı üzerinde aktif çevrim parametreleri +
    ``ENERGY_PARAMS`` + ``STRUCTURED_PARAMS`` koordinat inişi (toplam uçuş
    çağrısı ``FLIGHT_CALL_BUDGET`` içinde; onarım ve LQR için 1'er adaylık pay
    ayrılır); (3) Aşama 2: doğrusallaştırma + yapısal marjlar + gerekirse
    kazanım onarımı (onarılan aday havuzda 1 adaylık bütçeyle koşulur) +
    LQR/TECS tasarımı (marjlar geçer ve bütçe kalırsa aynı tam görev havuzunda
    değerlendirilir; Aşama 1'i kesin geçerse seçilir).

    Args:
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü (taban gövde; tüm
            uçuşlarda ve doğrusallaştırmada kullanılır; değiştirilmez).
        base_autopilot: Taban ``autopilot_def`` sözlüğü; Aşama 1 kazanımları
            ``base_autopilot["gains"]`` üzerine merge edilir, diğer alanlar
            korunur; çıktıda ``flare_authority="twin"``, ``energy_guidance``
            (mode "w12") ve ``loop_structure`` yazılır.
        weights: Amaç ağırlıkları (``DEFAULT_WEIGHTS`` üzerine merge; 0 =
            kapat); ``None`` → varsayılanlar. Eski ``no_touchdown`` anahtarı
            ``no_touchdown_float``'a eşlenir. Negatif/sayısal olmayan değer
            ``ValueError``/``TypeError``.
        seed: Arama tohumu ve ayar senaryosu tohumu
            (``1000 + (seed mod 1000)``); deterministik. Yapı adayı seçimi,
            kazanım sırası ve adım yönleri tohuma bağlıdır.
        flight_workers: İç havuz paralel işçi sayısı (``None`` → ortam
            ``W12_SYNTH_FLIGHT_WORKERS`` ya da ``min(8, cpu, havuz)``;
            ``1`` → seri, test dostu).
        flight_fn: Test enjeksiyonu: ``flight_fn(scenario, autopilot_def,
            aircraft_def) -> dict``; verilirse tüm uçuşlar süreç içinde seri
            koşulur (işçi havuzu açılmaz).

    Returns:
        dict: ``ok``, ``autopilot_def``, ``method`` (``"structured"`` |
        ``"lqr"``), ``margins`` (SEÇİLEN yöntemin marjları; ``method`` alanlı),
        ``stage1_margins`` (structured), ``stage2_margins`` (LQR),
        ``trim_points``, ``reasons``, ``stage1``, ``stage2``, ``objective``,
        ``elapsed_s``. Alan ayrıntıları modül docstring'indedir.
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

    # ---- tam görev havuzu (tohumun 20'lik havuzundan 10 senaryo) ----
    try:
        scenarios = _tuning_pool(int(seed))
        scenarios_meta = _pool_scenarios_meta(scenarios, _scenario_seed(int(seed)))
    except Exception as exc:  # noqa: BLE001
        reasons.append(f"Ayar senaryosu üretilemedi: {type(exc).__name__}: {exc}")
        result["elapsed_s"] = round(time.perf_counter() - started, 3)
        return result
    if not scenarios:
        reasons.append("Ayar senaryosu havuzu boş (senaryo üretilemedi)")
        result["elapsed_s"] = round(time.perf_counter() - started, 3)
        return result
    per_move = len(scenarios)
    workers = _resolve_flight_workers(flight_workers, per_move, flight_fn)
    # Arama, onarım ve LQR değerlendirmeleri için 1'er adaylık (per_move) pay
    # ayrılır: arama çağrı limiti = bütçe − 2·per_move.
    search_call_limit = max(per_move, FLIGHT_CALL_BUDGET - 2 * per_move)
    runner = _FlightRunner(workers, flight_fn)
    evaluator = _FullFlightEvaluator(
        aircraft_def, base_autopilot, scenarios, merged_weights, runner
    )
    with runner:
        try:
            stage1_raw = _search_stage1(
                evaluator, base_autopilot, int(seed), search_call_limit
            )
        except _FlightsUnavailable as exc:
            reasons.append(f"Aşama 1 yapılamadı: {exc}")
            result["elapsed_s"] = round(time.perf_counter() - started, 3)
            return result
        except Exception as exc:  # noqa: BLE001 — uçuş çökmesi sentezi çökertmesin
            reasons.append(
                f"Aşama 1 uçuş değerlendirmesi hata verdi: {type(exc).__name__}: {exc}"
            )
            result["elapsed_s"] = round(time.perf_counter() - started, 3)
            return result

        stage1_gains = {key: float(stage1_raw["gains"][key]) for key in STRUCTURED_PARAMS}
        stage1_loop_gains = {
            str(key): float(value) for key, value in stage1_raw["loop_gains"].items()
        }
        stage1_structure = copy.deepcopy(dict(stage1_raw["loop_structure"]))
        stage1_eg_full = copy.deepcopy(dict(stage1_raw["energy_guidance"]))

        # ---- Aşama 2: doğrusallaştırma (TEK çağrı) + seçilen yöntemin marjları ----
        stage2_started = time.perf_counter()
        linear_results, linear_attempted = _linearize_points(aircraft_def, reasons)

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
                "segment_calls": 0,
            }
            if repair.get("ok", False) and repair["changed"]:
                objective_before = float(stage1_raw["objective"])
                repaired_gains = {
                    key: float(repair["gains"][key]) for key in STRUCTURED_PARAMS
                }
                can_evaluate_repair = (
                    evaluator.calls + per_move <= FLIGHT_CALL_BUDGET - per_move
                )
                repair_record["budget_available"] = bool(can_evaluate_repair)
                if can_evaluate_repair:
                    trial_eval = evaluator.evaluate(
                        {**repaired_gains, **stage1_loop_gains},
                        {
                            **stage1_raw["active_energy_guidance"],
                            **_EG_FIXED_START,
                            **stage1_raw["climb_law"]["selected"],
                        },
                        loop_structure=stage1_structure,
                    )
                    stage1_gains = repaired_gains
                    stage1_margins = repair["margins"]
                    repair_record["applied"] = True
                    repair_record["objective_before"] = objective_before
                    repair_record["objective_after"] = float(trial_eval["objective"])
                    repair_record["flight_calls"] = per_move
                    repair_record["full_successes_before"] = int(
                        stage1_raw["full_successes"]
                    )
                    repair_record["full_successes_after"] = int(
                        trial_eval["full_successes"]
                    )
                    stage1_raw = dict(stage1_raw)
                    stage1_raw.update(
                        {
                            "gains": dict(stage1_gains),
                            "objective": float(trial_eval["objective"]),
                            "scores": dict(trial_eval["scores"]),
                            "ok": dict(trial_eval["ok"]),
                            "flights": dict(trial_eval["flights"]),
                            "full_successes": int(trial_eval["full_successes"]),
                            "class_counts": dict(trial_eval["class_counts"]),
                            "improved": list(stage1_raw["improved"])
                            + [f"repair:{key}" for key in repair["changed"]],
                            "accepted_moves": list(stage1_raw["accepted_moves"])
                            + [
                                {
                                    "param": f"repair:{key}",
                                    "kind": "repair",
                                    "from": float(pair[0]),
                                    "to": float(pair[1]),
                                    "objective": float(trial_eval["objective"]),
                                    "full_successes": int(trial_eval["full_successes"]),
                                }
                                for key, pair in repair["changed"].items()
                            ],
                            "flight_calls": int(evaluator.calls),
                        }
                    )
                else:
                    repair_record["reason"] = (
                        "bütçe kalmadı: onarılan kazanım tam görev havuzunda değerlendirilemedi"
                    )

        stage1_def = copy.deepcopy(base_copy)
        merged = stage1_def.get("gains")
        merged = dict(merged) if isinstance(merged, dict) else {}
        merged.update(stage1_gains)
        merged.update(stage1_loop_gains)
        stage1_def["gains"] = merged
        stage1_def["flare_authority"] = "twin"
        stage1_def["energy_guidance"] = copy.deepcopy(stage1_eg_full)
        stage1_def["loop_structure"] = copy.deepcopy(stage1_structure)
        result["stage1_margins"] = stage1_margins
        noise_ids = [item["scenario_id"] for item in scenarios_meta if item["sensor_noise"]]
        cleaned_flights = _clean_flights(stage1_raw["flights"])
        cleaned_base_flights = _clean_flights(stage1_raw["base_flights"])
        result["stage1"] = {
            "objective": float(stage1_raw["objective"]),
            "base_objective": float(stage1_raw["base_objective"]),
            "gains": {key: float(stage1_gains[key]) for key in STRUCTURED_PARAMS},
            "base_gains": dict(stage1_raw["base_gains"]),
            "loop_gains": {key: float(value) for key, value in stage1_loop_gains.items()},
            "base_loop_gains": dict(stage1_raw["base_loop_gains"]),
            "energy_guidance": copy.deepcopy(stage1_eg_full),
            "active_energy_guidance": dict(stage1_raw["active_energy_guidance"]),
            "base_energy_guidance": dict(stage1_raw["base_energy_guidance"]),
            "climb_law": copy.deepcopy(stage1_raw["climb_law"]),
            "loop_structure": copy.deepcopy(stage1_structure),
            "loop_structure_id": str(stage1_raw["loop_structure_id"]),
            "loop_search": copy.deepcopy(stage1_raw["loop_search"]),
            "scores": {key: float(value) for key, value in stage1_raw["scores"].items()},
            "base_scores": {
                key: float(value) for key, value in stage1_raw["base_scores"].items()
            },
            "ok": {key: bool(value) for key, value in stage1_raw["ok"].items()},
            "base_ok": {key: bool(value) for key, value in stage1_raw["base_ok"].items()},
            "improved": list(stage1_raw["improved"]),
            "accepted_moves": copy.deepcopy(stage1_raw["accepted_moves"]),
            "segment_calls": 0,
            "flight_calls": int(stage1_raw["flight_calls"]),
            "flight_call_budget": int(FLIGHT_CALL_BUDGET),
            "flight_workers": int(workers),
            "pool_size": int(stage1_raw["pool_size"]),
            "full_successes": int(stage1_raw["full_successes"]),
            "base_full_successes": int(stage1_raw["base_full_successes"]),
            "full_rate": float(stage1_raw["full_successes"])
            / max(1, int(stage1_raw["pool_size"])),
            "class_counts": dict(stage1_raw["class_counts"]),
            "base_class_counts": dict(stage1_raw["base_class_counts"]),
            "flights": cleaned_flights,
            "base_flights": cleaned_base_flights,
            "segments": _clean_flights(stage1_raw["flights"]),
            "tuning_scenario_seed": _scenario_seed(int(seed)),
            "tuning_pool": {
                "seed": _scenario_seed(int(seed)),
                "size": len(scenarios),
                "indices": [item["pool_index"] for item in scenarios_meta],
                "scenarios": [str(item["scenario_id"]) for item in scenarios_meta],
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
            "flight_calls": 0,
            "elapsed_s": 0.0,
        }

        selected_margins = copy.deepcopy(stage1_margins)
        if schedule is not None and stage2_margins.get("ok", False):
            lqr_def = copy.deepcopy(stage1_def)
            lqr_def["gain_schedule"] = copy.deepcopy(schedule)
            lqr_def["architecture"] = "px4_cascaded_pid_tecs_lqr"
            lqr_def["fcs_blocks"] = [
                {
                    "id": "tecs_energy_guidance",
                    "type": "tecs",
                    "params": {"pitch": "total_energy", "throttle": "energy_distribution"},
                },
                {
                    "id": "lqr_gain_schedule",
                    "type": "lqr",
                    "params": {"points": float(len(schedule) - 1)},
                },
                {
                    "id": "flare_servo",
                    "type": "flare",
                    "params": {"authority": 1.0 if lqr_def.get("flare_authority") == "twin" else 0.0},
                },
            ]
            if evaluator.calls + per_move <= FLIGHT_CALL_BUDGET:
                try:
                    calls_before = evaluator.calls
                    lqr_eval = evaluator.evaluate_definition(lqr_def)
                    stage2_record["flight_calls"] = evaluator.calls - calls_before
                    lqr_objective = float(lqr_eval["objective"])
                    stage2_record["objective"] = lqr_objective
                    stage2_record["scores"] = {
                        key: float(value) for key, value in lqr_eval["scores"].items()
                    }
                    stage2_record["ok"] = {
                        key: bool(value) for key, value in lqr_eval["ok"].items()
                    }
                    stage2_record["flights"] = _clean_flights(lqr_eval["flights"])
                    stage2_record["full_successes"] = int(lqr_eval["full_successes"])
                    stage2_record["class_counts"] = dict(lqr_eval["class_counts"])
                    result["objective"]["stage2"] = lqr_objective
                    if _PARAM_SEARCH_ENABLED and _better(
                        lqr_objective, float(stage1_raw["objective"])
                    ):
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
                        if _PARAM_SEARCH_ENABLED:
                            stage2_record["reason"] = (
                                f"LQR aynı havuzda Aşama 1'i geçemedi "
                                f"(LQR {lqr_objective:.4f} ≥ Aşama 1 {stage1_raw['objective']:.4f})"
                            )
                        else:
                            # W12.7: dayanıklı başlangıç dondurulmuş — LQR
                            # tasarımı değerlendirilir ama seçilmez (LQR
                            # gövdeye özel kazanç çizelgesi aday gövde
                            # ailesinde kapıyı bozuyordu: seed 1041, 36/40).
                            stage2_record["reason"] = (
                                "W12.7 parametre araması kapalı: LQR değerlendirildi, "
                                f"seçilmedi (LQR {lqr_objective:.4f}, "
                                f"Aşama 1 {stage1_raw['objective']:.4f})"
                            )
                        reasons.append(f"{stage2_record['reason']}; Aşama 1 (yapısal ayar) seçildi")
                except Exception as exc:  # noqa: BLE001
                    reasons.append(
                        f"Aşama 2 LQR uçuş değerlendirmesi hata verdi: {type(exc).__name__}: {exc}"
                    )
                    result["method"] = "structured"
                    result["autopilot_def"] = stage1_def
                    result["objective"]["selected"] = float(stage1_raw["objective"])
                    stage2_record["reason"] = f"LQR değerlendirme hatası: {type(exc).__name__}"
            else:
                result["method"] = "structured"
                result["autopilot_def"] = stage1_def
                result["objective"]["selected"] = float(stage1_raw["objective"])
                stage2_record["selected"] = False
                stage2_record["reason"] = (
                    "LQR değerlendirmesi için uçuş bütçesi kalmadı; Aşama 1 (yapısal ayar) seçildi"
                )
                reasons.append(
                    "LQR aynı tam görev havuzunda değerlendirilemedi (bütçe kalmadı); "
                    "Aşama 1 (yapısal ayar) seçildi"
                )
        else:
            result["method"] = "structured"
            result["autopilot_def"] = stage1_def
            result["objective"]["selected"] = float(stage1_raw["objective"])
            if schedule is not None and not stage2_margins.get("ok", False):
                stage2_record["reason"] = "Marj şartı geçmedi; LQR seçilmedi"
            elif schedule is None:
                stage2_record["reason"] = "LQR tasarımı yok"
            if schedule is None and not any("Aşama 2" in text for text in reasons):
                reasons.append(
                    "Aşama 2: LQR çizelgesi üretilemedi; Aşama 1 (yapısal ayar) seçildi"
                )

        selected_margins["method"] = result["method"]
        result["margins"] = selected_margins
        stage2_record["elapsed_s"] = round(time.perf_counter() - stage2_started, 3)
        result["stage2"] = stage2_record
        selected_ok = bool(selected_margins.get("ok", False))
        result["ok"] = bool(stage1_raw is not None and selected_ok)
        if not selected_ok:
            if result["method"] == "structured":
                if stage1_margins.get("points"):
                    reasons.append(
                        _margin_failure_text(stage1_margins, "Aşama 1 (structured)")
                    )
            else:
                reasons.append(_margin_failure_text(stage2_margins, "LQR"))
            if not any("Marj" in text or "Aşama 2" in text for text in reasons):
                reasons.append("Marj şartı geçmedi ya da doğrusal model çözülemedi")
        if runner.infra_events:
            result["infra_events"] = int(runner.infra_events)
        result["elapsed_s"] = round(time.perf_counter() - started, 3)
        return result
