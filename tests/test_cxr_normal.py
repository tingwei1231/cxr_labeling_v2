import unittest

from cxr_normal import ARMS, NORMAL, cues, simulate


class NormalSimulation(unittest.TestCase):
    def test_review_only(self):
        for text, flag in [("No apparent displaced fracture.", "negative_fracture"),
                           ("Mild right apical pleural changes.", "apical")]:
            self.assertEqual(cues(text), {flag})
            for value in (0, 1):
                rows = [{NORMAL: value}]
                self.assertEqual(simulate(rows, [cues(text)], ARMS["combined"]), rows)

    def test_local_change(self):
        row = {NORMAL: 1, "nodule": 1}
        for text in ("S/P surgery", "Catheter", "Old fracture", "Degenerative change"):
            result = simulate([row], [cues(text)], ARMS["combined"])
            self.assertEqual(result, [{NORMAL: 0, "nodule": 1}])
            self.assertEqual(row[NORMAL], 1)
        self.assertEqual(simulate([row], [set()], ARMS["combined"]), [row])
        with self.assertRaises(ValueError):
            simulate([row], [], ARMS["combined"])
