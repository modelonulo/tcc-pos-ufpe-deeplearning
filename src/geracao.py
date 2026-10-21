"""Geração das respostas: montagem do contexto, prompt e chamada ao modelo local.

O gerador roda localmente no Ollama (http://localhost:11434), sem API paga.
Modelo padrão: Qwen2.5-7B-Instruct quantizado em Q4_K_M
(tag qwen2.5:7b-instruct-q4_K_M):

- janela nativa de 32k tokens; medidos os 196 prompts reais (k=5), o maior
  tem 6.061 tokens do tokenizador do Qwen (T63-Q1 em T2), e num_ctx=8192
  comporta esse prompt mais a resposta;
- bom desempenho em português e em seguir instruções;
- cabe em 16 GB de memória unificada (~4,7 GB de pesos + cache da janela).

Reprodutibilidade: temperatura 0 (decodificação gulosa), semente fixa, janela
(num_ctx) e limite de resposta (num_predict) explícitos, e o digest do modelo,
a versão do Ollama e o hash do prompt gravados em cada execução. A janela é
fixada porque o padrão do Ollama é pequeno e ele trunca a entrada sem avisar;
antes de cada chamada, o prompt é contado com o tokenizador do modelo e a
execução é interrompida se não couber.
"""

import hashlib
import json

import requests

URL_OLLAMA = "http://localhost:11434"
MODELO_GERADOR = "qwen2.5:7b-instruct-q4_K_M"
TOKENIZADOR_HF = "Qwen/Qwen2.5-7B-Instruct"  # mesmo vocabulário do GGUF, para contar tokens
OPCOES = {
    "temperature": 0,
    "seed": 42,
    "num_ctx": 8192,
    "num_predict": 512,
}
TIMEOUT_S = 900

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


def documentar_prompt(modelo: str, opcoes: dict, digest: str | None, versao_ollama: str | None) -> str:
    """Texto do prompt para a metodologia (gravado em results/)."""
    return f"""# Prompt do gerador

Modelo: `{modelo}` (digest `{digest}`), Ollama {versao_ollama}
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
    """Conta os tokens do prompt como o modelo os verá (com o template de chat)."""

    def __init__(self, tokenizador: str = TOKENIZADOR_HF):
        from transformers import AutoTokenizer

        self._tok = AutoTokenizer.from_pretrained(tokenizador)

    def contar(self, mensagens: list[dict]) -> int:
        texto = self._tok.apply_chat_template(mensagens, tokenize=False, add_generation_prompt=True)
        return len(self._tok.encode(texto, add_special_tokens=False))


class GeradorOllama:
    def __init__(self, modelo: str = MODELO_GERADOR, url: str = URL_OLLAMA, opcoes: dict | None = None):
        self.modelo = modelo
        self.url = url.rstrip("/")
        self.opcoes = dict(OPCOES if opcoes is None else opcoes)

    def informacoes(self) -> dict:
        """Versão do Ollama e digest do modelo; falha com instrução se indisponível."""
        try:
            versao = requests.get(f"{self.url}/api/version", timeout=10).json().get("version")
            modelos = requests.get(f"{self.url}/api/tags", timeout=10).json().get("models", [])
        except requests.RequestException as erro:
            raise RuntimeError(
                f"Ollama não responde em {self.url}. Instale (brew install ollama) e rode `ollama serve`."
            ) from erro
        digest = next((m.get("digest") for m in modelos if m.get("name") == self.modelo), None)
        if digest is None:
            raise RuntimeError(f"Modelo {self.modelo} não encontrado no Ollama. Rode: ollama pull {self.modelo}")
        return {"versao_ollama": versao, "digest": digest}

    def gerar(self, mensagens: list[dict]) -> dict:
        resposta = requests.post(
            f"{self.url}/api/chat",
            json={
                "model": self.modelo,
                "messages": mensagens,
                "stream": False,
                "options": self.opcoes,
                "keep_alive": "30m",
            },
            timeout=TIMEOUT_S,
        )
        resposta.raise_for_status()
        dados = resposta.json()
        return {
            "resposta": dados["message"]["content"],
            "tokens_prompt": dados.get("prompt_eval_count"),
            "tokens_resposta": dados.get("eval_count"),
            "motivo_fim": dados.get("done_reason"),
            "duracao_s": round(dados.get("total_duration", 0) / 1e9, 2),
        }
