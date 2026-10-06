"""WSGI entrypoint: `gunicorn wsgi:app` or `flask --app wsgi run`."""
from platform_app import create_app

app = create_app()

if __name__ == "__main__":
    import os
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5055)))
