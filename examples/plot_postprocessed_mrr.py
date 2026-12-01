"""Read and display post-processed MRRPro files."""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import gv_tools


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Hourly-file directory, glob, or NetCDF file")
    parser.add_argument("output", type=Path, help="Complete output PNG path")
    parser.add_argument("--maximum-height-km", type=float, default=3.0)
    args = parser.parse_args()

    if not math.isfinite(args.maximum_height_km) or args.maximum_height_km <= 0:
        parser.error("--maximum-height-km must be positive and finite")
    dataset = gv_tools.io.read_mrr(args.input.expanduser().resolve())
    product_code = dataset.attrs["mrr_product_code"]
    fields = ["reflectivity_factor", "radial_velocity", "spectrum_width"]
    if product_code not in {"mom", "spc"} or any(field not in dataset for field in fields):
        parser.error("Select post-processed MRRPro moment or spectra-based files with all three moment fields.")
    requested_output = args.output.expanduser()
    output = (
        requested_output
        if requested_output.stem.endswith(f"_{product_code}")
        else requested_output.with_name(
            f"{requested_output.stem}_{product_code}{requested_output.suffix}"
        )
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    print(dataset)
    gv_tools.graph.plot_mrr_time_height_quicklook(
        dataset,
        fields,
        savefig=output,
        cmaps={
            "reflectivity_factor": "turbo",
            "radial_velocity": "coolwarm",
            "spectrum_width": "viridis",
        },
        colorbar_bounds={
            "reflectivity_factor": (-20.0, 40.0),
            "radial_velocity": (-8.0, 8.0),
            "spectrum_width": (0.0, 5.0),
        },
        field_labels={
            "reflectivity_factor": "Reflectivity factor (dBZ)",
            "radial_velocity": "Radial velocity (m/s)",
            "spectrum_width": "Spectrum width (m/s)",
        },
        height_range_km=(0.0, args.maximum_height_km),
        title="Post-processed MRRPro",
    )


if __name__ == "__main__":
    main()
