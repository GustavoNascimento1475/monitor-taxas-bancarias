"""Testes unitários das fórmulas financeiras puras e do simulador de negociação."""

from __future__ import annotations

import pytest

from monitor_taxas.finance import (
    additive_spread,
    annual_to_monthly,
    cdi_plus_to_annual,
    compound_cost_brl,
    geometric_annualized_from_daily,
    monthly_to_annual,
    multiplicative_spread,
    normalize_quote_to_annual,
    pct_of_benchmark,
    simulate_negotiation,
    spread_to_bps,
)


def test_monthly_annual_roundtrip() -> None:
    aa = monthly_to_annual(1.5)
    assert aa == pytest.approx(19.561817, rel=1e-5)
    am = annual_to_monthly(aa)
    assert am == pytest.approx(1.5, rel=1e-6)


def test_annual_to_monthly_invalid() -> None:
    with pytest.raises(ValueError):
        annual_to_monthly(-100.0)


def test_multiplicative_and_additive_spreads() -> None:
    # (1.20 / 1.1365 - 1) * 100 = 5.5873295%
    sm = multiplicative_spread(20.0, 13.65)
    assert sm == pytest.approx(5.5873295, rel=1e-5)
    sa = additive_spread(20.0, 13.65)
    assert sa == pytest.approx(6.35, rel=1e-6)
    assert spread_to_bps(sm) == pytest.approx(558.73295, rel=1e-5)
    assert cdi_plus_to_annual(sm, 13.65) == pytest.approx(20.0, rel=1e-6)


def test_pct_of_benchmark() -> None:
    assert pct_of_benchmark(18.0, 12.0) == pytest.approx(150.0)
    assert pct_of_benchmark(18.0, 0.0) is None


def test_geometric_annualized_from_daily() -> None:
    # 5 dias úteis com fator diário constante equivalente a 13.65% a.a.
    daily_rate = ((1.1365 ** (1.0 / 252.0)) - 1.0) * 100.0
    aa = geometric_annualized_from_daily([daily_rate] * 5)
    assert aa == pytest.approx(13.65, rel=1e-5)
    assert geometric_annualized_from_daily([]) is None


def test_normalize_quote_to_annual() -> None:
    assert normalize_quote_to_annual(20.0, "aa", 13.65) == pytest.approx(20.0)
    assert normalize_quote_to_annual(1.5, "am", 13.65) == pytest.approx(monthly_to_annual(1.5))
    assert normalize_quote_to_annual(4.0, "cdi_plus", 13.65) == pytest.approx(
        cdi_plus_to_annual(4.0, 13.65)
    )


def test_simulate_negotiation() -> None:
    res = simulate_negotiation(
        principal_brl=1_000_000.0,
        term_months=12,
        offered_rate_annual_pct=24.0,
        target_rate_annual_pct=18.0,
        benchmark_annual_pct=13.65,
    )
    assert res.cost_offered_term_brl == pytest.approx(240_000.0)
    assert res.cost_target_term_brl == pytest.approx(180_000.0)
    assert res.savings_term_brl == pytest.approx(60_000.0)
    assert res.savings_annual_brl == pytest.approx(60_000.0)
    assert res.pct_cost_reduction == pytest.approx(25.0)
    assert res.diff_spread_bps == pytest.approx(
        (res.offered_spread_mult_pct - res.target_spread_mult_pct) * 100.0
    )


def test_compound_cost_invalid() -> None:
    with pytest.raises(ValueError):
        compound_cost_brl(-10.0, 10.0, 12)
    with pytest.raises(ValueError):
        compound_cost_brl(1000.0, 10.0, 0)
