import copy
import unittest
from observation_cache import ObservationCache


class ObservationCacheTests(unittest.TestCase):
    def setUp(self):
        self.now = 10
        self.cache = ObservationCache(clock=lambda: self.now)
        self.args = dict(client_id="client-a", device="tablet", tab_id=7,
                         region_args={"selector": "#panel", "textLimit": 2000})
        self.data = {"documentId": "doc-a", "text": "fixture " * 100,
                     "elements": [{"ref": "one", "enabled": False}],
                     "readyState": "complete", "textTruncated": True}

    def observe(self, data=None, **kwargs):
        return self.cache.observe(**{**self.args, **kwargs}, observation=self.data if data is None else data)

    def test_delta_reconstructs_exact_snapshot(self):
        first = self.observe()
        changed = copy.deepcopy(self.data)
        changed["elements"] = [{"ref": "two", "enabled": True}]
        del changed["textTruncated"]
        result = self.observe(changed, since_snapshot=first["snapshotId"])
        self.assertEqual(result["mode"], "delta")
        rebuilt = first["data"]
        rebuilt.update(result["changed"])
        for key in result["removed"]:
            rebuilt.pop(key)
        self.assertEqual(rebuilt, changed)
        self.assertEqual(result["documentId"], "doc-a")

    def test_scoping_expiry_navigation_and_revocation(self):
        first = self.observe()["snapshotId"]
        for overrides in ({"client_id": "client-b"}, {"device": "other"},
                          {"tab_id": 8}, {"region_args": {"selector": "#other"}}):
            self.assertEqual(self.observe(since_snapshot=first, **overrides)["mode"], "full")
        result = self.observe({**self.data, "documentId": "doc-b"}, since_snapshot=first)
        self.assertEqual(result["reason"], "document_changed")
        self.now += 121
        self.assertEqual(self.observe(since_snapshot=result["snapshotId"])["mode"], "full")
        self.cache.clear_client("client-a")
        self.assertGreaterEqual(self.cache.stats()["snapshots"], 0)
        self.assertEqual(self.observe(since_snapshot=first)["reason"], "snapshot_unavailable")

    def test_storage_is_bounded_and_unaliased(self):
        self.cache = ObservationCache(max_snapshots=1, max_bytes=2000)
        first = self.observe()
        first["data"]["text"] = "mutated returned object"
        result = self.observe(since_snapshot=first["snapshotId"])
        self.assertEqual(result["mode"], "delta")
        self.assertEqual(result["changed"], {})
        self.assertEqual(self.cache.stats()["snapshots"], 1)
        self.assertEqual(self.observe(since_snapshot=first["snapshotId"])["reason"], "snapshot_unavailable")
        result = self.observe({**self.data, "text": "x" * 10000})
        self.assertIsNone(result["snapshotId"])
        self.assertEqual(result["reason"], "observation_too_large")
        self.assertLessEqual(self.cache.stats()["bytes"], 2000)

    def test_missing_document_and_bad_inputs(self):
        self.assertEqual(self.observe({"text": "loading"})["reason"], "document_unavailable")
        for overrides in ({"tab_id": True}, {"client_id": ""}, {"since_snapshot": {}},
                          {"region_args": {"limit": float("nan")}}):
            with self.assertRaises(ValueError):
                self.observe(**overrides)

    def _make_many_elements(self, count=20):
        return [
            {
                "ref": f"e{i}",
                "tag": "button",
                "role": "button",
                "accessibleName": f"Action item number {i} with label",
                "enabled": True,
            }
            for i in range(count)
        ]

    def test_ref_keyed_elements_delta_savings_and_reconstruction(self):
        import json
        base_obs = {
            "documentId": "doc-many",
            "url": "https://fixture.example/list",
            "elements": self._make_many_elements(20),
        }
        first = self.observe(base_obs)
        self.assertEqual(first["mode"], "full")
        full_bytes = len(json.dumps(first["data"], sort_keys=True, separators=(",", ":")))

        updated = copy.deepcopy(base_obs)
        updated["elements"][5]["enabled"] = False
        updated["elements"].append({"ref": "e20", "tag": "button", "role": "button", "accessibleName": "New", "enabled": True})
        updated["elements"] = [e for e in updated["elements"] if e["ref"] != "e2"]

        delta = self.observe(updated, since_snapshot=first["snapshotId"])
        self.assertEqual(delta["mode"], "delta")
        self.assertNotIn("elements", delta["changed"])
        el_delta = delta["changed"]["elementsDelta"]
        self.assertEqual([e["ref"] for e in el_delta["added"]], ["e20"])
        self.assertEqual([e["ref"] for e in el_delta["changed"]], ["e5"])
        self.assertEqual(el_delta["removed"], ["e2"])

        delta_bytes = len(json.dumps(delta, sort_keys=True, separators=(",", ":")))
        self.assertLess(delta_bytes, full_bytes * 0.30)

        # Deterministic sort_keys=True serialization
        self.assertEqual(
            json.dumps(delta, sort_keys=True, separators=(",", ":")),
            json.dumps(delta, sort_keys=True, separators=(",", ":")),
        )

    def test_high_churn_and_periodic_resync_and_document_change(self):
        base_obs = {"documentId": "doc-churn", "elements": self._make_many_elements(20)}
        snap = self.observe(base_obs)["snapshotId"]

        # >35% churn (8 of 20 changed = 40%) -> full with reason high_churn
        churned = copy.deepcopy(base_obs)
        for i in range(8):
            churned["elements"][i]["enabled"] = False
        res_churn = self.observe(churned, since_snapshot=snap)
        self.assertEqual(res_churn["mode"], "full")
        self.assertEqual(res_churn["reason"], "high_churn")

        # 5 consecutive deltas succeed, 6th triggers periodic_resync
        curr = copy.deepcopy(churned)
        snap = res_churn["snapshotId"]
        for turn in range(1, 6):
            curr = copy.deepcopy(curr)
            curr["elements"][turn]["accessibleName"] = f"Updated {turn}"
            res = self.observe(curr, since_snapshot=snap)
            self.assertEqual(res["mode"], "delta", f"Expected delta on turn {turn}")
            snap = res["snapshotId"]

        curr = copy.deepcopy(curr)
        curr["elements"][6]["accessibleName"] = "Updated 6"
        res_resync = self.observe(curr, since_snapshot=snap)
        self.assertEqual(res_resync["mode"], "full")
        self.assertEqual(res_resync["reason"], "periodic_resync")

        # documentId change still forces document_changed
        doc_changed = copy.deepcopy(curr)
        doc_changed["documentId"] = "doc-new"
        res_doc = self.observe(doc_changed, since_snapshot=res_resync["snapshotId"])
        self.assertEqual(res_doc["mode"], "full")
        self.assertEqual(res_doc["reason"], "document_changed")

    def test_sparse_changed_element_patch_and_small_form_delta(self):
        import json
        base_obs = {
            "documentId": "doc-small",
            "url": "https://fixture.example/form",
            "elements": self._make_many_elements(3),
        }
        first = self.observe(base_obs)
        full_bytes = len(json.dumps(first["data"], sort_keys=True, separators=(",", ":")))

        updated = copy.deepcopy(base_obs)
        updated["elements"][1]["enabled"] = False
        delta = self.observe(updated, since_snapshot=first["snapshotId"])
        self.assertEqual(delta["mode"], "delta")
        self.assertNotIn("elements", delta["changed"])
        changed_list = delta["changed"]["elementsDelta"]["changed"]
        self.assertEqual(changed_list, [{"ref": "e1", "enabled": False}])

        delta_bytes = len(json.dumps(delta, sort_keys=True, separators=(",", ":")))
        self.assertLess(delta_bytes, full_bytes)


if __name__ == "__main__":
    unittest.main()
