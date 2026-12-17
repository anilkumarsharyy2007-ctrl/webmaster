# Developer Extension Guide

## Adding a New Framework Detection Adapter

Subclass `ProjectAdapter` in `webmaster_core/detector.py` (or register dynamically via `register_adapter()`):

```python
from pathlib import Path
from webmaster_core.detector import ProjectAdapter, register_adapter
from webmaster_core.models import DetectionResult

class AstroAdapter(ProjectAdapter):
    name = "astro"
    framework = "Astro"
    priority = 15  # Lower runs earlier

    def detect(self, project_dir: Path, context: dict) -> DetectionResult | None:
        if not (project_dir / "astro.config.mjs").exists():
            return None
        return DetectionResult(
            project_path=str(project_dir),
            project_name=project_dir.name,
            framework=self.framework,
            adapter_name=self.name,
            package_manager="npm",
            install_command="npm install",
            build_command="npm run build",
            dev_command="npm run dev",
            prod_command="npm run preview",
            port_requirements=[4321],
        )

register_adapter(AstroAdapter())
```

## Adding a New Deployment Adapter

Subclass `DeploymentAdapter` in `webmaster_core/deployment_engine.py` and register it in `_DEPLOY_ADAPTERS`:

- Implement `validate_prerequisites(project, config)` to check CLI tools and environment credentials without hardcoding secrets.
- Implement `deploy(project, build_dir, deploy_id, config, home_dir)` returning `target_url`, `artifact_path`, and `logs`.

## Adding a New Database Adapter

Subclass `DatabaseAdapter` in `webmaster_core/database_manager.py` and implement `test_connection`, `inspect_tables`, and `integrity_check`, then register it in `_DB_ADAPTERS`.
