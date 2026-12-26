"""Data that Sandbox downloads into $SANDBOX_DATA_DIR when it is first needed.

Each dataset is one download with a recorded MD5 checksum: a file kept as it
is, or a zip archive from which one file or one folder is unpacked. A download
is saved under a temporary name, checked, unpacked, and only then given its
final name, so an interrupted download never looks complete. A lock file keeps
two Sandbox processes from downloading the same dataset at once. It stays next
to the dataset as an empty hidden file (.<name>.lock) and is never deleted.

To publish a new version of a dataset, update its entry below: the archive
name, URL, checksum, and size.
"""
from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
CHUNK = 8 * 1024 * 1024
# Downloads and unpacked files at least this large come with a note that they
# can take a while.
SLOW_BYTES = 10_000_000


@dataclass(frozen=True)
class Dataset:
    name: str          # short name used in messages
    description: str
    folder: str        # folder under $SANDBOX_DATA_DIR
    archive: str       # file name of the download
    url: str
    md5: str
    size: int          # bytes of the download
    member: str = ""   # unpacked from a zip archive: a file, or a folder ending in "/";
                       # empty keeps the download as it is
    member_size: int = 0            # bytes unpacked
    files: tuple[str, ...] = ()     # files a folder member must contain

    def path(self) -> Path:
        """Where the file or folder is kept."""
        return data_dir() / self.folder / (self.member.rstrip("/") or self.archive)

    def is_folder(self) -> bool:
        return self.member.endswith("/")

    def present(self) -> bool:
        """True when the file, or every file of the folder, is in place."""
        path = self.path()
        if self.is_folder():
            return path.is_dir() and all((path / name).is_file() for name in self.files)
        return path.is_file()


_HYDROFABRIC_RECORD = "https://zenodo.org/records/25584824"
_HYDROFABRIC_ARCHIVE = "conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg.zip"

HYDROFABRIC = Dataset(
    name="hydrofabric",
    description="NextGenSandbox CONUS hydrofabric v2.2 with model attributes",
    folder="hydrofabric",
    archive=_HYDROFABRIC_ARCHIVE,
    url=f"{_HYDROFABRIC_RECORD}/files/{_HYDROFABRIC_ARCHIVE}?download=1",
    md5="8d44c88130f6d4b2df8d74a679ae6491",
    size=2_359_011_794,
    member="conus_nextgen_hf_v2.2_static_attrs_dem_90m_20261223.gpkg",
    member_size=5_818_437_632,
)

# dHBV 2.1 MTS, the hourly dHBV that NextGenSandbox runs (configs/basefiles/config_dhbv.yaml):
# MHPI's trained weights, in $SANDBOX_DATA_DIR/dhbv2/dhbv_2.1_mts (the basefile's default
# model_dir), and the hydrofabric v2.2 divide attributes it reads, in
# $SANDBOX_DATA_DIR/dhbv2/dhbv_attrs.parquet. Update the weights together with extern/dhbv2.
DHBV_MODEL = Dataset(
    name="dHBV trained model",
    description="dHBV 2.1 MTS trained model from MHPI",
    folder="dhbv2",
    archive="dhbv_2.1_mts.zip",
    url="https://mhpi-spatial.s3.us-east-2.amazonaws.com/mhpi-release/models/owp/dhbv_2.1_mts.zip",
    md5="f35a149404a078307166ee6d7acb103f",
    size=206_794,
    member="dhbv_2.1_mts/",
    member_size=237_297,
    files=("config.yaml", "normalization_statistics.json", "dhbv_2_mts_ep30.pt"),
)

DHBV_ATTRIBUTES = Dataset(
    name="dHBV attributes",
    description="dHBV divide attributes for hydrofabric v2.2",
    folder="dhbv2",
    archive="dhbv_attrs.parquet",
    url="https://communityhydrofabric.s3.us-east-1.amazonaws.com/hydrofabrics/community/resources/dhbv_attrs.parquet",
    md5="53e26fdfb9d4cd69e3586b1434f032e1",
    size=164_413_133,
)

# The divide attributes the LSTM that comes with NextGenSandbox reads (mean elevation,
# terrain slope, and area of every hydrofabric v2.2 divide), in $SANDBOX_DATA_DIR/lstm:
# configs/basefiles/config_lstm.yaml names it. Its terrain_slope is in m/km, as the LSTM
# was trained; the hydrofabric's is in degrees.
_LSTM_ATTRIBUTES_FILE = "conus_div_attributes_hfv2.2_for_lstm_20261223.parquet"

LSTM_ATTRIBUTES = Dataset(
    name="LSTM attributes",
    description="LSTM divide attributes for hydrofabric v2.2",
    folder="lstm",
    archive=_LSTM_ATTRIBUTES_FILE,
    url=f"{_HYDROFABRIC_RECORD}/files/{_LSTM_ATTRIBUTES_FILE}?download=1",
    md5="f41ab6f4398aafed825a92bb8b06e18e",
    size=39_005_754,
)

# sandbox download <name> downloads these ahead of time; sandbox download all
# downloads every one, and sandbox download --list shows them.
DOWNLOADS = {
    "hydrofabric": (HYDROFABRIC,),
    "dhbv": (DHBV_MODEL, DHBV_ATTRIBUTES),
    "lstm": (LSTM_ATTRIBUTES,),
}
DOWNLOAD_HELP = {
    "hydrofabric": f"the {HYDROFABRIC.description}",
    "dhbv": "the dHBV trained model and divide attributes",
    "lstm": "the LSTM divide attributes",
}


def data_dir() -> Path:
    return Path(os.environ.get("SANDBOX_DATA_DIR") or REPO_DIR / "data")


def elapsed(seconds: float) -> str:
    """Return a duration such as '45 s', '3 min 05 s' or '1 h 02 min'."""
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60:02d} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60:02d} min"


def readable_size(size: int) -> str:
    if size >= 1e9:
        return f"{size / 1e9:.1f} GB"
    if size >= 1e6:
        return f"{size / 1e6:.0f} MB"
    return f"{size / 1e3:.0f} KB"


def disk_size(dataset: Dataset) -> int:
    """Bytes the dataset takes once downloaded (and unpacked)."""
    return dataset.member_size or dataset.size


def download_table() -> list[str]:
    """One line per name in DOWNLOADS: its sizes and whether it is downloaded."""
    lines = [f"Data folder: {data_dir()}   ($SANDBOX_DATA_DIR)"]
    width = max(len(name) for name in DOWNLOADS)
    for name, group in DOWNLOADS.items():
        download = sum(dataset.size for dataset in group)
        disk = sum(disk_size(dataset) for dataset in group)
        sizes = f"{readable_size(download)} download"
        if readable_size(disk) != readable_size(download):
            sizes += f", {readable_size(disk)} on disk"
        present = sum(dataset.present() for dataset in group)
        if present == len(group):
            status = "downloaded"
        elif present == 0:
            status = "not downloaded"
        else:
            status = f"partly downloaded ({present} of {len(group)} files)"
        lines.append(f"  {name:<{width}}  {sizes:<34} {status}")
    return lines


class DownloadError(RuntimeError):
    pass


def ensure(dataset: Dataset, *, out=None) -> Path:
    """Return the dataset's file or folder, downloading it first if it is missing."""
    out = out or sys.stdout
    target = dataset.path()
    if dataset.present():
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file. Deleting it would let a process that is already
    # waiting lock the deleted file while a newcomer locks a new file at the
    # same path, and both would download into the same temporary files.
    lock_path = target.parent / f".{target.name}.lock"
    with _open_lock(lock_path) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not dataset.present():  # another process may have finished it meanwhile
            _download_and_unpack(dataset, target, out)
    return target


def _open_lock(lock_path: Path):
    try:
        return open(lock_path, "a")
    except PermissionError:
        # In a data folder shared by several users, the lock file may belong to
        # someone else. Locking needs only read access to it.
        return open(lock_path)


def _download_and_unpack(dataset: Dataset, target: Path, out) -> None:
    folder = target.parent
    archive = folder / f"{dataset.archive}.part"
    unpacked = folder / f".{target.name}.part"
    free = shutil.disk_usage(folder).free
    needed = dataset.size + dataset.member_size  # the download plus what is unpacked from it
    if free < needed:
        raise DownloadError(
            f"Not enough free space in {folder} for the {dataset.name}: "
            f"{readable_size(free)} free, about {readable_size(needed)} needed. "
            "Set SANDBOX_DATA_DIR in sandbox_settings.sh to a folder with more space."
        )

    print(
        f"Downloading the {dataset.description} ({readable_size(dataset.size)}) to {folder}",
        file=out,
        flush=True,
    )
    if dataset.size >= SLOW_BYTES:
        print(
            "This is a one-time download and can take a while, depending on your "
            "connection; please be patient. Progress is printed every 10%.",
            file=out,
            flush=True,
        )
    try:
        digest = _download(dataset.url, archive, dataset.size, out)
        if digest != dataset.md5:
            raise DownloadError(
                f"The {dataset.name} download does not match its checksum "
                f"(expected MD5 {dataset.md5}, got {digest}); it may be incomplete. "
                "Run the command again. If it fails again, the file may have changed "
                "at its source; please report it at "
                "https://github.com/ajkhattak/NextGenSandbox/issues."
            )
        if not dataset.member:
            archive.replace(target)
        elif dataset.is_folder():
            _print_unpacking(dataset, out)
            _unpack_folder(archive, dataset.member, unpacked, target)
        else:
            _print_unpacking(dataset, out)
            with zipfile.ZipFile(archive) as zf, zf.open(dataset.member) as src, open(unpacked, "wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
            unpacked.replace(target)
    except (OSError, zipfile.BadZipFile, KeyError) as error:
        raise DownloadError(f"Could not download the {dataset.name} from {dataset.url}: {error}") from error
    finally:
        archive.unlink(missing_ok=True)
        if unpacked.is_dir():
            shutil.rmtree(unpacked, ignore_errors=True)
        else:
            unpacked.unlink(missing_ok=True)
    print(f"Saved {target}", file=out, flush=True)


def _print_unpacking(dataset: Dataset, out) -> None:
    message = f"Unpacking {dataset.member}"
    if dataset.member_size:
        message += f" ({readable_size(dataset.member_size)})"
    if dataset.member_size >= SLOW_BYTES:
        message += "; this can take a few minutes"
    print(message, file=out, flush=True)


def _unpack_folder(archive: Path, member: str, scratch: Path, target: Path) -> None:
    """Unpack the files under ``member`` into ``target``, keeping files already there."""
    with zipfile.ZipFile(archive) as zf:
        names = [name for name in zf.namelist() if name.startswith(member) and not name.endswith("/")]
        if not names:
            raise KeyError(f"no folder {member} in {archive.name}")
        for name in names:
            destination = scratch / name[len(member):]
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(destination, "wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
    target.mkdir(parents=True, exist_ok=True)
    for file in sorted(path for path in scratch.rglob("*") if path.is_file()):
        destination = target / file.relative_to(scratch)
        destination.parent.mkdir(parents=True, exist_ok=True)
        file.replace(destination)


def _download(url: str, destination: Path, size: int, out) -> str:
    """Save url to destination and return its MD5, printing progress."""
    md5 = hashlib.md5()
    done = 0
    start = time.monotonic()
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
                print(
                    f"  {done / size:.0%} ({readable_size(done)}, {elapsed(time.monotonic() - start)})",
                    file=out,
                    flush=True,
                )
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
