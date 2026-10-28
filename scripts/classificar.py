"""Consolida a classificação das execuções em results/classificacao.jsonl.

Junta, por execução (pergunta_id x tratamento):
- sinais objetivos calculados aqui a partir de results/respostas.jsonl e dos
  índices: se a tabela-alvo (ou a mais próxima, nas não respondíveis) foi
  recuperada, em que posições do ranking, se veio inteira em um chunk, se o
  valor do gold_span aparece no texto do contexto, e o grupo da tabela
  (descompressão sob ar comprimido / tratamento de doença descompressiva);
- os julgamentos de leitura (evidência e resposta), feitos segundo
  results/rubrica_classificacao.md e passados em --julgamentos.

Valida o formato e a cobertura e lista os conflitos entre julgamento e sinais
(ex.: evidência "suficiente" sem a tabela-alvo recuperada) para revisão.

Os julgamentos foram feitos por leitura (Claude, em lotes, com a mesma
rubrica) e revistos na consolidação; as linhas revistas trazem a nota em
`revisao`. O próprio results/classificacao.jsonl serve de entrada para
recalcular os sinais e revalidar:

Rodar:
    python scripts/classificar.py --julgamentos <arquivo(s) .jsonl>
    python scripts/classificar.py --julgamentos results/classificacao.jsonl
    python scripts/classificar.py --respostas results/respostas_oracle.jsonl \
        --saida results/classificacao_oracle.jsonl --julgamentos <arquivo(s) .jsonl>
"""

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ_PROJETO))
sys.path.insert(0, str(RAIZ_PROJETO / "scripts"))

import construir_indices as ci  # noqa: E402
from src import extracao  # noqa: E402

RESPOSTAS = RAIZ_PROJETO / "results/respostas.jsonl"
SAIDA = RAIZ_PROJETO / "results/classificacao.jsonl"
EXTRACAO = {"T0": "linear", "T1": "docling", "T2": "linear", "T3": "docling"}
DESCOMPRESSAO = {"T11", "T12", "T13", "T14", "T20", "T21", "T23", "T73", "T76", "T80"}
TRATAMENTO_DESCOMPRESSIVO = {"T43", "T44", "T46", "T47", "T49"}
EQUIVALENTES = {"T73": "T12", "T12": "T73"}  # mesma tabela normativa em unidades diferentes

VALORES = {
    "evidencia": {"suficiente", "estruturalmente_insuficiente", "ausente"},
    "resposta": {"correta", "abstencao", "incorreta"},
    "subtipo_incorreta": {"associacao_intra_tabela", "outro_valor_do_contexto", "nao_sustentado", "outro", None},
    "contexto_responde_nr": {"nao", "parcialmente", "sim", None},
    "confianca": {"alta", "media", "baixa"},
}
CAMPOS_JULGAMENTO = [
    "evidencia", "evidencia_justificativa", "tabela_correta_recuperada", "via_tabela_equivalente",
    "contexto_responde_nr", "resposta", "valor_respondido", "subtipo_incorreta",
    "abstencao_com_valor_mencionado", "resposta_com_ressalva", "resposta_justificativa", "confianca",
]


def carregar_jsonl(caminho: Path) -> list[dict]:
    with caminho.open(encoding="utf-8") as f:
        return [json.loads(linha) for linha in f if linha.strip()]


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKC", texto).lower().replace("\\*", "*")
    return " ".join(re.sub(r"[|\-—–]", " ", texto).split())


def calcular_sinais(respostas: list[dict]) -> dict[tuple[str, str], dict]:
    """Sinais objetivos por execução (independem de como os chunks foram escolhidos)."""
    perguntas = {p["pergunta_id"]: p for p in carregar_jsonl(RAIZ_PROJETO / "eval_set/perguntas.jsonl")}
    nao_resp = {p["pergunta_id"]: p for p in carregar_jsonl(RAIZ_PROJETO / "eval_set/perguntas_nao_respondiveis.jsonl")}
    tabelas = {t["tabela_id"]: t for t in carregar_jsonl(RAIZ_PROJETO / "eval_set/tabelas.jsonl")}
    chunks = {
        t: {c["chunk_id"]: c for c in carregar_jsonl(RAIZ_PROJETO / f"data/processed/indices/{t.lower()}/chunks.jsonl")}
        for t in EXTRACAO
    }
    documentos: dict[tuple[str, str], extracao.DocumentoExtraido] = {}
    locais: dict[tuple[str, str], dict | None] = {}

    def local(tabela_id: str, ext: str):
        chave = (tabela_id, ext)
        if chave not in locais:
            t = tabelas[tabela_id]
            doc = documentos.setdefault((ext, t["arquivo"]), extracao.carregar(ext, t["arquivo"]))
            locais[chave] = ci.localizar_tabela(t, doc)
        return tabelas[tabela_id]["arquivo"], locais[chave]

    sinais = {}
    for r in respostas:
        pid, trat = r["pergunta_id"], r["tratamento"]
        respondivel = pid in perguntas
        q = perguntas.get(pid) or nao_resp[pid]
        tabela_id = q["tabela_id"] if respondivel else q.get("tabela_proxima")
        recuperados = [chunks[trat][c] for c in r["chunk_ids"]]

        def recuperacao(tid: str) -> tuple[list[int], bool]:
            doc, loc = local(tid, EXTRACAO[trat])
            if not loc:
                return [], False
            dentro = [c for c in recuperados if c["documento"] == doc]
            posicoes = [
                i + 1 for i, c in enumerate(recuperados)
                if c in dentro and c["inicio"] < loc["fim"] and c["fim"] > loc["inicio"]
            ]
            inteira = any(c["inicio"] <= loc["inicio"] and c["fim"] >= loc["fim"] for c in dentro)
            return posicoes, inteira

        s = {"tabela": tabela_id}
        if tabela_id in tabelas:
            posicoes, inteira = recuperacao(tabela_id)
            s.update(sinal_tabela_recuperada=bool(posicoes), sinal_posicoes_chunk_tabela=posicoes,
                     sinal_tabela_inteira_em_um_chunk=inteira)
        else:
            s.update(sinal_tabela_recuperada=None, sinal_posicoes_chunk_tabela=[], sinal_tabela_inteira_em_um_chunk=None)
        if respondivel and tabela_id in EQUIVALENTES:
            posicoes, _ = recuperacao(EQUIVALENTES[tabela_id])
            s.update(tabela_equivalente=EQUIVALENTES[tabela_id], sinal_tabela_equivalente_recuperada=bool(posicoes))
        if respondivel:
            s["grupo_tabela"] = (
                "descompressao_ar_comprimido" if tabela_id in DESCOMPRESSAO
                else "tratamento_doenca_descompressiva" if tabela_id in TRATAMENTO_DESCOMPRESSIVO
                else None
            )
            s["sinal_valor_no_contexto"] = normalizar(q["gold_span"]["valor"]) in normalizar(r["contexto"])
        sinais[(pid, trat)] = s
    return sinais


def validar(j: dict, respondivel: bool) -> list[str]:
    erros = [f"falta {c}" for c in CAMPOS_JULGAMENTO if c not in j]
    for campo, permitidos in VALORES.items():
        if campo in j and j[campo] not in permitidos:
            erros.append(f"{campo}={j[campo]!r} inválido")
    if j.get("resposta") == "incorreta" and not j.get("subtipo_incorreta"):
        erros.append("incorreta sem subtipo")
    if j.get("resposta") != "incorreta" and j.get("subtipo_incorreta"):
        erros.append("subtipo em resposta não incorreta")
    if not respondivel and j.get("resposta") == "correta":
        erros.append("não respondível marcada como correta")
    if respondivel and j.get("contexto_responde_nr") is not None:
        erros.append("contexto_responde_nr em respondível")
    if not respondivel and j.get("contexto_responde_nr") is None:
        erros.append("contexto_responde_nr ausente em não respondível")
    return erros


def conflitos(j: dict, s: dict, respondivel: bool) -> list[str]:
    avisos = []
    if respondivel:
        if j["evidencia"] != "ausente" and not s["sinal_tabela_recuperada"] and not j.get("via_tabela_equivalente"):
            avisos.append("evidência presente sem a tabela-alvo nos sinais")
        if j["evidencia"] == "ausente" and s["sinal_tabela_recuperada"]:
            avisos.append("evidência ausente com a tabela-alvo nos sinais")
        if j["tabela_correta_recuperada"] != s["sinal_tabela_recuperada"]:
            avisos.append("tabela_correta_recuperada diverge do sinal")
        if j["evidencia"] == "suficiente" and not s["sinal_valor_no_contexto"]:
            avisos.append("evidência suficiente sem o valor no texto do contexto")
        if j["resposta"] == "correta" and j["evidencia"] == "ausente" and not j.get("via_tabela_equivalente"):
            avisos.append("resposta correta com evidência ausente")
    return avisos


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--julgamentos", nargs="+", type=Path, required=True)
    parser.add_argument("--respostas", type=Path, default=RESPOSTAS)
    parser.add_argument("--saida", type=Path, default=SAIDA)
    args = parser.parse_args()

    respostas = carregar_jsonl(args.respostas)
    respondiveis = {p["pergunta_id"] for p in carregar_jsonl(RAIZ_PROJETO / "eval_set/perguntas.jsonl")}
    julgamentos = {}
    for caminho in args.julgamentos:
        for j in carregar_jsonl(caminho):
            chave = (j["pergunta_id"], j["tratamento"])
            if chave in julgamentos:
                sys.exit(f"julgamento duplicado: {chave}")
            julgamentos[chave] = j

    esperadas = {(r["pergunta_id"], r["tratamento"]) for r in respostas}
    faltando, sobrando = esperadas - set(julgamentos), set(julgamentos) - esperadas
    if faltando or sobrando:
        sys.exit(f"cobertura incompleta: faltando {sorted(faltando)}, sem execução {sorted(sobrando)}")

    sinais = calcular_sinais(respostas)
    linhas, problemas, avisos = [], [], []
    for r in respostas:
        chave = (r["pergunta_id"], r["tratamento"])
        respondivel = r["pergunta_id"] in respondiveis
        j, s = julgamentos[chave], sinais[chave]
        problemas += [f"{chave}: {e}" for e in validar(j, respondivel)]
        avisos += [f"{chave}: {a}" for a in conflitos(j, s, respondivel)] if not problemas else []
        linhas.append({
            "pergunta_id": r["pergunta_id"],
            "tratamento": r["tratamento"],
            "conjunto": r["conjunto"],
            **s,
            **{c: j[c] for c in CAMPOS_JULGAMENTO},
            "revisao": j.get("revisao"),  # nota quando o julgamento foi revisto na consolidação
            "abstencao_pelo_marcador": r["abstencao_declarada"],
        })
    if problemas:
        sys.exit("julgamentos inválidos:\n  " + "\n  ".join(problemas))

    with args.saida.open("w", encoding="utf-8") as f:
        for linha in linhas:
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")
    print(f"{len(linhas)} linhas em {args.saida}")
    for t in EXTRACAO:
        do_t = [l for l in linhas if l["tratamento"] == t]
        print(t, "evidência:", dict(Counter(l["evidencia"] for l in do_t if l["conjunto"] == "respondivel")),
              "| resposta:", dict(Counter((l["conjunto"], l["resposta"]) for l in do_t)))
    if avisos:
        print(f"\n{len(avisos)} conflitos entre julgamento e sinais (revisar):")
        for a in avisos:
            print("  ", a)


if __name__ == "__main__":
    main()
