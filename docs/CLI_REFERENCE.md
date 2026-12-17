# CMD Command Reference (`wm`)

All commands support `--json` for machine-readable output and `--help` for detailed usage.

| Command | Description |
| :--- | :--- |
| `wm init` | Initialize directories, `config.json`, and SQLite metadata DB |
| `wm version` | Display WEBMASTER CLI and Python runtime versions |
| `wm help [CMD]` | Show general or command-specific help |
| `wm dashboard [--port 4310] [--no-open]` | Start the Node.js API & React dashboard on `127.0.0.1` |
| `wm add <PATH> [--name] [--port] [--template]` | Register an existing website or create from template (`static`, `express`, `flask`, `react-vite`) |
| `wm remove <PROJECT> [--delete-files] [--yes]` | Unregister a project (files preserved unless `--delete-files` is confirmed) |
| `wm list` | List all registered websites with status, port, and size |
| `wm inspect [TARGET]` | Inspect framework, entry points, commands, manifests, and DB dependencies |
| `wm install [PROJECT] [--build] [--plan-only] [--yes]` | Show detected installation plan, request approval, and install |
| `wm start [PROJECT] [--mode prod\|dev] [--port]` | Start website as a detached Windows background process |
| `wm stop [PROJECT]` | Stop only the managed child process tree for the project |
| `wm restart [PROJECT] [--mode prod\|dev]` | Restart a managed website process |
| `wm status [PROJECT]` | Show live PID, port, uptime, and URL for managed processes |
| `wm database <create\|register\|list\|test\|inspect\|integrity\|migrate\|delete>` | Manage isolated local SQLite databases and extensible adapters |
| `wm storage <summary\|browse\|props\|upload\|rename\|move\|copy\|delete\|search\|duplicates\|missing\|set-path>` | Manage local files, hashes, duplicates, and storage consumption |
| `wm backup [--project] [--database] [--type full\|database\|storage] [--list] [--verify ID]` | Create, list, or verify SHA-256 ZIP backup archives |
| `wm restore <BACKUP_ID> [--target DIR] [--overwrite] [--preview] [--yes]` | Preview and restore a verified backup archive |
| `wm logs [PROJECT] [--lines N] [--level]` | View project stdout/stderr logs or structured system logs |
| `wm monitor` | Show real-time CPU, RAM, disk, process, DB, and storage metrics |
| `wm deploy <PROJECT> [--adapter local\|vercel\|netlify\|firebase\|ftp\|sftp] [--history] [--rollback ID] [--yes]` | Build, deploy, inspect history, or rollback local releases |
| `wm update [PROJECT] [--yes]` | Update project dependencies or inspect platform git status |
| `wm doctor` | Run diagnostic checks and print causes, fixes, and retry commands |
| `wm config <show\|set KEY VALUE>` | View or update persistent WEBMASTER settings |
| `wm drive <status\|mount\|unmount\|storage\|create-folder\|desktop\|backup\|check>` | Manage WEBMASTER DRIVE (`W:\` WinFsp/fallback virtual drive, `D:\WEBMASTER-DATA`, 15 GB quota, and Desktop junction) |
| `wm uninstall [--purge-data] [--yes]` | Remove `wm` PATH registration and shortcuts |
