from datetime import datetime

START = "2026-09-01"
END = "2026-12-01"

# Three networks from the previous run. BNB Chain and Mantle are not used:
# the free Etherscan key rejects BNB ("Free API access is not supported for
# this chain"), and Mantle was dropped to keep the sample on the core networks.
CHAINS = {
    1: "Ethereum",
    137: "Polygon",
    42161: "Arbitrum",
}

# Discovery: how many senders to collect per network before screening.
CANDIDATES_PER_CHAIN = 150
SCREEN_OFFSET = 25
SAMPLE_SEED = 42

# Final sample and its diversity constraints.
SAMPLE_SIZE = 20
MIN_TWO_CHAIN = 10
MIN_THREE_CHAIN = 10

# Endpoints collected for every selected address and network.
ENDPOINTS = ("normal", "internal", "tokentx")

INACTIVE_DAYS = 7


def timestamp(day):
    return int(datetime.fromisoformat(day + "T00:00:00+00:00").timestamp())
