"""Deployment commands go through the selected fork's local configuration."""

import argparse
import json
import os
import subprocess
import sys

import requests

from .configure import CONFIG, MODAL, ROOT, Deployment, run


def check_api(cfg):
    # Do not send a parent key before verifying the platform account and URL.
    if cfg.provider == "cloudru":
        from .evolution import Control

        client = Control(cfg.name)
        service = client.service()
        if client.validate(service, cfg) != cfg.host or service["status"] != "running":
            raise SystemExit("Не подтверждены ревизия и адрес Cloud.ru")
    else:
        import modal

        deployed = modal.Function.from_name(
            cfg.name, "api", environment_name=cfg.environment
        ).get_web_url()
        if not deployed or deployed.rstrip("/") + "/api/v1" != cfg.api:
            raise SystemExit("Адрес развёртывания не подтверждён. Проверьте SLOVIK_HOST.")
    response = requests.get(
        cfg.api + "/health", headers={"Origin": cfg.origin}, timeout=65, allow_redirects=False
    )
    if (
        response.status_code != 200
        or response.headers.get("access-control-allow-origin") != cfg.origin
        or not response.json().get("ok")
    ):
        raise SystemExit(
            f"API или CORS не прошли проверку. HTTP {response.status_code} для {cfg.origin}"
        )
    print("Проверены HTTPS и CORS", cfg.api, flush=True)


def build():
    env = os.environ.copy()
    if CONFIG.is_file():
        env = Deployment.read().env()
    else:
        env.setdefault("SLOVIK_API", "http://127.0.0.1:8196/api/v1")
        env.setdefault("SLOVIK_BASE", "/slovik/")
        print("Сборка без .env.deploy. Публикация в GitHub Pages отключена.", flush=True)
    subprocess.run(["npm", "--prefix", "web", "run", "build"], cwd=ROOT, env=env, check=True)
    if CONFIG.is_file():
        from .pages import assets

        print("Проверено файлов", len(assets(Deployment.read())))


def ready(cfg):
    cfg.check_identity()
    os.environ.update(cfg.variables())
    if (cfg.folder / "recovery.json").is_file() and not cfg.folder.is_symlink():
        return
    raise SystemExit(
        f"Нет ключей этой установки в local/{cfg.name}. Для новой семьи выполните make init. Для существующей восстановите recovery.json."
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["init", "resume", "deploy", "verify", "health", "backup", "build", "live", "clock"],
    )
    args = parser.parse_args()
    if args.action == "build":
        build()
        return
    os.umask(0o077)
    cfg = Deployment.read()
    if args.action == "clock":
        if cfg.provider != "cloudru":
            raise SystemExit("Для GitHub Actions требуется проверенный сервер Cloud.ru")
        from .evolution import install_clock

        install_clock(cfg)
        return
    if cfg.provider == "cloudru":
        from .evolution import manage

        if args.action in {"init", "resume", "backup", "deploy"}:
            manage(cfg, args.action)
            if args.action == "deploy":
                check_api(cfg)
            return
        check_api(cfg)
        if args.action == "health":
            subprocess.run([sys.executable, "-m", "ops.health"], cwd=ROOT, env=cfg.env(), check=True)
        elif args.action == "live":
            subprocess.run(["node", "tests/live.mjs"], cwd=ROOT / "web", env=cfg.env(), check=True)
        return
    if args.action in {"init", "resume"}:
        cfg.check_identity()
        live = json.loads(run([MODAL, "app", "list", "--json"], env=cfg.env()))
        if any(a["description"] == cfg.name and a["state"] != "stopped" for a in live):
            raise SystemExit(
                "Уже есть приложение с этим именем. Не инициализируйте рабочую базу повторно."
            )
        command = [sys.executable, "-m", "ops.modal_setup", "--name", cfg.name]
        if args.action == "resume":
            command.append("--resume")
        subprocess.run(command, env=cfg.env(), cwd=ROOT, check=True)
        return
    ready(cfg)
    if args.action == "backup":
        subprocess.run(
            [sys.executable, "-m", "ops.vault", "--name", cfg.name, "export"],
            env=cfg.env(),
            cwd=ROOT,
            check=True,
        )
        return
    if args.action == "deploy":
        import modal

        vol = modal.Volume.from_name(cfg.name + "-vault", environment_name=cfg.environment)
        versions = [
            v.path for v in vol.listdir("/") if v.path.startswith("state-") and v.path.endswith(".enc")
        ]
        if not versions:
            raise SystemExit("Том пуст. Развёртывание остановлено.")
        from trainer.storage import unseal

        recovery = json.loads((cfg.folder / "recovery.json").read_text())
        # A configuration typo cannot replace an installation with different local keys.
        unseal(b"".join(vol.read_file(max(versions))), recovery["VAULT_KEY"])
        subprocess.run(
            [MODAL, "deploy", "--strategy", "recreate", "modal_app.py"],
            cwd=ROOT,
            env=cfg.env(),
            check=True,
        )
    check_api(cfg)
    if args.action == "health":
        subprocess.run([sys.executable, "-m", "ops.health"], cwd=ROOT, env=cfg.env(), check=True)
    if args.action == "live":
        subprocess.run(["node", "tests/live.mjs"], cwd=ROOT / "web", env=cfg.env(), check=True)


if __name__ == "__main__":
    main()
