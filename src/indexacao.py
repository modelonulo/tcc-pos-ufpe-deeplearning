"""Embeddings e índices vetoriais em disco, um por tratamento.

Cada índice fica em data/processed/indices/{t0,t1,t2,t3}/:

- vetores.npy: matriz float32 (n_chunks x 1024), normalizada em L2, na mesma
  ordem de chunks.jsonl. A similaridade é o produto interno (= cosseno).
- chunks.jsonl: metadados de cada chunk, incluindo o texto que vai ao modelo.
- meta.json: modelo, prefixos, dimensão e data de construção.

Embeddings densos do BAAI/bge-m3 (pooling CLS, normalizados). O bge-m3 não usa
prefixo nem instrução, em consultas ou trechos; os prefixos ficam vazios e são
registrados no meta.json. A entrada do modelo vai até 8192 tokens, contando os
tokens especiais; um chunk mais longo teria só o início embutido.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
INDICES_DIR = RAIZ_PROJETO / "data/processed/indices"

MODELO_EMBEDDINGS = "BAAI/bge-m3"
PREFIXO_PASSAGEM = ""
PREFIXO_CONSULTA = ""
MAX_TOKENS_MODELO = 8192


def dispositivo() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def carregar_modelo(modelo: str = MODELO_EMBEDDINGS):
    from sentence_transformers import SentenceTransformer

    m = SentenceTransformer(modelo, device=dispositivo())
    m.max_seq_length = MAX_TOKENS_MODELO
    return m


def embutir_passagens(modelo, textos: list[str], batch_size: int = 8) -> np.ndarray:
    vetores = modelo.encode(
        [PREFIXO_PASSAGEM + t for t in textos],
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=True,
        convert_to_numpy=True,
    )
    return vetores.astype(np.float32)


def embutir_consultas(modelo, perguntas: list[str]) -> np.ndarray:
    vetores = modelo.encode(
        [PREFIXO_CONSULTA + p for p in perguntas],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    return vetores.astype(np.float32)


def diretorio_indice(tratamento: str) -> Path:
    return INDICES_DIR / tratamento.lower()


def gravar_indice(tratamento: str, chunks: list[dict], vetores: np.ndarray, extra: dict | None = None) -> Path:
    if len(chunks) != len(vetores):
        raise ValueError("chunks e vetores com tamanhos diferentes")
    destino = diretorio_indice(tratamento)
    destino.mkdir(parents=True, exist_ok=True)
    np.save(destino / "vetores.npy", vetores)
    with (destino / "chunks.jsonl").open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    meta = {
        "tratamento": tratamento.upper(),
        "modelo": MODELO_EMBEDDINGS,
        "prefixo_passagem": PREFIXO_PASSAGEM,
        "prefixo_consulta": PREFIXO_CONSULTA,
        "similaridade": "produto interno de vetores normalizados (cosseno)",
        "dimensao": int(vetores.shape[1]),
        "n_chunks": len(chunks),
        "construido_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **(extra or {}),
    }
    (destino / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino


def carregar_indice(tratamento: str) -> tuple[np.ndarray, list[dict], dict]:
    origem = diretorio_indice(tratamento)
    if not (origem / "vetores.npy").exists():
        raise FileNotFoundError(
            f"Índice {tratamento} não encontrado em {origem}. Rode scripts/construir_indices.py."
        )
    vetores = np.load(origem / "vetores.npy")
    with (origem / "chunks.jsonl").open(encoding="utf-8") as f:
        chunks = [json.loads(linha) for linha in f]
    meta = json.loads((origem / "meta.json").read_text(encoding="utf-8"))
    return vetores, chunks, meta


def buscar(vetores: np.ndarray, consulta: np.ndarray, k: int = 5) -> list[tuple[int, float]]:
    """(posição, score) dos k chunks mais similares, em ordem decrescente."""
    scores = vetores @ consulta
    k = min(k, len(scores))
    topo = np.argpartition(-scores, k - 1)[:k]
    topo = topo[np.argsort(-scores[topo], kind="stable")]
    return [(int(i), float(scores[i])) for i in topo]


def buscar_por_orcamento(
    vetores: np.ndarray, consulta: np.ndarray, n_tokens: list[int], orcamento: int
) -> list[tuple[int, float]]:
    """(posição, score) dos chunks selecionados por orçamento de tokens.

    Percorre todos os chunks em ordem decrescente de similaridade e seleciona
    cada um que caiba no espaço restante; um chunk que não cabe é descartado e
    a seleção continua com o próximo, até o fim do ranking. `n_tokens` é o
    tamanho de cada chunk (campo n_tokens de chunks.jsonl), na ordem de
    `vetores`.
    """
    scores = vetores @ consulta
    ordem = np.argsort(-scores, kind="stable")
    selecionados, restante = [], orcamento
    for i in ordem:
        if n_tokens[i] <= restante:
            selecionados.append((int(i), float(scores[i])))
            restante -= n_tokens[i]
    return selecionados

