---
name: review
description: Review code changes for bugs and report findings by severity. Takes an optional branch, commit, range or path.
---

Find real problems in a change. Do not edit files, commit, or post anything unless the user asks.

## 1. Choose the change

- The input names a commit, range, branch or path: review that. For a branch, compare with where it left the default branch: `git diff <default>...<branch>`, with three dots.
- No input: review uncommitted work, staged, unstaged and untracked (`git status --short`, `git diff HEAD`, and read the untracked files). If there is none, review the current branch the same way: `git diff <default>...HEAD`. A clean working tree is not the end of the review.
- `git status --short --branch` names the current branch. The default branch is usually `main` or `master`; `git log -1 --oneline main` tells whether it exists. `git branch` may need approval.
- If nothing is left to review, say so and stop.

Run each Git command on its own and without `printf`, `$(...)` or other additions: plain read-only commands need no approval, combined ones may.

Say in one line what you are reviewing.

## 2. Read beyond the diff

For every changed function, read the whole function and search for its callers. Check the project's own instructions and existing tests. A diff alone hides most bugs.

Then take the changes one by one, also those of a single character. For each changed condition, operator, key, constant or default, name an input for which the old and the new code differ, such as a value equal to a limit, an empty one or one of another type. Compare the new result with what the docstring, the comments, the callers and the tests say. A difference that nothing in the change explains is a finding, even when an obvious bug sits next to it.

Look for:

- wrong results: conditions, boundaries, empty and missing values, units, order of operations
- callers, tests or documents that still expect the old behaviour, name or return value
- errors swallowed, or resources, locks and temporary files left behind
- races, repeated runs, and state left half written after a failure
- input from outside reaching a shell, a path, a query or a page; secrets in logs
- removed code that something still needed
- project rules the change breaks

## 3. Check each finding

Before reporting a problem, name the input or state that triggers it and what goes wrong. Follow the code to confirm it, and run a small check when that is cheap, such as the tests of the changed code. Drop what you cannot support; mark what stays uncertain. Do not report style, taste, or problems that were there before the change, unless the change makes them worse.

## 4. Report

List findings from most to least severe. For each one give `path:line`, what goes wrong, the case that triggers it, and a short fix. If there are none, say so plainly. End with what you did not check. Answer in the user's language.
