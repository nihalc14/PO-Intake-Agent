from app.extraction import enforce_sku_guard


def test_sku_present_in_raw_text_is_kept():
    extraction = {"lines": [{"raw_text": "EL90-SS-200-NPT-CL150-001 - 2in elbow", "requested_sku_text": "EL90-SS-200-NPT-CL150-001"}]}
    result = enforce_sku_guard(extraction)
    assert result["lines"][0]["requested_sku_text"] == "EL90-SS-200-NPT-CL150-001"
    assert "sku_guard_dropped" not in result["lines"][0]


def test_sku_not_in_raw_text_is_dropped():
    extraction = {"lines": [{"raw_text": "2in stainless steel elbow, no part number printed", "requested_sku_text": "EL90-SS-200-NPT-CL150-001"}]}
    result = enforce_sku_guard(extraction)
    assert result["lines"][0]["requested_sku_text"] is None
    assert result["lines"][0]["sku_guard_dropped"] is True


def test_null_sku_untouched():
    extraction = {"lines": [{"raw_text": "2in stainless steel elbow", "requested_sku_text": None}]}
    result = enforce_sku_guard(extraction)
    assert result["lines"][0]["requested_sku_text"] is None
    assert "sku_guard_dropped" not in result["lines"][0]


def test_case_insensitive_match_is_kept():
    extraction = {"lines": [{"raw_text": "el90-ss-200-npt-cl150-001 - elbow", "requested_sku_text": "EL90-SS-200-NPT-CL150-001"}]}
    result = enforce_sku_guard(extraction)
    assert result["lines"][0]["requested_sku_text"] == "EL90-SS-200-NPT-CL150-001"
