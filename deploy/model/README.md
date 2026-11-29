# Nemotron 3.5 Lightning on DGX Spark

The default Launchable model selection is
`nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4`. Existing deployments retain their explicit
selection; setting an environment variable alone does not switch an already-provisioned native agent.

`lightning.json` pins the target and NVIDIA DSpark checkpoint revisions and the official vLLM 0.27.1
ARM64 image digest. The pinned agent requires at least a 64K context; the booth profile uses 64K, three server sequence slots and 55% model
memory allocation, leaving headroom for the application stacks. Three attendee stations still share
one native investigation slot until a separate concurrent-generation qualification passes.

The short booth profile explicitly supplies `enable_thinking=false` through vLLM's supported
`--default-chat-template-kwargs` option. The pinned checkpoint template otherwise enables thinking
by default; hiding reasoning in the dashboard does not change generation. This setting changes no
checkpoint, parser, sampling or authorization boundary. Applying it to a running service requires a
planned model restart after draining work. Measure the resulting incident behavior on each target;
the setting alone is not a latency or reliability guarantee.

## Prepare a fresh Spark

For the complete fresh-Spark path use `deploy/launchable/setup.sh`; it installs the download tooling,
starts/qualifies inference and provisions the rest of the demo. The lower-level model-only step below
requires Ubuntu aarch64, Python 3/venv, Docker with NVIDIA Container Toolkit and operator sudo access.
It installs hash-locked Hugging Face tooling in its own `.state/hf-venv`. From this checkout run:

```bash
bash scripts/prepare-lightning-model.sh
```

This downloads the pinned weights, pulls the pinned image and installs `sre-lightning-model.service`.
It neither starts the model nor stops an existing service. Weights remain under `~/models/`; compiled
kernels use `~/.cache/sre-lightning-vllm`. Boot only consumes prepared local files, with Hugging Face
and Transformers offline and usage telemetry disabled. Inference binds only host loopback port 8000.

After pausing admission, draining all participants and reconciling pending work, explicitly start:

```bash
sudo systemctl start sre-lightning-model.service
```

The unit does not automatically stop competing model services. The fresh installer refuses existing
active models and occupied inference ports. Do not enable competing model units at boot. Verify `/v1/models` and a
real tool call before changing the native agent; use the supported `nemohermes inference set` command
for a new dedicated sandbox and existing private TLS provider, before attaching MCP. A sealed existing
sandbox can reject that write; preserve it and prepare a distinct restricted profile. Preserve credentials and configured network,
file and process restrictions. Do not modify native config hashes or bypass reconciliation checks.

For a fresh deployment, `deploy/launchable/setup.sh` downloads this pinned model/draft and vLLM image,
starts the service, verifies model identity and a real structured tool call, and installs the pinned
NemoClaw/OpenShell runtime before native onboarding. For an
existing deployment, keep `.state/service.env`, the native model selection and the running endpoint in
agreement. Qualify actual repairs before enabling the service at boot and resuming admission.

The monitor queries the local endpoint for its advertised model ID. A single ID matching the agent's
configured selection displays **LOCAL MODEL · READY**; mismatched, ambiguous and unavailable states
are explicit. This is endpoint observation, not a served-runtime attestation. Native run/session
identity is checked separately during qualification.

## Provenance and parser naming

The target is NVIDIA's Nemotron foundation. Its published training disclosures include synthetic data
from Qwen and DeepSeek; it is not a claim of zero influence from those models. The NVIDIA-published
DSpark drafter is trained for this target. Its runtime architecture name `Qwen3DSparkModel` and the
`qwen3_coder` tool parser identify implementations/formats; they are not evidence that a Qwen target
checkpoint is being served. Preserve both checkpoint revisions in the deployment record.

The Spark recipe stores NVFP4 weights and uses the supported Marlin W4A16 compute path. Do not claim
native FP4 tensor-core execution from the checkpoint name alone.

- [NVIDIA target model card and Spark serving recipe](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4)
- [NVIDIA DSpark model card](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4-DSpark)

## Rollback on a prepared Spark

Close admission and drain native/adapter work first. The Ornith service/weights and previous native
records are retained, but rollback is **not a tested one-command operation**. Stop Lightning before
starting the retained service. Restore the prior model/service selection only after native management
verifies a matching dedicated profile and credential; the preserved v3 profile needs reconciliation
after the rejected sealed-config switch. Do not blindly replay native mutations or overwrite a live
registry with an old file. Qualify a real repair before reopening admission. Private before/after
records are under `.state/lightning-2026-11-17/` on the prepared target.
