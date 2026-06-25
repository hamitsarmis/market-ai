# Build context is the REPO ROOT (so we can install the sibling `intelligence`).
# In docker-compose:  build: { context: ., dockerfile: backend-core/Dockerfile }
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MARKET_AI_POLICY_PATH=/app/policy/confirmation-policy.yaml

WORKDIR /app

# Shared read-only docs the library locates at runtime (policy values, contract).
COPY policy /app/policy
COPY contract /app/contract
COPY README.md /app/README.md

# The intelligence library is installed INTO this image (path dependency), then
# backend-core. Editable installs so the dev compose override can hot-mount src.
COPY intelligence /app/intelligence
COPY backend-core /app/backend-core
RUN pip install --upgrade pip \
    && pip install -e /app/intelligence \
    && pip install -e /app/backend-core

EXPOSE 8000
# Invoke via bash so a missing exec bit (git/COPY may not preserve it) is irrelevant.
# CMD (not ENTRYPOINT) so the dev compose override's `command:` can replace it.
CMD ["bash", "/app/backend-core/docker-entrypoint.sh"]
