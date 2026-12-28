"""Training a classifier must not disturb what the network already knows."""

from __future__ import annotations

import torch
from torch import nn

from vf_worker.classify import _train_mode


def test_small_batches_do_not_change_the_batch_statistics() -> None:
    network = nn.Sequential(nn.Linear(4, 4), nn.BatchNorm1d(4), nn.Dropout(0.5))
    before = network[1].running_mean.clone()
    _train_mode(network)
    network(torch.randn(8, 4) + 100)
    assert torch.equal(network[1].running_mean, before)
    assert network[2].training and network[1].weight.requires_grad
