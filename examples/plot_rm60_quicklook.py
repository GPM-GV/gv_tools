"""Plot RM60 logger CSV data, or run the bundled synthetic example."""

import argparse
from importlib.resources import files
from pathlib import Path

from gv_tools.graph import plot_rm60_quicklook
from gv_tools.io import read_rm60


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Output figure filename")
    parser.add_argument("--input", type=Path, help="Logger CSV or single day directory")
    parser.add_argument("--unit", help="Unit name for the figure title")
    parser.add_argument("--window", nargs=2, metavar=("START", "END"), help="Logger HH:MM limits")
    parser.add_argument("--sample-seconds", type=float, default=12, help="Logger reporting interval")
    parser.add_argument("--show-accumulation", action="store_true",
                        help="Overlay RM60 accumulated precipitation when present in the logger data")
    args = parser.parse_args()
    source = args.input or files("gv_tools").joinpath("data/rm60/demo.csv")
    window = args.window or (("04:00", "04:20") if args.input is None else None)
    unit = args.unit or ("RM60 demo" if args.input is None else "RM60")
    reports = read_rm60(source)
    plot_rm60_quicklook(reports, args.output, unit=unit, time_window=window,
                        sample_seconds=args.sample_seconds, show_accumulation=args.show_accumulation)
    print(f"{len(reports)} reports from {reports.source_file.nunique()} file(s). Wrote {args.output}")


if __name__ == "__main__":
    main()
