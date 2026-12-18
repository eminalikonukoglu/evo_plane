"""``px4_sitl.container`` birim testleri — Docker B planı (admin'siz Tier-2 yolu).

Gerçek Docker çağrısı YAPILMAZ: yalnızca saf mantık (seviye kararı, plan metni
üretimi, klon dizini tercihi) ve exception-safe sözleşme (``container_report``
hiçbir ortamda istisna fırlatmaz, tüm anahtarlar bulunur) sınanır. Böylece
Docker daemon'ı kapalı/olmayan ortamlarda (CI dahil) testler daima geçer.
"""

from __future__ import annotations

from px4_sitl.container import (
    PX4_DEV_IMAGE,
    ContainerLevel,
    container_report,
    container_setup_plan,
    suggested_clone_dir,
)

#: container_report'ın daima bulunması gereken anahtarları (sözleşme).
_REPORT_KEYS: frozenset[str] = frozenset(
    {
        "generated_at",
        "docker_cli",
        "daemon",
        "px4_images",
        "daemon_mem_gib",
        "host_cores",
        "port_plan",
        "clone_dir",
        "level",
        "notes",
    }
)


def test_decide_level_merdiveni_sirali_cikar() -> None:
    """Ham işaretlerden seviye kararı ilk eksik halkada durur (düşükten yükseğe)."""
    from px4_sitl.container import _decide_level

    assert _decide_level(False, False, []) is ContainerLevel.NO_DOCKER
    assert _decide_level(True, False, []) is ContainerLevel.DAEMON_DOWN
    assert _decide_level(True, True, []) is ContainerLevel.IMAGE_NONE
    # Yalnızca DERLEME imajı (px4io/px4-dev:*) seviyeyi yükseltir:
    assert _decide_level(True, True, ["px4io/px4-dev:v1.18.0"]) is (
        ContainerLevel.IMAGE_READY
    )
    # Yardımcı imaj (px4-sitl duman imajı) yükseltmez:
    assert _decide_level(True, True, ["px4io/px4-sitl:latest"]) is (
        ContainerLevel.IMAGE_NONE
    )


def test_setup_plan_bilinmeyen_metin_en_dusuk_seviye() -> None:
    """Bilinmeyen seviye metni ``NO_DOCKER`` gibi davranır (readiness sözleşmesi)."""
    plan = container_setup_plan("TAMAMEN_YANLIS")
    assert len(plan) >= 1
    komutlar = [komut for komut, _ in plan]
    assert any("Docker Desktop" in komut for komut in komutlar)


def test_setup_plan_daemon_down_sadece_baslat_ve_dogrula() -> None:
    """Daemon kapalıysa plan kısa olur: başlat + yeniden tara (pull/kloon yok)."""
    plan = container_setup_plan(ContainerLevel.DAEMON_DOWN)
    komutlar = [komut for komut, _ in plan]
    assert len(komutlar) == 2
    assert any("Docker Desktop" in komut for komut in komutlar)
    assert any("px4_sitl.container" in komut for komut in komutlar)


def test_setup_plan_image_ready_derleme_ve_kosum_var() -> None:
    """IMAGE_READY planı: konteyner içi derleme + port yayınla koşum + smoke."""
    plan = container_setup_plan(ContainerLevel.IMAGE_READY)
    komutlar = [komut for komut, _ in plan]
    derleme = next(komut for komut in komutlar if "make px4_sitl_default" in komut)
    kosum = next(komut for komut in komutlar if "HEADLESS=1" in komut)
    # Konteyner imajı ve mount aynı komutta; port yayını koşum komutunda:
    assert PX4_DEV_IMAGE in derleme and "docker run" in derleme
    assert PX4_DEV_IMAGE in kosum and "14540-14560" in kosum
    # Her adım Türkçe açıklama içerir (boş olmayan ikinci öğe):
    assert all(aciklama.strip() for _, aciklama in plan)


def test_setup_plan_image_none_once_pull() -> None:
    """IMAGE_NONE'da ilk adım imaj çekmedir ve imaj adını taşır."""
    plan = container_setup_plan(ContainerLevel.IMAGE_NONE)
    ilk_komut = plan[0][0]
    assert ilk_komut.startswith("docker pull ")
    assert PX4_DEV_IMAGE in ilk_komut


def test_plan_deterministik_ayni_girdi_ayni_metin() -> None:
    """Aynı seviye → aynı plan (bayt-eşdeğer; determinizm sözleşmesi)."""
    seviye = ContainerLevel.IMAGE_READY
    birinci = container_setup_plan(seviye)
    ikinci = container_setup_plan(seviye.value)
    assert birinci == ikinci


def test_suggested_clone_dir_repo_disinda_user_space() -> None:
    """Klon dizini kullanıcının ana dizinindedir; repoya yazmaz."""
    import os

    dizin = suggested_clone_dir()
    assert os.path.isabs(dizin)
    assert os.path.basename(dizin) == "PX4-Autopilot"
    assert dizin.startswith(os.path.expanduser("~"))


def test_container_report_exception_safe_tam_anahtar() -> None:
    """Tarama hiçbir ortamda istisna fırlatmaz; sözleşme anahtarları tamdır."""
    rapor = container_report()
    assert _REPORT_KEYS <= set(rapor)
    assert rapor["level"] in {seviye.value for seviye in ContainerLevel}
    assert isinstance(rapor["notes"], list) and rapor["notes"]
    assert isinstance(rapor["port_plan"], dict)
    assert set(rapor["port_plan"]) == {"14540", "14550", "14560"}
