"""内存任务队列：单后台 worker、进度、取消、按需生成价格清单 Excel。"""

from __future__ import annotations

import queue
import shutil
import tempfile
import threading
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Literal

from .config import AppConfig
from .exporter import export_excel, export_report
from .inputs import ParsedInput
from .secondary.exporter import export_secondary_excel, secondary_rows
from .secondary.pipeline import run_secondary_batch
from .service import (
    BatchOptions,
    ItemResult,
    MODE_LABELS,
    all_shops_rows,
    flagship_rows,
    merge_brand_keywords,
    run_batch,
)

JobStatus = Literal["queued", "running", "done", "cancelled", "failed"]

MAX_JOBS = 30


class JobError(ValueError):
    """任务不存在或状态不允许。"""


class JobNotFound(JobError):
    pass


@dataclass
class Job:
    id: str
    mode: str
    options: BatchOptions
    queries: list[str]
    input_meta: dict
    created_at: str
    api_source: str = "default"
    # 用户自带淘宝客凭据时的配置覆盖；只在内存中使用，不进入任何返回给页面的载荷。
    config_override: AppConfig | None = field(default=None, repr=False)
    skus: list = field(default_factory=list)
    status: JobStatus = "queued"
    items: list[ItemResult] = field(default_factory=list)
    processed: int = 0
    total: int = 0
    current_index: int | None = None
    error: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    metrics: dict = field(default_factory=dict)

    def _completed_prefix(self) -> int:
        count = 0
        for item in self.items:
            if item.status == "pending":
                break
            count += 1
        return count

    def status_payload(self) -> dict:
        return {
            "job_id": self.id,
            "status": self.status,
            "mode": self.mode,
            "mode_label": MODE_LABELS.get(self.mode, self.mode),
            "api_source": self.api_source,
            "total": self.total,
            "processed": self.processed,
            "completed": self._completed_prefix(),
            "failed": sum(1 for item in self.items if item.status == "failed"),
            "cancelled": sum(1 for item in self.items if item.status == "cancelled"),
            "current_index": self.current_index,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "error": self.error,
            "metrics": dict(self.metrics),
            "input": self.input_meta,
            "options": {
                "top_n": self.options.top_n,
                "max_pages": self.options.max_pages,
                "qps_delay": self.options.qps_delay,
                "workers": self.options.workers,
                "max_variants": self.options.max_variants,
                "relevance_threshold": self.options.relevance_threshold,
            },
            "items": [
                {"index": item.index, "query": item.query, "status": item.status, "kind": item.kind}
                for item in self.items
            ],
        }

    def results_payload(self, after: int, limit: int) -> dict:
        """返回从 after（不含）开始连续已完成的条目，保证前端按序拼接。"""
        rows: list[dict] = []
        next_after = after
        for item in self.items:
            if item.index < after:
                continue
            if item.status == "pending":
                break
            if len(rows) >= limit:
                break
            rows.append(item.to_dict())
            next_after = item.index + 1
        return {
            "job_id": self.id,
            "status": self.status,
            "mode": self.mode,
            "next_after": next_after,
            "has_more": next_after < self.total,
            "items": rows,
        }

    def export_rows(self) -> tuple[str, list, list, list]:
        if self.mode in ("secondary", "secondary_sample"):
            return "secondary", secondary_rows(self.items), [], []
        if self.mode == "all_shops":
            detail, summary, failed = all_shops_rows(self.items)
            return "all_shops", detail, summary, failed
        results, failed = flagship_rows(self.items)
        return "flagship", results, failed, []


class JobStore:
    def __init__(
        self,
        config: AppConfig,
        client_factory=None,
        *,
        max_jobs: int = MAX_JOBS,
    ) -> None:
        self._config = config
        self._client_factory = client_factory
        self._max_jobs = max_jobs
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._lock = threading.RLock()
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._closed = False
        self._worker = threading.Thread(
            target=self._worker_loop, name="price-job-worker", daemon=True
        )
        self._worker.start()

    def create_job(
        self,
        parsed: ParsedInput,
        options: BatchOptions,
        input_meta: dict | None = None,
        *,
        config_override: AppConfig | None = None,
    ) -> Job:
        if options.mode not in MODE_LABELS:
            raise JobError(f"未知的查询口径: {options.mode}")
        if parsed.brands:
            base = (
                options.brand_keywords
                if options.brand_keywords is not None
                else self._config.brand_keywords
            )
            options = replace(
                options, brand_keywords=merge_brand_keywords(base, parsed.brands)
            )
        job = Job(
            id=uuid.uuid4().hex[:12],
            mode=options.mode,
            options=options,
            queries=list(parsed.queries),
            skus=list(getattr(parsed, "skus", []) or []),
            input_meta=input_meta
            or {
                "source_name": parsed.source_name,
                "raw_count": parsed.raw_count,
                "duplicate_count": parsed.duplicate_count,
                "skipped_count": parsed.skipped_count,
                "warnings": list(parsed.warnings),
                "brands": list(parsed.brands),
            },
            api_source="custom" if config_override is not None else "default",
            config_override=config_override,
            created_at=_now(),
            total=len(parsed.queries),
            items=[
                ItemResult(index=index, query=query)
                for index, query in enumerate(parsed.queries)
            ],
        )
        with self._lock:
            if self._closed:
                raise JobError("服务正在关闭，请稍后重试")
            self._prune_locked()
            self._jobs[job.id] = job
            self._order.append(job.id)
        self._queue.put(job.id)
        return job

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFound("任务不存在，可能已过期或服务重启")
            return job

    @property
    def config(self) -> AppConfig:
        return self._config

    def snapshot(self, job_id: str) -> dict:
        with self._lock:
            return self.get(job_id).status_payload()

    def results(self, job_id: str, after: int = 0, limit: int = 200) -> dict:
        after = max(0, after)
        limit = min(max(1, limit), 500)
        with self._lock:
            return self.get(job_id).results_payload(after, limit)

    def cancel(self, job_id: str) -> dict:
        with self._lock:
            job = self.get(job_id)
            if job.status in ("done", "cancelled", "failed"):
                return {"job_id": job.id, "status": job.status}
            job.cancel_event.set()
            if job.status == "queued":
                job.status = "cancelled"
                job.ended_at = _now()
                for item in job.items:
                    if item.status == "pending":
                        item.status = "cancelled"
            return {"job_id": job.id, "status": job.status, "cancel_requested": True}

    def export(self, job_id: str) -> tuple[str, bytes]:
        """生成价格清单 xlsx，返回 (文件名, 字节)。只含结果/明细/汇总/失败。"""
        with self._lock:
            job = self.get(job_id)
            if job.status not in ("done", "cancelled"):
                raise JobError("任务尚未结束，暂时无法导出")
            kind, first, second, third = job.export_rows()

        temp_dir = Path(tempfile.mkdtemp(prefix="price-export-"))
        try:
            path = temp_dir / "price.xlsx"
            if kind == "secondary":
                export_secondary_excel(job.items, path)
            elif kind == "all_shops":
                export_excel(first, second, third, path)
            else:
                export_report(first, second, path)
            data = path.read_bytes()
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
        filename = f"价格清单_{job.id}.xlsx"
        return filename, data

    def close(self, wait: bool = True) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._queue.put(None)
        if wait:
            self._worker.join(timeout=5)

    def _prune_locked(self) -> None:
        if len(self._order) < self._max_jobs:
            return
        for job_id in list(self._order):
            job = self._jobs.get(job_id)
            if job is None:
                self._order.remove(job_id)
                continue
            if job.status in ("done", "cancelled", "failed"):
                self._jobs.pop(job_id, None)
                self._order.remove(job_id)
                if len(self._order) < self._max_jobs:
                    return

    def _worker_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            if job_id is None:
                return
            try:
                self._run_job(job_id)
            except Exception as exc:  # worker 永不退出
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        job.status = "failed"
                        job.error = f"{type(exc).__name__}: {exc}"
                        job.ended_at = _now()
            finally:
                self._queue.task_done()

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            if job.cancel_event.is_set() or job.status == "cancelled":
                job.status = "cancelled"
                job.ended_at = job.ended_at or _now()
                return
            job.status = "running"
            job.started_at = _now()
            config = job.config_override or self._config
            options = job.options
            queries = job.queries
            skus = job.skus
            cancel_event = job.cancel_event

        started = datetime.now()

        def _on_progress(item: ItemResult, processed: int, total: int) -> None:
            with self._lock:
                job.processed = processed
                job.current_index = item.index
                job.metrics = {
                    "elapsed_seconds": round((datetime.now() - started).total_seconds(), 1),
                    "last_query": item.query,
                }

        try:
            if options.mode in ("secondary", "secondary_sample"):
                items = run_secondary_batch(
                    queries=queries,
                    skus=skus,
                    config=config,
                    options=options,
                    client_factory=self._client_factory,
                    progress=_on_progress,
                    cancel_event=cancel_event,
                )
            else:
                items = run_batch(
                    queries=queries,
                    config=config,
                    options=options,
                    client_factory=self._client_factory,
                    progress=_on_progress,
                    cancel_event=cancel_event,
                )
        except Exception as exc:
            with self._lock:
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
                job.ended_at = _now()
            return

        with self._lock:
            job.items = items
            job.processed = sum(1 for item in items if item.status != "pending")
            job.current_index = None
            job.ended_at = _now()
            if cancel_event.is_set() or any(
                item.status == "cancelled" for item in items
            ):
                job.status = "cancelled"
            else:
                job.status = "done"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")