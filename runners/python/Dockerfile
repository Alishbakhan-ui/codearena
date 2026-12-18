# Sandbox image that runs Python 3 submissions. Built once with:
#   docker compose --profile runners build runner-python
# The worker starts one short-lived container from it per test case.
FROM python:3.12-alpine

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
