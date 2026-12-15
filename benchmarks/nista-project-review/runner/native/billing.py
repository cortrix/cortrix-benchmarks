"""Native-arm request reservations in the same spend ledger as the application arm.

The ledger and its cap (PM_BUDGET_CAP_CNY) are the ones of pm_mvp.budget, so both arms count against one cap. A run may only
spend while its identifier is listed in window.json, which run_case.py opens for the duration of one question.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common  # noqa: E402

common.use_application()
from pm_mvp.budget import Ledger  # noqa: E402

MAX_OUTPUT_TOKENS = 8192
MAX_REQUESTS_PER_QUESTION = 40


class Billing:
    def __init__(self, window):
        self.window = Path(window)
        self.ledger = Ledger(common.pm_data_dir() / 'budget.sqlite')

    def reserve(self, request_id, run_id):
        config = json.loads(self.window.read_text())
        if not config['paid_calls_allowed'] or run_id not in config['allowed_runs']:
            raise PermissionError('The native window is closed for this run')
        return self.ledger.reserve(request_id, run_id, MAX_OUTPUT_TOKENS, max_requests=MAX_REQUESTS_PER_QUESTION)

    def settle(self, request_id, usage):
        self.ledger.settle(request_id, usage)


def normalize_usage(usage, messages):
    """Map the provider's usage object to prompt and completion token counts (cache hits counted as input at full price)."""
    if not isinstance(usage, dict):
        return None
    if not messages:
        return usage
    if type(usage.get('input_tokens')) is not int or type(usage.get('output_tokens')) is not int:
        return None
    return {'prompt_tokens': sum(usage.get(k, 0) for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')),
            'completion_tokens': usage['output_tokens'], 'provider_usage': usage}
