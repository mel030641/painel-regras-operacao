// Defluência do ONS com as mesmas correções de src/coleta.py (_linha_ons):
// - defluente 0 ou vazia com turbinada + vertida + outras > 0: reconstituída pela soma;
// - defluente, turbinada, vertida e outras todas iguais a 0: registro zerado, tratado como falha de dado (null).
(defl as nullable number, partes as list) as record =>
    let
        Soma = List.Sum(List.RemoveNulls(partes)) ?? 0,
        Reconstitui = (defl = null or defl = 0) and Soma > 0,
        Zerado = (not Reconstitui) and defl = 0 and List.AllTrue(List.Transform(partes, (p) => p = 0))
    in
        [defl = if Reconstitui then Soma else if Zerado then null else defl, zerado = Zerado]
