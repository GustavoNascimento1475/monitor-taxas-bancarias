"""Formatação financeira PT-BR e helpers visuais adaptativos para Plotly."""

from __future__ import annotations

import re
from datetime import date

import pandas as pd
import plotly.graph_objects as go

PALETTE = [
    "#2563EB",  # Azul cobalto
    "#10B981",  # Esmeralda
    "#F59E0B",  # Âmbar
    "#EF4444",  # Coral
    "#8B5CF6",  # Violeta
    "#06B6D4",  # Ciano
    "#EC4899",  # Magenta
    "#84CC16",  # Lima
]

HIGHLIGHT_COLOR = "#F59E0B"
PRIMARY_COLOR = "#2563EB"
POSITIVE_COLOR = "#10B981"
NEGATIVE_COLOR = "#EF4444"
MUTED_BAND_FILL = "rgba(37, 99, 235, 0.14)"
MUTED_LINE = "rgba(148, 163, 184, 0.65)"


def _is_missing(val: object) -> bool:
    return val is None or (isinstance(val, float) and pd.isna(val)) or pd.isna(val)


def fmt_pt_number(val: float | int | None, decimals: int = 2, signed: bool = False) -> str:
    """Formata número com separador de milhar '.' e decimal ','."""
    if _is_missing(val):
        return "—"
    num = float(val)  # type: ignore[arg-type]
    prefix = "+" if signed and num > 0 else ""
    formatted = f"{num:,.{decimals}f}"
    formatted = formatted.replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{prefix}{formatted}"


def fmt_pct(
    val: float | None,
    decimals: int = 2,
    suffix: str = "%",
    signed: bool = False,
) -> str:
    """Formata percentual no padrão brasileiro."""
    if _is_missing(val):
        return "—"
    return f"{fmt_pt_number(val, decimals=decimals, signed=signed)}{suffix}"


def fmt_bps(val: float | None, signed: bool = False) -> str:
    """Formata basis points inteiros (ex: +280 bps)."""
    if _is_missing(val):
        return "—"
    num = float(val)  # type: ignore[arg-type]
    prefix = "+" if signed and num > 0 else ""
    formatted = f"{round(num):,}".replace(",", ".")
    return f"{prefix}{formatted} bps"


def fmt_brl(val: float | None, decimals: int = 2) -> str:
    """Formata moeda em Reais (R$ 150.000,00)."""
    if _is_missing(val):
        return "—"
    num = float(val)  # type: ignore[arg-type]
    sign = "-" if num < 0 else ""
    return f"{sign}R$ {fmt_pt_number(abs(num), decimals=decimals)}"


def parse_brl_amount(raw: str) -> float | None:
    """Faz parse de valor monetário em formato BR/US com separador de milhares."""
    if not isinstance(raw, str):
        return None
    cleaned = re.sub(r"[R$\s\u00a0]", "", raw.strip())
    if not cleaned or not re.fullmatch(r"[0-9.,]+", cleaned) or re.search(r"[.,]{2}", cleaned):
        return None
    if cleaned.startswith((".", ",")) or cleaned.endswith((".", ",")):
        return None

    has_dot = "." in cleaned
    has_comma = "," in cleaned

    try:
        if has_dot and has_comma:
            if cleaned.rfind(",") > cleaned.rfind("."):
                # Ex: 1.500.000,50
                normalized = cleaned.replace(".", "").replace(",", ".")
            else:
                # Ex: 1,500,000.50
                normalized = cleaned.replace(",", "")
            return float(normalized)

        if has_comma:
            parts = cleaned.split(",")
            if len(parts) > 2 or (len(parts[-1]) == 3 and parts[0] != "0"):
                # Ex: 1,000,000 ou 500,000 -> separador de milhar
                return float("".join(parts))
            return float(cleaned.replace(",", "."))

        if has_dot:
            parts = cleaned.split(".")
            if len(parts) > 2 or (len(parts[-1]) == 3 and parts[0] != "0"):
                # Ex: 1.000.000 ou 500.000 -> separador de milhar BR
                return float("".join(parts))
            return float(cleaned)

        return float(cleaned)
    except ValueError:
        return None


def fmt_date_br(iso_str: str | None) -> str:
    """Converte YYYY-MM-DD para DD/MM/YYYY."""
    if not iso_str:
        return "—"
    try:
        return date.fromisoformat(str(iso_str)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(iso_str)


def apply_adaptive_plotly_layout(
    fig: go.Figure,
    title: str = "",
    y_title: str = "",
    x_title: str = "",
    y2_title: str | None = None,
    height: int = 440,
) -> go.Figure:
    """Aplica layout minimalista transparente adaptável ao tema Claro/Escuro do Streamlit."""
    layout_kwargs: dict[str, object] = {
        "title": {"text": title, "font": {"size": 15}},
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "height": height,
        "margin": {"l": 20, "r": 20, "t": 54, "b": 36},
        "hovermode": "x unified",
        "legend": {
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "left",
            "x": 0.0,
        },
        "xaxis": {
            "title": x_title,
            "showgrid": False,
            "zeroline": False,
        },
        "yaxis": {
            "title": y_title,
            "gridcolor": "rgba(128,128,128,0.18)",
            "zerolinecolor": "rgba(128,128,128,0.28)",
        },
    }
    if y2_title:
        layout_kwargs["yaxis2"] = {
            "title": y2_title,
            "overlaying": "y",
            "side": "right",
            "showgrid": False,
            "zeroline": False,
        }
    fig.update_layout(**layout_kwargs)
    return fig
