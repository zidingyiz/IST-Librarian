# Application guide

Start the Streamlit application through `run_local.py` as described in the [project README](../README.md). The entry point is `app_query_schema.py`. It uses the V2 query pipeline for candidate selection, evidence retrieval, and answer generation.

The application reads structured data from the repository's `CSV/` and product JSON files. Keep `Source/`, both index directories, `data/filter_field_capabilities.json`, and `data/temperature_accuracy_lookup.generated.json` with the application. Account, conversation, guest, and contact state belongs to each installation.

The temperature lookup builder and index metadata updater live in `../src/`. The metadata updater does not rebuild embeddings. See the root README for the offline smoke tests.
