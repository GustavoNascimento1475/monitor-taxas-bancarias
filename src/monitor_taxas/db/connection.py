"""Gerenciamento de conexão SQLite, criação de schema/views e bootstrap via GitHub Release."""

from __future__ import annotations

import gzip
import shutil
import sqlite3
from pathlib import Path

import requests

from monitor_taxas.config import (
    RELEASE_ASSET_NAME,
    RELEASE_TAG,
    SCHEMA_SQL_PATH,
    VIEWS_SQL_PATH,
    get_db_path,
    get_release_repo,
)


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Abre conexão SQLite configurada com WAL, foreign keys e Row factory."""
    resolved = get_db_path(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(resolved, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def apply_views(conn: sqlite3.Connection) -> None:
    """Recria todas as views analíticas a partir de sql/views.sql."""
    views_sql = VIEWS_SQL_PATH.read_text(encoding="utf-8")
    conn.executescript(views_sql)


def init_db(db_path: Path | str | None = None) -> Path:
    """Inicializa tabelas, índices e views no banco SQLite."""
    resolved = get_db_path(db_path)
    schema_sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    views_sql = VIEWS_SQL_PATH.read_text(encoding="utf-8")
    with get_connection(resolved) as conn:
        conn.executescript(schema_sql)
        conn.executescript(views_sql)
        conn.commit()
    return resolved


def has_fact_data(db_path: Path | str | None = None) -> bool:
    """Verifica se o banco existe e possui ao menos um registro na tabela de taxas."""
    resolved = get_db_path(db_path)
    if not resolved.exists() or resolved.stat().st_size == 0:
        return False
    try:
        with get_connection(resolved) as conn:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fact_taxas_credito_pj';"
            ).fetchone()
            if row is None:
                return False
            count_row = conn.execute(
                "SELECT EXISTS (SELECT 1 FROM fact_taxas_credito_pj LIMIT 1) AS has_rows;"
            ).fetchone()
            return bool(count_row["has_rows"]) if count_row is not None else False
    except sqlite3.Error:
        return False


def download_release_snapshot(
    db_path: Path,
    release_repo: str,
    timeout_seconds: int = 60,
) -> bool:
    """Baixa e extrai o snapshot taxas.db.gz da GitHub Release de forma atômica."""
    url = f"https://github.com/{release_repo}/releases/download/{RELEASE_TAG}/{RELEASE_ASSET_NAME}"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_gz = db_path.with_suffix(".db.gz.tmp")
    tmp_db = db_path.with_suffix(".db.tmp")

    try:
        resp = requests.get(url, stream=True, timeout=timeout_seconds)
        if resp.status_code != 200:
            return False
        with tmp_gz.open("wb") as fout:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if chunk:
                    fout.write(chunk)

        with gzip.open(tmp_gz, "rb") as fin, tmp_db.open("wb") as fout:
            shutil.copyfileobj(fin, fout)

        tmp_db.replace(db_path)
        init_db(db_path)
        return has_fact_data(db_path)
    except (requests.RequestException, OSError, sqlite3.Error):
        return False
    finally:
        for leftover in (tmp_gz, tmp_db):
            if leftover.exists():
                leftover.unlink(missing_ok=True)


def ensure_db_ready(
    db_path: Path | str | None = None,
    release_repo: str | None = None,
) -> tuple[Path, str]:
    """Garante banco inicializado; tenta baixar snapshot da Release se vazio e configurado."""
    resolved = get_db_path(db_path)
    if has_fact_data(resolved):
        init_db(resolved)
        return resolved, "local"

    repo = get_release_repo(release_repo)
    if repo and download_release_snapshot(resolved, repo):
        return resolved, "release"

    init_db(resolved)
    return resolved, "empty"
