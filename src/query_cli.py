"""Console presentation for products generated from the canonical eight tables."""
from __future__ import annotations
from subcategory_taxonomy import effective_measurement_medium, effective_subcategory
from query_core import product_documents, search_product

def _value(value):return "" if value is None else str(value)
def format_spec(spec):
 name=spec.get("parameter") or "";sub=spec.get("sub_parameter");name=f"{name} ({sub})" if sub else name;value=_value(spec.get("value"));unit=spec.get("unit");return f"{name}: {value} {unit}".rstrip()
def format_dimension(item):
 name=item.get("canonical_parameter") or "";symbol=item.get("dimension_symbol");name=f"{name} ({symbol})" if symbol else name;return f"[{item.get('dimension_id')}] {name}: {_value(item.get('value'))} {_value(item.get('unit'))}".rstrip()
def format_pin(pin):
 description=f" ({pin.get('description')})" if pin.get("description") else "";return f"{pin.get('pin_number')}: {pin.get('function')}{description}"
def display_product(database,identifier,subcategory=None,measurement_medium=None):
 result=search_product(database,identifier,subcategory,measurement_medium)
 if result is None:print("\nProduct not found!");return None
 if "unclassified_product" in result:
  p=result["unclassified_product"];print(f"\nOrder Code: {p.get('order_code')}\nProduct Name: {p.get('product_name')}\nStatus: {p.get('classification_status')}");return result
 model=result["model"];variant=result["variant"]
 print("\n"+"="*70);print(f"Order Code: {variant.get('order_code')}");print(f"Product Name: {variant.get('product_name')}");print(f"Model: {model.get('model_name')}");print(f"Official Subcategory: {effective_subcategory(model,variant)}");print(f"Measurement Medium: {effective_measurement_medium(model,variant)}")
 sections=(("MODEL SPECIFICATIONS",[format_spec(x) for x in model.get("model_specifications",[])]),("MODEL DIMENSIONS",[format_dimension(x) for x in model.get("model_dimensions",[])]),("MODEL PIN ASSIGNMENT",[format_pin(x) for x in model.get("pin_assignment",[])]),("VARIANT SPECIFICATIONS",[format_spec(x) for x in variant.get("variant_specifications",[])]),("VARIANT DIMENSIONS",[format_dimension(x) for x in variant.get("variant_dimensions",[])]),("VARIANT PIN ASSIGNMENT",[format_pin(x) for x in variant.get("pin_assignment",[])]),("DOCUMENTS",[f"{x.get('document_id')}: {x.get('document_name')} [{x.get('relationship_type')}]" for x in product_documents(result)]))
 for title,items in sections:
  print("\n"+"-"*70);print(title);print("-"*70);print("\n".join(items) if items else "None")
 print("="*70);return result
def run_interactive(database):
 while True:
  identifier=input("\nEnter order code/product name/variant ID (q to quit): ").strip()
  if identifier.casefold()=="q":break
  display_product(database,identifier)
