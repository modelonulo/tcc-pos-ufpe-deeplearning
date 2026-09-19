#!/usr/bin/env python3
"""Prepara a revisao visual das tabelas sorteadas para o eval set.

Esta e somente a primeira etapa da revisao:

1. le ``eval_set/amostragem.csv``;
2. encontra os PDFs correspondentes em ``data/corpus``;
3. cria um unico recorte para cada intervalo de paginas distinto;
4. converte cada recorte uma unica vez com a configuracao padrao do Docling;
5. salva cada tabela detectada como um candidato independente;
6. gera imagens das paginas com as regioes dos candidatos numeradas; e
7. cria ``selecao_manual.csv`` para a escolha humana da tabela correta.

O script NAO valida candidatos automaticamente, NAO consolida tabelas e NAO
gera o dataset final. O titulo revisado da amostragem e usado apenas para
ordenar/sugerir candidatos.

Uso, a partir da raiz do projeto::

    python scripts/revisao_cabecalho_e_primeira_linha_evalset.py

Para atualizar artefatos gerados anteriormente, preservando as colunas de
preenchimento manual de ``selecao_manual.csv``::

    python scripts/revisao_cabecalho_e_primeira_linha_evalset.py --sobrescrever
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable


RAIZ_PROJETO = Path(__file__).resolve().parent.parent
AMOSTRAGEM_PADRAO = RAIZ_PROJETO / "eval_set" / "amostragem.csv"
CORPUS_PADRAO = RAIZ_PROJETO / "data" / "corpus"
SAIDA_PADRAO = RAIZ_PROJETO / "eval_set" / "revisao_extracao"

COLUNAS_OBRIGATORIAS = {
    "tabela_id",
    "arquivo",
    "pagina",
    "continua_n_paginas",
    "complexidade",
    "titulo",
}

COLUNAS_SELECAO = [
    "tabela_id",
    "recorte_id",
    "arquivo",
    "paginas",
    "titulo",
    "candidatos_sugeridos",
    "escore_titulo",
    "n_candidatos",
    "candidatos_selecionados",
    "identidade_validada",
    "comentario",
]

COLUNAS_MANUAIS = {
    "candidatos_selecionados",
    "identidade_validada",
    "comentario",
}

COLUNAS_ERROS = [
    "tabela_id",
    "recorte_id",
    "etapa",
    "tipo_erro",
    "mensagem",
]

LIMIAR_SUGESTAO = 0.30
MARGEM_EMPATE = 0.05
ESCALA_IMAGEM = 2.0
CORES = [
    "#D32F2F",
    "#1976D2",
    "#388E3C",
    "#F57C00",
    "#7B1FA2",
    "#00838F",
    "#5D4037",
    "#455A64",
]


def analisar_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--amostragem",
        type=Path,
        default=AMOSTRAGEM_PADRAO,
        help=f"CSV da amostragem (padrao: {AMOSTRAGEM_PADRAO})",
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        default=CORPUS_PADRAO,
        help=f"Pasta com os PDFs (padrao: {CORPUS_PADRAO})",
    )
    parser.add_argument(
        "--saida",
        type=Path,
        default=SAIDA_PADRAO,
        help=f"Pasta de revisao (padrao: {SAIDA_PADRAO})",
    )
    parser.add_argument(
        "--sobrescrever",
        action="store_true",
        help=(
            "Atualiza artefatos existentes. As colunas manuais do CSV de "
            "selecao sao preservadas por tabela_id."
        ),
    )
    return parser.parse_args()


def inteiro_csv(valor: str, campo: str, tabela_id: str) -> int:
    """Converte numeros como '32' e '32.0', rejeitando valores fracionarios."""
    try:
        numero = float(str(valor).strip().replace(",", "."))
    except (TypeError, ValueError) as erro:
        raise ValueError(f"{campo} invalido para {tabela_id}: {valor!r}") from erro

    if not math.isfinite(numero) or not numero.is_integer():
        raise ValueError(f"{campo} deve ser inteiro para {tabela_id}: {valor!r}")

    return int(numero)


def ler_amostragem(caminho: Path) -> list[dict[str, str]]:
    if not caminho.exists():
        raise FileNotFoundError(f"Amostragem nao encontrada: {caminho}")

    with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
        leitor = csv.DictReader(arquivo)
        colunas = set(leitor.fieldnames or [])
        ausentes = sorted(COLUNAS_OBRIGATORIAS - colunas)
        if ausentes:
            raise ValueError(
                "Colunas obrigatorias ausentes em amostragem.csv: "
                + ", ".join(ausentes)
            )
        linhas = [dict(linha) for linha in leitor]

    if not linhas:
        raise ValueError(f"Amostragem vazia: {caminho}")

    ids = [linha["tabela_id"].strip() for linha in linhas]
    vazios = [indice + 2 for indice, tabela_id in enumerate(ids) if not tabela_id]
    if vazios:
        raise ValueError(f"tabela_id vazio nas linhas: {vazios}")

    repetidos = sorted({tabela_id for tabela_id in ids if ids.count(tabela_id) > 1})
    if repetidos:
        raise ValueError("tabela_id repetido: " + ", ".join(repetidos))

    return linhas


def normalizar_busca(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(caractere for caractere in texto if not unicodedata.combining(caractere))
    return re.sub(r"[^A-Z0-9]+", "", texto.upper())


def numero_nr(texto: str) -> int | None:
    correspondencia = re.search(r"\bNR\s*[-_]?\s*0*(\d+)\b", texto, re.IGNORECASE)
    if correspondencia:
        return int(correspondencia.group(1))

    compacto = normalizar_busca(texto)
    correspondencia = re.fullmatch(r"NR0*(\d+)", compacto)
    return int(correspondencia.group(1)) if correspondencia else None


def localizar_pdf(sigla: str, corpus: Path) -> Path:
    pdfs = sorted(corpus.glob("*.pdf"), key=lambda caminho: caminho.name.casefold())
    if not pdfs:
        raise FileNotFoundError(f"Nenhum PDF encontrado em: {corpus}")

    nr_procurada = numero_nr(sigla)
    if nr_procurada is not None:
        candidatos = [pdf for pdf in pdfs if numero_nr(pdf.stem) == nr_procurada]
    else:
        chave = normalizar_busca(sigla)
        candidatos = [pdf for pdf in pdfs if chave and chave in normalizar_busca(pdf.stem)]

    if len(candidatos) == 1:
        return candidatos[0]
    if not candidatos:
        raise FileNotFoundError(f"PDF nao localizado para a sigla {sigla!r}")
    raise ValueError(
        f"Mais de um PDF corresponde a {sigla!r}: "
        + ", ".join(pdf.name for pdf in candidatos)
    )


def slug(texto: str) -> str:
    resultado = re.sub(r"[^A-Za-z0-9_-]+", "_", texto.strip())
    return resultado.strip("_") or "documento"


def recorte_id(sigla: str, inicio: int, fim: int) -> str:
    nr = numero_nr(sigla)
    prefixo = f"NR{nr:02d}" if nr is not None else slug(normalizar_busca(sigla))
    return f"{prefixo}_p{inicio:03d}-{fim:03d}"


def caminho_portatil(caminho: Path) -> str:
    try:
        return str(caminho.relative_to(RAIZ_PROJETO))
    except ValueError:
        return str(caminho)


def escrever_texto_atomico(caminho: Path, conteudo: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(f".{caminho.name}.tmp")
    temporario.write_text(conteudo, encoding="utf-8")
    os.replace(temporario, caminho)


def escrever_json_atomico(caminho: Path, dados: Any) -> None:
    escrever_texto_atomico(
        caminho,
        json.dumps(dados, ensure_ascii=False, indent=2) + "\n",
    )


def escrever_csv_atomico(
    caminho: Path,
    linhas: Iterable[dict[str, Any]],
    colunas: list[str],
) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(f".{caminho.name}.tmp")
    with temporario.open("w", encoding="utf-8-sig", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=colunas, extrasaction="ignore")
        escritor.writeheader()
        escritor.writerows(linhas)
    os.replace(temporario, caminho)


def carregar_campos_manuais(caminho: Path) -> dict[str, dict[str, str]]:
    if not caminho.exists():
        return {}

    with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
        return {
            linha.get("tabela_id", ""): {
                coluna: linha.get(coluna, "") for coluna in COLUNAS_MANUAIS
            }
            for linha in csv.DictReader(arquivo)
            if linha.get("tabela_id")
        }


def normalizar_comparacao(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(caractere for caractere in texto if not unicodedata.combining(caractere))
    texto = texto.casefold()
    return " ".join(re.findall(r"[a-z0-9]+", texto))


def escore_parcial(titulo: str, trechos: Iterable[str]) -> float | None:
    """Compara o titulo com trechos curtos, sem transformar sugestao em validacao."""
    alvo = normalizar_comparacao(titulo)
    if not alvo or alvo == "sem titulo":
        return None

    palavras_alvo = alvo.split()
    melhor = 0.0
    for trecho in trechos:
        candidato = normalizar_comparacao(trecho)
        if not candidato:
            continue

        palavras = candidato.split()
        larguras = {
            max(1, len(palavras_alvo) - 2),
            len(palavras_alvo),
            len(palavras_alvo) + 2,
        }
        janelas = [candidato]
        for largura in larguras:
            if len(palavras) <= largura:
                continue
            janelas.extend(
                " ".join(palavras[inicio : inicio + largura])
                for inicio in range(len(palavras) - largura + 1)
            )

        for janela in janelas:
            melhor = max(melhor, SequenceMatcher(None, alvo, janela).ratio())

    return round(melhor, 4)


def matriz_da_tabela(tabela: Any) -> list[list[str]]:
    matriz: list[list[str]] = []
    for linha in getattr(getattr(tabela, "data", None), "grid", []) or []:
        matriz.append(
            [str(getattr(celula, "text", "") or "").strip() for celula in linha]
        )
    return matriz


def escapar_markdown(valor: str) -> str:
    return valor.replace("\r", " ").replace("\n", " ").replace("|", r"\|").strip()


def markdown_da_matriz(matriz: list[list[str]]) -> str:
    if not matriz:
        return ""
    largura = max((len(linha) for linha in matriz), default=0)
    if largura == 0:
        return ""
    linhas = [
        [escapar_markdown(valor) for valor in linha] + [""] * (largura - len(linha))
        for linha in matriz
    ]
    resultado = [
        "| " + " | ".join(linhas[0]) + " |",
        "| " + " | ".join(["---"] * largura) + " |",
    ]
    resultado.extend("| " + " | ".join(linha) + " |" for linha in linhas[1:])
    return "\n".join(resultado)


def markdown_da_tabela(tabela: Any, documento: Any, matriz: list[list[str]]) -> str:
    try:
        markdown = tabela.export_to_markdown(doc=documento)
    except TypeError:
        markdown = tabela.export_to_markdown(documento)
    except Exception:
        markdown = ""
    return (markdown or markdown_da_matriz(matriz)).strip()


def caixa_top_left(proveniencia: Any, documento: Any) -> dict[str, Any] | None:
    numero_pagina = int(getattr(proveniencia, "page_no", 0) or 0)
    pagina = getattr(documento, "pages", {}).get(numero_pagina)
    tamanho = getattr(pagina, "size", None)
    caixa = getattr(proveniencia, "bbox", None)
    if numero_pagina < 1 or tamanho is None or caixa is None:
        return None

    largura = float(tamanho.width)
    altura = float(tamanho.height)
    if largura <= 0 or altura <= 0:
        return None

    try:
        caixa = caixa.to_top_left_origin(altura)
    except Exception:
        pass

    esquerda = float(caixa.l)
    topo = float(caixa.t)
    direita = float(caixa.r)
    base = float(caixa.b)
    x0, x1 = sorted((esquerda, direita))
    y0, y1 = sorted((topo, base))
    return {
        "pagina_recorte": numero_pagina,
        "bbox_pontos": [x0, y0, x1, y1],
        "bbox_normalizada": [x0 / largura, y0 / altura, x1 / largura, y1 / altura],
        "largura_pagina": largura,
        "altura_pagina": altura,
    }


def textos_associados(tabela: Any, documento: Any, caixas: list[dict[str, Any]]) -> list[str]:
    trechos: list[str] = []

    for referencia in getattr(tabela, "captions", []) or []:
        try:
            item = referencia.resolve(doc=documento)
            texto = str(getattr(item, "text", "") or "").strip()
            if texto:
                trechos.append(texto)
        except Exception:
            continue

    if not caixas:
        return trechos

    primeira = caixas[0]
    pagina_alvo = primeira["pagina_recorte"]
    topo_tabela = primeira["bbox_pontos"][1]
    anteriores: list[tuple[float, str]] = []

    for item in getattr(documento, "texts", []) or []:
        texto = str(getattr(item, "text", "") or "").strip()
        if not texto:
            continue
        for proveniencia in getattr(item, "prov", []) or []:
            caixa = caixa_top_left(proveniencia, documento)
            if not caixa or caixa["pagina_recorte"] != pagina_alvo:
                continue
            base_texto = caixa["bbox_pontos"][3]
            distancia = topo_tabela - base_texto
            if -5 <= distancia <= 180:
                anteriores.append((abs(distancia), texto))

    trechos.extend(texto for _, texto in sorted(anteriores)[:5])
    return list(dict.fromkeys(trechos))


def extrair_candidatos(documento: Any, pagina_inicial: int) -> list[dict[str, Any]]:
    temporarios: list[dict[str, Any]] = []
    for indice_docling, tabela in enumerate(getattr(documento, "tables", []) or [], start=1):
        matriz = matriz_da_tabela(tabela)
        markdown = markdown_da_tabela(tabela, documento, matriz)
        caixas = [
            caixa
            for proveniencia in (getattr(tabela, "prov", []) or [])
            if (caixa := caixa_top_left(proveniencia, documento)) is not None
        ]
        contexto = textos_associados(tabela, documento, caixas)
        contexto.append(markdown[:2000])
        temporarios.append(
            {
                "indice_docling": indice_docling,
                "matriz": matriz,
                "markdown": markdown,
                "n_linhas": len(matriz),
                "n_colunas": max((len(linha) for linha in matriz), default=0),
                "contexto_titulo": contexto,
                "proveniencias": caixas,
            }
        )

    def chave(candidato: dict[str, Any]) -> tuple[float, float, float, int]:
        if not candidato["proveniencias"]:
            return (float("inf"), float("inf"), float("inf"), candidato["indice_docling"])
        caixa = candidato["proveniencias"][0]
        x0, y0, _, _ = caixa["bbox_pontos"]
        return (caixa["pagina_recorte"], y0, x0, candidato["indice_docling"])

    candidatos = sorted(temporarios, key=chave)
    for indice, candidato in enumerate(candidatos, start=1):
        candidato["candidato_id"] = f"C{indice:03d}"
        for caixa in candidato["proveniencias"]:
            caixa["pagina_original"] = pagina_inicial + caixa["pagina_recorte"] - 1
    return candidatos


def criar_recorte(origem: Path, destino: Path, inicio: int, fim: int, PdfReader: Any, PdfWriter: Any) -> None:
    leitor = PdfReader(str(origem))
    if inicio < 1 or fim > len(leitor.pages):
        raise ValueError(
            f"Intervalo {inicio}-{fim} fora do PDF {origem.name}, "
            f"que possui {len(leitor.pages)} paginas"
        )

    escritor = PdfWriter()
    for pagina in range(inicio, fim + 1):
        escritor.add_page(leitor.pages[pagina - 1])

    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_name(f".{destino.name}.tmp")
    with temporario.open("wb") as arquivo:
        escritor.write(arquivo)
    os.replace(temporario, destino)


def gerar_imagens_anotadas(
    pdf_recorte: Path,
    pasta: Path,
    pagina_inicial: int,
    total_paginas: int,
    candidatos: list[dict[str, Any]],
) -> None:
    import pypdfium2 as pdfium
    from PIL import ImageDraw, ImageFont

    por_pagina: dict[int, list[tuple[str, list[float]]]] = defaultdict(list)
    for candidato in candidatos:
        for caixa in candidato["proveniencias"]:
            por_pagina[caixa["pagina_recorte"]].append(
                (candidato["candidato_id"], caixa["bbox_normalizada"])
            )

    documento_pdf = pdfium.PdfDocument(str(pdf_recorte))
    try:
        for indice_pagina in range(total_paginas):
            pagina = documento_pdf[indice_pagina]
            bitmap = None
            try:
                bitmap = pagina.render(scale=ESCALA_IMAGEM)
                imagem = bitmap.to_pil().convert("RGB")
            finally:
                if bitmap is not None:
                    try:
                        bitmap.close()
                    except Exception:
                        pass
                try:
                    pagina.close()
                except Exception:
                    pass

            desenho = ImageDraw.Draw(imagem)
            fonte = ImageFont.load_default()
            itens = sorted(por_pagina.get(indice_pagina + 1, []))
            for candidato_id, caixa in itens:
                x0 = round(caixa[0] * imagem.width)
                y0 = round(caixa[1] * imagem.height)
                x1 = round(caixa[2] * imagem.width)
                y1 = round(caixa[3] * imagem.height)
                cor = CORES[(int(candidato_id[1:]) - 1) % len(CORES)]
                desenho.rectangle((x0, y0, x1, y1), outline=cor, width=5)

                rotulo = candidato_id
                caixa_texto = desenho.textbbox((0, 0), rotulo, font=fonte)
                largura_texto = caixa_texto[2] - caixa_texto[0] + 12
                altura_texto = caixa_texto[3] - caixa_texto[1] + 8
                y_rotulo = max(0, y0 - altura_texto)
                desenho.rectangle(
                    (x0, y_rotulo, x0 + largura_texto, y_rotulo + altura_texto),
                    fill=cor,
                )
                desenho.text((x0 + 6, y_rotulo + 3), rotulo, fill="white", font=fonte)

            pagina_original = pagina_inicial + indice_pagina
            destino = pasta / f"pagina_{pagina_original:03d}_anotada.png"
            imagem.save(destino, format="PNG")
    finally:
        try:
            documento_pdf.close()
        except Exception:
            pass


def escolher_sugestoes(
    titulo: str,
    candidatos: list[dict[str, Any]],
) -> tuple[str, str, dict[str, float | None]]:
    escores = {
        candidato["candidato_id"]: escore_parcial(
            titulo,
            candidato["contexto_titulo"],
        )
        for candidato in candidatos
    }
    validos = {chave: valor for chave, valor in escores.items() if valor is not None}
    if not validos:
        return "", "", escores

    melhor = max(validos.values())
    if melhor < LIMIAR_SUGESTAO:
        return "", f"{melhor:.4f}", escores

    sugeridos = [
        candidato_id
        for candidato_id, valor in validos.items()
        if valor >= melhor - MARGEM_EMPATE
    ]
    return ";".join(sugeridos), f"{melhor:.4f}", escores


def registrar_erro(
    erros: list[dict[str, str]],
    tabela_id: str,
    identificador_recorte: str,
    etapa: str,
    erro: Exception,
) -> None:
    erros.append(
        {
            "tabela_id": tabela_id,
            "recorte_id": identificador_recorte,
            "etapa": etapa,
            "tipo_erro": type(erro).__name__,
            "mensagem": str(erro),
        }
    )


def main() -> None:
    args = analisar_argumentos()
    args.amostragem = args.amostragem.resolve()
    args.corpus = args.corpus.resolve()
    args.saida = args.saida.resolve()

    try:
        from docling.document_converter import DocumentConverter
        from pypdf import PdfReader, PdfWriter
        import pypdfium2  # noqa: F401 - validacao antecipada da dependencia
        from PIL import Image  # noqa: F401 - validacao antecipada da dependencia
    except ImportError as erro:
        sys.exit(
            f"Dependencia ausente: {erro.name}. "
            "Instale as dependencias do projeto antes de executar o script."
        )

    try:
        amostragem = ler_amostragem(args.amostragem)
    except Exception as erro:
        sys.exit(f"Erro na amostragem: {erro}")

    manifesto_path = args.saida / "manifesto_recortes.jsonl"
    selecao_path = args.saida / "selecao_manual.csv"
    erros_path = args.saida / "erros.csv"
    recortes_dir = args.saida / "recortes"

    if manifesto_path.exists() and not args.sobrescrever:
        sys.exit(
            f"A saida ja foi preparada em {args.saida}. "
            "Use --sobrescrever para atualiza-la sem perder as colunas manuais."
        )

    campos_manuais = carregar_campos_manuais(selecao_path)
    args.saida.mkdir(parents=True, exist_ok=True)
    recortes_dir.mkdir(parents=True, exist_ok=True)

    erros: list[dict[str, str]] = []
    linhas_preparadas: list[dict[str, Any]] = []
    grupos: dict[tuple[Path, int, int, str], list[dict[str, Any]]] = defaultdict(list)

    for linha in amostragem:
        tabela_id = linha["tabela_id"].strip()
        try:
            inicio = inteiro_csv(linha["pagina"], "pagina", tabela_id)
            quantidade = inteiro_csv(
                linha["continua_n_paginas"],
                "continua_n_paginas",
                tabela_id,
            )
            if inicio < 1:
                raise ValueError(f"pagina deve ser positiva para {tabela_id}")
            if quantidade < 1:
                raise ValueError(
                    f"continua_n_paginas deve ser positiva para {tabela_id}"
                )
            fim = inicio + quantidade - 1
            pdf = localizar_pdf(linha["arquivo"], args.corpus)
            identificador = recorte_id(linha["arquivo"], inicio, fim)
            preparada = {
                **linha,
                "tabela_id": tabela_id,
                "inicio": inicio,
                "fim": fim,
                "pdf": pdf,
                "recorte_id": identificador,
            }
            linhas_preparadas.append(preparada)
            grupos[(pdf, inicio, fim, identificador)].append(preparada)
        except Exception as erro:
            registrar_erro(erros, tabela_id, "", "pre-validacao", erro)
            linhas_preparadas.append(
                {
                    **linha,
                    "tabela_id": tabela_id,
                    "inicio": "",
                    "fim": "",
                    "pdf": None,
                    "recorte_id": "",
                }
            )

    print(
        f"Amostragem: {len(amostragem)} tabela(s); "
        f"{len(grupos)} recorte(s) valido(s)."
    )

    conversor = DocumentConverter()
    manifesto: list[dict[str, Any]] = []
    resultados: dict[str, dict[str, Any]] = {}

    for numero, ((pdf, inicio, fim, identificador), tabelas) in enumerate(
        sorted(grupos.items(), key=lambda item: item[0][3]),
        start=1,
    ):
        print(
            f"[{numero}/{len(grupos)}] {identificador}: "
            f"{pdf.name}, paginas {inicio}-{fim}"
        )
        pasta_recorte = recortes_dir / identificador
        pasta_candidatos = pasta_recorte / "candidatos"
        pasta_candidatos.mkdir(parents=True, exist_ok=True)
        pdf_recorte = pasta_recorte / "recorte.pdf"
        registro: dict[str, Any] = {
            "recorte_id": identificador,
            "arquivo_pdf": pdf.name,
            "caminho_pdf_original": caminho_portatil(pdf),
            "pagina_inicial": inicio,
            "pagina_final": fim,
            "tabelas_amostragem": [tabela["tabela_id"] for tabela in tabelas],
            "status": "erro",
            "n_candidatos": 0,
            "candidatos": [],
        }

        try:
            criar_recorte(pdf, pdf_recorte, inicio, fim, PdfReader, PdfWriter)
            resultado = conversor.convert(str(pdf_recorte))
            documento = resultado.document
            markdown_completo = documento.export_to_markdown()
            escrever_texto_atomico(
                pasta_recorte / "documento_completo.md",
                markdown_completo,
            )

            candidatos = extrair_candidatos(documento, inicio)
            escores_por_tabela: dict[str, dict[str, float | None]] = {}
            sugestoes_por_tabela: dict[str, dict[str, str]] = {}
            for tabela_amostra in tabelas:
                sugeridos, melhor_escore, escores = escolher_sugestoes(
                    tabela_amostra.get("titulo", ""),
                    candidatos,
                )
                escores_por_tabela[tabela_amostra["tabela_id"]] = escores
                sugestoes_por_tabela[tabela_amostra["tabela_id"]] = {
                    "candidatos_sugeridos": sugeridos,
                    "escore_titulo": melhor_escore,
                }

            candidatos_json = []
            for candidato in candidatos:
                candidato_id = candidato["candidato_id"]
                escrever_texto_atomico(
                    pasta_candidatos / f"{candidato_id}.md",
                    candidato["markdown"] + "\n",
                )
                candidatos_json.append(
                    {
                        "candidato_id": candidato_id,
                        "indice_docling": candidato["indice_docling"],
                        "n_linhas": candidato["n_linhas"],
                        "n_colunas": candidato["n_colunas"],
                        "proveniencias": candidato["proveniencias"],
                        "textos_associados": candidato["contexto_titulo"][:-1],
                        "matriz": candidato["matriz"],
                    }
                )

            escrever_json_atomico(
                pasta_recorte / "candidatos.json",
                {
                    "recorte_id": identificador,
                    "arquivo_pdf": pdf.name,
                    "pagina_inicial": inicio,
                    "pagina_final": fim,
                    "tabelas_amostragem": [
                        {
                            "tabela_id": tabela["tabela_id"],
                            "titulo": tabela.get("titulo", ""),
                            **sugestoes_por_tabela[tabela["tabela_id"]],
                            "escores_por_candidato": escores_por_tabela[
                                tabela["tabela_id"]
                            ],
                        }
                        for tabela in tabelas
                    ],
                    "candidatos": candidatos_json,
                },
            )
            gerar_imagens_anotadas(
                pdf_recorte,
                pasta_recorte,
                inicio,
                fim - inicio + 1,
                candidatos,
            )

            registro.update(
                {
                    "status": "ok",
                    "status_docling": str(getattr(resultado, "status", "")),
                    "n_candidatos": len(candidatos),
                    "candidatos": [
                        {
                            "candidato_id": candidato["candidato_id"],
                            "n_linhas": candidato["n_linhas"],
                            "n_colunas": candidato["n_colunas"],
                            "proveniencias": candidato["proveniencias"],
                        }
                        for candidato in candidatos
                    ],
                }
            )
            resultados[identificador] = {
                "n_candidatos": len(candidatos),
                "sugestoes": sugestoes_por_tabela,
            }
            print(f"  OK: {len(candidatos)} candidato(s) detectado(s).")
        except Exception as erro:
            registro["erro"] = {
                "tipo": type(erro).__name__,
                "mensagem": str(erro),
            }
            for tabela in tabelas:
                registrar_erro(
                    erros,
                    tabela["tabela_id"],
                    identificador,
                    "preparacao-recorte",
                    erro,
                )
            resultados[identificador] = {
                "n_candidatos": 0,
                "sugestoes": {},
            }
            print(f"  ERRO: {type(erro).__name__}: {erro}")

        manifesto.append(registro)

    linhas_selecao: list[dict[str, Any]] = []
    for linha in linhas_preparadas:
        identificador = linha["recorte_id"]
        resultado = resultados.get(
            identificador,
            {"n_candidatos": 0, "sugestoes": {}},
        )
        sugestao = resultado["sugestoes"].get(
            linha["tabela_id"],
            {"candidatos_sugeridos": "", "escore_titulo": ""},
        )
        paginas = (
            f"{linha['inicio']}-{linha['fim']}" if linha["inicio"] != "" else ""
        )
        saida = {
            "tabela_id": linha["tabela_id"],
            "recorte_id": identificador,
            "arquivo": linha.get("arquivo", ""),
            "paginas": paginas,
            "titulo": linha.get("titulo", ""),
            "candidatos_sugeridos": sugestao["candidatos_sugeridos"],
            "escore_titulo": sugestao["escore_titulo"],
            "n_candidatos": resultado["n_candidatos"],
            "candidatos_selecionados": "",
            "identidade_validada": "false",
            "comentario": "",
        }
        if linha["tabela_id"] in campos_manuais:
            saida.update(campos_manuais[linha["tabela_id"]])
        linhas_selecao.append(saida)

    escrever_texto_atomico(
        manifesto_path,
        "".join(
            json.dumps(registro, ensure_ascii=False) + "\n"
            for registro in manifesto
        ),
    )
    escrever_csv_atomico(selecao_path, linhas_selecao, COLUNAS_SELECAO)
    escrever_csv_atomico(erros_path, erros, COLUNAS_ERROS)

    total_candidatos = sum(registro["n_candidatos"] for registro in manifesto)
    recortes_ok = sum(registro["status"] == "ok" for registro in manifesto)
    print("\nPreparacao concluida.")
    print(f"Recortes processados: {recortes_ok}/{len(manifesto)}")
    print(f"Candidatos detectados: {total_candidatos}")
    print(f"Erros registrados: {len(erros)}")
    print(f"Selecao manual: {selecao_path}")
    print(f"Artefatos visuais: {recortes_dir}")


if __name__ == "__main__":
    main()
