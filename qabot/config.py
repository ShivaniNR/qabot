"""Configuration loading and validation."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class TestCase(BaseModel):
	"""A single directed test case."""

	model_config = ConfigDict(extra='forbid')

	name: str
	flow: str


class AdversarialConfig(BaseModel):
	"""Adversarial mode settings."""

	model_config = ConfigDict(extra='forbid')

	enabled: bool = True
	focus: list[str] = Field(default_factory=list)
	max_steps: int = 50


class DiscoveryConfig(BaseModel):
	"""Discovery phase settings."""

	model_config = ConfigDict(extra='forbid')

	cache: bool = True
	max_age: str = '24h'


class AuthConfig(BaseModel):
	"""Authentication credentials for the app under test."""

	model_config = ConfigDict(extra='forbid')

	login_url: str = '/login'
	credentials: dict[str, str] = Field(default_factory=dict)


class AppConfig(BaseModel):
	"""Root configuration model loaded from qabot.yaml."""

	model_config = ConfigDict(extra='forbid')

	url: str
	description: str = ''
	auth: AuthConfig | None = None
	tests: list[TestCase] = Field(default_factory=list)
	adversarial: AdversarialConfig = Field(default_factory=AdversarialConfig)
	discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)


def load_config(config_path: str | Path) -> AppConfig:
	"""Load and validate qabot.yaml config file."""
	path = Path(config_path)
	if not path.exists():
		raise FileNotFoundError(f'Config file not found: {path}')

	with open(path) as f:
		raw = yaml.safe_load(f)

	if raw is None:
		raise ValueError(f'Config file is empty: {path}')

	# Allow top-level 'app' key or flat structure
	if 'app' in raw:
		app_data = raw.pop('app')
		raw = {**app_data, **raw}

	return AppConfig(**raw)
