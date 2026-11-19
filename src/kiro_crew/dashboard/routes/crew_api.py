"""Route registration for the Crew API (``/v1/``).

Owner tier (``/v1/crew/owner/*``): each route wraps the handler of an existing
``/api/*`` route with :func:`kiro_crew.dashboard.crew_api_owner.owner_route`. The
``/api/*`` twin stays registered for the clients that still call it.
``test/fixtures/crew_api_owner_openapi.json`` describes every Owner route registered
here, and ``test_crew_api_owner.py`` fails when a route and its description disagree.

Public tier: ``/v1/models``, served by its own handler behind the same ``owner_route``
gate while it serves the owner alone.
"""

from __future__ import annotations

from aiohttp import web

from kiro_crew.dashboard import handlers
from kiro_crew.dashboard.crew_api_models import api_models
from kiro_crew.dashboard.crew_api_owner import owner_route


def register(app: web.Application) -> None:
    """Register the Crew API routes on *app*."""
    # Literal paths: test_dashboard_route_table.py reads each slice's paths from source.
    # Twin of GET /api/members (routes/agents.py); the Bot prune gate holds both.
    app.router.add_get(
        "/v1/crew/owner/bots", owner_route(handlers.api_members, "crew_api.bots.list")
    )
    app.router.add_get("/v1/models", api_models)
