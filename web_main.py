"""启动本地可视化平台：默认 127.0.0.1:8765，用系统浏览器打开。"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path

from find_price.config import load_config
from find_price.taobao_client import MockClient
from find_price.web_server import create_server

BASE_DIR = Path(__file__).resolve().parent
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _listening_pids(port: int) -> list[int]:
    """Windows：找出正在监听目标端口的进程 PID；其他平台返回空。"""
    if sys.platform != "win32":
        return []
    try:
        output = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="ignore",
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pattern = re.compile(rf":{port}\s")
    pids: list[int] = []
    for line in output.splitlines():
        if "LISTENING" not in line.upper() or not pattern.search(line):
            continue
        parts = line.split()
        if parts and parts[-1].isdigit():
            pid = int(parts[-1])
            if pid not in pids:
                pids.append(pid)
    return pids


def _server_alive(host: str, port: int) -> bool:
    url_host = f"[{host}]" if host == "::1" else host
    try:
        with urllib.request.urlopen(
            f"http://{url_host}:{port}/api/health", timeout=1.0
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return bool(payload.get("ok"))
    except Exception:
        return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="启动找价格本地可视化平台")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，仅允许本机回环地址")
    parser.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765")
    parser.add_argument(
        "--config",
        default=str(BASE_DIR / "config.yaml"),
        help="配置文件路径，默认项目目录下的 config.yaml",
    )
    parser.add_argument("--mock", action="store_true", help="使用本地样例数据，不调用淘宝接口")
    parser.add_argument(
        "--fixture",
        default=str(BASE_DIR / "tests" / "fixtures" / "material_optional.json"),
        help="Mock 样例文件",
    )
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.host not in LOOPBACK_HOSTS:
        print("为了安全，只允许绑定本机回环地址（127.0.0.1 / localhost / ::1）。", file=sys.stderr)
        return 2

    try:
        config = load_config(args.config, require_credentials=not args.mock)
    except (FileNotFoundError, ValueError) as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    client_factory = None
    if args.mock:
        fixture = str(Path(args.fixture))
        if not Path(fixture).exists():
            print(f"Mock 样例文件不存在: {fixture}", file=sys.stderr)
            return 2
        client_factory = lambda _config: MockClient(fixture)  # noqa: E731

    occupied_pids = _listening_pids(args.port)
    if occupied_pids or _server_alive(args.host, args.port):
        browse_host = (
            "127.0.0.1" if args.host in ("127.0.0.1", "localhost") else f"[{args.host}]"
        )
        url = f"http://{browse_host}:{args.port}/"
        print(f"端口 {args.host}:{args.port} 已有网页服务在运行：{url}")
        if occupied_pids:
            print(f"  占用进程 PID：{'、'.join(str(pid) for pid in occupied_pids)}")
        print("  多半是上次没关闭的旧实例（可能还是旧代码）。")
        print("  请先运行 stop_web.bat 关闭旧服务；或直接运行 restart_web.bat。")
        return 1

    try:
        server = create_server(
            config,
            host=args.host,
            port=args.port,
            client_factory=client_factory,
            mock=args.mock,
        )
    except OSError as exc:
        pids = _listening_pids(args.port)
        detail = f"，占用进程 PID：{'、'.join(map(str, pids))}" if pids else ""
        print(
            f"无法监听 {args.host}:{args.port}：{exc}{detail}。\n"
            "  可运行 stop_web.bat 关闭旧服务，或换一个端口：--port 8766",
            file=sys.stderr,
        )
        return 1

    actual_port = server.server_address[1]
    browse_host = "127.0.0.1" if args.host in ("127.0.0.1", "localhost") else f"[{args.host}]"
    url = f"http://{browse_host}:{actual_port}/"

    print("找价格 · 本地平台已启动")
    print(f"  地址: {url}")
    print("  范围: 仅本机访问，不对外网开放")
    if args.mock:
        print("  数据: Mock 模式（离线样例）")
    print("  停止: 按 Ctrl+C", flush=True)
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n正在关闭...")
    finally:
        server.shutdown()
        server.server_close()
        server.store.close(wait=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())