"""The daily ceiling on model spend: priced from token counts, kept in a file, refused once reached."""
from types import SimpleNamespace

import pytest

from omics_agent import agent


def test_spend_is_priced_recorded_and_refused_at_the_ceiling(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "SPEND_FILE", tmp_path / "spend.json")
    monkeypatch.setattr(agent, "DAILY_USD", 1.0)
    agent._check_budget()
    usage = SimpleNamespace(input_tokens=1_000_000, cache_creation_input_tokens=0, cache_read_input_tokens=0, output_tokens=1_000_000)
    agent._record_spend("claude-haiku-5-5", usage)
    assert agent.spent_today() == pytest.approx(0.60)
    agent._check_budget()
    agent._record_spend("claude-haiku-5-5", usage)
    with pytest.raises(agent.BudgetReached):
        agent._check_budget()


def test_no_ceiling_when_unset(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "SPEND_FILE", tmp_path / "spend.json")
    monkeypatch.setattr(agent, "DAILY_USD", 0.0)
    agent._record_spend("claude-sonnet-5-5", SimpleNamespace(input_tokens=10**9, output_tokens=0))
    agent._check_budget()
