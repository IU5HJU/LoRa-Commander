"""Elenco dei driver disponibili, indicati per nome nel file di configurazione."""
from .base import Driver, NotConnected, Sink
from .meshcom import MeshComDriver
from .simulator import SimulatorDriver

DRIVERS = {"meshcom": MeshComDriver, "simulator": SimulatorDriver}

__all__ = ["DRIVERS", "Driver", "NotConnected", "Sink"]
