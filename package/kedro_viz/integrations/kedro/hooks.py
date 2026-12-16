"""`kedro_viz.integrations.kedro.hooks` defines hooks to add additional
functionalities for a kedro run."""

import json
import logging
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Union

import fsspec
from kedro.framework.hooks import hook_impl
from kedro.io import DataCatalog
from kedro.io.core import get_filepath_str

from kedro_viz.constants import VIZ_METADATA_ARGS
from kedro_viz.launchers.utils import _find_kedro_project
from kedro_viz.utils import TRANSCODING_SEPARATOR, _strip_transcoding

logger = logging.getLogger(__name__)


class DatasetStatsHook:
    """Class to collect dataset statistics during a kedro run
    and save it to a JSON file. The class currently supports
    (pd.DataFrame, pl.DataFrame, pl.LazyFrame, pyspark.sql.DataFrame) dataset
    instances and dictionaries of (pd.DataFrame) instances"""

    def __init__(self):
        self._stats = defaultdict(dict)

    @hook_impl
    def before_pipeline_run(self):
        """Reset collected dataset statistics at the start of each pipeline run."""
        self._stats = defaultdict(dict)

    @hook_impl
    def after_catalog_created(self, catalog: DataCatalog):
        try:
            self.datasets = catalog
        except Exception as exc:  # pragma: no cover
            logger.warning("Unable to access datasets in catalog: %s", exc)
            self.datasets = DataCatalog({})

    @hook_impl
    def after_dataset_loaded(self, dataset_name: str, data: Any):
        """Hook to be invoked after a dataset is loaded from the catalog.
        Once the dataset is loaded, extract the required dataset statistics.
        The hook currently supports (pd.DataFrame, pl.DataFrame, pl.LazyFrame,
        pyspark.sql.DataFrame) dataset instances and dictionaries of
        (pd.DataFrame) instances

        Args:
            dataset_name: name of the dataset that was loaded from the catalog.
            data: the actual data that was loaded from the catalog.
        """

        self.create_dataset_stats(dataset_name, data)

    @hook_impl
    def after_dataset_saved(self, dataset_name: str, data: Any):
        """Hook to be invoked after a dataset is saved to the catalog.
        Once the dataset is saved, extract the required dataset statistics.
        The hook currently supports (pd.DataFrame, pl.DataFrame, pl.LazyFrame,
        pyspark.sql.DataFrame) dataset instances and dictionaries of
        (pd.DataFrame) instances

        Args:
            dataset_name: name of the dataset that was saved to the catalog.
            data: the actual data that was saved to the catalog.
        """

        self.create_dataset_stats(dataset_name, data, on_save=True)

    @hook_impl
    def after_pipeline_run(self):
        """Hook to be invoked after a pipeline runs.
        Once the pipeline run completes, write the dataset
        statistics to stats.json file

        """
        try:
            kedro_project_path = _find_kedro_project(Path.cwd())

            if not kedro_project_path:
                logger.warning("Could not find a Kedro project to create stats file")
                return

            stats_file_path = Path(
                f"{kedro_project_path}/{VIZ_METADATA_ARGS['path']}/stats.json"
            )
            stats_file_path.parent.mkdir(parents=True, exist_ok=True)

            with stats_file_path.open("w", encoding="utf8") as file:
                sorted_stats_data = {
                    dataset_name: self.format_stats(stats)
                    for dataset_name, stats in self._stats.items()
                }
                json.dump(sorted_stats_data, file)

        except Exception as exc:  # pragma: no cover
            logger.warning(
                "Unable to write dataset statistics for the pipeline: %s", exc
            )

    def _record_lazy_column_stats(self, stats_dataset_name: str, column_count: int):
        previous_stats = self._stats.get(stats_dataset_name, {})
        self._stats[stats_dataset_name] = {"columns": column_count}
        # keep row count and file size recorded for an eager frame of the same
        # file (e.g. a transcoded dataset); they still apply.
        if "partitions" not in previous_stats:
            if "rows" in previous_stats:
                self._stats[stats_dataset_name]["rows"] = previous_stats["rows"]
            if "file_size" in previous_stats:
                self._stats[stats_dataset_name]["file_size"] = previous_stats[
                    "file_size"
                ]

    def create_dataset_stats(self, dataset_name: str, data: Any, on_save: bool = False):
        """Helper method to create dataset statistics.
        Currently supports (pd.DataFrame, pl.DataFrame, pl.LazyFrame,
        pyspark.sql.DataFrame) dataset instances and dictionaries of
        (pd.DataFrame) instances or lazy partition loaders. For a pl.LazyFrame
        or a PySpark DataFrame the rows are not counted, because that would
        execute the lazy query or Spark ``count()`` action (note that reading
        ``data.columns`` on Spark Connect still sends an AnalyzePlan request);
        a row count already recorded for the dataset, such as one saved as a
        transcoded pandas frame, is kept. File size is also skipped for Spark
        frames to avoid recursive directory walks over Delta, versioned,
        streaming, or remote paths.

        Args:
            dataset_name: The dataset name for which we need the statistics
            data: Actual data that is loaded/saved to the catalog

        """
        try:
            import pandas as pd

            # polars and pyspark are optional, so only check for their types if already loaded
            pl = sys.modules.get("polars")
            ps = sys.modules.get("pyspark.sql")
            ps_connect = sys.modules.get("pyspark.sql.connect.dataframe")
            spark_types = tuple(
                t
                for t in (
                    getattr(ps, "DataFrame", None),
                    getattr(ps_connect, "DataFrame", None),
                )
                if isinstance(t, type)
            )
            stats_dataset_name = self.get_stats_dataset_name(dataset_name)
            is_lazy = False
            is_spark = False

            if isinstance(data, pd.DataFrame) or (
                pl and isinstance(data, pl.DataFrame)
            ):
                self._stats[stats_dataset_name] = {
                    "rows": int(data.shape[0]),
                    "columns": int(data.shape[1]),
                }

            elif pl and isinstance(data, pl.LazyFrame):
                # collect_schema() was added in polars 1.0
                schema = (
                    data.collect_schema()
                    if hasattr(data, "collect_schema")
                    else data.columns
                )
                self._record_lazy_column_stats(stats_dataset_name, len(schema))

            elif spark_types and isinstance(data, spark_types):
                is_spark = True
                self._record_lazy_column_stats(stats_dataset_name, len(data.columns))

            elif isinstance(data, dict) and data:
                materialised = all(
                    isinstance(value, pd.DataFrame) for value in data.values()
                )
                # PartitionedDataset returns lazy partition loaders (callables)
                # which must not be invoked, so their rows/columns are unknown.
                lazy = all(callable(value) for value in data.values())
                if not (materialised or lazy):
                    return

                is_lazy = lazy

                # Reset so stale rows/columns from a previous shape are dropped.
                self._stats[stats_dataset_name] = {}
                self._stats[stats_dataset_name]["partitions"] = len(data)

                if materialised:
                    self._stats[stats_dataset_name]["rows"] = sum(
                        int(value.shape[0]) for value in data.values()
                    )

                    column_counts = {int(value.shape[1]) for value in data.values()}
                    if len(column_counts) == 1:
                        self._stats[stats_dataset_name]["columns"] = column_counts.pop()

            else:
                return

            current_dataset = self.datasets.get(dataset_name)

            if current_dataset and not is_spark and not (on_save and is_lazy):
                dataset_file_size = self.get_file_size(current_dataset)
                if dataset_file_size:
                    self._stats[stats_dataset_name]["file_size"] = dataset_file_size

        except ImportError as exc:  # pragma: no cover
            logger.warning(
                "Unable to import dependencies to extract dataset statistics for %s : %s",
                dataset_name,
                exc,
            )
        except Exception as exc:  # pragma: no cover
            logger.warning(
                "[hook: after_dataset_saved] Unable to create statistics for the dataset %s : %s",
                dataset_name,
                exc,
            )

    def get_file_size(self, dataset: Any) -> Union[int, None]:
        """Helper method to return the file size of a dataset.
        For datasets backed by a single file the size of that file is returned.
        For directory-backed datasets, such as partitioned datasets, the sizes
        of all the files in the directory are summed.

        Args:
            dataset: A dataset instance for which we need the file size

        Returns:
            File size for the dataset if available, otherwise None.
        """
        try:
            if hasattr(dataset, "filepath") and dataset.filepath:
                filepath = dataset.filepath
            # Fallback to private '_filepath' for known datasets
            elif hasattr(dataset, "_filepath") and dataset._filepath:
                filepath = dataset._filepath
            # Partitioned datasets expose their directory path instead
            elif hasattr(dataset, "path") and dataset.path:
                filepath = dataset.path
            elif hasattr(dataset, "_path") and dataset._path:
                filepath = dataset._path
            else:
                return None

            fs, path_in_fs = fsspec.core.url_to_fs(str(filepath))
            if not fs.exists(path_in_fs):
                return None

            if fs.isdir(path_in_fs):
                if "file" not in fs.protocol and "local" not in fs.protocol:
                    return None
                return fs.du(path_in_fs, total=True)

            return fs.size(path_in_fs)

        except Exception as exc:  # pragma: no cover
            logger.warning(
                "Unable to get file size for the dataset %s: %s", dataset, exc
            )
            return None

    def format_stats(self, stats: dict) -> dict:
        """Sort the stats extracted from the datasets using the sort order

        Args:
            stats: A dictionary of statistics for a dataset

        Returns: A sorted dictionary based on the sort_order
        """
        # Custom sort order
        sort_order = ["partitions", "rows", "columns", "file_size"]
        return {stat: stats.get(stat) for stat in sort_order if stat in stats}

    def get_stats_dataset_name(self, dataset_name: str) -> str:
        """Get the dataset name for assigning stat values in the dictionary.
        If the dataset name contains transcoded information, strip the transcoding.

        Args:
            dataset_name: name of the dataset

        Returns: Dataset name without any transcoding information
        """

        stats_dataset_name = dataset_name

        # Strip transcoding
        is_transcoded_dataset = TRANSCODING_SEPARATOR in dataset_name
        if is_transcoded_dataset:
            stats_dataset_name = _strip_transcoding(dataset_name)

        return stats_dataset_name


dataset_stats_hook = DatasetStatsHook()
