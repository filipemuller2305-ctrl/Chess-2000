"""Glicko-2 (Mark Glickman, "Example of the Glicko-2 system", 2013).

Usado no rating tático: cada primeira tentativa de um puzzle é uma "partida"
contra o puzzle, cujo rating é fixo (o do Lichess, ou uma estimativa pela
trilha nos puzzles locais).

Escala: rating r e desvio RD em pontos de Elo; internamente μ e φ (escala 173,7178).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

SCALE = 173.7178
DEFAULT_RATING = 1500.0
DEFAULT_RD = 350.0
DEFAULT_VOL = 0.06
TAU = 0.5  # restringe a variação da volatilidade (0,3 a 1,2 no artigo)
EPSILON = 0.000001
# Limites do desvio: o mínimo evita que o rating "congele".
MIN_RD = 45.0
MAX_RD = 350.0


@dataclass(frozen=True)
class Rating:
    rating: float = DEFAULT_RATING
    rd: float = DEFAULT_RD
    vol: float = DEFAULT_VOL


@dataclass(frozen=True)
class Result:
    opponent: Rating
    score: float  # 1 vitória, 0 derrota, 0.5 empate


def _g(phi: float) -> float:
    return 1 / math.sqrt(1 + 3 * phi * phi / (math.pi * math.pi))


def _e(mu: float, mu_j: float, phi_j: float) -> float:
    return 1 / (1 + math.exp(-_g(phi_j) * (mu - mu_j)))


def expected_score(player: Rating, opponent: Rating) -> float:
    """Chance de vitória prevista (ex.: de resolver o puzzle)."""
    mu, mu_j = (player.rating - 1500) / SCALE, (opponent.rating - 1500) / SCALE
    return _e(mu, mu_j, opponent.rd / SCALE)


def inflate(player: Rating, periods: float) -> Rating:
    """Aumenta o desvio após `periods` períodos sem jogar (passo 6 do artigo)."""
    if periods <= 0:
        return player
    phi = player.rd / SCALE
    phi = math.sqrt(phi * phi + periods * player.vol * player.vol)
    return Rating(player.rating, min(MAX_RD, phi * SCALE), player.vol)


def _new_volatility(phi: float, sigma: float, delta: float, v: float, tau: float) -> float:
    """Passo 5: algoritmo de Illinois para a nova volatilidade."""
    a = math.log(sigma * sigma)

    def f(x: float) -> float:
        ex = math.exp(x)
        return ex * (delta * delta - phi * phi - v - ex) / (2 * (phi * phi + v + ex) ** 2) - (x - a) / (tau * tau)

    big_a = a
    if delta * delta > phi * phi + v:
        big_b = math.log(delta * delta - phi * phi - v)
    else:
        k = 1
        while f(a - k * tau) < 0:
            k += 1
        big_b = a - k * tau
    f_a, f_b = f(big_a), f(big_b)
    while abs(big_b - big_a) > EPSILON:
        c = big_a + (big_a - big_b) * f_a / (f_b - f_a)
        f_c = f(c)
        if f_c * f_b <= 0:
            big_a, f_a = big_b, f_b
        else:
            f_a /= 2
        big_b, f_b = c, f_c
    return math.exp(big_a / 2)


def update(player: Rating, results: Sequence[Result], tau: float = TAU, clamp: bool = True) -> Rating:
    """Novo rating após um período com `results` (passos 2 a 8 do artigo)."""
    mu = (player.rating - 1500) / SCALE
    phi = player.rd / SCALE
    sigma = player.vol
    if not results:
        return inflate(player, 1)

    v_inv = 0.0
    delta_sum = 0.0
    for r in results:
        mu_j = (r.opponent.rating - 1500) / SCALE
        phi_j = r.opponent.rd / SCALE
        g = _g(phi_j)
        e = _e(mu, mu_j, phi_j)
        v_inv += g * g * e * (1 - e)
        delta_sum += g * (r.score - e)
    v = 1 / v_inv
    delta = v * delta_sum

    sigma2 = _new_volatility(phi, sigma, delta, v, tau)
    phi_star = math.sqrt(phi * phi + sigma2 * sigma2)
    phi2 = 1 / math.sqrt(1 / (phi_star * phi_star) + 1 / v)
    mu2 = mu + phi2 * phi2 * delta_sum

    rd = phi2 * SCALE
    if clamp:
        rd = max(MIN_RD, min(MAX_RD, rd))
    return Rating(mu2 * SCALE + 1500, rd, sigma2)
