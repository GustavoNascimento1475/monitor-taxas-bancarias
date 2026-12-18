"""Orquestração incremental e idempotente do pipeline ETL BCB -> SQLite."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from monitor_taxas.db.connection import get_connection, init_db
from monitor_taxas.etl.bcb_client import BCBClient, ProgressCallback
from monitor_taxas.etl.transform import (
    build_dim_instituicoes,
    build_dim_modalidades,
    build_window_benchmarks,
    clean_taxas_df,
)


@dataclass(frozen=True)
class SyncResult:
    """Resumo da execução do pipeline de sincronização."""

    db_path: Path
    status: str
    start_date: date
    end_date: date
    rows_upserted: int
    benchmarks_days: int
    windows_updated: int
    message: str


def _resolve_start_date(
    conn: sqlite3.Connection,
    end_date: date,
    months: int,
    explicit_start: date | None,
    full_refresh: bool,
) -> date:
    if explicit_start is not None:
        return explicit_start

    if not full_refresh:
        row = conn.execute(
            "SELECT MAX(data_inicio) AS max_dt FROM fact_taxas_credito_pj;"
        ).fetchone()
        if row is not None and row["max_dt"]:
            max_dt = date.fromisoformat(row["max_dt"])
            # Overlap de 7 dias garante captura de revisões e janelas recém-fechadas
            return max_dt - timedelta(days=7)

    return end_date - timedelta(days=max(1, months) * 30)


def _upsert_dim_instituicoes(conn: sqlite3.Connection, df: pd.DataFrame) -> None:
    if df.empty:
        return
    records = list(
        df[["cnpj8", "nome_bcb", "nome_exibicao", "tier_banco", "updated_at"]].itertuples(
            index=False, name=None
        )
    )
    conn.executemany(
        """
        INSERT INTO dim_instituicoes (cnpj8, nome_bcb, nome_exibicao, tier_banco, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(cnpj8) DO UPDATE SET
            nome_bcb = excluded.nome_bcb,
            nome_exibicao = excluded.nome_exibicao,
            tier_banco = excluded.tier_banco,
            updated_at = excluded.updated_at;
        """,
        records,
    )


def _upsert_dim_modalidades(conn: sqlite3.Connection, df: pd.DataFrame) -> None:
    if df.empty:
        return
    records = list(
        df[
            [
                "codigo_modalidade",
                "nome_bcb",
                "nome_curto",
                "categoria",
                "indexador",
                "is_core_tesouraria",
            ]
        ].itertuples(index=False, name=None)
    )
    conn.executemany(
        """
        INSERT INTO dim_modalidades (
            codigo_modalidade, nome_bcb, nome_curto, categoria, indexador, is_core_tesouraria
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(codigo_modalidade) DO UPDATE SET
            nome_bcb = excluded.nome_bcb,
            nome_curto = excluded.nome_curto,
            categoria = excluded.categoria,
            indexador = excluded.indexador,
            is_core_tesouraria = excluded.is_core_tesouraria;
        """,
        records,
    )


def _upsert_fact_taxas(conn: sqlite3.Connection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    records = [
        (
            row.data_inicio,
            row.data_fim,
            row.codigo_modalidade,
            row.cnpj8,
            None if pd.isna(row.posicao_bcb) else int(row.posicao_bcb),
            float(row.taxa_mensal_pct),
            float(row.taxa_anual_pct),
        )
        for row in df.itertuples(index=False)
    ]
    conn.executemany(
        """
        INSERT INTO fact_taxas_credito_pj (
            data_inicio, data_fim, codigo_modalidade, cnpj8,
            posicao_bcb, taxa_mensal_pct, taxa_anual_pct
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(data_inicio, data_fim, codigo_modalidade, cnpj8) DO UPDATE SET
            posicao_bcb = excluded.posicao_bcb,
            taxa_mensal_pct = excluded.taxa_mensal_pct,
            taxa_anual_pct = excluded.taxa_anual_pct;
        """,
        records,
    )
    return len(records)


def _upsert_benchmarks_diarios(conn: sqlite3.Connection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    records = [
        (
            row.data,
            None if pd.isna(row.cdi_diario) else float(row.cdi_diario),
            None if pd.isna(row.cdi_anual) else float(row.cdi_anual),
            None if pd.isna(row.selic_diario) else float(row.selic_diario),
            None if pd.isna(row.selic_anual) else float(row.selic_anual),
        )
        for row in df.itertuples(index=False)
    ]
    conn.executemany(
        """
        INSERT INTO fact_benchmarks_diarios (
            data, cdi_diario_pct, cdi_anual_pct, selic_diario_pct, selic_anual_pct
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(data) DO UPDATE SET
            cdi_diario_pct = COALESCE(excluded.cdi_diario_pct, fact_benchmarks_diarios.cdi_diario_pct),
            cdi_anual_pct = COALESCE(excluded.cdi_anual_pct, fact_benchmarks_diarios.cdi_anual_pct),
            selic_diario_pct = COALESCE(excluded.selic_diario_pct, fact_benchmarks_diarios.selic_diario_pct),
            selic_anual_pct = COALESCE(excluded.selic_anual_pct, fact_benchmarks_diarios.selic_anual_pct);
        """,
        records,
    )
    return len(records)


def _upsert_benchmarks_janela(conn: sqlite3.Connection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    records = [
        (
            row.data_inicio,
            row.data_fim,
            None if pd.isna(row.cdi_anual_pct) else float(row.cdi_anual_pct),
            None if pd.isna(row.selic_anual_pct) else float(row.selic_anual_pct),
            int(row.n_dias_uteis),
        )
        for row in df.itertuples(index=False)
    ]
    conn.executemany(
        """
        INSERT INTO fact_benchmarks_janela (
            data_inicio, data_fim, cdi_anual_pct, selic_anual_pct, n_dias_uteis
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(data_inicio, data_fim) DO UPDATE SET
            cdi_anual_pct = excluded.cdi_anual_pct,
            selic_anual_pct = excluded.selic_anual_pct,
            n_dias_uteis = excluded.n_dias_uteis;
        """,
        records,
    )
    return len(records)


def run_sync(
    db_path: Path | str | None = None,
    months: int = 24,
    start_date: date | None = None,
    end_date: date | None = None,
    full_refresh: bool = False,
    client: BCBClient | None = None,
    progress_cb: ProgressCallback | None = None,
) -> SyncResult:
    """Executa o pipeline ETL completo (ou incremental) e registra auditoria em etl_runs."""
    resolved_db = init_db(db_path)
    bcb_client = client or BCBClient()
    effective_end = end_date or date.today()
    started_at = datetime.now(UTC).isoformat(timespec="seconds")

    with get_connection(resolved_db) as conn:
        effective_start = _resolve_start_date(
            conn=conn,
            end_date=effective_end,
            months=months,
            explicit_start=start_date,
            full_refresh=full_refresh,
        )
        cursor = conn.execute(
            """
            INSERT INTO etl_runs (started_at, status, min_data_inicio, max_data_inicio, rows_upserted)
            VALUES (?, 'running', ?, ?, 0);
            """,
            (started_at, effective_start.isoformat(), effective_end.isoformat()),
        )
        run_id = int(cursor.lastrowid)
        conn.commit()

    try:
        raw_taxas = bcb_client.fetch_taxas_pj(
            start_date=effective_start,
            end_date=effective_end,
            progress_cb=progress_cb,
        )
        clean_taxas = clean_taxas_df(raw_taxas)

        bench_start = effective_start
        if not clean_taxas.empty:
            min_win = date.fromisoformat(clean_taxas["data_inicio"].min())
            bench_start = min(bench_start, min_win)

        bench_daily = bcb_client.fetch_benchmarks(
            start_date=bench_start,
            end_date=effective_end,
            progress_cb=progress_cb,
        )

        if progress_cb is not None:
            progress_cb("Persistindo dados e recalculando spreads no SQLite...", 0.9)

        with get_connection(resolved_db) as conn:
            dim_inst = build_dim_instituicoes(clean_taxas)
            dim_mod = build_dim_modalidades(clean_taxas)

            _upsert_dim_instituicoes(conn, dim_inst)
            _upsert_dim_modalidades(conn, dim_mod)
            rows_upserted = _upsert_fact_taxas(conn, clean_taxas)
            bench_days = _upsert_benchmarks_diarios(conn, bench_daily)

            # Recalcula janelas usando todo o histórico de benchmarks diários no SQLite
            all_windows = pd.read_sql_query(
                "SELECT DISTINCT data_inicio, data_fim FROM fact_taxas_credito_pj;",
                conn,
            )
            all_bench = pd.read_sql_query(
                """
                SELECT
                    data,
                    cdi_diario_pct AS cdi_diario,
                    cdi_anual_pct AS cdi_anual,
                    selic_diario_pct AS selic_diario,
                    selic_anual_pct AS selic_anual
                FROM fact_benchmarks_diarios
                ORDER BY data ASC;
                """,
                conn,
            )
            win_bench = build_window_benchmarks(all_windows, all_bench)
            windows_updated = _upsert_benchmarks_janela(conn, win_bench)

            finished_at = datetime.now(UTC).isoformat(timespec="seconds")
            min_data = clean_taxas["data_inicio"].min() if not clean_taxas.empty else None
            max_data = clean_taxas["data_inicio"].max() if not clean_taxas.empty else None
            msg = (
                f"Sincronização concluída ({effective_start.isoformat()} a {effective_end.isoformat()}): "
                f"{rows_upserted} taxas, {bench_days} dias SGS, {windows_updated} janelas."
            )
            conn.execute(
                """
                UPDATE etl_runs
                SET finished_at = ?,
                    status = 'success',
                    min_data_inicio = COALESCE(?, min_data_inicio),
                    max_data_inicio = COALESCE(?, max_data_inicio),
                    rows_upserted = ?,
                    message = ?
                WHERE id = ?;
                """,
                (finished_at, min_data, max_data, rows_upserted, msg, run_id),
            )
            conn.commit()

        if progress_cb is not None:
            progress_cb("Sincronização finalizada!", 1.0)

        return SyncResult(
            db_path=resolved_db,
            status="success",
            start_date=effective_start,
            end_date=effective_end,
            rows_upserted=rows_upserted,
            benchmarks_days=bench_days,
            windows_updated=windows_updated,
            message=msg,
        )
    except Exception as exc:
        finished_at = datetime.now(UTC).isoformat(timespec="seconds")
        with get_connection(resolved_db) as conn:
            conn.execute(
                """
                UPDATE etl_runs
                SET finished_at = ?,
                    status = 'error',
                    message = ?
                WHERE id = ?;
                """,
                (finished_at, str(exc), run_id),
            )
            conn.commit()
        raise
