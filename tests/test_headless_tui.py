"""Exercise the real terminal widgets with Textual Pilot and memory-only data."""

import asyncio
from copy import deepcopy

import pytest

pytest.importorskip("textual")

from alas_headless.console.demo import DemoInstance
from alas_headless.tui.app import HeadlessTUI
from alas_headless.tui.dialogs import Confirm, InfoScreen
from alas_headless.tui.widgets.config_modal import ConfigModal
from alas_headless.tui.widgets.log_view import LogView
from alas_headless.tui.widgets.sidebar import Sidebar
from alas_headless.tui.widgets.task_table import TaskTable
from textual.widgets import Button, DataTable, Select, Switch


def make_app():
    return HeadlessTUI([DemoInstance("日用", running=True), DemoInstance("验证", running=False)], demo=True)


async def wait_ready(app, pilot):
    for _ in range(50):
        if app.view and not app.is_busy:
            await pilot.pause()
            return
        await pilot.pause(0.05)
    pytest.fail("TUI did not publish a complete snapshot")


@pytest.mark.parametrize("size", [(120, 35), (80, 24), (48, 18)])
def test_layout_keyboard_refresh_and_switch(size):
    async def run():
        app = make_app()
        async with app.run_test(size=size) as pilot:
            await wait_ready(app, pilot)
            assert app.view.label == "日用" and app.view.report.state == "running"
            assert app.query_one(Sidebar).display == (size[0] >= 94)
            widget = app.query_one(TaskTable)
            table = app.query_one(DataTable)
            assert table.row_count == 8
            assert widget.get_selected_task() == "Hard"
            assert len(table.columns) == (3 if size[0] >= 80 else 2)
            await pilot.press("down", "r")
            await pilot.pause(0.2)
            assert widget.get_selected_task() == "Commission"
            await pilot.press("enter")
            await pilot.pause(0.2)
            assert isinstance(app.screen, ConfigModal)
            assert app.screen.current_task == "Commission"
            assert app.screen.query("#btn-save")
            await pilot.press("q", "2", "s", "x")
            assert isinstance(app.screen, ConfigModal) and app.index == 0
            await pilot.press("escape", "2")
            await wait_ready(app, pilot)
            assert app.view.label == "验证" and app.view.report.state == "stopped"
            await pilot.press("p", "l")
            assert not app.query_one(LogView).auto_scroll_enabled
            for key in ("h", "b", "i", "f1"):
                await pilot.press(key)
                assert isinstance(app.screen, InfoScreen)
                await pilot.press("escape")
            await pilot.press("q")
        assert app.instances[0].running

    asyncio.run(run())


def test_controls_cancel_confirm_and_detach():
    async def run():
        app = make_app()
        async with app.run_test(size=(110, 32)) as pilot:
            await wait_ready(app, pilot)
            await pilot.press("x")
            assert isinstance(app.screen, Confirm)
            # Textual may publish the modal before it assigns AUTO_FOCUS.
            for _ in range(50):
                if app.focused is not None:
                    break
                await pilot.pause(0.05)
            assert app.focused is app.screen.query_one("#cancel", Button)
            await pilot.press("enter")
            assert app.instances[0].running
            await pilot.press("x", "y")
            await pilot.pause(0.3)
            assert not app.instances[0].running
            await pilot.press("s", "n")
            assert not app.instances[0].running
            await pilot.press("s", "y")
            await pilot.pause(0.3)
            assert app.instances[0].running and app.view.can_stop
            await pilot.press("q")
        assert app.instances[0].running

    asyncio.run(run())


def test_confirmed_save_preserves_other_fields_and_blocks_modal_shortcuts():
    async def run():
        app = make_app()
        async with app.run_test(size=(100, 30)) as pilot:
            await wait_ready(app, pilot)
            await pilot.press("2")
            await wait_ready(app, pilot)
            await pilot.press("e")
            await pilot.pause(0.2)
            doc = app.screen
            assert isinstance(doc, ConfigModal)
            doc.query_one("#select-task", Select).value = "Hard"
            await pilot.pause(0.2)
            switch = doc.query_one("#field_Hard_Scheduler_Enable", Switch)
            switch.focus()
            original = deepcopy(app.instances[1].data)
            await pilot.press("space", "1", "q", "s")
            assert not switch.value and app.index == 1 and not app.instances[1].running
            doc.query_one("#select-task", Select).value = "Main"
            await pilot.pause(0.2)
            assert doc.current_task == "Hard"
            await pilot.press("ctrl+s")
            assert isinstance(app.screen, Confirm)
            await pilot.press("n")
            assert app.screen is doc and app.instances[1].data == original
            await pilot.press("ctrl+s", "y")
            await pilot.pause(0.3)
            original["Hard"]["Scheduler"]["Enable"] = False
            assert app.instances[1].data == original
            assert len(app.screen_stack) == 1
            await pilot.press("q")

    asyncio.run(run())


def test_mouse_sidebar_and_resizing():
    async def run():
        app = make_app()
        async with app.run_test(size=(120, 35)) as pilot:
            await wait_ready(app, pilot)
            assert app.query_one("#btn-start", Button).disabled
            assert await pilot.click("#btn-history", offset=(3, 0))
            assert isinstance(app.screen, InfoScreen)
            await pilot.press("escape")
            await pilot.resize_terminal(80, 24)
            await pilot.pause(0.2)
            assert not app.query_one(Sidebar).display
            await pilot.resize_terminal(100, 30)
            await pilot.pause(0.2)
            assert app.query_one(Sidebar).display
            assert app.query_one(TaskTable).get_selected_task() == "Hard"

    asyncio.run(run())
