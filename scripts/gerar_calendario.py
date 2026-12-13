"""Gera a tabela de calendário de Curitiba (2015–2026), um resumo anual e a figura de duração do dia.

Uso: python scripts/gerar_calendario.py <pasta_saida_dados> <pasta_saida_figuras>
"""

import json
import sys
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contexto.calendario import gerar_calendario  # noqa: E402

saida_dados = Path(sys.argv[1])
saida_fig = Path(sys.argv[2])
saida_dados.mkdir(parents=True, exist_ok=True)
saida_fig.mkdir(parents=True, exist_ok=True)

cal = gerar_calendario(date(2015, 1, 1), date(2026, 12, 31))
cal.write_parquet(saida_dados / "calendario_curitiba_2015_2026.parquet")
cal.write_csv(saida_dados / "calendario_curitiba_2015_2026.csv")

# ---- Resumo anual ---------------------------------------------------------
resumo = (
    cal.group_by("ano")
    .agg(
        pl.len().alias("dias"),
        (pl.col("tipo_feriado") == "nacional").sum().alias("feriados_nacionais"),
        (pl.col("tipo_feriado") == "estadual").sum().alias("feriados_estaduais"),
        (pl.col("tipo_feriado") == "municipal").sum().alias("feriados_municipais"),
        (pl.col("feriado") & ~pl.col("fim_de_semana")).sum().alias("feriados_em_dia_de_semana"),
        pl.col("dia_util").sum().alias("dias_uteis"),
        pl.col("ponte").sum().alias("pontes"),
        pl.col("pos_feriado").sum().alias("pos_feriados"),
        pl.col("duracao_dia_h").min().alias("duracao_min_h"),
        pl.col("duracao_dia_h").max().alias("duracao_max_h"),
    )
    .sort("ano")
)
resumo.write_csv(saida_dados / "resumo_anual.csv")

# Blocos de feriado prolongado (sequências de >=3 dias não úteis com feriado)
blocos = (
    cal.with_columns((pl.col("feriado_prolongado") != pl.col("feriado_prolongado").shift(1))
                     .fill_null(True).cum_sum().alias("grupo"))
    .filter(pl.col("feriado_prolongado"))
    .group_by("grupo").agg(pl.col("data").min().alias("inicio"), pl.len().alias("dias"),
                           pl.col("ano").first())
    .group_by("ano").agg(pl.len().alias("feriados_prolongados")).sort("ano")
)
resumo = resumo.join(blocos, on="ano", how="left").fill_null(0)
resumo.write_csv(saida_dados / "resumo_anual.csv")

a25 = cal.filter(pl.col("ano") == 2025)
info = {
    "linhas": cal.height,
    "colunas": cal.width,
    "nulos_fora_de_nome_feriado": int(cal.select(pl.exclude("tipo_feriado", "nome_feriado")).null_count().sum_horizontal()[0]),
    "dia_mais_longo_2025": a25.sort("duracao_dia_h").row(-1, named=True),
    "dia_mais_curto_2025": a25.sort("duracao_dia_h").row(0, named=True),
    "pontes_total": int(cal["ponte"].sum()),
}
(saida_dados / "info.json").write_text(json.dumps(info, default=str, ensure_ascii=False, indent=1))
print(resumo)
print(json.dumps(info, default=str, ensure_ascii=False, indent=1))

# ---- Figura: duração do dia em 2025 e eventos de calendário ---------------
AZUL, LARANJA, AQUA, VIOLETA = "#257de0", "#f47230", "#00b894", "#6a4ce2"
TXT, TXT2, GRADE = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9})

fig, (ax, ax2) = plt.subplots(2, 1, figsize=(6.3, 3.6), dpi=200, sharex=True,
                              gridspec_kw={"height_ratios": [3, 1.15], "hspace": 0.08})
x = a25["data"].to_list()
ax.plot(x, a25["duracao_dia_h"].to_list(), color=AZUL, lw=2, solid_capstyle="round", zorder=2)
mx, mn = info["dia_mais_longo_2025"], info["dia_mais_curto_2025"]
for r, off, ha, va in [(mx, (6, 7), "right", "bottom"), (mn, (0, -12), "center", "top")]:
    h = int(r["duracao_dia_h"]); m = round((r["duracao_dia_h"] - h) * 60)
    ax.scatter([r["data"]], [r["duracao_dia_h"]], s=30, color=AZUL, edgecolor="white", linewidth=1.5, zorder=3)
    ax.annotate(f"{r['data'].strftime('%d/%m')}: {h} h {m:02d} min", (r["data"], r["duracao_dia_h"]),
                xytext=off, textcoords="offset points", ha=ha, va=va, color=TXT, fontsize=8)
ax.set_ylim(9.9, 14.2)
ax.set_ylabel("Duração do dia (h)", color=TXT2)
ax.grid(axis="y", color=GRADE, lw=0.8); ax.set_axisbelow(True)
for s_ in ("top", "right", "left", "bottom"):
    ax.spines[s_].set_visible(False)
ax.tick_params(colors=TXT2, length=0)

linhas_ev = [("Feriado", "feriado", LARANJA, "o"), ("Ponte", "ponte", AQUA, "D"),
             ("Pós-feriado", "pos_feriado", VIOLETA, "s")]
for i, (rot, col, cor, mk) in enumerate(linhas_ev):
    ev = a25.filter(pl.col(col))
    yv = len(linhas_ev) - 1 - i
    ax2.scatter(ev["data"].to_list(), [yv] * ev.height, s=26, marker=mk, color=cor,
                edgecolor="white", linewidth=1.2, zorder=3)
ax2.set_yticks(range(len(linhas_ev)), [r[0] for r in linhas_ev][::-1])
ax2.set_ylim(-0.7, len(linhas_ev) - 0.3)
ax2.grid(axis="x", color=GRADE, lw=0.6); ax2.set_axisbelow(True)
for s_ in ("top", "right", "left"):
    ax2.spines[s_].set_visible(False)
ax2.spines["bottom"].set_color("#bdbdbd")
ax2.tick_params(colors=TXT2, length=0)
meses = [date(2025, m, 1) for m in range(1, 13)]
ax2.set_xticks(meses, ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"])
ax2.set_xlim(date(2024, 12, 24), date(2026, 1, 8))
fig.subplots_adjust(left=0.13, right=0.98, top=0.97, bottom=0.09)
fig.savefig(saida_fig / "duracao_dia_2025.pdf")
fig.savefig(saida_fig / "duracao_dia_2025.png")
print("figura salva")
