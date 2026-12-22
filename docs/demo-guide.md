# 5-Branch Banking Lab — Setup, Demo & Recovery Guide (Windows PowerShell)

> **Important:** Always launch Docker Compose with **both** `-f docker-compose.yml -f docker-compose.gns3.yml`. Launching plain `docker compose up -d` leaves `LAB_FAULT_CONTROL_ENABLED=false` (`/admin/faults` returns `404`), omits `NET_RAW` from `blackbox-exporter`, and loads `prometheus.yml` without the GNS3 ICMP/SNMP/branch-fleet scrape jobs.

---

## 1. Prerequisites & Clean Startup Order

1. Start **Docker Desktop** (WSL2) and **GNS3 Desktop + GNS3 VM** (`VirtualBox Host-Only Ethernet Adapter #2` set to `10.250.0.1/24`, attached to GNS3 VM `eth2`).
2. Ensure persistent Windows static return routes (Administrator PowerShell, once):
   ```powershell
   route -p add 10.251.0.0 mask 255.255.0.0 10.250.0.2
   route -p add 10.252.0.0 mask 255.255.0.0 10.250.0.2
   route -p add 10.255.0.0 mask 255.255.255.0 10.250.0.2
   ```
3. Ensure `.env` exists (copied from `.env.example`) with `API_BIND_HOST=10.250.0.1`, `POSTGRES_PASSWORD`, and `GRAFANA_ADMIN_PASSWORD`. Never commit `.env`.

### Step A — Start Docker Banking + Monitoring Stack (with GNS3 Overlay)

```powershell
docker compose -f docker-compose.yml -f docker-compose.gns3.yml up --build -d --wait
docker compose -f docker-compose.yml -f docker-compose.gns3.yml exec api alembic upgrade head
docker compose -f docker-compose.yml -f docker-compose.gns3.yml exec api python -m app.db.seed

# Verify API readiness AND lab fault endpoint
Invoke-RestMethod http://10.250.0.1:8000/health/ready
Invoke-RestMethod http://10.250.0.1:8000/admin/faults
```

### Step B — Build Branch Images on GNS3 VM

```bash
# On the GNS3 VM after copying network/ and traffic-generator/
docker build -f network/images/frr-snmp/Dockerfile -t bank-lab/frr-snmp:1.0 .
docker build -f network/images/branch-client/Dockerfile -t bank-lab/branch-client:1.0 .
```

### Step C — Create or Safely Update `bank-network-lab-5br`

**Update an existing project safely (never deletes the project or links):**
```powershell
.\banking-app\.venv\Scripts\python.exe network/gns3/build_topology.py `
  --server http://127.0.0.1:3080 --api 2 --user admin --password <GNS3_PASSWORD> `
  --project-name bank-network-lab-5br --update-existing --restart-updated
```

**Or create a fresh 5-branch project:**
```powershell
.\banking-app\.venv\Scripts\python.exe network/gns3/build_topology.py `
  --server http://127.0.0.1:3080 --api 2 --user admin --password <GNS3_PASSWORD> `
  --project-name bank-network-lab-5br --docker-compute vm --cloud-compute vm `
  --cloud-interface eth2 --api-url http://10.250.0.1:8000 --start
```

> Every branch client (`BR1-Client`–`BR5-Client`) **always** starts its HTTP control server (`:9106`) and Prometheus metrics server (`:9105`) on boot with **all 25 devices paused by default** (`START_PAUSED=1`). Pass `--autostart-clients` only if you want traffic running immediately on boot.

### Step D — Launch the Local Experiment Control Panel

```powershell
cd control-panel
$env:GNS3_PROJECT_NAME = "bank-network-lab-5br"
..\banking-app\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8090
```

Open:
- **Control Panel:** `http://127.0.0.1:8090` (strictly loopback; no Docker socket mounted)
- **Grafana:** `http://127.0.0.1:3000` (5s auto-refresh, Dashboards `01`–`04`)
- **Prometheus Alerts/Targets:** `http://127.0.0.1:9090/alerts` & `/targets` (`25/25` targets `up`)

---

## 2. Recovery & Troubleshooting

- **`WinError 10061` on branch port `9106`:** The client container was built with an older image or `RUN_GENERATOR=0`. Rebuild `bank-lab/branch-client:1.0` on the GNS3 VM and run `build_topology.py --project-name bank-network-lab-5br --update-existing --restart-updated`.
- **`/admin/faults` returns `404` or missing GNS3 targets in Prometheus:** The stack was started without `-f docker-compose.gns3.yml`. Run `docker compose -f docker-compose.yml -f docker-compose.gns3.yml up -d`.
- **Stuck faults or stopped services:** Click **Restore Normal Operation** in `http://127.0.0.1:8090`, or run `Invoke-RestMethod -Method Post http://127.0.0.1:8090/api/restore-all`. Every fault also has a mandatory TTL watchdog (max 300 s).
- **Safe shutdown (preserves PostgreSQL data volume `banking_pgdata`):**
  ```powershell
  docker compose -f docker-compose.yml -f docker-compose.gns3.yml stop
  ```

---

## 3. Automated Checks

```powershell
.\banking-app\.venv\Scripts\python.exe network/tests/check_configs.py
.\banking-app\.venv\Scripts\python.exe network/gns3/build_topology.py --dry-run
Push-Location banking-app; .\.venv\Scripts\python.exe -m pytest -q; Pop-Location
Push-Location traffic-generator; ..\banking-app\.venv\Scripts\python.exe -m pytest -q; Pop-Location
.\banking-app\.venv\Scripts\python.exe -m pytest control-panel/tests -q
.\banking-app\.venv\Scripts\python.exe -m ruff check banking-app/app banking-app/tests traffic-generator/generator traffic-generator/tests control-panel/app.py control-panel/tests
.\banking-app\.venv\Scripts\python.exe scripts/smoke_test.py --base-url http://10.250.0.1:8000
```
