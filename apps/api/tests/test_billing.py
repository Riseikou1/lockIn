from datetime import datetime, timedelta, timezone

import pytest

from ai_buddy.billing import payment_period_end, redirect_url
from ai_buddy.errors import AppError

NOW = datetime(2027, 1, 2, tzinfo=timezone.utc)


def payment(**changes):
    return {"status": "succeeded", "total_amount": 999, "refund_status": None, "dispute_status": None,
            "service_periods": [{"subscription_id": "sub_owned", "starts_at": NOW.isoformat(),
                                 "ends_at": (NOW + timedelta(days=31)).isoformat()}], **changes}


@pytest.mark.parametrize("changes", [
    {"status": "failed"}, {"status": "processing"}, {"total_amount": 0},
    {"refund_status": "full"}, {"dispute_status": "dispute_opened"}, {"dispute_status": "dispute_lost"},
    {"service_periods": []}, {"service_periods": [{"subscription_id": "another_user", "starts_at": NOW.isoformat(),
                                                   "ends_at": (NOW + timedelta(days=31)).isoformat()}]},
])
def test_only_paid_non_refunded_matching_service_periods_grant_access(changes):
    assert payment_period_end([payment(**changes)], "sub_owned", NOW) is None


def test_usage_only_renewal_and_failed_payment_do_not_extend_access():
    expected = NOW + timedelta(days=31)
    assert payment_period_end([payment(), payment(service_periods=[]), payment(status="failed")], "sub_owned", NOW) == expected
    assert payment_period_end([payment(dispute_status="dispute_won")], "sub_owned", NOW) == expected
    assert payment_period_end([payment(refund_status="partial")], "sub_owned", NOW) == expected


@pytest.mark.parametrize("url", ["http://checkout.dodopayments.com/x", "https://dodopayments.com.evil.test/",
                                 "https://evil.test/", "https://user@checkout.dodopayments.com/x", "javascript:alert(1)"])
def test_payment_redirects_are_limited_to_official_https_destinations(url):
    with pytest.raises(AppError):
        redirect_url(url)


def test_hosted_checkout_redirect_is_supported():
    assert redirect_url("https://checkout.dodopayments.com/test") == "https://checkout.dodopayments.com/test"
