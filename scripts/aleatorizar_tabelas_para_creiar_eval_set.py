"""
Amostragem estratificada — recebe os dados colados direto no código.
Rodar: python scripts/amostrar_tabelas.py
"""

from io import StringIO
from pathlib import Path

import pandas as pd

# ---------- cole aqui os dados (linha e complexidade) ----------
DADOS = """
linha   complexidade
0   complexa
25  complexa
26  complexa
27  média
28  média
29  simples
30  média
31  complexa
32  simples
33  complexa
34  complexa
35  complexa
36  complexa
37  complexa
38  complexa
39  complexa
40  complexa
41  complexa
42  complexa
43  complexa
44  complexa
45  complexa
46  complexa
47  complexa
48  complexa
49  simples
50  complexa
51  complexa
52  complexa
53  complexa
54  complexa
55  complexa
56  complexa
57  complexa
58  complexa
59  simples
60  complexa
61  complexa
62  complexa
63  complexa
64  simples
65  simples
66  simples
67  simples
68  simples
69  simples
70  simples
71  simples
72  simples
73  complexa
74  simples
75  média
76  simples
77  simples
78  simples
79  média
80  média
81  média
82  complexa
83  média
84  média
85  média
86  média
87  média
88  média
89  simples
90  simples
91  complexa
92  complexa
93  simples
"""

N_POR_ESTRATO = 12
SEMENTE = 42
SAIDA = Path("eval_set") / "amostragem.csv"
# ---------------------------------------------------------------

df = pd.read_csv(StringIO(DADOS.strip()), sep=r"\s+")
df["complexidade"] = df["complexidade"].astype(str).str.strip().str.lower()

print("=" * 50)
print("DISTRIBUIÇÃO RECEBIDA")
print("=" * 50)

dist = df["complexidade"].value_counts()
print(dist.to_string())
print(f"\nTotal: {len(df)} tabelas")

for estrato, total in dist.items():
    if total < N_POR_ESTRATO:
        print(
            f"[ALERTA] '{estrato}': {total} tabelas "
            f"(pedido: {N_POR_ESTRATO}). Usando todas."
        )

amostras = [
    grupo.sample(
        n=min(N_POR_ESTRATO, len(grupo)),
        random_state=SEMENTE,
    )
    for _, grupo in df.groupby("complexidade")
]

amostra = (
    pd.concat(amostras)
    .sort_values(["complexidade", "linha"])
)

print("\n" + "=" * 50)
print(f"AMOSTRA SORTEADA (semente={SEMENTE})")
print("=" * 50)
print(amostra.to_string(index=False))

print(f"\nTotal sorteado: {len(amostra)}")
print("Linhas a usar:", sorted(amostra["linha"].tolist()))

amostra["semente"] = SEMENTE
SAIDA.parent.mkdir(parents=True, exist_ok=True)
amostra.to_csv(SAIDA, index=False)

print(f"\nSalvo em: {SAIDA}")