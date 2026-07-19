"""操作回放器：按录制时间线重放浏览器操作。"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable, Awaitable

from .recorder import Recording, RecordedAction
from .session import BrowserSession

logger = logging.getLogger(__name__)

# 回放步骤回调：(step_index, total, action_summary) -> None
OnStep = Callable[[int, int, dict[str, Any]], Awaitable[None] | None]


class OperationReplayer:
    """按录制时间线回放操作。

    支持：
    - 播放/暂停/恢复/停止
    - 播放速度调节
    - 步骤回调（通知前端进度）
    """

    def __init__(self, session: BrowserSession) -> None:
        self._session = session
        self._recording: Recording | None = None
        self._playing = False
        self._paused = False
        self._stopped = False
        self._speed = 1.0
        self._current_step = 0
        self._total_steps = 0
        self._on_step: OnStep | None = None
        self._pause_event = asyncio.Event()
        self._pause_event.set()  # 初始不暂停

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def current_step(self) -> int:
        return self._current_step

    @property
    def total_steps(self) -> int:
        return self._total_steps

    @property
    def speed(self) -> float:
        return self._speed

    def set_speed(self, speed: float) -> None:
        """设置播放速度（0.5x ~ 4x）。"""
        self._speed = max(0.25, min(4.0, speed))

    async def load(self, recording: Recording) -> None:
        """加载录制数据。"""
        self._recording = recording
        self._total_steps = recording.action_count
        self._current_step = 0

    async def play(self, speed: float = 1.0, on_step: OnStep | None = None) -> None:
        """开始回放。"""
        if not self._recording or self._playing:
            return

        self._speed = speed
        self._on_step = on_step
        self._playing = True
        self._paused = False
        self._stopped = False
        self._current_step = 0
        self._pause_event.set()

        logger.info(f"开始回放: {self._recording.id} ({self._total_steps} steps, speed={speed}x)")

        try:
            # 确保录制 actions 已加载（修复懒加载模式下 actions 为空的问题）
            self._recording.load_actions()
            actions = self._recording.actions
            prev_ts = actions[0].timestamp if actions else 0

            for i, action in enumerate(actions):
                if self._stopped:
                    break

                # 等待暂停恢复
                await self._pause_event.wait()
                if self._stopped:
                    break

                # 计算时间间隔（按速度缩放）
                delay = (action.timestamp - prev_ts) / self._speed if i > 0 else 0
                if delay > 0:
                    await asyncio.sleep(min(delay, 5.0))  # 最大等待 5 秒
                prev_ts = action.timestamp

                if self._stopped:
                    break

                # 执行操作
                self._current_step = i + 1
                await self._execute_action(action)

                # 通知回调
                if self._on_step:
                    summary = action.to_summary()
                    result = self._on_step(self._current_step, self._total_steps, summary)
                    if asyncio.iscoroutine(result):
                        await result

        except Exception as e:
            logger.error(f"回放异常: {e}")
        finally:
            self._playing = False
            self._paused = False
            logger.info(f"回放结束: step {self._current_step}/{self._total_steps}")

    async def pause(self) -> None:
        """暂停回放。"""
        if self._playing and not self._paused:
            self._paused = True
            self._pause_event.clear()
            logger.info("回放已暂停")

    async def resume(self) -> None:
        """恢复回放。"""
        if self._playing and self._paused:
            self._paused = False
            self._pause_event.set()
            logger.info("回放已恢复")

    async def stop(self) -> None:
        """停止回放。"""
        self._stopped = True
        self._pause_event.set()  # 确保不卡在 pause wait
        logger.info("回放已停止")

    async def _execute_action(self, action: RecordedAction) -> None:
        """执行单个录制的操作。"""
        try:
            if action.action == "navigate":
                await self._session.navigate(action.params.get("url", ""))
            elif action.action == "click":
                x, y = action.params.get("x"), action.params.get("y")
                if x is not None and y is not None:
                    await self._session.click_xy(int(x), int(y))
                else:
                    await self._session.click(action.params.get("selector", ""))
            elif action.action == "fill":
                x, y = action.params.get("x"), action.params.get("y")
                if x is not None and y is not None:
                    await self._session.fill_xy(int(x), int(y), action.params.get("text", ""))
                else:
                    await self._session.fill(
                        action.params.get("selector", ""),
                        action.params.get("text", ""),
                    )
            elif action.action == "press_key":
                await self._session.press_key(action.params.get("key", ""))
            elif action.action == "scroll":
                await self._session.scroll(
                    action.params.get("direction", "down"),
                    action.params.get("amount", 300),
                )
        except Exception as e:
            logger.warning(f"回放操作失败 [{action.action}]: {e}")
