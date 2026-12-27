"""Elenco dei driver disponibili, indicati per nome nel file di configurazione."""
from .aprs import AprsDriver
from .base import Driver, NotConnected, Sink
from .meshcom import MeshComDriver
from .meshcom_bt import MeshComBluetoothDriver
from .simulator import SimulatorDriver

DRIVERS = {"aprs": AprsDriver, "meshcom": MeshComDriver, "meshcom-bt": MeshComBluetoothDriver,
           "simulator": SimulatorDriver}

__all__ = ["DRIVERS", "Driver", "NotConnected", "Sink"]
