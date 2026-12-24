# Painel Power BI – Indicadores SOE (1ª versão)

Projeto Power BI no formato PBIP (modelo semântico em TMDL e relatório em PBIR), gerado por `ferramentas/gerar_pbip.py`.
Os dados vêm das tabelas CSV que `src/exportar_powerbi.py` publica no GitHub Pages a cada atualização do painel
(`https://mel030641.github.io/painel-regras-operacao/powerbi/`). O cálculo dos status é o mesmo do painel web: o Power BI só lê o resultado.

## Como abrir

1. Power BI Desktop atualizado (o formato PBIR é o padrão nas versões recentes; se o Desktop pedir, habilite em
   Arquivo > Opções > Recursos de visualização: "Formato de projeto do Power BI (.pbip)", "Armazenar modelo semântico no formato TMDL" e "Armazenar relatórios no formato PBIR").
2. Arquivo > Abrir > `Indicadores SOE.pbip`.
3. Página Inicial > Atualizar. A fonte é Web, acesso anônimo (o site é público).
4. **Não publicar no serviço por enquanto.** Esta versão é de teste local no Desktop. Quando for publicar, combinar antes com a CORSH o workspace e o nome. Não usar o nome `teste_monitoramento_rios`, que é o modelo do painel em produção no workspace SOE_CORSH. A fonte é Web pública, então a atualização agendada não precisaria de gateway.

O parâmetro `UrlDados` (Transformar dados > Gerenciar parâmetros) aponta para a pasta dos CSV.

## Tabelas

| Tabela | Origem | Conteúdo |
|---|---|---|
| Regras | regras.csv | uma linha por regra: sistema, ponto, norma, dispositivo, rótulo, frequência, unidade, último status |
| Serie | serie.csv | uma linha por regra e dia: status, valor, limite, folga, faixa, observação; contém as medidas |
| Status | calculada (DAX) | ordem, cor e sigla de cada status (mesmas cores do painel web) |
| Calendario | calculada (DAX) | datas do período da série, mês e ano |
| Recorte | calculada (DAX) | recortes rápidos de período do painel web (Último dia, 7 dias, 30 dias, Mês atual, Mês anterior, Ano, Ano anterior, Todo o histórico), contados do último dado do ONS; filtra Calendario nos dois sentidos |
| Eventos | eventos.csv | situações de controle de cheias e demais eventos cadastrados, por regra |
| Faixas | faixas.csv | faixa operativa vigente por reservatório no último dia calculado |
| Atos | atos.csv | atos complementares (outorga, comunicado, ofício, curva, valor mensal), um por regra |
| AtosCobertura | atos_cobertura.csv | cobertura mensal de cada regra pelo cadastro de atos (ato, lacuna, sem) |
| AtosRegra | atos_regra.csv | ato vigente no último dia calculado e próximo ato esperado, por regra |
| Metadados | metadados.csv | data do cálculo e último dado do ONS |

## Medidas principais

| Medida | Definição |
|---|---|
| ICG | (Atende + Tolerância) ÷ (Atende + Tolerância + Não atende), somado sobre dias-regra, sem peso. Controle de Cheias, Em curso, Sem dado, Não se aplica, Parâmetro pendente e regras informativas ficam fora (mesmo critério do painel web). |
| Avaliações | dias-regra que entram no ICG |
| Dias Não atende / Tolerância / Atende | contagens por status, só dias que entram no ICG |
| Dias em Controle de Cheias | dias-regra cobertos por situação declarada pelo ONS |
| Regras com não atendimento | regras distintas com ao menos um dia em Não atende no contexto |
| Pior status, Sigla do status, Cor do status | usados no mapa multitemporal (pior status do mês) |

## Páginas

Todas as páginas têm, no topo, o **Recorte** (como os botões de período do painel web; abre em "Ano") e o **Período** (intervalo de datas). Os dois ficam sincronizados entre as páginas, assim como Sistema e Norma. Para um intervalo livre, escolha "Todo o histórico" no Recorte e ajuste o Período.

1. **Síntese**: cartões de ICG e contagens; barra com a composição das avaliações (Atende, Tolerância, Não atende); faixas operativas vigentes; conformidade por escala temporal; ICG mensal; Não atende por sistema; avaliações por ano e status.
2. **Regras**: uma linha por regra com a situação mais recente (data, valor apurado, limite, folga, situação) e os dias em Não atende, em Tolerância e a conformidade no período. Filtros de situação mais recente e de ato complementar.
3. **Mapa de conformidade**: visual próprio "Mapa de conformidade SOE" (regra × mês, cor do pior status do mês, regras agrupadas por sistema, legenda clicável). O pacote fica em `Indicadores SOE.Report/CustomVisuals/` e a fonte em `ferramentas/visual_mapa_conformidade/`.
4. **Ocorrências**: dias em Não atende (regras informativas fora), com as colunas da aba Ocorrências do painel web e a observação do dia.
5. **Atos complementares**: situação por regra (ato vigente, meses sem ato no período, próximo ato esperado), calendário de cobertura regra × mês e lista de atos, como a aba do painel web. As três tabelas de atos ficam vazias até a primeira atualização do painel web depois da mesclagem, que passa a publicar os CSV.
6. **Detalhe da regra**: série diária do valor apurado e do limite, eventos cadastrados e ficha da regra. Escolha uma regra no filtro.
7. **Notas e documentos**: notas metodológicas do painel web e links para o painel web, o manual e o extrato em Excel.

## Layout

- As páginas usam "ajustar à largura" e têm altura própria (Síntese 1.330 px, Regras 2.700 px, Mapa 2.264 px, Atos 2.100 px, Ocorrências 1.000 px, Detalhe 830 px), para os visuais mostrarem todo o conteúdo sem barra de rolagem. A tabela de Ocorrências mantém a rolagem vertical, porque lista milhares de dias.
- Tabelas com largura fixa por coluna e quebra de linha; o gerador para com erro se as colunas não couberem no visual.

## Manutenção

- Não edite à mão os arquivos gerados: altere `ferramentas/gerar_pbip.py` e rode `python ferramentas/gerar_pbip.py`.
  Ajustes de layout feitos no Desktop são sobrescritos na próxima geração, a menos que sejam levados para o script.
- Para atualizar o visual do mapa: gere o .pbiviz no notebook (`ferramentas/visual_mapa_conformidade/gera_visual.py`), copie-o para `ferramentas/pbip_recursos/` (o gerador usa a versão mais recente) e rode `python ferramentas/gerar_pbip.py`.
- Outros visuais personalizados (.pbiviz) entram no relatório pelo Desktop (Visualizações > Obter mais visuais > Importar de um arquivo)
  e ficam em `Indicadores SOE.Report/CustomVisuals/`.
