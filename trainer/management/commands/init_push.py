from django.conf import settings
from django.core.management.base import BaseCommand

from trainer.push import generate, public_key


class Command(BaseCommand):
    help = "Создать ключ VAPID один раз. Не меняет существующие подписки."

    def handle(self, *args, **opts):
        if not settings.VAPID_FILE.exists():
            generate(settings.VAPID_FILE)
        if public_key():
            self.stdout.write("Web Push настроен")
