# Web service example

Install the locked dependencies from the root of the release tree. Adapt `ist-librarian.service.example` to the installation path and a dedicated local account. Give that account access to read the application and configuration and to write its installation-specific state under `qwen_product_kb/data/`. Supply credentials through the installation's private configuration. The service listens on loopback by default.

Run `bash deployment/scripts/health_check.sh` from the project root to check a service on local port 8501. The health check does not invoke a model.
