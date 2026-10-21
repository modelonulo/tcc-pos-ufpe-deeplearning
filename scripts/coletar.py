"""Executa a coleta: 49 perguntas x 4 tratamentos, uma rodada (196 execuções).

Para cada execução: recupera os k=5 chunks do índice do tratamento, monta o
contexto, envia ao gerador local (Ollama) e grava uma linha em
results/respostas.jsonl com pergunta, chunks, scores, contexto inteiro,
resposta e metadados de reprodutibilidade.

Retomada: execuções já gravadas (par pergunta_id x tratamento) não são
repetidas; basta rodar o mesmo comando de novo. Para não misturar condições,
a coleta é recusada se o arquivo existente tiver sido gerado com outro modelo,
outras opções ou outro prompt.

Antes de rodar:
    brew install ollama && ollama serve        # em outro terminal
    ollama pull qwen2.5:7b-instruct-q4_K_M

Rodar:
    python scripts/coletar.py --limite 4       # teste com 4 execuções
    python scripts/coletar.py                  # rodada completa (retoma do ponto)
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

from src import geracao, indexacao  # noqa: E402

TRATAMENTOS = ["t0", "t1", "t2", "t3"]
ARQUIVOS_PERGUNTAS = {
    "respondivel": RAIZ_PROJETO / "eval_set/perguntas.jsonl",
    "nao_respondivel": RAIZ_PROJETO / "eval_set/perguntas_nao_respondiveis.jsonl",
}
SAIDA_PADRAO = RAIZ_PROJETO / "results/respostas.jsonl"
PROMPT_DOC = RAIZ_PROJETO / "results/prompt_gerador.md"
K = 5
TENTATIVAS = 3
# Campos que precisam coincidir entre execuções do mesmo arquivo de saída.
CAMPOS_CONDICAO = ("modelo", "modelo_digest", "opcoes", "prompt_sha256", "k")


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
    for r in feitas:
        diferentes = [c for c in CAMPOS_CONDICAO if r.get(c) != condicao[c]]
        if diferentes:
            sys.exit(
                f"{r['pergunta_id']}/{r['tratamento']} foi gravada com outra condição "
                f"({', '.join(diferentes)}). Use outro --saida ou remova o arquivo."
            )


def recuperar_pendentes(pendentes: list[tuple[dict, str]], k: int) -> dict[tuple[str, str], list[dict]]:
    """Top-k de cada execução pendente; libera o modelo de embeddings ao final."""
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
            recuperados[(p["pergunta_id"], t)] = [
                {**chunks[i], "score": score} for i, score in indexacao.buscar(matriz, vetores[p["pergunta_id"]], k)
            ]
    del modelo
    try:
        import torch

        if torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass
    return recuperados


def gerar_com_tentativas(gerador: geracao.GeradorOllama, mensagens: list[dict]) -> dict:
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            return gerador.gerar(mensagens)
        except Exception as erro:  # rede, timeout, erro do servidor
            if tentativa == TENTATIVAS:
                raise
            print(f"   erro ({erro}); nova tentativa em {5 * tentativa}s", flush=True)
            time.sleep(5 * tentativa)


def formatar_tempo(segundos: float) -> str:
    m, s = divmod(int(segundos), 60)
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m{s:02d}s"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limite", type=int, help="executa no máximo N execuções pendentes (teste)")
    parser.add_argument("--tratamentos", nargs="+", choices=TRATAMENTOS, default=TRATAMENTOS, type=str.lower)
    parser.add_argument("--modelo", default=geracao.MODELO_GERADOR)
    parser.add_argument("--tokenizador", default=geracao.TOKENIZADOR_HF, help="tokenizador HF do modelo, para contar o prompt")
    parser.add_argument("--url", default=geracao.URL_OLLAMA)
    parser.add_argument("--num-ctx", type=int, default=geracao.OPCOES["num_ctx"])
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    args = parser.parse_args()

    opcoes = {**geracao.OPCOES, "num_ctx": args.num_ctx}
    gerador = geracao.GeradorOllama(args.modelo, args.url, opcoes)
    try:
        info = gerador.informacoes()
    except RuntimeError as erro:
        sys.exit(str(erro))
    condicao = {
        "modelo": args.modelo,
        "modelo_digest": info["digest"],
        "opcoes": opcoes,
        "prompt_sha256": geracao.hash_prompt(),
        "k": K,
    }

    PROMPT_DOC.parent.mkdir(parents=True, exist_ok=True)
    PROMPT_DOC.write_text(
        geracao.documentar_prompt(args.modelo, opcoes, info["digest"], info["versao_ollama"]), encoding="utf-8"
    )

    perguntas = carregar_perguntas()
    feitas = carregar_feitas(args.saida)
    verificar_condicao(feitas, condicao)
    concluidas = {(r["pergunta_id"], r["tratamento"]) for r in feitas}
    # ordem: pergunta por pergunta, nos quatro tratamentos (um teste com
    # --limite 4 cobre os quatro índices)
    todas = [(p, t) for p in perguntas for t in args.tratamentos]
    pendentes = [(p, t) for p, t in todas if (p["pergunta_id"], t.upper()) not in concluidas]
    print(
        f"Modelo {args.modelo} ({info['digest'][:12]}), Ollama {info['versao_ollama']}, num_ctx={opcoes['num_ctx']}\n"
        f"Prompt documentado em {PROMPT_DOC.relative_to(RAIZ_PROJETO)}\n"
        f"Execuções: {len(todas)} no total, {len(todas) - len(pendentes)} já gravadas, {len(pendentes)} pendentes"
    )
    if args.limite is not None:
        pendentes = pendentes[: args.limite]
        print(f"--limite {args.limite}: executando {len(pendentes)}")
    if not pendentes:
        print("Nada a fazer.")
        return

    print("Recuperando contextos ...", flush=True)
    recuperados = recuperar_pendentes(pendentes, K)
    contador = geracao.ContadorTokens(args.tokenizador)
    limite_prompt = opcoes["num_ctx"] - opcoes["num_predict"]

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
                    f"{p['pergunta_id']}/{t.upper()}: prompt de {n_prompt} tokens não cabe em "
                    f"num_ctx={opcoes['num_ctx']} - num_predict={opcoes['num_predict']}. Aumente --num-ctx."
                )
            print(f"[{n}/{len(pendentes)}] {t.upper()} {p['pergunta_id']} ({n_prompt} tokens de prompt) ...", end=" ", flush=True)

            saida = gerar_com_tentativas(gerador, mensagens)
            registro = {
                "pergunta_id": p["pergunta_id"],
                "conjunto": p["conjunto"],
                "tratamento": t.upper(),
                "pergunta": p["pergunta"],
                "chunk_ids": [c["chunk_id"] for c in chunks],
                "scores": [round(c["score"], 6) for c in chunks],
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
                "duracao_s": saida["duracao_s"],
                **condicao,
                "versao_ollama": info["versao_ollama"],
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

            decorrido = time.monotonic() - inicio
            restante = decorrido / n * (len(pendentes) - n)
            marca = " ABSTENÇÃO" if registro["abstencao_declarada"] else ""
            corte = " (resposta cortada em num_predict)" if saida["motivo_fim"] == "length" else ""
            print(f"{saida['duracao_s']}s{marca}{corte} | restante ~{formatar_tempo(restante)}", flush=True)

    print(f"\nConcluído: {len(pendentes)} execuções em {formatar_tempo(time.monotonic() - inicio)}. Saída: {args.saida}")


if __name__ == "__main__":
    main()
