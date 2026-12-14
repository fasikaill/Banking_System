# Branch client image for the GNS3 bank lab: Linux host that runs the existing
# synthetic traffic generator across the simulated WAN.
#
# Build context MUST be the repository root:
#   docker build -f network/images/branch-client/Dockerfile -t bank-lab/branch-client:1.0 .
#
# NOT built or run by the repository authoring agent (no Docker available there).
FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends iproute2 iputils-ping curl procps tcpdump \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY traffic-generator/requirements.txt ./
RUN pip install -r requirements.txt
COPY traffic-generator/pyproject.toml ./
COPY traffic-generator/generator ./generator

COPY network/client-configs/run_branch_client.sh /opt/lab/run_branch_client.sh
COPY network/images/branch-client/entrypoint.sh /opt/lab/entrypoint.sh
RUN chmod +x /opt/lab/run_branch_client.sh /opt/lab/entrypoint.sh

EXPOSE 9105
CMD ["/opt/lab/entrypoint.sh"]
