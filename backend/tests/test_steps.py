"""Running tools: what a failure tells the user, and where tools run."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

from yatta import steps


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.tmp / "job.log"

    def last_line(self):
        return self.log.read_text().splitlines()[-1]

    def test_failure_names_the_script_and_keeps_paths_in_the_log(self):
        script = self.tmp / "extract_features.py"
        script.write_text("import sys\nprint('no speech found')\nsys.exit(3)\n")
        with self.assertRaises(steps.StepError) as caught:
            steps.run([sys.executable, script, "--wav", "a.wav"], self.log)
        self.assertEqual(
            str(caught.exception), "extract_features.py failed (exit 3)"
        )
        log = self.log.read_text()
        self.assertIn(f"$ {sys.executable} {script} --wav a.wav\n", log)
        self.assertIn("no speech found", log)

    def test_failure_names_a_module_run_with_dash_m(self):
        with self.assertRaises(steps.StepError) as caught:
            steps.run([sys.executable, "-m", "no_such_module_xyz"], self.log)
        self.assertEqual(
            str(caught.exception), "no_such_module_xyz failed (exit 1)"
        )

    def test_command_name(self):
        cases = [
            (["ffmpeg", "-hide_banner", "-i", "a.wav", "b.wav"], "ffmpeg"),
            (
                [Path("/srv/envs/ls/bin/python"), "-m", "scripts.inference"],
                "scripts.inference",
            ),
            (
                [
                    Path("/srv/envs/gt/bin/python3"),
                    Path("/srv/gt/reproduce.py"),
                ],
                "reproduce.py",
            ),
            (["python3", "-c", "print(1)"], "python3"),
            (
                [Path("/srv/tools/narrate/narrate"), "--voice", "v.wav"],
                "narrate",
            ),
            (["python"], "python"),
        ]
        for command, name in cases:
            self.assertEqual(steps.command_name(command), name)

    def test_tools_run_in_the_server_folder_unless_told_otherwise(self):
        # ffmpeg used to run inside the GaussianTalker checkout, and failed
        # on servers without one.
        show_cwd = [sys.executable, "-c", "import os; print(os.getcwd())"]
        steps.run(show_cwd, self.log)
        self.assertEqual(self.last_line(), os.getcwd())
        steps.run(show_cwd, self.log, cwd=self.tmp)
        self.assertEqual(
            os.path.realpath(self.last_line()), os.path.realpath(self.tmp)
        )

    def test_env_adds_to_the_server_environment(self):
        code = (
            "import os; print(os.environ['STEP_VALUE'], 'PATH' in os.environ)"
        )
        steps.run(
            [sys.executable, "-c", code], self.log, env={"STEP_VALUE": "x"}
        )
        self.assertEqual(self.last_line(), "x True")


class CloneProfileTests(unittest.TestCase):
    def test_unsafe_ids_never_reach_the_file_system(self):
        for voice_id in ("", "..", "../voices", ".hidden", "a/b", "a\\b"):
            with self.assertRaisesRegex(steps.StepError, "bad voice id"):
                steps.clone_profile(voice_id)
        with self.assertRaisesRegex(steps.StepError, "unknown cloned voice"):
            steps.clone_profile("nobody-0000")


if __name__ == "__main__":
    unittest.main()
