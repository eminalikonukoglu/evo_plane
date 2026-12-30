"""W12 D3 A4 — hafif (μ/μ_w, λ)-CMA-ES (numpy; harici paket yok).

W12 evrim döngüsü genom uzayını ([0, 1]^11 normalize kutu) aramak için kullanır:
λ = 8 örnek/gen, μ = 4 seçkin ebeveyn, standart Hansen güncellemesi (rank-μ +
rank-one kovaryans, adım-boyu adaptasyonu, evrim yolu). Örnekleme sonrası
değerler [0, 1] kutusuna kırpılır ve güncelleme kırpılmış (değerlendirilen)
örneklerle yapılır.

Determinizm: rastgelelik çağırandan gelen ``rng`` (``random.Random``) ile
üretilir; sınıfın kendisi tohum tutmaz, böylece aynı tohum + aynı çağrı sırası
birebir aynı örnekleri verir. Tüm durum (mean, sigma, C, pc, ps, generation)
``to_dict`` / ``from_dict`` ile JSON'a yazılıp okunabilir (resume için).

Kod sahipliği: A4 (``orchestrator/*``).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

__all__ = [
    "CMA_DIM",
    "CMA_LAMBDA",
    "CMA_MU",
    "CMA_SIGMA0",
    "CMA_SIGMA_MAX",
    "CMA_SIGMA_MIN",
    "W12CmaEs",
]

CMA_DIM: int = 11
#: Genom boyutu (A3 ``GENE_KEYS``: 11 gen; W12.9 motor itkisi).

CMA_LAMBDA: int = 8
#: Nesil başına CMA örnek sayısı (16 adayın 8'i).

CMA_MU: int = 4
#: Güncellemede kullanılan seçkin ebeveyn sayısı (λ // 2).

CMA_SIGMA0: float = 0.25
#: Başlangıç adım büyüklüğü (normalize [0, 1] kutuda).

CMA_SIGMA_MIN: float = 1e-4
CMA_SIGMA_MAX: float = 1.0
#: Sayısal taşmaya karşı adım büyüklüğü kırpımı.

_EIG_FLOOR: float = 1e-20
#: Kovaryans özdeğer tabanı (pozitif tanımlılık sayısal koruması).


def _as_vector(value: Any, dim: int, name: str) -> np.ndarray:
    """JSON listesini ``dim`` uzunluklu sonlu float vektörüne çevirir."""
    array = np.asarray(value, dtype=float)
    if array.ndim != 1 or array.shape[0] != dim:
        raise ValueError(f"CMA durumu: {name} {dim} elemanlı vektör olmalı")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"CMA durumu: {name} sonlu olmayan değer taşıyor")
    return array


def _as_matrix(value: Any, dim: int, name: str) -> np.ndarray:
    """JSON listesini ``dim × dim`` sonlu float matrisine çevirir."""
    array = np.asarray(value, dtype=float)
    if array.shape != (dim, dim):
        raise ValueError(f"CMA durumu: {name} {dim}×{dim} matris olmalı")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"CMA durumu: {name} sonlu olmayan değer taşıyor")
    return array


class W12CmaEs:
    """(μ/μ_w, λ)-CMA-ES durumu (numpy; saf güncelleme, tohum çağıranda).

    Args:
        mean: Başlangıç ortalaması (boyut ``dim``; genelde ``[0, 1]^dim``).
        sigma: Başlangıç adım büyüklüğü (> 0; varsayılan ``CMA_SIGMA0``).
        c: Başlangıç kovaryans matrisi (varsayılan birim matris).
        pc: Rank-one evrim yolu (varsayılan sıfır vektör).
        ps: Adım-boyu evrim yolu (varsayılan sıfır vektör).
        generation: Güncelleme sayacı (``h_sig`` için; resume'dan gelir).
        lam: Örnek sayısı λ (varsayılan ``CMA_LAMBDA`` = 8).
        mu: Seçkin ebeveyn sayısı μ (varsayılan ``CMA_MU`` = 4).

    Raises:
        ValueError: Boyut/σ/λ/μ değerleri geçersizse ya da vektör/matris
            şekilleri uyuşmuyorsa.
    """

    def __init__(
        self,
        mean: Sequence[float] | np.ndarray,
        *,
        sigma: float = CMA_SIGMA0,
        c: Any = None,
        pc: Any = None,
        ps: Any = None,
        generation: int = 0,
        lam: int = CMA_LAMBDA,
        mu: int = CMA_MU,
    ) -> None:
        self.mean = np.asarray(mean, dtype=float).reshape(-1).copy()
        self.dim = int(self.mean.shape[0])
        if self.dim < 1:
            raise ValueError("CMA: boyut en az 1 olmalı")
        if not np.all(np.isfinite(self.mean)):
            raise ValueError("CMA: mean sonlu olmalı")
        sigma_value = float(sigma)
        if not math.isfinite(sigma_value) or sigma_value <= 0.0:
            raise ValueError(f"CMA: sigma pozitif sonlu olmalı (mevcut: {sigma!r})")
        self.sigma = sigma_value
        self.lam = int(lam)
        self.mu = int(mu)
        if self.lam < 2 or not (1 <= self.mu <= self.lam):
            raise ValueError(f"CMA: λ≥2 ve 1≤μ≤λ olmalı (λ={lam}, μ={mu})")
        self.C = (
            np.eye(self.dim, dtype=float)
            if c is None
            else _as_matrix(c, self.dim, "C").copy()
        )
        self.pc = (
            np.zeros(self.dim, dtype=float)
            if pc is None
            else _as_vector(pc, self.dim, "pc").copy()
        )
        self.ps = (
            np.zeros(self.dim, dtype=float)
            if ps is None
            else _as_vector(ps, self.dim, "ps").copy()
        )
        if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
            raise ValueError(f"CMA: generation negatif olmayan tamsayı olmalı: {generation!r}")
        self.generation = int(generation)

        # Hansen (μ/μ_w, λ) varsayılan parametreleri.
        raw_weights = [
            math.log(self.mu + 0.5) - math.log(index + 1) for index in range(self.mu)
        ]
        weight_sum = float(sum(raw_weights))
        self.weights = np.asarray(
            [weight / weight_sum for weight in raw_weights], dtype=float
        )
        self.mu_eff = float(1.0 / np.sum(np.square(self.weights)))
        dim = float(self.dim)
        self.cc = (4.0 + self.mu_eff / dim) / (dim + 4.0 + 2.0 * self.mu_eff / dim)
        self.cs = (self.mu_eff + 2.0) / (dim + self.mu_eff + 5.0)
        self.c1 = 2.0 / ((dim + 1.3) ** 2 + self.mu_eff)
        self.cmu = min(
            1.0 - self.c1,
            2.0
            * (self.mu_eff - 2.0 + 1.0 / self.mu_eff)
            / ((dim + 2.0) ** 2 + self.mu_eff),
        )
        self.damps = (
            1.0
            + 2.0 * max(0.0, math.sqrt((self.mu_eff - 1.0) / (dim + 1.0)) - 1.0)
            + self.cs
        )
        self.chi_n = math.sqrt(dim) * (1.0 - 1.0 / (4.0 * dim) + 1.0 / (21.0 * dim * dim))
        self._eig: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

    # ------------------------------------------------------------------ özdeğer

    def _eigen(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``C = B diag(D²) Bᵀ`` ayrışımı ve ``C^{-1/2}`` (önbellekli).

        Returns:
            ``(B, D, C_inv_sqrt)``; ``D`` özdeğerlerin karekökü (taban pozitif).
        """
        if self._eig is None:
            symmetric = 0.5 * (self.C + self.C.T)
            eigenvalues, eigenvectors = np.linalg.eigh(symmetric)
            eigenvalues = np.maximum(eigenvalues, _EIG_FLOOR)
            lengths = np.sqrt(eigenvalues)
            inv_sqrt = (eigenvectors * (1.0 / lengths)) @ eigenvectors.T
            self._eig = (eigenvectors, lengths, inv_sqrt)
        return self._eig

    # ------------------------------------------------------------------ örnekleme

    def sample(self, rng: Any, n: int = 1) -> list[list[float]]:
        """Dağılımdan ``n`` örnek çeker ve ``[0, 1]^dim`` kutusuna kırpar.

        Args:
            rng: ``gauss(0, 1)`` metodu olan tohumlu üreteç (``random.Random``).
            n: Örnek sayısı (≥ 0).

        Returns:
            ``n`` adet ``dim`` elemanlı liste (değerler [0, 1] içinde).
        """
        eigenvectors, lengths, _inv_sqrt = self._eigen()
        count = int(n)
        if count < 0:
            raise ValueError(f"CMA: örnek sayısı negatif olamaz: {n!r}")
        samples: list[list[float]] = []
        for _ in range(count):
            z = np.asarray(
                [float(rng.gauss(0.0, 1.0)) for _ in range(self.dim)], dtype=float
            )
            raw = self.mean + self.sigma * (eigenvectors @ (lengths * z))
            clipped = np.clip(raw, 0.0, 1.0)
            samples.append([float(value) for value in clipped])
        return samples

    def ask(self, rng: Any) -> list[list[float]]:
        """λ = ``self.lam`` örnek (CMA adayları)."""
        return self.sample(rng, self.lam)

    # ------------------------------------------------------------------ güncelleme

    def tell(self, xs: Sequence[Sequence[float]], fitnesses: Sequence[float]) -> dict[str, Any]:
        """Örnekleri ve uygunluk değerlerini CMA-ES güncellemesine sokar (küçük iyi).

        Args:
            xs: λ adet örnek (``dim`` elemanlı; [0, 1] kırpılmış değerlendirilen
                genomlar).
            fitnesses: Aynı sırada uygunluk değerleri (küçük iyi; eşitlikte
                örnek sırası korunur).

        Returns:
            Güncelleme özeti: ``{"sigma", "norm_ps", "hsig", "generation",
            "mean"}``.

        Raises:
            ValueError: Örnek/uygunluk sayıları uyuşmuyor ya da geçersizse.
        """
        if len(xs) != len(fitnesses):
            raise ValueError(
                f"CMA tell: örnek ({len(xs)}) ve uygunluk ({len(fitnesses)}) sayıları eşit olmalı"
            )
        if len(xs) < self.mu:
            raise ValueError(f"CMA tell: en az μ={self.mu} örnek gerekli (mevcut: {len(xs)})")
        matrix = np.asarray(
            [[float(value) for value in row] for row in xs], dtype=float
        )
        if matrix.shape != (len(xs), self.dim):
            raise ValueError(
                f"CMA tell: örnekler {len(xs)}×{self.dim} olmalı (gelen: {matrix.shape})"
            )
        if not np.all(np.isfinite(matrix)):
            raise ValueError("CMA tell: örneklerde sonlu olmayan değer var")
        values: list[float] = []
        for index, raw in enumerate(fitnesses):
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise TypeError(f"CMA tell: fitness[{index}] sayısal olmalı: {raw!r}")
            number = float(raw)
            if not math.isfinite(number):
                raise ValueError(f"CMA tell: fitness[{index}] sonlu olmalı: {raw!r}")
            values.append(number)
        order = sorted(range(len(xs)), key=lambda i: (values[i], i))
        selected = matrix[order[: self.mu]]
        _eigenvectors, _lengths, inv_sqrt = self._eigen()

        old_mean = self.mean.copy()
        new_mean = np.sum(self.weights[:, None] * selected, axis=0)
        y_w = (new_mean - old_mean) / self.sigma
        dim = float(self.dim)
        c_sqrt = math.sqrt(self.cs * (2.0 - self.cs) * self.mu_eff)
        ps_new = (1.0 - self.cs) * self.ps + c_sqrt * (inv_sqrt @ y_w)
        norm_ps = float(np.linalg.norm(ps_new))
        exponent = 2.0 * (self.generation + 1)
        h_sig = (
            1.0
            if (
                norm_ps
                / math.sqrt(max(1e-12, 1.0 - (1.0 - self.cs) ** exponent))
                / self.chi_n
                < 1.4 + 2.0 / (dim + 1.0)
            )
            else 0.0
        )
        c_c = math.sqrt(self.cc * (2.0 - self.cc) * self.mu_eff)
        pc_new = (1.0 - self.cc) * self.pc + h_sig * c_c * y_w
        # y_i = (x_i − eski_mean) / sigma (seçkin μ örnek)
        ys = (selected - old_mean) / self.sigma
        rank_mu = (ys * self.weights[:, None]).T @ ys
        c_old = 0.5 * (self.C + self.C.T)
        delta_h = (1.0 - h_sig) * self.cc * (2.0 - self.cc) * c_old
        c_new = (
            (1.0 - self.c1 - self.cmu) * c_old
            + self.c1 * (np.outer(pc_new, pc_new) + delta_h)
            + self.cmu * rank_mu
        )
        c_new = 0.5 * (c_new + c_new.T)
        sigma_new = self.sigma * math.exp(
            (self.cs / self.damps) * (norm_ps / self.chi_n - 1.0)
        )
        sigma_new = min(CMA_SIGMA_MAX, max(CMA_SIGMA_MIN, float(sigma_new)))

        self.mean = new_mean
        self.ps = ps_new
        self.pc = pc_new
        self.C = c_new
        self.sigma = sigma_new
        self.generation += 1
        self._eig = None
        return {
            "sigma": float(self.sigma),
            "norm_ps": norm_ps,
            "hsig": h_sig,
            "generation": int(self.generation),
            "mean": [float(value) for value in self.mean],
        }

    # ------------------------------------------------------------------ serileştirme

    def to_dict(self) -> dict[str, Any]:
        """Durumu JSON'a yazılabilir sözlüğe çevirir (resume için tam durum)."""
        return {
            "mean": [float(value) for value in self.mean],
            "sigma": float(self.sigma),
            "C": [[float(value) for value in row] for row in self.C],
            "pc": [float(value) for value in self.pc],
            "ps": [float(value) for value in self.ps],
            "generation": int(self.generation),
            "dim": int(self.dim),
            "lambda": int(self.lam),
            "mu": int(self.mu),
        }

    @classmethod
    def from_dict(cls, data: Any) -> W12CmaEs:
        """``to_dict`` çıktısından durumu geri kurar (bozuk/eksik → ``ValueError``)."""
        if not isinstance(data, dict):
            raise TypeError("CMA durumu: sözlük olmalı")
        for key in ("mean", "sigma", "C", "pc", "ps", "generation"):
            if key not in data:
                raise ValueError(f"CMA durumu: zorunlu alan eksik: {key!r}")
        mean = np.asarray(data["mean"], dtype=float)
        if mean.ndim != 1 or mean.shape[0] < 1:
            raise ValueError("CMA durumu: mean boş olmayan vektör olmalı")
        dim = int(mean.shape[0])
        if "dim" in data:
            declared = data["dim"]
            if isinstance(declared, bool) or not isinstance(declared, int) or declared != dim:
                raise ValueError(
                    f"CMA durumu: dim ({declared!r}) mean uzunluğuyla ({dim}) uyuşmuyor"
                )
        lam = data.get("lambda", CMA_LAMBDA)
        mu = data.get("mu", CMA_MU)
        try:
            return cls(
                mean,
                sigma=data["sigma"],
                c=data["C"],
                pc=data["pc"],
                ps=data["ps"],
                generation=data["generation"],
                lam=lam,
                mu=mu,
            )
        except ValueError as exc:
            raise ValueError(f"CMA durumu okunamadı: {exc}") from exc
