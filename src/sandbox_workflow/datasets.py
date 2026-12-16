"""Data that Sandbox downloads into $SANDBOX_DATA_DIR when it is first needed.

Each dataset is one archive with a recorded MD5 checksum. A download is saved
under a temporary name, checked, unpacked, and only then given its final name,
so an interrupted download never looks complete. A lock file keeps two
Sandbox processes from downloading the same dataset at once.

To publish a new version of a dataset, update its entry below: the archive
name, URL, checksum, and size.
"""
from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
CHUNK = 8 * 1024 * 1024


@dataclass(frozen=True)
class Dataset:
    name: str          # name used on the command line: sandbox download <name>
    description: str
    folder: str        # folder under $SANDBOX_DATA_DIR
    archive: str       # file name of the download
    url: str
    md5: str
    size: int          # bytes of the download
    member: str        # file unpacked from the archive
    member_size: int   # bytes of the unpacked file

    def path(self) -> Path:
        """Where the unpacked file is kept."""
        return data_dir() / self.folder / self.member


_HYDROFABRIC_RECORD = "https://zenodo.org/records/25265509"
_HYDROFABRIC_ARCHIVE = "conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg.zip"

HYDROFABRIC = Dataset(
    name="hydrofabric",
    description="NextGenSandbox CONUS hydrofabric v2.2 with model attributes",
    folder="hydrofabric",
    archive=_HYDROFABRIC_ARCHIVE,
    url=f"{_HYDROFABRIC_RECORD}/files/{_HYDROFABRIC_ARCHIVE}?download=1",
    md5="5f424a0d8a2e0d2a629589a0b4e7d071",
    size=2_355_822_506,
    member="conus_nextgen_hf_v2.2_static_attrs_dem_100m_20260626.gpkg",
    member_size=5_818_359_808,
)

DATASETS = {dataset.name: dataset for dataset in (HYDROFABRIC,)}


def data_dir() -> Path:
    return Path(os.environ.get("SANDBOX_DATA_DIR") or REPO_DIR / "data")


def gigabytes(size: int) -> str:
    return f"{size / 1e9:.1f} GB"


class DownloadError(RuntimeError):
    pass


def ensure(dataset: Dataset, *, out=sys.stdout) -> Path:
    """Return the dataset's file, downloading it first if it is missing."""
    target = dataset.path()
    if target.is_file():
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.parent / f".{dataset.member}.lock"
    try:
        with open(lock_path, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not target.is_file():  # another process may have finished it meanwhile
                _download_and_unpack(dataset, target, out)
    finally:
        lock_path.unlink(missing_ok=True)
    return target


def _download_and_unpack(dataset: Dataset, target: Path, out) -> None:
    folder = target.parent
    archive = folder / f"{dataset.archive}.part"
    unpacked = folder / f"{dataset.member}.part"
    free = shutil.disk_usage(folder).free
    needed = dataset.size + dataset.member_size  # the download plus the unpacked file
    if free < needed:
        raise DownloadError(
            f"Not enough free space in {folder} for the {dataset.name}: "
            f"{gigabytes(free)} free, about {gigabytes(needed)} needed. "
            "Set SANDBOX_DATA_DIR in sandbox_settings.sh to a folder with more space."
        )

    print(
        f"Downloading the {dataset.description} ({gigabytes(dataset.size)}) to {folder}",
        file=out,
        flush=True,
    )
    try:
        digest = _download(dataset.url, archive, dataset.size, out)
        if digest != dataset.md5:
            raise DownloadError(
                f"The {dataset.name} download does not match its checksum "
                f"(expected MD5 {dataset.md5}, got {digest}); it may be incomplete. "
                "Run the command again."
            )
        print(f"Unpacking {dataset.member}", file=out, flush=True)
        with zipfile.ZipFile(archive) as zf, zf.open(dataset.member) as src, open(unpacked, "wb") as dst:
            shutil.copyfileobj(src, dst, CHUNK)
        unpacked.replace(target)
    except (OSError, zipfile.BadZipFile, KeyError) as error:
        raise DownloadError(f"Could not download the {dataset.name} from {dataset.url}: {error}") from error
    finally:
        archive.unlink(missing_ok=True)
        unpacked.unlink(missing_ok=True)
    print(f"Saved {target}", file=out, flush=True)


def _download(url: str, destination: Path, size: int, out) -> str:
    """Save url to destination and return its MD5, printing progress."""
    md5 = hashlib.md5()
    done = 0
    next_report = 0.1
    request = urllib.request.Request(url, headers={"User-Agent": "NextGenSandbox"})
    with urllib.request.urlopen(request, timeout=60) as response, open(destination, "wb") as file:
        while True:
            chunk = response.read(CHUNK)
            if not chunk:
                break
            file.write(chunk)
            md5.update(chunk)
            done += len(chunk)
            if size and done / size >= next_report:
                print(f"  {done / size:.0%} ({gigabytes(done)})", file=out, flush=True)
                next_report += 0.1
    return md5.hexdigest()


# ---------------------------------------------------------------------------
# The hydrofabric used by sandbox --subset
# ---------------------------------------------------------------------------
def configured_hydrofabric(config: dict) -> str | None:
    hydrofabric = ((config.get("subsetting") or {}).get("hydrofabric")) or {}
    return hydrofabric.get("gpkg_path") or None


def hydrofabric_needs_download(config: dict) -> bool:
    """True when --subset will download the NextGenSandbox hydrofabric."""
    return configured_hydrofabric(config) is None and not HYDROFABRIC.path().is_file()


def resolve_hydrofabric(config: dict, *, out=sys.stdout) -> Path:
    """Return the hydrofabric for --subset, downloading the default one if needed.

    A configured subsetting.hydrofabric.gpkg_path is used as given; without one,
    Sandbox uses the NextGenSandbox hydrofabric in $SANDBOX_DATA_DIR/hydrofabric.
    """
    configured = configured_hydrofabric(config)
    if configured is not None:
        path = Path(configured)
        if not path.is_file():
            raise DownloadError(
                f"subsetting.hydrofabric.gpkg_path does not exist: {configured}\n"
                f"  Correct the path, or remove gpkg_path to use the {HYDROFABRIC.description},\n"
                f"  which Sandbox downloads to {HYDROFABRIC.path()}."
            )
        return path
    return ensure(HYDROFABRIC, out=out)
