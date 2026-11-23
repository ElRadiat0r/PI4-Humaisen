"""Exporte en SVG les diagrammes Mermaid de docs/schema_dossier.md (pour un rapport ou une diapo).

    python docs/exporter_schemas.py

Nécessite Node.js ; utilise mermaid-cli via npx (ou la commande donnée par la variable MMDC).
"""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

DOCS = Path(__file__).resolve().parent
NOMS = ["1_dossier_dans_le_temps", "2_rattachement", "3_structure", "4_passage_de_relais", "5_exemple_dossier_fictif"]


def main() -> None:
    blocs = re.findall(r"```mermaid\n(.*?)```", (DOCS / "schema_dossier.md").read_text(encoding="utf-8"), re.S)
    assert len(blocs) == len(NOMS), f"{len(blocs)} diagrammes trouvés, {len(NOMS)} noms attendus"
    mmdc = os.getenv("MMDC") or f"{shutil.which('npx')} -y @mermaid-js/mermaid-cli"
    sortie = DOCS / "schemas"
    sortie.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "config.json"
        config.write_text('{"theme": "neutral", "themeVariables": {"fontFamily": "Arial, sans-serif"}, "flowchart": {"wrappingWidth": 320}}', encoding="utf-8")
        for nom, bloc in zip(NOMS, blocs):
            src = Path(tmp) / f"{nom}.mmd"
            src.write_text(bloc, encoding="utf-8")
            subprocess.run(f'{mmdc} -i "{src}" -o "{sortie / (nom + ".svg")}" -c "{config}" -b white', shell=True, check=True)
            print("écrit", sortie / f"{nom}.svg")


if __name__ == "__main__":
    main()
