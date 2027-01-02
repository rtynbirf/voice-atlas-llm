import math


def accumulation_plan(num_examples: int, batch_size: int, grad_accum: int) -> tuple[int, int]:
    """Return (micro-batches per epoch, optimizer steps per epoch)."""
    if num_examples < 0 or batch_size < 1 or grad_accum < 1:
        raise ValueError("num_examples must be >= 0; batch_size and grad_accum must be >= 1")
    micro_batches = math.ceil(num_examples / batch_size)
    return micro_batches, math.ceil(micro_batches / grad_accum)


def accumulation_window_size(index: int, total: int, grad_accum: int) -> int:
    """Return the number of micro-batches in the accumulation window containing index."""
    if grad_accum < 1 or total < 0:
        raise ValueError("grad_accum must be >= 1 and total >= 0")
    if not 0 <= index < total:
        raise IndexError("micro-batch index is outside the epoch")
    start = (index // grad_accum) * grad_accum
    return min(grad_accum, total - start)
