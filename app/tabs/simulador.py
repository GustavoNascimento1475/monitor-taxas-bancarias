"""Aba 4: Simulador de Negociação ("Quanto estou deixando na mesa?")."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.formatting import (
    POSITIVE_COLOR,
    PRIMARY_COLOR,
    apply_adaptive_plotly_layout,
    fmt_bps,
    fmt_brl,
    fmt_pct,
    fmt_pt_number,
    parse_brl_amount,
)
from monitor_taxas.export.dossier import build_simulation_excel
from monitor_taxas.finance import (
    QuoteMode,
    annual_to_monthly,
    normalize_quote_to_annual,
    simulate_negotiation,
)


def render_simulador_tab(
    ranking_df: pd.DataFrame,
    modalidade_label: str,
    benchmark_label: str,
) -> None:
    """Renderiza simulador financeiro comparando cotação ofertada vs referências BCB."""
    if ranking_df.empty:
        st.warning("Sem dados de referência nesta modalidade para calibrar o simulador.")
        return

    bench_series = ranking_df["benchmark_anual_pct"].dropna()
    benchmark_aa = float(bench_series.iloc[0]) if not bench_series.empty else 13.65

    bank_options = ranking_df.set_index("cnpj8")["banco"].to_dict()
    cnpjs = list(bank_options.keys())

    st.session_state.setdefault("sim_principal_val", 1_000_000.0)
    st.session_state.setdefault("sim_principal_text", fmt_pt_number(1_000_000.0, decimals=2))
    st.session_state.setdefault("sim_principal_error", "")

    def _on_principal_change() -> None:
        raw_text = str(st.session_state.get("sim_principal_text", ""))
        parsed = parse_brl_amount(raw_text)
        if parsed is None:
            st.session_state["sim_principal_error"] = (
                "Valor inválido. Use números como 1.500.000,00 ou 2500000."
            )
            return
        clamped = min(500_000_000.0, max(10_000.0, parsed))
        st.session_state["sim_principal_val"] = clamped
        st.session_state["sim_principal_text"] = fmt_pt_number(clamped, decimals=2)
        st.session_state["sim_principal_error"] = ""

    st.subheader("Parâmetros da Operação e Cotação Ofertada")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.text_input(
            "Valor da operação (R$)",
            key="sim_principal_text",
            on_change=_on_principal_change,
            help="Aceita separador de milhares (ex: 1.500.000,00). Intervalo: R$ 10.000,00 a R$ 500.000.000,00.",
        )
        if st.session_state.get("sim_principal_error"):
            st.warning(st.session_state["sim_principal_error"])
        principal_brl = float(st.session_state["sim_principal_val"])
        term_months = st.number_input(
            "Prazo da operação (meses)",
            min_value=1,
            max_value=120,
            value=12,
            step=1,
            key="sim_term",
        )

    with col2:
        selected_cnpj = st.selectbox(
            "Banco da cotação",
            options=cnpjs,
            index=min(len(cnpjs) - 1, max(0, len(cnpjs) // 2)),
            format_func=lambda c: bank_options.get(c, c),
            key="sim_bank",
        )
        quote_format_label = st.selectbox(
            "Formato da taxa ofertada",
            options=[
                "% a.m. (efetiva mensal)",
                "% a.a. (efetiva anual)",
                f"{benchmark_label} + % a.a.",
            ],
            index=0,
            key="sim_quote_format",
        )

    bank_row = ranking_df.loc[ranking_df["cnpj8"] == selected_cnpj].iloc[0]
    default_val = (
        round(float(bank_row["taxa_mensal_pct"]), 2)
        if quote_format_label.startswith("% a.m.")
        else round(float(bank_row["taxa_anual_pct"]), 2)
        if quote_format_label.startswith("% a.a.")
        else round(float(bank_row["spread_mult_pct"]), 2)
    )

    with col3:
        offered_input = st.number_input(
            f"Valor ofertado ({quote_format_label.split(' ')[0]})",
            min_value=0.0,
            max_value=300.0,
            value=float(default_val),
            step=0.05,
            format="%.2f",
            key="sim_offered_val",
        )
        st.metric(
            f"{benchmark_label} de referência",
            fmt_pct(benchmark_aa, suffix="% a.a."),
            delta=f"Média BCB do banco: {fmt_pct(float(bank_row['taxa_mensal_pct']), suffix='% a.m.')}",
            delta_color="off",
        )

    quote_mode: QuoteMode = (
        "am"
        if quote_format_label.startswith("% a.m.")
        else "aa"
        if quote_format_label.startswith("% a.a.")
        else "cdi_plus"
    )
    offered_aa = normalize_quote_to_annual(offered_input, quote_mode, benchmark_aa)
    offered_am = annual_to_monthly(offered_aa)

    # Construir alvos de referência a partir do ranking filtrado
    top3_aa = float(ranking_df.head(min(3, len(ranking_df)))["taxa_anual_pct"].mean())
    top1_aa = float(ranking_df.iloc[0]["taxa_anual_pct"])
    p25_aa = float(ranking_df["taxa_anual_pct"].quantile(0.25))
    med_aa = float(ranking_df["taxa_anual_pct"].median())
    bank_avg_aa = float(bank_row["taxa_anual_pct"])

    targets = [
        ("Média BCB do próprio banco", bank_avg_aa),
        ("Mediana do grupo de pares", med_aa),
        ("1º Quartil (P25 — Competitivo)", p25_aa),
        ("Média do Top 3 Bancos", top3_aa),
        (f"Menor taxa do grupo ({ranking_df.iloc[0]['banco']})", top1_aa),
    ]

    sim_results = []
    for label, target_aa in targets:
        res = simulate_negotiation(
            principal_brl=principal_brl,
            term_months=int(term_months),
            offered_rate_annual_pct=offered_aa,
            target_rate_annual_pct=target_aa,
            benchmark_annual_pct=benchmark_aa,
        )
        sim_results.append((label, res))

    # Destaque principal: Top 3 (ou P25)
    p25_res = sim_results[2][1]
    top3_res = sim_results[3][1]

    st.divider()
    st.caption(
        f"Sua oferta equivale a **{fmt_pct(offered_am, suffix='% a.m.')}** | "
        f"**{fmt_pct(offered_aa, suffix='% a.a.')}** | "
        f"**{benchmark_label} + {fmt_pct(p25_res.offered_spread_mult_pct, suffix='% a.a.')}**"
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric(
        "Economia Anual vs P25",
        fmt_brl(p25_res.savings_annual_brl),
        delta=fmt_bps(p25_res.diff_spread_bps, signed=True),
        delta_color="normal" if p25_res.savings_annual_brl >= 0 else "inverse",
    )
    m2.metric(
        f"Economia no Prazo ({int(term_months)}m) vs P25",
        fmt_brl(p25_res.savings_term_brl),
        delta=f"{fmt_pct(p25_res.pct_cost_reduction, decimals=1, suffix='%')} de redução nos juros",
        delta_color="off",
    )
    m3.metric(
        "Economia Anual vs Top 3",
        fmt_brl(top3_res.savings_annual_brl),
        delta=fmt_bps(top3_res.diff_spread_bps, signed=True),
        delta_color="normal" if top3_res.savings_annual_brl >= 0 else "inverse",
    )
    m4.metric(
        f"Economia no Prazo ({int(term_months)}m) vs Top 3",
        fmt_brl(top3_res.savings_term_brl),
        delta=f"Alvo Top 3: {fmt_pct(top3_res.target_rate_am, suffix='% a.m.')}",
        delta_color="off",
    )

    # Tabela e gráfico de cenários
    rows_export = []
    for label, res in sim_results:
        rows_export.append(
            {
                "Referência de Negociação": label,
                "Taxa Alvo (% a.a.)": round(res.target_rate_aa, 2),
                "Taxa Alvo (% a.m.)": round(res.target_rate_am, 2),
                "Spread Alvo (% a.a.)": round(res.target_spread_mult_pct, 2),
                "Redução (bps)": round(res.diff_spread_bps, 0),
                "Custo Ofertado (R$)": round(res.cost_offered_term_brl, 2),
                "Custo Alvo (R$)": round(res.cost_target_term_brl, 2),
                "Economia no Prazo (R$)": round(res.savings_term_brl, 2),
                "Economia Anualizada (R$/ano)": round(res.savings_annual_brl, 2),
                "Redução de Custo (%)": round(res.pct_cost_reduction, 2),
            }
        )
    sim_df = pd.DataFrame(rows_export)

    col_chart, col_tbl = st.columns([1.1, 1.3])
    with col_chart:
        fig = go.Figure(
            go.Bar(
                x=sim_df["Economia Anualizada (R$/ano)"],
                y=sim_df["Referência de Negociação"],
                orientation="h",
                marker_color=[
                    POSITIVE_COLOR if v > 0 else PRIMARY_COLOR
                    for v in sim_df["Economia Anualizada (R$/ano)"]
                ],
                text=[fmt_brl(v, decimals=0) for v in sim_df["Economia Anualizada (R$/ano)"]],
                textposition="outside",
            )
        )
        apply_adaptive_plotly_layout(
            fig,
            title="Potencial de Economia Anualizada (R$/ano)",
            x_title="Economia equivalente em 12 meses (R$)",
            height=340,
        )
        fig.update_layout(hovermode="y unified", margin={"l": 20, "r": 80, "t": 50, "b": 40})
        st.plotly_chart(fig, width="stretch")

    with col_tbl:
        st.markdown("**Tabela Comparativa de Cenários**")
        display_sim = pd.DataFrame(
            {
                "Referência": sim_df["Referência de Negociação"],
                "Taxa (% a.m.)": [fmt_pct(v, suffix="") for v in sim_df["Taxa Alvo (% a.m.)"]],
                "Taxa (% a.a.)": [fmt_pct(v, suffix="") for v in sim_df["Taxa Alvo (% a.a.)"]],
                "Ganho (bps)": [fmt_bps(v, signed=True) for v in sim_df["Redução (bps)"]],
                "Econ. Anual": [fmt_brl(v) for v in sim_df["Economia Anualizada (R$/ano)"]],
                "Econ. Prazo": [fmt_brl(v) for v in sim_df["Economia no Prazo (R$)"]],
            }
        )
        st.dataframe(display_sim, width="stretch", hide_index=True)

    excel_sim = build_simulation_excel(
        sim_df,
        metadata={
            "modalidade": modalidade_label,
            "banco": bank_options.get(selected_cnpj, selected_cnpj),
            "principal_brl": principal_brl,
            "term_months": int(term_months),
            "offered_aa": offered_aa,
            "benchmark_aa": benchmark_aa,
        },
    )
    st.download_button(
        label="📥 Exportar Simulação para Excel (.xlsx)",
        data=excel_sim,
        file_name="simulacao_negociacao_bancaria.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
