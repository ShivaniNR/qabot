"""HTML report generator — produces a self-contained report file."""

import logging
import webbrowser
from pathlib import Path

from jinja2 import Template

from qabot.models import FullReport

logger = logging.getLogger(__name__)

TEMPLATE_PATH = Path(__file__).parent / 'template.html'
REPORT_DIR = Path('qabot-report')
REPORT_FILE = REPORT_DIR / 'index.html'


def generate_report(report: FullReport, open_browser: bool = True) -> Path:
	"""Generate an HTML report from a FullReport and write it to disk.

	Args:
		report: The complete test report.
		open_browser: If True, open the report in the default browser.

	Returns:
		Path to the generated report file.
	"""
	REPORT_DIR.mkdir(parents=True, exist_ok=True)

	template_text = TEMPLATE_PATH.read_text(encoding='utf-8')
	template = Template(template_text)

	html = template.render(
		url=report.url,
		passed=report.passed,
		failed=report.failed,
		adversarial_count=len(report.adversarial_findings),
		directed_results=report.directed_results,
		adversarial_findings=report.adversarial_findings,
		sitemap=report.sitemap,
	)

	REPORT_FILE.write_text(html, encoding='utf-8')
	logger.info(f'Report written to {REPORT_FILE}')

	if open_browser:
		abs_path = REPORT_FILE.resolve()
		webbrowser.open(f'file:///{abs_path}')
		logger.info('Opened report in browser')

	return REPORT_FILE
