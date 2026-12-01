"""Offline controls; never starts EDA, opens a hardware connection, or changes reports."""
import csv
import json
from pathlib import Path
import runpy
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1];H=runpy.run_path(str(ROOT/'scripts/review-mega-placed-hotspots.py'));F=runpy.run_path(str(ROOT/'scripts/test-mega-fp-writeback-retime.py'))
class TestContinuation(unittest.TestCase):
    def test_full_width_collision_and_port_order(self):
        kit=ROOT/'cache/perf-mega175-timing-pair-cx'
        if not kit.is_dir():self.skipTest('private physical inputs unavailable')
        s=F['inputs'](kit);derived=F['derive'](s[F['LEAF']]);doc=json.loads((ROOT/'docs/perf-mega175-fp-writeback-proof.json').read_bytes());self.assertEqual(F['h'](derived.encode()),doc['derived_leaf_sha256']);r=F['miter'](s[F['LEAF']],derived);self.assertIn('if (pending_addr == q) mem <= pending_data;',r);self.assertNotIn("reg pending_valid = 1'b0",r);self.assertIn('assign stable_q=(q==old_q)',r)
    def test_native_placement_crosscheck(self):
        d=ROOT/'logs/recovery-placed-da';p=d/'cpu-setup.tsv'
        if not p.exists():self.skipTest('private reference reports unavailable')
        tab=H['rows'](p);got=H['details'](d,tab);self.assertEqual(len(got),12);self.assertEqual(got[0]['slack_ns'],'-8.387');self.assertIn('estimated',got[0]['hop_status']);tab[0]['source']=tab[1]['source']
        with self.assertRaises(ValueError):H['details'](d,tab)
    def test_truncated_table_is_not_pass(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'rows.tsv';p.write_text('rank\tslack_ns\tdata_ns\tlevels\tsource\tdestination\n1\t-1.000\t4.000\t1\tx\ty\n');
            with self.assertRaises(ValueError):H['rows'](p)

if __name__=='__main__':unittest.main()
