"""Análise exploratória preliminar (descritiva): chuva em Curitiba x buscas no Google Trends (PR).

Período: dias com as duas fontes (2023-2025). Dia chuvoso: precipitação >= 1 mm na
estação A807. Zeros de "depressão" são tratados como ausentes, pois refletem o limiar
de divulgação do Trends em dias de baixo volume.

Comparações apenas descritivas, com testes não paramétricos: Mann-Whitney entre dias
chuvosos e secos e Kruskal-Wallis entre os dias da semana. Os testes supõem dias
independentes e não controlam fatores de confusão (sazonalidade, temperatura); os
modelos de séries temporais ficam para o TCC2.

Saídas: dados/descritiva_chuva_buscas.json e a figura chuva_buscas_2023_2025 (.pdf e .png).
Uso: python scripts/descritiva_chuva_buscas.py [pasta_dados] [pasta_figuras]
"""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import polars as pl
from scipy.stats import kruskal, mannwhitneyu

RAIZ = Path(__file__).resolve().parents[1]
dados = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "dados"
figuras = Path(sys.argv[2]) if len(sys.argv) > 2 else RAIZ / "figuras"
figuras.mkdir(parents=True, exist_ok=True)

ctx = pl.read_parquet(dados / "analitica" / "contexto_diario.parquet")
ind = pl.read_parquet(dados / "analitica" / "indicadores_diarios.parquet")
df = ind.join(ctx, on="data", how="inner").sort("data").with_columns(
    pl.when(pl.col("trends_depressao") > 0).then(pl.col("trends_depressao")).otherwise(None)
    .alias("trends_depressao")
)
TERMOS = ("trends_ansiedade", "trends_depressao")

# ---- Dias chuvosos x secos -------------------------------------------------------
chuva_seco = []
for t in TERMOS:
    sub = df.filter(pl.col("dia_chuvoso").is_not_null() & pl.col(t).is_not_null())
    chuva = sub.filter(pl.col("dia_chuvoso"))[t].to_numpy()
    seco = sub.filter(~pl.col("dia_chuvoso"))[t].to_numpy()
    chuva_seco.append({
        "termo": t, "dias_chuvosos": len(chuva), "dias_secos": len(seco),
        "mediana_chuvoso": round(float(np.median(chuva)), 1),
        "mediana_seco": round(float(np.median(seco)), 1),
        "mann_whitney_p": round(float(mannwhitneyu(chuva, seco).pvalue), 4),
    })

# ---- Dias da semana --------------------------------------------------------------
semana = []
for t in TERMOS:
    sub = df.filter(pl.col(t).is_not_null())
    grupos = [sub.filter(pl.col("dia_semana") == d)[t].to_numpy() for d in range(7)]
    medianas = [float(np.median(g)) for g in grupos]
    semana.append({
        "termo": t,
        "mediana_por_dia": {n: round(m, 1) for n, m in zip(
            ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"], medianas)},
        "pct_vs_segunda": {n: round(100 * (m / medianas[0] - 1), 1) for n, m in zip(
            ["terça", "quarta", "quinta", "sexta", "sábado", "domingo"], medianas[1:])},
        "kruskal_wallis_p": float(f"{kruskal(*grupos).pvalue:.2g}"),
    })

resumo = {
    "periodo": [str(df["data"].min()), str(df["data"].max())],
    "dias": df.height,
    "dias_com_chuva_definida": int(df["dia_chuvoso"].is_not_null().sum()),
    "pct_dias_chuvosos": round(float(df["dia_chuvoso"].mean() * 100), 1),
    "chuvoso_x_seco": chuva_seco,
    "dia_da_semana": semana,
}
(dados / "descritiva_chuva_buscas.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2))
print(json.dumps(resumo, ensure_ascii=False, indent=2))

# ---- Figura: buscas (média móvel de 7 dias) e precipitação diária --------------------
AZUL, VERMELHO, CINZA, TINTA = "#257de0", "#d9534f", "#8a94a6", "#2b2b2b"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": "#c8ccd4",
                     "axes.labelcolor": TINTA, "xtick.color": TINTA, "ytick.color": TINTA})
fig, (a1, a2) = plt.subplots(2, 1, figsize=(7.2, 4.4), sharex=True,
                             gridspec_kw={"height_ratios": [2.2, 1], "hspace": 0.12})
datas = df["data"].to_numpy()
for col, cor, rot in (("trends_ansiedade", AZUL, "ansiedade"), ("trends_depressao", VERMELHO, "depressão")):
    s = df[col].to_numpy().astype(float)
    a1.plot(datas, s, color=cor, alpha=0.18, lw=0.6)
    mm = np.array([np.nanmean(s[max(0, i - 6):i + 1]) if np.isfinite(s[max(0, i - 6):i + 1]).sum() >= 4
                   else np.nan for i in range(len(s))])
    a1.plot(datas, mm, color=cor, lw=1.6, label=f"{rot} (média de 7 dias)")
a1.set_ylabel("Índice do Google Trends\n(Paraná, 0–100)")
a1.legend(frameon=False, loc="upper right", ncol=2)
a1.grid(axis="y", color="#e6e8ec", lw=0.6)
a1.set_ylim(0, 105)
a2.bar(datas, df["precipitacao_mm"].to_numpy().astype(float), width=1.0, color=CINZA)
a2.set_ylabel("Chuva em Curitiba\n(mm/dia)")
a2.grid(axis="y", color="#e6e8ec", lw=0.6)
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
a2.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 7]))
a2.xaxis.set_major_formatter(plt.FuncFormatter(
    lambda x, _: f"{MESES[mdates.num2date(x).month - 1]}/{mdates.num2date(x).year}"))
for a in (a1, a2):
    a.spines[["top", "right"]].set_visible(False)
fig.align_ylabels((a1, a2))
fig.savefig(figuras / "chuva_buscas_2023_2025.pdf", bbox_inches="tight")
fig.savefig(figuras / "chuva_buscas_2023_2025.png", dpi=200, bbox_inches="tight")
