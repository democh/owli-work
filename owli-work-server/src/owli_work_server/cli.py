"""命令行入口：支持交互式 REPL 与 Web 界面两种模式。

用法：
    owli-work                          # 启动交互式 REPL（默认）
    owli-work --web                    # 启动 Web 界面
    owli-work-server --workspace ../workspace  # 指定工作空间
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import threading
from pathlib import Path

from .agent import Agent
from .config import Config
from dotenv import load_dotenv as _reload_dotenv

# ANSI 颜色（Windows 10+ 终端原生支持）
_CYAN = "\033[36m"
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_DIM = "\033[2m"
_RESET = "\033[0m"

HELP_TEXT = f"""


{_CYAN}Owli Work 命令{_RESET}
  {_GREEN}/help{_RESET}              显示本帮助
  {_GREEN}/reset{_RESET}             清空对话上下文
  {_GREEN}/stop{_RESET}              停止当前任务（或按 Ctrl+C）
  {_GREEN}/multi{_RESET}             进入多行输入模式（空行结束）
  {_GREEN}/usage{_RESET}             查看累计 token 用量
  {_GREEN}/model{_RESET}             查看当前模型配置
  {_GREEN}/skills{_RESET}            列出所有技能
  {_GREEN}/skill on <name>{_RESET}   启用指定技能
  {_GREEN}/skill off <name>{_RESET}  禁用指定技能
  {_GREEN}/skill show <name>{_RESET} 查看技能详情
  {_GREEN}/exit{_RESET} / {_GREEN}/quit{_RESET}       退出
"""


def _print_banner(config: Config, agent: Agent) -> None:
    print(f"{_CYAN}{'=' * 50}{_RESET}")
    print(f"{_CYAN}  Owli Work{_RESET}")
    print(f"{'=' * 50}")
    print(f"  {_DIM}模型:{_RESET}     {config.model}")
    print(f"  {_DIM}工作目录:{_RESET} {agent.workspace}")
    print(f"  {_DIM}流式:{_RESET}     {'开' if config.stream else '关'}")
    print(f"  {_DIM}思考模式:{_RESET} {'开' if config.enable_thinking else '关'}")
    print(f"  {_DIM}工具数:{_RESET}   {len(agent.registry.list_schemas())}")
    print(f"  {_DIM}技能数:{_RESET}   {agent.skills.count()} (启用 {agent.skills.active_count()})")
    print(f"  {_DIM}记忆数:{_RESET}   {agent.memory.count()}")
    print(f"{_CYAN}{'=' * 50}{_RESET}")
    print(f"输入 {_GREEN}/help{_RESET} 查看命令，{_GREEN}/exit{_RESET} 退出。\n")


def _read_multi_line() -> str:
    """多行输入模式：连续输入，空行结束。"""
    print(f"{_YELLOW}多行模式（空行结束）:{_RESET}")
    lines: list[str] = []
    while True:
        try:
            line = input("... ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if line == "":
            break
        lines.append(line)
    return "\n".join(lines)


def _find_env_file() -> str | None:
    """自动查找 .env 配置文件。

    查找顺序：
    1. DOTENV_PATH 环境变量
    2. 当前工作目录/.env
    3. 可执行文件所在目录向上查找（PyInstaller 打包场景）
    """
    # 1. DOTENV_PATH 环境变量
    env_path = os.getenv("DOTENV_PATH")
    if env_path and Path(env_path).is_file():
        return env_path

    # 2. 当前工作目录
    cwd_env = Path.cwd() / ".env"
    if cwd_env.is_file():
        return str(cwd_env)

    # 3. 从可执行文件位置向上查找（PyInstaller 打包场景）
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).parent
        current = exe_dir
        for _ in range(15):
            candidate = current / ".env"
            if candidate.is_file():
                return str(candidate)
            parent = current.parent
            if parent == current:
                break
            current = parent

    return None


def _load_env_config(env_file: str | None) -> None:
    """加载 .env 配置到环境变量。

    Args:
        env_file: 显式指定的 .env 文件路径，为 None 时自动查找。
    """
    if env_file:
        p = Path(env_file)
        if p.is_file():
            _reload_dotenv(dotenv_path=str(p), override=True)
            print(f"  已加载配置文件: {p}")
            return
        else:
            print(f"  警告: 指定的配置文件不存在: {p}")

    # 自动查找
    found = _find_env_file()
    if found:
        _reload_dotenv(dotenv_path=found, override=True)
        print(f"  已加载配置文件: {found}")


def run_repl(config: Config) -> None:
    """启动交互式 REPL 模式。"""
    agent = Agent(config)

    # 启动 cron 调度器（守护线程）
    from .cron import get_scheduler
    scheduler = get_scheduler(agent.workspace)
    scheduler.start()

    _print_banner(config, agent)

    try:
        while True:
            try:
                user_input = input(f"{_GREEN}you>{_RESET} ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not user_input:
                continue

            # 内置命令
            if user_input.startswith("/"):
                cmd = user_input.lower()
                if cmd in ("/exit", "/quit"):
                    break
                elif cmd == "/reset":
                    agent.reset()
                    print(f"{_YELLOW}[上下文已清空]{_RESET}\n")
                elif cmd == "/help":
                    print(HELP_TEXT)
                elif cmd == "/multi":
                    text = _read_multi_line()
                    if text.strip():
                        _run_agent(agent, text)
                elif cmd == "/usage":
                    print(f"累计 total_tokens ≈ {agent._total_tokens}\n")
                elif cmd == "/model":
                    print(f"model={config.model}  base_url={config.base_url}\n")
                elif cmd == "/skills":
                    agent.skills.reload()
                    print(agent.skills.list_summary())
                    print()
                elif cmd.startswith("/skill "):
                    parts = user_input.split(None, 2)
                    if len(parts) < 3:
                        print(f"{_YELLOW}用法:{_RESET} /skill <on|off|show> <name>\n")
                    else:
                        action, skill_name = parts[1], parts[2]
                        if action == "on":
                            print(f"{agent.skills.enable(skill_name)}\n")
                        elif action == "off":
                            print(f"{agent.skills.disable(skill_name)}\n")
                        elif action == "show":
                            print(agent.skills.get_skill_detail(skill_name))
                            print()
                        else:
                            print(f"{_YELLOW}未知操作:{_RESET} {action}（支持 on/off/show）\n")
                else:
                    print(f"{_YELLOW}未知命令:{_RESET} {user_input}（输入 /help 查看）\n")
                continue

            _run_agent(agent, user_input)
    finally:
        scheduler.stop()
        agent.close()


def _run_agent(agent: Agent, user_input: str) -> None:
    """执行一次 agent 调用，支持 Ctrl+C 手动停止。

    Bug-57: 使用 asyncio.run() 替代线程调用，避免线程安全问题。
    Agent 内部使用 asyncio 事件循环，在独立线程中运行可能导致竞争条件。
    """
    error_holder: list[str] = []

    def _target() -> None:
        try:
            # Bug-57: 在独立事件循环中运行，避免跨线程竞争
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                agent.run(user_input)
            finally:
                loop.close()
        except Exception as e:
            error_holder.append(str(e))

    t = threading.Thread(target=_target, daemon=True)
    t.start()

    try:
        while t.is_alive():
            t.join(timeout=0.1)
    except KeyboardInterrupt:
        agent.stop()
        print(f"\n{_YELLOW}[请求停止，等待当前操作完成...]{_RESET}")
        t.join(timeout=30)
        print(f"{_YELLOW}[已停止]{_RESET}\n")
        return

    if error_holder:
        print(f"{_YELLOW}[error]{_RESET} {error_holder[0]}\n")
        return

    # 流式模式下回复已实时打印，此处仅在非流式时补印
    if not agent.config.stream:
        # 从 messages 中取最后一条 assistant 回复
        reply = ""
        for m in reversed(agent.messages):
            if m.get("role") == "assistant" and m.get("content"):
                reply = m["content"]
                break
        if reply:
            print(f"\n{_CYAN}agent>{_RESET} {reply}\n")
    else:
        print()


def run_web(config: Config, host: str, port: int) -> None:
    """启动 Web 界面模式。"""
    try:
        import uvicorn
    except ImportError:
        print(f"{_YELLOW}Error:{_RESET} 未安装 web 依赖，请运行: uv pip install fastapi uvicorn[standard]")
        sys.exit(1)

    from .web import create_app

    # 渠道管理器：初始化飞书/钉钉等 IM 渠道
    from .channel import ChannelManager
    ch_mgr = ChannelManager(config)
    channel_names = ch_mgr.init_channels()
    if channel_names:
        ch_mgr.start()

    app = create_app(config)

    # 渠道名称映射（中文显示）
    _ch_labels = {"feishu": "飞书", "dingtalk": "钉钉"}
    _ch_display = ", ".join(_ch_labels.get(n, n) for n in channel_names) if channel_names else "无"

    print(f"{_CYAN}{'=' * 50}{_RESET}")
    print(f"{_CYAN}  Owli Work - Web Mode{_RESET}")
    print(f"{'=' * 50}")
    print(f"  {_DIM}模型:{_RESET}     {config.model}")
    print(f"  {_DIM}流式:{_RESET}     {'开' if config.stream else '关'}")
    print(f"  {_DIM}思考模式:{_RESET} {'开' if config.enable_thinking else '关'}")
    print(f"  {_DIM}渠道:{_RESET}     {_ch_display}")
    print(f"  {_DIM}地址:{_RESET}     http://{host}:{port}")
    print(f"{_CYAN}{'=' * 50}{_RESET}")
    print(f"浏览器打开 {_GREEN}http://{host}:{port}{_RESET} 开始使用\n")

    try:
        uvicorn.run(app, host=host, port=port)
    finally:
        # 退出时清理渠道连接
        if channel_names:
            ch_mgr.stop()


def _run_cron_command(action: str, args, workspace: str) -> None:
    """处理 cron 子命令。"""
    from .cron import get_cron_store, get_scheduler

    store = get_cron_store(workspace)

    if action == "list":
        tasks = store.list_tasks()
        if not tasks:
            print(f"{_DIM}没有定时任务{_RESET}\n")
            return
        print(f"{_CYAN}{'='*90}{_RESET}")
        print(f"{_CYAN}  定时任务列表 ({len(tasks)} 个){_RESET}")
        print(f"{_CYAN}{'='*90}{_RESET}")
        for t in tasks:
            status_icon = (
                f"{_GREEN}●{_RESET}" if t["enabled"]
                else f"{_DIM}○{_RESET}"
            )
            next_run = t.get("next_run") or "-"
            last_status = t.get("last_status") or "-"
            print(
                f"  {status_icon} [{t['id']}] {t['name']}\n"
                f"    类型: {t['task_type']}  调度: {t['schedule']}  "
                f"下次: {next_run}  上次状态: {last_status}\n"
                f"    命令: {t['command'][:60]}{'...' if len(t['command']) > 60 else ''}"
            )
        print()

    elif action == "run":
        task_id = args.task_id
        scheduler = get_scheduler(workspace)
        print(f"{_DIM}正在执行任务 {task_id} ...{_RESET}")
        result = scheduler.run_now(task_id)
        if result["success"]:
            print(f"{_GREEN}执行成功{_RESET}")
            if result.get("output"):
                print(f"--- 输出 ---\n{result['output'][:4000]}")
        else:
            print(f"{_YELLOW}执行失败{_RESET}")
            if result.get("error"):
                print(f"--- 错误 ---\n{result['error'][:4000]}")
        print()

    elif action == "daemon":
        print(f"{_CYAN}{'='*50}{_RESET}")
        print(f"{_CYAN}  Cron 调度器守护进程{_RESET}")
        print(f"{_CYAN}{'='*50}{_RESET}")
        print(f"  {_DIM}工作空间:{_RESET} {workspace}")
        print(f"  {_DIM}轮询间隔:{_RESET} 30s")
        print(f"  {_DIM}按 Ctrl+C 退出{_RESET}\n")
        scheduler = get_scheduler(workspace)
        scheduler.start()
        try:
            import time
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print(f"\n{_YELLOW}[正在停止...]{_RESET}")
            scheduler.stop()
            print(f"{_GREEN}[已退出]{_RESET}\n")

    elif action == "enable":
        task_id = args.task_id
        updated = store.toggle_task(task_id, True)
        if updated:
            print(f"{_GREEN}任务已启用: {updated['name']} ({task_id}){_RESET}\n")
        else:
            print(f"{_YELLOW}任务不存在: {task_id}{_RESET}\n")

    elif action == "disable":
        task_id = args.task_id
        updated = store.toggle_task(task_id, False)
        if updated:
            print(f"{_YELLOW}任务已禁用: {updated['name']} ({task_id}){_RESET}\n")
        else:
            print(f"{_YELLOW}任务不存在: {task_id}{_RESET}\n")

    elif action == "remove":
        task_id = args.task_id
        ok = store.delete_task(task_id)
        if ok:
            print(f"{_GREEN}任务已删除: {task_id}{_RESET}\n")
        else:
            print(f"{_YELLOW}任务不存在: {task_id}{_RESET}\n")

    elif action == "logs":
        task_id = args.task_id
        runs = store.get_runs(task_id)
        if not runs:
            print(f"{_DIM}没有执行记录: {task_id}{_RESET}\n")
            return
        print(f"{_CYAN}{'='*70}{_RESET}")
        print(f"{_CYAN}  执行历史: {task_id} ({len(runs)} 条){_RESET}")
        print(f"{_CYAN}{'='*70}{_RESET}")
        for r in runs:
            status_color = _GREEN if r["status"] == "success" else _YELLOW
            status_text = r["status"] or "-"
            print(
                f"  [{r['id'][:12]}] {r['started_at']}  "
                f"{status_color}{status_text}{_RESET}"
            )
            if r.get("error"):
                print(f"    错误: {r['error'][:200]}")
        print()

    else:
        print(f"{_YELLOW}未知 cron 操作: {action}{_RESET}\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Owli Work - 最小可行编码助手",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--web", action="store_true",
        help="启动 Web 界面模式（默认为 REPL 交互模式）",
    )
    parser.add_argument(
        "--host", default="127.0.0.1",
        help="Web 模式监听地址（默认 127.0.0.1）",
    )
    parser.add_argument(
        "--port", type=int, default=8000,
        help="Web 模式监听端口（默认 8000）",
    )
    parser.add_argument(
        "--workspace", default=os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "workspace")),
        help="工作空间目录，所有内容在此目录下操作（默认为项目根目录下的 workspace）",
    )
    parser.add_argument(
        "--env-file", default=None,
        help=".env 配置文件路径（默认自动查找）",
    )

    # cron 子命令
    subparsers = parser.add_subparsers(dest="command")
    cron_parser = subparsers.add_parser("cron", help="定时任务管理")
    cron_sub = cron_parser.add_subparsers(dest="cron_action")

    cron_sub.add_parser("list", help="列出所有任务")
    cron_run = cron_sub.add_parser("run", help="立即执行任务")
    cron_run.add_argument("task_id", help="任务 ID")
    cron_sub.add_parser("daemon", help="启动调度器守护进程")
    cron_enable = cron_sub.add_parser("enable", help="启用任务")
    cron_enable.add_argument("task_id", help="任务 ID")
    cron_disable = cron_sub.add_parser("disable", help="禁用任务")
    cron_disable.add_argument("task_id", help="任务 ID")
    cron_remove = cron_sub.add_parser("remove", help="删除任务")
    cron_remove.add_argument("task_id", help="任务 ID")
    cron_logs = cron_sub.add_parser("logs", help="查看执行历史")
    cron_logs.add_argument("task_id", help="任务 ID")

    args = parser.parse_args()

    # 加载 .env 配置文件（优先使用 --env-file，否则自动查找）
    _load_env_config(args.env_file)

    # 解析并切换到工作空间，所有后续操作基于此目录
    workspace = Path(args.workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    os.chdir(workspace)

    # 初始化多 Agent 工作空间目录结构
    from .web.app import _init_workspace
    _init_workspace(str(workspace))

    # 修正模块级路径常量（PyInstaller 打包后 CWD 可能不可写）
    # BROWSER_RECORDINGS_DIR 在 config.py 导入时已计算，此时 CWD 已切换到 workspace
    from .config import config as _config_module  # 导入 config.py 模块本身
    if not os.getenv("BROWSER_RECORDINGS_DIR"):
        _config_module.BROWSER_RECORDINGS_DIR = str(workspace / "recordings")
    Path(_config_module.BROWSER_RECORDINGS_DIR).mkdir(parents=True, exist_ok=True)

    config = Config.from_env()
    if not config.api_key:
        print(f"{_YELLOW}Error:{_RESET} 未设置 LLM_API_KEY，请复制 .env.example 为 .env 并填写。")
        print(f"{_YELLOW}提示:{_RESET} 使用 --env-file /path/to/.env 指定配置文件路径。")
        sys.exit(1)

    # cron 子命令处理
    if args.command == "cron":
        _run_cron_command(args.cron_action, args, str(workspace))
        return

    if args.web:
        run_web(config, args.host, args.port)
    else:
        run_repl(config)


if __name__ == "__main__":
    main()