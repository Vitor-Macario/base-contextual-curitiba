"""Conector do Google Trends: leitura dos CSVs exportados e junção das janelas.

O Google Trends só fornece valores diários para períodos de até cerca de nove
meses, e cada consulta é normalizada de 0 a 100 dentro do próprio período. Para
obter uma série diária longa, o período é dividido em janelas sobrepostas, e
cada janela é reescalada para a escala da anterior pelo período em comum.
"""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl


def _nome_termo(coluna: str) -> str:
    """'ansiedade: (Paraná)' -> 'ansiedade'; 'depressão: (Paraná)' -> 'depressao'."""
    termo = coluna.split(":")[0].strip().lower()
    troca = str.maketrans("áàâãéêíóôõúüç", "aaaaeeiooouuc")
    return re.sub(r"[^a-z0-9]+", "_", termo.translate(troca)).strip("_")


def ler_csv_trends(caminho: Path) -> tuple[pl.DataFrame, dict[str, str]]:
    """Lê um CSV exportado do Trends (cabeçalho 'Categoria: ...' + linha vazia).

    Valores "<1" viram 0,5. Valores zero viram ausentes: o Trends mostra zero
    quando o volume do dia fica abaixo do limiar de divulgação, e não quando não
    houve buscas; tratá-los como ausentes antes da junção evita que a média com a
    outra janela produza metade do valor. Devolve a tabela (data + um índice por
    termo) e os metadados (categoria, região e arquivo).
    """
    linhas = Path(caminho).read_text(encoding="utf-8-sig").splitlines()
    categoria = linhas[0].split(":", 1)[1].strip() if linhas[0].startswith("Categoria") else ""
    inicio = next(i for i, l in enumerate(linhas) if l.startswith(("Dia", "Semana", "Mês")))
    cabecalho = linhas[inicio].split(",")
    if cabecalho[0] != "Dia":
        raise ValueError(f"{caminho}: série não é diária ({cabecalho[0]}); use janelas menores")
    regiao = re.search(r"\((.*)\)", cabecalho[1]).group(1) if "(" in cabecalho[1] else ""
    termos = [_nome_termo(c) for c in cabecalho[1:]]
    registros = []
    for l in linhas[inicio + 1:]:
        if not l.strip():
            continue
        partes = l.split(",")
        valores = [0.5 if p.strip() == "<1" else (None if float(p) == 0 else float(p))
                   for p in partes[1:]]
        registros.append([partes[0], *valores])
    df = pl.DataFrame(registros, schema={"data": pl.String, **{t: pl.Float64 for t in termos}},
                      orient="row").with_columns(
        pl.col("data").str.to_date("%Y-%m-%d")
    )
    return df, {"categoria": categoria, "regiao": regiao, "arquivo": Path(caminho).name}


def unir_janelas(janelas: list[pl.DataFrame]) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Une janelas sobrepostas em uma série única, na escala da primeira janela.

    Cada nova janela é multiplicada por um fator igual à razão entre a soma dos
    valores (todos os termos) da série já unida e a da nova janela, nos dias
    em comum. Nos dias sobrepostos, a série final é a média das duas estimativas,
    o que também reduz o ruído de amostragem. Ao final, a série é renormalizada
    para que o maior valor entre todos os termos seja 100.

    Devolve a série unida e uma tabela de diagnóstico por janela (fator,
    dias em comum e correlação de Spearman entre as janelas nesses dias).
    """
    janelas = sorted(janelas, key=lambda d: d["data"].min())
    termos = [c for c in janelas[0].columns if c != "data"]
    acumulada = janelas[0].with_columns([pl.col(t).cast(pl.Float64) for t in termos])
    diag = [{"janela": 1, "inicio": janelas[0]["data"].min(), "fim": janelas[0]["data"].max(),
             "dias_comuns": 0, "fator": 1.0, **{f"spearman_{t}": None for t in termos}}]
    for k, nova in enumerate(janelas[1:], start=2):
        comum = acumulada.join(nova, on="data", suffix="_nova")
        # dias em comum com todos os termos presentes nas duas janelas
        comum = comum.drop_nulls([*termos, *[f"{t}_nova" for t in termos]])
        if comum.height < 30:
            raise ValueError(f"janela {k}: só {comum.height} dias em comum com a anterior")
        soma_ant = sum(comum[t].sum() for t in termos)
        soma_nova = sum(comum[f"{t}_nova"].sum() for t in termos)
        fator = soma_ant / soma_nova
        linha = {"janela": k, "inicio": nova["data"].min(), "fim": nova["data"].max(),
                 "dias_comuns": comum.height, "fator": round(fator, 4)}
        for t in termos:
            linha[f"spearman_{t}"] = round(
                comum.select(pl.corr(t, f"{t}_nova", method="spearman")).item(), 3)
        diag.append(linha)
        nova_r = nova.with_columns([(pl.col(t) * fator).alias(t) for t in termos])
        unida = acumulada.join(nova_r, on="data", how="full", coalesce=True, suffix="_nova")
        acumulada = unida.select(
            "data",
            *[pl.mean_horizontal(t, f"{t}_nova").alias(t) for t in termos],
        ).sort("data")
    maximo = max(acumulada[t].max() for t in termos)
    acumulada = acumulada.with_columns([(pl.col(t) * 100 / maximo).round(2) for t in termos])
    return acumulada, pl.DataFrame(diag)


def ler_pasta_trends(pasta: Path) -> tuple[pl.DataFrame, pl.DataFrame, dict[str, str]]:
    """Lê todos os CSVs de uma pasta, confere a consistência e une as janelas."""
    lidos = [ler_csv_trends(p) for p in sorted(Path(pasta).glob("*.csv"))]
    if not lidos:
        raise FileNotFoundError(f"nenhum CSV do Trends em {pasta}")
    metas = [m for _, m in lidos]
    for campo in ("categoria", "regiao"):
        if len({m[campo] for m in metas}) != 1:
            raise ValueError(f"janelas com {campo} diferentes: {[m[campo] for m in metas]}")
    colunas = {tuple(d.columns) for d, _ in lidos}
    if len(colunas) != 1:
        raise ValueError(f"janelas com termos diferentes: {colunas}")
    serie, diag = unir_janelas([d for d, _ in lidos])
    return serie, diag, {"categoria": metas[0]["categoria"], "regiao": metas[0]["regiao"],
                         "arquivos": ", ".join(m["arquivo"] for m in metas)}
