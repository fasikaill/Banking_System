# Router image for the GNS3 bank lab: FRRouting + Net-SNMP, with all six router
# configs baked in. The node selects its config via the ROUTER_NAME environment
# variable (set by network/gns3/build_topology.py).
#
# Build context MUST be the repository root:
#   docker build -f network/images/frr-snmp/Dockerfile -t bank-lab/frr-snmp:1.0 .
#
# Pinned to gns3/frr (FRR 10.3 on Debian 13) by digest; Alpine FRR 9.1.0 zebra
# segfaulted on the GNS3 VM Linux 7.0 kernel.
FROM gns3/frr@sha256:d2a5e77507d47981ae10a29ca2e03b05053012a0a65e72ce21b9dc3ab7eca89b

RUN DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true -o Acquire::http::Pipeline-Depth=0 -o Acquire::http::Timeout=20 -o Acquire::Retries=5 update \
    && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true -o Acquire::http::Pipeline-Depth=0 -o Acquire::http::Timeout=20 -o Acquire::Retries=5 install -y --no-install-recommends snmpd snmp iputils-ping tcpdump \
    && ln -sf /usr/bin/tini /sbin/tini \
    && rm -rf /var/lib/apt/lists/*

COPY network/router-configs /opt/lab/router-configs
COPY network/images/frr-snmp/entrypoint.sh /opt/lab/entrypoint.sh
RUN find /opt/lab -type f -exec sed -i 's/\r$//' {} + && chmod +x /opt/lab/entrypoint.sh

ENTRYPOINT []
CMD ["/sbin/tini", "--", "/opt/lab/entrypoint.sh"]
