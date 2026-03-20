"""Shared Pydantic models for qabot."""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class SiteMap(BaseModel):
	"""Discovered structure of the target web app."""

	model_config = ConfigDict(extra='forbid')

	base_url: str
	routes: list[str] = Field(default_factory=list, description='All discovered URLs')
	forms: list[str] = Field(default_factory=list, description='Pages containing form elements')
	auth_required: list[str] = Field(default_factory=list, description='Pages that redirect to login')
	public: list[str] = Field(default_factory=list, description='Freely accessible pages')


class Severity(str, Enum):
	"""Bug severity levels."""

	CRITICAL = 'critical'
	MAJOR = 'major'
	MINOR = 'minor'


class Verdict(str, Enum):
	"""Test case verdict."""

	PASS = 'pass'
	FAIL = 'fail'


class StepRecord(BaseModel):
	"""A single step recorded during test execution."""

	model_config = ConfigDict(extra='forbid')

	action: str = Field(description='What the agent did')
	observation: str = Field(default='', description='What the agent observed after the action')
	screenshot: str | None = Field(default=None, description='Path to screenshot file')


class TestResult(BaseModel):
	"""Result of a single directed test case."""

	model_config = ConfigDict(extra='forbid')

	name: str
	flow: str = Field(description='The original test case description')
	verdict: Verdict
	steps: list[StepRecord] = Field(default_factory=list)
	expected: str = Field(default='', description='What was expected')
	actual: str = Field(default='', description='What actually happened')
	severity: Severity | None = Field(default=None, description='Only set on FAIL')
	reproduction: list[str] = Field(default_factory=list, description='Ordered repro steps')


class AdversarialFinding(BaseModel):
	"""A bug found during adversarial exploration."""

	model_config = ConfigDict(extra='forbid')

	title: str
	severity: Severity
	description: str
	reproduction: list[str] = Field(default_factory=list)
	screenshots: list[str] = Field(default_factory=list)


class FullReport(BaseModel):
	"""Complete test run report combining both modes."""

	model_config = ConfigDict(extra='forbid')

	url: str
	sitemap: SiteMap | None = None
	directed_results: list[TestResult] = Field(default_factory=list)
	adversarial_findings: list[AdversarialFinding] = Field(default_factory=list)

	@property
	def total_tests(self) -> int:
		return len(self.directed_results)

	@property
	def passed(self) -> int:
		return sum(1 for r in self.directed_results if r.verdict == Verdict.PASS)

	@property
	def failed(self) -> int:
		return sum(1 for r in self.directed_results if r.verdict == Verdict.FAIL)

	def has_bugs_at_severity(self, threshold: str) -> bool:
		"""Check if any bugs exist at or above the given severity threshold."""
		severity_order = [Severity.MINOR, Severity.MAJOR, Severity.CRITICAL]
		threshold_severity = Severity(threshold)
		threshold_idx = severity_order.index(threshold_severity)
		qualifying = severity_order[threshold_idx:]

		# Check directed test failures
		for r in self.directed_results:
			if r.verdict == Verdict.FAIL and r.severity in qualifying:
				return True

		# Check adversarial findings
		for f in self.adversarial_findings:
			if f.severity in qualifying:
				return True

		return False
