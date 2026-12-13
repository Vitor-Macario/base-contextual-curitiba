"""Testes dos conectores do INMET e do Google Trends, com arquivos sintéticos."""

from datetime import date

import polars as pl
import pytest

from contexto import inmet
from indicadores import trends

CABECALHO_INMET = (
    "REGIAO:;S\nUF:;PR\nESTACAO:;CURITIBA\nCODIGO (WMO):;A807\nLATITUDE:;-25,44\n"
    "LONGITUDE:;-49,23\nALTITUDE:;922,91\nDATA DE FUNDACAO:;28/01/03\n"
    "Data;Hora UTC;PRECIPITACAO;P;PMAX;PMIN;RADIACAO;TEMP;ORVALHO;TMAX;TMIN;OMAX;OMIN;"
    "UMAX;UMIN;UMID;VDIR;VRAJ;VVEL;\n"
)


def _linha(d, h, prec="0", rad="", temp="20", umid="80"):
    return f"{d};{h:02d}00 UTC;{prec};912;912;911;{rad};{temp};15;{temp};{temp};15;15;90;80;{umid};90;5;2;\n"


@pytest.fixture
def csv_inmet(tmp_path):
    """Dois dias UTC completos: 2023-01-01 e 2023-01-02."""
    linhas = []
    for dia in ("2023/01/01", "2023/01/02"):
        for h in range(24):
            prec = "1,5" if (dia == "2023/01/01" and h == 12) else "0"
            rad = "1000" if 10 <= h <= 20 else ""
            linhas.append(_linha(dia, h, prec=prec, rad=rad))
    p = tmp_path / "INMET_S_PR_A807_CURITIBA_01-01-2023_A_31-12-2023.CSV"
    p.write_bytes((CABECALHO_INMET + "".join(linhas)).encode("latin-1"))
    return p


def test_inmet_le_horas_e_converte_virgula_decimal(csv_inmet):
    h = inmet.ler_csv_inmet(csv_inmet)
    assert h.height == 48
    assert h["precipitacao_mm"].max() == pytest.approx(1.5)
    assert h["instante_utc"].dtype == pl.Datetime("us", "UTC")


def test_inmet_valores_ausentes_e_fora_da_faixa_viram_nulos(tmp_path):
    linhas = [_linha("2023/01/01", 0, temp="-9999"), _linha("2023/01/01", 1, temp="99"),
              _linha("2023/01/01", 2, temp="")]
    p = tmp_path / "x_A807_.CSV"
    p.write_bytes((CABECALHO_INMET + "".join(linhas)).encode("latin-1"))
    assert inmet.ler_csv_inmet(p)["temp_c"].null_count() == 3


def test_inmet_agrega_pelo_dia_local(csv_inmet):
    d = inmet.agregar_diario(inmet.ler_csv_inmet(csv_inmet))
    # 00h-02h UTC de 01/01 pertencem a 31/12 (UTC-3); o dia 01/01 local tem 24 horas
    linha = d.filter(pl.col("data") == date(2023, 1, 1)).row(0, named=True)
    assert linha["horas_registradas"] == 24
    assert linha["precipitacao_mm"] == pytest.approx(1.5)
    assert linha["dia_chuvoso"] is True
    assert linha["chuva_intensa"] is False  # 1,5 mm < 50 mm
    alta = inmet.agregar_diario(inmet.ler_csv_inmet(csv_inmet), limiar_chuva_intensa_mm=1.0)
    assert alta.filter(pl.col("data") == date(2023, 1, 1))["chuva_intensa"][0] is True


def test_inmet_variaveis_acumuladas_pertencem_a_hora_anterior(tmp_path):
    # Chuva registrada às 03 UTC de 02/01 = hora entre 23 h e 0 h locais de 01/01
    linhas = []
    for dia, horas in (("2023/01/01", range(3, 24)), ("2023/01/02", range(0, 5))):
        for h in horas:
            prec = "2,0" if (dia == "2023/01/02" and h == 3) else "0"
            linhas.append(_linha(dia, h, prec=prec))
    p = tmp_path / "x_A807_.CSV"
    p.write_bytes((CABECALHO_INMET + "".join(linhas)).encode("latin-1"))
    d = inmet.agregar_diario(inmet.ler_csv_inmet(p))
    dia1 = d.filter(pl.col("data") == date(2023, 1, 1)).row(0, named=True)
    assert dia1["horas_precip"] == 24 and dia1["precipitacao_mm"] == pytest.approx(2.0)
    # já a temperatura das 03 UTC de 02/01 (instantânea) pertence a 02/01 local
    dia2 = d.filter(pl.col("data") == date(2023, 1, 2)).row(0, named=True)
    assert dia1["horas_temp"] == 24 and dia2["horas_temp"] == 2 and dia2["horas_precip"] == 1
    # 31/12 local tem só 3 horas: precipitação e temperatura ficam ausentes
    parcial = d.filter(pl.col("data") == date(2022, 12, 31)).row(0, named=True)
    assert parcial["precipitacao_mm"] is None and parcial["temp_media_c"] is None


def test_indice_de_calor_segue_o_procedimento_do_nws():
    # Abaixo de ~27 °C o índice fica próximo da temperatura (fórmula simples)
    assert inmet.indice_calor_c(20, 50) == pytest.approx(19.5, abs=0.6)
    # 32 °C e 60% de umidade: tabela do NWS indica cerca de 37 °C (99 °F)
    assert inmet.indice_calor_c(32, 60) == pytest.approx(37.2, abs=0.6)
    assert inmet.indice_calor_c(None, 50) is None


def _csv_trends(tmp_path, nome, inicio, dias, fator=1.0, zero_em=None, menor_que_1_em=None):
    datas = [date.fromordinal(inicio.toordinal() + i) for i in range(dias)]
    linhas = ["Categoria: Todas as categorias", "", "Dia,ansiedade: (Paraná),depressão: (Paraná)"]
    for i, d in enumerate(datas):
        base = 50 + (d.toordinal() % 7) * 5   # padrão semanal sintético
        dep = "0" if zero_em == i else ("<1" if menor_que_1_em == i else round(base * 0.4 * fator))
        linhas.append(f"{d.isoformat()},{round(base * fator)},{dep}")
    p = tmp_path / nome
    p.write_text("\n".join(linhas), encoding="utf-8")
    return p


def test_trends_le_csv_e_normaliza_nomes(tmp_path):
    p = _csv_trends(tmp_path, "a.csv", date(2023, 1, 1), 10, zero_em=3, menor_que_1_em=5)
    df, meta = trends.ler_csv_trends(p)
    assert df.columns == ["data", "ansiedade", "depressao"]
    assert meta == {"categoria": "Todas as categorias", "regiao": "Paraná", "arquivo": "a.csv"}
    assert df["depressao"][3] is None   # zero = abaixo do limiar de divulgação
    assert df["depressao"][5] == 0.5    # "<1"


def test_trends_juncao_recupera_a_escala_da_janela_anterior(tmp_path):
    # Segunda janela com escala 2x maior; após a junção, a série deve ser contínua
    _csv_trends(tmp_path, "1.csv", date(2023, 1, 1), 120)
    _csv_trends(tmp_path, "2.csv", date(2023, 3, 1), 120, fator=2.0)
    serie, diag, _ = trends.ler_pasta_trends(tmp_path)
    assert serie.height == 120 + 120 - 61  # 01/03 a 30/04 em comum (61 dias)
    assert diag["fator"][1] == pytest.approx(0.5, abs=0.01)
    assert serie["ansiedade"].max() == 100
    # mesmo dia da semana antes e depois da emenda tem o mesmo valor
    a = serie.filter(pl.col("data") == date(2023, 1, 2))["ansiedade"].item()
    b = serie.filter(pl.col("data") == date(2023, 6, 26))["ansiedade"].item()
    assert a == pytest.approx(b, rel=0.02)


def test_trends_recusa_janelas_inconsistentes(tmp_path):
    _csv_trends(tmp_path, "1.csv", date(2023, 1, 1), 60)
    p = _csv_trends(tmp_path, "2.csv", date(2023, 2, 1), 60)
    p.write_text(p.read_text(encoding="utf-8").replace("Todas as categorias", "Saúde"),
                 encoding="utf-8")
    with pytest.raises(ValueError, match="categoria"):
        trends.ler_pasta_trends(tmp_path)
