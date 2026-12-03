"""Explicit no-load boundary for retired Knowledge1 execution."""


class RetiredKnowledgeContract(RuntimeError):
    pass


def retired_knowledge(*args, **kwargs):
    raise RetiredKnowledgeContract(
        "Historical Knowledge1 records are preserved; execution is retired"
    )
