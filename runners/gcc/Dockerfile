# Sandbox image that compiles and runs C and C++ submissions. Built once with:
#   docker compose --profile runners build runner-gcc
# build-base gives gcc, g++ and the C/C++ standard libraries.
FROM alpine:3.20

RUN apk add --no-cache build-base

# SECURITY: compiling and running happen as this unprivileged user (uid 10001).
# /workspace belongs to it so the compiler can write the program binary into
# the submission's volume (Docker copies this owner into a new empty volume).
RUN addgroup -S -g 10001 runner \
    && adduser -S -D -H -u 10001 -G runner -s /sbin/nologin runner \
    && mkdir /workspace \
    && chown 10001:10001 /workspace

USER 10001:10001
WORKDIR /workspace
