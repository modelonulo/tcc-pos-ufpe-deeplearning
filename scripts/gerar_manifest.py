#!/usr/bin/env python3
"""
Gera o manifest do corpus (corpus_manifest.csv + corpus_manifest.md)
a partir de uma pasta de PDFs.

Uso (a partir da raiz do projeto):
    pip install pypdf pdfplumber tiktoken
    python scripts/gerar_manifest.py data/raw/corpus

Campos automáticos: arquivo, paginas, tabelas, tokens_estimados,
tamanho_bytes, sha256, modificado_em
Campos manuais (preencher depois no CSV): versao_norma, fonte_download, data_acesso
"""

import csv
import hashlib
import sys
from datetime import datetime, date
from pathlib import Path

import pdfplumber
import tiktoken
from pypdf import PdfReader

ENCODING = tiktoken.get_encoding("cl100k_base")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def page_count(path: Path) -> int | str:
    try:
        return len(PdfReader(path).pages)
    except Exception as e:
        return f"ERRO: {e}"


def table_and_token_counts(path: Path) -> tuple[int | str, int | str]:
    """Conta tabelas (pdfplumber) e estima tokens (tiktoken) a partir do texto extraído."""
    try:
        tabelas = 0
        tokens = 0
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                tabelas += len(page.find_tables())
                texto = page.extract_text() or ""
                tokens += len(ENCODING.encode(texto))
        return tabelas, tokens
    except Exception as e:
        return f"ERRO: {e}", f"ERRO: {e}"


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/raw/corpus")
    pdfs = sorted(folder.glob("*.pdf"), key=lambda p: p.name.lower())
    if not pdfs:
        sys.exit(f"Nenhum PDF encontrado em: {folder.resolve()}")

    rows = []
    for pdf in pdfs:
        stat = pdf.stat()
        tabelas, tokens = table_and_token_counts(pdf)
        rows.append({
            "arquivo": pdf.name,
            "paginas": page_count(pdf),
            "tabelas": tabelas,
            "tokens_estimados": tokens,
            "tamanho_bytes": stat.st_size,
            "sha256": sha256_of(pdf),
            "modificado_em": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "versao_norma": "",       # preencher: ex. "Portaria MTP nº 4.219/2022"
            "fonte_download": "",     # preencher: URL oficial
            "data_acesso": "",        # preencher: AAAA-MM-DD
        })
        print(f"OK  {pdf.name}  ({rows[-1]['paginas']} pág., {rows[-1]['tabelas']} tabelas, {rows[-1]['tokens_estimados']} tokens)")

    # CSV
    csv_path = folder / "corpus_manifest.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    # Markdown (tabela pronta para o TCC)
    md_path = folder / "corpus_manifest.md"
    total_pages = sum(r["paginas"] for r in rows if isinstance(r["paginas"], int))
    total_tabelas = sum(r["tabelas"] for r in rows if isinstance(r["tabelas"], int))
    total_tokens = sum(r["tokens_estimados"] for r in rows if isinstance(r["tokens_estimados"], int))
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# Manifest do corpus — gerado em {date.today().isoformat()}\n\n")
        f.write("| Arquivo | Páginas | Tabelas | Tokens estimados | Tamanho (KB) | SHA-256 (12 primeiros) | Versão da norma | Fonte | Data de acesso |\n")
        f.write("|---|---|---|---|---|---|---|---|---|\n")
        for r in rows:
            kb = round(r["tamanho_bytes"] / 1024)
            f.write(f"| {r['arquivo']} | {r['paginas']} | {r['tabelas']} | {r['tokens_estimados']} | {kb} | `{r['sha256'][:12]}` | | | |\n")
        f.write(f"\n**Total: {len(rows)} documentos, {total_pages} páginas, {total_tabelas} tabelas, {total_tokens} tokens estimados.**\n")

    print(f"\nGerados:\n  {csv_path}\n  {md_path}")
    print(f"Total: {len(rows)} documentos, {total_pages} páginas, {total_tabelas} tabelas, {total_tokens} tokens estimados.")
    print("Agora preencha manualmente: versao_norma, fonte_download, data_acesso.")


if __name__ == "__main__":
    main()
