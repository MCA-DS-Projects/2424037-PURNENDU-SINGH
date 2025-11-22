from pathlib import Path
from typing import Iterable
from zipfile import ZIP_DEFLATED, ZipFile


def create_zip_from_files(files: Iterable[Path], destination: Path) -> Path:
    """Bundle the provided files into a zip archive."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    files = list(files)

    with ZipFile(destination, mode="w", compression=ZIP_DEFLATED) as zipf:
        for file_path in files:
            file_path = Path(file_path)
            if file_path.exists():
                zipf.write(file_path, arcname=file_path.name)

    return destination


