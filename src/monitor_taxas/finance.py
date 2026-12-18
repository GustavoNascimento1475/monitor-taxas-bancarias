"""Cálculos financeiros puros de conversão de taxas, spread e simulação de negociação."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

QuoteMode = Literal["am", "aa", "cdi_plus"]


@dataclass(frozen=True)
class SimulationResult:
    """Resultado completo de comparação entre taxa ofertada e taxa-alvo na negociação."""

    principal_brl: float
    term_months: int
    benchmark_annual_pct: float
    offered_rate_aa: float
    offered_rate_am: float
    offered_spread_mult_pct: float
    target_rate_aa: float
    target_rate_am: float
    target_spread_mult_pct: float
    diff_spread_bps: float
    cost_offered_term_brl: float
    cost_target_term_brl: float
    savings_term_brl: float
    savings_annual_brl: float
    pct_cost_reduction: float


def monthly_to_annual(rate_monthly_pct: float) -> float:
    """Converte taxa efetiva mensal (% a.m.) para taxa anual composta (% a.a.)."""
    return ((1.0 + rate_monthly_pct / 100.0) ** 12 - 1.0) * 100.0


def annual_to_monthly(rate_annual_pct: float) -> float:
    """Converte taxa efetiva anual (% a.a.) para taxa mensal equivalente (% a.m.)."""
    base = 1.0 + rate_annual_pct / 100.0
    if base <= 0:
        raise ValueError("Taxa anual deve ser maior que -100%.")
    return (base ** (1.0 / 12.0) - 1.0) * 100.0


def cdi_plus_to_annual(spread_mult_pct: float, benchmark_annual_pct: float) -> float:
    """Calcula taxa anual efetiva (% a.a.) a partir de benchmark anual e spread multiplicativo."""
    return ((1.0 + benchmark_annual_pct / 100.0) * (1.0 + spread_mult_pct / 100.0) - 1.0) * 100.0


def multiplicative_spread(rate_annual_pct: float, benchmark_annual_pct: float) -> float:
    """Calcula o spread multiplicativo: ((1 + r_banco) / (1 + r_bench) - 1) * 100."""
    denom = 1.0 + benchmark_annual_pct / 100.0
    if denom <= 0:
        raise ValueError("Benchmark anual inválido para cálculo de spread multiplicativo.")
    return (((1.0 + rate_annual_pct / 100.0) / denom) - 1.0) * 100.0


def additive_spread(rate_annual_pct: float, benchmark_annual_pct: float) -> float:
    """Calcula o spread aditivo simples em pontos percentuais (r_banco - r_bench)."""
    return rate_annual_pct - benchmark_annual_pct


def spread_to_bps(spread_pct: float) -> float:
    """Converte spread em pontos percentuais para basis points (1 p.p. = 100 bps)."""
    return spread_pct * 100.0


def pct_of_benchmark(rate_annual_pct: float, benchmark_annual_pct: float) -> float | None:
    """Retorna a razão percentual da taxa frente ao benchmark (ex: 135% do CDI)."""
    if benchmark_annual_pct <= 0:
        return None
    return (rate_annual_pct / benchmark_annual_pct) * 100.0


def geometric_annualized_from_daily(
    daily_rates_pct: Sequence[float],
    trading_days: int = 252,
) -> float | None:
    """Anualiza (base 252 d.u.) uma sequência de fatores diários expressos em % a.d."""
    valid = [float(x) for x in daily_rates_pct if x is not None]
    if not valid:
        return None
    acc = 1.0
    for r in valid:
        acc *= 1.0 + r / 100.0
    if acc <= 0:
        return None
    return (acc ** (trading_days / len(valid)) - 1.0) * 100.0


def normalize_quote_to_annual(
    value: float,
    quote_mode: QuoteMode,
    benchmark_annual_pct: float,
) -> float:
    """Converte uma cotação informada em % a.m., % a.a. ou CDI+X% a.a. para % a.a."""
    if quote_mode == "aa":
        return float(value)
    if quote_mode == "am":
        return monthly_to_annual(float(value))
    if quote_mode == "cdi_plus":
        return cdi_plus_to_annual(float(value), float(benchmark_annual_pct))
    raise ValueError(f"Modo de cotação não suportado: {quote_mode}")


def compound_cost_brl(principal_brl: float, rate_annual_pct: float, term_months: int) -> float:
    """Calcula juros totais compostos em R$ para um principal e prazo em meses."""
    if principal_brl < 0 or term_months <= 0:
        raise ValueError("Principal deve ser >= 0 e prazo em meses > 0.")
    factor = (1.0 + rate_annual_pct / 100.0) ** (term_months / 12.0) - 1.0
    return principal_brl * factor


def simulate_negotiation(
    principal_brl: float,
    term_months: int,
    offered_rate_annual_pct: float,
    target_rate_annual_pct: float,
    benchmark_annual_pct: float,
) -> SimulationResult:
    """Simula impacto financeiro em R$ e bps de negociar da taxa ofertada até a taxa-alvo."""
    offered_am = annual_to_monthly(offered_rate_annual_pct)
    target_am = annual_to_monthly(target_rate_annual_pct)
    offered_spread = multiplicative_spread(offered_rate_annual_pct, benchmark_annual_pct)
    target_spread = multiplicative_spread(target_rate_annual_pct, benchmark_annual_pct)

    cost_offered_term = compound_cost_brl(principal_brl, offered_rate_annual_pct, term_months)
    cost_target_term = compound_cost_brl(principal_brl, target_rate_annual_pct, term_months)
    savings_term = cost_offered_term - cost_target_term

    cost_offered_12m = compound_cost_brl(principal_brl, offered_rate_annual_pct, 12)
    cost_target_12m = compound_cost_brl(principal_brl, target_rate_annual_pct, 12)
    savings_annual = cost_offered_12m - cost_target_12m

    pct_reduction = (
        (savings_term / cost_offered_term) * 100.0 if abs(cost_offered_term) > 1e-9 else 0.0
    )

    return SimulationResult(
        principal_brl=float(principal_brl),
        term_months=int(term_months),
        benchmark_annual_pct=float(benchmark_annual_pct),
        offered_rate_aa=float(offered_rate_annual_pct),
        offered_rate_am=float(offered_am),
        offered_spread_mult_pct=float(offered_spread),
        target_rate_aa=float(target_rate_annual_pct),
        target_rate_am=float(target_am),
        target_spread_mult_pct=float(target_spread),
        diff_spread_bps=float(spread_to_bps(offered_spread - target_spread)),
        cost_offered_term_brl=float(cost_offered_term),
        cost_target_term_brl=float(cost_target_term),
        savings_term_brl=float(savings_term),
        savings_annual_brl=float(savings_annual),
        pct_cost_reduction=float(pct_reduction),
    )
