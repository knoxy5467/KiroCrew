"""Non-revoking recovery and shared permission-audit contracts."""

from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import test_connected_computers_desktop_host as desktop_helpers
import test_connected_computers_protected as helpers
import test_connected_computers_remote_routes as remote_helpers

from kiro_crew.connected_computers import cli, desktop_host
from kiro_crew.connected_computers.permission_audit import as_caller, permission_changed
from kiro_crew.secrets.vault import SecretVault
from kiro_crew.testing.wait import finished

vault = helpers.vault
protector = helpers.protector
store = helpers.store
host = desktop_helpers.host
flag = desktop_helpers.flag
enrolled = desktop_helpers.enrolled
gw = remote_helpers.gw


@pytest.fixture
def audited(monkeypatch):
    events = []
    monkeypatch.setattr(
        "kiro_crew.sel.sel", lambda: SimpleNamespace(log_api_access=lambda **kw: events.append(kw))
    )
    return events


@pytest.mark.asyncio
async def test_desktop_unknown_to_on_reconciles_without_revocation(monkeypatch):
    instance = object.__new__(desktop_host.DesktopHost)
    instance.controller = SimpleNamespace(start=Mock(), reconcile=AsyncMock(), off=AsyncMock())
    instance._switch_state = AsyncMock(side_effect=[None, True])
    waiting = asyncio.Event()
    parked = asyncio.Event()
    calls = []

    async def wait(_seconds):
        calls.append(1)
        if len(calls) == 1:
            return
        waiting.set()
        await finished(parked.wait(), "stop the recovery watcher")

    monkeypatch.setattr(desktop_host, "asyncio", SimpleNamespace(sleep=wait))
    task = asyncio.create_task(instance._watch_switch())
    try:
        await finished(waiting.wait(), "watcher reconciled and resumed watching")
        instance.controller.start.assert_called_once()
        instance.controller.reconcile.assert_awaited_once()
        instance.controller.off.assert_not_awaited()
    finally:
        task.cancel()
        await finished(asyncio.gather(task, return_exceptions=True), "release watcher")


@pytest.mark.asyncio
@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="native root approval is Linux-only"
)
async def test_desktop_share_and_revoke_emit_one_secret_free_permission_event(
    host,
    store,
    enrolled,
    tmp_path,
    audited,
    monkeypatch,
):
    monkeypatch.setattr(host.controller, "start", lambda: None)
    monkeypatch.setattr(host.controller, "reconcile", AsyncMock())
    root = tmp_path / "project"
    root.mkdir()
    await finished(desktop_helpers._hello(host), "open host")
    described = await finished(desktop_helpers._describe(host), "describe consent")
    audited.clear()
    reply = await finished(
        desktop_helpers._share(host, consent=described["consent"], root=root), "share folder"
    )
    assert reply["ok"], reply
    assert [e["operation"] for e in audited] == ["connected_computer_share"]
    assert audited[0]["caller"] == "desktop-host"
    grant = store.active()[0]
    audited.clear()
    monkeypatch.setattr(host.controller, "_kick_drain", lambda: None)
    await finished(
        host.handle({"id": 3, "op": "revoke", "grant_id": grant.grant_id}), "revoke local share"
    )
    assert [e["operation"] for e in audited] == ["connected_computer_local_revoke"]
    assert audited[0]["caller"] == "desktop-host"
    assert "cred-from-ssh" not in json.dumps(audited)
    assert desktop_helpers.PEER_KEY not in json.dumps(audited)


def test_cli_enroll_and_revoke_each_emit_one_permission_event(tmp_path, monkeypatch, audited):
    from kiro_crew import gateway_identity
    from kiro_crew.connected_computers import flag as preview
    from kiro_crew.connected_computers import vault_doc

    remote = SecretVault(tmp_path / "remote")
    monkeypatch.setattr(vault_doc, "open_vault", lambda: remote)
    monkeypatch.setattr(gateway_identity, "gateway_id", lambda **_kw: "gateway")
    monkeypatch.setattr(preview, "preview_on", lambda: True)
    monkeypatch.setattr(cli.getpass, "getuser", lambda: "owner")
    monkeypatch.setattr(
        cli, "_read_stdin", lambda: {"base": "laptop", "fingerprint": "ab" * 32, "label": "Laptop"}
    )
    replies = []
    monkeypatch.setattr(cli, "_reply_on_channel", replies.append)
    assert cli._remote_enroll() == 0
    assert [e["operation"] for e in audited] == ["connected_computer_enroll"]
    assert audited[0]["caller"] == "cli"
    assert replies[0]["credential"] not in json.dumps(audited)
    assert replies[0]["peer_key"] not in json.dumps(audited)
    audited.clear()
    assert cli._remote_end(replies[0]["device_id"], remove=False) == 0
    assert [e["operation"] for e in audited] == ["connected_computer_revoke"]
    assert audited[0]["caller"] == "cli"


def test_local_audit_is_outside_compare_and_swap_retry(store, monkeypatch, audited):
    grant = store.add(helpers._grant())
    audited.clear()
    real_update = store._doc.update

    snapshot = json.loads(helpers._raw(store._doc._vault))

    def retry(mutate):
        mutate(snapshot)
        return real_update(mutate)

    monkeypatch.setattr(store._doc, "update", retry)
    with as_caller("cli"):
        store.revoke(grant.grant_id)
    assert [e["operation"] for e in audited] == ["connected_computer_local_revoke"]
    assert audited[0]["caller"] == "cli"


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["revoke", "remove"])
async def test_remote_end_keeps_authenticated_subject_without_duplicate(gw, monkeypatch, action):
    async def owner(request, operation):
        request["user"] = "authenticated-subject"
        return None

    monkeypatch.setattr(
        "kiro_crew.dashboard.handlers._shared.require_owner_dashboard_request", owner
    )
    record = await remote_helpers._enroll(gw, 1)
    status, _ = await remote_helpers._call(
        "POST", f"{remote_helpers.DEVICES}/{record.device_id}/{action}"
    )
    assert status == 200
    assert gw.audits == [
        {
            "caller": "authenticated-subject",
            "operation": f"connected_computer_{action}",
            "outcome": "ok",
            "source": "connected_computers",
            "resources": record.device_id,
        }
    ]


@pytest.mark.asyncio
async def test_audit_caller_is_scoped_and_crosses_worker_thread(audited):
    with as_caller("http-subject"):
        await finished(asyncio.to_thread(permission_changed, "local_off"), "audit off loop")
    permission_changed("local_off")
    assert [e["caller"] for e in audited] == ["http-subject", "connected_computers"]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["revoke", "off"])
async def test_local_http_mutation_keeps_request_subject(store, audited, monkeypatch, action):
    from aiohttp.test_utils import make_mocked_request

    from kiro_crew.connected_computers import controller as controller_mod
    from kiro_crew.connected_computers import local_routes

    grant = await asyncio.to_thread(store.add, helpers._grant())
    audited.clear()

    async def revoke(grant_id):
        return await asyncio.to_thread(store.revoke, grant_id)

    async def off():
        return await asyncio.to_thread(store.revoke_all)

    monkeypatch.setattr(local_routes, "_owner", AsyncMock(return_value=None))
    monkeypatch.setattr(
        controller_mod, "get_controller", lambda: SimpleNamespace(revoke=revoke, off=off)
    )
    request = make_mocked_request("POST", "/", match_info={"grant_id": grant.grant_id})
    request["user"] = "local-http-subject"
    handler = (
        local_routes.api_local_grant_revoke if action == "revoke" else local_routes.api_local_off
    )
    response = await finished(handler(request), "local HTTP permission mutation")
    assert response.status == 200
    assert [(event["caller"], event["operation"]) for event in audited] == [
        ("local-http-subject", f"connected_computer_local_{action}")
    ]
