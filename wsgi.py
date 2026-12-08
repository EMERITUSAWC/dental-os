import os

from dental_os import create_app

# Production entry point (gunicorn wsgi:app). Refuse to start on a key the app made for itself:
# that file is meant for local development only. Set SECRET_KEY in the server's settings file.
if not os.environ.get("SECRET_KEY") and os.environ.get("DENTAL_OS_ALLOW_DEV_KEY") != "1":
    raise RuntimeError("SECRET_KEY is not set. Set it to a long random value in the server settings "
                       "(see deploy/dental-os.env.example). For a local trial only, set DENTAL_OS_ALLOW_DEV_KEY=1.")

app = create_app()
