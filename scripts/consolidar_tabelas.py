"""Consolida as tabelas extraídas do eval set em um único JSONL.

Cada pasta de entrada contém um .md com a tabela extraída e um
validacao.json com os metadados. O script gera uma linha por pasta em
eval_set/tabelas.jsonl e imprime verificações de consistência ao final.

Rodar:
    python scripts/consolidar_tabelas.py
"""

import argparse
import json
import re
from pathlib import Path


RAIZ_PROJETO = Path(__file__).resolve().parent.parent
ENTRADA_PADRAO = RAIZ_PROJETO / "eval_set/tabelas_extraidas"
SAIDA_PADRAO = RAIZ_PROJETO / "eval_set/tabelas.jsonl"
CAMPOS_VALIDACAO = [
    "tabela_id",
    "arquivo",
    "paginas",
    "titulo_amostragem",
    "contexto_necessario",
    "extracao_validada",
    "comentario",
]

RE_SEPARADOR = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")
RE_PIPE_NAO_ESCAPADO = re.compile(r"(?<!\\)\|")
RE_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)


def extrair_bloco_tabela(texto: str) -> list[str]:
    """Retorna as linhas do primeiro bloco contíguo de tabela Markdown."""
    bloco = []
    for linha in texto.splitlines():
        if linha.lstrip().startswith("|"):
            bloco.append(linha.strip())
        elif bloco:
            break
    return bloco


def dividir_celulas(linha: str) -> list[str]:
    """Divide uma linha de tabela em células, respeitando `\\|`."""
    conteudo = linha.strip()
    if conteudo.startswith("|"):
        conteudo = conteudo[1:]
    if conteudo.endswith("|") and not conteudo.endswith("\\|"):
        conteudo = conteudo[:-1]
    return [c.strip().replace("\\|", "|") for c in RE_PIPE_NAO_ESCAPADO.split(conteudo)]


def normalizar_espacos(texto: str) -> str:
    return " ".join(RE_BR.sub(" ", texto).split())


def analisar_tabela(bloco: list[str]) -> dict:
    if not bloco:
        return {
            "cabecalhos_coluna": [],
            "valores_da_tabela": [],
            "n_linhas": 0,
            "n_colunas": 0,
        }

    cabecalhos = [normalizar_espacos(c) for c in dividir_celulas(bloco[0])]
    corpo = [linha for linha in bloco[1:] if not RE_SEPARADOR.match(linha)]
    linhas_corpo = [dividir_celulas(linha) for linha in corpo]

    valores = []
    vistos = set()
    for celulas in linhas_corpo:
        for celula in celulas:
            valor = normalizar_espacos(celula)
            if valor and valor not in vistos:
                vistos.add(valor)
                valores.append(valor)

    return {
        "cabecalhos_coluna": cabecalhos,
        "valores_da_tabela": valores,
        "n_linhas": len(linhas_corpo),
        "n_colunas": max((len(c) for c in linhas_corpo), default=0),
    }


def processar_pasta(pasta: Path) -> dict:
    arquivos_md = sorted(pasta.glob("*.md"))
    if len(arquivos_md) != 1:
        raise ValueError(f"esperava 1 arquivo .md, encontrei {len(arquivos_md)}")
    caminho_json = pasta / "validacao.json"
    if not caminho_json.exists():
        raise FileNotFoundError("validacao.json ausente")

    validacao = json.loads(caminho_json.read_text(encoding="utf-8"))
    faltando = [campo for campo in CAMPOS_VALIDACAO if campo not in validacao]
    if faltando:
        raise KeyError(f"campos ausentes no validacao.json: {faltando}")

    bloco = extrair_bloco_tabela(arquivos_md[0].read_text(encoding="utf-8"))

    registro = {campo: validacao[campo] for campo in CAMPOS_VALIDACAO}
    registro["representacao_referencia"] = "\n".join(bloco)
    registro.update(analisar_tabela(bloco))
    return registro


def chave_ordenacao(pasta: Path):
    """Ordena T2 antes de T10."""
    numeros = re.findall(r"\d+", pasta.name)
    return (int(numeros[0]) if numeros else float("inf"), pasta.name)


def imprimir_lista(titulo: str, ids: list[str]) -> None:
    print(f"{titulo} ({len(ids)}): {', '.join(ids) if ids else '-'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--entrada", type=Path, default=ENTRADA_PADRAO)
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    args = parser.parse_args()

    if not args.entrada.is_dir():
        raise FileNotFoundError(f"Não encontrei a pasta de entrada: {args.entrada}")

    pastas = sorted((p for p in args.entrada.iterdir() if p.is_dir()), key=chave_ordenacao)
    registros = []
    falhas = []
    for pasta in pastas:
        try:
            registros.append(processar_pasta(pasta))
        except Exception as erro:  # noqa: BLE001 — registrar e seguir para a próxima pasta
            falhas.append((pasta.name, f"{type(erro).__name__}: {erro}"))

    args.saida.parent.mkdir(parents=True, exist_ok=True)
    with args.saida.open("w", encoding="utf-8") as saida:
        for registro in registros:
            saida.write(json.dumps(registro, ensure_ascii=False) + "\n")

    nao_validadas = [r["tabela_id"] for r in registros if r["extracao_validada"] is False]
    sem_titulo = [
        r["tabela_id"]
        for r in registros
        if not ((r["contexto_necessario"] or {}).get("titulo_tabela") or "").strip()
    ]
    sem_linhas = [r["tabela_id"] for r in registros if r["n_linhas"] == 0]

    print(f"Saída: {args.saida}")
    print(f"Tabelas processadas: {len(registros)} de {len(pastas)} pastas")
    imprimir_lista("extracao_validada = false", nao_validadas)
    imprimir_lista("titulo_tabela nulo ou vazio", sem_titulo)
    imprimir_lista("n_linhas = 0", sem_linhas)
    if falhas:
        print(f"Pastas com falha ({len(falhas)}):")
        for nome, mensagem in falhas:
            print(f"  {nome}: {mensagem}")


if __name__ == "__main__":
    main()
