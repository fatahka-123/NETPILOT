"""
Seed NetPilot with roles, configuration and clearly-labelled DEMO data (is_demo=True everywhere).

    python manage.py seed_demo            # roles + config + demo data
    python manage.py seed_demo --minimal  # roles + config only (safe for production)

Demo user password comes from NETPILOT_DEMO_PASSWORD or is generated and printed once.
"""
import os
import secrets
from datetime import time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone


class Command(BaseCommand):
    help = "Seed roles, configuration and demo data"

    def add_arguments(self, parser):
        parser.add_argument("--minimal", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        from apps.core.live import live_mode

        if live_mode() and not opts.get("minimal"):
            self.stdout.write("Live system: demo data is not loaded.")
            return
        self.seed_roles()
        self.seed_config()
        if opts["minimal"]:
            self.stdout.write(self.style.SUCCESS("Roles and configuration seeded."))
            return
        env_pw = os.environ.get("NETPILOT_DEMO_PASSWORD")
        pw = env_pw or "Np-" + secrets.token_urlsafe(10)
        self.seed_demo(pw)
        if env_pw:
            # Never echo a configured password: deploy logs are readable by everyone with dashboard access.
            self.stdout.write(self.style.SUCCESS("Demo data seeded. Demo accounts use the NETPILOT_DEMO_PASSWORD value."))
        else:
            # Generated on the spot (local development); printing it is the only way to learn it.
            self.stdout.write(self.style.SUCCESS(f"Demo data seeded. Demo accounts use password: {pw}"))
        self.stdout.write("Logins: owner@demo.netpilot.co.ke, noc@…, finance@…, support@…, tech@…, sales@…, "
                          "customer@…, business@…, vendor@…, instructor@…, partner@… (all @demo.netpilot.co.ke)")

    # ------------------------------------------------------------------ roles & config
    def seed_roles(self):
        from apps.accounts.models import Role
        from apps.accounts.rbac import DEFAULT_ROLE_PERMISSIONS, ROLE_CHOICES

        for code, label in ROLE_CHOICES:
            Role.objects.update_or_create(code=code, defaults={"name": label, "permissions": DEFAULT_ROLE_PERMISSIONS[code]})

    def seed_config(self):
        from apps.core.models import CompanyProfile, DataRetentionPolicy, IntegrationConfig, SystemSetting
        from apps.support.models import SLAPolicy

        CompanyProfile.objects.get_or_create(name="NetPilot", defaults={"email": "hello@netpilot.co.ke", "phone": "+254700000000"})
        for key, cat, val, desc in [
            ("subscriptions.grace_hours", "subscriptions", 0, "Free hours after a plan ends before access stops (0 = stop at once; owner policy: no free use)"),
            ("subscriptions.reminder_hours", "subscriptions", [72, 24, 2], "Renewal reminder schedule (hours before expiry)"),
            ("subscriptions.outage_credit", "subscriptions", {"min_hours": 4, "credit_ratio": 1.0}, "Service protection policy"),
            ("network.upstream_capacity_mbps", "network", 350, "Total upstream capacity for capacity planning"),
            ("speedtest.ookla_url", "network", "", "Your Speedtest by Ookla page (Speedtest Custom), e.g. https://netpilot.speedtestcustom.com — "
             "shown inside the portals. Blank = a button that opens speedtest.net"),
            ("speedtest.server_url", "network", "", "NetPilot Speed Test server close to customers (see deploy/speedtest-server), "
             "e.g. https://speed.netpilot.co.ke. Blank = test against this NetPilot site"),
            ("speedtest.server_name", "network", "", "Name customers see for that speed test server, e.g. Nairobi"),
            ("speedtest.provider", "network", "cloudflare", "Where the NetPilot Speed Test measures to when no speed test server is set: "
             "cloudflare (nearest Cloudflare server, e.g. Nairobi — real local speeds) or netpilot (this website)"),
            ("security.session_timeout_minutes", "security", 30, "Idle session timeout for staff portals"),
            ("backup.schedule", "backup", {"database": "daily 02:00", "media": "daily 03:00", "retention_days": 30}, "Backup policy"),
        ]:
            SystemSetting.objects.get_or_create(key=key, defaults={"category": cat, "value": val, "description": desc})
        for dt, days, basis in [("payment_records", 2555, "Tax law (7 years)"), ("connection_logs", 365, "Regulatory / security"),
                                ("support_tickets", 1095, "Service quality"), ("camera_recordings", 30, "Customer-configured, max"),
                                ("ai_conversations", 180, "Service improvement"), ("audit_logs", 2555, "Accountability")]:
            DataRetentionPolicy.objects.get_or_create(data_type=dt, defaults={"retention_days": days, "legal_basis": basis})
        instructions = {
            "mikrotik": "Enable api-ssl on each router, create a restricted 'netpilot' API user, then add the router in NOC → Routers.",
            "mpesa": "Create a Daraja app, set consumer key/secret, shortcode, passkey and a long random callback token. "
                     "Callback base URL must be public HTTPS. Test in sandbox first.",
            "freeradius": "Point RADIUS_DATABASE_URL at the FreeRADIUS SQL database (radcheck/radreply/radusergroup). "
                          "Add routers as NAS clients with RADIUS_NAS_SECRET.",
            "starlink": "Run the NetPilot edge agent on the LAN beside the dish (gRPC 192.168.100.1:9200); it pushes metrics with an agent token.",
            "sms": "Africa's Talking username + API key; sender ID must be approved for live mode.",
            "whatsapp": "Meta WhatsApp Cloud API phone number ID + permanent access token; register message templates.",
            "ai": "Set AI_API_KEY (Anthropic). Without it the assistants run in labelled rule-based demo mode.",
            "email": "Configure SMTP (EMAIL_HOST etc.). Development uses the console backend.",
            "maps": "Map tiles: OpenStreetMap by default; optional Mapbox/Google key.",
            "storage": "S3-compatible bucket for media/cloud files in production (files are also encrypted by NetPilot).",
            "cctv": "Configure provider SDK/VMS gateway; camera stream URLs are encrypted at rest.",
            "smarthome": "Per-property Home Assistant URL + long-lived token (supports Matter, Zigbee, Wi-Fi).",
            "education": "Optional external course providers / LTI.", "entertainment": "Licensed partner deep links / referral programmes.",
            "conferencing": "Jitsi (default, no key) or Zoom/Meet links.", "dns_filter": "Family/security DNS resolvers used by NetPilot Home.",
        }
        for kind, label in IntegrationConfig.KIND_CHOICES:
            IntegrationConfig.objects.get_or_create(kind=kind, name="default", defaults={
                "mode": "demo", "status": "unconfigured", "setup_instructions": instructions.get(kind, "")})
        for pr, first, res in [("urgent", 30, 240), ("high", 60, 480), ("normal", 240, 1440), ("low", 480, 4320)]:
            SLAPolicy.objects.get_or_create(priority=pr, defaults={"first_response_minutes": first, "resolution_minutes": res})

    # ------------------------------------------------------------------ demo data
    def seed_demo(self, pw):
        from apps.accounts.models import Department, EmployeeProfile, User
        from apps.catalog.models import Bundle, InternetPackage, Product, Promotion
        from apps.coverage.models import CoverageZone, Lead, ServiceDemandRequest
        from apps.customers.models import CustomerEquipment, ServiceLocation
        from apps.customers.services import create_customer_for_user
        from apps.network.models import AccessPoint, AlertRule, DistributionNode, MetricSample, Router, StarlinkTerminal, UsageRecord
        from apps.payments.models import Expense, Payment, Supplier
        from apps.payments.services import fulfil_payment, new_reference
        from apps.subscriptions.models import Subscription

        D = {"is_demo": True}
        now = timezone.now()

        def user(email, role, first, last, phone):
            u, created = User.objects.get_or_create(email=email, defaults={"role": role, "first_name": first, "last_name": last,
                                                                          "phone": phone, "is_demo": True,
                                                                          "privacy_consent_at": now, "phone_verified": True})
            u.set_password(pw)
            u.role = role
            u.save()
            return u

        dom = "demo.netpilot.co.ke"
        owner = user(f"owner@{dom}", "isp_owner", "Amina", "Wanjiru", "0711000001")
        ops = user(f"ops@{dom}", "operations_manager", "Brian", "Otieno", "0711000002")
        noc = user(f"noc@{dom}", "network_admin", "Kevin", "Mutua", "0711000003")
        fin = user(f"finance@{dom}", "finance_manager", "Grace", "Achieng", "0711000004")
        sup = user(f"support@{dom}", "support_agent", "Faith", "Njeri", "0711000005")
        tech = user(f"tech@{dom}", "field_technician", "Peter", "Kamau", "0711000006")
        sales = user(f"sales@{dom}", "sales_agent", "Mercy", "Wambui", "0711000007")
        user(f"admin@{dom}", "super_admin", "System", "Admin", "0711000000").is_staff = True
        for i, (u, dept) in enumerate([(ops, "Operations"), (noc, "Network"), (fin, "Finance"), (sup, "Customer Support"),
                                        (tech, "Field Operations"), (sales, "Sales")]):
            d, _ = Department.objects.get_or_create(name=dept)
            EmployeeProfile.objects.get_or_create(user=u, defaults={"employee_number": f"EMP{100 + i}", "department": d,
                                                                    "job_title": dept, "is_on_duty": True, **D})

        # coverage & network
        zones = {}
        for name, slug, lat, lng, status in [("Kitengela Central", "kitengela", -1.4747, 36.9590, "live"),
                                             ("Syokimau", "syokimau", -1.3622, 36.9320, "live"),
                                             ("Athi River", "athi-river", -1.4560, 36.9780, "limited"),
                                             ("Isinya", "isinya", -1.6720, 36.8360, "planned")]:
            zones[slug], _ = CoverageZone.objects.get_or_create(slug=slug, defaults={"name": name, "center_lat": lat, "center_lng": lng,
                                                                                    "radius_km": 3, "status": status, "county": "Machakos/Kajiado", **D})
        core, _ = DistributionNode.objects.get_or_create(code="CORE1", defaults={"name": "Kitengela Core Site", "node_type": "core",
                                                                                 "latitude": -1.4747, "longitude": 36.9590,
                                                                                 "coverage_zone": zones["kitengela"], "status": "online", **D})
        tower, _ = DistributionNode.objects.get_or_create(code="TWR-SYK", defaults={"name": "Syokimau Tower", "node_type": "tower", "parent": core,
                                                                                    "latitude": -1.3622, "longitude": 36.9320,
                                                                                    "coverage_zone": zones["syokimau"], "status": "online", **D})
        sl, _ = StarlinkTerminal.objects.get_or_create(name="Starlink Primary (demo)", defaults={"node": core, "service_plan": "Business",
                                                                                               "kit_number": "KIT-DEMO-001", **D})
        sl2, _ = StarlinkTerminal.objects.get_or_create(name="Starlink Backup (demo)", defaults={"node": core, "is_primary_uplink": False, **D})
        gw, _ = Router.objects.get_or_create(name="KTG-CORE-CCR2004", defaults={"role": "core", "node": core, "host": "10.0.0.1",
                                                                                "uplink_terminal": sl, "model": "CCR2004-1G-12S+2XS",
                                                                                "latitude": -1.4747, "longitude": 36.9590, **D})
        dist, _ = Router.objects.get_or_create(name="SYK-DIST-RB5009", defaults={"role": "distribution", "node": tower, "parent": gw,
                                                                                 "host": "10.0.1.1", "model": "RB5009UG+S+IN",
                                                                                 "latitude": -1.3622, "longitude": 36.9320, **D})
        hs, _ = Router.objects.get_or_create(name="MALL-HOTSPOT-hAP", defaults={"role": "hotspot", "node": core, "parent": gw,
                                                                                "host": "10.0.2.1", "model": "hAP ax3", **D})
        ap1, _ = AccessPoint.objects.get_or_create(name="KTG-Sector-North", defaults={"router": gw, "node": core, "ssid": "NP-BH",
                                                                                      "latitude": -1.4700, "longitude": 36.9590,
                                                                                      "max_clients": 60, "connected_clients": 34, "status": "online",
                                                                                      "purpose": "home", "vendor": "mikrotik",
                                                                                      "radio_name": "cap-0", "ip_address": "10.0.0.21", **D})
        ap2, _ = AccessPoint.objects.get_or_create(name="SYK-Sector-East", defaults={"router": dist, "node": tower,
                                                                                     "latitude": -1.3600, "longitude": 36.9350,
                                                                                     "max_clients": 60, "connected_clients": 21, "status": "online",
                                                                                     "purpose": "home", "ip_address": "10.0.1.21", **D})
        for name, metric, th, sev in [("CPU high", "cpu", 85, "warning"), ("Router offline", "router_offline", 0, "critical"),
                                      ("Upstream latency", "latency", 120, "warning")]:
            AlertRule.objects.get_or_create(name=name, defaults={"metric": metric, "threshold": th, "severity": sev})
        # 14 days of simulated metrics so charts and forecasts have data — flagged is_simulated
        import math

        if not MetricSample.objects.filter(is_simulated=True).exists():
            batch = []
            for h in range(14 * 24):
                at = now - timedelta(hours=14 * 24 - h)
                hour = timezone.localtime(at).hour
                load = 0.35 + 0.55 * max(0, math.sin((hour - 6) / 24 * 2 * math.pi)) + h / (14 * 24) * 0.15
                for r in (gw, dist):
                    batch += [MetricSample(source_type="router", source_id=r.pk, metric="rx_bps", value=load * 220e6, is_simulated=True, recorded_at=at),
                              MetricSample(source_type="router", source_id=r.pk, metric="cpu", value=15 + load * 40, is_simulated=True, recorded_at=at)]
                batch.append(MetricSample(source_type="starlink", source_id=sl.pk, metric="latency_ms", value=38 + 10 * load, is_simulated=True, recorded_at=at))
            MetricSample.objects.bulk_create(batch)

        # catalog
        def internet(code, name, price, period, down, up, audience="residential", fup=None, featured=False, svc="pppoe", minutes=0, devices=None):
            p, _ = Product.objects.get_or_create(code=code, defaults={
                "name": name, "category": "hotspot" if svc == "hotspot" else "internet", "audience": audience, "price": price,
                "billing_period": period, "duration_minutes": minutes, "is_featured": featured,
                "description": f"Up to {down} Mbps download / {up} Mbps upload.", "features": ["Unlimited data" if not fup else f"FUP {fup} GB",
                                                                                               "M-Pesa renewal", "24/7 support"], **D})
            InternetPackage.objects.get_or_create(product=p, defaults={"download_mbps": down, "upload_mbps": up, "service_type": svc,
                                                                       "fup_threshold_gb": fup, "fup_download_mbps": 5 if fup else None,
                                                                       "fup_upload_mbps": 2 if fup else None, "max_devices": devices})
            return p
        basic = internet("home-basic-10", "Home Basic 10 Mbps", 1999, "month", 10, 5)
        plus = internet("home-plus-20", "Home Plus 20 Mbps", 2999, "month", 20, 10, featured=True)
        ultra = internet("home-ultra-50", "Home Ultra 50 Mbps", 4999, "month", 50, 20)
        internet("student-8", "Student 8 Mbps", 1499, "month", 8, 4, "student")
        internet("gamer-30", "Gamer 30 Mbps (low-latency priority)", 3999, "month", 30, 15, "gaming")
        biz = internet("biz-pro-30", "Business Pro 30 Mbps", 7999, "month", 30, 30, "business")
        internet("biz-max-100", "Business Max 100 Mbps", 17999, "month", 100, 50, "business")
        internet("inst-school-50", "School 50 Mbps", 12999, "month", 50, 25, "institutional")
        internet("daily-10", "Daily 10 Mbps", 99, "day", 10, 5, fup=10)
        internet("weekly-10", "Weekly 10 Mbps", 549, "week", 10, 5, fup=50)
        hs30 = internet("wifi-30min", "Wi-Fi 30 minutes", 10, "hour", 5, 2, "all", svc="hotspot", minutes=30, devices=1)
        hs1 = internet("wifi-1hr", "Wi-Fi 1 hour", 20, "hour", 5, 2, "all", svc="hotspot", minutes=60, devices=1)
        hs2 = internet("wifi-2hr", "Wi-Fi 2 hours", 30, "hour", 5, 2, "all", svc="hotspot", minutes=120, devices=1)
        hs3 = internet("wifi-3hr", "Wi-Fi 3 hours", 40, "hour", 5, 2, "all", svc="hotspot", minutes=180, devices=1)
        hsd = internet("wifi-day", "Wi-Fi 24 hours", 50, "day", 5, 2, "all", svc="hotspot", devices=2)
        internet("wifi-week", "Wi-Fi 7 days", 250, "week", 5, 2, "all", svc="hotspot", devices=2)
        internet("wifi-month", "Wi-Fi 30 days", 800, "month", 5, 2, "all", svc="hotspot", devices=3)
        cloud100, _ = Product.objects.get_or_create(code="cloud-100", defaults={"name": "Cloud 100 GB", "category": "cloud", "price": 299, **D})
        cctv, _ = Product.objects.get_or_create(code="secure-home-cctv", defaults={"name": "Home CCTV Package", "category": "security", "price": 1499, **D})
        academy_all, _ = Product.objects.get_or_create(code="academy-all-access", defaults={"name": "Academy All-Access", "category": "academy", "price": 499, **D})
        Product.objects.get_or_create(code="installation-standard", defaults={"name": "Standard installation", "category": "installation",
                                                                              "billing_type": "one_time", "billing_period": "once", "price": 2500, **D})
        for code, name, prods, price in [("home-cloud", "Home internet + Cloud 100 GB", [plus, cloud100], 3199),
                                         ("home-cctv", "Internet + Home CCTV", [plus, cctv], 4199),
                                         ("student-academy", "Student internet + Academy", [Product.objects.get(code="student-8"), academy_all], 1799)]:
            b, _ = Bundle.objects.get_or_create(code=code, defaults={"name": name, "price": price, **D})
            b.products.set(prods)
        Promotion.objects.get_or_create(code="KARIBU20", defaults={"name": "20% off first month", "discount_type": "percent", "value": 20,
                                                                   "starts_at": now - timedelta(days=1), "ends_at": now + timedelta(days=90),
                                                                   "new_customers_only": True, **D})

        # customers
        cust_rows = [("customer", "Jane", "Mwangi", "0722000001", "residential", plus, "kitengela", ap1),
                     ("john", "John", "Odhiambo", "0722000002", "residential", basic, "kitengela", ap1),
                     ("wanjiku", "Wanjiku", "Kariuki", "0722000003", "residential", ultra, "syokimau", ap2),
                     ("business", "Daniel", "Kiptoo", "0722000004", "business", biz, "syokimau", ap2),
                     ("halima", "Halima", "Hassan", "0722000005", "residential", basic, "kitengela", ap1)]
        customers = []
        for i, (local, first, last, phone, ctype, pkg, zone, ap) in enumerate(cust_rows):
            role = "business_customer" if ctype == "business" else "residential_customer"
            u = user(f"{local}@{dom}", role, first, last, phone)
            c = getattr(u, "customer", None) or create_customer_for_user(u, ctype, business_name="Kiptoo Hardware Ltd" if ctype == "business" else "")
            c.is_demo, c.coverage_zone, c.status = True, zones[zone], "active"
            c.save()
            if not c.locations.exists():
                ServiceLocation.objects.create(customer=c, address_line=f"House {10 + i}, {zones[zone].name}", town=zones[zone].name,
                                               coverage_zone=zones[zone], access_point=ap, latitude=zones[zone].center_lat,
                                               longitude=zones[zone].center_lng, gps_consent=True, **D)
                CustomerEquipment.objects.create(customer=c, equipment_type="cpe", make="Ubiquiti", model="LiteBeam 5AC",
                                                 serial_number=f"DEMO-CPE-{i:04d}", installed_at=now.date() - timedelta(days=120), **D)
            if not c.subscriptions.exists():
                sub = Subscription.objects.create(customer=c, package=pkg, status="pending", **D)
                pay = Payment.objects.create(customer=c, purpose="subscription", subscription=sub, product=pkg, amount=pkg.price,
                                             phone=u.phone, reference=new_reference(), status="completed", method="mpesa_stk",
                                             mpesa_receipt=f"DEMO{secrets.token_hex(3).upper()}", verified_at=now - timedelta(days=i),
                                             verification_method="demo_simulation", **D)
                fulfil_payment(pay.pk)
                for d in range(10):
                    UsageRecord.objects.create(subscription=sub, period_start=now - timedelta(days=d + 1), period_end=now - timedelta(days=d),
                                               bytes_in=int((3 + i + d % 4) * 1e9), bytes_out=int((0.5 + i * 0.1) * 1e9),
                                               session_seconds=60000, source="demo", is_simulated=True)
            customers.append(c)
        # one expired customer for churn analytics
        exp_sub = customers[4].subscriptions.first()
        Subscription.objects.filter(pk=exp_sub.pk).update(status="expired", expires_at=now - timedelta(days=6))
        type(customers[4]).objects.filter(pk=customers[4].pk).update(status="expired")  # as a real expiry leaves it

        # finance
        sup_sl, _ = Supplier.objects.get_or_create(name="Starlink (demo supplier)", defaults={"category": "upstream", **D})
        sup_eq, _ = Supplier.objects.get_or_create(name="Demo Networks Ltd", defaults={"category": "equipment", **D})
        if not Expense.objects.filter(is_demo=True).exists():
            for cat, supl, amt, desc in [("upstream", sup_sl, 26000, "Starlink business plan"), ("equipment", sup_eq, 48000, "CPE units"),
                                         ("power", None, 4500, "Generator fuel"), ("marketing", None, 8000, "Flyers & radio")]:
                Expense.objects.create(category=cat, supplier=supl, amount=amt, description=desc, expense_date=now.date() - timedelta(days=5),
                                       is_capital=cat == "equipment", recorded_by=fin, **D)

        # support
        from apps.support.services import create_work_order, open_ticket

        if not customers[1].tickets.exists():
            t = open_ticket(customer=customers[1], subject="Internet slow in the evenings", description="Speeds drop after 8pm.",
                            category="slow", author=customers[1].user)
            t.is_demo = True
            t.save()
            create_work_order(work_type="repair", title=f"Check link for {customers[1].account_number}", customer=customers[1],
                              location=customers[1].primary_location, ticket=t, technician=tech, scheduled_start=now + timedelta(days=1))
        Lead.objects.get_or_create(phone="0733000001", defaults={"name": "Ruth Chebet", "zone": zones["athi-river"], "assigned_to": sales,
                                                                 "source": "coverage_check", **D})
        ServiceDemandRequest.objects.get_or_create(phone="0733000002", defaults={"name": "Isinya Residents Assoc.", "address": "Isinya town",
                                                                                 "nearest_zone": zones["isinya"], "is_community_request": True,
                                                                                 "households_represented": 45, **D})
        self.seed_ecosystem(D, now, owner, tech, customers, hs, [hs30, hs1, hs2, hs3, hsd], pw, user, dom, academy_all, cloud100)

    def seed_ecosystem(self, D, now, owner, tech, customers, hs_router, hs_products, pw, user, dom, academy_all, cloud100):
        from apps.academy.models import Course, CourseCategory, InstructorProfile, Lesson, Question, Quiz
        from apps.ai.knowledge import index_document
        from apps.ai.models import KnowledgeDocument
        from apps.business.models import Branch, BusinessAccount, ProductivityService
        from apps.careers.models import Employer, JobListing
        from apps.cloud.models import StoragePlan
        from apps.community.models import Event, LocalBusiness, Post
        from apps.entertainment.models import CatalogItem, ContentCategory, ContentPartner
        from apps.hotspot.models import HotspotLocation
        from apps.market.models import Listing, MarketCategory, Vendor
        from apps.partners.models import Partner
        from apps.quality.models import TestServer
        from apps.rewards.models import RewardItem, RewardRule
        from apps.smartliving.models import Property, Room, SmartDevice

        # knowledge base
        for title, cat, aud, body in [
            ("How to renew with M-Pesa", "guide", "public", "Open the NetPilot portal, tap Renew, confirm your number and enter your M-Pesa PIN "
             "on the STK prompt. Your service activates automatically once Safaricom confirms payment. Paybill: use your account number "
             "as the account reference."),
            ("Internet is slow — what to check", "faq", "public", "Run a speed test near the router or with a cable. Wi-Fi range, walls and "
             "busy channels often reduce speed. Restart the router. Run diagnostics in the portal; if the network side is fine the issue is "
             "likely local Wi-Fi. Contact support with the diagnostic report attached."),
            ("No internet: router lights guide", "guide", "public", "If the WAN/Internet light is off, check the cable from the outdoor unit and "
             "its power adapter (PoE). Unplug the PoE adapter for 30 seconds. If the light stays off, request a technician."),
            ("Router setup guide", "guide", "public", "Connect the PoE LAN port to your router WAN port. Set WAN to PPPoE with the username and "
             "password shown in the portal under My Connection."),
            ("CPE alignment procedure", "procedure", "technician", "Use the AP's sector azimuth, align for best signal (-55 to -65 dBm), check "
             "CCQ > 90%, record readings in the work order and run a speed test with the customer."),
            ("MikroTik PPPoE troubleshooting", "technical", "technician", "Check /ppp active for the username, /log for authentication failures, "
             "RADIUS reachability (radius monitor), and the subscriber's profile rate-limit."),
            ("Outage escalation SOP", "sop", "staff", "If more than 10 customers in one zone report no internet, open a network incident, notify "
             "the NOC, and enable incident linking for new tickets."),
            ("Fair usage policy", "policy", "public", "Daily and weekly packages include a fair usage threshold. After it, speeds reduce to 5 Mbps "
             "until renewal. Monthly home packages are unlimited."),
        ]:
            doc, created = KnowledgeDocument.objects.get_or_create(slug=title.lower().replace(" ", "-").replace("—", "").replace(":", "")[:200],
                                                                   defaults={"title": title, "category": cat, "audience": aud, "content": body, **D})
            if created:
                index_document(doc)
        TestServer.objects.get_or_create(name="NetPilot Kitengela (on-net)", defaults={"location": "Kitengela", "base_url": "https://api.netpilot.co.ke/api/v1/quality/speedtest", **D})

        # hotspot
        partner_user = user(f"partner@{dom}", "business_partner", "Samuel", "Ndungu", "0744000001")
        partner, _ = Partner.objects.get_or_create(user=partner_user, defaults={"partner_type": "hotspot", "business_name": "Kitengela Mall (demo)",
                                                                                 "contact_name": "Samuel Ndungu", "phone": "254744000001",
                                                                                 "email": partner_user.email, "status": "active", **D})
        loc, _ = HotspotLocation.objects.get_or_create(slug="kitengela-mall", defaults={"name": "Kitengela Mall Wi-Fi (demo)", "venue_type": "mall",
                                                                                        "partner": partner, "router": hs_router, "address": "Kitengela Mall",
                                                                                        "latitude": -1.4760, "longitude": 36.9600, "status": "online",
                                                                                        "free_minutes": 15, "login_url": "http://10.5.50.1/login", **D})
        loc.packages.set(hs_products)

        # rewards
        RewardRule.objects.get_or_create(name="Points on renewals", defaults={"event": "renewal", "reward_type": "points", "value": 0,
                                                                             "points_per_100_kes": 1, "expires_after_days": 365})
        RewardRule.objects.get_or_create(name="Referral reward (referrer)", defaults={"event": "referral_qualified", "reward_type": "credit", "value": 300,
                                                                                     "expires_after_days": 90})
        RewardRule.objects.get_or_create(name="Welcome reward (referred)", defaults={"event": "referral_welcome", "reward_type": "days", "value": 3})
        RewardItem.objects.get_or_create(name="KES 200 internet credit", defaults={"reward_type": "credit", "points_cost": 200, "value": 200})
        RewardItem.objects.get_or_create(name="3 free days", defaults={"reward_type": "days", "points_cost": 250, "value": 3})
        RewardItem.objects.get_or_create(name="10% off marketplace order", defaults={"reward_type": "marketplace", "points_cost": 150, "value": 10})

        # business
        bc = customers[3]
        ba, _ = BusinessAccount.objects.get_or_create(customer=bc, defaults={"company_name": "Kiptoo Hardware Ltd", "support_tier": "priority",
                                                                             "industry": "Retail", **D})
        Branch.objects.get_or_create(business=ba, name="Syokimau HQ", defaults={"location": bc.primary_location,
                                                                                "subscription": bc.subscriptions.first(), **D})
        for name, cat, prov in [("Duka POS", "pos", "Demo POS Co."), ("Business email (5 mailboxes)", "email", "NetPilot"),
                                ("Website hosting starter", "hosting", "NetPilot"), (".co.ke domain", "domain", "NetPilot"),
                                ("Online backup 200 GB", "backup", "NetPilot Cloud")]:
            ProductivityService.objects.get_or_create(name=name, defaults={"category": cat, "provider": prov, **D})

        # academy
        instr = user(f"instructor@{dom}", "academy_instructor", "Lucy", "Mumbi", "0755000001")
        InstructorProfile.objects.get_or_create(user=instr, defaults={"status": "approved", "content_rights_confirmed": True, **D})
        cats = {}
        for n in ["Computer literacy", "Programming", "Web development", "Python", "Cybersecurity", "Cloud computing", "Networking",
                  "Digital marketing", "Graphic design", "Entrepreneurship", "AI literacy", "Business management", "Financial literacy"]:
            cats[n], _ = CourseCategory.objects.get_or_create(slug=n.lower().replace(" ", "-"), defaults={"name": n})
        c1, _ = Course.objects.get_or_create(slug="networking-fundamentals", defaults={
            "title": "Networking Fundamentals", "description": "IP addressing, routing, Wi-Fi and troubleshooting basics.",
            "category": cats["Networking"], "instructor": instr, "status": "published", "access": "free", "published_at": now, **D})
        c2, _ = Course.objects.get_or_create(slug="python-for-beginners", defaults={
            "title": "Python for Beginners", "description": "Learn Python step by step with practical exercises.",
            "category": cats["Python"], "instructor": instr, "status": "published", "access": "premium", "price": 1500, "published_at": now, **D})
        if not c1.lessons.exists():
            for i, t in enumerate(["What is a network?", "IP addresses & subnets", "Wi-Fi explained", "Troubleshooting basics"]):
                Lesson.objects.create(course=c1, title=t, order=i, lesson_type="text", content=f"Lesson content: {t}.", is_preview=i == 0, **D)
            q = Quiz.objects.create(course=c1, title="Final assessment", is_final_assessment=True, **D)
            Question.objects.create(quiz=q, text="Which device forwards packets between networks?", options=["Switch", "Router", "Hub"], correct_index=1)
            Question.objects.create(quiz=q, text="Which Wi-Fi band usually gives faster speeds at short range?", options=["2.4 GHz", "5 GHz"], correct_index=1)
        if not c2.lessons.exists():
            Lesson.objects.create(course=c2, title="Installing Python", order=0, lesson_type="text", content="Download Python…", is_preview=True, **D)
            Lesson.objects.create(course=c2, title="Variables and types", order=1, lesson_type="text", content="…", **D)

        # market
        vend_user = user(f"vendor@{dom}", "marketplace_vendor", "Ali", "Abdi", "0766000001")
        vendor, _ = Vendor.objects.get_or_create(user=vend_user, defaults={"business_name": "Demo Tech Supplies", "slug": "demo-tech-supplies",
                                                                           "phone": "254766000001", "email": vend_user.email, "status": "verified",
                                                                           "terms_accepted_at": now, **D})
        mcats = {}
        for n, kind in [("Wi-Fi routers", "product"), ("Mesh systems", "product"), ("CCTV equipment", "product"),
                        ("Smart home devices", "product"), ("Networking equipment", "product"), ("Computer equipment", "product"),
                        ("Computer repair", "service"), ("Network installation", "service"), ("CCTV installation", "service"),
                        ("Web development", "service"), ("IT support", "service"), ("Graphic design", "service"),
                        ("Digital marketing", "service"), ("Electrical services", "service"), ("Software subscriptions", "digital"),
                        ("Web hosting", "digital"), ("Digital products", "digital"), ("Business services", "service"), ("IT consulting", "service")]:
            mcats[n], _ = MarketCategory.objects.get_or_create(slug=n.lower().replace(" ", "-"), defaults={"name": n, "kind": kind})
        for name, cat, price, stock, ltype in [("TP-Link Archer AX23 Wi-Fi 6 router", "Wi-Fi routers", 7500, 12, "product"),
                                               ("Deco M4 mesh (2-pack)", "Mesh systems", 11500, 5, "product"),
                                               ("Home network setup visit", "Network installation", 2000, None, "service")]:
            Listing.objects.get_or_create(slug=name.lower().replace(" ", "-")[:200], defaults={
                "vendor": vendor, "category": mcats[cat], "name": name, "description": f"{name} — demo listing.", "price": price,
                "stock": stock, "listing_type": ltype, "status": "approved", **D})

        # community
        Post.objects.get_or_create(title="Welcome to NetPilot Community", defaults={"author": owner, "kind": "announcement", "is_official": True,
                                                                                   "body": "Share local news, events and offers with your neighbours.", **D})
        Event.objects.get_or_create(title="Free digital skills workshop", defaults={"organiser": owner, "description": "Intro to online safety.",
                                                                                   "venue": "Kitengela Social Hall", "starts_at": now + timedelta(days=10),
                                                                                   "capacity": 60, **D})
        LocalBusiness.objects.get_or_create(slug="mama-mboga-fresh", defaults={"owner": customers[0].user, "name": "Mama Mboga Fresh (demo)",
                                                                               "category": "Groceries", "is_verified": True, **D})

        # careers
        emp_user = customers[3].user
        emp, _ = Employer.objects.get_or_create(user=emp_user, defaults={"company_name": "Kiptoo Hardware Ltd", "slug": "kiptoo-hardware",
                                                                         "status": "verified", "verified_at": now, **D})
        JobListing.objects.get_or_create(title="Shop assistant (demo)", employer=emp, defaults={
            "job_type": "full_time", "location": "Syokimau", "description": "Customer service and stock management.",
            "skills": ["customer service", "inventory"], "status": "published", **D})

        # entertainment (fictional partner, clearly labelled demo)
        p, _ = ContentPartner.objects.get_or_create(slug="demo-stream", defaults={"name": "DemoStream (fictional partner)", "partner_type": "streaming",
                                                                                  "website": "https://example.com", "license_reference": "DEMO-ONLY", **D})
        cat, _ = ContentCategory.objects.get_or_create(slug="family", defaults={"name": "Family", "kind": "family"})
        item, _ = CatalogItem.objects.get_or_create(title="Sample Family Film (demo)", partner=p, defaults={
            "item_type": "movie", "deep_link": "https://example.com/watch/demo", "is_family_friendly": True, "is_featured": True, **D})
        item.categories.add(cat)

        # cloud
        StoragePlan.objects.get_or_create(name="Free", defaults={"quota_gb": 5, "is_free_tier": True})
        StoragePlan.objects.get_or_create(name="Cloud 100 GB", defaults={"quota_gb": 100, "product": cloud100, "max_file_mb": 200})
        StoragePlan.objects.get_or_create(name="Business 1 TB", defaults={"quota_gb": 1024, "team_features": True, "max_file_mb": 500})

        # smart living
        prop, _ = Property.objects.get_or_create(owner=customers[0].user, name="Jane's Home (demo hub)", defaults={**D})
        if not prop.rooms.exists():
            living = Room.objects.create(property=prop, name="Living room")
            door = Room.objects.create(property=prop, name="Entrance")
            SmartDevice.objects.create(property=prop, room=living, name="Ceiling light", device_type="light", state={"on": False})
            SmartDevice.objects.create(property=prop, room=living, name="TV plug", device_type="plug", state={"on": True})
            SmartDevice.objects.create(property=prop, room=door, name="Front door sensor", device_type="sensor_door", battery_percent=78)
