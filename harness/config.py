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
    # The registration secret Sim Hours shows once when the harness is registered.
    # Used for the bearer token check and the HMAC signature check.
    registration_secret: str = field(default_factory=lambda: os.environ.get("SIMHOURS_REGISTRATION_SECRET", ""))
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


def load() -> Settings:
    s = Settings()
    s.workdir.mkdir(parents=True, exist_ok=True)
    return s
