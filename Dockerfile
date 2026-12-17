# Final 2: the sandbox image (OCI, linux/amd64). Sim Hours runs it on Friday's scenario in its own sandbox.
# Build:  docker build --platform linux/amd64 -t vdh:latest .
# The entrypoint serves the front door on $PORT. Everything the run needs comes from Sim Hours' environment
# variables at run time (SIMHOURS_*); no key or secret is baked into the image.
# Ubuntu 24.04 ships Python 3.12, which the harness needs.
FROM ubuntu:24.04

# git: the harness commits each product and pushes it to SIMHOURS_GIT_REMOTE.
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv git ca-certificates \
    && rm -rf /var/lib/apt/lists/* && python3 -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH

WORKDIR /harness
COPY pyproject.toml ./
COPY harness ./harness
COPY standin ./standin
RUN pip install --no-cache-dir . && useradd --create-home vdh
USER vdh

ENV PYTHONUNBUFFERED=1 PORT=8080
EXPOSE 8080
COPY --chown=vdh docker-entrypoint.sh /harness/docker-entrypoint.sh
ENTRYPOINT ["sh", "/harness/docker-entrypoint.sh"]
