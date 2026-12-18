"""Testes do bootstrap e auto-refresh via ETag/Last-Modified para GitHub Release."""

from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from monitor_taxas.db.connection import ensure_db_ready, get_connection
from monitor_taxas.etl.bcb_client import BCBClient
from monitor_taxas.etl.pipeline import run_sync


class _MiniFakeClient(BCBClient):
    def __init__(self, taxa_aa: float) -> None:
        super().__init__()
        self._taxa_aa = taxa_aa

    def fetch_taxas_pj(self, start_date, end_date, chunk_days=30, progress_cb=None):
        return pd.DataFrame(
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
                    "TaxaJurosAoAno": self._taxa_aa,
                    "cnpj8": "00000000",
                }
            ]
        )

    def fetch_benchmarks(self, start_date, end_date, progress_cb=None):
        daily = ((1.1365 ** (1.0 / 252.0)) - 1.0) * 100.0
        return pd.DataFrame(
            [
                {
                    "data": "2026-11-23",
                    "cdi_diario": daily,
                    "cdi_anual": 13.65,
                    "selic_diario": daily,
                    "selic_anual": 13.65,
                }
            ]
        )


def _make_gzip_snapshot(tmp_path: Path, name: str, taxa_aa: float) -> bytes:
    src_db = tmp_path / f"{name}.db"
    run_sync(
        db_path=src_db,
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 30),
        client=_MiniFakeClient(taxa_aa),
    )
    with get_connection(src_db) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    return gzip.compress(src_db.read_bytes())


class _FakeHeadResp:
    def __init__(self, status_code: int, etag: str) -> None:
        self.status_code = status_code
        self.headers = {"ETag": etag, "Last-Modified": "Mon, 14 Dec 2026 10:00:00 GMT"}


class _FakeGetResp:
    def __init__(self, status_code: int, payload: bytes, etag: str) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers = {
            "ETag": etag,
            "Last-Modified": "Mon, 14 Dec 2026 10:00:00 GMT",
            "Content-Length": str(len(payload)),
        }

    def iter_content(self, chunk_size: int = 1024):
        yield self._payload


def test_ensure_db_ready_etag_lifecycle(tmp_path: Path, monkeypatch) -> None:
    snap_v1 = _make_gzip_snapshot(tmp_path, "src_v1", 18.16)
    snap_v2 = _make_gzip_snapshot(tmp_path, "src_v2", 19.25)

    state = {"etag": '"v1"', "payload": snap_v1, "get_calls": 0, "head_fail": False}

    def _fake_head(url, allow_redirects=True, timeout=10):
        if state["head_fail"]:
            raise requests.ConnectionError("offline")
        return _FakeHeadResp(200, state["etag"])

    def _fake_get(url, stream=True, timeout=60):
        state["get_calls"] += 1
        return _FakeGetResp(200, state["payload"], state["etag"])

    monkeypatch.setattr(requests, "head", _fake_head)
    monkeypatch.setattr(requests, "get", _fake_get)

    target_db = tmp_path / "app" / "taxas.db"
    repo = "GustavoNascimento1475/monitor-taxas-bancarias"

    # 1. Boot vazio baixa v1 e cria sidecar de ETag
    db1, src1 = ensure_db_ready(target_db, release_repo=repo)
    assert db1 == target_db.resolve()
    assert src1 == "release"
    assert state["get_calls"] == 1
    meta = json.loads(target_db.with_suffix(".db.release.json").read_text(encoding="utf-8"))
    assert meta["etag"] == '"v1"'

    # 2. Mesmo ETag não dispara novo download
    _, src2 = ensure_db_ready(target_db, release_repo=repo)
    assert src2 == "release (em dia)"
    assert state["get_calls"] == 1

    # 3. Novo ETag baixa v2, substitui dados para 19.25 e limpa WAL/SHM durante a troca
    with get_connection(target_db) as conn:
        conn.execute("UPDATE fact_taxas_credito_pj SET taxa_anual_pct = 18.99;")
        conn.commit()
    state["etag"] = '"v2"'
    state["payload"] = snap_v2
    _, src3 = ensure_db_ready(target_db, release_repo=repo)
    assert src3 == "release (atualizado)"
    assert state["get_calls"] == 2
    with get_connection(target_db) as conn:
        taxa_atual = conn.execute("SELECT taxa_anual_pct FROM fact_taxas_credito_pj;").fetchone()[0]
        assert taxa_atual == 19.25
    meta2 = json.loads(target_db.with_suffix(".db.release.json").read_text(encoding="utf-8"))
    assert meta2["etag"] == '"v2"'

    # 4. Falha de rede no HEAD mantém o banco local intacto
    state["head_fail"] = True
    _, src4 = ensure_db_ready(target_db, release_repo=repo)
    assert src4 == "local"
