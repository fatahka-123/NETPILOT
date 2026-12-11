"""
Role-based access control for all NetPilot portals.

Permission codes are "<module>.<action>". Wildcards ("network.*", "*") are allowed.
Customer-type roles hold no staff codes — they reach their own records through
ownership scoping (see apps.core.api.NetPilotViewSet.owner_field).
Defaults below are seeded into the Role table and can be edited by a Super
Administrator; every change is audited.
"""
from fnmatch import fnmatch

ROLE_CHOICES = [
    ("super_admin", "Super Administrator"),
    ("isp_owner", "ISP Owner"),
    ("operations_manager", "Operations Manager"),
    ("network_admin", "Network Administrator"),
    ("finance_manager", "Finance Manager"),
    ("support_agent", "Customer Support Agent"),
    ("field_technician", "Field Technician"),
    ("sales_agent", "Sales Agent"),
    ("cashier", "Cashier"),
    ("accountant", "Accountant"),
    ("business_partner", "Business Partner"),
    ("residential_customer", "Residential Customer"),
    ("business_customer", "Business Customer"),
    ("institutional_customer", "School or Institutional Customer"),
    ("hotspot_customer", "Public Hotspot Customer"),
    ("marketplace_vendor", "Marketplace Vendor"),
    ("academy_instructor", "Academy Instructor"),
    ("academy_student", "Academy Student"),
]

STAFF_ROLES = {
    "super_admin", "isp_owner", "operations_manager", "network_admin",
    "finance_manager", "support_agent", "field_technician", "sales_agent", "cashier", "accountant",
}
CUSTOMER_ROLES = {"residential_customer", "business_customer", "institutional_customer", "hotspot_customer"}

# Every permission code in the system, with a human description (used by the
# permissions-matrix screen and docs/RBAC.md).
PERMISSIONS = {
    "dashboard.view": "View executive dashboard",
    "customers.view": "View customer records",
    "customers.create": "Register customers / leads",
    "customers.manage": "Edit, activate, suspend customers",
    "customers.verify": "Verify customer identity documents",
    "customers.export": "Export / import customer data",
    "catalog.view": "View product catalog & packages",
    "catalog.manage": "Create and price packages, bundles, promotions",
    "subscriptions.view": "View subscriptions",
    "subscriptions.manage": "Activate, suspend, change subscriptions",
    "network.view": "View network status and metrics",
    "network.manage": "Register routers, APs, nodes; manage incidents",
    "network.change": "Push configuration changes to network equipment",
    "network.provision": "Provision / suspend subscriber access on routers",
    "payments.view": "View payment transactions",
    "payments.manage": "Initiate payments, reconcile transactions",
    "finance.view": "View financial reports",
    "finance.vouchers": "Release Wi-Fi voucher batches (printed codes for cash sales)",
    "finance.manage": "Manage expenses, suppliers, invoices",
    "expenses.manage": "Record and edit business expenses (nothing that touches customers' service)",
    "finance.adjust": "Refunds, balance and credit adjustments",
    "staff.view": "View employees",
    "staff.manage": "Create employees, shifts, departments",
    "permissions.manage": "Change roles and permissions",
    "support.view": "View support tickets",
    "support.manage": "Respond to and resolve tickets",
    "support.assign": "Assign and escalate tickets",
    "fieldops.view": "View work orders and installations",
    "fieldops.manage": "Schedule installations, assign technicians",
    "notifications.manage": "Edit templates, send broadcasts",
    "settings.manage": "Change system settings and branding",
    "integrations.view": "View integration status",
    "integrations.manage": "Configure integrations and credentials",
    "audit.view": "View audit trail",
    "reports.view": "Generate and export reports",
    "ai.use_staff": "Use staff AI assistants",
    "ai.network": "Use AI network analysis",
    "ai.business": "Use AI business analytics",
    "ai.approve": "Approve AI-proposed high-impact actions",
    "ai.manage": "Manage AI knowledge base",
    "quality.view": "View network-wide quality data",
    "coverage.view": "View coverage and infrastructure maps",
    "coverage.manage": "Manage coverage zones, surveys, expansion",
    "sales.manage": "Manage leads and sales pipeline",
    "hotspot.view": "View hotspot locations and sessions",
    "hotspot.manage": "Manage hotspots, vouchers, packages",
    "hotspot.partner": "Hotspot partner portal",
    "rewards.view": "View loyalty data",
    "rewards.manage": "Configure campaigns and approve rewards",
    "partners.view": "View partners / resellers",
    "partners.manage": "Manage partners, commissions, settlements",
    "partners.portal": "Use partner/reseller portal",
    "business.manage": "Manage business customer accounts",
    "secure.manage": "Manage security services and installations",
    "home.manage": "Manage home Wi-Fi services for customers",
    "academy.manage": "Administer Academy (approve instructors, courses)",
    "academy.teach": "Create and teach courses",
    "market.manage": "Administer marketplace",
    "market.sell": "Sell on marketplace (vendor)",
    "community.moderate": "Moderate community content",
    "careers.moderate": "Moderate jobs, verify employers",
    "entertainment.manage": "Manage entertainment partners and catalog",
    "cloud.manage": "Administer cloud storage service",
    "smartliving.manage": "Administer smart living services",
}

DEFAULT_ROLE_PERMISSIONS = {
    "super_admin": ["*"],
    "isp_owner": ["*"],
    "operations_manager": [
        "dashboard.view", "customers.*", "catalog.*", "subscriptions.*", "network.view", "network.manage",
        "payments.view", "finance.view", "expenses.manage", "staff.view", "staff.manage", "support.*", "fieldops.*",
        "notifications.manage", "integrations.view", "audit.view", "reports.view", "ai.use_staff",
        "ai.business", "ai.network", "quality.view", "coverage.*", "sales.manage", "hotspot.*",
        "rewards.*", "partners.view", "business.manage", "secure.manage", "home.manage",
        "academy.manage", "market.manage", "community.moderate", "careers.moderate",
        "entertainment.manage", "cloud.manage", "smartliving.manage",
    ],
    "network_admin": [
        "dashboard.view", "network.*", "hotspot.*", "quality.view", "coverage.view", "coverage.manage",
        "customers.view", "subscriptions.view", "fieldops.*", "support.view", "integrations.view",
        "ai.use_staff", "ai.network", "ai.approve", "reports.view", "home.manage", "secure.manage",
    ],
    "finance_manager": [
        "dashboard.view", "payments.*", "finance.*", "expenses.manage", "customers.view", "subscriptions.view",
        "reports.view", "rewards.view", "partners.view", "partners.manage", "ai.use_staff", "ai.business",
        "audit.view", "catalog.view",
    ],
    "support_agent": [
        "customers.view", "customers.create", "subscriptions.view", "support.view", "support.manage",
        "payments.view", "network.view", "fieldops.view", "quality.view", "coverage.view",
        "catalog.view", "ai.use_staff", "hotspot.view", "rewards.view", "home.manage",
    ],
    "field_technician": [
        # Customer data reaches technicians only via their assigned work orders.
        "fieldops.view", "network.view", "ai.use_staff", "coverage.view",
    ],
    "sales_agent": [
        "customers.create", "catalog.view", "coverage.view", "coverage.manage", "sales.manage",
        "partners.view",
    ],
    # Front-desk: sees customers, prints and hands out vouchers already released, looks up payments. Can't
    # release vouchers, record or adjust money, or change routers — so a cashier can't give free internet.
    "cashier": [
        "dashboard.view", "customers.view", "subscriptions.view", "hotspot.view", "payments.view", "catalog.view",
    ],
    # Books only: payments, reports and expenses — read and record expenses, nothing that turns internet on.
    "accountant": [
        "dashboard.view", "payments.view", "finance.view", "reports.view", "expenses.manage", "audit.view", "catalog.view",
    ],
    "business_partner": ["partners.portal", "hotspot.partner"],
    "residential_customer": [],
    "business_customer": [],
    "institutional_customer": [],
    "hotspot_customer": [],
    "marketplace_vendor": ["market.sell"],
    "academy_instructor": ["academy.teach"],
    "academy_student": [],
}

# Actions that always require a second human approval when proposed by the AI.
HIGH_IMPACT_ACTIONS = {"network.change", "finance.adjust", "permissions.manage", "network.provision.bulk"}


def matches(granted, code):
    return any(g == "*" or g == code or fnmatch(code, g) for g in granted)
