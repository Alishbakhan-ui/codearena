# Sandbox image that compiles and runs C and C++ submissions. Built once with:
#   docker compose --profile runners build runner-python runner-gcc
# The build context is the runners/ folder (see docker-compose.yml), so this
# file can use runners/timer/.
# build-base gives gcc, g++ and the C/C++ standard libraries.
FROM alpine:3.20

RUN apk add --no-cache build-base

# The CPU timer that runs every submitted program and reports its CPU time
# (see the security notes in runners/timer/codearena-timer.c). Compiled at
# build time, owned by root, mode 755: the runner user can run it, not change it.
COPY timer/codearena-timer.c /tmp/codearena-timer.c
RUN gcc -O2 -Wall -Wextra -static -o /usr/local/bin/codearena-timer /tmp/codearena-timer.c \
    && chmod 755 /usr/local/bin/codearena-timer \
    && rm /tmp/codearena-timer.c

# SECURITY: compiling and running happen as this unprivileged user (uid 10001).
# /workspace belongs to it so the compiler can write the program binary into
# the submission's volume (Docker copies this owner into a new empty volume).
RUN addgroup -S -g 10001 runner \
    && adduser -S -D -H -u 10001 -G runner -s /sbin/nologin runner \
    && mkdir /workspace \
    && chown 10001:10001 /workspace

USER 10001:10001
WORKDIR /workspace
