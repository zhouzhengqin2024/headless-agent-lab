"""Fixed acceptance test for FitGap: upper-case non-skill words must not become skills.

This file is owned by the orchestrator. It is injected into a fresh verification copy
of FitGap as analysis/test_heading_acceptance.py and never placed in the agent's
workspace, so the agent cannot edit it.
"""

from django.test import SimpleTestCase

from analysis.services import calculate_match_score, compare_skills, extract_skills

JOB_DESCRIPTION = (
    "ABOUT US\n"
    "We are a growing data team.\n"
    "\n"
    "KEY RESPONSIBILITIES\n"
    "Build reports for internal teams.\n"
    "\n"
    "REQUIREMENTS:\n"
    "Python and SQL. UK-based role, US travel occasionally.\n"
    "\n"
    "WHAT WE OFFER\n"
    "Flexible hours.\n"
)
CV = "SKILLS\nPython, SQL"
NOT_SKILLS = {"ABOUT", "US", "KEY", "RESPONSIBILITIES", "REQUIREMENTS", "UK", "WHAT", "WE", "OFFER"}


class HeadingWordsAreNotSkillsTests(SimpleTestCase):
    def test_section_headings_and_locations_are_not_extracted(self):
        extracted = {skill.upper() for skill in extract_skills(JOB_DESCRIPTION)}
        self.assertEqual(extracted & NOT_SKILLS, set())
        self.assertIn("PYTHON", extracted)
        self.assertIn("SQL", extracted)

    def test_match_score_is_not_diluted_by_headings(self):
        jd_skills = extract_skills(JOB_DESCRIPTION)
        result = compare_skills(extract_skills(CV), jd_skills)
        self.assertEqual(result["missing_skills"], [])
        self.assertEqual(calculate_match_score(result["matched_skills"], jd_skills), 100)


class RealAcronymsStillDiscoveredTests(SimpleTestCase):
    def test_acronym_in_sentence_is_kept(self):
        self.assertIn("GDPR", extract_skills("Experience with GDPR compliance is required."))

    def test_upper_case_skill_list_line_is_kept(self):
        extracted = extract_skills("Requirements:\nGDPR, SAP\n")
        self.assertIn("GDPR", extracted)
        self.assertIn("SAP", extracted)
