"""Authenticated, asynchronous API surface designed for ChatGPT Actions."""
import asyncio
import secrets
import uuid
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from backend.models.schemas import ExecutionRequest
from backend.api.simulations import validate_config
from backend.services.simulation_runner import run_simulation_simple
from backend.api.templates import TEMPLATES

router = APIRouter(prefix="/api/gpt", tags=["chatgpt-actions"])
_runs: dict[str, dict[str, Any]] = {}
_run_tasks: dict[str, asyncio.Task] = {}
_MAX_CONCURRENT_RUNS = 1  # The upstream runner shares process-global simulation state.


async def require_gpt_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")):
    """Require a separately configured secret for all GPT Action endpoints."""
    expected = os.getenv("CONCORDIA_GPT_API_KEY", "")
    if not expected:
        raise HTTPException(status_code=503, detail="GPT Actions API is not configured")
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid API key")
    return True


class StartSimulationResponse(BaseModel):
    run_id: str
    status: str
    status_url: str
    message: str


async def _execute(run_id: str, request: ExecutionRequest) -> None:
    record = _runs[run_id]
    record["status"] = "running"
    record["started_at"] = datetime.now(timezone.utc).isoformat()
    try:
        # The upstream runner performs blocking provider and engine work despite
        # being declared async. Keep it off the FastAPI event loop so status
        # polling remains responsive while a simulation is running.
        result = await asyncio.to_thread(
            lambda: asyncio.run(run_simulation_simple(
                request.config,
                request.llm_settings,
            ))
        )
        from bs4 import BeautifulSoup
        html = result.get("results", "") if isinstance(result, dict) else str(result)
        narrative = BeautifulSoup(html, "html.parser").get_text(separator="\\n", strip=True)
        record["result"] = {
            "completed": result.get("completed", True) if isinstance(result, dict) else True,
            "cancelled": result.get("cancelled", False) if isinstance(result, dict) else False,
            "message": result.get("message", "Simulation completed") if isinstance(result, dict) else "Simulation completed",
            "log_filename": result.get("log_filename") if isinstance(result, dict) else None,
            "narrative": narrative[:18000],
            "truncated": len(narrative) > 18000,
        }
        record["status"] = "completed"
    except asyncio.CancelledError:
        record["status"] = "cancelled"
        raise
    except Exception as exc:
        # Do not expose tracebacks, environment values, or provider credentials.
        record["status"] = "failed"
        record["error"] = f"{type(exc).__name__}: simulation execution failed; inspect server logs."
    finally:
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        _run_tasks.pop(run_id, None)


@router.get(
    "/templates",
    dependencies=[Depends(require_gpt_api_key)],
    summary="List available simulation templates",
)
async def list_templates():
    """Return concise template metadata to help GPT select a valid scenario scaffold."""
    return {
        "templates": [
            {
                "id": slug,
                "name": template.get("name", slug),
                "description": template.get("description", ""),
                "prefab_type": template.get("prefab_type", ""),
                "agent_count": len(template.get("config", {}).get("agents", [])),
                "max_steps": template.get("config", {}).get("max_steps", 0),
                "premise": template.get("config", {}).get("premise", "")[:1200],
            }
            for slug, template in TEMPLATES.items()
        ]
    }


@router.get(
    "/templates/{template_id}",
    dependencies=[Depends(require_gpt_api_key)],
    summary="Get a complete simulation template configuration",
)
async def get_template(template_id: str):
    """Return a deep copy of a known template configuration for customization."""
    import copy
    template = TEMPLATES.get(template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Unknown template id. Call GET /api/gpt/templates first.")
    return {
        "id": template_id,
        "name": template.get("name", template_id),
        "description": template.get("description", ""),
        "config": copy.deepcopy(template.get("config", {})),
    }


@router.post(
    "/simulations",
    response_model=StartSimulationResponse,
    dependencies=[Depends(require_gpt_api_key)],
    summary="Start a multi-agent Concordia simulation",
)
async def start_simulation(request: ExecutionRequest):
    """Validate and enqueue a simulation; poll the returned status_url for results."""
    if len(request.config.agents) > 20:
        raise HTTPException(status_code=400, detail="At most 20 agents are allowed per GPT Action run.")
    if request.config.max_steps > 100:
        raise HTTPException(status_code=400, detail="At most 100 steps are allowed per GPT Action run.")
    active = sum(1 for r in _runs.values() if r["status"] in {"queued", "running"})
    if active >= _MAX_CONCURRENT_RUNS:
        raise HTTPException(status_code=429, detail="Simulation capacity is busy; retry after an active run finishes.")

    if request.gm_llm_settings is not None:
        raise HTTPException(status_code=400, detail="Separate Game Master LLM settings are not supported by this GPT endpoint yet; use llm_settings for all agents and the Game Master.")

    validation = await validate_config(request.config)
    if not validation.valid:
        raise HTTPException(status_code=400, detail={"errors": validation.errors, "warnings": validation.warnings})

    run_id = str(uuid.uuid4())
    _runs[run_id] = {
        "run_id": run_id,
        "status": "queued",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "warnings": validation.warnings,
    }
    _run_tasks[run_id] = asyncio.create_task(_execute(run_id, request))
    return StartSimulationResponse(
        run_id=run_id,
        status="queued",
        status_url=f"/api/gpt/simulations/{run_id}",
        message="Simulation accepted. Poll status_url until status is completed or failed.",
    )


@router.get(
    "/simulations/{run_id}",
    dependencies=[Depends(require_gpt_api_key)],
    summary="Get simulation status and completed results",
)
async def get_simulation(run_id: str):
    record = _runs.get(run_id)
    if not record:
        raise HTTPException(status_code=404, detail="Run not found. Runs are held in memory and are lost on server restart.")
    return record


@router.get(
    "/health",
    summary="Check whether the ChatGPT Actions API is online",
)
async def gpt_health():
    return {"status": "ok", "service": "concordia-chatgpt-actions"}
