"""命令行入口：python -m quota_dashboard 启动本机看板。"""
from __future__ import annotations

import argparse

from .launcher import start, start_tray_backend
from .server import DEFAULT_PORT


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="quota_dashboard",
        description="个人订阅管理系统的本机浏览器入口。Windows 托盘从 QuotaTray.exe 启动。",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"本机服务端口（默认 {DEFAULT_PORT}）",
    )
    parser.add_argument("--tray-backend", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.tray_backend:
        return start_tray_backend(args.port)
    return start(args.port)


if __name__ == "__main__":
    raise SystemExit(main())
