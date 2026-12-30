import argparse
import errno
import fcntl
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

QUEUE = Path.home() / ".cache" / "explainer-queue"
SILENCE = 120
LOOK_AGAIN = 1
SAY_AGAIN = 60
GRACE = 5
DOCKER_ANSWERS = 10
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Lost(Exception):
    def __init__(self, code=1):
        self.code = code


@contextmanager
def alone():
    with open(QUEUE / "mutex", "a") as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)
        yield


def read_json(path):
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def last_number():
    try:
        counted = int((QUEUE / "counter").read_text())
    except (OSError, ValueError):
        counted = 0
    return max([counted, *(int(path.name) for path in QUEUE.glob("*/*") if path.name.isdigit())])


def docker(*words):
    return subprocess.run(["docker", *words], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=DOCKER_ANSWERS)


def container_runs(name):
    try:
        return bool(name) and docker("inspect", "-f", "{{.State.Running}}", name).stdout.strip() == "true"
    except subprocess.TimeoutExpired:
        return True
    except OSError:
        return False


def is_live(path):
    with open(path) as ticket:
        try:
            fcntl.flock(ticket, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    about = read_json(path)
    return bool(about.get("started")) and container_runs(about.get("container"))


class Ticket:
    def __init__(self, lane, what, container):
        self.about = {"what": what, "container": container}
        self.paths, self.locks = [], []
        self.queue_in(lane)

    def queue_in(self, lane):
        (QUEUE / lane).mkdir(parents=True, exist_ok=True)
        with alone():
            number = last_number() + 1
            (QUEUE / "counter").write_text(str(number))
            self.path = QUEUE / lane / f"{number:08}"
            self.locks.append(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
            fcntl.flock(self.locks[-1], fcntl.LOCK_SH)
            self.path.write_text(json.dumps(self.about))
            self.paths.append(self.path)

    def add(self, **facts):
        self.about.update(facts)
        with alone():
            for path in self.paths:
                path.write_text(json.dumps(self.about))

    def ahead(self):
        found = []
        with alone():
            for path in sorted((path for path in self.path.parent.iterdir() if path.name.isdigit()), key=lambda path: int(path.name)):
                if path == self.path:
                    continue
                if not is_live(path):
                    path.unlink()
                elif int(path.name) < int(self.path.name):
                    found.append(read_json(path))
        return found

    def remove(self):
        with alone():
            for path in self.paths:
                if path.exists():
                    path.unlink()


def say(text):
    print(text, file=sys.stderr, flush=True)


def running_for(started):
    minutes = int(max(0, time.time() - started) / 60)
    if minutes < 1:
        return "less than a minute"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def waiting_line(ahead):
    first = ahead[0]
    time_run = f", running for {running_for(first['started'])}" if first.get("started") else ""
    jobs = f"{len(ahead)} job{'s' * (len(ahead) != 1)}"
    return f"waiting on the worker: {jobs} ahead ({first.get('what', 'another job')}{time_run})"


def wait_for_turn(ticket, client):
    reason, said = None, 0
    while True:
        ahead = ticket.ahead()
        if not ahead:
            return reason is not None
        now = len(ahead), ahead[0].get("what"), bool(ahead[0].get("started"))
        if now != reason or time.monotonic() - said >= SAY_AGAIN:
            say(waiting_line(ahead))
            reason, said = now, time.monotonic()
        if select.select([client], [], [], LOOK_AGAIN)[0]:
            raise Lost


def signalled(group, number):
    try:
        os.killpg(group, number)
    except OSError as error:
        if error.errno not in (errno.ESRCH, errno.EPERM):
            raise
        return False
    return True


def stop(group, container, job=None):
    if container:
        try:
            docker("kill", container)
        except (OSError, subprocess.TimeoutExpired):
            pass
    for number in (signal.SIGTERM, signal.SIGKILL):
        end = time.monotonic() + GRACE
        if not group or not signalled(group, number):
            break
        while signalled(group, 0) and time.monotonic() < end:
            if job:
                job.poll()
            time.sleep(0.05)
    if container_runs(container):
        docker("kill", container)


def clean_up(ticket, args, job=None):
    for number in SIGNALS:
        signal.signal(number, signal.SIG_IGN)
    code = job and job.returncode
    started = ticket.about.get("started")
    in_background = args.background and started
    try:
        if not (in_background and code == 0):
            stop(ticket.about.get("group"), ticket.about["container"] if started and not in_background else None, job)
        if args.folder and code is None:
            shutil.rmtree(args.folder, ignore_errors=True)
    finally:
        if not in_background:
            ticket.remove()


def run_in_turn(ticket, client, args):
    job = None
    try:
        waited = wait_for_turn(ticket, client)
        for lane in args.lane.split(",")[1:]:
            ticket.queue_in(lane)
            waited = wait_for_turn(ticket, client) or waited
        ticket.add(started=time.time())
        print("QUEUE started after waiting" if waited else "QUEUE started", flush=True)
        job = subprocess.Popen(args.command, stdin=subprocess.DEVNULL, start_new_session=True, pass_fds=ticket.locks)
        ticket.about["group"] = job.pid
        ticket.add()
        while job.poll() is None:
            if select.select([client], [], [], 0.1)[0]:
                raise Lost
        return job.returncode if job.returncode >= 0 else 128 - job.returncode
    except Lost as lost:
        return lost.code
    finally:
        clean_up(ticket, args, job)


def listen(ended, silence):
    heard = time.monotonic()
    while True:
        ready = select.select([0, ended], [], [], max(0, heard + silence - time.monotonic()))[0]
        if ended in ready:
            return
        if not ready:
            say(f"error: heard nothing from your computer for {silence:g} seconds, so its job on the worker was stopped")
            return
        if not os.read(0, 4096):
            return
        heard = time.monotonic()


def lose(number, _):
    raise Lost(128 + number)


def supervise(ticket, args):
    client, client_here = os.pipe()
    ended, still_running = os.pipe()
    other_half = os.fork()
    if not other_half:
        code = 1
        try:
            os.setsid()
            os.close(client_here)
            os.close(ended)
            os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
            code = run_in_turn(ticket, client, args)
        except Exception as error:
            say(f"error: the queue on the worker failed: {error}")
        finally:
            os._exit(code)
    os.close(client)
    os.close(still_running)
    code = 0
    try:
        listen(ended, args.silence)
    except Lost as lost:
        code = lost.code
    for number in SIGNALS:
        signal.signal(number, signal.SIG_IGN)
    os.close(client_here)
    status = os.waitpid(other_half, 0)[1]
    if os.WIFSIGNALED(status):
        ticket.about.update(read_json(ticket.path))
        clean_up(ticket, args)
        return code or 128 + os.WTERMSIG(status)
    return code or os.WEXITSTATUS(status)


def main():
    parser = argparse.ArgumentParser(description="Run a command on the GPU worker when the jobs before it are done.")
    parser.add_argument("--lane", choices=("cpu", "gpu", "cpu,gpu"), required=True)
    parser.add_argument("--what", required=True)
    parser.add_argument("--folder", help="deleted when the job is stopped before its end")
    parser.add_argument("--container", help="the Docker container that the command runs")
    parser.add_argument("--background", action="store_true", help="what the command leaves running keeps the place in the queue")
    parser.add_argument("--silence", type=float, default=SILENCE)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    args.folder = args.folder and os.path.abspath(args.folder)
    for number in SIGNALS:
        signal.signal(number, lose)
    try:
        ticket = Ticket(args.lane.split(",")[0], args.what, args.container)
        return supervise(ticket, args)
    except Lost as lost:
        return lost.code


if __name__ == "__main__":
    sys.exit(main())
