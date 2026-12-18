"""Aba 3: Raio-X Cross-Modalidade por Banco e Exportação de Dossiê."""

from __future__ import annotations

import sqlite3

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.formatting import (
    NEGATIVE_COLOR,
    POSITIVE_COLOR,
    apply_adaptive_plotly_layout,
    fmt_bps,
    fmt_date_br,
    fmt_pct,
)
from monitor_taxas.db.queries import (
    BenchmarkKind,
    RankingMode,
    get_historico_spreads,
    get_raio_x_banco,
)
from monitor_taxas.export.dossier import build_bank_dossier_excel, dataframe_to_csv_bytes


def render_raio_x_dossie_tab(
    conn: sqlite3.Connection,
    instituicoes_df: pd.DataFrame,
    ranking_df: pd.DataFrame,
    codigo_modalidade: str,
    modalidade_label: str,
    benchmark: BenchmarkKind,
    benchmark_label: str,
    mode: RankingMode,
    mode_label: str,
    tiers: list[str] | None,
    only_core: bool,
    hide_outliers: bool,
    relationship_cnpjs: list[str],
) -> None:
    """Renderiza diagnóstico completo por instituição e gera dossiê Excel/CSV."""
    if instituicoes_df.empty:
        st.info("Nenhuma instituição disponível para os filtros selecionados.")
        return

    bank_map = instituicoes_df.set_index("cnpj8")["nome_exibicao"].to_dict()
    cnpjs = list(bank_map.keys())
    default_idx = 0
    for rel in relationship_cnpjs:
        if rel in cnpjs:
            default_idx = cnpjs.index(rel)
            break

    col_sel, col_scope = st.columns([2, 1])
    with col_sel:
        selected_cnpj = st.selectbox(
            "Selecione a instituição para o Raio-X",
            options=cnpjs,
            index=default_idx,
            format_func=lambda c: bank_map.get(c, c),
            key="raiox_bank_select",
        )
    with col_scope:
        all_mods_toggle = st.checkbox(
            "Incluir modalidades fora do Core Tesouraria",
            value=not only_core,
            key="raiox_all_mods",
        )

    raio_x_df = get_raio_x_banco(
        conn=conn,
        cnpj8=selected_cnpj,
        benchmark=benchmark,
        mode=mode,
        peer_tiers=tiers,
        only_core=not all_mods_toggle,
        hide_outliers=hide_outliers,
    )

    banco_nome = bank_map.get(selected_cnpj, selected_cnpj)
    if raio_x_df.empty:
        st.warning(f"{banco_nome} não possui operações recentes registradas no recorte atual.")
        return

    top_quartil_cnt = int((raio_x_df["posicionamento"] == "Top Quartil (≤ P25)").sum())
    abaixo_med_cnt = int((raio_x_df["gap_vs_mediana_bps"] <= 0).sum())
    melhor_linha = raio_x_df.sort_values("gap_vs_mediana_bps", ascending=True).iloc[0]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Modalidades Ativas", str(len(raio_x_df)))
    k2.metric("No Top Quartil (≤ P25)", f"{top_quartil_cnt}/{len(raio_x_df)}")
    k3.metric("Abaixo da Mediana", f"{abaixo_med_cnt}/{len(raio_x_df)}")
    k4.metric(
        "Linha Mais Competitiva",
        str(melhor_linha["modalidade_curta"]),
        delta=f"{fmt_bps(float(melhor_linha['gap_vs_mediana_bps']), signed=True)} vs mediana",
        delta_color="inverse",
    )

    # Gráfico divergente: Gap vs Mediana dos pares em bps
    plot_df = raio_x_df.sort_values("gap_vs_mediana_bps", ascending=False)
    colors = [POSITIVE_COLOR if v <= 0 else NEGATIVE_COLOR for v in plot_df["gap_vs_mediana_bps"]]
    fig = go.Figure(
        go.Bar(
            x=plot_df["gap_vs_mediana_bps"],
            y=plot_df["modalidade_curta"],
            orientation="h",
            marker_color=colors,
            text=[fmt_bps(v, signed=True) for v in plot_df["gap_vs_mediana_bps"]],
            textposition="outside",
        )
    )
    fig.add_vline(x=0, line_width=1.5, line_color="#94A3B8")
    apply_adaptive_plotly_layout(
        fig,
        title=f"{banco_nome} — Distância do Spread vs Mediana dos Pares (bps)",
        x_title="Gap vs Mediana (bps — negativo = mais barato que os pares)",
        height=max(320, 34 * len(plot_df) + 100),
    )
    fig.update_layout(hovermode="y unified", margin={"l": 20, "r": 70, "t": 54, "b": 40})
    st.plotly_chart(fig, width="stretch")

    # Tabela detalhada cross-modalidade
    st.subheader(f"Matriz de Competitividade — {banco_nome}")
    st.dataframe(
        pd.DataFrame(
            {
                "Modalidade PJ": raio_x_df["modalidade_curta"],
                "Indexador": raio_x_df["indexador"],
                "Taxa (% a.m.)": [fmt_pct(v, suffix="") for v in raio_x_df["taxa_mensal_pct"]],
                "Taxa (% a.a.)": [fmt_pct(v, suffix="") for v in raio_x_df["taxa_anual_pct"]],
                f"Spread ({benchmark_label})": [
                    fmt_pct(v, suffix="") for v in raio_x_df["spread_mult_pct"]
                ],
                "P25 Pares": [fmt_pct(v, suffix="") for v in raio_x_df["p25_spread_pct"]],
                "Mediana Pares": [fmt_pct(v, suffix="") for v in raio_x_df["mediana_spread_pct"]],
                "Gap vs Mediana": [
                    fmt_bps(v, signed=True) for v in raio_x_df["gap_vs_mediana_bps"]
                ],
                "Posição": [
                    f"#{int(r.posicao_pares)}/{int(r.total_pares)}"
                    for r in raio_x_df.itertuples(index=False)
                ],
                "Leitura": raio_x_df["posicionamento"],
            }
        ),
        width="stretch",
        hide_index=True,
    )

    # Exportação do Dossiê de Negociação
    st.divider()
    st.subheader("Exportar Dossiê de Negociação")
    st.caption(
        "Gere um pacote pronto para reunião com o gerente do banco contendo o Raio-X "
        "cross-modalidade, comparativo completo com pares e histórico de 90 dias."
    )

    df_hist_banco, _, _ = get_historico_spreads(
        conn=conn,
        codigo_modalidade=codigo_modalidade,
        benchmark=benchmark,
        cnpj8_list=[selected_cnpj],
        tiers=None,
        hide_outliers=False,
    )
    periodo_txt = (
        f"{fmt_date_br(str(raio_x_df['data_inicio'].iloc[0]))} a "
        f"{fmt_date_br(str(raio_x_df['data_fim'].iloc[0]))}"
    )
    tiers_txt = ", ".join(tiers) if tiers else "Todas as instituições"

    excel_bytes = build_bank_dossier_excel(
        banco_nome=banco_nome,
        raio_x_df=raio_x_df,
        ranking_df=ranking_df,
        historico_df=df_hist_banco,
        metadata={
            "benchmark_label": benchmark_label,
            "mode_label": mode_label,
            "modalidade_label": modalidade_label,
            "periodo": periodo_txt,
            "tiers_label": tiers_txt,
        },
    )
    csv_bytes = dataframe_to_csv_bytes(raio_x_df)
    safe_slug = banco_nome.lower().replace(" ", "_").replace("/", "_")

    dl1, dl2, _ = st.columns([1, 1, 2])
    with dl1:
        st.download_button(
            label="📥 Baixar Dossiê Excel (.xlsx)",
            data=excel_bytes,
            file_name=f"dossie_negociacao_{safe_slug}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            width="stretch",
        )
    with dl2:
        st.download_button(
            label="📄 Baixar Raio-X CSV (.csv)",
            data=csv_bytes,
            file_name=f"raiox_{safe_slug}.csv",
            mime="text/csv",
            width="stretch",
        )
