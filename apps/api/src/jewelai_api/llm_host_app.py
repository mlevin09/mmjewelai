"""Executable private controller/inference composition for the existing Linux host.

Run separate uvicorn factories `create_host_controller` and `create_host_inference`
with TLS on distinct private origins. Both MUST share the host manifest/ledger.
The caller receives only profile/fence operations, never shell or model paths.
No startup activation, cloud provisioning or credential creation occurs here.
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .conversation_profiles import _unique_object
from .llm_controller import HttpsRuntimeController, ManagedRuntimeController
from .llm_controller_app import create_controller_app
from .llm_host import SystemdRuntimeDriver


def host_token_verifier(audience):
    """Use an operator-mounted Google PEM certificate bundle on the offline VM.

    Signature, issuer, audience and token time checks remain mandatory. A missing
    or rotated key fails closed; the guest never needs outbound certificate fetches.
    The bundle is provisioned through the same trusted host configuration channel.
    """
    from google.auth import jwt

    certs = json.loads(Path(os.environ["LLM_GOOGLE_CERTS_FILE"]).read_text())
    if not isinstance(certs, dict) or not certs:
        raise ValueError("Google signing certificate bundle required")

    def verify(token):
        claims = jwt.decode(token, certs=certs, audience=audience)
        if claims.get("iss") not in {"accounts.google.com", "https://accounts.google.com"}:
            raise ValueError("Invalid workload issuer")
        return claims

    return verify


def workload_authorizer(audience, subjects, verify_token=None):
    # Validate exact private origin and nonempty immutable workload grants at startup.
    HttpsRuntimeController(audience, audience, client=object())
    if (
        type(subjects) not in (list, tuple, set)
        or not 1 <= len(subjects) <= 32
        or any(not isinstance(s, str) or not s.isascii() or not s.isdecimal() for s in subjects)
    ):
        raise ValueError("Explicit immutable workload subjects required")
    if verify_token is None:
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2.id_token import verify_oauth2_token

        def verify_token(token):
            transport = GoogleRequest()

            def bounded(*args, **kwargs):
                kwargs["timeout"] = 5
                return transport(*args, **kwargs)

            return verify_oauth2_token(token, bounded, audience=audience)

    bearer = HTTPBearer(auto_error=False)

    def authorized(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(401, "Runtime authentication required")
        try:
            claims = verify_token(credentials.credentials)
        except Exception:
            raise HTTPException(401, "Runtime authentication failed") from None
        if claims.get("aud") != audience or claims.get("sub") not in subjects:
            raise HTTPException(403, "Runtime caller not authorized")

    return authorized


def create_inference_app(controller, *, audience, caller_subjects, verify_token=None):
    authorize = workload_authorizer(audience, caller_subjects, verify_token)
    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(authorize)]
    )

    @app.get("/health")
    def health():
        try:
            # A physically running but unselected/uncommitted worker is unavailable.
            with controller.exclusive():
                previous = json.loads(controller.path.read_text())
                if (
                    not previous.get("complete")
                    or not previous.get("profile_id")
                    or controller.inspect() != previous.get("result")
                ):
                    raise ValueError
            return {"status": "ok"}
        except Exception:
            raise HTTPException(503, "Runtime unavailable") from None

    @app.post("/v1/chat/completions")
    async def infer(request: Request):
        try:
            # Bound both body bytes and read time before the one physical slot lock.
            body = bytearray()
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    body.extend(chunk)
                    if len(body) > 131072:
                        raise HTTPException(413, "Request too large")
            payload = json.loads(body, object_pairs_hook=_unique_object)
            headers = request.headers
            binding = dict(
                environment=headers["X-JewelAI-Environment"],
                fence=int(headers["X-JewelAI-Fence"]),
                profile_id=headers["X-JewelAI-Profile"],
                registry_hash=headers["X-JewelAI-Registry"],
            )
            result = await asyncio.to_thread(controller.infer, binding, payload)
            return Response(result, media_type="application/json")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(503, "Runtime unavailable") from None

    return app


def _compose():
    # File paths are host environment configuration, never accepted over HTTP.
    raw = os.environ["ST01_CONVERSATION_PROFILES_JSON"]
    manifest = json.loads(
        Path(os.environ["LLM_HOST_MANIFEST"]).read_text(), object_pairs_hook=_unique_object
    )
    controller = ManagedRuntimeController(
        raw, None, os.environ["LLM_HOST_LEDGER"], environment=os.environ["LLM_ENVIRONMENT"]
    )
    controller.driver = SystemdRuntimeDriver(controller.registry, manifest)
    origin = os.environ["LLM_INFERENCE_ORIGIN"]
    control_origin = os.environ["LLM_CONTROLLER_ENDPOINT"]
    HttpsRuntimeController(origin, origin, client=object())
    HttpsRuntimeController(control_origin, control_origin, client=object())
    if origin == control_origin:
        raise ValueError("Controller and inference require separate TLS audiences")
    for config, _ in controller.registry.values():
        if (
            config.endpoint != origin + "/v1/chat/completions"
            or config.auth_mode != "google_id_token"
            or config.audience != origin
            or config.timeout_seconds > 20
        ):
            raise ValueError("Host profiles must use the private authenticated bounded gateway")
    return controller


def create_host_controller():
    controller = _compose()
    audience = os.environ["LLM_CONTROLLER_ENDPOINT"]
    subjects = json.loads(os.environ["LLM_CONTROLLER_CALLER_SUBJECTS_JSON"])
    # Reuse the existing controller routes and exact Google audience verification.
    workload_authorizer(audience, subjects)  # Validate host configuration before serving.
    return create_controller_app(
        controller,
        audience=audience,
        caller_subjects=subjects,
        verify_token=host_token_verifier(audience),
    )


def create_host_inference():
    return create_inference_app(
        _compose(),
        audience=os.environ["LLM_INFERENCE_ORIGIN"],
        caller_subjects=json.loads(os.environ["LLM_INFERENCE_CALLER_SUBJECTS_JSON"]),
        verify_token=host_token_verifier(os.environ["LLM_INFERENCE_ORIGIN"]),
    )


def main():
    """TLS-only launcher: python -m jewelai_api.llm_host_app controller|inference."""
    import sys

    import uvicorn

    if len(sys.argv) != 2 or sys.argv[1] not in {"controller", "inference"}:
        raise SystemExit("Expected controller or inference")
    mode = sys.argv[1]
    origin = os.environ[
        "LLM_CONTROLLER_ENDPOINT" if mode == "controller" else "LLM_INFERENCE_ORIGIN"
    ]
    HttpsRuntimeController(origin, origin, client=object())
    url = urlsplit(origin)
    uvicorn.run(
        f"jewelai_api.llm_host_app:create_host_{mode}",
        factory=True,
        host=url.hostname,
        port=url.port or 443,
        workers=1,
        access_log=False,
        ssl_certfile=os.environ["LLM_HOST_TLS_CERT"],
        ssl_keyfile=os.environ["LLM_HOST_TLS_KEY"],
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
