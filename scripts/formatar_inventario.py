import csv
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ABREV = {
    "NR 04": "NR04", "NR 05": "NR05", "NR 13": "NR13", "NR 15": "NR15",
    "NR 16": "NR16", "NR 6": "NR06", "NR 7": "NR07",
    "regulamento_sgso": "SGSO-Reg", "Resolucao-43": "SGSO-Res",
}


def abrev(nome: str) -> str:
    for chave, curto in ABREV.items():
        if nome.startswith(chave):
            return curto
    return nome[:12]


def faixa(a: int, b: int):
    return [f"T{i:03d}" for i in range(a, b + 1)]


# ---------------------------------------------------------------------------
# PRÉ-CLASSIFICAÇÃO SUGERIDA (conferir no PDF antes de aceitar)
# id -> (valida, fundir_com, titulo, observacao)
# ---------------------------------------------------------------------------
PRE: dict[str, tuple[str, str, str, str]] = {}

def marcar(ids, valida="", fundir="", titulo="", obs=""):
    for i in ids:
        PRE[i] = (valida, fundir, titulo, obs)

# --- NR04 ---
marcar(["T001"], "sim", "", "NR-04 Anexo I - CNAE x Grau de Risco",
       "tabela unica de 25 paginas; T002-T025 sao continuacoes")
marcar(faixa(2, 25), "sim", "T001", "", "continuacao do Anexo I (CNAE)")
marcar(["T026"], "sim", "", "NR-04 Anexo II - Dimensionamento do SESMT",
       "celulas mescladas na coluna grau de risco; conferir se continua em outra pagina")
# --- NR05 ---
marcar(["T027", "T028"], "nao", "", "", "capa: lista de portarias (falso positivo)")
marcar(["T029"], "sim", "", "NR-05 Quadro I - Dimensionamento da CIPA",
       "quadro largo (16 col.) - conferir se saiu completo")
# --- NR13 ---
marcar(["T030"], "sim", "", "NR-13 - Categorias (classe de fluido x potencial de risco)")
marcar(["T031"], "sim", "", "NR-13 - Prazos de inspecao (com/sem SPIE)")
# --- NR15 ---
marcar(["T032"], "sim", "", "NR-15 Anexo 1 - Limites de ruido continuo",
       "EXTRACAO DEGRADADA: valores amassados em celula unica - otimo exemplo p/ discussao")
marcar(["T033"], "sim", "", "NR-15 Anexo 3 - IBUTG maximo x taxa metabolica")
marcar(["T034"], "sim", "T033", "", "continuacao")
marcar(["T035"], "sim", "", "NR-15 Anexo 3 - Taxas metabolicas por atividade")
marcar(["T036", "T037"], "sim", "T035", "", "continuacao")
marcar(["T038"], "sim", "", "NR-15 - Limites de tolerancia de contaminantes (pag.12)",
       "conferir a qual anexo pertence")
marcar(faixa(39, 41), "nao", "", "", "Anexo 6: cartao de emergencia / formulario, nao e tabela de dados")
marcar(["T042"], "sim", "", "NR-15 Anexo 6 - Descompressao: periodo de trabalho")
marcar(["T043"], "sim", "", "NR-15 Anexo 6 - Tabela de descompressao (pag.15)",
       "serie de tabelas parecidas; conferir numeracao da tabela no PDF")
marcar(["T044"], "sim", "T043", "", "continuacao")
marcar(["T045", "T046"], "sim", "", "", "CONFERIR: duas deteccoes identicas na mesma pagina - duplicata?")
marcar(faixa(47, 49), "sim", "", "", "tabelas de descompressao - conferir numeracao no PDF")
marcar(["T050"], "sim", "T049", "", "continuacao")
marcar(faixa(51, 54), "sim", "", "", "tabelas de descompressao - conferir numeracao no PDF")
marcar(["T055"], "sim", "T054", "", "continuacao")
marcar(["T056", "T057"], "sim", "", "", "tabelas de descompressao - conferir numeracao no PDF")
marcar(["T058"], "sim", "T057", "", "continuacao")
marcar(["T059", "T060"], "sim", "", "", "tabelas de descompressao - conferir numeracao no PDF")
marcar(["T061"], "sim", "", "NR-15 - Testes de equipamentos (camaras hiperbaricas)")
marcar(faixa(62, 73), "sim", "", "",
       "tabelas de mergulho; EXTRACAO DEGRADADA (2 linhas c/ dados amassados) - conferir titulo no PDF")
marcar(["T074"], "sim", "", "NR-15 Anexo 6 - Sinais e sintomas de doenca descompressiva")
marcar(faixa(75, 85), "nao", "", "", "caixas SIM/NAO de fluxograma, nao e tabela")
marcar(["T086"], "sim", "", "NR-15 Anexo 6 - Indice das tabelas de tratamento")
marcar(faixa(87, 91), "sim", "", "",
       "tabelas de tratamento c/ oxigenio; degradadas; conferir numero da tabela no PDF")
marcar(["T092"], "sim", "", "", "flag de continuacao, mas provavelmente tabela de tratamento DISTINTA - conferir")
marcar(["T093"], "sim", "", "", "flag de continuacao, mas provavelmente tabela de tratamento DISTINTA - conferir")
marcar(["T094"], "sim", "", "NR-15 Anexo 11 Quadro 2 - Fatores de desvio")
marcar(["T095"], "sim", "", "NR-15 Anexo 11 Quadro 1 - Limites de tolerancia de agentes quimicos",
       "TABELA MAIS VALIOSA p/ Familia A; T096-T101 sao continuacoes")
marcar(faixa(96, 99), "sim", "T095", "", "continuacao do Quadro 1")
marcar(["T100"], "sim", "T095", "", "continuacao NAO flagada automaticamente - conferir")
marcar(["T101"], "sim", "T095", "", "continuacao do Quadro 1")
marcar(["T102"], "sim", "", "NR-15 Anexo 12 - Asbesto: produtos e utilizacao")
marcar(["T103"], "sim", "", "NR-15 - Seletor de particulas (% de passagem)")
marcar(["T104"], "sim", "", "NR-15 - Quadro-resumo: anexos x percentual de insalubridade")
marcar(["T105"], "sim", "T104", "", "continuacao")
# --- NR16 ---
marcar(["T106"], "sim", "", "NR-16 Anexo 1 - Explosivos: atividades e adicional")
marcar(["T107"], "sim", "", "NR-16 Anexo 1 - Distancias: armazenamento",
       "EXTRACAO DEGRADADA: faixas amassadas em celula unica")
marcar(["T108"], "sim", "", "NR-16 Anexo 1 - Distancias (2o quadro)",
       "EXTRACAO DEGRADADA: faixas amassadas em celula unica")
marcar(["T109"], "", "", "", "CONFERIR: so o cabecalho foi detectado, dados ausentes (provavel Quadro 3/4)")
marcar(["T110"], "sim", "", "NR-16 Anexo 2 - Inflamaveis: atividades e adicional")
marcar(["T111"], "sim", "T110", "", "continuacao")
marcar(["T112"], "", "", "", "CONFERIR: so cabecalho (ATIVIDADE|AREA DE RISCO), dados ausentes")
marcar(["T113"], "sim", "", "NR-16 - Capacidade maxima de embalagens de liquidos inflamaveis")
marcar(["T114"], "sim", "T113", "", "continuacao")
marcar(["T115"], "sim", "", "NR-16 - Embalagens compostas")
marcar(["T116"], "sim", "T115", "", "continuacao")
marcar(["T117"], "sim", "", "NR-16 Anexo 3 - Seguranca pessoal/patrimonial: atividades")
marcar(["T118"], "sim", "T117", "", "continuacao")
marcar(["T119"], "sim", "", "NR-16 Anexo 4 - Energia eletrica: atividades x areas de risco")
marcar(["T120"], "sim", "T119", "", "continuacao")
marcar(faixa(121, 123), "", "", "",
       "CONFERIR: fragmentos de 1 coluna - provavel estilhaco da tabela SEP (fundir c/ T119 ou descartar)")
marcar(["T124"], "sim", "", "NR-16 Anexo (*) - Radiacoes ionizantes: atividades x areas de risco")
marcar(faixa(125, 128), "sim", "T124", "", "continuacao")
# --- NR06 / NR07 ---
marcar(["T129", "T130", "T131"], "nao", "", "", "capa: lista de portarias (falso positivo)")
marcar(["T132"], "sim", "", "NR-07 - Indicadores biologicos (IBE/EE)")
marcar(faixa(133, 137), "sim", "T132", "", "continuacao")
marcar(["T138"], "sim", "", "NR-07 - Indicadores biologicos (IBE/SC)",
       "tabela nova apesar de na mesma pagina da anterior")
marcar(["T139"], "sim", "T138", "", "continuacao")
marcar(["T140"], "sim", "", "NR-07 - Periodicidade de RX (pag.24)")
marcar(["T141"], "sim", "", "NR-07 - Periodicidade de RX (pag.25)", "conferir se e distinta de T140")
marcar(["T142"], "sim", "", "NR-07 Anexo IV - Descompressao: Tabela 1")
marcar(["T143"], "sim", "", "NR-07 Anexo IV - Descompressao: Tabela 2",
       "flag de continuacao, mas cabecalho indica TABELA 2 - distinta")
marcar(["T144"], "sim", "", "NR-07 Anexo IV - Descompressao: Tabela 9",
       "flag de continuacao, mas cabecalho indica TABELA 9 - distinta")
marcar(["T145"], "sim", "", "NR-07 Anexo IV - Descompressao: Tabela 14",
       "MISTA: contem fim da tabela anterior + inicio da Tabela 14 - conferir e dividir")
# --- SGSO ---
marcar(faixa(146, 188), "nao", "", "", "formulario vazio dos Anexos do SGSO (DUM/RIC), sem dados")

# ---------------------------------------------------------------------------

VERDE = PatternFill("solid", start_color="E2EFDA")
CINZA = PatternFill("solid", start_color="D9D9D9")
AMARELO = PatternFill("solid", start_color="FFF2CC")
AZUL = PatternFill("solid", start_color="DDEBF7")

LARGURAS = {  # por nome de coluna
    "tabela_id": 9, "arquivo": 10, "pagina": 7, "n_linhas": 8, "n_colunas": 9,
    "possivel_continuacao": 22, "cabecalho_amostra": 45, "primeira_linha_dados": 45,
    "valida": 8, "fundir_com": 10, "titulo": 52, "observacao": 60,
}


def main() -> None:
    csv_path = Path(sys.argv[1] if len(sys.argv) > 1 else "data/raw/corpus/inventario_tabelas.csv")
    if not csv_path.exists():
        sys.exit(f"Nao encontrei: {csv_path.resolve()}")

    with open(csv_path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("CSV vazio.")

    wb = Workbook()

    # --- aba de legenda/instrucoes ---
    leg = wb.active
    leg.title = "LEIA-ME"
    leg.column_dimensions["A"].width = 100
    instrucoes = [
        "REVISAO DO INVENTARIO DE TABELAS - instrucoes",
        "",
        "A aba 'inventario' vem PRE-CLASSIFICADA por sugestao automatica. CONFIRA no PDF antes de aceitar.",
        "Edite apenas as 4 colunas azuis: valida, fundir_com, titulo, observacao.",
        "",
        "valida     = sim | nao (dropdown). 'nao' = formulario vazio, capa, fluxograma, falso positivo.",
        "fundir_com = ID da tabela-mae quando esta linha e continuacao (ex.: T001). Continuacoes nao levam titulo.",
        "titulo     = nome curto, so p/ linhas 'sim' que NAO sao continuacao.",
        "observacao = livre (ex.: celulas mescladas, extracao degradada, cabecalho ausente).",
        "",
        "Cores: VERDE = sugerido 'sim' | CINZA = sugerido 'nao' | AMARELO = CONFERIR no PDF (valida em branco).",
        "Priorize a revisao das linhas AMARELAS e das observacoes com 'conferir'.",
        "",
        "Abreviacoes de arquivo: NR04, NR05, NR06, NR07, NR13, NR15, NR16, SGSO-Reg (regulamento), SGSO-Res (resolucao).",
        "Ao final: numero de tabelas logicas = linhas 'sim' SEM fundir_com preenchido.",
    ]
    for i, txt in enumerate(instrucoes, start=1):
        c = leg.cell(row=i, column=1, value=txt)
        c.font = Font(name="Arial", size=11, bold=(i == 1))
        c.alignment = Alignment(wrap_text=True, vertical="top")

    # --- aba principal ---
    ws = wb.create_sheet("inventario")
    campos = list(rows[0].keys())
    for j, campo in enumerate(campos, start=1):
        c = ws.cell(row=1, column=j, value=campo)
        c.font = Font(name="Arial", size=10, bold=True)
        c.fill = AZUL if campo in ("valida", "fundir_com", "titulo", "observacao") else PatternFill()
        ws.column_dimensions[get_column_letter(j)].width = LARGURAS.get(campo, 14)

    for i, r in enumerate(rows, start=2):
        tid = r["tabela_id"]
        valida, fundir, titulo, obs = PRE.get(tid, ("", "", "", ""))
        # nao sobrescreve o que ja estiver preenchido no CSV
        r_out = dict(r)
        r_out["arquivo"] = abrev(r["arquivo"])
        r_out["valida"] = r["valida"] or valida
        r_out["fundir_com"] = r["fundir_com"] or fundir
        r_out["titulo"] = r["titulo"] or titulo
        r_out["observacao"] = r["observacao"] or obs

        fill = AMARELO
        if r_out["valida"] == "sim":
            fill = VERDE
        elif r_out["valida"] == "nao":
            fill = CINZA

        for j, campo in enumerate(campos, start=1):
            c = ws.cell(row=i, column=j, value=r_out.get(campo, ""))
            c.font = Font(name="Arial", size=10)
            c.alignment = Alignment(wrap_text=campo in ("cabecalho_amostra", "primeira_linha_dados",
                                                        "titulo", "observacao"),
                                    vertical="top")
            c.fill = fill

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(campos))}{len(rows) + 1}"

    dv = DataValidation(type="list", formula1='"sim,nao"', allow_blank=True)
    ws.add_data_validation(dv)
    col_valida = get_column_letter(campos.index("valida") + 1)
    dv.add(f"{col_valida}2:{col_valida}{len(rows) + 1}")

    out = csv_path.with_name("inventario_tabelas_revisao.xlsx")
    wb.save(out)

    n_sim = sum(1 for r in rows if (r["valida"] or PRE.get(r["tabela_id"], ("",))[0]) == "sim")
    n_nao = sum(1 for r in rows if (r["valida"] or PRE.get(r["tabela_id"], ("",))[0]) == "nao")
    n_conferir = len(rows) - n_sim - n_nao
    n_logicas = sum(
        1 for r in rows
        if (r["valida"] or PRE.get(r["tabela_id"], ("",))[0]) == "sim"
        and not (r["fundir_com"] or PRE.get(r["tabela_id"], ("", ""))[1])
    )
    print(f"Gerado: {out}")
    print(f"Pre-classificacao: {n_sim} sim | {n_nao} nao | {n_conferir} CONFERIR (amarelas)")
    print(f"Tabelas logicas estimadas (sim, sem fusao): {n_logicas} - numero final sai da sua revisao.")


if __name__ == "__main__":
    main()