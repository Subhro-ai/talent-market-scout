import re
import statistics
from collections import Counter
from datetime import datetime, timezone

TITLE_NOISE = {"senior", "sr", "junior", "jr", "lead", "principal", "staff", "i", "ii", "iii", "iv", "the", "and", "of", "for", "remote"}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9+#]+", text.lower()) if t not in TITLE_NOISE]


def title_matches(title: str, variants: list[str]) -> bool:
    """True if every meaningful word of some search variant appears in the posting title."""
    # Adzuna's `what` matches the whole description, so a "data analyst" search
    # also returns sales roles that mention data. Comparing on 5-char prefixes
    # lets "analyst" match "analytics" and "engineer" match "engineering".
    words = {t[:5] for t in _tokens(title)}
    for v in variants:
        needed = {t[:5] for t in _tokens(v)}
        if needed and needed <= words:
            return True
    return False


COUNTRY_CURRENCY = {
    "at": "EUR", "au": "AUD", "be": "EUR", "br": "BRL", "ca": "CAD", "ch": "CHF", "de": "EUR",
    "es": "EUR", "fr": "EUR", "gb": "GBP", "in": "INR", "it": "EUR", "mx": "MXN", "nl": "EUR",
    "nz": "NZD", "pl": "PLN", "sg": "SGD", "us": "USD", "za": "ZAR",
}

# Adzuna mostly reports annual pay, but some ads carry hourly or monthly figures
# in the same field. Per currency: values below the first number are treated as
# hourly (x 2080 = 40h x 52 weeks), below the second as monthly (x 12).
PERIOD_CUTOFFS = {
    "USD": (200, 15_000), "CAD": (200, 15_000), "AUD": (200, 15_000), "NZD": (200, 15_000),
    "SGD": (200, 15_000), "GBP": (150, 12_000), "EUR": (150, 12_000), "CHF": (200, 15_000),
    "INR": (2_000, 200_000), "BRL": (300, 30_000), "MXN": (1_000, 80_000),
    "PLN": (300, 30_000), "ZAR": (1_000, 100_000),
}


def normalize_salary(salary_min: float | None, salary_max: float | None, currency: str) -> tuple[float, str] | None:
    """Annualise one posting's pay; returns (annual midpoint, assumed period) or None."""
    values = [v for v in (salary_min, salary_max) if v]
    if not values:
        return None
    mid = sum(values) / len(values)
    hourly_max, monthly_max = PERIOD_CUTOFFS.get(currency, (0, 0))
    if mid < hourly_max:
        return mid * 2080, "hourly"
    if mid < monthly_max:
        return mid * 12, "monthly"
    return mid, "annual"


def percentile_summary(values: list[float]) -> dict | None:
    if not values:
        return None
    values = sorted(values)
    if len(values) == 1:
        q1 = med = q3 = values[0]
    else:
        q1, med, q3 = statistics.quantiles(values, n=4, method="inclusive")
    return {"p25": round(q1), "median": round(med), "p75": round(q3), "min": round(values[0]), "max": round(values[-1])}


SKILL_ALIASES = {
    "postgres": "postgresql", "postgre sql": "postgresql", "psql": "postgresql",
    "ms excel": "excel", "microsoft excel": "excel", "advanced excel": "excel",
    "powerbi": "power bi", "microsoft power bi": "power bi", "ms power bi": "power bi",
    "js": "javascript", "ts": "typescript", "k8s": "kubernetes",
    "gcp": "google cloud", "google cloud platform": "google cloud",
    "amazon web services": "aws", "microsoft azure": "azure",
    "ml": "machine learning", "nodejs": "node js", "node": "node js",
    "reactjs": "react", "react js": "react", "sklearn": "scikit learn",
    "ms sql": "sql server", "mssql": "sql server", "microsoft sql server": "sql server",
    "golang": "go", "c sharp": "c#", "autocad software": "autocad",
    "ci cd": "ci/cd", "communication skills": "communication",
}
SKILL_DISPLAY = {
    "postgresql": "PostgreSQL", "excel": "Excel", "power bi": "Power BI", "javascript": "JavaScript",
    "typescript": "TypeScript", "kubernetes": "Kubernetes", "google cloud": "Google Cloud", "aws": "AWS",
    "azure": "Azure", "machine learning": "Machine Learning", "node js": "Node.js", "react": "React",
    "scikit learn": "scikit-learn", "sql server": "SQL Server", "sql": "SQL", "go": "Go", "c#": "C#",
    "ci/cd": "CI/CD", "autocad": "AutoCAD", "python": "Python", "tableau": "Tableau",
}


def skill_key(raw: str) -> str:
    # Lowercase and replace punctuation with spaces so "Node.js", "node-js" and
    # "NodeJS" collapse before the alias lookup; '+' and '#' are kept for C++/C#.
    key = re.sub(r"[^a-z0-9+#/]+", " ", raw.lower()).strip()
    key = re.sub(r"\s+", " ", key)
    return SKILL_ALIASES.get(key, key)


def count_skills(per_posting: list[list[str]]) -> list[dict]:
    """Count each skill once per posting, merging spelling variants."""
    counts: Counter = Counter()
    spellings: dict[str, Counter] = {}
    for skills in per_posting:
        keys = set()
        for raw in skills:
            k = skill_key(raw)
            if not k:
                continue
            keys.add(k)
            spellings.setdefault(k, Counter())[raw.strip()] += 1
        counts.update(keys)
    return [
        {"skill": SKILL_DISPLAY.get(k) or spellings[k].most_common(1)[0][0], "postings": n}
        for k, n in counts.most_common()
    ]


def _age_days(created: str, now: datetime) -> int | None:
    try:
        ts = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max((now - ts).days, 0)


def compute_stats(postings: list[dict], extractions: list[dict], country: str, currency: str | None) -> dict:
    """Deterministic numbers for the brief, from the postings the model judged relevant."""
    by_id = {e["id"]: e for e in extractions}
    relevant = [p for p in postings if by_id.get(p["id"], {}).get("relevant", True)]
    extracted = [by_id[p["id"]] for p in relevant if p["id"] in by_id]
    local_currency = COUNTRY_CURRENCY.get(country, currency or "")

    now = datetime.now(timezone.utc)
    ages = [a for a in (_age_days(p["created"], now) for p in relevant) if a is not None]
    recency = {
        "last_7_days": sum(a <= 7 for a in ages),
        "8_to_14_days": sum(7 < a <= 14 for a in ages),
        "15_to_30_days": sum(14 < a <= 30 for a in ages),
        "older": sum(a > 30 for a in ages),
        "median_age_days": round(statistics.median(ages)) if ages else None,
    }

    employers = Counter(p["company"] for p in relevant if p["company"])
    disclosed, periods = [], Counter()
    for p in relevant:
        if p["salary_predicted"]:
            continue
        norm = normalize_salary(p["salary_min"], p["salary_max"], local_currency)
        if norm:
            disclosed.append(norm[0])
            periods[norm[1]] += 1

    seniority = Counter(e["seniority"] for e in extracted)
    return {
        "postings_analysed": len(relevant),
        "postings_dropped_irrelevant": len(postings) - len(relevant),
        "postings_with_skills": sum(bool(e["skills"]) for e in extracted),
        "distinct_employers": len(employers),
        "top_employers": [{"employer": e, "postings": n} for e, n in employers.most_common(8)],
        "recency": recency,
        "salary": {
            "currency": local_currency,
            "period": "annual",
            "disclosed": len(disclosed),
            "disclosure_rate": round(len(disclosed) / len(relevant), 2) if relevant else 0.0,
            "converted_from": dict(periods),
            "annual": percentile_summary(disclosed),
        },
        "skills": count_skills([e["skills"] for e in extracted])[:15],
        "seniority": dict(seniority.most_common()),
    }


def confidence(n: int) -> str:
    # 30+ postings is roughly where a share or median stops moving much when a
    # few postings are added or removed; under 10 it is anecdotal.
    if n >= 30:
        return "high"
    if n >= 10:
        return "medium"
    return "low"


def _cap(level: str, ceiling: str) -> str:
    order = ["low", "medium", "high"]
    return order[min(order.index(level), order.index(ceiling))]


def build_facts(stats: dict, fetch_log: list[dict], role: str, location: str) -> list[dict]:
    """Turn stats into numbered statements the brief writer may cite, each with its evidence count."""
    facts = []

    def add(fid: str, statement: str, postings: int, level: str | None = None) -> None:
        facts.append({"id": fid, "statement": statement, "postings": postings, "confidence": level or confidence(postings)})

    n = stats["postings_analysed"]
    add("volume", f"{n} relevant postings for {role} in {location} after deduplication and relevance filtering "
        f"({stats['distinct_employers']} distinct employers).", n)

    # Prefer the search for the role as requested; a broadened title's count
    # describes a wider market than the one asked about.
    exact = [r for r in fetch_log if (r["what"] or "").lower() == role.lower()]
    best = max(exact or fetch_log, key=lambda r: r["available"], default=None)
    if best and best["available"]:
        # Adzuna's count is a keyword match over full ads, so it overstates the
        # true number of matching roles; never rated above medium.
        add("market_size", f"Adzuna reports {best['available']} ads matching the keyword '{best['what']}' "
            f"in '{best['where'] or best['country']}' (keyword match, includes some unrelated roles).",
            best["available"], _cap(confidence(best["available"]), "medium"))

    if n == 0:
        return facts

    rec = stats["recency"]
    fresh = rec["last_7_days"] + rec["8_to_14_days"]
    add("recency", f"{fresh} of {n} postings ({round(100 * fresh / n)}%) were posted in the last 14 days; "
        f"median posting age {rec['median_age_days']} days.", n)

    top = stats["top_employers"][:5]
    if top:
        listed = ", ".join(f"{e['employer']} ({e['postings']})" for e in top)
        add("employers", f"Top hiring employers: {listed}.", sum(e["postings"] for e in top))

    sal = stats["salary"]
    if sal["annual"]:
        a = sal["annual"]
        level = confidence(sal["disclosed"])
        if sal["disclosure_rate"] < 0.2:
            level = _cap(level, "medium")
        converted = sum(v for k, v in sal["converted_from"].items() if k != "annual")
        note = f"; {converted} converted from hourly/monthly figures" if converted else ""
        add("salary", f"Median advertised salary {sal['currency']} {a['median']:,} per year, middle 50% "
            f"{sal['currency']} {a['p25']:,} to {a['p75']:,}, from {sal['disclosed']} postings that state pay{note}.",
            sal["disclosed"], level)
    add("pay_disclosure", f"{sal['disclosed']} of {n} postings ({round(100 * sal['disclosure_rate'])}%) state a salary.", n)

    with_skills = stats["postings_with_skills"]
    for i, s in enumerate(stats["skills"][:8]):
        level = _cap(confidence(with_skills), "high" if s["postings"] >= 10 else "medium" if s["postings"] >= 5 else "low")
        add(f"skill_{i + 1}", f"{s['skill']} is named in {s['postings']} of {with_skills} postings that list skills.",
            s["postings"], level)

    known = {k: v for k, v in stats["seniority"].items() if k != "unknown"}
    if known:
        mix = ", ".join(f"{k} {v}" for k, v in known.items())
        add("seniority", f"Seniority where stated: {mix} (unclear in {stats['seniority'].get('unknown', 0)}).",
            sum(known.values()))
    return facts
