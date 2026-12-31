"""Log management operates on private temporary hosts only."""
import base64
from datetime import date, timedelta
from io import BytesIO
import json
import os
import time
from zipfile import ZipFile

from alas_headless.instances.workspace import Workspace
from tests.test_profile_exchange import pair as pair, HOST
from tests.test_desktop_instances import active, template
from tests.test_standalone_instances import instance as instance, standalone as standalone, signed, write

API = "/api/diagnostics"


def call(client, action, **args):
    result = client.post(API, json=dict(action=action, **args))
    assert result.status_code == 200, result.text[:80]
    return result.json()


def age(path, days):
    t = time.time() - days * 86400
    os.utime(path, (t, t))
    return path


def log(bundle, days, content):
    folder = bundle.root / "log"
    folder.mkdir(exist_ok=True)
    day = (date.today() - timedelta(days=days)).isoformat()
    path = folder / f"{day}_{bundle.name}.txt"
    path.write_text(content, encoding="utf8")
    return age(path, days)


def test_export_excludes_credentials_and_other_profiles(standalone):
    c = signed(standalone)
    key = template(c, "sensitive-name")["active"]
    b = active(standalone)[0]
    prefix = "2026-12-25 10:15:20.100 | INFO | "
    log(b, 1, "\n".join(prefix+s for s in (
        "Task started Hard", "OnePush password=qwerty", "token=SENSITIVE", "账号测试", "abc@example.com",
        "UID 123456789", "验证码 1234", "127.0.0.1:12345", "/home/example-user/data")))
    log(b, 2, prefix+"Older task")
    receipt = b.directory / "operator-tui-a.json"
    write(receipt, {"terminal": True, "tasks": [{"command": "Hard", "exception": {
        "traceback": 'File "/home/example-user/automation.py", line 29, in start\nValueError: SENSITIVE'}}]})
    template(c, "another")
    log(active(standalone)[0], 1, prefix+"Other template")
    standalone.diagnostics.record("host", "connect", ValueError("SENSITIVE"))
    result = call(c, "read", profile=key, day=(date.today()-timedelta(days=1)).isoformat())
    assert "Task started Hard" in result["text"] and "Older task" not in result["text"]
    with ZipFile(BytesIO(base64.b64decode(call(c, "export", profile=key)["zip"]))) as z:
        assert set(z.namelist()) == {"diagnostics.txt", "environment.json"}
        report = json.loads(z.read("environment.json"))
        assert report["webBuild"] or report["alasBaseline"]
        text = z.read("diagnostics.txt").decode()
        assert "automation.py:29 in start" in text and "host connect failed ValueError" in text
        assert "Older task" in text and "Other template" not in text
        for secret in ("qwerty", "SENSITIVE", "example-user", "1234", "账号", "@", "127.0.0.1", "sensitive-name"):
            assert secret not in text + json.dumps(report)


def test_retention_expiry_quota_protected_and_manual(standalone):
    c = signed(standalone)
    template(c)
    b = active(standalone)[0]
    expired = log(b, 31, "old")
    older = log(b, 4, "x" * 700000)
    recent = log(b, 2, "x" * 500000)
    live = log(b, 0, "current")
    other = expired.with_name("2020-01-01_debug.txt")
    other.write_text("shared")
    output = b.directory / "operator-tui-a.json"
    write(output, {"terminal": True})
    age(output, 45)
    write(b.session_path, {"output": str(output)})
    assert call(c, "status")["policy"] == {"days": 30, "mb": 1024}
    standalone.diagnostics.execute()
    assert not expired.exists() and older.exists()
    call(c, "save", policy={"days": 30, "mb": 1})
    assert Workspace(standalone.home).diagnostics.policy().mb == 1
    standalone.diagnostics.execute()
    assert not older.exists() and recent.exists() and live.exists()
    status = call(c, "status")
    assert status["cleanCount"] == 1
    age(recent, 3)
    assert c.post(API, json={"action":"clean", "revision":status["revision"]}).status_code == 409
    assert recent.exists()
    assert call(c, "clean", revision=call(c,"status")["revision"])["removed"] == 1
    assert not recent.exists() and live.exists() and output.exists() and other.exists()
    assert b.config_path.exists() and b.runtime_path.exists()


def test_unfinished_run_and_external_bundle_are_read_only(standalone, tmp_path):
    c = signed(standalone)
    template(c)
    b = active(standalone)[0]
    old = log(b, 90, "keep")
    output = b.directory / "operator-tui-x.json"
    write(output, {"terminal": False})
    write(b.session_path, {"output": str(output)})
    standalone.diagnostics.execute()
    assert old.exists()
    write(output, {"terminal": True})
    from alas_headless.console.service import ManagedInstance
    external = Workspace(tmp_path / "other", ManagedInstance("ALAS", b.directory))
    external.diagnostics.execute()
    assert old.exists()
    assert call(signed(external), "status")["cleanCount"] == 0


def test_request_requires_session_and_rejects_paths(standalone):
    c = signed(standalone)
    assert c.post(API, json={"action":"status"}, headers={"X-ALAS-Session":"bad"}).status_code == 403
    for command in [{"action":"export","profile":"../secrets"}, {"action":"open","path":"C:/"},
                    {"action":"save","policy":{"mb":0}}, {"action":"read","day":"bad"}]:
        assert c.post(API,json=command).status_code == 422


def test_peer_export_and_retention_use_peer_only(pair):
    c = pair.desktop
    root = "/api/remote/" + HOST
    url = root + "/diagnostics"
    headers = {"X-ALAS-Session":c.get(root+"/bootstrap").json()["session"]}
    assert c.post(url,json={"action":"open"},headers=headers).status_code == 409
    assert c.post(url,json={"action":"export"}).status_code == 403
    old = log(active(pair.remote)[0], 4, "2026-12-25 10:15:20 | ERROR | Peer failed")
    local = log(active(pair.local)[0], 4, "Desktop")
    exported = c.post(url, json={"action":"export"},headers=headers).json()
    with ZipFile(BytesIO(base64.b64decode(exported["zip"]))) as z:
        assert b"Peer failed" in z.read("diagnostics.txt")
    status = c.post(url, json={"action":"status"},headers=headers).json()
    assert c.post(url,json={"action":"clean","revision":status["revision"]},headers=headers).status_code == 200
    assert not old.exists() and local.exists()

def test_broken_receipt_keeps_logs_visible_and_protected(standalone):
    c = signed(standalone)
    template(c)
    b = active(standalone)[0]
    log_file = log(b, 60, "2026-12-25 10:15:20 | WARNING | Recovery needed")
    b.session_path.write_text("{")
    standalone.diagnostics.execute()
    assert log_file.exists() and "Recovery needed" in call(c, "read")["text"]
    assert call(c, "status")["unavailable"] == [standalone.active]


def test_replay_limits_and_binds_host_template_date_and_receipt(standalone):
    client = signed(standalone)
    key = template(client, "first")["active"]
    b = active(standalone)[0]
    name = "operator-tui-" + "1" * 32 + ".json"
    output = b.directory / name
    task = {"command": "hard", "selected_task": "Hard", "terminal": True, "return": True}
    error = dict(task, native_error={"message": "PRIVATE", "type": "SemanticGateClosed"},
                 action_units={"shop.purchase": 1}, fault_frame={"pages": ["shop"]})
    error["return"] = None
    write(output, {"schema": "alas-headless.original-scheduler-live/v1", "terminal": True,
                   "tasks": [task] * 120 + [error], "final_config": {"key": "PRIVATE"}})
    original = output.read_bytes()
    data = call(client, "read", profile=key)
    handle = data["runs"][0]["id"]
    assert handle not in name and name not in json.dumps(data)
    view = call(client, "replay", profile=key, run=handle)
    assert "PRIVATE" not in json.dumps(view) and "shop.purchase" not in json.dumps(view)
    assert view["counts"]["total_tasks"] == 121 and view["counts"]["tasks"] == 100
    assert len(view["events"]) == 1 and view["events"][0]["task"] == 121
    assert view["events"][0]["decision"] == "effect-unverified"
    other = template(client, "second")["active"]
    write(active(standalone)[0].directory / name, {"tasks": []})
    for args in (dict(profile=other, run=handle), dict(profile=key, run=handle, day="2000-01-01"),
                 dict(profile="system", run=handle), dict(profile=key, run="../" + name),
                 dict(profile=key, run=handle, path=str(output))):
        assert client.post(API, json=dict(action="replay", **args)).status_code in (409, 422)
    assert output.read_bytes() == original


def test_evidence_retention_and_export_follow_receipt(standalone):
    from alas_headless.recovery_evidence import compact_task

    client = signed(standalone)
    template(client)
    bundle = active(standalone)[0]
    output = bundle.directory / ("operator-tui-" + "f" * 32 + ".json")
    task = {"command": "hard", "terminal": True, "return": None, "raw": "SENSITIVE" * 1500,
            "failure_isolation": {"action": "disabled"}}
    row = compact_task(output, 1, task)
    write(output, {"schema": "alas-headless.original-scheduler-live/v1", "tasks": [row], "terminal": True})
    detail = output.with_suffix(".evidence") / "00000001.json.gz"
    unrelated = detail.with_name("00000002.json.gz")
    unrelated.write_bytes(b"unrelated")
    age(detail, 91)
    age(output, 90)
    assert "SENSITIVE" not in call(client, "read")["text"]
    assert "报错自动关闭" in call(client, "read")["text"]
    assert call(client, "status")["cleanBytes"] >= output.stat().st_size + detail.stat().st_size
    write(bundle.session_path, {"output": str(output)})
    standalone.diagnostics.execute()
    assert output.exists() and detail.exists()
    bundle.session_path.unlink()
    standalone.diagnostics.execute()
    assert not output.exists() and not detail.exists() and unrelated.exists()


def test_cleanup_leaves_hard_links_and_unrelated_files(standalone):
    c = signed(standalone)
    template(c)
    b = active(standalone)[0]
    linked = log(b, 90, "secret")
    alias = linked.with_name("origin")
    os.link(linked, alias)
    old = linked.with_name("2020-01-01_other.txt")
    old.touch()
    age(old, 90)
    standalone.diagnostics.execute()
    assert linked.exists() and alias.exists() and old.exists()
    assert "secret" not in call(c,"read")["text"]
