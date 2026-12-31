> **Fictional test fixture — not a measured live audit or client report.**

# SEOScore MCP — evidence report

Pages analyzed: 2

## Findings by page

### https://example.com/
- **MEDIUM — alt_missing:** Add descriptive alt text or empty alt for decorative images.

### https://example.com/service
- **INFO — heading_hierarchy:** Review skipped heading levels for accessibility.
- **INFO — canonical_absent:** Consider a canonical declaration if duplicate URLs are possible.
- **HIGH — noindex_review:** Confirm whether this page should intentionally be excluded from indexing.
- **MEDIUM — viewport_absent:** Review mobile viewport configuration.
- **INFO — language_absent:** Declare the primary language.
- **MEDIUM — invalid_jsonld:** Correct JSON-LD syntax.

## Coverage limitations

Source HTML evidence only; no ranking, indexation, rendered DOM, or Core Web Vitals verification. Bounded same-origin sample; query URLs are not enqueued.

## Structured evidence

    {
      "origin": "https://example.com",
      "pages_analyzed": 2,
      "pages": [
        {
          "url": "https://example.com/",
          "title": "Minneapolis gutter service",
          "status": 200,
          "description": "Find gutter service.",
          "word_count": 13,
          "findings": [
            {
              "code": "alt_missing",
              "severity": "medium",
              "evidence": 1,
              "recommendation": "Add descriptive alt text or empty alt for decorative images."
            }
          ]
        },
        {
          "url": "https://example.com/service",
          "title": "Minneapolis gutter service",
          "status": 200,
          "description": "Find gutter service.",
          "word_count": 7,
          "findings": [
            {
              "code": "heading_hierarchy",
              "severity": "info",
              "evidence": 1,
              "recommendation": "Review skipped heading levels for accessibility."
            },
            {
              "code": "canonical_absent",
              "severity": "info",
              "evidence": "No canonical link found.",
              "recommendation": "Consider a canonical declaration if duplicate URLs are possible."
            },
            {
              "code": "noindex_review",
              "severity": "high",
              "evidence": [
                "noindex"
              ],
              "recommendation": "Confirm whether this page should intentionally be excluded from indexing."
            },
            {
              "code": "viewport_absent",
              "severity": "medium",
              "evidence": "No viewport meta tag.",
              "recommendation": "Review mobile viewport configuration."
            },
            {
              "code": "language_absent",
              "severity": "info",
              "evidence": "No HTML lang attribute.",
              "recommendation": "Declare the primary language."
            },
            {
              "code": "invalid_jsonld",
              "severity": "medium",
              "evidence": [
                {
                  "block": 1,
                  "error": "Invalid JSON-LD syntax"
                }
              ],
              "recommendation": "Correct JSON-LD syntax."
            }
          ]
        }
      ],
      "errors": [
        {
          "url": "https://example.com/broken",
          "error": "Response is not HTML.",
          "observed": false
        }
      ],
      "duplicate_titles": [
        {
          "value": "minneapolis gutter service",
          "urls": [
            "https://example.com/",
            "https://example.com/service"
          ]
        }
      ],
      "duplicate_descriptions": [
        {
          "value": "find gutter service.",
          "urls": [
            "https://example.com/",
            "https://example.com/service"
          ]
        }
      ],
      "findings_by_severity": {
        "medium": 3,
        "info": 3,
        "high": 1
      },
      "requests": 4,
      "limitations": "Source HTML evidence only; no ranking, indexation, rendered DOM, or Core Web Vitals verification. Bounded same-origin sample; query URLs are not enqueued."
    }
