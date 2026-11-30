#!/usr/bin/env bash
# Commit one whole-file boundary in a single call and verify it.
# usage: commit.sh [--check CMD] (--staged | [--] PATH...) < message
# exit: 0 committed; 2 usage; 3 refused repository state; 4 index or path problem;
#       5 check failed or changed the repository; 6 message rejected;
#       7 attempt failed, HEAD unchanged, paths unstaged, changes only inside the
#         paths: rerunning stages their current content;
#       8 stop and inspect: a commit, branch or HEAD move, or a change to other
#         work happened; do not retry, push or fall back to another commit path;
#       9 attempt failed otherwise: inspect before any retry or other commit path
set -uo pipefail
unset GIT_LITERAL_PATHSPECS GIT_GLOB_PATHSPECS GIT_NOGLOB_PATHSPECS GIT_ICASE_PATHSPECS

die() { local code=$1; shift; printf '%s\n' "$@" >&2; exit "$code"; }

check="" has_check=0 staged=0 paths=()
while [ $# -gt 0 ]; do
  case $1 in
    --check)
      [ $# -ge 2 ] || die 2 "--check needs a command"
      case $2 in ""|-*) die 2 "--check needs a command" ;; esac
      [ -n "${2//[[:space:]]/}" ] || die 2 "--check needs a command"
      check=$2; has_check=1; shift 2 ;;
    --staged) staged=1; shift ;;
    --) shift; paths+=("$@"); break ;;
    -*) die 2 "unknown option $1" ;;
    *) paths+=("$1"); shift ;;
  esac
done
if [ $staged -eq 1 ]; then
  [ ${#paths[@]} -eq 0 ] || die 2 "give --staged or paths, not both"
else
  [ ${#paths[@]} -gt 0 ] || die 2 "give --staged or paths"
fi
msg=$(cat); [ -n "$msg" ] || die 2 "empty message on stdin"

subject=$(printf '%s\n' "$msg" | head -1)
printf '%s\n' "$subject" | grep -Eq '^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)(\([^)]+\))?!?: [^ ].*[^.]$' \
  || die 6 "rejected subject: $subject"
printf '%s\n' "$msg" | grep -qi '^co-authored-by:' && die 6 "rejected: authorship footer"
expected_msg=$(printf '%s\n' "$msg" | git stripspace)

top=$(git rev-parse --show-toplevel) || die 3 "refused: not inside a work tree"
ref0=$(git symbolic-ref -q HEAD) || die 3 "refused: detached HEAD"
head0=$(git rev-parse -q --verify HEAD) || head0=unborn
case $ref0 in
  refs/heads/main|refs/heads/master)
    [ "${COMMIT_ALLOW_MAIN:-}" = 1 ] || die 3 "refused: on ${ref0#refs/heads/}; set COMMIT_ALLOW_MAIN=1 only when the user wants it" ;;
esac

# Fails when the branch or its tip moved, or a merge, rebase or similar is in progress.
identity_problem() {
  local r h state
  r=$(git symbolic-ref -q HEAD || echo detached); h=$(git rev-parse -q --verify HEAD || echo unborn)
  [ "$r $h" = "$ref0 $head0" ] || { echo "branch or HEAD moved: $ref0 $head0 -> $r $h"; return 0; }
  for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply sequencer; do
    [ ! -e "$(git rev-parse --git-path "$state")" ] || { echo "$state shows an operation in progress"; return 0; }
  done
  return 1
}
if p=$(identity_problem); then die 3 "refused: $p"; fi

# Index tree and tracked unstaged patch; every command must succeed.
snapshot() {
  local t u
  t=$(git write-tree) || return 1
  u=$(git -C "$top" diff --no-ext-diff --no-textconv --binary --no-relative --ignore-submodules=none --submodule=diff | git hash-object --stdin) || return 1
  printf '%s %s\n' "$t" "$u"
}
# One line per dirty tracked or untracked file: fingerprint, T or U, path. A
# fingerprint covers content and the executable bit; a submodule's covers its
# HEAD, its uncommitted diff and its untracked names. Fails on a name with a tab
# or newline, which would split a record.
hash_names() {
  local f h
  while IFS= read -r -d '' f; do
    case $f in *$'\t'*|*$'\n'*) return 1 ;; esac
    if [ -L "$top/$f" ]; then h="link:$(readlink "$top/$f")"
    elif [ -d "$top/$f" ]; then
      h="dir:$( { git -C "$top/$f" rev-parse HEAD; git -C "$top/$f" diff HEAD --no-ext-diff --no-textconv --binary
        git -C "$top/$f" ls-files -o --exclude-standard; } 2>&1 | git hash-object --stdin)"
    elif [ -e "$top/$f" ]; then
      h=$(git hash-object --no-filters -- "$top/$f" 2>/dev/null || echo unreadable); [ ! -x "$top/$f" ] || h="$h+x"
    else h=deleted; fi
    printf '%s\t%s\t%s\n' "$h" "$1" "$f"
  done
}
files() {
  { git -C "$top" diff --name-only -z --no-renames --no-relative --no-ext-diff --ignore-submodules=none | hash_names T &&
    git -C "$top" ls-files -z --others --exclude-standard | hash_names U; } | sort -u
}
# "changed T|U <path>" for listed files altered or gone; "new T|U <path>" for newly
# listed ones. T is tracked, U untracked, as first listed.
compare_files() {
  awk -F'\t' 'NR==FNR { if ($3 != "") { b[$3] = $1; tb[$3] = $2 }; next }
    { if ($3 != "") { a[$3] = $1; t[$3] = $2 } }
    END { for (p in b) if (!(p in a) || a[p] != b[p]) print "changed " tb[p] " " p
          for (p in a) if (!(p in b)) print "new " t[p] " " p }' \
    <(printf '%s\n' "$1") <(printf '%s\n' "$2") | sort
}

# A path whose index entry differs from the file on disk, or that is staged as
# deleted while a file exists there again.
partial_paths() {
  local name
  while IFS= read -r -d '' name; do
    if ! git -C "$top" diff --quiet --no-ext-diff --no-textconv --ignore-submodules=none -- ":(top,literal)$name" \
      || { { [ -e "$top/$name" ] || [ -L "$top/$name" ]; } && ! git -C "$top" cat-file -e ":$name" 2>/dev/null; }; then
      printf '%s\n' "$name"
    fi
  done
}
cached_names() { git diff --cached --name-only -z --no-renames --no-relative --no-ext-diff --ignore-submodules=none "$@"; }

# Prints the paths of "changed" and "new T" entries of compare_files, minus the
# boundary paths; with "tracked", only entries for tracked files.
outside_work() {
  compare_files "$1" "$2" | awk -v only="${3:-}" '($1 == "changed" && (only == "" || $2 == "T")) || ($1 == "new" && $2 == "T")' \
    | sed -E 's/^(changed|new) [TU] //' | grep -vxF -f <(printf '%s\n' "${boundary:-}") || true
}
flagged() { git ls-files -v -z "$@" | tr '\0' '\n' | grep -E '^([a-z]|S) ' | cut -c3- || true; }

unstage_paths() {
  [ $staged -eq 0 ] || return 0
  if [ "$head0" = unborn ]; then git rm -r -q --cached -f --ignore-unmatch -- "${lit[@]}"
  else git reset -q -- "${lit[@]}"; fi
}

filesA=$(files) || die 4 "could not record the worktree; a file name with a tab or newline needs the commit skill"
[ -z "$(cached_names | tr '\n\0' '\t\n' | grep "$(printf '\t')")" ] || die 4 "a staged file name has a tab or newline; use the commit skill"
if [ $staged -eq 0 ]; then
  lit=() excl=()
  for p in "${paths[@]}"; do lit+=(":(literal)$p"); excl+=(":(literal,exclude)$p"); done
  outside() { git diff --cached --name-only --no-renames --no-relative --no-ext-diff --ignore-submodules=none -- ':(top)' "${excl[@]}"; }
  others=$(outside) || die 4 "could not list the index"
  [ -z "$others" ] || die 4 "index holds entries outside the paths:" "$others"
  partial=$(cached_names -- "${lit[@]}" | partial_paths) || die 4 "could not list the index"
  [ -z "$partial" ] || die 4 "staged and unstaged changes in the same path; use the commit skill:" "$partial"
  f=$(flagged -- "${lit[@]}"); [ -z "$f" ] || die 4 "assume-unchanged or skip-worktree paths; use the commit skill:" "$f"
  named=$( { git diff --name-only -z --no-renames --no-relative -- "${lit[@]}"; cached_names -- "${lit[@]}"
    git ls-files -z --others --exclude-standard --full-name -- "${lit[@]}"; } | tr '\0' '\n' | sort -u) || die 4 "could not list the paths"
  fingerprint_named() { printf '%s\n' "$named" | grep -v '^$' | tr '\n' '\0' | hash_names N; }
  namedA=$(fingerprint_named)
  for p in "${lit[@]}"; do
    # A path already staged as deleted no longer matches anything git add can take.
    git add -- "$p" 2>/dev/null || [ -n "$(cached_names -- "$p")" ] || {
      if q=$(identity_problem); then die 8 "while staging: $q"; fi
      die 4 "git add failed for ${p#:(literal)}"; }
  done
  [ "$(fingerprint_named)" = "$namedA" ] || die 8 "named files changed on disk while staging"
  if p=$(identity_problem); then die 8 "after staging: $p"; fi
  others=$(outside) || die 4 "could not list the index"
  [ -z "$others" ] || die 4 "entries outside the paths entered the index while staging:" "$others"
  partial=$( { cached_names -- "${lit[@]}" | partial_paths
    git diff --name-only --no-relative -- "${lit[@]}"
    git ls-files --others --exclude-standard --full-name -- "${lit[@]}"; } | sort -u) || die 4 "could not list the index"
  [ -z "$partial" ] || die 4 "named files differ from the index after staging:" "$partial"
  boundary=$(cached_names -- "${lit[@]}" | tr '\0' '\n')
else
  boundary=$(cached_names | tr '\0' '\n')
  f=$(cached_names | xargs -0 git -C "$top" ls-files -v -z -- 2>/dev/null | tr '\0' '\n' | grep -E '^([a-z]|S) ' | cut -c3- || true)
  [ -z "$f" ] || die 4 "assume-unchanged or skip-worktree paths; use the commit skill:" "$f"
  partial=$(cached_names | partial_paths) || die 4 "could not list the index"
  [ $has_check -eq 0 ] || [ -z "$partial" ] || die 4 "the check would test content that is not staged:" "$partial"
fi
git diff --cached --quiet --ignore-submodules=none && die 4 "nothing staged"
filesB=$(files) || die 4 "could not record the worktree"
o=$(outside_work "$filesA" "$filesB"); [ -z "$o" ] || die 8 "other work changed while staging:" "$o"

before=$(snapshot) || die 4 "could not record the baseline"
echo "staged:"; git diff --cached --stat --no-ext-diff
if [ $has_check -eq 1 ]; then
  out=$(bash -c "$check" 2>&1); rc=$?
  if p=$(identity_problem); then git status --short; die 8 "the check changed the repository: $p; inspect before anything else"; fi
  filesC=$(files) || die 4 "could not record the worktree"
  o=$(outside_work "$filesB" "$filesC" tracked); [ -z "$o" ] || die 8 "the check changed other work:" "$o"
  # Checks often rewrite generated files that are not ignored, such as bytecode;
  # the commit cannot include them, so a rewrite is reported, not refused.
  o=$(outside_work "$filesB" "$filesC"); [ -z "$o" ] || printf '%s\n' "the check changed untracked files:" "$o"
  o=$(cached_names | tr '\0' '\n' | grep -vxF -f <(printf '%s\n' "$boundary") || true)
  [ -z "$o" ] || { git status --short; die 8 "the check staged files outside the commit:" "$o"; }
  after=$(snapshot) || die 5 "could not record the state after the check"
  [ "$after" = "$before" ] || { git status --short; die 5 "the check changed the index or tracked files; nothing committed"; }
  if [ $rc -ne 0 ]; then
    printf '%s\n' "$out" | tail -20
    unstage_paths || die 9 "check failed (exit $rc) and the paths could not be unstaged; inspect"
    if p=$(identity_problem); then die 8 "after unstaging: $p"; fi
    die 5 "check failed (exit $rc); nothing committed"
  fi
  echo "check passed: $check"
fi
files0=$(files) || die 4 "could not record the worktree"
untracked_in() { [ $staged -eq 1 ] || git ls-files --others --exclude-standard --full-name -- "${lit[@]}"; }
inside0=$(untracked_in) || die 4 "could not list the paths"
if p=$(identity_problem); then die 8 "before committing: $p"; fi
read -r tree0 unstaged0 <<<"$before"

printf '%s\n' "$msg" | git commit -q --cleanup=whitespace -F -; rc=$?
ref1=$(git symbolic-ref -q HEAD || echo detached)
head1=$(git rev-parse -q --verify HEAD || echo unborn)
now=$(snapshot) || now="unavailable unavailable"
read -r tree1 unstaged1 <<<"$now"
files1=$(files) || files1="unavailable"
delta=$(compare_files "$files0" "$files1")

if [ $rc -ne 0 ]; then
  [ "$ref1 $head1" = "$ref0 $head0" ] || die 8 "commit exit $rc, but the branch or HEAD moved: $ref0 $head0 -> $ref1 $head1; do not retry or push"
  echo "commit exit $rc; branch and HEAD unchanged"
  [ "$tree1" = "$tree0" ] || echo "index changed during the attempt"
  [ -z "$delta" ] || printf '%s\n' "changed during the attempt:" "$delta"
  [ $staged -eq 0 ] || { git status --short; exit 9; }
  # Only a hook's edit to tracked files inside the paths makes a rerun safe.
  hook_edits=$(printf '%s\n' "$delta" | awk '$1 == "changed" || ($1 == "new" && $2 == "T")' | sed -E 's/^(changed|new) [TU] //' \
    | grep -xF -f <(printf '%s\n' "$boundary") || true)
  new_inside=$(comm -13 <(printf '%s\n' "$inside0" | sort) <(untracked_in | sort))
  unstage_paths || die 9 "the paths could not be unstaged; inspect before any retry"
  if p=$(identity_problem); then die 8 "after unstaging: $p"; fi
  git status --short
  git diff --cached --quiet --ignore-submodules=none || { echo "the index still holds changes"; exit 9; }
  files2=$(files) || exit 9
  o=$(outside_work "$files0" "$files2")
  [ -z "$o" ] || { printf '%s\n' "changed outside the paths:" "$o"; exit 9; }
  [ -z "$new_inside" ] || { printf '%s\n' "new untracked files inside the paths:" "$new_inside"; exit 9; }
  [ -n "$hook_edits" ] || { echo "no hook edit to the named files; inspect the failure"; exit 9; }
  exit 7
fi

problems=()
[ "$ref1" = "$ref0" ] || problems+=("branch changed from $ref0 to $ref1")
if [ "$head0" = unborn ]; then expected_parents=$head1; else expected_parents="$head1 $head0"; fi
[ "$(git rev-list --parents -n 1 HEAD)" = "$expected_parents" ] || problems+=("parents are not exactly ${head0}")
[ "$(git rev-parse HEAD^{tree})" = "$tree0" ] || problems+=("commit tree differs from the staged tree")
[ "$tree1" = "$tree0" ] || problems+=("index differs from the commit")
[ "$unstaged1" = "$unstaged0" ] || problems+=("tracked unstaged work changed")
[ "$(git log -1 --no-show-signature --format=%B HEAD | git stripspace)" = "$expected_msg" ] || problems+=("commit message differs from the one given")
altered=$(outside_work "$files0" "$files1")
[ "$files1" != unavailable ] || problems+=("the post-commit worktree inventory failed")
committed=$(git diff-tree -r --root --no-commit-id --name-only -z --no-renames --ignore-submodules=none HEAD | tr '\0' '\n' | sort)
[ "$committed" = "$(printf '%s\n' "$boundary" | sort)" ] || problems+=("committed paths differ from the boundary")
for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply sequencer; do
  [ ! -e "$(git rev-parse --git-path "$state")" ] || problems+=("$state shows an operation in progress")
done
[ -z "$altered" ] || problems+=("files outside the commit changed: $(printf '%s' "$altered" | tr '\n' ';')")
if [ ${#problems[@]} -gt 0 ]; then
  printf 'verification mismatch: %s\n' "${problems[@]}"
  echo "commit $(git rev-parse --short HEAD) exists on $ref1; do not retry or push before inspecting it"
  git status --short
  exit 8
fi
echo "committed $(git log -1 --no-show-signature --format='%h %G? %s')"
created=$(printf '%s\n' "$delta" | awk '$1 == "new" && $2 == "U" { $1 = $2 = ""; sub(/^  /, ""); print }')
[ -z "$created" ] || printf '%s\n' "new untracked files after the commit:" "$created"
git status --short || true
exit 0
