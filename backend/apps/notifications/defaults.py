"""Built-in templates (English + Kiswahili). Admins can override any of them in NotificationTemplate."""

DEFAULTS = {
    "registration": {
        "en": ("Welcome to NetPilot", "Hi {name}, welcome to NetPilot! Your account number is {account_number}. Verification code: {otp}"),
        "sw": ("Karibu NetPilot", "Habari {name}, karibu NetPilot! Nambari ya akaunti yako ni {account_number}. Nambari ya uthibitisho: {otp}"),
    },
    "account_created_by_staff": {
        "en": ("Your NetPilot account", "Hi {name}, your NetPilot account {account_number} is ready. Set your password with code {otp} at my.netpilot.co.ke"),
        "sw": ("Akaunti yako ya NetPilot", "Habari {name}, akaunti yako {account_number} iko tayari. Weka nenosiri kwa nambari {otp} kwenye my.netpilot.co.ke"),
    },
    "account_verification": {
        "en": ("Verification code", "Your NetPilot verification code is {otp}. It expires in 10 minutes."),
        "sw": ("Nambari ya uthibitisho", "Nambari yako ya uthibitisho ya NetPilot ni {otp}. Inaisha baada ya dakika 10."),
    },
    "password_reset": {
        "en": ("Password reset", "Your NetPilot password reset code is {otp}. If you didn't request this, ignore this message."),
        "sw": ("Kubadilisha nenosiri", "Nambari yako ya kubadilisha nenosiri ni {otp}. Kama hukuomba, puuza ujumbe huu."),
    },
    "subscription_activated": {
        "en": ("Internet activated", "Your {package} plan is active until {expires_at}. Enjoy NetPilot!"),
        "sw": ("Intaneti imewashwa", "Kifurushi chako cha {package} kinatumika hadi {expires_at}. Furahia NetPilot!"),
    },
    "subscription_renewed": {
        "en": ("Subscription renewed", "Thank you! {package} renewed — now valid until {expires_at}."),
        "sw": ("Usajili umerudishwa", "Asante! {package} imerudishwa — sasa inatumika hadi {expires_at}."),
    },
    "package_changed": {
        "en": ("Package upgraded", "Payment received. You're now on {package}, valid until {expires_at}. Enjoy the extra speed!"),
        "sw": ("Kifurushi kimeboreshwa", "Malipo yamepokelewa. Sasa uko kwenye {package}, hadi {expires_at}. Furahia kasi zaidi!"),
    },
    "balance_received": {
        "en": ("Payment received", "We received KES {amount} for account {account_number}. Balance KES {balance}; KES {needed} more renews {package}."),
        "sw": ("Malipo yamepokelewa", "Tumepokea KES {amount} kwa akaunti {account_number}. Salio KES {balance}; ongeza KES {needed} kulipia {package}."),
    },
    "renewal_reminder": {
        "en": ("Renewal reminder", "Your {package} plan expires {expires_at} (in {hours}h). Renew KES {price} via M-Pesa in the NetPilot app. {renew_link}"),
        "sw": ("Kikumbusho cha kulipia", "Kifurushi chako cha {package} kinaisha {expires_at} (saa {hours}). Lipia KES {price} kupitia M-Pesa."),
    },
    "subscription_expired_grace": {
        "en": ("Subscription expired", "Your {package} plan expired. You have a {hours}-hour grace period — renew now to avoid interruption."),
        "sw": ("Usajili umeisha", "Kifurushi chako cha {package} kimeisha. Una saa {hours} za ziada — lipia sasa kuepuka kukatizwa."),
    },
    "subscription_expired": {
        "en": ("Service paused", "Your {package} plan has expired and service is paused. Renew any time via M-Pesa to reconnect instantly. {renew_link}"),
        "sw": ("Huduma imesimamishwa", "Kifurushi chako cha {package} kimeisha. Lipia kupitia M-Pesa kuunganishwa tena mara moja."),
    },
    "payment_confirmation": {
        "en": ("Payment received", "We received KES {amount} ({purpose}). Receipt: {receipt}. Thank you!"),
        "sw": ("Malipo yamepokelewa", "Tumepokea KES {amount} ({purpose}). Risiti: {receipt}. Asante!"),
    },
    "payment_failed": {
        "en": ("Payment not completed", "Your payment of KES {amount} was not completed: {reason}. Please try again."),
        "sw": ("Malipo hayajakamilika", "Malipo yako ya KES {amount} hayajakamilika: {reason}. Tafadhali jaribu tena."),
    },
    "service_interruption": {
        "en": ("Service interruption", "We're aware of an interruption affecting your area ({reference}). Our team is on it — we'll update you."),
        "sw": ("Kukatizwa kwa huduma", "Tunafahamu kukatizwa kwa huduma eneo lako ({reference}). Timu yetu inashughulikia."),
    },
    "incident_update": {
        "en": ("Service update", "Update on {reference}: {title}."),
        "sw": ("Taarifa ya huduma", "Taarifa kuhusu {reference}: {title}."),
    },
    "network_restored": {
        "en": ("Service restored", "Service in your area has been restored ({reference}). Sorry for the inconvenience."),
        "sw": ("Huduma imerejea", "Huduma eneo lako imerejea ({reference}). Samahani kwa usumbufu."),
    },
    "maintenance_scheduled": {
        "en": ("Planned maintenance", "Planned maintenance {title} on {when}. Brief interruptions possible."),
        "sw": ("Matengenezo yaliyopangwa", "Matengenezo {title} tarehe {when}. Huenda kukawa na kukatizwa kidogo."),
    },
    "ticket_update": {
        "en": ("Ticket {number} updated", "Your support ticket {number} is now {status}. {message}"),
        "sw": ("Tiketi {number} imesasishwa", "Tiketi yako {number} sasa iko {status}. {message}"),
    },
    "technician_appointment": {
        "en": ("Technician visit", "A NetPilot technician ({technician}) is scheduled to visit on {when} for {job}."),
        "sw": ("Ziara ya fundi", "Fundi wa NetPilot ({technician}) atakutembelea {when} kwa {job}."),
    },
    "referral_reward": {
        "en": ("Referral reward", "You earned {reward} because {friend} joined NetPilot with your code. Thank you!"),
        "sw": ("Zawadi ya rufaa", "Umepata {reward} kwa sababu {friend} amejiunga na NetPilot kwa nambari yako. Asante!"),
    },
    "new_offer": {"en": ("{title}", "{body}"), "sw": ("{title}", "{body}")},
    "security_alert": {
        "en": ("Security alert", "{message}"),
        "sw": ("Tahadhari ya usalama", "{message}"),
    },
    "network_alert": {"en": ("Network alert ({severity})", "{message}"), "sw": ("Tahadhari ya mtandao ({severity})", "{message}")},
    "invoice_issued": {
        "en": ("Invoice {number}", "Invoice {number} for KES {total} is due on {due}."),
        "sw": ("Ankara {number}", "Ankara {number} ya KES {total} inapaswa kulipwa {due}."),
    },
    "fair_usage_applied": {
        "en": ("Fair usage", "You've passed {threshold} GB this period; speeds are temporarily reduced per our fair usage policy."),
        "sw": ("Matumizi ya haki", "Umetumia zaidi ya GB {threshold}; kasi imepunguzwa kwa muda kulingana na sera ya matumizi ya haki."),
    },
    "hotspot_access": {
        "en": ("Wi-Fi access", "Your NetPilot Wi-Fi voucher: {code}. Valid for {duration}."),
        "sw": ("Ufikiaji wa Wi-Fi", "Vocha yako ya Wi-Fi ya NetPilot: {code}. Inatumika kwa {duration}."),
    },
    "installation_update": {
        "en": ("Installation update", "Your installation request {number} is now {status}. {message}"),
        "sw": ("Taarifa ya ufungaji", "Ombi lako la ufungaji {number} sasa liko {status}. {message}"),
    },
    "provisioning_delayed": {
        "en": ("Activation needs attention", "Payment {reference} (account {account_number}) is paid, but the router step "
               "failed: {error}. Status: {status}. See NetPilot Pay & finance → M-Pesa → Activation."),
        "sw": ("Uwashaji unahitaji kushughulikiwa", "Malipo {reference} (akaunti {account_number}) yamelipwa, lakini "
               "kuwasha kwenye router kumeshindikana: {error}. Hali: {status}."),
    },
    "provisioning_delayed_customer": {
        "en": ("Payment received — connecting you", "Your payment {reference} is received. Your internet is taking a little "
               "longer to switch on; we're retrying automatically and will tell you when it's on."),
        "sw": ("Malipo yamepokelewa — tunakuunganisha", "Malipo yako {reference} yamepokelewa. Intaneti inachelewa kidogo "
               "kuwaka; tunajaribu tena na tutakujulisha ikiwaka."),
    },
    "payment_review": {
        "en": ("M-Pesa payment needs review", "Payment {reference}: {reason}. Nothing was activated. Review it under "
               "NetPilot Pay & finance → M-Pesa."),
        "sw": ("Malipo ya M-Pesa yanahitaji ukaguzi", "Malipo {reference}: {reason}. Hakuna kilichowashwa."),
    },
    "whatsapp_handover": {
        "en": ("WhatsApp customer waiting", "{name} ({phone}) asked to talk to a person on WhatsApp. Reply from "
               "Support desk → WhatsApp."),
        "sw": ("Mteja anasubiri WhatsApp", "{name} ({phone}) anaomba kuzungumza na mtu kwenye WhatsApp."),
    },
    "fraud_alert": {
        "en": ("{severity}: {title}", "{detail} Review it in Admin → Security & fraud."),
        "sw": ("{severity}: {title}", "{detail} Angalia kwenye Admin → Security & fraud."),
    },
    "daily_report": {
        "en": ("NetPilot daily report — {date}", "{body}"),
        "sw": ("Ripoti ya kila siku ya NetPilot — {date}", "{body}"),
    },
    "bulk_plan_changed": {"en": ("Your plan is changing", "Hello {name}, your internet plan is now {package} (KES {price}) from your next renewal. Nothing is charged now. — NetPilot"),
                          "sw": ("Kifurushi chako kinabadilika", "Habari {name}, kifurushi chako sasa ni {package} (KES {price}) kuanzia malipo yako yajayo. Hakuna malipo sasa. — NetPilot")},
    "bulk_router_moved": {"en": ("Network update", "Hello {name}, we moved your connection to a new part of our network for better service. If your internet doesn't work, restart your router or contact us. — NetPilot"),
                          "sw": ("Taarifa ya mtandao", "Habari {name}, tumehamisha muunganisho wako kwenye sehemu mpya ya mtandao wetu kwa huduma bora. Intaneti isipofanya kazi, zima na uwashe router yako au wasiliana nasi. — NetPilot")},
    "bulk_expiry_changed": {"en": ("Your plan end date changed", "Hello {name}, your {package} plan now runs until {expires}. — NetPilot"),
                            "sw": ("Tarehe ya mwisho imebadilika", "Habari {name}, kifurushi chako {package} sasa kinaisha {expires}. — NetPilot")},
    "makegood_days": {"en": ("Sorry for the outage", "Hello {name}, sorry for the recent outage ({reference}). We've added {days} day(s) to your {package} plan — it now runs until {expires}. — NetPilot"),
                      "sw": ("Samahani kwa kukatika", "Habari {name}, samahani kwa kukatika kwa huduma ({reference}). Tumeongeza siku {days} kwenye kifurushi chako {package} — sasa kinaisha {expires}. — NetPilot")},
    "generic": {"en": ("{title}", "{body}"), "sw": ("{title}", "{body}")},
    "hotspot_expired": {"en": ("Wi-Fi ended", "Your NetPilot Wi-Fi {package} ({code}) has ended. Buy a new package on the Wi-Fi sign-in page."),
                        "sw": ("Wi-Fi imeisha", "Wi-Fi yako ya NetPilot {package} ({code}) imeisha. Nunua kifurushi kipya kwenye ukurasa wa Wi-Fi.")},
    "unpaid_reminder": {"en": ("Your internet is off", "Hello {name}, your {package} plan ended {days} days ago and your internet is off. Pay KES {price} to reconnect. {renew_link}"),
                        "sw": ("Intaneti imezimwa", "Habari {name}, kifurushi chako cha {package} kiliisha siku {days} zilizopita. Lipia KES {price} kuunganishwa tena. {renew_link}")},
    "payment_admin": {"en": ("Payment received", "Payment received: KES {amount} from {name} ({purpose}). Receipt {receipt}."),
                      "sw": ("Malipo yamepokelewa", "Malipo: KES {amount} kutoka {name} ({purpose}). Risiti {receipt}.")},
    "hotspot_reconnect": {"en": ("Connect to Wi-Fi", "You paid for NetPilot Wi-Fi but haven't connected yet. Open the Wi-Fi sign-in page and enter code {code}."),
                          "sw": ("Unganisha Wi-Fi", "Umelipia Wi-Fi ya NetPilot lakini bado hujaunganishwa. Fungua ukurasa wa Wi-Fi uweke {code}.")},
    "unknown_payment": {"en": ("Payment not matched", "We received KES {amount} ({receipt}) but couldn't match it to an account. Reply with your account number and we'll fix it."),
                        "sw": ("Malipo hayajatambuliwa", "Tumepokea KES {amount} ({receipt}) lakini hatujaitambua akaunti. Tuma nambari ya akaunti yako.")},
    "hotspot_data_70": {"en": ("Data 70% used", "NetPilot Wi-Fi {code}: 70% of your data is used, {left} left."),
                        "sw": ("Data 70% imetumika", "Wi-Fi {code}: 70% ya data imetumika, imebaki {left}.")},
    "hotspot_time_left": {"en": ("Time almost up", "NetPilot Wi-Fi {code}: about {minutes} minutes left. Buy more on the sign-in page to stay online."),
                          "sw": ("Muda unakaribia kuisha", "Wi-Fi {code}: zimebaki dakika {minutes}. Nunua zaidi kubaki mtandaoni.")},
}

CATEGORY = {
    "unpaid_reminder": "billing", "hotspot_expired": "billing", "payment_admin": "billing", "unknown_payment": "billing",
    "hotspot_reconnect": "billing", "hotspot_data_70": "billing", "hotspot_time_left": "billing",
    "renewal_reminder": "billing", "payment_confirmation": "billing", "payment_failed": "billing", "invoice_issued": "billing",
    "package_changed": "billing", "balance_received": "billing", "provisioning_delayed": "service",
    "provisioning_delayed_customer": "billing", "payment_review": "billing", "whatsapp_handover": "support", "fraud_alert": "security",
    "service_interruption": "service", "network_restored": "service", "incident_update": "service",
    "maintenance_scheduled": "service", "bulk_plan_changed": "service", "bulk_router_moved": "service",
    "bulk_expiry_changed": "service", "makegood_days": "service", "new_offer": "marketing", "referral_reward": "rewards",
    "ticket_update": "support", "technician_appointment": "support", "security_alert": "security",
}
