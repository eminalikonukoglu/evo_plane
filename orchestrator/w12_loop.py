"""W12 D3 A4 — Yeni nesil evrim döngüsü (CMA-ES + sentez + W12 seçimi; ``w12-v2``).

Plan: ``docs/w12_duzeltme_plani_5_ajan.md`` §5 D3 A4 maddeleri 1–6 + KAPI 3 +
§9 kararlar. Eski ``orchestrator.multigen.run_generations`` (W10 skoru, sabit
aksiyon tablosu, ``--strategy legacy``) DEĞİŞMEDEN kalır; bu modül yeni yoldur
(``--strategy w12``, CLI varsayılanı). Kütüphane API'si ``run_w12_generations``.

Nesil akışı (her nesil ``g = 0 .. n−1``)
---------------------------------------
1. **10 çekirdek aday üret** — ``[0, 1]^11`` normalize kutuda 11 gen (A3 ``GENE_KEYS``;
   fiziksel kutu ``W12_GENE_BOUNDS``):
   * 4 aday **CMA-ES** örneklemi (``orchestrator.w12_cma.W12CmaEs``; λ=4, μ=2,
     σ0=0.25; başlangıç ortalaması şampiyon tanımının normalize genleri;
     örnekleme sonrası [0, 1] kırpım),
   * 5 aday **arşiv/elit** — arşivdeki en iyi adayların genlerine ``ELITE_MUTATION_SIGMA``
     (0.08) ile tohumlu mutasyon; arşiv boşsa (ör. gen 0) CMA örneklemiyle doldurulur,
   * 4 aday **çeşitlilik** — tohumlu Latin Hypercube (LHS) + mevcut nesil/arşiv
     genlerine en az ``DIVERSITY_MIN_DISTANCE`` (0.75) Öklid mesafesi (en fazla
     ``DIVERSITY_MAX_TRIES`` deneme; bulunamazsa en uzak deneme seçilir).
   Her aday için ``propose_airframe(parent_def, genes=genes, max_step=0.10)``
   (parent = şampiyon ``aircraft_def``; konvansiyonel/legacy tanım — ``topology``
   yok). ``ok=False`` → elenir (``propose_failed``). Ardından
   ``screen_definition(cand_def)`` kaydedilir; ``ok=False`` → elenir
   (``screen_failed``). Aynı tanım parmak izi (``aircraft_fingerprint``:
   ``aircraft_id``/``generation`` hariç kanonik sha256) çakışan aday tohumlu
   küçük gen jitter'ı (``JITTER_SIGMA`` = 0.03) ile BİR kez yeniden önerilir;
   hâlâ çakışıyorsa ``duplicate_fingerprint`` ile elenir (uçmaz; farklı gövde
   sayısını korur).
2. **Sentez — TABAN GÖVDE, nesil başına TEK sentez (W12.2)** — ekrandan geçen
   (``screened``) en az 1 aday varsa nesil içinde **BİR KEZ**
   ``synthesize_autopilot(base_def, DEFAULT_AUTOPILOT_DEF, seed=synth_seed)``
   çağrılır: ``base_def = _default_base_aircraft_def()`` =
   ``default_aircraft_definition().to_dict()`` (**TABAN GÖVDE**; adayın
   ``aircraft_def``'i sentez girdisi DEĞİLDİR), ``synth_seed =
   1000 + g + 10·offset`` (``offset = base_seed mod 43``; 43 → ``1000 + g``,
   47 → ``1040 + g``; A2 ayar havuzu ``1000 + (seed mod 1000)``). Çağrı
   **seridir** (ana süreç) — A2'nin
   tam görev sentezi kendi içinde uçuşları koşar; dış ``ProcessPoolExecutor``
   kullanılmaz (``synth_workers`` / ``W12_SYNTH_WORKERS`` API'de geriye uyum
   için durur, sentezde kullanılmaz; ``_synthesis_worker`` /
   ``_synthesize_entries`` yardımcıları da geriye uyum için modülde kalır).
   ``synthesize_fn`` enjeksiyonu bu TEK çağrıda kullanılır. Sonuç
   ``_normalize_synthesis`` ile normalize edilir; TÜM screened adaylar aynı
   sentez kaydını (``candidate["synthesis"]`` ayrı kopya), aynı
   ``autopilot_def``'i (ayrı kopya) ve ``autopilot_source = "base_airframe"``
   alanını paylaşır → ``fair_incumbent`` (şampiyon gövde + aynı AP) tamamen
   aynı-otopilot kıyası olur. **Gerekçe (W12.2 kullanıcı bulgusu):** otopilot
   aday gövdeye özel sentezlendiğinde taban gövdeye genelleşmiyor, aynı taban
   gövde seçilen ayara göre 20 uçuşta 5–20 tam başarı veriyordu; otopilot
   yalnız taban gövdede geniş havuzlu tam görev uçuşlarıyla ayarlanır. Ortak
   sentez ``not ok`` ise screened TÜM adaylar ``synth_failed`` olur
   (``synth_ok = 0, synth_failed = n_screened``), ``errors``'a TEK kayıt
   yazılır (``config = "base"``). ``candidates_synthesized`` olayı
   ``airframe="base"``, ``synthesis_airframe_fingerprint``,
   ``autopilot_source="base_airframe"``, ``synth_calls`` (0/1), ``synth_seed``
   taşır. Nesil kaydında üst düzey ``autopilot_source`` + ``synthesis`` özeti
   (tek çağrı) bulunur. Eski aday başına ``(g·40 + j·3) mod 300`` tohumu KAPI 3
   düzeltmesiyle kaldırılmıştı; ortak havuz korunur. Tohum bantları ayrık:
   sentez 1000–1486, değerlendirme 1500–1776, ön eleme 1800–1992, onay
   5000–5999.
3. **Uçuş ön elemesi (pre-screen) — finalist seçimi tam görev kanıtıyla
   (W12.3 iniş uyumlu seçim)** — sentezi ``ok`` TÜM adaylar (≤ 16) için
   **değerlendirme havuzundan AYRI** ``PRESCREEN_SCENARIOS`` (**12**) senaryosu
   koşulur: **``prescreen_seed = 1800 + g + 3·offset``** (D3.2 sızıntı
   düzeltmesi: eval havuzunun ilk 4'ü KULLANILMAZ) ile
   ``gen_mission_scenarios(PRESCREEN_POOL_SIZE=20, prescreen_seed)`` havuzu
   üretilir ve sabit **``PRESCREEN_SCENARIO_INDICES = (0,1,2,3,4,5,6,7,8,9,12,17)``**
   seçilir (grid 0–9: sakin/ağır, arızasız/engine/flap_gear/cg_shift/sensor_noise
   + MC 12,17: güçlü rüzgâr/shear/CG vb.; sınıf düzeni tüm tohumlarda sabit).
   Tam görev slim uçuşları (``use_twin_commands=True``, telemetri/snapshot yok).
   Varsayılan ``_prescreen_candidates``: havuz öncesi her aday için
   ``prepare_aircraft_variant`` seri çağrılır (varyantlar sentezden zaten
   önbellekte), sonra tek ``multiprocessing.Pool(workers)`` ile ``(aday,
   senaryo)`` görevleri üst düzey ``_prescreen_worker`` → ``runner_jsbsim.
   runner.worker_entry([scenario], "", autopilot_def, use_twin_commands=True,
   aircraft_def=...)``. Worker istisnası o uçuşu düşürür (``full`` sayılmaz) ve
   ``errors``'a YAZILMAZ (aday eleme kanıtıdır; ``prescreen.error`` / eksik
   satır olarak görünür). Test enjeksiyonu: ``prescreen_fn(configs, scenarios,
   *, workers) -> {candidate_id: [row, ...]}`` (``configs`` öğesi
   ``{candidate_id, aircraft_def, autopilot_def}``); verilirse gerçek havuz
   açılmaz. Aday kaydı: ``prescreen = {flights, full, partial, failure,
   crash_count, hard_landing_count, no_touchdown_count, goaround_count,
   touchdown_count, touchdown_ratio, full_rate, scenario_ids,
   scenarios_expected, error}``; ``crash_count`` = ``"crash"`` reason ya da
   ``crash_cause`` dolu (``selection_w12`` ile aynı), ``hard_landing_count`` =
   ``"hard_landing"`` reason; ``no_touchdown_count`` = ``td_speed_error_kt``
   sonlu değil YA DA ``failure_reasons`` içinde ``no_touchdown_float`` /
   ``goaround_abort`` / ``crash`` (W12.3); ``goaround_count`` =
   ``goaround_abort``; ``touchdown_count`` = temas eden (no-touchdown olmayan)
   satır; ``touchdown_ratio = touchdown_count / scenarios_expected`` (expected=0
   → 0.0); ``full_rate = full / scenarios_expected`` (eksik/boş satır full
   sayılmaz, touchdown sayılmaz; ``infra_failure`` satırlar hiçbir sayaca
   girmez). Rapor/olay: nesil kaydında ``prescreen_seed`` (tohum) ve
   ``eval_seed`` AYRI alanlar; ön eleme kaydı ``prescreen.seed = prescreen_seed``,
   ``prescreen.eval_seed = eval_seed``, ``prescreen.pool_size = 20``,
   ``prescreen.indices = [0..9,12,17]``; ``prescreen.scenario_ids =
   m{prescreen_seed}-...`` (indeks sırası); ``count`` ön eleme senaryo sayısını
   etkilemez (hep 12). Bütçe: ``flight_budget_breakdown["prescreen"]`` =
   ``n_ok × 12`` (sentez-ok ≤ 16 → ≤ 192; gerçek koşulan satır sayısı
   ``flights_total``'a girer).
4. **Finalistler (4) — iniş uyumlu sıra (W12.3)** — sentezi ``ok`` adaylar
   arasında **``(prescreen_crash_count asc, prescreen_no_touchdown_count asc,
   prescreen_hard_landing_count asc, prescreen_full desc, synthesis
   objective_selected asc, aday index asc)``**; prescreen'de satırı
   olmayan/hatalı aday **EN SONA**. İlk ``FINALISTS`` (4) finalist; kalanlar
   ``not_in_top4``. Sentez-ok aday sayısı ≤ 4 ise hepsi finalist (prescreen yine
   koşulur, raporlanır). **Gerekçe (KAPI 3 seed 47 d32 + retrospektif kanıt):**
   eski 4 senaryoluk ön eleme 15/16 adaya 4/4 verip güvenli/güvensiz adayı
   ayırt edemiyordu; seçilen ilk 4 finalistin 4'ü de güvenlik vetosu aldı
   (temas etmeyen uçuşlar → ``temas_hizi_hatasi`` / ``crash_artisi``; gen2'de
   16 adayın 5'i güvenli, hepsi ``not_in_top4`` kalmıştı). 12 senaryoluk havuz
   iniş uyumluluğunu görüyor: aynı 16 adayda yeni sıra ile ilk 4 = c10, c11,
   c05, c08 → 4/4 güvenli. Segment objective'i tek başına tam görev güvenliğini
   öngörmüyor; önce kaza, temas etmeme, sert iniş, sonra full, en son objective.
5. **Değerlendirme uçuşları — ADİL kıyas (D3.1)** — ``eval_seed = 1500 + g +
   5·offset``; ``gen_mission_scenarios(count, eval_seed)`` bir kez üretilir
   (CRN; yalnız değerlendirme/fair/atıf havuzu — ön eleme AYRI tohum
   havuzunda, ``prescreen_seed``). Şampiyon = o an
   mevcut ``(aircraft_def, autopilot_def)``; ilk nesil
   ``default_aircraft_definition()`` + ``DEFAULT_AUTOPILOT_DEF``. Aynı havuzda
   ``run0.run_generation(..., use_twin_commands=True, write_telemetry=False,
   write_snapshot=False, screen=False, workers=workers)`` ile slim koşulur:
   * şampiyon (20 uçuş, ``base``);
   * her finalist için **iki** koşum: (1) ``eval_finalist`` = aday gövde +
     adayın sentezli AP'si; (2) **``fair_incumbent``** = **şampiyon gövde +
     adayın sentezli AP'si** (aynı otopilot → yalnız gövde etkisi; 4×20 = 80
     uçuş, ayrı bütçe kalemi ``fair_incumbent``, ``timings["fair_incumbent_s"]``).
   Değerlendirme ``evaluate_promotion(cand_rows, fair_rows, ...)`` ile ADİL
   tabana göre yapılır (``candidate["screening"]`` = ``evaluation``: güvenlik
   vetoları, yakıt delta/GA, Pareto buradan; ``promising``/``_best_promising``/
   ``_best_finalist`` adil ``screening``'i kullanır). Gerçek şampiyona göre
   kıyas bilgi amaçlıdır (``evaluation_vs_champion`` = ``screening_vs_champion``).
   Varsayılan ``count=20``: şampiyon 20 + finalist 80 + adil taban 80 = 180 uçuş.
6. **Umut veriyor + onay (adil taban)** — umut veren aday: ``safety.ok`` ve
   ``veto_reasons`` boş VE (``fuel_delta_kg_per_nm < 0`` ya da
   ``pareto.candidate_dominates`` — adil tabana göre). Umut verenlerin en iyisi
   (en düşük ``fuel_delta_kg_per_nm``; beraberlikte en düşük ``empty_kg``; sonra
   aday sırası) onaya gider:
   * 1. havuz: ``confirm_seed = 5000 + 15·g + 2·offset`` (5000–5999 bandı),
     250 çift (500 uçuş; aday tarafı aday gövde + aday AP'si, **şampiyon
     (fair_incumbent) tarafı şampiyon gövde + adayın sentezli AP'si** — aynı
     otopilot — aynı 250 senaryoda CRN) → ``evaluate_promotion(...)``
     (**``n_flights`` VERİLMEZ**: D2 sözleşmesinde ``n_flights`` toplam uçuştur,
     ``n_flights // 2`` çift; 250 çift için 250 değil 500 uçuş / ya da hiç
     vermemek gerekir),
   * ``need_more`` ve ``next_n == 500`` → 2. havuz ``confirm_seed + 7`` (250
     çift daha), 500 çiftlik birleşik havuzla yeniden ``evaluate_promotion`` →
     ``promoted`` / ``held`` (500'de hâlâ ``need_more`` dönerse güvenlik ağı:
     ``held`` sayılır).
   ``promoted`` → şampiyon güncellenir; ``held`` → şampiyon kalır. Umut vermeyen
   ya da seçilmeyen finalistler ``held`` (gerekçe kayıtta). Onay yoksa 0 ek uçuş.
7. **Katkı ayrıştırması** — nesilin en iyi finalisti (onaya giden ya da en iyi
   sıralı) için aynı ``eval_seed`` havuzunda tek ek koşum: aday gövde +
   ``DEFAULT_AUTOPILOT_DEF`` (``airframe_only``; ``count`` uçuş, bütçe kalemi
   ``attribution`` = ``count``). Diğer bloklar: (a) ``combined`` = aday gövde +
   aday AP (finalistin kendi değerlendirmesi); (b) ``autopilot_only`` =
   **şampiyon gövde + aday AP** — değerlendirmede uçulan ``fair_incumbent``
   satırları yeniden kullanılır (**ek uçuş yok**; satır yoksa ``None`` + hata
   kaydı); (c) ``champion`` = şampiyon gövde + şampiyon AP. Her blok:
   ``full/partial/failure/full_rate``, ``fuel_per_nm_kg`` medyanı,
   ``td_speed_error_abs_median_kt``, ``safety_ok``/``vetoes``, ``max_g_land_p90``
   + ``airframe``/``autopilot``/``same_autopilot`` (combined ve autopilot_only
   True; airframe_only ve champion False). Diğer finalistlerde ``attribution``
   yalnız ``combined`` + ``None``.
8. **CMA-ES güncellemesi** — yalnız kendi 8 örneklemi (λ=8) üzerinden, uygunluk
   değeri küçük iyi (aşağıdaki sabitler); arşiv/çeşitlilik adayları enjeksiyondur
   (CMA dağılımını güncellemez), her adayın ``fitness`` değeri kayda yazılır.
9. **Arşiv** — şampiyon değişince eski şampiyon + bu neslin güvenliği geçen iyi
   finalistleri arşive eklenir (``aircraft_fingerprint`` ile tekilleştirme; en
   iyi ``ARCHIVE_MAX``). Arşiv kaydı: ``{genes, x, aircraft_def, autopilot_def,
   gen, eval_full_rate, fuel_per_nm_kg, empty_kg, promoted, fingerprint, score}``.
10. **Sabit aksiyon tablosu yön vermez** — w12 döngüsü eski ``evolve_generation``
    aksiyon/morf/gradyan/keşif mekanizmasını KULLANMAZ; raporda ``actions_info``
    ve ``actions_coverage`` yalnız bilgi olarak durur.
11. **Aile nişleri** — rapor/state ``niches: {"conventional": {champion, archive,
    generations}}``; D3'te yalnız ``layout="conventional"`` kabul edilir (başka
    layout açık ``ValueError``; genişletme noktası hazır).
12. **AeroSandbox yönlendirmesi (W12.8)** — çekirdek adaylara ek olarak şampiyon
    çevresinde ``guided_pool`` (48) gövde önerilir; önceki nesillerin ön eleme
    uçuşlarından öğrenilen güvenlik modeli (``_safety_model``) yeterli bulduğu
    gövdelerden tahmini yakıtı en düşük 12'si ``source="guided"`` ile eklenir.
    Tahmin yalnız uçurulacak adayı seçer; karar her zaman JSBSim uçuşudur.
13. **Başlangıç uçağı çapası (W12.8)** — onayda terfi kararı çıkan aday aynı 250
    senaryoda başlangıç uçağı + varsayılan otopilota karşı da güvenlik vetosu
    almamalıdır (``confirmation["anchor"]``); alırsa ``held``.
14. **Gövdeye özel uçuş yasası (W12.12)** — yakıtı en düşük iki finalist, onaydan
    önce kendi tırmanış/iniş ayarını arar (``landing_evolution``); ayar görülmemiş
    100 uçuşta güvenli çıkarsa kabul edilir. Terfi eden, gövde + otopilot çiftidir.

Uçuş bütçesi (nesil başına; varsayılan ``count=20``)
-----------------------------------------------------
``base`` 5×20 = 100 (şampiyon 20 + 4 finalist 4×20) + **``fair_incumbent``**
``n_finalist × count`` = 4×20 = 80 (adil taban: şampiyon gövde + aday AP) +
``attribution`` 1×20 = 20 (yalnız ``airframe_only``) + ``prescreen`` ``n_ok × 12``
(sentez-ok aday sayısı ≤ 22 → ≤ 264; W12.3: 4 → 12 senaryo) + ``confirm``
0 / 500 / 1000 (250 → 500 çift; terfi kararında + 250 çapa). Nesil başına en
fazla 464 (onaysız) ya da 1714 (500 çift + çapa) planlı uçuş; gerçek uçuş =
planlanan. ``flight_budget_breakdown``
beş kalemi taşır (``base, fair_incumbent, attribution, prescreen, confirm``);
eski state'lerde eksik alanlar (``prescreen`` / ``fair_incumbent``) 0 okunur.

Tohum ofseti (D3.1; D3.2 ön eleme ayrık bandı)
----------------------------------------------
``offset = base_seed mod 43`` (43 → 0: tüm eski tohumlar birebir korunur;
47 → 4): ``synth_seed_for(g, i, base_seed) = 1000 + g + 10·offset``;
``eval_seed_for(g, base_seed) = 1500 + g + 5·offset``;
**``prescreen_seed_for(g, base_seed) = 1800 + g + 3·offset``** (D3.2: ön eleme
değerlendirme havuzundan ayrı; 43 → 1800+g, 47 → 1812+g, en büyük 1992);
``confirm_seed_for(g, base_seed) = 5000 + 15·g + 2·offset`` (+7 ikinci 250).
Bantlar ayrık: sentez 1000–1486 · değerlendirme 1500–1776 · ön eleme 1800–1992
· onay 5000–5999. Onay tohum bandı üst sınırı 5999 →
``max_generations_for_seed(base_seed)`` (ofset 0: 67; ofset 4: 66).

Uygunluk (fitness) sabitleri (küçük iyi; D3.1 farklılaştırma)
-------------------------------------------------------------
(i) **Uçan finalist**: güvenlik geçti + yakıt deltası var → ``fuel_rel_delta``
(ör. −0.05 = şampiyondan %5 iyi); güvenlik geçti ama yakıt kanıtı yok → ``1.0``;
güvenlik vetosu → ``10.0 + 0.1·len(veto_reasons)``; uçuş hatası → ``50.0``.
(ii) **Finalist olmayan sentez-ok aday** (düz 75 yığılması kalktı):
``60 + 25·(1 − prescreen.full_rate) + 8·(crash_count + hard_landing_count) +
6·obj_norm + 0.001·index`` (``obj_norm`` = o nesil sentez-ok adaylar arasında
``objective_selected`` sıra-normalizasyonu, 0 en iyi … 1 en kötü). (iii) **Sentez
başarısız**: ``100 + 5·obj_norm`` (objective varsa) ya da 100; **ekran reddi**:
``150 + 0.001·index``; **öneri reddi**: ``200 + 0.001·index``. 16 adayın tamamı
için değer hesaplanır; CMA-ES güncellemesi kendi 8 örneğinin değerleriyle yapılır.

Determinizm, durum ve resume
----------------------------
* Tüm rastgelelik ``derive_seed(base_seed, generation, purpose)`` (sha256) ile
  türetilen tohumlardan gelir; aday kimlikleri indekslidir (``g000-c00``) ve
  süreç havuzu sırası sonucu etkilemez (sonuçlar aday sırasıyla toplanır).
  İki taze koşu aynı raporu verir — **süre alanları (``*_s``) ve ``resumed``
  bayrağı hariç**.
* ``<root>/w12_state.json`` (atomik: ``run_guard.write_json_or_raise``; her nesil
  sonunda + hata sonrası): ``schema="w12_state/1"``, ``strategy="w12"``,
  ``score_version="w12-v2"``, ``params`` (n_generations, count, base_seed,
  max_minutes, layout, cruise_speedup, guided_pool), ``next_generation``, ``cma`` (mean,
  sigma, C, pc, ps, generation), ``archive``, ``champion``, ``champion_history``,
  ``generations``, ``errors``, ``flights_total``, ``flight_budget`` (+ kırılım),
  ``seen_aircraft_fps``, ``distinct_airframes_flown``, güvenlik sayaçları,
  ``stopped_reason``, ``elapsed_s``, ``niches``.
* ``<root>/w12_report.json`` her nesilde güncellenir (KAPI 3 sayaçları üst
  düzeyde: ``strategy``, ``score_version``, ``completed``, ``errors``,
  ``safety_pass_rate``, ``distinct_airframes_flown``, ``flights_total``,
  ``flight_budget``, ``elapsed_s``, ``stopped_reason``, ``generations``, ...).
* ``<root>/w12_events.jsonl``: ``gen_started``, ``candidate_screened``,
  ``candidates_synthesized``, ``candidates_prescreened``, ``finalists_flown``,
  ``guided_sampled``, ``confirm_started``, ``confirm_done``, ``confirm_anchor``,
  ``promotion``/``held``, ``gen_completed``, ``stopped`` — her kayıtta ``score_version`` +
  ``strategy="w12"``.
* ``resume=True``: state yoksa/bozuksa açık hata; state parametreleri çağrı
  argümanlarına üstündür; terminal durumda (``completed`` / ``base_failed``)
  yeni iş yapmaz raporu döner; ``time_budget`` taze bütçeyle sürer. Kesinti +
  resume kesintisiz koşuyla aynı şampiyonu/raporu verir (süre alanları hariç).
* ``--max-minutes``: nesil sınırında süre bütçesi → ``stopped_reason="time_budget"``
  (<= 0 sınırsız). Sayaç bu çağrının başlangıcından itibaren işler (legacy
  ``run_generations`` ile aynı yumuşak bütçe davranışı).

Kod sahipliği: A4 (``orchestrator/*``). ``runner_jsbsim``/``px4_twin``/``airframe``
modülleri yalnız import edilir, değiştirilmez.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import inspect
import json
import math
import os
import random
import statistics
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from orchestrator.run_guard import SynthesisCache, run_lock, write_json_or_raise
from orchestrator.selection import (
    DECISION_HELD,
    DECISION_NEED_MORE,
    DECISION_PROMOTED,
    SCORE_VERSION,
    evaluate_promotion,
    evaluate_safety,
    second_highest,
)
from orchestrator.selection_w12 import MAX_TD_SPEED_ERROR_KT
from orchestrator.selection_w12 import row_fuel_per_nm as _row_fuel_per_nm
from orchestrator.state import append_event
from orchestrator.w12_cma import CMA_DIM, CMA_SIGMA0, W12CmaEs
from orchestrator.workers import resolve_workers

__all__ = [
    "ARCHIVE_CANDIDATES",
    "ARCHIVE_MAX",
    "CANDIDATES_PER_GENERATION",
    "CMA_CANDIDATES",
    "CONFIRM_SEED_OFFSET_STRIDE",
    "DEFAULT_BASE_SEED",
    "DEFAULT_COUNT",
    "DEFAULT_MAX_MINUTES",
    "DEFAULT_N_GENERATIONS",
    "DIVERSITY_CANDIDATES",
    "DIVERSITY_MAX_TRIES",
    "DIVERSITY_MIN_DISTANCE",
    "ELITE_MUTATION_SIGMA",
    "EVAL_SEED_OFFSET_STRIDE",
    "FINALISTS",
    "GUIDED_CANDIDATES",
    "GUIDED_POOL",
    "JITTER_SIGMA",
    "MAX_STEP",
    "PRESCREEN_POOL_SIZE",
    "PRESCREEN_SCENARIOS",
    "PRESCREEN_SCENARIO_INDICES",
    "PRESCREEN_SEED_OFFSET_STRIDE",
    "PRESCREEN_TASK_TIMEOUT_S",
    "STOP_BASE_FAILED",
    "STOP_COMPLETED",
    "STOP_TIME_BUDGET",
    "SYNTH_SEED_OFFSET_STRIDE",
    "W12_CONFIRM_PAIRS",
    "W12_CONFIRM_SEED_BASE",
    "W12_CONFIRM_SEED_MAX",
    "W12_CONFIRM_SEED_SECOND_OFFSET",
    "W12_CONFIRM_SEED_STRIDE",
    "W12_EVAL_SEED_BASE",
    "W12_EVENTS_FILENAME",
    "W12_GENE_BOUNDS",
    "W12_GENE_KEYS",
    "W12_LAYOUT",
    "W12_MAX_GENERATIONS",
    "W12_PRESCREEN_SEED_BASE",
    "W12_PRESCREEN_SEED_MAX",
    "W12_REPORT_FILENAME",
    "W12_SEED_OFFSET_MOD",
    "W12_STATE_FILENAME",
    "W12_STATE_SCHEMA_VERSION",
    "W12_STRATEGY",
    "W12_SYNTH_SEED_BASE",
    "W12_SYNTH_SEED_MAX",
    "W12_SYNTH_SEED_MIN",
    "W12_SYNTH_WORKERS_ENV",
    "W12_SYNTH_WORKERS_MAX",
    "aircraft_fingerprint",
    "confirm_seed_for",
    "decode_x",
    "derive_seed",
    "encode_genes",
    "eval_seed_for",
    "genes_from_definition",
    "max_generations_for_seed",
    "prescreen_seed_for",
    "resolve_synth_workers",
    "run_w12_generations",
    "seed_offset_for",
    "summarize_rows",
    "synth_seed_for",
]

# ------------------------------------------------------------------ kimlikler

W12_STRATEGY: str = "w12"
W12_STATE_FILENAME: str = "w12_state.json"
W12_REPORT_FILENAME: str = "w12_report.json"
W12_EVENTS_FILENAME: str = "w12_events.jsonl"
W12_STATE_SCHEMA: str = "w12_state/1"
W12_REPORT_SCHEMA: str = "w12_report/1"
W12_STATE_SCHEMA_VERSION: int = 1
W12_LAYOUT: str = "conventional"
#: D3'te üretilen/uçan tek aile nişi; diğer aileler açık hata (kapsam dışı).

DEFAULT_N_GENERATIONS: int = 2
DEFAULT_COUNT: int = 20
#: Değerlendirme havuzu varsayılanı: 4 finalist + şampiyon aynı 20 senaryoda (5×20 = 100 uçuş).
DEFAULT_BASE_SEED: int = 43
DEFAULT_MAX_MINUTES: float = 30.0

STOP_COMPLETED: str = "completed"
STOP_TIME_BUDGET: str = "time_budget"
STOP_BASE_FAILED: str = "base_failed"
#: Durma nedenleri: plan tamamlandı; süre bütçesi (resume sürer); gen 0 şampiyon
#: taban uçuşu başarısız (terminal).

# ------------------------------------------------------------ aday akışı sabitleri

GUIDED_CANDIDATES: int = 12
GUIDED_POOL: int = 48
GUIDED_SIGMA: float = 0.20
GUIDED_REFINE_SIGMA: float = 0.08
GUIDED_MIN_DISTANCE: float = 0.10
GUIDED_WORKERS_MAX: int = 8
GUIDED_SAFE_MIN_HISTORY: int = 16
GUIDED_SAFE_RATE: float = 0.95
GUIDED_SAFE_RIDGE: float = 0.3
#: W12.8 AeroSandbox yönlendirmesi: şampiyon çevresinde ``GUIDED_POOL`` gövde
#: önerilir, tahmini seyir yakıtı en düşük ``GUIDED_CANDIDATES`` aday nesle
#: katılır. Tahmin yalnız kimin uçurulacağını seçer; terfi kararı JSBSim'indir.
#: AeroSandbox seyri bilir, inişi bilmez: düşük sürtünmeli küçük kanat pistte
#: süzülür. Bu yüzden önceki nesillerin ön eleme uçuşlarından doğrusal bir tam
#: başarı tahmini öğrenilir (``_safety_model``); ``GUIDED_SAFE_RATE`` altı
#: gövdeler ancak yeterli güvenli aday yoksa seçilir. Geçmiş
#: ``GUIDED_SAFE_MIN_HISTORY`` adaydan azsa tarama dar tutulur.
CMA_CANDIDATES: int = 4
ARCHIVE_CANDIDATES: int = 5
DIVERSITY_CANDIDATES: int = 1
CANDIDATES_PER_GENERATION: int = CMA_CANDIDATES + ARCHIVE_CANDIDATES + DIVERSITY_CANDIDATES
#: Çekirdek aday sayısı; yönlendirilmiş adaylar eklenir (toplam 22). W12.12:
#: 8/4/4 + 6 → 4/5/1 + 12. W12.11 koşularında CMA ve çeşitlilik 540 adayla tek
#: terfi verdi; bütçe terfi üreten yönlendirme ve arşive kaydı.
FINALISTS: int = 4
ARCHIVE_MAX: int = 24
ELITE_MUTATION_SIGMA: float = 0.08
DIVERSITY_MIN_DISTANCE: float = 0.75
DIVERSITY_MAX_TRIES: int = 60
JITTER_SIGMA: float = 0.03
MAX_STEP: float = 0.10
#: ``propose_airframe`` nesil başına adım sınırı (b/S ±%10; plan §5 D2 A3-5).

SOURCE_CMA: str = "cma"
SOURCE_ARCHIVE: str = "archive"
SOURCE_DIVERSITY: str = "diversity"
SOURCE_GUIDED: str = "guided"

STAGE_FLOWN: str = "flown"
STAGE_FLIGHT_ERROR: str = "flight_error"
STAGE_NOT_FINALIST: str = "not_in_top4"
STAGE_SYNTH_FAILED: str = "synth_failed"
STAGE_SCREEN_FAILED: str = "screen_failed"
STAGE_PROPOSE_FAILED: str = "propose_failed"
STAGE_DUPLICATE: str = "duplicate_fingerprint"

# ------------------------------------------------------------- tohum bantları

W12_SEED_OFFSET_MOD: int = 43
#: Tohum ofseti modu (D3.1): ``seed_offset = base_seed % 43``. Varsayılan 43 →
#: ofset 0 (tüm eski pinler birebir korunur); yeni evrim tohumları (ör. 47 →
#: ofset 4) sentez/değerlendirme/onay havuz bantlarını kaydırır.

SYNTH_SEED_OFFSET_STRIDE: int = 10
EVAL_SEED_OFFSET_STRIDE: int = 5
PRESCREEN_SEED_OFFSET_STRIDE: int = 3
CONFIRM_SEED_OFFSET_STRIDE: int = 2
#: Ofset başına tohum kayması: sentez +10, değerlendirme +5, ön eleme +3,
#: onay +2 (D3.1; ön eleme D3.2'de ayrı banda alındı).

W12_SYNTH_SEED_BASE: int = 1000
W12_SYNTH_SEED_MIN: int = 1000
#: ORTAK sentez tohumu: ``1000 + g + 10·ofset`` (nesil içinde TÜM adaylar aynı
#: ayar havuzu; A2 havuzu = ``1000 + (seed mod 1000)``). 43 için ``1000 + g``;
#: ör. 47 (ofset 4) → 1040 + g → havuz 1040–1044. Üst sınır ``W12_SYNTH_SEED_MAX``
#: aşağıda (W12_MAX_GENERATIONS ve ofset moduna göre) hesaplanır (= 1486).

PRESCREEN_POOL_SIZE: int = 20
PRESCREEN_SCENARIO_INDICES: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 17)
PRESCREEN_SCENARIOS: int = len(PRESCREEN_SCENARIO_INDICES)
#: Uçuş ön elemesi (W12.3 iniş uyumlu seçim): her sentez-ok aday için AYRI
#: tohum havuzundan (``prescreen_seed = 1800 + g + 3·ofset``) **20'lik** havuz
#: ``gen_mission_scenarios(PRESCREEN_POOL_SIZE, prescreen_seed)`` üretilip sabit
#: ``PRESCREEN_SCENARIO_INDICES`` ile **12 senaryo** seçilir: grid 0–9 (sakin/ağır,
#: arızasız/engine/flap_gear/cg_shift/sensor_noise) + MC 12,17 (güçlü rüzgâr/
#: shear/CG vb.; sınıf düzeni tüm tohumlarda sabit). Tam görev slim uçuşu;
#: finalist sırası bu kanıta dayanır (``prescreen`` kırılımı ``n_ok × 12`` uçuş).
#: D3.2 sızıntı düzeltmesi: değerlendirme havuzunun (``eval_seed``) ilk 4'ü
#: KULLANILMAZ; ``count`` ile ön eleme senaryo sayısı ilişkisi yoktur (hep 12).
#: Gerekçe (KAPI 3 seed 47 d32): 4 senaryoluk ön eleme 15/16 adaya 4/4 verip
#: güvenli/güvensiz adayı ayırt edemiyordu; 12 senaryoluk havuz gen2'de ilk 4
#: finalistin 4'ünü de güvenli adaylardan seçti (eskiden 0/4).

PRESCREEN_TASK_TIMEOUT_S: float = 180.0
#: Ön eleme havuzunda tek ``(aday, senaryo)`` görevi için bekleme sınırı (sn);
#: aşan görev satır üretmez (full sayılmaz), havuz kilitlenmez.

W12_SYNTH_WORKERS_ENV: str = "W12_SYNTH_WORKERS"
W12_SYNTH_WORKERS_MAX: int = 8
#: Sentez süreç havuzu üst sınırı (RAM güvenliği; ~0,4–0,6 GB/işçi).

W12_EVAL_SEED_BASE: int = 1500
#: Değerlendirme tohumu ``1500 + g + 5·ofset`` (değerlendirme bandı 1500–1776).
#: 43 → 1500 + g; 47 → 1520 + g; en büyük (g=66, ofset 42) 1776 ≤ 1799.

W12_PRESCREEN_SEED_BASE: int = 1800
#: Ön eleme havuzu tohumu ``1800 + g + 3·ofset`` (D3.2; ön eleme bandı
#: 1800–1992, değerlendirme 1500–1776 ve onay 5000+ ile çakışmaz). 43 →
#: 1800 + g; 47 (ofset 4) → 1812 + g; en büyük (g=66, ofset 42) 1992 ≤ 1999.

W12_CONFIRM_SEED_BASE: int = 5000
W12_CONFIRM_SEED_STRIDE: int = 15
W12_CONFIRM_SEED_SECOND_OFFSET: int = 7
W12_CONFIRM_SEED_MAX: int = 5999
W12_CONFIRM_PAIRS: int = 250
#: Onay havuzu: ``5000 + 15·g + 2·ofset`` (+7 ikinci 250 çift); 43 → 5000+15g,
#: 47 → 5008+15g (ikinci 5015+15g); 250 çift = 500 uçuş.

W12_MAX_GENERATIONS: int = (
    (W12_CONFIRM_SEED_MAX - W12_CONFIRM_SEED_BASE - W12_CONFIRM_SEED_SECOND_OFFSET)
    // W12_CONFIRM_SEED_STRIDE
    + 1
)
#: Onay tohum bandı 5000–5999 içinde kalabilecek en fazla nesil sayısı (67;
#: ofset 0 için). Ofsetli tohumlarda üst sınır ``max_generations_for_seed``.

W12_SYNTH_SEED_MAX: int = (
    W12_SYNTH_SEED_BASE
    + (W12_MAX_GENERATIONS - 1)
    + (W12_SEED_OFFSET_MOD - 1) * SYNTH_SEED_OFFSET_STRIDE
)
#: Sentez tohumu üst sınırı: 1000 + 66 + 42·10 = 1486 (A2 havuzu da 1000–1486;
#: değerlendirme tohumları 1500+ ile çakışmaz).

W12_PRESCREEN_SEED_MAX: int = (
    W12_PRESCREEN_SEED_BASE
    + (W12_MAX_GENERATIONS - 1)
    + (W12_SEED_OFFSET_MOD - 1) * PRESCREEN_SEED_OFFSET_STRIDE
)
#: Ön eleme tohumu üst sınırı: 1800 + 66 + 42·3 = 1992 (değerlendirme 1500–1776,
#: sentez 1000–1486 ve onay 5000–5999 ile çakışmaz; hepsi ayrık).

LANDING_SELECT_SEED_BASE: int = 2200
LANDING_VERIFY_SEED_BASE: int = 3200
LANDING_SEED_OFFSET_STRIDE: int = 10
#: W12.12: nesil başına kendi uçuş yasası aranan gövde sayısı ve aramaya
#: girmek için ortak yasayla gereken en az tam başarı oranı.
LAW_TARGETS: int = 2
LAW_MIN_FULL_RATE: float = 0.7
LAW_CHAMPION: str = "sampiyon"
#: İniş yasası evrimi tohumları (W12.9): seçim 2200–2686, doğrulama 3200–3686;
#: sentez, değerlendirme, ön eleme ve onay bantlarıyla çakışmaz.

# --------------------------------------------------------------- genom kutusu

W12_GENE_KEYS: tuple[str, ...] = (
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
#: A3 ``codesign.GENE_KEYS`` ile aynı 11 gen (sıra sabit).

W12_GENE_BOUNDS: dict[str, tuple[float, float]] = {
    "wingspan_m": (9.0, 16.0),
    "wing_area_m2": (20.0, 36.0),
    "sweep_deg": (28.0, 44.0),
    "taper": (0.40, 0.95),
    "tip_twist_deg": (-4.0, 1.5),
    "camber": (0.0, 0.04),
    "thickness": (0.09, 0.15),
    "tail_volume_ratio": (0.45, 0.95),
    "cg_fraction": (0.29, 0.37),
    "control_surface_scale": (0.80, 1.30),
    "engine_thrust_n": (45_000.0, 90_000.0),
}
#: Normalize [0, 1] genom kutusunun fiziksel sınırları. Gerekçe: taban tanım
#: (b 9,96 m · S 27,87 m² · sweep 40° · tv 0,72 · cg 0,31 · cs 1,0) kutunun içinde
#: kalır; b/S için geniş üst aralık büyük kanat yönünü (yakıt avantajı) tarar,
#: alt sınırlar konvansiyonel aileyi ve iniş hızı kısıtını korur; sweep 28–44°
#: (0'a yakın örnekleme yok: 40° taban, düşük süpürme için geniş alt yön);
#: taper/twist/camber/thickness MorphGenes güvenli bantlarını kapsar; cg
#: 0,29–0,37 statik marj penceresi; cs 0,80–1,30 kumanda yetkisi bandı; motor
#: itkisi 45–90 kN (alt sınır tek motorla kalkış ölçümünden, W12.9); kanat alanı
#: alt sınırı 22 → 20 m² (W12.12: iki şampiyon da 22'ye dayanmıştı).
#: ``propose_airframe`` ayrıca her geni adım bandına (b/S ±%10) ve kendi sabit
#: sınırlarına kırpar; kutu yalnız arama uzayını tanımlar.

W12_DEFAULT_MORPH_GENES: dict[str, float] = {
    "camber": 0.0,
    "thickness": 0.12,
    "taper": 1.0,
    "tip_twist_deg": 0.0,
}
#: MorphGenes varsayılanları (tanımda ``morph_genes`` yoksa okunan yedek).

# ------------------------------------------------------------ uygunluk sabitleri

W12_FITNESS_NO_FUEL: float = 1.0
W12_FITNESS_VETO_BASE: float = 10.0
W12_FITNESS_VETO_PER_CODE: float = 0.1
W12_FITNESS_FLIGHT_ERROR: float = 50.0
#: (i) Uçan finalistler: güvenli + yakıt → ``fuel_rel_delta`` (≈ −0.05 … +0.05);
#: güvenli ama yakıt kanıtı yok → 1.0; güvenlik vetosu → 10.0 + 0.1·kod; uçuş
#: hatası → 50.0.

W12_FITNESS_NOT_FINALIST: float = 60.0
W12_FITNESS_NOT_FINALIST_FULL_PENALTY: float = 25.0
W12_FITNESS_NOT_FINALIST_CRASH_PENALTY: float = 8.0
W12_FITNESS_NOT_FINALIST_OBJ_PENALTY: float = 6.0
#: (ii) Finalist olmayan sentez-ok adaylar (D3.1 farklılaştırma — düz 75 yığılması
#: kalktı): ``60 + 25·(1 − prescreen.full_rate) + 8·(crash+hard_landing) +
#: 6·obj_norm + 0.001·index``; ``obj_norm`` = adayın ``objective_selected``
#: değerinin o nesil sentez-ok adaylar arasındaki [0,1] sıra-normalizasyonu
#: (0 en iyi, 1 en kötü). En iyi ≈ 60 (12/12 full, 0 kaza, düşük objective), kötü
#: ≈ 99+ (3/4, kazalı, yüksek objective); indeks tie-break'i tekil değer verir.

W12_FITNESS_SYNTH_FAILED: float = 100.0
W12_FITNESS_SYNTH_FAILED_OBJ_PENALTY: float = 5.0
#: (iii) Sentez başarısız: ``100 + 5·obj_norm`` (objective varsa) ya da 100.

W12_FITNESS_SCREEN_FAILED: float = 150.0
W12_FITNESS_PROPOSE_FAILED: float = 200.0
W12_FITNESS_INDEX_TIEBREAK: float = 0.001
#: Ekran reddi: ``150 + 0.001·index``; öneri reddi: ``200 + 0.001·index``.

ACTIONS_INFO: str = "w12: sabit aksiyon tablosu yön vermez (yalnız bilgi)"


# ------------------------------------------------------------------ yardımcılar


def _finite(value: Any) -> float | None:
    """Sonlu sayıyı float döndürür; bool/NaN/sonsuz/sayı dışı → None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _nonneg(value: Any) -> float | None:
    """Sonlu ve ≥ 0 sayı → float; değilse None."""
    number = _finite(value)
    if number is None or number < 0.0:
        return None
    return number


def derive_seed(base_seed: int, generation: int, purpose: str) -> int:
    """``base_seed``'ten deterministik türetilmiş tohum (süreç bağımsız sha256).

    Python ``hash()`` süreç başına tuzlandığı için kullanılmaz; sha256 çıktısının
    ilk 8 baytı 2³¹−1 modunda tohuma çevrilir.
    """
    payload = f"w12:{int(base_seed)}:{int(generation)}:{purpose}".encode()
    digest = hashlib.sha256(payload).digest()
    return int.from_bytes(digest[:8], "big") % (2**31 - 1)


def _validate_base_seed(base_seed: Any) -> int:
    """``base_seed`` negatif olmayan tamsayı mı? Değilse ``ValueError``."""
    if isinstance(base_seed, bool) or not isinstance(base_seed, int) or base_seed < 0:
        raise ValueError(f"base_seed negatif olmayan tamsayı olmalı: {base_seed!r}")
    return int(base_seed)


def seed_offset_for(base_seed: int = DEFAULT_BASE_SEED) -> int:
    """Tohum bandı kayma ofseti: ``base_seed % 43`` (43 → 0; 47 → 4; 42 → 42).

    Varsayılan 43 ofset 0'dır (tüm eski tohum pinleri birebir korunur); yeni
    evrim tohumu (ör. 47) sentez/değerlendirme/onay havuzlarını kaydırır.
    """
    return _validate_base_seed(base_seed) % W12_SEED_OFFSET_MOD


def eval_seed_for(generation: int, base_seed: int = DEFAULT_BASE_SEED) -> int:
    """Değerlendirme havuzu tohumu: ``1500 + g + 5·ofset`` (1500–1776 bandı)."""
    offset = seed_offset_for(base_seed)
    return int(W12_EVAL_SEED_BASE + int(generation) + offset * EVAL_SEED_OFFSET_STRIDE)


def prescreen_seed_for(generation: int, base_seed: int = DEFAULT_BASE_SEED) -> int:
    """Ön eleme havuzu tohumu: ``1800 + g + 3·ofset`` (ayrı havuz; 1800–1992).

    D3.2 sızıntı düzeltmesi: ön eleme senaryoları değerlendirme havuzundan
    (``eval_seed_for``) DEĞİL, ayrı tohum bandından çekilir. ``base_seed=43``
    (ofset 0) → ``1800 + g``; ör. 47 (ofset 4) → ``1812 + g``; en büyük
    (g=66, ofset 42) 1992 ≤ 1999. Sentez 1000–1486, değerlendirme 1500–1776
    ve onay 5000–5999 bantlarından ayrıktır.

    Raises:
        ValueError: Tohum 1800–1992 bandı dışına çıkarsa ya da ``base_seed``
            geçersizse.
    """
    offset = seed_offset_for(base_seed)
    seed = int(
        W12_PRESCREEN_SEED_BASE
        + int(generation)
        + offset * PRESCREEN_SEED_OFFSET_STRIDE
    )
    if not W12_PRESCREEN_SEED_BASE <= seed <= W12_PRESCREEN_SEED_MAX:
        raise ValueError(
            f"ön eleme tohumu {seed} {W12_PRESCREEN_SEED_BASE}–{W12_PRESCREEN_SEED_MAX} "
            f"bandı dışında (nesil {generation}, base_seed {base_seed})"
        )
    return seed


def confirm_seed_for(generation: int, base_seed: int = DEFAULT_BASE_SEED) -> int:
    """Onay havuzu 1. tohumu: ``5000 + 15·g + 2·ofset`` (5000–5999 bandı; +7 ikinci)."""
    offset = seed_offset_for(base_seed)
    seed = int(
        W12_CONFIRM_SEED_BASE
        + int(generation) * W12_CONFIRM_SEED_STRIDE
        + offset * CONFIRM_SEED_OFFSET_STRIDE
    )
    if seed + W12_CONFIRM_SEED_SECOND_OFFSET > W12_CONFIRM_SEED_MAX:
        raise ValueError(
            f"onay tohumu bandı (5000–5999) aşıldı: gen {generation} → {seed} "
            f"(base_seed {base_seed}, ofset {offset}; en fazla "
            f"{max_generations_for_seed(base_seed)} nesil)"
        )
    return seed


def confirm_seed2_for(generation: int, base_seed: int = DEFAULT_BASE_SEED) -> int:
    """Onay havuzu 2. tohumu: ``confirm_seed_for(g, base_seed) + 7``."""
    return confirm_seed_for(generation, base_seed) + W12_CONFIRM_SEED_SECOND_OFFSET


def max_generations_for_seed(base_seed: int = DEFAULT_BASE_SEED) -> int:
    """Bu ``base_seed`` ofsetiyle onay tohum bandının izin verdiği en fazla nesil.

    ``W12_MAX_GENERATIONS`` (67, ofset 0) üst sınırdır; ofsetli tohumlarda
    ``5000 + 15·(n−1) + 2·ofset + 7 ≤ 5999`` koşuluna göre daralır (ör. 47 →
    ofset 4 → 66; 42 → ofset 42 → 61).
    """
    offset = seed_offset_for(base_seed)
    usable = (
        W12_CONFIRM_SEED_MAX
        - W12_CONFIRM_SEED_BASE
        - W12_CONFIRM_SEED_SECOND_OFFSET
        - offset * CONFIRM_SEED_OFFSET_STRIDE
    )
    return int(min(W12_MAX_GENERATIONS, usable // W12_CONFIRM_SEED_STRIDE + 1))


def synth_seed_for(
    generation: int, index: int = 0, base_seed: int = DEFAULT_BASE_SEED
) -> int:
    """Ortak sentez tohumu: ``1000 + g + 10·ofset`` (aday indeksinden BAĞIMSIZ).

    Tüm adaylar aynı ayar havuzuyla sentezlenir (A2 havuz tohumu
    ``1000 + (seed mod 1000)``) → ``objective.selected`` değerleri nesil içinde
    kıyaslanabilir (KAPI 3 düzeltmesi). ``base_seed=43`` (ofset 0) → ``1000 + g``;
    ör. 47 (ofset 4) → 1040 + g (havuz 1040–1044). ``index`` eski çağrı imzasıyla
    uyum için korunmuştur, sonucu değiştirmez.

    Raises:
        ValueError: Tohum 1000–1486 bandı dışına çıkarsa ya da ``base_seed``
            geçersizse.
    """
    del index
    offset = seed_offset_for(base_seed)
    seed = int(
        W12_SYNTH_SEED_BASE + int(generation) + offset * SYNTH_SEED_OFFSET_STRIDE
    )
    if not W12_SYNTH_SEED_MIN <= seed <= W12_SYNTH_SEED_MAX:
        raise ValueError(
            f"sentez tohumu {seed} {W12_SYNTH_SEED_MIN}–{W12_SYNTH_SEED_MAX} bandı "
            f"dışında (nesil {generation}, base_seed {base_seed})"
        )
    return seed


def encode_genes(genes: Mapping[str, Any]) -> list[float]:
    """Fiziksel gen sözlüğünü ``[0, 1]^11`` normalize vektöre çevirir (kırpar).

    Raises:
        ValueError: Zorunlu gen eksik/sayısal değilse.
    """
    vector: list[float] = []
    for key in W12_GENE_KEYS:
        number = _finite(genes.get(key))
        if number is None:
            raise ValueError(f"gen {key!r} sonlu sayısal olmalı: {genes.get(key)!r}")
        low, high = W12_GENE_BOUNDS[key]
        vector.append(min(1.0, max(0.0, (number - low) / (high - low))))
    return vector


def decode_x(x: Sequence[float]) -> dict[str, float]:
    """``[0, 1]^11`` normalize vektörü fiziksel gen hedeflerine çevirir (kırpar)."""
    values = list(x)
    if len(values) != len(W12_GENE_KEYS):
        raise ValueError(
            f"genom vektörü {len(W12_GENE_KEYS)} elemanlı olmalı (mevcut: {len(values)})"
        )
    genes: dict[str, float] = {}
    for key, raw in zip(W12_GENE_KEYS, values, strict=True):
        low, high = W12_GENE_BOUNDS[key]
        clipped = min(1.0, max(0.0, float(raw)))
        genes[key] = float(low + clipped * (high - low))
    return genes


def genes_from_definition(aircraft_def: Mapping[str, Any]) -> dict[str, float]:
    """Bir ``aircraft_def`` sözlüğünden 11 genin fiziksel değerlerini okur.

    ``geometry.*`` (b, S, sweep, tv, cg, cs) + ``morph_genes.*`` (taper, twist,
    camber, thickness; yoksa ``MorphGenes`` varsayılanları). Eksik/geçersiz
    sayısal alanlar güvenli varsayılana düşer (rapor/arşiv içindir; uçuşu
    değiştirmez).
    """
    geometry = (
        aircraft_def.get("geometry")
        if isinstance(aircraft_def.get("geometry"), Mapping)
        else {}
    )
    morph = (
        aircraft_def.get("morph_genes")
        if isinstance(aircraft_def.get("morph_genes"), Mapping)
        else {}
    )
    balance = (
        aircraft_def.get("mass_balance")
        if isinstance(aircraft_def.get("mass_balance"), Mapping)
        else {}
    )
    engine = (
        aircraft_def.get("engine")
        if isinstance(aircraft_def.get("engine"), Mapping)
        else {}
    )
    defaults = W12_DEFAULT_MORPH_GENES

    def pick(source: Mapping[str, Any], key: str, fallback: float) -> float:
        number = _finite(source.get(key))
        return fallback if number is None else number

    cg_raw = geometry.get("cg_fraction")
    if _finite(cg_raw) is None:
        cg_raw = balance.get("cg_fraction")
    return {
        "wingspan_m": pick(geometry, "wingspan_m", 9.96),
        "wing_area_m2": pick(geometry, "wing_area_m2", 27.87),
        "sweep_deg": pick(geometry, "sweep_deg", 0.0),
        "taper": pick(morph, "taper", defaults["taper"]),
        "tip_twist_deg": pick(morph, "tip_twist_deg", defaults["tip_twist_deg"]),
        "camber": pick(morph, "camber", defaults["camber"]),
        "thickness": pick(morph, "thickness", defaults["thickness"]),
        "tail_volume_ratio": pick(geometry, "tail_volume_ratio", 0.0),
        "cg_fraction": 0.31 if _finite(cg_raw) is None else float(cg_raw),
        "control_surface_scale": pick(geometry, "control_surface_scale", 1.0),
        "engine_thrust_n": pick(engine, "max_thrust_n", 76_000.0),
    }


def aircraft_fingerprint(aircraft_def: Mapping[str, Any]) -> str:
    """Gövde tanımının kanonik sha256 parmak izi (``aircraft_id``/``generation`` hariç).

    ``multigen._aircraft_fingerprint`` ile aynı tanım: iki aday aynı fiziksel
    gövdeyse (yalnız kimlik/nesil alanları farklıysa) parmak izi aynıdır.
    """
    stripped = {
        str(key): value
        for key, value in aircraft_def.items()
        if str(key) not in ("aircraft_id", "generation")
    }
    try:
        blob = json.dumps(
            stripped, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str
        )
    except (TypeError, ValueError):
        blob = json.dumps(stripped, ensure_ascii=True, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _definition_empty_kg(aircraft_def: Mapping[str, Any]) -> float | None:
    """``aircraft_def["mass"]["empty_kg"]`` (pozitif sonlu) ya da None."""
    mass = aircraft_def.get("mass")
    if not isinstance(mass, Mapping):
        return None
    value = _finite(mass.get("empty_kg"))
    if value is None or value <= 0.0:
        return None
    return value


def _promotion_meta(aircraft_def: Mapping[str, Any]) -> dict[str, Any]:
    """``evaluate_promotion`` için meta: boş kütle + skor sürümü."""
    meta: dict[str, Any] = {"score_version": SCORE_VERSION}
    empty_kg = _definition_empty_kg(aircraft_def)
    if empty_kg is not None:
        meta["empty_kg"] = float(empty_kg)
    return meta


def _read_flight_rows(run_dir: str | Path) -> list[dict[str, Any]]:
    """Koşum dizinindeki ``flight_summaries.json`` satırlarını okur (yoksa boş)."""
    path = Path(run_dir) / "flight_summaries.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def summarize_rows(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Uçuş özeti satırlarının rapor özeti (attribution/şampiyon/finalist blokları).

    ``infra_failure: True`` satırlar dışarıda kalır. Dönüş: ``n_flights``,
    ``full``, ``partial``, ``failure``, ``full_rate``, ``fuel_per_nm_kg``
    (medyan; ``fuel_per_nm_kg`` yoksa ``fuel_used_kg/distance_nm``),
    ``td_speed_error_abs_median_kt`` (medyan mutlak hata), ``max_g_land_p90``
    (W10 ``second_highest``: 2. en yüksek ``max_g_land``).
    """
    valid = [
        row
        for row in rows
        if isinstance(row, Mapping) and not row.get("infra_failure")
    ]
    full = 0
    partial = 0
    failure = 0
    fuel_values: list[float] = []
    td_values: list[float] = []
    land_values: list[float] = []
    for row in valid:
        outcome = row.get("outcome")
        if outcome == "full_success":
            full += 1
        elif outcome == "partial_success":
            partial += 1
        else:
            failure += 1
        fuel = _row_fuel_per_nm(row)
        if fuel is not None:
            fuel_values.append(float(fuel))
        td = _finite(row.get("td_speed_error_kt"))
        if td is not None:
            td_values.append(abs(td))
        land = _nonneg(row.get("max_g_land"))
        if land is not None:
            land_values.append(float(land))
    total = len(valid)
    land_p90 = second_highest(land_values)
    return {
        "n_flights": int(total),
        "full": int(full),
        "partial": int(partial),
        "failure": int(failure),
        "full_rate": (float(full) / total) if total else 0.0,
        "fuel_per_nm_kg": (
            float(statistics.median(fuel_values)) if fuel_values else None
        ),
        "td_speed_error_abs_median_kt": (
            float(statistics.median(td_values)) if td_values else None
        ),
        "max_g_land_p90": None if land_p90 is None else float(land_p90),
    }


# --------------------------------------------------------- aday genom örnekleme


def _min_distance(vector: np.ndarray, others: Sequence[np.ndarray]) -> float:
    """``vector``'ün diğer genomlara en küçük Öklid mesafesi (boşsa +∞)."""
    if not others:
        return float("inf")
    return float(min(float(np.linalg.norm(vector - other)) for other in others))


def _diversity_samples(
    rng: random.Random,
    count: int,
    existing: Sequence[Sequence[float]],
    *,
    min_distance: float = DIVERSITY_MIN_DISTANCE,
    max_tries: int = DIVERSITY_MAX_TRIES,
) -> list[list[float]]:
    """Tohumlu LHS + en az ``min_distance`` mesafe gözetilen çeşitlilik genomları.

    Önce ``count × dim`` Latin Hypercube tabakası (her boyutta permüte edilmiş
    ızgara + tekdüze kaydırma) üretilir; her satır mevcut genomlara (CMA + elit
    + seçilmiş çeşitlilik) ``min_distance``'tan yakınsa en fazla ``max_tries``
    tohumlu tekdüze deneme yapılır ve en uzak olan seçilir.
    """
    dim = CMA_DIM
    layer = np.zeros((count, dim), dtype=float)
    for axis in range(dim):
        order = list(range(count))
        rng.shuffle(order)
        for row in range(count):
            layer[row, axis] = (order[row] + rng.random()) / float(count)
    pool = [np.asarray(item, dtype=float) for item in existing]
    chosen: list[np.ndarray] = []
    for row in range(count):
        best = layer[row].copy()
        best_distance = _min_distance(best, pool + chosen)
        tries = 0
        while best_distance < min_distance and tries < max_tries:
            trial = np.asarray([rng.random() for _ in range(dim)], dtype=float)
            distance = _min_distance(trial, pool + chosen)
            if distance > best_distance:
                best_distance = distance
                best = trial
            tries += 1
        chosen.append(best)
    return [[float(value) for value in item] for item in chosen]


def _new_cma(mean: Sequence[float]) -> W12CmaEs:
    return W12CmaEs(
        mean, sigma=CMA_SIGMA0, lam=CMA_CANDIDATES, mu=max(1, CMA_CANDIDATES // 2)
    )


def _sample_candidate_genomes(
    cma: W12CmaEs,
    archive: Sequence[Mapping[str, Any]],
    generation: int,
    base_seed: int,
) -> list[dict[str, Any]]:
    """Nesilin çekirdek aday genomlarını üretir: CMA + arşiv/elit + çeşitlilik.

    Deterministik: CMA tohumu ``derive_seed(base_seed, g, "cma")``, elit
    ``"elite"``, çeşitlilik ``"diversity"``. Arşivde yeterli gövde yoksa
    eksik elit adaylar CMA dağılımından doldurulur (``archive_fill="cma"``).
    """
    rng_cma = random.Random(derive_seed(base_seed, generation, "cma"))
    specs: list[dict[str, Any]] = []
    for x in cma.ask(rng_cma):
        specs.append({"index": len(specs), "source": SOURCE_CMA, "x": list(x)})

    rng_elite = random.Random(derive_seed(base_seed, generation, "elite"))
    archive_entries = [
        entry
        for entry in archive
        if isinstance(entry, Mapping)
        and isinstance(entry.get("x"), list)
        and len(entry.get("x") or []) == CMA_DIM
        and all(_finite(value) is not None for value in entry.get("x") or [])
    ]
    elites: list[dict[str, Any]] = []
    for entry in archive_entries[:ARCHIVE_CANDIDATES]:
        base_x = np.asarray([float(value) for value in entry["x"]], dtype=float)
        noise = np.asarray(
            [rng_elite.gauss(0.0, ELITE_MUTATION_SIGMA) for _ in range(CMA_DIM)],
            dtype=float,
        )
        x = [float(value) for value in np.clip(base_x + noise, 0.0, 1.0)]
        elites.append(
            {
                "index": len(specs) + len(elites),
                "source": SOURCE_ARCHIVE,
                "x": x,
                "parent_fingerprint": entry.get("fingerprint"),
                "archive_fill": None,
            }
        )
    while len(elites) < ARCHIVE_CANDIDATES:
        fill = cma.sample(rng_cma, 1)[0]
        elites.append(
            {
                "index": len(specs) + len(elites),
                "source": SOURCE_ARCHIVE,
                "x": list(fill),
                "parent_fingerprint": None,
                "archive_fill": "cma",
            }
        )
    specs.extend(elites)

    rng_diversity = random.Random(derive_seed(base_seed, generation, "diversity"))
    existing = [np.asarray(spec["x"], dtype=float) for spec in specs]
    for x in _diversity_samples(rng_diversity, DIVERSITY_CANDIDATES, existing):
        specs.append({"index": len(specs), "source": SOURCE_DIVERSITY, "x": list(x)})

    for spec in specs:
        spec["genes"] = decode_x(spec["x"])
    return specs


# ------------------------------------------------------- AeroSandbox yönlendirmesi


def _guided_predict(
    task: tuple[dict[str, Any], list[float]],
) -> tuple[list[float], float | None, str | None]:
    """Süreç havuzu işçisi: ``x`` → (x, tahmini seyir yakıtı kg/nm, parmak izi)."""
    parent_def, x = task
    from airframe.codesign import propose_airframe
    from runner_jsbsim.stability import measure_pitch_stability, pitch_stability_reasons

    try:
        result = propose_airframe(parent_def, genes=decode_x(x), max_step=MAX_STEP)
        aircraft_def = result.get("aircraft_def")
        if not result.get("ok") or not isinstance(aircraft_def, dict):
            return x, None, None
        if pitch_stability_reasons(measure_pitch_stability(aircraft_def)):
            return x, None, None
    except Exception:  # noqa: BLE001 — çözülemeyen ya da ölçülemeyen aday elenir
        return x, None, None
    fuel = _finite((result.get("predicted") or {}).get("fuel_per_nm_kg"))
    return x, fuel, aircraft_fingerprint(aircraft_def)


def _safety_model(
    history: Sequence[tuple[Sequence[float], float]],
) -> Callable[[Sequence[float]], float] | None:
    """Ön eleme geçmişinden ``x`` → tahmini tam başarı oranı (ridge; azsa ``None``)."""
    if len(history) < GUIDED_SAFE_MIN_HISTORY:
        return None
    features = np.asarray([[1.0, *x] for x, _ in history], dtype=float)
    features[:, 1:] -= 0.5
    rates = np.asarray([rate for _, rate in history], dtype=float)
    penalty = GUIDED_SAFE_RIDGE * np.eye(features.shape[1])
    penalty[0, 0] = 0.0
    weights = np.linalg.solve(features.T @ features + penalty, features.T @ rates)

    def predict(x: Sequence[float]) -> float:
        return float(weights[0] + (np.asarray(x, dtype=float) - 0.5) @ weights[1:])

    return predict


def _prescreen_history(
    generations: Iterable[Mapping[str, Any]],
) -> list[tuple[list[float], float]]:
    """Kayıtlı nesillerdeki uçmuş adaylar: (``x``, ön eleme tam başarı oranı)."""
    history: list[tuple[list[float], float]] = []
    for record in generations:
        for candidate in record.get("candidates") or []:
            prescreen = candidate.get("prescreen") or {}
            if prescreen.get("flights") and candidate.get("x"):
                history.append(
                    ([float(v) for v in candidate["x"]], float(prescreen["full_rate"]))
                )
    return history


def _pick_guided(
    predictions: Sequence[tuple[list[float], float | None, str | None]],
    seen: set[str],
    count: int,
    safety: Callable[[Sequence[float]], float] | None = None,
) -> list[tuple[list[float], float]]:
    """Güvenli görünenlerden tahmini yakıtı en düşük, farklı ve yeni ``count`` genom."""

    def rank(item: tuple[list[float], float | None, str | None]) -> tuple[Any, ...]:
        rate = GUIDED_SAFE_RATE if safety is None else safety(item[0])
        if rate >= GUIDED_SAFE_RATE:
            return (0, item[1], item[0])
        return (1, -rate, item[0])

    chosen: list[tuple[list[float], float]] = []
    used = set(seen)
    usable = [item for item in predictions if item[1] is not None and item[2]]
    for x, fuel, fingerprint in sorted(usable, key=rank):
        if fingerprint in used:
            continue
        vector = np.asarray(x, dtype=float)
        if (
            _min_distance(vector, [np.asarray(other, dtype=float) for other, _ in chosen])
            < GUIDED_MIN_DISTANCE
        ):
            continue
        used.add(str(fingerprint))
        chosen.append((list(x), float(fuel)))
        if len(chosen) >= count:
            break
    return chosen


def _guided_genomes(
    champion_def: Mapping[str, Any],
    seen: set[str],
    seed: int,
    *,
    pool_size: int,
    workers: int,
    history: Sequence[tuple[Sequence[float], float]] = (),
    map_fn: Callable[..., Any] | None = None,
) -> list[tuple[list[float], float]]:
    """Şampiyon çevresini AeroSandbox tahminiyle tarar (2 tur; tohumla deterministik).

    Birinci tur ``pool_size``'ın üçte ikisini ``GUIDED_SIGMA`` ile dağıtır,
    ikinci tur kalanını en iyi 4 tahminin çevresinde ``GUIDED_REFINE_SIGMA`` ile
    sıkılaştırır. ``history`` (``_prescreen_history``) güvenlik modelini besler;
    model yoksa birinci tur da ``GUIDED_REFINE_SIGMA`` kullanır. ``map_fn`` verilirse süreç havuzu açılmaz (test).
    """
    rng = random.Random(seed)
    parent = copy.deepcopy(dict(champion_def))
    center = np.asarray(encode_genes(genes_from_definition(parent)), dtype=float)

    def around(point: np.ndarray, sigma: float) -> list[float]:
        noise = np.asarray([rng.gauss(0.0, sigma) for _ in range(CMA_DIM)])
        return [float(value) for value in np.clip(point + noise, 0.0, 1.0)]

    safety = _safety_model(history)
    first_sigma = GUIDED_REFINE_SIGMA if safety is None else GUIDED_SIGMA

    def scan(mapper: Callable[..., Any]) -> list[tuple[list[float], float]]:
        first = max(1, (2 * pool_size) // 3)
        tasks = [(parent, around(center, first_sigma)) for _ in range(first)]
        predictions = list(mapper(_guided_predict, tasks))
        best = _pick_guided(predictions, seen, 4, safety)
        if best:
            tasks = [
                (
                    parent,
                    around(np.asarray(best[i % len(best)][0]), GUIDED_REFINE_SIGMA),
                )
                for i in range(pool_size - first)
            ]
            predictions += list(mapper(_guided_predict, tasks))
        return _pick_guided(predictions, seen, GUIDED_CANDIDATES, safety)

    if map_fn is not None:
        return scan(map_fn)
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max(1, min(workers, GUIDED_WORKERS_MAX))) as pool:
        return scan(pool.map)


# ------------------------------------------------------- öneri / ekran / sentez


def _compact_constraints(constraints: Any) -> dict[str, dict[str, Any]]:
    """``propose_airframe.constraints`` bloğunu rapor için sadeleştirir."""
    if not isinstance(constraints, Mapping):
        return {}
    compact: dict[str, dict[str, Any]] = {}
    for key, value in constraints.items():
        if not isinstance(value, Mapping):
            continue
        compact[str(key)] = {
            "ok": bool(value.get("ok", False)),
            "blocking": bool(value.get("blocking", True)),
            "reason": None if value.get("reason") is None else str(value.get("reason")),
        }
    return compact


def _resolve_propose_fn(propose_fn: Callable[..., dict] | None) -> Callable[..., dict]:
    """Öneri fonksiyonu: verilmişse o, değilse ``airframe.codesign.propose_airframe``."""
    if propose_fn is not None:
        return propose_fn
    from airframe.codesign import propose_airframe

    return propose_airframe


def _resolve_screen_fn(screen_fn: Callable[..., dict] | None) -> Callable[..., dict]:
    """Ekran fonksiyonu: verilmişse o, değilse statik ekran + uçuş modeli kararlılığı."""
    return screen_fn if screen_fn is not None else _screen_with_flight_stability


def _screen_with_flight_stability(aircraft_def: dict[str, Any]) -> dict[str, Any]:
    """``screen_definition`` ve geçen gövdede JSBSim yunuslama kararlılığı (W12.12)."""
    from airframe.screening import screen_definition
    from runner_jsbsim.stability import measure_pitch_stability, pitch_stability_reasons

    result = screen_definition(aircraft_def)
    if not result.get("ok"):
        return result
    measured = measure_pitch_stability(aircraft_def)
    reasons = pitch_stability_reasons(measured)
    return {
        **result,
        "ok": not reasons,
        "reasons": [*(result.get("reasons") or []), *reasons],
        "flight_stability": measured,
    }


def _resolve_run_fn(run_fn: Callable[..., dict] | None) -> Callable[..., dict]:
    """Uçuş koşum fonksiyonu: verilmişse o, değilse ``orchestrator.run0.run_generation``."""
    if run_fn is not None:
        return run_fn
    from orchestrator import run0

    return run0.run_generation


def _propose_candidate(
    propose_fn: Callable[..., dict],
    parent_def: Mapping[str, Any],
    genes: Mapping[str, float],
) -> dict[str, Any]:
    """``propose_airframe`` çağrısını güvenli sözlüğe çevirir (istisna yutulmaz, kayda)."""
    try:
        result = propose_fn(dict(parent_def), genes=dict(genes), max_step=MAX_STEP)
    except Exception as exc:  # noqa: BLE001 — aday hatası döngüyü düşürmez
        return {
            "ok": False,
            "aircraft_def": None,
            "reasons": [f"propose hatası: {type(exc).__name__}: {exc}"],
            "constraints": {},
            "timing_s": None,
            "raised": True,
        }
    if not isinstance(result, dict):
        return {
            "ok": False,
            "aircraft_def": None,
            "reasons": ["propose_airframe sözlük döndürmedi"],
            "constraints": {},
            "timing_s": None,
            "raised": True,
        }
    aircraft_def = result.get("aircraft_def")
    ok = bool(result.get("ok")) and isinstance(aircraft_def, dict)
    timing = result.get("timing_s")
    return {
        "ok": ok,
        "aircraft_def": copy.deepcopy(aircraft_def) if ok else None,
        "reasons": [str(reason) for reason in (result.get("reasons") or [])][:12],
        "constraints": _compact_constraints(result.get("constraints")),
        "timing_s": _finite(timing.get("total_s")) if isinstance(timing, Mapping) else None,
        "raised": False,
    }


def _screen_candidate(
    screen_fn: Callable[..., dict], aircraft_def: Mapping[str, Any]
) -> dict[str, Any]:
    """``screen_definition`` çağrısını güvenli sözlüğe çevirir."""
    try:
        result = screen_fn(dict(aircraft_def))
    except Exception as exc:  # noqa: BLE001 — ekran hatası adayı eler, döngü sürer
        return {
            "ok": False,
            "reasons": [f"screen hatası: {type(exc).__name__}: {exc}"],
            "summary": "",
            "raised": True,
        }
    if not isinstance(result, dict):
        return {
            "ok": False,
            "reasons": ["screen_definition sözlük döndürmedi"],
            "summary": "",
            "raised": True,
        }
    return {
        "ok": bool(result.get("ok")),
        "reasons": [str(reason) for reason in (result.get("reasons") or [])][:12],
        "summary": str(result.get("summary", "")),
        "flight_stability": result.get("flight_stability"),
        "raised": False,
    }


def resolve_synth_workers(synth_workers: int | None = None) -> int:
    """Sentez süreç havuzu işçi sayısını çözer (1 … ``W12_SYNTH_WORKERS_MAX``=8).

    Not (W12.2): sentez taban gövde için nesil başına tek ve seri çağrıdır;
    bu çözümleyici API/ortam değişkeni doğrulaması geriye uyum için korunur.

    Öncelik: açık ``synth_workers`` → ``W12_SYNTH_WORKERS`` ortam değişkeni →
    ``resolve_workers()`` (``EVO_WORKERS`` ya da ``max(1, cpu−4)``). Sonuç her
    durumda 8 ile sınırlanır (RAM güvenliği: sentez işçisi ~0,4–0,6 GB). 1
    değeri süreç havuzu açmaz (seri, test dostu çağrı yolu).
    """
    if synth_workers is not None:
        if (
            isinstance(synth_workers, bool)
            or not isinstance(synth_workers, int)
            or synth_workers < 1
        ):
            raise ValueError(
                f"synth_workers pozitif tamsayı olmalı (mevcut: {synth_workers!r})"
            )
        requested = int(synth_workers)
    else:
        env_raw = os.environ.get(W12_SYNTH_WORKERS_ENV)
        requested = 0
        if env_raw is not None and str(env_raw).strip():
            try:
                env_value = int(str(env_raw).strip())
            except ValueError:
                env_value = 0
            if env_value > 0:
                requested = env_value
        if requested <= 0:
            requested = resolve_workers()
    return max(1, min(int(requested), W12_SYNTH_WORKERS_MAX))


def _normalize_synthesis(result: Any, seed: int) -> dict[str, Any]:
    """``synthesize_autopilot`` çıktısını rapor/karar için sadeleştirir."""
    if not isinstance(result, dict):
        return {
            "ok": False,
            "autopilot_def": None,
            "method": None,
            "objective_selected": None,
            "objective_stage1": None,
            "margins": {},
            "reasons": ["sentez sözlük döndürmedi"],
            "elapsed_s": 0.0,
            "seed": int(seed),
            "error": "sentez sözlük döndürmedi",
        }
    objective = (
        result.get("objective") if isinstance(result.get("objective"), Mapping) else {}
    )
    margins = (
        result.get("margins") if isinstance(result.get("margins"), Mapping) else {}
    )
    autopilot_def = result.get("autopilot_def")
    ok = bool(result.get("ok")) and isinstance(autopilot_def, dict)
    margins_ok = bool(margins.get("ok", False))
    return {
        "ok": ok,
        "autopilot_def": copy.deepcopy(autopilot_def) if ok else None,
        "method": result.get("method"),
        "objective_selected": _finite(objective.get("selected")),
        "objective_stage1": _finite(objective.get("stage1")),
        "margins": {
            "ok": margins_ok,
            "worst_gain_margin_db": _finite(margins.get("worst_gain_margin_db")),
            "worst_phase_margin_deg": _finite(margins.get("worst_phase_margin_deg")),
        },
        "reasons": [str(reason) for reason in (result.get("reasons") or [])][:12],
        "elapsed_s": _finite(result.get("elapsed_s")) or 0.0,
        "seed": int(seed),
        "error": result.get("error") if isinstance(result.get("error"), str) else None,
    }


def _raw_synthesis(
    aircraft_def: Mapping[str, Any],
    base_autopilot: Mapping[str, Any],
    seed: int,
    synthesize_fn: Callable[..., dict] | None = None,
) -> dict[str, Any]:
    """Ham ``synthesize_autopilot`` çağrısı; istisna hata sözlüğüne çevrilir."""
    try:
        if synthesize_fn is not None:
            result = synthesize_fn(
                copy.deepcopy(dict(aircraft_def)),
                copy.deepcopy(dict(base_autopilot)),
                seed=int(seed),
            )
        else:
            from px4_twin import synthesis as synthesis_module

            cache = SynthesisCache()
            cache_path = cache.path_for(aircraft_def, base_autopilot, seed)
            result = cache.load(cache_path)
            if result is None:
                result = synthesis_module.synthesize_autopilot(
                    copy.deepcopy(dict(aircraft_def)),
                    copy.deepcopy(dict(base_autopilot)),
                    seed=int(seed),
                )
                if isinstance(result, dict):
                    cache.store(cache_path, result)
    except Exception as exc:  # noqa: BLE001 — sentez hatası adayı eler, döngü sürer
        return {
            "ok": False,
            "autopilot_def": None,
            "reasons": [f"sentez hatası: {type(exc).__name__}: {exc}"],
            "error": f"{type(exc).__name__}: {exc}",
        }
    if not isinstance(result, dict):
        return {
            "ok": False,
            "autopilot_def": None,
            "reasons": ["synthesize_autopilot sözlük döndürmedi"],
            "error": "synthesize_autopilot sözlük döndürmedi",
        }
    return result


def _call_synthesis(
    aircraft_def: Mapping[str, Any],
    base_autopilot: Mapping[str, Any],
    seed: int,
    synthesize_fn: Callable[..., dict] | None = None,
) -> dict[str, Any]:
    """Tek aday sentezini çağırır ve rapor biçimine normalize eder (seri yol)."""
    return _normalize_synthesis(
        _raw_synthesis(aircraft_def, base_autopilot, seed, synthesize_fn), seed
    )


def _synthesis_worker(
    aircraft_def: dict[str, Any], base_autopilot: dict[str, Any], seed: int
) -> dict[str, Any]:
    """``ProcessPoolExecutor`` işçisi (üst düzey, picklable): HAM sentez sonucu.

    Normalizasyon çağıran (ana süreç) tarafından bir kez yapılır; işçi ham
    ``synthesize_autopilot`` sözlüğünü (``objective.selected`` dâhil) döndürür.
    """
    return _raw_synthesis(aircraft_def, base_autopilot, seed, synthesize_fn=None)


def _synthesize_entries(
    entries: Sequence[Mapping[str, Any]],
    *,
    base_autopilot: Mapping[str, Any],
    synth_workers: int,
    synthesize_fn: Callable[..., dict] | None,
) -> dict[int, dict[str, Any]]:
    """Uygun adayların sentezini yürütür: ``{aday_indeksi: normalize sonuç}``.

    ``synthesize_fn`` verilmişse ya da ``synth_workers <= 1`` ise seri çağrı;
    aksi halde ``ProcessPoolExecutor`` (en fazla ``min(synth_workers, aday)``
    işçi). Sonuçlar aday sırasıyla toplanır (süreç tamamlanma sırası sonucu
    etkilemez).

    Geriye uyum (W12.2): döngü artık aday başına sentez çağırmaz; sentez
    taban gövde için nesil başına TEK ve seri çağrıdır (``_call_synthesis``).
    Bu yardımcı ve ``_synthesis_worker`` eski testler/çağıranlar için korunur.
    """
    results: dict[int, dict[str, Any]] = {}
    if not entries:
        return results
    if synthesize_fn is not None or int(synth_workers) <= 1:
        for entry in entries:
            results[int(entry["index"])] = _call_synthesis(
                entry["aircraft_def"],
                base_autopilot,
                int(entry["synth_seed"]),
                synthesize_fn=synthesize_fn,
            )
        return results
    from concurrent.futures import ProcessPoolExecutor

    workers = max(1, min(int(synth_workers), len(entries)))
    base_copy = copy.deepcopy(dict(base_autopilot))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {
            int(entry["index"]): pool.submit(
                _synthesis_worker,
                copy.deepcopy(dict(entry["aircraft_def"])),
                base_copy,
                int(entry["synth_seed"]),
            )
            for entry in entries
        }
        for entry in entries:
            index = int(entry["index"])
            seed = int(entry["synth_seed"])
            try:
                raw = futures[index].result()
            except Exception as exc:  # noqa: BLE001 — işçi çökmesi adayı eler
                raw = {
                    "ok": False,
                    "autopilot_def": None,
                    "reasons": [f"sentez işçisi hatası: {type(exc).__name__}: {exc}"],
                    "error": f"{type(exc).__name__}: {exc}",
                }
            results[index] = _normalize_synthesis(raw, seed)
    return results


# ------------------------------------------------------------- finalist / karar


# --------------------------------------------------------------- uçuş ön elemesi


_NO_TOUCHDOWN_REASONS: tuple[str, ...] = (
    "no_touchdown_float",
    "goaround_abort",
    "crash",
)
#: Temas etmeyen (ya da kaza ile sonuçlanan) ön eleme satırı reason kodları (W12.3).


def _row_reasons(row: Mapping[str, Any]) -> list[str]:
    """Satırın ``failure_reasons`` listesi (yoksa boş liste; tür güvenli)."""
    reasons = row.get("failure_reasons")
    return [str(item) for item in reasons] if isinstance(reasons, (list, tuple)) else []


def _row_is_crash(row: Mapping[str, Any]) -> bool:
    """Ön eleme satırı kaza mı (``crash`` reason ya da ``crash_cause`` dolu)?"""
    return "crash" in _row_reasons(row) or bool(row.get("crash_cause"))


def _row_is_hard_landing(row: Mapping[str, Any]) -> bool:
    """Ön eleme satırı sert iniş mi (``hard_landing`` reason)?"""
    return "hard_landing" in _row_reasons(row)


def _row_is_no_touchdown(row: Mapping[str, Any]) -> bool:
    """Ön eleme satırı temas etmemiş mi (W12.3)?

    ``td_speed_error_kt`` sonlu sayı DEĞİL (ölçüm yok / None) YA DA
    ``failure_reasons`` içinde ``no_touchdown_float`` / ``goaround_abort`` /
    ``crash`` var.
    """
    if _finite(row.get("td_speed_error_kt")) is None:
        return True
    reasons = _row_reasons(row)
    return any(reason in reasons for reason in _NO_TOUCHDOWN_REASONS)


def _row_is_goaround(row: Mapping[str, Any]) -> bool:
    """Ön eleme satırı pas geçme mi (``goaround_abort`` reason)?"""
    return "goaround_abort" in _row_reasons(row)


def _prescreen_record(
    rows: Sequence[Mapping[str, Any]] | None, *, expected_scenarios: int
) -> dict[str, Any]:
    """Bir adayın ön eleme satırlarını özetler (``full_rate`` beklenen senaryo paydalı).

    ``flights`` = dönen satır sayısı; ``full/partial/failure`` tüm satırlar
    üzerinden (``infra_failure`` dahil satırlar full/partial değildir → failure);
    ``crash_count`` (``"crash"`` reason ya da ``crash_cause`` dolu —
    ``selection_w12`` ile aynı) / ``hard_landing_count``
    (``"hard_landing"`` reason) W10 tanımıyla; ``no_touchdown_count`` =
    ``td_speed_error_kt`` sonlu değil YA DA ``failure_reasons`` içinde
    ``no_touchdown_float`` / ``goaround_abort`` / ``crash`` olan satır sayısı
    (W12.3 iniş uyumlu seçim); ``goaround_count`` = ``goaround_abort`` reason;
    ``touchdown_count`` = temas eden (no-touchdown OLMAYAN) satır sayısı;
    ``touchdown_ratio = touchdown_count / expected_scenarios`` (expected=0 →
    0.0); ``full_rate = full / expected_scenarios`` (boş/eksik satır full
    sayılmaz, touchdown sayılmaz); ``fuel_route_kg_mean`` temas eden uçuşların
    ortalama sabit rota yakıtı ve ``td_speed_error_abs_median_kt`` medyan mutlak
    temas hızı hatası (W12.8 finalist sırası); ``error`` satır sayısı beklenenden azsa
    ``"eksik_satir: x/y"``. ``infra_failure`` satırlar hiçbir sayaca girmez.
    """
    raw_rows = [row for row in (rows or []) if isinstance(row, Mapping)]
    full = 0
    partial = 0
    crash_count = 0
    hard_landing_count = 0
    no_touchdown_count = 0
    goaround_count = 0
    touchdown_count = 0
    present_ids: list[str] = []
    fuels: list[float] = []
    td_errors: list[float] = []
    for row in raw_rows:
        scenario_id = row.get("scenario_id")
        if scenario_id is not None and str(scenario_id) not in present_ids:
            present_ids.append(str(scenario_id))
        if row.get("infra_failure"):
            continue
        outcome = row.get("outcome")
        if outcome == "full_success":
            full += 1
        elif outcome == "partial_success":
            partial += 1
        if _row_is_crash(row):
            crash_count += 1
        if _row_is_hard_landing(row):
            hard_landing_count += 1
        if _row_is_no_touchdown(row):
            no_touchdown_count += 1
        else:
            touchdown_count += 1
            fuel = _finite(row.get("fuel_route_kg"))
            if fuel is not None:
                fuels.append(fuel)
            td_error = _finite(row.get("td_speed_error_kt"))
            if td_error is not None:
                td_errors.append(abs(td_error))
        if _row_is_goaround(row):
            goaround_count += 1
    flights = len(raw_rows)
    raw_expected = int(expected_scenarios)
    expected = max(1, raw_expected)
    failure = max(0, flights - full - partial)
    touchdown_ratio = (
        float(touchdown_count) / float(raw_expected) if raw_expected > 0 else 0.0
    )
    return {
        "flights": int(flights),
        "full": int(full),
        "partial": int(partial),
        "failure": int(failure),
        "crash_count": int(crash_count),
        "hard_landing_count": int(hard_landing_count),
        "no_touchdown_count": int(no_touchdown_count),
        "goaround_count": int(goaround_count),
        "touchdown_count": int(touchdown_count),
        "touchdown_ratio": float(touchdown_ratio),
        "fuel_route_kg_mean": (
            float(sum(fuels) / len(fuels)) if fuels else None
        ),
        "td_speed_error_abs_median_kt": (
            float(np.median(td_errors)) if td_errors else None
        ),
        "full_rate": float(min(1.0, float(full) / float(expected))),
        "scenario_ids": present_ids,
        "scenarios_expected": int(expected),
        "error": None if flights >= expected else f"eksik_satir: {flights}/{expected}",
    }


def _prescreen_worker(
    task: tuple[Any, ...],
) -> tuple[str, str, dict[str, Any] | None, str | None]:
    """``multiprocessing.Pool`` işçisi: ``(aday, senaryo)`` tam görev slim uçuşu.

    Üst düzey (picklable) görev: ``(candidate_id, scenario, autopilot_def,
    aircraft_def, cruise_speedup)`` → ``(candidate_id, scenario_id, row|None,
    error|None)``. ``runner_jsbsim.runner.worker_entry`` doğrudan çağrılır
    (``use_twin_commands=True``, telemetri yok). İstisna satır üretmez ve
    ``errors``'a yazılmaz (aday eleme kanıtıdır).
    """
    candidate_id, scenario, autopilot_def, aircraft_def, cruise_speedup = task
    scenario_id = str(scenario.get("scenario_id"))
    try:
        from runner_jsbsim.runner import worker_entry

        summaries = worker_entry(
            [copy.deepcopy(dict(scenario))],
            "",
            copy.deepcopy(dict(autopilot_def)),
            telemetry_dir=None,
            use_twin_commands=True,
            cruise_speedup=float(cruise_speedup),
            cancel_dir=None,
            aircraft_def=copy.deepcopy(dict(aircraft_def)),
        )
    except Exception as exc:  # noqa: BLE001 — aday eleme kanıtı; errors'a yazılmaz
        return str(candidate_id), scenario_id, None, f"{type(exc).__name__}: {exc}"
    row = summaries[0] if summaries and isinstance(summaries[0], dict) else None
    error = None if row is not None else "uçuş satırı üretilmedi"
    return str(candidate_id), scenario_id, row, error


def _prepare_variant_safe(flight_module: Any, aircraft_def: Mapping[str, Any]) -> bool:
    """Aday varyantını önbelleğe ısıtır (seri); hata ``False`` döner.

    Varyant üretimi başarısız olursa işçi de satır üretmez; bu bir aday eleme
    kanıtıdır (altyapı hatası sayılmaz, ``errors``'a yazılmaz).
    """
    try:
        flight_module.prepare_aircraft_variant(copy.deepcopy(dict(aircraft_def)))
    except Exception:  # noqa: BLE001 — varyant hatası işçide satır üretmez
        return False
    return True


def _prescreen_candidates(
    configs: Sequence[Mapping[str, Any]],
    scenarios: Sequence[Mapping[str, Any]],
    *,
    workers: int | None = None,
    cruise_speedup: float = 1.0,
) -> dict[str, list[dict[str, Any]]]:
    """Gerçek uçuş ön elemesi: ``(aday, senaryo)`` görevleri tek ``Pool`` ile koşar.

    Havuz öncesi her aday için ``prepare_aircraft_variant`` seri çağrılır
    (varyantlar sentezden önbellekte; ~0,06 s/aday). İşçi sayısı
    ``min(max(1, workers | resolve_workers()), görev sayısı)``; ``workers=1``
    seri çalışır (süreç havuzu açılmaz). Sonuçlar aday ve senaryo sırasıyla
    toplanır (tamamlanma sırası sonucu etkilemez); düşen görev satır üretmez.
    """
    scenario_list = [dict(item) for item in scenarios]
    result: dict[str, list[dict[str, Any]]] = {
        str(config["candidate_id"]): [] for config in configs
    }
    if not configs or not scenario_list:
        return result
    flight_module: Any = None
    try:
        from runner_jsbsim import flight as flight_module
    except Exception:  # noqa: BLE001 — runner_jsbsim yoksa işçiler de satır üretmez
        flight_module = None
    if flight_module is not None:
        for config in configs:
            _prepare_variant_safe(flight_module, config["aircraft_def"])
    tasks: list[tuple[Any, ...]] = [
        (
            str(config["candidate_id"]),
            dict(scenario),
            copy.deepcopy(dict(config["autopilot_def"])),
            copy.deepcopy(dict(config["aircraft_def"])),
            float(cruise_speedup),
        )
        for config in configs
        for scenario in scenario_list
    ]
    worker_count = max(
        1, min(int(workers) if workers else resolve_workers(), len(tasks))
    )
    collected: dict[tuple[str, str], dict[str, Any]] = {}
    if worker_count == 1:
        for task in tasks:
            candidate_id, scenario_id, row, _error = _prescreen_worker(task)
            if isinstance(row, dict):
                collected[(candidate_id, scenario_id)] = row
    else:
        import multiprocessing

        # Satır üretmeyen görev (zaman aşımı, ölen işçi) taze havuzda bir kez
        # daha koşulur: geçici yük bir adayın ön eleme puanını düşürmesin.
        remaining = tasks
        for _attempt in range(2):
            pool = multiprocessing.Pool(processes=min(worker_count, len(remaining)))
            missing: list[tuple[Any, ...]] = []
            try:
                asyncs = [
                    pool.apply_async(_prescreen_worker, (task,)) for task in remaining
                ]
                for task, async_result in zip(remaining, asyncs, strict=True):
                    try:
                        _cid, _sid, row, _error = async_result.get(
                            timeout=PRESCREEN_TASK_TIMEOUT_S
                        )
                    except Exception:  # noqa: BLE001 — düşen görev yeniden denenir
                        row = None
                    if isinstance(row, dict):
                        collected[(str(task[0]), str(task[1].get("scenario_id")))] = row
                    else:
                        missing.append(task)
            finally:
                pool.terminate()
                pool.join()
            remaining = missing
            if not remaining:
                break
    for config in configs:
        candidate_id = str(config["candidate_id"])
        result[candidate_id] = [
            collected[(candidate_id, str(scenario.get("scenario_id")))]
            for scenario in scenario_list
            if (candidate_id, str(scenario.get("scenario_id"))) in collected
        ]
    return result


def _prescreen_sort_key(
    candidate: Mapping[str, Any],
) -> tuple[int, int, int, int, int, int, float, float, int]:
    """Finalist sırası: güvenlik kanıtı önce, sonra YAKIT (W12.8), sonra objective.

    W12.8: W12.2'den beri bütün adaylar aynı otopilotu paylaştığı için
    ``objective_selected`` hepsinde aynıydı; güvenlikte eşit adayları fiilen
    indeks sırası seçiyordu ve yakıt finalist seçimine hiç girmiyordu. Güvenlik
    alanlarından sonra ``fuel_route_kg_mean`` (aynı 12 senaryo) belirler. Terfi
    kuralının temas hızı sınırını (``MAX_TD_SPEED_ERROR_KT``) ön elemede aşan
    aday, sert inişten sonra ve ``full``'dan önce geriye düşer.

    Sıra: (1) prescreen'de satırı olanlar önce — satırsız/hatalı aday **en
    sona**; (2) ``crash_count`` artan; (3) ``no_touchdown_count`` artan (temas
    etmeyen uçuşlar ``temas_hizi_hatasi`` / ``crash_artisi`` vetolarına yol
    açıyor — KAPI 3 seed 47 d32 kanıtı); (4) ``hard_landing_count`` artan;
    (5) ``full`` azalan (12/12 → 11/12 → ...); (6) ``synthesis.objective_selected``
    artan (küçük iyi; ortak ayar havuzu → kıyaslanabilir); (7) aday indeksi artan.

    Gerekçe (KAPI 3 d32 retrospektifi): gen2'de 16 adayın 5'i güvenliydi; eski
    4 senaryoluk ön eleme 15/16 adaya 4/4 verip ayırt edemiyor, seçilen ilk 4
    finalistin 4'ü de güvenlik vetosu alıyordu. 12 senaryoluk havuz (grid 0–9 +
    MC 12,17) ve bu sıra ile ilk 4 = c10, c11, c05, c08 → 4/4'ü güvenli.
    """
    prescreen = (
        candidate.get("prescreen")
        if isinstance(candidate.get("prescreen"), Mapping)
        else {}
    )
    flights = int(prescreen.get("flights", 0) or 0)
    no_rows = 0 if flights > 0 else 1
    crash_count = int(prescreen.get("crash_count", 0) or 0)
    no_touchdown_count = int(prescreen.get("no_touchdown_count", 0) or 0)
    hard_landing_count = int(prescreen.get("hard_landing_count", 0) or 0)
    full = int(prescreen.get("full", 0) or 0)
    synthesis = candidate.get("synthesis") or {}
    objective = _finite(synthesis.get("objective_selected"))
    if objective is None:
        objective = _finite(synthesis.get("objective_stage1"))
    if objective is None:
        objective = math.inf
    td_error = _finite(prescreen.get("td_speed_error_abs_median_kt"))
    fuel = _finite(prescreen.get("fuel_route_kg_mean"))
    return (
        no_rows,
        crash_count,
        no_touchdown_count,
        hard_landing_count,
        1 if td_error is not None and td_error > MAX_TD_SPEED_ERROR_KT else 0,
        -full,
        math.inf if fuel is None else float(fuel),
        float(objective),
        int(candidate["index"]),
    )


def _select_finalists(candidates: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sentezi ``ok`` adaylardan ilk 4 finalist (W12.3: iniş uyumlu ön eleme sırası).

    Sıra ``_prescreen_sort_key``: satırı olanlar → crash az → temas etmeyen az →
    sert iniş az → full çok (12 üzerinden) → ortak havuz objective küçük → aday
    indeksi. Döndürülen öğeler ``candidates`` içindeki AYNI sözlük nesneleridir
    (kopya değil): uçuş/onay/atıf alanları (``stage="flown"``, ``screening``,
    ...) böylece nesil kaydındaki aday listesine de yansır. Sentez-ok aday sayısı
    ≤ 4 ise hepsi döner (prescreen yine koşulur, raporlanır).
    """
    synthesized = [
        candidate
        for candidate in candidates
        if candidate.get("stage") == "synthesized"
    ]
    synthesized.sort(key=_prescreen_sort_key)
    return synthesized[:FINALISTS]


def _summarize_result(result: Mapping[str, Any]) -> dict[str, Any]:
    """``evaluate_promotion`` dönüşünün rapor özeti (tam güvenlik bloğu dâhil)."""
    pareto = result.get("pareto") if isinstance(result.get("pareto"), Mapping) else {}
    return {
        "decision": result.get("decision"),
        "next_n": result.get("next_n"),
        "flights_needed": result.get("flights_needed"),
        "veto_reasons": list(result.get("veto_reasons") or []),
        "fuel_delta_kg_per_nm": result.get("fuel_delta_kg_per_nm"),
        "fuel_ci95": result.get("fuel_ci95"),
        "fuel_rel_delta": result.get("fuel_rel_delta"),
        "n_pairs": result.get("n_pairs"),
        "n_fuel_pairs": result.get("n_fuel_pairs"),
        "n_fuel_excluded_outcome": result.get("n_fuel_excluded_outcome"),
        "n_fuel_excluded_distance": result.get("n_fuel_excluded_distance"),
        "fuel_coverage_ok": result.get("fuel_coverage_ok"),
        "sample_ok": result.get("sample_ok"),
        "rung": result.get("rung"),
        "pareto": {
            key: pareto.get(key)
            for key in (
                "shared_criteria",
                "candidate",
                "incumbent",
                "candidate_dominates",
                "incumbent_dominates",
                "layers",
                "ranks",
                "landing_distance_used",
                "note",
            )
        },
        "safety": result.get("safety"),
        "outcome_stats": result.get("outcome_stats"),
        "score_version": result.get("score_version"),
        "reasons": list(result.get("reasons") or []),
    }


def _is_promising(result: Mapping[str, Any]) -> bool:
    """Umut veren aday: güvenlik geçti VE (yakıt deltası < 0 ya da Pareto baskın).

    Tanım (plan §5 D3 A4-6): ``safety.ok`` ve ``veto_reasons`` boş; ayrıca
    ``fuel_delta_kg_per_nm < 0`` (aday aynı rotada daha az yakıt) YA DA
    ``pareto.candidate_dominates is True`` (yakıt + boş kütle [+ iniş mesafesi]
    Pareto'da şampiyonu baskınlar).
    """
    safety = result.get("safety") if isinstance(result.get("safety"), Mapping) else {}
    if not safety.get("ok") or result.get("veto_reasons"):
        return False
    delta = _finite(result.get("fuel_delta_kg_per_nm"))
    if delta is not None and delta < 0.0:
        return True
    pareto = result.get("pareto") if isinstance(result.get("pareto"), Mapping) else {}
    return pareto.get("candidate_dominates") is True


def _objective_norm_ranks(
    candidates: Sequence[Mapping[str, Any]],
) -> tuple[dict[int, float], list[float]]:
    """Sentez-ok adayların ``objective_selected`` sıra-normalizasyonu: 0 en iyi … 1 en kötü.

    Yalnız sentezi ``ok`` ve sonlu ``objective_selected`` (yoksa
    ``objective_stage1``) taşıyan adaylar sıralanır; ``n == 1`` → 0.0; eşitlikte
    aday indeksi sırası. Dönüş: ``({aday_index: obj_norm}, sıralı_objective'ler)``
    (ikinci öğe sentezi başarısız ama objective'i olan adayların konum
    normalizasyonu için kullanılır). W12.8: objective'i eşit adayların sırasını
    ön eleme yakıtı (``fuel_route_kg_mean``) belirler; ortak otopilotta objective
    hep eşit olduğundan CMA-ES'e giden sıra eskiden yalnız indeks gürültüsüydü.
    """
    pairs: list[tuple[float, float, int]] = []
    for candidate in candidates:
        synthesis = candidate.get("synthesis")
        if not isinstance(synthesis, Mapping) or not synthesis.get("ok"):
            continue
        objective = _finite(synthesis.get("objective_selected"))
        if objective is None:
            objective = _finite(synthesis.get("objective_stage1"))
        if objective is None:
            continue
        prescreen = candidate.get("prescreen")
        fuel = (
            _finite(prescreen.get("fuel_route_kg_mean"))
            if isinstance(prescreen, Mapping)
            else None
        )
        pairs.append(
            (
                float(objective),
                math.inf if fuel is None else float(fuel),
                int(candidate["index"]),
            )
        )
    pairs.sort()
    count = len(pairs)
    norms = {
        index: (0.0 if count <= 1 else float(rank) / float(count - 1))
        for rank, (_objective, _fuel, index) in enumerate(pairs)
    }
    return norms, [objective for objective, _fuel, _index in pairs]


def _candidate_fitness(
    candidate: Mapping[str, Any], *, obj_norm: float | None = None
) -> float:
    """CMA-ES uygunluk değeri (küçük iyi; D3.1 farklılaştırma — sabitler modül docstring'inde).

    (i) **Uçan finalist**: güvenli + yakıt kanıtı → ``fuel_rel_delta`` (≈ −0.05 …
    +0.05); güvenli ama yakıt kanıtı yok → ``W12_FITNESS_NO_FUEL`` (1.0);
    güvenlik vetosu → ``10.0 + 0.1·kod``; uçuş hatası → 50.0 (aynen).

    (ii) **Finalist olmayan sentez-ok aday** (D3.1 — düz 75 yığılması kalktı):
    ``60 + 25·(1 − prescreen.full_rate) + 8·(crash_count + hard_landing_count)
    + 6·obj_norm + 0.001·index``. ``obj_norm`` = adayın ``objective_selected``
    değerinin o nesil sentez-ok adaylar arasındaki [0,1] sıra-normalizasyonu
    (0 en iyi, 1 en kötü). En iyi ≈ 60 (12/12 full, 0 kaza, düşük objective);
    kötü ≈ 99+ (3/4, kazalı, yüksek objective); indeks tie-break'i her adaya
    tekil değer verir.

    (iii) **Sentez başarısız**: ``100 + 5·obj_norm`` (objective varsa) ya da 100;
    **ekran reddi**: ``150 + 0.001·index``; **öneri reddi**: ``200 + 0.001·index``.

    CMA-ES güncellemesi yalnız 8 CMA örneğiyle yapılmaya devam eder (enjeksiyon
    adayları dağılımı güncellemez); her adayın değeri kayda yazılır.
    """
    stage = candidate.get("stage")
    index = int(candidate.get("index", 0))
    if stage == STAGE_FLOWN:
        result = candidate.get("screening") or {}
        safety = result.get("safety") if isinstance(result.get("safety"), Mapping) else {}
        if not safety.get("ok", False):
            vetoes = result.get("veto_reasons") or []
            return float(
                W12_FITNESS_VETO_BASE + W12_FITNESS_VETO_PER_CODE * len(vetoes)
            )
        delta = _finite(result.get("fuel_rel_delta"))
        if delta is not None and result.get("fuel_coverage_ok", False):
            return float(delta)
        return float(W12_FITNESS_NO_FUEL)
    if stage == STAGE_FLIGHT_ERROR:
        return float(W12_FITNESS_FLIGHT_ERROR)
    if stage == STAGE_NOT_FINALIST:
        prescreen = (
            candidate.get("prescreen")
            if isinstance(candidate.get("prescreen"), Mapping)
            else {}
        )
        full_rate = _finite(prescreen.get("full_rate"))
        if full_rate is None:
            full_rate = 0.0
        crash_or_hard = int(prescreen.get("crash_count", 0) or 0) + int(
            prescreen.get("hard_landing_count", 0) or 0
        )
        norm = 0.0 if obj_norm is None else float(obj_norm)
        return float(
            W12_FITNESS_NOT_FINALIST
            + W12_FITNESS_NOT_FINALIST_FULL_PENALTY * (1.0 - float(full_rate))
            + W12_FITNESS_NOT_FINALIST_CRASH_PENALTY * crash_or_hard
            + W12_FITNESS_NOT_FINALIST_OBJ_PENALTY * norm
            + W12_FITNESS_INDEX_TIEBREAK * index
        )
    if stage == STAGE_SYNTH_FAILED:
        base = float(W12_FITNESS_SYNTH_FAILED)
        if obj_norm is not None:
            base += W12_FITNESS_SYNTH_FAILED_OBJ_PENALTY * float(obj_norm)
        return base
    if stage == STAGE_SCREEN_FAILED:
        return float(W12_FITNESS_SCREEN_FAILED + W12_FITNESS_INDEX_TIEBREAK * index)
    return float(W12_FITNESS_PROPOSE_FAILED + W12_FITNESS_INDEX_TIEBREAK * index)


def _default_base_aircraft_def() -> dict[str, Any]:
    """Taban gövde tanımı: ``default_aircraft_definition().to_dict()`` (W12.6: 2×76000 N).

    Gen 0 şampiyonunun tanımıdır; W12.2'den itibaren sentez HER ZAMAN bu
    taban gövdeyle çağrılır (adayın ``aircraft_def``'i sentez girdisi değil).
    W12.6: W12 D1 tek motor fallback'i kaldırıldı; taban artık ``example()``
    ile birebir iki motorlu 2×76000 N tanımıdır (parmak izi ``cb3cd636aed54b5f...``).
    """
    from airframe.definition import default_aircraft_definition

    return copy.deepcopy(default_aircraft_definition().to_dict())


def _default_autopilot_def() -> dict[str, Any]:
    """Taban otopilot: ``DEFAULT_AUTOPILOT_DEF`` derin kopyası (tembel import)."""
    from runner_jsbsim.flight import DEFAULT_AUTOPILOT_DEF

    return copy.deepcopy(DEFAULT_AUTOPILOT_DEF)


def _json_clone(payload: Any) -> Any:
    """JSON turuyla derin kopya (saf veri; state geri yüklemesi için)."""
    return json.loads(json.dumps(payload, ensure_ascii=False))


class _W12Loop:
    """W12 evrim döngüsü yürütücüsü (durum + nesil akışı); ``run_w12_generations`` sarar."""

    def __init__(
        self,
        *,
        root: Path,
        n_generations: int,
        count: int,
        base_seed: int,
        max_minutes: float,
        layout: str,
        workers: int,
        synth_workers: int,
        cruise_speedup: float,
        propose_fn: Callable[..., dict] | None,
        screen_fn: Callable[..., dict] | None,
        synthesize_fn: Callable[..., dict] | None,
        run_fn: Callable[..., dict] | None,
        prescreen_fn: Callable[..., dict[str, list[dict[str, Any]]]] | None = None,
        guided_pool: int = 0,
        landing_evolution: bool = False,
        resume: bool,
    ) -> None:
        self.root = Path(root)
        self.state_path = self.root / W12_STATE_FILENAME
        self.report_path = self.root / W12_REPORT_FILENAME
        self.events_path = self.root / W12_EVENTS_FILENAME
        self.n_generations = int(n_generations)
        self.count = int(count)
        self.base_seed = int(base_seed)
        self.max_minutes = float(max_minutes)
        self.layout = str(layout)
        self.workers = int(workers)
        self.synth_workers = int(synth_workers)
        self.cruise_speedup = float(cruise_speedup)
        self.guided_pool = int(guided_pool)
        self.landing_evolution = bool(landing_evolution)
        #: Uçuş yasası ayarlarının ölçülmüş etkileri (``landing_evolution``);
        #: bir kez ölçülür, sonraki nesillerin aramaları bunu kullanır.
        self.law_effects: list[list[float]] | None = None
        #: W12.9 iniş yasası: evrimin güncel ve bir önceki kabul edilen ayarı.
        self._propose_fn_arg = propose_fn
        self._screen_fn_arg = screen_fn
        self.synthesize_fn = synthesize_fn
        self._run_fn_arg = run_fn
        self._prescreen_fn_arg = prescreen_fn
        self._propose_fn: Callable[..., dict] | None = None
        self._screen_fn: Callable[..., dict] | None = None
        self._run_fn: Callable[..., dict] | None = None
        self._prescreen_fn: Callable[..., dict[str, list[dict[str, Any]]]] | None = None
        self.resumed = bool(resume)
        self.already_finished = False
        self._call_t0 = time.perf_counter()
        self.elapsed_before_s = 0.0
        self.next_generation = 0
        self.archive: list[dict[str, Any]] = []
        self.champion: dict[str, Any] = {}
        self.champion_history: list[dict[str, Any]] = []
        self.generations: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []
        self.flights_total = 0
        self.flight_budget = 0
        self.budget_breakdown: dict[str, int] = {
            "base": 0,
            "fair_incumbent": 0,
            "attribution": 0,
            "prescreen": 0,
            "confirm": 0,
        }
        self.seen_aircraft_fps: list[str] = []
        self.distinct_airframes_flown: list[str] = []
        self.safety_finalists_total = 0
        self.safety_finalists_passed = 0
        self.stopped_reason = ""
        self.cma: W12CmaEs = _new_cma([0.5] * CMA_DIM)
        if resume:
            self._load_state()
        else:
            self._init_fresh()
        if self.landing_evolution:
            self.budget_breakdown.setdefault("landing", 0)

    # -------------------------------------------------------------- kurulum / resume

    def _params(self) -> dict[str, Any]:
        """State/rapor ``params`` bloğu (sonuç belirleyen parametreler)."""
        return {
            "n_generations": int(self.n_generations),
            "count": int(self.count),
            "base_seed": int(self.base_seed),
            "max_minutes": float(self.max_minutes),
            "layout": str(self.layout),
            "cruise_speedup": float(self.cruise_speedup),
            "guided_pool": int(self.guided_pool),
            "landing_evolution": bool(self.landing_evolution),
        }

    def _init_fresh(self) -> None:
        """Taze koşu başlangıç durumu: taban şampiyon, CMA, boş arşiv."""
        base_def = _default_base_aircraft_def()
        base_auto = _default_autopilot_def()
        genes = genes_from_definition(base_def)
        x = encode_genes(genes)
        self.champion = {
            "generation": 0,
            "origin": "base",
            "candidate_id": None,
            "fingerprint": aircraft_fingerprint(base_def),
            "genes": genes,
            "x": x,
            "empty_kg": _definition_empty_kg(base_def),
            "aircraft_def": base_def,
            "autopilot_def": base_auto,
            "autopilot_method": None,
            "eval": None,
            "eval_generation": None,
            "confirm": None,
            "promoted": False,
            "promotion_history": [],
        }
        self.champion_history = [
            {
                "generation": 0,
                "event": "initial",
                "candidate_id": None,
                "fingerprint": self.champion["fingerprint"],
                "empty_kg": self.champion["empty_kg"],
            }
        ]
        self.cma = _new_cma(x)

    def _load_state(self) -> None:
        """``w12_state.json``'dan durumu geri kurar; bozuk/eksik → açık hata."""
        if not self.state_path.is_file():
            raise FileNotFoundError(
                f"w12_state.json bulunamadı: {self.state_path} "
                "(--resume için önce resume'suz bir w12 koşumu gerekir)"
            )
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"w12_state.json okunamadı/bozuk ({self.state_path}): {exc}"
            ) from exc
        if not isinstance(payload, dict):
            raise TypeError(f"w12_state.json kökü JSON nesnesi olmalı: {self.state_path}")
        if payload.get("strategy") != W12_STRATEGY:
            raise ValueError(
                f"w12_state.json strateji uyumsuz: {payload.get('strategy')!r} "
                f"(beklenen {W12_STRATEGY!r})"
            )
        if payload.get("score_version") != SCORE_VERSION:
            raise ValueError(
                f"w12_state.json score_version uyumsuz: {payload.get('score_version')!r} "
                f"(beklenen {SCORE_VERSION!r}) — eski/yeni skor karıştırılamaz"
            )
        required = (
            "schema",
            "schema_version",
            "params",
            "next_generation",
            "cma",
            "archive",
            "champion",
            "champion_history",
            "generations",
            "errors",
            "flights_total",
            "flight_budget",
            "stopped_reason",
            "elapsed_s",
        )
        missing = [key for key in required if key not in payload]
        if missing:
            raise ValueError(
                f"w12_state.json zorunlu alanlar eksik: {', '.join(missing)}"
            )
        if payload.get("schema") != W12_STATE_SCHEMA:
            raise ValueError(
                f"w12_state.json şema uyumsuz: {payload.get('schema')!r} "
                f"(beklenen {W12_STATE_SCHEMA!r})"
            )
        if payload.get("schema_version") != W12_STATE_SCHEMA_VERSION:
            raise ValueError(
                "w12_state.json şema sürümü uyumsuz: "
                f"{payload.get('schema_version')!r} (beklenen {W12_STATE_SCHEMA_VERSION})"
            )
        params = payload.get("params")
        if not isinstance(params, dict):
            raise TypeError("w12_state.json params sözlük olmalı")
        try:
            self.n_generations = int(params["n_generations"])
            self.count = int(params["count"])
            raw_base_seed = params["base_seed"]
            if (
                isinstance(raw_base_seed, bool)
                or not isinstance(raw_base_seed, int)
                or raw_base_seed < 0
            ):
                raise ValueError(
                    f"base_seed negatif olmayan tamsayı olmalı: {raw_base_seed!r}"
                )
            self.base_seed = int(raw_base_seed)
            self.max_minutes = float(params["max_minutes"])
            self.layout = str(params["layout"])
            self.cruise_speedup = float(params.get("cruise_speedup", 1.0))
            self.guided_pool = int(params.get("guided_pool", 0))
            self.landing_evolution = bool(params.get("landing_evolution", False))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"w12_state.json params alanları geçersiz: {exc}") from exc
        if self.layout != W12_LAYOUT:
            raise ValueError(
                f"w12_state.json layout desteklenmiyor: {self.layout!r} "
                f"(w12 yalnız {W12_LAYOUT!r})"
            )
        seed_limit = max_generations_for_seed(self.base_seed)
        if self.n_generations < 1 or self.n_generations > seed_limit:
            raise ValueError(
                f"w12_state.json n_generations geçersiz: {self.n_generations!r} "
                f"(base_seed {self.base_seed} için en fazla {seed_limit})"
            )
        if self.count < 1:
            raise ValueError(f"w12_state.json count geçersiz: {self.count!r}")
        if self.cruise_speedup <= 0.0 or not math.isfinite(self.cruise_speedup):
            raise ValueError(
                f"w12_state.json cruise_speedup geçersiz: {self.cruise_speedup!r}"
            )
        next_generation = payload.get("next_generation")
        if (
            isinstance(next_generation, bool)
            or not isinstance(next_generation, int)
            or next_generation < 0
            or next_generation > self.n_generations
        ):
            raise ValueError(
                f"w12_state.json next_generation geçersiz: {next_generation!r}"
            )
        self.next_generation = int(next_generation)
        try:
            self.cma = W12CmaEs.from_dict(payload.get("cma"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"w12_state.json cma bloğu geçersiz: {exc}") from exc
        archive = payload.get("archive")
        if not isinstance(archive, list):
            raise TypeError("w12_state.json archive liste olmalı")
        self.archive = _json_clone(archive)
        champion = payload.get("champion")
        if (
            not isinstance(champion, dict)
            or not isinstance(champion.get("aircraft_def"), dict)
            or not isinstance(champion.get("autopilot_def"), dict)
            or not isinstance(champion.get("fingerprint"), str)
        ):
            raise TypeError(
                "w12_state.json champion bloğu aircraft_def/autopilot_def/fingerprint taşımalı"
            )
        self.champion = _json_clone(champion)
        self.champion.setdefault("promotion_history", [])
        self.champion.setdefault("genes", genes_from_definition(self.champion["aircraft_def"]))
        self.champion.setdefault("x", encode_genes(self.champion["genes"]))
        self.champion.setdefault("origin", "base")
        self.champion.setdefault("generation", 0)
        for key in ("champion_history", "generations", "errors"):
            value = payload.get(key)
            if not isinstance(value, list):
                raise TypeError(f"w12_state.json {key} liste olmalı")
        self.champion_history = _json_clone(payload["champion_history"])
        self.generations = _json_clone(payload["generations"])
        self.errors = _json_clone(payload["errors"])
        for key in ("flights_total", "flight_budget"):
            value = payload.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"w12_state.json {key} negatif olmayan tamsayı olmalı")
        self.flights_total = int(payload["flights_total"])
        self.flight_budget = int(payload["flight_budget"])
        breakdown = payload.get("flight_budget_breakdown")
        if isinstance(breakdown, dict):
            # ``prescreen`` (D3) ve ``fair_incumbent`` (D3.1) sonradan eklendi;
            # eski state'lerde yok → 0 (geriye uyumlu okuma).
            self.budget_breakdown = {
                "base": int(breakdown.get("base", 0)),
                "fair_incumbent": int(breakdown.get("fair_incumbent", 0)),
                "attribution": int(breakdown.get("attribution", 0)),
                "prescreen": int(breakdown.get("prescreen", 0)),
                "confirm": int(breakdown.get("confirm", 0)),
            }
            if "landing" in breakdown:
                self.budget_breakdown["landing"] = int(breakdown["landing"])
        for key in ("seen_aircraft_fps", "distinct_airframes_flown"):
            value = payload.get(key, [])
            if not isinstance(value, list):
                raise TypeError(f"w12_state.json {key} liste olmalı")
            setattr(self, key, [str(item) for item in value])
        self.safety_finalists_total = int(payload.get("safety_finalists_total", 0))
        self.safety_finalists_passed = int(payload.get("safety_finalists_passed", 0))
        self.law_effects = payload.get("law_effects")
        elapsed = payload.get("elapsed_s", 0.0)
        elapsed_value = _finite(elapsed)
        if elapsed_value is None or elapsed_value < 0.0:
            raise ValueError(f"w12_state.json elapsed_s geçersiz: {elapsed!r}")
        self.elapsed_before_s = float(elapsed_value)
        stopped = payload.get("stopped_reason", "")
        if not isinstance(stopped, str):
            raise TypeError("w12_state.json stopped_reason metin olmalı")
        self.stopped_reason = stopped
        if stopped in (STOP_COMPLETED, STOP_BASE_FAILED):
            self.already_finished = True
        else:
            # Terminal olmayan duruş (ör. time_budget) taze bütçeyle sürer.
            self.stopped_reason = ""

    # -------------------------------------------------------------- olay / zaman

    def _elapsed_now(self) -> float:
        """Bu çağrının başlangıcından itibaren geçen süre + önceki çağrılar."""
        return float(self.elapsed_before_s + (time.perf_counter() - self._call_t0))

    def _emit(self, event: str, payload: dict[str, Any]) -> None:
        """``w12_events.jsonl`` olayı yazar (tüm değerler metin; score_version dâhil)."""
        body = {str(key): str(value) for key, value in payload.items()}
        body.setdefault("score_version", SCORE_VERSION)
        body.setdefault("strategy", W12_STRATEGY)
        try:
            append_event(self.events_path, event, body)
        except OSError:
            pass  # olay günlüğü yazılamazsa döngü durmaz

    # -------------------------------------------------------------- state / rapor

    def _champion_summary(self, *, include_defs: bool) -> dict[str, Any]:
        """Rapor/state için şampiyon özeti (``include_defs`` tam tanımları ekler)."""
        champion = self.champion
        summary: dict[str, Any] = {
            "generation": int(champion.get("generation", 0)),
            "origin": champion.get("origin", "base"),
            "candidate_id": champion.get("candidate_id"),
            "fingerprint": champion.get("fingerprint"),
            "aircraft_id": (
                champion["aircraft_def"].get("aircraft_id")
                if isinstance(champion.get("aircraft_def"), Mapping)
                else None
            ),
            "empty_kg": champion.get("empty_kg"),
            "genes": _json_clone(champion.get("genes")),
            "x": _json_clone(champion.get("x")),
            "autopilot_method": champion.get("autopilot_method"),
            "eval": _json_clone(champion.get("eval")),
            "eval_generation": champion.get("eval_generation"),
            "confirm": _json_clone(champion.get("confirm")),
            "promoted": bool(champion.get("promoted", False)),
            "promotion_history": _json_clone(champion.get("promotion_history") or []),
        }
        if include_defs:
            summary["aircraft_def"] = _json_clone(champion.get("aircraft_def"))
            summary["autopilot_def"] = _json_clone(champion.get("autopilot_def"))
        return summary

    def _archive_summary(self) -> list[dict[str, Any]]:
        """Rapor için arşiv özeti (tanımlar dâhil değil; tam arşiv state'te)."""
        return [
            {
                "fingerprint": entry.get("fingerprint"),
                "gen": entry.get("gen"),
                "genes": _json_clone(entry.get("genes")),
                "x": _json_clone(entry.get("x")),
                "eval_full_rate": entry.get("eval_full_rate"),
                "fuel_per_nm_kg": entry.get("fuel_per_nm_kg"),
                "empty_kg": entry.get("empty_kg"),
                "promoted": bool(entry.get("promoted", False)),
                "score": entry.get("score"),
            }
            for entry in self.archive
        ]

    def _build_state(self) -> dict[str, Any]:
        """``w12_state.json`` yükü (tam durum: CMA, arşiv tanımları, şampiyon)."""
        return {
            "schema": W12_STATE_SCHEMA,
            "schema_version": W12_STATE_SCHEMA_VERSION,
            "strategy": W12_STRATEGY,
            "score_version": SCORE_VERSION,
            "params": self._params(),
            "next_generation": int(self.next_generation),
            "cma": self.cma.to_dict(),
            "archive": _json_clone(self.archive),
            "champion": _json_clone(self.champion),
            "champion_history": _json_clone(self.champion_history),
            "generations": _json_clone(self.generations),
            "errors": _json_clone(self.errors),
            "flights_total": int(self.flights_total),
            "flight_budget": int(self.flight_budget),
            "flight_budget_breakdown": dict(self.budget_breakdown),
            "seen_aircraft_fps": list(self.seen_aircraft_fps),
            "distinct_airframes_flown": list(self.distinct_airframes_flown),
            "safety_finalists_total": int(self.safety_finalists_total),
            "safety_finalists_passed": int(self.safety_finalists_passed),
            "law_effects": _json_clone(self.law_effects),
            "stopped_reason": str(self.stopped_reason),
            "elapsed_s": float(self._elapsed_now()),
            "niches": {
                W12_LAYOUT: {
                    "champion": self._champion_summary(include_defs=False),
                    "archive": self._archive_summary(),
                    "generations": [
                        int(record.get("generation", index))
                        for index, record in enumerate(self.generations)
                    ],
                }
            },
        }

    def _build_report(self) -> dict[str, Any]:
        """``w12_report.json`` yükü (KAPI 3 sayaçları üst düzeyde)."""
        completed = sum(
            1 for record in self.generations if record.get("status") == "ok"
        )
        failed = len(self.generations) - completed
        safety_rate: float | None = None
        if self.safety_finalists_total > 0:
            safety_rate = float(self.safety_finalists_passed) / float(
                self.safety_finalists_total
            )
        champion_summary = self._champion_summary(include_defs=True)
        generation_rows = _json_clone(self.generations)
        return {
            "strategy": W12_STRATEGY,
            "score_version": SCORE_VERSION,
            "schema": W12_REPORT_SCHEMA,
            "params": self._params(),
            "n_planned": int(self.n_generations),
            "completed": int(completed),
            "failed": int(failed),
            "next_generation": int(self.next_generation),
            "resumed": bool(self.resumed),
            "stopped_reason": str(self.stopped_reason),
            "errors": _json_clone(self.errors),
            "safety_pass_rate": safety_rate,
            "safety_finalists": {
                "total": int(self.safety_finalists_total),
                "passed": int(self.safety_finalists_passed),
            },
            "distinct_airframes_flown": len(self.distinct_airframes_flown),
            "distinct_airframe_fingerprints": list(self.distinct_airframes_flown),
            "flights_total": int(self.flights_total),
            "flight_budget": int(self.flight_budget),
            "flight_budget_breakdown": dict(self.budget_breakdown),
            "elapsed_s": float(self._elapsed_now()),
            "champion": champion_summary,
            "champion_history": _json_clone(self.champion_history),
            "archive": self._archive_summary(),
            "niches": {
                W12_LAYOUT: {
                    "champion": self._champion_summary(include_defs=False),
                    "archive": self._archive_summary(),
                    "generations": [
                        int(record.get("generation", index))
                        for index, record in enumerate(self.generations)
                    ],
                }
            },
            "actions_info": ACTIONS_INFO,
            "actions_coverage": {
                "used_for_direction": False,
                "note": (
                    "metrics.actions.ACTION_TABLE yalnız bilgi; w12 döngüsü sabit "
                    "aksiyon tablosunu yön için kullanmaz (plan §5 D3 A4-2)."
                ),
            },
            "generations": generation_rows,
            "state_path": str(self.state_path),
            "report_path": str(self.report_path),
            "events_path": str(self.events_path),
        }

    def _save_state(self) -> None:
        """Durumu atomik yazar (``w12_state.json``)."""
        write_json_or_raise(self.state_path, self._build_state())

    def _write_report(self) -> dict[str, Any]:
        """Raporu kurar, atomik yazar ve döndürür."""
        report = self._build_report()
        write_json_or_raise(self.report_path, report)
        return report

    def _save_all(self) -> None:
        """State + rapor (nesil sonu / hata sonrası)."""
        self._save_state()
        self._write_report()


    # -------------------------------------------------------------- uçuş koşumu

    def _run_config(
        self,
        *,
        stage: str,
        config_id: str,
        out_root: Path,
        generation: int,
        seed: int,
        count: int,
        scenarios: Sequence[Mapping[str, Any]],
        aircraft_def: Mapping[str, Any],
        autopilot_def: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Tek konfigürasyonun slim ``run_generation`` koşumu (hata yutulur, kayda).

        Çağrı imzası: ``run_fn(count, seed, out_root, generation, aircraft_def,
        autopilot_def, use_twin_commands=True, write_telemetry=False,
        write_snapshot=False, screen=False, scenarios=..., workers=...,
        cruise_speedup=..., complete_event=None, failed_event="w12_run_failed",
        error_label="W12 uçuş koşumu")``. Satırlar
        ``<run_dir>/flight_summaries.json`` dosyasından okunur; test dublörü
        özet sözlüğünde ``flight_summaries`` listesi döndürerek dosya yazmadan
        satır verebilir.
        """
        if self._run_fn is None:
            self._run_fn = self._run_fn_arg or _resolve_run_fn(None)
        try:
            summary = self._run_fn(
                count=int(count),
                seed=int(seed),
                out_root=Path(out_root),
                generation=int(generation),
                aircraft_def=copy.deepcopy(dict(aircraft_def)),
                autopilot_def=copy.deepcopy(dict(autopilot_def)),
                use_twin_commands=True,
                write_telemetry=False,
                write_snapshot=False,
                screen=False,
                scenarios=[dict(item) for item in scenarios],
                workers=int(self.workers),
                cruise_speedup=float(self.cruise_speedup),
                complete_event=None,
                failed_event="w12_run_failed",
                error_label="W12 uçuş koşumu",
            )
        except Exception as exc:  # noqa: BLE001 — config hatası nesli düşürmez
            return {
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "rows": [],
                "run_dir": None,
                "wall_s": None,
                "summary": None,
            }
        if not isinstance(summary, dict):
            return {
                "ok": False,
                "error": "run_generation sözlük döndürmedi",
                "rows": [],
                "run_dir": None,
                "wall_s": None,
                "summary": None,
            }
        run_dir = summary.get("run_dir")
        if summary.get("screened_out"):
            return {
                "ok": False,
                "error": (
                    "uçuş koşumu screen kapısında reddedildi "
                    "(w12 koşumları screen=False ile çağrılır)"
                ),
                "rows": [],
                "run_dir": str(run_dir) if run_dir is not None else None,
                "wall_s": _finite(summary.get("wall_s")),
                "summary": None,
            }
        inline_rows = summary.get("flight_summaries")
        if isinstance(inline_rows, list):
            rows = [item for item in inline_rows if isinstance(item, dict)]
        else:
            rows = _read_flight_rows(run_dir) if run_dir else []
        return {
            "ok": True,
            "error": None,
            "rows": rows,
            "run_dir": str(run_dir) if run_dir is not None else None,
            "wall_s": _finite(summary.get("wall_s")),
            "summary": {
                key: summary.get(key)
                for key in ("generation", "count", "seed", "workers", "success_rate", "wall_s")
            },
        }

    # -------------------------------------------------------------- arşiv / katkı

    def _note_flown_airframe(self, fingerprint: str | None) -> None:
        """Uçan gövde parmak izini tekilleştirerek listeye ekler."""
        if (
            isinstance(fingerprint, str)
            and fingerprint
            and fingerprint not in self.distinct_airframes_flown
        ):
            self.distinct_airframes_flown.append(fingerprint)

    def _archive_add(self, entry: Mapping[str, Any]) -> None:
        """Arşive kayıt ekler (parmak izi tekilleştirme; skor küçük iyi; en iyi 24)."""
        fingerprint = entry.get("fingerprint")
        if not isinstance(fingerprint, str) or not fingerprint:
            return
        record = _json_clone(dict(entry))
        for index, existing in enumerate(self.archive):
            if existing.get("fingerprint") != fingerprint:
                continue
            old_score = _finite(existing.get("score"))
            new_score = _finite(record.get("score"))
            if new_score is not None and (old_score is None or new_score < old_score):
                self.archive[index] = record
            elif record.get("promoted") and not existing.get("promoted"):
                merged = dict(existing)
                merged["promoted"] = True
                self.archive[index] = merged
            break
        else:
            self.archive.append(record)

        def _sort_key(item: Mapping[str, Any]) -> tuple[float, str]:
            score = _finite(item.get("score"))
            return (math.inf if score is None else float(score), str(item.get("fingerprint")))

        self.archive.sort(key=_sort_key)
        self.archive = self.archive[:ARCHIVE_MAX]

    def _attribution(
        self,
        *,
        generation: int,
        gen_dir: Path,
        best: Mapping[str, Any],
        champ_rows: Sequence[Mapping[str, Any]],
        eval_scenarios: Sequence[Mapping[str, Any]],
        eval_seed: int,
        timings: dict[str, float],
    ) -> dict[str, Any]:
        """En iyi finalist için gövde/otopilot/birlikte katkı ayrıştırması (1×count ek uçuş).

        D3.1 (adil kıyas): ``autopilot_only`` = şampiyon gövde + adayın sentezli
        AP'si (adil taban) — bu satırlar değerlendirme aşamasında zaten uçuldu
        (``fair_incumbent``), **ek uçuş yok**; yalnız ``airframe_only`` (aday
        gövde + ``DEFAULT_AUTOPILOT_DEF``) için ``count`` uçuş eklenir
        (``flight_budget_breakdown["attribution"] = count``). Bloklar:

        * ``combined`` — aday gövde + aday AP; ``airframe="candidate"``,
          ``autopilot="candidate"``, ``same_autopilot=True``;
        * ``autopilot_only`` — şampiyon gövde + aday AP (fair incumbent satırları
          yeniden kullanılır); ``airframe="champion"``, ``autopilot="candidate"``,
          ``same_autopilot=True``;
        * ``champion`` — şampiyon gövde + şampiyon AP; ``same_autopilot=False``;
        * ``airframe_only`` — aday gövde + varsayılan AP; ``autopilot="default"``,
          ``same_autopilot=False``.

        ``same_autopilot`` = blok adayın sentezli AP'sini mi kullanıyor (combined
        ile aynı otopilot → gövde etkisi izole).
        """
        candidate_id = str(best["candidate_id"])
        self.flight_budget += self.count
        self.budget_breakdown["attribution"] += self.count
        base_autopilot = _default_autopilot_def()
        t_phase = time.perf_counter()
        airframe_run = self._run_config(
            stage="attribution_airframe_only",
            config_id=f"{candidate_id}-airframe-only",
            out_root=gen_dir / "attribution" / "airframe_only",
            generation=generation,
            seed=eval_seed,
            count=self.count,
            scenarios=eval_scenarios,
            aircraft_def=best["aircraft_def"],
            autopilot_def=base_autopilot,
        )
        timings["attribution_s"] += time.perf_counter() - t_phase
        errors: list[str] = []

        def _rows_block(
            rows: Sequence[Mapping[str, Any]],
            *,
            airframe: str,
            autopilot: str,
            same_autopilot: bool,
            safety: Mapping[str, Any] | None = None,
        ) -> dict[str, Any]:
            summary = summarize_rows(rows)
            safety_block = (
                safety
                if safety is not None
                else evaluate_safety(rows, list(champ_rows))
            )
            summary["safety_ok"] = bool(safety_block["ok"])
            summary["vetoes"] = list(safety_block["vetoes"])
            summary["airframe"] = airframe
            summary["autopilot"] = autopilot
            summary["same_autopilot"] = bool(same_autopilot)
            return summary

        airframe_block: dict[str, Any] | None = None
        if airframe_run.get("ok"):
            airframe_rows = list(airframe_run.get("rows") or [])
            self.flights_total += len(airframe_rows)
            airframe_block = _rows_block(
                airframe_rows,
                airframe="candidate",
                autopilot="default",
                same_autopilot=False,
            )
        else:
            message = str(airframe_run.get("error"))
            errors.append(message)
            self.errors.append(
                {
                    "generation": int(generation),
                    "stage": "attribution_airframe_only",
                    "config": candidate_id,
                    "error": message,
                }
            )
        fair_rows = list(best.get("fair_incumbent_rows") or [])
        autopilot_block: dict[str, Any] | None = None
        if fair_rows:
            autopilot_block = _rows_block(
                fair_rows,
                airframe="champion",
                autopilot="candidate",
                same_autopilot=True,
            )
        screening = best.get("screening") or {}
        combined_safety = screening.get("safety") or {}
        combined = dict(best.get("eval_rows_summary") or summarize_rows([]))
        combined["safety_ok"] = bool(combined_safety.get("ok"))
        combined["vetoes"] = list(screening.get("veto_reasons") or [])
        combined["airframe"] = "candidate"
        combined["autopilot"] = "candidate"
        combined["same_autopilot"] = True
        champion_block = summarize_rows(list(champ_rows))
        champion_block["safety_ok"] = True
        champion_block["vetoes"] = []
        champion_block["airframe"] = "champion"
        champion_block["autopilot"] = "champion"
        champion_block["same_autopilot"] = False
        return {
            "candidate_id": candidate_id,
            "baseline": "fair_incumbent_same_autopilot",
            "combined": combined,
            "airframe_only": airframe_block,
            "autopilot_only": autopilot_block,
            "champion": champion_block,
            "errors": errors,
        }

    # -------------------------------------------------------------- onay havuzu

    def _confirm(
        self,
        *,
        generation: int,
        gen_dir: Path,
        selected: Mapping[str, Any],
        champ_def: Mapping[str, Any],
        timings: dict[str, float],
    ) -> tuple[dict[str, Any], bool]:
        """250 çiftlik onay havuzu (+ gerekirse 2. 250 → 500 çift); terfi kararı.

        D3.1 adil kıyas: onay havuzunda aday tarafı = aday gövde + adayın
        sentezli AP'si, şampiyon (taban) tarafı = **şampiyon gövde + adayın
        sentezli AP'si** (aynı otopilot; yalnız gövde farkı). İki taraf da aynı
        250 (ve gerekirse +250) senaryoda CRN ile koşulur; karar
        ``evaluate_promotion`` ile gövde katkısı izole edilerek verilir.
        """
        from scenarios.mission import gen_mission_scenarios

        candidate_id = str(selected["candidate_id"])
        cand_def = selected["aircraft_def"]
        cand_auto = selected["autopilot_def"]
        # W12.12: kendi yasasını taşıyan aday bir gövde + otopilot çiftidir ve
        # şampiyonun kendi çiftiyle yarışır; yasa başka gövdeye uymak zorunda değil.
        own_law = bool((selected.get("law") or {}).get("accepted"))
        champ_auto = self.champion["autopilot_def"] if own_law else cand_auto
        baseline = "champion_pair" if own_law else "fair_incumbent"
        cand_meta = _promotion_meta(cand_def)
        inc_meta = _promotion_meta(champ_def)
        confirm_seed = confirm_seed_for(generation, self.base_seed)
        confirm_seed2 = confirm_seed2_for(generation, self.base_seed)
        pools: list[dict[str, Any]] = []
        flights = 0
        t_phase = time.perf_counter()

        def _pool(stage: str, seed: int, root_name: str) -> dict[str, Any]:
            nonlocal flights
            self.flight_budget += 2 * W12_CONFIRM_PAIRS
            self.budget_breakdown["confirm"] += 2 * W12_CONFIRM_PAIRS
            scenarios = gen_mission_scenarios(W12_CONFIRM_PAIRS, int(seed))
            self._emit(
                "confirm_started",
                {
                    "generation": f"{generation:03d}",
                    "candidate_id": candidate_id,
                    "stage": stage,
                    "seed": str(seed),
                    "n_pairs": str(W12_CONFIRM_PAIRS),
                    "flights": str(2 * W12_CONFIRM_PAIRS),
                    "baseline": baseline,
                },
            )
            cand_run = self._run_config(
                stage=f"{stage}_candidate",
                config_id=f"{candidate_id}-{stage}-candidate",
                out_root=gen_dir / "confirm" / root_name / "candidate",
                generation=generation,
                seed=int(seed),
                count=W12_CONFIRM_PAIRS,
                scenarios=scenarios,
                aircraft_def=cand_def,
                autopilot_def=cand_auto,
            )
            # Taban: şampiyon gövde + adayın otopilotu; adayın kendi yasası varsa
            # şampiyonun kendi otopilotu.
            inc_run = self._run_config(
                stage=f"{stage}_fair_incumbent",
                config_id=f"{candidate_id}-{stage}-fair-incumbent",
                out_root=gen_dir / "confirm" / root_name / "fair_incumbent",
                generation=generation,
                seed=int(seed),
                count=W12_CONFIRM_PAIRS,
                scenarios=scenarios,
                aircraft_def=champ_def,
                autopilot_def=champ_auto,
            )
            if not (cand_run["ok"] and inc_run["ok"]):
                for run, role in (
                    (cand_run, f"{stage}_candidate"),
                    (inc_run, f"{stage}_fair_incumbent"),
                ):
                    if not run["ok"]:
                        self.errors.append(
                            {
                                "generation": int(generation),
                                "stage": f"confirm_{role}",
                                "config": candidate_id,
                                "error": str(run.get("error")),
                            }
                        )
                return {
                    "ok": False,
                    "stage": stage,
                    "seed": int(seed),
                    "candidate_rows": [],
                    "champion_rows": [],
                    "error": str(cand_run.get("error") or inc_run.get("error")),
                }
            flights += len(cand_run["rows"]) + len(inc_run["rows"])
            self.flights_total += len(cand_run["rows"]) + len(inc_run["rows"])
            return {
                "ok": True,
                "stage": stage,
                "seed": int(seed),
                "candidate_rows": list(cand_run["rows"]),
                "champion_rows": list(inc_run["rows"]),
                "error": None,
            }

        def _emit_done(stage: str, seed: int, summary: Mapping[str, Any]) -> None:
            ci = summary.get("fuel_ci95")
            ci_text = (
                f"[{float(ci[0]):+.5f}, {float(ci[1]):+.5f}]" if isinstance(ci, list) else "-"
            )
            self._emit(
                "confirm_done",
                {
                    "generation": f"{generation:03d}",
                    "candidate_id": candidate_id,
                    "stage": stage,
                    "seed": str(seed),
                    "decision": summary.get("decision"),
                    "next_n": summary.get("next_n"),
                    "fuel_delta_kg_per_nm": summary.get("fuel_delta_kg_per_nm"),
                    "fuel_rel_delta": summary.get("fuel_rel_delta"),
                    "fuel_ci95": ci_text,
                    "n_pairs": summary.get("n_pairs"),
                    "veto_reasons": ",".join(summary.get("veto_reasons") or []) or "-",
                },
            )

        reason = ""
        decision_raw = DECISION_HELD
        final_summary: dict[str, Any] | None = None
        pool1 = _pool("confirm250", confirm_seed, "r1")
        if pool1["ok"]:
            res1 = evaluate_promotion(
                pool1["candidate_rows"],
                pool1["champion_rows"],
                candidate_meta=dict(cand_meta),
                incumbent_meta=dict(inc_meta),
            )
            summary1 = _summarize_result(res1)
            pools.append(
                {
                    "stage": "confirm250",
                    "seed": confirm_seed,
                    "baseline": baseline,
                    "result": summary1,
                }
            )
            _emit_done("confirm250", confirm_seed, summary1)
            final_summary = summary1
            decision_raw = str(summary1["decision"])
            if decision_raw == DECISION_NEED_MORE and summary1["next_n"] == 500:
                pool2 = _pool("confirm500", confirm_seed2, "r2")
                if pool2["ok"]:
                    combined_cand = pool1["candidate_rows"] + pool2["candidate_rows"]
                    combined_inc = pool1["champion_rows"] + pool2["champion_rows"]
                    res2 = evaluate_promotion(
                        combined_cand,
                        combined_inc,
                        candidate_meta=dict(cand_meta),
                        incumbent_meta=dict(inc_meta),
                    )
                    summary2 = _summarize_result(res2)
                    pools.append(
                        {
                            "stage": "confirm500",
                            "seed": confirm_seed2,
                            "baseline": baseline,
                            "result": summary2,
                        }
                    )
                    _emit_done("confirm500", confirm_seed2, summary2)
                    final_summary = summary2
                    decision_raw = str(summary2["decision"])
                else:
                    reason = f"ikinci onay havuzu koşulamadı: {pool2.get('error')}"
        else:
            reason = f"onay havuzu koşulamadı: {pool1.get('error')}"
        promoted = decision_raw == DECISION_PROMOTED
        anchor: dict[str, Any] | None = None
        if promoted:
            # W12.8 çapa: KAPI 4 şampiyonu BAŞLANGIÇ uçağıyla kıyaslar; önceki
            # şampiyona göre küçük sapmalar nesiller boyunca birikebilir. Aday
            # aynı 250 senaryoda taban gövde + varsayılan otopilota karşı da
            # güvenlik vetosu almamalıdır.
            self.flight_budget += W12_CONFIRM_PAIRS
            self.budget_breakdown["confirm"] += W12_CONFIRM_PAIRS
            anchor_run = self._run_config(
                stage="confirm250_anchor",
                config_id=f"{candidate_id}-confirm250-anchor",
                out_root=gen_dir / "confirm" / "r1" / "anchor",
                generation=generation,
                seed=int(confirm_seed),
                count=W12_CONFIRM_PAIRS,
                scenarios=gen_mission_scenarios(W12_CONFIRM_PAIRS, int(confirm_seed)),
                aircraft_def=_default_base_aircraft_def(),
                autopilot_def=_default_autopilot_def(),
            )
            if anchor_run["ok"]:
                flights += len(anchor_run["rows"])
                self.flights_total += len(anchor_run["rows"])
                anchor = _summarize_result(
                    evaluate_promotion(pool1["candidate_rows"], list(anchor_run["rows"]))
                )
                promoted = not anchor["veto_reasons"]
                if not promoted:
                    reason = "başlangıç uçağına göre güvenlik vetosu → held: " + ", ".join(
                        anchor["veto_reasons"]
                    )
                self._emit(
                    "confirm_anchor",
                    {
                        "generation": f"{generation:03d}",
                        "candidate_id": candidate_id,
                        "seed": str(confirm_seed),
                        "fuel_rel_delta": anchor.get("fuel_rel_delta"),
                        "n_pairs": anchor.get("n_pairs"),
                        "veto_reasons": ",".join(anchor["veto_reasons"]) or "-",
                    },
                )
            else:
                promoted = False
                reason = f"başlangıç uçağı kıyası koşulamadı: {anchor_run.get('error')}"
                self.errors.append(
                    {
                        "generation": int(generation),
                        "stage": "confirm_anchor",
                        "config": candidate_id,
                        "error": str(anchor_run.get("error")),
                    }
                )
        final_decision = DECISION_PROMOTED if promoted else DECISION_HELD
        if not reason:
            if decision_raw == DECISION_NEED_MORE:
                reason = "500 çiftte karar hâlâ need_more → held (şampiyon korunur)"
            elif decision_raw == DECISION_HELD:
                reason = "onay havuzunda terfi koşulları sağlanmadı (held)"
            else:
                reason = "onay havuzunda yakıt anlamlı iyileşme + güvenlik → promoted"
        timings["confirm_s"] += time.perf_counter() - t_phase
        confirmation = {
            "candidate_id": candidate_id,
            "trigger": "best_promising",
            "baseline": baseline if own_law else "fair_incumbent_same_autopilot",
            "pools": pools,
            "final": final_summary,
            "anchor": anchor,
            "decision": final_decision,
            "raw_decision": decision_raw,
            "flights": int(flights),
            "reason": reason,
        }
        return confirmation, promoted

    # -------------------------------------------------------------- nesil akışı

    def _tune_laws(
        self,
        generation: int,
        base_aircraft: Mapping[str, Any],
        finalists: Sequence[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """En iyi iki finaliste kendi uçuş yasasını arar (W12.12; ``landing_evolution``).

        Verimli gövde ortak yasayla inişte kalabildiği için hedefler güvenliğe
        değil yakıta göre seçilir; kabul için yasanın görülmemiş 100 uçuşta
        güvenli çıkması gerekir. İki finalist yoksa boş yer şampiyonundur.
        """
        from . import landing_evolution as landing

        def fuel_change(item: Mapping[str, Any]) -> float:
            change = _finite((item.get("screening") or {}).get("fuel_rel_delta"))
            return math.inf if change is None else change

        champion = self.champion
        chosen = sorted(
            (
                item
                for item in finalists
                if item["stage"] == STAGE_FLOWN
                and fuel_change(item) < 0.0
                and ((item.get("eval_rows_summary") or {}).get("full_rate") or 0.0)
                >= LAW_MIN_FULL_RATE
            ),
            key=lambda item: (fuel_change(item), int(item["index"])),
        )[:LAW_TARGETS]
        targets = [
            {
                "name": item["candidate_id"],
                "aircraft_def": item["aircraft_def"],
                "autopilot_def": item["autopilot_def"],
                "starts": self._nearest_laws(item["x"]),
            }
            for item in chosen
        ]
        evolved = champion["fingerprint"] != aircraft_fingerprint(base_aircraft)
        if evolved and len(targets) < LAW_TARGETS:
            targets.append(
                {
                    "name": LAW_CHAMPION,
                    "aircraft_def": champion["aircraft_def"],
                    "autopilot_def": champion["autopilot_def"],
                }
            )
        if not targets:
            return None

        def fly(configs: Any, scenarios: Any) -> dict[str, list[dict[str, Any]]]:
            return _prescreen_candidates(
                configs,
                scenarios,
                workers=self.workers,
                cruise_speedup=self.cruise_speedup,
            )

        offset = seed_offset_for(self.base_seed) * LANDING_SEED_OFFSET_STRIDE
        result = landing.evolve_laws(
            targets,
            (base_aircraft, _default_autopilot_def()),
            search_seed=LANDING_SELECT_SEED_BASE + generation + offset,
            verify_seed=LANDING_VERIFY_SEED_BASE + generation + offset,
            fly=fly,
            effects=self.law_effects,
        )
        self.law_effects = result["effects"]
        for item in chosen:
            law = result["laws"][item["candidate_id"]]
            item["law"] = law
            if law["accepted"]:
                item["autopilot_def"] = landing.apply_landing_law(
                    item["autopilot_def"], law["law"]
                )
        own = result["laws"].get(LAW_CHAMPION)
        if own and own["accepted"]:
            champion["autopilot_def"] = landing.apply_landing_law(
                champion["autopilot_def"], own["law"]
            )
        self.flights_total += int(result["flights"])
        self.flight_budget += int(result["budget"])
        self.budget_breakdown["landing"] += int(result["budget"])
        if result["infra_reasons"]:
            self.errors.append(
                {
                    "generation": int(generation),
                    "stage": "landing",
                    "config": "landing_law",
                    "error": "; ".join(result["infra_reasons"]),
                }
            )
        for name, law in result["laws"].items():
            fuel = law["fuel_pct"]
            self._emit(
                "landing_law_evolved",
                {
                    "generation": f"{generation:03d}",
                    "airframe": str(name),
                    "accepted": str(law["accepted"]),
                    "full": f"{law['current']['full']}->{law['verify']['full']}",
                    "fuel_pct": "-" if fuel is None else f"{fuel:.3f}",
                    "vetoes": ",".join(law["verify"]["vetoes"]) or "-",
                },
            )
        return result

    def _nearest_laws(self, x: Sequence[float]) -> list[dict[str, float]]:
        """Arşivde ``x``'e en yakın gövdenin uçuş yasası (aramanın ikinci başlangıcı)."""
        from .landing_evolution import landing_law_of

        entries = [
            entry
            for entry in self.archive
            if isinstance(entry.get("autopilot_def"), Mapping) and entry.get("x")
        ]
        if not entries:
            return []
        nearest = min(entries, key=lambda entry: math.dist(entry["x"], x))
        return [landing_law_of(nearest["autopilot_def"])]

    def _run_generation(self, generation: int) -> dict[str, Any]:
        """Tek nesli yürütür ve rapor kaydını döndürür (durumu günceller)."""
        gen_t0 = time.perf_counter()
        eval_seed = eval_seed_for(generation, self.base_seed)
        prescreen_seed = prescreen_seed_for(generation, self.base_seed)
        confirm_seed_for(generation, self.base_seed)  # tohum bandı doğrulaması
        gen_dir = self.root / "artifacts" / "w12" / f"gen_{generation:03d}"
        gen_dir.mkdir(parents=True, exist_ok=True)
        flights_start = self.flights_total
        budget_start = self.flight_budget
        breakdown_start = dict(self.budget_breakdown)
        timings: dict[str, float] = {
            "propose_s": 0.0,
            "screen_s": 0.0,
            "synth_s": 0.0,
            "prescreen_s": 0.0,
            "eval_s": 0.0,
            "fair_incumbent_s": 0.0,
            "attribution_s": 0.0,
            "confirm_s": 0.0,
        }
        self.flight_budget += 5 * self.count
        self.budget_breakdown["base"] += 5 * self.count

        champ_before = self.champion
        champ_def = champ_before["aircraft_def"]
        champ_auto = champ_before["autopilot_def"]
        self._emit(
            "gen_started",
            {
                "generation": f"{generation:03d}",
                "eval_seed": str(eval_seed),
                "prescreen_seed": str(prescreen_seed),
                "count": str(self.count),
                "champion_generation": f"{int(champ_before.get('generation', 0)):03d}",
                "champion_fingerprint": str(champ_before.get("fingerprint", ""))[:16],
            },
        )

        # ---- 1) çekirdek aday genomları (CMA + arşiv + çeşitlilik) ------------
        specs = _sample_candidate_genomes(
            self.cma, self.archive, generation, self.base_seed
        )
        if self._propose_fn is None:
            self._propose_fn = self._propose_fn_arg or _resolve_propose_fn(None)
        if self._screen_fn is None:
            self._screen_fn = self._screen_fn_arg or _resolve_screen_fn(None)
        seen_list = list(self.seen_aircraft_fps)
        seen_set = set(seen_list)
        candidates: list[dict[str, Any]] = []
        if self.guided_pool > 0:
            t_phase = time.perf_counter()
            try:
                guided = _guided_genomes(
                    champ_def,
                    seen_set,
                    derive_seed(self.base_seed, generation, "guided"),
                    pool_size=self.guided_pool,
                    workers=self.workers,
                    history=_prescreen_history(self.generations),
                )
            except Exception as exc:  # noqa: BLE001 — çekirdek 16 adayla sürer, kayda girer
                guided = []
                self.errors.append(
                    {
                        "generation": int(generation),
                        "stage": "guided",
                        "config": "-",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
            for x, fuel in guided:
                specs.append(
                    {
                        "index": len(specs),
                        "source": SOURCE_GUIDED,
                        "x": x,
                        "genes": decode_x(x),
                        "predicted_fuel_per_nm_kg": fuel,
                    }
                )
            timings["guided_s"] = time.perf_counter() - t_phase
            self._emit(
                "guided_sampled",
                {
                    "generation": f"{generation:03d}",
                    "pool": str(self.guided_pool),
                    "selected": str(len(guided)),
                    "wall_s": f"{timings['guided_s']:.2f}",
                },
            )

        for spec in specs:
            index = int(spec["index"])
            candidate_id = f"g{int(generation):03d}-c{index:02d}"
            entry: dict[str, Any] = {
                "candidate_id": candidate_id,
                "index": index,
                "source": spec["source"],
                "x": [float(value) for value in spec["x"]],
                "genes": {key: float(value) for key, value in spec["genes"].items()},
                "synth_seed": synth_seed_for(generation, index, self.base_seed),
                "unique": True,
                "jitter_applied": False,
                "parent_fingerprint": spec.get("parent_fingerprint"),
                "archive_fill": spec.get("archive_fill"),
                "predicted_fuel_per_nm_kg": spec.get("predicted_fuel_per_nm_kg"),
                "stage": "",
                "autopilot_source": None,
                "is_finalist": False,
                "flown": False,
                "promising": False,
            }
            t_phase = time.perf_counter()
            proposal = _propose_candidate(
                self._propose_fn, champ_def, entry["genes"]
            )
            timings["propose_s"] += time.perf_counter() - t_phase
            entry["propose"] = {
                "ok": proposal["ok"],
                "reasons": proposal["reasons"][:6],
                "timing_s": proposal["timing_s"],
                "constraints": proposal["constraints"],
            }
            if not proposal["ok"]:
                entry["stage"] = STAGE_PROPOSE_FAILED
                candidates.append(entry)
                self._emit(
                    "candidate_screened",
                    {
                        "generation": f"{generation:03d}",
                        "candidate_id": candidate_id,
                        "index": str(index),
                        "source": spec["source"],
                        "stage": STAGE_PROPOSE_FAILED,
                        "reason": "; ".join(proposal["reasons"][:3]) or "-",
                        "fingerprint": "-",
                    },
                )
                if proposal.get("raised"):
                    self.errors.append(
                        {
                            "generation": int(generation),
                            "stage": "propose",
                            "config": candidate_id,
                            "error": "; ".join(proposal["reasons"][:2]),
                        }
                    )
                continue

            aircraft_def = proposal["aircraft_def"]
            fingerprint = aircraft_fingerprint(aircraft_def)
            if fingerprint in seen_set:
                # Tohumlu küçük gen jitter'ıyla BİR kez yeniden öner.
                rng_jitter = random.Random(
                    derive_seed(self.base_seed, generation, f"jitter:{index}")
                )
                jittered = np.clip(
                    np.asarray(entry["x"], dtype=float)
                    + np.asarray(
                        [rng_jitter.gauss(0.0, JITTER_SIGMA) for _ in range(CMA_DIM)],
                        dtype=float,
                    ),
                    0.0,
                    1.0,
                )
                x_jitter = [float(value) for value in jittered]
                genes_jitter = decode_x(x_jitter)
                t_phase = time.perf_counter()
                proposal_j = _propose_candidate(
                    self._propose_fn, champ_def, genes_jitter
                )
                timings["propose_s"] += time.perf_counter() - t_phase
                adopted = False
                if proposal_j["ok"]:
                    def_j = proposal_j["aircraft_def"]
                    fp_j = aircraft_fingerprint(def_j)
                    if fp_j not in seen_set:
                        entry["jitter_applied"] = True
                        entry["x"] = x_jitter
                        entry["genes"] = genes_jitter
                        proposal = proposal_j
                        aircraft_def = def_j
                        fingerprint = fp_j
                        entry["propose"] = {
                            "ok": True,
                            "reasons": proposal_j["reasons"][:6],
                            "timing_s": proposal_j["timing_s"],
                            "constraints": proposal_j["constraints"],
                        }
                        adopted = True
                if not adopted:
                    entry["stage"] = STAGE_DUPLICATE
                    entry["unique"] = False
                    entry["fingerprint"] = fingerprint
                    entry["duplicate_of_fingerprint"] = fingerprint
                    candidates.append(entry)
                    self._emit(
                        "candidate_screened",
                        {
                            "generation": f"{generation:03d}",
                            "candidate_id": candidate_id,
                            "index": str(index),
                            "source": spec["source"],
                            "stage": STAGE_DUPLICATE,
                            "reason": "ayni_tanim_parmak_izi (jitter sonrasi da)",
                            "fingerprint": fingerprint[:16],
                        },
                    )
                    continue

            t_phase = time.perf_counter()
            screen = _screen_candidate(self._screen_fn, aircraft_def)
            timings["screen_s"] += time.perf_counter() - t_phase
            entry["fingerprint"] = fingerprint
            entry["empty_kg"] = _definition_empty_kg(aircraft_def)
            entry["screen"] = {
                "ok": screen["ok"],
                "reasons": screen["reasons"][:6],
                "summary": screen["summary"],
                "flight_stability": screen.get("flight_stability"),
            }
            if screen.get("raised"):
                self.errors.append(
                    {
                        "generation": int(generation),
                        "stage": "screen",
                        "config": candidate_id,
                        "error": "; ".join(screen["reasons"][:2]),
                    }
                )
            if not screen["ok"]:
                entry["stage"] = STAGE_SCREEN_FAILED
                candidates.append(entry)
                self._emit(
                    "candidate_screened",
                    {
                        "generation": f"{generation:03d}",
                        "candidate_id": candidate_id,
                        "index": str(index),
                        "source": spec["source"],
                        "stage": STAGE_SCREEN_FAILED,
                        "reason": "; ".join(screen["reasons"][:3]) or "-",
                        "fingerprint": fingerprint[:16],
                    },
                )
                continue
            entry["aircraft_def"] = aircraft_def
            entry["stage"] = "screened"
            seen_set.add(fingerprint)
            seen_list.append(fingerprint)
            candidates.append(entry)
            self._emit(
                "candidate_screened",
                {
                    "generation": f"{generation:03d}",
                    "candidate_id": candidate_id,
                    "index": str(index),
                    "source": spec["source"],
                    "stage": "ok",
                    "reason": "-",
                    "fingerprint": fingerprint[:16],
                    "jitter": str(entry["jitter_applied"]),
                },
            )
        self.seen_aircraft_fps = seen_list

        # ---- 2) sentez — TABAN GÖVDE, nesil başına TEK sentez (W12.2) --------
        # Otopilot aday gövdeye değil TABAN GÖVDEYE (default_aircraft_definition)
        # ayarlanır; screened en az 1 aday varsa nesil başına BİR kez seri
        # çağrılır ve TÜM screened adaylar aynı AP'yi/sentez kaydını paylaşır.
        screened_cands = [
            candidate for candidate in candidates if candidate["stage"] == "screened"
        ]
        base_aircraft = _default_base_aircraft_def()
        base_airframe_fp = aircraft_fingerprint(base_aircraft)
        synth_seed_generation = synth_seed_for(generation, 0, self.base_seed)
        base_autopilot = _default_autopilot_def()
        t_phase = time.perf_counter()
        synth_call_count = 0
        synthesis_result: dict[str, Any] | None = None
        if screened_cands:
            synth_call_count = 1
            synthesis_result = _call_synthesis(
                base_aircraft,
                base_autopilot,
                synth_seed_generation,
                synthesize_fn=self.synthesize_fn,
            )
        timings["synth_s"] = time.perf_counter() - t_phase
        landing_record: dict[str, Any] | None = None
        if (
            self.landing_evolution
            and synthesis_result
            and synthesis_result.get("ok")
            and champ_before["fingerprint"] != aircraft_fingerprint(base_aircraft)
        ):
            # Ortak yasa şampiyonunkidir: adaylar ona yakın gövdelerdir.
            from .landing_evolution import apply_landing_law, landing_law_of

            synthesis_result["autopilot_def"] = apply_landing_law(
                synthesis_result["autopilot_def"], landing_law_of(champ_auto)
            )
        synth_ok = 0
        synth_failed = 0
        shared_synthesis: dict[str, Any] | None = None
        if synthesis_result is not None:
            shared_synthesis = {
                key: synthesis_result[key]
                for key in (
                    "ok",
                    "method",
                    "objective_selected",
                    "objective_stage1",
                    "margins",
                    "reasons",
                    "elapsed_s",
                    "seed",
                    "error",
                )
            }
            if synthesis_result.get("ok"):
                for candidate in screened_cands:
                    candidate["synthesis"] = copy.deepcopy(shared_synthesis)
                    candidate["autopilot_def"] = copy.deepcopy(
                        synthesis_result["autopilot_def"]
                    )
                    candidate["autopilot_method"] = synthesis_result.get("method")
                    candidate["autopilot_source"] = "base_airframe"
                    candidate["stage"] = "synthesized"
                    synth_ok += 1
            else:
                error_text = str(synthesis_result.get("error") or "").strip()
                if not error_text:
                    error_text = "; ".join(
                        str(reason)
                        for reason in (synthesis_result.get("reasons") or [])[:3]
                    ) or "ortak sentez başarısız"
                self.errors.append(
                    {
                        "generation": int(generation),
                        "stage": "synthesis",
                        "config": "base",
                        "error": error_text,
                    }
                )
                for candidate in screened_cands:
                    candidate["synthesis"] = copy.deepcopy(shared_synthesis)
                    candidate["autopilot_source"] = "base_airframe"
                    candidate["stage"] = STAGE_SYNTH_FAILED
                    synth_failed += 1
        synthesis_summary = {
            "autopilot_source": "base_airframe",
            "airframe": "base",
            "airframe_fingerprint": base_airframe_fp,
            "seed": int(synth_seed_generation),
            "calls": int(synth_call_count),
            "eligible": len(screened_cands),
            "ok": int(synth_ok),
            "failed": int(synth_failed),
            "method": (
                synthesis_result.get("method")
                if synthesis_result is not None and synthesis_result.get("ok")
                else None
            ),
            "objective_selected": (
                synthesis_result.get("objective_selected")
                if synthesis_result is not None and synthesis_result.get("ok")
                else None
            ),
            "reasons": (
                list(synthesis_result.get("reasons") or [])[:6]
                if synthesis_result is not None
                else []
            ),
        }
        self._emit(
            "candidates_synthesized",
            {
                "generation": f"{generation:03d}",
                "eligible": str(len(screened_cands)),
                "ok": str(synth_ok),
                "failed": str(synth_failed),
                "airframe": "base",
                "synthesis_airframe_fingerprint": base_airframe_fp,
                "autopilot_source": "base_airframe",
                "synth_seed": str(synth_seed_generation),
                "synth_calls": str(synth_call_count),
                "workers": str(self.synth_workers),
                "wall_s": f"{timings['synth_s']:.2f}",
            },
        )

        # ---- 3) uçuş ön elemesi (tam görev; finalist sırası bu kanıta dayanır) -
        from scenarios.mission import gen_mission_scenarios

        eval_scenarios = gen_mission_scenarios(int(self.count), int(eval_seed))
        # D3.2 sızıntı düzeltmesi + W12.3 iniş uyumlu seçim: ön eleme AYRI tohum
        # havuzundan (prescreen_seed; 1800 + g + 3·ofset) 20'lik havuz üretilir ve
        # sabit 12 senaryo seçilir: grid 0–9 + MC 12,17. Eval havuzunun ilk 4'ü
        # DEĞİL; count'tan bağımsız hep 12 senaryo.
        prescreen_pool = gen_mission_scenarios(PRESCREEN_POOL_SIZE, int(prescreen_seed))
        prescreen_scenarios = [
            copy.deepcopy(prescreen_pool[int(index)])
            for index in PRESCREEN_SCENARIO_INDICES
            if 0 <= int(index) < len(prescreen_pool)
        ]
        synthesized_cands = [
            candidate for candidate in candidates if candidate["stage"] == "synthesized"
        ]
        prescreen_full_total = 0
        prescreen_flights_total = 0
        if synthesized_cands and prescreen_scenarios:
            self.flight_budget += len(synthesized_cands) * len(prescreen_scenarios)
            self.budget_breakdown["prescreen"] += len(synthesized_cands) * len(
                prescreen_scenarios
            )
            prescreen_configs = [
                {
                    "candidate_id": candidate["candidate_id"],
                    "aircraft_def": candidate["aircraft_def"],
                    "autopilot_def": candidate["autopilot_def"],
                }
                for candidate in synthesized_cands
            ]
            if self._prescreen_fn is None:
                if self._prescreen_fn_arg is not None:
                    self._prescreen_fn = self._prescreen_fn_arg
                else:

                    def _default_prescreen(
                        configs: Sequence[Mapping[str, Any]],
                        scenarios: Sequence[Mapping[str, Any]],
                        *,
                        workers: int | None = None,
                    ) -> dict[str, list[dict[str, Any]]]:
                        return _prescreen_candidates(
                            configs,
                            scenarios,
                            workers=workers,
                            cruise_speedup=float(self.cruise_speedup),
                        )

                    self._prescreen_fn = _default_prescreen
            t_phase = time.perf_counter()
            try:
                raw_prescreen = self._prescreen_fn(
                    prescreen_configs, prescreen_scenarios, workers=self.workers
                )
            except Exception as exc:  # noqa: BLE001 — havuz düzeyi hata: kanıt yok, döngü sürer
                raw_prescreen = {}
                self.errors.append(
                    {
                        "generation": int(generation),
                        "stage": "prescreen",
                        "config": "-",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
            timings["prescreen_s"] += time.perf_counter() - t_phase
            for candidate in synthesized_cands:
                rows = (
                    raw_prescreen.get(candidate["candidate_id"])
                    if isinstance(raw_prescreen, Mapping)
                    else None
                )
                rows_list = (
                    [row for row in rows if isinstance(row, Mapping)]
                    if isinstance(rows, list)
                    else []
                )
                self.flights_total += len(rows_list)
                candidate["prescreen"] = _prescreen_record(
                    rows_list, expected_scenarios=len(prescreen_scenarios)
                )
                prescreen_full_total += int(candidate["prescreen"]["full"])
                prescreen_flights_total += int(candidate["prescreen"]["flights"])
        else:
            for candidate in synthesized_cands:
                candidate["prescreen"] = _prescreen_record(
                    [], expected_scenarios=max(1, len(prescreen_scenarios))
                )
        self._emit(
            "candidates_prescreened",
            {
                "generation": f"{generation:03d}",
                "n": str(len(synthesized_cands)),
                "scenarios": str(len(prescreen_scenarios)),
                "pool_size": str(PRESCREEN_POOL_SIZE),
                "indices": ",".join(str(i) for i in PRESCREEN_SCENARIO_INDICES),
                "prescreen_seed": str(prescreen_seed),
                "flights": str(prescreen_flights_total),
                "full": str(prescreen_full_total),
                "budget": str(len(synthesized_cands) * len(prescreen_scenarios)),
                "wall_s": f"{timings['prescreen_s']:.2f}",
            },
        )
        prescreen_record = {
            "candidates": len(synthesized_cands),
            "scenarios": len(prescreen_scenarios),
            "pool_size": int(PRESCREEN_POOL_SIZE),
            "indices": [int(index) for index in PRESCREEN_SCENARIO_INDICES],
            "seed": int(prescreen_seed),
            "eval_seed": int(eval_seed),
            "scenario_ids": [str(item.get("scenario_id")) for item in prescreen_scenarios],
            "flights": int(prescreen_flights_total),
            "full": int(prescreen_full_total),
            "budget": int(
                self.budget_breakdown["prescreen"] - breakdown_start.get("prescreen", 0)
            ),
        }

        # ---- 4) finalistler (4): önce ön eleme kanıtı, sonra segment objective -
        finalist_cands = _select_finalists(candidates)
        finalist_ids = {candidate["candidate_id"] for candidate in finalist_cands}
        for candidate in candidates:
            if candidate["stage"] == "synthesized":
                if candidate["candidate_id"] in finalist_ids:
                    candidate["is_finalist"] = True
                else:
                    candidate["stage"] = STAGE_NOT_FINALIST

        # ---- 5) değerlendirme uçuşları (aynı eval_seed havuzu; CRN) -----------
        t_phase = time.perf_counter()
        champ_run = self._run_config(
            stage="eval_champion",
            config_id=f"g{int(generation):03d}-champion",
            out_root=gen_dir / "champion",
            generation=generation,
            seed=eval_seed,
            count=self.count,
            scenarios=eval_scenarios,
            aircraft_def=champ_def,
            autopilot_def=champ_auto,
        )
        timings["eval_s"] += time.perf_counter() - t_phase
        champ_rows = list(champ_run["rows"]) if champ_run["ok"] else []
        champ_summary = summarize_rows(champ_rows)
        if champ_run["ok"]:
            self.flights_total += len(champ_rows)
        else:
            self.errors.append(
                {
                    "generation": int(generation),
                    "stage": "eval_champion",
                    "config": f"g{int(generation):03d}-champion",
                    "error": str(champ_run.get("error")),
                }
            )
        if not champ_run["ok"]:
            base_failed = generation == 0
            status = "error"
            error_text = f"şampiyon değerlendirme uçuşu başarısız: {champ_run.get('error')}"
            record = {
                "generation": int(generation),
                "status": status,
                "base_failed": bool(base_failed),
                "eval_seed": int(eval_seed),
                "prescreen_seed": int(prescreen_seed),
                "count": int(self.count),
                "wall_s": round(time.perf_counter() - gen_t0, 3),
                "timings": {key: round(value, 3) for key, value in timings.items()},
                "champion_before": {
                    "generation": int(champ_before.get("generation", 0)),
                    "fingerprint": champ_before.get("fingerprint"),
                    "origin": champ_before.get("origin"),
                },
                "champion_flight": {
                    "ok": False,
                    "error": champ_run.get("error"),
                    "run_dir": champ_run.get("run_dir"),
                    "flights": 0,
                    "summary": champ_summary,
                },
                "candidates": [_candidate_record(item) for item in candidates],
                "counts": _generation_counts(candidates, finalist_cands, synth_ok, synth_failed),
                "prescreen": prescreen_record,
                "autopilot_source": "base_airframe",
                "synthesis": synthesis_summary,
            "landing": landing_record,
                "finalist_ids": [],
                "promising": [],
                "selected_candidate_id": None,
                "confirmation": None,
                "promoted": False,
                "champion_after": {
                    "generation": int(self.champion.get("generation", 0)),
                    "fingerprint": self.champion.get("fingerprint"),
                    "candidate_id": self.champion.get("candidate_id"),
                },
                "attribution": None,
                "cma_after": {
                    "sigma": float(self.cma.sigma),
                    "generation": int(self.cma.generation),
                },
                "archive_size": len(self.archive),
                "flights": int(self.flights_total - flights_start),
                "flight_budget": int(self.flight_budget - budget_start),
                "flight_budget_breakdown": {
                    key: int(self.budget_breakdown[key] - breakdown_start[key])
                    for key in self.budget_breakdown
                },
                "error": error_text,
                "score_version": SCORE_VERSION,
                "strategy": W12_STRATEGY,
            }
            self._emit(
                "gen_completed",
                {
                    "generation": f"{generation:03d}",
                    "status": "error",
                    "wall_s": f"{record['wall_s']:.2f}",
                    "promoted": "False",
                    "candidate_id": "-",
                    "champion_generation": f"{int(self.champion.get('generation', 0)):03d}",
                    "flights": str(record["flights"]),
                    "error": error_text[:200],
                },
            )
            return record

        self._note_flown_airframe(champ_before.get("fingerprint"))
        inc_meta = _promotion_meta(champ_def)
        t_phase = time.perf_counter()
        for candidate in finalist_cands:
            # (1) Aday: aday gövde + adayın sentezli AP'si
            run = self._run_config(
                stage="eval_finalist",
                config_id=str(candidate["candidate_id"]),
                out_root=gen_dir / str(candidate["candidate_id"]),
                generation=generation,
                seed=eval_seed,
                count=self.count,
                scenarios=eval_scenarios,
                aircraft_def=candidate["aircraft_def"],
                autopilot_def=candidate["autopilot_def"],
            )
            candidate["eval_run_dir"] = run.get("run_dir")
            # (2) ADİL taban (D3.1): ŞAMPİYON GÖVDE + ADAYIN SENTEZLİ AP'Sİ —
            #     aynı otopilot, farklı gövde (gövde katkısı izole edilir).
            self.flight_budget += self.count
            self.budget_breakdown["fair_incumbent"] += self.count
            t_fair = time.perf_counter()
            fair_run = self._run_config(
                stage="fair_incumbent",
                config_id=f"{candidate['candidate_id']}-fair-incumbent",
                out_root=gen_dir / "fair_incumbent" / str(candidate["candidate_id"]),
                generation=generation,
                seed=eval_seed,
                count=self.count,
                scenarios=eval_scenarios,
                aircraft_def=champ_def,
                autopilot_def=candidate["autopilot_def"],
            )
            timings["fair_incumbent_s"] += time.perf_counter() - t_fair
            candidate["fair_run_dir"] = fair_run.get("run_dir")
            if not (run["ok"] and fair_run["ok"]):
                candidate["stage"] = STAGE_FLIGHT_ERROR
                error_text = str(
                    run.get("error") if not run["ok"] else fair_run.get("error")
                )
                candidate["eval_error"] = error_text
                candidate["eval_flights"] = 0
                candidate["fair_flights"] = 0
                candidate["eval_rows_summary"] = None
                candidate["fair_incumbent_rows_summary"] = None
                candidate["screening"] = None
                candidate["screening_vs_champion"] = None
                candidate["promising"] = False
                if not run["ok"]:
                    self.errors.append(
                        {
                            "generation": int(generation),
                            "stage": "eval_finalist",
                            "config": candidate["candidate_id"],
                            "error": str(run.get("error")),
                        }
                    )
                if not fair_run["ok"]:
                    self.errors.append(
                        {
                            "generation": int(generation),
                            "stage": "fair_incumbent",
                            "config": candidate["candidate_id"],
                            "error": str(fair_run.get("error")),
                        }
                    )
                continue
            rows = list(run["rows"])
            fair_rows = list(fair_run["rows"])
            self.flights_total += len(rows) + len(fair_rows)
            candidate["stage"] = STAGE_FLOWN
            candidate["flown"] = True
            candidate["flights"] = len(rows)
            candidate["eval_flights"] = len(rows)
            candidate["fair_flights"] = len(fair_rows)
            candidate["fair_incumbent_rows"] = fair_rows
            candidate["eval_rows_summary"] = summarize_rows(rows)
            candidate["fair_incumbent_rows_summary"] = summarize_rows(fair_rows)
            cand_meta = _promotion_meta(candidate["aircraft_def"])
            # (a) ADİL değerlendirme: aynı-otopilot şampiyon gövde tabanına göre
            #     (yakıt deltası/GA/Pareto/güvenlik vetoları; ``screening`` bu).
            result = evaluate_promotion(
                rows,
                fair_rows,
                candidate_meta=dict(cand_meta),
                incumbent_meta=dict(inc_meta),
            )
            summary = _summarize_result(result)
            candidate["screening"] = summary
            candidate["promising"] = _is_promising(summary)
            # (b) Bilgi: gerçek şampiyona (şampiyon gövde + şampiyon AP) göre.
            result_vs_champion = evaluate_promotion(
                rows,
                champ_rows,
                candidate_meta=dict(cand_meta),
                incumbent_meta=dict(inc_meta),
            )
            candidate["screening_vs_champion"] = _summarize_result(result_vs_champion)
            self.safety_finalists_total += 1
            safety_ok = bool(summary["safety"].get("ok")) and not summary["veto_reasons"]
            if safety_ok:
                self.safety_finalists_passed += 1
            self._note_flown_airframe(candidate.get("fingerprint"))
        timings["eval_s"] += time.perf_counter() - t_phase
        self._emit(
            "finalists_flown",
            {
                "generation": f"{generation:03d}",
                "eval_seed": str(eval_seed),
                "finalists": str(len(finalist_cands)),
                "flown": str(sum(1 for item in finalist_cands if item["stage"] == STAGE_FLOWN)),
                "promising": str(sum(1 for item in finalist_cands if item.get("promising"))),
                "flights": str(
                    sum(
                        int(item.get("eval_flights") or 0)
                        + int(item.get("fair_flights") or 0)
                        for item in finalist_cands
                    )
                    + len(champ_rows)
                ),
                "fair_incumbent_flights": str(
                    sum(int(item.get("fair_flights") or 0) for item in finalist_cands)
                ),
                "baseline": "fair_incumbent_same_autopilot",
                "wall_s": f"{timings['eval_s']:.2f}",
            },
        )

        # ---- 5) en iyi finalist (katkı ayrıştırması + onay) -------------------
        promising = [item for item in finalist_cands if item.get("promising")]
        selected = _best_promising(promising)
        best_finalist = selected if selected is not None else _best_finalist(finalist_cands)
        attribution: dict[str, Any] | None = None
        if best_finalist is not None and best_finalist["stage"] == STAGE_FLOWN:
            attribution = self._attribution(
                generation=generation,
                gen_dir=gen_dir,
                best=best_finalist,
                champ_rows=champ_rows,
                eval_scenarios=eval_scenarios,
                eval_seed=eval_seed,
                timings=timings,
            )
            best_finalist["attribution"] = attribution
        for candidate in finalist_cands:
            if candidate is best_finalist:
                continue
            if candidate["stage"] == STAGE_FLOWN:
                combined = dict(candidate.get("eval_rows_summary") or summarize_rows([]))
                screening = candidate.get("screening") or {}
                safety = screening.get("safety") or {}
                combined["safety_ok"] = bool(safety.get("ok"))
                combined["vetoes"] = list(screening.get("veto_reasons") or [])
                combined["airframe"] = "candidate"
                combined["autopilot"] = "candidate"
                combined["same_autopilot"] = True
                candidate["attribution"] = {
                    "combined": combined,
                    "airframe_only": None,
                    "autopilot_only": None,
                    "champion": None,
                }
            else:
                candidate["attribution"] = None

        if self.landing_evolution:
            t_phase = time.perf_counter()
            landing_record = self._tune_laws(generation, base_aircraft, finalist_cands)
            timings["landing_s"] = time.perf_counter() - t_phase
            selected = _best_pair(finalist_cands)

        confirmation: dict[str, Any] | None = None
        promoted = False
        if selected is not None:
            confirmation, promoted = self._confirm(
                generation=generation,
                gen_dir=gen_dir,
                selected=selected,
                champ_def=champ_def,
                timings=timings,
            )
            selected["confirm"] = confirmation
            if best_finalist is not None and best_finalist is not selected:
                best_finalist["confirm"] = None

        # ---- 6) şampiyon / arşiv güncellemesi ---------------------------------
        old_champion = champ_before
        now_summary = summarize_rows(champ_rows)
        if promoted and selected is not None:
            final = (confirmation or {}).get("final") or {}
            history_entry = {
                "generation": int(generation),
                "candidate_id": selected["candidate_id"],
                "decision": DECISION_PROMOTED,
                "fuel_delta_kg_per_nm": final.get("fuel_delta_kg_per_nm"),
                "fuel_rel_delta": final.get("fuel_rel_delta"),
                "fuel_ci95": final.get("fuel_ci95"),
                "n_pairs": final.get("n_pairs"),
                "confirm_seed": int(confirm_seed_for(generation, self.base_seed)),
                "baseline": (confirmation or {}).get("baseline"),
                "score_version": SCORE_VERSION,
            }
            new_champion = {
                "generation": int(generation),
                "origin": "candidate",
                "candidate_id": selected["candidate_id"],
                "fingerprint": aircraft_fingerprint(selected["aircraft_def"]),
                "genes": genes_from_definition(selected["aircraft_def"]),
                "x": [float(value) for value in selected["x"]],
                "empty_kg": _definition_empty_kg(selected["aircraft_def"]),
                "aircraft_def": copy.deepcopy(selected["aircraft_def"]),
                "autopilot_def": copy.deepcopy(selected["autopilot_def"]),
                "autopilot_method": selected.get("autopilot_method"),
                "eval": selected.get("eval_rows_summary"),
                "eval_generation": int(generation),
                "confirm": confirmation,
                "promoted": True,
                "promotion_history": list(old_champion.get("promotion_history") or [])
                + [history_entry],
            }
            self.champion = new_champion
            self.champion_history.append(
                {
                    "generation": int(generation),
                    "event": "promoted",
                    "candidate_id": selected["candidate_id"],
                    "previous_generation": int(old_champion.get("generation", 0)),
                    "previous_fingerprint": old_champion.get("fingerprint"),
                    "fingerprint": new_champion["fingerprint"],
                    "fuel_delta_kg_per_nm": final.get("fuel_delta_kg_per_nm"),
                    "fuel_rel_delta": final.get("fuel_rel_delta"),
                    "fuel_ci95": final.get("fuel_ci95"),
                    "n_pairs": final.get("n_pairs"),
                }
            )
        else:
            updated = dict(old_champion)
            updated["eval"] = now_summary
            updated["eval_generation"] = int(generation)
            self.champion = updated
            self.champion_history.append(
                {
                    "generation": int(generation),
                    "event": "held",
                    "candidate_id": selected["candidate_id"] if selected is not None else None,
                    "champion_generation": int(updated.get("generation", 0)),
                    "champion_fingerprint": updated.get("fingerprint"),
                    "decision": DECISION_HELD,
                }
            )

        # Arşiv: eski şampiyon (terfide) + güvenliği geçen iyi finalistler.
        # D3.1 fitness: finalist olmayan sentez-ok adaylar da ön eleme kalitesi +
        # objective sırasıyla tekil/sürekli değer alır (düz 75 yığılması yok).
        objective_norms, ok_objectives = _objective_norm_ranks(candidates)
        for candidate in candidates:
            index = int(candidate["index"])
            norm = objective_norms.get(index)
            if norm is None and candidate["stage"] == STAGE_SYNTH_FAILED:
                synthesis = candidate.get("synthesis") or {}
                objective = _finite(synthesis.get("objective_selected"))
                if objective is None:
                    objective = _finite(synthesis.get("objective_stage1"))
                if objective is not None and ok_objectives:
                    less = sum(1 for value in ok_objectives if value < float(objective))
                    norm = min(1.0, float(less) / float(len(ok_objectives)))
            candidate["fitness"] = _candidate_fitness(candidate, obj_norm=norm)
        if promoted:
            old_fp = old_champion.get("fingerprint")
            old_genes = old_champion.get("genes") or genes_from_definition(
                old_champion["aircraft_def"]
            )
            old_x = old_champion.get("x") or encode_genes(old_genes)
            old_eval = old_champion.get("eval") or now_summary
            self._archive_add(
                {
                    "fingerprint": old_fp,
                    "genes": old_genes,
                    "x": old_x,
                    "aircraft_def": old_champion["aircraft_def"],
                    "autopilot_def": old_champion["autopilot_def"],
                    "gen": int(old_champion.get("generation", 0)),
                    "eval_full_rate": (old_eval or {}).get("full_rate"),
                    "fuel_per_nm_kg": (old_eval or {}).get("fuel_per_nm_kg"),
                    "empty_kg": old_champion.get("empty_kg"),
                    "promoted": True,
                    "score": 0.0,
                }
            )
        for candidate in finalist_cands:
            screening = candidate.get("screening")
            if candidate["stage"] != STAGE_FLOWN or not isinstance(screening, Mapping):
                continue
            safety = screening.get("safety") or {}
            law = candidate.get("law")
            unsafe = not safety.get("ok") or bool(screening.get("veto_reasons"))
            if not (law["accepted"] or law["current"]["ok"]) if law else unsafe:
                continue
            rows_summary = candidate.get("eval_rows_summary") or {}
            self._archive_add(
                {
                    "fingerprint": candidate.get("fingerprint"),
                    "genes": genes_from_definition(candidate["aircraft_def"]),
                    "x": [float(value) for value in candidate["x"]],
                    "aircraft_def": candidate["aircraft_def"],
                    "autopilot_def": candidate["autopilot_def"],
                    "gen": int(generation),
                    "eval_full_rate": rows_summary.get("full_rate"),
                    "fuel_per_nm_kg": rows_summary.get("fuel_per_nm_kg"),
                    "empty_kg": candidate.get("empty_kg"),
                    "promoted": bool(
                        promoted
                        and selected is not None
                        and candidate["candidate_id"] == selected["candidate_id"]
                    ),
                    "score": candidate.get("fitness"),
                }
            )

        # ---- 7) CMA-ES güncellemesi (yalnız kendi örnekleri) ------------------
        fitness_by_index = {
            int(item["index"]): float(item.get("fitness", W12_FITNESS_PROPOSE_FAILED))
            for item in candidates
        }
        cma_samples = [item for item in candidates if item["source"] == SOURCE_CMA]
        cma_info: dict[str, Any] | None = None
        if len(cma_samples) >= self.cma.mu:
            cma_info = self.cma.tell(
                [[float(value) for value in item["x"]] for item in cma_samples],
                [fitness_by_index[int(item["index"])] for item in cma_samples],
            )

        # ---- 8) olaylar + nesil kaydı ----------------------------------------
        if confirmation is not None:
            final = confirmation.get("final") or {}
            ci = final.get("fuel_ci95")
            ci_text = (
                f"[{float(ci[0]):+.5f}, {float(ci[1]):+.5f}]" if isinstance(ci, list) else "-"
            )
            event_name = "promotion" if promoted else "held"
            self._emit(
                event_name,
                {
                    "generation": f"{generation:03d}",
                    "candidate_id": confirmation.get("candidate_id"),
                    "decision": confirmation.get("decision"),
                    "raw_decision": confirmation.get("raw_decision"),
                    "fuel_delta_kg_per_nm": final.get("fuel_delta_kg_per_nm"),
                    "fuel_rel_delta": final.get("fuel_rel_delta"),
                    "fuel_ci95": ci_text,
                    "n_pairs": final.get("n_pairs"),
                    "veto_reasons": ",".join(final.get("veto_reasons") or []) or "-",
                    "champion_generation": f"{int(self.champion.get('generation', 0)):03d}",
                    "reason": confirmation.get("reason"),
                },
            )
        else:
            best_id = best_finalist["candidate_id"] if best_finalist is not None else "-"
            self._emit(
                "held",
                {
                    "generation": f"{generation:03d}",
                    "candidate_id": best_id,
                    "decision": DECISION_HELD,
                    "raw_decision": "no_promising",
                    "reason": (
                        "umut veren finalist yok (güvenlik vetosu ya da yakıt/Pareto avantajı yok) "
                        "→ onay havuzu koşulmadı; şampiyon korunur"
                    ),
                    "champion_generation": f"{int(self.champion.get('generation', 0)):03d}",
                },
            )

        record = {
            "generation": int(generation),
            "status": "ok",
            "eval_seed": int(eval_seed),
            "prescreen_seed": int(prescreen_seed),
            "count": int(self.count),
            "wall_s": round(time.perf_counter() - gen_t0, 3),
            "timings": {key: round(value, 3) for key, value in timings.items()},
            "champion_before": {
                "generation": int(champ_before.get("generation", 0)),
                "fingerprint": champ_before.get("fingerprint"),
                "origin": champ_before.get("origin"),
            },
            "champion_flight": {
                "ok": True,
                "error": None,
                "run_dir": champ_run.get("run_dir"),
                "flights": len(champ_rows),
                "summary": now_summary,
            },
            "candidates": [_candidate_record(item) for item in candidates],
            "counts": _generation_counts(candidates, finalist_cands, synth_ok, synth_failed),
            "prescreen": prescreen_record,
            "autopilot_source": "base_airframe",
            "synthesis": synthesis_summary,
            "landing": landing_record,
            "finalist_ids": [item["candidate_id"] for item in finalist_cands],
            "promising": [item["candidate_id"] for item in promising],
            "selected_candidate_id": (
                selected["candidate_id"] if selected is not None else None
            ),
            "confirmation": confirmation,
            "promoted": bool(promoted),
            "champion_after": {
                "generation": int(self.champion.get("generation", 0)),
                "fingerprint": self.champion.get("fingerprint"),
                "candidate_id": self.champion.get("candidate_id"),
            },
            "attribution": attribution,
            "cma_after": {
                "sigma": float(self.cma.sigma),
                "generation": int(self.cma.generation),
                "mean": [float(value) for value in self.cma.mean],
                "update": cma_info,
            },
            "archive_size": len(self.archive),
            "flights": int(self.flights_total - flights_start),
            "flight_budget": int(self.flight_budget - budget_start),
            "flight_budget_breakdown": {
                key: int(self.budget_breakdown[key] - breakdown_start[key])
                for key in self.budget_breakdown
            },
            "score_version": SCORE_VERSION,
            "strategy": W12_STRATEGY,
        }
        self._emit(
            "gen_completed",
            {
                "generation": f"{generation:03d}",
                "status": "ok",
                "wall_s": f"{record['wall_s']:.2f}",
                "promoted": str(bool(promoted)),
                "candidate_id": (
                    selected["candidate_id"] if selected is not None else "-"
                ),
                "champion_generation": f"{int(self.champion.get('generation', 0)):03d}",
                "flights": str(record["flights"]),
                "distinct_airframes": str(len(self.distinct_airframes_flown)),
            },
        )
        return record

    # -------------------------------------------------------------- ana dönüş

    def run(self) -> dict[str, Any]:
        """Koşuyu yürütür (resume dâhil), raporu döndürür ve diske yazar."""
        self._call_t0 = time.perf_counter()
        if self.already_finished:
            # Terminal durumdaki state: yeni iş yok; rapor yeniden yazılır.
            report = self._build_report()
            write_json_or_raise(self.report_path, report)
            return report

        stopped = ""
        for generation in range(int(self.next_generation), int(self.n_generations)):
            elapsed_minutes = (time.perf_counter() - self._call_t0) / 60.0
            if self.max_minutes > 0 and elapsed_minutes >= self.max_minutes:
                stopped = STOP_TIME_BUDGET
                break
            try:
                record = self._run_generation(generation)
            except Exception as exc:  # noqa: BLE001 — beklenmedik hata rapora yazılır
                message = f"{type(exc).__name__}: {exc}"
                record = {
                    "generation": int(generation),
                    "status": "error",
                    "base_failed": False,
                    "eval_seed": eval_seed_for(generation, self.base_seed),
                    "prescreen_seed": prescreen_seed_for(generation, self.base_seed),
                    "autopilot_source": "base_airframe",
                    "synthesis": None,
                    "count": int(self.count),
                    "wall_s": 0.0,
                    "timings": {},
                    "candidates": [],
                    "counts": {},
                    "finalist_ids": [],
                    "promising": [],
                    "selected_candidate_id": None,
                    "confirmation": None,
                    "promoted": False,
                    "attribution": None,
                    "error": message,
                    "score_version": SCORE_VERSION,
                    "strategy": W12_STRATEGY,
                }
                self.errors.append(
                    {
                        "generation": int(generation),
                        "stage": "generation",
                        "config": "-",
                        "error": message,
                    }
                )
                self.generations.append(record)
                self.next_generation = int(generation) + 1
                self._emit(
                    "gen_completed",
                    {
                        "generation": f"{generation:03d}",
                        "status": "error",
                        "wall_s": "0.00",
                        "promoted": "False",
                        "candidate_id": "-",
                        "champion_generation": f"{int(self.champion.get('generation', 0)):03d}",
                        "flights": "0",
                        "error": message[:200],
                    },
                )
                self._save_all()
                continue
            self.generations.append(record)
            if record.get("base_failed"):
                stopped = STOP_BASE_FAILED
                if generation == 0:
                    self.next_generation = 0
                break
            self.next_generation = int(generation) + 1
            self._save_all()
        if not stopped:
            stopped = STOP_COMPLETED
        self.stopped_reason = stopped
        self.next_generation = min(max(int(self.next_generation), 0), int(self.n_generations))
        self._save_all()
        completed = sum(1 for item in self.generations if item.get("status") == "ok")
        safety_rate: float | None = None
        if self.safety_finalists_total > 0:
            safety_rate = float(self.safety_finalists_passed) / float(
                self.safety_finalists_total
            )
        self._emit(
            "stopped",
            {
                "stopped_reason": stopped,
                "completed": str(completed),
                "n_planned": str(self.n_generations),
                "next_generation": str(self.next_generation),
                "flights_total": str(self.flights_total),
                "flight_budget": str(self.flight_budget),
                "distinct_airframes_flown": str(len(self.distinct_airframes_flown)),
                "safety_pass_rate": (
                    "-" if safety_rate is None else f"{safety_rate:.4f}"
                ),
                "elapsed_s": f"{self._elapsed_now():.2f}",
            },
        )
        return self._write_report()


# ------------------------------------------------------------------ modül yardımcıları


def _candidate_record(candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Aday kaydının rapora yazılan sözlüğü (tanım/otopilot kopyaları hariç)."""
    return {
        "candidate_id": candidate["candidate_id"],
        "index": int(candidate["index"]),
        "source": candidate["source"],
        "x": [float(value) for value in candidate["x"]],
        "genes": {key: float(value) for key, value in candidate["genes"].items()},
        "synth_seed": int(candidate["synth_seed"]),
        "stage": candidate["stage"],
        "unique": bool(candidate.get("unique", True)),
        "jitter_applied": bool(candidate.get("jitter_applied", False)),
        "fingerprint": candidate.get("fingerprint"),
        "empty_kg": candidate.get("empty_kg"),
        "predicted_fuel_per_nm_kg": candidate.get("predicted_fuel_per_nm_kg"),
        "propose": candidate.get("propose"),
        "screen": candidate.get("screen"),
        "synthesis": candidate.get("synthesis"),
        "prescreen": candidate.get("prescreen"),
        "is_finalist": bool(candidate.get("is_finalist", False)),
        "autopilot_source": candidate.get("autopilot_source"),
        "flown": candidate.get("stage") == STAGE_FLOWN,
        "eval_flights": candidate.get("eval_flights"),
        "fair_flights": candidate.get("fair_flights"),
        "eval_rows_summary": candidate.get("eval_rows_summary"),
        "fair_incumbent_rows_summary": candidate.get("fair_incumbent_rows_summary"),
        "eval_error": candidate.get("eval_error"),
        "screening": candidate.get("screening"),
        "evaluation": candidate.get("screening"),
        "evaluation_vs_champion": candidate.get("screening_vs_champion"),
        "promising": bool(candidate.get("promising", False)),
        "confirm": candidate.get("confirm"),
        "attribution": candidate.get("attribution"),
        "law": candidate.get("law"),
        "fitness": candidate.get("fitness"),
    }


def _generation_counts(
    candidates: Sequence[Mapping[str, Any]],
    finalist_cands: Sequence[Mapping[str, Any]],
    synth_ok: int,
    synth_failed: int,
) -> dict[str, int]:
    """Nesil aday akışı sayaçları (rapor özeti)."""
    stage_counts: dict[str, int] = {}
    for candidate in candidates:
        stage = str(candidate.get("stage", ""))
        stage_counts[stage] = stage_counts.get(stage, 0) + 1
    return {
        "sampled": len(candidates),
        "cma": sum(1 for item in candidates if item["source"] == SOURCE_CMA),
        "archive": sum(1 for item in candidates if item["source"] == SOURCE_ARCHIVE),
        "diversity": sum(1 for item in candidates if item["source"] == SOURCE_DIVERSITY),
        "guided": sum(1 for item in candidates if item["source"] == SOURCE_GUIDED),
        "propose_failed": stage_counts.get(STAGE_PROPOSE_FAILED, 0),
        "duplicate_fingerprint": stage_counts.get(STAGE_DUPLICATE, 0),
        "screen_failed": stage_counts.get(STAGE_SCREEN_FAILED, 0),
        "synthesized_ok": int(synth_ok),
        "synth_failed": int(synth_failed),
        "prescreened": sum(
            1 for item in candidates if isinstance(item.get("prescreen"), Mapping)
        ),
        "not_in_top4": stage_counts.get(STAGE_NOT_FINALIST, 0),
        "finalists": len(finalist_cands),
        "flown": sum(1 for item in finalist_cands if item["stage"] == STAGE_FLOWN),
        "flight_error": sum(1 for item in finalist_cands if item["stage"] == STAGE_FLIGHT_ERROR),
        "jitter_applied": sum(
            1 for item in candidates if item.get("jitter_applied")
        ),
    }


def _best_promising(
    promising: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Umut verenlerin en iyisi: en düşük yakıt deltası, beraberlikte boş kütle, sıra."""
    if not promising:
        return None

    def key(item: Mapping[str, Any]) -> tuple[float, float, int]:
        screening = item.get("screening") or {}
        delta = _finite(screening.get("fuel_delta_kg_per_nm"))
        empty = _finite(item.get("empty_kg"))
        return (
            math.inf if delta is None else float(delta),
            math.inf if empty is None else float(empty),
            int(item["index"]),
        )

    return min(promising, key=key)  # type: ignore[return-value]


def _best_pair(finalists: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Onaya gidecek gövde + otopilot çifti: beklenen yakıt farkı en düşük olan.

    Yasası aranmış finalistte 100 uçuşluk doğrulama belirleyicidir: ne kendi ne
    ortak yasayla güvenli çıkan gövde 250 çiftlik onaya gönderilmez.
    """

    def expected(item: Mapping[str, Any]) -> float:
        change = _finite((item.get("screening") or {}).get("fuel_rel_delta"))
        law = item.get("law")
        if change is None:
            return math.inf
        if law is None:
            return change if item.get("promising") else math.inf
        if law["accepted"]:
            return (1.0 + change) * (1.0 + (law["fuel_pct"] or 0.0) / 100.0) - 1.0
        return change if law["current"]["ok"] else math.inf

    best = min(finalists, key=lambda item: (expected(item), int(item["index"])), default=None)
    return best if best is not None and expected(best) < 0.0 else None


def _best_finalist(
    finalist_cands: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Nesilin en iyi finalisti: umut veren önce, sonra yakıt deltası/boş kütle/sıra."""
    flown = [item for item in finalist_cands if item.get("stage") == STAGE_FLOWN]
    if not flown:
        return None

    def key(item: Mapping[str, Any]) -> tuple[int, float, float, int]:
        screening = item.get("screening") or {}
        delta = _finite(screening.get("fuel_delta_kg_per_nm"))
        empty = _finite(item.get("empty_kg"))
        return (
            0 if item.get("promising") else 1,
            math.inf if delta is None else float(delta),
            math.inf if empty is None else float(empty),
            int(item["index"]),
        )

    return min(flown, key=key)  # type: ignore[return-value]


def _single_run_per_root(func: Callable[..., dict]) -> Callable[..., dict]:
    """Koşuyu (durum okuma dâhil) ``out_root`` klasör kilidi altında yürütür."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        out_root = inspect.signature(func).bind(*args, **kwargs).arguments.get("out_root")
        with run_lock(Path.cwd() if out_root is None else Path(out_root)):
            return func(*args, **kwargs)

    return wrapper


@_single_run_per_root
def run_w12_generations(
    n_generations: int = DEFAULT_N_GENERATIONS,
    count: int = DEFAULT_COUNT,
    base_seed: int = DEFAULT_BASE_SEED,
    max_minutes: float = DEFAULT_MAX_MINUTES,
    out_root: str | Path | None = None,
    *,
    resume: bool = False,
    layout: str | None = W12_LAYOUT,
    workers: int | None = None,
    synth_workers: int | None = None,
    cruise_speedup: float = 1.0,
    propose_fn: Callable[..., dict] | None = None,
    screen_fn: Callable[..., dict] | None = None,
    synthesize_fn: Callable[..., dict] | None = None,
    run_fn: Callable[..., dict] | None = None,
    prescreen_fn: Callable[..., dict[str, list[dict[str, Any]]]] | None = None,
    guided_pool: int | None = None,
    landing_evolution: bool | None = None,
) -> dict[str, Any]:
    """W12 evrim döngüsünü yürütür ve KAPI 3 raporunu döndürür (``w12-v2``).

    Args:
        n_generations: Nesil sayısı (1 …
            ``max_generations_for_seed(base_seed)``; ofset 0'da 67).
        count: Değerlendirme havuzu senaryo sayısı (varsayılan 20: 4 finalist
            + adil taban (fair_incumbent) + şampiyon aynı havuzda; 4×20 + 4×20 +
            20 = 180 değerlendirme uçuşu/nesil).
        base_seed: Tüm tohumların kökü (CMA/elit/çeşitlilik/jitter buradan
            türetilir; tohum ofseti ``base_seed mod 43``: sentez
            ``1000+g+10·ofset``, değerlendirme ``1500+g+5·ofset``, ön eleme
            ``1800+g+3·ofset``, onay ``5000+15g+2·ofset``; 43 → ofset 0).
        max_minutes: Duvar süresi bütçesi (dakika; nesil sınırında denetlenir;
            ``<= 0`` sınırsız). Sayaç bu çağrının başından işler.
        out_root: Çıktı kökü (``w12_state.json``, ``w12_report.json``,
            ``w12_events.jsonl``, ``artifacts/w12/...``); ``None`` = geçerli dizin.
        resume: ``True`` → ``<root>/w12_state.json``'dan devam; state yoksa
            ``FileNotFoundError``, bozuksa ``ValueError``; state parametreleri
            (n_generations, count, base_seed, max_minutes, layout,
            cruise_speedup) çağrı argümanlarına üstündür.
        layout: Aile nişi; D3'te yalnız ``"conventional"`` (ya da ``None`` →
            ``"conventional"``); başka değer ``ValueError``.
        workers: Uçuş işçi sayısı (``None`` → ``resolve_workers()``: EVO_WORKERS
            ya da ``max(1, cpu−4)``).
        synth_workers: Geriye uyum (W12.2): sentez taban gövde için nesil
            başına TEK ve seridir (ana süreç); bu parametre yalnız aralık
            doğrulaması için kabul edilir, sentezde kullanılmaz. Varsayılan
            ``resolve_synth_workers()`` (1…8) yalnız state/raporda bilgi olarak
            durur.
        cruise_speedup: SEYIR fazı sıkıştırma çarpanı (> 0; tüm uçuş koşumlarına).
        propose_fn / screen_fn / synthesize_fn / run_fn: Test enjeksiyonu için
            isteğe bağlı fonksiyonlar (``None`` → gerçek A3/A2/run0 fonksiyonları;
            ``synthesize_fn`` verilirse nesil başına tek sentez çağrısında
            kullanılır, seri koşar).
        prescreen_fn: Uçuş ön elemesi enjeksiyonu:
            ``prescreen_fn(configs, scenarios, *, workers) -> {candidate_id:
            [row, ...]}`` (``configs``: ``[{candidate_id, aircraft_def,
            autopilot_def}]``; ``scenarios``: AYRI ön eleme havuzundan
            ``PRESCREEN_SCENARIOS`` = **12 senaryo** (W12.3):
            ``pool = gen_mission_scenarios(PRESCREEN_POOL_SIZE=20,
            prescreen_seed_for(g, base_seed))``, ardından
            ``[pool[i] for i in PRESCREEN_SCENARIO_INDICES]`` (indeksler
            0–9,12,17: grid 0–9 + MC 12,17); ``prescreen_seed = 1800 + g +
            3·offset``; değerlendirme havuzundan (``eval_seed``) bağımsız).
            Verilirse gerçek
            ``multiprocessing.Pool`` + JSBSim uçuşları açılmaz. Varsayılan
            ``_prescreen_candidates`` (``worker_entry`` ile tam görev slim
            uçuşları; işçi sayısı = ``workers``).

        landing_evolution: İniş yasası evrimi (W12.9). Verilmezse yalnız gerçek
            sentez ve gerçek uçuşla açıktır (enjekte edilmiş işlevlerde kapalı).
        guided_pool: AeroSandbox yönlendirmesinin öneri havuzu (W12.8; 0 kapalı).
            ``None`` → ``GUIDED_POOL``; ``propose_fn`` enjekte edilmişse 0.
            ``resume``'da state'teki değer geçerlidir.

    Returns:
        Rapor sözlüğü (``w12_report.json`` ile aynı): ``strategy="w12"``,
        ``score_version="w12-v2"``, ``completed``, ``errors``,
        ``safety_pass_rate``, ``distinct_airframes_flown``, ``flights_total``,
        ``flight_budget``, ``elapsed_s``, ``stopped_reason``, ``champion``,
        ``generations``, ``niches``, ... .

    Raises:
        ValueError: Parametreler geçersizse (n/count/base_seed/workers/layout/
            cruise_speedup/tohum bandı) ya da ``resume`` state'i bozuksa.
        FileNotFoundError: ``resume=True`` ama ``w12_state.json`` yoksa.
    """
    root = Path.cwd() if out_root is None else Path(out_root)
    if resume:
        # State'ten gelen parametreler kullanılacak; yalnız kaynak/çalışma
        # ayarları (workers, synth_workers, enjeksiyonlar) bu çağrıdan gelir.
        try:
            probe = _W12Loop(
                root=root,
                n_generations=1,
                count=1,
                base_seed=0,
                max_minutes=0.0,
                layout=W12_LAYOUT,
                workers=1,
                synth_workers=1,
                cruise_speedup=1.0,
                propose_fn=propose_fn,
                screen_fn=screen_fn,
                synthesize_fn=synthesize_fn,
                run_fn=run_fn,
                prescreen_fn=prescreen_fn,
                resume=True,
            )
        except FileNotFoundError:
            raise
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"w12_state.json okunamadı/bozuk ({root / W12_STATE_FILENAME}): {exc}"
            ) from exc
        probe.workers = resolve_workers(workers)
        probe.synth_workers = resolve_synth_workers(synth_workers)
        return probe.run()

    if isinstance(n_generations, bool) or not isinstance(n_generations, int):
        raise TypeError(f"n_generations tamsayı olmalı: {n_generations!r}")
    if n_generations < 1:
        raise ValueError(f"n_generations en az 1 olmalı (mevcut: {n_generations})")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError(f"count en az 1 olmalı (mevcut: {count!r})")
    base_seed = _validate_base_seed(base_seed)
    seed_limit = max_generations_for_seed(base_seed)
    if n_generations > seed_limit:
        raise ValueError(
            f"n_generations en fazla {seed_limit} olabilir (onay tohum bandı "
            f"5000–5999; base_seed {base_seed} → ofset {seed_offset_for(base_seed)}; "
            f"mevcut: {n_generations})"
        )
    max_minutes_value = float(max_minutes)
    if not math.isfinite(max_minutes_value):
        raise ValueError(f"max_minutes sonlu olmalı: {max_minutes!r}")
    cruise_value = float(cruise_speedup)
    if not math.isfinite(cruise_value) or cruise_value <= 0.0:
        raise ValueError(f"cruise_speedup pozitif olmalı (mevcut: {cruise_speedup!r})")
    layout_value = W12_LAYOUT if layout is None else str(layout)
    if layout_value != W12_LAYOUT:
        raise ValueError(
            f"w12 stratejisinde yalnız {W12_LAYOUT!r} aile (layout) desteklenir; "
            f"gelen: {layout!r} (diğer aileler D3 kapsamı dışı)"
        )
    if landing_evolution is None:
        landing_evolution = synthesize_fn is None and run_fn is None and prescreen_fn is None
    if guided_pool is None:
        guided_pool = GUIDED_POOL if propose_fn is None else 0
    if isinstance(guided_pool, bool) or not isinstance(guided_pool, int) or guided_pool < 0:
        raise ValueError(f"guided_pool negatif olmayan tamsayı olmalı: {guided_pool!r}")
    workers_value = resolve_workers(workers)
    synth_value = resolve_synth_workers(synth_workers)
    loop = _W12Loop(
        root=root,
        n_generations=n_generations,
        count=count,
        base_seed=base_seed,
        max_minutes=max_minutes_value,
        layout=layout_value,
        workers=workers_value,
        synth_workers=synth_value,
        cruise_speedup=cruise_value,
        propose_fn=propose_fn,
        screen_fn=screen_fn,
        synthesize_fn=synthesize_fn,
        run_fn=run_fn,
        prescreen_fn=prescreen_fn,
        guided_pool=guided_pool,
        landing_evolution=landing_evolution,
        resume=False,
    )
    loop._save_state()
    return loop.run()
