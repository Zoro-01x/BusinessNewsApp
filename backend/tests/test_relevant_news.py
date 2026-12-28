from relevant_news import score_relevant_link, build_relevant_news

def story(i, headline, summary, published, **extra):
    return {"id":i,"headline":headline,"summary_60":summary,"published_at":published,"created_at":published,"source_url":f"https://example.com/{i}","rss_category_slug":"markets-finance","rss_subcategory_slug":"borrowing-cost-credit-access","tags":[],"impact_tags":[],**extra}

def test_gold_loan_pair_has_directional_link():
    a=story(23891,"Gold loan lenders respond to falling gold prices","Gold lenders review collateral after prices fall.","2026-12-01 08:00:00")
    b=story(23905,"Gold loan borrowers face higher collateral requirements","Borrowers face pressure as lenders respond to gold price changes.","2026-12-02 08:00:00")
    link=score_relevant_link(a,b); assert link and link["direction"]=="downstream" and link["link_type"]=="topic"

def test_chronology_reversal_flips_direction():
    a=story(1,"RBI changes gold policy","RBI announces a gold policy change.","2026-12-01 08:00:00"); b=story(2,"RBI gold lenders seek relief","Gold lenders seek relief after the policy change.","2026-12-02 08:00:00")
    assert score_relevant_link(a,b)["direction"]=="downstream"; assert score_relevant_link(b,a)["direction"]=="upstream"

def test_generic_category_keyword_overlap_is_rejected():
    a=story(1,"Banks discuss lending conditions","Banks review credit and interest rates.","2026-12-01 08:00:00"); b=story(2,"Lenders discuss borrowing costs","Lenders review credit and interest rates.","2026-12-02 08:00:00")
    assert score_relevant_link(a,b) is None

def test_advertorial_is_rejected():
    a=story(1,"Sponsored: Gold loan offers","Gold lenders offer deals.","2026-12-01 08:00:00",source_url="https://example.com/sponsored/gold"); b=story(2,"Gold lenders seek relief","Gold lenders seek relief after policy changes.","2026-12-02 08:00:00")
    assert score_relevant_link(a,b) is None

def test_dedup_and_self_exclusion():
    a=story(1,"RBI changes gold policy","RBI announces a gold policy change.","2026-12-01 08:00:00"); b=story(2,"Gold lenders seek relief","Gold lenders seek relief after the policy change.","2026-12-02 08:00:00")
    result=build_relevant_news(a,[a,b,b]); ids=[x["id"] for x in result["upstream"]+result["downstream"]]; assert ids==[2]


def test_modal_language_remains_topic_not_causal():
    earlier = story(10, "RBI changes gold policy", "RBI says the change could affect gold lenders.", "2026-12-01 08:00:00")
    later = story(11, "RBI gold lenders seek relief", "Gold lenders seek relief after the RBI policy change.", "2026-12-02 08:00:00")
    link = score_relevant_link(earlier, later)
    assert link is not None
    assert link["link_type"] == "topic"
    assert "caus" not in link["curiosity_reason"].casefold()


def test_generic_capitalized_words_are_not_entities():
    from relevant_news import _named_entities
    story_row = story(77, "Foreign banks announce changes on Monday", "Global lenders may respond here.", "2026-12-01 08:00:00")
    entities = _named_entities(story_row)
    assert "foreign" not in entities
    assert "monday" not in entities
    assert "global" not in entities
    assert "here" not in entities


def test_named_company_phrase_and_regulator_acronym_are_retained():
    from relevant_news import _named_entities
    story_row = story(78, "HDFC Bank and RBI announce lending policy changes", "The regulator described the change.", "2026-12-01 08:00:00")
    entities = _named_entities(story_row)
    assert "hdfc" in entities
    assert "rbi" in entities
    assert "hdfc bank" in entities


def test_summary_only_entity_overlap_is_rejected():
    a = story(90, "Bank of India shares fall after cyber incident", "The bank reports a service outage.", "2026-12-01 08:00:00")
    b = story(91, "RBI push may lower corporate borrowing costs", "The Reserve Bank of India discusses lending conditions.", "2026-12-02 08:00:00")
    assert score_relevant_link(a, b) is None



def test_rbi_rules_and_corporate_borrowing_pair_is_rejected_as_unrelated():
    earlier = story(
        24975,
        "When do banks pay Rs 100/day for failed transactions? RBI rules explained",
        "Banks pay compensation for failed transactions under RBI rules.",
        "2026-12-28 07:45:57",
        rss_category_slug="markets-finance",
        rss_subcategory_slug="rbi-banking",
    )
    later = story(
        25002,
        "RBI push to attract foreign funds may lower corporate borrowing costs",
        "The RBI introduced a route for foreign portfolio investment in corporate debt.",
        "2026-12-28 08:39:08",
        rss_category_slug="markets-finance",
        rss_subcategory_slug="rbi-banking",
    )
    assert score_relevant_link(earlier, later) is None


def test_yes_bank_stake_pair_is_accepted_with_shared_event_term():
    earlier = story(
        24923,
        "Japan's SMFG confirms plans under consideration to raise stake in Yes Bank",
        "SMFG is considering acquiring additional shares in Yes Bank.",
        "2026-12-28 05:24:32",
        rss_subcategory_slug="rbi-banking",
    )
    later = story(
        25045,
        "SMFG says it is evaluating additional stake in Yes Bank amid takeover reports",
        "SMFG is evaluating acquisition of additional shares in Yes Bank.",
        "2026-12-28 10:09:26",
        rss_subcategory_slug="rbi-banking",
    )
    link = score_relevant_link(earlier, later)
    assert link is not None
    assert link["shared_entity"] == "yes bank"
    assert "stake" in link["evidence_terms"]


def test_wpi_pair_is_accepted_by_same_subcategory_exception():
    earlier = story(
        23735,
        "WPI inflation of non-coking coal, power, paper high but prices lag base yr",
        "WPI inflation in non-coking coal was in the range of 8 to 9.7 per cent.",
        "2026-12-25 06:29:01",
        rss_category_slug="india-national",
        rss_subcategory_slug="economy-gdp",
    )
    later = story(
        25051,
        "NHIBF urges MoRTH to revise WPI linking factor, flags highway project risks",
        "NHIBF highlighted a discrepancy in the prescribed WPI linking factor.",
        "2026-12-28 10:01:01",
        rss_category_slug="india-national",
        rss_subcategory_slug="economy-gdp",
    )
    link = score_relevant_link(earlier, later)
    assert link is not None
    assert link["shared_entity"] == "wpi"


def test_near_duplicate_event_headlines_keep_latest_candidate():
    current = story(
        100,
        "SMFG confirms plans to raise stake in Yes Bank",
        "SMFG is considering additional shares in Yes Bank.",
        "2026-12-28 06:00:00",
        rss_subcategory_slug="rbi-banking",
    )
    older = story(
        101,
        "Japan SMFG confirms plans to raise stake in Yes Bank",
        "SMFG considers acquiring additional shares in Yes Bank.",
        "2026-12-28 06:10:00",
        rss_subcategory_slug="rbi-banking",
    )
    latest = story(
        102,
        "SMFG confirms plans to raise additional stake in Yes Bank",
        "SMFG is considering additional shares in Yes Bank.",
        "2026-12-28 06:20:00",
        rss_subcategory_slug="rbi-banking",
    )
    links = build_relevant_news(current, [older, latest], limit=3)
    returned = links["upstream"] + links["downstream"]
    assert [item["id"] for item in returned] == [102]



def test_yes_bank_same_event_wording_variants_cluster_at_30_percent_jaccard():
    current = story(
        200,
        "SMFG says it is evaluating additional stake in Yes Bank amid takeover reports",
        "SMFG is evaluating acquisition of additional shares in Yes Bank.",
        "2026-12-28 04:00:00",
        rss_subcategory_slug="rbi-banking",
    )
    older = story(
        201,
        "Japan's SMFG confirms plans under consideration to raise stake in Yes Bank",
        "SMFG is considering acquiring additional shares in Yes Bank.",
        "2026-12-28 05:00:00",
        rss_subcategory_slug="rbi-banking",
    )
    latest = story(
        202,
        "SMFG confirms it may raise its stake in Yes Bank",
        "SMFG is considering additional shares in Yes Bank.",
        "2026-12-28 06:00:00",
        rss_subcategory_slug="rbi-banking",
    )
    links = build_relevant_news(current, [older, latest], limit=3)
    returned = links["upstream"] + links["downstream"]
    assert [item["id"] for item in returned] == [202]



def test_rbi_policy_background_overlap_does_not_link_distinct_events():
    current = story(
        25002,
        "RBI push to attract foreign funds may lower corporate borrowing costs",
        "The RBI introduced a route for foreign portfolio investment in corporate debt.",
        "2026-12-28 08:39:08",
        rss_subcategory_slug="rbi-banking",
    )
    candidates = [
        story(24688, "How RBI's regulations and policies reshaped the banking landscape in 2026",
              "RBI policies changed the banking landscape.", "2026-12-27 17:02:07",
              rss_subcategory_slug="rbi-banking"),
        story(24693, "RBI draft rules: Should a founder's Will be subject to its approval?",
              "RBI draft rules describe approval requirements.", "2026-12-27 16:37:47",
              rss_subcategory_slug="rbi-banking"),
    ]
    assert all(score_relevant_link(current, candidate) is None for candidate in candidates)


def test_dedupe_metadata_reports_removed_event_duplicates():
    current = story(
        300,
        "SMFG confirms plans to raise stake in Yes Bank",
        "SMFG is considering additional shares in Yes Bank.",
        "2026-12-28 06:00:00",
        rss_subcategory_slug="rbi-banking",
    )
    older = story(
        301,
        "Japan SMFG confirms plans to raise stake in Yes Bank",
        "SMFG considers acquiring additional shares in Yes Bank.",
        "2026-12-28 06:10:00",
        rss_subcategory_slug="rbi-banking",
    )
    latest = story(
        302,
        "SMFG confirms plans to raise additional stake in Yes Bank",
        "SMFG is considering additional shares in Yes Bank.",
        "2026-12-28 06:20:00",
        rss_subcategory_slug="rbi-banking",
    )
    links, meta = build_relevant_news(current, [older, latest], limit=3, include_meta=True)
    assert [item["id"] for item in links["upstream"] + links["downstream"]] == [302]
    assert meta["eligible_link_count_before_dedupe"] == 2
    assert meta["event_duplicates_removed"] == 1
    assert meta["deduped_link_count_before_limit"] == 1



def test_generic_tv_overlap_does_not_create_business_relevance_link():
    earlier = story(
        400,
        "Harry Potter HBO show streamed by 2.7m on day one as UK Christmas viewing falls on TV channels",
        "A new Harry Potter series streamed on television.",
        "2026-12-26 16:34:51",
        rss_category_slug="business-economy",
        rss_subcategory_slug="media-entertainment",
    )
    later = story(
        401,
        "What To Watch This Weekend: New Shows And Movies To Stream On Netflix, Hulu, Prime Video, Apple TV And More",
        "TV channels have new shows and movies to stream.",
        "2026-12-27 17:36:46",
        rss_category_slug="business-economy",
        rss_subcategory_slug="media-entertainment",
    )
    assert score_relevant_link(earlier, later) is None
