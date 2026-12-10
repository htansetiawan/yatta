"""The GPU gate: when other projects' work makes Yatta wait."""

import subprocess
import unittest
from unittest import mock

from yatta import gpu

OWN = gpu.OWN_ROOTS[0]
PROCESSES = {
    101: (f"{OWN}/.venv/bin/python scripts/reproduce.py render", OWN),
    202: (
        "/opt/conda/bin/python /srv/projects/maestro/train.py",
        "/srv/projects/maestro",
    ),
}


def nvidia_smi(gpu_line, apps):
    """Stands in for subprocess.run, answering nvidia-smi's two queries."""

    def run(command, **kwargs):
        out = gpu_line if command[1].startswith("--query-gpu") else apps
        return subprocess.CompletedProcess(command, 0, stdout=out, stderr="")

    return run


def reading(utilization, used=10000, total=49152, own=False):
    """A gpu.status() result with one process."""
    return {
        "available": True,
        "utilization": utilization,
        "memory_used": used,
        "memory_total": total,
        "processes": [
            {"pid": 202, "memory": 8000, "own": own, "label": "train.py"}
        ],
    }


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(gpu, "LAST_FOREIGN", 0.0))
        self.enterContext(
            mock.patch.object(
                gpu, "process_info", lambda pid: PROCESSES[int(pid)]
            )
        )

    def status(self, gpu_line, apps):
        with mock.patch.object(
            gpu.subprocess, "run", nvidia_smi(gpu_line, apps)
        ):
            return gpu.status()

    def test_reads_the_gpu_and_tells_whose_processes_run(self):
        st = self.status(
            "NVIDIA RTX PRO 5000, 35, 30000, 49152\n", "101, 12000\n202, 8000\n"
        )
        self.assertTrue(st["available"])
        self.assertEqual(
            (st["utilization"], st["memory_used"], st["memory_total"]),
            (35, 30000, 49152),
        )
        self.assertEqual(
            [(p["pid"], p["memory"], p["own"]) for p in st["processes"]],
            [(101, 12000, True), (202, 8000, False)],
        )
        self.assertTrue(st["foreign_busy"])
        self.assertGreater(gpu.LAST_FOREIGN, 0)

    def test_an_idle_foreign_process_is_not_busy(self):
        st = self.status("GPU, 5, 30000, 49152\n", "202, 8000\n")
        self.assertFalse(st["foreign_busy"])
        self.assertEqual(gpu.LAST_FOREIGN, 0.0)

    def test_own_processes_are_never_foreign_busy(self):
        st = self.status("GPU, 99, 30000, 49152\n", "101, 12000\n")
        self.assertFalse(st["foreign_busy"])

    def test_no_nvidia_smi_means_no_gpu(self):
        with mock.patch.object(
            gpu.subprocess, "run", side_effect=FileNotFoundError
        ):
            st = gpu.status()
        self.assertFalse(st["available"])
        self.assertEqual(st["processes"], [])


class ForeignBusyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(gpu, "LAST_FOREIGN", 0.0))
        self.enterContext(mock.patch.object(gpu.time, "sleep"))

    def foreign_busy(self, readings, **kwargs):
        with mock.patch.object(gpu, "status", side_effect=readings) as status:
            busy = gpu.foreign_busy(**kwargs)
        return [p["pid"] for p in busy], status.call_count

    def test_own_processes_never_make_yatta_wait(self):
        self.assertEqual(self.foreign_busy([reading(95, own=True)]), ([], 1))

    def test_an_idle_resident_does_not_block(self):
        readings = [reading(0), reading(3), reading(0)]
        self.assertEqual(self.foreign_busy(readings), ([], 3))
        self.assertEqual(gpu.LAST_FOREIGN, 0.0)

    def test_one_busy_sample_blocks(self):
        readings = [reading(0), reading(60), reading(0)]
        self.assertEqual(self.foreign_busy(readings), ([202], 3))
        self.assertGreater(gpu.LAST_FOREIGN, 0)

    def test_too_little_free_memory_blocks(self):
        readings = [reading(0, used=40000), reading(0), reading(0)]
        self.assertEqual(self.foreign_busy(readings), ([202], 3))

    def test_training_needs_more_memory_and_samples(self):
        readings = [reading(0, used=30000)] + [reading(0)] * 4
        busy, calls = self.foreign_busy(
            readings, min_free_mib=gpu.TRAIN_MIN_FREE_MIB, samples=5
        )
        self.assertEqual((busy, calls), ([202], 5))


if __name__ == "__main__":
    unittest.main()
