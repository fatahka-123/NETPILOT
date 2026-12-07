"""Where NetPilot's M-Pesa (Daraja) settings come from — one answer for every part of the system.

* Each ISP (tenant) may have its own configuration; otherwise the platform default applies.
* Sandbox and live keep completely separate credential sets. The active environment decides which set is used, and
  every payment records the environment it ran in, so later checks always use that same environment's keys.
* Values saved on the M-Pesa settings page win; then the server environment (MPESA_SANDBOX_* / MPESA_LIVE_*; the
  older unprefixed MPESA_* names apply only to the environment named by MPESA_ENVIRONMENT).
* Secrets are stored encrypted (IntegrationConfig.secrets) and are never sent to a browser.
"""
from django.conf import settings

from apps.core.models import IntegrationConfig

ENVIRONMENTS = ("sandbox", "live")
MODES = ("disabled", "demo", "sandbox", "live")
SECRET_FIELDS = ("consumer_key", "consumer_secret", "passkey", "security_credential")
ENV_FIELDS = ("shortcode", "store_number", "transaction_type", "initiator_name")
TYPES = {"CustomerPayBillOnline": "Paybill", "CustomerBuyGoodsOnline": "Till (Buy Goods)"}
SANDBOX = {"shortcode": "174379", "passkey": "bfb279f9aa9bdbcf158e97dd71a467cd2e0c893059b10f78e6b72ada1ed2c919",
           "test_phone": "254708374149"}  # Safaricom's published sandbox test values (public, not secrets)
REQUIRED = ("shortcode", "consumer_key", "consumer_secret", "passkey")


def derived_callback_token(cfg=None):
    """A stable secret for the callback URL, derived from the server's secret key (and the ISP), used when none was
    saved. It survives restarts on hosts that reset the database, so confirmations sent before a restart still match,
    and it is hex — it can never contain words Safaricom blocks in registered URLs."""
    import hashlib
    import hmac

    # ":2": rotated on 7 Dec 2026 after the web server log showed the old code (logs now hide it).
    scope = f"netpilot-mpesa-callback:2:{getattr(cfg, 'tenant_id', None) or 'platform'}"
    return hmac.new(settings.SECRET_KEY.encode(), scope.encode(), hashlib.sha256).hexdigest()


def get_config(tenant=None, create=False):
    """The tenant's own configuration if it has one, else the platform default."""
    qs = IntegrationConfig.objects.filter(kind="mpesa")
    cfg = qs.filter(tenant=tenant).order_by("-updated_at").first() if tenant is not None else None
    cfg = cfg or qs.filter(tenant__isnull=True).order_by("-updated_at").first()
    if create and (cfg is None or (tenant is not None and cfg.tenant_id != getattr(tenant, "pk", tenant))):
        cfg = IntegrationConfig.objects.create(kind="mpesa", tenant=tenant, mode="demo",
                                               name="M-Pesa Daraja" if tenant is None else f"M-Pesa Daraja · {tenant.pk}")
    return cfg


def _parts(cfg):
    """(config, secrets) in the per-environment shape, upgrading settings saved by earlier versions."""
    conf = dict((cfg.config if cfg else None) or {})
    sec = dict(cfg.secrets if cfg else {})
    envs = conf.get("environments") or {}
    senvs = {e: dict(sec.get(e) or {}) for e in ENVIRONMENTS}
    flat = {k: conf.get(k) for k in ("shortcode", "store_number", "transaction_type", "initiator_name") if conf.get(k)}
    flat_sec = {k: sec.get(k) for k in SECRET_FIELDS if sec.get(k)}
    if (flat or flat_sec) and not any(envs.values()) and not any(senvs.values()):
        target = cfg.mode if cfg and cfg.mode in ENVIRONMENTS else "live"
        envs = {target: flat}
        senvs[target] = flat_sec
    return conf, {e: dict(envs.get(e) or {}) for e in ENVIRONMENTS}, senvs, sec


def is_untouched(cfg):
    return cfg is not None and not cfg.config and not cfg._secrets and cfg.status == "unconfigured"


def active_environment(cfg=None, tenant=None):
    """disabled / demo / sandbox / live.

    An environment an admin explicitly chose on the M-Pesa settings page wins. Otherwise the server setting
    (MPESA_ENVIRONMENT) applies, so a status written by a failed test or a health check can never quietly
    switch payments to a different environment."""
    cfg = cfg if cfg is not None else get_config(tenant)
    env_mode = settings.MPESA.get("MODE") or ""
    if cfg is not None and (cfg.config or {}).get("mode_chosen") and cfg.mode in MODES:
        return cfg.mode
    if env_mode in MODES:
        return env_mode
    return cfg.mode if cfg is not None and cfg.mode in MODES else "demo"


def environment_source(cfg=None, tenant=None):
    cfg = cfg if cfg is not None else get_config(tenant)
    if cfg is not None and (cfg.config or {}).get("mode_chosen"):
        return "settings page"
    return "server settings" if settings.MPESA.get("MODE") in MODES else "default"


def resolve(environment, cfg=None, tenant=None):
    """Everything needed to call Daraja in one environment, plus shared settings."""
    cfg = cfg if cfg is not None else get_config(tenant)
    conf, envs, senvs, sec = _parts(cfg)
    legacy = settings.MPESA
    per_env = getattr(settings, "MPESA_ENVIRONMENTS", {}).get(environment, {})
    legacy_applies = environment in ENVIRONMENTS and (legacy.get("MODE") == environment)
    out = {}
    for f in ENV_FIELDS:
        out[f] = (envs.get(environment, {}).get(f) or per_env.get(f.upper(), "")
                  or (legacy.get(f.upper(), "") if legacy_applies else ""))
    for f in SECRET_FIELDS:
        out[f] = (senvs.get(environment, {}).get(f) or per_env.get(f.upper(), "")
                  or (legacy.get(f.upper(), "") if legacy_applies else ""))
    if environment == "sandbox":  # Safaricom's public sandbox test Paybill works without saving anything
        out["shortcode"] = out["shortcode"] or SANDBOX["shortcode"]
        if out["shortcode"] == SANDBOX["shortcode"]:
            out["passkey"] = out["passkey"] or SANDBOX["passkey"]
    out["transaction_type"] = out["transaction_type"] or legacy.get("TRANSACTION_TYPE") or "CustomerPayBillOnline"
    out.update(
        callback_base_url=(conf.get("callback_base_url") or legacy.get("CALLBACK_BASE_URL") or settings.PUBLIC_SITE_URL).rstrip("/"),
        callback_token=sec.get("callback_token") or legacy.get("CALLBACK_TOKEN", "") or derived_callback_token(cfg),
        account_name=conf.get("account_name") or legacy.get("ACCOUNT_NAME", ""),
        account_reference=conf.get("account_reference") or legacy.get("ACCOUNT_REFERENCE") or "account_number",
        transaction_description=conf.get("transaction_description") or legacy.get("TRANSACTION_DESCRIPTION") or "NetPilot",
        timeout_minutes=int(conf.get("timeout_minutes") or legacy.get("TIMEOUT_MINUTES") or 3),
        currency="KES",
    )
    return out


def missing_for(environment, cfg=None, tenant=None):
    if environment not in ENVIRONMENTS:
        return []
    r = resolve(environment, cfg, tenant)
    return [f for f in REQUIRED if not r.get(f)]


def business_number(cfg=None, tenant=None):
    """The Paybill/Till customers pay to in the active environment ('' in demo/disabled unless one is saved)."""
    cfg = cfg if cfg is not None else get_config(tenant)
    env = active_environment(cfg)
    if env in ENVIRONMENTS:
        return resolve(env, cfg)["shortcode"]
    conf, envs, _, _ = _parts(cfg)
    return envs["live"].get("shortcode") or envs["sandbox"].get("shortcode") or settings.MPESA.get("SHORTCODE", "")


def config_for_callback_token(token):
    """Which configuration issued this callback URL (constant-time compare against every configured token)."""
    import hmac

    found = None
    for cfg in IntegrationConfig.objects.filter(kind="mpesa"):
        t = cfg.secrets.get("callback_token")
        if t and hmac.compare_digest(str(token), str(t)):
            found = cfg
    if found is None and settings.MPESA.get("CALLBACK_TOKEN") and hmac.compare_digest(str(token), str(settings.MPESA["CALLBACK_TOKEN"])):
        found = get_config() or IntegrationConfig(kind="mpesa", name="environment")
    if found is None:  # the derived (unsaved) token of any configuration, or of the platform default
        for cfg in list(IntegrationConfig.objects.filter(kind="mpesa")) + [None]:
            if hmac.compare_digest(str(token), derived_callback_token(cfg)):
                found = cfg or get_config() or IntegrationConfig(kind="mpesa", name="derived")
                break
    return found
