"""Private controller application; deploy separately with exact workload-subject grants.

Composition requires a trusted, physically exclusive runtime driver. No shell or
model paths are accepted from callers. This factory does not configure IAM/network.
"""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from .llm_controller import ControllerLoadFailed, ControllerUnavailable


class ActivationCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    environment: str = Field(min_length=1, max_length=32, pattern=r"^[a-z][a-z0-9_-]*$")
    fence: int = Field(strict=True, gt=0, le=2147483647)
    transition_id: UUID
    profile_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    registry_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


def create_controller_app(controller, *, audience, caller_subjects, verify_token=None):
    if not audience or not audience.startswith("https://"):
        raise ValueError("Exact private controller audience required")
    if verify_token is None:
        from google.auth.transport.requests import Request
        from google.oauth2.id_token import verify_oauth2_token

        def verify_token(token):
            return verify_oauth2_token(token, Request(), audience=audience)

    security = HTTPBearer(auto_error=False)

    def authorized(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    ):
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(401, "Controller authentication required")
        try:
            claims = verify_token(credentials.credentials)
        except Exception:
            raise HTTPException(401, "Controller authentication failed") from None
        if claims.get("sub") not in caller_subjects:
            raise HTTPException(403, "Controller caller not authorized")

    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(authorized)]
    )

    @app.get("/internal/llm/status")
    def status():
        try:
            return controller.inspect()
        except Exception:
            raise HTTPException(503, "Controller unavailable") from None

    @app.post("/internal/llm/activate")
    def activate(command: ActivationCommand):
        try:
            return controller.apply(
                command.environment,
                command.fence,
                str(command.transition_id),
                command.profile_id,
                command.registry_hash,
            )
        except ControllerLoadFailed:
            return JSONResponse(
                status_code=503, content={"error": "model_load_failed", "stopped": True}
            )
        except (ControllerUnavailable, ValueError, KeyError):
            raise HTTPException(503, "Controller unavailable") from None

    return app
