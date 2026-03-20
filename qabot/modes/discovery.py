"""Discovery phase — maps the target app's structure before testing."""

import hashlib
import json
import logging
import time
from pathlib import Path

from browser_use import Agent, BrowserSession
from browser_use.llm.base import BaseChatModel

from qabot.config import DiscoveryConfig
from qabot.models import SiteMap

logger = logging.getLogger(__name__)

CACHE_DIR = Path('.qabot')
CACHE_FILE = 'sitemap.json'

DISCOVERY_PROMPT = (Path(__file__).parent.parent / 'prompts' / 'discovery.md').read_text()


def _parse_max_age(max_age: str) -> int:
	"""Parse a max_age string like '24h', '30m', '7d' into seconds."""
	value = int(max_age[:-1])
	unit = max_age[-1].lower()
	multipliers = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}
	if unit not in multipliers:
		raise ValueError(f'Invalid max_age unit: {unit}. Use s, m, h, or d.')
	return value * multipliers[unit]


def _cache_key(url: str) -> str:
	"""Generate a cache filename based on target URL."""
	url_hash = hashlib.md5(url.encode()).hexdigest()[:8]
	return f'sitemap_{url_hash}.json'


def _load_cached_sitemap(url: str, max_age: str) -> SiteMap | None:
	"""Load sitemap from cache if it exists and is fresh."""
	cache_path = CACHE_DIR / _cache_key(url)
	if not cache_path.exists():
		return None

	# Check freshness
	max_age_seconds = _parse_max_age(max_age)
	file_age = time.time() - cache_path.stat().st_mtime
	if file_age > max_age_seconds:
		logger.info(f'Sitemap cache expired ({file_age:.0f}s old, max {max_age_seconds}s)')
		return None

	try:
		data = json.loads(cache_path.read_text())
		sitemap = SiteMap(**data)
		logger.info(f'Loaded cached sitemap ({len(sitemap.routes)} routes, {file_age:.0f}s old)')
		return sitemap
	except (json.JSONDecodeError, Exception) as e:
		logger.warning(f'Failed to load cached sitemap: {e}')
		return None


def _save_sitemap_cache(sitemap: SiteMap) -> None:
	"""Save sitemap to cache."""
	CACHE_DIR.mkdir(exist_ok=True)
	cache_path = CACHE_DIR / _cache_key(sitemap.base_url)
	cache_path.write_text(sitemap.model_dump_json(indent=2))
	logger.info(f'Cached sitemap to {cache_path}')


async def run_discovery(
	url: str,
	llm: BaseChatModel,
	browser_session: BrowserSession,
	discovery_config: DiscoveryConfig,
	force_rediscover: bool = False,
	auth_context: str = '',
) -> SiteMap:
	"""Run the discovery phase to map the target app.

	Returns a SiteMap with all discovered routes, forms, and auth-gated pages.
	Uses cache if available and fresh, unless force_rediscover is True.
	"""
	# Try cache first
	if discovery_config.cache and not force_rediscover:
		cached = _load_cached_sitemap(url, discovery_config.max_age)
		if cached is not None:
			return cached

	logger.info(f'Running discovery on {url}')

	discovery_task = f'Discover and map all pages on this web app: {url}'
	if auth_context:
		discovery_task += f'\n{auth_context}\nLog in first, then discover all pages including authenticated ones.'

	agent = Agent(
		task=discovery_task,
		llm=llm,
		browser_session=browser_session,
		extend_system_message=DISCOVERY_PROMPT,
		use_vision=True,
		max_actions_per_step=3,
		use_judge=False,
		enable_planning=False,
	)

	result = await agent.run(max_steps=8)

	# Parse the agent's output into a SiteMap
	sitemap = _parse_discovery_result(url, result)

	# Cache for next time
	if discovery_config.cache:
		_save_sitemap_cache(sitemap)

	return sitemap


def _parse_discovery_result(url: str, result) -> SiteMap:
	"""Parse the agent's final output into a SiteMap model."""
	final_output = result.final_result() if result else None

	if not final_output:
		logger.warning('Discovery agent returned no output, using empty sitemap')
		return SiteMap(base_url=url)

	# Try to parse as JSON from the agent's output
	try:
		# The output might contain markdown code blocks, extract JSON
		text = str(final_output)
		json_start = text.find('{')
		json_end = text.rfind('}') + 1
		if json_start >= 0 and json_end > json_start:
			data = json.loads(text[json_start:json_end])
			return SiteMap(
				base_url=url,
				routes=data.get('routes', []),
				forms=data.get('forms', []),
				auth_required=data.get('auth_required', []),
				public=data.get('public', []),
			)
	except (json.JSONDecodeError, KeyError) as e:
		logger.warning(f'Failed to parse discovery output as JSON: {e}')

	# Fallback: return sitemap with just the base URL
	logger.warning('Using fallback sitemap with base URL only')
	return SiteMap(base_url=url, routes=['/'], public=['/'])
