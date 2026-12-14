# Router image for the GNS3 bank lab: FRRouting + Net-SNMP, with all six router
# configs baked in. The node selects its config via the ROUTER_NAME environment
# variable (set by network/gns3/build_topology.py).
#
# Build context MUST be the repository root:
#   docker build -f network/images/frr-snmp/Dockerfile -t bank-lab/frr-snmp:1.0 .
#
# NOT built or run by the repository authoring agent (no Docker available there).
FROM frrouting/frr:v9.1.0

RUN apk add --no-cache net-snmp net-snmp-tools iproute2 iputils tcpdump curl

COPY network/router-configs /opt/lab/router-configs
COPY network/images/frr-snmp/entrypoint.sh /opt/lab/entrypoint.sh
RUN chmod +x /opt/lab/entrypoint.sh

# GNS3 overrides the entrypoint/command with the node's start_command; this CMD
# is only used for a plain `docker run` smoke test.
CMD ["/sbin/tini", "--", "/opt/lab/entrypoint.sh"]
