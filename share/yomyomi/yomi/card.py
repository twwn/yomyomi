"""Where the speech recognition runs: on the graphics card if PyTorch can use it and it is large enough."""

import torch

from .settings import SPEECH_ON

NEEDS = 5.5e9  # bytes; a card sold with 6 GB has a little less than that


def choose():
    """ "cuda" or "cpu", and in words what that is."""
    if SPEECH_ON == "processor":
        return "cpu", "the processor, as settings.toml says"
    if not torch.cuda.is_available():
        return "cpu", "the processor: PyTorch finds no graphics card that it can use"
    name = torch.cuda.get_device_name()
    # that this PyTorch was built for; AMD's are not numbers
    kinds = [int(a[3:]) for a in torch.cuda.get_arch_list() if a.startswith("sm_")]
    major, minor = torch.cuda.get_device_capability()
    if kinds and 10 * major + minor < min(kinds):
        return "cpu", f"the processor: {name} is too old for this PyTorch"
    if torch.cuda.get_device_properties(0).total_memory < NEEDS:
        return "cpu", f"the processor: {name} has less than 6 GB of memory"
    return "cuda", name
