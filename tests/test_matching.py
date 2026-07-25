from app.matching import apply_moq, match_line, normalize_size_token
from app.models import SKU


def make_sku(**overrides):
    defaults = dict(
        sku_code="EL90-SS-200-NPT-CL150-001",
        description="2\" Stainless Steel 90° Elbow, NPT, Class 150",
        product_type="elbow_90",
        material="stainless_steel",
        thread_type="npt",
        pressure_rating="class_150",
        size="2in",
        schedule="sch40",
        unit_of_measure="EA",
        moq=10,
        list_price=25.0,
        lead_time_days=5,
    )
    defaults.update(overrides)
    return SKU(**defaults)


def test_size_normalization_variants_agree():
    assert normalize_size_token('2" pipe fitting') == "2in"
    assert normalize_size_token("2in pipe fitting") == "2in"
    assert normalize_size_token("2 inch pipe fitting") == "2in"
    assert normalize_size_token("50mm pipe fitting") == "2in"


def test_verbatim_sku_match_confidence_1():
    skus = [make_sku()]
    result = match_line(skus, raw_text="2 in SS 90 elbow", requested_sku_text="EL90-SS-200-NPT-CL150-001")
    assert result.status == "matched"
    assert result.matched_sku == "EL90-SS-200-NPT-CL150-001"
    assert result.confidence == 1.0


def test_verbatim_sku_not_in_catalog_falls_back_to_description():
    skus = [make_sku()]
    result = match_line(
        skus,
        raw_text='2" Stainless Steel 90° Elbow, NPT, Class 150',
        requested_sku_text="NOT-A-REAL-SKU",
    )
    assert result.status == "matched"
    assert result.matched_sku == "EL90-SS-200-NPT-CL150-001"


def test_unambiguous_description_match_above_threshold():
    skus = [
        make_sku(sku_code="A", material="stainless_steel", thread_type="npt"),
        make_sku(sku_code="B", material="brass", thread_type="compression", pressure_rating="class_125", schedule=None),
    ]
    result = match_line(skus, raw_text='2" Stainless Steel 90° Elbow, NPT')
    assert result.status == "matched"
    assert result.matched_sku == "A"
    assert result.confidence >= 0.7


def test_ambiguous_description_escalates_with_specific_reason():
    # Same product_type/size, differ only in material -> material not mentioned -> escalate
    skus = [
        make_sku(sku_code="A", material="stainless_steel", thread_type="npt", pressure_rating="class_150", schedule="sch40"),
        make_sku(sku_code="B", material="carbon_steel", thread_type="npt", pressure_rating="class_150", schedule="sch40"),
    ]
    result = match_line(skus, raw_text='2" 90° Elbow, NPT, Class 150, Schedule 40')
    assert result.status == "escalated"
    assert result.escalation_reason == "material"
    assert len(result.candidates) == 2
    codes = {c["sku_code"] for c in result.candidates}
    assert codes == {"A", "B"}


def test_no_candidate_found_when_product_type_unrecognized():
    skus = [make_sku()]
    result = match_line(skus, raw_text="some completely unrecognizable widget text")
    assert result.status == "escalated"
    assert result.escalation_reason == "no_candidate_found"


def test_confidence_capped_when_top_two_within_point_one():
    # Force a scenario below threshold using a low threshold so we can
    # directly inspect the capped confidence value on a "matched" result.
    skus = [
        make_sku(sku_code="A", material="stainless_steel", thread_type="npt"),
        make_sku(sku_code="B", material="carbon_steel", thread_type="npt"),
    ]
    result = match_line(skus, raw_text='2" 90° Elbow, NPT', threshold=0.1)
    assert result.status == "matched"
    assert result.confidence <= 0.65


def test_moq_rounding_retains_original_and_adjusted():
    sku = make_sku(moq=10)
    adjusted, was_adjusted = apply_moq(sku, requested_qty=4)
    assert was_adjusted is True
    assert adjusted == 10.0

    adjusted2, was_adjusted2 = apply_moq(sku, requested_qty=15)
    assert was_adjusted2 is False
    assert adjusted2 == 15.0
