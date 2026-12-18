"""Aba 2: Evolução Histórica de Spreads vs Ciclo CDI/Selic."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.formatting import (
    MUTED_BAND_FILL,
    MUTED_LINE,
    PALETTE,
    apply_adaptive_plotly_layout,
    fmt_pct,
)
from monitor_taxas.db.queries import BenchmarkKind, get_historico_spreads


def render_historico_tab(
    conn: sqlite3.Connection,
    codigo_modalidade: str,
    modalidade_label: str,
    benchmark: BenchmarkKind,
    benchmark_label: str,
    tiers: list[str] | None,
    instituicoes_df: pd.DataFrame,
    relationship_cnpjs: list[str],
    hide_outliers: bool,
) -> None:
    """Renderiza evolução histórica multi-banco com banda interquartil e ciclo do benchmark."""
    if instituicoes_df.empty:
        st.info("Nenhuma instituição disponível para os filtros atuais.")
        return

    col_h1, col_h2, col_h3 = st.columns([2, 1, 1])
    bank_options = instituicoes_df.set_index("cnpj8")["nome_exibicao"].to_dict()
    available_cnpjs = list(bank_options.keys())
    default_cnpjs = [c for c in relationship_cnpjs if c in bank_options]
    if not default_cnpjs:
        default_cnpjs = available_cnpjs[:4]

    with col_h1:
        selected_cnpjs = st.multiselect(
            "Bancos para comparar no gráfico",
            options=available_cnpjs,
            default=default_cnpjs,
            format_func=lambda c: bank_options.get(c, c),
            key="hist_selected_banks",
        )
    with col_h2:
        horizon_label = st.selectbox(
            "Horizonte histórico",
            options=["3 meses", "6 meses", "12 meses", "24 meses", "Todo o histórico"],
            index=2,
            key="hist_horizon",
        )
    with col_h3:
        metric_mode = st.radio(
            "Métrica principal",
            options=["Spread Mult. (% a.a.)", "Taxa Efetiva (% a.a.)"],
            horizontal=False,
            key="hist_metric_mode",
        )

    horizon_days = {
        "3 meses": 90,
        "6 meses": 180,
        "12 meses": 365,
        "24 meses": 730,
    }
    start_iso = (
        (date.today() - timedelta(days=horizon_days[horizon_label])).isoformat()
        if horizon_label in horizon_days
        else None
    )

    df_bancos, df_bandas, df_bench = get_historico_spreads(
        conn=conn,
        codigo_modalidade=codigo_modalidade,
        benchmark=benchmark,
        cnpj8_list=selected_cnpjs or None,
        tiers=tiers,
        start_date=start_iso,
        hide_outliers=hide_outliers,
    )

    if df_bandas.empty:
        st.warning("Sem dados históricos para a combinação de filtros selecionada.")
        return

    is_spread = metric_mode.startswith("Spread")
    y_col = "spread_mult_pct" if is_spread else "taxa_anual_pct"
    p25_col = "p25_spread" if is_spread else "p25_taxa_aa"
    med_col = "mediana_spread" if is_spread else "mediana_taxa_aa"
    p75_col = "p75_spread" if is_spread else "p75_taxa_aa"
    y_title = (
        f"Spread Multiplicativo vs {benchmark_label} (% a.a.)"
        if is_spread
        else "Taxa Efetiva (% a.a.)"
    )

    fig = go.Figure()

    # Banda interquartil P25-P75
    fig.add_trace(
        go.Scatter(
            x=df_bandas["data_inicio"],
            y=df_bandas[p75_col],
            mode="lines",
            line={"width": 0},
            name="P75 do Grupo",
            showlegend=False,
            hovertemplate="P75 do Grupo: %{y:.2f}% a.a.<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_bandas["data_inicio"],
            y=df_bandas[p25_col],
            mode="lines",
            line={"width": 0},
            fill="tonexty",
            fillcolor=MUTED_BAND_FILL,
            name="Faixa P25–P75 do Grupo",
            hovertemplate="P25 do Grupo: %{y:.2f}% a.a.<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=df_bandas["data_inicio"],
            y=df_bandas[med_col],
            mode="lines",
            line={"color": MUTED_LINE, "width": 2, "dash": "dot"},
            name="Mediana do Grupo",
            hovertemplate="Mediana do Grupo: %{y:.2f}% a.a.<extra></extra>",
        )
    )

    # Séries dos bancos selecionados
    for idx, (cnpj, grp) in enumerate(df_bancos.groupby("cnpj8", sort=False)):
        banco_nome = str(grp["banco"].iloc[0])
        bank_label = f"★ {banco_nome}" if cnpj in relationship_cnpjs else banco_nome
        color = PALETTE[idx % len(PALETTE)]
        fig.add_trace(
            go.Scatter(
                x=grp["data_inicio"],
                y=grp[y_col],
                mode="lines",
                line={"color": color, "width": 2.4},
                name=bank_label,
                hovertemplate=f"{bank_label}: %{{y:.2f}}% a.a.<extra></extra>",
            )
        )

    # Benchmark CDI/Selic: mesmo eixo em Taxa Efetiva (% a.a.) ou eixo secundário em Spread
    use_secondary_axis = is_spread and not df_bench.empty
    if not df_bench.empty:
        bench_trace_name = (
            f"{benchmark_label} (% a.a. - Eixo Dir.)"
            if use_secondary_axis
            else f"{benchmark_label} (% a.a.)"
        )
        fig.add_trace(
            go.Scatter(
                x=df_bench["data"],
                y=df_bench["benchmark_anual_pct"],
                mode="lines",
                line={"color": "#64748B", "width": 1.6, "dash": "dash"},
                name=bench_trace_name,
                yaxis="y2" if use_secondary_axis else "y",
                hovertemplate=f"{benchmark_label}: %{{y:.2f}}% a.a.<extra></extra>",
            )
        )

    apply_adaptive_plotly_layout(
        fig,
        title=f"Evolução Histórica — {modalidade_label}",
        y_title=y_title,
        y2_title=f"{benchmark_label} (% a.a.)" if use_secondary_axis else None,
        height=490,
    )
    fig.update_yaxes(ticksuffix="%", tickformat=".1f")
    if use_secondary_axis:
        fig.update_layout(yaxis2={"ticksuffix": "%", "tickformat": ".1f"})
    st.plotly_chart(fig, width="stretch")

    # Resumo estatístico dos bancos no período
    if not df_bancos.empty:
        st.subheader("Resumo Estatístico no Período Selecionado")
        summary_rows = []
        for _, grp in df_bancos.groupby("cnpj8", sort=False):
            merged = grp.merge(
                df_bandas[["data_inicio", "mediana_spread", "p25_spread"]],
                on="data_inicio",
                how="left",
            )
            pct_below_med = (
                (merged["spread_mult_pct"] <= merged["mediana_spread"]).mean() * 100.0
                if not merged.empty
                else 0.0
            )
            summary_rows.append(
                {
                    "Instituição": str(grp["banco"].iloc[0]),
                    "Janelas": len(grp),
                    "Spread Médio": fmt_pct(float(grp["spread_mult_pct"].mean()), suffix="% a.a."),
                    "Spread Mínimo": fmt_pct(float(grp["spread_mult_pct"].min()), suffix="% a.a."),
                    "Spread Máximo": fmt_pct(float(grp["spread_mult_pct"].max()), suffix="% a.a."),
                    "Volatilidade (DP)": fmt_pct(
                        float(grp["spread_mult_pct"].std(ddof=0)), suffix=" p.p."
                    ),
                    "% Tempo ≤ Mediana": fmt_pct(pct_below_med, decimals=0, suffix="%"),
                }
            )
        st.dataframe(pd.DataFrame(summary_rows), width="stretch", hide_index=True)
