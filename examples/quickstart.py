"""Read AIO weather observations and write a temperature plot."""

import argparse
from pathlib import Path

import gv_tools

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="AIO weather file or directory")
    parser.add_argument("output", type=Path, help="Output image filename")
    args = parser.parse_args()

    observations = gv_tools.io.read_aio(args.input.expanduser().resolve())
    output = args.output.expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    gv_tools.graph.plot_instrument_timeseries(observations, "air_temperature", output)


if __name__ == "__main__":
    main()
