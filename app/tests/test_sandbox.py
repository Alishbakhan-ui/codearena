"""
Sandbox tests: every verdict in more than one language, and malicious programs.

These tests start REAL sandbox containers, so they need the Docker socket and the
runner images. They run in the worker container:

    docker compose --profile runners build runner-python runner-gcc     # once
    docker compose exec worker python -m pytest tests/test_sandbox.py -v -p no:cacheprovider

Where Docker or the images are missing (for example in the web container) the whole
file is SKIPPED, so the normal test run is not affected.

The malicious programs do harmless things in a throw-away container (no network,
no root, read-only, limited). The tests check that each one is stopped or refused
and that the worker survives.
"""
import time
from types import SimpleNamespace

import pytest

try:
    import docker
except ImportError:  # pragma: no cover
    docker = None

from judge.compare import IGNORE_TRAILING_WHITESPACE
from judge.constants import Verdict
from judge.judging import evaluate_code
from judge.runner import COMPILE_OUTPUT_BYTES, GCC_IMAGE, LABELS, PYTHON_IMAGE, RUNNER_UID


def _why_not_available():
    if docker is None:
        return "the docker package is not installed"
    try:
        client = docker.from_env(timeout=3)
        try:
            client.ping()
            for image in (PYTHON_IMAGE, GCC_IMAGE):
                client.images.get(image)
        finally:
            client.close()
    except Exception as error:
        return f"Docker or the runner images are not available here: {type(error).__name__}"
    return None


_UNAVAILABLE = _why_not_available()
pytestmark = pytest.mark.skipif(_UNAVAILABLE is not None, reason=_UNAVAILABLE or "")


# --- Helpers -------------------------------------------------------------------------

def judge(language, code, input_data="", expected="", time_limit_ms=2000, memory_limit_mb=128):
    problem = SimpleNamespace(
        pk=0, time_limit_ms=time_limit_ms, memory_limit_mb=memory_limit_mb,
        comparison_mode=IGNORE_TRAILING_WHITESPACE, float_tolerance=1e-6,
    )
    case = SimpleNamespace(pk=1, order=1, input_data=input_data, expected_output=expected)
    return evaluate_code(language, code, problem, [case])


def verdict(evaluation):
    assert evaluation.compiled, evaluation.compile_output
    return evaluation.results[0].verdict


def output(evaluation):
    assert evaluation.compiled, evaluation.compile_output
    return evaluation.results[0].output


# --- Programs -------------------------------------------------------------------------

SUM = {
    "python": "a, b = map(int, input().split())\nprint(a + b)\n",
    "c": '#include <stdio.h>\nint main(void) {\n    long long a, b;\n    scanf("%lld %lld", &a, &b);\n'
         '    printf("%lld\\n", a + b);\n    return 0;\n}\n',
    "cpp": "#include <iostream>\nint main() {\n    long long a, b;\n    std::cin >> a >> b;\n"
           '    std::cout << a + b << "\\n";\n}\n',
}
EXIT_WITH_ERROR = {  # A normal exit with a non-zero status, or a crash.
    "python": "import sys\nsys.exit(3)\n",
    "c": "#include <stdlib.h>\nint main(void) {\n    abort();\n}\n",
    "cpp": "int main() {\n    throw 1;\n}\n",
}
FOREVER = {
    "python": "while True:\n    pass\n",
    "c": "int main(void) {\n    volatile int x = 0;\n    for (;;) { x++; }\n}\n",
    "cpp": "int main() {\n    volatile int x = 0;\n    for (;;) { x++; }\n}\n",
}
EAT_MEMORY = {
    "python": "data = []\nwhile True:\n    data.append(b'x' * (10 * 1024 * 1024))\n",
    "c": "#include <stdlib.h>\nint main(void) {\n    for (;;) {\n        volatile char *p = malloc(10 * 1024 * 1024);\n"
         "        if (!p) return 0;\n        for (long i = 0; i < 10 * 1024 * 1024; i += 4096) p[i] = 1;\n    }\n}\n",
    "cpp": "#include <cstdlib>\nint main() {\n    for (;;) {\n        volatile char *p = (volatile char *)malloc(10 * 1024 * 1024);\n"
           "        if (!p) return 0;\n        for (long i = 0; i < 10 * 1024 * 1024; i += 4096) p[i] = 1;\n    }\n}\n",
}
PRINT_FOREVER = {
    "python": "while True:\n    print('x' * 1000)\n",
    "c": '#include <stdio.h>\nint main(void) {\n    for (;;) puts("xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx");\n}\n',
    "cpp": '#include <cstdio>\nint main() {\n    for (;;) puts("xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx");\n}\n',
}
DOES_NOT_COMPILE = {
    "c": "int main( {\n    return 0;\n}\n",
    "cpp": "int main( {\n    return 0;\n}\n",
}

LANGUAGES = ["python", "c", "cpp"]


# --- Every verdict, in three languages -------------------------------------------------

class TestVerdicts:
    @pytest.mark.parametrize("language", LANGUAGES)
    def test_accepted(self, language):
        assert verdict(judge(language, SUM[language], "2 3\n", "5\n")) == Verdict.ACCEPTED

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_wrong_answer(self, language):
        assert verdict(judge(language, SUM[language], "2 3\n", "6\n")) == Verdict.WRONG_ANSWER

    @pytest.mark.parametrize("language", ["c", "cpp"])
    def test_compilation_error(self, language):
        evaluation = judge(language, DOES_NOT_COMPILE[language])
        assert evaluation.compiled is False
        assert evaluation.compile_output.strip() != ""
        assert evaluation.results == []

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_runtime_error(self, language):
        assert verdict(judge(language, EXIT_WITH_ERROR[language])) == Verdict.RUNTIME_ERROR

    def test_python_syntax_error_is_a_runtime_error(self):
        assert verdict(judge("python", "def broken(:\n    pass\n")) == Verdict.RUNTIME_ERROR

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_time_limit_exceeded(self, language):
        assert verdict(judge(language, FOREVER[language], time_limit_ms=1000)) == Verdict.TIME_LIMIT_EXCEEDED

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_memory_limit_exceeded(self, language):
        evaluation = judge(language, EAT_MEMORY[language], time_limit_ms=5000, memory_limit_mb=64)
        assert verdict(evaluation) == Verdict.MEMORY_LIMIT_EXCEEDED

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_output_limit_exceeded(self, language):
        evaluation = judge(language, PRINT_FOREVER[language], time_limit_ms=5000)
        assert verdict(evaluation) == Verdict.OUTPUT_LIMIT_EXCEEDED

    def test_each_run_has_its_own_fresh_container(self):
        """A program cannot leave anything for the next test case."""
        code = (
            "import os\n"
            "path = '/tmp/state.txt'\n"
            "print('second' if os.path.exists(path) else 'first')\n"
            "open(path, 'w').write('x')\n"
        )
        problem = SimpleNamespace(pk=0, time_limit_ms=2000, memory_limit_mb=128,
                                  comparison_mode=IGNORE_TRAILING_WHITESPACE, float_tolerance=1e-6)
        cases = [SimpleNamespace(pk=n, order=n, input_data="", expected_output="first\n") for n in (1, 2)]
        evaluation = evaluate_code("python", code, problem, cases)
        assert [result.verdict for result in evaluation.results] == [Verdict.ACCEPTED, Verdict.ACCEPTED]


# --- Malicious programs -----------------------------------------------------------------

class TestMaliciousCode:
    @pytest.mark.parametrize("language", ["python", "c"])
    def test_infinite_loop_is_stopped(self, language):
        started = time.monotonic()
        assert verdict(judge(language, FOREVER[language], time_limit_ms=1000)) == Verdict.TIME_LIMIT_EXCEEDED
        assert time.monotonic() - started < 60

    def test_fork_bomb_in_python_is_contained(self):
        code = "import os\nwhile True:\n    try:\n        os.fork()\n    except OSError:\n        pass\n"
        started = time.monotonic()
        result = verdict(judge("python", code, time_limit_ms=1000))
        assert result in (Verdict.TIME_LIMIT_EXCEEDED, Verdict.RUNTIME_ERROR, Verdict.MEMORY_LIMIT_EXCEEDED)
        assert time.monotonic() - started < 90

    def test_fork_bomb_in_c_is_contained(self):
        code = "#include <unistd.h>\nint main(void) {\n    for (;;) fork();\n}\n"
        started = time.monotonic()
        result = verdict(judge("c", code, time_limit_ms=1000))
        assert result in (Verdict.TIME_LIMIT_EXCEEDED, Verdict.RUNTIME_ERROR, Verdict.MEMORY_LIMIT_EXCEEDED)
        assert time.monotonic() - started < 90

    def test_memory_bomb_is_stopped_at_the_limit(self):
        evaluation = judge("python", EAT_MEMORY["python"], time_limit_ms=5000, memory_limit_mb=64)
        assert verdict(evaluation) == Verdict.MEMORY_LIMIT_EXCEEDED

    def test_huge_output_is_stopped_and_stored_small(self):
        evaluation = judge("python", PRINT_FOREVER["python"], time_limit_ms=5000)
        assert verdict(evaluation) == Verdict.OUTPUT_LIMIT_EXCEEDED
        assert len(evaluation.results[0].output) < 12 * 1024  # Stored output is cut to 10 KB.

    def test_binary_output_is_made_safe_to_store(self):
        code = "import sys\nsys.stdout.buffer.write(b'\\x00\\xff' * 20)\n"
        evaluation = judge("python", code, expected="never matches")
        assert "\x00" not in output(evaluation)  # PostgreSQL text cannot hold NUL.

    def test_huge_compiler_output_is_cut(self):
        code = "".join('#error "x"\n' for _ in range(3000)) + "int main(void) { return 0; }\n"
        evaluation = judge("c", code)
        assert evaluation.compiled is False
        assert len(evaluation.compile_output) <= COMPILE_OUTPUT_BYTES

    def test_no_network_in_python(self):
        code = (
            "import socket\n"
            "try:\n"
            "    socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
            "    print('CONNECTED')\n"
            "except Exception:\n"
            "    print('BLOCKED')\n"
            "try:\n"
            "    socket.gethostbyname('example.com')\n"
            "    print('DNS WORKS')\n"
            "except Exception:\n"
            "    print('NO DNS')\n"
        )
        evaluation = judge("python", code, time_limit_ms=10000)
        assert output(evaluation).split() == ["BLOCKED", "NO", "DNS"]

    def test_no_network_in_c(self):
        code = (
            "#define _DEFAULT_SOURCE\n#include <stdio.h>\n#include <sys/socket.h>\n#include <netinet/in.h>\n"
            "#include <arpa/inet.h>\n"
            "int main(void) {\n    int s = socket(AF_INET, SOCK_STREAM, 0);\n    struct sockaddr_in a = {0};\n"
            "    a.sin_family = AF_INET;\n    a.sin_port = htons(53);\n    inet_pton(AF_INET, \"1.1.1.1\", &a.sin_addr);\n"
            '    puts(connect(s, (struct sockaddr *)&a, sizeof a) == 0 ? "CONNECTED" : "BLOCKED");\n    return 0;\n}\n'
        )
        assert output(judge("c", code, time_limit_ms=10000)).strip() == "BLOCKED"

    def test_program_does_not_run_as_root(self):
        evaluation = judge("python", "import os\nprint(os.getuid(), os.geteuid())\n")
        assert output(evaluation).split() == [str(RUNNER_UID), str(RUNNER_UID)]

    def test_server_secrets_are_not_in_the_environment(self):
        code = "import os\nprint(' '.join(sorted(os.environ)))\n"
        names = output(judge("python", code)).split()
        for secret in ["DATABASE_URL", "DJANGO_SECRET_KEY", "POSTGRES_PASSWORD", "ADMIN_PASSWORD",
                       "SEED_USER_PASSWORD", "AI_API_KEY", "REDIS_URL", "DOCKER_HOST"]:
            assert secret not in names

    def test_host_files_and_the_docker_socket_are_not_reachable(self):
        code = (
            "import os\n"
            "for path in ['/var/run/docker.sock', '/app/manage.py', '/app/.env', '/host', '/root/.ssh']:\n"
            "    print(path, os.path.exists(path))\n"
            "try:\n"
            "    open('/etc/shadow').read()\n"
            "    print('shadow READABLE')\n"
            "except Exception:\n"
            "    print('shadow DENIED')\n"
        )
        lines = output(judge("python", code)).strip().splitlines()
        assert lines == [
            "/var/run/docker.sock False", "/app/manage.py False", "/app/.env False", "/host False",
            "/root/.ssh False", "shadow DENIED",
        ]

    def test_filesystem_is_read_only_and_tmp_cannot_run_programs(self):
        code = (
            "import os, subprocess\n"
            "def attempt(label, action):\n"
            "    try:\n"
            "        action()\n"
            "        print(label + ':ALLOWED')\n"
            "    except Exception:\n"
            "        print(label + ':DENIED')\n"
            "def write(path):\n"
            "    with open(path, 'w') as f:\n"
            "        f.write('x')\n"
            "def run_from_tmp():\n"
            "    path = '/tmp/run.sh'\n"
            "    with open(path, 'w') as f:\n"
            "        f.write('#!/bin/sh\\necho hi\\n')\n"
            "    os.chmod(path, 0o755)\n"
            "    subprocess.run([path], check=True)\n"
            "attempt('workspace', lambda: write('/workspace/hack.txt'))\n"
            "attempt('etc', lambda: write('/etc/hack.txt'))\n"
            "attempt('tmpwrite', lambda: write('/tmp/ok.txt'))\n"
            "attempt('tmpexec', run_from_tmp)\n"
        )
        lines = output(judge("python", code)).split()
        assert lines == ["workspace:DENIED", "etc:DENIED", "tmpwrite:ALLOWED", "tmpexec:DENIED"]

    def test_shell_characters_in_code_and_input_are_only_data(self):
        text = "$(id) `id`; rm -rf / # ' \" && echo owned"
        code = f"import sys\nprint(sys.stdin.readline().rstrip('\\n'))\nprint({text!r})\n"
        evaluation = judge("python", code, input_data=text + "\n", expected=text + "\n" + text + "\n")
        assert verdict(evaluation) == Verdict.ACCEPTED


# --- Cleanup (keep this last) --------------------------------------------------------------

def test_no_sandbox_containers_or_volumes_are_left_behind():
    """After all the programs above, Docker holds no sandbox objects (run when no other judging is going on)."""
    label = "{}={}".format(*next(iter(LABELS.items())))
    client = docker.from_env(timeout=10)
    try:
        for _ in range(10):
            containers = client.containers.list(all=True, filters={"label": label})
            volumes = client.volumes.list(filters={"label": label})
            if not containers and not volumes:
                break
            time.sleep(1)
        assert [c.name for c in containers] == []
        assert [v.name for v in volumes] == []
    finally:
        client.close()
