import unittest
from unittest.mock import patch

from sandbox_workflow import usgs_waterdata


class RateLimited(Exception):
    """Stand-in named like dataretrieval's 429 error."""


class HTTPError(Exception):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


class TestAccessGuidance(unittest.TestCase):
    def test_rate_limit_without_a_key_gives_the_setup_steps(self):
        with patch.dict("os.environ", {}, clear=True):
            guidance = usgs_waterdata.access_guidance(
                RateLimited("429: Too many requests made.")
            )

        self.assertIn("without an API key", guidance)
        self.assertIn("Each user needs their own free USGS API key", guidance)
        self.assertIn("https://api.waterdata.usgs.gov/signup/", guidance)
        self.assertIn('export API_USGS_PAT="your-key"', guidance)
        self.assertIn("sandbox_settings.sh", guidance)
        self.assertIn("source ./sandbox_activate.sh", guidance)

    def test_rate_limit_with_a_key_says_to_wait(self):
        guidance = usgs_waterdata.access_guidance(
            RateLimited("429: Too many requests made."), api_key="my-key"
        )

        self.assertIn("hourly limit for your API key", guidance)
        self.assertIn("1,000 requests per hour", guidance)
        self.assertNotIn("Register at", guidance)

    def test_refused_key_says_to_check_or_replace_it(self):
        guidance = usgs_waterdata.access_guidance(
            HTTPError("403: Query request denied.", status_code=403), api_key="typo"
        )

        self.assertIn("refused the API key in API_USGS_PAT", guidance)
        self.assertIn("mistyped, expired, or revoked", guidance)

    def test_denied_without_a_key_gives_the_setup_steps(self):
        guidance = usgs_waterdata.access_guidance(
            HTTPError("403: Query request denied.", status_code=403), api_key=""
        )

        self.assertIn("no API key is set", guidance)
        self.assertIn("Register at", guidance)

    def test_a_blank_key_counts_as_no_key(self):
        guidance = usgs_waterdata.access_guidance(
            RateLimited("429: Too many requests made."), api_key="   "
        )

        self.assertIn("without an API key", guidance)

    def test_other_errors_get_no_access_guidance(self):
        for error in (
            HTTPError("404: Not Found.", status_code=404),
            ValueError("USGS streamflow for gage 04290500 is in m^3/s"),
            ConnectionError("timed out"),
        ):
            with self.subTest(error=error):
                self.assertIsNone(usgs_waterdata.access_guidance(error, api_key=""))

    def test_access_problem_is_found_in_the_exception_chain(self):
        try:
            try:
                raise RateLimited("429: Too many requests made.")
            except RateLimited as error:
                raise RuntimeError("chunk interrupted") from error
        except RuntimeError as wrapped:
            self.assertEqual(usgs_waterdata.access_problem(wrapped), "rate_limited")
            self.assertTrue(usgs_waterdata.is_rate_limited(wrapped))


if __name__ == "__main__":
    unittest.main()
