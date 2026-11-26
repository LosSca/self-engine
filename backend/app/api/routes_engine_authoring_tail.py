"""The /api/v1 route that does not belong to any of the four groups.

`GET /agents` was interleaved with campaign routes in the original single
module, and the published route table still has it there. `GET /local-model`
also started here, but a second copy in routes_engine_authoring_body shadowed
this one; it now lives only in the body module.
"""
from __future__ import annotations

from fastapi import APIRouter
from app.api.routes_engine_authoring import AgentRoleView, AgentRolesResponse
from app.engines.agent_router import AGENT_ROLES, load_agent_configs


router_tail = APIRouter()



@router_tail.get("/agents", response_model=AgentRolesResponse)
def list_agent_roles():
    """Which model answers each agent role.

    Read-only and key-free: this is what the debug panel shows so an author can
    confirm that a role is routed where they think it is. Secrets never appear
    here; an unconfigured role simply inherits the primary model.
    """
    configs = load_agent_configs()
    roles = [configs[role] for role in AGENT_ROLES if role in configs]
    return AgentRolesResponse(
        roles=[
            AgentRoleView(
                role=config.role,
                enabled=config.enabled,
                configured=config.configured,
                provider=(config.provider.value if config.provider else ""),
                model=config.model,
                timeout=config.timeout,
                max_tokens=config.max_tokens or 0,
                temperature=config.temperature,
                reasoning_effort=config.reasoning_effort,
            )
            for config in roles
        ],
        note="AGENTS_<ROLE>_PROVIDER / AGENTS_<ROLE>_MODEL configure a role; unset inherits the primary model.",
    )
