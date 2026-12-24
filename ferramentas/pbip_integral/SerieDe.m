// Lista diária de uma fonte (chaves como em src/regras.py). "SOMA:a+b" soma as fontes nos dias em que todas têm dado.
(chave as nullable text) as list =>
    if chave = null then
        Vazia
    else if Text.StartsWith(chave, "SOMA:") then
        let
            Partes = List.Transform(
                Text.Split(Text.AfterDelimiter(chave, "SOMA:"), "+"), (k) => Record.FieldOrDefault(Series, k, Vazia)
            )
        in
            List.Buffer(List.Transform(List.Zip(Partes), (xs) => if List.Contains(xs, null) then null else List.Sum(xs)))
    else
        Record.FieldOrDefault(Series, chave, Vazia)
