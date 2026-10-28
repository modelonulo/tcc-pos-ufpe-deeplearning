"""Geração das respostas: montagem do contexto, prompt e chamada ao modelo gerador.

Gerador: Claude Sonnet 4.5 via OpenRouter, pela API compatível com a da OpenAI
(SDK `openai` com base_url do OpenRouter). A chave vem da variável de ambiente
OPENROUTER_API_KEY, carregada em Python (python-dotenv) do arquivo .env na raiz
do projeto ao importar este módulo; o .env está no .gitignore. O valor do .env
sobrescreve uma variável de mesmo nome exportada no terminal.

Reprodutibilidade:
- temperatura 0 e max_tokens 512;
- provedor fixado em Anthropic, sem fallback para outros provedores
  (o OpenRouter também serve o modelo por Amazon Bedrock e Google Vertex);
- o snapshot do modelo (canonical_slug do catálogo do OpenRouter, ex.:
  anthropic/claude-4.5-sonnet-20250929), o provedor que respondeu e o hash do
  prompt são gravados em cada execução. A resposta da API traz só o apelido
  do modelo, por isso o snapshot vem do catálogo.
Temperatura 0 na API da Anthropic reduz, mas não elimina, a variação entre
chamadas idênticas; a coleta tem uma rodada por pergunta e tratamento.

Contagem de tokens antes do envio: o OpenRouter não tem endpoint de contagem.
Usa-se uma estimativa conservadora (limite superior, 1 token a cada 2
caracteres), comparada à janela do modelo menos max_tokens; a contagem real,
devolvida pela API em cada resposta, também é gravada.
"""

import hashlib
import json
import math
import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
ARQUIVO_ENV = RAIZ_PROJETO / ".env"
_ENV_CARREGADO = load_dotenv(ARQUIVO_ENV, override=True)

URL_API = "https://openrouter.ai/api/v1"
VARIAVEL_CHAVE = "OPENROUTER_API_KEY"
MODELO_GERADOR = "anthropic/claude-sonnet-4.5"
PROVEDOR = "Anthropic"
OPCOES = {
    "temperature": 0,
    "max_tokens": 512,
}
CHARS_POR_TOKEN_MINIMO = 2  # estimativa conservadora: superestima os tokens
MAX_RETRIES_SDK = 6  # o SDK já repete 408/409/429/5xx e falhas de conexão, com espera exponencial
ESPERAS_EXTRAS_S = [30, 60, 120, 240, 480]  # depois de esgotadas as tentativas do SDK
TIMEOUT_S = 300

MARCADOR_ABSTENCAO = "NÃO É POSSÍVEL RESPONDER COM BASE NO CONTEXTO FORNECIDO."

PROMPT_SISTEMA = f"""Você responde perguntas sobre normas regulamentadoras brasileiras de segurança e saúde no trabalho e sobre regulamentos da ANP, usando apenas os trechos de contexto fornecidos.

Regras:
1. Use exclusivamente as informações dos trechos de contexto. Não use conhecimento próprio nem informações de fora do contexto.
2. Se o contexto não permitir responder à pergunta, não deduza, estime, extrapole nem aproxime a resposta. Nesse caso, comece a resposta exatamente com a frase "{MARCADOR_ABSTENCAO}" e, em seguida, explique em uma frase o que falta no contexto.
3. Se o contexto permitir responder, dê a resposta de forma direta e curta, com o valor e a unidade quando houver, e indique o trecho de onde a tirou (por exemplo: [Trecho 2]).
4. Responda em português."""

MODELO_MENSAGEM = """CONTEXTO:

{contexto}

PERGUNTA: {pergunta}"""


class ErroTransitorio(Exception):
    """Falha que vale a pena repetir (resposta vazia ou erro do provedor)."""


def montar_contexto(chunks: list[dict]) -> str:
    """Trechos recuperados, na ordem do ranking, com documento e páginas."""
    partes = []
    for i, c in enumerate(chunks, start=1):
        paginas = c["paginas"]
        if not paginas:
            intervalo = "?"
        elif len(paginas) == 1:
            intervalo = str(paginas[0])
        else:
            intervalo = f"{paginas[0]}-{paginas[-1]}"
        partes.append(f"[Trecho {i}] Documento: {c['documento']} | Páginas: {intervalo}\n{c['texto']}")
    return "\n\n".join(partes)


def montar_mensagens(pergunta: str, contexto: str) -> list[dict]:
    return [
        {"role": "system", "content": PROMPT_SISTEMA},
        {"role": "user", "content": MODELO_MENSAGEM.format(contexto=contexto, pergunta=pergunta)},
    ]


def hash_prompt() -> str:
    """Identifica a versão do prompt (sistema + modelo da mensagem)."""
    return hashlib.sha256((PROMPT_SISTEMA + "\n\x00\n" + MODELO_MENSAGEM).encode("utf-8")).hexdigest()


def documentar_prompt(modelo: str, opcoes: dict, info: dict) -> str:
    """Texto do prompt para a metodologia (gravado em results/)."""
    return f"""# Prompt do gerador

Modelo: `{modelo}` (snapshot `{info['modelo_snapshot']}`), via OpenRouter, provedor `{info['provedor']}` sem fallback
Opções: `{json.dumps(opcoes, ensure_ascii=False)}`
SHA-256 do prompt: `{hash_prompt()}`

A abstenção é declarada pelo próprio modelo, sem classificador externo; a
instrução pede que a resposta comece com o marcador abaixo quando o contexto
não permitir responder:

    {MARCADOR_ABSTENCAO}

## Mensagem de sistema

```text
{PROMPT_SISTEMA}
```

## Mensagem do usuário

`{{contexto}}` recebe os k trechos recuperados, na ordem do ranking, no formato
`[Trecho i] Documento: <doc> | Páginas: <p>` seguido do texto do chunk, com uma
linha em branco entre trechos. `{{pergunta}}` recebe o texto da pergunta.

```text
{MODELO_MENSAGEM}
```
"""


class ContadorTokens:
    """Estimativa conservadora dos tokens do prompt (limite superior)."""

    def contar(self, mensagens: list[dict]) -> int:
        caracteres = sum(len(m["content"]) for m in mensagens)
        return math.ceil(caracteres / CHARS_POR_TOKEN_MINIMO)


class Gerador:
    def __init__(self, modelo: str = MODELO_GERADOR, opcoes: dict | None = None):
        from openai import OpenAI

        chave = os.environ.get(VARIAVEL_CHAVE)
        if not chave:
            raise RuntimeError(
                f"{VARIAVEL_CHAVE} não definida: coloque `{VARIAVEL_CHAVE}=...` no arquivo .env "
                "da raiz do projeto ou exporte a variável no terminal."
            )
        self.modelo = modelo
        self.opcoes = dict(OPCOES if opcoes is None else opcoes)
        self._chave = chave
        self._cliente = OpenAI(api_key=chave, base_url=URL_API, max_retries=MAX_RETRIES_SDK, timeout=TIMEOUT_S)

    def informacoes(self) -> dict:
        """Valida a chave e lê do catálogo o snapshot, a janela e o preço do modelo."""
        try:
            chave = requests.get(
                f"{URL_API}/key", headers={"Authorization": f"Bearer {self._chave}"}, timeout=30
            )
            catalogo = requests.get(f"{URL_API}/models", timeout=30)
        except requests.RequestException as erro:
            raise RuntimeError(f"OpenRouter inacessível: {erro}") from erro
        if chave.status_code == 401:
            origem = f"lida de {ARQUIVO_ENV}" if _ENV_CARREGADO else "exportada no terminal (sem .env)"
            mascarada = f"{self._chave[:12]}…{self._chave[-4:]}" if len(self._chave) > 16 else "(curta demais)"
            raise RuntimeError(f"Chave recusada pelo OpenRouter (HTTP 401): {mascarada}, {origem}.")
        chave.raise_for_status()
        catalogo.raise_for_status()
        modelo = next((m for m in catalogo.json()["data"] if m["id"] == self.modelo), None)
        if modelo is None:
            raise RuntimeError(f"Modelo {self.modelo} não está no catálogo do OpenRouter.")
        precos = modelo.get("pricing", {})
        return {
            "modelo_snapshot": modelo.get("canonical_slug") or modelo["id"],
            "provedor": PROVEDOR,
            "contexto": modelo.get("context_length"),
            "preco_entrada_por_token": float(precos.get("prompt", 0)),
            "preco_saida_por_token": float(precos.get("completion", 0)),
        }

    def _chamar(self, mensagens: list[dict]) -> dict:
        inicio = time.monotonic()
        r = self._cliente.chat.completions.create(
            model=self.modelo,
            messages=mensagens,
            temperature=self.opcoes["temperature"],
            max_tokens=self.opcoes["max_tokens"],
            extra_body={
                "provider": {"order": [PROVEDOR], "allow_fallbacks": False},
                "usage": {"include": True},  # o OpenRouter devolve o custo da chamada
            },
        )
        if not r.choices or r.choices[0].message is None or r.choices[0].message.content is None:
            erro = (r.model_extra or {}).get("error")
            raise ErroTransitorio(f"resposta sem conteúdo do provedor: {erro}")
        extras_uso = (r.usage.model_extra or {}) if r.usage else {}
        return {
            "resposta": r.choices[0].message.content,
            "tokens_prompt": r.usage.prompt_tokens if r.usage else None,
            "tokens_resposta": r.usage.completion_tokens if r.usage else None,
            "custo_usd": extras_uso.get("cost"),
            "motivo_fim": r.choices[0].finish_reason,
            "modelo_resposta": r.model,
            "provedor_resposta": (r.model_extra or {}).get("provider"),
            "id_resposta": r.id,
            "duracao_s": round(time.monotonic() - inicio, 2),
        }

    def gerar(self, mensagens: list[dict]) -> dict:
        """Uma geração, com novas tentativas e espera progressiva em falhas transitórias.

        Rate limit (429), erros 5xx, timeouts e falhas de conexão são repetidos
        primeiro pelo próprio SDK (MAX_RETRIES_SDK, espera exponencial que
        respeita retry-after) e, se persistirem, com as esperas de
        ESPERAS_EXTRAS_S. Erros de requisição (chave, modelo, parâmetros)
        sobem na hora.
        """
        import openai

        transitorios = (
            openai.RateLimitError,
            openai.InternalServerError,
            openai.APIConnectionError,  # inclui APITimeoutError
            ErroTransitorio,
        )
        for tentativa, espera in enumerate([*ESPERAS_EXTRAS_S, None], start=1):
            try:
                return self._chamar(mensagens)
            except transitorios as erro:
                if espera is None:
                    raise
                print(
                    f"\n   falha transitória ({type(erro).__name__}: {erro}); "
                    f"tentativa {tentativa + 1} em {espera}s",
                    flush=True,
                )
                time.sleep(espera)
