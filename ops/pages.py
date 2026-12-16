"""Publish only the built, public PWA files. Never push the workspace or backup material."""

import argparse
import json
import re
import shutil
import urllib.parse

from .configure import BRANCH, ROOT, Deployment, check_repo, gh_info, run

SITE = ROOT / "local" / "pages"
DIST = ROOT / "web" / "dist"


def git(*args):
    return run(
        [
            "git",
            "-c",
            "credential.helper=",
            "-c",
            "credential.https://github.com.helper=!gh auth git-credential",
            *args,
        ],
        cwd=SITE,
    )


def assets(cfg):
    paths = {p.relative_to(DIST).as_posix(): p for p in DIST.rglob("*") if p.is_file()}
    required = {".nojekyll", "index.html", "config.json", "Nunito-LICENSE.txt", "third-party.txt"}
    for role in ["parent", "child"]:
        required.update(
            role + "/" + f
            for f in [
                "index.html",
                "update.html",
                "sw.js",
                "manifest.webmanifest",
                "icon-180.png",
                "icon-192.png",
                "icon-512.png",
                "maskable.png",
            ]
        )
    if required - set(paths):
        raise ValueError("Missing files in build: " + str(required - set(paths)))
    secrets = []
    for file in (ROOT / "local").glob("*/recovery.json"):
        secrets.extend(json.loads(file.read_text()).values())
    for file in (ROOT / "local").glob("*/parent-key.txt"):
        key = file.read_text().strip()
        secrets.extend([key, key.replace("-", "")])
    for name, path in paths.items():
        if name not in required and not re.fullmatch(
            r"assets/[a-zA-Z0-9_.-]+\.(?:js|css|woff2|svg)", name
        ):
            raise ValueError("Unexpected file " + name)
        if path.is_symlink() or path.resolve().parent not in {
            DIST.resolve(),
            (DIST / "assets").resolve(),
            (DIST / "child").resolve(),
            (DIST / "parent").resolve(),
        }:
            raise ValueError("Unexpected link")
        if path.suffix not in [".woff2", ".png"]:
            text = path.read_text()
            if any(secret in text for secret in secrets) or re.search(
                r"(?:ak-|as-|sd_|sh_)[A-Za-z0-9_-]{20,}|/Users/|BEGIN PRIVATE KEY|TRAINER_API_TOKEN\s*=|https?://(?:127\.0\.0\.1|localhost)",
                text,
            ):
                raise ValueError("Non-public configuration in " + name)
    endpoint = urllib.parse.urlparse(json.loads(paths["config.json"].read_text())["api"])
    if (
        endpoint.scheme != "https"
        or endpoint.path != "/api/v1"
        or endpoint.username
        or endpoint.query
        or endpoint.password
    ):
        raise ValueError("Build with a production HTTPS endpoint")
    if endpoint.geturl() != cfg.api:
        raise ValueError("Wrong API URL. Run make build.")
    for role in ("parent", "child"):
        worker = paths[f"{role}/sw.js"].read_text()
        html = paths[f"{role}/index.html"].read_text()
        if paths[f"{role}/update.html"].read_text() != html or (
            f'name="slovik-api" content="{cfg.api}"' not in html
        ):
            raise ValueError("Recovery page and application must use the same release and API")
        if f'"{cfg.base_path}{role}/"' not in worker or f'src="{cfg.base_path}assets/' not in html:
            raise ValueError("Wrong Pages path. Run make build.")
    return paths


def upload(cfg, files, identity):
    """gh-pages is an independent checkout, never a copy of the source repository."""
    remote = f"https://github.com/{cfg.repo}.git"
    if not SITE.exists():
        SITE.mkdir(mode=0o700, parents=True)
        git("init", "-b", BRANCH)
        git("remote", "add", "origin", remote)
    if git("remote", "get-url", "origin").lower() != remote.lower() or git("status", "--porcelain"):
        raise RuntimeError("Проверьте remote и незакоммиченные изменения в local/pages")
    if git("branch", "--show-current") != BRANCH:
        raise RuntimeError("Копия local/pages должна использовать только gh-pages")
    git("config", "user.name", identity["login"])
    git("config", "user.email", f"{identity['id']}+{identity['login']}@users.noreply.github.com")
    ref = f"refs/heads/{BRANCH}"
    before = git("ls-remote", "origin", ref).split()
    if before:
        git("fetch", "origin", BRANCH)
        if git("branch", "--list", BRANCH):
            git("merge", "--ff-only", "FETCH_HEAD")
        else:
            git("switch", "-C", BRANCH, "FETCH_HEAD")
    prev = set(git("ls-files").splitlines())
    unfamiliar = [
        n
        for n in prev - set(files)
        if not re.fullmatch(r"assets/[a-zA-Z0-9_.-]+\.(?:js|css|woff2|svg)", n)
    ]
    if unfamiliar:
        raise RuntimeError("В gh-pages есть файлы, не относящиеся к Словику: " + str(unfamiliar[:6]))
    if any(p.is_symlink() for name in files for p in ((SITE / name), (SITE / name).parent)):
        raise RuntimeError("В рабочей копии Pages найдена символическая ссылка")
    for old in prev - set(files):
        (SITE / old).unlink()
    for name, path in files.items():
        dest = SITE / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(path, dest)
    git("add", "--all")
    if set(git("ls-files").splitlines()) != set(files):
        raise RuntimeError("Distribution includes non-build files")
    if git("diff", "--cached", "--name-only"):
        git("commit", "-m", "Обновить приложения Словика")
    sha = git("rev-parse", "HEAD")
    if not before or before[0] != sha:
        git("push", "-u", "origin", BRANCH)
    if not git("ls-remote", "origin", ref).startswith(sha + "\t"):
        raise RuntimeError("Remote SHA mismatch")
    print("Published commit", sha, flush=True)
    return sha


def valid_source(info):
    source = info.get("source") or {}
    return source.get("branch") == BRANCH and source.get("path") == "/"


def release():
    cfg = Deployment.read()
    files = assets(cfg)
    print(f"Validated {len(files)} production assets", flush=True)
    check_repo(cfg.repo)
    path = f"repos/{cfg.repo}/pages"
    info = gh_info(path)
    if info and not valid_source(info):
        raise SystemExit("В этом репозитории уже есть другой источник Pages. Не перезаписываем его.")
    if info and info.get("cname"):
        raise SystemExit(
            "Для собственного CNAME проекта используйте ручную публикацию статической сборки."
        )
    identity = json.loads(run(["gh", "api", "user", "--jq", "{id,login}"]))
    sha = upload(cfg, files, identity)
    if not info:
        run(
            [
                "gh",
                "api",
                "--method",
                "POST",
                path,
                "-f",
                f"source[branch]={BRANCH}",
                "-f",
                "source[path]=/",
            ]
        )
        info = gh_info(path)
    if not info or not valid_source(info):
        raise RuntimeError("Настройка Pages не подтверждена. Проверьте источник gh-pages, путь /.")
    if not info.get("https_enforced"):
        run(["gh", "api", "--method", "PUT", path, "-F", "https_enforced=true"])
    latest = gh_info(path + "/builds/latest")
    if not latest or latest.get("commit") != sha or latest.get("status") == "errored":
        run(["gh", "api", "--method", "POST", path + "/builds"])
    print("GitHub Pages", cfg.frontend, "· Проверьте публикацию через make check-pages")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    if opts.check:
        print("Checked", len(assets(Deployment.read())), "assets")
    else:
        release()
