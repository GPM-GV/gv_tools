"""Build or verify the complete GV Tools release in dist/."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10, supplied by the build frontend
    import tomli as tomllib

from normalize_sdist import normalize


ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
STEM = f"gv_tools-{VERSION}"
WHEEL = f"{STEM}-py3-none-any.whl"
SDIST = f"{STEM}.tar.gz"
ZIP = f"{STEM}.zip"
SUMS = "SHA256SUMS.txt"
ARTIFACTS = (WHEEL, SDIST, ZIP)


def release_inputs():
    """Select distributable source, excluding build products and local notebooks."""
    patterns = (
        "LICENSE", "INSTALL.tcsh", "MANIFEST.in", "README.md", "RELEASE_NOTES.md",
        f"RELEASE_VALIDATION_{VERSION}.txt", "pyproject.toml", "tools/*.py",
        "src/gv_tools/**/*.py", "src/gv_tools/data/**/*", "notebooks/*.ipynb",
        "examples/**/*.py", "tests/**/*.py", "HTML/**/*", "docs/*.rst", "docs/*.md",
        "docs/conf.py", "docs/Makefile", "docs/api/*.rst", "docs/_static/*.css",
    )
    ignored = {".DS_Store", ".doctrees", "__pycache__", "My_GV_Tools.ipynb"}
    source = set()
    for pattern in patterns:
        matches = {
            path.relative_to(ROOT) for path in ROOT.glob(pattern)
            if path.is_file() and not ignored.intersection(path.relative_to(ROOT).parts)
        }
        if not matches:
            raise ValueError(f"Missing release input: {pattern}")
        source.update(matches)
    return sorted(source)


def checksums(directory):
    return "".join(
        f"{hashlib.sha256((directory / name).read_bytes()).hexdigest()}  {name}\n"
        for name in ARTIFACTS
    )


def check(directory, inputs):
    if {p.name for p in directory.iterdir()} != {*ARTIFACTS, SUMS}:
        raise ValueError(f"Expected {ARTIFACTS} and {SUMS} in {directory}")
    if (directory / SUMS).read_text() != checksums(directory):
        raise ValueError("Release checksum mismatch")
    with zipfile.ZipFile(directory / WHEEL) as wheel:
        dist_info = f"{STEM}.dist-info"
        metadata = wheel.read(f"{dist_info}/METADATA")
        entry_points = wheel.read(f"{dist_info}/entry_points.txt")
        package = {p.relative_to("src").as_posix(): p for p in inputs if p.parts[0] == "src"}
        members = [p for p in wheel.namelist() if not p.startswith(f"{STEM}.dist-info/")]
        if sorted(members) != sorted(package):
            raise ValueError("Wheel package files differ from the source tree")
        for name, relative in package.items():
            if wheel.read(name) != (ROOT / relative).read_bytes():
                raise ValueError(f"Stale wheel member: {name}")
    with tarfile.open(directory / SDIST, "r:gz") as archive:
        content = {}
        for member in archive:
            path = Path(member.name)
            if not path.parts or path.parts[0] != STEM or ".." in path.parts:
                raise ValueError(f"Invalid archive member: {member.name}")
            if member.uid or member.gid or member.uname or member.gname:
                raise ValueError(f"Archive ownership was not normalized: {member.name}")
            if member.isdir():
                continue
            relative = path.relative_to(STEM)
            if not member.isfile() or relative in content:
                raise ValueError(f"Invalid archive member: {member.name}")
            content[relative] = member
        with zipfile.ZipFile(directory / ZIP) as bundle:
            if sorted(bundle.namelist()) != sorted(f"{STEM}/{p.as_posix()}" for p in content):
                raise ValueError("ZIP file list differs from the source tarball")
            for member in content.values():
                info = bundle.getinfo(member.name)
                if (info.external_attr >> 16) & 0o777 != member.mode & 0o777:
                    raise ValueError(f"ZIP permissions differ for {member.name}")
                if bundle.read(info) != archive.extractfile(member).read():
                    raise ValueError(f"ZIP contents differ for {member.name}")
        sources = {p: ROOT / p for p in inputs}
        sources[Path("dist") / WHEEL] = directory / WHEEL
        for name, original in sources.items():
            if name not in content or archive.extractfile(content[name]).read() != original.read_bytes():
                raise ValueError(f"Missing or stale source archive member: {name}")
        for name, expected in (("PKG-INFO", metadata), ("src/gv_tools.egg-info/entry_points.txt", entry_points)):
            if archive.extractfile(content[Path(name)]).read() != expected:
                raise ValueError(f"Wheel and source metadata differ: {name}")
        extra = set(content) - sources.keys() - {Path("PKG-INFO"), Path("setup.cfg")}
        for path in extra:
            if path.parent != Path("src/gv_tools.egg-info"):
                raise ValueError(f"Unexpected source archive member: {path}")


def build(directory, inputs):
    directory.mkdir(parents=True, exist_ok=True)
    previous = list(directory.iterdir())
    for path in previous:
        if not path.is_file() or not (path.name == SUMS or path.match("gv_tools-*.whl") or path.match("gv_tools-*.tar.gz") or path.match("gv_tools-*.zip")):
            raise ValueError(f"Unexpected file in release output directory: {path}")
    with tempfile.TemporaryDirectory(dir=directory.parent) as scratch:
        project = Path(scratch) / "project"
        output = Path(scratch) / "artifacts"
        for relative in inputs:
            destination = project / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, destination)
        env = dict(os.environ, SOURCE_DATE_EPOCH="315532800")  # ZIP timestamp floor, 1980-01-01 UTC
        command = [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(output)]
        subprocess.run([*command, "--wheel"], cwd=project, env=env, check=True)
        (project / "dist").mkdir()
        shutil.copy2(output / WHEEL, project / "dist" / WHEEL)
        subprocess.run([*command, "--sdist"], cwd=project, env=env, check=True)
        normalize(output / SDIST)
        with tarfile.open(output / SDIST, "r:gz") as source, zipfile.ZipFile(output / ZIP, "w") as bundle:
            for member in source:
                if member.isfile():
                    info = zipfile.ZipInfo(member.name)
                    info.create_system = 3
                    info.external_attr = (0o100000 | (member.mode & 0o777)) << 16
                    bundle.writestr(info, source.extractfile(member).read(), compress_type=zipfile.ZIP_DEFLATED)
        (output / SUMS).write_text(checksums(output))
        check(output, inputs)
        for name in (*ARTIFACTS, SUMS):
            (output / name).replace(directory / name)
        for path in previous:
            if path.name not in (*ARTIFACTS, SUMS):
                path.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=ROOT / "dist")
    parser.add_argument("--check", action="store_true", help="Verify an existing distribution")
    args = parser.parse_args()
    directory = args.outdir.resolve()
    inputs = release_inputs()
    if not args.check:
        build(directory, inputs)
    check(directory, inputs)
    print(f"Verified {STEM} in {directory}")
