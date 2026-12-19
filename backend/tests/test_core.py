"""Unit tests for pure logic: distributions, market maths, validation, ESPN parsing, NL parsing helpers."""
import numpy as np
import pytest

from app.ml import distributions as D
from app.services import market as M
from app.ingestion import validate as V
from app.providers.base import PlayerDTO, PlayerLineDTO, american_to_decimal, parse_american
from app.services.assistant import find_stat


# --------------------------------------------------------------- distributions
def test_count_dist_poisson_when_not_overdispersed():
    d = D.count_dist(10.0, 10.0)
    assert abs(d.mean() - 10.0) < 1e-6


def test_count_dist_negative_binomial_variance():
    d = D.count_dist(10.0, 25.0)
    assert abs(d.mean() - 10.0) < 1e-6 and abs(d.var() - 25.0) < 1e-6


def test_prob_at_least_monotone_and_interval_contains_mean():
    d = D.count_dist(20.0, 40.0)
    ps = [D.prob_at_least(d, k) for k in (10, 15, 20, 25, 30)]
    assert all(a >= b for a, b in zip(ps, ps[1:]))
    lo, hi = D.interval(d, 0.8)
    assert lo < 20 < hi


def test_copula_sum_mean_is_sum_of_means():
    corr = np.array([[1, 0.3], [0.3, 1.0]])
    s = D.copula_sum([20.0, 6.0], [40.0, 9.0], corr, n=40000)
    assert abs(s.mean() - 26.0) < 0.3


def test_dixon_coles_matrix_is_probability_distribution():
    m = D.dixon_coles_matrix(1.4, 1.1, rho=-0.05)
    assert abs(m.sum() - 1) < 1e-3 and (m >= 0).all()
    s = D.score_matrix_summary(m)
    assert abs(s["home"] + s["draw"] + s["away"] - 1) < 1e-3


def test_empirical_hit_rates():
    r = D.empirical_hit_rates(np.array([10, 20, 30, np.nan]), "points", 20)
    assert r["20+"] == {"hits": 2, "n": 3, "rate": round(2 / 3, 4)}


# --------------------------------------------------------------- market maths
def test_implied_and_devig_sum_to_one():
    prices = [1.9, 3.6, 4.2]
    assert abs(sum(M.devig_proportional(prices)) - 1) < 1e-9
    assert abs(sum(M.devig_power(prices)) - 1) < 1e-6
    assert M.overround(prices) > 0


def test_american_conversion():
    assert american_to_decimal(150) == pytest.approx(2.5)
    assert american_to_decimal(-200) == pytest.approx(1.5)
    assert parse_american("+150") == 150 and parse_american("EVEN") == 100


def test_calculator_rejects_invalid():
    with pytest.raises((ValueError, ZeroDivisionError)):
        M.calculator([0.5, 2.0])


# --------------------------------------------------------------- validation
def _line(**nba):
    return PlayerLineDTO(player=PlayerDTO(ref="1", name="Test"), team_ref="1", starter=True, did_not_play=False, dnp_reason=None,
                         minutes=36, nba=nba)


def test_validation_accepts_normal_and_rejects_impossible_box_score():
    V.player_line(_line(points=30, ftm=5, fta=6, fgm=11, fga=20), "nba")
    with pytest.raises(V.ValidationError):
        V.player_line(_line(points=30, ftm=40, fta=41), "nba")
    with pytest.raises(V.ValidationError):
        V.player_line(_line(fgm=12, fga=10), "nba")


# --------------------------------------------------------------- NL parsing
@pytest.mark.parametrize("q,stat", [("most consistent rebounders", "rebounds"), ("25+ points", "points"), ("shots on target", "shots_on_target"),
                                    ("arsenal corners", "corners"), ("pts+reb+ast over 30", "pra")])
def test_find_stat(q, stat):
    assert find_stat(q) == stat
