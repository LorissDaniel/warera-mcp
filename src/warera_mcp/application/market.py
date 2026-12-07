"""Semantic market operations.

Two intents are kept distinct because they answer different questions:
``get_market_price`` returns one quoted global price and ``search_market`` returns
the visible order book (explicitly *not* a market average). The manager job market
lives in :mod:`warera_mcp.application.workforce`.
"""

from __future__ import annotations

from datetime import UTC, datetime

from warera_mcp import errors as app_errors
from warera_mcp.application.catalog import ItemCatalog
from warera_mcp.application.common import (
    ServiceRuntime,
    UpstreamCaller,
)
from warera_mcp.auth.credentials import PlayerRequestContext
from warera_mcp.domain.models import (
    MarketPrice,
    MarketPricesResult,
    OrderBookResult,
)
from warera_mcp.domain.normalization import (
    compute_depth,
    normalize_order_book,
    normalize_prices,
)

TOP_ORDERS_PROCEDURE = "tradingOrder.getTopOrders"

MARKET_SIDES = ("buy", "sell", "both")

ORDER_BOOK_LIMITATION = (
    "visible top orders only; this is not a full-market average or guaranteed liquidity"
)


class MarketService:
    """Semantic market retrieval."""

    def __init__(
        self, caller: UpstreamCaller, runtime: ServiceRuntime, catalog: ItemCatalog
    ) -> None:
        self._caller = caller
        self._runtime = runtime
        self._catalog = catalog

    async def get_market_price(
        self,
        *,
        item_code: str,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> MarketPrice:
        operation = "get_market_price"
        read = await self._catalog.read_prices(
            credentials=credentials, correlation_id=correlation_id
        )
        prices = normalize_prices(read.data)
        price = prices.get(item_code)
        if price is None:
            raise app_errors.not_found(
                f"unknown item_code '{item_code}'", operation, reason="unknown_item_code"
            )
        freshness = max(0.0, (datetime.now(UTC) - read.observed_at).total_seconds())
        return MarketPrice(
            observed_at=read.observed_at,
            warnings=[],
            item_code=item_code,
            price=price,
            freshness_seconds=round(freshness, 1),
        )

    async def get_market_prices(
        self,
        *,
        limit: int | None,
        item_codes: list[str] | None = None,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> MarketPricesResult:
        read = await self._catalog.read_prices(
            credentials=credentials, correlation_id=correlation_id
        )
        prices = normalize_prices(read.data)
        requested = list(dict.fromkeys(item_codes)) if item_codes is not None else None
        missing = [code for code in requested if code not in prices] if requested else []
        selected = (
            {code: prices[code] for code in requested if code in prices} if requested else prices
        )
        ordered = dict(sorted(selected.items(), key=lambda entry: (-entry[1], entry[0])))
        warnings: list[str] = []
        if missing:
            warnings.append(
                "some requested items have no valid quote in the snapshot; "
                "see missing_item_codes; do not assume zero prices"
            )
        truncated = limit is not None and len(ordered) > limit
        if limit is not None and len(ordered) > limit:
            warnings.append(f"price catalog truncated to {limit} items")
            ordered = dict(list(ordered.items())[:limit])
        freshness = max(0.0, (datetime.now(UTC) - read.observed_at).total_seconds())
        return MarketPricesResult(
            observed_at=read.observed_at,
            warnings=warnings,
            prices=ordered,
            requested_item_codes=requested,
            missing_item_codes=missing,
            truncated=truncated,
            partial=bool(missing) or truncated,
            freshness_seconds=round(freshness, 1),
        )

    async def search_market(
        self,
        *,
        item_code: str,
        side: str,
        max_orders: int,
        depth_quantity: float | None = None,
        credentials: PlayerRequestContext | None = None,
        correlation_id: str | None = None,
    ) -> OrderBookResult:
        operation = "search_market"
        warnings = await self._catalog.validate_item_code(
            item_code, operation=operation, credentials=credentials, correlation_id=correlation_id
        )
        read = await self._caller.read(
            operation,
            TOP_ORDERS_PROCEDURE,
            {"itemCode": item_code, "limit": max_orders},
            credentials=credentials,
            correlation_id=correlation_id,
        )
        include_buy = side in ("buy", "both")
        include_sell = side in ("sell", "both")
        buy, sell = normalize_order_book(
            read.data,
            max_orders=max_orders,
            include_buy=include_buy,
            include_sell=include_sell,
        )

        best_bid = buy[0].price if buy else None
        best_ask = sell[0].price if sell else None
        spread = best_ask - best_bid if best_bid is not None and best_ask is not None else None

        depth = None
        if depth_quantity is not None:
            if side == "both":
                warnings.append(
                    "depth estimation requires a single side; set side to 'buy' or 'sell'"
                )
            else:
                levels = buy if side == "buy" else sell
                depth = compute_depth(levels, depth_quantity)
                if depth is None:
                    warnings.append("depth could not be estimated from the visible book")
        warnings.append(ORDER_BOOK_LIMITATION)

        return OrderBookResult(
            observed_at=read.observed_at,
            warnings=warnings,
            item_code=item_code,
            best_bid=best_bid,
            best_ask=best_ask,
            spread=spread,
            buy_orders=buy,
            sell_orders=sell,
            depth=depth,
        )


__all__ = [
    "MARKET_SIDES",
    "ORDER_BOOK_LIMITATION",
    "TOP_ORDERS_PROCEDURE",
    "MarketService",
]
