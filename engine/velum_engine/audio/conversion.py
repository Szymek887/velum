"""Protokół zmiany głosu osób postronnych (WF-21); implementacje w kolejnych modułach."""

from typing import Protocol

import numpy as np


class VoiceConverter(Protocol):
    def convert(self, mono16k: np.ndarray, speaker: str) -> np.ndarray:
        """Zmienia głos w sygnale mono 16 kHz (``float32``); zwraca dźwięk 16 kHz o tej samej
        długości (z dokładnością do 10 ms). ``speaker`` to etykieta mówcy z diaryzacji, więc ten
        sam mówca dostaje ten sam głos zastępczy w całym nagraniu."""
        ...
