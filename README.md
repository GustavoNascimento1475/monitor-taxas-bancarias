# Monitor de Taxas Bancárias (PJ) — Inteligência de Negociação em Tesouraria

Pipeline ETL automatizado + banco analítico **SQLite (Star Schema)** + Dashboard Executivo em **Streamlit** que extrai as taxas médias oficiais de crédito Pessoa Jurídica divulgadas pelo **Banco Central do Brasil (BCB)**, cruza janela a janela com **CDI e Selic Over**, e ranqueia instituições financeiras por **spread multiplicativo**.

> **Por que este projeto existe?**
> Em mesas de Tesouraria Corporativa, negociar linhas de Capital de Giro, Desconto de Duplicatas e Conta Garantida exige referência objetiva de mercado. Este monitor transforma dados públicos brutos do BCB em argumentos quantitativos de negociação: mostra onde cada banco está posicionado frente aos pares (P25, Mediana, Top 3), quais bancos estão comprimindo spread recentemente e quanto em **R\$/ano** uma cotação ofertada acima da curva custa no caixa da empresa.

---

## Principais Capacidades

- **Ingestão Oficial e Incremental (`python-bcb`):** Extrai todas as 12 modalidades PJ do endpoint `ConsultaUnificada` (API Olinda `TaxaJuros`) e as séries diárias/anualizadas de **CDI** (`12`, `4389`) e **Selic Over** (`11`, `1178`) do **SGS**, com chunking por período, retry exponencial e upsert idempotente.
- **Alinhamento Temporal Exato (5 d.u.):** Cada observação do BCB cobre uma janela móvel de 5 dias úteis (`data_inicio` a `data_fim`). O ETL calcula a taxa anualizada composta exata (base 252 d.u.) do CDI e da Selic dentro daquela mesma janela.
- **Metodologia Financeira de Mesa Corporativa:**
  - **Spread Multiplicativo (métrica principal):** $\left(\frac{1 + r_{\text{banco, a.a.}}}{1 + r_{\text{bench, a.a.}}} - 1\right) \times 100$
  - **Spread Aditivo (p.p. e bps)** e **% do CDI / Selic**
  - Separação estrita entre modalidades **Pré-fixadas**, **Pós-fixadas** e **ACC (Moeda Estrangeira)**, com notas metodológicas contextuais.
- **Segmentação de Instituições:** Classificação via `cnpj8` em **Grandes Bancos (S1)**, **Bancos Médios / Atacado**, **Cooperativas** e **Outros / Nicho**, além de seleção personalizada de **"Meus Bancos de Relacionamento"**.
- **Dashboard Executivo com 4 Abas:**
  1. **Ranking & Radar de Mercado:** KPIs (Menor Spread, P25, Mediana, P75), ranking em última janela (5 d.u.) ou Média 30 dias, filtro opcional de outliers/spreads negativos e Radar de movimentações (30/90 dias).
  2. **Evolução Histórica & Ciclo de Juros:** Séries multi-banco com faixa sombreada interquartil (P25–P75) sobrepostas ao ciclo do CDI/Selic.
  3. **Raio-X do Banco & Dossiê:** Diagnóstico cross-modalidade de uma instituição específica frente aos pares + exportação em **1 clique** de **Dossiê Excel (`.xlsx`)** formatado (3 abas) e **CSV PT-BR**.
  4. **Simulador de Negociação ("Quanto estou deixando na mesa?"):** Aceita entrada em `% a.m.`, `% a.a.` ou `CDI + X% a.a.` e calcula a economia em **bps**, **R\$/ano** e no **prazo total** contra a média do próprio banco, Mediana, P25, Top 3 e Top 1.

---

## Arquitetura do Sistema

```mermaid
flowchart LR
    BCB_TJ["BCB Olinda (ConsultaUnificada - PJ)"] --> ETL["Pipeline ETL Incremental (python-bcb)"]
    BCB_SGS["BCB SGS (CDI 12/4389 & Selic 11/1178)"] --> ETL
    TIERS["config/bank_tiers.json (cnpj8 -> Tier)"] --> ETL
    ETL --> DB[("SQLite Star Schema (data/taxas.db)")]
    VIEWS["sql/schema.sql & sql/views.sql (Window Functions)"] --> DB
    DB --> QUERIES["Camada Analítica (queries.py) & Exportação (openpyxl)"]
    QUERIES --> APP["Dashboard Streamlit (4 Abas + Plotly)"]
    GHA["GitHub Actions (Cron Semanal)"] --> ETL
    GHA --> REL["GitHub Release (taxas.db.gz)"]
    REL -. "Auto-bootstrap no Streamlit Cloud" .-> DB
```

### Modelagem SQL (`sql/schema.sql` e `sql/views.sql`)
- `dim_instituicoes`: PK `cnpj8` (`TEXT`, preservando zeros à esquerda como `00000000` do Banco do Brasil), nome oficial, nome de exibição e `tier_banco`.
- `dim_modalidades`: PK `codigo_modalidade` (`TEXT`), categoria, indexador e flag `is_core_tesouraria`.
- `fact_taxas_credito_pj`: taxas efetivas `% a.m.` e `% a.a.` por janela e instituição.
- `fact_benchmarks_diarios` & `fact_benchmarks_janela`: benchmarks diários do SGS e taxas anualizadas pré-compostas por janela `[data_inicio, data_fim]` para joins O(1).
- `vw_taxas_com_spread`, `vw_ranking_atual`, `vw_ranking_media_30d`: views SQL utilizando **CTEs** e **Window Functions** (`RANK()`, `PERCENT_RANK()`).

---

## Como Rodar Localmente

Requisitos: **Python 3.12+** e **[uv](https://docs.astral.sh/uv/)**.

1. Instalar dependências do ambiente:
   `uv sync --python 3.12`
2. Sincronizar histórico oficial do Banco Central (padrão: últimos 24 meses):
   `uv run monitor-taxas sync --months 24`
3. Conferir estatísticas do banco local:
   `uv run monitor-taxas status`
4. Abrir o Dashboard Executivo no navegador:
   `uv run streamlit run app/main.py`

> **Observação:** Também é possível carregar ou atualizar os dados diretamente pela interface do Streamlit (botão na barra lateral ou tela inicial caso o banco esteja vazio).

---

## Testes e Qualidade de Código

A suíte de testes valida matemática financeira, normalização, idempotência do ETL (com cliente BCB mockado offline), views SQL e geração do dossiê `.xlsx`:

- Rodar testes: `uv run pytest -v`
- Rodar linter e checagem de formatação: `uv run ruff check . && uv run ruff format --check .`

---

## Publicação Gratuita (GitHub Actions + Streamlit Community Cloud)

1. Suba o repositório para o GitHub; o workflow [sync-data.yml](.github/workflows/sync-data.yml) pode ser disparado manualmente (*Run workflow*) e roda automaticamente **toda segunda-feira às 07h BRT** (`cron: "0 10 * * 1"`) para atualizar o SQLite e publicar `taxas.db.gz` na release `latest-data`.
2. Crie o app no **Streamlit Community Cloud** apontando para `app/main.py`.
3. Configure `MONITOR_RELEASE_REPO = "GustavoNascimento1475/monitor-taxas-bancarias"` nos **Secrets** (ou variável de ambiente) do Streamlit Cloud.
4. No ar, o app verifica automaticamente a cada **6 horas** via `ETag`/`Last-Modified` (requisição `HEAD` leve, sem baixar nada se o arquivo não mudou) e atualiza o banco local sempre que uma nova Release semanal for publicada.
