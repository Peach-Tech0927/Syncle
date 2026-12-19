from datetime import UTC, datetime

from workers import asgi

from api_app import app
from scheduled import run_scheduled


class Default(asgi.entrypoint(app)):
    async def scheduled(self, controller, env=None, ctx=None):
        scheduled_at = datetime.fromtimestamp(controller.scheduledTime / 1000, tz=UTC)
        await run_scheduled(self.env, scheduled_at)
