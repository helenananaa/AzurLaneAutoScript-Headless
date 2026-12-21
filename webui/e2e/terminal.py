"""Drive a real Textual terminal client on the demo-only test port."""

import asyncio
import os

from alas_headless.console.client import connect
from alas_headless.tui.app import HeadlessTUI


async def main():
    clients, demo = connect(int(os.environ["ALAS_TEST_PORT"]), False)
    if not demo:
        raise RuntimeError("Never run UI tests on a managed profile")
    app = HeadlessTUI(clients, demo=demo)
    async with app.run_test(size=(90, 26)) as pilot:
        for _ in range(50):
            if app.view:
                break
            await pilot.pause(0.05)
        assert app.view.can_stop and app.view.report.state == "running"
        if os.environ.get("ALAS_TEST_QUEUE") == "1":
            await pilot.press("2")
            for _ in range(50):
                if app.view and app.view.label == "B" and app.view.can_start:
                    break
                await pilot.pause(0.05)
            assert app.view.label == "B" and app.view.report.state == "paused"
            await pilot.press("s", "y")
            for _ in range(50):
                if app.view and app.view.report.state == "queued":
                    break
                await pilot.pause(0.05)
            assert app.view.report.state == "queued" and app.view.queue["used"] == 1
            await pilot.press("q")
            return
        await pilot.press("x", "y")
        for _ in range(50):
            if app.view and app.view.report.state == "stopped":
                break
            await pilot.pause(0.05)
        assert app.view.report.state == "stopped"
        await pilot.press("q")


if __name__ == "__main__":
    asyncio.run(main())
