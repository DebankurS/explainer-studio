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

NVIDIA = """
import os, sys, time
from pathlib import Path
home = Path(os.environ["HOME"])
if (home / "hangs").exists():
    (home / "asked").write_text(f"{os.getpid()} nvidia-smi")
    time.sleep(60)
if not (home / "gpu").exists():
    sys.exit("no devices were found")
print((home / "gpu").read_text())
"""


class Worker:
    def __init__(self, home):
        self.home, self.jobs, self.places = home, [], 1
        self.queue = home / ".cache/explainer-queue"
        (home / "proc").mkdir()
        program(home / "bin/nvidia-smi", NVIDIA)

    def is_busy(self, gpu=None, load=None, memory=None):
        facts = {
            "gpu": gpu and "\n".join(f"{free}, {total}" for free, total in gpu),
            "proc/loadavg": load is not None and f"{load} 0.50 0.40 2/900 12345\n",
            "proc/meminfo": memory
            and "MemTotal: {1} kB\nMemFree: 1 kB\nMemAvailable: {0} kB\n".format(*(int(size * 1024**2) for size in memory)),
        }
        for name, text in facts.items():
            if text:
                (self.home / "new").write_text(text)
                (self.home / "new").replace(self.home / name)

    def start(self, command, what="render of demo", lane="cpu", options=()):
        errors = self.home / f"errors-{len(self.jobs)}"
        with errors.open("w") as shown:
            job = subprocess.Popen(
                [sys.executable, QUEUE, "--lane", lane, "--what", what, *options, "bash", "-c", command],
                cwd=self.home,
                env={
                    **os.environ,
                    "HOME": str(self.home),
                    "PATH": f"{self.home / 'bin'}:{os.environ['PATH']}",
                    "WORKER_QUEUE_PROC": str(self.home / "proc"),
                    "WORKER_QUEUE_PLACES": str(self.places),
                },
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
    assert until(lambda: '"group"' in ticket.read_text())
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


NO_CHECK = ["--uses", "nothing"]


def test_a_job_in_both_lanes_waits_for_each_and_holds_both(worker):
    render, narration = worker.running("render", lane="cpu"), worker.running("narration", lane="gpu")
    setup = worker.waiting(
        "touch installed; while [ ! -e go ]; do sleep 0.1; done", what="setup of the worker", lane="cpu,gpu", options=NO_CHECK
    )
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


@pytest.mark.parametrize("ends", [0, 1, 2])
def test_three_drawing_jobs_run_at_once_and_the_fourth_starts_when_any_of_them_ends(worker, ends):
    worker.places = 3
    running = [worker.running(f"job-{number}") for number in range(3)]
    fourth = worker.waiting("touch fourth; sleep 60")
    assert "3 jobs ahead" in fourth.said() and not (worker.home / "fourth").exists()
    fifth = worker.waiting("touch fifth")
    running[ends].stdin.close()
    assert until((worker.home / "fourth").exists)
    time.sleep(1.5)
    assert not (worker.home / "fifth").exists()
    fourth.stdin.close()
    assert ended(fifth) == 0


def test_never_more_than_three_drawing_jobs_at_once(worker):
    worker.places = 3
    count = "echo + >> log; sleep 0.3; echo - >> log"
    jobs = [worker.start(count) for _ in range(12)]
    assert [ended(job) for job in jobs] == [0] * 12
    now = most = 0
    for line in worker.written("log"):
        now += 1 if line == "+" else -1
        most = max(most, now)
    assert most == 3 and now == 0 and worker.tickets() == []


def test_setup_runs_alone_although_there_are_free_places(worker):
    worker.places = 3
    render = worker.running("render")
    setup = worker.waiting("touch installed; while [ ! -e go ]; do sleep 0.1; done", what="setup", lane="cpu,gpu", options=NO_CHECK)
    later = worker.waiting("touch later")
    assert not (worker.home / "installed").exists()
    render.stdin.close()
    assert until((worker.home / "installed").exists)
    time.sleep(1.5)
    assert not (worker.home / "later").exists()
    (worker.home / "go").touch()
    assert [ended(setup), ended(later)] == [0, 0]


def test_nothing_starts_next_to_a_job_of_an_older_version_that_may_be_a_setup(worker):
    worker.places = 3
    older = worker.running("older")
    [ticket] = worker.tickets()
    about = json.loads(ticket.read_text())
    del about["alone"]
    ticket.write_text(json.dumps(about))
    later = worker.waiting("true")
    older.stdin.close()
    assert ended(later) == 0


@pytest.mark.parametrize(
    ("cores", "memory", "expected"),
    [(None, 64, 1), (2, 64, 1), (8, 64, 2), (64, 64, 3), (64, 16, 1), (64, 24, 2), (64, 4, 1), (64, None, 1)],
)
def test_the_places_depend_on_the_cores_and_the_memory_of_the_worker(worker, cores, memory, expected):
    if memory:
        worker.is_busy(memory=(1, memory))
    count = "import os, sys; sys.path.insert(0, sys.argv[1]); import worker_queue as q; os.cpu_count = lambda: %r; print(q.places('cpu'), q.places('gpu'))"
    env = {key: value for key, value in os.environ.items() if key != "WORKER_QUEUE_PLACES"}
    done = subprocess.run(
        [sys.executable, "-c", count % cores, QUEUE.parent],
        env={**env, "WORKER_QUEUE_PROC": str(worker.home / "proc")},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.split() == [str(expected), "1"]


def test_a_gpu_job_never_shares_its_lane(worker):
    worker.places = 3
    worker.running(lane="gpu")
    worker.waiting("true", lane="gpu")


def test_jobs_in_both_lanes_never_block_each_other(worker):
    jobs = [worker.start("sleep 0.2", lane=lane, options=NO_CHECK) for lane in ("cpu,gpu", "gpu", "cpu,gpu", "cpu", "cpu,gpu", "gpu")]
    assert [ended(job) for job in jobs] == [0] * len(jobs)


@pytest.mark.parametrize("who", ["the client", "the runner", "its other half"])
def test_a_killed_job_in_both_lanes_frees_both(worker, who):
    setup = worker.running(lane="cpu,gpu", options=NO_CHECK)
    pids = worker.written("job")
    if who == "the client":
        setup.stdin.close()
    else:
        os.kill(setup.pid if who == "the runner" else other_half(setup), signal.SIGKILL)
    assert ended(setup) != 0 and gone(pids)
    assert ended(worker.start("true", lane="cpu")) == ended(worker.start("true", lane="gpu")) == 0


GB = 1024
FULL_GPU, FREE_GPU = [(1 * GB, 16 * GB)], [(15 * GB, 16 * GB)]
GPU = "waiting on the worker: busy with other programs (not enough free GPU memory)\n"
PROCESSOR = "waiting on the worker: busy with other programs (its processor is busy)\n"
MEMORY = "waiting on the worker: busy with other programs (not enough free memory)\n"
BOTH = "waiting on the worker: busy with other programs (its processor is busy, not enough free memory)\n"


@pytest.mark.parametrize(
    ("lane", "busy", "free", "shown"),
    [
        ("gpu", {"gpu": FULL_GPU}, {"gpu": FREE_GPU}, GPU),
        ("cpu", {"load": 9999}, {"load": 0}, PROCESSOR),
        ("cpu", {"load": os.cpu_count()}, {"load": os.cpu_count() - 0.01}, PROCESSOR),
        ("cpu", {"memory": (1, 32)}, {"memory": (20, 32)}, MEMORY),
        ("cpu", {"load": 9999, "memory": (1, 32)}, {"load": 0, "memory": (20, 32)}, BOTH),
    ],
)
def test_a_busy_worker_delays_a_job_until_it_is_free_again(worker, lane, busy, free, shown):
    worker.is_busy(**busy)
    job = worker.start("echo done", lane=lane)
    assert until(lambda: job.said() == shown), job.said()
    time.sleep(4)
    assert job.poll() is None and job.said() == shown and len(worker.tickets(lane)) == 1
    worker.is_busy(**free)
    assert ended(job) == 0 and job.stdout.read() == "QUEUE started after waiting\ndone\n"


def test_a_job_that_needs_nothing_starts_on_a_busy_worker(worker):
    worker.is_busy(gpu=FULL_GPU, load=9999, memory=(1, 32))
    job = worker.start("echo done", lane="cpu,gpu", options=NO_CHECK)
    assert ended(job) == 0 and job.stdout.read() == "QUEUE started\ndone\n" and job.said() == ""


def test_a_gpu_job_stops_at_its_time_limit_and_says_why(worker):
    worker.is_busy(gpu=FULL_GPU)
    folder = worker.home / "folder"
    folder.mkdir()
    job = worker.start("touch never", lane="gpu", options=["--patience", "3", "--folder", str(folder)])
    assert ended(job) == 1 and not (worker.home / "never").exists() and not folder.exists()
    assert job.said().startswith(GPU + "error: the job was stopped, because the worker was busy with other programs for")
    assert "(not enough free GPU memory)" in job.said().splitlines()[-1]
    assert worker.tickets("gpu") == []


def test_a_cpu_job_starts_at_its_time_limit_on_a_busy_worker(worker):
    worker.is_busy(load=9999)
    job = worker.start("echo done", options=["--patience", "3"])
    assert ended(job) == 0 and job.stdout.read() == "QUEUE started after waiting\ndone\n"
    assert job.said().startswith(PROCESSOR) and job.said().endswith("(its processor is busy), so the job starts anyway\n")


def test_the_time_limits_are_10_minutes_in_the_cpu_lane_and_30_in_the_gpu_lane():
    assert re.search(r"^PATIENCE = (.*)$", QUEUE.read_text(), flags=re.M)[1] == '{"cpu": 10 * 60, "gpu": 30 * 60}'


def test_a_job_of_the_other_lane_does_not_hold_a_job_for_longer_than_its_time_limit(worker):
    worker.running(lane="gpu", what="training of v2")
    worker.is_busy(load=9999)
    assert ended(worker.start("true", options=["--patience", "3"])) == 0


def test_a_job_that_waits_for_other_programs_keeps_its_place(worker):
    worker.is_busy(load=9999)
    first = worker.start("echo first >> log")
    assert until(lambda: first.said() == PROCESSOR)
    second = worker.waiting("echo second >> log")
    assert second.said() == "waiting on the worker: 1 job ahead (render of demo)\n"
    worker.is_busy(load=0)
    assert ended(first) == ended(second) == 0 and worker.written("log") == ["first", "second"]


@pytest.mark.parametrize("hangs", [False, True], ids=["busy", "nvidia-smi hangs"])
def test_a_lost_client_ends_a_job_that_waits_for_other_programs(worker, hangs):
    worker.is_busy(gpu=FULL_GPU)
    if hangs:
        (worker.home / "hangs").touch()
    job = worker.start("touch never", lane="gpu")
    assert until(lambda: worker.written("asked") if hangs else job.said() == GPU)
    lost = time.monotonic()
    job.stdin.close()
    assert ended(job) != 0 and time.monotonic() - lost < 5
    assert worker.tickets("gpu") == [] and not (worker.home / "never").exists()
    assert not hangs or gone(worker.written("asked")[:1])


def test_a_job_starts_when_nvidia_smi_does_not_answer(worker):
    (worker.home / "hangs").touch()
    job = worker.start("echo done", lane="gpu")
    assert ended(job) == 0 and job.said() == "" and gone(worker.written("asked")[:1])


@pytest.mark.parametrize(
    ("lane", "name", "text"),
    [
        ("gpu", "gpu", "[N/A], [N/A]"),
        ("gpu", "gpu", "Failed to initialize NVML: Driver/library version mismatch"),
        ("gpu", "gpu", ""),
        ("cpu", "proc/loadavg", ""),
        ("cpu", "proc/loadavg", "unknown"),
        ("cpu", "proc/meminfo", "MemTotal: 32000000 kB\n"),
    ],
)
def test_a_value_that_cannot_be_read_never_delays_a_job(worker, lane, name, text):
    (worker.home / name).write_text(text)
    job = worker.start("true", lane=lane)
    assert ended(job) == 0 and job.said() == ""


@pytest.mark.parametrize(
    ("uses", "gpu", "starts"),
    [
        ("chatterbox", [(6 * GB, 16 * GB)], True),
        ("chatterbox", [(5.9 * GB, 16 * GB)], False),
        ("whisper", [(3 * GB, 16 * GB)], True),
        ("whisper", [(2.9 * GB, 16 * GB)], False),
        ("f5", [(4 * GB, 16 * GB)], True),
        ("f5", [(3.9 * GB, 16 * GB)], False),
        ("training", [(15.5 * GB, 15.9 * GB)], True),
        ("training", [(12 * GB, 15.9 * GB)], False),
        ("training", [(13 * GB, 24 * GB)], True),
        ("training", [(12.9 * GB, 24 * GB)], False),
        ("training", [(7 * GB, 8 * GB)], True),
        ("training", [(6 * GB, 8 * GB)], False),
        ("chatterbox", [(1 * GB, 16 * GB), (9 * GB, 16 * GB)], True),
        ("chatterbox", [(1 * GB, 16 * GB), (2 * GB, 16 * GB)], False),
    ],
)
def test_a_job_starts_when_a_card_has_the_memory_it_uses(worker, uses, gpu, starts):
    worker.is_busy(gpu=gpu)
    job = worker.start("true", lane="gpu", options=["--uses", uses, "--patience", "0"])
    assert (ended(job) == 0) == starts, job.said()


@pytest.mark.parametrize(("memory", "waits"), [((8, 32), False), ((7.9, 32), True), ((4, 8), False), ((3.9, 8), True)])
def test_a_job_waits_for_8_gb_of_memory_or_half_of_a_small_computer(worker, memory, waits):
    worker.is_busy(memory=memory)
    job = worker.start("true", options=["--patience", "0"])
    assert ended(job) == 0 and ("not enough free memory" in job.said()) == waits, job.said()


def test_the_queue_runs_on_the_python_of_an_older_worker():
    source = QUEUE.read_text()
    ast.parse(source, feature_version=(3, 8))
    modules = set(re.findall(r"^(?:import|from) (\w+)", source, flags=re.M))
    assert modules <= sys.stdlib_module_names
