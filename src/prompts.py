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
- the location is outside the supported countries.

If it is not clear, write 1-3 short questions, most important first, each answerable in a few words. Do not ask about anything that would not change the search (salary expectations, company size, budget).

If earlier questions and answers are included, apply them to the fields. If an answer is still vague, choose the most common reading, mark the request clear, and list what you assumed in `assumptions`."""

PLAN = """Write a job search plan for the Adzuna API from a hiring request.

- titles: 2-4 title variants employers actually post for this role, most common first. Include a seniority word only if the user asked for one.
- country: Adzuna country code.
- where: the city or region as Adzuna would recognise it, or an empty string for the whole country.
- max_days_old: 30 unless the user asked for something else.
- target_postings: postings needed for a reliable picture; about 150 for common roles, 50 for niche ones."""

FETCH = """Collect job postings for the search plan below with the search_jobs tool.

Call search_jobs once per title in the plan, using the plan's country, where and max_days_old. Use pages=2, or pages=4 if the target is above 150.
After you see the results you may make a few more calls if the target is far from reached (for example a broader title). When you are done, reply with one short line and no tool calls."""

BROADEN = """A job search returned too few relevant postings. Widen the plan so the next search finds more, while still describing the same job.

Options, in order of preference:
1. add more general or alternative titles employers use for the same work;
2. widen the location from a city to its region or the whole country (empty where);
3. raise max_days_old, up to 90.

Make one or two changes, not all of them at once, unless the previous search found almost nothing. Describe the change in one sentence."""
