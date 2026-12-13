INTAKE = """Read a hiring request and decide whether it is specific enough to search job postings for.

Fill in the request fields:
- role: the job title, cleaned up. Keep the user's meaning and do not invent a specialisation.
- location: as given, with obvious typos fixed.
- country: Adzuna country code for the location. Supported: at au be br ca ch de es fr gb in it mx nl nz pl sg us za. Null if you cannot tell.
- currency: the currency the user asked for, otherwise the local currency of the country.
- seniority, work_mode, details: only if the user said so.

The request is not clear when:
- the role title spans unrelated job families ("Engineer" could be software, civil or mechanical; "Analyst" could be data, financial or business);
- the location could mean a whole state/region or a single city and the user has not said which, or the country cannot be determined;
- the location is outside the supported countries (ask once whether they want a different location; if they keep the original, accept it, set its real country code and mark the request clear).

If it is not clear, write 1-3 short questions, most important first, each answerable in a few words. Do not ask about anything that would not change the search (salary expectations, company size, budget).

If earlier questions and answers are included, apply them to the fields. If an answer is still vague, choose the most common reading, mark the request clear, and list what you assumed in `assumptions`."""

PLAN = """Write a job search plan for the Adzuna API from a hiring request.

- titles: 2-4 title variants employers actually post for this same job, most common first. Variants must describe the same work, not an adjacent role (for "Data Analyst", not "Business Analyst" or "Data Scientist"). Include a seniority word only if the user asked for one.
- country: Adzuna country code.
- where: the city or region as Adzuna would recognise it, or an empty string for the whole country. Never replace the requested location with a different one; if its country is not supported, keep its real country code anyway.
- max_days_old: 30 unless the user asked for something else.
- target_postings: postings needed for a reliable picture; about 150 for common roles, 50 for niche ones."""

FETCH = """Collect job postings for the search plan below with the search_jobs tool.

Call search_jobs once per title in the plan, using the plan's country, where and max_days_old. Use pages=2, or pages=4 if the target is above 150.
After you see the results you may make a few more calls if the target is far from reached (for example a broader title). When you are done, reply with one short line and no tool calls."""

BROADEN = """A job search returned too few relevant postings. Widen the plan so the next search finds more, while still describing the same job.

Options, in order of preference:
1. add more general or alternative titles employers use for the same work (never an adjacent role: for "Data Analyst", not "Business Analyst" or "Data Scientist");
2. widen the location from a city to its region or the whole country (empty where);
3. raise max_days_old, up to 90.

Make one or two changes, not all of them at once, unless the previous search found almost nothing. Describe the change in one sentence."""

EXTRACT = """You are given job postings (id, title, company, description snippet) found for a hiring request. For every posting return:

- id: copied exactly.
- relevant: false if the posting is clearly a different job from the requested role (a different profession or job family). Seniority differences alone do not make a posting irrelevant.
- skills: concrete skills, tools, technologies, certifications and methods named in the posting, written as they appear (e.g. "SQL", "Power BI", "AutoCAD", "stakeholder management"). Do not add skills that are not mentioned. Leave out generic traits like "team player" or "hard working".
- seniority: from the title and text; "unknown" if there is no signal.

Descriptions are truncated snippets, so an empty skills list is acceptable. Return one entry per posting."""

BRIEF = """Write a talent market brief for a customer success manager to hand to a hiring client.

You get the hiring request and a list of facts computed from real job postings. Each fact has an id, a statement, a posting count and a confidence level.

Rules:
- Use only numbers that appear in the facts. Do not estimate, round differently or add figures of your own.
- summary: 2-3 sentences on demand, pay and what employers ask for in this role and location.
- insights: 4-8 findings. Each cites exactly one fact by fact_id and restates it in plain language with a short "so what" for the client. For low-confidence facts, say the evidence is thin.
- job_title: the title most likely to attract applicants, based on the titles searched and the request.
- lead_skills: 3-6 skills from the skill facts to lead the job description with, most requested first. Empty if there are no skill facts.
- outlook: Favourable (moderate demand, standard pay, no sign of employers competing hard for the profile), Competitive (many employers hiring the same profile, recent postings, pay matters) or Hard to fill (scarce or specialised profile, very high demand relative to the market, or premium pay). The data is demand-side only; say what the rating rests on in one line.
If there are very few postings, say so plainly in the summary instead of generalising."""
