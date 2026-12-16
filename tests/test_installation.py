"""A second family must be able to install from a fork without using the first family's credentials."""

import subprocess
import sys
from dataclasses import replace

import pytest

from ops import configure, pages
from ops.configure import Deployment, active, from_origin, frontend_for, modal_host


@pytest.fixture
def site():
    return Deployment(
        "Learning-Family/WordLab",
        "slovik",
        "personal",
        "learning",
        "main",
        "eu-west",
        "learning--slovik.eu-west.modal.run",
        "https://learning-family.github.io/WordLab",
        "Europe/Moscow",
    )


def test_fork_defaults_custom_domain_and_identity():
    repo = "Learning-Family/WordLab"
    for remote in [
        "https://github.com/" + repo + ".git",
        "git@github.com:" + repo + ".git",
        "ssh://git@github.com/" + repo,
    ]:
        assert from_origin(remote) == repo
    with pytest.raises(ValueError):
        from_origin("https://github.com.example.org/" + repo)
    assert frontend_for(repo) == "https://learning-family.github.io/WordLab"
    assert frontend_for(repo, account_domain="study.example.org") == "https://study.example.org/WordLab"
    assert (
        frontend_for(repo, site_url="http://study.example.org/WordLab/")
        == "https://study.example.org/WordLab"
    )
    assert frontend_for("Reader/reader.github.io") == "https://reader.github.io"
    assert active([{"name": "a", "active": "False"}, {"name": "b", "active": "True"}])["name"] == "b"
    assert (
        modal_host("Learning", "lab", "practice", "eu-west")
        == "learning-lab--practice.eu-west.modal.run"
    )


def test_dry_run_config_never_writes_keys_and_is_not_replaced(tmp_path, site, monkeypatch):
    f = tmp_path / ".env.deploy"
    monkeypatch.setenv("MODAL_TOKEN_SECRET", "fake-local-secret")
    site.write(f)
    assert "fake-local-secret" not in f.read_text()
    assert f.stat().st_mode & 0o077 == 0
    assert site == Deployment.read(f)
    assert site.env()["SLOVIK_API"] == "https://learning--slovik.eu-west.modal.run/api/v1"
    assert site.env()["SLOVIK_BASE"] == "/WordLab/"
    assert site.origin == "https://learning-family.github.io"
    with pytest.raises(FileExistsError):
        replace(site, name="different").write(f)
    with pytest.raises(SystemExit):
        Deployment.read(tmp_path / "not-found")
    for edit in [
        {"name": "../root"},
        {"repo": "wrong"},
        {"frontend": "https://host.invalid/../../a"},
        {"frontend": "http://host.invalid"},
        {"host": "bad.example.org"},
        {"host": "some.modal.run/slug"},
    ]:
        with pytest.raises(ValueError):
            replace(site, **edit)


def test_configure_auto_fork_and_workspace(tmp_path, site, monkeypatch):
    conf = tmp_path / ".env.deploy"
    monkeypatch.setattr(configure, "CONFIG", conf)
    monkeypatch.setattr(configure, "run", lambda argv: "https://github.com/" + site.repo + ".git")

    def fake_gh(path):
        if path.endswith("/pages"):
            return None
        return {"full_name": site.repo, "permissions": {"admin": True}, "default_branch": "main"}

    monkeypatch.setattr(configure, "gh_info", fake_gh)
    monkeypatch.setattr(configure, "modal_identity", lambda *a: ("personal", "learning", "main", ""))
    monkeypatch.setattr(sys, "argv", ["configure", "--provider", "modal"])
    configure.main()
    assert Deployment.read() == site


def test_distribution_branch_never_writes_main(tmp_path, site, monkeypatch):
    # Use a disposable local bare repository for both the initial publication and a clean update.
    dest = tmp_path / "remote.git"

    def git(*args, cwd=None):
        return subprocess.check_output(["git", *args], cwd=cwd or tmp_path, text=True).strip()

    git("init", "--bare", "-b", "main", str(dest))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    main = tmp_path / "main"
    git("clone", str(dest), str(main))
    (main / "README.md").write_text("Private source fixture")
    git("add", "README.md", cwd=main)
    git(
        "-c",
        "user.name=Operator",
        "-c",
        "user.email=dev@example.org",
        "commit",
        "-m",
        "source",
        cwd=main,
    )
    git("push", "origin", "main", cwd=main)
    previous = git("rev-parse", "HEAD", cwd=main)
    raw = pages.git

    def local(*args):
        if args[0] in ("ls-remote", "push", "fetch"):
            args = tuple(str(dest) if a == "origin" else a for a in args)
        return raw(*args)

    monkeypatch.setattr(pages, "git", local)
    f = tmp_path / "app.js"
    f.write_text("one")
    identity = {"login": "reader", "id": 1234}
    dist = {"assets/js.js": f}
    monkeypatch.setattr(pages, "SITE", tmp_path / "pages")
    first = pages.upload(site, dist, identity)
    assert first == pages.upload(site, dist, identity)
    f.write_text("two")
    second = pages.upload(site, dist, identity)
    assert first != second
    monkeypatch.setattr(pages, "SITE", tmp_path / "new-checkout")
    assert pages.upload(site, dist, identity) == second
    assert git("rev-parse", "main", cwd=dest) == previous
    assert git("ls-tree", "-r", "--name-only", "gh-pages", cwd=dest) == "assets/js.js"
    assert git("show", "gh-pages:assets/js.js", cwd=dest) == "two"
    assert not pages.valid_source({"source": {"branch": "main", "path": "/"}})
    assert pages.valid_source({"source": {"branch": "gh-pages", "path": "/"}})
