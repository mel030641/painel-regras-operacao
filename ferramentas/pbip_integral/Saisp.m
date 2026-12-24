// SAISP/DAEE (produtos públicos): vazão de 10 em 10 minutos nos postos do PCJ, média diária na hora local
// (exige ao menos 72 registros no dia, como src/coleta.py). O servidor devolve no máximo ~5 dias por consulta,
// por isso a leitura é em blocos de 4 dias a partir de SaispInicio. Consulta isolada: um bloco que falhar
// (ex.: erro 401 do SAISP) fica sem dado e não derruba a atualização.
let
    Inicio = Date.AddDays(SaispInicio, -20),
    Postos = {{"SAISP:valinhos", 56}, {"SAISP:atibaia", 54}, {"SAISP:buenopolis", 138}},
    Blocos = List.Generate(() => Inicio, (a) => a <= DataFim, (a) => Date.AddDays(a, 4)),
    Epoca = #datetime(1970, 1, 1, 0, 0, 0),
    Ler = (posto as number, a as date) as list =>
        let
            b = List.Min({Date.AddDays(a, 3), DataFim}),
            Texto = Text.FromBinary(
                Web.Contents(
                    "https://www.saisp.br",
                    [
                        RelativePath = "geral/processo.jsp",
                        Query = [
                            PRODUTO = "56", WHICHCHANNEL = Text.From(posto), WHICHCODE = "200", SOMENTE_DADOS_INSTRUMENTOS = "3",
                            XSL_EXTRA = "g1", DI = Date.ToText(a, "dd/MM/yyyy") & " 00:00", DF = Date.ToText(b, "dd/MM/yyyy") & " 23:50",
                            USERID = "Publico"
                        ],
                        Headers = [Referer = "https://www.saisp.br/online/produtos-publicos/"],
                        Timeout = #duration(0, 0, 2, 0)
                    ]
                ),
                TextEncoding.Utf8
            ),
            Bloco = Text.BetweenDelimiters(Texto, "instrumData_" & Text.From(posto) & "_3", "};"),
            Valores = Text.AfterDelimiter(Bloco, "values"),
            Limpo = Text.Remove(Valores, {"[", "]", " ", ":", "#(tab)", "#(cr)", "#(lf)"}),
            Numeros = List.Select(Text.Split(Limpo, ","), (s) => s <> ""),
            Pares = List.Select(List.Split(Numeros, 2), (p) => List.Count(p) = 2),
            Linhas = List.Transform(
                Pares,
                (p) => {
                    Date.From(Epoca + #duration(0, 0, 0, Number.From(p{0}, "en-US") / 1000) - #duration(0, 3, 0, 0)),
                    Number.From(p{1}, "en-US")
                }
            )
        in
            List.Buffer(Linhas),
    Serie = (p as list) as table =>
        let
            Registros = List.Combine(List.Transform(Blocos, (a) => try Ler(p{1}, a) otherwise {})),
            Tabela = #table(type table [data = date, v = number], Registros),
            Grupo = Table.Group(
                Tabela,
                {"data"},
                {{"valor", each if Table.RowCount(_) >= 72 then List.Average([v]) else null, type nullable number}}
            ),
            ComChave = Table.AddColumn(Table.SelectRows(Grupo, each [valor] <> null), "chave", each p{0}, type text)
        in
            Table.SelectColumns(ComChave, {"chave", "data", "valor"}),
    Resultado = Table.Combine(List.Transform(Postos, Serie))
in
    Resultado
