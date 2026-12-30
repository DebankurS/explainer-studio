import ast
import json
import os
import random
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_narrate import alive, program, until

QUEUE = Path(__file__).resolve().parents[1] / "scripts" / "worker_queue.py"

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the worker is a Unix machine")

DOCKER = """
import os, sys
from pathlib import Path
running = Path(os.environ["HOME"]) / "container"
with open(running.with_name("docker.log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if not running.exists():
    sys.exit(1)
if sys.argv[1] == "kill":
    running.unlink()
else:
    print("true")
"""


class Worker:
    def __init__(self, home):
        self.home, self.jobs = home, []
        self.queue = home / ".cache/explainer-queue"

    def start(self, command, what="render of demo", lane="cpu", options=()):
        errors = self.home / f"errors-{len(self.jobs)}"
        with errors.open("w") as shown:
            job = subprocess.Popen(
                [sys.executable, QUEUE, "--lane", lane, "--what", what, *options, "bash", "-c", command],
                cwd=self.home,
                env={**os.environ, "HOME": str(self.home), "PATH": f"{self.home / 'bin'}:{os.environ['PATH']}"},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=shown,
                text=True,
                start_new_session=True,
            )
        job.said = errors.read_text
        self.jobs.append(job)
        return job

    def tickets(self, lane="cpu"):
        return sorted(self.queue.glob(f"{lane}/*"))

    def written(self, name):
        path = self.home / name
        return path.read_text().split() if path.exists() else []

    def running(self, name="job", **options):
        job = self.start(f"sleep 60 & echo $! $$ > {name}; wait", **options)
        assert until(lambda: len(self.written(name)) == 2), job.said()
        return job

    def waiting(self, command, **options):
        job = self.start(command, **options)
        assert until(lambda: "waiting on the worker" in job.said()), job.said()
        return job


@pytest.fixture
def worker(tmp_path):
    worker = Worker(tmp_path)
    yield worker
    for job in worker.jobs:
        job.stdin.close()
    for job in worker.jobs:
        job.wait(timeout=30)
        job.stdout.close()


def ended(job):
    return job.wait(timeout=30)


def other_half(job):
    listed = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.splitlines()
    [child] = [int(pid) for pid, parent in map(str.split, listed) if int(parent) == job.pid]
    return child


def gone(pids):
    return until(lambda: not any(alive(pid) for pid in pids))


def test_a_job_gets_no_input_and_its_output_and_exit_code_are_passed_on(worker):
    job = worker.start("cat; echo made; echo problem >&2; exit 7")
    assert ended(job) == 7
    assert job.stdout.read() == "QUEUE started\nmade\n" and job.said() == "problem\n"
    assert worker.tickets() == []


def test_a_job_that_was_killed_has_the_exit_code_of_a_shell(worker):
    assert ended(worker.start("kill -9 $$")) == 137


def test_a_second_job_waits_and_says_for_what(worker):
    first = worker.running(what="render of attention")
    second = worker.waiting("echo done", what="render of demo")
    third = worker.waiting("true")
    assert second.said() == "waiting on the worker: 1 job ahead (render of attention, running for less than a minute)\n"
    assert third.said() == "waiting on the worker: 2 jobs ahead (render of attention, running for less than a minute)\n"
    first.stdin.close()
    assert ended(second) == 0 and second.stdout.read() == "QUEUE started after waiting\ndone\n"
    assert ended(third) == 0 and len(worker.tickets()) == 0


def test_the_time_a_job_has_run_is_shown(worker):
    worker.running()
    [ticket] = worker.tickets()
    ticket.write_text(json.dumps({**json.loads(ticket.read_text()), "started": time.time() - 200}))
    assert "running for 3 min" in worker.waiting("true").said()


def test_each_lane_has_its_own_turn(worker):
    worker.running(lane="cpu")
    assert ended(worker.start("true", lane="gpu")) == 0


def test_many_jobs_run_in_order_and_never_two_at_once(worker):
    first = worker.running()
    jobs = []
    for number in range(12):
        job = worker.start(f"echo start {number} >> log; sleep 0.1; echo end {number} >> log")
        assert until(lambda wanted=number + 2: len(worker.tickets()) == wanted)
        jobs.append(job)
    killed = random.Random(7).sample(range(12), 4)
    for number in killed:
        os.kill(jobs[number].pid, signal.SIGKILL) if number % 2 else os.kill(other_half(jobs[number]), signal.SIGKILL)
    first.stdin.close()
    for number, job in enumerate(jobs):
        assert (ended(job) == 0) == (number not in killed)
    lines = (worker.home / "log").read_text().splitlines()
    assert lines == [f"{event} {number}" for number in range(12) if number not in killed for event in ("start", "end")]


@pytest.mark.parametrize("who", ["the client", "the runner", "its other half", "the job"])
def test_a_job_that_is_killed_lets_the_next_one_start_and_leaves_nothing_running(worker, who):
    folder = worker.home / "folder"
    folder.mkdir()
    first = worker.running(options=["--folder", str(folder)])
    second = worker.waiting("echo next")
    pids = worker.written("job")
    if who == "the client":
        first.stdin.close()
    else:
        os.kill({"the runner": first.pid, "its other half": other_half(first), "the job": int(pids[1])}[who], signal.SIGKILL)
    assert ended(second) == 0, second.said()
    assert gone(pids) and ended(first) != 0
    assert folder.exists() == (who == "the job")
    assert worker.tickets() == []


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_signal_stops_the_job(worker, number):
    first = worker.running()
    os.kill(first.pid, number)
    assert ended(first) == 128 + number and gone(worker.written("job")) and worker.tickets() == []


def test_a_job_that_ignores_the_signal_is_killed(worker):
    first = worker.start("trap '' TERM; echo $$ > stubborn; while true; do sleep 0.1; done")
    assert until(lambda: worker.written("stubborn"))
    first.stdin.close()
    ended(first)
    assert gone(worker.written("stubborn"))


@pytest.mark.parametrize("place", ["running", "waiting"])
def test_a_client_that_goes_silent_loses_its_place(worker, place):
    if place == "running":
        silent = worker.running(options=["--silence", "2"])
    else:
        first = worker.running()
        silent = worker.waiting("touch never", options=["--silence", "2"])
    assert ended(silent) != 0 and "heard nothing from your computer" in silent.said()
    if place == "running":
        assert gone(worker.written("job")) and worker.tickets() == []
    else:
        assert len(worker.tickets()) == 1 and first.poll() is None and not (worker.home / "never").exists()


def test_a_client_that_keeps_sending_keeps_its_place(worker):
    job = worker.start("sleep 3", options=["--silence", "1.5"])
    while job.poll() is None:
        try:
            job.stdin.write("\n")
            job.stdin.flush()
        except BrokenPipeError:
            break
        time.sleep(0.3)
    assert ended(job) == 0


def test_what_a_job_leaves_behind_is_stopped(worker):
    assert ended(worker.start("sleep 60 & echo $! > left")) == 0
    assert gone(worker.written("left"))


def test_a_process_that_left_the_group_does_not_hold_the_lane(worker):
    code = "import subprocess; print(subprocess.Popen(['sleep', '60'], start_new_session=True, close_fds=False).pid)"
    assert ended(worker.start(f'{sys.executable} -c "{code}" > left')) == 0
    assert ended(worker.start("true")) == 0
    os.kill(int(worker.written("left")[0]), signal.SIGKILL)


def test_a_broken_counter_does_not_stop_the_queue(worker):
    assert ended(worker.start("true")) == 0
    (worker.queue / "counter").write_text("")
    first = worker.running()
    (worker.queue / "counter").write_text("")
    second = worker.waiting("true")
    first.stdin.close()
    assert ended(second) == 0


def test_a_container_is_stopped_with_its_job(worker):
    program(worker.home / "bin/docker", DOCKER)
    (worker.home / "container").touch()
    job = worker.running(options=["--container", "explainer_demo"])
    job.stdin.close()
    ended(job)
    assert not (worker.home / "container").exists() and "kill explainer_demo" in (worker.home / "docker.log").read_text()


def test_a_job_counts_as_running_while_its_container_runs(worker):
    program(worker.home / "bin/docker", DOCKER)
    (worker.home / "container").touch()
    job = worker.running(options=["--container", "explainer_demo"])
    halves = [other_half(job), job.pid]
    for pid in [*halves, *map(int, worker.written("job"))]:
        os.kill(pid, signal.SIGSTOP)
    for pid in [*halves, *map(int, worker.written("job"))]:
        os.kill(pid, signal.SIGKILL)
    assert gone(halves[:1])
    second = worker.waiting("true")
    time.sleep(1.5)
    assert second.poll() is None
    (worker.home / "container").unlink()
    assert ended(second) == 0


TRAINING = "sleep 60 > /dev/null 2>&1 & echo $! > training"


def start_training(worker, command=TRAINING, **options):
    training = worker.start(command, what="training of v2", lane="gpu", options=["--background", *options.pop("options", [])])
    assert ended(training) == 0, training.said()
    return training


def test_what_a_background_job_leaves_running_keeps_its_place_until_it_ends(worker):
    start_training(worker)
    [pid] = worker.written("training")
    narration = worker.waiting("echo spoken", what="narration of demo", lane="gpu")
    assert "1 job ahead (training of v2, running for less than a minute)" in narration.said()
    time.sleep(1.5)
    assert alive(pid) and narration.poll() is None
    os.kill(int(pid), signal.SIGKILL)
    assert ended(narration) == 0 and worker.tickets("gpu") == []


def test_a_background_job_that_fails_leaves_nothing_running_and_gives_up_its_place(worker):
    failed = worker.start("sleep 60 & echo $! > left; exit 3", lane="gpu", options=["--background"])
    assert ended(failed) == 3 and gone(worker.written("left"))
    assert ended(worker.start("true", lane="gpu")) == 0


@pytest.mark.parametrize("who", ["the client", "the runner", "its other half"])
def test_a_background_job_that_loses_its_runner_before_it_has_started_is_stopped(worker, who):
    job = worker.running(lane="gpu", options=["--background"])
    pids = worker.written("job")
    if who == "the client":
        job.stdin.close()
    else:
        os.kill(job.pid if who == "the runner" else other_half(job), signal.SIGKILL)
    assert ended(job) != 0 and gone(pids)
    assert ended(worker.start("true", lane="gpu")) == 0


def test_a_background_container_keeps_its_place_and_is_never_killed_by_the_queue(worker):
    program(worker.home / "bin/docker", DOCKER)
    container = worker.home / "container"
    options = {"options": ["--container", "explainer_train_mine_v2"]}
    start_training(worker, "touch container", **options)
    again = worker.waiting("true", what="training of v2", lane="gpu", options=["--background", *options["options"]])
    again.stdin.close()
    assert ended(again) != 0 and container.exists()
    narration = worker.waiting("true", lane="gpu")
    assert "1 job ahead (training of v2" in narration.said()
    container.unlink()
    assert ended(narration) == 0


def test_a_job_in_both_lanes_waits_for_each_and_holds_both(worker):
    render, narration = worker.running("render", lane="cpu"), worker.running("narration", lane="gpu")
    setup = worker.waiting("touch installed; while [ ! -e go ]; do sleep 0.1; done", what="setup of the worker", lane="cpu,gpu")
    assert len(worker.tickets("gpu")) == 1
    render.stdin.close()
    assert until(lambda: len(worker.tickets("gpu")) == 2)
    assert not (worker.home / "installed").exists()
    later_render = worker.waiting("true", lane="cpu")
    narration.stdin.close()
    assert until((worker.home / "installed").exists)
    later_narration = worker.waiting("true", lane="gpu")
    assert all("1 job ahead (setup of the worker" in job.said() for job in (later_render, later_narration))
    (worker.home / "go").touch()
    assert [ended(job) for job in (setup, later_render, later_narration)] == [0, 0, 0]
    assert worker.tickets("cpu") == worker.tickets("gpu") == []


def test_jobs_in_both_lanes_never_block_each_other(worker):
    jobs = [worker.start("sleep 0.2", lane=lane) for lane in ("cpu,gpu", "gpu", "cpu,gpu", "cpu", "cpu,gpu", "gpu")]
    assert [ended(job) for job in jobs] == [0] * len(jobs)


@pytest.mark.parametrize("who", ["the client", "the runner", "its other half"])
def test_a_killed_job_in_both_lanes_frees_both(worker, who):
    setup = worker.running(lane="cpu,gpu")
    pids = worker.written("job")
    if who == "the client":
        setup.stdin.close()
    else:
        os.kill(setup.pid if who == "the runner" else other_half(setup), signal.SIGKILL)
    assert ended(setup) != 0 and gone(pids)
    assert ended(worker.start("true", lane="cpu")) == ended(worker.start("true", lane="gpu")) == 0


def test_the_queue_runs_on_the_python_of_an_older_worker():
    source = QUEUE.read_text()
    ast.parse(source, feature_version=(3, 8))
    modules = set(re.findall(r"^(?:import|from) (\w+)", source, flags=re.M))
    assert modules <= sys.stdlib_module_names
