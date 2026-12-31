"""An optional legacy APIS service lab, restricted to guests with only loopback."""
from exchange.native_apis import qualify
from lfe.worker import ASSETS, check


def run():
    result = qualify(assets=ASSETS)
    check(result["native_services_tested"] and result["status"] == "matched", "apis-inventory")
    return result
