# NetPilot edge agent

Starlink doesn't give a site its own public address, so the NetPilot server can't reach the routers at that site.
The edge agent runs **at the site** and calls out to NetPilot every minute. It:

- reports that the site is alive (if it stops, NetPilot alerts you within about 5 minutes);
- sends the Starlink dish's real status (signal, latency, packet loss, obstruction, speeds);
- sends each router's health, who is online (home and Wi-Fi) and per-customer data usage;
- applies NetPilot's instructions to the router (block or unblock a customer, change speed, add or remove Wi-Fi
  codes, sign a device out, RouterOS updates, settings templates) and reports each result back;
- **2.6:** runs fibre-box jobs on the OLT over Telnet/SSH (authorise, remove, restart, read signal, find new boxes),
  restarts / stows / unstows the Starlink dish, and reads wireless links, switches and UPS over SNMP (read-only).

Update to 2.6 to use those: rebuild the image (`docker build -t netpilot-agent .`) and restart the container. The
Docker image now also copies `snmp.py` and `clirun.py` next to `agent.py`. For OLTs reached over SSH, `paramiko` is
installed by `requirements.txt` (Telnet needs nothing extra).

It only runs the instructions on its allow-list, only on the routers listed in its settings, and only for the site its
token belongs to.

## 1. In NetPilot

1. **NOC → Sites**: make sure the site exists, and that its routers and Starlink dish are assigned to it.
2. **NOC → Routers**: for each router at the site, set **Management** to *Through the on-site agent*. Note each
   router's id.
3. **NOC → Agent tokens**: create a token for the site. Copy it now; it's shown once.
4. On each MikroTik, create an API user for the agent (group with `read,write,api,policy`; e.g. `netpilot-agent`)
   and allow the API only from the agent's address: `/ip service set api-ssl address=<agent-ip>/32`.

## 2. Settings

| Variable | Example |
|---|---|
| `NETPILOT_API` | `https://netpilot-ssoe.onrender.com/api/v1` |
| `NETPILOT_AGENT_TOKEN` | the token from step 1.3 |
| `STARLINK_TERMINAL_ID` | NetPilot id of the dish (optional) |
| `MIKROTIK_ROUTERS` | `[{"id": 5, "host": "192.168.88.1", "user": "netpilot-agent", "password": "…", "port": 8729, "ssl": true}]` |
| `INTERVAL_SECONDS` | `60` |

For a single router you can instead set `NETPILOT_ROUTER_ID`, `MIKROTIK_HOST`, `MIKROTIK_USER`, `MIKROTIK_PASSWORD`.

## 3a. Run it inside the MikroTik (no extra device)

Needs RouterOS 7 on an ARM/ARM64 or x86 router with enough storage (e.g. RB5009, hAP ax³, CCR2004) and the
`container` package installed. Build the image once on a computer, `docker build -t netpilot-agent . && docker save
netpilot-agent > netpilot-agent.tar`, then upload the file to the router (or use a registry) and:

```
/system/device-mode/update container=yes          # confirm by pressing the reset button when asked
/interface/veth/add name=veth-agent address=172.17.0.2/24 gateway=172.17.0.1
/interface/bridge/add name=containers
/ip/address/add address=172.17.0.1/24 interface=containers
/interface/bridge/port/add bridge=containers interface=veth-agent
/ip/firewall/nat/add chain=srcnat src-address=172.17.0.0/24 action=masquerade
/container/envs/add name=agent key=NETPILOT_API value="https://netpilot-ssoe.onrender.com/api/v1"
/container/envs/add name=agent key=NETPILOT_AGENT_TOKEN value="<token>"
/container/envs/add name=agent key=MIKROTIK_ROUTERS value="[{\"id\":5,\"host\":\"172.17.0.1\",\"user\":\"netpilot-agent\",\"password\":\"<pw>\",\"port\":8729,\"ssl\":true}]"
/container/envs/add name=agent key=STARLINK_TERMINAL_ID value="1"
/container/add file=netpilot-agent.tar interface=veth-agent envlist=agent start-on-boot=yes logging=yes
/container/start 0
```

## 3b. Or on a Raspberry Pi / mini-PC on the site network

```
docker build -t netpilot-agent .
docker run -d --restart unless-stopped --name netpilot-agent --env-file agent.env netpilot-agent
```

## 4. Check it works

**NOC → Network health** shows the site green with "last report a few seconds ago", the dish readings and the
number of customers online. Blocks and reconnections appear there as instructions and turn into "applied" within
about a minute.

## Access points (agent 2.1)

NetPilot's reply tells the agent which access point addresses to watch on each router. Every cycle the agent asks
the router to ping them (2 pings each) and reads the router's Wi-Fi (CAPsMAN) device list, and sends both in its
report. NetPilot can also ask it to restart an access point by power-cycling the MikroTik PoE port that feeds it
(`poe_cycle`: power off 5 seconds, then back on). Update older agents to 2.1 to get this; 2.0 agents keep working,
their access points just show as "Not checked".

## Free-Wi-Fi checks (agent 2.2)

Agent 2.2 also reports devices set to "bypassed" on the router's hotspot (they use the internet without signing in)
and hotspot logins that weren't made by NetPilot. NetPilot removes hand-made logins and flags bypassed devices in
**Security & fraud**, unless the owner listed them under **Hotspot → Locations → Free devices allowed** (the venue's
own till, camera or access point). Older agents keep working; they just can't report these.
