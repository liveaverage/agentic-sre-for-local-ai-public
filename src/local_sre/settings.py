import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    state_dir: Path = field(default_factory=lambda: ROOT / ".state")
    admin_password: str | None = None
    public_url: str = "http://127.0.0.1:8088"
    allowed_origins: tuple[str, ...] = (
        "http://127.0.0.1:8088",
        "http://localhost:8088",
        "http://127.0.0.1:8089",
        "http://localhost:8089",
    )
    lane_count: int = 1
    agent_concurrency: int = 1
    secure_cookies: bool = False
    invitation_ttl: int = 90
    queue_ttl: int = 1800
    turn_ttl: int = 180
    idle_timeout: int = 120
    approval_ttl: int = 90
    job_timeout: int = 90
    drain_timeout: int = 20
    runtime_backend: str = "docker"
    kubectl_binary: str = "/snap/microk8s/current/kubectl"
    agent_backend: str = "hermes"
    hermes_url: str = "http://127.0.0.1:8642"
    hermes_key: str = ""
    model_url: str = "http://127.0.0.1:8000"
    model_name: str = ""
    allow_session_model_metadata: bool = False
    tools_url: str = "http://127.0.0.1:8090/mcp"
    tools_key: str = ""
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "testserver")
    enable_advanced: bool = False
    allow_test_fixtures: bool = False

    def __post_init__(self):
        if not 1 <= self.agent_concurrency <= min(3, self.lane_count):
            raise ValueError('Agent concurrency must be between 1 and the configured station count, at most 3.')
        if self.agent_concurrency > 1 and not self.enable_advanced:
            raise ValueError('Parallel agent concurrency requires the explicit advanced qualification profile.')

    @classmethod
    def environment(cls):
        state = Path(os.environ.get("SRE_STATE_DIR", str(ROOT / ".state"))).resolve()
        public = os.environ.get("SRE_PUBLIC_URL", "http://127.0.0.1:8088").rstrip("/")
        origins = os.environ.get("SRE_ALLOWED_ORIGINS", ",".join((*cls().allowed_origins, public)))
        key_file = state / "hermes-api-key"
        return cls(
            state_dir=state,
            public_url=public,
            allowed_origins=tuple(s.strip() for s in origins.split(",") if s.strip()),
            lane_count=int(os.environ.get("SRE_LANES", "1")),
            agent_concurrency=int(os.environ.get('SRE_AGENT_CONCURRENCY', '1')),
            secure_cookies=public.startswith("https://"),
            runtime_backend=os.environ.get("SRE_RUNTIME", "docker"),
            kubectl_binary=os.environ.get("SRE_KUBECTL", "/snap/microk8s/current/kubectl"),
            hermes_url=os.environ.get("SRE_HERMES_URL", "http://127.0.0.1:8642"),
            hermes_key=key_file.read_text().strip() if key_file.exists() else "",
            model_url=os.environ.get("SRE_MODEL_URL", "http://127.0.0.1:8000"),
            model_name=os.environ.get("SRE_MODEL_NAME", ""),
            allow_session_model_metadata=os.environ.get("SRE_ALLOW_SESSION_MODEL_METADATA") == "1",
            tools_url=os.environ.get("SRE_TOOLS_URL", "http://127.0.0.1:8090/mcp"),
            tools_key=(state / "tools-key").read_text().strip() if (state / "tools-key").exists() else "",
            allowed_hosts=tuple(
                s.strip()
                for s in os.environ.get("SRE_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
                if s.strip()
            ),
            enable_advanced=os.environ.get("SRE_ENABLE_ADVANCED") == "1",
        )
