"""Writes the model-fit file for the viewer from a Geotools (RLM-3D) inversion package.

Usage (plain Python, no extra packages):
    python make_fit.py <package folder> <sites .json from make_sites.py> <out .json>

Reads, from the Level 3 package layout:
    inputs/EDI_used/<site>_ObsUsed.edi             observed Z with the floored variances the run used
    outputs/responses/EDI_predicted/<site>_prd.edi final response, distortion applied
    outputs/misfit/*_MT_tab.rms                    the code's RMS per site
    outputs/misfit/*_MT_tab.Zrms                   the code's RMS per site and period
    outputs/misfit/*_tab.log                       nRMS per iteration
    outputs/misfit/*.log                           error floors

A package from a result packet (RLM-3D v3) has other names for the same things, and is read too:
    inputs/EDI_input/<site>.edi                    observed Z with the observed variances; the error
                                                   floors are applied here (see floored_variances)
    outputs/misfit/*_MT_site_rms.csv               the code's RMS per site
    outputs/misfit/*_MT_site_freq_Z_rms.csv        the code's RMS per site and period
    outputs/misfit/*.log                           error floors and nRMS per iteration

Writes one JSON file: run summary, per-site RMS (the code's own totals, plus RMS per impedance
component worked out here from the EDIs), RMS per site and period, and the observed and predicted
impedances for drawing curves.

RMS convention (found by matching the code's tables, see checks):
    rms = sqrt( mean over real and imaginary parts of (obs - predicted)^2 / variance )

Checks. The code's tables and the EDIs are separate files written by the inversion, so a wrong
pairing of sites, a wrong variance convention, a period-order flip or a mixed-up component fails
them.
    1. This test fails if any site's RMS recomputed from the EDIs differs from the code's table
       by more than 0.02 (the table is rounded to 0.01).
    2. This test fails if any site-and-period RMS recomputed from the EDIs differs from the code's
       table by more than 0.02 or 1 %.
    3. This test fails if the overall RMS recomputed from every datum differs from the final nRMS
       in the iteration log by more than 0.005.
    4. This test fails if sqrt((Zxy^2 + Zyx^2) / 2) of the per-component RMS worked out here
       differs from the code's off-diagonal column by more than 0.02 at any site (same for the
       diagonal).
    5. This test fails if any site in the fit has no position in the sites file, or if two sites
       share a name. Names are compared with repeated underscores collapsed, as Geotools
       doubles an underscore in its output file names.
"""
import argparse
import dataclasses
import glob
import json
import math
import os
import re
import sys

COMPONENTS = ["zxx", "zxy", "zyx", "zyy"]
RMS_TOLERANCE = 0.02
OVERALL_TOLERANCE = 0.005
NO_DATA_RMS = 999.9            # what the code's tables hold where a site has no data
FREQUENCY_TOLERANCE = 6e-3     # a table header rounded to three figures is off by up to 0.5 %


@dataclasses.dataclass
class CodeTables:
    """What the inversion code reports about its own fit.

    Attributes:
        per_site: Site file name to the columns of the RMS table (TOTAL, Zxy+Zyx, Zxx+Zyy, ncZ ...).
        per_site_period: Site file name to RMS at each frequency.
        freqs: Frequencies of the per-period table, in Hz.
        nrms_by_iteration: Normalised RMS after each iteration, starting model first.
        floors: Error floor per impedance component, in percent.
        version: Version of the inversion code.
    """
    per_site: dict[str, dict[str, float]]
    per_site_period: dict[str, list[float]]
    freqs: list[float]
    nrms_by_iteration: list[float]
    floors: dict[str, float]
    version: str


@dataclasses.dataclass
class SiteMisfit:
    """Misfit of one site, recomputed from its observed and predicted EDIs.

    Attributes:
        by_component: RMS per impedance component.
        by_period: RMS at each frequency; None where the site has no data.
        total: RMS over all data.
        sum_squares: Sum of squared, variance-normalised residuals.
        count: Number of real and imaginary parts that went into the sum.
    """
    by_component: dict[str, float]
    by_period: list[float | None]
    total: float
    sum_squares: float
    count: int


def find_one(package: str, pattern: str, skip: tuple[str, ...] = ()) -> str:
    """Finds the single file in the package that matches a pattern.

    Args:
        package: The package folder.
        pattern: Glob pattern relative to the package.
        skip: Files whose name contains any of these are ignored.

    Returns:
        The path of the file.

    Raises:
        FileNotFoundError: If no file, or more than one, matches.
    """
    hits = [path for path in glob.glob(os.path.join(package, pattern))
            if not any(part in os.path.basename(path) for part in skip)]
    if len(hits) != 1:
        raise FileNotFoundError(f"expected one file for {pattern}, found {hits}")
    return hits[0]


def read_table(package: str, patterns: tuple[str, ...]) -> list[list[str]]:
    """Reads the first of several tables that the package holds.

    Args:
        package: The package folder.
        patterns: Glob patterns relative to the package, in order of preference. A .csv file is
            split at commas, any other at tabs.

    Returns:
        One list of stripped cells per line.

    Raises:
        FileNotFoundError: If no pattern matches exactly one file.
    """
    for pattern in patterns:
        if len(glob.glob(os.path.join(package, pattern))) == 1:
            path = find_one(package, pattern)
            separator = "," if path.endswith(".csv") else "\t"
            with open(path) as handle:
                return [[cell.strip() for cell in line.rstrip("\n").split(separator)] for line in handle]
    raise FileNotFoundError(f"none of {patterns} matches one file in {package}")


def is_number(text: str) -> bool:
    """Returns whether a table cell holds a number."""
    try:
        float(text)
    except ValueError:
        return False
    return True


def read_code_tables(package: str) -> CodeTables:
    """Reads the fit tables and settings the inversion code wrote.

    Args:
        package: The package folder.

    Returns:
        The tables.
    """
    rows = read_table(package, ("outputs/misfit/*_MT_tab.rms", "outputs/misfit/*_MT_site_rms.csv"))
    per_site = {row[0]: dict(zip(rows[0][1:], (float(v) for v in row[1:] if v)))
                for row in rows[1:] if row[0]}

    rows = read_table(package, ("outputs/misfit/*_MT_tab.Zrms", "outputs/misfit/*_MT_site_freq_Z_rms.csv"))
    freq_columns = [index for index, cell in enumerate(rows[0]) if is_number(cell)]
    freqs = [float(rows[0][index]) for index in freq_columns]
    per_site_period = {row[0]: [float(row[index]) for index in freq_columns] for row in rows[1:] if row[0]}

    with open(find_one(package, "outputs/misfit/*.log", skip=("_tab",))) as handle:
        log = handle.read()
    if glob.glob(os.path.join(package, "outputs/misfit/*_tab.log")):
        rows = read_table(package, ("outputs/misfit/*_tab.log",))
        nrms = [float(row[3]) for row in rows[1:] if len(row) > 3]
    else:
        table = log[re.search(r"^\s*iter\s+lsi\s+MT\s+nRMS.*$", log, re.M).end():]
        nrms = [float(match.group(1)) for match in re.finditer(r"^\s*\d+\s+\d+\s+\S+\s+([\d.]+)\s", table, re.M)]
    floors = {c: float(re.search(c.capitalize() + r" percentage error floor:\s*([\d.]+)", log).group(1))
              for c in COMPONENTS}
    version = re.search(r"Version:\s*(\S+)", log).group(1)
    return CodeTables(per_site, per_site_period, freqs, nrms, floors, version)


def floored_variances(observed: dict, floors: dict[str, float]) -> None:
    """Raises the observed variances to the error floors, in place.

    The floor of a component is its percentage of the size of its row of the impedance tensor:
    sqrt(|Zxx|^2 + |Zxy|^2) for Zxx and Zxy, sqrt(|Zyx|^2 + |Zyy|^2) for Zyx and Zyy. This is the
    rule that reproduces the run log's nRMS (check 3).

    Args:
        observed: Blocks of the observed EDI. Its variance blocks are replaced.
        floors: Error floor per impedance component, in percent.
    """
    for row in (("zxx", "zxy"), ("zyx", "zyy")):
        for k in range(len(observed["FREQ"])):
            parts = [observed[c.upper() + part][k] for c in row for part in ("R", "I")]
            if None in parts:
                continue
            size_squared = sum(value ** 2 for value in parts)
            for c in row:
                key = c.upper() + ".VAR"
                floor = (floors[c] / 100) ** 2 * size_squared
                observed[key][k] = max(observed[key][k] or 0.0, floor)


def onto_frequencies(blocks: dict, freqs: list[float]) -> dict:
    """Spreads a site's blocks over a longer list of frequencies.

    A site that was not recorded at every inversion frequency has shorter blocks than its
    predicted response. Its values are placed at their own frequencies and the rest left empty.

    Args:
        blocks: Blocks of an EDI whose frequencies are all among freqs.
        freqs: The frequencies to spread over, in Hz.

    Returns:
        The blocks at freqs, with None where the site has no value. ZROT is filled with the
        site's first value, since a rotation applies at every frequency.

    Raises:
        ValueError: If one of the site's frequencies is not in freqs.
    """
    index = []
    for own in blocks["FREQ"]:
        hits = [k for k, freq in enumerate(freqs) if abs(own - freq) <= 1e-6 * freq]
        if len(hits) != 1:
            raise ValueError(f"frequency {own} Hz is not one of the inversion frequencies")
        index.append(hits[0])
    spread = {}
    for name, values in blocks.items():
        if len(values) != len(index):
            spread[name] = values
            continue
        placed = [values[0] if name == "ZROT" else None] * len(freqs)
        for value, k in zip(values, index):
            placed[k] = value
        spread[name] = placed
    spread["FREQ"] = list(freqs)
    return spread


def site_label(site_id: str) -> str:
    """Returns the short name shown for a site.

    A suffix that describes an edit ("C6_BxByReplaced", "E2_redone") is dropped; a suffix that is
    part of the name ("Vul25_004") is kept.
    """
    head, _, tail = site_id.partition("_")
    return head if re.search(r"[A-Za-z]", tail) else site_id


def read_edi(path: str) -> tuple[str, dict[str, list[float | None]]]:
    """Reads the data blocks of an EDI file.

    Args:
        path: The EDI file.

    Returns:
        The DATAID, and each ">NAME // N" block as a list of numbers with None for empty values.

    Raises:
        ValueError: If a block does not hold the number of values its header gives.
    """
    with open(path, errors="replace") as handle:
        text = handle.read()
    data_id = re.search(r'DATAID\s*=\s*"?([^"\r\n]+)', text).group(1).strip()
    empty = float(re.search(r"EMPTY\s*=\s*(\S+)", text).group(1))
    blocks = {}
    for match in re.finditer(r"^>([A-Z.]+)[^\n]*//\s*(\d+)\s*\n([^>]*)", text, re.M):
        name, count = match.group(1), int(match.group(2))
        values = [float(v) for v in match.group(3).split()]
        if len(values) != count:
            raise ValueError(f"{path}: {name} has {len(values)} values, header says {count}")
        blocks[name] = [None if abs(v) >= empty * 0.99 else v for v in values]
    return data_id, blocks


def site_misfit(observed: dict, predicted: dict) -> SiteMisfit:
    """Recomputes one site's misfit from its EDI blocks.

    Args:
        observed: Blocks of the observed EDI, including the variances the run used.
        predicted: Blocks of the predicted EDI.

    Returns:
        The misfit by component, by period and in total.
    """
    n_freqs = len(observed["FREQ"])
    squares = {c: 0.0 for c in COMPONENTS}
    counts = {c: 0 for c in COMPONENTS}
    squares_by_period = [0.0] * n_freqs
    counts_by_period = [0] * n_freqs
    for c in COMPONENTS:
        key = c.upper()
        for k in range(n_freqs):
            obs_re, obs_im, variance = observed[key + "R"][k], observed[key + "I"][k], observed[key + ".VAR"][k]
            prd_re, prd_im = predicted[key + "R"][k], predicted[key + "I"][k]
            if None in (obs_re, obs_im, variance, prd_re, prd_im) or variance <= 0:
                continue
            residual = ((obs_re - prd_re) ** 2 + (obs_im - prd_im) ** 2) / variance
            squares[c] += residual
            counts[c] += 2          # the real and the imaginary part each count as one datum
            squares_by_period[k] += residual
            counts_by_period[k] += 2
    sum_squares, count = sum(squares.values()), sum(counts.values())
    return SiteMisfit(
        by_component={c: math.sqrt(squares[c] / counts[c]) for c in COMPONENTS},
        by_period=[math.sqrt(s / n) if n else None for s, n in zip(squares_by_period, counts_by_period)],
        total=math.sqrt(sum_squares / count),
        sum_squares=sum_squares,
        count=count,
    )


def significant(value: float | None, digits: int = 5) -> float | None:
    """Rounds to a number of significant figures, to keep the output file small.

    Args:
        value: The number, or None.
        digits: Significant figures to keep.

    Returns:
        The rounded number, or None.
    """
    return None if value is None else float(f"{value:.{digits}g}")


def collapse_underscores(name: str) -> str:
    """Returns a site name with repeated underscores reduced to one."""
    return re.sub(r"_+", "_", name)


def main() -> int:
    """Runs the script.

    Returns:
        0 if the fit file passes all five checks, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", help="Level 3 package folder")
    parser.add_argument("sites_json", help="site positions written by make_sites.py")
    parser.add_argument("out", help="output .json")
    args = parser.parse_args()

    tables = read_code_tables(args.package)
    with open(args.sites_json) as handle:
        position_id = {collapse_underscores(site["id"]): site["id"] for site in json.load(handle)["sites"]}

    sites = {}
    unplaced = []
    freqs = None
    rotation = None
    all_squares, all_count = 0.0, 0
    worst_site = worst_period = worst_pair = 0.0

    used_dir = os.path.join(args.package, "inputs", "EDI_used")
    has_used = os.path.isdir(used_dir)
    for name in sorted(tables.per_site):
        if has_used:
            data_id, observed = read_edi(os.path.join(used_dir, name + "_ObsUsed.edi"))
        else:
            data_id, observed = read_edi(os.path.join(args.package, "inputs", "EDI_input", name + ".edi"))
            floored_variances(observed, tables.floors)
        predicted_id, predicted = read_edi(
            os.path.join(args.package, "outputs", "responses", "EDI_predicted", name + "_prd.edi"))
        if data_id != predicted_id:
            raise ValueError(f"{name}: observed DATAID {data_id} but predicted {predicted_id}")
        if len(observed["FREQ"]) < len(predicted["FREQ"]):
            observed = onto_frequencies(observed, predicted["FREQ"])
        if observed["FREQ"] != predicted["FREQ"]:
            raise ValueError(f"{name}: observed and predicted frequencies differ")
        if observed["ZROT"] != predicted["ZROT"]:
            raise ValueError(f"{name}: observed and predicted rotations differ")
        if freqs is None:
            freqs = observed["FREQ"]
            rotation = observed["ZROT"][0]
            if len(freqs) != len(tables.freqs) or not all(
                    abs(a - b) / b < FREQUENCY_TOLERANCE for a, b in zip(freqs, tables.freqs)):
                raise ValueError("EDI and Zrms table frequencies differ")
        if observed["FREQ"] != freqs:
            raise ValueError(f"{name}: frequencies differ from the first site")

        key = collapse_underscores(data_id)
        if key not in position_id or position_id[key] in sites:
            unplaced.append(data_id)
        site_id = position_id.get(key, data_id)         # the name the sites file uses

        misfit = site_misfit(observed, predicted)
        all_squares += misfit.sum_squares
        all_count += misfit.count
        reported = tables.per_site[name]
        mine = misfit.by_component
        worst_site = max(worst_site, abs(misfit.total - reported["TOTAL"]))
        for a, b in zip(misfit.by_period, tables.per_site_period[name]):
            if a is None:
                continue
            worst_period = max(worst_period, min(abs(a - b), abs(a - b) / b * 2))   # 0.02 or 1 %, whichever is looser
        worst_pair = max(
            worst_pair,
            abs(math.sqrt((mine["zxy"] ** 2 + mine["zyx"] ** 2) / 2) - reported["Zxy+Zyx"]),
            abs(math.sqrt((mine["zxx"] ** 2 + mine["zyy"] ** 2) / 2) - reported["Zxx+Zyy"]))

        sites[site_id] = {
            "file": name, "label": site_label(site_id),
            "rms": {"total": reported["TOTAL"], "offdiag": reported["Zxy+Zyx"], "diag": reported["Zxx+Zyy"],
                    **{c: round(mine[c], 2) for c in COMPONENTS}},
            "n": int(reported["ncZ"]),
            "by_period": [None if value >= NO_DATA_RMS else value for value in tables.per_site_period[name]],
            "obs": {c: {"re": [significant(v) for v in observed[c.upper() + "R"]],
                        "im": [significant(v) for v in observed[c.upper() + "I"]],
                        "var": [significant(v, 4) for v in observed[c.upper() + ".VAR"]]} for c in COMPONENTS},
            "prd": {c: {"re": [significant(v) for v in predicted[c.upper() + "R"]],
                        "im": [significant(v) for v in predicted[c.upper() + "I"]]} for c in COMPONENTS},
        }

    if not sites:
        raise SystemExit("the RMS table lists no sites")
    nrms = tables.nrms_by_iteration
    overall = math.sqrt(all_squares / all_count)
    fit = {
        "code": "RLM-3D " + tables.version + " (Geotools)",
        "inverted": "complex impedance Z",
        "units": "Z in mV/km/nT (EDI field units); apparent resistivity = 0.2 / f * |Z|^2",
        "rms_definition": "sqrt(mean over real and imaginary parts of (observed - predicted)^2 / variance)",
        "error_floors_percent": tables.floors,
        "errors": "observed errors plus error floors",
        "nrms_final": nrms[-1], "iterations": len(nrms) - 1, "nrms_by_iteration": nrms,
        "n_sites": len(sites), "n_data": all_count,
        "freqs_hz": freqs, "rotation_deg": rotation,
        "component_rms_source": "zxx, zxy, zyx, zyy worked out from the EDIs by make_fit.py; total, offdiag, "
                                "diag and by_period are the inversion code's own tables",
        "sites": sites,
    }
    with open(args.out, "w") as handle:
        json.dump(fit, handle, separators=(",", ":"))
    print(f"{len(sites)} sites, {len(freqs)} frequencies, {all_count} data; "
          f"file {os.path.getsize(args.out) / 1024:.0f} kB")

    checks = [
        ("1 per-site RMS, EDIs vs code table: worst difference", worst_site, RMS_TOLERANCE),
        ("2 per-site-and-period RMS, EDIs vs code table: worst difference (0.02 or 1 %)", worst_period, RMS_TOLERANCE),
        (f"3 overall RMS from every datum {overall:.4f} vs log {nrms[-1]:.4f}: difference",
         abs(overall - nrms[-1]), OVERALL_TOLERANCE),
        ("4 component pairs vs code's diagonal / off-diagonal columns: worst difference", worst_pair, RMS_TOLERANCE),
        (f"5 sites without a position: {unplaced or 'none'}", len(unplaced), 0.5),
    ]
    passed = True
    for label, value, limit in checks:
        good = value <= limit
        passed = passed and good
        print(f"check {label} = {value:.4f} (limit {limit}) {'PASS' if good else 'FAIL'}")
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
