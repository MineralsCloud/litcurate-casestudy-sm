# LitCurate case studies

Two databases built with [LitCurate](https://github.com/MineralsCloud/litcurate), and one open-access run you can follow from the PDF to the extracted row.

LitCurate copies values as they are printed. Naming, units, and other cleanup are done afterwards, in the `post_processing` folders, so the same pipeline can be reused for a different database.

- `open_access_eos_run/` is the lower-mantle equation-of-state pipeline, run on open-access papers only. It includes the config, schema, prompt, and the files from each stage.
- `eos_run/post_processing/` turns that kind of export into the EOS table: alias lists, the conversion script, and the spreadsheets.
- `viscosity_silicate_melt_run/post_processing/` does the same for silicate-melt viscosity.

Paywalled PDFs are not included.

## One paper, end to end

Ono, *Elastic properties of CaSiO3 perovskite from ab initio molecular dynamics*, Entropy, 2013, [10.3390/e15104300](https://doi.org/10.3390/e15104300).

The run is `open_access_eos_run/runs/a1d73fc9948f/`. This paper is stored as `10.3390_e15104300`:

```
artifacts/pdfs/10.3390_e15104300.pdf
artifacts/markdown/10.3390_e15104300.md
artifacts/markdown_clean/10.3390_e15104300.md
artifacts/extractions/10.3390_e15104300/
logs/
```

The extracted entry is a cited third-order Birch-Murnaghan fit for CaSiO3 perovskite: V0 = 45.58 Å³, K0 = 236 GPa, K' = 3.9, quoted from Shim et al. After post-processing the phase is Davemaoite and V0 is 27.45 cm³/mol. That row is in `eos_run/post_processing/databasePublished.xlsx`.

The full open-access export is `artifacts/output/database.json` (266 entries from 59 papers). The config is `open_access_eos_run/configs/config.yaml`.

## EOS table

`eos_run/post_processing/scripts/build_table.py` reads `database.json` and standardizes phase, composition, structure, EOS model, method, and units with `ALIAS/`. V0 is converted to cm³/mol and K0 to GPa using the unit on the entry.

`database.json` is the export (1,349 entries, 207 papers). `database.xlsx` is the same data after the script. `databasePublished.xlsx` drops 15 entries that had no phase and no composition, leaving 1,334 entries from 205 papers. The README in that folder lists the papers that lost rows.

## Viscosity table

`viscosity_silicate_melt_run/post_processing/scripts/build_table.py` writes oxide weight percent, pressure in GPa, temperature in °C, and log viscosity.

`database.xlsx` is the archive, 7,643 rows from 301 papers. `databaseClosed.xlsx` keeps analyses whose oxides sum to about 100 wt%. `databaseModel.xlsx` is the subset with pressure, temperature, and viscosity filled in (3,618 rows, 135 papers). The README in that folder explains each cut.

## Run the open-access pipeline

From `open_access_eos_run/`. You need Python 3.10 or newer, an OpenAlex key, an Unpaywall email, an Anthropic key, Ollama with `qwen3:14b`, and a CUDA GPU for Marker.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[openalex,dev]"
cp .env.example .env   # then fill in the keys
litcurate run configs/config.yaml
```

The run already in the repository can be inspected with `litcurate status a1d73fc9948f` and `litcurate show export a1d73fc9948f`. A new run will come out different, because OpenAlex and the models do.
