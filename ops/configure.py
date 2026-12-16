"""Configure GitHub Pages and the active backend without storing credentials in Git."""

import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values

from trainer.storage import safe_write

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".env.deploy"
MODAL = ROOT / ".venv" / "bin" / "modal"
BRANCH = "gh-pages"
APP_PATTERN = r"[a-z][a-z0-9-]{1,33}[a-z0-9]"
REPO_PATTERN = r"[a-zA-Z0-9][a-zA-Z0-9-]*/[a-zA-Z0-9._-]+"
HOST_PATTERN = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"


def run(args, cwd=ROOT, env=None):
    return subprocess.check_output(args, cwd=cwd, env=env, text=True).strip()


def valid_repo(repo):
    if not re.fullmatch(REPO_PATTERN, repo) or repo.split("/")[1] in {".", ".."}:
        raise ValueError("Укажите репозиторий GitHub в формате owner/repository")
    return repo


def from_origin(remote):
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([^/]+/[^/]+)",
        remote.rstrip("/"),
    )
    if not match:
        raise ValueError("Не найден origin на github.com. Укажите свой --repo owner/repository")
    return valid_repo(match[1].removesuffix(".git"))


def frontend_for(repo, site_url=None, account_domain=None):
    owner, slug = valid_repo(repo).split("/")
    host = owner.lower() + ".github.io"
    if site_url:
        return "https://" + urlsplit(site_url).netloc + urlsplit(site_url).path.rstrip("/")
    suffix = "" if slug.lower() == host else "/" + slug
    return "https://" + (account_domain or host) + suffix


def gh_info(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        if "HTTP 404" in r.stderr:
            return None
        raise SystemExit("Не удалось прочитать " + path + ". Проверьте gh auth status и доступ к Pages.")
    return json.loads(r.stdout)


def check_repo(repo):
    info = gh_info("repos/" + valid_repo(repo))
    if not info or info.get("full_name", "").lower() != repo.lower():
        raise ValueError("Проверьте имя своего форка и доступ к нему")
    perm = info.get("permissions", {})
    if not (perm.get("admin") or perm.get("maintain")):
        raise ValueError(
            "Нужны права управления Pages в вашем форке. Проверьте git remote get-url origin."
        )
    if info.get("default_branch") == BRANCH:
        raise ValueError("Ветка исходников должна отличаться от gh-pages")
    return info


def active(rows, name=None):
    def selected(item):
        if name:
            return item["name"] == name
        return str(item.get("active")).lower() == "true"

    result = [item for item in rows if selected(item)]
    if len(result) != 1:
        raise ValueError("Проверьте профиль и окружение Modal. Используйте --profile и --environment.")
    return result[0]


def modal_identity(profile=None, environment=None):
    profiles = json.loads(run([MODAL, "profile", "list", "--json"]))
    account = active(profiles, profile)
    environments = json.loads(
        run([MODAL, "environment", "list", "--json", "--profile", account["name"]])
    )
    selected = active(environments, environment)
    return account["name"], account["workspace"], selected["name"], selected["web_suffix"] or ""


def modal_host(workspace, suffix, app, region):
    slug = workspace.lower() + ("-" + suffix.lower() if suffix else "")
    label = f"{slug}--{app}"
    if len(label) > 63:
        raise ValueError("Выберите более короткое имя приложения Modal")
    return label + "." + region + ".modal.run"


@dataclass(frozen=True)
class Deployment:
    repo: str
    name: str
    profile: str
    workspace: str
    environment: str
    region: str
    host: str
    frontend: str
    timezone: str
    provider: str = "modal"

    def __post_init__(self):
        valid_repo(self.repo)
        if not re.fullmatch(APP_PATTERN, self.name):
            raise ValueError("Имя приложения — 3–35 строчных латинских букв, цифр и дефисов")
        if self.provider == "cloudru":
            if self.region != "ru-central-1" or self.host != self.name + ".containerapps.ru":
                raise ValueError("Ожидается адрес своего приложения Cloud.ru Container Apps")
        elif self.provider == "modal":
            if self.region not in {"us-east", "eu-west", "us-west", "ap-south"}:
                raise ValueError("Неизвестный регион маршрутизации Modal")
            if not re.fullmatch(HOST_PATTERN, self.host) or not self.host.endswith(".modal.run"):
                raise ValueError("Ожидается hostname функции на modal.run без схемы и пути")
        else:
            raise ValueError("Неизвестный провайдер")
        front = urlsplit(self.frontend)
        if (
            not re.fullmatch(HOST_PATTERN, front.netloc)
            or front.scheme != "https"
            or front.query
            or front.fragment
            or not re.fullmatch(r"(/[A-Za-z0-9._-]+)*", front.path)
            or any(s in (".", "..") for s in front.path.split("/"))
        ):
            raise ValueError("Укажите HTTPS-адрес Pages без параметров и завершающего /")
        for field in [self.profile, self.workspace, self.environment, self.timezone]:
            if not field or not re.fullmatch(r"[a-zA-Z0-9_@.+/-]+", field):
                raise ValueError("Некорректная настройка Modal или часового пояса")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as err:
            raise ValueError("Неизвестный часовой пояс") from err

    @property
    def origin(self):
        return "https://" + urlsplit(self.frontend).netloc

    @property
    def base_path(self):
        return urlsplit(self.frontend).path + "/"

    @property
    def api(self):
        return "https://" + self.host + "/api/v1"

    @property
    def folder(self):
        return ROOT / "local" / self.name

    @classmethod
    def cloudru(cls, repo, name, frontend, timezone):
        return cls(
            repo,
            name,
            "cloudru",
            "cloudru",
            "production",
            "ru-central-1",
            name + ".containerapps.ru",
            frontend,
            timezone,
            "cloudru",
        )

    def variables(self):
        if self.provider == "cloudru":
            return {
                "SLOVIK_PROVIDER": "cloudru",
                "SLOVIK_REPO": self.repo,
                "SLOVIK_NAME": self.name,
                "SLOVIK_HOST": self.host,
                "SLOVIK_FRONTEND": self.frontend,
                "FAMILY_TIME_ZONE": self.timezone,
            }
        return {
            "SLOVIK_REPO": self.repo,
            "SLOVIK_NAME": self.name,
            "MODAL_PROFILE": self.profile,
            "SLOVIK_WORKSPACE": self.workspace,
            "MODAL_ENVIRONMENT": self.environment,
            "SLOVIK_REGION": self.region,
            "SLOVIK_HOST": self.host,
            "SLOVIK_FRONTEND": self.frontend,
            "FAMILY_TIME_ZONE": self.timezone,
        }

    def env(self):
        env = {**os.environ, **self.variables(), "SLOVIK_API": self.api, "SLOVIK_BASE": self.base_path}
        env.pop("SLOVIK_DIST", None)
        return env

    def write(self, path=None):
        target = path or CONFIG
        safe_write(target, ("".join(k + "=" + v + "\n" for k, v in self.variables().items())).encode())

    def check_identity(self):
        if self.provider == "cloudru":
            from .evolution import Control

            ctl = Control(self.name)
            ctl.validate(ctl.service(), self)
            return
        profile, workspace, env, _ = modal_identity(self.profile, self.environment)
        if (profile, workspace, env) != (self.profile, self.workspace, self.environment):
            raise ValueError("Профиль Modal относится к другому рабочему пространству")

    @classmethod
    def read(cls, path=None):
        target = path or CONFIG
        if not target.is_file():
            raise SystemExit("Сначала выполните make configure для своего форка и облачного проекта")
        data = dotenv_values(target, interpolate=False)
        try:
            if data.get("SLOVIK_PROVIDER", "modal") == "cloudru":
                cfg = cls.cloudru(
                    data["SLOVIK_REPO"],
                    data["SLOVIK_NAME"],
                    data["SLOVIK_FRONTEND"],
                    data["FAMILY_TIME_ZONE"],
                )
                if cfg.host != data["SLOVIK_HOST"]:
                    raise ValueError("Хост не совпал с именем сервиса Container Apps")
                return cfg
            if data.get("SLOVIK_PROVIDER", "modal") != "modal":
                raise ValueError("Неизвестный провайдер")
            return cls(
                *(
                    data[k]
                    for k in [
                        "SLOVIK_REPO",
                        "SLOVIK_NAME",
                        "MODAL_PROFILE",
                        "SLOVIK_WORKSPACE",
                        "MODAL_ENVIRONMENT",
                        "SLOVIK_REGION",
                        "SLOVIK_HOST",
                        "SLOVIK_FRONTEND",
                        "FAMILY_TIME_ZONE",
                    ]
                )
            )
        except KeyError as exc:
            raise SystemExit("Проверьте .env.deploy. Отсутствует " + str(exc)) from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo")
    parser.add_argument("--provider", choices=("cloudru", "modal"), default="cloudru")
    parser.add_argument("--project", help="Cloud.ru project UUID")
    parser.add_argument("--tenant", help="Object Storage tenant UUID")
    parser.add_argument("--credentials", type=Path, help="Private operator env file")
    parser.add_argument("--profile")
    parser.add_argument("--environment")
    parser.add_argument("--frontend")
    parser.add_argument("--name", default="slovik")
    parser.add_argument("--region", default="eu-west")
    parser.add_argument("--timezone", default="Europe/Moscow")
    parser.add_argument("--host", help="Фактический hostname функции без https://")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if args.show or CONFIG.exists():
        config = Deployment.read()
        print("Используется существующий .env.deploy. Файл не изменён.")
    else:
        repo = (
            valid_repo(args.repo)
            if args.repo
            else from_origin(run(["git", "remote", "get-url", "origin"]))
        )
        check_repo(repo)
        owner = repo.split("/")[0]
        pages = gh_info(f"repos/{repo}/pages")
        if pages and pages.get("source", {}).get("branch") != BRANCH and not args.frontend:
            raise ValueError("В этом репозитории уже есть другой сайт Pages. Используйте чистый форк.")
        if args.frontend:
            frontend = args.frontend.rstrip("/")
        elif pages and pages.get("html_url"):
            frontend = frontend_for(repo, pages["html_url"])
        else:
            owner_site = gh_info(f"repos/{owner}/{owner.lower()}.github.io/pages") or {}
            frontend = frontend_for(repo, account_domain=owner_site.get("cname"))
        if args.provider == "cloudru":
            from .evolution import CONTAINERS, Control, configure_local

            config = Deployment.cloudru(repo, args.name, frontend, args.timezone)
            if args.project or args.credentials:
                if not args.project or not args.credentials:
                    parser.error("Specify --project and --credentials together")
                configure_local(config.name, args.project, args.tenant, args.credentials)
            ctl = Control(config.name)
            if (
                ctl.service()
                or ctl.api("POST", CONTAINERS + ":check_name", {"name": config.name})["isExist"]
            ):
                raise ValueError(
                    "Имя уже занято. Для существующего сервиса восстановите его конфигурацию."
                )
        else:
            profile, workspace, env, suffix = modal_identity(args.profile, args.environment)
            host = args.host or modal_host(workspace, suffix, args.name, args.region)
            config = Deployment(
                repo, args.name, profile, workspace, env, args.region, host, frontend, args.timezone
            )
        config.write()
        print("Создан локальный .env.deploy. В облаке ничего не создано.")
    print("GitHub", config.repo, "· Pages", config.frontend)
    if config.provider == "cloudru":
        print("Cloud.ru Container Apps", config.name, "·", config.api)
    else:
        print("Modal", config.workspace, "·", config.environment, "·", config.name, "·", config.api)
    print("Время семьи", config.timezone)


if __name__ == "__main__":
    main()
