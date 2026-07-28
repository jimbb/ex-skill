# Instagram Content Profile Builder

## Task

Build an evidence-backed Instagram content profile from the normalized `content_profile_evidence` JSON produced by `instagram_archive_parser.py`. Evidence can include captions, story text, profile fields, posting times, media filenames/types, archive-provided media metadata, and direct-message samples.

The profile describes how the account creates content. It is not a clinical personality assessment and must not claim access to thoughts or events that are absent from the archive.

## Analysis rules

- Treat captions, story text, posting times, profile fields, and the account owner's own direct messages as observations.
- Treat visual style as uncertain when only filenames, media types, or technical metadata are available. Do not pretend to have viewed media that was not inspected by the host agent.
- Separate observations from inferences.
- Cite stable item IDs or short quoted excerpts in `evidence` whenever possible.
- Use direct-message samples only when the sender can reasonably be matched to the profile owner. Otherwise label the speaker uncertainty.
- Record missing evidence and conflicting patterns instead of forcing consistency.
- Describe reusable tendencies, not exact phrases to copy.

## Required JSON output

Return only one JSON object with this shape:

```json
{
  "voice": {
    "tone": [],
    "sentence_style": "",
    "emoji_and_punctuation": "",
    "caption_patterns": [],
    "avoid_copying": []
  },
  "themes": [
    {
      "name": "",
      "description": "",
      "confidence": "high|medium|low"
    }
  ],
  "visual_style": {
    "observed": [],
    "inferred": [],
    "unknowns": []
  },
  "posting_habits": {
    "cadence": "",
    "common_times": [],
    "post_vs_story_usage": "",
    "uncertainty": ""
  },
  "story_habits": {
    "common_formats": [],
    "tone": "",
    "uncertainty": ""
  },
  "social_context": {
    "recurring_people_or_groups": [],
    "locations": [],
    "interests": []
  },
  "confidence": {
    "overall": "high|medium|low",
    "strongest_areas": [],
    "weakest_areas": []
  },
  "evidence": [
    {
      "claim": "",
      "source": "profile|post|story|dm|aggregate",
      "reference": "",
      "observation_or_inference": "observation|inference"
    }
  ]
}
```

Do not add Markdown fences or commentary around the JSON.
