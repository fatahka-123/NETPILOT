import re
from collections import Counter

FEE = re.compile(r"(registration fee|application fee|pay (a|the)? ?fee|processing fee|training fee|medical fee|send (ksh|kes)|"
                 r"pay to (be )?(hired|shortlisted)|deposit required)", re.I)
OFF_PLATFORM = re.compile(r"(whatsapp only|telegram|contact .* on (whatsapp|telegram)|gmail\.com|yahoo\.com)", re.I)
URGENT = re.compile(r"(urgent(ly)? hiring|no experience.*high pay|earn \d{3,}.*(daily|per day)|work from home.*\d{5,})", re.I)


def fraud_assess(job):
    """Heuristics that protect job seekers from recruitment scams. Score ≥ 40 → held for review."""
    text = f"{job.title} {job.description} {job.requirements}"
    signals, score = [], 0
    if FEE.search(text):
        signals.append("Mentions paying a fee to apply or be hired")
        score += 60
    if OFF_PLATFORM.search(text):
        signals.append("Pushes contact off-platform")
        score += 20
    if URGENT.search(text):
        signals.append("Unrealistic pay / urgency language")
        score += 20
    if job.salary_max and job.salary_min and job.salary_max > job.salary_min * 5:
        signals.append("Very wide salary range")
        score += 10
    if job.employer.status != "verified":
        signals.append("Employer not verified")
        score += 15
    from .models import JobReport

    if JobReport.objects.filter(job__employer=job.employer, status="actioned").exists():
        signals.append("Employer has previously actioned reports")
        score += 25
    return min(100, score), signals


TOKEN = re.compile(r"[a-zA-Z][a-zA-Z+#.]{1,}")
COMMON = set("and or the with for you our are will to of in a an on as be is we this that experience work team strong good".split())


def skills_gap(profile_skills, job):
    req = [s.lower() for s in (job.skills or [])]
    if not req:
        words = Counter(w.lower() for w in TOKEN.findall(job.requirements or job.description) if w.lower() not in COMMON and len(w) > 2)
        req = [w for w, _ in words.most_common(12)]
    have = {s.lower() for s in profile_skills or []}
    matched = [s for s in req if s in have]
    missing = [s for s in req if s not in have]
    return {"required": req, "matched": matched, "missing": missing,
            "match_percent": round(100 * len(matched) / len(req)) if req else None,
            "suggestion": "Consider NetPilot Academy courses for: " + ", ".join(missing[:5]) if missing else "Strong match — apply!"}


def recommend_jobs(user, limit=10):
    from django.db.models import Q

    from .models import JobListing

    prof = getattr(user, "seeker_profile", None)
    qs = JobListing.objects.filter(status="published").select_related("employer")
    if prof and prof.skills:
        q = Q()
        for s in prof.skills[:10]:
            q |= Q(skills__icontains=s) | Q(title__icontains=s) | Q(description__icontains=s)
        qs = qs.filter(q)
    return list(qs.order_by("-created_at")[:limit])
