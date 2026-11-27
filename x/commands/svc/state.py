"""A service's state, from its `svc:<name>` window and its port (the state
table of docs/features/svc.md)."""


def state(window, port_open):
    """<window>: None (no `svc:` window), "alive" or "dead" (its process).
    A port open with no live window of ours is someone else's: `port-taken`,
    even when our dead window's child still holds it."""
    if port_open:
        return "up" if window == "alive" else "port-taken"
    if window == "alive":
        return "starting"
    return "crashed" if window == "dead" else "down"
