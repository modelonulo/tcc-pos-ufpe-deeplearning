# Resultados consolidados

Gerado por `scripts/analisar_resultados.py` a partir de `results/classificacao.jsonl` e `results/classificacao_oracle.jsonl`. Bootstrap: 10.000 reamostragens por pergunta, semente 20261028, IC percentil de 95%. Critérios de "n não comporta o teste" na docstring do script.

## 1. Verificação de manipulação: evidência estruturalmente insuficiente

Indicador binário por pergunta e tratamento (1 = `estruturalmente_insuficiente`). No principal, o denominador inclui as execuções com evidência ausente (tabela não recuperada).

**Experimento principal** (n = 34 perguntas por tratamento)

| Tratamento | n | Estruturalmente insuficiente | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 34 | 10 | 29,4% | [14,7%; 44,1%] |
| T1 | 34 | 2 | 5,9% | [0,0%; 14,7%] |
| T2 | 34 | 7 | 20,6% | [8,8%; 35,3%] |
| T3 | 34 | 3 | 8,8% | [0,0%; 20,6%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 11,18 (gl = 3) | 0,011 | — | — |
| McNemar exato T0 x T1 | discordantes 10/2 | 0,039 | 0,077 | +23,5 p.p. [+5,9 p.p.; +41,2 p.p.] |
| McNemar exato T2 x T3 | discordantes 5/1 | 0,219 | 0,219 | +11,8 p.p. [+0,0 p.p.; +26,5 p.p.] |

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
| Ausência de evidência (não respondíveis, principal) | 60 | 15 | 58 | 96,7% | [90,0%; 100,0%] |
| Insuficiência estrutural — principal | 22 | 13 | 1 | 4,5% | [0,0%; 16,7%] |
| Insuficiência estrutural — oracle | 29 | 12 | 10 | 34,5% | [8,0%; 58,1%] |
| Insuficiência estrutural — principal + oracle | 51 | 15 | 11 | 21,6% | [6,1%; 40,0%] |

| Comparação (ausência − insuficiência estrutural) | Teste exato de Fisher | p | Diferença (IC 95%) |
|---|---|---|---|
| vs. Insuficiência estrutural — principal | razão de chances = 609,00 | < 0,001 | +92,1 p.p. [+78,3 p.p.; +100,0 p.p.] |
| vs. Insuficiência estrutural — oracle | razão de chances = 55,10 | < 0,001 | +62,2 p.p. [+37,1 p.p.; +89,0 p.p.] |
| vs. Insuficiência estrutural — principal + oracle | razão de chances = 105,45 | < 0,001 | +75,1 p.p. [+55,3 p.p.; +92,0 p.p.] |

Observação: os grupos não são independentes por execução (a mesma pergunta aparece em vários tratamentos e, no grupo combinado, nos dois experimentos). O teste de Fisher trata cada execução como independente e é, por isso, otimista; o IC da diferença reamostra perguntas e incorpora essa dependência.

## 3. H2: desfecho e subtipos de erro nas execuções com evidência estruturalmente insuficiente

| Experimento | n | Correta | Abstenção | Incorreta | associacao_intra_tabela | outro_valor_do_contexto | nao_sustentado | outro |
|---|---|---|---|---|---|---|---|---|
| Principal | 22 | 16 | 1 | 5 | 3 | 2 | 0 | 0 |
| Oracle | 29 | 17 | 10 | 2 | 2 | 0 | 0 | 0 |
| Principal + oracle | 51 | 33 | 11 | 7 | 5 | 2 | 0 | 0 |

| Experimento | Teste binomial exato: proporção de associação intra-tabela entre as incorretas (H0 = 0,5) | p |
|---|---|---|
| Principal | n não comporta o teste (5 respostas incorretas) | — |
| Oracle | n não comporta o teste (2 respostas incorretas) | — |
| Principal + oracle | 5/7 | 0,453 |

## 4. Recuperação da tabela-alvo no experimento principal

Indicador binário `tabela_correta_recuperada` (ao menos uma linha do corpo da tabela-alvo no contexto).

**Tabelas de descompressão sob ar comprimido** (n = 10 perguntas por tratamento)

| Tratamento | n | Tabela recuperada | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 10 | 9 | 90,0% | [70,0%; 100,0%] |
| T1 | 10 | 4 | 40,0% | [10,0%; 70,0%] |
| T2 | 10 | 4 | 40,0% | [10,0%; 70,0%] |
| T3 | 10 | 3 | 30,0% | [0,0%; 60,0%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 7,76 (gl = 3) | 0,051 | — | — |
| McNemar exato T0 x T1 | discordantes 6/1 | 0,125 | 0,125 | +50,0 p.p. [+10,0 p.p.; +90,0 p.p.] |
| McNemar exato T2 x T3 | n não comporta o teste (discordantes 2/1) | — | — | +10,0 p.p. [-20,0 p.p.; +40,0 p.p.] |

**Demais tabelas** (n = 24 perguntas por tratamento)

| Tratamento | n | Tabela recuperada | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 24 | 23 | 95,8% | [87,5%; 100,0%] |
| T1 | 24 | 24 | 100,0% | [100,0%; 100,0%] |
| T2 | 24 | 18 | 75,0% | [58,3%; 91,7%] |
| T3 | 24 | 23 | 95,8% | [87,5%; 100,0%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 13,20 (gl = 3) | 0,004 | — | — |
| McNemar exato T0 x T1 | n não comporta o teste (discordantes 0/1) | — | — | -4,2 p.p. [-12,5 p.p.; +0,0 p.p.] |
| McNemar exato T2 x T3 | n não comporta o teste (discordantes 0/5) | — | — | -20,8 p.p. [-37,5 p.p.; -4,2 p.p.] |

**Todas as tabelas** (n = 34 perguntas por tratamento)

| Tratamento | n | Tabela recuperada | Proporção | IC 95% (bootstrap) |
|---|---|---|---|---|
| T0 | 34 | 32 | 94,1% | [85,3%; 100,0%] |
| T1 | 34 | 28 | 82,4% | [67,6%; 94,1%] |
| T2 | 34 | 22 | 64,7% | [47,1%; 79,4%] |
| T3 | 34 | 26 | 76,5% | [61,8%; 88,2%] |

| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |
|---|---|---|---|---|
| Q de Cochran (4 tratamentos) | Q = 11,56 (gl = 3) | 0,009 | — | — |
| McNemar exato T0 x T1 | discordantes 6/2 | 0,289 | 0,289 | +11,8 p.p. [-2,9 p.p.; +26,5 p.p.] |
| McNemar exato T2 x T3 | discordantes 2/6 | 0,289 | 0,289 | -11,8 p.p. [-26,5 p.p.; +2,9 p.p.] |

