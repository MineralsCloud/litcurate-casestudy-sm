# Viscosity table

`scripts/build_table.py` turns the LitCurate export into one row per measurement. Oxides are weight percent. Pressure is in GPa, and 1 atm is stored as 0. Temperature is in °C. Viscosity is log10(Pa·s). An oxide the paper does not report stays blank, and the total is not forced to 100.

`database.json` is the export: 7,643 viscosity entries from 301 papers. 563 papers were extracted, and 262 of them had no entries.

`database.xlsx` is the archive, the same 7,643 rows from 301 papers. This is the table reported in the paper. The rows fall into these oxide-sum bins:

| Oxide sum | Rows | Papers |
| --- | ---: | ---: |
| No numeric oxide, sum blank | 1,914 | 143 |
| Below 50 wt% | 397 | 24 |
| 50 to below 90 wt% | 398 | 22 |
| 90 to below 95 wt% | 119 | 14 |
| 95–105 wt% | 4,771 | 192 |
| Above 105 to 110 wt% | 38 | 5 |
| Above 110 wt% | 6 | 1 |

`databaseClosed.xlsx` is cut from the 4,771 rows in the 95–105 wt% bin. 506 rows are removed because the paper reports a component with no oxide column, such as Rb2O or a fluoride, and that component is more than 1% of the sample. 4,265 rows from 183 papers remain. Unreported oxides are filled with 0 only in this file.

`databaseModel.xlsx` is the closed table after rows that cannot be used in a fit are removed. 185 rows have no viscosity, 35 more have no temperature, and 234 more have no pressure. That leaves 3,811 rows from 136 papers. Then 149 repeated measurements are dropped: the same composition at the same pressure, temperature, and viscosity. The same melt at another temperature is kept. The modeling table has 3,662 rows from 134 papers: 3,454 at atmospheric pressure and 208 at elevated pressure. This is the table compared with published viscosity models.
