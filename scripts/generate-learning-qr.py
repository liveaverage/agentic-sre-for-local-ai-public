#!/usr/bin/env python3
"""Generate a static learning-link QR locally; never use an invitation or session URL."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape
import qrcode

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('url')
parser.add_argument('output', type=Path)
args = parser.parse_args()
url = urlsplit(args.url)
if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
    parser.error('Use a public HTTPS learning link without credentials, query parameters or fragments.')
qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4, box_size=4)
qr.add_data(args.url)
qr.make(fit=True)
matrix = qr.get_matrix()
side = len(matrix)
path = ' '.join(f'M{x} {y}h1v1h-1z' for y, row in enumerate(matrix) for x, dark in enumerate(row) if dark)
svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{side*4}" height="{side*4}" viewBox="0 0 {side} {side}" shape-rendering="crispEdges" role="img" aria-label="Learning link QR code">
<title>{escape(args.url)}</title>
<rect width="{side}" height="{side}" fill="#fff"/>
<path d="{path}" fill="#10200c"/>
</svg>
'''
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(svg)
print(f'Wrote {args.output} ({side-8} modules, four-module quiet zone)')
