"""
Build database.xlsx from a LitCurate export (database.json).

Applies the alias tables in ../ALIAS, parses the leading number from reported
values, and converts V0 to cm3/mol and K0 to GPa from the declared units.

    python post_processing_for_review/scripts/build_table.py --database path/to/database.json
"""

import argparse
import json
import math
import re
import unicodedata
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ALIAS_DIR = HERE.parent / "ALIAS"
DEFAULT_OUT = HERE.parent / "database.xlsx"

NA_A3 = 0.602214076      # N_A * 1e-24: A^3 per formula unit -> cm3/mol
BOHR3 = 0.148184711      # bohr^3 -> A^3

K0_TO_GPA = {"GPa": 1.0, "kbar": 0.1, "Mbar": 100.0, "TPa": 1000.0}

# ambient molar volumes (cm3/mol) used to pick Z for unit-cell volumes
V0_GUIDE = {
    "Bridgmanite": 24.45, "Post-perovskite": 24.60, "Periclase": 11.25,
    "Ferropericlase": 11.6, "Wüstite": 12.25, "Davemaoite": 27.45,
    "Stishovite": 14.02, "Post-stishovite (CaCl₂-type)": 14.0, "Seifertite": 13.7,
    "Akimotoite": 26.35, "Magnesite": 28.0, "Phase D": 42.5, "Corundum": 25.6,
    "Liebermannite": 59.0, "CF": 37.0, "Superhydrous phase B": 52.0,
}
V0_TOL = 0.15
Z_TRIED = (1, 2, 3, 4, 6, 8)

CALC_WORDS = ("dft", "ab initio", "ab-initio", "first-principles", "first principles",
              "molecular dynamics", "dmft", "calculation", "simulation", "theoretical",
              "lda", "gga", "pbe", "computational")
EXPT_WORDS = ("xrd", "x-ray", "diffraction", "dac", "diamond", "anvil", "brillouin",
              "ultrasonic", "shock", "experiment", "synchrotron", "compression", "piston")

COLUMNS = [
    "doi", "title", "year", "phase", "composition", "structure", "sample",
    "eos_model", "method", "method_reported", "origin",
    "Reported V0", "Reported V0_unit", "Reported V0_basis", "Reported V0_determination",
    "V0(cm3/mol)",
    "Reported K0", "Reported K0_unit", "Reported K0_type", "Reported K0_determination",
    "K0(GPa)",
    "Reported Kp", "Reported Kp_determination",
    "T_ref", "T_ref_unit", "P_ref", "P_ref_unit",
    "confidence", "evidence", "extra_info",
]

def blank(v):
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return isinstance(v, str) and v.strip().lower() in ("", "nan", "none")


def squash(s):
    s = unicodedata.normalize("NFKC", str(s)).casefold().strip()
    s = s.replace("ü", "u").replace("ö", "o").replace("ä", "a")
    return re.sub(r"\s+", " ", s)


NUMBER = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


def first_number(v):
    if blank(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = NUMBER.search(str(v).replace("−", "-").replace(",", ""))
    return float(m.group(0)) if m else None


def no_tags(s):
    return None if blank(s) else re.sub(r"<[^>]+>", "", str(s))


def clean_doi(d):
    if blank(d):
        return None
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", str(d).strip().lower())


def or_none(v):
    return None if blank(v) else v


class Aliases:
    def __init__(self, path, section):
        data = json.loads(path.read_text(encoding="utf-8"))
        self.info = data[section]
        self.exact, self.loose = {}, {}
        for name, meta in self.info.items():
            for raw in [name, *(meta.get("aliases") or [])]:
                self.exact.setdefault(raw, name)
                self.loose.setdefault(squash(raw), name)

    def lookup(self, raw):
        if blank(raw):
            return None
        raw = str(raw).strip()
        return self.exact.get(raw) or self.loose.get(squash(raw))


class Vocab:
    def __init__(self):
        self.phases = Aliases(ALIAS_DIR / "phases.json", "phases")
        self.units = Aliases(ALIAS_DIR / "units.json", "units")
        self.structures = Aliases(ALIAS_DIR / "structures.json", "structures")
        self.eos_models = Aliases(ALIAS_DIR / "eos_models.json", "eos_models")
        self.methods = Aliases(ALIAS_DIR / "method_families.json", "methods")
        comp = json.loads((ALIAS_DIR / "compositions.json").read_text(encoding="utf-8"))
        self.formulas = {raw: canon for canon, raws in comp["formulas"].items() for raw in raws}
        self.not_a_formula = set(comp.get("not_a_formula") or [])

    def unit(self, raw, dimension):
        sym = self.units.lookup(raw)
        if sym is None or self.units.info[sym].get("dimension") != dimension:
            return None
        return sym

    def composition(self, raw):
        if blank(raw):
            return None
        raw = str(raw).strip()
        if raw in self.not_a_formula:
            return None
        return self.formulas.get(raw, raw)


def method_kind(m):
    m = "" if blank(m) else str(m).lower()
    if not m:
        return "Unspecified"
    calc = any(w in m for w in CALC_WORDS)
    expt = any(w in m for w in EXPT_WORDS)
    if calc and not expt:
        return "Computational"
    if expt:
        return "Experimental"
    return "Unspecified"


def origin_kind(o):
    o = "" if blank(o) else str(o).strip().lower()
    if o == "this_study":
        return "Source-reported"
    if o in ("cited", "citation"):
        return "Citation-reported"
    return "Unspecified"


def k0_gpa(value, unit):
    if value is None or unit not in K0_TO_GPA:
        return None
    return round(value * K0_TO_GPA[unit], 6)


def to_a3(v, unit):
    if unit == "Å^3":
        return v
    if unit == "nm^3":
        return v * 1000.0
    if unit == "a.u.^3":
        return v * BOHR3
    return None


def v0_cm3mol(value, unit, basis, phase):
    if value is None:
        return None
    guide = V0_GUIDE.get(phase or "")
    if unit == "cm^3/mol":
        # 1 J/bar = 10 cm3/mol; some papers label J/bar as cm3/mol
        if guide is not None:
            best = min((value, value * 10.0), key=lambda c: abs(c - guide))
            if abs(best - guide) / guide <= V0_TOL:
                return round(best, 6)
        return round(value, 6)
    a3 = to_a3(value, unit)
    if a3 is None:
        return None
    if str(basis or "").lower() == "molar":
        return round(a3 * NA_A3, 6)
    if guide is None:
        return None
    tries = [a3 / z * NA_A3 for z in Z_TRIED]
    tries.append(a3 * BOHR3 * NA_A3)
    best = min(tries, key=lambda c: abs(c - guide))
    if abs(best - guide) / guide <= V0_TOL:
        return round(best, 6)
    return None


def payload(envelope):
    if not isinstance(envelope, dict):
        return {}
    return envelope.get("payload", envelope) or {}


def build(db_path):
    db = json.loads(Path(db_path).read_text(encoding="utf-8"))
    vocab = Vocab()
    rows = []
    n = 0
    for paper in db["papers"]:
        src = payload(paper.get("source"))
        entries = payload(paper.get("eos_reported")).get("eos_entries") or []
        if not entries:
            continue
        doi = clean_doi(src.get("doi")) or paper["paper_id"].replace("_", "/", 1)
        year = src.get("year")
        for e in entries:
            phase = vocab.phases.lookup(e.get("phase"))
            v0_unit = vocab.unit(e.get("V0_unit"), "volume")
            k0_unit = vocab.unit(e.get("K0_unit"), "pressure")
            v0 = first_number(e.get("V0"))
            k0 = first_number(e.get("K0"))
            method = vocab.methods.lookup(e.get("method"))
            extra = e.get("extra_info")
            n += 1
            rows.append({
                "_n": n,
                "doi": doi,
                "title": no_tags(src.get("title")),
                "year": year,
                "phase": phase or "Unspecified",
                "composition": vocab.composition(e.get("composition")),
                "structure": vocab.structures.lookup(e.get("structure")),
                "sample": or_none(e.get("sample")),
                "eos_model": vocab.eos_models.lookup(e.get("eos_model")),
                "method": method_kind(method),
                "method_reported": method,
                "origin": origin_kind(e.get("origin")),
                "Reported V0": v0,
                "Reported V0_unit": v0_unit,
                "Reported V0_basis": or_none(e.get("V0_basis")),
                "Reported V0_determination": or_none(e.get("V0_determination")),
                "V0(cm3/mol)": v0_cm3mol(v0, v0_unit, e.get("V0_basis"), phase),
                "Reported K0": k0,
                "Reported K0_unit": k0_unit,
                "Reported K0_type": or_none(e.get("K0_type")),
                "Reported K0_determination": or_none(e.get("K0_determination")),
                "K0(GPa)": k0_gpa(k0, k0_unit),
                "Reported Kp": first_number(e.get("Kp")),
                "Reported Kp_determination": or_none(e.get("Kp_determination")),
                "T_ref": first_number(e.get("T_ref")),
                "T_ref_unit": vocab.unit(e.get("T_ref_unit"), "temperature"),
                "P_ref": first_number(e.get("P_ref")),
                "P_ref_unit": vocab.unit(e.get("P_ref_unit"), "pressure"),
                "confidence": e.get("confidence"),
                "evidence": e.get("evidence"),
                "extra_info": json.dumps(extra, ensure_ascii=False) if isinstance(extra, dict) and extra else None,
            })
    df = pd.DataFrame(rows)
    df = df.sort_values(["year", "doi", "_n"], kind="stable").drop(columns="_n")
    return df[COLUMNS].reset_index(drop=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--database", type=Path, required=True, help="LitCurate database.json")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    df = build(args.database)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(args.out, sheet_name="database", index=False)
    print(f"wrote {args.out}: {len(df)} entries, {df['doi'].nunique()} papers")


if __name__ == "__main__":
    main()
