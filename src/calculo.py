"""
calculo.py - Calcula status de cumprimento e folga de cada regra (src/regras.py) e gera data/painel.json.

Uso:
    python src/calculo.py                       # avalia de 01/10/2017 até hoje
    python src/calculo.py --inicio 2026-10-01 --fim 2026-10-31
    python src/calculo.py --meses-horarios 36   # quantos meses de dado horário do ONS baixar (padrão 36)

Status: Atende | Tolerância | Não atende | Controle de Cheias | Em curso | Não se aplica | Sem dado | Parâmetro pendente.
Folga: margem até o limite, na unidade da regra (positiva = dentro do limite) e em % do limite.
Dia mais recente do ONS/SAR (D-1) costuma vir incompleto: é marcado como provisório.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coleta  # noqa: E402
import serie_compacta  # noqa: E402
from regras import FAIXAS, PARAMETROS, REGRAS, REVOGACAO, VIGENCIA, VIGENCIA_A_CONFERIR  # noqa: E402
import atos  # noqa: E402
from textos_normas import trechos  # noqa: E402

EVENTOS = atos.situacoes()  # situações declaradas (config/atos_complementares.json)


def obs_eventos(regra_id: str, iso: str) -> str | None:
    """Observação das situações declaradas (config/atos_complementares.json) que cobrem o dia da regra."""
    txt = [e["obs"] for e in EVENTOS if regra_id in e["regras"] and e["inicio"] <= iso <= (e.get("fim") or "9999-12-31")]
    return "; ".join(txt) or None


def controle_cheias(regra_id: str, iso: str) -> bool:
    """O dia da regra está coberto por situação de controle de cheias declarada (situacao_declarada)."""
    return any(e["tipo"] == "situacao_declarada" and regra_id in e["regras"] and e["inicio"] <= iso <= (e.get("fim") or "9999-12-31")
               for e in EVENTOS)

RAIZ = Path(__file__).resolve().parents[1]
CONFIG = RAIZ / "config"
SAIDA = RAIZ / "data" / "painel.json"
DIAS_SERIE = 4000  # dias de série enviados ao painel (cobre desde out/2017)
VU_CANTAREIRA_HM3 = 981.56  # 925/2017, art. 1º, § 1º
CANTAREIRA_SAR = ["29001", "29002", "29003", "29004"]

OK, TOL, NAO, NA, SD, PP = "Atende", "Tolerância", "Não atende", "Não se aplica", "Sem dado", "Parâmetro pendente"
EC = "Em curso"  # janela (semana operativa ou mês) ainda aberta: o status definitivo só sai no fechamento
CC = "Controle de Cheias"  # dia coberto por situação declarada de controle de cheias: avaliação fora do índice


def em_curso(out: dict, d: dt.date, janela: str) -> dict:
    """Janela aberta: guarda o status parcial em 'parc', marca 'exc' se a média parcial excede o limite e devolve 'Em curso'."""
    if janela != "dia" and fim_janela(d, janela) > d and out["st"] in (OK, TOL, NAO):
        out["parc"] = out["st"]
        if out.get("folga") is not None and out["folga"] < 0:
            out["exc"] = True
        out["st"] = EC
    return out


# ============================================================================ carga de dados
class Dados:
    def __init__(self, inicio: dt.date, fim: dt.date, meses_horarios: int):
        self.inicio, self.fim = inicio, fim
        fontes = set()
        for r in REGRAS:
            for k in ("fonte", "condicao_fonte", "soma_transf"):
                if r.get(k):
                    fontes.add(r[k])
            for f in r.get("fontes", []) if isinstance(r.get("fontes"), list) else []:
                fontes.add(f)
            if isinstance(r.get("fontes"), dict):
                fontes.update(f"ONS:{i}:vu" for i in r["fontes"])
        expand = set()
        for f in fontes:
            if f.startswith("SOMA:"):
                expand.update(f[5:].split("+"))
            else:
                expand.add(f)
        ids_d = {f.split(":")[1] for f in expand if f.startswith("ONS:")} | {k for k in FAIXAS if k != "CANTAREIRA"} | {"RIUHFC", "RPSANT"}
        ids_h = {f.split(":")[1] for f in expand if f.startswith("ONSH:")}
        self.sar_cod = {f.split(":")[1] for f in expand if f.startswith("SAR:")} | set(CANTAREIRA_SAR)
        self.saisp = {f.split(":")[1] for f in expand if f.startswith("SAISP:")}
        self.sabesp_ch = {f.split(":")[1] for f in expand if f.startswith("SABESP:")}
        self.erros: list[str] = []

        anos = list(range(inicio.year - 1, fim.year + 1))
        print(f"[ONS diário] anos {anos}, {len(ids_d)} reservatórios")
        self.ons = coleta.ons_diario(anos, ids_d)

        meses, d = [], dt.date(fim.year, fim.month, 1)
        if meses_horarios <= 0:  # desde o mês de início
            meses_horarios = (fim.year - inicio.year) * 12 + fim.month - inicio.month + 1
        for _ in range(meses_horarios):
            meses.append((d.year, d.month))
            d = (d - dt.timedelta(days=1)).replace(day=1)
        if (inicio.year, inicio.month) not in meses and (inicio.year, inicio.month) >= meses[-1]:
            meses.append((inicio.year, inicio.month))
        print(f"[ONS horário] meses {sorted(meses)}")
        self.onsh = coleta.ons_horario(sorted(meses), ids_h)

        ini_sar = min(inicio, dt.date(fim.year, 1, 1)) - dt.timedelta(days=40)
        self.sar: dict[str, dict] = {}
        for cod in sorted(self.sar_cod):
            try:
                print(f"[SAR] {cod}")
                self.sar[cod] = coleta.sar_cantareira(int(cod), ini_sar, fim)
            except Exception as e:
                self.erros.append(f"SAR {cod}: {e}")
                self.sar[cod] = {}
            # Reserva: dias sem dado no SAR vêm da API Mananciais da Sabesp (mesma medição; conferido em out/2026)
            if cod in coleta.SABESP_CANTAREIRA:
                faltam = (fim - ini_sar).days + 1 - len(self.sar[cod])
                if faltam > 0:
                    try:
                        for d_, v_ in coleta.sabesp_cantareira(cod, ini_sar, fim).items():
                            self.sar[cod].setdefault(d_, v_)
                    except Exception as e:
                        self.erros.append(f"Sabesp (reserva SAR) {cod}: {e}")
        # API Mananciais da Sabesp (Santa Inês etc.). Dia = D-1 07:00 a D 07:00.
        self.sabesp_d: dict[str, dict] = {}
        for chave in sorted(self.sabesp_ch):
            try:
                print(f"[Sabesp] {chave}")
                self.sabesp_d[chave] = coleta.sabesp(chave, ini_sar, fim)
            except Exception as e:
                self.erros.append(f"Sabesp {chave}: {e}")
                self.sabesp_d[chave] = {}
        self.saisp_d: dict[str, dict] = {}
        ini_pcj = inicio - dt.timedelta(days=20)
        for chave in sorted(self.saisp):
            try:
                print(f"[SAISP] {chave}")
                self.saisp_d[chave] = coleta.saisp_diario(coleta.SAISP_POSTOS[chave], ini_pcj, fim)
            except Exception as e:
                self.erros.append(f"SAISP {chave}: {e}")
                self.saisp_d[chave] = {}

        self.faixas_pbi = _ler_json(CONFIG / "faixas.json", {}).get("faixas", {})
        self.param_mensal = atos.valores_mensais()
        self.curvas_sf = carregar_curvas_sf()

    # ---- séries diárias {data_iso: valor}
    def diaria(self, fonte: str) -> dict[str, float]:
        if fonte.startswith("SOMA:"):
            partes = [self.diaria(p) for p in fonte[5:].split("+")]
            dias = set.intersection(*(set(p) for p in partes)) if partes else set()
            return {d: sum(p[d] for p in partes) for d in dias}
        tipo, chave, *campo = fonte.split(":")
        if tipo == "ONS":
            return {d: v[campo[0]] for d, v in self.ons.get(chave, {}).items() if v.get(campo[0]) is not None}
        if tipo == "SAR":
            return {d: v[campo[0]] for d, v in self.sar.get(chave, {}).items() if v.get(campo[0]) is not None}
        if tipo == "SAISP":
            return dict(self.saisp_d.get(chave, {}))
        if tipo == "SABESP":
            return {d: v[campo[0]] for d, v in self.sabesp_d.get(chave, {}).items() if v.get(campo[0]) is not None}
        if tipo == "MAN":
            return {d: v[campo[0]] for d, v in coleta.manual(chave).items() if v.get(campo[0]) is not None}
        if tipo == "ONSH":  # média diária das horas
            acc = defaultdict(list)
            for h, v in self.onsh.get(chave, {}).items():
                if v.get(campo[0]) is not None:
                    acc[h[:10]].append(v[campo[0]])
            return {d: sum(x) / len(x) for d, x in acc.items()}
        raise ValueError(fonte)

    # ---- séries horárias agrupadas por dia {data_iso: [valores]}
    def horaria(self, fonte: str) -> dict[str, list[float]]:
        _, chave, campo = fonte.split(":")
        acc = defaultdict(list)
        for h, v in self.onsh.get(chave, {}).items():
            if v.get(campo) is not None:
                acc[h[:10]].append(v[campo])
        return acc

    def zerados(self, fonte: str) -> dict[str, int]:
        """Registros horários zerados por dia (coleta._linha_ons: defluente, turbinada, vertida e outras = 0)."""
        _, chave, campo = fonte.split(":")
        acc: dict[str, int] = defaultdict(int)
        if campo == "defl":
            for h, v in self.onsh.get(chave, {}).items():
                if v.get("defl_zerado"):
                    acc[h[:10]] += 1
        return acc

    # ---- VU do Sistema Cantareira (% do volume útil total)
    def vu_cantareira(self) -> dict[str, float]:
        dias = set.intersection(*(set(self.sar.get(c, {})) for c in CANTAREIRA_SAR)) if self.sar else set()
        out = {}
        for d in dias:
            vals = [self.sar[c][d].get("vu_hm3") for c in CANTAREIRA_SAR]
            if all(v is not None for v in vals):
                out[d] = sum(vals) / VU_CANTAREIRA_HM3 * 100
        return out


def _ler_json(p: Path, padrao):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return padrao


# ============================================================================ utilidades de calendário
def umido(d: dt.date, meses) -> bool:
    return d.month in meses


def inicio_semana(d: dt.date) -> dt.date:  # semana operativa sábado a sexta (132/2022, art. 8º)
    return d - dt.timedelta(days=(d.weekday() - 5) % 7)


def inicio_janela(d: dt.date, janela: str) -> dt.date:
    if janela == "semana":
        return inicio_semana(d)
    if janela == "mes":
        return d.replace(day=1)
    return d


def fim_janela(d: dt.date, janela: str) -> dt.date:
    if janela == "semana":
        return inicio_semana(d) + dt.timedelta(days=6)
    if janela == "mes":
        prox = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        return prox - dt.timedelta(days=1)
    if janela == "ano":
        return dt.date(d.year, 12, 31)
    return d


def dias(a: dt.date, b: dt.date):
    d = a
    while d <= b:
        yield d
        d += dt.timedelta(days=1)


def media(serie: dict[str, float], a: dt.date, b: dt.date):
    v = [serie[x.isoformat()] for x in dias(a, b) if x.isoformat() in serie]
    return (sum(v) / len(v), len(v)) if v else (None, 0)


# ============================================================================ curvas de segurança (2.081/2017)
MIN_ATENCAO_2081 = {"SFTMAR": 150, "SFXING": 800}  # defluência mínima na faixa de Atenção (arts. 5º, § 2º, e 9º, §§ 2º e 3º)


def _fmt(x: float, casas: int = 1) -> str:
    return f"{x:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def carregar_curvas_sf() -> list[dict]:
    """Ciclos de config/curvas_seguranca_sf.json com a manifestação da ANA do cadastro de atos (2.081/2017, art. 4º)."""
    ciclos = _ler_json(CONFIG / "curvas_seguranca_sf.json", {}).get("ciclos", [])
    manif = atos.manifestacoes_curvas()
    for c in ciclos:
        c["manifestacao_ana"] = manif.get(c["ciclo"])
    return ciclos


def teto_curva(dados, curva: str, vu_id: str, d: dt.date):
    """Defluência média mensal máxima na faixa de Atenção pela curva de segurança do ciclo (2.081/2017, arts. 4º, 5º e 9º).

    Maior patamar cuja curva (armazenamento mínimo no início do mês) fica abaixo do VU do dia anterior ao 1º dia útil do mês;
    nunca abaixo da defluência mínima da faixa (diretriz da ANA registrada nas NT do ONS). Retorna (limite, obs);
    limite None quando falta a curva ou o ato da ANA, e a obs diz o que falta.
    """
    mes = d.strftime("%Y-%m")
    ciclo = next((c for c in dados.curvas_sf if mes in c.get(curva, {}).get("meses", {})), None)
    if ciclo is None:
        return None, f"curva de segurança do ciclo que inclui {d:%m/%Y} não cadastrada (config/curvas_seguranca_sf.json; NT do ONS, art. 4º)"
    if not ciclo.get("manifestacao_ana"):
        return None, f"curvas do ciclo {ciclo['ciclo']} ({ciclo['fonte']}) sem manifestação da ANA localizada"
    util = d.replace(day=1)
    while util.weekday() >= 5 or (util.month == 1 and util.day == 1):
        util += dt.timedelta(days=1)
    serie = dados.diaria(f"ONS:{vu_id}:vu")
    ref, vu = util - dt.timedelta(days=1), None
    for k in range(4):  # tolera até 3 dias sem dado
        vu = serie.get((ref - dt.timedelta(days=k)).isoformat())
        if vu is not None:
            ref -= dt.timedelta(days=k)
            break
    if vu is None:
        return None, f"VU de {vu_id} em {ref:%d/%m/%Y} indisponível para consultar a curva de segurança {ciclo['ciclo']}"
    tab = ciclo[curva]
    ok = [p for p, c in zip(tab["patamares"], tab["meses"][mes]) if c is not None and c <= vu + 1e-9]
    lim = max(ok + [MIN_ATENCAO_2081[curva]])
    obs = (f"curva de segurança {ciclo['ciclo']}: VU {_fmt(vu)}% em {ref:%d/%m/%Y} → máx. {_fmt(lim, 0)} m³/s "
           f"({ciclo['fonte']}; {ciclo['manifestacao_ana']})")
    return float(lim), obs


# ============================================================================ faixas
class Faixas:
    def __init__(self, dados: Dados):
        self.d = dados
        self.cache = {}
        self.divergencias = {}

    def chave_periodo(self, rid: str, d: dt.date) -> tuple[str, dt.date]:
        cfg = FAIXAS[rid]
        if cfg["definicao"] == "semana_sexta":
            ini = inicio_semana(d)
            return ini.isoformat(), ini - dt.timedelta(days=1)
        primeiro = d.replace(day=1)
        if cfg["definicao"] == "mes_dia_anterior":
            return primeiro.strftime("%Y-%m"), primeiro - dt.timedelta(days=1)
        return primeiro.strftime("%Y-%m"), primeiro

    def de(self, rid: str, d: dt.date):
        """Retorna (nome, índice, origem, valor_referência) ou (None, None, motivo, None)."""
        per, ref = self.chave_periodo(rid, d)
        k = (rid, per)
        if k in self.cache:
            return self.cache[k]
        cfg = FAIXAS[rid]
        nomes, lim = cfg["nomes"], cfg["limiares"]
        if "umido" in cfg and umido(d, cfg["umido"]):
            nomes, lim = cfg["nomes_umido"], cfg["limiares_umido"]
        serie = self.d.vu_cantareira() if rid == "CANTAREIRA" else {x: v[cfg["var"]] for x, v in self.d.ons.get(rid, {}).items() if v.get(cfg["var"]) is not None}
        v = serie.get(ref.isoformat())
        if v is None:  # recua até 5 dias se a data de referência faltar
            for j in range(1, 6):
                v = serie.get((ref - dt.timedelta(days=j)).isoformat())
                if v is not None:
                    break
        calc = None if v is None else (nomes[next((i for i, l in enumerate(lim) if v >= l), len(lim))],
                                       next((i for i, l in enumerate(lim) if v >= l), len(lim)), "calculada", round(v, 2))
        pbi = self.d.faixas_pbi.get(f"{rid}|{per}")
        if pbi:  # faixa publicada (boletim ANA ou Power BI) prevalece; divergência com o cálculo é registrada
            if isinstance(pbi, str):
                pbi = {"faixa": pbi}
            nome = pbi.get("faixa")
            idx = pbi.get("idx")
            if idx is None:
                idx = next((i for i, n in enumerate(nomes) if n.lower() == nome.lower()), None)
            res = (nome, idx, pbi.get("origem", "Power BI"), pbi.get("vu_ref") if pbi.get("vu_ref") is not None else (calc[3] if calc else None))
            if calc and calc[1] != idx:
                self.divergencias[k] = {"publicada": nome, "calculada": calc[0], "vu_calculado": calc[3]}
        else:
            res = calc or (None, None, "sem dado de referência", None)
        self.cache[k] = res
        return res


def min_estagio(regra, r: str, k: int, iso: str):
    """Mínimo de VU do reservatório r no estágio k na data iso, com as revisões temporárias por comunicado (1.382/2015, art. 1º, § 2º)."""
    for rev in regra.get("revisoes", []):
        if rev["fonte"] == r and rev["estagio"] == k and rev["inicio"] <= iso <= rev["fim"]:
            return rev["valor"], rev
    return regra["fontes"][r][k], None


def _historico_estagios(self, regra):
    """Estágio de deplecionamento dia a dia (1.382/2015, art. 1º, V, § 1º).
    Início: menor estágio compatível com os VUs do primeiro dia disponível. Avança para o estágio seguinte quando
    todos os reservatórios atingem o mínimo do estágio atual (com variação absoluta de 5 p.p.); volta ao anterior quando todos
    superam os mínimos do estágio anterior. Interpretação a validar pela área."""
    if "_est" in self.cache:
        return self.cache["_est"]
    tol, mins = regra["tol_pp"], regra["fontes"]  # variação absoluta, em pontos percentuais de VU
    series = {r: self.d.diaria(f"ONS:{r}:vu") for r in mins}
    dias_c = sorted(set.intersection(*(set(s) for s in series.values())))
    hist, est = {}, None
    for d in dias_c:
        vus = {r: series[r][d] for r in mins}
        if est is None:
            est = next((k for k in range(3) if all(vus[r] >= min_estagio(regra, r, k, d)[0] - tol for r in mins)), 2)
        m = lambda r, k: min_estagio(regra, r, k, d)[0]  # noqa: E731
        while est < 2 and all(vus[r] <= m(r, est) + tol for r in mins):
            est += 1
        while est > 0 and all(vus[r] >= m(r, est - 1) for r in mins):
            est -= 1
        hist[d] = (est, vus)
    self.cache["_est"] = hist
    return hist


Faixas.estagios = _historico_estagios


# ============================================================================ avaliação
def classificar(valor, limite, sentido: str, tol):
    """sentido 'max' (valor ≤ limite) ou 'min' (valor ≥ limite). Retorna (status, folga, folga_pct)."""
    if limite is None:  # a norma não fixa limite nesta faixa/período: não há obrigação a apurar (decisão SOE, 09/11/2026)
        return NA, None, None
    if valor is None:
        return SD, None, None
    folga = (limite - valor) if sentido == "max" else (valor - limite)
    pct = folga / limite * 100 if limite else None
    if folga >= -1e-9:
        return OK, folga, pct
    if tol and abs(folga) <= abs(limite) * tol + 1e-9:
        return TOL, folga, pct
    return NAO, folga, pct


def _sel(regra, chave, d, idx=None):
    """Seleciona valor de 'tetos'/'pisos' por período (todos/umido/seco) e faixa."""
    tab = regra[chave]
    if "todos" in tab:
        v = tab["todos"]
    else:
        v = tab["umido"] if umido(d, regra.get("umido", [])) else tab["seco"]
    if isinstance(v, list):
        return v[idx] if idx is not None and idx < len(v) else None
    return v


# ============================================================================ informes do agente (Res. ANA 49/2018, §§ 2º a 5º)
INFORMES_FC = _ler_json(CONFIG / "informes_foz_chapeco.json", {"semanas": {}, "base_inicio": None, "base_fim": None})
CARACT = {"baixas": "baixas vazões", "altas": "altas vazões"}


def _dh(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]} {iso[11:16]}"


def _referencia(envios: list[dict], sexta: dt.date) -> dict | None:
    """Informe de referência do fim de semana: o último recebido até 0h de sexta; sem ele, o primeiro recebido."""
    validos = [e for e in envios if e["tipo"] != "cancelamento"]
    antes = [e for e in validos if e["recebido"] <= f"{sexta.isoformat()}T00:00"]
    return antes[-1] if antes else (validos[0] if validos else None)


def avaliar_informe(regra, dados: Dados, d: dt.date, out: dict) -> dict:
    """§ 2º (informe até 12h de quinta), § 3º (máxima prevista em baixas vazões) e §§ 4º/5º (aviso de ultrapassagem).
    §§ 2º e 3º são apurados na quinta; §§ 4º e 5º, no domingo. A sexta de referência é a do fim de semana."""
    t = regra["tipo"]
    dia_apuracao = 6 if t == "aviso_fds" else 3
    if d.weekday() != dia_apuracao:
        out["st"] = NA
        return out
    sexta = d + dt.timedelta(days=1) if dia_apuracao == 3 else d - dt.timedelta(days=2)
    ini, fim = INFORMES_FC.get("base_inicio"), INFORMES_FC.get("base_fim")
    if not ini or sexta.isoformat() < ini or (fim and (sexta - dt.timedelta(days=1)).isoformat() > fim):
        out["obs"] = (f"fora da base de e-mails do agente consolidada pela SOE ({ini[8:]}/{ini[5:7]}/{ini[:4]} a "
                      f"{fim[8:]}/{fim[5:7]}/{fim[:4]})" if ini and fim else "base de e-mails do agente não carregada")
        return out  # Sem dado
    envios = INFORMES_FC["semanas"].get(sexta.isoformat(), [])
    if not envios:
        out["obs"] = "informe não localizado na base de e-mails da SOE"
        return out  # Sem dado: a base é a caixa de e-mails da SOE, não o protocolo da ANA
    validos = [e for e in envios if e["tipo"] != "cancelamento"]

    if t == "informe_fds":
        prazo = f"{(sexta - dt.timedelta(days=1)).isoformat()}T12:00"
        no_prazo = [e for e in validos if e["recebido"] <= prazo]
        if not validos:
            out["st"], out["obs"] = NAO, f"só aviso de cancelamento ({_dh(envios[0]['recebido'])}), sem informe de programação"
            return out
        faltas = []
        if no_prazo:
            base, cab = no_prazo, f"informe recebido em {_dh(no_prazo[0]['recebido'])}"
        elif validos[0]["encaminhado"]:
            base = validos[:1]
            cab = f"informe recebido por encaminhamento em {_dh(validos[0]['recebido'])} (horário do envio original não verificado)"
        else:
            base, cab = validos[:1], f"informe recebido em {_dh(validos[0]['recebido'])}, depois das 12h de quinta"
            faltas.append("prazo")
        progs = [e for e in base if e["tipo"] == "programacao"]
        notas = [cab]
        if not progs:
            faltas.append("programação")
            notas.append("sem a programação de defluências")
        elif max(e["horas"] for e in progs) < 61:
            faltas.append("programação")
            notas.append(f"programação incompleta ({max(e['horas'] for e in progs)} de 61 h de 0h de sexta a 12h de domingo)")
        car = [e["caract"] for e in base if e["caract"] in CARACT]
        if car:
            notas.append(f"período de {CARACT[car[-1]]}")
        else:
            faltas.append("caracterização")
            notas.append("sem a caracterização do período")
        out["st"], out["obs"] = (NAO if faltas else OK), "; ".join(notas)
        return out

    ref = _referencia(envios, sexta)
    if ref is None or ref["caract"] not in CARACT:
        out["st"], out["obs"] = NA, "período não caracterizado no informe"
        return out
    if ref["caract"] != "baixas":
        out["st"], out["obs"] = NA, f"período de altas vazões (informe de {_dh(ref['recebido'])})"
        return out
    mx = ref.get("max_12h_12h")

    if t == "maxprev_fds":
        if ref["tipo"] != "programacao" or mx is None:
            out["st"], out["obs"] = NAO, f"período de baixas vazões sem a vazão máxima prevista (informe de {_dh(ref['recebido'])})"
            return out
        out["v"], out["lim"] = mx, regra["limite"]
        out["st"], out["folga"], out["pct"] = classificar(mx, regra["limite"], "max", None)
        out["obs"] = f"máxima prevista de 12h de sexta a 12h de domingo no informe de {_dh(ref['recebido'])}"
        if out["st"] == NAO:
            out["obs"] += "; programação acima de 1.000 m³/s em período de baixas vazões"
        return out

    # aviso_fds (§§ 4º e 5º): defluência verificada acima da máxima prevista, de 12h de sexta a 12h de domingo.
    # Hora H da planilha do agente = instante H+1 do ONS (fim do intervalo horário).
    if ref["tipo"] != "programacao" or mx is None:
        out["st"], out["obs"] = NA, "sem vazão máxima prevista no informe (ver § 3º)"
        return out
    horas = dados.onsh.get("RIUHFC", {})
    a, b = f"{sexta.isoformat()} 13:00", f"{d.isoformat()} 13:00"
    jan = sorted((h, v["defl"]) for h, v in horas.items() if a <= h <= b and v.get("defl") is not None)
    if len(jan) < 36:
        out["obs"] = f"dado horário do ONS insuficiente ({len(jan)} de 49 h)"
        return out
    vmax = max(v for _, v in jan)
    out["v"], out["lim"] = vmax, mx
    acima = [(h, v) for h, v in jan if v > mx + 1e-9]
    if not acima:
        out["st"], out["obs"] = NA, f"sem ultrapassagem da máxima prevista ({_fmt(mx, 0)} m³/s)"
        return out
    h1 = dt.datetime.strptime(acima[0][0], "%Y-%m-%d %H:%M") - dt.timedelta(hours=1)  # hora da planilha
    limite_aviso = dt.datetime.combine(d, dt.time(12)) + dt.timedelta(hours=regra["horas_aviso"])
    avisos = [e for e in envios if e["recebido"] > ref["recebido"] and e["recebido"] <= limite_aviso.isoformat(timespec="minutes")]
    base = (f"{len(acima)} h acima da máxima prevista ({_fmt(mx, 0)} m³/s), a 1ª em {h1:%d/%m/%Y %H:%M}; "
            f"máxima verificada {_fmt(vmax, 0)} m³/s")
    if avisos:
        av = avisos[0]
        tipo = "cancelamento da programação" if av["tipo"] == "cancelamento" else "retificação da programação"
        atraso = (dt.datetime.fromisoformat(av["recebido"]) - h1).total_seconds() / 3600
        quando = f"{atraso:.0f} h depois da 1ª ultrapassagem" if atraso > 0 else "antes da 1ª ultrapassagem"
        out["st"], out["obs"] = OK, f"{base}; aviso: {tipo} recebida em {_dh(av['recebido'])} ({quando})"
    else:
        out["st"], out["obs"] = NAO, f"{base}; sem aviso do agente na base de e-mails da SOE"
    return out


def avaliar(regra, dados: Dados, faixas: Faixas, d: dt.date) -> dict:
    t = regra["tipo"]
    iso = d.isoformat()
    out = {"d": iso, "v": None, "lim": None, "st": SD, "folga": None, "pct": None, "faixa": None, "orig": None, "obs": None}

    vig = VIGENCIA.get(regra["resolucao"])
    if vig and iso < vig:
        out["st"], out["obs"] = NA, f"antes da entrada em vigor ({vig[8:]}/{vig[5:7]}/{vig[:4]})"
        return out
    rev = REVOGACAO.get(regra["resolucao"])
    if rev and iso >= rev[0]:
        out["st"], out["obs"] = NA, f"norma revogada pela {rev[1]}"
        return out
    vac = VIGENCIA_A_CONFERIR.get(regra["resolucao"])
    if vac and iso < vac:
        out["st"], out["obs"] = NA, f"antes de {vac[8:]}/{vac[5:7]}/{vac[:4]}: data de entrada em vigor (comunicado da ANA) a conferir"
        return out

    def com_faixa(rid):
        nome, idx, orig, ref = faixas.de(rid, d)
        out["faixa"], out["orig"] = nome, orig
        return idx

    if t == "teto":
        idx = com_faixa(regra["faixa"])
        if idx is None:
            out["st"] = SD
            out["obs"] = "faixa indisponível"
            return out
        tet = _sel(regra, "tetos", d, idx)
        janela = regra.get("janela", "dia")
        lim = None
        if isinstance(tet, dict):
            janela = tet.get("janela", janela)
            if "param" in tet:
                lim = PARAMETROS[tet["param"]]["valor"]
                out["obs"] = PARAMETROS[tet["param"]]["fonte"]
            else:
                pm = tet.get("param_mensal")
                lim = dados.param_mensal.get(f"{pm}|{d.strftime('%Y-%m')}") if pm else None
                if lim is not None:
                    out["obs"] = f"teto fixado por ato: {atos.citacao_mensal(pm + '|' + d.strftime('%Y-%m'))}"
                elif "curva" in tet:
                    lim, out["obs"] = teto_curva(dados, tet["curva"], tet.get("vu", regra["faixa"]), d)
                elif "padrao" in tet:  # limite da própria norma quando não há ato do mês
                    lim, out["obs"] = tet["padrao"], tet.get("obs_padrao")
                if lim is not None and "limite" in tet and tet["limite"] < lim:
                    lim = tet["limite"]
                    out["obs"] = f"{out['obs']}; limitado a {_fmt(tet['limite'], 0)} m³/s no período seco"
            if lim is None and tet.get("nao_se_aplica"):  # a norma não fixa teto próprio nesta faixa e período
                out["st"], out["obs"] = NA, tet["nao_se_aplica"]
                if tet.get("ref_curva"):
                    ref_lim, ref_obs = teto_curva(dados, tet["ref_curva"], tet.get("vu", regra["faixa"]), d)
                    if ref_lim is not None:
                        out["obs"] += f" (referência: {ref_obs.replace('máx.', 'máx. de Xingó')})"
                out["v"] = media(dados.diaria(regra["fonte"]), inicio_janela(d, janela), d)[0]
                return out
            if lim is None:
                out["st"] = PP
                out["obs"] = out["obs"] or tet.get("pendente") or "teto mensal não cadastrado em config/atos_complementares.json"
                if tet.get("ref_curva"):
                    ref_lim, ref_obs = teto_curva(dados, tet["ref_curva"], tet.get("vu", regra["faixa"]), d)
                    if ref_lim is not None:
                        out["obs"] += f" (referência: {ref_obs.replace('máx.', 'máx. de Xingó')})"
                vm = media(dados.diaria(regra["fonte"]), inicio_janela(d, janela), d)[0]
                legal, tol = tet.get("teto_legal"), (regra["tol"] or 0) if regra["niveis"] == 3 else 0
                # Sem o teto do mês, só há conclusão quando a média passa do limite legal do período (o teto real é menor ou igual).
                if not (legal and vm is not None and vm > legal * (1 + tol)):
                    out["v"] = vm
                    return out
                lim = legal
                out["obs"] = f"teto do mês não definido; média acima do limite legal de {_fmt(legal, 0)} m³/s ({out['obs']})"
        elif tet is not None:
            lim = float(tet)
        serie = dados.diaria(regra["fonte"])
        if iso not in serie:
            return out
        v, _ = media(serie, inicio_janela(d, janela), d)
        out["v"], out["lim"] = v, lim
        if janela != regra.get("janela", "dia"):
            out["ag"] = AGREG_JANELA.get(janela)  # agregação aplicada neste dia difere da padrão da regra
        out["st"], out["folga"], out["pct"] = classificar(v, lim, "max", regra["tol"] if regra["niveis"] == 3 else None)
        if lim is None:
            out["obs"] = "sem limite na faixa (a norma não restringe)"
            return out
        if fim_janela(d, janela) > d and janela != "dia":
            out["obs"] = ((out["obs"] or "") + "; janela em curso").strip("; ")
        return em_curso(out, d, janela)

    if t == "piso":
        idx = None
        if regra.get("faixa"):
            idx = com_faixa(regra["faixa"])
            if regra.get("sem_faixa5") and idx == 4:
                out["st"] = NA
                return out
        lim = _sel(regra, "pisos", d, idx)
        if isinstance(regra["pisos"].get("todos", regra["pisos"].get("umido")), list) and idx is None:
            out["obs"] = "faixa indisponível"
            return out
        serie = dados.diaria(regra["fonte"])
        v = serie.get(iso)
        out["v"], out["lim"] = v, lim
        tol = regra["tol"] if regra["niveis"] == 3 else None
        if tol and regra.get("tol_desde") and iso < regra["tol_desde"]:
            tol = None  # tolerância só vale a partir do ato que a fixou
        out["st"], out["folga"], out["pct"] = classificar(v, lim, "min", tol)
        if out["st"] == TOL and regra.get("tol_ato"):
            out["obs"] = f"tolerância de {regra['tol'] * 100:.0f}% ({regra['tol_ato']})"
        return out

    if t == "teto_diario":
        lim = _sel(regra, "tetos", d)
        v = dados.diaria(regra["fonte"]).get(iso)
        if lim is None and regra.get("param_mensal"):  # vazão de restrição mensal fixada por ato (restricao_mensal)
            chave = f"{regra['param_mensal']}|{d.strftime('%Y-%m')}"
            lim = dados.param_mensal.get(chave)
            if lim is not None:
                out["obs"] = f"vazão de restrição fixada por ato: {atos.citacao_mensal(chave)}"
        if lim is None and regra.get("pendente"):
            out["v"], out["st"], out["obs"] = v, PP, regra["pendente"]
            return out
        if regra.get("sentido") == "inverso" and v is not None:
            # a Sabesp publica o bombeamento Atibainha -> Jaguari como valor negativo
            if v >= 0:
                out["st"], out["lim"], out["obs"] = NA, lim, "sem bombeamento no sentido inverso"
                return out
            v = -v
        out["v"], out["lim"] = v, lim
        out["st"], out["folga"], out["pct"] = classificar(v, lim, "max", None)
        return out

    if t == "vu_min":
        nome, idx, orig, _ = faixas.de(regra["condicao"]["faixa"], d)
        out["faixa"], out["orig"] = (f"{FAIXAS_NOME.get(regra['condicao']['faixa'], '')}: {nome}" if nome else None), orig
        v = dados.diaria(regra["fonte"]).get(iso)
        out["v"], out["lim"] = v, regra["minimo"]
        if nome is None:
            out["obs"] = "faixa da condição indisponível"
            return out
        if nome not in regra["condicao"]["em"]:
            out["st"] = NA
            return out
        out["st"], out["folga"], out["pct"] = classificar(v, regra["minimo"], "min", None)
        return out

    if t in ("intervalo", "intervalo_se"):
        v = dados.diaria(regra["fonte"]).get(iso)
        if t == "intervalo_se":
            q = dados.diaria(regra["condicao_fonte"]).get(iso)
            if q is not None and q <= 0:
                out["v"], out["st"] = v, NA
                return out
        out["v"] = v
        if v is None:
            return out
        f_min, f_max = v - regra["minimo"], regra["maximo"] - v
        out["lim"] = f"{regra['minimo']:.2f}–{regra['maximo']:.2f}"
        out["folga"] = min(f_min, f_max)
        out["st"] = OK if out["folga"] >= -1e-9 else NAO
        return out

    if t == "teto_cota":
        if d.month not in regra["meses"]:
            out["st"] = NA
            return out
        v = dados.diaria(regra["fonte"]).get(iso)
        lim = regra.get("maximo")
        if "maximo_meses" in regra:  # limite que varia no ano; valor mensal informado (param_mensal) prevalece
            pm = regra.get("param_mensal")
            lim = dados.param_mensal.get(f"{pm}|{d.strftime('%Y-%m')}") if pm else None
            if lim is not None:
                out["obs"] = f"nível fixado por ato: {atos.citacao_mensal(pm + '|' + d.strftime('%Y-%m'))}"
            else:
                lim = regra["maximo_meses"].get(str(d.month))
                if lim is not None and regra.get("obs_maximo"):
                    out["obs"] = regra["obs_maximo"]
            if lim is None:
                out["v"], out["st"], out["obs"] = v, PP, regra["pendente"]
                return out
        out["v"], out["lim"] = v, lim
        out["st"], out["folga"], out["pct"] = classificar(v, lim, "max", None)
        return out

    if t in ("piso_horario", "teto_horario"):
        h = dados.horaria(regra["fonte"]).get(iso)
        nz = dados.zerados(regra["fonte"]).get(iso, 0)
        txt_z = (f"{nz} registro(s) horário(s) zerado(s) no ONS (defluente, turbinada, vertida e outras estruturas = 0), "
                 "tratado(s) como falha de dado") if nz else ""
        if not h:
            out["obs"] = f"sem dado horário; {txt_z}" if nz else "sem dado horário"
            return out
        if t == "piso_horario":
            v, lim, sentido = min(h), regra["minimo"], "min"
        else:
            v, lim, sentido = max(h), regra["maximo"], "max"
        out["v"], out["lim"] = v, lim
        out["st"], out["folga"], out["pct"] = classificar(v, lim, sentido, None)
        out["obs"] = f"{len(h)} registros horários"
        if nz:
            if out["st"] == NAO:
                # descumprimento comprovado nas horas com dado: o status se mantém
                out["obs"] += f"; {txt_z}"
            else:
                # as horas zeradas não podem ser verificadas: o dia não é dado como cumprido
                extremo = "mínimo" if sentido == "min" else "máximo"
                out["st"], out["folga"], out["pct"] = SD, None, None
                out["obs"] = f"{txt_z}; nos demais {len(h)} registros, {extremo} de {_fmt(v)} m³/s"
        return out

    if t == "volume_anual":
        serie = dados.diaria(regra["fonte"])
        if iso not in serie:
            return out
        ini = d.replace(month=1, day=1)
        vol = sum(max(serie.get(x.isoformat(), 0.0), 0.0) for x in dias(ini, d)) * 86400 / 1e6  # valores negativos = sentido inverso
        vol = round(vol, 2)  # resolução de 0,01 hm³: diferenças menores estão abaixo da precisão do dado da Sabesp
        par = PARAMETROS[regra["param"]]
        # limite do ano: comunicado cadastrado em por_ano; sem comunicado, vale o limite base da resolução
        lim = par.get("por_ano", {}).get(str(d.year), par.get("base")) if "por_ano" in par else par["valor"]
        out["v"], out["lim"], out["obs"] = vol, lim, par.get("fonte_por_ano", {}).get(str(d.year), par["fonte"])
        if lim is None:
            out["st"], out["obs"] = PP, f"limite anual de {d.year} não informado (PARAMETROS['{regra['param']}']['por_ano'])"
            return out
        out["st"], out["folga"], out["pct"] = classificar(vol, lim, "max", None)
        if out["st"] == NAO and str(d.year) not in par.get("por_ano", {}):
            out["obs"] += "; acima do limite base: verificar se houve comunicado de volume suplementar no ano"
        return em_curso(out, d, "ano")  # avaliado no fechamento do ano (31/12)

    if t == "fds":
        if d.weekday() != 6:  # avaliado no domingo
            out["st"] = NA
            return out
        sexta = d - dt.timedelta(days=2)
        horas = dados.onsh.get("RIUHFC", {})
        janela = [v["defl"] for h, v in horas.items()
                  if f"{sexta.isoformat()} 12:00" <= h <= f"{d.isoformat()} 12:00" and v.get("defl") is not None]
        # gatilho: previsão de afluência sex–dom do ONS (art. 1º, § 1º), cadastrada como previsao_semanal
        prev = atos.previsoes().get(f"{regra.get('previsao')}|{sexta.isoformat()}")
        if prev is None:
            out["st"], out["obs"] = PP, regra["pendente"]
            out["v"] = max(janela) if janela else None
            return out
        out["obs"] = f"afluência prevista sex–dom {_fmt(prev['valor'], 0)} m³/s ({prev['citacao']})"
        if prev["valor"] > regra["limite"]:
            out["st"] = NA
            out["obs"] += "; acima de 1.000 m³/s: sem restrição"
            return out
        if not janela:
            out["obs"] += "; sem dado horário"
            return out
        v = max(janela)
        out["v"], out["lim"] = v, regra["limite"]
        out["st"], out["folga"], out["pct"] = classificar(v, regra["limite"], "max", None)
        return out

    if t in ("informe_fds", "maxprev_fds", "aviso_fds"):
        return avaliar_informe(regra, dados, d, out)

    if t == "constante":
        a = dt.date(d.year, int(regra["inicio"][:2]), int(regra["inicio"][3:]))
        b = dt.date(d.year, int(regra["fim"][:2]), int(regra["fim"][3:]))
        if not (a <= d <= b):
            out["st"] = NA
            return out
        serie = dados.diaria(regra["fonte"])
        ato = atos.vazoes_temporada().get(f"{regra.get('temporada')}|{d.year}") if regra.get("temporada") else None
        v = serie.get(iso)
        if not ato:  # sem a vazão informada pelo ONS (Res. ANA 70/2021, art. 6º, § 3º), não há referência
            out["v"], out["st"], out["obs"] = v, PP, regra["pendente"]
            return out
        m = ato["valor"]
        out["obs"] = f"vazão da temporada fixada por ato: {ato['citacao']}"
        if v is None or m is None:
            return out
        out["v"], out["lim"] = v, f"{m * (1 - regra['tol']):.0f}–{m * (1 + regra['tol']):.0f}"
        out["folga"] = m * regra["tol"] - abs(v - m)
        out["st"] = OK if out["folga"] >= 0 else NAO
        return out

    if t == "vu_datas":
        alvo = [dt.date(d.year, int(x[:2]), int(x[3:])) for x in regra["datas"]]
        if d not in alvo:
            out["st"] = NA
            return out
        v = dados.diaria(regra["fonte"]).get(iso)
        out["v"], out["lim"] = v, regra["minimo"]
        out["st"], out["folga"], out["pct"] = classificar(v, regra["minimo"], "min", None)
        return out

    if t == "estagios":
        hist = faixas.estagios(regra)
        reg = hist.get(iso)
        if reg is None:
            return out
        estagio, vus = reg
        tol = regra["tol_pp"]
        aval, abaixo, acima, revistos = [], [], [], []
        for r, v in vus.items():
            lim, rev = min_estagio(regra, r, estagio, iso)
            if rev:
                revistos.append(f"mínimo de {NOME_ONS.get(r, r)} no {estagio + 1}º estágio revisto para {rev['valor']}% ({rev['ato']})")
            dev = v - lim  # desvio absoluto, em p.p. de VU
            st = OK if dev >= 0 else (TOL if dev >= -tol - 1e-9 else NAO)
            if -tol - 1e-9 <= dev < 0:
                abaixo.append(f"{NOME_ONS.get(r, r)} {dev:+.1f} p.p.")
            elif 0 <= dev <= tol + 1e-9:
                acima.append(f"{NOME_ONS.get(r, r)} {dev:+.1f} p.p.")
            aval.append((dev, st, r, v, lim))
        ordem = {OK: 0, TOL: 1, NAO: 2}
        dev, _, r, v, lim = min(aval)
        out["st"] = max((x[1] for x in aval), key=lambda s: ordem[s])
        out["v"], out["lim"], out["folga"], out["pct"] = v, lim, dev, (dev / lim * 100 if lim else None)
        if out["st"] == TOL:
            out["lado"] = "abaixo"
        elif acima:
            out["lado"] = "acima"
        out["faixa"], out["orig"] = f"{estagio + 1}º estágio", "inferido do histórico"
        partes = [f"menor folga: {NOME_ONS.get(r, r)}"]
        if abaixo:
            partes.append("tolerância para baixo: " + ", ".join(abaixo))
        if acima:
            partes.append("tolerância para cima: " + ", ".join(acima))
        partes.append(", ".join(f"{NOME_ONS.get(k, k)} {x:.1f}%" for k, x in vus.items()))
        out["obs"] = "; ".join(partes + revistos)
        return out

    if t == "movel":
        idx = com_faixa(regra["faixa"])
        if not umido(d, regra["umido"]):
            out["st"] = NA
            return out
        if idx is None:
            return out
        meta = regra["metas"][idx]
        if meta is None:
            out["st"] = NA
            return out
        serie = dados.diaria(regra["fonte"])
        v, n = media(serie, d - dt.timedelta(days=regra["dias"] - 1), d)
        if n < 10:
            return out
        out["v"], out["lim"] = v, meta
        out["st"], out["folga"], out["pct"] = classificar(v, meta, "min", None)
        return out

    if t == "media_periodo":
        a = dt.date(d.year, int(regra["inicio"][:2]), int(regra["inicio"][3:]))
        b = dt.date(d.year, int(regra["fim"][:2]), int(regra["fim"][3:]))
        if not (a <= d <= b):
            out["st"] = NA
            return out
        soma = dados.diaria("SOMA:" + "+".join(regra["fontes"]))
        v, n = media(soma, a, d)
        if v is None:
            return out
        out["v"], out["lim"] = v, regra["minimo"]
        if regra.get("informativa"):
            # garantia de disponibilidade (decisão da SOE em 04/11/2026): acompanha o volume, não gera descumprimento
            out["st"] = NA
            out["folga"], out["pct"] = round(v - regra["minimo"], 2), None
        else:
            out["st"], out["folga"], out["pct"] = classificar(v, regra["minimo"], "min", None)
        out["obs"] = f"{v * n * 86400 / 1e6:.1f} hm³ liberados em {n} dias"
        resta = (b - d).days
        if regra.get("informativa"):
            garantido = regra["minimo"] * ((b - a).days + 1) * 86400 / 1e6
            out["obs"] += f" de {garantido:.1f} hm³ garantidos; saldo disponível ao PCJ {garantido - v * n * 86400 / 1e6:.1f} hm³"
            out["lib"], out["gar"] = round(v * n * 86400 / 1e6, 1), round(garantido, 1)
        elif resta > 0:
            total = (b - a).days + 1
            nec = (regra["minimo"] * total - v * n) / resta
            out["obs"] += f"; período em curso: média necessária nos {resta} dias restantes = {nec:.1f} m³/s"
        return out

    if t == "teto_cantareira":
        idx = com_faixa(regra["faixa"])
        serie = dados.diaria(regra["fonte"])
        if idx is None or iso not in serie:
            out["obs"] = "série de Santa Inês sem dado na API Mananciais da Sabesp (EEAB 36)"
            return out
        v, _ = media(serie, d.replace(day=1), d)
        lim = regra["limites"][idx]
        if 1 <= idx <= 3:
            tr, _ = media(dados.diaria(regra["soma_transf"]), d.replace(day=1), d)
            lim += tr or 0.0
        out["v"], out["lim"] = v, lim
        out["st"], out["folga"], out["pct"] = classificar(v, lim, "max", None)
        if fim_janela(d, "mes") > d:
            out["obs"] = "janela em curso"
        return em_curso(out, d, "mes")

    raise ValueError(f"tipo desconhecido: {t}")


NOME_ONS = {"PBFUNI": "Funil", "PBSTAB": "Santa Branca", "PBPARA": "Paraibuna", "PBJAGU": "Jaguari"}
FAIXAS_NOME = {"GRFURN": "Furnas", "PRITUM": "Itumbiara", "SFSOBR": "Sobradinho"}


# ============================================================================ execução
def _r(x, n=2):
    return round(x, n) if isinstance(x, float) else x


def parametro(regra) -> str:
    """Nome do parâmetro apurado (grandeza + agregação), exibido junto do valor no painel."""
    t, fonte = regra["tipo"], regra.get("fonte")
    campo = str(fonte or "").split(":")[-1] if isinstance(fonte, str) else ""
    rid = regra["id"]
    if t == "estagios":
        return "Volume útil dos reservatórios do Paraíba do Sul (menor margem ao mínimo do estágio)"
    if t == "media_periodo":
        return "Vazão liberada ao PCJ (Jaguari-Jacareí + Cachoeira + Atibainha), média desde 1º/jun"
    if t == "volume_anual":
        return "Volume captado na EEAB Jaguari (Sabesp), acumulado desde 1º/jan"
    if t == "teto_cantareira":
        return "Vazão captada na EESI (Santa Inês), média do mês"
    if t == "fds":
        return "Vazão defluente horária, sex 12h a dom 12h"
    if t == "informe_fds":
        return "Informe semanal do agente (prazo, programação e caracterização)"
    if t == "maxprev_fds":
        return "Vazão defluente máxima programada no informe, sex 12h a dom 12h"
    if t == "aviso_fds":
        return "Vazão defluente horária máxima, sex 12h a dom 12h, ante a máxima prevista"
    if str(fonte).startswith("SAISP:"):
        base = "Vazão no posto fluviométrico"
    elif campo == "defl":
        base = "Descarga para jusante" if str(fonte).startswith(("SAR:", "SOMA:SAR")) else "Vazão defluente"
    elif str(fonte).startswith("SABESP:jaguari_ps"):
        base = ("Vazão captada no Atibainha (sentido inverso, EEAB Jaguari/Sabesp), dia de 07h a 07h" if regra.get("sentido") == "inverso"
                else "Vazão captada na EEAB Jaguari (Sabesp), dia de 07h a 07h")
    elif campo == "transf":
        base = "Vazão bombeada ao Guandu" if "PBSTAC" in rid else "Vazão captada na interligação Jaguari–Atibainha"
    elif campo == "vu":
        base = "Volume útil"
    elif campo in ("nivel", "cota"):
        base = "Nível d'água (cota)"
    elif campo == "afl":
        base = "Vazão afluente"
    else:
        base = "Valor"
    agreg = {"piso_horario": "mínimo horário do dia", "teto_horario": "máximo horário do dia", "movel": "média móvel de 15 dias",
             "constante": "média diária", "piso": "média diária", "teto_diario": "média diária",
             "vu_min": "diário", "vu_datas": "na data de verificação", "intervalo": "diário", "intervalo_se": "diário",
             "teto_cota": "diário"}.get(t)
    if t == "teto":
        agreg = AGREG_JANELA.get(regra.get("janela", "dia"), "média diária")
    return f"{base}, {agreg}" if agreg else base


AGREG_JANELA = {"dia": "média diária", "semana": "média da semana operativa (sáb–sex)", "mes": "média do mês"}


def unidade(regra) -> str:
    campo = str(regra.get("fonte", "")).split(":")[-1]
    if regra["tipo"] == "volume_anual":
        return "hm³"
    if regra["tipo"] in ("vu_min", "vu_datas", "estagios") or campo in ("vu",):
        return "%"
    if regra["tipo"] in ("teto_cota",) or campo in ("cota", "nivel"):
        return "m"
    return "m³/s"


# Triagem de dias candidatos a controle de cheias (só sinaliza; não altera status). Critério empírico a partir dos
# episódios de 2025/2026: bombeamento em Santa Cecília abaixo do piso com tolerância (113,05 m³/s) e vazão incremental
# de Santana acima de 25 m³/s no dia, na véspera ou no dia seguinte (regras de cheias do Paraíba do Sul, itens 3.2.4/3.3.5).
TRIAGEM_CHEIAS = {"regra": "1382-PBSTAC-guandu", "transf_max": 113.05, "incr_min": 25.0}


def candidatos_cheias(ons: dict, inicio: dt.date, fim: dt.date) -> list[dict]:
    """Dias com indício de controle de cheias em Santa Cecília, com a situação cadastrada que os cobre, se houver."""
    sc, sant, cfg = ons.get("PBSTAC", {}), ons.get("RPSANT", {}), TRIAGEM_CHEIAS
    out = []
    for d in dias(inicio, fim):
        iso = d.isoformat()
        tr = (sc.get(iso) or {}).get("transf")
        if tr is None or tr >= cfg["transf_max"]:
            continue
        inc = [(sant.get((d + dt.timedelta(k)).isoformat()) or {}).get("incr") for k in (-1, 0, 1)]
        inc = [x for x in inc if x is not None]
        if not inc or max(inc) <= cfg["incr_min"]:
            continue
        cob = [e["id"] for e in EVENTOS if cfg["regra"] in e["regras"] and e["inicio"] <= iso <= (e.get("fim") or "9999-12-31")]
        out.append({"d": iso, "sistema": "Paraíba do Sul", "regra": cfg["regra"], "transf": round(tr, 2),
                    "incr_max": round(max(inc), 2), "situacao": cob[0] if cob else None})
    return out


def executar(inicio: dt.date, fim: dt.date, meses_horarios: int) -> dict:
    dados = Dados(inicio, fim, meses_horarios)
    faixas = Faixas(dados)
    ultimo_ons = max((max(v) for v in dados.ons.values() if v), default=None)
    saida = {"gerado_em": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
             "periodo": [inicio.isoformat(), fim.isoformat()], "ultimo_dado_ons": ultimo_ons,
             "erros_coleta": dados.erros, "parametros": PARAMETROS, "eventos": EVENTOS,
             "atos_complementares": atos.resumo(), "versao_asreg": _ler_json(CONFIG / "versao_asreg.json", None), "regras": []}
    for regra in REGRAS:
        serie = []
        for d in dias(inicio, fim):
            try:
                a = avaliar(regra, dados, faixas, d)
            except Exception as e:  # uma regra com problema não derruba o painel
                a = {"d": d.isoformat(), "st": SD, "obs": f"erro: {e}"}
            if a.get("st") == NAO and regra.get("alerta"):
                a["obs"] = "; ".join(x for x in (a.get("obs"), "verificar se a redução foi justificada") if x)
            ev = obs_eventos(regra["id"], a["d"])
            if ev and a.get("st") not in (SD,):
                a["obs"] = "; ".join(x for x in (a.get("obs"), ev) if x)
            if a.get("st") in (OK, TOL, NAO) and controle_cheias(regra["id"], a["d"]):
                resto = [x for x in (a.get("obs") or "").split("; ") if x and x != "verificar se a redução foi justificada"]
                a["obs"] = "; ".join([f"avaliação sem o controle de cheias: {a['st']}"] + resto)
                a["st"] = CC
            serie.append({k: _r(v) for k, v in a.items() if v is not None or k in ("d", "st")})
        # último registro avaliado (ignora dias sem dado no fim da série)
        validos = [s for s in serie if s["st"] not in (SD,)]
        if regra["tipo"] in ("informe_fds", "maxprev_fds", "aviso_fds"):  # só o dia de apuração (quinta ou domingo) conta
            validos = [s for s in validos if not (s["st"] == NA and s.get("obs") is None)] or validos
        ult = validos[-1] if validos else serie[-1]
        mensal = defaultdict(lambda: defaultdict(int))
        for s in serie:
            if s["st"] in (OK, TOL, NAO):
                mensal[s["d"][:7]][s["st"]] += 1
                mensal[s["d"][:7]]["n"] += 1
        meta = {k: v for k, v in regra.items() if k in ("id", "resolucao", "artigos", "sistema", "ponto", "grupo", "descricao", "freq", "niveis", "tol", "tol_pp", "fonte", "tipo", "alerta", "complementar", "informativa", "rotulo", "vigencia_inicio", "vigencia_fim")}
        meta["unid"] = unidade(regra)
        meta["param"] = parametro(regra)
        meta["texto_norma"] = trechos(regra["resolucao"], regra.get("artigos", ""))
        serie_toda, serie = serie, serie[-DIAS_SERIE:]
        # Dias anteriores à vigência saem da série (o painel os recompõe como "Não se aplica"): reduz o JSON.
        n_pre = 0
        while n_pre < len(serie) and serie[n_pre]["st"] == NA and str(serie[n_pre].get("obs", "")).startswith("antes d"):
            n_pre += 1
        pre = {"ate": serie[n_pre]["d"] if n_pre < len(serie) else None, "obs": serie[0].get("obs")} if n_pre else None
        if regra.get("complementar"):
            meta["cobertura_atos"] = atos.cobertura(regra["id"], serie_toda, PP, NA)
            meta["proximo_ato"] = atos.proximo(regra["id"], regra["proximo_ato"], fim)
        saida["regras"].append({**meta, "ultimo": ult, "mensal": {k: dict(v) for k, v in sorted(mensal.items())},
                                **({"pre_vigencia": pre} if pre else {}), "serie": serie[n_pre:]})
    saida["faixas"] = []
    for rid in FAIXAS:
        nome, idx, orig, ref = faixas.de(rid, fim)
        per, _ = faixas.chave_periodo(rid, fim)
        pbi = dados.faixas_pbi.get(f"{rid}|{per}") or {}
        saida["faixas"].append({"rid": rid, "periodo": per, "faixa": nome, "idx": idx, "origem": orig, "vu_ref": ref,
                                "limites": pbi.get("limites") if isinstance(pbi, dict) else None,
                                "url": pbi.get("url") if isinstance(pbi, dict) else None})
    saida["candidatos_cheias"] = {"criterio": TRIAGEM_CHEIAS, "dias": candidatos_cheias(dados.ons, inicio, fim)}
    saida["divergencias_faixa"] = [{"chave": f"{k[0]}|{k[1]}", **v} for k, v in faixas.divergencias.items()]
    return saida


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    hoje = dt.date.today()
    ap.add_argument("--inicio", default="2017-10-01")  # início do histórico de faixas dos boletins (Cantareira)
    ap.add_argument("--fim", default=hoje.isoformat())
    ap.add_argument("--meses-horarios", type=int, default=0)  # 0 = dado horário desde --inicio
    ap.add_argument("--saida", default=str(SAIDA))
    a = ap.parse_args()
    res = executar(dt.date.fromisoformat(a.inicio), dt.date.fromisoformat(a.fim), a.meses_horarios)
    Path(a.saida).parent.mkdir(parents=True, exist_ok=True)
    Path(a.saida).write_text(json.dumps(serie_compacta.compactar(res), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    cont = defaultdict(int)
    for r in res["regras"]:
        cont[r["ultimo"]["st"]] += 1
    print(f"[ok] {len(res['regras'])} regras -> {a.saida}  {dict(cont)}")
    for e in res["erros_coleta"]:
        print(f"[aviso] {e}")


if __name__ == "__main__":
    main()
