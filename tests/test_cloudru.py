"""Migration, persistence and scheduling with a disposable local bucket."""

import base64
import json
import secrets
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from conftest import WHEEL
from cryptography.exceptions import InvalidTag
from django.db import connection
from django.test import RequestFactory

from ops import configure, evolution
from ops.configure import Deployment
from trainer import push, storage
from trainer.cloudru_store import CloudStore, clock_token
from trainer.models import Attempt, Card
from trainer.revisions import ordered_states
from trainer.wsgi import application


@pytest.fixture
def archive(tmp_path, settings, monkeypatch, family):
    parent, first, _, pupil, _ = family
    parent.add([first], [WHEEL])
    q = pupil.question()
    vault = tmp_path / "private"
    vault.mkdir()
    key = secrets.token_urlsafe(32)
    settings.VAPID_FILE = tmp_path / "vapid.pem"
    monkeypatch.setenv("VAULT_KEY", key)
    monkeypatch.setenv("VAPID_BASE64", base64.b64encode(b"push key fixture").decode())
    monkeypatch.setenv("TICK_AUTH", "schedule-fixture")
    db = Path(connection.settings_dict["NAME"])
    connection.close()
    storage.safe_write(
        vault / "state-00000000000000000001-first.enc", storage.seal(storage.snapshot(db), key)
    )

    def answer(store):
        body = {"question_id": q["question_id"], "action": "answer", "answer": "wheel"}
        r = RequestFactory().post(
            "/api/v1/practice/answer", body, headers=pupil.headers, content_type="application/json"
        )
        status = []
        reply = store(r.environ, lambda code, headers: status.append(code))
        return int(status[0][:3]), json.loads(reply[0])

    return vault, answer


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("lost_ack", [False, True])
def test_writes_are_durable_before_acknowledgement(archive, monkeypatch, lost_ack):
    vault, answer = archive
    store = CloudStore(vault, application, live=True)
    real_publish = store.publish

    def interrupt(name, data):
        if lost_ack:
            real_publish(name, data)
        raise OSError("Storage timeout")

    monkeypatch.setattr(store, "publish", interrupt)
    assert answer(store)[0] == 503
    pending = store.pending
    assert store.failed
    assert answer(store)[0] == 503 and store.pending == pending
    monkeypatch.setattr(store, "publish", real_publish)
    code, result = answer(store)
    assert code == 200 and result["score"] == 1
    assert not store.failed and not store.pending
    assert len(store.states()) == 2
    assert all(f.read_bytes().startswith(storage.HEADER) for f in vault.iterdir())
    restart = CloudStore(vault, application, live=True)
    assert answer(restart) == (code, result)
    assert Attempt.objects.count() == 1 and Card.objects.get().score == 1
    assert len(list(vault.glob("backup-*.enc"))) == 1


@pytest.mark.django_db(transaction=True)
def test_no_empty_start_downgrade_or_second_writer(archive, monkeypatch):
    vault, answer = archive
    store = CloudStore(vault, application)
    blob = (vault / store.head).read_bytes()
    outside = vault / "state-00000000000000000002-other.enc"
    storage.safe_write(outside, blob)
    assert answer(store)[0] == 503
    assert len(store.states()) == 2 and outside.read_bytes() == blob
    with monkeypatch.context() as m:
        m.setenv("VAULT_KEY", secrets.token_urlsafe(32))
        with pytest.raises(InvalidTag):
            CloudStore(vault, application)
    outside.write_bytes(blob[:-1])
    with pytest.raises(InvalidTag):
        CloudStore(vault, application)
    for name in store.states():
        (vault / name).unlink()
    with pytest.raises(RuntimeError, match="empty start"):
        CloudStore(vault, application)
    with pytest.raises(RuntimeError, match="Concurrent"):
        ordered_states([store.head, store.head.replace("first", "second")])
    with pytest.raises(RuntimeError, match="Unexpected"):
        ordered_states(["state-not-a-revision.enc"])


@pytest.mark.django_db(transaction=True)
def test_isolated_clock_and_manual_check_are_side_effect_free(archive, monkeypatch):
    vault, _ = archive
    due = Mock(return_value={"sent": 0})
    monkeypatch.setattr(push, "send_due", due)
    request = {"REQUEST_METHOD": "POST", "HTTP_X_SLOVIK_CLOCK": clock_token("schedule-fixture")}
    trial = CloudStore(vault, application)
    assert json.loads(trial.tick(request)[1]) == {"probe": True}
    assert trial.tick({"REQUEST_METHOD": "POST"})[0].startswith("404")
    live = CloudStore(vault, application, live=True)
    assert live.tick({"REQUEST_METHOD": "POST"})[0].startswith("404")
    assert live.tick({**request, "REQUEST_METHOD": "GET"})[0].startswith("404")
    assert live.tick({**request, "HTTP_X_SLOVIK_CLOCK": "ф"})[0].startswith("404")
    assert json.loads(live.tick({**request, "HTTP_X_SLOVIK_CHECK": "1"})[1]) == {"probe": True}
    due.assert_not_called()
    assert json.loads(live.tick(request)[1]) == {"sent": 0}
    due.assert_called_once_with(live.flush, window=60)
    live.notifications = True
    live.deliver_activity()
    due.assert_called_with(live.flush, studied_only=True)


def test_install_cloud_default_and_host(tmp_path, monkeypatch):
    conf = tmp_path / ".env.deploy"
    monkeypatch.setattr(configure, "CONFIG", conf)
    monkeypatch.setattr(configure, "check_repo", lambda repo: True)
    monkeypatch.setattr(configure, "gh_info", lambda path: None)
    ctl = Mock()
    ctl.service.return_value = None
    ctl.api.return_value = {"isExist": False}
    monkeypatch.setattr(evolution, "Control", lambda name: ctl)
    monkeypatch.setattr(sys, "argv", ["configure", "--repo", "User/Study", "--name", "my-family"])
    configure.main()
    installation = Deployment.read()
    assert installation.provider == "cloudru"
    assert installation.frontend == "https://user.github.io/Study"
    assert installation.api == "https://my-family.containerapps.ru/api/v1"
    assert "MODAL" not in conf.read_text()
    assert conf.stat().st_mode & 0o077 == 0
    with pytest.raises(ValueError):
        replace(installation, host="other.containerapps.ru")


def test_verify_runtime_before_sending_private_data():
    site = Deployment.cloudru("User/Study", "test-app", "https://example.org/Study", "Europe/Moscow")
    c = object.__new__(evolution.Control)
    c.name, c.registry, c.project, c.bucket = site.name, "registry", "project", "private"
    c.config = {"tenant": "tenant"}
    pin = c.registry + ".cr.cloud.ru/api@sha256:" + "1" * 64
    template = c.template(site, pin, "production")
    template["volumes"][0]["volumeAttributes"]["tenantId"] = "tenant"
    assert len([x for x in template["containers"][0]["env"] if x.get("type") == "secret"]) == 4
    service = {
        "name": site.name,
        "projectId": c.project,
        "configuration": {"ingress": {"publicUri": site.host, "publiclyAccessible": True}},
        "template": template,
    }
    assert c.validate(service, site, pinned=pin) == site.host
    for change in [
        lambda s: s["template"]["scaling"].update(maxInstanceCount=2),
        lambda s: s["template"]["containers"][0]["env"].pop(),
        lambda s: s["template"]["volumes"][0]["volumeAttributes"].update(tenantId="other"),
        lambda s: s["configuration"]["ingress"].update(publicUri="other.containerapps.ru"),
        lambda s: s["configuration"].update(privileged=True),
        lambda s: s.update(projectId="wrong"),
    ]:
        wrong = deepcopy(service)
        change(wrong)
        with pytest.raises(RuntimeError):
            c.validate(wrong, site)
    with pytest.raises(RuntimeError):
        c.validate(service, site, prefix="probe")


def test_recover_to_empty_target_and_export_exact_version(tmp_path, monkeypatch):
    from ops import vault
    from ops.bootstrap import make

    source = tmp_path / "source"
    source.mkdir(mode=0o700)
    make("temporary", source)
    monkeypatch.setattr(configure, "ROOT", tmp_path)
    site = Deployment.cloudru("User/Study", "new-copy", "https://example.org/Study", "Europe/Moscow")
    owner = source / "parent-key.txt"
    keys = source / "recovery.json"
    backup = source / "initial.enc"
    wrong = tmp_path / "wrong"
    storage.safe_write(wrong, b"wrong key")
    with pytest.raises(ValueError, match="do not match"):
        vault.prepare_cloudru(site, backup, keys, wrong)
    assert not site.folder.exists()
    vault.prepare_cloudru(site, backup, keys, owner)
    for name in ["recovery.json", "parent-key.txt", "initial.enc"]:
        assert (site.folder / name).read_bytes() == (source / name).read_bytes()
        assert (site.folder / name).stat().st_mode & 0o077 == 0
    with pytest.raises(ValueError, match="empty destination"):
        vault.prepare_cloudru(site, backup, keys, owner)

    ctl = object.__new__(evolution.Control)
    ctl.name = site.name
    day = "backup-2026-04-15.enc"
    ctl.prefix_objects = Mock(return_value=["production/" + day])
    ctl.read = Mock(return_value=backup.read_bytes())
    dest = tmp_path / "checked.enc"
    settings = json.loads(keys.read_text())
    for name in ["probe/" + day, "../" + day, "unknown", "backup-2026-04-14.enc"]:
        with pytest.raises(ValueError):
            ctl.backup(version=name, destination=dest, keys=settings)
    ctl.read.assert_not_called()
    ctl.backup(version=day, destination=dest, keys=settings)
    assert dest.read_bytes() == backup.read_bytes()
    with pytest.raises(FileExistsError):
        ctl.backup(version=day, destination=dest, keys=settings)
    ctl.read.assert_called_with("production/" + day)


def test_scoped_schedule_secret_sent_only_to_requested_repo(monkeypatch):
    import subprocess

    site = Deployment.cloudru("User/Study", "test-app", "https://example.org/Study", "Europe/Moscow")
    ctl = Mock()
    ctl.service.return_value = {"status": "running"}
    ctl.validate.return_value = site.host
    monkeypatch.setattr(evolution, "Control", lambda name: ctl)
    check_repo = Mock()
    monkeypatch.setattr(configure, "check_repo", check_repo)
    key = secrets.token_urlsafe(42)
    monkeypatch.setattr(evolution, "recovery", lambda name: {"TICK_AUTH": key})
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    evolution.install_clock(site)
    check_repo.assert_called_once_with(site.repo)
    assert run.call_args.args[0] == ["gh", "secret", "set", "SLOVIK_CLOCK", "--repo", site.repo]
    assert key not in str(run.call_args)
    assert json.loads(run.call_args.kwargs["input"]) == {"host": site.host, "token": clock_token(key)}
    ctl.service.return_value = {"status": "publishing"}
    with pytest.raises(RuntimeError):
        evolution.install_clock(site)
    assert run.call_count == 1
