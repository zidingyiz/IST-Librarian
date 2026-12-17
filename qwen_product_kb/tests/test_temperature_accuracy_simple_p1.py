import unittest
from temperature_accuracy_canonical import normalize_accuracy


class CanonicalTests(unittest.TestCase):
    def test_safe_aliases_and_idempotence(self):
        for raw in ['IEC60751 F0.15', 'IEC 60751 F0.15', 'iec\u00a060751  F0.15', 'IEC  60751 F0.15']:
            r = normalize_accuracy(raw, 'PLATINUM')
            self.assertEqual((r['standard_namespace'], r['iec_rule_code'], r['ist_class']), ('IEC_60751', 'F0.15', 'A'))
            twice = normalize_accuracy(r['canonical_display_value'], 'PLATINUM')
            self.assertEqual(twice['canonical_display_value'], r['canonical_display_value'])

    def test_editions_are_retained(self):
        for raw in ['IEC 60751:2008 F0.15', 'IEC 60751 (2008) F0.15']:
            self.assertEqual(normalize_accuracy(raw, 'PLATINUM')['standard_edition'], '2008')
        self.assertEqual(normalize_accuracy('IEC 60751:2022 F0.15', 'PLATINUM')['excluded_reason'], 'UNSUPPORTED_EDITION')

    def test_special_and_other_systems_never_join(self):
        for raw in ['1/5 IEC 60751 F0.3', '1/10 IEC 60751 F0.3', 'Class K', 'Customer-specific', 'GOST 8.625-2006 F0.15', '±0.2 K', 'F0.15; F0.3']:
            self.assertIsNone(normalize_accuracy(raw, 'PLATINUM')['iec_rule_code'], raw)
        self.assertEqual(normalize_accuracy('IEC60751 F0.15', 'NICKEL')['excluded_reason'], 'BLOCKED_NAMESPACE_CONFLICT')
        self.assertIsNone(normalize_accuracy('F0.15', 'SEMICONDUCTOR')['iec_rule_code'])

    def test_mapping_roles_and_mismatch(self):
        for code, label in [('F0.1','Y'), ('F0.15','A'), ('F0.3','B'), ('F0.6','C')]:
            self.assertEqual(normalize_accuracy(code, 'PLATINUM')['ist_class'], label)
        self.assertEqual(normalize_accuracy('F0.15 (class B)', 'PLATINUM')['excluded_reason'], 'CLASS_LABEL_CONFLICT')
