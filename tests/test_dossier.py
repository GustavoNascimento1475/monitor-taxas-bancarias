"""Testes da exportação de Dossiê de Negociação (.xlsx e .csv)."""

from __future__ import annotations

from io import BytesIO

import pandas as pd
from openpyxl import load_workbook

from monitor_taxas.export.dossier import (
    build_bank_dossier_excel,
    build_simulation_excel,
    dataframe_to_csv_bytes,
)


def test_build_bank_dossier_excel_and_csv() -> None:
    raio_x_df = pd.DataFrame(
        [
            {
                "modalidade_curta": "Capital de Giro ≤ 365d (Pré)",
                "categoria": "Capital de Giro",
                "indexador": "Pré-fixado",
                "taxa_mensal_pct": 1.45,
                "taxa_anual_pct": 18.85,
                "spread_mult_pct": 4.58,
                "spread_mult_bps": 458.0,
                "mediana_spread_pct": 6.10,
                "p25_spread_pct": 4.58,
                "gap_vs_mediana_bps": -152.0,
                "posicao_pares": 1,
                "total_pares": 10,
                "posicionamento": "Top Quartil (≤ P25)",
            }
        ]
    )
    ranking_df = pd.DataFrame(
        [
            {
                "rank_grupo": 1,
                "banco": "Banco Safra",
                "tier_banco": "Bancos Médios / Atacado",
                "taxa_mensal_pct": 1.45,
                "taxa_anual_pct": 18.85,
                "benchmark_anual_pct": 13.65,
                "spread_mult_pct": 4.58,
                "spread_mult_bps": 458.0,
                "pct_benchmark": 138.1,
                "delta_spread_30d_bps": -35.0,
                "delta_spread_90d_bps": -80.0,
            }
        ]
    )
    historico_df = pd.DataFrame(
        [
            {
                "data_inicio": "2026-11-23",
                "data_fim": "2026-11-27",
                "banco": "Banco Safra",
                "taxa_mensal_pct": 1.45,
                "taxa_anual_pct": 18.85,
                "benchmark_anual_pct": 13.65,
                "spread_mult_pct": 4.58,
                "spread_mult_bps": 458.0,
            }
        ]
    )

    xlsx_bytes = build_bank_dossier_excel(
        banco_nome="Banco Safra",
        raio_x_df=raio_x_df,
        ranking_df=ranking_df,
        historico_df=historico_df,
        metadata={
            "benchmark_label": "CDI",
            "mode_label": "Última Janela (5 d.u.)",
            "modalidade_label": "Capital de Giro ≤ 365d (Pré)",
            "periodo": "23/11/2026 a 27/11/2026",
            "tiers_label": "Grandes Bancos (S1), Bancos Médios / Atacado",
        },
    )
    wb = load_workbook(BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Resumo Executivo", "Comparativo Pares", "Historico 90d"]
    assert wb["Resumo Executivo"]["A1"].value == "Dossiê de Negociação Bancária — Banco Safra"
    assert wb["Comparativo Pares"]["B4"].value == "Banco Safra"

    csv_bytes = dataframe_to_csv_bytes(raio_x_df)
    decoded = csv_bytes.decode("utf-8-sig")
    assert "Capital de Giro" in decoded
    assert ";" in decoded


def test_build_simulation_excel() -> None:
    sim_df = pd.DataFrame(
        [
            {
                "Referência de Negociação": "1º Quartil (P25)",
                "Taxa Alvo (% a.a.)": 18.5,
                "Taxa Alvo (% a.m.)": 1.42,
                "Spread Alvo (% a.a.)": 4.27,
                "Redução (bps)": 150.0,
                "Custo Ofertado (R$)": 202000.0,
                "Custo Alvo (R$)": 185000.0,
                "Economia no Prazo (R$)": 17000.0,
                "Economia Anualizada (R$/ano)": 17000.0,
                "Redução de Custo (%)": 8.42,
            }
        ]
    )
    xlsx_bytes = build_simulation_excel(
        sim_df,
        metadata={
            "modalidade": "Capital de Giro ≤ 365d (Pré)",
            "banco": "Itaú Unibanco",
            "principal_brl": 1_000_000.0,
            "term_months": 12,
            "offered_aa": 20.2,
            "benchmark_aa": 13.65,
        },
    )
    wb = load_workbook(BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Simulacao Negociacao"]
    assert wb["Simulacao Negociacao"]["A11"].value == "1º Quartil (P25)"
