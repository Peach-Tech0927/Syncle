from workers import asgi

from api_app import app
from scheduled import run_scheduled


class Default(asgi.entrypoint(app)):
    async def scheduled(self, controller, env=None, ctx=None):
        await run_scheduled(self.env)
