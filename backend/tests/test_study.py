"""The blind rating study: links, trial order, attention checks, blinding."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from yatta import study

MAIN = "main-rater-token-0123"
OTHER = "second-rater-token-456"
FINETUNE = "finetune-rater-token-78"
# Distinctive model names, so a leak shows up in the page's data.
MODELS = ("footage-m1", "latentsync-m2", "minimax-m3", "longcat-m4")


def trial(index, **extra):
    a, b = MODELS[index % 4], MODELS[(index + 1) % 4]
    return {
        "clip": f"clip-{index}",
        "A": a,
        "B": b,
        "start": 0.0,
        "seconds": 12.0,
        "videos": {"A": f"{a}.mp4", "B": f"{b}.mp4"},
        "asset": f"clips/t{index:02d}.mp4",
        **extra,
    }


class StudyTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = folder
        self.enterContext(mock.patch.object(study, "STUDY_DIR", folder))
        self.enterContext(
            mock.patch.object(study, "MANIFEST", folder / "manifest.json")
        )
        main = {f"t{i:02d}": trial(i) for i in range(40)}
        main["c0"] = trial(0, catch=True)
        main["c1"] = trial(1, catch=True, sequential=True)
        main["unpublished"] = trial(2) | {"asset": ""}
        self.write("manifest.json", {"trials": main})
        self.write(
            "manifest_ft.json",
            {"trials": {f"f{i}": trial(i) for i in range(5)}},
        )
        self.write(
            "raters.json",
            {
                MAIN: {"label": "A", "study": "main"},
                OTHER: {"label": "B"},
                FINETUNE: {"label": "C", "study": "finetune"},
            },
        )

    def write(self, name, value):
        (self.folder / name).write_text(json.dumps(value))

    def test_only_well_formed_known_tokens_are_valid(self):
        self.assertTrue(study.valid(MAIN))
        self.assertTrue(study.valid(FINETUNE))
        for token in (
            "unknown-but-well-formed",
            "short",
            "../../raters.json-padding",
            MAIN + "/x",
            "x" * 65,
            None,
            42,
        ):
            self.assertFalse(study.valid(token), token)

    def test_order_is_fixed_per_token(self):
        first = study.state(MAIN)["order"]
        self.assertEqual(study.state(MAIN)["order"], first)
        # Seeded by the token, so even a lost state file gives it back.
        study.state_path(MAIN).unlink()
        self.assertEqual(study.state(MAIN)["order"], first)
        # Saved at the first visit: trials published later don't reshuffle.
        manifest = json.loads((self.folder / "manifest.json").read_text())
        manifest["trials"]["t99"] = trial(99)
        self.write("manifest.json", manifest)
        self.assertEqual(study.state(MAIN)["order"], first)
        self.assertNotEqual(study.state(OTHER)["order"], first)

    def test_every_order_has_the_attention_checks(self):
        for token in (MAIN, OTHER):
            st = study.state(token)
            self.assertEqual(len(st["order"]), 36)
            self.assertEqual(len(set(st["order"])), 36)
            self.assertIn("c0", st["order"])
            self.assertIn("c1", st["order"])
            self.assertNotIn("unpublished", st["order"])
            self.assertTrue(st["trials"]["c1"]["catch"])
            self.assertTrue(st["trials"]["c1"]["sequential"])

    def test_cant_tell_is_accepted_only_where_the_study_allows_it(self):
        main = study.state(MAIN)
        self.assertFalse(main["allowSame"])
        with self.assertRaisesRegex(ValueError, "A or B"):
            study.answer(MAIN, main["order"][0], {"real": "same", "sync": "A"})
        with self.assertRaises(ValueError):
            study.answer(MAIN, main["order"][0], {"real": "A"})
        saved = study.answer(
            MAIN, main["order"][0], {"real": "A", "sync": "B", "ms": "5100"}
        )
        self.assertEqual(
            (saved["real"], saved["sync"], saved["ms"]), ("A", "B", 5100)
        )

        finetune = study.state(FINETUNE)
        self.assertTrue(finetune["allowSame"])
        self.assertEqual(len(finetune["order"]), 5)
        study.answer(
            FINETUNE, finetune["order"][0], {"real": "same", "sync": "same"}
        )
        self.assertEqual(
            study.state(FINETUNE)["answers"][finetune["order"][0]]["real"],
            "same",
        )

    def test_answers_only_go_to_the_raters_own_trials(self):
        with self.assertRaises(KeyError):
            study.answer(MAIN, "f0", {"real": "A", "sync": "A"})
        with self.assertRaises(KeyError):
            study.answer(MAIN, "unpublished", {"real": "A", "sync": "A"})

    def test_the_page_never_learns_which_model_made_which_clip(self):
        st = study.state(MAIN)
        study.answer(MAIN, st["order"][0], {"real": "B", "sync": "A"})
        study.finish(MAIN)
        st = study.state(MAIN)
        self.assertTrue(st["finished"])
        page = json.dumps(st)
        for secret in (*MODELS, "videos", "clip-", "clips/"):
            self.assertNotIn(secret, page)
        for flags in st["trials"].values():
            self.assertEqual(set(flags), {"sequential", "catch"})

    def test_clips_are_served_only_for_the_raters_published_trials(self):
        clips = self.folder / "clips"
        clips.mkdir()
        for name in ("t00", "f0", "unpublished"):
            (clips / f"{name}.mp4").write_bytes(b"video")
        self.assertEqual(study.clip(MAIN, "t00"), clips / "t00.mp4")
        self.assertIsNone(study.clip(MAIN, "f0"))
        self.assertIsNone(study.clip(MAIN, "unpublished"))
        self.assertIsNone(study.clip(MAIN, "t01"))  # published, no file
        self.assertIsNone(study.clip(MAIN, "../raters"))


if __name__ == "__main__":
    unittest.main()
