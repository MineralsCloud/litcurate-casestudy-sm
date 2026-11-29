database.json -> database.xlsx -> databasePublished.xlsx

database.json
LitCurate export. 1349 EOS entries from 207 papers. 300 papers were extracted; 93 had no entries.

database.xlsx
Built from database.json with scripts/build_table.py. Same 1349 entries and 207 papers.
Phase, composition, structure, EOS model, method, and units are standardized using ALIAS/.
V0 is converted to cm3/mol and K0 to GPa. If a phase is not in the alias list, it is written as Unspecified.

databasePublished.xlsx
database.xlsx with 15 entries removed. Those entries had no phase and no composition formula.
Two papers had only those entries, so they drop out. 1334 entries from 205 papers. This is the table in the paper.

10.1142/s0217979210055238 (2010): 5 entries, all removed
10.1063/1.5122379 (2019): 1 entry, removed
10.1029/2001gl014224 (2002): 5 removed, 5 kept
10.1029/96gl03027 (1996): 2 removed, 4 kept
10.32908/hthp.v53.1503 (2024): 2 removed, 2 kept
