"""python -m alas_headless.tui --bundle daily=/path/to/bundle"""

import argparse
import json
import sys
from contextlib import ExitStack

from ..console.agent import add_node_sources, host
from ..console.cli import add_sources
from ..console.files import ConsoleError


def main(argv=None):
    parser = argparse.ArgumentParser(description="ALAS Headless 本机管理终端 · 默认只读")
    source = add_sources(parser)
    add_node_sources(source)
    source.add_argument("--connect", type=int, metavar="PORT", help="连接本机 WebUI 的共享服务端口")
    parser.add_argument("--snapshot", action="store_true", help="只读输出 JSON 概览并退出")
    args = parser.parse_args(argv)
    if args.control and args.snapshot:
        parser.error("快照只可读取")
    if args.snapshot and args.node:
        parser.error("读取节点快照请使用 python -m alas_headless.agent --node 文件 --status")
    if not args.snapshot:
        try:
            from .app import HeadlessTUI
        except ModuleNotFoundError as exc:
            if exc.name not in {"textual", "rich", "psutil"}:
                raise
            parser.error("请先安装 requirements-tui.txt 中的可选依赖")
    with ExitStack() as stack:
        if args.connect is not None:
            from ..console.client import connect

            try:
                instances, args.demo = connect(args.connect, args.control)
            except ConsoleError as exc:
                parser.error(str(exc))
        else:
            hub = stack.enter_context(host(parser, args))
            instances = [channel.instance for channel in hub.channels]
        if args.snapshot:
            snapshots = [i.snapshot() for i in instances]
            print(json.dumps([s.public() for s in snapshots], ensure_ascii=False, indent=2))
            return int(any(s.report.state in {"error", "unknown"} for s in snapshots))
        HeadlessTUI(instances, demo=args.demo).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
