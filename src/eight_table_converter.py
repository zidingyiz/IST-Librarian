"""Convert the canonical eight-table CSV schema into queryable JSON."""
from __future__ import annotations
import argparse, csv, json
from collections import defaultdict
from pathlib import Path
from subcategory_taxonomy import (
    effective_measurement_medium,
    effective_subcategory,
    normalize_measurement_medium,
    normalize_subcategory,
)

TABLES = {
 "families":("Family_Model.csv","family_id",{"family_id","Family_name","Category"}),
 "models":("product_model.csv","model_id",{"model_id","model_name","Belongs_to_family","subcategory","measurement_medium"}),
 "variants":("Product_variant.csv","variant",{"variant","order_code","product_name","Belongs_to_model","secondary_reference","construction_code","sensor_side","packaging_type","packaging_availability","classification_status","subcategory","measurement_medium"}),
 "specifications":("Technical_Specification.csv","Spec_id",{"Spec_id","entity_id","entity_type (model/variant)","Parameter group","Parameter","Sub_parameter","Value","Unit","Source document"}),
 "dimensions":("Dimension.csv","dimension_id",{"dimension_id","source_spec_id","entity_id","entity_type","canonical_parameter","dimension_symbol","sub_parameter","value","unit","tolerance","condition","source_document","original_source_row"}),
 "pins":("pin_assignment.csv","pin_id",{"pin_id","entity_id","entity_type","pin_number","function","description","source_document"}),
 "documents":("Document_Metadata.csv","Document_id",{"Document_id","Document_name","Type"}),
 "relationships":("document_Variant_relationship.csv","Relationship_id",{"Relationship_id","Document_id","entity_id","entity_type","relationship_type","confidence","reason"}),
}
def clean(value):
 if value is None:return None
 text=" ".join(str(value).replace("（","(").replace("）",")").split()).strip();return text or None
def load_table(root,definition):
 filename,pk,required=definition
 with (root/filename).open(encoding="utf-8-sig",newline="") as f:
  reader=csv.DictReader(f);missing=required-set(reader.fieldnames or [])
  if missing:raise ValueError(f"{filename} missing columns: {sorted(missing)}")
  rows=list(reader)
 keys=[r[pk] for r in rows]
 if any(not k for k in keys) or len(keys)!=len(set(keys)):raise ValueError(f"{filename} has empty or duplicate primary keys")
 return rows
def load_eight_tables(csv_dir):
 root=Path(csv_dir);return {name:load_table(root,definition) for name,definition in TABLES.items()}
def validate_foreign_keys(d):
 fids={r["family_id"] for r in d["families"]};mids={r["model_id"] for r in d["models"]};vids={r["variant"] for r in d["variants"]};entities=fids|mids|vids;specids={r["Spec_id"] for r in d["specifications"]};docids={r["Document_id"] for r in d["documents"]};errors=[];warnings=[]
 errors += [f"model {r['model_id']}" for r in d["models"] if r["Belongs_to_family"] not in fids]
 errors += [f"variant {r['variant']}" for r in d["variants"] if r["Belongs_to_model"] and r["Belongs_to_model"] not in mids]
 errors += [f"spec {r['Spec_id']}" for r in d["specifications"] if r["entity_id"] not in entities]
 errors += [f"dimension {r['dimension_id']} entity" for r in d["dimensions"] if r["entity_id"] not in entities]
 warnings += [f"dimension {r['dimension_id']} references historical/missing spec {r['source_spec_id']}" for r in d["dimensions"] if r["source_spec_id"] and r["source_spec_id"] not in specids]
 errors += [f"pin {r['pin_id']}" for r in d["pins"] if r["entity_id"] not in entities]
 errors += [f"spec {r['Spec_id']} source document" for r in d["specifications"] if r["Source document"] and r["Source document"] not in docids]
 errors += [f"dimension {r['dimension_id']} source document" for r in d["dimensions"] if r["source_document"] and r["source_document"] not in docids]
 errors += [f"pin {r['pin_id']} source document" for r in d["pins"] if r["source_document"] and r["source_document"] not in docids]
 errors += [f"relationship {r['Relationship_id']} document" for r in d["relationships"] if r["Document_id"] not in docids]
 errors += [f"relationship {r['Relationship_id']} entity" for r in d["relationships"] if r["entity_id"] not in entities]
 if errors:raise ValueError("Foreign-key validation failed: "+", ".join(errors[:50]))
 return warnings
def convert_spec(r):return {"spec_id":r["Spec_id"],"entity_type":clean(r["entity_type (model/variant)"]),"parameter_group":clean(r["Parameter group"]),"parameter":clean(r["Parameter"]),"sub_parameter":clean(r["Sub_parameter"]),"value":clean(r["Value"]),"unit":clean(r["Unit"]),"source_document_id":clean(r["Source document"])}
def convert_dimension(r):return {k:clean(r[k]) for k in ("dimension_id","source_spec_id","entity_type","canonical_parameter","dimension_symbol","sub_parameter","value","unit","tolerance","condition","source_document","original_source_row")}
def convert_pin(r):return {"pin_id":r["pin_id"],"entity_type":clean(r["entity_type"]),"pin_number":clean(r["pin_number"]),"function":clean(r["function"]),"description":clean(r["description"]),"source_document_id":clean(r["source_document"])}
def build_knowledge(csv_dir="CSV"):
 d=load_eight_tables(csv_dir);warnings=validate_foreign_keys(d);specs=defaultdict(list);dims=defaultdict(list);pins=defaultdict(list);rels=defaultdict(list);docs={r["Document_id"]:r for r in d["documents"]}
 for r in d["specifications"]:specs[r["entity_id"]].append(convert_spec(r))
 for r in d["dimensions"]:dims[r["entity_id"]].append(convert_dimension(r))
 for r in d["pins"]:pins[r["entity_id"]].append(convert_pin(r))
 for r in d["relationships"]:
  doc=docs[r["Document_id"]];rels[r["entity_id"]].append({"relationship_id":r["Relationship_id"],"document_id":r["Document_id"],"document_name":clean(doc["Document_name"]),"document_type":clean(doc["Type"]),"entity_type":clean(r["entity_type"]),"relationship_type":clean(r["relationship_type"]),"confidence":clean(r["confidence"]),"reason":clean(r["reason"])})
 vbm=defaultdict(list);unclassified=[]
 for r in d["variants"]:(vbm[r["Belongs_to_model"]].append(r) if r["Belongs_to_model"] else unclassified.append(r))
 mbf=defaultdict(list)
 for r in d["models"]:mbf[r["Belongs_to_family"]].append(r)
 result={"schema_version":"2.0-eight-table","validation_warnings":{"historical_missing_dimension_source_spec_count":len(warnings),"samples":warnings[:20]},"families":[],"documents":[{"document_id":r["Document_id"],"document_name":clean(r["Document_name"]),"document_type":clean(r["Type"])} for r in d["documents"]]}
 for f in d["families"]:
  fj={"family_id":f["family_id"],"name":clean(f["Family_name"]),"category":clean(f["Category"]),"documents":rels[f["family_id"]],"models":[],"unclassified_products":[]}
  for m in mbf[f["family_id"]]:
   mj={"model_id":m["model_id"],"model_name":clean(m["model_name"]),"subcategory":normalize_subcategory(clean(m["subcategory"])),"measurement_medium":normalize_measurement_medium(clean(m["measurement_medium"])),"model_specifications":specs[m["model_id"]],"model_dimensions":dims[m["model_id"]],"pin_assignment":pins[m["model_id"]],"documents":rels[m["model_id"]],"variants":[]}
   if mj["measurement_medium"] is None:mj.pop("measurement_medium")
   for v in vbm[m["model_id"]]:
    vj={"variant_id":v["variant"],"order_code":clean(v["order_code"]),"product_name":clean(v["product_name"]),"secondary_reference":clean(v["secondary_reference"]),"construction_code":clean(v["construction_code"]),"sensor_side":clean(v["sensor_side"]),"packaging_type":clean(v["packaging_type"]),"packaging_availability":clean(v["packaging_availability"]),"classification_status":clean(v["classification_status"]),"subcategory":normalize_subcategory(clean(v["subcategory"])),"measurement_medium":normalize_measurement_medium(clean(v["measurement_medium"])),"variant_specifications":specs[v["variant"]],"variant_dimensions":dims[v["variant"]],"pin_assignment":pins[v["variant"]],"documents":rels[v["variant"]]}
    if vj["subcategory"] is None:vj.pop("subcategory")
    if vj["measurement_medium"] is None:vj.pop("measurement_medium")
    vj["effective_subcategory"]=effective_subcategory(mj,vj);effective_medium=effective_measurement_medium(mj,vj)
    if effective_medium is not None:vj["effective_measurement_medium"]=effective_medium
    mj["variants"].append(vj)
   fj["models"].append(mj)
  prefix=f["family_id"].split("_F",1)[0]+"_V" if "_F" in f["family_id"] else None
  for v in unclassified:
   if prefix and v["variant"].startswith(prefix):
    product={"variant_id":v["variant"],"order_code":clean(v["order_code"]),"product_name":clean(v["product_name"]),"secondary_reference":clean(v["secondary_reference"]),"classification_status":clean(v["classification_status"]) or "unclassified","subcategory":normalize_subcategory(clean(v["subcategory"])),"measurement_medium":normalize_measurement_medium(clean(v["measurement_medium"])),"technical_specifications":specs[v["variant"]],"dimensions":dims[v["variant"]],"pin_assignment":pins[v["variant"]],"documents":rels[v["variant"]]}
    if product["measurement_medium"] is None:product.pop("measurement_medium")
    fj["unclassified_products"].append(product)
  result["families"].append(fj)
 return result
def main(default_output="MVP_sensor_product_knowledge.json"):
 p=argparse.ArgumentParser();p.add_argument("--csv-dir",default="CSV");p.add_argument("--output",default=default_output);a=p.parse_args();Path(a.output).write_text(json.dumps(build_knowledge(a.csv_dir),ensure_ascii=False,indent=2),encoding="utf-8");print(f"{a.output} generated from all eight canonical tables")
if __name__=="__main__":main()
