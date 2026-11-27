# x sync: the pass store

**Status:** brief, 2026-11-27.

## Goal

Back up the `pass` password store with the rest of `x sync`, so a new machine gets its entries back with `x sync --restore`.

## Decisions

| # | Question | Decision |
|---|----------|----------|
| 1 | What is sent | The store, `$PASSWORD_STORE_DIR` or `~/.password-store`: every `*.gpg` and the `.gpg-id` files, recursively, under `backups/pass/` with the same subfolders. Nothing else (a `.git/` folder, stray files). The files are GPG-encrypted: Nextcloud sees ciphertext, but the entry names (paths) are readable there |
| 2 | Flags | `x sync --pass` and `x sync --restore --pass`; with no source flag, `x sync` and `x sync --restore` include it |
| 3 | Restore | An entry that exists locally is kept, never overwritten (a newer secret replaced by an older copy would be a silent loss), and the output says it was kept. Created folders `0700`, files `0600`, as `pass` makes them |
| 4 | The GPG private key | Not included: the backup cannot be read without it, and it must not go to Nextcloud. The README says so |

## Contract

- `x.commands.sync.PASS_DIR`: the store, read from `$PASSWORD_STORE_DIR` at import, `~/.password-store` otherwise. `REMOTE_PASS = "backups/pass"`.
- `x.commands.sync._pass_files() -> [(local_path, remote_dir)]`, the same shape as `_skills_files()`, in sorted order.
- `run(..., pass_store=False)` and `restore(..., pass_store=False)`; CLI flag `--pass`.
- Restore lists the remote tree with `_list_remote_tree` and downloads with `requests.get`, like the other sources; tests fake `requests` (the network boundary), never Nextcloud.

## Acceptance checklist

| # | Behaviour |
|---|-----------|
| P.1 | `_pass_files()` lists every `*.gpg` and `.gpg-id` of the store, nested folders included, each with its `backups/pass/<subfolder>` remote dir |
| P.2 | `_pass_files()` leaves out anything else: a `.git/` folder and its files, a file that is not `*.gpg` or `.gpg-id` |
| P.3 | No store: `_pass_files()` is empty, and `x sync --pass` uploads nothing and says no store was found |
| P.4 | `x sync --pass` uploads the store's files and only those (no journal, Claude, CV or skills file) |
| P.5 | `x sync --restore --pass` writes each remote file to the same subfolder of the store; folders it creates are `0700`, files `0600` |
| P.6 | `x sync --restore --pass` keeps an entry that already exists locally, byte for byte, and its output names it as kept |
| P.7 | `x sync` and `x sync --restore` with no source flag include the store |
