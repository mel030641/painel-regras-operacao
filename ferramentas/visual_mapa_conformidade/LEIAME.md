# Visual "Mapa de conformidade SOE" (.pbiviz)

Matriz de calor: uma linha por regra (agrupada por sistema, se o campo Sistema for usado), uma coluna por mês e a
cor do pior status do mês. Criado em 23/12/2026 pelo método da skill `powerbi-ana`. Ainda não foi importado em
nenhum relatório.

## Arquivos

- `fonte\visual.ts`, `fonte\visual.less`, `fonte\capabilities.json`: o código do visual.
- `gera_visual.py`: copia a fonte para o projeto do kit (`%USERPROFILE%\pbiviz\mapaConformidadeSOE`), soma 1 à versão,
  empacota e copia o pacote para `dist\`.
- `dist\mapaSOE01.1.0.5.0.pbiviz`: o pacote atual. O guid passou a ser `mapaSOE01` em 23/12/2026: com o guid
  antigo (`mapaConformidadeSOE14B5FC589411478FB33947FF4A37363C`, pacote 1.0.4.0 ainda em `dist\`), o caminho do
  visual dentro do .pbip no OneDrive chegava a 318 caracteres e o Power BI Desktop não abria o projeto.
- `teste_sintetico.py` e `teste_sintetico.png`: teste do desenho fora do Power BI, com linhas fictícias.

## Campos

| Campo do visual | Sugestão no modelo Indicadores SOE |
|---|---|
| Sistema (opcional) | `Regras[sistema]` |
| Regra | `Regras[rotulo]` ou `Regras[regra_id]` |
| Mês | `Calendario[Mês]` (texto mmm/aaaa) ou `Calendario[Início do mês]` |
| Pior status (ordem) | medida `Serie[Pior status (ordem)]` |
| Dicas de ferramenta | quaisquer medidas extras |

Status: 1 Não atende, 2 Tolerância, 3 Atende, 4 Controle de Cheias, 5 Em curso, 6 Parâmetro pendente, 7 Sem dado,
8 Não se aplica, 9 Outro (cores e siglas da tabela `Status` do modelo; 8 e 9 sem cor). O mês é ordenado pela data
lida do valor (data, aaaamm, `jan/2026`, `2026-01`, `01/2026`); valor que não se lê como mês fica no fim, na ordem de chegada.

Na tela: legenda com a contagem de células por status; clique destaca um status, Ctrl ou Shift soma outro, "Mostrar
todos" limpa. O cabeçalho de cada sistema traz o pior status do mês entre as regras dele e recolhe ou abre o grupo.
Com muitas regras, a matriz rola e o cabeçalho dos meses e a coluna das regras ficam fixos.

## Pendência do kit

O `pbiviz package` avisa que o painel de formatação ("Format Pane") vai passar a ser exigido. Hoje o pacote sai mesmo
assim; quando a exigência valer, será preciso acrescentar um `getFormattingModel` ao visual.
