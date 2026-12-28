"""Shared database helpers."""

# Supabase returns at most 1,000 rows per request unless the project says otherwise.
PAGE_SIZE = 1000

# Paging needs a fixed order, or rows could repeat or go missing between pages.
ORDER_BY = {"swings": ["uuid"], "dk_curves": ["class", "metric"]}


def fetch_all(client, table_name):
    """Every row of a table, however many requests that takes."""
    rows = []
    while True:
        query = client.table(table_name).select("*", count="exact")
        for column in ORDER_BY.get(table_name, ["id"]):
            query = query.order(column)
        response = query.range(len(rows), len(rows) + PAGE_SIZE - 1).execute()
        rows += response.data or []
        if not response.data or len(rows) >= (response.count or 0):
            return rows
