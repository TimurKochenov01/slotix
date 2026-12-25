"""Shared, bounded list navigation. Preserve other filters and panel anchors."""
from django.core.paginator import Paginator

PAGE_SIZE = 40

def paginate(request, queryset, parameter='page', anchor=''):
    paginator = Paginator(queryset, PAGE_SIZE)
    # Avoid Django falling back to the last page on arbitrary non-numeric input.
    page = paginator.get_page(request.GET.get(parameter, '1'))
    def url(number):
        params = request.GET.copy()
        params[parameter] = str(number)
        return '?' + params.urlencode() + anchor
    return page, {
        'count': paginator.count, 'number': page.number, 'pages': paginator.num_pages,
        'first': url(1) if page.has_previous() else '',
        'previous': url(page.previous_page_number()) if page.has_previous() else '',
        'next': url(page.next_page_number()) if page.has_next() else '',
        'last': url(paginator.num_pages) if page.has_next() else '',
        'start': page.start_index(), 'end': page.end_index(),
    }
