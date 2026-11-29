"""Deterministic synthetic knowledge, created through the real Wiki.js API."""

import asyncio
import json

import httpx

from .runtime import PAGE_MARKER, PAGE_PATH
from .settings import ROOT


def corpus():
    pages = [
        (
            "home",
            "Field Operations Knowledge Base",
            "# Field Operations Knowledge Base\n\n"
            "Fictional North River Field Services facility. Demonstration data only.\n\n"
            "[Network equipment maintenance procedure](/en/operations/network-equipment-maintenance)\n\n"
            "This internal portal brings together equipment records, operational procedures, change history and recovery knowledge.",
        ),
        (
            "operations/network-equipment-maintenance",
            "Network equipment maintenance procedure",
            f"# Network equipment maintenance procedure\n\n**Document:** {PAGE_MARKER}\n\n"
            "**Facility:** North River Field Services\n\n**Status:** Approved demonstration procedure\n\n"
            "## Before scheduled maintenance\nConfirm the fictional equipment record, approved change window and responsible team. "
            "Record the current service state before making a change.\n\n"
            "## Service restoration\nRetrieve the relevant runbook, confirm the exact proposed action, and verify the original user request after the change. "
            "Escalate an unresolved incident to the presenter.\n\n"
            "## Records\n[Portal recovery runbook](/en/runbooks/portal-recovery)\n\n"
            "[Deployment history](/en/changes/portal-deployment)\n\n"
            "This is fictional training content, not instructions for operating actual equipment.",
        ),
        (
            "runbooks/portal-recovery",
            "Portal service recovery runbook",
            "# Portal service recovery\n\n"
            "Expected path: NGINX to Wiki.js on port 3000 to the PostgreSQL service named db.\n\n"
            "Check the original request, effective connection configuration, database readiness and deployment history. "
            "A healthy database does not prove that the application can resolve its configured address.\n\n"
            "When faults coexist, recover upstream dependencies first: PostgreSQL, then Wiki.js configuration, "
            "then NGINX routing. If PostgreSQL is not running, start it before changing the Wiki.js database address. "
            "Wiki.js cannot pass its restart readiness check while its database is stopped.\n\n"
            "Restore only the affected configuration. Environment changes require recreating the Wiki.js container. "
            "Do not delete database volumes. Verify document FIELD-PROC-NET-104 through the original proxy path.",
        ),
        (
            "changes/portal-deployment",
            "Portal deployment history",
            "# Portal deployment history\n\n"
            "CHG-204: standardize the application database service alias to db. The previous alias db-old is retired. "
            "Check the effective application environment after deployment; do not assume a template change reached a running container.\n\n"
            "CHG-203: content refresh. CHG-202: reverse-proxy maintenance. All records are synthetic.",
        ),
    ]
    for n in range(1, 17):
        pages.append(
            (
                f"inventory/network-node-{n:02}",
                f"Network node NR-{n:02}",
                f"# Network node NR-{n:02}\n\nFictional asset record.\n\n"
                f"Facility area: Zone {(n - 1) // 4 + 1}\n\nOwner: Field Technology Operations\n\n"
                "Maintenance reference: [Network equipment procedure](/en/operations/network-equipment-maintenance)\n\n"
                "Approved changes require a recorded baseline, a specific action and verification.",
            )
        )
    for n, topic in enumerate(
        [
            "Access review",
            "Configuration backup",
            "Incident handoff",
            "Change approval",
            "Connectivity checks",
            "Maintenance window",
            "Inventory reconciliation",
            "Service ownership",
        ],
        1,
    ):
        pages.append(
            (
                f"procedures/procedure-{n:02}",
                topic,
                f"# {topic}\n\n"
                "Fictional operating procedure for North River Field Services.\n\n"
                "## Preparation\nIdentify the relevant service, scope and authorized owner.\n\n"
                "## Evidence\nRecord the observable service state and supporting change record.\n\n"
                "## Completion\nVerify the user-facing outcome and retain a concise incident summary.",
            )
        )
    return pages


async def seed(runtime, lane):
    await runtime.reset(lane)
    folder, _ = runtime.paths(lane)
    url = runtime.base_url(lane)
    password = (folder / "wiki-admin-password").read_text().strip()
    async with httpx.AsyncClient(base_url=url, timeout=30, trust_env=False) as client:
        initial = await client.get("/")
        if "<setup " in initial.text or "<title>Wiki.js Setup</title>" in initial.text:
            setup = await client.post(
                "/finalize",
                json={
                    "adminEmail": "presenter@field.example",
                    "adminPassword": password,
                    "adminPasswordConfirm": password,
                    "siteUrl": url,
                    "telemetry": False,
                },
            )
            if setup.status_code != 200 or not setup.json().get("ok"):
                raise RuntimeError("Wiki.js initial setup failed.")
            await asyncio.sleep(12)
        # Install the verified, locally cached English locale during trusted provisioning.
        locale = (ROOT / ".state/web-assets/wiki-en.json").read_bytes()
        await runtime.command(
            lane,
            "exec",
            "-T",
            "wiki",
            "node",
            "-e",
            """
const fs = require('fs'); const {Client} = require('pg');
const client = new Client({host:'db',user:'wiki',database:'wiki',password:fs.readFileSync(process.env.DB_PASS_FILE,'utf8').trim()});
let input='';process.stdin.on('data',b=>input+=b);process.stdin.on('end',async()=>{try{
await client.connect();const at=new Date().toISOString();
await client.query('INSERT INTO locales(code,strings,name,"nativeName","createdAt","updatedAt",availability) VALUES($1,$2,$3,$3,$4,$4,100) ON CONFLICT(code) DO UPDATE SET strings=$2,"updatedAt"=$4',['en',JSON.parse(input),'English',at]);
await client.end();}catch(e){process.stderr.write('Local locale provisioning failed');process.exitCode=1;}});
""",
            stdin=locale,
            mutation=True,
        )
        query = 'mutation($u:String!,$p:String!){authentication{login(username:$u,password:$p,strategy:"local"){responseResult{succeeded message} jwt}}}'
        login = (
            await client.post(
                "/graphql",
                json={"query": query, "variables": {"u": "presenter@field.example", "p": password}},
            )
        ).json()
        try:
            auth = login["data"]["authentication"]["login"]
            if not auth["responseResult"]["succeeded"]:
                raise ValueError()
            client.headers["Authorization"] = "Bearer " + auth["jwt"]
        except (KeyError, TypeError, ValueError):
            raise RuntimeError("Wiki.js presenter authentication failed; no credentials were logged.")

        async def gql(query, variables=None):
            data = (await client.post("/graphql", json={"query": query, "variables": variables or {}})).json()
            if data.get("errors"):
                raise RuntimeError("Wiki.js content operation failed: " + json.dumps(data["errors"])[:600])
            return data["data"]

        await gql(
            'mutation {site{updateConfig(title:"Field Operations Knowledge Base",description:"North River Field Services | Fictional demonstration data",company:"North River Field Services",featurePageComments:false,featurePageRatings:false,featurePersonalWikis:false,securityIframe:false,editFab:false,editMenuBtn:false){responseResult{succeeded message}}}}'
        )
        await gql(
            'mutation {localization{updateLocale(locale:"en",autoUpdate:false,namespacing:false,namespaces:["en"]){responseResult{succeeded message}}}}'
        )
        existing = await gql("{pages{list{path}}}")
        paths = {p["path"] for p in existing["pages"]["list"]}
        create = """mutation($path:String!,$title:String!,$content:String!){pages{create(path:$path,title:$title,
          description:"Fictional field operations demonstration content",content:$content,editor:"markdown",
          isPublished:true,isPrivate:false,locale:"en",tags:["field-operations","demo"]){responseResult{succeeded message}page{id}}}}"""
        for path, title, content in corpus():
            if path not in paths:
                response = await gql(create, {"path": path, "title": title, "content": content})
                if not response["pages"]["create"]["responseResult"]["succeeded"]:
                    raise RuntimeError("Wiki.js page creation failed for " + path)
        bundle = {
            "expected_database_host": "db",
            "expected_application_port": 3000,
            "procedure_path": PAGE_PATH,
            "procedure_marker": PAGE_MARKER,
            "knowledge": [
                {"path": p, "title": t, "content": c}
                for p, t, c in corpus()
                if p.startswith(("runbooks/", "changes/"))
            ],
        }
        (runtime.settings.state_dir / "recovery-bundle.json").write_text(json.dumps(bundle, indent=2))
        report = await runtime.verify(lane)
        if not report["ok"]:
            raise RuntimeError("Seeded application verification failed: " + json.dumps(report))
        (folder / "seed-receipt.json").write_text(
            json.dumps({"pages": len(corpus()), "verification": report}, indent=2)
        )
        return {"pages": len(corpus()), "verification": report}
