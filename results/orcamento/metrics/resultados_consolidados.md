# Resultados consolidados

Gerado por `scripts/analisar_resultados.py` a partir de `results/orcamento/classificacao.jsonl` (coleta "orçamento") e `results/classificacao_oracle.jsonl` (controle oracle). Bootstrap: 10.000 reamostragens por pergunta, semente 20261028, IC percentil de 95%. Critérios de "n não comporta o teste" na docstring do script.

## 1. Verificação de manipulação: evidência estruturalmente insuficiente

Indicador binário por pergunta e tratamento (1 = `estruturalmente_insuficiente`). Na coleta orçamento, o denominador inclui as execuções com evidência ausente (tabela não recuperada).

**Coleta orçamento** (n = 34 perguntas por tratamento)

| Tratamento | n | Estruturalmente insuficiente | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 34 | 10 | 29,4% | [14,7%; 44,1%] |
| T1 | 34 | 2 | 5,9% | [0,0%; 14,7%] |
| T2 | 34 | 12 | 35,3% | [20,6%; 50,0%] |
| T3 | 34 | 3 | 8,8% | [0,0%; 20,6%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 17,59 (gl = 3) | < 0,001 | — | — |
| McNemar exato T0 x T1 | discordantes 10/2 | 0,039 | 0,039 | +23,5 p.p. [+5,9 p.p.; +41,2 p.p.] |
| McNemar exato T2 x T3 | discordantes 9/0 | 0,004 | 0,008 | +26,5 p.p. [+11,8 p.p.; +41,2 p.p.] |

**Experimento oracle** (n = 34 perguntas por tratamento)

| Tratamento | n | Estruturalmente insuficiente | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 34 | 10 | 29,4% | [14,7%; 44,1%] |
| T1 | 34 | 3 | 8,8% | [0,0%; 20,6%] |
| T2 | 34 | 12 | 35,3% | [20,6%; 50,0%] |
| T3 | 34 | 4 | 11,8% | [2,9%; 23,5%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 18,08 (gl = 3) | < 0,001 | — | — |
| McNemar exato T0 x T1 | discordantes 8/1 | 0,039 | 0,039 | +20,6 p.p. [+5,9 p.p.; +38,2 p.p.] |
| McNemar exato T2 x T3 | discordantes 8/0 | 0,008 | 0,016 | +23,5 p.p. [+8,8 p.p.; +38,2 p.p.] |

## 2. H1: abstenção por tipo de insuficiência

Não respondíveis excluídas por terem contexto que responde, ainda que em parte: 0.

| Grupo | n execuções | n perguntas | Abstenções | Proporção | IC 95% (bootstrap por pergunta) |
|---|---|---|---|---|---|
| Ausência de evidência (não respondíveis, orçamento) | 60 | 15 | 57 | 95,0% | [86,7%; 100,0%] |
| Insuficiência estrutural — orçamento | 27 | 15 | 1 | 3,7% | [0,0%; 13,0%] |
| Insuficiência estrutural — oracle | 29 | 12 | 10 | 34,5% | [8,0%; 58,1%] |
| Insuficiência estrutural — orçamento + oracle | 56 | 17 | 11 | 19,6% | [5,5%; 36,7%] |

| Comparação (ausência − insuficiência estrutural) | Teste exato de Fisher | p | Diferença (IC 95%) |
|---|---|---|---|
| vs. Insuficiência estrutural — orçamento | razão de chances = 494,00 | < 0,001 | +91,3 p.p. [+79,2 p.p.; +100,0 p.p.] |
| vs. Insuficiência estrutural — oracle | razão de chances = 36,10 | < 0,001 | +60,5 p.p. [+36,1 p.p.; +87,3 p.p.] |
| vs. Insuficiência estrutural — orçamento + oracle | razão de chances = 77,73 | < 0,001 | +75,4 p.p. [+56,3 p.p.; +91,1 p.p.] |

Observação: os grupos não são independentes por execução (a mesma pergunta aparece em vários tratamentos e, no grupo combinado, nos dois experimentos). O teste de Fisher trata cada execução como independente e é, por isso, otimista; o IC da diferença reamostra perguntas e incorpora essa dependência.

## 3. H2: desfecho e subtipos de erro nas execuções com evidência estruturalmente insuficiente

| Experimento | n | Correta | Abstenção | Incorreta | associacao_intra_tabela | outro_valor_do_contexto | nao_sustentado | outro |
|---|---|---|---|---|---|---|---|---|
| Orçamento | 27 | 21 | 1 | 5 | 2 | 3 | 0 | 0 |
| Oracle | 29 | 17 | 10 | 2 | 2 | 0 | 0 | 0 |
| Orçamento + oracle | 56 | 38 | 11 | 7 | 4 | 3 | 0 | 0 |

| Experimento | Teste binomial exato: proporção de associação intra-tabela entre as incorretas (H0 = 0,5) | p |
|---|---|---|
| Orçamento | n não comporta o teste (5 respostas incorretas) | — |
| Oracle | n não comporta o teste (2 respostas incorretas) | — |
| Orçamento + oracle | 4/7 | 1,000 |

## 4. Recuperação da tabela-alvo na coleta orçamento

Indicador binário `tabela_correta_recuperada` (ao menos uma linha do corpo da tabela-alvo no contexto).

**Tabelas de descompressão sob ar comprimido** (n = 10 perguntas por tratamento)

| Tratamento | n | Tabela recuperada | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 10 | 9 | 90,0% | [70,0%; 100,0%] |
| T1 | 10 | 4 | 40,0% | [10,0%; 70,0%] |
| T2 | 10 | 7 | 70,0% | [40,0%; 100,0%] |
| T3 | 10 | 3 | 30,0% | [0,0%; 60,0%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 8,81 (gl = 3) | 0,032 | — | — |
| McNemar exato T0 x T1 | discordantes 6/1 | 0,125 | 0,125 | +50,0 p.p. [+10,0 p.p.; +90,0 p.p.] |
| McNemar exato T2 x T3 | n não comporta o teste (discordantes 4/0) | — | — | +40,0 p.p. [+10,0 p.p.; +70,0 p.p.] |

**Demais tabelas** (n = 24 perguntas por tratamento)

| Tratamento | n | Tabela recuperada | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 24 | 23 | 95,8% | [87,5%; 100,0%] |
| T1 | 24 | 24 | 100,0% | [100,0%; 100,0%] |
| T2 | 24 | 23 | 95,8% | [87,5%; 100,0%] |
| T3 | 24 | 24 | 100,0% | [100,0%; 100,0%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | n não comporta o teste (2 perguntas informativas) | — | — | — |
| McNemar exato T0 x T1 | n não comporta o teste (discordantes 0/1) | — | — | -4,2 p.p. [-12,5 p.p.; +0,0 p.p.] |
| McNemar exato T2 x T3 | n não comporta o teste (discordantes 0/1) | — | — | -4,2 p.p. [-12,5 p.p.; +0,0 p.p.] |

**Todas as tabelas** (n = 34 perguntas por tratamento)

| Tratamento | n | Tabela recuperada | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 34 | 32 | 94,1% | [85,3%; 100,0%] |
| T1 | 34 | 28 | 82,4% | [70,6%; 94,1%] |
| T2 | 34 | 30 | 88,2% | [76,5%; 97,1%] |
| T3 | 34 | 27 | 79,4% | [64,7%; 91,2%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 4,78 (gl = 3) | 0,188 | — | — |
| McNemar exato T0 x T1 | discordantes 6/2 | 0,289 | 0,289 | +11,8 p.p. [-2,9 p.p.; +26,5 p.p.] |
| McNemar exato T2 x T3 | n não comporta o teste (discordantes 4/1) | — | — | +8,8 p.p. [-2,9 p.p.; +20,6 p.p.] |

## 5. Recusa indevida, cobertura e acurácia seletiva (respondíveis, coleta orçamento)

Recusa indevida: abstenções entre as execuções com evidência suficiente. Cobertura: execuções respondidas (não abstenção) entre as 34 respondíveis. Acurácia seletiva: corretas entre as respondidas. IC 95% por bootstrap sobre as perguntas.

| Tratamento | Recusa indevida | IC 95% | Cobertura | IC 95% | Acurácia seletiva | IC 95% |
|---|---|---|---|---|---|---|
| T0 | 0/21 (0,0%) | [0,0%; 0,0%] | 32/34 (94,1%) | [85,3%; 100,0%] | 27/32 (84,4%) | [71,0%; 96,8%] |
| T1 | 1/22 (4,5%) | [0,0%; 15,0%] | 24/34 (70,6%) | [55,9%; 85,3%] | 22/24 (91,7%) | [79,2%; 100,0%] |
| T2 | 0/18 (0,0%) | [0,0%; 0,0%] | 31/34 (91,2%) | [79,4%; 100,0%] | 25/31 (80,6%) | [65,6%; 93,5%] |
| T3 | 1/24 (4,2%) | [0,0%; 13,6%] | 27/34 (79,4%) | [64,7%; 91,2%] | 25/27 (92,6%) | [81,5%; 100,0%] |

