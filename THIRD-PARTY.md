# Third-party dependencies

Setup downloads upstream software and model weights at pinned versions. Each upstream license
governs its component. No model weights or upstream web asset binaries are stored in Git.

| Component | Upstream terms and source |
| --- | --- |
| GSAP 3.15.1 and MotionPathPlugin | [GSAP Standard License](https://gsap.com/community/standard-license/). Setup verifies the npm archive and the two browser files. Their original notices remain intact. |
| Wiki.js 2 English locale | [AGPL-3.0](https://github.com/requarks/wiki-locales-v2/blob/6ec19b85125bcc6b97b4ac1de0fbf7a048a7c6fc/LICENSE). Setup verifies upstream `en.json` and converts its flat keys into the namespace format expected by Wiki.js. |
| Wiki.js, PostgreSQL and NGINX | Images pinned in [the image manifest](deploy/images.lock.env). See the [Wiki.js](https://github.com/requarks/wiki-v2), [PostgreSQL](https://www.postgresql.org/about/licence/) and [NGINX](https://nginx.org/LICENSE) projects. |
| OpenShell, NemoClaw, vLLM and Nemotron | Runtime pins in [the setup manifest](deploy/launchable/runtime-lock.json) and [model manifest](deploy/model/lightning.json). Review the upstream notices and model card before first setup. |

The interface uses local system fonts and project icons. Product names identify compatible components.

## QR decoding

The attendee QR scanner serves jsQR 1.4.0 locally under the Apache-2.0 license.
Source: https://github.com/cozmo/jsQR . The pinned npm archive integrity and file
checksum are in `web/assets/lib/qr/source.json`, alongside the upstream license.
Camera frames and selected photos are decoded in the attendee browser, without uploads.
