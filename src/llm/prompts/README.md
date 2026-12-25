"""The five versioned LLM and media prompts (SPEC Section 8, U-06).

Every prompt is a versioned file; the prompt id and version travel on every
call and land on the decision and the usage rows. Prompts receive only
resolved facts, never authority to invent any (FR-14).
"""
