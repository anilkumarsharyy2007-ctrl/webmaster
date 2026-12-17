"""Deployment center engine with local deployment, rollback, and extensible cloud adapters."""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from webmaster_core.config import load_config
from webmaster_core.db import get_connection, new_id, record_activity, record_audit
from webmaster_core.models import DeploymentRecord, ProjectRecord, utc_now_iso
from webmaster_core.registry import get_project, update_project_fields
from webmaster_core.security import redact_secrets


class DeploymentAdapter(ABC):
    """Extensible deployment target adapter."""

    name: str = "base"

    @abstractmethod
    def validate_prerequisites(self, project: ProjectRecord, config: dict[str, Any]) -> tuple[bool, str]:
        """Check credentials, CLI tools, and configuration before deploying."""

    @abstractmethod
    def deploy(
        self,
        project: ProjectRecord,
        build_dir: Path,
        deploy_id: str,
        config: dict[str, Any],
        home_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Execute deployment and return target_url, artifact_path, and logs."""


def _run_build_if_needed(project: ProjectRecord, log_lines: list[str]) -> Path:
    proj_root = Path(project.path)
    if project.build_command:
        tokens = shlex.split(project.build_command, posix=False)
        if platform.system() == "Windows" and tokens[0].lower() in {"npm", "npx", "pnpm", "yarn"}:
            tokens[0] = shutil.which(f"{tokens[0]}.cmd") or shutil.which(tokens[0]) or tokens[0]
        else:
            tokens[0] = shutil.which(tokens[0]) or tokens[0]

        log_lines.append(f"$ {project.build_command}")
        proc = subprocess.run(
            tokens,
            cwd=str(proj_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            shell=False,
        )
        if proc.stdout:
            log_lines.extend(redact_secrets(proc.stdout).splitlines())
        if proc.stderr:
            log_lines.extend(redact_secrets(proc.stderr).splitlines())
        if proc.returncode != 0:
            raise RuntimeError(f"Build command failed with exit code {proc.returncode}")

    for candidate in ["dist", "build", ".next", "out", "public"]:
        p = proj_root / candidate
        if p.exists() and p.is_dir():
            return p
    return proj_root


class LocalDeploymentAdapter(DeploymentAdapter):
    """Deploys built artifacts into isolated local release directories with rollback support."""

    name = "local"

    def validate_prerequisites(self, project: ProjectRecord, config: dict[str, Any]) -> tuple[bool, str]:
        if not Path(project.path).exists():
            return False, f"Project directory not found: {project.path}"
        return True, "Ready for local deployment."

    def deploy(
        self,
        project: ProjectRecord,
        build_dir: Path,
        deploy_id: str,
        config: dict[str, Any],
        home_dir: Path | None = None,
    ) -> dict[str, Any]:
        cfg = load_config(home_dir)
        release_dir = Path(cfg.deployments_dir) / project.id / deploy_id
        release_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            build_dir,
            release_dir,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("node_modules", ".git", "__pycache__", ".venv"),
        )
        current_marker = Path(cfg.deployments_dir) / project.id / "CURRENT_RELEASE.txt"
        current_marker.write_text(f"{deploy_id}\n{release_dir}\n", encoding="utf-8")
        return {
            "target_url": f"file:///{str(release_dir).replace(os.sep, '/')}",
            "artifact_path": str(release_dir),
            "logs": [f"Copied build output from {build_dir} to {release_dir}"],
        }


class CliHostingAdapter(DeploymentAdapter):
    """Base adapter for CLI-backed hosting providers (Vercel, Netlify, Firebase)."""

    cli_name: str = ""
    env_var_hint: str = ""

    def _find_cli(self) -> str | None:
        if platform.system() == "Windows":
            return shutil.which(f"{self.cli_name}.cmd") or shutil.which(self.cli_name)
        return shutil.which(self.cli_name)

    def validate_prerequisites(self, project: ProjectRecord, config: dict[str, Any]) -> tuple[bool, str]:
        cli = self._find_cli()
        if not cli:
            return (
                False,
                f"'{self.cli_name}' CLI not found in PATH. Install it and configure {self.env_var_hint} before deploying.",
            )
        token_env = config.get("token_env") or self.env_var_hint
        if token_env and not os.environ.get(token_env) and not config.get("use_cli_login"):
            return (
                False,
                f"Missing credential environment variable '{token_env}'. Set it or pass use_cli_login=True if authenticated.",
            )
        return True, f"{self.name} prerequisites verified."

    def _run_cli(self, args: list[str], cwd: Path) -> tuple[int, list[str]]:
        cli = self._find_cli()
        assert cli is not None
        proc = subprocess.run(
            [cli, *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            shell=False,
        )
        lines = redact_secrets((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines()
        return proc.returncode, [l for l in lines if l.strip()]


class VercelAdapter(CliHostingAdapter):
    name = "vercel"
    cli_name = "vercel"
    env_var_hint = "VERCEL_TOKEN"

    def deploy(
        self,
        project: ProjectRecord,
        build_dir: Path,
        deploy_id: str,
        config: dict[str, Any],
        home_dir: Path | None = None,
    ) -> dict[str, Any]:
        args = ["deploy", "--yes"]
        if config.get("environment", "production") == "production":
            args.append("--prod")
        if os.environ.get("VERCEL_TOKEN"):
            args.extend(["--token", os.environ["VERCEL_TOKEN"]])
        code, lines = self._run_cli(args, Path(project.path))
        if code != 0:
            raise RuntimeError(f"Vercel deployment failed (exit {code}): {' | '.join(lines[-5:])}")
        url = next((l.strip() for l in reversed(lines) if l.strip().startswith("https://")), None)
        return {"target_url": url, "artifact_path": str(build_dir), "logs": lines}


class NetlifyAdapter(CliHostingAdapter):
    name = "netlify"
    cli_name = "netlify"
    env_var_hint = "NETLIFY_AUTH_TOKEN"

    def deploy(
        self,
        project: ProjectRecord,
        build_dir: Path,
        deploy_id: str,
        config: dict[str, Any],
        home_dir: Path | None = None,
    ) -> dict[str, Any]:
        args = ["deploy", "--dir", str(build_dir)]
        if config.get("environment", "production") == "production":
            args.append("--prod")
        if config.get("site_id"):
            args.extend(["--site", str(config["site_id"])])
        code, lines = self._run_cli(args, Path(project.path))
        if code != 0:
            raise RuntimeError(f"Netlify deployment failed (exit {code}): {' | '.join(lines[-5:])}")
        url = next((l.strip() for l in reversed(lines) if "https://" in l), None)
        return {"target_url": url, "artifact_path": str(build_dir), "logs": lines}


class FirebaseAdapter(CliHostingAdapter):
    name = "firebase"
    cli_name = "firebase"
    env_var_hint = "FIREBASE_TOKEN"

    def deploy(
        self,
        project: ProjectRecord,
        build_dir: Path,
        deploy_id: str,
        config: dict[str, Any],
        home_dir: Path | None = None,
    ) -> dict[str, Any]:
        args = ["deploy", "--only", "hosting", "--non-interactive"]
        if config.get("firebase_project"):
            args.extend(["--project", str(config["firebase_project"])])
        code, lines = self._run_cli(args, Path(project.path))
        if code != 0:
            raise RuntimeError(f"Firebase deployment failed (exit {code}): {' | '.join(lines[-5:])}")
        url = next((l.strip() for l in reversed(lines) if "https://" in l), None)
        return {"target_url": url, "artifact_path": str(build_dir), "logs": lines}


class FtpDeploymentAdapter(DeploymentAdapter):
    """Generic FTP/FTPS deployment adapter reading credentials strictly from environment variables."""

    name = "ftp"

    def validate_prerequisites(self, project: ProjectRecord, config: dict[str, Any]) -> tuple[bool, str]:
        host = config.get("host") or os.environ.get("WEBMASTER_FTP_HOST")
        user = config.get("username") or os.environ.get("WEBMASTER_FTP_USER")
        passwd = os.environ.get("WEBMASTER_FTP_PASS")
        if not (host and user and passwd):
            return (
                False,
                "FTP deployment requires host, username, and WEBMASTER_FTP_PASS environment variable (never stored in source).",
            )
        return True, "FTP credentials configured via environment."

    def deploy(
        self,
        project: ProjectRecord,
        build_dir: Path,
        deploy_id: str,
        config: dict[str, Any],
        home_dir: Path | None = None,
    ) -> dict[str, Any]:
        import ftplib

        host = str(config.get("host") or os.environ["WEBMASTER_FTP_HOST"])
        user = str(config.get("username") or os.environ["WEBMASTER_FTP_USER"])
        passwd = os.environ["WEBMASTER_FTP_PASS"]
        remote_root = str(config.get("remote_path") or "/")
        use_tls = bool(config.get("tls", True))

        ftp = ftplib.FTP_TLS(host) if use_tls else ftplib.FTP(host)
        logs: list[str] = []
        try:
            ftp.login(user, passwd)
            if use_tls and isinstance(ftp, ftplib.FTP_TLS):
                ftp.prot_p()
            ftp.cwd(remote_root)
            uploaded = 0
            for root_dir, _, files in os.walk(build_dir):
                rel_dir = Path(root_dir).relative_to(build_dir)
                target_dir = remote_root if str(rel_dir) == "." else f"{remote_root.rstrip('/')}/{rel_dir.as_posix()}"
                if str(rel_dir) != ".":
                    for part in rel_dir.parts:
                        try:
                            ftp.mkd(part)
                        except ftplib.error_perm:
                            pass
                        ftp.cwd(part)
                for fname in files:
                    fpath = Path(root_dir) / fname
                    with fpath.open("rb") as fh:
                        ftp.storbinary(f"STOR {fname}", fh)
                    uploaded += 1
                ftp.cwd(remote_root)
            logs.append(f"Uploaded {uploaded} files to ftp://{host}{remote_root}")
        finally:
            try:
                ftp.quit()
            except Exception:
                pass

        return {
            "target_url": f"ftp://{host}{remote_root}",
            "artifact_path": str(build_dir),
            "logs": logs,
        }


class SftpDeploymentAdapter(DeploymentAdapter):
    """Generic SFTP deployment adapter delegating to OpenSSH `sftp` or paramiko if installed."""

    name = "sftp"

    def validate_prerequisites(self, project: ProjectRecord, config: dict[str, Any]) -> tuple[bool, str]:
        host = config.get("host") or os.environ.get("WEBMASTER_SFTP_HOST")
        user = config.get("username") or os.environ.get("WEBMASTER_SFTP_USER")
        if not (host and user):
            return (
                False,
                "SFTP deployment requires WEBMASTER_SFTP_HOST and WEBMASTER_SFTP_USER (and SSH key or paramiko).",
            )
        if not shutil.which("sftp"):
            return False, "OpenSSH `sftp` client not found in Windows PATH."
        return True, "SFTP prerequisites verified."

    def deploy(
        self,
        project: ProjectRecord,
        build_dir: Path,
        deploy_id: str,
        config: dict[str, Any],
        home_dir: Path | None = None,
    ) -> dict[str, Any]:
        host = str(config.get("host") or os.environ["WEBMASTER_SFTP_HOST"])
        user = str(config.get("username") or os.environ["WEBMASTER_SFTP_USER"])
        remote_path = str(config.get("remote_path") or ".")
        batch = f"put -r \"{build_dir}\" \"{remote_path}\"\nbye\n"
        proc = subprocess.run(
            ["sftp", "-b", "-", f"{user}@{host}"],
            input=batch,
            capture_output=True,
            text=True,
            timeout=300,
            shell=False,
        )
        lines = redact_secrets((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines()
        if proc.returncode != 0:
            raise RuntimeError(f"SFTP transfer failed: {' | '.join(lines[-5:])}")
        return {"target_url": f"sftp://{host}/{remote_path}", "artifact_path": str(build_dir), "logs": lines}


_DEPLOY_ADAPTERS: dict[str, DeploymentAdapter] = {
    "local": LocalDeploymentAdapter(),
    "vercel": VercelAdapter(),
    "netlify": NetlifyAdapter(),
    "firebase": FirebaseAdapter(),
    "ftp": FtpDeploymentAdapter(),
    "sftp": SftpDeploymentAdapter(),
}


def list_deployment_adapters() -> list[str]:
    return list(_DEPLOY_ADAPTERS.keys())


def deploy_project(
    project_identifier: str,
    adapter_name: str = "local",
    environment: str = "production",
    config: dict[str, Any] | None = None,
    confirmed: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> DeploymentRecord:
    """Build and deploy a project using the selected adapter after explicit confirmation."""
    if not confirmed:
        raise PermissionError("Explicit user confirmation is required before deploying.")

    adapter = _DEPLOY_ADAPTERS.get(adapter_name.lower())
    if not adapter:
        raise ValueError(f"Unknown deployment adapter '{adapter_name}'. Available: {', '.join(_DEPLOY_ADAPTERS)}")

    proj = get_project(project_identifier, home_dir)
    cfg_dict = config or {}
    cfg_dict.setdefault("environment", environment)

    ok_pre, msg_pre = adapter.validate_prerequisites(proj, cfg_dict)
    if not ok_pre:
        raise RuntimeError(msg_pre)

    cfg = load_config(home_dir)
    deploy_id = new_id("dep")
    now = utc_now_iso()
    log_path = Path(cfg.logs_dir) / f"deploy_{deploy_id}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    with get_connection(home_dir) as conn:
        conn.execute(
            """
            INSERT INTO deployments (
                id, project_id, adapter, environment, status, log_path, created_at
            ) VALUES (?, ?, ?, ?, 'building', ?, ?)
            """,
            (deploy_id, proj.id, adapter.name, environment, str(log_path), now),
        )

    log_lines: list[str] = [f"Starting deployment {deploy_id} for {proj.name} via {adapter.name}"]
    try:
        build_dir = _run_build_if_needed(proj, log_lines)
        with get_connection(home_dir) as conn:
            conn.execute(
                "UPDATE deployments SET status = 'deploying', build_output_path = ? WHERE id = ?",
                (str(build_dir), deploy_id),
            )

        result = adapter.deploy(proj, build_dir, deploy_id, cfg_dict, home_dir=home_dir)
        log_lines.extend(result.get("logs", []))
        log_path.write_text("\n".join(redact_secrets(l) for l in log_lines), encoding="utf-8")
        done_at = utc_now_iso()

        with get_connection(home_dir) as conn:
            conn.execute(
                """
                UPDATE deployments
                SET status = 'succeeded', target_url = ?, artifact_path = ?, completed_at = ?
                WHERE id = ?
                """,
                (result.get("target_url"), result.get("artifact_path"), done_at, deploy_id),
            )
        update_project_fields(proj.id, home_dir=home_dir, last_deployment_at=done_at)
        record_activity(
            "success",
            "deployment",
            "deploy",
            f"Deployed '{proj.name}' via {adapter.name} ({result.get('target_url')})",
            project_id=proj.id,
            home_dir=home_dir,
        )
        record_audit(
            actor,
            "deployment.deploy",
            "deployment",
            target_id=deploy_id,
            details={"adapter": adapter.name, "project_id": proj.id},
            home_dir=home_dir,
        )
    except Exception as exc:
        err = redact_secrets(str(exc))
        log_lines.append(f"[ERROR] {err}")
        log_path.write_text("\n".join(log_lines), encoding="utf-8")
        done_at = utc_now_iso()
        with get_connection(home_dir) as conn:
            conn.execute(
                "UPDATE deployments SET status = 'failed', error_message = ?, completed_at = ? WHERE id = ?",
                (err, done_at, deploy_id),
            )
        record_activity(
            "error",
            "deployment",
            "deploy.failed",
            f"Deployment failed for '{proj.name}': {err}",
            project_id=proj.id,
            home_dir=home_dir,
        )
        raise

    return get_deployment(deploy_id, home_dir)


def get_deployment(deploy_id: str, home_dir: Path | None = None) -> DeploymentRecord:
    with get_connection(home_dir) as conn:
        row = conn.execute("SELECT * FROM deployments WHERE id = ?", (deploy_id,)).fetchone()
    if not row:
        raise KeyError(f"Deployment not found: '{deploy_id}'")
    return DeploymentRecord(**dict(row))


def list_deployments(project_id: str | None = None, home_dir: Path | None = None) -> list[DeploymentRecord]:
    with get_connection(home_dir) as conn:
        if project_id:
            rows = conn.execute(
                "SELECT * FROM deployments WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM deployments ORDER BY created_at DESC").fetchall()
        return [DeploymentRecord(**dict(r)) for r in rows]


def rollback_deployment(
    deploy_id: str,
    confirmed: bool = False,
    actor: str = "cli",
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Rollback a local deployment to a previously succeeded release snapshot."""
    if not confirmed:
        raise PermissionError("Explicit user confirmation is required before rolling back a deployment.")

    target = get_deployment(deploy_id, home_dir)
    if target.adapter != "local":
        raise NotImplementedError(f"Rollback is currently supported for 'local' deployments (got '{target.adapter}').")
    if not target.artifact_path or not Path(target.artifact_path).exists():
        raise FileNotFoundError(f"Deployment artifact directory not found: {target.artifact_path}")

    cfg = load_config(home_dir)
    current_marker = Path(cfg.deployments_dir) / target.project_id / "CURRENT_RELEASE.txt"
    current_marker.parent.mkdir(parents=True, exist_ok=True)
    current_marker.write_text(f"{target.id}\n{target.artifact_path}\n", encoding="utf-8")

    with get_connection(home_dir) as conn:
        conn.execute(
            "UPDATE deployments SET status = 'rolled_back' WHERE project_id = ? AND status = 'succeeded' AND id != ?",
            (target.project_id, target.id),
        )
    record_activity(
        "warning",
        "deployment",
        "rollback",
        f"Rolled back local release for project {target.project_id} to deployment {target.id}",
        project_id=target.project_id,
        home_dir=home_dir,
    )
    record_audit(
        actor,
        "deployment.rollback",
        "deployment",
        target_id=target.id,
        home_dir=home_dir,
    )
    return {"rolled_back": True, "deployment_id": target.id, "artifact_path": target.artifact_path}
