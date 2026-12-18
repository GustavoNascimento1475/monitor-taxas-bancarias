"""Gerenciamento de conexão SQLite, criação de schema/views e bootstrap via GitHub Release."""

from __future__ import annotations

import gzip
import json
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


def _release_asset_url(release_repo: str) -> str:
    return f"https://github.com/{release_repo}/releases/download/{RELEASE_TAG}/{RELEASE_ASSET_NAME}"


def _release_meta_path(db_path: Path) -> Path:
    return db_path.with_suffix(".db.release.json")


def _read_release_meta(db_path: Path) -> dict[str, str]:
    meta_path = _release_meta_path(db_path)
    if not meta_path.exists():
        return {}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except (OSError, json.JSONDecodeError):
        return {}
    return {}


def _write_release_meta(db_path: Path, meta: dict[str, str]) -> None:
    meta_path = _release_meta_path(db_path)
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def _is_same_remote_version(local_meta: dict[str, str], remote_meta: dict[str, str]) -> bool:
    if not local_meta or local_meta.get("repo") != remote_meta.get("repo"):
        return False
    remote_etag = remote_meta.get("etag", "")
    if remote_etag:
        return local_meta.get("etag") == remote_etag
    remote_lm = remote_meta.get("last_modified", "")
    remote_len = remote_meta.get("content_length", "")
    if not remote_lm and not remote_len:
        return False
    return (
        local_meta.get("last_modified", "") == remote_lm
        and local_meta.get("content_length", "") == remote_len
    )


def fetch_remote_release_meta(
    release_repo: str,
    timeout_seconds: int = 10,
) -> dict[str, str] | None:
    """Consulta ETag/Last-Modified do snapshot publicado na GitHub Release sem baixar o arquivo."""
    url = _release_asset_url(release_repo)
    try:
        resp = requests.head(url, allow_redirects=True, timeout=timeout_seconds)
        if resp.status_code != 200:
            return None
        return {
            "repo": release_repo,
            "etag": resp.headers.get("ETag", "").strip(),
            "last_modified": resp.headers.get("Last-Modified", "").strip(),
            "content_length": resp.headers.get("Content-Length", "").strip(),
        }
    except requests.RequestException:
        return None


def download_release_snapshot(
    db_path: Path,
    release_repo: str,
    timeout_seconds: int = 60,
) -> bool:
    """Baixa e extrai o snapshot taxas.db.gz da GitHub Release de forma atômica."""
    url = _release_asset_url(release_repo)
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

        # Remove WAL/SHM antigos antes da substituição atômica para evitar corrupção SQLite
        for sidecar in (Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
            sidecar.unlink(missing_ok=True)

        tmp_db.replace(db_path)
        init_db(db_path)
        if not has_fact_data(db_path):
            return False

        _write_release_meta(
            db_path,
            {
                "repo": release_repo,
                "etag": resp.headers.get("ETag", "").strip(),
                "last_modified": resp.headers.get("Last-Modified", "").strip(),
                "content_length": resp.headers.get("Content-Length", "").strip(),
            },
        )
        return True
    except (requests.RequestException, OSError, sqlite3.Error):
        return False
    finally:
        for leftover in (tmp_gz, tmp_db):
            if leftover.exists():
                leftover.unlink(missing_ok=True)


def ensure_db_ready(
    db_path: Path | str | None = None,
    release_repo: str | None = None,
    check_remote_updates: bool = True,
) -> tuple[Path, str]:
    """Garante banco inicializado e verifica atualização de snapshot via ETag quando configurado."""
    resolved = get_db_path(db_path)
    repo = get_release_repo(release_repo)

    if has_fact_data(resolved):
        if repo and check_remote_updates:
            remote_meta = fetch_remote_release_meta(repo)
            if remote_meta is not None:
                local_meta = _read_release_meta(resolved)
                if _is_same_remote_version(local_meta, remote_meta):
                    init_db(resolved)
                    return resolved, "release (em dia)"
                if download_release_snapshot(resolved, repo):
                    return resolved, "release (atualizado)"
        init_db(resolved)
        return resolved, "local"

    if repo and download_release_snapshot(resolved, repo):
        return resolved, "release"

    init_db(resolved)
    return resolved, "empty"
