from __future__ import annotations
import asyncio
import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import partial
from typing import Any
from PIL import Image
from .settings import FrameSettings, TIME_RANGE_MONTHS, CONF_ALBUM_IDS, CONF_ALBUM_ID
from .models import FrameSnapshot
from .rendering import encode_tiles, render_tile, tile_sizes
from .filtering import safe_filter
from .errors import ImmichApiError, NoMatchingPhotos


def selected_album_ids(options: dict[str, Any]) -> list[str]:
    """Read multiple selections, falling back to existing single-album frames."""
    values = options.get(CONF_ALBUM_IDS, [options.get(CONF_ALBUM_ID)])
    if not isinstance(values, list):
        return []
    return list(
        dict.fromkeys(
            value.strip()
            for value in values
            if isinstance(value, str) and value.strip()
        )
    )


def _with_time_range(
    query: dict[str, Any], time_range: str, now: datetime
) -> dict[str, Any]:
    """Intersect the capture-date filter with a rolling calendar month/year range."""
    months = TIME_RANGE_MONTHS.get(time_range, 0)
    if not months:
        return query
    year, month_index = divmod(now.year * 12 + now.month - 1 - months, 12)
    month = month_index + 1
    cutoff = now.replace(
        year=year, month=month, day=min(now.day, calendar.monthrange(year, month)[1])
    )
    condition = dict(query.get("takenAt") or {})
    # Retain stricter bounds and other operators from legacy custom filters.
    for operator, boundary, strictest in (("gte", cutoff, max), ("lte", now, min)):
        existing = _datetime(condition.get(operator))
        if existing is not None:
            if existing.tzinfo is None:
                existing = existing.replace(tzinfo=timezone.utc)
            boundary = strictest(existing, boundary)
        condition[operator] = boundary.isoformat()
    return {**query, "takenAt": condition}


def _with_memory_ids(
    query: dict[str, Any], asset_ids: list[str]
) -> dict[str, Any] | None:
    """Intersect a filter with memory IDs using Immich's scalar ID operators."""
    result = dict(query)
    branches = []
    # Distribute existing alternatives so memory IDs never replace user rules.
    for branch in result.pop("or", [{}]):
        condition = branch.get("id", {})
        for asset_id in asset_ids:
            if (
                condition.get("eq", asset_id) == asset_id
                and condition.get("ne") != asset_id
            ):
                branches.append({**branch, "id": {"eq": asset_id}})
    return {**result, "or": branches} if branches else None


def _datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


async def _memory_ids(client, anchor: date, window_days: int) -> list[str]:
    """Keep the first 1000 distinct IDs in Immich's day and album order."""
    ids: dict[str, None] = {}
    for offset in range(-window_days, window_days + 1):
        memories = await client.memories((anchor + timedelta(days=offset)).isoformat())
        for memory in memories:
            for asset in memory.get("assets", []):
                if asset_id := asset.get("id"):
                    ids[asset_id] = None
                    if len(ids) == 1000:
                        return list(ids)
    return list(ids)


async def select_candidates(
    client, options: FrameSettings, *, now=None, today=None, size=200
):
    source = options.source
    filter_value = safe_filter(dict(options.filter or {}))
    filter_value = _with_time_range(
        filter_value,
        options.time_range,
        now or datetime.now(timezone.utc),
    )
    search_options = {
        "size": size,
        "order_field": options.order_field,
        "order_direction": options.order_direction
        if options.order_direction != "random"
        else "desc",
    }
    random_order = options.order_direction == "random"
    if source == "album":
        album_ids = list(options.album_ids)
        if not album_ids:
            raise ImmichApiError("Choose at least one album")
        candidates = await client.search(
            {**filter_value, "albumIds": {"any": album_ids}},
            random=random_order,
            **search_options,
        )
    elif source == "smart":
        candidates = await client.smart_search(
            options.smart_query,
            filter_value,
            size=size,
            reference_asset_id=options.smart_reference_asset_id,
        )
    elif source == "memories":
        ids = await _memory_ids(
            client, today or date.today(), options.memory_window_days
        )
        memory_filter = _with_memory_ids(filter_value, ids)
        candidates = (
            await client.search(memory_filter, **search_options)
            if memory_filter
            else []
        )
        if not candidates and options.fallback_to_all:
            candidates = await client.search(
                filter_value, random=random_order, **search_options
            )
    else:
        candidates = await client.search(
            filter_value, random=random_order, **search_options
        )
    orientation = options.orientation
    if orientation != "any":
        candidates = [item for item in candidates if item["orientation"] == orientation]
    return candidates


async def snapshot(
    client,
    options: FrameSettings,
    generation: int,
    recent_ids: set[str],
    *,
    now=None,
    today=None,
) -> FrameSnapshot:
    candidates = await select_candidates(client, options, now=now, today=today)
    window_days = None if options.pair_any_time else options.pair_window_days
    if options.mode == "pairs_only":
        # This setting controls portraits; landscapes and squares still
        # follow the independent orientation filter.
        candidates = _pairable_candidates(candidates, window_days)
    if not candidates:
        raise NoMatchingPhotos("No photos match this frame")
    primary = next(
        (item for item in candidates if item["id"] not in recent_ids), candidates[0]
    )
    photos = [primary]
    if options.mode in ("pairs", "pairs_only"):
        partner = companion(primary, candidates, window_days)
        if partner:
            photos.append(partner)
    try:
        fit = options.fit_for(photos)
        sizes = tile_sizes(options.output_size, paired=len(photos) == 2)
        tiles = await asyncio.gather(
            *(
                client.photo_image(
                    item["id"], prepare=partial(render_tile, size=size, fit=fit)
                )
                for item, size in zip(photos, sizes)
            )
        )
        output, layout = await asyncio.to_thread(
            encode_tiles, tiles, options.output_size
        )
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ImmichApiError("Could not decode the photo from Immich") from exc
    return FrameSnapshot(
        output,
        generation,
        tuple(photos),
        layout,
        now or datetime.now(timezone.utc),
        len(candidates),
    )


def _different_photo(primary, other):
    return primary["id"] != other["id"] and (
        not primary.get("checksum") or primary["checksum"] != other.get("checksum")
    )


def _pairable_candidates(candidates, window_days: int | None):
    """Find portraits with a partner, grouping by local day for bounded pairing."""
    by_day = defaultdict(list)
    for item in candidates:
        if item["orientation"] != "portrait":
            continue
        if window_days is None:
            by_day[None].append(item)
        elif capture := item.get("capture_dt"):
            by_day[capture.toordinal()].append(item)

    def has_partner(item):
        if window_days is None:
            return any(_different_photo(item, other) for other in by_day[None])
        if not (capture := item.get("capture_dt")):
            return False
        day = capture.toordinal()
        return any(
            _different_photo(item, other)
            for nearby in range(day - window_days, day + window_days + 1)
            for other in by_day.get(nearby, ())
        )

    return [
        item
        for item in candidates
        if item["orientation"] != "portrait" or has_partner(item)
    ]


def companion(
    primary: dict[str, Any],
    candidates: list[dict[str, Any]],
    window_days: int | None,
    orientation: str = "portrait",
) -> dict[str, Any] | None:
    capture = primary.get("capture_dt")
    if primary.get("orientation") != orientation or (
        capture is None and window_days is not None
    ):
        return None
    capture_utc = _utc(capture) if capture is not None else None
    eligible = (
        item
        for item in candidates
        if _different_photo(primary, item)
        and item.get("orientation") == orientation
        and (
            window_days is None
            or (
                item.get("capture_dt")
                and abs((item["capture_dt"].date() - capture.date()).days) <= window_days
            )
        )
    )

    def rank(item):
        other_capture = item.get("capture_dt")
        if capture_utc is None or other_capture is None:
            return timedelta.max, item["id"]
        return abs(_utc(other_capture) - capture_utc), item["id"]

    return min(eligible, key=rank, default=None)


def _utc(value: datetime) -> datetime:
    """Compare mixed timestamp formats without changing their pairing dates."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
