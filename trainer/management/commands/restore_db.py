from django.conf import settings
from django.core.management.base import BaseCommand

from trainer.storage import restore, snapshot


class Command(BaseCommand):
    help = "Восстановить в пустую базу. Для работающей установки сначала укажите новый TRAINER_DATA."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, **opts):
        restore(snapshot(opts["path"]), settings.DATABASES["default"]["NAME"])
        self.stdout.write("Восстановлено")
