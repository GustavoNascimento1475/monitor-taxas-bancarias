"""Ponto de entrada do Dashboard Executivo — Monitor de Taxas Bancárias (PJ)."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

# Garante importabilidade de monitor_taxas no Streamlit Community Cloud sem pip install -e .
_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.formatting import fmt_date_br  # noqa: E402
from app.tabs.historico import render_historico_tab  # noqa: E402
from app.tabs.raio_x_dossie import render_raio_x_dossie_tab  # noqa: E402
from app.tabs.ranking_radar import render_ranking_radar_tab  # noqa: E402
from app.tabs.simulador import render_simulador_tab  # noqa: E402
from monitor_taxas.config import ALL_TIERS, DEFAULT_ACTIVE_TIERS, get_release_repo  # noqa: E402
from monitor_taxas.db.connection import ensure_db_ready, get_connection, has_fact_data  # noqa: E402
from monitor_taxas.db.queries import (  # noqa: E402
    BenchmarkKind,
    RankingMode,
    get_db_summary,
    get_radar_movimentacoes,
    get_ranking,
    list_instituicoes,
    list_modalidades,
)
from monitor_taxas.etl.pipeline import run_sync  # noqa: E402

st.set_page_config(
    page_title="Monitor de Taxas Bancárias PJ | Tesouraria",
    page_icon="🏦",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _resolve_release_repo() -> str | None:
    repo = get_release_repo()
    if repo:
        return repo
    try:
        secret_val = st.secrets.get("MONITOR_RELEASE_REPO", "")
        cleaned = str(secret_val).strip()
        return cleaned or None
    except Exception:
        return None


@st.cache_resource(ttl=6 * 3600, show_spinner=False)
def _bootstrap_database(release_repo: str | None) -> tuple[Path, str]:
    return ensure_db_ready(release_repo=release_repo)


def _trigger_sync(months: int, full_refresh: bool = False) -> None:
    with st.status("Sincronizando dados oficiais do Banco Central...", expanded=True) as status:
        progress_bar = st.progress(0.0)

        def _on_progress(msg: str, pct: float) -> None:
            status.write(msg)
            progress_bar.progress(min(1.0, max(0.0, pct)))

        res = run_sync(
            months=months,
            full_refresh=full_refresh,
            progress_cb=_on_progress,
        )
        status.update(label="Sincronização concluída!", state="complete", expanded=False)
        st.toast(res.message)
    st.cache_data.clear()
    st.cache_resource.clear()
    st.rerun()


def _render_empty_onboarding() -> None:
    st.title("🏦 Monitor de Taxas Bancárias (PJ)")
    st.info(
        "O banco de dados SQLite local ainda não contém histórico de taxas do Banco Central. "
        "Escolha uma carga inicial abaixo para começar:"
    )
    c1, c2, _ = st.columns([1, 1, 2])
    with c1:
        if st.button("⚡ Carga Rápida (6 meses)", type="primary", width="stretch"):
            _trigger_sync(months=6, full_refresh=True)
    with c2:
        if st.button("📦 Carga Completa (24 meses)", width="stretch"):
            _trigger_sync(months=24, full_refresh=True)


def main() -> None:
    db_path, source = _bootstrap_database(_resolve_release_repo())

    if not has_fact_data(db_path):
        _render_empty_onboarding()
        return

    with get_connection(db_path) as conn:
        summary = get_db_summary(conn)

        with st.sidebar:
            st.header("⚙️ Parâmetros de Tesouraria")

            only_core = st.toggle(
                "Apenas Core Tesouraria",
                value=True,
                help="Foca em Capital de Giro, Desconto de Duplicatas e Conta Garantida.",
            )
            mods_df = list_modalidades(conn, only_core=only_core)
            if mods_df.empty and only_core:
                mods_df = list_modalidades(conn, only_core=False)

            mod_map = mods_df.set_index("codigo_modalidade").to_dict("index")
            mod_codes = list(mod_map.keys())
            selected_mod = st.selectbox(
                "Modalidade de Crédito PJ",
                options=mod_codes,
                format_func=lambda c: str(mod_map[c]["nome_curto"]),
            )
            mod_meta = mod_map[selected_mod]

            selected_tiers = st.multiselect(
                "Grupos de Bancos",
                options=list(ALL_TIERS),
                default=list(DEFAULT_ACTIVE_TIERS),
                help="Filtra o universo comparável no ranking e nas bandas de mercado.",
            )
            active_tiers = selected_tiers if selected_tiers else None

            inst_df = list_instituicoes(conn, tiers=active_tiers)
            inst_all_df = list_instituicoes(conn, tiers=None)
            all_bank_map = inst_all_df.set_index("cnpj8")["nome_exibicao"].to_dict()

            relationship_cnpjs = st.multiselect(
                "Meus Bancos de Relacionamento",
                options=list(all_bank_map.keys()),
                default=[],
                format_func=lambda c: all_bank_map.get(c, c),
                help="Destaca seus bancos parceiros nos gráficos e tabelas.",
            )

            bench_choice = st.radio(
                "Benchmark de Referência",
                options=["CDI", "Selic Over"],
                horizontal=True,
            )
            benchmark: BenchmarkKind = "selic" if bench_choice == "Selic Over" else "cdi"

            mode_choice = st.radio(
                "Base do Ranking",
                options=["Última Janela (5 d.u.)", "Média 30 dias"],
                horizontal=False,
            )
            mode: RankingMode = "avg30d" if mode_choice.startswith("Média") else "latest"

            hide_outliers = st.toggle(
                "Ocultar spreads negativos / outliers",
                value=True,
                help=(
                    "Mantém todos os dados brutos no SQLite, mas oculta da análise: "
                    "(1) taxas abaixo do benchmark (spread multiplicativo < 0, exceto ACC em USD) e "
                    "(2) quando há 8+ bancos no grupo, taxas extremas acima de max(Q3 + 3×IQR, P99)."
                ),
            )

            st.divider()
            st.caption(
                f"**Cobertura BCB:** {fmt_date_br(str(summary['min_data_inicio']))} a "
                f"{fmt_date_br(str(summary['max_data_fim']))}\n\n"
                f"**Registros:** {int(summary['total_taxas']):,}".replace(",", ".")
                + f" | **Bancos:** {summary['total_bancos']}"
                + f"\n\n**Origem DB:** {source}"
            )
            if st.button("🔄 Atualizar dados do BCB", width="stretch"):
                _trigger_sync(months=24, full_refresh=False)

        # Cabeçalho principal
        st.title("🏦 Monitor de Taxas Bancárias (PJ)")
        st.caption(
            "Inteligência de crédito corporativo com dados oficiais do Banco Central (TaxaJuros & SGS) "
            "para negociação de spreads em Tesouraria."
        )

        # Notas metodológicas contextuais
        indexador = str(mod_meta["indexador"])
        if indexador == "Moeda Estrangeira":
            st.warning(
                "Modalidade referenciada em **Moeda Estrangeira (ACC/USD)**: a taxa divulgada pelo BCB "
                "reflete cupom cambial/dólar e não deve ser comparada diretamente com spread sobre CDI em reais."
            )
        elif indexador == "Pré-fixado":
            st.info(
                f"Nota metodológica (**Pré-fixado**): o spread apresentado mede o diferencial entre a taxa "
                f"efetiva anualizada contratada e o **{bench_choice} spot** vigente nos mesmos 5 dias úteis."
            )

        ranking_df = get_ranking(
            conn=conn,
            codigo_modalidade=selected_mod,
            benchmark=benchmark,
            mode=mode,
            tiers=active_tiers,
            hide_outliers=hide_outliers,
        )
        radar_30d_df = get_radar_movimentacoes(
            conn=conn,
            codigo_modalidade=selected_mod,
            benchmark=benchmark,
            lookback_days=30,
            tiers=active_tiers,
            hide_outliers=hide_outliers,
        )
        radar_90d_df = get_radar_movimentacoes(
            conn=conn,
            codigo_modalidade=selected_mod,
            benchmark=benchmark,
            lookback_days=90,
            tiers=active_tiers,
            hide_outliers=hide_outliers,
        )

        tab1, tab2, tab3, tab4 = st.tabs(
            [
                "📊 Ranking & Radar",
                "📈 Evolução Histórica",
                "🏦 Raio-X do Banco & Dossiê",
                "🧮 Simulador de Negociação",
            ]
        )

        with tab1:
            render_ranking_radar_tab(
                ranking_df=ranking_df,
                radar_30d_df=radar_30d_df,
                radar_90d_df=radar_90d_df,
                benchmark_label=bench_choice,
                mode_label=mode_choice,
                modalidade_label=str(mod_meta["nome_curto"]),
                relationship_cnpjs=relationship_cnpjs,
            )

        with tab2:
            render_historico_tab(
                conn=conn,
                codigo_modalidade=selected_mod,
                modalidade_label=str(mod_meta["nome_curto"]),
                benchmark=benchmark,
                benchmark_label=bench_choice,
                tiers=active_tiers,
                instituicoes_df=inst_df if not inst_df.empty else inst_all_df,
                relationship_cnpjs=relationship_cnpjs,
                hide_outliers=hide_outliers,
            )

        with tab3:
            render_raio_x_dossie_tab(
                conn=conn,
                instituicoes_df=inst_df if not inst_df.empty else inst_all_df,
                ranking_df=ranking_df,
                codigo_modalidade=selected_mod,
                modalidade_label=str(mod_meta["nome_curto"]),
                benchmark=benchmark,
                benchmark_label=bench_choice,
                mode=mode,
                mode_label=mode_choice,
                tiers=active_tiers,
                only_core=only_core,
                hide_outliers=hide_outliers,
                relationship_cnpjs=relationship_cnpjs,
            )

        with tab4:
            render_simulador_tab(
                ranking_df=ranking_df,
                modalidade_label=str(mod_meta["nome_curto"]),
                benchmark_label=bench_choice,
            )


if __name__ == "__main__":
    main()
