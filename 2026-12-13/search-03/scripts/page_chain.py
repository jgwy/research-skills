"""Source-local page admission for an ordered offline subscription replay.

Import this module from a replay program, or prepend it to a single-file replay.
All arguments are in memory. No file, network or notification side effects.
"""


def page_chain(pages, initial_cursors, window_ids, success="ok"):
    """Apply the declared transport order within each window before exposing any row.

    Normalize each manifest row to page, window, source, cursor_in, cursor_out,
    status. Page IDs are unique across the replay. Cursor tokens are opaque.
    A retry may resume at the last committed token. A successful empty page
    commits even when no row points to it.
    """
    cursors = dict(initial_cursors)
    grouped = {}
    for window in window_ids:
        if window in grouped:
            raise ValueError("Duplicate replay window: %s" % window)
        grouped[window] = []
    seen = set()
    accepted, rejected, checkpoints = {}, {}, {}
    for page in pages:
        pid, wid = page["page"], page["window"]
        if pid in (None, "") or pid in seen:
            raise ValueError("A unique page ID is required: %s" % pid)
        seen.add(pid)
        if wid not in grouped:
            rejected[pid] = "outside requested windows"
        else:
            grouped[wid].append(page)

    for wid, ordered in grouped.items():
        for page in ordered:
            pid, source = page["page"], page["source"]
            if source not in cursors:
                rejected[pid] = "no initial cursor for %s" % source
            elif page.get("status") != success:
                rejected[pid] = "%s: page status %r, retained cursor %r" % (
                    source, page.get("status"), cursors[source])
            elif "cursor_in" not in page or "cursor_out" not in page:
                rejected[pid] = "%s: missing cursor field" % source
            elif page["cursor_in"] != cursors[source]:
                rejected[pid] = "%s: page requires %r, last committed cursor is %r" % (
                    source, page["cursor_in"], cursors[source])
            else:
                accepted[pid] = wid
                cursors[source] = page["cursor_out"]
        checkpoints[wid] = dict(cursors)
    return {"accepted": accepted, "rejected": rejected, "checkpoints": checkpoints}


def committed_rows(plan, rows, receipt="receipt"):
    """Return only rows on committed pages, with no changes to the input.

    A missing receipt cannot establish eligibility. Resolved rows include
    future-dated items that the caller may legitimately buffer.
    """
    allowed = plan["accepted"]
    return [row for row in rows if row.get(receipt) in allowed]
