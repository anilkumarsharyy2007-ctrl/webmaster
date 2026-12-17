"""Comprehensive tests covering Phases 2-6: Detection, Registry, Installer, DB, Storage, Process, Backup."""

from __future__ import annotations

import json
import sqlite3
import time
import urllib.request
from pathlib import Path

import pytest

from webmaster_core.backup_engine import (
    create_backup,
    list_backups,
    preview_restore,
    restore_backup,
    verify_backup,
)
from webmaster_core.database_manager import (
    apply_sqlite_migration,
    check_database_integrity,
    create_sqlite_database,
    delete_database,
    inspect_database_tables,
    test_database_connection as check_db_conn,
)
from webmaster_core.deployment_engine import deploy_project, list_deployments, rollback_deployment
from webmaster_core.detector import ProjectAdapter, detect_project, register_adapter
from webmaster_core.doctor import run_diagnostics
from webmaster_core.installer_engine import build_installation_plan, execute_installation_plan
from webmaster_core.models import DetectionResult
from webmaster_core.monitor import get_system_metrics
from webmaster_core.process_manager import (
    read_project_logs,
    restart_project,
    start_project,
    stop_project,
    sync_process_state,
)
from webmaster_core.registry import (
    create_project_from_template,
    get_project,
    list_projects,
    register_project,
    redetect_project,
    read_project_env,
    remove_project,
    save_project_env,
)
from webmaster_core.security import SecurityError
from webmaster_core.storage_manager import (
    browse_directory,
    copy_entry,
    delete_entry,
    find_duplicate_files,
    get_storage_summary,
    move_entry,
    rename_entry,
    search_files,
    upload_file,
)


@pytest.fixture()
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "wm_home"
    monkeypatch.setenv("WEBMASTER_HOME", str(home))
    return home


def test_universal_framework_detection(tmp_path: Path) -> None:
    # Next.js
    next_dir = tmp_path / "next_app"
    next_dir.mkdir()
    (next_dir / "package.json").write_text(
        json.dumps({"name": "my-next", "dependencies": {"next": "15.0.0", "react": "19.0.0", "pg": "8.0.0"}, "scripts": {"dev": "next dev", "build": "next build", "start": "next start"}}),
        encoding="utf-8",
    )
    res_next = detect_project(next_dir)
    assert res_next.framework == "Next.js"
    assert "postgresql" in res_next.database_dependencies

    # Vite
    vite_dir = tmp_path / "vite_app"
    vite_dir.mkdir()
    (vite_dir / "package.json").write_text(
        json.dumps({"name": "my-vite", "dependencies": {"react": "18.3.1"}, "devDependencies": {"vite": "6.0.0"}, "scripts": {"dev": "vite", "build": "vite build"}}),
        encoding="utf-8",
    )
    assert detect_project(vite_dir).framework == "React + Vite"

    # Express
    exp_dir = tmp_path / "exp_app"
    exp_dir.mkdir()
    (exp_dir / "package.json").write_text(
        json.dumps({"name": "my-api", "main": "server.js", "dependencies": {"express": "4.21.0", "sqlite3": "5.1.0"}}),
        encoding="utf-8",
    )
    (exp_dir / "server.js").write_text("console.log('hi')", encoding="utf-8")
    res_exp = detect_project(exp_dir)
    assert res_exp.framework == "Express.js"
    assert res_exp.backend_entry == "server.js"

    # Django
    dj_dir = tmp_path / "dj_app"
    dj_dir.mkdir()
    (dj_dir / "manage.py").write_text("# django", encoding="utf-8")
    (dj_dir / "requirements.txt").write_text("Django>=5.0\n", encoding="utf-8")
    assert detect_project(dj_dir).framework == "Django"

    # Flask
    fl_dir = tmp_path / "fl_app"
    fl_dir.mkdir()
    (fl_dir / "requirements.txt").write_text("Flask>=3.0\n", encoding="utf-8")
    (fl_dir / "app.py").write_text("from flask import Flask\n", encoding="utf-8")
    assert detect_project(fl_dir).framework == "Flask"

    # Static
    st_dir = tmp_path / "st_app"
    st_dir.mkdir()
    (st_dir / "index.html").write_text("<h1>Hello</h1>", encoding="utf-8")
    assert detect_project(st_dir).framework == "Static HTML/CSS/JS"

    # Python pyproject.toml CLI package with uvicorn dependency but no main.py
    py_cli = tmp_path / "py_cli_pkg"
    py_cli.mkdir()
    (py_cli / "pyproject.toml").write_text(
        '[project]\nname = "mycli"\ndependencies = ["uvicorn==0.30.0"]\n[project.scripts]\nmycli = "mycli.cli:main"\n',
        encoding="utf-8",
    )
    res_py = detect_project(py_cli)
    assert res_py.framework == "Python"
    assert res_py.install_command == "pip install -e ."
    assert res_py.prod_command is None
    assert "mycli" in (res_py.backend_entry or "")

    # Full-stack monorepo (frontend/ + backend/ without root package.json)
    mono = tmp_path / "fullstack_mono"
    (mono / "backend").mkdir(parents=True)
    (mono / "frontend").mkdir(parents=True)
    (mono / "backend" / "package.json").write_text(
        json.dumps({"name": "api", "main": "server.js", "dependencies": {"express": "4.21.0"}}),
        encoding="utf-8",
    )
    (mono / "backend" / "server.js").write_text("console.log('api')", encoding="utf-8")
    (mono / "frontend" / "package.json").write_text(
        json.dumps({"name": "web", "dependencies": {"react": "18.3.1"}, "devDependencies": {"vite": "6.0.0"}}),
        encoding="utf-8",
    )
    res_mono = detect_project(mono)
    assert "Express.js" in res_mono.framework and "Vite" in res_mono.framework
    mono_plan = build_installation_plan(mono)
    assert len(mono_plan.steps) == 2
    assert mono_plan.steps[0].cwd.endswith("backend")
    assert mono_plan.steps[1].cwd.endswith("frontend")

    # Extensible custom adapter
    class AstroAdapter(ProjectAdapter):
        name = "astro"
        framework = "Astro"
        priority = 5

        def detect(self, project_dir: Path, context: dict) -> DetectionResult | None:
            if (project_dir / "astro.config.mjs").exists():
                return DetectionResult(project_path=str(project_dir), project_name=project_dir.name, framework="Astro", adapter_name="astro")
            return None

    register_adapter(AstroAdapter())
    astro_dir = tmp_path / "astro_app"
    astro_dir.mkdir()
    (astro_dir / "astro.config.mjs").write_text("export default {}", encoding="utf-8")
    assert detect_project(astro_dir).framework == "Astro"


def test_real_website_lifecycle_install_run_db_storage_backup_deploy(isolated_home: Path, tmp_path: Path) -> None:
    # 1. Create a real static/python website and ensure existing files are not modified
    site_dir = tmp_path / "real_site"
    proj = create_project_from_template("demo-site", "static", site_dir)
    assert proj.framework == "Static HTML/CSS/JS"
    assert (site_dir / "index.html").exists()
    original_html = (site_dir / "index.html").read_text(encoding="utf-8")

    # Re-verify registration list
    assert len(list_projects()) == 1
    assert get_project("demo-site").id == proj.id

    # 2. Installation plan requires explicit approval
    plan = build_installation_plan(proj.id)
    assert len(plan.steps) == 1
    with pytest.raises(PermissionError):
        execute_installation_plan(proj.id, approved=False)
    inst_res = execute_installation_plan(proj.id, approved=True)
    assert inst_res["success"] is True

    # Ensure source code untouched
    assert (site_dir / "index.html").read_text(encoding="utf-8") == original_html

    # 3. Start real website process on Windows and verify HTTP response
    proc_state = start_project(proj.id)
    assert proc_state["status"] == "running"
    assert proc_state["pid"] is not None
    url = proc_state["url"]
    assert url.startswith("http://127.0.0.1:")

    try:
        # Verify real HTTP GET works
        time.sleep(0.3)
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "demo-site" in body

        # Restart works
        restarted = restart_project(proj.id)
        assert restarted["status"] == "running"
        assert restarted["restart_count"] == 1
    finally:
        stopped = stop_project(proj.id)
        assert stopped["status"] == "stopped"

    logs = read_project_logs(proj.id)
    assert "stdout" in logs and "stderr" in logs

    # 4. Local SQLite database management (isolated from internal webmaster.db)
    db_rec = create_sqlite_database("demo_db", project_identifier=proj.id)
    assert db_rec.file_path is not None
    assert Path(db_rec.file_path).exists()
    conn_test = check_db_conn("demo_db")
    assert conn_test["ok"] is True

    mig = apply_sqlite_migration(
        "demo_db",
        "001_create_posts",
        "CREATE TABLE posts (id INTEGER PRIMARY KEY, title TEXT NOT NULL); INSERT INTO posts (title) VALUES ('Hello');",
    )
    assert mig["applied"] is True
    tables = inspect_database_tables("demo_db")
    table_names = [t["table"] for t in tables["tables"]]
    assert "posts" in table_names
    assert check_database_integrity("demo_db")["ok"] is True

    # 5. Local Storage operations & path traversal protection
    up1 = upload_file("assets/logo.txt", b"WEBMASTER_LOGO_BYTES", project_identifier=proj.id)
    assert up1["size_bytes"] == len(b"WEBMASTER_LOGO_BYTES")
    copy_entry("assets/logo.txt", "assets/logo_copy.txt", project_identifier=proj.id)
    dups = find_duplicate_files(project_identifier=proj.id)
    assert len(dups) == 1 and dups[0]["count"] == 2

    rename_entry("assets/logo_copy.txt", "logo_renamed.txt", project_identifier=proj.id)
    move_entry("assets/logo_renamed.txt", "assets/archive/logo_renamed.txt", project_identifier=proj.id)
    found = search_files("logo_renamed", project_identifier=proj.id)
    assert len(found) == 1

    with pytest.raises(SecurityError):
        browse_directory("../../etc", project_identifier=proj.id)

    with pytest.raises(PermissionError):
        delete_entry("assets/archive/logo_renamed.txt", project_identifier=proj.id, confirmed=False)
    delete_entry("assets/archive/logo_renamed.txt", project_identifier=proj.id, confirmed=True)
    assert get_storage_summary()["total_bytes"] > 0

    # 6. Backup & Restore Engine
    bkp = create_backup(backup_type="full", project_identifier=proj.id, notes="test snapshot")
    assert bkp.verified == 1
    assert verify_backup(bkp.id)["ok"] is True
    prev = preview_restore(bkp.id)
    assert prev["verified"] is True
    assert prev["file_count"] >= 4

    alt_restore = tmp_path / "restored_copy"
    with pytest.raises(PermissionError):
        restore_backup(bkp.id, target_dir=alt_restore, confirmed=False)
    restored = restore_backup(bkp.id, target_dir=alt_restore, confirmed=True)
    assert restored["restored"] is True
    assert (alt_restore / "index.html").exists()
    assert (alt_restore / "database" / "demo_db.db").exists()

    # Corrupt archive detection
    Path(bkp.archive_path).write_bytes(b"corrupted")
    assert verify_backup(bkp.id)["ok"] is False

    # 7. Deployment & Rollback
    dep1 = deploy_project(proj.id, adapter_name="local", confirmed=True)
    dep2 = deploy_project(proj.id, adapter_name="local", confirmed=True)
    assert dep1.status == "succeeded" and dep2.status == "succeeded"
    assert len(list_deployments(proj.id)) == 2
    rb = rollback_deployment(dep1.id, confirmed=True)
    assert rb["rolled_back"] is True

    # 8. Monitor & Doctor
    metrics = get_system_metrics()
    assert metrics["overview"]["total_projects"] == 1
    assert metrics["overview"]["database_count"] == 1
    diag = run_diagnostics()
    assert diag["issue_count"] >= 1  # detects the intentionally corrupted backup we created above!

    # 9. Safe deletion gates
    with pytest.raises(PermissionError):
        delete_database("demo_db", delete_file=True, confirmed=False)
    delete_database("demo_db", delete_file=True, confirmed=True)

    # Also verify Python .venv plan generation and .env read/save + redetect
    py_proj_dir = tmp_path / "py_venv_site"
    py_proj_dir.mkdir()
    (py_proj_dir / "requirements.txt").write_text("", encoding="utf-8")
    (py_proj_dir / ".env.example").write_text("API_KEY=demo\n", encoding="utf-8")
    (py_proj_dir / "app.py").write_text("print('ok')\n", encoding="utf-8")
    py_proj = register_project(py_proj_dir)
    py_plan = build_installation_plan(py_proj.id)
    assert any("venv" in s.title.lower() for s in py_plan.steps)
    env_info = read_project_env(py_proj.id)
    assert env_info["exists"] is False and env_info["source"] == ".env.example"
    save_project_env(py_proj.id, "API_KEY=real_val\n")
    assert (py_proj_dir / ".env").exists()
    refreshed = redetect_project(py_proj.id)
    assert refreshed.env_file == ".env"

    rem = remove_project(proj.id, delete_files=False, confirmed=True)
    assert rem["removed"] is True and rem["deleted_files"] is False
    assert (site_dir / "index.html").exists()  # source files preserved!


def test_register_existing_external_project_preserves_files(isolated_home: Path, tmp_path: Path) -> None:
    ext = tmp_path / "existing_flask"
    ext.mkdir()
    (ext / "requirements.txt").write_text("Flask>=3.0\n", encoding="utf-8")
    (ext / "app.py").write_text(
        "import os\nfrom flask import Flask\napp = Flask(__name__)\n@app.get('/')\ndef hi(): return 'ok'\nif __name__ == '__main__': app.run(host='127.0.0.1', port=int(os.environ['PORT']))\n",
        encoding="utf-8",
    )
    proj = register_project(ext)
    assert proj.framework == "Flask"
    assert (ext / "app.py").exists()

    # Run the real Flask app!
    state = start_project(proj.id)
    assert state["status"] == "running"
    try:
        time.sleep(0.5)
        with urllib.request.urlopen(state["url"], timeout=5) as resp:
            assert resp.status == 200
            assert resp.read().decode("utf-8") == "ok"
    finally:
        stop_project(proj.id)
