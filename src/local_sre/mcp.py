import hmac
import json

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from .workflow import ToolInputRejected

TOOLS = [
    {
        "name": "inspect_portal",
        "description": "Read only the current scenario service health and effective configuration.",
        "inputSchema": {
            "type": "object",
            "properties": {"run_nonce": {"type": "string"}},
            "required": ["run_nonce"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_recovery_knowledge",
        "description": "Read the independent, local recovery runbook and expected topology.",
        "inputSchema": {
            "type": "object",
            "properties": {"run_nonce": {"type": "string"}},
            "required": ["run_nonce"],
            "additionalProperties": False,
        },
    },
    {
        "name": "propose_repair",
        "description": "Propose one repair supported by the latest inspected evidence. A decision=rejected result creates no proposal; its supported_actions and expected_fields describe valid input. Only a returned proposal_id creates a proposal. The participant must approve execution.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_nonce": {"type": "string"},
                "action": {
                    "type": "string",
                    "enum": ["restore_database_address", "restore_proxy_port", "start_database"],
                },
                "rationale": {"type": "string", "minLength": 10, "maxLength": 600},
            },
            "required": ["run_nonce", "action", "rationale"],
            "additionalProperties": False,
        },
    },
]


def mount_mcp(app, workflow, key):
    @app.post("/mcp")
    async def mcp(request: Request):
        authorization = request.headers.get("authorization", "")
        if not key or not hmac.compare_digest(authorization, "Bearer " + key):
            return JSONResponse({"detail": "Private tool authentication required."}, status_code=401)
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}
            )
        if not isinstance(body, dict):
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
            )
        request_id = body.get("id")
        method = body.get("method")
        if request_id is None and str(method).startswith("notifications/"):
            return Response(status_code=202)
        if method == "initialize":
            result = {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "sre-bounded-tools", "version": "0.1.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            nonce, name = None, None
            dispatched = False
            try:
                params = body.get("params", {})
                name, arguments = params["name"], dict(params.get("arguments", {}))
                nonce = arguments.get('run_nonce')
                schema = next(t for t in TOOLS if t["name"] == name)["inputSchema"]
                if set(arguments) - set(schema["properties"]) or not set(schema["required"]) <= set(
                    arguments
                ):
                    if isinstance(nonce, str):
                        current = workflow.check_job(nonce)
                        raise ToolInputRejected('invalid_arguments', current.get('evidence_actions', []),
                                                schema['required'])
                    raise ValueError("Unsupported tool arguments")
                nonce = arguments.pop("run_nonce")
                if not isinstance(nonce, str):
                    raise ValueError("Invalid run identity")
                dispatched = True
                data = await workflow.tool(nonce, name, arguments)
                result = {"content": [{"type": "text", "text": json.dumps(data)}], "isError": False}
            except ToolInputRejected as rejection:
                if not dispatched:
                    workflow.tool_denial(nonce, name)
                # This reachable tool successfully evaluated a scoped request and declined it.
                # Marking business validation as an MCP execution error trips Hermes' server-wide
                # availability breaker and blocks subsequent valid corrections for a minute.
                result = {
                    'content': [{'type': 'text', 'text': json.dumps(rejection.decision())}],
                    'isError': False,
                }
            except Exception:
                if not dispatched and isinstance(nonce, str):
                    workflow.tool_denial(nonce, name)
                # Do not forward private backend exceptions or state into the model stream.
                result = {
                    "content": [{"type": "text", "text": "Tool denied or unavailable for this run."}],
                    "isError": True,
                }
        else:
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32601, "message": "Method not available"},
                }
            )
        return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})
