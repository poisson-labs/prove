"""A ``[chaos]`` fault reaches a client built on ``httpx2`` as it reaches one built on ``httpx``.

openai 3 builds its client on ``httpx2``. The seam used to hook ``httpx`` alone, so with ``httpx``
loaded by anything else a faulted arm ran untouched and read as a measurement, and with ``httpx``
not loaded the sweep was refused in words that named only ``httpx``.

Every case runs in a Python process of its own, started for the test: the seam is armed once per
process, and which client libraries a process has loaded is the thing under test. Nothing here
needs a key or a network: the model is a mock transport the test owns.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("httpx2", reason="openai 3's transport; openai 2 does not bring it")
openai = pytest.importorskip("openai", reason="the client under test")
if int(openai.__version__.split(".")[0]) < 3:  # pragma: no cover - the floors lane
    pytest.skip("openai 3 is the client that sends through httpx2", allow_module_level=True)
pytest.importorskip("httpx", reason="the cases with both libraries loaded need it")

SRC = Path(__file__).resolve().parents[1] / "src"
FAULT = "tool_corrupt_single"
SENT = '{"order": "forty-two"}'

#: The start of every child: the reply the stand-in model gives, and a helper that says whether
#: the tool arguments a reply carried are the ones the model sent.
PRELUDE = '''\
import asyncio, json, sys

from poisson_prove import chaos
from poisson_prove.chaos import ChaosError, ChaosSpec, injecting, position

SENT = __SENT__
CALL = {"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": SENT}}
BODY = {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": "tool_calls",
                     "message": {"role": "assistant", "content": None, "tool_calls": [CALL]}}]}
SPEC = ChaosSpec(fault=__FAULT__, rate=1.0)
MESSAGES = [{"role": "user", "content": "hi"}]


def arguments(reply):
    return reply.choices[0].message.tool_calls[0].function.arguments


def openai3_client():
    import httpx2, openai
    return openai.OpenAI(
        api_key="k", base_url="http://model.test/v1", max_retries=0,
        http_client=openai.DefaultHttpxClient(
            transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=BODY))),
    )


def openai3_async_client():
    import httpx2, openai

    async def reply(request):
        return httpx2.Response(200, json=BODY)

    return openai.AsyncOpenAI(
        api_key="k", base_url="http://model.test/v1", max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(reply)),
    )


def httpx_reply():
    import httpx
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=BODY)),
        base_url="http://model.test")
    body = client.post("/v1/chat/completions", json={"model": "m"}).json()
    return body["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]


def say(**facts):
    print(json.dumps(facts))
'''.replace("__SENT__", repr(SENT)).replace("__FAULT__", repr(FAULT))


def child(body: str, tmp_path: Path) -> dict[str, Any]:
    done = subprocess.run(
        [sys.executable, "-c", PRELUDE + textwrap.dedent(body)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=300,
        env={
            "PATH": str(Path(sys.executable).parent),
            "HOME": str(tmp_path),
            "PYTHONPATH": str(SRC),
            "OPENBLAS_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
        },
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_fault_reaches_openai_3s_own_client_when_httpx_is_loaded_too(tmp_path: Path) -> None:
    said = child(
        """
        import httpx
        client = openai3_client()
        chaos.install(SPEC)
        with injecting(SPEC, 7) as records:
            with position("plan", 1):
                got = arguments(client.chat.completions.create(model="m", messages=MESSAGES))
        say(got=got, applied=[r.applied for r in records], positions=[r.position for r in records])
        """,
        tmp_path,
    )
    assert said["applied"] == [True] and said["positions"] == ["plan:1"], said
    assert said["got"] != SENT, said


def test_a_fault_reaches_openai_3s_own_client_when_httpx_is_not_loaded(tmp_path: Path) -> None:
    said = child(
        """
        client = openai3_client()
        httpx_loaded = "httpx" in sys.modules
        chaos.install(SPEC)
        with injecting(SPEC, 7) as records:
            with position("plan", 1):
                got = arguments(client.chat.completions.create(model="m", messages=MESSAGES))
        say(got=got, applied=[r.applied for r in records], httpx_loaded=httpx_loaded)
        """,
        tmp_path,
    )
    assert said["httpx_loaded"] is False, "openai 3 loaded httpx: this case no longer tests httpx2 alone"
    assert said["applied"] == [True] and said["got"] != SENT, said


def test_a_fault_reaches_openai_3s_async_client(tmp_path: Path) -> None:
    said = child(
        """
        import httpx
        client = openai3_async_client()
        chaos.install(SPEC)

        async def run():
            with position("plan", 1):
                return arguments(await client.chat.completions.create(model="m", messages=MESSAGES))

        with injecting(SPEC, 7) as records:
            got = asyncio.run(run())
        say(got=got, applied=[r.applied for r in records])
        """,
        tmp_path,
    )
    assert said["applied"] == [True] and said["got"] != SENT, said


def test_with_both_libraries_loaded_a_fault_reaches_a_client_of_each(tmp_path: Path) -> None:
    said = child(
        """
        import httpx
        client = openai3_client()
        chaos.install(SPEC)
        with injecting(SPEC, 7) as records:
            with position("plan", 1):
                through_httpx2 = arguments(client.chat.completions.create(model="m", messages=MESSAGES))
            with position("solve", 1):
                through_httpx = httpx_reply()
        say(through_httpx2=through_httpx2, through_httpx=through_httpx,
            applied=[(r.position, r.applied) for r in records])
        """,
        tmp_path,
    )
    assert said["applied"] == [["plan:1", True], ["solve:1", True]], said
    assert said["through_httpx2"] != SENT and said["through_httpx"] != SENT, said


def test_a_client_library_loaded_after_the_seam_is_armed_is_reached_at_its_first_position(
    tmp_path: Path,
) -> None:
    said = child(
        """
        import httpx
        chaos.install(SPEC)
        loaded_at_install = "httpx2" in sys.modules
        with injecting(SPEC, 7) as records:
            client = openai3_client()
            with position("plan", 1):
                got = arguments(client.chat.completions.create(model="m", messages=MESSAGES))
        say(got=got, applied=[r.applied for r in records], loaded_at_install=loaded_at_install)
        """,
        tmp_path,
    )
    assert said["loaded_at_install"] is False, said
    assert said["applied"] == [True] and said["got"] != SENT, said


def test_a_call_outside_every_position_passes_untouched_through_httpx2(tmp_path: Path) -> None:
    said = child(
        """
        client = openai3_client()
        chaos.install(SPEC)
        with injecting(SPEC, 7) as records:
            got = arguments(client.chat.completions.create(model="m", messages=MESSAGES))
        say(got=got, seen=[(r.position, r.applied) for r in records])
        """,
        tmp_path,
    )
    assert said == {"got": SENT, "seen": [[None, False]]}, said


def test_disarming_gives_both_libraries_their_own_send_back(tmp_path: Path) -> None:
    said = child(
        """
        import httpx, httpx2
        own = (httpx.Client.send, httpx.AsyncClient.send, httpx2.Client.send, httpx2.AsyncClient.send)
        chaos.install(SPEC)
        armed = (httpx.Client.send, httpx.AsyncClient.send, httpx2.Client.send, httpx2.AsyncClient.send)
        chaos._uninstall()
        after = (httpx.Client.send, httpx.AsyncClient.send, httpx2.Client.send, httpx2.AsyncClient.send)
        say(hooked=[a is not b for a, b in zip(own, armed)], restored=after == own,
            hooks=list(chaos._installed_hooks()))
        """,
        tmp_path,
    )
    assert said == {"hooked": [True] * 4, "restored": True, "hooks": []}, said


def test_disarming_gives_a_library_loaded_after_arming_its_own_send_back(tmp_path: Path) -> None:
    said = child(
        """
        import httpx
        chaos.install(SPEC)
        import httpx2
        own = (httpx2.Client.send, httpx2.AsyncClient.send)
        with position("plan", 1):
            armed = (httpx2.Client.send, httpx2.AsyncClient.send)
        chaos._uninstall()
        say(hooked=[a is not b for a, b in zip(own, armed)],
            restored=(httpx2.Client.send, httpx2.AsyncClient.send) == own)
        """,
        tmp_path,
    )
    assert said == {"hooked": [True, True], "restored": True}, said


def test_a_process_with_neither_library_loaded_is_refused_naming_both(tmp_path: Path) -> None:
    said = child(
        """
        try:
            chaos.install(SPEC)
        except ChaosError as error:
            say(refused=str(error), loaded=[n for n in ("httpx", "httpx2") if n in sys.modules])
        else:
            say(refused=None)
        """,
        tmp_path,
    )
    assert said["loaded"] == [], said
    assert said["refused"] is not None, "a faulted arm with no client loaded was armed"
    assert "httpx" in said["refused"].replace("httpx2", "") and "httpx2" in said["refused"], said
    assert "openai" in said["refused"], said


def test_a_clean_arm_hooks_neither_library(tmp_path: Path) -> None:
    said = child(
        """
        import httpx, httpx2
        own = (httpx.Client.send, httpx.AsyncClient.send, httpx2.Client.send, httpx2.AsyncClient.send)
        clean = ChaosSpec(fault="none")
        chaos.install(clean)
        with position("plan", 1):
            now = (httpx.Client.send, httpx.AsyncClient.send, httpx2.Client.send, httpx2.AsyncClient.send)
        say(untouched=now == own, hooks=list(chaos._installed_hooks()))
        """,
        tmp_path,
    )
    assert said == {"untouched": True, "hooks": []}, said


ROLLOUT = '''\
"""A two-step agent on openai 3's own client; the model answers in process."""
import httpx2
import openai

from poisson_prove import Episode
from poisson_prove.chaos import position

SENT = __SENT__
CALL = {"id": "c1", "type": "function", "function": {"name": "lookup", "arguments": SENT}}
BODY = {"id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": "tool_calls",
                     "message": {"role": "assistant", "content": None, "tool_calls": [CALL]}}]}


def rollout(cfg, seed):
    client = openai.OpenAI(
        api_key="k", base_url="http://model.test/v1", max_retries=0,
        http_client=openai.DefaultHttpxClient(
            transport=httpx2.MockTransport(lambda request: httpx2.Response(200, json=BODY))),
    )
    got = []
    for step in ("plan", "solve"):
        with position(step, 1):
            reply = client.chat.completions.create(
                model="m", messages=[{"role": "user", "content": cfg["case"]}])
        got.append(reply.choices[0].message.tool_calls[0].function.arguments)
    outcome = "untouched" if got == [SENT, SENT] else "faulted"
    return Episode(outcome=outcome, t=1, horizon=1, meta={"case_id": cfg["case"]})
'''.replace("__SENT__", repr(SENT))

SWEEP = f"""\
target = "openai3_agent:rollout"
target_id = "openai3"
t_unit = "steps"
replicates = 3

[axes.case]
type = "categorical"
values = ["a", "b"]

[chaos]
fault = "{FAULT}"
rate = 1.0
"""

#: Runs the sweep in a process that has httpx loaded too, as any process with another HTTP
#: library in it has, and prints the stored outcomes.
SWEEP_CHILD = """
import io
import httpx
from poisson_prove import cli
from poisson_prove.store import Store

out, err = io.StringIO(), io.StringIO()
code = cli.main(["--store", "runs", "sweep", "faulted.toml", "--yes", "--max-mde", "1"],
                stdout=out, stderr=err, stdin=io.StringIO())
store = Store("runs")
(run,) = store.runs()
frame = store.read(run)
say(code=code, outcomes=sorted(frame["outcome"].tolist()), err=err.getvalue()[-600:])
"""


def test_a_faulted_sweep_of_an_openai_3_agent_faults_every_conversation(tmp_path: Path) -> None:
    (tmp_path / "openai3_agent.py").write_text(ROLLOUT, encoding="utf-8")
    (tmp_path / "faulted.toml").write_text(SWEEP, encoding="utf-8")
    said = child(SWEEP_CHILD, tmp_path)
    assert said["code"] == 0, said
    assert said["outcomes"] == ["faulted"] * 6, said
