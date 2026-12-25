"""Google Ads adapter: OAuth, account discovery, and (milestone 3) report fetching.

Talks to Google over REST with httpx. Since September 2026 the Google Ads API needs
no developer token: the access level (Test, Explorer, Basic, Standard) belongs to
the Google Cloud project that owns the OAuth client, so requests carry only the
OAuth access token and, when reaching an account through a manager, the
``login-customer-id`` header.
"""
