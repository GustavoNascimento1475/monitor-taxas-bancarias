"""Testes dos helpers de formatação PT-BR e parsing monetário com separador de milhares."""

from __future__ import annotations

import pytest

from app.formatting import fmt_brl, fmt_pt_number, parse_brl_amount


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.500.000,50", 1_500_000.50),
        ("R$ 1.500.000,00", 1_500_000.0),
        ("1,500,000.50", 1_500_000.50),
        ("2500000", 2_500_000.0),
        ("500.000", 500_000.0),
        ("500,000", 500_000.0),
        ("1500000,75", 1_500_000.75),
        ("1500000.75", 1_500_000.75),
        ("10.000,00", 10_000.0),
    ],
)
def test_parse_brl_amount_valid(raw: str, expected: float) -> None:
    assert parse_brl_amount(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["", "   ", "abc", "12abc", "R$ -100", "1..2", ".500", "100,"])
def test_parse_brl_amount_invalid(raw: str) -> None:
    assert parse_brl_amount(raw) is None


def test_fmt_pt_number_and_brl() -> None:
    assert fmt_pt_number(1_500_000.5, decimals=2) == "1.500.000,50"
    assert fmt_brl(1_500_000.5) == "R$ 1.500.000,50"
