// ONS Dados Abertos: dados hidrológicos diários por reservatório (arquivo anual em Parquet no S3 do ONS).
// Saída: tabela longa (chave, data, valor), chave = "ONS:<reservatório>:<campo>", campos nivel, vu, defl e transf.
// Um ano que falhar (ex.: arquivo do ano novo ainda não publicado) fica de fora sem derrubar a atualização.
let
    Ids = IdsOnsDiario,
    Anos = {Date.Year(Base) .. Date.Year(DataFim)},
    Colunas = {"id_reservatorio", "din_instante", "val_nivelmontante", "val_volumeutilcon", "val_vazaodefluente",
        "val_vazaotransferida", "val_vazaoturbinada", "val_vazaovertida", "val_vazaooutrasestruturas"},
    Ler = (ano as number) as table =>
        let
            Binario = Web.Contents(
                "https://ons-aws-prod-opendata.s3.amazonaws.com",
                [RelativePath = "dataset/dados_hidrologicos_di/DADOS_HIDROLOGICOS_RES_" & Text.From(ano) & ".parquet"]
            ),
            Bruto = Parquet.Document(Binario),
            Selecao = Table.SelectColumns(Bruto, Colunas, MissingField.UseNull),
            Filtro = Table.SelectRows(Selecao, each [id_reservatorio] <> null and List.Contains(Ids, Text.Trim([id_reservatorio])))
        in
            Table.Buffer(Filtro),
    Lidos = List.RemoveNulls(List.Transform(Anos, (a) => try Ler(a) otherwise null)),
    Vazia = #table(type table [chave = text, data = date, valor = number], {}),
    Resultado =
        if List.IsEmpty(Lidos) then
            Vazia
        else
            let
                Tudo = Table.Combine(Lidos),
                Linhas = List.Transform(
                    Table.ToRecords(Tudo),
                    (x) =>
                        let
                            Id = Text.Trim(x[id_reservatorio]),
                            Data = Date.From(x[din_instante]),
                            Defl = DeflOns(x[val_vazaodefluente], {x[val_vazaoturbinada], x[val_vazaovertida], x[val_vazaooutrasestruturas]})[defl]
                        in
                            {
                                {"ONS:" & Id & ":nivel", Data, x[val_nivelmontante]},
                                {"ONS:" & Id & ":vu", Data, x[val_volumeutilcon]},
                                {"ONS:" & Id & ":defl", Data, Defl},
                                {"ONS:" & Id & ":transf", Data, x[val_vazaotransferida]}
                            }
                ),
                Longa = #table(type table [chave = text, data = date, valor = nullable number], List.Combine(Linhas))
            in
                Table.SelectRows(Longa, each [valor] <> null)
in
    Resultado
