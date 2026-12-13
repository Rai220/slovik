import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from trainer.push import send_due


class Command(BaseCommand):
    help = "Проверить напоминания сейчас или раз в минуту в локальном Compose."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")

    def handle(self, *args, **opts):
        while True:
            close_old_connections()
            report = send_due()
            if not opts["loop"] or any(report.values()):
                self.stdout.write(str(report))
            if not opts["loop"]:
                return
            time.sleep(60)
