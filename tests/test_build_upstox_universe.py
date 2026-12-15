from __future__ import annotations
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from build_upstox_universe import build

class UpstoxUniverseTests(unittest.TestCase):
    def test_builds_union_of_small_mid_isins_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/"data/amfi_history").mkdir(parents=True)
            rows=[
                {"isin":"INE000A01001","nse_symbol":"AAA","category":"Small Cap"},
                {"isin":"INE000A01002","nse_symbol":"BBB","category":"Mid Cap"},
                {"isin":"INE000A01003","nse_symbol":"CCC","category":"Large Cap"},
            ]
            payload={"snapshot_id":"2026H1","sha256":"abc","rows":rows}
            (root/"data/amfi_history/2026H1.json").write_text(json.dumps(payload))
            manifest={"snapshots":[{"snapshot_id":"2026H1","sha256":"abc","row_count":3}]}
            (root/"data/amfi_history/manifest.json").write_text(json.dumps(manifest))
            out=root/"data/upstox/universe.csv"
            result=build(root,out)
            self.assertEqual(result["unique_small_mid_isins"],2)
            content=out.read_text()
            self.assertIn("INE000A01001",content)
            self.assertIn("INE000A01002",content)
            self.assertNotIn("INE000A01003",content)

if __name__=="__main__":
    unittest.main()
