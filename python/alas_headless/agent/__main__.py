"""python -m alas_headless.agent --demo"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from ..console.files import ConsoleError
from ..console.service import ROOT
from .config import load_node, preflight
from .demo import timeline
from .model import AgentError, require
from .runtime import drain


def show(payload):
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def monitor(node, resume):
    with node.open():
        require(all(k in node.profiles for k in resume), "指定恢复的实例不存在")
        for key in resume:
            node.wake(key)
        last = None
        try:
            while True:
                node.tick()
                view = node.status()
                if last != view:
                    show(view)
                    last = view
                time.sleep(1)
        except KeyboardInterrupt:
            print("等待原生任务交接并核对容器退出。", file=sys.stderr)
        finally:
            drain(node)


def main(argv=None):
    parser = argparse.ArgumentParser(description="ALAS 本机节点 · 默认只读预检")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--demo",
        action="store_true",
        help="加速演示两个 ALAS 账号和另一个游戏，不访问设备",
    )
    source.add_argument("--node", type=Path, help="受信任的本机节点 JSON")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--plan", action="store_true", help="只核对运行包和原生启动计划")
    action.add_argument("--status", action="store_true", help="只读最后一次持久化状态")
    action.add_argument("--run", action="store_true", help="接管此节点，按排队策略实际启动托管运行包")
    action.add_argument(
        "--reconcile",
        metavar="ID",
        help="异常退出后核验进程和容器，确认释放后转入待检查状态",
    )
    parser.add_argument(
        "--resume",
        action="append",
        default=[],
        metavar="ID",
        help="启动节点时恢复指定已暂停实例",
    )
    parser.add_argument("--repo", type=Path, default=ROOT, help="托管脚本和游戏适配代码所在的受信任仓库")
    parser.add_argument("--slots", type=int, help="演示并发数，默认 1")
    parser.add_argument("--seconds", type=int, help="演示时长，默认 270 秒")
    parser.add_argument("--json", action="store_true", help="打印演示的逐行 JSON 状态")
    args = parser.parse_args(argv)
    try:
        if args.demo:
            require(
                not (args.run or args.plan or args.status or args.resume or args.reconcile),
                "演示与实际节点操作不可混用",
            )
            slots = 1 if args.slots is None else args.slots
            duration = 270 if args.seconds is None else args.seconds
            require(
                1 <= slots <= 3 and 0 <= duration <= 86400,
                "演示可用 1–3 槽，时长 0–86400 秒",
            )
            with tempfile.TemporaryDirectory(prefix="alas-demo-") as directory:
                for view in timeline(Path(directory), slots, duration):
                    if args.json:
                        show(view)
                    else:
                        rows = "    ".join(f"{p['id']} {p['phase']:<9}" for p in view["profiles"])
                        print(f"+{view['elapsed']:>4}s  {view['used']}/{view['slots']}    {rows}")
            return 0
        require(
            args.slots is None and args.seconds is None and not args.json,
            "实际节点的容量和时间由配置指定",
        )
        require(not args.resume or args.run, "恢复实例需要显式 --run")
        node = load_node(args.node, repo=args.repo)
        if args.status:
            records = node.journal.restore(node.identities)
            show({"source": "last_saved", **node.status(records)})
        elif args.reconcile:
            with node.open(recovery_only=True):
                node.reconcile(args.reconcile)
                show(node.status())
        elif args.run:
            monitor(node, args.resume)
        else:
            result = preflight(node)
            show(result)
            return int(any(not r["ready"] for r in result["profiles"]))
    except (AgentError, ConsoleError) as exc:
        parser.error(str(exc))
    except OSError:
        parser.error("无法访问节点文件，请检查运行包和本机状态目录")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
