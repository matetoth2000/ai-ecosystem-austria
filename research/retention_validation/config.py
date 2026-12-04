"""Configuration for the retention validation study."""
from pathlib import Path
from typing import Any

from ai_ecosystem.db.init_db import find_project_root, load_config


def load_validation_config(project_root: Path | None = None) -> dict[str, Any]:
    """Load the validation section from config/config.yaml."""
    root = project_root or find_project_root()
    config = load_config(root)
    return dict(config.get("validation", {}))
