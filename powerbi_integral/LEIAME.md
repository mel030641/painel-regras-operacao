# Painel Power BI, versão integral (Power Query + DAX)

Projeto gerado por `ferramentas/gerar_pbip_integral.py`. Não editar à mão: alterar o script ou as consultas em
`ferramentas/pbip_integral/*.m` e regenerar.

## O que muda em relação ao painel de `powerbi/`

| Item | Painel `powerbi/` | Esta versão |
|---|---|---|
| Cálculo do status | Python (`src/calculo.py`), no GitHub Actions | Power Query, na atualização do Power BI |
| Fonte dos dados | CSV publicados no GitHub Pages | Fontes primárias, lidas direto |
| Regras | 71 | 55 (lista consolidada da proposta, seção 8) |
| Atos complementares e eventos | Cadastrados no repositório | Só as outorgas, inseridas no modelo |
| Controle de cheias | Dias declarados saem do ICG | Aviso nos dias “Não atende” das 7 regras sujeitas |

## Fontes

| Fonte | Endereço | Regras |
|---|---|---|
| ONS Dados Abertos, diário | `ons-aws-prod-opendata.s3.amazonaws.com/dataset/dados_hidrologicos_di/` (Parquet anual) | 27 |
| ONS Dados Abertos, horário | `ons-aws-prod-opendata.s3.amazonaws.com/dataset/dados_hidrologicos_ho/` (Parquet mensal) | 8 |
| API Mananciais da Sabesp | `mananciais.sabesp.com.br/api/v4` | 3 + Cantareira (11) |
| SAISP/DAEE | `www.saisp.br/geral/processo.jsp` | 6 |

Todas são públicas e anônimas: no primeiro acesso, o Power BI Desktop pede a credencial de cada endereço; escolha
**Anônimo**. O modelo combina as fontes na mesma consulta sem o isolamento por nível de privacidade (`fastCombine`).

## Parâmetros (Transformar dados > Gerenciar parâmetros)

| Parâmetro | Padrão | Uso |
|---|---|---|
| `DataInicio` | 01/10/2017 | Primeiro dia avaliado |
| `HorarioInicio` | 01/10/2017 | Primeiro mês lido no arquivo horário do ONS |
| `LerSaisp` | verdadeiro | Com falso, o SAISP não é consultado e as 6 regras do PCJ ficam em “Sem dado” |
| `SaispInicio` | 01/01/2025 | Primeiro dia lido no SAISP (consultas de 4 dias; histórico longo deixa a atualização lenta) |

## Consultas

`OnsDiario`, `OnsHorario`, `Sabesp` e `Saisp` leem as fontes e devolvem uma tabela longa (chave, data, valor).
`Series` monta uma lista diária por chave; `FaixaDia` calcula a faixa operativa de cada dia (a publicada prevalece);
`Avaliar` reproduz `src/calculo.py` para cada regra e dia. As tabelas `Regras` e `Serie` são as únicas carregadas;
`Faixas`, `Metadados`, `Calendario`, `Recorte` e `Status` são tabelas calculadas em DAX.
