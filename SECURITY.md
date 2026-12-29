# Security policy

## Supported versions

Security fixes target the latest commit on [main](https://github.com/ahmed-145/Nazir/tree/main). There is no separate backport commitment for older revisions, tags or feature branches.

## Report a problem privately

Email the maintainer directly. To find the address used for this project's commits, run
`git show -s --format='%an <%ae>' 7e5e354` in a checkout containing that commit.
If the commit is unavailable, check the author of the latest maintainer commit on main.
Please keep sensitive details out of public issues and pull requests.

Include the affected revision, operating system, enabled services, steps to reproduce with dummy data, and expected and observed impact. Remove keys, session IDs, prompts and private paths from excerpts. Avoid sending raw logs or checkpoints.

## What runs on your machine

Treat the checkout, MCP client, task queue, local configuration and model tools as trusted. Use a dedicated unprivileged account or disposable VM for unfamiliar work. Keep unrelated credentials and writable directories out of reach.

Nazir exposes 26 MCP tools over stdio. They can read and overwrite files, stage and commit changes, manipulate stashes, run tests and scripts, launch model workflows and save session state. A trusted client can still pass along hostile instructions from a file or model response. Do not expose the server to untrusted clients.

The optional systemd user services run unattended as your account. The launcher sources configuration from `.env`, reads tasks from `memory/current_task.md` and invokes Claude with `--dangerously-skip-permissions`. The Gemini runner uses `--yolo`. Anyone who can edit those inputs or executable project files may influence what runs with your permissions. Installing the Desktop Commander wrapper and loading its AppArmor profile require administrator access.

## What the nine controls cover

1. **Paths.** [validate_path](security/validate_path.py) resolves symlinks and rejects paths outside `NAZIR_PROJECT_ROOT` (the checkout by default). This only covers callers that use it. It permits sensitive files inside the root and cannot prevent a path changing after validation.
2. **Shell tool.** [run_command](mcp_server/tools/shell.py) checks the working directory and runs fixed executables directly with a minimal environment. It accepts `echo` with arguments and argument-free `pwd` or `ls`. Shell expansion and pipelines are unavailable here. Other tools have separate execution paths.
3. **Desktop Commander.** The [wrapper](security/dcm-node) requires the [rendered profile](security/apparmor/nazir-desktop-cmd) to be loaded. In enforcing mode it allows project and temporary file writes, denies access to the root .env file and the user's SSH and GnuPG directories, and denies writes under the project's .git directory. A plain Node launch bypasses the wrapper. The profile does not confine the Python server or agent services.
4. **Gemini command policy.** This checkout ships no Gemini policy TOML. Verify any locally installed policy before relying on it. Nazir itself does not block curl, wget or sudo in Gemini sessions.
5. **Telemetry.** The [runner](orchestrator/gemini_runner.py) sets `GEMINI_TELEMETRY_ENABLED=false` for its Gemini processes. This requests that optional telemetry be disabled. Prompts and selected context still go to the provider for inference.
6. **Discovery.** [.geminiignore](.geminiignore) lists files such as .env, logs and dependencies for Gemini to skip during discovery. It cannot prevent a program reading them or guarantee a quota limit.
7. **Heartbeat.** The [daemon](heartbeat/daemon.py) checks for a heartbeat older than five minutes, skips tasks marked DONE, IDLE or PAUSE, and attempts recovery by stashing tracked edits, writing a recovery task and restarting the user service. On the third consecutive stale failure it writes a pause request. A responsive agent can still loop, spend money or perform harmful actions.
8. **Git recovery.** [Recovery](heartbeat/rollback.py) defers restart if stashing fails. Stashes can include your own tracked edits. Untracked and ignored files are excluded. Tasks need not produce commits, and Git cannot reverse network requests, charges or changes outside the repository.
9. **Secret checks.** No pre-commit scanner is distributed here. Locally installed pattern checks can miss secrets or be skipped. Review staged changes, logs and checkpoints before sharing. Revoke any exposed credential even if you later remove the file.

## Execution and data limits

Only the [Python run_script tool](mcp_server/tools/code.py) uses Bubblewrap. It requires namespace support, drops capabilities and runs system Python with a read-only checkout at /project, private /tmp and no host network. It has no unsandboxed fallback. Code can still read checkout secrets and return them in output.

MCP pytest, pipeline test commands and model CLIs run as the launching user. Tests can execute arbitrary code during collection. These controls do not prevent prompt injection, data disclosure to model providers, resource exhaustion or changes to accessible files. Review tasks and code before enabling unattended execution. Keep independent backups.
