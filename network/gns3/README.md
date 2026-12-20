# GNS3 lab

The full guide is [`docs/gns3-topology.md`](../../docs/gns3-topology.md). Short version:

1. Build `bank-lab/frr-snmp:1.0` and `bank-lab/branch-client:1.0` inside the GNS3 VM (`network/images/`).
2. `python network/gns3/build_topology.py --docker-compute vm --cloud-interface "<host-only adapter name>" --start`
3. Add the Windows host routes, start the Docker stack bound to `10.250.0.1`, then verify.

There is deliberately **no `.gns3`/`.gns3project` file in this repository**. Docker nodes reference images that
must exist on the machine running them, so a project file cannot be fully portable, and an earlier hand-written
one (VPCS clients, unpinned stock FRR image, no configuration delivery) could not have worked. The builder
script creates the project through GNS3's own API from `network/topology.json` instead.

Checks: `python3 network/tests/check_configs.py` (static, no network) and
`sudo network/tests/netns_verify.sh` (Linux namespace emulation, **not** GNS3).
