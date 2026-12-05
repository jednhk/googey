from __future__ import annotations

from backend.config import settings
from backend.marketplace.base import MarketplaceAdapter
from backend.marketplace.carousell_chrome import CarousellChromeAdapter
from backend.marketplace.simulator import SimulatorMarketplaceAdapter

_simulator = SimulatorMarketplaceAdapter()
_carousell_chrome = CarousellChromeAdapter()


def get_marketplace_adapter() -> MarketplaceAdapter:
    if settings.marketplace_mode == "carousell_chrome":
        return _carousell_chrome
    return _simulator
