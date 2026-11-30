import io
import os
from urllib.parse import urlsplit
from dataclasses import dataclass
from typing import Literal

import qrcode
import qrcode.image.svg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .control import Controller
from .settings import ROOT, Settings
from .workflow import Workflow


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InvitationKey(StrictModel):
    key: str = Field(min_length=32, max_length=100)


class Join(InvitationKey):
    name: str = Field(min_length=1, max_length=32)
    completed_scenarios: list[Literal['database_address', 'proxy_port', 'database_stopped']] = Field(default_factory=list, max_length=3)


class Login(StrictModel):
    password: str = Field(min_length=1, max_length=256)


class Admission(StrictModel):
    enabled: bool


class SessionLimits(StrictModel):
    turn_seconds: int = Field(ge=60, le=600, strict=True)
    idle_seconds: int = Field(ge=30, le=300, strict=True)


class Scenario(StrictModel):
    faults: list[str] = Field(max_length=3)


class Approve(StrictModel):
    proposal_id: str = Field(min_length=32, max_length=100)


class Confirmation(StrictModel):
    operation: str


class Confirmed(StrictModel):
    confirmation: str = Field(min_length=32, max_length=100)


class Mode(StrictModel):
    mode: str


@dataclass
class Applications:
    public: FastAPI
    admin: FastAPI
    tools: FastAPI
    monitor: FastAPI
    controller: Controller
    workflow: Workflow


def create_apps(settings=None, runtime=None, agent=None, *, production=False):
    settings = settings or Settings.environment()
    if production:
        from .runtime import create_runtime

        runtime = runtime or create_runtime(settings)
    control = Controller(settings, runtime, agent)
    from .policy import OpenShellPolicy, PolicyUnavailable

    control.policy_reader = OpenShellPolicy(settings.state_dir, sandbox=os.environ.get('SRE_SANDBOX', ''),
                                           gateway_port=os.environ.get('NEMOCLAW_GATEWAY_PORT', ''))
    if production:
        from .agent import HermesAgent

        control.agent = agent or HermesAgent(settings, control)
    workflow = Workflow(control)
    public = FastAPI(title="SRE guest", docs_url=None, redoc_url=None, openapi_url=None)
    admin = FastAPI(title="SRE presenter", docs_url=None, redoc_url=None, openapi_url=None)
    tools = FastAPI(title="SRE private tools", docs_url=None, redoc_url=None, openapi_url=None)
    monitor = FastAPI(title="SRE booth display", docs_url=None, redoc_url=None, openapi_url=None)

    for app in [public, admin, tools, monitor]:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))

        @app.middleware("http")
        async def boundary(request: Request, call_next):
            if request.method in ["POST", "PUT", "PATCH"]:
                if getattr(control, "closing", False):
                    return JSONResponse({"detail": "The booth is stopping."}, status_code=503)
                length = request.headers.get("content-length", "")
                if not length.isdigit():
                    return JSONResponse({"detail": "A bounded Content-Length is required."}, status_code=411)
                if int(length) > 16384:
                    return JSONResponse({"detail": "Request is too large."}, status_code=413)
            origin = request.headers.get("origin")
            if origin and origin not in settings.allowed_origins:
                return JSONResponse({"detail": "Origin is not permitted."}, status_code=403)
            response = await call_next(request)
            previews = " ".join(f"http://127.0.0.1:{18180 + n * 10}" for n in range(settings.lane_count))
            response.headers.update(
                {
                    "Cache-Control": "no-store",
                    "Referrer-Policy": "no-referrer",
                    "X-Content-Type-Options": "nosniff",
                    "Permissions-Policy": "camera=(self), microphone=(), geolocation=()" if request.app is public else "camera=(), microphone=(), geolocation=()",
                }
            )
            response.headers.setdefault(
                'Content-Security-Policy',
                "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
                + ("img-src 'self' data: blob:; media-src 'self' blob:; " if request.app is public else "img-src 'self' data:; ")
                + "connect-src 'self'; frame-src 'self' "
                + previews + "; frame-ancestors 'self'; base-uri 'none'; form-action 'self'",
            )
            return response

    motion_assets = ROOT / ".state/web-assets/gsap"
    for app in [public, admin, monitor]:
        if motion_assets.is_dir():
            app.mount("/assets/lib/gsap", StaticFiles(directory=motion_assets), name="motion-assets")
        app.mount("/assets", StaticFiles(directory=ROOT / "web/assets"), name="assets")

        @app.get('/favicon.ico', include_in_schema=False)
        async def favicon():
            return RedirectResponse('/assets/favicon.svg', status_code=307)

    @admin.get("/", response_class=HTMLResponse)
    async def admin_page():
        return (ROOT / "web/admin.html").read_text()

    @monitor.get("/", response_class=HTMLResponse)
    async def monitor_page():
        return (ROOT / "web/display.html").read_text()

    def set_cookie(response, name, value, max_age, *, local_presenter=False):
        response.set_cookie(
            name,
            value,
            httponly=True,
            secure=settings.secure_cookies and not local_presenter,
            samesite="strict",
            max_age=max_age,
            path="/",
        )

    def presenter(request, mutation=False):
        return control.admin(
            request.cookies.get("sre_presenter"),
            request.headers.get("x-csrf-token", "") if mutation else None,
        )

    def participant(request, active=False, mutation=False):
        return control.guest(
            request.cookies.get("sre_guest"),
            request.headers.get("x-csrf-token", "") if mutation else None,
            active,
        )

    @admin.middleware('http')
    async def protect_remote_monitor(request, call_next):
        if request.url.path == '/monitor' or request.url.path.startswith('/monitor/'):
            try:
                presenter(request)
            except HTTPException as error:
                if request.url.path in {'/monitor', '/monitor/'} and request.method == 'GET':
                    return RedirectResponse('/?view=monitor', status_code=303,
                                            headers={'Cache-Control': 'no-store'})
                return JSONResponse({'detail': error.detail}, status_code=error.status_code,
                                    headers={'Cache-Control': 'no-store'})
        return await call_next(request)

    @public.get("/", include_in_schema=False)
    async def participant_landing():
        return RedirectResponse('/join', status_code=307)

    @public.get("/join", response_class=HTMLResponse)
    async def join_page():
        file = ROOT / "web/join.html"
        return file.read_text() if file.exists() else "<!doctype html><title>Join Agentic SRE for Local AI</title>"

    @monitor.get("/api/display")
    async def display(request: Request):
        result = {**control.display(), "metrics": getattr(control, "metrics", {})}
        root = request.scope.get('root_path', '')
        if root:
            for lane in result['lanes']:
                if lane['preview_url']:
                    lane['preview_url'] = root + '/preview/' + lane['id'] + '/en/operations/network-equipment-maintenance'
        return result

    @monitor.get('/api/openshell-policy')
    async def openshell_policy():
        # The remote mount is protected by presenter auth; direct monitor stays loopback-only.
        # No browser parameter can select a command, gateway, revision, or another sandbox.
        try:
            return await control.policy_reader.read()
        except PolicyUnavailable as error:
            return JSONResponse({'status': 'unavailable', 'detail': str(error)}, status_code=503)

    @monitor.get('/preview/{lane_id}/{path:path}')
    async def preview(lane_id: str, path: str, request: Request):
        workflow.lane(lane_id)
        if not control.runtime or not hasattr(control.runtime, 'base_url'):
            raise HTTPException(503, 'The application preview is not connected.')
        from .preview import portal_preview

        prefix = request.scope.get('root_path', '') + '/preview/' + lane_id
        return await portal_preview(control.runtime.base_url(lane_id), path, prefix)

    @monitor.get("/api/qr/{lane_id}.svg")
    async def qr(lane_id: str):
        workflow.lane(lane_id)
        url = next(lane["invitation_url"] for lane in control.display()["lanes"] if lane["id"] == lane_id)
        if not url:
            raise HTTPException(409, "Admission is paused.")
        output = io.BytesIO()
        qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=3).save(output)
        return Response(output.getvalue(), media_type="image/svg+xml")

    @public.post('/api/invitation/check')
    async def check_invitation(body: InvitationKey):
        return control.invitation_status(body.key)

    @public.post("/api/join", status_code=201)
    async def join(body: Join, response: JSONResponse):
        raw, result = workflow.join(body.key, body.name, body.completed_scenarios)
        reply = JSONResponse(result, status_code=201)
        set_cookie(reply, "sre_guest", raw, settings.queue_ttl)
        return reply

    @public.get("/api/guest/state")
    async def guest_state(request: Request):
        return control.guest_view(participant(request))

    @public.get('/api/guest/receipt')
    async def guest_receipt(request: Request):
        return control.completion(request.cookies.get('sre_guest'))

    @public.get('/api/guest/outcome')
    async def guest_outcome(request: Request):
        return control.outcome(request.cookies.get('sre_guest'))

    @public.get('/api/guest/healthy-page', response_class=HTMLResponse)
    async def healthy_page(request: Request):
        from .recovery import snapshot_document

        snapshot = control.healthy_page(request.cookies.get('sre_guest'))
        if not snapshot:
            raise HTTPException(404, 'No healthy reference was captured for this incident.')
        return HTMLResponse(snapshot_document(snapshot), headers={
            'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'; sandbox",
        })

    @public.get('/api/guest/recovered-page', response_class=HTMLResponse)
    async def recovered_page(request: Request):
        from .recovery import snapshot_document

        receipt = control.completion(request.cookies.get('sre_guest'), include_page=True)
        if not receipt['page_snapshot']:
            raise HTTPException(404, 'No verified page copy was captured for this turn.')
        return HTMLResponse(snapshot_document(receipt['page_snapshot']), headers={
            'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'; sandbox",
        })

    @public.post('/api/guest/explain')
    async def guest_explain(request: Request):
        return workflow.explain(participant(request, active=True, mutation=True))

    @public.post("/api/guest/investigate")
    async def investigate(request: Request):
        return JSONResponse(
            workflow.investigate(participant(request, active=True, mutation=True)), status_code=202
        )

    @public.post("/api/guest/approve")
    async def approve(body: Approve, request: Request):
        return JSONResponse(
            workflow.approve(participant(request, active=True, mutation=True), body.proposal_id),
            status_code=202,
        )

    @admin.post("/api/admin/login")
    async def login(body: Login, request: Request):
        loopback_hosts = {"127.0.0.1", "localhost", "::1"}
        local = request.url.hostname in loopback_hosts
        origin = request.headers.get("origin")
        if local and origin and urlsplit(origin).hostname not in loopback_hosts:
            raise HTTPException(403, "The gateway must preserve its external Host header.")
        raw, csrf = control.login(body.password, request.client.host if request.client else "local")
        reply = JSONResponse({"csrf": csrf})
        set_cookie(reply, "sre_presenter", raw, 8 * 3600, local_presenter=local)
        return reply

    @admin.get("/api/admin/state")
    async def admin_state(request: Request):
        session = presenter(request)
        result = {**control.display(True), "csrf": session["csrf"], "advanced": settings.enable_advanced}
        for lane in result["lanes"]:
            if lane["proposal"]:
                lane["proposal"]["id"] = control.store.read()["lanes"][lane["id"]]["proposal"]
        return result

    @admin.post("/api/admin/logout")
    async def logout(request: Request):
        presenter(request, mutation=True)
        from .security import digest

        with control.store.transaction() as state:
            state["admins"].pop(digest(request.cookies.get("sre_presenter", "")), None)
        reply = JSONResponse({"status": "signed_out"})
        reply.delete_cookie("sre_presenter", path="/")
        return reply

    @admin.post('/api/admin/session-limits')
    async def session_limits(body: SessionLimits, request: Request):
        presenter(request, mutation=True)
        return workflow.session_limits(body.turn_seconds, body.idle_seconds)

    @admin.get("/api/admin/lanes/{lane_id}/evidence")
    async def evidence(lane_id: str, request: Request):
        presenter(request)
        lane = workflow.lane(lane_id)
        job = control.store.read()["jobs"].get(lane["job"])
        return {
            "lane": lane_id,
            "generation": lane["generation"],
            "status": lane["status"],
            "verification": lane["verification"],
            "job": (
                {k: job.get(k) for k in ["status", "runtime", "usage", "evidence_seen", "knowledge_seen"]}
                if job
                else None
            ),
        }

    @admin.post("/api/admin/mode")
    async def mode(body: Mode, request: Request):
        presenter(request, mutation=True)
        return await workflow.set_mode(body.mode)

    @admin.post("/api/admin/stop")
    async def stop(body: Confirmed, request: Request):
        presenter(request, mutation=True)
        return workflow.stop_booth(body.confirmation)

    @admin.post("/api/admin/lanes/{lane_id}/end")
    async def end(lane_id: str, request: Request):
        presenter(request, mutation=True)
        return JSONResponse(workflow.end(lane_id), status_code=202)

    @admin.post("/api/admin/local/{lane_id}/investigate")
    async def local_investigate(lane_id: str, request: Request):
        presenter(request, mutation=True)
        return JSONResponse(workflow.investigate(workflow.local_actor(lane_id)), status_code=202)

    @admin.post("/api/admin/local/{lane_id}/approve")
    async def local_approve(lane_id: str, body: Approve, request: Request):
        presenter(request, mutation=True)
        return JSONResponse(
            workflow.approve(workflow.local_actor(lane_id), body.proposal_id), status_code=202
        )

    @admin.post("/api/admin/admission")
    async def admission(body: Admission, request: Request):
        presenter(request, mutation=True)
        return control.admission(body.enabled)

    @admin.post('/api/admin/auto-accept')
    async def auto_accept(body: Admission, request: Request):
        presenter(request, mutation=True)
        return workflow.automatic_admission(body.enabled)

    @admin.post("/api/admin/lanes/{lane_id}/scenario")
    async def scenario(lane_id: str, body: Scenario, request: Request):
        presenter(request, mutation=True)
        return JSONResponse(workflow.scenario(lane_id, body.faults), status_code=202)

    @admin.post("/api/admin/participants/{participant_id}/activate")
    async def activate(participant_id: str, request: Request):
        presenter(request, mutation=True)
        return workflow.activate(participant_id)

    @admin.delete("/api/admin/participants/{participant_id}")
    async def remove(participant_id: str, request: Request):
        presenter(request, mutation=True)
        return workflow.remove(participant_id)

    @admin.post("/api/admin/confirmations")
    async def confirmation(body: Confirmation, request: Request):
        presenter(request, mutation=True)
        return workflow.confirmation(body.operation)

    @admin.post("/api/admin/queue/clear")
    async def clear_queue(body: Confirmed, request: Request):
        presenter(request, mutation=True)
        return workflow.clear_queue(body.confirmation)

    from .mcp import mount_mcp

    mount_mcp(tools, workflow, settings.tools_key)
    admin.mount('/monitor', monitor, name='presenter-monitor')
    return Applications(public, admin, tools, monitor, control, workflow)
