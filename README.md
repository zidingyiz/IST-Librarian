# IST Librarian

IST Librarian helps users find and compare industrial sensors. It combines structured product filtering, datasheet retrieval, and a Streamlit interface. The application supports guest access and authenticated roles.

## Run locally

Install Python 3.13 and [uv](https://docs.astral.sh/uv/). From the project root, install the locked dependencies and prepare local configuration.

```sh
uv sync --locked --no-install-project
cp qwen_product_kb/.env.example qwen_product_kb/.env
uv run --locked --no-install-project python qwen_product_kb/run_local.py --no-browser
```

Open http://127.0.0.1:8502. The placeholder in the sample configuration lets you start the interface. Model-assisted queries require an authorized DashScope key in your local configuration. Planner Thinking defaults to off. The application initializes local account and session databases as needed.

## Repository layout

- `qwen_product_kb/` contains the application, query pipeline, authentication, and retrieval logic.
- `CSV/`, `MVP_sensor_product_knowledge.json`, and `qwen_product_kb/Source/` contain structured product data and retrieval sources.
- `qwen_product_kb/data/` contains the bundled index pairs and the filter and temperature-accuracy resources required at runtime.
- `src/` contains local data utilities, including the temperature lookup builder and index metadata updater.
- `deployment/` includes a service example and a local health check.

Keep each retrieval manifest with its corresponding vector file. To refresh metadata or rebuild the temperature lookup, inspect the utility's `--help` before running it on a separate working copy. Building embedding vectors requires separately authorized model access.

## Offline smoke tests

```sh
uv run --locked --no-install-project --with pytest pytest -q \
  qwen_product_kb/tests/test_model_role_configuration.py \
  qwen_product_kb/tests/test_auth.py \
  qwen_product_kb/tests/test_db_grounded_filters.py \
  qwen_product_kb/tests/test_temperature_accuracy_simple_p3.py
```

Internal acceptance evidence and replay inputs are maintained in the private engineering archive. See the [application guide](qwen_product_kb/README.md) for maintenance details.

## Historical Classic 25 report

The [August 26, 2026 Classic 25 report](docs/classic-25-historical-report.md) records the questions, answers, and evaluations from an earlier version. Current runs may give different answers, candidates, and evidence. Use the report to reuse the questions and understand past behavior, and evaluate current results against current conditions and evidence.

## Optional WeCom deployment

The Web application can run on its own. WeCom deployments use a separately maintained adapter. The adapter is supplied through private engineering handover after the runtime version and its licenses are confirmed. It is unavailable in this repository.

## Data and licensing

Project code is available under the [MIT License](LICENSE). The license covers the project code. Product data, source documents, and derived indexes are subject to their respective rights and terms.
