"""Elenco dei driver disponibili, indicati per nome nel file di configurazione."""
from .base import Driver, NotConnected, Sink
from .simulator import SimulatorDriver

DRIVERS = {"simulator": SimulatorDriver}

__all__ = ["DRIVERS", "Driver", "NotConnected", "Sink"]
