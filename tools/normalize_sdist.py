"""Remove host-account ownership metadata from a release source archive."""

from argparse import ArgumentParser
from gzip import GzipFile
from pathlib import Path
from tarfile import open as open_tar
from tempfile import NamedTemporaryFile


def normalize(archive: Path) -> None:
    with NamedTemporaryFile(dir=archive.parent, suffix=".tar.gz", delete=False) as output:
        temporary = Path(output.name)
    try:
        with open_tar(archive, "r:gz") as source, temporary.open("wb") as output:
            with GzipFile(filename="", fileobj=output, mode="wb", mtime=0) as compressed, open_tar(
                fileobj=compressed, mode="w"
            ) as target:
                for member in source:
                    member.uid = member.gid = 0
                    member.uname = member.gname = ""
                    for key in ("uid", "gid", "uname", "gname"):
                        member.pax_headers.pop(key, None)
                    if member.isfile():
                        with source.extractfile(member) as payload:
                            target.addfile(member, payload)
                    else:
                        target.addfile(member)
        temporary.chmod(archive.stat().st_mode & 0o777)
        temporary.replace(archive)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Source distribution to normalize")
    normalize(parser.parse_args().archive)
