"""A printed command, given to a real shell as it stands.

The line goes to the shell as a person pastes it: on the input of an interactive ``bash`` and an
interactive ``zsh`` that takes comments (the shells a terminal opens, which also read a ``!``), and on
the input of ``sh``. ``poisson-prove`` and ``poisson-trace`` on that shell's path are a stand-in that
writes down the words it was given, so what is compared is what the command would have received, and
nothing of Prove runs.

``sh`` and ``bash`` are on every machine the suite runs on; ``zsh``, the Mac's own shell, is used where
the machine has it. ``SHELLS`` names the ones there are.
"""

from __future__ import annotations

import atexit
import functools
import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

from poisson_prove import _look

#: How each shell is started, without the user's own settings.
STARTED = {
    "sh": ("sh",),
    "bash": ("bash", "--norc", "--noprofile", "-i"),
    "zsh": ("zsh", "-f", "-i", "-o", "interactivecomments"),
}
#: The ones this machine has.
SHELLS = tuple(name for name in STARTED if shutil.which(name))
#: Writes how many words it was given and then each of them, a NUL after every one.
STAND_IN = '#!/bin/sh\n{ printf "%s\\0" "$#"; for word; do printf "%s\\0" "$word"; done; } >> "$ARRIVED"\n'


@functools.cache
def _folder() -> Path:
    """The stand-ins and a home for the shells, made once for the process and removed with it."""
    folder = Path(tempfile.mkdtemp(prefix="prove-shells-"))
    atexit.register(shutil.rmtree, folder, True)
    for name in ("poisson-prove", "poisson-trace"):
        (folder / name).write_text(STAND_IN, encoding="utf-8")
        (folder / name).chmod(0o755)
    return folder


def arrived(shell: str, lines: Sequence[str]) -> list[list[str]]:
    """The words each command the lines started was given, when ``lines`` are pasted into ``shell``."""
    folder = _folder()
    (folder / "arrived").write_bytes(b"")
    env = {key: value for key, value in os.environ.items() if key not in ("ENV", "BASH_ENV", "HISTFILE", "ZDOTDIR")}
    env.update(PATH=os.pathsep.join([str(folder), env.get("PATH", os.defpath)]), HOME=str(folder), ARRIVED=str(folder / "arrived"))
    # A session of its own: an interactive shell would otherwise take the terminal the suite was started from.
    subprocess.run(STARTED[shell], input="".join(f"{line}\n" for line in lines).encode(), env=env, cwd=folder,
                   capture_output=True, timeout=60, start_new_session=True)
    words = (folder / "arrived").read_bytes().decode().split("\0")[:-1]
    given = []
    while words:
        count = int(words[0])
        given.append(words[1 : 1 + count])
        words = words[1 + count :]
    return given


def as_read(line: str) -> list[str]:
    """The words of a printed command as every shell here reads them, the command's own name first.
    They are the ones the quotes on the line mean, or this fails and says which shell read what."""
    meant = _look.split(line)
    read = {shell: arrived(shell, [line]) for shell in SHELLS}
    assert read == {shell: [meant[1:]] for shell in SHELLS}, f"{line}\nmeans {meant[1:]}\nand is read as {read}"
    return meant
