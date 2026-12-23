import unittest
from contextlib import contextmanager
from os import getenv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import SESSION_COOKIE, create_app
from backend.config import Settings


class SessionTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.settings = Settings(database_url=getenv(
            "TEST_DATABASE_URL", f"sqlite:///{Path(directory) / 'test.sqlite3'}",
        ))

    def test_browser_cookie_identifies_its_own_session(self):
        app = create_app(self.settings)
        with TestClient(app, base_url="https://testserver") as first:
            with TestClient(app, base_url="https://testserver") as second:
                started = first.post("/session")
                self.assertEqual(started.status_code, 200)
                cookie = started.headers["set-cookie"].lower()
                self.assertIn("httponly", cookie)
                self.assertIn("secure", cookie)
                self.assertIn("samesite=lax", cookie)
                self.assertEqual(first.get("/session").json(), started.json())
                self.assertEqual(first.post("/session").json(), started.json())

                session_id = started.json()["session_id"]
                self.assertEqual(
                    second.get("/session", params={"session_id": session_id}).status_code,
                    401,
                )
                second.cookies.set(SESSION_COOKIE, session_id)
                self.assertEqual(second.get("/session").status_code, 401)
                self.assertNotEqual(second.post("/session").json(), started.json())

                first.cookies.clear()
                self.assertEqual(first.get("/session").status_code, 401)

    def test_history_stream_ownership_and_restart(self):
        class Recorder:
            def __init__(self):
                self.spans = []
                self.requests = []

            def start_observation(self, **fields):
                self.requests.append(fields)
                return self

            @contextmanager
            def start_as_current_observation(self, **fields):
                self.spans.append(fields)
                yield self

            def update(self, **fields):
                if "status_code" in fields["metadata"]:
                    self.requests.append(fields)
                else:
                    self.spans.append(fields)

            def end(self):
                pass

            def flush(self):
                pass

        tracer = Recorder()
        with TestClient(create_app(self.settings, tracer), base_url="https://testserver") as first:
            first.post("/session").raise_for_status()
            thread = first.post("/threads").raise_for_status().json()
            endpoint = f"/threads/{thread['id']}"
            body = {"thread_id": thread["id"], "message": "   "}
            self.assertEqual(first.post("/chat", json=body).status_code, 422)
            body["message"] = "Sample private query"
            self.assertEqual(first.post("/chat", json=body, headers={"Origin": "https://other.test"}).status_code, 403)
            preflight = first.options("/chat", headers={
                "Origin": self.settings.browser_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            })
            self.assertEqual(preflight.status_code, 200)
            self.assertEqual(preflight.headers["access-control-allow-origin"], self.settings.browser_origin)
            self.assertEqual(preflight.headers["access-control-allow-credentials"], "true")
            with TestClient(first.app, base_url="https://testserver") as second:
                second.post("/session").raise_for_status()
                self.assertEqual(second.get("/threads").json(), [])
                self.assertEqual(second.get(endpoint).status_code, 404)
                self.assertEqual(second.post("/chat", json=body).status_code, 404)
                self.assertEqual(second.delete(endpoint).status_code, 404)
            cookie = first.cookies.get(SESSION_COOKIE)
            result = {"results": [{"title": "Test Phone", "ram_gb": 8, "storage_gb": 128}]}
            with (
                patch("backend.app.search", return_value=result) as search,
                patch("backend.tools.product_tools.search", return_value=result),
            ):
                for query in ("Gaming phones", "Phone comparison", "Good display", "Battery", "Sample private query"):
                    body["message"] = query
                    reply = first.post("/chat", json=body).raise_for_status()
                    self.assertIn("text/event-stream", reply.headers["content-type"])
                    self.assertLess(reply.text.index("event: progress"), reply.text.index("event: final"))
                    self.assertIn("Test Phone", reply.text)
                search.assert_called_with("Sample private query", limit=3, tracer=tracer)
            self.assertEqual(len(tracer.spans), 15)
            for idx in range(0, 15, 3):
                self.assertEqual(tracer.spans[idx], {"as_type": "span", "name": "v3.chat"})
                self.assertEqual(tracer.spans[idx + 1], {"as_type": "span", "name": "v3.retrieval.evaluate"})
                meta = tracer.spans[idx + 2]["metadata"]
                self.assertEqual(meta["outcome"], "saved")
                self.assertIn("eval_passed", meta)
                self.assertNotIn("message", meta)
                self.assertNotIn("cookie", meta)
            self.assertIn({"as_type": "span", "name": "v3.request"}, tracer.requests)
            self.assertIn({"metadata": {"status_code": 403}}, tracer.requests)
        with TestClient(create_app(self.settings), base_url="https://testserver") as reopened:
            reopened.cookies.set(SESSION_COOKIE, cookie)
            self.assertEqual(reopened.get("/threads").json(), [thread])
            history = reopened.get(endpoint).json()["messages"]
            self.assertEqual(len(history), 10)
            self.assertEqual(history[-2]["content"], "Sample private query")
            self.assertIn("Test Phone", history[-1]["content"])
            self.assertEqual(reopened.delete(endpoint).status_code, 204)
            self.assertEqual(reopened.get(endpoint).status_code, 404)
            reopened.cookies.clear()
            self.assertEqual(reopened.get("/threads").status_code, 401)


if __name__ == "__main__":
    unittest.main()
