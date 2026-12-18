"""Gerador de Dossiê de Negociação em Excel (.xlsx formatado) e CSV PT-BR."""

from __future__ import annotations

from io import BytesIO
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_HEADER_FILL = PatternFill(start_color="1F3A5F", end_color="1F3A5F", fill_type="solid")
_SUBHEADER_FILL = PatternFill(start_color="EAF0F6", end_color="EAF0F6", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="1F3A5F")
_META_FONT = Font(name="Calibri", size=10, bold=False, color="334155")
_BODY_FONT = Font(name="Calibri", size=10, color="0F172A")


def _auto_fit_columns(ws: Any, min_width: int = 12, max_width: int = 44) -> None:
    for col_cells in ws.columns:
        col_idx = col_cells[0].column
        max_len = 0
        for cell in col_cells:
            val = "" if cell.value is None else str(cell.value)
            max_len = max(max_len, len(val))
        ws.column_dimensions[get_column_letter(col_idx)].width = max(
            min_width, min(max_width, max_len + 4)
        )


def _write_dataframe_table(
    ws: Any,
    df: pd.DataFrame,
    start_row: int,
    number_formats: dict[str, str] | None = None,
) -> None:
    if df.empty:
        ws.cell(
            row=start_row, column=1, value="Sem dados disponíveis para os filtros selecionados."
        )
        return

    headers = list(df.columns)
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=start_row, column=col_idx, value=header)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    ws.row_dimensions[start_row].height = 24
    formats = number_formats or {}

    for r_offset, row in enumerate(df.itertuples(index=False), start=1):
        excel_row = start_row + r_offset
        for col_idx, (col_name, val) in enumerate(zip(headers, row, strict=True), start=1):
            clean_val = None if pd.isna(val) else val
            cell = ws.cell(row=excel_row, column=col_idx, value=clean_val)
            cell.font = _BODY_FONT
            if col_name in formats and clean_val is not None:
                cell.number_format = formats[col_name]
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif isinstance(clean_val, (int, float)):
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    ws.freeze_panes = f"A{start_row + 1}"
    _auto_fit_columns(ws)


def build_bank_dossier_excel(
    banco_nome: str,
    raio_x_df: pd.DataFrame,
    ranking_df: pd.DataFrame,
    historico_df: pd.DataFrame,
    metadata: dict[str, Any],
) -> bytes:
    """Gera pasta de trabalho Excel (.xlsx) executiva pronta para reunião de Tesouraria."""
    wb = Workbook()

    # Aba 1: Resumo Executivo & Raio-X Cross-Modalidade
    ws1 = wb.active
    ws1.title = "Resumo Executivo"
    ws1["A1"] = f"Dossiê de Negociação Bancária — {banco_nome}"
    ws1["A1"].font = _TITLE_FONT

    meta_items = [
        ("Benchmark de Referência", metadata.get("benchmark_label", "CDI")),
        ("Base de Apuração", metadata.get("mode_label", "Última Janela (5 d.u.)")),
        ("Modalidade Foco", metadata.get("modalidade_label", "—")),
        ("Período BCB", metadata.get("periodo", "—")),
        ("Universo de Pares", metadata.get("tiers_label", "Todos")),
    ]
    for idx, (label, val) in enumerate(meta_items, start=3):
        c_lbl = ws1.cell(row=idx, column=1, value=label)
        c_lbl.font = Font(name="Calibri", size=10, bold=True, color="1F3A5F")
        c_lbl.fill = _SUBHEADER_FILL
        c_val = ws1.cell(row=idx, column=2, value=str(val))
        c_val.font = _META_FONT

    if not raio_x_df.empty:
        rx_export = raio_x_df[
            [
                "modalidade_curta",
                "categoria",
                "indexador",
                "taxa_mensal_pct",
                "taxa_anual_pct",
                "spread_mult_pct",
                "spread_mult_bps",
                "mediana_spread_pct",
                "p25_spread_pct",
                "gap_vs_mediana_bps",
                "posicao_pares",
                "total_pares",
                "posicionamento",
            ]
        ].rename(
            columns={
                "modalidade_curta": "Modalidade PJ",
                "categoria": "Categoria",
                "indexador": "Indexador",
                "taxa_mensal_pct": "Taxa (% a.m.)",
                "taxa_anual_pct": "Taxa (% a.a.)",
                "spread_mult_pct": "Spread Mult (% a.a.)",
                "spread_mult_bps": "Spread (bps)",
                "mediana_spread_pct": "Mediana Pares (% a.a.)",
                "p25_spread_pct": "1º Quartil P25 (% a.a.)",
                "gap_vs_mediana_bps": "Gap vs Mediana (bps)",
                "posicao_pares": "Posição",
                "total_pares": "Total Pares",
                "posicionamento": "Leitura Executiva",
            }
        )
    else:
        rx_export = pd.DataFrame()

    _write_dataframe_table(
        ws1,
        rx_export,
        start_row=10,
        number_formats={
            "Taxa (% a.m.)": "0.00",
            "Taxa (% a.a.)": "0.00",
            "Spread Mult (% a.a.)": "0.00",
            "Spread (bps)": "+0;-0;0",
            "Mediana Pares (% a.a.)": "0.00",
            "1º Quartil P25 (% a.a.)": "0.00",
            "Gap vs Mediana (bps)": "+0;-0;0",
        },
    )

    # Aba 2: Comparativo Pares na Modalidade Foco
    ws2 = wb.create_sheet(title="Comparativo Pares")
    ws2["A1"] = f"Ranking Comparativo — {metadata.get('modalidade_label', '')}"
    ws2["A1"].font = _TITLE_FONT
    if not ranking_df.empty:
        cols_keep = [
            c
            for c in (
                "rank_grupo",
                "banco",
                "tier_banco",
                "taxa_mensal_pct",
                "taxa_anual_pct",
                "benchmark_anual_pct",
                "spread_mult_pct",
                "spread_mult_bps",
                "pct_benchmark",
                "delta_spread_30d_bps",
                "delta_spread_90d_bps",
            )
            if c in ranking_df.columns
        ]
        rk_export = ranking_df[cols_keep].rename(
            columns={
                "rank_grupo": "Posição",
                "banco": "Instituição Financeira",
                "tier_banco": "Grupo",
                "taxa_mensal_pct": "Taxa (% a.m.)",
                "taxa_anual_pct": "Taxa (% a.a.)",
                "benchmark_anual_pct": "Benchmark (% a.a.)",
                "spread_mult_pct": "Spread Mult (% a.a.)",
                "spread_mult_bps": "Spread (bps)",
                "pct_benchmark": "% Benchmark",
                "delta_spread_30d_bps": "Var. 30d (bps)",
                "delta_spread_90d_bps": "Var. 90d (bps)",
            }
        )
    else:
        rk_export = pd.DataFrame()

    _write_dataframe_table(
        ws2,
        rk_export,
        start_row=3,
        number_formats={
            "Taxa (% a.m.)": "0.00",
            "Taxa (% a.a.)": "0.00",
            "Benchmark (% a.a.)": "0.00",
            "Spread Mult (% a.a.)": "0.00",
            "Spread (bps)": "+0;-0;0",
            "% Benchmark": "0.0",
            "Var. 30d (bps)": "+0;-0;0",
            "Var. 90d (bps)": "+0;-0;0",
        },
    )

    # Aba 3: Histórico 90d do Banco
    ws3 = wb.create_sheet(title="Historico 90d")
    ws3["A1"] = f"Histórico Recente (90 dias) — {banco_nome}"
    ws3["A1"].font = _TITLE_FONT
    if not historico_df.empty:
        hist_cols = [
            c
            for c in (
                "data_inicio",
                "data_fim",
                "banco",
                "taxa_mensal_pct",
                "taxa_anual_pct",
                "benchmark_anual_pct",
                "spread_mult_pct",
                "spread_mult_bps",
            )
            if c in historico_df.columns
        ]
        hist_export = (
            historico_df[hist_cols]
            .sort_values("data_inicio", ascending=False)
            .head(90)
            .rename(
                columns={
                    "data_inicio": "Início Janela",
                    "data_fim": "Fim Janela",
                    "banco": "Instituição",
                    "taxa_mensal_pct": "Taxa (% a.m.)",
                    "taxa_anual_pct": "Taxa (% a.a.)",
                    "benchmark_anual_pct": "Benchmark (% a.a.)",
                    "spread_mult_pct": "Spread Mult (% a.a.)",
                    "spread_mult_bps": "Spread (bps)",
                }
            )
        )
    else:
        hist_export = pd.DataFrame()

    _write_dataframe_table(
        ws3,
        hist_export,
        start_row=3,
        number_formats={
            "Taxa (% a.m.)": "0.00",
            "Taxa (% a.a.)": "0.00",
            "Benchmark (% a.a.)": "0.00",
            "Spread Mult (% a.a.)": "0.00",
            "Spread (bps)": "+0;-0;0",
        },
    )

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_simulation_excel(simulation_df: pd.DataFrame, metadata: dict[str, Any]) -> bytes:
    """Exporta cenários do Simulador de Negociação para Excel formatado."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Simulacao Negociacao"
    ws["A1"] = "Simulação de Economia na Negociação Bancária (PJ)"
    ws["A1"].font = _TITLE_FONT

    meta_items = [
        ("Modalidade PJ", metadata.get("modalidade", "—")),
        ("Banco Ofertante", metadata.get("banco", "—")),
        ("Valor da Operação (R$)", metadata.get("principal_brl", 0.0)),
        ("Prazo (meses)", metadata.get("term_months", 12)),
        ("Taxa Ofertada (% a.a.)", metadata.get("offered_aa", 0.0)),
        ("Benchmark (% a.a.)", metadata.get("benchmark_aa", 0.0)),
    ]
    for idx, (label, val) in enumerate(meta_items, start=3):
        c_lbl = ws.cell(row=idx, column=1, value=label)
        c_lbl.font = Font(name="Calibri", size=10, bold=True, color="1F3A5F")
        c_lbl.fill = _SUBHEADER_FILL
        c_val = ws.cell(row=idx, column=2, value=val)
        c_val.font = _META_FONT
        if "R$" in label:
            c_val.number_format = "R$ #,##0.00"
        elif "%" in label:
            c_val.number_format = "0.00"

    _write_dataframe_table(
        ws,
        simulation_df,
        start_row=10,
        number_formats={
            "Taxa Alvo (% a.a.)": "0.00",
            "Taxa Alvo (% a.m.)": "0.00",
            "Spread Alvo (% a.a.)": "0.00",
            "Redução (bps)": "+0;-0;0",
            "Custo Ofertado (R$)": "R$ #,##0.00",
            "Custo Alvo (R$)": "R$ #,##0.00",
            "Economia no Prazo (R$)": "R$ #,##0.00",
            "Economia Anualizada (R$/ano)": "R$ #,##0.00",
            "Redução de Custo (%)": "0.00",
        },
    )

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def dataframe_to_csv_bytes(df: pd.DataFrame) -> bytes:
    """Serializa DataFrame em CSV com BOM UTF-8 e separador ';' compatível com Excel PT-BR."""
    return df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")
