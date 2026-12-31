"""This fork distributes Studio as source, not official PyPI packages or signed EXEs."""

SOURCE_ONLY = True
FORK_REPOSITORY = "NovNovikov/unsloth"
SOURCE_UPDATE_HELP = (
    "This fork is updated from NovNovikov/unsloth main. Stop Studio, then run "
    "py -3 update_fork.py on Windows (python3 update_fork.py on Linux/macOS) "
    "from its source checkout, or reinstall that checkout with --local."
)
