"""Questions to the user."""


def confirm(question: str) -> bool:
    """Ask a question. Only a clear yes counts as yes."""
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:  # Nobody can answer, e.g. in a script.
        print()
        return False
