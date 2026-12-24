// API Mananciais da Sabesp (pública, sem credencial): Santa Inês, EEAB Jaguari e os quatro reservatórios do Cantareira
// (defluência e volume útil em hm³, a mesma medição do SAR; conferido em out/2026 com diferença máxima de 0,005).
// O dia D vai de D-1 07:00 a D 07:00. Consultas em blocos de 366 dias; um bloco que falhar fica sem dado.
let
    Inicio = Date.AddDays(DataInicio, -40),
    Definicao = {
        {"SABESP:santa_ines:q", 36, 3},
        {"SABESP:jaguari_ps:q", 48, 3},
        {"SAR:29001:defl", 1, 689}, {"SAR:29001:vu_hm3", 1, 685},
        {"SAR:29002:defl", 3, 689}, {"SAR:29002:vu_hm3", 3, 685},
        {"SAR:29003:defl", 4, 689}, {"SAR:29003:vu_hm3", 4, 685},
        {"SAR:29004:defl", 5, 689}, {"SAR:29004:vu_hm3", 5, 685}
    },
    Blocos = List.Generate(() => Inicio, (a) => a <= DataFim, (a) => Date.AddDays(a, 366)),
    Ler = (elemento as number, parametro as number, a as date) as list =>
        let
            b = List.Min({Date.AddDays(a, 365), DataFim}),
            Json = Json.Document(
                Web.Contents(
                    "https://mananciais.sabesp.com.br",
                    [RelativePath = "api/v4/elementos/" & Text.From(elemento) & "/dados/" & Text.From(parametro) & "/diario/"
                        & Date.ToText(a, "yyyy-MM-dd") & "/" & Date.ToText(b, "yyyy-MM-dd")]
                )
            ),
            Dados = Record.FieldOrDefault(Json, "data", null) ?? {},
            Validos = List.Select(Dados, (x) => Record.FieldOrDefault(x, "value", null) <> null),
            Linhas = List.Transform(
                Validos,
                (x) => {Date.FromText(Text.Start(x[date], 10), [Format = "yyyy-MM-dd", Culture = "en-US"]), Number.From(x[value])}
            )
        in
            List.Buffer(Linhas),
    Serie = (d as list) as list =>
        List.Transform(
            List.Combine(List.Transform(Blocos, (a) => try Ler(d{1}, d{2}, a) otherwise {})),
            (x) => {d{0}} & x
        ),
    Linhas = List.Combine(List.Transform(Definicao, Serie))
in
    #table(type table [chave = text, data = date, valor = number], Linhas)
