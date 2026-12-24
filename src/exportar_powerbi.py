"""
exportar_powerbi.py - Converte o data/painel.json em tabelas CSV para o painel Power BI (pasta powerbi/ do repositório).

Saídas (pasta <site>/powerbi, publicadas no GitHub Pages junto com o painel):
  regras.csv       dimensão: uma linha por regra (norma, dispositivo, sistema, ponto, frequência, unidade, último status)
  serie.csv        fato: uma linha por regra e dia (status, valor, limite, folga, faixa, observação)
  mensal.csv       fato agregado: avaliações por regra, mês e status (mesma contagem do ICG do painel web)
  eventos.csv      situações declaradas e demais eventos cadastrados (controle de cheias etc.)
  faixas.csv       faixa operativa vigente por reservatório no último dia calculado
  atos.csv         atos complementares que fixam limite (outorga, comunicado, ofício, curva, valor mensal), um por regra
  atos_cobertura.csv  cobertura mensal de cada regra pelo cadastro de atos (ato, lacuna, sem)
  atos_regra.csv   ato vigente no último dia calculado e próximo ato esperado, por regra
  metadados.csv    data de geração, período e último dado do ONS

Critérios (iguais aos do painel web, web/painel.html):
  - regras informativas (acompanhamento) vão para regras.csv com informativa = 1 e não contam no ICG;
  - ICG = (Atende + Tolerância) / (Atende + Tolerância + Não atende), somado sobre dias-regra, sem peso;
    Controle de Cheias, Em curso, Sem dado, Não se aplica e Parâmetro pendente ficam fora;
  - dias anteriores à vigência (pre_vigencia) não são exportados (no painel web aparecem como "Não se aplica").

Uso: python src/exportar_powerbi.py [painel.json] [pasta_site]
Padrão: data/painel.json -> _site/powerbi/*.csv
Dependências: biblioteca padrão. Arquivos em UTF-8, separador vírgula e ponto decimal (leitura direta no Power Query).
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import serie_compacta  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
AVAL = ("Atende", "Tolerância", "Não atende")
ORDEM_STATUS = {"Não atende": 1, "Tolerância": 2, "Atende": 3, "Controle de Cheias": 4, "Em curso": 5,
                "Parâmetro pendente": 6, "Sem dado": 7, "Não se aplica": 8}


def _txt(x) -> str:
    if x is None:
        return ""
    if isinstance(x, (list, tuple)):
        return "; ".join(str(i) for i in x)
    if isinstance(x, dict):
        return "; ".join(f"{k}: {v}" for k, v in x.items())
    return str(x).replace("\r", " ").replace("\n", " ")


def _num(x) -> str:
    if isinstance(x, bool) or x is None:
        return ""
    if isinstance(x, (int, float)):
        return repr(float(x)) if isinstance(x, float) else str(x)
    return ""


def gravar(caminho: Path, colunas: list[str], linhas) -> int:
    n = 0
    with caminho.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(colunas)
        for ln in linhas:
            w.writerow(ln)
            n += 1
    return n


def linhas_regras(painel: dict):
    for r in painel["regras"]:
        u = r.get("ultimo") or {}
        yield [r["id"], _txt(r.get("sistema")), _txt(r.get("ponto")), _txt(r.get("grupo")), _txt(r.get("resolucao")),
               _txt(r.get("artigos")), _txt(r.get("rotulo") or r.get("descricao")), _txt(r.get("descricao")),
               _txt(r.get("freq")), _txt(r.get("tipo")), _txt(r.get("unid")), _txt(r.get("param")),
               _num(r.get("tol")), _num(r.get("tol_pp")), int(bool(r.get("informativa"))), int(bool(r.get("complementar"))),
               _txt(r.get("vigencia_inicio")), _txt(r.get("vigencia_fim")), _txt(u.get("d")), _txt(u.get("st")),
               _num(u.get("v")), _num(u.get("lim")), _num(u.get("folga")), _txt(u.get("obs"))]


def linhas_serie(painel: dict):
    for r in painel["regras"]:
        inf = bool(r.get("informativa"))
        for s in r.get("serie") or []:
            st = s.get("st") or ""
            conta = int(st in AVAL and not inf)
            yield [r["id"], s["d"], st, ORDEM_STATUS.get(st, 9), conta, int(conta and st != "Não atende"),
                   _num(s.get("v")), _num(s.get("lim")), _num(s.get("folga")), _num(s.get("pct")),
                   _txt(s.get("faixa")), _txt(s.get("orig")), _txt(s.get("parc")), _txt(s.get("obs"))]


def linhas_mensal(painel: dict):
    for r in painel["regras"]:
        for mes, c in (r.get("mensal") or {}).items():
            for st in AVAL:
                if c.get(st):
                    yield [r["id"], f"{mes}-01", st, c[st], int(bool(r.get("informativa")))]


def linhas_eventos(painel: dict):
    for e in painel.get("eventos") or []:
        regras = e.get("regras") or [""]
        for rid in regras:
            yield [_txt(e.get("id")), _txt(e.get("tipo")), rid, _txt(e.get("inicio")), _txt(e.get("fim")),
                   _txt(e.get("estado") or e.get("situacao")), _txt(e.get("obs"))]


def linhas_faixas(painel: dict):
    for fx in painel.get("faixas") or []:
        yield [_txt(fx.get("rid")), _txt(fx.get("periodo")), _txt(fx.get("faixa")), _num(fx.get("idx")),
               _txt(fx.get("origem")), _num(fx.get("vu_ref")), _txt(fx.get("url"))]


def _atos_limite(painel: dict) -> list[dict]:
    """Atos que fixam limite de regra; situações declaradas (controle de cheias) ficam de fora, como na aba do painel web."""
    return [a for a in painel.get("atos_complementares") or [] if not (a.get("efeito") or {}).get("situacao")]


def linhas_atos(painel: dict):
    for a in _atos_limite(painel):
        v = a.get("vigencia") or {}
        for rid in a.get("regras") or [""]:
            yield [_txt(a.get("id")), _txt(a.get("tipo")), _txt(a.get("documento")), _txt(a.get("data")), _txt(a.get("sei")), rid,
                   _txt(v.get("inicio")), _txt(v.get("fim")), _txt(a.get("efeito_txt")), _txt(a.get("citacao"))]


def linhas_cobertura(painel: dict):
    for r in painel["regras"]:
        for mes, c in sorted((r.get("cobertura_atos") or {}).items()):
            yield [r["id"], f"{mes}-01", _txt(c)]


def linhas_atos_regra(painel: dict):
    """Uma linha por regra com ato complementar: ato vigente no último dia calculado e próximo ato esperado."""
    ref = _txt(painel.get("ultimo_dado_ons") or (painel.get("periodo") or ["", ""])[1])
    atos = _atos_limite(painel)
    for r in painel["regras"]:
        p = r.get("proximo_ato") or {}
        if not (r.get("complementar") or p or r.get("cobertura_atos")):
            continue
        vig = [a for a in atos if r["id"] in (a.get("regras") or [])
               and ((a.get("vigencia") or {}).get("inicio") or "0000-01-01") <= ref <= ((a.get("vigencia") or {}).get("fim") or "9999-12-31")]
        yield [r["id"], "; ".join(_txt(a.get("documento")) for a in vig), _txt(p.get("status")), _txt(p.get("prazo")),
               _txt(p.get("alvo")), _txt(p.get("fonte")), _txt(p.get("periodicidade"))]


def main():
    painel_p = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "data" / "painel.json"
    site = Path(sys.argv[2]) if len(sys.argv) > 2 else RAIZ / "_site"
    if not painel_p.exists():
        sys.exit(f"[erro] {painel_p} não encontrado: execute src/calculo.py antes.")
    painel = serie_compacta.ler(painel_p)
    destino = site / "powerbi"
    destino.mkdir(parents=True, exist_ok=True)
    tabelas = {
        "regras.csv": (["regra_id", "sistema", "ponto", "grupo", "norma", "dispositivo", "rotulo", "descricao", "frequencia",
                        "tipo", "unidade", "parametro", "tolerancia", "tolerancia_pp", "informativa", "complementar",
                        "vigencia_inicio", "vigencia_fim", "ultimo_data", "ultimo_status", "ultimo_valor", "ultimo_limite",
                        "ultimo_folga", "ultimo_obs"], linhas_regras(painel)),
        "serie.csv": (["regra_id", "data", "status", "ordem_status", "conta_icg", "conforme", "valor", "limite", "folga",
                       "pct", "faixa", "origem_faixa", "parcial", "obs"], linhas_serie(painel)),
        "mensal.csv": (["regra_id", "mes", "status", "dias", "informativa"], linhas_mensal(painel)),
        "eventos.csv": (["evento_id", "tipo", "regra_id", "inicio", "fim", "estado", "obs"], linhas_eventos(painel)),
        "faixas.csv": (["reservatorio", "periodo", "faixa", "indice_faixa", "origem", "vu_referencia", "url"], linhas_faixas(painel)),
        "atos.csv": (["ato_id", "tipo", "documento", "data", "sei", "regra_id", "vigencia_inicio", "vigencia_fim", "efeito", "citacao"],
                     linhas_atos(painel)),
        "atos_cobertura.csv": (["regra_id", "mes", "cobertura"], linhas_cobertura(painel)),
        "atos_regra.csv": (["regra_id", "ato_vigente", "proximo_status", "proximo_prazo", "proximo_alvo", "proximo_fonte",
                            "proximo_periodicidade"], linhas_atos_regra(painel)),
        "metadados.csv": (["gerado_em", "periodo_inicio", "periodo_fim", "ultimo_dado_ons"],
                          [[_txt(painel.get("gerado_em")), *(painel.get("periodo") or ["", ""]), _txt(painel.get("ultimo_dado_ons"))]]),
    }
    for nome, (colunas, linhas) in tabelas.items():
        n = gravar(destino / nome, colunas, linhas)
        print(f"[ok] {nome}: {n} linhas")


if __name__ == "__main__":
    main()
