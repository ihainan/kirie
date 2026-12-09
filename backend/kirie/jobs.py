"""Disk-backed job store and in-process SSE event bus."""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import uuid
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def validate_safe_id(value: str, label: str = "id") -> str:
    if not SAFE_ID_RE.match(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


class JobEventBus:
    """In-process pub/sub event bus for streaming job progress via SSE."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any] | None]]] = {}

    async def publish(self, job_id: str, event: str, data: dict[str, Any]) -> None:
        subscribers = list(self._subscribers.get(job_id, ()))
        if not subscribers:
            return
        message = {"event": event, "data": data}
        for queue in subscribers:
            await queue.put(message)

    async def close_job(self, job_id: str) -> None:
        subscribers = list(self._subscribers.get(job_id, ()))
        for queue in subscribers:
            await queue.put(None)

    async def subscribe(self, job_id: str) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._subscribers.setdefault(job_id, set()).add(queue)
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            subs = self._subscribers.get(job_id)
            if subs is not None:
                subs.discard(queue)
                if not subs:
                    self._subscribers.pop(job_id, None)


class JobStore:
    """Manages job directories and status records under KIRIE_DATA_DIR."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        resolved = data_dir or os.environ.get("KIRIE_DATA_DIR") or "./data"
        self.data_dir = Path(resolved).resolve()
        self.jobs_dir = self.data_dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.bus = JobEventBus()
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    def job_dir(self, job_id: str) -> Path:
        validate_safe_id(job_id, "job_id")
        path = (self.jobs_dir / job_id).resolve()
        if not path.is_relative_to(self.jobs_dir):
            raise ValueError("Invalid job path")
        return path

    def job_json_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "job.json"

    def _write_record(self, job_id: str, record: dict[str, Any]) -> None:
        path = self.job_json_path(job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def create_job(
        self,
        *,
        filename: str,
        image_bytes: bytes,
        image_ext: str,
        base_url: str,
        image_model: str,
        llm_model: str,
    ) -> tuple[dict[str, Any], Path]:
        """Create a new job directory on disk and persist initial job.json (never storing API key)."""
        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        job_id = f"{stamp}_{uuid.uuid4().hex[:8]}"
        jdir = self.job_dir(job_id)
        jdir.mkdir(parents=True, exist_ok=True)

        ext = image_ext.lower().lstrip(".") or "png"
        raw_path = jdir / f"upload.{ext}"
        raw_path.write_bytes(image_bytes)

        now = utc_now_iso()
        record: dict[str, Any] = {
            "id": job_id,
            "status": "queued",
            "filename": Path(filename).name[:120] if filename else f"upload.{ext}",
            "createdAt": now,
            "updatedAt": now,
            "baseUrl": base_url.strip().rstrip("/"),
            "imageModel": image_model,
            "llmModel": llm_model,
            "error": None,
            "nonRiggableReason": None,
            "steps": [],
            "parts": {},
            "warnings": [],
            "score": None,
            "analysisSummary": None,
            "hasModel": False,
        }
        self._write_record(job_id, record)
        return record, raw_path

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        try:
            path = self.job_json_path(job_id)
        except ValueError:
            return None
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def list_jobs(self) -> list[dict[str, Any]]:
        """Return all jobs sorted newest first by createdAt."""
        records: list[dict[str, Any]] = []
        if not self.jobs_dir.is_dir():
            return records
        for child in self.jobs_dir.iterdir():
            if not child.is_dir():
                continue
            jpath = child / "job.json"
            if not jpath.is_file():
                continue
            try:
                records.append(json.loads(jpath.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        records.sort(key=lambda r: str(r.get("createdAt") or ""), reverse=True)
        return records

    def update_job(self, job_id: str, mutator: Any) -> dict[str, Any]:
        record = self.get_job(job_id)
        if record is None:
            raise FileNotFoundError(f"Job not found: {job_id}")
        mutator(record)
        record["updatedAt"] = utc_now_iso()
        self._write_record(job_id, record)
        return record

    def recover_interrupted_jobs(self) -> int:
        """Mark any queued or running jobs from a prior process as failed ('interrupted')."""
        recovered = 0
        for record in self.list_jobs():
            if record.get("status") in ("queued", "running"):
                job_id = str(record["id"])
                record["status"] = "failed"
                record["error"] = "interrupted"
                record["updatedAt"] = utc_now_iso()
                self._write_record(job_id, record)
                recovered += 1
        return recovered

    def register_task(self, job_id: str, task: asyncio.Task[Any]) -> None:
        self._tasks[job_id] = task

        def _cleanup(_t: asyncio.Task[Any]) -> None:
            if self._tasks.get(job_id) is _t:
                self._tasks.pop(job_id, None)

        task.add_done_callback(_cleanup)

    def delete_job(self, job_id: str) -> bool:
        task = self._tasks.pop(job_id, None)
        if task is not None and not task.done():
            task.cancel()
        try:
            jdir = self.job_dir(job_id)
        except ValueError:
            return False
        if not jdir.exists():
            return False
        shutil.rmtree(jdir)
        return True

    def build_export_zip(self, job_id: str) -> bytes:
        """Create an in-memory zip archive of model.json, parts/*.png, preview.png, and input.png."""
        model_dir = self.job_dir(job_id) / "model"
        if not (model_dir / "model.json").is_file():
            raise FileNotFoundError(f"Model not ready for job {job_id}")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for root_name in ("model.json", "preview.png", "input.png"):
                fpath = model_dir / root_name
                if fpath.is_file():
                    zf.write(fpath, arcname=root_name)
            parts_dir = model_dir / "parts"
            if parts_dir.is_dir():
                for png in sorted(parts_dir.glob("*.png")):
                    zf.write(png, arcname=f"parts/{png.name}")
        return buf.getvalue()
