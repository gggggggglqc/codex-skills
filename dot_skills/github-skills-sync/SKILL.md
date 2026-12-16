---
name: github-skills-sync
description: "维护 Codex 与 Qoder 共用的 Skill 或配置时核对 chezmoi 本地副本，或按授权提交、同步到 GitHub。"
---

# GitHub Skills Sync

For a local edit, compare the changed files with their chezmoi sources. Preserve symlinks, private-file modes and unrelated local edits. Limit local updates to the affected files. Use `chezmoi source-path` to identify the actual mapping.

## GitHub sync

1. When GitHub publication is authorized, review the files and destination before running the full sync. The script mirrors endpoints, stages multiple directories, commits, and pushes. Use a scoped Git operation for a narrower authorization.

```bash
bash ~/.codex/skills/github-skills-sync/scripts/sync_skills_to_github.sh
```

2. If the chezmoi source repository has not been connected to GitHub yet, provide the remote URL:

```bash
bash ~/.codex/skills/github-skills-sync/scripts/sync_skills_to_github.sh --remote git@github.com:OWNER/REPO.git
```

3. Use a clear commit message when the user gives one:

```bash
bash ~/.codex/skills/github-skills-sync/scripts/sync_skills_to_github.sh --message "Update reconciliation skills"
```

## Safety Rules

- Review `chezmoi status` and the chezmoi source `git status` before pushing when changes look unexpected.
- Do not commit runtime logs, local environment files, caches, credentials, or generated temporary output.
- Never commit `~/.codex/auth.json`, `~/.qoderwork/.auth`, session history, sqlite databases, logs, caches, generated images, plugin caches, projects, todos, or temporary directories.
- Treat skill-local private records such as `private_qa_records.json` and dynamic `qa_records.json` as sensitive or dynamic data: do not sync them, and remove any previously tracked copies from the source repo before committing.
- Codex config sync is intentionally allowlisted: `config.toml`, `AGENTS.md`, `chrome-native-hosts-v2.json`, and `automations/*/automation.toml`.
- Qoder config sync is intentionally allowlisted: `.qoder.json`, `.config.json`, `commands/create-command.md`, and `permission-match-for-bash/safe-alias-scripts/safe_rm.sh`.
- Treat `.codex-global-state.json`, `private_config.toml`, and `mcp-adaptor.config` as sensitive or dynamic local state: do not sync them, and remove any previously tracked copies from the source repo before committing.
- The default shared directory is `~/.skills`, mapped to `dot_skills/` in the chezmoi source. Check overrides before syncing. If the same skill exists in more than one tool, the directory with the newest file modification time wins.
- Run `scripts/sync_shared_skills.sh --apply-to-endpoints` to mirror the shared directory back into `~/.codex/skills`, `~/.qoderwork/skills`, and the Qoder Desktop endpoint `~/.qoder/skills`. The Qoder Desktop copy is endpoint-only: it is mirrored from the shared set and never pushed to GitHub directly.
- By default, keep `.system/` excluded because those are bundled system skills, not user-maintained skills.
- If the user explicitly wants bundled system skills included too, run the script with `--include-system`.
- If pushing fails because no remote exists or authentication is missing, leave the local commit intact and tell the user what remote or login step is needed.

## Script

Use `scripts/sync_skills_to_github.sh` for the whole operation. The script initializes chezmoi if needed, merges skills by name into the configured shared directory, mirrors them to both tools, adds allowlisted Codex/Qoder config files into chezmoi source state, commits source changes, and pushes when a remote is configured.
