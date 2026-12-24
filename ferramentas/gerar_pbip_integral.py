"""Gera a versão integral do painel Power BI: todo o cálculo no Power Query (M) e no DAX, sem o pipeline Python.

Uso:
    python ferramentas/gerar_pbip_integral.py [pasta_saida]     (padrão: powerbi_integral/)

Diferenças em relação a ferramentas/gerar_pbip.py (painel alimentado pelos CSV do GitHub Pages):
- as séries vêm direto das fontes primárias: ONS Dados Abertos (Parquet diário e horário no S3 do ONS),
  API Mananciais da Sabesp (Santa Inês, EEAB Jaguari e os reservatórios do Cantareira) e SAISP/DAEE (postos do PCJ);
- o status de cada regra em cada dia é calculado no Power Query (consulta Serie), reproduzindo src/calculo.py; o DAX só agrega;
- entram só as 55 regras da lista consolidada (seção 8 da proposta): sem atos complementares que não sejam outorga e sem
  cadastro de eventos. As regras sujeitas a controle de cheias declarado pelo ONS recebem um aviso nos dias "Não atende";
- limites, outorgas, configuração das faixas e o histórico de faixas publicadas ficam no próprio modelo (sem listas do SharePoint);
- não há as páginas de atos complementares e de eventos.

Não editar o PBIP gerado à mão: alterar este script (ou as consultas em ferramentas/pbip_integral/*.m) e regenerar.
"""
from __future__ import annotations

import json
import shutil
import sys
import uuid
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path.insert(0, str(AQUI))
sys.path.insert(0, str(RAIZ / "src"))

import gerar_pbip as g  # noqa: E402
import calculo  # noqa: E402
import regras as R  # noqa: E402

NOME = "Indicadores SOE PQ"  # nome curto: o caminho no OneDrive não pode passar de 260 caracteres
PASTA_M = AQUI / "pbip_integral"
DATA_INICIO = (2017, 10, 1)  # início do histórico de faixas dos boletins (Cantareira), como src/calculo.py
SAISP_INICIO = (2025, 1, 1)  # o SAISP responde ~5 dias por consulta: o histórico longo deixaria a atualização lenta

# Lista consolidada (proposta, seção 8.1): 55 regras
INCLUIDAS = [
    # ONS diário (27)
    "132-PPJURU", "132-PPCHAV", "132-PPCAPI", "193-GRFURN", "193-GRMMOR", "193-GRMARI", "193-GRAGVL",
    "194-PREMBO", "194-PRITUM", "194-PRSSIM", "2081-SFTMAR-min", "2081-SFSOBR-min", "2081-SFXING-min", "2081-SFLGON",
    "70-TOSMES-min", "70-TOSMES-max", "70-TOUHET", "70-nivel-TOSMES", "70-nivel-TOUHCB", "70-nivel-TOUHSA", "70-nivel-TOUHPA",
    "70-nivel-TOLAJ", "70-nivel-TOUHET", "70-nivel-TOTUCU", "147-SFQMDO-min", "147-SFQMDO-vu", "1931-cota",
    # ONS horário (8)
    "1382-PBPARA", "1382-PBSTAB", "1382-PBJAGU", "1382-PBFUNI", "1382-PBSTAC", "1382-RLPPAS", "319-PNJUPI", "319-PNPPRI",
    # Sabesp (3)
    "1931-max", "1931-inverso", "925-santaines",
    # SAISP (6)
    "925-valinhos-dia", "925-valinhos-movel", "925-atibaia-dia", "925-atibaia-movel", "925-buenopolis-dia", "925-buenopolis-movel",
    # Cantareira (SAR, aqui pela API da Sabesp) (11)
    "925-seco", "925-art2-29004", "925-art2-29001", "925-art2-atibaia", "614-29001", "614-29002", "614-29003", "614-29004",
    "614-restr-29001", "614-restr-29002", "614-restr-29003",
]
# Regras que mudam quando o ONS declara controle de cheias (decisão do usuário, 24/12/2026: entram com aviso)
SUJEITAS_CHEIAS = {"2081-SFTMAR-min", "2081-SFSOBR-min", "2081-SFXING-min", "2081-SFLGON", "1382-PBFUNI", "1382-PBSTAC", "1382-RLPPAS"}
AVISO_CHEIAS = ("Regra sujeita a controle de cheias declarado pelo ONS: verificar o informe diário antes de tratar como "
                "descumprimento")
# Tipos de regra implementados em ferramentas/pbip_integral/Avaliar.m
TIPOS_M = {"teto", "piso", "teto_diario", "vu_min", "intervalo", "intervalo_se", "teto_cota", "piso_horario", "vu_datas", "movel",
           "media_periodo", "teto_cantareira"}
# Faixa de referência de cada reservatório na tabela Faixas (regra cuja faixa é a do próprio reservatório)
FAIXA_REFERENCIA = {"PPJURU": "132-PPJURU", "PPCHAV": "132-PPCHAV", "PPCAPI": "132-PPCAPI", "GRFURN": "193-GRFURN",
                    "GRMMOR": "193-GRMMOR", "PREMBO": "194-PREMBO", "PRITUM": "194-PRITUM", "SFTMAR": "2081-SFTMAR-min",
                    "SFSOBR": "2081-SFSOBR-min", "TOSMES": "70-TOSMES-max", "CANTAREIRA": "925-valinhos-dia"}


# ----------------------------------------------------------------------------------------------- regras e parâmetros

def regras_incluidas() -> list[dict]:
    por_id = {r["id"]: r for r in R.REGRAS}
    faltam = [i for i in INCLUIDAS if i not in por_id]
    if faltam or len(set(INCLUIDAS)) != 55:
        sys.exit(f"[erro] lista de regras: {len(set(INCLUIDAS))} distintas; ausentes em src/regras.py: {faltam}")
    sel = [r for r in R.REGRAS if r["id"] in set(INCLUIDAS)]  # mantém a ordem de src/regras.py
    outros = sorted({r["tipo"] for r in sel} - TIPOS_M)
    if outros:
        sys.exit(f"[erro] tipos de regra sem implementação em M: {outros}")
    return sel


def resolver_tetos(tetos: dict) -> dict:
    """Troca {'param': chave} pelo valor da outorga (PARAMETROS) com a citação, para o M não depender de outro cadastro."""
    out = {}
    for per, lst in tetos.items():
        if isinstance(lst, list):
            novo = []
            for t in lst:
                if isinstance(t, dict):
                    if set(t) - {"param", "janela"}:
                        sys.exit(f"[erro] teto com ato complementar fora da versão integral: {t}")
                    par = R.PARAMETROS[t["param"]]
                    novo.append({"lim": par["valor"], "obs": par["fonte"], "janela": t.get("janela", "dia")})
                else:
                    novo.append(t)
            out[per] = novo
        else:
            out[per] = lst
    return out


CAMPOS_DEF = ("id", "tipo", "niveis", "tol", "fonte", "faixa", "janela", "umido", "pisos", "sem_faixa5", "tol_desde", "tol_ato",
              "sentido", "minimo", "maximo", "condicao", "condicao_fonte", "meses", "datas", "metas", "dias", "fontes", "inicio",
              "fim", "informativa", "limites", "soma_transf")


def definicao(r: dict) -> dict:
    d = {k: r[k] for k in CAMPOS_DEF if k in r and r[k] is not None}
    if "tetos" in r:
        d["tetos"] = resolver_tetos(r["tetos"])
    if r["tipo"] == "teto_diario" and (r.get("param_mensal") or r.get("pendente")) and r["resolucao"] not in calculo.REVOGACAO:
        sys.exit(f"[erro] {r['id']}: teto diário com parâmetro mensal fora da versão integral")
    if r["tipo"] == "vu_min":
        d["faixa_nome"] = calculo.FAIXAS_NOME.get(r["condicao"]["faixa"], "")
    d["vig"] = calculo.VIGENCIA.get(r["resolucao"])
    rev = calculo.REVOGACAO.get(r["resolucao"])
    if rev:
        d["rev"], d["rev_txt"] = rev
    if calculo.VIGENCIA_A_CONFERIR.get(r["resolucao"]):
        sys.exit(f"[erro] {r['id']}: vigência a conferir não implementada na versão integral")
    d["alerta"] = bool(r.get("alerta"))
    d["cheias"] = r["id"] in SUJEITAS_CHEIAS
    return d


COLS_REGRAS_I = g.COLS_REGRAS[:18] + [
    ("fonte", "text", "Fonte primária da série (chave de src/regras.py)"),
    ("sujeita_cheias", "int", "1 = regra que muda quando o ONS declara controle de cheias (aviso nos dias Não atende)")]
CALCULADAS_REGRAS = [  # situação mais recente: último dia com resultado (ignora "Sem dado"), como src/calculo.py
    ("ultimo_data", "dateTime", "dd/mm/yyyy",
     "VAR rid = Regras[regra_id]\nVAR s = FILTER(Serie, Serie[regra_id] = rid)\n"
     "VAR d1 = MAXX(FILTER(s, Serie[status] <> \"Sem dado\"), Serie[data])\nRETURN IF(ISBLANK(d1), MAXX(s, Serie[data]), d1)"),
    ("ultimo_status", "string", None, "status"),
    ("ultimo_valor", "double", "#,0.00", "valor"),
    ("ultimo_limite", "double", "#,0.00", "limite"),
    ("ultimo_folga", "double", "#,0.00", "folga"),
    ("ultimo_obs", "string", None, "obs"),
]


def meta(r: dict) -> dict:
    return {"regra_id": r["id"], "sistema": r.get("sistema"), "ponto": r.get("ponto"), "grupo": r.get("grupo"),
            "norma": r.get("resolucao"), "dispositivo": r.get("artigos"), "rotulo": r.get("rotulo") or r.get("descricao"),
            "descricao": r.get("descricao"), "frequencia": r.get("freq"), "tipo": r.get("tipo"), "unidade": calculo.unidade(r),
            "parametro": calculo.parametro(r), "tolerancia": r.get("tol"), "tolerancia_pp": r.get("tol_pp"),
            "informativa": int(bool(r.get("informativa"))), "complementar": int(bool(r.get("complementar"))),
            "vigencia_inicio": r.get("vigencia_inicio"), "vigencia_fim": r.get("vigencia_fim"),
            "fonte": r.get("fonte") or ("SOMA:" + "+".join(r["fontes"]) if r.get("fontes") else None),
            "sujeita_cheias": int(r["id"] in SUJEITAS_CHEIAS)}


def faixas_usadas(sel: list[dict]) -> list[str]:
    rids = []
    for r in sel:
        rid = r.get("faixa") or (r.get("condicao") or {}).get("faixa")
        if rid and rid not in rids:
            rids.append(rid)
    return rids


def faixas_publicadas(rids: list[str]) -> dict:
    """Histórico de faixas publicadas (boletins da ANA e painéis da SOE) copiado de config/faixas.json no momento da geração."""
    bruto = json.loads((RAIZ / "config" / "faixas.json").read_text(encoding="utf-8")).get("faixas", {})
    out = {}
    for k, v in bruto.items():
        if k.split("|")[0] not in rids:
            continue
        v = {"faixa": v} if isinstance(v, str) else v
        out[k] = {c: v.get(c) for c in ("faixa", "idx", "origem", "vu_ref") if c in v}
    return out


# ----------------------------------------------------------------------------------------------- TMDL

def texto_m(valor: str) -> str:
    """Literal de texto M: aspas dobradas e '#(' escapado (sequência de escape do M)."""
    return '"' + valor.replace('"', '""').replace("#(", "#(#)(") + '"'


def json_m(obj) -> str:
    return "Json.Document(" + texto_m(json.dumps(obj, ensure_ascii=False, separators=(",", ":"))) + ")"


def lista_m(itens: list[str]) -> str:
    return "{" + ", ".join(texto_m(i) for i in itens) + "}"


def ler_m(nome: str) -> str:
    return (PASTA_M / f"{nome}.m").read_text(encoding="utf-8")


def indentar(m: str, nivel: int) -> str:
    """Conteúdo de expressão TMDL: cada linha com 'nivel' tabulações; linhas vazias saem (o TMDL as trataria como fim)."""
    return "\n".join("\t" * nivel + ln for ln in m.rstrip().split("\n") if ln.strip())


def expressao(nome: str, m: str, tipo: str, desc: str | None = None, parametro: str | None = None) -> str:
    linhas = [f"/// {desc}"] if desc else []
    if parametro:
        linhas += [f"expression {g.q(nome)} = {m} meta [IsParameterQuery = true, Type = \"{parametro}\", IsParameterQueryRequired = true]"]
    elif "\n" in m.strip():
        linhas += [f"expression {g.q(nome)} =", indentar(m, 2)]
    else:
        linhas += [f"expression {g.q(nome)} = {m.strip()}"]
    linhas += [f"\tlineageTag: {g.gid('e', nome)}", "", f"\tannotation PBI_ResultType = {tipo}", ""]
    return "\n".join(linhas)


def expressoes(sel: list[dict]) -> tuple[str, list[str]]:
    rids = faixas_usadas(sel)
    ids_d = sorted({f.split(":")[1] for r in sel for f in [r.get("fonte"), r.get("condicao_fonte"), r.get("soma_transf")]
                    if f and f.startswith("ONS:")} | {rid for rid in rids if rid != "CANTAREIRA"})
    ids_h = sorted({r["fonte"].split(":")[1] for r in sel if str(r.get("fonte", "")).startswith("ONSH:")})
    cfg = {rid: R.FAIXAS[rid] for rid in rids}
    itens = [
        ("DataInicio", "#date({}, {}, {})".format(*DATA_INICIO), "Date",
         "Primeiro dia avaliado (o histórico de faixas dos boletins começa em out/2017).", "Date"),
        ("HorarioInicio", "#date({}, {}, {})".format(*DATA_INICIO), "Date",
         "Primeiro mês do arquivo horário do ONS (Parquet mensal de ~1,5 MB).", "Date"),
        ("SaispInicio", "#date({}, {}, {})".format(*SAISP_INICIO), "Date",
         "Primeiro dia lido no SAISP (consultas de 4 dias; histórico longo deixa a atualização lenta). "
         "Antes dele, as regras do PCJ ficam em Sem dado.", "Date"),
        ("LerSaisp", "true", "Logical",
         "Lê o SAISP (postos do PCJ). Com false, as 6 regras do SAISP ficam em Sem dado e o SAISP não é consultado.", "True/False"),
        ("DataFim", "Date.From(DateTimeZone.SwitchZone(DateTimeZone.FixedUtcNow(), -3))", "Date",
         "Último dia avaliado: hoje, no horário de Brasília.", None),
        ("Base", "#date(Date.Year(DataInicio), 1, 1)", "Date",
         "Posição 0 das listas diárias (1º de janeiro do ano de DataInicio, para as janelas que olham para trás).", None),
        ("N", "Duration.Days(DataFim - Base) + 1", "Number", "Número de dias das listas diárias.", None),
        ("Vazia", "List.Buffer(List.Repeat({null}, N))", "List", "Lista diária sem dado.", None),
        ("IdsOnsDiario", lista_m(ids_d), "List", "Reservatórios lidos no arquivo diário do ONS.", None),
        ("IdsOnsHorario", lista_m(ids_h), "List", "Reservatórios lidos no arquivo horário do ONS.", None),
        ("RidsFaixa", lista_m(rids), "List", "Reservatórios e sistemas com faixa operativa.", None),
        ("FaixasCfg", json_m(cfg), "Record", "Limiares e nomes das faixas (src/regras.py, FAIXAS).", None),
        ("FaixasPublicadas", json_m(faixas_publicadas(rids)), "Record",
         "Faixas publicadas (boletins da ANA e painéis da SOE), cópia de config/faixas.json na geração do projeto. "
         "Prevalecem sobre a faixa calculada.", None),
        ("RegrasDef", json_m([definicao(r) for r in sel]), "List",
         "Parâmetros das regras (src/regras.py), com as vazões outorgadas já resolvidas.", None),
        ("RegrasInfo", json_m([meta(r) for r in sel]), "List", "Descrição das regras para a tabela Regras.", None),
    ]
    blocos = [expressao(n, m, t, d, p) for n, m, t, d, p in itens]
    funcoes = [("DeflOns", "Function", "Correção da defluência do ONS (reconstituída ou zerada), como src/coleta.py."),
               ("OnsDiario", "Table", "Arquivo diário do ONS (Parquet anual no S3)."),
               ("OnsHorario", "Table", "Arquivo horário do ONS (Parquet mensal no S3), resumido por dia."),
               ("Sabesp", "Table", "API Mananciais da Sabesp: Santa Inês, EEAB Jaguari e Cantareira."),
               ("Saisp", "Table", "SAISP/DAEE: postos do PCJ (consulta isolada)."),
               ("Series", "Record", "Séries diárias densas por chave."),
               ("SerieDe", "Function", "Lista diária de uma fonte."),
               ("FaixaDia", "Record", "Faixa operativa por reservatório e dia."),
               ("Avaliar", "Function", "Avaliação diária de uma regra (src/calculo.py).")]
    blocos += [expressao(n, ler_m(n), t, d) for n, t, d in funcoes]
    ordem = [i[0] for i in itens] + [f[0] for f in funcoes]
    return "\n".join(blocos), ordem


def coluna(nome_tab: str, c: tuple, oculta=False) -> list[str]:
    col, tipo = c[0], c[1]
    dt, _ = g.TIPOS[tipo]
    out = [f"\t/// {c[2]}"] if len(c) > 2 and c[2] else []
    out += [f"\tcolumn {g.q(col)}", f"\t\tdataType: {dt}"]
    if oculta:
        out.append("\t\tisHidden")
    fmt = {"date": "dd/mm/yyyy", "datetime": "dd/mm/yyyy hh:nn", "num": "#,0.00", "int": "0"}.get(tipo)
    if fmt:
        out.append(f"\t\tformatString: {fmt}")
    out += [f"\t\tlineageTag: {g.gid('c', nome_tab, col)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: {col}", "",
            "\t\tannotation SummarizationSetBy = Automatic", ""]
    if tipo == "date":
        out += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]
    return out


def tabela_m(nome: str, colunas: list[tuple], fonte_m: str, medidas: str = "", ocultas=(), extra: str = "") -> str:
    linhas = [f"table {g.q(nome)}", f"\tlineageTag: {g.gid('t', nome)}", ""]
    if medidas:
        linhas.append(medidas)
    for c in colunas:
        linhas += coluna(nome, c, c[0] in ocultas)
    if extra:
        linhas.append(extra)
    linhas += [f"\tpartition {g.q(nome)} = m", "\t\tmode: import", "\t\tsource =", indentar(fonte_m, 4), "",
               "\tannotation PBI_ResultType = Table", ""]
    return "\n".join(linhas)


def tipo_tabela_m(colunas: list[tuple]) -> str:
    tm = {"text": "nullable text", "int": "Int64.Type", "num": "nullable number", "date": "nullable date"}
    return "type table [" + ", ".join(f"{c[0]} = {tm[c[1]]}" for c in colunas) + "]"


def fonte_serie() -> str:
    return "\n".join([
        "let",
        "    // uma lista de linhas por regra; o status de cada dia sai de Avaliar (ferramentas/pbip_integral/Avaliar.m)",
        "    Linhas = List.Combine(List.Transform(RegrasDef, Avaliar)),",
        f"    Tabela = Table.FromRows(Linhas, {tipo_tabela_m(g.COLS_SERIE)})",
        "in",
        "    Tabela"])


def fonte_regras() -> str:
    datas = [c[0] for c in COLS_REGRAS_I if c[1] == "date"]
    nomes = ", ".join(texto_m(c[0]) for c in COLS_REGRAS_I)
    return "\n".join([
        "let",
        f"    Tabela = Table.FromRecords(RegrasInfo, {{{nomes}}}, MissingField.UseNull),",
        "    Datas = Table.TransformColumns(Tabela, {" + ", ".join(
            f'{{"{c}", each if _ = null then null else Date.FromText(_, [Format = "yyyy-MM-dd", Culture = "en-US"]), type nullable date}}'
            for c in datas) + "}),",
        "    Tipos = Table.TransformColumnTypes(Datas, {" + ", ".join(
            f'{{"{c[0]}", {g.TIPOS[c[1]][1]}}}' for c in COLS_REGRAS_I if c[1] != "date") + "})",
        "in",
        "    Tipos"])


def colunas_calculadas_regras() -> str:
    out = []
    for nome, dt, fmt, expr in CALCULADAS_REGRAS:
        if "\n" not in expr:  # valor do último dia
            expr = ("VAR rid = Regras[regra_id]\nVAR d = Regras[ultimo_data]\n"
                    f"RETURN MAXX(FILTER(Serie, Serie[regra_id] = rid && Serie[data] = d), Serie[{expr}])")
        out.append(f"\tcolumn {nome} =\n" + "\n".join("\t\t\t" + ln for ln in expr.split("\n")))
        out.append(f"\t\tdataType: {dt}")
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        out += [f"\t\tlineageTag: {g.gid('c', 'Regras', nome)}", "\t\tsummarizeBy: none", "",
                "\t\tannotation SummarizationSetBy = Automatic", ""]
        if dt == "dateTime":
            out += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]
    out.append("\tcolumn 'Escala temporal' = SWITCH(Regras[frequencia], \"horaria\", \"Intradiária (horária)\", "
               "\"diaria\", \"Diária\", \"semanal\", \"Semana operativa\", \"mensal\", \"Mensal\", \"anual\", \"Anual\", "
               "\"periodo\", \"Período sazonal\", Regras[frequencia])\n"
               f"\t\tdataType: string\n\t\tlineageTag: {g.gid('c', 'Regras', 'Escala temporal')}\n\t\tsummarizeBy: none\n\n"
               "\t\tannotation SummarizationSetBy = Automatic\n")
    out.append("\tcolumn 'Controle de cheias' = IF(Regras[sujeita_cheias] = 1, \"Sujeita a controle de cheias\", \"Não sujeita\")\n"
               f"\t\tdataType: string\n\t\tlineageTag: {g.gid('c', 'Regras', 'Controle de cheias')}\n\t\tsummarizeBy: none\n\n"
               "\t\tannotation SummarizationSetBy = Automatic\n")
    return "\n".join(out) + "\n"


def tabela_calculada(nome: str, colunas: list[tuple[str, str, str | None]], expr: str) -> str:
    out = [f"table {nome}", f"\tlineageTag: {g.gid('t', nome)}", ""]
    for c, dt, fmt in colunas:
        out += [f"\tcolumn {g.q(c)}", f"\t\tdataType: {dt}", "\t\tisNameInferred"]
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        out += [f"\t\tlineageTag: {g.gid('c', nome, c)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: [{c}]", "",
                "\t\tannotation SummarizationSetBy = Automatic", ""]
        if dt == "dateTime" and fmt == "dd/mm/yyyy":
            out += ["\t\tannotation UnderlyingDateTimeDataType = Date", ""]
    out += [f"\tpartition {nome} = calculated", "\t\tmode: import", "\t\tsource =",
            "\n".join("\t\t\t\t" + ln for ln in expr.strip().split("\n")), ""]
    return "\n".join(out)


def tabela_faixas() -> str:
    defs = {rid: R.FAIXAS[rid]["definicao"] for rid in FAIXA_REFERENCIA}
    linhas = ", ".join(f'{{"{rid}", "{rr}", "{defs[rid]}"}}' for rid, rr in FAIXA_REFERENCIA.items())
    expr = f"""VAR base = DATATABLE("reservatorio", STRING, "regra_ref", STRING, "definicao", STRING, {{{linhas}}})
VAR comData = ADDCOLUMNS(base, "dia", VAR rr = [regra_ref] RETURN MAXX(FILTER(Serie, Serie[regra_id] = rr), Serie[data]))
RETURN
    SELECTCOLUMNS(
        comData,
        "reservatorio", [reservatorio],
        "periodo", VAR d = [dia] RETURN IF(ISBLANK(d), BLANK(), IF([definicao] = "semana_sexta", FORMAT(d - MOD(WEEKDAY(d, 1), 7), "yyyy-mm-dd"), FORMAT(d, "yyyy-mm"))),
        "faixa", VAR rr = [regra_ref] VAR d = [dia] RETURN MAXX(FILTER(Serie, Serie[regra_id] = rr && Serie[data] = d), Serie[faixa]),
        "origem", VAR rr = [regra_ref] VAR d = [dia] RETURN MAXX(FILTER(Serie, Serie[regra_id] = rr && Serie[data] = d), Serie[origem_faixa])
    )"""
    return tabela_calculada("Faixas", [("reservatorio", "string", None), ("periodo", "string", None), ("faixa", "string", None),
                                       ("origem", "string", None)], expr)


def tabela_metadados() -> str:
    expr = """ROW(
    "gerado_em", NOW(),
    "periodo_inicio", MIN(Serie[data]),
    "periodo_fim", MAX(Serie[data]),
    "ultimo_dado_ons", MAXX(FILTER(Serie, NOT ISBLANK(Serie[valor]) && LEFT(RELATED(Regras[fonte]), 4) = "ONS:"), Serie[data])
)"""
    return tabela_calculada("Metadados", [("gerado_em", "dateTime", "dd/mm/yyyy hh:nn"), ("periodo_inicio", "dateTime", "dd/mm/yyyy"),
                                          ("periodo_fim", "dateTime", "dd/mm/yyyy"), ("ultimo_dado_ons", "dateTime", "dd/mm/yyyy")], expr)


MEDIDAS_CHEIAS = "".join([
    g.medida("Dias Não atende sujeitos a cheias", 'CALCULATE([Dias Não atende], Regras[sujeita_cheias] = 1)', "#,0", "2. Contagens",
             "Dias em Não atende de regras que mudam quando o ONS declara controle de cheias: conferir o informe diário do ONS"),
    g.medida("Cartão dias Não atende sujeitos a cheias", "COALESCE([Dias Não atende sujeitos a cheias], 0)", "#,0", "4. Cartões"),
])


def gerar_modelo(base: Path, sel: list[dict]) -> None:
    g.conferir_nomes()
    sm = base / f"{NOME}.SemanticModel"
    g.escrever(sm / ".platform", {"$schema": f"{g.SCHEMA}/gitIntegration/platformProperties/2.0.0/schema.json",
                                  "metadata": {"type": "SemanticModel", "displayName": NOME},
                                  "config": {"version": "2.0", "logicalId": g.gid("semanticmodel")}})
    g.escrever(sm / "definition.pbism", {"$schema": f"{g.SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json",
                                         "version": "4.2", "settings": {}})
    d = sm / "definition"
    g.escrever(d / "database.tmdl", "database\n\tcompatibilityLevel: 1601\n\n")
    tabelas = ["Regras", "Serie", "Status", "Calendario", "Recorte", "Faixas", "Metadados"]
    corpo_expr, ordem = expressoes(sel)
    g.escrever(d / "model.tmdl", "\n".join([
        "model Model",
        "\tculture: pt-BR",
        "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tdiscourageImplicitMeasures",
        "\tsourceQueryCulture: pt-BR",
        "\tdataAccessOptions",
        "\t\tlegacyRedirects",
        "\t\treturnErrorValuesAsNull",
        # fontes públicas (ONS, Sabesp, SAISP) combinadas na mesma consulta: sem o isolamento por nível de privacidade
        "\t\tfastCombine",
        "",
        "annotation __PBI_TimeIntelligenceEnabled = 0",
        "",
        "annotation PBI_QueryOrder = " + json.dumps(ordem + ["Regras", "Serie"], ensure_ascii=False, separators=(",", ":")),
        "",
        'annotation PBI_ProTooling = ["DevMode"]',
        "",
        *[f"ref table {t}" for t in tabelas],
        "",
        "ref cultureInfo pt-BR",
        "",
    ]))
    g.escrever(d / "cultures" / "pt-BR.tmdl", "cultureInfo pt-BR\n\n")
    g.escrever(d / "expressions.tmdl", corpo_expr)
    t = d / "tables"
    g.escrever(t / "Regras.tmdl", tabela_m("Regras", COLS_REGRAS_I, fonte_regras(),
                                           medidas=g.medida("Nº de regras", "COUNTROWS(Regras)", "#,0", "2. Contagens") + g.MEDIDAS_REGRA,
                                           extra=colunas_calculadas_regras()))
    g.escrever(t / "Serie.tmdl", tabela_m("Serie", g.COLS_SERIE, fonte_serie(), medidas=g.MEDIDAS + MEDIDAS_CHEIAS,
                                          ocultas=("ordem_status", "conta_icg", "conforme")))
    g.escrever(t / "Faixas.tmdl", tabela_faixas())
    g.escrever(t / "Metadados.tmdl", tabela_metadados())
    g.escrever(t / "Status.tmdl", g.tabela_status())
    g.escrever(t / "Calendario.tmdl", g.tabela_calendario())
    g.escrever(t / "Recorte.tmdl", g.tabela_recorte())
    rel = [("Recorte", "Data", "Calendario", "Data", "ambos"), ("Serie", "regra_id", "Regras", "regra_id", True),
           ("Serie", "data", "Calendario", "Data", True), ("Serie", "status", "Status", "status", True)]
    linhas = []
    for a, ca, b, cb, ativo in rel:
        linhas += [f"relationship {g.gid('r', a, ca, b, cb)}"]
        if ativo == "ambos":
            linhas.append("\tcrossFilteringBehavior: bothDirections")
        linhas += [f"\tfromColumn: {a}.{g.q(ca)}", f"\ttoColumn: {b}.{g.q(cb)}", ""]
    g.escrever(d / "relationships.tmdl", "\n".join(linhas))


# ----------------------------------------------------------------------------------------------- relatório

def pagina_sintese() -> g.Pagina:
    p = g.pagina_sintese()
    # a página é a do painel original, com o cartão de controle de cheias trocado pelo de Não atende sujeito a cheias
    for v in p.visuais:
        q = v["visual"].get("query", {}).get("queryState", {}).get("Values", {}).get("projections", [])
        for pr in q:
            m = pr.get("field", {}).get("Measure")
            if m and m["Property"] == "Cartão dias em Controle de Cheias":
                pr["field"] = g.med("Serie", "Cartão dias Não atende sujeitos a cheias")
                pr["queryRef"] = "Serie.Cartão dias Não atende sujeitos a cheias"
                pr["nativeQueryRef"] = "Cartão dias Não atende sujeitos a cheias"
                pr["displayName"] = "Não atende em regras sujeitas a cheias"
        for t in v["visual"].get("visualContainerObjects", {}).get("title", []):
            txt = t.get("properties", {}).get("text", {}).get("expr", {}).get("Literal", {})
            if txt.get("Value") == "'Dias em Controle de Cheias'":
                txt["Value"] = "'Não atende em regras sujeitas a cheias'"
    return p


def pagina_regra() -> g.Pagina:
    p = g.Pagina("regra", "Detalhe da regra", altura=720)
    g.cabecalho(p, "série diária e limite de uma regra")
    x = g.filtros_tempo(p)
    g.segmentador(p, x, g.Y_FILTROS, 1264 - x, 70, "Regras", "rotulo", "Regra (escolha uma)", chave="regra", unico=True)
    for i, (m, r) in enumerate([("ICG", "ICG da regra"), ("Cartão dias Não atende", "Dias em Não atende"),
                                ("Cartão dias Tolerância", "Dias em Tolerância"),
                                ("Cartão dias Não atende sujeitos a cheias", "Não atende sujeitos a cheias")]):
        g.cartao(p, 16 + i * 318, g.Y_CONTEUDO, 306, 80, "Serie", m, r, f"card{i}")
    p.add("lineChart", 16, 250, 1248, 300,
          query={"Category": {"projections": [g.proj(g.col("Calendario", "Data"), True)]},
                 "Y": {"projections": [g.proj(g.med("Serie", "Valor médio")), g.proj(g.med("Serie", "Limite médio"))]}},
          sort=[{"field": g.col("Calendario", "Data"), "direction": "Ascending"}],
          container=g.titulo("Valor apurado e limite"), chave="serie")
    g.tabela(p, 16, 562, 1248, 140, [(g.col("Regras", "norma"), 180, "Norma"), (g.col("Regras", "dispositivo"), 150, "Dispositivo"),
                                     (g.col("Regras", "descricao"), 360, "Descrição"), (g.col("Regras", "frequencia"), 80, "Frequência"),
                                     (g.col("Regras", "unidade"), 60, "Unidade"), (g.col("Regras", "Controle de cheias"), 150, "Controle de cheias"),
                                     (g.col("Regras", "ultimo_status"), 110, "Último status"),
                                     (g.col("Regras", "ultimo_data"), 90, "Última data")], "Ficha da regra", "ficha")
    return p


NOTAS = [
    "Versão integral: as séries são lidas direto das fontes primárias na atualização do Power BI, sem o pipeline em Python. "
    "ONS Dados Abertos (arquivos Parquet diário e horário por reservatório), API Mananciais da Sabesp (Santa Inês, EEAB Jaguari "
    "e reservatórios do Sistema Cantareira, a mesma medição do SAR) e SAISP/DAEE (postos do PCJ).",
    "Entram as 55 regras que dependem só de bancos de dados, de páginas públicas e de outorgas (lista consolidada da proposta). "
    "Ficam fora as regras que dependem de atos complementares que não são outorga e dos e-mails do agente de Foz do Chapecó.",
    "O status de cada regra em cada dia é calculado no Power Query com o mesmo critério do painel web: métrica de três níveis "
    "(Atende, Tolerância, Não atende) onde a resolução prevê tolerância e de dois níveis nos demais casos; regras de janela "
    "(semana operativa e mês) aparecem como “Em curso” até o fechamento.",
    "Faixas operativas: prevalece a faixa publicada nos boletins da ANA e nos painéis da SOE (histórico copiado na geração do projeto); "
    "sem faixa publicada, a faixa é calculada pela regra da resolução.",
    "Controle de cheias: esta versão não tem o cadastro das situações declaradas pelo ONS. As regras que mudam nessa situação "
    "(pisos e volume de Lagoa Grande no São Francisco; Funil, Santa Cecília e Pereira Passos no Paraíba do Sul) trazem, nos dias "
    "em “Não atende”, o aviso para conferir o informe diário do ONS antes de tratar o dia como descumprimento. Por isso o ICG "
    "desta versão não é comparável ao do painel web.",
    "SAISP: por limite do servidor (cerca de 5 dias por consulta), a série dos postos do PCJ começa no parâmetro SaispInicio. "
    "Uma falha do SAISP deixa as regras do PCJ em “Sem dado” sem interromper a atualização.",
    "ICG = (Atende + Tolerância) ÷ avaliações com resultado, no período e filtros selecionados.",
]


def pagina_notas() -> g.Pagina:
    p = g.Pagina("notas", "Notas e documentos", altura=820)
    g.cabecalho(p, "notas metodológicas e documentos")
    pars = [{"textRuns": [{"value": "Notas metodológicas", "textStyle": {"fontSize": "13pt", "fontWeight": "bold", "color": "#1F2A30"}}]}]
    pars += [{"textRuns": [{"value": "• " + n, "textStyle": {"fontSize": "11pt", "color": "#1F2A30"}}]} for n in NOTAS]
    pars += [{"textRuns": [{"value": " ", "textStyle": {"fontSize": "8pt"}}]},
             {"textRuns": [{"value": "Documentos", "textStyle": {"fontSize": "13pt", "fontWeight": "bold", "color": "#1F2A30"}}]}]
    pars += [{"textRuns": [{"value": "• " + nome, "url": url, "textStyle": {"fontSize": "11pt", "color": "#1F5FA8"}}]}
             for nome, url in g.DOCUMENTOS]
    p.add("textbox", 16, 84, 1248, 720, objects={"general": [{"properties": {"paragraphs": pars}}]}, chave="notas")
    return p


def main():
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "powerbi_integral"
    sel = regras_incluidas()
    # identidades próprias: o projeto convive com o painel original no mesmo workspace sem colisão de ids
    g.NS = uuid.UUID("6f1c2a52-3c1e-4c1e-9a55-50e0a0a0a502")
    g.NOME = NOME
    g.ALTURA_MAPA = 1700  # 55 regras
    for sub in (f"{NOME}.SemanticModel/definition", f"{NOME}.Report/definition", f"{NOME}.Report/CustomVisuals"):
        if (base / sub).exists():
            shutil.rmtree(base / sub)
    g.escrever(base / f"{NOME}.pbip", {"$schema": f"{g.SCHEMA}/pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
                                       "artifacts": [{"report": {"path": f"{NOME}.Report"}}], "settings": {"enableAutoRecovery": True}})
    g.escrever(base / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")
    gerar_modelo(base, sel)
    g.gerar_relatorio(base, [pagina_sintese(), g.pagina_regras(), g.pagina_mapa(), g.pagina_ocorrencias(), pagina_regra(),
                             pagina_notas()])
    n = sum(1 for _ in base.rglob("*") if _.is_file())
    print(f"[ok] projeto Power BI (versão integral) em {base} ({n} arquivos, {len(sel)} regras)")


if __name__ == "__main__":
    main()
