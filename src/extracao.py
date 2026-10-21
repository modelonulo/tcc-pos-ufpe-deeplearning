"""Extração linear (pdfplumber) e estruturada (Docling) dos PDFs do corpus.

Cada extração grava, por documento, em data/processed/extracao/{linear,docling}/:

- {doc_id}.txt (linear) ou {doc_id}.md (Docling): o texto extraído;
- {doc_id}.blocos.jsonl: um bloco por linha, com tipo ("titulo", "texto" ou
  "tabela"), offsets [inicio, fim) no texto e páginas de origem;
- {doc_id}.docling.json (só Docling): a conversão completa, para que o
  Markdown possa ser regenerado sem reconverter o PDF.

O texto é o que vai para a segmentação por tamanho. Os blocos são usados pela
segmentação estrutural (fronteiras de título e de tabela) e para atribuir
páginas aos chunks.

Na extração linear o texto é exatamente extract_text() de cada página,
concatenado. As fronteiras de tabela vêm das bounding boxes de find_tables()
do próprio pdfplumber: uma linha de texto pertence a uma tabela quando seu
centro vertical cai dentro da caixa. Como find_tables() não reconhece tabelas
que só têm réguas verticais, essas regiões são detectadas à parte. O texto
não é alterado por isso.
"""

import csv
import json
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
CORPUS_DIR = RAIZ_PROJETO / "data/corpus"
MANIFEST = CORPUS_DIR / "corpus_manifest.csv"
EXTRACAO_DIR = RAIZ_PROJETO / "data/processed/extracao"

EXTRACOES = ("linear", "docling")
EXTENSAO = {"linear": ".txt", "docling": ".md"}

RE_NR = re.compile(r"^NR\s*0?(\d+)\b", re.IGNORECASE)
RE_TITULO_LINEAR = re.compile(
    r"^(ANEXO|CAP[IÍ]TULO|SE[CÇ][AÃ]O|T[IÍ]TULO|QUADRO|TABELA)\b", re.IGNORECASE
)
# Linhas de transição de página que não interrompem uma tabela contínua
# (número de página, cabeçalho curto). Usado para unir tabelas entre páginas.
MAX_LINHAS_ENTRE_PAGINAS = 3
MAX_CHARS_LINHA_ENTRE_PAGINAS = 60
# Título numerado de tabela ("TABELA 3 - ...", "QUADRO N.º 4", "Quadro I").
# Dentro de uma região de tabela, abre uma nova tabela: as duas extrações
# às vezes enxergam várias tabelas tituladas como uma única grade.
RE_TITULO_TABELA = re.compile(
    r"^\W*(TABELA|QUADRO)\s+(N\.?\s*[ºo°]\s*)?(\d+|[IVXL]+)\b", re.IGNORECASE
)
RE_TITULO_TABELA_CELULA = re.compile(
    r"\b(TABELA|QUADRO)\s+(N\.?\s*[ºo°]\s*)?(\d+|[IVXL]+)\b", re.IGNORECASE
)
RE_SEPARADOR_PIPE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
RE_SEPARADOR_PIPE_MULTI = re.compile(r"^\s*\|[ \t:|-]+\|[ \t]*$", re.MULTILINE)
RE_ESPACOS = re.compile(r" {2,}")
MIN_REGUAS_VERTICAIS = 3
MIN_ALTURA_TABELA = 10.0  # pontos


@dataclass
class Bloco:
    tipo: str  # "titulo", "texto" ou "tabela"
    inicio: int
    fim: int
    paginas: list[int] = field(default_factory=list)
    # Só em tabelas: fim (exclusivo) do cabeçalho, repetido nas partes quando
    # a tabela excede o teto da segmentação estrutural.
    cabecalho_fim: int | None = None
    # [offset, página] onde cada página começa dentro do bloco, para que um
    # trecho de uma tabela longa receba só as páginas que de fato cobre.
    inicios_pagina: list[list[int]] | None = None

    def paginas_entre(self, inicio: int, fim: int) -> list[int]:
        if not self.inicios_pagina:
            return list(self.paginas)
        limites = [o for o, _ in self.inicios_pagina[1:]] + [self.fim + 1]
        return [
            pg for (o, pg), prox in zip(self.inicios_pagina, limites) if o < fim and prox > inicio
        ]


@dataclass
class DocumentoExtraido:
    doc_id: str
    arquivo: str
    extracao: str
    texto: str
    blocos: list[Bloco]


def doc_id_de(arquivo: str) -> str:
    """Identificador curto do documento, no padrão de eval_set/tabelas.jsonl."""
    m = RE_NR.match(arquivo)
    if m:
        return f"NR{int(m.group(1)):02d}"
    if arquivo.lower().startswith("regulamento_sgso"):
        return "SGSO"
    if arquivo.lower().startswith("resolucao-43-2007"):
        return "RES-ANP-43"
    raise ValueError(f"Documento sem identificador conhecido: {arquivo}")


def listar_corpus() -> list[tuple[str, Path]]:
    """(doc_id, caminho) para cada PDF listado no manifest."""
    with MANIFEST.open(encoding="utf-8-sig") as f:
        arquivos = [linha["arquivo"] for linha in csv.DictReader(f)]
    return [(doc_id_de(a), CORPUS_DIR / a) for a in arquivos]


# ---------------------------------------------------------------- linear ---


def _caixas_reguas_verticais(pagina, tol: float = 2.0) -> list[tuple[float, float, float, float]]:
    """Regiões delimitadas por réguas verticais, para tabelas sem linhas horizontais.

    Algumas tabelas (NR-16) só têm as réguas verticais entre colunas, e
    find_tables() não as reconhece. Considera-se tabela a faixa vertical em
    que pelo menos MIN_REGUAS_VERTICAIS réguas, em posições x distintas, se
    sobrepõem. Exigir três réguas (duas colunas) evita tomar a moldura de uma
    página ou caixa de texto por tabela.
    """
    por_x: dict[float, list[tuple[float, float]]] = {}
    for e in pagina.vertical_edges:
        if e["bottom"] - e["top"] < 3:
            continue
        x = next((k for k in por_x if abs(k - e["x0"]) <= tol), e["x0"])
        por_x.setdefault(x, []).append((e["top"], e["bottom"]))

    reguas = []  # (x, top, bottom), com segmentos contíguos unidos
    for x, intervalos in por_x.items():
        intervalos.sort()
        top, bottom = intervalos[0]
        for a, b in intervalos[1:]:
            if a <= bottom + tol:
                bottom = max(bottom, b)
            else:
                reguas.append((x, top, bottom))
                top, bottom = a, b
        reguas.append((x, top, bottom))

    ys = sorted({y for _, a, b in reguas for y in (a, b)})
    caixas, aberta = [], None
    for a, b in zip(ys, ys[1:]):
        meio = (a + b) / 2
        ativas = [r for r in reguas if r[1] <= meio <= r[2]]
        if len({round(r[0]) for r in ativas}) >= MIN_REGUAS_VERTICAIS:
            x0, x1 = min(r[0] for r in ativas), max(r[0] for r in ativas)
            if aberta and abs(aberta[3] - a) <= tol:
                aberta = [min(aberta[0], x0), aberta[1], max(aberta[2], x1), b]
            else:
                if aberta:
                    caixas.append(aberta)
                aberta = [x0, a, x1, b]
        elif aberta and b - aberta[3] > tol:
            caixas.append(aberta)
            aberta = None
    if aberta:
        caixas.append(aberta)
    return [tuple(c) for c in caixas if c[3] - c[1] >= MIN_ALTURA_TABELA]


def _caixas_tabela(pagina) -> list[tuple[tuple[float, float, float, float], float | None]]:
    """Caixas de find_tables() e de réguas verticais, com sobrepostas unidas.

    Cada caixa vem com o limite inferior da primeira linha da grade (o
    cabeçalho), quando find_tables() o fornece. Na união, vale o cabeçalho
    da caixa mais alta (as caixas são percorridas de cima para baixo).
    """
    caixas = [(t.bbox, t.rows[0].bbox[3] if t.rows else None) for t in pagina.find_tables()]
    caixas += [(c, None) for c in _caixas_reguas_verticais(pagina)]
    unidas: list[list] = []
    for (x0, top, x1, bottom), cab in sorted(caixas, key=lambda c: c[0][1]):
        for u in unidas:
            if top < u[3] and bottom > u[1] and x0 < u[2] and x1 > u[0]:
                u[0], u[1] = min(u[0], x0), min(u[1], top)
                u[2], u[3] = max(u[2], x1), max(u[3], bottom)
                break
        else:
            unidas.append([x0, top, x1, bottom, cab])
    return [(tuple(u[:4]), u[4]) for u in unidas]


def _indice_caixa(linha: dict, caixas) -> int | None:
    meio = (linha["top"] + linha["bottom"]) / 2
    for i, ((x0, top, x1, bottom), _) in enumerate(caixas):
        if top <= meio <= bottom and linha["x0"] < x1 and linha["x1"] > x0:
            return i
    return None


def _eh_titulo_linear(texto: str) -> bool:
    texto = texto.strip()
    if RE_TITULO_LINEAR.match(texto) or RE_NR.match(texto):
        return True
    letras = [c for c in texto if c.isalpha()]
    return 4 <= len(letras) and len(texto) <= 100 and texto.upper() == texto


def extrair_linear(doc_id: str, caminho: Path) -> DocumentoExtraido:
    import pdfplumber

    # Cada linha vira (texto, pagina, rotulo); rotulo é "titulo", "texto" ou
    # ("tabela", pagina, indice_caixa, indice_subtabela). Linhas de cabeçalho
    # de tabela ficam em `cabecalho` (índices em `linhas`).
    linhas: list[tuple[str, int, object]] = []
    cabecalho: set[int] = set()
    with pdfplumber.open(caminho) as pdf:
        for n, pagina in enumerate(pdf.pages, start=1):
            texto = pagina.extract_text() or ""
            if not texto:
                continue
            textos = texto.split("\n")
            posicoes = pagina.extract_text_lines()
            caixas = _caixas_tabela(pagina)
            # extract_text() e extract_text_lines() agrupam os caracteres da
            # mesma forma; se divergirem, a página fica sem marcação de tabela.
            alinhadas = [p["text"] for p in posicoes] == textos
            subtabela: dict[int, int] = {}
            for i, t in enumerate(textos):
                caixa = _indice_caixa(posicoes[i], caixas) if alinhadas else None
                if caixa is not None:
                    titulo = bool(RE_TITULO_TABELA.match(t))
                    if titulo:
                        subtabela[caixa] = subtabela.get(caixa, 0) + 1
                    sub = subtabela.get(caixa, 0)
                    fim_cab = caixas[caixa][1]
                    meio = (posicoes[i]["top"] + posicoes[i]["bottom"]) / 2
                    if titulo or (sub == 0 and fim_cab is not None and meio <= fim_cab):
                        cabecalho.add(len(linhas))
                    rotulo = ("tabela", n, caixa, sub)
                elif _eh_titulo_linear(t):
                    rotulo = "titulo"
                else:
                    rotulo = "texto"
                linhas.append((t, n, rotulo))

    _unir_tabelas_entre_paginas(linhas)

    partes, blocos, pos = [], [], 0
    atual: Bloco | None = None
    rotulo_atual = None
    no_cabecalho = False  # ainda nas linhas iniciais de cabeçalho do bloco
    for idx, (t, n, rotulo) in enumerate(linhas):
        inicio, fim = pos, pos + len(t)
        partes.append(t)
        pos = fim + 1  # "\n"
        tipo = rotulo[0] if isinstance(rotulo, tuple) else rotulo
        # Tabelas podem atravessar páginas (após a união acima); texto não.
        continua = rotulo == rotulo_atual and (tipo == "tabela" or n == atual.paginas[-1])
        if atual is not None and tipo != "titulo" and continua:
            atual.fim = fim
            if n not in atual.paginas:
                atual.paginas.append(n)
                atual.inicios_pagina.append([inicio, n])
        else:
            atual = Bloco(tipo, inicio, fim, [n], inicios_pagina=[[inicio, n]])
            blocos.append(atual)
            rotulo_atual = rotulo
            no_cabecalho = tipo == "tabela"
        if no_cabecalho:
            if idx in cabecalho:
                atual.cabecalho_fim = fim
            else:
                no_cabecalho = False
    return DocumentoExtraido(doc_id, caminho.name, "linear", "\n".join(partes), blocos)


def _titulo_tabela(linha: str) -> str | None:
    """Título normalizado se a linha abre uma tabela numerada, senão None."""
    if not RE_TITULO_TABELA.match(linha):
        return None
    return " ".join(re.sub(r"[^\w\s]", " ", linha).upper().split())


def _mesmo_titulo(atual: str | None, seguinte: str | None) -> bool:
    """Fragmento sem título continua a tabela; com título, só se for o mesmo."""
    return seguinte is None or seguinte == atual


def _curta(linha) -> bool:
    return len(linha[0]) <= MAX_CHARS_LINHA_ENTRE_PAGINAS


def _unir_tabelas_entre_paginas(linhas: list) -> None:
    """Une a tabela que fecha uma página à tabela que abre a seguinte.

    Duas tabelas são contínuas quando a primeira é o último conteúdo da sua
    página e a segunda o primeiro da página seguinte, separadas no máximo por
    MAX_LINHAS_ENTRE_PAGINAS linhas curtas (número de página, cabeçalho).
    Essas linhas intermediárias passam a fazer parte da tabela. Se a tabela da
    página seguinte abre com um título (RE_TITULO_TABELA) diferente do título
    da tabela atual, são tabelas distintas e não se unem.
    """
    eh_tabela = [isinstance(r, tuple) for _, _, r in linhas]
    i = 0
    while i < len(linhas):
        if not eh_tabela[i]:
            i += 1
            continue
        rotulo = linhas[i][2]
        j = i
        while j + 1 < len(linhas) and linhas[j + 1][2] == rotulo:
            j += 1
        k = j + 1
        while (
            k < len(linhas)
            and not eh_tabela[k]
            and _curta(linhas[k])
            and not RE_TITULO_LINEAR.match(linhas[k][0].strip())
        ):
            k += 1
        unir = (
            k < len(linhas)
            and eh_tabela[k]
            and k - j - 1 <= MAX_LINHAS_ENTRE_PAGINAS
            and linhas[k][1] == linhas[j][1] + 1
            and _mesmo_titulo(_titulo_tabela(linhas[i][0]), _titulo_tabela(linhas[k][0]))
        )
        if unir:
            proximo = linhas[k][2]
            m = j + 1
            while m < len(linhas) and (m < k or linhas[m][2] == proximo):
                linhas[m] = (linhas[m][0], linhas[m][1], rotulo)
                eh_tabela[m] = True
                m += 1
            continue  # a tabela estendida pode continuar na página seguinte
        i = j + 1


# --------------------------------------------------------------- docling ---


@lru_cache(maxsize=1)
def criar_conversor_docling():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
    from docling.document_converter import DocumentConverter, PdfFormatOption

    opcoes = PdfPipelineOptions()
    opcoes.do_ocr = False  # todos os PDFs do corpus têm camada de texto
    opcoes.do_table_structure = True
    opcoes.table_structure_options.mode = TableFormerMode.ACCURATE
    opcoes.table_structure_options.do_cell_matching = True
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opcoes)}
    )


def _compactar_pipe_table(md: str) -> str:
    """Remove o preenchimento de espaços que o Docling põe nas células.

    O alinhamento visual não muda a tabela, mas os espaços viram tokens e
    ocupariam a janela de 512 tokens dos chunks da extração Docling.
    """
    linhas = []
    for linha in md.splitlines():
        if RE_SEPARADOR_PIPE.match(linha):
            linha = "|" + "---|" * (linha.count("|") - 1)
        elif linha.lstrip().startswith("|"):
            linha = RE_ESPACOS.sub(" ", linha.strip())
        linhas.append(linha)
    return "\n".join(linhas)


def _celulas(linha: str) -> list[str]:
    return [c.strip() for c in linha.strip().strip("|").split("|")]


def _eh_linha_de_titulo(linha: str) -> str | None:
    """Título se a linha da pipe table for um título de tabela mesclado.

    O Docling repete o texto de uma célula mesclada em todas as colunas que
    ela ocupa; uma linha cujas células, em maioria e pelo menos duas, trazem
    um título numerado é o título de uma nova tabela dentro da mesma grade.
    """
    if not linha.lstrip().startswith("|") or RE_SEPARADOR_PIPE.match(linha):
        return None
    preenchidas = [c for c in _celulas(linha) if c]
    com_titulo = [c for c in preenchidas if RE_TITULO_TABELA_CELULA.search(c)]
    if len(com_titulo) >= 2 and 2 * len(com_titulo) >= len(preenchidas):
        celula = max(set(com_titulo), key=com_titulo.count)
        return celula[RE_TITULO_TABELA_CELULA.search(celula).start() :]
    return None


def _separar_por_titulos(md: str) -> list[str]:
    """Divide uma pipe table nas linhas de título, em pipe tables válidas.

    Cada parte começa pelo título, como legenda, seguido das linhas até o
    próximo título; a primeira linha da parte vira cabeçalho, com separador.
    """
    linhas = md.splitlines()
    cortes = [i for i, linha in enumerate(linhas) if _eh_linha_de_titulo(linha)]
    if not cortes:
        return [md]
    partes = []
    prefixo = linhas[: cortes[0]]
    if any(l.lstrip().startswith("|") for l in prefixo):
        partes.append("\n".join(prefixo).strip())
        prefixo = []
    for a, b in zip(cortes, cortes[1:] + [len(linhas)]):
        corpo = [l for l in linhas[a + 1 : b] if not RE_SEPARADOR_PIPE.match(l)]
        corpo_pipe = [l for l in corpo if l.lstrip().startswith("|")]
        legenda = "\n".join([*[l for l in prefixo if l.strip()], _eh_linha_de_titulo(linhas[a])])
        prefixo = []
        if not corpo_pipe:
            prefixo = [legenda]  # título sem linhas: vira legenda da próxima parte
            continue
        cabecalho = corpo[0]
        separador = "|" + "---|" * len(_celulas(cabecalho))
        partes.append("\n".join([legenda, "", cabecalho, separador, *corpo[1:]]).strip())
    if prefixo and partes:
        partes[-1] += "\n\n" + "\n".join(prefixo)
    return partes


def _titulo_md(md: str) -> str | None:
    """Legenda (primeira linha fora da pipe table) de um bloco de tabela."""
    primeira = md.lstrip().splitlines()[0] if md.strip() else ""
    if not primeira or primeira.lstrip().startswith("|"):
        return None
    return " ".join(re.sub(r"[^\w\s]", " ", primeira).upper().split())


def _markdown_item(item, doc) -> list[tuple[str, str]]:
    """(tipo, markdown) de um item do DoclingDocument; vazia se sem texto.

    Uma tabela pode render várias, se a grade contiver tabelas tituladas.
    """
    from docling_core.types.doc import (
        ListItem,
        PictureItem,
        SectionHeaderItem,
        TableItem,
        TextItem,
        TitleItem,
    )

    if isinstance(item, TableItem):
        md = _compactar_pipe_table(item.export_to_markdown(doc=doc).strip())
        return [("tabela", parte) for parte in _separar_por_titulos(md)] if md else []
    if isinstance(item, PictureItem):
        return []
    if isinstance(item, TitleItem):
        return [("titulo", f"# {item.text.strip()}")]
    if isinstance(item, SectionHeaderItem):
        return [("titulo", f"## {item.text.strip()}")]
    if isinstance(item, ListItem):
        marcador = (item.marker or "-").strip() or "-"
        return [("texto", f"{marcador} {item.text.strip()}")]
    if isinstance(item, TextItem) and item.text.strip():
        return [("texto", item.text.strip())]
    return []


def _item_de_transicao(item: tuple) -> bool:
    tipo, md = item[0], item[1]
    texto = md.lstrip("# ").strip()
    if tipo == "titulo":
        return len(texto) <= MAX_CHARS_LINHA_ENTRE_PAGINAS and not RE_TITULO_LINEAR.match(texto)
    return tipo == "texto" and len(texto) <= MAX_CHARS_LINHA_ENTRE_PAGINAS


def caminho_json_docling(doc_id: str) -> Path:
    return EXTRACAO_DIR / "docling" / f"{doc_id}.docling.json"


def converter_docling(doc_id: str, caminho: Path, reconverter: bool = False):
    """DoclingDocument do PDF, reaproveitando a conversão gravada em JSON."""
    from docling_core.types.doc import DoclingDocument

    destino = caminho_json_docling(doc_id)
    if destino.exists() and not reconverter:
        return DoclingDocument.load_from_json(destino)
    doc = criar_conversor_docling().convert(str(caminho)).document
    destino.parent.mkdir(parents=True, exist_ok=True)
    doc.save_as_json(destino)
    return doc


def extrair_docling(doc_id: str, caminho: Path, reconverter: bool = False) -> DocumentoExtraido:
    """Markdown do Docling, com tabelas como pipe tables.

    O Markdown é montado item a item (em vez de export_to_markdown() do
    documento inteiro) para manter as páginas de cada bloco. As legendas de
    tabela já saem no Markdown da própria tabela e não são repetidas.

    O Docling não une tabelas que atravessam páginas. Aplica-se a mesma regra
    da extração linear: uma tabela que abre a página seguinte continua a
    anterior se entre elas houver no máximo MAX_LINHAS_ENTRE_PAGINAS itens de
    curtos, que passam a fazer parte do bloco. Além de rodapés, o Docling
    costuma soltar entre os fragmentos cabeçalhos de coluna (como título de
    seção) e rótulos de linha ("II.", "III."); por isso títulos curtos também
    são aceitos, exceto os que abrem outra tabela ou anexo (QUADRO, TABELA...).
    Um fragmento com legenda própria, diferente da legenda da tabela anterior,
    é outra tabela e não se une.
    """
    from docling_core.types.doc import TableItem

    doc = converter_docling(doc_id, caminho, reconverter)
    legendas = {
        ref.cref
        for item, _ in doc.iterate_items()
        if isinstance(item, TableItem)
        for ref in item.captions
    }

    # (tipo, markdown, páginas, [(offset relativo, página)])
    itens: list[tuple[str, str, list[int], list[tuple[int, int]]]] = []
    for item, _ in doc.iterate_items():
        if item.self_ref in legendas:
            continue
        paginas = sorted({p.page_no for p in getattr(item, "prov", [])})
        for n, (tipo, md) in enumerate(_markdown_item(item, doc)):
            # só o primeiro fragmento de uma grade pode continuar a tabela anterior
            if tipo == "tabela" and paginas and n == 0:
                # pula até MAX_LINHAS_ENTRE_PAGINAS itens curtos no fim
                k = 0
                while k < min(MAX_LINHAS_ENTRE_PAGINAS, len(itens)) and _item_de_transicao(itens[-1 - k]):
                    k += 1
                j = len(itens) - k - 1
                if (
                    j >= 0
                    and itens[j][0] == "tabela"
                    and itens[j][2]
                    and paginas[0] == itens[j][2][-1] + 1
                    and _mesmo_titulo(_titulo_md(itens[j][1]), _titulo_md(md))
                ):
                    pedacos = [(it[1], it[3]) for it in itens[j:]] + [(md, [(0, paginas[0])])]
                    unido = "\n\n".join(m for m, _ in pedacos)
                    todas = sorted({p for it in itens[j:] for p in it[2]} | set(paginas))
                    inicios, deslocamento = [], 0
                    for m, ini in pedacos:
                        for o, pg in ini:
                            if not inicios or inicios[-1][1] != pg:
                                inicios.append((deslocamento + o, pg))
                        deslocamento += len(m) + 2
                    del itens[j:]
                    itens.append(("tabela", unido, todas, inicios))
                    continue
            itens.append((tipo, md, paginas, [(0, paginas[0])] if paginas else []))

    partes, blocos, pos = [], [], 0
    for tipo, md, paginas, inicios in itens:
        partes.append(md)
        bloco = Bloco(tipo, pos, pos + len(md), paginas, inicios_pagina=[[pos + o, pg] for o, pg in inicios] or None)
        if tipo == "tabela":
            # cabeçalho: legenda, linha de cabeçalho e separador da primeira tabela
            sep = next((m for m in RE_SEPARADOR_PIPE_MULTI.finditer(md)), None)
            bloco.cabecalho_fim = pos + sep.end() if sep else None
        blocos.append(bloco)
        pos += len(md) + 2  # "\n\n"
    return DocumentoExtraido(doc_id, caminho.name, "docling", "\n\n".join(partes), blocos)


# ------------------------------------------------------------- gravação ---


def caminho_texto(extracao: str, doc_id: str) -> Path:
    return EXTRACAO_DIR / extracao / f"{doc_id}{EXTENSAO[extracao]}"


def caminho_blocos(extracao: str, doc_id: str) -> Path:
    return EXTRACAO_DIR / extracao / f"{doc_id}.blocos.jsonl"


def gravar(documento: DocumentoExtraido) -> None:
    destino = caminho_texto(documento.extracao, documento.doc_id)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(documento.texto, encoding="utf-8")
    with caminho_blocos(documento.extracao, documento.doc_id).open("w", encoding="utf-8") as f:
        for bloco in documento.blocos:
            linha = {"doc_id": documento.doc_id, "arquivo": documento.arquivo, **asdict(bloco)}
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")


def carregar(extracao: str, doc_id: str) -> DocumentoExtraido:
    texto = caminho_texto(extracao, doc_id).read_text(encoding="utf-8")
    blocos, arquivo = [], ""
    with caminho_blocos(extracao, doc_id).open(encoding="utf-8") as f:
        for linha in f:
            d = json.loads(linha)
            arquivo = d["arquivo"]
            blocos.append(
                Bloco(
                    d["tipo"], d["inicio"], d["fim"], d["paginas"],
                    d.get("cabecalho_fim"), d.get("inicios_pagina"),
                )
            )
    return DocumentoExtraido(doc_id, arquivo, extracao, texto, blocos)


def extrair_corpus(extracao: str, refazer: bool = False) -> list[DocumentoExtraido]:
    """Extrai (ou carrega do disco) todos os documentos do corpus.

    Sem `refazer`, reaproveita o texto já gravado. Na extração Docling, a
    conversão do PDF fica em {doc_id}.docling.json e só é refeita com `refazer`.
    """
    documentos = []
    for doc_id, caminho in listar_corpus():
        if not refazer and caminho_texto(extracao, doc_id).exists() and caminho_blocos(extracao, doc_id).exists():
            documentos.append(carregar(extracao, doc_id))
            continue
        print(f"  extraindo [{extracao}] {doc_id} ...", flush=True)
        if extracao == "linear":
            documento = extrair_linear(doc_id, caminho)
        else:
            documento = extrair_docling(doc_id, caminho, reconverter=refazer)
        gravar(documento)
        documentos.append(documento)
    return documentos
