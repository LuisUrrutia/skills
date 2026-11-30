import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "commit.sh"
GIT_LOCATION_VARS = {
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_PREFIX",
}
MESSAGE = "fix(pricing): clamp the discount to 0-100\n\nA discount above 100% gave a negative total.\n"


class CommitScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        # Keep the developer's global config, signing included, out of the fixture.
        # Inherited repository-location variables would point fixture Git at the caller's repository.
        self.env = {
            **{k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARS},
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        self.env.pop("COMMIT_ALLOW_MAIN", None)
        self.git("init", "-q", "-b", "work")
        self.write("pricing.py", "def total(p, d):\n    return p * (1 - d / 100)\n")
        self.write("README.md", "# Shop\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "chore: start")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True, text=True
        ).stdout.strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_script(self, *args, message=MESSAGE, env=None):
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=self.repo,
            env={**self.env, **(env or {})},
            input=message,
            capture_output=True,
            text=True,
        )

    def fix_pricing(self):
        self.write("pricing.py", "def total(p, d):\n    d = min(max(d, 0), 100)\n    return p * (1 - d / 100)\n")
        self.write("tests/test_pricing.py", "assert True\n")

    def test_commits_the_named_paths_and_leaves_other_work_unstaged(self):
        self.fix_pricing()
        self.write("README.md", "# Shop\n\nDraft section.\n")
        base = self.git("rev-parse", "HEAD")

        result = self.run_script("pricing.py", "tests/test_pricing.py")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("committed", result.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD^"), base)
        self.assertEqual(self.git("log", "-1", "--format=%B").strip(), MESSAGE.strip())
        self.assertEqual(
            self.git("show", "--name-only", "--format=", "HEAD").splitlines(),
            ["pricing.py", "tests/test_pricing.py"],
        )
        self.assertEqual(self.git("status", "--short"), "M README.md")

    def test_staged_mode_commits_the_prepared_index_only(self):
        self.write("README.md", "# Shop!\n")
        self.git("add", "README.md")
        self.write("README.md", "# Shop!\n\nDraft section.\n")

        result = self.run_script("--staged", message="docs: fix the README title\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("show", "HEAD:README.md"), "# Shop!")
        self.assertEqual(self.git("status", "--short"), "M README.md")

    def test_first_commit_on_an_unborn_branch(self):
        self.git("checkout", "-q", "--orphan", "fresh")
        self.git("rm", "-q", "-r", "--cached", ".")

        result = self.run_script("pricing.py", message="feat: add pricing\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), "1")

    def test_refuses_main_unless_allowed(self):
        self.git("branch", "-m", "main")
        self.fix_pricing()

        refused = self.run_script("pricing.py")
        allowed = self.run_script("pricing.py", env={"COMMIT_ALLOW_MAIN": "1"})

        self.assertEqual(refused.returncode, 3)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_refuses_a_detached_head(self):
        self.git("checkout", "-q", "--detach")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 3)

    def test_refuses_when_the_index_holds_other_entries(self):
        self.fix_pricing()
        self.write("README.md", "# Shop!\n")
        self.git("add", "README.md")

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 4)
        self.assertIn("README.md", result.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "README.md")

    def test_rejects_a_subject_outside_conventional_commits(self):
        self.fix_pricing()
        before = self.git("rev-parse", "HEAD")

        result = self.run_script("pricing.py", message="Fixed the pricing.\n")

        self.assertEqual(result.returncode, 6)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_rejects_an_authorship_footer(self):
        self.fix_pricing()

        result = self.run_script("pricing.py", message=MESSAGE + "\nCo-authored-by: Bot <bot@example.com>\n")

        self.assertEqual(result.returncode, 6)

    def test_failed_check_leaves_head_and_unstages_the_boundary(self):
        self.fix_pricing()
        before = self.git("rev-parse", "HEAD")

        result = self.run_script("--check", "exit 3", "pricing.py")

        self.assertEqual(result.returncode, 5)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertIn("pricing.py", self.git("diff", "--name-only"))

    def test_hook_that_rewrites_a_file_reports_the_change_and_a_retry_commits(self):
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text(textwrap.dedent("""\
            #!/bin/sh
            if grep -q ' $' pricing.py; then sed -i.bak 's/ *$//' pricing.py; rm -f pricing.py.bak; exit 1; fi
            """))
        hook.chmod(0o755)
        self.write("pricing.py", "def total(p, d):   \n    return p * (1 - min(d, 100) / 100)\n")
        before = self.git("rev-parse", "HEAD")

        failed = self.run_script("pricing.py")
        retried = self.run_script("pricing.py")

        self.assertEqual(failed.returncode, 7)
        self.assertIn("new T pricing.py", failed.stdout)
        self.assertEqual(retried.returncode, 0, retried.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD^"), before)
        self.assertNotIn("   \n", self.git("show", "HEAD:pricing.py") + "\n")

    def test_hook_that_changes_the_commit_tree_fails_verification(self):
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho generated > generated.txt\ngit add generated.txt\n")
        hook.chmod(0o755)
        self.fix_pricing()
        before = self.git("rev-parse", "HEAD")

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("commit tree differs", result.stdout)
        self.assertIn("do not retry or push", result.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD^"), before)

    def hook(self, name, body):
        path = self.repo / ".git" / "hooks" / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def test_hook_that_rewrites_the_message_fails_verification(self):
        self.hook("commit-msg", "printf 'fix: other\\n\\nCo-authored-by: Bot <b@example.com>\\n' > \"$1\"")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("message differs", result.stdout)

    def test_failed_hook_that_moves_head_is_not_a_retryable_failure(self):
        self.hook("pre-commit", 'n=$(git commit-tree HEAD^{tree} -p HEAD -m "chore: x") && git update-ref HEAD "$n"; exit 1')
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("HEAD moved", result.stderr)

    def test_protected_branch_is_matched_by_full_ref(self):
        self.git("branch", "-m", "main")
        self.git("tag", "main")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 3)

    def test_refuses_during_a_merge(self):
        self.git("checkout", "-q", "-b", "side")
        self.write("README.md", "# Shop!\n")
        self.git("commit", "-q", "-am", "docs: retitle")
        self.git("checkout", "-q", "work")
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")

        result = self.run_script("README.md")

        self.assertEqual(result.returncode, 3)
        self.assertIn("MERGE_HEAD", result.stderr)

    def test_check_that_changes_the_repository_commits_nothing(self):
        self.git("branch", "other")
        self.fix_pricing()
        before = self.git("rev-parse", "HEAD")

        for check, code in (
            ("git switch -q other", 8),
            ("git add README.md", 8),
            ("echo x > extra.txt && git add extra.txt", 8),
            ("echo y >> README.md", 8),
            ("echo x >> pricing.py", 5),
        ):
            with self.subTest(check=check):
                self.git("switch", "-q", "work")
                self.write("README.md", "# Shop!\n")
                self.git("reset", "-q")

                result = self.run_script("--check", check, "pricing.py")

                self.assertEqual(result.returncode, code)
                self.assertEqual(self.git("rev-parse", "work"), before)
                self.assertEqual(self.git("rev-parse", "other"), before)

    def test_staged_rename_needs_both_paths(self):
        self.git("mv", "README.md", "GUIDE.md")

        alone = self.run_script("GUIDE.md", message="docs: rename the readme\n")
        both = self.run_script("README.md", "GUIDE.md", message="docs: rename the readme\n")

        self.assertEqual(alone.returncode, 4)
        self.assertEqual(both.returncode, 0, both.stderr)

    def test_paths_are_literal_and_resolved_from_the_current_directory(self):
        self.write("file[1].txt", "a\n")
        self.write("file1.txt", "b\n")
        self.write("pkg/mod.py", "x = 1\n")
        self.git("config", "diff.relative", "true")

        glob = self.run_script("file[1].txt", message="feat: add the bracket file\n")
        sub = subprocess.run(
            ["bash", str(SCRIPT), "mod.py"], cwd=self.repo / "pkg", env=self.env,
            input="feat: add the module\n", capture_output=True, text=True,
        )

        self.assertEqual(glob.returncode, 0, glob.stderr)
        self.assertEqual(self.git("show", "--name-only", "--format=", "HEAD~1"), "file[1].txt")
        self.assertEqual(sub.returncode, 0, sub.stderr)
        self.assertEqual(self.git("show", "--name-only", "--format=", "HEAD"), "pkg/mod.py")
        self.assertIn("file1.txt", self.git("status", "--short"))

    def test_refuses_a_path_with_staged_and_unstaged_changes(self):
        self.write("README.md", "# Shop!\n")
        self.git("add", "README.md")
        self.write("README.md", "# Shop!\n\nDraft.\n")

        result = self.run_script("README.md", message="docs: retitle\n")

        self.assertEqual(result.returncode, 4)

    def test_staged_mode_refuses_a_check_that_would_see_unstaged_content(self):
        self.write("README.md", "# Shop!\n")
        self.git("add", "README.md")
        self.write("README.md", "# Shop!\n\nDraft.\n")

        result = self.run_script("--check", "true", "--staged", message="docs: retitle\n")

        self.assertEqual(result.returncode, 4)

    def test_rejects_mixed_modes_and_a_missing_check(self):
        self.fix_pricing()

        for args in (("--staged", "pricing.py"), ("--check",), ("--check", " ", "pricing.py"), ("--check", "", "pricing.py"), ("--check", "--help", "pricing.py")):
            with self.subTest(args=args):
                self.assertEqual(self.run_script(*args).returncode, 2)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_inherited_literal_pathspec_mode_keeps_the_boundary(self):
        self.write("README.md", "# Shop!\n")
        self.git("add", "README.md")
        self.fix_pricing()

        result = self.run_script("pricing.py", env={"GIT_LITERAL_PATHSPECS": "1"})

        self.assertEqual(result.returncode, 4)

    def test_refuses_a_staged_deletion_with_a_file_back_on_disk(self):
        self.git("rm", "-q", "README.md")
        self.write("README.md", "draft\n")

        by_path = self.run_script("README.md", message="docs: drop the readme\n")
        by_index = self.run_script("--check", "true", "--staged", message="docs: drop the readme\n")

        self.assertEqual(by_path.returncode, 4)
        self.assertEqual(by_index.returncode, 4)

    def test_hook_that_changes_an_untracked_draft_fails_verification(self):
        self.write("draft.txt", "user draft\n")
        self.hook("post-commit", "echo overwritten > draft.txt")
        self.fix_pricing()

        result = self.run_script("pricing.py", "tests/test_pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("draft.txt", result.stdout)

    def test_hook_that_creates_an_untracked_file_fails_verification(self):
        self.hook("post-commit", "echo x > scratch.txt")
        self.fix_pricing()

        result = self.run_script("pricing.py", "tests/test_pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("scratch.txt", result.stdout)

    def test_failed_hook_that_creates_an_untracked_file_is_not_retryable(self):
        self.hook("pre-commit", "echo '    ' >> pricing.py; echo x > scratch.txt; exit 1")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 9)
        self.assertIn("scratch.txt", result.stdout)

    def test_failed_hook_that_changes_outside_work_is_not_retryable(self):
        self.write("README.md", "# Shop\n\nDraft.\n")
        self.hook("pre-commit", "echo overwritten >> README.md; exit 1")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 9)
        self.assertIn("README.md", result.stdout)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_refuses_an_assume_unchanged_path(self):
        self.fix_pricing()
        self.git("update-index", "--assume-unchanged", "pricing.py")

        result = self.run_script("pricing.py", "tests/test_pricing.py")

        self.assertEqual(result.returncode, 4)

    def test_staging_that_changes_other_work_stops_for_inspection(self):
        self.write("README.md", "# Shop\n\nDraft.\n")
        self.hook("post-index-change", "[ -f .git/seen ] || { touch .git/seen; echo lost > README.md; }")
        self.fix_pricing()
        before = self.git("rev-parse", "HEAD")

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_check_that_rewrites_an_untracked_file_commits_and_reports_it(self):
        self.write("__pycache__/pricing.pyc", "old bytecode\n")
        self.fix_pricing()

        result = self.run_script("--check", "echo new > __pycache__/pricing.pyc", "pricing.py")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("the check changed untracked files:\n__pycache__/pricing.pyc", result.stdout)
        self.assertEqual(self.git("show", "--name-only", "--format=", "HEAD"), "pricing.py")

    def test_failed_attempt_without_a_hook_edit_is_not_retryable(self):
        self.hook("pre-commit", "exit 1")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 9)

    def test_hook_output_at_a_deleted_path_is_not_retryable(self):
        self.git("rm", "-q", "README.md")
        self.hook("pre-commit", "echo generated > README.md; exit 1")

        result = self.run_script("README.md", message="docs: drop the readme\n")

        self.assertEqual(result.returncode, 9)
        self.assertIn("README.md", result.stdout)

    def test_post_commit_hook_that_starts_a_merge_fails_verification(self):
        self.git("switch", "-q", "-c", "side")
        self.git("commit", "-q", "--allow-empty", "-m", "chore: mark the side")
        self.git("switch", "-q", "work")
        self.hook("post-commit", "[ -f .git/seen ] || { touch .git/seen; git merge -q --no-ff --no-commit side; }")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("MERGE_HEAD", result.stdout)

    def test_staging_hook_that_replaces_a_named_file_stops_for_inspection(self):
        self.hook("post-index-change", "[ -f .git/seen ] || { touch .git/seen; echo replaced > pricing.py; git add pricing.py; }")
        self.fix_pricing()
        before = self.git("rev-parse", "HEAD")

        result = self.run_script("--check", "true", "pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_staging_hook_that_changes_an_outside_mode_stops_for_inspection(self):
        self.write("README.md", "# Shop\n\nDraft.\n")
        self.hook("post-index-change", "[ -f .git/seen ] || { touch .git/seen; chmod +x README.md; }")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)

    def test_hook_that_changes_a_dirty_submodule_fails_verification(self):
        sub = Path(self.tmp.name + "-sub")
        subprocess.run(["git", "init", "-q", "-b", "work", str(sub)], env=self.env, check=True)
        (sub / "notes.txt").write_text("base\n")
        subprocess.run(["git", "-C", str(sub), "add", "."], env=self.env, check=True)
        subprocess.run(["git", "-C", str(sub), "commit", "-q", "-m", "chore: start"], env=self.env, check=True)
        self.addCleanup(subprocess.run, ["rm", "-rf", str(sub)])
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "vendor")
        self.git("commit", "-q", "-m", "chore: add the submodule")
        self.write("vendor/notes.txt", "user draft\n")
        self.hook("post-commit", "echo overwritten > vendor/notes.txt")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("vendor", result.stdout)

    def test_failed_hook_on_an_unborn_branch_unstages_the_paths(self):
        self.git("checkout", "-q", "--orphan", "fresh")
        self.git("rm", "-q", "-r", "--cached", ".")
        self.hook("pre-commit", "echo formatted >> pricing.py; exit 1")

        result = self.run_script("pricing.py", message="feat: add pricing\n")

        self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_refuses_a_file_name_with_a_tab(self):
        self.write("pricing.py\tbackup", "old\n")
        self.fix_pricing()
        before = self.git("rev-parse", "HEAD")

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 4)
        self.assertEqual(self.git("rev-parse", "HEAD"), before)

    def test_hook_that_creates_a_file_name_with_a_newline_fails_verification(self):
        self.hook("post-commit", "echo x > \"$(printf 'notes\\nx')\"")
        self.fix_pricing()

        result = self.run_script("pricing.py")

        self.assertEqual(result.returncode, 8)
        self.assertIn("post-commit worktree inventory failed", result.stdout)

    def test_keeps_comment_lines_under_a_strip_cleanup_config(self):
        self.git("config", "commit.cleanup", "strip")
        self.fix_pricing()
        message = "fix(pricing): clamp the discount\n\n# Context\nA discount above 100% gave a negative total.\n"

        result = self.run_script("pricing.py", message=message)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("# Context", self.git("log", "-1", "--format=%B"))


if __name__ == "__main__":
    unittest.main()
