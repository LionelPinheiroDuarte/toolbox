# sync

**What it does:** Uploads Claude memory files, Claude skills, journal Markdown notes, the CV project and the `pass` password store to Nextcloud via WebDAV. Credentials are stored in the system keyring (never in plaintext).

![x sync demo](../../../assets/sync.gif)

**Sources synced:**
- `~/.claude/CLAUDE.md`
- `~/.claude/projects/<user>/memory/*.md`
- `~/documents/journal/YYYY-MM-DD.md` and `tasks.md`
- `~/documents/journal/notes/*.md` (topic notes)
- `~/documents/cv/*` (profile.yaml, template.tex, generated PDFs)
- `~/.claude/agents/cv-generator.md` and `ats-advisor.md` (the CV agents)
- `~/.claude/skills/**` (recursive — skill folders can contain subdirectories like `references/`)
- `~/.password-store/**` (or `$PASSWORD_STORE_DIR`): every `*.gpg` entry and `.gpg-id`, recursive; a `.git/` folder and other files are left out

**Destinations on Nextcloud:**
- `backups/claude-memory/`
- `backups/journal/` (+ `backups/journal/notes/`)
- `backups/cv/` (+ `backups/cv/agents/`)
- `backups/skills/` (mirrors the local folder structure)
- `backups/pass/` (mirrors the store's folders)

**First-time setup:**
```bash
x sync --configure
# prompts for: Nextcloud URL, username, app password
# app password: Nextcloud → Settings → Security → App passwords
```

**Usage:**
```bash
x sync              # sync everything
x sync --claude     # Claude memory files only
x sync --journal    # journal notes only
x sync --cv         # CV project only (profile, template, PDFs, agents)
x sync --skills     # Claude skills only
x sync --pass       # pass store only
x sync --restore    # restore everything from Nextcloud to local
x sync --restore --claude   # restore Claude memory only
x sync --restore --journal  # restore journal only
x sync --restore --cv       # restore CV project only
x sync --restore --skills   # restore Claude skills only
x sync --restore --pass     # restore the pass store only
```

**Restoring on a new machine:**
```bash
x sync --configure  # enter Nextcloud credentials
x sync --restore    # downloads files to the correct local paths
```

Files are routed automatically: `CLAUDE.md` → `~/.claude/`, memory files → `~/.claude/projects/<user>/memory/`, journal → `~/documents/journal/` (topic notes → `notes/`), CV files → `~/documents/cv/`, CV agents → `~/.claude/agents/`, skills → `~/.claude/skills/` (subfolder structure preserved), pass entries → the store (subfolders preserved). Existing files are overwritten, except pass entries.

**The pass store:**
- The entries are GPG-encrypted: Nextcloud only ever sees ciphertext. Their names (paths like `hub/api-key`) are readable there.
- Your GPG private key is **not** synced, on purpose: keep it backed up elsewhere, or the restored store cannot be decrypted.
- `--restore` never overwrites an entry that exists locally (a newer secret replaced by an older copy would be a silent loss); it prints `<entry> kept`. Folders it creates are `0700`, files `0600`, as `pass` makes them.

**Dependencies:**
- `requests` — WebDAV HTTP calls
- `keyring` + `keyrings.alt` — secure credential storage (WSL fallback via `keyrings.alt`)

**Manual test:**
```bash
x sync --configure   # enter real or dummy creds
x sync --journal     # upload journal notes, verify in Nextcloud web UI
                     # (topic notes land in backups/journal/notes/)
```

**Tests:**
```bash
pipx inject toolbox pytest
~/.local/share/pipx/venvs/toolbox/bin/python -m pytest
```
