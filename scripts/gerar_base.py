"""Gera a base histórica inicial: camadas tratada e analítica e o relatório de qualidade.

Entradas (camada bruta, como vieram das fontes):
  dados/bruto/inmet/   arquivos anuais do INMET (estação A807)
  dados/bruto/trends/  CSVs das janelas exportadas do Google Trends
Saídas:
  dados/tratada/inmet_horario.parquet
  dados/analitica/contexto_diario.parquet      calendário + tempo, chave (data, municipio_ibge)
  dados/analitica/indicadores_diarios.parquet  Google Trends, chave (data, uf)
  dados/qualidade_inmet.csv, dados/qualidade_trends.csv, dados/base_info.json

Uso: python scripts/gerar_base.py [pasta_dados]
"""

import json
import sys
from datetime import date
from pathlib import Path

import polars as pl

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from contexto import inmet  # noqa: E402
from contexto.calendario import CURITIBA, gerar_calendario  # noqa: E402
from indicadores import trends  # noqa: E402

VERSAO_PIPELINE = "0.2.0"
dados = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "dados"
(dados / "tratada").mkdir(parents=True, exist_ok=True)
(dados / "analitica").mkdir(parents=True, exist_ok=True)
hoje = date.today().isoformat()

# ---- INMET -----------------------------------------------------------------
horario = inmet.ler_pasta_inmet(dados / "bruto" / "inmet", "A807")
horario.write_parquet(dados / "tratada" / "inmet_horario.parquet")
inicio = date(horario["instante_utc"].min().year, 1, 1)
fim = date(horario["instante_utc"].max().year, 12, 31)
diario = inmet.agregar_diario(horario).filter(pl.col("data").is_between(inicio, fim))

variaveis = ["precipitacao_mm", "temp_media_c", "temp_min_c", "temp_max_c",
             "umidade_media_pct", "vento_medio_m_s", "irradiacao_kj_m2", "indice_calor_max_c"]
qualidade_inmet = (
    diario.with_columns(pl.col("data").dt.year().alias("ano"))
    .group_by("ano")
    .agg(pl.len().alias("dias"),
         *[(pl.col(v).is_not_null().mean() * 100).round(1).alias(f"pct_{v}") for v in variaveis],
         pl.col("precipitacao_mm").sum().round(0).alias("chuva_total_mm"),
         pl.col("dia_chuvoso").sum().alias("dias_chuvosos"),
         pl.col("temp_media_c").mean().round(1).alias("temp_media_anual_c"),
         pl.col("temp_max_c").max().alias("temp_max_absoluta_c"))
    .sort("ano")
)
qualidade_inmet.write_csv(dados / "qualidade_inmet.csv")

# ---- Camada analítica: contexto diário ---------------------------------------
cal = gerar_calendario(inicio, fim)
contexto = (
    cal.join(diario.drop("horas_registradas", "horas_precip", "horas_temp", "horas_umid",
                         "horas_irrad_dia"), on="data", how="left")
    .with_columns(pl.lit("INMET A807").alias("fonte_tempo"),
                  pl.lit(hoje).alias("data_extracao"),
                  pl.lit(VERSAO_PIPELINE).alias("versao_pipeline"))
)
contexto.write_parquet(dados / "analitica" / "contexto_diario.parquet")
contexto.write_csv(dados / "analitica" / "contexto_diario.csv")

# ---- Google Trends -------------------------------------------------------------
serie, diag, meta = trends.ler_pasta_trends(dados / "bruto" / "trends")
diag.write_csv(dados / "qualidade_trends.csv")
indicadores = serie.with_columns(
    pl.lit("PR").alias("uf"),
    pl.lit(meta["categoria"]).alias("trends_categoria"),
    pl.lit(hoje).alias("data_extracao"),
    pl.lit(VERSAO_PIPELINE).alias("versao_pipeline"),
).rename({c: f"trends_{c}" for c in serie.columns if c != "data"}).select(
    "data", "uf", pl.exclude("data", "uf"))
indicadores.write_parquet(dados / "analitica" / "indicadores_diarios.parquet")
indicadores.write_csv(dados / "analitica" / "indicadores_diarios.csv")

info = {
    "versao_pipeline": VERSAO_PIPELINE,
    "contexto_diario": {"linhas": contexto.height, "colunas": contexto.width,
                        "inicio": str(inicio), "fim": str(fim)},
    "inmet_horario": {"linhas": horario.height,
                      "nulos_pct": {c: round(horario[c].null_count() / horario.height * 100, 1)
                                    for c in horario.columns if c != "instante_utc"}},
    "indicadores_diarios": {"linhas": indicadores.height, "inicio": str(serie["data"].min()),
                            "fim": str(serie["data"].max()), **meta,
                            "ausentes_depressao": int(serie["depressao"].null_count()),
                            "ausentes_ansiedade": int(serie["ansiedade"].null_count())},
}
(dados / "base_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2, default=str))
print(json.dumps(info, ensure_ascii=False, indent=2, default=str))
print(qualidade_inmet)
print(diag)
