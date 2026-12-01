"""动作 API：CRUD + 执行 + 运行历史。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from ontic.api.deps import DbConn, TenantId
from ontic.domain import actions as actions_svc
from ontic.domain.actions import ActionType

router = APIRouter(tags=["actions"])


class ActionIn(BaseModel):
    name: str
    description: str = ""
    parameters: list[actions_svc.ActionParameter] = Field(default_factory=list)
    result_type: str = "none"
    implementation: str = "deterministic"
    validations: list[actions_svc.ActionValidation] = Field(default_factory=list)


class ExecuteIn(BaseModel):
    input: dict = Field(default_factory=dict)


@router.get("/ontology/action-types")
async def list_action_types(conn: DbConn, tenant_id: TenantId, status_: str | None = None):
    return {
        "action_types": [
            a.model_dump() for a in await actions_svc.list_action_types(conn, tenant_id, status_)
        ]
    }


@router.post("/ontology/action-types", status_code=status.HTTP_201_CREATED)
async def create_action_type(body: ActionIn, conn: DbConn, tenant_id: TenantId):
    action = ActionType(
        tenant_id=tenant_id, name=body.name, description=body.description,
        parameters=body.parameters, result_type=body.result_type,
        implementation=body.implementation, validations=body.validations,
    )
    await actions_svc.create_action_type(conn, action)
    return action.model_dump()


@router.delete("/ontology/action-types/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_action_type(name: str, conn: DbConn, tenant_id: TenantId):
    await actions_svc.delete_action_type(conn, tenant_id, name)


@router.post("/ontology/action-types/{name}/execute")
async def execute_action(name: str, body: ExecuteIn, conn: DbConn, tenant_id: TenantId):
    return await actions_svc.execute_action(conn, tenant_id, name, body.input)


@router.get("/action-runs")
async def list_action_runs(
    conn: DbConn, tenant_id: TenantId, action_name: str | None = None, status_: str | None = None
):
    return {"runs": await actions_svc.list_action_runs(conn, tenant_id, action_name, status_)}


@router.get("/action-runs/{run_id}")
async def get_action_run(run_id: str, conn: DbConn, tenant_id: TenantId):
    run = await actions_svc.get_action_run(conn, tenant_id, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
    return run
