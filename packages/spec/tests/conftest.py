"""Make the spec package importable when the suite runs standalone (no install).

A plain ``python -m pytest`` from ``packages/spec/`` must work with pytest alone,
as the contracts' CI job and their release run it (framework ADR 0235), so the
accessor package is put on ``sys.path`` directly rather than requiring an
editable install first.
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
