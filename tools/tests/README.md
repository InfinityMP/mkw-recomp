# tools/tests

The rules of `tests/` and the tests of a change ([tests/README.md](../../tests/README.md) explains the layout).

| File | What it does |
|---|---|
| `layout.py` | Checks that `tests/` mirrors the source tree (folder, `test_<stem>[_aspect]` names, programs beside their test, helpers in `tests/_lib`) and that each mirror folder's README is the generated one; `--fix` writes them. Called by `tools/git/pre-commit` and the CI |
| `affected.py` | The tests of some files: their mirror and the tests that cite them by path; `--staged --run` runs those of a commit (`tools/git/pre-commit`), and `tools/runner/need.py` uses it before a game run |
| `gaps.py` | Source files without a test, ranked by their `fix` commits since a date (`--zones` per folder): where a test pays first |
| `undo_fix.py` | Runs a test against a temporary copy of its source with a fix undone (`<<<<`/`====`/`>>>>` blocks on stdin): 0 when some case fails, so the test catches that bug; 1 when all pass, 2 when no case ran |
| `notest.py` | Refuses a `fix`/`feat` commit that changes code and no test, unless its message has a `No-test: <why>` line; `--message` in `tools/git/commit-msg`, `--range` in the CI for every commit of a pull request |
