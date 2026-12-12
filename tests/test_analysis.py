from datetime import datetime, timedelta, timezone

from src.analysis import compute_stats, count_skills, normalize_salary, title_matches
from src.tools import dedupe_postings


def test_hourly_and_monthly_pay_is_annualised():
    assert normalize_salary(25, 35, "USD") == (30 * 2080, "hourly")
    assert normalize_salary(50_000, 70_000, "INR") == (60_000 * 12, "monthly")
    assert normalize_salary(600_000, 900_000, "INR") == (750_000, "annual")
    assert normalize_salary(None, 80_000, "USD") == (80_000, "annual")
    assert normalize_salary(None, None, "USD") is None


def test_skill_variants_merge_and_count_once_per_posting():
    counts = count_skills([
        ["Postgres", "PostgreSQL", "SQL"],
        ["postgresql", "Power BI"],
        ["PowerBI", "node.js", "NodeJS"],
    ])
    by_name = {c["skill"]: c["postings"] for c in counts}
    assert by_name["PostgreSQL"] == 2
    assert by_name["Power BI"] == 2
    assert by_name["Node.js"] == 1


def test_dedupe_ignores_id_and_punctuation_differences():
    rows = [
        {"id": "1", "title": "Sr. Data Analyst", "company": "Acme", "location": "Bangalore"},
        {"id": "2", "title": "Sr Data Analyst", "company": "ACME", "location": "Bangalore"},
        {"id": "1", "title": "Data Analyst", "company": "Other", "location": "Pune"},
        {"id": "3", "title": "Data Analyst", "company": "Other", "location": "Pune"},
    ]
    assert [r["id"] for r in dedupe_postings(rows)] == ["1", "3"]


def test_title_match_filters_unrelated_roles():
    variants = ["data analyst", "business intelligence analyst"]
    assert title_matches("Senior Data Analytics Specialist", variants)
    assert not title_matches("Sales Executive - Data Products", variants)


def _posting(i, salary=None, predicted=False, days_old=3):
    created = (datetime.now(timezone.utc) - timedelta(days=days_old)).isoformat()
    return {
        "id": str(i), "title": "Data Analyst", "company": f"Co{i % 3}", "location": "Bangalore",
        "created": created, "description": "", "salary_min": salary, "salary_max": salary,
        "salary_predicted": predicted, "contract_time": None, "url": "", "query": "data analyst",
    }


def test_stats_skip_predicted_salaries_and_irrelevant_postings():
    postings = [_posting(1, 600_000), _posting(2, 800_000), _posting(3, 1_000_000, predicted=True), _posting(4)]
    extractions = [
        {"id": "1", "relevant": True, "skills": ["SQL"], "seniority": "mid"},
        {"id": "2", "relevant": True, "skills": ["sql", "Excel"], "seniority": "junior"},
        {"id": "3", "relevant": True, "skills": [], "seniority": "unknown"},
        {"id": "4", "relevant": False, "skills": [], "seniority": "unknown"},
    ]
    stats = compute_stats(postings, extractions, "in", None)
    assert stats["postings_analysed"] == 3
    assert stats["salary"]["disclosed"] == 2
    assert stats["salary"]["annual"]["median"] == 700_000
    assert stats["salary"]["currency"] == "INR"
    assert stats["skills"][0] == {"skill": "SQL", "postings": 2}
