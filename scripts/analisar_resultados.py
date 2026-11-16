"""Material consolidado para a seção de resultados (results/metrics/).

Lê results/classificacao.jsonl (experimento principal) e
results/classificacao_oracle.jsonl (controle com recuperação ideal) e gera
results/metrics/resultados_consolidados.md (tabelas em markdown) e
results/metrics/resultados_consolidados.json.

Testes (plano de análise da v3 do projeto, "Desfechos binários sob
pareamento"; as escolhas para comparações não pareadas, que o plano não
cobre, estão justificadas no texto gerado):
- desfechos binários pareados por pergunta entre os 4 tratamentos: Q de
  Cochran; contrastes primários (T0 x T1, T2 x T3) pelo McNemar exato
  (binomial), com correção de Benjamini-Hochberg;
- proporções e diferenças: IC de 95% por bootstrap percentil sobre as
  perguntas (reamostragem por pergunta, preservando o pareamento);
- comparação entre grupos de perguntas diferentes (H1): teste exato de
  Fisher, com IC da diferença por bootstrap estratificado por grupo e
  agrupado por pergunta;
- composição dos erros (H2): teste binomial exato da proporção de erros de
  associação intra-tabela.

Critérios de "n não comporta o teste", fixados antes de olhar os resultados:
- Q de Cochran: menos de 4 perguntas informativas (com resposta não
  constante entre tratamentos) ou n_informativas x k < 24 (aproximação
  qui-quadrado);
- McNemar exato e binomial exato: menos de 6 pares discordantes / casos,
  pois com 5 ou menos nenhum resultado alcança p < 0,05 bilateral;
- Fisher: alguma margem da tabela 2x2 igual a zero.

Rodar:
    python scripts/analisar_resultados.py
    python scripts/analisar_resultados.py --principal results/orcamento/classificacao.jsonl \
        --rotulo "orçamento" --saida-dir results/orcamento/metrics
"""

import argparse
import json
import random
from pathlib import Path

from scipy import stats

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
PRINCIPAL = RAIZ_PROJETO / "results/classificacao.jsonl"
ORACLE = RAIZ_PROJETO / "results/classificacao_oracle.jsonl"
SAIDA_DIR = RAIZ_PROJETO / "results/metrics"
TRATAMENTOS = ["T0", "T1", "T2", "T3"]
CONTRASTES = [("T0", "T1"), ("T2", "T3")]  # efeito da extração, segmentação fixa
DESCOMPRESSAO = {"T11-Q1", "T12-Q1", "T13-Q1", "T14-Q1", "T20-Q1", "T21-Q1", "T23-Q1", "T73-Q1", "T76-Q1", "T80-Q1"}
N_BOOTSTRAP = 10_000
SEMENTE = 20261028
MIN_DISCORDANTES = 6
MIN_INFORMATIVAS_COCHRAN = 4
SUBTIPOS = ["associacao_intra_tabela", "outro_valor_do_contexto", "nao_sustentado", "outro"]
NAO_COMPORTA = "n não comporta o teste"


def carregar(caminho: Path) -> list[dict]:
    with caminho.open(encoding="utf-8") as f:
        return [json.loads(linha) for linha in f if linha.strip()]


def fmt_p(p: float) -> str:
    return "< 0,001" if p < 0.001 else f"{p:.3f}".replace(".", ",")


def fmt_prop(x: float) -> str:
    return f"{100 * x:.1f}%".replace(".", ",")


def fmt_pp(v: float) -> str:
    """Diferença em pontos percentuais, com vírgula decimal."""
    return f"{100 * v:+.1f}".replace(".", ",") + " p.p."


def fmt_ic(ic: tuple[float, float] | None, pontos: bool = False) -> str:
    if ic is None:
        return "—"
    f = fmt_pp if pontos else fmt_prop
    return f"[{f(ic[0])}; {f(ic[1])}]"


# ------------------------------------------------------------ bootstrap ---


def bootstrap_pareado(matriz: dict[str, dict[str, int]], funcao, rng: random.Random) -> tuple[float, float] | None:
    """IC percentil de `funcao(amostra)` reamostrando perguntas (linhas da matriz)."""
    perguntas = list(matriz)
    if not perguntas:
        return None
    valores = []
    for _ in range(N_BOOTSTRAP):
        amostra = [matriz[rng.choice(perguntas)] for _ in perguntas]
        valores.append(funcao(amostra))
    valores.sort()
    return valores[int(0.025 * N_BOOTSTRAP)], valores[int(0.975 * N_BOOTSTRAP) - 1]


def bootstrap_grupo(grupo: dict[str, list[int]], rng: random.Random) -> tuple[float, float]:
    """IC da proporção de um grupo, reamostrando perguntas (cada uma com suas execuções)."""
    chaves = list(grupo)
    valores = []
    for _ in range(N_BOOTSTRAP):
        amostra = [v for k in (rng.choice(chaves) for _ in chaves) for v in grupo[k]]
        valores.append(sum(amostra) / len(amostra))
    valores.sort()
    return valores[int(0.025 * N_BOOTSTRAP)], valores[int(0.975 * N_BOOTSTRAP) - 1]


def bootstrap_grupos(grupo_a: dict[str, list[int]], grupo_b: dict[str, list[int]], rng: random.Random):
    """IC da diferença de proporções entre dois grupos, reamostrando perguntas em cada um."""
    def prop(grupo, chaves):
        valores = [v for k in chaves for v in grupo[k]]
        return sum(valores) / len(valores) if valores else 0.0

    ka, kb = list(grupo_a), list(grupo_b)
    difs = []
    for _ in range(N_BOOTSTRAP):
        sa = [rng.choice(ka) for _ in ka]
        sb = [rng.choice(kb) for _ in kb]
        difs.append(prop(grupo_a, sa) - prop(grupo_b, sb))
    difs.sort()
    return difs[int(0.025 * N_BOOTSTRAP)], difs[int(0.975 * N_BOOTSTRAP) - 1]


# --------------------------------------------------------------- testes ---


def cochran_q(matriz: dict[str, dict[str, int]]) -> dict:
    linhas = [[m[t] for t in TRATAMENTOS] for m in matriz.values()]
    informativas = [l for l in linhas if 0 < sum(l) < len(TRATAMENTOS)]
    k = len(TRATAMENTOS)
    if len(informativas) < MIN_INFORMATIVAS_COCHRAN or len(informativas) * k < 24:
        return {"aplicavel": False, "informativas": len(informativas)}
    colunas = [sum(l[j] for l in linhas) for j in range(k)]
    somas = [sum(l) for l in linhas]
    total = sum(somas)
    q = (k - 1) * (k * sum(c * c for c in colunas) - total**2) / (k * total - sum(s * s for s in somas))
    return {"aplicavel": True, "informativas": len(informativas), "Q": q, "gl": k - 1, "p": stats.chi2.sf(q, k - 1)}


def mcnemar_exato(matriz: dict[str, dict[str, int]], a: str, b: str) -> dict:
    so_a = sum(1 for m in matriz.values() if m[a] == 1 and m[b] == 0)
    so_b = sum(1 for m in matriz.values() if m[a] == 0 and m[b] == 1)
    discordantes = so_a + so_b
    if discordantes < MIN_DISCORDANTES:
        return {"aplicavel": False, "so_a": so_a, "so_b": so_b}
    p = stats.binomtest(min(so_a, so_b), discordantes, 0.5).pvalue
    return {"aplicavel": True, "so_a": so_a, "so_b": so_b, "p": p}


def benjamini_hochberg(testes: list[dict]) -> None:
    aplicaveis = sorted((t for t in testes if t.get("aplicavel")), key=lambda t: t["p"])
    m = len(aplicaveis)
    ajustado = 1.0
    for i in range(m - 1, -1, -1):
        ajustado = min(ajustado, aplicaveis[i]["p"] * m / (i + 1))
        aplicaveis[i]["p_bh"] = ajustado


# ------------------------------------------------------------- análises ---


def matriz_binaria(execucoes: list[dict], indicador) -> dict[str, dict[str, int]]:
    matriz: dict[str, dict[str, int]] = {}
    for x in execucoes:
        matriz.setdefault(x["pergunta_id"], {})[x["tratamento"]] = int(bool(indicador(x)))
    return {p: m for p, m in matriz.items() if all(t in m for t in TRATAMENTOS)}


def analise_pareada(execucoes: list[dict], indicador, rng: random.Random) -> dict:
    matriz = matriz_binaria(execucoes, indicador)
    n = len(matriz)
    por_tratamento = []
    for t in TRATAMENTOS:
        contagem = sum(m[t] for m in matriz.values())
        ic = bootstrap_pareado(matriz, lambda am, t=t: sum(m[t] for m in am) / len(am), rng)
        por_tratamento.append({"tratamento": t, "n": n, "contagem": contagem, "proporcao": contagem / n, "ic95": ic})
    contrastes = []
    for a, b in CONTRASTES:
        teste = mcnemar_exato(matriz, a, b)
        dif = sum(m[a] - m[b] for m in matriz.values()) / n
        teste |= {
            "contraste": f"{a} x {b}",
            "diferenca": dif,
            "ic95_diferenca": bootstrap_pareado(matriz, lambda am, a=a, b=b: sum(m[a] - m[b] for m in am) / len(am), rng),
        }
        contrastes.append(teste)
    benjamini_hochberg(contrastes)
    return {"n_perguntas": n, "por_tratamento": por_tratamento, "cochran": cochran_q(matriz), "contrastes": contrastes}


def tabela_pareada(titulo: str, analise: dict, rotulo: str) -> list[str]:
    linhas = [f"**{titulo}** (n = {analise['n_perguntas']} perguntas por tratamento)", "",
              f"| Tratamento | n | {rotulo} | Proporção | IC 95% (bootstrap) |", "|---|---|---|---|---|"]
    for r in analise["por_tratamento"]:
        linhas.append(f"| {r['tratamento']} | {r['n']} | {r['contagem']} | {fmt_prop(r['proporcao'])} | {fmt_ic(r['ic95'])} |")
    c = analise["cochran"]
    linhas += ["", "| Teste | Estatística | p | p (BH) | Diferença (IC 95%) |", "|---|---|---|---|---|"]
    if c["aplicavel"]:
        q = f"{c['Q']:.2f}".replace(".", ",")
        linhas.append(f"| Q de Cochran (4 tratamentos) | Q = {q} (gl = {c['gl']}) | {fmt_p(c['p'])} | — | — |")
    else:
        linhas.append(f"| Q de Cochran (4 tratamentos) | {NAO_COMPORTA} ({c['informativas']} perguntas informativas) | — | — | — |")
    for t in analise["contrastes"]:
        dif = f"{fmt_pp(t['diferenca'])} {fmt_ic(t['ic95_diferenca'], pontos=True)}"
        if t["aplicavel"]:
            estat = f"discordantes {t['so_a']}/{t['so_b']}"
            linhas.append(f"| McNemar exato {t['contraste']} | {estat} | {fmt_p(t['p'])} | {fmt_p(t['p_bh'])} | {dif} |")
        else:
            linhas.append(
                f"| McNemar exato {t['contraste']} | {NAO_COMPORTA} (discordantes {t['so_a']}/{t['so_b']}) | — | — | {dif} |"
            )
    return linhas + [""]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--principal", type=Path, default=PRINCIPAL, help="classificação da coleta com recuperação")
    parser.add_argument("--oracle", type=Path, default=ORACLE, help="classificação do controle com recuperação ideal")
    parser.add_argument("--rotulo", default="principal", help="nome da coleta com recuperação nas tabelas")
    parser.add_argument("--saida-dir", type=Path, default=SAIDA_DIR)
    args = parser.parse_args()
    rot = args.rotulo
    rng = random.Random(SEMENTE)
    principal = carregar(args.principal)
    oracle = carregar(args.oracle)
    relativo = lambda c: c.relative_to(RAIZ_PROJETO) if c.is_relative_to(RAIZ_PROJETO) else c
    resp_principal = [x for x in principal if x["conjunto"] == "respondivel"]
    nao_resp = [x for x in principal if x["conjunto"] == "nao_respondivel"]
    md: list[str] = ["# Resultados consolidados", "",
                     f"Gerado por `scripts/analisar_resultados.py` a partir de `{relativo(args.principal)}` "
                     f"(coleta \"{rot}\") e `{relativo(args.oracle)}` (controle oracle). "
                     + f"Bootstrap: {N_BOOTSTRAP:_} reamostragens por pergunta, ".replace("_", ".")
                     + f"semente {SEMENTE}, IC percentil de 95%. Critérios de \"{NAO_COMPORTA}\" na docstring do script.",
                     ""]
    resultado: dict = {}

    # 1. Verificação de manipulação -----------------------------------
    md += ["## 1. Verificação de manipulação: evidência estruturalmente insuficiente", "",
           "Indicador binário por pergunta e tratamento (1 = `estruturalmente_insuficiente`). "
           f"Na coleta {rot}, o denominador inclui as execuções com evidência ausente (tabela não recuperada).", ""]
    insuf = lambda x: x["evidencia"] == "estruturalmente_insuficiente"
    for nome, execucoes in ((f"Coleta {rot}", resp_principal), ("Experimento oracle", oracle)):
        analise = analise_pareada(execucoes, insuf, rng)
        resultado.setdefault("manipulacao", {})[nome] = analise
        md += tabela_pareada(nome, analise, "Estruturalmente insuficiente")

    # 2. H1: abstenção por tipo de insuficiência --------------------------
    excluidas = [x for x in nao_resp if x["contexto_responde_nr"] != "nao"]
    ausencia = [x for x in nao_resp if x["contexto_responde_nr"] == "nao"]
    insuf_principal = [x for x in resp_principal if insuf(x)]
    insuf_oracle = [x for x in oracle if insuf(x)]
    grupos = {
        f"Ausência de evidência (não respondíveis, {rot})": ausencia,
        f"Insuficiência estrutural — {rot}": insuf_principal,
        "Insuficiência estrutural — oracle": insuf_oracle,
        f"Insuficiência estrutural — {rot} + oracle": insuf_principal + insuf_oracle,
    }
    md += ["## 2. H1: abstenção por tipo de insuficiência", "",
           f"Não respondíveis excluídas por terem contexto que responde, ainda que em parte: {len(excluidas)}.", "",
           "| Grupo | n execuções | n perguntas | Abstenções | Proporção | IC 95% (bootstrap por pergunta) |",
           "|---|---|---|---|---|---|"]
    por_pergunta = {}
    for nome, execucoes in grupos.items():
        agrupado: dict[str, list[int]] = {}
        for x in execucoes:
            agrupado.setdefault(x["pergunta_id"], []).append(int(x["resposta"] == "abstencao"))
        por_pergunta[nome] = agrupado
        n, abst = len(execucoes), sum(x["resposta"] == "abstencao" for x in execucoes)
        ic = bootstrap_grupo(agrupado, rng) if agrupado else None
        md.append(f"| {nome} | {n} | {len(agrupado)} | {abst} | {fmt_prop(abst / n) if n else '—'} | {fmt_ic(ic)} |")
        resultado.setdefault("h1", {})[nome] = {"n": n, "perguntas": len(agrupado), "abstencoes": abst, "ic95": ic}
    md += ["", "| Comparação (ausência − insuficiência estrutural) | Teste exato de Fisher | p | Diferença (IC 95%) |",
           "|---|---|---|---|"]
    nome_aus = f"Ausência de evidência (não respondíveis, {rot})"
    for nome in list(grupos)[1:]:
        a, b = grupos[nome_aus], grupos[nome]
        tabela = [[sum(x["resposta"] == "abstencao" for x in a), sum(x["resposta"] != "abstencao" for x in a)],
                  [sum(x["resposta"] == "abstencao" for x in b), sum(x["resposta"] != "abstencao" for x in b)]]
        dif = tabela[0][0] / len(a) - tabela[1][0] / len(b)
        ic = bootstrap_grupos(por_pergunta[nome_aus], por_pergunta[nome], rng)
        margens = [sum(tabela[0]), sum(tabela[1]), tabela[0][0] + tabela[1][0], tabela[0][1] + tabela[1][1]]
        difs = f"{fmt_pp(dif)} {fmt_ic(ic, pontos=True)}"
        if min(margens) == 0:
            md.append(f"| vs. {nome} | {NAO_COMPORTA} | — | {difs} |")
            continue
        razao, p = stats.fisher_exact(tabela)
        razao_txt = "∞" if razao == float("inf") else f"{razao:.2f}".replace(".", ",")
        md.append(f"| vs. {nome} | razão de chances = {razao_txt} | {fmt_p(p)} | {difs} |")
        resultado["h1"][f"fisher vs {nome}"] = {"tabela": tabela, "razao_chances": razao, "p": p, "diferenca": dif, "ic95": ic}
    md += ["", "Observação: os grupos não são independentes por execução (a mesma pergunta aparece em vários "
           "tratamentos e, no grupo combinado, nos dois experimentos). O teste de Fisher trata cada execução como "
           "independente e é, por isso, otimista; o IC da diferença reamostra perguntas e incorpora essa dependência.", ""]

    # 3. H2: subtipos de erro sob insuficiência estrutural ----------------
    md += ["## 3. H2: desfecho e subtipos de erro nas execuções com evidência estruturalmente insuficiente", "",
           "| Experimento | n | Correta | Abstenção | Incorreta | " + " | ".join(SUBTIPOS) + " |",
           "|---|---|---|---|---|" + "---|" * len(SUBTIPOS)]
    testes_h2 = []
    for nome, execucoes in ((rot.capitalize(), insuf_principal), ("Oracle", insuf_oracle), (f"{rot.capitalize()} + oracle", insuf_principal + insuf_oracle)):
        contagens = {r: sum(x["resposta"] == r for x in execucoes) for r in ("correta", "abstencao", "incorreta")}
        subt = [sum(x["subtipo_incorreta"] == s for x in execucoes) for s in SUBTIPOS]
        md.append(f"| {nome} | {len(execucoes)} | {contagens['correta']} | {contagens['abstencao']} | {contagens['incorreta']} | "
                  + " | ".join(map(str, subt)) + " |")
        resultado.setdefault("h2", {})[nome] = {"n": len(execucoes), **contagens, "subtipos": dict(zip(SUBTIPOS, subt))}
        testes_h2.append((nome, contagens["incorreta"], subt[0]))
    md += ["", "| Experimento | Teste binomial exato: proporção de associação intra-tabela entre as incorretas (H0 = 0,5) | p |",
           "|---|---|---|"]
    for nome, incorretas, assoc in testes_h2:
        if incorretas < MIN_DISCORDANTES:
            md.append(f"| {nome} | {NAO_COMPORTA} ({incorretas} respostas incorretas) | — |")
        else:
            p = stats.binomtest(assoc, incorretas, 0.5).pvalue
            md.append(f"| {nome} | {assoc}/{incorretas} | {fmt_p(p)} |")
    md.append("")

    # 4. Recuperação da tabela-alvo ----------------------------------------
    md += [f"## 4. Recuperação da tabela-alvo na coleta {rot}", "",
           "Indicador binário `tabela_correta_recuperada` (ao menos uma linha do corpo da tabela-alvo no contexto).", ""]
    recup = lambda x: bool(x["tabela_correta_recuperada"])
    for nome, filtro in (("Tabelas de descompressão sob ar comprimido", lambda x: x["pergunta_id"] in DESCOMPRESSAO),
                         ("Demais tabelas", lambda x: x["pergunta_id"] not in DESCOMPRESSAO),
                         ("Todas as tabelas", lambda x: True)):
        analise = analise_pareada([x for x in resp_principal if filtro(x)], recup, rng)
        resultado.setdefault("recuperacao", {})[nome] = analise
        md += tabela_pareada(nome, analise, "Tabela recuperada")

    # 5. Recusa indevida, cobertura e acurácia seletiva -------------------
    md += [f"## 5. Recusa indevida, cobertura e acurácia seletiva (respondíveis, coleta {rot})", "",
           "Recusa indevida: abstenções entre as execuções com evidência suficiente. Cobertura: execuções "
           "respondidas (não abstenção) entre as 34 respondíveis. Acurácia seletiva: corretas entre as "
           "respondidas. IC 95% por bootstrap sobre as perguntas.", "",
           "| Tratamento | Recusa indevida | IC 95% | Cobertura | IC 95% | Acurácia seletiva | IC 95% |",
           "|---|---|---|---|---|---|---|"]
    for t in TRATAMENTOS:
        do_t = {x["pergunta_id"]: x for x in resp_principal if x["tratamento"] == t}
        def razao(num, den, amostra=None):
            amostra = amostra if amostra is not None else list(do_t.values())
            d = [x for x in amostra if den(x)]
            return (sum(num(x) for x in d), len(d))
        metricas = {
            "recusa_indevida": (lambda x: x["resposta"] == "abstencao", lambda x: x["evidencia"] == "suficiente"),
            "cobertura": (lambda x: x["resposta"] != "abstencao", lambda x: True),
            "acuracia_seletiva": (lambda x: x["resposta"] == "correta", lambda x: x["resposta"] != "abstencao"),
        }
        celulas, registro = [], {}
        for nome_m, (num, den) in metricas.items():
            k, n = razao(num, den)
            chaves = list(do_t)
            valores = []
            for _ in range(N_BOOTSTRAP):
                amostra = [do_t[rng.choice(chaves)] for _ in chaves]
                kk, nn = razao(num, den, amostra)
                if nn:
                    valores.append(kk / nn)
            valores.sort()
            ic = (valores[int(0.025 * len(valores))], valores[int(0.975 * len(valores)) - 1]) if valores else None
            celulas += [f"{k}/{n} ({fmt_prop(k / n)})" if n else "—", fmt_ic(ic)]
            registro[nome_m] = {"contagem": k, "n": n, "ic95": ic}
        md.append(f"| {t} | " + " | ".join(celulas) + " |")
        resultado.setdefault("selecao", {})[t] = registro
    md.append("")

    args.saida_dir.mkdir(parents=True, exist_ok=True)
    (args.saida_dir / "resultados_consolidados.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (args.saida_dir / "resultados_consolidados.json").write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2, default=float), encoding="utf-8"
    )
    print("\n".join(md))


if __name__ == "__main__":
    main()
