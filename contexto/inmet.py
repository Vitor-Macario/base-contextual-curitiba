"""Conector do INMET: leitura dos arquivos históricos e agregação diária.

Os arquivos anuais do portal de dados históricos do INMET têm 8 linhas de
cabeçalho com os metadados da estação, separador ``;``, vírgula decimal,
codificação Latin-1 e uma linha por hora em UTC. Valores ausentes aparecem
vazios ou como ``-9999``.

A agregação diária usa o dia civil local (America/Sao_Paulo), e não o dia UTC,
para que o dia da base contextual coincida com o dia do calendário.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import polars as pl

# Colunas usadas, pela posição no arquivo (0 = Data). Os nomes mudam entre anos
# (acentos, abreviações), mas a ordem das colunas é estável.
COLUNAS = {
    0: "data",
    1: "hora",
    2: "precipitacao_mm",
    6: "irradiacao_kj_m2",
    7: "temp_c",
    9: "temp_max_hora_c",
    10: "temp_min_hora_c",
    15: "umidade_pct",
    18: "vento_m_s",
}

# Faixas físicas plausíveis para Curitiba; valores fora delas viram ausentes.
FAIXAS = {
    "precipitacao_mm": (0.0, 150.0),
    "irradiacao_kj_m2": (0.0, 5000.0),
    "temp_c": (-10.0, 45.0),
    "temp_max_hora_c": (-10.0, 45.0),
    "temp_min_hora_c": (-10.0, 45.0),
    "umidade_pct": (1.0, 100.0),
    "vento_m_s": (0.0, 50.0),
}

FUSO_LOCAL = "America/Sao_Paulo"
LINHAS_CABECALHO = 8


def ler_metadados(caminho: Path) -> dict[str, str]:
    """Lê as 8 linhas de metadados (região, UF, estação, código, coordenadas...)."""
    meta = {}
    with open(caminho, encoding="latin-1") as f:
        for _ in range(LINHAS_CABECALHO):
            chave, _, valor = f.readline().strip().partition(";")
            meta[chave.rstrip(":").strip()] = valor.strip()
    return meta


def _numero(col: str) -> pl.Expr:
    """Converte texto com vírgula decimal em número; vazio e -9999 viram nulos."""
    v = pl.col(col).str.strip_chars().str.replace(",", ".")
    v = pl.when(v.str.starts_with(".")).then(pl.lit("0") + v).otherwise(v)
    v = v.cast(pl.Float64, strict=False)
    return pl.when(v <= -9999).then(None).otherwise(v).alias(col)


def ler_csv_inmet(caminho: Path) -> pl.DataFrame:
    """Lê um arquivo anual do INMET e devolve uma linha por hora (UTC)."""
    bruto = pl.read_csv(
        caminho,
        separator=";",
        skip_rows=LINHAS_CABECALHO,
        has_header=True,
        encoding="latin-1",
        infer_schema=False,
        truncate_ragged_lines=True,
    )
    nomes = bruto.columns
    df = bruto.select([pl.col(nomes[i]).alias(novo) for i, novo in COLUNAS.items()])
    # Datas: "2023/01/01" (2019 em diante) ou "2018-01-01" (anos anteriores);
    # horas: "0000 UTC" ou "00:00".
    data = pl.col("data").str.replace_all("/", "-")
    hora = pl.col("hora").str.replace_all(r"[^0-9]", "").str.slice(0, 2)
    df = df.with_columns(
        (data + " " + hora + ":00")
        .str.strptime(pl.Datetime("us"), "%Y-%m-%d %H:%M")
        .dt.replace_time_zone("UTC")
        .alias("instante_utc")
    ).drop("data", "hora")
    df = df.with_columns([_numero(c) for c in FAIXAS])
    df = df.with_columns(
        [
            pl.when(pl.col(c).is_between(lo, hi)).then(pl.col(c)).otherwise(None).alias(c)
            for c, (lo, hi) in FAIXAS.items()
        ]
    )
    return df.select("instante_utc", *FAIXAS.keys())


def ler_pasta_inmet(pasta: Path, codigo_estacao: str = "A807") -> pl.DataFrame:
    """Lê todos os arquivos anuais de uma estação e remove horas duplicadas."""
    arquivos = sorted(p for p in Path(pasta).iterdir()
                      if re.search(rf"_{codigo_estacao}_", p.name) and p.suffix.upper() == ".CSV")
    if not arquivos:
        raise FileNotFoundError(f"nenhum arquivo da estação {codigo_estacao} em {pasta}")
    df = pl.concat([ler_csv_inmet(a) for a in arquivos])
    return df.unique(subset="instante_utc", keep="first").sort("instante_utc")


def indice_calor_c(temp_c: float | None, umidade_pct: float | None) -> float | None:
    """Índice de calor (°C) pelo procedimento do NWS dos Estados Unidos.

    Usa primeiro a fórmula simples de Steadman; se a média entre ela e a
    temperatura for de pelo menos 80 °F, aplica a regressão de Rothfusz (1990)
    com os ajustes para umidade baixa e alta.
    """
    if temp_c is None or umidade_pct is None:
        return None
    t = temp_c * 9 / 5 + 32
    rh = umidade_pct
    hi = 0.5 * (t + 61.0 + (t - 68.0) * 1.2 + rh * 0.094)
    if (hi + t) / 2 >= 80:
        hi = (-42.379 + 2.04901523 * t + 10.14333127 * rh - 0.22475541 * t * rh
              - 0.00683783 * t * t - 0.05481717 * rh * rh + 0.00122874 * t * t * rh
              + 0.00085282 * t * rh * rh - 0.00000199 * t * t * rh * rh)
        if rh < 13 and 80 <= t <= 112:
            hi -= ((13 - rh) / 4) * math.sqrt((17 - abs(t - 95)) / 17)
        elif rh > 85 and 80 <= t <= 87:
            hi += ((rh - 85) / 10) * ((87 - t) / 5)
    return round((hi - 32) * 5 / 9, 2)


ACUMULADAS = ("precipitacao_mm", "irradiacao_kj_m2", "temp_max_hora_c", "temp_min_hora_c")
INSTANTANEAS = ("temp_c", "umidade_pct", "vento_m_s")


def agregar_diario(
    horario: pl.DataFrame,
    min_horas_precip: int = 22,
    min_horas_temp: int = 18,
    min_horas_irradiacao_nucleo: int = 7,
    limiar_chuva_intensa_mm: float = 50.0,
) -> pl.DataFrame:
    """Agrega os dados horários por dia civil local.

    Convenção do INMET: o horário do registro marca o fim do intervalo. As
    variáveis acumuladas ou de extremos (precipitação, irradiação e máxima e
    mínima "na hora anterior") referem-se à hora que termina no registro; por
    isso, antes de atribuí-las a um dia, o instante é recuado em 1 hora (início
    do intervalo). As variáveis instantâneas (temperatura, umidade e vento)
    usam o próprio horário do registro.

    Regras de completude: a precipitação diária só é calculada com pelo menos
    ``min_horas_precip`` horas válidas (uma soma com horas faltando subestimaria
    a chuva); temperatura e vento exigem ``min_horas_temp`` horas de temperatura;
    umidade e índice de calor exigem também ``min_horas_temp`` horas de umidade.
    A irradiação exige as ``min_horas_irradiacao_nucleo`` horas centrais do dia
    (intervalos que começam entre 9 h e 15 h locais, com sol durante o ano todo em
    Curitiba) válidas; nas horas da manhã e do fim da tarde, o INMET deixa o campo
    vazio quando a irradiação é praticamente nula, e esses valores entram como zero.
    """
    def dia_local(expr: pl.Expr) -> pl.Expr:
        return expr.dt.convert_time_zone(FUSO_LOCAL)

    inst = horario.select("instante_utc", *INSTANTANEAS).with_columns(
        dia_local(pl.col("instante_utc")).dt.date().alias("data"),
        pl.struct("temp_c", "umidade_pct")
        .map_elements(lambda r: indice_calor_c(r["temp_c"], r["umidade_pct"]),
                      return_dtype=pl.Float64)
        .alias("indice_calor_c"),
    )
    acum = horario.select("instante_utc", *ACUMULADAS).with_columns(
        dia_local(pl.col("instante_utc") - pl.duration(hours=1)).alias("inicio_local")
    ).with_columns(
        pl.col("inicio_local").dt.date().alias("data"),
        pl.col("inicio_local").dt.hour().alias("hora_inicio"),
    )
    nucleo = pl.col("hora_inicio").is_between(9, 15)
    agg_i = inst.group_by("data").agg(
        pl.len().alias("horas_registradas"),
        pl.col("temp_c").is_not_null().sum().alias("horas_temp"),
        pl.col("umidade_pct").is_not_null().sum().alias("horas_umid"),
        pl.col("temp_c").mean().alias("temp_media_c"),
        pl.col("temp_c").min().alias("_tmin_inst"),
        pl.col("temp_c").max().alias("_tmax_inst"),
        pl.col("umidade_pct").mean().alias("umidade_media_pct"),
        pl.col("vento_m_s").mean().alias("vento_medio_m_s"),
        pl.col("indice_calor_c").max().alias("indice_calor_max_c"),
    )
    agg_a = acum.group_by("data").agg(
        pl.col("precipitacao_mm").is_not_null().sum().alias("horas_precip"),
        (pl.col("irradiacao_kj_m2").is_not_null() & nucleo).sum().alias("horas_irrad_dia"),
        pl.col("precipitacao_mm").sum().alias("precipitacao_mm"),
        pl.col("irradiacao_kj_m2").sum().alias("irradiacao_kj_m2"),
        pl.col("temp_min_hora_c").min().alias("_tmin_hora"),
        pl.col("temp_max_hora_c").max().alias("_tmax_hora"),
    )
    agg = agg_i.join(agg_a, on="data", how="full", coalesce=True).with_columns(
        pl.min_horizontal("_tmin_hora", "_tmin_inst").alias("temp_min_c"),
        pl.max_horizontal("_tmax_hora", "_tmax_inst").alias("temp_max_c"),
        pl.col("horas_registradas").fill_null(0),
        *[pl.col(c).fill_null(0) for c in ("horas_temp", "horas_umid", "horas_precip",
                                           "horas_irrad_dia")],
    ).drop("_tmin_hora", "_tmin_inst", "_tmax_hora", "_tmax_inst")
    ok_p = pl.col("horas_precip") >= min_horas_precip
    ok_t = pl.col("horas_temp") >= min_horas_temp
    ok_u = ok_t & (pl.col("horas_umid") >= min_horas_temp)
    ok_r = pl.col("horas_irrad_dia") >= min_horas_irradiacao_nucleo
    agg = agg.with_columns(
        pl.when(ok_p).then(pl.col("precipitacao_mm")).otherwise(None).alias("precipitacao_mm"),
        *[pl.when(ok_t).then(pl.col(c)).otherwise(None).alias(c)
          for c in ("temp_media_c", "temp_min_c", "temp_max_c", "vento_medio_m_s")],
        *[pl.when(ok_u).then(pl.col(c)).otherwise(None).alias(c)
          for c in ("umidade_media_pct", "indice_calor_max_c")],
        pl.when(ok_r).then(pl.col("irradiacao_kj_m2")).otherwise(None).alias("irradiacao_kj_m2"),
    )
    agg = agg.with_columns(
        pl.when(pl.col("precipitacao_mm").is_null()).then(None)
        .otherwise(pl.col("precipitacao_mm") >= 1.0).alias("dia_chuvoso"),
        # Chuva intensa: >= 50 mm no dia, limiar de "perigo" dos avisos do INMET
        pl.when(pl.col("precipitacao_mm").is_null()).then(None)
        .otherwise(pl.col("precipitacao_mm") >= limiar_chuva_intensa_mm).alias("chuva_intensa"),
    )
    arred = {c: 2 for c in ("precipitacao_mm", "temp_media_c", "umidade_media_pct",
                             "vento_medio_m_s", "irradiacao_kj_m2")}
    ordem = ["data", "horas_registradas", "horas_precip", "horas_temp", "horas_umid",
             "horas_irrad_dia", "precipitacao_mm", "temp_media_c", "temp_min_c", "temp_max_c",
             "umidade_media_pct", "vento_medio_m_s", "irradiacao_kj_m2", "indice_calor_max_c",
             "dia_chuvoso", "chuva_intensa"]
    return agg.with_columns([pl.col(c).round(n) for c, n in arred.items()]).select(ordem).sort("data")
