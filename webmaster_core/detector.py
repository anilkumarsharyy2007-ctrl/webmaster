"""Universal Website Detection Engine with extensible plugin/adapter architecture."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from webmaster_core.models import DetectionResult


class ProjectAdapter(ABC):
    """Base class for framework/project detection and command generation adapters."""

    name: str = "base"
    framework: str = "unknown"
    priority: int = 100

    @abstractmethod
    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        """Inspect `project_dir` and return DetectionResult if this adapter matches."""


_ADAPTER_REGISTRY: list[ProjectAdapter] = []


def register_adapter(adapter: ProjectAdapter) -> None:
    """Register a custom or built-in ProjectAdapter plugin."""
    _ADAPTER_REGISTRY.append(adapter)
    _ADAPTER_REGISTRY.sort(key=lambda a: a.priority)


def get_registered_adapters() -> list[ProjectAdapter]:
    """Return registered adapters ordered by priority."""
    return list(_ADAPTER_REGISTRY)


def _read_package_json(project_dir: Path) -> dict[str, Any] | None:
    pkg_path = project_dir / "package.json"
    if not pkg_path.exists():
        return None
    try:
        return json.loads(pkg_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _detect_node_package_manager(project_dir: Path) -> str:
    if (project_dir / "pnpm-lock.yaml").exists():
        return "pnpm"
    if (project_dir / "yarn.lock").exists():
        return "yarn"
    if (project_dir / "bun.lockb").exists() or (project_dir / "bun.lock").exists():
        return "bun"
    return "npm"


def find_project_venv_python(project_dir: Path) -> Path | None:
    """Locate an existing virtual environment Python executable inside `project_dir`."""
    candidates = [
        project_dir / ".venv" / "Scripts" / "python.exe",
        project_dir / "venv" / "Scripts" / "python.exe",
        project_dir / "env" / "Scripts" / "python.exe",
        project_dir / ".venv" / "bin" / "python",
        project_dir / "venv" / "bin" / "python",
    ]
    for c in candidates:
        if c.exists() and c.is_file():
            return c
    return None


def _detect_python_install_command(project_dir: Path, pm: str) -> str | None:
    if (project_dir / "requirements.txt").exists():
        return "pip install -r requirements.txt"
    if (project_dir / "pyproject.toml").exists():
        if pm == "poetry":
            return "poetry install"
        if pm == "uv":
            return "uv sync"
        return "pip install -e ."
    if (project_dir / "Pipfile").exists():
        return "pipenv install"
    return None


def _detect_python_package_manager(project_dir: Path) -> str:
    if (project_dir / "poetry.lock").exists():
        return "poetry"
    if (project_dir / "uv.lock").exists():
        return "uv"
    if (project_dir / "Pipfile").exists():
        return "pipenv"
    return "pip"


def _find_env_files(project_dir: Path) -> list[str]:
    candidates = [".env", ".env.local", ".env.production", ".env.development", ".env.example"]
    return [name for name in candidates if (project_dir / name).exists()]


def _infer_node_db_deps(deps: dict[str, str]) -> list[str]:
    found: list[str] = []
    mapping = {
        "sqlite3": "sqlite",
        "better-sqlite3": "sqlite",
        "prisma": "prisma",
        "@prisma/client": "prisma",
        "pg": "postgresql",
        "postgres": "postgresql",
        "mysql": "mysql",
        "mysql2": "mysql",
        "mongoose": "mongodb",
        "mongodb": "mongodb",
        "sequelize": "sql",
        "typeorm": "sql",
        "drizzle-orm": "sql",
    }
    for pkg, db_type in mapping.items():
        if pkg in deps and db_type not in found:
            found.append(db_type)
    return found


def _infer_python_db_deps(req_text: str) -> list[str]:
    lower = req_text.lower()
    found: list[str] = []
    checks = [
        ("sqlite", "sqlite"),
        ("aiosqlite", "sqlite"),
        ("sqlalchemy", "sql"),
        ("psycopg", "postgresql"),
        ("asyncpg", "postgresql"),
        ("pymysql", "mysql"),
        ("mysqlclient", "mysql"),
        ("pymongo", "mongodb"),
    ]
    for token, db_type in checks:
        if token in lower and db_type not in found:
            found.append(db_type)
    return found


def _read_python_requirements(project_dir: Path) -> tuple[list[str], str]:
    manifests: list[str] = []
    combined = ""
    for fname in ["requirements.txt", "pyproject.toml", "Pipfile", "setup.py"]:
        fpath = project_dir / fname
        if fpath.exists():
            manifests.append(fname)
            try:
                combined += "\n" + fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass
    return manifests, combined


def _first_existing(project_dir: Path, candidates: list[str]) -> str | None:
    for rel in candidates:
        if (project_dir / rel).exists():
            return rel
    return None


def _node_install_cmd(pm: str) -> str:
    return f"{pm} install"


def _node_run_cmd(pm: str, script: str) -> str:
    if pm == "npm":
        return f"npm run {script}"
    return f"{pm} {script}"


class NextJsAdapter(ProjectAdapter):
    name = "nextjs"
    framework = "Next.js"
    priority = 10

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        pkg = context.get("package_json")
        if not pkg:
            return None
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        if "next" not in deps:
            return None
        pm = _detect_node_package_manager(project_dir)
        scripts = pkg.get("scripts", {})
        frontend_entry = _first_existing(
            project_dir,
            ["src/app/page.tsx", "src/app/page.jsx", "app/page.tsx", "app/page.jsx", "pages/index.tsx", "pages/index.js"],
        )
        return DetectionResult(
            project_path=str(project_dir),
            project_name=pkg.get("name") or project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            version=str(pkg.get("version") or "1.0.0"),
            package_manager=pm,
            dependency_manifests=[f for f in ["package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"] if (project_dir / f).exists()],
            frontend_entry=frontend_entry,
            backend_entry=_first_existing(project_dir, ["next.config.ts", "next.config.mjs", "next.config.js"]),
            install_command=_node_install_cmd(pm),
            build_command=_node_run_cmd(pm, "build") if "build" in scripts else f"{pm} exec next build",
            dev_command=_node_run_cmd(pm, "dev") if "dev" in scripts else f"{pm} exec next dev",
            prod_command=_node_run_cmd(pm, "start") if "start" in scripts else f"{pm} exec next start",
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_node_db_deps(deps),
            port_requirements=[3000],
            confidence=0.98,
        )


class ViteAdapter(ProjectAdapter):
    name = "vite"
    framework = "Vite"
    priority = 20

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        pkg = context.get("package_json")
        if not pkg:
            return None
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        has_vite_cfg = any((project_dir / f).exists() for f in ["vite.config.ts", "vite.config.js", "vite.config.mjs"])
        if "vite" not in deps and not has_vite_cfg:
            return None
        pm = _detect_node_package_manager(project_dir)
        scripts = pkg.get("scripts", {})
        fw = "React + Vite" if "react" in deps else "Vite"
        return DetectionResult(
            project_path=str(project_dir),
            project_name=pkg.get("name") or project_dir.name,
            framework=fw,
            adapter_name=self.name,
            version=str(pkg.get("version") or "1.0.0"),
            package_manager=pm,
            dependency_manifests=[f for f in ["package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"] if (project_dir / f).exists()],
            frontend_entry=_first_existing(project_dir, ["index.html", "src/main.tsx", "src/main.jsx", "src/main.ts"]),
            install_command=_node_install_cmd(pm),
            build_command=_node_run_cmd(pm, "build") if "build" in scripts else f"{pm} exec vite build",
            dev_command=_node_run_cmd(pm, "dev") if "dev" in scripts else f"{pm} exec vite --port {{PORT}}",
            prod_command=_node_run_cmd(pm, "preview") if "preview" in scripts else f"{pm} exec vite preview --port {{PORT}}",
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_node_db_deps(deps),
            port_requirements=[5173],
            confidence=0.95,
        )


class ReactAdapter(ProjectAdapter):
    name = "react"
    framework = "React"
    priority = 30

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        pkg = context.get("package_json")
        if not pkg:
            return None
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        if "react" not in deps and "react-scripts" not in deps:
            return None
        pm = _detect_node_package_manager(project_dir)
        scripts = pkg.get("scripts", {})
        return DetectionResult(
            project_path=str(project_dir),
            project_name=pkg.get("name") or project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            version=str(pkg.get("version") or "1.0.0"),
            package_manager=pm,
            dependency_manifests=[f for f in ["package.json", "package-lock.json", "yarn.lock"] if (project_dir / f).exists()],
            frontend_entry=_first_existing(project_dir, ["src/index.tsx", "src/index.jsx", "src/index.js", "public/index.html"]),
            install_command=_node_install_cmd(pm),
            build_command=_node_run_cmd(pm, "build") if "build" in scripts else None,
            dev_command=_node_run_cmd(pm, "start") if "start" in scripts else (_node_run_cmd(pm, "dev") if "dev" in scripts else None),
            prod_command=_node_run_cmd(pm, "start") if "start" in scripts else None,
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_node_db_deps(deps),
            port_requirements=[3000],
            confidence=0.90,
        )


class ExpressAdapter(ProjectAdapter):
    name = "express"
    framework = "Express.js"
    priority = 40

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        pkg = context.get("package_json")
        if not pkg:
            return None
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        if "express" not in deps:
            return None
        pm = _detect_node_package_manager(project_dir)
        scripts = pkg.get("scripts", {})
        entry = pkg.get("main") or _first_existing(
            project_dir, ["server.js", "app.js", "index.js", "src/index.js", "src/server.js", "dist/index.js"]
        )
        prod_cmd = _node_run_cmd(pm, "start") if "start" in scripts else (f"node {entry}" if entry else None)
        dev_cmd = _node_run_cmd(pm, "dev") if "dev" in scripts else prod_cmd
        return DetectionResult(
            project_path=str(project_dir),
            project_name=pkg.get("name") or project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            version=str(pkg.get("version") or "1.0.0"),
            package_manager=pm,
            dependency_manifests=[f for f in ["package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"] if (project_dir / f).exists()],
            backend_entry=entry,
            install_command=_node_install_cmd(pm),
            build_command=_node_run_cmd(pm, "build") if "build" in scripts else None,
            dev_command=dev_cmd,
            prod_command=prod_cmd,
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_node_db_deps(deps),
            port_requirements=[3000, 8080],
            confidence=0.94,
        )


class NodeJsAdapter(ProjectAdapter):
    name = "nodejs"
    framework = "Node.js"
    priority = 50

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        pkg = context.get("package_json")
        if not pkg:
            return None
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        pm = _detect_node_package_manager(project_dir)
        scripts = pkg.get("scripts", {})
        entry = pkg.get("main") or _first_existing(project_dir, ["index.js", "server.js", "app.js", "src/index.js"])
        prod_cmd = _node_run_cmd(pm, "start") if "start" in scripts else (f"node {entry}" if entry else None)
        dev_cmd = _node_run_cmd(pm, "dev") if "dev" in scripts else prod_cmd
        return DetectionResult(
            project_path=str(project_dir),
            project_name=pkg.get("name") or project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            version=str(pkg.get("version") or "1.0.0"),
            package_manager=pm,
            dependency_manifests=[f for f in ["package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock"] if (project_dir / f).exists()],
            backend_entry=entry,
            install_command=_node_install_cmd(pm),
            build_command=_node_run_cmd(pm, "build") if "build" in scripts else None,
            dev_command=dev_cmd,
            prod_command=prod_cmd,
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_node_db_deps(deps),
            port_requirements=[3000],
            confidence=0.85,
        )


class DjangoAdapter(ProjectAdapter):
    name = "django"
    framework = "Django"
    priority = 60

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        manifests, req_text = context["python_manifests"], context["python_text"]
        has_manage = (project_dir / "manage.py").exists()
        if not has_manage and "django" not in req_text.lower():
            return None
        pm = _detect_python_package_manager(project_dir)
        install_cmd = _detect_python_install_command(project_dir, pm)
        return DetectionResult(
            project_path=str(project_dir),
            project_name=project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            package_manager=pm,
            dependency_manifests=manifests,
            backend_entry="manage.py" if has_manage else None,
            install_command=install_cmd,
            dev_command="python manage.py runserver 127.0.0.1:{PORT}",
            prod_command="python manage.py runserver 127.0.0.1:{PORT}",
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_python_db_deps(req_text) or ["sqlite"],
            port_requirements=[8000],
            confidence=0.95,
        )


class FlaskAdapter(ProjectAdapter):
    name = "flask"
    framework = "Flask"
    priority = 70

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        manifests, req_text = context["python_manifests"], context["python_text"]
        entry = _first_existing(project_dir, ["app.py", "wsgi.py", "main.py", "run.py", "src/app.py"])
        entry_text = ""
        if entry:
            try:
                entry_text = (project_dir / entry).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass
        if "flask" not in req_text.lower() and "flask" not in entry_text.lower():
            return None
        pm = _detect_python_package_manager(project_dir)
        install_cmd = _detect_python_install_command(project_dir, pm)
        app_target = entry or "app.py"
        return DetectionResult(
            project_path=str(project_dir),
            project_name=project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            package_manager=pm,
            dependency_manifests=manifests,
            backend_entry=app_target,
            install_command=install_cmd,
            dev_command=f"python {app_target}",
            prod_command=f"python {app_target}",
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_python_db_deps(req_text),
            port_requirements=[5000],
            confidence=0.92,
        )


class PythonAppAdapter(ProjectAdapter):
    name = "python"
    framework = "Python"
    priority = 80

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        manifests, req_text = context["python_manifests"], context["python_text"]
        entry = _first_existing(
            project_dir,
            ["main.py", "app.py", "server.py", "run.py", "src/main.py", "app/main.py"],
        )
        if not manifests and not entry:
            return None

        pm = _detect_python_package_manager(project_dir)
        install_cmd = _detect_python_install_command(project_dir, pm)

        cmd: str | None = f"python {entry}" if entry else None
        warnings: list[str] = []

        if entry and ("uvicorn" in req_text.lower() or "fastapi" in req_text.lower()):
            entry_text = ""
            try:
                entry_text = (project_dir / entry).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass
            if "fastapi" in entry_text.lower() or "starlette" in entry_text.lower() or "uvicorn" in entry_text.lower():
                mod = entry.replace(".py", "").replace("/", ".").replace("\\", ".")
                cmd = f"uvicorn {mod}:app --host 127.0.0.1 --port {{PORT}}"
        elif not entry and (project_dir / "pyproject.toml").exists():
            # Check for [project.scripts] CLI entrypoint in pyproject.toml
            try:
                import tomllib

                pyproject_data = tomllib.loads((project_dir / "pyproject.toml").read_text(encoding="utf-8"))
                scripts_map = pyproject_data.get("project", {}).get("scripts", {})
                if isinstance(scripts_map, dict) and scripts_map:
                    first_script = next(iter(scripts_map.keys()))
                    entry = f"{first_script} ({scripts_map[first_script]})"
                    warnings.append(
                        f"Detected Python CLI package (script '{first_script}'), not a persistent web server; configure prod_command if it exposes an HTTP service."
                    )
            except Exception:
                pass

        if not cmd and not warnings:
            warnings.append("No Python HTTP server entry point (main.py/app.py/server.py) detected.")

        return DetectionResult(
            project_path=str(project_dir),
            project_name=project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            package_manager=pm,
            dependency_manifests=manifests,
            backend_entry=entry,
            install_command=install_cmd,
            dev_command=cmd,
            prod_command=cmd,
            env_files=_find_env_files(project_dir),
            database_dependencies=_infer_python_db_deps(req_text),
            port_requirements=[8000] if cmd else [],
            warnings=warnings,
            confidence=0.82,
        )


class FullStackSubdirAdapter(ProjectAdapter):
    """Detect multi-folder projects (e.g., frontend/ + backend/ or client/ + server/)."""

    name = "fullstack"
    framework = "Full-Stack Monorepo"
    priority = 85

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        if context.get("package_json") or context.get("python_manifests"):
            return None

        sub_candidates = ["backend", "server", "api", "frontend", "client", "web", "ui"]
        subprojects: list[dict[str, Any]] = []
        manifests: list[str] = []
        env_files = _find_env_files(project_dir)
        db_deps: list[str] = []
        frontend_entry: str | None = None
        backend_entry: str | None = None
        dev_cmd: str | None = None
        prod_cmd: str | None = None
        build_cmd: str | None = None
        ports: list[int] = []

        for sub_name in sub_candidates:
            sub_dir = project_dir / sub_name
            if not sub_dir.is_dir():
                continue
            # Avoid infinite recursion by matching root adapters on sub_dir directly
            sub_pkg = _read_package_json(sub_dir)
            sub_py_man, sub_py_txt = _read_python_requirements(sub_dir)
            sub_ctx = {
                "package_json": sub_pkg,
                "python_manifests": sub_py_man,
                "python_text": sub_py_txt,
            }
            matched: DetectionResult | None = None
            for adapter in get_registered_adapters():
                if adapter.name == self.name:
                    continue
                matched = adapter.detect(sub_dir, sub_ctx)
                if matched is not None:
                    break
            if not matched:
                continue

            subprojects.append(
                {
                    "subdir": sub_name,
                    "cwd": str(sub_dir),
                    "framework": matched.framework,
                    "package_manager": matched.package_manager,
                    "install_command": matched.install_command,
                    "build_command": matched.build_command,
                    "dev_command": matched.dev_command,
                    "prod_command": matched.prod_command,
                }
            )
            manifests.extend(f"{sub_name}/{m}" for m in matched.dependency_manifests)
            env_files.extend(f"{sub_name}/{e}" for e in matched.env_files if f"{sub_name}/{e}" not in env_files)
            for d in matched.database_dependencies:
                if d not in db_deps:
                    db_deps.append(d)
            if sub_name in {"frontend", "client", "web", "ui"}:
                frontend_entry = frontend_entry or (f"{sub_name}/{matched.frontend_entry}" if matched.frontend_entry else sub_name)
                if matched.build_command and not build_cmd:
                    build_cmd = matched.build_command
            else:
                backend_entry = backend_entry or (f"{sub_name}/{matched.backend_entry}" if matched.backend_entry else sub_name)
                if matched.prod_command and not prod_cmd:
                    prod_cmd = matched.prod_command
                if matched.dev_command and not dev_cmd:
                    dev_cmd = matched.dev_command
            ports.extend(matched.port_requirements)

        if not subprojects:
            return None

        frameworks = " + ".join(sp["framework"] for sp in subprojects)
        install_cmds = [sp["install_command"] for sp in subprojects if sp["install_command"]]
        return DetectionResult(
            project_path=str(project_dir),
            project_name=project_dir.name,
            framework=frameworks,
            adapter_name=self.name,
            package_manager=subprojects[0]["package_manager"],
            dependency_manifests=manifests,
            frontend_entry=frontend_entry,
            backend_entry=backend_entry,
            install_command=" ; ".join(install_cmds) if install_cmds else None,
            build_command=build_cmd,
            dev_command=dev_cmd or subprojects[0]["dev_command"],
            prod_command=prod_cmd or subprojects[0]["prod_command"],
            env_files=env_files,
            database_dependencies=db_deps,
            port_requirements=ports or [3000],
            metadata={"subprojects": subprojects},
            confidence=0.88,
        )


class StaticSiteAdapter(ProjectAdapter):
    name = "static"
    framework = "Static HTML/CSS/JS"
    priority = 90

    def detect(self, project_dir: Path, context: dict[str, Any]) -> DetectionResult | None:
        entry = _first_existing(project_dir, ["index.html", "public/index.html", "dist/index.html", "build/index.html"])
        if not entry:
            return None
        serve_dir = str(Path(entry).parent) if Path(entry).parent != Path(".") else "."
        cmd = f"python -m http.server {{PORT}} --bind 127.0.0.1 --directory {serve_dir}"
        return DetectionResult(
            project_path=str(project_dir),
            project_name=project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            package_manager=None,
            dependency_manifests=[],
            frontend_entry=entry,
            install_command=None,
            build_command=None,
            dev_command=cmd,
            prod_command=cmd,
            env_files=_find_env_files(project_dir),
            database_dependencies=[],
            port_requirements=[8080],
            confidence=0.80,
        )


def _register_builtin_adapters() -> None:
    if _ADAPTER_REGISTRY:
        return
    for adapter in [
        NextJsAdapter(),
        ViteAdapter(),
        ReactAdapter(),
        ExpressAdapter(),
        NodeJsAdapter(),
        DjangoAdapter(),
        FlaskAdapter(),
        PythonAppAdapter(),
        FullStackSubdirAdapter(),
        StaticSiteAdapter(),
    ]:
        register_adapter(adapter)


_register_builtin_adapters()


def detect_project(project_dir: Path | str) -> DetectionResult:
    """Detect project framework, package manager, entry points, commands, and requirements."""
    target = Path(project_dir).resolve()
    if not target.exists() or not target.is_dir():
        raise FileNotFoundError(f"Project directory does not exist: {target}")

    pkg = _read_package_json(target)
    py_manifests, py_text = _read_python_requirements(target)
    context: dict[str, Any] = {
        "package_json": pkg,
        "python_manifests": py_manifests,
        "python_text": py_text,
    }

    for adapter in get_registered_adapters():
        result = adapter.detect(target, context)
        if result is not None:
            # Sanitize project name
            result.project_name = re.sub(r"[^a-zA-Z0-9._-]+", "-", result.project_name).strip("-") or target.name
            return result

    return DetectionResult(
        project_path=str(target),
        project_name=target.name,
        framework="Unknown",
        adapter_name="unknown",
        env_files=_find_env_files(target),
        warnings=["Could not automatically match a supported framework. Configure commands manually."],
        confidence=0.1,
    )
