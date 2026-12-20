import unittest
from workbench.build import row

PATH = "gate/角色/角色-常服-v1_g1gate.json"
PIN = "1" * 40

class SnapshotContract(unittest.TestCase):
    def report(self):
        return {"file":"rigcheck-assets/角色/白模/角色-常服-v1.obj","src_sha":"2"*16,
                "verdict":"BLOCKED","g1gate_rev":5,"readouts":{"components":3,"weld_components":3},
                "checks":[{"code":"SELF_INTERSECT","level":"PASS_WITH_LIMITS","exec":"OK","evidence":[{"depth_mm":17.8}]},
                          {"code":"WELD_STUCK","level":"BLOCKED","exec":"OK"},
                          {"code":"UV_ABSENT","level":"PASS_WITH_LIMITS","exec":"SKIPPED"},
                          {"code":"STRUCT_HAND_SPLIT","level":"BLOCKED","exec":"UNVERIFIED"}]}
    def test_preserves_evidence_separately_from_verdict(self):
        r=row(PATH,self.report(),PIN)
        self.assertEqual(r["verdict"],"BLOCKED")
        self.assertEqual(r["checks"]["UV_ABSENT"]["exec"],"SKIPPED")
        self.assertEqual(r["structure"][0]["exec"],"UNVERIFIED")
        self.assertEqual(r["checks"]["SELF_INTERSECT"]["evidence"][0]["depth_mm"],17.8)
        self.assertIn(PIN,r["source"])
    def test_wrong_model_or_version_fails_closed(self):
        raw=self.report();raw["file"]=raw["file"].replace("v1.obj","v2.obj")
        with self.assertRaisesRegex(ValueError,"mismatch"):
            row(PATH,raw,PIN)
    def test_duplicate_check_does_not_replace_original(self):
        raw=self.report();raw["checks"].append(raw["checks"][0])
        with self.assertRaisesRegex(ValueError,"duplicate"):
            row(PATH,raw,PIN)
    def test_missing_evidence_stays_missing(self):
        raw=self.report()
        raw["checks"][0].pop("evidence")
        self.assertNotIn("evidence",row(PATH,raw,PIN)["checks"]["SELF_INTERSECT"])
    def test_traversal_not_accepted(self):
        with self.assertRaisesRegex(ValueError,"invalid report"):
            row("gate/../角色-常服-v1_g1gate.json",self.report(),PIN)
if __name__=="__main__":
    unittest.main()
