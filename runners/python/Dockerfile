# Sandbox image that runs Python 3 submissions. Built once with:
#   docker compose --profile runners build runner-python runner-gcc
# The build context is the runners/ folder (see docker-compose.yml), so this
# file can use runners/timer/. The worker starts one short-lived container
# from it per test case.

# ---- Stage 1: compile the CPU timer -------------------------------------------
# The Python image has no C compiler, so the timer (runners/timer/, see the
# security notes in its source) is compiled here, statically, and only the
# finished binary is copied into the final image.
FROM alpine:3.20 AS timer
RUN apk add --no-cache build-base
COPY timer/codearena-timer.c /src/codearena-timer.c
RUN gcc -O2 -Wall -Wextra -static -o /codearena-timer /src/codearena-timer.c

# ---- Stage 2: the runner image -----------------------------------------------
FROM python:3.12-alpine

# Owned by root, mode 755: the runner user can run the timer but not change it
# (the container's files are read-only at run time anyway).
COPY --from=timer --chown=0:0 /codearena-timer /usr/local/bin/codearena-timer

# SECURITY: submissions run as this unprivileged user (uid 10001), never as root.
# /workspace belongs to it: when an empty Docker volume is first mounted on
# /workspace, Docker copies this owner into the volume, so the runner user
# can write there (the C/C++ compiler image relies on the same thing).
RUN addgroup -S -g 10001 runner \
    && adduser -S -D -H -u 10001 -G runner -s /sbin/nologin runner \
    && mkdir /workspace \
    && chown 10001:10001 /workspace

USER 10001:10001
WORKDIR /workspace
