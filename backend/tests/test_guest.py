"""The guest key: reviewers see the showcase and change only guests' items."""

import json
import shutil
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from media import png_bytes

from yatta import api, auth, services, showcase
from yatta import app as yatta_app
from yatta.config import settings

OWNER_KEY = "owner-key-123"
GUEST_KEY = "guest-key-456"
HOST = "yatta.example.com"
WRITE = {"X-Yatta": "1"}
PNG = png_bytes()


def client():
    return TestClient(yatta_app.create_app(), base_url=f"https://{HOST}")


def sign_in(key):
    c = client()
    response = c.post("/api/v1/session", json={"key": key}, headers=WRITE)
    assert response.status_code == 200, response.text
    return c


def make_quick(quick_id, name, guest=False):
    folder = settings.data / "quick" / quick_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "clip.mp4").write_bytes(b"mp4")
    services.write_json(
        folder / "quick.json",
        {
            "id": quick_id,
            "name": name,
            "state": "ready",
            "created": "2026-12-01T00:00:00+00:00",
            "guest": guest,
        },
    )


def make_render(job_id, avatar, guest=False, state="done", title="A video"):
    folder = settings.data / "renders" / job_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "video.mp4").write_bytes(b"mp4")
    services.write_json(
        folder / "job.json",
        {
            "id": job_id,
            "created": "2026-12-01T00:00:00+00:00",
            "updated": "2026-12-01T00:00:00+00:00",
            "state": state,
            "detail": "",
            "title": title,
            "text": "hi",
            "avatar": avatar,
            "avatar_name": avatar,
            "feature": "clip",
            "engine": "latentsync",
            "voice": {"provider": "kokoro", "id": "af_heart"},
            "published": None,
            "guest": guest,
        },
    )


def make_clone(voice_id, name):
    folder = settings.data / "voices" / voice_id
    folder.mkdir(parents=True, exist_ok=True)
    services.write_json(
        folder / "voice.json",
        {
            "id": voice_id,
            "name": name,
            "state": "ready",
            "created": "2026-12-01T00:00:00+00:00",
        },
    )


class GuestTests(unittest.TestCase):
    def setUp(self):
        for sub in ("quick", "renders", "voices", "uploads", "avatars"):
            shutil.rmtree(settings.data / sub, ignore_errors=True)
        settings.data.mkdir(parents=True, exist_ok=True)
        settings.web_dist.mkdir(parents=True, exist_ok=True)
        (settings.web_dist / "index.html").write_text("<title>Yatta</title>")
        auth.save_password(OWNER_KEY)
        auth.save_guest_key(GUEST_KEY)
        api.state.update(
            renders=services.RenderQueue(worker=False),
            trainer=services.Trainer(),
            throttle=auth.Throttle(),
        )
        make_quick("henry-office", "Henry · office")
        make_quick("henry-garden", "Henry · garden")
        make_quick("participant", "Participant")
        make_render("r-example", "henry-office", title="internal title")
        make_render("r-private", "participant")
        make_clone("henry-voice", "Henry")
        make_clone("participant-voice", "Participant")
        showcase.path().write_text(
            json.dumps(
                {
                    "avatars": [
                        "henry-garden",
                        {
                            "id": "henry-office",
                            "name": "Henry · office (curated)",
                        },
                        "missing",
                    ],
                    "voices": ["henry-voice"],
                    "renders": [
                        {
                            "id": "r-example",
                            "title": "Same script, four engines",
                        }
                    ],
                    "max_script_chars": 100,
                }
            )
        )

    def tearDown(self):
        showcase.path().unlink(missing_ok=True)

    def test_each_key_signs_in_with_its_role(self):
        self.assertEqual(
            sign_in(GUEST_KEY).get("/api/v1/session").json(),
            {"signed_in": True, "role": "guest", "max_script_chars": 100},
        )
        self.assertEqual(
            sign_in(OWNER_KEY).get("/api/v1/session").json()["role"], "owner"
        )
        r = client().get(f"/create?key={GUEST_KEY}", follow_redirects=False)
        self.assertEqual(r.status_code, 303)

    def test_removing_the_guest_key_signs_guests_out_but_not_the_owner(self):
        guest, owner = sign_in(GUEST_KEY), sign_in(OWNER_KEY)
        auth.save_guest_key(None)
        self.assertEqual(guest.get("/api/v1/avatars").status_code, 401)
        self.assertEqual(owner.get("/api/v1/avatars").status_code, 200)
        self.assertEqual(
            client()
            .post("/api/v1/session", json={"key": GUEST_KEY}, headers=WRITE)
            .status_code,
            401,
        )

    def test_guest_sees_curated_avatars_in_order_then_their_own(self):
        make_quick("grader", "Grader", guest=True)
        names = [
            a["name"] for a in sign_in(GUEST_KEY).get("/api/v1/avatars").json()
        ]
        self.assertEqual(
            names, ["Henry · garden", "Henry · office (curated)", "Grader"]
        )
        self.assertEqual(
            len(sign_in(OWNER_KEY).get("/api/v1/avatars").json()), 4
        )

    def test_guest_quick_list_holds_only_guest_avatars(self):
        make_quick("grader", "Grader", guest=True)
        self.assertEqual(
            [q["id"] for q in sign_in(GUEST_KEY).get("/api/v1/quick").json()],
            ["grader"],
        )

    def test_guest_library_lists_own_videos_then_retitled_examples(self):
        make_render("r-mine", "grader", guest=True)
        make_render("r-unfinished-example", "henry-office", state="rendering")
        guest = sign_in(GUEST_KEY)
        jobs = guest.get("/api/v1/renders").json()
        self.assertEqual(
            [(j["id"], j["title"], j["locked"]) for j in jobs],
            [
                ("r-mine", "A video", False),
                ("r-example", "Same script, four engines", True),
            ],
        )
        self.assertEqual(
            guest.get("/api/v1/renders/r-private").status_code, 404
        )
        self.assertEqual(
            guest.get("/api/v1/renders/r-example").json()["title"],
            "Same script, four engines",
        )

    def test_guest_cannot_change_examples_but_can_delete_their_own(self):
        make_render("r-mine", "grader", guest=True)
        guest = sign_in(GUEST_KEY)
        self.assertEqual(
            guest.delete(
                "/api/v1/renders/r-example", headers=WRITE
            ).status_code,
            404,
        )
        self.assertEqual(
            guest.post(
                "/api/v1/renders/r-example/publish", json={}, headers=WRITE
            ).status_code,
            404,
        )
        self.assertEqual(
            guest.post(
                "/api/v1/renders/r-mine/publish", json={}, headers=WRITE
            ).status_code,
            200,
        )
        shared = guest.delete("/api/v1/renders/r-mine", headers=WRITE)
        self.assertEqual(shared.status_code, 400)  # stop sharing first
        guest.post("/api/v1/renders/r-mine/unpublish", headers=WRITE)
        self.assertEqual(
            guest.delete("/api/v1/renders/r-mine", headers=WRITE).status_code,
            200,
        )

    def test_guest_media_is_limited_to_visible_items(self):
        guest = sign_in(GUEST_KEY)
        self.assertEqual(
            guest.get("/media/render/r-example/video.mp4").status_code, 200
        )
        self.assertEqual(
            guest.get("/media/render/r-private/video.mp4").status_code, 404
        )
        self.assertEqual(
            guest.get("/media/avatar/participant/clip/preview.mp4").status_code,
            404,
        )
        self.assertEqual(
            guest.get(
                "/media/avatar/henry-office/clip/preview.mp4"
            ).status_code,
            200,
        )
        self.assertEqual(
            sign_in(OWNER_KEY)
            .get("/media/render/r-private/video.mp4")
            .status_code,
            200,
        )

    def test_guest_voices_hide_paid_and_private_voices(self):
        voices = sign_in(GUEST_KEY).get("/api/v1/voices").json()
        self.assertEqual(voices["elevenlabs"], [])
        self.assertEqual(
            [(v["id"], v["locked"]) for v in voices["clone"]],
            [("henry-voice", True)],
        )
        self.assertEqual(
            sign_in(GUEST_KEY)
            .delete("/api/v1/voices/clones/henry-voice", headers=WRITE)
            .status_code,
            404,
        )
        self.assertEqual(
            len(sign_in(OWNER_KEY).get("/api/v1/voices").json()["clone"]), 2
        )

    def test_guest_render_requests_are_checked(self):
        guest = sign_in(GUEST_KEY)

        def render(**changes):
            body = {
                "avatar": "henry-office",
                "engine": "latentsync",
                "text": "Hello there.",
                "voice": {"provider": "kokoro", "id": "af_heart"},
            } | changes
            return guest.post("/api/v1/renders", json=body, headers=WRITE)

        self.assertIn(
            "unknown avatar", render(avatar="participant").json()["detail"]
        )
        self.assertIn(
            "turned off for guests",
            render(engine="minimax_h3").json()["detail"],
        )
        self.assertIn(
            "turned off for guests",
            render(voice={"provider": "elevenlabs", "id": "x"}).json()[
                "detail"
            ],
        )
        self.assertIn(
            "unknown voice",
            render(
                voice={"provider": "clone", "id": "participant-voice"}
            ).json()["detail"],
        )
        self.assertIn(
            "up to 100 characters", render(text="x" * 101).json()["detail"]
        )
        queued = services.read_json(
            settings.data / "renders" / "r-example" / "job.json"
        ) | {"state": "queued"}
        with mock.patch.object(
            api.renders(), "submit", return_value=queued
        ) as submit:
            self.assertEqual(render().status_code, 200)
        self.assertTrue(submit.call_args.args[0]["guest"])

    def test_guest_cannot_train(self):
        guest = sign_in(GUEST_KEY)
        r = guest.post(
            "/api/v1/trainings",
            json={"name": "x", "uploads": [], "consent": True},
            headers=WRITE,
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(guest.get("/api/v1/trainings").json(), [])

    def test_guest_uploads_are_private_to_guests(self):
        owner, guest = sign_in(OWNER_KEY), sign_in(GUEST_KEY)
        ticket = owner.post(
            "/api/v1/uploads",
            json={"kind": "background", "name": "a.png", "size": len(PNG)},
            headers=WRITE,
        ).json()
        owner.put(
            f"/api/v1/uploads/{ticket['id']}?offset=0",
            content=PNG,
            headers=WRITE,
        )
        owner.post(f"/api/v1/uploads/{ticket['id']}/finish", headers=WRITE)
        self.assertEqual(guest.get("/api/v1/backgrounds").json(), [])
        self.assertEqual(
            guest.get(f"/media/upload/{ticket['id']}").status_code, 404
        )
        self.assertEqual(
            guest.post(
                f"/api/v1/uploads/{ticket['id']}/finish", headers=WRITE
            ).status_code,
            404,
        )
        mine = guest.post(
            "/api/v1/uploads",
            json={"kind": "background", "name": "b.png", "size": len(PNG)},
            headers=WRITE,
        ).json()
        guest.put(
            f"/api/v1/uploads/{mine['id']}?offset=0",
            content=PNG,
            headers=WRITE,
        )
        guest.post(f"/api/v1/uploads/{mine['id']}/finish", headers=WRITE)
        self.assertEqual(
            [b["id"] for b in guest.get("/api/v1/backgrounds").json()],
            [mine["id"]],
        )

    def test_guests_see_only_allowed_engines(self):
        listed = [
            e["id"] for e in sign_in(GUEST_KEY).get("/api/v1/engines").json()
        ]
        self.assertEqual(listed, ["latentsync", "gaussiantalker"])
        status = sign_in(GUEST_KEY).get("/api/v1/status").json()
        self.assertEqual(sorted(status["engines"]), sorted(listed))
        owner = [
            e["id"] for e in sign_in(OWNER_KEY).get("/api/v1/engines").json()
        ]
        self.assertIn("minimax_h3", owner)
        self.assertIn("longcat", owner)


class QueueOrderTests(unittest.TestCase):
    def test_owner_jobs_go_before_guest_jobs(self):
        jobs = [
            {"id": "g1", "state": "queued", "created": "1", "guest": True},
            {"id": "o2", "state": "queued", "created": "2"},
            {"id": "o0", "state": "done", "created": "0"},
        ]
        self.assertEqual(services.next_job(jobs)["id"], "o2")
        self.assertEqual(services.next_job(jobs[:1])["id"], "g1")
        self.assertIsNone(services.next_job(jobs[2:]))


class ShowcaseFileTests(unittest.TestCase):
    def tearDown(self):
        showcase.path().unlink(missing_ok=True)

    def test_missing_or_broken_file_means_defaults(self):
        showcase.path().unlink(missing_ok=True)
        self.assertEqual(showcase.config(), showcase.DEFAULTS)
        settings.data.mkdir(parents=True, exist_ok=True)
        showcase.path().write_text("{not json")
        self.assertEqual(
            showcase.config()["engines"], showcase.DEFAULTS["engines"]
        )

    def test_unknown_keys_are_ignored(self):
        settings.data.mkdir(parents=True, exist_ok=True)
        showcase.path().write_text(
            json.dumps({"engines": ["latentsync"], "surprise": 1})
        )
        self.assertEqual(showcase.config()["engines"], ["latentsync"])
        self.assertNotIn("surprise", showcase.config())


if __name__ == "__main__":
    unittest.main()
