# NetPilot edge agent

Read-only collector that pushes real Starlink and MikroTik metrics to NetPilot.

1. In the NOC (Network → Agent tokens) create a token, optionally scoped to a distribution node. Copy it — it is shown once.
2. In the NOC, note the Starlink terminal ID for this site.
3. Run on a device on the site LAN:

```bash
docker build -t netpilot-edge-agent .
docker run -d --restart unless-stopped --network host \
  -e NETPILOT_API=https://api.example.co.ke/api/v1 \
  -e NETPILOT_AGENT_TOKEN=... \
  -e STARLINK_TERMINAL_ID=1 \
  -e MIKROTIK_HOST=10.0.0.1 -e MIKROTIK_USER=netpilot-ro -e MIKROTIK_PASSWORD=... \
  netpilot-edge-agent
```

Use a **read-only** RouterOS user (`/user group add name=netpilot-ro policy=read,api,!write`).
The Starlink dish API must be reachable at 192.168.100.1:9200 (default on the Starlink LAN; in bypass mode add a route).

The `starlink-grpc-tools` field names can change between dish firmware versions — check the agent log after
upgrading the dish. Missing metrics are reported to NetPilot as "unavailable", never filled in.
