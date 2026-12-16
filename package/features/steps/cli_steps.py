"""Behave step definitions for the cli_scenarios feature."""

from pathlib import Path
from time import sleep, time

import requests
import yaml
from behave import given, then, when

from features.steps.sh_run import ChildTerminatingPopen, run

OK_EXIT_CODE = 0


def _create_config_file(context, include_example):
    context.config_file = context.temp_dir / "config.yml"
    context.project_name = "project-dummy"
    root_project_dir = context.temp_dir / context.project_name
    context.root_project_dir = root_project_dir
    config = {
        "project_name": context.project_name,
        "repo_name": context.project_name,
        "output_dir": str(context.temp_dir),
        "python_package": context.project_name.replace("-", "_"),
        "include_example": include_example,
    }
    with context.config_file.open("w") as config_file:
        yaml.dump(config, config_file, default_flow_style=False)


@given("I have prepared a config file with example code")
def create_config_file_with_example(context):
    """Behave step to create a temporary config file
    (given the existing temp directory) and store it in the context.
    """
    _create_config_file(context, include_example=True)


@given("I have run a non-interactive kedro new")
def create_project_from_config_file(context):
    """Behave step to run kedro new given the config I previously created."""
    res = run(
        [context.kedro, "new", "-c", str(context.config_file)],
        env=context.env,
        cwd=str(context.temp_dir),
    )
    assert res.returncode == OK_EXIT_CODE


@given("I have run a non-interactive kedro new with {starter} starter")
def create_project_with_starter(context, starter):
    """Behave step to run kedro new given the config I previously created."""
    res = run(
        [
            context.kedro,
            "new",
            "--starter",
            str(starter),
            "--config",
            str(context.config_file),
        ],
        env=context.env,
        cwd=str(context.temp_dir),
    )

    if res.returncode != OK_EXIT_CODE:
        print(res.stdout)
        print(res.stderr)
        assert False

    # add a consent file to prevent telemetry from prompting for input during e2e test
    telemetry_file = context.root_project_dir / ".telemetry"
    telemetry_file.write_text("consent: false", encoding="utf-8")
    assert res.returncode == OK_EXIT_CODE


@given("I have installed the project's requirements")
def install_project_requirements(context):
    """Install the project and its dependencies from ``pyproject.toml``.

    Starters no longer ship a ``requirements.txt``. The project depends on
    ``kedro-viz``, so the local package is installed in the same command to
    stop pip from replacing it with the release from PyPI.
    """
    viz_package_dir = Path(__file__).resolve().parents[2]
    cmd = [
        context.pip,
        "install",
        str(context.root_project_dir),
        str(viz_package_dir),
    ]
    res = run(cmd, env=context.env)

    if res.returncode != OK_EXIT_CODE:
        print(res.stdout)
        print(res.stderr)
        assert False


@given("I have installed the lower-bound Kedro-viz requirements")
def install_lower_bound_requirements(context):
    cwd = Path(__file__).resolve().parent
    requirements_path = cwd / "lower_requirements.txt"
    # Resolve the lower bounds together with Viz and the starter's dependencies.
    # Separate installs can leave newer binary wheels paired with older NumPy.
    cmd = [
        context.pip,
        "install",
        str(cwd.parents[1]),
        str(context.root_project_dir),
        "-r",
        str(requirements_path),
        "--force-reinstall",
    ]
    res = run(cmd, env=context.env)

    if res.returncode != OK_EXIT_CODE:
        print(res.stdout)
        print(res.stderr)
        assert False

    check_res = run([context.python, "-m", "pip", "check"], env=context.env)
    if check_res.returncode != OK_EXIT_CODE:
        print(check_res.stdout)
        print(check_res.stderr)
        assert False

    # Binary compatibility is not always expressed in package metadata.
    import_res = run(
        [
            context.python,
            "-c",
            "import numpy, pandas, pyarrow, sklearn; "
            "print(numpy.__version__, pandas.__version__, pyarrow.__version__, sklearn.__version__)",
        ],
        env=context.env,
    )
    if import_res.returncode != OK_EXIT_CODE:
        print(import_res.stdout)
        print(import_res.stderr)
        assert False


@given('I have installed kedro version "{version}"')
def install_kedro(context, version):
    """Install Kedro using pip."""
    # add kedro_version to context
    context.kedro_version = version

    if version == "latest":
        cmd = [context.pip, "install", "-U", "kedro"]
    else:
        cmd = [context.pip, "install", "kedro=={}".format(version)]
    res = run(cmd, env=context.env)

    if res.returncode != OK_EXIT_CODE:
        print(res.stdout)
        print(res.stderr)
        assert False


@when("I execute the kedro viz run command")
def exec_viz_command(context):
    """Execute Kedro-Viz command."""
    context.result = ChildTerminatingPopen(
        [context.kedro, "viz", "run", "--no-browser"],
        env=context.env,
        cwd=str(context.root_project_dir),
    )


@when("I execute the kedro viz run command with lite option")
def exec_viz_lite_command(context):
    """Execute Kedro-Viz command."""
    context.result = ChildTerminatingPopen(
        [context.kedro, "viz", "run", "--lite", "--no-browser"],
        env=context.env,
        cwd=str(context.root_project_dir),
    )


def _wait_for_main_response() -> dict | None:
    """Poll ``/api/main`` until it responds; return its JSON body, or ``None``."""
    max_duration = 45  # seconds
    end_by = time() + max_duration

    while time() < end_by:
        try:
            return requests.get("http://localhost:4141/api/main", timeout=5).json()
        except Exception:  # noqa: BLE001
            sleep(2.0)
            continue
    return None


@then("kedro-viz should start successfully")
def check_kedroviz_up(context):
    """Check that Kedro-Viz is up and responding to requests."""
    data_json = _wait_for_main_response()

    try:
        if context.result.poll() is not None:
            _, stderr = context.result.communicate()
            raise AssertionError(
                f"Kedro Viz process exited unexpectedly: {stderr.decode()}"
            )
        if data_json is None:
            raise AssertionError("Kedro Viz did not respond within 45 seconds")
        assert (
            "X_test" == sorted(data_json["nodes"], key=lambda i: i["name"])[0]["name"]
        )
    finally:
        context.result.terminate()


@then("kedro-viz should serve the graph and node metadata successfully")
def check_kedroviz_up_and_node_metadata(context):
    """Check that Kedro-Viz is up, and that a node metadata request also succeeds."""
    data_json = _wait_for_main_response()

    try:
        assert context.result.poll() is None
        if data_json is None:
            raise AssertionError("Kedro Viz did not respond within 45 seconds")
        assert (
            "X_test" == sorted(data_json["nodes"], key=lambda i: i["name"])[0]["name"]
        )

        nodes = data_json["nodes"]
        data_nodes = [node for node in nodes if node.get("type") == "data"]
        node_id = (data_nodes[0] if data_nodes else nodes[0])["id"]

        node_response = requests.get(f"http://localhost:4141/api/nodes/{node_id}")
        assert node_response.status_code == 200, (
            f"Expected node metadata request for node '{node_id}' to succeed, "
            f"got {node_response.status_code}: {node_response.text}"
        )
    finally:
        context.result.terminate()


@then("I store the response from main endpoint")
def get_main_api_response(context):
    max_duration = 45  # 45 seconds
    end_by = time() + max_duration

    while time() < end_by:
        try:
            response = requests.get("http://localhost:4141/api/main", timeout=5)
            context.response = response.json()
            assert response.status_code == 200
        except Exception:  # noqa: BLE001
            sleep(2.0)
            continue
        else:
            break


@then("I compare the responses in regular and lite mode")
def compare_main_api_responses(context):
    regular_mode_response = requests.get("http://localhost:4141/api/main").json()
    assert context.response == regular_mode_response
