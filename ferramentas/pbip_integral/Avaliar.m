// Avalia uma regra (registro de RegrasDef) em todos os dias, de DataInicio (ou do início da vigência) até DataFim.
// Reproduz src/calculo.py (função avaliar e o pós-processamento de executar) para os tipos de regra desta versão.
// Saída: lista de linhas no formato da tabela Serie.
(r as record) as list =>
    let
        OK = "Atende", TOL = "Tolerância", NAO = "Não atende", NA = "Não se aplica", SD = "Sem dado", EC = "Em curso",
        Ordem = [#"Não atende" = 1, #"Tolerância" = 2, #"Atende" = 3, #"Controle de Cheias" = 4, #"Em curso" = 5,
            #"Parâmetro pendente" = 6, #"Sem dado" = 7, #"Não se aplica" = 8],
        AvisoCheias = "Regra sujeita a controle de cheias declarado pelo ONS: verificar o informe diário antes de tratar como descumprimento",
        Campo = (nome as text) => Record.FieldOrDefault(r, nome, null),
        Tipo = r[tipo],
        Tol3 = if r[niveis] = 3 then Campo("tol") else null,
        // séries usadas pela regra (avaliadas uma vez por regra)
        L = SerieDe(Campo("fonte")),
        LCondicao = SerieDe(Campo("condicao_fonte")),
        LTransf = SerieDe(Campo("soma_transf")),
        LSoma = if Campo("fontes") = null then Vazia else SerieDe("SOMA:" & Text.Combine(r[fontes], "+")),
        Horaria = (sufixo as text) => if Tipo = "piso_horario" then SerieDe(r[fonte] & ":" & sufixo) else Vazia,
        HMin = Horaria("min"),
        HN = Horaria("n"),
        HZ = Horaria("z"),
        RidFaixa = if Campo("faixa") <> null then r[faixa] else if Campo("condicao") <> null then r[condicao][faixa] else null,
        LFaixa = if RidFaixa = null then null else Record.Field(FaixaDia, RidFaixa),
        Vig = if Campo("vig") = null then null else Date.FromText(r[vig], [Format = "yyyy-MM-dd", Culture = "en-US"]),
        Rev = if Campo("rev") = null then null else Date.FromText(r[rev], [Format = "yyyy-MM-dd", Culture = "en-US"]),
        // funções auxiliares
        Val = (lst as list, i as number) => if i >= 0 and i < N then lst{i} else null,
        Media = (lst as list, ia as number, ib as number) as record =>
            let
                a = List.Max({ia, 0}),
                xs = List.RemoveNulls(List.Range(lst, a, ib - a + 1)),
                n = List.Count(xs)
            in
                [v = if n = 0 then null else List.Average(xs), n = n],
        Classificar = (v, lim, sentido as text, tol) as record =>
            if lim = null then [st = NA, folga = null, pct = null]
            else if v = null then [st = SD, folga = null, pct = null]
            else
                let
                    f = if sentido = "max" then lim - v else v - lim,
                    p = if lim <> 0 then f / lim * 100 else null
                in
                    if f >= -0.000000001 then [st = OK, folga = f, pct = p]
                    else if tol <> null and tol <> 0 and Number.Abs(f) <= Number.Abs(lim) * tol + 0.000000001 then [st = TOL, folga = f, pct = p]
                    else [st = NAO, folga = f, pct = p],
        Umido = (d as date, meses) => meses <> null and List.Contains(meses, Date.Month(d)),
        Sel = (tab as record, d as date, idx) =>
            let
                v = if Record.HasFields(tab, "todos") then tab[todos] else if Umido(d, Campo("umido")) then tab[umido] else tab[seco]
            in
                if v is list then (if idx <> null and idx < List.Count(v) then v{idx} else null) else v,
        IniSemana = (d as date) => Date.AddDays(d, -Date.DayOfWeek(d, Day.Saturday)),
        IniJanela = (d as date, j as text) => if j = "semana" then IniSemana(d) else if j = "mes" then Date.StartOfMonth(d) else d,
        FimJanela = (d as date, j as text) =>
            if j = "semana" then Date.AddDays(IniSemana(d), 6)
            else if j = "mes" then Date.EndOfMonth(d)
            else if j = "ano" then #date(Date.Year(d), 12, 31)
            else d,
        EmCurso = (o as record, d as date, j as text) as record =>
            if j <> "dia" and FimJanela(d, j) > d and List.Contains({OK, TOL, NAO}, o[st]) then o & [parc = o[st], st = EC] else o,
        Juntar = (partes as list) => let xs = List.Select(partes, (x) => x <> null and x <> "") in if List.IsEmpty(xs) then null else Text.Combine(xs, "; "),
        Fmt1 = (x as number) => Number.ToText(x, "N1", "pt-BR"),
        F1 = (x as number) => Number.ToText(x, "F1", "en-US"),
        Classe = (o as record, c as record) as record => o & [st = c[st], folga = c[folga], pct = c[pct]],
        Vazio = [v = null, lim = null, st = SD, folga = null, pct = null, faixa = null, orig = null, obs = null, parc = null],
        // avaliação de um dia (i = posição na lista diária)
        Dia = (i as number) as record =>
            let
                d = Date.AddDays(Base, i),
                Fx = if LFaixa = null then null else LFaixa{i},
                ComFaixa = (o as record) as record => o & [faixa = Fx[nome], orig = Fx[orig]],
                Resultado =
                    if Rev <> null and d >= Rev then
                        Vazio & [st = NA, obs = "norma revogada pela " & r[rev_txt]]
                    else if Tipo = "teto" then
                        let
                            o0 = ComFaixa(Vazio),
                            Idx = Fx[idx]
                        in
                            if Idx = null then o0 & [obs = "faixa indisponível"]
                            else
                                let
                                    Tet = Sel(r[tetos], d, Idx),
                                    J0 = Campo("janela") ?? "dia",
                                    EhReg = Tet is record,
                                    Jan = if EhReg then Record.FieldOrDefault(Tet, "janela", J0) else J0,
                                    Lim = if EhReg then Tet[lim] else Tet,
                                    Obs0 = if EhReg then Tet[obs] else null,
                                    o1 = o0 & [obs = Obs0]
                                in
                                    if Val(L, i) = null then o1
                                    else
                                        let
                                            v = Media(L, i - Duration.Days(d - IniJanela(d, Jan)), i)[v],
                                            o2 = Classe(o1 & [v = v, lim = Lim], Classificar(v, Lim, "max", Tol3))
                                        in
                                            if Lim = null then o2 & [obs = "sem limite na faixa (a norma não restringe)"]
                                            else EmCurso(
                                                if Jan <> "dia" and FimJanela(d, Jan) > d then o2 & [obs = Juntar({Obs0, "janela em curso"})] else o2,
                                                d, Jan)
                    else if Tipo = "piso" then
                        let
                            TemFaixa = Campo("faixa") <> null,
                            o0 = if TemFaixa then ComFaixa(Vazio) else Vazio,
                            Idx = if TemFaixa then Fx[idx] else null
                        in
                            if TemFaixa and Campo("sem_faixa5") = true and Idx = 4 then o0 & [st = NA]
                            else
                                let
                                    Pisos = r[pisos],
                                    Lim = Sel(Pisos, d, Idx),
                                    PorFaixa = Record.FieldOrDefault(Pisos, "todos", Record.FieldOrDefault(Pisos, "umido", null)) is list
                                in
                                    if PorFaixa and Idx = null then o0 & [obs = "faixa indisponível"]
                                    else
                                        let
                                            v = Val(L, i),
                                            TolDesde = Campo("tol_desde"),
                                            Tl = if Tol3 <> null and TolDesde <> null
                                                and d < Date.FromText(TolDesde, [Format = "yyyy-MM-dd", Culture = "en-US"]) then null else Tol3,
                                            o1 = Classe(o0 & [v = v, lim = Lim], Classificar(v, Lim, "min", Tl))
                                        in
                                            if o1[st] = TOL and Campo("tol_ato") <> null then
                                                o1 & [obs = "tolerância de " & Number.ToText(r[tol] * 100, "F0", "en-US") & "% (" & r[tol_ato] & ")"]
                                            else o1
                    else if Tipo = "teto_diario" then
                        let
                            Lim = Sel(r[tetos], d, null),
                            v = Val(L, i),
                            Inverso = Campo("sentido") = "inverso"
                        in
                            if Inverso and v <> null and v >= 0 then Vazio & [st = NA, lim = Lim, obs = "sem bombeamento no sentido inverso"]
                            else
                                let
                                    v2 = if Inverso and v <> null then -v else v
                                in
                                    Classe(Vazio & [v = v2, lim = Lim], Classificar(v2, Lim, "max", null))
                    else if Tipo = "vu_min" then
                        let
                            Nome = Fx[nome],
                            v = Val(L, i),
                            o0 = Vazio & [faixa = if Nome <> null then r[faixa_nome] & ": " & Nome else null, orig = Fx[orig], v = v, lim = r[minimo]]
                        in
                            if Nome = null then o0 & [obs = "faixa da condição indisponível"]
                            else if not List.Contains(r[condicao][em], Nome) then o0 & [st = NA]
                            else Classe(o0, Classificar(v, r[minimo], "min", null))
                    else if Tipo = "intervalo" or Tipo = "intervalo_se" then
                        let
                            v = Val(L, i),
                            q = Val(LCondicao, i)
                        in
                            if Tipo = "intervalo_se" and q <> null and q <= 0 then Vazio & [v = v, st = NA]
                            else if v = null then Vazio
                            else
                                let
                                    f = List.Min({v - r[minimo], r[maximo] - v})
                                in
                                    Vazio & [v = v, folga = f, st = if f >= -0.000000001 then OK else NAO]
                    else if Tipo = "teto_cota" then
                        if not List.Contains(r[meses], Date.Month(d)) then Vazio & [st = NA]
                        else
                            let
                                v = Val(L, i),
                                Lim = Campo("maximo")
                            in
                                Classe(Vazio & [v = v, lim = Lim], Classificar(v, Lim, "max", null))
                    else if Tipo = "piso_horario" then
                        let
                            n = Val(HN, i) ?? 0,
                            nz = Val(HZ, i) ?? 0,
                            TxtZ = Text.From(nz) & " registro(s) horário(s) zerado(s) no ONS (defluente, turbinada, vertida e outras estruturas = 0), "
                                & "tratado(s) como falha de dado"
                        in
                            if n = 0 then Vazio & [obs = if nz > 0 then "sem dado horário; " & TxtZ else "sem dado horário"]
                            else
                                let
                                    v = Val(HMin, i),
                                    o1 = Classe(Vazio & [v = v, lim = r[minimo], obs = Text.From(n) & " registros horários"],
                                        Classificar(v, r[minimo], "min", null))
                                in
                                    if nz = 0 then o1
                                    else if o1[st] = NAO then o1 & [obs = o1[obs] & "; " & TxtZ]
                                    else o1 & [st = SD, folga = null, pct = null,
                                        obs = TxtZ & "; nos demais " & Text.From(n) & " registros, mínimo de " & Fmt1(v) & " m³/s"]
                    else if Tipo = "vu_datas" then
                        let
                            Alvos = List.Transform(r[datas], (x) => #date(Date.Year(d), Number.From(Text.Start(x, 2)), Number.From(Text.End(x, 2))))
                        in
                            if not List.Contains(Alvos, d) then Vazio & [st = NA]
                            else
                                let
                                    v = Val(L, i)
                                in
                                    Classe(Vazio & [v = v, lim = r[minimo]], Classificar(v, r[minimo], "min", null))
                    else if Tipo = "movel" then
                        let
                            o0 = ComFaixa(Vazio),
                            Idx = Fx[idx]
                        in
                            if not Umido(d, r[umido]) then o0 & [st = NA]
                            else if Idx = null then o0
                            else
                                let
                                    Meta = r[metas]{Idx}
                                in
                                    if Meta = null then o0 & [st = NA]
                                    else
                                        let
                                            m = Media(L, i - r[dias] + 1, i)
                                        in
                                            if m[n] < 10 then o0
                                            else Classe(o0 & [v = m[v], lim = Meta], Classificar(m[v], Meta, "min", null))
                    else if Tipo = "media_periodo" then
                        let
                            a = #date(Date.Year(d), Number.From(Text.Start(r[inicio], 2)), Number.From(Text.End(r[inicio], 2))),
                            b = #date(Date.Year(d), Number.From(Text.Start(r[fim], 2)), Number.From(Text.End(r[fim], 2)))
                        in
                            if d < a or d > b then Vazio & [st = NA]
                            else
                                let
                                    m = Media(LSoma, i - Duration.Days(d - a), i),
                                    v = m[v],
                                    n = m[n]
                                in
                                    if v = null then Vazio
                                    else
                                        let
                                            Liberado = v * n * 86400 / 1000000,
                                            o1 = Vazio & [v = v, lim = r[minimo]],
                                            Garantido = r[minimo] * (Duration.Days(b - a) + 1) * 86400 / 1000000,
                                            Resta = Duration.Days(b - d),
                                            Total = Duration.Days(b - a) + 1
                                        in
                                            if Campo("informativa") = true then
                                                o1 & [st = NA, folga = Number.Round(v - r[minimo], 2), pct = null,
                                                    obs = F1(Liberado) & " hm³ liberados em " & Text.From(n) & " dias de " & F1(Garantido)
                                                        & " hm³ garantidos; saldo disponível ao PCJ " & F1(Garantido - Liberado) & " hm³"]
                                            else
                                                let
                                                    o2 = Classe(o1, Classificar(v, r[minimo], "min", null)),
                                                    Base0 = F1(Liberado) & " hm³ liberados em " & Text.From(n) & " dias"
                                                in
                                                    o2 & [obs = if Resta > 0 then Base0 & "; período em curso: média necessária nos " & Text.From(Resta)
                                                        & " dias restantes = " & F1((r[minimo] * Total - v * n) / Resta) & " m³/s" else Base0]
                    else if Tipo = "teto_cantareira" then
                        let
                            o0 = ComFaixa(Vazio),
                            Idx = Fx[idx]
                        in
                            if Idx = null or Val(L, i) = null then o0 & [obs = "série de Santa Inês sem dado na API Mananciais da Sabesp (EEAB 36)"]
                            else
                                let
                                    ia = i - (Date.Day(d) - 1),
                                    v = Media(L, ia, i)[v],
                                    Tr = if Idx >= 1 and Idx <= 3 then (Media(LTransf, ia, i)[v] ?? 0) else 0,
                                    Lim = r[limites]{Idx} + Tr,
                                    o1 = Classe(o0 & [v = v, lim = Lim], Classificar(v, Lim, "max", null)),
                                    o2 = if Date.EndOfMonth(d) > d then o1 & [obs = "janela em curso"] else o1
                                in
                                    EmCurso(o2, d, "mes")
                    else
                        Vazio & [obs = "tipo de regra não implementado nesta versão: " & Tipo]
            in
                Resultado,
        // pós-processamento (src/calculo.py, executar): alerta da regra e aviso de controle de cheias nos dias "Não atende"
        Linha = (i as number) as list =>
            let
                Tentativa = try Dia(i),
                o = if Tentativa[HasError] then Vazio & [obs = "erro: " & Tentativa[Error][Message]] else Tentativa[Value],
                Obs1 = if o[st] = NAO and Campo("alerta") = true then Juntar({o[obs], "verificar se a redução foi justificada"}) else o[obs],
                Obs2 = if o[st] = NAO and Campo("cheias") = true then Juntar({Obs1, AvisoCheias}) else Obs1,
                Conta = if List.Contains({OK, TOL, NAO}, o[st]) and Campo("informativa") <> true then 1 else 0,
                Arred = (x) => if x is number then Number.Round(x, 2) else null
            in
                {
                    r[id], Date.AddDays(Base, i), o[st], Record.FieldOrDefault(Ordem, o[st], 9), Conta,
                    if Conta = 1 and o[st] <> NAO then 1 else 0,
                    Arred(o[v]), Arred(o[lim]), Arred(o[folga]), Arred(o[pct]), o[faixa], o[orig], o[parc], Obs2
                },
        iInicio = Duration.Days((if Vig <> null and Vig > DataInicio then Vig else DataInicio) - Base),
        Linhas = if iInicio > N - 1 then {} else List.Transform({iInicio .. N - 1}, Linha)
    in
        Linhas
