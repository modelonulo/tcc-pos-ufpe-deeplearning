"""Consulta um índice e devolve os k chunks mais similares a uma pergunta.

As perguntas são lidas de eval_set/perguntas.jsonl e de
eval_set/perguntas_nao_respondiveis.jsonl, pelo pergunta_id.

Rodar:
    python scripts/recuperar.py t0 T2-Q1
    python scripts/recuperar.py t3 NR001 T11-Q1 --k 5
    python scripts/recuperar.py t2 T2-Q1 --json > saida.json
"""

import argparse
import json
import sys
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ_PROJETO))

from src import indexacao  # noqa: E402

ARQUIVOS_PERGUNTAS = [
    RAIZ_PROJETO / "eval_set/perguntas.jsonl",
    RAIZ_PROJETO / "eval_set/perguntas_nao_respondiveis.jsonl",
]
K_PADRAO = 5


def carregar_perguntas() -> dict[str, dict]:
    perguntas = {}
    for caminho in ARQUIVOS_PERGUNTAS:
        with caminho.open(encoding="utf-8") as f:
            for linha in f:
                if linha.strip():
                    p = json.loads(linha)
                    perguntas[p["pergunta_id"]] = p
    return perguntas


def recuperar(tratamento: str, pergunta_ids: list[str], k: int = K_PADRAO, modelo=None) -> list[dict]:
    perguntas = carregar_perguntas()
    faltando = [pid for pid in pergunta_ids if pid not in perguntas]
    if faltando:
        raise KeyError(f"pergunta_id não encontrado: {', '.join(faltando)}")

    vetores, chunks, _ = indexacao.carregar_indice(tratamento)
    modelo = modelo or indexacao.carregar_modelo()
    consultas = indexacao.embutir_consultas(modelo, [perguntas[pid]["pergunta"] for pid in pergunta_ids])

    resultados = []
    for pid, consulta in zip(pergunta_ids, consultas):
        recuperados = []
        for posicao, (i, score) in enumerate(indexacao.buscar(vetores, consulta, k), start=1):
            c = chunks[i]
            recuperados.append(
                {
                    "posicao": posicao,
                    "score": round(score, 4),
                    "chunk_id": c["chunk_id"],
                    "documento": c["documento"],
                    "paginas": c["paginas"],
                    "n_tokens": c["n_tokens"],
                    "texto": c["texto"],
                }
            )
        resultados.append(
            {
                "tratamento": tratamento.upper(),
                "pergunta_id": pid,
                "pergunta": perguntas[pid]["pergunta"],
                "k": k,
                "chunks": recuperados,
            }
        )
    return resultados


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tratamento", choices=["t0", "t1", "t2", "t3"], type=str.lower)
    parser.add_argument("pergunta_id", nargs="+")
    parser.add_argument("--k", type=int, default=K_PADRAO)
    parser.add_argument("--json", action="store_true", help="imprime o resultado completo em JSON")
    parser.add_argument("--chars", type=int, default=400, help="caracteres de texto exibidos por chunk")
    args = parser.parse_args()

    try:
        resultados = recuperar(args.tratamento, args.pergunta_id, args.k)
    except (KeyError, FileNotFoundError) as erro:
        sys.exit(str(erro))

    if args.json:
        print(json.dumps(resultados, ensure_ascii=False, indent=2))
        return
    for r in resultados:
        print(f"\n[{r['tratamento']}] {r['pergunta_id']}: {r['pergunta']}")
        for c in r["chunks"]:
            paginas = ",".join(map(str, c["paginas"]))
            print(f"\n  {c['posicao']}. score={c['score']:.4f}  {c['chunk_id']}  {c['documento']} p.{paginas}  ({c['n_tokens']} tokens)")
            trecho = c["texto"] if len(c["texto"]) <= args.chars else c["texto"][: args.chars] + " [...]"
            print("     " + trecho.replace("\n", "\n     "))


if __name__ == "__main__":
    main()
