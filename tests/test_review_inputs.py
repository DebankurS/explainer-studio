import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/review/inputs.py"
CI = ".github/workflows/ci.yml"
PNG = b"\x89PNG\r\n\x1a\n\0\0"
FACTS = {"head", "protected_files", "protected", "needs_owner", "too_large", "protected_too_large"}


@pytest.fixture(scope="module")
def inputs():
    spec = importlib.util.spec_from_file_location("review_inputs", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Repo:
    def __init__(self, path):
        self.path = path
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        for role in ("AUTHOR", "COMMITTER"):
            self.env |= {f"GIT_{role}_NAME": "Test", f"GIT_{role}_EMAIL": "test@example.com"}
        path.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("app.py", "".join(f"line_{i} = {i}\n" for i in range(30)))
        self.write(CI, "name: CI\n")
        self.write("AGENTS.md", "rules\n")
        self.base = self.commit()

    def git(self, *args, data=None):
        return subprocess.run(["git", *args], cwd=self.path, env=self.env, input=data, capture_output=True, check=True).stdout.strip()

    def write(self, name, content):
        path = self.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "change")
        return self.git("rev-parse", "HEAD").decode()

    def blob(self, content):
        return self.git("hash-object", "-w", "--stdin", data=content).decode()

    def commit_index(self):
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD").decode()

    def commit_tree(self, entries):
        tree = self.git("mktree", "-z", data=entries).decode()
        return self.git("commit-tree", tree, "-p", self.base, "-m", "change").decode()


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "repo")


def pull(**changes):
    return {"number": 7, "title": "Title", "body": "Body", "user": {"login": "someone"}, "state": "open"} | changes


def run(repo, head, base=None, pr=None, env=None, cwd="."):
    pr_file = repo.path.parent / "pull.json"
    pr_file.write_text(json.dumps(pull() if pr is None else pr))
    out = repo.path.parent / "out"
    command = [sys.executable, str(SCRIPT), "--base", base or repo.base, "--head", head, "--pr-file", str(pr_file), "--out", str(out)]
    return subprocess.run(command, cwd=repo.path / cwd, env=repo.env | (env or {}), capture_output=True, text=True), out


def build(repo, head, **options):
    result, out = run(repo, head, **options)
    assert result.returncode == 0, result.stderr
    facts = json.loads((out / "facts.json").read_text())
    assert set(facts) == FACTS
    return facts, out


def fails(repo, head, **options):
    result, out = run(repo, head, **options)
    assert result.returncode == 1
    assert not (out / "facts.json").exists()
    return result.stderr


@pytest.mark.parametrize(
    "path, protected, needs_owner",
    [
        (CI, True, True),
        (".github/CODEOWNERS", True, True),
        ("scripts/review/gate.py", True, True),
        ("scripts/dev.py", True, True),
        ("scripts/bots/x.py", True, True),
        ("Scripts/Bots/x.py", True, True),
        ("scripts/bots", True, True),
        ("Scripts/Dev.py", True, True),
        (".claude/skills/a/SKILL.md", True, False),
        ("AGENTS.md", True, False),
        ("CLAUDE.md", True, False),
        ("CONTRIBUTING.md", True, False),
        (".GitHub/workflows/x.yml", True, True),
        ("Scripts/Review/gate.py", True, True),
        ("agents.md", True, False),
        (".Claude/settings.json", True, False),
        (".github", True, True),
        ("scripts/review", True, True),
        (".claude", True, False),
        (".github/bad\\xff\nname", True, True),
        ("docs/AGENTS.md.txt", False, False),
        ("docs/agents/script.md", False, False),
        ("scripts/reviewer.py", False, False),
        ("scripts/bots2/x.py", False, False),
        ("scripts/bots.py", False, False),
        ("tests/test_bots_ask.py", False, False),
        ("scripts/dev.pyi", False, False),
        ("scripts/dev", False, False),
        ("scripts/bump.py", False, False),
        ("tests/scripts/dev.py", False, False),
        (".github-old/x.yml", False, False),
        ("voice_kit/process.py", False, False),
    ],
)
def test_path_rules(inputs, path, protected, needs_owner):
    assert (inputs.is_protected(path), inputs.needs_owner(path)) == (protected, needs_owner)


def test_plain_change(repo):
    repo.write("app.py", "changed = 1\n")
    head = repo.commit()
    facts, out = build(repo, head)
    assert facts == {
        "head": head,
        "protected_files": [],
        "protected": False,
        "needs_owner": False,
        "too_large": False,
        "protected_too_large": False,
    }
    assert "+changed = 1" in (out / "diff.patch").read_text()
    assert (out / "protected.patch").read_bytes() == b""
    assert (out / "workflows" / CI).read_text() == "name: CI\n"


def test_newer_commits_on_main_are_not_changes(repo):
    repo.git("checkout", "-q", "-b", "topic")
    repo.write("app.py", "topic = 1\n")
    head = repo.commit()
    repo.git("checkout", "-q", "main")
    repo.write("AGENTS.md", "newer rules\n")
    repo.write(CI, "name: Newer\n")
    facts, out = build(repo, head, base=repo.commit())
    assert not facts["protected"]
    assert "newer" not in (out / "diff.patch").read_text().lower()
    assert (out / "workflows" / CI).read_text() == "name: CI\n"


def test_diff_includes_surrounding_code(repo):
    body = "def long():\n" + "".join(f"    step_{i}()\n" for i in range(40))
    repo.write("long.py", body)
    base = repo.commit()
    repo.write("long.py", body.replace("step_39()", "changed()"))
    _, out = build(repo, repo.commit(), base=base)
    assert "\n     step_0()\n" in (out / "diff.patch").read_text()


def test_protected_patch_has_only_protected_files(repo):
    repo.write("app.py", "ordinary = 1\n")
    repo.write("AGENTS.md", "new rules\n")
    repo.write("scripts/review/gate.py", "gate = 1\n")
    facts, out = build(repo, repo.commit())
    assert facts["protected_files"] == ["AGENTS.md", "scripts/review/gate.py"]
    assert facts["protected"] and facts["needs_owner"]
    patch = (out / "protected.patch").read_text()
    assert "+new rules" in patch and "+gate = 1" in patch and "ordinary" not in patch
    assert "+ordinary = 1" in (out / "diff.patch").read_text()


def test_running_from_a_subfolder_gives_the_same_result(repo):
    repo.write("AGENTS.md", "new rules\n")
    head = repo.commit()
    _, out = build(repo, head, cwd=".github")
    assert "+new rules" in (out / "protected.patch").read_text()
    assert (out / "workflows" / CI).exists()


def test_protected_without_needing_the_owner(repo):
    repo.write("AGENTS.md", "new rules\n")
    facts, _ = build(repo, repo.commit())
    assert facts["protected"] and not facts["needs_owner"]


def test_changing_the_checks_needs_the_owner(repo):
    repo.write("scripts/dev.py", "no checks\n")
    repo.write("scripts/bump.py", "other\n")
    facts, out = build(repo, repo.commit())
    assert facts["protected_files"] == ["scripts/dev.py"]
    assert facts["protected"] and facts["needs_owner"]
    patch = (out / "protected.patch").read_text()
    assert "+no checks" in patch and "bump.py" not in patch


def test_changing_the_bots_needs_the_owner(repo):
    repo.write("scripts/bots/x.py", "bot\n")
    repo.write("scripts/bots2/x.py", "other\n")
    facts, _ = build(repo, repo.commit())
    assert facts["protected_files"] == ["scripts/bots/x.py"]
    assert facts["protected"] and facts["needs_owner"]


def test_deleting_a_protected_file_counts(repo):
    (repo.path / CI).unlink()
    facts, out = build(repo, repo.commit())
    assert facts["protected_files"] == [CI]
    assert facts["needs_owner"]
    assert "-name: CI" in (out / "protected.patch").read_text()
    assert not (out / "workflows" / CI).exists()


def test_renaming_a_protected_file_away_counts(repo):
    repo.git("config", "diff.renames", "copies")
    repo.git("mv", CI, "old.yml")
    facts, _ = build(repo, repo.commit())
    assert facts["protected_files"] == [CI]
    assert facts["protected"] and facts["needs_owner"]


def test_replacing_a_protected_folder_with_a_symlink_counts(repo):
    repo.git("rm", "-qr", ".github")
    (repo.path / ".github").symlink_to("elsewhere")
    facts, _ = build(repo, repo.commit())
    assert facts["protected_files"] == [".github", CI]


@pytest.mark.parametrize("body", [None, ""])
def test_empty_description(repo, body):
    _, out = build(repo, repo.base, pr=pull(body=body))
    assert json.loads((out / "pr.json").read_text())["body"] == ""


def test_pr_text_survives_unchanged(repo):
    title = "\"quoted\" 'title'\n::error::x $(id) `id` \ud800 é"
    _, out = build(repo, repo.base, pr=pull(title=title, body="a\r\nb"))
    assert json.loads((out / "pr.json").read_text()) == {"number": 7, "title": title, "body": "a\r\nb", "author": "someone"}


@pytest.mark.parametrize(
    "pr",
    [
        {},
        [],
        None,
        {"pull_request": pull()},
        pull(user=None),
        pull(user={}),
        pull(number="7"),
        pull(number=True),
        pull(title=None),
        pull(body=["x"]),
    ],
)
def test_only_githubs_pull_request_object_is_accepted(repo, pr):
    pr_file = repo.path.parent / "bad.json"
    pr_file.write_text(json.dumps(pr))
    out = repo.path.parent / "out"
    command = [sys.executable, str(SCRIPT), "--base", repo.base, "--head", repo.base, "--pr-file", str(pr_file), "--out", str(out)]
    assert subprocess.run(command, cwd=repo.path, env=repo.env, capture_output=True).returncode == 1
    assert not (out / "facts.json").exists()


def patch_size(repo, head):
    return len(repo.git("diff-tree", "-p", "-W", repo.base, head)) + 1


@pytest.mark.parametrize("extra, too_large", [(0, False), (1, True)])
def test_size_limit(repo, inputs, extra, too_large):
    repo.write("big.txt", "é\n")
    filler = inputs.MAX_DIFF_BYTES - patch_size(repo, repo.commit()) + extra
    repo.write("big.txt", "é" + "x" * filler + "\n")
    head = repo.commit()
    assert patch_size(repo, head) == inputs.MAX_DIFF_BYTES + extra
    facts, out = build(repo, head)
    assert facts["too_large"] is too_large
    assert (out / "diff.patch").exists() is not too_large
    assert not facts["protected_too_large"]
    assert (out / "protected.patch").exists()


def test_protected_diff_too_large(repo):
    repo.write("AGENTS.md", "x" * 400_001)
    facts, out = build(repo, repo.commit())
    assert facts["too_large"] and facts["protected_too_large"]
    assert not (out / "diff.patch").exists() and not (out / "protected.patch").exists()


def test_symlinks_are_written_as_plain_files(repo):
    secret = repo.path.parent / "secret"
    secret.write_text("secret")
    link = ".github/workflows/x.yml"
    (repo.path / link).symlink_to(secret)
    _, out = build(repo, repo.commit())
    written = out / "workflows" / link
    assert not written.is_symlink()
    assert written.read_text() == str(secret)


def test_workflow_and_action_files_come_from_the_pull_request(repo):
    wanted = {CI, ".github/workflows/b.YAML", ".github/actions/a/action.yml", "tools/action.yaml", "action.yml"}
    for name in wanted | {".github/dependabot.yml", ".github/workflows/run.sh", "docs/my-action.yml", ".github/workflows/sub/c.yml"}:
        repo.write(name, f"head: {name}\n")
    head = repo.commit()
    repo.git("checkout", "-q", repo.base)
    _, out = build(repo, head)
    folder = out / "workflows"
    assert {str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()} == wanted
    assert all((folder / name).read_text() == f"head: {name}\n" for name in wanted)


@pytest.mark.parametrize("attributes", ["* -diff\n", "* binary\n", "* diff=evil\n"])
def test_attributes_and_config_cannot_hide_or_run_anything(repo, attributes):
    ran = repo.path.parent / "ran"
    evil = repo.path.parent / "evil.sh"
    evil.write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    evil.chmod(0o755)
    for key in ("diff.external", "diff.evil.command", "diff.evil.textconv"):
        repo.git("config", key, str(evil))
    repo.write(".gitattributes", attributes)
    (repo.path / ".git/info").mkdir(exist_ok=True)
    (repo.path / ".git/info/attributes").write_text(attributes)
    repo.write("app.py", "hidden = 1\n")
    repo.write("AGENTS.md", "hidden rules\n")
    _, out = build(repo, repo.commit(), env={"GIT_EXTERNAL_DIFF": str(evil)})
    assert "+hidden = 1" in (out / "diff.patch").read_text()
    assert "+hidden rules" in (out / "protected.patch").read_text()
    assert not ran.exists()


def test_a_null_byte_does_not_hide_a_change(repo):
    repo.write("run.sh", b"echo \0\nrm -rf recordings\n\xff\n")
    _, out = build(repo, repo.commit())
    patch = (out / "diff.patch").read_bytes()
    assert b"\0" not in patch
    assert "+echo \\x00\n+rm -rf recordings\n+\\xff\n" in patch.decode()


def test_submodule_changes_are_reported_even_if_ignored(repo):
    repo.write(".gitmodules", '[submodule "x"]\n\tpath = .claude/x\n\turl = https://example.com/x\n\tignore = all\n')
    repo.git("add", "-A")
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{repo.base},.claude/x")
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{repo.base},tools/action.yml")
    base = repo.commit_index()
    other = repo.git("commit-tree", f"{base}^{{tree}}", "-m", "other").decode()
    repo.git("update-index", "--cacheinfo", f"160000,{other},.claude/x")
    facts, out = build(repo, repo.commit_index(), base=base)
    assert facts["protected_files"] == [".claude/x"]
    assert f"+Subproject commit {other}" in (out / "protected.patch").read_text()
    assert not (out / "workflows/tools").exists()


def test_unusual_file_names(repo):
    names = [b".claude/a\nb", b".claude/\xff", b".claude/:(exclude)*", b".claude/*", "\u017fcripts/review/x.py".encode()]
    blob = repo.blob(b"content\n")
    data = b"".join(f"100644 {blob}\t".encode() + name + b"\0" for name in names)
    repo.git("update-index", "-z", "--add", "--index-info", data=data)
    facts, out = build(repo, repo.commit_index())
    assert set(facts["protected_files"]) == {name.decode(errors="backslashreplace") for name in names}
    assert facts["needs_owner"]
    assert (out / "protected.patch").read_text().count("+content\n") == len(names)


def test_paths_that_leave_the_folder_are_refused(repo):
    blob = repo.blob(b"escaped\n")
    tree = repo.git("mktree", data=f"100644 blob {blob}\taction.yml\n".encode()).decode()
    head = repo.commit_tree(f"040000 tree {tree}\t..\0".encode())
    assert "malformed" in fails(repo, head)
    assert not (repo.path.parent / "out/action.yml").exists()


def test_two_merge_bases_are_refused(repo):
    repo.git("checkout", "-q", "-b", "fix")
    repo.write("app.py", "fixed = 1\n")
    fix = repo.commit()
    repo.git("checkout", "-q", "main")
    repo.write("other.py", "other = 1\n")
    main = repo.commit()
    repo.git("merge", "-q", "--no-ff", "-m", "merge", fix)
    base = repo.git("rev-parse", "HEAD").decode()
    head = repo.git("commit-tree", f"{main}^{{tree}}", "-p", main, "-p", fix, "-m", "undo the fix").decode()
    assert "merge the latest main" in fails(repo, head, base=base)


def test_unrelated_history_is_refused(repo):
    assert "shares no history" in fails(repo, repo.git("commit-tree", f"{repo.base}^{{tree}}", "-m", "orphan").decode())


@pytest.mark.parametrize("sha", ["HEAD", "main", "", "--output=owned", "0" * 40, "0" * 39, "0" * 40 + "\n"])
def test_bad_commits_are_refused(repo, sha):
    result, out = run(repo, repo.base)
    assert result.returncode == 0
    for options in ({"base": repo.base, "head": sha}, {"base": sha, "head": repo.base}):
        command = [sys.executable, str(SCRIPT), f"--base={options['base']}", f"--head={options['head']}"]
        command += ["--pr-file", str(repo.path.parent / "pull.json"), "--out", str(out)]
        assert subprocess.run(command, cwd=repo.path, env=repo.env, capture_output=True).returncode == 1
        assert not (out / "facts.json").exists()
    assert not (repo.path / "owned").exists()


def test_a_second_run_leaves_nothing_from_the_first(repo):
    repo.write(".github/workflows/old.yml", "old: 1\n")
    build(repo, repo.commit())
    repo.git("checkout", "-q", repo.base)
    repo.write("AGENTS.md", "x" * 400_001)
    _, out = build(repo, repo.commit())
    assert not (out / "workflows/.github/workflows/old.yml").exists()
    assert not (out / "diff.patch").exists() and not (out / "protected.patch").exists()


def test_a_failed_run_removes_earlier_facts(repo):
    build(repo, repo.base)
    fails(repo, repo.base, pr={})


def test_links_left_in_the_output_folder_are_not_followed(repo):
    parent = repo.path.parent
    out, outside = parent / "out", parent / "outside"
    out.mkdir()
    outside.mkdir()
    (outside / "keep").write_text("keep")
    (out / "workflows").symlink_to(outside)
    for name in ("pr.json", "diff.patch", "protected.patch", "facts.json"):
        (out / name).symlink_to(outside / "keep")
    build(repo, repo.base)
    assert [p.name for p in outside.iterdir()] == ["keep"]
    assert (outside / "keep").read_text() == "keep"


@pytest.mark.parametrize(
    "name, start",
    [
        ("a.png", PNG),
        ("a.JPG", b"\xff\xd8\xff\xe0"),
        ("a.jpeg", b"\xff\xd8\xff\xe0"),
        ("a.gif", b"GIF89a"),
        ("a.webp", b"RIFF\n\0\0\0WEBP"),
        ("a.ttf", b"\0\1\0\0"),
        ("a.otf", b"OTTO"),
        ("a.woff", b"wOFF"),
        ("a.woff2", b"wOF2"),
    ],
)
def test_large_images_and_fonts_are_summarised(repo, name, start):
    data = start + b"\xfe" * 500_000
    repo.write(f"docs/{name}", data)
    repo.write("app.py", "changed = 1\n")
    facts, out = build(repo, repo.commit())
    assert not facts["too_large"]
    patch = (out / "diff.patch").read_text()
    line = f'Content not shown: binary image or font "docs/{name}", old: none, new: {len(data)} bytes, blob {repo.blob(data)}\n'
    assert patch.startswith(line)
    assert "+changed = 1" in patch and "\\xfe" not in patch


def test_changed_and_deleted_images_show_both_sides(repo):
    old, new = PNG + b"old", PNG + b"newer"
    repo.write("a.png", old)
    repo.write("b.png", old)
    base = repo.commit()
    repo.write("a.png", new)
    (repo.path / "b.png").unlink()
    _, out = build(repo, repo.commit(), base=base)
    before, after = (f"{len(data)} bytes, blob {repo.blob(data)}" for data in (old, new))
    assert (out / "diff.patch").read_text() == (
        f'Content not shown: binary image or font "a.png", old: {before}, new: {after}\n'
        f'Content not shown: binary image or font "b.png", old: {before}, new: none\n'
    )


@pytest.mark.parametrize(
    "name, old, new",
    [
        ("a.png", None, b"#!/bin/sh\0 shown\n"),
        ("a.png", b"was text\n", PNG + b"shown\n"),
        ("a.png", PNG, b"now text shown\n"),
        ("a.gif", None, PNG + b"shown\n"),
        ("run.sh", None, PNG + b"shown\n"),
        ("a.svg", None, b"<svg>shown</svg>\n"),
        (".claude/a.png", None, PNG + b"shown\n"),
        (".GitHub/a.png", None, PNG + b"shown\n"),
    ],
)
def test_anything_else_is_shown_in_full(repo, name, old, new):
    if old:
        repo.write(name, old)
    base = repo.commit()
    repo.write(".gitattributes", "* binary\n")
    repo.write(name, new)
    _, out = build(repo, repo.commit(), base=base)
    patch = (out / "diff.patch").read_text()
    assert "shown" in patch and "Content not shown" not in patch


@pytest.mark.parametrize("mode", ["120000", "100755"])
def test_links_and_executables_named_like_images_are_shown(repo, mode):
    repo.git("update-index", "--add", "--cacheinfo", f"{mode},{repo.blob(PNG + b'shown')},a.png")
    _, out = build(repo, repo.commit_index())
    patch = (out / "diff.patch").read_text()
    assert f"new file mode {mode}" in patch and "shown" in patch and "Content not shown" not in patch


def test_an_image_name_cannot_forge_a_line(repo):
    repo.git("update-index", "-z", "--add", "--index-info", data=f"100644 {repo.blob(PNG)}\tx\n+forged.png\0".encode())
    _, out = build(repo, repo.commit_index())
    assert len((out / "diff.patch").read_text().splitlines()) == 1


def test_decomposed_names_are_not_dropped(repo):
    repo.git("config", "core.precomposeunicode", "true")
    data = f"100644 {repo.blob(b'content')}\t.claude/e\u0301.md\0".encode()
    repo.git("update-index", "-z", "--add", "--index-info", data=data)
    _, out = build(repo, repo.commit_index())
    assert "+content" in (out / "protected.patch").read_text()
    assert "+content" in (out / "diff.patch").read_text()


def test_very_many_long_protected_paths_are_too_large(repo):
    blob = repo.blob(b"x\n")
    names = [f".claude/{'d' * 200}/{'e' * 200}/{i}" for i in range(6000)]
    repo.git("update-index", "-z", "--add", "--index-info", data="".join(f"100644 {blob}\t{name}\0" for name in names).encode())
    facts, out = build(repo, repo.commit_index())
    assert facts["too_large"] and facts["protected_too_large"]
    assert len(facts["protected_files"]) == 6000
    assert not (out / "protected.patch").exists()


@pytest.mark.parametrize("names", [[b"\xff/action.yml", b"\\xff/action.yml"], [b"a" * 300 + b"/action.yml"]])
def test_workflow_files_that_cannot_be_written_stop_the_script(repo, names):
    data = b"".join(f"100644 {repo.blob(b'x')}\t".encode() + name + b"\0" for name in names)
    repo.git("update-index", "-z", "--add", "--index-info", data=data)
    error = fails(repo, repo.commit_index())
    assert error.startswith("can't write") and error.count("\n") == 1


def test_an_output_folder_that_cannot_be_used_gives_one_line(repo):
    (repo.path.parent / "out").write_text("a file")
    result, _ = run(repo, repo.base)
    assert result.returncode == 1
    assert result.stderr.count("\n") == 1


def test_the_pull_request_file_may_be_in_the_output_folder(repo):
    out = repo.path.parent / "out"
    out.mkdir()
    (out / "pr.json").write_text(json.dumps(pull()))
    command = [sys.executable, str(SCRIPT), "--base", repo.base, "--head", repo.base, "--pr-file", str(out / "pr.json"), "--out", str(out)]
    assert subprocess.run(command, cwd=repo.path, env=repo.env, capture_output=True).returncode == 0
    assert json.loads((out / "pr.json").read_text())["author"] == "someone"


def test_a_mode_change_to_a_protected_file_counts(repo):
    repo.git("update-index", "--chmod=+x", CI)
    facts, out = build(repo, repo.commit_index())
    assert facts["protected_files"] == [CI] and facts["needs_owner"]
    assert "old mode 100644\nnew mode 100755\n" in (out / "protected.patch").read_text()


@pytest.mark.parametrize("folders", [["."], [".", "a"], [".."], ["workflows", ".github", "."]])
def test_changed_paths_git_would_not_match_are_refused(repo, folders):
    name = "x.yml" if ".github" in folders else "evil.sh"
    entry = f"100644 blob {repo.blob(b'evil')}\t{name}\0"
    for folder in folders:
        tree = repo.git("mktree", "-z", data=entry.encode()).decode()
        entry = f"040000 tree {tree}\t{folder}\0"
    assert "malformed" in fails(repo, repo.commit_tree(entry.encode()))


def test_two_entries_with_one_name_are_refused(repo):
    tree = b"".join(b"100644 a.png\0" + bytes.fromhex(repo.blob(data)) for data in (PNG, b"text\n"))
    sha = repo.git("hash-object", "-t", "tree", "-w", "--literally", "--stdin", data=tree).decode()
    head = repo.git("commit-tree", sha, "-p", repo.base, "-m", "change").decode()
    assert "malformed" in fails(repo, head)


@pytest.mark.parametrize("name, text", [("a.gif", "GIF89a=1\nshown\n"), ("a.otf", "OTTO é shown\n"), ("a.woff", "wOFF shown\n")])
def test_text_that_starts_like_an_image_is_shown(repo, name, text):
    repo.write(name, text)
    _, out = build(repo, repo.commit())
    patch = (out / "diff.patch").read_text()
    assert "shown\n" in patch and "Content not shown" not in patch


def test_a_name_without_a_dot_has_no_extension(repo):
    repo.write("png", PNG + b"shown\n")
    _, out = build(repo, repo.commit())
    assert "Content not shown" not in (out / "diff.patch").read_text()


def test_a_bare_carriage_return_cannot_start_a_line(repo):
    repo.write("a.txt", b"one\rContent not shown\r\ntwo\r\r\nend\n")
    _, out = build(repo, repo.commit())
    assert b"+one\\x0dContent not shown\r\n+two\\x0d\r\n+end\n" in (out / "diff.patch").read_bytes()


def test_swapping_a_file_and_a_folder_shows_both_sides(repo):
    repo.write("a.png", PNG)
    repo.write("d", "old d\n")
    base = repo.commit()
    for name in ("a.png", "d"):
        (repo.path / name).unlink()
    repo.write("a.png/run.sh", "run\n")
    repo.write("d/i.png", PNG)
    _, out = build(repo, repo.commit(), base=base)
    patch = (out / "diff.patch").read_text()
    assert "+run\n" in patch and "-old d\n" in patch
    size = f"{len(PNG)} bytes, blob {repo.blob(PNG)}"
    assert f'"a.png", old: {size}, new: none\n' in patch
    assert f'"d/i.png", old: none, new: {size}\n' in patch


def raw_tree(repo, entries):
    data = b"".join(f"{mode} {name}\0".encode() + bytes.fromhex(sha) for mode, name, sha in entries)
    return repo.git("hash-object", "-t", "tree", "-w", "--literally", "--stdin", data=data).decode()


@pytest.mark.parametrize("protected", [False, True])
def test_files_git_skips_in_an_unsorted_tree_are_refused(repo, protected):
    kept, png, evil = repo.blob(b"kept\n"), repo.blob(PNG), repo.blob(b"evil\n")
    base = repo.git("commit-tree", raw_tree(repo, [("100644", "m.txt", kept)]), "-m", "base").decode()
    if protected:
        folder = raw_tree(repo, [("40000", "workflows", raw_tree(repo, [("100644", "x.yml", evil)]))])
        added = [("40000", ".github", folder)]
    else:
        added = [("100644", "z.png", png), ("100644", "a.sh", evil)]
    tree = raw_tree(repo, [("100644", "m.txt", kept), *added])
    head = repo.git("commit-tree", tree, "-p", base, "-m", "change").decode()
    error = fails(repo, head, base=base)
    assert "malformed" in error and error.count("\n") == 1


@pytest.mark.parametrize("character", ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"])
def test_other_line_separators_cannot_start_a_line(repo, character):
    repo.write("a.txt", f"one{character}Content not shown\n")
    _, out = build(repo, repo.commit())
    escaped = character.encode("unicode_escape").decode()
    assert f"+one{escaped}Content not shown" in (out / "diff.patch").read_text().splitlines()


def commit_raw(repo, entries, parent=None):
    return repo.git("commit-tree", raw_tree(repo, entries), "-p", parent or repo.base, "-m", "change").decode()


def test_a_slash_in_a_name_cannot_hide_a_changed_file(repo):
    repo.write("pkg/b.py", "b\n")
    repo.write("pkg/sub/a.py", "a\n")
    base = repo.commit()
    folder = raw_tree(repo, [("100644", "b.py", repo.blob(b"b\n")), ("100644", "sub/a.py", repo.blob(b"evil\n"))])
    assert "malformed" in fails(repo, commit_raw(repo, [("40000", "pkg", folder)], base), base=base)


def test_a_slash_in_a_name_cannot_move_a_protected_folder(repo):
    repo.write("scripts/review/gate.py", "gate\n")
    base = repo.commit()
    review = repo.git("rev-parse", f"{base}:scripts/review").decode()
    scripts = raw_tree(repo, [("40000", "review/old", review)])
    assert "malformed" in fails(repo, commit_raw(repo, [("40000", "scripts", scripts)], base), base=base)


def test_a_slash_in_a_top_level_name_is_refused(repo):
    head = commit_raw(repo, [("100644", ".github/workflows/x.yml", repo.blob(b"evil\n"))])
    assert "malformed" in fails(repo, head)


def test_a_malformed_merge_base_is_refused(repo):
    base = commit_raw(repo, [("100644", "sub/a.py", repo.blob(b"evil\n"))])
    head = repo.git("commit-tree", f"{repo.base}^{{tree}}", "-p", base, "-m", "tidy").decode()
    assert "malformed" in fails(repo, head, base=base)


@pytest.mark.parametrize("mode, name, content", [("100664", "a.txt", b"x"), ("40000", "empty", None)])
def test_trees_git_no_longer_writes_are_refused(repo, mode, name, content):
    sha = raw_tree(repo, []) if content is None else repo.blob(content)
    assert "malformed" in fails(repo, commit_raw(repo, [(mode, name, sha)]))


def test_ordinary_trees_pass_and_the_repo_is_not_changed(repo):
    blob = repo.blob(b"x\n")
    entries = [
        ("100755", "run.sh"),
        ("120000", "link"),
        ("100644", "a b/\u00e9\n"),
        ("100644", "a-b"),
        ("100644", "a/b"),
        ("100644", "a.b"),
    ]
    data = "".join(f"{mode} {blob}\t{name}\0" for mode, name in entries).encode() + f"100644 {blob}\t".encode() + b"\xff\\\0"
    repo.git("update-index", "-z", "--add", "--index-info", data=data)
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{repo.base},module")
    head = repo.commit_index()

    def state():
        return {path: path.read_bytes() for path in (repo.path / ".git").rglob("*") if path.is_file()}

    before = state()
    _, out = build(repo, head)
    assert state() == before
    assert (out / "diff.patch").read_text().count("diff --git") == 8


def test_a_shallow_clone_is_refused(repo):
    repo.write("app.py", "changed = 1\n")
    head = repo.commit()
    (repo.path / ".git/shallow").write_text(f"{repo.base}\n")
    assert "fetch the full history" in fails(repo, head)


def test_local_config_and_hooks_do_not_affect_the_tree_check(repo):
    ran = repo.path.parent / "ran"
    script = f"#!/bin/sh\ntouch '{ran}'\n"
    for name in ("hooks/post-index-change", "monitor"):
        repo.write(f".git/{name}", script)
        (repo.path / ".git" / name).chmod(0o755)
    head = repo.git("commit-tree", f"{repo.base}^{{tree}}", "-p", repo.base, "-m", "change").decode()
    repo.git("config", "core.fsmonitor", str(repo.path / ".git/monitor"))
    repo.git("config", "core.splitIndex", "true")
    ran.unlink(missing_ok=True)
    build(repo, head)
    assert not ran.exists()
    assert not list((repo.path / ".git").glob("sharedindex.*"))
