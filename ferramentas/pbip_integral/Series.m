// Séries diárias densas: um registro com uma lista por chave, indexada pelo dia (posição 0 = Base).
// A busca do valor de um dia é direta (lista{i}), o que permite avaliar milhares de dias-regra sem junções.
// CANT:vu = volume útil do Sistema Cantareira em % (soma dos quatro reservatórios ÷ 981,56 hm³; Res. 925/2017, art. 1º, § 1º).
let
    Longa = Table.Combine({OnsDiario, OnsHorario, Sabesp} & (if LerSaisp then {Saisp} else {})),
    Calendario = Table.Buffer(#table(type table [data = date, i = Int64.Type], List.Transform({0 .. N - 1}, (i) => {Date.AddDays(Base, i), i}))),
    Densa = (t as table) as list =>
        let
            Unicos = Table.RenameColumns(Table.Distinct(Table.SelectColumns(t, {"data", "valor"}), {"data"}), {{"data", "dia"}}),
            Junta = Table.Join(Calendario, "data", Unicos, "dia", JoinKind.LeftOuter),
            Ordem = Table.Sort(Junta, {{"i", Order.Ascending}})
        in
            List.Buffer(Ordem[valor]),
    Grupos = Table.Group(Longa, {"chave"}, {{"lista", Densa, type list}}),
    Registro = Record.FromList(Grupos[lista], Grupos[chave]),
    VolumeUtil = List.Transform({"29001", "29002", "29003", "29004"}, (c) => Record.FieldOrDefault(Registro, "SAR:" & c & ":vu_hm3", Vazia)),
    Cantareira = List.Buffer(
        List.Transform(List.Zip(VolumeUtil), (xs) => if List.Contains(xs, null) then null else List.Sum(xs) / 981.56 * 100)
    )
in
    Registro & [#"CANT:vu" = Cantareira]
