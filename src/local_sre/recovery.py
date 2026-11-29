"""Immutable, read-only recovery evidence; never raw logs, model reasoning or live authority."""
from html import escape
from html.parser import HTMLParser
import re
import time
from urllib.parse import urlsplit

import httpx

SCENARIOS = {
    'database_address': ('Database connection', 'Restore the knowledge hub’s connection to PostgreSQL.'),
    'proxy_port': ('Proxy routing', 'Restore the path from NGINX to the knowledge hub.'),
    'database_stopped': ('Database availability', 'Bring the existing database back online without losing its data.'),
}
STATION_FAULTS = {'lane-1': ['database_address'], 'lane-2': ['proxy_port'],
                  'lane-3': ['database_stopped']}


def scenario(faults):
    if len(faults) == 1 and faults[0] in SCENARIOS:
        title, summary = SCENARIOS[faults[0]]
    elif faults:
        title, summary = 'Multiple service faults', 'Recover the knowledge hub one approved change at a time.'
    else:
        title, summary = 'Knowledge hub', 'Verify access to SOP 104 through the original application path.'
    return {'id': faults[0] if len(faults) == 1 and faults[0] in SCENARIOS else None,
            'title': title, 'summary': summary}


def recovery_steps(events, inspection, runtime=None):
    """Describe only steps supported by this completed turn's recorded receipts."""
    steps = []
    completed = {e.get('detail', {}).get('tool') for e in events
                 if e['kind'] == 'tool_result' and e.get('detail', {}).get('outcome') == 'completed'}
    native = isinstance(runtime, dict) and runtime.get('model_metadata_source') in {
        'native_served_runtime', 'native_session_record'}
    if native and any(e['kind'] == 'model_run' and e.get('detail', {}).get('outcome') == 'completed'
                      for e in events):
        model = runtime.get('model', '')
        model = model if isinstance(model, str) and re.fullmatch(r'[A-Za-z0-9._/-]{1,160}', model) else 'the configured local model'
        steps.extend([
            {'title': 'Hermes coordinated local inference',
             'detail': f'Hermes completed the investigation using {model} through the configured private inference endpoint. '
                       'The harness coordinated model responses and scoped tool requests.'},
            {'title': 'OpenShell constrained the agent runtime',
             'detail': 'The sandbox is configured to restrict network destinations, filesystem access and process privileges. '
                       'The harness exposes only the three SRE tools. These runtime controls are separate from the recorded broker decisions below.'},
        ])
    if 'inspect_portal' in completed:
        findings = ' '.join(x['finding'] for x in inspection or [] if x['state'] == 'fault')
        steps.append({'title': 'Inspect the service stack',
                      'detail': 'The inspect_portal call reached the private MCP tool broker, which checked the active turn, '
                                'incident and generation before returning service evidence. '
                                + (findings or 'Checked NGINX, Wiki.js and PostgreSQL.')})
    if 'read_recovery_knowledge' in completed:
        steps.append({'title': 'Compare with the local runbook',
                      'detail': 'The read_recovery_knowledge tool returned the curated recovery bundle. '
                                'The agent used that bounded tool instead of browsing arbitrary files or destinations.'})
    if 'propose_repair' in completed:
        steps.append({'title': 'Submit a scoped proposal',
                      'detail': 'The broker accepted propose_repair only after inspection and runbook access, for a named '
                                'operation matching observed faults. This created an immutable proposal requiring your approval.'})
    for event in events:
        if event['kind'] == 'approved':
            steps.append({'title': 'You approved this change',
                          'detail': event['message'] + ' Your approval was single use, time limited and bound to your turn and scenario generation.'})
    if any(e['kind'] == 'repair' for e in events):
        steps.append({'title': 'Apply the approved operation',
                      'detail': 'The trusted controller called a fixed repair adapter for only the approved operation. '
                                'Application-control credentials stayed outside the agent sandbox; the agent had no general shell or Kubernetes credential.'})
    if any(e['kind'] == 'resolved' for e in events):
        steps.append({'title': 'Verify the original request',
                      'detail': 'SOP 104 returned successfully through NGINX, and an authenticated database read passed. '
                                'The controller then ended your command session while preserving this recovery summary.'})
    return steps


class DocumentSnapshot(HTMLParser):
    """Keep document semantics and text, without scripts, forms, URLs or remote assets."""
    KEEP = {'h1', 'h2', 'h3', 'h4', 'p', 'ul', 'ol', 'li', 'strong', 'b', 'em', 'i',
            'code', 'pre', 'br', 'blockquote', 'table', 'thead', 'tbody', 'tr', 'th', 'td'}
    DROP = {'script', 'style', 'nav', 'header', 'footer', 'aside', 'svg', 'form', 'button', 'iframe', 'object'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output, self.blocked, self.in_title, self.title = [], [], False, ''

    def handle_starttag(self, tag, attrs):
        if tag == 'title':
            self.in_title = True
        if tag in self.DROP:
            self.blocked.append(tag)
        elif not self.blocked and not self.in_title and tag in self.KEEP:
            self.output.append('<' + tag + '>')

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
        elif tag in self.KEEP and tag != 'br':
            self.output.append('</' + tag + '>')

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.blocked:
            self.output.append(escape(data))


async def capture_verified_page(base_url):
    from .runtime import PAGE_PATH, PAGE_MARKER

    url = urlsplit(base_url)
    if url.scheme != 'http' or url.hostname != '127.0.0.1' or url.username or url.password:
        return None
    async with httpx.AsyncClient(timeout=6, trust_env=False, follow_redirects=False) as client:
        async with client.stream('GET', base_url.rstrip('/') + PAGE_PATH) as response:
            if response.status_code != 200:
                return None
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > 2 * 1024 * 1024:
                    return None
    parser = DocumentSnapshot()
    parser.feed(body.decode('utf-8', errors='replace'))
    html = ''.join(parser.output)
    if PAGE_MARKER not in html or len(html) > 80000:
        return None
    return {'title': parser.title.strip()[:160] or 'SOP 104', 'html': html, 'captured_at': time.time()}


def snapshot_document(snapshot):
    # Only DocumentSnapshot output reaches this wrapper. Inline CSS is fixed and script-free.
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>SOP 104 · Operations knowledge hub</title><style>'
            'body{margin:0;background:#f4f6f1;color:#192217;font:15px/1.6 system-ui,sans-serif}'
            'header{background:#11180e;color:#fff;padding:16px 22px;border-top:5px solid #76b900}'
            'main{max-width:760px;margin:auto;padding:22px}h1{font-size:24px}h2{font-size:19px}'
            'pre,code{white-space:pre-wrap;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse}'
            'td,th{border:1px solid #cad4c3;padding:6px}</style>'
            '<header>OPERATIONS KNOWLEDGE HUB · VERIFIED READ-ONLY COPY</header><main>'
            + snapshot['html'] + '</main></html>')
