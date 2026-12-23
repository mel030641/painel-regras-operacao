"use strict";
// Mapa de conformidade (Indicadores SOE/CORSH): matriz de calor regra x mês, com a cor do pior status do mês.
// Fonte deste arquivo: Power BI - Indicadores SOE\visual_mapa_conformidade\fonte\visual.ts (copiado pelo gera_visual.py).

import powerbi from "powerbi-visuals-api";
import "./../style/visual.less";

import VisualConstructorOptions = powerbi.extensibility.visual.VisualConstructorOptions;
import VisualUpdateOptions = powerbi.extensibility.visual.VisualUpdateOptions;
import IVisual = powerbi.extensibility.visual.IVisual;
import IVisualHost = powerbi.extensibility.visual.IVisualHost;
import DataViewMetadataColumn = powerbi.DataViewMetadataColumn;
import VisualTooltipDataItem = powerbi.extensibility.VisualTooltipDataItem;

interface Estado { ordem: number; nome: string; cor: string; texto: string; sigla: string; vazio: boolean; }

// Cores e siglas da tabela Status do modelo (Status.tmdl); 8 e 9 ficam sem cor.
const ESTADOS: Estado[] = [
    { ordem: 1, nome: "Não atende", cor: "#C62F2F", texto: "#FFFFFF", sigla: "✗", vazio: false },
    { ordem: 2, nome: "Tolerância", cor: "#B97800", texto: "#FFFFFF", sigla: "!", vazio: false },
    { ordem: 3, nome: "Atende", cor: "#0C8A2E", texto: "#FFFFFF", sigla: "✓", vazio: false },
    { ordem: 4, nome: "Controle de Cheias", cor: "#1F5FA8", texto: "#FFFFFF", sigla: "CC", vazio: false },
    { ordem: 5, nome: "Em curso", cor: "#5B6B73", texto: "#FFFFFF", sigla: "…", vazio: false },
    { ordem: 6, nome: "Parâmetro pendente", cor: "#8A969D", texto: "#FFFFFF", sigla: "PP", vazio: false },
    { ordem: 7, nome: "Sem dado", cor: "#8A969D", texto: "#FFFFFF", sigla: "SD", vazio: false },
    { ordem: 8, nome: "Não se aplica", cor: "transparent", texto: "#5B6B73", sigla: "", vazio: true },
    { ordem: 9, nome: "Outro", cor: "transparent", texto: "#5B6B73", sigla: "?", vazio: true },
];

const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
const MESES_EN: { [k: string]: number } = { feb: 2, apr: 4, may: 5, aug: 8, sep: 9, oct: 10, dec: 12 };

interface Dica { nome: string; valor: string; }
interface Celula { ordem: number; dicas: Dica[]; }
interface Mes { chave: number; rotulo: string; }
interface Linha { grupo: string; regra: string; celulas: Map<number, Celula>; }
interface Dados { temGrupo: boolean; meses: Mes[]; linhas: Linha[]; nomeStatus: string; }

function estadoDe(o: number): Estado {
    return ESTADOS[Math.min(Math.max(Math.round(o), 1), 9) - 1];
}

function semAcento(s: string): string {
    return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function comoData(v: powerbi.PrimitiveValue): Date | null {
    if (v instanceof Date) { return v; }
    if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v)) { const d = new Date(v); return isNaN(d.getTime()) ? null : d; }
    return null;
}

// Chave aaaamm e rótulo "mmm/aaaa" de um valor de mês (data, número aaaamm ou texto como jan/2026, 2026-01, 01/2026).
function lerMes(v: powerbi.PrimitiveValue): Mes | null {
    const d = comoData(v);
    if (d) {
        const a = d.getFullYear(), m = d.getMonth() + 1;
        return { chave: a * 100 + m, rotulo: `${MESES[m - 1]}/${a}` };
    }
    if (typeof v === "number" && v >= 190001 && v <= 299912 && v % 100 >= 1 && v % 100 <= 12) {
        return { chave: v, rotulo: `${MESES[(v % 100) - 1]}/${Math.floor(v / 100)}` };
    }
    if (v === null || v === undefined) { return null; }
    const s = semAcento(String(v).trim());
    let r = /^(\d{4})[-/.](\d{1,2})/.exec(s);
    if (r) { return mesDe(+r[1], +r[2], String(v)); }
    r = /^(\d{1,2})[-/.](\d{4})$/.exec(s);
    if (r) { return mesDe(+r[2], +r[1], String(v)); }
    r = /^([a-z]{3})[a-z]*\.?[\s/\-de]*(\d{2,4})$/.exec(s);
    if (r) {
        let m = MESES.indexOf(r[1]) + 1;
        if (!m) { m = MESES_EN[r[1]] || 0; }
        let a = +r[2];
        if (a < 100) { a += 2000; }
        if (m) { return mesDe(a, m, String(v)); }
    }
    return null;
}

function mesDe(a: number, m: number, original: string): Mes | null {
    if (m < 1 || m > 12) { return null; }
    return { chave: a * 100 + m, rotulo: original || `${MESES[m - 1]}/${a}` };
}

function formata(v: powerbi.PrimitiveValue, col: DataViewMetadataColumn): string {
    if (v === null || v === undefined || v === "") { return "–"; }
    const d = comoData(v);
    if (d) { return d.toLocaleDateString("pt-BR"); }
    if (typeof v === "number") {
        const f = col.format || "";
        if (f.indexOf("%") >= 0) { return (v * 100).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "%"; }
        return v.toLocaleString("pt-BR", { maximumFractionDigits: 2 });
    }
    if (typeof v === "boolean") { return v ? "Sim" : "Não"; }
    return String(v);
}

// Papel da coluna: pelo papel do Power BI ou, no teste fora dele, pelo nome exibido.
const NOMES: { [papel: string]: string[] } = {
    sistema: ["sistema"],
    regra: ["regra", "rotulo", "regra_id"],
    mes: ["mes", "mês", "inicio do mes", "ano-mes"],
    status: ["pior status (ordem)", "ordem_status", "status"],
};

function papelDe(c: DataViewMetadataColumn): string {
    if (c.roles) {
        for (const p of ["sistema", "regra", "mes", "status", "dicas"]) { if (c.roles[p]) { return p; } }
    }
    const n = semAcento(c.displayName || "");
    for (const p of Object.keys(NOMES)) { if (NOMES[p].indexOf(n) >= 0) { return p; } }
    return "dicas";
}

function lerDados(dv: powerbi.DataView | undefined): Dados | string {
    const t = dv && dv.table;
    if (!t || !t.columns || !t.rows) { return "Arraste para o visual os campos Regra, Mês e Pior status (ordem)."; }
    const idx: { [p: string]: number } = {};
    const dicas: number[] = [];
    t.columns.forEach((c, i) => {
        const p = papelDe(c);
        if (p === "dicas") { dicas.push(i); } else if (idx[p] === undefined) { idx[p] = i; }
    });
    const faltam = ["regra", "mes", "status"].filter(p => idx[p] === undefined)
        .map(p => ({ regra: "Regra", mes: "Mês", status: "Pior status (ordem)" } as { [k: string]: string })[p]);
    if (faltam.length) { return "Faltam os campos: " + faltam.join(", ") + "."; }

    const temGrupo = idx.sistema !== undefined;
    const meses = new Map<number, Mes>();
    const naoLidos = new Map<string, number>(); // mês que não se lê como data fica na ordem em que chegou
    const linhas = new Map<string, Linha>();
    for (const r of t.rows) {
        const vm = r[idx.mes];
        let m = lerMes(vm);
        if (!m) {
            const s = vm === null || vm === undefined ? "(vazio)" : String(vm);
            if (!naoLidos.has(s)) { naoLidos.set(s, 900000000 + naoLidos.size); }
            m = { chave: naoLidos.get(s) as number, rotulo: s };
        }
        if (!meses.has(m.chave)) { meses.set(m.chave, m); }
        const grupo = temGrupo ? String(r[idx.sistema] ?? "(sem sistema)") : "";
        const regra = String(r[idx.regra] ?? "(sem regra)");
        const k = grupo + "\u0001" + regra;
        let l = linhas.get(k);
        if (!l) { l = { grupo, regra, celulas: new Map() }; linhas.set(k, l); }
        const vs = r[idx.status];
        if (vs === null || vs === undefined || vs === "" || isNaN(Number(vs))) { continue; }
        const o = Math.min(Math.max(Math.round(Number(vs)), 1), 9);
        const atual = l.celulas.get(m.chave);
        if (!atual || o < atual.ordem) {
            l.celulas.set(m.chave, { ordem: o, dicas: dicas.map(i => ({ nome: t.columns[i].displayName, valor: formata(r[i], t.columns[i]) })) });
        }
    }
    const comparar = (a: string, b: string) => a.localeCompare(b, "pt-BR", { numeric: true, sensitivity: "base" });
    const ls = Array.from(linhas.values()).sort((a, b) => comparar(a.grupo, b.grupo) || comparar(a.regra, b.regra));
    const ms = Array.from(meses.values()).sort((a, b) => a.chave - b.chave);
    return { temGrupo, meses: ms, linhas: ls, nomeStatus: t.columns[idx.status].displayName };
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
    private fechados = new Set<string>();
    private destaque = new Set<number>();
    private assinatura = "";
    private largura = 0;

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
            const larg = (options.viewport && options.viewport.width) || this.alvo.clientWidth || 800;
            const t = dv && dv.table;
            const ass = t ? `${t.rows ? t.rows.length : 0}|${t.columns.map(c => c.displayName).join(",")}|${JSON.stringify(t.rows ? t.rows.slice(0, 3) : [])}|${JSON.stringify(t.rows ? t.rows.slice(-3) : [])}` : "";
            if (ass !== this.assinatura || !this.dados) {
                const d = lerDados(dv);
                this.assinatura = ass;
                if (typeof d === "string") { this.dados = null; this.mensagem(d); if (ev) { ev.renderingFinished(options); } return; }
                this.dados = d;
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

    private desenhar() {
        const d = this.dados;
        if (!d) { return; }
        const topo = this.rolagem.scrollTop, esq = this.rolagem.scrollLeft;
        this.desenharLegenda(d);

        const larg = this.largura || 800;
        // coluna das regras na largura do rótulo mais longo (sem reticências), até metade do visual
        const colRegra = Math.max(140, Math.min(Math.round(larg * 0.5), this.larguraRotulos(d) + 30));
        const celula = Math.max(26, Math.min(64, Math.floor((larg - colRegra - 18) / Math.max(1, d.meses.length))));

        const tab = el("table", "mc-tabela");
        const cg = el("colgroup");
        const c0 = el("col"); c0.style.width = colRegra + "px"; cg.appendChild(c0);
        d.meses.forEach(() => { const c = el("col"); c.style.width = celula + "px"; cg.appendChild(c); });
        tab.appendChild(cg);
        tab.style.width = (colRegra + celula * d.meses.length) + "px";

        const th = el("thead"); const tr0 = el("tr");
        tr0.appendChild(el("th", "mc-canto", d.temGrupo ? "Sistema / regra" : "Regra"));
        d.meses.forEach(m => {
            // célula estreita: "fev/26" no lugar de "fev/2026"
            const curto = celula < 56 ? m.rotulo.replace(/^([^\d\s/]{3})[^/]*\/(\d{2})(\d{2})$/, "$1/$3") : m.rotulo;
            // célula muito estreita: mês em cima e ano embaixo ("fev" / "26"), sem cortar o texto
            const h = el("th", "mc-mes" + (celula < 40 ? " mc-mes-2l" : ""));
            if (celula < 40 && curto.includes("/")) {
                const [a, b] = curto.split("/");
                h.append(el("span", undefined, a), el("br"), el("span", undefined, b));
            } else { h.textContent = curto; }
            h.title = m.rotulo; tr0.appendChild(h);
        });
        th.appendChild(tr0); tab.appendChild(th);

        const tb = el("tbody");
        let grupoAtual: string | null = null;
        for (const l of d.linhas) {
            if (d.temGrupo && l.grupo !== grupoAtual) {
                grupoAtual = l.grupo;
                const n = d.linhas.filter(x => x.grupo === l.grupo).length;
                const fechado = this.fechados.has(l.grupo);
                const tg = el("tr", "mc-grupo");
                const tdg = el("th", "mc-grupo-nome");
                const bt = el("button", "mc-abre", (fechado ? "▸ " : "▾ ") + l.grupo);
                bt.title = (fechado ? "Mostrar" : "Recolher") + " as regras de " + l.grupo;
                bt.setAttribute("aria-expanded", String(!fechado));
                const g = l.grupo;
                bt.addEventListener("click", () => { if (this.fechados.has(g)) { this.fechados.delete(g); } else { this.fechados.add(g); } this.desenhar(); });
                tdg.append(bt, el("span", "mc-conta", ` ${n} ${n === 1 ? "regra" : "regras"}`));
                tg.appendChild(tdg);
                // resumo do sistema: pior status de cada mês entre as regras do grupo
                d.meses.forEach(m => {
                    let pior = 0;
                    d.linhas.forEach(x => { if (x.grupo === g) { const c = x.celulas.get(m.chave); if (c && (!pior || c.ordem < pior)) { pior = c.ordem; } } });
                    const td = el("td", "mc-resumo");
                    if (pior) { const e = estadoDe(pior); td.appendChild(this.marca(e, true)); td.dataset.g = g; td.dataset.m = String(m.chave); td.dataset.o = String(pior); }
                    tg.appendChild(td);
                });
                tb.appendChild(tg);
            }
            if (d.temGrupo && this.fechados.has(l.grupo)) { continue; }
            const tr = el("tr", "mc-linha");
            const tr0c = el("th", "mc-regra", l.regra); tr0c.title = l.regra;
            tr.appendChild(tr0c);
            d.meses.forEach(m => {
                const td = el("td", "mc-cel");
                const c = l.celulas.get(m.chave);
                if (c) {
                    td.appendChild(this.marca(estadoDe(c.ordem), false));
                    td.dataset.r = l.grupo + "\u0001" + l.regra; td.dataset.m = String(m.chave);
                }
                tr.appendChild(td);
            });
            tb.appendChild(tr);
        }
        tab.appendChild(tb);
        this.rolagem.replaceChildren(tab);
        this.rolagem.scrollTop = topo; this.rolagem.scrollLeft = esq;
        this.aplicarDestaque();
    }

    private medidor: CanvasRenderingContext2D | null = null;
    private larguraRotulos(d: Dados): number {
        if (!this.medidor) { this.medidor = document.createElement("canvas").getContext("2d"); }
        const m = this.medidor;
        if (!m) { return 340; }
        m.font = "12px 'Segoe UI', Arial, sans-serif";
        let maior = 0;
        for (const l of d.linhas) { maior = Math.max(maior, m.measureText(l.regra).width); }
        return Math.ceil(maior);
    }

    private marca(e: Estado, resumo: boolean): HTMLDivElement {
        const b = el("div", "mc-bloco" + (e.vazio ? " mc-vazio" : "") + (resumo ? " mc-bloco-resumo" : ""), e.sigla);
        b.style.background = e.cor;
        b.style.color = e.texto;
        b.dataset.o = String(e.ordem);
        return b;
    }

    private desenharLegenda(d: Dados) {
        const conta = new Map<number, number>();
        d.linhas.forEach(l => l.celulas.forEach(c => conta.set(c.ordem, (conta.get(c.ordem) || 0) + 1)));
        const itens: HTMLElement[] = [];
        for (const e of ESTADOS) {
            const n = conta.get(e.ordem) || 0;
            if (!n && e.ordem === 9) { continue; }
            const it = el("button", "mc-item" + (n ? "" : " mc-item-zero"));
            it.dataset.o = String(e.ordem);
            it.title = `${e.nome}: ${n} ${n === 1 ? "célula" : "células"}. Clique para destacar; Ctrl ou Shift soma.`;
            it.setAttribute("aria-pressed", String(this.destaque.has(e.ordem)));
            it.append(this.marca(e, false), el("span", "mc-item-nome", e.nome), el("span", "mc-item-n", String(n)));
            it.addEventListener("click", ev => {
                const o = e.ordem;
                if (ev.ctrlKey || ev.shiftKey || ev.metaKey) {
                    if (this.destaque.has(o)) { this.destaque.delete(o); } else { this.destaque.add(o); }
                } else if (this.destaque.size === 1 && this.destaque.has(o)) {
                    this.destaque.clear();
                } else {
                    this.destaque.clear(); this.destaque.add(o);
                }
                this.desenharLegenda(d);
                this.aplicarDestaque();
            });
            itens.push(it);
        }
        if (this.destaque.size) {
            const limpa = el("button", "mc-limpa", "Mostrar todos");
            limpa.addEventListener("click", () => { this.destaque.clear(); this.desenharLegenda(d); this.aplicarDestaque(); });
            itens.push(limpa);
        }
        this.legenda.replaceChildren(...itens);
    }

    private aplicarDestaque() {
        const ativo = this.destaque.size > 0;
        this.rolagem.querySelectorAll<HTMLElement>(".mc-bloco").forEach(b => {
            b.classList.toggle("mc-apagado", ativo && !this.destaque.has(Number(b.dataset.o)));
        });
    }

    private itensDica(alvo: HTMLElement): VisualTooltipDataItem[] | null {
        const d = this.dados;
        if (!d || !alvo.dataset.m) { return null; }
        const chave = Number(alvo.dataset.m);
        const mes = d.meses.find(m => m.chave === chave);
        const rotMes = mes ? mes.rotulo : "";
        if (alvo.dataset.g !== undefined) {
            const e = estadoDe(Number(alvo.dataset.o));
            return [
                { displayName: "Sistema", value: alvo.dataset.g },
                { displayName: "Mês", value: rotMes },
                { displayName: "Pior status do sistema", value: e.nome },
            ];
        }
        const l = d.linhas.find(x => x.grupo + "\u0001" + x.regra === alvo.dataset.r);
        const c = l && l.celulas.get(chave);
        if (!l || !c) { return null; }
        const itens: VisualTooltipDataItem[] = [];
        if (d.temGrupo) { itens.push({ displayName: "Sistema", value: l.grupo }); }
        itens.push({ displayName: "Regra", value: l.regra }, { displayName: "Mês", value: rotMes },
            { displayName: "Status", value: estadoDe(c.ordem).nome, color: estadoDe(c.ordem).vazio ? undefined : estadoDe(c.ordem).cor });
        c.dicas.forEach(x => itens.push({ displayName: x.nome, value: x.valor }));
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
