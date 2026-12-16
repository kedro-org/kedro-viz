import json
import sys
from collections import defaultdict

import fsspec
import pytest
from kedro.io import DataCatalog, MemoryDataset
from kedro.io.core import get_filepath_str


def test_dataset_stats_hook_create(example_dataset_stats_hook_obj):
    # Assert for an instance of defaultdict
    assert hasattr(example_dataset_stats_hook_obj, "_stats")
    assert isinstance(example_dataset_stats_hook_obj._stats, defaultdict)


def test_after_catalog_created(example_dataset_stats_hook_obj, example_catalog):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    # Assert for catalog creation
    assert hasattr(example_dataset_stats_hook_obj, "datasets")
    assert example_dataset_stats_hook_obj.datasets == example_catalog


@pytest.mark.parametrize(
    "dataset_name", ["companies", "companies@pandas1", "model_inputs"]
)
def test_after_dataset_loaded(
    dataset_name, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded(
        dataset_name, example_data_frame
    )

    stats_dataset_name = example_dataset_stats_hook_obj.get_stats_dataset_name(
        dataset_name
    )

    assert stats_dataset_name in example_dataset_stats_hook_obj._stats
    assert example_dataset_stats_hook_obj._stats[stats_dataset_name]["rows"] == int(
        example_data_frame.shape[0]
    )
    assert example_dataset_stats_hook_obj._stats[stats_dataset_name]["columns"] == int(
        example_data_frame.shape[1]
    )


@pytest.mark.parametrize("dataset_name", ["model_inputs"])
def test_after_dataset_saved(
    dataset_name,
    mocker,
    example_dataset_stats_hook_obj,
    example_catalog,
    example_data_frame,
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    # Create a mock object for the 'get_file_size' function
    mock_get_file_size = mocker.Mock()

    # Replace the original 'get_file_size' function with the mock
    mocker.patch(
        "kedro_viz.integrations.kedro.hooks.DatasetStatsHook.get_file_size",
        new=mock_get_file_size,
    )

    # Set the return value of the mock
    mock_get_file_size.return_value = 10

    example_dataset_stats_hook_obj.after_dataset_saved(dataset_name, example_data_frame)

    stats_dataset_name = example_dataset_stats_hook_obj.get_stats_dataset_name(
        dataset_name
    )

    assert stats_dataset_name in example_dataset_stats_hook_obj._stats
    assert example_dataset_stats_hook_obj._stats[stats_dataset_name]["rows"] == int(
        example_data_frame.shape[0]
    )
    assert example_dataset_stats_hook_obj._stats[stats_dataset_name]["columns"] == int(
        example_data_frame.shape[1]
    )
    assert example_dataset_stats_hook_obj._stats[stats_dataset_name]["file_size"] == 10


def test_after_dataset_loaded_polars_data_frame(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    pl = pytest.importorskip("polars")
    data = pl.from_pandas(example_data_frame)
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", data)

    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "rows": data.height,
        "columns": data.width,
    }


def test_after_dataset_loaded_polars_lazy_frame(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    pl = pytest.importorskip("polars")
    data = pl.from_pandas(example_data_frame).lazy()
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", data)

    # rows are not recorded, as counting them would execute the lazy query
    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "columns": example_data_frame.shape[1]
    }


def test_after_dataset_loaded_polars_lazy_frame_keeps_transcoded_rows(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    pl = pytest.importorskip("polars")
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_saved(
        "companies@pandas", example_data_frame
    )
    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies@polars_lazy", pl.from_pandas(example_data_frame).lazy()
    )

    # both frames read the same file, so the row count from the save still applies
    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "rows": example_data_frame.shape[0],
        "columns": example_data_frame.shape[1],
    }


def test_after_dataset_loaded_polars_lazy_frame_without_collect_schema(
    monkeypatch, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    pl = pytest.importorskip("polars")
    data = pl.from_pandas(example_data_frame).lazy()
    # polars before 1.0 has no LazyFrame.collect_schema(), only the columns property
    columns = list(example_data_frame.columns)
    monkeypatch.delattr(pl.LazyFrame, "collect_schema")
    monkeypatch.setattr(pl.LazyFrame, "columns", property(lambda self: columns))
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", data)

    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "columns": example_data_frame.shape[1]
    }


def test_after_dataset_saved_polars_csv_dataset(
    tmp_path, example_dataset_stats_hook_obj, example_data_frame
):
    pl = pytest.importorskip("polars")
    polars_datasets = pytest.importorskip("kedro_datasets.polars")
    dataset = polars_datasets.CSVDataset(
        filepath=(tmp_path / "companies.csv").as_posix()
    )
    data = pl.from_pandas(example_data_frame)
    dataset.save(data)
    example_dataset_stats_hook_obj.after_catalog_created(
        DataCatalog({"companies": dataset})
    )
    example_dataset_stats_hook_obj.after_dataset_saved("companies", data)

    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "rows": data.height,
        "columns": data.width,
        "file_size": (tmp_path / "companies.csv").stat().st_size,
    }


def test_after_dataset_loaded_without_polars(
    mocker, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    # pandas stats are still collected when polars is not installed
    mocker.patch.dict(sys.modules, {"polars": None})
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", example_data_frame)

    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "rows": example_data_frame.shape[0],
        "columns": example_data_frame.shape[1],
    }


def test_after_dataset_loaded_with_dataframe_dict(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies",
        {"part_1": example_data_frame, "part_2": example_data_frame},
    )

    stats = example_dataset_stats_hook_obj._stats["companies"]
    assert stats["partitions"] == 2
    assert stats["rows"] == int(example_data_frame.shape[0]) * 2
    assert stats["columns"] == int(example_data_frame.shape[1])


def test_after_dataset_loaded_with_lazy_dataframe_dict(
    example_dataset_stats_hook_obj, example_catalog
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    def _loader():
        raise AssertionError("lazy partition loaders must not be invoked")

    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies",
        {
            "part_1": _loader,
            "part_2": _loader,
        },
    )

    stats = example_dataset_stats_hook_obj._stats["companies"]
    assert stats["partitions"] == 2
    assert "rows" not in stats
    assert "columns" not in stats


def test_after_dataset_saved_with_dataframe_dict(
    mocker, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    mock_get_file_size = mocker.Mock()
    mock_get_file_size.return_value = 10
    mocker.patch(
        "kedro_viz.integrations.kedro.hooks.DatasetStatsHook.get_file_size",
        new=mock_get_file_size,
    )

    example_dataset_stats_hook_obj.after_dataset_saved(
        "model_inputs",
        {"sheet_1": example_data_frame, "sheet_2": example_data_frame},
    )

    stats = example_dataset_stats_hook_obj._stats["model_inputs"]
    assert stats["partitions"] == 2
    assert stats["rows"] == int(example_data_frame.shape[0]) * 2
    assert stats["columns"] == int(example_data_frame.shape[1])
    assert stats["file_size"] == 10


def test_after_dataset_saved_with_lazy_dataframe_dict_skips_file_size(
    mocker, example_dataset_stats_hook_obj, example_catalog
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    mock_get_file_size = mocker.Mock(return_value=10)
    mocker.patch(
        "kedro_viz.integrations.kedro.hooks.DatasetStatsHook.get_file_size",
        new=mock_get_file_size,
    )

    def _loader():
        raise AssertionError("lazy partition loaders must not be invoked")

    example_dataset_stats_hook_obj.after_dataset_saved(
        "model_inputs",
        {"part_1": _loader, "part_2": _loader},
    )

    assert example_dataset_stats_hook_obj._stats["model_inputs"] == {"partitions": 2}
    mock_get_file_size.assert_not_called()


def test_after_dataset_loaded_with_dataframe_dict_mismatched_columns(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies",
        {
            "part_1": example_data_frame,
            "part_2": example_data_frame[["id"]],
        },
    )

    stats = example_dataset_stats_hook_obj._stats["companies"]
    assert stats["partitions"] == 2
    assert "columns" not in stats


def test_create_dataset_stats_for_partitioned_dataset(
    example_dataset_stats_hook_obj, example_partitioned_dataset
):
    catalog = DataCatalog({"partitioned_data": example_partitioned_dataset})
    example_dataset_stats_hook_obj.after_catalog_created(catalog)

    example_dataset_stats_hook_obj.after_dataset_loaded(
        "partitioned_data", example_partitioned_dataset.load()
    )

    fs, path = fsspec.core.url_to_fs(example_partitioned_dataset._path)
    expected_file_size = sum(fs.size(filepath) for filepath in fs.find(path))

    stats = example_dataset_stats_hook_obj._stats["partitioned_data"]
    assert stats["partitions"] == 2
    assert "rows" not in stats
    assert "columns" not in stats
    assert stats["file_size"] == expected_file_size


def test_create_dataset_stats_resets_stale_columns(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies",
        {
            "part_1": example_data_frame[["id"]],
            "part_2": example_data_frame[["id"]],
        },
    )
    assert example_dataset_stats_hook_obj._stats["companies"]["columns"] == 1

    example_dataset_stats_hook_obj.after_dataset_saved(
        "companies",
        {
            "part_1": example_data_frame[["id"]],
            "part_2": example_data_frame,
        },
    )

    stats = example_dataset_stats_hook_obj._stats["companies"]
    assert stats["partitions"] == 2
    assert "columns" not in stats


def test_create_dataset_stats_resets_when_lazy(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies",
        {"part_1": example_data_frame, "part_2": example_data_frame},
    )
    assert "rows" in example_dataset_stats_hook_obj._stats["companies"]

    def _loader():
        raise AssertionError("lazy partition loaders must not be invoked")

    example_dataset_stats_hook_obj.after_dataset_saved(
        "companies",
        {"part_1": _loader, "part_2": _loader},
    )

    assert example_dataset_stats_hook_obj._stats["companies"] == {"partitions": 2}


def test_create_dataset_stats_resets_when_dataframe(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies@pandas1",
        {"part_1": example_data_frame, "part_2": example_data_frame},
    )
    assert "partitions" in example_dataset_stats_hook_obj._stats["companies"]

    example_dataset_stats_hook_obj.after_dataset_saved("companies", example_data_frame)

    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "rows": int(example_data_frame.shape[0]),
        "columns": int(example_data_frame.shape[1]),
    }


@pytest.mark.parametrize("data", [{}, [1, 2, 3], "not_a_dataframe", {"a": 1}])
def test_create_dataset_stats_unsupported_data(
    data, example_dataset_stats_hook_obj, example_catalog
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)

    example_dataset_stats_hook_obj.after_dataset_loaded("companies", data)

    assert "companies" not in example_dataset_stats_hook_obj._stats


def test_after_dataset_loaded_polars_lazy_frame_drops_partition_stats(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    pl = pytest.importorskip("polars")
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies",
        {"part_1": example_data_frame, "part_2": example_data_frame},
    )
    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies", pl.from_pandas(example_data_frame).lazy()
    )

    # the summed partition rows do not describe the lazy frame, so they are dropped
    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "columns": example_data_frame.shape[1]
    }


def _fake_pyspark_modules(mocker):
    class FakeSparkDataFrame:
        def __init__(self, columns):
            self.columns = columns
            self.count_called = False

        def count(self):
            self.count_called = True
            return 0

    class FakeConnectDataFrame:
        def __init__(self, columns):
            self.columns = columns
            self.count_called = False

        def count(self):
            self.count_called = True
            return 0

    fake_ps = type(sys)("pyspark.sql")
    fake_ps.DataFrame = FakeSparkDataFrame
    fake_connect = type(sys)("pyspark.sql.connect.dataframe")
    fake_connect.DataFrame = FakeConnectDataFrame
    mocker.patch.dict(
        sys.modules,
        {"pyspark.sql": fake_ps, "pyspark.sql.connect.dataframe": fake_connect},
    )
    return FakeSparkDataFrame, FakeConnectDataFrame


def test_after_dataset_loaded_spark_dataframe(
    mocker, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    fake_spark_df_cls, _ = _fake_pyspark_modules(mocker)
    data = fake_spark_df_cls(list(example_data_frame.columns))
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", data)

    # rows are not recorded, as counting them would trigger a Spark job
    assert not data.count_called
    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "columns": example_data_frame.shape[1]
    }


def test_after_dataset_loaded_spark_connect_dataframe(
    mocker, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    _, fake_connect_df_cls = _fake_pyspark_modules(mocker)
    data = fake_connect_df_cls(list(example_data_frame.columns))
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", data)

    assert not data.count_called
    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "columns": example_data_frame.shape[1]
    }


def test_after_dataset_saved_spark_dataframe_skips_file_size(
    mocker, tmp_path, example_dataset_stats_hook_obj, example_data_frame
):
    fake_spark_df_cls, _ = _fake_pyspark_modules(mocker)
    spark_dir = tmp_path / "companies.parquet"
    spark_dir.mkdir()
    (spark_dir / "part-00000.parquet").write_bytes(b"spark-data")
    (spark_dir / "_SUCCESS").write_bytes(b"")

    class FakeSparkDataset:
        _filepath = str(spark_dir)

    get_file_size_spy = mocker.spy(example_dataset_stats_hook_obj, "get_file_size")
    example_dataset_stats_hook_obj.after_catalog_created(
        DataCatalog({"companies": FakeSparkDataset()})
    )
    data = fake_spark_df_cls(list(example_data_frame.columns))
    example_dataset_stats_hook_obj.after_dataset_saved("companies", data)

    assert not data.count_called
    get_file_size_spy.assert_not_called()
    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "columns": example_data_frame.shape[1],
    }


def test_after_dataset_loaded_spark_dataframe_keeps_transcoded_rows(
    mocker, tmp_path, example_dataset_stats_hook_obj, example_data_frame
):
    fake_spark_df_cls, _ = _fake_pyspark_modules(mocker)
    csv_path = tmp_path / "companies.csv"
    example_data_frame.to_csv(csv_path, index=False)

    class FakeFileDataset:
        filepath = str(csv_path)

    catalog = DataCatalog({"companies@pandas": FakeFileDataset()})
    example_dataset_stats_hook_obj.after_catalog_created(catalog)
    example_dataset_stats_hook_obj.after_dataset_saved(
        "companies@pandas", example_data_frame
    )
    spark_df = fake_spark_df_cls(list(example_data_frame.columns))
    example_dataset_stats_hook_obj.after_dataset_loaded("companies@spark", spark_df)

    assert not spark_df.count_called
    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "rows": example_data_frame.shape[0],
        "columns": example_data_frame.shape[1],
        "file_size": csv_path.stat().st_size,
    }


def test_before_pipeline_run_resets_stats(
    example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", example_data_frame)
    assert "companies" in example_dataset_stats_hook_obj._stats

    example_dataset_stats_hook_obj.before_pipeline_run()
    assert example_dataset_stats_hook_obj._stats == {}


def test_after_dataset_loaded_spark_dataframe_drops_partition_stats(
    mocker, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    fake_spark_df_cls, _ = _fake_pyspark_modules(mocker)
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies",
        {"part_1": example_data_frame, "part_2": example_data_frame},
    )
    example_dataset_stats_hook_obj.after_dataset_loaded(
        "companies", fake_spark_df_cls(list(example_data_frame.columns))
    )

    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "columns": example_data_frame.shape[1]
    }


def test_after_dataset_loaded_without_pyspark(
    mocker, example_dataset_stats_hook_obj, example_catalog, example_data_frame
):
    mocker.patch.dict(
        sys.modules, {"pyspark.sql": None, "pyspark.sql.connect.dataframe": None}
    )
    example_dataset_stats_hook_obj.after_catalog_created(example_catalog)
    example_dataset_stats_hook_obj.after_dataset_loaded("companies", example_data_frame)

    assert example_dataset_stats_hook_obj._stats["companies"] == {
        "rows": example_data_frame.shape[0],
        "columns": example_data_frame.shape[1],
    }


@pytest.mark.parametrize("dataset_name", ["companies", "companies@pandas1"])
def test_after_pipeline_run(
    dataset_name,
    example_dataset_stats_hook_obj,
    example_data_frame,
    mocker,
    setup_kedro_project,
    caplog,
):
    mocker.patch(
        "kedro_viz.integrations.kedro.hooks._find_kedro_project",
        return_value=setup_kedro_project,
    )
    stats_dataset_name = example_dataset_stats_hook_obj.get_stats_dataset_name(
        dataset_name
    )
    example_dataset_stats_hook_obj._stats = {
        stats_dataset_name: {
            "rows": int(example_data_frame.shape[0]),
            "columns": int(example_data_frame.shape[1]),
        }
    }
    expected_stats_file_path = setup_kedro_project / ".viz/stats.json"
    example_dataset_stats_hook_obj.after_pipeline_run()

    # Check if stats.json file is created
    assert expected_stats_file_path.exists()

    # Verify the contents of the stats.json file
    with expected_stats_file_path.open("r", encoding="utf8") as file:
        data = json.load(file)

    assert data == example_dataset_stats_hook_obj._stats

    # stats file should not get created if it is not a valid kedro project path
    mocker.patch(
        "kedro_viz.integrations.kedro.hooks._find_kedro_project",
        return_value=None,
    )
    example_dataset_stats_hook_obj.after_pipeline_run()
    assert "Could not find a Kedro project to create stats file" in caplog.text


@pytest.mark.parametrize(
    "dataset",
    [MemoryDataset()],
)
def test_get_file_size(dataset, example_dataset_stats_hook_obj, example_csv_dataset):
    assert example_dataset_stats_hook_obj.get_file_size(dataset) is None
    file_path = get_filepath_str(
        example_csv_dataset._filepath, example_csv_dataset._protocol
    )
    assert example_dataset_stats_hook_obj.get_file_size(
        example_csv_dataset
    ) == example_csv_dataset._fs.size(file_path)


def test_get_file_size_file_does_not_exist(example_dataset_stats_hook_obj, mocker):
    class MockDataset:
        def __init__(self):
            self._filepath = "/non/existent/path.csv"

    mock_dataset = MockDataset()
    mock_fs = mocker.Mock()
    mock_fs.exists.return_value = False

    mocker.patch(
        "fsspec.core.url_to_fs",
        return_value=(mock_fs, "/non/existent/path.csv"),
    )

    # Call get_file_size and expect it to return None
    file_size = example_dataset_stats_hook_obj.get_file_size(mock_dataset)
    assert file_size is None


def test_get_file_size_public_filepath(example_dataset_stats_hook_obj, mocker):
    class MockDataset:
        def __init__(self):
            self.filepath = "/path/to/existing/file.csv"

    mock_dataset = MockDataset()

    # Mock fs.exists to return True
    mock_fs = mocker.Mock()
    mock_fs.exists.return_value = True
    mock_fs.isdir.return_value = False
    mock_fs.size.return_value = 456

    mocker.patch(
        "fsspec.core.url_to_fs",
        return_value=(mock_fs, "/path/to/existing/file.csv"),
    )

    # Call get_file_size and expect it to return the mocked file size
    file_size = example_dataset_stats_hook_obj.get_file_size(mock_dataset)
    assert file_size == 456


def test_get_file_size_partitioned_dataset(
    example_dataset_stats_hook_obj, example_partitioned_dataset
):
    fs, path = fsspec.core.url_to_fs(example_partitioned_dataset._path)
    expected_file_size = sum(fs.size(filepath) for filepath in fs.find(path))

    assert (
        example_dataset_stats_hook_obj.get_file_size(example_partitioned_dataset)
        == expected_file_size
    )


def test_get_file_size_directory_with_public_path(
    example_dataset_stats_hook_obj, tmp_path
):
    class MockDataset:
        def __init__(self, path):
            self.path = path

    directory = tmp_path / "partitioned"
    directory.mkdir()
    (directory / "part_1.csv").write_text("a,b\n1,2\n", encoding="utf8")
    (directory / "part_2.csv").write_text("a,b\n3,4\n", encoding="utf8")

    mock_dataset = MockDataset(directory.as_posix())
    expected_file_size = sum(
        (directory / filename).stat().st_size
        for filename in ("part_1.csv", "part_2.csv")
    )

    assert (
        example_dataset_stats_hook_obj.get_file_size(mock_dataset) == expected_file_size
    )


def test_get_file_size_directory_remote(example_dataset_stats_hook_obj, mocker):
    class MockDataset:
        def __init__(self):
            self._path = "s3://bucket/partitioned"

    mock_fs = mocker.Mock()
    mock_fs.exists.return_value = True
    mock_fs.isdir.return_value = True
    mock_fs.protocol = "s3"

    mocker.patch(
        "fsspec.core.url_to_fs",
        return_value=(mock_fs, "bucket/partitioned"),
    )

    assert example_dataset_stats_hook_obj.get_file_size(MockDataset()) is None
    mock_fs.du.assert_not_called()
