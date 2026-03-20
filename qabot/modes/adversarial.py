"""Adversarial testing mode — free exploration to find bugs."""

import json
import logging
import re
from pathlib import Path

from browser_use import Agent, BrowserSession
from browser_use.llm.base import BaseChatModel

from qabot.config import AdversarialConfig
from qabot.models import AdversarialFinding, Severity, SiteMap

logger = logging.getLogger(__name__)

ADVERSARIAL_PROMPT = (Path(__file__).parent.parent / 'prompts' / 'adversarial.md').read_text()


async def run_adversarial(
	url: str,
	llm: BaseChatModel,
	browser_session: BrowserSession,
	adversarial_config: AdversarialConfig,
	sitemap: SiteMap | None = None,
	app_description: str = '',
	auth_context: str = '',
) -> list[AdversarialFinding]:
	"""Run adversarial exploration against the target app.

	The agent freely explores and tries to break the app using various
	attack strategies. Returns a list of findings.
	"""
	logger.info(f'Starting adversarial testing on {url} (max {adversarial_config.max_steps} steps)')

	# Build context
	sitemap_context = ''
	if sitemap:
		sitemap_context = (
			f'\n\n## Site Map\n'
			f'Routes: {", ".join(sitemap.routes)}\n'
			f'Pages with forms: {", ".join(sitemap.forms)}\n'
			f'Auth-required pages: {", ".join(sitemap.auth_required)}\n'
			f'Public pages: {", ".join(sitemap.public)}'
		)

	focus_context = ''
	if adversarial_config.focus:
		focus_context = f'\n\n## Focus Areas\nPrioritize testing these areas: {", ".join(adversarial_config.focus)}'

	app_context = ''
	if app_description:
		app_context = f'\n\n## App Description\n{app_description}'

	task = (
		f'Break this web app: {url}\n'
		f'Explore the application and try to find bugs, vulnerabilities, and edge cases.'
		f'{app_context}'
		f'{auth_context}'
		f'{sitemap_context}'
		f'{focus_context}'
	)

	agent = Agent(
		task=task,
		llm=llm,
		browser_session=browser_session,
		extend_system_message=ADVERSARIAL_PROMPT,
		use_vision=True,
		max_actions_per_step=3,
		use_judge=False,
		enable_planning=False,
	)

	try:
		result = await agent.run(max_steps=adversarial_config.max_steps)
		findings = _parse_adversarial_result(result)
	except Exception as e:
		logger.error(f'Adversarial agent crashed: {e}')
		findings = [
			AdversarialFinding(
				title='Adversarial agent crashed',
				severity=Severity.MAJOR,
				description=f'The adversarial testing agent itself crashed with: {str(e)}',
				reproduction=[f'1. Run adversarial testing on {url}', f'2. Agent error: {str(e)}'],
			)
		]

	_log_findings(findings)
	return findings


def _parse_adversarial_result(agent_result) -> list[AdversarialFinding]:
	"""Parse the agent's final output into a list of AdversarialFindings.

	Tries three strategies in order:
	1. JSON with 'findings' array
	2. Markdown with ### sections containing severity keywords
	3. Raw text fallback (single finding)
	"""
	final_output = agent_result.final_result() if agent_result else None

	if not final_output:
		logger.warning('Adversarial agent returned no output')
		return []

	text = str(final_output)

	# Strategy 1: Try to parse JSON
	findings = _try_parse_json(text)
	if findings is not None:
		return findings

	# Strategy 2: Try to parse markdown sections
	findings = _extract_findings_from_markdown(text)
	if findings:
		return findings

	# Strategy 3: Raw text fallback
	return _extract_findings_from_text(text)


def _try_parse_json(text: str) -> list[AdversarialFinding] | None:
	"""Try to extract and parse a JSON findings block from text. Returns None on failure."""
	try:
		json_start = text.find('{')
		json_end = text.rfind('}') + 1
		if json_start >= 0 and json_end > json_start:
			json_str = text[json_start:json_end]
			try:
				data = json.loads(json_str)
			except json.JSONDecodeError:
				# LLM output may contain invalid escape sequences (e.g. \_ from unicode text)
				# Fix by escaping lone backslashes that aren't valid JSON escapes
				json_str = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', json_str)
				data = json.loads(json_str)
			if 'findings' in data:
				return _build_findings_from_json(data)
	except (json.JSONDecodeError, KeyError) as e:
		logger.warning(f'Failed to parse adversarial output as JSON: {e}')
	return None


def _build_findings_from_json(data: dict) -> list[AdversarialFinding]:
	"""Build findings from parsed JSON data."""
	findings = []

	for finding_data in data.get('findings', []):
		severity_str = finding_data.get('severity', 'major').lower()
		try:
			severity = Severity(severity_str)
		except ValueError:
			severity = Severity.MAJOR

		findings.append(AdversarialFinding(
			title=finding_data.get('title', 'Untitled finding'),
			severity=severity,
			description=finding_data.get('description', ''),
			reproduction=finding_data.get('reproduction', []),
		))

	areas = data.get('areas_tested', [])
	attempts = data.get('total_attempts', 0)
	if areas:
		logger.info(f'Areas tested: {", ".join(areas)} ({attempts} attempts)')

	return findings


def _extract_findings_from_markdown(text: str) -> list[AdversarialFinding]:
	"""Extract individual findings from markdown-formatted output.

	Parses ### sections that contain severity keywords (critical/major/minor)
	and builds structured findings from them.
	"""
	findings = []

	# Split on ### headings (numbered or not)
	sections = re.split(r'###\s+(?:\d+\.\s*)?', text)

	for section in sections[1:]:  # skip content before first ###
		section = section.strip()
		if not section:
			continue

		# Extract title (first line)
		lines = section.split('\n')
		title = lines[0].strip().rstrip('#').strip()

		section_lower = section.lower()

		# Determine severity from section content
		severity = _infer_severity(section_lower)

		# Skip sections that are clearly not findings (positive results, methodology, etc.)
		skip_keywords = ['positive', 'secure', 'working correctly', 'methodology', 'areas tested', 'overall', 'recommendations', 'assessment', 'robust', 'mostly secure']
		if any(kw in title.lower() for kw in skip_keywords):
			continue
		if any(kw in section_lower for kw in skip_keywords) and severity is None:
			continue

		if severity is None:
			continue

		# Extract description
		desc_lines = []
		repro_lines = []
		in_repro = False

		for line in lines[1:]:
			stripped = line.strip()
			if not stripped:
				continue
			# Detect reproduction/evidence sections
			if re.match(r'\*{0,2}(reproduction|repro|steps to reproduce|evidence)', stripped.lower()):
				in_repro = True
				continue
			if in_repro and re.match(r'^\d+\.', stripped):
				repro_lines.append(stripped)
			elif in_repro and stripped.startswith('- '):
				repro_lines.append(stripped.lstrip('- '))
			else:
				if stripped.startswith('**') and stripped.endswith('**'):
					continue  # skip label-only lines like **Severity: CRITICAL**
				desc_lines.append(stripped)

		description = ' '.join(desc_lines).strip()
		# Clean up markdown bold/italic
		description = re.sub(r'\*{1,2}(.*?)\*{1,2}', r'\1', description)

		if not description and not repro_lines:
			continue

		findings.append(AdversarialFinding(
			title=title,
			severity=severity,
			description=description[:1000] if description else title,
			reproduction=repro_lines if repro_lines else [],
		))

	return findings


def _infer_severity(text: str) -> Severity | None:
	"""Infer severity from text content."""
	if 'critical' in text:
		return Severity.CRITICAL
	if 'major' in text or 'high' in text:
		return Severity.MAJOR
	if 'minor' in text or 'low' in text or 'medium' in text:
		return Severity.MINOR
	return None


def _extract_findings_from_text(text: str) -> list[AdversarialFinding]:
	"""Last-resort fallback: create a single finding from raw text."""
	bug_keywords = ['bug', 'vulnerability', 'xss', 'injection', 'error', 'crash', 'broken', '500']
	text_lower = text.lower()

	if any(keyword in text_lower for keyword in bug_keywords):
		return [
			AdversarialFinding(
				title='Issues found (unstructured report)',
				severity=Severity.MAJOR,
				description=text[:2000],
				reproduction=['See full description for details'],
			)
		]

	return []


def _log_findings(findings: list[AdversarialFinding]) -> None:
	"""Log a summary of adversarial findings."""
	if not findings:
		logger.info('Adversarial testing: no bugs found')
		return

	logger.info(f'Adversarial testing: {len(findings)} bug(s) found')
	for finding in findings:
		icon = {'critical': '!!', 'major': '! ', 'minor': '. '}[finding.severity.value]
		logger.info(f'  {icon} [{finding.severity.value.upper()}] {finding.title}')
