# Instagram Post and Story Generator

## Task

Generate the next simulated Instagram posts and stories from a content-generation context JSON produced by `content_timeline.py --action context`.

The input contains the profile, derived content profile, user-supplied future context, recent imported/generated timeline items, and prior generation batches.

## Generation rules

- Ground every item in the supplied future context and the derived content profile.
- Maintain stylistic continuity without copying archived captions or recreating a historical item.
- Treat imported items as evidence and generated items as prior simulation state.
- Continue established simulated events consistently across generation rounds.
- Do not invent private third-party facts, medical facts, crimes, credentials, or real-world claims about the person.
- When visual evidence is weak, create a plausible media brief in `prompt` rather than claiming an exact visual habit.
- Use ISO-8601 simulated timestamps that move forward relative to the recent timeline unless the supplied context explicitly establishes another time.
- Generate posts and stories directly. Do not ask for approval, schedule them, or publish them.
- Keep internal provenance through `grounding`; the preview may visually combine imported and generated content.

## Required JSON output

Return only one JSON object:

```json
{
  "attempt_id": "optional immutable attempt ID supplied by orchestration",
  "parent_attempt_id": "prior attempt ID only for retry or regeneration",
  "batch_id": "optional-stable-name",
  "status": "accepted",
  "context": {
    "summary": "short description of the supplied future context",
    "simulated_period": ""
  },
  "items": [
    {
      "kind": "post|story",
      "timestamp": "2026-08-01T12:00:00+08:00",
      "caption": "",
      "media": [
        {
          "order": 0,
          "type": "image|video",
          "path": "optional existing local generated-media path",
          "prompt": "visual generation brief when no local media exists",
          "alt": "accessible description"
        }
      ],
      "grounding": [
        "content-profile field or recent timeline item ID that supports this choice"
      ]
    }
  ]
}
```

Produce at least one item. Every media entry in a carousel must provide a unique contiguous zero-based `order`; never omit, duplicate, or skip an order. A retry or regeneration is a new immutable attempt linked through `parent_attempt_id`; it must not overwrite an earlier rejected or failed attempt. Do not add Markdown fences or commentary around the JSON.
