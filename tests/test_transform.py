"""Testes das transformações, normalização de CNPJ8, tiers e alinhamento de janelas."""

from __future__ import annotations

import pandas as pd
import pytest

from monitor_taxas.config import TIER_COOP, TIER_OUTROS, TIER_S1
from monitor_taxas.etl.transform import (
    build_dim_instituicoes,
    build_dim_modalidades,
    build_window_benchmarks,
    clean_taxas_df,
    load_bank_tiers,
)


def test_clean_taxas_preserves_zero_padded_cnpj8_and_deduplicates() -> None:
    raw = pd.DataFrame(
        [
            {
                "InicioPeriodo": "2026-11-23",
                "FimPeriodo": "2026-11-27",
                "codigoSegmento": "2",
                "Segmento": "Pessoa Jurídica",
                "codigoModalidade": "210101",
                "Modalidade": "Capital de giro com prazo até 365 dias - Prefixado",
                "Posicao": 1,
                "InstituicaoFinanceira": "BCO DO BRASIL S.A.",
                "TaxaJurosAoMes": 1.45,
                "TaxaJurosAoAno": 18.85,
                "cnpj8": "0",
            },
            {
                "InicioPeriodo": "2026-11-23",
                "FimPeriodo": "2026-11-27",
                "codigoSegmento": "2",
                "Segmento": "Pessoa Jurídica",
                "codigoModalidade": "210101",
                "Modalidade": "Capital de giro com prazo até 365 dias - Prefixado",
                "Posicao": 1,
                "InstituicaoFinanceira": "BCO DO BRASIL S.A.",
                "TaxaJurosAoMes": 1.50,
                "TaxaJurosAoAno": 19.56,
                "cnpj8": "00000000",
            },
        ]
    )
    clean = clean_taxas_df(raw)
    assert len(clean) == 1
    assert clean.iloc[0]["cnpj8"] == "00000000"
    assert clean.iloc[0]["taxa_mensal_pct"] == pytest.approx(1.50)


def test_build_dim_instituicoes_tiers_and_heuristics() -> None:
    tiers = load_bank_tiers()
    df_clean = pd.DataFrame(
        [
            {"data_inicio": "2026-11-23", "cnpj8": "00000000", "instituicao": "BCO DO BRASIL S.A."},
            {
                "data_inicio": "2026-11-23",
                "cnpj8": "99999991",
                "instituicao": "COOPERATIVA UNICRED CENTRAL",
            },
            {"data_inicio": "2026-11-23", "cnpj8": "88888881", "instituicao": "BCO NICHO S.A."},
        ]
    )
    dim = build_dim_instituicoes(df_clean, tiers_map=tiers).set_index("cnpj8")
    assert dim.loc["00000000", "tier_banco"] == TIER_S1
    assert dim.loc["00000000", "nome_exibicao"] == "Banco do Brasil"
    assert dim.loc["99999991", "tier_banco"] == TIER_COOP
    assert dim.loc["88888881", "tier_banco"] == TIER_OUTROS


def test_build_dim_modalidades_catalog_and_fallback() -> None:
    df_clean = pd.DataFrame(
        [
            {
                "data_inicio": "2026-11-23",
                "codigo_modalidade": "210101",
                "nome_modalidade": "Capital de giro com prazo até 365 dias - Prefixado",
            },
            {
                "data_inicio": "2026-11-23",
                "codigo_modalidade": "999999",
                "nome_modalidade": "Linha Nova Corporativa - Pós-fixado flutuante",
            },
        ]
    )
    dim = build_dim_modalidades(df_clean).set_index("codigo_modalidade")
    assert dim.loc["210101", "is_core_tesouraria"] == 1
    assert dim.loc["210101", "indexador"] == "Pré-fixado"
    assert dim.loc["999999", "is_core_tesouraria"] == 0
    assert dim.loc["999999", "indexador"] == "Pós-fixado"


def test_build_window_benchmarks_exact_and_fallback() -> None:
    windows = pd.DataFrame(
        [
            {"data_inicio": "2026-11-23", "data_fim": "2026-11-27"},
            {"data_inicio": "2026-11-28", "data_fim": "2026-11-29"},  # fim de semana sem pregão
        ]
    )
    daily_cdi = ((1.1365 ** (1.0 / 252.0)) - 1.0) * 100.0
    benchmarks = pd.DataFrame(
        [
            {
                "data": d,
                "cdi_diario": daily_cdi,
                "cdi_anual": 13.65,
                "selic_diario": daily_cdi,
                "selic_anual": 13.65,
            }
            for d in ("2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27")
        ]
    )
    win_df = build_window_benchmarks(windows, benchmarks).set_index("data_inicio")
    assert win_df.loc["2026-11-23", "cdi_anual_pct"] == pytest.approx(13.65, rel=1e-4)
    assert win_df.loc["2026-11-23", "n_dias_uteis"] == 5
    # Fallback para último dia útil anterior
    assert win_df.loc["2026-11-28", "cdi_anual_pct"] == pytest.approx(13.65, rel=1e-4)
