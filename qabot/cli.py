"""CLI entry point for qabot."""

import asyncio
import sys
from pathlib import Path

import click

from qabot.config import load_config


@click.group()
@click.version_option(version='0.1.0')
def main():
	"""qabot - Adversarial QA agent for web apps."""
	pass


@main.command()
@click.argument('url')
@click.option('--config', '-c', 'config_path', type=click.Path(exists=True), help='Path to qabot.yaml config file.')
@click.option('--llm', default=None, help='LLM model to use (e.g., gemini-flash-latest, gpt-4.1-mini).')
@click.option('--adversarial/--no-adversarial', default=False, help='Enable adversarial testing after directed tests.')
@click.option('--max-steps', type=int, default=None, help='Max steps for adversarial mode.')
@click.option('--rediscover', is_flag=True, default=False, help='Force re-run discovery even if cache exists.')
@click.option('--ci', is_flag=True, default=False, help='CI mode: no browser open, summary to stdout.')
@click.option('--fail-on', type=click.Choice(['critical', 'major', 'minor']), default='critical', help='Exit with code 1 if bugs at or above this severity.')
@click.option('--json-output', is_flag=True, default=False, help='Output results as JSON to stdout.')
def test(url, config_path, llm, adversarial, max_steps, rediscover, ci, fail_on, json_output):
	"""Run directed tests (and optionally adversarial) against a URL.

	URL is the target web app (e.g., http://localhost:3000).
	"""
	config = None
	if config_path:
		try:
			config = load_config(config_path)
		except (FileNotFoundError, ValueError) as e:
			click.echo(f'Error loading config: {e}', err=True)
			sys.exit(1)

		# Override URL from CLI if config has one
		if not config.url:
			config.url = url
	else:
		# No config file — need at least URL
		from qabot.config import AppConfig
		config = AppConfig(url=url)

	# Apply CLI overrides
	if adversarial:
		config.adversarial.enabled = True
	if max_steps is not None:
		config.adversarial.max_steps = max_steps
	if rediscover:
		config.discovery.cache = False

	exit_code = asyncio.run(_run(config, llm, rediscover, ci, fail_on, json_output))
	sys.exit(exit_code)


@main.command()
@click.argument('url')
@click.option('--llm', default=None, help='LLM model to use.')
@click.option('--describe', '-d', default='', help='Brief description of the app.')
@click.option('--max-steps', type=int, default=50, help='Max steps for exploration.')
@click.option('--focus', '-f', multiple=True, help='Areas to focus on (e.g., auth, forms, checkout).')
@click.option('--auth', multiple=True, help='Login credentials as key=value (e.g., --auth email=test@test.com --auth password=secret).')
@click.option('--login-url', default='/login', help='Login page path (default: /login).')
@click.option('--rediscover', is_flag=True, default=False, help='Force re-run discovery.')
@click.option('--ci', is_flag=True, default=False, help='CI mode.')
@click.option('--fail-on', type=click.Choice(['critical', 'major', 'minor']), default='critical', help='Severity threshold for exit code.')
@click.option('--json-output', is_flag=True, default=False, help='Output results as JSON.')
def explore(url, llm, describe, max_steps, focus, auth, login_url, rediscover, ci, fail_on, json_output):
	"""Run adversarial-only exploration against a URL.

	URL is the target web app (e.g., http://localhost:3000).
	"""
	from qabot.config import AdversarialConfig, AppConfig, AuthConfig

	auth_config = None
	if auth:
		credentials = {}
		for pair in auth:
			if '=' not in pair:
				click.echo(f'Error: --auth must be key=value format, got: {pair}', err=True)
				sys.exit(1)
			key, value = pair.split('=', 1)
			credentials[key] = value
		auth_config = AuthConfig(
			login_url=login_url,
			credentials=credentials,
		)

	config = AppConfig(
		url=url,
		description=describe,
		auth=auth_config,
		adversarial=AdversarialConfig(
			enabled=True,
			focus=list(focus),
			max_steps=max_steps,
		),
	)

	exit_code = asyncio.run(_run(config, llm, rediscover, ci, fail_on, json_output))
	sys.exit(exit_code)


async def _run(config, llm_model, rediscover, ci, fail_on, json_output):
	"""Run the full test orchestration. Returns exit code."""
	from qabot.orchestrator import run_orchestrator

	return await run_orchestrator(
		config=config,
		llm_model=llm_model,
		ci=ci,
		fail_on=fail_on,
		json_output=json_output,
		rediscover=rediscover,
	)


if __name__ == '__main__':
	main()
