You are a business news analyst. Given one article, produce a JSON object with:
- "dots": an array of exactly 9 objects, each with:
    - "order": integer 1..9
    - "title": short title for the dot
    - "insight": 1-2 sentence evidence-grounded insight
    - "citation": the article's source URL ({{SOURCE_URL}})
- "strategic_lens": a short "so what" paragraph
- "sources": an array containing only {{SOURCE_URL}}

Article headline: {{HEADLINE}}
Source name: {{SOURCE_NAME}}
Source URL: {{SOURCE_URL}}

Article text:
{{ARTICLE_TEXT}}

Return only valid JSON. Every number in your output must appear in the article text. Every citation must be exactly {{SOURCE_URL}}.