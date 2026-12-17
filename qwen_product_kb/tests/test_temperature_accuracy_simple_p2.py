import copy
import json
import sys
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from build_temperature_accuracy_lookup import build, build_variant, error_bounds, load_rules
from temperature_accuracy_lookup import load_lookup, INPUTS


def spec(parameter, value, sid='S', sub=None):
    return dict(parameter=parameter, value=value, spec_id=sid, sub_parameter=sub, source_document_id='DOC')


def example(code='F0.15', operating='[50,200]'):
    return (dict(model_id='TEST_MODEL', model_specifications=[spec('Sensor Material', 'Platinum')]),
            dict(variant_id='TEST_VARIANT', order_code='TEST', variant_specifications=[spec('Tolerance Class', code), spec('Operating Temperature Range', operating, 'OP')]))


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules(ROOT / 'CSV/Temperature_Accuracy_Standard.csv')

    def test_bounds_positive_and_across_zero(self):
        for lo, hi, a, b, expected in [('50','200','.15','.002',(.25,.55)), ('-30','200','.15','.002',(.15,.55)), ('-50','500','.3','.005',(.3,2.8)), ('-50','600','.6','.01',(.6,6.6)), ('0','150','.1','.0017',(.1,.355))]:
            self.assertEqual(error_bounds(D(lo),D(hi),D(a),D(b)), expected)

    def test_intersection_and_manufacturer_priority(self):
        m,v=example(); r=build_variant(m,v,self.rules)
        self.assertEqual((r['effective_temp_min_c'],r['effective_temp_max_c'],r['effective_min_error_c'],r['effective_max_error_c']), (50,200,.25,.55))
        v['variant_specifications'].append(spec('Accuracy Validity Range','[60,120]','V'))
        r=build_variant(m,v,self.rules)
        self.assertEqual((r['range_basis'],r['effective_temp_min_c'],r['effective_temp_max_c']), ('MANUFACTURER_EXPLICIT',60,120))

    def test_empty_invalid_missing_or_conflicting_operating(self):
        for op in ['[400,600]','[200,50]','unknown']:
            m,v=example(operating=op)
            self.assertFalse(build_variant(m,v,self.rules)['eligible'])
        m,v=example();v['variant_specifications'].append(spec('Operating Temperature Range','[0,150]'))
        self.assertFalse(build_variant(m,v,self.rules)['eligible'])

    def test_special_multiclass_gost_nickel_and_fixed_fail_closed(self):
        for code in ['1/5 IEC 60751 F0.3','1/10 IEC 60751 F0.3','Class K','Customer-specific','GOST 8.625-2006 F0.15','F0.15; F0.3','±3 K']:
            m,v=example(code)
            self.assertFalse(build_variant(m,v,self.rules)['eligible'],code)
        m,v=example();m['model_specifications']=[spec('Sensor Material','Nickel')]
        self.assertFalse(build_variant(m,v,self.rules)['eligible'])

    def test_multiple_validity_and_no_inferred_class(self):
        m,v=example();v['variant_specifications']+= [spec('Accuracy Validity Range','[0,50]'),spec('Accuracy Validity Range','[50,100]')]
        self.assertFalse(build_variant(m,v,self.rules)['eligible'])
        m,v=example();v['variant_specifications']=v['variant_specifications'][1:];v['product_name']='Pt100 F0.15'
        self.assertFalse(build_variant(m,v,self.rules)['eligible'])

    def test_full_dataset_and_stable_build(self):
        a=build(); b=build(); self.assertEqual(a,b)
        self.assertEqual(len(a['variants']),928)
        conflicts={vid for vid,r in a['variants'].items() if r['excluded_reason']=='BLOCKED_NAMESPACE_CONFLICT'}
        self.assertEqual(len(conflicts),19)
        for vid in ['T_V370','T_V385','T_V386','T_V387','T_V332','T_V359','T_V928']:
            self.assertFalse(a['variants'][vid]['eligible'],vid)
        self.assertTrue(all(r['excluded_reason'] for r in a['variants'].values() if not r['eligible']))

    def test_stale_lookup_rejected_after_any_source_change(self):
        # Substitute a temporary root; touch neither the real CSVs nor the JSON.
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name in INPUTS:
                dest=root/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes((ROOT/name).read_bytes())
            lookup=root/'lookup.json';lookup.write_text(json.dumps(build(root)))
            load_lookup(lookup,root)
            for name in ['CSV/Temperature_Accuracy_Standard.csv','CSV/Technical_Specification.csv']:
                target=root/name;original=target.read_bytes();target.write_bytes(original+b'\n')
                with self.assertRaisesRegex(ValueError,'STALE'):load_lookup(lookup,root)
                target.write_bytes(original)
