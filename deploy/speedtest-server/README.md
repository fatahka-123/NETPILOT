# NetPilot speed test server (optional)

The NetPilot Speed Test works straight away: it measures between the customer and your NetPilot website.
But your website runs on Render, which is far from Kenya, so long-distance delay can make fast lines look slower
than they are.

Ookla gets accurate results by testing against a server **close to the customer**. This folder lets you do the same:
run this small server near your customers, and NetPilot will test against it instead.

## Where to run it

Pick one:

- **A small cloud server in Nairobi or Johannesburg** (about $5–12/month). It measures the full path, Starlink included.
- **A mini PC or spare computer at your Starlink site.** It measures only the customer → your Wi-Fi/MikroTik part,
  which is useful for finding local problems. It needs a public address, which Starlink doesn't give by default.

It needs very little: 1 CPU and 512 MB of memory are enough.

## Set it up

1. Install Docker on the machine.
2. Create a web address for it, for example `speed.netpilot.co.ke`, pointing at the machine's public IP address
   (an "A record" at your domain registrar). Open ports 80 and 443 on its firewall.
3. Copy this folder to the machine, then:
   ```
   cp .env.example .env      # then edit .env: your address and your NetPilot web addresses
   docker compose up -d
   ```
   HTTPS is set up automatically. Check it works: open `https://speed.netpilot.co.ke/ping/` — it should say `pong`.
4. In NetPilot, tell the speed test to use it. Either:
   - **Admin → Settings → System settings**: add `speedtest.server_url` = `https://speed.netpilot.co.ke` and
     `speedtest.server_name` = `Nairobi` (the name customers see), **or**
   - on Render, add the environment variables `SPEEDTEST_SERVER_URL` and `SPEEDTEST_SERVER_NAME` (these survive
     restarts even without a permanent database).

To go back to testing against the NetPilot website, remove those settings.

## Data use

Each test moves roughly 100–300 MB, depending on the line speed. Each device is allowed 3,000 MB per hour
(`SPEEDTEST_HOURLY_MB`), so nobody can run up your bandwidth bill. Only the web addresses in `ALLOWED_ORIGINS`
can use the server.
