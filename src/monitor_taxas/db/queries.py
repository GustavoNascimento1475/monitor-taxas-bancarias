"""Consultas analíticas em SQLite para ranking, radar, evolução histórica e raio-X por banco."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Literal

import numpy as np
import pandas as pd

BenchmarkKind = Literal["cdi", "selic"]
RankingMode = Literal["latest", "avg30d"]


def _bench_cols(benchmark: BenchmarkKind) -> tuple[str, str, str, str]:
    if benchmark == "selic":
        return (
            "selic_anual_pct",
            "spread_mult_selic_pct",
            "spread_add_selic_pct",
            "spread_add_selic_bps",
        )
    return (
        "cdi_anual_pct",
        "spread_mult_cdi_pct",
        "spread_add_cdi_pct",
        "spread_add_cdi_bps",
    )


def _pct_col(benchmark: BenchmarkKind) -> str:
    return "pct_selic" if benchmark == "selic" else "pct_cdi"


def _apply_outlier_filter(df: pd.DataFrame) -> pd.DataFrame:
    """Remove spreads negativos (exceto Moeda Estrangeira) e outliers estatísticos extremos."""
    if df.empty:
        return df

    filtered = df.copy()
    if "indexador" in filtered.columns:
        is_fx = filtered["indexador"] == "Moeda Estrangeira"
    else:
        is_fx = pd.Series(False, index=filtered.index)

    if "spread_mult_pct" in filtered.columns:
        valid_spread = (
            filtered["spread_mult_pct"].isna() | (filtered["spread_mult_pct"] >= 0.0) | is_fx
        )
        filtered = filtered.loc[valid_spread].copy()

    if len(filtered) >= 8 and "taxa_anual_pct" in filtered.columns:
        q1 = float(filtered["taxa_anual_pct"].quantile(0.25))
        q3 = float(filtered["taxa_anual_pct"].quantile(0.75))
        iqr = q3 - q1
        p99 = float(filtered["taxa_anual_pct"].quantile(0.99))
        upper_cap = max(q3 + 3.0 * iqr, p99)
        filtered = filtered.loc[filtered["taxa_anual_pct"] <= upper_cap].copy()

    return filtered


def _standardize_benchmark_columns(df: pd.DataFrame, benchmark: BenchmarkKind) -> pd.DataFrame:
    if df.empty:
        return df
    b_col, sm_col, sa_col, sb_col = _bench_cols(benchmark)
    p_col = _pct_col(benchmark)
    out = df.copy()
    out["benchmark_anual_pct"] = pd.to_numeric(out[b_col], errors="coerce")
    out["spread_mult_pct"] = pd.to_numeric(out[sm_col], errors="coerce")
    out["spread_add_pct"] = pd.to_numeric(out[sa_col], errors="coerce")
    out["spread_add_bps"] = pd.to_numeric(out[sb_col], errors="coerce")
    out["spread_mult_bps"] = out["spread_mult_pct"] * 100.0
    out["pct_benchmark"] = pd.to_numeric(out[p_col], errors="coerce")
    return out


def get_db_summary(conn: sqlite3.Connection) -> dict[str, object]:
    """Retorna métricas gerais do banco para cabeçalho e status na sidebar."""
    stats = conn.execute(
        """
        SELECT
            COUNT(*) AS total_taxas,
            COUNT(DISTINCT cnpj8) AS total_bancos,
            COUNT(DISTINCT codigo_modalidade) AS total_modalidades,
            MIN(data_inicio) AS min_data_inicio,
            MAX(data_inicio) AS max_data_inicio,
            MAX(data_fim) AS max_data_fim
        FROM fact_taxas_credito_pj;
        """
    ).fetchone()
    last_run = conn.execute(
        """
        SELECT started_at, finished_at, status, rows_upserted, message
        FROM etl_runs
        WHERE status = 'success'
        ORDER BY id DESC
        LIMIT 1;
        """
    ).fetchone()

    return {
        "total_taxas": int(stats["total_taxas"]) if stats else 0,
        "total_bancos": int(stats["total_bancos"]) if stats else 0,
        "total_modalidades": int(stats["total_modalidades"]) if stats else 0,
        "min_data_inicio": stats["min_data_inicio"] if stats else None,
        "max_data_inicio": stats["max_data_inicio"] if stats else None,
        "max_data_fim": stats["max_data_fim"] if stats else None,
        "last_sync_at": last_run["finished_at"] if last_run else None,
        "last_sync_message": last_run["message"] if last_run else None,
    }


def list_modalidades(conn: sqlite3.Connection, only_core: bool = True) -> pd.DataFrame:
    """Lista modalidades disponíveis em dim_modalidades ordenadas por relevância."""
    where = "WHERE is_core_tesouraria = 1" if only_core else ""
    return pd.read_sql_query(
        f"""
        SELECT
            codigo_modalidade,
            nome_bcb,
            nome_curto,
            categoria,
            indexador,
            is_core_tesouraria
        FROM dim_modalidades
        {where}
        ORDER BY is_core_tesouraria DESC, categoria ASC, nome_curto ASC;
        """,
        conn,
    )


def list_instituicoes(
    conn: sqlite3.Connection,
    tiers: list[str] | None = None,
) -> pd.DataFrame:
    """Lista instituições cadastradas filtradas opcionalmente por tier."""
    if tiers:
        placeholders = ",".join("?" for _ in tiers)
        sql = f"""
            SELECT cnpj8, nome_bcb, nome_exibicao, tier_banco
            FROM dim_instituicoes
            WHERE tier_banco IN ({placeholders})
            ORDER BY nome_exibicao ASC;
        """
        return pd.read_sql_query(sql, conn, params=tiers)

    return pd.read_sql_query(
        """
        SELECT cnpj8, nome_bcb, nome_exibicao, tier_banco
        FROM dim_instituicoes
        ORDER BY nome_exibicao ASC;
        """,
        conn,
    )


def _snapshot_for_lookback(
    conn: sqlite3.Connection,
    codigo_modalidade: str,
    ref_date_iso: str,
    lookback_days: int,
    benchmark: BenchmarkKind,
    tiers: list[str] | None,
    hide_outliers: bool,
) -> pd.DataFrame:
    """Busca o snapshot mais próximo de (ref_date - lookback_days) para calcular deltas."""
    target_iso = (date.fromisoformat(ref_date_iso) - timedelta(days=lookback_days)).isoformat()
    row = conn.execute(
        """
        SELECT MAX(data_inicio) AS snap_date
        FROM fact_taxas_credito_pj
        WHERE codigo_modalidade = ? AND data_inicio <= ?;
        """,
        (codigo_modalidade, target_iso),
    ).fetchone()
    if row is None or not row["snap_date"]:
        return pd.DataFrame()

    snap_date = row["snap_date"]
    params: list[object] = [codigo_modalidade, snap_date]
    tier_clause = ""
    if tiers:
        placeholders = ",".join("?" for _ in tiers)
        tier_clause = f"AND tier_banco IN ({placeholders})"
        params.extend(tiers)

    df = pd.read_sql_query(
        f"""
        SELECT *
        FROM vw_taxas_com_spread
        WHERE codigo_modalidade = ?
          AND data_inicio = ?
          {tier_clause};
        """,
        conn,
        params=params,
    )
    if df.empty:
        return df
    df = _standardize_benchmark_columns(df, benchmark)
    if hide_outliers:
        df = _apply_outlier_filter(df)
    if df.empty:
        return df
    df = df.sort_values(
        by=["spread_mult_pct", "taxa_anual_pct"], ascending=[True, True], na_position="last"
    ).reset_index(drop=True)
    df["rank_past"] = np.arange(1, len(df) + 1)
    return df[["cnpj8", "data_inicio", "spread_mult_pct", "taxa_anual_pct", "rank_past"]]


def get_ranking(
    conn: sqlite3.Connection,
    codigo_modalidade: str,
    benchmark: BenchmarkKind = "cdi",
    mode: RankingMode = "latest",
    tiers: list[str] | None = None,
    cnpj8_filter: list[str] | None = None,
    hide_outliers: bool = True,
) -> pd.DataFrame:
    """Retorna o ranking da modalidade com recálculo de posição no grupo e deltas 30d/90d."""
    view_name = "vw_ranking_media_30d" if mode == "avg30d" else "vw_ranking_atual"
    clauses = ["codigo_modalidade = ?"]
    params: list[object] = [codigo_modalidade]

    if tiers:
        placeholders = ",".join("?" for _ in tiers)
        clauses.append(f"tier_banco IN ({placeholders})")
        params.extend(tiers)

    if cnpj8_filter:
        placeholders = ",".join("?" for _ in cnpj8_filter)
        clauses.append(f"cnpj8 IN ({placeholders})")
        params.extend(cnpj8_filter)

    where_sql = " AND ".join(clauses)
    df = pd.read_sql_query(f"SELECT * FROM {view_name} WHERE {where_sql};", conn, params=params)
    if df.empty:
        return df

    df = _standardize_benchmark_columns(df, benchmark)
    if hide_outliers:
        df = _apply_outlier_filter(df)
    if df.empty:
        return df

    df = df.sort_values(
        by=["spread_mult_pct", "taxa_anual_pct"],
        ascending=[True, True],
        na_position="last",
    ).reset_index(drop=True)
    n_total = len(df)
    df["rank_grupo"] = np.arange(1, n_total + 1)
    df["percentil_grupo"] = (
        (df["rank_grupo"] - 1) / max(1, n_total - 1) * 100.0 if n_total > 1 else 0.0
    )

    ref_date = str(df["data_inicio"].iloc[0])
    for lb_days, suffix in ((30, "30d"), (90, "90d")):
        snap = _snapshot_for_lookback(
            conn=conn,
            codigo_modalidade=codigo_modalidade,
            ref_date_iso=ref_date,
            lookback_days=lb_days,
            benchmark=benchmark,
            tiers=tiers if not cnpj8_filter else None,
            hide_outliers=hide_outliers,
        )
        if snap.empty:
            df[f"delta_spread_{suffix}_bps"] = np.nan
            df[f"delta_rank_{suffix}"] = np.nan
        else:
            snap_renamed = snap.rename(
                columns={
                    "spread_mult_pct": f"_past_spread_{suffix}",
                    "rank_past": f"_past_rank_{suffix}",
                }
            )[["cnpj8", f"_past_spread_{suffix}", f"_past_rank_{suffix}"]]
            df = df.merge(snap_renamed, on="cnpj8", how="left")
            df[f"delta_spread_{suffix}_bps"] = (
                df["spread_mult_pct"] - df[f"_past_spread_{suffix}"]
            ) * 100.0
            df[f"delta_rank_{suffix}"] = df[f"_past_rank_{suffix}"] - df["rank_grupo"]
            df = df.drop(columns=[f"_past_spread_{suffix}", f"_past_rank_{suffix}"])

    return df


def get_radar_movimentacoes(
    conn: sqlite3.Connection,
    codigo_modalidade: str,
    benchmark: BenchmarkKind = "cdi",
    lookback_days: int = 30,
    tiers: list[str] | None = None,
    hide_outliers: bool = True,
) -> pd.DataFrame:
    """Retorna movimentações de spread (quem mais reduziu vs ampliou) na janela escolhida."""
    ranking = get_ranking(
        conn=conn,
        codigo_modalidade=codigo_modalidade,
        benchmark=benchmark,
        mode="latest",
        tiers=tiers,
        hide_outliers=hide_outliers,
    )
    if ranking.empty:
        return ranking

    suffix = "90d" if lookback_days >= 90 else "30d"
    delta_col = f"delta_spread_{suffix}_bps"
    rank_col = f"delta_rank_{suffix}"

    movs = ranking.dropna(subset=[delta_col]).copy()
    if movs.empty:
        return movs

    movs["delta_spread_bps"] = movs[delta_col]
    movs["delta_rank"] = movs[rank_col]
    return movs.sort_values("delta_spread_bps", ascending=True).reset_index(drop=True)


def get_historico_spreads(
    conn: sqlite3.Connection,
    codigo_modalidade: str,
    benchmark: BenchmarkKind = "cdi",
    cnpj8_list: list[str] | None = None,
    tiers: list[str] | None = None,
    start_date: str | None = None,
    hide_outliers: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Retorna séries por banco, bandas interquartis de mercado e série diária do benchmark."""
    clauses = ["codigo_modalidade = ?"]
    params: list[object] = [codigo_modalidade]

    if start_date:
        clauses.append("data_inicio >= ?")
        params.append(start_date)

    if tiers:
        placeholders = ",".join("?" for _ in tiers)
        clauses.append(f"tier_banco IN ({placeholders})")
        params.extend(tiers)

    where_sql = " AND ".join(clauses)
    df_all = pd.read_sql_query(
        f"""
        SELECT *
        FROM vw_taxas_com_spread
        WHERE {where_sql}
        ORDER BY data_inicio ASC;
        """,
        conn,
        params=params,
    )
    if df_all.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    df_all = _standardize_benchmark_columns(df_all, benchmark)
    if hide_outliers:
        df_all = _apply_outlier_filter(df_all)

    if df_all.empty:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    df_bandas = (
        df_all.groupby("data_inicio", as_index=False)
        .agg(
            min_spread=("spread_mult_pct", "min"),
            p25_spread=("spread_mult_pct", lambda s: float(s.quantile(0.25))),
            mediana_spread=("spread_mult_pct", "median"),
            p75_spread=("spread_mult_pct", lambda s: float(s.quantile(0.75))),
            p25_taxa_aa=("taxa_anual_pct", lambda s: float(s.quantile(0.25))),
            mediana_taxa_aa=("taxa_anual_pct", "median"),
            p75_taxa_aa=("taxa_anual_pct", lambda s: float(s.quantile(0.75))),
            n_bancos=("cnpj8", "nunique"),
        )
        .sort_values("data_inicio")
        .reset_index(drop=True)
    )

    if cnpj8_list:
        df_bancos = df_all.loc[df_all["cnpj8"].isin(cnpj8_list)].copy()
    else:
        # Seleciona os 5 bancos mais competitivos na última data disponível por padrão
        latest_dt = df_all["data_inicio"].max()
        top5 = (
            df_all.loc[df_all["data_inicio"] == latest_dt]
            .sort_values("spread_mult_pct", ascending=True)
            .head(5)["cnpj8"]
            .tolist()
        )
        df_bancos = df_all.loc[df_all["cnpj8"].isin(top5)].copy()

    min_dt = str(df_all["data_inicio"].min())
    max_dt = str(df_all["data_fim"].max())
    bench_col = "selic_anual_pct" if benchmark == "selic" else "cdi_anual_pct"
    df_bench = pd.read_sql_query(
        f"""
        SELECT
            data,
            {bench_col} AS benchmark_anual_pct
        FROM fact_benchmarks_diarios
        WHERE data >= ? AND data <= ? AND {bench_col} IS NOT NULL
        ORDER BY data ASC;
        """,
        conn,
        params=[min_dt, max_dt],
    )

    return df_bancos.reset_index(drop=True), df_bandas, df_bench


def get_raio_x_banco(
    conn: sqlite3.Connection,
    cnpj8: str,
    benchmark: BenchmarkKind = "cdi",
    mode: RankingMode = "latest",
    peer_tiers: list[str] | None = None,
    only_core: bool = False,
    hide_outliers: bool = True,
) -> pd.DataFrame:
    """Visão cross-modalidade de um banco comparando sua posição frente aos pares."""
    view_name = "vw_ranking_media_30d" if mode == "avg30d" else "vw_ranking_atual"
    core_clause = "AND is_core_tesouraria = 1" if only_core else ""
    df_all = pd.read_sql_query(
        f"SELECT * FROM {view_name} WHERE 1=1 {core_clause};",
        conn,
    )
    if df_all.empty:
        return pd.DataFrame()

    df_all = _standardize_benchmark_columns(df_all, benchmark)
    bank_mods = df_all.loc[df_all["cnpj8"] == cnpj8, "codigo_modalidade"].unique().tolist()
    if not bank_mods:
        return pd.DataFrame()

    rows: list[dict[str, object]] = []
    for cod_mod in bank_mods:
        mod_df = df_all.loc[df_all["codigo_modalidade"] == cod_mod].copy()
        bank_row_df = mod_df.loc[mod_df["cnpj8"] == cnpj8]
        if bank_row_df.empty:
            continue
        bank_row = bank_row_df.iloc[0]

        peers = mod_df.copy()
        if peer_tiers:
            peers = peers.loc[(peers["tier_banco"].isin(peer_tiers)) | (peers["cnpj8"] == cnpj8)]
        if hide_outliers:
            peers_filtered = _apply_outlier_filter(peers)
            if not peers_filtered.empty and cnpj8 in peers_filtered["cnpj8"].values:
                peers = peers_filtered

        peers = peers.sort_values(
            by=["spread_mult_pct", "taxa_anual_pct"], ascending=[True, True], na_position="last"
        ).reset_index(drop=True)
        peers["pos"] = np.arange(1, len(peers) + 1)

        pos_banco = int(peers.loc[peers["cnpj8"] == cnpj8, "pos"].iloc[0])
        total_pares = len(peers)
        p25 = float(peers["spread_mult_pct"].quantile(0.25))
        mediana = float(peers["spread_mult_pct"].median())
        p75 = float(peers["spread_mult_pct"].quantile(0.75))
        melhor = float(peers["spread_mult_pct"].min())
        spread_banco = float(bank_row["spread_mult_pct"])

        if spread_banco <= p25:
            status_rel = "Top Quartil (≤ P25)"
        elif spread_banco <= mediana:
            status_rel = "Abaixo da Mediana"
        elif spread_banco <= p75:
            status_rel = "Acima da Mediana"
        else:
            status_rel = "Quartil Mais Caro (> P75)"

        rows.append(
            {
                "codigo_modalidade": cod_mod,
                "modalidade_curta": bank_row["modalidade_curta"],
                "categoria": bank_row["categoria"],
                "indexador": bank_row["indexador"],
                "is_core_tesouraria": int(bank_row["is_core_tesouraria"]),
                "data_inicio": bank_row["data_inicio"],
                "data_fim": bank_row["data_fim"],
                "banco": bank_row["banco"],
                "tier_banco": bank_row["tier_banco"],
                "taxa_mensal_pct": float(bank_row["taxa_mensal_pct"]),
                "taxa_anual_pct": float(bank_row["taxa_anual_pct"]),
                "benchmark_anual_pct": float(bank_row["benchmark_anual_pct"])
                if pd.notna(bank_row["benchmark_anual_pct"])
                else np.nan,
                "spread_mult_pct": spread_banco,
                "spread_mult_bps": spread_banco * 100.0,
                "spread_add_bps": float(bank_row["spread_add_bps"])
                if pd.notna(bank_row["spread_add_bps"])
                else np.nan,
                "pct_benchmark": float(bank_row["pct_benchmark"])
                if pd.notna(bank_row["pct_benchmark"])
                else np.nan,
                "melhor_spread_pct": melhor,
                "p25_spread_pct": p25,
                "mediana_spread_pct": mediana,
                "p75_spread_pct": p75,
                "gap_vs_mediana_bps": (spread_banco - mediana) * 100.0,
                "gap_vs_p25_bps": (spread_banco - p25) * 100.0,
                "posicao_pares": pos_banco,
                "total_pares": total_pares,
                "posicionamento": status_rel,
            }
        )

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values(
        by=["is_core_tesouraria", "gap_vs_mediana_bps"], ascending=[False, True]
    ).reset_index(drop=True)
