"""Example weather MCP server — exposes two Streamable HTTP endpoints
for client-testing purposes:

  * /json/mcp  →  json_response=True   (plain JSON replies)
  * /sse/mcp   →  json_response=False  (SSE streaming replies)

Both endpoints share the exact same tools, resource template, and prompt.
Plus a /health endpoint for uptime checks.
"""
from __future__ import annotations

import json
import os
from contextlib import AsyncExitStack, asynccontextmanager

from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

import weather_client as wc

INSTRUCTIONS = (
    "Provides current conditions, forecasts, geocoding, and a synthesized "
    "severe-weather signal via the free Open-Meteo API."
)


def build_server(name: str, json_response: bool) -> FastMCP:
    mcp = FastMCP(
        name=name,
        instructions=INSTRUCTIONS,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        json_response=json_response,
    )

    @mcp.tool()
    async def search_locations(query: str) -> list[dict]:
        """Resolve a place name to candidate lat/lon results.

        Use this first if the user gives an ambiguous location like "Springfield".
        """
        return await wc.geocode(query, limit=5)

    @mcp.tool()
    async def get_current_weather(location: str) -> dict:
        """Get current temperature, humidity, wind, and condition code for a place."""
        return await wc.current_weather(location)

    @mcp.tool()
    async def get_forecast(location: str, days: int = 3) -> dict:
        """Get a daily forecast for a place. `days` is clamped to 1..16."""
        return await wc.forecast(location, days=days)

    @mcp.tool()
    async def get_severe_alerts(location: str) -> dict:
        """Return any severe-weather signals (heavy rain, extreme heat/cold) in the
        next two days. Returns an empty list if conditions look normal."""
        return await wc.severe_alerts(location)

    @mcp.resource("weather://briefing/{location}")
    async def briefing_resource(location: str) -> str:
        """A pre-built JSON briefing bundle for a location: current + 3-day + alerts."""
        bundle = {
            "current": await wc.current_weather(location),
            "forecast": await wc.forecast(location, days=3),
            "alerts": await wc.severe_alerts(location),
        }
        return json.dumps(bundle, indent=2)

    @mcp.prompt()
    def weather_briefing(location: str, audience: str = "general") -> str:
        """Generate a request for a tailored weather briefing for a location."""
        return (
            f"Please prepare a concise weather briefing for {location}. "
            f"Use the weather tools to gather current conditions, a 3-day forecast, "
            f"and any severe alerts. Tailor the tone for a {audience} audience and "
            f"highlight anything unusual."
        )

    return mcp


mcp_json = build_server("weather-example-json", json_response=True)
mcp_sse = build_server("weather-example-sse", json_response=False)

# Must call streamable_http_app() before accessing session_manager.
json_app = mcp_json.streamable_http_app()
sse_app = mcp_sse.streamable_http_app()


async def health(_):
    return JSONResponse({"status": "ok"})


@asynccontextmanager
async def lifespan(app):
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(mcp_json.session_manager.run())
        await stack.enter_async_context(mcp_sse.session_manager.run())
        yield


app = Starlette(
    routes=[
        Route("/health", health),
        Mount("/json", app=json_app),
        Mount("/sse", app=sse_app),
    ],
    lifespan=lifespan,
)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
    )
