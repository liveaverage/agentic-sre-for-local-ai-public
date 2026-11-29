# Pin the NVIDIA publisher image; onboarding layers the selected managed profile on top.
FROM ghcr.io/nvidia/nemoclaw/hermes-sandbox@sha256:3291d05f6ef808eb783fc8ab4c355869d05cb69a7dad52787e3d653c87979020
ARG NEMOCLAW_TOOL_DISCLOSURE=direct
ENV NEMOCLAW_TOOL_DISCLOSURE=${NEMOCLAW_TOOL_DISCLOSURE}
ARG NEMOCLAW_MESSAGING_PLAN_B64=
ENV NEMOCLAW_MESSAGING_PLAN_B64=${NEMOCLAW_MESSAGING_PLAN_B64}
USER root
# The build context contains only this Dockerfile and the PUBLIC deployment CA.
COPY local-sre-demo.crt /usr/local/share/ca-certificates/local-sre-demo.crt
RUN update-ca-certificates
ARG NEMOCLAW_MANAGED_IMAGE_RUNTIME_USER=sandbox
USER ${NEMOCLAW_MANAGED_IMAGE_RUNTIME_USER}
