"""
POLARIS AI design constraints.

No LLM call is allowed to access raw data sources.
All LLM inputs MUST come from structured pipeline outputs.
"""

DESIGN_CONSTRAINT = (
    "No LLM call is allowed to access raw data sources. "
    "All LLM inputs MUST come from structured pipeline outputs."
)
