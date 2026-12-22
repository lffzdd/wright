---
name: init
description: Create or improve the project's AGENTS.md, the instructions coding agents read. Takes an optional note on what to stress.
---

Write an `AGENTS.md` at the top of the project that tells a coding agent what it cannot quickly work out from the code.

1. If `AGENTS.md` exists, read it first and improve it in place. Keep what the user wrote unless it is wrong; say what you change. Take over what is still true from similar files, such as `CLAUDE.md`, `.cursorrules` or `.github/copilot-instructions.md`.
2. Read the README, the manifest and build files, the CI configuration and the top of the source tree. Open some source and test files to see how they are really written.
3. Take commands from the manifest or CI, never from habit. Run the quick, harmless ones, such as lint or a single test, and leave out or mark any that fail. Do not install, deploy or publish anything.
4. Write the file. Include only what applies:
   - what the project is, in one or two sentences
   - commands: install, build, lint, all tests, one single test
   - how the parts fit together, where that takes several files to see
   - rules that differ from common practice, and traps found on the way
5. Keep it short, at most about 60 lines. Leave out lists of files, general advice such as "write tests", and anything you did not verify. Never copy secrets or personal paths.

Write in the language of the project's own documents. Finish by telling the user what the file covers and which commands you did and did not run.
