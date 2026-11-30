"""Offline structural evaluation across every built-in template and both recruitment stages.

This checks invariant reachability. It does not replace human model quality calibration.
"""

from app.bootstrap import configure_model_tasks
from app.modules.interviews.domain.capabilities import (
    STRATEGY_VERSION,
    build_capability_snapshot,
    enrich_plan,
    validate_budget_snapshot,
)
from app.modules.interviews.domain.grounding import (
    build_source_catalog,
    grounded_plan_example,
    validate_plan_grounding,
)
from app.modules.interviews.domain.rules import build_plan, validate_plan
from app.modules.positions.service import BUILTINS

configure_model_tasks()
count = 0
for stage in ("internship", "campus"):
    for category, title, _description, skills, jd in BUILTINS:
        for kind in ("general", "professional", "hr"):
            for duration in (15, 30, 45):
                for persona in ("gentle", "standard", "pressure"):
                    snapshot = {
                        "strategy_version": STRATEGY_VERSION,
                        "title": title,
                        "category": category,
                        "jd_text": jd,
                        "recruitment_stage": stage,
                        "type": kind,
                        "duration_min": duration,
                        "difficulty": "junior",
                    }
                    snapshot["source_catalog"] = build_source_catalog(snapshot)
                    snapshot["capability_snapshot"] = build_capability_snapshot(snapshot)
                    plan = build_plan(kind, duration, persona, title, skills)
                    plan = grounded_plan_example(plan, snapshot["source_catalog"])
                    plan = enrich_plan(plan, snapshot)
                    validate_plan(plan, kind, duration, persona)
                    validate_budget_snapshot(plan, duration)
                    validate_plan_grounding(plan, snapshot["source_catalog"])
                    assert all(
                        capability["recruitment_stage"] == stage
                        for capability in plan["capability_snapshot"]["capabilities"]
                    )
                    count += 1
print(
    f"{count} structural cases passed across {len(BUILTINS)} templates; "
    "recruitment stages represented: internship, campus"
)
