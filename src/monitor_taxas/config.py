"""Configurações centrais, constantes de domínio e caminhos do projeto."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
SQL_DIR = PROJECT_ROOT / "sql"
CONFIG_DIR = PROJECT_ROOT / "config"

BANK_TIERS_PATH = CONFIG_DIR / "bank_tiers.json"
SCHEMA_SQL_PATH = SQL_DIR / "schema.sql"
VIEWS_SQL_PATH = SQL_DIR / "views.sql"

RELEASE_ASSET_NAME = "taxas.db.gz"
RELEASE_TAG = "latest-data"

TIER_S1 = "Grandes Bancos (S1)"
TIER_MEDIOS = "Bancos Médios / Atacado"
TIER_COOP = "Cooperativas"
TIER_OUTROS = "Outros / Nicho"

ALL_TIERS: tuple[str, ...] = (
    TIER_S1,
    TIER_MEDIOS,
    TIER_COOP,
    TIER_OUTROS,
)

DEFAULT_ACTIVE_TIERS: tuple[str, ...] = (
    TIER_S1,
    TIER_MEDIOS,
)

SGS_SERIES: dict[str, int] = {
    "cdi_diario": 12,
    "cdi_anual": 4389,
    "selic_diario": 11,
    "selic_anual": 1178,
}


@dataclass(frozen=True)
class ModalidadeMeta:
    """Metadados de classificação de uma modalidade de crédito PJ do BCB."""

    codigo: str
    nome_curto: str
    categoria: str
    indexador: str
    is_core_tesouraria: bool


MODALIDADES_CATALOG: dict[str, ModalidadeMeta] = {
    "210101": ModalidadeMeta(
        codigo="210101",
        nome_curto="Capital de Giro ≤ 365d (Pré)",
        categoria="Capital de Giro",
        indexador="Pré-fixado",
        is_core_tesouraria=True,
    ),
    "210204": ModalidadeMeta(
        codigo="210204",
        nome_curto="Capital de Giro ≤ 365d (Pós)",
        categoria="Capital de Giro",
        indexador="Pós-fixado",
        is_core_tesouraria=True,
    ),
    "211101": ModalidadeMeta(
        codigo="211101",
        nome_curto="Capital de Giro > 365d (Pré)",
        categoria="Capital de Giro",
        indexador="Pré-fixado",
        is_core_tesouraria=True,
    ),
    "211204": ModalidadeMeta(
        codigo="211204",
        nome_curto="Capital de Giro > 365d (Pós)",
        categoria="Capital de Giro",
        indexador="Pós-fixado",
        is_core_tesouraria=True,
    ),
    "217101": ModalidadeMeta(
        codigo="217101",
        nome_curto="Conta Garantida (Pré)",
        categoria="Conta Garantida",
        indexador="Pré-fixado",
        is_core_tesouraria=True,
    ),
    "217204": ModalidadeMeta(
        codigo="217204",
        nome_curto="Conta Garantida (Pós)",
        categoria="Conta Garantida",
        indexador="Pós-fixado",
        is_core_tesouraria=True,
    ),
    "301101": ModalidadeMeta(
        codigo="301101",
        nome_curto="Desconto de Duplicatas (Pré)",
        categoria="Recebíveis",
        indexador="Pré-fixado",
        is_core_tesouraria=True,
    ),
    "216101": ModalidadeMeta(
        codigo="216101",
        nome_curto="Cheque Especial PJ (Pré)",
        categoria="Rotativo",
        indexador="Pré-fixado",
        is_core_tesouraria=False,
    ),
    "302101": ModalidadeMeta(
        codigo="302101",
        nome_curto="Desconto de Cheques (Pré)",
        categoria="Recebíveis",
        indexador="Pré-fixado",
        is_core_tesouraria=False,
    ),
    "303101": ModalidadeMeta(
        codigo="303101",
        nome_curto="Antecipação de Cartão (Pré)",
        categoria="Recebíveis",
        indexador="Pré-fixado",
        is_core_tesouraria=False,
    ),
    "404101": ModalidadeMeta(
        codigo="404101",
        nome_curto="Vendor (Pré)",
        categoria="Cadeia / Fornecedores",
        indexador="Pré-fixado",
        is_core_tesouraria=False,
    ),
    "502205": ModalidadeMeta(
        codigo="502205",
        nome_curto="ACC (Câmbio / USD)",
        categoria="Comércio Exterior",
        indexador="Moeda Estrangeira",
        is_core_tesouraria=False,
    ),
}


def get_db_path(explicit_path: Path | str | None = None) -> Path:
    """Resolve o caminho do banco SQLite respeitando argumento explícito ou MONITOR_DB_PATH."""
    if explicit_path is not None:
        return Path(explicit_path).expanduser().resolve()
    env_path = os.getenv("MONITOR_DB_PATH")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return (DATA_DIR / "taxas.db").resolve()


def get_release_repo(explicit_repo: str | None = None) -> str | None:
    """Retorna o repositório GitHub (owner/repo) configurado para download de snapshot."""
    if explicit_repo:
        return explicit_repo.strip()
    env_repo = os.getenv("MONITOR_RELEASE_REPO", "").strip()
    return env_repo or None
