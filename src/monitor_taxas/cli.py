"""Interface de linha de comando (CLI) do Monitor de Taxas Bancárias."""

from __future__ import annotations

import argparse
import gzip
import shutil
from datetime import date
from pathlib import Path

from monitor_taxas.config import get_db_path
from monitor_taxas.db.connection import get_connection, init_db
from monitor_taxas.etl.pipeline import run_sync


def _cmd_sync(args: argparse.Namespace) -> int:
    start_dt = date.fromisoformat(args.start_date) if args.start_date else None
    end_dt = date.fromisoformat(args.end_date) if args.end_date else None

    def _printer(msg: str, pct: float) -> None:
        print(f"[{int(pct * 100):3d}%] {msg}")

    result = run_sync(
        db_path=args.db,
        months=args.months,
        start_date=start_dt,
        end_date=end_dt,
        full_refresh=args.full,
        progress_cb=_printer,
    )
    print(f"OK | DB: {result.db_path} | {result.message}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    db_path = get_db_path(args.db)
    if not db_path.exists():
        print(f"Banco não encontrado em: {db_path}")
        return 1

    init_db(db_path)
    with get_connection(db_path) as conn:
        stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total_taxas,
                COUNT(DISTINCT cnpj8) AS total_bancos,
                COUNT(DISTINCT codigo_modalidade) AS total_modalidades,
                MIN(data_inicio) AS min_data,
                MAX(data_inicio) AS max_data
            FROM fact_taxas_credito_pj;
            """
        ).fetchone()
        bench = conn.execute(
            """
            SELECT COUNT(*) AS dias_sgs, MIN(data) AS min_sgs, MAX(data) AS max_sgs
            FROM fact_benchmarks_diarios;
            """
        ).fetchone()
        last_run = conn.execute(
            """
            SELECT id, started_at, finished_at, status, rows_upserted, message
            FROM etl_runs
            ORDER BY id DESC
            LIMIT 1;
            """
        ).fetchone()

    size_mb = db_path.stat().st_size / (1024 * 1024)
    print(f"Banco: {db_path} ({size_mb:.2f} MB)")
    print(
        f"Taxas PJ: {stats['total_taxas']} linhas | "
        f"{stats['total_bancos']} bancos | "
        f"{stats['total_modalidades']} modalidades"
    )
    print(f"Período TaxaJuros: {stats['min_data']} -> {stats['max_data']}")
    print(f"Benchmarks SGS: {bench['dias_sgs']} dias ({bench['min_sgs']} -> {bench['max_sgs']})")
    if last_run:
        print(
            f"Última execução (#{last_run['id']}): {last_run['status']} | "
            f"rows={last_run['rows_upserted']} | {last_run['message']}"
        )
    return 0


def _cmd_export_gzip(args: argparse.Namespace) -> int:
    db_path = get_db_path(args.db)
    if not db_path.exists():
        print(f"Banco não encontrado em: {db_path}")
        return 1

    out_path = Path(args.out).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with get_connection(db_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        conn.execute("VACUUM;")

    with db_path.open("rb") as fin, gzip.open(out_path, "wb", compresslevel=9) as fout:
        shutil.copyfileobj(fin, fout)

    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Snapshot compactado salvo em: {out_path} ({size_mb:.2f} MB)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="monitor-taxas",
        description="CLI do Monitor de Taxas Bancárias PJ (BCB -> SQLite).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Sincroniza taxas PJ e CDI/Selic do BCB para o SQLite.")
    p_sync.add_argument(
        "--months", type=int, default=24, help="Janela inicial em meses (padrão: 24)."
    )
    p_sync.add_argument("--start-date", type=str, default=None, help="Data inicial YYYY-MM-DD.")
    p_sync.add_argument("--end-date", type=str, default=None, help="Data final YYYY-MM-DD.")
    p_sync.add_argument("--full", action="store_true", help="Força recarga completa da janela.")
    p_sync.add_argument("--db", type=str, default=None, help="Caminho explícito para o SQLite.")
    p_sync.set_defaults(func=_cmd_sync)

    p_status = sub.add_parser("status", help="Exibe estatísticas do banco SQLite local.")
    p_status.add_argument("--db", type=str, default=None, help="Caminho explícito para o SQLite.")
    p_status.set_defaults(func=_cmd_status)

    p_gz = sub.add_parser(
        "export-gzip",
        help="Executa VACUUM e gera arquivo .db.gz para publicação em GitHub Release.",
    )
    p_gz.add_argument("--db", type=str, default=None, help="Caminho explícito para o SQLite.")
    p_gz.add_argument(
        "--out",
        type=str,
        default="data/taxas.db.gz",
        help="Destino do arquivo compactado (padrão: data/taxas.db.gz).",
    )
    p_gz.set_defaults(func=_cmd_export_gzip)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
