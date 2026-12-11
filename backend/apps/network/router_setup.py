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
        "# 7. Check: /ping 10.88.0.1   (tunnel up)   then connect a test customer and look in NetPilot → Network health.",
    ]
    return "\n".join(lines) + "\n"
