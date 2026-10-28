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
CUSTO = RAIZ_PROJETO / "results/custo_coleta.json"
K = 5
# Campos que precisam coincidir entre execuções do mesmo arquivo de saída.
CAMPOS_CONDICAO = ("modelo", "modelo_snapshot", "provedor", "opcoes", "prompt_sha256", "k")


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


def somar_uso(registros: list[dict]) -> dict:
    custos = [r.get("custo_usd") for r in registros]
    return {
        "execucoes": len(registros),
        "tokens_entrada": sum(r.get("tokens_prompt") or 0 for r in registros),
        "tokens_saida": sum(r.get("tokens_resposta") or 0 for r in registros),
        "custo_usd_informado": round(sum(c for c in custos if c is not None), 6),
        "execucoes_sem_custo_informado": sum(c is None for c in custos),
    }


def relatar_custo(saida: Path, rodada: list[dict], info: dict) -> None:
    """Soma o uso da rodada e do arquivo inteiro; grava em results/custo_coleta.json."""
    total = somar_uso(carregar_feitas(saida))
    total["custo_usd_tabela"] = round(
        total["tokens_entrada"] * info["preco_entrada_por_token"]
        + total["tokens_saida"] * info["preco_saida_por_token"],
        6,
    )
    da_rodada = somar_uso(rodada)
    CUSTO.write_text(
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
        f"Gravado em {CUSTO.relative_to(RAIZ_PROJETO)}"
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
    parser.add_argument("--saida", type=Path, default=SAIDA_PADRAO)
    args = parser.parse_args()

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
        "k": K,
    }

    PROMPT_DOC.parent.mkdir(parents=True, exist_ok=True)
    PROMPT_DOC.write_text(geracao.documentar_prompt(args.modelo, opcoes, info), encoding="utf-8")

    perguntas = carregar_perguntas()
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
        relatar_custo(args.saida, [], info)
        return

    print("Recuperando contextos ...", flush=True)
    recuperados = recuperar_pendentes(pendentes, K)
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
    relatar_custo(args.saida, rodada, info)


if __name__ == "__main__":
    main()
