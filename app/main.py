from fastapi import FastAPI

from app.webhooks.github import router as github_router

app = FastAPI(title="Autonomous GitHub PR Reviewer")
app.include_router(github_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
