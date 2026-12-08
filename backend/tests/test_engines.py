import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from yatta import engines, services
from yatta.engines.base import Engine, cache_key

QUICK = {
    "id": "q",
    "name": "Quick",
    "default_feature": "clip",
    "variants": [{"feature": "clip", "base": "/clip.mp4"}],
}
TRAINED = {
    "id": "t",
    "name": "Trained",
    "default_feature": "esperanto",
    "variants": [
        {"feature": "esperanto", "data": "/identity", "model": "/model"}
    ],
}


class Installed(Engine):
    id, name, model, needs = "test", "Test", "Test model", "photo"


class EngineRegistryTests(unittest.TestCase):
    def test_every_engine_describes_itself(self):
        infos = engines.info()
        self.assertEqual([i["id"] for i in infos], list(engines.ENGINES))
        for info in infos:
            self.assertTrue(
                info["name"]
                and info["model"]
                and info["speed"]
                and info["licence"]
            )
            self.assertIn(info["needs"], ("clip", "photo", "trained"))
            self.assertIsInstance(info["available"], bool)

    def test_what_an_engine_needs_decides_which_avatars_it_renders(self):
        clip, trained = Installed(), Installed()
        trained.needs = "trained"
        self.assertTrue(clip.supports(QUICK) and clip.supports(TRAINED))
        self.assertFalse(trained.supports(QUICK))
        self.assertTrue(trained.supports(TRAINED))

    def test_estimates(self):
        engine = Installed()
        engine.load_seconds, engine.seconds_per_second = 60, 13
        self.assertEqual(engine.estimate(10), 190)
        self.assertEqual(engine.speed(), "~3 min per 10 s of speech")
        engine.load_seconds, engine.seconds_per_second = 5, 1
        self.assertEqual(engine.speed(), "~15 s per 10 s of speech")

    def test_unknown_or_missing_engine_is_refused(self):
        queue = services.RenderQueue(worker=False)
        with self.assertRaisesRegex(ValueError, "unknown engine"):
            queue.submit(
                {
                    "avatar": "q",
                    "engine": "nope",
                    "voice": {"provider": "mms", "id": "eng"},
                }
            )
        engines.ENGINES["test"] = Installed()
        Installed.available = lambda self: False
        try:
            with self.assertRaisesRegex(ValueError, "not installed"):
                queue.submit(
                    {
                        "avatar": "q",
                        "engine": "test",
                        "voice": {"provider": "mms", "id": "eng"},
                    }
                )
        finally:
            del engines.ENGINES["test"]
            del Installed.available

    def test_only_failed_renders_are_retried(self):
        queue = services.RenderQueue(worker=False)
        job_dir = queue.path("r-retry-0001")
        job_dir.mkdir(parents=True, exist_ok=True)
        services.write_json(
            job_dir / "job.json",
            {
                "id": "r-retry-0001",
                "created": "x",
                "updated": "x",
                "state": "done",
                "engine": "gaussiantalker",
                "detail": "",
            },
        )
        with self.assertRaisesRegex(ValueError, "only failed"):
            queue.retry("r-retry-0001")
        queue.update("r-retry-0001", state="failed", detail="boom")
        engines.ENGINES["gaussiantalker"].available = lambda: True
        try:
            job = queue.retry("r-retry-0001")
        finally:
            del engines.ENGINES["gaussiantalker"].available
        self.assertEqual((job["state"], job["detail"]), ("queued", ""))

    def test_a_job_that_keeps_crashing_the_server_stops_being_requeued(self):
        queue = services.RenderQueue(worker=False)
        job_dir = queue.path("r-loop-0001")
        job_dir.mkdir(parents=True, exist_ok=True)
        services.write_json(
            job_dir / "job.json",
            {
                "id": "r-loop-0001",
                "created": "x",
                "updated": "x",
                "state": "rendering",
                "engine": "gaussiantalker",
                "detail": "",
            },
        )
        states = []
        for _ in range(3):
            services.RenderQueue(worker=True)  # what a service restart does
            states.append(queue.get("r-loop-0001")["state"])
        self.assertEqual(states, ["queued", "queued", "failed"])


class CacheKeyTests(unittest.TestCase):
    def test_key_follows_the_file_and_the_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "video.mp4"
            source.write_bytes(b"frames")
            key = cache_key(source, 30)
            self.assertEqual(len(key), 16)
            self.assertEqual(cache_key(source, 30), key)
            self.assertNotEqual(cache_key(source, 0.5), key)
            self.assertNotEqual(cache_key(source), key)
            stat = source.stat()
            os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
            self.assertNotEqual(cache_key(source, 30), key)

    def test_existing_cache_entries_keep_their_names(self):
        # Clips, photos and slim track_params already on disk are named with
        # these formulas; a new formula would rebuild them all.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "track_params.pt"
            source.write_bytes(b"tensor")
            stat = source.stat()
            base = f"{source}:{stat.st_size}:{stat.st_mtime_ns}"
            for extra, text in ((), base), ((30,), f"{base}:30"):
                self.assertEqual(
                    cache_key(source, *extra),
                    hashlib.sha1(text.encode()).hexdigest()[:16],
                )


if __name__ == "__main__":
    unittest.main()
