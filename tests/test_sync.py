import os
import stat

import pytest

from click.testing import CliRunner

from x.commands import sync
from x.main import cli


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "JOURNAL_DIR", str(tmp_path))
    return tmp_path


def _rel(files, root):
    """(local_path, remote_dir) pairs with local paths relative to root."""
    return [(os.path.relpath(path, root), remote_dir) for path, remote_dir in files]


def test_journal_files_covers_dated_notes_tasks_and_topic_notes(journal):
    (journal / "2026-11-09.md").write_text("")
    (journal / "tasks.md").write_text("")
    (journal / "notes").mkdir()
    (journal / "notes" / "pipx-editable.md").write_text("")

    assert _rel(sync._journal_files(), journal) == [
        ("2026-11-09.md", "backups/journal"),
        ("tasks.md", "backups/journal"),
        ("notes/pipx-editable.md", "backups/journal/notes"),
    ]


def test_journal_files_skips_other_files(journal):
    (journal / "draft.txt").write_text("")
    (journal / "random.md").write_text("")
    (journal / "notes").mkdir()
    (journal / "notes" / "image.png").write_text("")

    assert sync._journal_files() == []


def test_journal_files_without_notes_dir(journal):
    (journal / "2026-11-09.md").write_text("")

    assert _rel(sync._journal_files(), journal) == [("2026-11-09.md", "backups/journal")]


def test_journal_files_missing_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "JOURNAL_DIR", str(tmp_path / "nope"))

    assert sync._journal_files() == []


@pytest.mark.parametrize("remote_dir, expected", [
    ("backups/journal", "/home/u/journal/2026-11-09.md"),
    ("backups/journal/notes", "/home/u/journal/notes/2026-11-09.md"),
])
def test_local_path_mirrors_remote_subfolders(remote_dir, expected):
    assert sync._local_path(
        "backups/journal", "/home/u/journal", remote_dir, "2026-11-09.md"
    ) == expected


# --- the pass store (docs/features/sync-pass.md) ---

@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "password-store"
    path.mkdir()
    monkeypatch.setattr(sync, "PASS_DIR", str(path))
    return path


def test_pass_files_lists_gpg_entries_and_gpg_id_files_recursively(store):
    # P.1
    (store / ".gpg-id").write_text("key")
    (store / "github.gpg").write_text("x")
    (store / "work").mkdir()
    (store / "work" / ".gpg-id").write_text("key")
    (store / "work" / "mail.gpg").write_text("x")
    (store / "work" / "team").mkdir()
    (store / "work" / "team" / "vpn.gpg").write_text("x")

    assert _rel(sync._pass_files(), store) == [
        (".gpg-id", "backups/pass"),
        ("github.gpg", "backups/pass"),
        ("work/.gpg-id", "backups/pass/work"),
        ("work/mail.gpg", "backups/pass/work"),
        ("work/team/vpn.gpg", "backups/pass/work/team"),
    ]


def test_pass_files_leaves_out_git_folder_and_other_files(store):
    # P.2
    (store / "github.gpg").write_text("x")
    (store / ".git").mkdir()
    (store / ".git" / "config").write_text("")
    (store / ".git" / "stolen.gpg").write_text("x")
    (store / "notes.txt").write_text("")
    (store / "README.md").write_text("")
    (store / "work").mkdir()
    (store / "work" / "mail.gpg.bak").write_text("")

    assert _rel(sync._pass_files(), store) == [("github.gpg", "backups/pass")]


def test_pass_files_without_a_store_is_empty(tmp_path, monkeypatch):
    # P.3
    monkeypatch.setattr(sync, "PASS_DIR", str(tmp_path / "nope"))

    assert sync._pass_files() == []


# Fake network: one for the file. `remote` maps a remote folder to its
# entries ("name" for a file, "name/" for a subfolder); `contents` maps a
# remote file path to its bytes.

class _Response:
    def __init__(self, text="", content=b""):
        self.text = text
        self.content = content

    def raise_for_status(self):
        pass


class FakeNextcloud:
    def __init__(self):
        self.puts = []
        self.remote = {}
        self.contents = {}

    def request(self, method, url, **kwargs):
        if method != "PROPFIND":
            return _Response()
        folder = url.split("/remote.php/dav/files/me/", 1)[1].strip("/")
        hrefs = ["/remote.php/dav/files/me/" + folder + "/"]
        for entry in self.remote.get(folder, []):
            hrefs.append(f"/remote.php/dav/files/me/{folder}/{entry}")
        body = "".join(f"<d:response><d:href>{h}</d:href></d:response>" for h in hrefs)
        return _Response(text=f"<d:multistatus>{body}</d:multistatus>")

    def put(self, url, data=None, **kwargs):
        self.puts.append(url.split("/remote.php/dav/files/me/", 1)[1])
        return _Response()

    def get(self, url, **kwargs):
        path = url.split("/remote.php/dav/files/me/", 1)[1]
        return _Response(content=self.contents[path])


@pytest.fixture
def nextcloud(monkeypatch):
    fake = FakeNextcloud()
    monkeypatch.setattr(sync, "_get_credentials", lambda: {
        "url": "https://cloud.test", "user": "me", "password": "pw",
    })
    monkeypatch.setattr(sync.requests, "request", fake.request)
    monkeypatch.setattr(sync.requests, "put", fake.put)
    monkeypatch.setattr(sync.requests, "get", fake.get)
    return fake


@pytest.fixture
def sources(tmp_path, monkeypatch, store):
    """Every source at a tmp dir with one file, the pass store included."""
    (store / ".gpg-id").write_text("key")
    (store / "work").mkdir()
    (store / "work" / "mail.gpg").write_text("cipher")
    # what must never leave: a git folder, a stray file
    (store / ".git").mkdir()
    (store / ".git" / "config").write_text("")
    (store / ".git" / "packed.gpg").write_text("")
    (store / "notes.txt").write_text("")

    journal = tmp_path / "journal"
    journal.mkdir()
    (journal / "2026-11-09.md").write_text("j")
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note.md").write_text("m")
    claude_md = tmp_path / "CLAUDE.md"
    claude_md.write_text("c")
    cv = tmp_path / "cv"
    cv.mkdir()
    (cv / "cv.md").write_text("cv")
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "cv-generator.md").write_text("a")
    skills = tmp_path / "skills"
    skills.mkdir()
    (skills / "SKILL.md").write_text("s")
    monkeypatch.setattr(sync, "JOURNAL_DIR", str(journal))
    monkeypatch.setattr(sync, "CLAUDE_MEMORY_DIR", str(memory))
    monkeypatch.setattr(sync, "CLAUDE_MD", str(claude_md))
    monkeypatch.setattr(sync, "CV_DIR", str(cv))
    monkeypatch.setattr(sync, "CV_AGENTS_DIR", str(agents))
    monkeypatch.setattr(sync, "SKILLS_DIR", str(skills))
    return tmp_path


def test_sync_pass_without_a_store_uploads_nothing_and_says_so(tmp_path, monkeypatch, nextcloud):
    # P.3
    monkeypatch.setattr(sync, "PASS_DIR", str(tmp_path / "nope"))

    result = CliRunner().invoke(cli, ["sync", "--pass"])

    assert result.exit_code == 0, result.output
    assert nextcloud.puts == []
    assert "No pass store found" in result.output


def test_sync_pass_never_sends_gpg_private_keys(store, nextcloud):
    # Decision 4: the private key never goes to Nextcloud, even from a store
    # that holds a GnuPG private-keys folder (a store set up inside ~/.gnupg)
    (store / "github.gpg").write_text("cipher")
    (store / "private-keys-v1.d").mkdir()
    (store / "private-keys-v1.d" / "0123ABCD.key").write_text("secret")

    result = CliRunner().invoke(cli, ["sync", "--pass"])

    assert result.exit_code == 0, result.output
    assert nextcloud.puts == ["backups/pass/github.gpg"]


def test_sync_pass_uploads_the_store_and_only_it(sources, nextcloud):
    # P.4
    result = CliRunner().invoke(cli, ["sync", "--pass"])

    assert result.exit_code == 0, result.output
    assert sorted(nextcloud.puts) == [
        "backups/pass/.gpg-id",
        "backups/pass/work/mail.gpg",
    ]


def test_sync_restore_pass_writes_files_to_the_same_subfolders_with_private_modes(
    tmp_path, monkeypatch, nextcloud
):
    # P.5
    root = tmp_path / "fresh-store"
    monkeypatch.setattr(sync, "PASS_DIR", str(root))
    nextcloud.remote = {
        "backups/pass": [".gpg-id", "work/"],
        "backups/pass/work": ["mail.gpg"],
    }
    nextcloud.contents = {
        "backups/pass/.gpg-id": b"key",
        "backups/pass/work/mail.gpg": b"cipher",
    }

    result = CliRunner().invoke(cli, ["sync", "--restore", "--pass"])

    assert result.exit_code == 0, result.output
    assert (root / ".gpg-id").read_bytes() == b"key"
    assert (root / "work" / "mail.gpg").read_bytes() == b"cipher"
    mode = lambda p: stat.S_IMODE(os.stat(p).st_mode)
    assert mode(root) == 0o700
    assert mode(root / "work") == 0o700
    assert mode(root / ".gpg-id") == 0o600
    assert mode(root / "work" / "mail.gpg") == 0o600


def test_sync_restore_pass_keeps_an_existing_entry_and_says_so(store, nextcloud):
    # P.6
    (store / "work").mkdir()
    (store / "work" / "mail.gpg").write_bytes(b"newer local")
    nextcloud.remote = {
        "backups/pass": ["work/"],
        "backups/pass/work": ["mail.gpg", "bank.gpg"],
    }
    nextcloud.contents = {
        "backups/pass/work/mail.gpg": b"older remote",
        "backups/pass/work/bank.gpg": b"bank",
    }

    result = CliRunner().invoke(cli, ["sync", "--restore", "--pass"])

    assert result.exit_code == 0, result.output
    assert (store / "work" / "mail.gpg").read_bytes() == b"newer local"
    assert (store / "work" / "bank.gpg").read_bytes() == b"bank"
    kept = [l for l in result.output.splitlines() if "mail.gpg" in l]
    assert any("kept" in l.lower() for l in kept), result.output


def test_sync_without_a_source_flag_includes_the_store(sources, nextcloud):
    # P.7
    result = CliRunner().invoke(cli, ["sync"])

    assert result.exit_code == 0, result.output
    assert "backups/pass/.gpg-id" in nextcloud.puts
    assert "backups/pass/work/mail.gpg" in nextcloud.puts
    assert "backups/journal/2026-11-09.md" in nextcloud.puts


def test_sync_restore_without_a_source_flag_includes_the_store(tmp_path, monkeypatch, nextcloud):
    # P.7
    root = tmp_path / "fresh-store"
    monkeypatch.setattr(sync, "PASS_DIR", str(root))
    nextcloud.remote = {"backups/pass": ["work/"], "backups/pass/work": ["mail.gpg"]}
    nextcloud.contents = {"backups/pass/work/mail.gpg": b"cipher"}

    result = CliRunner().invoke(cli, ["sync", "--restore"])

    assert result.exit_code == 0, result.output
    assert (root / "work" / "mail.gpg").read_bytes() == b"cipher"
