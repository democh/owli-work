"""运行时配置：从环境变量加载 LLM 与 agent 参数。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv, set_key

# 延迟加载 .env：在 from_env() 中显式调用，避免模块导入时 CWD 不正确


# ── 浏览器模块统一配置 ──

def _bool_env(name: str, default: bool = False) -> bool:
    return os.getenv(name, "").lower() in ("1", "true", "yes") if os.getenv(name) else default


# 多模态模式（全局单一来源）
BROWSER_MULTIMODAL: bool = _bool_env("BROWSER_MULTIMODAL")

# 多模态任务最大步数
BROWSER_TASK_MAX_STEPS: int = int(os.getenv("BROWSER_TASK_MAX_STEPS", "20"))

# vision agent 对话历史保留的最大带截图步数（滑动窗口）
BROWSER_VISION_HISTORY_WINDOW: int = int(os.getenv("BROWSER_VISION_HISTORY_WINDOW", "5"))

# 录制文件存储目录（惰性求值，避免 PyInstaller 打包后 CWD 不正确）
BROWSER_RECORDINGS_DIR: str = os.getenv(
    "BROWSER_RECORDINGS_DIR",
    os.path.join(os.getcwd(), "recordings"),
)


def get_recordings_dir() -> str:
    """获取录制文件存储目录，确保路径可写。"""
    return BROWSER_RECORDINGS_DIR


@dataclass
class ModelConfig:
    """单个 LLM 模型的配置。"""
    api_key: str
    base_url: str
    model: str
    max_tokens: int | None = None
    temperature: float = 0.2

    @classmethod
    def from_env(cls, prefix: str = "") -> "ModelConfig":
        """从环境变量加载配置。

        Args:
            prefix: 环境变量前缀，如 "BROWSER_" 会读取 BROWSER_LLM_API_KEY 等
        """
        def _get(key: str, default: str = "") -> str:
            return os.getenv(f"{prefix}{key}", default) or os.getenv(key, default)

        def _opt_int(key: str) -> int | None:
            v = _get(key)
            return int(v) if v else None

        return cls(
            api_key=_get("LLM_API_KEY", ""),
            base_url=_get("LLM_BASE_URL", "https://api.deepseek.com/v1"),
            model=_get("LLM_MODEL", "deepseek-v4-flash"),
            max_tokens=_opt_int("MAX_TOKENS"),
            temperature=float(_get("TEMPERATURE", "0.2")),
        )


def get_model_config(purpose: str = "default") -> ModelConfig:
    """获取指定用途的模型配置。

    支持的多模型用途：
    - "default": 默认模型（用于普通对话）
    - "browser": 浏览器操作模型（可配置多模态模型）
    - "planning": 规划模型（可选配置更强的模型）

    如果特定用途的配置不存在，自动 fallback 到默认配置。

    Args:
        purpose: 用途名称

    Returns:
        ModelConfig 实例
    """
    prefix_map = {
        "default": "",
        "browser": "BROWSER_",
        "planning": "PLANNING_",
        "router": "ROUTER_",
    }
    prefix = prefix_map.get(purpose, "")
    return ModelConfig.from_env(prefix)


@dataclass
class Config:
    api_key: str
    base_url: str
    model: str
    max_iterations: int = 20
    temperature: float = 0.2
    top_p: float | None = None
    max_tokens: int | None = None
    stream: bool = True
    enable_thinking: bool = False
    # Agent 行为参数
    context_token_threshold: int = 850_000
    keep_recent: int = 20
    loop_window: int = 4
    guardrails_interval: int = 5
    # 单条工具结果入栈上限（字符数），超长保留头尾摘要，避免单次结果撑爆上下文
    tool_result_max_chars: int = 6000
    # 历史工具轮保鲜窗口：仅最近 N 轮保留完整工具结果，更早的成对折叠为摘要
    tool_fold_window: int = 3
    # 安全策略
    allow_shell: bool = True
    shell_blacklist: list[str] = field(default_factory=lambda: [
        "rm -rf /", "rm -rf ~", "mkfs", "dd if=", "shutdown", "reboot",
        ":(){ :|:& };:",  # fork bomb
    ])
    # Human-in-the-Loop 配置
    hitl_mode: str = "risky"  # "all" | "risky" | "none"
    hitl_tools: list[str] = field(default_factory=lambda: [
        "run_shell", "write_file", "edit_file",
    ])
    # 自进化配置
    enable_evolution: bool = True
    evolution_reflect_min_tools: int = 2  # 最少工具调用数才触发反思
    evolution_analysis_interval: int = 24  # 深度分析间隔(小时)
    # 浏览器自动化配置
    browser_headless: bool = True
    browser_multimodal: bool = False
    browser_task_max_steps: int = 20
    browser_vision_history_window: int = 5
    browser_action_delay_min: float = 0.3
    browser_action_delay_max: float = 1.2
    browser_screencast_fps: int = 5
    browser_screencast_quality: int = 80
    browser_viewport_width: int = 1280
    browser_viewport_height: int = 720
    # 浏览器高级配置
    browser_executable_path: str | None = None
    browser_user_data_dir: str | None = None
    browser_cdp_endpoint: str | None = None
    browser_snapshot_depth: int = 0
    browser_dialog_action: str = "accept"
    browser_som_enabled: bool = False
    browser_vision_llm_timeout: float = 60.0
    browser_vision_step_action_budget: float = 20.0
    browser_vision_max_page_text: int = 16000
    # LLM 超时配置
    llm_timeout: float = 120.0
    # 意图路由（LLM 语义识别层）配置
    intent_llm_enabled: bool = True  # 是否启用 LLM 意图兜底层
    intent_llm_timeout: float = 4.0  # LLM 意图分类超时（秒），超时降级为关键词
    intent_high_conf_threshold: int = 2  # 关键词高置信阈值（单组命中数 ≥ 此值即跳过 LLM）
    # Schema 裁剪配置
    schema_pruning_enabled: bool = True  # 是否启用自适应 Schema 裁剪
    schema_pruning_after_iteration: int = 2  # 几轮后开始裁剪未使用工具（前移以减少 token 消耗）
    # 推测性预执行配置
    speculative_enabled: bool = True  # 是否启用推测性预执行（streaming 模式下）
    # 分层上下文配置
    max_critical_messages: int = 8  # 保留的 CRITICAL 消息上限（超出后最早的降级为 HIGH）
    # 渠道配置（飞书/钉钉机器人，WebSocket 长连接模式）
    feishu_app_id: str | None = None
    feishu_app_secret: str | None = None
    dingtalk_app_key: str | None = None
    dingtalk_app_secret: str | None = None
    channel_session_ttl: int = 1800  # 渠道会话超时（秒）
    # 数据库配置
    sqlite_db_dir: str = "workspace/databases"
    db_allow_writes: bool = False
    # 服务配置
    host: str = "127.0.0.1"
    port: int = 8000
    shell_timeout: int = 60
    kroki_url: str = "https://kroki.io"
    # Bug-28: 配置更新后标记是否需要重连
    needs_reconnect: bool = False

    @classmethod
    def from_env(cls) -> "Config":
        # 显式加载 .env 文件：优先从项目根目录（基于 __file__ 推算）加载
        _project_root = Path(__file__).resolve().parent.parent.parent.parent
        _env_path = _project_root / ".env"
        load_dotenv(_env_path)
        # 同时尝试 CWD 下的 .env（开发模式）
        load_dotenv(override=False)

        def _opt_float(name: str) -> float | None:
            v = os.getenv(name)
            return float(v) if v else None

        def _opt_int(name: str) -> int | None:
            v = os.getenv(name)
            return int(v) if v else None

        def _bool(name: str, default: bool) -> bool:
            v = os.getenv(name)
            if v is None:
                return default
            return v.strip().lower() in {"1", "true", "yes", "on"}

        def _list(name: str, default: list[str]) -> list[str]:
            v = os.getenv(name)
            if v is None:
                return default
            return [x.strip() for x in v.split(",") if x.strip()]

        return cls(
            api_key=os.getenv("LLM_API_KEY", ""),
            base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"),
            model=os.getenv("LLM_MODEL", "deepseek-v4-flash"),
            max_iterations=int(os.getenv("MAX_ITERATIONS", "20")),
            temperature=float(os.getenv("TEMPERATURE", "0.2")),
            top_p=_opt_float("TOP_P"),
            max_tokens=_opt_int("MAX_TOKENS"),
            stream=_bool("STREAM", True),
            enable_thinking=_bool("ENABLE_THINKING", False),
            context_token_threshold=int(os.getenv("CONTEXT_TOKEN_THRESHOLD", "850000")),
            keep_recent=int(os.getenv("KEEP_RECENT", "20")),
            loop_window=int(os.getenv("LOOP_WINDOW", "4")),
            guardrails_interval=int(os.getenv("GUARDRAILS_INTERVAL", "5")),
            tool_result_max_chars=int(os.getenv("TOOL_RESULT_MAX_CHARS", "6000")),
            tool_fold_window=int(os.getenv("TOOL_FOLD_WINDOW", "3")),
            allow_shell=_bool("ALLOW_SHELL", True),
            shell_blacklist=_list("SHELL_BLACKLIST", [
                "rm -rf /", "rm -rf ~", "mkfs", "dd if=", "shutdown", "reboot",
                ":(){ :|:& };:",
            ]),
            hitl_mode=os.getenv("HITL_MODE", "risky"),
            hitl_tools=_list("HITL_TOOLS", ["run_shell", "write_file", "edit_file"]),
            enable_evolution=_bool("ENABLE_EVOLUTION", True),
            evolution_reflect_min_tools=int(os.getenv("EVOLUTION_REFLECT_MIN_TOOLS", "2")),
            evolution_analysis_interval=int(os.getenv("EVOLUTION_ANALYSIS_INTERVAL", "24")),
            # 浏览器自动化
            browser_headless=_bool("BROWSER_HEADLESS", True),
            browser_multimodal=_bool("BROWSER_MULTIMODAL", False),
            browser_task_max_steps=int(os.getenv("BROWSER_TASK_MAX_STEPS", "20")),
            browser_vision_history_window=int(os.getenv("BROWSER_VISION_HISTORY_WINDOW", "5")),
            browser_action_delay_min=float(os.getenv("BROWSER_ACTION_DELAY_MIN", "0.3")),
            browser_action_delay_max=float(os.getenv("BROWSER_ACTION_DELAY_MAX", "1.2")),
            browser_screencast_fps=int(os.getenv("BROWSER_SCREENCAST_FPS", "5")),
            browser_screencast_quality=int(os.getenv("BROWSER_SCREENCAST_QUALITY", "80")),
            browser_viewport_width=int(os.getenv("BROWSER_VIEWPORT_WIDTH", "1280")),
            browser_viewport_height=int(os.getenv("BROWSER_VIEWPORT_HEIGHT", "720")),
            # 浏览器高级配置
            browser_executable_path=os.getenv("BROWSER_EXECUTABLE_PATH") or None,
            browser_user_data_dir=os.getenv("BROWSER_USER_DATA_DIR") or None,
            browser_cdp_endpoint=os.getenv("BROWSER_CDP_ENDPOINT") or None,
            browser_snapshot_depth=int(os.getenv("BROWSER_SNAPSHOT_DEPTH", "0")),
            browser_dialog_action=os.getenv("BROWSER_DIALOG_ACTION", "accept"),
            browser_som_enabled=_bool("BROWSER_SOM_ENABLED", False),
            browser_vision_llm_timeout=float(os.getenv("BROWSER_VISION_LLM_TIMEOUT", "60")),
            browser_vision_step_action_budget=float(os.getenv("BROWSER_VISION_STEP_ACTION_BUDGET", "20")),
            browser_vision_max_page_text=int(os.getenv("BROWSER_VISION_MAX_PAGE_TEXT", "16000")),
            llm_timeout=float(os.getenv("LLM_TIMEOUT", "120")),
            # 意图路由（LLM 语义识别层）
            intent_llm_enabled=_bool("INTENT_LLM_ENABLED", True),
            intent_llm_timeout=float(os.getenv("INTENT_LLM_TIMEOUT", "4.0")),
            intent_high_conf_threshold=int(os.getenv("INTENT_HIGH_CONF_THRESHOLD", "2")),
            # Schema 裁剪
            schema_pruning_enabled=_bool("SCHEMA_PRUNING_ENABLED", True),
            schema_pruning_after_iteration=int(os.getenv("SCHEMA_PRUNING_AFTER_ITERATION", "2")),
            # 推测性预执行
            speculative_enabled=_bool("SPECULATIVE_ENABLED", True),
            # CRITICAL 消息上限
            max_critical_messages=int(os.getenv("MAX_CRITICAL_MESSAGES", "8")),
            # 渠道配置
            feishu_app_id=os.getenv("FEISHU_APP_ID") or None,
            feishu_app_secret=os.getenv("FEISHU_APP_SECRET") or None,
            dingtalk_app_key=os.getenv("DINGTALK_APP_KEY") or None,
            dingtalk_app_secret=os.getenv("DINGTALK_APP_SECRET") or None,
            channel_session_ttl=int(os.getenv("CHANNEL_SESSION_TTL", "1800")),
            # 数据库
            sqlite_db_dir=os.getenv("SQLITE_DB_DIR", "workspace/databases"),
            db_allow_writes=_bool("DB_ALLOW_WRITES", False),
            # 服务
            host=os.getenv("HOST", "127.0.0.1"),
            port=int(os.getenv("PORT", "8000")),
            shell_timeout=int(os.getenv("SHELL_TIMEOUT", "60")),
            kroki_url=os.getenv("KROKI_URL", "https://kroki.io"),
        )

    # ── 运行时更新（前端 Settings 面板调用）──

    def to_settings(self) -> dict:
        """导出可安全发送到前端的配置（API key 掩码显示）。"""

        def _mask(key: str) -> str:
            """掩码 API key，仅显示最后 4 位。"""
            if not key or len(key) <= 4:
                return ""
            return "•" * (len(key) - 4) + key[-4:]

        return {
            "llm": {
                "api_key_masked": _mask(os.getenv("LLM_API_KEY", "")),
                "base_url": self.base_url,
                "model": self.model,
                "max_iterations": self.max_iterations,
                "temperature": self.temperature,
                "top_p": self.top_p,
                "max_tokens": self.max_tokens,
                "stream": self.stream,
                "enable_thinking": self.enable_thinking,
            },
            "agent": {
                "context_token_threshold": self.context_token_threshold,
                "keep_recent": self.keep_recent,
                "loop_window": self.loop_window,
                "guardrails_interval": self.guardrails_interval,
                "tool_result_max_chars": self.tool_result_max_chars,
                "tool_fold_window": self.tool_fold_window,
                "llm_timeout": self.llm_timeout,
            },
            "intent": {
                "intent_llm_enabled": self.intent_llm_enabled,
                "intent_llm_timeout": self.intent_llm_timeout,
                "intent_high_conf_threshold": self.intent_high_conf_threshold,
            },
            "context": {
                "schema_pruning_enabled": self.schema_pruning_enabled,
                "schema_pruning_after_iteration": self.schema_pruning_after_iteration,
                "speculative_enabled": self.speculative_enabled,
                "max_critical_messages": self.max_critical_messages,
            },
            "security": {
                "allow_shell": self.allow_shell,
                "shell_blacklist": ",".join(self.shell_blacklist),
            },
            "hitl": {
                "hitl_mode": self.hitl_mode,
                "hitl_tools": ",".join(self.hitl_tools),
            },
            "evolution": {
                "enable_evolution": self.enable_evolution,
                "evolution_reflect_min_tools": self.evolution_reflect_min_tools,
                "evolution_analysis_interval": self.evolution_analysis_interval,
            },
            "browser": {
                "browser_headless": self.browser_headless,
                "browser_multimodal": self.browser_multimodal,
                "browser_task_max_steps": self.browser_task_max_steps,
                "browser_vision_history_window": self.browser_vision_history_window,
                "browser_action_delay_min": self.browser_action_delay_min,
                "browser_action_delay_max": self.browser_action_delay_max,
                "browser_screencast_fps": self.browser_screencast_fps,
                "browser_screencast_quality": self.browser_screencast_quality,
                "browser_viewport_width": self.browser_viewport_width,
                "browser_viewport_height": self.browser_viewport_height,
                "browser_executable_path": self.browser_executable_path or "",
                "browser_user_data_dir": self.browser_user_data_dir or "",
                "browser_cdp_endpoint": self.browser_cdp_endpoint or "",
                "browser_snapshot_depth": self.browser_snapshot_depth,
                "browser_dialog_action": self.browser_dialog_action,
                "browser_som_enabled": self.browser_som_enabled,
                "browser_vision_llm_timeout": self.browser_vision_llm_timeout,
                "browser_vision_step_action_budget": self.browser_vision_step_action_budget,
                "browser_vision_max_page_text": self.browser_vision_max_page_text,
            },
            "models": {
                "browser_llm_api_key_masked": _mask(os.getenv("BROWSER_LLM_API_KEY", "")),
                "browser_llm_base_url": os.getenv("BROWSER_LLM_BASE_URL", ""),
                "browser_llm_model": os.getenv("BROWSER_LLM_MODEL", ""),
                "browser_max_tokens": os.getenv("BROWSER_MAX_TOKENS", ""),
                "browser_temperature": os.getenv("BROWSER_TEMPERATURE", ""),
            },
            "channel": {
                "feishu_app_id": os.getenv("FEISHU_APP_ID", ""),
                "feishu_app_secret_masked": _mask(os.getenv("FEISHU_APP_SECRET", "")),
                "dingtalk_app_key": os.getenv("DINGTALK_APP_KEY", ""),
                "dingtalk_app_secret_masked": _mask(os.getenv("DINGTALK_APP_SECRET", "")),
                "channel_session_ttl": self.channel_session_ttl,
            },
            "database": {
                "sqlite_db_dir": self.sqlite_db_dir,
                "db_allow_writes": self.db_allow_writes,
            },
            "service": {
                "host": self.host,
                "port": self.port,
                "shell_timeout": self.shell_timeout,
                "kroki_url": self.kroki_url,
            },
        }

    # Bug-28: 这些配置变更需要重连 WebSocket 才能生效
    _RECONNECT_KEYS = {
        "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "MAX_TOKENS", "TEMPERATURE",
        "BROWSER_LLM_API_KEY", "BROWSER_LLM_BASE_URL", "BROWSER_LLM_MODEL",
        # 渠道配置变更需重启 WS 连接
        "FEISHU_APP_ID", "FEISHU_APP_SECRET",
        "DINGTALK_APP_KEY", "DINGTALK_APP_SECRET",
    }

    def update(self, changes: dict) -> list[str]:
        """应用配置变更并持久化到 .env 文件。返回已更新的字段列表。

        Bug-28: 如果更新了需要重连的配置项，设置 needs_reconnect 标记。
        """
        updated: list[str] = []
        self.needs_reconnect = False  # 重置标记
        env_path = Path(os.getenv("DOTENV_PATH", ".env"))

        def _set(key: str, value: str) -> None:
            os.environ[key] = value
            # 确保 .env 文件存在
            if not env_path.exists():
                env_path.touch()
            set_key(str(env_path), key, value)

        def _to_bool(v: object) -> bool:
            if isinstance(v, bool):
                return v
            return str(v).strip().lower() in {"1", "true", "yes", "on"}

        def _to_list(v: object) -> list[str]:
            if isinstance(v, list):
                return [str(x).strip() for x in v if str(x).strip()]
            return [x.strip() for x in str(v).split(",") if x.strip()]

        _MAP: dict[str, tuple[str, object]] = {
            "LLM_BASE_URL": ("base_url", str),
            "LLM_MODEL": ("model", str),
            "MAX_ITERATIONS": ("max_iterations", int),
            "TEMPERATURE": ("temperature", float),
            "TOP_P": ("top_p", lambda v: float(v) if v not in (None, "", "null") else None),
            "MAX_TOKENS": ("max_tokens", lambda v: int(v) if v not in (None, "", "null") else None),
            "STREAM": ("stream", _to_bool),
            "ENABLE_THINKING": ("enable_thinking", _to_bool),
            "CONTEXT_TOKEN_THRESHOLD": ("context_token_threshold", int),
            "KEEP_RECENT": ("keep_recent", int),
            "LOOP_WINDOW": ("loop_window", int),
            "GUARDRAILS_INTERVAL": ("guardrails_interval", int),
            "TOOL_RESULT_MAX_CHARS": ("tool_result_max_chars", int),
            "TOOL_FOLD_WINDOW": ("tool_fold_window", int),
            "LLM_TIMEOUT": ("llm_timeout", float),
            # 意图路由
            "INTENT_LLM_ENABLED": ("intent_llm_enabled", _to_bool),
            "INTENT_LLM_TIMEOUT": ("intent_llm_timeout", float),
            "INTENT_HIGH_CONF_THRESHOLD": ("intent_high_conf_threshold", int),
            # 上下文治理
            "SCHEMA_PRUNING_ENABLED": ("schema_pruning_enabled", _to_bool),
            "SCHEMA_PRUNING_AFTER_ITERATION": ("schema_pruning_after_iteration", int),
            "SPECULATIVE_ENABLED": ("speculative_enabled", _to_bool),
            "MAX_CRITICAL_MESSAGES": ("max_critical_messages", int),
            "ALLOW_SHELL": ("allow_shell", _to_bool),
            "SHELL_BLACKLIST": ("shell_blacklist", _to_list),
            "HITL_MODE": ("hitl_mode", str),
            "HITL_TOOLS": ("hitl_tools", _to_list),
            "ENABLE_EVOLUTION": ("enable_evolution", _to_bool),
            "EVOLUTION_REFLECT_MIN_TOOLS": ("evolution_reflect_min_tools", int),
            "EVOLUTION_ANALYSIS_INTERVAL": ("evolution_analysis_interval", int),
            # 浏览器自动化
            "BROWSER_HEADLESS": ("browser_headless", _to_bool),
            "BROWSER_MULTIMODAL": ("browser_multimodal", _to_bool),
            "BROWSER_TASK_MAX_STEPS": ("browser_task_max_steps", int),
            "BROWSER_VISION_HISTORY_WINDOW": ("browser_vision_history_window", int),
            "BROWSER_ACTION_DELAY_MIN": ("browser_action_delay_min", float),
            "BROWSER_ACTION_DELAY_MAX": ("browser_action_delay_max", float),
            "BROWSER_SCREENCAST_FPS": ("browser_screencast_fps", int),
            "BROWSER_SCREENCAST_QUALITY": ("browser_screencast_quality", int),
            "BROWSER_VIEWPORT_WIDTH": ("browser_viewport_width", int),
            "BROWSER_VIEWPORT_HEIGHT": ("browser_viewport_height", int),
            # 浏览器高级配置
            "BROWSER_EXECUTABLE_PATH": ("browser_executable_path", str),
            "BROWSER_USER_DATA_DIR": ("browser_user_data_dir", str),
            "BROWSER_CDP_ENDPOINT": ("browser_cdp_endpoint", str),
            "BROWSER_SNAPSHOT_DEPTH": ("browser_snapshot_depth", int),
            "BROWSER_DIALOG_ACTION": ("browser_dialog_action", str),
            "BROWSER_SOM_ENABLED": ("browser_som_enabled", _to_bool),
            "BROWSER_VISION_LLM_TIMEOUT": ("browser_vision_llm_timeout", float),
            "BROWSER_VISION_STEP_ACTION_BUDGET": ("browser_vision_step_action_budget", float),
            "BROWSER_VISION_MAX_PAGE_TEXT": ("browser_vision_max_page_text", int),
            # 渠道会话超时
            "CHANNEL_SESSION_TTL": ("channel_session_ttl", int),
            # 数据库
            "SQLITE_DB_DIR": ("sqlite_db_dir", str),
            "DB_ALLOW_WRITES": ("db_allow_writes", _to_bool),
            # 服务
            "HOST": ("host", str),
            "PORT": ("port", int),
            "SHELL_TIMEOUT": ("shell_timeout", int),
            "KROKI_URL": ("kroki_url", str),
        }

        # 多模型配置：只写 env 不更新 dataclass 属性
        _PASSTHROUGH = {
            "BROWSER_LLM_BASE_URL", "BROWSER_LLM_MODEL",
            "BROWSER_MAX_TOKENS", "BROWSER_TEMPERATURE",
            # 渠道配置：只写 env，重启后生效
            "FEISHU_APP_ID", "DINGTALK_APP_KEY",
        }

        # API key 单独处理：跳过掩码值（包含 •）和空值，仅在有真实新值时更新
        _API_KEYS = {
            "LLM_API_KEY", "BROWSER_LLM_API_KEY",
            "FEISHU_APP_SECRET", "DINGTALK_APP_SECRET",
        }

        for env_key, raw_val in changes.items():
            # API key 特殊处理
            if env_key in _API_KEYS:
                val_str = str(raw_val) if raw_val else ""
                if not val_str or "•" in val_str:
                    continue  # 跳过空值和掩码值
                _set(env_key, val_str)
                updated.append(env_key)
                continue

            # 多模型配置：直接写 env
            if env_key in _PASSTHROUGH:
                val_str = str(raw_val) if raw_val is not None else ""
                _set(env_key, val_str)
                updated.append(env_key)
                continue

            if env_key not in _MAP:
                continue
            attr, converter = _MAP[env_key]
            try:
                new_val = converter(raw_val)  # type: ignore[operator]
            except (ValueError, TypeError):
                continue
            setattr(self, attr, new_val)
            _set(env_key, str(raw_val) if raw_val is not None else "")
            updated.append(env_key)

        # Bug-28: 检查是否需要重连
        if any(key in self._RECONNECT_KEYS for key in updated):
            self.needs_reconnect = True

        return updated