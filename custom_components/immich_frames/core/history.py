"""Bounded slideshow navigation, independent of the host and image transport."""


class SlideHistory(list):
    limit = 20
    recent_limit = 10
    image_budget = 8 * 1024 * 1024

    def __init__(self, slides=()):
        super().__init__()
        # Keep the recent-photo exclusion window independent of JPEG sizes.
        self._ids = []
        for slide in slides:
            self.append(slide)

    def append(self, slide):
        super().append(slide)
        self._ids.append(
            tuple(
                photo["id"] if isinstance(photo, dict) else photo.id
                for photo in slide.photos
            )
        )
        del self._ids[: -self.limit]
        del self[: -self.limit]
        total = sum(len(item.image) for item in self)
        # Always retain the active slide, even if it exceeds the budget alone.
        while len(self) > 1 and total > self.image_budget:
            total -= len(self.pop(0).image)

    @property
    def recent_ids(self):
        return {asset_id for ids in self._ids[-self.recent_limit :] for asset_id in ids}

    def previous(self):
        if len(self) > 1:
            self.pop()
            self._ids.pop()
        return self[-1] if self else None
