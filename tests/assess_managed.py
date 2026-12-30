"""Opt-in comparison of a pinned loopback model with the four-department rules.

Only the fixed public work descriptions are used. No project database or
user-provided file is opened. Scoring runs in licensed SAS.
"""
from collections import defaultdict
import os

import pytest

from assess_intake import ROUTES,route,score
from conftest import require_live_sas
from export_intake import cases
from statdesk.models import Engine,local_target,model_names,team_engine
from statdesk.sas_engine import require_installation
from statdesk.triage import preflight


def test_managed_local_model_on_fixed_examples():
    require_live_sas()
    if os.getenv("STATDESK_TEST_LLM")!="1":
        pytest.skip("set STATDESK_TEST_LLM=1 for a verified loopback service")
    require_installation()
    engine=team_engine()
    if not engine:
        pytest.fail("Configure STATDESK_TEAM_PROVIDER and STATDESK_TEAM_MODEL first")
    if engine.model not in model_names(local_target(engine)):
        pytest.fail("Configured model is missing from the local model list")
    offline=Engine(provider="offline")
    observations=defaultdict(list)
    for key,department,label,text in cases():
        expected="+".join(sorted(label.split("+")))
        control=preflight(text,department.lower(),offline,None)
        result=preflight(text,department.lower(),engine,None)
        if expected=="external":
            assert result["mode"]=="external" and result["suggestion"] is None
        observations[department].append({"case":key,"expected":expected,"visible":route(result),
            "raw":result["suggestion"] or "not-called","single":"Y" if label not in ROUTES and "+" not in label else "N",
            "rules":route(control),"conflict":"Y" if result["conflict"] else "N"})
    assert set(observations)=={"DM","MW","PM","PV"}
    for department,rows in sorted(observations.items()):
        total,exact,single,correct,_,rule_hits,agree,called,conflicts=score(rows)
        print(f"{department} SAS: route {exact}/{total}, model {correct}/{single}, "
              f"rules {rule_hits}/{total}, matching routes {agree}, calls {called}, disagreements {conflicts}",flush=True)
        assert total==exact==rule_hits==agree=="36"
