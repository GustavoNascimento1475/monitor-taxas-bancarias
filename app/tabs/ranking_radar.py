"""Aba 1: Ranking de Menor Spread e Radar de Movimentações."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.formatting import (
    HIGHLIGHT_COLOR,
    NEGATIVE_COLOR,
    POSITIVE_COLOR,
    PRIMARY_COLOR,
    apply_adaptive_plotly_layout,
    fmt_bps,
    fmt_date_br,
    fmt_pct,
)


def render_ranking_radar_tab(
    ranking_df: pd.DataFrame,
    radar_30d_df: pd.DataFrame,
    radar_90d_df: pd.DataFrame,
    benchmark_label: str,
    mode_label: str,
    modalidade_label: str,
    relationship_cnpjs: list[str],
) -> None:
    """Renderiza KPIs de mercado, ranking interativo de spread e radar 30/90d."""
    if ranking_df.empty:
        st.warning(
            "Nenhuma instituição encontrada para os filtros selecionados. "
            "Experimente ampliar os grupos de bancos ou desativar o filtro de outliers."
        )
        return

    ref_inicio = fmt_date_br(str(ranking_df["data_inicio"].iloc[0]))
    ref_fim = fmt_date_br(str(ranking_df["data_fim"].iloc[0]))
    st.caption(
        f"Modalidade: **{modalidade_label}** | Base: **{mode_label}** "
        f"(janela mais recente: {ref_inicio} a {ref_fim}) | "
        f"**{len(ranking_df)}** instituições no universo filtrado"
    )

    spreads = ranking_df["spread_mult_pct"].dropna()
    bench_val = ranking_df["benchmark_anual_pct"].dropna()
    bench_cur = float(bench_val.iloc[0]) if not bench_val.empty else None

    min_row = ranking_df.iloc[0]
    p25_spread = float(spreads.quantile(0.25)) if not spreads.empty else None
    med_spread = float(spreads.median()) if not spreads.empty else None
    p75_spread = float(spreads.quantile(0.75)) if not spreads.empty else None

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric(
        "Menor Spread",
        fmt_pct(float(min_row["spread_mult_pct"]), suffix="% a.a.")
        if pd.notna(min_row["spread_mult_pct"])
        else "—",
        delta=f"{min_row['banco']} ({fmt_pct(float(min_row['taxa_mensal_pct']), suffix='% a.m.')})",
        delta_color="off",
    )
    c2.metric(
        "1º Quartil (P25)",
        fmt_pct(p25_spread, suffix="% a.a."),
        delta=fmt_bps(p25_spread * 100.0) if p25_spread is not None else None,
        delta_color="off",
    )
    c3.metric(
        "Mediana de Mercado",
        fmt_pct(med_spread, suffix="% a.a."),
        delta=fmt_bps(med_spread * 100.0) if med_spread is not None else None,
        delta_color="off",
    )
    c4.metric(
        "3º Quartil (P75)",
        fmt_pct(p75_spread, suffix="% a.a."),
        delta=fmt_bps(p75_spread * 100.0) if p75_spread is not None else None,
        delta_color="off",
    )
    c5.metric(
        f"{benchmark_label} na Janela",
        fmt_pct(bench_cur, suffix="% a.a."),
        delta="Base 252 d.u.",
        delta_color="off",
    )

    st.divider()

    # Gráfico Top 15 menor spread + destaque para Meus Bancos
    top_n = min(15, len(ranking_df))
    chart_df = ranking_df.head(top_n).copy()
    if relationship_cnpjs:
        rel_missing = ranking_df[
            ranking_df["cnpj8"].isin(relationship_cnpjs)
            & ~ranking_df["cnpj8"].isin(chart_df["cnpj8"])
        ]
        if not rel_missing.empty:
            chart_df = pd.concat([chart_df, rel_missing], ignore_index=True)

    chart_df = chart_df.sort_values("spread_mult_pct", ascending=False)
    colors = [
        HIGHLIGHT_COLOR if cnpj in relationship_cnpjs else PRIMARY_COLOR
        for cnpj in chart_df["cnpj8"]
    ]
    labels = [
        f"★ {row.banco} (#{int(row.rank_grupo)})"
        if row.cnpj8 in relationship_cnpjs
        else f"{row.banco} (#{int(row.rank_grupo)})"
        for row in chart_df.itertuples(index=False)
    ]

    fig = go.Figure(
        go.Bar(
            x=chart_df["spread_mult_pct"],
            y=labels,
            orientation="h",
            marker_color=colors,
            text=[
                f"{fmt_pct(v, suffix='%')} ({fmt_bps(v * 100)})"
                for v in chart_df["spread_mult_pct"]
            ],
            textposition="outside",
            hovertemplate=(
                "<b>%{y}</b><br>"
                f"Spread Mult. {benchmark_label}: %{{x:.2f}}% a.a.<br>"
                "<extra></extra>"
            ),
        )
    )
    if med_spread is not None:
        fig.add_vline(
            x=med_spread,
            line_dash="dash",
            line_color="#94A3B8",
            annotation_text=f"Mediana ({fmt_pct(med_spread)})",
            annotation_position="top",
        )
    apply_adaptive_plotly_layout(
        fig,
        title=f"Top {top_n} Menor Spread Multiplicativo sobre {benchmark_label} (% a.a.)",
        x_title=f"Spread Multiplicativo sobre {benchmark_label} (% a.a.)",
        height=max(380, 28 * len(chart_df) + 110),
    )
    fig.update_layout(hovermode="y unified", margin={"l": 20, "r": 70, "t": 54, "b": 40})
    st.plotly_chart(fig, width="stretch")

    # Tabela completa rankeada
    st.subheader("Ranking Completo das Instituições")
    display = pd.DataFrame(
        {
            "Pos.": ranking_df["rank_grupo"].astype(int),
            "Instituição": [
                f"★ {row.banco}" if row.cnpj8 in relationship_cnpjs else row.banco
                for row in ranking_df.itertuples(index=False)
            ],
            "Grupo": ranking_df["tier_banco"],
            "Taxa (% a.m.)": [fmt_pct(v, suffix="") for v in ranking_df["taxa_mensal_pct"]],
            "Taxa (% a.a.)": [fmt_pct(v, suffix="") for v in ranking_df["taxa_anual_pct"]],
            f"Spread Mult. ({benchmark_label})": [
                fmt_pct(v, suffix="") for v in ranking_df["spread_mult_pct"]
            ],
            "Spread (bps)": [fmt_bps(v, signed=True) for v in ranking_df["spread_mult_bps"]],
            "Spread Adit. (p.p.)": [
                fmt_pct(v, suffix="", signed=True) for v in ranking_df["spread_add_pct"]
            ],
            f"% {benchmark_label}": [
                fmt_pct(v, decimals=1, suffix="%") for v in ranking_df["pct_benchmark"]
            ],
            "Var. 30d": [fmt_bps(v, signed=True) for v in ranking_df["delta_spread_30d_bps"]],
            "Var. 90d": [fmt_bps(v, signed=True) for v in ranking_df["delta_spread_90d_bps"]],
        }
    )
    st.dataframe(display, width="stretch", hide_index=True)

    # Radar de Movimentações (30d / 90d)
    st.divider()
    st.subheader("Radar de Movimentações — Bancos Agressivos vs Defensivos")
    radar_window = st.radio(
        "Janela de comparação do Radar",
        options=["30 dias", "90 dias"],
        horizontal=True,
        key="radar_window_selector",
    )
    radar_df = radar_30d_df if radar_window == "30 dias" else radar_90d_df

    if radar_df.empty:
        st.info(
            f"Histórico ainda insuficiente para calcular movimentações em {radar_window} "
            "nesta modalidade."
        )
        return

    col_left, col_right = st.columns(2)
    agressivos = radar_df[radar_df["delta_spread_bps"] < 0].head(7)
    defensivos = (
        radar_df[radar_df["delta_spread_bps"] > 0]
        .sort_values("delta_spread_bps", ascending=False)
        .head(7)
    )

    with col_left:
        st.markdown(f"**Mais reduziram spread ({radar_window})**")
        if agressivos.empty:
            st.caption("Nenhum banco reduziu spread nesta janela.")
        else:
            st.dataframe(
                pd.DataFrame(
                    {
                        "Banco": agressivos["banco"],
                        "Spread Atual": [
                            fmt_pct(v, suffix="% a.a.") for v in agressivos["spread_mult_pct"]
                        ],
                        "Redução": [
                            fmt_bps(v, signed=True) for v in agressivos["delta_spread_bps"]
                        ],
                        "Posição": [
                            f"#{int(r.rank_grupo)} ({int(r.delta_rank):+d})"
                            if pd.notna(r.delta_rank)
                            else f"#{int(r.rank_grupo)}"
                            for r in agressivos.itertuples(index=False)
                        ],
                    }
                ),
                width="stretch",
                hide_index=True,
            )

    with col_right:
        st.markdown(f"**Mais ampliaram spread ({radar_window})**")
        if defensivos.empty:
            st.caption("Nenhum banco ampliou spread nesta janela.")
        else:
            st.dataframe(
                pd.DataFrame(
                    {
                        "Banco": defensivos["banco"],
                        "Spread Atual": [
                            fmt_pct(v, suffix="% a.a.") for v in defensivos["spread_mult_pct"]
                        ],
                        "Aumento": [
                            fmt_bps(v, signed=True) for v in defensivos["delta_spread_bps"]
                        ],
                        "Posição": [
                            f"#{int(r.rank_grupo)} ({int(r.delta_rank):+d})"
                            if pd.notna(r.delta_rank)
                            else f"#{int(r.rank_grupo)}"
                            for r in defensivos.itertuples(index=False)
                        ],
                    }
                ),
                width="stretch",
                hide_index=True,
            )

    # Mini gráfico divergente do Radar
    radar_top = pd.concat(
        [agressivos.head(5), defensivos.head(5)], ignore_index=True
    ).drop_duplicates(subset=["cnpj8"])
    if not radar_top.empty:
        radar_top = radar_top.sort_values("delta_spread_bps", ascending=True)
        bar_colors = [
            POSITIVE_COLOR if v < 0 else NEGATIVE_COLOR for v in radar_top["delta_spread_bps"]
        ]
        fig_rad = go.Figure(
            go.Bar(
                x=radar_top["delta_spread_bps"],
                y=radar_top["banco"],
                orientation="h",
                marker_color=bar_colors,
                text=[fmt_bps(v, signed=True) for v in radar_top["delta_spread_bps"]],
                textposition="outside",
            )
        )
        apply_adaptive_plotly_layout(
            fig_rad,
            title=f"Maiores Variações de Spread em {radar_window} (bps)",
            x_title="Variação de Spread (bps — negativo indica queda de taxa)",
            height=max(300, 30 * len(radar_top) + 90),
        )
        fig_rad.update_layout(hovermode="y unified", margin={"l": 20, "r": 65, "t": 50, "b": 40})
        st.plotly_chart(fig_rad, width="stretch")
