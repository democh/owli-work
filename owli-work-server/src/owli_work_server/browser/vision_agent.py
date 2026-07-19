"""多模态浏览器交互 Agent：使用 vision 模型驱动完整的浏览器操作循环。

当 BROWSER_MULTIMODAL=true 时，此模块接管所有浏览器交互决策：
1. 截图当前页面
2. 发送给多模态 LLM 分析
3. LLM 返回下一步操作（click/fill/navigate/press/scroll/done）
4. 执行操作
5. 循环直到任务完成或达到最大步数

主 Agent 只需调用 browser_task(instruction)，无需逐步决策浏览器操作。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any

from ..core.llm import LLMClient
from ..config import get_model_config
from ..prompts import (
    build_vision_system_prompt,
    build_vision_user_first,
    build_vision_user_next,
)
from ..prompts.messages import NAVIGATION_HINT, repeat_warning_hint
from .automation import BrowserAutomation

logger = logging.getLogger(__name__)

# 可用的浏览器操作（已从 prompts/md/vision/agent.md 抽取，此处保留供向后兼容）
_ACTIONS = ""

# Set-of-Marks 模式系统提示补充（仅 BROWSER_SOM_ENABLED 时追加）
SOM_PROMPT_ADDENDUM = (
    "\n\n## Set-of-Marks 编号模式\n"
    "当前截图已在每个可交互元素上叠加彩色数字角标（mark）。\n"
    "定位元素时**优先引用编号**，而不要凭空估算坐标：\n"
    '  点击: {"action":"click","mark":5}\n'
    '  填写: {"action":"fill","mark":3,"text":"内容"}\n'
    "编号与元素的对应清单见用户消息。仅当目标无编号时，才回退使用坐标(x,y)或 selector。\n"
)


# 系统提示词：从 prompts/md/vision/agent.md 动态加载
def _get_system_prompt() -> str:
    """每次调用重新加载，支持热更新。"""
    return build_vision_system_prompt()


class BrowserVisionAgent:
    """多模态浏览器交互 Agent。

    使用 vision 模型（如 GPT-4o、Kimi）分析页面截图，
    驱动完整的浏览器操作循环，无需主 Agent 逐步决策。
    """

    def __init__(self) -> None:
        self._llm: LLMClient | None = None
        # 运行时读取环境变量，Settings 修改后下次打开浏览器即生效
        self._multimodal = os.getenv("BROWSER_MULTIMODAL", "false").lower() in ("1", "true", "yes")
        self._max_steps = int(os.getenv("BROWSER_TASK_MAX_STEPS", "20"))
        # 单步 LLM 调用超时（秒）
        self._step_llm_timeout = float(os.getenv("BROWSER_VISION_LLM_TIMEOUT", "60"))
        # 每步浏览器操作预算（秒），与 LLM 超时共同构成单步总预算
        self._step_action_budget = float(os.getenv("BROWSER_VISION_STEP_ACTION_BUDGET", "20"))
        # AX 树文本最大字符数（防止复杂页面导致上下文溢出）
        self._max_page_text_chars = int(os.getenv("BROWSER_VISION_MAX_PAGE_TEXT", "16000"))
        # 保留最近 N 步对话历史（文本摘要，不含截图），缓解多步任务失忆
        self._history_window = int(os.getenv("BROWSER_VISION_HISTORY_WINDOW", "3"))
        # 阶段三: Set-of-Marks 开关（编号驱动视觉定位）
        self._som_enabled = os.getenv("BROWSER_SOM_ENABLED", "false").lower() in ("1", "true", "yes")
        # 编号 → 元素映射（每步 SoM 截图后更新）
        self._mark_map: dict[int, dict[str, Any]] = {}
        self._vision_retry_used = False
        if self._multimodal:
            cfg = get_model_config("browser")
            self._llm = LLMClient(
                api_key=cfg.api_key,
                base_url=cfg.base_url,
                model=cfg.model,
                temperature=cfg.temperature,
                max_tokens=cfg.max_tokens or 1024,
                timeout=self._step_llm_timeout,
            )

    @property
    def available(self) -> bool:
        """多模态 Agent 是否可用。"""
        return self._llm is not None

    def run_task(
        self,
        instruction: str,
        automation: BrowserAutomation,
        on_event: Any = None,
    ) -> dict[str, Any]:
        """执行浏览器任务（同步入口，提交到浏览器后台事件循环）。

        Args:
            instruction: 自然语言任务描述
            automation: BrowserAutomation 实例
            on_event: 事件回调

        Returns:
            包含 success, steps, summary 的结果字典
        """
        import asyncio
        import concurrent.futures
        from .tools import _ensure_bg_loop

        # B3: 超时对齐。内部 deadline = max_steps × 单步总预算；
        # 外层 future 超时预留 buffer，确保协程内的 deadline 看门狗先触发并优雅退出。
        step_budget = self._step_llm_timeout + self._step_action_budget
        internal_budget = self._max_steps * step_budget
        outer_timeout = internal_budget + 30

        loop = _ensure_bg_loop()
        future = asyncio.run_coroutine_threadsafe(
            self._run_task_async(instruction, automation, on_event, deadline=time.monotonic() + internal_budget),
            loop,
        )
        try:
            return future.result(timeout=outer_timeout)
        except concurrent.futures.TimeoutError:
            # 内部看门狗未能及时退出（如单步阻塞），强制取消协程，避免后台浏览器继续操作
            future.cancel()
            logger.warning(f"[vision_agent] 任务超时（{outer_timeout:.0f}s），已取消后台任务")
            return {
                "success": False,
                "detail": f"任务执行超时（{outer_timeout:.0f}s），已中断",
                "steps": [],
            }

    async def _run_task_async(
        self,
        instruction: str,
        automation: BrowserAutomation,
        on_event: Any = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        """异步执行浏览器任务循环。

        每步独立处理：只保留 system prompt + 上一步 assistant 回复 + 当前截图，
        不累积历史截图和对话，避免上下文超长。
        """
        if not self._llm:
            return {"success": False, "detail": "多模态浏览器 Agent 未启用"}

        steps: list[dict[str, Any]] = []
        # 固定保留 system prompt，每步重建 user + 保留上一条 assistant
        sys_content = _get_system_prompt()
        if self._som_enabled:
            sys_content += SOM_PROMPT_ADDENDUM
        system_msg = {"role": "system", "content": sys_content}
        # 历史对话窗口：交替存 user(精简文本)/assistant，不含截图，缓解多步失忆
        history: list[dict[str, Any]] = []
        # 重复动作检测：记录最近的操作签名
        recent_action_sigs: list[str] = []
        last_url: str = ""  # 跟踪 URL 变化，用于重置重复检测

        for step in range(self._max_steps):
            # B3: deadline 看门狗——总耗时超预算时提前优雅退出
            if deadline is not None and time.monotonic() > deadline:
                logger.warning(f"[vision_agent] 达到总耗时预算，在第 {step + 1} 步提前结束")
                return {
                    "success": False,
                    "detail": "达到总耗时预算，任务未完成",
                    "steps": steps,
                    "total_steps": step,
                }
            if on_event:
                on_event({"type": "browser_agent_step", "step": step + 1, "instruction": instruction})

            # 1. 截图当前页面 + 获取页面上下文
            try:
                url = await automation.session.get_url()
                title = await automation.session.get_title()
                viewport_w, viewport_h = await automation.session.get_viewport_size()
                if self._som_enabled:
                    # Set-of-Marks：带编号标注截图 + 编号→元素清单（替代大段 AX 树）
                    som = await automation.session.screenshot_with_marks()
                    screenshot_b64 = som["screenshot"]
                    som_marks = som.get("marks", [])
                    self._mark_map = {m["mark"]: m for m in som_marks}
                    mark_lines: list[str] = []
                    for m in som_marks:
                        label = (m.get("name") or m.get("text") or m.get("role") or "")
                        if len(label) > 40:
                            label = label[:40] + "..."
                        mark_lines.append(f"[{m['mark']}] {m.get('role', '')} \"{label}\"")
                    aria = "## 页面元素编号（截图中数字角标）:\n" + (
                        "\n".join(mark_lines) if mark_lines else "(无可交互元素)"
                    )
                    # 广播 marks 事件（前端标注可视化，可选）
                    if on_event:
                        on_event({"type": "browser_marks", "marks": som_marks})
                else:
                    screenshot_b64 = await automation.session.screenshot_for_vision()
                    # 使用 automation.get_optimized_aria() 统一 delta + 视口过滤 + depth
                    # B2: 视觉循环禁用 delta，始终获取全量含 ref/box 快照，
                    # 避免只拿到“页面变化部分”而丢失未变化元素的定位信息。
                    aria = await automation.get_optimized_aria(use_delta=False)

                # 检测页面跳转：URL 变化时重置重复检测
                if last_url and url != last_url:
                    recent_action_sigs.clear()
                last_url = url
            except Exception as e:
                logger.warning(f"截图失败: {e}")
                return {
                    "success": False,
                    "detail": f"截图失败: {e}",
                    "steps": steps,
                }

            # 2. 构建多模态消息（截图 + AX 树含 ref + box）
            # AX 树截断：优先保留带 [ref=] 的可交互行，避免目标元素 ref 丢失后退化为坐标盲点击
            page_text = self._truncate_page_text(aria, self._max_page_text_chars)
            user_content: list[dict[str, Any]] = []
            if step == 0:
                user_content.append({
                    "type": "text",
                    "text": build_vision_user_first(
                        instruction=instruction,
                        url=url,
                        title=title,
                        viewport_w=viewport_w,
                        viewport_h=viewport_h,
                        page_text=page_text,
                    ),
                })
            else:
                last_action = steps[-1] if steps else {}
                last_result = last_action.get('result', '')

                # 检测页面跳转：提示检查任务是否已完成
                navigation_hint = ""
                if '页面跳转' in last_result or '页面结构已变化' in last_result:
                    navigation_hint = NAVIGATION_HINT

                # 检测重复动作
                repeat_hint = ""
                if len(recent_action_sigs) >= 2:
                    last_sig = recent_action_sigs[-1]
                    dup_count = sum(1 for s in recent_action_sigs[-3:] if s == last_sig)
                    if dup_count >= 2:
                        repeat_hint = repeat_warning_hint(dup_count)

                user_content.append({
                    "type": "text",
                    "text": build_vision_user_next(
                        last_action=last_action.get('action', 'unknown'),
                        last_result=last_action.get('result', 'unknown'),
                        url=url,
                        title=title,
                        viewport_w=viewport_w,
                        viewport_h=viewport_h,
                        page_text=page_text,
                        navigation_hint=navigation_hint,
                        repeat_hint=repeat_hint,
                    ),
                })
            user_content.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/png;base64,{screenshot_b64}",
                    # detail=high：保留 1280x720 细节，提升坐标估算精度（auto 会降采样导致坐标偏移）
                    "detail": "high",
                },
            })

            # 每步重建对话：system + 最近 N 步历史（文本摘要，无截图）+ 当前 user（含截图）
            conversation: list[dict[str, Any]] = [system_msg]
            if history:
                conversation.extend(history[-self._history_window * 2:])
            conversation.append({"role": "user", "content": user_content})

            # 3. 调用多模态 LLM（含上下文超长错误恢复）
            try:
                resp = self._llm.chat(conversation)
                choice = resp.get("choices", [{}])[0]
                llm_content = choice.get("message", {}).get("content", "") or ""
            except Exception as e:
                err_str = str(e).lower()
                is_context_overflow = any(kw in err_str for kw in (
                    "context", "token", "too long", "maximum", "length", "reduce"
                ))
                if is_context_overflow and not getattr(self, '_vision_retry_used', False):
                    # 上下文超长：丢弃上一步 assistant，只保留 system + 当前 user 重试
                    self._vision_retry_used = True
                    logger.warning(f"[vision_agent] 上下文超长，丢弃历史后重试: {e}")
                    history.clear()  # 丢弃历史
                    conversation = [system_msg, {"role": "user", "content": user_content}]
                    try:
                        resp = self._llm.chat(conversation)
                        choice = resp.get("choices", [{}])[0]
                        llm_content = choice.get("message", {}).get("content", "") or ""
                    except Exception as e2:
                        logger.warning(f"[vision_agent] 丢弃历史后仍失败: {e2}")
                        return {
                            "success": False,
                            "detail": f"LLM 上下文超长，丢弃历史后仍失败: {e2}",
                            "steps": steps,
                        }
                else:
                    logger.warning(f"多模态 LLM 调用失败: {e}")
                    return {
                        "success": False,
                        "detail": f"LLM 调用失败: {e}",
                        "steps": steps,
                    }
            # 重置重试标记（每步允许一次重试）
            self._vision_retry_used = False

            # 4. 解析 LLM 返回的操作
            action = self._parse_action(llm_content)
            if not action:
                logger.warning(f"无法解析操作: {llm_content[:200]}")
                steps.append({"step": step + 1, "action": "parse_error", "raw": llm_content[:200]})
                # 归档到历史，让 LLM 下一步看到自己上次的格式错误并修正
                history.append({"role": "user", "content": f"第 {step + 1} 步（截图省略）"})
                history.append({"role": "assistant", "content": llm_content})
                continue

            action_type = action.get("action", "")
            logger.info(f"[browser_agent] Step {step + 1}: {action_type} - {action.get('description', '')}")

            if on_event:
                on_event({
                    "type": "browser_agent_action",
                    "step": step + 1,
                    "action": action_type,
                    "description": action.get("description", ""),
                })

            # 5. 执行操作
            if action_type == "done":
                steps.append({"step": step + 1, "action": "done", "summary": action.get("summary", "")})
                return {
                    "success": True,
                    "detail": action.get("summary", "任务完成"),
                    "steps": steps,
                    "total_steps": step + 1,
                }

            if action_type == "fail":
                steps.append({"step": step + 1, "action": "fail", "reason": action.get("reason", "")})
                return {
                    "success": False,
                    "detail": action.get("reason", "任务失败"),
                    "steps": steps,
                    "total_steps": step + 1,
                }

            # 执行浏览器操作
            result = await self._execute_action(automation, action)
            steps.append({
                "step": step + 1,
                "action": action_type,
                "description": action.get("description", ""),
                "result": result.get("detail", ""),
                "success": result.get("success", False),
            })

            # 归档本轮到历史（user 用精简文本，剔除截图与大段结构，避免上下文膨胀）
            history.append({
                "role": "user",
                "content": f"第 {step + 1} 步（截图与结构已省略）操作前页面: {url} - {title}",
            })
            history.append({"role": "assistant", "content": llm_content})
            if len(history) > self._history_window * 2:
                history = history[-self._history_window * 2:]

            # 记录动作签名（用于重复检测）
            if action_type in ("click", "fill"):
                mark = action.get("mark")
                ref = action.get("ref")
                x, y = action.get("x"), action.get("y")
                if mark is not None:
                    sig = f"{action_type}@mark={mark}"
                elif ref:
                    sig = f"{action_type}@ref={ref}"
                else:
                    sig = f"{action_type}@{x},{y}"
            else:
                sig = f"{action_type}"
            recent_action_sigs.append(sig)
            # 只保留最近 5 个
            if len(recent_action_sigs) > 5:
                recent_action_sigs = recent_action_sigs[-5:]

            # 广播操作结果事件
            if on_event:
                on_event({
                    "type": "browser_action_result",
                    "action": action_type,
                    **result,
                })

        # 达到最大步数
        return {
            "success": False,
            "detail": f"达到最大步数 ({self._max_steps})，任务未完成",
            "steps": steps,
            "total_steps": self._max_steps,
        }

    def _truncate_page_text(self, text: str, max_chars: int) -> str:
        """AX 树文本截断：优先保留带 [ref=] 的可交互行。

        复杂页面 AX 树很长，粗暴 text[:max] 会切掉目标元素的 [ref=eN]，
        导致模型无法用 ref 精确定位而退化为坐标盲点击。此处按 ref 行优先、
        其余行其次的策略填充预算，并保持原始行序，最大程度保住可操作元素。
        """
        if len(text) <= max_chars:
            return text
        lines = text.split("\n")
        kept: dict[int, str] = {}
        budget = max_chars
        # 第一遍：优先保留含 [ref= 的可交互行
        for idx, line in enumerate(lines):
            if "[ref=" in line:
                cost = len(line) + 1
                if budget - cost < 0:
                    continue
                kept[idx] = line
                budget -= cost
        # 第二遍：剩余预算按原顺序填充非 ref 行（提供上下文结构）
        for idx, line in enumerate(lines):
            if idx in kept:
                continue
            cost = len(line) + 1
            if budget - cost < 0:
                continue
            kept[idx] = line
            budget -= cost
        out_lines = [kept[i] for i in sorted(kept.keys())]
        result = "\n".join(out_lines)
        dropped = len(lines) - len(out_lines)
        if dropped > 0:
            result += f"\n... (已按 ref 优先保留，省略 {dropped} 行非关键结构，请结合截图分析)"
        return result

    def _parse_action(self, content: str) -> dict[str, Any] | None:
        """从 LLM 输出中解析操作 JSON（支持嵌套对象）。"""
        content = content.strip()

        # 1. 直接解析整个内容
        try:
            obj = json.loads(content)
            if isinstance(obj, dict) and "action" in obj:
                return obj
        except json.JSONDecodeError:
            pass

        # 2. 提取 ```json ``` 代码块（优先，因为更明确）
        code_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', content, re.DOTALL)
        if code_match:
            try:
                obj = json.loads(code_match.group(1))
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass

        # 3. 贪婪匹配最外层 {} （支持嵌套）
        brace_start = content.find('{')
        if brace_start != -1:
            depth = 0
            for i in range(brace_start, len(content)):
                if content[i] == '{':
                    depth += 1
                elif content[i] == '}':
                    depth -= 1
                    if depth == 0:
                        try:
                            obj = json.loads(content[brace_start:i + 1])
                            if isinstance(obj, dict):
                                return obj
                        except json.JSONDecodeError:
                            pass
                        break

        return None

    async def _execute_action(
        self,
        automation: BrowserAutomation,
        action: dict[str, Any],
    ) -> dict[str, Any]:
        """执行单个浏览器操作。支持编号(mark)、坐标和选择器三种模式。"""
        action_type = action.get("action", "")

        # 阶段三: SoM 编号解析。mark 命中时，center 为 extract_elements 的 CSS 逻辑像素，
        # 与 overlay/截图坐标系一致，无需 dpr 归一。
        mark_entry: dict[str, Any] | None = None
        _mark = action.get("mark")
        if _mark is not None and self._mark_map:
            try:
                mark_entry = self._mark_map.get(int(_mark))
            except (ValueError, TypeError):
                mark_entry = None

        # B1: 坐标归一。launch 上下文 device_scale_factor=1 时 dpr==1 不变；
        # CDP 外部 Chrome 在 Retina 下 dpr>1，截图为物理像素，
        # 需将视觉模型估算的坐标除以 dpr 回到 CSS 逻辑像素。
        async def _norm_xy(x: Any, y: Any) -> tuple[int, int]:
            dpr = await automation.session.get_device_pixel_ratio()
            if dpr and dpr != 1:
                return int(round(float(x) / dpr)), int(round(float(y) / dpr))
            return int(x), int(y)

        if action_type == "click":
            params: dict[str, Any] = {}
            if mark_entry:
                center = mark_entry.get("center") or {}
                # 定位优先级：ref > selector > 坐标
                if mark_entry.get("ref"):
                    params["ref"] = mark_entry["ref"]
                elif mark_entry.get("selector"):
                    params["selector"] = mark_entry["selector"]
                elif center.get("x") is not None and center.get("y") is not None:
                    params["x"], params["y"] = int(center["x"]), int(center["y"])
                return await automation.execute_action("click", params)
            ref = action.get("ref")
            selector = action.get("selector")
            x, y = action.get("x"), action.get("y")
            # 定位优先级：ref > selector > 坐标
            if ref:
                params["ref"] = ref
            elif selector:
                params["selector"] = selector
            elif x is not None and y is not None:
                nx, ny = await _norm_xy(x, y)
                params["x"] = nx
                params["y"] = ny
            else:
                params["selector"] = ""
            return await automation.execute_action("click", params)

        elif action_type == "fill":
            params = {"text": action.get("text", "")}
            if mark_entry:
                center = mark_entry.get("center") or {}
                # 定位优先级：ref > selector > 坐标
                if mark_entry.get("ref"):
                    params["ref"] = mark_entry["ref"]
                elif mark_entry.get("selector"):
                    params["selector"] = mark_entry["selector"]
                elif center.get("x") is not None and center.get("y") is not None:
                    params["x"], params["y"] = int(center["x"]), int(center["y"])
                return await automation.execute_action("fill", params)
            ref = action.get("ref")
            selector = action.get("selector")
            x, y = action.get("x"), action.get("y")
            # 定位优先级：ref > selector > 坐标
            if ref:
                params["ref"] = ref
            elif selector:
                params["selector"] = selector
            elif x is not None and y is not None:
                nx, ny = await _norm_xy(x, y)
                params["x"] = nx
                params["y"] = ny
            else:
                params["selector"] = ""
            return await automation.execute_action("fill", params)

        elif action_type == "navigate":
            url = action.get("url", "")
            return await automation.execute_action("navigate", {"url": url})

        elif action_type == "press":
            key = action.get("key", "Enter")
            return await automation.execute_action("press_key", {"key": key})

        elif action_type == "scroll":
            ref = action.get("ref")
            if ref:
                return await automation.session.scroll_to_ref(ref)
            direction = action.get("direction", "down")
            amount = action.get("amount", 300)
            return await automation.execute_action("scroll", {"direction": direction, "amount": amount})

        elif action_type == "wait":
            import asyncio
            seconds = min(action.get("seconds", 2), 10)  # 最多等 10s
            await asyncio.sleep(seconds)
            return {"success": True, "detail": f"waited {seconds}s"}

        else:
            return {"success": False, "detail": f"未知操作: {action_type}"}
