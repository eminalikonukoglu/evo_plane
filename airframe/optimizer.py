"""Gradyan tabanlı kanat optimizasyonu — A2 (Faz 3 ana gövdesi).

plan.md §7 adım 1 ve §2 karar 4/13: gövde evrimi AeroSandbox ile **gradyan
tabanlıdır** ve geometri **sabit limit kutusu** (plan.md §2 karar 15)
içinde kalır. Bu modül, ``designer.analyze_wing`` (gerçek VLM) üzerine
kurulu ilk gerçek optimizasyon çekirdeğidir:

- ``objective`` / ``objective_report`` — seyir verimliliği hedef fonksiyonu
  ``J = CDi(CL_cruise) + ε·CD0`` (gerekçe aşağıda ve docstring'lerde).
- ``optimize_wing`` — VLM-in-the-loop projeksiyonlu gradyan döngüsü: gradyan
  ileri-fark (adım noktası feasibl değilse geri-fark), adım alt-problemi
  casadi ``opti`` ile (kutu sınırları + CL_α doğrusallaştırılmış bant
  kısıtı), her aday **gerçek** ``analyze_wing`` ile değerlendirilir (sıcak
  VLM ~0,02 sn/nokta → 60 iterasyon saniyeler mertebesinde).
- ``apply_optimized`` — optimize sonucunu tanıma yazar: ``evolve.apply_actions``
  aksiyon katmanı **kullanılmaz**; direkt tanım kopyası + limit kutu onayı +
  clamp raporu (``ApplyOptimizedResult``).

**Neden İLK hedef seyir verimliliği?** plan.md §5 Gen 1: ilk gerçek hedefler
"yatay tutuş" ve "sert iniş"tir; max-G baskısı bir kontrol/kazanç sorunudur
(A5 kazanç bacağına aittir) ve kanat geometrisine tek başına yansıtılamaz
(1/CL_α "ödülü" gibi vekiller kontrol tarafını çift sayar). Bu aşamada kanat
için savunulabilir ilk skaler, seyir çalışma noktasındaki indüklenmiş
direnç baskınlığıdır::

    J(S, b) = k·CL_cruise² + ε·CD0 ,   CL_cruise = W / (q·S)

``CL_cruise`` seviye uçuş koşulundan gelir (``L = W``; W = MTOW — en ağır
muhafazakâr koşul) ve alanı (S) hedefe gerçek biçimde bağlar; ``k`` ve
``CD0`` gerçek VLM polar fit'inden gelir (``analyze_wing``: CD = CD0 + k·CL²,
iki AoA noktası 2°/6°). Böylece açıklık (b) ile alan (S) arasında gerçek bir
gerilim kurulur: b↑ → k↓ (AR↑), S↑ → CL_cruise↓ ama AR↓. ``ε`` ile CD0
payının ağırlığı ayrı sabittir (``_CD0_WEIGHT``; 1.0 → J, toplam seyir
sürükleme katsayısıdır).

**Yapısal/max-G cezası (``impose_structural=True``):** yalın J'nin bilinen
kusuru (aşağıda "Dürüst sınırlar") kütle geri-beslemesi olmadan kutunun
üst (b, S) köşesine koşmasıdır: sabit MTOW varsayımıyla CDi hem S hem b
artışıyla azalır, CD0 ise yaklaşık sabittir. Bu mod kusuru iki mekanizma
ile kapatır:

1. **Kütle geri-beslemesi:** kanat alanı ve açıklığı büyüdükçe tahmini kanat
   yapısal kütlesi ve MTOW bütçesi büyür — ``MTOW_est(S,b) = MTOW + w·m_empty·
   ((S/S_gen0)·(b/b_gen0)^2.5 − 1)`` (kanat grubu kütle kesri ``w ≈ 0.13``;
   literatür: Raymer, *Aircraft Design: A Conceptual Approach*, kanat-grup
   ağırlık tabloları savaşçı/transport sınıfında kanat grubunu boş kütlenin
   ~%11-14'ü olarak verir — %12-15 bandı bu aralıktır; alan + açıklık çapası
   donmuş Gen 0 sözleşmesidir, ``_STRUCTURAL_REF_SOURCE``). W10 span-bending
   terimi ``(b/b_gen0)^2.5`` açıklık büyümesini kendi kütle cezasıyla
   dengeler (``_SPAN_BENDING_EXPONENT``; eğilme momenti ∝ b ve boyutlandırılmış
   kesit ∝ b^1.5 → b^2.5); Gen 0 çapasında çarpan 1'dir.
   ``CL_cruise`` bu ``MTOW_est`` ile hesaplanır: geniş kanadın verim avantajı
   kendi kütle cezasıyla dengelenir (S↑ → CL_cruise↓ avantajı, MTOW↑ ile
   kısmen geri döner; b↑ → k↓ avantajı, MTOW↑ ve n_limit↓ ile dengelenir).
2. **max-G cezası:** ``q_limit`` (seyir çalışma noktası dinamik basıncı)
   darbesinde ``n_limit = q·S·CL_max/W``; MTOW'un kütle cezayla büyümesi
   n_limit'i düşürür, n_limit karar 16 (plan.md §2: G ≤ 3.0) eşiğine
   yaklaşırsa sert kuadratik ceza devreye girer (yumuşak eşik limitin
   %10 altında başlar → optimum eşiğin feasible tarafında kalır).
   ``CL_max`` stok f16 CL(α, δe=0) tablosunun tepe değeridir (≈1.829);
   VLM stall modellemez — dürüst sınır.

Beklenen etki: optimum üst köşeden içeri çekilir — S iç bölgede; W10
span-bending kütle terimi (``(b/b_gen0)^2.5``) ile b de kutu üst sınırından
(20 m) içeri dengelenir (varsayılan kutuda ölçüm: b ≈ 18.6 m). Gradyan
makinesi (kutu + bant kısıtları, Armijo
kabul/ret, yakınsama kanıtı) her iki modda da tam ve gerçektir.

**Dürüst sınırlar (yalın mod, ``impose_structural=False``):** yalın kanat
modeli kütle modeliyle bağlanmadığında J, kutu içinde b/S↑ yönünde monoton
eğimli çıkar — bu ilk sorunun optimumu kutunun üst (b, S) köşesine yaklaşır
ve döngü bunu KKT ölçütüyle raporlar. Bu davranış bayt-uyumluluk için
varsayılan olarak korunur; fiziksel kapanış yukarıdaki yapısal moddur.

Zincir bağlantısı (Faz 3 kanıt zinciri): ``optimize_wing`` → ``apply_optimized``
→ ``evolve.roundtrip_verify`` → ``export_f16_variant`` → JSBSim
``load_model`` — alan/açıklık artık **optimize edilmiş** değerlerdir.

Sahiplik: A2 (plan.md §14.1); yazma hakkı yalnızca ``airframe/`` klasöründe.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import Any

from ._lazy import require_casadi
from .conversion import F16_GEN0_SOURCE
from .definition import AircraftDefinition
from .designer import analyze_wing
from .limit_box import DEFAULT_LIMIT_BOX, LimitBox

__all__ = [
    "ApplyOptimizedResult",
    "ClampedField",
    "FieldChange",
    "OptimizeResult",
    "apply_optimized",
    "objective",
    "objective_report",
    "optimize_wing",
]

#: Seyir çalışma noktası hızı (m/s) — ``analyze_wing`` varsayılanıyla aynı;
#: katsayılar boyutsuz olduğundan VLM ile aynı op noktası kullanılır.
_CRUISE_VELOCITY_MPS: float = 100.0

#: ISA deniz seviyesi yoğunluğu (kg/m³) — aerosandbox ISA (yükseklik 0)
#: ile aynı sabit; ``CL_cruise = W/(q·S)`` buradan hesaplanır.
_ISA_DENSITY_SL: float = 1.225

#: Standart yerçekimi (m/s²) — MTOW → ağırlık çevirisi.
_G0: float = 9.80665

#: CD0 teriminin ağırlığı (ε): ``J = CDi(CL_cruise) + ε·CD0``. ε = 1.0 →
#: J, toplam seyir sürükleme katsayısıdır (CD0 + k·CL²); daha zengin
#: gelecek hedeflerde CD0 baskılanmak istenirse bu sabit küçültülür.
_CD0_WEIGHT: float = 1.0

#: CL_α makul bant (/rad) — optimizasyon kısıtı. Alt sınır: kontrol
#: otoritesine pay bırakan kaldırma eğimi tabanı; üst sınır: ince-kanat
#: teorisine (2π) makul marj. ``analyze_wing`` iki noktalı fit'iyle ölçülür.
_CL_ALPHA_MIN_PER_RAD: float = 2.5
_CL_ALPHA_MAX_PER_RAD: float = 4.5

#: Yapısal kütle geri-beslemesi — kanat grubu kütle kesri (boş kütleye oran).
#: Literatür gerekçesi: Raymer, *Aircraft Design: A Conceptual Approach*,
#: kanat-grup ağırlık tabloları savaşçı/transport sınıfında kanat grubunu
#: boş kütlenin ~%11-14'ü olarak verir; %12-15 bandının ortası alınır.
#: ``impose_structural=True`` iken alan büyümesi bu kesirle boş kütleye ve
#: 1:1 MTOW bütçesine yazılır (``_structural_feedback``).
_WING_MASS_FRACTION: float = 0.13

#: Karar 16 (plan.md §2): görev başarı hedefi **max G ≤ 3.0**. max-G cezası
#: bu limiti korur; ``q_limit`` darbesinde ``n_limit = q·S·CL_max/W``.
#: K2 (W4 planı §6): sabitin TEK kaynağı ``metrics.strategy.MAX_G_LIMIT``
#: (A7 sabit modülü) — 3 kopya → 1. Import **tembeldir** (plan.md §2d:
#: erken-modül bağımlılığı kurulmaz); ilk kullanımda import edilip
#: ``_G_LIMIT_CACHE``'e yazılır. Import döngüsü yoktur: ``metrics/`` paketi
#: ``airframe/``'i import etmez (kanıt: ``artifacts/a2_w4/
#: import_cycle_probe.json`` — sys.modules sondası + çift-yön import).
_G_LIMIT_SOURCE: str = "metrics.strategy.MAX_G_LIMIT"

#: Tek-kaynak okuma önbelleği: ``"value"`` → max-G limiti, ``"spec"`` →
#: yapısal provenance özeti (``_structural_spec``). İlk kullanımda dolar.
_G_LIMIT_CACHE: dict[str, float] = {}


def _g_limit() -> float:
    """max-G limitini TEK kaynaktan döndürür (tembel import + önbellek).

    Değer ``metrics.strategy.MAX_G_LIMIT``'dir (plan.md §2 karar 16: ≤ 3.0);
    yerine kaldırılan eski ``_G_LIMIT = 3.0`` sabitiyle sayısal olarak
    birebir aynıdır (davranış-özdeşlik kanıtı: ``artifacts/a2_w4/
    k2_golden_objective_report_after.json`` — düzenleme öncesi/sonrası
    yapısal blok alan alan eşittir).
    """
    cached = _G_LIMIT_CACHE.get("value")
    if cached is None:
        from metrics.strategy import MAX_G_LIMIT  # tembel import — kasıtlı (K2)

        cached = float(MAX_G_LIMIT)
        _G_LIMIT_CACHE["value"] = cached
    return cached

#: max-G cezasının yumuşak eşiği: limitin bu marj altında erken başlar
#: (kuadratik cezanın eğimi limitte zaten baskın olsun ki optimum eşiğin
#: feasible tarafında dengelensin; sert geçiş/ativasyon sıçraması olmaz).
_G_SOFT_MARGIN: float = 0.10

#: max-G ceza ağırlığı (J ölçeğinde): J kutu genelinde ~0.02-0.12 bandında
#: olduğundan ve n_limit aşımı kutu köşesinde ~0.9 G mertebesinde olduğundan
#: 0.05 ağırlığı, %10 aşımı J'nin tamamına yakın cezalandırır — ceza,
#: indüklenmiş direnç kazancını kaldıracak büyüklükte ama gradyan döngüsünün
#: FD ölçeğini bozmayacak kadar yumuşaktır.
_G_PENALTY_WEIGHT: float = 0.05

#: CL_max referansı (max-G cezasının paydası): stok f16 CL(α, δe=0) tablosunun
#: (JSBSim paket-içi ``CLDh``, α ≈ 0.611 rad'da) tepe değeri ≈ 1.829. VLM
#: stall modellemez; bu değer stok şablonun kanıtlanabilir tepe noktasıdır
#: (dürüst sınır: Faz 3 devamında profil/stall modeliyle güncellenir).
_CL_MAX_REF: float = 1.829

#: Kütle geri-beslemesinin **alan çapası**: donmuş Gen 0 sözleşme referansı
#: (``F16_GEN0_SOURCE``; xml_export'un ``_GEN0_CG_FRACTION`` /
#: ``_GEN0_GEAR_HEIGHT_M`` ankraj kalıbının aynısı). Alan oranı Gen 0 kanat
#: alanına göredir; kütle kesri ise değerlendirilen tanımın boş kütlesine
#: uygulanır. Global çapa şarttır: geri-besleme, değerlendirilen noktanın
#: KENDİSİNİ referans alırsa her noktada kimlik olur ve ceza sıfırlanır
#: (yalnış-ankraj tuzağı). Gen 0 tanımı çapada kimliktir (ceza 0).
_STRUCTURAL_REF_AREA_M2: float = float(F16_GEN0_SOURCE["geometry"]["wing_area_m2"])
_STRUCTURAL_REF_SPAN_M: float = float(F16_GEN0_SOURCE["geometry"]["wingspan_m"])
_STRUCTURAL_REF_SOURCE: str = (
    "F16_GEN0_SOURCE (donmuş Gen 0 sözleşme alan + açıklık çapası)"
)

#: Span-bending kütle üssü (W10): kanat yapısal kütlesi açıklıkla
#: ``(b/b_ref)^_SPAN_BENDING_EXPONENT`` ölçeğinde büyür. Eğilme momenti ∝ b,
#: boyutlandırılmış kesit (kayma/burkulma) ∝ b^1.5 → toplam b^2.5; bu üs
#: varsayılan kutuda (8–20 m) optimumu b ≈ 18.6 m'de iç bölgeye çeker (b^1.5
#: ile 20 m duvarına yapışıyordu — W10 ölçümü). Alan terimiyle birlikte:
#: ``m_wing ∝ (S/S_ref)·(b/b_ref)^2.5`` — Gen 0 çapasında (S=S_ref, b=b_ref)
#: çarpan 1 → MTOW_est = MTOW (J kimlikte eski değerle aynı). 14→20 m box
#: genişlemesiyle birlikte açıklık artık kendi kütle cezasını öder
#: (CL_cruise↑ → CDi↑, n_limit↓).
_SPAN_BENDING_EXPONENT: float = 2.5

#: Tasarım değişkenleri (``limit_box`` alan adlarıyla birebir): yalnız
#: kanat açıklığı ve alanı (plan.md §2 karar 14'ün kanat kolları).
_DV_NAMES: tuple[str, str] = ("wingspan_m", "wing_area_m2")

#: Gradyan için ileri-fark adımı: başlangıç değerine göreli (z-uzayında
#: birim adım). VLM deterministiktir; %1 adım gürültüye karşı sağlamdır.
_FD_REL_STEP: float = 0.01

#: Armijo yeterli düşüş katsayısı (klasik c1).
_ARMIJO_C1: float = 1e-4

#: Adım alt-probleminin kuadratik ceza (güven bölgesi) katsayısı sınırları
#: ve başlangıcı; z-uzayı (başlangıca göre ölçeklenmiş) koordinatlarında.
_RHO_INIT: float = 1.0
_RHO_MIN: float = 1e-2
_RHO_MAX: float = 1e6
_RHO_SHRINK: float = 0.5  # kabul: alpha=1 → ceza küçülür (adım büyür)
_RHO_GROW_ACCEPT: float = 2.0  # kabul: alpha<1 → ceza büyür
_RHO_GROW_FAIL: float = 4.0  # ret: tüm denemeler başarısız → ceza büyür

#: Line search deneme sayısı tavanı (alpha 0.5^k).
_MAX_LINE_TRIALS: int = 6

#: Yakınsama: göreli iyileşme eşiği ve art arda zayıf iterasyon sayısı.
_CONV_TOL_REL: float = 1e-6
_CONV_STREAK: int = 3

#: Art arda "hiç kabul" tavanı → duruş (stalled).
_STALL_STREAK: int = 3

#: Yapısal modda duruş sabrı: max-G ceza yüzeyi, line search'ün tüm
#: denemelerini reddettiren keskin bir eğimle başlayabilir; ceza yüzeyi
#: boyunca küçük kabul adımlarının birikmesine fırsat vermek için duruş
#: tavanı yapısal modda daha sabırlıdır (yalın mod birebir ``_STALL_STREAK``).
_STALL_STREAK_STRUCTURAL: int = 8

#: Yapısal modda platyo çıkışı: en iyi J bu sayıda ardışık iterasyonda hiç
#: iyileşmezse ceza yüzeyindeki durağan nokta pratikte KKT'dir ve döngü
#: ``converged`` ile durur (call ekonomisi; yalın mod bu çıkışı kullanmaz —
#: bayt-uyumluluk).
_PLATEAU_STREAK_STRUCTURAL: int = 4

#: Yöntem etiketi (OptimizeResult.method; kanıt/provenance için).
_METHOD: str = (
    "projected-gradient (VLM-in-loop) + casadi opti adım alt-problemi; "
    "gradyan ileri-fark (feasibl değilse geri-fark), Armijo line search"
)

def _structural_spec() -> str:
    """Yapısal/max-G ceza modunun provenance özetini üretir (tembel, önbellekli).

    Eski ``_STRUCTURAL_SPEC`` modül-sabitinin işlevini sürdürür; tek fark
    G_limit değerinin ``_g_limit()``'dan (tek kaynak, K2) okunmasıdır.
    Çıktı dizgesi eski sabitle bayt-birebir aynıdır (``G_limit 3`` — kanıt:
    ``artifacts/a2_w4/k2_golden_optimize_wing_after.json``).
    """
    cached = _G_LIMIT_CACHE.get("spec")
    if cached is None:
        cached = (
            "MTOW_est(S,b) = MTOW + "
            f"{_WING_MASS_FRACTION:g}·m_empty·((S/{_STRUCTURAL_REF_AREA_M2:g})·"
            f"(b/{_STRUCTURAL_REF_SPAN_M:g})^{_SPAN_BENDING_EXPONENT:g}−1) "
            "(kanat kütle kesri; Raymer kanat-grup ~%11-14 bandı; alan + "
            "span-bending açıklık çapası donmuş Gen 0 sözleşmesi); "
            "n_limit = q_limit·S·CL_max/W_est, "
            f"CL_max = stok f16 tepe ≈ {_CL_MAX_REF:g}; "
            "ceza = ağırlık·max(0, n_limit−G_limit·(1−marj))², "
            f"ağırlık {_G_PENALTY_WEIGHT:g}, marj {_G_SOFT_MARGIN:g}, "
            f"G_limit {_g_limit():g}"
        )
        _G_LIMIT_CACHE["spec"] = cached
    return cached

#: Yapısal modda yöntem etiketi (``_METHOD`` + ceza katmanı notu).
_METHOD_STRUCTURAL: str = _METHOD + "; kütle-geribeslemeli MTOW_est + max-G kuadratik ceza"


@dataclass(frozen=True, slots=True)
class FieldChange:
    """Optimize edilen tek alanın eski/yeni kaydı (``apply_optimized``).

    Attributes:
        field_path: Sözleşme alan yolu (ör. ``"geometry.wingspan_m"``).
        before: Kaynak tanımdaki değer.
        after: Optimize edilmiş (kutu onaylı) değer.
        delta: ``after − before``.
    """

    field_path: str
    before: float
    after: float
    delta: float


@dataclass(frozen=True, slots=True)
class ClampedField:
    """Limit kutusuna kırpılan tek alanın kaydı (evolve ``ClampedAction``
    kalıbıyla aynı ruh: kırpma sessiz değildir, istenen/uygulanan çiftiyle
    raporlanır).

    Attributes:
        field_path: Sözleşme alan yolu.
        requested: Kutu öncesi istenen değer (kutu dışı olabilir).
        applied: Kutu sınırına kırpılan uygulanan değer.
        bound: Vurulan sınır: ``"low"`` ya da ``"high"``.
    """

    field_path: str
    requested: float
    applied: float
    bound: str


@dataclass(frozen=True, slots=True)
class OptimizeResult:
    """``optimize_wing`` çıktısı: en iyi tanım + J eğrisi + maliyet verisi.

    Attributes:
        best_definition: En iyi noktadaki tanım (kutu içinde; ``generation``
            ve kimlik alanları girdiyle aynıdır — nesil artışı çağırana
            aittir).
        best_objective: En iyi J değeri.
        initial_objective: Başlangıç (girdi) tanımının J değeri.
        improvement_pct: ``(J0 − J_best)/J0 × 100`` (pozitif = iyileşme).
        iterations: Çalıştırılan döngü iterasyonu sayısı (kabul edilen
            adımlar + redler dahil).
        j_history: Iterasyon başına **bugüne kadarki en iyi** J (monoton
            azalan; uzunluk ``iterations + 1`` — başlangıç dahil).
        x_history: Iterasyon başına en iyi nokta ``(wingspan_m,
            wing_area_m2)``; ``j_history`` ile aynı uzunlukta.
        exit_reason: ``"converged"`` (KKT/yakınsama), ``"budget"`` (iterasyon
            bütçesi doldu) ya da ``"stalled"`` (art arda kabul/red duruşu).
        analyze_calls: Döngü boyunca yapılan ``analyze_wing`` çağrı sayısı
            (her biri 2 gerçek VLM noktasıdır).
        wall_time_s: Toplam duvar-saati süresi (s).
        cl_alpha_at_best: En iyi noktadaki CL_α (/rad; VLM fit).
        k_induced_at_best: En iyi noktadaki indüklenmiş direnç eğimi k.
        cd0_at_best: En iyi noktadaki polar-fit CD0.
        start_clamped: Başlangıç noktası kutu dışıysa kırpma kayıtları;
            kutu içindeyse boş demet.
        objective_spec: Hedef formülünün dizge imzası (provenance).
        method: Yöntem etiketi (``_METHOD``).
        impose_structural: Yapısal/max-G ceza modu bayrağı (``optimize_wing``
            çağrısının aynısı; varsayılan ``False`` = yalın mod).
        n_limit_at_best: En iyi noktadaki ``n_limit = q·S·CL_max/W_est``
            (yapısal modda anlamlı; yalın modda ``nan``).
        mtow_est_at_best: En iyi noktadaki kütle-geribeslemeli MTOW tahmini
            (yapısal modda anlamlı; yalın modda ``nan``).
    """

    best_definition: AircraftDefinition
    best_objective: float
    initial_objective: float
    improvement_pct: float
    iterations: int
    j_history: tuple[float, ...]
    x_history: tuple[tuple[float, float], ...]
    exit_reason: str
    analyze_calls: int
    wall_time_s: float
    cl_alpha_at_best: float
    k_induced_at_best: float
    cd0_at_best: float
    start_clamped: tuple[ClampedField, ...]
    objective_spec: str
    method: str
    impose_structural: bool = False
    n_limit_at_best: float = float("nan")
    mtow_est_at_best: float = float("nan")


@dataclass(frozen=True, slots=True)
class ApplyOptimizedResult:
    """``apply_optimized`` çıktısı (``evolve.ApplyResult`` ruhu, optimize yolu).

    ``evolve.apply_actions`` aksiyon katmanı (A7 ağırlıklı küçük adımlar)
    **kullanılmaz**; optimizasyon sonucu doğrudan tanıma yazılır ve sabit
    limit kutusu ayrıca onaylanır.

    Attributes:
        definition: Optimize değerlerin yazıldığı **yeni** tanım; kaynak
            tanım değiştirilmez (hiçbir alt nesne paylaşılmaz).
        source_definition: Yazımın yapıldığı kaynak tanım (girdideki hâli).
        changes: Yazılan alan deltaları (yalnız değişenler).
        clamped: Kutu kırpma raporu (normalde boş: optimizer zaten kutuda
            çözüm üretir; savunmacı son kırpma burada görünür).
        violations: ``AircraftDefinition.validate_limits`` çıktısı; boş =
            kutu onaylı.
        within_box: ``violations`` boş mu (kapı bayrağı).
    """

    definition: AircraftDefinition
    source_definition: AircraftDefinition
    changes: tuple[FieldChange, ...]
    clamped: tuple[ClampedField, ...]
    violations: tuple[str, ...]
    within_box: bool


def _as_definition(value: AircraftDefinition | dict[str, Any], arg: str) -> AircraftDefinition:
    """Tanım girdisini normalleştirir: sözlükse katı biçimde ayrıştırır."""
    if isinstance(value, AircraftDefinition):
        return value
    if isinstance(value, dict):
        return AircraftDefinition.from_dict(value)
    raise TypeError(
        f"{arg} AircraftDefinition ya da şema sözlüğü olmalı; gelen: {type(value).__name__}"
    )


def _structural_feedback(
    definition: AircraftDefinition, area_m2: float, span_m: float | None = None
) -> dict[str, float]:
    """Kütle geri-beslemesi: kanat alanı + açıklığa bağlı tahmini kütle bütçesi.

    Dürüst vekil model (gerçek ağırlık buildup'ı Faz 3 devamıdır):

    * kanat yapısal kütlesi ``m_wing(S,b) = w·m_empty·(S/S_gen0)·
      (b/b_gen0)^2.5`` — kanat grubu kütle kesri ``w = _WING_MASS_FRACTION``
      (Raymer kanat-grup ~%11-14 bandı; docstring "Yapısal/max-G cezası"
      gerekçesi), kütle kesri değerlendirilen tanımın boş kütlesine uygulanır.
      Span-bending terimi (W10): açıklık büyüdükçe eğilme momenti (∝ b) ve
      boyutlandırılmış kanat yapısı (∝ b^1.5) toplam ``b^2.5`` ile ağırlaşır;
      kutu duvarına yapışan gradyan artık span'ın kendi kütle cezasını öder;
    * MTOW bütçesi 1:1 taşınır: ``MTOW_est(S,b) = MTOW + w·m_empty·
      ((S/S_gen0)·(b/b_gen0)^2.5 − 1)`` — sabit payload+yakıt politikası
      (yakıt-yakıt kaskadı Faz 3 devamı).

    Alan ve açıklık çapaları **donmuş Gen 0 sözleşmesidir**
    (``_STRUCTURAL_REF_AREA_M2`` / ``_STRUCTURAL_REF_SPAN_M``;
    ``_STRUCTURAL_REF_SOURCE``): kütle-geribeslemesi global ve
    çağıran-bağımsızdır. Değerlendirilen noktanın kendi alanı/açıklığı referans
    alınsaydı oran her noktada 1 olur ve ceza kimliğe çökerdi (yanlış ankraj
    tuzağı); Gen 0 tanımı çapada kimliktir (ceza 0, J eski değerle aynı),
    büyüyen alan/açıklık bütçeyi büyütür, küçülen serbest bırakır.

    Args:
        definition: Değerlendirilen tanım (kütle alanları okunur;
            değiştirilmez).
        area_m2: Değerlendirilen kanat alanı (m²).
        span_m: Değerlendirilen kanat açıklığı (m); ``None`` → tanımın
            ``geometry.wingspan_m`` alanı okunur.

    Returns:
        JSON-dönüştürülebilir geri-besleme sözlüğü: çapa/referans değerleri,
        alan oranı, açıklık oranı ve span-bending çarpanı, birleşik kütle
        oranı, tahmini kanat kütlesi, ``delta_empty_kg`` ve ``mtow_est_kg``.
    """
    ref_empty = float(definition.mass.empty_kg)
    ref_mtow = float(definition.mass.mtow_kg)
    span = float(definition.geometry.wingspan_m) if span_m is None else float(span_m)
    area_ratio = float(area_m2) / _STRUCTURAL_REF_AREA_M2
    span_ratio = span / _STRUCTURAL_REF_SPAN_M
    span_factor = span_ratio**_SPAN_BENDING_EXPONENT
    ratio = area_ratio * span_factor
    wing_mass = _WING_MASS_FRACTION * ref_empty * ratio
    delta_empty = _WING_MASS_FRACTION * ref_empty * (ratio - 1.0)
    mtow_est = ref_mtow + delta_empty
    return {
        "spec": _structural_spec(),
        "ref_source": _STRUCTURAL_REF_SOURCE,
        "ref_area_m2": _STRUCTURAL_REF_AREA_M2,
        "ref_span_m": _STRUCTURAL_REF_SPAN_M,
        "area_ratio": area_ratio,
        "span_m": span,
        "span_ratio": span_ratio,
        "span_bending_exponent": _SPAN_BENDING_EXPONENT,
        "span_factor": span_factor,
        "mass_ratio": ratio,
        "empty_kg": ref_empty,
        "mtow_kg": ref_mtow,
        "wing_mass_fraction": _WING_MASS_FRACTION,
        "wing_mass_est_kg": wing_mass,
        "delta_empty_kg": delta_empty,
        "mtow_est_kg": mtow_est,
    }


def objective_report(
    definition: AircraftDefinition | dict[str, Any],
    *,
    velocity_mps: float = _CRUISE_VELOCITY_MPS,
    cd0_weight: float = _CD0_WEIGHT,
    impose_structural: bool = False,
) -> dict[str, Any]:
    """Seyir verimliliği hedefinin tam bileşen raporunu üretir.

    Zincir: ``analyze_wing`` (gerçek VLM, 2°/6°) → ``k``/``CD0``/``CL_α`` →
    seviye uçuş seyir kalkışı ``CL_cruise = W/(q·S)`` (W = MTOW, ISA deniz
    seviyesi) → ``CDi = k·CL_cruise²`` → ``J = CDi + ε·CD0``.

    ``impose_structural=True`` iken iki fiziksel katman eklenir (modül
    docstring "Yapısal/max-G cezası"): (1) ``CL_cruise`` kütle-geribeslemeli
    ``MTOW_est(S)`` ile hesaplanır (geniş kanat kendi kütle cezasını öder);
    (2) ``n_limit = q_limit·S·CL_max/W_est`` karar 16 (G ≤ 3.0) eşiğine
    yaklaşırsa J'ye sert kuadratik ceza eklenir. Raporun ``structural``
    bloğu tüm bileşenleri (dahil cezayı) provenance ile taşır. Bayrak
    ``False`` (varsayılan) iken çıktı, bayrağın tanımlanmasından önceki
    davranışla birebir aynıdır (bayt-uyumluluk).

    Args:
        definition: Sözleşme tanımı ya da şema sözlüğü; değiştirilmez.
        velocity_mps: Seyir hızı (m/s); ``analyze_wing`` op noktasıyla aynı.
        cd0_weight: CD0 terim ağırlığı (ε; bkz. modül docstring).
        impose_structural: Kütle geri-beslemesi + max-G cezası katmanı.

    Returns:
        JSON-dönüştürülebilir rapor: kimlik, geometri, seyir koşulu
        (``q``, ``weight_n``, ``cl_cruise``), VLM türevleri (``cl_alpha_per_rad``,
        ``cd0``, ``k_induced``), hedef bileşenleri (``cdi_cruise``,
        ``cd0_term``, ``j``) ve solver süre bloğu; yapısal modda ek olarak
        ``cruise.mtow_est_kg`` ve ``structural`` bloğu (kütle geri-beslemesi
        + ``n_limit``/ceza kanıtı).

    Raises:
        TypeError: ``definition`` tanım/sözlük değilse.
        ImportError: AeroSandbox kurulu değilse.
        ValueError: Dejenere VLM noktası durumunda.
    """
    defn = _as_definition(definition, "definition")
    if velocity_mps <= 0.0:
        raise ValueError(f"velocity_mps pozitif olmalı: {velocity_mps}")
    analysis = analyze_wing(defn, velocity_mps=velocity_mps)
    area = float(analysis["geometry"]["wing_area_m2"])
    span = float(analysis["geometry"]["wingspan_m"])
    structural: dict[str, float] | None = None
    mtow_kg = float(defn.mass.mtow_kg)
    if impose_structural:
        structural = _structural_feedback(defn, area, span)
        mtow_kg = float(structural["mtow_est_kg"])
    weight_n = mtow_kg * _G0
    q = 0.5 * _ISA_DENSITY_SL * float(velocity_mps) ** 2
    cl_cruise = weight_n / (q * area)
    k_induced = float(analysis["k_induced"])
    cd0 = float(analysis["cd0"])
    cdi_cruise = k_induced * cl_cruise**2
    cd0_term = cd0_weight * cd0
    j = cdi_cruise + cd0_term
    cruise_block: dict[str, Any] = {
        "velocity_mps": float(velocity_mps),
        "density_isa_sl": _ISA_DENSITY_SL,
        "dynamic_pressure_pa": q,
        "mtow_kg": float(defn.mass.mtow_kg),
        "weight_n": weight_n,
        "cl_cruise": cl_cruise,
    }
    if impose_structural and structural is not None:
        n_limit = q * area * _CL_MAX_REF / weight_n
        soft_threshold = _g_limit() * (1.0 - _G_SOFT_MARGIN)
        n_excess = max(0.0, n_limit - soft_threshold)
        g_penalty = _G_PENALTY_WEIGHT * n_excess * n_excess
        j += g_penalty
        cruise_block["mtow_est_kg"] = mtow_kg
        structural_block: dict[str, Any] = {
            **structural,
            "q_limit_pa": q,
            "cl_max_ref": _CL_MAX_REF,
            "n_limit": n_limit,
            "g_limit": _g_limit(),
            "g_soft_threshold": soft_threshold,
            "n_excess": n_excess,
            "g_penalty_weight": _G_PENALTY_WEIGHT,
            "g_penalty": g_penalty,
        }
    report = {
        "aircraft_id": defn.aircraft_id,
        "generation": defn.generation,
        "geometry": {
            "wingspan_m": float(analysis["geometry"]["wingspan_m"]),
            "wing_area_m2": area,
            "sweep_deg": float(analysis["geometry"]["sweep_deg"]),
            "mean_chord_m": float(analysis["geometry"]["mean_chord_m"]),
            "aspect_ratio": float(analysis["geometry"]["aspect_ratio"]),
        },
        "cruise": cruise_block,
        "aero": {
            "cl_alpha_per_rad": float(analysis["cl_alpha_per_rad"]),
            "cl0": float(analysis["cl0"]),
            "cd0": cd0,
            "k_induced": k_induced,
        },
        "objective": {
            "cdi_cruise": cdi_cruise,
            "cd0_weight": float(cd0_weight),
            "cd0_term": cd0_term,
            "j": j,
        },
        "solver": {
            "tool": analysis["solver"]["tool"],
            "version": analysis["solver"]["version"],
            "method": analysis["solver"]["method"],
            "vlm_time_s": float(analysis["solver"]["vlm_time_s"]),
            "import_time_s": float(analysis["solver"]["import_time_s"]),
        },
    }
    if impose_structural and structural is not None:
        report["structural"] = structural_block
    return report


def objective(
    definition: AircraftDefinition | dict[str, Any],
    *,
    velocity_mps: float = _CRUISE_VELOCITY_MPS,
    cd0_weight: float = _CD0_WEIGHT,
    impose_structural: bool = False,
) -> float:
    """Seyir verimliliği hedef fonksiyonu: ``J = CDi(CL_cruise) + ε·CD0``.

    plan.md §7 adım 1 (gövde optimizasyonu gradyan tabanlı) ve plan.md §5
    Gen 1 gerekçesiyle kanat evriminin **İLK** hedefi seyir
    verimliliğidir: Gen 1'in ilk gerçek hedefleri yatay tutuş ve sert
    iniştir; max-G baskısı kazanç bacağına (A5) aittir ve kanat geometrisine
    vekil edilmez. Seyir kalkışı seviye uçuş koşulundan (``W = MTOW``)
    alınır — en ağır koşul, indüklenmiş direnç tahminini muhafazakâr kılar.

    ``impose_structural=True`` iken J'ye iki fiziksel katman eklenir:
    kütle-geribeslemeli ``MTOW_est(S)`` (geniş kanat kendi kütle cezasını
    öder) ve karar 16 (G ≤ 3.0) eşiğine yaklaşmada sert kuadratik max-G
    cezası — ayrıntılar modül docstring "Yapısal/max-G cezası" ve
    ``objective_report`` içindir. ``False`` (varsayılan) yalın davranışı
    birebir sürer (bayt-uyumluluk).

    Args:
        definition: Sözleşme tanımı ya da şema sözlüğü; değiştirilmez.
        velocity_mps: Seyir hızı (m/s); ``analyze_wing`` ile aynı op nokta.
        cd0_weight: CD0 terim ağırlığı (ε).
        impose_structural: Kütle geri-beslemesi + max-G cezası katmanı.

    Returns:
        Skalar J (daha küçük = daha verimli seyir kanadı).

    Raises:
        TypeError / ImportError / ValueError: ``objective_report`` ile aynı.
    """
    return float(
        objective_report(
            definition,
            velocity_mps=velocity_mps,
            cd0_weight=cd0_weight,
            impose_structural=impose_structural,
        )["objective"]["j"]
    )


def _dv_bounds(
    box: LimitBox,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Tasarım değişkenlerinin (span, alan) kutu (alt, üst) ikililerini döndürür."""
    lows: list[float] = []
    highs: list[float] = []
    for name in _DV_NAMES:
        low, high = getattr(box, name)
        lows.append(float(low))
        highs.append(float(high))
    return (lows[0], lows[1]), (highs[0], highs[1])


def _is_feasible(report: dict[str, Any]) -> bool:
    """Aday raporunu kısıtlara göre denetler: CL_α bantı ve k > 0 (+sonluluk).

    Not: max-G cezası (yapısal mod) feasiblity kapısı DEĞİLDİR — ceza,
    hedefin içinde yumuşak/güçlü bir terim olarak çalışır ve n_limit'i
    eşiğin feasible tarafında dengelemeye itar; CL_α bantı ise fiziksel
    bandın dışını hâlâ reddeder (gradyan düşüşünün adım alanını korur).
    """
    j = float(report["objective"]["j"])
    cla = float(report["aero"]["cl_alpha_per_rad"])
    k = float(report["aero"]["k_induced"])
    return (
        math.isfinite(j)
        and math.isfinite(cla)
        and math.isfinite(k)
        and k > 0.0
        and _CL_ALPHA_MIN_PER_RAD <= cla <= _CL_ALPHA_MAX_PER_RAD
    )


def _qp_step(
    z: tuple[float, float],
    gradient: tuple[float, float],
    cl_alpha0: float,
    cl_alpha_grad: tuple[float, float],
    bounds_z: tuple[tuple[float, float], tuple[float, float]],
    rho: float,
) -> tuple[float, float]:
    """Adım alt-problemini casadi ``opti`` ile çözer.

    Kuadratik model ``J(z+d) ≈ J(z) + gᵀd + ρ/2·‖d‖`` minimize edilir;
    kısıtlar: kutu (``l ≤ z+d ≤ u``) ve **doğrusallaştırılmış** CL_α bantı
    (``CL_α_min ≤ CL_α(z) + ∇CL_αᵀd ≤ CL_α_max``). Çözücü ipopt'tur (sessiz);
    casadi/adım hatasında saf en dik iniş yönüne düşülür (line search'ün
    projeksiyonu + feasiblity filtresi güvencedir).
    """
    g0, g1 = float(gradient[0]), float(gradient[1])
    if not (math.isfinite(g0) and math.isfinite(g1)):
        return (-g0 if math.isfinite(g0) else 0.0, -g1 if math.isfinite(g1) else 0.0)
    try:
        casadi = require_casadi()
        opti = casadi.Opti()
        d = opti.variable(2)
        opti.minimize(g0 * d[0] + g1 * d[1] + 0.5 * rho * (d[0] * d[0] + d[1] * d[1]))
        (lz0, lz1), (uz0, uz1) = bounds_z
        opti.subject_to(opti.bounded(lz0 - z[0], d[0], uz0 - z[0]))
        opti.subject_to(opti.bounded(lz1 - z[1], d[1], uz1 - z[1]))
        cla_lin = cl_alpha0 + float(cl_alpha_grad[0]) * d[0] + float(cl_alpha_grad[1]) * d[1]
        opti.subject_to(opti.bounded(_CL_ALPHA_MIN_PER_RAD, cla_lin, _CL_ALPHA_MAX_PER_RAD))
        opti.solver(
            "ipopt",
            {"ipopt.print_level": 0, "ipopt.sb": "yes", "print_time": False},
        )
        solution = opti.solve()
        d0 = float(solution.value(d[0]))
        d1 = float(solution.value(d[1]))
        if math.isfinite(d0) and math.isfinite(d1):
            return (d0, d1)
    except Exception:  # noqa: BLE001 — alt-problem her hata türünde güvenli inişe düşer
        # Kasıtlı geniş yakalama: casadi/opti/ipopt her hata türünde döngü
        # ölmemeli; yedek en dik iniş yönü + projeksiyon + feasibility filtresi.
        return (-g0, -g1)


def optimize_wing(
    definition: AircraftDefinition | dict[str, Any],
    budget_iters: int = 60,
    *,
    limit_box: LimitBox | None = None,
    velocity_mps: float = _CRUISE_VELOCITY_MPS,
    impose_structural: bool = False,
) -> OptimizeResult:
    """Kanat geometrisini seyir verimliliği hedefiyle gradyan-tabanlı optimize eder.

    plan.md §7 adım 1: gövde evrimi **gradyan tabanlıdır**; plan.md §2 karar
    15: geometri **sabit limit kutusundan** çıkamaz. Tasarım
    değişkenleri yalnızca ``wingspan_m`` ve ``wing_area_m2``'dir (kutu
    alanlarıyla birebir; kamber/yük dağılımı gibi ek değişken yoktur —
    yalın dikdörtgen kanat, ``analyze_wing`` modeliyle tutarlı).

    ``impose_structural=False`` (varsayılan): yalın hedef ``J = CDi(CL_cruise,
    W=MTOW) + ε·CD0`` — bilinen kusuruyla (kütle geri-beslemesi olmadığından
    optimum kutu üst köşesine koşar) bugünkü davranışı **birebir** sürer
    (bayt-uyumluluk; ``run0.py`` çağrısı bu imzayla kırılmaz).

    ``impose_structural=True``: fiziksel kapanış — hedefe (1) kütle
    geri-beslemesi (``CL_cruise`` kütle-geribeslemeli ``MTOW_est(S,b)`` ile;
    kanat kütle kesri ~%13, Raymer kanat-grup bandı; W10 span-bending terimi
    ``(b/b_gen0)^2.5``) ve (2) karar 16 (G ≤ 3.0) eşiğine yaklaşmada sert
    kuadratik max-G cezası (``n_limit = q_limit·S·CL_max/W_est``) eklenir.
    Optimum üst köşeden içeri çekilir (S ve b iç bölgede).

    Döngü (VLM-in-the-loop):

    1. Başlangıç = verilen tanım (kutu dışıysa kutuya kırpılır, raporlanır).
    2. Her iterasyonda J ve CL_α gradyanları **ileri-fark** ile ölçülür — her
       fark noktası gerçek ``analyze_wing`` koşusudur (sıcak VLM ~0,02-0,05
       sn; ölçüm noktası feasibl değilse geri-fark'a düşülür).
    3. Adım alt-problemi casadi ``opti`` (ipopt, sessiz) ile çözülür: kutu
       sınırları değişken sınırları olarak bağlanır (``opti.bounded``), CL_α
       bantı doğrusallaştırılmış kısıttır; ceza katsayısı ρ kabul/red
       oranına göre uyarlanır.
    4. Aday nokta kutuya **projeksiyonlanır**, Armijo line search ile kabul
       edilir; her kabul/ret değerlendirmesi yine gerçek VLM'dir.
    5. Çıkış: göreli iyileşme ``_CONV_TOL_REL`` altına inince ("converged"),
       KKT (alt-problem sıfır adım) ya da bütçe/stall ile; çıktı en iyi
       tanım + J eğrisi + iyileşme yüzdesi.

    Args:
        definition: Başlangıç tanımı (``AircraftDefinition`` ya da şema
            sözlüğü); **değiştirilmez**.
        budget_iters: Iterasyon bütçesi (en az 1; varsayılan 60 — sıcak VLM
            ile saniyeler mertebesinde koşum).
        limit_box: Kullanılacak kutu; ``None`` → ``DEFAULT_LIMIT_BOX`` (kutu
            nesiller arası sabittir).
        velocity_mps: Seyir/VLM çalışma noktası hızı (m/s).
        impose_structural: Kütle geri-beslemesi + max-G cezası modu
            (``False`` = yalın mod, bayt-uyumluluk).

    Returns:
        ``OptimizeResult``: en iyi tanım, J eğrisi (iterasyon geçmişi),
        iyileşme yüzdesi, süre/maliyet verisi, çıkış gerekçesi; yapısal
        modda ek olarak ``n_limit_at_best``/``mtow_est_at_best`` doludur.

    Raises:
        TypeError: Girdi tanım/sözlük değilse; kutu ``LimitBox`` değilse.
        ValueError: ``budget_iters < 1`` ya da ``velocity_mps ≤ 0``.
        ImportError: AeroSandbox/casadi kurulu değilse (tembel import,
            Türkçe kurulum ipucuyla).
    """
    base = _as_definition(definition, "definition")
    box = limit_box if limit_box is not None else DEFAULT_LIMIT_BOX
    if not isinstance(box, LimitBox):
        raise TypeError(f"limit_box LimitBox olmalı; gelen: {type(box).__name__}")
    if budget_iters < 1:
        raise ValueError(f"budget_iters en az 1 olmalı: {budget_iters}")
    if velocity_mps <= 0.0:
        raise ValueError(f"velocity_mps pozitif olmalı: {velocity_mps}")

    (low_b, low_s), (high_b, high_s) = _dv_bounds(box)
    span0 = float(base.geometry.wingspan_m)
    area0 = float(base.geometry.wing_area_m2)
    # Başlangıç kutu dışına taşıyorsa kutuya kırp (raporla) — optimizer
    # yalnız kutu içinde çalışır (plan.md §2 karar 15).
    start_clamped: list[ClampedField] = []
    span_start = min(max(span0, low_b), high_b)
    if span_start != span0:
        start_clamped.append(
            ClampedField(
                field_path=f"geometry.{_DV_NAMES[0]}",
                requested=span0,
                applied=span_start,
                bound="low" if span0 < low_b else "high",
            )
        )
    area_start = min(max(area0, low_s), high_s)
    if area_start != area0:
        start_clamped.append(
            ClampedField(
                field_path=f"geometry.{_DV_NAMES[1]}",
                requested=area0,
                applied=area_start,
                bound="low" if area0 < low_s else "high",
            )
        )

    ref = (span_start, area_start)  # z-uzayı referansı (ölçekleme)
    calls = {"n": 0}

    def eval_z(z: tuple[float, float]) -> tuple[float, bool, dict[str, Any]]:
        """z noktasını gerçek VLM ile değerlendirir: (J, feasibl, rapor)."""
        trial = _definition_at(base, z[0] * ref[0], z[1] * ref[1])
        calls["n"] += 1
        report = objective_report(
            trial, velocity_mps=velocity_mps, impose_structural=impose_structural
        )
        return float(report["objective"]["j"]), _is_feasible(report), report

    t0 = time.perf_counter()
    z_cur = (1.0, 1.0)
    j_cur, _feasible_start, report_cur = eval_z(z_cur)
    best = (j_cur, z_cur[0] * ref[0], z_cur[1] * ref[1], report_cur)
    j_history: list[float] = [j_cur]
    x_history: list[tuple[float, float]] = [(z_cur[0] * ref[0], z_cur[1] * ref[1])]
    rho = _RHO_INIT
    conv_streak = 0
    fail_streak = 0
    iterations = 0
    exit_reason = "budget"
    stall_limit = _STALL_STREAK_STRUCTURAL if impose_structural else _STALL_STREAK
    plateau_streak = 0  # yalnız yapısal modda tüketilir (platyo çıkışı)

    while iterations < budget_iters:
        iterations += 1
        # --- 1) Gradyan: ileri-fark (feasibl değilse geri-fark) ----------
        cla0 = float(report_cur["aero"]["cl_alpha_per_rad"])
        gradient = [0.0, 0.0]
        cl_alpha_grad = [0.0, 0.0]
        fd_ok = True
        for axis in (0, 1):
            h = _FD_REL_STEP
            z_plus = list(z_cur)
            z_plus[axis] += h
            j_plus, feasible_plus, report_plus = eval_z(tuple(z_plus))
            if feasible_plus:
                gradient[axis] = (j_plus - j_cur) / h
                cl_alpha_grad[axis] = (
                    float(report_plus["aero"]["cl_alpha_per_rad"]) - cla0
                ) / h
                continue
            z_minus = list(z_cur)
            z_minus[axis] -= h
            j_minus, feasible_minus, report_minus = eval_z(tuple(z_minus))
            if feasible_minus:
                gradient[axis] = (j_cur - j_minus) / h
                cl_alpha_grad[axis] = (
                    cla0 - float(report_minus["aero"]["cl_alpha_per_rad"])
                ) / h
            else:
                fd_ok = False  # her iki yönde de ölçüm yok — bileşen 0 kalır

        if not fd_ok:
            # Gradyan ölçülemedi: konumfeasibility sorunu — dürüst duruş.
            exit_reason = "stalled"
            break

        # --- 2) Adım alt-problemi (casadi opti: kutu + CL_α bantı) -------
        bounds_z = ((low_b / ref[0], low_s / ref[1]), (high_b / ref[0], high_s / ref[1]))
        d_step = _qp_step(z_cur, (gradient[0], gradient[1]), cla0,
                          (cl_alpha_grad[0], cl_alpha_grad[1]), bounds_z, rho)
        if max(abs(d_step[0]), abs(d_step[1])) < 1e-9:
            exit_reason = "converged"  # kutu-kısıtlı durağan nokta (KKT)
            break

        # --- 3) Projeksiyon + Armijo line search (her deneme gerçek VLM) --
        accepted = False
        alpha = 1.0
        for _ in range(_MAX_LINE_TRIALS):
            z_try = (
                min(max(z_cur[0] + alpha * d_step[0], bounds_z[0][0]), bounds_z[1][0]),
                min(max(z_cur[1] + alpha * d_step[1], bounds_z[0][1]), bounds_z[1][1]),
            )
            dz = (z_try[0] - z_cur[0], z_try[1] - z_cur[1])
            if max(abs(dz[0]), abs(dz[1])) < 1e-12:
                break  # projeksiyon adımı sıfırladı (bant/kutu tıkadı)
            j_try, feasible_try, report_try = eval_z(z_try)
            slope = gradient[0] * dz[0] + gradient[1] * dz[1]
            if slope < -1e-12:
                ok = feasible_try and j_try <= j_cur + _ARMIJO_C1 * slope
            else:  # projeksiyon iniş yönünü tüketti: katı düşüş iste
                ok = feasible_try and j_try < j_cur
            if ok:
                z_cur, j_cur, report_cur = z_try, j_try, report_try
                accepted = True
                break
            alpha *= 0.5

        if accepted:
            fail_streak = 0
            if best[0] > j_cur:
                best = (j_cur, z_cur[0] * ref[0], z_cur[1] * ref[1], report_cur)
            rho = max(_RHO_MIN, rho * (_RHO_SHRINK if alpha == 1.0 else _RHO_GROW_ACCEPT))
        else:
            rho = min(_RHO_MAX, rho * _RHO_GROW_FAIL)
            fail_streak += 1

        # --- 4) Geçmiş + yakınsama ---------------------------------------
        best_j = best[0]
        j_history.append(best_j)
        x_history.append((best[1], best[2]))
        improvement = (j_history[-2] - best_j) / max(abs(best_j), 1e-300)
        if accepted and improvement <= _CONV_TOL_REL:
            conv_streak += 1
            if conv_streak >= _CONV_STREAK:
                exit_reason = "converged"
                break
        elif accepted:
            conv_streak = 0
        if fail_streak >= stall_limit:
            exit_reason = "stalled"
            break
        if impose_structural:
            # Platyo çıkışı (yalnız yapısal mod): en iyi J artık
            # iyileşmiyorsa ceza yüzeyinde durağan (pratikte KKT) nokta
            # bulunmuştur; kalan bütçe harcanmaz.
            plateau_streak = 0 if improvement > _CONV_TOL_REL else plateau_streak + 1
            if plateau_streak >= _PLATEAU_STREAK_STRUCTURAL:
                exit_reason = "converged"
                break

    best_j, best_span, best_area, best_report = best
    initial_j = j_history[0]
    improvement_pct = (initial_j - best_j) / abs(initial_j) * 100.0 if initial_j != 0.0 else 0.0
    structural_at_best = best_report.get("structural")
    spec = (
        f"J = CDi(CL_cruise) + {_CD0_WEIGHT:g}·CD0; "
        f"CL_cruise = W_MTOW/(q·S), V={velocity_mps:g} m/s ISA-SL"
    )
    if impose_structural:
        spec += f"; +yapısal/max-G ({_structural_spec()})"
    return OptimizeResult(
        best_definition=_definition_at(base, best_span, best_area),
        best_objective=best_j,
        initial_objective=initial_j,
        improvement_pct=improvement_pct,
        iterations=iterations,
        j_history=tuple(j_history),
        x_history=tuple(x_history),
        exit_reason=exit_reason,
        analyze_calls=calls["n"],
        wall_time_s=time.perf_counter() - t0,
        cl_alpha_at_best=float(best_report["aero"]["cl_alpha_per_rad"]),
        k_induced_at_best=float(best_report["aero"]["k_induced"]),
        cd0_at_best=float(best_report["aero"]["cd0"]),
        start_clamped=tuple(start_clamped),
        objective_spec=spec,
        method=_METHOD_STRUCTURAL if impose_structural else _METHOD,
        impose_structural=impose_structural,
        n_limit_at_best=(
            float(structural_at_best["n_limit"]) if structural_at_best else float("nan")
        ),
        mtow_est_at_best=(
            float(structural_at_best["mtow_est_kg"]) if structural_at_best else float("nan")
        ),
    )


def _definition_at(
    base: AircraftDefinition, span: float, area: float
) -> AircraftDefinition:
    """Baz tanımın yalnız DV alanlarını (span, alan) değiştirilmiş kopyası."""
    return replace(
        base,
        geometry=replace(base.geometry, wingspan_m=float(span), wing_area_m2=float(area)),
    )


def apply_optimized(
    result: OptimizeResult,
    source_definition: AircraftDefinition | dict[str, Any],
    *,
    limit_box: LimitBox | None = None,
) -> ApplyOptimizedResult:
    """Optimize sonucunu kaynak tanıma yazar (direkt kopya + kutu onayı).

    ``evolve.apply_actions`` aksiyon katmanı **kullanılmaz**: optimizasyon
    zaten geometriyi üretmiştir; burada yalnız (1) kaynak tanıma DV alanlarının
    yazımı (kimlik/kütle/motor/base_model korunur), (2) savunmacı son kutu
    sıkıştırması + clamp raporu ve (3) ``validate_limits`` onayı yapılır.
    ``generation`` değişmez — nesil artışı çağırana (A1) aittir.

    Args:
        result: ``optimize_wing`` çıktısı.
        source_definition: Yazılacak baz tanım (sözlük kabul edilir);
            genelde ``optimize_wing``'e verilen girdinin kendisidir.
        limit_box: Onay kutusu; ``None`` → ``DEFAULT_LIMIT_BOX``.

    Returns:
        ``ApplyOptimizedResult``: yeni tanım + delta/clamp/onay kayıtları.

    Raises:
        TypeError: ``result`` ``OptimizeResult`` değilse, girdi tanım/sözlük
            değilse ya da kutu ``LimitBox`` değilse.
        KeyError: Kaynak sözlükte zorunlu alan eksikse (``from_dict``).
    """
    if not isinstance(result, OptimizeResult):
        raise TypeError(f"result OptimizeResult olmalı; gelen: {type(result).__name__}")
    source = _as_definition(source_definition, "source_definition")
    box = limit_box if limit_box is not None else DEFAULT_LIMIT_BOX
    if not isinstance(box, LimitBox):
        raise TypeError(f"limit_box LimitBox olmalı; gelen: {type(box).__name__}")

    best_values = {
        "wingspan_m": float(result.best_definition.geometry.wingspan_m),
        "wing_area_m2": float(result.best_definition.geometry.wing_area_m2),
    }
    clamped: list[ClampedField] = []
    final_values: dict[str, float] = {}
    for name, requested in best_values.items():
        low, high = getattr(box, name)
        applied = min(max(requested, low), high)
        final_values[name] = applied
        if applied != requested:
            clamped.append(
                ClampedField(
                    field_path=f"geometry.{name}",
                    requested=requested,
                    applied=applied,
                    bound="low" if requested < low else "high",
                )
            )
    optimized = _definition_at(source, final_values["wingspan_m"], final_values["wing_area_m2"])

    changes: list[FieldChange] = []
    for name in ("wingspan_m", "wing_area_m2"):
        before = float(getattr(source.geometry, name))
        after = final_values[name]
        if before != after:
            changes.append(
                FieldChange(
                    field_path=f"geometry.{name}",
                    before=before,
                    after=after,
                    delta=after - before,
                )
            )
    violations = tuple(optimized.validate_limits(box))
    return ApplyOptimizedResult(
        definition=optimized,
        source_definition=source,
        changes=tuple(changes),
        clamped=tuple(clamped),
        violations=violations,
        within_box=not violations,
    )
