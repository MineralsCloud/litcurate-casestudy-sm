# EOS table

`scripts/build_table.py` reads the LitCurate export and writes the spreadsheet. Phase, composition, structure, EOS model, method, and units are standardized with the lists in `ALIAS/`. V0 is converted to cm³/mol and K0 to GPa. A phase that is not in the alias list is written as Unspecified.

`database.json` is the export: 1,349 EOS entries from 207 papers. 300 papers were extracted, and 93 of them had no entries.

`database.xlsx` is that export after the script. Same 1,349 entries and 207 papers.

`databasePublished.xlsx` is `database.xlsx` with 15 entries removed. Those entries had no phase and no composition formula. Two papers had only those entries, so they drop out. What remains is 1,334 entries from 205 papers. This is the table in the paper.

| DOI | Year | What was removed |
| --- | --- | --- |
| 10.1142/s0217979210055238 | 2010 | 5 entries, all removed |
| 10.1063/1.5122379 | 2019 | 1 entry, removed |
| 10.1029/2001gl014224 | 2002 | 5 removed, 5 kept |
| 10.1029/96gl03027 | 1996 | 2 removed, 4 kept |
| 10.32908/hthp.v53.1503 | 2024 | 2 removed, 2 kept |
