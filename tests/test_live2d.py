"""Live2D model bookkeeping (no GL): file references, paths, state mapping."""
import json
import unittest
from pathlib import Path

from aura.avatar.live2d_model import SAMPLE_MODELS, _referenced_files, expression_names, model_json_path, motion_groups
from support import IsolatedAuraTestCase

MODEL = {
    "FileReferences": {
        "Moc": "X.moc3", "Textures": ["X.2048/texture_00.png"], "Physics": "X.physics3.json",
        "Expressions": [{"Name": "F01", "File": "expressions/F01.exp3.json"}],
        "Motions": {"Idle": [{"File": "motions/idle.motion3.json"}], "Tap": [{"File": "motions/tap.motion3.json", "Sound": "tap.wav"}]},
    }
}


class Live2DModelTests(IsolatedAuraTestCase):
    def test_every_referenced_file_is_listed_for_download(self):
        files = _referenced_files(MODEL)
        self.assertEqual(files, ["X.moc3", "X.physics3.json", "X.2048/texture_00.png", "expressions/F01.exp3.json",
                                 "motions/idle.motion3.json", "motions/tap.motion3.json", "tap.wav"])

    def test_model_path_and_metadata_readers(self):
        models = Path(self.aura_home) / "models"
        path = model_json_path(models, "X")
        self.assertEqual(path, models / "live2d" / "X" / "X.model3.json")
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(MODEL))
        self.assertEqual(expression_names(path), ["F01"])
        self.assertEqual(motion_groups(path), {"Idle": 1, "Tap": 1})
        self.assertEqual(expression_names(models / "missing.json"), [])

    def test_state_mapping_covers_every_state_for_each_sample(self):
        from aura.avatar.live2d_widget import Live2DCharacter

        states = {"idle", "listening", "thinking", "executing", "speaking", "success", "error"}
        for name, mapping in Live2DCharacter._STATE_EXPRESSIONS.items():
            with self.subTest(model=name):
                self.assertIn(name, SAMPLE_MODELS)
                self.assertEqual(set(mapping), states)

    @unittest.skipUnless((Path.home() / ".aura" / "models" / "live2d" / "Haru" / "Haru.model3.json").exists(), "Haru not downloaded")
    def test_haru_mapping_uses_real_expression_names(self):
        from aura.avatar.live2d_widget import Live2DCharacter

        real = set(expression_names(Path.home() / ".aura" / "models" / "live2d" / "Haru" / "Haru.model3.json"))
        used = {v for v in Live2DCharacter._STATE_EXPRESSIONS["Haru"].values() if v}
        self.assertTrue(used <= real, used - real)


if __name__ == "__main__":
    unittest.main()
