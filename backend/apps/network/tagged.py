"""Router rules NetPilot owns, identified by their comment tag: replaced as a set, removed as a set.

Used for app-only packages and social media bundles ("Save and Apply to Routers"). The same code runs in the site
agent for routers behind Starlink (keep edge-agent/agent.py's copy in step)."""

ALLOWED = ("ip/firewall/address-list", "ip/firewall/filter")


def _truthy(v):
    return v is True or str(v).lower() in ("true", "yes")


def routeros_remove_tagged(p, tag):
    n = 0
    for path in ALLOWED:
        rows = p(*path.split("/"))
        for row in list(rows):
            if str(row.get("comment") or "").startswith(tag) and not _truthy(row.get("dynamic")):
                rows.remove(row[".id"])
                n += 1
    return n


def routeros_apply_tagged(p, tag, plan):
    """Replace every entry whose comment starts with ``tag`` by ``plan`` ([{path, data, top?}]). Filter rules marked
    ``top`` go above the router's own forward rules, so an earlier "accept" can't let traffic past them."""
    if any(r["path"] not in ALLOWED for r in plan):
        raise ValueError("NetPilot only changes address lists and filter rules here.")
    routeros_remove_tagged(p, tag)
    try:
        for row in plan:
            data = dict(row["data"])
            data["comment"] = f"{tag} {data.get('comment', '')}".strip()[:200]
            path = p(*row["path"].split("/"))
            if row.get("top"):
                first = next((r for r in path if r.get("chain") == data.get("chain") and not _truthy(r.get("dynamic"))
                              and not str(r.get("comment") or "").startswith(tag)), None)
                if first is not None:
                    data["place-before"] = first[".id"]
            path.add(**data)
    except Exception:
        routeros_remove_tagged(p, tag)
        raise
    return len(plan)
