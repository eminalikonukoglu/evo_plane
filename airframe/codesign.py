"""W12 D2 (A3) — iki noktalı birlikte tasarım: ``asb.Opti`` + AeroBuildup (codesign).

Plan ``docs/w12_duzeltme_plani_5_ajan.md`` §4 ortak arayüzü, §5 D2 A3 maddeleri
ve S8 / S9 sorunları:

* **S8 — hedef iki nokta:** eski ``optimizer.py`` kanadı deniz seviyesinde
  100 m/s için optimize ediyordu. Bu modül hedefi görevin iki gerçek noktasına
  taşır:

  1. **Seyir — 22.000 ft / 450 kt TAS** (``scenarios.mission.FULL_MISSION``
     SEYIR fazı; TAS yorumu: 22.000 ft'te 450 kt = 231,5 m/s = Mach ≈ 0,741).
     Seviye düz uçuş: ``L = W = mtow·g`` ve ``Cm = 0`` için (α_c, δe_c) gerçek
     AeroBuildup ile trim edilir; sürükleme ``D_c = q_c·S·CD`` ve
     ``L/D_c = CL_req / CD`` aynı trim noktasından gelir.
  2. **Yaklaşma — 1.500 ft** (görev YAKLASMA fazı irtifası) ve W11 yaklaşma
     tanımı: ``CL_approach = CL_max_ll / 1,3²`` (LiftingLine, 150 kt hedef hızı
     civarında; ``V_ref = 1,3·V_s = sqrt(2·W / (ρ·S·CL_approach))`` sabit
     noktada 2 geçişle çözülür). Yaklaşma trimi ``CL = CL_approach`` ve
     ``Cm = 0`` için (α_a, δe_a) gerçek AeroBuildup ile çözülür; ``L/D_a``,
     ``CL_approach``, statik marj ve kumanda türevleri bu noktadan gelir.

* **Amaç — mil başına yakıt (kg/nm):**
  ``fuel_per_nm = TSFC · D / V · 1852``. Türetme: ``TSFC`` [kg/(N·s)] bir
  Newton itki için saniyede yakılan yakıt kütlesidir; seviye düz uçuşta itki
  = sürükleme ``D`` [N] → yakıt debisi ``ṁ = TSFC · D`` [kg/s]; 1 deniz mili
  (1852 m) ``V`` [m/s] hızla ``1852 / V`` saniyede alınır →
  ``fuel_per_nm = TSFC · D · 1852 / V`` [kg/nm]. Yani
  ``fuel_per_nm ∝ TSFC · D / V ∝ TSFC / (V · L/D)``. TSFC sabitleri
  ``TSFC_KG_PER_NS`` (motor tipi başına; ``engine.sfc_scale`` verilmişse
  çarpan olarak uygulanır):

  =========  ==================  ================================================
  tip        TSFC [kg/(N·s)]    gerekçe
  =========  ==================  ================================================
  turbofan   1,8e-5              ≈0,64 lb/(lbf·h) — F100/F110 sınıfı askerî
                                 turbofan seyir bandı 0,6–0,8 lb/(lbf·h);
                                 1 lb/(lbf·h) = 2,8325e-5 kg/(N·s)
  turbojet   2,4e-5              ≈0,85 lb/(lbf·h) — eski nesil turbojet
  piston     2,0e-5              BSFC 0,25 kg/(kW·h) × V_seyir/η_p: 0,25 kg /
                                 (3,6e6 J) = 6,94e-8 kg/(N·m); 231,5 m/s ve
                                 η_p=0,8 → 6,94e-8·231,5/0,8 ≈ 2,0e-5 kg/(N·s)
  =========  ==================  ================================================

  (Piston değeri 450 kt seyir hızına göre türetilmiş eşdeğer TSFC'dir; yavaş
  uçan pistonlu adaylarda gerçek yakıt akışı bu sabitle hafif sapar.)

* **S9 — kütle bütçesi tanıma yazılır:** ``estimate_mass_budget`` sonucu
  yeni tanıma işlenir: ``mass.empty_kg = bütçe empty_kg``,
  ``mtow_kg = max(girdi mtow, empty + payload payı)`` (payload payı =
  ``max(0, girdi mtow − girdi empty)``; yakıt + faydalı yük için ayrılan
  sabit kütle), ``geometry.cg_fraction = bütçe cg_fraction`` (``DEFAULT_LIMIT_BOX``
  cg aralığına kırpılır; kırpılınca ``box_boundary`` uyarısı), ``mass_balance``
  bloğu (``cg_fraction``, ``ixx/iyy/izz/ixz_slug_ft2``, ``items``,
  ``fixed_systems_kg``). KAPI 2 şartı: öneri tanımındaki ``mass.empty_kg`` ile
  ``estimate_mass_budget(öneri).empty_kg`` farkı ≤ %2 — burada birebir 0'dır
  (``constraints["mass_budget"]``).

**``mass_balance`` yazımı (W11 davranışına saygılı):** ``mass_balance_block``
``items`` olarak motor nokta kütlelerini döndürür; ancak W11
``mass_budget._analyse`` bu ``items``'ı ana bileşenlerin (motor zaten
``_resolve_engines`` ile ``primary_mass`` içinde) ÜZERİNE ekler ve açık
sistem dalına geçer (sabit sistem artığı düşer) → motor çift sayımı. Bu yüzden
``items`` alanına girdi tanımındaki mevcut nokta kütleler korunur (genelde
``[]``), motor nokta kütleleri eklenmez; sabit sistemler kütlesi
``fixed_systems_kg`` olarak açık yazılır: girdide varsa o değer, yoksa girdi
tanımının W11 bütçesindeki ``fixed_systems`` bileşeni (artık/asgari pay;
varsayılan tanımda 2056,9 kg) — geometriyle **sabit** taşınır (artık
``mass_balance_block``'un yalnız ``cg_fraction`` + atalet alanları kullanılır;
girdide ``wing_kg_m2`` varsa korunur). Böylece açık sistem dalı devreye girer,
``estimate_mass_budget(öneri)`` birebir aynı ``empty_kg`` değerini verir ve
bütçe tanımlı boş kütleden bağımsız olarak geometriyle birlikte evrilir:
kanat/kuyruk/gövde kütlesi büyürse boş kütle ve ``mtow_kg`` (payload payı
korunarak) büyür (S9).

**Yöntem (``asb.Opti`` + gerçek AeroBuildup):**

1. ``genes`` istekleri adım bandına ve sabit sınırlara kırpılır → **hedef
   (gen) noktası**; bu tanım kütle bütçesi yazılarak kurulur (``_build_candidate``)
   ve gerçek AeroBuildup ile iki noktada değerlendirilir (``_eval_two_point``:
   α probu, elevatör/aileron türev koşumları, Newton trim, LiftingLine
   ``CL_max_ll``, kararlılık türevleri; W11 ``aero_model`` iç yardımcıları
   ``_build_geometry`` / ``_deflected_run`` / ``_lifting_line_stall``
   yeniden kullanılır).
2. Hedef etrafında **tasarım duyarlılıkları** gerçek AeroBuildup koşumlarıyla
   sonlu farklarla ölçülür (7 şekil değişkeni: açıklık, alan, sivrilme, uç
   burulma, süpürme, kuyruk hacmi, kalınlık; her biri iki noktada vektörel α
   probu + LiftingLine; kütle/CG duyarlılıkları ``estimate_mass_budget``'tan).
   Kamber Opti değişkeni DEĞİLDİR; hedef (gen) değerinde sabit kalır (W12.7:
   doğrusal yakıt vekili kamberi ±0,005 güven bölgesi sınırına itiyordu;
   A1 dürüst arıza fiziğiyle taban gövdede bile +0,00125 kamber engine/flap
   arıza inişlerini bozuyordu — P0 17/20 → 20/20).
3. ``asb.Opti`` (IPOPT) yerel NLP'si çözülür: değişkenler tasarım deltaları
   (açıklık b, alan S, sivrilme, burulma, süpürme, kuyruk hacmi, kalınlık,
   CG) + iki noktanın trim değişkenleri (α_c, δe_c, α_a, δe_a); amaç
   seyir ``fuel_per_nm`` (AeroBuildup probundan kalibre edilmiş CD(CL) polari
   + kütle bütçesi duyarlılığı ile); kısıtlar: iki noktada ``CL``/``Cm``
   eşitlikleri, statik marj [0,02, 0,40], kanat yüklemesi [80, 650] kg/m²,
   kök eğilme momenti, yaklaşma hızı, değişken sınırları. Çözüm **güven
   bölgesi** içindedir: b/S ±%1, sivrilme ±0,015, burulma ±0,25°, süpürme
   ±0,5°, kuyruk hacmi ±0,025, CG ±0,005, kalınlık ±0,0025 (W12.7: eski
   ±%2/±0,03/±0,5°/±1°/±0,05/±0,01/±0,005 değerleri doğrusal vekilde her
   değişkeni sınıra itiyordu — hedef tabanla aynıyken bile 9 koordineli delta
   üretip P0 gövdesini 17/20'ye düşürüyordu; gen kimliğini korur, D3'te 16
   CMA-ES adayı aynı optimuma çökmesin diye ``genes`` adayın bölgesini seçer,
   Opti trim'i ve yerel ince ayarı çözer). Opti iç kısıt
   payları yerel model hatasına karşıdır: statik marj bandı ±0,005 daraltılır
   ([0,025, 0,395]), kanat yüklemesi / eğilme / yaklaşma hızı %0,5 payla
   sınırlanır; nihai tanım yine tam bantla ([0,02, 0,40] vb.) denetlenir.
4. Opti çözümü sıkı adım/kutu kırpmasından geçirilir, kurulur, kütle bütçesi
   yazılır ve gerçek AeroBuildup ile iki noktada yeniden değerlendirilir;
   ``screen_definition`` (W11) kapısından geçirilir. Opti adayı engelleyici
   bir kısıtı ya da ekranı geçemezse hedef (gen) noktası sınanır; o geçerse
   hedef dondurulur (``opti.fallback_to_target=True``), o da geçmezse
   ``ok=False`` + nedenler döner.

**Kabul edilen ``genes`` anahtarları (10):** ``wingspan_m``, ``wing_area_m2``,
``sweep_deg``, ``taper``, ``tip_twist_deg``, ``camber``, ``thickness``,
``tail_volume_ratio``, ``cg_fraction``, ``control_surface_scale``. Eksik
anahtarlar girdi tanımından / ``morph_genes``'ten (yoksa ``planform.stations``
kök/uç kord oranı ve uç burulması; o da yoksa ``MorphGenes()`` varsayılanları
0 / 0,4 / 0,12 / 1,0 / 0,0) alınır. **Bilinmeyen anahtar ya da sayısal
olmayan/sonlu olmayan değer → istisna atılmaz:** ``ok=False``, ``aircraft_def
= None``, ``constraints["genes"]`` ve ``reasons`` açıklaması döner. ``genes``
sözlük değilse ``TypeError``, ``max_step`` pozitif sonlu sayı değilse
``ValueError`` (çağıran hatası).

**Adım sınırları (``max_step=0,10`` varsayılanı; ``max_step`` ile doğrusal
ölçeklenir):** açıklık ve alan göreli ``±max_step`` (|b_new/b_old − 1| ≤
max_step, |S_new/S_old − 1| ≤ max_step); süpürme ``±45°·max_step`` (±4,5°);
sivrilme ±0,15; uç burulma ±1,5°; kamber ±0,02; kalınlık ±0,02; kuyruk hacmi
±0,10; CG ±0,05; kumanda yüzeyi ölçeği ±0,15 (son yedi değer ``max_step/0,10``
ile ölçeklenir); motor itkisi göreli ±2·max_step (±%20). Sıra: istek → **adım bandı** → **sabit sınırlar** (geometri
için ``DEFAULT_LIMIT_BOX``, ``LimitBox.clamp`` ile aynı; morph genleri için
``MorphGenes`` sınırları) = kesişim; ikisi de uygulanır. Adım kırpması
``constraints["step_limit"]``'ta, kutu kırpması ``box_boundary`` /
``limit_box``'ta raporlanır.

**CG geni:** ``genes`` içinde ``cg_fraction`` AÇIKÇA verilirse tasarım CG'si
olarak ``mass_balance.cg_fraction`` override edilir (adım + kutu sınırına
tabi; W11 bütçesi ataleti bu CG'ye taşır). Verilmezse yazılan CG kütle
bütçesinin bileşen CG'sidir (``estimate_mass_budget`` ham ``cg_fraction``'ı,
kutuya kırpılarak); girdi tanımın ``geometry.cg_fraction`` değeri yalnız
kuyruk kolu ankrajı için kullanılır.

**``morph_genes`` / ``planform`` güncellemesi:** ``morph_genes`` kanonik 5-gen
sözlüğü yazılır (``camber``, ``camber_pos``, ``thickness``, ``taper``,
``tip_twist_deg``). ``planform.stations`` varsa her istasyonun ``chord_m``
(doğrusal sivrilme: ``c_root = 2S/(b(1+λ))``), ``le_x_m`` (gövde x ileri +;
geriye süpürme uçta negatif: ``−tan(sweep)·y_frac·b/2``), ``twist_deg``
(``tip_twist·y_frac``) ve ``naca4`` profillerin ``m/p/t`` değerleri yeni
geometriyle güncellenir (kulfan profillere dokunulmaz); planform bloğu
yoksa eklenmez.

**Kısıtlar (``constraints`` sözlüğü; her giriş ``{ok, value, limit, reason?}``):**

* ``static_margin`` — yaklaşma noktası AeroBuildup kararlılık türevlerinden
  ``(x_np − x_cg)/MAC``; bant ``[0,02, 0,40]`` (W11 ``screen_definition`` ile
  aynı sabitler).
* ``approach_speed`` — ``value`` = yaklaşma referans hızı ``V_ref`` [kt]
  (``sqrt(2·mtow·g/(ρ_app·S·CL_approach))``, ρ 1.500 ft); tavan
  ``V_ref_limit = (1 + 0,10) · V_ref(girdi tanımı)`` (girdi = Gen-0/ebeveyn;
  W11 AeroBuildup modeli flapsız CL_max_ll ≈ 0,67 → taban V_ref ≈ 258 kt;
  150 kt operasyonel hedef bu modelin dışındadır, bu yüzden tavan göreli
  %10'dur). Ayrıca ``CL_approach ∈ [0,15, 0,95]`` (W11 ekranı ile aynı).
* ``root_bending_moment`` — ``M_kök = (b/2)·(W/2) = W·b/4`` [N·m] (Yarı
  açıklık × toplam ağırlık/2; yük kanat ucunda yoğunlaşmış muhafazakâr üst
  sınır). Tavan ``1,25 × Gen-0 referansı``; Gen-0 referansı donmuş sözleşme
  örneği ``AircraftDefinition.example()`` (b = 9,96 m, MTOW = 12.000 kg →
  293,0 kN·m; tavan 366,3 kN·m).
* ``wing_loading`` — ``mtow_kg / S ∈ [80, 650]`` kg/m² (W11 ekranı ile aynı).
* ``control_authority`` — yaklaşma noktası türevleri: elevatör
  ``|dCm/dδe|·δe_max ≥ 0,05``, aileron ``|dCl/dδa| ≥ 0,002 1/°`` ve sürekli
  yatış hızı ``≥ 25 °/s`` (W11 ekran formülü/sabitleri; son kapı yine
  ``screen_definition``).
* ``trim`` — iki noktada trim yakınsadı (|ΔCL| ≤ 0,025, |Cm| ≤ 0,025; W11
  ``_compute_trim`` toleransları) ve ``|δe| ≤ 0,85·δe_max``.
* ``limit_box`` — ``AircraftDefinition.validate_limits(DEFAULT_LIMIT_BOX)``
  ihlali yok (kırpma sonrası boş).
* ``mass_budget`` — KAPI 2: ``|mass.empty_kg − bütçe empty_kg| / bütçe ≤ %2``
  (pratikte 0).
* ``screen`` — W11 ``screen_definition(öneri)`` sonucu (``ok`` ve nedenler).
* ``box_boundary`` — **uyarı niteliğinde** (``blocking: False``): herhangi bir
  tasarım değişkeni (açıklık, alan, süpürme, kuyruk hacmi, CG, kumanda ölçeği)
  kutu sınırında (tolerans 1e-6) ise ``ok=False`` + ``warning`` metni
  ``"kisit eksik: <alan> <üst|alt> sınırda (<değer>)"``; bu giriş **engelleyici
  değildir** (``result["ok"]``'u değiştirmez) ama ``reasons``'a yazılır.
  CG bütçeden kırpıldıysa ``value`` içinde ``cg_budget_raw`` görünür.
* ``step_limit`` — bilgi: hangi değişken adım sınırına dayandı
  (``clamped``), ``blocking: False``.

**``result["ok"]`` anlamı:** öneri üretildi ve uygulanabilir — engelleyici
kısıtların (``static_margin, approach_speed, root_bending_moment,
wing_loading, control_authority, trim, limit_box, mass_budget, screen``)
hepsi ``ok`` ve tanım ``AircraftDefinition.from_dict`` geçerli. Kutu
sınırına dayanma uyarısı, adım kırpması ve fallback notu engel değildir.
``reasons``: ``ok=False`` iken engelleyici nedenler (``"<kısıt>: ..."`` /
``"screen:<neden>"``) + uyarılar; ``ok=True`` iken yalnızca uyarılar
(``"kisit eksik: ..."``, fallback notu) — uyarı yoksa boştur.

**``predicted`` alanları (deterministik):** ``fuel_per_nm_kg``,
``fuel_flow_kg_s``, ``ld_cruise``, ``ld_approach``, ``cl_approach``,
``cl_max_ll``, ``cl_required_cruise``, ``static_margin``,
``static_margin_consistency``, ``trim_alpha_cruise_deg``,
``trim_delta_e_cruise_deg``, ``trim_alpha_approach_deg``,
``trim_delta_e_approach_deg``, ``trim_converged_cruise``,
``trim_converged_approach``, ``cd_cruise``, ``cd_approach``,
``drag_cruise_n``, ``thrust_required_n``, ``drag_approach_n``, ``empty_kg``,
``mtow_kg``, ``wing_loading_kg_m2``, ``mass_budget_empty_kg``,
``mass_budget_diff_pct``, ``wingspan_m``, ``wing_area_m2``,
``aspect_ratio``, ``mean_chord_m``, ``mac_m``, ``v_ref_approach_ms``,
``v_ref_approach_kt``, ``approach_speed_target_kt``, ``approach_altitude_ft``,
``cruise_altitude_ft``, ``cruise_speed_kt``, ``mach_cruise``, ``q_cruise_pa``,
``q_approach_pa``, ``tsfc_kg_per_ns``, ``elevator_authority``,
``aileron_dcl_ddelta_deg``, ``roll_rate_dps``, ``root_bending_moment_nm``,
``cg_fraction``, ``cg_budget_raw``, ``cg_clamped``, ``x_cg_m``, ``x_np_m``,
``fixed_systems_kg``, ``engine_type``, ``engine_sfc_scale``,
``aero_buildup_calls``.

**Ek üst düzey anahtarlar:** ``opti`` (çözücü durumu, tasarım deltaları, trim
değerleri, geri dönüş bilgisi, AeroBuildup çağrı sayıları — deterministik),
``timing_s`` (duvar saati ölçümleri; determinizm karşılaştırmasının DIŞINDA),
``codesign_version``.

**Determinizm ve süre:** Rastgelelik yoktur; aynı ``(aircraft_def, genes,
max_step)`` için ``timing_s`` dışındaki tüm alanlar birebir aynıdır. Sıcak
çağrı ölçümü ≈ 2,4–3,0 s'dir (hedef değerlendirme ≈ 0,65 s + duyarlılıklar
≈ 0,93 s + Opti ≈ 0,03 s (ilk IPOPT kurulumu ≈ 0,7 s) + aday değerlendirme
≈ 0,66 s + ``screen_definition`` ≈ 0,45 s; hedef ≤ 3–6 s). Süreç içindeki
ilk çağrı tembel ``import aerosandbox`` (bu ortamda ≈ 12 s) + ilk IPOPT
kurulumuyla ≈ 15–16 s sürer; ölçüm/performans testleri ısınmış çağrıyı (ikinci
çağrı) ölçmelidir. Girdi (``aircraft_def`` ve ``genes``) mutasyona
uğratılmaz; ``AircraftDefinition.from_dict(new_def)`` geçerli ve kayıpsızdır.
``aircraft_id`` / ``generation`` değiştirilmez (nesil artışı çağırana aittir).

**Dürüst sınırlar:** AeroBuildup yarı ampirik bir yöntemdir (W11 notu);
mutlak doğruluk değil geometriye duyarlı, deterministik bir tasarım
değerlendirmesidir. Yaklaşma noktası W11'in ``1,3·V_s`` tanımını kullanır
(flapsız model; operasyonel 150 kt hedefiyle fark yukarıda açıklandı).
``tails`` bloğu olan tanımlarda (aile presetleri) kuyruk alanları bloktan
gelir; ``tail_volume_ratio`` geni o tanımlarda aero modelini değiştirmez
(D3 konvansiyonel aile = bloksuz varsayılan tanım olduğundan etkilenmez).
Yaklaşma hızı tavanı göreli (girdi tanımına +%10), kök eğilme tavanı Gen-0
örneğine göre sabittir. Kontrol yüzeyi türevleri yerel modelde sabit kabul
edilir (güven bölgesi içinde değişimi küçük); nihai karar gerçek AeroBuildup
değerlendirmesi + ``screen_definition`` ile verilir.

Sahiplik: W12 D2 A3 (plan §3: ``airframe/*``).
"""

from __future__ import annotations

import copy
import math
import time
from typing import Any

import numpy as np

from . import aero_model as _aero
from .definition import AircraftDefinition
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox
from .mass_budget import estimate_mass_budget, mass_balance_block
from .morphology import MORPH_GENE_KEYS, MorphGenes
from .screening import (
    MAX_CL_APPROACH,
    MAX_STATIC_MARGIN,
    MAX_WING_LOADING_KG_M2,
    MIN_AILERON_CL_DELTA_DEG,
    MIN_CL_APPROACH,
    MIN_ELEVATOR_AUTHORITY,
    MIN_ROLL_RATE_DPS,
    MIN_STATIC_MARGIN,
    MIN_WING_LOADING_KG_M2,
    TRIM_DEFLECTION_MARGIN,
    screen_definition,
)

__all__ = [
    "APPROACH_ALT_FT",
    "APPROACH_SPEED_MARGIN",
    "APPROACH_SPEED_TARGET_KT",
    "CODESIGN_VERSION",
    "CRUISE_ALT_FT",
    "CRUISE_SPEED_KT",
    "GENE_KEYS",
    "ROOT_BENDING_LIMIT_NM",
    "ROOT_BENDING_REF_NM",
    "TSFC_KG_PER_NS",
    "propose_airframe",
]

#: Sonuç sözlüğü şema sürümü (``result["codesign_version"]``).
CODESIGN_VERSION: str = "w12_codesign/1.0"

#: Fiziksel/sözleşme sabitleri (W11/SI sözleşmesi ile aynı).
G0: float = 9.80665
KT_TO_MS: float = 0.5144444444444445
FT_TO_M: float = 0.3048
NM_TO_M: float = 1852.0

#: İki hedef nokta — ``scenarios.mission.FULL_MISSION`` SEYIR ve YAKLASMA
#: fazları (SEYIR hızı görev sözleşmesinde TAS yorumlanır; YAKLASMA hızı A2
#: otopilotunun varsayılan yaklaşma hedefi ``fw_approach_speed_kt = 150 kt``).
CRUISE_ALT_FT: float = 22000.0
CRUISE_SPEED_KT: float = 450.0
APPROACH_ALT_FT: float = 1500.0
APPROACH_SPEED_TARGET_KT: float = 150.0

#: W11 yaklaşma hızı çarpanı: V_ref = 1,3·V_s → CL_approach = CL_max / 1,3².
VREF_STALL_FACTOR: float = 1.3

#: Motor tipi başına itki özgül yakıt tüketimi [kg/(N·s)] (docstring türetmesi).
TSFC_KG_PER_NS: dict[str, float] = {
    "turbofan": 1.8e-5,
    "turbojet": 2.4e-5,
    "piston": 2.0e-5,
}
DEFAULT_TSFC_KG_PER_NS: float = 1.8e-5

#: Göreli kısıt payları (docstring "Kısıtlar").
APPROACH_SPEED_MARGIN: float = 0.10
ROOT_BENDING_MARGIN: float = 0.25

#: Gen-0 kök eğilme referansı — donmuş sözleşme örneği ``AircraftDefinition.example()``
#: (b = 9,96 m, MTOW = 12.000 kg): M_ref = MTOW·g·b/4 = 293,0 kN·m.
_GEN0_EXAMPLE = AircraftDefinition.example()
ROOT_BENDING_REF_NM: float = (
    float(_GEN0_EXAMPLE.mass.mtow_kg) * G0 * float(_GEN0_EXAMPLE.geometry.wingspan_m) / 4.0
)
ROOT_BENDING_LIMIT_NM: float = ROOT_BENDING_REF_NM * (1.0 + ROOT_BENDING_MARGIN)

#: Kabul edilen ``genes`` anahtarları (sıra sabit; docstring'e bkz.).
GENE_KEYS: tuple[str, ...] = (
    "wingspan_m",
    "wing_area_m2",
    "sweep_deg",
    "taper",
    "tip_twist_deg",
    "camber",
    "thickness",
    "tail_volume_ratio",
    "cg_fraction",
    "control_surface_scale",
    "engine_thrust_n",
)

#: Limit kutusu alanı olan genler (kutu sınırı uyarısı bunlara bakar).
_BOX_GENE_KEYS: tuple[str, ...] = (
    "wingspan_m", "wing_area_m2", "sweep_deg", "tail_volume_ratio",
    "cg_fraction", "control_surface_scale",
)

#: MorphGenes sınırları (geometri dışı genler).
_MORPH_BOUNDS: dict[str, tuple[float, float]] = {
    "taper": (0.25, 1.0),
    "tip_twist_deg": (-10.0, 5.0),
    "camber": (0.0, 0.09),
    "camber_pos": (0.20, 0.60),
    "thickness": (0.05, 0.20),
}

#: Motor başına azami itki geni [N] (W12.9). Alt sınır uçuşla ölçüldü: 2 × 42 kN
#: tek motorla kalkışta 4/4 başarılı, 2 × 35 kN 4/4 kaza → payla 45 kN.
ENGINE_THRUST_BOUNDS_N: tuple[float, float] = (45_000.0, 90_000.0)
#: İtki geninin nesil başına göreli adımı (``max_step`` katı; 0,10'da ±%20).
_ENGINE_STEP_FACTOR: float = 2.0
#: Kısmi güç verimi: sabit rota yakıtının toplam itkiye göreli duyarlılığı.
#: Ölçüm (taban gövde, 12 tam görev): 2 × 76/60/50/42 kN → %0/−2,5/−3,9/−4,6.
ENGINE_PART_LOAD_SLOPE: float = 0.115
ENGINE_PART_LOAD_REF_N: float = 152_000.0

#: ``max_step=0,10`` için adım sınırı büyüklükleri (``max_step/0,10`` ile ölçeklenir).
_STEP_ABS_AT_0P10: dict[str, float] = {
    "taper": 0.15,
    "tip_twist_deg": 1.5,
    "camber": 0.02,
    "thickness": 0.02,
    "tail_volume_ratio": 0.10,
    "cg_fraction": 0.05,
    "control_surface_scale": 0.15,
}
_STEP_SWEEP_DEG_AT_MAXSTEP: float = 45.0  # ±45°·max_step (0,10'da ±4,5°)

#: Opti tasarım değişkenleri (sıra sabit) ve güven bölgesi yarıçapları.
#: W12.7: kamber Opti değişkeni değil (hedef değerinde sabit); güven bölgesi
#: eski yarıçapının yarısı — doğrusal yakıt vekili her değişkeni sınıra
#: ittiğinden Opti adayı hedef (gen) noktasından gereksiz uzaklaşıyordu.
_OPT_SHAPE_VARS: tuple[str, ...] = (
    "wingspan_m", "wing_area_m2", "taper", "tip_twist_deg", "sweep_deg",
    "tail_volume_ratio", "thickness",
)
_OPT_VARS: tuple[str, ...] = (*_OPT_SHAPE_VARS, "cg_fraction")
_TRUST_REL: dict[str, float] = {"wingspan_m": 0.01, "wing_area_m2": 0.01}
_TRUST_ABS: dict[str, float] = {
    "taper": 0.015, "tip_twist_deg": 0.25, "sweep_deg": 0.5, "tail_volume_ratio": 0.025,
    "cg_fraction": 0.005, "thickness": 0.0025,
}

#: Sonlu fark duyarlılık adımları (gerçek AeroBuildup koşumları).
_FD_REL: dict[str, float] = {"wingspan_m": 0.01, "wing_area_m2": 0.01}
_FD_ABS: dict[str, float] = {
    "taper": 0.02, "tip_twist_deg": 0.5, "sweep_deg": 1.0, "tail_volume_ratio": 0.02,
    "thickness": 0.004,
}
#: Vektörel α probu (derece): CL/Cm doğrusal, CD(CL) ikinci derece fit.
_PROBE_ALPHAS_DEG: tuple[float, float, float] = (-2.0, 2.0, 6.0)
#: Kütle bütçesi fark sınırı (KAPI 2, %).
MASS_BUDGET_TOL_PCT: float = 2.0
#: Kutu sınırı toleransı (mutlak; geometri değerleri m / derece / kesir).
BOX_BOUNDARY_TOL: float = 1e-6
#: Trim yakınsama toleransları (W11 ``aero_model._compute_trim`` ile aynı).
TRIM_TOL_CL: float = 0.025
TRIM_TOL_CM: float = 0.025
TRIM_MAX_ITERS: int = 2
#: Opti kütle yumuşak-max / CG yumuşak-kırpma epsilonları.
_SOFT_MAX_MASS_EPS_KG: float = 0.5
_SOFT_CLIP_EPS: float = 1e-4
#: Opti iç kısıt payları: yerel model hatasına karşı nihai tasarımın kısıt
#: sınırına tam yapışmaması için (statik marj ±0,005; diğerleri göreli %0,5).
_OPTI_SM_PAD: float = 0.005
_OPTI_BAND_PAD_FRAC: float = 0.005


# =============================================================================
# 1) Sayısal yardımcılar
# =============================================================================


def _is_num(value: Any) -> bool:
    """``bool`` hariç sonlu gerçek sayı mı?"""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _clamp(value: float, lo: float, hi: float) -> float:
    """Değeri [lo, hi] aralığına sıkıştırır."""
    value = float(value)
    if value < lo:
        return float(lo)
    if value > hi:
        return float(hi)
    return value


def _clean(value: float) -> float:
    """``-0.0`` ve 1e-12 altı gürültüyü 0.0'a normalize eder (deterministik çıktı)."""
    number = float(value)
    return 0.0 if abs(number) < 1e-12 else number


def _count(counter: dict[str, int] | None, key: str) -> None:
    """Sayaç sözlüğünü artırır (``None`` ise hiçbir şey yapmaz)."""
    if counter is not None:
        counter[key] = int(counter.get(key, 0)) + 1


def _short_error(exc: BaseException) -> str:
    """İstisnayı tek satırlık kısa durum koduna indirger (IPOPT çözücü durumu)."""
    text = str(exc)
    if "Infeasible_Problem_Detected" in text:
        return "infeasible"
    if "Maximum_Iterations_Exceeded" in text:
        return "max_iter"
    if "Restoration_Failed" in text:
        return "restoration_failed"
    first = " ".join(text.split())[:120]
    return f"{type(exc).__name__}: {first}"


# =============================================================================
# 2) AeroBuildup değerlendirme yardımcıları (gerçek koşumlar)
# =============================================================================


def _vec3(result: dict[str, Any], key: str, n: int) -> np.ndarray:
    """AeroBuildup vektörel sonucundan ilk ``n`` değeri float diziye çevirir."""
    return np.asarray(result[key], dtype=float).reshape(-1)[:n]


def _probe_coeffs(
    bundle: Any, atm: Any, velocity: float, *, counter: dict[str, int] | None = None
) -> dict[str, Any]:
    """Vektörel α probu (δ=0): CL0, CLa, Cm0, Cma ve CD(CL) ikinci derece polari.

    Üç α noktası (``_PROBE_ALPHAS_DEG``: −2°, 2°, 6°) tek ``AeroBuildup.run()``
    çağrısıyla ve gerçek AeroBuildup ile koşulur. ``CLa/Cma`` 1/rad; ``CD_poly``
    ``[a, b, k]`` → ``CD ≈ a + b·CL + k·CL²`` (CL=0'da CD0, ikinci derece terim
    indüklenmiş sürükleme eğimi). ``sm_probe = −Cma/CLa`` (Sm hakkında CG'ye
    göre ölçülen Cm'den; W11 tutarlılık ilişkisi).
    """
    asb = _aero._require_aerosandbox()
    alphas = np.asarray(_PROBE_ALPHAS_DEG, dtype=float)
    n = alphas.size
    op = asb.OperatingPoint(atmosphere=atm, velocity=float(velocity), alpha=alphas, beta=0.0)
    ab = asb.AeroBuildup(airplane=bundle.airplane, op_point=op)
    res = ab.run()
    _count(counter, "aero_buildup")
    cl = _vec3(res, "CL", n)
    cd = _vec3(res, "CD", n)
    cm = _vec3(res, "Cm", n)
    if not (np.all(np.isfinite(cl)) and np.all(np.isfinite(cd)) and np.all(np.isfinite(cm))):
        raise ValueError("AeroBuildup α probu sonlu olmayan katsayı döndürdü")
    a_rad = np.radians(alphas)
    design = np.column_stack([np.ones(n), a_rad])
    cl0, cla = np.linalg.lstsq(design, cl, rcond=None)[0]
    cm0, cma = np.linalg.lstsq(design, cm, rcond=None)[0]
    poly_design = np.column_stack([np.ones(n), cl, cl * cl])
    cd_poly = np.linalg.solve(poly_design, cd)
    cla_f = float(cla)
    cma_f = float(cma)
    return {
        "CL0": float(cl0),
        "CLa": cla_f,
        "Cm0": float(cm0),
        "Cma": cma_f,
        "CD_poly": [float(v) for v in cd_poly],
        "sm_probe": float(-cma_f / cla_f) if abs(cla_f) > 1e-9 else None,
    }


def _deflected_deriv(
    bundle: Any,
    atm: Any,
    velocity: float,
    weights: dict[str, float],
    keys: tuple[str, ...],
    *,
    dmax_deg: float,
    counter: dict[str, int] | None = None,
) -> dict[str, float]:
    """Sanal kanal türevi (δ=0'dan ileri fark, h = min(1°, 0,25·δ_max); W11 deseni)."""
    asb = _aero._require_aerosandbox()
    h = max(min(1.0, 0.25 * float(dmax_deg)), 0.05)
    op = asb.OperatingPoint(atmosphere=atm, velocity=float(velocity), alpha=0.0, beta=0.0)
    ab = asb.AeroBuildup(airplane=bundle.airplane, op_point=op)
    base = ab.run()
    _count(counter, "aero_buildup")
    res = _aero._deflected_run(ab, bundle.cs_names, {n: w * h for n, w in weights.items()})
    _count(counter, "aero_buildup")
    out: dict[str, float] = {"h_deg": float(h)}
    for key in keys:
        value = (_aero._scalar(res[key]) - _aero._scalar(base[key])) / h
        out[key] = float(value) if math.isfinite(float(value)) else 0.0
    return out


def _clmax_ll(
    bundle: Any, atm: Any, velocity: float, *, counter: dict[str, int] | None = None
) -> float | None:
    """İzole kanat LiftingLine ``CL_max_ll`` (W11 ``_lifting_line_stall``)."""
    asb = _aero._require_aerosandbox()
    res = _aero._lifting_line_stall(asb, bundle.wing_only_airplane, atm, float(velocity), [])
    _count(counter, "lifting_line")
    value = res.get("CL_max_ll")
    if not _is_num(value) or float(value) <= 0.0:
        return None
    return float(value)


def _failed_trim(cl_target: float, note: str) -> dict[str, Any]:
    """Trim çözülemediğinde NaN'siz boş trim bloğu."""
    return {
        "converged": False,
        "alpha_deg": None,
        "delta_deg": None,
        "CL": None,
        "CD": None,
        "Cm": None,
        "LD": None,
        "iterations": 0,
        "cl_required": float(cl_target),
        "note": note,
    }


def _trim_point(
    bundle: Any,
    atm: Any,
    velocity: float,
    cl_target: float,
    coeffs: dict[str, Any],
    elev_deriv: dict[str, float],
    weights: dict[str, float],
    dmax_deg: float,
    *,
    counter: dict[str, int] | None = None,
) -> dict[str, Any]:
    """(α, δe) trim: CL = cl_target ve Cm = 0 (doğrusal çözüm + AeroBuildup Newton).

    W11 ``aero_model._compute_trim`` kalıbı: doğrusal türev çözümü (α, δe),
    ardından en çok ``TRIM_MAX_ITERS`` Newton düzeltmesi; her değerlendirme
    gerçek ``AeroBuildup`` (``_deflected_run``) koşumudur. Yakınsama:
    ``|CL − cl_target| ≤ TRIM_TOL_CL`` ve ``|Cm| ≤ TRIM_TOL_CM``.
    """
    asb = _aero._require_aerosandbox()
    if not math.isfinite(cl_target) or cl_target <= 0.0:
        return _failed_trim(cl_target if math.isfinite(cl_target) else 0.0, "CL hedefi geçersiz")
    a = float(coeffs["CLa"]) * math.pi / 180.0
    c = float(coeffs["Cma"]) * math.pi / 180.0
    b = float(elev_deriv["CL"])
    d = float(elev_deriv["Cm"])
    det = a * d - b * c
    if abs(det) < 1e-12 or abs(a) < 1e-12 or not weights:
        return _failed_trim(cl_target, "elevator otoritesi yok / determinant ~0")
    rhs1 = float(cl_target) - float(coeffs["CL0"])
    rhs2 = -float(coeffs["Cm0"])
    alpha = (rhs1 * d - b * rhs2) / det
    delta = (a * rhs2 - c * rhs1) / det
    if abs(delta) > dmax_deg:
        delta = math.copysign(dmax_deg, delta)
        alpha = (rhs1 - b * delta) / a
    alpha = _clamp(alpha, -10.0, 25.0)
    ab = asb.AeroBuildup(
        airplane=bundle.airplane,
        op_point=asb.OperatingPoint(
            atmosphere=atm, velocity=float(velocity), alpha=float(alpha), beta=0.0
        ),
    )
    best: dict[str, Any] | None = None
    for iterations, it in enumerate(range(TRIM_MAX_ITERS + 1), start=1):
        ab.op_point = asb.OperatingPoint(
            atmosphere=atm, velocity=float(velocity), alpha=float(alpha), beta=0.0
        )
        res = _aero._deflected_run(
            ab, bundle.cs_names, {n: w * float(delta) for n, w in weights.items()}
        )
        _count(counter, "aero_buildup")
        cl = _aero._scalar(res["CL"])
        cd = _aero._scalar(res["CD"])
        cm = _aero._scalar(res["Cm"])
        if not (math.isfinite(cl) and math.isfinite(cd) and math.isfinite(cm)):
            break
        best = {
            "converged": False,
            "alpha_deg": float(alpha),
            "delta_deg": float(delta),
            "CL": float(cl),
            "CD": float(cd),
            "Cm": float(cm),
            "LD": float(cl / cd) if cd > 1e-9 else None,
            "iterations": iterations,
            "cl_required": float(cl_target),
        }
        if abs(cl - cl_target) <= TRIM_TOL_CL and abs(cm) <= TRIM_TOL_CM:
            best["converged"] = True
            break
        if it >= TRIM_MAX_ITERS:
            break
        r1 = cl_target - cl
        r2 = -cm
        da = (r1 * d - b * r2) / det
        dd = (a * r2 - c * r1) / det
        delta_new = delta + dd
        alpha_new = alpha + da
        if abs(delta_new) > dmax_deg:
            dd_eff = math.copysign(dmax_deg, delta_new) - delta
            delta_new = delta + dd_eff
            alpha_new = alpha + (r1 - b * dd_eff) / a
        alpha = _clamp(alpha_new, -10.0, 25.0)
        delta = float(delta_new)
    if best is None:
        return _failed_trim(cl_target, "AeroBuildup trim koşumu sonlu değer döndürmedi")
    return best


def _eval_two_point(
    definition: Any,
    *,
    counter: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Bir tanımı iki hedef noktada gerçek AeroBuildup ile değerlendirir.

    Seyir (22.000 ft, 450 kt TAS): CL_req = W/(q·S), (α, δe) trim, CD, D,
    L/D, ``fuel_per_nm_kg``. Yaklaşma (1.500 ft): 150 kt hızında LiftingLine
    ``CL_max_ll`` → ``CL_approach = CL_max_ll/1,3²`` → ``V_ref`` (2 geçiş;
    ikinci geçiş LiftingLine V_ref'te) → ``CL = CL_approach`` trim, CD, L/D,
    statik marj (α=0 kararlılık türevleri) ve kumanda otoritesi türevleri.

    Raises:
        ImportError: AeroSandbox yoksa.
        ValueError: Tanım/geometri geçersizse ya da AeroBuildup sonlu olmayan
            değer döndürürse.
    """
    asb = _aero._require_aerosandbox()
    data = _aero._normalize_definition(definition)
    bundle = _aero._build_geometry(data, include_fuselage=True)
    geo = data["geometry"]
    b = float(geo["wingspan_m"])
    S = float(geo["wing_area_m2"])
    mass_blk = data.get("mass") if isinstance(data.get("mass"), dict) else {}
    empty = float(mass_blk["empty_kg"])
    mtow = float(mass_blk["mtow_kg"])
    W = mtow * G0
    engine = data.get("engine") if isinstance(data.get("engine"), dict) else {}
    etype = str(engine.get("type", "turbofan"))
    sfc_raw = engine.get("sfc_scale")
    sfc_scale = float(sfc_raw) if _is_num(sfc_raw) and float(sfc_raw) > 0.0 else 1.0
    tsfc = (
        TSFC_KG_PER_NS.get(etype, DEFAULT_TSFC_KG_PER_NS)
        * sfc_scale
        * _part_load_factor(engine)
    )
    elev = bundle.control["channels"]["elevator"]
    ail = bundle.control["channels"]["aileron"]
    weights_e = dict(elev["weights"])
    dmax_e = float(elev["delta_max_deg"])

    # ---- 1) Seyir: 22.000 ft, 450 kt TAS, seviye düz uçuş -------------------
    atm_c = asb.Atmosphere(altitude=CRUISE_ALT_FT * FT_TO_M)
    V_c = CRUISE_SPEED_KT * KT_TO_MS
    rho_c = float(atm_c.density())
    a_c = float(atm_c.speed_of_sound())
    q_c = 0.5 * rho_c * V_c * V_c
    cl_req_c = W / (q_c * S)
    probe_c = _probe_coeffs(bundle, atm_c, V_c, counter=counter)
    deriv_e_c = _deflected_deriv(
        bundle, atm_c, V_c, weights_e, ("CL", "CD", "Cm"), dmax_deg=dmax_e, counter=counter
    )
    if elev["available"] and weights_e:
        trim_c = _trim_point(
            bundle, atm_c, V_c, cl_req_c, probe_c, deriv_e_c, weights_e, dmax_e,
            counter=counter,
        )
    else:
        trim_c = _failed_trim(cl_req_c, "elevator kanalı yok")
    drag_c = q_c * S * float(trim_c["CD"]) if trim_c["CD"] is not None else None
    fuel_flow = tsfc * drag_c if drag_c is not None else None
    fuel_nm = fuel_flow * NM_TO_M / V_c if fuel_flow is not None else None

    # ---- 2) Yaklaşma: 1.500 ft, V_ref = 1,3·V_s (W11 tanımı) ----------------
    atm_a = asb.Atmosphere(altitude=APPROACH_ALT_FT * FT_TO_M)
    rho_a = float(atm_a.density())
    V_nom = APPROACH_SPEED_TARGET_KT * KT_TO_MS
    clmax_nom = _clmax_ll(bundle, atm_a, V_nom, counter=counter)
    clmax = clmax_nom
    cl_app: float | None = None
    cl_app_nom: float | None = None
    v_ref: float | None = None
    if clmax_nom is not None:
        cl_app_nom = clmax_nom / (VREF_STALL_FACTOR ** 2)
        v_ref = math.sqrt(2.0 * W / (rho_a * S * cl_app_nom))
        clmax2 = _clmax_ll(bundle, atm_a, v_ref, counter=counter)
        if clmax2 is not None:
            clmax = clmax2
            cl_app = clmax2 / (VREF_STALL_FACTOR ** 2)
            v_ref = math.sqrt(2.0 * W / (rho_a * S * cl_app))
        else:
            cl_app = cl_app_nom
            clmax = clmax_nom
    op0 = asb.OperatingPoint(atmosphere=atm_a, velocity=V_nom, alpha=0.0, beta=0.0)
    ab0 = asb.AeroBuildup(airplane=bundle.airplane, op_point=op0)
    rs = ab0.run_with_stability_derivatives()
    _count(counter, "aero_buildup")
    x_np = _aero._finite_or_none(rs.get("x_np"))
    cla_rad = _aero._finite_or_none(rs.get("CLa"))
    cma_rad = _aero._finite_or_none(rs.get("Cma"))
    clp = _aero._finite_or_none(rs.get("Clp"))
    sm = (x_np - bundle.x_cg_asb) / bundle.mac if x_np is not None and bundle.mac > 0 else None
    sm_cons = (
        -cma_rad / cla_rad
        if cma_rad is not None and cla_rad is not None and abs(cla_rad) > 1e-9
        else None
    )
    probe_a = _probe_coeffs(bundle, atm_a, V_nom, counter=counter)
    deriv_e_a = _deflected_deriv(
        bundle, atm_a, V_nom, weights_e, ("CL", "CD", "Cm"), dmax_deg=dmax_e, counter=counter
    )
    if cl_app is not None and v_ref is not None and elev["available"] and weights_e:
        trim_a = _trim_point(
            bundle, atm_a, v_ref, cl_app, probe_a, deriv_e_a, weights_e, dmax_e,
            counter=counter,
        )
    else:
        trim_a = _failed_trim(cl_app if cl_app is not None else 0.0, "CL_approach hesaplanamadı")
    drag_a = (
        0.5 * rho_a * v_ref * v_ref * S * float(trim_a["CD"])
        if trim_a["CD"] is not None and v_ref is not None
        else None
    )
    # ---- 3) Kumanda otoritesi (aileron) ------------------------------------
    dcl_da = 0.0
    dmax_a = 0.0
    roll_rate: float | None = None
    if ail["available"] and ail["weights"]:
        dmax_a = float(ail["delta_max_deg"])
        deriv_a = _deflected_deriv(
            bundle, atm_a, V_nom, dict(ail["weights"]), ("Cl",), dmax_deg=dmax_a,
            counter=counter,
        )
        dcl_da = float(deriv_a["Cl"])
        if clp is not None and abs(clp) > 1e-12 and v_ref is not None and b > 0.0:
            roll_rate = math.degrees(abs(dcl_da) * dmax_a / abs(clp) * (2.0 * v_ref / b))
    elev_auth = abs(float(deriv_e_a["Cm"])) * dmax_e if elev["available"] else 0.0
    mb = data.get("mass_balance") if isinstance(data.get("mass_balance"), dict) else {}
    cg_used = mb.get("cg_fraction")
    if cg_used is None:
        cg_used = geo.get("cg_fraction", 0.31)
    return {
        "geometry": {
            "wingspan_m": b,
            "wing_area_m2": S,
            "aspect_ratio": b * b / S,
            "mean_chord_m": S / b,
            "mac_m": float(bundle.mac),
            "x_cg_m": float(bundle.x_cg_asb),
            "cg_fraction": float(cg_used),
        },
        "mass": {
            "empty_kg": empty,
            "mtow_kg": mtow,
            "weight_n": W,
            "wing_loading_kg_m2": mtow / S,
        },
        "tsfc_kg_per_ns": float(tsfc),
        "engine_type": etype,
        "engine_sfc_scale": float(sfc_scale),
        "cruise": {
            "altitude_ft": CRUISE_ALT_FT,
            "speed_kt": CRUISE_SPEED_KT,
            "velocity_ms": V_c,
            "mach": V_c / a_c,
            "rho_kg_m3": rho_c,
            "q_pa": q_c,
            "cl_required": cl_req_c,
            "alpha_deg": trim_c["alpha_deg"],
            "delta_deg": trim_c["delta_deg"],
            "CL": trim_c["CL"],
            "CD": trim_c["CD"],
            "Cm": trim_c["Cm"],
            "LD": trim_c["LD"],
            "converged": bool(trim_c["converged"]),
            "iterations": int(trim_c["iterations"]),
            "drag_n": drag_c,
            "fuel_flow_kg_s": fuel_flow,
            "fuel_per_nm_kg": fuel_nm,
            "probe": probe_c,
            "elev_deriv": deriv_e_c,
        },
        "approach": {
            "altitude_ft": APPROACH_ALT_FT,
            "target_speed_kt": APPROACH_SPEED_TARGET_KT,
            "velocity_nom_ms": V_nom,
            "rho_kg_m3": rho_a,
            "cl_max_ll_nom": clmax_nom,
            "cl_approach_nom": cl_app_nom,
            "cl_max_ll": clmax,
            "cl_approach": cl_app,
            "v_ref_ms": v_ref,
            "v_ref_kt": (v_ref / KT_TO_MS) if v_ref is not None else None,
            "q_pa": (0.5 * rho_a * v_ref * v_ref) if v_ref is not None else None,
            "alpha_deg": trim_a["alpha_deg"],
            "delta_deg": trim_a["delta_deg"],
            "CL": trim_a["CL"],
            "CD": trim_a["CD"],
            "Cm": trim_a["Cm"],
            "LD": trim_a["LD"],
            "converged": bool(trim_a["converged"]),
            "iterations": int(trim_a["iterations"]),
            "drag_n": drag_a,
            "static_margin": sm,
            "static_margin_consistency": sm_cons,
            "x_np_m": x_np,
            "CLa_per_rad": cla_rad,
            "Cma_per_rad": cma_rad,
            "Clp": clp,
            "probe": probe_a,
            "elev_deriv": deriv_e_a,
            "control": {
                "elevator_available": bool(elev["available"]),
                "elevator_dmax_deg": dmax_e,
                "elevator_authority": float(elev_auth),
                "dCm_ddelta_e": float(deriv_e_a["Cm"]),
                "aileron_available": bool(ail["available"]),
                "aileron_dmax_deg": dmax_a,
                "dCl_ddelta_a": float(dcl_da),
                "roll_rate_dps": roll_rate,
            },
        },
    }


# =============================================================================
# 3) Gen çözümleme, adım bandı ve sabit sınırlar
# =============================================================================


def _part_load_factor(engine: dict[str, Any]) -> float:
    """Kısmi güç verimi çarpanı: iki motorlu tabanda (152 kN) 1; küçük motor < 1."""
    thrust = engine.get("max_thrust_n")
    if engine.get("count") != 2 or not _is_num(thrust):
        return 1.0
    ratio = 2.0 * float(thrust) / ENGINE_PART_LOAD_REF_N
    return 1.0 + ENGINE_PART_LOAD_SLOPE * (ratio - 1.0)


def _hard_bounds(box: LimitBox) -> dict[str, tuple[float, float]]:
    """Tüm genler için sabit sınırlar: limit kutusu + MorphGenes sınırları."""
    bounds: dict[str, tuple[float, float]] = {
        name: (float(getattr(box, name)[0]), float(getattr(box, name)[1]))
        for name in box.field_names()
    }
    bounds.update({key: (float(lo), float(hi)) for key, (lo, hi) in _MORPH_BOUNDS.items()})
    bounds["engine_thrust_n"] = ENGINE_THRUST_BOUNDS_N
    return bounds


def _validate_max_step(max_step: Any) -> float:
    """``max_step`` pozitif sonlu sayı olmalı (tür → TypeError, değer → ValueError)."""
    if isinstance(max_step, bool) or not isinstance(max_step, (int, float)):
        raise TypeError(f"max_step sayısal olmalı: {max_step!r}")
    value = float(max_step)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"max_step pozitif sonlu olmalı: {max_step!r}")
    return value


def _validate_genes(
    genes: dict[str, Any],
) -> tuple[list[str], dict[str, float]]:
    """``genes`` anahtar/değer doğrulaması; (problemler, sayısal istekler)."""
    problems: list[str] = []
    unknown = sorted(str(key) for key in genes if key not in GENE_KEYS)
    if unknown:
        problems.append(
            f"bilinmeyen genes anahtarı: {unknown}; geçerli anahtarlar: {list(GENE_KEYS)}"
        )
    requests: dict[str, float] = {}
    for key in GENE_KEYS:
        if key not in genes:
            continue
        value = genes[key]
        if not _is_num(value):
            problems.append(f"genes.{key} sonlu sayısal olmalı: {value!r}")
            continue
        requests[key] = float(value)
    return problems, requests


def _base_values(payload: dict[str, Any]) -> dict[str, float]:
    """Girdi tanımından gen varsayılanlarını çözer (``genes``'te eksik anahtarlar)."""
    geo = payload["geometry"]
    defaults = MorphGenes()
    values: dict[str, float] = {
        "wingspan_m": float(geo["wingspan_m"]),
        "wing_area_m2": float(geo["wing_area_m2"]),
        "sweep_deg": float(geo.get("sweep_deg", 0.0)),
        "tail_volume_ratio": float(geo.get("tail_volume_ratio", 0.0)),
        "camber": float(defaults.camber),
        "camber_pos": float(defaults.camber_pos),
        "thickness": float(defaults.thickness),
        "taper": float(defaults.taper),
        "tip_twist_deg": float(defaults.tip_twist_deg),
        "cg_fraction": 0.31,
        "control_surface_scale": 1.0,
        "engine_thrust_n": float(payload["engine"]["max_thrust_n"]),
    }
    cs = geo.get("control_surface_scale")
    if _is_num(cs):
        values["control_surface_scale"] = float(cs)
    mb = payload.get("mass_balance") if isinstance(payload.get("mass_balance"), dict) else {}
    cg = geo.get("cg_fraction")
    if not _is_num(cg):
        cg = mb.get("cg_fraction")
    if _is_num(cg):
        values["cg_fraction"] = float(cg)
    mg = payload.get("morph_genes")
    if isinstance(mg, dict):
        for key in MORPH_GENE_KEYS:
            if _is_num(mg.get(key)):
                values[key] = float(mg[key])
        return values
    planform = payload.get("planform") if isinstance(payload.get("planform"), dict) else {}
    stations = planform.get("stations")
    if (
        isinstance(stations, list)
        and len(stations) >= 2
        and all(isinstance(item, dict) for item in stations)
    ):
        root = stations[0].get("chord_m")
        tip = stations[-1].get("chord_m")
        if _is_num(root) and _is_num(tip) and float(root) > 0.0 and float(tip) > 0.0:
            values["taper"] = _clamp(float(tip) / float(root), *_MORPH_BOUNDS["taper"])
        twist = stations[-1].get("twist_deg")
        if _is_num(twist):
            values["tip_twist_deg"] = _clamp(float(twist), *_MORPH_BOUNDS["tip_twist_deg"])
        airfoil = stations[0].get("airfoil")
        if isinstance(airfoil, dict) and str(airfoil.get("kind", "")).lower() == "naca4":
            for gene, field in (("camber", "m"), ("camber_pos", "p"), ("thickness", "t")):
                if _is_num(airfoil.get(field)):
                    values[gene] = _clamp(float(airfoil[field]), *_MORPH_BOUNDS[gene])
    return values


def _step_band(key: str, base_value: float, max_step: float) -> tuple[float, float]:
    """Bir genin girdi değerine göre adım bandı [alt, üst] (docstring)."""
    if key in ("wingspan_m", "wing_area_m2"):
        return base_value * (1.0 - max_step), base_value * (1.0 + max_step)
    if key == "engine_thrust_n":
        span = base_value * _ENGINE_STEP_FACTOR * max_step
        return base_value - span, base_value + span
    if key == "sweep_deg":
        span = _STEP_SWEEP_DEG_AT_MAXSTEP * max_step
        return base_value - span, base_value + span
    span = _STEP_ABS_AT_0P10[key] * (max_step / 0.10)
    return base_value - span, base_value + span


def _band_bounds(
    key: str,
    base_value: float,
    max_step: float,
    bounds: dict[str, tuple[float, float]],
) -> tuple[float, float]:
    """Adım bandı ∩ sabit sınırlar; taban sınır dışındaysa sabit sınır öncelikli."""
    step_lo, step_hi = _step_band(key, base_value, max_step)
    hard_lo, hard_hi = bounds[key]
    lo = max(step_lo, hard_lo)
    hi = min(step_hi, hard_hi)
    if lo > hi:
        return float(hard_lo), float(hard_hi)
    return float(lo), float(hi)


def _apply_gene_requests(
    base_vals: dict[str, float],
    requests: dict[str, float],
    max_step: float,
    bounds: dict[str, tuple[float, float]],
) -> tuple[dict[str, float], dict[str, Any]]:
    """İstekleri (eksik = girdi değeri) önce adım bandına, sonra sabit sınırlara kırpar."""
    vals = dict(base_vals)
    clamped: dict[str, Any] = {}
    for key in GENE_KEYS:
        requested = float(requests[key]) if key in requests else float(base_vals[key])
        step_lo, step_hi = _step_band(key, base_vals[key], max_step)
        hard_lo, hard_hi = bounds[key]
        after_step = _clamp(requested, step_lo, step_hi)
        after_hard = _clamp(after_step, hard_lo, hard_hi)
        if abs(after_step - requested) > 1e-12:
            clamped[key] = {
                "requested": requested,
                "applied": after_step,
                "bound": "step_high" if requested > after_step else "step_low",
                "step": float(max_step),
            }
        if abs(after_hard - after_step) > 1e-12:
            clamped[key] = {
                "requested": requested,
                "after_step": after_step,
                "applied": after_hard,
                "bound": "box_high" if after_step > after_hard else "box_low",
                "box_clamped": True,
            }
        vals[key] = float(after_hard)
    changes: dict[str, dict[str, float]] = {}
    for key in GENE_KEYS:
        base_v = float(base_vals[key])
        applied = vals[key]
        entry: dict[str, float] = {
            "base": _clean(base_v),
            "applied": _clean(applied),
            "delta": _clean(applied - base_v),
        }
        if key in ("wingspan_m", "wing_area_m2"):
            entry["ratio"] = _clean(applied / base_v - 1.0) if base_v != 0.0 else 0.0
        changes[key] = entry
    return vals, {"changes": changes, "clamped": clamped}


# =============================================================================
# 4) Aday tanım kurma + kütle bütçesi yazımı (S9)
# =============================================================================


def _update_planform_block(
    planform: dict[str, Any], vals: dict[str, float], thickness_old: float
) -> None:
    """``planform.stations`` kord/le_x/twist (ve naca4 m/p/t) değerlerini günceller.

    Kord doğrusal sivrilme: ``c_root = 2S/(b(1+λ))``, ``c(y) = c_root + (c_tip −
    c_root)·y_frac``. ``le_x_m`` gövde x ileri +: ``−tan(sweep)·y_frac·b/2``
    (geriye süpürme uçta negatif). ``twist_deg = tip_twist·y_frac``. ``kulfan``
    profillere dokunulmaz; ``naca4`` profillerde ``m/p`` güncellenir, ``t``
    girdi kalınlığına göre orantılı ölçeklenip MorphGenes bandına kırpılır.
    """
    stations = planform.get("stations")
    if not isinstance(stations, list) or len(stations) < 2:
        return
    span = float(vals["wingspan_m"])
    area = float(vals["wing_area_m2"])
    taper = float(vals["taper"])
    root = 2.0 * area / (span * (1.0 + taper))
    tip = root * taper
    tan_sweep = math.tan(math.radians(float(vals["sweep_deg"])))
    half = span / 2.0
    for station in stations:
        if not isinstance(station, dict):
            continue
        y_raw = station.get("y_frac")
        y_frac = float(y_raw) if _is_num(y_raw) else 0.0
        station["chord_m"] = float(root + (tip - root) * y_frac)
        station["le_x_m"] = float(-tan_sweep * y_frac * half)
        station["twist_deg"] = float(float(vals["tip_twist_deg"]) * y_frac)
        airfoil = station.get("airfoil")
        if isinstance(airfoil, dict) and str(airfoil.get("kind", "")).lower() == "naca4":
            airfoil["m"] = float(vals["camber"])
            airfoil["p"] = float(vals["camber_pos"])
            t_old = airfoil.get("t")
            if _is_num(t_old) and thickness_old > 0.0:
                t_new = float(t_old) * float(vals["thickness"]) / float(thickness_old)
                airfoil["t"] = _clamp(t_new, *_MORPH_BOUNDS["thickness"])
            else:
                airfoil["t"] = float(vals["thickness"])


def _build_candidate(
    base_payload: dict[str, Any],
    base_vals: dict[str, float],
    vals: dict[str, float],
    *,
    cg_override: float | None,
    box: LimitBox = DEFAULT_LIMIT_BOX,
) -> dict[str, Any]:
    """Yeni tanımı kurar ve kütle bütçesini tanıma yazar (S9).

    ``cg_override`` verilmişse (``genes.cg_fraction``) tasarım CG'si olarak
    ``mass_balance.cg_fraction`` override edilir; verilmemişse kütle bütçesinin
    ham CG'si limit kutusu cg bandına kırpılıp yazılır. Sabit sistemler kütlesi
    girdiden (``mass_balance.fixed_systems_kg``; yoksa girdi tanımının W11
    bütçesindeki ``fixed_systems`` bileşeni) sabit taşınır → açık sistem dalı:
    geometri kütlesi büyürse ``empty_kg`` ve ``mtow_kg`` büyür. ``mass_balance``
    bloğu (cg_fraction, atalet slug·ft², korunan ``items``, ``fixed_systems_kg``,
    girdide varsa ``wing_kg_m2``) ``mass_balance_block`` + bütçeden üretilir.
    Girdi mutasyona uğratılmaz (derin kopya üzerinde çalışılır).
    """
    d = copy.deepcopy(base_payload)
    geo = d["geometry"]
    geo["wingspan_m"] = float(vals["wingspan_m"])
    geo["wing_area_m2"] = float(vals["wing_area_m2"])
    geo["sweep_deg"] = float(vals["sweep_deg"])
    geo["tail_volume_ratio"] = float(vals["tail_volume_ratio"])
    geo["control_surface_scale"] = float(vals["control_surface_scale"])
    geo["cg_fraction"] = float(
        cg_override if cg_override is not None else vals["cg_fraction"]
    )
    d["morph_genes"] = {key: float(vals[key]) for key in MORPH_GENE_KEYS}
    d["engine"]["max_thrust_n"] = float(vals["engine_thrust_n"])
    planform = d.get("planform")
    if isinstance(planform, dict):
        _update_planform_block(planform, vals, float(base_vals["thickness"]))
    mb_in = d.get("mass_balance") if isinstance(d.get("mass_balance"), dict) else {}
    preserved_items = copy.deepcopy(mb_in.get("items") or [])
    fs_in = mb_in.get("fixed_systems_kg")
    if _is_num(fs_in):
        fixed_total = float(fs_in)
    else:
        # Sabit sistemler kütlesi: girdi tanımının W11 bütçesindeki fixed_systems
        # bileşeni (artık ya da asgari pay). Geometriyle SABİT taşınır; böylece
        # kanat/gövde/kuyruk kütle büyümesi boş kütleye ve MTOW'a yazılır (S9).
        base_budget = estimate_mass_budget(copy.deepcopy(base_payload))
        fixed_total = sum(
            float(item["mass_kg"])
            for item in (base_budget.get("components") or [])
            if str(item.get("name", "")).startswith("fixed_systems")
        )
    mb_probe: dict[str, Any] = {
        "fixed_systems_kg": float(fixed_total),
        "items": preserved_items,
    }
    if "wing_kg_m2" in mb_in:
        mb_probe["wing_kg_m2"] = mb_in["wing_kg_m2"]
    if cg_override is not None:
        mb_probe["cg_fraction"] = float(cg_override)
    d["mass_balance"] = mb_probe
    budget_raw = estimate_mass_budget(d)
    cg_raw = float(budget_raw["cg_fraction"])
    cg_final = _clamp(cg_raw, float(box.cg_fraction[0]), float(box.cg_fraction[1]))
    geo["cg_fraction"] = float(cg_final)
    mb_new: dict[str, Any] = {
        "cg_fraction": float(cg_final),
        "fixed_systems_kg": float(fixed_total),
        "items": preserved_items,
    }
    if "wing_kg_m2" in mb_in:
        mb_new["wing_kg_m2"] = mb_in["wing_kg_m2"]
    d["mass_balance"] = mb_new
    budget_cg = estimate_mass_budget(d)
    block = mass_balance_block(d)
    empty = float(budget_cg["empty_kg"])
    base_mtow = float(base_payload["mass"]["mtow_kg"])
    base_empty = float(base_payload["mass"]["empty_kg"])
    allowance = max(0.0, base_mtow - base_empty)
    mtow = max(base_mtow, empty + allowance)
    d["mass"] = {"empty_kg": float(empty), "mtow_kg": float(mtow)}
    mb_final: dict[str, Any] = {
        "cg_fraction": float(block["cg_fraction"]),
        "ixx_slug_ft2": float(block["ixx_slug_ft2"]),
        "iyy_slug_ft2": float(block["iyy_slug_ft2"]),
        "izz_slug_ft2": float(block["izz_slug_ft2"]),
        "ixz_slug_ft2": float(block["ixz_slug_ft2"]),
        "items": preserved_items,
        "fixed_systems_kg": float(fixed_total),
    }
    if "wing_kg_m2" in mb_in:
        mb_final["wing_kg_m2"] = mb_in["wing_kg_m2"]
    d["mass_balance"] = mb_final
    budget_check = estimate_mass_budget(d)
    check_empty = float(budget_check["empty_kg"])
    if abs(check_empty - empty) > 1e-9 * max(1.0, empty):
        # Savunmacı: açık sistem dalı birebir aynı kütleyi vermeli; sapma varsa
        # yazılan kütle son bütçeye eşitlenir (KAPI 2 farkı yine 0 olur).
        empty = check_empty
        mtow = max(base_mtow, empty + allowance)
        d["mass"] = {"empty_kg": float(empty), "mtow_kg": float(mtow)}
        budget_check = estimate_mass_budget(d)
        check_empty = float(budget_check["empty_kg"])
    return {
        "definition": d,
        "empty_kg": float(empty),
        "mtow_kg": float(mtow),
        "allowance_kg": float(allowance),
        "cg_raw": float(cg_raw),
        "cg_final": float(cg_final),
        "cg_clamped": abs(cg_final - cg_raw) > 1e-12,
        "fixed_systems_kg": float(fixed_total),
        "budget_empty_kg": float(check_empty),
        "budget_cg_fraction": float(budget_check["cg_fraction"]),
        "budget_warnings": list(budget_check.get("warnings") or []),
    }


def _reference_approach_speed(
    base_payload: dict[str, Any], *, counter: dict[str, int] | None = None
) -> float | None:
    """Girdi tanımının yaklaşma referans hızı V_ref [m/s] (LiftingLine 2 geçiş)."""
    asb = _aero._require_aerosandbox()
    data = _aero._normalize_definition(base_payload)
    bundle = _aero._build_geometry(data, include_fuselage=True)
    geo = data["geometry"]
    area = float(geo["wing_area_m2"])
    mtow = float(data["mass"]["mtow_kg"])
    weight = mtow * G0
    atm_a = asb.Atmosphere(altitude=APPROACH_ALT_FT * FT_TO_M)
    rho_a = float(atm_a.density())
    v_nom = APPROACH_SPEED_TARGET_KT * KT_TO_MS
    clmax = _clmax_ll(bundle, atm_a, v_nom, counter=counter)
    if clmax is None:
        return None
    cl_app = clmax / (VREF_STALL_FACTOR ** 2)
    v_ref = math.sqrt(2.0 * weight / (rho_a * area * cl_app))
    clmax2 = _clmax_ll(bundle, atm_a, v_ref, counter=counter)
    if clmax2 is not None:
        cl_app = clmax2 / (VREF_STALL_FACTOR ** 2)
        v_ref = math.sqrt(2.0 * weight / (rho_a * area * cl_app))
    return float(v_ref)


# =============================================================================
# 5) Tasarım duyarlılıkları (gerçek AeroBuildup sonlu farkları + kütle bütçesi)
# =============================================================================


def _fd_perturbation(
    value: float, step: float, lo: float, hi: float
) -> tuple[float, float]:
    """``value`` için sınır içinde kalacak imzalı FD adımı → (pertürbe değer, delta)."""
    plus = value + step
    minus = value - step
    if lo <= plus <= hi:
        return plus, plus - value
    if lo <= minus <= hi:
        return minus, minus - value
    candidate = _clamp(plus, lo, hi)
    if abs(candidate - value) < 1e-12:
        candidate = _clamp(minus, lo, hi)
    return candidate, candidate - value


def _compute_sensitivities(
    base_payload: dict[str, Any],
    base_vals: dict[str, float],
    target_vals: dict[str, float],
    *,
    cg_is_gene: bool,
    target_build: dict[str, Any],
    target_eval: dict[str, Any],
    bounds: dict[str, tuple[float, float]],
    counter: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Hedef etrafında 8 şekil değişkeninin duyarlılıklarını gerçek AeroBuildup ile ölçer.

    Her değişken için ±FD adımı (sınır içinde kalacak yön) ile aday tanım
    kurulur (kütle bütçesi yazılarak); iki noktada vektörel α probu (gerçek
    ``AeroBuildup.run``) + yaklaşma noktasında LiftingLine çalıştırılır.
    Duyarlılıklar: CL0/CLa/Cm0/Cma, CD polari [a, b, k], ``CL_max_ll`` (V_nom),
    ``sm_probe = −Cma/CLa``, kütle bütçesi ``empty_kg`` ve ham bütçe CG'si
    (birim: b/S için göreli kesir, diğerleri doğal birim). ``cg_fraction``
    aero türevleri CG etkisi analitik modellendiği için FD'ye girmez.
    """
    asb = _aero._require_aerosandbox()
    atm_c = asb.Atmosphere(altitude=CRUISE_ALT_FT * FT_TO_M)
    v_c = CRUISE_SPEED_KT * KT_TO_MS
    atm_a = asb.Atmosphere(altitude=APPROACH_ALT_FT * FT_TO_M)
    v_nom = APPROACH_SPEED_TARGET_KT * KT_TO_MS
    probe_c0 = target_eval["cruise"]["probe"]
    probe_a0 = target_eval["approach"]["probe"]
    clmax0 = target_eval["approach"]["cl_max_ll_nom"]
    sm_probe0 = probe_a0.get("sm_probe")
    empty0 = float(target_build["empty_kg"])
    cg_raw0 = float(target_build["cg_raw"])
    out: dict[str, Any] = {}
    for var in _OPT_SHAPE_VARS:
        lo, hi = bounds[var]
        t_val = float(target_vals[var])
        if var in _FD_REL:
            # Açıklık/alan göreli değişkendir: FD adımı göreli kesir, duyarlılık
            # da göreli değişime göredir (Opti deltası ile aynı birim).
            rel_lo = lo / t_val - 1.0
            rel_hi = hi / t_val - 1.0
            _, delta = _fd_perturbation(0.0, float(_FD_REL[var]), rel_lo, rel_hi)
            if abs(delta) < 1e-12:
                delta = 1.0  # dejenere: duyarlılıklar 0 kalır
            pval = t_val * (1.0 + delta)
        else:
            pval, delta = _fd_perturbation(t_val, float(_FD_ABS[var]), lo, hi)
            if abs(delta) < 1e-12:
                delta = 1.0  # dejenere: duyarlılıklar 0 kalır
        pv = dict(target_vals)
        pv[var] = pval
        pbuild = _build_candidate(
            base_payload,
            base_vals,
            pv,
            cg_override=(float(target_vals["cg_fraction"]) if cg_is_gene else None),
        )
        pbundle = _aero._build_geometry(
            _aero._normalize_definition(pbuild["definition"]), include_fuselage=True
        )
        pc = _probe_coeffs(pbundle, atm_c, v_c, counter=counter)
        pa = _probe_coeffs(pbundle, atm_a, v_nom, counter=counter)
        pclmax = _clmax_ll(pbundle, atm_a, v_nom, counter=counter)
        entry: dict[str, Any] = {
            "fd_step": float(delta),
            "cruise": {
                key: (float(pc[key]) - float(probe_c0[key])) / delta
                for key in ("CL0", "CLa", "Cm0", "Cma")
            },
            "cruise_poly": [
                (float(pc["CD_poly"][i]) - float(probe_c0["CD_poly"][i])) / delta
                for i in range(3)
            ],
            "approach": {
                key: (float(pa[key]) - float(probe_a0[key])) / delta
                for key in ("CL0", "CLa", "Cm0", "Cma")
            },
            "approach_poly": [
                (float(pa["CD_poly"][i]) - float(probe_a0["CD_poly"][i])) / delta
                for i in range(3)
            ],
            "clmax_nom": (
                (float(pclmax) - float(clmax0)) / delta
                if (pclmax is not None and clmax0 is not None)
                else 0.0
            ),
            "sm": (
                (float(pa["sm_probe"]) - float(sm_probe0)) / delta
                if (pa.get("sm_probe") is not None and sm_probe0 is not None)
                else 0.0
            ),
            "empty": (float(pbuild["empty_kg"]) - empty0) / delta,
            "cg_raw": (float(pbuild["cg_raw"]) - cg_raw0) / delta,
        }
        out[var] = entry
    return out


# =============================================================================
# 6) asb.Opti yerel NLP (tasarım deltaları + iki nokta trim)
# =============================================================================


def _soft_max_pair(a: Any, b: Any, eps: float) -> Any:
    """İki ifadenin yumuşak maksimumu (eps → keskin max)."""
    return 0.5 * (a + b + ((a - b) ** 2 + eps * eps) ** 0.5)


def _soft_clip(expr: Any, lo: float, hi: float, eps: float) -> Any:
    """İfadeyi [lo, hi] aralığına yumuşak kırpar (keskin sınır → eps yumuşatma)."""
    low = 0.5 * (expr + lo + ((expr - lo) ** 2 + eps * eps) ** 0.5)
    return 0.5 * (low + hi - ((low - hi) ** 2 + eps * eps) ** 0.5)


def _solve_opti(
    *,
    base_payload: dict[str, Any],
    base_vals: dict[str, float],
    target_vals: dict[str, float],
    target_build: dict[str, Any],
    target_eval: dict[str, Any],
    sens: dict[str, Any],
    cg_is_gene: bool,
    max_step: float,
    box: LimitBox,
    bounds: dict[str, tuple[float, float]],
    v_ref_limit_ms: float,
) -> dict[str, Any]:
    """``asb.Opti`` + IPOPT ile tasarım deltaları ve iki nokta trimini çözer.

    Değişkenler: 8 şekil değişkeni deltası (açıklık/alan göreli, diğerleri
    doğal birim) + (CG geni verilmişse) CG deltası + trim (α_c, δe_c, α_a, δe_a).
    Kısıtlar: iki noktada CL/Cm eşitlikleri, statik marj bandı, kanat yüklemesi
    bandı, kök eğilme momenti tavanı, yaklaşma hızı tavanı, değişken sınırları
    (adım bandı ∩ sabit sınırlar ∩ güven bölgesi). Amaç: seyir
    ``fuel_per_nm`` (gerçek AeroBuildup probundan kalibre edilmiş CD(CL)
    polari + kütle bütçesi duyarlılığı). Hiçbir AeroBuildup çağrısı yapmaz
    (yerel model); çözüm gerçek değerlendirme ile doğrulanır.
    """
    asb = _aero._require_aerosandbox()
    t = target_vals
    band_bounds: dict[str, tuple[float, float]] = {}
    var_bounds: dict[str, tuple[float, float]] = {}
    for var in _OPT_VARS:
        band = _band_bounds(var, float(base_vals[var]), max_step, bounds)
        band_bounds[var] = band
        if var in _TRUST_REL:
            trust_lo = float(t[var]) * (1.0 - _TRUST_REL[var])
            trust_hi = float(t[var]) * (1.0 + _TRUST_REL[var])
        else:
            trust_lo = float(t[var]) - _TRUST_ABS[var]
            trust_hi = float(t[var]) + _TRUST_ABS[var]
        lo = max(band[0], trust_lo)
        hi = min(band[1], trust_hi)
        if lo > hi:
            lo = hi = _clamp(float(t[var]), band[0], band[1])
        lo = _clamp(lo, band[0], band[1])
        hi = _clamp(hi, band[0], band[1])
        lo = min(lo, float(t[var]))
        hi = max(hi, float(t[var]))
        var_bounds[var] = (float(lo), float(hi))

    opti = asb.Opti()
    deltas: dict[str, Any] = {}
    for var in _OPT_SHAPE_VARS:
        lo, hi = var_bounds[var]
        if var in _TRUST_REL:
            d_lo = lo / float(t[var]) - 1.0
            d_hi = hi / float(t[var]) - 1.0
        else:
            d_lo = lo - float(t[var])
            d_hi = hi - float(t[var])
        if d_lo > d_hi:
            d_lo, d_hi = d_hi, d_lo
        deltas[var] = opti.variable(
            init_guess=0.0, lower_bound=min(d_lo, 0.0), upper_bound=max(d_hi, 0.0)
        )
    d_cg: Any = None
    if cg_is_gene:
        lo, hi = var_bounds["cg_fraction"]
        d_cg = opti.variable(
            init_guess=0.0,
            lower_bound=min(lo - float(t["cg_fraction"]), 0.0),
            upper_bound=max(hi - float(t["cg_fraction"]), 0.0),
        )
        deltas["cg_fraction"] = d_cg

    b_x = float(t["wingspan_m"]) * (1.0 + deltas["wingspan_m"])
    s_x = float(t["wing_area_m2"]) * (1.0 + deltas["wing_area_m2"])
    cg_ref = float(target_build["cg_final"])
    cg_raw_x: Any = float(target_build["cg_raw"])
    for var in _OPT_SHAPE_VARS:
        cg_raw_x = cg_raw_x + float(sens[var]["cg_raw"]) * deltas[var]
    if cg_is_gene and d_cg is not None:
        cg_x: Any = float(t["cg_fraction"]) + d_cg
    else:
        cg_x = _soft_clip(
            cg_raw_x, float(box.cg_fraction[0]), float(box.cg_fraction[1]), _SOFT_CLIP_EPS
        )
    dcg_eff = cg_x - cg_ref

    def lin(base_value: float, point: str, key: str) -> Any:
        expr: Any = float(base_value)
        for var in _OPT_SHAPE_VARS:
            expr = expr + float(sens[var][point][key]) * deltas[var]
        return expr

    def lin_poly(base_poly: list[float], point_key: str) -> list[Any]:
        exprs: list[Any] = []
        for i in range(3):
            expr: Any = float(base_poly[i])
            for var in _OPT_SHAPE_VARS:
                expr = expr + float(sens[var][point_key][i]) * deltas[var]
            exprs.append(expr)
        return exprs

    probe_c = target_eval["cruise"]["probe"]
    probe_a = target_eval["approach"]["probe"]
    cr = target_eval["cruise"]
    ap = target_eval["approach"]
    cl0_c = lin(probe_c["CL0"], "cruise", "CL0")
    cla_c = lin(probe_c["CLa"], "cruise", "CLa")
    cm0_c = lin(probe_c["Cm0"], "cruise", "Cm0") + float(probe_c["CL0"]) * dcg_eff
    cma_c = lin(probe_c["Cma"], "cruise", "Cma") + float(probe_c["CLa"]) * dcg_eff
    poly_c = lin_poly(probe_c["CD_poly"], "cruise_poly")
    cl0_a = lin(probe_a["CL0"], "approach", "CL0")
    cla_a = lin(probe_a["CLa"], "approach", "CLa")
    cm0_a = lin(probe_a["Cm0"], "approach", "Cm0") + float(probe_a["CL0"]) * dcg_eff
    cma_a = lin(probe_a["Cma"], "approach", "Cma") + float(probe_a["CLa"]) * dcg_eff
    # Yaklaşma CD polari (CD_poly) amaçta kullanılmaz; sürükleme/L/D gerçek
    # değerlendirmeden gelir (duyarlılık sözlüğünde bilgi olarak durur).
    clmax_nom0 = ap.get("cl_max_ll_nom")
    clmax_nom_x: Any = float(clmax_nom0) if clmax_nom0 is not None else 0.0
    for var in _OPT_SHAPE_VARS:
        clmax_nom_x = clmax_nom_x + float(sens[var]["clmax_nom"]) * deltas[var]
    clapp_x = clmax_nom_x / (VREF_STALL_FACTOR ** 2)
    sm0 = ap.get("static_margin")
    sm_x: Any = float(sm0) if sm0 is not None else -99.0
    for var in _OPT_SHAPE_VARS:
        sm_x = sm_x + float(sens[var]["sm"]) * deltas[var]
    sm_x = sm_x - dcg_eff
    empty_x: Any = float(target_build["empty_kg"])
    for var in _OPT_SHAPE_VARS:
        empty_x = empty_x + float(sens[var]["empty"]) * deltas[var]
    base_mtow = float(base_payload["mass"]["mtow_kg"])
    mtow_x = _soft_max_pair(
        empty_x + float(target_build["allowance_kg"]), base_mtow, _SOFT_MAX_MASS_EPS_KG
    )
    weight_x = G0 * mtow_x

    elev_used = float(ap.get("control", {}).get("elevator_dmax_deg") or 20.0)
    de_bound = TRIM_DEFLECTION_MARGIN * elev_used
    cr_alpha = cr.get("alpha_deg")
    cr_delta = cr.get("delta_deg")
    ap_alpha = ap.get("alpha_deg")
    ap_delta = ap.get("delta_deg")
    alpha_c = opti.variable(
        init_guess=_clamp(float(cr_alpha) if cr_alpha is not None else 3.0, -10.0, 25.0),
        lower_bound=-10.0,
        upper_bound=25.0,
    )
    de_c = opti.variable(
        init_guess=_clamp(float(cr_delta) if cr_delta is not None else 0.0, -de_bound, de_bound),
        lower_bound=-de_bound,
        upper_bound=de_bound,
    )
    alpha_a = opti.variable(
        init_guess=_clamp(float(ap_alpha) if ap_alpha is not None else 5.0, -10.0, 25.0),
        lower_bound=-10.0,
        upper_bound=25.0,
    )
    de_a = opti.variable(
        init_guess=_clamp(float(ap_delta) if ap_delta is not None else 0.0, -de_bound, de_bound),
        lower_bound=-de_bound,
        upper_bound=de_bound,
    )
    pi180 = math.pi / 180.0
    cld_c = float(cr["elev_deriv"]["CL"])
    cmd_c = float(cr["elev_deriv"]["Cm"])
    cld_a = float(ap["elev_deriv"]["CL"])
    cmd_a = float(ap["elev_deriv"]["Cm"])
    cdde_c = float(cr["elev_deriv"]["CD"])
    cl_c = cl0_c + cla_c * (alpha_c * pi180) + cld_c * de_c
    cm_c = cm0_c + cma_c * (alpha_c * pi180) + cmd_c * de_c
    cl_a = cl0_a + cla_a * (alpha_a * pi180) + cld_a * de_a
    cm_a = cm0_a + cma_a * (alpha_a * pi180) + cmd_a * de_a
    q_c = float(cr["q_pa"])
    v_c = float(cr["velocity_ms"])
    rho_a = float(ap["rho_kg_m3"])

    opti.subject_to(cl_c == weight_x / (q_c * s_x))
    opti.subject_to(cm_c == 0.0)
    opti.subject_to(cl_a == clapp_x)
    opti.subject_to(cm_a == 0.0)
    sm_lo = MIN_STATIC_MARGIN + _OPTI_SM_PAD
    sm_hi = MAX_STATIC_MARGIN - _OPTI_SM_PAD
    opti.subject_to(sm_x >= sm_lo)
    opti.subject_to(sm_x <= sm_hi)
    wl_lo = MIN_WING_LOADING_KG_M2 * (1.0 + _OPTI_BAND_PAD_FRAC)
    wl_hi = MAX_WING_LOADING_KG_M2 * (1.0 - _OPTI_BAND_PAD_FRAC)
    opti.subject_to(mtow_x / s_x >= wl_lo)
    opti.subject_to(mtow_x / s_x <= wl_hi)
    opti.subject_to(
        weight_x * b_x / 4.0 <= float(ROOT_BENDING_LIMIT_NM) * (1.0 - _OPTI_BAND_PAD_FRAC)
    )
    vref_x = (2.0 * weight_x / (rho_a * s_x * clapp_x)) ** 0.5
    opti.subject_to(vref_x <= float(v_ref_limit_ms) * (1.0 - _OPTI_BAND_PAD_FRAC))
    cd_c = poly_c[0] + poly_c[1] * cl_c + poly_c[2] * cl_c * cl_c + cdde_c * de_c
    tsfc = float(target_eval["tsfc_kg_per_ns"])
    fuel_x = tsfc * q_c * s_x * cd_c * NM_TO_M / v_c
    opti.minimize(fuel_x)
    opti.solver(
        "ipopt",
        {"print_time": False},
        {"print_level": 0, "sb": "yes", "max_iter": 120, "tol": 1e-8},
    )
    n_vars = len(deltas) + 4
    try:
        sol = opti.solve(verbose=False)
        raw_status = getattr(opti, "return_status", "")
        status = str(raw_status() if callable(raw_status) else raw_status) or "solved"
    except Exception as exc:  # noqa: BLE001 — IPOPT her hata türünde güvenli geri dönüşe düşer
        return {
            "solver": "aerosandbox.Opti/ipopt",
            "solved": False,
            "status": _short_error(exc),
            "variables": n_vars,
            "values": None,
            "raw_deltas": {},
            "trim": {},
            "objective_surrogate_fuel_per_nm_kg": None,
        }
    new_vals = dict(t)
    raw_deltas: dict[str, float] = {}
    raw_deltas["wingspan_m"] = float(sol.value(deltas["wingspan_m"]))
    raw_deltas["wing_area_m2"] = float(sol.value(deltas["wing_area_m2"]))
    new_vals["wingspan_m"] = float(t["wingspan_m"]) * (1.0 + raw_deltas["wingspan_m"])
    new_vals["wing_area_m2"] = float(t["wing_area_m2"]) * (1.0 + raw_deltas["wing_area_m2"])
    for var in _OPT_SHAPE_VARS:
        if var in ("wingspan_m", "wing_area_m2"):
            continue
        delta_val = float(sol.value(deltas[var]))
        raw_deltas[var] = delta_val
        new_vals[var] = float(t[var]) + delta_val
    if cg_is_gene and "cg_fraction" in deltas:
        delta_cg = float(sol.value(deltas["cg_fraction"]))
        raw_deltas["cg_fraction"] = delta_cg
        new_vals["cg_fraction"] = float(t["cg_fraction"]) + delta_cg
    # Sıkı kırpma: adım bandı ∩ sabit sınırlar (IPOPT toleransı dışarı taşırmasın).
    for var in GENE_KEYS:
        if var in band_bounds:
            band = band_bounds[var]
        else:
            band = _band_bounds(var, float(base_vals[var]), max_step, bounds)
        new_vals[var] = _clamp(float(new_vals[var]), band[0], band[1])
    trim_sol = {
        "alpha_cruise_deg": float(sol.value(alpha_c)),
        "delta_e_cruise_deg": float(sol.value(de_c)),
        "alpha_approach_deg": float(sol.value(alpha_a)),
        "delta_e_approach_deg": float(sol.value(de_a)),
    }
    return {
        "solver": "aerosandbox.Opti/ipopt",
        "solved": True,
        "status": status,
        "variables": n_vars,
        "constraints": 10,
        "values": new_vals,
        "raw_deltas": {key: _clean(value) for key, value in raw_deltas.items()},
        "trim": {key: _clean(value) for key, value in trim_sol.items()},
        "objective_surrogate_fuel_per_nm_kg": float(sol.value(fuel_x)),
        "trim_bounds_deg": {"alpha": [-10.0, 25.0], "delta_e": [-de_bound, de_bound]},
    }


# =============================================================================
# 7) Kısıtlar, predicted ve sonuç birleştirme
# =============================================================================

#: Engelleyici kısıtlar (``screen`` ayrıca değerlendirilir). ``box_boundary``
#: ve ``step_limit`` uyarı/bilgi niteliğindedir, ``result["ok"]``'u etkilemez.
_BLOCKING_CONSTRAINTS: tuple[str, ...] = (
    "static_margin",
    "approach_speed",
    "root_bending_moment",
    "wing_loading",
    "control_authority",
    "trim",
    "limit_box",
    "mass_budget",
)


def _box_boundary_check(defn: AircraftDefinition, box: LimitBox) -> dict[str, Any]:
    """Kutu sınırında (tolerans içinde) duran tasarım değişkenlerini bulur."""
    geo = defn.geometry
    at_bound: list[dict[str, Any]] = []
    warnings: list[str] = []
    for key in _BOX_GENE_KEYS:
        value = getattr(geo, key)
        if value is None:
            continue
        value_f = float(value)
        lo, hi = getattr(box, key)
        if abs(value_f - float(hi)) <= BOX_BOUNDARY_TOL:
            at_bound.append(
                {"variable": key, "bound": "high", "value": value_f, "limit": float(hi)}
            )
            warnings.append(f"kisit eksik: {key} üst sınırda ({float(hi):g})")
        elif abs(value_f - float(lo)) <= BOX_BOUNDARY_TOL:
            at_bound.append(
                {"variable": key, "bound": "low", "value": value_f, "limit": float(lo)}
            )
            warnings.append(f"kisit eksik: {key} alt sınırda ({float(lo):g})")
    return {
        "ok": not at_bound,
        "value": at_bound,
        "at_bound": [item["variable"] for item in at_bound],
        "warning": "; ".join(warnings),
        "warnings": warnings,
    }


def _applied_gene_changes(
    defn: AircraftDefinition, base_vals: dict[str, float]
) -> dict[str, dict[str, float]]:
    """Nihai tanımın gen değerlerinin girdi tabanına göre değişimi (step_limit.value)."""
    geo = defn.geometry
    mg = defn.morph_genes or {}
    applied: dict[str, float] = {
        "wingspan_m": float(geo.wingspan_m),
        "wing_area_m2": float(geo.wing_area_m2),
        "sweep_deg": float(geo.sweep_deg),
        "tail_volume_ratio": float(geo.tail_volume_ratio),
        "cg_fraction": float(geo.cg_fraction) if geo.cg_fraction is not None else 0.0,
        "control_surface_scale": (
            float(geo.control_surface_scale) if geo.control_surface_scale is not None else 1.0
        ),
        "taper": float(mg.get("taper", base_vals["taper"])),
        "tip_twist_deg": float(mg.get("tip_twist_deg", base_vals["tip_twist_deg"])),
        "camber": float(mg.get("camber", base_vals["camber"])),
        "thickness": float(mg.get("thickness", base_vals["thickness"])),
        "engine_thrust_n": float(defn.engine.max_thrust_n),
    }
    changes: dict[str, dict[str, float]] = {}
    for key in GENE_KEYS:
        base_v = float(base_vals[key])
        value = float(applied[key])
        entry: dict[str, float] = {
            "base": _clean(base_v),
            "applied": _clean(value),
            "delta": _clean(value - base_v),
        }
        if key in ("wingspan_m", "wing_area_m2"):
            entry["ratio"] = _clean(value / base_v - 1.0) if base_v != 0.0 else 0.0
        changes[key] = entry
    return changes


def _predicted_block(
    ev: dict[str, Any], defn: AircraftDefinition, *, mass_diff_pct: float
) -> dict[str, Any]:
    """İki noktalı tahmin sözlüğü (yalnız deterministik alanlar)."""
    cr = ev["cruise"]
    ap = ev["approach"]
    geo = ev["geometry"]
    mass = ev["mass"]
    ctrl = ap["control"]
    geo_def = defn.geometry
    return {
        "fuel_per_nm_kg": cr["fuel_per_nm_kg"],
        "fuel_flow_kg_s": cr["fuel_flow_kg_s"],
        "ld_cruise": cr["LD"],
        "ld_approach": ap["LD"],
        "cl_approach": ap["cl_approach"],
        "cl_max_ll": ap["cl_max_ll"],
        "cl_required_cruise": cr["cl_required"],
        "static_margin": ap["static_margin"],
        "static_margin_consistency": ap["static_margin_consistency"],
        "trim_alpha_cruise_deg": cr["alpha_deg"],
        "trim_delta_e_cruise_deg": cr["delta_deg"],
        "trim_alpha_approach_deg": ap["alpha_deg"],
        "trim_delta_e_approach_deg": ap["delta_deg"],
        "trim_converged_cruise": bool(cr["converged"]),
        "trim_converged_approach": bool(ap["converged"]),
        "cd_cruise": cr["CD"],
        "cd_approach": ap["CD"],
        "drag_cruise_n": cr["drag_n"],
        "thrust_required_n": cr["drag_n"],
        "drag_approach_n": ap["drag_n"],
        "empty_kg": mass["empty_kg"],
        "mtow_kg": mass["mtow_kg"],
        "wing_loading_kg_m2": mass["wing_loading_kg_m2"],
        "mass_budget_empty_kg": ev.get("mass_budget_empty_kg"),
        "mass_budget_diff_pct": float(mass_diff_pct),
        "wingspan_m": geo["wingspan_m"],
        "wing_area_m2": geo["wing_area_m2"],
        "aspect_ratio": geo["aspect_ratio"],
        "mean_chord_m": geo["mean_chord_m"],
        "mac_m": geo["mac_m"],
        "v_ref_approach_ms": ap["v_ref_ms"],
        "v_ref_approach_kt": ap["v_ref_kt"],
        "approach_speed_target_kt": APPROACH_SPEED_TARGET_KT,
        "approach_altitude_ft": APPROACH_ALT_FT,
        "cruise_altitude_ft": CRUISE_ALT_FT,
        "cruise_speed_kt": CRUISE_SPEED_KT,
        "mach_cruise": cr["mach"],
        "q_cruise_pa": cr["q_pa"],
        "q_approach_pa": ap["q_pa"],
        "tsfc_kg_per_ns": ev["tsfc_kg_per_ns"],
        "engine_type": ev["engine_type"],
        "engine_sfc_scale": ev["engine_sfc_scale"],
        "elevator_authority": ctrl["elevator_authority"],
        "aileron_dcl_ddelta_deg": ctrl["dCl_ddelta_a"],
        "roll_rate_dps": ctrl["roll_rate_dps"],
        "root_bending_moment_nm": mass["mtow_kg"] * G0 * geo["wingspan_m"] / 4.0,
        "cg_fraction": float(geo_def.cg_fraction) if geo_def.cg_fraction is not None else None,
        "cg_budget_raw": ev.get("cg_budget_raw"),
        "cg_clamped": ev.get("cg_clamped"),
        "x_cg_m": geo["x_cg_m"],
        "x_np_m": ap["x_np_m"],
        "fixed_systems_kg": ev.get("fixed_systems_kg"),
        "aero_buildup_calls": int(ev.get("aero_buildup_calls", 0)),
    }


def _assemble_result(
    definition: dict[str, Any],
    ev: dict[str, Any],
    build: dict[str, Any],
    screen: dict[str, Any],
    *,
    box: LimitBox,
    base_vals: dict[str, float],
    request_clamps: dict[str, Any],
    max_step: float,
    bounds: dict[str, tuple[float, float]],
    v_ref_ref_ms: float | None,
    v_ref_source: str,
) -> tuple[dict[str, Any], int]:
    """Tanım + değerlendirme + ekran sonucunu kısıt/predicted/reasons sözlüğüne çevirir."""
    defn = AircraftDefinition.from_dict(definition)
    geo = defn.geometry
    b = float(geo.wingspan_m)
    s = float(geo.wing_area_m2)
    mtow = float(defn.mass.mtow_kg)
    empty = float(defn.mass.empty_kg)
    cr = ev["cruise"]
    ap = ev["approach"]
    ctrl = ap["control"]
    budget_now = estimate_mass_budget(defn)
    budget_empty = float(budget_now["empty_kg"])
    mass_diff_pct = 100.0 * abs(empty - budget_empty) / max(budget_empty, 1e-9)
    mass_ok = mass_diff_pct <= MASS_BUDGET_TOL_PCT + 1e-12

    constraints: dict[str, dict[str, Any]] = {}
    # ---- statik marj --------------------------------------------------------
    sm = ap["static_margin"]
    sm_ok = sm is not None and MIN_STATIC_MARGIN <= float(sm) <= MAX_STATIC_MARGIN
    constraints["static_margin"] = {
        "ok": bool(sm_ok),
        "value": None if sm is None else float(sm),
        "limit": [MIN_STATIC_MARGIN, MAX_STATIC_MARGIN],
        "consistency": ap["static_margin_consistency"],
    }
    if not sm_ok:
        constraints["static_margin"]["reason"] = (
            f"statik marj {sm} [{MIN_STATIC_MARGIN}, {MAX_STATIC_MARGIN}] dışında"
            if sm is not None
            else "statik marj hesaplanamadı"
        )
    # ---- yaklaşma hızı ------------------------------------------------------
    v_ms = ap["v_ref_ms"]
    v_kt = ap["v_ref_kt"]
    cl_app = ap["cl_approach"]
    v_limit_ms = (
        float(v_ref_ref_ms) * (1.0 + APPROACH_SPEED_MARGIN)
        if v_ref_ref_ms is not None
        else None
    )
    v_limit_kt = (v_limit_ms / KT_TO_MS) if v_limit_ms is not None else None
    v_ok = (
        v_kt is not None and v_limit_kt is not None and float(v_kt) <= float(v_limit_kt) + 1e-9
    )
    cl_ok = cl_app is not None and MIN_CL_APPROACH <= float(cl_app) <= MAX_CL_APPROACH
    approach_reasons: list[str] = []
    if not v_ok:
        if v_kt is None or v_limit_kt is None:
            approach_reasons.append("yaklaşma referans hızı hesaplanamadı")
        else:
            approach_reasons.append(f"V_ref {float(v_kt):.1f} kt > tavan {float(v_limit_kt):.1f} kt")
    if not cl_ok:
        approach_reasons.append(
            f"CL_approach {cl_app} [{MIN_CL_APPROACH}, {MAX_CL_APPROACH}] dışında"
        )
    constraints["approach_speed"] = {
        "ok": bool(v_ok and cl_ok),
        "value": None if v_kt is None else float(v_kt),
        "limit": {
            "max_kt": None if v_limit_kt is None else round(float(v_limit_kt), 4),
            "cl_approach": [MIN_CL_APPROACH, MAX_CL_APPROACH],
        },
        "v_ref_ms": None if v_ms is None else float(v_ms),
        "cl_approach": None if cl_app is None else float(cl_app),
        "reference_kt": (
            round(float(v_ref_ref_ms) / KT_TO_MS, 4) if v_ref_ref_ms is not None else None
        ),
        "reference_source": v_ref_source,
    }
    if approach_reasons:
        constraints["approach_speed"]["reason"] = "; ".join(approach_reasons)
    # ---- kök eğilme momenti -------------------------------------------------
    m_root = mtow * G0 * b / 4.0
    bend_ok = m_root <= ROOT_BENDING_LIMIT_NM * (1.0 + 1e-12)
    constraints["root_bending_moment"] = {
        "ok": bool(bend_ok),
        "value": float(m_root),
        "limit": float(ROOT_BENDING_LIMIT_NM),
        "reference_nm": float(ROOT_BENDING_REF_NM),
        "ratio_to_gen0": float(m_root / ROOT_BENDING_REF_NM),
    }
    if not bend_ok:
        constraints["root_bending_moment"]["reason"] = (
            f"M_kök {m_root:.1f} N·m > tavan {ROOT_BENDING_LIMIT_NM:.1f} N·m "
            f"(Gen-0 {ROOT_BENDING_REF_NM:.1f} N·m × {1.0 + ROOT_BENDING_MARGIN:g})"
        )
    # ---- kanat yüklemesi ----------------------------------------------------
    wl = mtow / s
    wl_ok = MIN_WING_LOADING_KG_M2 <= wl <= MAX_WING_LOADING_KG_M2
    constraints["wing_loading"] = {
        "ok": bool(wl_ok),
        "value": float(wl),
        "limit": [MIN_WING_LOADING_KG_M2, MAX_WING_LOADING_KG_M2],
    }
    if not wl_ok:
        constraints["wing_loading"]["reason"] = (
            f"kanat yüklemesi {wl:.1f} kg/m² "
            f"[{MIN_WING_LOADING_KG_M2}, {MAX_WING_LOADING_KG_M2}] dışında"
        )
    # ---- kumanda otoritesi --------------------------------------------------
    elev_ok = bool(ctrl["elevator_available"]) and float(ctrl["elevator_authority"]) >= (
        MIN_ELEVATOR_AUTHORITY
    )
    dcl_da = float(ctrl["dCl_ddelta_a"])
    roll = ctrl["roll_rate_dps"]
    roll_ok = roll is not None and float(roll) >= MIN_ROLL_RATE_DPS
    ail_ok = (
        bool(ctrl["aileron_available"])
        and abs(dcl_da) >= MIN_AILERON_CL_DELTA_DEG
        and roll_ok
    )
    ctrl_reasons: list[str] = []
    if not elev_ok:
        ctrl_reasons.append(
            f"elevator_authority:{float(ctrl['elevator_authority']):.4f}<{MIN_ELEVATOR_AUTHORITY:.2f}"
        )
    if not ail_ok:
        if not ctrl["aileron_available"]:
            ctrl_reasons.append("aileron:kanal_yok")
        if abs(dcl_da) < MIN_AILERON_CL_DELTA_DEG:
            ctrl_reasons.append(f"aileron_cl_delta:{abs(dcl_da):.4f}<{MIN_AILERON_CL_DELTA_DEG:.4f}")
        if not roll_ok:
            ctrl_reasons.append(
                "roll_rate:hesaplanamadı" if roll is None
                else f"roll_rate:{float(roll):.1f}<{MIN_ROLL_RATE_DPS:.1f}"
            )
    constraints["control_authority"] = {
        "ok": bool(elev_ok and ail_ok),
        "value": {
            "elevator_authority": float(ctrl["elevator_authority"]),
            "aileron_dcl_ddelta_deg": dcl_da,
            "roll_rate_dps": None if roll is None else float(roll),
        },
        "limit": {
            "min_elevator_authority": MIN_ELEVATOR_AUTHORITY,
            "min_aileron_cl_delta_deg": MIN_AILERON_CL_DELTA_DEG,
            "min_roll_rate_dps": MIN_ROLL_RATE_DPS,
        },
    }
    if ctrl_reasons:
        constraints["control_authority"]["reason"] = "; ".join(ctrl_reasons)
    # ---- trim ---------------------------------------------------------------
    dmax_e = float(ctrl["elevator_dmax_deg"] or 20.0)
    trim_limit = TRIM_DEFLECTION_MARGIN * dmax_e
    cr_de = cr["delta_deg"]
    ap_de = ap["delta_deg"]
    cr_trim_ok = bool(cr["converged"]) and cr_de is not None and abs(float(cr_de)) <= trim_limit + 1e-9
    ap_trim_ok = bool(ap["converged"]) and ap_de is not None and abs(float(ap_de)) <= trim_limit + 1e-9
    trim_reasons: list[str] = []
    if not cr_trim_ok:
        trim_reasons.append(
            "seyir trimi yakınsamadı" if not cr["converged"]
            else f"seyir δe {float(cr_de):+.2f}° > {trim_limit:.1f}°"
        )
    if not ap_trim_ok:
        trim_reasons.append(
            "yaklaşma trimi yakınsamadı" if not ap["converged"]
            else f"yaklaşma δe {float(ap_de):+.2f}° > {trim_limit:.1f}°"
        )
    constraints["trim"] = {
        "ok": bool(cr_trim_ok and ap_trim_ok),
        "value": {
            "cruise": {
                "converged": bool(cr["converged"]),
                "alpha_deg": cr["alpha_deg"],
                "delta_e_deg": cr_de,
                "CL": cr["CL"],
                "Cm": cr["Cm"],
            },
            "approach": {
                "converged": bool(ap["converged"]),
                "alpha_deg": ap["alpha_deg"],
                "delta_e_deg": ap_de,
                "CL": ap["CL"],
                "Cm": ap["Cm"],
            },
        },
        "limit": {
            "cl_tol": TRIM_TOL_CL,
            "cm_tol": TRIM_TOL_CM,
            "delta_e_max_deg": float(trim_limit),
        },
    }
    if trim_reasons:
        constraints["trim"]["reason"] = "; ".join(trim_reasons)
    # ---- limit kutusu -------------------------------------------------------
    violations = list(defn.validate_limits(box))
    box_limits = {
        name: [float(getattr(box, name)[0]), float(getattr(box, name)[1])]
        for name in box.field_names()
    }
    constraints["limit_box"] = {
        "ok": not violations,
        "value": {
            "geometry": {name: getattr(geo, name) for name in box.field_names()},
            "violations": violations,
        },
        "limit": box_limits,
    }
    if violations:
        constraints["limit_box"]["reason"] = "; ".join(violations)
    # ---- kütle bütçesi yazımı (KAPI 2) --------------------------------------
    constraints["mass_budget"] = {
        "ok": bool(mass_ok),
        "value": {
            "defined_empty_kg": empty,
            "budget_empty_kg": budget_empty,
            "diff_pct": float(mass_diff_pct),
            "cg_fraction": geo.cg_fraction,
            "budget_cg_fraction": budget_now.get("cg_fraction"),
            "cg_budget_raw": build["cg_raw"],
            "cg_clamped": bool(build["cg_clamped"]),
            "fixed_systems_kg": float(build["fixed_systems_kg"]),
        },
        "limit": float(MASS_BUDGET_TOL_PCT),
    }
    if not mass_ok:
        constraints["mass_budget"]["reason"] = (
            f"tanımdaki empty_kg {empty:.2f} ile bütçe {budget_empty:.2f} farkı "
            f"%{mass_diff_pct:.3f} > %{MASS_BUDGET_TOL_PCT:g}"
        )
    # ---- W11 ekran kapısı ---------------------------------------------------
    screen_reasons = [str(r) for r in (screen.get("reasons") or [])]
    constraints["screen"] = {
        "ok": bool(screen.get("ok")),
        "value": str(screen.get("summary", "")),
        "limit": "W11 screen_definition ok=True",
    }
    if not screen.get("ok"):
        constraints["screen"]["reason"] = "; ".join(screen_reasons) or "screen reddi"
    # ---- kutu sınırı uyarısı (engelleyici değil) ----------------------------
    box_bd = _box_boundary_check(defn, box)
    constraints["box_boundary"] = {
        "ok": bool(box_bd["ok"]),
        "value": box_bd["value"],
        "limit": {
            "box": box_limits,
            "tolerance": BOX_BOUNDARY_TOL,
        },
        "at_bound": box_bd["at_bound"],
        "warning": box_bd["warning"],
        "blocking": False,
    }
    if box_bd["at_bound"]:
        constraints["box_boundary"]["reason"] = box_bd["warning"]
    # ---- adım sınırı (bilgi) ------------------------------------------------
    changes = _applied_gene_changes(defn, base_vals)
    at_step_bound: list[str] = []
    for key in GENE_KEYS:
        band = _band_bounds(key, float(base_vals[key]), max_step, bounds)
        applied = changes[key]["applied"]
        tol = 1e-9 * max(1.0, abs(band[0]), abs(band[1]))
        if abs(applied - band[0]) <= tol or abs(applied - band[1]) <= tol:
            at_step_bound.append(key)
    constraints["step_limit"] = {
        "ok": True,
        "value": changes,
        "limit": {
            "max_step": float(max_step),
            "relative": ["wingspan_m", "wing_area_m2"],
            "engine_thrust_step_factor": _ENGINE_STEP_FACTOR,
            "sweep_deg_at_max_step": _STEP_SWEEP_DEG_AT_MAXSTEP,
            "abs_at_0p10": dict(_STEP_ABS_AT_0P10),
        },
        "at_step_bound": at_step_bound,
        "request_clamps": request_clamps,
        "blocking": False,
    }
    # ---- predicted ----------------------------------------------------------
    ev_view = dict(ev)
    ev_view["mass_budget_empty_kg"] = budget_empty
    ev_view["cg_budget_raw"] = build["cg_raw"]
    ev_view["cg_clamped"] = bool(build["cg_clamped"])
    ev_view["fixed_systems_kg"] = float(build["fixed_systems_kg"])
    ev_view["aero_buildup_calls"] = int(ev.get("aero_buildup_calls", 0))
    predicted = _predicted_block(ev_view, defn, mass_diff_pct=mass_diff_pct)
    # ---- nedenler -----------------------------------------------------------
    blocking_reasons: list[str] = []
    for key in _BLOCKING_CONSTRAINTS:
        entry = constraints[key]
        if not entry["ok"]:
            blocking_reasons.append(f"{key}: {entry.get('reason', 'ihlal')}")
    if not constraints["screen"]["ok"]:
        if screen_reasons:
            blocking_reasons.extend(f"screen:{item}" for item in screen_reasons)
        else:
            blocking_reasons.append("screen:reddedildi")
    warnings_list = list(box_bd["warnings"])
    reasons = blocking_reasons + warnings_list
    ok = not blocking_reasons
    n_fail = len(blocking_reasons)
    result = {
        "ok": ok,
        "aircraft_def": definition,
        "predicted": predicted,
        "constraints": constraints,
        "reasons": reasons,
    }
    return result, n_fail


# =============================================================================
# 8) Genel API
# =============================================================================


def propose_airframe(
    aircraft_def: dict[str, Any],
    *,
    genes: dict[str, Any],
    max_step: float = 0.10,
) -> dict[str, Any]:
    """``genes`` isteklerinden iki noktalı (seyir + yaklaşma) gövde önerisi üretir.

    Plan §4 ortak arayüzü: ``{"ok", "aircraft_def", "predicted", "constraints",
    "reasons"}`` (+ ``opti``, ``timing_s``, ``codesign_version``). Ayrıntılı
    yöntem, kabul edilen ``genes`` anahtarları, adım sınırları, kütle bütçesi
    yazımı, kısıtlar ve ``ok`` anlamı modül docstring'indedir.

    Args:
        aircraft_def: ``aircraft_def`` sözlüğü (ya da ``AircraftDefinition``);
            mutasyona uğratılmaz.
        genes: Tasarım değişkeni istekleri (``GENE_KEYS``; bilinmeyen anahtar →
            ``ok=False``). Eksikler girdi tanımından/``morph_genes``'ten alınır.
        max_step: Nesil başına göreli açıklık/alan adımı (varsayılan 0,10);
            diğer gen adımları ``max_step/0,10`` ile ölçeklenir.

    Returns:
        Sonuç sözlüğü (docstring "Kısıtlar" / "predicted alanları").

    Raises:
        TypeError: ``aircraft_def`` sözlük/``AircraftDefinition`` değilse ya da
            ``genes`` sözlük değilse.
        ValueError: ``max_step`` pozitif sonlu sayı değilse; ``aircraft_def``
            şema doğrulamasından geçmiyorsa (``AircraftDefinition.from_dict``).
        ImportError: AeroSandbox/casadi kurulu değilse.
    """
    t0 = time.perf_counter()
    timing: dict[str, float] = {}
    max_step_f = _validate_max_step(max_step)
    if not isinstance(genes, dict):
        raise TypeError(f"genes sözlük olmalı; gelen: {type(genes).__name__}")
    if isinstance(aircraft_def, AircraftDefinition):
        base_def = AircraftDefinition.from_dict(copy.deepcopy(aircraft_def.to_dict()))
    elif isinstance(aircraft_def, dict):
        base_def = AircraftDefinition.from_dict(copy.deepcopy(aircraft_def))
    else:
        raise TypeError(
            "aircraft_def sözlük ya da AircraftDefinition olmalı; "
            f"gelen: {type(aircraft_def).__name__}"
        )
    base_payload = base_def.to_dict()
    problems, requests = _validate_genes(genes)
    if problems:
        constraint = {
            "ok": False,
            "value": sorted(str(key) for key in genes),
            "limit": list(GENE_KEYS),
            "reason": "; ".join(problems),
        }
        timing["total_s"] = float(time.perf_counter() - t0)
        return {
            "ok": False,
            "aircraft_def": None,
            "predicted": {},
            "constraints": {"genes": constraint},
            "reasons": list(problems),
            "opti": {
                "solver": "aerosandbox.Opti/ipopt",
                "solved": False,
                "status": "genes_invalid",
                "variables": 0,
                "objective_surrogate_fuel_per_nm_kg": None,
                "design_deltas": {},
                "trim": {},
                "used": False,
                "fallback_to_target": False,
                "aero_buildup_calls": {},
            },
            "timing_s": {key: round(float(value), 6) for key, value in timing.items()},
            "codesign_version": CODESIGN_VERSION,
        }
    box = DEFAULT_LIMIT_BOX
    bounds = _hard_bounds(box)
    base_vals = _base_values(base_payload)
    target_vals, step_info = _apply_gene_requests(base_vals, requests, max_step_f, bounds)
    cg_is_gene = "cg_fraction" in genes
    target_cg_override = float(target_vals["cg_fraction"]) if cg_is_gene else None

    # ---- referans yaklaşma hızı (girdi tanımı = Gen-0/ebeveyn) --------------
    t_mark = time.perf_counter()
    try:
        v_ref_ref_ms = _reference_approach_speed(base_payload)
    except Exception:  # noqa: BLE001 — referans hesaplanamazsa hedef V_ref yedeği kullanılır
        v_ref_ref_ms = None
    if v_ref_ref_ms is not None:
        v_ref_source = "girdi tanımı (Gen-0/ebeveyn)"
    else:
        v_ref_source = "yedek: hedef nokta V_ref (girdi V_ref hesaplanamadı)"
    timing["reference_s"] = float(time.perf_counter() - t_mark)

    # ---- hedef (gen) noktası: kütle bütçesi yaz + gerçek AeroBuildup --------
    t_mark = time.perf_counter()
    try:
        target_build = _build_candidate(
            base_payload, base_vals, target_vals, cg_override=target_cg_override, box=box
        )
    except Exception as exc:  # noqa: BLE001 — aday hatası sonuca dönüşür
        reason = f"hedef tanım kurulamadı: {type(exc).__name__}: {exc}"
        timing["total_s"] = float(time.perf_counter() - t0)
        return {
            "ok": False,
            "aircraft_def": None,
            "predicted": {},
            "constraints": {
                "mass_budget": {"ok": False, "value": None, "limit": 0.0, "reason": reason}
            },
            "reasons": [reason],
            "opti": {"solver": "aerosandbox.Opti/ipopt", "solved": False,
                     "status": "hedef_kurulamadi"},
            "timing_s": {key: round(float(value), 6) for key, value in timing.items()},
            "codesign_version": CODESIGN_VERSION,
        }
    timing["target_build_s"] = float(time.perf_counter() - t_mark)
    target_counts: dict[str, int] = {}
    t_mark = time.perf_counter()
    try:
        target_eval = _eval_two_point(target_build["definition"], counter=target_counts)
    except Exception as exc:  # noqa: BLE001 — AeroBuildup hatası sonuca dönüşür
        reason = f"aero:hedef nokta değerlendirilemedi: {type(exc).__name__}: {exc}"
        timing["target_eval_s"] = float(time.perf_counter() - t_mark)
        timing["total_s"] = float(time.perf_counter() - t0)
        return {
            "ok": False,
            "aircraft_def": target_build["definition"],
            "predicted": {},
            "constraints": {
                "aero": {"ok": False, "value": None, "limit": "AeroBuildup iki nokta",
                         "reason": reason}
            },
            "reasons": [reason],
            "opti": {"solver": "aerosandbox.Opti/ipopt", "solved": False,
                     "status": "hedef_degerlendirilemedi"},
            "timing_s": {key: round(float(value), 6) for key, value in timing.items()},
            "codesign_version": CODESIGN_VERSION,
        }
    timing["target_eval_s"] = float(time.perf_counter() - t_mark)
    target_eval["aero_buildup_calls"] = int(sum(target_counts.values()))

    # ---- duyarlılıklar (gerçek AeroBuildup FD + kütle bütçesi) --------------
    t_mark = time.perf_counter()
    sens_counts: dict[str, int] = {}
    sens: dict[str, Any] = {}
    sens_error: str | None = None
    try:
        sens = _compute_sensitivities(
            base_payload,
            base_vals,
            target_vals,
            cg_is_gene=cg_is_gene,
            target_build=target_build,
            target_eval=target_eval,
            bounds=bounds,
            counter=sens_counts,
        )
    except Exception as exc:  # noqa: BLE001 — duyarlılık hatası Opti'yi atlar
        sens_error = f"{type(exc).__name__}: {exc}"
    timing["sensitivity_s"] = float(time.perf_counter() - t_mark)

    v_ref_used_ms = (
        float(v_ref_ref_ms)
        if v_ref_ref_ms is not None
        else (
            float(target_eval["approach"]["v_ref_ms"])
            if target_eval["approach"]["v_ref_ms"] is not None
            else 300.0 * KT_TO_MS
        )
    )
    v_limit_ms = v_ref_used_ms * (1.0 + APPROACH_SPEED_MARGIN)

    # ---- asb.Opti yerel NLP --------------------------------------------------
    t_mark = time.perf_counter()
    if sens and sens_error is None:
        try:
            opti_res = _solve_opti(
                base_payload=base_payload,
                base_vals=base_vals,
                target_vals=target_vals,
                target_build=target_build,
                target_eval=target_eval,
                sens=sens,
                cg_is_gene=cg_is_gene,
                max_step=max_step_f,
                box=box,
                bounds=bounds,
                v_ref_limit_ms=v_limit_ms,
            )
        except Exception as exc:  # noqa: BLE001 — Opti hatası güvenli geri dönüşe düşer
            opti_res = {
                "solver": "aerosandbox.Opti/ipopt",
                "solved": False,
                "status": _short_error(exc),
                "variables": 0,
                "values": None,
                "raw_deltas": {},
                "trim": {},
                "objective_surrogate_fuel_per_nm_kg": None,
            }
    else:
        opti_res = {
            "solver": "aerosandbox.Opti/ipopt",
            "solved": False,
            "status": f"duyarlilik_hatasi: {sens_error}",
            "variables": 0,
            "values": None,
            "raw_deltas": {},
            "trim": {},
            "objective_surrogate_fuel_per_nm_kg": None,
        }
    timing["opti_s"] = float(time.perf_counter() - t_mark)

    # ---- Opti adayı: kur + gerçek AeroBuildup ile değerlendir ----------------
    candidate_build: dict[str, Any] | None = None
    candidate_eval: dict[str, Any] | None = None
    candidate_counts: dict[str, int] = {}
    candidate_vals: dict[str, float] | None = opti_res.get("values")
    candidate_error: str | None = None
    if candidate_vals is not None:
        max_change = 0.0
        for key in GENE_KEYS:
            if key == "cg_fraction" and not cg_is_gene:
                continue
            old_v = float(target_vals[key])
            new_v = float(candidate_vals[key])
            if key in ("wingspan_m", "wing_area_m2"):
                max_change = max(max_change, abs(new_v / old_v - 1.0))
            else:
                max_change = max(max_change, abs(new_v - old_v))
        if max_change < 1e-9:
            candidate_vals = None
            candidate_error = "opti_hedefle_ayni"
        else:
            t_mark = time.perf_counter()
            try:
                candidate_build = _build_candidate(
                    base_payload,
                    base_vals,
                    candidate_vals,
                    cg_override=(
                        float(candidate_vals["cg_fraction"]) if cg_is_gene else None
                    ),
                    box=box,
                )
                candidate_eval = _eval_two_point(
                    candidate_build["definition"], counter=candidate_counts
                )
                candidate_eval["aero_buildup_calls"] = int(sum(candidate_counts.values()))
            except Exception as exc:  # noqa: BLE001 — aday hatası güvenli geri dönüşe düşer
                candidate_build = None
                candidate_eval = None
                candidate_error = f"{type(exc).__name__}: {exc}"
            timing["candidate_eval_s"] = float(time.perf_counter() - t_mark)

    # ---- ekran + kısıt birleştirme (gerekirse hedefe geri dönüş) -----------
    screen_time = {"acc": 0.0}

    def _screen(defn_payload: dict[str, Any]) -> dict[str, Any]:
        mark = time.perf_counter()
        result = screen_definition(defn_payload)
        screen_time["acc"] += time.perf_counter() - mark
        return result

    def _assemble(
        build_in: dict[str, Any],
        eval_in: dict[str, Any],
        screen_in: dict[str, Any],
    ) -> tuple[dict[str, Any], int]:
        return _assemble_result(
            build_in["definition"],
            eval_in,
            build_in,
            screen_in,
            box=box,
            base_vals=base_vals,
            request_clamps=step_info["clamped"],
            max_step=max_step_f,
            bounds=bounds,
            v_ref_ref_ms=v_ref_used_ms,
            v_ref_source=v_ref_source,
        )

    fallback_notes: list[str] = []
    opti_used = False
    fallback_to_target = False
    if candidate_eval is not None and candidate_build is not None and candidate_vals is not None:
        screen_c = _screen(candidate_build["definition"])
        res_c, fail_c = _assemble(candidate_build, candidate_eval, screen_c)
        if res_c["ok"]:
            chosen_res, chosen_build = res_c, candidate_build
            opti_used = True
        else:
            screen_t = _screen(target_build["definition"])
            res_t, fail_t = _assemble(target_build, target_eval, screen_t)
            if res_t["ok"]:
                fallback_notes.append(
                    "opti adayı kısıtları/ekranı geçemedi; hedef (genes) noktası donduruldu"
                )
                chosen_res, chosen_build = res_t, target_build
                fallback_to_target = True
            elif fail_t < fail_c:
                fallback_notes.append(
                    "opti adayı ve hedef nokta kısıtları geçemedi; daha az ihlalli hedef "
                    "nokta raporlandı"
                )
                chosen_res, chosen_build = res_t, target_build
                fallback_to_target = True
            else:
                fallback_notes.append(
                    "opti adayı ve hedef nokta kısıtları geçemedi; opti adayı raporlandı"
                )
                chosen_res, chosen_build = res_c, candidate_build
                opti_used = True
    else:
        screen_t = _screen(target_build["definition"])
        res_t, _fail_t = _assemble(target_build, target_eval, screen_t)
        chosen_res, chosen_build = res_t, target_build
        if not opti_res.get("solved"):
            fallback_notes.append(
                f"opti çözülemedi ({opti_res.get('status')}); hedef (gen) noktası kullanıldı"
            )
        elif candidate_error and candidate_error != "opti_hedefle_ayni":
            fallback_notes.append(
                f"opti adayı kurulamadı/değerlendirilemedi ({candidate_error}); "
                "hedef (gen) noktası kullanıldı"
            )
    timing["screen_s"] = float(screen_time["acc"])
    if fallback_notes:
        chosen_res["reasons"] = list(chosen_res["reasons"]) + fallback_notes
    # ---- opti bloğu (deterministik) -----------------------------------------
    total_counts = int(sum(target_counts.values())) + int(sum(sens_counts.values()))
    if candidate_eval is not None:
        total_counts += int(sum(candidate_counts.values()))
    opti_block: dict[str, Any] = {
        "solver": str(opti_res.get("solver", "aerosandbox.Opti/ipopt")),
        "solved": bool(opti_res.get("solved")),
        "status": str(opti_res.get("status", "")),
        "variables": int(opti_res.get("variables") or 0),
        "objective_surrogate_fuel_per_nm_kg": opti_res.get(
            "objective_surrogate_fuel_per_nm_kg"
        ),
        "design_deltas": opti_res.get("raw_deltas") or {},
        "trim": opti_res.get("trim") or {},
        "trim_bounds_deg": opti_res.get("trim_bounds_deg") or {},
        "used": bool(opti_used),
        "fallback_to_target": bool(fallback_to_target),
        "trust_region": {"relative": dict(_TRUST_REL), "absolute": dict(_TRUST_ABS)},
        "aero_buildup_calls": {
            "target_eval": int(sum(target_counts.values())),
            "sensitivities": int(sum(sens_counts.values())),
            "candidate_eval": int(sum(candidate_counts.values())),
            "total": total_counts,
        },
        "mass_budget_write": {
            "empty_kg": float(chosen_build["empty_kg"]),
            "mtow_kg": float(chosen_build["mtow_kg"]),
            "allowance_kg": float(chosen_build["allowance_kg"]),
            "cg_raw": float(chosen_build["cg_raw"]),
            "cg_final": float(chosen_build["cg_final"]),
            "cg_clamped": bool(chosen_build["cg_clamped"]),
            "fixed_systems_kg": float(chosen_build["fixed_systems_kg"]),
        },
    }
    timing["total_s"] = float(time.perf_counter() - t0)
    return {
        "ok": bool(chosen_res["ok"]),
        "aircraft_def": chosen_res["aircraft_def"],
        "predicted": chosen_res["predicted"],
        "constraints": chosen_res["constraints"],
        "reasons": list(chosen_res["reasons"]),
        "opti": opti_block,
        "timing_s": {key: round(float(value), 6) for key, value in timing.items()},
        "codesign_version": CODESIGN_VERSION,
    }
