"""Sandbox only: does Safaricom's payment confirmation actually reach this server?

Sends a KES 1 prompt to Safaricom's own sandbox test number (not a real phone, no real money), then waits for
Safaricom's confirmation message. The result goes to the log, and an operations alert is raised if it never arrives,
because then every customer would be left waiting after paying."""
import time

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Check that Safaricom's sandbox confirmations reach NetPilot"

    def add_arguments(self, parser):
        parser.add_argument("--wait", type=int, default=300)

    def handle(self, *args, wait=300, **kw):
        import logging

        from apps.core.operations import _alert
        from apps.payments.models import PaymentCallback
        from apps.payments.mpesa import DarajaClient
        from apps.payments.mpesa_config import SANDBOX, active_environment, get_config

        log = logging.getLogger("netpilot.mpesa")
        cfg = get_config()
        if active_environment(cfg) != "sandbox":
            self.stdout.write("M-Pesa self-test: only runs in sandbox mode.")
            return
        try:
            client = DarajaClient.from_settings(cfg=cfg, environment="sandbox")
            r = client.stk_push(phone=SANDBOX["test_phone"], amount=1, reference="SELFTEST", description="Self test")
        except Exception as exc:  # noqa: BLE001
            log.warning("M-Pesa self-test: Safaricom refused the test prompt: %s", exc)
            return
        checkout = r.get("CheckoutRequestID")
        log.info("M-Pesa self-test: prompt accepted (%s); waiting up to %ss for Safaricom's confirmation at %s",
                 checkout, wait, client.callback_base)
        start = time.time()
        while time.time() - start < wait:
            if PaymentCallback.objects.filter(kind="stk", payload__Body__stkCallback__CheckoutRequestID=checkout).exists():
                log.info("M-Pesa self-test: Safaricom's confirmation reached NetPilot after %ss", int(time.time() - start))
                from django.utils import timezone

                from apps.core.models import SecurityAlert

                SecurityAlert.objects.filter(code="mpesa.selftest_no_confirmation", acknowledged_at__isnull=True).update(
                    acknowledged_at=timezone.now(), note="Cleared automatically: Safaricom's test confirmation arrived")
                return
            time.sleep(5)
        log.warning("M-Pesa self-test: no confirmation from Safaricom within %ss", wait)
        try:
            q = client.stk_query(checkout)
            log.info("M-Pesa self-test: asking Safaricom directly works (answer %s: %s) — customers' payments are "
                     "confirmed this way while they wait", q.get("ResultCode"), q.get("ResultDesc"))
        except Exception as exc:  # noqa: BLE001
            log.warning("M-Pesa self-test: asking Safaricom directly also failed: %s", exc)
        _alert("mpesa.selftest_no_confirmation", "warning", "M-Pesa confirmations are not reaching NetPilot",
               f"A sandbox test prompt was accepted by Safaricom but its confirmation never arrived at "
               f"{client.callback_base}. NetPilot now checks each payment with Safaricom directly while the customer "
               f"waits, so payments still complete, but the confirmation address should be checked.")
