from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.database import init_db, async_session
from app.api import auth, projects, quotas, mappings, agent, equipment_mappings, material_mappings, settings, budget_entries, budget_materials, budget_equipment, equipment_config, integration_workload, preview
from app.seed import seed_equipment_mappings, seed_material_mappings


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    async with async_session() as db:
        await seed_equipment_mappings(db)
        await seed_material_mappings(db)
    yield


app = FastAPI(title="通信工程概预算定额匹配系统", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(quotas.router)
app.include_router(mappings.router)
app.include_router(equipment_mappings.router)
app.include_router(material_mappings.router)
app.include_router(agent.router)
app.include_router(preview.router)
app.include_router(settings.router, prefix="/api/settings")
app.include_router(budget_entries.router)
app.include_router(budget_materials.router)
app.include_router(budget_equipment.router)
app.include_router(equipment_config.router)
app.include_router(integration_workload.router)


@app.get("/api/health")
async def health():
    return {"status": "ok"}
