"""Executa a coleta: 49 perguntas x 4 tratamentos, uma rodada (196 execuções).

Para cada execução: recupera os k=5 chunks do índice do tratamento, monta o
contexto, envia ao gerador (Claude Sonnet 4.5 via OpenRouter) e grava uma linha em
results/respostas.jsonl com pergunta, chunks, scores, contexto inteiro,
resposta e metadados de reprodutibilidade.

Retomada: execuções já gravadas (par pergunta_id x tratamento) não são
repetidas; basta rodar o mesmo comando de novo. Para não misturar condições,
a coleta é recusada se o arquivo existente tiver sido gerado com outro modelo,
snapshot, provedor, opções ou outro prompt.

Ao final, os tokens de entrada e de saída (e o custo informado pelo
OpenRouter) são somados e gravados em results/custo_coleta.json.

Chave: OPENROUTER_API_KEY no arquivo .env da raiz do projeto (fora do git),
carregado automaticamente em Python; o .env sobrescreve uma variável exportada.

Experimento de controle com recuperação ideal (--oracle): só as 34 perguntas
respondíveis, nos 4 tratamentos (136 execuções), sem busca vetorial. O
contexto é formado pelos chunks do índice do tratamento que contêm a
tabela-alvo (tabela_id da pergunta), na ordem do documento: um chunk quando a
tabela cabe inteira em um, todos os que a cobrem quando ela foi dividida (T0 e
T1). A tabela-alvo é localizada como no diagnóstico (linhas de dados da
referência) e estendida ao bloco de tabela da extração, que traz o cabeçalho,
ao título curto imediatamente anterior, o mesmo que a segmentação estrutural
anexa à tabela, e ao título registrado no eval set (com a linha de período,
nas tabelas de descompressão). Prompt, modelo, opções e formato de gravação são
os da coleta principal; a saída vai para results/respostas_oracle.jsonl, com
recuperacao = "oracle", e o custo para results/custo_coleta_oracle.json.

Rodar:
    python scripts/coletar.py --limite 4       # teste com 4 execuções
    python scripts/coletar.py                  # rodada completa (retoma do ponto)
    python scripts/coletar.py --oracle --limite 4
    python scripts/coletar.py --oracle
    python scripts/coletar.py --orcamento-tokens 2560   # seleção por orçamento

Seleção por orçamento (--orcamento-tokens N): em vez de k=5, percorre os
trechos em ordem de similaridade e seleciona cada um que caiba no orçamento de
N tokens (contados com o tokenizador do bge-m3, campo n_tokens dos índices);
um trecho que não cabe é descartado e a seleção segue com o próximo. Saída na
pasta results/orcamento/ (respostas.jsonl e custo_coleta.json), com
recuperacao = "orcamento".
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ_PROJETO))
sys.path.insert(0, str(RAIZ_PROJETO / "scripts"))

from src import extracao, geracao, indexacao, segmentacao  # noqa: E402

TRATAMENTOS = ["t0", "t1", "t2", "t3"]
ARQUIVOS_PERGUNTAS = {
    "respondivel": RAIZ_PROJETO / "eval_set/perguntas.jsonl",
    "nao_respondivel": RAIZ_PROJETO / "eval_set/perguntas_nao_respondiveis.jsonl",
}
SAIDA_PADRAO = RAIZ_PROJETO / "results/respostas.jsonl"
SAIDA_ORCAMENTO = RAIZ_PROJETO / "results/orcamento/respostas.jsonl"
CUSTO_ORCAMENTO = RAIZ_PROJETO / "results/orcamento/custo_coleta.json"
ORCAMENTO_PADRAO = 2560  # tokens (5 x 512), quando --orcamento-tokens é usado sem valor
SAIDA_ORACLE = RAIZ_PROJETO / "results/respostas_oracle.jsonl"
PROMPT_DOC = RAIZ_PROJETO / "results/prompt_gerador.md"
CUSTO = RAIZ_PROJETO / "results/custo_coleta.json"
CUSTO_ORACLE = RAIZ_PROJETO / "results/custo_coleta_oracle.json"
TABELAS = RAIZ_PROJETO / "eval_set/tabelas.jsonl"
EXTRACAO_DO_TRATAMENTO = {"t0": "linear", "t1": "docling", "t2": "linear", "t3": "docling"}
K = 5
JANELA_TITULO = 600  # caracteres antes da tabela em que se procura o título registrado


def carregar_perguntas() -> list[dict]:
    perguntas = []
    for conjunto, caminho in ARQUIVOS_PERGUNTAS.items():
        with caminho.open(encoding="utf-8") as f:
            for linha in f:
                if linha.strip():
                    p = json.loads(linha)
                    p["conjunto"] = conjunto
                    perguntas.append(p)
    ids = [p["pergunta_id"] for p in perguntas]
    if len(ids) != len(set(ids)):
        raise ValueError("pergunta_id repetido entre os arquivos de perguntas")
    return perguntas


def carregar_feitas(saida: Path) -> list[dict]:
    """Registros já gravados. Uma última linha incompleta (interrupção no meio
    da escrita) é descartada do arquivo para que a próxima escrita não a corrompa."""
    if not saida.exists():
        return []
    conteudo = saida.read_bytes()
    if conteudo and not conteudo.endswith(b"\n"):
        corte = conteudo.rfind(b"\n") + 1
        print(f"aviso: descartando última linha incompleta de {saida.name}")
        with saida.open("r+b") as f:
            f.truncate(corte)
        conteudo = conteudo[:corte]
    return [json.loads(linha) for linha in conteudo.decode("utf-8").splitlines() if linha.strip()]


def verificar_condicao(feitas: list[dict], condicao: dict) -> None:
    """Todas as execuções de um arquivo precisam ter a mesma condição."""
    for r in feitas:
        diferentes = [c for c in condicao if r.get(c) != condicao[c]]
        if diferentes:
            sys.exit(
                f"{r['pergunta_id']}/{r['tratamento']} foi gravada com outra condição "
                f"({', '.join(diferentes)}). Use outro --saida ou remova o arquivo."
            )


def recuperar_pendentes(
    pendentes: list[tuple[dict, str]], k: int, orcamento: int | None = None
) -> dict[tuple[str, str], list[dict]]:
    """Top-k (ou seleção por orçamento de tokens) de cada execução pendente.

    Libera o modelo de embeddings ao final.
    """
    modelo = indexacao.carregar_modelo()
    unicas = list({p["pergunta_id"]: p for p, _ in pendentes}.values())
    vetores = dict(
        zip(
            [p["pergunta_id"] for p in unicas],
            indexacao.embutir_consultas(modelo, [p["pergunta"] for p in unicas]),
        )
    )
    recuperados = {}
    for tratamento in sorted({t for _, t in pendentes}):
        matriz, chunks, _ = indexacao.carregar_indice(tratamento)
        for p, t in pendentes:
            if t != tratamento:
                continue
            consulta = vetores[p["pergunta_id"]]
            if orcamento is None:
                selecao = indexacao.buscar(matriz, consulta, k)
            else:
                selecao = indexacao.buscar_por_orcamento(matriz, consulta, [c["n_tokens"] for c in chunks], orcamento)
            recuperados[(p["pergunta_id"], t)] = [{**chunks[i], "score": score} for i, score in selecao]
    del modelo
    try:
        import torch

        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass
    return recuperados


def trecho_da_tabela(tabela: dict, doc: extracao.DocumentoExtraido, tok) -> tuple[int, int]:
    """[inicio, fim) da tabela-alvo no texto extraído, com cabeçalho e título.

    Parte das linhas de dados localizadas como no diagnóstico e estende ao
    bloco de tabela que as contém (o cabeçalho de colunas está nele), ao
    título curto imediatamente anterior, pela mesma regra da segmentação
    estrutural, e ao título registrado no eval set (contexto_necessario),
    procurado até JANELA_TITULO caracteres antes, sem atravessar outra tabela.
    """
    import construir_indices

    local = construir_indices.localizar_tabela(tabela, doc)
    if local is None:
        raise RuntimeError(f"{tabela['tabela_id']}: tabela não localizada em {doc.extracao}/{doc.doc_id}")
    inicio, fim = local["inicio"], local["fim"]
    blocos = doc.blocos
    for i, b in enumerate(blocos):
        if b.tipo == "tabela" and b.inicio < fim and b.fim > inicio:
            inicio, fim = min(inicio, b.inicio), max(fim, b.fim)
            anterior = blocos[i - 1] if i > 0 else None
            if (
                anterior is not None
                and anterior.tipo == "titulo"
                and anterior.fim <= inicio
                and tok.contar(doc.texto[anterior.inicio : anterior.fim]) <= segmentacao.MAX_TOKENS_LEGENDA
            ):
                inicio = min(inicio, anterior.inicio)

    # Título registrado no eval set (ex.: "TABELA DE DESCOMPRESSÃO", seguido da
    # linha de período), quando fica fora do bloco e não é um bloco de título.
    chave = (tabela["contexto_necessario"].get("titulo_tabela") or "").split(" - ")[0].strip()
    # se o título já abre o trecho, não procura antes (acharia só menções a ele)
    if chave and chave.upper() not in doc.texto[inicio : inicio + JANELA_TITULO // 2].upper():
        janela_inicio = max(0, inicio - JANELA_TITULO)
        achado = doc.texto[janela_inicio:inicio].upper().rfind(chave.upper())
        if achado >= 0:
            pos = doc.texto.rfind("\n", 0, janela_inicio + achado) + 1
            # nunca atravessa outra tabela (evita título e notas da anterior)
            if not any(b.tipo == "tabela" and b.inicio < inicio and b.fim > pos for b in blocos):
                inicio = pos
    return inicio, fim


def recuperar_oracle(pendentes: list[tuple[dict, str]]) -> dict[tuple[str, str], list[dict]]:
    """Chunks que contêm a tabela-alvo de cada execução, na ordem do documento.

    Se um chunk contém a tabela inteira, só ele (o primeiro, na ordem do
    documento); senão, todos os que a cobrem. Sem busca vetorial: score None.
    """
    with TABELAS.open(encoding="utf-8") as f:
        tabelas = {t["tabela_id"]: t for t in map(json.loads, filter(str.strip, f))}
    tok = segmentacao.Tokenizador()
    documentos: dict[tuple[str, str], extracao.DocumentoExtraido] = {}
    trechos: dict[tuple[str, str], tuple[int, int]] = {}
    recuperados = {}
    for tratamento in sorted({t for _, t in pendentes}):
        ext = EXTRACAO_DO_TRATAMENTO[tratamento]
        _, chunks, _ = indexacao.carregar_indice(tratamento)
        for p, t in pendentes:
            if t != tratamento:
                continue
            tabela = tabelas[p["tabela_id"]]
            doc_id = tabela["arquivo"]
            doc = documentos.setdefault((ext, doc_id), extracao.carregar(ext, doc_id))
            if (p["tabela_id"], ext) not in trechos:
                trechos[(p["tabela_id"], ext)] = trecho_da_tabela(tabela, doc, tok)
            inicio, fim = trechos[(p["tabela_id"], ext)]
            do_doc = sorted((c for c in chunks if c["documento"] == doc_id), key=lambda c: c["inicio"])
            inteiros = [c for c in do_doc if c["inicio"] <= inicio and c["fim"] >= fim]
            escolhidos = inteiros[:1] or [c for c in do_doc if c["inicio"] < fim and c["fim"] > inicio]
            if not escolhidos:
                raise RuntimeError(f"{p['pergunta_id']}/{t}: nenhum chunk cobre a tabela {p['tabela_id']}")
            recuperados[(p["pergunta_id"], t)] = [{**c, "score": None} for c in escolhidos]
    return recuperados


def somar_uso(registros: list[dict]) -> dict:
    custos = [r.get("custo_usd") for r in registros]
    return {
        "execucoes": len(registros),
        "tokens_entrada": sum(r.get("tokens_prompt") or 0 for r in registros),
        "tokens_saida": sum(r.get("tokens_resposta") or 0 for r in registros),
        "custo_usd_informado": round(sum(c for c in custos if c is not None), 6),
        "execucoes_sem_custo_informado": sum(c is None for c in custos),
    }


def relatar_custo(saida: Path, rodada: list[dict], info: dict, destino: Path = CUSTO) -> None:
    """Soma o uso da rodada e do arquivo inteiro; grava em `destino`."""
    total = somar_uso(carregar_feitas(saida))
    total["custo_usd_tabela"] = round(
        total["tokens_entrada"] * info["preco_entrada_por_token"]
        + total["tokens_saida"] * info["preco_saida_por_token"],
        6,
    )
    da_rodada = somar_uso(rodada)
    destino.write_text(
        json.dumps(
            {
                "arquivo": str(saida.relative_to(RAIZ_PROJETO)) if saida.is_relative_to(RAIZ_PROJETO) else str(saida),
                "modelo_snapshot": info["modelo_snapshot"],
                "preco_entrada_usd_por_milhao": info["preco_entrada_por_token"] * 1e6,
                "preco_saida_usd_por_milhao": info["preco_saida_por_token"] * 1e6,
                "total_do_arquivo": total,
                "ultima_rodada": da_rodada,
                "atualizado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"\nUso nesta rodada: {da_rodada['execucoes']} execuções, "
        f"{da_rodada['tokens_entrada']:,} tokens de entrada, {da_rodada['tokens_saida']:,} de saída, "
        f"US$ {da_rodada['custo_usd_informado']:.4f}\n"
        f"Uso total do arquivo: {total['execucoes']} execuções, "
        f"{total['tokens_entrada']:,} tokens de entrada, {total['tokens_saida']:,} de saída, "
        f"US$ {total['custo_usd_informado']:.4f} informado pelo OpenRouter "
        f"(US$ {total['custo_usd_tabela']:.4f} pelo preço de tabela)\n"
        f"Gravado em {destino.relative_to(RAIZ_PROJETO)}"
    )


def formatar_tempo(segundos: float) -> str:
    m, s = divmod(int(segundos), 60)
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m{s:02d}s"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limite", type=int, help="executa no máximo N execuções pendentes (teste)")
    parser.add_argument("--tratamentos", nargs="+", choices=TRATAMENTOS, default=TRATAMENTOS, type=str.lower)
    parser.add_argument("--modelo", default=geracao.MODELO_GERADOR)
    parser.add_argument("--oracle", action="store_true", help="controle com recuperação ideal (só respondíveis)")
    parser.add_argument(
        "--orcamento-tokens", type=int, nargs="?", const=ORCAMENTO_PADRAO, default=None,
        help=f"seleciona trechos por orçamento de tokens (padrão {ORCAMENTO_PADRAO}) em vez de k={K}",
    )
    parser.add_argument("--saida", type=Path, help="padrão: results/respostas.jsonl ou respostas_oracle.jsonl")
    args = parser.parse_args()
    if args.oracle and args.orcamento_tokens is not None:
        sys.exit("--oracle e --orcamento-tokens são modos de recuperação distintos; use um só.")
    if args.oracle:
        args.saida, custo = args.saida or SAIDA_ORACLE, CUSTO_ORACLE
    elif args.orcamento_tokens is not None:
        args.saida, custo = args.saida or SAIDA_ORCAMENTO, CUSTO_ORCAMENTO
    else:
        args.saida, custo = args.saida or SAIDA_PADRAO, CUSTO

    opcoes = dict(geracao.OPCOES)
    try:
        gerador = geracao.Gerador(args.modelo, opcoes)
        info = gerador.informacoes()
    except RuntimeError as erro:
        sys.exit(str(erro))
    condicao = {
        "modelo": args.modelo,
        "modelo_snapshot": info["modelo_snapshot"],
        "provedor": info["provedor"],
        "opcoes": opcoes,
        "prompt_sha256": geracao.hash_prompt(),
        "k": "oracle" if args.oracle else (f"orcamento:{args.orcamento_tokens}" if args.orcamento_tokens else K),
    }
    if args.oracle:
        condicao["recuperacao"] = "oracle"
    elif args.orcamento_tokens is not None:
        condicao["recuperacao"] = "orcamento"
        condicao["orcamento_tokens"] = args.orcamento_tokens

    PROMPT_DOC.parent.mkdir(parents=True, exist_ok=True)
    PROMPT_DOC.write_text(geracao.documentar_prompt(args.modelo, opcoes, info), encoding="utf-8")

    perguntas = carregar_perguntas()
    if args.oracle:
        perguntas = [p for p in perguntas if p["conjunto"] == "respondivel"]
    feitas = carregar_feitas(args.saida)
    verificar_condicao(feitas, condicao)
    concluidas = {(r["pergunta_id"], r["tratamento"]) for r in feitas}
    # ordem: pergunta por pergunta, nos quatro tratamentos (um teste com
    # --limite 4 cobre os quatro índices)
    todas = [(p, t) for p in perguntas for t in args.tratamentos]
    pendentes = [(p, t) for p, t in todas if (p["pergunta_id"], t.upper()) not in concluidas]
    print(
        f"Modelo {args.modelo} (snapshot {info['modelo_snapshot']}, provedor {info['provedor']}), "
        f"janela {info['contexto']:,} tokens, opções {opcoes}\n"
        f"Prompt documentado em {PROMPT_DOC.relative_to(RAIZ_PROJETO)}\n"
        f"Execuções: {len(todas)} no total, {len(todas) - len(pendentes)} já gravadas, {len(pendentes)} pendentes"
    )
    if args.limite is not None:
        pendentes = pendentes[: args.limite]
        print(f"--limite {args.limite}: executando {len(pendentes)}")
    if not pendentes:
        print("Nada a fazer.")
        relatar_custo(args.saida, [], info, custo)
        return

    print("Recuperando contextos" + (" (oracle: chunks da tabela-alvo)" if args.oracle else "") + " ...", flush=True)
    recuperados = (
        recuperar_oracle(pendentes) if args.oracle else recuperar_pendentes(pendentes, K, args.orcamento_tokens)
    )
    contador = geracao.ContadorTokens()
    limite_prompt = info["contexto"] - opcoes["max_tokens"]
    rodada: list[dict] = []

    args.saida.parent.mkdir(parents=True, exist_ok=True)
    inicio = time.monotonic()
    with args.saida.open("a", encoding="utf-8") as f:
        for n, (p, t) in enumerate(pendentes, start=1):
            chunks = recuperados[(p["pergunta_id"], t)]
            contexto = geracao.montar_contexto(chunks)
            mensagens = geracao.montar_mensagens(p["pergunta"], contexto)
            n_prompt = contador.contar(mensagens)
            if n_prompt > limite_prompt:
                sys.exit(
                    f"{p['pergunta_id']}/{t.upper()}: prompt estimado em até {n_prompt} tokens não cabe na "
                    f"janela de {info['contexto']} - max_tokens {opcoes['max_tokens']}."
                )
            print(f"[{n}/{len(pendentes)}] {t.upper()} {p['pergunta_id']} ...", end=" ", flush=True)

            saida = gerador.gerar(mensagens)
            registro = {
                "pergunta_id": p["pergunta_id"],
                "conjunto": p["conjunto"],
                "tratamento": t.upper(),
                "pergunta": p["pergunta"],
                "chunk_ids": [c["chunk_id"] for c in chunks],
                "scores": [None if c["score"] is None else round(c["score"], 6) for c in chunks],
                "chunks_documento": [c["documento"] for c in chunks],
                "chunks_paginas": [c["paginas"] for c in chunks],
                "contexto": contexto,
                "resposta": saida["resposta"],
                "abstencao_declarada": saida["resposta"].strip().upper().startswith(
                    geracao.MARCADOR_ABSTENCAO.rstrip(".").upper()
                ),
                "tokens_prompt_estimado": n_prompt,
                "tokens_prompt": saida["tokens_prompt"],
                "tokens_resposta": saida["tokens_resposta"],
                "motivo_fim": saida["motivo_fim"],
                "custo_usd": saida["custo_usd"],
                "duracao_s": saida["duracao_s"],
                **condicao,
                "modelo_resposta": saida["modelo_resposta"],
                "provedor_resposta": saida["provedor_resposta"],
                "id_resposta": saida["id_resposta"],
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
            rodada.append(registro)

            decorrido = time.monotonic() - inicio
            restante = decorrido / n * (len(pendentes) - n)
            marca = " ABSTENÇÃO" if registro["abstencao_declarada"] else ""
            corte = " (resposta cortada em max_tokens)" if saida["motivo_fim"] == "length" else ""
            print(
                f"{saida['duracao_s']}s, {saida['tokens_prompt']}+{saida['tokens_resposta']} tokens"
                f"{marca}{corte} | restante ~{formatar_tempo(restante)}",
                flush=True,
            )

    print(f"\nConcluído: {len(pendentes)} execuções em {formatar_tempo(time.monotonic() - inicio)}. Saída: {args.saida}")
    relatar_custo(args.saida, rodada, info, custo)


if __name__ == "__main__":
    main()
