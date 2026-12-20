"""Repository paths shared by the ML scripts."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
SYNTHETIC_DIR = DATA_DIR / "synthetic"
ARTIFACT_DIR = REPO_ROOT / "machine_learning" / "artifacts"
REPORTS_DIR = REPO_ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"
BACKEND_DIR = REPO_ROOT / "backend"


def ensure_backend_on_path() -> None:
    """The feature builder lives in backend/app/predictions so training and inference share one implementation."""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
