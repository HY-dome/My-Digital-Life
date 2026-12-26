"""License-aware validation for the fixed MHR runtime asset bundle."""
from pathlib import Path


REQUIRED_MHR_ASSETS = ("rig.npz", "lod1.npz", "LICENSE.txt")


def require_mhr_runtime_assets(model_dir: Path) -> tuple[Path, Path, Path]:
    """Return required asset paths or fail before importing/loading MHR."""
    directory = Path(model_dir)
    invalid = [
        name for name in REQUIRED_MHR_ASSETS
        if not (directory / name).is_file() or (directory / name).stat().st_size == 0
    ]
    if invalid:
        invalid_names = ", ".join(invalid)
        raise FileNotFoundError(
            f"Missing or empty required MHR runtime assets: {invalid_names} in {directory}; "
            "download the complete MHR v1.2.2 asset bundle and retain its non-empty upstream LICENSE.txt"
        )
    return tuple(directory / name for name in REQUIRED_MHR_ASSETS)
