"""Dataset analytics service sub-application."""
from fastapi import FastAPI

from core.middleware.exception_handlers import register_domain_handlers
from services.dataset_analytics.routes import router

app = FastAPI()
register_domain_handlers(app)


@app.get("/health")
async def health():
    return {"status": "ok"}


app.include_router(router)
