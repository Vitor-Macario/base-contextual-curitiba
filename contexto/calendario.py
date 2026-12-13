"""Variáveis de calendário e astronômicas da base contextual diária.

Gera, para um município e um intervalo de datas, uma tabela com uma linha por dia
contendo: dia da semana, fim de semana, feriados (nacionais, estaduais e
municipais), pontos facultativos, véspera e pós-feriado, pontes, feriados
prolongados, estação do ano e duração do dia (nascer e pôr do sol).

Fontes:
- Feriados nacionais e estaduais: biblioteca ``holidays`` (Brasil, subdivisão PR).
- Feriados municipais de Curitiba: Lei Municipal nº 3.015/1967
  (Sexta-feira da Paixão, Corpus Christi e Nossa Senhora da Luz dos Pinhais).
- Duração do dia: cálculo astronômico com a biblioteca ``astral``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import holidays
import polars as pl
from astral import LocationInfo
from astral.sun import sun
from dateutil.easter import easter


@dataclass(frozen=True)
class Municipio:
    """Parâmetros de um município (o estudo de caso é Curitiba)."""

    nome: str
    uf: str
    codigo_ibge: str
    latitude: float
    longitude: float
    fuso: str = "America/Sao_Paulo"
    # Feriados municipais: função (ano) -> lista de (data, nome)
    feriados_municipais: callable = field(default=lambda ano: [])


def feriados_municipais_curitiba(ano: int) -> list[tuple[date, str]]:
    """Lei Municipal nº 3.015/1967: Sexta-feira da Paixão, Corpus Christi e 8 de setembro.

    A biblioteca ``holidays`` classifica a Sexta-feira Santa como nacional; pela
    legislação (Lei nº 9.093/1995), ela é feriado religioso declarado pelo município,
    por isso é reclassificada aqui como municipal.
    """
    pascoa = easter(ano)
    return [
        (pascoa - timedelta(days=2), "Sexta-feira da Paixão"),
        (pascoa + timedelta(days=60), "Corpus Christi"),
        (date(ano, 9, 8), "Nossa Senhora da Luz dos Pinhais"),
    ]


CURITIBA = Municipio(
    nome="Curitiba",
    uf="PR",
    codigo_ibge="4106902",
    latitude=-25.4284,
    longitude=-49.2733,
    feriados_municipais=feriados_municipais_curitiba,
)

NOMES_DIA = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def _estacao_meteorologica(mes: int) -> str:
    """Estações meteorológicas do Hemisfério Sul (trimestres DJF, MAM, JJA, SON)."""
    return {12: "verão", 1: "verão", 2: "verão",
            3: "outono", 4: "outono", 5: "outono",
            6: "inverno", 7: "inverno", 8: "inverno"}.get(mes, "primavera")


def _tabela_feriados(mun: Municipio, anos: list[int]) -> dict[date, tuple[str, str]]:
    """Mapa data -> (tipo, nome). Tipos: nacional, estadual, municipal."""
    tabela: dict[date, tuple[str, str]] = {}
    nacionais = holidays.Brazil(years=anos)
    estaduais = holidays.Brazil(subdiv=mun.uf, years=anos)
    municipais = {d for a in anos for d, _ in mun.feriados_municipais(a)}
    for d, nome in nacionais.items():
        if d in municipais:  # ex.: Sexta-feira Santa, que é feriado municipal
            continue
        tabela[d] = ("nacional", nome)
    for d, nome in estaduais.items():
        if d not in tabela:
            tabela[d] = ("estadual", nome)
    for ano in anos:
        for d, nome in mun.feriados_municipais(ano):
            if d not in tabela or tabela[d][0] != "nacional":
                tabela[d] = ("municipal", nome)
    return tabela


def _pontos_facultativos(anos: list[int]) -> dict[date, str]:
    """Carnaval (segunda e terça) e Quarta-feira de Cinzas: pontos facultativos."""
    pf: dict[date, str] = {}
    for ano in anos:
        p = easter(ano)
        pf[p - timedelta(days=48)] = "Carnaval (segunda)"
        pf[p - timedelta(days=47)] = "Carnaval (terça)"
        pf[p - timedelta(days=46)] = "Quarta-feira de Cinzas"
    return pf


def feriados_amplos_estaduais(ano: int) -> list[tuple[date, str]]:
    """Feriados religiosos adotados pela grande maioria dos municípios do estado.

    A Sexta-feira da Paixão e Corpus Christi são, formalmente, feriados municipais,
    mas são observados em quase todo o Paraná. Entram no calendário estadual usado
    com indicadores de abrangência estadual, como o Google Trends.
    """
    p = easter(ano)
    return [(p - timedelta(days=2), "Sexta-feira da Paixão"),
            (p + timedelta(days=60), "Corpus Christi")]


def _regras_calendario(feriados: set[date], carnaval: set[date]):
    """Funções de ponte, folga, bloco de folga e pós-feriado para um conjunto de feriados."""
    pausa = feriados | carnaval

    def nao_util(d: date) -> bool:
        return d.weekday() >= 5 or d in feriados

    def eh_ponte(d: date) -> bool:
        """Dia útil isolado entre um feriado e o fim de semana (ou outro feriado)."""
        ontem, amanha = d - timedelta(days=1), d + timedelta(days=1)
        return (not nao_util(d)) and nao_util(ontem) and nao_util(amanha) and (
            ontem in feriados or amanha in feriados)

    def folga(d: date) -> bool:
        """Dia sem rotina de trabalho: fim de semana, feriado, ponte ou Carnaval."""
        return nao_util(d) or eh_ponte(d) or d in carnaval

    def prolongado(d: date) -> bool:
        """Dia em bloco de >= 3 dias de folga que contém feriado ou Carnaval."""
        if not folga(d):
            return False
        a = d
        while folga(a - timedelta(days=1)):
            a -= timedelta(days=1)
        b = d
        while folga(b + timedelta(days=1)):
            b += timedelta(days=1)
        bloco = [a + timedelta(days=i) for i in range((b - a).days + 1)]
        return len(bloco) >= 3 and any(x in pausa for x in bloco)

    def pos_feriado(d: date) -> bool:
        """Primeiro dia de rotina após folga com feriado (ou Carnaval) em dia de semana;
        feriados no fim de semana não contam, porque não acrescentam pausa à semana."""
        ontem = d - timedelta(days=1)
        if folga(d) or not folga(ontem):
            return False
        a, pausa_util = ontem, False
        while folga(a):
            pausa_util |= a in pausa and a.weekday() < 5
            a -= timedelta(days=1)
        return pausa_util

    return nao_util, eh_ponte, folga, prolongado, pos_feriado


def gerar_calendario(inicio: date, fim: date, mun: Municipio = CURITIBA) -> pl.DataFrame:
    """Uma linha por dia entre ``inicio`` e ``fim`` (inclusive)."""
    anos = list(range(inicio.year - 1, fim.year + 2))  # margem para véspera/pós
    feriados = _tabela_feriados(mun, anos)
    facult = _pontos_facultativos(anos)
    # Segunda e terça de Carnaval: pontos facultativos, mas pausa coletiva da rotina;
    # entram como folga nos indicadores de feriado prolongado e pós-feriado.
    carnaval = {d for d, n in facult.items() if n.startswith("Carnaval")}
    tz = ZoneInfo(mun.fuso)
    local = LocationInfo(mun.nome, mun.uf, mun.fuso, mun.latitude, mun.longitude)
    # Calendário do município (feriados nacionais, estaduais e municipais)
    nao_util, eh_ponte, _, prolongado, pos_feriado = _regras_calendario(set(feriados), carnaval)
    # Calendário estadual, para indicadores de abrangência estadual: feriados nacionais
    # e estaduais mais os feriados religiosos adotados em quase todo o estado
    feriados_uf = {d for d, (t, _) in feriados.items() if t in ("nacional", "estadual")}
    feriados_uf |= {d for a in anos for d, _ in feriados_amplos_estaduais(a)}
    _, ponte_uf, _, prolongado_uf, pos_feriado_uf = _regras_calendario(feriados_uf, carnaval)

    linhas = []
    d = inicio
    while d <= fim:
        tipo, nome = feriados.get(d, (None, None))
        s = sun(local.observer, date=d, tzinfo=tz)
        amanha = d + timedelta(days=1)
        linhas.append({
            "data": d,
            "municipio_ibge": mun.codigo_ibge,
            "ano": d.year,
            "mes": d.month,
            "dia_semana": d.weekday(),  # 0 = segunda
            "nome_dia": NOMES_DIA[d.weekday()],
            "fim_de_semana": d.weekday() >= 5,
            "feriado": tipo is not None,
            "tipo_feriado": tipo,
            "nome_feriado": nome,
            "ponto_facultativo": d in facult,
            "carnaval": d in carnaval,
            "dia_util": not nao_util(d) and d not in facult,
            "vespera_feriado": (not nao_util(d)) and amanha in feriados,
            "pos_feriado": pos_feriado(d),
            "ponte": eh_ponte(d),
            "feriado_prolongado": prolongado(d),
            "feriado_uf": d in feriados_uf,
            "ponte_uf": ponte_uf(d),
            "pos_feriado_uf": pos_feriado_uf(d),
            "feriado_prolongado_uf": prolongado_uf(d),
            "estacao": _estacao_meteorologica(d.month),
            "nascer_sol": s["sunrise"].strftime("%H:%M"),
            "por_sol": s["sunset"].strftime("%H:%M"),
            "duracao_dia_h": round((s["sunset"] - s["sunrise"]).total_seconds() / 3600, 3),
        })
        d = amanha

    return pl.DataFrame(linhas)
