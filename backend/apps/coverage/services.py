import math
from decimal import Decimal

from django.db.models import Count, Q

from .models import CoverageZone, ServiceDemandRequest


def haversine_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(lambda v: math.radians(float(v)), (lat1, lng1, lat2, lng2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def point_in_polygon(lng, lat, polygon):
    ring = polygon[0] if polygon and isinstance(polygon[0][0], list) else polygon
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def check_coverage(lat, lng):
    """Public-safe result: zone name and availability only (never infrastructure coordinates)."""
    if lat is None or lng is None:
        return {"available": None, "message": "Location needed."}
    best, best_d = None, None
    for z in CoverageZone.objects.all():
        inside = False
        if z.polygon:
            inside = point_in_polygon(float(lng), float(lat), z.polygon)
        d = haversine_km(lat, lng, z.center_lat, z.center_lng) if z.center_lat is not None else None
        if not z.polygon and d is not None:
            inside = d <= z.radius_km
        if inside and z.status in ("live", "limited"):
            return {"available": True, "zone": z.name, "zone_id": z.id, "status": z.status,
                    "distance_km": round(d, 2) if d is not None else None,
                    "message": "Great news — NetPilot is available here." if z.status == "live"
                    else "Available with limited capacity — a site survey will confirm."}
        if d is not None and (best_d is None or d < best_d):
            best, best_d = z, d
    planned = best if best and best.status in ("planned", "survey") and best_d is not None and best_d <= best.radius_km else None
    return {"available": False, "nearest_zone": best.name if best else None, "nearest_zone_id": best.id if best else None,
            "distance_km": round(best_d, 2) if best_d is not None else None,
            "planned": bool(planned), "expected_launch": planned.expected_launch if planned else None,
            "message": "We're not here yet. Register your interest and we'll notify you when we expand."}


def register_demand(location, customer=None, **extra):
    """Remember that someone wants service here. Needs a location with a map position; without one there is nothing
    useful to record for planning (the request itself still carries the customer's details)."""
    if location is None or location.latitude is None or location.longitude is None:
        return None
    u = customer.user if customer else None
    cov = check_coverage(location.latitude, location.longitude)
    return ServiceDemandRequest.objects.create(
        name=(customer.display_name if customer else extra.get("name", ""))[:120], phone=(u.phone if u else extra.get("phone", "")),
        email=(u.email if u else extra.get("email", "")), user=u, address=str(location)[:255], latitude=location.latitude,
        longitude=location.longitude, nearest_zone_id=cov.get("nearest_zone_id"), distance_km=cov.get("distance_km"))


def expansion_priorities():
    """Rank candidate areas: demand requests (households), leads, distance to existing coverage."""
    rows = []
    for z in CoverageZone.objects.annotate(
            demand=Count("demand_requests", distinct=True),
            leads=Count("lead", filter=Q(lead__stage__in=["new", "contacted", "survey", "quoted"]), distinct=True)):
        households = sum(ServiceDemandRequest.objects.filter(Q(zone=z) | Q(nearest_zone=z)).values_list("households_represented", flat=True))
        score = households * 1.0 + z.leads * 2.0 + (10 if z.status in ("planned", "survey") else 0)
        rows.append({"zone_id": z.id, "zone": z.name, "status": z.status, "households_interested": households,
                     "open_leads": z.leads, "priority_score": round(score, 1)})
    rows.sort(key=lambda r: r["priority_score"], reverse=True)
    return rows
