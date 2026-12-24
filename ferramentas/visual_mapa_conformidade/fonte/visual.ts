"use strict";
// Mapa de conformidade (Indicadores SOE/CORSH): matriz regra x período, como o mapa multitemporal do painel web
// (web/painel.html, renderHeat). Cada célula soma as avaliações dos dias da coluna: cor pelo resultado
// (com Não atende, com Tolerância, 100% conforme) e número de dias em Não atende (ou, sem violação, em Tolerância).
// Sem avaliação, a célula mostra o motivo (Controle de Cheias, Parâmetro pendente, Em curso, Sem dado, Não se aplica).
// A escala da coluna segue o período: mensal acima de 45 dias, semana operativa (sábado a sexta) de 11 a 45 dias,
// diária até 10 dias.
// Fonte deste arquivo: Power BI - Indicadores SOE\visual_mapa_conformidade\fonte\visual.ts (copiado pelo gera_visual.py).

import powerbi from "powerbi-visuals-api";
import "./../style/visual.less";

import VisualConstructorOptions = powerbi.extensibility.visual.VisualConstructorOptions;
import VisualUpdateOptions = powerbi.extensibility.visual.VisualUpdateOptions;
import IVisual = powerbi.extensibility.visual.IVisual;
import IVisualHost = powerbi.extensibility.visual.IVisualHost;
import DataViewMetadataColumn = powerbi.DataViewMetadataColumn;
import VisualTooltipDataItem = powerbi.extensibility.VisualTooltipDataItem;

// Classes da célula, na ordem da legenda do painel web
interface Classe { id: string; nome: string; fundo: string; tinta: string; borda: string; }
const CLASSES: Classe[] = [
    { id: "ok", nome: "100% conforme", fundo: "#C0E1C9", tinta: "#142027", borda: "" },
    { id: "tol", nome: "Com Tolerância (nº de dias)", fundo: "#CFA352", tinta: "#142027", borda: "" },
    { id: "nao", nome: "Com Não atende (nº de dias)", fundo: "#CF4E4E", tinta: "#1D0505", borda: "" },
    { id: "na", nome: "Não se aplica", fundo: "#ECEFF1", tinta: "#142027", borda: "" },
    { id: "pp", nome: "Parâmetro pendente", fundo: "repeating-linear-gradient(135deg, #FBEFD2 0 4px, #E0C389 4px 6px)", tinta: "#142027", borda: "" },
    { id: "cc", nome: "Controle de Cheias", fundo: "#DDE9F7", tinta: "#142027", borda: "inset 0 0 0 1px #1F5FA8" },
    { id: "ec", nome: "Em curso", fundo: "#FFFFFF", tinta: "#142027", borda: "inset 0 0 0 1px #6F7D85" },
    { id: "sd", nome: "Sem dado", fundo: "transparent", tinta: "#142027", borda: "" },
];
const CLASSE: { [id: string]: Classe } = {};
CLASSES.forEach(c => { CLASSE[c.id] = c; });

// ordem_status do modelo: 1 Não atende, 2 Tolerância, 3 Atende, 4 Controle de Cheias, 5 Em curso,
// 6 Parâmetro pendente, 7 Sem dado, 8 Não se aplica, 9 Outro
const NOME_ORDEM = ["", "Não atende", "Tolerância", "Atende", "Controle de Cheias", "Em curso", "Parâmetro pendente", "Sem dado", "Não se aplica", "Outro"];

const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
const DIA = 86400000;

interface Conta { aval: number; nao: number; tol: number; ordens: Set<number>; dias: number; }
interface Coluna { chave: number; rotulo: string; titulo: string; a: number; b: number; }
interface Linha { grupo: string; regra: string; dias: Map<number, Conta>; }
interface Dados { temGrupo: boolean; linhas: Linha[]; ini: number; fim: number; temContagem: boolean; }

function semAcento(s: string): string {
    return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

// Dia (UTC, meia-noite) de um valor de data; aceita também mês (aaaamm, jan/2026) para o campo antigo "Mês".
function lerDia(v: powerbi.PrimitiveValue): number | null {
    if (v instanceof Date) { return Date.UTC(v.getFullYear(), v.getMonth(), v.getDate()); }
    if (typeof v === "string") {
        let r = /^(\d{4})-(\d{2})-(\d{2})/.exec(v);
        if (r) { return Date.UTC(+r[1], +r[2] - 1, +r[3]); }
        const s = semAcento(v.trim());
        r = /^([a-z]{3})[a-z]*\.?[\s/\-de]*(\d{2,4})$/.exec(s);
        if (r) { const m = MESES.indexOf(r[1]) + 1; let a = +r[2]; if (a < 100) { a += 2000; } if (m) { return Date.UTC(a, m - 1, 1); } }
        r = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(s);
        if (r) { return Date.UTC(+r[3], +r[2] - 1, +r[1]); }
    }
    if (typeof v === "number" && v >= 190001 && v <= 299912) { return Date.UTC(Math.floor(v / 100), (v % 100) - 1, 1); }
    return null;
}

const dd = (t: number) => { const d = new Date(t); return `${String(d.getUTCDate()).padStart(2, "0")}/${String(d.getUTCMonth() + 1).padStart(2, "0")}`; };
const ddaa = (t: number) => `${dd(t)}/${new Date(t).getUTCFullYear()}`;
const num = (v: powerbi.PrimitiveValue) => (v === null || v === undefined || v === "" || isNaN(Number(v))) ? 0 : Number(v);

// Papel da coluna: pelo papel do Power BI ou, no teste fora dele, pelo nome exibido.
const PAPEIS = ["sistema", "regra", "data", "mes", "status", "aval", "nao", "tol", "dicas"];
const NOMES: { [papel: string]: string[] } = {
    sistema: ["sistema"],
    regra: ["regra", "rotulo", "regra_id"],
    data: ["data", "dia"],
    mes: ["mes", "mês", "inicio do mes"],
    status: ["pior status (ordem)", "ordem_status"],
    aval: ["avaliacoes", "avaliações"],
    nao: ["dias nao atende"],
    tol: ["dias tolerancia"],
};

function papelDe(c: DataViewMetadataColumn): string {
    if (c.roles) { for (const p of PAPEIS) { if (c.roles[p]) { return p; } } }
    const n = semAcento(c.displayName || "");
    for (const p of Object.keys(NOMES)) { if (NOMES[p].map(semAcento).indexOf(n) >= 0) { return p; } }
    return "dicas";
}

function lerDados(dv: powerbi.DataView | undefined): Dados | string {
    const t = dv && dv.table;
    if (!t || !t.columns || !t.rows) { return "Arraste para o visual os campos Regra, Data, Pior status (ordem), Avaliações, Dias Não atende e Dias Tolerância."; }
    const idx: { [p: string]: number } = {};
    t.columns.forEach((c, i) => { const p = papelDe(c); if (p !== "dicas" && idx[p] === undefined) { idx[p] = i; } });
    if (idx.data === undefined && idx.mes !== undefined) { idx.data = idx.mes; }
    const faltam = ["regra", "data", "status"].filter(p => idx[p] === undefined)
        .map(p => ({ regra: "Regra", data: "Data", status: "Pior status (ordem)" } as { [k: string]: string })[p]);
    if (faltam.length) { return "Faltam os campos: " + faltam.join(", ") + "."; }
    const temGrupo = idx.sistema !== undefined;
    const temContagem = idx.aval !== undefined;
    const linhas = new Map<string, Linha>();
    let ini = Infinity, fim = -Infinity;
    for (const r of t.rows) {
        const d = lerDia(r[idx.data]);
        if (d === null) { continue; }
        const grupo = temGrupo ? String(r[idx.sistema] ?? "(sem sistema)") : "";
        const regra = String(r[idx.regra] ?? "(sem regra)");
        const k = grupo + "\u0001" + regra;
        let l = linhas.get(k);
        if (!l) { l = { grupo, regra, dias: new Map() }; linhas.set(k, l); }
        const o = Math.min(Math.max(Math.round(num(r[idx.status])), 0), 9);
        if (!o) { continue; }
        ini = Math.min(ini, d); fim = Math.max(fim, d);
        let c = l.dias.get(d);
        if (!c) { c = { aval: 0, nao: 0, tol: 0, ordens: new Set(), dias: 0 }; l.dias.set(d, c); }
        c.ordens.add(o); c.dias += 1;
        if (temContagem) {
            c.aval += num(r[idx.aval]); c.nao += idx.nao !== undefined ? num(r[idx.nao]) : 0; c.tol += idx.tol !== undefined ? num(r[idx.tol]) : 0;
        } else if (o <= 3) { // sem as medidas de contagem: o pior status do dia vale como uma avaliação
            c.aval += 1; if (o === 1) { c.nao += 1; } else if (o === 2) { c.tol += 1; }
        }
    }
    const comparar = (a: string, b: string) => a.localeCompare(b, "pt-BR", { numeric: true, sensitivity: "base" });
    const ls = Array.from(linhas.values()).sort((a, b) => comparar(a.grupo, b.grupo) || comparar(a.regra, b.regra));
    if (!isFinite(ini)) { ini = fim = Date.UTC(2000, 0, 1); }
    return { temGrupo, linhas: ls, ini, fim, temContagem };
}

// Colunas como no painel web (colunasHeat): mensal acima de 45 dias, semanal (sábado a sexta) de 11 a 45, diária até 10
function colunas(ini: number, fim: number): Coluna[] {
    const dias = Math.round((fim - ini) / DIA) + 1, out: Coluna[] = [];
    if (dias > 45) {
        const d0 = new Date(ini);
        let a = d0.getUTCFullYear(), m = d0.getUTCMonth();
        for (;;) {
            const c0 = Date.UTC(a, m, 1);
            if (c0 > fim) { break; }
            const c1 = Date.UTC(a, m + 1, 0);
            out.push({ chave: c0, rotulo: `${MESES[m]}/${String(a).slice(2)}`, titulo: `${MESES[m]}/${a}`, a: Math.max(c0, ini), b: Math.min(c1, fim) });
            m += 1; if (m > 11) { m = 0; a += 1; }
        }
    } else if (dias > 10) {
        let d = ini - ((new Date(ini).getUTCDay() + 1) % 7) * DIA; // sábado anterior (semana operativa)
        for (; d <= fim; d += 7 * DIA) {
            const a = Math.max(d, ini), b = Math.min(d + 6 * DIA, fim);
            out.push({ chave: d, rotulo: "sem. " + dd(a), titulo: `semana de ${ddaa(a)} a ${ddaa(b)}`, a, b });
        }
    } else {
        for (let d = ini; d <= fim; d += DIA) { out.push({ chave: d, rotulo: dd(d), titulo: ddaa(d), a: d, b: d }); }
    }
    return out;
}

interface Celula { classe: string; texto: string; aval: number; nao: number; tol: number; motivos: Map<number, number>; }
interface Soma { aval: number; nao: number; tol: number; motivos: Map<number, number>; }

// Soma dos dias de cada coluna, por regra (uma passada pelos dias da regra; colunas em ordem, busca binária)
function somasDaLinha(l: Linha, cols: Coluna[]): Map<number, Soma> {
    const out = new Map<number, Soma>();
    l.dias.forEach((c, d) => {
        let lo = 0, hi = cols.length - 1, j = -1;
        while (lo <= hi) { const m = (lo + hi) >> 1; if (cols[m].a <= d) { j = m; lo = m + 1; } else { hi = m - 1; } }
        if (j < 0 || d > cols[j].b) { return; }
        const k = cols[j].chave;
        let s = out.get(k);
        if (!s) { s = { aval: 0, nao: 0, tol: 0, motivos: new Map() }; out.set(k, s); }
        s.aval += c.aval; s.nao += c.nao; s.tol += c.tol;
        c.ordens.forEach(o => { if (o > 3) { s!.motivos.set(o, (s!.motivos.get(o) || 0) + 1); } });
    });
    return out;
}

// Célula de um conjunto de regras (uma regra ou o sistema inteiro) numa coluna
function somar(somas: Map<number, Soma>[], col: Coluna): Celula | null {
    let aval = 0, nao = 0, tol = 0, achou = false;
    const motivos = new Map<number, number>();
    for (const sl of somas) {
        const s = sl.get(col.chave);
        if (!s) { continue; }
        achou = true; aval += s.aval; nao += s.nao; tol += s.tol;
        s.motivos.forEach((n, o) => motivos.set(o, (motivos.get(o) || 0) + n));
    }
    if (!achou) { return null; }
    if (aval > 0) {
        const classe = nao ? "nao" : tol ? "tol" : "ok";
        return { classe, texto: nao ? String(nao) : tol ? String(tol) : "", aval, nao, tol, motivos };
    }
    // sem avaliação: o motivo, na prioridade do painel web
    const k = (o: number) => motivos.get(o) || 0;
    const id = k(4) ? "cc" : k(6) ? "pp" : (k(7) && !k(8) && !k(5)) ? "sd" : k(5) ? "ec" : k(8) ? "na" : k(7) ? "sd" : "na";
    return { classe: id, texto: "", aval, nao, tol, motivos };
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, texto?: string): HTMLElementTagNameMap[K] {
    const e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (texto !== undefined) { e.textContent = texto; }
    return e;
}

export class Visual implements IVisual {
    private host: IVisualHost | undefined;
    private alvo: HTMLElement;
    private raiz: HTMLDivElement;
    private legenda: HTMLDivElement;
    private rolagem: HTMLDivElement;
    private dica: HTMLDivElement;
    private dados: Dados | null = null;
    private cols: Coluna[] = [];
    private somas = new Map<Linha, Map<number, Soma>>();
    private fechados = new Set<string>();
    private destaque = new Set<string>();
    private assinatura = "";
    private largura = 0;
    private medidor: CanvasRenderingContext2D | null = null;

    constructor(options: VisualConstructorOptions) {
        this.host = options && options.host;
        this.alvo = options.element;
        this.raiz = el("div", "mc");
        this.legenda = el("div", "mc-legenda");
        this.rolagem = el("div", "mc-rolagem");
        this.dica = el("div", "mc-dica");
        this.raiz.append(this.legenda, this.rolagem, this.dica);
        this.alvo.appendChild(this.raiz);
        this.rolagem.addEventListener("mousemove", e => this.moverDica(e));
        this.rolagem.addEventListener("mouseleave", () => this.esconderDica());
        this.rolagem.addEventListener("scroll", () => this.esconderDica());
    }

    public update(options: VisualUpdateOptions) {
        const ev = this.host && this.host.eventService;
        if (ev) { ev.renderingStarted(options); }
        try {
            const dv = options.dataViews && options.dataViews[0];
            // "Todo o histórico" passa de 30 mil linhas (regra x dia): busca os blocos seguintes antes de desenhar
            if (dv && dv.metadata && dv.metadata.segment && this.host && this.host.fetchMoreData(true)) {
                const n = dv.table && dv.table.rows ? dv.table.rows.length : 0;
                this.mensagem(`Carregando os dados do mapa… ${n.toLocaleString("pt-BR")} linhas`);
                if (ev) { ev.renderingFinished(options); }
                return;
            }
            const larg = (options.viewport && options.viewport.width) || this.alvo.clientWidth || 800;
            const t = dv && dv.table;
            const ass = t ? `${t.rows ? t.rows.length : 0}|${t.columns.map(c => c.displayName).join(",")}|${JSON.stringify(t.rows ? t.rows.slice(0, 3) : [])}|${JSON.stringify(t.rows ? t.rows.slice(-3) : [])}` : "";
            if (ass !== this.assinatura || !this.dados) {
                const d = lerDados(dv);
                this.assinatura = ass;
                if (typeof d === "string") { this.dados = null; this.mensagem(d); if (ev) { ev.renderingFinished(options); } return; }
                this.dados = d;
                this.cols = colunas(d.ini, d.fim);
                this.somas = new Map(d.linhas.map(l => [l, somasDaLinha(l, this.cols)] as [Linha, Map<number, Soma>]));
                this.largura = larg;
                this.desenhar();
            } else if (Math.abs(larg - this.largura) > 2) {
                this.largura = larg;
                this.desenhar();
            }
            if (ev) { ev.renderingFinished(options); }
        } catch (e) {
            this.mensagem("Não foi possível ler os dados do mapa: " + (e instanceof Error ? e.message : String(e)));
            if (ev) { ev.renderingFailed(options, String(e)); }
        }
    }

    private mensagem(texto: string) {
        this.legenda.replaceChildren();
        this.rolagem.replaceChildren(el("div", "mc-aviso", texto));
    }

    private larguraRotulos(d: Dados): number {
        if (!this.medidor) { this.medidor = document.createElement("canvas").getContext("2d"); }
        const m = this.medidor;
        if (!m) { return 340; }
        m.font = "12px 'Segoe UI', Arial, sans-serif";
        let maior = 0;
        for (const l of d.linhas) { maior = Math.max(maior, m.measureText(l.regra).width); }
        return Math.ceil(maior);
    }

    private desenhar() {
        const d = this.dados;
        if (!d) { return; }
        const topo = this.rolagem.scrollTop, esq = this.rolagem.scrollLeft;
        const cols = this.cols;
        const larg = this.largura || 800;
        // coluna das regras na largura do rótulo mais longo (sem reticências), até metade do visual
        const colRegra = Math.max(140, Math.min(Math.round(larg * 0.5), this.larguraRotulos(d) + 30));
        const minimo = cols.length && cols[0].rotulo.startsWith("sem.") ? 58 : 30;
        const celula = Math.max(minimo, Math.min(120, Math.floor((larg - colRegra - 18) / Math.max(1, cols.length))));

        const tab = el("table", "mc-tabela");
        const cg = el("colgroup");
        const c0 = el("col"); c0.style.width = colRegra + "px"; cg.appendChild(c0);
        cols.forEach(() => { const c = el("col"); c.style.width = celula + "px"; cg.appendChild(c); });
        tab.appendChild(cg);
        tab.style.width = (colRegra + celula * cols.length) + "px";

        const th = el("thead"); const tr0 = el("tr");
        tr0.appendChild(el("th", "mc-canto", d.temGrupo ? "Sistema / regra" : "Regra"));
        cols.forEach(c => {
            // célula estreita: rótulo em duas linhas ("fev" / "26", "sem." / "07/12"), sem cortar o texto
            const partes = c.rotulo.includes("/") && !c.rotulo.startsWith("sem.") ? c.rotulo.split("/") : c.rotulo.split(" ");
            const duas = celula < 44 && partes.length === 2;
            const h = el("th", "mc-mes" + (duas ? " mc-mes-2l" : ""));
            if (duas) { h.append(el("span", undefined, partes[0]), el("br"), el("span", undefined, partes[1])); } else { h.textContent = c.rotulo; }
            h.title = c.titulo; tr0.appendChild(h);
        });
        th.appendChild(tr0); tab.appendChild(th);

        const tb = el("tbody");
        const grupos = new Map<string, Linha[]>();
        d.linhas.forEach(l => { const g = grupos.get(l.grupo); if (g) { g.push(l); } else { grupos.set(l.grupo, [l]); } });
        grupos.forEach((ls, g) => {
            if (d.temGrupo) {
                const fechado = this.fechados.has(g);
                const tg = el("tr", "mc-grupo");
                const tdg = el("th", "mc-grupo-nome");
                const bt = el("button", "mc-abre", (fechado ? "▸ " : "▾ ") + g);
                bt.title = (fechado ? "Mostrar" : "Recolher") + " as regras de " + g;
                bt.setAttribute("aria-expanded", String(!fechado));
                bt.addEventListener("click", () => { if (this.fechados.has(g)) { this.fechados.delete(g); } else { this.fechados.add(g); } this.desenhar(); });
                tdg.append(bt, el("span", "mc-conta", ` ${ls.length} ${ls.length === 1 ? "regra" : "regras"}`));
                tg.appendChild(tdg);
                const sg = ls.map(l => this.somas.get(l) as Map<number, Soma>);
                cols.forEach(c => tg.appendChild(this.celula(somar(sg, c), true, g, "", c)));
                tb.appendChild(tg);
                if (fechado) { return; }
            }
            for (const l of ls) {
                const tr = el("tr", "mc-linha");
                const tr0c = el("th", "mc-regra", l.regra); tr0c.title = l.regra;
                tr.appendChild(tr0c);
                const sl = [this.somas.get(l) as Map<number, Soma>];
                cols.forEach(c => tr.appendChild(this.celula(somar(sl, c), false, l.grupo, l.regra, c)));
                tb.appendChild(tr);
            }
        });
        tab.appendChild(tb);
        this.desenharLegenda(d);
        this.rolagem.replaceChildren(tab);
        this.rolagem.scrollTop = topo; this.rolagem.scrollLeft = esq;
        this.aplicarDestaque();
    }

    private celula(c: Celula | null, resumo: boolean, grupo: string, regra: string, col: Coluna): HTMLTableCellElement {
        const td = el("td", resumo ? "mc-resumo" : "mc-cel");
        if (!c) { return td; }
        const cl = CLASSE[c.classe];
        const b = el("div", "mc-bloco" + (resumo ? " mc-bloco-resumo" : "") + (c.classe === "sd" ? " mc-sd" : ""), c.texto);
        b.style.background = cl.fundo; b.style.color = cl.tinta;
        if (cl.borda) { b.style.boxShadow = cl.borda; }
        b.dataset.c = c.classe;
        td.appendChild(b);
        td.dataset.g = grupo; td.dataset.r = regra; td.dataset.k = String(col.chave);
        return td;
    }

    private desenharLegenda(d: Dados) {
        // contagem de células por classe (regras, sem as linhas de sistema)
        const conta = new Map<string, number>();
        for (const l of d.linhas) { const sl = [this.somas.get(l) as Map<number, Soma>]; for (const c of this.cols) { const x = somar(sl, c); if (x) { conta.set(x.classe, (conta.get(x.classe) || 0) + 1); } } }
        const itens: HTMLElement[] = [];
        for (const cl of CLASSES) {
            const n = conta.get(cl.id) || 0;
            const it = el("button", "mc-item" + (n ? "" : " mc-item-zero"));
            it.dataset.c = cl.id;
            it.title = `${cl.nome}: ${n} ${n === 1 ? "célula" : "células"}. Clique para destacar; Ctrl ou Shift soma.`;
            it.setAttribute("aria-pressed", String(this.destaque.has(cl.id)));
            const amostra = el("div", "mc-bloco" + (cl.id === "sd" ? " mc-sd" : ""));
            amostra.style.background = cl.fundo; if (cl.borda) { amostra.style.boxShadow = cl.borda; }
            it.append(amostra, el("span", "mc-item-nome", cl.nome), el("span", "mc-item-n", String(n)));
            it.addEventListener("click", ev => {
                const id = cl.id;
                if (ev.ctrlKey || ev.shiftKey || ev.metaKey) { if (this.destaque.has(id)) { this.destaque.delete(id); } else { this.destaque.add(id); } }
                else if (this.destaque.size === 1 && this.destaque.has(id)) { this.destaque.clear(); }
                else { this.destaque.clear(); this.destaque.add(id); }
                this.desenharLegenda(d); this.aplicarDestaque();
            });
            itens.push(it);
        }
        if (this.destaque.size) {
            const limpa = el("button", "mc-limpa", "Mostrar todos");
            limpa.addEventListener("click", () => { this.destaque.clear(); this.desenharLegenda(d); this.aplicarDestaque(); });
            itens.push(limpa);
        }
        const escala = this.cols.length && this.cols[0].rotulo.startsWith("sem.") ? "semanal (semana operativa)" :
            this.cols.length && this.cols[0].a === this.cols[0].b ? "diária" : "mensal";
        itens.push(el("span", "mc-escala", `Escala ${escala} · número na célula = dias em Não atende (ou, sem violação, em Tolerância)`));
        this.legenda.replaceChildren(...itens);
    }

    private aplicarDestaque() {
        const ativo = this.destaque.size > 0;
        this.rolagem.querySelectorAll<HTMLElement>(".mc-bloco").forEach(b => {
            b.classList.toggle("mc-apagado", ativo && !this.destaque.has(b.dataset.c || ""));
        });
    }

    private itensDica(alvo: HTMLElement): VisualTooltipDataItem[] | null {
        const d = this.dados;
        if (!d || !alvo.dataset.k) { return null; }
        const col = this.cols.find(c => String(c.chave) === alvo.dataset.k);
        if (!col) { return null; }
        const ls = alvo.dataset.r ? d.linhas.filter(l => l.grupo === alvo.dataset.g && l.regra === alvo.dataset.r)
            : d.linhas.filter(l => l.grupo === alvo.dataset.g);
        const c = somar(ls.map(l => this.somas.get(l) as Map<number, Soma>), col);
        if (!c) { return null; }
        const itens: VisualTooltipDataItem[] = [];
        if (d.temGrupo) { itens.push({ displayName: "Sistema", value: alvo.dataset.g || "" }); }
        if (alvo.dataset.r) { itens.push({ displayName: "Regra", value: alvo.dataset.r }); }
        itens.push({ displayName: "Período", value: col.titulo });
        if (c.aval > 0) {
            const q = (c.aval - c.nao) / c.aval * 100;
            itens.push({ displayName: "Conformidade", value: q.toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "%", color: CLASSE[c.classe].fundo },
                { displayName: "Avaliações", value: c.aval.toLocaleString("pt-BR") },
                { displayName: "Não atende", value: c.nao.toLocaleString("pt-BR") },
                { displayName: "Tolerância", value: c.tol.toLocaleString("pt-BR") });
        } else {
            itens.push({ displayName: "Sem avaliação", value: CLASSE[c.classe].nome });
        }
        const outros = Array.from(c.motivos.entries()).sort((a, b) => a[0] - b[0]).map(([o, n]) => `${NOME_ORDEM[o]} ${n} dia${n > 1 ? "s" : ""}`);
        if (outros.length) { itens.push({ displayName: "Dias sem avaliação", value: outros.join(", ") }); }
        return itens;
    }

    private moverDica(e: MouseEvent) {
        const alvo = (e.target as HTMLElement).closest("td") as HTMLElement | null;
        const itens = alvo ? this.itensDica(alvo) : null;
        if (!itens) { this.esconderDica(); return; }
        const caixa = this.alvo.getBoundingClientRect();
        const x = e.clientX - caixa.left, y = e.clientY - caixa.top;
        const ts = this.host && this.host.tooltipService;
        if (ts && ts.enabled()) {
            ts.show({ coordinates: [x, y], isTouchEvent: false, dataItems: itens, identities: [] });
            return;
        }
        // fora do Power BI (teste): dica própria
        this.dica.replaceChildren(...itens.map(i => {
            const lin = el("div", "mc-dica-linha");
            lin.append(el("span", "mc-dica-nome", i.displayName), el("span", "mc-dica-valor", String(i.value)));
            return lin;
        }));
        this.dica.style.display = "block";
        const w = this.dica.offsetWidth, h = this.dica.offsetHeight;
        this.dica.style.left = Math.max(4, Math.min(x + 14, caixa.width - w - 4)) + "px";
        this.dica.style.top = Math.max(4, Math.min(y + 14, caixa.height - h - 4)) + "px";
    }

    private esconderDica() {
        const ts = this.host && this.host.tooltipService;
        if (ts && ts.enabled()) { ts.hide({ immediately: true, isTouchEvent: false }); }
        this.dica.style.display = "none";
    }
}
