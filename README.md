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
- `src/` contains the eight-table converter, product lookup, temperature lookup builder, and index metadata updater.
- `deployment/` includes a service example and a local health check.

Keep each retrieval manifest with its corresponding vector file. To refresh metadata or rebuild the temperature lookup, inspect the utility's `--help` before running it on a separate working copy. Building embedding vectors requires separately authorized model access.

## Convert the eight CSV tables and look up a product

Run these commands from the repository root with Python 3.13. The converter and product lookup use the standard library and run offline.

```sh
mkdir -p /tmp/ist-catalog
python3 src/eight_table_converter.py --csv-dir CSV --output /tmp/ist-catalog/products.json
python3 src/query.py --database /tmp/ist-catalog/products.json 'LFS1k0.1505.6w.B.010-6'
python3 src/query.py --database /tmp/ist-catalog/products.json 103856
```

Both queries select the same variant. The lookup shows model and variant specifications, dimensions, pin assignments, and linked documents where available. Names and order codes are exact matches after case and whitespace normalization. Leave out the identifier for an interactive prompt. Leave out `--database` to read the JSON distributed at the repository root.

Use a staging output path and resolve any reported CSV header, key, or relationship errors before moving a catalog forward. The converter writes product JSON. Runtime index files and the temperature-accuracy lookup are updated through their own utilities.

## Offline smoke tests

```sh
uv run --locked --no-install-project --with pytest pytest -q \
  qwen_product_kb/tests/test_model_role_configuration.py \
  qwen_product_kb/tests/test_auth.py \
  qwen_product_kb/tests/test_db_grounded_filters.py \
  qwen_product_kb/tests/test_temperature_accuracy_simple_p3.py
```

Internal acceptance evidence and replay inputs are maintained in the private engineering archive. See the [application guide](qwen_product_kb/README.md) for maintenance details.

## Optional WeCom deployment

The Web application can run on its own. WeCom deployments use a separately maintained adapter. The adapter is supplied through private engineering handover after the runtime version and its licenses are confirmed. It is unavailable in this repository.

## Data and licensing

The product tables, retrieval text, and vector indexes are bundled for private validation. Redistribution of these assets requires separate approval. Project code is available under the [MIT License](LICENSE). That license covers project code. The bundled product data and indexes require separate redistribution approval.
