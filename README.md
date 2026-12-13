# Eventos do cotidiano e humor: base de dados contextual aberta

Código, testes e base gerada do Trabalho de Conclusão de Curso (TCC1) "Eventos do
Cotidiano e Humor: Construção de uma Base de Dados Contextual Aberta", do curso de
Engenharia de Computação da Universidade Tecnológica Federal do Paraná (UTFPR),
campus Curitiba.

O *pipeline* monta uma base diária de variáveis do cotidiano de Curitiba (calendário,
condições meteorológicas e duração do dia) e de indicadores de saúde mental
(Google Trends, Paraná). Esta é a versão do protótipo entregue no TCC1; os conectores
de internações (SIH/SUS), qualidade do ar e dados abertos de Curitiba entram no TCC2.

## Estrutura

```
contexto/calendario.py      feriados, pontes, pós-feriados, Carnaval, estação e duração do dia
contexto/inmet.py           leitura dos arquivos do INMET e agregação pelo dia local
indicadores/trends.py       leitura dos CSVs do Google Trends e junção das janelas
scripts/gerar_calendario.py tabela de calendário 2015–2026, resumo anual e figura
scripts/gerar_base.py       camadas tratada e analítica e relatório de qualidade
scripts/descritiva_chuva_buscas.py  comparação descritiva chuva x buscas e figura
tests/                      30 casos de teste automatizados (pytest)
dados/                      base gerada (ver abaixo)
figuras/                    duração do dia em 2025; buscas e chuva diária (2023–2025)
```

## Dados

A base segue três camadas:

- **Bruta** (`dados/bruto/`): arquivos como vieram das fontes. Não estão no
  repositório; veja abaixo como baixá-los.
- **Tratada** (`dados/tratada/inmet_horario.parquet`): dados horários do INMET
  validados e padronizados.
- **Analítica** (`dados/analitica/`), em Parquet e CSV:
  - `contexto_diario`: uma linha por dia e município, chave (`data`, `municipio_ibge`;
    Curitiba = 4106902), 2020–2025, com calendário, condições meteorológicas da
    estação A807 e procedência (`fonte_tempo`, `data_extracao`, `versao_pipeline`).
  - `indicadores_diarios`: uma linha por dia e UF, chave (`data`, `uf`), 2023–2025,
    com os índices de busca de "ansiedade" e "depressão" no Paraná.

Também em `dados/`: a tabela de calendário 2015–2026 (`calendario_curitiba_2015_2026`),
o resumo anual do calendário (`resumo_anual.csv`), o relatório de qualidade
(`qualidade_inmet.csv`, `qualidade_trends.csv`, `base_info.json`) e o resultado da
comparação descritiva entre chuva e buscas (`descritiva_chuva_buscas.json`: medianas,
Mann-Whitney entre dias chuvosos e secos e Kruskal-Wallis entre os dias da semana; os
testes supõem dias independentes e não controlam fatores de confusão).

### Principais colunas de `contexto_diario`

| Coluna | Descrição |
|---|---|
| `feriado`, `tipo_feriado`, `nome_feriado` | feriado legal em Curitiba (nacional ou municipal) |
| `ponte` | dia útil isolado entre um feriado e o fim de semana (ou outro feriado) |
| `pos_feriado` | primeiro dia de rotina após uma folga com feriado (ou Carnaval) em dia de semana |
| `feriado_prolongado` | dia dentro de uma folga de três ou mais dias com feriado ou Carnaval |
| `vespera_feriado` | dia útil imediatamente antes de um feriado |
| `carnaval` | segunda e terça de Carnaval (pontos facultativos, tratados como folga) |
| `feriado_uf`, `ponte_uf`, `pos_feriado_uf`, `feriado_prolongado_uf` | mesmas regras com o calendário estadual (feriados nacionais e estaduais, Sexta-feira da Paixão e Corpus Christi), para uso com indicadores estaduais |
| `estacao`, `nascer_sol`, `por_sol`, `duracao_dia_h` | estação do ano e horários do Sol em Curitiba |
| `precipitacao_mm`, `dia_chuvoso`, `chuva_intensa` | chuva no dia local; dia chuvoso: ≥ 1 mm; chuva intensa: ≥ 50 mm |
| `temp_media_c`, `temp_min_c`, `temp_max_c` | temperatura do ar (°C) |
| `umidade_media_pct`, `vento_medio_m_s`, `irradiacao_kj_m2`, `indice_calor_max_c` | umidade, vento, irradiação e índice de calor máximo |

## Como executar

Testado com Python 3.13.

```bash
pip install -r requirements.txt
python -m pytest -q                              # 30 casos de teste
python scripts/gerar_calendario.py dados figuras # calendário 2015–2026 (não precisa de download)
python scripts/gerar_base.py                     # precisa dos dados brutos (abaixo)
python scripts/descritiva_chuva_buscas.py        # usa a camada analítica já publicada
```

### Dados brutos

- **INMET**: em <https://portal.inmet.gov.br/dadoshistoricos>, baixe o arquivo anual de
  cada ano e copie para `dados/bruto/inmet/` o arquivo da estação de Curitiba,
  `INMET_S_PR_A807_CURITIBA_01-01-AAAA_A_31-12-AAAA.CSV`. A versão atual usa 2020–2025.
- **Google Trends**: em <https://trends.google.com.br>, compare os termos "ansiedade" e
  "depressão", região Paraná, todas as categorias, pesquisa na Web, e exporte o CSV em
  janelas de oito meses que se sobrepõem por cerca de três meses (o Trends só dá valores
  diários para períodos curtos). As janelas usadas começam em 01/2023, 06/2023, 11/2023,
  04/2024, 09/2024, 02/2025 e 07/2025 e terminam em 31/12/2025. Copie os CSVs para
  `dados/bruto/trends/`.

## Fontes

- Feriados nacionais e estaduais: biblioteca `holidays` (Brasil, subdivisão PR).
- Feriados municipais de Curitiba: Lei Municipal nº 3.015/1967 (Sexta-feira da Paixão,
  Corpus Christi e Nossa Senhora da Luz dos Pinhais, 8 de setembro).
- Validação das pontes: decretos de calendário da Prefeitura de Curitiba de 2022 a 2026.
- Duração do dia: biblioteca `astral` (coordenadas de Curitiba: −25,4284; −49,2733).
- Condições meteorológicas: Instituto Nacional de Meteorologia (INMET), estação
  automática A807 (Curitiba).
- Índices de busca: Google Trends (<https://trends.google.com.br>).
