"""Observation-only extension seam for future experience-driven improvement."""
from typing import Protocol

class ExperienceSink(Protocol):
    def __call__(self, event: dict) -> None:
        """Consume a copied outcome event; cannot alter execution or approve changes.

        Future improvement proposals should retain evidence IDs, baseline version,
        evaluation results and human approval before deployment. This hook does
        not modify prompts, skills, membership or application code.
        """
        ...
