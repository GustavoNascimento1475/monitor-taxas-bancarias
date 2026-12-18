-- Star Schema local para Monitor de Taxas Bancárias (PJ)

CREATE TABLE IF NOT EXISTS dim_instituicoes (
    cnpj8 TEXT PRIMARY KEY,
    nome_bcb TEXT NOT NULL,
    nome_exibicao TEXT NOT NULL,
    tier_banco TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_modalidades (
    codigo_modalidade TEXT PRIMARY KEY,
    nome_bcb TEXT NOT NULL,
    nome_curto TEXT NOT NULL,
    categoria TEXT NOT NULL,
    indexador TEXT NOT NULL,
    is_core_tesouraria INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fact_taxas_credito_pj (
    data_inicio TEXT NOT NULL,
    data_fim TEXT NOT NULL,
    codigo_modalidade TEXT NOT NULL,
    cnpj8 TEXT NOT NULL,
    posicao_bcb INTEGER,
    taxa_mensal_pct REAL NOT NULL,
    taxa_anual_pct REAL NOT NULL,
    PRIMARY KEY (data_inicio, data_fim, codigo_modalidade, cnpj8),
    FOREIGN KEY (codigo_modalidade) REFERENCES dim_modalidades (codigo_modalidade),
    FOREIGN KEY (cnpj8) REFERENCES dim_instituicoes (cnpj8)
);

CREATE TABLE IF NOT EXISTS fact_benchmarks_diarios (
    data TEXT PRIMARY KEY,
    cdi_diario_pct REAL,
    cdi_anual_pct REAL,
    selic_diario_pct REAL,
    selic_anual_pct REAL
);

CREATE TABLE IF NOT EXISTS fact_benchmarks_janela (
    data_inicio TEXT NOT NULL,
    data_fim TEXT NOT NULL,
    cdi_anual_pct REAL,
    selic_anual_pct REAL,
    n_dias_uteis INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (data_inicio, data_fim)
);

CREATE TABLE IF NOT EXISTS etl_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    min_data_inicio TEXT,
    max_data_inicio TEXT,
    rows_upserted INTEGER NOT NULL DEFAULT 0,
    message TEXT
);

CREATE INDEX IF NOT EXISTS idx_taxas_mod_data
    ON fact_taxas_credito_pj (codigo_modalidade, data_inicio DESC);

CREATE INDEX IF NOT EXISTS idx_taxas_cnpj_data
    ON fact_taxas_credito_pj (cnpj8, data_inicio DESC);

CREATE INDEX IF NOT EXISTS idx_taxas_data
    ON fact_taxas_credito_pj (data_inicio DESC);
