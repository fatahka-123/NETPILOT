# NetPilot — device install & setup guide

_Generated from the in-app guides (Devices → Install & setup guides). Edit `frontend/src/content/deviceGuides.json`, then run `python scripts/gen_device_guide.py`._

Step-by-step install and setup for every device NetPilot manages. Follow the order below for a new site: internet first (Starlink), then the core router, then the things that hang off it. Each guide ends with a check so you know it worked.

## Order for a new site

1. [Starlink kit (internet source)](#starlink)
2. [MikroTik core router (CCR2004)](#mikrotik)
3. [RADIUS server (DigitalOcean)](#radius)
4. [Site agent (NetPilot's hands at the site)](#agent)
5. [Wi-Fi access points (hotspot)](#ap)
6. [TP-Link Omada controller](#omada)
7. [Ruijie / Reyee (Ruijie Cloud)](#ruijie)
8. [OLT (fibre)](#olt)
9. [Fibre box (ONU / ONT) at the customer](#onu)
10. [Customer home router (zero-touch)](#customer-router)
11. [TR-069 routers (other brands)](#tr069)
12. [Wireless links (point-to-point / sector radios)](#links)
13. [Switches](#switch)
14. [UPS and batteries](#ups)
15. [Daily care & fixing problems](#care)

<a id="starlink"></a>
## 1. Starlink kit (internet source)

The dish brings internet to the site. NetPilot watches its speed, delay, packet loss and obstructions, and can restart or stow it.

**You need**

- Starlink Standard (V4) kit: dish, Gen 3 router, cable, power
- Starlink app on a phone
- A mount with a clear view of the sky (pole, roof or wall mount)
- A good extension/surge protector, ideally on the UPS

1. **Find the spot** — Open the Starlink app → Check for obstructions, and scan the sky where you want the dish. Aim for 0% obstruction: trees, water tanks, walls and masts all block it. Higher is better; in Busia mount it on a pole above the roof line.
2. **Mount and connect** — Fix the dish on the mount (it aims itself — don't point it). Run the cable down with drip loops, plug it into the Starlink router and power it on. Wait until the app shows Online.
3. **Activate** — In the app, activate the kit on your Starlink account and note the kit number and serial (app → Settings → Advanced). Choose the service plan you pay for (Standard / Business).
4. **Turn on bypass mode** — App → Settings → Router → Bypass Starlink WiFi router → On. The Starlink router stops doing Wi-Fi and hands the internet straight to your MikroTik. (You can always undo it with a factory reset of the Starlink router.)
5. **Cable to the MikroTik** — Plug the Starlink router's Ethernet port (Gen 3: back of the router; older kits need the Ethernet adapter) into ether1 of your MikroTik.
6. **Let NetPilot see the dish** — So the site agent can read the dish, add this on the MikroTik (Winbox → New Terminal):

   ```
   /ip address add address=192.168.100.2/24 interface=ether1 comment="NetPilot: reach the dish"
   /ip firewall nat add chain=srcnat dst-address=192.168.100.1 out-interface=ether1 action=masquerade comment="NetPilot: dish stats"
   ```
7. **Register it in NetPilot** — Devices → Starlink dishes → Terminals → Add: name, site, kit number, serial, plan, dish IP 192.168.100.1, primary uplink yes. Set the alert limits (latency, packet loss, obstruction %).

**Check it worked:** Within a few minutes of the site agent running, Devices → Starlink dishes shows latency, speeds and obstruction. Restart / Stow / Unstow buttons work from there (owner or network manager).

**Tips**

- Stow the dish before moving it or in a heavy storm with hail; unstow afterwards.
- Obstruction above 2% causes short drops: move the dish, don't just restart it.
- Keep the dish and MikroTik on the UPS so a short power cut doesn't drop every customer.

<a id="mikrotik"></a>
## 2. MikroTik core router (CCR2004)

The heart of the site: it shares the Starlink internet, runs PPPoE for home customers and the hotspot for Wi-Fi customers, and asks the NetPilot RADIUS server who may connect.

**You need**

- MikroTik CCR2004-1G-12S+2XS (or any RouterOS 7 router)
- Winbox on a laptop
- SFP modules / copper SFPs for the ports you use
- Your RADIUS server ready (see RADIUS server)

1. **Start clean and update** — Connect your laptop, open Winbox, connect by MAC. Remove the default configuration (System → Reset Configuration → No Default Configuration). Then System → Packages → Check for updates → stable → Download & Install. Afterwards System → RouterBOARD → Upgrade and reboot once more.
2. **Secure it** — System → Users: set a strong password for admin (or make your own admin user and disable 'admin'). Keep this password safe — NetPilot never needs it.
3. **Add the router in NetPilot** — MikroTik routers → Add: name, site, role Core. Management: 'Through the on-site agent' (behind Starlink there is no public address).
4. **Paste the setup script** — Open Devices → Add a device → MikroTik router → Start router setup. NetPilot gives you one script made for this router (Starlink WAN, tunnel to RADIUS, PPPoE server, hotspot, a limited NetPilot user). Replace the <ANGLE BRACKET> values and paste it into Winbox → New Terminal.
5. **Connect the tunnel** — Run /interface wireguard print, copy the router's public key into NetPilot → Devices → RADIUS server → Routers. Then /ping 10.88.0.1 must answer.
6. **Give the NetPilot user upkeep rights (optional)** — For one-click RouterOS updates, firmware upgrades and settings templates from Router upkeep, give the NetPilot user the test and reboot rights (still no Winbox, SSH or password access). If a router still refuses an update, add the policy right for that update and remove it afterwards.

   ```
   /user group set netpilot policy=read,write,api,test,reboot,!ftp,!ssh,!telnet,!winbox,!web,!password,!policy,!sensitive
   ```
7. **Downstream routers** — Other MikroTiks (towers, buildings) get the same script with role Distribution/Access, and their own WireGuard key. Plan IP ranges so they don't overlap.

**Check it worked:** MikroTik routers shows the router Online with CPU, memory and users. Connect a test PPPoE login: it appears under Sessions, and RADIUS log shows Accept.

**Tips**

- Router upkeep: check for updates monthly and install at a quiet hour.
- Router backups: NetPilot saves settings daily (last 7 kept) and can put back what's missing.
- Use Settings templates for DNS, time and SNMP so every router is the same.

<a id="radius"></a>
## 3. RADIUS server (DigitalOcean)

Decides who may get online, at what speed and for how long. It runs on your DigitalOcean server; routers reach it through the private WireGuard tunnel.

**You need**

- A DigitalOcean droplet (Ubuntu 22.04/24.04, 1 GB is enough to start)
- Its public IP

1. **Open the RADIUS page** — Devices → RADIUS server shows a one-line installer made for your NetPilot. Copy it.
2. **Install** — SSH into the droplet as root and paste the installer. It installs FreeRADIUS and WireGuard, closes everything except the tunnel, and installs a watchdog that restarts it if it ever stops.
3. **Enter the server address** — Put the droplet's public IP and the shared secret in the RADIUS page and save. The router setup script then fills them in for you.
4. **Add each router's key** — For every MikroTik, paste its WireGuard public key under Routers so the server lets it in.

**Check it worked:** RADIUS server page shows Running and each router's tunnel as Connected. A test login appears in RADIUS log.

**Tips**

- Never open RADIUS ports (1812/1813) to the internet: the tunnel is the only way in.
- If a customer can't connect, RADIUS log tells you why (unpaid, expired, wrong password).

<a id="agent"></a>
## 4. Site agent (NetPilot's hands at the site)

A small program at each site that calls out to NetPilot every minute: it reports the routers and dish, applies changes (block/unblock, speeds, Wi-Fi codes), runs OLT jobs (authorise/restart fibre boxes), restarts the dish and reads wireless links, switches and UPS.

**You need**

- A Raspberry Pi 4 / mini-PC with Docker on the site network — or a MikroTik with RouterOS 7 and the container package (RB5009, CCR2004, hAP ax³)
- An agent token from NetPilot

1. **Make a token** — Devices → Starlink dishes → Edge agent token → Create token (one per site). Copy it now — it is shown once.
2. **Build the agent** — On a computer with Docker, from the NetPilot code folder edge-agent/:

   ```
   docker build -t netpilot-agent .
   ```
3. **Run it on a Raspberry Pi** — Set your NetPilot address, the token, the dish id and the routers at this site (id from NetPilot, LAN address, the netpilot user):

   ```
   docker run -d --restart unless-stopped --network host --name netpilot-agent \
     -e NETPILOT_API=https://<your NetPilot address>/api/v1 \
     -e NETPILOT_AGENT_TOKEN=<token> \
     -e STARLINK_TERMINAL_ID=<dish id> \
     -e MIKROTIK_ROUTERS='[{"id":5,"host":"192.168.88.1","user":"netpilot","password":"<pw>","port":8729,"ssl":true}]' \
     netpilot-agent
   ```
4. **Or inside the MikroTik** — See edge-agent/README.md → 'Run it inside the MikroTik': enable container mode, add a veth, upload the image and start it with the same settings.
5. **Update it** — When NetPilot says a job needs a newer agent (2.6+ for OLT jobs, dish restart and SNMP), rebuild the image from the latest code and restart the container.

**Check it worked:** Devices → Network health shows the site's agent heartbeat within 2 minutes, with its version. If it stops, you get an alert within about 5 minutes.

**Tips**

- Put the Pi on the UPS too.
- The agent only runs actions on its allow-list, only on routers in its settings, and only for its own site.

<a id="ap"></a>
## 5. Wi-Fi access points (hotspot)

Access points give Wi-Fi to hotspot customers. NetPilot counts users on each, watches it and can restart it.

**You need**

- Access points (MikroTik, Ubiquiti UniFi, TP-Link Omada or Ruijie/Reyee)
- PoE switch or PoE port on the MikroTik
- Outdoor cable and weatherproof connectors

1. **Mount and cable** — Mount high with a clear line to where people sit. Run outdoor Cat6 to a PoE port (MikroTik ether port with PoE out, or a PoE switch). PoE lets NetPilot restart it remotely.
2. **Bridge it to the hotspot** — On the MikroTik, put the AP's port in the hotspot bridge (the setup script made one). The AP's SSID should be open (no password): customers pay on the NetPilot Wi-Fi page.
3. **Add it in NetPilot** — Devices → Access points → Add: brand, venue/location, router, its IP, the PoE port, and the most users it should carry.
4. **Omada / Ruijie** — If the AP is managed by an Omada controller or Ruijie Cloud, connect that first (guides below) and import the APs instead of adding them by hand.

**Check it worked:** Access points shows it Online with users and ping. Connect a phone: the NetPilot Wi-Fi page opens and a KSh 10 package works.

**Tips**

- An AP that's often 'Full' needs a second AP nearby.
- Restart from NetPilot first; send a technician only if it stays down.

<a id="omada"></a>
## 6. TP-Link Omada controller

Run your paid Wi-Fi on Omada access points without touching each one: NetPilot reads the controller, watches the APs, restarts them and sets the portal for you.

**You need**

- Omada Software Controller, OC200/OC300 or Omada Cloud
- Admin access to it

1. **Create an API app** — In Omada: Settings → Platform Integration → Open API → Add New App → Client mode (client credentials). Note the Client ID, Client Secret and the Omada ID (omadacId).
2. **Connect it in NetPilot** — Devices → TP-Link Omada → Add controller: URL, Omada ID, client ID and secret, site name. Press Test connection.
3. **Import the APs** — Devices tab → Import. Each AP is linked to a venue so customers see that venue's Wi-Fi page.
4. **Set up the portal automatically** — Automatic setup tab → give the admin login, SSID and venue → Preview (changes nothing) → Run. It adds NetPilot's RADIUS server and the external portal on the SSID.

**Check it worked:** A phone on the SSID gets the NetPilot Wi-Fi page and pays. The AP shows online with users in NetPilot.

**Tips**

- Use Preview first: it shows every step it will send.

<a id="ruijie"></a>
## 7. Ruijie / Reyee (Ruijie Cloud)

Ruijie/Reyee access points and gateways managed in Ruijie Cloud. NetPilot watches and restarts them, and your M-Pesa/voucher Wi-Fi portal runs on them.

**You need**

- Ruijie Cloud account (cloud.ruijienetworks.com — Europe/Africa region for Kenya)
- The devices' serial numbers (on the label)
- Ruijie Cloud app on a phone (easiest for adding devices)

1. **Create a project and add devices** — Ruijie Cloud → Add Project (network) → add each AP/gateway by its serial number (or scan it with the Ruijie Cloud app). Power them on with internet: they come online in the project.
2. **Create the Wi-Fi** — Device Config (Configuration) → Wireless → SSID → Add: your Wi-Fi name, Encryption: open (no password). Customers pay on the portal.
3. **Point the portal to NetPilot** — Auth & Accounts (Authentication) → Captive Portal → Add: Policy mode External, choose the SSID, Portal URL = your venue's NetPilot portal link (copy it from NetPilot → Ruijie → Hotspot & portal). Add NetPilot's RADIUS server and shared secret if asked, and allow the portal address before sign-in (allow list / walled garden).
4. **Create an API key** — Ruijie Cloud → Open API (or personal access token) → create an app: note App ID and secret.
5. **Connect it in NetPilot** — Devices → Ruijie / Reyee Cloud → Add account: pick region (Europe/Africa), App ID + secret or token, Test connection, then Devices tab → Import.

**Check it worked:** Imported devices show Online in NetPilot; a phone on the SSID gets the NetPilot page and pays.

**Tips**

- Ruijie's configuration API differs by account and region, so the portal is set once in Ruijie Cloud (steps above). Watching, importing and restarting are automatic.
- Keep firmware current from Ruijie Cloud → Upgrade.

<a id="olt"></a>
## 8. OLT (fibre)

The OLT drives your fibre network: one PON port feeds up to 64–128 customers through splitters. NetPilot watches it and authorises, restarts and reads each customer's fibre box on it.

**You need**

- GPON OLT (Huawei MA5608T/MA5683T/MA5800, ZTE C300/C320/C600, V-SOL, Tenda, HiOSO)
- SFP uplink to the MikroTik
- Class C+ PON SFP modules
- Rack, earthing and the UPS

1. **Rack, earth and power** — Mount in a ventilated rack, connect earth, power it from the UPS.
2. **Uplink to the MikroTik** — Connect the OLT's uplink port to a MikroTik SFP port. On the MikroTik make the internet VLAN (e.g. 100) on that port and run PPPoE on it:

   ```
   /interface vlan add name=vlan100-fibre vlan-id=100 interface=sfp-sfpplus2
   /interface pppoe-server server add service-name=NetPilot interface=vlan100-fibre default-profile=netpilot-pppoe authentication=pap,chap,mschap2 one-session-per-host=yes disabled=no
   /ip address add address=192.168.50.1/24 interface=sfp-sfpplus2 comment="OLT management"
   ```
3. **Give the OLT a fixed IP** — Set its management IP in the same network (e.g. 192.168.50.10/24, gateway 192.168.50.1). Make the uplink carry VLAN 100 tagged.
4. **Make a user for NetPilot and switch on Telnet (or SSH) and SNMP** — Create an OLT user for NetPilot with rights to configure ONUs. Enable Telnet (port 23) or SSH (22). Enable SNMP v2c read-only — NetPilot gives you a random community when you add the OLT.
5. **Prepare the profiles (once)** — Huawei: create a DBA profile, an ont-lineprofile (with gemport 1 → VLAN 100) and an ont-srvprofile; note their IDs. ZTE: create a tcont profile (e.g. 'SMARTOLT-1G'). V-SOL/Tenda/HiOSO: create the ONU profile in the OLT's web page. Your installer or the OLT manual has the exact screens.
6. **Add the OLT in NetPilot** — Devices → OLTs → Add OLT: name, brand, router (BNG), OLT LAN IP. Under 'Configuring fibre boxes': Configure through = OLT command line, Telnet/SSH, the NetPilot user and password, internet VLAN, frame (Huawei 0, ZTE 1), line/T-CONT profile, service profile.
7. **Check the commands** — OLTs → Commands. Huawei and ZTE lines are built in. For V-SOL, Tenda, HiOSO and other brands, compare the starting lines with your OLT's manual (or what the installer types by hand) and save them once — until then NetPilot won't authorise on that OLT.
8. **Turn on watching** — Set the SNMP community on the OLT, press 'Set port forward' (direct routers) and 'Check now'.

**Check it worked:** OLTs shows Answering with uptime and ONUs online. 'Find new boxes' lists a test ONU you plugged in.

**Tips**

- Label every PON port and splitter: Fibre map in NetPilot keeps the record.
- Keep a spare PON SFP: it's the most common failure.

<a id="onu"></a>
## 9. Fibre box (ONU / ONT) at the customer

The small box at the customer's home that turns fibre into Ethernet. NetPilot authorises it on the OLT, links it to the customer and reads its signal.

**You need**

- ONU (bridge-mode ONU is simplest; customer's Wi-Fi router does PPPoE)
- Drop cable, connectors (SC/APC), cleaning pen, optical power meter

1. **Run the drop and check the light** — Splice/connect the drop from the splitter. Clean both connectors. With the power meter at the customer end you want about -15 to -24 dBm (worse than -27 dBm causes drops: re-clean, re-splice or check bends).
2. **Plug in the ONU** — Connect fibre and power. The PON light goes steady when the OLT sees it (it blinks while waiting for authorisation).
3. **Find it in NetPilot** — Devices → OLT & fibre boxes → 'Find new boxes on <OLT>'. The box appears as 'Waiting to be authorised' with its PON port. (Or 'Add box by serial' from its label.)
4. **Authorise it on the OLT** — Press Authorise on OLT: confirm the port, give the next free ONU number on that port, internet VLAN, mode Bridge, and pick the customer. Preview shows the exact lines; Authorise now sends them.
5. **Connect the customer's router** — Plug the customer's Wi-Fi router WAN into the ONU's LAN port. It dials PPPoE with the customer's login (or sets itself up if it's a NetPilot customer router).
6. **Read the signal** — Press Read signal: it should say good (better than -24 dBm). Save it as the installation reading.

**Check it worked:** The box shows Online, Signal good, Last job done, and the customer appears online in Sessions.

**Tips**

- Restart from NetPilot before sending a technician.
- LOS (fibre cut) on several boxes at once = a cut feeder cable or splitter, not the boxes.

<a id="customer-router"></a>
## 10. Customer home router (zero-touch)

Wi-Fi routers you give customers. They set themselves up once the customer's plan is paid.

**You need**

- Supported router (MikroTik hAP series)
- Its serial and MAC (on the label)

1. **Register into stock** — Customer routers → Register: serial + MAC. It shows 'in stock'.
2. **Assign** — Assign it to the customer or to the installation job.
3. **Install** — Technician app → Install router: scan it, plug WAN into the ONU / outdoor radio. When the plan is paid it gets its settings, the customer's Wi-Fi name and PPPoE login.

**Check it worked:** Customer routers shows it Online with Internet Up.

**Tips**

- Switch off from NetPilot instead of collecting the router when a customer pauses.

<a id="tr069"></a>
## 11. TR-069 routers (other brands)

Routers and ONTs from other brands managed through GenieACS: change Wi-Fi name/password, PPPoE login, restart.

**You need**

- A GenieACS server connected in NetPilot (Settings → GenieACS)

1. **Point the router to the ACS** — In the router's web page: Management → TR-069: ACS URL = your GenieACS address (http://<server>:7547), periodic inform on, every 300 s.
2. **Wait for the first check-in** — It appears in TR-069 customer routers after its first inform. Link it to the customer.

**Check it worked:** Change / restart → the change shows as done after the next check-in.

**Tips**

- Changes wait for the router's next check-in (up to the inform interval).

<a id="links"></a>
## 12. Wireless links (point-to-point / sector radios)

Radios that carry internet from the Starlink site to towers and buildings (Ubiquiti airMAX/airFiber, MikroTik LHG/SXT, Cambium, Mimosa). NetPilot warns when a link gets weak or drops.

**You need**

- A pair of radios (or a sector + client radios)
- Clear line of sight (no trees in the Fresnel zone)
- PoE injectors, earthing, outdoor cable

1. **Plan the link** — Check line of sight and distance. Pick a clean channel (use the radio's site survey). Same SSID/channel width on both ends; one end Access Point, the other Station.
2. **Mount and aim** — Mount both ends, aim roughly, then fine-tune using the radio's signal meter (airOS → Tools → Align Antenna; MikroTik → Wireless → Registration). Aim for -45 to -60 dBm and a balanced signal both ways.
3. **Bridge it** — Put both radios in bridge mode so the far site's router/AP gets the network from your core MikroTik.
4. **Switch on SNMP** — airOS: Services → SNMP Agent → on, community (read-only). MikroTik: /snmp set enabled=yes and a read-only community. Others: SNMP v2c read-only in their web page.
5. **Add it in NetPilot** — Devices → Wireless links, switches & UPS → Add device: Wireless link, brand, site, IP, community, the other end's name, and the weakest signal you accept (default -70 dBm). Add both ends.

**Check it worked:** The link shows OK with signal, CCQ/quality and speed. You get an alert when signal gets weaker than your limit or the far end disconnects.

**Tips**

- A link that slowly gets weaker usually means a moved dish (wind) or growing trees.
- For Cambium/Mimosa add their signal OID under Extra readings.

<a id="switch"></a>
## 13. Switches

Managed switches in your cabinets. NetPilot shows how many ports are up and warns when the switch stops answering.

**You need**

- Managed switch with SNMP (MikroTik CRS/CSS, TP-Link, Ubiquiti, Ruijie…)

1. **Give it a fixed IP** — In the management network of the site.
2. **Switch on SNMP v2c read-only** — In its web page (System → SNMP), set a read-only community.
3. **Add it in NetPilot** — Wireless links, switches & UPS → Add device: Switch, site, IP, community.

**Check it worked:** It shows OK with ports up/down.

<a id="ups"></a>
## 14. UPS and batteries

Keeps the dish, MikroTik, OLT and radios on during power cuts. NetPilot warns the moment a site runs on battery and when the battery gets low.

**You need**

- Online/line-interactive UPS sized for your load (dish ~75–100 W, CCR2004 ~20 W, OLT 30–60 W, radios 5–10 W each)
- A network (SNMP) card for the UPS (APC AP9630/9631 or the UPS's own card)

1. **Size it** — Add up your equipment's watts and pick a UPS/battery bank that gives at least 2–4 hours. Solar + battery is worth it for remote sites.
2. **Connect and give the card an IP** — Plug the network card into the site switch/MikroTik, give it a fixed IP and switch on SNMP v1/v2c read-only.
3. **Add it in NetPilot** — Wireless links, switches & UPS → Add device: UPS, profile (standard UPS-MIB or APC), site, IP, community, low-battery warning %.

**Check it worked:** It shows OK with battery %, runtime and mains voltage. Unplug mains briefly: an alert 'running on battery' arrives.

**Tips**

- Test the batteries every few months: an old battery shows 100% but lasts minutes.

<a id="care"></a>
## 15. Daily care & fixing problems

What to look at each day, and what to do first when something breaks.

1. **Every morning** — Devices → All devices: anything red or amber first. Device alerts for overnight problems.
2. **Customer can't connect** — Sessions → is the login online? RADIUS log → Accept/Reject and why. Fibre: the box's signal and status. Wi-Fi: the AP's users and status.
3. **Whole site down** — Starlink: status and obstruction; site agent heartbeat; UPS on battery? Restart the dish from NetPilot before going on site.
4. **Slow internet** — Starlink latency/loss, router CPU, the wireless link signal, and whether an AP is full.
5. **Monthly** — Router upkeep → check for updates; install at a quiet hour. Look at weak links and fibre boxes with fair/weak signal.
