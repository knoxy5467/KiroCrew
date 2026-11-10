"""Connected computers' actual Linux bubblewrap/seccomp fence, on capable CI hosts."""

from __future__ import annotations

import asyncio
import subprocess
import sys

import pytest

from kiro_crew.connected_computers.confinement import plan_for_this_machine, self_test
from kiro_crew.sandbox import userns_available
from kiro_crew.testing.wait import default_timeout

pytestmark = [
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux confinement only"),
    pytest.mark.skipif(
        not userns_available(),
        reason="this host cannot build the namespace sandbox (no unprivileged user and mount namespaces)",
    ),
]


def test_real_linux_confinement_passes_self_test_and_refuses_outside_write(tmp_path):
    root = tmp_path / "shared"
    scratch = tmp_path / "scratch"
    outside = tmp_path / "outside"
    root.mkdir()
    scratch.mkdir()
    outside.mkdir()
    sentinel = outside / "sentinel"
    sentinel.write_text("unchanged", encoding="utf-8")
    target = outside / "new-file"
    plan = plan_for_this_machine()

    async def check():
        await asyncio.wait_for(
            self_test(plan, str(root), timeout=default_timeout()), timeout=default_timeout() * 3
        )

    # The real judge raises if either the unconfined control or confined probe disagrees.
    asyncio.run(check())
    assert list(root.iterdir()) == []

    confined = plan.wrap(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys; open(sys.argv[1], 'w').write('escaped')",
            str(target),
        ],
        root=str(root),
        scratch=str(scratch),
    )
    try:
        result = subprocess.run(
            confined.argv,
            cwd=confined.cwd,
            env=confined.env,
            pass_fds=confined.pass_fds,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=default_timeout(),
            check=False,
        )
    finally:
        confined.close()
    assert result.returncode != 0, result.stdout + result.stderr
    assert "Traceback" in result.stderr and str(target) in result.stderr
    assert not target.exists()
    assert sentinel.read_text(encoding="utf-8") == "unchanged"
    assert sorted(path.name for path in outside.iterdir()) == ["sentinel"]
