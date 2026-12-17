"""Starter project templates for `wm add --template` or Dashboard template creation."""

from __future__ import annotations

import json
from pathlib import Path

from webmaster_core.security import validate_safe_name


AVAILABLE_TEMPLATES = ("static", "express", "flask", "react-vite")


def scaffold_template(template: str, target_dir: Path, project_name: str) -> Path:
    """Create a real runnable starter project in `target_dir`."""
    safe_name = validate_safe_name(project_name, "project name")
    tmpl = template.strip().lower()
    if tmpl not in AVAILABLE_TEMPLATES:
        raise ValueError(f"Unsupported template '{template}'. Choose from: {', '.join(AVAILABLE_TEMPLATES)}")

    if target_dir.exists() and any(target_dir.iterdir()):
        raise FileExistsError(f"Destination directory '{target_dir}' already exists and is not empty.")

    target_dir.mkdir(parents=True, exist_ok=True)

    if tmpl == "static":
        (target_dir / "index.html").write_text(
            f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_name}</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <main class="card">
    <h1>{safe_name}</h1>
    <p>Managed by WEBMASTER CLI.</p>
    <button id="ping-btn">Check Status</button>
    <p id="status-msg"></p>
  </main>
  <script src="app.js"></script>
</body>
</html>
""",
            encoding="utf-8",
        )
        (target_dir / "styles.css").write_text(
            """body { font-family: system-ui, sans-serif; background: #0b1020; color: #e2e8f0; display: grid; place-items: center; min-height: 100vh; margin: 0; }
.card { background: #131b31; border: 1px solid #263556; border-radius: 14px; padding: 2rem; max-width: 480px; text-align: center; }
button { background: #38bdf8; color: #08101e; border: 0; padding: 0.6rem 1.2rem; border-radius: 8px; font-weight: 600; cursor: pointer; }
""",
            encoding="utf-8",
        )
        (target_dir / "app.js").write_text(
            """document.getElementById('ping-btn').addEventListener('click', () => {
  document.getElementById('status-msg').textContent = 'Live at ' + new Date().toLocaleTimeString();
});
""",
            encoding="utf-8",
        )

    elif tmpl == "express":
        pkg = {
            "name": safe_name,
            "version": "1.0.0",
            "main": "server.js",
            "scripts": {"start": "node server.js"},
            "dependencies": {"express": "^4.21.2"},
        }
        (target_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")
        (target_dir / "server.js").write_text(
            f"""const express = require('express');
const app = express();
const PORT = process.env.PORT || 3000;

app.get('/health', (_req, res) => {{
  res.json({{ status: 'ok', service: '{safe_name}' }});
}});

app.get('/', (_req, res) => {{
  res.send('<h1>{safe_name} (Express)</h1><p>Running under WEBMASTER CLI.</p>');
}});

app.listen(PORT, '127.0.0.1', () => {{
  console.log(`{safe_name} listening on http://127.0.0.1:${{PORT}}`);
}});
""",
            encoding="utf-8",
        )

    elif tmpl == "flask":
        (target_dir / "requirements.txt").write_text("Flask>=3.0.0\n", encoding="utf-8")
        (target_dir / "app.py").write_text(
            f"""import os
from flask import Flask, jsonify

app = Flask(__name__)

@app.route("/health")
def health():
    return jsonify({{"status": "ok", "service": "{safe_name}"}})

@app.route("/")
def index():
    return "<h1>{safe_name} (Flask)</h1><p>Running under WEBMASTER CLI.</p>"

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port)
""",
            encoding="utf-8",
        )

    elif tmpl == "react-vite":
        pkg = {
            "name": safe_name,
            "version": "1.0.0",
            "private": True,
            "type": "module",
            "scripts": {
                "dev": "vite",
                "build": "vite build",
                "preview": "vite preview",
            },
            "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
            "devDependencies": {"@vitejs/plugin-react": "^4.3.4", "vite": "^6.0.0"},
        }
        (target_dir / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")
        (target_dir / "index.html").write_text(
            f"""<!doctype html>
<html lang="en">
<head><meta charset="UTF-8" /><title>{safe_name}</title></head>
<body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body>
</html>
""",
            encoding="utf-8",
        )
        (target_dir / "src").mkdir(parents=True, exist_ok=True)
        (target_dir / "src" / "main.jsx").write_text(
            f"""import React from 'react';
import {{ createRoot }} from 'react-dom/client';

createRoot(document.getElementById('root')).render(
  <div style={{{{ fontFamily: 'sans-serif', padding: 32 }}}}>
    <h1>{safe_name} (React + Vite)</h1>
    <p>Managed by WEBMASTER CLI</p>
  </div>
);
""",
            encoding="utf-8",
        )

    return target_dir
