# Estudo Piloto para Protocolo de Avaliação Pré-Deploy em Sistemas RAG

TCC — Especialização em Deep Learning, UFPE. Comparação de estratégias de extração de
conteúdo tabular e segmentação documental (desenho fatorial 2×2) em um pipeline Vector RAG
aplicado a documentos normativos brasileiros.

## Estrutura do projeto

```
data/
  raw/corpus/       # PDFs originais (NRs + Regulamento SGSO) e corpus_manifest.csv/md
  processed/         # saída dos 4 tratamentos (extração × segmentação), regenerável
  eval_set/           # perguntas família A/B/C, gold spans, validação humana
src/
  extraction/          # extração linear vs. markdown estruturado
  segmentation/         # segmentação fixa vs. estrutura lógica
  indexing/              # embeddings + índice vetorial
  eval_set_generation/    # geração semiautomatizada de perguntas
  evaluation/
    layer1_retrieval/      # Camada 1 — recall determinístico e métricas via LLM-Juiz
    layer2_generation/      # Camada 2 — fidelidade, correção, matriz de abstenção
    layer3_cost_latency/     # Camada 3 — custo e latência
  llm_judge/                 # prompts do juiz e validação de concordância (kappa)
  stats/                       # Friedman, Wilcoxon+BH, Cochran/McNemar
configs/                # configuração de cada tratamento + parâmetros fixos
scripts/                 # utilitários de linha de comando (ex.: gerar_manifest.py)
results/
  metrics/                # métricas por tratamento/pergunta
  figures/
  logs/                     # custo e latência brutos das APIs (não versionado)
tests/
docs/                     # proposta do TCC
```

## Corpus

7 Normas Regulamentadoras (NR-04, 05, 06, 07, 13, 15, 16) + Regulamento Técnico do SGSO
(Resolução ANP nº 43/2007). Ver `data/raw/corpus/corpus_manifest.csv` para hash, contagem
de páginas/tabelas/tokens e proveniência de cada documento.

## Manifest do corpus

```
pip install -r requirements.txt
python scripts/gerar_manifest.py data/raw/corpus
```

Gera `corpus_manifest.csv` e `corpus_manifest.md` dentro de `data/raw/corpus/`. Após a
geração, preencher manualmente as colunas `versao_norma`, `fonte_download` e `data_acesso`.
