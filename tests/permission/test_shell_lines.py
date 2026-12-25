"""What deny and ask rules see in commands of several lines and in substitutions."""

import pytest

from wright.domain.policy.permission.settings import (
    PermissionSettings,
    shell_rule_certain,
    shell_rule_matches,
)
from wright.infrastructure.config.permission_store import packaged_permission_document

STOCK_ASKS = [rule.pattern for rule in PermissionSettings.from_dict(packaged_permission_document()).ask]


def asked(command):
    return any(shell_rule_matches(pattern, command, effect="ask") for pattern in STOCK_ASKS)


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


@pytest.mark.parametrize("command", [
    "git diff $(git merge-base main HEAD)",
    "git diff `git merge-base main HEAD`...HEAD",
    "git commit -m \"$(cat <<'EOF'\nfix: don't \"x\" `y` (z)\n\n# head\nEOF\n)\"",
    "git commit -m \"$(cat <<'EOF'\nfix: don't, and it's\nEOF\n)\" && git status",
    "if [ -z \"$(git status --porcelain)\" ]; then echo clean; fi",
    "for f in $(git ls-files '*.py'); do wc -l \"$f\"; done",
    "x=$(date +%s); echo \"took $x\"",
    "cd \"$(git rev-parse --show-toplevel)\" && ls",
    "git -C $(pwd) status",
    "sudo chown $(whoami) file",
    "docker exec -it $(docker ps -q) bash",
    "bash run.sh \"$(date)\"",
    "env A=\"$(date)\" npm test",
    "cat <<EOF > notes\nnow $(date) ${USER}\nEOF",
    "echo \"${HOME}/x\" ${x:-1} \"${f%.py}.txt\" \"${p##*/}\"",
    "echo $(grep -c 'a)' file)",
    "t=$(mktemp -d); trap 'rm -rf \"$t\"' EXIT",
])
def test_ordinary_substitutions_do_not_match(command):
    assert not denied(command)


@pytest.mark.parametrize("command", [
    "echo \"$(echo \"$(rm -rf /)\")\"",
    "echo `echo \\`rm -rf /\\``",
    "x=$(rm -rf /)",
    "echo x > $(rm -rf /)",
    "echo ${x:-$(rm -rf /)}",
    "cat <<E\n${x:-`rm -rf /`}\nE",
    # The unknown text may be the program, or complete the denied command.
    "$(echo rm) -rf /",
    "r$(echo m) -rf /",
    "rm -rf $(echo /)",
    "rm $(echo -rf) /",
    "rm -rf \"${x:-/}\"",
    "sudo $(echo rm) -rf /",
    "env A=$(echo 'b rm') -rf /",
    "eval \"$(echo rm -rf /)\"",
    "bash -c \"$(echo rm -rf /)\"",
    "bash \"$(echo -c)\" 'rm -rf /'",
    "echo \"$(echo rm -rf /)\" | sh",
    "bash <<E\n$(echo rm -rf /)\nE",
    # A shell in a substitution reads the here-document around it.
    "while read a; do x=$(sh); done <<'E'\nrm -rf /\nE",
])
def test_substitutions_do_not_hide_a_denied_command(command):
    assert denied(command)


@pytest.mark.parametrize("command", [
    # bash 3.2 ends these substitutions at the first ), inside the text.
    "echo \"$(cat <<'E'\n)\" $(rm -rf /)\nE\n)\"",
    "x=$(cat <<'E'\n) & rm -rf /\nE\n)",
    "x=$(cat <<'E'\n${x:- a) b\nrm -rf /\nE\n)",
    "x=$(cat <<'E'\n$[ a) b\nrm -rf /\nE\n)",
    # Other versions end the text at E).
    "x=$(cat <<'E'\nE)\nrm -rf /\nE\n)",
    # The ) belongs to a pattern, a comment or a subscript.
    "echo \"$(case x in x) echo ';; esac)\"; rm -rf /; echo \"'",
    "echo \"$(echo # )\n)\"; rm -rf /",
    "echo \"$(a[)]=1; rm -rf /)\"",
    # An escaped quote does not end $'...'.
    "echo $'\\'';rm -rf /;echo \\'",
    # The line goes on in the middle of $(.
    "echo \"$\\\n(rm -rf /)\"",
    # Not comments.
    "(( 1 # 2 )); rm -rf /",
    "echo a\v# ; rm -rf /",
])
def test_readings_that_differ_count_as_a_match(command):
    assert denied(command)


@pytest.mark.parametrize("command", [
    "RM -rf /",
    "time -p rm -rf /",
    "r{m,} -rf /",
    "env $x -rf /",
    "bash -c -e 'rm -rf /'",
    "eval -- 'rm -rf /'",
    "trap 'rm -rf /' EXIT",
    "function f { rm -rf /; }; f",
    "coproc rm -rf /",
])
def test_other_ways_to_name_the_program(command):
    assert denied(command)


@pytest.mark.parametrize("command, expected", [
    ("git $(echo push)", True),
    ("git -C $(echo . push) status", True),
    ("git \"$(echo push)\"", True),
    ("git log $(echo push)", False),
])
def test_unknown_git_arguments_may_be_the_subcommand(command, expected):
    assert shell_rule_matches("git push*", command, effect="deny") is expected


def test_unknown_text_is_compared_with_every_kind_of_pattern():
    for pattern, expected in (("a [xy]?z", True), ("a [!b]*", True), ("a b", True), ("c*", False), ("ab", False)):
        assert shell_rule_matches(pattern, 'a "$(b)"', effect="ask") is expected


def test_a_substitution_is_never_allowed_by_a_rule():
    assert not shell_rule_matches("echo *", "echo $(ls)", effect="allow")


@pytest.mark.parametrize("command", [
    "echo $((1+2)) $(((a+b)*c)) $((16#ff))",
    "sleep $((2**i))",
    "timeout $((60*5)) pytest -q",
    "head -n \"$((n + 1))\" file",
    "echo $(( $(date +%s) - start ))",
    "echo $(( ${#names} % ${size:-4} ))",
    "for ((i=0; i<$(nproc); i++)); do echo $i; done",
    "cat <<EOF\ntotal $((a + b))\nEOF",
    "diff <(sort a) <(sort b)",
    "comm -23 <(git ls-files | sort) <(ls | sort) > missing.txt",
    "while read -r f; do wc -l \"$f\"; done < <(git ls-files)",
    "while read -r f; do wc -l \"$f\"; done <<< \"$(git ls-files)\"",
    "make 2> >(tee errors.log >&2)",
    "cat > \"$f\" <<'EOF'\nit's text\nEOF",
    "\"$HOME/bin/tool\" --version",
    "\"$(pwd)/node_modules/.bin/tsc\" -p .",
])
def test_arithmetic_and_streams_do_not_match(command):
    assert not denied(command) and not asked(command)


@pytest.mark.parametrize("command", [
    "echo $(( $(rm -rf /) + 1 ))",
    "(( $(rm -rf /) ))",
    "for ((i=0; i<$(rm -rf /); i++)); do :; done",
    "((1)); rm -rf /",
    # Not arithmetic but a subshell.
    "echo $((rm -rf /) )",
    "echo $((rm -rf /) | (cat))",
    "((rm -rf /) | (cat))",
    "echo $((\nrm -rf /\n))",
    "cat <(rm -rf /)",
    "echo x > >(rm -rf /)",
    "cat < <(rm -rf /)",
    # These run what the commands print.
    "bash <(echo rm -rf /)",
    "bash < <(echo rm -rf /)",
    ". <(echo rm -rf /)",
    "source <(echo rm -rf /)",
    ". /dev/stdin <<'E'\nrm -rf /\nE",
    "env $x <<'E'\nrm -rf /\nE",
    "\"$X/rm\" -rf /",
    "$X/tool a",
    "\"$X\" -rf /",
])
def test_arithmetic_and_streams_hide_nothing(command):
    assert denied(command)


@pytest.mark.parametrize("command, certain", [
    ("rm -rf /", True),
    ("cd /tmp && sudo rm -rf /", True),
    ("rm -rf $(cat list) /", True),
    ("bash -c 'rm -rf /'", True),
    # Written out next to something unreadable.
    ("$(cat command); rm -rf /", True),
    ("echo $[1]\nrm  -rf /", True),
    ("rm -rf $(cat list)", False),
    ("$(cat command) -rf /", False),
    ("x=$(ls # all\n)", False),
])
def test_a_deny_rule_forbids_only_what_it_certainly_covers(command, certain):
    assert denied(command)
    assert shell_rule_certain("rm -* /", command) is certain


def test_deep_nesting_counts_as_a_match():
    assert denied("echo " + "$(" * 5000)
    assert denied("echo " + "$(echo " * 20 + ")" * 20)
    assert not denied("env " * 200 + "ls")


@pytest.mark.parametrize("command", [
    'echo "$(date)"',
    "printf '%s' \"$(cat \"$TMPDIR/tool.txt\")\"",
    "git commit -m \"$(cat <<'E'\nfix: a thing\nE\n)\"",
    "for f in $(ls); do wc -l \"$f\"; done",
    "kill $(cat server.pid)",
    "echo `git rev-parse HEAD`",
])
def test_a_substitution_alone_needs_no_question(command):
    assert not asked(command)


@pytest.mark.parametrize("command", [
    'echo "$(rm notes.txt)"',
    "rm $(cat list)",
    'echo "$(sudo id)"',
    "sudo $(cat command)",
    "env A=1 sudo $(cat command)",
    'echo "$(git push origin main)"',
    "git $(cat subcommand)",
    "git push $(cat remote)",
    'sh -c "git push $(cat remote)"',
    # What runs is unknown.
    "$(cat command)",
    "env $(cat command)",
    'bash -c "$(cat command)"',
    "find . -exec $(cat command) {} +",
    "echo $((x)) <(sudo ls)",
    ". <(ls)",
])
def test_a_program_worth_asking_about_is_found_around_a_substitution(command):
    assert asked(command)


def test_deny_rules_still_count_unknown_text_as_a_match():
    assert shell_rule_matches("* sudo *", 'echo "$(date)"', effect="deny")
    assert shell_rule_matches("*git push*", 'echo "$(date)"', effect="deny")
