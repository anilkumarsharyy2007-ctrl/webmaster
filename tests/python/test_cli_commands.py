"""CLI command runner tests via Typer CliRunner for all wm commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from webmaster_core.cli import app

runner = CliRunner()


def test_cli_full_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "wm_cli_home"
    monkeypatch.setenv("WEBMASTER_HOME", str(home))

    # init & version & config
    r_init = runner.invoke(app, ["init", "--json"])
    assert r_init.exit_code == 0, r_init.output
    assert json.loads(r_init.output)["ok"] is True

    r_ver = runner.invoke(app, ["version", "--json"])
    assert r_ver.exit_code == 0
    assert json.loads(r_ver.output)["version"] == "1.0.0"

    r_cfg = runner.invoke(app, ["config", "show", "--json"])
    assert r_cfg.exit_code == 0
    assert json.loads(r_cfg.output)["session_secret"] == "***REDACTED***"

    # add static site
    site = tmp_path / "cli_site"
    site.mkdir()
    (site / "index.html").write_text("<h1>CLI Test</h1>", encoding="utf-8")

    r_add = runner.invoke(app, ["add", str(site), "--name", "cli-site", "--json"])
    assert r_add.exit_code == 0, r_add.output
    proj_data = json.loads(r_add.output)
    assert proj_data["name"] == "cli-site"

    # list & inspect
    r_list = runner.invoke(app, ["list", "--json"])
    assert r_list.exit_code == 0
    assert len(json.loads(r_list.output)) == 1

    r_ins = runner.invoke(app, ["inspect", "cli-site", "--json"])
    assert r_ins.exit_code == 0
    assert json.loads(r_ins.output)["detected"]["framework"] == "Static HTML/CSS/JS"

    # install requires --yes in json mode
    r_inst_no = runner.invoke(app, ["install", "cli-site", "--json"])
    assert r_inst_no.exit_code == 2

    r_inst_yes = runner.invoke(app, ["install", "cli-site", "--yes", "--json"])
    assert r_inst_yes.exit_code == 0
    assert json.loads(r_inst_yes.output)["success"] is True

    # database create, list, test, integrity
    r_db = runner.invoke(app, ["database", "create", "cli_db", "--project", "cli-site", "--json"])
    assert r_db.exit_code == 0
    r_db_test = runner.invoke(app, ["database", "test", "cli_db", "--json"])
    assert r_db_test.exit_code == 0 and json.loads(r_db_test.output)["ok"] is True

    # storage summary & browse
    r_st = runner.invoke(app, ["storage", "summary", "--json"])
    assert r_st.exit_code == 0
    r_br = runner.invoke(app, ["storage", "browse", "--project", "cli-site", "--json"])
    assert r_br.exit_code == 0

    # start, status, stop
    r_start = runner.invoke(app, ["start", "cli-site", "--json"])
    assert r_start.exit_code == 0, r_start.output
    assert json.loads(r_start.output)["status"] == "running"

    r_status = runner.invoke(app, ["status", "cli-site", "--json"])
    assert r_status.exit_code == 0
    assert json.loads(r_status.output)[0]["status"] == "running"

    r_stop = runner.invoke(app, ["stop", "cli-site", "--json"])
    assert r_stop.exit_code == 0
    assert json.loads(r_stop.output)["status"] == "stopped"

    # backup & restore preview
    r_bkp = runner.invoke(app, ["backup", "--project", "cli-site", "--json"])
    assert r_bkp.exit_code == 0
    bkp_id = json.loads(r_bkp.output)["id"]

    r_prev = runner.invoke(app, ["restore", bkp_id, "--preview", "--json"])
    assert r_prev.exit_code == 0
    assert json.loads(r_prev.output)["verified"] is True

    # deploy, monitor, doctor, logs, update
    r_dep = runner.invoke(app, ["deploy", "cli-site", "--yes", "--json"])
    assert r_dep.exit_code == 0
    assert json.loads(r_dep.output)["status"] == "succeeded"

    r_mon = runner.invoke(app, ["monitor", "--json"])
    assert r_mon.exit_code == 0
    assert json.loads(r_mon.output)["overview"]["total_projects"] == 1

    r_doc = runner.invoke(app, ["doctor", "--json"])
    assert r_doc.exit_code == 0

    r_logs = runner.invoke(app, ["logs", "cli-site", "--json"])
    assert r_logs.exit_code == 0

    r_upd = runner.invoke(app, ["update", "--json"])
    assert r_upd.exit_code == 0

    r_rem = runner.invoke(app, ["remove", "cli-site", "--yes", "--json"])
    assert r_rem.exit_code == 0
    assert json.loads(r_rem.output)["removed"] is True
