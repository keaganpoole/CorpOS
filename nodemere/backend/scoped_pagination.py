"""Exact, stable, tenant-scoped reads for Intercom; never label a partial page as complete."""

def complete_rows(query_factory, *, page_size=500):
    """The factory returns the same scoped select(count="exact") for each page.

    PostgREST can impose its own per-response row cap. Advance by actual rows
    received, not by the requested page size. A changed count or duplicate ID
    means the snapshot is unreliable; fail rather than silently truncate it.
    """
    rows=[]; ids=set(); total=None
    while True:
        page=query_factory().order("id").range(len(rows),len(rows)+page_size-1).execute()
        count=getattr(page,"count",None)
        batch=page.data
        if not isinstance(count,int) or count < 0 or not isinstance(batch,list):
            raise RuntimeError("Exact scoped count unavailable")
        if total is None:
            total=count
        if count != total:
            raise RuntimeError("Scoped records changed during pagination")
        for row in batch:
            key=str(row.get("id") or "")
            if not key or key in ids:
                raise RuntimeError("Unstable or missing scoped record ID")
            ids.add(key)
        rows.extend(batch)
        if len(rows)==total:
            return rows
        if not batch or len(rows)>total:
            raise RuntimeError("Incomplete scoped records")
