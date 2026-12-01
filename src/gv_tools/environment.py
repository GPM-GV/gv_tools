"""Dependency availability checks that work before optional packages are installed."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
import re


DEPENDENCY_GROUPS = {
    "required": {"numpy": "1.24", "pandas": "2.0", "python-dateutil": "2.9", "xarray": "2023.1"},
    "radar": {"arm-pyart": "2.1", "xradar": "0.10", "cartopy": "0.22"},
    "netcdf": {"h5netcdf": "1.8", "h5py": "3.10", "scipy": "1.10"},
    "plot": {"matplotlib": "3.7"},
    "notebook": {"jupyterlab": "4", "ipykernel": "6", "matplotlib": "3.7", "nbconvert": "7"},
    "sounding": {"matplotlib": "3.7", "metpy": "1.6", "cfgrib": "0.9.10", "eccodes": "2.32"},
    "docs": {"sphinx": "7", "pydata-sphinx-theme": "0.15", "myst-parser": "2"},
}

DEPENDENCY_UPPER_EXCLUSIVE = {"numpy": "2.5", "python-dateutil": "3"}


def _version_key(value: str) -> tuple[int, ...]:
    """Extract the numeric release portion without requiring packaging."""
    match = re.match(r"\d+(?:\.\d+)*", value)
    if not match:
        return ()
    parts = tuple(int(part) for part in match.group().split("."))
    return parts + (0,) * max(0, 3 - len(parts))


def dependency_report(groups=("required", "netcdf")) -> list[dict[str, str | bool]]:
    """Return installed versions for the selected dependency groups."""
    report = []
    for group in groups:
        if group not in DEPENDENCY_GROUPS:
            raise ValueError(f"unknown dependency group: {group}")
        for package, minimum in DEPENDENCY_GROUPS[group].items():
            try:
                installed = version(package)
            except PackageNotFoundError:
                installed = "not installed"
            available = installed != "not installed"
            upper = DEPENDENCY_UPPER_EXCLUSIVE.get(package)
            installed_release = _version_key(installed)
            compatible = available and installed_release >= _version_key(minimum) and (
                upper is None or installed_release < _version_key(upper)
            )
            report.append(
                {
                    "group": group,
                    "package": package,
                    "minimum": minimum,
                    "installed": installed,
                    "available": available,
                    "compatible": compatible,
                }
            )
    return report
