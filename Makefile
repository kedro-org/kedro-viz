.PHONY: package build run pytest e2e-tests lint format-fix format-check lint-check secret-scan security-scan strawberry-server version sign-off

# Paths and settings
PROJECT_PATH ?= demo-project
PYTHONWARNINGS ?= "ignore:Kedro is not yet fully compatible"

# Build and package
build:
	rm -rf dist package/dist package/kedro_viz/html pip-wheel-metadata package/kedro_viz.egg-info
	npm run build
	cp -R dist package/kedro_viz/html

package:
	find . -regex ".*/__pycache__" -exec rm -rf {} +
	find . -regex ".*\.egg-info" -exec rm -rf {} +
	test -f package/kedro_viz/html/index.html || (echo "Built npm package not found; packaging process cancelled."; exit 1)
	cd package && rm -rf build/ dist/
	cd package && python -m build

# Dev server
run:
	PYTHONWARNINGS=$(PYTHONWARNINGS) PYTHONPATH="$(shell pwd)/package" python package/kedro_viz/server.py $(PROJECT_PATH)

# Tests
pytest:
	cd package && PYTHONWARNINGS=$(PYTHONWARNINGS) pytest --cov-fail-under=100

e2e-tests:
	cd package && PYTHONWARNINGS=$(PYTHONWARNINGS) behave

# Linting and formatting
lint: format-fix lint-check

format-fix:
	ruff check --fix
	ruff format

format-check:
	ruff check
	ruff format --check

lint-check:
	ruff check
	mypy --config-file=package/mypy.ini package/kedro_viz package/features
	mypy --disable-error-code abstract --config-file=package/mypy.ini package/tests

# Security and secrets
secret-scan:
	trufflehog --max_depth 1 --exclude_path trufflehog-ignore.txt .

security-scan:
	bandit -ll -q -r kedro_viz

# Versioning
version:
	npm run build:esm
	python3 tools/versioning.py $(VERSION)

# Commit sign-off hook
sign-off:
	echo "git interpret-trailers --if-exists doNothing \c" > .git/hooks/commit-msg
	echo '--trailer "Signed-off-by: $$(git config user.name) <$$(git config user.email)>" \c' >> .git/hooks/commit-msg
	echo '--in-place "$$1"' >> .git/hooks/commit-msg
	chmod +x .git/hooks/commit-msg

serve-docs:
	cd package && uv pip install -e ".[docs]"
	zensical serve --open

build-docs:
	cd package && uv pip install -e ".[docs]"
	zensical build --clean
	$(MAKE) agent-markdown

# Post-build step that makes the Kedro-Viz docs easier for AI agents to read. Run after
# `zensical build`. Writes a Markdown copy of every page and llms-full.txt into site/, checks
# docs/llms.txt against the build and the nav, then stamps the Read the Docs version into the
# links (a no-op outside Read the Docs).
agent-markdown:
	python tools/emit_agent_markdown.py --site-dir=site \
		--canary=kedro-viz_visualisation/index.html \
		--canary-min-chars=8000 \
		--bundle=llms-full.txt \
		--bundle-exclude-prefix=readme \
		--bundle-title="Kedro-Viz documentation" \
		--bundle-summary="All Kedro-Viz documentation in one file. See llms.txt for the curated index." \
		--url-placeholder=https://docs.kedro.org/projects/kedro-viz/en/stable/ \
		--agent-docs="Index: https://docs.kedro.org/projects/kedro-viz/en/stable/llms.txt; full documentation: https://docs.kedro.org/projects/kedro-viz/en/stable/llms-full.txt"
	python tools/check_llms_txt.py
	python tools/stamp_llms_txt.py --placeholder=https://docs.kedro.org/projects/kedro-viz/en/stable/ \
		--site-dir=site --filename=llms.txt --filename=llms-full.txt

# Unit tests for the docs tools in tools/. They are separate from `make pytest`, which runs
# the kedro_viz package tests with a coverage gate.
test-docs-tools:
	python -m pytest tools/tests -p no:cacheprovider

fix-markdownlint:
	npm install -g markdownlint-cli2
	# markdownlint rules are defined in .markdownlint.yaml
	markdownlint-cli2 --config .markdownlint.yaml --fix "/docs/**/*.md"

check-docs:
	cd package && uv pip install --system -e ".[docs]"
	# Zensical has no --strict mode yet, so broken internal links/anchors
	# are not caught at build time; the lychee step in docs-checks.yml checks
	# links (internal + external) in the built site/.
	zensical build --clean
	# Also generates the Markdown for AI agents, and fails if docs/llms.txt is out of
	# date with the nav or the build.
	$(MAKE) agent-markdown
