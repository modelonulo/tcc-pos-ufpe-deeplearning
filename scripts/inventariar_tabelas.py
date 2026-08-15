# Passo 2 — Inventário de tabelas do corpus.
 
# Extrai cada tabela detectada pelo pdfplumber (1 linha por tabela no CSV),
# com amostra do conteúdo e uma flag heurística de "possível continuação"
# da tabela anterior , para unir na revisao.

import csv
import sys
from pathlib import Path

import pdfplumber

# Amostra: quantos caracteres por célula e quantas células por linha
MAX_CELL = 40
MAX_CELLS = 5
# Heurística de continuação: tabela que começa no topo da página
TOPO_PAGINA_PTS = 120  # distância do topo, em pontos (~4 cm)
TOL_LARGURA = 15       # tolerância p/ considerar "mesma largura", em pontos


def amostra(linha: list) -> str:
    """Compacta uma linha da tabela em texto curto para o CSV."""
    if not linha:
        return ""
    celulas = [
        (str(c).replace("\n", " ").strip()[:MAX_CELL] if c else "·")
        for c in linha[:MAX_CELLS]
    ]
    sufixo = " …" if len(linha) > MAX_CELLS else ""
    return " | ".join(celulas) + sufixo


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/raw/corpus")
    pdfs = sorted(folder.glob("*.pdf"), key=lambda p: p.name.lower())
    if not pdfs:
        sys.exit(f"Nenhum PDF encontrado em: {folder.resolve()}")

    rows = []
    seq = 0
    for pdf_path in pdfs:
        anterior = None  # info da última tabela vista NO MESMO DOCUMENTO
        try:
            with pdfplumber.open(pdf_path) as pdf:
                for page in pdf.pages:
                    tables = page.find_tables()
                    for t in tables:
                        seq += 1
                        dados = t.extract()
                        n_linhas = len(dados)
                        n_cols = max((len(l) for l in dados), default=0)
                        x0, top, x1, _ = t.bbox
                        largura = x1 - x0

                        # Heurística: continuação se (a) é a 1ª tabela da página,
                        # (b) começa perto do topo, (c) a tabela anterior do mesmo
                        # doc terminou em página anterior com largura parecida.
                        continua = ""
                        if (
                            anterior is not None
                            and t is tables[0]
                            and top < TOPO_PAGINA_PTS
                            and page.page_number == anterior["pagina"] + 1
                            and abs(largura - anterior["largura"]) < TOL_LARGURA
                        ):
                            continua = f"talvez continuacao de T{anterior['seq']:03d}"

                        rows.append({
                            "tabela_id": f"T{seq:03d}",
                            "arquivo": pdf_path.name,
                            "pagina": page.page_number,
                            "n_linhas": n_linhas,
                            "n_colunas": n_cols,
                            "possivel_continuacao": continua,
                            "cabecalho_amostra": amostra(dados[0] if dados else []),
                            "primeira_linha_dados": amostra(dados[1] if n_linhas > 1 else []),
                            "valida": "",
                            "fundir_com": "",
                            "titulo": "",
                            "observacao": "",
                        })
                        anterior = {
                            "seq": seq,
                            "pagina": page.page_number,
                            "largura": largura,
                        }
            print(f"OK  {pdf_path.name}")
        except Exception as e:
            print(f"ERRO em {pdf_path.name}: {e}")

    campos = [
        "tabela_id", "arquivo", "pagina", "n_linhas", "n_colunas",
        "possivel_continuacao", "cabecalho_amostra", "primeira_linha_dados",
        "valida", "fundir_com", "titulo", "observacao",
    ]
    if not rows:
        sys.exit(
            "\nNenhuma tabela detectada e/ou todos os PDFs falharam — "
            "CSV não gerado. Veja as mensagens de ERRO acima."
        )
    out = folder / "inventario_tabelas.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=campos)
        writer.writeheader()
        writer.writerows(rows)

    n_cont = sum(1 for r in rows if r["possivel_continuacao"])
    print(f"\nGerado: {out}")
    print(f"Total: {len(rows)} tabelas candidatas em {len(pdfs)} documentos.")
    print(f"Sinalizadas como possível continuação: {n_cont} (revisar coluna 'fundir_com').")
    print("\nRevisão manual — preencher no CSV, com o PDF aberto na página indicada:")
    print("  valida      = sim | nao")
    print("  fundir_com  = tabela_id da tabela-mãe (se for continuação)")
    print("  titulo      = nome curto (só p/ linhas 'sim' que não são continuação)")
    print("  observacao  = livre (ex.: celulas mescladas, cabecalho ausente)")


if __name__ == "__main__":
    main()