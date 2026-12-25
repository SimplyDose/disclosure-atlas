"""Known-answer checks for featured-pair export integrity."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app" / "scripts"))
import build_app_data
from build_app_data import build_featured, compute_neighbors_batched


class TestFeaturedIntegrity(unittest.TestCase):
    def test_matching_score_is_retained_and_invalid_scores_are_rejected(self):
        vectors = np.array([[1.0, 0.0], [0.6, 0.8]])
        base = {"a": {"footnote_id": "a"}, "b": {"footnote_id": "b"},
                "footnote_type": "rev_rec", "explanation": "Fixture note"}
        for score in [0.6, 0.60004, 0.99, float("nan"), float("inf"), None]:
            with self.subTest(score=score):
                result = build_featured([{**base, "similarity": score}], {"a": 0, "b": 1}, vectors)
                self.assertEqual(len(result), int(score in [0.6, 0.60004]))
        self.assertEqual(build_featured([{**base, "similarity": 0.6}], {"a": 0}, vectors), [])
        self.assertEqual(build_featured([{**base, "similarity": 0.6}], {"a": 0, "b": 1}, np.zeros((2, 2))), [])

    def test_actual_shipped_vectors_reject_both_retired_source_scores(self):
        nodes = json.loads((ROOT / "app/public/data/nodes.json").read_text())
        vectors = np.fromfile(ROOT / "app/public/data/embeddings.bin", dtype=np.int8).reshape(len(nodes), 384)
        findings = [{"a": {"footnote_id": "101616"}, "b": {"footnote_id": str(j)},
                     "footnote_type": "going_concern", "similarity": score,
                     "explanation": "Retired source annotation"}
                    for j, score in [(102169, 0.9998999834060669), (102080, 0.9937999844551086)]]
        mapping = {str(i): i for i in [101616, 102169, 102080]}
        self.assertEqual(build_featured(findings, mapping, vectors), [])

    def test_neighbor_checkpoint_resumes_only_for_the_same_embeddings(self):
        ciks = np.array(["1", "2", "3"])
        old = np.array([[1.0, 0.0], [0.6, 0.8], [0.0, 1.0]], dtype=np.float32)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(build_app_data, "NB_CKPT", Path(tmp) / "ckpt.jsonl"):
            first = compute_neighbors_batched(old, ciks, 3)
            self.assertEqual(compute_neighbors_batched(old[::-1].copy(), ciks, 3)[0], [[1, 0.8], [2, 0.0]])
            self.assertEqual(first[0], [[1, 0.6], [2, 0.0]])
            with mock.patch.object(build_app_data.np, "argpartition", side_effect=AssertionError("recomputed")):
                self.assertEqual(compute_neighbors_batched(old, ciks, 3), first)


if __name__ == "__main__":
    unittest.main()
