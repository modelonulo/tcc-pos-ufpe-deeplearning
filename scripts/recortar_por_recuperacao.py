"""Recorta a classificação das respondíveis condicionando à recuperação da tabela-alvo.

Lê results/classificacao.jsonl e gera, por tratamento:

1. execuções com a tabela-alvo recuperada (tabela_correta_recuperada = true);
2. subconjunto pareado: perguntas com a tabela-alvo recuperada nos quatro
   tratamentos ao mesmo tempo.

Para cada recorte: n, distribuição da evidência, da resposta e dos subtipos de
erro. A evidência inclui "ausente": a tabela pode ter sido recuperada só em
parte, sem a linha-alvo.

Saídas em results/metrics/:
    recorte_recuperacao.csv   uma linha por recorte x tratamento
    recorte_recuperacao.json  o mesmo, com a lista de perguntas do pareado

Rodar:
    python scripts/recortar_por_recuperacao.py
"""

import csv
import json
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
CLASSIFICACAO = RAIZ_PROJETO / "results/classificacao.jsonl"
SAIDA_DIR = RAIZ_PROJETO / "results/metrics"
TRATAMENTOS = ["T0", "T1", "T2", "T3"]
EVIDENCIAS = ["suficiente", "estruturalmente_insuficiente", "ausente"]
RESPOSTAS = ["correta", "abstencao", "incorreta"]
SUBTIPOS = ["associacao_intra_tabela", "outro_valor_do_contexto", "nao_sustentado", "outro"]


def distribuicao(execucoes: list[dict]) -> dict:
    linha = {"n": len(execucoes)}
    linha |= {f"evidencia_{e}": sum(x["evidencia"] == e for x in execucoes) for e in EVIDENCIAS}
    linha |= {f"resposta_{r}": sum(x["resposta"] == r for x in execucoes) for r in RESPOSTAS}
    linha |= {f"incorreta_{s}": sum(x["subtipo_incorreta"] == s for x in execucoes) for s in SUBTIPOS}
    return linha


def main() -> None:
    with CLASSIFICACAO.open(encoding="utf-8") as f:
        respondiveis = [x for x in map(json.loads, f) if x["conjunto"] == "respondivel"]

    recuperada = {(x["pergunta_id"], x["tratamento"]) for x in respondiveis if x["tabela_correta_recuperada"]}
    perguntas = sorted({x["pergunta_id"] for x in respondiveis})
    pareadas = [p for p in perguntas if all((p, t) in recuperada for t in TRATAMENTOS)]

    recortes = {
        "tabela_recuperada": lambda x: (x["pergunta_id"], x["tratamento"]) in recuperada,
        "pareado_4_tratamentos": lambda x: x["pergunta_id"] in pareadas,
    }
    linhas = []
    for nome, filtro in recortes.items():
        for t in TRATAMENTOS:
            execucoes = [x for x in respondiveis if x["tratamento"] == t and filtro(x)]
            linhas.append({"recorte": nome, "tratamento": t, **distribuicao(execucoes)})

    SAIDA_DIR.mkdir(parents=True, exist_ok=True)
    with (SAIDA_DIR / "recorte_recuperacao.csv").open("w", encoding="utf-8", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=list(linhas[0]))
        escritor.writeheader()
        escritor.writerows(linhas)
    (SAIDA_DIR / "recorte_recuperacao.json").write_text(
        json.dumps(
            {"perguntas_respondiveis": len(perguntas), "perguntas_pareadas": pareadas, "recortes": linhas},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    for nome in recortes:
        print(f"\n{nome}")
        print(f"{'':34}" + "".join(f"{t:>6}" for t in TRATAMENTOS))
        do_recorte = [l for l in linhas if l["recorte"] == nome]
        for campo in [k for k in do_recorte[0] if k not in ("recorte", "tratamento")]:
            print(f"{campo:34}" + "".join(f"{l[campo]:>6}" for l in do_recorte))
    print(f"\nPerguntas pareadas ({len(pareadas)} de {len(perguntas)}): {', '.join(pareadas)}")
    print(f"Gravado em {SAIDA_DIR.relative_to(RAIZ_PROJETO)}/recorte_recuperacao.{{csv,json}}")


if __name__ == "__main__":
    main()
