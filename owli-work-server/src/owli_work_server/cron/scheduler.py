"""后台调度器：轮询到期任务并执行。

架构要点：
- 守护线程每 30 秒轮询 CronStore.get_due_tasks()
- 每个到期任务在独立线程中执行，不阻塞调度器
- 支持 run_now() 立即执行指定任务（CLI 和 LLM 工具调用）
- 调度器在 Web/REPL 启动时自动启动，退出时自动停止
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any

from .store import get_cron_store
from .executor import TaskExecutor

logger = logging.getLogger(__name__)

# 默认轮询间隔（秒）
_DEFAULT_POLL_INTERVAL = 30

# 最大并发执行线程数
_MAX_CONCURRENT = 5


class CronScheduler:
    """后台调度器守护线程。"""

    def __init__(
        self,
        workspace: str,
        poll_interval: int = _DEFAULT_POLL_INTERVAL,
    ) -> None:
        self._workspace = workspace
        self._poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._semaphore = threading.Semaphore(_MAX_CONCURRENT)
        # 正在执行的任务 ID 集合（防止重复执行）
        self._running_ids: set[str] = set()
        self._running_lock = threading.Lock()

    def start(self) -> None:
        """启动后台调度线程（非阻塞）。"""
        if self._thread and self._thread.is_alive():
            logger.debug("调度器已在运行中")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="cron-scheduler"
        )
        self._thread.start()
        logger.info(
            f"CronScheduler 已启动 (poll_interval={self._poll_interval}s, "
            f"max_concurrent={_MAX_CONCURRENT})"
        )

    def stop(self) -> None:
        """停止调度线程。"""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=10)
            self._thread = None
        logger.info("CronScheduler 已停止")

    def is_running(self) -> bool:
        """调度器是否在运行。"""
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        """调度器主循环。"""
        logger.info("Cron 调度器主循环开始")
        while not self._stop_event.is_set():
            try:
                self._tick()
            except Exception:
                logger.warning("调度器轮询异常", exc_info=True)
            # 等待下一次轮询（可被 stop 唤醒）
            self._stop_event.wait(self._poll_interval)
        logger.info("Cron 调度器主循环结束")

    def _tick(self) -> None:
        """单次轮询：获取到期任务并执行。"""
        store = get_cron_store(self._workspace)
        due = store.get_due_tasks()
        if not due:
            return

        logger.info(f"[cron] 发现 {len(due)} 个到期任务")
        for task in due:
            self._try_execute(task)

    def _try_execute(self, task: dict) -> None:
        """尝试执行单个任务（带并发控制和防重复检查）。"""
        task_id = task["id"]

        # 防重复执行
        with self._running_lock:
            if task_id in self._running_ids:
                logger.debug(f"[cron] 任务 {task_id} 正在执行中，跳过")
                return
            self._running_ids.add(task_id)

        # 在独立线程中执行
        t = threading.Thread(
            target=self._execute_task,
            args=(task,),
            daemon=True,
            name=f"cron-exec-{task_id}",
        )
        t.start()

    def _execute_task(self, task: dict) -> None:
        """执行单个任务并记录结果。

        在独立线程中运行，不阻塞调度器主循环。
        """
        task_id = task["id"]
        task_name = task.get("name", "unknown")
        store = get_cron_store(self._workspace)

        # 获取信号量限制并发
        acquired = self._semaphore.acquire(timeout=0)
        if not acquired:
            logger.warning(f"[cron] 并发已满，跳过任务 {task_id}")
            with self._running_lock:
                self._running_ids.discard(task_id)
            return

        run_id = store.mark_running(task_id)
        logger.info(f"[cron] 开始执行: {task_name} ({task_id}, run={run_id})")

        try:
            result = TaskExecutor.execute(task, self._workspace)
            status = "success" if result["success"] else "failed"
            store.mark_finished(
                run_id, task_id, status,
                result.get("output", ""), result.get("error", ""),
            )
            logger.info(
                f"[cron] 执行完成: {task_name} ({task_id}) -> {status}"
            )
        except Exception as e:
            store.mark_finished(run_id, task_id, "failed", "", str(e))
            logger.warning(
                f"[cron] 执行异常: {task_name} ({task_id}): {e}",
                exc_info=True,
            )
        finally:
            self._semaphore.release()
            with self._running_lock:
                self._running_ids.discard(task_id)

    def run_now(self, task_id: str) -> dict[str, Any]:
        """立即执行指定任务（不等调度周期）。

        Args:
            task_id: 任务 ID

        Returns:
            {"success": bool, "output": str, "error": str}
        """
        store = get_cron_store(self._workspace)
        task = store.get_task(task_id)
        if not task:
            return {"success": False, "output": "", "error": f"任务不存在: {task_id}"}

        task_name = task.get("name", "unknown")
        run_id = store.mark_running(task_id)
        logger.info(f"[cron] 手动执行: {task_name} ({task_id}, run={run_id})")

        try:
            result = TaskExecutor.execute(task, self._workspace)
            status = "success" if result["success"] else "failed"
            store.mark_finished(
                run_id, task_id, status,
                result.get("output", ""), result.get("error", ""),
            )
            logger.info(
                f"[cron] 手动执行完成: {task_name} ({task_id}) -> {status}"
            )
            return result
        except Exception as e:
            store.mark_finished(run_id, task_id, "failed", "", str(e))
            logger.warning(
                f"[cron] 手动执行异常: {task_name} ({task_id}): {e}",
                exc_info=True,
            )
            return {"success": False, "output": "", "error": str(e)}


# ── 模块级单例 ──

_scheduler: CronScheduler | None = None


def get_scheduler(workspace: str | None = None) -> CronScheduler:
    """获取 CronScheduler 单例。

    首次调用必须提供 workspace 参数。
    """
    global _scheduler
    if _scheduler is None:
        if workspace is None:
            workspace = os.getenv("WORKSPACE_DIR") or os.getcwd()
        _scheduler = CronScheduler(workspace)
    return _scheduler


def reset_scheduler() -> None:
    """重置单例（主要用于测试）。"""
    global _scheduler
    _scheduler = None
