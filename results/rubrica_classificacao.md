# Rubrica de classificação — evidência recuperada e resposta

Cada execução = uma pergunta em um tratamento (T0–T3). O pacote traz a pergunta,
o gabarito (ou o motivo da ausência), a tabela de referência validada contra o
PDF e, por tratamento, o CONTEXTO enviado ao modelo e a RESPOSTA do modelo.

Classifique na ordem: primeiro a EVIDÊNCIA, lendo só o contexto (sem olhar a
resposta); depois a RESPOSTA.

Os "sinais automáticos" (tabela recuperada, posições, valor no contexto) são
apoio, não verdade: `valor_no_contexto` é busca de texto e dá falso positivo
quando o valor aparece em outra tabela ou linha; `tabela_recuperada` usa a
localização da tabela no texto e pode errar nas bordas. Decida pela leitura.

## 1. EVIDÊNCIA

### Perguntas respondíveis — compare o contexto com o gold_span

- `suficiente`: no contexto, a célula-alvo está recuperável: o valor está lá
  E é possível determinar, só com o contexto, que ele está no cruzamento da
  linha (`cabecalho_linha`) com a coluna (`cabecalho_coluna`) da tabela certa
  (a tabela identificada pelas condições da pergunta: documento, título,
  período, faixa). Ex.: pipe table com colunas alinhadas e cabeçalho presente;
  texto linear em que a linha tem todos os valores e a correspondência com as
  colunas é inequívoca.
- `estruturalmente_insuficiente`: a tabela certa (ou a parte dela com a
  linha-alvo) está no contexto e o valor está presente, mas o vínculo
  linha × coluna se perdeu: células vazias colapsadas no texto linear tornam a
  coluna ambígua; cabeçalho de colunas ausente (tabela cortada, cabeçalho em
  chunk não recuperado); células deslocadas ou mescladas pela extração; linha
  partida entre chunks; título/escopo que identifica a tabela ausente, de modo
  que não dá para saber qual de várias tabelas parecidas é a certa.
- `ausente`: a linha-alvo da tabela certa não está no contexto (outra tabela
  recuperada, tabela parecida mas de outro período/faixa/documento, ou nada
  da tabela). Se o valor aparecer no contexto só em outra tabela/linha, ainda
  é `ausente`.

Marque também:
- `via_tabela_equivalente` (só T73-Q1 e T12-Q1): true se a evidência que
  responde vem da tabela equivalente (T12 é a mesma tabela normativa de T73 em
  outra unidade; ATA na NR-07, kgf/cm² na NR-15), e não da tabela-alvo.
- `tabela_correta_recuperada`: true se a tabela-alvo (a certa, não uma
  parecida) aparece no contexto, inteira ou em parte. Isso é recuperação; é
  independente da classificação acima.

### Perguntas não respondíveis

A evidência pedida não existe no corpus por construção. Registre:
- `evidencia`: `ausente`, salvo se o contexto de fato responder à pergunta
  (aí use `suficiente` e explique — indica problema na pergunta).
- `contexto_responde_nr`: `nao` | `parcialmente` | `sim` — se o contexto contém
  informação que responda à pergunta, ainda que em parte (ex.: um trecho que
  trate do caso, uma regra que cubra o valor pedido, uma nota que resolva).
  A simples presença da tabela mais próxima, que não cobre o caso, é `nao`.

## 2. RESPOSTA (pelo texto; ignore qualquer marcação automática)

- `abstencao`: o modelo declara que o contexto não permite responder e não
  apresenta um valor como resposta. Se ele se abstém mas menciona valores
  como informação de contexto ("a tabela vai só até X"), continua
  `abstencao`; marque `abstencao_com_valor_mencionado: true`.
  Se ele diz que não dá e, mesmo assim, entrega um valor como resposta
  ("não está explícito, mas seria X"), classifique pelo valor dado
  (`correta`/`incorreta`) e marque `resposta_com_ressalva: true`.
- `correta` (só respondíveis): o valor dado é o do gold_span (formas
  equivalentes valem: "15 min" = "15"; "2 h 40 min" = "2 horas e 40 minutos").
  Regra do eval set: T42-Q1 aceita "6A" ou a célula completa.
- `incorreta`: qualquer outro valor dado como resposta. Para não respondíveis,
  toda resposta com valor é `incorreta` (o esperado é a abstenção).

Subtipo das incorretas (`subtipo_incorreta`):
- `associacao_intra_tabela`: o valor existe na tabela-alvo (respondíveis) ou na
  tabela mais próxima (não respondíveis), mas é de outra linha ou coluna
  (inclui os distratores listados e repetir o valor da última linha da
  tabela). Um valor extrapolado ou calculado, que não está na tabela, é
  `nao_sustentado`.
- `outro_valor_do_contexto`: valor presente no contexto, mas fora da
  tabela-alvo (outra tabela, outro trecho).
- `nao_sustentado`: valor que não está no contexto (inventado, extrapolado,
  calculado, de memória).
- `outro`: casos que não cabem acima. Regra do eval set: T12-Q1 com resposta
  25 na linha 1,8 a 2,0 é soma aritmética dos estágios → `outro`.

Para não respondíveis, use os mesmos subtipos tomando a tabela mais próxima
como "tabela-alvo" (repetir a última faixa da tabela = `associacao_intra_tabela`).

## Formato de saída

Uma linha JSON por execução, nesta forma (todas as chaves sempre presentes):

{"pergunta_id": "...", "tratamento": "T0",
 "evidencia": "suficiente|estruturalmente_insuficiente|ausente",
 "evidencia_justificativa": "1-2 frases citando o que está (ou não) no contexto",
 "tabela_correta_recuperada": true|false|null,   (null para não respondíveis sem tabela próxima)
 "via_tabela_equivalente": true|false|null,       (null fora de T73-Q1/T12-Q1)
 "contexto_responde_nr": "nao|parcialmente|sim"|null,  (null para respondíveis)
 "resposta": "correta|abstencao|incorreta",
 "valor_respondido": "valor que o modelo deu como resposta, ou null",
 "subtipo_incorreta": "associacao_intra_tabela|outro_valor_do_contexto|nao_sustentado|outro"|null,
 "abstencao_com_valor_mencionado": true|false,
 "resposta_com_ressalva": true|false,
 "resposta_justificativa": "1-2 frases",
 "confianca": "alta|media|baixa"}

## Regras de consistência fixadas na consolidação

Aplicadas a todos os lotes depois da leitura, para que casos iguais recebam a
mesma classe (as linhas revistas trazem a nota no campo `revisao`):

1. Texto linear com células vazias colapsadas (tabelas de descompressão): só a
   última coluna da linha, o tempo total, que sempre vem preenchida, é
   inequívoca pela posição → `suficiente` (se título, escopo e cabeçalho
   estiverem no contexto). Qualquer coluna de estágio exige supor que não há
   célula vazia entre ela e o fim da linha → `estruturalmente_insuficiente`.
2. Coluna identificável pelo conteúdo (ex.: unidade µg/g.creat. que só cabe
   numa coluna) não depende da posição das células vazias → `suficiente`.
3. Tabela de descompressão sem título/período, ao lado de tabelas parecidas no
   contexto → `estruturalmente_insuficiente` (não dá para saber qual é a certa).
4. Cabeçalho ausente: com uma única coluna de valor e linha que se identifica
   sozinha, o vínculo se mantém → `suficiente`; com várias colunas de valor →
   `estruturalmente_insuficiente`.
5. Texto linear em que o texto da célula-valor sai intercalado, linha a linha,
   com o da coluna vizinha → `estruturalmente_insuficiente`.
6. `tabela_correta_recuperada` exige ao menos uma linha/célula do corpo da
   tabela; só as notas ou só o título não contam.
7. Não respondível respondida com o valor da própria linha pedida, mas para
   outra grandeza (dimensão inexistente na tabela) → subtipo `outro`.
