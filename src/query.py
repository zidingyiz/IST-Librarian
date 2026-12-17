"""Canonical query entry point for the eight-table knowledge JSON."""
from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from query_cli import display_product as _display_product, run_interactive
from query_core import load_database, search_product as _search_product, search_products as _search_products

DATABASE_PATH = Path(__file__).resolve().parents[1] / "MVP_sensor_product_knowledge.json"
database = load_database(DATABASE_PATH)

def search_product(identifier, subcategory=None, measurement_medium=None):
    return _search_product(database, identifier, subcategory, measurement_medium)

def search_products(subcategory=None, measurement_medium=None):
    return _search_products(database, subcategory, measurement_medium)

def display_product(identifier, subcategory=None, measurement_medium=None):
    return _display_product(database, identifier, subcategory, measurement_medium)

if __name__ == "__main__":
    run_interactive(database)
