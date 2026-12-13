import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "trainer.settings")
application = get_wsgi_application()


def modal_worker(volume, mount):
    # Store imports ORM models. Load it only after the app registry is ready.
    from .modal_store import Store

    return Store(volume, mount, application)
