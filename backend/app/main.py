from fastapi import FastAPI

from app.module_runs.router import router as runs_router

app = FastAPI()
app.include_router(runs_router)
