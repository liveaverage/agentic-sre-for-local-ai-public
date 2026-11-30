# Spark setup and Brev Launchable

Run as a non-root deployment owner on a provisioned Ubuntu 24.04 or 26.04 ARM64 Spark, with working
GB10 driver R580 or newer and noninteractive sudo. The installer recognizes OEM systems that report
the DGX Spark firmware family, such as the ASUS Ascent GX10. Check the host with
`cat /sys/class/dmi/id/{sys_vendor,product_name,product_family}` and `nvidia-smi`.
Use an idle host with 90 GiB of available RAM, 150 GiB of free storage, and network access for the
first setup. The installer will check these requirements before provisioning the demo.

```bash
bash deploy/launchable/setup.sh --plan
SRE_ACCEPT_THIRD_PARTY_SOFTWARE=1 bash deploy/launchable/setup.sh
```

Review the [upstream software terms](../../THIRD-PARTY.md) before accepting installation. Setup
installs missing host packages, pulls pinned runtime components and NVIDIA Nemotron 3.5 Lightning
weights, starts local vLLM, provisions three MicroK8s incident stacks, configures the restricted
agent and verifies real recoveries. It finishes with admission paused. Enable the LaunchPad proxy
preservation setting only on the known LaunchPad test baseline.

## Brev Connect and separate SSO links

[Enroll the Spark](https://docs.nvidia.com/brev/guides/registered-compute/connect-dgx-spark) in the
intended Brev organization. Verify owner SSH access before proceeding. For automatic Secure Links,
use a compatible Brev CLI and supply `SRE_BREV_AUTO_LINKS=1`, the org-scoped `SRE_BREV_API_KEY`
as a setup secret, and `SRE_BREV_AUTHORIZED_EMAILS` as the list of allowed email addresses.
The installer maps only guest HTTP 8088 and management HTTP 8089, both behind SSO. The booth monitor
is reached on the management link at `/monitor/`. A Brev SSO session and presenter credential are
required for management.

## Saved Launchable on owned hardware

The public [SRE on Local AI — DGX Spark Launchable](https://da.gd/sre-spark) is
`env-3MqV2SFb0MqTr8rK22jI1WJYnWP`. Its two interface definitions are attendee HTTP 8088 and
presenter HTTP 8089. The model and agent-tool interfaces are not published.

**Install locally on your own Spark.** Brev currently requires a cloud hardware recommendation
to save a Launchable, so the displayed GCP CPU instance is only a catalog placeholder. Do not
use its cloud Deploy button: that hardware is unsupported by this Spark installer.
Saving the template does not provision an instance.

For a local-only installation, review the software notices, then run on a fresh Spark:

```bash
brev launch env-3MqV2SFb0MqTr8rK22jI1WJYnWP --local --approve \
  --param SRE_ACCEPT_THIRD_PARTY_SOFTWARE=1 --param SRE_BREV_AUTO_LINKS=0
```

To create per-owner Brev links, use `--param SRE_BREV_AUTO_LINKS=1`, supply
`--param SRE_BREV_AUTHORIZED_EMAILS=you@example.com`, and bind your own credential with
`--param-secret SRE_BREV_API_KEY=<your-managed-secret-selector>`. The installer creates
the links on the enrolled host; cloud port metadata is not applied by local launch.
The source URL and revision are already pinned in the saved startup script.
Publication and definition readback do not qualify a fresh end-to-end installation.

### Authoring another copy

In the [Brev console](https://brev.nvidia.com/launchables), use VM mode and the complete
`deploy/launchable/public-setup.sh` file as the startup script. Define the following parameters:

- `SRE_SOURCE_REPOSITORY`. The public GitHub HTTPS clone URL ending in `.git`.
- `SRE_SOURCE_REVISION`. The full reviewed commit SHA.
- `SRE_ACCEPT_THIRD_PARTY_SOFTWARE`. Set to `1` after reviewing the notices.
- `SRE_BREV_AUTO_LINKS`, `SRE_BREV_AUTHORIZED_EMAILS`, and `SRE_BREV_API_KEY` for automatic SSO links.
  Bind the API key as a Brev managed secret. Keep it out of ordinary parameter defaults.

Run the saved Launchable **on the enrolled Spark** with a CLI that supports
`brev launch <id> --local --approve`. Local mode runs the startup script and does not apply Brev
cloud port metadata. Supply the parameters to that command or set approved defaults in the saved
definition. The repository URL and source commit can be public. The app and management routes
keep their own access controls.

## Subsequent starts

Use `scripts/demo.sh start --offline` for a prepared host. Run the
[operator verification procedure](../../docs/operator-runbook.md) before admitting remote guests.
