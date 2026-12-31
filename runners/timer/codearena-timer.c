/*
 * codearena-timer: runs ONE submitted program and reports the CPU time
 * (user + system) that the program and every process it started used.
 *
 * Built into both runner images (runners/python/Dockerfile and
 * runners/gcc/Dockerfile) at /usr/local/bin/codearena-timer, owned by root.
 * The worker (app/judge/runner.py) starts it inside the sandbox as:
 *
 *     codearena-timer WALL_MS /usr/local/bin/python3 -I /workspace/main.py
 *
 * WALL_MS is the wall-clock backstop (for programs that sleep or block). It
 * is enforced HERE, inside the container, and counted from the moment the
 * program is started (after the nonce arrived), so a slow Docker daemon
 * (slow container start, late stdin, late end of the output stream) can
 * never use up a program's time. When it passes, every process is killed and
 * the report says so (wall_timeout 1).
 *
 * PROTOCOL
 *   stdin  : the FIRST line is a fresh random nonce from the worker (32 hex
 *            characters + "\n"); everything after it is the test input,
 *            which the program reads as its normal stdin.
 *   stderr : after the program and ALL of its processes are dead, the timer
 *            writes ONE report line as the very last bytes of stderr:
 *                "\nCODEARENA-TIMER <nonce> <cpu us> <wall us> <exit code> <wall_timeout 0|1>
 *                 <user us> <system us> <major page faults> <involuntary context switches>
 *                 <peak memory KB>\n"
 *            (one line; user/system/faults/switches are only for diagnosing
 *            a slow machine: high system time / page faults = memory
 *            pressure, many involuntary switches = the program was starved
 *            of CPU. The LAST field, added later, is the peak resident
 *            memory in KB: getrusage(RUSAGE_CHILDREN).ru_maxrss, which on
 *            Linux is the largest RSS of any single reaped descendant, in
 *            kilobytes. New fields are only ever added at the END, so an
 *            older worker that does not know them keeps working.)
 *   exit   : the program's exit code (128 + N if it was killed by signal N),
 *            or TIMER_FAILED if the timer itself could not work.
 *
 * WHY THE STUDENT CANNOT FAKE THE TIME (security reasoning)
 *   The program runs as the same user (uid 10001) as this timer, with no
 *   capabilities, so it can write to the container's stdout/stderr (it can
 *   even reopen them through /proc/1/fd of the init process) and it can
 *   print text that LOOKS like a report. That is why a report only counts if:
 *
 *   1. It carries the nonce. The nonce is a new secret for every run. It is
 *      not in the command line or the environment (both readable through
 *      /proc); it travels only through stdin, and the timer reads it out of
 *      the pipe BEFORE the program exists, so the program never sees it.
 *   2. The program cannot read the nonce from the timer's memory or fds:
 *      the timer makes itself non-dumpable (PR_SET_DUMPABLE 0), so a process
 *      of the same user without CAP_SYS_PTRACE (dropped: cap_drop ALL) can
 *      neither ptrace it nor open /proc/<timer>/mem, /environ or /fd. Between
 *      fork and exec the child wipes its copy, and exec replaces it anyway.
 *   3. It is the LAST thing on stderr. Before writing it, the timer kills
 *      every other process in the container (kill(-1, SIGKILL): only our
 *      sandbox user's processes exist in this PID namespace; PID 1 is
 *      exempt) and reaps them all. It is a "child subreaper", so processes
 *      that the program left running in the background are re-parented to
 *      it and waited for too. So nothing of the student can still write
 *      after (or into the middle of) the report. The worker accepts only a
 *      report at the very end of stderr with the right nonce.
 *   4. The CPU time comes from the kernel (getrusage(RUSAGE_CHILDREN)) after
 *      all those processes are reaped, so it includes the CPU time of every
 *      process the program started; work cannot be hidden in a background
 *      process.
 *   If the program kills the timer (it may: same user), there is no valid
 *   report; the container then ends with exit code >= 128 and the worker
 *   gives Time Limit, Memory Limit or Runtime Error, never Accepted. If it
 *   STOPS the timer (SIGSTOP), the container keeps running past the worker's
 *   own, later deadline, and the worker gives Time Limit Exceeded.
 *
 * Limits (memory, pids, CPU via ulimit -t, network, read-only files) are set
 * by Docker and the shell before this runs; the timer adds no privileges.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define NONCE_LEN 32
/* Below 128 on purpose: a program killed by a signal gives 128 + N, so the
 * worker can tell "the timer itself failed" (platform error) apart. */
#define TIMER_FAILED 120

static void write_all(int fd, const char *data, size_t length)
{
    while (length > 0) {
        ssize_t written = write(fd, data, length);
        if (written < 0) {
            if (errno == EINTR)
                continue;
            return;
        }
        data += written;
        length -= (size_t)written;
    }
}

static void fail(const char *message)
{
    char line[256];
    int length = snprintf(line, sizeof line, "codearena-timer: %s (errno %d)\n", message, errno);
    if (length > 0)
        write_all(STDERR_FILENO, line, (size_t)length < sizeof line ? (size_t)length : sizeof line - 1);
    _exit(TIMER_FAILED);
}

static long long now_us(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        fail("clock_gettime");
    return (long long)now.tv_sec * 1000000LL + now.tv_nsec / 1000;
}

/* Read the nonce line from stdin ONE BYTE AT A TIME with read(2) on fd 0 (no
 * stdio FILE, no buffering, no read-ahead), so not a single byte of the test
 * input after the newline is consumed: the program reads all of the rest. */
static void read_nonce(char nonce[NONCE_LEN + 1])
{
    size_t count = 0;
    for (;;) {
        char c;
        ssize_t got = read(STDIN_FILENO, &c, 1);
        if (got < 0 && errno == EINTR)
            continue;
        if (got != 1)
            fail("no nonce on stdin");
        if (c == '\n')
            break;
        if (count == NONCE_LEN || !((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')))
            fail("bad nonce on stdin");
        nonce[count++] = c;
    }
    if (count != NONCE_LEN)
        fail("bad nonce on stdin");
    nonce[NONCE_LEN] = '\0';
}

int main(int argc, char **argv)
{
    char nonce[NONCE_LEN + 1];
    int status = 0;
    int child_done = 0;
    int wall_timeout = 0;
    long long wall_limit_us, started_us, ended_us;
    char *end;
    sigset_t sigchld, old_mask;
    pid_t child;

    /* FIRST, before the nonce is in memory: nobody of the same user can
     * ptrace us or read /proc/<our pid>/mem, /fd or /environ. */
    if (prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0)
        fail("prctl(PR_SET_DUMPABLE)");
    /* Orphaned descendants are re-parented to us, so we can reap (and count)
     * them, instead of to PID 1. */
    if (prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0)
        fail("prctl(PR_SET_CHILD_SUBREAPER)");
    /* waitpid() needs SIGCHLD at its default: if it were inherited as
     * "ignored", ended children would be reaped by the kernel and lost. */
    signal(SIGCHLD, SIG_DFL);
    if (argc < 3 || argv[2][0] != '/')
        fail("usage: codearena-timer WALL_MS /absolute/path/to/program [args...]");
    errno = 0;
    wall_limit_us = strtoll(argv[1], &end, 10) * 1000LL;
    if (errno != 0 || *end != '\0' || wall_limit_us <= 0)
        fail("bad WALL_MS");

    read_nonce(nonce);

    /* SIGCHLD stays blocked (pending) so sigtimedwait() can wait for "a child
     * ended" OR "the backstop passed", without a race and without polling. */
    sigemptyset(&sigchld);
    sigaddset(&sigchld, SIGCHLD);
    if (sigprocmask(SIG_BLOCK, &sigchld, &old_mask) != 0)
        fail("sigprocmask");

    /* The program's wall clock starts now: it is (about to be) running. */
    started_us = now_us();
    child = fork();
    if (child < 0)
        fail("fork");
    if (child == 0) {
        /* The program: wipe our copy of the secret, give back the normal
         * signal mask (a blocked mask would survive exec), then become the
         * program. stdin (the rest of the input), stdout and stderr are
         * inherited as they are, so output limits and OLE work as before. */
        explicit_bzero(nonce, sizeof nonce);
        sigprocmask(SIG_SETMASK, &old_mask, NULL);
        execv(argv[2], argv + 2);
        write_all(STDERR_FILENO, "codearena-timer: cannot start the program\n", 42);
        _exit(127);
    }

    /* Wait for the program itself (reaping re-parented orphans on the way),
     * but no longer than the wall-clock backstop. */
    for (;;) {
        for (;;) {
            int child_status;
            pid_t done = waitpid(-1, &child_status, WNOHANG);
            if (done > 0) {
                if (done == child) {
                    status = child_status;
                    child_done = 1;
                }
                continue;  /* Reap everything that has ended. */
            }
            if (done < 0 && errno == EINTR)
                continue;
            if (done < 0 && !child_done)
                fail("waitpid");  /* ECHILD while the program runs: impossible. */
            break;  /* 0: children exist, none has ended yet. */
        }
        if (child_done)
            break;
        {
            long long remaining_us = started_us + wall_limit_us - now_us();
            struct timespec timeout;
            if (remaining_us <= 0) {
                wall_timeout = 1;
                break;
            }
            timeout.tv_sec = (time_t)(remaining_us / 1000000LL);
            timeout.tv_nsec = (long)(remaining_us % 1000000LL) * 1000L;
            /* Returns on SIGCHLD, on timeout (EAGAIN) or EINTR: loop either way. */
            sigtimedwait(&sigchld, NULL, &timeout);
        }
    }
    ended_us = now_us();

    /* Kill and reap EVERY process that is left (the program itself after a
     * backstop timeout, background processes, a fork loop, ...). kill(-1) is
     * repeated, so a process created during a round is killed in the next
     * one. Afterwards no student process exists. */
    for (;;) {
        int child_status;
        pid_t done;
        kill(-1, SIGKILL);
        done = waitpid(-1, &child_status, 0);
        if (done < 0) {
            if (errno == EINTR)
                continue;
            if (errno == ECHILD)
                break;
            fail("waitpid");
        }
        if (done == child && !child_done) {
            status = child_status;
            child_done = 1;
        }
    }

    {
        struct rusage usage;
        unsigned long long cpu_us;
        int exit_code;
        unsigned long long user_us, sys_us;
        long peak_memory_kb;
        char report[256];
        int length;

        if (getrusage(RUSAGE_CHILDREN, &usage) != 0)
            fail("getrusage");
        user_us = (unsigned long long)usage.ru_utime.tv_sec * 1000000ULL + (unsigned long long)usage.ru_utime.tv_usec;
        sys_us = (unsigned long long)usage.ru_stime.tv_sec * 1000000ULL + (unsigned long long)usage.ru_stime.tv_usec;
        cpu_us = user_us + sys_us;
        /* Peak memory (KB on Linux) of the largest process the program ran.
         * Same getrusage() call, so it also counts background processes. */
        peak_memory_kb = usage.ru_maxrss > 0 ? (long)usage.ru_maxrss : 0L;
        if (WIFEXITED(status))
            exit_code = WEXITSTATUS(status);
        else if (WIFSIGNALED(status))
            exit_code = 128 + WTERMSIG(status);
        else
            exit_code = TIMER_FAILED;

        /* The leading "\n" puts the report on its own line even if the
         * program's stderr did not end with a newline. */
        length = snprintf(report, sizeof report, "\nCODEARENA-TIMER %s %llu %lld %d %d %llu %llu %ld %ld %ld\n",
                          nonce, cpu_us, ended_us - started_us, exit_code, wall_timeout,
                          user_us, sys_us, (long)usage.ru_majflt, (long)usage.ru_nivcsw,
                          peak_memory_kb);
        if (length <= 0 || (size_t)length >= sizeof report)
            fail("report too long");
        write_all(STDERR_FILENO, report, (size_t)length);
        explicit_bzero(nonce, sizeof nonce);
        return exit_code;
    }
}
