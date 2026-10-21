"""Constrói os quatro índices do experimento e grava o diagnóstico.

Desenho fatorial 2x2:
    T0 = extração linear  + segmentação por tamanho
    T1 = extração Docling + segmentação por tamanho
    T2 = extração linear  + segmentação estrutural
    T3 = extração Docling + segmentação estrutural

Etapas: extração (reaproveitada de data/processed/extracao/ se já existir),
segmentação, embeddings e gravação em data/processed/indices/{t0..t3}/.

Diagnóstico (verificação de manipulação): para cada uma das tabelas amostradas
com pergunta no eval set, localiza o trecho da tabela no texto de cada extração,
alinhando as linhas de dados da representação de referência
(eval_set/tabelas.jsonl) ao texto das páginas da tabela, e verifica se algum
chunk a contém inteira. A localização é independente das fronteiras de tabela
usadas pela segmentação estrutural, para que falhas de detecção de tabela
apareçam no diagnóstico. Espera-se contagem alta de tabelas divididas em T0 e
T1 e zero em T2 e T3.

Teto das tabelas (T2 e T3): a segmentação estrutural é feita primeiro sem
teto; mede-se, nas duas extrações, o chunk que contém cada tabela avaliada, e o
teto é o primeiro múltiplo de ARREDONDAMENTO_TETO acima do maior deles. Com
esse teto, nenhuma tabela avaliada é dividida; tabelas maiores (nenhuma usada
por pergunta) são divididas por linhas, com o cabeçalho repetido. O mesmo teto
vale para T2 e T3. --teto fixa outro valor.

Saídas em results/metrics/:
    diagnostico_indices.csv    resumo por tratamento
    diagnostico_tabelas.csv    uma linha por tabela x tratamento
    tabelas_acima_teto.csv     tabelas divididas por linhas por excederem o teto

Rodar:
    python scripts/construir_indices.py
    python scripts/construir_indices.py --refazer-extracao
    python scripts/construir_indices.py --sem-embeddings   # só segmentação e diagnóstico
"""

import argparse
import csv
import json
import re
import statistics
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ_PROJETO))

from src import extracao, indexacao, segmentacao  # noqa: E402

TRATAMENTOS = {
    "t0": ("linear", "tamanho"),
    "t1": ("docling", "tamanho"),
    "t2": ("linear", "estrutural"),
    "t3": ("docling", "estrutural"),
}
TABELAS = RAIZ_PROJETO / "eval_set/tabelas.jsonl"
AMOSTRAGEM = RAIZ_PROJETO / "eval_set/amostragem.csv"
PERGUNTAS = RAIZ_PROJETO / "eval_set/perguntas.jsonl"
SAIDA_DIR = RAIZ_PROJETO / "results/metrics"
COBERTURA_MINIMA = 0.6  # abaixo disso, a localização da tabela é marcada como incerta
ARREDONDAMENTO_TETO = 256
TOLERANCIA_PAGINAS = 0  # páginas de folga em torno das declaradas no eval set

RE_TOKEN = re.compile(r"\w+")
RE_SEPARADOR_MD = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")


# ------------------------------------------------- tabelas amostradas ---


def carregar_tabelas_amostradas() -> tuple[list[dict], list[str]]:
    """Tabelas de tabelas.jsonl que constam da amostragem e têm pergunta.

    Devolve também avisos sobre as tabelas deixadas de fora.
    """
    with AMOSTRAGEM.open(encoding="utf-8-sig") as f:
        amostragem = {linha["tabela_id"]: linha for linha in csv.DictReader(f)}
    with TABELAS.open(encoding="utf-8") as f:
        tabelas = [json.loads(linha) for linha in f if linha.strip()]
    with PERGUNTAS.open(encoding="utf-8") as f:
        com_pergunta = {json.loads(linha)["tabela_id"] for linha in f if linha.strip()}

    ids_tabelas = {t["tabela_id"] for t in tabelas}
    avisos = [
        f"{tid}: consta de amostragem.csv mas não de tabelas.jsonl"
        for tid in amostragem
        if tid not in ids_tabelas
    ]
    selecionadas = []
    for t in tabelas:
        if t["tabela_id"] not in amostragem:
            avisos.append(f"{t['tabela_id']}: fora de amostragem.csv")
        elif t["tabela_id"] not in com_pergunta:
            avisos.append(f"{t['tabela_id']}: sem pergunta em perguntas.jsonl")
        else:
            t["complexidade"] = amostragem[t["tabela_id"]]["complexidade"]
            selecionadas.append(t)
    return selecionadas, avisos


def _tokens_referencia(tabela: dict) -> list[str]:
    """Tokens das linhas de dados da referência, sem a linha de cabeçalho.

    O cabeçalho é a parte que cada extração mais reestrutura (quebrado em
    várias linhas no texto linear; às vezes solto como título de seção pelo
    Docling) e, mantido, desloca o alinhamento para frases vizinhas.
    """
    linhas = [linha for linha in tabela["representacao_referencia"].splitlines() if linha.strip()]
    corpo = [linha for linha in linhas[1:] if not RE_SEPARADOR_MD.match(linha.strip())]
    return [m.group().lower() for m in RE_TOKEN.finditer("\n".join(corpo))]


def _melhor_fim(ref: np.ndarray, alvo: np.ndarray, acerto=2.0, erro=-1.0, lacuna=1.0) -> tuple[float, int]:
    """Smith-Waterman: score e posição final (exclusiva) no alvo do melhor alinhamento local."""
    n = len(alvo)
    idx = np.arange(n + 1, dtype=float)
    anterior = np.zeros(n + 1)
    melhor, fim = 0.0, 0
    for r in ref:
        diag = np.zeros(n + 1)
        diag[1:] = np.maximum(anterior[:-1] + np.where(alvo == r, acerto, erro), anterior[1:] - lacuna)
        diag = np.maximum(diag, 0.0)
        # lacunas horizontais: H[j] = max_k<=j (D[k] - lacuna * (j - k))
        atual = np.maximum.accumulate(diag + lacuna * idx) - lacuna * idx
        j = int(atual.argmax())
        if atual[j] > melhor:
            melhor, fim = float(atual[j]), j
        anterior = atual
    return melhor, fim


def localizar_tabela(tabela: dict, doc: extracao.DocumentoExtraido) -> dict | None:
    """Trecho [inicio, fim) da tabela no texto do documento extraído.

    Busca nas páginas declaradas e em TOLERANCIA_PAGINAS páginas de cada lado.
    Com tolerância zero, uma página errada no eval set aparece no diagnóstico
    (tabela não localizada ou com cobertura baixa) em vez de ser absorvida.
    """
    paginas = {
        p + d for p in tabela["paginas"] for d in range(-TOLERANCIA_PAGINAS, TOLERANCIA_PAGINAS + 1)
    }
    blocos = [b for b in doc.blocos if paginas & set(b.paginas)]
    if not blocos:
        return None
    base = min(b.inicio for b in blocos)
    trecho = doc.texto[base : max(b.fim for b in blocos)]
    tokens = list(RE_TOKEN.finditer(trecho))
    ref = _tokens_referencia(tabela)
    if not tokens or not ref:
        return None

    vocab: dict[str, int] = {}
    alvo = np.array([vocab.setdefault(m.group().lower(), len(vocab)) for m in tokens])
    ref_ids = np.array([vocab.setdefault(t, len(vocab)) for t in ref])

    _, fim = _melhor_fim(ref_ids, alvo)
    _, fim_reverso = _melhor_fim(ref_ids[::-1], alvo[:fim][::-1])
    inicio = fim - fim_reverso

    encontrados = {m.group().lower() for m in tokens[inicio:fim]}
    distintos = set(ref)
    # O alinhamento pode começar ou terminar no meio de uma linha da tabela
    # (cabeçalhos quebrados em outra ordem); estende até as linhas inteiras.
    a = trecho.rfind("\n", 0, tokens[inicio].start()) + 1
    b = trecho.find("\n", tokens[fim - 1].end())
    b = len(trecho) if b == -1 else b
    return {
        "inicio": base + a,
        "fim": base + b,
        "cobertura": len(distintos & encontrados) / len(distintos),
    }


def diagnosticar_tabelas(tabelas, documentos, chunks_por_tratamento, tok, tratamentos=None) -> list[dict]:
    tratamentos = tratamentos or TRATAMENTOS
    linhas = []
    for t in tabelas:
        locais = {}
        for ext in {ext for ext, _ in tratamentos.values()}:
            doc = documentos[ext].get(t["arquivo"])
            locais[ext] = localizar_tabela(t, doc) if doc else None
        for tratamento, (ext, _) in tratamentos.items():
            doc = documentos[ext].get(t["arquivo"])
            local = locais[ext]
            linha = {
                "tratamento": tratamento.upper(),
                "tabela_id": t["tabela_id"],
                "documento": t["arquivo"],
                "paginas": t["paginas"],
                "complexidade": t["complexidade"],
                "localizada": local is not None,
                "cobertura": round(local["cobertura"], 3) if local else None,
                "localizacao_incerta": local is None or local["cobertura"] < COBERTURA_MINIMA,
                "n_chunks_tocados": None,
                "dividida": None,
                "n_tokens_tabela": None,
                "n_tokens_chunk": None,  # menor chunk que contém a tabela inteira
            }
            if local:
                a, b = local["inicio"], local["fim"]
                do_doc = [c for c in chunks_por_tratamento[tratamento] if c["documento"] == t["arquivo"]]
                tocados = [c for c in do_doc if c["inicio"] < b and c["fim"] > a]
                linha["n_chunks_tocados"] = len(tocados)
                contem = [c for c in tocados if c["inicio"] <= a and c["fim"] >= b]
                linha["dividida"] = not contem
                linha["n_tokens_tabela"] = tok.contar(doc.texto[a:b])
                if contem:
                    linha["n_tokens_chunk"] = min(c["n_tokens"] for c in contem)
            linhas.append(linha)
    return linhas


# ------------------------------------------------------------ pipeline ---


def segmentar(
    tratamento: str,
    documentos: list[extracao.DocumentoExtraido],
    tok: segmentacao.Tokenizador,
    teto: int | None = None,
):
    ext, seg = TRATAMENTOS[tratamento]
    chunks, acima = [], []
    for doc in documentos:
        if seg == "tamanho":
            chunks += segmentacao.segmentar_por_tamanho(doc, tratamento.upper(), tok)
        else:
            c, a = segmentacao.segmentar_estrutural(doc, tratamento.upper(), tok, teto=teto)
            chunks += c
            acima += a
    tokens_extras = tok.contar(indexacao.PREFIXO_PASSAGEM) + 2  # tokens especiais
    dicts = []
    for c in chunks:
        d = segmentacao.chunk_para_dict(c)
        d["truncado_no_embedding"] = c.n_tokens + tokens_extras > indexacao.MAX_TOKENS_MODELO
        dicts.append(d)
    return dicts, acima


def calcular_teto(documentos, tabelas, tok) -> tuple[int, list[dict]]:
    """Teto acima do maior chunk que contém uma tabela avaliada (T2 e T3, sem teto)."""
    chunks = {t: segmentar(t, list(documentos[TRATAMENTOS[t][0]].values()), tok)[0] for t in ("t2", "t3")}
    so_estrutural = {t: v for t, v in TRATAMENTOS.items() if t in chunks}
    diag = diagnosticar_tabelas(tabelas, documentos, chunks, tok, so_estrutural)
    tamanhos = [d for d in diag if d["n_tokens_chunk"] is not None]
    if len(tamanhos) != len(diag):
        faltando = sorted({d["tabela_id"] for d in diag if d["n_tokens_chunk"] is None})
        raise RuntimeError(f"Tabelas divididas mesmo sem teto: {', '.join(faltando)}")
    maior = max(d["n_tokens_chunk"] for d in tamanhos)
    teto = (maior // ARREDONDAMENTO_TETO + 1) * ARREDONDAMENTO_TETO
    return teto, sorted(tamanhos, key=lambda d: -d["n_tokens_chunk"])


def resumo(tratamento: str, chunks: list[dict], acima, diag: list[dict], teto: int) -> dict:
    n_tokens = [c["n_tokens"] for c in chunks]
    meus = [d for d in diag if d["tratamento"] == tratamento.upper()]
    ext, seg = TRATAMENTOS[tratamento]
    return {
        "tratamento": tratamento.upper(),
        "extracao": ext,
        "segmentacao": seg,
        "n_chunks": len(chunks),
        "media_tokens": round(statistics.mean(n_tokens), 1),
        "mediana_tokens": statistics.median(n_tokens),
        "max_tokens": max(n_tokens),
        "teto_tabela": teto if seg == "estrutural" else None,
        "chunks_acima_limite_modelo": sum(c["truncado_no_embedding"] for c in chunks),
        "tabelas_avaliadas": len(meus),
        "tabelas_divididas": sum(bool(d["dividida"]) for d in meus),
        "tabelas_nao_localizadas": sum(not d["localizada"] for d in meus),
        "tabelas_localizacao_incerta": sum(d["localizacao_incerta"] for d in meus),
        "tabelas_acima_teto": len(acima),
    }


def gravar_csv(caminho: Path, linhas: list[dict]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=list(linhas[0].keys()) if linhas else ["vazio"])
        escritor.writeheader()
        for linha in linhas:
            escritor.writerow(
                {k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v for k, v in linha.items()}
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--refazer-extracao", action="store_true", help="ignora a extração gravada em disco")
    parser.add_argument("--sem-embeddings", action="store_true", help="não calcula embeddings nem grava índices")
    parser.add_argument("--teto", type=int, help="teto de tokens das tabelas em T2/T3 (padrão: calculado)")
    parser.add_argument("--batch-size", type=int, default=8)
    args = parser.parse_args()

    print("1. Extração")
    documentos = {
        ext: {d.doc_id: d for d in extracao.extrair_corpus(ext, refazer=args.refazer_extracao)}
        for ext in extracao.EXTRACOES
    }
    tok = segmentacao.Tokenizador()
    tabelas, avisos = carregar_tabelas_amostradas()
    for aviso in avisos:
        print(f"   aviso: {aviso}")

    print("2. Teto das tabelas")
    teto, tamanhos = calcular_teto(documentos, tabelas, tok)
    maior = tamanhos[0]
    print(
        f"   maior tabela avaliada: {maior['tabela_id']} em {maior['tratamento']} "
        f"({maior['n_tokens_chunk']} tokens); teto calculado: {teto}"
    )
    if args.teto:
        if args.teto <= maior["n_tokens_chunk"]:
            sys.exit(f"--teto {args.teto} dividiria {maior['tabela_id']} ({maior['n_tokens_chunk']} tokens)")
        teto = args.teto
        print(f"   teto fixado por --teto: {teto}")

    print("3. Segmentação")
    chunks, acima = {}, {}
    for tratamento, (ext, _) in TRATAMENTOS.items():
        chunks[tratamento], acima[tratamento] = segmentar(tratamento, list(documentos[ext].values()), tok, teto)

    print("4. Diagnóstico das tabelas amostradas")
    diag = diagnosticar_tabelas(tabelas, documentos, chunks, tok)
    resumos = [resumo(t, chunks[t], acima[t], diag, teto) for t in TRATAMENTOS]

    gravar_csv(SAIDA_DIR / "diagnostico_indices.csv", resumos)
    gravar_csv(SAIDA_DIR / "diagnostico_tabelas.csv", diag)
    gravar_csv(SAIDA_DIR / "tabelas_acima_teto.csv", [asdict(a) for t in TRATAMENTOS for a in acima[t]])
    antigo = SAIDA_DIR / "tabelas_excedentes.csv"  # saída da versão com e5 e sem teto
    if antigo.exists():
        antigo.unlink()

    if not args.sem_embeddings:
        print("5. Embeddings e índices")
        modelo = indexacao.carregar_modelo()
        for tratamento, (ext, seg) in TRATAMENTOS.items():
            print(f"   {tratamento.upper()}: {len(chunks[tratamento])} chunks")
            vetores = indexacao.embutir_passagens(
                modelo, [c["texto"] for c in chunks[tratamento]], batch_size=args.batch_size
            )
            extra = {"extracao": ext, "segmentacao": seg}
            if seg == "estrutural":
                extra["teto_tabela"] = teto
            destino = indexacao.gravar_indice(tratamento, chunks[tratamento], vetores, extra)
            print(f"   gravado em {destino.relative_to(RAIZ_PROJETO)}")

    print(f"\nDiagnóstico por tratamento (teto das tabelas em T2/T3: {teto} tokens)")
    print(f"{'trat':<5}{'chunks':>8}{'média':>8}{'mediana':>9}{'máx':>7}{'>8192':>7}{'divididas':>11}{'acima teto':>12}")
    for r in resumos:
        print(
            f"{r['tratamento']:<5}{r['n_chunks']:>8}{r['media_tokens']:>8}{r['mediana_tokens']:>9}"
            f"{r['max_tokens']:>7}{r['chunks_acima_limite_modelo']:>7}"
            f"{r['tabelas_divididas']:>6} / {r['tabelas_avaliadas']:<2}{r['tabelas_acima_teto']:>10}"
        )
    print("\nTabelas acima do teto (divididas por linhas, cabeçalho repetido):")
    for t in ("t2", "t3"):
        for a in acima[t]:
            print(f"   {a.tratamento} {a.documento} p.{a.paginas[0]}-{a.paginas[-1]}: {a.n_tokens} tokens -> {a.n_partes} partes")
    incertas = sorted({(d["tratamento"], d["tabela_id"], d["cobertura"]) for d in diag if d["localizacao_incerta"]})
    if incertas:
        print("\nLocalização incerta (cobertura < {:.0%}), conferir manualmente:".format(COBERTURA_MINIMA))
        for t, tid, cob in incertas:
            print(f"   {t} {tid} cobertura={cob}")
    for t in ("t2", "t3"):
        divididas = [d["tabela_id"] for d in diag if d["tratamento"] == t.upper() and d["dividida"]]
        if divididas:
            print(f"\nATENÇÃO: {t.upper()} tem tabelas divididas: {', '.join(divididas)}")
    print(f"\nResultados em {SAIDA_DIR.relative_to(RAIZ_PROJETO)}/")


if __name__ == "__main__":
    main()
