"""Shared instance selection for the local console clients."""

from pathlib import Path

from .files import ConsoleError, check
from .service import ROOT, ManagedInstance


def add_sources(parser, *, required=True):
    source = parser.add_mutually_exclusive_group(required=required)
    source.add_argument(
        "--bundle", action="append", metavar="[LABEL=]DIR", help="单个可信的本机 ALAS 运行包"
    )
    source.add_argument("--demo", action="store_true", help="独立的内存演示")
    parser.add_argument("--control", action="store_true", help="允许确认后启动、协作停止和修改日用设置")
    parser.add_argument("--repo", type=Path, default=ROOT, help="托管启动脚本的可信仓库，默认此工作树")
    return source


def bundle_instance(item, *, repo, control=False, index=1):
    label, sep, directory = item.partition("=")
    if not sep:
        label, directory = f"实例 {index}", item
    check(
        directory and label.strip() and label.isprintable() and len(label) <= 20,
        "运行包路径不能为空，标签需要 1–20 个可显示字符",
    )
    return ManagedInstance(label, Path(directory), control_enabled=control, repo=repo)


def standalone_instance(parser, args):
    if args.demo:
        if args.control:
            parser.error("演示模式不能启用实际控制")
        from .demo import DemoInstance

        return DemoInstance("日用", running=True)
    if len(args.bundle or []) != 1:
        parser.error("独立模式仅接受一个运行包，多账号请使用 AutoScriptCore")
    try:
        return bundle_instance(args.bundle[0], repo=args.repo, control=args.control)
    except ConsoleError as exc:
        parser.error(str(exc))
