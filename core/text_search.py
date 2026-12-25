"""Unicode case-insensitive matching, including Cyrillic on SQLite."""
def matches(rows, query):
    needle=query.strip().casefold().replace('ё','е')
    return [pk for pk,*values in rows if any(needle in str(x or '').casefold().replace('ё','е') for x in values)]
