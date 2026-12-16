"""Settings for the harness, read once from environment variables.

Why environment variables: the same code must run on Sebrina's laptop and inside
the Sim Hours sandbox (Final 2), where Sim Hours passes PORT, SIMHOURS_* and
the model addresses as environment variables. No secret is written in code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    # The endpoint secret ("whsec_...") Sim Hours shows when the endpoint is registered under
    # My agents -> Endpoints. Used for the Standard Webhooks signature check (signature.py).
    endpoint_secret: str = field(default_factory=lambda: os.environ.get("SIMHOURS_ENDPOINT_SECRET")
                                                     or os.environ.get("SIMHOURS_SIGNING_SECRET", ""))
    # Relay transport (web brief): the harness connects out to Sim Hours, so no public address is needed.
    # SIMHOURS_RELAY_URL is https://<Sim Hours host>/api/mcp/relay; the key (swrelay.v1....) is shown once.
    relay_url: str = field(default_factory=lambda: os.environ.get("SIMHOURS_RELAY_URL", ""))
    relay_key: str = field(default_factory=lambda: os.environ.get("SIMHOURS_RELAY_KEY", ""))
    # Port for the front door. The sandbox sets $PORT.
    port: int = field(default_factory=lambda: int(os.environ.get("PORT", "8080")))
    # Where the harness keeps its database and working files. The sandbox sets SIMHOURS_WORKDIR.
    workdir: Path = field(default_factory=lambda: Path(os.environ.get("SIMHOURS_WORKDIR", "./data")).resolve())
    # Where the record files live (deliveries/, ledger/, conversations/). In the harness repo by default,
    # because Final 3 grades these folders in the repo.
    records_dir: Path = field(default_factory=lambda: Path(os.environ.get("VDH_RECORDS_DIR", ".")).resolve())
    # A signed call older than this many seconds is refused (replay protection).
    signature_max_age_s: int = field(default_factory=lambda: int(os.environ.get("VDH_SIGNATURE_MAX_AGE_S", "300")))
    # Default delivery deadline from the contract (scenarios may say otherwise; Halden says 120 s).
    deliver_deadline_s: float = field(default_factory=lambda: float(os.environ.get("VDH_DELIVER_DEADLINE_S", "60")))
    # Name and version reported by describe.
    name: str = "verified-delivery-harness"
    version: str = field(default_factory=lambda: os.environ.get("VDH_VERSION", "0.1.0"))
    repo_url: str = field(default_factory=lambda: os.environ.get("VDH_REPO_URL", ""))
    # Kill switch: when set, the harness refuses new orders and new stage runs (guiderail, item 9).
    kill_switch: bool = field(default_factory=lambda: os.environ.get("VDH_KILL_SWITCH", "") == "1")

    @property
    def db_path(self) -> Path:
        return self.workdir / "harness.sqlite3"


def load_dotenv(path: Path = Path(".env")) -> None:
    """Read KEY=value lines from .env into the environment (values already set win).
    So Sebrina can run `python -m harness.main` with no PowerShell loading line."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load() -> Settings:
    load_dotenv()
    s = Settings()
    s.workdir.mkdir(parents=True, exist_ok=True)
    return s
