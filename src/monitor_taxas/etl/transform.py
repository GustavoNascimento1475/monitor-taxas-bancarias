"""Normalização, classificação de tiers/modalidades e alinhamento temporal de benchmarks."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from monitor_taxas.config import (
    BANK_TIERS_PATH,
    MODALIDADES_CATALOG,
    TIER_COOP,
    TIER_OUTROS,
)
from monitor_taxas.finance import geometric_annualized_from_daily

_COOP_KEYWORDS = ("COOP", "SICOOB", "SICREDI", "UNICRED", "CRESOL", "AILOS", "CONFESOL")


def load_bank_tiers(path: Path | None = None) -> dict[str, dict[str, str]]:
    """Carrega o dicionário de classificação de bancos por cnpj8."""
    target = path or BANK_TIERS_PATH
    if not target.exists():
        return {}
    raw = json.loads(target.read_text(encoding="utf-8"))
    return {str(k).strip().zfill(8): v for k, v in raw.items()}


def _clean_display_name(nome_bcb: str) -> str:
    """Padroniza nome do BCB para exibição quando não houver apelido explícito."""
    cleaned = re.sub(r"\s+", " ", nome_bcb.strip())
    cleaned = re.sub(r"\bBCO\b", "Banco", cleaned)
    cleaned = re.sub(r"\bS\.?A\.?$", "S.A.", cleaned)
    return cleaned


def _infer_tier(cnpj8: str, nome_bcb: str, tiers_map: dict[str, dict[str, str]]) -> tuple[str, str]:
    """Retorna (nome_exibicao, tier_banco) a partir do JSON ou heurística de cooperativas."""
    if cnpj8 in tiers_map:
        entry = tiers_map[cnpj8]
        return entry["nome_exibicao"], entry["tier"]

    upper = nome_bcb.upper()
    if any(kw in upper for kw in _COOP_KEYWORDS):
        return _clean_display_name(nome_bcb), TIER_COOP

    return _clean_display_name(nome_bcb), TIER_OUTROS


def _infer_modalidade_meta(codigo: str, nome_bcb: str) -> dict[str, object]:
    """Resolve metadados de exibição/classificação da modalidade com fallback automático."""
    if codigo in MODALIDADES_CATALOG:
        meta = MODALIDADES_CATALOG[codigo]
        return {
            "codigo_modalidade": codigo,
            "nome_bcb": nome_bcb,
            "nome_curto": meta.nome_curto,
            "categoria": meta.categoria,
            "indexador": meta.indexador,
            "is_core_tesouraria": 1 if meta.is_core_tesouraria else 0,
        }

    upper = nome_bcb.upper()
    if "MOEDA ESTRANGEIRA" in upper or "CAMBIO" in upper or "CÂMBIO" in upper:
        indexador = "Moeda Estrangeira"
    elif "PÓS-FIXADO" in upper or "POS-FIXADO" in upper or "FLUTUANTE" in upper:
        indexador = "Pós-fixado"
    else:
        indexador = "Pré-fixado"

    return {
        "codigo_modalidade": codigo,
        "nome_bcb": nome_bcb,
        "nome_curto": nome_bcb[:60],
        "categoria": "Outras PJ",
        "indexador": indexador,
        "is_core_tesouraria": 0,
    }


def clean_taxas_df(df_raw: pd.DataFrame) -> pd.DataFrame:
    """Limpa, valida tipos e deduplica o DataFrame bruto retornado pelo endpoint ConsultaUnificada."""
    if df_raw is None or df_raw.empty:
        return pd.DataFrame(
            columns=[
                "data_inicio",
                "data_fim",
                "codigo_modalidade",
                "nome_modalidade",
                "cnpj8",
                "instituicao",
                "posicao_bcb",
                "taxa_mensal_pct",
                "taxa_anual_pct",
            ]
        )

    df = df_raw.copy()
    out = pd.DataFrame()
    out["data_inicio"] = pd.to_datetime(df["InicioPeriodo"], errors="coerce").dt.strftime(
        "%Y-%m-%d"
    )
    out["data_fim"] = pd.to_datetime(df["FimPeriodo"], errors="coerce").dt.strftime("%Y-%m-%d")
    out["codigo_modalidade"] = df["codigoModalidade"].astype(str).str.strip()
    out["nome_modalidade"] = df["Modalidade"].astype(str).str.strip()
    out["cnpj8"] = (
        df["cnpj8"].astype(str).str.strip().str.replace(r"\.0$", "", regex=True).str.zfill(8)
    )
    out["instituicao"] = df["InstituicaoFinanceira"].astype(str).str.strip()
    out["posicao_bcb"] = pd.to_numeric(df["Posicao"], errors="coerce").astype("Int64")
    out["taxa_mensal_pct"] = pd.to_numeric(df["TaxaJurosAoMes"], errors="coerce")
    out["taxa_anual_pct"] = pd.to_numeric(df["TaxaJurosAoAno"], errors="coerce")

    out = out.dropna(
        subset=[
            "data_inicio",
            "data_fim",
            "codigo_modalidade",
            "cnpj8",
            "taxa_mensal_pct",
            "taxa_anual_pct",
        ]
    )
    out = out[
        (out["codigo_modalidade"] != "")
        & (out["codigo_modalidade"] != "None")
        & (out["cnpj8"] != "0000None")
    ]
    out = out.drop_duplicates(
        subset=["data_inicio", "data_fim", "codigo_modalidade", "cnpj8"],
        keep="last",
    ).reset_index(drop=True)
    return out


def build_dim_instituicoes(
    df_clean: pd.DataFrame,
    tiers_map: dict[str, dict[str, str]] | None = None,
) -> pd.DataFrame:
    """Constrói dim_instituicoes com nome amigável e tier bancário."""
    if df_clean.empty:
        return pd.DataFrame(
            columns=["cnpj8", "nome_bcb", "nome_exibicao", "tier_banco", "updated_at"]
        )

    tiers = tiers_map if tiers_map is not None else load_bank_tiers()
    now_iso = datetime.now(UTC).isoformat(timespec="seconds")

    unique_banks = df_clean.sort_values("data_inicio").drop_duplicates(
        subset=["cnpj8"], keep="last"
    )[["cnpj8", "instituicao"]]
    rows = []
    for row in unique_banks.itertuples(index=False):
        nome_exibicao, tier = _infer_tier(row.cnpj8, row.instituicao, tiers)
        rows.append(
            {
                "cnpj8": row.cnpj8,
                "nome_bcb": row.instituicao,
                "nome_exibicao": nome_exibicao,
                "tier_banco": tier,
                "updated_at": now_iso,
            }
        )
    return pd.DataFrame(rows)


def build_dim_modalidades(df_clean: pd.DataFrame) -> pd.DataFrame:
    """Constrói dim_modalidades usando catálogo curado e fallback seguro."""
    if df_clean.empty:
        return pd.DataFrame(
            columns=[
                "codigo_modalidade",
                "nome_bcb",
                "nome_curto",
                "categoria",
                "indexador",
                "is_core_tesouraria",
            ]
        )

    unique_mods = df_clean.sort_values("data_inicio").drop_duplicates(
        subset=["codigo_modalidade"], keep="last"
    )[["codigo_modalidade", "nome_modalidade"]]
    rows = [
        _infer_modalidade_meta(row.codigo_modalidade, row.nome_modalidade)
        for row in unique_mods.itertuples(index=False)
    ]
    return pd.DataFrame(rows)


def build_window_benchmarks(
    windows_df: pd.DataFrame,
    benchmarks_df: pd.DataFrame,
) -> pd.DataFrame:
    """Calcula CDI e Selic anualizados exatos para cada janela [data_inicio, data_fim]."""
    if windows_df.empty or benchmarks_df.empty:
        return pd.DataFrame(
            columns=["data_inicio", "data_fim", "cdi_anual_pct", "selic_anual_pct", "n_dias_uteis"]
        )

    b_sorted = benchmarks_df.sort_values("data").reset_index(drop=True)
    unique_windows = windows_df[["data_inicio", "data_fim"]].drop_duplicates()

    rows: list[dict[str, object]] = []
    for win in unique_windows.itertuples(index=False):
        mask = (b_sorted["data"] >= win.data_inicio) & (b_sorted["data"] <= win.data_fim)
        sub = b_sorted.loc[mask]

        if sub.empty:
            # Fallback para último dia útil anterior caso a janela só tenha feriados ou lag SGS
            prior = b_sorted.loc[b_sorted["data"] <= win.data_fim].tail(1)
            if prior.empty:
                continue
            cdi_val = (
                float(prior["cdi_anual"].iloc[0]) if pd.notna(prior["cdi_anual"].iloc[0]) else None
            )
            selic_val = (
                float(prior["selic_anual"].iloc[0])
                if pd.notna(prior["selic_anual"].iloc[0])
                else None
            )
            rows.append(
                {
                    "data_inicio": win.data_inicio,
                    "data_fim": win.data_fim,
                    "cdi_anual_pct": cdi_val,
                    "selic_anual_pct": selic_val,
                    "n_dias_uteis": 0,
                }
            )
            continue

        cdi_daily = sub["cdi_diario"].dropna().tolist()
        selic_daily = sub["selic_diario"].dropna().tolist()

        cdi_aa = geometric_annualized_from_daily(cdi_daily)
        if cdi_aa is None and not sub["cdi_anual"].dropna().empty:
            cdi_aa = float(sub["cdi_anual"].dropna().mean())

        selic_aa = geometric_annualized_from_daily(selic_daily)
        if selic_aa is None and not sub["selic_anual"].dropna().empty:
            selic_aa = float(sub["selic_anual"].dropna().mean())

        rows.append(
            {
                "data_inicio": win.data_inicio,
                "data_fim": win.data_fim,
                "cdi_anual_pct": cdi_aa,
                "selic_anual_pct": selic_aa,
                "n_dias_uteis": int(max(len(cdi_daily), len(selic_daily), len(sub))),
            }
        )

    return pd.DataFrame(rows)
