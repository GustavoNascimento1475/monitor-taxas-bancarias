-- Views analíticas com cálculo de spread multiplicativo/aditivo e ranking via Window Functions

DROP VIEW IF EXISTS vw_ranking_media_30d;
DROP VIEW IF EXISTS vw_ranking_atual;
DROP VIEW IF EXISTS vw_ultima_janela_modalidade;
DROP VIEW IF EXISTS vw_taxas_com_spread;

CREATE VIEW vw_taxas_com_spread AS
SELECT
    f.data_inicio,
    f.data_fim,
    f.codigo_modalidade,
    m.nome_bcb AS modalidade_bcb,
    m.nome_curto AS modalidade_curta,
    m.categoria,
    m.indexador,
    m.is_core_tesouraria,
    f.cnpj8,
    i.nome_bcb AS instituicao_bcb,
    i.nome_exibicao AS banco,
    i.tier_banco,
    f.posicao_bcb,
    f.taxa_mensal_pct,
    f.taxa_anual_pct,
    b.cdi_anual_pct,
    b.selic_anual_pct,
    b.n_dias_uteis,
    CASE
        WHEN b.cdi_anual_pct IS NOT NULL AND (1.0 + b.cdi_anual_pct / 100.0) > 0
        THEN (((1.0 + f.taxa_anual_pct / 100.0) / (1.0 + b.cdi_anual_pct / 100.0)) - 1.0) * 100.0
        ELSE NULL
    END AS spread_mult_cdi_pct,
    CASE
        WHEN b.cdi_anual_pct IS NOT NULL
        THEN f.taxa_anual_pct - b.cdi_anual_pct
        ELSE NULL
    END AS spread_add_cdi_pct,
    CASE
        WHEN b.cdi_anual_pct IS NOT NULL
        THEN ((((1.0 + f.taxa_anual_pct / 100.0) / (1.0 + b.cdi_anual_pct / 100.0)) - 1.0) * 100.0) * 100.0
        ELSE NULL
    END AS spread_mult_cdi_bps,
    CASE
        WHEN b.cdi_anual_pct IS NOT NULL
        THEN (f.taxa_anual_pct - b.cdi_anual_pct) * 100.0
        ELSE NULL
    END AS spread_add_cdi_bps,
    CASE
        WHEN b.cdi_anual_pct IS NOT NULL AND b.cdi_anual_pct > 0
        THEN (f.taxa_anual_pct / b.cdi_anual_pct) * 100.0
        ELSE NULL
    END AS pct_cdi,
    CASE
        WHEN b.selic_anual_pct IS NOT NULL AND (1.0 + b.selic_anual_pct / 100.0) > 0
        THEN (((1.0 + f.taxa_anual_pct / 100.0) / (1.0 + b.selic_anual_pct / 100.0)) - 1.0) * 100.0
        ELSE NULL
    END AS spread_mult_selic_pct,
    CASE
        WHEN b.selic_anual_pct IS NOT NULL
        THEN f.taxa_anual_pct - b.selic_anual_pct
        ELSE NULL
    END AS spread_add_selic_pct,
    CASE
        WHEN b.selic_anual_pct IS NOT NULL
        THEN ((((1.0 + f.taxa_anual_pct / 100.0) / (1.0 + b.selic_anual_pct / 100.0)) - 1.0) * 100.0) * 100.0
        ELSE NULL
    END AS spread_mult_selic_bps,
    CASE
        WHEN b.selic_anual_pct IS NOT NULL
        THEN (f.taxa_anual_pct - b.selic_anual_pct) * 100.0
        ELSE NULL
    END AS spread_add_selic_bps,
    CASE
        WHEN b.selic_anual_pct IS NOT NULL AND b.selic_anual_pct > 0
        THEN (f.taxa_anual_pct / b.selic_anual_pct) * 100.0
        ELSE NULL
    END AS pct_selic
FROM fact_taxas_credito_pj AS f
INNER JOIN dim_instituicoes AS i
    ON i.cnpj8 = f.cnpj8
INNER JOIN dim_modalidades AS m
    ON m.codigo_modalidade = f.codigo_modalidade
LEFT JOIN fact_benchmarks_janela AS b
    ON b.data_inicio = f.data_inicio
    AND b.data_fim = f.data_fim;

CREATE VIEW vw_ultima_janela_modalidade AS
SELECT
    codigo_modalidade,
    MAX(data_inicio) AS ultima_data_inicio,
    MAX(data_fim) AS ultima_data_fim
FROM fact_taxas_credito_pj
GROUP BY codigo_modalidade;

CREATE VIEW vw_ranking_atual AS
SELECT
    t.*,
    RANK() OVER (
        PARTITION BY t.codigo_modalidade
        ORDER BY COALESCE(t.spread_mult_cdi_pct, t.taxa_anual_pct) ASC, t.taxa_anual_pct ASC
    ) AS rank_cdi,
    PERCENT_RANK() OVER (
        PARTITION BY t.codigo_modalidade
        ORDER BY COALESCE(t.spread_mult_cdi_pct, t.taxa_anual_pct) ASC, t.taxa_anual_pct ASC
    ) AS percentil_cdi,
    RANK() OVER (
        PARTITION BY t.codigo_modalidade
        ORDER BY COALESCE(t.spread_mult_selic_pct, t.taxa_anual_pct) ASC, t.taxa_anual_pct ASC
    ) AS rank_selic,
    PERCENT_RANK() OVER (
        PARTITION BY t.codigo_modalidade
        ORDER BY COALESCE(t.spread_mult_selic_pct, t.taxa_anual_pct) ASC, t.taxa_anual_pct ASC
    ) AS percentil_selic
FROM vw_taxas_com_spread AS t
INNER JOIN vw_ultima_janela_modalidade AS u
    ON u.codigo_modalidade = t.codigo_modalidade
    AND u.ultima_data_inicio = t.data_inicio;

CREATE VIEW vw_ranking_media_30d AS
WITH agregada AS (
    SELECT
        u.ultima_data_inicio AS data_inicio,
        u.ultima_data_fim AS data_fim,
        t.codigo_modalidade,
        t.modalidade_bcb,
        t.modalidade_curta,
        t.categoria,
        t.indexador,
        t.is_core_tesouraria,
        t.cnpj8,
        t.instituicao_bcb,
        t.banco,
        t.tier_banco,
        COUNT(*) AS n_janelas,
        AVG(t.taxa_mensal_pct) AS taxa_mensal_pct,
        AVG(t.taxa_anual_pct) AS taxa_anual_pct,
        AVG(t.cdi_anual_pct) AS cdi_anual_pct,
        AVG(t.selic_anual_pct) AS selic_anual_pct,
        AVG(t.spread_mult_cdi_pct) AS spread_mult_cdi_pct,
        AVG(t.spread_add_cdi_pct) AS spread_add_cdi_pct,
        AVG(t.spread_mult_cdi_bps) AS spread_mult_cdi_bps,
        AVG(t.spread_add_cdi_bps) AS spread_add_cdi_bps,
        AVG(t.pct_cdi) AS pct_cdi,
        AVG(t.spread_mult_selic_pct) AS spread_mult_selic_pct,
        AVG(t.spread_add_selic_pct) AS spread_add_selic_pct,
        AVG(t.spread_mult_selic_bps) AS spread_mult_selic_bps,
        AVG(t.spread_add_selic_bps) AS spread_add_selic_bps,
        AVG(t.pct_selic) AS pct_selic
    FROM vw_taxas_com_spread AS t
    INNER JOIN vw_ultima_janela_modalidade AS u
        ON u.codigo_modalidade = t.codigo_modalidade
    WHERE t.data_inicio >= date(u.ultima_data_inicio, '-30 days')
    GROUP BY
        u.ultima_data_inicio,
        u.ultima_data_fim,
        t.codigo_modalidade,
        t.modalidade_bcb,
        t.modalidade_curta,
        t.categoria,
        t.indexador,
        t.is_core_tesouraria,
        t.cnpj8,
        t.instituicao_bcb,
        t.banco,
        t.tier_banco
)
SELECT
    *,
    RANK() OVER (
        PARTITION BY codigo_modalidade
        ORDER BY COALESCE(spread_mult_cdi_pct, taxa_anual_pct) ASC, taxa_anual_pct ASC
    ) AS rank_cdi,
    PERCENT_RANK() OVER (
        PARTITION BY codigo_modalidade
        ORDER BY COALESCE(spread_mult_cdi_pct, taxa_anual_pct) ASC, taxa_anual_pct ASC
    ) AS percentil_cdi,
    RANK() OVER (
        PARTITION BY codigo_modalidade
        ORDER BY COALESCE(spread_mult_selic_pct, taxa_anual_pct) ASC, taxa_anual_pct ASC
    ) AS rank_selic,
    PERCENT_RANK() OVER (
        PARTITION BY codigo_modalidade
        ORDER BY COALESCE(spread_mult_selic_pct, taxa_anual_pct) ASC, taxa_anual_pct ASC
    ) AS percentil_selic
FROM agregada;
