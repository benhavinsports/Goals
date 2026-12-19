"""Native Core assembly range shared by the runner and trace audit."""
MIN_CORE = 3
MAX_CORE = 4


def core_size_allowed(size):
    return MIN_CORE <= size <= MAX_CORE
