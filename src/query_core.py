"""Shared queries for eight-table converter output."""
import json
from pathlib import Path
from subcategory_taxonomy import effective_measurement_medium, effective_subcategory, normalize_measurement_medium, normalize_subcategory
def normalize_identifier(value):return " ".join(str(value or "").split()).casefold()
def load_database(path):return json.loads(Path(path).read_text(encoding="utf-8"))
def iter_products(database):
 seen=set();families=database.get("families") or [{"family_id":None,"models":database.get("models",[])}]
 for family in families:
  for model in family.get("models",[]):
   for variant in model.get("variants",[]):
    key=variant.get("variant_id") or (model.get("model_id"),variant.get("order_code"))
    if key in seen:continue
    seen.add(key);yield {"family":family,"model":model,"variant":variant}
def search_products(database,subcategory=None,measurement_medium=None):
 canonical=normalize_subcategory(subcategory);medium=normalize_measurement_medium(measurement_medium);products=list(iter_products(database));return [p for p in products if (canonical is None or effective_subcategory(p["model"],p["variant"])==canonical) and (medium is None or effective_measurement_medium(p["model"],p["variant"])==medium)]
def search_product(database,identifier,subcategory=None,measurement_medium=None):
 target=normalize_identifier(identifier)
 for p in search_products(database,subcategory,measurement_medium):
  v=p["variant"];c=(v.get("variant_id"),v.get("order_code"),v.get("product_name"),v.get("secondary_reference"))
  if target in {normalize_identifier(x) for x in c if x is not None}:return p
 if subcategory is not None or measurement_medium is not None:return None
 for family in database.get("families",[]):
  for product in family.get("unclassified_products",[]):
   c=(product.get("variant_id"),product.get("order_code"),product.get("product_name"),product.get("secondary_reference"))
   if target in {normalize_identifier(x) for x in c if x is not None}:return {"family":family,"unclassified_product":product}
 return None
def product_documents(product):
 if not product:return []
 if "unclassified_product" in product:return product["unclassified_product"].get("documents",[])
 return product.get("family",{}).get("documents",[])+product["model"].get("documents",[])+product["variant"].get("documents",[])
