"""The lab release, M2: the option the baseline's figure comes behind.

By M2A-1 (2026-11-30 19:20) the per-scenario figure is in a ``runs/1`` entry only when
``runs --json --baseline`` asks for it; ``test_lr_m2_facts.py``'s B1 and B7 hold the two lists.
By M2B-2 (2026-12-02) the option without ``--json`` is a wrong command line: it is refused with
exit 2 and the commands that would work, and nothing is printed on stdout, since the table it
would otherwise print is 0.5.0's (F10) and has no place for the figure.

**Suite.** The code suite. The command runs as a child process, over the corpus's quickstart
store as 0.5.0 wrote it.
"""

from __future__ import annotations

from pathlib import Path

import test_lr_m1_contract as m1


def test_runs_baseline_without_json_is_refused_with_the_command_that_gives_it(tmp_path: Path) -> None:
    """M2B-2: ``runs --baseline`` exits 2 with one error line naming ``--json`` and the commands
    to type instead, on the store that was typed, and stdout is empty."""
    work = m1.work_copy(tmp_path)
    ran = m1.prove(work, "runs", "--baseline", "--store", "quickstart-runs")
    assert ran.code == 2, (ran.code, ran.err)
    assert ran.out == b"", ran.out[:200]
    lines = [line.strip() for line in ran.err.splitlines() if line.strip()]
    assert lines == [
        "error: --baseline goes with --json",
        "next: poisson-prove runs --json --baseline --store quickstart-runs",
        "next: poisson-prove runs --help",
    ], lines
