"""Read-only, fixed-origin rendering of the portal inside the authenticated remote monitor."""

import re
from html import escape
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

import httpx
from fastapi import HTTPException
from fastapi.responses import Response

PAGE = 'en/operations/network-equipment-maintenance'
ASSET_PREFIXES = ('_assets/', 'css/', 'fonts/', 'img/')
MAX_BYTES = 4 * 1024 * 1024
PREVIEW_CSP = (
    "default-src 'none'; script-src 'none'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; frame-ancestors 'self'; "
    "base-uri 'none'; form-action 'none'"
)


def allowed_path(path):
    decoded = unquote(unquote(path))
    if decoded != path or '\\' in path or any(p in {'.', '..'} for p in path.split('/')):
        return False
    return path == PAGE or path.startswith(ASSET_PREFIXES) or path == 'favicon.ico'


def rewrite_css(text, prefix):
    return re.sub(r'url\(\s*([\"\x27]?)(/[^)\"\x27]*)\1\s*\)',
                  lambda m: 'url("' + prefix + m[2] + '")', text)


class ReadOnlyHTML(HTMLParser):
    def __init__(self, prefix):
        super().__init__(convert_charrefs=False)
        self.prefix, self.output, self.script = prefix, [], False

    def handle_starttag(self, tag, attrs):
        if tag == 'script':
            self.script = True
            return
        if self.script or tag == 'base' or (tag == 'meta' and any(k == 'http-equiv' for k, _ in attrs)):
            return
        safe = []
        for key, value in attrs:
            if key.startswith('on') or key in {'srcdoc', 'action', 'formaction'}:
                continue
            if value is not None and key in {'src', 'href', 'poster'} and value.startswith('/'):
                value = self.prefix + value
            if value is not None and key == 'style':
                value = rewrite_css(value, self.prefix)
            safe.append(' ' + key + ('' if value is None else '="' + escape(value, quote=True) + '"'))
        self.output.append('<' + tag + ''.join(safe) + '>')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == 'script':
            self.script = False
        elif not self.script and tag != 'base':
            self.output.append('</' + tag + '>')

    def handle_data(self, data):
        if not self.script:
            self.output.append(data)

    def handle_entityref(self, name):
        if not self.script:
            self.output.append('&' + name + ';')

    def handle_charref(self, name):
        if not self.script:
            self.output.append('&#' + name + ';')

    def handle_decl(self, decl):
        if not self.script:
            self.output.append('<!' + decl + '>')


async def portal_preview(base_url, path, prefix):
    if not allowed_path(path):
        raise HTTPException(404, 'Unknown portal preview resource.')
    base = urlsplit(base_url)
    if base.scheme != 'http' or base.hostname != '127.0.0.1' or base.username or base.password:
        raise HTTPException(503, 'The prepared local portal preview is unavailable.')
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False, follow_redirects=False) as client:
            async with client.stream('GET', base_url.rstrip('/') + '/' + path) as upstream:
                if 300 <= upstream.status_code < 400:
                    raise HTTPException(502, 'The portal preview returned an unexpected redirect.')
                body = bytearray()
                async for chunk in upstream.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise HTTPException(502, 'The portal preview exceeded its size limit.')
                content_type = upstream.headers.get('content-type', 'application/octet-stream')
                if path == PAGE:
                    parser = ReadOnlyHTML(prefix)
                    parser.feed(body.decode('utf-8', errors='replace'))
                    content = ''.join(parser.output).encode()
                    content_type = 'text/html; charset=utf-8'
                elif content_type.split(';')[0].strip() == 'text/css':
                    content = rewrite_css(body.decode('utf-8', errors='replace'), prefix).encode()
                else:
                    content = bytes(body)
                return Response(content, status_code=upstream.status_code, headers={
                    'Content-Type': content_type, 'Content-Security-Policy': PREVIEW_CSP,
                })
    except httpx.HTTPError as error:
        raise HTTPException(502, 'The local portal preview could not be reached.') from error
