"""Pydantic data models for WEBMASTER CLI."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class DetectionResult(BaseModel):
    """Result returned by the Universal Website Detection Engine."""

    project_path: str
    project_name: str
    framework: str
    adapter_name: str
    version: str = "1.0.0"
    package_manager: str | None = None
    dependency_manifests: list[str] = Field(default_factory=list)
    frontend_entry: str | None = None
    backend_entry: str | None = None
    install_command: str | None = None
    build_command: str | None = None
    dev_command: str | None = None
    prod_command: str | None = None
    env_files: list[str] = Field(default_factory=list)
    database_dependencies: list[str] = Field(default_factory=list)
    port_requirements: list[int] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class InstallationStep(BaseModel):
    """A single step in a project installation plan."""

    title: str
    command: str | None = None
    cwd: str
    description: str
    requires_approval: bool = True


class InstallationPlan(BaseModel):
    """Full installation plan presented to the user before execution."""

    project_id: str | None = None
    project_name: str
    project_path: str
    framework: str
    package_manager: str | None = None
    steps: list[InstallationStep] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    detected: DetectionResult


class ProjectRecord(BaseModel):
    """Registered website project record."""

    id: str
    name: str
    path: str
    framework: str
    version: str = "1.0.0"
    package_manager: str | None = None
    install_status: str = "pending"
    running_status: str = "stopped"
    assigned_port: int | None = None
    frontend_entry: str | None = None
    backend_entry: str | None = None
    build_command: str | None = None
    dev_command: str | None = None
    prod_command: str | None = None
    install_command: str | None = None
    env_file: str | None = None
    database_id: str | None = None
    storage_path: str | None = None
    storage_bytes: int = 0
    last_backup_at: str | None = None
    last_deployment_at: str | None = None
    restart_policy: str = "on-failure"
    metadata_json: str = "{}"
    created_at: str
    updated_at: str


class ManagedDatabaseRecord(BaseModel):
    """Registered managed database record."""

    id: str
    name: str
    engine: Literal["sqlite", "mysql", "postgresql"] = "sqlite"
    file_path: str | None = None
    connection_uri: str | None = None
    project_id: str | None = None
    size_bytes: int = 0
    table_count: int = 0
    status: str = "healthy"
    last_checked_at: str | None = None
    created_at: str
    updated_at: str


class ProcessRecord(BaseModel):
    """Managed child process state."""

    id: str
    project_id: str
    pid: int | None = None
    port: int | None = None
    command: str
    cwd: str
    status: str = "stopped"
    restart_policy: str = "on-failure"
    restart_count: int = 0
    stdout_log: str | None = None
    stderr_log: str | None = None
    started_at: str | None = None
    stopped_at: str | None = None
    exit_code: int | None = None


class BackupRecord(BaseModel):
    """Backup archive metadata."""

    id: str
    project_id: str | None = None
    database_id: str | None = None
    backup_type: Literal["full", "database", "storage"]
    archive_path: str
    manifest_sha256: str
    size_bytes: int = 0
    file_count: int = 0
    verified: int = 0
    notes: str | None = None
    created_at: str


class DeploymentRecord(BaseModel):
    """Deployment run record."""

    id: str
    project_id: str
    adapter: str
    environment: str = "production"
    status: str
    build_output_path: str | None = None
    target_url: str | None = None
    artifact_path: str | None = None
    log_path: str | None = None
    error_message: str | None = None
    created_at: str
    completed_at: str | None = None


class DiagnosticIssue(BaseModel):
    """Structured diagnostic issue produced by the Doctor engine."""

    severity: Literal["critical", "warning", "info"]
    category: str
    title: str
    description: str
    cause: str | None = None
    recommended_fix: str
    retry_command: str | None = None
    project_id: str | None = None
