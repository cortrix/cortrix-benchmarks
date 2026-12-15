"""Runtime locations, ports and budget limits, all read from environment variables.

PM_DATA_DIR            data directory (database, ledger, evidence files)        default: ./pm-data
PM_CORE_URL            Cortrix server base URL                                  default: http://127.0.0.1:19460
PM_APP_URL             base URL of this application (used by the Harness plugin) default: http://127.0.0.1:8846
PM_PROXY_URL           base URL of the model proxy                              default: http://127.0.0.1:8847
PM_BUDGET_CAP_CNY      spend cap for the model proxy ledger, in CNY             default: 100
PM_BUDGET_STOP_FRACTION fraction of the cap at which the benchmark runner stops default: 0.8
"""
import os
from decimal import Decimal
from pathlib import Path

CODE_DIR = Path(os.environ.get('PM_CODE_DIR', Path(__file__).resolve().parents[1]))
CORE_URL = os.environ.get('PM_CORE_URL', 'http://127.0.0.1:19460').rstrip('/')
APP_URL = os.environ.get('PM_APP_URL', 'http://127.0.0.1:8846').rstrip('/')
PROXY_URL = os.environ.get('PM_PROXY_URL', 'http://127.0.0.1:8847').rstrip('/')


def budget_cap_micros():
    cap = Decimal(os.environ.get('PM_BUDGET_CAP_CNY', '100'))
    if cap <= 0:
        raise ValueError('PM_BUDGET_CAP_CNY must be positive')
    return int(cap * 1_000_000)


def budget_stop_fraction():
    value = Decimal(os.environ.get('PM_BUDGET_STOP_FRACTION', '0.8'))
    if not 0 < value <= 1:
        raise ValueError('PM_BUDGET_STOP_FRACTION must be in (0, 1]')
    return value
