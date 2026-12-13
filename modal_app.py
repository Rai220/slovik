"""Deploy via ops/deploy.sh (always --strategy recreate). No writer other than api."""

import os
from urllib.parse import urlsplit

import modal

# These values come from the owner's local .env.deploy via ops.cloud.
# The deployment never guesses a URL for someone else's account.
NAME = os.environ["SLOVIK_NAME"]
ROUTING = os.environ["SLOVIK_REGION"]
HOST = os.environ["SLOVIK_HOST"]
FRONTEND = os.environ["SLOVIK_FRONTEND"]
SITE = urlsplit(FRONTEND)
ZONE = os.getenv("FAMILY_TIME_ZONE", "Europe/Moscow")
app = modal.App(NAME)
volume = modal.Volume.from_name(NAME + "-vault")
secret = modal.Secret.from_name(NAME + "-keys")
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install_from_requirements("requirements.txt")
    .add_local_dir("trainer", "/root/trainer", ignore=["**/__pycache__/**", "**/*.pyc"])
)
environment = {
    "TRAINER_ENV": "production",
    "ALLOWED_HOSTS": HOST + ("," + HOST.replace(".us-east.", ".") if ROUTING == "us-east" else ""),
    "FRONTEND_URL": FRONTEND,
    "ALLOWED_ORIGINS": f"{SITE.scheme}://{SITE.netloc}",
    "TRAINER_DATA": "/tmp/slovik-runtime",
    "FAMILY_TIME_ZONE": ZONE,
    "TRUST_PROXY": "1",
    "VAPID_SUBJECT": f"https://{SITE.hostname}",
    "SLOVIK_NAME": NAME,
    "SLOVIK_REGION": ROUTING,
    "SLOVIK_HOST": HOST,
    "SLOVIK_FRONTEND": FRONTEND,
}


@app.function(
    image=image,
    env=environment,
    secrets=[secret],
    volumes={"/vault": volume},
    max_containers=1,
    cpu=0.25,
    memory=512,
    scaledown_window=60,
    timeout=90,
    region="eu",
    routing_region=ROUTING,
)
# A slow handshake need not block an HTTP retry. All database access still
# passes through one serialized Store in the single API container.
@modal.concurrent(max_inputs=6)
@modal.asgi_app(label=NAME)
def api():
    from trainer.wsgi import modal_application

    return modal_application(volume, "/vault")


@app.function(
    image=image,
    env=environment,
    secrets=[secret],
    schedule=modal.Cron("* * * * *"),
    max_containers=1,
    cpu=0.125,
    memory=256,
    scaledown_window=2,
    timeout=60,
    region="eu",
)
def reminders():
    """Read schedule metadata only. All changes are routed through the single writer."""
    import hmac
    import json
    import time
    from datetime import datetime
    from zoneinfo import ZoneInfo

    import requests

    from trainer.timing import should_tick

    now = datetime.now(ZoneInfo(ZONE))
    schedule = json.loads(b"".join(volume.read_file("schedule.json")))
    if not should_tick(schedule, now):
        return
    ts = str(int(time.time()))
    sig = hmac.new(os.environ["TICK_AUTH"].encode(), ("tick." + ts).encode(), "sha256").hexdigest()
    response = requests.post(
        "https://" + HOST + "/internal/tick",
        headers={"X-Slovik-Tick": ts + "." + sig},
        json={},
        timeout=45,
        allow_redirects=False,
    )
    response.raise_for_status()
    return response.json()
