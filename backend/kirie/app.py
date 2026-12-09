"""FastAPI application for Kirie."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from kirie.constants import (
    ALLOWED_IMAGE_FORMATS,
    DEFAULT_BASE_URL,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_LLM_MODEL,
    MAX_UPLOAD_BYTES,
)
from kirie.gemini import GeminiClient, GeminiError
from kirie.jobs import JobStore, utc_now_iso, validate_safe_id
from kirie.pipeline.runner import NonRiggableError, regenerate_single_part, run_pipeline

logger = logging.getLogger("kirie")

ClientFactory = Callable[[str, str], GeminiClient]


class ConnectionCheckRequest(BaseModel):
    baseUrl: str = Field(default=DEFAULT_BASE_URL)
    imageModel: str | None = Field(default=DEFAULT_IMAGE_MODEL)
    llmModel: str | None = Field(default=DEFAULT_LLM_MODEL)


class RegeneratePartRequest(BaseModel):
    baseUrl: str = Field(default=DEFAULT_BASE_URL)
    imageModel: str = Field(default=DEFAULT_IMAGE_MODEL)


def _default_client_factory(base_url: str, api_key: str) -> GeminiClient:
    return GeminiClient(base_url, api_key)


def _require_api_key(x_api_key: str | None) -> str:
    key = (x_api_key or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="Missing X-Api-Key header")
    return key


def _resolve_static_dir(explicit: Path | str | None = None) -> Path | None:
    if explicit is not None:
        p = Path(explicit).resolve()
        return p if p.is_dir() else None
    env_dir = os.environ.get("KIRIE_STATIC_DIR")
    if env_dir:
        p = Path(env_dir).resolve()
        return p if p.is_dir() else None
    # Default: <repo_root>/frontend/dist relative to backend/kirie/app.py
    repo_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if repo_dist.is_dir() and (repo_dist / "index.html").is_file():
        return repo_dist
    return None


def _sse_frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def create_app(
    *,
    data_dir: Path | str | None = None,
    static_dir: Path | str | None = None,
    client_factory: ClientFactory | None = None,
    serve_static: bool = True,
) -> FastAPI:
    """Create and configure the Kirie FastAPI application."""
    store = JobStore(data_dir=data_dir)
    make_client = client_factory or _default_client_factory
    resolved_static = _resolve_static_dir(static_dir) if serve_static else None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        recovered = store.recover_interrupted_jobs()
        if recovered:
            logger.info("Marked %d interrupted job(s) as failed on startup", recovered)
        yield
        # Cancel any still-running background tasks on shutdown
        for task in list(store._tasks.values()):
            if not task.done():
                task.cancel()

    app = FastAPI(title="Kirie", version="1.0.0", lifespan=lifespan)
    app.state.job_store = store

    @app.post("/api/connection/check")
    async def check_connection(
        payload: ConnectionCheckRequest,
        x_api_key: str | None = Header(default=None, alias="X-Api-Key"),
    ) -> dict[str, Any]:
        api_key = _require_api_key(x_api_key)
        base_url = payload.baseUrl.strip().rstrip("/")
        if not base_url:
            raise HTTPException(status_code=400, detail="Missing baseUrl")
        try:
            async with make_client(base_url, api_key) as client:
                models = await client.list_models()
        except GeminiError as exc:
            status = exc.status_code if exc.status_code in (400, 401, 403, 404) else 502
            raise HTTPException(status_code=status, detail=str(exc)) from exc

        model_set = set(models)
        return {
            "ok": True,
            "models": models,
            "imageModel": payload.imageModel,
            "llmModel": payload.llmModel,
            "imageModelExists": (payload.imageModel in model_set) if payload.imageModel else None,
            "llmModelExists": (payload.llmModel in model_set) if payload.llmModel else None,
        }

    @app.post("/api/jobs")
    async def create_job(
        image: UploadFile = File(...),
        baseUrl: str = Form(default=DEFAULT_BASE_URL),
        imageModel: str = Form(default=DEFAULT_IMAGE_MODEL),
        llmModel: str = Form(default=DEFAULT_LLM_MODEL),
        x_api_key: str | None = Header(default=None, alias="X-Api-Key"),
    ) -> dict[str, Any]:
        api_key = _require_api_key(x_api_key)

        # Read with strict 20 MB cap
        chunks: list[bytes] = []
        total_size = 0
        while True:
            chunk = await image.read(1024 * 1024)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Image exceeds the 20 MB size limit",
                )
            chunks.append(chunk)

        if total_size == 0:
            raise HTTPException(status_code=400, detail="Uploaded image is empty")

        raw_bytes = b"".join(chunks)
        try:
            with Image.open(io.BytesIO(raw_bytes)) as opened:
                fmt = (opened.format or "").upper()
                opened.verify()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid image") from exc

        if fmt not in ALLOWED_IMAGE_FORMATS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported image format {fmt or 'unknown'}. Allowed: PNG, JPEG, WEBP.",
            )

        ext_map = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
        record, raw_path = store.create_job(
            filename=image.filename or f"upload.{ext_map[fmt]}",
            image_bytes=raw_bytes,
            image_ext=ext_map[fmt],
            base_url=baseUrl,
            image_model=imageModel.strip() or DEFAULT_IMAGE_MODEL,
            llm_model=llmModel.strip() or DEFAULT_LLM_MODEL,
        )
        job_id = str(record["id"])
        task = asyncio.create_task(
            _execute_job(
                store=store,
                make_client=make_client,
                job_id=job_id,
                raw_path=raw_path,
                base_url=record["baseUrl"],
                api_key=api_key,
                image_model=record["imageModel"],
                llm_model=record["llmModel"],
            )
        )
        store.register_task(job_id, task)
        return {"id": job_id}

    @app.get("/api/jobs")
    async def list_jobs() -> list[dict[str, Any]]:
        return store.list_jobs()

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> dict[str, Any]:
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return record

    @app.get("/api/jobs/{job_id}/events")
    async def stream_job_events(job_id: str, request: Request) -> StreamingResponse:
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Job not found")

        async def _event_stream() -> AsyncIterator[str]:
            current = store.get_job(job_id)
            if current is None:
                return
            yield _sse_frame("snapshot", current)

            status = current.get("status")
            if status == "done":
                yield _sse_frame("job_done", current)
                return
            if status == "failed":
                yield _sse_frame("job_failed", current)
                return

            sub_iter = store.bus.subscribe(job_id).__aiter__()
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(sub_iter.__anext__(), timeout=15.0)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    latest = store.get_job(job_id)
                    if latest is None or latest.get("status") in ("done", "failed"):
                        if latest is not None:
                            ev = "job_done" if latest["status"] == "done" else "job_failed"
                            yield _sse_frame(ev, latest)
                        break
                    continue
                except StopAsyncIteration:
                    break

                yield _sse_frame(msg["event"], msg["data"])
                if msg["event"] in ("job_done", "job_failed"):
                    break

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/jobs/{job_id}/thumbnails/{part}")
    async def get_part_thumbnail(job_id: str, part: str) -> FileResponse:
        try:
            jdir = store.job_dir(job_id)
            safe_part = validate_safe_id(part, "part")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        thumb_path = jdir / "thumbs" / f"{safe_part}.png"
        if not thumb_path.is_file():
            thumb_path = jdir / "model" / "parts" / f"{safe_part}.png"
        if not thumb_path.is_file():
            raise HTTPException(status_code=404, detail="Thumbnail not found")
        return FileResponse(thumb_path, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.post("/api/jobs/{job_id}/parts/{part}/regenerate")
    async def regenerate_part(
        job_id: str,
        part: str,
        payload: RegeneratePartRequest,
        x_api_key: str | None = Header(default=None, alias="X-Api-Key"),
    ) -> dict[str, Any]:
        api_key = _require_api_key(x_api_key)
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Job not found")
        try:
            safe_part = validate_safe_id(part, "part")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        base_url = payload.baseUrl.strip().rstrip("/") or str(record.get("baseUrl") or DEFAULT_BASE_URL)
        image_model = payload.imageModel.strip() or str(record.get("imageModel") or DEFAULT_IMAGE_MODEL)

        try:
            async with make_client(base_url, api_key) as client:
                result = await regenerate_single_part(
                    job_id=job_id,
                    job_dir=store.job_dir(job_id),
                    part_id=safe_part,
                    client=client,
                    image_model=image_model,
                )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except GeminiError as exc:
            status = exc.status_code if exc.status_code in (400, 401, 403, 404) else 502
            raise HTTPException(status_code=status, detail=str(exc)) from exc

        regenerated_part = str(result["regeneratedPart"])

        def _update(rec: dict[str, Any]) -> None:
            rec["score"] = result["score"]
            rec["hasModel"] = True
            rec["warnings"] = result.get("warnings", [])
            parts_state = rec.setdefault("parts", {})
            updated_ids = ["eye_left", "eye_right"] if regenerated_part == "eyes" else [regenerated_part]
            if regenerated_part == "eyes":
                parts_state["eyes"] = {
                    "status": "done",
                    "error": None,
                    "opaquePixels": result["opaquePixels"],
                    "thumbnailUrl": f"/api/jobs/{job_id}/thumbnails/eyes",
                }
            for pid in updated_ids:
                parts_state[pid] = {
                    "status": "done",
                    "error": None,
                    "opaquePixels": result["opaquePixels"],
                    "thumbnailUrl": f"/api/jobs/{job_id}/thumbnails/{pid}",
                }

        updated = store.update_job(job_id, _update)
        return {
            "job": updated,
            "regeneratedPart": regenerated_part,
            "score": result["score"],
            "model": result["model"],
        }

    @app.get("/api/jobs/{job_id}/model/{path:path}")
    async def get_model_file(job_id: str, path: str) -> FileResponse:
        try:
            model_dir = (store.job_dir(job_id) / "model").resolve()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        target = (model_dir / path).resolve()
        if not target.is_relative_to(model_dir) or not target.is_file():
            raise HTTPException(status_code=404, detail="Model file not found")
        media = "application/json" if target.suffix == ".json" else "image/png" if target.suffix == ".png" else None
        return FileResponse(target, media_type=media, headers={"Cache-Control": "no-store"})

    @app.get("/api/jobs/{job_id}/export.zip")
    async def export_job_zip(job_id: str) -> Response:
        record = store.get_job(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Job not found")
        try:
            zip_bytes = store.build_export_zip(job_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="kirie-{job_id}.zip"'},
        )

    @app.delete("/api/jobs/{job_id}")
    async def delete_job(job_id: str) -> dict[str, Any]:
        deleted = store.delete_job(job_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Job not found")
        await store.bus.close_job(job_id)
        return {"deleted": True, "id": job_id}

    if resolved_static is not None:
        index_html = resolved_static / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_frontend(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (resolved_static / full_path).resolve()
            if full_path and candidate.is_relative_to(resolved_static) and candidate.is_file():
                return FileResponse(candidate)
            if index_html.is_file():
                return FileResponse(index_html)
            raise HTTPException(status_code=404, detail="Frontend build not found")

    return app


async def _execute_job(
    *,
    store: JobStore,
    make_client: ClientFactory,
    job_id: str,
    raw_path: Path,
    base_url: str,
    api_key: str,
    image_model: str,
    llm_model: str,
) -> None:
    """Background worker that runs the pipeline and updates job state + SSE bus."""
    store.update_job(job_id, lambda r: r.__setitem__("status", "running"))

    async def _emit(event: str, payload: dict[str, Any]) -> None:
        now = utc_now_iso()

        def _apply(rec: dict[str, Any]) -> None:
            if event == "step_started":
                step_name = str(payload["step"])
                steps = rec.setdefault("steps", [])
                entry = next((s for s in steps if s.get("name") == step_name), None)
                if entry is None:
                    entry = {"name": step_name}
                    steps.append(entry)
                entry["status"] = "running"
                entry["startedAt"] = now
                if step_name == "generate_parts" and "parts" in payload:
                    parts_map = rec.setdefault("parts", {})
                    for pid in payload["parts"]:
                        parts_map.setdefault(pid, {"status": "pending", "error": None, "thumbnailUrl": None})
            elif event == "step_finished":
                step_name = str(payload["step"])
                steps = rec.setdefault("steps", [])
                entry = next((s for s in steps if s.get("name") == step_name), None)
                if entry is None:
                    entry = {"name": step_name}
                    steps.append(entry)
                entry["status"] = "done"
                entry["finishedAt"] = now
                entry["elapsedMs"] = payload.get("elapsedMs")
                if "detail" in payload:
                    entry["detail"] = payload["detail"]
                if "analysis" in payload:
                    rec["analysisSummary"] = payload["analysis"]
            elif event == "part_started":
                pid = str(payload["part"])
                rec.setdefault("parts", {})[pid] = {
                    "status": "running",
                    "error": None,
                    "thumbnailUrl": None,
                }
            elif event == "part_finished":
                pid = str(payload["part"])
                rec.setdefault("parts", {})[pid] = {
                    "status": "done",
                    "error": None,
                    "elapsedMs": payload.get("elapsedMs"),
                    "opaquePixels": payload.get("opaquePixels"),
                    "thumbnailUrl": payload.get("thumbnailUrl"),
                }
            elif event == "part_failed":
                pid = str(payload["part"])
                rec.setdefault("parts", {})[pid] = {
                    "status": "failed",
                    "error": payload.get("error"),
                    "thumbnailUrl": None,
                }
            elif event == "duplicate_warnings":
                rec["warnings"] = list(payload.get("warnings") or [])

        store.update_job(job_id, _apply)
        await store.bus.publish(job_id, event, payload)

    try:
        async with make_client(base_url, api_key) as client:
            result = await run_pipeline(
                job_id=job_id,
                job_dir=store.job_dir(job_id),
                raw_image_path=raw_path,
                client=client,
                llm_model=llm_model,
                image_model=image_model,
                emit=_emit,
            )
    except NonRiggableError as exc:
        reason = exc.reason

        def _mark_non_riggable(rec: dict[str, Any]) -> None:
            rec["status"] = "failed"
            rec["error"] = reason
            rec["nonRiggableReason"] = reason

        final_rec = store.update_job(job_id, _mark_non_riggable)
        await store.bus.publish(job_id, "job_failed", final_rec)
        await store.bus.close_job(job_id)
        logger.info("Job %s stopped: non-riggable (%s)", job_id, reason)
        return
    except asyncio.CancelledError:
        logger.info("Job %s cancelled", job_id)
        raise
    except Exception as exc:
        err_msg = str(exc)
        if api_key and api_key in err_msg:
            err_msg = err_msg.replace(api_key, "[REDACTED]")

        def _mark_failed(rec: dict[str, Any]) -> None:
            rec["status"] = "failed"
            rec["error"] = err_msg

        try:
            final_rec = store.update_job(job_id, _mark_failed)
            await store.bus.publish(job_id, "job_failed", final_rec)
            await store.bus.close_job(job_id)
        except FileNotFoundError:
            pass
        logger.warning("Job %s failed: %s", job_id, err_msg)
        return

    def _mark_done(rec: dict[str, Any]) -> None:
        rec["status"] = "done"
        rec["score"] = result["score"]
        rec["warnings"] = result.get("warnings", [])
        rec["hasModel"] = True
        rec["error"] = None

    final_rec = store.update_job(job_id, _mark_done)
    await store.bus.publish(job_id, "job_done", final_rec)
    await store.bus.close_job(job_id)
    logger.info("Job %s completed", job_id)


app = create_app()
