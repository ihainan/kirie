"""Integration tests against a strict local fake Gemini HTTP server."""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import threading
import zipfile
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image, ImageDraw

from kirie.app import create_app
from kirie.gemini import GeminiClient

TEST_API_KEY = "AIzaSy-KIRIE-SECRET-DO-NOT-PERSIST-998877"


def _make_sample_character_bytes(size: tuple[int, int] = (300, 400)) -> bytes:
    """Create a small synthetic character illustration (pinkish/warm tones so green is chosen as key)."""
    img = Image.new("RGB", size, (235, 225, 220))
    draw = ImageDraw.Draw(img)
    w, h = size
    # Torso
    draw.rectangle((int(w * 0.3), int(h * 0.45), int(w * 0.7), int(h * 0.92)), fill=(50, 55, 110))
    # Head
    draw.ellipse((int(w * 0.34), int(h * 0.12), int(w * 0.66), int(h * 0.42)), fill=(245, 215, 200))
    # Hair
    draw.rectangle((int(w * 0.32), int(h * 0.08), int(w * 0.68), int(h * 0.22)), fill=(35, 30, 40))
    # Eyes
    draw.ellipse((int(w * 0.40), int(h * 0.24), int(w * 0.46), int(h * 0.29)), fill=(190, 40, 60))
    draw.ellipse((int(w * 0.54), int(h * 0.24), int(w * 0.60), int(h * 0.29)), fill=(190, 40, 60))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _render_fake_part_png(part_id: str, key_rgb: tuple[int, int, int], aspect: str, *, empty: bool = False) -> bytes:
    """Render a part at the real Gemini model output resolution (2048 px on the long side)."""
    if aspect == "1:1":
        size = (2048, 2048)
    elif aspect == "3:4":
        size = (1536, 2048)
    else:
        size = (2048, 2048)

    img = Image.new("RGB", size, key_rgb)
    if not empty:
        draw = ImageDraw.Draw(img)
        w, h = size
        if part_id == "eyes":
            # Draw two eyes on left and right of center
            draw.ellipse((int(w * 0.28), int(h * 0.42), int(w * 0.40), int(h * 0.54)), fill=(190, 40, 60))
            draw.ellipse((int(w * 0.60), int(h * 0.42), int(w * 0.72), int(h * 0.54)), fill=(190, 40, 60))
        elif part_id == "eyes_closed":
            draw.rectangle((int(w * 0.28), int(h * 0.47), int(w * 0.40), int(h * 0.50)), fill=(25, 20, 25))
            draw.rectangle((int(w * 0.60), int(h * 0.47), int(w * 0.72), int(h * 0.50)), fill=(25, 20, 25))
        elif part_id in ("mouth", "mouth_open"):
            dy = 0.06 if part_id == "mouth_open" else 0.03
            draw.ellipse(
                (int(w * 0.44), int(h * 0.68), int(w * 0.56), int(h * (0.68 + dy))),
                fill=(185, 75, 85),
            )
        elif part_id == "brows":
            draw.rectangle((int(w * 0.28), int(h * 0.34), int(w * 0.40), int(h * 0.37)), fill=(35, 30, 40))
            draw.rectangle((int(w * 0.60), int(h * 0.34), int(w * 0.72), int(h * 0.37)), fill=(35, 30, 40))
        elif part_id == "face_base":
            draw.ellipse((int(w * 0.2), int(h * 0.18), int(w * 0.8), int(h * 0.82)), fill=(245, 215, 200))
        elif part_id == "hair_tail_left":
            draw.rectangle((int(w * 0.65), int(h * 0.22), int(w * 0.80), int(h * 0.78)), fill=(30, 26, 38))
        elif part_id == "front_hair":
            draw.rectangle((int(w * 0.30), int(h * 0.08), int(w * 0.70), int(h * 0.24)), fill=(32, 28, 40))
        else:
            # body or fallback
            draw.rectangle((int(w * 0.30), int(h * 0.42), int(w * 0.70), int(h * 0.92)), fill=(50, 55, 110))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class FakeGeminiServer:
    """Strict local HTTP fake Gemini API server with fault injection."""

    def __init__(self, *, riggable: bool = True, inject_faults: bool = True) -> None:
        self.riggable = riggable
        self.inject_faults = inject_faults
        self.lock = threading.Lock()
        self.llm_calls = 0
        self.image_calls = 0
        self.part_attempts: dict[str, int] = defaultdict(int)
        self.injected_events: list[str] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url = ""

    def start(self) -> None:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _check_auth(self) -> bool:
                if self.headers.get("x-goog-api-key") != TEST_API_KEY:
                    self._send_json(401, {"error": {"message": "Invalid API key"}})
                    return False
                return True

            def do_GET(self) -> None:
                if not self._check_auth():
                    return
                if self.path.startswith("/v1beta/models"):
                    self._send_json(
                        200,
                        {
                            "models": [
                                {"name": "models/gemini-4-neon"},
                                {"name": "models/gemini-nano-banana-3"},
                                {"name": "models/gemini-2.5-flash"},
                            ]
                        },
                    )
                    return
                self._send_json(404, {"error": {"message": "Not found"}})

            def do_POST(self) -> None:
                if not self._check_auth():
                    return
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                body = json.loads(raw.decode("utf-8"))
                gen_cfg = body.get("generationConfig") or {}

                # Analysis LLM call
                if gen_cfg.get("responseMimeType") == "application/json":
                    with parent.lock:
                        parent.llm_calls += 1
                    if not parent.riggable:
                        analysis = {
                            "riggable": False,
                            "reason": "Character is facing away in a full back view.",
                            "view": "side",
                            "framing": "full_body",
                            "head_box": [0.3, 0.1, 0.7, 0.4],
                            "parts": [],
                            "keypoints": {},
                        }
                    else:
                        analysis = {
                            "riggable": True,
                            "reason": "Clean front view anime character.",
                            "view": "front",
                            "framing": "upper_body",
                            "head_box": [0.30, 0.08, 0.70, 0.44],
                            "parts": [
                                {"id": "hair_tail_left", "desc": "left twin tail"},
                                {"id": "body", "desc": "navy blazer body"},
                                {"id": "face_base", "desc": "face skin"},
                                {"id": "eye_left", "desc": "left red eye"},
                                {"id": "eye_right", "desc": "right red eye"},
                                {"id": "brows", "desc": "thin dark brows"},
                                {"id": "mouth", "desc": "small neutral mouth"},
                                {"id": "front_hair", "desc": "black bangs"},
                            ],
                            "keypoints": {
                                "head_pivot": [0.5, 0.38],
                                "eye_left_center": [0.57, 0.26],
                                "eye_right_center": [0.43, 0.26],
                                "mouth_center": [0.5, 0.34],
                                "neck_base": [0.5, 0.42],
                                "chest_center": [0.5, 0.60],
                            },
                        }
                    self._send_json(
                        200,
                        {"candidates": [{"content": {"parts": [{"text": json.dumps(analysis)}]}}]},
                    )
                    return

                # Image generation call
                parts = body["contents"][0]["parts"]
                prompt_text = next((p["text"] for p in parts if "text" in p), "")
                m_part = re.search(r"Requested part:\s*([a-z0-9_]+)\s*=", prompt_text)
                part_id = m_part.group(1) if m_part else "unknown"
                m_hex = re.search(r"#([0-9A-Fa-f]{6})", prompt_text)
                if m_hex:
                    hx = m_hex.group(1)
                    key_rgb = (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
                else:
                    key_rgb = (0, 255, 0)
                aspect = (gen_cfg.get("imageConfig") or {}).get("aspectRatio", "3:4")

                with parent.lock:
                    parent.image_calls += 1
                    parent.part_attempts[part_id] += 1
                    attempt = parent.part_attempts[part_id]

                    if parent.inject_faults:
                        if part_id == "body" and attempt == 1:
                            parent.injected_events.append("429:body")
                            self._send_json(429, {"error": {"message": "Rate limit exceeded"}})
                            return
                        if part_id == "front_hair" and attempt == 1:
                            parent.injected_events.append("500:front_hair")
                            self._send_json(500, {"error": {"message": "Internal backend error"}})
                            return
                        if part_id == "brows" and attempt == 1:
                            parent.injected_events.append("no_image:brows")
                            self._send_json(
                                200,
                                {
                                    "candidates": [
                                        {
                                            "finishReason": "STOP",
                                            "content": {"parts": [{"text": "Cannot draw this right now"}]},
                                        }
                                    ]
                                },
                            )
                            return
                        if part_id == "mouth" and attempt == 1:
                            parent.injected_events.append("empty_part:mouth")
                            png_bytes = _render_fake_part_png(part_id, key_rgb, aspect, empty=True)
                            self._send_json(
                                200,
                                {
                                    "candidates": [
                                        {
                                            "content": {
                                                "parts": [
                                                    {
                                                        "inlineData": {
                                                            "mimeType": "image/png",
                                                            "data": base64.b64encode(png_bytes).decode("ascii"),
                                                        }
                                                    }
                                                ]
                                            }
                                        }
                                    ]
                                },
                            )
                            return

                png_bytes = _render_fake_part_png(part_id, key_rgb, aspect, empty=False)
                self._send_json(
                    200,
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "inlineData": {
                                                "mimeType": "image/png",
                                                "data": base64.b64encode(png_bytes).decode("ascii"),
                                            }
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                )

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}/v1beta"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)


def _fast_client_factory(base_url: str, api_key: str) -> GeminiClient:
    return GeminiClient(base_url, api_key, backoff_base=0.01, max_attempts=3)


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    current_event = "message"
    for line in raw_text.splitlines():
        if line.startswith("event: "):
            current_event = line[7:].strip()
        elif line.startswith("data: "):
            events.append((current_event, json.loads(line[6:])))
    return events


@pytest.mark.asyncio
async def test_connection_check_endpoint(tmp_path: Path) -> None:
    fake = FakeGeminiServer()
    fake.start()
    try:
        app = create_app(data_dir=tmp_path, client_factory=_fast_client_factory, serve_static=False)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Missing key -> 400
            r_missing = await client.post("/api/connection/check", json={"baseUrl": fake.base_url})
            assert r_missing.status_code == 400

            # Wrong key -> 401
            r_bad = await client.post(
                "/api/connection/check",
                json={"baseUrl": fake.base_url},
                headers={"X-Api-Key": "wrong-key"},
            )
            assert r_bad.status_code == 401
            assert "wrong-key" not in r_bad.text

            # Valid key -> 200 with model list
            r_ok = await client.post(
                "/api/connection/check",
                json={
                    "baseUrl": fake.base_url,
                    "imageModel": "gemini-nano-banana-3",
                    "llmModel": "gemini-4-neon",
                },
                headers={"X-Api-Key": TEST_API_KEY},
            )
            assert r_ok.status_code == 200
            data = r_ok.json()
            assert data["ok"] is True
            assert "gemini-4-neon" in data["models"]
            assert "gemini-nano-banana-3" in data["models"]
            assert data["imageModelExists"] is True
            assert data["llmModelExists"] is True
            assert TEST_API_KEY not in r_ok.text
    finally:
        fake.stop()


@pytest.mark.asyncio
async def test_full_job_faults_zip_regen_and_no_key_leak(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    fake = FakeGeminiServer(riggable=True, inject_faults=True)
    fake.start()
    try:
        app = create_app(data_dir=tmp_path, client_factory=_fast_client_factory, serve_static=False)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            sample_png = _make_sample_character_bytes((300, 400))
            r_create = await client.post(
                "/api/jobs",
                files={"image": ("girl.png", sample_png, "image/png")},
                data={
                    "baseUrl": fake.base_url,
                    "imageModel": "gemini-nano-banana-3",
                    "llmModel": "gemini-4-neon",
                },
                headers={"X-Api-Key": TEST_API_KEY},
            )
            assert r_create.status_code == 200
            job_id = r_create.json()["id"]

            # Stream SSE until job completes
            sse_chunks: list[str] = []
            async with client.stream("GET", f"/api/jobs/{job_id}/events") as resp:
                assert resp.status_code == 200
                async for text in resp.aiter_text():
                    sse_chunks.append(text)
            events = _parse_sse_events("".join(sse_chunks))
            event_names = [ev for ev, _ in events]
            assert "snapshot" in event_names
            assert "job_done" in event_names

            # Verify all 4 fault injections happened and recovered
            assert "429:body" in fake.injected_events
            assert "500:front_hair" in fake.injected_events
            assert "no_image:brows" in fake.injected_events
            assert "empty_part:mouth" in fake.injected_events
            assert fake.part_attempts["mouth"] == 2  # empty first -> regenerated once

            # Verify job status and model.json
            r_job = await client.get(f"/api/jobs/{job_id}")
            assert r_job.status_code == 200
            job_data = r_job.json()
            assert job_data["status"] == "done"
            assert job_data["hasModel"] is True
            assert TEST_API_KEY not in r_job.text

            r_model = await client.get(f"/api/jobs/{job_id}/model/model.json")
            assert r_model.status_code == 200
            model = r_model.json()
            assert model["format"] == "kirie-model"
            assert model["canvas"] == {"width": 300, "height": 400}  # resized back from 2048!
            part_ids = {p["id"] for p in model["parts"]}
            expected_parts = {
                "body",
                "face_base",
                "eye_left",
                "eye_right",
                "eyes_closed",
                "brows",
                "mouth",
                "mouth_open",
                "front_hair",
                "hair_tail_left",
            }
            assert expected_parts <= part_ids
            assert "eyes" not in part_ids

            # Verify thumbnail endpoint works
            r_thumb = await client.get(f"/api/jobs/{job_id}/thumbnails/body")
            assert r_thumb.status_code == 200
            assert r_thumb.headers["content-type"] == "image/png"

            # Verify export.zip contents
            r_zip = await client.get(f"/api/jobs/{job_id}/export.zip")
            assert r_zip.status_code == 200
            with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
                names = set(zf.namelist())
                assert "model.json" in names
                assert "preview.png" in names
                assert "input.png" in names
                assert "parts/body.png" in names
                assert "parts/eye_left.png" in names
                assert "parts/eye_right.png" in names

            # Regenerate one part (eye_left -> re-generates eyes and re-splits)
            eyes_before = fake.part_attempts["eyes"]
            r_regen = await client.post(
                f"/api/jobs/{job_id}/parts/eye_left/regenerate",
                json={"baseUrl": fake.base_url, "imageModel": "gemini-nano-banana-3"},
                headers={"X-Api-Key": TEST_API_KEY},
            )
            assert r_regen.status_code == 200
            assert r_regen.json()["regeneratedPart"] == "eyes"
            assert fake.part_attempts["eyes"] == eyes_before + 1
            assert TEST_API_KEY not in r_regen.text

            # Verify GET /api/jobs returns newest first
            r_list = await client.get("/api/jobs")
            assert r_list.status_code == 200
            assert r_list.json()[0]["id"] == job_id

        # Hard security requirement: grep entire data directory AND captured logs for the API key
        key_bytes = TEST_API_KEY.encode("utf-8")
        for path in tmp_path.rglob("*"):
            if path.is_file():
                assert key_bytes not in path.read_bytes(), f"API key leaked into file {path}"
        for record in caplog.records:
            assert TEST_API_KEY not in record.getMessage(), "API key leaked into logs"
        assert TEST_API_KEY not in caplog.text
    finally:
        fake.stop()


@pytest.mark.asyncio
async def test_non_riggable_stops_before_any_image_calls(tmp_path: Path) -> None:
    fake = FakeGeminiServer(riggable=False, inject_faults=False)
    fake.start()
    try:
        app = create_app(data_dir=tmp_path, client_factory=_fast_client_factory, serve_static=False)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_create = await client.post(
                "/api/jobs",
                files={"image": ("back.png", _make_sample_character_bytes((200, 200)), "image/png")},
                data={
                    "baseUrl": fake.base_url,
                    "imageModel": "gemini-nano-banana-3",
                    "llmModel": "gemini-4-neon",
                },
                headers={"X-Api-Key": TEST_API_KEY},
            )
            assert r_create.status_code == 200
            job_id = r_create.json()["id"]

            sse_chunks: list[str] = []
            async with client.stream("GET", f"/api/jobs/{job_id}/events") as resp:
                async for text in resp.aiter_text():
                    sse_chunks.append(text)
            events = _parse_sse_events("".join(sse_chunks))
            assert any(ev == "job_failed" for ev, _ in events)

            r_job = await client.get(f"/api/jobs/{job_id}")
            job = r_job.json()
            assert job["status"] == "failed"
            assert "back view" in (job["nonRiggableReason"] or "")
            assert fake.llm_calls == 1
            assert fake.image_calls == 0
    finally:
        fake.stop()


@pytest.mark.asyncio
async def test_restart_recovery_upload_validation_and_delete(tmp_path: Path) -> None:
    # Seed a "running" job on disk to simulate a crash/restart
    stale_dir = tmp_path / "jobs" / "20261209_000000_stale01"
    stale_dir.mkdir(parents=True)
    (stale_dir / "job.json").write_text(
        json.dumps(
            {
                "id": "20261209_000000_stale01",
                "status": "running",
                "createdAt": "2026-12-09T00:00:00Z",
                "updatedAt": "2026-12-09T00:00:00Z",
                "error": None,
            }
        ),
        encoding="utf-8",
    )

    app = create_app(data_dir=tmp_path, client_factory=_fast_client_factory, serve_static=False)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_stale = await client.get("/api/jobs/20261209_000000_stale01")
            assert r_stale.status_code == 200
            assert r_stale.json()["status"] == "failed"
            assert r_stale.json()["error"] == "interrupted"

            # Reject non-image file
            r_bad_type = await client.post(
                "/api/jobs",
                files={"image": ("notes.txt", b"hello world", "text/plain")},
                headers={"X-Api-Key": TEST_API_KEY},
            )
            assert r_bad_type.status_code == 400

            # Reject > 20 MB upload
            too_big = b"\x00" * (20 * 1024 * 1024 + 1024)
            r_big = await client.post(
                "/api/jobs",
                files={"image": ("huge.png", too_big, "image/png")},
                headers={"X-Api-Key": TEST_API_KEY},
            )
            assert r_big.status_code == 413

            # Delete job
            r_del = await client.delete("/api/jobs/20261209_000000_stale01")
            assert r_del.status_code == 200
            assert r_del.json()["deleted"] is True
            r_after = await client.get("/api/jobs/20261209_000000_stale01")
            assert r_after.status_code == 404


@pytest.mark.asyncio
async def test_production_static_serving(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "demo").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><title>Kirie</title>", encoding="utf-8")
    (dist_dir / "demo" / "model.json").write_text('{"format":"kirie-model","version":1}', encoding="utf-8")

    app = create_app(data_dir=tmp_path / "data", static_dir=dist_dir, serve_static=True)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_root = await client.get("/")
        assert r_root.status_code == 200
        assert "<title>Kirie</title>" in r_root.text

        r_demo = await client.get("/demo/model.json")
        assert r_demo.status_code == 200
        assert r_demo.json()["format"] == "kirie-model"

        r_api_404 = await client.get("/api/does-not-exist")
        assert r_api_404.status_code == 404


class DuplicateTestFakeGeminiServer(FakeGeminiServer):
    """Fake server where body duplicates headwear on attempt 1 and fixes it on retry,
    while back_hair under front_hair has different dark strand detail (must not trigger)."""

    def __init__(self) -> None:
        super().__init__(riggable=True, inject_faults=False)
        self.part_prompts: dict[str, list[str]] = defaultdict(list)

    def start(self) -> None:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                if self.headers.get("x-goog-api-key") != TEST_API_KEY:
                    self._send_json(401, {"error": {"message": "Invalid API key"}})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                gen_cfg = body.get("generationConfig") or {}

                if gen_cfg.get("responseMimeType") == "application/json":
                    analysis = {
                        "riggable": True,
                        "reason": "Clean front view hoodie character.",
                        "view": "front",
                        "framing": "upper_body",
                        "head_box": [0.28, 0.08, 0.72, 0.48],
                        "parts": [
                            {"id": "back_hair", "desc": "dark hair behind the head"},
                            {"id": "body", "desc": "navy hoodie torso and sleeves"},
                            {"id": "face_base", "desc": "face skin"},
                            {"id": "front_hair", "desc": "dark bangs with blue highlight"},
                            {"id": "headwear", "desc": "penguin hood with yellow badge"},
                        ],
                        "keypoints": {
                            "head_pivot": [0.5, 0.42],
                            "eye_left_center": [0.57, 0.28],
                            "eye_right_center": [0.43, 0.28],
                            "mouth_center": [0.5, 0.36],
                            "neck_base": [0.5, 0.48],
                            "chest_center": [0.5, 0.65],
                        },
                    }
                    self._send_json(
                        200,
                        {"candidates": [{"content": {"parts": [{"text": json.dumps(analysis)}]}}]},
                    )
                    return

                parts = body["contents"][0]["parts"]
                prompt_text = next((p["text"] for p in parts if "text" in p), "")
                m_part = re.search(r"Requested part:\s*([a-z0-9_]+)\s*=", prompt_text)
                part_id = m_part.group(1) if m_part else "unknown"
                m_hex = re.search(r"#([0-9A-Fa-f]{6})", prompt_text)
                key_rgb = (
                    (int(m_hex.group(1)[0:2], 16), int(m_hex.group(1)[2:4], 16), int(m_hex.group(1)[4:6], 16))
                    if m_hex
                    else (0, 255, 0)
                )

                with parent.lock:
                    parent.image_calls += 1
                    parent.part_attempts[part_id] += 1
                    attempt = parent.part_attempts[part_id]
                    parent.part_prompts[part_id].append(prompt_text)

                size = (2048, 2048) if part_id == "face_base" else (1536, 2048)
                w, h = size
                img = Image.new("RGB", size, key_rgb)
                draw = ImageDraw.Draw(img)

                if part_id == "headwear":
                    draw.rectangle((int(w * 0.25), int(h * 0.06), int(w * 0.75), int(h * 0.44)), fill=(35, 45, 75))
                    draw.ellipse((int(w * 0.52), int(h * 0.14), int(w * 0.66), int(h * 0.26)), fill=(235, 175, 55))
                elif part_id == "body":
                    # Torso always present
                    draw.rectangle((int(w * 0.22), int(h * 0.48), int(w * 0.78), int(h * 0.94)), fill=(45, 65, 115))
                    if attempt == 1:
                        # Erroneously duplicate the penguin hood + badge on first attempt
                        draw.rectangle((int(w * 0.25), int(h * 0.06), int(w * 0.75), int(h * 0.44)), fill=(35, 45, 75))
                        draw.ellipse((int(w * 0.52), int(h * 0.14), int(w * 0.66), int(h * 0.26)), fill=(235, 175, 55))
                elif part_id == "back_hair":
                    # Completed dark hair mass behind face/bangs (darker smooth fill)
                    draw.rectangle((int(w * 0.28), int(h * 0.12), int(w * 0.72), int(h * 0.48)), fill=(18, 16, 24))
                elif part_id == "front_hair":
                    # Dark bangs with distinct brighter strand details (color diff >= 12 from back_hair)
                    draw.rectangle((int(w * 0.30), int(h * 0.14), int(w * 0.70), int(h * 0.32)), fill=(48, 42, 62))
                    for sx in range(int(w * 0.32), int(w * 0.68), 40):
                        draw.rectangle((sx, int(h * 0.14), sx + 18, int(h * 0.32)), fill=(68, 58, 86))
                else:
                    draw.ellipse((int(w * 0.2), int(h * 0.2), int(w * 0.8), int(h * 0.8)), fill=(242, 212, 198))

                buf = io.BytesIO()
                img.save(buf, format="PNG")
                self._send_json(
                    200,
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "inlineData": {
                                                "mimeType": "image/png",
                                                "data": base64.b64encode(buf.getvalue()).decode("ascii"),
                                            }
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                )

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}/v1beta"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()


@pytest.mark.asyncio
async def test_duplicate_body_containing_headwear_triggers_single_regeneration(tmp_path: Path) -> None:
    fake = DuplicateTestFakeGeminiServer()
    fake.start()
    try:
        app = create_app(data_dir=tmp_path, client_factory=_fast_client_factory, serve_static=False)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_create = await client.post(
                "/api/jobs",
                files={"image": ("hoodie.png", _make_sample_character_bytes((300, 400)), "image/png")},
                data={
                    "baseUrl": fake.base_url,
                    "imageModel": "gemini-nano-banana-3",
                    "llmModel": "gemini-4-neon",
                },
                headers={"X-Api-Key": TEST_API_KEY},
            )
            assert r_create.status_code == 200
            job_id = r_create.json()["id"]

            sse_chunks: list[str] = []
            async with client.stream("GET", f"/api/jobs/{job_id}/events") as resp:
                assert resp.status_code == 200
                async for text in resp.aiter_text():
                    sse_chunks.append(text)
            events = _parse_sse_events("".join(sse_chunks))
            assert any(ev == "duplicate_warnings" for ev, _ in events)
            assert any(ev == "job_done" for ev, _ in events)

            # body must have been regenerated exactly once (initial + 1 duplicate retry)
            assert fake.part_attempts["body"] == 2
            assert "headwear" in fake.part_prompts["body"][1]
            assert "CORRECTION" in fake.part_prompts["body"][1]

            # back_hair under front_hair with different strand detail must NOT trigger retry
            assert fake.part_attempts["back_hair"] == 1

            # Warnings persisted in job.json
            r_job = await client.get(f"/api/jobs/{job_id}")
            job = r_job.json()
            warnings = job["warnings"]
            assert len(warnings) == 1
            assert warnings[0]["part"] == "body"
            assert warnings[0]["duplicatedPart"] == "headwear"
            assert warnings[0]["share"] > 0.5
            assert warnings[0]["fixed"] is True
    finally:
        fake.stop()
