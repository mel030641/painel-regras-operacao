// Faixa operativa de cada reservatório em cada dia (mesma regra de src/calculo.py, classe Faixas):
// - período: semana operativa (sáb–sex, referência na sexta anterior), mês com referência no dia 1º ou no último dia
//   do mês anterior; sem dado na data de referência, recua até 5 dias;
// - faixa publicada (FaixasPublicadas: boletins e painéis da SOE) prevalece sobre a calculada.
// Saída: registro com uma lista por reservatório; cada item é [nome, idx, orig, ref].
let
    Calcular = (rid as text) as list =>
        let
            Cfg = Record.Field(FaixasCfg, rid),
            Lista = if rid = "CANTAREIRA" then SerieDe("CANT:vu") else SerieDe("ONS:" & rid & ":" & Cfg[var]),
            MesesUmidos = Record.FieldOrDefault(Cfg, "umido", null),
            Definicao = Cfg[definicao],
            Dia = (i as number) as record =>
                let
                    d = Date.AddDays(Base, i),
                    IniSemana = Date.AddDays(d, -Date.DayOfWeek(d, Day.Saturday)),
                    Periodo = if Definicao = "semana_sexta" then Date.ToText(IniSemana, "yyyy-MM-dd") else Date.ToText(d, "yyyy-MM"),
                    Referencia =
                        if Definicao = "semana_sexta" then Date.AddDays(IniSemana, -1)
                        else if Definicao = "mes_dia_anterior" then Date.AddDays(Date.StartOfMonth(d), -1)
                        else Date.StartOfMonth(d),
                    Umido = MesesUmidos <> null and List.Contains(MesesUmidos, Date.Month(d)),
                    Nomes = if Umido then Cfg[nomes_umido] else Cfg[nomes],
                    Limiares = if Umido then Cfg[limiares_umido] else Cfg[limiares],
                    iRef = Duration.Days(Referencia - Base),
                    Candidatos = List.Transform({0 .. 5}, (j) => if iRef - j >= 0 and iRef - j < N then Lista{iRef - j} else null),
                    v = List.First(List.RemoveNulls(Candidatos), null),
                    Pos = if v = null then -1 else List.PositionOf(List.Transform(Limiares, (l) => v >= l), true),
                    iCalc = if v = null then null else if Pos = -1 then List.Count(Limiares) else Pos,
                    Calculada = if v = null then null else [nome = Nomes{iCalc}, idx = iCalc, orig = "calculada", ref = Number.Round(v, 2)],
                    Publicada = Record.FieldOrDefault(FaixasPublicadas, rid & "|" & Periodo, null),
                    Resultado =
                        if Publicada <> null then
                            let
                                Nome = Record.FieldOrDefault(Publicada, "faixa", null),
                                Idx0 = Record.FieldOrDefault(Publicada, "idx", null),
                                PosNome = if Nome = null then -1 else List.PositionOf(List.Transform(Nomes, Text.Lower), Text.Lower(Nome)),
                                Idx = if Idx0 <> null then Idx0 else if PosNome = -1 then null else PosNome,
                                Ref0 = Record.FieldOrDefault(Publicada, "vu_ref", null)
                            in
                                [
                                    nome = Nome,
                                    idx = Idx,
                                    orig = Record.FieldOrDefault(Publicada, "origem", "Power BI"),
                                    ref = if Ref0 <> null then Ref0 else if Calculada <> null then Calculada[ref] else null
                                ]
                        else if Calculada <> null then
                            Calculada
                        else
                            [nome = null, idx = null, orig = "sem dado de referência", ref = null]
                in
                    Resultado
        in
            List.Buffer(List.Transform({0 .. N - 1}, Dia))
in
    Record.FromList(List.Transform(RidsFaixa, Calcular), RidsFaixa)
