"""python -m alas_headless.tui --bundle daily=/path/to/bundle"""

import argparse
import json
import sys
from pathlib import Path

from ..console.service import ROOT, ManagedInstance


def main(argv=None):
    parser = argparse.ArgumentParser(description="ALAS Headless 本机管理终端 · 默认只读")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--bundle", action="append", metavar="[LABEL=]DIR", help="可信的本机托管运行包，可指定 1–9 次"
    )
    source.add_argument("--demo", action="store_true", help="独立的内存演示")
    parser.add_argument("--control", action="store_true", help="允许确认后启动、协作停止和修改日用设置")
    parser.add_argument("--repo", type=Path, default=ROOT, help="托管启动脚本的可信仓库，默认此工作树")
    parser.add_argument("--snapshot", action="store_true", help="只读输出 JSON 概览并退出")
    args = parser.parse_args(argv)
    if args.control and (args.snapshot or args.demo):
        parser.error("--control 只能用于交互式本机运行包")
    if args.demo:
        from ..console.demo import DemoInstance

        instances = [DemoInstance("日用", running=True), DemoInstance("验证", running=False)]
    else:
        instances = []
        if len(args.bundle) > 9:
            parser.error("最多 9 个本地运行包")
        for idx, item in enumerate(args.bundle, 1):
            label, sep, directory = item.partition("=")
            if not sep:
                label, directory = f"实例 {idx}", item
            if not directory or not label.strip() or not label.isprintable() or len(label) > 20:
                parser.error("运行包路径不能为空，标签需要 1–20 个可显示字符")
            instance = ManagedInstance(label, Path(directory), control_enabled=args.control, repo=args.repo)
            if any(i.label == label or i.directory == instance.directory for i in instances):
                parser.error("请为每个实例指定不同的名称和目录")
            instances.append(instance)
    if args.snapshot:
        snapshots = [i.snapshot() for i in instances]
        print(json.dumps([s.public() for s in snapshots], ensure_ascii=False, indent=2))
        return int(any(s.report.state in {"error", "unknown"} for s in snapshots))
    try:
        from .app import HeadlessTUI
    except ModuleNotFoundError as exc:
        if exc.name not in {"textual", "rich", "psutil"}:
            raise
        parser.error("请先安装 requirements-tui.txt 中的可选依赖")
    HeadlessTUI(instances, demo=args.demo).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
