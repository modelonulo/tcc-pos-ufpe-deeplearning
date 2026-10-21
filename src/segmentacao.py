"""Segmentação por tamanho e estrutural dos documentos extraídos.

Os tokens são contados com o tokenizador do modelo de embeddings
(BAAI/bge-m3). O texto de cada chunk é um recorte do texto extraído, pelos
offsets dos tokens: nada é decodificado, e as quebras de linha das pipe
tables são preservadas.

- Por tamanho: janelas de 512 tokens com sobreposição de 50, sobre o texto
  inteiro do documento, ignorando títulos e tabelas.
- Estrutural: o documento é dividido em seções nos títulos. O texto corrido de
  cada seção é agrupado em chunks de até 512 tokens, cortados preferencialmente
  em quebra de linha. Cada tabela vira um chunk próprio, acompanhada do título
  curto imediatamente anterior (só blocos de título: um texto curto antes da
  tabela pode ser a nota de rodapé da tabela anterior). Tabelas até o teto
  ficam inteiras; acima do teto, são divididas por linhas, com o cabeçalho
  repetido em cada parte (o texto da parte deixa então de ser um recorte
  contíguo: é cabeçalho + linhas). O teto é escolhido acima da maior tabela
  do eval set (ver scripts/construir_indices.py), para que nenhuma tabela
  avaliada seja dividida.
"""

from dataclasses import asdict, dataclass

from src.extracao import Bloco, DocumentoExtraido

MODELO_TOKENIZADOR = "BAAI/bge-m3"
TAMANHO = 512
SOBREPOSICAO = 50
MAX_TOKENS_LEGENDA = 64  # título curto antes de uma tabela vai junto com ela


@dataclass
class Chunk:
    chunk_id: str
    tratamento: str
    documento: str
    paginas: list[int]
    texto: str
    n_tokens: int
    inicio: int  # offset no texto extraído do documento
    fim: int
    contem_tabela: bool = False


@dataclass
class TabelaAcimaDoTeto:
    tratamento: str
    documento: str
    paginas: list[int]
    n_tokens: int  # tabela inteira, antes da divisão
    teto: int
    n_partes: int
    chunk_ids: list[str]


class Tokenizador:
    """Tokenizador do modelo de embeddings, sem tokens especiais, com offsets."""

    def __init__(self, modelo: str = MODELO_TOKENIZADOR):
        from transformers import AutoTokenizer

        self._tok = AutoTokenizer.from_pretrained(modelo).backend_tokenizer

    def offsets(self, texto: str) -> list[tuple[int, int]]:
        return self._tok.encode(texto, add_special_tokens=False).offsets

    def contar(self, texto: str) -> int:
        return len(self._tok.encode(texto, add_special_tokens=False).ids)


def _paginas(blocos: list[Bloco], inicio: int, fim: int) -> list[int]:
    return sorted({p for b in blocos if b.inicio < fim and b.fim > inicio for p in b.paginas_entre(inicio, fim)})


def _janelas(offsets, tamanho: int, sobreposicao: int):
    """Intervalos [i, j) de índices de token, com a sobreposição pedida."""
    passo = tamanho - sobreposicao
    i = 0
    while i < len(offsets):
        j = min(i + tamanho, len(offsets))
        yield i, j
        if j == len(offsets):
            break
        i += passo


def segmentar_por_tamanho(
    doc: DocumentoExtraido,
    tratamento: str,
    tok: Tokenizador,
    tamanho: int = TAMANHO,
    sobreposicao: int = SOBREPOSICAO,
) -> list[Chunk]:
    offsets = tok.offsets(doc.texto)
    chunks = []
    for n, (i, j) in enumerate(_janelas(offsets, tamanho, sobreposicao)):
        inicio, fim = offsets[i][0], offsets[j - 1][1]
        chunks.append(
            Chunk(
                chunk_id=f"{tratamento}-{doc.doc_id}-{n:04d}",
                tratamento=tratamento,
                documento=doc.doc_id,
                paginas=_paginas(doc.blocos, inicio, fim),
                texto=doc.texto[inicio:fim],
                n_tokens=j - i,
                inicio=inicio,
                fim=fim,
                contem_tabela=any(
                    b.tipo == "tabela" and b.inicio < fim and b.fim > inicio for b in doc.blocos
                ),
            )
        )
    return chunks


def _dividir_texto(texto: str, base: int, tok: Tokenizador, tamanho: int) -> list[tuple[int, int]]:
    """Corta um trecho de texto corrido em pedaços de até `tamanho` tokens.

    Corta na última quebra de linha da janela, se ela estiver na segunda
    metade; senão, no limite de tokens. Devolve offsets absolutos.
    """
    offsets = tok.offsets(texto)
    pedacos, i = [], 0
    while i < len(offsets):
        j = min(i + tamanho, len(offsets))
        if j < len(offsets):
            for k in range(j - 1, i + tamanho // 2, -1):
                if "\n" in texto[offsets[k][1] : offsets[k + 1][0]]:
                    j = k + 1
                    break
        pedacos.append((base + offsets[i][0], base + offsets[j - 1][1]))
        i = j
    return pedacos


def _dividir_tabela(
    doc: DocumentoExtraido, inicio: int, bloco: Bloco, tok: Tokenizador, teto: int
) -> list[tuple[int, int, str]]:
    """Partes (inicio, fim, texto) de uma tabela acima do teto, por linhas.

    O cabeçalho (título anexado, mais o cabeçalho registrado na extração ou,
    na falta dele, a primeira linha da tabela) abre todas as partes. Linhas
    que não são da pipe table (texto entre fragmentos) seguem a linha anterior.
    """
    texto = doc.texto
    fim_cab = bloco.cabecalho_fim
    if fim_cab is None or not inicio < fim_cab <= bloco.fim:
        quebra = texto.find("\n", bloco.inicio, bloco.fim)
        fim_cab = bloco.fim if quebra == -1 else quebra
    cabecalho = texto[inicio:fim_cab].rstrip("\n")
    n_cab = tok.contar(cabecalho + "\n")

    # unidades: (inicio, fim) de cada linha do corpo, agrupando continuações
    unidades: list[list[int]] = []
    pos = fim_cab + 1 if texto[fim_cab : fim_cab + 1] == "\n" else fim_cab
    pipe = doc.extracao == "docling"  # no Docling, só linhas "|...|" são linhas da tabela
    while pos < bloco.fim:
        quebra = texto.find("\n", pos, bloco.fim)
        fim_linha = bloco.fim if quebra == -1 else quebra
        linha = texto[pos:fim_linha]
        if unidades and (not linha.strip() or (pipe and not linha.lstrip().startswith("|"))):
            unidades[-1][1] = fim_linha
        else:
            unidades.append([pos, fim_linha])
        pos = fim_linha + 1

    partes: list[tuple[int, int, str]] = []
    atual: list[list[int]] = []
    tokens_atual = n_cab
    for u in unidades:
        n_u = tok.contar(texto[u[0] : u[1]] + "\n")
        if atual and tokens_atual + n_u > teto:
            partes.append((atual[0][0], atual[-1][1], cabecalho + "\n" + texto[atual[0][0] : atual[-1][1]]))
            atual, tokens_atual = [], n_cab
        atual.append(u)
        tokens_atual += n_u
    if atual:
        partes.append((atual[0][0], atual[-1][1], cabecalho + "\n" + texto[atual[0][0] : atual[-1][1]]))
    if partes:  # a primeira parte começa no início da tabela (com o título)
        partes[0] = (inicio, partes[0][1], partes[0][2])
    return partes


def segmentar_estrutural(
    doc: DocumentoExtraido,
    tratamento: str,
    tok: Tokenizador,
    tamanho: int = TAMANHO,
    teto: int | None = None,
) -> tuple[list[Chunk], list[TabelaAcimaDoTeto]]:
    """Segmentação estrutural; `teto=None` mantém todas as tabelas inteiras."""
    # 1. Seções: cada título abre uma seção; títulos seguidos se acumulam.
    secoes: list[list[Bloco]] = []
    for bloco in doc.blocos:
        if bloco.tipo == "titulo" and (not secoes or any(b.tipo != "titulo" for b in secoes[-1])):
            secoes.append([bloco])
        elif secoes:
            secoes[-1].append(bloco)
        else:
            secoes.append([bloco])

    # 2. Dentro de cada seção, intervalos (inicio, fim, bloco de tabela ou None).
    intervalos: list[tuple[int, int, Bloco | None]] = []
    for secao in secoes:
        corrente: list[Bloco] = []  # blocos de texto e título acumulados

        def descarregar(blocos: list[Bloco]) -> None:
            if not blocos:
                return
            inicio, fim = blocos[0].inicio, blocos[-1].fim
            for a, b in _dividir_texto(doc.texto[inicio:fim], inicio, tok, tamanho):
                intervalos.append((a, b, None))

        for bloco in secao:
            if bloco.tipo != "tabela":
                corrente.append(bloco)
                continue
            inicio = bloco.inicio
            if (
                corrente
                and corrente[-1].tipo == "titulo"
                and tok.contar(doc.texto[corrente[-1].inicio : corrente[-1].fim]) <= MAX_TOKENS_LEGENDA
            ):
                inicio = corrente.pop().inicio  # título da tabela a acompanha
            descarregar(corrente)
            corrente = []
            intervalos.append((inicio, bloco.fim, bloco))
        descarregar(corrente)

    # 3. Chunks; tabelas acima do teto são divididas por linhas e registradas.
    chunks: list[Chunk] = []
    acima: list[TabelaAcimaDoTeto] = []

    def novo_chunk(inicio: int, fim: int, texto: str, eh_tabela: bool, n_tokens: int | None = None) -> Chunk:
        chunk = Chunk(
            chunk_id=f"{tratamento}-{doc.doc_id}-{len(chunks):04d}",
            tratamento=tratamento,
            documento=doc.doc_id,
            paginas=_paginas(doc.blocos, inicio, fim),
            texto=texto,
            n_tokens=tok.contar(texto) if n_tokens is None else n_tokens,
            inicio=inicio,
            fim=fim,
            contem_tabela=eh_tabela,
        )
        chunks.append(chunk)
        return chunk

    for inicio, fim, bloco in intervalos:
        texto = doc.texto[inicio:fim]
        n_tokens = tok.contar(texto)
        if bloco is None or teto is None or n_tokens <= teto:
            novo_chunk(inicio, fim, texto, bloco is not None, n_tokens)
            continue
        partes = [novo_chunk(a, b, t, True) for a, b, t in _dividir_tabela(doc, inicio, bloco, tok, teto)]
        acima.append(
            TabelaAcimaDoTeto(
                tratamento, doc.doc_id, _paginas(doc.blocos, inicio, fim), n_tokens, teto,
                len(partes), [c.chunk_id for c in partes],
            )
        )
    return chunks, acima


def chunk_para_dict(chunk: Chunk) -> dict:
    return asdict(chunk)
