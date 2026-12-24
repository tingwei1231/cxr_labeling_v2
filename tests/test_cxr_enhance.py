import unittest
from cxr_enhance import KEYS, overlay, proposals, score


class Enhance(unittest.TestCase):
    def test_angle_context(self):
        angle = "Obliteration of bilateral lateral costophrenic angles"
        self.assertEqual(proposals(angle + "."), {"effusion": 1})
        for text in ("No " + angle, "Possible " + angle, angle + " has resolved.",
                     "History of\n" + angle, angle + ". No pleural effusion.",
                     angle + ". Both CP angles are sharp.", "Obliteration of left heart border."):
            self.assertEqual(proposals(text), {}, text)

    def test_nipple_scope(self):
        phrase = "Nodular density at left lower chest maybe due to nipple(s)."
        self.assertEqual(proposals(phrase), {"nodule": 0})
        for text in ("Nodule. Nipple shadow.", phrase + " Another 1.2 cm nodule.",
                     phrase + " Mass in LUL.", phrase + " Separate nodular density.",
                     "Nipple shadow. Nodular density at right lower chest.",
                     "History of\n" + phrase):
            self.assertEqual(proposals(text), {}, text)

    def test_overlay_is_local_and_non_destructive(self):
        x = dict.fromkeys(KEYS, 0)
        x["nodule"] = 1
        text = ("Nodular density at both lower chest maybe due to nipple(s).\n"
                "Obliteration of left costophrenic angle.")
        stages, _ = overlay([text], [x])
        self.assertEqual(stages["angle"][0], dict(x, effusion=1))
        self.assertEqual(stages["angle_nipple"][0], dict(x, effusion=1, nodule=0))
        self.assertEqual((x["nodule"],x["effusion"]), (1,0))
        self.assertEqual(stages["angle_nipple"][0]["no_abnormalities"],0)
        m, _ = score([(2, x)], stages["angle_nipple"])
        self.assertEqual((m["ALL"]["FP"],m["ALL"]["FN"]), (1,1))
        for raw in ([], [dict(x, nodule=None)], [dict(x,nodule=-1)]):
            with self.assertRaises(ValueError):
                overlay([text],raw)
