"""Testes de integração offline do pipeline ETL completo (incremental e idempotente)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from monitor_taxas.db.connection import get_connection
from monitor_taxas.etl.bcb_client import BCBClient
from monitor_taxas.etl.pipeline import run_sync


class FakeBCBClient(BCBClient):
    """Cliente fake em memória para simular extrações do BCB sem acesso à internet."""

    def __init__(self, taxas_df: pd.DataFrame, bench_df: pd.DataFrame) -> None:
        super().__init__()
        self._taxas_df = taxas_df
        self._bench_df = bench_df

    def fetch_taxas_pj(self, start_date, end_date, chunk_days=30, progress_cb=None):
        df = self._taxas_df.copy()
        mask = (df["InicioPeriodo"] >= start_date.isoformat()) & (
            df["InicioPeriodo"] <= end_date.isoformat()
        )
        return df.loc[mask].reset_index(drop=True)

    def fetch_benchmarks(self, start_date, end_date, progress_cb=None):
        return self._bench_df.copy()


def _sample_bcb_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    taxas = pd.DataFrame(
        [
            {
                "InicioPeriodo": "2026-11-23",
                "FimPeriodo": "2026-11-27",
                "codigoSegmento": "2",
                "Segmento": "Pessoa Jurídica",
                "codigoModalidade": "210101",
                "Modalidade": "Capital de giro com prazo até 365 dias - Prefixado",
                "Posicao": 1,
                "InstituicaoFinanceira": "BCO DO BRASIL S.A.",
                "TaxaJurosAoMes": 1.40,
                "TaxaJurosAoAno": 18.16,
                "cnpj8": "00000000",
            },
            {
                "InicioPeriodo": "2026-11-23",
                "FimPeriodo": "2026-11-27",
                "codigoSegmento": "2",
                "Segmento": "Pessoa Jurídica",
                "codigoModalidade": "210101",
                "Modalidade": "Capital de giro com prazo até 365 dias - Prefixado",
                "Posicao": 2,
                "InstituicaoFinanceira": "ITAÚ UNIBANCO S.A.",
                "TaxaJurosAoMes": 1.65,
                "TaxaJurosAoAno": 21.70,
                "cnpj8": "60701190",
            },
        ]
    )
    daily_cdi = ((1.1365 ** (1.0 / 252.0)) - 1.0) * 100.0
    bench = pd.DataFrame(
        [
            {
                "data": d,
                "cdi_diario": daily_cdi,
                "cdi_anual": 13.65,
                "selic_diario": daily_cdi,
                "selic_anual": 13.65,
            }
            for d in ("2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27")
        ]
    )
    return taxas, bench


def test_pipeline_initial_and_idempotent_incremental_sync(tmp_path: Path) -> None:
    db_path = tmp_path / "test_taxas.db"
    taxas_df, bench_df = _sample_bcb_frames()
    fake = FakeBCBClient(taxas_df, bench_df)

    res1 = run_sync(
        db_path=db_path,
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 30),
        client=fake,
    )
    assert res1.status == "success"
    assert res1.rows_upserted == 2
    assert res1.windows_updated == 1

    # Segunda execução incremental (com sobreposição de 7 dias) não deve duplicar registros
    res2 = run_sync(
        db_path=db_path,
        end_date=date(2026, 11, 30),
        client=fake,
    )
    assert res2.status == "success"
    assert res2.start_date == date(2026, 11, 16)

    with get_connection(db_path) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM fact_taxas_credito_pj;").fetchone()[0]
        runs = conn.execute("SELECT COUNT(*) FROM etl_runs WHERE status='success';").fetchone()[0]
        assert cnt == 2
        assert runs == 2
