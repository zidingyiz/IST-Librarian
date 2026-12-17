"""Canonical query entry point for the eight-table knowledge JSON."""
import argparse
from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from query_cli import display_product as _display_product, run_interactive
from query_core import load_database, search_product as _search_product, search_products as _search_products

DATABASE_PATH = Path(__file__).resolve().parents[1] / "MVP_sensor_product_knowledge.json"

def search_product(identifier, subcategory=None, measurement_medium=None):
    return _search_product(database, identifier, subcategory, measurement_medium)

def search_products(subcategory=None, measurement_medium=None):
    return _search_products(database, subcategory, measurement_medium)

def display_product(identifier, subcategory=None, measurement_medium=None):
    return _display_product(database, identifier, subcategory, measurement_medium)

def main() -> int:
    parser = argparse.ArgumentParser(description="Look up products in an eight-table knowledge JSON.")
    parser.add_argument("--database", type=Path, default=DATABASE_PATH, help="Path to the knowledge JSON")
    parser.add_argument("identifier", nargs="?", help="Exact product name, order code, or variant ID")
    args = parser.parse_args()
    try:
        selected_database = load_database(args.database)
    except (OSError, ValueError) as exc:
        parser.error(f"Cannot read {args.database}: {exc}")

    if args.identifier is None:
        run_interactive(selected_database)
        return 0
    return 0 if _display_product(selected_database, args.identifier) is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())

database = load_database(DATABASE_PATH)
