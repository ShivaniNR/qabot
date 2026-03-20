"""Directed testing mode — runs specific test cases from config."""

import json
import logging
from pathlib import Path

from browser_use import Agent, BrowserProfile, BrowserSession
from browser_use.llm.base import BaseChatModel

from qabot.config import TestCase
from qabot.models import Severity, SiteMap, StepRecord, TestResult, Verdict

logger = logging.getLogger(__name__)

DIRECTED_PROMPT = (Path(__file__).parent.parent / 'prompts' / 'directed.md').read_text()


async def run_directed_tests(
	test_cases: list[TestCase],
	url: str,
	llm: BaseChatModel,
	browser_profile: BrowserProfile,
	sitemap: SiteMap | None = None,
	auth_context: str = '',
) -> list[TestResult]:
	"""Run all directed test cases sequentially.

	Each test gets a fresh browser session to avoid CDP state corruption.
	Returns a list of TestResult objects.
	"""
	results: list[TestResult] = []

	for i, test_case in enumerate(test_cases):
		logger.info(f'Running test {i + 1}/{len(test_cases)}: {test_case.name}')

		result = await _run_single_test(test_case, url, llm, browser_profile, sitemap, auth_context)
		results.append(result)

		_log_result(i + 1, len(test_cases), result)

	return results


async def _run_single_test(
	test_case: TestCase,
	url: str,
	llm: BaseChatModel,
	browser_profile: BrowserProfile,
	sitemap: SiteMap | None,
	auth_context: str = '',
) -> TestResult:
	"""Run a single directed test case and return the result."""
	# Build context for the agent
	sitemap_context = ''
	if sitemap:
		sitemap_context = f'\n\nKnown app routes: {", ".join(sitemap.routes)}'

	auth_hint = ''
	if auth_context:
		auth_hint = f'\n{auth_context}\nIf the test requires authentication, log in first using these credentials.'

	task = (
		f'Test case: {test_case.name}\n'
		f'App URL: {url}\n'
		f'Test flow: {test_case.flow}'
		f'{sitemap_context}'
		f'{auth_hint}'
	)

	# Fresh browser session per test
	browser_session = BrowserSession(browser_profile=browser_profile)

	agent = Agent(
		task=task,
		llm=llm,
		browser_session=browser_session,
		extend_system_message=DIRECTED_PROMPT,
		use_vision=True,
		max_actions_per_step=3,
		use_judge=False,
		enable_planning=False,
	)

	try:
		result = await agent.run(max_steps=15)
		return _parse_test_result(test_case, result)
	except Exception as e:
		logger.error(f'Test "{test_case.name}" crashed: {e}')
		return TestResult(
			name=test_case.name,
			flow=test_case.flow,
			verdict=Verdict.FAIL,
			severity=Severity.CRITICAL,
			expected=test_case.flow,
			actual=f'Agent crashed with error: {str(e)}',
			reproduction=[f'1. Attempted: {test_case.flow}', f'2. Error: {str(e)}'],
		)


def _parse_test_result(test_case: TestCase, agent_result) -> TestResult:
	"""Parse the agent's final output into a TestResult."""
	final_output = agent_result.final_result() if agent_result else None

	if not final_output:
		return TestResult(
			name=test_case.name,
			flow=test_case.flow,
			verdict=Verdict.FAIL,
			severity=Severity.MAJOR,
			expected=test_case.flow,
			actual='Agent returned no output — may have timed out or gotten stuck',
		)

	# Try to parse JSON from output
	try:
		text = str(final_output)
		json_start = text.find('{')
		json_end = text.rfind('}') + 1
		if json_start >= 0 and json_end > json_start:
			data = json.loads(text[json_start:json_end])
			return _build_result_from_json(test_case, data)
	except (json.JSONDecodeError, KeyError) as e:
		logger.warning(f'Failed to parse test output as JSON: {e}')

	# Fallback: treat raw text as observation, infer verdict from keywords
	text_lower = str(final_output).lower()
	is_fail = any(word in text_lower for word in ['fail', 'error', 'broken', 'crash', 'bug', '500'])

	return TestResult(
		name=test_case.name,
		flow=test_case.flow,
		verdict=Verdict.FAIL if is_fail else Verdict.PASS,
		severity=Severity.MAJOR if is_fail else None,
		expected=test_case.flow,
		actual=str(final_output),
	)


def _build_result_from_json(test_case: TestCase, data: dict) -> TestResult:
	"""Build a TestResult from parsed JSON data."""
	verdict_str = data.get('verdict', 'fail').lower()
	verdict = Verdict.PASS if verdict_str == 'pass' else Verdict.FAIL

	# Parse steps
	steps = []
	for step_data in data.get('steps', []):
		steps.append(StepRecord(
			action=step_data.get('action', ''),
			observation=step_data.get('observation', ''),
		))

	# Parse severity (only on fail)
	severity = None
	if verdict == Verdict.FAIL:
		severity_str = data.get('severity', 'major').lower()
		try:
			severity = Severity(severity_str)
		except ValueError:
			severity = Severity.MAJOR

	# Parse reproduction steps
	reproduction = data.get('reproduction', [])

	return TestResult(
		name=test_case.name,
		flow=test_case.flow,
		verdict=verdict,
		steps=steps,
		expected=data.get('expected', test_case.flow),
		actual=data.get('actual', ''),
		severity=severity,
		reproduction=reproduction,
	)



def _log_result(index: int, total: int, result: TestResult) -> None:
	"""Log a test result."""
	icon = '✓' if result.verdict == Verdict.PASS else '✗'
	severity_str = f' [{result.severity.value}]' if result.severity else ''
	logger.info(f'  {icon} ({index}/{total}) {result.name}: {result.verdict.value.upper()}{severity_str}')
	if result.verdict == Verdict.FAIL and result.actual:
		logger.info(f'    Actual: {result.actual}')
