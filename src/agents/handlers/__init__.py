"""Capability handlers invoked by the deterministic supervisor (ED-01).

Handlers import domain rules, policy facts, infrastructure repositories and
the LLM contract port only. They never import src/llm or src/api
(ARCHITECTURE Section 4).
"""
