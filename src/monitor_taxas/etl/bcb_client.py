"""Cliente resiliente para as APIs públicas do Banco Central (TaxaJuros Olinda e SGS)."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, timedelta

import pandas as pd
from bcb import TaxaJuros, sgs

from monitor_taxas.config import SGS_SERIES

ProgressCallback = Callable[[str, float], None]


def _iter_date_chunks(start_date: date, end_date: date, chunk_days: int) -> list[tuple[date, date]]:
    """Divide um intervalo de datas em blocos fechados consecutivos de no máximo chunk_days."""
    if start_date > end_date:
        return []
    chunks: list[tuple[date, date]] = []
    cur = start_date
    step = timedelta(days=max(1, chunk_days) - 1)
    while cur <= end_date:
        chunk_end = min(cur + step, end_date)
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return chunks


class BCBClient:
    """Wrapper com chunking e retry exponencial para python-bcb (TaxaJuros e SGS)."""

    def __init__(self, max_retries: int = 3, retry_base_seconds: float = 1.5) -> None:
        self.max_retries = max_retries
        self.retry_base_seconds = retry_base_seconds

    def _with_retry(self, fn: Callable[[], pd.DataFrame]) -> pd.DataFrame:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                result = fn()
                return result if result is not None else pd.DataFrame()
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries - 1:
                    time.sleep(self.retry_base_seconds * (2**attempt))
        assert last_exc is not None
        raise last_exc

    def fetch_taxas_pj(
        self,
        start_date: date,
        end_date: date,
        chunk_days: int = 30,
        progress_cb: ProgressCallback | None = None,
    ) -> pd.DataFrame:
        """Extrai taxas médias de crédito PJ do endpoint ConsultaUnificada em blocos mensais."""
        chunks = _iter_date_chunks(start_date, end_date, chunk_days=chunk_days)
        if not chunks:
            return pd.DataFrame()

        em = TaxaJuros()
        ep = em.get_endpoint("ConsultaUnificada")
        frames: list[pd.DataFrame] = []

        for idx, (c_start, c_end) in enumerate(chunks, start=1):
            if progress_cb is not None:
                progress_cb(
                    f"Buscando TaxaJuros PJ ({c_start.isoformat()} a {c_end.isoformat()})...",
                    idx / max(1, len(chunks)) * 0.65,
                )

            def _fetch(s: date = c_start, e: date = c_end) -> pd.DataFrame:
                return (
                    ep.query()
                    .filter(
                        ep.codigoSegmento == "2",
                        ep.InicioPeriodo >= s.isoformat(),
                        ep.InicioPeriodo <= e.isoformat(),
                    )
                    .collect()
                )

            df_chunk = self._with_retry(_fetch)
            if not df_chunk.empty:
                frames.append(df_chunk)

        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True)

    def fetch_benchmarks(
        self,
        start_date: date,
        end_date: date,
        progress_cb: ProgressCallback | None = None,
    ) -> pd.DataFrame:
        """Extrai séries diárias e anualizadas de CDI e Selic Over do BCB SGS."""
        padded_start = start_date - timedelta(days=15)
        padded_end = end_date + timedelta(days=15)
        chunks = _iter_date_chunks(padded_start, padded_end, chunk_days=365)
        if not chunks:
            return pd.DataFrame()

        frames: list[pd.DataFrame] = []
        for idx, (c_start, c_end) in enumerate(chunks, start=1):
            if progress_cb is not None:
                progress_cb(
                    f"Buscando CDI/Selic SGS ({c_start.isoformat()} a {c_end.isoformat()})...",
                    0.65 + (idx / max(1, len(chunks))) * 0.2,
                )

            def _fetch_all(s: date = c_start, e: date = c_end) -> pd.DataFrame:
                return sgs.get(SGS_SERIES, start=s.isoformat(), end=e.isoformat())

            try:
                df_chunk = self._with_retry(_fetch_all)
            except Exception:
                # Fallback resiliente: busca série por série e faz outer join por data
                series_frames: list[pd.DataFrame] = []
                for col_name, code in SGS_SERIES.items():
                    try:
                        df_s = self._with_retry(
                            lambda c=code, n=col_name, s=c_start, e=c_end: sgs.get(
                                {n: c}, start=s.isoformat(), end=e.isoformat()
                            )
                        )
                        if not df_s.empty:
                            series_frames.append(df_s)
                    except Exception:
                        continue
                if not series_frames:
                    raise
                df_chunk = pd.concat(series_frames, axis=1)

            if not df_chunk.empty:
                df_chunk = df_chunk.copy()
                df_chunk.index = pd.to_datetime(df_chunk.index)
                df_chunk = df_chunk.reset_index().rename(columns={"Date": "data", "index": "data"})
                if "data" not in df_chunk.columns:
                    df_chunk = df_chunk.rename(columns={df_chunk.columns[0]: "data"})
                frames.append(df_chunk)

        if not frames:
            return pd.DataFrame()

        combined = pd.concat(frames, ignore_index=True)
        combined["data"] = pd.to_datetime(combined["data"], errors="coerce").dt.strftime("%Y-%m-%d")
        combined = combined.dropna(subset=["data"])
        for col in SGS_SERIES:
            if col not in combined.columns:
                combined[col] = pd.NA
            combined[col] = pd.to_numeric(combined[col], errors="coerce")

        combined = (
            combined.groupby("data", as_index=False)[list(SGS_SERIES.keys())]
            .last()
            .sort_values("data")
            .reset_index(drop=True)
        )
        return combined
