"""Example TARS plugin. Copy this file to ~/.tars/plugins/ and say "say hello to Kishan".

A plugin is a Python file that defines PLUGIN (or a PLUGINS list). It gets the
regex match and a context with long-term memory, settings and the dry-run flag,
and returns the sentence TARS should say. risk="confirm" makes TARS ask first.
"""
from tars.plugins import Plugin


def greet(match, ctx):
    name = match.group(1).strip()
    ctx.remember("last greeted", name)
    return f"Hello, {name}! Nice to meet you."


def last_greeted(match, ctx):
    name = ctx.recall("last greeted")
    return f"The last person I greeted was {name}." if name else "I haven't greeted anyone yet."


PLUGINS = [
    Plugin(name="greeter", patterns=[r"^say hello to (.+)$", r"^greet (.+)$"], handle=greet,
           description="Greets someone by name"),
    Plugin(name="greeter-recall", patterns=[r"^who did (?:you|i) greet last$"], handle=last_greeted,
           description="Recalls the last greeting"),
]
