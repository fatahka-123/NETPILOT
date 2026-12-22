"""Search used by every list in NetPilot."""
from rest_framework import filters


class PhoneAwareSearchFilter(filters.SearchFilter):
    """Search boxes everywhere: a phone typed as 07…, 01… or +254… also finds numbers stored as 2547…."""

    def get_search_terms(self, request):
        from apps.accounts.validators import phone_search_part

        raw = request.query_params.get(self.search_param, "") or ""
        if phone_search_part(raw):
            return [phone_search_part(raw)]  # one number, even if typed with spaces
        return super().get_search_terms(request)
