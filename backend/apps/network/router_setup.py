"""RouterOS setup script for a site router: Starlink in -> MikroTik -> home customers (PPPoE) and guests (hotspot).

Everything the chain needs to carry internet from the dish to a customer's phone, and nothing more:
  1. WAN from Starlink (DHCP, bypass mode) and NAT, with the router itself closed to the internet.
  2. A private WireGuard tunnel to the NetPilot RADIUS server. Starlink uses shared, changing addresses (CGNAT), so
     RADIUS traffic goes through the tunnel, where the router always has the same address.
  3. RADIUS for PPPoE (home) and hotspot (guests), with accounting every 5 minutes and disconnect requests accepted.
  4. A PPPoE server for home customers. Speeds, time and data limits come from RADIUS per customer.
No passwords are included: values in <ANGLE BRACKETS> are typed on the router.
"""
from django.conf import settings


def tunnel_address(router):
    """Each router gets a fixed address in the RADIUS tunnel network (10.88.0.0/24); the server is 10.88.0.1."""
    return f"10.88.0.{10 + (router.pk % 240)}"


def core_router_script(router):
    ident = router.identity or f"netpilot-{router.pk}"
    me = tunnel_address(router)
    from .radius_server import server_address, server_wg_key

    radius_endpoint = server_address() or "<RADIUS-SERVER-PUBLIC-IP>"
    server_key = server_wg_key() or "<RADIUS-SERVER-PUBLIC-KEY>"
    netpilot_host = settings.PUBLIC_SITE_URL.split("://", 1)[-1].split("/")[0].split(":")[0] or "<NETPILOT-ADDRESS>"
    lines = [
        f"# NetPilot site router — {router.name} (NetPilot router #{router.pk})",
        "# Paste into Winbox → New Terminal. Replace every <ANGLE BRACKET> value first. Safe to read top to bottom.",
        "# Ports: ether1 = Starlink (router in bypass mode), ether2-ether5 = customer side (CPEs / access points).",
        "",
        "# 0. Name. RADIUS uses it to know which router a login comes from.",
        f"/system identity set name={ident}",
        "",
        "# 1. Internet from Starlink, shared to customers (NAT). The router itself is closed to the internet.",
        "/ip dhcp-client add interface=ether1 disabled=no comment=\"NetPilot: Starlink WAN\"",
        "/ip firewall nat add chain=srcnat out-interface=ether1 action=masquerade comment=\"NetPilot: share Starlink\"",
        "/ip firewall filter add chain=input connection-state=established,related action=accept comment=\"NetPilot\"",
        "/ip firewall filter add chain=input protocol=udp dst-port=13231 in-interface=ether1 action=accept comment=\"NetPilot: tunnel\"",
        "/ip firewall filter add chain=input in-interface=ether1 action=drop comment=\"NetPilot: router closed to the internet\"",
        "",
        "# 2. Private tunnel to the NetPilot RADIUS server (works behind Starlink's shared addresses).",
        "/interface wireguard add name=wg-netpilot listen-port=13231 comment=\"NetPilot RADIUS tunnel\"",
        f"/ip address add address={me}/24 interface=wg-netpilot",
        f"/interface wireguard peers add interface=wg-netpilot public-key=\"{server_key}\" endpoint-address={radius_endpoint} "
        "endpoint-port=51820 allowed-address=10.88.0.1/32 persistent-keepalive=25s comment=\"NetPilot RADIUS\"",
        "# Then copy this router's public key (/interface wireguard print) into NetPilot → Devices → RADIUS server,",
        f"# so the server lets {me} in.",
        "",
        "# 3. RADIUS: NetPilot decides who may connect, at what speed, for how long and how much data.",
        f"/radius add service=ppp,hotspot address=10.88.0.1 src-address={me} secret=\"<RADIUS-SHARED-SECRET>\" timeout=3s "
        "comment=NetPilot",
        "/radius incoming set accept=yes port=3799",
        "/ppp aaa set use-radius=yes accounting=yes interim-update=5m",
        "",
        "# 4. Home customers (PPPoE) on the customer-side ports.",
        "/interface bridge add name=bridge-customers comment=\"NetPilot customers\"",
        *[f"/interface bridge port add bridge=bridge-customers interface=ether{n}" for n in (2, 3, 4, 5)],
        "/ip pool add name=pppoe-pool ranges=100.64.10.2-100.64.13.254",
        "/ppp profile add name=netpilot-pppoe local-address=100.64.10.1 remote-address=pppoe-pool dns-server=1.1.1.1,8.8.8.8 "
        "only-one=yes change-tcp-mss=yes comment=\"Speeds come from RADIUS per customer\"",
        "/interface pppoe-server server add service-name=NetPilot interface=bridge-customers default-profile=netpilot-pppoe "
        "authentication=pap,chap,mschap2 one-session-per-host=yes disabled=no",
        "",
        "# 5. Customer routers that set themselves up: their temporary setup login (from RADIUS, profile np-setup)",
        "#    can reach only NetPilot (and DNS) at 2 Mbps — no internet until the customer's own login is in place.",
        "/ppp profile add name=np-setup local-address=100.64.10.1 remote-address=pppoe-pool dns-server=1.1.1.1 "
        "address-list=np-setup only-one=yes rate-limit=2M/2M comment=\"NetPilot: router setup only\"",
        f"/ip firewall address-list add list=np-server address={netpilot_host} comment=\"NetPilot server\"",
        "/ip firewall filter add chain=forward src-address-list=np-setup protocol=udp dst-port=53 action=accept "
        "comment=\"NetPilot setup: DNS\"",
        "/ip firewall filter add chain=forward src-address-list=np-setup dst-address-list=np-server protocol=tcp "
        "dst-port=443 action=accept comment=\"NetPilot setup: reach NetPilot only\"",
        "/ip firewall filter add chain=forward src-address-list=np-setup action=drop comment=\"NetPilot setup: nothing else\"",
        "",
        "# 6. A limited API user so NetPilot can read health and disconnect sessions (never the admin account).",
        "/user group add name=netpilot policy=read,write,api,!ftp,!ssh,!telnet,!winbox,!web,!password,!policy,!reboot,!sensitive",
        "/user add name=netpilot group=netpilot password=\"<CHOOSE-A-STRONG-PASSWORD>\"",
        "/ip service set api disabled=yes",
        "/ip service set api-ssl disabled=no address=10.88.0.0/24",
        "",
        *lockdown_lines(),
        "",
        "# 9. Check: /ping 10.88.0.1   (tunnel up)   then connect a test customer and look in NetPilot → Network health.",
    ]
    return "\n".join(lines) + "\n"


def lockdown_lines():
    """Close the router to customers. Customers — paid or not, PPPoE or Wi-Fi — can never reach the router's own admin
    (Winbox, web, SSH, API), MAC-Winbox, or proxy/SOCKS that would let them through without paying. Safe to paste more
    than once, and it can't lock the owner out: devices in the np-admin list (and the NetPilot tunnel) keep access."""
    admin_ports = "21,22,23,8291,8728,8729,2000"
    return [
        "# 8. Lock the router to customers (safe to paste again). Customers — paid or not — can't reach the router's admin,",
        "#    and nothing on the router lets them through without paying. YOUR devices keep access: put the address of the",
        "#    computer you manage from in np-admin first, e.g. /ip firewall address-list add list=np-admin address=192.168.88.10",
        ":if ([:len [/interface list find name=np-customers]] = 0) do={ /interface list add name=np-customers comment=\"NetPilot: customers (PPPoE)\" }",
        ":if ([:len [/interface list find name=np-manage]] = 0) do={ /interface list add name=np-manage comment=\"NetPilot: where you manage the router from\" }",
        ":foreach p in=[/ppp profile find] do={ :if ([/ppp profile get $p interface-list] = \"\") do={ /ppp profile set $p interface-list=np-customers } }",
        "# Old, unencrypted ways in: off. (Winbox and the secure API stay.)",
        "/ip service set telnet disabled=yes",
        "/ip service set ftp disabled=yes",
        "/ip service set api disabled=yes",
        "# Nothing on the router may relay customers to the internet on its own.",
        "/ip proxy set enabled=no",
        "/ip socks set enabled=no",
        "/tool bandwidth-server set enabled=no",
        "/ip upnp set enabled=no",
        "# The router's admin, from customers: closed. (Your np-admin devices and the NetPilot tunnel are exempt.)",
        ":if ([:len [/ip firewall filter find comment=\"NetPilot lock: PPPoE customers can't reach the router\"]] = 0) do={ "
        "/ip firewall filter add chain=input in-interface-list=np-customers src-address-list=!np-admin protocol=tcp "
        f"dst-port={admin_ports},80,443 action=drop comment=\"NetPilot lock: PPPoE customers can't reach the router\" }}",
        ":if ([:len [/ip firewall filter find comment=\"NetPilot lock: Wi-Fi users can't reach the router admin\"]] = 0) do={ "
        f"/ip firewall filter add chain=input hotspot=from-client src-address-list=!np-admin protocol=tcp dst-port={admin_ports} "
        "action=drop comment=\"NetPilot lock: Wi-Fi users can't reach the router admin\" }",
        ":if ([:len [/ip firewall filter find comment=\"NetPilot lock: no Winbox discovery from customers\"]] = 0) do={ "
        "/ip firewall filter add chain=input in-interface-list=np-customers protocol=udp dst-port=5678,20561 action=drop "
        "comment=\"NetPilot lock: no Winbox discovery from customers\" }",
        "# Put the three lock rules at the very top, above any rule that accepts traffic:",
        ":foreach r in=[/ip firewall filter find comment~\"^NetPilot lock\"] do={ :do { /ip firewall filter move $r destination=0 } on-error={} }",
        "# MAC-Winbox works without any IP address, so limit it to your admin port once you've added one to np-manage:",
        "#    /interface list member add list=np-manage interface=ether5     (the port your laptop plugs into)",
        ":if ([:len [/interface list member find list=np-manage]] > 0) do={ /tool mac-server set allowed-interface-list=np-manage; "
        "/tool mac-server mac-winbox set allowed-interface-list=np-manage; /ip neighbor discovery-settings set discover-interface-list=np-manage }",
        "# Finally: make sure the router's own admin password is long and unique (System → Password). NetPilot never uses it.",
    ]


def ap_lines(router):
    """Customers can't open the access points' own admin pages either (APs NetPilot knows on this router)."""
    ips = [ip for ip in router.access_points.exclude(ip_address__isnull=True).values_list("ip_address", flat=True)] if router.pk else []
    if not ips:
        return ["# Access points: none with an address in NetPilot for this router yet. Add them in Devices → Access points and",
                "# download this script again to close their admin pages to customers too."]
    out = ["# Access points: customers can't open their admin pages (routed traffic; also give every AP its own password,",
           "# and put AP management on its own VLAN if customers share the AP's network)."]
    for ip in ips:
        out.append(f":if ([:len [/ip firewall address-list find list=np-aps address={ip}]] = 0) do={{ /ip firewall address-list add list=np-aps address={ip} comment=NetPilot }}")
    out += [
        ":if ([:len [/ip firewall filter find comment=\"NetPilot lock: customers can't reach the access points\"]] = 0) do={ "
        "/ip firewall filter add chain=forward dst-address-list=np-aps src-address-list=!np-admin in-interface-list=np-customers "
        "action=drop comment=\"NetPilot lock: customers can't reach the access points\" }",
        ":if ([:len [/ip firewall filter find comment=\"NetPilot lock: Wi-Fi users can't reach the access points\"]] = 0) do={ "
        "/ip firewall filter add chain=forward dst-address-list=np-aps src-address-list=!np-admin hotspot=from-client "
        "action=drop comment=\"NetPilot lock: Wi-Fi users can't reach the access points\" }",
        ":foreach r in=[/ip firewall filter find comment~\"^NetPilot lock\"] do={ :do { /ip firewall filter move $r destination=0 } on-error={} }",
    ]
    return out


def lockdown_script(router):
    return "\n".join([f"# NetPilot security lock-down — {router.name} (NetPilot router #{router.pk})",
                      "# Paste into Winbox → New Terminal. Read the notes first; it changes nothing customers need.", "",
                      *lockdown_lines(), "", *ap_lines(router)]) + "\n"
