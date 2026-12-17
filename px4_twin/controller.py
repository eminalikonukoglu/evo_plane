"""PX4Twin — PX4 kontrol yasalarının Python ikizi çekirdeği (A5).

plan.md §2 karar 18: Tier-1 eleme kontrolcüsü; şampiyon PX4 kontrol
yasalarının yüksek sadakatli hızlı Python replikası (~1M koşu hızı korunur,
plan.md §10 bütçe tablosu). plan.md §4: gerçek PX4 SITL uçuş başına pahalı
olduğundan Tier-1'de ikiz uçurulur, sınırda kalanlar Tier-2'de gerçek PX4
SITL ile doğrulanır (iki kademeli huni).

Bu modül yalnızca stdlib kullanır; CasADi gerektiren MPC/uyarlamalı
hesaplar ``px4_twin._lazy.require_casadi`` ile tembel yüklenir (plan.md
§2 karar 20).

Hata sözleşmesi: tür ihlalleri ``TypeError``, değer/şema ihlalleri
``ValueError`` (Türkçe mesaj); QA kapısı (A10, plan.md §14.1) bunlara
dayanarak sözleşme testi yazabilir.

Sahiplik: A5 (plan.md §14.1/§14.2) — yazma hakkı yalnızca ``px4_twin/``.
Sözleşme: ``contracts/autopilot_def.schema.json`` v1.0.0 (plan.md §14.3-3);
üretici A5, tüketici A4 (JSBSim Koşumcu) ve A6 (PX4 SITL Katmanı).
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["PX4Twin"]

# Şema dağarcıkları: contracts/autopilot_def.schema.json (family/source enum).
# plan.md §14.4-2 gereği sözleşme değişikliği sürüm artışı ister; bu kümeler
# şemayla birebir tutulur.
_FAMILY_VALUES: frozenset[str] = frozenset({"pid", "lqr", "mpc", "adaptive", "px4_param"})
_SOURCE_VALUES: frozenset[str] = frozenset({"twin", "px4", "candidate"})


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


@dataclass(slots=True)
class PX4Twin:
    """Otopilot adayı: PX4 ikizinin kazanç seti + kontrol yapısı durumu.

    Alan adları ``contracts/autopilot_def.schema.json`` v1.0.0 ile birebir
    eşleşir; şemadaki iç içe ``structure.blocks`` düz ``structure_blocks``
    listesine açılır. Kazanç ve yapı evrilir (plan.md §2 karar 12), bu
    yüzden iki alan da değişebilir (non-frozen) ve varsayılanı boştur.

    Attributes:
        name: Aday kimliği; yarış havuzu içinde benzersiz (şema minLength 1).
        generation: Adayın üretildiği evrim nesli (şema minimum 0).
        family: Kontrolcü ailesi; ikiz/parametre adayları ``px4_param``.
        source: Kaynak: ``twin`` / ``px4`` / ``candidate``.
        gains: Kazanç seti; alan adları aileye göre serbest (ör. mc_roll_p).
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

    def __post_init__(self) -> None:
        """Şemanın temel kısıtlarını doğrular (enum, aralık, tür).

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

    @classmethod
    def from_definition(cls, definition: dict) -> PX4Twin:
        """``autopilot_def`` sözleşme sözlüğünden ikiz kurar (plan.md §14.3-3).

        Zorunlu alanlar (``name``, ``generation``, ``family``, ``source``)
        eksikse ``KeyError`` yakalanıp kurulum ipuçlu Türkçe ``ValueError``
        olarak raporlanır. Opsiyonel ``gains`` değerleri ``float``'a
        zorlanır; ``structure`` verilmişse ``blocks`` zorunludur ve şema
        kısıtları (dizge öğeler, ``minItems: 1``) denetlenir. Şema
        ``additionalProperties`` kısıtı içermediğinden bilinmeyen alanlar
        yoksayılır (ileriye dönük uyumluluk).

        Args:
            definition: Şemaya uygun (veya alt kümesinde zorunlu alanları
                taşıyan) sözleşme sözlüğü.

        Returns:
            PX4Twin: Doğrulanmış ikiz kaydı.

        Raises:
            ValueError: Zorunlu alan eksik ya da bir değer/şema kısıtı
                ihlal edilirse (enum, min 0, minItems).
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
        return cls(
            name=name,
            generation=generation,
            family=family,
            source=source,
            gains=gains_raw,
            structure_blocks=blocks,
        )

    def to_definition(self) -> dict:
        """Sözleşme sözlüğüne çevirir; ``from_definition`` ile gidiş-dönüş birebirdir.

        ``gains`` her zaman yazılır (boş sözlük şemaya uygundur);
        ``structure`` ise yalnızca bloklar doluyken yazılır, çünkü şema
        ``blocks`` için ``minItems: 1`` ister — boş listede alan çıkarılarak
        şema geçerliliği korunur.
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
        return payload

    def step(self, state: dict, dt: float) -> dict:
        """Tek kontrol adımını ilerletir (Faz 4'e kadar bilinçli stub).

        Planlanan zincir anahattı (plan.md §2 karar 12, §11 Faz 4): PX4
        multicopter yığını içten dışa ``mc_rate_control →
        mc_attitude_control → mc_position_control`` bloklarından oluşur;
        dış döngüden içe doğru pozisyon setpoint'i tutum setpoint'ine, o da
        gövde rate setpoint'ine çevrilir. Replika bu blokları ``self.gains``
        kazançlarıyla sırayla çalıştırıp karıştırıcı (mixer) çıkışını üretir;
        ``state`` sözlüğünün alan seti Faz 4'te JSBSim telemetrisiyle
        kilitlenir. Sayısal yapı taşları ``px4_twin.utils`` içindedir.

        Args:
            state: Anlık ikiz durum sözlüğü (alan seti Faz 4'te sabitlenecek).
            dt: Adım süresi (saniye).

        Returns:
            dict: Güncellenmiş durum sözlüğü (Faz 4'te).

        Raises:
            NotImplementedError: Faz 4'e kadar bilinçli stub.
        """
        raise NotImplementedError(
            "Faz 4'te etkinleşir: PX4 rate/position döngülerinin Python replikası "
            "(plan.md §11 Faz 4)"
        )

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
