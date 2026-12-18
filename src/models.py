"""Pydantic models for the PicoLimbo Build API."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class VersionWarning(BaseModel):
    """Compatibility warning attached to a Minecraft version."""

    only_with_proxy: Optional[str] = None


class VersionInfo(BaseModel):
    """API representation of a supported Minecraft version."""

    major: int
    minor: int
    patch: int
    protocol_version: int
    label: str
    warning: Optional[VersionWarning] = None


class JobCreate(BaseModel):
    """Request body for POST /jobs."""

    repo_url: Optional[str] = Field(
        default="https://github.com/Quozul/PicoLimbo.git",
        description="GitHub repository URL (must be github.com)",
    )
    ref: Optional[str] = Field(
        default="master",
        description="Branch name or commit hash",
    )
    versions: Optional[list[str]] = Field(
        default=None,
        description="List of Minecraft versions to test (default: all versions)",
    )
    proxy: str = Field(
        default="none",
        description="Proxy type: none, velocity, bungeecord",
    )
    forwarding_method: str = Field(
        default="modern",
        description="Velocity player-info-forwarding-mode: none, legacy, bungeeguard, modern",
    )
    plugins: Optional[list[str]] = Field(
        default=None,
        description="List of uploaded Velocity plugin names (.jar) to copy into plugins folder",
    )
    login_wait_timeout: int = Field(
        default=30,
        description="Seconds to wait after joining the server before taking a screenshot (default: 30)",
    )
    schematic_file: Optional[str] = Field(
        default=None,
        description="Name of an uploaded schematic (.schem) file to load at spawn; null or empty disables schematic loading",
    )
    view_distance: Optional[int] = Field(
        default=None,
        ge=1,
        description="Number of chunks sent to clients (default: 2); should match or exceed the schematic's size in chunks",
    )


class TestResult(BaseModel):
    """Result of testing a single Minecraft version."""
    version: str
    passed: bool
    screenshot_path: Optional[str] = None
    duration_seconds: Optional[float] = None
    error: Optional[str] = None


class JobInfo(BaseModel):
    """Shared response model for job information."""

    job_id: str
    status: str  # "queued", "building", "testing", "finished", "failed"
    repo_url: str
    ref: str
    owner: str
    commit_hash: str
    current_step: Optional[str] = None
    versions: list[str] = []
    test_results: dict[str, TestResult] = {}
    artifact_path: Optional[str] = None
    error_message: Optional[str] = None
    eta_seconds: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    plugins: list[str] = []
    login_wait_timeout: int = 30
    schematic_file: Optional[str] = None
    view_distance: Optional[int] = None
