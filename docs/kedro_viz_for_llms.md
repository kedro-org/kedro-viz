---
description: "Single-page cheatsheet for LLMs and coding agents: CLI commands, catalog metadata, the .viz folder, notebooks, sharing, and common errors with fixes."
---

# Kedro-Viz for LLMs

This page is a single-file cheatsheet for LLMs and coding agents. It covers what an agent needs to start, configure, and share Kedro-Viz in one pass. For everything else, it links to the guides.

<!-- vale Kedro-viz.headings = NO -->

## Fetch documentation as Markdown

<!-- vale Kedro-viz.headings = YES -->

Use [`llms.txt`](llms.txt) as the machine-readable index of these docs. It lists every page with a one-line description. Then fetch documentation in one of these forms:

- **Markdown copy of a page:** take the URL of the page you fetched, remove the trailing `/`, and append `.md`. For example, `.../slice_a_pipeline/` becomes `.../slice_a_pipeline.md`. Every page also links its Markdown copy in its `<head>`, with `rel="alternate"` and `type="text/markdown"`. Build the URL from the page you are on. Do not use its `rel="canonical"` link, which always points to the `stable` version.
- **Content negotiation:** send `Accept: text/markdown, text/html;q=0.9` with a request for any page. Keep the `text/html` fallback. Without it, pages over 2 MB return HTTP 406 instead of Markdown.
- **Everything in one file:** fetch [`llms-full.txt`](llms-full.txt) for every page of these docs in one request.

Kedro itself has its own [`llms.txt`](https://docs.kedro.org/en/stable/llms.txt) and [Kedro for LLMs](https://docs.kedro.org/en/stable/getting-started/kedro_for_llms/) cheatsheet. They cover pipelines, nodes, configuration, and the Data Catalog.

## What Kedro-Viz is

Kedro-Viz is an interactive web app that draws the pipelines of a Kedro project as a graph of nodes and datasets. It reads the project's registered pipelines and Data Catalog, and shows them in two views:

- **Flowchart:** the pipeline structure, with modular pipelines that expand and collapse, layers, tags, dataset previews, and node metadata.
- **Workflow:** the results of the most recent `kedro run`. It shows the status and duration of each node, and the size of each dataset.

Kedro-Viz ships in two forms from the same repository:

Form | Install | Use
---- | ------- | ---
Kedro plugin | `pip install kedro-viz` | Adds `kedro viz` to the Kedro CLI, and `%run_viz` and `NotebookVisualizer` for notebooks
React component | `npm install @quantumblack/kedro-viz` | Embeds the visualisation in a web app. It takes the pipeline JSON as a prop.

Kedro-Viz needs Python 3.11 or later and Kedro 1.0 or later. For the cloud deploy targets, install an extra: `pip install "kedro-viz[aws]"`, `"kedro-viz[azure]"`, or `"kedro-viz[gcp]"`.

## Start Kedro-Viz

Run the command from the root of a Kedro project, the folder that contains `pyproject.toml`:

```bash
kedro viz run                      # same as `kedro viz`; serves http://127.0.0.1:4141/
kedro viz run --pipeline=data_science --env=dev
kedro viz run --autoreload         # restart when a Python, YAML or JSON file changes
kedro viz run --lite               # no project dependencies needed (experimental)
kedro viz run --include-hooks      # run the project's hooks while loading the project
```

`kedro viz run` loads the project and its catalog, but runs no pipeline. To show run results in the Workflow view, or dataset statistics, run `kedro run` first.

## CLI index

Command | Options | Purpose
------- | ------- | -------
`kedro viz run` | `--host` (default `127.0.0.1`), `--port` (default `4141`), `--browser/--no-browser`, `--pipeline/-p`, `--env/-e`, `--params`, `--autoreload/-a`, `--include-hooks`, `--lite`, `--save-file`, `--load-file` | Start a local Kedro-Viz server. If the port is in use, it tries the next four ports.
`kedro viz` | Same as `kedro viz run` | Runs `kedro viz run`.
`kedro viz build` | `--include-previews`, `--include-hooks` | Write a static site to `build/` for any static host, such as GitHub Pages.
`kedro viz deploy` | `--platform` (`aws`, `azure`, or `gcp`), `--endpoint`, `--bucket-name`, `--include-previews`, `--include-hooks` | Build the static site and upload it to a cloud bucket.

`--save-file=<dir>` writes the visualisation data to a folder. `--load-file=<dir>` serves that folder later, without the Kedro project. See the [CLI reference](cli-docs.md) for every option.

## Configure Kedro-Viz in the catalog

Kedro-Viz reads the `kedro-viz` key under a dataset's `metadata` in `catalog.yml`. Kedro itself ignores `metadata`:

```yaml
# conf/base/catalog.yml
companies:
  type: pandas.CSVDataset
  filepath: data/01_raw/companies.csv
  metadata:
    kedro-viz:
      layer: raw            # groups datasets into horizontal layers in the flowchart
      preview_args:         # keyword arguments for the dataset's preview() method
        nrows: 10

customer_ids:
  type: pandas.CSVDataset
  filepath: data/01_raw/customer_ids.csv
  metadata:
    kedro-viz:
      preview: false        # turn off the preview for this dataset
```

Key | Purpose
--- | -------
`layer` | Name of the layer that the dataset belongs to, such as `raw`, `intermediate`, or `primary`. See [How to visualise a Kedro project](kedro-viz_visualisation.md#visualise-layers).
`preview` | `false` turns off the preview for this dataset. Previews are on by default in `kedro viz run`, and off by default in `kedro viz build` and `kedro viz deploy`.
`preview_args` | Arguments passed to the dataset's `preview()` method. For tabular datasets, `nrows` sets the number of rows to show. The default is 5.

A dataset has a preview when its class defines a `preview()` method. Kedro-Datasets classes with a preview include `pandas.CSVDataset`, `pandas.ExcelDataset`, `plotly.JSONDataset`, `plotly.PlotlyDataset`, and `matplotlib.MatplotlibDataset`. To add a preview to a custom dataset, return one of `TablePreview`, `ImagePreview`, `PlotlyPreview`, `JSONPreview`, or `HTMLPreview` from `kedro_datasets._typing`. See [Extend preview to custom datasets](preview_custom_datasets.md).

Nodes can have previews too: pass `preview_fn` to `node()`, with Kedro 1.2.0 or later. See [Preview nodes in Kedro-Viz](preview_nodes.md).

## The `.viz` folder

Kedro-Viz keeps its project files in `.viz/` at the project root:

File | Written by | Contents
---- | ---------- | --------
`.viz/stats.json` | The Kedro-Viz dataset statistics hook, after each `kedro run` | Row count, column count, and file size of each dataset, shown in the metadata panel. Collected for `pandas` and `polars` DataFrames.
`.viz/kedro_pipeline_events.json` | The Kedro-Viz run hook, after each full `kedro run` with `SequentialRunner` | Node statuses, durations, dataset sizes, and errors, shown in the Workflow view.
`.viz/styles.json` | You | Colours for individual nodes, keyed by node name. See [Customise node styling](customise_node_styling.md).

Kedro-Viz registers both hooks automatically when it is installed. To turn them off, add `DISABLE_HOOKS_FOR_PLUGINS = ("kedro-viz",)` to the project's `settings.py`.

## Use Kedro-Viz in a notebook

In a notebook started with `kedro jupyter notebook`, or after `%load_ext kedro.ipython`, use the line magic. It accepts the same options as `kedro viz run`:

```ipython
%run_viz
%run_viz --pipeline=data_science --autoreload
```

Without a Kedro project, show any `Pipeline` object with `NotebookVisualizer`, from Kedro-Viz 11.0.0:

```python
from kedro.pipeline import node, pipeline
from kedro_viz.integrations.notebook import NotebookVisualizer


def clean(raw):
    return raw


NotebookVisualizer(pipeline([node(clean, "raw", "clean")])).show()
```

`NotebookVisualizer` also takes `catalog`, `options` (for example `{"theme": "dark", "height": "600px"}`), `js_url`, and `css_url`. Without a `catalog`, every dataset shows as `MemoryDataset`.

## Share a visualisation

Goal | How
---- | ---
Share a filtered view of a running Kedro-Viz | Copy the browser URL. It records the selected pipeline, filters, and focus mode.
Publish to any static host | `kedro viz build`, then upload the `build/` folder. Serve it over HTTP: opening `index.html` with `file://` does not work. See [Platform-agnostic sharing](platform_agnostic_sharing_with_kedro_viz.md).
Publish to a cloud bucket | `kedro viz deploy --platform=aws --endpoint=<static-website-url> --bucket-name=<bucket>`, with credentials in environment variables. See the [AWS](publish_and_share_kedro_viz_on_aws.md), [Azure](publish_and_share_kedro_viz_on_azure.md), and [GCP](publish_and_share_kedro_viz_on_gcp.md) guides.
Publish from GitHub Actions | Use the [`publish-kedro-viz`](https://github.com/marketplace/actions/publish-kedro-viz-to-github-pages) action to deploy to GitHub Pages.
Share with someone who has Kedro-Viz | `kedro viz run --save-file=my_viz`, then they run `kedro viz run --load-file=my_viz`.

Publishing needs `fsspec>=2023.9.0`. Kedro-Viz does not manage access control or billing: the bucket's own settings do.

## Rules agents often get wrong

- **Layers:** a top-level `layer:` key on a catalog entry stopped working in Kedro 0.19. Put it under `metadata: kedro-viz: layer:`.
- **Experiment tracking:** Kedro-Viz 11.0.0 removed it. `tracking.MetricsDataset`, `tracking.JSONDataset`, and `kedro_viz.integrations.kedro.sqlite_store.SQLiteStore` no longer exist. Use [kedro-mlflow](migrate_experiment_tracking.md) instead.
- **Hooks:** `kedro viz run` does not run the project's own hooks unless you pass `--include-hooks`. Pass it when a hook adds datasets or changes the catalog.
- **Previews when publishing:** `kedro viz build` and `kedro viz deploy` leave out dataset previews. Add `--include-previews` to keep them.
- **Workflow view data:** the run hook skips partial runs and non-sequential runners. It writes no events for runs with `--pipeline`, `--tags`, `--from-nodes`, `--to-nodes`, or other filters. It also writes none for `ParallelRunner` or `ThreadRunner` runs.
- **Node styles:** names in `.viz/styles.json` must match node names, including the namespace, such as `data_processing.clean_data`. Restart Kedro-Viz after you change the file.
- **`--lite`:** it mocks the project's missing imports. Datasets it cannot resolve appear as `UnavailableDataset`. The flowchart shows no layers.
- **Default host:** Kedro-Viz listens on `127.0.0.1`. To reach it from another machine or a container, pass `--host=0.0.0.0`.

## Top errors and fixes

Error or warning | Cause | Fix
---------------- | ----- | ---
`ERROR: Failed to start Kedro-Viz : Could not find the project configuration file 'pyproject.toml' at '<path>'.` | The command ran outside a Kedro project. | Run it from the project root, or serve saved data with `kedro viz run --load-file=<dir>`.
`ERROR: Failed to start Kedro-Viz: the server process exited with exit code <n>. See the error above for details.` | The project failed to load, often because of a missing dependency or a broken pipeline or catalog. | Read the traceback above the message. Install the project's dependencies with `pip install -r requirements.txt`, or try `kedro viz run --lite`.
`Kedro-Viz is running with limited functionality. For the best experience with full functionality, please install the missing Kedro project dependencies: [...]` | `--lite` mocked the listed modules. | Install the listed packages for the full view.
`ValueError: The provided filepath '<path>' does not exist.` | The folder given to `--load-file` does not exist. | Pass a folder written by `--save-file`.
`Port 4141 is already in use. Trying the next port...` | Another process uses the port. | Nothing to do: Kedro-Viz uses the next free port. To pick one, pass `--port`.
`Workflow tracking is disabled during partial pipeline runs ...` | `kedro run` had a filter, such as `--pipeline` or `--tags`. | Run `kedro run` with no filters to fill the Workflow view.
`Workflow tracking is disabled for non-sequential runners. ...` | `kedro run` used `ParallelRunner` or `ThreadRunner`. | Run with the default `SequentialRunner`.
`ERROR: Invalid platform specified. Kedro-Viz supports the following platforms - ('aws', 'azure', 'gcp')` | `kedro viz deploy` had no `--platform`, or an unsupported one. | Pass `--platform=aws`, `azure`, or `gcp`. For other hosts, use `kedro viz build`.
`ERROR: Invalid endpoint specified. ...` | `kedro viz deploy` had no `--endpoint`. | Pass the bucket's static website URL, or use `kedro viz build`.
`Publish and share Kedro-Viz requires fsspec >= 2023.9.0` | An older `fsspec` is installed. | `pip install "fsspec>=2023.9.0"`.

## Where to go next

- [How to visualise a Kedro project](kedro-viz_visualisation.md): the full guide to `kedro viz run`, layers, notebooks, the React component, and the VS Code extension.
- [Visualise pipeline execution with the Workflow view](workflow-view.md): run results, statuses, and errors.
- [Preview datasets overview](preview_datasets.md): every preview type and how to turn previews off.
- [Kedro-Viz CLI reference](cli-docs.md): every command and option.
- [Kedro for LLMs](https://docs.kedro.org/en/stable/getting-started/kedro_for_llms/): the Kedro cheatsheet for agents.
- [`llms.txt`](llms.txt): the machine-readable index of these docs.
