import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "trainer.settings")
application = get_wsgi_application()


def modal_worker(volume, mount):
    # Store imports ORM models. Load it only after the app registry is ready.
    from .modal_store import Store

    return Store(volume, mount, application)


def modal_application(volume, mount):
    from .channel import application as bridge

    return bridge(modal_worker(volume, mount))


def local_application():
    """Exercise both production transports against a disposable local database."""
    from .channel import application as bridge

    return bridge(application)


def cloud_application():
    """Cloud.ru mounts an object bucket, not a POSIX database filesystem."""
    from .cloudru_store import CloudStore

    return CloudStore.from_environment(application).asgi()
