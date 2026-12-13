from django.conf import settings
from django.core.management.base import BaseCommand

from trainer.storage import restore, snapshot


class Command(BaseCommand):
    help = "Согласованная резервная копия SQLite. Проверяет целостность, не затирает файлы."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, **opts):
        restore(snapshot(settings.DATABASES["default"]["NAME"]), opts["path"])
        self.stdout.write("Копия проверена")
