"""Connectivity checks run from the integration management dashboard."""


def run_check(cfg):
    if cfg.mode == "disabled":
        raise RuntimeError("Integration is disabled")
    if cfg.mode == "demo":
        return {"mode": "demo", "detail": "Demo mode — no external system contacted. Results are simulated."}
    if cfg.kind == "mpesa":
        from apps.payments.mpesa import DarajaClient

        DarajaClient.from_config(cfg).access_token()
        return {"detail": "OAuth token obtained from Safaricom Daraja"}
    if cfg.kind == "mikrotik":
        from apps.network.mikrotik import client_for_config

        return {"identity": client_for_config(cfg).identity()}
    if cfg.kind == "sms":
        from apps.notifications.providers import sms_balance

        return {"balance": sms_balance(cfg)}
    raise RuntimeError(f"No automated connectivity test for {cfg.kind}; verify manually using the setup instructions.")
