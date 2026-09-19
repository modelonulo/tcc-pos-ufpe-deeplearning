"""Cria uma amostra estratificada das tabelas revisadas por complexidade.

Rodar:
    python scripts/aleatorizar_tabelas_para_creiar_eval_set.py
"""

import argparse
import csv
import random
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook


RAIZ_PROJETO = Path(__file__).resolve().parent.parent
ENTRADA_PADRAO = RAIZ_PROJETO / "data/corpus/inventario_tabelas_revisao.xlsx"
SAIDA_PADRAO = RAIZ_PROJETO / "eval_set/amostragem.csv"
ABA = "inventario"
COLUNAS = [
    "tabela_id",
    "arquivo",
    "pagina",
    "continua_n_paginas",
    "complexidade",
    "titulo",
]
N_POR_ESTRATO = 12
SEMENTE = 42


def ler_tabelas(caminho: Path) -> list[dict]:
    """Lê somente linhas cuja complexidade esteja preenchida."""
    if not caminho.exists():
        raise FileNotFoundError(f"Não encontrei a planilha: {caminho}")

    workbook = load_workbook(caminho, read_only=True, data_only=True)
    if ABA not in workbook.sheetnames:
        raise ValueError(f"A aba '{ABA}' não existe em {caminho}")

    linhas = workbook[ABA].iter_rows(values_only=True)
    cabecalho = next(linhas, None)
    if not cabecalho:
        raise ValueError(f"A aba '{ABA}' está vazia")

    indices = {nome: i for i, nome in enumerate(cabecalho)}
    ausentes = [nome for nome in COLUNAS if nome not in indices]
    if ausentes:
        raise ValueError(f"Colunas ausentes na aba '{ABA}': {', '.join(ausentes)}")

    tabelas = []
    for linha in linhas:
        complexidade = linha[indices["complexidade"]]
        if complexidade is None or not str(complexidade).strip():
            continue

        tabela = {nome: linha[indices[nome]] for nome in COLUNAS}
        tabela["complexidade"] = str(complexidade).strip().lower()
        tabelas.append(tabela)

    workbook.close()
    return tabelas


def sortear(tabelas: list[dict], quantidade: int, semente: int) -> list[dict]:
    por_estrato: dict[str, list[dict]] = {}
    for tabela in tabelas:
        por_estrato.setdefault(tabela["complexidade"], []).append(tabela)

    gerador = random.Random(semente)
    amostra = []
    for complexidade in sorted(por_estrato):
        grupo = por_estrato[complexidade]
        amostra.extend(gerador.sample(grupo, min(quantidade, len(grupo))))

    return sorted(amostra, key=lambda item: (item["complexidade"], str(item["tabela_id"])))


def salvar_csv(tabelas: list[dict], caminho: Path) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8-sig", newline="") as arquivo:
        writer = csv.DictWriter(arquivo, fieldnames=COLUNAS)
        writer.writeheader()
        writer.writerows(tabelas)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entrada", type=Path, default=ENTRADA_PADRAO)
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    parser.add_argument("--por-estrato", type=int, default=N_POR_ESTRATO)
    parser.add_argument("--semente", type=int, default=SEMENTE)
    args = parser.parse_args()

    tabelas = ler_tabelas(args.entrada)
    distribuicao = Counter(tabela["complexidade"] for tabela in tabelas)

    print("=" * 50)
    print("DISTRIBUIÇÃO DA ABA INVENTARIO")
    print("=" * 50)
    for estrato, total in sorted(distribuicao.items()):
        print(f"{estrato}: {total}")
        if total < args.por_estrato:
            print(
                f"[ALERTA] '{estrato}': {total} tabelas "
                f"(pedido: {args.por_estrato}). Usando todas."
            )
    print(f"\nTotal com complexidade preenchida: {len(tabelas)}")

    amostra = sortear(tabelas, args.por_estrato, args.semente)
    salvar_csv(amostra, args.saida)

    print("\n" + "=" * 50)
    print(f"AMOSTRA SORTEADA (semente={args.semente})")
    print("=" * 50)
    for tabela in amostra:
        print(
            f"{tabela['complexidade']:<10} | {tabela['tabela_id']} | "
            f"{tabela['arquivo']} | página {tabela['pagina']}"
        )
    print(f"\nTotal sorteado: {len(amostra)}")
    print(f"Salvo em: {args.saida}")


if __name__ == "__main__":
    main()
