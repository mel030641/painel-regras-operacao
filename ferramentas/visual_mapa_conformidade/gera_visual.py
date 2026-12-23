"""Gera o visual próprio "Mapa de conformidade SOE" (.pbiviz) a partir da pasta fonte.

Método da skill powerbi-ana (references/visual-proprio.md): o projeto do kit fica em %USERPROFILE%\\pbiviz\\mapaConformidadeSOE
(criado com `npx --no-install pbiviz new mapaConformidadeSOE`); a fonte e o pacote ficam nesta pasta.
A cada rodada: copia fonte\\ para o projeto, soma 1 ao terceiro número da versão, roda `pbiviz package` e copia o
pacote para dist\\. O guid do visual fica fixo em "mapaSOE01" (curto, para o caminho dentro do .pbip
não passar de 260 caracteres no OneDrive).

    python -X utf8 gera_visual.py
"""
import json
import pathlib
import shutil
import subprocess
import sys

A = pathlib.Path(__file__).resolve().parent
F = A / "fonte"
V = pathlib.Path.home() / "pbiviz" / "mapaConformidadeSOE"

if not (V / "pbiviz.json").exists():
    sys.exit(f"projeto do kit não encontrado em {V}: crie com `npx --no-install pbiviz new mapaConformidadeSOE` em {V.parent}")

shutil.copy(F / "visual.ts", V / "src" / "visual.ts")
shutil.copy(F / "visual.less", V / "style" / "visual.less")
shutil.copy(F / "capabilities.json", V / "capabilities.json")
(V / "src" / "settings.ts").unlink(missing_ok=True)  # o visual não usa painel de formatação

pj = json.loads((V / "pbiviz.json").read_text(encoding="utf-8"))
n = [int(x) for x in pj["visual"]["version"].split(".")]
n[2] += 1
pj["visual"].update({
    "guid": "mapaSOE01",
    "displayName": "Mapa de conformidade SOE",
    "description": "Matriz de calor regra x mês com a cor do pior status do mês (Indicadores SOE/CORSH).",
    "version": ".".join(map(str, n)),
})
pj["version"] = pj["visual"]["version"]
pj["author"] = {"name": "CORSH/SOE/ANA", "email": "nao-informado@exemplo.com"}  # mesmo padrão do visual do El Niño
pj["visual"]["supportUrl"] = "https://www.gov.br/ana"
(V / "pbiviz.json").write_text(json.dumps(pj, ensure_ascii=False, indent=1), encoding="utf-8")

r = subprocess.run("npx --no-install pbiviz package", cwd=V, shell=True, capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
print(r.stdout[-3000:], r.stderr[-3000:])
if r.returncode:
    sys.exit(f"pbiviz package falhou (código {r.returncode})")
f = sorted((V / "dist").glob("*.pbiviz"), key=lambda f: f.stat().st_mtime)[-1]
(A / "dist").mkdir(exist_ok=True)
destino = A / "dist" / f.name
shutil.copy(f, destino)
print("pacote:", destino, f.stat().st_size // 1024, "kB", "versão", pj["version"])
