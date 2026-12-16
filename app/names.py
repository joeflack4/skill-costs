"""One skill, one name: 'plugin:skill', '/skill' and 'skill' are the same unless an alias says otherwise."""


def full_name(name: str) -> str:
    return name.strip().lstrip("/").lower()


def canonical(name, aliases: dict):
    if not name or not name.strip():
        return None
    full = full_name(name)
    short = full.rsplit(":", 1)[-1] or full
    # An alias for the exact 'plugin:skill' form wins, so two different skills that share a name can be kept apart.
    return aliases.get(full) or aliases.get(short) or short
