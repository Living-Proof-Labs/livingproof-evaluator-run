# SPDX-License-Identifier: Apache-2.0

"""Run Integrity evaluator: test-system status for a verification run.

Completeness 1.1.0 checks the one trial named by the evidence manifest, including its
observation digest, and with media the recording media.json lists for that trial. Pins,
plan-conformance, termination and recording follow; the ones that do not compare
everything list what they left out in not_checked. It never grades the robot.
"""

from livingproof_evaluator_run.evaluate import evaluate, evaluate_evidence

__all__ = ["evaluate", "evaluate_evidence"]
