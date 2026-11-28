"""Versioned prompt templates. Loaded by name; prompts never get raw untrusted
text outside quoted, labelled blocks (v1 §5.4)."""

from __future__ import annotations

from importlib import resources

TEMPLATES = ("plan", "extract", "synthesize")


def load_prompt(name: str) -> str:
    if name not in TEMPLATES:
        raise ValueError(f"unknown prompt: {name!r}")
    return (resources.files(__package__) / "prompts" / f"{name}.txt").read_text()


def render_prompt(name: str, **kwargs: str) -> str:
    return load_prompt(name).format(**kwargs)
