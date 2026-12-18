"""Testes das views SQL e da camada de consultas analíticas (queries.py)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from monitor_taxas.config import TIER_MEDIOS, TIER_S1
from monitor_taxas.db.connection import get_connection
from monitor_taxas.db.queries import (
    get_db_summary,
    get_historico_spreads,
    get_radar_movimentacoes,
    get_raio_x_banco,
    get_ranking,
    list_modalidades,
)
from monitor_taxas.etl.bcb_client import BCBClient
from monitor_taxas.etl.pipeline import run_sync


class _MultiWindowFakeClient(BCBClient):
    def __init__(self, taxas_df: pd.DataFrame, bench_df: pd.DataFrame) -> None:
        super().__init__()
        self._taxas_df = taxas_df
        self._bench_df = bench_df

    def fetch_taxas_pj(self, start_date, end_date, chunk_days=30, progress_cb=None):
        return self._taxas_df.copy()

    def fetch_benchmarks(self, start_date, end_date, progress_cb=None):
        return self._bench_df.copy()


def _seed_db(db_path: Path) -> None:
    d_latest = date(2026, 11, 30)
    d_30d = d_latest - timedelta(days=30)
    d_90d = d_latest - timedelta(days=90)

    records = []
    for dt, bb_aa, itau_aa, safra_aa, outlier_aa in [
        (d_90d, 22.0, 23.0, 20.0, 10.0),  # 10.0 é spread negativo (< CDI 13.65%)
        (d_30d, 21.0, 23.5, 19.5, 10.0),
        (d_latest, 19.0, 24.0, 18.5, 10.0),
    ]:
        end_dt = dt + timedelta(days=4)
        for mod_code, mod_name in [
            ("210101", "Capital de giro com prazo até 365 dias - Prefixado"),
            ("301101", "Desconto de duplicatas - Prefixado"),
        ]:
            for cnpj, nome, taxa_aa in [
                ("00000000", "BCO DO BRASIL S.A.", bb_aa),
                ("60701190", "ITAÚ UNIBANCO S.A.", itau_aa),
                ("58160789", "BCO SAFRA S.A.", safra_aa),
                ("88888881", "BCO SUBSIDIADO S.A.", outlier_aa),
            ]:
                taxa_am = ((1.0 + taxa_aa / 100.0) ** (1.0 / 12.0) - 1.0) * 100.0
                records.append(
                    {
                        "InicioPeriodo": dt.isoformat(),
                        "FimPeriodo": end_dt.isoformat(),
                        "codigoSegmento": "2",
                        "Segmento": "Pessoa Jurídica",
                        "codigoModalidade": mod_code,
                        "Modalidade": mod_name,
                        "Posicao": 1,
                        "InstituicaoFinanceira": nome,
                        "TaxaJurosAoMes": round(taxa_am, 4),
                        "TaxaJurosAoAno": taxa_aa,
                        "cnpj8": cnpj,
                    }
                )

    daily_cdi = ((1.1365 ** (1.0 / 252.0)) - 1.0) * 100.0
    bench_rows = []
    for dt in (d_90d, d_30d, d_latest):
        for offset in range(5):
            cur = (dt + timedelta(days=offset)).isoformat()
            bench_rows.append(
                {
                    "data": cur,
                    "cdi_diario": daily_cdi,
                    "cdi_anual": 13.65,
                    "selic_diario": daily_cdi,
                    "selic_anual": 13.65,
                }
            )

    run_sync(
        db_path=db_path,
        start_date=d_90d,
        end_date=d_latest,
        client=_MultiWindowFakeClient(pd.DataFrame(records), pd.DataFrame(bench_rows)),
    )


def test_queries_ranking_radar_historico_raiox(tmp_path: Path) -> None:
    db_path = tmp_path / "analytics.db"
    _seed_db(db_path)

    with get_connection(db_path) as conn:
        summary = get_db_summary(conn)
        assert summary["total_taxas"] == 24
        assert summary["total_bancos"] == 4
        assert summary["total_modalidades"] == 2

        mods = list_modalidades(conn, only_core=True)
        assert len(mods) == 2

        # Ranking sem outliers remove BCO SUBSIDIADO (taxa 10% < CDI 13.65%)
        rk = get_ranking(
            conn,
            codigo_modalidade="210101",
            benchmark="cdi",
            mode="latest",
            tiers=[TIER_S1, TIER_MEDIOS],
            hide_outliers=True,
        )
        assert list(rk["cnpj8"]) == ["58160789", "00000000", "60701190"]
        assert list(rk["rank_grupo"]) == [1, 2, 3]

        # BB caiu de 21% -> 19% em 30d -> delta_spread_30d_bps negativo
        bb_row = rk.loc[rk["cnpj8"] == "00000000"].iloc[0]
        assert bb_row["delta_spread_30d_bps"] < 0

        # Média 30 dias deve funcionar e agregar múltiplas janelas
        rk_30 = get_ranking(
            conn,
            codigo_modalidade="210101",
            benchmark="cdi",
            mode="avg30d",
            tiers=[TIER_S1, TIER_MEDIOS],
            hide_outliers=True,
        )
        assert len(rk_30) == 3

        # Radar 30d deve trazer BB como maior redução de spread
        radar = get_radar_movimentacoes(
            conn,
            codigo_modalidade="210101",
            lookback_days=30,
            tiers=[TIER_S1, TIER_MEDIOS],
        )
        assert radar.iloc[0]["cnpj8"] == "00000000"
        assert radar.iloc[0]["delta_spread_bps"] < 0

        # Histórico com bandas P25-P75 e benchmark diário
        df_b, df_bandas, df_bench = get_historico_spreads(
            conn,
            codigo_modalidade="210101",
            tiers=[TIER_S1, TIER_MEDIOS],
        )
        assert len(df_bandas) == 3
        assert not df_b.empty
        assert not df_bench.empty

        # Raio-X do Banco Safra (Top Quartil nas 2 modalidades)
        rx = get_raio_x_banco(
            conn,
            cnpj8="58160789",
            peer_tiers=[TIER_S1, TIER_MEDIOS],
            only_core=True,
        )
        assert len(rx) == 2
        assert all(rx["posicao_pares"] == 1)
        assert pytest.approx(rx.iloc[0]["taxa_anual_pct"]) == 18.5
