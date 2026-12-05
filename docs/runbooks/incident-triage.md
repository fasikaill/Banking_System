# Incident Triage Runbooks

## 1. Branch Unreachable (`BranchUnreachable`) {#branch-unreachable}
1. Open **04 - Incident Correlation** dashboard and select the affected `$branch_id`.
2. Verify whether other branches (`BR-02`, `BR-03`) are still `probe_success == 1` and completing transactions.
3. If isolated to one branch: inspect GNS3 router WAN interface (`ip link show eth0` on `BR-x` and `WAN-R1`), OSPF neighbors (`vtysh -c "show ip ospf neighbor"`), and SNMP `ifOperStatus`.
4. Restore link (`./network/scripts/inject_wan_fault.sh restore eth0`) and confirm `BranchUnreachable` resolves.

## 2. High Branch Latency (`HighBranchLatency`) {#high-branch-latency}
1. Check **01 - Network Observability** ICMP RTT panel (`probe_duration_seconds`) vs **02 - Banking API & PostgreSQL Health** API latency (`http_request_duration_seconds`).
2. If API server latency is normal (`< 50ms`) while client/ICMP latency is high (`> 250ms`), the bottleneck is on the branch WAN link.
3. Check `tc qdisc show dev eth0` on the branch router and remove simulated delay with `restore`.

## 3. Sustained Packet Loss (`SustainedPacketLoss`) {#sustained-packet-loss}
1. Inspect inferred packet loss (`1 - avg_over_time(probe_success[2m])`) and client `NETWORK_ERROR` rate (`traffic_generator_requests_total`).
2. Clear `netem` loss impairments on the affected GNS3 router interface.

## 4. Banking API Unavailable or High 5xx Error Rate (`BankingAPIUnavailableOrHighErrorRate`) {#api-unavailable}
1. Check `docker compose ps` and `docker compose logs --tail=50 api`.
2. Query `http://127.0.0.1:8000/health/live` and `/health/ready`.
3. If `/health/live` passes but `/health/ready` returns `503`, follow PostgreSQL triage below.
4. Restart `api` if stopped: `docker compose start api`.

## 5. PostgreSQL Unavailable (`PostgreSQLUnavailable`) {#postgres-unavailable}
1. Check `docker compose ps postgres` and `docker compose logs --tail=50 postgres`.
2. Verify disk space and restart `postgres`: `docker compose start postgres`.
3. Confirm `/health/ready` returns `200` (`"database": "up"`).

## 6. High Transaction Failure Rate (`HighTransactionFailureRate`) {#high-tx-failure-rate}
1. Filter Loki logs in **04 - Incident Correlation**: `{service="banking-observability-api", branch_id="$branch_id"} | json | status="FAILED"`.
2. Check `error_code` (`INSUFFICIENT_FUNDS`, `ACCOUNT_INACTIVE`, `IDEMPOTENCY_KEY_CONFLICT`) and inspect sample `correlation_id` values across API logs and database `transactions` rows.
