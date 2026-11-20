"""Tests that a heredoc body nothing runs is data to the self-subcommand floors.

``cat``, ``tee`` and a bare ``python -`` with no way to shell out only store or print
their body, so a cloud command written in it is a mention. A body a shell or
an interpreter runs, or one the outer shell expands, is still read as commands.
"""

from __future__ import annotations

import pytest
from denied_commands_security_helpers import _NAME

from kiro_crew import security
from kiro_crew.security import is_denied

# Each test starts with the macOS libc and libproc handle caches unbuilt and puts them
# back after, as every test of the test_denied_commands_security family does (see conftest.py).
pytestmark = pytest.mark.usefixtures("fresh_darwin_libc_handles")

_CLOUD = f"{_NAME} cloud launch --no-login"
_RULE = "self-protection-cloud"


def _floor(cmd: str) -> "str | None":
    """The floor id that refused *cmd*, or None when it is allowed."""
    verdict = is_denied(cmd)
    if verdict is None:
        return None
    return verdict.splitlines()[0].removeprefix(security.DENY_REASON_PREFIX)


@pytest.mark.parametrize(
    "cmd",
    [
        # The issue's repro: Python writes the text into a Markdown file.
        "python3 - <<'EOF'\nfrom pathlib import Path\n"
        f'Path("note.md").write_text("Pass `{_CLOUD}` to skip the sign-in.\\n")\nEOF',
        f"python3 <<'EOF'\nprint('{_CLOUD}')\nEOF",
        f"cat > note.md <<'EOF'\nRun `{_CLOUD}` first.\n{_CLOUD}\nEOF",
        f"cat <<EOF > note.md\n{_CLOUD}\nEOF",
        f"tee -a note.md <<'EOF'\n{_CLOUD}\nEOF",
        f"cat > a.md <<'EOF'\n{_CLOUD}\nEOF\ngit add a.md && git status",
    ],
)
def test_data_heredoc_body_is_allowed(cmd):
    assert _floor(cmd) is None


@pytest.mark.parametrize(
    "cmd",
    [
        # A shell or interpreter runs the body.
        f"bash <<'EOF'\n{_CLOUD}\nEOF",
        f"sh -s <<'EOF'\necho hi\n{_CLOUD}\nEOF",
        f"perl <<'EOF'\n`{_CLOUD}`;\nEOF",
        f"python3 - <<'EOF'\nimport os\nos.system('`{_CLOUD}`')\nEOF",
        f"python3 - <<'EOF'\nimport subprocess\nsubprocess.run('`{_CLOUD}`', shell=True)\nEOF",
        f"python3 tool.py <<'EOF'\n{_CLOUD}\nEOF",
        # The body reaches a shell around the data program.
        f"cat <<'EOF' | sh\n{_CLOUD}\nEOF",
        f"bash -c \"$(cat <<'EOF'\n{_CLOUD}\nEOF\n)\"",
        f"cat > >(bash) <<'EOF'\n{_CLOUD}\nEOF",
        f"{{ cat <<'EOF'\n{_CLOUD}\nEOF\n}} | bash",
        # The outer shell expands an unquoted body before cat sees it.
        f"cat > note.md <<EOF\n$({_CLOUD})\nEOF",
        f"python3 - <<EOF\nprint('`{_CLOUD}`')\nEOF",
        # A command after the body is not part of it.
        f"cat > note.md <<'EOF'\nnotes\nEOF\n{_CLOUD}",
        f"cat > note.md <<'EOF'\nnotes\\\nEOF\n{_CLOUD}",
    ],
)
def test_executed_heredoc_body_is_still_refused(cmd):
    assert _floor(cmd) == _RULE
