"""Restore and migrate SQLite synchronously before starting the ASGI event loop."""

import os

import uvicorn


def main():
    os.umask(0o077)
    from .wsgi import cloud_application

    uvicorn.run(
        cloud_application(),
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8080")),
        workers=1,
        ws="websockets-sansio",
        access_log=False,
        proxy_headers=False,
        timeout_graceful_shutdown=55,
    )


if __name__ == "__main__":
    main()
