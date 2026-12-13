from workers import asgi

from api_app import app

Default = asgi.entrypoint(app)
