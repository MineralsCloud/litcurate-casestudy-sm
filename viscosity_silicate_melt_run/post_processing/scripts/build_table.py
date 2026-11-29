"""Turn a raw viscosity database.json into the compiled oxide table.

The extraction keeps formulas and printed numbers. This script does the
cleanup that used to be done by hand for the GPVisc-style sheet:

  - CaNaAlSi2O7 and other simple formulas become oxide weight percents
  - reported oxide analyses are mapped onto the twelve GPVisc columns,
    plus extra columns for other oxides that the papers actually report
  - pressure is written in GPa, with 1 atm / ambient / air stored as 0
  - temperature is written in °C as T and in kelvin as T_K
  - viscosity is written as log10(Pa·s)

Iron in a formula is counted as FeO. When a paper prints both a total-iron
value and the FeO / Fe2O3 split, the split is kept and the total is left
out of the sum. A total with no split is divided into FeO and Fe2O3 when
the paper reports the iron oxidation ratio for that sample, and otherwise
stays in the feo or fe2o3 column.

The closed and modeling tables leave out an analysis when a reported
component, such as Rb2O or a fluoride, has no oxide column and is more
than 1 percent of the sample. A value printed as a limit, such as <1370,
is left blank.

    python scripts/build_table.py sample_database.json -o sample_viscosity_table.csv
"""

from __future__ import annotations

import argparse
import json
import math
import re
import unicodedata
from pathlib import Path

OXIDE_COLUMNS = [
    "sio2",
    "tio2",
    "al2o3",
    "feo",
    "fe2o3",
    "mno",
    "mgo",
    "cao",
    "na2o",
    "k2o",
    "p2o5",
    "h2o",
    "b2o3",
    "cr2o3",
    "li2o",
    "caf2",
    "bao",
    "sro",
    "zro2",
    "nio",
    "co2",
    "so3",
    "pbo",
    "zno",
]
EXTRA_OXIDE_MW = {
    "b2o3": 69.6202,
    "cr2o3": 151.9904,
    "li2o": 29.8814,
    "caf2": 78.0748,
    "bao": 153.3264,
    "sro": 103.6194,
    "zro2": 123.2228,
    "nio": 74.6928,
    "co2": 44.0095,
    "so3": 80.0632,
    "pbo": 223.1994,
    "zno": 81.3794,
}

# Cation -> (column, cations in the oxide formula, molecular weight).
# Formula iron is FeO. Fe2O3 is reached only from a reported Fe2O3 analysis.
CATION_OXIDE = {
    "Si": ("sio2", 1, 60.0843),
    "Ti": ("tio2", 1, 79.8658),
    "Al": ("al2o3", 2, 101.9613),
    "Fe": ("feo", 1, 71.8444),
    "Mn": ("mno", 1, 70.9374),
    "Mg": ("mgo", 1, 40.3044),
    "Ca": ("cao", 1, 56.0774),
    "Na": ("na2o", 2, 61.9789),
    "K": ("k2o", 2, 94.1960),
    "P": ("p2o5", 2, 141.9445),
    "H": ("h2o", 2, 18.0153),
}
OXYGEN_PER_CATION = {
    "Si": 2.0,
    "Ti": 2.0,
    "Al": 1.5,
    "Fe": 1.0,
    "Mn": 1.0,
    "Mg": 1.0,
    "Ca": 1.0,
    "Na": 0.5,
    "K": 0.5,
    "P": 2.5,
    "H": 0.5,
}
OXIDE_MW = {column: mw for column, _, mw in CATION_OXIDE.values()}
OXIDE_MW["fe2o3"] = 159.6882
OXIDE_MW.update(EXTRA_OXIDE_MW)

COLUMNS = ["doi", "name", *OXIDE_COLUMNS, "sum", "P", "T", "T_K", "viscosity", "notes"]
GPVISC_OXIDES = OXIDE_COLUMNS[:12]
GPVISC_COLUMNS = ["doi", "name", *GPVISC_OXIDES, "P", "T", "T_K", "viscosity"]
COLUMN_HEADERS = {
    "doi": "DOI",
    "name": "sample",
    "sio2": "SiO2 (wt%)",
    "tio2": "TiO2 (wt%)",
    "al2o3": "Al2O3 (wt%)",
    "feo": "FeO (wt%)",
    "fe2o3": "Fe2O3 (wt%)",
    "mno": "MnO (wt%)",
    "mgo": "MgO (wt%)",
    "cao": "CaO (wt%)",
    "na2o": "Na2O (wt%)",
    "k2o": "K2O (wt%)",
    "p2o5": "P2O5 (wt%)",
    "h2o": "H2O (wt%)",
    "b2o3": "B2O3 (wt%)",
    "cr2o3": "Cr2O3 (wt%)",
    "li2o": "Li2O (wt%)",
    "caf2": "CaF2 (wt%)",
    "bao": "BaO (wt%)",
    "sro": "SrO (wt%)",
    "zro2": "ZrO2 (wt%)",
    "nio": "NiO (wt%)",
    "co2": "CO2 (wt%)",
    "so3": "SO3 (wt%)",
    "pbo": "PbO (wt%)",
    "zno": "ZnO (wt%)",
    "sum": "oxide sum (wt%)",
    "P": "P (GPa)",
    "T": "T (°C)",
    "T_K": "T (K)",
    "viscosity": "log10 viscosity (Pa·s)",
    "notes": "notes",
}


def compile_database(payload: dict) -> list[dict]:
    rows = []
    for paper in payload.get("papers") or []:
        doi = _doi(paper)
        envelope = paper.get("viscosity_reported") or {}
        body = envelope.get("payload") if isinstance(envelope, dict) else None
        if not isinstance(body, dict):
            body = envelope if isinstance(envelope, dict) else {}
        usable, ambiguous = _sample_analyses(body)
        sample_ferric = _sample_ferric(body)
        for entry in body.get("viscosity_entries") or []:
            filled, how = _fill_composition(entry, usable, ambiguous)
            row = _compile_entry(filled, doi, sample_ferric)
            if how:
                how_sentence = _sentence(how)
                row["notes"] = f"{how_sentence} {row['notes']}".strip() if row["notes"] else how_sentence
            rows.append(row)
    return rows


def _sample_analyses(body: dict) -> tuple[dict[str, dict], set[str]]:
    """One oxide list per sample, taken from compositions or from a viscosity row."""
    grouped: dict[str, dict[tuple, dict]] = {}
    sources = list(body.get("compositions") or [])
    for entry in body.get("viscosity_entries") or []:
        if entry.get("composition_components"):
            sources.append(entry)
    for source in sources:
        sample = str(source.get("sample") or "").strip()
        components = source.get("composition_components") or []
        if not sample or not components:
            continue
        signature = _oxide_signature(components)
        grouped.setdefault(sample, {})
        grouped[sample].setdefault(signature, source)
    usable: dict[str, dict] = {}
    ambiguous: set[str] = set()
    for sample, variants in grouped.items():
        oxide_keys = [key for key in variants if key]
        if len(oxide_keys) > 1:
            ambiguous.add(sample)
            continue
        if len(oxide_keys) == 1:
            usable[sample] = variants[oxide_keys[0]]
            continue
        usable[sample] = next(iter(variants.values()))
    return usable, ambiguous


def _oxide_signature(components: list) -> tuple:
    pairs = []
    for component in components:
        column = _oxide_column(str(component.get("component") or ""))
        number = _number(component.get("value"))
        if column is None or number is None:
            continue
        pairs.append((column, round(number, 4)))
    return tuple(sorted(pairs))


def _plain_label(label: str) -> str:
    """Turn a printed component name into words, without sigma, caret, or percent signs."""
    if label is None:
        return "that value"
    text = unicodedata.normalize("NFKC", str(label)).strip()
    if not text:
        return "that value"
    total = bool(re.match(r"^[Σ∑σς]", text)) or bool(
        re.search(r"(?:\((?:t|tot|total)\)|_(?:t|tot|total))$", text, flags=re.I)
    )
    calculated = bool(re.search(r"\^\(?a\)?$", text, flags=re.I))
    text = re.sub(r"^[Σ∑σς]+", "", text)
    text = re.sub(r"(?:\((?:t|tot|total)\)|_(?:t|tot|total))$", "", text, flags=re.I)
    text = re.sub(r"\^\(?a\)?$", "", text, flags=re.I)
    text = text.replace("^", " ").replace("*", " ").replace("%", " ").replace("/", " to ")
    text = text.replace("+", " plus ")
    text = re.sub(r"[^A-Za-z0-9 .+-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .-")
    if not text:
        return "that value"
    if total and not text.lower().startswith("total"):
        text = f"total {text}"
    if calculated and not text.lower().startswith("calculated"):
        text = f"calculated {text}"
    return text


def _listed(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    if text[0].isalpha():
        text = text[0].upper() + text[1:]
    if not text.endswith("."):
        text += "."
    return text


def _fill_composition(entry: dict, usable: dict[str, dict], ambiguous: set[str]) -> tuple[dict, str]:
    if entry.get("composition_components"):
        return entry, ""
    sample = str(entry.get("sample") or "").strip()
    if not sample:
        return entry, ""
    if sample in ambiguous:
        return entry, "This sample has more than one oxide analysis, so none was copied"
    source = usable.get(sample)
    if not source:
        return entry, ""
    filled = dict(entry)
    filled["composition_components"] = source.get("composition_components")
    if not filled.get("composition_unit") and source.get("composition_unit"):
        filled["composition_unit"] = source.get("composition_unit")
    if not filled.get("composition_basis") and source.get("composition_basis"):
        filled["composition_basis"] = source.get("composition_basis")
    return filled, "Oxides were copied from the sample analysis"


def _compile_entry(entry: dict, doi: str, sample_ferric: dict[str, set[float]] | None = None) -> dict:
    notes: list[str] = []
    flags: dict = {"ferric": _ferric_for_entry(entry, sample_ferric or {}, notes)}
    oxides, how = _oxides(entry, notes, flags)
    row = {column: None for column in COLUMNS}
    # Not written to the tables. It decides which rows the derived tables keep.
    row["_complete"] = not flags.get("incomplete", False)
    row["doi"] = doi
    row["name"] = entry.get("sample") or entry.get("melt") or entry.get("composition") or ""
    for column in OXIDE_COLUMNS:
        value = oxides.get(column) if oxides is not None else None
        row[column] = round(value, 2) if value is not None else None
    reported = [row[column] for column in OXIDE_COLUMNS if row[column] is not None]
    row["sum"] = round(sum(reported), 2) if reported else None
    row["P"] = _pressure_gpa(entry.get("P"), entry.get("P_unit"), notes)
    row["T"] = _temperature_c(entry.get("T"), entry.get("T_unit"), notes)
    row["T_K"] = round(row["T"] + 273.15, 2) if row["T"] is not None else None
    row["viscosity"] = _log10_pa_s(
        entry.get("viscosity"),
        entry.get("viscosity_unit"),
        entry.get("viscosity_scale"),
        notes,
    )
    if how:
        notes.insert(0, how)
    row["notes"] = " ".join(_sentence(note) for note in notes if note)
    return row


_IRON_STATE = r"fe\(?(3\+|iii|2\+|ii)\)?"
_IRON_RATIO = re.compile(
    _IRON_STATE + r"/(?:" + _IRON_STATE + r"|(?:sum|total|t-?)fe|fe_?-?\(?t(?:ot(?:al)?)?\)?(?![a-z]))"
)


def _ferric_fraction(label, value) -> float | None:
    """Read Fe3+ / total Fe from a printed iron oxidation ratio, or None."""
    text = unicodedata.normalize("NFKC", str(label or "")).lower()
    for mark in ("σ", "ς", "∑"):
        text = text.replace(mark, "sum")
    text = re.sub(r"[\s$^{}\\]", "", text)
    match = _IRON_RATIO.search(text)
    number = _number(value)
    if not match or number is None or number < 0:
        return None
    top = "3" if match.group(1) in {"3+", "iii"} else "2"
    bottom = match.group(2)
    if bottom is not None:
        # One oxidation state over the other.
        if (bottom in {"3+", "iii"}) == (top == "3"):
            return None
        ferric_to_ferrous = number if top == "3" else (1.0 / number if number > 0 else None)
        if ferric_to_ferrous is None:
            return 1.0
        return ferric_to_ferrous / (1.0 + ferric_to_ferrous)
    if number > 1.0 or "%" in str(value):
        number /= 100.0
    if not 0.0 <= number <= 1.0:
        return None
    return number if top == "3" else 1.0 - number


def _entry_ferric(entry: dict) -> list[float]:
    found = []
    for component in entry.get("composition_components") or []:
        fraction = _ferric_fraction(component.get("component"), component.get("value"))
        if fraction is not None:
            found.append(fraction)
    extra = entry.get("extra_info")
    if isinstance(extra, dict):
        for key, value in extra.items():
            fraction = _ferric_fraction(key, value)
            if fraction is not None:
                found.append(fraction)
    return found


def _sample_ferric(body: dict) -> dict[str, set[float]]:
    """Iron oxidation ratios printed for each sample anywhere in the paper."""
    by_sample: dict[str, set[float]] = {}
    for source in [*(body.get("compositions") or []), *(body.get("viscosity_entries") or [])]:
        sample = str(source.get("sample") or "").strip()
        if not sample:
            continue
        for fraction in _entry_ferric(source):
            by_sample.setdefault(sample, set()).add(round(fraction, 3))
    return by_sample


def _ferric_for_entry(entry: dict, sample_ferric: dict[str, set[float]], notes: list[str]) -> float | None:
    """The ratio for this row: its own, or the single ratio printed for its sample."""
    own = _entry_ferric(entry)
    if not own:
        own = sorted(sample_ferric.get(str(entry.get("sample") or "").strip(), ()))
    if not own:
        return None
    if max(own) - min(own) > 0.1:
        notes.append("more than one iron oxidation ratio was reported, so total iron was not divided")
        return None
    return own[0]


def _split_iron(
    parsed: list[tuple[str, float, str, str, bool]],
    ferric: float | None,
    notes: list[str],
    only_iron_value: bool,
) -> list[tuple[str, float, str, str, bool]]:
    """Divide total iron into FeO and Fe2O3 with the reported ratio.

    The value must be all of the iron: either it is labelled as a total, or
    it is the only iron value in the analysis. A plain FeO printed beside a
    total is the ferrous part alone and is left as it is.
    """
    iron = [item for item in parsed if item[0] in {"feo", "fe2o3"}]
    if ferric is None or len(iron) != 1:
        return parsed
    column, value, kind, label, _plain = iron[0]
    if not (only_iron_value or _is_total_iron(label)):
        return parsed
    feo_mw, fe2o3_mw = OXIDE_MW["feo"], OXIDE_MW["fe2o3"]
    if kind == "mol":
        iron_atoms = value if column == "feo" else 2.0 * value
        feo, fe2o3 = iron_atoms * (1.0 - ferric), iron_atoms * ferric / 2.0
    else:
        as_feo = value if column == "feo" else value * 2.0 * feo_mw / fe2o3_mw
        feo, fe2o3 = as_feo * (1.0 - ferric), as_feo * ferric * fe2o3_mw / (2.0 * feo_mw)
    notes.append(
        f"total iron was divided into FeO and Fe2O3 with the reported Fe3+ to total Fe ratio of {ferric:.2f}"
    )
    other = [item for item in parsed if item[0] not in {"feo", "fe2o3"}]
    return [*other, ("feo", feo, kind, label, False), ("fe2o3", fe2o3, kind, label, False)]


def _is_sum_label(label: str) -> bool:
    """A printed total, or loss on ignition, which is not part of the melt."""
    key = re.sub(r"[^a-zσς∑]", "", unicodedata.normalize("NFKC", label).lower())
    return key in {"total", "totals", "tot", "sum", "σ", "ς", "∑", "loi", "lossonignition"}


def _is_ratio_label(label: str) -> bool:
    """True for CaO/SiO2, Fe3+/Fetot, Mg# and similar. SiN4/3 is a formula, not a ratio."""
    text = unicodedata.normalize("NFKC", label).strip()
    if "#" in text or text.lower() in {"r", "b", "basicity"}:
        return True
    return bool(re.search(r"[A-Za-z0-9)\]+]\s*/\s*[A-Za-zΣσ∑(\[]", text))


def _unplaced_amount(component: dict, shared_unit: str) -> float | None:
    """Percent of the sample held by a component that has no oxide column."""
    label = str(component.get("component") or "")
    if _is_sum_label(label) or _is_ratio_label(label):
        return None
    value = _number(component.get("value"))
    if value is None or value <= 0:
        return None
    unit = str(component.get("unit") or shared_unit)
    low = unit.lower()
    if any(token in low for token in ("ppm", "ppb", "µg", "μg", "ratio")):
        return None
    if _amount_kind(unit) == "mol_fraction":
        value *= 100.0
    return value


def _check_complete(
    parsed: list[tuple[str, float, str, str, bool]],
    unplaced: float,
    percent_units: bool,
    notes: list[str],
    flags: dict,
) -> None:
    """Flag an analysis that is missing part of the sample.

    A component with no oxide column leaves the placed oxides short. On a
    mole basis the rest would then be rescaled to 100 and look complete.
    The component counts as missing when adding it brings the total nearer
    to 100. A value that overshoots, such as total Fe printed beside FeO,
    repeats what is already there and is ignored.
    """
    kinds = {item[2] for item in parsed}
    if kinds == {"wt"}:
        placed = sum(item[1] for item in parsed)
    elif kinds == {"mol"} and percent_units:
        placed = sum(item[1] for item in parsed)
        columns = [item[0] for item in parsed if item[0] not in {"feo", "fe2o3"}]
        repeats = {columns.count(column) for column in columns}
        if len(repeats) == 1 and next(iter(repeats)) > 1:
            # Nominal and analysed values were both listed.
            placed /= next(iter(repeats))
        if 0.95 <= placed <= 1.05:
            # Fractions printed under a percent heading.
            placed *= 100.0
            unplaced *= 100.0
    else:
        return
    if unplaced > 1.0 and abs(placed + unplaced - 100.0) < abs(placed - 100.0):
        flags["incomplete"] = True
        notes.append(f"the components left out add to {unplaced:.1f} percent, so the analysis is incomplete")
    elif kinds == {"mol"} and not 95.0 <= placed <= 105.0:
        flags["incomplete"] = True
        notes.append(f"the mole percents add to {placed:.1f} and not 100, so the analysis is incomplete")


def _oxides(entry: dict, notes: list[str], flags: dict | None = None) -> tuple[dict[str, float] | None, str]:
    flags = flags if flags is not None else {}
    components = entry.get("composition_components") or []
    if components:
        return _oxides_from_components(components, entry, notes, flags)
    formula = entry.get("composition") or ""
    parsed = formula_to_oxides(str(formula))
    if parsed is None:
        if formula:
            notes.append(f"the printed composition {_plain_label(formula)} was not converted to oxides")
        return None, ""
    oxides, oxygen_note = parsed
    if oxygen_note:
        notes.append(oxygen_note)
    return oxides, "weight percent was calculated from the chemical formula"


def _binary_remainder(components: list, entry: dict, shared_unit: str, notes: list[str]) -> list:
    """Add the second oxide of a named binary when only one mole amount is printed.

    A table for the SiO2–FeO system that lists only X(SiO2) fixes FeO as the
    remainder. Without it, the single value would be rescaled to 100 wt%.
    """
    parts = [part for part in re.split(r"\s*[–—-]\s*", str(entry.get("melt") or "")) if part]
    if len(parts) != 2 or len(components) != 1:
        return components
    columns = [_oxide_column(part) for part in parts]
    if None in columns or columns[0] == columns[1]:
        return components
    only = components[0]
    column = _oxide_column(str(only.get("component") or ""))
    value = _number(only.get("value"))
    if column not in columns or value is None:
        return components
    unit = str(only.get("unit") or shared_unit)
    kind = _amount_kind(unit)
    whole = {"mol_fraction": 1.0, "mol": 100.0}.get(kind)
    # A mole percent of 1 or less is more likely a fraction with the wrong unit.
    if whole is None or not 0.0 < value < whole or (kind == "mol" and value <= 1.0):
        return components
    other = parts[1 - columns.index(column)]
    notes.append(
        f"{_plain_label(other)} was calculated as the remainder of the "
        f"{_plain_label(parts[0])} and {_plain_label(parts[1])} binary"
    )
    return [*components, {"component": other, "value": whole - value, "unit": unit}]


def _oxides_from_components(
    components: list,
    entry: dict,
    notes: list[str],
    flags: dict | None = None,
) -> tuple[dict[str, float] | None, str]:
    flags = flags if flags is not None else {}
    shared_unit = entry.get("composition_unit") or ""
    if _blank_unit_is_fraction(components, shared_unit):
        shared_unit = "mole fraction"
        notes.append("a blank unit was treated as a mole fraction")
    components = _binary_remainder(components, entry, shared_unit, notes)
    parsed: list[tuple[str, float, str, str, bool]] = []
    unplaced: dict[str, float] = {}
    percent_units = True
    for component in components:
        label = str(component.get("component") or "")
        column = _oxide_column(label)
        if column is None:
            notes.append(f"{_plain_label(component.get('component'))} has no oxide column and was left out")
            amount = _unplaced_amount(component, shared_unit)
            if amount is not None:
                # A table that lists nominal and analysed values repeats the label.
                unplaced.setdefault(label, amount)
            continue
        value = _number(component.get("value"))
        if value is None:
            notes.append(_unused_value_note(component.get("component"), component.get("value")))
            continue
        unit = str(component.get("unit") or shared_unit)
        kind = _amount_kind(unit)
        if kind == "mol_fraction":
            value *= 100.0
            kind = "mol"
        elif kind == "mol" and not re.search(r"%|percent|pct", unit, flags=re.I):
            # Moles in an arbitrary scale, such as 1 Na2O to 2 SiO2, need not add to 100.
            percent_units = False
        if kind not in {"mol", "wt"}:
            notes.append(f"the unit for {_plain_label(component.get('component'))} was not recognized, so that value was left out")
            return None, ""
        parsed.append((column, value, kind, label, _plain_iron_species(label)))
    iron_values = sum(1 for item in parsed if item[0] in {"feo", "fe2o3"})
    parsed = _resolve_iron(parsed, notes)
    _check_complete(parsed, sum(unplaced.values()), percent_units, notes, flags)
    parsed = _split_iron(parsed, flags.get("ferric"), notes, only_iron_value=iron_values == 1)
    masses: dict[str, float] = {}
    basis = "wt"
    for column, value, kind, _label, _plain in parsed:
        if kind == "mol":
            basis = "mol"
            masses[column] = masses.get(column, 0.0) + value * OXIDE_MW[column]
        else:
            masses[column] = masses.get(column, 0.0) + value
    total = sum(masses.values())
    if total <= 0:
        return None, ""
    if basis == "wt":
        if not 95.0 <= total <= 105.0:
            notes.append(f"the reported total of {total:.2f} was not rescaled to 100")
        return dict(masses), "the reported values were copied as weight percent"
    oxides = {column: 100.0 * mass / total for column, mass in masses.items()}
    return oxides, "weight percent was converted from mole percent"


def formula_to_oxides(formula: str) -> tuple[dict[str, float], str] | None:
    counts = parse_formula(formula)
    if not counts:
        return None
    unknown = [element for element in counts if element not in CATION_OXIDE and element != "O"]
    if unknown:
        return None
    masses = {}
    expected_oxygen = 0.0
    for element, count in counts.items():
        if element == "O":
            continue
        column, cations, mw = CATION_OXIDE[element]
        masses[column] = masses.get(column, 0.0) + (count / cations) * mw
        expected_oxygen += count * OXYGEN_PER_CATION[element]
    total = sum(masses.values())
    if total <= 0:
        return None
    oxides = {column: 100.0 * mass / total for column, mass in masses.items()}
    reported_oxygen = counts.get("O")
    note = ""
    if reported_oxygen is not None and abs(reported_oxygen - expected_oxygen) > 0.05:
        note = f"the formula lists {reported_oxygen:g} oxygen atoms, but the oxides account for {expected_oxygen:g}"
    return oxides, note


def parse_formula(formula: str) -> dict[str, float] | None:
    text = _plain_formula(formula)
    if not text or any(char in text for char in ",/+"):
        return None
    try:
        counts, index = _parse_group(text, 0, "")
    except ValueError:
        return None
    if index != len(text) or not counts:
        return None
    return counts


def _parse_group(text: str, index: int, stop: str) -> tuple[dict[str, float], int]:
    counts: dict[str, float] = {}
    while index < len(text) and text[index] not in stop:
        if text[index] == "(":
            inner, index = _parse_group(text, index + 1, ")")
            if index >= len(text) or text[index] != ")":
                raise ValueError(text)
            number, index = _parse_number(text, index + 1)
            _add(counts, inner, number)
        elif text[index].isupper():
            element = text[index]
            index += 1
            if index < len(text) and text[index].islower():
                element += text[index]
                index += 1
            number, index = _parse_number(text, index)
            counts[element] = counts.get(element, 0.0) + number
        else:
            raise ValueError(text)
    return counts, index


def _parse_number(text: str, index: int) -> tuple[float, int]:
    start = index
    while index < len(text) and (text[index].isdigit() or text[index] == "."):
        index += 1
    if start == index:
        return 1.0, index
    return float(text[start:index]), index


def _add(total: dict[str, float], part: dict[str, float], factor: float) -> None:
    for element, count in part.items():
        total[element] = total.get(element, 0.0) + count * factor


def _plain_formula(formula: str) -> str:
    text = unicodedata.normalize("NFKC", formula).strip()
    text = text.replace(" ", "").replace("·", "")
    subscripts = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
    return text.translate(subscripts)


def _oxide_column(label: str) -> str | None:
    text = _plain_formula(label)
    text = re.sub(r"^(?:Σ|∑|σ|ς)", "", text)
    text = re.sub(r"\([^)]*\)", "", text)
    text = text.replace("^", "")
    if text.lower().startswith("x_"):
        text = text[2:]
    key = _plain_formula(text).lower().replace("*", "").replace("_", "")
    # Si02 / Na20 / A12O3 are the usual OCR of SiO2 / Na2O / Al2O3.
    key = key.replace("0", "o")
    aliases = {
        "sio2": "sio2",
        "tio2": "tio2",
        "al2o3": "al2o3",
        "a12o3": "al2o3",
        "a12oa": "al2o3",
        "feo": "feo",
        "feot": "feo",
        "feoa": "feo",
        "feto": "feo",
        "fe2o3": "fe2o3",
        "fe2o3t": "fe2o3",
        "fe2o3tot": "fe2o3",
        "fe2o3total": "fe2o3",
        "fe2o3a": "fe2o3",
        "fe2oa": "fe2o3",
        "mno": "mno",
        "mgo": "mgo",
        "cao": "cao",
        "na2o": "na2o",
        "k2o": "k2o",
        "p2o5": "p2o5",
        "h2o": "h2o",
        "h2o+": "h2o",
        "h2o-": "h2o",
        "h2ot": "h2o",
        "h2ototal": "h2o",
        "feotot": "feo",
        "feototal": "feo",
        "b2o3": "b2o3",
        "b2oa": "b2o3",
        "cr2o3": "cr2o3",
        "li2o": "li2o",
        "caf2": "caf2",
        "bao": "bao",
        "sro": "sro",
        "zro2": "zro2",
        "nio": "nio",
        "co2": "co2",
        "so3": "so3",
        "pbo": "pbo",
        "zno": "zno",
    }
    return aliases.get(key)


def _is_total_iron(label: str) -> bool:
    """True when the label is all of the iron, not the FeO or Fe2O3 part."""
    text = _plain_formula(label).lower().replace(" ", "")
    if text.startswith(("σ", "ς", "∑", "sigma")):
        return True
    if re.search(r"\((?:t|tot|total)\)", text):
        return True
    bare = re.sub(r"\([^)]*\)", "", text)
    bare = bare.replace("^", "").replace("_", "").replace("*", "").replace("0", "o")
    return bare in {"feot", "feotot", "feototal", "feto", "fetot", "fe2o3t", "fe2o3tot", "fe2o3total"}


def _plain_iron_species(label: str) -> bool:
    """True for a printed FeO or Fe2O3 that is not a total and not a calculated alias."""
    if _is_total_iron(label) or "^" in label or "*" in label:
        return False
    text = re.sub(r"\([^)]*\)", "", _plain_formula(label))
    key = text.lower().replace("_", "").replace("0", "o")
    return key in {"feo", "fe2o3"}


def _resolve_iron(
    parsed: list[tuple[str, float, str, str, bool]],
    notes: list[str],
) -> list[tuple[str, float, str, str, bool]]:
    """Keep one iron value per column.

    A complete FeO and Fe2O3 split replaces a total-iron number. A printed
    FeO is kept ahead of a calculated FeO^a. A total with no split is kept,
    and a lone FeO or Fe2O3 beside that total is left out so the iron is
    not added twice.
    """
    other = [item for item in parsed if item[0] not in {"feo", "fe2o3"}]
    iron = [item for item in parsed if item[0] in {"feo", "fe2o3"}]
    if not iron:
        return parsed
    species = [item for item in iron if not _is_total_iron(item[3])]
    totals = [item for item in iron if _is_total_iron(item[3])]
    chosen: list[tuple[str, float, str, str, bool]] = []
    if {item[0] for item in species} == {"feo", "fe2o3"}:
        for column in ("feo", "fe2o3"):
            group = [item for item in species if item[0] == column]
            plain = [item for item in group if item[4]]
            pick = (plain or group)[0]
            chosen.append(pick)
            skipped = [_plain_label(item[3]) for item in group if item is not pick]
            if skipped:
                verb = "was" if len(skipped) == 1 else "were"
                notes.append(f"{_plain_label(pick[3])} was kept and {_listed(skipped)} {verb} left out")
        if totals:
            notes.append("total iron was left out, and FeO and Fe2O3 were kept")
    elif totals:
        for column in ("feo", "fe2o3"):
            group = [item for item in totals if item[0] == column]
            if group:
                chosen.append(group[0])
        if species:
            notes.append("the separate iron values were left out, and total iron was kept")
    else:
        for column in ("feo", "fe2o3"):
            group = [item for item in species if item[0] == column]
            if not group:
                continue
            plain = [item for item in group if item[4]]
            kept = (plain or group)[0]
            chosen.append(kept)
            if not kept[4]:
                column_name = "FeO" if column == "feo" else "Fe2O3"
                notes.insert(0, f"{_plain_label(kept[3])} was stored in the {column_name} column")
    return other + chosen


def _blank_unit_is_fraction(components: list, shared_unit: str) -> bool:
    """A unitless analysis that sums to 1 is a mole fraction, not weight percent."""
    if str(shared_unit or "").strip():
        return False
    numbers = []
    for component in components:
        if _oxide_column(str(component.get("component") or "")) is None:
            continue
        number = _number(component.get("value"))
        if number is None:
            continue
        numbers.append(number)
    if len(numbers) < 2 or any(number < 0 or number > 1 for number in numbers):
        return False
    return 0.95 <= sum(numbers) <= 1.05


def _amount_kind(unit: str) -> str:
    key = unit.lower().replace(".", "").replace(" ", "").replace("·", "")
    key = key.replace("мас", "mass")
    if key in {"eq%", "at%", "atom%", "atomic%"}:
        return ""
    if "fraction" in key and "%" in key:
        return "mol"
    if "molefraction" in key or key in {"molfraction", "molefrac"}:
        return "mol_fraction"
    if key in {"%", "percent"} or key in {"wt%", "weight%", "mass%", "wtpercent", "wt", "wtpct", "wt-%"}:
        return "wt"
    if "wt%" in key or "mass%" in key or "weight%" in key:
        return "wt"
    if any(token in key for token in ("mol%", "mole%", "molar%", "molpercent")):
        return "mol"
    if key in {"", "weightpercent"}:
        return "wt"
    if "wt" in key or "weight" in key or "mass" in key:
        return "wt"
    if "mol" in key:
        return "mol"
    return ""


def _pressure_gpa(value, unit, notes: list[str]) -> float | None:
    if isinstance(value, str) and value.strip().lower() in {
        "ambient",
        "ambient pressure",
        "atmospheric",
        "atmospheric pressure",
        "1 atm",
        "1atm",
        "one atmosphere",
        "room pressure",
        "in air",
        "in air atmosphere",
        "air",
        "argon",
        "zero",
        "zero pressure",
        "tekanan atmosfer",
    }:
        return 0.0
    if _is_span(value):
        notes.append("pressure was a range and was left blank")
        return None
    if _is_limit(value):
        notes.append("pressure was given as a limit and was left blank")
        return None
    number = _number(value, grouped=True)
    if number is None:
        return None
    if number < 0:
        notes.append("pressure was negative and was left blank")
        return None
    key = str(unit or "").lower().replace(" ", "")
    factors = {
        "gpa": 1.0,
        "mpa": 0.001,
        "kpa": 1e-6,
        "kbar": 0.1,
        "bar": 1e-4,
        "bars": 1e-4,
        "atm": 0.000101325,
        "pa": 1e-9,
    }
    if key in {"", "gpa"} and number == 0:
        return 0.0
    if key not in factors:
        notes.append("the pressure unit was not recognized, so pressure was left blank")
        return None
    gpa = number * factors[key]
    if key == "atm" or gpa < 5e-4:
        return 0.0
    return round(gpa, 2)


def _temperature_c(value, unit, notes: list[str]) -> float | None:
    if _is_span(value):
        notes.append("temperature was a range and was left blank")
        return None
    if _is_limit(value):
        notes.append("temperature was given as a limit and was left blank")
        return None
    number = _number(value, grouped=True)
    if number is None:
        return None
    key = str(unit or "").replace("℃", "C").replace("С", "C").replace("с", "C")
    for mark in ("°", "˚", "◦", "º", "∘"):
        key = key.replace(mark, "")
    key = key.lower().replace(" ", "")
    if "k" in key and "c" in key:
        notes.append("the temperature unit was not recognized, so temperature was left blank")
        return None
    # "8C" is the Marker OCR of "°C" (the degree sign is read as 8).
    if key in {"c", "oc", "degc", "celsius", "8c"}:
        return round(number, 2)
    if key in {"k", "kelvin"}:
        return round(number - 273.15, 2)
    notes.append("the temperature unit was not recognized, so temperature was left blank")
    return None


def _log10_pa_s(value, unit, scale, notes: list[str]) -> float | None:
    if _is_span(value):
        notes.append("viscosity was a range and was left blank")
        return None
    if _is_limit(value):
        notes.append("viscosity was given as a limit and was left blank")
        return None
    number = _power_of_ten(value) if scale == "linear" else None
    if number is None and isinstance(value, str) and ("^" in value or "**" in value):
        notes.append("viscosity was not a single power of ten and was left blank")
        return None
    if number is None:
        number = _number(value, grouped=True)
    if number is None or number <= 0 and scale == "linear":
        if number is not None and number <= 0:
            notes.append("the linear viscosity was not positive and was left blank")
        return None
    factor = _viscosity_factor(unit)
    if factor is None:
        notes.append("the viscosity unit was not recognized, so viscosity was left blank")
        return None
    if scale == "linear":
        return round(math.log10(number * factor), 2)
    if scale == "log10":
        # log10(unit) = log10(Pa·s) - log10(factor) when factor converts unit -> Pa·s.
        return round(number + math.log10(factor), 2)
    if scale == "ln":
        return round(number / math.log(10) + math.log10(factor), 2)
    notes.append("the viscosity scale was not recognized, so viscosity was left blank")
    return None


def _viscosity_factor(unit) -> float | None:
    """Multiply a printed viscosity by this to get Pa·s. None means leave it blank."""
    text = unicodedata.normalize("NFKC", str(unit or "")).strip().lower()
    text = text.replace("−", "-").replace("–", "-").replace("—", "-")
    compact = re.sub(r"[\s·⋅・•∙.]", "", text)
    if re.search(r"(?:s-1|s⁻¹|sec-1)$", compact):
        return None
    if compact in {"pa/s", "pas/s", "g/cmdet", "gcmdet"}:
        return None
    text = re.sub(r"^log\s*10\s+", "", text).strip()
    multiplier = 1.0
    prefix = re.match(
        r"^(?:[×x*]\s*)?10\s*(?:\^|\*\*)?\s*([+-]?\d+|[²³])\s*(.*)$",
        text,
    )
    if prefix:
        exponent = prefix.group(1).translate(str.maketrans("²³", "23"))
        multiplier = 10 ** int(exponent)
        text = prefix.group(2).strip()
    key = text
    for char in " ·⋅・•∙.×*_-/":
        key = key.replace(char, "")
    key = key.replace("пас", "pas").replace("п", "p")
    factors = {
        "pas": 1.0,
        "pascalseconds": 1.0,
        "passec": 1.0,
        "pasec": 1.0,
        "nsm2": 1.0,
        "kgms": 1.0,
        "dpas": 0.1,
        "mpas": 0.001,
        "poise": 0.1,
        "poises": 0.1,
        "p": 0.1,
        "cp": 0.001,
        "centipoise": 0.001,
    }
    base = factors.get(key)
    if base is None:
        return None
    return multiplier * base


def _is_span(value) -> bool:
    """True when the printed value is a range rather than one number."""
    if not isinstance(value, str):
        return False
    text = value.replace("−", "-").replace("–", "-").replace("—", "-")
    if re.search(r"\d\s+to\s+\d", text, re.IGNORECASE):
        return True
    if "^" in text or "**" in text:
        return False
    return bool(re.search(r"\d+(?:\.\d+)?\s*-\s*\d", text))


def _is_limit(value) -> bool:
    """True for a printed bound such as <1370, which is not a measured value."""
    return isinstance(value, str) and value.strip()[:1] in {"<", ">", "≤", "≥"}


def _unused_value_note(label, value) -> str:
    """Explain a printed component that was recognized but not stored."""
    name = _plain_label(label)
    text = str(value or "").strip().lower()
    if re.search(r"not\s*det|n\.?\s*d\.?|undetermined|not\s+determined", text):
        reason = "was not determined and was left out"
    else:
        reason = "was not a number and was left out"
    return f"the printed {name} entry {reason}"


def _number(value, grouped: bool = False) -> float | None:
    """Read the leading number of a printed value.

    A comma followed by one or two digits, or any comma after a lone zero,
    is a decimal comma. With grouped=True, thousands separators are removed
    first; this is used for temperature, pressure, and viscosity, where a
    paper may print 1 790 or 1,400. Oxide amounts are read without it, so a
    decimal comma with three digits is never taken for a thousands group.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        return float(value)
    text = str(value).strip().replace("−", "-").replace("–", "-").replace("—", "-")
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    if re.fullmatch(r"[<>]?\s*[+-]?(?:\d+,\d{1,2}|0,\d+)", text):
        text = text.replace(",", ".")
    elif grouped:
        text = _without_thousands_separators(text)
    match = re.match(r"^[<>]?\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", text)
    if not match:
        return None
    return float(match.group(1))


# One to three digits, then groups of exactly three digits that all use the
# same separator: a space (1 790), a comma (1,400), or a period when a decimal
# comma follows (3.090,30).
_THOUSANDS = re.compile(
    r"^([<>]?\s*[+-]?)([1-9]\d{0,2})"
    r"((?:[ \u00a0\u2009\u202f]\d{3})+|(?:,\d{3})+|(?:\.\d{3})+(?=,\d))(?!\d)"
)


def _without_thousands_separators(text: str) -> str:
    match = _THOUSANDS.match(text)
    if not match:
        return text
    lead, head, groups = match.groups()
    rest = text[match.end():]
    if groups.startswith("."):
        rest = "." + rest[1:]
    return lead + head + re.sub(r"\D", "", groups) + rest


def _power_of_ten(value) -> float | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("−", "-").replace("–", "-").replace("—", "-")
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    match = re.match(r"^[<>]?\s*10\s*(?:\^|\*\*)\s*([+-]?\d+(?:\.\d+)?)$", text)
    if not match:
        return None
    return 10 ** float(match.group(1))


def _doi(paper: dict) -> str:
    source = paper.get("source") or {}
    body = source.get("payload") if isinstance(source, dict) else None
    if isinstance(body, dict) and body.get("doi"):
        return str(body["doi"])
    return str(paper.get("paper_id") or "")


def gpvisc_rows(rows: list[dict]) -> list[dict]:
    """Rows a twelve-oxide model can use.

    The twelve reported oxides already sum to 95–105, extra oxides add at
    most 1 wt%, and pressure, temperature, and viscosity are all numbers.
    Blank oxide cells become 0.0.
    """
    extras = OXIDE_COLUMNS[12:]
    kept = []
    for row in rows:
        if row.get("viscosity") is None or row.get("T") is None or row.get("P") is None:
            continue
        if not row.get("_complete", True):
            continue
        reported = [row[column] for column in GPVISC_OXIDES if row[column] is not None]
        if not reported or not 95.0 <= sum(reported) <= 105.0:
            continue
        extra = sum(row[column] for column in extras if row[column] is not None)
        if extra > 1.0:
            continue
        out = {column: row.get(column) for column in ("doi", "name", "P", "T", "T_K", "viscosity")}
        for column in GPVISC_OXIDES:
            out[column] = 0.0 if row[column] is None else row[column]
        kept.append(out)
    return kept


def closed_composition_rows(rows: list[dict], require_conditions: bool = False) -> list[dict]:
    """Keep complete analyses whose total across every reported oxide is 95–105.

    An analysis is left out when a reported component could not be placed
    in an oxide column. With require_conditions, a row also needs numeric
    pressure, temperature, and viscosity.

    Once an analysis closes, an unreported oxide is represented as 0.0 in
    the dense output. The archive remains unchanged and retains blanks.
    """
    kept = []
    for row in rows:
        total = row.get("sum")
        if total is None or not 95.0 <= total <= 105.0:
            continue
        if not row.get("_complete", True):
            continue
        if require_conditions and any(row.get(column) is None for column in ("P", "T", "viscosity")):
            continue
        out = dict(row)
        for column in OXIDE_COLUMNS:
            if out.get(column) is None:
                out[column] = 0.0
        kept.append(out)
    return kept


def drop_repeated_measurements(rows: list[dict]) -> list[dict]:
    """Keep one row for each composition, pressure, temperature, and viscosity.

    The same melt at another temperature stays. A repeated copy in the same
    paper or in a later citation is dropped. The first row is kept.
    """
    seen: set[tuple] = set()
    kept = []
    for row in rows:
        key = tuple(row.get(column) for column in (*OXIDE_COLUMNS, "P", "T", "viscosity"))
        if key in seen:
            continue
        seen.add(key)
        kept.append(row)
    return kept


def write_table(rows: list[dict], path: Path, columns: list[str] | None = None) -> None:
    import pandas as pd

    frame = pd.DataFrame(rows, columns=columns or COLUMNS)
    frame = frame.rename(columns=COLUMN_HEADERS)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".xlsx":
        frame.to_excel(path, index=False)
    else:
        frame.to_csv(path, index=False, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile raw viscosity JSON to the oxide table.")
    parser.add_argument("database", type=Path, help="database.json from the viscosity export")
    parser.add_argument("-o", "--output", type=Path, required=True, help="csv or xlsx path")
    parser.add_argument("--gpvisc", type=Path, help="twelve-oxide csv with blanks filled as 0")
    parser.add_argument("--closed", type=Path, help="all-oxide csv restricted only to sum 95–105")
    parser.add_argument("--model", type=Path, help="closed all-oxide csv with numeric P, T, and viscosity")
    args = parser.parse_args()
    payload = json.loads(args.database.read_text(encoding="utf-8"))
    rows = compile_database(payload)
    write_table(rows, args.output)
    print(f"Wrote {len(rows)} rows to {args.output}")
    if args.gpvisc:
        model = gpvisc_rows(rows)
        write_table(model, args.gpvisc, GPVISC_COLUMNS)
        print(f"Wrote {len(model)} rows to {args.gpvisc}")
    if args.closed:
        closed = closed_composition_rows(rows)
        write_table(closed, args.closed)
        print(f"Wrote {len(closed)} rows to {args.closed}")
    if args.model:
        model = drop_repeated_measurements(closed_composition_rows(rows, require_conditions=True))
        write_table(model, args.model)
        print(f"Wrote {len(model)} rows to {args.model}")


if __name__ == "__main__":
    main()
