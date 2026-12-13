"""Testes do módulo de calendário.

As datas de "suspensão do expediente" vêm dos decretos de calendário da
Prefeitura de Curitiba (2022, 2024, 2025 e 2026) e servem para validar a
detecção de pontes.
"""

from datetime import date

import polars as pl
import pytest

from contexto.calendario import gerar_calendario


@pytest.fixture(scope="module")
def cal() -> pl.DataFrame:
    return gerar_calendario(date(2015, 1, 1), date(2026, 12, 31))


def linha(cal: pl.DataFrame, d: date) -> dict:
    return cal.filter(pl.col("data") == d).row(0, named=True)


def test_uma_linha_por_dia_sem_lacunas(cal):
    assert cal.height == (date(2026, 12, 31) - date(2015, 1, 1)).days + 1
    assert cal["data"].is_unique().all()
    assert cal.null_count().select(pl.exclude("tipo_feriado", "nome_feriado")).sum_horizontal()[0] == 0


@pytest.mark.parametrize("d,tipo", [
    (date(2024, 9, 8), "municipal"),    # Nossa Senhora da Luz dos Pinhais
    (date(2026, 6, 4), "municipal"),    # Corpus Christi 2026
    (date(2025, 4, 18), "municipal"),   # Sexta-feira da Paixão 2025 (Lei 3.015/1967)
    (date(2025, 4, 21), "nacional"),    # Tiradentes 2025
    (date(2024, 11, 20), "nacional"),   # Consciência Negra (nacional desde 2024)
])
def test_feriados_conhecidos(cal, d, tipo):
    r = linha(cal, d)
    assert r["feriado"] and r["tipo_feriado"] == tipo


def test_consciencia_negra_antes_de_2024_nao_e_feriado(cal):
    assert not linha(cal, date(2023, 11, 20))["feriado"]


@pytest.mark.parametrize("d", [
    date(2022, 6, 17),  # Decreto 190/2022: suspensão após Corpus Christi
    date(2022, 9, 9),   # Decreto 190/2022: suspensão após 8 de setembro
    date(2024, 5, 31),  # Decreto 2450/2023: suspensão após Corpus Christi
    date(2025, 5, 2),   # Decreto 670/2025: suspensão após 1º de maio
    date(2025, 6, 20),  # Decreto 670/2025: suspensão após Corpus Christi
    date(2026, 6, 5),   # Decreto 2385/2025: suspensão após Corpus Christi
])
def test_pontes_coincidem_com_decretos(cal, d):
    assert linha(cal, d)["ponte"]


def test_ponte_entra_no_feriado_prolongado(cal):
    # Corpus Christi 2025 (quinta, 19/6) + ponte (sexta, 20/6) + fim de semana
    assert linha(cal, date(2025, 6, 19))["feriado_prolongado"]
    assert not linha(cal, date(2025, 6, 20))["pos_feriado"]
    assert linha(cal, date(2025, 6, 23))["pos_feriado"]  # volta à rotina na segunda


def test_pos_feriado_apos_feriadao_de_setembro_2026(cal):
    # 7/9 (segunda) e 8/9 (terça) de 2026: o pós-feriado é quarta, 9/9
    assert linha(cal, date(2026, 9, 9))["pos_feriado"]
    assert linha(cal, date(2026, 9, 8))["feriado_prolongado"]


def test_duracao_do_dia_extremos_nos_solsticios(cal):
    a2025 = cal.filter(pl.col("ano") == 2025)
    maior = a2025.sort("duracao_dia_h").row(-1, named=True)["data"]
    menor = a2025.sort("duracao_dia_h").row(0, named=True)["data"]
    assert maior.month == 12 and 18 <= maior.day <= 24
    assert menor.month == 6 and 18 <= menor.day <= 24


def test_carnaval_e_feriado_prolongado_e_cinzas_e_pos_feriado(cal):
    # Carnaval 2025: sábado 1/3 a terça 4/3; Quarta-feira de Cinzas em 5/3
    for dia in (1, 2, 3, 4):
        assert linha(cal, date(2025, 3, dia))["feriado_prolongado"]
    assert linha(cal, date(2025, 3, 3))["carnaval"]
    assert not linha(cal, date(2025, 3, 3))["feriado"]  # não é feriado legal
    assert linha(cal, date(2025, 3, 5))["pos_feriado"]


@pytest.mark.parametrize("d", [
    date(2015, 11, 16),  # 15/11/2015 caiu num domingo
    date(2016, 12, 26),  # Natal de 2016 caiu num domingo
    date(2017, 1, 2),    # Confraternização de 2017 caiu num domingo
])
def test_feriado_no_fim_de_semana_nao_gera_pos_feriado(cal, d):
    assert not linha(cal, d)["pos_feriado"]


def test_calendario_estadual_exclui_feriado_so_de_curitiba(cal):
    # 08/09/2022 (quinta) é feriado só em Curitiba: ponte municipal em 09/09,
    # mas não no calendário estadual
    assert linha(cal, date(2022, 9, 8))["feriado"] and not linha(cal, date(2022, 9, 8))["feriado_uf"]
    assert linha(cal, date(2022, 9, 9))["ponte"] and not linha(cal, date(2022, 9, 9))["ponte_uf"]


def test_calendario_estadual_inclui_paixao_e_corpus_christi(cal):
    assert linha(cal, date(2025, 4, 18))["feriado_uf"]          # Sexta-feira da Paixão
    assert linha(cal, date(2025, 6, 19))["feriado_uf"]          # Corpus Christi
    assert linha(cal, date(2025, 6, 20))["ponte_uf"]            # sexta após Corpus Christi
    assert linha(cal, date(2025, 6, 23))["pos_feriado_uf"]
