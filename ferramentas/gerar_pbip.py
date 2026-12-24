"""
gerar_pbip.py - Gera o projeto Power BI (formato PBIP: modelo semântico em TMDL e relatório em PBIR) do painel de regras.

O projeto lê as tabelas CSV que src/exportar_powerbi.py publica no GitHub Pages (pasta powerbi/ do site). Para abrir:
Power BI Desktop (versão com PBIP e PBIR habilitados) > Arquivo > Abrir > powerbi/Indicadores SOE.pbip > Atualizar.

Uso: python ferramentas/gerar_pbip.py [pasta_destino]          (padrão: powerbi/)
Dependências: biblioteca padrão. Rodar de novo sobrescreve o projeto gerado (não edite à mão o que este script gera;
ajustes de layout feitos no Power BI Desktop devem ser trazidos para cá ou o script deixa de ser a fonte).
"""
from __future__ import annotations

import json
import shutil
import sys
import uuid
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
NOME = "Indicadores SOE"
URL_DADOS = "https://mel030641.github.io/painel-regras-operacao/powerbi/"
NS = uuid.UUID("6f1c2a52-3c1e-4c1e-9a55-50e0a0a0a501")

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric"
VISUAL_SCHEMA = f"{SCHEMA}/item/report/definition/visualContainer/2.8.0/schema.json"
VERSAO_TEMA = {"visual": "1.8.97", "report": "2.0.97", "page": "1.3.97"}
RECURSOS = Path(__file__).resolve().parent / "pbip_recursos"
# Visual próprio do mapa (fonte em ferramentas/visual_mapa_conformidade; pacote gerado pelo kit pbiviz no notebook)
GUID_MAPA = "mapaSOE01"  # curto: o caminho no OneDrive passa de 260 caracteres com o guid longo

# Status do painel (mesmas cores do painel web, tema claro)
STATUS = [  # status, ordem, cor, cor de fundo, sigla
    ("Não atende", 1, "#C62F2F", "#F8DEDE", "✗"),
    ("Tolerância", 2, "#B97800", "#FBEFD2", "!"),
    ("Atende", 3, "#0C8A2E", "#DFF2E3", "✓"),
    ("Controle de Cheias", 4, "#1F5FA8", "#DDE9F7", "CC"),
    ("Em curso", 5, "#5B6B73", "#EEF2F4", "…"),
    ("Parâmetro pendente", 6, "#7A6FA8", "#E9EDEF", "PP"),
    ("Sem dado", 7, "#8A969D", "#F4F6F7", "SD"),
    ("Não se aplica", 8, "#C9D1D5", "#FFFFFF", ""),
    ("Outro", 9, "#B4BEC3", "#FFFFFF", "?"),
]


def gid(*partes: str) -> str:
    return str(uuid.uuid5(NS, "|".join(partes)))


def vid(*partes: str) -> str:
    return uuid.uuid5(NS, "|".join(partes)).hex[:20]


def escrever(p: Path, conteudo) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(conteudo, (dict, list)):
        conteudo = json.dumps(conteudo, ensure_ascii=False, indent=2) + "\n"
    p.write_text(conteudo, encoding="utf-8", newline="\n")


# ----------------------------------------------------------------------------------------------- modelo (TMDL)

def q(nome: str) -> str:
    """Nome TMDL: entre aspas simples quando tem caractere fora de [A-Za-z0-9_]."""
    return nome if nome.replace("_", "a").isalnum() and nome.isascii() else "'" + nome.replace("'", "''") + "'"


TIPOS = {"text": ("string", "type text"), "int": ("int64", "Int64.Type"), "num": ("double", "type number"),
         "date": ("dateTime", "type date"), "datetime": ("dateTime", "type datetime")}


def tabela_csv(nome: str, arquivo: str, colunas: list[tuple], medidas: str = "", ocultas=(), tolerante=False) -> str:
    """colunas: (nome_coluna, tipo, descrição opcional).
    tolerante: arquivo novo que pode ainda não estar publicado; sem o arquivo (ou sem alguma coluna) a tabela fica vazia."""
    linhas = [f"table {q(nome)}", f"\tlineageTag: {gid('t', nome)}", ""]
    if medidas:
        linhas.append(medidas)
    for c in colunas:
        col, tipo = c[0], c[1]
        dt, _ = TIPOS[tipo]
        if len(c) > 2 and c[2]:
            linhas.append(f"\t/// {c[2]}")
        linhas += [f"\tcolumn {q(col)}", f"\t\tdataType: {dt}"]
        if col in ocultas:
            linhas.append("\t\tisHidden")
        if tipo == "date":
            linhas.append("\t\tformatString: dd/mm/yyyy")
        elif tipo == "datetime":
            linhas.append("\t\tformatString: dd/mm/yyyy hh:nn")
        elif tipo == "num":
            linhas.append("\t\tformatString: #,0.00")
        elif tipo == "int":
            linhas.append("\t\tformatString: 0")
        linhas += [f"\t\tlineageTag: {gid('c', nome, col)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: {col}", "",
                   "\t\tannotation SummarizationSetBy = Automatic", ""]
        if tipo == "date":
            linhas += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]
    tipos_m = ", ".join(f'{{"{c[0]}", {TIPOS[c[1]][1]}}}' for c in colunas if c[1] != "datetime")
    extra = ""
    dts = [c[0] for c in colunas if c[1] == "datetime"]
    if dts:
        extra = ("\n\t\t\t\t\tDataHora = Table.TransformColumns(Tipos, {"
                 + ", ".join(f'{{"{c}", each if _ = null or _ = "" then null else DateTimeZone.RemoveZone(DateTimeZone.SwitchZone(DateTimeZone.FromText(_), -3)), type datetime}}' for c in dts)
                 + "})")
    ultimo = "DataHora" if dts else "Tipos"
    linhas += [
        f"\tpartition {q(nome)} = m",
        "\t\tmode: import",
        "\t\tsource =",
        "\t\t\t\tlet",
        *([f'\t\t\t\t\tFonte = Csv.Document(Web.Contents(UrlDados, [RelativePath = "{arquivo}"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
           "\t\t\t\t\tCabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),"] if not tolerante else [
          "\t\t\t\t\tLido = try Table.Buffer(Table.PromoteHeaders(Csv.Document(Web.Contents(UrlDados, "
          f'[RelativePath = "{arquivo}"]), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]), [PromoteAllScalars = true])) '
          f"otherwise #table({{{', '.join(chr(34) + c[0] + chr(34) for c in colunas)}}}, {{}}),",
          f"\t\t\t\t\tCabecalho = Table.SelectColumns(Lido, {{{', '.join(chr(34) + c[0] + chr(34) for c in colunas)}}}, MissingField.UseNull),"]),
        f"\t\t\t\t\tTipos = Table.TransformColumnTypes(Cabecalho, {{{tipos_m}}}, \"en-US\"){',' if dts else ''}{extra}",
        "\t\t\t\tin",
        f"\t\t\t\t\t{ultimo}",
        "",
        "\tannotation PBI_ResultType = Table",
        "",
    ]
    return "\n".join(linhas)


def medida(nome: str, expr: str, fmt: str | None = None, pasta: str | None = None, desc: str | None = None) -> str:
    out = []
    if desc:
        out.append(f"\t/// {desc}")
    if "\n" in expr:
        corpo = "\n".join("\t\t\t" + ln for ln in expr.strip().split("\n"))
        out.append(f"\tmeasure {q(nome)} =\n{corpo}")
    else:
        out.append(f"\tmeasure {q(nome)} = {expr}")
    if fmt:
        out.append(f"\t\tformatString: {fmt}")
    if pasta:
        out.append(f"\t\tdisplayFolder: {pasta}")
    out += [f"\t\tlineageTag: {gid('m', nome)}", ""]
    return "\n".join(out) + "\n"


MEDIDAS = "".join([
    medida("Avaliações", "SUM(Serie[conta_icg])", "#,0", "1. ICG",
           "Dias-regra avaliados (Atende, Tolerância ou Não atende), sem regras informativas"),
    medida("Conformes", "SUM(Serie[conforme])", "#,0", "1. ICG", "Dias-regra em Atende ou Tolerância"),
    medida("ICG", "DIVIDE([Conformes], [Avaliações])", "0.0%", "1. ICG",
           "Índice de conformidade geral: (Atende + Tolerância) / (Atende + Tolerância + Não atende), somado sobre dias-regra, sem peso"),
    medida("Dias Atende", 'CALCULATE([Avaliações], Serie[status] = "Atende")', "#,0", "2. Contagens"),
    medida("Dias Tolerância", 'CALCULATE([Avaliações], Serie[status] = "Tolerância")', "#,0", "2. Contagens"),
    medida("Dias Não atende", 'CALCULATE([Avaliações], Serie[status] = "Não atende")', "#,0", "2. Contagens"),
    medida("Dias em Controle de Cheias", 'CALCULATE(COUNTROWS(Serie), Serie[status] = "Controle de Cheias")', "#,0", "2. Contagens",
           "Dias-regra cobertos por situação de controle de cheias declarada pelo ONS (fora do ICG)"),
    medida("Regras avaliadas", "CALCULATE(DISTINCTCOUNT(Serie[regra_id]), Serie[conta_icg] = 1)", "#,0", "2. Contagens"),
    medida("Regras com não atendimento",
           'CALCULATE(DISTINCTCOUNT(Serie[regra_id]), Serie[status] = "Não atende", Serie[conta_icg] = 1)', "#,0", "2. Contagens"),
    # cartões: zero no lugar de "(Em branco)" quando não há dias no recorte
    medida("Cartão dias Não atende", "COALESCE([Dias Não atende], 0)", "#,0", "4. Cartões"),
    medida("Cartão dias Tolerância", "COALESCE([Dias Tolerância], 0)", "#,0", "4. Cartões"),
    medida("Cartão dias em Controle de Cheias", "COALESCE([Dias em Controle de Cheias], 0)", "#,0", "4. Cartões"),
    medida("Cartão regras com Não atende", "COALESCE([Regras com não atendimento], 0)", "#,0", "4. Cartões"),
    medida("Pior status (ordem)", "MIN(Serie[ordem_status])", "0", "3. Mapa",
           "1 = Não atende, 2 = Tolerância, 3 = Atende, 4 = Controle de Cheias, 5 = Em curso, 6 = Parâmetro pendente, 7 = Sem dado, 8 = Não se aplica"),
    medida("Pior status", "VAR o = [Pior status (ordem)]\nRETURN IF(NOT ISBLANK(o), LOOKUPVALUE('Status'[status], 'Status'[ordem], o))",
           None, "3. Mapa"),
    medida("Sigla do status", "VAR o = [Pior status (ordem)]\nRETURN IF(NOT ISBLANK(o), LOOKUPVALUE('Status'[sigla], 'Status'[ordem], o))",
           None, "3. Mapa"),
    medida("Cor do status", "VAR o = [Pior status (ordem)]\nRETURN IF(NOT ISBLANK(o), LOOKUPVALUE('Status'[cor], 'Status'[ordem], o))",
           None, "3. Mapa"),
    medida("Cor de fundo do status",
           "VAR o = [Pior status (ordem)]\nRETURN IF(NOT ISBLANK(o), LOOKUPVALUE('Status'[cor_fundo], 'Status'[ordem], o))", None, "3. Mapa"),
    medida("Valor médio", "AVERAGE(Serie[valor])", "#,0.00", "4. Série", "Valor apurado (média no período selecionado)"),
    medida("Limite médio", "AVERAGE(Serie[limite])", "#,0.00", "4. Série", "Limite da regra (média no período selecionado)"),
    medida("Folga média", "AVERAGE(Serie[folga])", "#,0.00", "4. Série"),
    # texto do período efetivo, como o "01/01/2026 a 23/12/2026" do painel web (a caixa de datas do segmentador
    # mostra o histórico inteiro mesmo com um recorte escolhido)
    medida("Período selecionado",
           'VAR i = MIN(Calendario[Data])\nVAR f = MAX(Calendario[Data])\nRETURN "Período: " & FORMAT(i, "dd/mm/yyyy") & " a " & FORMAT(f, "dd/mm/yyyy") & " · " & SELECTEDVALUE(Recorte[Recorte], "intervalo livre")',
           None, "0. Painel"),
    medida("Atualizado em",
           'VAR g = MAX(Metadados[gerado_em])\nRETURN "Cálculo de " & FORMAT(g, "dd/mm/yyyy hh:nn") & " · ONS até " & FORMAT(MAX(Metadados[ultimo_dado_ons]), "dd/mm/yyyy")',
           None, "5. Informações"),
])

COLS_REGRAS = [("regra_id", "text", "Identificador da regra (src/regras.py)"), ("sistema", "text"), ("ponto", "text"),
               ("grupo", "text"), ("norma", "text"), ("dispositivo", "text"), ("rotulo", "text", "Rótulo legível da regra"),
               ("descricao", "text"), ("frequencia", "text"), ("tipo", "text"), ("unidade", "text"), ("parametro", "text"),
               ("tolerancia", "num"), ("tolerancia_pp", "num"), ("informativa", "int", "1 = regra de acompanhamento, fora do ICG"),
               ("complementar", "int", "1 = depende de ato complementar"), ("vigencia_inicio", "date"), ("vigencia_fim", "date"),
               ("ultimo_data", "date"), ("ultimo_status", "text"), ("ultimo_valor", "num"), ("ultimo_limite", "num"),
               ("ultimo_folga", "num"), ("ultimo_obs", "text")]
COLS_SERIE = [("regra_id", "text"), ("data", "date"), ("status", "text"), ("ordem_status", "int"),
              ("conta_icg", "int", "1 quando o dia entra no ICG"), ("conforme", "int", "1 quando Atende ou Tolerância e entra no ICG"),
              ("valor", "num"), ("limite", "num"), ("folga", "num"), ("pct", "num"), ("faixa", "text"),
              ("origem_faixa", "text"), ("parcial", "text"), ("obs", "text")]
COLS_EVENTOS = [("evento_id", "text"), ("tipo", "text"), ("regra_id", "text"), ("inicio", "date"), ("fim", "date"),
                ("estado", "text"), ("obs", "text")]
COLS_FAIXAS = [("reservatorio", "text"), ("periodo", "text"), ("faixa", "text"), ("indice_faixa", "int"), ("origem", "text"),
               ("vu_referencia", "num"), ("url", "text")]
COLS_ATOS = [("ato_id", "text"), ("tipo", "text"), ("documento", "text"), ("data", "date"), ("sei", "text"), ("regra_id", "text"),
             ("vigencia_inicio", "date"), ("vigencia_fim", "date"), ("efeito", "text"), ("citacao", "text")]
COLS_COBERTURA = [("regra_id", "text"), ("mes", "date"), ("cobertura", "text", "ato = há ato vigente; lacuna = falta o ato; sem = mês não exige ato")]
COLS_ATOS_REGRA = [("regra_id", "text"), ("ato_vigente", "text"), ("proximo_status", "text"), ("proximo_prazo", "date"),
                   ("proximo_alvo", "text"), ("proximo_fonte", "text"), ("proximo_periodicidade", "text")]
COLS_META = [("gerado_em", "datetime"), ("periodo_inicio", "date"), ("periodo_fim", "date"), ("ultimo_dado_ons", "date")]


def tabela_status() -> str:
    linhas = ", ".join(f'{{"{s}", {o}, "{c}", "{cf}", "{sg}"}}' for s, o, c, cf, sg in STATUS)
    cols = [("status", "string"), ("ordem", "int64"), ("cor", "string"), ("cor_fundo", "string"), ("sigla", "string")]
    out = [f"table Status", f"\tlineageTag: {gid('t', 'Status')}", ""]
    for c, dt in cols:
        out += [f"\tcolumn {c}", f"\t\tdataType: {dt}", "\t\tisNameInferred", f"\t\tlineageTag: {gid('c', 'Status', c)}",
                "\t\tsummarizeBy: none", f"\t\tsourceColumn: [{c}]"]
        if c == "status":
            out.append("\t\tsortByColumn: ordem")
        out += ["", "\t\tannotation SummarizationSetBy = Automatic", ""]
    out += ["\tpartition Status = calculated", "\t\tmode: import", "\t\tsource =",
            '\t\t\t\tDATATABLE("status", STRING, "ordem", INTEGER, "cor", STRING, "cor_fundo", STRING, "sigla", STRING, {'
            + linhas + "})", "", "\tannotation PBI_Id = " + vid("Status"), ""]
    return "\n".join(out)


def tabela_calendario() -> str:
    cols = [("Data", "dateTime", "dd/mm/yyyy", None), ("Ano", "int64", "0", None), ("Mês nº", "int64", "0", None),
            ("Mês", "string", None, "Ano-mês"), ("Ano-mês", "int64", "0", None), ("Início do mês", "dateTime", "mm/yyyy", None)]
    out = ["table Calendario", f"\tlineageTag: {gid('t', 'Calendario')}", "\tdataCategory: Time", ""]
    for c, dt, fmt, sortby in cols:
        out += [f"\tcolumn {q(c)}", f"\t\tdataType: {dt}", "\t\tisNameInferred"]
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        if c == "Data":
            out.append("\t\tisKey")
        if c in ("Mês nº", "Ano-mês"):
            out.append("\t\tisHidden")
        out += [f"\t\tlineageTag: {gid('c', 'Calendario', c)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: [{c}]"]
        if sortby:
            out.append(f"\t\tsortByColumn: {q(sortby)}")
        out += ["", "\t\tannotation SummarizationSetBy = Automatic", ""]
        if dt == "dateTime":
            out += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]
    # sem dados (projeto recém-aberto, antes de atualizar) usa um dia fixo, para o CALENDAR não receber vazio
    expr = """VAR i = COALESCE(MIN(Serie[data]), DATE(2017, 10, 1))
VAR f = COALESCE(MAX(Serie[data]), i)
RETURN
    ADDCOLUMNS(
        SELECTCOLUMNS(CALENDAR(i, f), "Data", [Date]),
        "Ano", YEAR([Data]),
        "Mês nº", MONTH([Data]),
        "Mês", FORMAT([Data], "mmm/yyyy"),
        "Ano-mês", YEAR([Data]) * 100 + MONTH([Data]),
        "Início do mês", DATE(YEAR([Data]), MONTH([Data]), 1)
    )"""
    out += ["\tpartition Calendario = calculated", "\t\tmode: import", "\t\tsource =",
            "\n".join("\t\t\t\t" + ln for ln in expr.split("\n")), ""]
    return "\n".join(out)


# valores da situação mais recente, para a matriz da página Regras (em branco no nível do sistema)
MEDIDAS_REGRA = "".join([
    medida("Norma da regra", "SELECTEDVALUE(Regras[norma])", None, "6. Regra"),
    medida("Data da situação", "SELECTEDVALUE(Regras[ultimo_data])", "dd/mm/yyyy", "6. Regra"),
    medida("Valor apurado (último)", "SELECTEDVALUE(Regras[ultimo_valor])", "#,0.00", "6. Regra"),
    medida("Limite (último)", "SELECTEDVALUE(Regras[ultimo_limite])", "#,0.00", "6. Regra"),
    medida("Folga (última)", "SELECTEDVALUE(Regras[ultimo_folga])", "#,0.00", "6. Regra"),
    medida("Unidade da regra", "SELECTEDVALUE(Regras[unidade])", None, "6. Regra"),
    medida("Situação mais recente", "SELECTEDVALUE(Regras[ultimo_status])", None, "6. Regra"),
])


# recortes rápidos do painel web (web/painel.html, aplicarPreset): data de referência = último dado do ONS
RECORTES = ["Último dia", "7 dias", "30 dias", "Mês atual", "Mês anterior", "Ano", "Ano anterior", "Todo o histórico"]
RECORTE_PADRAO = "Ano"


def tabela_recorte() -> str:
    """Uma linha por (recorte, dia). Liga em Calendario[Data] com filtro nos dois sentidos: escolher um recorte filtra as datas.
    Usa Serie e Metadados (e não Calendario) para não criar dependência circular com a relação."""
    cols = [("Recorte", "string", None, "Ordem", False), ("Ordem", "int64", "0", None, True), ("Data", "dateTime", "dd/mm/yyyy", None, False)]
    out = ["table Recorte", f"\tlineageTag: {gid('t', 'Recorte')}", ""]
    for c, dt, fmt, sortby, oculta in cols:
        out += [f"\tcolumn {q(c)}", f"\t\tdataType: {dt}", "\t\tisNameInferred"]
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        if oculta:
            out.append("\t\tisHidden")
        out += [f"\t\tlineageTag: {gid('c', 'Recorte', c)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: [{c}]"]
        if sortby:
            out.append(f"\t\tsortByColumn: {q(sortby)}")
        out += ["", "\t\tannotation SummarizationSetBy = Automatic", ""]
        if dt == "dateTime":
            out += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]
    expr = """VAR i0 = COALESCE(MIN(Serie[data]), DATE(2017, 10, 1))
VAR ref = COALESCE(MAX(Metadados[ultimo_dado_ons]), MAX(Serie[data]), i0)
VAR iniMes = DATE(YEAR(ref), MONTH(ref), 1)
VAR fimMesAnt = iniMes - 1
VAR iniMesAnt = DATE(YEAR(fimMesAnt), MONTH(fimMesAnt), 1)
VAR a = YEAR(ref)
VAR recortes =
    UNION(
        ROW("Recorte", "Último dia", "Ordem", 1, "Ini", ref, "Fim", ref),
        ROW("Recorte", "7 dias", "Ordem", 2, "Ini", ref - 6, "Fim", ref),
        ROW("Recorte", "30 dias", "Ordem", 3, "Ini", ref - 29, "Fim", ref),
        ROW("Recorte", "Mês atual", "Ordem", 4, "Ini", iniMes, "Fim", ref),
        ROW("Recorte", "Mês anterior", "Ordem", 5, "Ini", iniMesAnt, "Fim", fimMesAnt),
        ROW("Recorte", "Ano", "Ordem", 6, "Ini", DATE(a, 1, 1), "Fim", ref),
        ROW("Recorte", "Ano anterior", "Ordem", 7, "Ini", DATE(a - 1, 1, 1), "Fim", DATE(a - 1, 12, 31)),
        ROW("Recorte", "Todo o histórico", "Ordem", 8, "Ini", i0, "Fim", ref)
    )
RETURN
    SELECTCOLUMNS(
        GENERATE(recortes, CALENDAR(MAX(i0, [Ini]), MAX(i0, [Fim]))),
        "Recorte", [Recorte],
        "Ordem", [Ordem],
        "Data", [Date]
    )"""
    out += ["\tpartition Recorte = calculated", "\t\tmode: import", "\t\tsource =",
            "\n".join("\t\t\t\t" + ln for ln in expr.split("\n")), ""]
    return "\n".join(out)


def conferir_nomes() -> None:
    """O Power BI recusa medida com o mesmo nome (sem diferenciar maiúsculas) de uma coluna da tabela."""
    import re
    medidas = {m.lower() for m in re.findall(r"\tmeasure '?([^'=]+?)'? =", MEDIDAS)}
    conflito = medidas & {c[0].lower() for c in COLS_SERIE}
    if conflito:
        sys.exit(f"[erro] medidas com nome de coluna da tabela Serie: {sorted(conflito)}")


def gerar_modelo(base: Path) -> None:
    conferir_nomes()
    sm = base / f"{NOME}.SemanticModel"
    escrever(sm / ".platform", {"$schema": f"{SCHEMA}/gitIntegration/platformProperties/2.0.0/schema.json",
                                "metadata": {"type": "SemanticModel", "displayName": NOME},
                                "config": {"version": "2.0", "logicalId": gid("semanticmodel")}})
    escrever(sm / "definition.pbism", {"$schema": f"{SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json",
                                       "version": "4.2", "settings": {}})
    d = sm / "definition"
    escrever(d / "database.tmdl", "database\n\tcompatibilityLevel: 1601\n\n")
    tabelas = ["Regras", "Serie", "Status", "Calendario", "Recorte", "Eventos", "Faixas", "Atos", "AtosCobertura", "AtosRegra", "Metadados"]
    escrever(d / "model.tmdl", "\n".join([
        "model Model",
        "\tculture: pt-BR",
        "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tdiscourageImplicitMeasures",
        "\tsourceQueryCulture: pt-BR",
        "\tdataAccessOptions",
        "\t\tlegacyRedirects",
        "\t\treturnErrorValuesAsNull",
        "",
        "annotation __PBI_TimeIntelligenceEnabled = 0",
        "",
        'annotation PBI_QueryOrder = ["UrlDados","Regras","Serie","Eventos","Faixas","Atos","AtosCobertura","AtosRegra","Metadados"]',
        "",
        'annotation PBI_ProTooling = ["DevMode"]',
        "",
        *[f"ref table {t}" for t in tabelas],
        "",
        "ref cultureInfo pt-BR",
        "",
    ]))
    escrever(d / "cultures" / "pt-BR.tmdl", "cultureInfo pt-BR\n\n")
    escrever(d / "expressions.tmdl", "\n".join([
        "/// Endereço da pasta com os CSV do painel (GitHub Pages). Para testar com arquivos locais, troque pelo endereço de um servidor local.",
        "expression UrlDados =",
        f'\t\t"{URL_DADOS}" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]',
        f"\tlineageTag: {gid('e', 'UrlDados')}",
        "",
        "\tannotation PBI_ResultType = Text",
        "",
    ]))
    t = d / "tables"
    escala = ("\tcolumn 'Escala temporal' = SWITCH(Regras[frequencia], \"horaria\", \"Intradiária (horária)\", "
              "\"diaria\", \"Diária\", \"semanal\", \"Semana operativa\", \"mensal\", \"Mensal\", \"anual\", \"Anual\", "
              "\"periodo\", \"Período sazonal\", Regras[frequencia])\n"
              f"\t\tdataType: string\n\t\tlineageTag: {gid('c', 'Regras', 'Escala temporal')}\n\t\tsummarizeBy: none\n\n"
              "\t\tannotation SummarizationSetBy = Automatic\n\n")
    escrever(t / "Regras.tmdl", tabela_csv("Regras", "regras.csv", COLS_REGRAS,
                                           medidas=medida("Nº de regras", "COUNTROWS(Regras)", "#,0", "2. Contagens") + MEDIDAS_REGRA + escala))
    escrever(t / "Serie.tmdl", tabela_csv("Serie", "serie.csv", COLS_SERIE, medidas=MEDIDAS,
                                          ocultas=("ordem_status", "conta_icg", "conforme")))
    escrever(t / "Eventos.tmdl", tabela_csv("Eventos", "eventos.csv", COLS_EVENTOS))
    escrever(t / "Faixas.tmdl", tabela_csv("Faixas", "faixas.csv", COLS_FAIXAS))
    escrever(t / "Metadados.tmdl", tabela_csv("Metadados", "metadados.csv", COLS_META))
    rotulo_st = ('SWITCH(SELECTEDVALUE(AtosRegra[proximo_status]), "em_dia", "Em dia", "aguardando", "Aguardando", "atrasado", "Atrasado", '
                 '"eventual", "Eventual", "sem", "Sem ato esperado", SELECTEDVALUE(AtosRegra[proximo_status]))')
    escrever(t / "Atos.tmdl", tabela_csv("Atos", "atos.csv", COLS_ATOS, tolerante=True,
                                         medidas=medida("Nº de atos", "DISTINCTCOUNT(Atos[ato_id])", "#,0", "5. Atos")))
    escrever(t / "AtosCobertura.tmdl", tabela_csv("AtosCobertura", "atos_cobertura.csv", COLS_COBERTURA, tolerante=True, medidas=(
        medida("Cobertura do mês", 'VAR c = MAX(AtosCobertura[cobertura])\nRETURN SWITCH(c, "lacuna", "✗", "ato", "✓", "sem", "·")',
               None, "5. Atos", "✓ ato vigente no mês; ✗ lacuna (dia em Parâmetro pendente); · mês sem exigência de ato")
        + medida("Meses sem ato", 'CALCULATE(COUNTROWS(AtosCobertura), AtosCobertura[cobertura] = "lacuna")', "#,0", "5. Atos"))))
    escrever(t / "AtosRegra.tmdl", tabela_csv("AtosRegra", "atos_regra.csv", COLS_ATOS_REGRA, tolerante=True,
                                              medidas=medida("Próximo ato (situação)", rotulo_st, None, "5. Atos")))
    escrever(t / "Status.tmdl", tabela_status())
    escrever(t / "Calendario.tmdl", tabela_calendario())
    escrever(t / "Recorte.tmdl", tabela_recorte())
    rel = [("Recorte", "Data", "Calendario", "Data", "ambos"),("Serie", "regra_id", "Regras", "regra_id", True), ("Serie", "data", "Calendario", "Data", True),
           ("Serie", "status", "Status", "status", True), ("Eventos", "regra_id", "Regras", "regra_id", True),
           ("Atos", "regra_id", "Regras", "regra_id", True), ("AtosCobertura", "regra_id", "Regras", "regra_id", True),
           ("AtosCobertura", "mes", "Calendario", "Data", True), ("AtosRegra", "regra_id", "Regras", "regra_id", True)]
    linhas = []
    for a, ca, b, cb, ativo in rel:
        linhas += [f"relationship {gid('r', a, ca, b, cb)}"]
        if not ativo:
            linhas.append("\tisActive: false")
        if ativo == "ambos":  # o recorte escolhido filtra o calendário
            linhas.append("\tcrossFilteringBehavior: bothDirections")
        linhas += [f"\tfromColumn: {a}.{q(ca)}", f"\ttoColumn: {b}.{q(cb)}", ""]
    escrever(d / "relationships.tmdl", "\n".join(linhas))


# ----------------------------------------------------------------------------------------------- relatório (PBIR)

def lit(v) -> dict:
    if isinstance(v, bool):
        s = "true" if v else "false"
    elif isinstance(v, int):
        s = f"{v}L"
    elif isinstance(v, float):
        s = f"{v}D"
    else:
        s = "'" + str(v).replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": s}}}


def col(tabela: str, coluna: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": tabela}}, "Property": coluna}}


def med(tabela: str, nome: str) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": tabela}}, "Property": nome}}


def proj(campo: dict, ativo: bool | None = None, nome: str | None = None, exibir: str | None = None) -> dict:
    k = "Column" if "Column" in campo else "Measure"
    ref = f"{campo[k]['Expression']['SourceRef']['Entity']}.{campo[k]['Property']}"
    p = {"field": campo, "queryRef": ref, "nativeQueryRef": nome or campo[k]["Property"]}
    if exibir:  # cabeçalho legível no lugar do nome técnico da coluna
        p["displayName"] = exibir
    if ativo is not None:
        p["active"] = ativo
    return p


def titulo(texto: str) -> dict:
    return {"title": [{"properties": {"show": lit(True), "text": lit(texto)}}]}


class Pagina:
    def __init__(self, nome: str, exibicao: str, altura: int = 720):
        # altura > 720: a página cresce para baixo (exibição "ajustar à largura") e os visuais ficam sem rolagem
        self.nome, self.exibicao, self.altura, self.visuais, self.z = nome, exibicao, altura, [], 0
        self.filtros: list[dict] = []

    def add(self, tipo: str, x, y, w, h, query=None, objects=None, container=None, filtros=None, sort=None, chave="", sincronia=None,
            extra=None):
        self.z += 1000
        v = {"visualType": tipo}
        if query:
            v["query"] = {"queryState": query}
            if sort:
                v["query"]["sortDefinition"] = {"sort": sort, "isDefaultSort": True}
        if objects:
            v["objects"] = objects
        if container:
            v["visualContainerObjects"] = container
        if sincronia:  # segmentadores com o mesmo grupo mantêm a mesma seleção em todas as páginas
            v["syncGroup"] = {"groupName": sincronia, "fieldChanges": True, "filterChanges": True}
        if extra:
            v.update(extra)
        v["drillFilterOtherVisuals"] = True
        nome = vid(self.nome, tipo, chave or str(self.z))
        d = {"$schema": VISUAL_SCHEMA, "name": nome,
             "position": {"x": x, "y": y, "z": self.z, "height": h, "width": w, "tabOrder": self.z}, "visual": v}
        if filtros:
            d["filterConfig"] = {"filters": filtros}
        self.visuais.append(d)


def texto(p: Pagina, x, y, w, h, linhas: list[tuple[str, str, bool]], chave: str):
    pars = [{"textRuns": [{"value": t, "textStyle": {"fontSize": tam, **({"fontWeight": "bold"} if neg else {}), "color": "#1F2A30"}}]}
            for t, tam, neg in linhas]
    p.add("textbox", x, y, w, h, objects={"general": [{"properties": {"paragraphs": pars}}]}, chave=chave)


def cartao(p: Pagina, x, y, w, h, tabela, medida_, rotulo, chave):
    p.add("card", x, y, w, h, query={"Values": {"projections": [proj(med(tabela, medida_))]}},
          objects={"labels": [{"properties": {"fontSize": lit(24.0)}}],
                   "categoryLabels": [{"properties": {"show": lit(False)}}]},
          container=titulo(rotulo) | {"background": [{"properties": {"show": lit(True)}}]}, chave=chave)


def segmentador(p: Pagina, x, y, w, h, tabela, coluna, rotulo, modo="Dropdown", chave="", filtro_inicio=None, unico=False,
                sincronia=None, valor_inicial=None):
    objs = {"data": [{"properties": {"mode": lit(modo)}}], "header": [{"properties": {"show": lit(False)}}]}
    if unico:  # seleção obrigatória de um único item
        objs["selection"] = [{"properties": {"singleSelect": lit(True), "strictSingleSelect": lit(True)}}]
    if filtro_inicio:
        objs["general"] = [{"properties": {"filter": {"filter": {
            "Version": 2, "From": [{"Name": "c", "Entity": tabela, "Type": 0}],
            "Where": [{"Condition": {"And": {
                "Left": {"Comparison": {"ComparisonKind": 2, "Left": {"Column": {"Expression": {"SourceRef": {"Source": "c"}}, "Property": coluna}},
                                        "Right": {"Literal": {"Value": f"datetime'{filtro_inicio}T00:00:00'"}}}},
                "Right": {"Comparison": {"ComparisonKind": 3, "Left": {"Column": {"Expression": {"SourceRef": {"Source": "c"}}, "Property": coluna}},
                                         "Right": {"Literal": {"Value": "datetime'2100-01-01T00:00:00'"}}}}}}}]}}}}]
    if valor_inicial is not None:
        objs["general"] = [{"properties": {"filter": {"filter": {
            "Version": 2, "From": [{"Name": "c", "Entity": tabela, "Type": 0}],
            "Where": [{"Condition": {"In": {
                "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "c"}}, "Property": coluna}}],
                "Values": [[lit(valor_inicial)["expr"]]]}}}]}}}}]
    p.add("slicer", x, y, w, h, query={"Values": {"projections": [proj(col(tabela, coluna), True)]}},
          objects=objs, container=titulo(rotulo), chave=chave, sincronia=sincronia)


def filtro_in(tabela: str, coluna: str, valores: list, nome: str) -> dict:
    return {"name": nome, "field": col(tabela, coluna), "type": "Categorical",
            "filter": {"Version": 2, "From": [{"Name": "t", "Entity": tabela, "Type": 0}],
                       "Where": [{"Condition": {"In": {
                           "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": coluna}}],
                           "Values": [[lit(v)["expr"]] for v in valores]}}}]},
            "howCreated": "User"}


def cores_status(tabela="Status", coluna="status") -> list:
    out = []
    for s, _, cor, _, _ in STATUS[:8]:  # cor fixa para cada status (sem herdar a paleta do tema)
        out.append({"properties": {"fill": {"solid": {"color": lit(cor)}}},
                    "selector": {"data": [{"scopeId": {"Comparison": {"ComparisonKind": 0, "Left": col(tabela, coluna),
                                                                      "Right": {"Literal": {"Value": f"'{s}'"}}}}}]}})
    return out


Y_FILTROS, Y_CONTEUDO = 76, 158  # abaixo do cabeçalho de duas linhas


def cabecalho(p: Pagina, subtitulo: str):
    texto(p, 16, 4, 850, 68, [("Conformidade das regras de operação de reservatórios", "16pt", True),
                              (f"SOE/ANA · {subtitulo}", "10pt", False)], "titulo")
    p.add("card", 880, 4, 384, 34, query={"Values": {"projections": [proj(med("Serie", "Atualizado em"))]}},
          objects={"labels": [{"properties": {"fontSize": lit(10.0), "color": {"solid": {"color": lit("#5B6B73")}}}}],
                   "categoryLabels": [{"properties": {"show": lit(False)}}]}, chave="atualizado")
    p.add("card", 880, 38, 384, 34, query={"Values": {"projections": [proj(med("Serie", "Período selecionado"))]}},
          objects={"labels": [{"properties": {"fontSize": lit(10.0), "color": {"solid": {"color": lit("#1F2A30")}}}}],
                   "categoryLabels": [{"properties": {"show": lit(False)}}]}, chave="periodo_txt")


def filtros_tempo(p: Pagina, largura_periodo=330):
    """Recorte rápido (como os botões do painel web) e intervalo de datas; os dois ficam sincronizados entre as páginas."""
    segmentador(p, 16, Y_FILTROS, 180, 70, "Recorte", "Recorte", "Recorte", chave="recorte", unico=True,
                sincronia="recorte", valor_inicial=RECORTE_PADRAO)
    # ajuste fino dentro do recorte; a caixa de datas do Power BI não acompanha o recorte, por isso o período efetivo
    # aparece no cartão "Período selecionado" do cabeçalho
    segmentador(p, 208, Y_FILTROS, largura_periodo, 70, "Recorte", "Data", "Ajuste fino das datas (opcional)", "Between", "periodo", sincronia="periodo")
    return 208 + largura_periodo + 12


def filtros_padrao(p: Pagina):
    x = filtros_tempo(p)
    segmentador(p, x, Y_FILTROS, 230, 70, "Regras", "sistema", "Sistema hídrico", chave="sistema", sincronia="sistema")
    segmentador(p, x + 242, Y_FILTROS, 250, 70, "Regras", "norma", "Norma", chave="norma", sincronia="norma")
    segmentador(p, x + 504, Y_FILTROS, 1264 - (x + 504), 70, "Status", "status", "Status", chave="status")


def filtro_desde(tabela_: str, coluna: str, inicio: str, nome: str) -> dict:
    """Filtro de página "a partir de": o segmentador de intervalo da página passa a mostrar essa data como início."""
    return {"name": nome, "field": col(tabela_, coluna), "type": "Advanced",
            "filter": {"Version": 2, "From": [{"Name": "c", "Entity": tabela_, "Type": 0}],
                       "Where": [{"Condition": {"Comparison": {
                           "ComparisonKind": 2,
                           "Left": {"Column": {"Expression": {"SourceRef": {"Source": "c"}}, "Property": coluna}},
                           "Right": {"Literal": {"Value": f"datetime'{inicio}T00:00:00'"}}}}}]},
            "howCreated": "User"}


def tabela(p: Pagina, x, y, w, h, campos: list[tuple[dict, float, str]], rotulo: str, chave: str, sort=None, filtros=None):
    """Tabela com largura fixa por coluna e quebra de linha: o texto aparece inteiro, sem rolagem lateral."""
    larguras = []
    for c, larg, _ in campos:
        k = "Column" if "Column" in c else "Measure"
        larguras.append({"properties": {"value": lit(float(larg))},
                         "selector": {"metadata": f"{c[k]['Expression']['SourceRef']['Entity']}.{c[k]['Property']}"}})
    soma = sum(larg for _, larg, _ in campos)
    if soma > w - 24:
        sys.exit(f"[erro] colunas da tabela {chave} somam {soma} px, mais do que a largura {w} do visual")
    p.add("tableEx", x, y, w, h, query={"Values": {"projections": [proj(c, exibir=n) for c, _, n in campos]}},
          objects={"columnWidth": larguras,
                   "values": [{"properties": {"wordWrap": lit(True)}}],
                   "columnHeaders": [{"properties": {"wordWrap": lit(True)}}]},
          sort=sort, filtros=filtros, container=titulo(rotulo), chave=chave)


def pagina_sintese() -> Pagina:
    p = Pagina("sintese", "Síntese", altura=1330)
    cabecalho(p, "síntese do período")
    filtros_padrao(p)
    cards = [("ICG", "ICG"), ("Avaliações", "Avaliações (dias-regra)"), ("Cartão dias Não atende", "Dias em Não atende"),
             ("Cartão regras com Não atende", "Regras com Não atende"),
             ("Cartão dias em Controle de Cheias", "Dias em Controle de Cheias")]
    w = (1248 - 4 * 12) / 5
    for i, (m, r) in enumerate(cards):
        cartao(p, 16 + i * (w + 12), Y_CONTEUDO, w, 84, "Serie", m, r, f"card{i}")
    # barra do índice (como a barra empilhada do painel web): Atende, Tolerância e Não atende em proporção
    p.add("hundredPercentStackedBarChart", 16, 254, 1248, 96,
          query={"Series": {"projections": [proj(col("Status", "status"))]},
                 "Y": {"projections": [proj(med("Serie", "Avaliações"))]}},
          objects={"dataPoint": cores_status(), "legend": [{"properties": {"showTitle": lit(False), "position": lit("Top")}}],
                   "categoryAxis": [{"properties": {"show": lit(False)}}],
                   "valueAxis": [{"properties": {"show": lit(False)}}],
                   "labels": [{"properties": {"show": lit(True)}}]},
          container=titulo("Composição das avaliações (base do ICG)"), chave="icg_barra")
    tabela(p, 16, 362, 620, 320, [(col("Faixas", "reservatorio"), 210, "Reservatório / sistema"), (col("Faixas", "faixa"), 150, "Faixa"),
                                  (col("Faixas", "origem"), 110, "Origem"), (col("Faixas", "periodo"), 110, "Período")],
           "Faixas operativas vigentes (não dependem do período nem dos filtros)", "faixas")
    tabela(p, 648, 362, 616, 320, [(col("Regras", "Escala temporal"), 140, "Escala temporal"),
                                   (med("Serie", "Regras avaliadas"), 66, "Regras"), (med("Serie", "Avaliações"), 80, "Avaliações"),
                                   (med("Serie", "Dias Atende"), 68, "Atende"), (med("Serie", "Dias Tolerância"), 76, "Tolerância"),
                                   (med("Serie", "Dias Não atende"), 76, "Não atende"), (med("Serie", "ICG"), 70, "ICG")],
           "Conformidade por escala temporal", "escalas")
    p.add("lineChart", 16, 694, 620, 360,
          query={"Category": {"projections": [proj(col("Calendario", "Início do mês"), True)]},
                 "Y": {"projections": [proj(med("Serie", "ICG"))]}},
          sort=[{"field": col("Calendario", "Início do mês"), "direction": "Ascending"}],
          container=titulo("ICG mensal"), chave="icg_mes")
    # 11 sistemas: altura suficiente para todas as barras sem rolagem
    p.add("clusteredBarChart", 648, 694, 616, 360,
          query={"Category": {"projections": [proj(col("Regras", "sistema"), True)]},
                 "Y": {"projections": [proj(med("Serie", "Dias Não atende"))]}},
          sort=[{"field": med("Serie", "Dias Não atende"), "direction": "Descending"}],
          objects={"dataPoint": [{"properties": {"fill": {"solid": {"color": lit("#C62F2F")}}}}],
                   "categoryAxis": [{"properties": {"showAxisTitle": lit(False), "maxMarginFactor": lit(40)}}],
                   "valueAxis": [{"properties": {"showAxisTitle": lit(False)}}]},
          container=titulo("Dias em Não atende por sistema"), chave="nao_sistema")
    # largura total: a legenda dos status cabe numa linha
    p.add("columnChart", 16, 1066, 1248, 248,
          query={"Category": {"projections": [proj(col("Calendario", "Ano"), True)]},
                 "Series": {"projections": [proj(col("Status", "status"))]},
                 "Y": {"projections": [proj(med("Serie", "Avaliações"))]}},
          sort=[{"field": col("Calendario", "Ano"), "direction": "Ascending"}],
          objects={"dataPoint": cores_status(), "legend": [{"properties": {"showTitle": lit(False)}}]},
          container=titulo("Avaliações por ano e status"), chave="aval_ano")
    return p


def sparkline(medida_: dict, agrupar: dict) -> dict:
    return {"SparklineData": {"Measure": medida_, "Groupings": [agrupar]}}


def pagina_regras() -> Pagina:
    """Equivalente à aba Regras do painel web: sistemas que abrem nas regras, situação mais recente, minigráfico da série
    no período e conformidade."""
    p = Pagina("regras", "Regras", altura=2700)
    cabecalho(p, "regras por sistema hídrico: situação mais recente, série e conformidade no período")
    x = filtros_tempo(p)
    segmentador(p, x, Y_FILTROS, 230, 70, "Regras", "sistema", "Sistema hídrico", chave="sistema", sincronia="sistema")
    segmentador(p, x + 242, Y_FILTROS, 250, 70, "Regras", "ultimo_status", "Situação mais recente", chave="ultimo")
    segmentador(p, x + 504, Y_FILTROS, 1264 - (x + 504), 70, "Regras", "complementar", "Ato complementar",
                chave="compl")
    texto(p, 16, Y_CONTEUDO, 1248, 30, [("Clique no + do sistema para abrir as regras (botão direito > Expandir > Tudo abre todos). "
                                         "Valor, limite, folga e situação são os do último dia avaliado; o minigráfico mostra o valor "
                                         "apurado no período.", "10pt", False)], "dica")
    # norma e unidade já estão no rótulo da regra e na dica; ficam fora para a matriz caber sem rolagem lateral
    valores = [(med("Regras", "Valor apurado (último)"), "Valor"), (med("Regras", "Limite (último)"), "Limite"),
               (med("Regras", "Folga (última)"), "Folga"), (med("Regras", "Situação mais recente"), "Situação"),
               (sparkline(med("Serie", "Valor médio"), col("Calendario", "Data")), "Série no período"),
               (med("Serie", "Dias Não atende"), "Dias Não atende"), (med("Serie", "ICG"), "ICG")]
    larguras = {"Valor": 76, "Limite": 70, "Folga": 66, "Situação": 100, "Série no período": 130, "Dias Não atende": 76, "ICG": 70}
    projs = []
    for campo, nome in valores:
        if "SparklineData" in campo:
            projs.append({"field": campo, "queryRef": "Serie.Valor médio (minigráfico)", "nativeQueryRef": "Série no período",
                          "displayName": nome})
        else:
            projs.append(proj(campo, exibir=nome))
    p.add("pivotTable", 16, Y_CONTEUDO + 36, 1248, 2700 - Y_CONTEUDO - 52,
          query={"Rows": {"projections": [proj(col("Regras", "sistema"), True, exibir="Sistema"),
                                          proj(col("Regras", "rotulo"), True, exibir="Ponto de controle / regra")]},
                 "Values": {"projections": projs}},
          objects={"rowHeaders": [{"properties": {"wordWrap": lit(True), "showExpandCollapseButtons": lit(True)}}],
                   "columnHeaders": [{"properties": {"wordWrap": lit(True), "autoSizeColumnWidth": lit(False)}}],
                   "values": [{"properties": {"wordWrap": lit(True)}}],
                   "subTotals": [{"properties": {"rowSubtotals": lit(True)}}],
                   # largura fixa: os nomes longos das regras quebram em linhas em vez de empurrar as colunas
                   "columnWidth": [{"properties": {"value": lit(float(larguras[pr.get("displayName", "")]))},
                                    "selector": {"metadata": pr["queryRef"]}} for pr in projs if pr.get("displayName") in larguras]
                                  + [{"properties": {"value": lit(560.0)}, "selector": {"metadata": "Regras.rotulo"}}]},
          container=titulo("Regras por sistema hídrico"), chave="regras_matriz",
          # abre recolhida nos sistemas, como no painel web
          extra={"expansionStates": [{"roles": ["Rows"], "levels": [
              {"queryRefs": ["Regras.sistema"], "isCollapsed": True, "identityKeys": [col("Regras", "sistema")]},
              {"queryRefs": ["Regras.rotulo"], "isCollapsed": True, "identityKeys": [col("Regras", "rotulo")]}], "root": {}}]})
    return p


# mapa: 71 regras em 11 sistemas, com linhas de 24-26 px; a página cresce para o visual mostrar tudo sem rolagem
ALTURA_MAPA = 2090


def pagina_mapa() -> Pagina:
    p = Pagina("mapa", "Mapa de conformidade", altura=Y_CONTEUDO + ALTURA_MAPA + 16)
    cabecalho(p, "conformidade por regra e período, como o mapa multitemporal do painel web")
    filtros_padrao(p)
    p.add(GUID_MAPA, 16, Y_CONTEUDO, 1248, ALTURA_MAPA,
          query={"sistema": {"projections": [proj(col("Regras", "sistema"))]},
                 "regra": {"projections": [proj(col("Regras", "rotulo"))]},
                 "data": {"projections": [proj(col("Calendario", "Data"))]},
                 "status": {"projections": [proj(med("Serie", "Pior status (ordem)"))]},
                 "aval": {"projections": [proj(med("Serie", "Avaliações"))]},
                 "nao": {"projections": [proj(med("Serie", "Dias Não atende"))]},
                 "tol": {"projections": [proj(med("Serie", "Dias Tolerância"))]}},
          container=titulo("Mapa multitemporal (regra × período)"), chave="mapa_visual")
    return p


def pagina_ocorrencias() -> Pagina:
    p = Pagina("ocorrencias", "Ocorrências", altura=1000)
    cabecalho(p, "dias em Não atende (regras de acompanhamento fora)")
    filtros_padrao(p)
    # mesmas colunas da aba Ocorrências do painel web, mais a observação do dia
    campos = [(col("Serie", "data"), 86, "Data"), (col("Regras", "sistema"), 96, "Sistema"), (col("Regras", "ponto"), 140, "Ponto"),
              (col("Regras", "norma"), 120, "Norma"), (col("Regras", "descricao"), 200, "Regra"),
              (col("Regras", "parametro"), 90, "Parâmetro"), (col("Serie", "valor"), 58, "Valor"),
              (col("Serie", "limite"), 58, "Limite"), (col("Serie", "folga"), 58, "Desvio"), (col("Regras", "unidade"), 62, "Unidade"),
              (col("Serie", "obs"), 252, "Observação")]
    tabela(p, 16, Y_CONTEUDO, 1248, 1000 - Y_CONTEUDO - 16, campos, "Ocorrências de não atendimento", "tabela",
           sort=[{"field": col("Serie", "data"), "direction": "Descending"}],
           filtros=[filtro_in("Serie", "status", ["Não atende"], vid("f", "oc_status")),
                    filtro_in("Regras", "informativa", [0], vid("f", "oc_inf"))])
    return p


def pagina_regra() -> Pagina:
    p = Pagina("regra", "Detalhe da regra", altura=830)
    cabecalho(p, "série diária, limite e eventos de uma regra")
    x = filtros_tempo(p)
    segmentador(p, x, Y_FILTROS, 1264 - x, 70, "Regras", "rotulo", "Regra (escolha uma)", chave="regra", unico=True)
    for i, (m, r) in enumerate([("ICG", "ICG da regra"), ("Cartão dias Não atende", "Dias em Não atende"),
                                ("Cartão dias Tolerância", "Dias em Tolerância"),
                                ("Cartão dias em Controle de Cheias", "Dias em Controle de Cheias")]):
        cartao(p, 16 + i * 318, Y_CONTEUDO, 306, 80, "Serie", m, r, f"card{i}")
    p.add("lineChart", 16, 250, 1248, 300,
          query={"Category": {"projections": [proj(col("Calendario", "Data"), True)]},
                 "Y": {"projections": [proj(med("Serie", "Valor médio")), proj(med("Serie", "Limite médio"))]}},
          sort=[{"field": col("Calendario", "Data"), "direction": "Ascending"}],
          container=titulo("Valor apurado e limite"), chave="serie")
    tabela(p, 16, 562, 1248, 130, [(col("Eventos", "inicio"), 90, "Início"), (col("Eventos", "fim"), 90, "Fim"),
                                   (col("Eventos", "tipo"), 170, "Tipo"), (col("Eventos", "estado"), 200, "Estado"),
                                   (col("Eventos", "obs"), 660, "Observação")],
           "Eventos cadastrados (controle de cheias, situações declaradas)", "eventos")
    tabela(p, 16, 704, 1248, 110, [(col("Regras", "norma"), 200, "Norma"), (col("Regras", "dispositivo"), 170, "Dispositivo"),
                                   (col("Regras", "descricao"), 420, "Descrição"), (col("Regras", "frequencia"), 90, "Frequência"),
                                   (col("Regras", "unidade"), 70, "Unidade"), (col("Regras", "ultimo_status"), 140, "Último status"),
                                   (col("Regras", "ultimo_data"), 110, "Última data")], "Ficha da regra", "ficha")
    return p


def pagina_atos() -> Pagina:
    """Equivalente à aba Atos complementares do painel web (situação por regra, calendário de cobertura e lista de atos)."""
    p = Pagina("atos", "Atos complementares", altura=2100)
    cabecalho(p, "atos fora da resolução que fixam ou alteram o limite de uma regra")
    x = filtros_tempo(p)
    segmentador(p, x, Y_FILTROS, 230, 70, "Regras", "sistema", "Sistema hídrico", chave="sistema", sincronia="sistema")
    segmentador(p, x + 242, Y_FILTROS, 250, 70, "Atos", "tipo", "Tipo de ato", chave="tipo")
    segmentador(p, x + 504, Y_FILTROS, 1264 - (x + 504), 70, "Regras", "rotulo", "Regra", chave="regra")
    tabela(p, 16, Y_CONTEUDO, 1248, 520, [
        (col("Regras", "rotulo"), 330, "Ponto / regra"), (col("Regras", "norma"), 150, "Norma"),
        (col("AtosRegra", "ato_vigente"), 300, "Ato vigente no último dia calculado"),
        (med("AtosCobertura", "Meses sem ato"), 80, "Meses sem ato no período"),
        (med("AtosRegra", "Próximo ato (situação)"), 100, "Próximo ato"), (col("AtosRegra", "proximo_prazo"), 80, "Prazo"),
        (col("AtosRegra", "proximo_alvo"), 170, "Esperado")], "Situação por regra", "situacao")
    # calendário: regra × mês com ✓ (ato), ✗ (lacuna) e · (não exige)
    p.add("pivotTable", 16, 690, 1248, 640,
          query={"Rows": {"projections": [proj(col("Regras", "rotulo"), True, exibir="Regra")]},
                 "Columns": {"projections": [proj(col("Calendario", "Início do mês"), True, exibir="Mês")]},
                 "Values": {"projections": [proj(med("AtosCobertura", "Cobertura do mês"), exibir="Cobertura")]}},
          objects={"columnHeaders": [{"properties": {"wordWrap": lit(True)}}],
                   "rowHeaders": [{"properties": {"wordWrap": lit(True)}}],
                   "subTotals": [{"properties": {"rowSubtotals": lit(False), "columnSubtotals": lit(False)}}]},
          container=titulo("Calendário de cobertura (✓ ato vigente · ✗ falta o ato · · mês sem exigência)"), chave="calendario")
    tabela(p, 16, 1342, 1248, 742, [
        (col("Atos", "documento"), 200, "Documento"), (col("Atos", "data"), 76, "Data"), (col("Atos", "sei"), 90, "Nº SEI"),
        (col("Atos", "tipo"), 90, "Tipo"), (col("Atos", "vigencia_inicio"), 76, "Vigência de"), (col("Atos", "vigencia_fim"), 76, "até"),
        (col("Regras", "rotulo"), 210, "Regra"), (col("Atos", "efeito"), 160, "Efeito"), (col("Atos", "citacao"), 240, "Citação exibida no painel")],
           "Lista de atos", "lista", sort=[{"field": col("Atos", "data"), "direction": "Descending"}])
    return p


NOTAS = [
    "Fontes primárias: ONS Dados Abertos (dados hidrológicos diários e horários por reservatório), SAR/ANA (Sistema Cantareira), "
    "SAISP/DAEE (postos do PCJ), boletins diários da Sala de Situação/ANA e painéis Power BI da SOE (faixas operativas).",
    "Métrica de três níveis (Atende, Tolerância, Não atende) somente onde a resolução prevê tolerância; dois níveis nos demais casos. "
    "“Não se aplica” indica regra fora da condição de aplicação ou faixa em que a norma não fixa limite; “Sem dado” indica ausência do dado na fonte.",
    "Regras de janela (semana operativa, mês e ano) só recebem Atende, Tolerância ou Não atende no fechamento da janela. Antes disso aparecem "
    "como “Em curso” e não entram no índice de conformidade. O volume anual é acumulado desde 1º de janeiro e avaliado no fechamento do ano (31/12).",
    "Índice de conformidade global (ICG) = (Atende + Tolerância) ÷ avaliações com resultado, no período e filtros selecionados.",
    "“Controle de Cheias”: dia coberto por situação de controle de cheias declarada pelo ONS ou pelo agente. O dia não entra no índice de "
    "conformidade. Registros identificados nos dados, como a ocupação do volume de espera (OVE) no RDH, só aparecem como observação.",
    "Recortes rápidos de período (Último dia, 7 dias, 30 dias, Mês atual, Mês anterior, Ano, Ano anterior, Todo o histórico) contam a partir "
    "do último dado do ONS, como no painel web. O recorte e o período valem para todas as páginas.",
]
SITE = "https://mel030641.github.io/painel-regras-operacao/"
DOCUMENTOS = [("Painel web", SITE), ("Manual do usuário", SITE + "manual.html"),
              ("Extrato de acompanhamento (Excel)", SITE + "docs/acompanhamento_regras.xlsx")]


def pagina_notas() -> Pagina:
    p = Pagina("notas", "Notas e documentos", altura=720)
    cabecalho(p, "notas metodológicas e documentos")
    pars = [{"textRuns": [{"value": "Notas metodológicas", "textStyle": {"fontSize": "13pt", "fontWeight": "bold", "color": "#1F2A30"}}]}]
    pars += [{"textRuns": [{"value": "• " + n, "textStyle": {"fontSize": "11pt", "color": "#1F2A30"}}]} for n in NOTAS]
    pars += [{"textRuns": [{"value": " ", "textStyle": {"fontSize": "8pt"}}]},
             {"textRuns": [{"value": "Documentos", "textStyle": {"fontSize": "13pt", "fontWeight": "bold", "color": "#1F2A30"}}]}]
    pars += [{"textRuns": [{"value": "• " + nome, "url": url, "textStyle": {"fontSize": "11pt", "color": "#1F5FA8"}}]}
             for nome, url in DOCUMENTOS]
    p.add("textbox", 16, 84, 1248, 620, objects={"general": [{"properties": {"paragraphs": pars}}]}, chave="notas")
    return p


def tema() -> dict:
    return {"name": "Tema SOE", "dataColors": ["#1F6F8B", "#C62F2F", "#B97800", "#0C8A2E", "#1F5FA8", "#5B6B73", "#8A969D", "#4FB8C9"],
            "background": "#FFFFFF", "foreground": "#1F2A30", "tableAccent": "#1F6F8B", "good": "#0C8A2E", "neutral": "#B97800",
            "bad": "#C62F2F", "textClasses": {"title": {"fontFace": "Segoe UI Semibold", "fontSize": 11, "color": "#1F2A30"},
                                               "label": {"fontFace": "Segoe UI", "fontSize": 10, "color": "#3A474E"}}}


def gerar_relatorio(base: Path, paginas: list | None = None) -> None:
    rp = base / f"{NOME}.Report"
    escrever(rp / ".platform", {"$schema": f"{SCHEMA}/gitIntegration/platformProperties/2.0.0/schema.json",
                                "metadata": {"type": "Report", "displayName": NOME},
                                "config": {"version": "2.0", "logicalId": gid("report")}})
    escrever(rp / "definition.pbir", {"$schema": f"{SCHEMA}/item/report/definitionProperties/2.0.0/schema.json", "version": "4.0",
                                      "datasetReference": {"byPath": {"path": f"../{NOME}.SemanticModel"}}})
    d = rp / "definition"
    escrever(d / "version.json", {"$schema": f"{SCHEMA}/item/report/definition/versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    tema_base = RECURSOS / "CY24SU10.json"
    # visual próprio: o .pbiviz é um zip com package.json e resources/<guid>.pbiviz.json, gravados como estão
    pacotes = sorted(RECURSOS.glob(f"{GUID_MAPA}.*.pbiviz"))
    if not pacotes:
        sys.exit(f"[erro] pacote do visual {GUID_MAPA} não encontrado em {RECURSOS}")
    with zipfile.ZipFile(pacotes[-1]) as z:
        for nome in z.namelist():
            if not nome.endswith("/"):
                destino = rp / "CustomVisuals" / GUID_MAPA / nome
                destino.parent.mkdir(parents=True, exist_ok=True)
                destino.write_bytes(z.read(nome))
    escrever(rp / "StaticResources" / "SharedResources" / "BaseThemes" / "CY24SU10.json", tema_base.read_text(encoding="utf-8"))
    escrever(rp / "StaticResources" / "RegisteredResources" / "TemaSOE.json", tema())
    escrever(d / "report.json", {
        "$schema": f"{SCHEMA}/item/report/definition/report/3.2.0/schema.json",
        "themeCollection": {"baseTheme": {"name": "CY24SU10", "reportVersionAtImport": VERSAO_TEMA, "type": "SharedResources"},
                            "customTheme": {"name": "TemaSOE.json", "reportVersionAtImport": VERSAO_TEMA, "type": "RegisteredResources"}},
        "resourcePackages": [
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": "CY24SU10", "path": "BaseThemes/CY24SU10.json", "type": "BaseTheme"}]},
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": "TemaSOE.json", "path": "TemaSOE.json", "type": "CustomTheme"}]},
            {"name": GUID_MAPA, "type": "CustomVisual",
             "items": [{"name": f"{GUID_MAPA}.pbiviz.json", "path": f"{GUID_MAPA}.pbiviz.json", "type": "CustomVisualMetadata"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultFilterActionIsDataFilter": True,
                     "defaultDrillFilterOtherVisuals": True, "allowChangeFilterTypes": True, "useEnhancedTooltips": True},
    })
    if paginas is None:
        paginas = [pagina_sintese(), pagina_regras(), pagina_mapa(), pagina_ocorrencias(), pagina_atos(), pagina_regra(), pagina_notas()]
    escrever(d / "pages" / "pages.json", {"$schema": f"{SCHEMA}/item/report/definition/pagesMetadata/1.0.0/schema.json",
                                          "pageOrder": [p.nome for p in paginas], "activePageName": paginas[0].nome})
    for p in paginas:
        escrever(d / "pages" / p.nome / "page.json", {
            "$schema": f"{SCHEMA}/item/report/definition/page/2.1.0/schema.json", "name": p.nome, "displayName": p.exibicao,
            "displayOption": "FitToWidth", "height": p.altura, "width": 1280,
            **({"filterConfig": {"filters": p.filtros}} if p.filtros else {})})
        for v in p.visuais:
            escrever(d / "pages" / p.nome / "visuals" / v["name"] / "visual.json", v)


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "powerbi"
    for sub in (f"{NOME}.SemanticModel/definition", f"{NOME}.Report/definition", f"{NOME}.Report/CustomVisuals"):
        if (base / sub).exists():
            shutil.rmtree(base / sub)  # regenera do zero: visuais e tabelas removidos do script somem do projeto
    escrever(base / f"{NOME}.pbip", {"$schema": f"{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
                                     "artifacts": [{"report": {"path": f"{NOME}.Report"}}], "settings": {"enableAutoRecovery": True}})
    escrever(base / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")
    gerar_modelo(base)
    gerar_relatorio(base)
    n = sum(1 for _ in base.rglob("*") if _.is_file())
    print(f"[ok] projeto Power BI em {base} ({n} arquivos)")


if __name__ == "__main__":
    main()
