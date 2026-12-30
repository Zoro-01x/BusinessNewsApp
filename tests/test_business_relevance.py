import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from business_relevance import is_business_relevant


class BusinessRelevanceTests(unittest.TestCase):
    def test_rejects_non_business_taxonomy_categories(self):
        for category in ("entertainment", "lifestyle", "health", "science", "sports", "politics-governance"):
            with self.subTest(category=category):
                self.assertFalse(is_business_relevant("A headline", {"category_slug": category}))

    def test_rejects_known_non_business_headlines_even_when_misclassified(self):
        examples = [
            "Comedian Chris Spencer Signs With SMAC Entertainment",
            "I spend half my year in Florida — and the other half living in a campervan on my mom's property",
            "‘La Bola Negra’ Becomes the Second Highest-Grossing Spanish Movie of All Time",
            "‘Harry Potter’ Series Is Prioritizing Kindness Messages",
            "How to get the AI pop-ups in your Google Docs to go away",
            "I got my kids interested in hobbies I like, including crochet",
            "7 mistakes to avoid when meeting someone new, according to etiquette experts",
            "I ranked 13 fast-food double cheeseburgers",
            "I paid nearly $1,000 to travel on Amtrak in business class",
            "SwitchBot’s new AI Art Frame made me rethink color E Ink",
            "See what Cuba looked like before the Castros, when tourists flocked to Havana",
            "13 times US presidents conducted military operations without congressional authorization",
            "John Leguizamo To Receive American Cinematheque Retrospective",
            "French Box Office Bounces Back in 2026 With 18.9% Rise",
            "The 100 Most-Watched Primetime Telecasts of 2026",
            "‘Emily In Paris’: How Netflix’s Global Hit Became A Cultural And Economic Phenomenon",
            "They learned the hard way that pushing through burnout doesn't work. Here's what helped them recover.",
            "RECLab Prizes: Spanish Films to Track in 2027",
            "Student debt and housing costs make Gen Z vulnerable to financial future faking, a divorce attorney says",
        ]
        for headline in examples:
            with self.subTest(headline=headline):
                self.assertFalse(is_business_relevant(headline, {"category_slug": "technology"}))

    def test_uncategorized_headlines_need_explicit_corporate_signals(self):
        self.assertTrue(is_business_relevant(
            "Kering CEO's remarks about luxury clients exposes 3 truths",
            {"category_slug": "uncategorized"},
        ))
        self.assertTrue(is_business_relevant(
            "Savji Dholakia's nephews gift 12 BMW cars and gold to employees",
            {"category_slug": "uncategorized"},
        ))
        self.assertFalse(is_business_relevant(
            "How do you stack up financially against your peers?",
            {"category_slug": "uncategorized"},
        ))

    def test_description_only_taxonomy_hit_cannot_promote_unrelated_headline(self):
        self.assertFalse(is_business_relevant(
            "They learned the hard way that pushing through burnout doesn't work.",
            {"category_slug": "technology"},
        ))
        self.assertFalse(is_business_relevant(
            "‘Emily In Paris’: How Netflix’s Global Hit Became A Cultural And Economic Phenomenon",
            {"category_slug": "world-international"},
        ))

    def test_world_story_requires_explicit_business_impact_in_headline(self):
        self.assertTrue(is_business_relevant(
            "How Trump is wielding Venezuela's oil to push for regime change in Cuba",
            {"category_slug": "world-international"},
        ))
        self.assertFalse(is_business_relevant(
            "Sheikh Hasina assassination attempt?",
            {"category_slug": "world-international"},
        ))
        self.assertTrue(is_business_relevant(
            "China Issues New Rules to Curb Food Delivery Subsidy Competition",
            {"category_slug": "world-international"},
        ))
        self.assertTrue(is_business_relevant(
            "Google AI hack: Did China steal its latest code?",
            {"category_slug": "world-international"},
        ))
        self.assertTrue(is_business_relevant(
            "At 18, he worked in UAE shop and slept on terrace; now he has ₹55,000-crore fortune",
            {"category_slug": "world-international"},
        ))
        self.assertTrue(is_business_relevant(
            "Nebraska's minimum-wage workers get a 26-cent raise on Friday",
            {"category_slug": "politics-governance"},
        ))
        self.assertTrue(is_business_relevant(
            "Geothermal promises to start reshaping the grid in 2027",
            {"category_slug": "uncategorized"},
        ))

    def test_keeps_business_and_operator_decision_stories(self):
        examples = [
            ("RBI survey: Banks see vendor concentration as major AI risk", "business-economy"),
            ("Cameo’s CEO built a multimillion-dollar celebrity shoutout business", "markets-finance"),
            ("Google Gemini AI code breach is being investigated by the FBI", "technology"),
            ("Where investors see opportunity in commercial real estate in 2027", "business-economy"),
            ("Restaurant bankruptcies hit record high in 2026", "business-economy"),
            ("Nvidia funded an explosion of AI companies — now it might leave them hanging", "technology"),
            ("Streaming inflation is soaring as services increase subscription prices", "entertainment"),
        ]
        for headline, category in examples:
            with self.subTest(headline=headline):
                self.assertTrue(is_business_relevant(headline, {"category_slug": category}))


    def test_required_business_false_negative_sample(self):
        examples = [
            "China Issues New Rules to Curb Food Delivery Subsidy Competition",
            "Geothermal promises to start reshaping the grid in 2027",
            "Nebraska’s minimum-wage workers get a 26-cent raise on Friday",
            "6 things to know about Alexandr Wang, Meta’s chief AI officer",
        ]
        for headline in examples:
            with self.subTest(headline=headline):
                self.assertTrue(is_business_relevant(headline, {"category_slug": "uncategorized"}))

    def test_source_context_can_confirm_ambiguous_business_story(self):
        headline = "Policy changes reshape a major regional industry"
        source = "The company says the new wage rules increase labour costs. Industry employers expect higher operating expenses and changes to hiring."
        self.assertTrue(is_business_relevant(headline, {"category_slug": "uncategorized"}, source))

    def test_required_non_business_false_positive_sample(self):
        examples = [
            "Bristol City appoint Oxford's Ramsey as head coach",
            "Golf In The Bahamas: Championship Play During An Escape To Paradise",
            "Netflix’s Best New Movie Has An Unsurprising 97% Rotten Tomatoes Audience Score",
            "Comedian Chris Spencer Signs With SMAC Entertainment",
            "Quiz: How well do you remember the Championship in 2026?",
            "French Box Office Bounces Back in 2026 With 18.9% Rise, Led by ‘Spider-Man: Brand New Day’",
        ]
        for headline in examples:
            with self.subTest(headline=headline):
                self.assertFalse(is_business_relevant(headline, {"category_slug": "business-economy"}, "The publisher description mentions markets, AI, revenue and economic impact."))


if __name__ == "__main__":
    unittest.main()
