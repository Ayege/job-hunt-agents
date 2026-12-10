# syntax=docker/dockerfile:1
# Personal files (profile, CV, tracker, outputs) are never baked in: .dockerignore excludes them and
# they are mounted at runtime (see k8s/cronjob.yaml).
#
# Supply chain: the base image is pinned by digest (the multi-arch index of python:3.12-slim, so
# amd64 and arm64 both work) and every dependency is installed from requirements.lock with its
# sha256 hash checked. To move to a newer base image:
#   docker buildx imagetools inspect python:3.12-slim   # copy the top-level "Digest:"

ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ${PYTHON_IMAGE} AS build
WORKDIR /src
COPY pyproject.toml requirements.lock ./
COPY src ./src
# Dependencies with hash checking (any download that doesn't match the lock fails the build), then
# the project itself without dependencies (a local folder has no hash to check).
RUN pip wheel --no-cache-dir --require-hashes --wheel-dir /wheels -r requirements.lock \
 && pip wheel --no-cache-dir --no-deps --wheel-dir /wheels . \
 && rm -rf /root/.cache

FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="job-hunt-agents" \
      org.opencontainers.image.licenses="Apache-2.0"
RUN useradd --create-home --uid 10001 hunter
WORKDIR /app
COPY --from=build /wheels /wheels
# Offline install from the verified wheels only.
RUN pip install --no-cache-dir --no-index --find-links=/wheels job-hunt-agents && rm -rf /wheels
# Only public, non-personal config: the company list and the fictional templates.
COPY config/companies.yaml config/profile.example.yaml ./config/
COPY data/cv.example.md ./data/
COPY deploy/agent-router ./deploy/agent-router
RUN mkdir -p /app/output && chown -R hunter:hunter /app
USER 10001
ENV JOBHUNT_ROOT=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["jobhunt"]
CMD ["daily"]
