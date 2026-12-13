import os
from pathlib import Path

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from trainer.models import Device, Family
from trainer.security import code_text, parent_digest, revoke


class Command(BaseCommand):
    help = "Создать ключ родителя в закрытом локальном файле. Смена только через --rotate."

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True)
        parser.add_argument("--rotate", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        if Family.objects.exists() and not opts["rotate"]:
            raise CommandError("Родитель уже создан")
        path = Path(opts["output"]).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        secret = code_text(24)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write("-".join(secret[i : i + 4] for i in range(0, len(secret), 4)) + "\n")
        Family.objects.update_or_create(
            id=1, defaults={"password": make_password(secret), "key_digest": parent_digest(secret)}
        )
        revoke(Device.objects.filter(child=None, family_id=1))
        self.stdout.write("Ключ родителя сохранён в " + str(path))
