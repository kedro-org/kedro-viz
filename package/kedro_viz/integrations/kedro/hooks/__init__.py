"""`kedro_viz.integrations.kedro.hooks` defines Kedro project hooks registered as plugins."""

# Before 13.0.0 these lived in the `hooks` module that this package replaced, and project
# `settings.py` files import them from there to register the hook explicitly.
from kedro_viz.integrations.kedro.hooks.stats_hooks import (
    DatasetStatsHook,
    dataset_stats_hook,
)

__all__ = ["DatasetStatsHook", "dataset_stats_hook"]
