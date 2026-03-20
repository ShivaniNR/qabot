"""Test orchestrator — wires all components together."""

import logging
import os

import click
from dotenv import load_dotenv

from browser_use import BrowserProfile, BrowserSession
from browser_use.llm.base import BaseChatModel

from qabot.config import AppConfig
from qabot.models import FullReport
from qabot.report.collector import ResultCollector
from qabot.report.generator import generate_report

logger = logging.getLogger(__name__)

load_dotenv()


def get_llm(model: str | None = None) -> BaseChatModel:
	"""Get LLM instance from model name or environment auto-detection.

	Priority: explicit model name > GOOGLE_API_KEY > OPENAI_API_KEY > ANTHROPIC_API_KEY
	"""
	from browser_use.llm import ChatAnthropic, ChatGoogle, ChatOpenAI

	if model:
		return _llm_from_model_name(model)

	# Auto-detect from environment
	if os.environ.get('GOOGLE_API_KEY'):
		return ChatGoogle(model='gemini-2.0-flash')

	if os.environ.get('OPENAI_API_KEY'):
		return ChatOpenAI(model='gpt-4.1-mini')

	if os.environ.get('ANTHROPIC_API_KEY'):
		return ChatAnthropic(model='claude-sonnet-4-20250514')

	raise ValueError(
		'No LLM configured. Set one of: GOOGLE_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY'
	)


def _llm_from_model_name(model: str) -> BaseChatModel:
	"""Instantiate the right provider based on model name."""
	from browser_use.llm import ChatAnthropic, ChatGoogle, ChatOpenAI

	model_lower = model.lower()

	# Google models
	if 'gemini' in model_lower:
		return ChatGoogle(model=model)

	# Anthropic models
	if 'claude' in model_lower:
		return ChatAnthropic(model=model)

	# Default to OpenAI (covers gpt-*, o1, o3, o4, etc.)
	return ChatOpenAI(model=model)


async def run_orchestrator(
	config: AppConfig,
	llm_model: str | None = None,
	ci: bool = False,
	fail_on: str = 'critical',
	json_output: bool = False,
	rediscover: bool = False,
) -> int:
	"""Run the full test orchestration.

	Returns exit code: 0 if all pass, 1 if bugs at or above fail_on severity.
	"""
	# Initialize LLM
	try:
		llm = get_llm(model=llm_model)
	except ValueError as e:
		click.echo(f'Error: {e}', err=True)
		return 1

	click.echo(f'Target:      {config.url}')
	click.echo(f'LLM:         {llm_model or "auto-detected"}')
	click.echo(f'Tests:       {len(config.tests)} directed test(s)')
	click.echo(f'Adversarial: {"enabled" if config.adversarial.enabled else "disabled"}')
	click.echo()

	browser_profile = BrowserProfile(headless=False)

	# Build auth context string from config
	auth_context = _build_auth_context(config)
	if auth_context:
		click.echo(f'Auth:        credentials provided for {config.auth.login_url}')

	# Initialize collector
	collector = ResultCollector(url=config.url)

	# Phase 1: Discovery (fresh browser session)
	click.echo('Phase 1: Discovery')
	sitemap = await _run_discovery(config, llm, browser_profile, rediscover, auth_context)
	collector.sitemap = sitemap
	if sitemap.routes:
		click.echo(f'  Found {len(sitemap.routes)} route(s), {len(sitemap.forms)} form(s)')
	else:
		click.echo('  No routes discovered (will proceed anyway)')
	click.echo()

	# Phase 2: Directed tests (fresh browser session per test)
	if config.tests:
		click.echo(f'Phase 2: Directed Tests ({len(config.tests)} test(s))')
		directed_results = await _run_directed(config, llm, browser_profile, sitemap, auth_context)
		collector.add_directed_results(directed_results)
		passed = sum(1 for r in directed_results if r.verdict.value == 'pass')
		click.echo(f'  Results: {passed}/{len(directed_results)} passed')
		click.echo()

	# Phase 3: Adversarial (fresh browser session)
	if config.adversarial.enabled:
		click.echo(f'Phase 3: Adversarial Testing (max {config.adversarial.max_steps} steps)')
		findings = await _run_adversarial(config, llm, browser_profile, sitemap, auth_context)
		collector.add_adversarial_findings(findings)
		click.echo(f'  Found {len(findings)} bug(s)')
		click.echo()

	# Build report
	report = collector.build_report()

	# Output results
	if json_output:
		click.echo(report.model_dump_json(indent=2))
	elif ci:
		collector.print_summary()
	else:
		report_path = generate_report(report, open_browser=True)
		click.echo(f'Report: {report_path.resolve()}')

	# Determine exit code
	if report.has_bugs_at_severity(fail_on):
		return 1
	return 0


def _build_auth_context(config: AppConfig) -> str:
	"""Build auth context string from config for injection into agent tasks."""
	if not config.auth or not config.auth.credentials:
		return ''

	creds = config.auth.credentials
	fields = ', '.join(f'{k}={v}' for k, v in creds.items())
	return (
		f'\n\n## Authentication\n'
		f'Login page: {config.auth.login_url}\n'
		f'Credentials: {fields}\n'
		f'Log in first before testing to access authenticated pages.'
	)


async def _run_discovery(config, llm, browser_profile, rediscover, auth_context=''):
	"""Run the discovery phase with a fresh browser session."""
	from qabot.modes.discovery import run_discovery

	browser_session = BrowserSession(browser_profile=browser_profile)
	return await run_discovery(
		url=config.url,
		llm=llm,
		browser_session=browser_session,
		discovery_config=config.discovery,
		force_rediscover=rediscover,
		auth_context=auth_context,
	)


async def _run_directed(config, llm, browser_profile, sitemap, auth_context=''):
	"""Run directed tests, each with a fresh browser session."""
	from qabot.modes.directed import run_directed_tests

	return await run_directed_tests(
		test_cases=config.tests,
		url=config.url,
		llm=llm,
		browser_profile=browser_profile,
		sitemap=sitemap,
		auth_context=auth_context,
	)


async def _run_adversarial(config, llm, browser_profile, sitemap, auth_context=''):
	"""Run adversarial testing with a fresh browser session."""
	from qabot.modes.adversarial import run_adversarial

	browser_session = BrowserSession(browser_profile=browser_profile)
	return await run_adversarial(
		url=config.url,
		llm=llm,
		browser_session=browser_session,
		adversarial_config=config.adversarial,
		sitemap=sitemap,
		app_description=config.description,
		auth_context=auth_context,
	)
