"""Result collector — gathers and structures all test outcomes."""

import base64
import logging
from pathlib import Path

from qabot.models import (
	AdversarialFinding,
	FullReport,
	SiteMap,
	TestResult,
)

logger = logging.getLogger(__name__)

REPORT_DIR = Path('qabot-report')
SCREENSHOTS_DIR = REPORT_DIR / 'screenshots'


class ResultCollector:
	"""Collects results from both testing modes and prepares them for report generation."""

	def __init__(self, url: str, sitemap: SiteMap | None = None):
		self.url = url
		self.sitemap = sitemap
		self._directed_results: list[TestResult] = []
		self._adversarial_findings: list[AdversarialFinding] = []

	def add_directed_results(self, results: list[TestResult]) -> None:
		"""Add directed test results."""
		self._directed_results.extend(results)
		logger.info(f'Collected {len(results)} directed test result(s)')

	def add_adversarial_findings(self, findings: list[AdversarialFinding]) -> None:
		"""Add adversarial findings."""
		self._adversarial_findings.extend(findings)
		logger.info(f'Collected {len(findings)} adversarial finding(s)')

	def build_report(self) -> FullReport:
		"""Build the final FullReport from all collected results."""
		report = FullReport(
			url=self.url,
			sitemap=self.sitemap,
			directed_results=self._directed_results,
			adversarial_findings=self._adversarial_findings,
		)

		logger.info(
			f'Report built: {report.total_tests} tests '
			f'({report.passed} passed, {report.failed} failed), '
			f'{len(report.adversarial_findings)} adversarial finding(s)'
		)

		return report

	def save_screenshot(self, screenshot_b64: str, name: str) -> str:
		"""Save a base64-encoded screenshot to disk and return the file path."""
		SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

		file_path = SCREENSHOTS_DIR / f'{name}.png'
		file_path.write_bytes(base64.b64decode(screenshot_b64))

		logger.debug(f'Saved screenshot: {file_path}')
		return str(file_path)

	def print_summary(self) -> None:
		"""Print a text summary to stdout for CI mode."""
		report = self.build_report()

		print(f'\n{"=" * 60}')
		print(f'  qabot results — {report.url}')
		print(f'{"=" * 60}')

		# Directed results
		if report.directed_results:
			print(f'\n  Directed Tests: {report.passed}/{report.total_tests} passed')
			print(f'  {"-" * 40}')
			for r in report.directed_results:
				icon = 'PASS' if r.verdict.value == 'pass' else 'FAIL'
				severity = f' [{r.severity.value}]' if r.severity else ''
				print(f'  {icon}{severity}  {r.name}')
				if r.verdict.value == 'fail' and r.actual:
					print(f'         {r.actual[:80]}')

		# Adversarial findings
		if report.adversarial_findings:
			print(f'\n  Adversarial Findings: {len(report.adversarial_findings)} bug(s)')
			print(f'  {"-" * 40}')
			for f in report.adversarial_findings:
				print(f'  [{f.severity.value.upper()}]  {f.title}')
				if f.description:
					print(f'         {f.description[:80]}')

		if not report.directed_results and not report.adversarial_findings:
			print('\n  No tests were run.')

		print(f'\n{"=" * 60}\n')
