from src.schemas import Brief


def _table(headers: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(c).replace("|", "/") for c in row) + " |" for row in rows]
    return "\n".join(lines)


def to_markdown(brief: Brief) -> str:
    rn, rec, data = brief.run_notes, brief.recommendations, brief.market_data
    blocks = [
        f"# Talent market brief: {brief.role}, {brief.location}",
        f"Generated {brief.generated_at} from {rn.postings_analysed} Adzuna postings (searched: {rn.search_location}).",
        "## Summary",
        brief.summary,
        "## Hiring outlook",
        f"**{brief.outlook.rating}**. {brief.outlook.reason}",
        "## Insights",
        _table(["Insight", "Confidence", "Postings"], [[i.text, i.confidence, i.postings] for i in brief.insights]),
        "## Recommendations",
        "\n".join([
            f"- Job title: {rec.job_title}",
            f"- Salary band: {rec.salary_band or 'not enough disclosed salaries to recommend a band'}",
            f"- Lead skills: {', '.join(rec.lead_skills) or 'none found in the posting snippets'}",
        ]),
    ]
    if data.get("skills"):
        blocks += ["## Most requested skills", _table(["Skill", "Postings"], [[s["skill"], s["postings"]] for s in data["skills"]])]
    if data.get("top_employers"):
        blocks += ["## Top employers", _table(["Employer", "Postings"], [[e["employer"], e["postings"]] for e in data["top_employers"]])]

    blocks.append("## Run notes")
    if rn.questions:
        blocks.append("Questions asked:\n\n" + "\n".join(f"- Q: {qa.question}\n  A: {qa.answer}" for qa in rn.questions))
    else:
        blocks.append("No clarifying questions were needed.")
    blocks.append("\n".join([
        f"- Search titles: {', '.join(rn.search_titles)}",
        f"- Search location: {rn.search_location}",
        f"- Fetch attempts: {rn.fetch_attempts}",
        f"- Postings kept after dedupe and title filter: {rn.postings_fetched}",
        f"- Postings analysed (judged relevant): {rn.postings_analysed}",
    ]))
    if rn.assumptions:
        blocks.append("Assumptions:\n\n" + "\n".join(f"- {a}" for a in rn.assumptions))
    if rn.errors:
        blocks.append("Errors:\n\n" + "\n".join(f"- {e}" for e in rn.errors))
    return "\n\n".join(blocks) + "\n"
