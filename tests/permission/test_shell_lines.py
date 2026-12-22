"""What deny and ask rules see in commands of several lines."""

import pytest

from wright.domain.policy.permission.settings import shell_rule_matches


def denied(command: str) -> bool:
    return shell_rule_matches("rm -* /", command, effect="deny")


@pytest.mark.parametrize("command", [
    "python - <<'PY'\nimport shutil\nprint(1 < 2, \"it's\")\nPY",
    "cat > notes.txt <<EOF\nrm -rf / is dangerous, $USER\nEOF",
    "cat <<-EOF\n\ttext\n\tEOF\ngit status",
    "cat <<A <<'B'\none\nA\ntwo\nB\nls",
    "cd src\nls -la\ngit diff",
    "pytest -q \\\n  tests",
])
def test_ordinary_commands_of_several_lines_do_not_match(command):
    assert not denied(command)


@pytest.mark.parametrize("command", [
    "ls\nrm -rf /",
    "cat <<'E'\ntext\nE\nrm -rf /",
    # A shell runs the text it is given.
    "bash <<'E'\nrm -rf /\nE",
    "cat <<'E' | sh\nrm -rf /\nE",
    "bash <<< 'rm -rf /'",
    # The end marker is not where it seems, or missing.
    "cat <<'E'\nE \nE\nrm -rf /",
    "cat <<'E'\n\tE\nE\nrm -rf /",
    "cat <<'E'\nrm -rf /",
    # << shifts a number here, so the next line is a command.
    "(( x <<2 ))\nrm -rf /\n2",
    "a[1 <<2]=3\nrm -rf /\n2",
    "echo $[1 <<2]\nrm -rf /\n2",
    # Substitutions run although the text is only input.
    "cat <<E\n$(rm -rf /)\nE",
    "cat <<E\n`rm -rf /`\nE",
    "echo $(rm -rf /)",
    # The program is found behind line continuations and redirections.
    "\\\n rm -rf /",
    "2>&1<<'E' rm -rf /\nE",
    "2>&1</dev/null rm -rf /",
    "ls\r\nrm -rf /",
])
def test_nothing_hides_a_denied_command(command):
    assert denied(command)


def test_several_lines_are_never_allowed_by_a_rule_for_one_command():
    assert not shell_rule_matches("ls*", "ls\nls", effect="allow")
