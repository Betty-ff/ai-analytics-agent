"""Dataset state helpers: reset, snapshot and rollback.

All four UI surfaces (overview, chat, data workbench, report) derive their
data source from ``config``.  This module keeps the reset/rollback logic in
one place so a failed upload cannot leave the app half-switched.
"""
from __future__ import annotations

from typing import Any

from app import config


def reset_to_builtin() -> None:
    """Reset every data pointer to the built-in ecommerce dataset."""
    config.reset_builtin_data_source()
    config.reset_to_default()
    # Import lazily: tools imports config and is relatively heavy.
    from app.core import tools

    tools.reload_from_dir(reset=True)


def snapshot() -> dict[str, Any]:
    """Capture the current data pointers before an upload pipeline run."""
    return config.get_dataset_snapshot()


def restore(snap: dict[str, Any]) -> None:
    """Restore a previously captured snapshot and clear tool caches."""
    from app.core import tools

    if snap.get("using_dynamic"):
        tools.reload_from_dir(snap["dynamic_dir"])
    else:
        tools.reload_from_dir(reset=True)
    config.restore_dataset_snapshot(snap)
