"""Edge cases for the snapshot graph builder."""

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from kedro_viz.api.rest.responses.pipelines import (
    DataNodeAPIResponse,
    TaskNodeAPIResponse,
)
from kedro_viz.integrations.kedro.inspection.builders.graph_builder import (
    GraphBuilder,
    _display_name,
)
from kedro_viz.integrations.kedro.inspection.datasource.snapshot_source import (
    build_parameters_from_inputs,
)

if TYPE_CHECKING:
    from kedro.inspection.models import ProjectSnapshot


def _builder(
    snapshot: SimpleNamespace,
    catalog_config: dict[str, Any] | None = None,
    *,
    parameters: dict[str, Any] | None = None,
    layer_by_dataset_name: dict[str, str] | None = None,
    node_extras_by_name: dict[str, Any] | None = None,
) -> GraphBuilder:
    return GraphBuilder(
        cast("ProjectSnapshot", snapshot),
        catalog_config,
        parameters=parameters,
        layer_by_dataset_name=layer_by_dataset_name,
        node_extras_by_name=node_extras_by_name,
    )


def _node(
    name: str,
    inputs: list[str],
    outputs: list[str],
    *,
    func_name: str | None = None,
    namespace: str | None = None,
    tags: set[str] | None = None,
) -> SimpleNamespace:
    local_name = name.removeprefix(f"{namespace}.") if namespace else name
    return SimpleNamespace(
        name=name,
        func_name=func_name or local_name,
        inputs=inputs,
        outputs=outputs,
        namespace=namespace,
        tags=tags or set(),
    )


def _pipeline(name: str, nodes: list[SimpleNamespace]) -> SimpleNamespace:
    outputs = {reference for node in nodes for reference in node.outputs}
    inputs = {reference for node in nodes for reference in node.inputs} - outputs
    return SimpleNamespace(name=name, nodes=nodes, inputs=list(inputs))


def _snapshot(
    pipelines: list[SimpleNamespace],
    datasets: dict[str, SimpleNamespace] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(pipelines=pipelines, datasets=datasets or {})


def _task_node(
    builder: GraphBuilder, pipeline_id: str = "__default__"
) -> TaskNodeAPIResponse:
    node = next(n for n in builder.build(pipeline_id).nodes if n.type == "task")
    assert isinstance(node, TaskNodeAPIResponse)
    return node


def test_task_pipelines_use_task_identity_not_name() -> None:
    pipe_a_node = _node("shared.task", ["a"], ["b"])
    pipe_b_node = _node("shared.task", ["x"], ["y"])
    builder = _builder(
        _snapshot(
            [
                _pipeline("pipe_a", [pipe_a_node]),
                _pipeline("pipe_b", [pipe_b_node]),
            ]
        )
    )

    pipe_a_task = next(
        node for node in builder.build("pipe_a").nodes if node.type == "task"
    )
    pipe_b_task = next(
        node for node in builder.build("pipe_b").nodes if node.type == "task"
    )

    assert pipe_a_task.pipelines == ["pipe_a"]
    assert pipe_b_task.pipelines == ["pipe_b"]


def test_transcoded_dataset_type_is_none() -> None:
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("consume_ds", ["ds@pandas"], ["out"])])],
            {
                "ds@pandas": SimpleNamespace(type="pandas.CSVDataset"),
                "out": SimpleNamespace(type="kedro.io.MemoryDataset"),
            },
        )
    )

    ds_node = next(
        node
        for node in builder.build("__default__").nodes
        if node.type == "data" and node.name == "ds"
    )
    assert isinstance(ds_node, DataNodeAPIResponse)
    assert ds_node.dataset_type is None


def test_transcoded_variants_share_one_dataset_node() -> None:
    builder = _builder(
        _snapshot(
            [
                _pipeline(
                    "__default__",
                    [_node("consume_ds", ["ds@pandas", "ds@spark"], ["out"])],
                )
            ],
            {
                "ds@pandas": SimpleNamespace(type="pandas.CSVDataset"),
                "ds@spark": SimpleNamespace(type="spark.SparkDataset"),
            },
        )
    )

    graph = builder.build("__default__")
    dataset_nodes = [
        node for node in graph.nodes if node.type == "data" and node.name == "ds"
    ]
    assert len(dataset_nodes) == 1
    dataset_id = dataset_nodes[0].id
    assert sum(edge.source == dataset_id for edge in graph.edges) == 1


def test_unregistered_dataset_type_is_synthesized_as_memory_dataset() -> None:
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("produce", ["raw"], ["intermediate"])])],
            {"raw": SimpleNamespace(type="pandas.CSVDataset")},
        )
    )

    nodes = builder.build("__default__").nodes
    memory_node = next(
        n for n in nodes if n.type == "data" and n.name == "intermediate"
    )
    assert isinstance(memory_node, DataNodeAPIResponse)
    assert memory_node.dataset_type == "io.memory_dataset.MemoryDataset"


def test_unresolvable_dataset_type_falls_back_to_the_raw_string() -> None:
    """A type that can't be imported (e.g. a missing dependency in --lite mode) degrades
    gracefully to the raw catalog string instead of failing the whole graph response.
    """
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("consume", ["raw"], ["out"])])],
            {"raw": SimpleNamespace(type="not_a_real_package.NotARealDataset")},
        )
    )

    nodes = builder.build("__default__").nodes
    raw_node = next(n for n in nodes if n.type == "data" and n.name == "raw")
    assert isinstance(raw_node, DataNodeAPIResponse)
    assert raw_node.dataset_type == "not_a_real_package.NotARealDataset"


def test_empty_catalog_type_string_maps_to_none() -> None:
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("consume", ["typeless"], ["out"])])],
            {"typeless": SimpleNamespace(type="")},
        )
    )

    nodes = builder.build("__default__").nodes
    typeless_node = next(n for n in nodes if n.type == "data" and n.name == "typeless")
    assert isinstance(typeless_node, DataNodeAPIResponse)
    assert typeless_node.dataset_type is None


def test_task_parameters_all_parameters_input_returns_full_mapping() -> None:
    """A ``parameters`` input attaches the complete resolved mapping."""
    resolved = {
        "model_options": {"test_size": 0.2},
        "split_options": {"test_size": 0.25},
    }
    builder = _builder(
        _snapshot([_pipeline("__default__", [_node("t", ["parameters"], ["out"])])]),
        parameters=resolved,
    )
    task = _task_node(builder)
    assert task.parameters == resolved


def test_task_parameters_single_param_is_keyed_by_name() -> None:
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("t", ["params:split_options"], [])])]
        ),
        parameters={"split_options": {"test_size": 0.2}},
    )
    task = _task_node(builder)
    assert task.parameters == {"split_options": {"test_size": 0.2}}


def test_task_parameters_dotted_param_resolves_nested_value() -> None:
    builder = _builder(
        _snapshot(
            [
                _pipeline(
                    "__default__",
                    [_node("t", ["params:model_options.test_size"], [])],
                )
            ]
        ),
        parameters={"model_options": {"test_size": 0.2, "random_state": 3}},
    )
    task = _task_node(builder)
    assert task.parameters == {"model_options.test_size": 0.2}


def test_task_parameters_missing_key_is_none_without_failing() -> None:
    builder = _builder(
        _snapshot([_pipeline("__default__", [_node("t", ["params:missing.key"], [])])]),
        parameters={"present": {"key": 1}},
    )
    task = _task_node(builder)
    assert task.parameters == {"missing.key": None}


def test_task_parameters_input_with_dotted_params() -> None:
    """Later ``params:x`` inputs are merged in after a ``parameters`` input."""
    resolved = {
        "model_options": {"test_size": 0.2},
        "other": 1,
    }
    builder = _builder(
        _snapshot(
            [
                _pipeline(
                    "__default__",
                    [
                        _node(
                            "t",
                            ["parameters", "params:model_options.test_size"],
                            [],
                        )
                    ],
                )
            ]
        ),
        parameters=resolved,
    )
    task = _task_node(builder)
    assert task.parameters == {
        "model_options": {"test_size": 0.2},
        "other": 1,
        "model_options.test_size": 0.2,
    }


def test_task_parameters_merge_multiple_param_inputs() -> None:
    builder = _builder(
        _snapshot(
            [
                _pipeline(
                    "__default__",
                    [
                        _node(
                            "t",
                            ["params:split_options", "params:model_options.test_size"],
                            [],
                        )
                    ],
                )
            ]
        ),
        parameters={
            "split_options": {"test_size": 0.25},
            "model_options": {"test_size": 0.2},
        },
    )
    task = _task_node(builder)
    assert task.parameters == {
        "split_options": {"test_size": 0.25},
        "model_options.test_size": 0.2,
    }


def test_task_parameters_preserve_value_types() -> None:
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("t", ["params:split_options"], [])])]
        ),
        parameters={"split_options": {"test_size": 0.2, "shuffle": True, "count": 3}},
    )
    task = _task_node(builder)
    value = task.parameters["split_options"]
    assert isinstance(value["test_size"], float)
    assert isinstance(value["shuffle"], bool)
    assert isinstance(value["count"], int)


@pytest.mark.parametrize(
    ("parameters", "dotted", "expected"),
    [
        ({}, "missing", None),
        ({"a": {"b": 1}}, "a.b", 1),
        ({"a": {"b": 1}}, "a.c", None),
        ({"a": {"b": 1}}, "x.y", None),
        ({"ns.opts": {"lr": 0.1}}, "ns.opts", {"lr": 0.1}),
        ({"ns.opts": {"lr": 0.1}}, "ns.opts.lr", 0.1),
        ({"a": {"b.c": 1}}, "a.b.c", 1),
        ({"a": {"b": 1}, "a.b": 2}, "a.b", 2),
        ({"a.b": 2, "a": {"b": 1}}, "a.b", 1),
        ({"a": {"b": 1}, "a.b": None}, "a.b", None),
    ],
)
def test_resolve_param(parameters: dict[str, Any], dotted: str, expected: Any) -> None:
    assert build_parameters_from_inputs([f"params:{dotted}"], parameters) == {
        dotted: expected
    }


def test_resolve_param_matches_every_name_the_live_context_registers() -> None:
    """Each ``params:`` dataset Kedro registers resolves to the value Kedro gives it."""
    from dataclasses import dataclass

    from fastapi.encoders import jsonable_encoder
    from kedro.framework.context import KedroContext

    @dataclass
    class Options:
        lr: float = 0.1

    parameters = {
        "ns2.opts": {"lr": 0.1, "layers": {"depth": 3}},
        "model": {"count": 3, "head.size": 8},
        "typed": Options(),
        "a": {"b": 1},
        "a.b": 2,
        "empty": None,
    }
    live_context = cast(KedroContext, SimpleNamespace(params=parameters))
    registered = KedroContext._get_parameters(live_context)
    registered.pop("parameters")

    for ref, value in registered.items():
        name = ref.removeprefix("params:")
        assert build_parameters_from_inputs([ref], parameters) == {
            name: jsonable_encoder(value)
        }, ref


def test_parameter_dataset_type_is_none() -> None:
    builder = _builder(
        _snapshot(
            [
                _pipeline(
                    "__default__", [_node("consume", ["params:model_options"], ["out"])]
                )
            ]
        )
    )

    parameter_node = next(
        node for node in builder.build("__default__").nodes if node.type == "parameters"
    )
    assert isinstance(parameter_node, DataNodeAPIResponse)
    assert parameter_node.dataset_type is None


def test_task_node_extras_match_on_explicit_local_name() -> None:
    """A namespaced, explicitly named task matches extras on its local name.

    Mirrors the live loader's ``node._name`` matching, without a live catalog.
    """
    node = _node(
        "ingestion.company_agg",
        ["x"],
        ["y"],
        func_name="aggregate",
        namespace="ingestion",
    )
    builder = _builder(
        _snapshot([_pipeline("__default__", [node])]),
        node_extras_by_name={
            "company_agg": SimpleNamespace(stats={"rows": 5}, styles=None)
        },
    )

    task_node = _task_node(builder)
    assert task_node.node_extras is not None
    assert task_node.node_extras.stats == {"rows": 5}


def test_task_node_extras_match_on_function_name_for_generated_names() -> None:
    """A Kedro-generated name matches extras on the function name, like ``node._func_name``."""
    node = _node(
        "processing.clean_data__a1b2c3d4",
        ["x"],
        ["y"],
        func_name="clean_data",
        namespace="processing",
    )
    builder = _builder(
        _snapshot([_pipeline("__default__", [node])]),
        node_extras_by_name={
            "clean_data": SimpleNamespace(stats=None, styles={"c": 1})
        },
    )

    task_node = _task_node(builder)
    assert task_node.node_extras is not None
    assert task_node.node_extras.styles == {"c": 1}


def test_dataset_node_extras_match_on_base_name() -> None:
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("consume", ["companies"], ["out"])])],
            {"companies": SimpleNamespace(type="pandas.CSVDataset")},
        ),
        node_extras_by_name={
            "companies": SimpleNamespace(stats={"rows": 3}, styles=None)
        },
    )

    dataset_node = next(
        n
        for n in builder.build("__default__").nodes
        if n.type == "data" and n.name == "companies"
    )
    assert isinstance(dataset_node, DataNodeAPIResponse)
    assert dataset_node.node_extras is not None
    assert dataset_node.node_extras.stats == {"rows": 3}


def test_transcoded_dataset_node_extras_match_on_base_name() -> None:
    """Extras still attach to a transcoded dataset, even though its type stays hidden."""
    builder = _builder(
        _snapshot(
            [_pipeline("__default__", [_node("consume_ds", ["ds@pandas"], ["out"])])],
            {"ds@pandas": SimpleNamespace(type="pandas.CSVDataset")},
        ),
        node_extras_by_name={"ds": SimpleNamespace(stats={"rows": 7}, styles=None)},
    )

    ds_node = next(
        n
        for n in builder.build("__default__").nodes
        if n.type == "data" and n.name == "ds"
    )
    assert isinstance(ds_node, DataNodeAPIResponse)
    assert ds_node.dataset_type is None
    assert ds_node.node_extras is not None
    assert ds_node.node_extras.stats == {"rows": 7}


def test_node_without_matching_extras_leaves_node_extras_unset() -> None:
    builder = _builder(
        _snapshot([_pipeline("__default__", [_node("task", ["x"], ["y"])])]),
        node_extras_by_name={
            "unrelated": SimpleNamespace(stats={"rows": 1}, styles=None)
        },
    )

    task_node = _task_node(builder)
    assert task_node.node_extras is None


def test_default_pipeline_id_falls_back_to_first_when_no_default() -> None:
    builder = _builder(
        _snapshot(
            [
                _pipeline("first_pipe", [_node("a", ["x"], ["y"])]),
                _pipeline("second_pipe", [_node("b", ["y"], ["z"])]),
            ]
        )
    )
    assert builder.default_pipeline_id() == "first_pipe"


def test_default_pipeline_id_rejects_empty_snapshot() -> None:
    builder = _builder(_snapshot([]))
    with pytest.raises(ValueError, match="No registered pipelines"):
        builder.default_pipeline_id()


def test_has_pipeline_reports_registered_pipelines() -> None:
    builder = _builder(
        _snapshot([_pipeline("__default__", [_node("a", ["x"], ["y"])])])
    )
    assert builder.has_pipeline("__default__") is True
    assert builder.has_pipeline("nonexistent") is False


def test_pipeline_ids_preserve_declaration_order() -> None:
    builder = _builder(
        _snapshot(
            [
                _pipeline("second", [_node("b", ["y"], ["z"])]),
                _pipeline("first", [_node("a", ["x"], ["y"])]),
            ]
        )
    )
    assert builder.pipeline_ids() == ["second", "first"]


def test_task_and_dataset_tags_aggregate_across_pipelines() -> None:
    """Shared node tags are global across pipeline views."""
    builder = _builder(
        _snapshot(
            [
                _pipeline(
                    "pipe_a", [_node("shared.task", ["ds"], ["out"], tags={"a"})]
                ),
                _pipeline(
                    "pipe_b", [_node("shared.task", ["ds"], ["out"], tags={"b"})]
                ),
            ]
        )
    )

    for view in ("pipe_a", "pipe_b"):
        nodes = builder.build(view).nodes
        task = next(n for n in nodes if n.type == "task")
        dataset = next(n for n in nodes if n.type == "data" and n.name == "ds")
        assert task.tags == ["a", "b"], f"task tags not aggregated in {view}"
        assert dataset.tags == ["a", "b"], f"dataset tags not aggregated in {view}"


def test_source_and_sink_nodes_have_expected_edges() -> None:
    builder = _builder(
        _snapshot(
            [
                _pipeline(
                    "__default__",
                    [
                        _node("make", [], ["produced"]),
                        _node("consume", ["produced"], []),
                    ],
                )
            ]
        )
    )
    graph = builder.build("__default__").model_dump()
    label_by_id = {
        n["id"]: (n["full_name"] if n["type"] == "task" else n["name"])
        for n in graph["nodes"]
    }
    edges = {
        (label_by_id[e["source"]], label_by_id[e["target"]]) for e in graph["edges"]
    }
    assert edges == {("make", "produced"), ("produced", "consume")}


def test_build_rejects_unknown_pipeline_id() -> None:
    """``build()`` raises a clear ``ValueError`` (not an opaque ``KeyError``) for a bad id."""
    builder = _builder(
        _snapshot([_pipeline("__default__", [_node("a", ["x"], ["y"])])])
    )
    with pytest.raises(ValueError, match="Invalid pipeline ID"):
        builder.build("nonexistent")


@pytest.mark.parametrize(
    ("name", "func_name", "namespace", "expected"),
    [
        ("clean_data__a1b2c3d4", "clean_data", None, "clean_data"),
        ("my_node", "build_data", None, "my_node"),
        ("ns.my_node", "build_data", "ns", "my_node"),
        ("ns.clean_data__a1b2c3d4", "clean_data", "ns", "clean_data"),
        ("report__notahex", "build_report", None, "report__notahex"),
        ("report__deadbeef", "build_report", None, "report__deadbeef"),
        ("partial(clean_data)__a1b2c3d4", "<partial>", None, "<partial>"),
        ("partial(clean_data)__a1b2c3d4", "clean_data", None, "clean_data"),
    ],
)
def test_display_name(
    name: str, func_name: str, namespace: str | None, expected: str
) -> None:
    assert _display_name(name, func_name, namespace) == expected


def test_no_catalog_config_yields_empty_layers() -> None:
    builder = _builder(
        _snapshot([_pipeline("__default__", [_node("t", ["x"], ["y"])])])
    )
    graph = builder.build("__default__")
    assert graph.layers == []
    data_nodes = [
        node
        for node in graph.nodes
        if isinstance(node, DataNodeAPIResponse) and node.type == "data"
    ]
    assert data_nodes
    assert all(node.layer is None for node in data_nodes)


def test_layers_from_catalog_config_are_sorted_topologically() -> None:
    snapshot = _snapshot([_pipeline("__default__", [_node("t", ["x"], ["y"])])])
    catalog_config = {
        "x": {"metadata": {"kedro-viz": {"layer": "raw"}}},
        "y": {"metadata": {"kedro-viz": {"layer": "model"}}},
    }
    graph = _builder(snapshot, catalog_config).build("__default__")
    layer_by_name = {
        node.name: node.layer
        for node in graph.nodes
        if isinstance(node, DataNodeAPIResponse) and node.type == "data"
    }
    assert layer_by_name == {"x": "raw", "y": "model"}
    assert graph.layers == ["raw", "model"]


def test_populated_catalog_layers_override_raw_config() -> None:
    """Layer metadata changed by hooks must override the original catalog config."""
    snapshot = _snapshot([_pipeline("__default__", [_node("t", ["x"], ["y"])])])
    catalog_config = {
        "x": {"metadata": {"kedro-viz": {"layer": "raw"}}},
    }
    graph = _builder(
        snapshot,
        catalog_config,
        layer_by_dataset_name={"x": "hooked"},
    ).build("__default__")
    data_nodes = {
        node.name: node
        for node in graph.nodes
        if isinstance(node, DataNodeAPIResponse) and node.type == "data"
    }

    assert data_nodes["x"].layer == "hooked"
    assert graph.layers == ["hooked"]


def test_empty_populated_catalog_layers_remove_raw_config_layers() -> None:
    """A hook that removed every layer is reflected, rather than the raw config winning."""
    snapshot = _snapshot([_pipeline("__default__", [_node("t", ["x"], ["y"])])])
    catalog_config = {
        "x": {"metadata": {"kedro-viz": {"layer": "raw"}}},
    }
    graph = _builder(snapshot, catalog_config, layer_by_dataset_name={}).build(
        "__default__"
    )
    data_nodes = [
        node
        for node in graph.nodes
        if isinstance(node, DataNodeAPIResponse) and node.type == "data"
    ]

    assert all(node.layer is None for node in data_nodes)
    assert graph.layers == []


def test_factory_layer_is_resolved_for_concrete_dataset() -> None:
    snapshot = _snapshot(
        [
            _pipeline(
                "__default__",
                [_node("t", ["processing.int_companies"], ["model"])],
            )
        ]
    )
    catalog_config = {
        "{namespace}.int_{name}": {
            "metadata": {"kedro-viz": {"layer": "intermediate"}}
        },
        "model": {"metadata": {"kedro-viz": {"layer": "model"}}},
    }

    graph = _builder(snapshot, catalog_config).build("__default__")
    layer_by_name = {
        node.name: node.layer
        for node in graph.nodes
        if isinstance(node, DataNodeAPIResponse) and node.type == "data"
    }
    assert layer_by_name["processing.int_companies"] == "intermediate"


def test_factory_layer_does_not_apply_to_parameters() -> None:
    snapshot = _snapshot(
        [
            _pipeline(
                "__default__",
                [_node("t", ["params:model_options"], ["result"])],
            )
        ]
    )
    catalog_config = {
        "{name}": {"metadata": {"kedro-viz": {"layer": "factory"}}},
        "result": {"type": "kedro.io.MemoryDataset"},
    }

    graph = _builder(snapshot, catalog_config).build("__default__")
    parameter = next(
        node
        for node in graph.nodes
        if isinstance(node, DataNodeAPIResponse) and node.type == "parameters"
    )
    assert parameter.layer is None
    assert graph.layers == []


def test_layers_include_all_pipelines_but_exclude_unused_catalog_entries() -> None:
    snapshot = _snapshot(
        [
            _pipeline("pipe_a", [_node("a", ["raw_data"], ["model"])]),
            _pipeline("pipe_b", [_node("b", ["external"], ["report"])]),
        ]
    )
    catalog_config = {
        "raw_data": {"metadata": {"kedro-viz": {"layer": "raw"}}},
        "model": {"metadata": {"kedro-viz": {"layer": "model"}}},
        "external": {"metadata": {"kedro-viz": {"layer": "external"}}},
        "report": {"metadata": {"kedro-viz": {"layer": "reporting"}}},
        "orphan": {"metadata": {"kedro-viz": {"layer": "unused"}}},
    }

    graph = _builder(snapshot, catalog_config).build("pipe_a")
    assert graph.layers == ["external", "raw", "reporting", "model"]


def test_same_named_tasks_in_two_pipelines_keep_dataset_modular_pipelines() -> None:
    """Distinct tasks sharing a name must both contribute to each dataset's modular pipelines.

    Deduplicating the global node set by name alone would drop one task and silently omit its
    namespace from those datasets' ``modular_pipelines`` lists.
    """
    snapshot = _snapshot(
        [
            _pipeline("pipe_a", [_node("ns.shared", ["a"], ["b"], namespace="ns")]),
            _pipeline("pipe_b", [_node("ns.shared", ["c"], ["d"], namespace="ns")]),
        ]
    )
    builder = _builder(snapshot)

    for pipeline_id, datasets in (("pipe_a", ["a", "b"]), ("pipe_b", ["c", "d"])):
        modular_pipelines_by_dataset = {
            node.name: node.modular_pipelines
            for node in builder.build(pipeline_id).nodes
            if isinstance(node, DataNodeAPIResponse) and node.type == "data"
        }
        expected = {name: ["ns"] for name in datasets}
        assert modular_pipelines_by_dataset == expected, pipeline_id


def test_same_id_tasks_in_different_namespaces_keep_dataset_modular_pipelines() -> None:
    snapshot = _snapshot(
        [
            _pipeline("pipe_a", [_node("a.shared", ["x"], ["y"], namespace="a")]),
            _pipeline("pipe_b", [_node("b.shared", ["x"], ["y"], namespace="b")]),
        ]
    )
    builder = _builder(snapshot)
    graphs = {
        pipeline_id: builder.build(pipeline_id) for pipeline_id in ("pipe_a", "pipe_b")
    }

    task_ids = {
        next(node.id for node in graph.nodes if node.type == "task")
        for graph in graphs.values()
    }
    assert len(task_ids) == 1

    for graph in graphs.values():
        modular_pipelines_by_dataset = {
            node.name: node.modular_pipelines
            for node in graph.nodes
            if isinstance(node, DataNodeAPIResponse) and node.type == "data"
        }
        assert modular_pipelines_by_dataset == {"x": ["a", "b"], "y": ["a", "b"]}


def test_dataset_modular_pipelines_union_boundaries_from_each_pipeline() -> None:
    snapshot = _snapshot(
        [
            _pipeline("pipe_a", [_node("a.b.make", ["p"], ["x"], namespace="a.b")]),
            _pipeline("pipe_b", [_node("a.c.use", ["x"], ["q"], namespace="a.c")]),
        ]
    )
    builder = _builder(snapshot)

    for pipeline_id, boundary_field in (("pipe_a", "outputs"), ("pipe_b", "inputs")):
        graph = builder.build(pipeline_id)
        dataset = next(
            node
            for node in graph.nodes
            if isinstance(node, DataNodeAPIResponse)
            and node.type == "data"
            and node.name == "x"
        )
        assert dataset.modular_pipelines == ["a", "a.b", "a.c"]
        assert dataset.id in getattr(graph.modular_pipelines["a"], boundary_field)
