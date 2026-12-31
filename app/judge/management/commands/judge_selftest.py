"""
python manage.py judge_selftest

Runs a known-correct a+b solution in the real sandbox and prints everything
the judge sees, so the timer and the verdict can be checked without the
browser. Run it in the WORKER container (the only one with the Docker socket):

    docker compose exec worker python manage.py judge_selftest
    docker compose exec worker python manage.py judge_selftest --language cpp --repeat 3

Unless --no-probes is given, two Python probes run after a+b:
- "stdin": prints repr() of ALL of stdin. It must print exactly '2 3\n': this
  proves the timer consumed only the nonce line and that the program gets
  end-of-file (sys.stdin.read() returns only at end-of-file; without it the
  probe would hang until the backstop with ~0 ms CPU).
- "empty": an empty program; its CPU time is the bare start-up cost of the
  interpreter on this machine right now (normally ~10-50 ms).
"""
import os
import time
from pathlib import Path

import docker
from django.core.management.base import BaseCommand, CommandError

from judge.judging import explain_verdict
from judge.runner import DOCKER_SLACK_SECONDS, LANGUAGES, RunnerError, Sandbox, wall_backstop_ms

A_PLUS_B = {
    "python": "a, b = map(int, input().split())\nprint(a + b)\n",
    "c": (
        "#include <stdio.h>\n"
        "int main(void) { long long a, b; if (scanf(\"%lld %lld\", &a, &b) != 2) return 1;"
        " printf(\"%lld\\n\", a + b); return 0; }\n"
    ),
    "cpp": (
        "#include <iostream>\n"
        "int main() { long long a, b; if (!(std::cin >> a >> b)) return 1;"
        " std::cout << a + b << '\\n'; return 0; }\n"
    ),
}

STDIN_PROBE = "import sys\nprint(repr(sys.stdin.read()))\n"
EMPTY_PROBE = "\n"


def _unknown(value):
    return "?" if value is None else value


class Command(BaseCommand):
    help = "Run a+b in the sandbox and print raw stdout, the stderr tail, the timer report and the verdict."

    def add_arguments(self, parser):
        parser.add_argument("--language", choices=sorted(LANGUAGES), default="python")
        parser.add_argument("--code-file", help="Run this source file instead of the built-in a+b.")
        parser.add_argument("--input", default="2 3", help='Test input (default "2 3"); a newline is added.')
        parser.add_argument("--expected", default="5", help='Expected output (default "5").')
        parser.add_argument("--time-limit", type=int, default=2000, help="Time limit in ms (default 2000).")
        parser.add_argument("--memory", type=int, default=256, help="Memory limit in MB (default 256).")
        parser.add_argument("--repeat", type=int, default=1, help="Run the test this many times.")
        parser.add_argument("--no-probes", action="store_true", help="Skip the stdin and empty-program probes.")

    def handle(self, *args, **options):
        language = options["language"]
        code = Path(options["code_file"]).read_text(encoding="utf-8") if options["code_file"] else A_PLUS_B[language]
        limit = options["time_limit"]
        input_text = options["input"] + "\n"
        self._machine_load()
        self._ping_docker()
        self.stdout.write(
            f"Language {language}, time limit {limit} ms, memory {options['memory']} MB, "
            f"in-sandbox wall backstop {wall_backstop_ms(limit)} ms, "
            f"worker deadline {wall_backstop_ms(limit) / 1000 + DOCKER_SLACK_SECONDS:.0f} s"
        )

        try:
            self._sandbox_runs(language, code, limit, options["memory"], input_text, options["expected"],
                               options["repeat"], "a+b")
            if not options["no_probes"]:
                self._sandbox_runs("python", STDIN_PROBE, limit, options["memory"], input_text,
                                   repr(input_text), 1, "stdin probe (must print exactly " + repr(input_text) + ")")
                self._sandbox_runs("python", EMPTY_PROBE, limit, options["memory"], input_text,
                                   "", 1, "empty program (bare interpreter start-up)")
        except RunnerError as error:
            raise CommandError(f"Internal Error (RunnerError): {error}") from error
        self._machine_load()

    def _sandbox_runs(self, language, code, limit, memory, input_text, expected, repeat, title):
        with Sandbox(language, code, limit, memory) as sandbox:
            compiled = sandbox.compile()
            if compiled.output:
                self.stdout.write(compiled.output)
            if not compiled.ok:
                raise CommandError(f"{title}: compilation failed (CE).")
            for number in range(1, repeat + 1):
                self._run_once(sandbox, f"{title}, run {number}", input_text, expected, limit, memory)

    def _machine_load(self):
        """The Docker VM's load (the worker shares its kernel): a busy machine explains slow runs."""
        try:
            load = Path("/proc/loadavg").read_text().split()[:3]
            meminfo = dict(
                line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line
            )
            self.stdout.write(
                f"Machine: load average {' '.join(load)} on {os.cpu_count()} CPU(s); "
                f"memory available {meminfo.get('MemAvailable', '?').strip()} "
                f"of {meminfo.get('MemTotal', '?').strip()}; "
                f"swap free {meminfo.get('SwapFree', '?').strip()}"
            )
        except OSError:
            pass

    def _ping_docker(self):
        started = time.monotonic()
        try:
            client = docker.from_env(timeout=30)
            try:
                client.ping()
            finally:
                client.close()
        except Exception as error:
            raise CommandError(f"Docker is not reachable (run this in the worker container): {error}") from error
        self.stdout.write(f"Docker ping: {int((time.monotonic() - started) * 1000)} ms (normally a few ms)")

    def _run_once(self, sandbox, title, input_text, expected, limit, memory_mb=None):
        started = time.monotonic()
        outcome = sandbox.run(input_text)
        total_ms = int((time.monotonic() - started) * 1000)

        verdict, rule = explain_verdict(outcome, limit, memory_mb)
        if verdict is None:
            actual = outcome.stdout.decode("utf-8", errors="replace")
            matches = actual.split() == expected.split() if expected else actual.strip() == ""
            verdict = "AC" if matches else "WA"
            rule += " -> matches" if matches else " -> differs"

        self.stdout.write(f"\n=== {title} ===")
        self.stdout.write(f"raw stdout      : {outcome.stdout[:500]!r}")
        self.stdout.write(f"raw stderr tail : {outcome.stderr_tail!r}")
        self.stdout.write(f"stderr (shown)  : {outcome.stderr[:500]!r}")
        self.stdout.write(f"timer report    : {outcome.report_note}")
        if outcome.cpu_measured:
            self.stdout.write(
                f"  parsed        : CPU {outcome.cpu_ms} ms (user {_unknown(outcome.user_ms)}, "
                f"system {_unknown(outcome.sys_ms)}), wall in sandbox {outcome.timer_wall_ms} ms, "
                f"exit code {outcome.exit_code}, wall backstop hit {outcome.wall_backstop}"
            )
            self.stdout.write(
                f"  diagnostics   : major page faults {_unknown(outcome.major_faults)} (many = memory pressure), "
                f"involuntary context switches {_unknown(outcome.involuntary_switches)} (many = starved of CPU)"
            )
            self.stdout.write(
                f"  peak memory   : {outcome.memory_kb} KB (0 = not reported: rebuild the runner images)"
            )
        self.stdout.write(f"shown time      : {outcome.time_ms} ms (cpu measured: {outcome.cpu_measured})")
        self.stdout.write(
            f"exit code {outcome.exit_code}, oom {outcome.oom_killed}, output limit {outcome.output_exceeded}, "
            f"worker deadline hit {outcome.timed_out}"
        )
        self.stdout.write(
            f"Docker create+start {outcome.docker_start_ms} ms, wall seen by worker {outcome.wall_ms} ms, "
            f"whole run incl. cleanup {total_ms} ms"
        )
        style = self.style.SUCCESS if verdict == "AC" else self.style.ERROR
        self.stdout.write(style(f"VERDICT: {verdict}  ({rule})"))
