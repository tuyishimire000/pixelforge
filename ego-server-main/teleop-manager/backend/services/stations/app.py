"""Stations service sub-application."""
from fastapi import FastAPI

from core.middleware.exception_handlers import register_domain_handlers
from services.stations.routes import router, ws_router

app = FastAPI()
register_domain_handlers(app)


@app.get("/health")
async def health():
    return {"status": "ok"}


app.include_router(router)
app.include_router(ws_router)
