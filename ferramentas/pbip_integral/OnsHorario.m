// ONS Dados Abertos: dados hidrológicos horários por reservatório (arquivo mensal em Parquet no S3 do ONS, ~1,5 MB/mês).
// Saída: tabela longa por dia, chave = "ONSH:<reservatório>:defl:<min|n|z>":
//   min = menor defluência horária do dia; n = horas com dado; z = horas com registro zerado (falha de dado).
let
    Ids = IdsOnsHorario,
    Meses = List.Generate(() => Date.StartOfMonth(HorarioInicio), (m) => m <= DataFim, (m) => Date.AddMonths(m, 1)),
    Colunas = {"id_reservatorio", "din_instante", "val_vazaodefluente", "val_vazaoturbinada", "val_vazaovertida", "val_vazaooutrasestruturas"},
    Ler = (m as date) as table =>
        let
            Binario = Web.Contents(
                "https://ons-aws-prod-opendata.s3.amazonaws.com",
                [RelativePath = "dataset/dados_hidrologicos_ho/DADOS_HIDROLOGICOS_HO_" & Date.ToText(m, "yyyy_MM") & ".parquet"]
            ),
            Bruto = Parquet.Document(Binario),
            Selecao = Table.SelectColumns(Bruto, Colunas, MissingField.UseNull),
            Filtro = Table.SelectRows(Selecao, each [id_reservatorio] <> null and List.Contains(Ids, Text.Trim([id_reservatorio])))
        in
            Table.Buffer(Filtro),
    Lidos = List.RemoveNulls(List.Transform(Meses, (m) => try Ler(m) otherwise null)),
    Vazia = #table(type table [chave = text, data = date, valor = number], {}),
    Resultado =
        if List.IsEmpty(Lidos) then
            Vazia
        else
            let
                Tudo = Table.Combine(Lidos),
                Horas = List.Transform(
                    Table.ToRecords(Tudo),
                    (x) =>
                        let
                            R = DeflOns(x[val_vazaodefluente], {x[val_vazaoturbinada], x[val_vazaovertida], x[val_vazaooutrasestruturas]})
                        in
                            {Text.Trim(x[id_reservatorio]), x[din_instante], Date.From(x[din_instante]), R[defl], R[zerado]}
                ),
                TabHoras = #table(type table [id = text, instante = any, data = date, defl = nullable number, zerado = logical], Horas),
                // hora repetida no arquivo conta uma vez (o cálculo em Python indexa por data e hora)
                Unicas = Table.Distinct(TabHoras, {"id", "instante"}),
                Grupo = Table.Group(
                    Unicas,
                    {"id", "data"},
                    {
                        {"min", each List.Min(List.RemoveNulls([defl])), type nullable number},
                        {"n", each List.Count(List.RemoveNulls([defl])), type number},
                        {"z", each List.Count(List.Select([zerado], (b) => b)), type number}
                    }
                ),
                Linhas = List.Combine(
                    List.Transform(
                        Table.ToRecords(Grupo),
                        (g) => {
                            {"ONSH:" & g[id] & ":defl:min", g[data], g[min]},
                            {"ONSH:" & g[id] & ":defl:n", g[data], g[n]},
                            {"ONSH:" & g[id] & ":defl:z", g[data], g[z]}
                        }
                    )
                ),
                Longa = #table(type table [chave = text, data = date, valor = nullable number], Linhas)
            in
                Table.SelectRows(Longa, each [valor] <> null)
in
    Resultado
