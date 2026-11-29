import asyncio
import math
import re
import time

import httpx
import psutil

from .agent import private_endpoint


class Metrics:
    def __init__(self, settings):
        self.settings = settings
        self.value = {
            "gpu_utilization": None,
            "gpu_memory_used_mb": None,
            "gpu_name": None,
            "decode_tokens_per_second": None,
            "best_decode_tokens_per_second": None,
            "best_decode_sampled_at": None,
            "model_metrics_available": False,
            "model_metrics_source": None,
            "active_model": None,
            "model_identity_status": "unavailable",
            "sampled_at": None,
            "source": "Unavailable until a local accelerator/model is connected",
        }
        self.previous = None

    async def sample(self):
        value = dict(self.value)
        value.update(
            sampled_at=time.time(),
            gpu_name=None,
            gpu_utilization=None,
            gpu_memory_used_mb=None,
            decode_tokens_per_second=None,
            model_metrics_available=False,
            model_metrics_source=None,
            active_model=None,
            model_identity_status="unavailable",
            system_memory_used_mb=psutil.virtual_memory().used // 1048576,
            system_memory_total_mb=psutil.virtual_memory().total // 1048576,
        )
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used",
                "--format=csv,noheader,nounits",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            output, _ = await asyncio.wait_for(process.communicate(), 3)
            if process.returncode == 0:
                rows = output.decode().splitlines()
                if not rows:
                    raise ValueError("Missing GPU sample")
                name, utilization, memory = rows[0].split(",")
                value.update(
                    gpu_name=name.strip(),
                    gpu_utilization=_number(utilization),
                    gpu_memory_used_mb=_number(memory),
                )
        except (TimeoutError, OSError, ValueError):
            if process and process.returncode is None:
                process.kill()
                await process.wait()
            value.update(gpu_name=None, gpu_utilization=None, gpu_memory_used_mb=None)
        try:
            async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
                try:
                    identity_response = await client.get(private_endpoint(self.settings.model_url) + "/v1/models")
                    identity_response.raise_for_status()
                    advertised = identity_response.json().get("data", [])
                    ids = {entry.get("id") for entry in advertised if isinstance(entry, dict)
                           and isinstance(entry.get("id"), str)}
                    if len(ids) == 1:
                        model = next(iter(ids))
                        # Publish a bounded model identifier, never a local weight path or URL/credential.
                        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}", model) and ".." not in model:
                            value["active_model"] = model
                            value["model_identity_status"] = (
                                "verified" if model == self.settings.model_name else
                                "mismatch" if self.settings.model_name else "observed"
                            )
                    elif len(ids) > 1:
                        value["model_identity_status"] = "ambiguous"
                except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                    pass
                response = await client.get(private_endpoint(self.settings.model_url) + "/metrics")
                response.raise_for_status()
                counter = None
                for name in ["vllm:generation_tokens_total", "llamacpp:tokens_predicted_total"]:
                    samples = re.findall(
                        r"^" + re.escape(name) + r"(\{[^\n]*\})?\s+([\d.eE+-]+)\s*$",
                        response.text,
                        re.MULTILINE,
                    )
                    if samples:
                        counter = name
                        break
                if not samples:
                    raise ValueError("No actual generation counter")
                total, at = sum(float(x[1]) for x in samples), time.monotonic()
                if not math.isfinite(total) or total < 0:
                    raise ValueError("Invalid generation counter")
                # A peak belongs to this endpoint/model/series, not another checkpoint or process.
                # Canonicalize label order without putting labels or endpoint URLs in the public UI.
                labels = tuple(sorted(tuple(sorted(re.findall(
                    r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"', sample[0]
                ))) for sample in samples))
                process_started = re.search(r'^process_start_time_seconds\s+([\d.eE+-]+)\s*$',
                                            response.text, re.MULTILINE)
                identity = (self.settings.model_url, self.settings.model_name, counter, labels,
                            process_started[1] if process_started else None)
                if not self.previous or identity != self.previous[0] or total < self.previous[1]:
                    value.update(best_decode_tokens_per_second=None, best_decode_sampled_at=None)
                if (
                    self.previous
                    and identity == self.previous[0]
                    and total >= self.previous[1]
                    and at > self.previous[2]
                ):
                    rate = (total - self.previous[1]) / (at - self.previous[2])
                    if math.isfinite(rate) and rate >= 0:
                        value["decode_tokens_per_second"] = round(rate, 1)
                        previous_best = value['best_decode_tokens_per_second']
                        if rate > 0 and (previous_best is None or value['decode_tokens_per_second'] > previous_best):
                            value.update(best_decode_tokens_per_second=value['decode_tokens_per_second'],
                                         best_decode_sampled_at=value['sampled_at'])
                self.previous = identity, total, at
                value["model_metrics_available"] = True
                value["model_metrics_source"] = counter
        except (httpx.HTTPError, ValueError):
            value.update(decode_tokens_per_second=None, model_metrics_available=False)
        value["source"] = (
            "NVML / nvidia-smi; local generation counter when available"
            if value["gpu_name"]
            else "Local host; NVIDIA GPU metrics unavailable"
        )
        self.value = value
        return value


def _number(value):
    try:
        return float(value)
    except ValueError:
        return None
