"""Tier-1 gerçek JSBSim uçuş koşumu — A4 (JSBSim Koşumcu).

plan.md §6 Tier-1'in gerçek koşum çekirdeği: tek bir senaryoyu (scenario
sözleşmesi kaydını) JSBSim f16 + ``reset00`` üzerinde uçurur ve kaba ama
GERÇEK ölçümlerle ``flight_summary`` hammaddesi üretir (başarı etiketi,
maksimum G, iniş batışı, tailstrike, pist sapması, faz süreleri, A3 kapı
izlemesi). plan.md §2 karar 14-16: 120 Hz fizik, karar döngüsü oversample
ile her fizik adımında beslenir; PX4 ikizi 100 Hz'de çağrılır.

Geometri kararı: düz-hat görevi. Altı faz kalkış pisti merkezinin
uzantısında (``psi0`` yönünde) ilerler; iniş aynı merkez hattadır ve
sapma, enine-iz (cross-track) uzaklığıdır. Dönüşlü profil fiziksel olarak
uyumsuzdur (600 sn'de ~100 km) — bu karar plan.md §6 Tier-1 açıklamasının
"düz dışa uçuş + dönüş inişi" yorumudur. Rüzgâr kayması tüm ufukta
birikir: 40 kt yan rüzgâr pistten çıkmaya sürükler (plan.md Gen-0 beklentisi).

Seyir sıkıştırma (plan.md §10 revize notu — seyir sim-süre kısaltması
bütçe kolu): ``cruise_speedup`` > 1 iken SEYIR fazında fizik adımı
``DT × cruise_speedup``'a büyütülür ve fazdan çıkışta taban dt'ye dönülür;
faz sınırına kısmi adımla tam inilir. Diğer fazların adımları ASLA
değişmez; otopilotun süre-bağımlı bileşenleri adım süresiyle ölçeklenir.
Politika: Tier-1 hız, Tier-2 doğruluk — sıkıştırmanın uyarlama etkisi
Tier-2 (gerçek PX4 SITL) doğrulamasında silinir.

Go-around politikası (plan.md §2 karar 9): INIS fazında sapma eşiği aşılır
ya da glide yolu kararsızsa (kaza-eşdeğeri batış / enerji kaybı hızı)
otopilot güvenli tırmanışa döner ve uçuş ``partial_success`` ile kapanır.
Bu, kaza/sert iniş yollarının İKAMESİ DEĞİLDİR: karar tabanının (100 ft)
altında go-around denenmez ve itki yoksa tırmanış gerçekleşmez — normal
failure yolu sürer. KABA kuraldır; tırmanış→devre→yeniden yaklaşma ve
karar 9'un "nihai hâlâ iniş zorunlu" şartı Faz 4'te rafine edilir.

Arıza derinleştirme (plan.md §2 karar 4): motor çıkışı ani %0 kesme değil
F100 sınıfı spool-down sönümüdür (~3-6 sn); flap/iniş takımı mekanik
süreçtir (kilitlenme anı, 2-4 sn rampalı takım uzaması, tam arıza = donmuş
konum); ``cg_shift`` ani sıçrama değil üstel rampa; ``sensor_noise``
gürültü büyüklüğü ``severity`` ile ölçeklenir.

Kontrol zinciri (kanal haritası A5/``F16_CHANNEL_MAP``):
* ``PX4Twin.step`` iki modda çağrılır (``use_twin_commands`` kolonu):
  * ``fallback`` (varsayılan, Gen-0 v1 taban çizgisi): ikiz yalnızca
    100 Hz prob olarak çağrılır, dönüşü yok sayılır; komutları Gen-0 taban
    otopilotu üretir. Faz-4 stub ikizde ilk ``NotImplementedError``'da
    kilitleme ile prob tamamen durur ve ``twin_stub`` bayrağı kayda geçer.
  * ``real``: ikiz her fizik adımında çağrılır ve dönüşü TÜKETİLİR —
    döndürülen her kanal ``_write`` ile fdm'e yazılır (sürülemez kanal
    ``KeyError``, sonlu olmayan değer ``ValueError``); boş/None dönüşte o
    adım taban otopilotla geçer (hibrit). Stub/hesap-hatası durumunda ikiz
    kalıcı kilide alınır (``twin_stub`` / ``twin_fault``) ve kalan uçuş
    taban otopilotla sürer. W12.6 arıza katmanı: ikiz komutları taban
    otopilotun arızalı komutlarını ezmesin diye ``_apply_twin_commands``
    yazımdan önce ``_twin_failure_overlay`` uygular — tek motorlu
    ``engine`` arızasında gaz komutu kalan itki tavanı ``thr_limit =
    THR_MIL × decay`` ile kısılır, ``cg_shift`` arızasında elevator
    komutuna taban yoldaki bias terimi eklenir (komut kaynağından bağımsız
    son FDM komutu); arıza yokken/etkin değilken sonuçlar bayt-eşittir.
* Komut yazımı yalnızca sürülebilir kanallara (``fcs/*-cmd-norm``, 6 kanal)
  açıktır; TEF/LEF/Hook/Canopy gibi ``drivable=False`` kanallara
  dokunulmaz. İniş takımı ``gear/gear-cmd-norm`` ve fren ``fcs/brake-cmd``
  FCS kanal haritası dışı yardımcı özelliklerdir; harita kuralı
  ``fcs/*-cmd-norm`` kanallarını kapsar ve bu ikisi her iki modda taban
  otopilotun ev sahipliğindedir.

Gen-0 taban otopilotu kasıtlı olarak VASIFSIZDIR (plan.md §5): PX4
varsayılan kazanç seviyesine denk "orta ama gerçekçi" sonuç hedefi. Kapılar
(A3) yalnızca İZLEME amaçlıdır — sonucu etkilemez, özetle raporlanır.

Tanım-bazlı (parametrik) model (B1 — W8 analizi kök neden 3): ``run_flight``
opsiyonel ``aircraft_def`` alır. ``None`` (varsayılan) → eski stok davranış
aynen (paket-içi ``f16`` + ``reset00``). Sözlük verilirse
``AircraftDefinition.from_dict`` → ``airframe.xml_export.export_f16_variant``
(``aero_scaling=True`` + motor kapısı; motor kolları **toplam itki** bandı
``count × max_thrust_n / 129000 N`` xml_export'un evrim bandı dışındaysa
yalnız motor yaması atlanır ve neden kayda geçer; sözleşme örneği
2×76000 N = 152 kN → 1.178294 bant içidir) ile self-contained varyant dizini
üretilir/önbellekten alınır, JSBSim'e ``set_aircraft_path`` +
``load_model(model)`` + ``load_ic(reset_<model>, True)`` ile yüklenir.
Geometri/kütle/CG/iniş takımı/aero ölçekleme artık Tier-1 uçuşunu değiştirir.
Önbellek anahtarı kanonik ``aircraft_def`` + export seçenekleri + export kodu
imzasıdır; dizin ``EVO_VARIANT_CACHE`` ya da
``<repo>/artifacts/w6_variants/<hash>/`` altındadır (tmp dizin → atomik
rename; eşzamanlı iki süreçten biri kazanır). Export/şema hatası stok f16'ya
DÜŞMEZ: açık Türkçe ``ValueError``/``RuntimeError`` fırlatılır.

Çok motorlu uçuş (W12 D1): motor sayısı varyant manifesti
``propulsion.count`` → tanım ``engine.count`` → FDM özelliği
(``propulsion/num-engines`` / motor indeksleri) → varsayılan 1 sırasıyla
çözülür (stok f16 tek motor). İlk adımda her motor için
``propulsion/engine[i]/set-running = 1`` yazılır; gaz komutu ortak ``_write``
yolunda skaler ``fcs/throttle-cmd-norm`` yanında her motor için
``fcs/throttle-cmd-norm[i]`` kanalına fan-out edilir (ikiz, flare ve
go-around yolları dahil). Motor arızası çok motorluda varsayılan olarak
**tek motor kaybıdır** (engine[0] spool-down ile kalıntıya söner, diğer
motorlar komut edilen gazda kalır); eski toplam itki kaybı
``failure.engine_scope = "all"`` (ya da ``failure.scope = "all"``) ile
seçilir.

Sahiplik: A4 (plan.md §14.2) — yazma hakkı yalnızca ``runner_jsbsim/``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import shutil
import tempfile
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from px4_twin.channel_map import F16_CHANNEL_MAP, FcsRole, validate_mapping
from px4_twin.controller import DEFAULT_GAINS, PX4Twin
from runner_jsbsim._lazy import require_jsbsim
from runner_jsbsim.turbulence import turbulence_from_scenario
from scenarios.mission import FULL_MISSION, MISSION_ROUTE_NM, mission_total_s

__all__ = [
    "DEFAULT_AUTOPILOT_DEF",
    "DRIVABLE_FCS_CHANNELS",
    "LEGACY_AUTOPILOT_DEF",
    "NEW_FAILURE_REASONS",
    "VARIANT_CACHE_ENV",
    "prepare_aircraft_variant",
    "run_flight",
    "variant_cache_key",
    "variant_cache_root",
]

NEW_FAILURE_REASONS: tuple[str, ...] = (
    "no_touchdown_float",
    "goaround_abort",
    "shear_energy_unmanaged",
)
#: W4 kalıntı sebep üçlüsü — CANONICAL TEK KAYNAK (W4 plan §2a Değişiklik 3,
#: §3 sabit tablosu; flight_summary.schema.json 1.2.0 enum'u bu adlarla
#: eşlenmiştir; a7 ``metrics`` bu üçlüyü yalnız buradan import eder, kopya
#: tanım YASAKTır — Analiz-A bulgusu R: G=3.0 üç-kopya dersinin tekrarı).
#: Üretim kuralları (``run_flight`` sonuç eşlemesi):
#: * temassız-bitmiş koşum (temas yok, GA yok) → ``no_touchdown_float``
#:   (``partial_success`` altında; A5 hız yasası bu kalıntıyı temasa getirir);
#: * GA'ya kaçış (sapma > 200 m / enerji) → ``goaround_abort``
#:   (``partial_success`` altında);
#: * ALCALMA'dan itibaren 600+ kt dalış / enerji yönetimsizliği →
#:   ``shear_energy_unmanaged`` (``failure`` ve ``partial_success`` altına
#:   eklenebilir; ``full_success`` ASLA reason taşımaz).

DT: float = 1.0 / 120.0
#: JSBSim fizik adımı (sn); koşumcunun hedef dt'si (plan.md §10 bütçe tablosu).

KT2FPS: float = 1.68781
FPS2MS: float = 0.3048
M_PER_DEG_LAT: float = 111_320.0

MISSION_END_S: float = mission_total_s()
#: Tam görev süresi (FULL_MISSION'dan türetilir; bugün 760 sn).
N_PHASES: int = len(FULL_MISSION)

ALT_TARGETS: tuple[float, ...] = tuple(phase.altitude_ft for phase in FULL_MISSION)
SPD_TARGETS: tuple[float, ...] = tuple(
    9999.0 if idx == 0 else phase.speed_kt for idx, phase in enumerate(FULL_MISSION)
)
#: Kalkış hız hedefi kullanılmaz (9999 = "yok"); diğer fazlar görev hızları.
_FULL_SPD_TARGETS: tuple[float, ...] = tuple(phase.speed_kt for phase in FULL_MISSION)
#: FULL_MISSION'un kendi hız sütunu (faz 0 = 180; senaryo ``phases`` karşılaştırma tabanı).
_FULL_DURATIONS: tuple[float, ...] = tuple(phase.duration_s for phase in FULL_MISSION)

PHASE_START: list[float] = []
_ACC = 0.0
for _PH in FULL_MISSION:
    PHASE_START.append(_ACC)
    _ACC += _PH.duration_s
PHASE_START.append(_ACC)

_SCHEMA_PHASE_NAMES: tuple[str, ...] = (
    "takeoff",
    "climb",
    "cruise",
    "descent",
    "approach",
    "landing",
)
#: scenario.schema.json v1.1.0 ``phases[].name`` kanonik sırası.
_PHASE_NAME_ALIASES: dict[str, str] = {
    "kalkis": "takeoff",
    "tirmanis": "climb",
    "seyir": "cruise",
    "alcalma": "descent",
    "yaklasma": "approach",
    "inis": "landing",
}
#: Türkçe görev faz adlarının şema adına eşlemesi (elle yazılmış senaryolar).

DRY_LBS: float = 17_630.0
MIN_FUEL_LBS: float = 3_000.0
TANK_INT_LBS: float = 6_972.0
TANK_EXT_LBS: float = 5_982.0
#: f16 yakıt tankları (iç/dış); kütle enjeksiyonu yakıtla yapılır (yakıt=0 →
#: itki=0 örnekleri bozmasın diye taban 3000 lb).

CG_OFFSET_MAX_M: float = 0.5
#: W12.2 senaryo ``cg_offset_m`` makul sınırı (m): |değer| > 0.5 → Türkçe
#: ``ValueError`` (sessiz kırpma yok). Izgara ±0.05 m ve MC ±0.05 m bandı
#: içindedir; sınır dışı değer veri hatasıdır.

CG_TRIM_BALLAST_MAX_LBS: float = 800.0
#: W12.2 CG kaydırma balastı üst sınırı (lb): ``m_p = min(800, fuel × 0.5)``.
#: Balast yakıt tanklarından düşülüp sıfır-kütleli ``cg_trim`` pointmass'ine
#: (JSBSim indeksi 0; A3 her varyant XML'ine ilk pointmass olarak ekler) konur;
#: toplam ağırlık ``empty + fuel`` değişmez → senaryo ``mass_kg`` korunur.

CG_TRIM_WEIGHT_TOL_LBS: float = 0.02
#: W12.2 iki ``run_ic`` arasında ağırlık korunumu toleransı (lb): tanklardan
#: −m_p, balast pointmass'ine +m_p; toplam birebir aynı kalmalı.

CG_TRIM_CG_TOL_IN: float = 0.05
#: W12.2 hedef CG (in) ile ikinci ``run_ic`` sonrası ``inertia/cg-x-in``
#: arasındaki kabul toleransı (in).

M_PER_INCH: float = 0.0254
#: inç → metre (CG kayması m ↔ JSBSim yapısal X in).

THR_MIL: float = 0.5
#: fcs/throttle1 = cmd × 2 → cmd 0.5 = tam askeri güç (motor XML doğrulaması).

HARD_NZ: float = 3.0
CRASH_SINK_MS: float = 6.0
RUNWAY_HALF_WIDTH_M: float = 200.0
TAILSTRIKE_THETA_DEG: float = 12.0

TD_TARGET_SPEED_KT: float = 150.0
#: W12 D2 plan §9 temas hızı hedefi (kt): ``td_speed_error_kt =
#: touchdown_speed_kt − 150.0`` (işaretli; plan hedefi 150 kt).

SATURATION_THRESHOLD: float = 0.98
#: W12 D2 ``control_saturation_frac`` eşiği: elevator/aileron/rudder için
#: |komut| ≥ 0.98; gaz için ≤ 0.02 (rölanti) ya da ≥ 0.98 (tam).

THROTTLE_IDLE_THRESHOLD: float = 0.02
#: W12 D2 gaz kanalı alt doygunluk eşiği (``control_saturation_frac``).

METERS_PER_NM: float = 1852.0
#: W12 D2 ``distance_nm`` birimi (deniz mili = 1852 m).

LANDING_GRACE_S: float = 60.0
#: Sabit rota yakıtı: seyrin sonundaki bu pencerede (sn) ölçülen kg/nm, rota
#: farkını seyir mesafesine çevirir (alçalmayı erken başlatmanın eşdeğeri).
CRUISE_TAIL_S: float = 60.0
#: İniş ek süresi (sn): görev sim süresi (MISSION_END_S = 760 sn) dolduğunda
#: uçak hâlâ son fazda (INIS), iniş penceresinde ve alçalmaktaysa temasına en
#: fazla bu kadar ek süre tanınır. W9 kök nedeni 30 sn'ydi (stok f16 760 sn'lik
#: görevde 758,9 sn'de temas ediyordu — 1 sn pay; örnek varyant 760 sn'de
#: 94 ft AGL'de 12 ft/s alçalıyordu). W12.1 kullanıcı bulgusu: doğru hızla
#: (150 kt) makul süzülmeyle yaklaşan aday 760 sn'de hâlâ havadayken
#: kesiliyor, "süre şartı gevşetilince aynı aday 55/60 → 59/60" oluyordu.
#: 60 sn: 150 kt (≈253 ft/s) 3-5° süzülmede 800-1300 ft irtifa eritir; INIS
#: nominal profili de 1500 ft hedefini 60 sn'de indirir. Üst sınır hâlâ
#: sürelidir (760 + 60 = 820 sn hard cap): havada asılı kalan "float" aday
#: yine ``no_touchdown_float`` ile kesilir. Temas eden/kalkan uçuşlarda
#: (t < 760) davranış bayt-bayt aynıdır; go-around penceresi (GA) etkilenmez.

LANDING_GRACE_MAX_AGL_FT: float = 1500.0
#: İniş ek süresinin açık kalabileceği en yüksek AGL (ft). W9'da 500 ft'ti;
#: W12.1: 1500 ft — YAKLASMA (faz 4) hedef irtifası ve INIS'in nominal
#: başlangıç yüksekliği; 760 sn'de bu yüksekliğe kadar olan ve alçalan uçak
#: "kısa finâlde" sayılır (500 ft üstünde doğru hızla süzülen uçak kesiliyordu).
#: Üstündeki uçak görev MISSION_END_S'de normal biter.

LANDING_GRACE_HDOT_FPS: float = 2.0
#: İniş ek süresinin "alçalma trendi" eşiği (ft/s). W10'da 1.0 ft/s'ti,
#: görev sonu 760 sn'de 5,7 ft AGL'de sensor_noise hdot gürültüsüyle hover
#: yapan uçağı (hdot≈0) eski katı ``hdot < 0`` koşulundan kurtarıyordu. W12.1:
#: 2.0 ft/s — hafif balloon (+1..+2 ft/s tırmanış) ya da flare yüzmesi grace'i
#: kapatıp doğru hızla inen uçağı kesmesin; süre sınırı (820 sn) float'ı
#: zaten keser. ``hdot_lpf=None`` (eski çağrılar) katı ``hdot < 0`` korur.

LANDING_GRACE_HDOT_TAU_S: float = 0.3
#: Grace kararı için hdot alçak geçiren zaman sabiti (sn; run_flight içi).

LANDING_GRACE_ROLLOUT_S: float = 5.0
#: W12.1: iniş penceresinde (``t ≥ mission_end_s``) temas eden uçuşta temas
#: sonrası koşunun uzatıldığı süre (sn). Normal uçuşta (temas < 760) koşu
#: mission_end_s'e kadar sürer (tipik 755 temasında ~5 sn rollout). Grace
#: temasında döngü bir sonraki adımda kesilseydi: ``max_g_land`` ±0,5 sn
#: penceresi tek adımda kalır (iniş G tepesi kaçar → sert inişler
#: full_success görünür — ölçüm: g000-c01 m1500-000001 WOW teması 5,3 m/s
#: batışla max_g_land 0,18 g'ye düşüyordu), ``landing_distance_m`` 0,0 kalır
#: (Pareto iniş mesafesinden düşer), devrilme/sapma denetimi atlanır. 5 sn
#: on-time uçuşun tipik rollout penceresiyle karşılaştırılabilir; toplam
#: üst sınır 820 + 5 = 825 sn < n_steps (840 sn, go-around payı dâhil).

GO_AROUND_DURATION_S: float = 20.0
#: Go-around güvenli tırmanış penceresi (sn; W10: 60 → 20). KABA kural:
#: tırmanış→devre→yeniden yaklaşma YOKTUR — yalnız güvenli tırmanış ve
#: görev bitişi (+20 sn); karar 9'un "nihai hâlâ iniş zorunlu" şartı Faz
#: 4'te rafine. ``ga_end_t = ga_t + GO_AROUND_DURATION_S`` mantığı korunur.

GA_DEVIATION_M: float = RUNWAY_HALF_WIDTH_M
#: Go-around sapma eşiği (m): pist yarısı genişlik sınırıyla aynı — iniş
#: sürülürse ``runway_exit`` kaçınılmaz olan sapmada go-around verilir.

GA_MIN_AGL_FT: float = 100.0
#: Go-around karar tabanı (ft AGL): bunun altında "inişe karar verilmiş"
#: sayılır; go-around DENENMEZ, normal iniş/kaza yolu sürer (karar 9,
#: go-around kaza ikamesi değildir).

GA_FINAL_AGL_FT: float = 150.0
#: Batış tabanlı go-around penceresinin üst sınırı (ft AGL): flare
#: penceresi — bu yüksekliğin üstündeki dik dalış flare ile kurtarılabilir.

GA_SINK_MS: float = CRASH_SINK_MS
#: Kararsız glide yolu batış eşiği (m/s, temas penceresi ortalaması):
#: kaza-eşdeğeri batış — temas anında bu değer kaza sayılır; flare
#: penceresinde hâlâ bu batıştaysa glide yolu kararsızdır (go-around).

GA_MIN_SPEED_KT: float = 130.0
#: Kararsız glide yolu hız eşiği (kt): INIS konfigürasyonunda bu hızın
#: altı enerji kaybı işaretidir (ör. motor çıkışı; stall marjı).

GA_THETA_RAD: float = 0.09
#: Go-around tırmanış burnu (rad ≈ 5.2°) — mil güçte sürdürülebilir; W10'da
#: yalnız ≤ ``GA_THETA_FAST_KT`` hızda hedeftir (hızla azaltılır: hız kesme
#: önce + G-sınırlı çekiliş; hedef GA tepe G'si ≤ ~3,5).

GA_THETA_LOW_RAD: float = 0.04
#: Düşük hızda (150 kt altı) go-around burnu: kalkışma/paydal koruması.

GA_THETA_FAST_KT: float = 200.0
#: W10 G-sınırlı go-around: bu hızın üstünde (1) burun hedefi
#: ``GA_THETA_RAD × (GA_THETA_FAST_KT / vc_kt)²`` ile azaltılır, (2) gaz
#: ``GA_FAST_THROTTLE_CAP`` ile kısılır ve süruptör açılır (hız kesme önce;
#: yüksek hızda tam çekiliş ~6 g üretiyordu).

GA_FAST_THROTTLE_CAP: float = 0.05
#: GA_THETA_FAST_KT üstünde go-around gaz tavanı (hız kesme önce).

GA_NZ_SOFT: float = 2.4
#: W10 G-sınırlayıcı yumuşak eşik (g): anlık nz bunun üstündeyse go-around
#: elevator komutuna burun-aşağı düzeltmesi eklenir.

GA_NZ_GAIN: float = 0.9
#: G-sınırlayıcı kazancı (elevator komutu / g aşımı; pozitif = burun aşağı).

GA_MIN_THRUST_CAP: float = 0.20
#: Go-around itki şartı: karar anında kalan gaz kapasitesi (THR_MIL
#: kesri) bunun altındaysa tırmanış sürdürülemez sayılır — go-around
#: DENENMEZ, normal failure yolu sürer (ör. yüksek şiddetli motor
#: çıkışı; motor severity ≥ ~0.6 → kapasite yetersiz).

FLARE_HDOT_FILTER_TAU_S: float = 0.15
#: W10: flare servosu hdot alçak geçiren zaman sabiti (sn). sensor_noise
#: hdot'a σ = 2 ft/s gürültü ekler; ham hdot ile ``max(0, -hdot)`` pozitif
#: yanlı (E[max(0,-hdot)] > 0) burun-yukarı üretip uçağı takım yüksekliğinde
#: (~5,7 ft) hover'da tutuyordu. τ = 0,15 sn gürültü std'sini ~6× küçültür
#: (120 Hz'de α = 1 - exp(-dt/τ)); temiz uçusta yalnız 0,15 sn gecikme.

FLARE_ENGAGE_AGL_FT: float = 45.0
#: INIS flare penceresi (ft AGL): bu yüksekliğin altında (ilk temastan
#: önce) pitch hedefi, MSL alt-hatası yasasının yerine batış-servolu
#: flare yasasına geçer. Gerekçe: 1500 ft'lik INIS dalışı ``th_lo``
#: kıskacında doyar; kıskacın bıraktığı ~250 ft'ten itibaren doğal
#: toparlanma başlasa da sürek/akort gecikmesi uçak burun-aşağı ve
#: ~3+ m/s batışla temasa girer (temas nz zirvesi 5-6.5 g → sert iniş).
#: Pencere yüksekliği zaman bütçesiyle dengelenmiştir: 60-100 ft'te
#: flare, batış hedefine fazlaca yukarıda oturup kalan mesafeyi görev
#: bitişine sığdıramaz (temas yok → partial_success; m7-000006/9);
#: 45 ft'te dalış son hızını taşır, flare teması ~755 sn'de tamamlar
#: (bütçe: görev sonu 760 sn) ve zaten yumuşak gelen yaklaşımayı fazla
#: yüzdürmez. Girdiler agl (temiz) + hdot'tur; sensor_noise kirletmez.
#: Kapı AGl-BİRİNCİLDİR (v1.1 flare): pencereye giriş tek başına kapıyı
#: açar — batış eşiği kapı koşulu DEĞİLDİR (bkz. "Varyant-adaptif flare"
#: bölümü, runner_jsbsim/README.md).

FLARE_HDOT_GAIN: float = 0.0035
#: Flare burun kazancı (rad / (ft/s)): hdot −20 ft/s → +0.070 rad (~4°).
#: İlk yakalama payı: pencere girişindeki güçlü dalışı çabuk söndürür.

FLARE_SINK_TARGET_FPS: float = 3.0
#: Flare batış hedefi (ft/s ≈ 0.91 m/s): flare yasası batışı bu hedefe
#: götürür. SIFIRDAN BÜYÜKTÜR — uçak her zaman aşağı iner; temas
#: algılama eşiği (agl 5.6 ft, takım statik yüksekliği 5.64-5.65 ft'in
#: altında) ancak gerçek batışta geçilir: sıfır batışlı temasta takım
#: 0.04 ft'ten az sıkışır, agl 5.64'te KALIR ve temas algılanmaz
#: (FLARE_KP 4.5 + hedef 4.0 koşusunda uçak 9 sn takımda oturup
#: touched=False kaldı). Hedef ayrıca 3 g eşiğinin altında tutar:
#: temas nz tepesi ~ batış × süratle ölçeklenir (kalibrasyon: 0.62 m/s →
#: 1.57 g; 1.28 → 1.68; 2.41-3.24 → 3.8-6.5; 220 kt civarı).

FLARE_INTEGRAL_GAIN: float = 0.0025
#: Flare integral kazancı (rad / (ft/s·s)): batış hedefine göre yavaş
#: bütünleşme — P-only pitch döngüsünün trim droop'unu (hedefin ~1.8°
#: altına oturması) ezer, batışı hedefe KİLİTLER. Anti-windup: oransal
#: pay üst sınırdayken (ilk pull-up) bütünleyici DONUR, hata ±3 ft/s
#: bandına kırpılır (ilk yakalama sırasında doyma yok); flare dışı her
#: adımda sıfıra çekilir. Gürültü walk'u ihmal edilebilir.

FLARE_ERR_CLAMP_FPS: float = 3.0
#: Flare integral hata kırpımı (ft/s): bütünleyici yalnızca hedefe yakın
#: küçük hataları görür; ilk pull-up'taki dev batış hatası bütünleyiciyi
#: doldurup uçağı 50 ft'te "yüzdürmez" (anti-windup). Alt yönde kırpım
#: daha dar olmalı: hedef altına düşen batışta (yer etkisi yüzerliği)
#: burun-aşağı yetki sınırlı kalsın — ani dalış darbesi temas anındaki
#: nz sivrilmesini büyütür (m7-000011 sekme teması).

FLARE_ERR_CLAMP_MIN_FPS: float = -1.5
#: Flare integral hata alt kırpımı (ft/s): negatif hata (batış hedefin
#: altında) yavaş bütünlenir; yukarıdaki asimetri gerekçesi.

FLARE_THETA_MIN_RAD: float = -0.02
#: Flare burun alt sınırı (rad ≈ −1.1°): yer etkisi + TEF, takım
#: yüksekliğinde sıfır batışlı yüzerlik üretebilir; hedef batışın altına
#: düşen flare, burunu hafif aşağı vererek temasa devam edebilmelidir
#: (0.0 alt sınırıyla flap 5.64 ft'te asılı kaldı — temas hiç geçilmedi).

FLARE_THETA_MAX_RAD: float = 0.10
#: Flare burun üst sınırı (rad ≈ 5.7°): pull-up yetkisi; tailstrike
#: bandından (12°) ve stall korumasından uzak.

FLARE_REARM_SINK_MS: float = 2.2
#: Flare yeniden silahlanma batış eşiği (m/s): flare penceresinde
#: DIK batışla gelen (veya balloon sonrası yeniden dikleşen) profilde
#: kapı bu batışın ÜSTÜNDE açılır. TARİHÇE (v1.1 flare): bu değer bir
#: dönem tek başına açılış koşuluydu (``FLARE_ENGAGE_MIN_SINK_MS``);
#: ölçüm, eşiğin dar-niyet eşiği olduğunu gösterdi — yumuşak yaklaşan
#: profiller pencerede ~1.9-2.2 m/s ile kapıyı atlayıp ~2.0 m/s temasla
#: hard_landing üretiyordu (m42 serisi çözümleri + gen1_run m44 üçlüsü).
#: Bugün açılış AGl-birincildir (yumuşak giriş: yaklaşım başına tek
#: atımlık, eşiksiz — bkz. ``_BaselineAutopilot.step`` kapı bloğu);
#: 2.2 m/s eşiği yalnızca balloon-sonrası YENİDEN silahlanmanın enerji
#: ayrıştırıcısı olarak kalır (dik-girişli taban profilleriyle
#: bayt-uyum; ölçüm: eşiksiz yeniden silahlanma m43-000001'i
#: 4,285 → 7,277 m/s kazaya kaydırdı).

TD_SB_DELAY_S: float = 0.4
#: Temas sonrası süruptör gecikmesi (sn): ilk temas anında süruptör anında
#: açılırsa (eski davranış) kaldırma kuvveti düşer ve yumuşak temasa ~0.3-
#: 0.5 g eklenir — 1.3-1.5 m/s'lik teması 3.0 g eşiğinin üstüne itebilir
#: (m7-000011: 1.37 m/s temas → HL). Gerçekte spoiler'lar takım yükü
#: algılandıktan kısa süre sonra açılır; burada temas + 0.4 sn.

TD_DEROT_DELAY_S: float = 0.8
#: Temas sonrası derotasyon gecikmesi (sn): bu süreye kadar pitch hedefi
#: temas anındaki ``theta_sp`` değerine KİLİTLENİR — flare/temas geçişinde
#: hdot geri beslemesi komuta karışamaz (sekme döngüsünün yakıtı budur).
#: Süre dolunca hedef 0'a süreklenir (nose-wheel inişi).

FLARE_SLEW: float = 0.0025
#: Flare pull-up slew sınırı (rad/adım ≈ 0.30 rad/s): dalıştan burun
#: yukarıya 0.22 rad'lik geçiş ~0.75 sn'de tamamlanır — temas anından
#: önce flare oturur (taban 0.0005 rad/adım bu geçiş için yavaştır).

FLARE_KP: float = 4.5
#: Flare penceresi pitch kazancı: baz yasa kp=2.2, flare'te hedef-gerçek
#: droop'u ~1.9°'de kalıcılaşır (dönüş 0.2°/s); motor arızalı süratli
#: yaklaşma (212 kt) hedefi yakalayamayıp 1.6+ m/s batışla temasa girer.
#: Temas nz tepesi batış ve yaklaşma durumuyla güçlü ölçeklenir (kalibrasyon:
#: 0.62-0.67 m/s → 1.57-1.61 g; 1.02-1.28 → 1.68-2.35; 1.63 (seviye
#: temas) → 5.09; 2.4-3.2 (dalış) → 3.8-6.5; vc ~206-227 kt bandı).
#: Sıkı takip batışı erken keser ve temas anında burun-yukarı dönüş
#: momentumu bırakır. Yalnızca flare_active (ilk temastan önce) adımlarında
#: geçerlidir; temasta/derotasyonda ve diğer fazlarda baz kazanç.

TD_SLEW: float = 0.0006
#: Temas sonrası derotasyon slew sınırı (rad/adım ≈ 0.072 rad/s): nose
#: wheel'e yumuşak iniş; temas anındaki sivri pitch komutu darbesi yok.

ENGINE_SPOOL_TAU_S: float = 1.8
#: Motor spool-down zaman sabiti (sn, birinci derece sönüm): kalıntıya
#: ulaşmanın ~%86'sı 3 sn'de, ~%96'sı 6 sn'de tamamlanır → "3-6 sn'de
#: decay". Gerekçe: F100 sınıfı turbofan spool-down literatürü — tam
#: güçten rölanti/windmill'e dönüş tipik 3-6 sn sürer; ani %0 kesme
#: fiziksel değildir (rotor ataleti). Restart modellenmez.

ENGINE_FAILURE_DEFAULT_SCOPE: str = "single"
#: W12 D1 çok motorlu ``engine`` arızası varsayılan kapsamı: TEK motor kaybı —
#: yalnız ``engine[0]`` spool-down ile kalıntıya (``max(0.05, 1 - severity)``)
#: söner, diğer motor(lar) komut edilen gazda kalır (asimetrik itki). Tek
#: motorlu uçakta (``engine_count == 1``) davranış eski toplam kayıpla
#: birebirdir (tek motor = toplam itki).
ENGINE_FAILURE_ALL_SCOPE: str = "all"
#: Eski "toplam itki kaybı" davranışı: tüm motorlar aynı spool-down ile söner.
#: Senaryo ``failure`` sözlüğünde opsiyonel ``engine_scope`` (ya da ``scope``)
#: alanı ``"all"`` verilerek seçilir; alan şema sözleşmesine henüz eklenmedi
#: (A5 şema notu — ``flight.py`` yalnız ``failure.get`` ile opsiyonel okur).
ENGINE_THROTTLE_FANOUT_GAIN: float = 2.0
#: Stok f16 FCS ``fcs/throttle1`` pure_gain kazancı (2 = 1 / THR_MIL): skaler
#: ``fcs/throttle-cmd-norm`` yalnız engine[0] konumunu 2×komut ile sürer.
#: ``engine_count > 1`` iken ``fcs/throttle-cmd-norm[i]`` (i ≥ 1) girişi
#: motor konumunu 1:1 sürdüğünden aynı fiziksel gaz için ``2 × komut``
#: (üst sınır 2.0) yazılır; üretilmiş (v2) FCS tüm motorları skalardan
#: sürdüğünde ek ``[i]`` yazımı FCS çıkışıyla ezilir (zararsız).

CG_SHIFT_TAU_S: float = 1.5
#: ``cg_shift`` rampa zaman sabiti (sn): ani sıçrama yerine yük/kütle
#: kaymasının üstel yayılması (darbeler arası sıralı kaymanın KABA modeli;
#: rüzgâr-darbeye senkron adımlama Faz 4'te rafine).

FLAP_GEAR_DELAY_MIN_SEV: float = 0.3
#: ``flap_gear`` etkilenme alt sınırı (davranış korunur: ≤ 0.3 normal).

FLAP_GEAR_JAM_SEV: float = 0.5
#: Tam mekanik kilitlenme eşiği: kol arıza anındaki konumda donar.

FLAP_GEAR_DELAY_MIN_S: float = 2.0
FLAP_GEAR_DELAY_MAX_S: float = 4.0
#: Gecikmeli takım uzaması rampa aralığı (sn): severity 0.3→2.0 sn,
#: 0.5→4.0 sn doğrusal (plan kararı: "gear uzama gecikmesi 2-4 sn rampa").
DECISION_HZ: float = 100.0
TELEMETRY_HZ: int = 100
TD_WINDOW_S: float = 0.2
#: Batış tanım penceresi: temas anı batışı, temas etmeden hemen önceki bu
#: kadarlık sürenin ORTALAMA dikey hızıdır (m/s, aşağı pozitif) — tek-örnek
#: gürültü kırılganlığı olmasın (flight_summary şeması: "yaklaşma/iniş
#: anındaki maksimum alçalma hızı").
TD_WIN_SAMPLES: int = round(TD_WINDOW_S / DT)
#: Penceredeki fizik adımı sayısı (120 Hz × 0,2 sn = 24 örnek ≈ 0,19 sn).

TD_TOUCHDOWN_AGL_FT: float = 5.6
#: Temas bant eşiği (ft AGL): takım statik yüksekliğinin (5.64-5.65 ft) altı
#: gerçek sıkışmadır. Eski tek-eşik kuralının eşiği aynen korunur (W3-C
#: flare bloğu ve m42/m43 bayt-uyumu); ``_BaselineAutopilot.step``'teki
#: ``on_ground = agl < 5.6`` kontrolü kontrol-yüzeyi kararıdır ve aynı
#: sayıyı birebir taşımaya devam eder.

TD_WOW_PROPERTY: str = "gear/wow"
#: JSBSim yer-teması (weight-on-wheels) özelliği: en az bir iniş takımı
#: tekerleği yere değiyorsa 1.0, havadaysa 0.0 (f16'nın 3 BOGEY takımı +
#: yapısal kontaklar için JSBSim FGGroundReactions'ın ürettiği tek özet
#: bayrak; tüm modellerde/varyantlarda aynı adla vardır). W12.1 kullanıcı
#: bulgusu: aday uçakta oturma AGL'si (kütle/CG/takım geometrisi) 5.7-5.9 ft
#: olabildiği için tekerlekler fiziksel yerdeyken (m44-000015: 790 sn kesimine
#: kadar ~25 sn AGL<6 ft'te yerde) AGL eşiği (5.6 ft) hiç kesilmiyor ve
#: ``touched`` False kalıyordu; gerçek temas artık bu bayrakla da algılanır
#: (AGL tabanlı ``_touchdown_step`` OR'lanır).

TD_WOW_THRESHOLD: float = 0.5
#: ``gear/wow`` bayrağının "yerde" sayılma eşiği (0/1 arası sürekli okuma
#: gürültüsüne karşı yarı yol).

TD_FLOAT_BAND_TOP_FT: float = 5.70
#: Kilitlenme koruma bandının üst sınırı (ft AGL): takım statik yüksekliği
#: (5.64-5.65) + ±0.05 ft ölçüm toleransı. Bu bandın ALTINDA ve banta
#: YAKLAŞAN (aşağıdaki pencere) adımlar temas sayılır; bandın üstündeki
#: uçuş temas değildir.

TD_CREEP_MIN_FT_S: float = 0.02
TD_CREEP_MAX_FT_S: float = 0.12
#: Kilitlenme (sink≈0) koruma penceresi (ft/s): adımın banda kapanma hızı
#: bu aralıktaysa adım temas sayılır — plan §2a "banta ~0,1 ft/s inen adım
#: da temas sayılır". Üst sınır ~0.12: gerçek bir temasın son adımları
#: ≥0.3 m/s (~1 ft/s) iner ve klasik bant eşiğini zaten keser; alt sınır
#: 0.02: m44-000001/2 real-mode süzülmesi takım yüksekliğinde ~0.01 ft/s
#: ile ASILI kalır (kontrol edilebilir iniş değil, sonsuz float) — bu
#: yüzey KASITLI olarak temas sayılmaz ve ``no_touchdown_float`` reason'ı
#: üretir (kalıntının A5 hız yasasıyla çözülmesi planın kaldıracıdır).

TD_STEP_CAP_FT: float = 0.5
#: (b) koşulunun makul-adım üst sınırı (ft/adım ≈ 60 ft/s dikey): temas
#: adımındaki |ΔAGL| bunu aşamaz — çözücü gliçinin tek adımda sıçraması
#: temas ÜRETMEZ (sahte temas koruması). Fiziksel dalış zirvesi ~41 ft/s
#: (0.34 ft/adım) bandın içindedir.

SHEAR_ENERGY_VC_KT: float = 600.0
#: Shear-enerji yönetimsizliği eşiği (kt, ``shear_energy_unmanaged``):
#: ALCALMA'dan itibaren hız vektörü bu bandı aşarsa dalış enerjisi
#: yönetilememiştir (plan §2a Değişiklik 3: "600+ kt dive"). Sadece izleme
#: değil, ``failure``/``partial_success`` reason'ına dönüşen eşiktir.

DRIVABLE_FCS_CHANNELS: tuple[str, ...] = tuple(
    channel.name for channel in F16_CHANNEL_MAP if channel.drivable
)
#: Yalnızca sürülebilir fcs kanalları (A5 haritası); komut yazımı buna kilitli.

NOISE_SCALE_BARO_FT: float = 15.0
#: Baro irtifa gürültü ölçeği (ft, sigma = ölçek × severity) — derinleştirme.

NOISE_SCALE_AIRSPEED_KT: float = 2.0
#: Hız (pitot-statik) gürültü ölçeği (kt, sigma = ölçek × severity).

NOISE_SCALE_GYRO_RPS: float = 0.01
#: Jiroskop p/r gürültü ölçeği (rad/s, sigma = ölçek × severity); q ile aynı.

_DRIVABLE_SET: frozenset[str] = frozenset(DRIVABLE_FCS_CHANNELS)

_ONSET_PHASE_INDEX: dict[str, int] = {
    "takeoff": 0,
    "climb": 1,
    "cruise": 2,
    # scenario.schema.json 1.1.0: "descent" meşru enum değeridir ve kod
    # görevindeki ALCALMA fazına (FULL_MISSION[3], 22.000→8.000 ft kontrollü
    # alçalma) SALT-OKUMA bağlanır — faz tanımları değiştirilmez, yalnızca
    # indeks okunur. Alan yokken (v1.0.0) alçalma "cruise"a yaklaşık
    # eşleniyordu (scenarios/mission.py PHASE_NAME_TO_ONSET_PHASE); şema
    # engeli kalktığı için koşumcu artık descent'i gerçek faz olarak enjekte
    # eder: failure_phase=3 → arıza etkileri ALCALMA'dan itibaren uygulanır.
    "descent": 3,
    # "approach"/"landing" değerleri 5-fazlı eski görev indeksleridir
    # (ALCALMA eklenmeden önce 0-4 dizilimi) ve v1.0.0 senaryolarının
    # arıza zamanlamasıyla BAYT-UYUMLU kalmak için DONMUŞTUR: yaklaşma
    # başlangıçlı arıza etkileri ALCALMA'dan (3), iniş başlangıçlılar
    # YAKLASMA'dan (4) itibaren uygulanmaya devam eder. Değişiklik yeni
    # enum değeri ("descent") ile sınırlıdır.
    "approach": 3,
    "landing": 4,
}

LEGACY_AUTOPILOT_DEF: dict[str, Any] = {
    "name": "gen0-baseline",
    "generation": 0,
    "family": "px4_param",
    "source": "twin",
    # W10: TEK KAYNAK — px4_twin.controller.DEFAULT_GAINS (25 çekirdek kazanç +
    # 4 opsiyonel flare anahtarı). Önceden yalnız 3 anahtar taşınıyor, 22'si
    # twin içinde DEFAULT_GAINS fallback'inden geliyordu (tutarsızlık:
    # fw_throttle_kp 0.4 vs 0.001, steer_kp 0.2 vs 3.2). Gerekçeli seçim:
    # DEFAULT_GAINS DEĞERLERİ korunur (steer_kp 3.2, fw_throttle_kp 0.001) —
    # bunlar W7/W9 twin kalibrasyonu ve px4_twin.verification sentetik bitki
    # eşiklerinin (F-steer, K-kazanc) dayandığı değerlerdir; etki 6 temsili
    # real uçuşta ölçüldü (tümü full_success, max G farkı ≤0.06 g, temas
    # ±0.15 s — bkz. W10-CORE raporu). Böylece twin'in tek varsayılan seti
    # tüm 25 anahtarla basılan Gen-0 tanımında da geçerlidir.
    "gains": dict(DEFAULT_GAINS),
    "structure": {
        "blocks": ["position_ctrl", "attitude_ctrl", "rate_ctrl", "mixer"],
    },
}
#: W12.7'ye kadarki Gen-0 otopilotu (yalnız çekirdek kazanımlar). Kıyas ve eski
#: davranış pinleri için durur; taban uçakta 100 yeni senaryoda 87/100.

DEFAULT_AUTOPILOT_DEF: dict[str, Any] = {
    **LEGACY_AUTOPILOT_DEF,
    # W12.8: varsayılan = W12.7 sentezinin taban gövdedeki sonucu (KAPI 1 40/40,
    # 100 yeni senaryoda 100/100). Değerler sentez başlangıcıyla aynıdır
    # (px4_twin.synthesis._GAIN_START / _EG_START / _EG_FIXED_START ve
    # _ROBUST_LOOP_ID; eşitlik testle korunur). Tırmanış yasası (climb_*)
    # burada KAPALIDIR: onu her nesilde otopilot sentezi arar.
    "gains": {
        **DEFAULT_GAINS,
        "fw_throttle_kp": 0.0015,
        "fw_throttle_ki": 0.0001,
        "fw_pitch_rate_ki": 0.06,
        "fw_flare_hddot_kp": 0.0012,
    },
    "flare_authority": "twin",
    "energy_guidance": {
        "mode": "w12",
        "p3_theta_min_rad": -0.20,
        "p4_margin_lo_kt": 15.0,
        "p4_margin_hi_kt": 15.0,
        "sb_off_kt": 200.0,
        "low_speed_thr_kp": 0.0,
        "xtk_bank_limit_rad": 0.40,
        "gear_up_flare_td_sink_fps": 1.5,
        "flare_thr_sink_kp": 0.075,
        # W12.9 motor arızası palyesi (yalnız arızada etkin).
        "eo_flare_sink_fps": 8.0,
        "eo_flare_sched_agl_ft": 70.0,
        "eo_flare_sched_agl_lo_ft": 15.0,
    },
    "loop_structure": {
        "pitch_vertical": "direct",
        "pitch_rate": "pi",
        "flare": "sink_pi_hddot",
        "speed": "pi",
        "low_alt_guard": False,
    },
}
#: Varsayılan otopilot tanımı (autopilot_def sözleşmesi v1.0.0 + ek bloklar).
#: ``validate_mapping(F16_CHANNEL_MAP, DEFAULT_AUTOPILOT_DEF)`` boş liste
#: döndürür: 6 sürülebilir kanalın tümü kapsam içindedir.

_validate_issues = validate_mapping(F16_CHANNEL_MAP, DEFAULT_AUTOPILOT_DEF)
if _validate_issues:  # pragma: no cover — sabit tanım; bozulursa importta patla
    raise ValueError(f"DEFAULT_AUTOPILOT_DEF kanal kapsamı eksik: {_validate_issues}")
del _validate_issues

# ---------------------------------------------------------------------------
# Tanım-bazlı JSBSim varyantı (B1): export + önbellek
# ---------------------------------------------------------------------------

VARIANT_CACHE_ENV: str = "EVO_VARIANT_CACHE"
#: Varyant önbellek kökünü ezen ortam değişkeni; boşsa
#: ``<repo>/artifacts/w6_variants`` (artifacts/* gitignored).

VARIANT_CACHE_SCHEMA: int = 1
#: Önbellek anahtarı şema sürümü: export biçimi/seçenekleri değişince artır
#: (export kodu imzası ayrıca anahtara girer — B5 xml_export'unu değiştirince
#: eski önbellek kendiliğinden geçersizleşir).

_VARIANT_AERO_SCALING: bool = True
#: Tanım-bazlı varyantta VLM aero ölçekleme daima açık (W8 kök neden 3).


def variant_cache_root() -> Path:
    """Varyant önbellek kökü: ``EVO_VARIANT_CACHE`` ya da ``artifacts/w6_variants``.

    Ortam değişkeni doluysa (göreli de olsa) o dizin kullanılır; yoksa depo
    kökü altındaki gitignored ``artifacts/w6_variants`` dizini döner.
    """
    override = os.environ.get(VARIANT_CACHE_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[1] / "artifacts" / "w6_variants"


def _exporter_signature() -> str:
    """``airframe/xml_export.py`` içerik imzası (export kodu değişince önbellek tazelenir)."""
    from airframe import xml_export  # tembel: stok yolunda airframe importu yok

    return hashlib.sha256(Path(xml_export.__file__).read_bytes()).hexdigest()


def _generated_exporter_signature() -> str:
    """W11 generated export hattı (``aircraft_xml`` + ``xml_export`` + aero/kütle) imzası.

    Yalnız ``export_kind="generated"`` anahtarlarında kullanılır; modüller
    import edilmeden dosya içerikleri sha256'ya beslenir (tembel import
    ağırlığı yok). Eksik modül olursa atlanır; bu durumda yine de
    ``aircraft_xml`` + ``xml_export`` imzası anahtarı tazeler.
    """
    from airframe import aircraft_xml, xml_export

    airframe_dir = Path(__file__).resolve().parents[1] / "airframe"
    paths = [
        Path(xml_export.__file__),
        Path(aircraft_xml.__file__),
    ]
    for name in ("aero_model.py", "mass_budget.py", "fcs_mixer.py", "definition.py"):
        candidate = airframe_dir / name
        if candidate.is_file():
            paths.append(candidate)
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def variant_cache_key(
    aircraft_def: dict[str, Any],
    *,
    engine_patch: bool = True,
    export_kind: str = "legacy",
) -> str:
    """``aircraft_def`` için kanonik sha256 önbellek anahtarı üretir.

    Anahtar bileşenleri (``export_kind="legacy"``, varsayılan — eski davranış
    bayt-eşit): şema sürümü, TAM ``aircraft_def`` sözlüğü (kanonik JSON:
    anahtar sıralı, sık, UTF-8 — sözleşme dışı ama ``from_dict``'in okuduğu
    ``engine.spool_tau_s``/``engine.sfc_scale`` alanları dâhil), etkin export
    seçenekleri (``aero_scaling=True``, ``engine_patch``) ve
    ``airframe/xml_export.py`` dosya imzası. Aynı tanım + aynı export kodu →
    her zaman aynı anahtar; farklı tanım → farklı anahtar.

    ``export_kind="generated"`` (W11: ``topology`` bloklu v2 tanımlar,
    ``aircraft_xml.export_jsbsim_aircraft``) ise kanonik payload'a
    ``"export_kind": "generated"`` + ``"generated_export_schema": 1`` eklenir
    ve imza generated export hattının (``aircraft_xml`` + ``aero_model`` +
    ``mass_budget`` + ``xml_export``) içerik özetidir; böylece legacy
    anahtarlarla çakışmaz.

    Raises:
        ValueError: ``aircraft_def`` boş olmayan sözlük değilse, JSON'a
            çevrilemiyorsa ya da ``export_kind`` bilinmiyorsa (Türkçe mesaj).
    """
    if not isinstance(aircraft_def, dict) or not aircraft_def:
        raise ValueError("aircraft_def boş olmayan bir sözlük olmalı")
    if export_kind not in ("legacy", "generated"):
        raise ValueError(
            f"export_kind 'legacy' ya da 'generated' olmalı: {export_kind!r}"
        )
    if export_kind == "generated":
        payload: dict[str, Any] = {
            "cache_schema": VARIANT_CACHE_SCHEMA,
            "export_kind": "generated",
            "generated_export_schema": 1,
            "export": {
                "aero_scaling": _VARIANT_AERO_SCALING,
                "engine_patch": False,
            },
            "exporter_sha256": _generated_exporter_signature(),
            "aircraft_def": aircraft_def,
        }
    else:
        payload = {
            "cache_schema": VARIANT_CACHE_SCHEMA,
            "export": {
                "aero_scaling": _VARIANT_AERO_SCALING,
                "engine_patch": bool(engine_patch),
            },
            "exporter_sha256": _exporter_signature(),
            "aircraft_def": aircraft_def,
        }
    try:
        canonical = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"aircraft_def kanonik JSON'a çevrilemedi (önbellek anahtarı): {exc}"
        ) from exc
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _engine_patch_blocker(definition: Any) -> str | None:
    """Motor yaması bu tanımla uygulanabilir mi? Uygulanamazsa Türkçe neden döner.

    ``airframe/xml_export.py::export_f16_variant(engine_patch=True)`` motor
    kollarını evrim bantlarına karşı doğrular ve bant dışında ``ValueError``
    fırlatır. İtki bandı **toplam itkiye** göredir:
    ``scale = total_thrust_scale(engine.count, engine.max_thrust_n) =
    count × max_thrust_n / 129000 N``; bant ``ENGINE_THRUST_SCALE_BAND``
    (0.30–1.60; W12.1) bu toplam orana uygulanır — toplam itki 38.700–206.400
    N aralığına karşılık gelir. Sözleşme örneği ve W12.6 güncel varsayılan
    ``AircraftDefinition.example()`` = ``default_aircraft_definition()``
    (2 motor × 76000 N = 152000 N) toplam ölçek 1.178294 ile bant İÇİNDEDİR
    (motor yaması uygulanır; motor başına yazılan ölçek ``thrust_scale / count =
    76000 / 129000 = 0.589147``'dir). W12.1 döneminin tek motorlu tanımları
    1 × 76000 N (toplam ölçek 0.589147) ve 1 × 129000 N (1.0) da bant İÇİNDE
    kalır (W10/W11 export'u bunu böyle yazar; tarihsel). Bant
    dışı örnek tek motor 20000 N → toplam ölçek 0.155039'dur; bu tanımda yalnız
    motor dosyası yaması atlanır — varyant YİNE tanım-bazlı üretilir
    (geometri/kütle/CG/gear/aero ölçekleme) ve atlama nedeni varyant
    bilgisine/manifeste açıkça yazılır; stok f16'ya dönüş yoktur. turbofan-only,
    ``spool_tau_s`` (1.6-2.6 sn) ve ``sfc_scale`` (0.7-1.4) kontrolleri aynen
    kalır. Bant sabitleri xml_export'un GENEL sabitlerinden okunur (kopya tanım
    yok).
    """
    from airframe import xml_export
    from airframe.conversion import F16_GEN0_SOURCE

    engine = definition.engine
    if engine.type != "turbofan":
        return (
            f"engine_patch yalnız turbofan destekler: engine.type={engine.type!r}"
        )
    anchor = float(F16_GEN0_SOURCE["engine"]["max_thrust_n"])
    scale = xml_export.total_thrust_scale(int(engine.count), float(engine.max_thrust_n))
    low, high = xml_export.ENGINE_THRUST_SCALE_BAND
    if not (low - 1e-12 <= scale <= high + 1e-12):
        total_n = float(engine.count) * float(engine.max_thrust_n)
        return (
            f"thrust_scale bant dışı: {scale:.6g} (toplam={engine.count}×"
            f"{engine.max_thrust_n} N = {total_n:g} N; bant [{low}, {high}], "
            f"Gen 0 ankajı {anchor:g} N; motor başına dosya ölçeği "
            f"{scale / float(engine.count):.6g})"
        )
    if engine.spool_tau_s is not None:
        t_low, t_high = xml_export.ENGINE_SPOOL_TAU_BAND_S
        if not (t_low <= float(engine.spool_tau_s) <= t_high):
            return (
                f"engine.spool_tau_s bant dışı: {engine.spool_tau_s} sn "
                f"(bant [{t_low}, {t_high}])"
            )
    if engine.sfc_scale is not None:
        s_low, s_high = xml_export.ENGINE_SFC_SCALE_BAND
        if not (s_low <= float(engine.sfc_scale) <= s_high):
            return (
                f"engine.sfc_scale bant dışı: {engine.sfc_scale} "
                f"(bant [{s_low}, {s_high}])"
            )
    return None


def _variant_cache_complete(cache_dir: Path, model: str) -> bool:
    """Önbellek dizini yayınlanmış ve eksiksiz mi (model + reset + manifest)?"""
    return (
        cache_dir.is_dir()
        and (cache_dir / f"{model}.xml").is_file()
        and (cache_dir / f"reset_{model}.xml").is_file()
        and (cache_dir / "manifest.json").is_file()
    )


def _variant_entry(
    cache_dir: Path,
    key: str,
    aircraft_id: str,
    model: str,
    *,
    from_cache: bool,
    export_s: float,
    manifest: dict[str, Any] | None,
) -> dict[str, Any]:
    """Varyant yükleme tarifi + kanıt bilgisini tek sözlükte toplar."""
    return {
        "aircraft_id": aircraft_id,
        "model": model,
        "out_dir": str(cache_dir.resolve()),
        "aircraft_xml": str((cache_dir / f"{model}.xml").resolve()),
        "reset_xml": str((cache_dir / f"reset_{model}.xml").resolve()),
        "reset_ic": f"reset_{model}",
        "cache_key": key,
        "from_cache": bool(from_cache),
        "export_s": round(float(export_s), 3),
        "manifest": manifest,
    }


def _variant_from_cache(
    cache_dir: Path, key: str, aircraft_id: str, model: str
) -> dict[str, Any] | None:
    """Geçerli önbellek girdisini okur; dizin yok/eksik/bozuksa ``None``."""
    if not _variant_cache_complete(cache_dir, model):
        return None
    try:
        manifest = json.loads(
            (cache_dir / "manifest.json").read_text(encoding="utf-8")
        )
        if not isinstance(manifest, dict):
            return None
    except (OSError, ValueError):
        return None
    return _variant_entry(
        cache_dir, key, aircraft_id, model, from_cache=True, export_s=0.0,
        manifest=manifest,
    )


def _publish_variant_dir(tmp_dir: Path, cache_dir: Path, model: str) -> bool:
    """``tmp_dir``'i atomik rename ile ``cache_dir``'e yayınlar.

    Aynı anda iki süreç aynı tanımı export ederse rename'i yalnız biri
    kazanır (Windows'ta hedef varken ``os.rename`` hata verir; POSIX'te boş
    olmayan hedef dizin üzerine yazmaz). Kaybeden, hedef geçerliyse kendi tmp
    dizinini siler ve ``False`` döner (hazır dizin kullanılır). Hedef eksik/
    bozuksa temizlenip bir kez daha denenir.

    Returns:
        ``True`` → bu çağrı yayınladı; ``False`` → başka süreç yayınladı.

    Raises:
        RuntimeError: Dizin hiçbir denemede yayınlanamadıysa (Türkçe mesaj).
    """
    for _attempt in range(2):
        try:
            os.rename(tmp_dir, cache_dir)
            return True
        except OSError:
            if _variant_cache_complete(cache_dir, model):
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return False
            if cache_dir.exists():
                shutil.rmtree(cache_dir, ignore_errors=True)
    if _variant_cache_complete(cache_dir, model):
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return False
    raise RuntimeError(
        f"varyant önbellek dizini yayınlanamadı: {cache_dir}"
    )


def _generated_engine_patch_meta(
    report: dict[str, Any] | None,
) -> tuple[bool, bool, str | None]:
    """Generated export raporundan ``(requested, applied, skip_reason)`` türetir.

    A3 ``aircraft_xml.export_jsbsim_aircraft`` raporu ``engine_patch`` bloğu
    taşır: ``applied`` (bool), ``skip_reason`` (str | None). Blok yoksa eski
    davranış korunur: ``(False, False, None)``. ``requested`` = blok var ve
    ``applied`` ya da ``skip_reason`` dolu. Dikkat: A3 atlanan yamada
    ``requested`` anahtarına spool/sfc istek sözlüğünü yazar (bool bayrak
    değildir); bu yüzden bool kapı için kullanılmaz.
    """
    block = report.get("engine_patch") if isinstance(report, dict) else None
    if not isinstance(block, dict):
        return False, False, None
    applied = bool(block.get("applied", False))
    raw_skip = block.get("skip_reason")
    skip_reason = raw_skip if isinstance(raw_skip, str) and raw_skip else None
    requested = bool(applied or skip_reason is not None)
    return requested, applied, skip_reason


def _attach_generated_engine_patch_entry(
    entry: dict[str, Any], report: dict[str, Any] | None
) -> None:
    """Entry'ye legacy ile tutarlı ``engine_patch`` alanlarını ekler (generated).

    Legacy davranışı: yama uygulanamadıysa ``entry["engine_patch"] = False`` +
    ``entry["engine_patch_skip_reason"] = skip_reason``; uygulandıysa alan
    eklenmez (kanıt ``entry["manifest"]["engine_patch"]`` içindedir). Rapor
    ``engine_patch`` bloğu taşımıyorsa hiçbir alan eklenmez (eski davranış).
    """
    block = report.get("engine_patch") if isinstance(report, dict) else None
    if not isinstance(block, dict):
        return
    if bool(block.get("applied", False)):
        return
    raw_skip = block.get("skip_reason")
    skip_reason = raw_skip if isinstance(raw_skip, str) and raw_skip else None
    entry["engine_patch"] = False
    entry["engine_patch_skip_reason"] = skip_reason


def _prepare_generated_aircraft_variant(
    definition: Any,
    aircraft_def: dict[str, Any],
    model: str,
    xml_export: Any,
) -> dict[str, Any]:
    """W11: ``topology`` bloklu v2 tanım için üretilmiş JSBSim varyantı (önbellekli).

    Akış: ``variant_cache_key(..., export_kind="generated")`` → önbellek
    isabeti (manifest + model + reset hazırsa export YOK) → ıskada geçici
    dizine ``aircraft_xml.export_jsbsim_aircraft`` (stok şablondan bağımsız
    tam ``fdm_config``; motor dosyası itki yaması A3 tarafından uygulanır ya
    da bant dışıysa açık ``skip_reason`` ile atlanır) + ``verify_variant``
    self-check → raporun ``out_dir``/``paths`` alanları yayınlanacak
    ``cache_dir``'e göre güncellenir, ``variant_cache`` bloğu
    (``export_kind="generated"``; ``engine_patch_requested/applied/
    skip_reason`` değerleri raporun ``engine_patch`` bloğundan doldurulur) ve
    ``manifest.json`` yazılır → atomik rename ile yayın.

    Entry ``engine_patch`` alanları legacy ile tutarlıdır: yama atlandıysa
    (``applied=False``) ``entry["engine_patch"]=False`` +
    ``entry["engine_patch_skip_reason"]=skip_reason``; uygulandıysa alan
    eklenmez (kanıt ``manifest["engine_patch"]``). Önbellek isabetinde de
    aynı alanlar manifestten türetilir/taşınır.

    Returns:
        ``prepare_aircraft_variant`` sözleşmesi + ``variant_cache`` bloğu ve
        ``race_lost`` (bu çağrı yayın yarışını kaybettiyse ``True``).
    """
    key = variant_cache_key(
        aircraft_def, engine_patch=False, export_kind="generated"
    )
    root = variant_cache_root()
    cache_dir = root / key
    cached = _variant_from_cache(cache_dir, key, definition.aircraft_id, model)
    if cached is not None:
        cached["empty_mass_kg"] = float(definition.mass.empty_kg)
        manifest = cached.get("manifest")
        if isinstance(manifest, dict) and isinstance(
            manifest.get("variant_cache"), dict
        ):
            vc_block = dict(manifest["variant_cache"])
            if isinstance(manifest.get("engine_patch"), dict):
                requested, applied, skip_reason = _generated_engine_patch_meta(
                    manifest
                )
                vc_block.update(
                    {
                        "engine_patch_requested": requested,
                        "engine_patch_applied": applied,
                        "engine_patch_skip_reason": skip_reason,
                    }
                )
                manifest["variant_cache"] = dict(vc_block)
            cached["variant_cache"] = vc_block
        _attach_generated_engine_patch_entry(cached, manifest)
        cached["race_lost"] = False
        return cached

    started = time.perf_counter()
    try:
        root.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix=f".tmp-{key[:12]}-", dir=str(root)))
    except OSError as exc:
        raise RuntimeError(
            f"varyant önbellek dizini oluşturulamadı ({root}): {exc}"
        ) from exc
    try:
        try:
            from airframe import aircraft_xml  # tembel: generated export hattı

            report = aircraft_xml.export_jsbsim_aircraft(
                definition, tmp_dir, reset_name=model
            )
            xml_export.verify_variant(report)
        except Exception as exc:  # açık Türkçe RuntimeError'a sarılır
            raise RuntimeError(
                f"aircraft_def '{definition.aircraft_id}' için JSBSim varyantı "
                f"üretilemedi: {type(exc).__name__}: {exc}"
            ) from exc
        if not isinstance(report, dict):  # pragma: no cover — sözleşme dışı export
            raise RuntimeError(  # noqa: TRY004 — sözleşme: dış hata RuntimeError
                f"aircraft_def '{definition.aircraft_id}' generated export raporu "
                f"sözlük değil: {type(report).__name__}"
            )
        # manifest'i yayınlanacak son dizine göre düzelt (tmp yolu sızmasın)
        report["out_dir"] = str(cache_dir.resolve())
        report["paths"] = {
            "aircraft": str((cache_dir / f"{model}.xml").resolve()),
            "reset": str((cache_dir / f"reset_{model}.xml").resolve()),
        }
        report["genome_version"] = 2
        patch_requested, patch_applied, patch_skip_reason = (
            _generated_engine_patch_meta(report)
        )
        variant_cache_block: dict[str, Any] = {
            "key": key,
            "schema": VARIANT_CACHE_SCHEMA,
            "aircraft_def_hash": key,
            "export_kind": "generated",
            "engine_patch_requested": patch_requested,
            "engine_patch_applied": patch_applied,
            "engine_patch_skip_reason": patch_skip_reason,
            "genome_version": 2,
        }
        report["variant_cache"] = variant_cache_block
        try:
            (tmp_dir / "manifest.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        except OSError as exc:
            raise RuntimeError(
                f"varyant manifesti yazılamadı ({tmp_dir}): {exc}"
            ) from exc
        published = _publish_variant_dir(tmp_dir, cache_dir, model)
    finally:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
    elapsed = time.perf_counter() - started
    entry = _variant_from_cache(cache_dir, key, definition.aircraft_id, model)
    if entry is None:  # pragma: no cover — yayın sonrası dizin daima geçerli
        raise RuntimeError(
            f"varyant önbellek girdisi yayın sonrası okunamadı: {cache_dir}"
        )
    entry["from_cache"] = False
    entry["export_s"] = round(elapsed, 3)
    entry["race_lost"] = not published
    entry["empty_mass_kg"] = float(definition.mass.empty_kg)
    entry["variant_cache"] = dict(variant_cache_block)
    _attach_generated_engine_patch_entry(entry, report)
    return entry


def prepare_aircraft_variant(aircraft_def: dict[str, Any]) -> dict[str, Any]:
    """``aircraft_def`` için parametrik JSBSim varyantını hazırlar (önbellekli).

    Varyant seçici (W11): ``definition.topology is not None`` ise **üretilmiş
    (generated) yol** — ``aircraft_xml.export_jsbsim_aircraft`` ile stok
    şablondan bağımsız tam ``fdm_config`` (``kind="generated"``,
    ``genome_version=2``, ``variant_cache.export_kind="generated"``); motor
    dosyası itki yaması A3 hattında uygulanır ya da bant dışıysa açık
    ``skip_reason`` ile atlanır ve raporun ``engine_patch`` bloğundan
    ``variant_cache.engine_patch_requested/applied/skip_reason`` ile entry
    ``engine_patch`` alanlarına yansıtılır. ``topology`` yoksa **eski (legacy)
    yol** bayt-eşit kalır: ``export_f16_variant`` (``aero_scaling=True``,
    ``engine_patch``).

    Legacy akış: ``AircraftDefinition.from_dict`` (şema doğrulaması) → motor
    yaması uygulanabilirlik ön kontrolü (bant dışı motor → yama atlanır, neden
    kayda geçer) → önbellek anahtarı → önbellek isabeti (manifest + model +
    reset dosyaları hazırsa export YOK, ``from_cache=True``, ``export_s≈0``)
    → ıskada geçici dizine ``export_f16_variant`` (``aero_scaling=True``,
    ``engine_patch``) + ``verify_variant`` self-check + ``manifest.json`` →
    atomik rename ile yayın (yarışı kaybeden hazır dizini kullanır).

    Stok f16'ya DÜŞÜLMEZ: şema dışı tanım ``ValueError``, export/doğrulama/
    yayın hatası açık Türkçe ``RuntimeError`` fırlatır.

    Returns:
        Yükleme tarifi sözlüğü: ``aircraft_id``, ``model``, ``out_dir``,
        ``aircraft_xml``, ``reset_xml``, ``reset_ic``, ``cache_key``,
        ``from_cache``, ``export_s``, ``manifest`` (export raporu; aero
        ölçekleme/motor yaması kanıtı), ``empty_mass_kg`` (tanımın boş
        kütlesi; JSBSim boş ağırlığıyla çapraz kontrol için) ve motor yaması
        atlandıysa ``engine_patch`` (``False``) + ``engine_patch_skip_reason``.
        Generated yolda ek olarak ``variant_cache`` bloğu ve ``race_lost``.

    Raises:
        ValueError: ``aircraft_def`` sözlük değilse ya da şema dışıysa.
        RuntimeError: Export/doğrulama/önbellek yayını başarısızsa.
    """
    if not isinstance(aircraft_def, dict):
        raise TypeError(
            f"aircraft_def sözlük olmalı: {type(aircraft_def).__name__}"
        )
    from airframe import xml_export  # tembel: stok yolunda airframe importu yok
    from airframe.definition import AircraftDefinition

    try:
        definition = AircraftDefinition.from_dict(aircraft_def)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"aircraft_def şema dışı: {exc}") from exc
    model = xml_export.jsbsim_model_name({"aircraft_id": definition.aircraft_id})
    if definition.topology is not None:
        return _prepare_generated_aircraft_variant(
            definition, aircraft_def, model, xml_export
        )
    skip_reason = _engine_patch_blocker(definition)
    engine_patch = skip_reason is None
    key = variant_cache_key(aircraft_def, engine_patch=engine_patch)
    root = variant_cache_root()
    cache_dir = root / key
    cached = _variant_from_cache(cache_dir, key, definition.aircraft_id, model)
    if cached is not None:
        cached["empty_mass_kg"] = float(definition.mass.empty_kg)
        if skip_reason is not None:
            cached["engine_patch"] = False
            cached["engine_patch_skip_reason"] = skip_reason
        return cached

    started = time.perf_counter()
    try:
        root.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix=f".tmp-{key[:12]}-", dir=str(root)))
    except OSError as exc:
        raise RuntimeError(
            f"varyant önbellek dizini oluşturulamadı ({root}): {exc}"
        ) from exc
    try:
        try:
            report = xml_export.export_f16_variant(
                definition,
                tmp_dir,
                reset_name=model,
                aero_scaling=_VARIANT_AERO_SCALING,
                engine_patch=engine_patch,
            )
            xml_export.verify_variant(report)
        except Exception as exc:  # açık Türkçe RuntimeError'a sarılır
            raise RuntimeError(
                f"aircraft_def '{definition.aircraft_id}' için JSBSim varyantı "
                f"üretilemedi: {type(exc).__name__}: {exc}"
            ) from exc
        if engine_patch and not isinstance(report.get("engine_patch"), dict):
            raise RuntimeError(
                f"aircraft_def '{definition.aircraft_id}' motor yaması istendi "
                "ama export raporunda 'engine_patch' bloğu yok"
            )
        # manifest'i yayınlanacak son dizine göre düzelt (tmp yolu sızmasın)
        report["out_dir"] = str(cache_dir.resolve())
        report["paths"] = {
            "aircraft": str((cache_dir / f"{model}.xml").resolve()),
            "reset": str((cache_dir / f"reset_{model}.xml").resolve()),
        }
        report["variant_cache"] = {
            "key": key,
            "schema": VARIANT_CACHE_SCHEMA,
            "aircraft_def_hash": key,
            "engine_patch_requested": True,
            "engine_patch_applied": engine_patch,
            "engine_patch_skip_reason": skip_reason,
        }
        try:
            (tmp_dir / "manifest.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
            )
        except OSError as exc:
            raise RuntimeError(
                f"varyant manifesti yazılamadı ({tmp_dir}): {exc}"
            ) from exc
        published = _publish_variant_dir(tmp_dir, cache_dir, model)
    finally:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
    elapsed = time.perf_counter() - started
    entry = _variant_from_cache(cache_dir, key, definition.aircraft_id, model)
    if entry is None:  # pragma: no cover — yayın sonrası dizin daima geçerli
        raise RuntimeError(
            f"varyant önbellek girdisi yayın sonrası okunamadı: {cache_dir}"
        )
    entry["from_cache"] = False
    entry["export_s"] = round(elapsed, 3)
    entry["race_lost"] = not published
    entry["empty_mass_kg"] = float(definition.mass.empty_kg)
    if skip_reason is not None:
        entry["engine_patch"] = False
        entry["engine_patch_skip_reason"] = skip_reason
    return entry


def _clamp(v: float, lo: float, hi: float) -> float:
    """``v`` değerini [lo, hi] aralığına çeker (sıcak yolda dallanma)."""
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


# W12 D2 A1 hız (S11): kanal → (lo, hi) önbelleği; _write sıcak yolda
# F16_CHANNEL_MAP/rol sorgusu ve _clamp çağrısı yapmaz (davranış birebir).
_CHANNEL_BOUNDS: dict[str, tuple[float, float]] = {
    channel.name: (
        (0.0, 1.0) if channel.role is FcsRole.THROTTLE else (-1.0, 1.0)
    )
    for channel in F16_CHANNEL_MAP
    if channel.drivable
}
_THROTTLE_CHANNEL: str = "fcs/throttle-cmd-norm"
_ELEVATOR_CHANNEL: str = "fcs/elevator-cmd-norm"


class _StateReader:
    """FDM durum okumasını tek seferde yapan önbellekli okuyucu (S11 hız).

    JSBSim ``FGPropertyNode`` tutamaçları bir kez çözülür; sıcak döngüde
    ``node.get_double_value()`` (``get_property_value``'dan ~10× hızlı)
    kullanılır. Sahte FDM'lerde (``get_property_manager`` yok) eski
    ``get_property_value`` yoluna düşer.
    """

    __slots__ = ("_nodes", "fdm")

    NAMES: tuple[str, ...] = (
        "simulation/sim-time-sec",
        "position/h-sl-ft",
        "position/h-agl-ft",
        "velocities/vt-fps",
        "velocities/vc-kts",
        "velocities/h-dot-fps",
        "attitude/phi-rad",
        "attitude/theta-rad",
        "attitude/psi-rad",
        "velocities/p-rad_sec",
        "velocities/q-rad_sec",
        "velocities/r-rad_sec",
        "accelerations/n-pilot-z-norm",
        "position/lat-gc-deg",
        "position/long-gc-deg",
        "aero/beta-deg",
        "aero/alpha-rad",
        "gear/gear-cmd-norm",
        "gear/gear-pos-norm",
        TD_WOW_PROPERTY,
    )

    def __init__(self, fdm: Any) -> None:
        self.fdm = fdm
        nodes: list[Any] | None = None
        pm_get = getattr(fdm, "get_property_manager", None)
        if callable(pm_get):
            try:
                pm = pm_get()
                if pm is not None:
                    found = [pm.get_node(name, False) for name in self.NAMES]
                    if all(node is not None for node in found):
                        nodes = found
            except Exception:  # noqa: BLE001 — sahte/eksik FDM: eski yola düş
                nodes = None
        self._nodes = nodes

    def read(self) -> list[float]:
        """20 ham durum değerini tek listede döndürür (``NAMES`` sırası)."""
        nodes = self._nodes
        if nodes is not None:
            return [node.get_double_value() for node in nodes]
        getter = self.fdm.get_property_value
        return [float(getter(name)) for name in self.NAMES]


def _state_from_raw(
    raw: list[float], failure: dict[str, Any], rng: random.Random
) -> dict[str, float]:
    """Ham durumdan ``_read_state`` ile birebir aynı (gürültülü) sözlüğü kurar.

    ``_read_state``'in tek okuma başına düşen gürültü çekiliş sırası AYNEN
    korunur (hdot, phi, theta, psi, q, beta, alpha, alt, vc) — böylece
    sensor_noise senaryolarında rastgelelik akışı ve sonuçlar değişmez;
    yalnız FDM özellik okuması adım başına iki yerine bir kez yapılır.
    """
    (
        sim_t,
        alt_sl,
        agl,
        vt,
        vc_kts,
        hdot,
        phi,
        theta,
        psi,
        p,
        q,
        rr,
        nz,
        lat,
        lon,
        beta,
        alpha,
        gear_cmd,
        gear_pos,
        wow,
    ) = raw
    gear_up = 1.0 if (gear_cmd < 0.5 and gear_pos < 0.5) else 0.0
    if failure.get("type") != "sensor_noise":
        # Hızlı yol (gürültü yok): sözlük doğrudan kurulur, gauss çağrılmaz.
        return {
            "t": sim_t,
            "alt": alt_sl,
            "agl": agl,
            "vt": vt,
            "vc": vc_kts * KT2FPS,
            "hdot": hdot,
            "phi": phi,
            "theta": theta,
            "psi": psi,
            "p": p,
            "q": q,
            "r": rr,
            "nz": nz,
            "lat": lat,
            "lon": lon,
            "beta": beta,
            "alpha": alpha,
            "gear_up": gear_up,
            "wow": wow,
        }
    severity = float(failure.get("severity", 0.0))

    def noisy(value: float, scale: float) -> float:
        if scale <= 0.0:
            return value
        return value + rng.gauss(0.0, scale * severity)

    state = {
        "t": sim_t,
        "alt": alt_sl,
        "agl": agl,
        "vt": vt,
        "vc": vc_kts * KT2FPS,
        "hdot": noisy(hdot, 2.0),
        "phi": noisy(phi, 0.01),
        "theta": noisy(theta, 0.01),
        "psi": noisy(psi, 0.008),
        "p": p,
        "q": noisy(q, 0.01),
        "r": rr,
        "nz": nz,
        "lat": lat,
        "lon": lon,
        "beta": noisy(beta, 0.5),
        "alpha": noisy(alpha, 0.008),
        "gear_up": gear_up,
        "wow": wow,
    }
    state["alt"] = noisy(alt_sl, NOISE_SCALE_BARO_FT)
    state["vc"] = noisy(vc_kts, NOISE_SCALE_AIRSPEED_KT) * KT2FPS
    return state


def _wrap_pi(a: float) -> float:
    """Açıyı [-pi, pi] aralığına sarar."""
    while a > math.pi:
        a -= 2.0 * math.pi
    while a < -math.pi:
        a += 2.0 * math.pi
    return a


#: Kalan toplam itki kapasitesi bu oranın altındaysa ikize ``engine_out`` = 1
#: verilir (W12.9 motor arızası palyesi).
ENGINE_OUT_CAPACITY: float = 0.95


def _twin_state(t: float, s: dict[str, float]) -> dict[str, float]:
    """İkiz ``step`` girdisini kurar: zorunlu 10 anahtar (STATE_KEYS sözleşmesi).

    10 pinli anahtarın yanına **opsiyonel** ``cross_m`` (enine-iz hata, m)
    eklenir (A5'in koordinatör aktarımı): ikizin ``fw_roll_xtk_*`` enine-iz
    PD döngüsünü besler (``m42-000001`` motor-arızası asimetrik itkisinin
    ana çaresi). Anahtar yoksa/eski ikizde tanımsızsa ikiz sessizce
    heading-only yola düşer (``px4_twin.verification`` P-savunma vakası) —
    bayt-uyum kırılması değildir; yeni ikizle yeni koşum beklenen davranıştır.

    W7-C1 ikinci opsiyonel anahtar ``gear_up`` (1.0 = takım komutu ve konumu
    yukarı, ``_read_state`` okur; eksikse 0.0): ikiz yalnız faz 5 takım-yukarı
    göbek inişi pitch yasasında (batış ön-yükü + dalış tabanı) kullanır;
    normal inişlerde 0.0'dır ve yasa değişmez.
    """
    return {
        "t": t,
        "alt": s["alt"],
        "agl": s["agl"],
        "vt": s["vt"],
        "vc": s["vc"],
        "hdot": s["hdot"],
        "phi": s["phi"],
        "theta": s["theta"],
        "psi": s["psi"],
        "phase": s["phase"],
        "cross_m": s["cross"],
        "gear_up": s.get("gear_up", 0.0),
    }


def _apply_twin_commands(
    fdm: Any, ap: _BaselineAutopilot, cmds: dict[str, float]
) -> None:
    """İkiz komutlarını sürülebilir kanallara yazar (komut yolunu ezer).

    Her döndürülen kanal ``ap._write(fdm, kanal, değer)`` ile yazılır:
    harita dışı kanal adı ``KeyError`` (Türkçe mesaj), sonlu olmayan değer
    ``ValueError`` (Türkçe mesaj) üretir — sessiz maskeleme yoktur. Motor
    çalıştırma, iniş takımı ve fren gibi ikiz kapsamı dışı ev sahipliği
    işleri taban otopilotun ``step``'inde kalır (önce yazılır, ikiz bunların
    ÜZERİNE yazar).

    W12.6 arıza katmanı: ikiz komutları taban otopilotun yazdığı arızalı
    komutları ezdiği için, ``ap.step``'in bu adım için hesapladığı arıza
    etkileri yazımdan hemen önce ``ap._twin_failure_overlay`` ile ikiz
    komutuna uygulanır — ``engine`` arızasında (tek motor) gaz komutu kalan
    itki tavanı ``thr_limit = THR_MIL × decay`` ile kısılır, ``cg_shift``
    arızasında elevator komutuna taban yoldaki bias terimi eklenir. Arıza
    yokken/etkin değilken overlay değeri birebir değiştirmez; çok motorlu
    gaz komutu zaten ``_write`` fan-out'unda arızalı motorlar için decay
    ile ölçeklendiğinden overlay'e girmez.
    """
    if fdm is not ap._fdm_ref:
        ap._bind_fdm(fdm)
    write_fast = ap._write_fast
    if write_fast is not None:
        # S11 hızlı yol: (düğüm, lo, hi) tablosu doğrudan yazılır (doğrulama
        # aynı: harita dışı kanal KeyError, sonlu olmayan değer ValueError).
        for channel, value in cmds.items():
            entry = write_fast.get(channel)
            if entry is None:
                raise KeyError(
                    f"kanal haritasına göre sürülemez: {channel!r} "
                    f"(sürülebilir: {list(DRIVABLE_FCS_CHANNELS)})"
                )
            value_f = float(value)
            if not math.isfinite(value_f):
                raise ValueError(f"ikiz komutu sonlu değil: {channel!r} → {value!r}")
            node, lo, hi = entry
            if value_f < lo:
                value_f = lo
            elif value_f > hi:
                value_f = hi
            if channel == _THROTTLE_CHANNEL and ap.engine_count > 1:
                # Çok motorlu gaz fan-out'u (skaler + her motor [i]) _write
                # ortak yolundadır (W12 D1) — hızlı yol bunu atlamaz.
                ap._write(fdm, channel, value_f)
                continue
            node.set_double_value(ap._twin_failure_overlay(channel, value_f))
        return
    for channel, value in cmds.items():
        value_f = float(value)
        if not math.isfinite(value_f):
            raise ValueError(f"ikiz komutu sonlu değil: {channel!r} → {value!r}")
        ap._write(fdm, channel, ap._twin_failure_overlay(channel, value_f))


@dataclass(frozen=True, slots=True)
class _PhasePlan:
    """Senaryo ``phases`` alanından türetilen uçuş planı (W10 profil bağlama).

    ``alt_targets``/``spd_targets`` 6 fazlı irtifa (ft) / hız (kt) hedefleri;
    ``phase_start`` 7 elemanlı kümülatif başlangıç zamanları (son eleman görev
    sonu); ``custom_targets`` profilin irtifa/hız hedefleri FULL_MISSION'dan
    farklı mı; ``custom_schedule`` faz süreleri farklı mı. Varsayılan plan
    (``phases`` yok / geçersiz / FULL_MISSION ile aynı) modül sabitleriyle
    bayt-bayt aynıdır.
    """

    alt_targets: tuple[float, ...]
    spd_targets: tuple[float, ...]
    phase_start: tuple[float, ...]
    mission_end_s: float
    custom_targets: bool
    custom_schedule: bool


def _phase_number(value: Any, *, positive: bool) -> float | None:
    """Faz alanı sayısal mı (bool/NaN/inf/aralık dışı → None)?"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    if positive and number <= 0.0:
        return None
    if not positive and number < 0.0:
        return None
    return number


def _scenario_phase_plan(scenario: dict[str, Any]) -> _PhasePlan:
    """``scenario["phases"]`` listesinden faz hedefleri/süreleri türetir (W10).

    Alan yoksa, 6 fazlı değilse, adlar kanonik sırayla uyuşmuyorsa (şema adı
    ``takeoff..landing`` ya da Türkçe karşılıkları) veya irtifa/hız sayısal
    değilse modül sabitlerine (FULL_MISSION) düşülür — eski senaryolar
    bayt-bayt eski davranışla uçar. Süre alanı eksik/bozuksa o fazın varsayılan
    süresi kullanılır. Profilin FULL_MISSION ile aynı olması ``custom_*``
    bayraklarını False bırakır: davranış farkı YOKTUR.
    """
    default = _PhasePlan(
        ALT_TARGETS, SPD_TARGETS, tuple(PHASE_START), MISSION_END_S, False, False
    )
    if not isinstance(scenario, dict):
        return default
    raw = scenario.get("phases")
    if not isinstance(raw, (list, tuple)) or len(raw) != N_PHASES:
        return default
    alts: list[float] = []
    spds: list[float] = []
    durs: list[float] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            return default
        name = item.get("name")
        if name is not None:
            if not isinstance(name, str):
                return default
            normalized = name.strip().lower()
            normalized = _PHASE_NAME_ALIASES.get(normalized, normalized)
            if normalized != _SCHEMA_PHASE_NAMES[index]:
                return default
        alt = _phase_number(item.get("altitude_ft"), positive=False)
        spd = _phase_number(item.get("speed_kt"), positive=True)
        if alt is None or spd is None:
            return default
        alts.append(alt)
        spds.append(spd)
        dur = _phase_number(item.get("duration_s"), positive=True)
        durs.append(_FULL_DURATIONS[index] if dur is None else dur)
    alt_targets = tuple(alts)
    spd_targets = tuple(spds)
    starts: list[float] = []
    acc = 0.0
    for duration in durs:
        starts.append(acc)
        acc += duration
    starts.append(acc)
    custom_targets = any(
        abs(a - b) > 1e-9 for a, b in zip(alt_targets, ALT_TARGETS)
    ) or any(
        abs(a - b) > 1e-9 for a, b in zip(spd_targets, _FULL_SPD_TARGETS)
    )
    custom_schedule = any(
        abs(a - b) > 1e-9 for a, b in zip(durs, _FULL_DURATIONS)
    )
    return _PhasePlan(
        alt_targets, spd_targets, tuple(starts), acc, custom_targets, custom_schedule
    )


def _setpoint_axis(values: Any, default: tuple[float, ...]) -> tuple[float, ...]:
    """Opsiyonel faz hedef dizisini savunmacı okur; geçersizse varsayılanı döner."""
    if not isinstance(values, (list, tuple)) or len(values) != len(default):
        return default
    out: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        number = float(value)
        if not math.isfinite(number):
            return default
        out.append(number)
    return tuple(out)


def _engine_failure_scope(failure: Any) -> str:
    """``engine`` arızasının kapsamını okur: ``"single"`` (varsayılan) | ``"all"``.

    Opsiyonel senaryo alanı ``failure["engine_scope"]`` (yoksa
    ``failure["scope"]``) ``"all"`` ise eski toplam itki kaybı (tüm motorlar
    spool-down ile söner) seçilir; alan yoksa/``"single"`` ise W12 D1
    varsayılanı tek motor kaybıdır (çok motorluda yalnız ``engine[0]`` söner).
    Alan şema sözleşmesinde henüz tanımlı değildir; burada yalnız opsiyonel
    ``dict.get`` ile okunur (A5 şema notu). Geçersiz değer Türkçe
    ``ValueError`` fırlatır (sessiz maskeleme yok).
    """
    if not isinstance(failure, dict):
        return ENGINE_FAILURE_DEFAULT_SCOPE
    raw: Any = None
    for key in ("engine_scope", "scope"):
        if failure.get(key) is not None:
            raw = failure[key]
            break
    if raw is None:
        return ENGINE_FAILURE_DEFAULT_SCOPE
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in (ENGINE_FAILURE_DEFAULT_SCOPE, "one", "default"):
            return ENGINE_FAILURE_DEFAULT_SCOPE
        if normalized == ENGINE_FAILURE_ALL_SCOPE:
            return ENGINE_FAILURE_ALL_SCOPE
    raise ValueError(
        f"failure.engine_scope geçersiz: {raw!r} "
        f"(izinli: {ENGINE_FAILURE_DEFAULT_SCOPE!r}, {ENGINE_FAILURE_ALL_SCOPE!r})"
    )


class _BaselineAutopilot:
    """Gen-0 taban otopilotu: kaba dış-döngü otomati (ikiz stub yedeği).

    Faz-bazlı itki programı + alt-hata (alt_err, hdot) tabanlı pitch yasası
    (faz-bazlı sıkıştırma clamp'leri) + merkez-hat PD yatış tutuşu + yerde
    burun-tekeri yön tutuşu. Komutlar yumuşatıcı (1. derece alçak geçiren)
    ve pitch talebi sürek (slew) üzerinden geçer — G sıçramalarını ve
    PIO'yu bastırır. INIS'te faz-özel pitch zinciri vardır: üst kısımda
    dalış yasası (th_lo kıskacı), flare penceresinden itibaren
    (FLARE_ENGAGE_AGL_FT, **AGl-birincil kapı + latch**) batışı götüren
    AGL flare yasası, ilk temastan sonra pitch-hedef kilidi + yumuşak
    derotasyon (TD_DEROT_DELAY_S / TD_SLEW); pitch-rate sönümü bu fazda
    doğru işaretle (+kd*q) uygulanır (bkz. README "flare/temas nz"
    bölümü). Flare penceresinde üretilen filtreli elevator ve gaz komutları
    ``flare_servo_cmd`` / ``flare_thr_cmd`` yuvalarına yazılır;
    ``run_flight`` bunları gerçek modda ikiz komutlarından sonra
    elevator/throttle kanallarına yeniden yazar (yetki devri) — bkz.
    runner_jsbsim/README.md "Varyant-adaptif flare".
    """

    def __init__(
        self,
        psi0: float,
        failure: dict[str, Any],
        *,
        alt_targets: Any = None,
        spd_targets: Any = None,
        gains: Any = None,
        engine_count: int = 1,
    ) -> None:
        self.psi0 = psi0
        self.failure = failure
        # W12 D1 çok motorlu uçuş: motor sayısı ``run_flight``'ta çözülür
        # (varyant manifesti propulsion.count → tanım engine.count → FDM →
        # 1). Doğrudan kurulan taban otopilot (testler) varsayılan 1 ile
        # eski stok davranışı birebir korur.
        if (
            isinstance(engine_count, bool)
            or not isinstance(engine_count, int)
            or engine_count < 1
        ):
            raise ValueError(
                f"engine_count en az 1 tam sayı olmalı: {engine_count!r}"
            )
        self.engine_count = engine_count
        self.engine_scope = _engine_failure_scope(failure)
        if engine_count > 1:
            if self.engine_scope == ENGINE_FAILURE_ALL_SCOPE:
                self._engine_fail_indices: frozenset[int] = frozenset(
                    range(engine_count)
                )
            else:
                self._engine_fail_indices = frozenset({0})
        else:
            self._engine_fail_indices = frozenset()
        #: ``engine`` arızasında kalıntıya sönen motor indeksleri (W12 D1:
        #: çok motorluda varsayılan yalnız engine[0]; ``all`` kapsamında tümü;
        #: tek motorluda boş — eski toplam kayıp tavanı aynen işler).
        self._engine_fail_decay: float = 1.0
        #: Etkin motor arızası spool-down çarpanı (1.0 = arıza yok/başlamadı);
        #: ``_write`` gaz fan-out'unda yalnız arızalı motorlara uygulanır.
        # W10 profil bağlama: senaryo phases'ından gelen faz hedefleri
        # (varsayılan: modül sabitleri → eski davranış bayt-bayt).
        self.alt_targets = _setpoint_axis(alt_targets, ALT_TARGETS)
        self.spd_targets = _setpoint_axis(spd_targets, SPD_TARGETS)
        # Opsiyonel flare parametreleri autopilot_def.gains'ten (fw_flare_*);
        # tanımsız/geçersizse modül sabitleri (geriye uyum — W10).
        self._gains: dict[str, Any] = dict(gains) if isinstance(gains, dict) else {}
        self._flare_engage_agl_ft = self._flare_gain(
            ("fw_flare_pitch_engage_agl_ft", "fw_flare_engage_agl_ft"),
            FLARE_ENGAGE_AGL_FT,
        )
        self._flare_kp = self._flare_gain(
            ("fw_flare_pitch_kp", "fw_flare_kp"), FLARE_KP
        )
        self._flare_hdot_gain = self._flare_gain(
            ("fw_flare_pitch_hdot_gain", "fw_flare_hdot_gain"), FLARE_HDOT_GAIN
        )
        self._flare_sink_fps = self._flare_gain(
            ("fw_flare_pitch_sink_fps", "fw_flare_sink_fps"),
            FLARE_SINK_TARGET_FPS,
        )
        self._hdot_lpf: float | None = None
        #: W10 flare servosu hdot LPF durumu (τ = FLARE_HDOT_FILTER_TAU_S);
        #: ilk adımda ham hdot'a başlatılır (soğuk rampa yok).
        self.engine_started = False
        self.gear_state = 1.0
        self.theta_s = 0.0
        self.flare_on = False
        #: INIS flare kapısı latch'i (v1.1 flare, İKİ KATMAN): DIK giriş
        #: (batış > FLARE_REARM_SINK_MS) eskisi gibi kapıyı açar; yaklaşımın
        #: İLK pencere girişi ayrıca EŞİKSİZ açılır (yumuşak yol,
        #: ``_flare_used`` tek atımlık). Kapı açıldıktan sonra flare_active
        #: sürdüğü sürece latch TUTULUR — servonun batışı düşürmesi kapıyı
        #: kapatamaz (kapı titremesi / chatter koruması). flare_active sona
        #: eren her adımda (balloon dahil) latch düşer; yeniden silahlanma
        #: dik batış şartına döner (eski enerji ayrıştırıcı korunur).
        self.flare_servo_cmd: float | None = None
        #: Flare servosunun bu adımda yazdığı FİLTRELİ elevator komutu
        #: (flare_active değilse None). ``run_flight`` gerçek modda ikiz
        #: komutlarını yazdıktan SONRA bu değeri elevator kanalına yeniden
        #: yazar — flare penceresinde batış-servosu elevator yetkisini
        #: devralır (ikiz pitch yasasının batış-hedefli flare hattı
        #: yoktur; ölçüm: real modda her iniş ~2,0 m/s sert iniş).
        #: Go-around penceresinde kapı zaten kapalıdır (None) — GA yetki
        #: devri bozulmaz.
        self.flare_thr_cmd: float | None = None
        #: Flare penceresinde taban yasasının ÜRETTİĞİ FİLTRELİ gaz komutu
        #: (flare_active değilse None). ``run_flight`` gerçek modda bunu
        #: ikiz gaz komutundan SONRA throttle kanalına yeniden yazar:
        #: flare enerji yönetimi rölanti gaz ister — ikizin gaz yasasının
        #: flare/rölanti hattı yoktur ve ölçümde real modda flare takımı
        #: yüksekliğinde ~195 kt GÜÇLÜ süzülme üretti (sıfır batış, temas
        #: algılanmadı → partial_success; m44-000000/2). Fallback'te taban
        #: gazı (0.10/0.20) aynı senaryoları 0,6-0,65 m/s ile indirir.
        #: Yatay kanal ve süruptör ikizde kalır (sapma koruması kesilmez).
        self._flare_used = False
        #: Yumuşak giriş yolunun tek-atımlık tüketim bayrağı: flare
        #: penceresinde flare bir kez etkin olunca True olur; flare
        #: rejiminin dışına çıkışta (temas / faz değişimi / go-around)
        #: sıfırlanır. Pencere üstü balloon adımlarında TUTULUR — balloon
        #: sonrası yeniden silahlanma yalnız dik batışla olur (bkz.
        #: FLARE_REARM_SINK_MS).
        self.flare_int = 0.0
        #: INIS flare bütünleyicisi (rad): batışı FLARE_SINK_TARGET_FPS'e
        #: kilitleyen yavaş integral; flare dışı her adımda sıfıra çekilir.
        self.cross_prev = 0.0
        self._phase_last = -1
        self.last_cmds: dict[str, float] = {}
        self.go_around = False
        #: Go-around modu: ``run_flight`` karar verince True'ya çeker;
        #: otopilot mil güç + sınırlı burun yukarı ile tırmanışı sürer.
        self.thr_cap = THR_MIL
        #: En son hesaplanan gaz kapasitesi (go-around itki şartı için).
        self._twin_thr_limit: float | None = None
        #: W12.6 ``engine`` arızası (tek motor) etkinken ikiz gaz komutuna
        #: uygulanan kalan itki tavanı (``THR_MIL × decay`` — taban otopilotun
        #: kullandığı ``thr_limit`` ile aynı büyüklük); None = tavan yok
        #: (arıza etkin değil ya da çok motorlu: orada arızalı motor(lar)ın
        #: gazı ``_write`` fan-out'unda ``_engine_fail_decay`` ile ölçeklenir).
        self._cg_shift_bias: float = 0.0
        #: W12.6 bu adımda ``cg_shift`` arızasının elevator komutuna eklediği
        #: bias (0.0 = etkin değil; işaretli, ``0.08 × severity × rampa``).
        #: Taban yolda ``e_cmd``'e eklenir; ikiz modunda ``_apply_twin_commands``
        #: son FDM elevator komutuna ``_twin_failure_overlay`` ile ekler.
        self._gear_ramp_t0: float | None = None
        #: ``flap_gear`` gecikmeli uzama rampasının başlangıç sim-süresi.
        self._gear_frozen_cmd: float | None = None
        #: ``flap_gear`` tam kilitlenmede kolun donduğu konum (0..1).
        # W12 D2 A1 hız (S11) önbellekleri — davranış/sonuç birebir aynı:
        # arıza alanları adım başına yeniden okunmaz; JSBSim özellik düğümleri
        # (FGPropertyNode) FDM başına bir kez çözülür; süzgeç alfa katsayıları
        # dt başına bir kez hesaplanır.
        self._ftype = str(failure.get("type", "none"))
        self._sev = float(failure.get("severity", 0.0))
        self._fdm_ref: Any = None
        self._write_nodes: dict[str, Any] | None = None
        self._write_fast: dict[str, tuple[Any, float, float]] | None = None
        self._alpha_dt: float | None = None
        self._alpha_e: float = 0.0
        self._alpha_thr: float = 0.0
        self._alpha_hdot: float = 0.0

    def _bind_fdm(self, fdm: Any) -> None:
        """FDM özellik düğümlerini bir kez çözer (yoksa eski yola düşülür)."""
        self._fdm_ref = fdm
        self._write_nodes = None
        self._write_fast = None
        pm_get = getattr(fdm, "get_property_manager", None)
        if not callable(pm_get):
            return
        try:
            pm = pm_get()
            if pm is None:
                return
            names = list(DRIVABLE_FCS_CHANNELS) + [
                "gear/gear-cmd-norm",
                "fcs/throttle-cmd-norm[0]",
            ]
            for index in range(self.engine_count):
                names.append(f"fcs/throttle-cmd-norm[{index}]")
                names.append(f"propulsion/engine[{index}]/set-running")
            table: dict[str, Any] = {}
            for name in names:
                node = pm.get_node(name, False)
                if node is None:
                    return
                table[name] = node
            # fcs/brake-cmd stok katalogda yok (JSBSim'de ilk yazımda
            # oluşturulur); düğümü varsa hızlı yola eklenir, yoksa o kanal
            # set_property_value ile yazılır (davranış aynı).
            brake_node = pm.get_node("fcs/brake-cmd", False)
            if brake_node is not None:
                table["fcs/brake-cmd"] = brake_node
            self._write_nodes = table
            self._write_fast = {
                name: (node, *_CHANNEL_BOUNDS[name])
                for name, node in table.items()
                if name in _CHANNEL_BOUNDS
            }
        except Exception:  # noqa: BLE001 — sahte/eksik FDM: eski yola düş
            self._write_nodes = None
            self._write_fast = None

    def _flare_gain(self, keys: tuple[str, ...], default: float) -> float:
        """Opsiyonel flare parametresini okur; tanımsız/pozitif değilse sabiti döner.

        ``keys`` sırayla denenir (ilk geçerli: ``DEFAULT_GAINS`` anahtarı
        ``fw_flare_pitch_*``; geriye/kullanıcı tanımı için ``fw_flare_*``).
        """
        for key in keys:
            raw = self._gains.get(key)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                continue
            value = float(raw)
            if math.isfinite(value) and value > 0.0:
                return value
        return default

    def _gear_frozen(self) -> float:
        """Tam kilitlenmede kol konumunu arıza anında dondurur (tek sefer)."""
        if self._gear_frozen_cmd is None:
            self._gear_frozen_cmd = self.gear_state
        return self._gear_frozen_cmd

    def _gear_ramp(self, t: float, sev: float) -> float:
        """``flap_gear`` mekanik uzama kolunu döndürür (KABA süreç modeli).

        severity ≤ 0.3 → normal (1.0); 0.3 < severity < 0.5 → INIS'te
        verilen takım aşağı komutu ``[2, 4]`` sn rampayla yayar (şiddet
        arttıkça yavaş); ≥ 0.5 → ``_gear_frozen`` donmuş konumdur. Ramp
        saati komutun İLK verildiği adımda başlar (INIS girişi).
        """
        if sev <= FLAP_GEAR_DELAY_MIN_SEV:
            return 1.0
        if self._gear_ramp_t0 is None:
            self._gear_ramp_t0 = t
        frac = (sev - FLAP_GEAR_DELAY_MIN_SEV) / (
            FLAP_GEAR_JAM_SEV - FLAP_GEAR_DELAY_MIN_SEV
        )
        dur = FLAP_GEAR_DELAY_MIN_S + frac * (
            FLAP_GEAR_DELAY_MAX_S - FLAP_GEAR_DELAY_MIN_S
        )
        return _clamp((t - self._gear_ramp_t0) / dur, 0.0, 1.0)

    def _write(self, fdm: Any, channel: str, value: float) -> None:
        """Sürülebilir kanal komutu yazar; harita dışı kanal ``KeyError`` verir.

        Sıkıştırma aralığı rolden okunur (A5 dönüş sözleşmesi): THROTTLE
        kanalı [0, 1], diğer sürülebilir kanallar [-1, 1].

        Çok motorlu gaz fan-out (W12 D1): kanal ``fcs/throttle-cmd-norm`` ve
        ``engine_count > 1`` iken skaler yazıma ek olarak her motor için
        ``fcs/throttle-cmd-norm[i]`` (i = 0..engine_count-1) yazılır — ikiz
        komutları (``_apply_twin_commands``), flare ve go-around servo
        yazımları bu ortak yoldan geçtiği için hepsi kapsanır. Skaler yazım
        motor[0]'ın FCS girişidir (stok f16 ``fcs/throttle1`` pure_gain
        kazancı 2 → konum 2×komut); ``i ≥ 1`` girişleri konumu 1:1 sürdüğünden
        aynı fiziksel gaz için ``ENGINE_THROTTLE_FANOUT_GAIN × komut`` (üst
        sınır 2.0) yazılır (üretilmiş v2 FCS'te bu ek yazım FCS çıkışıyla
        ezilir). ``engine_count == 1`` yolunda yalnız skaler yazım kalır —
        eski davranış bayt-eşit.

        Motor arızası (yalnız ``engine_count > 1``): arızalı motorun gaz
        komutu etkin spool-down ``decay`` çarpanıyla ölçeklenir; sağlam
        motorlar komut edilen gazda kalır (varsayılan engine[0] tek kayıp;
        ``engine_scope="all"`` tüm motorlar).
        """
        if fdm is not self._fdm_ref:
            self._bind_fdm(fdm)
        table = self._write_nodes
        bounds = _CHANNEL_BOUNDS.get(channel)
        if bounds is None:
            raise KeyError(
                f"kanal haritasına göre sürülemez: {channel!r} "
                f"(sürülebilir: {list(DRIVABLE_FCS_CHANNELS)})"
            )
        lo, hi = bounds
        if lo <= value <= hi:
            clamped = value
        else:
            clamped = max(lo, min(value, hi))
        if channel == _THROTTLE_CHANNEL and self.engine_count > 1:
            failed = self._engine_fail_indices
            decay = self._engine_fail_decay
            cmd0 = clamped * decay if 0 in failed else clamped
            if table is not None:
                table[channel].set_double_value(cmd0)
                table["fcs/throttle-cmd-norm[0]"].set_double_value(cmd0)
                for index in range(1, self.engine_count):
                    cmd_i = clamped * decay if index in failed else clamped
                    scaled = ENGINE_THROTTLE_FANOUT_GAIN * cmd_i
                    scaled = min(scaled, ENGINE_THROTTLE_FANOUT_GAIN)
                    table[f"fcs/throttle-cmd-norm[{index}]"].set_double_value(scaled)
            else:
                fdm.set_property_value(channel, cmd0)
                fdm.set_property_value("fcs/throttle-cmd-norm[0]", cmd0)
                for index in range(1, self.engine_count):
                    cmd_i = clamped * decay if index in failed else clamped
                    fdm.set_property_value(
                        f"fcs/throttle-cmd-norm[{index}]",
                        min(
                            ENGINE_THROTTLE_FANOUT_GAIN * cmd_i,
                            ENGINE_THROTTLE_FANOUT_GAIN,
                        ),
                    )
            return
        if table is not None:
            table[channel].set_double_value(clamped)
        else:
            fdm.set_property_value(channel, clamped)

    def _twin_failure_overlay(self, channel: str, value: float) -> float:
        """İkiz komutuna yazımdan önce bu adımın arıza katmanını uygular (W12.6).

        İkiz modunda ikiz komutları taban otopilotun yazdıklarını ezdiğinden
        (CHANGELOG W12.5 "Known issues": motor arızası ve CG kayması uçuşa
        işlenmiyordu), ``step``'in bu adım için hesapladığı etkiler son FDM
        komutuna burada yeniden bindirilir:

        * ``engine`` (tek motor): gaz kanalı kalan itki tavanı
          ``thr_limit = THR_MIL × decay`` ile kısılır — taban otopilotun
          faz 0/2/go-around'da kullandığı tavanın aynısı; arıza
          ``failure_phase`` başlangıcından itibaren etkilidir. (Taban
          yoldaki clamp'siz fazlar donmuş legacy davranıştır, değiştirilmez.)
        * ``cg_shift``: elevator kanalına taban yoldaki bias terimi
          ``0.08 × severity × (1 − exp(−max(0, t − failure_t) / CG_SHIFT_TAU_S))``
          eklenir (işaret dâhil) ve sonuç [-1, 1] bandına kırpılır.

        Diğer kanallar ve arızalar (``flap_gear``, ``sensor_noise``, ``none``)
        ile çok motorlu gaz (fan-out decay'i ``_write``'tadır) dokunulmadan
        döner: arıza yokken/etkin değilken ``value`` birebir aynıdır.
        """
        if channel == _THROTTLE_CHANNEL and self._twin_thr_limit is not None:
            if value > self._twin_thr_limit:
                return self._twin_thr_limit
            return value
        if channel == _ELEVATOR_CHANNEL and self._cg_shift_bias != 0.0:
            return _clamp(value + self._cg_shift_bias, -1.0, 1.0)
        return value

    def _filt(self, key: str, value: float, tau: float, dt: float) -> float:
        """Komutu 1. derece alçak geçirenden geçirir (tau saniye, dt adım süresi)."""
        prev = self.last_cmds.get(key, value)
        out = prev + (1.0 - math.exp(-dt / tau)) * (value - prev)
        self.last_cmds[key] = out
        return out

    def step(self, t: float, s: dict[str, float], fdm: Any, dt: float = DT) -> None:
        """Tek kontrol adımı; durum sözlüğünden komutları fdm'e yazar.

        ``dt`` geçerli fizik adımıdır (varsayılan taban DT). Seyir
        sıkıştırmasında adım büyüdüğünde süre-bağımlı bileşenler (alçak
        geçiren ``tau``, enine-iz türevi, pitch slew sınırı) fiziksel
        oranlarını korur: adım-başı sabitler ``dt / DT`` oranıyla ölçeklenir
        (``dt == DT`` iken davranış birebir.taban çizgisidir).
        """
        ftype = self._ftype
        sev = self._sev
        ft = float(s.get("failure_t", 1e9))
        #: Arıza başlangıç sim-süresi (yoksa 1e9): spool-down/rampa saati.
        phase = int(s["phase"])
        psi_err = _wrap_pi(self.psi0 - s["psi"])
        alt, agl = s["alt"], s["agl"]
        vc, vt, hdot = s["vc"], s["vt"], s["hdot"]
        theta, phi, p, q, r = s["theta"], s["phi"], s["p"], s["q"], s["r"]
        if dt != self._alpha_dt:
            # S11: süzgeç alfa katsayıları dt başına bir kez (formüller aynı).
            self._alpha_dt = dt
            self._alpha_e = 1.0 - math.exp(-dt / 0.08)
            self._alpha_thr = 1.0 - math.exp(-dt / 0.25)
            self._alpha_hdot = 1.0 - math.exp(
                -max(dt, 0.0) / FLARE_HDOT_FILTER_TAU_S
            )
        # W10 flare servosu hdot LPF'si (τ = 0,15 sn): ham hdot sensor_noise
        # gürültüsünü doğrudan servo burun komutuna taşıyıp ~5,7 ft hover
        # üretiyordu; yeni _read_state anahtarı EKLENMEDEN burada süzülür.
        if self._hdot_lpf is None:
            self._hdot_lpf = hdot
        else:
            self._hdot_lpf += self._alpha_hdot * (hdot - self._hdot_lpf)
        hdot_filt = self._hdot_lpf
        if fdm is not self._fdm_ref:
            self._bind_fdm(fdm)
        table = self._write_nodes
        # W12.10: kalkışta tekerlek teması da yer sayılır (eşik gövdeye bağlıydı).
        rolling = phase <= 1 and s.get("wow", 0.0) >= TD_WOW_THRESHOLD
        on_ground = (agl < 5.6 or rolling) and t > 1.0
        td_time = s.get("td_time", -1.0)
        # s["td_time"] MUTLAK temas zamanidir (run_flight m["td_t"] = t atar;
        # temas oncesi -1.0). Gecikme karsilastirmalari GECEN sure ile yapilmali:
        # td_time mutlak zamanla dogrudan kiyaslanirsa DEROT kilidi hic tutmaz
        # (temas aninda theta_t 0'a coker, burun-yukari donusumomentumi kaybedilir
        # ve takim impulsu burun-asagi nz sivriligi uretir) ve supraptor gecikmesi
        # ilk adimda acilir.
        td_el = t - td_time if td_time >= 0.0 else -1.0
        #: İlk temas sim-süresi (yoksa −1): flare/derotasyon kilidi bununla
        #: işler. Temas gerçeği radyo-altimetreden (agl) temiz gelir; bu
        #: yüzeyde sensor_noise gibi arıza gürültüsü yoktur.

        alt_t = self.alt_targets[phase]
        vt_t = self.spd_targets[phase] * KT2FPS
        alt_err_c = alt_t - alt
        if phase != self._phase_last:  # faz geçişi: pitch görevini anında hizala
            self.theta_s = theta
            self._phase_last = phase
        if not self.engine_started:
            # W12 D1: bütün motorları çalıştır — her motor için
            # propulsion/engine[i]/set-running = 1 (tek motorda engine[0]
            # yazımı eski davranışla birebir aynı).
            for index in range(self.engine_count):
                if table is not None:
                    table[f"propulsion/engine[{index}]/set-running"].set_double_value(1)
                else:
                    fdm.set_property_value(f"propulsion/engine[{index}]/set-running", 1)
            self.engine_started = True

        thr_cap = THR_MIL
        thr_limit = THR_MIL
        self._engine_fail_decay = 1.0
        self._twin_thr_limit = None
        #: W12.6 ikiz gaz tavanı her adım sıfırdan kurulur; yalnız tek
        #: motorlu ``engine`` arızası etkinken dolar (aşağıda).
        self._cg_shift_bias = 0.0
        #: W12.6 cg_shift bias'ı her adım sıfırdan kurulur; arıza etkin ve
        #: faz >= failure_phase iken aşağıda hesaplanır.
        if ftype == "engine" and phase >= int(s.get("failure_phase", 99)):
            # Spool-down: ani %0 kesme DEĞİL — F100 sınıfı turbofan rotor
            # ataleti nedeniyle itki, arıza anından itibaren ~3-6 sn içinde
            # birinci derece sönümle kalıntı seviyeye iner (ENGINE_SPOOL_TAU_S
            # gerekçesi sabit tanımındadır). Kalıntı oran = 1 - severity
            # (taban %5); restart modellenmez.
            residual = max(0.05, 1.0 - sev)
            decay = residual + (1.0 - residual) * math.exp(
                -max(0.0, t - ft) / ENGINE_SPOOL_TAU_S
            )
            if self.engine_count <= 1:
                # Tek motor = toplam kayıp: eski davranış birebir (taban
                # otopilot komutu thr_cap ile kısılır, gaz tek motora gider).
                thr_cap = THR_MIL * decay
                thr_limit = thr_cap
                # W12.6: ikiz modunda da aynı kalan itki tavanı geçerli —
                # _apply_twin_commands son FDM gaz komutunu bununla kısar
                # (aksi hâlde ikiz gazı arızalı taban komutunu ezer).
                self._twin_thr_limit = thr_limit
            else:
                # Çok motorlu: varsayılan tek motor kaybı (engine[0]; ``all``
                # kapsamında tümü). Sağlam motorlar komut edilen gazda kalır;
                # arızalı motorun gaz komutu ``_write`` fan-out'unda decay ile
                # ölçeklenir (asimetrik itki). Taban otopilot komut tavanı
                # THR_MIL kalır; thr_cap yalnız kalan toplam kapasiteyi
                # raporlar (go-around itki şartı bunu okur).
                self._engine_fail_decay = decay
                failed_n = len(self._engine_fail_indices)
                capacity = (
                    (self.engine_count - failed_n) + failed_n * decay
                ) / self.engine_count
                thr_cap = THR_MIL * capacity
                thr_limit = THR_MIL
        self.thr_cap = thr_cap
        #: Karar anındaki gaz kapasitesi (go-around itki şartı bunu okur):
        #: tek motorda eski ``THR_MIL × decay``; çok motorluda kalan motor
        #: paylarıyla ağırlıklı kapasite (sağlam motor 1, arızalı decay).
        self.flare_servo_cmd = None
        self.flare_thr_cmd = None
        #: Her adım sıfırdan başlar; flare penceresinde FİLTRELİ elevator
        #: ve gaz komutlarıyla dolar (aşağıda, yazım sonrası). run_flight
        #: gerçek modda ikiz yazımlarından SONRA bunları elevator/throttle
        #: kanallarına yeniden yazar.
        thr, e_cmd, a_cmd, r_cmd, steer = 0.2, 0.0, 0.0, 0.0, 0.0
        kp, kd = 2.4, 1.3  # faz 0 değerleri; fazlar 1-5 kendi değerini kurar
        flare_active = False
        gear_stuck_up = False
        #: Faz-0'da hiçbir zaman flare yoktur; fazlar 1-5 kendi kapısını
        #: kurar (aşağıda). Ortak kuyrukta flare_servo_cmd bu bayrakla dolar.

        if phase == 0:  # KALKIS: idle→askeri rampa, rotasyon, takım aşağı
            thr = 0.0 if t < 0.5 else _clamp((t - 0.5) / 3.0, 0.0, 1.0) * thr_limit
            if not on_ground:
                theta_t = 0.16 if agl < 200.0 else 0.12
            elif vc > (135.0 + 25.0 * s["mass_frac"]) * KT2FPS:
                theta_t = 0.15  # rotasyon
            else:
                theta_t = 0.0  # yuvarlanma: burun yatık
            bank_t = _clamp(-0.0015 * s["cross"], -0.10, 0.10)
            a_cmd = _clamp(2.2 * bank_t - 1.2 * phi - 0.8 * p, -0.30, 0.30)
            r_cmd = _clamp(0.4 * psi_err - 0.5 * r, -0.25, 0.25)
            if agl > 150.0:
                self.gear_state = 0.0
            if table is not None:
                table["gear/gear-cmd-norm"].set_double_value(self.gear_state)
            else:
                fdm.set_property_value("gear/gear-cmd-norm", self.gear_state)
        else:  # fazlar 1..5 ortak iskelet
            if phase == 1:  # TIRMANIS
                # Eşik profil TIRMANIS hızı + 30 kt (varsayılan 350 + 30 = 380
                # kt, eski sabitle birebir; profilde ölçeklenir).
                climb_fast = vc > (self.spd_targets[1] + 30.0) * KT2FPS
                thr = 0.50 if agl < 1500.0 else (0.30 if climb_fast else 0.42)
            elif phase == 2:  # SEYIR
                thr = _clamp(0.30 + (vt_t - vt) * 0.0010, 0.16, thr_limit)
                if alt_err_c > 400.0:  # seyir yakalaması: tırmanış öne çıksın
                    thr = max(thr, 0.42)
            elif phase == 3:  # ALCALMA: itki destekli sığ dalış
                thr = 0.14
            elif phase == 4:  # YAKLASMA: idle dalış
                thr = 0.08
            else:  # INIS
                thr = _clamp(0.16 + (vt_t - vt) * 0.0012, 0.10, 0.30)

            # pitch: theta_t = alt_err*K - hdot*K2, faz-bazlı sıkıştırma
            theta_raw = alt_err_c * 0.00045 - hdot * 0.0022
            if phase == 1:
                th_lo, th_hi = 0.0, 0.26
                kp, kd, a_lim = 2.2, 1.5, 0.15
            elif phase == 2:
                th_lo, th_hi = -0.06, 0.17
                kp, kd, a_lim = 2.2, 1.5, 0.15
            elif phase == 3:
                th_lo, th_hi = -0.050, 0.06  # sığ dalış clamp (kapı <3000 fpm)
                kp, kd, a_lim = 2.2, 1.5, 0.15
            elif phase == 4:
                th_lo, th_hi = -0.30, 0.06  # dalış
                kp, kd, a_lim = 2.2, 1.5, 0.40
            else:
                # INIS: zaman-farkındalıklı plan (itki sabit 0.10/0.20);
                # pitch clamp'i geniş (-0.12..0.14): üst kısımda dalış yasası,
                # flare penceresinde (aşağıda) batış-servolu flare yasası
                th_lo, th_hi = -0.12, 0.14
                kp, kd, a_lim = 2.2, 1.5, 0.40
                # Eşik profil INIS hızı + 10 kt (varsayılan 140 + 10 = 150 kt,
                # eski sabit eşikle birebir; profilde INIS hızı değişirse ölçeklenir).
                thr = (
                    0.10
                    if vc > (self.spd_targets[5] + 10.0) * KT2FPS
                    else 0.20
                )
            theta_t = _clamp(theta_raw, th_lo, th_hi)
            # W7-C1: takımı yukarı kilitli (flap_gear tam arıza + kol yukarı
            # donmuş) uçakta göbek inişi. Düşük sürüklemeli bu konfigürasyonda
            # uçak 45 ft kapısına 250-310 kt ile gelir; gear-down için ~220 kt'a
            # ayarlı baseline flare servosu aynı pitch çekişini (V/V_ref)²
            # büyütüp uçağı 45 ft üstüne fırlatıyor, kapı kapanınca twin
            # burnu indiriyor ve uçak 45 ft çevresinde limit-cycle'a girip
            # 760 s duvarına takılıyordu (no_touchdown_float). Göbek inişinde
            # flare yetki devri yapılmaz: twin'in faz-5 yasası (gear_up batış
            # ön-yükü + dalış tabanı) uçağı yumuşak batışla (0.3-1.1 m/s)
            # temasa indirir; temas algısı ve derotasyon ortak kuyrukta aynen
            # çalışır. Normal iniş (gear_stuck_up False) bayt-bayt eskisidir.
            gear_jam = ftype == "flap_gear" and sev >= FLAP_GEAR_JAM_SEV
            gear_stuck_up = bool(phase == 5 and gear_jam and self._gear_frozen() < 0.5)
            if phase == 5 and not self.go_around and td_time < 0.0:
                # AGl-birincil flare kapısı (v1.1 flare) — İKİ KATMAN:
                #
                # 1. YUMUŞAK giriş (yeni kapsam): yaklaşımın İLK pencere
                #    girişinde (henüz flare etkin olmamışken; ``_flare_used``
                #    False) agl < 45 ft TEK BAŞINA kapıyı açar — batış
                #    eşiği YOKTUR. Eski ``batış > 2.2 m/s`` koşulu DAR-NİYET
                #    eşiğiydi: yumuşak yaklaşan profiller pencerede
                #    ~1.9-2.2 m/s ile kapıyı atlıyor, flare hiç açılmıyor
                #    ve temas ~2.0 m/s ile hard_landing üretiyordu
                #    (gen1_run: m44 üçlüsü). Servonun hedefi zaten
                #    FLARE_SINK_TARGET_FPS (3.0 ft/s ≈ 0.91 m/s, sıfırdan
                #    büyük) olduğundan eşik koruma sağlamıyordu.
                # 2. DIK giriş / yeniden silahlanma (eskisiyle birebir):
                #    pencere girişinde batış > FLARE_REARM_SINK_MS ise kapı
                #    eskisi gibi açılır. Balloon (pencere üstüne yüzen)
                #    adımlar flare'i durdurur ve latch düşer; yeniden
                #    silahlanma ancak yeniden DIK batışla olur — bu, eski
                #    kodun enerji ayrıştırıcıdır ve dik-girişli taban
                #    profillerinin (m43-000001 zoom-climb→GA hattı)
                #    bayt-uyumunu korur (ölçüm: eşiksiz yeniden silahlanma
                #    aynı senaryoyu 4,285 → 7,277 m/s kaza kaydırdı).
                #    ``_flare_used`` tek atımlıktır: flare bir kez etkin
                #    olduktan sonra yumuşak yol bu yaklaşım için tükenir.
                # Latch: kapı açıldıktan sonra flare_active sürdüğü sürece
                # latch TUTULUR — servonun batışı düşürmesi kapıyı
                # KAPATAMAZ (kapı titremesi / chatter koruması).
                # flare_active sona eren her adımda (balloon dahil) latch
                # düşer (aşağıdaki else, eski davranışla birebir); balloon
                # sonrası yeniden silahlanma dik batış şartına döner.
                if (
                    agl < self._flare_engage_agl_ft
                    and not gear_stuck_up
                    and (
                        max(0.0, -hdot) * FPS2MS > FLARE_REARM_SINK_MS
                        or not self._flare_used
                    )
                ):
                    self.flare_on = True  # kapı açıldı (latch: temas dek)
                flare_active = self.flare_on and agl < self._flare_engage_agl_ft
                if flare_active:
                    self._flare_used = True  # yumuşak yol tek atımlık
            if flare_active:
                # FLARE (ilk temastan önce): batış servosu. MSL alt-hatası
                # yasası 1500 ft'lik dalışta th_lo kıskacında doyar; kıskacın
                # bıraktığı yükseklikten itibaren doğal toparlanma geç kalır
                # ve uçak burun-aşağı, ~3+ m/s batışla temasa girer (temas
                # nz zirvesi 5-6.5 g → sert iniş). Flare yasası oransal
                # burun-yukarı (hdot payı: ilk yakalama) + yavaş integral
                # (batışı hedefe kilitleyen; P-only döngünün trim droop'unu
                # ezer) kullanır; hedef SIFIRDAN BÜYÜKTÜR — uçak takım
                # yüksekliğinde hover yapmaz, temasa kadar iner. Girdiler
                # agl (temiz) + hdot'tur; sensor_noise kirletmez.
                sink_fps = max(0.0, -hdot_filt)
                prop = sink_fps * self._flare_hdot_gain
                if prop < FLARE_THETA_MAX_RAD:
                    # anti-windup: oransal pay üst sınırdayken (ilk pull-up)
                    # bütünleyici donar; hata bandı dışı hata kırpılır.
                    err = _clamp(
                        sink_fps - self._flare_sink_fps,
                        FLARE_ERR_CLAMP_MIN_FPS,
                        FLARE_ERR_CLAMP_FPS,
                    )
                    self.flare_int = _clamp(
                        self.flare_int + FLARE_INTEGRAL_GAIN * err * dt,
                        FLARE_THETA_MIN_RAD,
                        FLARE_THETA_MAX_RAD,
                    )
                theta_t = _clamp(
                    prop + self.flare_int,
                    FLARE_THETA_MIN_RAD,
                    FLARE_THETA_MAX_RAD,
                )
            else:
                if phase == 5 and td_time >= 0.0:
                    # TEMAS/DEROTASYON: ilk temastan sonra hdot geri beslemesi
                    # KAPANIR — sekme (porpoise) döngüsünün yakıtı budur. Hedef
                    # önce temas anındaki değere kilitlenir, DEROT_DELAY sonra
                    # 0'a süreklenir (nose-wheel inişi yumuşak; keskin pitch
                    # darbesi yok).
                    theta_t = (
                        max(self.theta_s, 0.0)
                        if td_el < TD_DEROT_DELAY_S
                        else 0.0
                    )
                self.flare_on = False  # flare dışı adım: kapı kapalı (birebir eski)
                if phase != 5 or self.go_around or td_time >= 0.0:
                    # flare rejimi dışına çıkış (faz değişimi / go-around /
                    # temas): tek-atımlık yumuşak yol YENİLENİR. Pencere
                    # üstü balloon adımlarında _flare_used TUTULUR:
                    # yeniden silahlanma dik batış şartına döner (eski
                    # enerji ayrıştırıcı korunur).
                    self._flare_used = False
                self.flare_int = 0.0  # bütünleyici flare dışı her adımda sıfırda
            if phase == 2 and vc < 240.0 * KT2FPS:  # mush koruması
                theta_t = min(theta_t, 0.05)
            if phase >= 4 and vc < 160.0 * KT2FPS:  # stall dalışı koruması
                theta_t = max(theta_t, -0.02)

            # yatış: merkez-hat PD geri beslemesi (ruzgar kaymasını düzeltir)
            cross_rate = (s["cross"] - self.cross_prev) / dt
            self.cross_prev = s["cross"]
            bank_t = _clamp(-0.0008 * s["cross"] - 0.08 * cross_rate, -0.20, 0.20)
            a_cmd = _clamp(2.2 * (bank_t - phi) - 1.2 * p, -a_lim, a_lim)
            r_cmd = _clamp(-0.5 * r, -0.2, 0.2)

            if phase < 5:  # takım yalnızca INIS'te iner (dalış sürati için)
                # WOW/AGL koruması (W7-C1): takım yerde veya 150 ft altında
                # toplanmaz. Sabit zamanlı faz 0→1 geçişi uçağı yerde/çok
                # alçakta yakalarsa gear=0 takımı çekip gövdeyi yere düşürüyor
                # ve negatif nz sıçraması (4.4-5.3 g) üretiyordu. 150 ft
                # eşiği faz 0'ın kendi takım-topla kuralıyla aynıdır; normal
                # uçuşta uçak 40 s'de bu eşiğin çok üstündedir (davranış
                # değişmez).
                gear_cmd = 0.0 if agl > 150.0 else 1.0
            elif gear_jam:  # tam arıza: kol arıza anındaki konumda donar
                gear_cmd = self._gear_frozen()
            elif self.go_around:  # go-around: takım geri (basit kural)
                gear_cmd = 0.0
            elif ftype == "flap_gear":  # mekanik süreç: rampalı/gecikmeli uzama
                gear_cmd = self._gear_ramp(t, sev)
            else:
                gear_cmd = 1.0
            if table is not None:
                table["gear/gear-cmd-norm"].set_double_value(gear_cmd)
            else:
                fdm.set_property_value("gear/gear-cmd-norm", gear_cmd)
            fast = vc > (self.spd_targets[phase] + 15.0) * KT2FPS
            sb = 1.0 if (fast and phase >= 4) else 0.0
            self._write(fdm, "fcs/speedbrake-cmd-norm", sb)

        if self.go_around and phase == 5:
            # Go-around modu (W10 G-sınırlı; KABA): INIS faz yazılarını ezer.
            # Hız kesme önce: GA_THETA_FAST_KT (200 kt) üstünde gaz kesilir
            # (hız bırakılır), süruptör açılır ve burun hedefi hızın
            # karesiyle azaltılır (200 kt: 0.09 rad; 280 kt: ~0.046 rad).
            # Bu hızın altında gaz mil kapasitesine (motor arızasında kalan
            # itkiye) çıkarılır, burun GA_THETA_RAD / GA_THETA_LOW_RAD olur;
            # anlık nz geri beslemesi (aşağıda e_cmd üstüne) tepe G'yi
            # ~GA_NZ_SOFT + pay bandında tutar (hedef tepe ≤ ~3,5 g).
            vc_kt_ga = vc / KT2FPS
            if vc_kt_ga > GA_THETA_FAST_KT:
                thr = min(thr_limit, GA_FAST_THROTTLE_CAP)
                scale_ga = (GA_THETA_FAST_KT / vc_kt_ga) ** 2
                theta_t = GA_THETA_RAD * scale_ga
                self._write(fdm, "fcs/speedbrake-cmd-norm", 1.0)
            else:
                thr = thr_limit
                theta_t = (
                    GA_THETA_RAD if vc_kt_ga > 150.0 else GA_THETA_LOW_RAD
                )
                self._write(fdm, "fcs/speedbrake-cmd-norm", 0.0)

        # --- ortak kuyruk: INIS yerde tutuş, pitch sürek, yüzey komutları ---
        if phase == 5 and on_ground and td_el >= TD_DEROT_DELAY_S:
            # yerde derotasyon: temas-kilit penceresi doldu, burun 0'a iner
            theta_t = 0.0
        if phase == 5 and td_time >= 0.0:
            slew = TD_SLEW  # temas sonrası: yumuşak derotasyon (sivri darbe yok)
        elif phase == 5 and not self.go_around and agl < self._flare_engage_agl_ft:
            slew = FLARE_SLEW  # flare pull-up: dalıştan çıkış hızlı ama sınırlı
        else:
            slew = 0.0012 if (phase == 5 and agl < 60.0) else 0.0005
        slew *= dt / DT  # süre-bazlı oran: sıkıştırmada fiziksel hız korunur
        self.theta_s += _clamp(theta_t - self.theta_s, -slew, slew)
        if phase == 5 and not self.go_around and (
            td_time >= 0.0 or agl < self._flare_engage_agl_ft
        ):
            # INIS flare/derotasyon penceresinde sönümleme işareti düzeltmesi:
            # bu F16 FCS'inde POZİTİF elevator komutu burun AŞAĞI döndürür
            # (Cm tablosu: pos-rad +0.436 → Cm −0.18; açık-çevrim probu:
            # e=−0.3 → theta yükselir). −kd*q bu işarette karşı-sönümdür:
            # burun düşerken burun-aşağı iter; flare/temas geçişinde PIO'yu
            # ve temas sonrası sekmeyi büyütür (telemetri: son 13 ft'te
            # burun, burun-yukarı hedefe karşın −1°→−3.4° düştü; e_cmd'in
            # −kd*q payı toplamı ters yöne çevirdi). Doğru işaret +kd*q.
            #
            # DİKKAT (kapsam): işaret düzeltmesi yalnızca flare/temas
            # penceresinde uygulanır. Go-around tırmanışı ve 60 ft üstü
            # dalış ESKI işaretle birebir kalır — go-around acil çekilişi
            # (ör. cg_shift + keskin dalışta 41 ft/s batış yakalanırken)
            # eski davranışa göre akort edilmiştir; işaret değişikliği
            # tırmanış tepkisini yavaşlatıp temasa gönderebilir (m7-000003
            # gerilemesi). Karar: yerel düzeltme, genel davranış dokunulmaz.
            if flare_active:
                # Flare penceresinde sıkı pitch takibi: kp 2.2 ile hedef-gerçek
                # arası ~1.9° droop kalıcıdır (dönüş 0.2°/s); motor arızalı
                # süratli yaklaşmada (212 kt) batış servo hedefini yakalayamaz
                # ve temas 1.6+ m/s ile girer. Temas tepesi nz, takım
                # spin-up yüküyle ~ (batış × yer sürati) ölçeklenir: droop'u
                # kapatmak hem batışı erken keser hem temas anında burun-
                # yukarı dönüş momentumu bırakır (takım impulsuna karşı).
                kp = self._flare_kp
            e_cmd = -kp * (self.theta_s - theta) + kd * q
        else:
            e_cmd = -kp * (self.theta_s - theta) - kd * q

        if self.go_around and phase == 5:
            # W10 G-sınırlayıcı: anlık nz GA_NZ_SOFT üstüne çıkarsa elevator
            # komutuna burun-aşağı (pozitif elevator) düzeltmesi eklenir —
            # go-around çekilişinin tepe G'si hedef bandında (≤ ~3,5 g) kalır.
            raw_nz = s.get("nz", 1.0)
            if (
                isinstance(raw_nz, bool)
                or not isinstance(raw_nz, (int, float))
                or not math.isfinite(float(raw_nz))
            ):
                nz_now = 1.0
            else:
                nz_now = abs(float(raw_nz))
            if nz_now > GA_NZ_SOFT:
                e_cmd += GA_NZ_GAIN * (nz_now - GA_NZ_SOFT)

        if ftype == "cg_shift" and phase >= int(s.get("failure_phase", 99)):
            # Ani sıçrama değil: kütle/yük kayması üstel rampayla yayılır
            # (darbeler arası sıralı kaymanın KABA modeli; büyüklüğün tamamı
            # senaryodan gelir — 0.08 × severity).
            _cg_bias = 0.08 * sev * (
                1.0 - math.exp(-max(0.0, t - ft) / CG_SHIFT_TAU_S)
            )
            e_cmd += _cg_bias
            # W12.6: aynı terim (işaret dâhil) ikiz modunda son FDM elevator
            # komutuna _twin_failure_overlay ile eklenir — ikiz elevator
            # komutu taban e_cmd'ini ezse bile CG kayması uçuşa işlenir.
            self._cg_shift_bias = _cg_bias

        if on_ground:  # yuvarlanmada burun tekeri yön tutuşu (her fazda)
            steer = _clamp(3.2 * psi_err - 1.0 * r - 0.020 * s["cross"], -0.7, 0.7)

        last_cmds = self.last_cmds
        prev = last_cmds.get("e", e_cmd)
        elev_out = prev + self._alpha_e * (e_cmd - prev)
        last_cmds["e"] = elev_out
        if table is not None:
            table["fcs/elevator-cmd-norm"].set_double_value(
                -1.0 if elev_out < -1.0 else (min(elev_out, 1.0))
            )
        else:
            self._write(fdm, "fcs/elevator-cmd-norm", elev_out)
        prev = last_cmds.get("thr", thr)
        thr_out = prev + self._alpha_thr * (thr - prev)
        last_cmds["thr"] = thr_out
        if flare_active:
            # Flare penceresi yetki-devri yuvaları (v1.1 flare): filtreli
            # elevator + gaz komutları. run_flight gerçek modda (twin real)
            # ikiz tüm kanalları ezdiği için flare yasası normal yoldan
            # FCS'e ulaşamaz — run_flight bu değerleri ikiz yazımlarından
            # SONRA elevator/throttle kanallarına yeniden yazar (bkz.
            # "Varyant-adaptif flare", runner_jsbsim/README.md). Gaz devri
            # zorunludur: flare enerji yönetimi rölanti ister, ikizin gaz
            # yasasının flare hattı yoktur (ölçüm: yalnız elevator devri
            # ile m44-000000/2 takım yüksekliğinde ~195 kt güçlü süzülmede
            # kaldı, temas algılanmadı). fallback modda yuvalar boş kalır
            # (twin_cmds yok) — davranış birebir taban çizgisi.
            self.flare_servo_cmd = elev_out
            self.flare_thr_cmd = thr_out
        prev = last_cmds.get("a", a_cmd)
        a_out = prev + self._alpha_e * (a_cmd - prev)
        last_cmds["a"] = a_out
        prev = last_cmds.get("r", r_cmd)
        r_out = prev + self._alpha_e * (r_cmd - prev)
        last_cmds["r"] = r_out
        if table is not None:
            # S11: sıcak yolda _write çağrısı yerine düğüm yazımı (aynı
            # kırpma aralıkları: gaz [0,1], diğer sürülebilir kanallar [-1,1]).
            if self.engine_count > 1 and _THROTTLE_CHANNEL in table:
                self._write(fdm, "fcs/throttle-cmd-norm", thr_out)
            else:
                table["fcs/throttle-cmd-norm"].set_double_value(
                    0.0 if thr_out < 0.0 else (min(thr_out, 1.0))
                )
            table["fcs/aileron-cmd-norm"].set_double_value(
                -1.0 if a_out < -1.0 else (min(a_out, 1.0))
            )
            table["fcs/rudder-cmd-norm"].set_double_value(
                -1.0 if r_out < -1.0 else (min(r_out, 1.0))
            )
            table["fcs/steer-cmd-norm"].set_double_value(steer)
            if on_ground and s.get("was_airborne"):
                table["fcs/speedbrake-cmd-norm"].set_double_value(
                    1.0 if td_el >= TD_SB_DELAY_S else 0.0
                )
                brake_val = 0.9 if td_el > 1.5 else 0.0
                brake_node = table.get("fcs/brake-cmd")
                if brake_node is not None:
                    brake_node.set_double_value(brake_val)
                else:
                    fdm.set_property_value("fcs/brake-cmd", brake_val)
            elif not s.get("was_airborne"):
                table["fcs/speedbrake-cmd-norm"].set_double_value(0.0)
                brake_node = table.get("fcs/brake-cmd")
                if brake_node is not None:
                    brake_node.set_double_value(0.0)
                else:
                    fdm.set_property_value("fcs/brake-cmd", 0.0)
        else:
            self._write(fdm, "fcs/throttle-cmd-norm", thr_out)
            self._write(fdm, "fcs/aileron-cmd-norm", a_out)
            self._write(fdm, "fcs/rudder-cmd-norm", r_out)
            self._write(fdm, "fcs/steer-cmd-norm", steer)
            if on_ground and s.get("was_airborne"):
                if td_el >= TD_SB_DELAY_S:
                    self._write(fdm, "fcs/speedbrake-cmd-norm", 1.0)
                else:
                    # temas anında süruptör AÇILMAZ: kaldırma kaybı yumuşak ilk
                    # temasa ek g yükleyip 3.0 g eşiğini zorlayabilir (TD_SB_DELAY_S).
                    self._write(fdm, "fcs/speedbrake-cmd-norm", 0.0)
                fdm.set_property_value(
                    "fcs/brake-cmd", 0.9 if td_el > 1.5 else 0.0
                )
            elif not s.get("was_airborne"):
                self._write(fdm, "fcs/speedbrake-cmd-norm", 0.0)
                fdm.set_property_value("fcs/brake-cmd", 0.0)


def _read_state(fdm: Any, failure: dict[str, Any], rng: random.Random) -> dict[str, float]:
    """FDM'den kontrol durumunu okur; sensor_noise arızasına gürültü ekler.

    Gürültü büyüklüğü ``severity`` ile ölçeklenir (şema: 0 = yok etkisi,
    1 = tam şiddet): sigma = kanal ölçeği × severity. Kanal ölçek tablosu
    (KABA sensör modeli; Faz 4'te kanal-bazlı hassasiyetle rafine):

    * hdot 2.0, phi/theta/q 0.01, psi 0.008, beta 0.5, alpha 0.008 —
      mevcut inner-loop kanalları;
    * alt 15.0 ft (baro), vc 2.0 kt (hava verisi) — derinleştirmede eklenen
      outer-loop kanalları: alt_err/hız kararları da bozulur.

    Konum gerçeği (agl, enlem/boylam) bilinçli olarak TEMİZ kalır: temas
    (touchdown) algılaması ve pist sapması ölçümü sensör hatasıyla
    kirletilmez — ölçüm sağlığı ile kontrol gürültüsü ayrıdır.

    Opsiyonel ``gear_up`` (0.0/1.0) W7-C1 anahtarıdır: takım komutu
    (``gear/gear-cmd-norm``) ve konumu (``gear/gear-pos-norm``) yukarıysa
    1.0; ikiz faz-5 takım-yukarı göbek inişi pitch yasasını besler.

    RNG akış hizası: yeni eklenen kanalların (baro/hız) çizimleri mevcut
    kanalların çizim sırasını BOZMAMAK için akışın sonuna alınır — böylece
    eski sensor_noise senaryolarında inner-loop gürültü dizisi birebir
    korunur, yalnız baro/hız kanalları yeni gürültü taşır.
    """

    def g(prop: str) -> float:
        return float(fdm.get_property_value(prop))

    def noisy(v: float, scale: float) -> float:
        if failure.get("type") != "sensor_noise" or scale <= 0.0:
            return v
        return v + rng.gauss(0.0, scale * float(failure.get("severity", 0.0)))

    state = {
        "t": g("simulation/sim-time-sec"),
        "alt": g("position/h-sl-ft"),
        "agl": g("position/h-agl-ft"),  # radyo-altimetre: temiz (temas gerçeği)
        "vt": g("velocities/vt-fps"),
        "vc": g("velocities/vc-kts") * KT2FPS,
        "hdot": noisy(g("velocities/h-dot-fps"), 2.0),
        "phi": noisy(g("attitude/phi-rad"), 0.01),
        "theta": noisy(g("attitude/theta-rad"), 0.01),
        "psi": noisy(g("attitude/psi-rad"), 0.008),
        "p": g("velocities/p-rad_sec"),
        "q": noisy(g("velocities/q-rad_sec"), 0.01),
        "r": g("velocities/r-rad_sec"),
        "nz": g("accelerations/n-pilot-z-norm"),
        "lat": g("position/lat-gc-deg"),
        "lon": g("position/long-gc-deg"),
        "beta": noisy(g("aero/beta-deg"), 0.5),
        "alpha": noisy(g("aero/alpha-rad"), 0.008),
        # Opsiyonel ikiz anahtarı (gear_up): takım komutu ve konumu yukarı
        # ise 1.0. İkiz yalnız faz 5 pitch yasasında (takım yukarı göbek
        # inişi) kullanır; STATE_KEYS zorunlu 10 anahtarını genişletmez.
        "gear_up": 1.0
        if (
            g("gear/gear-cmd-norm") < 0.5
            and g("gear/gear-pos-norm") < 0.5
        )
        else 0.0,
        # W12.1 gerçek yer teması (weight-on-wheels): temiz fizik bayrağı
        # (sensor_noise kirletmez; AGL'den bağımsız tekerlek teması).
        "wow": g(TD_WOW_PROPERTY),
    }
    # Derinleştirme kanalları: baro irtifa + hız gürültüsü (severity ölçekli).
    # Çizimler bilinçli olarak SONDA: mevcut gürültü akışı hizası korunur.
    state["alt"] = noisy(g("position/h-sl-ft"), NOISE_SCALE_BARO_FT)
    state["vc"] = noisy(g("velocities/vc-kts"), NOISE_SCALE_AIRSPEED_KT) * KT2FPS
    return state


def _payload_margin_kg(scenario: dict[str, Any]) -> float:
    """Senaryonun opsiyonel ``payload.margin_kg`` alanını okur/doğrular.

    scenario.schema.json 1.1.0 alanı. ÜRETİCİ SEMANTİĞİ (scenarios/
    generator.py): alan yalnız kütle MTOW üstündeyse yazılır ve değer
    ``round(mass_kg − MTOW, 3)`` OLARAK TÜRETİLİR — yani ``mass_kg``
    marjı ZATEN İÇERİR; marj aşırıyükün türetilmiş beyanıdır, EK YÜK
    DEĞİLDİR. Bu yüzden tüketime kütle EKLENMEZ: ekleme çifte sayımdır
    (ölçüm: m43-000001 13.296 kg'lık senaryo ekleme ile 14.592 kg'a
    çıkar, kaza batışı 4,285 → 7,277 m/s kayar — taban uçuşu bozar).
    Kütle/CG hattı bugün ``mass_kg``'yı birebir taşıdığından marj
    fiziksel olarak zaten manifestedır; bu işlevin görevi alanın
    VARSA tip/aralık sözleşmesini zorlamaktır (negatif veya sonlu
    olmayan değer Türkçe ``ValueError`` ile reddedilir — sessiz
    maskeleme yoktur). Alan yoksa / boşsa dönüş 0,0'dır ve çağrı
    bugünkü davranışla bayt-bayt aynıdır (arka-uyum).
    """
    payload = scenario.get("payload")
    if not isinstance(payload, dict) or "margin_kg" not in payload:
        return 0.0
    margin = float(payload["margin_kg"])
    if not math.isfinite(margin) or margin < 0.0:
        raise ValueError(
            f"payload.margin_kg negatif olamaz ve sonlu olmalı: "
            f"{payload['margin_kg']!r}"
        )
    return margin


def _cg_offset_m(scenario: dict[str, Any]) -> float:
    """Senaryonun ``cg_offset_m`` alanını okur/doğrular (W12.2; metre).

    Şema (scenario.schema.json 1.1.0): "Baz CG'ye göre ileri/geri kayma
    (metre); işaret üretici kuralına göredir". W12.2 işareti:
    **pozitif = CG İLERİ** (JSBSim yapısal X'te negatif yön), negatif = geri.
    Üretici ızgarası −0.05/0/+0.05 m ve MC ±0.05 m üretir.

    * Alan yok / ``None`` / ``bool`` → 0.0 (bool sayı değildir).
    * Sayısal değil (ör. ``"0.05"``), NaN/inf ya da ``|değer| > 0.5 m`` →
      Türkçe ``ValueError`` (sessiz kırpma/yok sayma yok).

    Stok f16 yolunda (``variant is None``) geçerli ama sıfır olmayan değer
    fiziksel olarak uygulanamaz; ``_setup_fdm`` bunu sessizce yok sayar
    (varyant yolu üretim yoludur, geriye uyum korunur).
    """
    raw = scenario.get("cg_offset_m", 0.0)
    if raw is None or isinstance(raw, bool):
        return 0.0
    if not isinstance(raw, (int, float)):
        raise ValueError(f"cg_offset_m sayısal olmalı (metre): {raw!r}")  # noqa: TRY004
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f"cg_offset_m sonlu olmalı (metre): {raw!r}")
    if abs(value) > CG_OFFSET_MAX_M:
        raise ValueError(
            f"cg_offset_m makul sınırı aşıyor: {value!r} m "
            f"(sınır ±{CG_OFFSET_MAX_M} m)"
        )
    return value


def _load_variant_model(fdm: Any, jsbsim: Any, variant: dict[str, Any]) -> None:
    """Self-contained varyant dizinini JSBSim'e yükler: model + reset IC.

    ``export_f16_variant`` çıktısı ``<out_dir>/<model>.xml`` ve
    ``<out_dir>/reset_<model>.xml`` dosyalarıdır; JSBSim motor/system
    bağımlılıklarını uçak XML'inin kendi alt dizinlerinden çözdüğü için
    (doğrulanmış davranış 3) ``set_aircraft_path(<out_dir>)`` +
    ``load_model(<model>, False)`` + ``load_ic("reset_<model>", True)``
    yeterlidir (``xml_export`` raporundaki ``load_recipe`` ile aynı).
    Varyant reset dosyası diskte yoksa stok ``reset00`` adına düşülür.

    Raises:
        RuntimeError: Model dosyası yoksa, ``load_model`` başarısızsa ya da
            IC yüklenemezse (Türkçe mesaj — stok f16'ya düşülmez).
    """
    out_dir = Path(str(variant["out_dir"]))
    model = str(variant["model"])
    aircraft_xml = out_dir / f"{model}.xml"
    if not aircraft_xml.is_file():
        raise RuntimeError(
            f"JSBSim varyant model dosyası bulunamadı: {aircraft_xml} "
            f"(model {model!r})"
        )
    jsbsim_root = Path(str(jsbsim.__file__)).resolve().parent
    fdm.set_root_dir(str(jsbsim_root))
    fdm.set_aircraft_path(str(out_dir))
    loaded = bool(fdm.load_model(model, False))
    if not loaded:
        raise RuntimeError(
            f"JSBSim varyant modeli yüklenemedi: {model!r} (dizin: {out_dir})"
        )
    reset_ic = str(variant.get("reset_ic") or f"reset_{model}")
    if not (out_dir / f"{reset_ic}.xml").is_file():
        reset_ic = "reset00"  # varyant reset'i diskte yoksa stok IC adına düş
    try:
        ic_ok = fdm.load_ic(reset_ic, True)
    except Exception as exc:  # açık Türkçe RuntimeError'a sarılır
        raise RuntimeError(
            f"JSBSim varyant IC yüklenemedi: {reset_ic!r} ({out_dir}): {exc}"
        ) from exc
    if ic_ok is False:
        raise RuntimeError(
            f"JSBSim varyant IC yüklenemedi: {reset_ic!r} ({out_dir})"
        )


def _variant_empty_weight_lbs(fdm: Any, variant: dict[str, Any]) -> float:
    """Varyantın JSBSim boş ağırlığını (lb) ölçer ve tanımla çapraz kontrol eder.

    Değer ``load_ic`` sonrası, ``run_ic`` ÖNCESİ ``inertia/weight-lbs``
    özelliğinden okunur: JSBSim 1.3.3'te tank yakıtı ``run_ic``'e kadar
    ağırlığa katılmaz, dolayısıyla bu değer boş gövde + varsa pointmass'lerdir
    (yakıtsız; doğrulama: example 6400 kg → 14109.5848 lb, çapa 7900 kg →
    17416.5187 lb). Tankları sıfırlayıp ``run_ic`` çağırmak da aynı boş
    ağırlığı verir, ancak ikinci bir ``run_ic`` JSBSim'in iç (özellik
    kataloğunda görünmeyen) durumunu kaydırdığından aynı kütleyle bile farklı
    yörünge üretir (ölçüm: tek ``run_ic`` G 3.7407 vs çift ``run_ic`` G 3.6126,
    aynı 11903 kg toplamda). Bu yüzden kurulum stok akışıyla aynı tek
    ``run_ic`` çağrısını kullanır.

    Tanımdaki ``mass.empty_kg`` (``/ 0.45359237`` ile lb'ye) ile
    ``max(1 lb, %1)`` toleransı içinde eşleşmezse model ile tanım
    çelişiyordur: açık Türkçe ``RuntimeError`` (yanlış kütleyle sessiz uçuş
    yok).
    """
    empty_lbs = float(fdm.get_property_value("inertia/weight-lbs"))
    expected_kg = variant.get("empty_mass_kg")
    if expected_kg is None:  # elle kurulmuş varyant sözlüğü: çapraz kontrol yok
        return empty_lbs
    expected_lbs = float(expected_kg) / 0.45359237
    tolerance = max(1.0, 0.01 * abs(expected_lbs))
    if (
        not math.isfinite(empty_lbs)
        or empty_lbs <= 0.0
        or abs(empty_lbs - expected_lbs) > tolerance
    ):
        raise RuntimeError(
            "JSBSim varyant boş ağırlığı tanımla uyuşmuyor: "
            f"inertia/weight-lbs={empty_lbs:.2f} lb, tanım mass.empty_kg="
            f"{expected_kg} kg (beklenen {expected_lbs:.2f} lb, tolerans "
            f"±{tolerance:.1f} lb)"
        )
    return empty_lbs


def _tank_x_property(index: int) -> str:
    """JSBSim yakıt tankı X konum özelliği (in; yapısal çerçeve).

    JSBSim 1.3.3 kataloğunda 0 indeksi adsız (``propulsion/tank/x-position``),
    1..3 ``propulsion/tank[i]/x-position`` biçimindedir; değer inçtir (stok
    f16: −174.4 in; generated varyantlarda tank X'leri CG çevresinde farklı).
    """
    if index == 0:
        return "propulsion/tank/x-position"
    return f"propulsion/tank[{index}]/x-position"


def _apply_cg_trim(
    fdm: Any,
    delta_m: float,
    *,
    weight_lbs: float,
    fuel_lbs: float,
    int_fuel_lbs: float,
    ext_fuel_lbs: float,
) -> dict[str, Any]:
    """Senaryo ``cg_offset_m`` kaymasını ``cg_trim`` pointmass balastıyla uygular.

    W12.2 fiziksel CG kaydırması (yalnız ``variant`` yolu; çağrı ``cg_offset_m
    != 0`` iken yapılır):

    1. İlk ``run_ic`` sonrası toplam ağırlık ``W`` ve CG ``x_cg`` (in) okunur.
    2. Balast kütlesi ``m_p = min(800 lb, fuel × 0.5)``; yakıttan düşülür
       (önce dış tanklar 2–3, sonra iç tanklar 0–1; her çift yarı yarıya).
       Çıkarılan yakıtın momenti FDM'in kendi tank X konumlarıyla hesaplanır:
       ``M_rem = Σ r_i · x_tank_i`` (stokta tüm tanklar −174.4 in; generated
       varyantta tank X'leri farklıdır — bu yüzden sabit varsayılmaz).
    3. Hedef CG: **pozitif ``delta_m`` = CG İLERİ** → yapısal X'te daha
       negatif: ``x_target = x_cg − delta_m / 0.0254``.
    4. Balast X konumu moment dengesinden (türetme):
       tanklardan m_p yakıt çıkınca toplam ağırlık yine ``W`` kalır;
       ``W·x_target = W·x_cg − M_rem + m_p·x_p`` →
       ``x_p = (M_rem − W·delta_in) / m_p``.
       (Tank çıkarımı ihmal edilseydi klasik ``x_cg − Δ·(W+m_p)/m_p``
       bulunurdu; burada toplam ağırlık sabit tutulduğu ve yakıt belirli bir
       X'ten çıktığı için üstteki tam ifade kullanılır.)
    5. Tank içerikleri + ``inertia/pointmass-weight-lbs[0] = m_p`` +
       ``inertia/pointmass-location-{X,Y,Z}-inches[0]`` yazılır; ikinci
       ``run_ic()`` çağrılır (W12.2: bilinçli ikinci run_ic — yalnız
       cg_offset_m != 0 yolunda; cg=0 tek run_ic bayt-eşit kalır).
    6. Doğrulama: toplam ağırlık ilk değerle ±0.02 lb içinde aynı olmalı
       (tank −m_p, balast +m_p); ``inertia/cg-x-in`` hedeften ±0.05 in
       içinde olmalı. Sapma → Türkçe ``RuntimeError`` (sessiz hata yok).

    Dönüş: ``cg_trim_ballast_lbs``, ``cg_trim_x_in`` (uygulanamadıysa None),
    ``fuel_tank_lbs`` (tanklarda kalan yakıt = fuel − m_p), ``weight_lbs``
    (ikinci run_ic sonrası), ``target_cg_x_in``, ``cg_x_in`` (ölçülen).
    """
    weight_prop = "inertia/pointmass-weight-lbs[0]"
    x_prop = "inertia/pointmass-location-X-inches[0]"
    y_prop = "inertia/pointmass-location-Y-inches[0]"
    z_prop = "inertia/pointmass-location-Z-inches[0]"
    pm_initial = float(fdm.get_property_value(weight_prop))
    if not math.isfinite(pm_initial) or abs(pm_initial) > 1e-6:
        raise RuntimeError(
            "W12.2 cg_trim pointmass[0] hazır değil: beklenen 0 lb, okunan "
            f"{pm_initial!r} lb (varyant XML'inde ilk pointmass 'cg_trim' "
            "olmalı — A3 W12.2 export)"
        )
    x_cg_before = float(fdm.get_property_value("inertia/cg-x-in"))
    if not math.isfinite(x_cg_before):
        raise RuntimeError(
            f"W12.2 başlangıç CG okunamadı: inertia/cg-x-in={x_cg_before!r}"
        )
    m_p = min(CG_TRIM_BALLAST_MAX_LBS, fuel_lbs * 0.5)
    if m_p < 1.0:
        return {
            "cg_trim_ballast_lbs": 0.0,
            "cg_trim_x_in": None,
            "fuel_tank_lbs": float(fuel_lbs),
            "weight_lbs": float(weight_lbs),
            "target_cg_x_in": None,
            "cg_x_in": x_cg_before,
        }
    # Yakıt telafisi: önce dış tanklar (2,3), sonra iç tanklar (0,1); her
    # çift yarı yarıya. m_p <= fuel/2 olduğundan kapasite yeterlidir.
    r_ext = min(ext_fuel_lbs, m_p)
    r_int = m_p - r_ext
    int_new = int_fuel_lbs - r_int
    ext_new = ext_fuel_lbs - r_ext
    if int_new < -1e-9 or ext_new < -1e-9:  # pragma: no cover — savunma
        raise RuntimeError(
            "W12.2 cg_trim yakıt telafisi tank içeriğini negatife düşürdü: "
            f"int={int_new:.3f} lb, ext={ext_new:.3f} lb, m_p={m_p:.3f} lb"
        )
    removed = (r_int / 2.0, r_int / 2.0, r_ext / 2.0, r_ext / 2.0)
    moment_removed = 0.0
    for index, amount in enumerate(removed):
        x_tank = float(fdm.get_property_value(_tank_x_property(index)))
        if not math.isfinite(x_tank):
            raise RuntimeError(
                f"W12.2 tank[{index}] X konumu okunamadı: {x_tank!r} in"
            )
        moment_removed += amount * x_tank
    delta_in = float(delta_m) / M_PER_INCH
    target_cg_x = x_cg_before - delta_in
    x_p = (moment_removed - weight_lbs * delta_in) / m_p
    new_contents = (int_new / 2.0, int_new / 2.0, ext_new / 2.0, ext_new / 2.0)
    for index, amount in enumerate(new_contents):
        fdm.set_property_value(
            f"propulsion/tank[{index}]/contents-lbs", amount
        )
    fdm.set_property_value(weight_prop, m_p)
    fdm.set_property_value(x_prop, x_p)
    fdm.set_property_value(y_prop, 0.0)
    fdm.set_property_value(z_prop, 0.0)
    fdm.run_ic()  # ikinci run_ic: balast + yeni tank dağılımı ağırlığa işlenir
    fdm.set_dt(DT)
    weight_after = float(fdm.get_property_value("inertia/weight-lbs"))
    cg_after = float(fdm.get_property_value("inertia/cg-x-in"))
    if (
        not math.isfinite(weight_after)
        or abs(weight_after - weight_lbs) > CG_TRIM_WEIGHT_TOL_LBS
    ):
        raise RuntimeError(
            "W12.2 cg_trim sonrası ağırlık korunmadı: önce "
            f"{weight_lbs:.4f} lb, sonra {weight_after:.4f} lb (fark "
            f"{weight_after - weight_lbs:+.4f} lb, tolerans "
            f"±{CG_TRIM_WEIGHT_TOL_LBS} lb; balast {m_p:.2f} lb, tank yakıtı "
            f"{fuel_lbs - m_p:.2f} lb)"
        )
    if not math.isfinite(cg_after) or abs(cg_after - target_cg_x) > CG_TRIM_CG_TOL_IN:
        raise RuntimeError(
            "W12.2 cg_trim CG hedefi tutmadı: hedef "
            f"inertia/cg-x-in={target_cg_x:.4f} in (başlangıç "
            f"{x_cg_before:.4f} in, cg_offset_m={float(delta_m):+.4f} m = "
            f"{delta_in:+.4f} in), okunan {cg_after:.4f} in, sapma "
            f"{cg_after - target_cg_x:+.4f} in (tolerans "
            f"±{CG_TRIM_CG_TOL_IN} in)"
        )
    return {
        "cg_trim_ballast_lbs": float(m_p),
        "cg_trim_x_in": float(x_p),
        "fuel_tank_lbs": float(fuel_lbs - m_p),
        "weight_lbs": float(weight_after),
        "target_cg_x_in": float(target_cg_x),
        "cg_x_in": float(cg_after),
    }


def _positive_engine_count(value: Any) -> int | None:
    """Pozitif tam sayı motor sayısı mı? Değilse ``None`` (bool dışlanır)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _fdm_engine_count(fdm: Any) -> int | None:
    """Motor sayısını FDM'den okumayı dener: önce ``propulsion/num-engines``,
    yoksa (JSBSim 1.3.3'te yok; okuma 0.0 döner) özellik kataloğundaki
    ``propulsion/engine[i]/...`` indekslerinin en büyüğünden türetir.
    Sahte FDM'lerde (katalog yok) ``None`` döner.
    """
    getter = getattr(fdm, "get_property_value", None)
    if callable(getter):
        try:
            raw = float(getter("propulsion/num-engines"))
        except (AttributeError, TypeError, ValueError):
            raw = 0.0
        if math.isfinite(raw) and raw >= 1.0:
            return round(raw)
    catalog_fn = getattr(fdm, "get_property_catalog", None)
    if not callable(catalog_fn):
        return None
    try:
        catalog = catalog_fn()
    except Exception:  # noqa: BLE001 — savunmacı FDM yoklaması
        return None
    lines = (
        catalog if isinstance(catalog, (list, tuple, set)) else str(catalog).splitlines()
    )
    indices: list[int] = []
    for line in lines:
        match = re.search(r"propulsion/engine\[(\d+)\]/", str(line))
        if match is not None:
            indices.append(int(match.group(1)))
    if indices:
        return max(indices) + 1
    return None


def _resolve_engine_count(
    aircraft_def: dict[str, Any] | None,
    variant: dict[str, Any] | None,
    fdm: Any,
) -> int:
    """Motor sayısını güvenilir sırayla çözer (W12 D1).

    Sıra: (1) varyant manifesti ``propulsion.count`` (varsa; legacy
    ``export_f16_variant`` ve W11 ``generated`` raporlarının ikisi de yazar) →
    (2) tanım ``engine.count`` → (3) FDM özelliği (``propulsion/num-engines``
    ya da motor indeks kataloğu) → (4) varsayılan 1 (stok f16 tek motor).
    Stok yol (``aircraft_def=None`` ve ``variant=None``) sorgusuz 1 döner —
    eski davranış birebir.
    """
    if variant is None and not isinstance(aircraft_def, dict):
        return 1
    if isinstance(variant, dict):
        manifest = variant.get("manifest")
        if isinstance(manifest, dict):
            propulsion = manifest.get("propulsion")
            if isinstance(propulsion, dict):
                count = _positive_engine_count(propulsion.get("count"))
                if count is not None:
                    return count
    if isinstance(aircraft_def, dict):
        engine = aircraft_def.get("engine")
        if isinstance(engine, dict):
            count = _positive_engine_count(engine.get("count"))
            if count is not None:
                return count
    fdm_count = _fdm_engine_count(fdm)
    if fdm_count is not None:
        return fdm_count
    return 1


def _setup_fdm(
    jsbsim: Any,
    scenario: dict[str, Any],
    variant: dict[str, Any] | None = None,
    *,
    ic_overrides: dict[str, float] | None = None,
) -> tuple[Any, float, float, float, float, float, dict[str, Any] | None]:
    """FDM'yi kurar: model + IC + yakıt enjeksiyonu + başlangıç durumları.

    ``variant=None`` → stok davranış birebir: paket-içi ``f16`` +
    ``reset00`` + ``DRY_LBS=17630 lb`` sabiti. ``variant`` verilmişse
    (``prepare_aircraft_variant`` çıktısı) ``_load_variant_model`` ile
    tanım-bazlı self-contained model yüklenir ve **boş ağırlık JSBSim'den
    ölçülür** (``_variant_empty_weight_lbs`` → ``inertia/weight-lbs``, load_ic
    sonrası/run_ic öncesi; tanımın ``mass.empty_kg`` değeriyle çapraz
    kontrollü). Yakıt
    her iki yolda da tanklarla enjekte edilir (load_ic SONRASI, run_ic
    ÖNCESİ); ``mass_kg`` toplam kütledir ve şema v1.1.0'ın opsiyonel
    ``payload.margin_kg`` alanı bu kütlenİN İÇİNDEDİR (üretici marjı
    ``mass_kg − MTOW`` olarak TÜRETİR — eklenmez, eklenirse çifte sayım;
    bkz. ``_payload_margin_kg``). Buradaki tüketim alanın
    DOĞRULAMASIDIR (negatif/NaN → ValueError); kütle hattı her koşulda
    ``mass_kg`` ile aynıdır — alan yokken de varken de hat birebir
    eskisidir (arka-uyum: marjsız v1.0.0 kayıtları bayt-uyumlu uçar).

    Varyantta kütle kuralı: ``fuel = clamp(mass_kg·2.20462 − empty_lbs,
    MIN_FUEL_LBS, TANK_INT_LBS + TANK_EXT_LBS)`` — böylece toplam uçak
    kütlesi senaryo ``mass_kg``'a eşitlenir (tank kapasitesi/alt yakıt
    sınırı elverdikçe). Kırpma olursa (çok hafif uçak + düşük ``mass_kg``
    → ``min_fuel``; çok ağır ``mass_kg`` ya da tank tavanı → ``max_tank``)
    gerçek toplam JSBSim'den (``inertia/weight-lbs``, run_ic sonrası)
    okunur ve ``mass_info`` sözlüğünde ``mass_clamped``/``mass_clamp``/
    ``mass_delta_kg`` ile açıkça raporlanır. Stok yol (``variant is None``)
    hiç değişmez: ``DRY_LBS``, kırpım ve ``mass_real`` formülü aynıdır;
    ``mass_info`` ``None`` döner.

    W12.2 ``cg_offset_m`` (varyant yolu): senaryo CG kayması metre olarak
    fiziksel uygulanır (pozitif = CG İLERİ → yapısal X'te daha negatif;
    ``target = x_cg − delta_m/0.0254``). Yakıttan ``m_p = min(800 lb,
    fuel × 0.5)`` düşülüp sıfır-kütleli ``cg_trim`` pointmass'ine (indeks 0)
    konur; balast X konumu moment dengesinden ``x_p = (M_rem − W·Δin)/m_p``
    (``M_rem``: tanklardan çıkarılan yakıtın FDM tank X konumlarıyla momenti;
    önce dış tanklar 2–3, sonra iç tanklar 0–1). Toplam ağırlık ``empty+fuel``
    sabit kalır; ikinci ``run_ic`` sonrası ağırlık ±0.02 lb, CG ±0.05 in
    doğrulanır (sapma → Türkçe ``RuntimeError``). ``cg_offset_m == 0`` →
    hiçbir ek yazım/run_ic yoktur (``cg_trim`` 0 kalır; davranış bayt-eşit).
    ``mass_info`` yeni alanları: ``cg_offset_m``, ``cg_trim_ballast_lbs``,
    ``cg_trim_x_in`` (uygulanmadıysa None), ``fuel_tank_lbs`` (= fuel − m_p;
    ``fuel_lbs`` balast dâhil eski anlamı korur). Stok f16 yolunda
    (``variant is None``) geçerli sıfır-dışı ``cg_offset_m`` fiziksel olarak
    uygulanamaz ve sessizce yok sayılır (üretim yolu varyanttır; stok geriye
    uyum korunur).
    Dönen değerler: fdm, psi0, lat0, lon0, gerçek kütle (kg), kütle kesri
    [0,1], varyant kütle bilgisi (stokta None).
    """
    cg_offset_m = _cg_offset_m(scenario)  # W12.2: doğrula (stokta yok sayılır)
    fdm = jsbsim.FGFDMExec(None)  # None = tekerleğin paket-içi veri kökü
    fdm.set_debug_level(0)  # model yükleyici dökümünü susturur
    if variant is None:
        fdm.load_model("f16")
        fdm.load_ic("reset00", True)  # 2. arg zorunlu; True = stored path
    else:
        _load_variant_model(fdm, jsbsim, variant)
    if ic_overrides:
        # W12 D2 parça koşumu (segments.py): başlangıç IC'sini (irtifa/hız/
        # gamma vb.) run_ic ÖNCESİ yazar; tek run_ic çağrısı korunur (ikinci
        # run_ic JSBSim iç durumunu kaydırır — bkz. _variant_empty_weight_lbs).
        for prop, value in ic_overrides.items():
            fdm.set_property_value(str(prop), float(value))
    _ = _payload_margin_kg(scenario)  # şema 1.1.0: varsa doğrula (nötr tüketim)
    mass_kg = float(scenario["mass_kg"])
    target_lbs = mass_kg * 2.20462
    tank_capacity_lbs = TANK_INT_LBS + TANK_EXT_LBS
    if variant is None:
        empty_lbs = DRY_LBS  # stok sabit: davranış birebir (v1 taban çizgisi)
    else:
        # Varyantın boş ağırlığı tanımdan farklı olabilir (ör. example 6400 kg
        # vs stok 17630 lb): toplam kütle senaryo mass_kg'a eşitlensin.
        empty_lbs = _variant_empty_weight_lbs(fdm, variant)
    raw_fuel_lbs = target_lbs - empty_lbs
    fuel = _clamp(raw_fuel_lbs, MIN_FUEL_LBS, tank_capacity_lbs)
    int_fuel = min(fuel, TANK_INT_LBS)
    ext_fuel = max(0.0, fuel - TANK_INT_LBS)
    fdm.set_property_value("propulsion/tank[0]/contents-lbs", int_fuel / 2.0)
    fdm.set_property_value("propulsion/tank[1]/contents-lbs", int_fuel / 2.0)
    fdm.set_property_value("propulsion/tank[2]/contents-lbs", ext_fuel / 2.0)
    fdm.set_property_value("propulsion/tank[3]/contents-lbs", ext_fuel / 2.0)
    fdm.run_ic()  # IC'leri duruma işler; olmadan okumalar çöp kalır
    fdm.set_dt(DT)
    psi0 = float(fdm.get_property_value("attitude/psi-rad"))
    lat0 = float(fdm.get_property_value("position/lat-gc-deg"))
    lon0 = float(fdm.get_property_value("position/long-gc-deg"))
    mass_info: dict[str, Any] | None = None
    if variant is None:
        mass_real = (DRY_LBS + fuel) * 0.45359237
    else:
        weight_lbs = float(fdm.get_property_value("inertia/weight-lbs"))
        expected_total_lbs = empty_lbs + fuel
        if (
            not math.isfinite(weight_lbs)
            or weight_lbs <= 0.0
            or abs(weight_lbs - expected_total_lbs)
            > max(1.0, 1e-4 * expected_total_lbs)
        ):
            raise RuntimeError(
                "JSBSim varyant toplam ağırlığı yakıt enjeksiyonuyla uyuşmuyor: "
                f"inertia/weight-lbs={weight_lbs:.2f} lb, beklenen "
                f"{expected_total_lbs:.2f} lb (boş {empty_lbs:.2f} + yakıt "
                f"{fuel:.2f})"
            )
        cg_trim_ballast_lbs = 0.0
        cg_trim_x_in: float | None = None
        fuel_tank_lbs = fuel
        if cg_offset_m != 0.0:
            # W12.2: CG kayması yalnız varyant yolunda ve sıfır-dışı değerde;
            # ikinci run_ic yalnız burada çağrılır (cg=0 tek run_ic bayt-eşit).
            cg_result = _apply_cg_trim(
                fdm,
                cg_offset_m,
                weight_lbs=weight_lbs,
                fuel_lbs=fuel,
                int_fuel_lbs=int_fuel,
                ext_fuel_lbs=ext_fuel,
            )
            weight_lbs = float(cg_result["weight_lbs"])
            cg_trim_ballast_lbs = float(cg_result["cg_trim_ballast_lbs"])
            cg_trim_x_in = cg_result["cg_trim_x_in"]
            fuel_tank_lbs = float(cg_result["fuel_tank_lbs"])
            # İkinci run_ic IC'yi yeniden uygular: konum/psi'yi tazele.
            psi0 = float(fdm.get_property_value("attitude/psi-rad"))
            lat0 = float(fdm.get_property_value("position/lat-gc-deg"))
            lon0 = float(fdm.get_property_value("position/long-gc-deg"))
        mass_real = weight_lbs * 0.45359237
        clamp: str | None = None
        if raw_fuel_lbs < MIN_FUEL_LBS:
            clamp = "min_fuel"
        elif raw_fuel_lbs > tank_capacity_lbs:
            clamp = "max_tank"
        mass_info = {
            "empty_mass_kg": empty_lbs * 0.45359237,
            "empty_mass_lbs": empty_lbs,
            "fuel_lbs": fuel,
            "target_mass_kg": mass_kg,
            "target_mass_lbs": target_lbs,
            "mass_actual_kg": mass_real,
            "mass_actual_lbs": weight_lbs,
            "mass_delta_kg": mass_real - mass_kg,
            "mass_clamped": clamp is not None,
            "mass_clamp": clamp,
            "cg_offset_m": float(cg_offset_m),
            "cg_trim_ballast_lbs": cg_trim_ballast_lbs,
            "cg_trim_x_in": cg_trim_x_in,
            "fuel_tank_lbs": fuel_tank_lbs,
        }
    mass_frac = _clamp((mass_real - 8000.0) / (13900.0 - 8000.0), 0.0, 1.0)
    return fdm, psi0, lat0, lon0, mass_real, mass_frac, mass_info


def _eval_gate(
    phase: int,
    s: dict[str, float] | None,
    m: dict[str, Any],
    *,
    alt_targets: tuple[float, ...] | None = None,
) -> dict[str, Any]:
    """Faz kapanırken A3 kapısını kaba değerlendirir (Gen-0 izlemesi).

    hdot tabanlı kapılar faz-ortalaması kullanır: tek-örnek gürültü
    kırılganlığı olmasın (phugoid ortalaması kapıyı adil ölçer). INIS
    kapısı temas anı batışını kullanır: ``m["td_sink"]`` — temas öncesi
    ~0,2 sn pencere ortalaması; değer ve eşik ft/s biriminde tutarlıdır
    (kapı adındaki "fpm" yalnızca A3'ten kopya etikettir). ``alt_targets``
    W10'da senaryo profilinden gelir (varsayılan: modül sabiti).
    """
    h_mean = m.get("h_mean")
    alt_ref = ALT_TARGETS if alt_targets is None else alt_targets
    gates: tuple[tuple[str, Any, float], ...] = (
        ("lateral_dev < 15 ft", lambda: m.get("cross_max"), 4.57),
        ("vspeed > 500 fpm", lambda: h_mean, 8.33),
        (
            "alt_dev < 200 ft",
            lambda: (abs(s["alt"] - alt_ref[2]) if s else None),
            200.0,
        ),
        ("sink_rate < 3000 fpm", lambda: (-h_mean if h_mean is not None else None), 50.0),
        ("glim_slip < 5 deg", lambda: (abs(s["beta"]) if s else None), 5.0),
        (
            "sink_rate < 600 fpm",
            lambda: (m["td_sink"] / FPS2MS if m["touched"] else None),
            10.1,
        ),
    )
    name, fn, threshold = gates[phase]
    value = fn()
    if phase == 1:  # tırmanış kapısı yönü: büyüktür
        passed = value is not None and value >= threshold
    else:
        passed = value is not None and value <= threshold
    return {
        "phase": FULL_MISSION[phase].name,
        "gate": name,
        "value": None if value is None else round(value, 3),
        "threshold": threshold,
        "passed": bool(passed),
    }


def _touchdown_step(
    agl_ft: float,
    prev_agl_ft: float | None,
    hdot_fps: float,
    prev_win_sink_ms: float | None,
    dt: float,
) -> bool:
    """Adım-bazlı temas kararı (W4 plan §2a Değişiklik 2 — üç koşullu kural).

    Eski kural tek eştikti (``agl < 5.6``); iki kırılganlığı vardı: (1) takım
    yüksekliğinde sink≈0 kilitlenmesinde uçak asılı kaldığından bant ASLA
    kesilmezdi (temas görünmezdi), (2) tek örnekli eşiğin fiziksel doğrulaması
    yoktu. Yeni kural her fizik adımını üç koşulla değerlendirir:

    * (a) AGl bant eşiği: ``agl < TD_TOUCHDOWN_AGL_FT`` (5.6 ft) — klasik
      sıkışma yolu, eşik değeri birebir korunur;
    * (b) |ΔAGl| makul adım: adımın AGL değişimi ``TD_STEP_CAP_FT``'yi aşamaz
      (çözücü gliçi sahte temas üretmez). Kilitlenme koruması: uçak bant
      üstü ``TD_FLOAT_BAND_TOP_FT`` bandında ve banda ``TD_CREEP_MIN``,
      ``TD_CREEP_MAX`` (ft/s) aralığında GERÇEKten yaklaşan adımlarla iniyorsa
      ("banta ~0,1 ft/s inen adım") temas sayılır; buna karşılık m44-000001/2
      tipi ~0.01 ft/s'lik ASILI hover kapanma hızının altında kaldığından
      temas SAYILMAZ (kalıntı ``no_touchdown_float``'tır; A5 hız yasasının
      işidir);
    * (c) hız vektörü yer-yönlü: dikey hız aşağı bileşende olmalı
      (``hdot <= 0``). Sıçrama (bounce) anı tek-örnek istisnası: bir önceki
      pencere örneği aşağı-yönlüyse (``prev_win_sink_ms > 0``) temas yine
      sayılır — takım sıkışıp geri sekilen ilk adım kaybolmaz.

    Args:
        agl_ft: Adım sonu radyo-altimetre yüksekliği (ft; temiz kanal).
        prev_agl_ft: Bir önceki fizik adımının agl değeri (ilk adımda None).
        hdot_fps: Adım sonu dikey hız (ft/s; negatif = alçalma).
        prev_win_sink_ms: Temas penceresinin son örneği (m/s, aşağı pozitif);
            pencere boşsa None.
        dt: Adım süresi (sn; kapanma hızı birimi için).

    Returns:
        bool: Bu adım temas mı?
    """
    d_agl = 0.0 if prev_agl_ft is None else agl_ft - prev_agl_ft
    if abs(d_agl) > TD_STEP_CAP_FT:  # (b) makul-adım üst sınırı
        return False
    earthward = hdot_fps <= 0.0 or (
        prev_win_sink_ms is not None and prev_win_sink_ms > 0.0
    )
    if agl_ft < TD_TOUCHDOWN_AGL_FT:  # (a) bant eşiği + (c)
        return earthward
    if prev_agl_ft is None or dt <= 0.0:  # kapanma hızı tanımsız
        return False
    closing_ft_s = max(0.0, -d_agl) / dt
    return (
        agl_ft < TD_FLOAT_BAND_TOP_FT
        and TD_CREEP_MIN_FT_S <= closing_ft_s <= TD_CREEP_MAX_FT_S
        and hdot_fps < 0.0
    )


class _TelemetryWriter:
    """100 Hz telemetri CSV yazarı (düşük-örneklemeli satır tamponu)."""

    _HEADER = (
        "t_s,phase,alt_ft,agl_ft,vc_kt,vt_fps,hdot_fps,"
        "theta_rad,phi_rad,psi_rad,nz,cross_m\n"
    )

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = path.open("w", encoding="utf-8", newline="")
        self._fh.write(self._HEADER)
        self.rows = 0

    def write(self, row: list[float]) -> None:
        """Tek telemetri satırını yazar ve satır sayacını artırır."""
        self._fh.write(",".join(f"{value:.4f}" for value in row) + "\n")
        self.rows += 1

    def finalize(
        self, twin_mode: str, twin_stub: bool, twin_fault: bool
    ) -> None:
        """CSV meta satırını (ikiz modu + kilit bayrakları) yazıp kapatır.

        Meta satırı veri satırlarının sonuna eklenir; ``#`` önekiyle
        başladığından CSV okuyucuları tarafından yorum satırı sayılır.
        """
        self._fh.write(
            f"# meta twin_mode={twin_mode} twin_stub={twin_stub} "
            f"twin_fault={twin_fault} data_rows={self.rows}\n"
        )
        self._fh.close()


def _landing_grace_active(
    m: dict[str, Any],
    last_s: dict[str, float] | None,
    t: float,
    *,
    mission_end_s: float = MISSION_END_S,
    hdot_lpf: float | None = None,
) -> bool:
    """Görev sonu (``MISSION_END_S``) sonrasında iniş ek süresi açık mı?

    W9 düzeltmesi: görev sim süresi 760 sn'de sabit bitiyordu ve stok f16
    teması 758,9 sn'ye sıkışmıştı. Varyant tanımla uçak 760 sn'de hâlâ kısa
    finâlde (ör. 94 ft AGL, 12 ft/s alçalma) ise ~8 sn sonra güvenle temas
    edecekken ``no_touchdown_float`` alıyordu. Ek süre yalnız şu koşullarda
    açıktır: ``t < mission_end_s + LANDING_GRACE_S``, son faz (INIS) aktif,
    go-around / temas / kaza yok, son ölçülen durumda AGL ≤
    ``LANDING_GRACE_MAX_AGL_FT`` ve alçalma trendi. Aksi hâlde görev eskisi
    gibi ``mission_end_s``'de biter; ``t < mission_end_s`` olan tüm uçuşlar
    bayt-bayt değişmez.

    W10 hover/grace: ``hdot_lpf`` verilmişse (run_flight LPF'li hdot'u
    geçirir) alçalma koşulu ``hdot_lpf < LANDING_GRACE_HDOT_FPS`` olur —
    5,7 ft AGL'de sensor_noise hdot gürültüsüyle (hdot≈0) asılı kalan
    uçakta grace kapanıp görev erken bitmez. ``hdot_lpf=None`` (varsayılan;
    eski çağrılar/testler) eski katı ``hdot < 0`` koşulunu birebir korur.

    W12.1 iniş penceresi (kullanıcı bulgusu — doğru hızla inen aday 760 sn'de
    kesiliyordu): pencere ``LANDING_GRACE_S = 60 sn``, ``MAX_AGL = 1500 ft``
    ve ``HDOT = +2,0 ft/s`` (hafif balloon/flare yüzmesi de grace'i açık
    tutar). Üst sınır süreli kalır: 760 + 60 = 820 sn'de (go-around yoksa)
    grace kapanır ve havada asılı kalan "float" aday yine
    ``no_touchdown_float`` alır.
    """
    descending = (
        last_s is not None
        and (
            last_s["hdot"] < 0.0
            if hdot_lpf is None
            else hdot_lpf < LANDING_GRACE_HDOT_FPS
        )
    )
    return (
        t < mission_end_s + LANDING_GRACE_S - 1e-9
        and m["phase_idx"] == N_PHASES - 1
        and not m["go_around"]
        and not m["touched"]
        and not m["crashed"]
        and last_s is not None
        and last_s["agl"] <= LANDING_GRACE_MAX_AGL_FT
        and descending
    )


def run_flight(
    scenario: dict[str, Any],
    autopilot_def: dict[str, Any] | None = None,
    *,
    telemetry_path: Path | None = None,
    use_twin_commands: bool = False,
    cruise_speedup: float = 1.0,
    aircraft_def: dict[str, Any] | None = None,
    _segment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tek senaryoyu gerçek JSBSim koşumuyla uçurur; ham metrikleri döndürür.

    Akış: FDM kurulumu (stok ``f16`` + ``reset00``; ``aircraft_def``
    verilmişse tanım-bazlı varyant modeli + ``reset_<model>``) + yakıt
    enjeksiyonu → 120 Hz fizik döngüsü (PX4Twin komut kararı + Gen-0 taban
    otopilotu + rüzgâr/arıza enjeksiyonu + çarpma/dokunma algılama) → faz
    kapı izlemesi → sonuç eşleme. Dönüş sözlüğü ``runner.summarize``
    girdileriyle uyumlu ham alanlar taşır: ``outcome``, ``reasons``
    (``failure_reasons`` hammaddesi; W4'te ``NEW_FAILURE_REASONS`` üçlüsünü
    de üretir), ``max_g``, ``max_g_flight``, ``max_g_land``,
    ``crash_cause`` (W10), ``sink_rate_ms``, ``tailstrike``,
    ``runway_deviation_m``, ``recovery_time_s``, temas gerçekleştiyse şema
    1.2.0 ``touchdown`` bloğu; artı izleme alanları (``aircraft_id``,
    ``gates``, ``phase_times``, ``td_*``, ``dive_vc_kt``, ``twin_mode``,
    ``twin_stub``, ``twin_fault``, ``wall_s`` ...). ``aircraft_def``
    verildiyse ``aircraft_variant`` bloğu (model, def hash, önbellek
    isabeti, export süresi, aero-scaling/motor-yaması kanıtı) ve
    ``flight_result``'ta ``aircraft_model``/``aircraft_def_hash`` eklenir.

    W10 özet alanları (additive; telemetri/CSV değişmez): ``max_g_flight``
    eski 100 Hz tüm-uçuş maksimumu; ``max_g_land`` temas ±0,5 sn
    penceresindeki 120 Hz ``land_nz`` maksimumu (temas yoksa None);
    ``max_g`` = max(``max_g_flight``, ``max_g_land``) — hard_landing eşiği
    (``land_nz > 3,0``) ile özet G aynı ölçümden gelir. ``crash_cause``
    kaza nedenidir (``sink>6`` / ``roll>25`` / ``nz>9`` / ``early_touch`` /
    ``solver``; kaza yoksa None). Profil bağlama: ``scenario["phases"]``
    (name/duration_s/altitude_ft/speed_kt) FULL_MISSION'dan farklıysa faz
    irtifa/hız hedefleri ve statik süreleri plandan gelir; ``PX4Twin`` ve
    ``_BaselineAutopilot`` bu hedefleri kullanır (aynıysa/yoksa eski yol
    bayt-bayt korunur). Hover/grace (W12.1 iniş penceresi): iniş ek süresi
    ``LANDING_GRACE_S = 60 sn``, ``LANDING_GRACE_MAX_AGL_FT = 1500 ft`` ve
    LPF'li hdot < ``LANDING_GRACE_HDOT_FPS`` (+2 ft/s) koşullarıyla açıktır
    (üst sınır 760 + 60 = 820 sn); taban flare servosu hdot'ı τ = 0,15 sn
    LPF'den geçirir. Temas algılama gerçek tekerlek teması (``gear/wow``)
    OR mevcut AGL/batış kuralıdır (``_touchdown_step``).

    Tanım-bazlı model (``aircraft_def``; B1): verilmezse (``None``) davranış
    eski stok f16 ile birebir aynıdır. Sözlük verilmişse
    ``prepare_aircraft_variant`` ile ``export_f16_variant`` çıktısı
    (parametrik ``<metrics>``, kütle/CG, iniş takımı, VLM aero ölçekleme,
    uygulanabilirse motor yaması) önbellekten/export'tan hazırlanır ve
    JSBSim'e yüklenir; export/şema hatası stok f16'ya düşmez, açık Türkçe
    ``ValueError``/``RuntimeError`` fırlatır.

    Batış tanımı (``sink_rate_ms``; flight_summary şeması: "yaklaşma/iniş
    anındaki maksimum alçalma hızı"): **temas anı dikey hızı** — yerle
    temas etmeden hemen önceki ``TD_WINDOW_S`` (0,2 sn = 24 fizik adımı)
    penceresinin ortalama dikey hızı; **m/s, aşağı pozitif**. Tek-örnek
    değildir (gürültü kırılganlığı yok); temas adımının kendisi hariç
    tutulur (takım sıkışma sivri uçusu pencereyi kirletmesin). Uçuşun
    faz-4+ dalış zirvesi ayrı bir izleme alanıdır (``dive_sink_ms``) ve
    sözleşme alanına AKMAZ — eski kayıtta ikisinin ``sink_rate_ms`` adı
    altında karışması, aynı davranışta "batış"ın 10-100× farklı
    raporlanmasının kök nedeniydi.

    Go-around = yarı başarı (plan.md §2 karar 9): INIS fazında enine-iz
    sapma ``GA_DEVIATION_M``'i aşarsa ya da glide yolu kararsızsa — flare
    penceresinde (``GA_FINAL_AGL_FT`` altı) pencere batışı ``GA_SINK_MS``'i
    aşar veya hız ``GA_MIN_SPEED_KT``'nin altına iner; karar tabanı
    ``GA_MIN_AGL_FT``'in üstünde ve kalan gaz kapasitesi
    ``GA_MIN_THRUST_CAP``'in üstünde — otopilot ``GO_AROUND_DURATION_S``
    (W10: 20 sn) boyunca G-sınırlı güvenli tırmanışa döner (hız kesme önce:
    >200 kt'ta gaz kısılır + süruptör açılır + burun hızla azaltılır; nz
    geri beslemesi çekilişi ~3,5 g altında tutar; takım/süruptör geri) ve
    uçuş temas olmadan ``partial_success`` ile kapanır. Go-around, kaza/sert iniş yollarının İKAMESİ DEĞİLDİR:
    karar tabanının altında veya itkisi yetmeyen uçuşta go-around
    DENENMEZ (normal iniş/kaza yolu), tırmanışta yere temas go-around'u
    bozar (takım geride: kaza), itki yoksa tırmanış gerçekleşmez — normal
    failure yolu sürer. Tırmanış→devre→yeniden yaklaşma YOKTUR (KABA
    kural; karar 9'un "nihai hâlâ iniş zorunlu" şartı Faz 4'te rafine
    edilir). Go-around penceresinde taban otopilot yetkiyi devralır:
    ``real`` modda ikiz komutları tüketilmez (güvenlik önceliği; ikiz-GA
    el sıkışması Faz 4'te).

    W4 dürüst telemetri (plan §2a): (1) **G dürüstleşmesi** — eski
    ``AGL > 100 ft`` nz muafiyeti KALDIRILDI; tüm fazlardaki pilot yükü
    özet ``max_g``'ye sayılır. Ölçüm kafesi 100 Hz'dir ve CSV ``nz``
    kolonuyla BİREBİR aynı adımları kullanır (``g_acc``/``tele_acc`` aynı
    birikim kuralı; telemetri istenmese de kafe etkindir) — özet max_g
    CSV çapraz testinde tanım gereği özdeştir (1e-9 kanıtı); değer
    telemetri kanalı hassasiyetinde (4 ondalık) raporlanır. Yapısal aşım
    (nz > 9) denetimi her fizik adımındadır (120 Hz). (2) **Temas
    algılama** — tek eşik yerine adım-bazlı üç koşul
    (``_touchdown_step``): bant eşiği (5.6 ft) + makul adım (|ΔAGl| üst
    sınırı; kilitlenmede banda ~0.1 ft/s yaklaşan adım temas sayılır,
    asılı hover sayılmaz) + yer-yönlü hız vektörü. Flare latch/sıfırlama
    mantığı değişmeden korunur. Temas anı ölçümü şema 1.2.0'ın opsiyonel
    ``touchdown`` bloğuna (agl_ft, sink_ms, vc_kt, timestamp) yazılır.
    (3) **Kalıntı reason'ları** — ``NEW_FAILURE_REASONS`` (canonical
    üçlü): temassız-bitmiş → ``no_touchdown_float``, GA'ya kaçış →
    ``goaround_abort``, 600+ kt dalış (ALCALMA'dan itibaren
    ``dive_vc_kt``) → ``shear_energy_unmanaged``; ``full_success`` asla
    reason taşımaz.

    Arıza enjeksiyonları (plan.md §2 karar 4 — derinleştirilmiş; hepsi
    yalnız iç süreç + mevcut alan değerleri, şema donuktur):

    * ``engine``: ani %0 kesme değil F100 sınıfı spool-down — itki
      ``ENGINE_SPOOL_TAU_S`` zaman sabitiyle arıza anından itibaren ~3-6
      sn içinde kalıntıya (``1 - severity``, taban %5) söner; restart yok.
      **Kapsam (W12 D1):** varsayılan **tek motor kaybıdır** — çok motorlu
      uçakta (``engine_count > 1``) yalnız ``engine[0]`` kalıntıya söner,
      diğer motor(lar) komut edilen gazda kalır (asimetrik itki); tek
      motorlu uçakta (``engine_count == 1``) davranış eskisiyle aynıdır
      (tek motor = toplam kayıp). Eski "toplam itki kaybı" davranışı
      senaryo ``failure`` sözlüğünde opsiyonel ``engine_scope: "all"``
      (ya da ``scope: "all"``) alanıyla seçilir; alan şema sözleşmesinde
      henüz yoktur, ``flight.py`` yalnız ``failure.get`` ile okur (A5 şema
      notu: ``failure`` nesline opsiyonel ``engine_scope`` enum
      ``["single", "all"]``, varsayılan ``"single"``). **İkiz modu (W12.6):**
      tek motorlu uçakta ikiz gaz komutu da kalan itki tavanı
      ``thr_limit = THR_MIL × decay`` ile kısılır (``_twin_failure_overlay``;
      flare'deki taban gaz devri dâhil) — arıza ``failure_phase``
      başlangıcından itibaren etkilidir ve ikiz komutu tarafından
      maskelenmez. Çok motorluda arızalı motor(lar)ın gazı ikiz komutunda da
      ``_write`` fan-out'unda ``_engine_fail_decay`` ile ölçeklenir.
    * ``flap_gear``: mekanik süreç — severity ≥ 0.5'te kol arıza anındaki
      konumda DONAR (takım yukarıda kalır), 0.3-0.5 bandında takım uzaması
      2-4 sn rampaya yayar, ≤ 0.3'te normal. Flap (TEF) f16 modelinde
      harici komutsuzdur (``drivable=False``, gear-wow ile otomatik
      planlanır) — kilitlenme mekanik kol (gear-cmd) üzerinden modellenir.
    * ``cg_shift``: ani sıçrama değil ``CG_SHIFT_TAU_S`` zaman sabitli
      üstel rampa; büyüklüğün tamamı senaryodan gelir (0.08 × severity).
      **İkiz modu (W12.6):** taban yoldaki elevator bias terimi
      ``0.08 × severity × (1 − exp(−(t − failure_t)/CG_SHIFT_TAU_S))``
      (işaret dâhil) son FDM elevator komutuna eklenir — ikiz elevator
      komutu da (``flare_authority="twin"`` dâhil) bu terimi taşır; taban
      flare servosu devraldığında terim zaten filtrelenmiş komutun içindedir.
    * ``sensor_noise``: gürültü büyüklüğü ``severity`` ile ölçeklenir
      (kanal tablosu ``_read_state``'te); konum gerçeği temiz kalır.

    Seyir sıkıştırma (``cruise_speedup``; plan.md §10 revize notu — "seyir
    fazı sim-süre kısaltması" bütçe kolu): 1.0'dan büyük değerlerde SEYIR
    fazının fizik adımı ``DT × cruise_speedup``'a büyütülür (``fdm.set_dt``)
    ve fazdan çıkışta taban dt'ye dönülür; faz sınırına kalan süre kadar
    kısmi adımla tam inilir (yumuşak geçiş). Diğer fazların adımları ASLA
    değişmez; otopilotun süre-bağımlı bileşenleri (alçak geçiren ``tau``,
    enine-iz türevi, pitch slew oranı) adım süresiyle ölçeklenir — kontrol
    döngüsünün fiziksel oranları faz içinde korunur. ``cruise_speedup=1.0``
    taban çizgisidir: fdm'in dt'sine hiç dokunulmaz, davranış birebir.
    Politika: **Tier-1 hız, Tier-2 doğruluk** — sıkıştırmanın uyarlama
    etkisi Tier-2 (gerçek PX4 SITL) doğrulamasında silinir.

    İkiz modu (Gen-0 v1 taban çizgisi varsayılandır, davranış değişmez):

    * ``use_twin_commands=False`` → ``twin_mode="fallback"``: ikiz yalnızca
      100 Hz prob olarak çağrılır, dönüşü YOK SAYILIR; komutları Gen-0 taban
      otopilotu üretir (v1 davranışı birebir).
    * ``use_twin_commands=True`` → ``twin_mode="real"``: ikiz HER fizik
      adımında çağrılır ve dönüşü tüketilir; döndürülen her kanal
      ``_write`` ile fdm'e yazılır (kanal dışı adım ``KeyError``). Boş/None
      dönüşte o adım taban otopilotla geçer (hibrit). ``NotImplementedError``
      (stub ikiz) veya ``ValueError`` (ikiz hesap hatası) durumunda ikiz
      kalıcı olarak kilide alınır ve kalan uçuş taban otopilotla sürer —
      ``twin_stub`` / ``twin_fault`` bayrakları kayda geçer. Motor
      çalıştırma, iniş takımı ve fren ev sahipliği her iki modda tabandadır.
      Flare yetki devri (v1.1 flare): flare penceresinde (AGl-birincil
      latch açık, temastan önce) taban batış-servosunun filtreli elevator
      komutu VE taban yasasının rölanti gaz komutu ikiz komutlarından
      SONRA ilgili kanallara yeniden yazılır — ikiz pitch/gaz yasalarının
      batış-hedefli flare hattı yoktur; devri olmadan gerçek modda her
      iniş ~2,0 m/s temasa oturup hard_landing üretir (ölçüm: gen1_run
      m44 üçlüsü), yalnız elevator devriyle ise takım yüksekliğinde
      güçlü süzülmede kalıp temasa geçemez (ölçüm: m44-000000/2). Yatay
      kanal ve süruptör ikizde kalır (sapma koruması kesilmez);
      go-around penceresinde devir YOKTUR ve flare kapısı GA'da açılmaz.
      **W12 D2 flare yetkisi bayrağı:** ``autopilot_def["flare_authority"]``
      (tam dizge, büyük/küçük harf duyarsız) ``"twin"`` ise flare
      penceresinde taban servo devri YAPILMAZ: ikizin ``_flare_law`` elevator
      komutu + ikiz gaz yasası FCS'e gider (doygunluk muhasebesi de ikiz
      komutlarını ölçer; A2 sentezi üretir). Bayrak yoksa/başka değerse
      yukarıdaki taban servo fallback'i bayt-eşit korunur. **W12.6 arıza
      katmanı:** ikiz komutları yazılmadan önce ``_twin_failure_overlay``
      uygulanır (tek motorlu ``engine`` gaz tavanı, ``cg_shift`` elevator
      bias'ı); flare yetki devri yazımları arıza etkisini korur (taban
      flare elevator'ı bias'ı zaten içerir, taban flare gazı tavanla
      kısılır) ve ``control_saturation_frac`` FDM'e fiilen yazılan değeri
      ölçer. ``use_twin_commands=False`` (fallback) ve arızasız uçuşlar
      bayt-eşittir; go-around penceresinde ikiz komutları tüketilmez ve
      taban otopilotun arıza uygulanmış komutları geçerlidir.

    W12 D2 özet alanları (``result``; ``runner.summarize`` ile özete taşınır):
    ``fuel_used_kg`` (başlangıç−bitiş yakıt, kg), ``distance_nm`` (görev yer
    izi, nm; temiz lat/lon adım toplamı), ``fuel_per_nm_kg`` (kg/nm; mesafe ≤0
    → None), ``td_speed_error_kt`` (temas hızı − 150 kt; temas yoksa None),
    ``speed_track_rms_kt`` / ``alt_track_rms_ft`` (hava fazları 1–5, temas
    öncesi; hız için **TAS (``vt``) − sürekli faz rampası** — her fazda önceki
    faz hedefinden (``spd[k−1]``) faz hedefine (``spd[k]``) doğrusal referans
    rampası; otopilot faz hız hedeflerini TAS olarak uygular; irtifa için
    ``phases`` irtifa hedefleri; RMS), ``control_saturation_frac``
    (etkin elevator/aileron/rudder |komut| ≥ 0.98 ya da gaz ≤ 0.02 / ≥ 0.98
    olan kontrol adımı oranı), ``landing_distance_m`` (temas noktasından
    rollout sonuna yatay mesafe, m; temas yoksa None — A4 Pareto "iniş
    mesafesi").

    Args:
        scenario: scenario sözleşmesi kaydı (wind/mass_kg/failure alanlı).
        autopilot_def: autopilot_def sözleşme sözlüğü; None ise
            ``DEFAULT_AUTOPILOT_DEF`` kullanılır.
        telemetry_path: verilirse 100 Hz düşük-örneklemeli CSV yazılır ve
            ``flight_result`` kaydı (şema uyumlu) sonuç sözlüğüne eklenir.
        use_twin_commands: True → ikiz komutları tüketilir (``real`` mod);
            False → taban otopilot sürer (``fallback`` mod, varsayılan).
        cruise_speedup: SEYIR fazı fizik adımı çarpanı (≥ 1.0 sonlu sayı;
            1.0 = sıkıştırma yok, taban çizgisi). 2/4/8 ölçümlü kademeler;
            diğer fazlara dokunmaz.
        aircraft_def: ``aircraft_def`` sözleşme sözlüğü; ``None`` (varsayılan)
            → paket-içi stok ``f16`` + ``reset00`` (v1 davranışı birebir).
            Verilirse tanım-bazlı parametrik JSBSim varyantı üretilir/yüklenir
            (bkz. ``prepare_aircraft_variant``); hata stok modele düşmez.

    Returns:
        dict: Ham uçuş metrikleri; ``flight_result`` yalnızca telemetri
        istendiğinde bulunur (``aircraft_id`` stokta ``"f16"``, varyantta
        ``definition.aircraft_id``; varyantta ``aircraft_model`` +
        ``aircraft_def_hash`` eklenir).
    """
    if not math.isfinite(cruise_speedup) or cruise_speedup < 1.0:
        raise ValueError(
            "cruise_speedup 1.0 veya üzeri sonlu bir sayı olmalı; "
            f"gelen: {cruise_speedup!r}"
        )
    definition = dict(autopilot_def) if autopilot_def is not None else dict(DEFAULT_AUTOPILOT_DEF)
    # W12 D2: flare yetkisi bayrağı (A2 sentezi üretir). Yalnız tam "twin"
    # dizgesi ikiz flare yasasını devreye alır (px4_twin.controller ile aynı
    # ayrıştırma); yoksa/başka değerse taban flare servosu fallback'i — tüm
    # mevcut tanımlar/DEFAULT_AUTOPILOT_DEF için davranış bayt-eşit eski.
    raw_flare_authority = definition.get("flare_authority")
    flare_twin = (
        isinstance(raw_flare_authority, str)
        and raw_flare_authority.strip().lower() == "twin"
    )
    plan = _scenario_phase_plan(scenario)
    #: W10 profil bağlama: senaryo ``phases`` alanı FULL_MISSION'dan farklıysa
    #: faz irtifa/hız hedefleri ve süreleri plandan gelir; yoksa/aynıysa modül
    #: sabitleri (davranış bayt-bayt eski).
    seg = _segment if isinstance(_segment, dict) else None
    #: W12 D2 A1 parça koşumu (segments.py): verilmişse aynı uçuş döngüsü
    #: yalnız [start_time_s, ...] penceresini, verilen başlangıç fazı/IC'siyle
    #: koşar; ``_segment`` None (varsayılan) tam görev davranışı birebir.
    twin_mode = "real" if use_twin_commands else "fallback"
    jsbsim = require_jsbsim()
    variant: dict[str, Any] | None = None
    if aircraft_def is not None:
        # Stok f16'ya düşüş YOK: hazırlanamayan tanım açık hatayla durur.
        variant = prepare_aircraft_variant(aircraft_def)
    t0 = time.perf_counter()
    fdm, psi0, lat0, lon0, mass_real, mass_frac, variant_mass = _setup_fdm(
        jsbsim,
        scenario,
        variant,
        ic_overrides=(seg.get("ic") if seg is not None else None),
    )
    engine_count = _resolve_engine_count(aircraft_def, variant, fdm)
    #: W12 D1 motor sayısı: varyant manifesti propulsion.count → tanım
    #: engine.count → FDM özelliği/kataloğu → 1 (stok f16 tek motor).
    rng = random.Random(int(str(scenario["scenario_id"]).split("-")[-1]) + int(scenario["seed"]))
    gains_cfg = definition.get("gains")
    ap = _BaselineAutopilot(
        psi0,
        scenario["failure"],
        alt_targets=plan.alt_targets,
        spd_targets=plan.spd_targets,
        gains=gains_cfg if isinstance(gains_cfg, dict) else None,
        engine_count=engine_count,
    )
    twin = PX4Twin.from_definition(definition)
    if plan.custom_targets:
        twin.set_phase_targets(plan.alt_targets, plan.spd_targets)
    twin_stub = False
    twin_fault = False
    twin_acc = 0.0

    seg_start_phase = int(seg.get("start_phase", 0)) if seg is not None else 0
    seg_start_s = float(seg.get("start_time_s", 0.0)) if seg is not None else 0.0
    seg_end_s = (
        None if seg is None or seg.get("end_time_s") is None else float(seg["end_time_s"])
    )
    seg_stop_on_td = bool(seg is not None and seg.get("stop_on_touchdown", False))
    failure_phase = _ONSET_PHASE_INDEX.get(str(scenario["failure"].get("onset_phase")), 99)
    wind = scenario["wind"]
    w_spd = float(wind["speed_kt"]) * KT2FPS
    w_dir = math.radians(float(wind["direction_deg"]))
    gust = float(wind["gust_kt"]) * KT2FPS
    shear = wind.get("shear", {})
    shear_top = float(shear["top_alt_m"]) if shear.get("enabled") else 1e9
    # W12 D2 A1: opsiyonel tohumlu Dryden türbülansı (wind.turbulence);
    # yoksa None → eski sinüs modeli yolu bayt-eşit kalır.
    turbulence = turbulence_from_scenario(scenario)

    m: dict[str, Any] = {
        "max_g": 0.0, "dive_sink": 0.0, "dive_vc_kt": 0.0,
        "dev_max_after_td": 0.0, "touched": False,
        "crashed": False, "crash_cause": None,
        "td_sink": 0.0, "td_theta": 0.0, "td_dev": 0.0,
        "td_t": -1.0, "td_agl": 0.0, "td_vc_kt": 0.0, "land_nz": 0.0,
        "phase_times": [0.0] * N_PHASES,
        "phase_idx": seg_start_phase, "t_phase_start": seg_start_s,
        "gates": [], "cross_max": 0.0,
        "h_sum": 0.0, "h_n": 0,
        "go_around": False, "ga_t": -1.0, "ga_reason": None,
    }
    hdot_grace: float | None = None
    #: W10 iniş ek süresi için LPF'li hdot (ft/s); _landing_grace_active'e geçer.
    was_airborne = False
    last_s: dict[str, float] | None = None
    td_win: deque[float] = deque(maxlen=TD_WIN_SAMPLES)
    writer: _TelemetryWriter | None = None
    tele_acc = 0.0
    g_acc = 0.0
    # W12 D2 A1 uçuş özeti metrikleri (deterministik; mevcut alanları
    # değiştirmez): yer mesafesi (m; lat/lon adım farklarının toplamı),
    # hava fazları (1-5, temas öncesi) hız/irtifa takip kareleri toplamı ve
    # kontrol doygunluk sayacı.
    dist_m = 0.0
    prev_dn = 0.0
    prev_de = 0.0
    landing_dist_m = 0.0
    cruise_tail_start: tuple[float, float] | None = None
    cruise_kg_per_nm: float | None = None
    cruise_tail_from_s = max(
        plan.phase_start[3] - CRUISE_TAIL_S,
        0.5 * (plan.phase_start[2] + plan.phase_start[3]),
    )
    #: W12 D2 ``landing_distance_m``: temas anından (``t > td_t``) pencere
    #: sonuna (durmaya/rollout sonuna) kadar kat edilen yatay yer mesafesi (m).
    spd_sq_sum = 0.0
    alt_sq_sum = 0.0
    track_n = 0
    sat_steps = 0
    ctrl_steps = 0
    #: 100 Hz G ölçüm kafesi birikimcisi — telemetri yazıcısının tele_acc
    #: birikimiyle AYNI kuralda çalışır (telemetri istenmese de her koşumda
    #: etkindir); böylece özet max_g, CSV nz kolonuyla tanım gereği özdeş
    #: örnek kümesini kullanır (1e-9 çapraz kanıt).
    failure_t: float | None = None
    #: Arıza başlangıç sim-süresi: spool-down/rampa saatleri bununla işler
    #: (faz indeksi yalnız eşik; zaman hassasiyeti bu damgadan gelir).
    ga_end_t = plan.mission_end_s
    #: Go-around güvenli tırmanış penceresinin bitişi (tetiklenmezse görev sonu).
    if telemetry_path is not None:
        writer = _TelemetryWriter(telemetry_path)
    # W12 D2 A1 hız (S11): FDM durumu adım başına TEK kez (node okuyucu)
    # okunur; kontrol durumu s ve ölçüm durumu s2 aynı ham değerlerden,
    # aynı gürültü çekiliş sırasıyla türetilir (sonuçlar birebir aynı).
    reader = _StateReader(fdm)
    failure_def = scenario["failure"]
    sensor_noise_mode = failure_def.get("type") == "sensor_noise"
    # W12.12: jiroskop p/r gürültüsü (q ile aynı ölçek). Ayrı akış: ``rng``
    # çekiliş sırası, dolayısıyla eski senaryoların gürültüsü değişmez.
    gyro_rng = random.Random(f"gyro:{scenario['scenario_id']}:{scenario['seed']}")
    gyro_sigma = (
        NOISE_SCALE_GYRO_RPS * float(failure_def.get("severity", 0.0))
        if sensor_noise_mode
        else 0.0
    )

    def gyro_noise() -> float:
        return gyro_rng.gauss(0.0, gyro_sigma) if gyro_sigma > 0.0 else 0.0

    cos_lat0 = math.cos(math.radians(lat0))
    grace_dt: float | None = None
    grace_alpha = 0.0
    # S11: döngü sabitleri hoist (aynı double değerler — sonuç birebir).
    cos_psi0 = math.cos(psi0)
    sin_psi0 = math.sin(psi0)
    cos_wdir = math.cos(w_dir)
    sin_wdir = math.sin(w_dir)
    two_pi = 2.0 * math.pi
    # Rüzgâr yazımı için özellik düğümleri (yoksa set_property_value yolu).
    wind_n_node = wind_e_node = wind_d_node = None
    pm_get = getattr(fdm, "get_property_manager", None)
    if callable(pm_get):
        try:
            _pm = pm_get()
            if _pm is not None:
                wind_n_node = _pm.get_node("atmosphere/wind-north-fps", False)
                wind_e_node = _pm.get_node("atmosphere/wind-east-fps", False)
                wind_d_node = _pm.get_node("atmosphere/wind-down-fps", False)
                if wind_n_node is None or wind_e_node is None or wind_d_node is None:
                    wind_n_node = wind_e_node = wind_d_node = None
        except Exception:  # noqa: BLE001 — sahte FDM: eski yola düş
            wind_n_node = wind_e_node = wind_d_node = None

    n_steps = int((plan.mission_end_s + LANDING_GRACE_S + GO_AROUND_DURATION_S) / DT) + 1
    # üst sınır; sıkıştırmada erken tamamlanır, go-around penceresine pay
    # verilir (normal uçusta zamandan erken break: adım dizisi birebir aynı).
    # W12.1: LANDING_GRACE_S = 60 sn → iniş penceresi 760 + 60 = 820 sn hard
    # cap (havada asılı kalan float yine kesilir); +20 sn go-around payı.
    # W12.1 ``speed_track_rms_kt`` sürekli referans rampası (TAS ekseni):
    # otopilot faz hız hedeflerini TAS (``vt``) olarak uygular
    # (``vt_t = spd_targets[phase] * KT2FPS``); metrik eski halinde ``vc``
    # (CAS) karşılaştırdığından seyirde CAS/TAS ≈ 0.74 farkından ~80 kt sabit
    # hata kalıyordu. Her hava fazı k=1..5 için hedef faz başında önceki fazın
    # hedefi (spd[k-1]), faz sonunda spd[k] olacak şekilde doğrusaldır (faz
    # hedefleri basamak olduğundan eski sabit-hedef RMS de geçişlerde dev hata
    # veriyordu). Varsayılan planda spd[0] "kalkış hız hedefi yok" sentinelidir
    # (9999); rampanın başlangıcı için gerçek kalkış hızı
    # (_FULL_SPD_TARGETS[0]) alınır.
    ramp_spd_kt = list(plan.spd_targets)
    if ramp_spd_kt and ramp_spd_kt[0] >= 9000.0:
        ramp_spd_kt[0] = _FULL_SPD_TARGETS[0]
    end_t = plan.mission_end_s
    try:
        t = seg_start_s if seg is not None else 0.0
        cruise_extra = 0.0  # sıkıştırılmış adımların taban-üstü sim süresi
        cur_dt = DT  # fdm dt'si _setup_fdm içinde DT'ye sabitlenmiştir
        seg_first_step = (
            round(seg_start_s / DT) if seg is not None and seg_start_s > 0.0 else 0
        )
        raw_state = reader.read()
        s = _state_from_raw(raw_state, failure_def, rng)
        for step_i in range(seg_first_step, n_steps):
            t = step_i * DT + cruise_extra
            if seg_stop_on_td and m["touched"] and t >= m["td_t"] + 0.5:
                # W12 D2 parça koşumu: temas + 0.5 sn iniş-G penceresi tamam
                # (land_nz ±0.5 sn) — rollout koşulmaz.
                end_t = t
                break
            if seg_end_s is not None and t >= seg_end_s - 1e-9:
                # W12 D2 parça koşumu: sabit pencere sonu (ör. kalkış+tırmanış
                # başı): pencere bitişi tam sınırda kapatılır.
                end_t = t
                break
            if m["go_around"]:
                if t >= ga_end_t - 1e-9:
                    end_t = ga_end_t  # go-around penceresi doldu: güvenli bitiş
                    break
            elif t >= plan.mission_end_s - 1e-9:
                if _landing_grace_active(
                    m, last_s, t, mission_end_s=plan.mission_end_s, hdot_lpf=hdot_grace
                ):
                    end_t = t  # iniş ek süresi: faz 5'te kalınır, tempo aynı
                elif (
                    m["touched"]
                    and m["td_t"] >= plan.mission_end_s - 1e-9
                    and t < m["td_t"] + LANDING_GRACE_ROLLOUT_S - 1e-9
                ):
                    # W12.1: grace içinde temas eden uçuşta ±0,5 sn iniş-G
                    # penceresi + rollout payı tamamlanır (max_g_land,
                    # landing_distance_m, devrilme/sapma denetimi aynı
                    # semantikle; temas < mission_end_s yolunu etkilemez).
                    end_t = t
                else:
                    break  # sıkıştırma: görev sim süresi doldu — normal bitiş
            # S11: s önceki adımın ham durumundan (veya başlangıçtan) hazır
            # tutulur — eski kod burada _read_state çağırırdı; aynı FDM durumu.
            dn = (s["lat"] - lat0) * M_PER_DEG_LAT
            de = (s["lon"] - lon0) * M_PER_DEG_LAT * cos_lat0
            s["cross"] = de * cos_psi0 - dn * sin_psi0
            m["cross_max"] = max(m["cross_max"], abs(s["cross"]))
            while (
                m["phase_idx"] < N_PHASES - 1
                and not m["go_around"]  # go-around: faz ilerlemez (INIS'te kalınır)
                and t >= plan.phase_start[m["phase_idx"] + 1]
            ):
                if m["h_n"]:
                    # S11: faz ortalaması adım başına değil, kapı öncesi bir kez.
                    m["h_mean"] = m["h_sum"] / m["h_n"]
                m["gates"].append(
                    _eval_gate(
                        m["phase_idx"], last_s, m, alt_targets=plan.alt_targets
                    )
                )
                if m["phase_idx"] == 2 and cruise_tail_start is not None:
                    tail_nm = (dist_m - cruise_tail_start[0]) / METERS_PER_NM
                    tail_lbs = cruise_tail_start[1] - float(
                        fdm.get_property_value("inertia/weight-lbs")
                    )
                    if tail_nm > 0.0 and tail_lbs >= 0.0:
                        cruise_kg_per_nm = tail_lbs * 0.45359237 / tail_nm
                m["phase_times"][m["phase_idx"]] = t - m["t_phase_start"]
                m["t_phase_start"] = t
                m["phase_idx"] += 1
                m["h_sum"], m["h_n"] = 0.0, 0  # yeni faz: ortalama sıfırla
            if (
                failure_t is None
                and failure_phase < N_PHASES
                and m["phase_idx"] >= failure_phase
            ):
                failure_t = t  # arıza saati kaydedildi (tek sefer)
            if (
                m["phase_idx"] == 2
                and cruise_tail_start is None
                and t >= cruise_tail_from_s
            ):
                cruise_tail_start = (
                    dist_m,
                    float(fdm.get_property_value("inertia/weight-lbs")),
                )
            s["phase"] = float(m["phase_idx"])
            s["failure_phase"] = float(failure_phase)
            s["failure_t"] = float(failure_t) if failure_t is not None else 1e9
            s["mass_frac"] = mass_frac
            s["was_airborne"] = float(was_airborne)
            s["td_time"] = m["td_t"]

            # adım süresi: SEYIR'de sıkıştırma (plan.md §10 revize notu —
            # seyir sim-süre kısaltması bütçe kolu). Sıkıştırma yalnızca bu
            # fazda geçerlidir; kalkış/tırmanış/alçalma/yaklaşma/iniş adımları
            # ASLA değişmez. Faz sınırına kalan süre kadar kısmi adımla tam
            # inilir (yumuşak geçiş); speedup=1 iken dt_eff == DT olur ve
            # fdm'in dt'sine hiç dokunulmaz (taban çizgisi birebir korunur).
            if cruise_speedup > 1.0 and m["phase_idx"] == 2:
                remaining = plan.phase_start[3] - t  # seyir çıkış sınırı
                dt_eff = min(DT * cruise_speedup, max(remaining, DT * 0.001))
            else:
                dt_eff = DT
            if dt_eff != cur_dt:
                fdm.set_dt(dt_eff)
                cur_dt = dt_eff
            cruise_extra += dt_eff - DT

            alt_m = max(0.0, s["agl"]) * FPS2MS
            sh = (
                1.0
                if alt_m >= shear_top
                else _clamp(0.35 + 0.65 * (alt_m / shear_top), 0.35, 1.0)
            )
            sp = w_spd * sh + gust * math.sin(two_pi * t / 7.0)
            if turbulence is None:
                if wind_n_node is not None:
                    wind_n_node.set_double_value(-sp * cos_wdir)
                    wind_e_node.set_double_value(-sp * sin_wdir)
                else:
                    fdm.set_property_value(
                        "atmosphere/wind-north-fps", -sp * math.cos(w_dir)
                    )
                    fdm.set_property_value(
                        "atmosphere/wind-east-fps", -sp * math.sin(w_dir)
                    )
            else:
                # W12 D2 A1: Dryden türbülansı ortalama+gust rüzgârın üzerine
                # NED bileşenleriyle eklenir (tohumlu, deterministik).
                t_n, t_e, t_d = turbulence.step(s["vt"], s["agl"], s["psi"])
                if wind_n_node is not None:
                    wind_n_node.set_double_value(-sp * cos_wdir + t_n)
                    wind_e_node.set_double_value(-sp * sin_wdir + t_e)
                    wind_d_node.set_double_value(t_d)
                else:
                    fdm.set_property_value(
                        "atmosphere/wind-north-fps", -sp * math.cos(w_dir) + t_n
                    )
                    fdm.set_property_value(
                        "atmosphere/wind-east-fps", -sp * math.sin(w_dir) + t_e
                    )
                    fdm.set_property_value("atmosphere/wind-down-fps", t_d)

            # ikiz komut kararı: durum adım-başı s'den okunur. Gerçek modda
            # her fizik adımında çağrılır ve dönüş TÜKETİLİR; fallback
            # modunda 100 Hz prob atılır, dönüş yok sayılır (v1 davranışı).
            twin_cmds: dict[str, float] | None = None
            if use_twin_commands:
                if not twin_stub and not twin_fault:
                    try:
                        # S11: _twin_state gövdesi satır içinde (aynı 12 anahtar).
                        twin_cmds = twin.step(
                            {
                                "t": t,
                                "alt": s["alt"],
                                "agl": s["agl"],
                                "vt": s["vt"],
                                "vc": s["vc"],
                                "hdot": s["hdot"],
                                "phi": s["phi"],
                                "theta": s["theta"],
                                "psi": s["psi"],
                                "phase": s["phase"],
                                "cross_m": s["cross"],
                                "gear_up": s.get("gear_up", 0.0),
                                "wow": 1.0
                                if s.get("wow", 0.0) >= TD_WOW_THRESHOLD
                                else 0.0,
                                # W12.9: kalan itki kapasitesi düştü (motor
                                # devir sensörü eşdeğeri; bir adım gecikmeli).
                                "engine_out": 1.0
                                if ap.thr_cap < ENGINE_OUT_CAPACITY * THR_MIL
                                else 0.0,
                                # W12.12 jiroskop: q durum okumasında zaten
                                # gürültülüdür; p/r gürültüsü ayrı akıştan gelir.
                                "gyro_p": s["p"] + gyro_noise(),
                                "gyro_q": s["q"],
                                "gyro_r": s["r"] + gyro_noise(),
                            },
                            dt_eff,
                        )
                    except NotImplementedError:
                        twin_stub = True  # stub ikiz: Gen-0 tabana kilitle
                    except ValueError:
                        twin_fault = True  # ikiz hesap hatası: tabana kilitle
            elif not twin_stub:  # fallback modu: 100 Hz prob; dönüş yok sayılır
                twin_acc += dt_eff * DECISION_HZ
                if twin_acc >= 1.0:
                    twin_acc -= 1.0
                    try:
                        twin.step(_twin_state(t, s), dt_eff)
                    except NotImplementedError:
                        twin_stub = True  # Faz-4 stub: Gen-0 tabana kilitle

            ap.step(t, s, fdm, dt_eff)

            if twin_cmds and not m["go_around"]:
                # gerçek mod: boş/None değilse sürülebilir kanalları ez.
                # go-around penceresinde taban otopilot yetkiyi DEVRALIR
                # (güvenlik önceliği; ikiz-GA el sıkışması Faz 4'te rafine).
                _apply_twin_commands(fdm, ap, twin_cmds)
                # W12 D2: ``autopilot_def["flare_authority"] == "twin"`` ise
                # flare penceresinde yetki ikizdedir (ikizin ``_flare_law``
                # elevator komutu + ikiz gaz yasası FCS'e gider; taban servo
                # yazımları ATLANIR). Bayrak yoksa eski davranış bayt-eşit:
                # taban batış-servosu elevator + rölanti gaz devri.
                if not flare_twin and ap.flare_servo_cmd is not None:
                    # Flare penceresi (AGl-birincil latch açık, temastan
                    # önce): batış-servosu elevator yetkisini DEVRALIR.
                    # Ölçülen kopukluk: ikiz pitch yasasının batış-hedefli
                    # flare hattı yoktur; gerçek modda her iniş ~2,0 m/s
                    # temasa oturup hard_landing üretiyordu (gen1_run/gen4_
                    # run üçlüleri).
                    ap._write(fdm, "fcs/elevator-cmd-norm", ap.flare_servo_cmd)
                if not flare_twin and ap.flare_thr_cmd is not None:
                    # Gaz devri: flare enerji yönetimi rölanti gaz ister;
                    # ikiz gaz yasasının flare/rölanti hattı yoktur — yalnız
                    # elevator devriyle uçak takım yüksekliğinde güçlü
                    # süzülmede kaldı (sıfır batış, temas yok; ölçüm:
                    # m44-000000/2). Taban gazı fallback'in energia
                    # yönetiminin birebir aynısıdır (0.10/0.20). Yatay
                    # kanal ve süruptör ikizde kalır (sapma koruması
                    # kesilmez); go-around penceresinde her iki devir de
                    # devre dışıdır (yukarıdaki koşul) ve flare kapısı
                    # GA'da açılmaz. W12.6: `engine` arızası etkinken bu
                    # taban gaz devri de kalan itki tavanına (thr_limit)
                    # tabidir — ikiz modda motor arızası flare'de maskelenmez
                    # (fallback yolunda overlay yoktur, legacy bayt-eşit).
                    ap._write(
                        fdm,
                        "fcs/throttle-cmd-norm",
                        ap._twin_failure_overlay(
                            "fcs/throttle-cmd-norm", ap.flare_thr_cmd
                        ),
                    )

            # W12 D2 ``control_saturation_frac``: bu kontrol adımında FDM'e
            # fiilen yazılan dört ana kanaldan (elevator/aileron/rudder/gaz)
            # herhangi biri doygunluk bandındaysa adım "doygun" sayılır.
            # Taban otopilotun süzgeçli komutları (``last_cmds``) esastır;
            # gerçek modda ikiz komutları ve flare yetki devri yazılan son
            # değerleri ezer (aşağıdaki sırayla aynı öncelik).
            # Kırpma kararı doygunluk için gereksizdir: eşikler bandın içinde
            # (0.98 / 0.02) olduğundan ham değer karşılaştırması kırpılmış
            # değerle aynı sonucu verir (doygunluk göstergesi saf bool).
            ctrl_steps += 1
            if twin_cmds and not m["go_around"]:
                e_eff = float(twin_cmds.get("fcs/elevator-cmd-norm", 0.0))
                a_eff = float(twin_cmds.get("fcs/aileron-cmd-norm", 0.0))
                r_eff = float(twin_cmds.get("fcs/rudder-cmd-norm", 0.0))
                t_eff = float(twin_cmds.get("fcs/throttle-cmd-norm", 0.0))
                # W12.6: FDM'e fiilen yazılan değer arıza katmanından geçer
                # (engine gaz tavanı / cg_shift elevator bias'ı); arıza
                # etkin değilken overlay aynı float'ı döndürür.
                e_eff = ap._twin_failure_overlay("fcs/elevator-cmd-norm", e_eff)
                t_eff = ap._twin_failure_overlay("fcs/throttle-cmd-norm", t_eff)
                # W12 D2: flare_authority="twin" iken taban servo yazımı
                # yoktur → etkin komutlar ikiz komutlarıdır (doygunluk ikizi
                # ölçer); bayrak yoksa taban servo değerleri ezer.
                if not flare_twin and ap.flare_servo_cmd is not None:
                    e_eff = ap.flare_servo_cmd
                if not flare_twin and ap.flare_thr_cmd is not None:
                    t_eff = ap._twin_failure_overlay(
                        "fcs/throttle-cmd-norm", ap.flare_thr_cmd
                    )
            else:
                last_cmds = ap.last_cmds
                e_eff = last_cmds.get("e", 0.0)
                a_eff = last_cmds.get("a", 0.0)
                r_eff = last_cmds.get("r", 0.0)
                t_eff = last_cmds.get("thr", 0.0)
            if (
                e_eff <= -SATURATION_THRESHOLD
                or e_eff >= SATURATION_THRESHOLD
                or a_eff <= -SATURATION_THRESHOLD
                or a_eff >= SATURATION_THRESHOLD
                or r_eff <= -SATURATION_THRESHOLD
                or r_eff >= SATURATION_THRESHOLD
                or t_eff <= THROTTLE_IDLE_THRESHOLD
                or t_eff >= SATURATION_THRESHOLD
            ):
                sat_steps += 1

            if not fdm.run():  # False: çözücü durdu (çözemsizlik vb.)
                m["crashed"] = True
                m["crash_cause"] = "solver"
                end_t = t
                break

            raw_state = reader.read()
            s2 = _state_from_raw(raw_state, failure_def, rng)
            prev_s = last_s  # bir önceki fizik adımının durumu (temas ΔAGL'i)
            last_s = s2
            if hdot_grace is None:
                hdot_grace = s2["hdot"]
            else:
                if dt_eff != grace_dt:
                    grace_dt = dt_eff
                    grace_alpha = 1.0 - math.exp(
                        -max(dt_eff, 0.0) / LANDING_GRACE_HDOT_TAU_S
                    )
                hdot_grace += grace_alpha * (s2["hdot"] - hdot_grace)
            m["h_sum"] += s2["hdot"]
            m["h_n"] += 1
            dn2 = (s2["lat"] - lat0) * M_PER_DEG_LAT
            de2 = (s2["lon"] - lon0) * M_PER_DEG_LAT * cos_lat0
            cross2 = de2 * cos_psi0 - dn2 * sin_psi0
            # W12 D2 ``distance_nm``: yer izi mesafesi — ardışık temiz konum
            # adımlarının (lat/lon; sensor_noise konumu kirletmez) düzlem
            # yaklaşımıyla (equirectangular) yatay uzunluk toplamı.
            step_dist_m = math.hypot(dn2 - prev_dn, de2 - prev_de)
            dist_m += step_dist_m
            prev_dn, prev_de = dn2, de2
            if m["touched"] and t > m["td_t"]:
                # W12 D2 ``landing_distance_m``: temas sonrası (temas adımı
                # hariç) rollout yatay mesafesi; kaza/roll>25/durdurma bitişi
                # dâhil pencere sonuna kadar birikir.
                landing_dist_m += step_dist_m
            nz = abs(s2["nz"])
            agl2 = s2["agl"]
            # G dürüstleşmesi (W4 plan §2a Değişiklik 1): eski "AGL > 100 ft"
            # muafiyeti KALDIRILDI — tüm fazlardaki nz özet max_g'ye sayılır.
            # Muafiyet, yaklaşma/iniş/temas penceresindeki gerçek yükleri
            # (100 ft altı) özete körleştiriyordu. Ölçüm kafesi: 100 Hz —
            # CSV nz kolonuyla BİREBİR AYNI adımlar (tele_acc ile aynı
            # birikim kuralı, telemetri istenmese de çalışır); özet max_g
            # böylece CSV çapraz testinde TANIM GEREĞİ özdeştir (1e-9 kanıtı)
            # ve örnekler-arası kayıp ≤ bir adımlık nz artışıdır (~6e-4 g
            # ölçüm; çifte-kayıt yerine tek tanım). Yapısal aşımla düşme
            # eşiği (nz > 9) ise HER fizik adımında (120 Hz) denetlenir —
            # güvenlik kontrolü örnekleme altına düşmez. Yerde/temasta nz
            # ~1.0-6.5 bandındadır (temas tepesi batış × süratle ölçeklenir;
            # 9 g temas kaza düzeyi yapısal yüktür).
            if nz > 9.0:  # uçuşta/yerde yapısal aşımla düşme (120 Hz denetim)
                m["crashed"] = True
                m["crash_cause"] = "nz>9"
                end_t = t
                break
            g_acc += dt_eff * TELEMETRY_HZ
            if g_acc >= 1.0:  # 100 Hz G ölçüm kafesi (CSV adımlarıyla özdeş)
                g_acc -= 1.0
                if nz > m["max_g"]:
                    m["max_g"] = nz
                    m["max_g_t"] = t
            if m["phase_idx"] >= 4:
                m["dive_sink"] = max(m["dive_sink"], max(0.0, -s2["hdot"]) * FPS2MS)
            if m["phase_idx"] >= 3:  # alçalma→iniş enerji izleme (shear dalışı)
                m["dive_vc_kt"] = max(m["dive_vc_kt"], s2["vc"] / KT2FPS)
            if agl2 > 30.0:
                was_airborne = True
            # W12.1 temas algılama: gerçek tekerlek teması (JSBSim WOW
            # bayrağı, ``gear/wow``) VE mevcut AGL/batış kuralı OR'lanır.
            # Aday uçakta oturma AGL'si (kütle/CG/takım geometrisi) 5.6 ft
            # eşiğinin üstünde (5.7-5.9 ft) kalabildiğinden tekerlekler yerde
            # selama AGL kuralı hiç tetiklenmiyordu (m44-000015: 27 sn yerde,
            # touched=False → no_touchdown_float). WOW temiz fizik bayrağıdır
            # (sensor_noise kirletmez); tetiklenince aşağıdaki temas bloğu
            # aynı semantiği (td_t/td_vc_kt/td_sink/max_g_land/landing_dist...)
            # mevcut ``vc``/batış ölçümleriyle doldurur. Havadayken (was_airborne
            # False) kalkış rulosu temas sayılmaz; WOW yoksa (takım yukarı
            # gövde inişi) eski kural aynen çalışır.
            if was_airborne and not m["touched"] and (
                s2.get("wow", 0.0) >= TD_WOW_THRESHOLD
                or (
                    agl2 < TD_FLOAT_BAND_TOP_FT
                    and _touchdown_step(
                        agl2,
                        prev_s["agl"] if prev_s is not None else None,
                        s2["hdot"],
                        td_win[-1] if td_win else None,
                        dt_eff,
                    )
                )
            ):
                m["touched"] = True
                m["td_t"] = t
                m["td_agl"] = max(0.0, agl2)
                m["td_vc_kt"] = s2["vc"] / KT2FPS
                # temas anı batışı: temas ÖNCESİ ~0,2 sn penceresinin ortalama
                # dikey hızı (m/s, aşağı pozitif); pencere bu adımın s2'sini
                # İÇERMEZ (temas sıkışma sivri uçusu ölçümü kirletmesin).
                m["td_sink"] = (
                    max(0.0, sum(td_win) / len(td_win)) if td_win else 0.0
                )
                m["td_theta"] = math.degrees(s2["theta"])
                m["td_dev"] = abs(cross2)
                m["land_nz"] = nz
                if (
                    m["phase_idx"] < 5
                    or m["td_sink"] > CRASH_SINK_MS
                    or m["go_around"]  # takım geride: temas = gövde teması (kaza)
                ):
                    m["crashed"] = True
                    # W10 crash_cause: INIS dışında/görev-dışı temas = erken
                    # temas; INIS'te aşırı batış = sink>6 (eşik CRASH_SINK_MS).
                    m["crash_cause"] = (
                        "early_touch"
                        if (m["phase_idx"] < 5 or m["go_around"])
                        else "sink>6"
                    )
                    end_t = t
                    break
            if m["touched"] and t <= m["td_t"] + 0.5:  # iniş G penceresi
                m["land_nz"] = max(m["land_nz"], nz)
            if m["touched"]:
                m["dev_max_after_td"] = max(m["dev_max_after_td"], abs(cross2))
                if abs(math.degrees(s2["phi"])) > 25.0:  # devrilme
                    m["crashed"] = True
                    m["crash_cause"] = "roll>25"
                    end_t = t
                    break
            if (
                m["phase_idx"] == 5
                and not m["go_around"]
                and not m["touched"]
                and not m["crashed"]
                and agl2 > GA_MIN_AGL_FT
                and ap.thr_cap >= GA_MIN_THRUST_CAP
            ):
                # Go-around kararı (plan.md §2 karar 9; KABA kural — Faz 4
                # rafine eder): sapma eşiği aşıldı YA DA glide yolu kararsız
                # (flare penceresinde kaza-eşdeğeri pencere batışı ya da
                # INIS hız eşiğinin altı enerji kaybı). Karar tabanı
                # (GA_MIN_AGL_FT) altında VEYA itki kapasitesi yetersizken
                # (GA_MIN_THRUST_CAP) denenmez: normal iniş/kaza yolu sürer.
                sink_win = max(0.0, sum(td_win) / len(td_win)) if td_win else 0.0
                dev_hit = abs(cross2) > GA_DEVIATION_M
                sink_hit = agl2 <= GA_FINAL_AGL_FT and sink_win > GA_SINK_MS
                slow_hit = s2["vc"] < GA_MIN_SPEED_KT * KT2FPS
                if dev_hit or sink_hit or slow_hit:
                    m["go_around"] = True
                    m["ga_t"] = t
                    m["ga_reason"] = (
                        "deviation" if dev_hit
                        else "sink_rate" if sink_hit
                        else "low_speed"
                    )
                    ga_end_t = t + GO_AROUND_DURATION_S
                    ap.go_around = True  # otopilot tırmanışa döner (gaz+burun)
            # W12 D2 ``speed_track_rms_kt`` / ``alt_track_rms_ft``: hava
            # fazları 1-5 (yer/kalkış fazı 0 hariç), temas anına kadar
            # (temas sonrası rollout takip kapsamı dışı). İrtifa hedefi
            # senaryo profilinden (plan.alt_targets; phases yoksa
            # FULL_MISSION) sabittir. HIZ hedefi W12.1'de basamak değil
            # SÜREKLİ REFERANS RAMPASIDIR: k=1..5 için
            #   target_k(t) = spd[k-1] + (spd[k] - spd[k-1]) * clamp(
            #       (t - phase_start[k]) / (phase_start[k+1] - phase_start[k]), 0, 1)
            # (faz başında önceki fazın hedef hızı, faz sonunda bu fazın
            # hedefi). ÖLÇÜLEN HIZ TAS'tır: vt_kt = s2["vt"] / KT2FPS (otopilot
            # hedefleri TAS'ta uygular; CAS/vc seyirde CAS/TAS ≈ 0.74
            # olduğundan ~80 kt sabit eksen hatası veriyordu). Eski sabit
            # basamak hedef de rampalı geçişlerde (ör. SEYIR 450 → ALCALMA
            # 300) dev hata biriktirip ~100 kt RMS üretiyordu. vt ve alt
            # okunan durumdur (vt ham fizik; alt baro gürültüsü dâhil).
            if 1 <= m["phase_idx"] <= 5 and not m["touched"] and not m["crashed"]:
                phase_k = m["phase_idx"]
                ph_t0 = plan.phase_start[phase_k]
                ph_dur = plan.phase_start[phase_k + 1] - ph_t0
                frac = 0.0 if ph_dur <= 0.0 else (t - ph_t0) / ph_dur
                if frac < 0.0:
                    frac = 0.0
                elif frac > 1.0:
                    frac = 1.0
                spd_prev = ramp_spd_kt[phase_k - 1]
                target_spd = spd_prev + (ramp_spd_kt[phase_k] - spd_prev) * frac
                d_spd = s2["vt"] / KT2FPS - target_spd
                d_alt = s2["alt"] - plan.alt_targets[phase_k]
                spd_sq_sum += d_spd * d_spd
                alt_sq_sum += d_alt * d_alt
                track_n += 1
            td_win.append(-s2["hdot"] * FPS2MS)  # aşağı-pozitif dikey hız (m/s)

            if writer is not None:  # 100 Hz düşük-örnekleme (sim zamanı)
                tele_acc += dt_eff * TELEMETRY_HZ
                if tele_acc >= 1.0:
                    tele_acc -= 1.0
                    writer.write(
                        [t, m["phase_idx"], s2["alt"], s2["agl"],
                         s2["vc"] / KT2FPS, s2["vt"], s2["hdot"],
                         s2["theta"], s2["phi"], s2["psi"], s2["nz"], cross2]
                    )
            # Sonraki adımın kontrol durumu: aynı ham durumdan, eski kodun
            # bir sonraki iterasyon başındaki çekilişiyle aynı sırada.
            # Gürültü yoksa s2'nin kopyası birebir aynı değerleri taşır (hızlı
            # yol); sensor_noise'da ayrı çekiliş dizisi gerekir.
            if sensor_noise_mode:
                s = _state_from_raw(raw_state, failure_def, rng)
            else:
                s = dict(s2)
    finally:
        if writer is not None:
            writer.finalize(twin_mode, twin_stub, twin_fault)

    wall = time.perf_counter() - t0
    m["phase_times"][m["phase_idx"]] = end_t - m["t_phase_start"]
    if m["phase_idx"] == 5:  # INIS kapısı: temas anı / görev sonu
        m["gates"].append(_eval_gate(5, last_s, m, alt_targets=plan.alt_targets))

    reasons: list[str] = []
    outcome = "full_success"
    if m["crashed"]:
        outcome, reasons = "failure", ["crash"]
    elif not m["touched"]:  # go-around (karar 9) veya görev sonunda temas yok
        outcome = "partial_success"  # yarı başarı: go-around tam başarı sayılmaz
        # W4 kalıntı reason'ı (plan §2a Değişiklik 3; NEW_FAILURE_REASONS):
        # GA'ya kaçış → goaround_abort; temassız-bitmiş float →
        # no_touchdown_float. partial_success reason TAYIN EDİLEBİLİR:
        # şema 1.2.0 bu etiketleri partial altında taşır.
        reasons.append("goaround_abort" if m["go_around"] else "no_touchdown_float")
    else:
        if m["land_nz"] > HARD_NZ:  # plan.md: sert iniş = G > 3.0
            reasons.append("hard_landing")
        if m["dev_max_after_td"] > RUNWAY_HALF_WIDTH_M:
            reasons.append("runway_exit")
        if reasons:
            outcome = "failure"
    if outcome != "full_success" and m["dive_vc_kt"] > SHEAR_ENERGY_VC_KT:
        # Shear-enerji yönetimsizliği: ALCALMA'dan itibaren 600+ kt dalış.
        # Hem failure hem partial_success altına eklenebilir (şema 1.2.0);
        # full_success ASLA reason taşımaz (outcome ile tutarlılık kuralı).
        reasons.append("shear_energy_unmanaged")

    touchdown_block: dict[str, float] | None = None
    if m["touched"]:
        # flight_summary.schema.json 1.2.0 opsiyonel touchdown bloğu
        # (A4 üretir; a9 panel4 / a7 tüketir). Alanlar temas adımının
        # ölçümleridir; yokluk (temas yok) varsayım ÜRETMEZ.
        touchdown_block = {
            "agl_ft": round(m["td_agl"], 3),
            "sink_ms": round(m["td_sink"], 3),
            "vc_kt": round(m["td_vc_kt"], 1),
            "timestamp": round(m["td_t"], 2),
        }

    aircraft_id = str(variant["aircraft_id"]) if variant is not None else "f16"
    # fuel_end_lbs: uçuş sonu yakıtı = son ağırlık − boş ağırlık. Stokta boş
    # ağırlık DRY_LBS'tir (eski formül birebir); varyantta ölçülen JSBSim boş
    # ağırlığıdır (aksi hâlde stok dışı boş kütlede yakıt yanlış okunurdu).
    fuel_empty_lbs = (
        float(variant_mass["empty_mass_lbs"])
        if variant_mass is not None
        else DRY_LBS
    )
    max_g_land: float | None = round(m["land_nz"], 4) if m["touched"] else None
    #: W10: iniş G'si yalnız temas ±0,5 sn penceresindeki 120 Hz ``land_nz``
    #: maksimumudur (hard_landing ile aynı ölçüm); temas yoksa None (uydurma 0
    #: G listesine karışmasın).
    max_g_flight: float = round(m["max_g"], 4)
    #: W10: eski ``max_g`` — 100 Hz kafesli tüm uçuş maksimumu.
    effective_max_g = max(m["max_g"], m["land_nz"] if m["touched"] else 0.0)
    #: W10 özet ``max_g`` = max(100 Hz uçuş max'ı, temas ±0,5 sn 120 Hz
    #: ``land_nz``): hard_landing (land_nz > 3,0) ile özet G tutarlı olur
    #: (eskiden 120 Hz temas zirvesi 100 Hz özetinde kaybolabiliyordu).
    # W12 D2 A1 özet metrikleri: yakıt tüketimi (başlangıç−bitiş, kg),
    # yer mesafesi (nm), mil başına yakıt (kg/nm), temas hızı hatası (kt,
    # işaretli; hedef 150 kt), takip RMS'leri ve kontrol doygunluk oranı.
    fuel_start_lbs = mass_real / 0.45359237 - fuel_empty_lbs
    fuel_end_exact_lbs = (
        float(fdm.get_property_value("inertia/weight-lbs")) - fuel_empty_lbs
    )
    fuel_used_kg = max(0.0, fuel_start_lbs - fuel_end_exact_lbs) * 0.45359237
    distance_nm = dist_m / METERS_PER_NM
    fuel_per_nm_kg = fuel_used_kg / distance_nm if distance_nm > 0.0 else None
    #: Sabit rota yakıtı: temas noktası ``MISSION_ROUTE_NM``'de olsaydı yanacak
    #: yakıt. Fark uçağın kendi seyir tüketimiyle kapatılır; daha uzağa süzülen
    #: gövde seyri o kadar kısaltır. Temas ya da seyir ölçümü yoksa ``None``.
    fuel_route_kg = (
        fuel_used_kg
        + cruise_kg_per_nm
        * (MISSION_ROUTE_NM - (dist_m - landing_dist_m) / METERS_PER_NM)
        if m["touched"] and cruise_kg_per_nm is not None
        else None
    )
    result: dict[str, Any] = {
        "outcome": outcome,
        "reasons": reasons,
        "max_g": round(effective_max_g, 4),
        "max_g_flight": max_g_flight,
        "max_g_land": max_g_land,
        "crash_cause": m["crash_cause"],
        "sink_rate_ms": round(m["td_sink"], 3),  # temas anı batışı (şema tanımı)
        # W12 D2 A1 yeni özet metrikleri (plan §4; mevcut alanlar additive):
        "fuel_used_kg": round(fuel_used_kg, 3),
        "distance_nm": round(distance_nm, 4),
        "fuel_per_nm_kg": (
            round(fuel_per_nm_kg, 5) if fuel_per_nm_kg is not None else None
        ),
        "fuel_route_kg": (
            round(fuel_route_kg, 3) if fuel_route_kg is not None else None
        ),
        "td_speed_error_kt": (
            round(m["td_vc_kt"] - TD_TARGET_SPEED_KT, 2) if m["touched"] else None
        ),
        "speed_track_rms_kt": (
            round(math.sqrt(spd_sq_sum / track_n), 3) if track_n else None
        ),
        "alt_track_rms_ft": (
            round(math.sqrt(alt_sq_sum / track_n), 2) if track_n else None
        ),
        "control_saturation_frac": (
            round(sat_steps / ctrl_steps, 5) if ctrl_steps else 0.0
        ),
        # W12 D2 ek özet alanı (A4 Pareto "iniş mesafesi"): temas noktasından
        # rollout sonuna yatay mesafe (m); temas yoksa None.
        "landing_distance_m": (
            round(landing_dist_m, 2) if m["touched"] else None
        ),
        "dive_sink_ms": round(m["dive_sink"], 3),  # izleme: faz-4+ dalış zirvesi
        "dive_vc_kt": round(m["dive_vc_kt"], 1),  # izleme: alçalma hız zirvesi
        "td_theta_deg": round(m["td_theta"], 2),
        "tailstrike": bool(m["td_theta"] > TAILSTRIKE_THETA_DEG),
        "runway_deviation_m": round(
            max(m["td_dev"], m["dev_max_after_td"]) if m["touched"] else m["cross_max"],
            1,
        ),
        "recovery_time_s": 0.0,  # Gen 0'da toparlanma ölçümü tanımlı değil
        "phase_times": [round(x, 1) for x in m["phase_times"]],
        "gates": m["gates"],
        "touched": bool(m["touched"]),
        "crashed": bool(m["crashed"]),
        "go_around": bool(m["go_around"]),
        "ga_reason": m["ga_reason"],  # None | deviation | sink_rate | low_speed
        "twin_mode": twin_mode,
        "twin_stub": twin_stub,
        "twin_fault": twin_fault,
        "cruise_speedup": cruise_speedup,
        "aircraft_id": aircraft_id,
        "mass_real_kg": round(mass_real, 0),
        "fuel_end_lbs": round(
            float(fdm.get_property_value("inertia/weight-lbs")) - fuel_empty_lbs, 0
        ),
        "wall_s": round(wall, 3),
    }
    if variant is not None:
        report = variant.get("manifest") or {}
        aero_info = report.get("aero_scaling") or {}
        engine_info = report.get("engine_patch") or {}
        result["aircraft_variant"] = {
            "aircraft_id": aircraft_id,
            "model": variant["model"],
            "cache_key": variant["cache_key"],
            "out_dir": variant["out_dir"],
            "reset_ic": variant["reset_ic"],
            "from_cache": bool(variant["from_cache"]),
            "export_s": float(variant.get("export_s", 0.0)),
            "engine_patch": bool(engine_info),
            "engine_patch_skip_reason": variant.get("engine_patch_skip_reason"),
            "aero_scaling": (
                {
                    "enabled": bool(aero_info.get("enabled")),
                    "identity": bool(aero_info.get("identity", False)),
                    "scale_factors": aero_info.get("scale_factors"),
                }
                if aero_info
                else None
            ),
            "engine_patch_manifest": (
                {
                    "identity": bool(engine_info.get("identity", False)),
                    "thrust_scale": engine_info.get("thrust_scale"),
                    "changes": sorted((engine_info.get("changes") or {}).keys()),
                }
                if engine_info
                else None
            ),
        }
        if variant_mass is not None:
            # Varyantta toplam kütle senaryo mass_kg'a eşitlenir (boş ağırlık
            # JSBSim'den): kırpım olduysa gerçek toplam + neden açıkça burada.
            cg_trim_x_raw = variant_mass.get("cg_trim_x_in")
            result["aircraft_variant"]["mass"] = {
                "empty_mass_kg": round(float(variant_mass["empty_mass_kg"]), 2),
                "empty_mass_lbs": round(float(variant_mass["empty_mass_lbs"]), 2),
                "fuel_lbs": round(float(variant_mass["fuel_lbs"]), 2),
                "target_mass_kg": round(float(variant_mass["target_mass_kg"]), 2),
                "mass_actual_kg": round(float(variant_mass["mass_actual_kg"]), 2),
                "mass_delta_kg": round(float(variant_mass["mass_delta_kg"]), 2),
                "clamped": bool(variant_mass["mass_clamped"]),
                "clamp": variant_mass["mass_clamp"],
                # W12.2 CG kayması (varyant yolu; cg=0'da 0 / 0 / None / fuel)
                "cg_offset_m": round(float(variant_mass.get("cg_offset_m", 0.0)), 4),
                "cg_trim_ballast_lbs": round(
                    float(variant_mass.get("cg_trim_ballast_lbs", 0.0)), 2
                ),
                "cg_trim_x_in": (
                    None if cg_trim_x_raw is None else round(float(cg_trim_x_raw), 3)
                ),
                "fuel_tank_lbs": round(
                    float(variant_mass.get("fuel_tank_lbs", variant_mass["fuel_lbs"])),
                    2,
                ),
            }
    if touchdown_block is not None:
        result["touchdown"] = touchdown_block
    if seg is not None and last_s is not None:
        # W12 D2 parça koşumu (segments.py): pencere sonu uçuş durumu.
        result["segment_end_state"] = {
            "phase": int(m["phase_idx"]),
            "alt_ft": round(float(last_s.get("alt", 0.0)), 2),
            "agl_ft": round(float(last_s.get("agl", 0.0)), 2),
            "vc_kt": round(float(last_s.get("vc", 0.0)) / KT2FPS, 2),
        }
    if telemetry_path is not None:
        flight_result: dict[str, Any] = {
            "scenario_id": str(scenario["scenario_id"]),
            "tier": "tier1",
            "aircraft_id": aircraft_id,
            "autopilot": str(definition["name"]),
            "telemetry_ref": str(telemetry_path).replace("\\", "/"),
            "sample_rate_hz": TELEMETRY_HZ,
            "_rows": writer.rows if writer is not None else 0,
        }
        if variant is not None:
            flight_result["aircraft_model"] = str(variant["model"])
            flight_result["aircraft_def_hash"] = str(variant["cache_key"])
        result["flight_result"] = flight_result
    return result
