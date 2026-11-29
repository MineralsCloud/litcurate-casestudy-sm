database.json -> database.xlsx -> databaseClosed.xlsx -> databaseModel.xlsx

database.json
LitCurate export. 7643 viscosity entries from 301 papers. 563 papers were extracted; 262 had no entries.

Each entry is compiled into one row. Oxides are weight percent. Pressure is in GPa, and 1 atm is stored as 0. Temperature is in °C. Viscosity is log10(Pa·s). An oxide the paper does not report stays blank, and the total is not forced to 100. That full table is the archive: 7643 rows from 301 papers.

The archive splits by the oxide sum:

No numeric oxide, sum blank: 1914 rows, 143 papers
Below 50 wt%: 397 rows, 24 papers
50 to below 90 wt%: 398 rows, 22 papers
90 to below 95 wt%: 119 rows, 14 papers
95-105 wt%: 4771 rows, 192 papers
Above 105 to 110 wt%: 38 rows, 5 papers
Above 110 wt%: 6 rows, 1 paper

databaseClosed.xlsx
Cut from the 4771 rows in the 95-105 wt% bin. 506 rows are removed because the paper reports a component with no oxide column, such as Rb2O or a fluoride, and that component is more than 1% of the sample. 4265 rows from 183 papers remain. Unreported oxides are filled with 0 only in this file.

databaseModel.xlsx
The closed table, after rows that cannot be used in a fit are removed. 189 rows have no viscosity, 35 more have no temperature, and 234 more have no pressure. That leaves 3807 rows from 136 papers. Then 189 repeated measurements are dropped: the same composition at the same pressure, temperature, and viscosity. The same melt at another temperature is kept. The modeling table has 3618 rows from 135 papers. This is the table compared with published viscosity models. The result reported in the paper is the archive, database.xlsx: 7643 rows from 301 papers.
