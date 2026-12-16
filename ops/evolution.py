"""Operator-side Cloud.ru Evolution API. Credentials never enter the application image."""

import base64
import hmac
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import UUID

import requests

from trainer import storage

from .configure import APP_PATTERN, ROOT

CONTAINERS = "https://containers.api.cloud.ru/v2/containers"
REGISTRIES = "https://ar.api.cloud.ru/v1/registries"
SECRETS = "https://secretmanager.api.cloud.ru/v2"
S3 = "https://s3.cloud.ru"
IMAGE = "localhost/slovik-family:cloud"
KEY_NAMES = {
    "DJANGO_SECRET_KEY": "signing",
    "VAULT_KEY": "vault-key",
    "VAPID_BASE64": "webpush",
    "TICK_AUTH": "clock",
}


def private_file(path):
    path = Path(path).expanduser()
    if (
        not path.is_file()
        or path.is_symlink()
        or path.stat().st_mode & 0o077
        or path.stat().st_uid != os.getuid()
    ):
        raise PermissionError(f"Expected a private file owned by the operator (0600): {path}")
    return path


def settings(name):
    if not re.fullmatch(APP_PATTERN, name):
        raise ValueError("Invalid application name")
    file = private_file(Path.home() / ".config" / name / "cloud.json")
    data = json.loads(file.read_text())
    if data["name"] != name or any(
        not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", data[k]) for k in ("registry", "bucket")
    ):
        raise ValueError("Invalid Cloud.ru resource names")
    for field in ("tenant", "project"):
        UUID(data[field])
    return data


def credentials(config):
    file = private_file(config["credentials"])
    env = dict(
        line.strip().split("=", 1)
        for line in file.read_text().splitlines()
        if line.startswith("CLOUDRU_") and "=" in line
    )
    if env.get("CLOUDRU_TENANT_ID", config["tenant"]) != config["tenant"]:
        raise ValueError("Object Storage tenant mismatch")
    return env["CLOUDRU_KEY_ID"], env["CLOUDRU_SECRET"]


def request(method, url, *, headers=None, data=None, params=None, missing=False):
    r = requests.request(
        method, url, headers=headers, json=data, params=params, timeout=(12, 55), allow_redirects=False
    )
    if missing and r.status_code == 404:
        return None
    if r.status_code not in (200, 201, 202, 204):
        # Provider messages can echo a credential or container configuration.
        raise RuntimeError(f"{method} {url} returned HTTP {r.status_code}")
    return r.json() if r.content else {}


def authenticate(config):
    key, secret = credentials(config)
    data = request(
        "POST", "https://iam.api.cloud.ru/api/v1/auth/token", data={"keyId": key, "secret": secret}
    )
    return {"Authorization": "Bearer " + data["access_token"]}


def bucket_client(config):
    import boto3
    from botocore.config import Config

    key, secret = credentials(config)
    return boto3.client(
        "s3",
        endpoint_url=S3,
        region_name="ru-central-1",
        aws_access_key_id=f"{config['tenant']}:{key}",
        aws_secret_access_key=secret,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            connect_timeout=10,
            read_timeout=60,
            retries={"total_max_attempts": 3},
        ),
    )


def recovery(name):
    return json.loads(private_file(ROOT / "local" / name / "recovery.json").read_text())


class Control:
    def __init__(self, name):
        self.config = settings(name)
        self.name = name
        self.project = self.config["project"]
        self.bucket = self.config["bucket"]
        self.registry = self.config["registry"]
        self.headers = authenticate(self.config)
        self.s3 = bucket_client(self.config)
        self.owned_project()

    def owned_project(self):
        found = request("GET", "https://organization.api.cloud.ru/v3/projects", headers=self.headers)
        if not any(
            self.project in (p.get("id"), p.get("project_id"), p.get("projectId"))
            for p in found["projects"]
        ):
            raise RuntimeError("Selected project is not available to this key")

    def api(self, method, base, body=None, *, missing=False, **params):
        project = {"projectId": self.project}
        return request(
            method,
            base,
            headers=self.headers,
            params={**project, **params},
            data=None if body is None else {**body, **project},
            missing=missing,
        )

    def service(self):
        return self.api("GET", f"{CONTAINERS}/{self.name}", missing=True)

    def registry_info(self):
        token = ""
        while True:
            data = self.api("GET", REGISTRIES, pageSize=100, **({"pageToken": token} if token else {}))
            for entry in data["registries"]:
                if entry["name"] == self.registry:
                    if (
                        entry["isPublic"]
                        or entry["registryType"] != "DOCKER"
                        or entry["tariff"] != "BASIC"
                    ):
                        raise RuntimeError("Expected a private BASIC Docker registry")
                    return entry
            token = data.get("nextPageToken")
            if not token:
                return None

    def prepare_registry(self):
        if self.registry_info() is None:
            self.api(
                "POST",
                REGISTRIES,
                {
                    "name": self.registry,
                    "isPublic": False,
                    "registryType": "DOCKER",
                    "tariff": "BASIC",
                    "registryMode": "REGISTRY_MODE_LOCAL",
                },
            )
        for _ in range(45):
            current = self.registry_info()
            if current and current["status"] == "ACTIVE":
                print("Private BASIC registry ready", flush=True)
                return
            if current and current["status"] == "ERROR":
                raise RuntimeError("Registry creation failed")
            time.sleep(3)
        raise TimeoutError("Waiting for the registry")

    def prepare_bucket(self):
        if not any(row["Name"] == self.bucket for row in self.s3.list_buckets()["Buckets"]):
            self.s3.create_bucket(Bucket=self.bucket)
        self.s3.head_bucket(Bucket=self.bucket)
        self.verify_bucket()
        print("Private object storage ready", flush=True)

    def verify_bucket(self):
        acl = self.s3.get_bucket_acl(Bucket=self.bucket)
        if any(
            "URI" in row["Grantee"] or row["Grantee"].get("Type") == "Group" for row in acl["Grants"]
        ):
            raise RuntimeError("Group ACLs are not allowed on this backup bucket")

    def secrets(self, create=False):
        keys = recovery(self.name)
        for var, suffix in KEY_NAMES.items():
            key = f"{self.name}-{suffix}"
            metadata = self.api("GET", f"{SECRETS}/secret/{key}", missing=True)
            if not metadata and create:
                self.api(
                    "POST",
                    f"{SECRETS}/secret",
                    {
                        "path": key,
                        "description": f"{self.name} · {var}",
                        "payload": base64.b64encode(keys[var].encode()).decode(),
                    },
                )
            stored = self.api("GET", f"{SECRETS}/version/{key}")
            if not hmac.compare_digest(base64.b64decode(stored["payload"]), keys[var].encode()):
                raise RuntimeError(f"The existing {var} does not match recovery. Stopping.")
        print("Secret references verified", len(KEY_NAMES), flush=True)

    def push_image(self):
        image = json.loads(subprocess.check_output(["podman", "image", "inspect", IMAGE]))[0]
        if image["Architecture"] != "amd64" or image["Config"]["User"] != "1000:1000":
            raise RuntimeError("Expected an unprivileged Linux amd64 image")
        registry = self.registry + ".cr.cloud.ru"
        tag = image["Id"].removeprefix("sha256:")[:16]
        target = registry + "/api:" + tag
        with tempfile.TemporaryDirectory() as directory:
            auth = Path(directory) / "auth.json"
            digest = Path(directory) / "digest"
            login = base64.b64encode(":".join(credentials(self.config)).encode()).decode()
            storage.safe_write(auth, json.dumps({"auths": {registry: {"auth": login}}}).encode())
            subprocess.run(
                [
                    "podman",
                    "push",
                    "--format",
                    "v2s2",
                    "--authfile",
                    auth,
                    "--digestfile",
                    digest,
                    IMAGE,
                    target,
                ],
                check=True,
            )
            sha = digest.read_text().strip()
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", sha):
            raise RuntimeError("Missing manifest digest")
        return target, registry + "/api@" + sha

    def prefix_objects(self, prefix):
        if prefix not in ("probe", "production"):
            raise ValueError("Invalid prefix")
        pages = self.s3.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=prefix + "/"
        )
        return sorted(obj["Key"] for pg in pages for obj in pg.get("Contents", []))

    def read(self, key):
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def put_once(self, key, blob):
        if key not in self.prefix_objects(key.split("/")[0]):
            self.s3.put_object(
                Bucket=self.bucket, Key=key, Body=blob, ContentType="application/octet-stream"
            )
        if self.read(key) != blob:
            raise RuntimeError("Cloud.ru object verification failed")

    def latest(self, prefix):
        from trainer.revisions import ordered_states

        files = [key.split("/", 1)[1] for key in self.prefix_objects(prefix)]
        name = ordered_states(files)[-1]
        return name, self.read(prefix + "/" + name)

    def backup(self, prefix="production", *, version=None, destination=None, keys=None):
        from datetime import UTC, datetime

        from trainer.revisions import DAILY, STATE

        from .vault import verify

        if version is None:
            name, blob = self.latest(prefix)
        else:
            name = version.removeprefix(prefix + "/")
            if not (DAILY.fullmatch(name) or STATE.fullmatch(name)):
                raise ValueError("Expected the filename of an encrypted state or daily backup")
            obj = prefix + "/" + name
            if obj not in self.prefix_objects(prefix):
                raise ValueError("Requested snapshot not found in this archive")
            blob = self.read(obj)
        verify(blob, keys if keys is not None else recovery(self.name))
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        dest = destination or ROOT / "local" / "backups" / f"{self.name}-{stamp}-cloudru-{prefix}-{name}"
        storage.safe_write(dest, blob)
        print(f"Verified {prefix} snapshot saved to {dest}")
        return dest

    def template(self, site, tag, prefix):
        if prefix not in ("probe", "production") or site.name != self.name:
            raise ValueError("Wrong archive or application")
        if not re.fullmatch(
            re.escape(self.registry) + r"\.cr\.cloud\.ru/api(?::[0-9a-f]{16}|@sha256:[0-9a-f]{64})", tag
        ):
            raise ValueError("Image must belong to the application registry")
        env = {
            "SLOVIK_ARCHIVE": prefix,
            "ALLOWED_HOSTS": self.name + ".containerapps.ru",
            "FRONTEND_URL": site.frontend,
            "ALLOWED_ORIGINS": site.origin,
            "FAMILY_TIME_ZONE": site.timezone,
            "VAPID_SUBJECT": site.origin,
        }
        return {
            "timeout": "60s",
            "idleTimeout": "30s",
            "protocol": "http_1",
            "scaling": {
                "minInstanceCount": 0,
                "maxInstanceCount": 1,
                "rule": {"type": "concurrency", "value": {"soft": 2, "hard": 4}},
            },
            "containers": [
                {
                    "name": "slovik-api",
                    "image": tag,
                    "resources": {"cpu": "0.5", "memory": "512Mi"},
                    "containerPort": 8080,
                    "env": [{"name": k, "value": v} for k, v in env.items()]
                    + [
                        {"name": key, "type": "secret", "value": self.name + "-" + suffix}
                        for key, suffix in KEY_NAMES.items()
                    ],
                    "volumeMounts": [{"name": "archive", "mountPath": "/vault", "readOnly": False}],
                }
            ],
            "volumes": [
                {"name": "archive", "type": "s3", "volumeAttributes": {"bucketName": self.bucket}}
            ],
        }

    def validate(self, service, site, prefix="production", pinned=None):
        if not service or service["name"] != self.name or service["projectId"] != self.project:
            raise RuntimeError("Container does not belong to the configured project")
        config = service["configuration"]
        ingress = config["ingress"]
        uri = ingress["publicUri"].removeprefix("https://").rstrip("/")
        if (
            uri != self.name + ".containerapps.ru"
            or config.get("autoDeployments", {}).get("enabled")
            or config.get("privileged")
            or config.get("ssh", {}).get("isEnabled")
            or not ingress["publiclyAccessible"]
            or ingress.get("accessSettings", {}).get("enableAuth")
        ):
            raise RuntimeError("Unexpected service ingress or security settings")
        template = service["template"]
        (container,) = template["containers"]
        (volume,) = template["volumes"]
        attrs = volume["volumeAttributes"]
        image = container["image"]
        if not re.fullmatch(
            re.escape(self.registry) + r"\.cr\.cloud\.ru/api@sha256:[0-9a-f]{64}", image
        ):
            raise RuntimeError("The live revision must resolve to an immutable image digest")
        if pinned and image != pinned:
            raise RuntimeError("Image change has not been confirmed")
        expected = self.template(site, image, prefix)
        env = {v["name"]: (v.get("type") or "", v.get("value")) for v in container["env"]}
        required = {
            v["name"]: (v.get("type") or "", v.get("value")) for v in expected["containers"][0]["env"]
        }
        if (
            env != required
            or len(container["env"]) != len(required)
            or volume.get("type") != "s3"
            or attrs.get("bucketName") != self.bucket
            or attrs.get("tenantId") != self.config["tenant"]
            or template["scaling"]["maxInstanceCount"] != 1
            or template["scaling"]["minInstanceCount"] != 0
            or container.get("volumeMounts") != expected["containers"][0]["volumeMounts"]
            or container["resources"] != expected["containers"][0]["resources"]
            or container["containerPort"] != 8080
            or container.get("command")
            or container.get("args")
            or template.get("initContainers")
            or template["idleTimeout"] != "30s"
            or template["timeout"] != expected["timeout"]
            or template["protocol"] != expected["protocol"]
        ):
            raise RuntimeError("Service template differs from the expected single writer")
        return uri

    def publish(self, site, tag, pinned, prefix, *, from_prefix=None):
        self.verify_bucket()
        self.secrets()
        if not self.registry_info():
            raise RuntimeError("Missing registry")
        from .vault import verify

        verify(self.latest(prefix)[1], recovery(self.name))
        template = self.template(site, tag, prefix)
        current = self.service()
        if not current:
            if from_prefix:
                raise RuntimeError("Existing service not found")
            config = {
                "ingress": {"publiclyAccessible": True, "accessSettings": {"enableAuth": False}},
                "autoDeployments": {"enabled": False},
            }
            self.api(
                "POST", CONTAINERS, {"name": self.name, "configuration": config, "template": template}
            )
        else:
            self.validate(current, site, from_prefix or prefix)
            if current["status"] != "running":
                raise RuntimeError("Service not running")
            if (
                current["template"]["containers"][0]["image"] == pinned
                and (from_prefix or prefix) == prefix
            ):
                return
            if from_prefix == "production" and prefix != "production":
                raise ValueError("Refusing to switch production to a test archive")
            self.backup(from_prefix or prefix)
            if self.service()["updatedAt"] != current["updatedAt"]:
                raise RuntimeError("Another deployment modified this service")
            self.api("PATCH", CONTAINERS + "/" + self.name, {"template": template})
        self.wait(site, prefix, pinned)

    def wait(self, site, prefix, pinned):
        prev = None
        for _ in range(80):
            time.sleep(6)
            current = self.service()
            status = current.get("status") if current else "wait"
            if status != prev:
                print("Container Apps", status, flush=True)
            prev = status
            if status in {"rejected", "error", "suspended_product"}:
                raise RuntimeError("Cloud.ru declined the deployment. Inspect system logs.")
            if status == "running" and current["template"]["containers"][0]["image"] == pinned:
                env = {v["name"]: v.get("value") for v in current["template"]["containers"][0]["env"]}
                if env.get("SLOVIK_ARCHIVE") != prefix:
                    continue
                host = self.validate(current, site, prefix, pinned)
                print("Verified active image", pinned.split("@")[-1], "host", host, flush=True)
                return
        raise TimeoutError("Check Cloud.ru service state before retrying")


def configure_local(name, project, tenant, credentials_file):
    """Write a local resource map only. No provider credentials go into .env.deploy."""
    import secrets

    if not re.fullmatch(APP_PATTERN, name):
        raise ValueError("Invalid name")
    UUID(project)
    cred = private_file(credentials_file)
    env = dict(
        row.strip().split("=", 1)
        for row in cred.read_text().splitlines()
        if row.startswith("CLOUDRU_") and "=" in row
    )
    tenant = tenant or env.get("CLOUDRU_TENANT_ID")
    if not tenant:
        raise ValueError("Specify the Object Storage tenant")
    UUID(tenant)
    suffix = secrets.token_hex(5)
    data = {
        "name": name,
        "project": project,
        "tenant": tenant,
        "credentials": str(cred.resolve()),
        "registry": f"{name}-{suffix}",
        "bucket": f"{name}-vault-{suffix}",
    }
    credentials(data)
    storage.safe_write(
        Path.home() / ".config" / name / "cloud.json", json.dumps(data, indent=2).encode()
    )


def install_clock(site, *, prefix="production"):
    """Pass a scoped trigger to GitHub over stdin, never a command argument."""
    import hashlib

    from .configure import check_repo

    c = Control(site.name)
    service = c.service()
    host = c.validate(service, site, prefix)
    if service["status"] != "running":
        raise RuntimeError("Expected an active service")
    c.secrets()
    check_repo(site.repo)
    key = recovery(site.name)["TICK_AUTH"]
    value = hmac.new(key.encode(), b"slovik-clock-v1", hashlib.sha256).hexdigest()
    # Bind to this project and transferred key. Do not accept arbitrary webhook targets.
    subprocess.run(
        ["gh", "secret", "set", "SLOVIK_CLOCK", "--repo", site.repo],
        input=json.dumps({"host": host, "token": value}),
        text=True,
        check=True,
    )
    print("Installed the private clock credential on", site.repo)


def manage(site, action):
    """Explicit Cloud.ru maintenance commands, including the initial empty installation."""
    c = Control(site.name)
    if action == "backup":
        c.backup()
        return
    if action in ("init", "resume"):
        from .bootstrap import make

        if c.service():
            raise RuntimeError("An existing container cannot be reinitialized")
        if action == "init":
            if site.folder.exists() and any(site.folder.iterdir()):
                raise RuntimeError("Use a fresh folder, never replace recovery files")
            if c.registry_info() or any(x["Name"] == c.bucket for x in c.s3.list_buckets()["Buckets"]):
                raise RuntimeError("Existing cloud resources. Check the operator configuration.")
            site.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            make(site.name, site.folder)
        from .vault import verify

        data = private_file(site.folder / "initial.enc").read_bytes()
        verify(data, recovery(site.name))
        c.prepare_registry()
        c.prepare_bucket()
        c.secrets(create=True)
        key = "production/state-00000000000000000000-initial.enc"
        if set(c.prefix_objects("production")) - {key}:
            raise RuntimeError("Cloud storage is not empty")
        c.put_once(key, data)
        return
    if action != "deploy":
        raise ValueError("Unexpected Cloud.ru operation")
    current = c.service()
    if current:
        c.validate(current, site)
    c.secrets()
    c.backup()
    subprocess.run(
        [
            "podman",
            "build",
            "--platform",
            "linux/amd64",
            "--format",
            "docker",
            "--file",
            "Containerfile.cloudru",
            "--tag",
            IMAGE,
            ".",
        ],
        cwd=ROOT,
        check=True,
    )
    tag, pinned = c.push_image()
    c.publish(site, tag, pinned, "production")
